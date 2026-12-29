"""The web server: which addresses it may use, and what it refuses before the desk sees it."""

import http.client
import socket
import threading
import time

import pytest

import run_desk
import venue_server


# ---------------------------------------------------------------- the plan for the network


def plan(address="192.168.7.20", operators=True, **k):
    return venue_server.plan(address, 5020, operators=operators, **{"plain": True, **k})


def test_a_venue_address_is_accepted_with_its_own_network():
    p = plan()
    assert p["host"] == "192.168.7.20:5020" and p["url"] == "http://192.168.7.20:5020"
    assert str(p["subnet"]) == "192.168.7.0/24"
    assert plan("10.4.5.6", subnet="10.4.4.0/22")["subnet"].num_addresses == 1024


@pytest.mark.parametrize("address", ["0.0.0.0", "8.8.8.8", "100.64.0.1", "169.254.1.1", "127.0.0.1", "::", "venue.local", ""])
def test_public_or_catch_all_addresses_are_refused(address):
    with pytest.raises(SystemExit):
        plan(address)


@pytest.mark.parametrize("subnet", ["0.0.0.0/0", "192.168.0.0/16", "192.168.8.0/24", "8.8.8.0/24", "x"])
def test_the_allowed_network_must_be_small_private_and_around_the_address(subnet):
    with pytest.raises(SystemExit):
        plan(subnet=subnet)


def test_the_network_needs_an_operator_and_a_choice_about_encryption(tmp_path):
    with pytest.raises(SystemExit, match="operator"):
        plan(operators=False)
    with pytest.raises(SystemExit, match="plain-http"):
        plan(plain=False)
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    with pytest.raises(SystemExit, match="c.pem"):
        plan(plain=False, cert=cert, key=key)
    cert.write_text("x"), key.write_text("x")
    assert plan(plain=False, cert=cert, key=key)["url"] == "https://192.168.7.20:5020"


def test_the_network_is_off_by_default():
    a = run_desk.arguments([])
    assert a.network is None and a.port == 5020


# ---------------------------------------------------------------- the running server, on this computer only


class Hello:
    """A WSGI program that shows what reached it."""

    def __init__(self):
        self.seen, self.closed = [], threading.Event()

    def __call__(self, environ, start):
        body = environ["wsgi.input"].read()
        self.seen.append((environ["REQUEST_METHOD"], environ["PATH_INFO"], len(body), environ.get("sharks.network"), environ["REMOTE_ADDR"]))
        start("200 OK", [("Content-Type", "text/plain")])
        return self.stream() if environ["PATH_INFO"] == "/stream" else [b"hello ", b"there"]

    def stream(self):
        try:
            while True:
                yield b"x" * 65536
                time.sleep(0.005)
        finally:
            self.closed.set()


@pytest.fixture
def serve():
    """127.0.0.2 stands in for the venue address, 127.0.0.x for other devices."""
    running = []

    def go(**options):
        app = Hello()
        with socket.socket() as s:
            s.bind(("127.0.0.2", 0))
            port = s.getsockname()[1]
        server = venue_server.server(app, "127.0.0.2", port, **options)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(1000):
            if server.started:
                break
            time.sleep(0.02)
        assert server.started
        running.append((server, thread))
        return app, port

    yield go
    for server, thread in running:
        server.should_exit = server.force_exit = True
        thread.join(5)


def ask(port, method="GET", path="/", body=None, source="127.0.0.1", headers=None):
    c = http.client.HTTPConnection("127.0.0.2", port, timeout=5, source_address=(source, 0))
    c.request(method, path, body, headers or {})
    r = c.getresponse()
    text = r.read()
    c.close()
    return r, text


def subnet(text):
    return venue_server.ipaddress.ip_network(text)


def test_it_answers_and_marks_network_requests(serve):
    app, port = serve(subnet=subnet("127.0.0.0/30"))
    r, text = ask(port, "POST", "/a", b"12345")
    assert (r.status, text) == (200, b"hello there")
    assert app.seen == [("POST", "/a", 5, True, "127.0.0.1")]
    assert r.getheader("server") is None
    app, port = serve()
    ask(port, headers={"X-Forwarded-For": "1.2.3.4", "Sharks.Network": "1"})
    assert app.seen[0][3:] == (False, "127.0.0.1")


def test_an_address_outside_the_venue_never_reaches_the_desk(serve):
    app, port = serve(subnet=subnet("127.0.0.0/30"))
    assert ask(port, source="127.0.0.9")[0].status == 403
    assert app.seen == []


def test_large_uploads_are_refused_before_they_are_read(serve):
    app, port = serve()
    assert ask(port, "POST", "/desk/action", b"x" * 100_000)[0].status == 413
    assert ask(port, "POST", "/desk/photo", b"x" * 100_000)[0].status == 200
    r, _ = ask(port, "POST", "/desk/action", iter([b"x" * 40_000] * 3))  # no length announced
    assert r.status == 413 and [s[1] for s in app.seen] == ["/desk/photo"]


def test_a_viewer_who_leaves_stops_the_stream(serve):
    app, port = serve()
    s = socket.create_connection(("127.0.0.2", port))
    s.sendall(b"GET /stream HTTP/1.1\r\nHost: x\r\n\r\n")
    s.recv(1000)
    s.close()
    assert app.closed.wait(5)


def test_a_viewer_who_stops_reading_does_not_fill_the_memory(serve):
    app, port = serve(patience=1)
    s = socket.create_connection(("127.0.0.2", port))
    s.sendall(b"GET /stream HTTP/1.1\r\nHost: x\r\n\r\n")
    assert app.closed.wait(8)
    s.close()


def test_a_crash_in_one_request_is_a_plain_500(serve, capsys):
    app, port = serve()
    app.seen = None  # makes the program fail
    r, text = ask(port)
    assert r.status == 500 and b"Traceback" not in text
