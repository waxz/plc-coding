"""What each user of the bridge may do. The bridge decides this, whatever the editor or a script shows or hides.

    viewer        looks: projects, sources, comparisons, a PLC's state and values
    engineer      also changes TIA projects, and starts, loads and writes simulators (PLCSIM)
    commissioner  also loads and writes real PLCs, and may confirm that from the editor

A role is what a user may ask for. Whether a person must confirm it is decided after that (bridge/plc.py), so a
commissioner's change to a PLC still waits for its confirmation.
"""
ROLES = ("viewer", "engineer", "commissioner")
SESSIONS = "plc-coding"


class NotAllowed(PermissionError):
    pass


def allows(role, needed):
    return role in ROLES and ROLES.index(role) >= ROLES.index(needed)


def for_target(kind):
    """The role for a change to a PLC: kind is "plcsim", or anything else for a real one."""
    return "engineer" if kind == "plcsim" else "commissioner"


def check(role, needed, who, what):
    if not allows(role, needed):
        raise NotAllowed(f"{who or 'the bridge token'} has the role {role or 'of nobody'}: {what} needs the role {needed}")


def _own_folder(path):
    parts = path.replace("\\", "/").split("/")
    return len(parts) > 1 and parts[0] == SESSIONS and ".." not in parts


def for_command(words):
    """The role that a tia command needs. Only what is known to look is a viewer's; anything else changes something."""
    rest = list(words[2:])
    while "--device" in rest:  # the one option that the looking commands below may carry besides their own
        at = rest.index("--device")
        if at + 1 >= len(rest) or rest[at + 1].startswith("--"):
            return "engineer"
        del rest[at:at + 2]
    head, action = words[0], words[1] if len(words) > 1 else ""
    looks = {
        "info": True,
        "interfaces": True,
        "devices": True,
        "catalog": True,
        "project": action in ("use", "close", "info") or action in ("languages", "simulation") and not rest,
        "units": action == "list",
        "device": action == "attribute" and len(rest) < 2 and not any(w.startswith("--") for w in rest),  # two: it sets
        "station": action in ("addresses", "inspect"),
        "network": action in ("list", "devices", "connections"),
        "technology": action == "list",
        "file": action in ("get", "list", "delete"),  # the bridge keeps these to the sessions' own folder
    }
    if head in ("blocks", "types", "tags", "watch"):
        looks[head] = action == "list" or action == "export" and bool(rest) and _own_folder(rest[0])
    if head == "source":
        looks[head] = action == "export" and bool(rest) and _own_folder(rest[0])
    return "viewer" if looks.get(head) is True else "engineer"
