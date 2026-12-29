"""Packs the extension into tia-scl-<version>.vsix, without npm or vsce.

    python package.py [--login-server https://login.example.com | --no-login-server]

--login-server: the package needs activation: a user logs in at that server (login-server/), which gives a license.
PLC_LOGIN_SERVER does the same, and the address is remembered beside the key (login-server/.keys/) for the next time.
Without one, the package works for everybody who has it.

The package remembers where the tools are (this repository), so the installed extension needs no
setting. Install it with:  <editor>/bin/<editor>.cmd --install-extension tia-scl-<version>.vsix
"""
import argparse
import json
import os
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
# every script of the extension by itself: one left out of a list would keep the installed extension from starting
FILES = [*sorted(f.name for f in HERE.glob("*.js")), *sorted(f"media/{f.name}" for f in (HERE / "media").iterdir() if f.is_file()),
         "vendor/plotly-basic.min.js", "vendor/plotly-LICENSE.txt", "package.json", "plc-project.schema.json", "icon.svg",
         "language-configuration.json", "scl.tmLanguage.json", "README.md"]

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


def activation(login_server, keys=KEYS):
    """What license.js has to know: the server, and the public half of the key that it signs licenses with."""
    if not re.fullmatch(r"https://[^\s/]+/?", login_server):
        raise SystemExit("--login-server: an https address, without a path")
    try:
        key = (keys / "license-public.txt").read_text(encoding="ascii").strip()
    except OSError:
        raise SystemExit("--login-server: there is no license key yet: make it first, see login-server/README.md") from None
    if not re.fullmatch(r"[\w-]{43}", key):
        raise SystemExit(f"{keys / 'license-public.txt'} holds no public key")
    return {"server": login_server.rstrip("/"), "key": key}


def build(folder=HERE, tools=HERE.parent / "workbench", needs=None):
    """needs: what activation() gave; None: no activation."""
    package = json.loads((HERE / "package.json").read_text(encoding="utf-8"))
    values = {"name": package["name"], "version": package["version"], "publisher": package["publisher"],
              "title": package["displayName"], "description": package["description"],
              "engine": package["engines"]["vscode"]}
    target = Path(folder) / f"{package['name']}-{package['version']}.vsix"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("[Content_Types].xml", TYPES)
        out.writestr("extension.vsixmanifest", MANIFEST.format(**{k: escape(v, {'"': "&quot;"}) for k, v in values.items()}))
        for name in FILES:
            if name == "license.js" and needs:
                text = (HERE / name).read_text(encoding="utf-8")
                if text.count("const BUILD = null;") != 1:
                    raise SystemExit("license.js has no place for the login server")
                out.writestr(f"extension/{name}", text.replace("const BUILD = null;", f"const BUILD = {json.dumps(needs)};"))
                continue
            out.write(HERE / name, f"extension/{name}")
        out.writestr("extension/installed.json", json.dumps({"tools": str(tools)}))
    return target


def needed(server="", none=False, keys=KEYS):
    """activation() for the server given, for PLC_LOGIN_SERVER, or for the one of the last time; None without any."""
    kept = keys / "server.txt"
    if none:
        kept.unlink(missing_ok=True)
        return None
    server = server or os.environ.get("PLC_LOGIN_SERVER", "") or (kept.read_text(encoding="utf-8").strip() if kept.exists() else "")
    if not server:
        return None
    needs = activation(server, keys)
    kept.write_text(needs["server"], encoding="utf-8")
    return needs


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    options.add_argument("--login-server", default="")
    options.add_argument("--no-login-server", action="store_true", help="no activation, and forget the address")
    given = options.parse_args()
    print(build(needs=needed(given.login_server, given.no_login_server)))
