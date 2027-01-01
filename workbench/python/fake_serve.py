"""Stands in for 'tia.exe serve --remote --root <dir>' in tests: a small project in memory, files inside
the root, download refused, paths outside the root or with ".." refused, as in src/Remote.cs.

    python fake_serve.py --remote --root <dir> serve [--no-save]

Every request is logged to <root>/requests.log. FAKE_COMPILE_ERRORS=n makes compile report n errors.
"""
import base64
import json
import os
import shutil
import sys

argv = sys.argv[1:]
root = os.path.abspath(argv[argv.index("--root") + 1].split(";")[0]) if "--root" in argv else os.getcwd()
os.makedirs(root, exist_ok=True)
log = open(os.path.join(root, "requests.log"), "a", encoding="utf-8")

PROJECT = {"name": "Line1", "path": r"C:\Projects\Line1\Line1.ap21", "modified": False,
           "plcs": [{"name": "PLC_1", "station": "S1", "type_identifier": "OrderNumber:6ES7 511-1AK02-0AB0/V3.0"}]}
DEVICES = [{"name": "S1", "type_identifier": "System:Device.S71500", "items": [
    {"name": "PLC_1", "type_identifier": "OrderNumber:6ES7 511-1AK02-0AB0/V3.0", "slot": 1,
     "addresses": [{"port": "PROFINET interface_1", "address": "192.168.0.1", "mask": "255.255.255.0"}]}]}]
ATTRIBUTES = [{"item": "PLC_1", "name": "ProtectionEnablePutGetCommunication", "value": "False", "boolean": True, "writable": True},
              {"item": "PLC_1", "name": "OpcUaPurchasedLicense", "value": "0", "boolean": False, "writable": True},
              {"item": "OPC UA_1", "name": "OpcUaServer", "value": "False", "boolean": True, "writable": True},
              {"item": "OPC UA_1", "name": "OpcUaApplicationName", "value": "PLC_1", "boolean": False, "writable": False}]
BLOCKS = [{"name": "Motor", "folder": "", "type": "FB", "number": 1, "language": "SCL", "consistent": True, "protected": False},
          {"name": "Conveyor", "folder": "Lines", "type": "FB", "number": 2, "language": "LAD", "consistent": True, "protected": False},
          {"name": "Motor_DB", "folder": "", "type": "InstanceDB", "number": 1, "language": "DB", "consistent": True, "protected": False}]
TYPES = [{"name": "MotorStatus", "folder": "", "consistent": True}]
TAGS = [{"name": "IO", "folder": "", "tags": 2}]
SOURCES = {"Motor": 'FUNCTION_BLOCK "Motor"\nVERSION : 0.1\n   VAR_INPUT\n      start : Bool;\n   END_VAR\nBEGIN\nEND_FUNCTION_BLOCK\n',
           "Motor_DB": 'DATA_BLOCK "Motor_DB"\nVERSION : 0.1\n"Motor"\nBEGIN\nEND_DATA_BLOCK\n',
           "MotorStatus": 'TYPE "MotorStatus"\nVERSION : 0.1\n   STRUCT\n      running : Bool;\n   END_STRUCT;\nEND_TYPE\n'}
if os.environ.get("FAKE_PLCS") == "2":
    PROJECT["plcs"].append({"name": "PLC_2", "station": "S2", "type_identifier": PROJECT["plcs"][0]["type_identifier"]})
    DEVICES.append({"name": "S2", "type_identifier": "System:Device.S71500", "items": [
        {**DEVICES[0]["items"][0], "name": "PLC_2",
         "addresses": [{"port": "PROFINET interface_1", "address": "192.168.0.2", "mask": "255.255.255.0"}]}]})
IO = [{"place": "0/2", "item": "DQ 8", "io": "Output", "start": 2, "length": 8}]
TECHNOLOGY = [{"name": "Axis_1", "folder": "", "type": "TO_PositioningAxis", "version": "6.0", "number": 7,
               "parameters": [{"name": "Actor.Type", "value": "2"}]}]
WATCH = [{"name": "Motor watch", "folder": "", "entries": 3}]
LISTS = {"blocks": BLOCKS, "types": TYPES, "tags": TAGS, "watch": WATCH}


