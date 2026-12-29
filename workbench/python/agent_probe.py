"""What the language server catches of the mistakes a coding agent makes: one mutation at a time on real code
(docs/design/lsp-for-agents.md). Prints CAUGHT or missed per mistake.

    python agent_probe.py
"""
import shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sclang import lsp
from sclang.project import Workspace

WB = Path(__file__).resolve().parents[1]
SOURCES = [WB / "library/tcpframe", WB.parent / "examples/tcpframe/src", WB.parent / "examples/motor/src", WB.parent / "examples/motor/blocks"]
TAGS = """<?xml version="1.0" encoding="utf-8"?><Document><SW.Tags.PlcTagTable ID="0"><AttributeList><Name>Default tag table</Name>
</AttributeList><ObjectList><SW.Tags.PlcTag ID="1" CompositionName="Tags"><AttributeList><DataTypeName>Bool</DataTypeName>
<LogicalAddress>%I0.0</LogicalAddress><Name>Start</Name></AttributeList></SW.Tags.PlcTag></ObjectList></SW.Tags.PlcTagTable></Document>"""
DEMO, CLIENT, LAMP = "TcpDemo.scl", "TcpFrame_Client.scl", "Lamp.xml"

M = [  # (file, description, old, new, the severity TIA-like checking should give: error, warning, or None)
 (DEMO, "missing END_IF", "      #send := #lastStatus = 0;\n   END_IF;", "      #send := #lastStatus = 0;\n", 'error'),
 (DEMO, "missing semicolon", "#tx.cmd := 1;", "#tx.cmd := 1", 'error'),
 (DEMO, "= instead of := (assignment)", "#tx.cmd := 1;", "#tx.cmd = 1;", 'error'),
 (DEMO, "undeclared local", "#tx.cmd := 1;", "#tx.cmdx := 1;\n      #counterX := 1;", 'error'),
 (DEMO, "local without #", "#tx.cmd := 1;", "tx.cmd := 1;", 'warning'),
 (DEMO, "unknown member of a UDT", "#tx.cmd := 1;", "#tx.command := 1;", 'error'),
 (DEMO, "Real into Int without conversion", "#tx.cmd := 1;", "#tx.cmd := #tx.setpoint;", 'warning'),
 (DEMO, "Bool into Int", "#tx.cmd := 1;", "#tx.cmd := #tx.enable;", 'error'),
 (DEMO, "unknown conversion function", "UDINT_TO_REAL(#tx.seq)", "UDINT_TO_REALX(#tx.seq)", 'error'),
 (DEMO, "wrong parameter name on an FB call", "send := #send,", "sendNow := #send,", 'error'),
 (DEMO, "output assigned with := (FC output)", "payloadLen => #txLen", "payloadLen := #txLen", 'error'),
 (DEMO, "missing parameter on an FC call", '"TcpFrame_Pack"(data := #tx, payloadLen => #txLen, payload := #txBuf)', '"TcpFrame_Pack"(data := #tx, payloadLen => #txLen)', 'error'),
 (DEMO, "unknown FC", '"TcpFrame_Pack"(', '"TcpFrame_Packk"(', 'error'),
 (DEMO, "FB called without instance", "#client(enable", '"TcpFrame_Client"(enable', 'error'),
 (DEMO, "unknown global DB", "#tx.cmd := 1;", '#tx.cmd := "NoSuchDB".x;', 'warning'),
 (DEMO, "array index out of bounds (constant)", "#tx.values[3] :=", "#tx.values[4] :=", 'error'),
 (DEMO, "assigning to an input parameter", "#tx.cmd := 1;", "#port := 1;", 'warning'),
 (DEMO, "assigning to a constant literal type mismatch String", "#tx.text := 'hello';", "#tx.text := 'this text is too long';", 'warning'),
 (DEMO, "TON without instance (instruction misuse)", "#tick(IN := NOT #tickPulse, PT := #period);", "TON(IN := NOT #tickPulse, PT := #period);", 'error'),
 (DEMO, "wrong TON parameter name", "#tick(IN := NOT #tickPulse, PT := #period);", "#tick(INPUT := NOT #tickPulse, PT := #period);", 'error'),
 (DEMO, "time literal into Int", "#tx.cmd := 1;", "#tx.cmd := T#2s;", 'error'),
 (DEMO, "comparison of Bool with Int", "IF #client.frameReady THEN", "IF #client.frameReady = 1 THEN", None),
 (DEMO, "unknown output of an FB instance", "#connected := #client.connected;", "#connected := #client.isConnected;", 'error'),
 (CLIENT, "wrong TCON parameter", "#connect(REQ := #retryPulse, ID := #connectionId, CONNECT := #parameters);", "#connect(REQUEST := #retryPulse, ID := #connectionId, CONNECT := #parameters);", 'error'),
 (CLIENT, "TCON_IP_v4 unknown member", "#parameters.RemotePort := #port;", "#parameters.Port := #port;", 'error'),
 (CLIENT, "Serialize-like system call with wrong name", "#statLastError := #connect.STATUS;", "#statLastError := #connect.STATE;", 'error'),
 (CLIENT, "unclosed comment", "// connect: a pulse", "(* connect: a pulse", 'error'),
 (CLIENT, "REGION without END_REGION", "   // send: one frame per rising edge", "   REGION send", 'error'),
 (LAMP, "LAD: operand renamed to an unknown member", '<Component Name="running" />', '<Component Name="runningX" />', 'warning'),
 (LAMP, "LAD: unknown global DB", '<Component Name="Motor_DB" />', '<Component Name="Motor_DBX" />', 'warning'),
 (LAMP, "LAD: dangling wire (coil input removed)", None, None, 'error'),
 (LAMP, "LAD: non-Bool operand on a contact", '<Component Name="running" />', '<Component Name="speed" />', 'error'),
 (LAMP, "LAD: malformed XML", "</FlgNet>", "</FlgNetX>", 'error'),
 (LAMP, "LAD: a UId used twice", "duplicate-uid", None, 'error'),
 (LAMP, "LAD: a wire to a part that does not exist", "ghost-wire", None, 'error'),
]
WITHOUT_TAGS = {"unknown FC": "warning", "unknown global DB": "warning"}  # a library folder: no tag table

