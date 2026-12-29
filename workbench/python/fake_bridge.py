"""A bridge on 127.0.0.1 with the stand-in for tia.exe behind it, for the extension's tests: a TIA project with two
PLCs that exist only in memory, the users "anna", an engineer, and "vera", a viewer (password "only for the test"). No TIA Portal, no PLC, no network. Prints {"url", "token", "home"}; ends with stdin.

    python fake_bridge.py
"""
import contextlib
import io
import json
import os
import sys


def main():
    os.environ["FAKE_PLCS"] = "2"
    from types import SimpleNamespace
    from bridge.plc import PlcService
    from bridge.activity import Activity
    from bridge.users import Users
    from test_editor_bridge import EditorBridgeTests
    adapter = {"id": "{sim}", "name": "PLCSIM", "description": "Siemens PLCSIM Virtual Ethernet Adapter", "mac": "02:00:00:00:00:01",
               "addresses": ["192.168.0.241/24"]}
    device = {"name": "plc-1", "ip": "192.168.0.1", "mac": "02:00:00:00:00:02", "type": "S7-1500", "role": "IO controller"}
    PlcService._dcp = staticmethod(lambda: SimpleNamespace(interfaces=lambda: [adapter], scan=lambda _: {"interface": adapter, "devices": [device]}))
    case = EditorBridgeTests("test_a_session_runs_on_the_bridges_pc")
    case.setUp()
    case.bridge.projects = lambda: [r"C:\Projects\Line1\Line1.ap21"]  # the one that the stand-in has
    case.bridge.users = Users(case.here / "users" / "bridge.users.json")
    case.bridge.users.set_password("anna", "only for the test", "engineer")
    case.bridge.users.set_password("vera", "only for the test", "viewer")
    case.bridge.activity = Activity(case.here / "users" / "activity")
    if os.environ.get("FAKE_EMPTY"):  # simulators without a program, as PLCSIM Advanced says it
        def empty(action, name):
            raise ValueError('Exception calling "Run" with "0" argument(s): "Error Code: -52, IsEmpty"\nAt C:\\x\\plcsim.ps1:22 char:13\n+ $plc.Run()')
        case.service._plcsim = empty
    try:
        print(json.dumps({"url": case.url, "token": case.token, "home": str(case.here)}), flush=True)
        with contextlib.redirect_stderr(io.StringIO()):
            sys.stdin.read()
    finally:
        case.tearDown()


if __name__ == "__main__":
    main()
