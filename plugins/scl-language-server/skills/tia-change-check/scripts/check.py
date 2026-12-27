"""The whole-folder offline check of a TIA source folder, with the sclang this plugin carries: every SCL
source, LAD/FBD block and tag table at once, and what only shows across files (duplicate names, tags that
share memory, two writers of one output).

    python check.py [FOLDER] [--json]          exit code 1 when there are errors

A folder pulled by the plc-coding editor or plcc (tia-project.json) is checked in its tia-source/.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # the plugin root, which holds sclang
from sclang.audit import audit  # noqa: E402


def main(argv):
    as_json = "--json" in argv
    args = [a for a in argv if a != "--json"]
    folder = Path(args[0] if args else ".").resolve()
    root = folder / "tia-source" if (folder / "tia-project.json").is_file() and (folder / "tia-source").is_dir() else folder
    result = audit([root])
    findings = sorted(result["findings"], key=lambda f: (f["severity"] != "error", f["file"], f["line"]))
    errors = sum(f["severity"] == "error" for f in findings)
    if as_json:
        print(json.dumps({"folder": str(root), "files": result["files"], "errors": errors, "findings": findings}, indent=1))
    else:
        for f in findings:
            try:
                shown = Path(f["file"]).resolve().relative_to(root)
            except ValueError:
                shown = f["file"]
            print(f"{shown}:{f['line']}:{f['column']}: {f['severity']}: {f['message']}")
        print(f"{result['files']} files in {root}: {errors} errors, {len(findings) - errors} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