def inside(word):
    if ".." in word.replace("\\", "/").split("/"):
        raise ValueError(f"'{word}': '..' is not allowed in a remote session")
    full = os.path.abspath(os.path.join(root, word))
    if not (full + os.sep).startswith(root + os.sep):
        raise ValueError(f"'{word}' is outside the folders this remote session may use")
    return full


def positional(words):
    out, skip = [], False
    for w in words:
        if skip:
            skip = False
        elif w.startswith("--"):
            skip = w not in ("--keep", "--with-deps", "--hardware", "--with-offsets")
        else:
            out.append(w)
    return out


CONNECTIONS = []
SUBNETS = {}  # PLC -> its subnet: none at first, as in a new TIA project
OWN = {}  # the project's blocks and sources, while an upload is open


def opened(name):
    """An upload whose PLC runs something else than the project has, while the file "plc-differs" is in the root."""
    if OWN:
        BLOCKS[:], TAKEN = OWN.pop("blocks"), OWN.pop("sources")
        SOURCES.clear()
        SOURCES.update(TAKEN)
    if "Upload_" in name and os.path.exists(os.path.join(root, "plc-differs")):
        OWN.update(blocks=list(BLOCKS), sources=dict(SOURCES))
        SOURCES["Motor"] = SOURCES["Motor"].replace("start : Bool", "go : Bool")
        SOURCES["Extra"] = 'FUNCTION "Extra" : Void\nVERSION : 0.1\nBEGIN\nEND_FUNCTION\n'
        BLOCKS[:] = [b for b in BLOCKS if b["name"] != "Conveyor"] + [{**BLOCKS[0], "name": "Extra", "type": "FC", "number": 3}]


