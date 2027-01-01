---
name: tia-change-check
description: Check a change to Siemens TIA Portal sources (SCL .scl/.udt/.db, LAD/FBD SimaticML .xml, tag tables) before it reaches TIA Portal or a PLC. Covers language-server diagnostics after each edit, a whole-folder offline check, behaviour tests in PLC Proof (softplc), the TIA compile on a scratch copy, and what only a person may do. Use it when editing, reviewing or finishing PLC code in a TIA project folder.
when_to_use: After editing .scl, .udt, .db or SimaticML .xml files; before saying PLC code is done; when asked to verify, test or compile PLC code.
---

# Checking a change to TIA Portal sources

You draft and check PLC code. **A person authors it and decides what reaches TIA Portal and the PLC.** The checks below find mistakes early. TIA Portal's compile has the last word, and nothing reaches a PLC without a person's yes.

## Rules (safety first)

- **Never** download to a PLC, write PLC tags, or start, stop or restart a CPU by a shell command, a script or a bridge client. The one way to a PLC is the MCP tool `deploy`, and only when the user asked for it: it asks the user in the editor before anything changes. PLCSIM counts as a PLC. Only PLC Proof's own simulation is yours to control.
- **Don't rely on being asked.** The user may have freed OPC UA writes, or S7 writes, of confirmation: such a write then reaches the PLC at once, a real one too. The rule above holds all the same.
- **Never** answer a confirmation or approval request yourself. They exist so that a person decides.
- Don't push into the user's TIA project unless they asked for it in this conversation. Checking on a scratch copy (step 4) is fine.
- Report honestly. Say which checks ran and which didn't. A check that wasn't run isn't a pass.

## Which tools

**Use the MCP server `plc-proof` when its tools are there** (`project_status`, `verify`, …; in an older setup it is called `tia-scl`). It works on the project that is open in VS Code, knows its PLCs, and does steps 2 and 3 with one call of `verify`. Its tool `guide` has the same texts as the files here. Without it, use the commands below.

| Step | With the MCP tools | Without them |
|---|---|---|
| 1. After each edit | the diagnostics, and `check_file` for the files that use it | the diagnostics |
| Where is it used? | `find_symbol` (also finds uses in LAD) | the `LSP` tool |
| Read a LAD/FBD block | `read_ladder` | `python -m softplc scl` |
| 2. All files | `verify` (or `check_program`) | `check.py` |
| 3. Behaviour | `verify` (or `run_tests`) | `python -m softplc` |
| Names of variables | `list_variables` | read the `.db` files |
| Does the PLC run these files? | `check_source_version`; `compare_with_tia` names what differs | ask the user |
| 4. TIA compile | `compile_in_tia`: only what the user has pushed already | `tia_project.py build`: these files, as a scratch project |

"PLC Proof" is the extension and its simulator; `softplc` is the simulator's command.

## The path, in order

### 1. After each edit: the language server's diagnostics

Claude Code shows "Found N new diagnostic issues in M files" after an edit; read them (Ctrl+O shows the details to the user).
- **error:** TIA would refuse this. Fix every error before going on.
- **warning:** TIA accepts it, but it's risky or uncertain: a Real silently becoming an Int, an input written, a name not found in this folder. Fix it, or say why it stays.
- **Other files can report too.** Renaming a UDT member, an FB parameter or a tag re-checks the files that use it.

Before renaming or changing an interface, use the `LSP` tool:
- `findReferences` on the name: every use, in SCL and in LAD XML;
- the call hierarchy on a block: who calls it, through instances and instance DBs;
- `workspaceSymbol` to find a block, type, DB or tag.

What the common findings mean and how to fix them: [fixes.md](fixes.md). Templates for new blocks: [blocks.md](blocks.md).

### 2. The whole folder, offline

```
python "${CLAUDE_SKILL_DIR}/scripts/check.py" <project folder>
```

It checks every source, LAD block and tag table, plus what only shows across files: duplicate names (not case-sensitive), tags sharing memory, two blocks writing one output. Exit code 1 means there are errors. A folder pulled by the plc-coding editor (`tia-project.json`) is checked in its `tia-source/`.

### 3. Behaviour: PLC Proof (when there is logic to test)

`softplc` runs the folder's SCL, and LAD translated to SCL, on this machine, with test scripts in simulated time. It lives in the plc-coding repository (`softplc/`; on the user's machine, often `~/dev/plc-coding`).

```
cd <plc-coding>/softplc
python -m softplc check <PLC folder>                   # what loads, what is refused, the OB order
python -m softplc test  <PLC folder> <tests/x.txt>     # set / expect / wait, simulated time
```

It runs one PLC. When `plc-project.json` lists several, give the folder of one of them, not the project's, and test each: `test <project>/north <project>/tests/north/level.txt`.

Test script format (the same scripts run on PLCSIM through the plc-coding bridge):

```
set "Cmd".start = true
wait 0.1
expect "Motor_DB".running == true within 2
expect "Motor_DB".speed ~ 600 +- 5 within 10
```

An `expect` without `within` waits up to 1 second; `within 0` checks at once. All of the format, and where scripts go with several PLCs: [tests.md](tests.md).

- For new logic, write a test script under the project's `tests/`.
- softplc names what it doesn't model, such as STL. A refusal is not a pass: say the behaviour wasn't tested.
- A pass here is a first check only.

### 4. The TIA compile, on a scratch copy (when a plc-coding bridge is set up)

TIA Portal is the judge. Build a new project from the folder on the TIA PC and compile it. The user's own project is not touched:

```
cd <plc-coding>/workbench/python
PLC_BRIDGE_URL=https://<bridge> python tia_project.py build <project folder> <scratch folder>
```

It reports the compile errors and warnings. The project goes into the bridge's `builds/` folder on the PC, which the user can clean up. Without a bridge, ask the user to compile in TIA Portal and share the result.

### 5. Hand over

Tell the user:
- what changed;
- what each check said: language server, whole folder, softplc, TIA compile;
- what wasn't checked.

The user deploys after review. Only when they ask you to, use the MCP tool `deploy` and follow it with `deploy_status`; without that tool, both steps are theirs. The way to the PLC, what stops it, and what we learned about TIA Portal: [tia.md](tia.md).
