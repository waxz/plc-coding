# Coding with an AI assistant in PLC Proof: workflow, verification and permission boundary

29 December 2026, extension 0.43.0. This describes our own prototype. What was tested and what was not is at the end.

**In short:** the person decides at three gates: each change to a file, each push to TIA Portal, each load of a PLC. Between them the AI proposes and PLC Proof verifies on the person's own machine. The assistant has no tool for the second and third gate.

![The workflow in four lanes: the person, the AI assistant, PLC Proof, and TIA Portal with the PLC. Three gates sit in the person's lane.](../assets/workflow/ai-coding-workflow.svg)

## The workflow

| Step | Who | What happens | What ends it |
| --- | --- | --- | --- |
| 1. Ask | Person | says what to change; picks the context: the open file, a selection, other files | the request is sent |
| 2. Propose | AI | reads the project, shows one change as a diff | **Gate 1:** the person allows or declines it |
| 3. Verify | PLC Proof | checks every source, runs the program for one cycle, then the test scripts with the sanitizer (index errors, overflows, values nothing wrote) | passed, or a finding with file and line |
| 4. Fix or report | AI | reads the findings; proposes the next change, which goes through gate 1 again | the AI says what passed and what did not |
| 5. Push and compile | Person, TIA Portal | compares the files with the TIA project, pushes, compiles | **Gate 2:** the person starts the push |
| 6. Load | Person, PLC | the confirmation shows what will be loaded, and where | **Gate 3:** the person confirms |
| 7. Monitor | Person | watch table, trends and values in the editor; the AI can read values too | |

A passed verification is evidence, not a release. PLC Proof is not the real CPU: timing, hardware, communication partners and the machine itself still need the test on PLCSIM and at the plant. Test scripts written by the AI need the person's reading: a test can agree with a wrong program.

## The permission boundary

| Action | The assistant | Who decides |
| --- | --- | --- |
| Read sources, search | yes; `.env` files not with an API or Kilo Code | - |
| Check, test, simulate, profile | yes, on this machine | - |
| Write a value | only in the simulation | - |
| Read values of a real PLC | yes, reading only | the person chose the PLC |
| Change or create a project file | after a question that shows the change | person, **gate 1** |
| Change settings in dot folders (`.vscode`, `.git`) | Claude Code: asks every time. API, Kilo Code: no | person |
| Compile in TIA Portal | after a question; nothing is saved | person |
| Push to the TIA project | `deploy`, which asks the person first (since 2027-01) | person, **gate 2** |
| Load a PLC (software changes) | `deploy`: gates 2 and 3 are one question in the editor; the bridge asks at its PC too | person, **gate 3** |
| First load, hardware, start or stop a real PLC, write or force its values | no tool | person, **gate 3** |
| Shell commands, web pages | no | - |
| Safety (F) programs | out of scope | safety engineer |

### How strong each limit is

| Limit | Held by | What gets past it |
| --- | --- | --- |
| Push and load only through `deploy` | the extension: it asks in a dialog that only the editor can answer | a program that controls the computer's screen; the bridge's window at the TIA PC is still there |
| Gate 1, API and Claude Code | our side bar answers the question | the person's own "Allow all changes in this chat", for plain project files only |
| Gate 1 and no shell, Kilo Code | rules in the project's `.kilo/kilo.jsonc`, on the agent `plc` | the person choosing another agent, editing the file, or turning on auto-approve, which answers the questions by itself. A denied tool stays denied in the VS Code extension; a Kilo **terminal** session set to allow everything can lift a denial |
| Gate 3 | the bridge on the TIA PC, outside the editor and the AI | with `-RemoteApproval open`, anyone holding the bridge's token. Use `totp` or the PC's window |

The rules in an AI program guard against mistakes. The gate to rely on for a machine is the one at the TIA PC, because no AI program runs it.

## Which AI

Our own side bar talks to the AI the person chooses:

| Choice | How |
| --- | --- |
| OpenAI, Anthropic, Google Gemini, OpenRouter, DeepSeek, Mistral | their API, with the person's key |
| Ollama, LM Studio, any server with OpenAI chat completions | the same, on the own computer or in the plant's network |
| Claude Code | its program, with the person's Claude account |

With an API the limits are the strongest: our code is all there is between the model and the project. It offers the model our tools and five for files (list, search, read, edit, write), and nothing else exists for it to call.

### VS Code's own chat instead

Looked at on 29 December 2026: could GitHub Copilot Chat in VS Code replace the side bar?

| | |
| --- | --- |
| Use it with our tools | yes, in VS Code: it takes MCP servers, custom agents with a list of allowed tools, and (from 1.122) other providers' keys without a GitHub account |
| More providers for it | the extension Unify Chat Provider (MIT) adds 45+; it is not a side bar of its own. It needs VS Code 1.115 or newer |
| Change it and ship it with our extension | no: its code (MIT) moved into VS Code itself and its last separate version uses 60 interfaces that VS Code opens only to itself |
| In Antigravity 2.10 | no: built on VS Code 1.107, with no built-in chat agent of that kind; neither extension is in its store |
| The limits | our tools offer no push or download there either. The terminal and web tools of VS Code must be left off the agent's list, and approvals follow VS Code's settings, not ours |

So the side bar stays, small, for editors without that chat; in VS Code its chat is an alternative.

### An open-source chat instead

People who prefer a full open-source chat can use Kilo Code with our tools and rules. Read from GitHub and Open VSX on 29 December 2026:

| | Kilo Code | Cline | Continue | Roo Code |
| --- | --- | --- | --- | --- |
| License | MIT | Apache-2.0 | Apache-2.0 | Apache-2.0 |
| Last extension release | 23 December 2026 | 16 December 2026 | 19 June 2026 | 15 May 2026, archived |
| Permission rules in a project file | allow, ask, deny for each tool and path | approval settings in its interface; hooks | not examined | - |
| Package | 143 MB | 14 MB | not examined | - |

**Kilo Code**, because its limits can be written as a file with the project: per tool, per path, on an agent of our own. It brings the choice of AI provider and model, `@` for files, terminal output and Git changes as context, and approval of changes. We connect to it and do not copy it: it stays its publisher's extension and gets its own updates. Its size and pace of change are the cost.

**Any other AI program** can use the same tools over MCP; its limits on files and shell are then its own.

## Data

The assistant sends the request and the files it reads to the AI provider the person chose. PLC sources can be confidential: check the contract with the provider, or choose a model on your own machine. Kilo Code's session sharing is switched off in the settings we write. The key for an API is in the editor's secret storage and goes only to the provider's address. The connection between the editor and another AI program stays on the machine (127.0.0.1, with a token).

## What was tested

| | State |
| --- | --- |
| The side bar with an API: OpenAI's, Anthropic's and the common chat format; a change allowed and declined, a refused key, a broken connection, a stop | **run** in VS Code 1.107 against stand-ins for the providers |
| Claude Code in the side bar: verify, propose, allow, verify again; a declined change leaves the file as it was; compiling asks first | **run** in VS Code 1.107 with the real Claude Code program and a scripted stand-in for the model |
| The tools over MCP for other programs; wrong token, web page or other host refused | **run** |
| Kilo Code's rules | **checked** against its published schema, and with our own copy of its matching rule from the 7.11.3 source, with permissive personal settings underneath |
| Kilo Code itself, with these settings | **not run** |
| A conversation with a real provider or model, a local one included | **not run**: no key here. Their documents were read, except DeepSeek's, whose site did not answer |
| The assistant compiling in TIA Portal or reading a real PLC | **not run** |

## Sources

- Kilo Code: [repository](https://github.com/Kilo-Org/kilocode), [agent permissions](https://github.com/Kilo-Org/kilocode/blob/v7.11.3/packages/kilo-docs/pages/customize/agent-permissions.md), [how rules are combined](https://github.com/Kilo-Org/kilocode/blob/v7.11.3/packages/opencode/src/kilocode/session/prompt.ts), [auto-approve in VS Code](https://github.com/Kilo-Org/kilocode/blob/v7.11.3/packages/kilo-vscode/src/commands/toggle-auto-approve.ts)
- [Cline](https://github.com/cline/cline), [Continue](https://github.com/continuedev/continue), [Roo Code](https://github.com/RooCodeInc/Roo-Code); releases on [Open VSX](https://open-vsx.org)
- Our side: [system design](https://github.com/waxz/plc-coding/blob/main/docs/design/architecture.md), [the safety boundary](https://github.com/waxz/plc-coding/blob/main/docs/safety.md)
