# T-IA Connect vs TIA MCP: technical due diligence comparison

Dec 26, 2026

## Executive summary

**Verdict: the two products target different buyers.** T-IA Connect (version 2.7.365) is a native .NET integration platform: a documented REST API, an MCP server, an in-app Copilot, a VS Code extension and CODESYS support. TIA MCP (2.28.1) is an AI-first MCP server with stronger write safeguards and live-plant connectors, at about one sixth of the price. Choose T-IA Connect when TIA Portal must be driven from scripts, CI, MES or in-house tools over HTTP. Choose TIA MCP for AI-assisted engineering and service work at the lowest risk and cost.

**Key differences**

| Dimension | T-IA Connect | TIA MCP |
| --- | --- | --- |
| Core stack | Native .NET desktop app calling Openness directly *(stated)* | Python server calling Openness through pythonnet *(stated)* |
| Programmatic interface | REST API (577 endpoints, Swagger/OpenAPI) plus MCP | MCP only; the web UI is internal |
| MCP size (vendor count) | 500 tools; 191 read, 134 write without approval, 168 write or delete with local approval | 607 tools; 334 read, 273 write, every write snapshotted |
| Real-PLC download | One local approval | Off by default; person-enabled switch, 5-minute token, device name retyped |
| Live plant data | Through Openness online only; no OPC UA, Web API or PUT/GET client stated | OPC UA, S7-1500 Web API, S7 PUT/GET, PLCSIM, Unified GraphQL |
| TIA Portal add-in | None advertised | Read-only right-click Copilot |
| Air-gapped use | No: install and activation need internet; licence checked online periodically | Yes: licence file, offline check |
| Beyond Siemens | CODESYS V3 (20 tools), VS Code extension, Classroom mode | Migration from Beckhoff, B&R, CODESYS, Schneider; SIMATIC AX module |
| Price per seat per year | €1,788 at list (€149 per month; first month €100), or €20 per day | €295 (€220 from 10 seats) |
| Track record | v1.0 July 2025, about 18 months | Public history from 2.9 in October 2026, about 3 months |
| Vendor | Franck Pichard, individual entrepreneur, Paris (legal notice); terms name FeelAutom SAS | Tomáš Benešl, individual entrepreneur, Czech Republic |

**Main risks for T-IA Connect:**

- 134 write tools run with no approval step, and the Copilot’s autonomous mode skips confirmations.
- A single approval is enough to download to a real PLC.
- It needs internet for activation and periodic licence checks.
- The legal entity is stated two different ways.
- The price is high for multi-seat teams.

**Main risks for TIA MCP** (from the earlier report): a very young release history, a sole-trader vendor, telemetry on by default, and the AI may write locally straight after installation.

## Scope, method and evidence levels

This comparison applies the method of the [TIA MCP due diligence report](tia_mcp_benesl_automation_technical_due_diligence_report.md) to T-IA Connect by FeelAutom SAS. It covers all 49 English pages linked from t-ia-connect.com, plus its machine-readable `llms.txt`, all fetched on 2026-12-26. The TIA MCP figures come from that report, which used the same date. Neither product was installed or run, and neither vendor was contacted.

**T-IA Connect pages read:** home, Features, MCP server, comparison, Pricing (day pass and monthly), How the Copilot works, API reference, REST API, Siemens PLC API, Openness, compatibility matrix, Agent Gateway (zero trust), MCP broker help, SmartScreen help, on-premise AI, code generation, SCL generation, V19 AI generation, Claude, ChatGPT, AI assistant, Siemens Copilot alternative, source control, test harness, SIMATIC AX, VS Code extension, C# guide, instructions guide, integration, tutorials, video tutorials, classroom, students, partners, reviews, offers, blog, about, security, privacy, terms, sales terms, refunds, legal notice, support, contact, FAQ and sitemap. Links are in the appendix.

**Evidence levels** are the same as in the TIA MCP report:

| Level | Meaning |
| --- | --- |
| Stated | The vendor says how it is done |
| Inferred | The vendor names only the outcome; the mechanism is reconstructed from the Siemens interfaces available |
| Unverified | Needs a hands-on trial or a vendor answer |

