"""Siemens TIA Portal adapter: tia.exe (Openness) does the work, sclang checks offline.

The session can be local (tia.Tia, on the Windows PC), over SSH (tia.remote.RemoteTia) or over HTTP
(bridge.client.HttpTia); they offer the same commands.
"""
import json
import shutil
import time
from pathlib import Path

from tia import TiaError

from .adapter import Adapter, Report, changed, read_manifest, write_manifest

SOURCE_KINDS = {"FB": ".scl", "FC": ".scl", "OB": ".scl", "GlobalDB": ".db", "InstanceDB": ".db", "ArrayDB": ".db"}
HARDWARE_OPS = {
    "add_device": ("type_identifier", "name"),
    "plug": ("device", "type_identifier", "name", "slot"),
    "ip": ("device", "address"),
    "attribute": ("device", "name", "value"),
}
SOURCE_ORDER = {".udt": 0, ".scl": 1, ".db": 2}  # data types before the blocks that use them, DBs last


class SiemensAdapter(Adapter):
    vendor = "siemens"

    def __init__(self, session, via="local"):
        self.tia = session
        self.via = via

    def close(self):
        self.tia.close()

    def _open(self, project):
        self.tia.run("project", "use", project)

    # ---- pull ----
    def pull(self, folder, project):
        folder = Path(folder)
        report = Report("pull")
        self._open(project)
        info = self.tia.project_info()
        for top in ("hardware", "software"):
            if (folder / top).exists():
                shutil.rmtree(folder / top)  # a pull replaces what an earlier pull wrote
        (folder / "hardware").mkdir(parents=True)
        (folder / "hardware" / "devices.json").write_text(json.dumps(self.tia.devices(), indent=1), encoding="utf-8")
        plcs = []
        for entry in info.get("plcs", []):
            name = entry["name"]
            plc = self.tia.plc(name)
            try:
                settings = self.tia.run("device", "attribute", "", "--device", name)
            except TiaError as error:
                settings = []
                report.add("warning", f"settings of {name} not read: {error}", object=name)
            (folder / "hardware" / f"{name}.settings.json").write_text(json.dumps(settings, indent=1), encoding="utf-8")
            base = folder / "software" / name
            listed = {}
            for kind in ("types", "tags", "blocks"):
                objects = getattr(plc, kind)
                listed[kind] = objects.list()
                objects.export(base / kind, check=False)
                report.done.append(f"{name}: {len(listed[kind])} {kind}")
            sources = [(t["name"], ".udt") for t in listed["types"]] + \
                      [(b["name"], SOURCE_KINDS[b.get("type")]) for b in listed["blocks"]
                       if b.get("type") in SOURCE_KINDS and not b.get("protected")
                       and (b.get("language") in ("SCL", "DB") or b.get("type") in ("GlobalDB", "InstanceDB", "ArrayDB"))]
            for object_name, suffix in sources:
                target = base / "src" / f"{object_name}{suffix}"
                try:
                    plc.export_source(target, object_name)
                except TiaError as error:
                    report.add("warning", f"no text source for {object_name}: {error}", object=object_name)
            plcs.append({**entry, **listed})
        write_manifest(folder, {"vendor": self.vendor, "adapter": "tia-cli", "project": project, "via": self.via,
                                "pulled": time.strftime("%Y-%m-%dT%H:%M:%S"), "name": info.get("name"), "plcs": plcs})
        return report

    # ---- verify (offline) ----
    @classmethod
    def verify(cls, folder):
        from sclang.audit import audit
        folder = Path(folder).resolve()
        report = Report("verify")
        result = audit([folder / "software"])
        for found in result["findings"]:
            path = Path(found["file"]).resolve()
            relative = path.relative_to(folder).as_posix() if path.is_relative_to(folder) else str(path)
            report.add(found["severity"], found["message"], file=relative, line=found["line"])
        for problem in hardware_problems(folder):
            report.add("error", problem, file="hardware/changes.json")
        report.done.append(f"{result['files']} files checked")
        return report

    # ---- push ----
    def plan(self, folder):
        """[(what, kind, plc, [paths])] to bring into the project, in order, and warnings."""
        folder = Path(folder)
        manifest = read_manifest(folder)
        diff = changed(folder)
        touched = diff["changed"] + diff["new"]
        steps, warnings = [], []
        if "hardware/changes.json" in touched:
            steps.append(("hardware", "hardware", None, ["hardware/changes.json"]))
        for plc in manifest.get("plcs", []):
            name = plc["name"]
            prefix = f"software/{name}/"
            mine = [p for p in touched if p.startswith(prefix)]
            sourced = {Path(p).stem.upper() for p in hashes_of(folder, prefix + "src/")}
            languages = {b["name"].upper(): b.get("language") for b in plc.get("blocks", [])}
            sources = sorted((p for p in mine if p.startswith(prefix + "src/")),
                             key=lambda p: (SOURCE_ORDER.get(Path(p).suffix.lower(), 9), p))
            types = [p for p in mine if p.startswith(prefix + "types/") and Path(p).stem.upper() not in sourced]
            tags = [p for p in mine if p.startswith(prefix + "tags/")]
            blocks = [p for p in mine if p.startswith(prefix + "blocks/")
                      and not (Path(p).stem.upper() in sourced and languages.get(Path(p).stem.upper()) in ("SCL", "DB", None))]
            for kind, paths in (("types", types), ("tags", tags), ("sources", sources), ("blocks", blocks)):
                if paths:
                    steps.append((kind, kind, name, paths))
        for path in diff["removed"]:
            warnings.append(f"{path} was removed here; nothing is deleted in the project: delete it in TIA Portal")
        return steps, warnings

    def push(self, folder, *, dry_run=False, backup=True):
        folder = Path(folder)
        report = Report("push")
        manifest = read_manifest(folder)
        steps, warnings = self.plan(folder)
        for warning in warnings:
            report.add("warning", warning)
        problems = hardware_problems(folder)
        if problems:
            for problem in problems:
                report.add("error", problem, file="hardware/changes.json")
            return report
        if dry_run or not steps:
            report.done += [f"would {kind}{' on ' + plc if plc else ''}: {', '.join(paths)}" for kind, _, plc, paths in steps] \
                or ["nothing changed since the pull"]
            return report
        self._open(manifest["project"])
        if backup:
            name = f"{manifest.get('name') or 'project'}-before-push-{time.strftime('%Y%m%d-%H%M%S')}"
            self.tia.archive_project("backups", name)
            report.done.append(f"backup: backups/{name}")
        try:
            for kind, _, plc_name, paths in steps:
                files = [folder / p for p in paths]
                if kind == "hardware":
                    self._hardware(folder / "hardware" / "changes.json", report)
                    continue
                plc = self.tia.plc(plc_name)
                if kind == "sources":
                    plc.import_sources(*files)
                else:
                    result = getattr(plc, kind).import_files(*files, check=False) or {}
                    for failure in result.get("failed", []):
                        report.add("error", f"{failure.get('file')}: {failure.get('error')}", object=plc_name)
                    if result.get("failed"):
                        raise TiaError("import failed")
                report.done.append(f"{kind} on {plc_name}: {len(files)} files")
        except TiaError as error:
            report.add("error", f"push stopped, nothing saved: {error}")
            try:
                self.tia.run("project", "close")  # drops what was imported before the failure
            except TiaError:
                pass
            return report
        self.tia.save_project()
        applied = folder / "hardware" / "changes.json"
        if applied.exists():
            (folder / "logs").mkdir(exist_ok=True)
            applied.rename(folder / "logs" / f"{time.strftime('%Y%m%d-%H%M%S')}-hardware-applied.json")
        write_manifest(folder, {k: v for k, v in manifest.items() if k != "files"})
        report.done.append("project saved")
        return report

    def _hardware(self, path, report):
        for op in json.loads(path.read_text(encoding="utf-8")):
            kind = op["op"]
            if kind == "add_device":
                self.tia.add_device(op["type_identifier"], op["name"], op.get("station"))
            elif kind == "plug":
                self.tia.plc(op["device"]).plug_module(op["type_identifier"], op["name"], str(op["slot"]))
            elif kind == "ip":
                self.tia.plc(op["device"]).set_ip(op["address"], op.get("mask"))
            elif kind == "attribute":
                self.tia.run("device", "attribute", op["name"], str(op["value"]), "--device", op["device"])
            report.done.append(f"hardware: {kind} {op.get('name') or op.get('address')}")

    # ---- compile ----
    def compile(self, folder):
        manifest = read_manifest(folder)
        report = Report("compile")
        self._open(manifest["project"])
        for plc in manifest.get("plcs", []):
            result = self.tia.plc(plc["name"]).compile()
            for message in result.get("messages", []):
                state = str(message.get("state", "")).lower()
                severity = "error" if state == "error" else "warning" if state == "warning" else "info"
                report.add(severity, message.get("text", ""), object=plc["name"])
            report.done.append(f"{plc['name']}: {result.get('state')}, {result.get('errors', 0)} errors, "
                               f"{result.get('warnings', 0)} warnings")
        return report


def hashes_of(folder, prefix):
    folder = Path(folder)
    return [p.relative_to(folder).as_posix() for p in (folder / prefix).rglob("*") if p.is_file()] \
        if (folder / prefix).exists() else []


def hardware_problems(folder):
    """What is wrong with hardware/changes.json, before anything is sent."""
    path = Path(folder) / "hardware" / "changes.json"
    if not path.exists():
        return []
    try:
        ops = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        return [f"not JSON: {error}"]
    if not isinstance(ops, list):
        return ["a list of changes is expected: [{\"op\": ...}, ...]"]
    problems = []
    for n, op in enumerate(ops, 1):
        kind = op.get("op") if isinstance(op, dict) else None
        if kind not in HARDWARE_OPS:
            problems.append(f"change {n}: op must be one of {', '.join(HARDWARE_OPS)}")
            continue
        missing = [k for k in HARDWARE_OPS[kind] if k not in op]
        if missing:
            problems.append(f"change {n} ({kind}): missing {', '.join(missing)}")
    return problems
