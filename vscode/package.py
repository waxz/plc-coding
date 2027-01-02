"""Packs the extension into tia-scl-<version>.vsix, without npm or vsce.

    python package.py [--login-server https://login.example.com | --no-login-server] [--linked]

--login-server: the package needs activation: a user logs in at that server (login-server/), which gives a license.
PLC_LOGIN_SERVER does the same, and the address is remembered beside the key (login-server/.keys/) for the next time.
Without either it is the server in login-server.json, which holds its address and its public key: no secret, every
package has them. --no-login-server: a package without activation, for everybody who has it.

The package has the Python tools inside (tools/workbench and tools/softplc), so the installed extension needs neither
this repository nor a setting. --linked: without them, using this repository's, for work on the tools. A release is
built by scripts/build-extension.py, for each platform, with package.json's version; every other build counts one on. Install it with:  <editor>/bin/<editor>.cmd --install-extension tia-scl-<version>.vsix
"""
import argparse
import json
import os
import re
import subprocess
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
# every script of the extension by itself: one left out of a list would keep the installed extension from starting
FILES = [*sorted(f.name for f in HERE.glob("*.js")), *sorted(f"media/{f.name}" for f in (HERE / "media").iterdir() if f.is_file()),
         *sorted(f"guide/{f.name}" for f in (HERE / "guide").glob("*.md")), "vendor/plotly-basic.min.js", "vendor/plotly-LICENSE.txt", "package.json", "plc-project.schema.json", "icon.svg",
         "language-configuration.json", "scl.tmLanguage.json", "README.md"]

REPOSITORY = HERE.parent
TOOLS = ("workbench/python", "workbench/library", "softplc/softplc")  # they go into the package, side by side as here
# tests, stand-ins and demos: they need the repository
LEFT_OUT = re.compile(r"(^|/)(__pycache__/.*|[^/]*\.pyc|test_[^/]*|fake_[^/]*|testdata/.*|tests/.*|workflow_[^/]*|agent_probe\.py|example\.py)$")


def tools(release=False):
    """{path in the package: file} of the tools as they are here: what git knows and what is new and not ignored.
    Without git (a downloaded copy of the repository), every file of their folders.
    release: only what git knows."""
    try:
        said = subprocess.run(["git", "-C", str(REPOSITORY), "ls-files", "-z", "--cached", *([] if release else ["--others", "--exclude-standard"]), "--", *TOOLS],
                              capture_output=True, check=True).stdout.decode("utf-8")
        names = [name for name in said.split("\0") if name]
    except (OSError, subprocess.CalledProcessError):
        if release:
            raise SystemExit("a release is built from a git repository")
        names = [f.relative_to(REPOSITORY).as_posix() for folder in TOOLS for f in (REPOSITORY / folder).rglob("*") if f.is_file()]
    found = {f"tools/{name}": REPOSITORY / name for name in names if not LEFT_OUT.search(name) and (REPOSITORY / name).is_file()}
    for needed in ("tools/workbench/python/vscode_bridge.py", "tools/softplc/softplc/cpu.py"):
        if needed not in found:
            raise SystemExit(f"the package can't be built: {needed[6:]} is not there")
    return found


TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="json" ContentType="application/json"/><Default Extension="js" ContentType="application/javascript"/>
<Default Extension="md" ContentType="text/markdown"/><Default Extension="css" ContentType="text/css"/><Default Extension="txt" ContentType="text/plain"/><Default Extension="ttf" ContentType="font/ttf"/><Default Extension="svg" ContentType="image/svg+xml"/><Default Extension="vsixmanifest" ContentType="text/xml"/>
</Types>
"""

MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
<Metadata>
<Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}"/>
<DisplayName>{title}</DisplayName>
<Description xml:space="preserve">{description}</Description>
<Properties><Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}"/></Properties>
</Metadata>
<Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
<Dependencies/>
<Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/></Assets>
</PackageManifest>
"""


KEYS = HERE.parent / "login-server" / ".keys"
SHIPPED = HERE / "login-server.json"  # {server, key}


def activation(login_server, keys=KEYS, shipped=SHIPPED):
    """What license.js has to know: the server, and the public half of the key that it signs licenses with."""
    if not re.fullmatch(r"https://[^\s/]+/?", login_server):
        raise SystemExit("--login-server: an https address, without a path")
    known = json.loads(shipped.read_text(encoding="utf-8")) if shipped.exists() else {}
    if login_server.rstrip("/") == known.get("server"):
        return {"server": known["server"], "key": known["key"]}
    try:
        key = (keys / "license-public.txt").read_text(encoding="ascii").strip()
    except OSError:
        raise SystemExit("--login-server: the public key of that server is not on this machine: see login-server/README.md") from None
    if not re.fullmatch(r"[\w-]{43}", key):
        raise SystemExit(f"{keys / 'license-public.txt'} holds no public key")
    return {"server": login_server.rstrip("/"), "key": key}


