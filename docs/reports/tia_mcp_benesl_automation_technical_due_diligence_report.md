# TIA-MCP (Benesl Automation) technical due diligence report

Dec 26, 2026

## Executive summary

**Verdict: technically credible and broad, commercially young.** Suitable for a controlled pilot on engineering copies of projects. Not yet suitable for an unrestricted roll-out without the contract terms and configuration in the recommendations. TIA MCP (version 2.28.1, 23 Dec 2026) is a local Python MCP server that drives Siemens TIA Portal through the official TIA Openness API. Around it sit a localhost web UI, a read-only TIA Portal add-in and a set of live-data connectors (CPU Web API, OPC UA, S7 PUT/GET, PLCSIM Advanced, WinCC Unified GraphQL).

**Key findings**

- **The technical claims match real Siemens interfaces.** The vendor names specific API objects: Openness `CrossReferenceService`, `ExclusiveAccess` + `Transaction`, `LibraryType.UpdateProject`, PLCSIM Advanced `ArchiveStorage`/`RetrieveStorage`, SIMIT `Siemens.Simit.CS.CSAPI`, Unified GraphQL `tagValues`/`activeAlarms`, and the Open Pipe `\\.\pipe\HmiRuntime`. It also states the right limits: classic PLCSIM has no control API, PUT/GET cannot read optimized DBs, know-how-protected blocks expose only their interface, and Unified screens had no XML export before V21.1. That level of detail is hard to fake and points to working code.
- **Scope is very large: 607 tools, 273 of which write, in 88 areas.** The tools page header still says 433 / 191 / 52, so the documentation lags the product.
- **Development is extremely fast.** About 20 minor releases ran from 2.9 (3 Oct 2026) to 2.28.1 (23 Dec 2026). The tool count rose from 524 (2.24) to 607 within two weeks. In 2.28 the vendor says the PLC and hardware tools were “tested in TIA Portal V20 and V21 and fixed what we found”. Test depth per tool is the main technical unknown.
- **The safety design is above the market norm.** It has a snapshot before every write, a persistent read-only lock that only a person can release, plans with approval, a JSONL audit log, and real-PLC download and live writes off by default. Those real-PLC actions also need a one-time 5-minute token and the device name retyped.
- **Some defaults are permissive.** Local clients may write straight after installation. The agent may approve its own plans unless a person turns that off. Usage telemetry is on by default and tied to the order number, although the website calls it anonymous.
- **The vendor is a sole trader.** Ing. Tomáš Benešl (company ID 04250435, Slavkov, Czech Republic) leads a small team. Domain credibility is strong (14+ years, 200+ projects, PhD-level research at Brno University of Technology), but there is key-person and continuity risk. Liability is capped at 12 months of fees, under Czech law.
- **Price is low: €295 per computer per year** (€220 from 10 computers), or €39 per month. Enterprise is priced on request.

**Top risks:** prompt injection from project content into an agent with write tools; unverified quality across 607 fast-built tools; a single-person vendor; and telemetry that conflicts with confidentiality rules.

## Scope, method and evidence levels

This review covers every TIA MCP page on benesl-automation.cz (English edition), the linked “AI in TIA Portal” topic pages, the licence shop, the EULA, terms, security policy and the 2.22 PDF user guide, all fetched on 2026-12-26. No product binary was installed or run, and the vendor was not contacted.

**Pages read (27 pages + 1 PDF):** product overview, Getting started, Installation, Tools (full tool catalogue), Migration, Diagnostics, Data and know-how, Comparison, News (release history), the five “AI in TIA Portal” pages (overview, documentation, Git and versions, PLCSIM testing, WinCC Unified), AI-for-TIA training, Licences and shop, EULA, Terms and conditions, Security and vulnerability reporting, About us, References, Articles, Products, Support and Contact. The full list with links is in the appendix.

**Out of scope:** the vendor’s other products (PNscope, BaLib, HmiLib, BAVIS, BALANS) except where TIA MCP bundles or exports to them; the electrical, embedded and smart-home service pages.

**Evidence levels used in the tables below:**

| Level | Meaning |
| --- | --- |
| Stated | The vendor says how it is done (for example “through the official Openness API”) |
| Inferred | The vendor names the outcome only; the mechanism is our reconstruction from what Siemens actually exposes (TIA Openness, PLCSIM Advanced API, S7 protocols, CPU web server, OPC UA) |
| Unverified | A claim that needs a hands-on trial or a vendor answer before it is relied on |

Every technical judgement below is a desk assessment against public Siemens interfaces. It is not a code audit.

## Vendor and product overview

