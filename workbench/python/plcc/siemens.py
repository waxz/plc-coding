"""Siemens TIA Portal adapter: tia.exe (Openness) does the work, sclang checks offline.

The session can be local (tia.Tia, on the Windows PC), over SSH (tia.remote.RemoteTia) or over HTTP
(bridge.client.HttpTia); they offer the same commands.
"""
import json
import re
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

    def push(self, folder, *, dry_run=False, backup=True, force=False, hardware=False):
        """Changed files into the project, then a compile, then a save. Refused when verify finds errors
        (unless force); nothing is saved when an import fails or TIA reports compile errors."""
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
        checked = self.verify(folder)
        if checked.errors and steps:
            for entry in checked.entries:
                if entry.severity == "error":
                    report.add("error" if not force else "warning", entry.text, file=entry.file, line=entry.line)
            if not force:
                report.add("error", f"push refused: verify found {checked.errors} errors; fix them, or push with --force")
                return report
        if dry_run or not steps:
            report.done += [f"would {kind}{' on ' + plc if plc else ''}: {', '.join(paths)}" for kind, _, plc, paths in steps] \
                or ["nothing changed since the pull"]
            return report
        self._open(manifest["project"])
        if backup:
            if hasattr(self.tia, "backup"):  # the bridge decides on the PC: reuse or archive, at most two per project
                found = self.tia.backup(manifest["project"])
                report.done.append(f"backup: backups/{found['backup']}" + ("" if found.get("made") else " (still current)"))
            else:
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
            compiled = Report("compile")
            for plc in manifest.get("plcs", []):
                self._compiled(folder, plc["name"], self.tia.plc(plc["name"]).compile(), compiled)
                if hardware:  # what a download with hardware will compile anyway: better known before the save
                    self._compiled(folder, plc["name"], self.tia.plc(plc["name"]).compile(hardware=True), compiled)
            if compiled.errors:
                report.entries += [e for e in compiled.entries if e.severity == "error"]
                raise TiaError(f"TIA reports {compiled.errors} compile errors")
            report.done.append("compiled without errors")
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

    def deploy(self, folder, device, interface, *, backup=True, force=False, **options):
        """push (verify, import, compile, save), then download through the bridge. PLCSIM goes ahead; a real
        PLC waits until a person confirms at the PC. Only over the HTTP bridge: locally, download stays
        with a person (human_only)."""
        report = self.push(folder, backup=backup, force=force, hardware=bool(options.get("hardware")))
        report.step = "deploy"
        if report.errors:
            report.add("error", "deploy stopped before the download: the push did not succeed")
            return report
        if not hasattr(self.tia, "download"):
            report.add("error", "deploy needs the HTTP bridge (--via https://...); locally a person downloads in TIA Portal")
            return report
        manifest = read_manifest(folder)
        self._open(manifest["project"])
        try:
            result = self.tia.download(device, interface, **options)
        except TiaError as error:
            report.add("error", f"download: {error}")
            return report
        target = next(iter((self.tia.notes or "").splitlines()), "")
        if isinstance(result, dict) and "messages" in result:  # TIA's download log, folded like compile messages
            self._compiled(folder, device, result, report)
        report.done.append(f"downloaded to {device} through {interface}{': ' + target if target else ''}")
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
    def compile(self, folder, hardware=False):
        manifest = read_manifest(folder)
        report = Report("compile")
        self._open(manifest["project"])
        for plc in manifest.get("plcs", []):
            self._compiled(folder, plc["name"], self.tia.plc(plc["name"]).compile(), report)
            if hardware:
                self._compiled(folder, plc["name"], self.tia.plc(plc["name"]).compile(hardware=True), report)
        return report

    def _compiled(self, folder, plc_name, result, report):
        """TIA's message tree (PLC > Program blocks > block > message) as one entry per real message,
        with the path as its object, and an SCL line (TIA counts from BEGIN) mapped to the source file."""
        messages = result.get("messages", [])
        path = []
        for n, message in enumerate(messages):
            depth, text = message.get("depth", 0), message.get("text", "").strip()
            del path[depth:]
            following = messages[n + 1].get("depth", 0) if n + 1 < len(messages) else -1
            if following > depth:  # a level of the tree, not a message
                path.append(text)
                continue
            state = str(message.get("state", "")).lower()
            if text.startswith("Compiling finished"):
                report.done.append(f"{plc_name}: {text}")
                continue
            severity = "error" if state == "error" else "warning" if state == "warning" else "info"
            where = {"object": " > ".join(path) or plc_name}
            numbered = SCL_LINE.match(text)
            if numbered and path:
                block = path[-1].split(" (")[0]
                located = scl_line(folder, plc_name, block, int(numbered.group(1)))
                if located:
                    where.update(file=located[0], line=located[1])
                    text = numbered.group(2)
            report.add(severity, text, **where)
        report.done.append(f"{plc_name}: {result.get('state')}, {result.get('errors', 0)} errors, "
                           f"{result.get('warnings', 0)} warnings")


SCL_LINE = re.compile(r"(\d+) (.+)$", re.S)


def scl_line(folder, plc_name, block, number):
    """(file in the folder, line) for line ``number`` of a block's body as TIA counts it (BEGIN is 1)."""
    for suffix in (".scl", ".db", ".udt"):
        relative = f"software/{plc_name}/src/{block}{suffix}"
        source = Path(folder) / relative
        if not source.is_file():
            continue
        lines = source.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        begin = next((i for i, line in enumerate(lines, 1) if re.match(r"\s*BEGIN\b", line, re.I)), None)
        if begin is not None and begin + number - 1 <= len(lines):
            return relative, begin + number - 1
    return None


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
