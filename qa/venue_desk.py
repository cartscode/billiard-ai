"""A throwaway desk with the venue network open, reachable only from this computer.

python qa/venue_desk.py FOLDER PORT [--cert C --key K]
127.0.0.2 stands in for the venue address. The real desk refuses such an address.
FOLDER gets the simulated records and pin.txt with a random test PIN for the operator "Test Ana".
"""

import ipaddress
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import access  # noqa: E402
import matchdesk  # noqa: E402
import run_desk  # noqa: E402
import venue_server  # noqa: E402

folder, port, *more = sys.argv[1:]
matchdesk.STORE = run_desk.store_for(True, folder)
if not access.load()["operators"]:
    pin = next(p for p in iter(lambda: f"{secrets.randbelow(10**8):08d}", None) if not access.pin_problem(p))
    salt = secrets.token_hex(16)
    access.keep(dict(devices=[], operators=[
        dict(id=secrets.token_hex(8), name="Test Ana", salt=salt, scrypt=access.scramble(pin, salt))]))
    (Path(folder) / "pin.txt").write_text(pin)
venue_server.PRIVATE.append(ipaddress.ip_network("127.0.0.0/8"))
sys.argv = ["run_desk.py", "--simulation", "--data", folder, "--port", port, "--network", "127.0.0.2",
            "--subnet", "127.0.0.0/30", *(more or ["--plain-http"])]
run_desk.main()