BUILT = HERE / "build.json"  # {"version"} of the last build on this machine; git does not know it, so a pull is never in its way


def next_version(built=BUILT):
    """The version of the build that is made now: every one has its own, so that it can be told which one runs. It counts
    on from package.json's, which is changed for a release only. CI and releases build package.json's own."""
    own = json.loads((HERE / "package.json").read_text(encoding="utf-8"))["version"]
    if os.environ.get("CI"):
        return own
    base, last = [int(n) for n in own.split(".")], _last(built)
    at = max(base, last) if last[:2] == base[:2] else base
    return f"{at[0]}.{at[1]}.{at[2] + 1}"


def _last(built):
    try:
        return [int(n) for n in json.loads(built.read_text(encoding="utf-8"))["version"].split(".")]
    except (OSError, ValueError, KeyError):
        return []


def keep_version(version, made=None, built=BUILT):
    """Notes that this version was built. made: its package; the one of the build before it, beside it, goes."""
    last = ".".join(map(str, _last(built)))
    if made and last and last != version:
        Path(made).with_name(Path(made).name.replace(version, last)).unlink(missing_ok=True)
    built.write_text(json.dumps({"version": version}) + "\n", encoding="utf-8")


def build(folder=HERE, tools=HERE.parent / "workbench", needs=None, bundle=None, platform="", version=None):
    """needs: what activation() gave; None: no activation.
    bundle: {path in the package: file}, the tools themselves; "tools" is then the place of theirs in the package.
    platform: the only one it installs on, as VS Code names it (linux-x64, win32-x64).
    version: next_version(); None: package.json's."""
    written = (HERE / "package.json").read_text(encoding="utf-8")
    package = json.loads(written)
    if version:
        written = written.replace(f'"version": "{package["version"]}"', f'"version": "{version}"', 1)
        package["version"] = version
        if json.loads(written)["version"] != version:
            raise SystemExit("package.json has no place for the version")
    values = {"name": package["name"], "version": package["version"], "publisher": package["publisher"],
              "title": package["displayName"], "description": package["description"],
              "engine": package["engines"]["vscode"]}
    target = Path(folder) / f"{package['name']}-{package['version']}.vsix"
    types, manifest = TYPES, MANIFEST.format(**{k: escape(v, {'"': "&quot;"}) for k, v in values.items()})
    if platform:
        manifest = manifest.replace('Language="en-US"', f'Language="en-US" TargetPlatform="{platform}"')
    more = sorted({Path(name).suffix[1:] for name in bundle or {}} - set(re.findall(r'Extension="(\w+)"', TYPES)) - {""})
    types = types.replace("</Types>", "".join(f'<Default Extension="{e}" ContentType="application/octet-stream"/>' for e in more) + "</Types>")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("[Content_Types].xml", types)
        out.writestr("extension.vsixmanifest", manifest)
        for name, file in (bundle or {}).items():
            out.write(file, f"extension/{name}")
        for name in FILES:
            if name == "license.js" and needs:
                text = (HERE / name).read_text(encoding="utf-8")
                if text.count("const BUILD = null;") != 1:
                    raise SystemExit("license.js has no place for the login server")
                out.writestr(f"extension/{name}", text.replace("const BUILD = null;", f"const BUILD = {json.dumps(needs)};"))
                continue
            if name == "package.json":
                out.writestr(f"extension/{name}", written)
                continue
            out.write(HERE / name, f"extension/{name}")
        out.writestr("extension/installed.json", json.dumps({"tools": Path(tools).as_posix() if bundle else str(tools),
                                                             "version": package["version"], "built": time.strftime("%Y-%m-%d %H:%M:%S")}))
    return target


def needed(server="", none=False, keys=KEYS, shipped=SHIPPED):
    """activation() for the server given, for PLC_LOGIN_SERVER, for the one of the last time, or for the
    one in login-server.json; None without any."""
    kept = keys / "server.txt"
    if none:
        kept.unlink(missing_ok=True)
        return None
    server = server or os.environ.get("PLC_LOGIN_SERVER", "") or (kept.read_text(encoding="utf-8").strip() if kept.exists() else "")
    if not server:
        if not shipped.exists():
            return None
        server = json.loads(shipped.read_text(encoding="utf-8"))["server"]
    needs = activation(server, keys, shipped)
    keys.mkdir(parents=True, exist_ok=True)
    kept.write_text(needs["server"], encoding="utf-8")
    return needs


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    options.add_argument("--login-server", default="")
    options.add_argument("--no-login-server", action="store_true", help="no activation")
    options.add_argument("--linked", action="store_true", help="without the tools: the extension uses this repository's")
    given = options.parse_args()
    inside = {} if given.linked else {"tools": "tools/workbench", "bundle": tools()}
    version = next_version()
    made = build(needs=needed(given.login_server, given.no_login_server), version=version, **inside)
    keep_version(version, made)
    print(made)
