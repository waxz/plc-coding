import argparse
import sys
from pathlib import Path

from . import __doc__ as about, adapter_class, changed, connect, read_manifest


def show(report, folder):
    for entry in report.entries:
        print(entry)
    for line in report.done:
        print(f"  {line}", file=sys.stderr)
    log = report.save(folder)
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
    arguments = parser.parse_args(argv)
    folder = Path(arguments.folder)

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
        if arguments.step == "push":
            return show(adapter.push(folder, backup=not arguments.no_backup, force=arguments.force), folder)
        return show(adapter.compile(folder), folder)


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
