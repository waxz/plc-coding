# Coilmind vs TIA MCP: technical due diligence comparison

Dec 26, 2026

## Executive summary

**Verdict: Coilmind is the simplest and most self-contained of the four, and the narrowest.** It is a Windows desktop agent for TIA Portal V17–V21 with the AI model included in the price. It writes LAD and SCL only if the block compiles, takes a snapshot before each block or HMI-screen change, and tests on PLCSIM Advanced. By design it never downloads to a real PLC. It deliberately leaves out hardware, drives, PROFINET and live plant work. TIA MCP covers far more ground and keeps cloud AI out of the vendor’s hands. Coilmind suits a single engineer who wants block-level help without buying or running a separate AI subscription. Its evidence base is thinner than the others’ (see Scope).

**Key differences**

| Dimension | Coilmind | TIA MCP | AnyAutomation Studio | T-IA Connect |
| --- | --- | --- | --- | --- |
| Product type | Desktop agent; also a local MCP server that takes whole tasks from Claude Code or Codex | MCP server plus web UI | Desktop IDE with agent | .NET service: REST, MCP, Copilot |
| AI model | Included (cloud inference at DeepInfra and Fireworks, US); own OpenAI-compatible key or local Ollama optional | Bring your own client or model | Bring your own key, subscription or local model | Bring your own key or local model |
| TIA versions | V17–V21 | V17–V21.1 | V15–V21 | V17–V21 |
| Scope | Blocks (LAD, SCL; no F-blocks), STL migration, PLCSIM tests, WinCC Unified screens, analysis, translation | 607 tools across PLC, HMI, hardware, drives, network, live data, docs, Git | Broad IDE across 4 vendor platforms | Broad REST/MCP platform |
| Hardware, drives, PROFINET | Out of scope, “not planning to” | Yes | Yes | Yes |
| Real-PLC download | Never | Off by default, triple gate | Possible, behind approval | One approval |
| Live plant data | None stated | OPC UA, Web API, PUT/GET | Own S7 and OPC UA clients | Through Openness online |
| Backup before change | Snapshot before every block and HMI-screen change; none for tags, tag tables, UDTs | Snapshot before every write | Diff before import | Not automatic |
| Price per seat per year | €290 / 590 / 1,490 (task-capped, AI included) | €295 (AI extra) | CHF 110 / 330 / 550 (AI extra) | €1,788 (AI extra) |
| Trial | 14 days, 25 tasks, no card | 7 days, 50 writes | 14 days, Pro+ | None |
| Vendor | Individual developer (“Cirill”) at svghmi.pro; legal entity not found | Sole trader, Czech Republic | Sole proprietorship, Switzerland | Individual entrepreneur or SAS, France |

**Main risks for Coilmind:**

- With the bundled model, prompts and project context go to US inference providers.
- Usage is capped at about 85, 240 or 1,000 tasks a month.
- Tag and UDT changes have no snapshot.
- There is no stated Git, CI or audit trail.
- No legal entity or terms could be verified.
- The vendor is a one-person business that says itself it is not for large teams or buyers needing an SLA.

## Scope, method and evidence levels

**The evidence base for Coilmind is weaker than for the other three products.** The vendor site, svghmi.pro, sits behind a Vercel security checkpoint. On 2026-12-26 every automated request returned HTTP 429: the product page, pricing, capabilities, llms.txt and sitemap. No Internet Archive copies of the Coilmind pages exist. The checkpoint was not bypassed.

The Coilmind facts below therefore come from four kinds of secondary source:

