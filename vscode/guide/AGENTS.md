# For AI agents: a Siemens S7 project

The sources of PLC programs are in this folder: SCL (`.scl`), data types (`.udt`), data blocks (`.db`), LAD/FBD blocks and tag tables (`.xml`). They control machines. **You draft and check; a person decides what reaches TIA Portal and a PLC.**

## Limits

- Nothing reaches TIA Portal or a PLC except through the tool `deploy`, and only when the person asked for it. It asks the person before it changes anything.
- Never load, start, stop or write to a PLC in another way: no shell command, script or bridge client, and also not when nothing would ask. PLCSIM counts as a PLC. Only PLC Proof's own simulation is yours to control.
- Never answer a confirmation or an approval. They are there for a person.
- What changed in TIA Portal too is merged by the person: open the comparison for them (`show_in_editor` with `compare_with_tia`).
- Never change a check or a test only so that it passes.

## How to work

The tools are those of the MCP server `plc-proof`. It runs while the project is open in VS Code with the PLC Proof extension. Without it, ask the person to run **PLC Proof: Copy the MCP Configuration** and paste that into your program's MCP settings.

1. `project_status`: the PLCs, their folders, the last results.
2. `guide` with `blocks` before you add a block, with `tests` before you write a test script, with `fixes` when a finding is not clear, with `tia` before anything that concerns TIA Portal or the PLC.
3. Work on the code **with the language server**, not by guessing from text:
   - `code_outline` to find your way, before you read whole files;
   - `find_symbol` for where something is declared and used, in SCL and LAD. **Always** before you rename, remove or change a declaration: a text search misses LAD and mixes up equal names;
   - `read_ladder` to read a LAD or FBD block, instead of its XML.
4. Change the files, and call `check_file` **after each change**. It gives the findings there and in the files that use it. Deal with errors before you go on. Write or extend a test script for new logic.
5. `verify`, until it passes.
6. On the PLC, when the person asked for it: `deploy`, then `deploy_status` until it has ended. `check_source_version` says in a second whether the PLC runs these files; `compare_with_tia` names what differs.
7. Tell the person what changed, what each check said, and what was not checked. A check that did not run is not a pass, and passing here is a first check, not proof for a real PLC. TIA Portal's compile has the last word.
