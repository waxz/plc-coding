"use strict";
// The Verify stage's commands: what can be known of the program without TIA Portal. "Check the Program" looks at
// every source file and lets each PLC's program run one cycle; "Verify" does that and then runs the tests.
const vscode = require("vscode");
const failures = require("./failures");

const many = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const counts = findings => {
  const errors = findings.filter(f => f.severity === "error").length;
  return { errors, warnings: findings.length - errors, text: `${many(errors, "error")}, ${many(findings.length - errors, "warning")}` };
};

// deps: {results, soft, output, root(), project() -> the chosen TIA project, compile() -> TIA's answer}
function register(context, deps) {
  const { results, soft, output } = deps;

  // save: false for an AI's call: what a person has not saved stays so
  async function check({ save = true } = {}) {
    if (!deps.root()) throw new Error("open a project folder first");
    if (save) await vscode.workspace.saveAll(false);
    const at = Date.now();
    const files = await vscode.commands.executeCommand("tiaScl.audit", true, save);
    if (!files || files.failed) throw new Error(files?.failed || "the files could not be checked");
    const { errors, warnings, text } = counts(files.findings);
    const program = errors ? { ok: false, text: "" } : await soft.checkAll();
    const said = [program.text, text].filter(Boolean).join(" \u00b7 ");
    results.set("check", program.ok, said, at);
    return { ok: program.ok, text: said, errors, warnings, findings: [...files.findings, ...(program.findings || [])] };
  }

  // the check, then the tests when it passed
  async function verify(report = () => { }, how) {
    report("checking the program\u2026");
    const checked = await check(how);
    let tests;
    if (checked.ok && (await soft.tests()).length) {
      report("running the tests\u2026");
      tests = await soft.test(undefined, true);
    }
    return { ok: checked.ok && (!tests || tests.passed === tests.total), check: checked, tests };
  }

  const tell = (ok, text, picks) => (ok ? vscode.window.showInformationMessage : vscode.window.showErrorMessage)(text, ...picks)
    .then(pick => {  // not awaited: a message stays until it is closed
      if (pick === "Show Problems") vscode.commands.executeCommand("workbench.actions.view.problems");
      if (pick === "Compare and Sync") vscode.commands.executeCommand("tiaScl.compare");
    });
  const command = (name, title, run) => context.subscriptions.push(failures.command(name, async () => {
    try { return await vscode.window.withProgress({ location: vscode.ProgressLocation.Notification, title }, run); }
    catch (error) {
      output.appendLine(error.message);
      vscode.window.showErrorMessage(failures.short(error.message));
      return { failed: error.message };
    }
  }));

  command("tiaScl.check", "Checking the program", async () => {
    const found = await check();
    tell(found.ok, `Program check: ${found.text}`, found.ok && !found.warnings ? [] : ["Show Problems"]);
    return found;
  });
  command("tiaScl.verify", "Verifying", async progress => {
    const { ok, check: checked, tests } = await verify(message => progress.report({ message }));
    if (!checked.ok) tell(false, `Not verified: ${checked.text}`, ["Show Problems"]);
    else tell(ok, `${ok ? "Verified on this machine" : "Not verified"}: the program check passed, ` +
      (tests ? `${tests.passed}/${many(tests.total, "test")} passed` : "there are no tests") +
      (tests?.reports ? `, the sanitizer found ${tests.reports}` : "") + ".",
      [...(!ok || tests?.reports ? ["Show Problems"] : []), ...(ok && deps.project() ? ["Compare and Sync"] : [])]);
    return { ok, check: checked, tests };
  });
  for (const [name, hardware] of [["compileProject", false], ["compileHardware", true]]) context.subscriptions.push(failures.command(`tiaScl.${name}`, async () => {
    const at = Date.now(), found = await deps.compile(hardware);
    if (found?.findings) {
      const { errors, text } = counts(found.findings);
      results.set(hardware ? "compileHardware" : "compile", !errors, text, at);
    }
    return found;
  }));
  return { check, verify };
}

module.exports = { register };
