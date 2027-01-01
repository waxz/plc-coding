# scl-language-server: a Claude Code plugin for TIA Portal sources

## Install

In Claude Code:

```
/plugin marketplace add waxz/plc-coding
/plugin install scl-language-server@plc-coding
```

Or from a clone (it then loads in place):

```
claude plugin marketplace add ./plc-coding
claude plugin install scl-language-server@plc-coding
```

For one session only, without installing: `claude --plugin-dir plugins/scl-language-server`.

**In the VS Code extension** (`/plugin` isn't offered there): use the `claude` command line in a terminal. The extension ships one, and plugins installed with it are the extension's too:

```
C=~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude   # or ~/.vscode-server/... over SSH;
                                                                                # Antigravity: ~/.antigravity-ide-server/...
$C plugin marketplace add ~/dev/plc-coding
$C plugin install scl-language-server@plc-coding --scope user
$C plugin list
```

Then start a new Claude conversation in the extension, with the project folder open. Plugins load when a session starts.

`python` (3.10 or later) must be on `PATH`. The server uses only Python's standard library. It starts the first time Claude edits one of these files. Open Claude Code in the project folder, so the server sees the UDTs, DBs, FB interfaces and tag tables of the whole project.

## What it does

It gives Claude Code, after each edit, the offline checker's findings for:
- SCL sources (`.scl`, `.udt`, `.db`);
- LAD/FBD blocks and tag tables exported as SimaticML (`.xml`).

It also re-checks the **other files an edit breaks**: rename a UDT member, an FB parameter or a tag, and the files that use it get their findings too, also through an instance DB or a type that holds it. They're cleared again once fixed.

Claude's `LSP` tool gets:
- go-to-definition and hover;
- **references:** who uses a tag, a member, a block or a variable, in SCL and in LAD/FBD XML. Locals stay inside their block;
- **workspace symbol search:** blocks, data types, DBs and tags;
- **call hierarchy:** who calls an FB or FC (through instances and instance DBs too) and what it calls;
- symbols in a file.

The server also answers completion and signature help for editors that ask; Claude's `LSP` tool does not. TIA Portal's compile is still the last word; these checks only make its errors rarer.

## SCL: grammar, reserved words, instructions

What the language server's check takes is listed row by row in [softplc/LANGUAGE.md](../../softplc/LANGUAGE.md), beside
what the SoftPLC compilers run:

- **Basic grammar:** statements, expressions, literals and declarations are all read without a finding. A date or time
  that does not exist (`D#2024-02-30`, `T#25d`) is an error.
- **References:** `REF_TO`, `REF()`, `^` and `NULL` are checked, navigated and completed (`#p^.`). A reference mixed with a
  value, `^` on something else, and references to two different elementary types are errors. Measured with TIA
  Portal V21 on a CPU 1511-1 PN, and errors here too: assigning `NULL`, comparing two references, and `REF()` of what
  another reference leads to. Where TIA allows a reference to be declared is not checked
  (`python workbench/python/references_probe.py` makes a project that asks TIA).
- **Reserved words:** a variable whose name TIA V21 refused is an error. Every word of
  [docs/reserved-words.md](../../docs/reserved-words.md) was tried in TIA; words that are not in it were not.
- **Built-in instructions:** an instruction it does not know is a warning. Many it knows by name only, so their
  parameters are not checked (`ReadFromArrayDB`, `WAIT`, `UPDAT_PI`, `DataLogCreate` among them).

## The skill `tia-change-check`

It tells Claude how to check a change before it reaches TIA Portal or a PLC, and what only a person may do:
1. the diagnostics after each edit;
2. the whole folder (`skills/tia-change-check/scripts/check.py`, offline, with the plugin's own `sclang`);
3. behaviour tests in PLC Proof (`softplc`);
4. the TIA compile on a scratch copy through the bridge;
5. a hand-over that says what was and wasn't checked.

With the PLC Proof extension connected as an MCP server (`plc-proof`), it uses those tools first, and the commands only without them. Its pages `tests.md`, `blocks.md`, `fixes.md` and `tia.md` are copies of `vscode/guide/`, which the MCP tool `guide` serves too: change them there, then run `sync.py`.

Claude loads it when PLC code is edited or reviewed, and you can call it with `/scl-language-server:tia-change-check`. It costs about 230 tokens per session for its description, and about 1,500 when it's used.

## For developers

The plugin carries its own copy of `sclang` (`workbench/python/sclang`), because Claude Code copies a plugin into its cache and nothing outside it. After changing `sclang`, run:

```
python plugins/scl-language-server/sync.py
```

`workbench/python/test_plugin_copy.py` fails while the copy differs. To see what the server is asked, set `SCLANG_LOG` to a file.
