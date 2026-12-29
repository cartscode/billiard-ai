"""The web server of the desk: uvicorn in front of the Flask program.

It refuses addresses outside the venue and oversized uploads before the desk sees them,
and it drops viewers who left or stopped reading.
"""

import asyncio
import concurrent.futures
import io
import ipaddress
import sys
import threading
import traceback
from pathlib import Path

import uvicorn

PRIVATE = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
LARGEST = 64 * 1024
LARGER = {"/desk/photo": 8 * 1024**2, "/desk/vdo/frame": 8 * 1024**2, "/api/ai-stats": 16 * 1024**2}
UPLOAD_S = 20


def plan(address, port, operators, subnet=None, plain=False, cert=None, key=None):
    """Check the wanted network address before anything opens."""
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        raise SystemExit("Give the venue address of this computer, such as 192.168.1.20") from None
    if not any(ip in n for n in PRIVATE):
        raise SystemExit(f"{ip} is not a private venue address. The desk never opens to the internet.")
    try:
        net = ipaddress.IPv4Network(subnet or f"{ip}/24", strict=bool(subnet))
    except ValueError:
        raise SystemExit("Give the allowed network like 192.168.1.0/24") from None
    if ip not in net or net.prefixlen < 22 or not any(net.subnet_of(n) for n in PRIVATE):
        raise SystemExit("The allowed network must be private, contain this computer and have at most 1024 addresses")
    if not operators:
        raise SystemExit("Add an operator with a PIN first: start without --network and open Access")
    if bool(cert) != bool(key) or bool(cert) == plain:
        raise SystemExit("Choose one: --cert and --key for encryption, or --plain-http for a separate, trusted network")
    for f in filter(None, (cert, key)):
        if not Path(f).is_file():
            raise SystemExit(f"File not found: {f}")
    host = f"{ip}:{port}"
    return dict(address=str(ip), port=port, host=host, url=f"http{'s' if cert else ''}://{host}", subnet=net,
                cert=cert, key=key)


class Gone(Exception):
    """The browser left, or stopped reading."""


class Refused(Exception):
    pass


async def plain_answer(send, status, text):
    data = text.encode()
    await send(dict(type="http.response.start", status=status, headers=[
        (b"content-type", b"text/plain; charset=utf-8"), (b"content-length", str(len(data)).encode()),
        (b"connection", b"close")]))
    await send(dict(type="http.response.body", body=data))


async def upload(scope, receive):
    limit = LARGER.get(scope["path"], LARGEST)
    announced = dict(scope["headers"]).get(b"content-length", b"0")
    if int(announced) > limit:
        raise Refused
    data = bytearray()
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            raise Gone
        data += message.get("body", b"")
        if len(data) > limit:
            raise Refused
        if not message.get("more_body"):
            return bytes(data)


async def discard(receive, most=32 * 1024**2):
    while most > 0:
        message = await receive()
        most -= len(message.get("body", b""))
        if not message.get("more_body"):
            return


def environ_for(scope, body, network):
    environ = {
        "REQUEST_METHOD": scope["method"],
        "SCRIPT_NAME": "",
        "PATH_INFO": scope["path"].encode().decode("latin1"),
        "QUERY_STRING": scope["query_string"].decode("latin1"),
        "SERVER_PROTOCOL": "HTTP/" + scope["http_version"],
        "SERVER_NAME": scope["server"][0],
        "SERVER_PORT": str(scope["server"][1]),
        "REMOTE_ADDR": scope["client"][0],
        "wsgi.version": (1, 0),
        "wsgi.url_scheme": scope["scheme"],
        "wsgi.input": io.BytesIO(body),
        "wsgi.errors": sys.stderr,
        "wsgi.multithread": True,
        "wsgi.multiprocess": False,
        "wsgi.run_once": False,
    }
    for name, value in scope["headers"]:
        name, value = name.decode("latin1").upper().replace("-", "_"), value.decode("latin1")
        if name == "CONTENT_LENGTH":
            continue
        name = name if name == "CONTENT_TYPE" else "HTTP_" + name
        glue = "; " if name == "HTTP_COOKIE" else ","
        environ[name] = environ[name] + glue + value if name in environ else value
    environ["CONTENT_LENGTH"] = str(len(body))
    environ["sharks.network"] = network
    return environ


class Bridge:
    def __init__(self, app, subnet, patience, workers):
        self.app, self.subnet, self.patience = app, subnet, patience
        self.pool = concurrent.futures.ThreadPoolExecutor(workers, "desk")

    async def __call__(self, scope, receive, send):
        if self.subnet and ipaddress.ip_address(scope["client"][0]) not in self.subnet:
            return await plain_answer(send, 403, "This address is outside the venue network")
        try:
            body = await asyncio.wait_for(upload(scope, receive), UPLOAD_S)
        except Refused:
            try:
                await asyncio.wait_for(discard(receive), 5)  # a browser reads the answer only after sending
            except asyncio.TimeoutError:
                pass
            return await plain_answer(send, 413, "Too large")
        except asyncio.TimeoutError:
            return await plain_answer(send, 408, "Too slow")
        except Gone:
            return None
        gone = threading.Event()
        watcher = asyncio.ensure_future(self.watch(receive, gone))
        environ = environ_for(scope, body, self.subnet is not None)
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(self.pool, self.work, environ, send, loop, gone)
        finally:
            gone.set()
            watcher.cancel()

    async def watch(self, receive, gone):
        while (await receive())["type"] != "http.disconnect":
            pass
        gone.set()

    def work(self, environ, send, loop, gone):
        """Runs in a worker thread. Waits for each part to leave before making the next."""

        def push(message):
            if gone.is_set():
                raise Gone
            coroutine = send(message)
            try:
                future = asyncio.run_coroutine_threadsafe(coroutine, loop)
            except RuntimeError:  # the server has stopped
                coroutine.close()
                raise Gone from None
            try:
                future.result(self.patience)
            except (concurrent.futures.TimeoutError, concurrent.futures.CancelledError):
                future.cancel()
                raise Gone from None

        head, result, begun = {}, None, False

        def start(status, headers, exc_info=None):
            head.update(type="http.response.start", status=int(status.split()[0]),
                        headers=[(k.lower().encode("latin1"), v.encode("latin1")) for k, v in headers])

        try:
            result = self.app(environ, start)
            for chunk in result:
                if not begun:
                    push(head)
                    begun = True
                if chunk:
                    push(dict(type="http.response.body", body=chunk, more_body=True))
            if not begun:
                push(head)
            push(dict(type="http.response.body", body=b""))
        except Gone:
            pass
        except Exception:
            traceback.print_exc()
            if not begun:
                try:
                    push(dict(type="http.response.start", status=500, headers=[(b"content-type", b"text/plain")]))
                    push(dict(type="http.response.body", body=b"The desk could not answer. Try again."))
                except Gone:
                    pass
        finally:
            if hasattr(result, "close"):
                result.close()


def server(app, address, port, subnet=None, cert=None, key=None, patience=10):
    """A server that is ready to run. With a subnet it serves the venue network."""
    config = uvicorn.Config(
        Bridge(app, subnet, patience, 32), host=address, port=port, ssl_certfile=cert, ssl_keyfile=key,
        http="h11", ws="none", lifespan="off", loop="asyncio", interface="asgi3",
        proxy_headers=False, server_header=False, access_log=False, log_level="critical",
        limit_concurrency=100, timeout_graceful_shutdown=2,
    )
    return uvicorn.Server(config)
