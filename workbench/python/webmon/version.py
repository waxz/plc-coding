"""Is what the PLC runs what the files say? Files -> TIA project -> PLC, both steps checked."""
import os
import socket
from pathlib import Path


def unpushed(root):
    """Files of the TIA source that were changed and not pushed to the project."""
    import project_sync
    if not root or not (Path(root) / ".tia-sync" / "manifest.json").exists():
        return []
    return project_sync.Folder(root).changed()


def adapters(address, found):
    """The PC interfaces that may lead to the address, the likeliest first."""
    network = address.rsplit(".", 1)[0] + "."
    near = [a for a in found if any(ip.startswith(network) for ip in a["addresses"])]
    ranked = sorted(near or found, key=lambda a: ("PLCSIM" not in a["description"], "Loopback" in a["description"]))
    return [a["description"] for a in ranked]


def configured(tia):
    """The IP addresses the project gives its PLC."""
    plcs = [p["name"] for p in tia.run("project", "info")["plcs"]]
    return [port["address"] for device in tia.run("devices") for item in device["items"] if item["name"] in plcs[:1]
            for port in item["addresses"]]


def answers(address):
    """Whether something serves S7 at the address."""
    try:
        socket.create_connection((address, 102), 3).close()
        return True
    except OSError:
        return False


def plc_differences(tia, address, found=None, reachable=answers, device=None):
    """(what differs between the open project and the PLC, None) or (None, why it cannot be said)."""
    from tia import TiaError
    from webmon import scan
    # TIA compares with the PLC at the address the project holds, whatever address it is given: the
    # comparison only says something about the PLC typed here when the two are the same one.
    if hasattr(tia, "plc_adapters"):  # through the bridge: the PLC is reached from the TIA PC, not from here
        found = tia.plc_adapters() if found is None else found
        reachable = lambda address: True  # noqa: E731 - TIA's own compare says whether it answers
    own = configured(tia)
    if address not in own:
        return None, (f"the project's PLC is configured for {', '.join(own) or 'no address'}, not {address}: "
                      "its version cannot be verified")
    if not reachable(address):
        return None, f"no PLC answers at {address}"
    failures = []
    for interface in adapters(address, found if found is not None else scan.interfaces())[:3]:
        try:
            result = tia.run("compare-online", "--interface", interface, "--trust-plc",
                             *(["--device", device] if device else []))
            return result["differences"], None
        except TiaError as error:
            failures.append(str(error).strip().splitlines()[-1])
    return None, "TIA cannot compare with the PLC: " + (failures[-1] if failures else "no network adapter")


def with_plc(rows, differences):
    """Adds to each row of a files/project comparison how the PLC stands: "same", "differs" or "unknown"."""
    if differences is None:
        for row in rows:
            row["plc"] = "unknown"
        return rows
    kind = lambda path: "tag" if "PLC tags" in path else "type" if "data types" in path else "block"
    left = {(kind(d["path"]), d["name"].split(" [")[0].lower()): d for d in differences}
    for row in rows:
        row["plc"] = "differs" if left.pop((row["kind"], row["name"].lower()), None) else "same"
    return rows + [{"file": None, "name": d["name"], "kind": what, "status": "same", "plc": "differs"}
                   for (what, _), d in left.items()]


def verify(project, address, root=None, found=None):
    """{"state": "match" | "mismatch" | "error", "address", "unpushed", "differences", "message"}"""
    from tia import session
    report = {"address": address, "unpushed": unpushed(root or os.environ.get("TIA_ROOT")), "differences": []}
    with session(project) as tia:
        differences, why = plc_differences(tia, address, found)
    if differences is None:
        return {**report, "state": "error", "message": why}
    report["differences"] = differences
    count = len(report["unpushed"]), len(differences)
    report["state"] = "mismatch" if any(count) else "match"
    report["message"] = ", ".join(text for text, n in ((f"{count[0]} file(s) not pushed to TIA", count[0]),
                                                      (f"{count[1]} object(s) differ between project and PLC", count[1])) if n)
    return report
