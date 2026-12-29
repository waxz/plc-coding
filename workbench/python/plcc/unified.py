"""plcc on the editor's layout (docs/design/project-as-code.md): one folder format for the VS Code extension and
for plcc, so a folder pulled by one can be pushed by the other.

    tia-project.json                 project, PLC, block numbers
    hardware/<station>.json          the station: CPU, modules, every writable setting
    commissioning/<PLC>.json         interfaces, the target PLC
    tia-source/<PLC>/blocks|types|tags|watch
    .tia-sync/                       pull and push state, out of git; plcc.json: where the project is, via

The work is done by the engine the extension uses (tia_project, project_sync); plcc adds the offline
verify before a push, the reports and logs, and deploy through the bridge.
"""
import contextlib
import json
import os
import time
from pathlib import Path

from .adapter import Report

CONFIG = "tia-project.json"
STATE = Path(".tia-sync") / "plcc.json"


def is_unified(folder):
    return (Path(folder) / CONFIG).is_file()


def state(folder):
    path = Path(folder) / STATE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _remember(folder, **values):
    path = Path(folder) / STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**state(folder), **values}, indent=1), encoding="utf-8")


@contextlib.contextmanager
def routed(via):
    """tia.session() goes where --via says: the bridge (PLC_BRIDGE_URL) or the TIA Portal on this PC."""
    if via.startswith("ssh:"):
        raise ValueError("the editor's layout works locally or through the bridge (https://...), not over ssh")
    if not (via == "local" or via.startswith(("https://", "http://"))):
        raise ValueError(f"--via: local or https://host, not '{via}'")
    before = os.environ.get("PLC_BRIDGE_URL")
    os.environ["PLC_BRIDGE_URL"] = "" if via == "local" else via
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("PLC_BRIDGE_URL", None)
        else:
            os.environ["PLC_BRIDGE_URL"] = before


def _plc(folder):
    config = json.loads((Path(folder) / CONFIG).read_text(encoding="utf-8-sig"))
    if "plcs" in config:
        raise ValueError(f"{folder}: plcc handles a folder with one PLC; this one has {len(config['plcs'])}")
    return config["plc"]["name"]


def source_root(folder):
    return Path(folder) / "tia-source" / _plc(folder)


# ---- the steps ----
def pull(folder, project, via, say=lambda text: None):
    import project_sync
    import tia_project
    from tia import session
    folder = Path(folder)
    report = Report("pull")
    with routed(via):
        summary = tia_project.capture(project, folder, say)
        report.done.append(f"{CONFIG}, {summary['hardware']}, {summary['commissioning']}")
        with session(project) as tia:
            pulled = project_sync.pull(tia, folder, None, say)
    for key in ("added", "updated", "kept", "gone"):
        if pulled.get(key):
            report.done.append(f"{key}: {len(pulled[key])}")
    for conflict in pulled.get("conflicts", []):
        report.add("warning", "changed here and in TIA Portal: both kept, see .tia-sync/theirs", file=conflict)
    for skipped in pulled.get("skipped", []):
        report.add("warning", f"not pulled: {skipped}")
    _remember(folder, vendor="siemens", project=str(project), via=via,
              pulled=time.strftime("%Y-%m-%dT%H:%M:%S"))
    return report


def status(folder):
    import project_sync
    found = project_sync.Folder(folder)
    return {"changed": sorted(found.changed()), "new": [], "removed": sorted(found.deleted())}


def verify(folder):
    """Offline: the language server's checks over tia-source/, and the hardware file's shape."""
    from sclang.audit import audit
    folder = Path(folder).resolve()
    report = Report("verify")
    result = audit([folder / "tia-source"])
    for found in result["findings"]:
        path = Path(found["file"]).resolve()
        relative = path.relative_to(folder).as_posix() if path.is_relative_to(folder) else str(path)
        report.add(found["severity"], found["message"], file=relative, line=found["line"])
    import tia_project
    try:
        hardware = tia_project.hardware_of(folder)
    except ValueError as error:
        report.add("error", f"hardware file: {error}")
        hardware = None
    if hardware is not None and not isinstance(hardware.get("settings", {}), dict):
        report.add("error", "settings must be {item: {setting: value}}", file=tia_project.load(folder).get("hardware"))
    report.done.append(f"{result['files']} files checked")
    return report


