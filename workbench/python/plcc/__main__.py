import argparse
import sys
from pathlib import Path

from . import __doc__ as about, adapter_class, changed, connect, read_manifest


def show(report, folder):
    for entry in report.entries:
        print(entry)
    for line in report.done:
        print(f"  {line}", file=sys.stderr)
    from . import unified
    log = report.save(Path(folder) / ".tia-sync" if unified.is_unified(folder) else folder)
    print(f"{report.step}: {report.errors} errors, {len(report.entries) - report.errors} other messages; log {log}",
          file=sys.stderr)
    return 1 if report.errors else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m plcc", description=about.split("\n\n")[0])
    steps = parser.add_subparsers(dest="step", required=True)
    pull = steps.add_parser("pull", help="project -> folder (hardware and software)")
    pull.add_argument("folder")
    pull.add_argument("--vendor", default="siemens")
    pull.add_argument("--project", required=True, help="the project, as a path where the vendor tool runs")
    pull.add_argument("--via", default="local", help="local | https://bridge | ssh:user@host")
    pull.add_argument("--layout", choices=("editor", "legacy"), default="editor",
                      help="editor (default): tia-project.json + tia-source/, as the VS Code extension; "
                           "legacy: plc-project.json + software/ (needed for ssh)")
    deploy = steps.add_parser("deploy", help="push, then download through the bridge (a real PLC: a person confirms at the PC)")
    deploy.add_argument("folder")
    deploy.add_argument("--device", help="the PLC, as named in the project (default: the folder's PLC)")
    deploy.add_argument("--interface", help="PC interface on the PC: PLCSIM, or an adapter's name "
                                            "(default: the target in commissioning/)")
    deploy.add_argument("--changes", action="store_true", help="only the changed software")
    deploy.add_argument("--hardware", action="store_true", help="hardware and software")
    deploy.add_argument("--allow-stop", action="store_true", help="the CPU may be stopped for the download")
    deploy.add_argument("--force", action="store_true")
    deploy.add_argument("--trust-plc", action="store_true",
                        help="accept a PLC certificate TIA does not know (a real PLC: shown to the person who confirms)")
    deploy.add_argument("--answer", action="append", default=[], metavar="QUESTION=CHOICE",
                        help="reply to a question TIA asks during the download, e.g. ResetModule=DeleteAll "
                             "(shown to the person who confirms a real PLC)")
    deploy.add_argument("--via")
    for name, text in (("verify", "check the folder offline"), ("status", "what changed since the pull"),
                       ("push", "changes -> project, after a backup"), ("compile", "compile in the vendor tool")):
        step = steps.add_parser(name, help=text)
        step.add_argument("folder")
        if name == "push":
            step.add_argument("--dry-run", action="store_true", help="only say what would be pushed")
            step.add_argument("--no-backup", action="store_true")
            step.add_argument("--force", action="store_true", help="push even when verify finds errors")
        if name in ("push", "compile"):
            step.add_argument("--via", help="instead of the one recorded at the pull")
        if name == "compile":
            step.add_argument("--hardware", action="store_true", help="the hardware configuration too")
    arguments = parser.parse_args(argv)
    folder = Path(arguments.folder)

    from . import unified
    if arguments.step == "pull" and arguments.layout == "editor":
        folder.mkdir(parents=True, exist_ok=True)
        return show(unified.pull(folder, arguments.project, arguments.via), folder)
    if arguments.step != "pull" and unified.is_unified(folder):
        return _unified(arguments, folder)
    if arguments.step == "deploy" and not (arguments.device and arguments.interface):
        parser.error("deploy on this layout needs --device and --interface")
    if arguments.step == "pull":
        folder.mkdir(parents=True, exist_ok=True)
        with connect(arguments.vendor, arguments.via) as adapter:
            return show(adapter.pull(folder, arguments.project), folder)
    manifest = read_manifest(folder)
    if arguments.step == "status":
        for kind, paths in changed(folder).items():
            for path in paths:
                print(f"{kind:8} {path}")
        return 0
    if arguments.step == "verify":
        return show(adapter_class(manifest["vendor"]).verify(folder), folder)
    via = arguments.via or manifest.get("via", "local")
    if arguments.step == "push" and arguments.dry_run:
        adapter = adapter_class(manifest["vendor"])(None, via=via)  # a plan needs no session
        return show(adapter.push(folder, dry_run=True), folder)
    with connect(manifest["vendor"], via) as adapter:
        if arguments.step == "deploy":
            return show(adapter.deploy(folder, arguments.device, arguments.interface, force=arguments.force,
                                       changes=arguments.changes, hardware=arguments.hardware,
                                       allow_stop=arguments.allow_stop,
                                       trust_plc=arguments.trust_plc,
                                       answers=dict(a.split("=", 1) for a in arguments.answer)), folder)
        if arguments.step == "push":
            return show(adapter.push(folder, backup=not arguments.no_backup, force=arguments.force), folder)
        return show(adapter.compile(folder, hardware=arguments.hardware), folder)


def _unified(arguments, folder):
    from . import unified
    if arguments.step == "status":
        for kind, paths in unified.status(folder).items():
            for path in paths:
                print(f"{kind:8} {path}")
        return 0
    if arguments.step == "verify":
        return show(unified.verify(folder), folder)
    via = getattr(arguments, "via", None) or unified.state(folder).get("via", "local")
    if arguments.step == "push":
        return show(unified.push(folder, via, dry_run=arguments.dry_run, backup=not arguments.no_backup,
                                 force=arguments.force), folder)
    if arguments.step == "compile":
        return show(unified.compile(folder, via, hardware=arguments.hardware), folder)
    return show(unified.deploy(folder, via, arguments.device, arguments.interface, force=arguments.force,
                               changes=arguments.changes, hardware=arguments.hardware, allow_stop=arguments.allow_stop,
                               trust_plc=arguments.trust_plc,
                               answers=dict(a.split("=", 1) for a in arguments.answer) or None), folder)


def run(argv=None):
    """main(), with the vendor tool's and the bridge's errors as one line instead of a traceback."""
    from tia import TiaError
    try:
        return main(argv)
    except TiaError as error:
        print(f"error: {error}", file=sys.stderr)
        return error.code or 1
    except (FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(run())