def handle(words):
    if words[0] == "project" and words[1] in ("use", "close"):
        opened(" ".join(words[2:]))
    if words[0] == "download" and "--allow-download" not in argv:
        raise ValueError("download is not available in a remote session: a person downloads at this machine")
    if words[0] == "download":
        return {"downloaded": True, "words": words, "state": "Success", "errors": 0, "warnings": 0, "messages": []}
    if words[0] == "upload":
        return {"state": "Success", "errors": 0, "warnings": 0, "messages": []}
    for w in words:
        if w.startswith("/") or ".." in w.replace("\\", "/").split("/"):
            inside(w)
    plain = positional(words)
    if words[0] == "file":
        path = inside(words[2])
        if words[1] == "put":
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as out:
                out.write(base64.b64decode(words[3]))
            return {"path": path, "bytes": os.path.getsize(path)}
        if words[1] == "get":
            with open(path, "rb") as file:
                return {"path": path, "base64": base64.b64encode(file.read()).decode()}
        if words[1] == "list":
            return [os.path.relpath(os.path.join(d, f), path) for d, _, fs in os.walk(path) for f in fs] \
                if os.path.isdir(path) else []
        if words[1] == "delete":
            if os.path.isdir(path):
                shutil.rmtree(path)
            elif os.path.exists(path):
                os.remove(path)
            return None
    if words[0] == "info":
        return {"api": "V21", "fake": True}
    if words[0] == "project":
        if words[1] == "simulation":
            return {"enabled": False}
        if words[1] == "retrieve":
            return f"{plain[3]}\\Line1\\Line1.ap21"
        if words[1] == "archive":  # project archive <folder> <name>: TIA writes <name>.zap21 there
            folder = inside(plain[2])
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, plain[3] + ".zap21"), "w") as out:
                out.write("archive")
            return out.name
        if words[1] == "languages":
            return ["en-US", *words[2:]]
        if words[1] == "new":
            return f"{plain[2]}\\{plain[3]}\\{plain[3]}.ap21"
        return PROJECT if words[1] == "info" else None
    if words[0] == "compare-online":
        return {"identical": True, "differences": []}
    if words[:2] == ["network", "list"]:
        return [{"plc": p["name"], "interface": 1, "subnet": SUBNETS.get(p["name"]), "io_system": None, "connected_to": None,
                 "device_number": None, "areas": []} for p in PROJECT["plcs"]]
    if words[:2] == ["network", "subnet"]:
        SUBNETS[plain[2].split("/")[0]] = plain[3]
        return None
    if words[:2] == ["network", "connections"]:
        if os.environ.get("FAKE_OLD_TOOL"):
            raise ValueError("network list|devices|subnet|iosystem|connect|area|start")
        return CONNECTIONS
    if words[:2] == ["network", "s7"]:
        CONNECTIONS.append({"plc": plain[2], "id": plain[4], "name": "S7_Connection_1", "partner": plain[3], "rack": 0, "slot": 1})
        return CONNECTIONS[-1]
    if words[0] == "devices":
        return DEVICES
    if words[:2] == ["device", "setting"]:  # one item's: item name value
        hit = [a for a in ATTRIBUTES if (a["item"], a["name"]) == (plain[2], plain[3])]
        if not hit:
            raise ValueError(f"{plain[2]} has no setting {plain[3]}")
        hit[0]["value"] = plain[4]
        return hit
    if words[:2] == ["station", "io"]:  # TIA gives a new module the next free address; [place, io, start, length]
        for word in plain[3:]:
            place, io, start = word.split("=")
            next(a for a in IO if (a["place"], a["io"]) == (place, io))["start"] = int(start)
        return {"addresses": IO, "refused": []}
    if words[:2] == ["technology", "list"]:
        return TECHNOLOGY
    if words[:2] == ["technology", "set"]:
        return {"made": True, "refused": []}
    if words[0] == "device":
        if words[1] == "attribute" and len(plain) >= 4:  # set: name value
            hit = [a for a in ATTRIBUTES if a["name"] == plain[2]]
            if not hit:
                raise ValueError(f"No setting matches '{plain[2]}'")
            for a in hit:
                a["value"] = plain[3]
            return hit
        return ATTRIBUTES if words[1] == "attribute" else None
    if words[0] in LISTS and words[1] == "list":
        return LISTS[words[0]]
    if words[0] in LISTS and words[1] == "export":
        folder = inside(plain[2])
        os.makedirs(folder, exist_ok=True)
        written = []
        for item in LISTS[words[0]]:
            out = os.path.join(folder, item["name"] + ".xml")
            with open(out, "w", encoding="utf-8") as file:
                file.write(f"<Document><!-- {words[0]} {item['name']} --></Document>")
            written.append(out)
        return written
    if words[0] in LISTS and words[1] == "delete":
        LISTS[words[0]][:] = [o for o in LISTS[words[0]] if o["name"] != plain[2]]
        return None
    if words[0] in LISTS and words[1] == "import":
        return {"imported": [os.path.basename(inside(w)) for w in plain[2:]], "failed": []}
    if words[:2] == ["source", "export"]:
        out = inside(plain[2])
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as file:
            file.write("".join(SOURCES.get(name, "") for name in plain[3:]))
        return None
    if words[:2] == ["source", "import"]:
        return {"read": [open(inside(w), encoding="utf-8").read() for w in plain[2:]]}
    if words[0] == "compile":
        errors = int(os.environ.get("FAKE_COMPILE_ERRORS", "0"))
        # the shape TIA V21 gives (seen on a real project): a tree, each level marked with the worst state below it
        state = "Error" if errors else "Information"
        messages = [{"state": state, "text": "PLC_1", "depth": 0}, {"state": state, "text": "Program blocks", "depth": 1},
                    {"state": state, "text": "Motor (FB1)", "depth": 2}]
        messages += [{"state": "Error", "text": f"{n + 2} Tag #x not defined.", "depth": 3} for n in range(errors)]
        if not errors:
            messages.append({"state": "Information", "text": "Block was successfully compiled.", "depth": 3})
        messages.append({"state": state, "text": f"Compiling finished (errors: {errors}; warnings: 0)", "depth": 0})
        return {"state": "Error" if errors else "Success", "errors": errors, "warnings": 0, "messages": messages}
    raise ValueError(f"the stand-in does not know '{' '.join(words[:2])}'")


for line in sys.stdin:
    words = json.loads(line)
    log.write(json.dumps(words if words[0] == "download" else words[:3]) + "\n")  # which options went to a PLC matters
    log.flush()
    code, data, err = 0, None, ""
    try:
        data = handle(words)
        if words[0] == "compile" and data["errors"]:
            code = 1
    except (ValueError, OSError, IndexError) as error:
        code, err = 2, str(error)
    print("\x1e" + json.dumps({"code": code, "out": "", "err": err, "data": data}), flush=True)