def push(folder, via, *, dry_run=False, backup=True, force=False):
    """Changed files into the project after the offline verify and a backup; saved only when TIA compiles
    them without errors (project_sync.push)."""
    import project_sync
    from tia import session
    folder = Path(folder)
    report = Report("push")
    changes = status(folder)
    wanted = changes["changed"] + changes["removed"]
    if not wanted:
        report.done.append("nothing changed since the pull")
        return report
    checked = verify(folder)
    if checked.errors and not force:
        report.entries += [e for e in checked.entries if e.severity == "error"]
        report.add("error", f"push refused: verify found {checked.errors} errors; fix them, or push with --force")
        return report
    if dry_run:
        report.done += [f"would push: {path}" for path in sorted(wanted, key=lambda r: (project_sync.order(r), r))]
        return report
    project = _project(folder)
    import backups
    with routed(via), session(project) as tia:
        if not backup:
            keep = _no_backup
        elif hasattr(tia, "download"):  # the bridge keeps two per project on the PC
            keep = lambda name, say: backups.on_the_pc(tia, name, say)  # noqa: E731
        else:
            keep = backups.before
        outcome = project_sync.push(tia, folder, None, project, lambda text: report.done.append(text), keep)
    for conflict in outcome.get("conflicts", []):
        report.add("error", "changed in TIA Portal since the pull: pull first, or push from the editor with overwrite",
                   file=conflict)
    for found in outcome.get("findings", []):
        report.add(found.get("severity", "error"), found.get("message", ""), file=_relative(folder, found.get("file")) or "",
                   line=found.get("line") or 0)
    if outcome.get("errors") and not any(e.severity == "error" for e in report.entries):
        report.add("error", f"TIA reports {outcome['errors']} compile errors")
    report.done.append("project saved" if outcome.get("saved") else "nothing saved")
    return report


def compile(folder, via, hardware=False):
    from tia import session
    report = Report("compile")
    with routed(via), session(_project(folder)) as tia:
        plc = tia.plc(_plc(folder))
        for whole in ((False, True) if hardware else (False,)):
            result = plc.compile(hardware=whole) if whole else plc.compile()
            _messages(folder, result, report)
    return report


def deploy(folder, via, device, interface, *, force=False, **options):
    """push, then download through the bridge: every PLC (PLCSIM too) waits for a person to confirm."""
    from tia import TiaError, session
    report = push(folder, via, force=force)
    report.step = "deploy"
    if report.errors:
        report.add("error", "deploy stopped before the download: the push did not succeed")
        return report
    if not via.startswith(("https://", "http://")):
        report.add("error", "deploy needs the HTTP bridge (--via https://...); locally a person downloads in TIA Portal")
        return report
    target = (_commissioning(folder).get("target") or {})
    options.setdefault("target", target.get("ip"))
    options = {k: v for k, v in options.items() if v is not None}
    with routed(via), session(_project(folder)) as tia:
        try:
            result = tia.download(device or _plc(folder), interface or target.get("pcInterface"), **options)
        except TiaError as error:
            report.add("error", f"download: {error}")
            return report
        notes = next(iter((tia.notes or "").splitlines()), "")
    if isinstance(result, dict):
        _messages(folder, result, report)
    report.done.append(f"downloaded to {device or _plc(folder)}{': ' + notes if notes else ''}")
    return report


# ---- helpers ----
def _project(folder):
    project = state(folder).get("project")
    if not project:
        raise ValueError(f"{folder}: not pulled by plcc on this machine; pull it once with --project")
    return project


def _commissioning(folder):
    import tia_project
    return tia_project.commissioning_of(folder)


@contextlib.contextmanager
def _no_backup(project, say):
    import backups
    yield backups.Guard()


def _relative(folder, file):
    if not file:
        return None
    path = Path(file)
    try:
        return path.resolve().relative_to(Path(folder).resolve()).as_posix()
    except ValueError:
        return str(file)


def _messages(folder, result, report):
    from vscode_bridge import begin_lines, findings
    sources = list(source_root(folder).rglob("*.scl")) + list(source_root(folder).rglob("*.db")) \
        + list(source_root(folder).rglob("*.udt"))
    for found in findings(result.get("messages", []), begin_lines(sources)):
        if "Compiling finished" in found.get("message", ""):
            report.done.append(found["message"])
            continue
        report.add(found.get("severity", "info"), found["message"], file=_relative(folder, found.get("file")) or "",
                   line=found.get("line") or 0)
    report.done.append(f"{result.get('state')}, {result.get('errors', 0)} errors, {result.get('warnings', 0)} warnings")
