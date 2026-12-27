"""Builds the demo project of the web monitor and optionally downloads it to PLCSIM Advanced.

    python python/workflow_monitor_demo.py C:\\Temp\\monitor --download --trust-plc

The project switches PUT/GET on, which lets anyone who can reach the PLC read and write it,
without a login. Meant for a simulator; decide separately for a real PLC.
"""
import argparse
from pathlib import Path

from tia import Tia

SOURCES = Path(__file__).resolve().parent.parent / "examples" / "monitor"
CPU = "OrderNumber:6ES7 511-1AK02-0AB0/V2.8"


def main(name="MonitorDemo", sources=("Demo.scl",), tags=("IO.xml",), folder=SOURCES, doc=__doc__):
    parser = argparse.ArgumentParser(description=doc.splitlines()[0])
    parser.add_argument("directory", type=Path, help="new project folder")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--trust-plc", action="store_true", help="accept a certificate TIA does not know")
    parser.add_argument("--plc-ip", default="192.168.10.20")
    parser.add_argument("--interface", default="Siemens PLCSIM Virtual Ethernet Adapter")
    args = parser.parse_args()
    directory = args.directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)

    with Tia() as tia:
        print("Project:", tia.create_project(directory, name))
        tia.set_simulation(True)
        plc = tia.add_device(CPU, "PLC_1")
        plc.set_ip(args.plc_ip, mask="255.255.255.0")
        tia.run("device", "attribute", "ProtectionEnablePutGetCommunication", "true", "--device", "PLC_1")
        for table in tags:
            plc.tags.import_files(folder / table)
        plc.import_sources(*(folder / source for source in sources))
        for hardware in (True, False):
            result = plc.compile(hardware=hardware)
            print(f"{'Hardware' if hardware else 'Software'} compile: {result['errors']} error(s)")
            if result["errors"]:
                raise SystemExit("\n".join(m["text"] for m in result["messages"]))
        if args.download:
            result = plc.download("PN/IE", args.interface, confirm=True, target="1 X1", allow_stop=True,
                                  hardware=True, trust_plc=args.trust_plc)
            print(f"Download: {result['state']}, {result['errors']} error(s)")
            if result["errors"]:
                raise SystemExit("\n".join(m["text"] for m in result["messages"]))


if __name__ == "__main__":
    main()