Vendor-published feature counts (endpoints, tools) are not comparable across products: each vendor splits actions into tools differently.

## Vendor and product overview

Both vendors are individual entrepreneurs (T-IA Connect in France, TIA MCP in the Czech Republic); T-IA Connect has the longer history, and TIA MCP the lower price.

| Item | T-IA Connect | TIA MCP |
| --- | --- | --- |
| Legal entity | [Legal notice](https://t-ia-connect.com/en/legal-mentions): Franck Pichard, individual entrepreneur, SIRET 514 554 005 00041, 6 Rue d’Armaillé, 75017 Paris. [Terms](https://t-ia-connect.com/en/terms) and `llms.txt`: “FeelAutom SAS, registered in France” | Ing. Tomáš Benešl, individual entrepreneur, company ID 04250435, Slavkov |
| Brand | FeelAutom (“Designed in France”) | Benešl Automation |
| History | v1.0 July 2025; 2.7.365 on 16 Dec 2026; v3 planned January 2027 ([vendor comparison](https://t-ia-connect.com/en/mcp-tia-portal-comparison)) | 2.9 on 3 Oct 2026; 2.28.1 on 23 Dec 2026 |
| Delivery form | Closed .NET binaries; reverse engineering prohibited | Python/JavaScript source, readable, not modifiable |
| Install path | `C:\Program Files\FeelAutomCorp\TiaConnect\` ([MCP broker help](https://t-ia-connect.com/en/help/mcp-broker)) | `C:\TIA-MCP`, no admin rights |
| TIA versions | V17–V21 officially (home page says V17–V21.1; offers page says V15–V21 across VMs); V16 unofficial | V17–V21.1; V15–V16 preview |
| Platform | Windows only; VM supported (one seat per active VM instance) | Windows only; VM supported with 30-day online renewal |
| Social proof | “Hundreds” of engineers; 8 reviews averaging 4.8/5 on the pricing page, one naming Grob Systems | One anonymous ENTERPRISE customer, “dozens” of seats |
| Other offers | Affiliate and reseller program; free one-year student key; Classroom mode for PLC teaching | PNscope, BAVIS SCADA, integration services |
| Support languages | English, French | Czech, English (docs also in German) |

**Pricing compared** (list prices, excl. VAT):

| Scenario | T-IA Connect | TIA MCP |
| --- | --- | --- |
| Evaluation | No free trial: €20 for 24 h, or €100 for the first month | Free 7-day trial, 50 writes |
| 1 seat, 1 year | €100 + 11 × €149 = €1,739 first year, then €1,788 per year | €295 |
| 5 seats, 1 year (steady state) | €8,940 at monthly list price; annual price via quote configurator not published | €1,250 |
| Over 20 seats | Enterprise on request | ENTERPRISE on request |
| Refunds | None after purchase, except unresolved major defects ([refund policy](https://t-ia-connect.com/en/license/refunds)) | Not stated |

T-IA Connect bills per seat through an online account (“SoftLicence” activation); devices can be unlinked from the dashboard and moved. TIA MCP binds the licence to a hardware ID; moving it needs the vendor’s help.

## Feature inventory

T-IA Connect lists 500 MCP tools in 36 categories ([Features](https://t-ia-connect.com/en/features), [MCP server](https://t-ia-connect.com/en/mcp-server-tia-portal)); 493 rows could be parsed from the public catalogue. The table maps each category to the closest TIA MCP area. Counts are each vendor’s own and only show relative depth.

| T-IA Connect category | Tools | Vendor description (condensed) | TIA MCP equivalent | Edge |
| --- | --- | --- | --- | --- |
| Project management | 25 | Open, create, save, archive, retrieve, attach to a TIA process, async jobs, artifact store | Core, instances and projects | Even |
| Devices and hardware | 36 | Add and plug modules, change CPU, subnets, PROFINET identity, AML import/export, GSD inspection, EPLAN AML reconciliation | Hardware and networks, IP plan, modules | Even |
| Communication settings | 6 | PG/PC access points in the Windows registry, parameter sets | Not covered | T-IA Connect |
| CPU services | 7 | OPC UA and web-server users, CPU device services | Security and users | Even |
| PLC software, block generation | 31 + 4 | Blocks in SCL, LAD, FBD, STL, GRAPH; interface members; `generate_and_import_block`; DB snapshots (V21) | PLC programming, reading, refactoring | Even; TIA MCP deeper on analysis |
| Software units | 7 | Units and relations | Software Units (7) | Even |
| Tags, UDTs | 25 + 10 | Tags, constants, tag tables, UDT folders, CSV/XLSX/XML import | PLC programming, tags in Excel | Even |
| Watch and force | 12 | Watch and force tables | Commissioning (18) | Even |
| PLC alarms | 11 | Alarm text lists, XLSX export of instance texts | Alarms, alarm review (ISA-18.2) | TIA MCP |
| HMI | 54 | Screens, items, tags, alarms, scripts, animations, runtime settings, connections | Unified, Comfort, migration, runtime (over 100) | TIA MCP |
| Online and download | 15 | Go online, download, upload, compare, online diagnostics, stop CPU, online passwords | Online CPU service, live values, commissioning | TIA MCP for live data |
| PLCSim simulation | 45 | PLCSIM Advanced instances, batch read/write, widgets, profiles | Simulation and virtual FAT (12) | T-IA Connect on control depth |
| PLC tests, FAT/SAT | 5 + 3 | JSON test cases with four assertion types; FAT and SAT reports | Unit tests, scenarios, virtual FAT with process models, Test Suite | TIA MCP |
| Libraries | 21 | Global libraries, type version compare, archive | Libraries (14) | Even |
| Motion and drives | 12 | Technology objects, drive parameters | Drives and Motion (37) | TIA MCP |
| Safety | 8 | Safety runtime groups and related settings | F-program review, signatures, SVA (9) | TIA MCP on review |
| Security and users | 27 | UMAC users and roles, CPU security wizard, master secret, local secret vault | Security and users (15) | Even |
| History and snapshots | 4 | Create and list snapshots, history stats | Snapshot before every write, restore, diff | TIA MCP |
| Source control, VCI | 19 + 7 | Embedded Git (LibGit2Sharp): branch, commit, merge, push, pull; VCI workspaces | Git, CI, VCI, fingerprints | Even |
| Workplans, pipelines, patterns | 14 + 9 + 5 | Phased Workplans with artifacts and logs; CI/CD pipeline templates; 40 industrial block patterns | Guided workflows, Git and CI, block patterns, company standard | Even |
| Reports | 2 | Project report and deliverable | Handover PDF, operator manual, change report (more) | TIA MCP |
| AI assistant | 9 | In-app Copilot chat, history, provider switch | Web UI copilot | Even |
| LLM tips | 11 | Community knowledge base of LLM tips: submit, upvote, send to vendor, BugTrace tickets | Error reports to vendor | Different model |
| Knowledge, documentation, custom docs | 3 + 3 + 5 | Search TIA help and Siemens cloud docs; RAG over your own PDFs (1,500-char chunks) | Offline help, device manuals, EPLAN PDF index | Even |
| Discovery, server and system | 5 + 13 | Tool catalogue, installed TIA versions, licence features, approval registry | Core, `tia_doctor` | Even |
| Bridge (broker) | 7 | Route MCP calls across several open project instances | Multiple TIA instances (2.24) | Even |
| CODESYS | 20 | Create CODESYS projects, POUs in ST and LD, build, deploy, devices | Migration from CODESYS only | T-IA Connect |

**Only in T-IA Connect:** a public REST API with Swagger, a VS Code / Cursor / Windsurf extension (SCL/STL editing, LAD/FBD/GRAPH viewer, compile with diagnostics), driving CODESYS V3, Classroom mode for teaching, PG/PC access-point management, and an AgentGateway zero-trust proxy recipe.

**Only in TIA MCP:** a TIA Portal add-in; live-plant diagnostics (OPC UA, Web API, PUT/GET, EPLAN tracing); WinCC Unified runtime access and Playwright HMI tests; migration from other PLC brands; PROFINET network scan; firmware vulnerability check and SBOM; SIMIT; operator manuals; and the IEC 62443 service map.

## Technical implementation by interface

Both products sit on TIA Openness. T-IA Connect wraps it in a .NET service with REST and MCP front ends; TIA MCP wraps it in a Python MCP server and adds separate runtime connectors to the plant.

| Interface | T-IA Connect: how it is done | TIA MCP: how it is done | Assessment |
| --- | --- | --- | --- |
| TIA Openness | Native .NET: “wraps the official Siemens TIA Portal Openness API (.NET/COM)” *(stated)*. Job queue for sequential execution, thread management *(stated)*; per-project instances on ports 9001, 9002… behind a broker *(stated)*, so most likely one worker process per TIA instance *(inferred)* | Python loads `Siemens.Engineering.dll` through pythonnet *(stated)*; worker process for long jobs; several instances since 2.24 | Native .NET avoids a bridge layer and is the more conventional Openness stack. Both handle multi-instance |
| Block writing | `create_program_block`, `generate_and_import_block` for SCL, LAD, FBD, STL, GRAPH *(stated)*; SimaticML import *(inferred)*. Old `create_scl_block` deprecated for “SIMPLE logic only” | SCL external source plus `GenerateBlocksFromSource`; LAD/FBD from JSON to SimaticML; interface edits by export-modify-import | Same Openness routes. Both compile after import |
| TIA Portal Add-In | None advertised; the Add-In framework is mentioned only as something it “leverages” *(unverified)* | Read-only context-menu add-in for V17–V21.1, passes the selection to the server | TIA MCP only |
| REST API | 577 endpoints, Swagger UI, versioned contract, access key and usage limits, long jobs tracked live *(stated)*. Examples use `localhost:5000/api/...` on one page and port 9000 on others. SignalR push for job progress *(stated)* | None public | T-IA Connect only. The main reason to choose it for CI, MES or ERP integration |
| MCP transport | HTTP/SSE at `http://localhost:9000/mcp` (broker) with `X-API-KEY` header; `TiaPortalApi.McpBridge.exe` as a stdio bridge with broker auto-discovery; `--api-key-env` for VM, WSL or container clients *(stated)* | stdio for local clients *(inferred)*; HTTP at `127.0.0.1:8765/mcp` for remote, through the customer’s tunnel with OAuth *(stated)* | Both sound. T-IA Connect is LAN and VM oriented with an API key; TIA MCP is internet-tunnel oriented with OAuth |
| MCP tool safety classes | Three classes shown per tool: Read (191), Write (134, no approval), Write or Delete with “Local approval” (168) *(stated)*. Approval rules live in an “MCP Approval Center” *(stated in video list)* | MCP annotations on every tool; server-side write lock, snapshots and plans apply to all writes | TIA MCP’s gate is global; T-IA Connect’s is per tool |
| Tool exposure | Copilot sends only keyword-selected categories, capped at 128 tools *(stated)*; full 500 over MCP; VS Code extension writes an `mcp.json` with “100+ tools” | Profiles (core 41 to full 607) plus `tia_find_tools` / `tia_call_tool` | Similar answers to the same client limits |
| OPC UA | Engineering only: reads the CPU OPC UA server config; creates or deletes OPC UA users *(stated)*. No OPC UA client for live values stated | Engineering (server interfaces, UANodeSet import/export) plus an OPC UA client for live diagnostics | TIA MCP wider |
| S7 and CPU Web API | Not used. Online work goes through Openness: `go_online`, `download_to_plc`, `upload_from_plc`, `compare_online_offline`, `get_cpu_online_diagnostics`, `stop_cpu` *(stated)* | Web API (JSON-RPC over HTTPS), S7 PUT/GET, plus Openness download | T-IA Connect needs a TIA online connection for any live data; TIA MCP can read a CPU without one |
| PLCSIM Advanced | 45 tools: instances, power, RUN/STOP, memory reset, batch read/write, simulation profiles, widgets *(stated)*; Simulation Runtime API *(inferred)* | Simulation Runtime API with named calls (`ArchiveStorage`/`RetrieveStorage`), unit tests, scenarios, process models | T-IA Connect richer on raw control; TIA MCP richer on test content |
| Test harness | `.test.json` cases in `.tia-connect/tests/`: setup, steps, four assertion types (exact, tolerance, range, not-equal), teardown; PLCSIM Advanced only; results in `last-results.json` *(stated)* | Generated `UT_<block>` FBs inside the PLC, Excel scenarios, virtual FAT with closed-loop models, TIA Test Suite | T-IA Connect tests from outside (black box); TIA MCP tests from inside the PLC and at plant level |
| WinCC Unified runtime | Not covered: no GraphQL, Open Pipe or browser automation stated | GraphQL, Open Pipe, Playwright | TIA MCP only |
| Git | Embedded LibGit2Sharp (no Git install); blocks as SimaticML XML, hardware as AML, an `XmlNormalizer` to remove false diffs; repo in `.tia-connect/source/` *(stated)*. `vcs_restore` does not re-import into TIA yet (“UTF-16 encoding issue”) *(stated)* | Git CLI; text export plus SIMATIC SD (`.s7dcl`, YAML) options; CI with JUnit output | Both good; T-IA Connect’s restore gap and TIA MCP’s need for a Git install are the respective weak points |
| AI provider path | In-app Copilot calls OpenAI, Anthropic, Gemini, Groq or a custom OpenAI-compatible endpoint directly; keys encrypted with Windows DPAPI *(stated)*. Dual-model routing (reasoning plus code model) for custom providers; PDF RAG in 1,500-character chunks | Web UI copilot with keys in `.env` or a local model; agents bring their own model | T-IA Connect stores keys better (DPAPI vs a plain `.env` file) |
| Licensing mechanism | SoftLicence online activation; periodic online check; no offline install *(stated)* | Signed licence key checked offline; licence file for air-gapped PCs | TIA MCP fits isolated OT networks |
| Beyond TIA | CODESYS V3 projects (20 tools) *(stated)*, probably through the CODESYS scripting interface *(inferred)* | SIMATIC AX module; WinCC V8 preview | Different directions |

The T-IA Connect Copilot’s default models listed on the [Copilot page](https://t-ia-connect.com/en/how-tia-portal-copilot-works) are dated (gpt-4o, gemini-1.5-flash, claude-sonnet-4-20250514). This suggests the page, not necessarily the product, is behind.

## Architecture

T-IA Connect is one .NET service with three front ends (MCP broker, REST API, Copilot) over TIA Openness, PLCSIM Advanced and CODESYS.

*Diagram: T-IA Connect exposes Openness as REST and MCP; plant download needs one approval (T-IA Connect architecture · reconstructed from vendor pages)*

Engineering workstation or VM, Windows<br>
T-IA Connect (.NET)<br>
MCP broker · localhost:9000/mcp · routes to project · instances 9001, 9002…<br>
REST API · 577 endpoints, Swagger · job queue, SignalR · access key, usage limits<br>
Copilot and Workplans · BYOK keys in DPAPI · 128-tool selection · Approval Center rules<br>
Embedded Git · LibGit2Sharp, SimaticML<br>
TIA Portal V17–V21 · Openness API (.NET) · instance per project<br>
PLCSIM Advanced · 45 tools, test harness<br>
CODESYS V3 · 20 tools, projects and POUs<br>
MCP clients · Claude, Cursor, VS Code · stdio via McpBridge.exe · or HTTP, X-API-KEY<br>
Scripts, CI, MES · Python, PowerShell · Jenkins, GitLab CI · HTTP and JSON<br>
VS Code extension · SCL and STL editor · REST client<br>
Plant PLCs · Openness online only · download: 1 approval<br>
LLM provider · cloud API or Ollama · BYOK, direct call<br>
FeelAutom servers · online activation · usage stats, LLM tips

Ports 9000 and 9001+, McpBridge.exe, LibGit2Sharp, DPAPI and SignalR are stated by the vendor; one TIA process per project instance is inferred from the broker design. Compared with the [TIA MCP architecture](tia_mcp_benesl_automation_technical_due_diligence_report.md), it adds a REST front end and CODESYS. It lacks the TIA add-in, the OPC UA, Web API and PUT/GET connectors to the plant, and the Unified runtime link.

## Security, safety and OT risk compared

TIA MCP protects the plant and the project more strictly by default; T-IA Connect relies on per-tool approval and, for stricter control, an external proxy.

| Control | T-IA Connect | TIA MCP | Stricter |
| --- | --- | --- | --- |
| Download to a real PLC | `download_to_plc` needs one local approval | Off by default; person enables it; preview, 5-minute one-time token, device name retyped | TIA MCP |
| Other online actions | `go_online` and `stop_cpu` need local approval; `upload_from_plc` needs none | Live writes off by default, same gate as download | TIA MCP |
| Project writes | 134 write tools run without approval; 168 need local approval | All 273 write tools pass the global write lock and take a snapshot first | TIA MCP |
| Backup before change | `create_snapshot` exists (4 history tools); automatic snapshot before each write not stated | Snapshot before every write; no backup, no write | TIA MCP |
| Global read-only switch | Not stated | Persistent lock; only a person unlocks | TIA MCP |
| Copilot autonomy | “Autonomous mode” skips confirmations before destructive actions *(stated)*; anti-loop limits | Agent plan approval can be taken away from the AI | TIA MCP |
| Tool filtering | Its own [Agent Gateway page](https://t-ia-connect.com/en/agent-gateway-mcp-zero-trust) says “standard MCP connections give the AI agent full access to all 500 tools with no filtering” and recommends Solo.io AgentGateway for deny rules and audit | Profiles; read-only profile is a hard boundary | TIA MCP natively; T-IA Connect with a proxy |
| Audit log | Home page: “Full log, every action recorded”; Agent Gateway page: “no centralized log” without a proxy | `logs/write_audit.jsonl` with secrets masked | TIA MCP (documented) |
| Secrets | DPAPI-encrypted vault; `store_secret`; master-secret tools; passwords “never shown to the AI” | Passwords from a file or environment variable, never in chat | T-IA Connect (encryption at rest) |
| API authentication | `X-API-KEY` on REST and MCP; LAN and VM access with URL ACLs and firewall rules | Web UI on 127.0.0.1 with token; remote via OAuth and owner code, hashed tokens | Comparable |
| Code signing | “Certified binaries and PowerShell scripts”; still a SmartScreen help page | Signed update packages; SHA-256 on the installer; SmartScreen warning | Comparable; ask both for the certificate |
| Vulnerability policy | security.txt, 5-day acknowledgement, 10-day assessment, 90-day fix target, CRA-referenced; no advisories yet ([Security](https://t-ia-connect.com/en/security)) | security.txt, 5-day acknowledgement, 14-day assessment | T-IA Connect (more complete) |

**Data leaving the site**

- **T-IA Connect:** “anonymous usage statistics” may be collected (feature use, error reports, system info); the terms describe no opt-out. The community LLM-tips knowledge base can submit, upvote and send “anonymized” tips to the vendor, with a preview first. `search_online_docs` queries Siemens’ cloud documentation. Online activation and periodic licence checks are mandatory.
- **TIA MCP:** usage statistics and error reports on by default but switchable; they are tied to the order number. Licence checks are offline.
- **Both:** project content goes to the AI provider when a cloud model is used, and stays local with a local model.

**Prompt injection** affects both equally. Project text reaches the model as tool results. Neither vendor documents a defence, and T-IA Connect’s 134 unapproved write tools and autonomous mode widen the blast radius.

## Licensing, commercial and legal compared

The contract terms are close; the differences are price, offline use and code access.

| Term | T-IA Connect ([Terms and EULA](https://t-ia-connect.com/en/terms), April 2026; [GTS](https://t-ia-connect.com/en/sales-terms)) | TIA MCP (EULA 1.3, November 2026) |
| --- | --- | --- |
| Grant | Limited, non-exclusive, non-transferable, revocable; tied to the user account; one device per seat, movable from the dashboard | Non-exclusive, non-transferable; tied to a hardware ID; moves handled by the vendor |
| Code access | Closed; reverse engineering and decompiling prohibited | Source readable; modification blocks writes |
| Activation | Online only; periodic online check; features may be restricted if the check fails for “an extended period” | Offline check of a signed key; VMs renew online every 30 days |
| Liability cap | Fees paid in the last 12 months; no liability for damage to projects, PLC programs or equipment | Fees paid in the last 12 months; excludes intent, gross negligence, injury |
| Backups | Customer must back up projects before use | Customer must review changes; product snapshots every write |
| Service changes | Vendor may modify, suspend or discontinue any part of the service; updates may break backward compatibility | Updates included during subscription; signed |
| Termination | Immediate on breach, without notice | On expiry or breach |
| Refunds | None, except unresolved major defects | Not stated |
| Law and courts | French law; Paris courts | Czech law; Czech courts; Czech text prevails |
| Siemens position | Requires TIA Portal Professional or higher with Openness; no Siemens partnership stated | Requires Openness; “not a Siemens product” |

**Contradictions on the T-IA Connect site that a buyer should resolve in writing**

- The legal notice names an individual entrepreneur (Franck Pichard, SIRET 514 554 005 00041); the terms name FeelAutom SAS.
- The FAQ says updates are “included for 1 year” and you can keep the current version afterwards; the terms describe a pure subscription.
- The FAQ mentions a “free version” with one device change a day; the terms say there is no free plan.
- The [students page](https://t-ia-connect.com/en/students) offers a free one-year key; the terms say there is “no free student licence”.
- TIA support is given as V17–V21, V17–V21.1 and V15–V21 on different pages.
- The REST examples use port 5000 on one page and 9000 elsewhere.

## Risk register, open questions and recommendation

**Recommendation.** For AI-assisted PLC, HMI and service work on Siemens projects, pilot TIA MCP first: it is cheaper, gates plant writes more strictly and works offline. Shortlist T-IA Connect where a documented REST API, VS Code workflow or CODESYS support is a requirement, and pilot it behind an MCP proxy with deny rules for unapproved write tools. Budget €100 for a one-month T-IA Connect evaluation; TIA MCP’s trial is free.

| # | Risk (T-IA Connect) | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| T1 | Agent changes the project through one of 134 write tools with no approval | Medium | Medium | Approval Center rules on all writes, or AgentGateway deny rules; Git commit before each session |
| T2 | Copilot autonomous mode runs destructive steps without confirmation | Medium if enabled | Medium | Forbid autonomous mode by policy |
| T3 | Real-PLC download after a single click | Low | High | Restrict online access points on engineering PCs; separate commissioning accounts |
| T4 | No snapshot before a write; Git restore does not re-import | Medium | Medium | Manual TIA archive before AI sessions; ask for automatic snapshots |
| T5 | Licence check fails on isolated OT networks | High in air-gapped sites | Medium | Confirm an offline or Enterprise licensing route before purchase |
| T6 | Unclear contracting entity (individual vs SAS) | Certain until resolved | Medium | Contract with the named legal entity; get its registration extract |
| T7 | Cost at scale (€1,788 per seat per year at list) | Certain | Medium | Use the annual quote configurator or Enterprise terms |
| T8 | Usage statistics with no stated opt-out | Medium | Low | Ask for an opt-out switch and a data list |
| T9 | Vendor continuity (individual entrepreneur) | Medium | High | Escrow or continuity clause; REST scripts keep value only while the product exists |

**Questions to put to T-IA Connect**

1. Which legal entity sells and supports the product: Franck Pichard EI or FeelAutom SAS? Please send the registration extract.
2. Can every write tool be set to require approval, and can that setting be locked by an administrator?
3. Is a snapshot taken automatically before each write? When will `vcs_restore` re-import into TIA?
4. What exactly does the PLC download approval show, and can it require a second factor such as retyping the device name?
5. Is there an offline or air-gapped licence for OT networks?
6. What do the usage statistics contain, and can they be turned off?
7. Is the audit log built in? Where is it stored, and what does it record?
8. What is the annual price per seat from the quote configurator for 5, 10 and 25 seats?
9. Is a TIA Portal add-in planned? Is reading live values through OPC UA or the Web API planned?
10. Which code-signing certificate signs the installer and the MCP bridge?

**Questions still open for TIA MCP** are in the [TIA MCP report](tia_mcp_benesl_automation_technical_due_diligence_report.md): the acceptance matrix, how the device-name confirmation is collected, defences against prompt injection, and telemetry tied to the order number.

## Appendix: sources

All pages below were fetched on 2026-12-26 and returned HTTP 200. The TIA MCP sources are listed in the [TIA MCP report](tia_mcp_benesl_automation_technical_due_diligence_report.md).

| T-IA Connect page | What it contributed |
| --- | --- |
| [Home](https://t-ia-connect.com/en) | Positioning, 577 endpoints, 500 tools, platform overview |
| [llms.txt](https://t-ia-connect.com/llms.txt) | Version 2.7.365, licensing summary, FeelAutom SAS |
| [Features](https://t-ia-connect.com/en/features) | 36 categories with counts, REST examples |
| [MCP server](https://t-ia-connect.com/en/mcp-server-tia-portal) | Full tool list with Read / Write / Local approval classes, port 9000 |
| [How the Copilot works](https://t-ia-connect.com/en/how-tia-portal-copilot-works) | Providers, DPAPI, tool selection, autonomous mode, SignalR |
| [MCP broker help](https://t-ia-connect.com/en/help/mcp-broker) | Broker, McpBridge.exe, project ports, API key |
| [Agent Gateway](https://t-ia-connect.com/en/agent-gateway-mcp-zero-trust) | Zero-trust proxy, admission of no native filtering |
| [Source control](https://t-ia-connect.com/en/plc-source-control) | LibGit2Sharp, SimaticML/AML export, restore limit |
| [Test harness](https://t-ia-connect.com/en/plc-test-harness) | Test format and assertions |
| [Compatibility matrix](https://t-ia-connect.com/en/compatibility-tia-portal-openness) | Openness features by TIA version |
| [VS Code extension](https://t-ia-connect.com/en/t-ia-connect-vscode-extension) | Editor integration |
| [Siemens PLC API](https://t-ia-connect.com/en/siemens-plc-api), [REST API](https://t-ia-connect.com/en/tia-portal-rest-api), [Openness](https://t-ia-connect.com/en/tia-openness), [C#](https://t-ia-connect.com/en/tia-portal-csharp) | REST usage, online and download |
| [Comparison](https://t-ia-connect.com/en/mcp-tia-portal-comparison) | History (v1.0 July 2025), 11 competitors (TIA MCP not included) |
| [Pricing](https://t-ia-connect.com/en/pricing), [Day pass](https://t-ia-connect.com/en/pricing/day-pass), [Monthly](https://t-ia-connect.com/en/pricing/monthly), [Offers](https://t-ia-connect.com/en/offers) | Prices, evaluation, multi-VM |
| [Terms and EULA](https://t-ia-connect.com/en/terms), [GTS](https://t-ia-connect.com/en/sales-terms), [Refunds](https://t-ia-connect.com/en/license/refunds), [Privacy](https://t-ia-connect.com/en/privacy) | Contract and data terms |
| [Legal notice](https://t-ia-connect.com/en/legal-mentions), [About](https://t-ia-connect.com/en/about) | Publisher identity, mission |
| [Security](https://t-ia-connect.com/en/security), [SmartScreen help](https://t-ia-connect.com/en/help/smartscreen) | Disclosure policy, signing |
| [FAQ](https://t-ia-connect.com/en/faq), [Students](https://t-ia-connect.com/en/students), [Classroom](https://t-ia-connect.com/en/classroom) | Licensing details and contradictions |
| Other pages: on-premise AI, code generation, SCL generation, V19 generation, Claude, ChatGPT, AI assistant, Siemens Copilot alternative, SIMATIC AX, instructions, integration, tutorials, video tutorials, partners, reviews, blog, support, contact, sitemap | Context; no new technical facts beyond those cited |
