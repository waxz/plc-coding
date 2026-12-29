"""A TIA Portal session on another machine, over SSH: plc-coding runs anywhere, TIA Portal on Windows.

    from tia.remote import RemoteTia
    with RemoteTia("engineer@tia-pc", no_save=True) as tia:
        tia.run("project", "use", r"C:\\Projects\\Line1\\Line1.ap21")
        plc = tia.plc()
        plc.blocks.export("out/blocks")              # written there, fetched here
        plc.import_sources("Motor.scl")             # sent there first
        print(plc.compile()["errors"])

On the Windows machine an SSH key may only start ``tia.exe serve --remote --root ...``
(see docs/design/deploy.md, "Alternative: SSH"). That session refuses download, and accepts paths inside its roots only.
Files travel inside the same session ('file put|get|list|delete'), so no scp or shared folder
is needed. Paths on the Windows machine, such as projects, are given as they are written there.

    python -m tia.remote --host engineer@tia-pc info
    python -m tia.remote --host engineer@tia-pc pull C:\\Projects\\Line1\\Line1.ap21 ./line1
    python -m tia.remote --host engineer@tia-pc compile C:\\Projects\\Line1\\Line1.ap21 Motor.scl
"""
import argparse
import base64
import json
import os
import sys
import uuid
from pathlib import Path, PurePosixPath

from . import Tia, TiaError, _options

SSH = ("ssh", "-T", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30")


class RemoteTia(Tia):
    """A ``tia serve --remote`` on another machine. ``command`` replaces ssh and host (for tests)."""

    def __init__(self, host=None, project=None, *, exe="tia.exe", root=r"C:\tia-remote", ssh=SSH,
                 save=False, no_save=False, upgrade=False, command=None):
        if command is None:
            if not host:
                raise TiaError("RemoteTia needs a host, such as engineer@tia-pc")
            # With a forced command on the server these words are ignored; without one they start it.
            command = [*ssh, host, exe]
        self.root = root
        self.job = PurePosixPath("plc-coding") / uuid.uuid4().hex[:12]
        self._count = 0
        self._outgoing = []  # (remote folder or file, local path) of the running command
        super().__init__(project, save=save, no_save=no_save, upgrade=upgrade,
                         command=[*command, "--remote", "--root", root])
        self._lock = None

    # A project lock lives where the project is; serve on the Windows machine opens it once.
    def _unlock(self):
        pass

    def _there(self, path):
        return os.fspath(path)

    def _next(self, kind):
        self._count += 1
        return self.job / kind / str(self._count)

    def _send(self, path):
        """Uploads a file, or a folder with what is in it; returns where it is on the remote side."""
        local = Path(path)
        if not local.exists():
            raise TiaError(f"{local} does not exist", 2)
        target = self._next("in") / local.name
        files = [local] if local.is_file() else sorted(p for p in local.rglob("*") if p.is_file())
        self.run_many([("file", "put", str(target if local.is_file() else target / file.relative_to(local).as_posix()),
                        base64.b64encode(file.read_bytes()).decode("ascii")) for file in files])
        return str(target)

    def _receive(self, path):
        """Where the command writes on the remote side; fetched by _received into ``path``."""
        local = Path(path)
        target = self._next("out") / local.name
        self._outgoing.append((target, local))
        return str(target)

    def _received(self, data):
        outgoing, self._outgoing = self._outgoing, []
        mapping = {}
        for remote, local in outgoing:
            names = self.run("file", "list", str(remote))
            if names:  # a folder
                local.mkdir(parents=True, exist_ok=True)
                gets = [("file", "get", str(remote / PurePosixPath(name.replace("\\", "/")))) for name in names]
                for name, found in zip(names, self.run_many(gets)):
                    into = local / name.replace("\\", "/")
                    into.parent.mkdir(parents=True, exist_ok=True)
                    into.write_bytes(base64.b64decode(found["base64"]))
                    mapping[found["path"]] = str(into)
            else:  # a file
                try:
                    found = self.run("file", "get", str(remote))
                except TiaError:
                    continue
                local.parent.mkdir(parents=True, exist_ok=True)
                local.write_bytes(base64.b64decode(found["base64"]))
                mapping[found["path"]] = str(local)
            self.run("file", "delete", str(remote))
        return _localised(data, mapping)

    def close(self):
        try:
            self.run("file", "delete", str(self.job))  # what this session sent and left there
        except TiaError:
            pass
        super().close()


def _localised(data, mapping):
    """The result with each remote path that was fetched replaced by its local copy."""
    if isinstance(data, str):
        return mapping.get(data, data)
    if isinstance(data, list):
        return [_localised(d, mapping) for d in data]
    if isinstance(data, dict):
        return {k: _localised(v, mapping) for k, v in data.items()}
    return data


# ---- command line ----

def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m tia.remote", description=__doc__.split("\n\n")[0])
    parser.add_argument("--host", required=True, help="user@machine that runs TIA Portal")
    parser.add_argument("--exe", default="tia.exe", help="tia.exe on that machine (ignored with a forced command)")
    parser.add_argument("--root", default=r"C:\tia-remote", help="its working folder (ignored with a forced command)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("info", help="TIA Portal and Openness on the remote machine")
    pull = commands.add_parser("pull", help="export types, tag tables and blocks for the offline checker")
    pull.add_argument("project", help="the project, as a path on the remote machine")
    pull.add_argument("folder", help="local folder")
    pull.add_argument("--device")
    compile_ = commands.add_parser("compile", help="import sources into the project, compile, discard the changes")
    compile_.add_argument("project")
    compile_.add_argument("sources", nargs="+")
    compile_.add_argument("--device")
    arguments = parser.parse_args(argv)

    with RemoteTia(arguments.host, exe=arguments.exe, root=arguments.root, no_save=True) as tia:
        if arguments.command == "info":
            print(json.dumps(tia.info(), indent=2))
            return 0
        tia.run("project", "use", arguments.project)
        plc = tia.plc(arguments.device)
        if arguments.command == "pull":
            folder = Path(arguments.folder)
            for kind in ("types", "tags", "blocks"):
                written = getattr(plc, kind).export(folder / kind, check=False)
                print(f"{kind}: {len(written or [])} files", file=sys.stderr)
            return 0
        plc.import_sources(*arguments.sources)
        result = plc.compile()
        for message in result.get("messages", []):
            print(f"{'  ' * message.get('depth', 0)}{message.get('state', '')}: {message.get('text', '')}")
        print(f"{result.get('errors', 0)} errors, {result.get('warnings', 0)} warnings", file=sys.stderr)
        tia.run("project", "close")  # imported and compiled, not saved: closing drops it
        return 1 if result.get("errors") else 0


if __name__ == "__main__":
    sys.exit(main())
