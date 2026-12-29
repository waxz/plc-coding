"""Packs the extension into tia-scl-<version>.vsix, without npm or vsce.

    python package.py

The package remembers where the tools are (this repository), so the installed extension needs no
setting. Install it with:  <editor>/bin/<editor>.cmd --install-extension tia-scl-<version>.vsix
"""
import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
FILES = ("package.json", "extension.js", "views.js", "viewer.js", "online.js", "status.js", "commissioning.js", "ladder.js", "monitor.js", "livemonitor.js", "tiatree.js", "workflow.js", "verify.js", "mcp.js", "mcptools.js", "chat.js", "kilo.js", "apichat.js", "filetools.js", "providers.js", "proxy.js", "media/chat-page.js", "media/chat.css", "project.js", "plc-project.schema.json", "media/monitor-page.js", "media/monitor-types.js", "media/monitor.css", "media/tagtable-page.js", "media/tagtable.css", "vendor/plotly-basic.min.js", "vendor/plotly-LICENSE.txt", "softplc.js", "tagtable.js", "compare.js", "scan.js", "report.js", "icon.svg", "language-configuration.json", "scl.tmLanguage.json", "README.md")

TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="json" ContentType="application/json"/><Default Extension="js" ContentType="application/javascript"/>
<Default Extension="md" ContentType="text/markdown"/><Default Extension="css" ContentType="text/css"/><Default Extension="txt" ContentType="text/plain"/><Default Extension="svg" ContentType="image/svg+xml"/><Default Extension="vsixmanifest" ContentType="text/xml"/>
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


def build(folder=HERE, tools=HERE.parent / "workbench"):
    package = json.loads((HERE / "package.json").read_text(encoding="utf-8"))
    values = {"name": package["name"], "version": package["version"], "publisher": package["publisher"],
              "title": package["displayName"], "description": package["description"],
              "engine": package["engines"]["vscode"]}
    target = Path(folder) / f"{package['name']}-{package['version']}.vsix"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("[Content_Types].xml", TYPES)
        out.writestr("extension.vsixmanifest", MANIFEST.format(**{k: escape(v, {'"': "&quot;"}) for k, v in values.items()}))
        for name in FILES:
            out.write(HERE / name, f"extension/{name}")
        out.writestr("extension/installed.json", json.dumps({"tools": str(tools)}))
    return target


if __name__ == "__main__":
    print(build())