TIA MCP is sold by Benešl Automation, the trade name of Ing. Tomáš Benešl, a natural person in the Czech Trade Register (company ID 04250435, L. Svobody 12, 747 57 Slavkov). It is not a limited company, so the contracting party is an individual. See [About us](https://benesl-automation.cz/en/o-nas/) and the [EULA](https://benesl-automation.cz/tia-mcp/eula).

| Item | Finding |
| --- | --- |
| Vendor background | Automation integrator from the Brno region: “programmers, an electrical designer and a mechanical designer”. Self-employed since 2015; “Benešl Automation” founded as a company in 2026. Claims 14+ years, 200+ projects and EPLAN, B&R and Beckhoff certification. |
| Founder | Former PhD researcher at Brno University of Technology and CEITEC BUT (Industry 4.0, Asset Administration Shell, digital twins). Has 30+ publications, 3 in impact-factor journals. |
| Integration references | Hyundai Steel Ostrava (BMS, 10,000+ points), Gebauer & Griller (10-module line), EXPLOSIA (nitroglycerine cooling), three ice stadiums, WWTP Mlýnec ([References](https://benesl-automation.cz/en/reference/)) |
| TIA MCP reference | One anonymous ENTERPRISE customer: “dozens” of seats, about 5,600 tool calls in 26 days, TIA V16 to V21 ([case study](https://benesl-automation.cz/en/reference/tia-mcp-enterprise/)). That is about 215 calls a day across all seats. |
| Product | MCP server plus web UI for TIA Portal V17 to V21.1 (V15, V15.1 and V16 in preview), Windows 10/11 64-bit only |
| Current version | 2.28.1 (23 Dec 2026), 607 tools. Separate modules: SIMATIC AX (23 tools) and WinCC V8 classic (14 tools, preview) |
| Public footprint | GitHub [Tomoash/tia-portal-mcp](https://github.com/Tomoash/tia-portal-mcp): docs, tool reference, 24 agent skills and the issue tracker; no source code. Created 29 Nov 2026, 2 stars, 0 issues on 26 Dec 2026. |
| Delivery form | Mostly Python and JavaScript source, readable but not modifiable. Licence modules are binary, and a modified installation blocks writes (EULA 1.3, clause 1.3). |
| Related products | PNscope (PROFINET and CPU diagnostics app, included in PRO), BAVIS web SCADA (export target), BaLib and HmiLib libraries |
| Languages | UI in CZ, EN, DE and PL; documentation in CZ, EN and DE; vendor support in Czech and English |

**Editions and pricing** ([Licences](https://benesl-automation.cz/licence/?lang=en), prices excl. VAT):

| Edition | Price | Scope |
| --- | --- | --- |
| Trial | Free, 7 days | 1 workstation, all tools, unlimited reads, 50 project writes, no registration |
| PRO yearly | €295 per computer (1–2), €250 (3–9), €220 (10–20) | Unlimited writes, all 607 tools, PNscope, signed updates, e-mail support |
| PRO monthly | €39 per computer | Same as PRO, cancel at any time; no volume discount |
| ENTERPRISE | On request | Over 20 seats, site licence per legal entity, offline or VM terms, onboarding, training |

The licence is bound to a Hardware ID (a hash of the SMBIOS UUID or mainboard serial; in a VM, also the Windows MachineGuid). It is checked offline against a digitally signed key. VM licences renew online every 30 days, or writes are suspended. Payment runs through Stripe.

## Feature inventory

The vendor advertises 24 headline areas on the overview page; the [tool catalogue](https://benesl-automation.cz/en/tia-mcp/nastroje/) lists 607 tools in 88 areas, 273 of them write tools. The table groups the 88 areas into 26 features, with the vendor’s own description condensed and the tool count summed from the catalogue (fetched 2026-12-26).

| # | Feature | Vendor description (condensed) | Tools | Source page |
| --- | --- | --- | --- | --- |
| 1 | Core, safeguards, instances | Connect to TIA, open/create projects, several TIA instances and versions at once, snapshots and restore, write mode, plans, tool search, diagnostics (`tia_doctor`), background worker that survives a server restart | 41 | [Tools](https://benesl-automation.cz/en/tia-mcp/nastroje/) |
| 2 | PLC programming | SCL, LAD, FBD blocks, DBs, UDTs from text or spec; interface edits; tags; library instances; targeted block edits; compile-and-fix loop | 43 + 8 | [Tools](https://benesl-automation.cz/en/tia-mcp/nastroje/) |
| 3 | PLC reading and analysis | Blocks as SCL or LAD pseudologic, networks as SVG, cross references, call hierarchy, instruction reference, invented-function check | 13 | [Tools](https://benesl-automation.cz/en/tia-mcp/nastroje/) |
| 4 | Refactoring and conversions | Fix calls after interface change, rewire operands, LAD/FBD to SCL and back, STL to SCL, magic numbers to constants, SCL formatter | 3 + 2 + 1 + 10 | [Tools](https://benesl-automation.cz/en/tia-mcp/nastroje/) |
| 5 | Project from specification | Excel spec or chat to tags, UDTs, FBs, DBs, HW and Unified screens as one plan for approval; machine templates; requirements, offers, system design and BOM | 4 + 4 + 7 | [Overview](https://benesl-automation.cz/en/tia-mcp/) |
| 6 | WinCC Unified engineering | Screens, objects, faceplates, dynamizations, scripts, tags, alarms, lists, layers, screens as YAML (V21.1), navigation generator, JavaScript review and Node.js tests | 52 + 2 + 20 + 5 + 3 + 5 | [WinCC Unified](https://benesl-automation.cz/en/tia-portal-ai/wincc-unified/) |
| 7 | Comfort to Unified migration | Full Comfort export/import, fix broken UDT tags and empty faceplates, Symbol library to SVG widgets, VB to JavaScript | 6 + 3 + 2 | [WinCC Unified](https://benesl-automation.cz/en/tia-portal-ai/wincc-unified/) |
| 8 | Unified runtime and HMI test | Read/write tags, alarms and logs of a running Unified runtime via GraphQL or Open Pipe; automated HMI test against simulation with Playwright; screenshots; script debugger | 13 + 2 + 2 + 3 | [Tools](https://benesl-automation.cz/en/tia-mcp/nastroje/) |
| 9 | Hardware and network | Devices, modules, slots, I/O addresses, subnets, PROFINET topology, IP plan via Excel, HW as SIMATIC SD YAML (V21.1) | 25 + 5 + 13 + 2 | [Overview](https://benesl-automation.cz/en/tia-mcp/) |
| 10 | PROFINET scan and I/O reserves | Scan the real network without PRONETA (DCP, SNMP, LLDP), compare with project, cabling proposal, I/O reserves, topology drawing | 6 | [Tools](https://benesl-automation.cz/en/tia-mcp/nastroje/) |
| 11 | Service diagnostics | Trace logic back from a symptom, live values (OPC UA, Web API, PUT/GET, PLCSIM), EPLAN PDF device and terminal, manual chapter, fault recorder, service report; read only | 8 + 1 | [Diagnostics](https://benesl-automation.cz/en/tia-mcp/diagnostika/) |
| 12 | Online CPU service | S7-1500 Web API: mode, diagnostic buffer, alarms, syslog, memory card, backup and restore; online F-signature; PRONETA Professional and SIMATIC Automation Tool | 1 + 4 | [Tools](https://benesl-automation.cz/en/tia-mcp/nastroje/) |
| 13 | Live PLC values and commissioning | Read and trend live values, write to a running PLC (off by default); watch and force tables; live I/O checklist; transactions with rollback; download to folder or card | 3 + 1 + 18 + 7 | [Getting started](https://benesl-automation.cz/en/tia-mcp/zaciname/) |
| 14 | Simulation and virtual FAT | PLCSIM Advanced control, unit tests of blocks, Excel scenarios, process models (tank, heater, conveyor), virtual FAT report; SIMIT virtual commissioning; TIA Test Suite | 10 + 2 + 7 | [Testing in PLCSIM](https://benesl-automation.cz/en/tia-portal-ai/testovani-plcsim/) |
| 15 | Code review and audit | Block or whole-PLC review (multiple coils, unchecked STATUS, CASE without ELSE), cross-PLC checks, unused objects, deadlock detection, ISA-18.2 / EEMUA 191 alarm review | 28 + 4 + 1 + 3 | [Overview](https://benesl-automation.cz/en/tia-mcp/) |
| 16 | Safety (F-program) | F-signature, safety report, 48-rule F-program review, Safety Validation Assistant (V21), F-parameters, cause-and-effect matrix; F-LAD/F-FBD generation experimental | 2 + 1 + 5 + 1 | [Overview](https://benesl-automation.cz/en/tia-mcp/) |
| 17 | Security and users | UMAC users and roles, project and PLC protection, password policy, certificates, open-service map against IEC 62443-3-3, PLC firewall (V21.1) | 15 | [Data and know-how](https://benesl-automation.cz/en/tia-mcp/data-a-know-how/) |
| 18 | Firmware vulnerabilities and SBOM (PRO) | Project order numbers and firmware against Siemens ProductCERT CSAF and CISA KEV, update plan, CycloneDX 1.6 SBOM for the CRA | 4 | [Data and know-how](https://benesl-automation.cz/en/tia-mcp/data-a-know-how/) |
| 19 | Documentation | Handover PDF, operator manual with Unified screenshots, block help (Shift+F1), change reports, FAT/SAT checklists, manual update by chapter | 1 + 1 + 1 + 1 | [Documentation](https://benesl-automation.cz/en/tia-portal-ai/dokumentace/) |
| 20 | Translation, alarms, I/O lists | Project text translation with glossary, alarm tables, bit alarms from a list, I/O list import from Excel or AutomationML (EPLAN) | 4 + 3 | [Overview](https://benesl-automation.cz/en/tia-mcp/) |
| 21 | Git, CI, releases | Text export to Git, diff and history, VCI workspaces, SIMATIC SD documents, GitHub/GitLab/Azure DevOps/Gitea/Jenkins pipelines with JUnit output, releases; VS Code workspace | 1 + 4 + 5 + 3 + 1 + 1 | [Git and versions](https://benesl-automation.cz/en/tia-portal-ai/git-verze/) |
| 22 | Company standard and portfolio | `tia-standard.json` naming, languages and library versions checked by AI and CI; project portfolio with order status | 6 | [Git and versions](https://benesl-automation.cz/en/tia-portal-ai/git-verze/) |
| 23 | Drives and Motion | SINAMICS in Startdrive (parameters, telegrams, firmware change, safety acceptance report, DCC); axes, cams, servo axis in one call | 7 + 9 + 6 + 3 + 7 + 5 | [Overview](https://benesl-automation.cz/en/tia-mcp/) |
| 24 | Software Units, Multiuser, libraries | Units and namespaces, Multiuser server sessions and check-in, library version checks and upgrades | 7 + 6 + 5 + 9 | [Overview](https://benesl-automation.cz/en/tia-mcp/) |
| 25 | OPC UA, data exchange | OPC UA server interfaces from DBs, UANodeSet import/export, companion specs, MTP for PCS neo, EPLAN AML both ways, TIA to BAVIS web SCADA | 11 + 7 + 1 | [Tools](https://benesl-automation.cz/en/tia-mcp/nastroje/) |
| 26 | Migration from other PLCs | Beckhoff TwinCAT 3, B&R Automation Studio, CODESYS/WAGO (PLCopen XML), Schneider (XEF), partial Allen-Bradley L5X to SCL, LAD, UDTs, DBs, TOs and Unified drafts, with a report | 6 | [Migration](https://benesl-automation.cz/en/tia-mcp/migrace/) |

**AI clients and integrations.** The installer registers Claude Desktop, Claude Code, Cursor, VS Code with GitHub Copilot, Visual Studio 2022/2026, Windsurf, Google Antigravity, Gemini CLI, OpenAI Codex and LM Studio. ChatGPT, Claude.ai and Microsoft 365 Copilot connect remotely. The web-UI copilot uses Claude, Gemini or OpenAI with the customer’s own API key, or a local Ollama, LM Studio, vLLM or llama.cpp model. 24 playbooks are installed as skills, prompts or rules ([Installation](https://benesl-automation.cz/en/tia-mcp/instalace/)).

**Indicative savings** claimed by the vendor, its own estimates and not guaranteed: Comfort to Unified migration “days to hours”, PLC review before FAT “a day to tens of minutes”, operator manual “1–2 days to tens of minutes plus review”.

## Technical implementation by interface

Almost every engineering feature is a wrapper around TIA Openness. The live-plant features use five separate Siemens runtime interfaces, and the AI side is a standard MCP server. The evidence level for each point is given in brackets.

### 1. TIA Portal Openness: the engineering core

- **Binding.** The server is Python and loads the Openness .NET assemblies (`Siemens.Engineering.dll`) from the customer’s TIA install through **pythonnet**. `tia_doctor` checks “Python and pythonnet, TIA and Openness installation” *(stated)*. No Siemens component is bundled *(stated)*, which is the licence-clean way to do it.
- **Session.** It attaches to a running `TiaPortal` process, or starts one with or without a UI (`tia_start_instance`). Several instances and versions can run at once (2.24) *(stated)*. The user must be in the Windows group “Siemens TIA Openness” and accept the Openness firewall dialog on first connect *(stated)*. That is standard Siemens behaviour.
- **Blocks.** SCL is written as an external source, then `GenerateBlocksFromSource` builds the block. The vendor says “TIA Portal generates the block from it and compiles it” *(stated)*. LAD and FBD are created from a JSON spec turned into SimaticML XML (`FlgNet`) and imported with `ImportOptions.Override` *(inferred from “export → XML → import” and “Import (Override)”)*. Interface edits use the same export-modify-import round trip *(stated)*. This is the only route Openness offers. It is reliable for SCL and fragile for graphical languages, because SimaticML wiring is verbose and version-specific.
- **Compile and analysis.** `ICompilable.Compile()` runs per block or device, and messages are flattened into paths *(inferred; stated output)*. Cross references use the Openness `CrossReferenceService` *(stated)*. Know-how-protected blocks return only the interface *(stated; correct Openness behaviour)*.
- **Atomic batches.** `tia_transaction_run` wraps steps in `ExclusiveAccess` + `Transaction` (TIA V16+) for all-or-nothing rollback *(stated)*. That is the correct Openness pattern.
- **HW, network, libraries, Units, Multiuser, Test Suite, VCI, Startdrive, Safety.** These map onto the matching Openness object models: `DeviceItem`, `Subnet`, `IoSystem`, `LibraryType.UpdateProject` *(stated)*, Software Units, Multiuser sessions, the Test Suite Openness API (V21), the Version Control Interface workspaces, Startdrive Openness, and Safety Administration. F-program changes need the safety-program login, as in TIA *(stated)*.
- **SIMATIC SD.** The V20+ text documents (`.s7dcl`) for blocks and the V21.1 YAML for hardware and Unified screens are used for Git and diffs *(stated)*.
- **Escape hatch.** `tia_invoke_object_method` calls any method on any Openness object (“generic – use with caution”) *(stated)*. In effect it gives the agent unrestricted Openness access.
- **Robustness.** It handles TIA crashes: a quarantine list of objects that crashed TIA on read, auto-restart and reopen, and “interrupted writes are not repeated” (2.22.2, 2.23) *(stated)*. Long jobs run in a separate worker process and return `TiaBusy` with a job ID *(stated)*.

### 2. TIA Portal Add-In (“TIA-MCP Copilot”)

- A TIA Portal Add-In for V17 to V21.1, at add-in version 2.11 *(stated)*. Since 2.9 it adds a right-click menu in the project tree (blocks, tag tables, UDTs, Devices & networks, libraries). The menu offers explain, review, document, check tags, a free question, or “hand over to Claude (with a task)” *(stated)*.
- It is **read-only**. It opens the localhost web UI and passes the current selection, which the agent reads with `tia_selection` *(stated)*.
- Mechanism *(inferred)*: a .NET `.addin` package built against the Siemens Add-In API (`ContextMenuAddIn`), placed in the TIA AddIns folder. It must be activated and given permissions in TIA’s Add-Ins task card, and it talks to the Python server over local HTTP. The add-in is a thin UI bridge; the work stays in the MCP server.

### 3. MCP server and AI side

- **Local transport.** The installer writes one `tia-portal` entry into each client’s config and backs up the original *(stated)*. That is almost certainly stdio launch of the bundled Python *(inferred)*.
- **Remote transport.** HTTP MCP at `http://127.0.0.1:8765/mcp`, exposed through the customer’s own Cloudflare Tunnel or Microsoft Dev Tunnels. It uses OAuth sign-in approved by an installer-generated owner access code, or a secret URL or token. Tokens are stored hashed. Remote clients get read-only tools by default *(stated)*.
- **Tool design.** Every tool carries MCP annotations (read-only, destructive, open-world) *(stated)*. Profiles (full, core 41, plc, hmi, docs, service, commissioning, migration, local, copilot) keep under client limits such as GitHub Copilot’s 128 tools *(stated)*. `tia_find_tools` + `tia_call_tool` let the agent reach tools hidden by the profile, with the same safeguards *(stated)*. So a profile limits context, not permissions; only the read-only profile is a hard boundary.
- **Token cost.** Tool definitions fell from 138k to 84k tokens for 524 tools in 2.24, and descriptions were moved to English to halve the token count *(stated)*. Large results are written to a file and only a preview is returned *(stated)*.
- **Web UI and copilot.** A localhost web UI on port 8000, bound to 127.0.0.1 and requiring an access token *(stated)*. Its built-in copilot calls Claude, Gemini or OpenAI with a key from `.env`, or a local Ollama, LM Studio, vLLM or llama.cpp server *(stated)*.
- **Guard rails.** Before each write the object is exported as a snapshot; if the backup fails, the write is refused *(stated)*. Plans live on a Workplans page. The write lock is persisted and only a person can unlock it, via the UI, `Unlock_Write.bat` or a client confirmation *(stated)*. Every write goes to `logs/write_audit.jsonl` with secrets masked *(stated)*. These checks run in the server, not in the model, which is the right design.

### 4. Live PLC data: four sources tried in order

`tia_diag_why` tries OPC UA, then the Web API, then S7 PUT/GET, then PLCSIM, and records which source answered *(stated)*. Connections are opened per query to spare CPU resources *(stated)*.

| Source | How it is done | What it reaches | Assessment |
| --- | --- | --- | --- |
| CPU OPC UA server | OPC UA client to the S7-1500 / S7-1200 G2 server; a password only over an encrypted session with a verified certificate *(stated)*. Library not named; likely `asyncua` *(inferred)* | Symbolic tags, including optimized DBs | Correct and secure-by-default choice |
| S7-1500 Web API | JSON-RPC over HTTPS to the CPU web server, with a pinned or trusted certificate; diagnostic buffer, alarms (FW V3.0+), values, trends (at least 0.2 s), syslog, memory card, backup and restore *(stated)* | Symbolic tags, mode, diagnostics | The FW V3.0 alarm limit matches Siemens docs, a good sign of real code |
| S7 PUT/GET | S7comm over ISO-on-TCP, port 102 *(inferred)*. Library not named; probably `python-snap7` *(inferred)* | I, Q, M and non-optimized DBs; S7-300/400 always, S7-1200/1500 only with PUT/GET allowed *(stated)* | Correct limits. Note that it relies on PUT/GET being enabled, which IEC 62443 advises against |
| S7-PLCSIM Advanced | `Siemens.Simatic.Simulation.Runtime` .NET API: register, power, RUN/STOP, single-step, time scale, tag read/write, `ArchiveStorage`/`RetrieveStorage` snapshots *(stated)* | Every tag of the virtual CPU | Real API names. Classic PLCSIM is correctly listed as “no public interface” |
| Watch table fallback | Creates `_MCP_Diag`; the technician pastes values back *(stated)* | Anything | Sensible offline fallback |

**Writes to a real PLC.** Download uses the Openness download provider; live writes use the Web API *(stated)*. Both are off unless a person sets a dashboard switch or `TIA_MCP_ALLOW_PLC_DOWNLOAD=1`. The first call returns only a preview and a one-time token valid for 5 minutes, then `tia_plc_confirm` needs the device name retyped *(stated)*. Open point: if the confirmation travels as a normal tool argument, the model could type the device name itself. Ask whether it uses MCP elicitation or the web UI.

### 5. Simulation and test

- **Unit tests.** It generates `UT_<block>` FBs and a result DB (`iPassed`, `iFailed`, `arResult[]`), downloads to PLCSIM Advanced through Openness, runs them, then reads the results *(stated)*. Since 2.25 there is also a PC-side SCL interpreter that “reports code outside the supported scope” *(stated)*: a home-built interpreter, so its fidelity is unverified.
- **Virtual FAT.** Process models (tank, heater, conveyor) run in a closed loop against PLCSIM Advanced, with PDF, XLSX and JSON reports *(stated)*. SIMIT is driven through its Remote Control Interface (`Siemens.Simit.CS.CSAPI` in the GAC), with model signals over OPC UA *(stated)*. TIA Test Suite is used through Openness on V21 with a Test Suite licence *(stated)*.
- **CI.** `tia_ci_run` runs compile, review, unused, safety review, Unified validation and PLCSIM unit tests, with JUnit output. It runs on the customer’s own Windows runner, which needs TIA Portal and licences *(stated)*.

### 6. WinCC Unified runtime and HMI tests

- The **GraphQL** API of Unified PC Runtime or simulation: UMC login, `tagValues`, `writeTagValues`, `activeAlarms`, `loggedAlarms`, `loggedTagValues`, `browse`, with the certificate SHA-256 reported *(stated)*. The **Open Pipe** named pipe `\\.\pipe\HmiRuntime` (user in group “SIMATIC HMI”) is the fallback *(stated)*. Both are documented Siemens interfaces.
- **Playwright** drives the Unified web client (`https://localhost/WebRH`) for screenshots and click tests *(stated)*. The HMI test refuses to start if a machine runtime project is running on the PC *(stated)*.
- Unified engineering uses the Openness `HmiUnified` object model, because Unified screens have no XML export before V21.1 *(stated)*. Faceplate interface discovery places a temporary container on a helper screen `__mcp_probe` and deletes it afterwards *(stated)*. It is clever, but it writes to the project during what looks like a read.

### 7. Network, firmware and Siemens tools

- **PROFINET scan** with DCP, SNMP and LLDP, without PRONETA, read-only *(stated)*. DCP is a Layer-2 protocol. On Windows that normally needs a packet driver such as Npcap *(inferred; ask the vendor)*.
- **PRONETA Professional** through its API service, and **SIMATIC Automation Tool** through the SAT SDK .NET API (separate licence) *(stated)*. The Siemens Product Information API is used for hardware lifecycle *(stated)*.
- **Vulnerability check.** It downloads Siemens ProductCERT CSAF advisories and the CISA KEV catalogue, checks every file against Siemens’ SHA-512 sums, and matches locally *(stated)*. The SBOM is CycloneDX 1.6 *(stated)*.

### 8. Documents and exchange

- **PDF documents** are built with LaTeX (MiKTeX or TeX Live); without it, only the `.tex` source is produced *(stated)*. **Block help** (Shift+F1) is an HTML page per block in the project or library *(stated)*, probably through TIA’s user-defined documentation folder *(inferred)*.
- **Migration** parses PLCopen XML, TwinCAT 3 project files, B&R Automation Studio sources, Schneider XEF and Allen-Bradley L5X *(stated formats)*. It emits SCL sources or SimaticML for import *(inferred)*. Missing vendor-library interfaces are guessed from usage and stubbed *(stated)*. The one quantified claim is “0 compile errors for the sample TwinCAT project in TIA V21”.
- **BAVIS export** produces tags with S7 or OPC UA addresses from DBs, UDTs and comments *(stated)*. **EPLAN** goes both ways through AutomationML *(stated)*.

## Architecture reconstruction

Everything except the cloud AI, the plant PLCs and the licence server runs on one Windows engineering PC. TIA MCP is the only component that holds write tools.

*Diagram: TIA MCP sits between the AI and TIA Portal; plant writes stay off by default (TIA MCP architecture · reconstructed from vendor pages)*

Engineering workstation, Windows 10/11<br>
TIA MCP (Python, local)<br>
Tool core · 607 tools in profiles · lock, snapshots, plans · audit log, Git export<br>
Web UI and copilot · 127.0.0.1:8000 with token · Dashboard, Workplans<br>
Remote MCP endpoint · 127.0.0.1:8765/mcp · read-only by default<br>
TIA Portal V17–V21.1 · Openness API (.NET) · Siemens.Engineering.dll · loaded through pythonnet<br>
TIA-MCP Copilot add-in · runs inside TIA, read-only · passes the selection<br>
PLCSIM Advanced, SIMIT · Simulation .NET API, SIMIT RCI<br>
WinCC Unified runtime · GraphQL, Open Pipe, Playwright<br>
Plant PLCs · S7-1500, S7-1200, S7-300/400 · read: OPC UA, Web API, PUT/GET · download, live write: off by default<br>
benesl-automation.cz · licence activation · signed updates · telemetry, on by default<br>
Local MCP clients · Claude, Cursor, VS Code · Codex, Gemini CLI · same PC, stdio<br>
Copilot model · cloud key in .env, or · Ollama, LM Studio, vLLM<br>
Cloud MCP clients · ChatGPT, Claude.ai, · M365 Copilot · via tunnel and OAuth<br>
Openness<br>
plant network<br>
HTTPS

The tool core is the trust boundary: the write lock, snapshots and plans are enforced there, whichever client calls. Ports 8000 and 8765, pythonnet and the add-in are stated by the vendor. The stdio transport for local clients is inferred.

## Security, safety and OT risk assessment

The controls that protect the plant (real PLC download and live writes) are strong. The controls that protect the engineering project are good but permissive by default. The largest exposure is an LLM with 273 write tools reading untrusted project text.

**Controls the vendor states and that we rate as sound**

| Control | Detail | Rating |
| --- | --- | --- |
| Real-PLC download and live write | Off by default; a person must enable it; then preview, a one-time 5-minute token, device name retyped; audited | Strong |
| Snapshot before write | Block, tag table, UDT, watch table, HMI screen or tags; no backup means no write; `tia_restore_snapshot` | Strong |
| Read-only lock | Global, persists across restarts; the AI can lock but not unlock | Strong |
| Server-side enforcement | Write mode, snapshots, plans and the licence are checked in the server, including for `tia_call_tool` | Strong |
| Secrets | Block, project, PLC and web-server passwords come from a file or environment variable, never the chat; masked in logs | Good |
| Remote mode | OAuth with owner access code, hashed tokens, read-only by default; web UI bound to 127.0.0.1 with a token | Good |
| Updates and supply chain | Signed update packages; SHA-256 on the installer; pinned dependency versions with hash checks since 2.20.2 | Good |
| Know-how protection | Protected blocks expose only their interface to the AI (Openness behaviour) | Good |
| Safety program | Read and review only; F-changes need the safety login and explicit confirmation; “an aid, not a validation” against IEC 61508 and ISO 13849 | Appropriate |

**Gaps and exposures**

1. **Prompt injection through project content.** Block comments, HMI texts, alarm texts, EPLAN PDFs, manuals and downloaded Siemens documents all reach the model as tool results. A crafted comment in a third-party library or a customer project could steer the agent to make changes. The website does not mention this threat.
2. **Permissive local defaults.** “By default TIA MCP may write to the project.” The agent may also approve its own plans unless a person turns that off on the dashboard. Approval in guided workflows (`tia_workflow_continue approve`) relies on the model honouring “only after the user agreed”.
3. **Generic Openness access.** `tia_invoke_object_method` exposes any Openness method. Whether a snapshot covers its effects is not documented.
4. **Reads that write.** Faceplate discovery creates and deletes a `__mcp_probe` helper object. The diagnostics watch table `_MCP_Diag` is also a project change. These are small, but they break the read-only promise if they run under write mode.
5. **Openness group privilege.** Membership of “Siemens TIA Openness” lets any process run by that user drive TIA. This applies to every Openness tool, but it widens the attack surface of engineering workstations.
6. **Remote mode through a public tunnel.** It puts an MCP endpoint for the engineering PC on the internet. The pages disagree on whether writes can be enabled for remote clients (“cannot be unlocked through it” versus “may call write tools only with the write consent”).
7. **PUT/GET dependence.** S7-1200/1500 live reads need PUT/GET enabled. The product’s own IEC 62443 service map flags PUT/GET, so customers should prefer OPC UA or the Web API.
8. **Telemetry is not anonymous at customer level.** The website calls usage statistics “anonymous”. EULA 5.4, however, says they include the order number and “are assigned to the licence and thereby to the licensee”. Error reports include the licence number and the device order number and firmware (since 2.22.1). Both are on by default.
9. **SmartScreen warnings.** The guide tells users to click “Run anyway”. Whether the installer carries an Authenticode signature, and from what certificate, is not stated.
10. **CRA posture for TIA MCP itself.** A CRA vulnerability-disclosure policy and SBOM are published for BAVIS but not stated for TIA MCP. There is a security.txt and a 5-day acknowledgement, 14-day assessment process.

**Data flow to cloud AI.** With a cloud model, block code, tags, hardware, IP addresses and texts go to the model provider under that provider’s terms. A local model keeps everything on site. The vendor is candid that small local models are “weaker at generating code” and must not be trusted with a safety program.

## Licensing, Siemens compatibility, commercial and legal considerations

The Siemens dependency is clean but deep, and the contract terms are standard for small software vendors but thin for an enterprise buyer.

**Siemens relationship**

- TIA MCP is “an independent product” and “not a Siemens product”. Siemens trademarks are acknowledged; there is no stated Siemens partnership or certification.
- It uses only the customer’s own TIA Openness installation. Openness is a standard, free option of the TIA Portal setup. The customer still needs every Siemens licence the tools touch: STEP 7 Professional of the matching version, WinCC Unified, Safety, Startdrive, PLCSIM Advanced, Test Suite, SIMIT, PRONETA Professional and the SAT SDK. `tia_doctor` checks the Automation License Manager for this.
- Openness changes with each TIA release. Supporting V17 to V21.1 (with V15 to V16 in preview) means maintaining several API generations at once. The release log shows repeated version-specific fixes (V20 CPU services in 2.27.1, V21.1 Unified layers in 2.25.1).
- **Competitive exposure.** Siemens sells its own Eigen Engineering Agent through Siemens Digital Exchange. A first-party product could narrow the market for third-party Openness tools.

**Contract terms** ([EULA 1.3](https://benesl-automation.cz/tia-mcp/eula), November 2026; [Terms](https://benesl-automation.cz/obchodni-podminky/?lang=en))

| Term | Content | Comment |
| --- | --- | --- |
| Grant | Non-exclusive, non-transferable, per Hardware ID; ENTERPRISE is a site licence per legal entity | Hardware changes are handled “individually” |
| Source | Python and JavaScript source delivered; readable, not modifiable; binary licence modules | Good for audit; no right to patch |
| Warranty | “As is”; no promise it works with every TIA version | Standard |
| Liability cap | Fees paid in the last 12 months; excludes intent, gross negligence and injury | That means €295 per seat, which is low against production-loss risk |
| Responsibility | The customer must review every change before download; the software is not a safety component | Expected |
| End of subscription | The licence stops working; projects and blocks are unaffected | No lock-in on outputs |
| Governing law | Czech Republic; the Czech text prevails over the English summary | Foreign buyers need a translation review |
| Restrictions | No use to build a competing product; no circumvention | Standard |

**Counterparty.** The vendor is a natural person, not a company. That means continuity, insurance and capacity questions for multi-site deployment. No source escrow, SLA or professional-indemnity insurance is mentioned.

## Competitive landscape

Among the products the vendor compares, TIA MCP is among the cheapest and the widest in scope; a first-party Siemens agent is the long-term threat. The table reproduces the vendor’s own [comparison page](https://benesl-automation.cz/en/tia-mcp/srovnani/) (as of 15 Dec 2026). The competitor data was not checked independently for this report.

| Product | Type | Price as published | TIA versions | AI connection |
| --- | --- | --- | --- | --- |
| TIA MCP | MCP server plus web UI, local | €295 per computer per year, or €39 per month | V17–V21.1 | Any MCP client or a local model; AI not included |
| T-IA Connect | MCP server and REST API, local | €20 per seat per 24 h; €149 per seat per month | V17–V21 | MCP clients, Ollama; AI not included |
| AnyAutomation Studio | Desktop app with assistant | CHF 110 / 330 / 550 per seat per year | V15–V21 | Own assistant, BYOK; AI paid separately |
| Coilmind | Tool driven by local MCP | Pro €59 per month | V17–V21 | Codex or Claude Code, Ollama; AI included, own key optional |
| PLC Copilot | Desktop app with AI | $99 or $499 per month; perpetual $720 | – | Built-in, credits included |
| Siemens Eigen Engineering Agent | First-party AI in TIA Portal | Not published (Siemens Digital Exchange) | – | Siemens |
| Open-source MCP servers | Community projects on Openness | Free, no warranty | Varies | Any MCP client |

The vendor’s differentiators, according to the vendor: local operation with any AI, the write safeguards, WinCC Unified and Comfort migration depth, the F-program review, PLCSIM-based virtual FAT, PDF manuals, offline licensing and a Czech VAT invoice. Of these, the write safeguards and the live-data stack are the hardest for a competitor to copy quickly.

## Risk register, open questions and recommendation

**Recommendation: go ahead with a 30-day pilot on 2–3 seats, on project copies, with the configuration below.** Make a wider roll-out depend on the vendor’s answers to the open questions and on ENTERPRISE contract terms.

| # | Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| R1 | Agent makes an unintended project change (model error or prompt injection) | Medium | Medium; caught before download if reviewed | Read-only by default (`/READONLY=1`), agent plan approval off, compile and review before download, Git diff on every change |
| R2 | Defect in one of 607 fast-built tools corrupts or misleads | Medium | Medium | Ask for the acceptance matrix; pilot the tools you need; keep TIA project archives outside TIA MCP |
| R3 | Unintended write to a running plant | Low | High | Keep PLC download and live write off by policy; lock `TIA_MCP_ALLOW_PLC_DOWNLOAD` through the environment; confirm how the device-name check is gathered |
| R4 | Project data reaches a cloud model provider | High with a cloud model | Depends on contract | Use enterprise AI agreements, or a local model for confidential projects |
| R5 | Telemetry and error reports reveal the customer and its devices | High (default on) | Low to medium | `TIA_MCP_TELEMETRY=0`, `TIA_MCP_ERROR_REPORTS=off`, `TIA_MCP_UPDATE_CHECK=0` set by GPO |
| R6 | Vendor continuity (sole trader, small team) | Medium | High after roll-out | Source is on site but not modifiable: negotiate a continuity or escrow clause and a perpetual-use right if the vendor stops trading |
| R7 | Remote mode exposes the engineering PC | Low if unused | High | Do not enable remote mode on networked engineering PCs |
| R8 | Siemens API changes or a first-party product | Medium | Medium | Short (yearly or monthly) commitments; outputs stay in standard TIA projects |
| R9 | Liability cap too low for OT use | Certain | Medium | Negotiate a higher cap and proof of insurance in the ENTERPRISE agreement |

**Questions to put to the vendor**

1. Provide the acceptance matrix shipped with the product: which tools are tested, on which TIA versions, by what method (automated against real projects, manual, or untested)?
2. How is the device-name confirmation for real-PLC actions collected: MCP elicitation, the web UI, or a tool argument the model can fill in?
3. Does any defence against prompt injection exist, for example tagging tool results as untrusted or stopping writes after reading external documents?
4. Do `tia_invoke_object_method`, `__mcp_probe` and `_MCP_Diag` respect the read-only lock, and does each take a snapshot?
5. Which libraries implement S7 PUT/GET, OPC UA and DCP, and does the PROFINET scan need Npcap?
6. Is the installer Authenticode-signed, and with which certificate? Which key signs updates, and how is it protected?
7. Is a TIA MCP SBOM and CRA vulnerability-handling policy available, as for BAVIS?
8. How many people develop and support TIA MCP, how much of the code is AI-generated, and what code-review and test process applies?
9. Can usage statistics be decoupled from the order number for ENTERPRISE customers?
10. What escrow, SLA, insurance and liability terms are available for ENTERPRISE?
11. Can remote clients ever be given write access, and how? The website says two different things.
12. After the trial, are reading and analysis free, as the GitHub README says, or does the software stop, as the website implies?

**Inconsistencies found on the website**

- The tools page header says 433 tools, 191 write tools and 52 areas; the list below it has 607, 273 and 88.
- The installation guide still names `TIA-MCP-v2.16.0-Setup.exe`, while the current version is 2.28.1.
- Usage statistics are called “anonymous”, but the EULA ties them to the order number and thus to the customer.
- The data page says writing “cannot be unlocked” for remote clients, while the FAQ says remote clients may write with “write consent”.
- The GitHub README says “reading and analysis are free”; the website describes only a 7-day trial.

## Appendix: sources and glossary

**Pages read on 2026-12-26** (all returned HTTP 200)

| Page | What it contributed |
| --- | --- |
| [TIA MCP overview](https://benesl-automation.cz/en/tia-mcp/) | 24 headline areas, how it works, safety, pricing, FAQ |
| [Getting started](https://benesl-automation.cz/en/tia-mcp/zaciname/) | Requirements, 10 prompts and the tool behind each, safeguards |
| [Installation](https://benesl-automation.cz/en/tia-mcp/instalace/) | Installer, client registration, remote tunnel on 8765, Ollama models, silent parameters |
| [Tools](https://benesl-automation.cz/en/tia-mcp/nastroje/) | All 607 tools in 88 areas with descriptions |
| [Migration](https://benesl-automation.cz/en/tia-mcp/migrace/) | Source platforms, conversion scope, limits |
| [Diagnostics](https://benesl-automation.cz/en/tia-mcp/diagnostika/) | Live-value source order and limits |
| [Data and know-how](https://benesl-automation.cz/en/tia-mcp/data-a-know-how/) | Data flows, telemetry contents, guard rails |
| [Comparison](https://benesl-automation.cz/en/tia-mcp/srovnani/) | Competitor table |
| [News](https://benesl-automation.cz/en/tia-mcp/novinky/) | Releases 2.9 to 2.28.1 |
| [AI in TIA Portal](https://benesl-automation.cz/en/tia-portal-ai/) | Positioning |
| [Documentation](https://benesl-automation.cz/en/tia-portal-ai/dokumentace/) | Handover, manuals, block help |
| [Git and versions](https://benesl-automation.cz/en/tia-portal-ai/git-verze/) | Text export, VCI, CI, releases |
| [Testing in PLCSIM](https://benesl-automation.cz/en/tia-portal-ai/testovani-plcsim/) | Unit tests, virtual FAT, PLCSIM Advanced versions |
| [WinCC Unified](https://benesl-automation.cz/en/tia-portal-ai/wincc-unified/) | HMI engineering and migration |
| [AI for TIA Portal training](https://benesl-automation.cz/en/skoleni/ai-tia-portal/) | Training offer |
| [Licences and shop](https://benesl-automation.cz/licence/?lang=en) | Prices, activation, offline licence |
| [EULA 1.3](https://benesl-automation.cz/tia-mcp/eula) | Licence, source delivery, data, liability |
| [Terms and conditions](https://benesl-automation.cz/obchodni-podminky/?lang=en) | Sales terms |
| [Security](https://benesl-automation.cz/en/bezpecnost/) | Vulnerability reporting policy |
| [About us](https://benesl-automation.cz/en/o-nas/) | Vendor, founder, history |
| [References](https://benesl-automation.cz/en/reference/) | Integration projects |
| [ENTERPRISE case study](https://benesl-automation.cz/en/reference/tia-mcp-enterprise/) | 5,600 tool calls in 26 days |
| [Articles](https://benesl-automation.cz/en/clanky/), [Products](https://benesl-automation.cz/en/produkty/), [Support](https://benesl-automation.cz/en/podpora/), [Contact](https://benesl-automation.cz/en/kontakt/) | Context only |
| [TIA MCP User Guide 2.22.0 (PDF)](https://benesl-automation.cz/download/TIA-MCP-navod-2.22.0-en.pdf) | Feature tour, safeguards, issue tracker link |
| [GitHub Tomoash/tia-portal-mcp](https://github.com/Tomoash/tia-portal-mcp) | README, plugin manifest, 24 skills, SECURITY.md |

Skipped: the integrator service and sector pages, and the other products (PNscope, BaLib, HmiLib, BAVIS, BALANS), except where TIA MCP bundles or exports to them.

**Glossary**

| Term | Meaning |
| --- | --- |
| TIA Openness | Siemens .NET API (`Siemens.Engineering`) for automating TIA Portal engineering: projects, blocks, hardware, HMI, compile, download |
| TIA Add-In | Siemens extension mechanism that adds menus inside the TIA Portal UI; `.addin` packages built against the Add-In API |
| MCP | Model Context Protocol: an open standard that lets AI clients call tools on a server over stdio or HTTP |
| SimaticML | Siemens XML format for exported blocks, UDTs and tag tables |
| SIMATIC SD | Text-based Siemens document format (V20+) for blocks, and YAML for hardware and Unified screens (V21.1) |
| VCI | Version Control Interface: TIA’s built-in sync between project objects and files |
| S7 PUT/GET | Legacy S7 communication (S7comm on TCP 102) for reading and writing absolute addresses |
| CPU Web API | JSON-RPC interface of the S7-1500 web server |
| OPC UA | IEC 62541 industrial communication standard; S7-1500 and S7-1200 G2 have a built-in server |
| PLCSIM Advanced | Siemens virtual S7-1500 with a public .NET runtime API |
| SIMIT | Siemens plant simulation for virtual commissioning |
| GraphQL / Open Pipe | Two WinCC Unified runtime interfaces for tags and alarms |
| UMAC | User Management and Access Control in TIA Portal |
| F-program | Fail-safe (safety) PLC program; changes require the safety password |
| CRA | EU Cyber Resilience Act, Regulation (EU) 2024/2847 |
| CSAF / KEV | Siemens ProductCERT advisory format / CISA Known Exploited Vulnerabilities catalogue |