def mutate(text, old, new):
    import re
    if old is None:  # LAD dangling wire: drop the wire into the coil
        return re.sub(r'<Wire UId="\d+"><NameCon UId="\d+" Name="out" /><NameCon UId="\d+" Name="in" /></Wire>', "", text, count=1)
    if old == "duplicate-uid":
        uids = re.findall(r'UId="(\d+)"', text)
        return text.replace(f'UId="{uids[1]}"', f'UId="{uids[0]}"', 1)
    if old == "ghost-wire":
        return re.sub(r'(<NameCon UId=")(\d+)(" Name="in" />)', r"\g<1>999\3", text, count=1)
    assert old in text, old
    return text.replace(old, new, 1)


def new_findings(case, tags=True):
    """The findings the mistake adds, in a copy of the sources (with a tag table, as a project has)."""
    name, what, old, new, _ = case
    folder = Path(tempfile.mkdtemp())
    try:
        for s in SOURCES:
            for f in s.iterdir():
                if f.is_file():
                    shutil.copy(f, folder / f.name)
        if tags:
            (folder / "Default tag table.xml").write_text(TAGS, encoding="utf-8")
        path = folder / name
        text = path.read_text(encoding="utf-8")
        changed = mutate(text, old, new)
        path.write_text(changed, encoding="utf-8")
        before = lsp.findings(text, Workspace([folder]).symbols(near=path), path)
        after = lsp.findings(changed, Workspace([folder]).symbols(near=path), path)
        return [f for f in after if f not in before]
    finally:
        shutil.rmtree(folder)


def strongest(found):
    severities = {f["severity"] for f in found}
    return "error" if "error" in severities else "warning" if "warning" in severities else None


def run():
    right = 0
    for case in M:
        found = new_findings(case)
        got, wanted = strongest(found), case[4]
        right += got == wanted
        shown = "; ".join(f"{f['severity']} {f['line']}: {f['message']}" for f in found[:2])
        print(f"{'ok  ' if got == wanted else 'DIFF'} {case[1]:55} want {wanted}, got {got}  {shown[:120]}")
    print(f"\n{right}/{len(M)} as expected")


if __name__ == "__main__":
    run()