| Evidence level | Source | Reliability |
| --- | --- | --- |
| Excerpt | Search-engine excerpts of Coilmind’s own pages (product page, capabilities, pricing, “when not for you”, Claude/Codex page, privacy page, comparison page), retrieved through web search on 2026-12-26; the pages themselves could not be opened | Vendor wording, but partial and unverified against the live page |
| Competitor table | [TIA MCP comparison](https://benesl-automation.cz/en/tia-mcp/srovnani/) (as of 15 Dec 2026) and [T-IA Connect comparison](https://t-ia-connect.com/en/mcp-tia-portal-comparison) (16 Dec 2026), both fetched | Competitors summarising Coilmind’s pages |
| Third-party article | [“Two Routes to Connect AI to TIA Portal”](https://dev.to/tiaforge/two-routes-to-connect-ai-to-tia-portal-6-tools-and-only-4-can-write-lad-534h), DEV Community, 5 Nov 2026, fetched | Written by tia-forge, maker of the competing TiaLink; vendor pages read 2 Oct and 25 Oct 2026 |
| Inferred | Reconstructed from the Siemens interfaces available | As in the earlier reports |

The TIA MCP, AnyAutomation Studio and T-IA Connect figures come from the earlier reports: [TIA MCP](tia_mcp_benesl_automation_technical_due_diligence_report.md), [T-IA Connect](t_ia_connect_vs_tia_mcp_technical_due_diligence_comparison.md) and [AnyAutomation Studio](anyautomation_studio_vs_tia_mcp_technical_due_diligence_comparison.md). Before relying on any Coilmind claim here, open the cited Coilmind page in a browser.

## Vendor and product overview

Coilmind is a side line of svghmi.pro, a one-person WinCC Unified widget business, sold as a task-metered subscription that includes the AI.

| Item | Coilmind | TIA MCP |
| --- | --- | --- |
| Vendor | svghmi.pro. The German product page says it is “developed and maintained by a Siemens PLC engineer”, named as Cirill, with e-mail support *(excerpt)*. No imprint, legal entity or address could be checked | Ing. Tomáš Benešl, sole trader, company ID 04250435, Czech Republic |
| Other products | SVG-to-SVGHMI converter, AI widget generator and Custom Web Controls for WinCC Unified, sold with credit packs (5 for €5 to 500 for €190); an MCP server for WinCC Unified widgets ([svghmi.pro/mcp](https://svghmi.pro/mcp)) *(excerpt)* | PNscope, BAVIS SCADA, integration services |
| History | “First release: date not published” ([T-IA Connect comparison](https://t-ia-connect.com/en/mcp-tia-portal-comparison)); described by vendor pages read on 2 Oct 2026 (DEV article) | Public history from 2.9 on 3 Oct 2026 |
| Form | Windows desktop app next to TIA Portal; attaches to a project already open in TIA Portal and does not open projects itself; sets up Openness access “with one Windows prompt” *(excerpt)* | Python server, web UI, add-in |
| Positioning | “Route A, purpose-built agent: the client is theirs, the model can be yours” (DEV article). Its own “when not for you” page excludes non-Windows users, anyone needing HMI devices created, large teams and buyers needing a formal SLA *(excerpt)* | Route B: your agent plus a tool server |

**Plans** (per licence, prices as given in search excerpts of the vendor pages; VAT not stated):

| Plan | Monthly | Yearly | Tasks per month | Devices | Requests per minute |
| --- | --- | --- | --- | --- | --- |
| Starter | €29 | €290 | about 85 | 2 | 10 |
| Basic | €59 | €590 | about 240 | 4 | 15 |
| Premium | €149 | €1,490 | about 1,000 | 10 | 25 |
| Trial | Free, 14 days | – | 25 in total | – | – |

Usage is metered as fair use over a rolling 7-day window. A task may involve several internal model calls but counts once. The cloud AI is included with “no tokens to buy”, and every plan can instead use the customer’s own OpenAI-compatible key or a local Ollama model *(excerpt)*. Whether tasks run with your own key or a local model still count against the cap is not stated. The TIA MCP comparison of 15 Dec 2026 lists only “Pro €59 per month”, so plan names may have changed recently.

**Cost per seat per year:** Starter €290 including AI, against TIA MCP’s €295 plus whatever AI subscription the engineer uses. At heavy use, Coilmind’s Premium plan (€1,490) costs more than TIA MCP plus a typical paid AI plan.

## Feature inventory

Coilmind’s [capabilities page](https://svghmi.pro/coilmind/capabilities) groups its features into analysis, PLC programming, legacy migration, testing, WinCC Unified, translation, templates and rollback *(excerpt; the page itself could not be opened)*. The table maps each group to TIA MCP.

| Coilmind area | Vendor description (from excerpts and competitor tables) | TIA MCP equivalent | Edge |
| --- | --- | --- | --- |
| Project analysis | Explains FBs, FCs, OBs and DBs; cross references and call graphs; flags logic inconsistencies; documentation and Mermaid flowcharts; dashboards for architecture, project health, instance usage, reusable blocks, statistics | Reading and analysis, call hierarchy, review, unused objects, project audit | Even; Coilmind adds dashboards |
| LAD generation | Builds the LAD block itself, checks the network topology before writing, imports only if it compiles ([AI ladder logic page](https://svghmi.pro/coilmind/ai-ladder-logic-tia-portal)) | LAD/FBD from JSON spec via SimaticML; compile-fix loop | Even |
| SCL and other blocks | “All blocks except F-blocks, SCL” (T-IA Connect comparison); compile gate after every import | SCL, LAD, FBD, DBs, UDTs; F-LAD/F-FBD experimental | Even; Coilmind excludes F-blocks entirely |
| Legacy migration | STL rewritten to SCL or LAD, “proven by the original’s tests” ([STL page](https://svghmi.pro/coilmind/stl-to-scl-lad)); does not write new STL | STL to SCL; LAD/FBD to SCL; migration from Beckhoff, B&R, CODESYS, Schneider | TIA MCP wider; Coilmind’s test-backed STL conversion is a strong idea |
| Testing | Unit tests for LAD and SCL blocks on PLCSIM Advanced V3–V6; scaffolds a suite from a spec; downloads to the simulator, never to real hardware ([PLCSIM page](https://svghmi.pro/coilmind/plcsim-unit-tests)) | Unit tests, Excel scenarios, virtual FAT with process models, Test Suite, SIMIT | TIA MCP |
| WinCC Unified | Screens, items, every item property, dynamizations, event and dynamization JavaScript, tags and tag tables; will not add the HMI device itself | Over 100 Unified tools, Comfort migration, runtime, HMI tests | TIA MCP |
| Translation, templates | Listed as feature groups; details not visible in excerpts | Project translation with glossary; spec-to-project templates | Not comparable |
| Rollback | Local snapshot before every block and HMI-screen change, one-click restore from history; no snapshot for tags, tag tables and UDTs (“undo those in TIA”) | Snapshot before every write, restore, backup diff | TIA MCP |
| Agent integration | A local MCP server lets Claude Code, Codex, Claude Desktop or OpenCode hand Coilmind a whole task, which it carries out in TIA itself, instead of exposing raw Openness calls ([Claude/Codex page](https://svghmi.pro/coilmind/claude-codex-chatgpt-tia-portal)) | 607 fine-grained tools plus guided workflows | Different design |
| Hardware, drives, PROFINET | Out of scope: “does none of it and isn’t planning to” | Hardware, IP plan, PROFINET scan, Startdrive, Motion | TIA MCP |

**Not found for Coilmind** in any source: Git or version-control export, CI, online and download, live PLC values, OPC UA, safety-program review, security or UMAC, libraries, documentation PDFs, a TIA Portal add-in, a REST API.

**Only in Coilmind:** the AI model included in the price; task-level MCP delegation; test-proven STL migration as a stated workflow; project dashboards.

## Technical implementation by interface

Coilmind uses Openness and PLCSIM Advanced only, and adds a vendor-run inference path; TIA MCP adds live-plant connectors and leaves inference to the customer.

| Interface | Coilmind: how it is done | TIA MCP: how it is done | Assessment |
| --- | --- | --- | --- |
| TIA Openness | Attaches to a project already open in TIA Portal V17–V21; sets up Openness access itself “with one Windows prompt and no manual whitelisting” *(excerpt)*. That prompt is most likely the UAC elevation to join the “Siemens TIA Openness” group plus TIA’s own access dialog *(inferred)*. Implementation language not stated | Python + pythonnet; attaches or starts TIA, several instances | Same API. Coilmind cannot open or create projects, which narrows its scope |
| Block writing | LAD built by Coilmind (topology checked before writing), then imported and compiled; the change is applied only if it compiles *(excerpt)*. Most likely SimaticML for LAD and external SCL sources *(inferred)* | SCL external source; LAD/FBD SimaticML; compile-fix loop | Equivalent compile gate |
| Rollback | Local snapshot before each block and HMI-screen change; restore from history *(excerpt)*. Probably an Openness export to XML or a Unified screen dump before the write *(inferred)*. Tags, tag tables and UDTs have no snapshot *(excerpt)* | Snapshot before every write, including tags and UDTs; no backup means no write | TIA MCP more complete |
| TIA Portal add-in | None found | Read-only context-menu add-in | TIA MCP only |
| MCP | Local MCP server; “any client that can reach a local MCP server” (Codex, Claude Code, Claude Desktop, OpenCode). Tools are task-level: “takes the whole task and does the TIA part itself” *(excerpt)*. Transport not stated | stdio locally; HTTP with OAuth remotely; 607 fine-grained tools | Coilmind’s design hides Openness detail from the outer agent but runs a second model inside, so the outer agent cannot see each step |
| AI inference | Bundled cloud model through DeepInfra, Inc. and Fireworks AI, Inc. (US); own OpenAI-compatible key; or local Ollama. Model names not stated *(excerpt)* | No bundled model; customer’s client or key | Coilmind is the only one of the four whose vendor routes your project context to inference it chose |
| S7 / OPC UA / Web API | None found | OPC UA, S7-1500 Web API, S7 PUT/GET | TIA MCP only |
| PLCSIM Advanced | Unit tests on PLCSIM Advanced V3–V6; download to the simulator only *(excerpt; competitor tables)*. Through the Simulation Runtime API *(inferred)*. V7/V8, which match TIA V20/V21, are not listed | Simulation Runtime API, V4–V8 by TIA version | Coilmind’s stated PLCSIM range may lag its TIA range; ask |
| Real-PLC download | Never: “never to real hardware” *(excerpt)* | Possible only after a person enables it, then token plus device name | Coilmind safest by omission |
| Version control and CI | None found | Git, VCI, SIMATIC SD, CI with JUnit | TIA MCP only |
| Licensing | Online licence with a 14-day offline grace period *(excerpt)* | Offline signed key | TIA MCP for isolated networks |

## Architecture

Coilmind puts a second AI model of its own between the engineer (or an outer agent) and TIA Portal. It has no link to real PLCs.

*Diagram: Coilmind runs its own model between your agent and TIA Portal (Coilmind architecture · reconstructed from search excerpts and competitor pages)*

Engineering workstation, Windows<br>
Coilmind app<br>
Task engine · inner AI model plans · and runs the task · compile gate on blocks<br>
Local MCP server · takes whole tasks, · not raw Openness · calls<br>
Snapshots · blocks, HMI screens only<br>
TIA Portal V17–V21 · Openness · attaches to open project<br>
PLCSIM Advanced · unit tests, V3–V6 stated<br>
You, in the app · chat and dashboards<br>
Outer agent · Claude Code, Codex, · Claude Desktop, · OpenCode<br>
AI inference · DeepInfra, Fireworks (US) · or own key, or Ollama<br>
Licence server · 14-day offline grace<br>
Real PLCs · never downloaded · no connection

With the default bundled model, the task engine’s prompts and project context go to US inference providers; with your own key or Ollama they go where you choose. Compared with the [TIA MCP architecture](tia_mcp_benesl_automation_technical_due_diligence_report.md), it has fewer parts: no web UI, add-in, live-plant connectors or Git. The inner model makes delegated tasks harder for the outer agent to inspect step by step. The internal component split shown is inferred from the vendor’s descriptions.

## Security, safety and OT risk compared

Coilmind limits plant risk by leaving out every online function, but it adds a data-flow risk: with the default model, project context goes to US inference providers chosen by the vendor.

| Control | Coilmind | TIA MCP | Safer |
| --- | --- | --- | --- |
| Real-PLC download and live writes | Not offered at all | Off by default, triple gate | Coilmind (by design) |
| Project writes | Compile gate for blocks; snapshot for blocks and HMI screens; approval steps not described in excerpts | Global write lock, snapshot before every write, plans, audit log | TIA MCP |
| Tags, tag tables, UDTs | No snapshot, no compile gate | Snapshot | TIA MCP |
| Safety program | F-blocks excluded from generation | Read and review; F-changes need the safety login | Both conservative |
| Default AI data path | Prompt and the project context it needs go to DeepInfra or Fireworks (US); vendor says it keeps no copy of prompts or project ([privacy](https://svghmi.pro/page-privacy), excerpt) | Goes to whatever provider the customer configured; nothing via the vendor | TIA MCP |
| Logs at the vendor | Tool-call logs are “usage data”, kept up to 14 months; whether they contain project-derived content is not stated *(excerpt)* | Usage counts and anonymised error reports, tied to order number | Unclear; ask Coilmind |
| Error monitoring | Runs on the vendor’s own server, not a third party *(excerpt)* | Vendor server | Even |
| Local option | Ollama; vendor warns local models are weaker | Any local model | Even |
| Audit trail | Not found | `write_audit.jsonl` | TIA MCP |

**GDPR and export.** For EU customers, the bundled model means a transfer of engineering data to US processors. This needs a data-processing agreement and a transfer mechanism. No DPA or terms could be checked. Customers under NDA should use their own key with an EU-resident provider, or Ollama.

**Prompt injection** risk is lower than for the broader tools, because Coilmind has no online or hardware tools. Block and HMI writes remain exposed.

## Licensing, commercial and legal compared

Coilmind’s contract terms could not be read; the commercial model is clear, the legal one is not.

| Term | Coilmind | TIA MCP |
| --- | --- | --- |
| Licence form | Subscription per licence; device count per plan (2, 4 or 10); task quota with rolling 7-day fair use | Per hardware ID, unlimited writes |
| Offline use | 14-day offline grace | Offline signed key |
| AI cost | Included (bundled model) | Customer’s own |
| Trial | 14 days, 25 tasks, no card | 7 days, 50 writes |
| Terms, EULA, liability, governing law | Not checked: pages unreachable | EULA 1.3: liability capped at 12 months of fees; Czech law |
| Legal entity | Not found; site names an individual developer | Sole trader with company ID |
| Support | E-mail; the vendor says it is not for buyers needing a formal SLA | E-mail; ENTERPRISE by agreement |
| Siemens position | Independent | Independent |

The “2, 4 or 10 devices” limit suggests one licence can be used on several PCs, unlike TIA MCP’s one seat per computer. Whether a device means a PC or a TIA instance is not stated.

## Risk register, open questions and recommendation

**Recommendation.** For a team, prefer TIA MCP (or AnyAutomation Studio): Coilmind’s own pages say it is not built for large teams or SLA buyers, and it lacks Git, CI and hardware. Coilmind is worth a 14-day trial for an individual engineer whose work is mostly LAD and SCL blocks, STL clean-up and Unified screens, especially one without a separate AI subscription. Use your own key or Ollama for confidential projects. Ask for the terms, the DPA and the legal entity before paying.

| # | Risk (Coilmind) | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| C1 | Project context sent to US inference providers under the default model | High if default used | Medium (confidentiality, GDPR transfer) | Own key with an EU provider, or Ollama; get a DPA |
| C2 | No legal entity or contract terms verifiable | Certain until resolved | Medium | Request imprint, EULA, liability and governing law in writing |
| C3 | Tag, tag-table and UDT changes cannot be rolled back in Coilmind | Medium | Low to medium | Archive the project before sessions; keep a Git export with another tool |
| C4 | Task quota runs out mid-project | Medium on Starter | Low | Size the plan; confirm whether own-key tasks count |
| C5 | Inner model hides the steps of a delegated task from the outer agent | Medium | Medium | Review snapshot history and compile results after each task |
| C6 | One-person vendor | Medium | High for team adoption | Use for individual productivity only, not as team infrastructure |
| C7 | PLCSIM support stated only for V3–V6 | Unknown | Medium on TIA V20/V21 | Confirm PLCSIM V7/V8 support |
| C8 | Evidence gap: vendor pages not verified for this report | Certain | Medium | Open the cited pages in a browser before deciding |

**Questions to put to Coilmind**

1. What is the legal entity, address and VAT number behind svghmi.pro? Where are the EULA and terms?
2. Which models run on DeepInfra and Fireworks? Is there a DPA, and is EU-only inference available?
3. Do the 14-month tool-call logs contain block code, tag names or any other project content?
4. Are tasks run with my own key or Ollama counted against the monthly quota?
5. Is there an approval step before each write, or only the compile gate and snapshot?
6. Can tags, tag tables and UDTs get snapshots?
7. Which PLCSIM Advanced versions are supported with TIA V20 and V21?
8. Is Git export, an audit log or a team licence planned?
9. What does “device” mean in the plan limits: PC, user or TIA instance?
10. How many people build and support Coilmind, and since when has it been sold?

## Appendix: sources

**Coilmind pages cited through search-engine excerpts** (2026-12-26; each returned HTTP 429 to automated requests and could not be opened):

| Page | What the excerpt contributed |
| --- | --- |
| [Coilmind product page](https://svghmi.pro/coilmind) | V17–V21, Windows, LAD that compiles, snapshots, US inference, local MCP |
| [Capabilities](https://svghmi.pro/coilmind/capabilities) | Feature groups, HMI scope, out-of-scope hardware, drives, PROFINET |
| [Claude, Codex or ChatGPT with TIA Portal](https://svghmi.pro/coilmind/claude-codex-chatgpt-tia-portal) | Task-level MCP, attach to open project, one Windows prompt, snapshot and compile-gate rules |
| [AI ladder logic](https://svghmi.pro/coilmind/ai-ladder-logic-tia-portal) | LAD built, topology checked, compile gate |
| [STL to SCL or LAD](https://svghmi.pro/coilmind/stl-to-scl-lad) | Test-proven STL migration |
| [PLCSIM unit tests](https://svghmi.pro/coilmind/plcsim-unit-tests) | Unit tests on PLCSIM Advanced |
| [When Coilmind is not for you](https://svghmi.pro/coilmind/when-not-for-you) | Exclusions: non-Windows, HMI devices, large teams, SLA |
| [Coilmind vs Siemens Eigen](https://svghmi.pro/coilmind/vs-siemens-copilot) | Plans, task limits, fair use, 14-day offline grace |
| [AI tools compared](https://svghmi.pro/coilmind/tia-portal-ai-tools-compared) | Prices €29/59/149, PLCSIM V3–V6 |
| [German Claude/ChatGPT page](https://svghmi.pro/de/coilmind/claude-chatgpt-tia-portal) | Developer named as Cirill, a Siemens PLC engineer |
| [Privacy conditions](https://svghmi.pro/page-privacy) | DeepInfra and Fireworks, no project storage, 14-month tool logs, own error monitoring |
| [svghmi.pro FAQ](https://svghmi.pro/faq), [AI widget generator](https://svghmi.pro/ai-generator), [MCP for widgets](https://svghmi.pro/mcp) | Credit packs, related products |

**Pages fetched and read in full**

| Page | What it contributed |
| --- | --- |
| [DEV Community: Two Routes to Connect AI to TIA Portal](https://dev.to/tiaforge/two-routes-to-connect-ai-to-tia-portal-6-tools-and-only-4-can-write-lad-534h) (5 Nov 2026, by the maker of TiaLink) | Route A classification, all blocks except F-blocks, PLCSIM V3–V6, own key optional |
| [T-IA Connect comparison](https://t-ia-connect.com/en/mcp-tia-portal-comparison) (16 Dec 2026) | V17–V21, HMI scope, snapshot and compile, AI included, Ollama, release date not published |
| [TIA MCP comparison](https://benesl-automation.cz/en/tia-mcp/srovnani/) (15 Dec 2026) | Pro €59 per month, local MCP with Codex and Claude Code, AI included |

The other three products’ sources are listed in their own reports.
