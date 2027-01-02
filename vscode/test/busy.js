"use strict";
// Nothing waits for a message in the corner, which may stay there for good: Deploy pressed while a compare runs says so
// and ends, and the next Deploy starts. With a stand-in for the Python bridge: no TIA, no PLC.
//   code --extensionDevelopmentPath=<vscode> --extensionTestsPath=<vscode>/test/busy.js <empty folder>
const vscode = require("vscode");
const assert = require("assert");
const fs = require("fs");
const os = require("os");
const path = require("path");

const BRIDGE = `import http.server, json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
def compare():
    return {"rows": [{"name": "Mine", "file": "src/Mine.db", "status": "same"}], "plc": {"error": "the stand-in has no PLC"}}
class Jobs(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def say(self, answer):
        body = json.dumps(answer).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        args = json.loads(self.rfile.read(int(self.headers["Content-Length"]))).get("args", [])
        with open(os.path.join(here, "jobs.txt"), "a") as out: out.write(" ".join(args[:1]) + "\\n")
        if self.path == "/api/job/stop": open(os.path.join(here, "stop"), "w").close(); return self.say({"stopping": True})
        self.say({"id": 1})
    def do_GET(self):
        stop = os.path.join(here, "stop")
        if os.path.exists(stop): os.remove(stop); return self.say({"log": [], "done": True, "stopped": True, "error": "stopped at your request"})
        done = not os.path.exists(os.path.join(here, "hold"))
        self.say({"log": ["Exporting\\u2026"], "done": done, "result": compare()})
if sys.argv[1] == "web":
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Jobs)
    print(f"Monitor on http://127.0.0.1:{server.server_port}/", flush=True)
    import threading; threading.Thread(target=server.serve_forever, daemon=True).start()
    sys.stdin.read()
elif sys.argv[1] == "lsp": sys.stdin.read()
else: print(json.dumps({"result": {"there": False, "changed": []}}))
`;
const wait = async (ready, what, ms = 30000) => {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise(r => setTimeout(r, 50))) { const got = await ready(); if (got) return got; }
  throw new Error(`timed out waiting for ${what}`);
};
const soon = (promise, what) => Promise.race([promise, new Promise((_, no) => setTimeout(() => no(new Error(`${what} never ended`)), 15000))]);

exports.run = async function () {
  const note = text => fs.appendFileSync(process.env.SCL_TEST_REPORT, text + "\n");
  const root = vscode.workspace.workspaceFolders[0].uri.fsPath, tools = fs.mkdtempSync(path.join(os.tmpdir(), "busy-")), python = path.join(tools, "python");
  const warn = vscode.window.showWarningMessage, said = [];
  try {
    fs.mkdirSync(python);
    fs.writeFileSync(path.join(tools, "Test.ap21"), "");  // never opened
    fs.writeFileSync(path.join(python, "vscode_bridge.py"), BRIDGE);
    fs.mkdirSync(path.join(root, "src"));
    fs.writeFileSync(path.join(root, "plc-project.json"), JSON.stringify({ version: 1, sourceFolder: ".", plcs: [{ name: "PLC_1", folder: "src", address: "192.0.2.1" }] }));
    fs.writeFileSync(path.join(root, "src", "Mine.db"), 'DATA_BLOCK "Mine"\nVAR\n  n : Int;\nEND_VAR\nBEGIN\nEND_DATA_BLOCK\n');
    const settings = vscode.workspace.getConfiguration("tiaScl");
    for (const [key, value] of [["toolsPath", tools], ["python", process.env.SCL_TEST_PYTHON], ["project", path.join(tools, "Test.ap21")]])
      await settings.update(key, value, vscode.ConfigurationTarget.Global);
    await vscode.extensions.getExtension("local.tia-scl").activate();
    vscode.window.showWarningMessage = text => { said.push(text); return new Promise(() => {}); };  // nobody closes it
    const jobs = () => { try { return fs.readFileSync(path.join(python, "jobs.txt"), "utf8").split(/\r?\n/).filter(l => l === "compare").length; } catch { return 0; } };
    const hold = path.join(python, "hold");

    fs.writeFileSync(hold, "");
    const comparing = vscode.commands.executeCommand("tiaScl.compare");
    await wait(() => jobs() === 1, "the compare");
    const early = await soon(vscode.commands.executeCommand("tiaScl.deploy"), "Deploy during a compare");
    assert.match(early.failed, /still working/);
    assert.ok((await soon(vscode.commands.executeCommand("tiaScl.compare"), "a second compare")).failed);
    fs.rmSync(hold);
    assert.strictEqual((await soon(comparing, "the compare")).rows.length, 1);
    note("Deploy during a compare ends at once");

    fs.writeFileSync(hold, "");
    const deploying = vscode.commands.executeCommand("tiaScl.deploy");
    await wait(() => jobs() === 2, "the deploy's compare");
    await wait(() => require("../jobs").view("deploy")?.steps, "its first step");
    await soon(vscode.commands.executeCommand("tiaScl.deploy"), "a second Deploy");
    assert.match(said.at(-1), /A deploy is running already: ./);
    fs.rmSync(hold);
    const ended = await soon(deploying, "the deploy");
    assert.deepStrictEqual([ended.deployed, ended.why], [false, "the stand-in has no PLC"]);
    const again = await soon(vscode.commands.executeCommand("tiaScl.deploy"), "the next deploy");
    assert.strictEqual(again.why, "the stand-in has no PLC");
    assert.strictEqual(said.filter(t => /running already/.test(t)).length, 1);
    note("the next Deploy starts; while one runs, its step is told");

    // the Jobs panel: what ran is in it with its log, and Stop ends a deploy, of which no further job starts
    const viewer = require("../viewer"), made = vscode.window.createWebviewPanel;
    let panel, press;
    vscode.window.createWebviewPanel = (...args) => {
      panel = made.apply(vscode.window, args);
      const hear = panel.webview.onDidReceiveMessage;
      Object.defineProperty(panel.webview, "onDidReceiveMessage", { value: run => { press = run; return hear(run); } });
      return panel;
    };
    await vscode.commands.executeCommand("tiaScl.jobs");
    vscode.window.createWebviewPanel = made;
    assert.match(panel.webview.html, /Compare with the TIA project/);
    assert.match(panel.webview.html, /Exporting/);
    fs.writeFileSync(hold, "");
    const before = jobs(), stopped = vscode.commands.executeCommand("tiaScl.deploy");
    await wait(() => viewer.ran[0].state === "run" && viewer.ran[0].id, "the deploy to stop");
    await press({ stop: "row:deploy" });
    assert.match((await soon(stopped, "the stopped deploy")).failed, /stopped at your request/);
    assert.deepStrictEqual([viewer.ran[0].state, jobs()], ["stopped", before + 1]);
    fs.rmSync(hold);
    assert.strictEqual((await soon(vscode.commands.executeCommand("tiaScl.deploy"), "a deploy after it")).why, "the stand-in has no PLC");
    note("the Jobs panel stops a deploy, and the next one starts");
    note("PASSED");
  } catch (error) {
    note(`said: ${said.join(" | ")}\nFAILED: ${error.stack}`);
    throw error;
  } finally {
    vscode.window.showWarningMessage = warn;
  }
};
