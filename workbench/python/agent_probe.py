"""What the language server catches of the mistakes a coding agent makes: one mutation at a time on real code
(docs/lsp-for-agents.md). Prints CAUGHT or missed per mistake.

    python agent_probe.py
"""
import shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sclang import lsp
from sclang.project import Workspace

WB = Path(__file__).resolve().parents[1]
SOURCES = [WB / "library/tcpframe", WB / "examples/tcpframe/src", WB / "examples/bridge-test/src", WB / "examples/bridge-test/blocks"]
TAGS = """<?xml version="1.0" encoding="utf-8"?><Document><SW.Tags.PlcTagTable ID="0"><AttributeList><Name>Default tag table</Name>
</AttributeList><ObjectList><SW.Tags.PlcTag ID="1" CompositionName="Tags"><AttributeList><DataTypeName>Bool</DataTypeName>
<LogicalAddress>%I0.0</LogicalAddress><Name>Start</Name></AttributeList></SW.Tags.PlcTag></ObjectList></SW.Tags.PlcTagTable></Document>"""
DEMO, CLIENT, LAMP = "TcpDemo.scl", "TcpFrame_Client.scl", "Lamp.xml"

M = [  # (file, description, old, new)
 (DEMO, "missing END_IF", "      #send := #lastStatus = 0;\n   END_IF;", "      #send := #lastStatus = 0;\n"),
 (DEMO, "missing semicolon", "#tx.cmd := 1;", "#tx.cmd := 1"),
 (DEMO, "= instead of := (assignment)", "#tx.cmd := 1;", "#tx.cmd = 1;"),
 (DEMO, "undeclared local", "#tx.cmd := 1;", "#tx.cmdx := 1;\n      #counterX := 1;"),
 (DEMO, "local without #", "#tx.cmd := 1;", "tx.cmd := 1;"),
 (DEMO, "unknown member of a UDT", "#tx.cmd := 1;", "#tx.command := 1;"),
 (DEMO, "Real into Int without conversion", "#tx.cmd := 1;", "#tx.cmd := #tx.setpoint;"),
 (DEMO, "Bool into Int", "#tx.cmd := 1;", "#tx.cmd := #tx.enable;"),
 (DEMO, "unknown conversion function", "UDINT_TO_REAL(#tx.seq)", "UDINT_TO_REALX(#tx.seq)"),
 (DEMO, "wrong parameter name on an FB call", "send := #send,", "sendNow := #send,"),
 (DEMO, "output assigned with := (FC output)", "payloadLen => #txLen", "payloadLen := #txLen"),
 (DEMO, "missing parameter on an FC call", '"TcpFrame_Pack"(data := #tx, payloadLen => #txLen, payload := #txBuf)', '"TcpFrame_Pack"(data := #tx, payloadLen => #txLen)'),
 (DEMO, "unknown FC", '"TcpFrame_Pack"(', '"TcpFrame_Packk"('),
 (DEMO, "FB called without instance", "#client(enable", '"TcpFrame_Client"(enable'),
 (DEMO, "unknown global DB", "#tx.cmd := 1;", '#tx.cmd := "NoSuchDB".x;'),
 (DEMO, "array index out of bounds (constant)", "#tx.values[3] :=", "#tx.values[4] :="),
 (DEMO, "assigning to an input parameter", "#tx.cmd := 1;", "#port := 1;"),
 (DEMO, "assigning to a constant literal type mismatch String", "#tx.text := 'hello';", "#tx.text := 'this text is too long';"),
 (DEMO, "TON without instance (instruction misuse)", "#tick(IN := NOT #tickPulse, PT := #period);", "TON(IN := NOT #tickPulse, PT := #period);"),
 (DEMO, "wrong TON parameter name", "#tick(IN := NOT #tickPulse, PT := #period);", "#tick(INPUT := NOT #tickPulse, PT := #period);"),
 (DEMO, "time literal into Int", "#tx.cmd := 1;", "#tx.cmd := T#2s;"),
 (DEMO, "comparison of Bool with Int", "IF #client.frameReady THEN", "IF #client.frameReady = 1 THEN"),
 (DEMO, "unknown output of an FB instance", "#connected := #client.connected;", "#connected := #client.isConnected;"),
 (CLIENT, "wrong TCON parameter", "#connect(REQ := #retryPulse, ID := #connectionId, CONNECT := #parameters);", "#connect(REQUEST := #retryPulse, ID := #connectionId, CONNECT := #parameters);"),
 (CLIENT, "TCON_IP_v4 unknown member", "#parameters.RemotePort := #port;", "#parameters.Port := #port;"),
 (CLIENT, "Serialize-like system call with wrong name", "#statLastError := #connect.STATUS;", "#statLastError := #connect.STATE;"),
 (CLIENT, "unclosed comment", "// connect: a pulse", "(* connect: a pulse"),
 (CLIENT, "REGION without END_REGION", "   // send: one frame per rising edge", "   REGION send"),
 (LAMP, "LAD: operand renamed to an unknown member", '<Component Name="running" />', '<Component Name="runningX" />'),
 (LAMP, "LAD: unknown global DB", '<Component Name="Motor_DB" />', '<Component Name="Motor_DBX" />'),
 (LAMP, "LAD: dangling wire (coil input removed)", None, None),
 (LAMP, "LAD: non-Bool operand on a contact", '<Component Name="running" />', '<Component Name="speed" />'),
 (LAMP, "LAD: malformed XML", "</FlgNet>", "</FlgNetX>"),
]

def run():
    caught = 0
    for name, what, old, new in M:
        folder = Path(tempfile.mkdtemp())
        for s in SOURCES:
            for f in s.iterdir():
                if f.is_file():
                    shutil.copy(f, folder / f.name)
        (folder / "Default tag table.xml").write_text(TAGS, encoding="utf-8")  # a real project always has one
        path = folder / name
        text = path.read_text(encoding="utf-8")
        if old is None:  # LAD dangling wire: drop the wire into the coil
            import re
            text2 = re.sub(r'<Wire UId="\d+"><NameCon UId="\d+" Name="out" /><NameCon UId="\d+" Name="in" /></Wire>', "", text, count=1)
        else:
            assert old in text, (name, what)
            text2 = text.replace(old, new, 1)
        path.write_text(text2, encoding="utf-8")
        before = lsp.findings(text, Workspace([folder]).symbols(near=path), path)
        after = lsp.findings(text2, Workspace([folder]).symbols(near=path), path)
        new_findings = [f for f in after if f not in before]
        ok = any(f["severity"] in ("error", "warning") for f in new_findings)
        caught += ok
        shown = "; ".join(f"{f['severity']} {f['line']}: {f['message']}" for f in new_findings[:2])
        print(f"{'CAUGHT' if ok else 'missed'}  {what:55} {shown[:150]}")
        shutil.rmtree(folder)
    print(f"\n{caught}/{len(M)} caught")

run()
