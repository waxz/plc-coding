# AnyAutomation Studio vs TIA MCP: technical due diligence comparison

Dec 26, 2026

## Executive summary

**Verdict: AnyAutomation Studio is the most complete engineering IDE of the three; TIA MCP is the strictest and cheapest way to plug your own AI client into TIA Portal.** Studio is a Windows desktop IDE with a built-in AI agent, not an MCP server. It covers TIA Portal V15–V21, CODESYS, OMRON Sysmac, ABB robots and EPLAN, and has its own native S7 and OPC UA clients. It also has the cleanest data posture: no telemetry at all. TIA MCP remains ahead on WinCC Unified depth, Siemens-specific checks and gating of real-PLC writes, and costs less per seat.

**Key differences**

| Dimension | AnyAutomation Studio | TIA MCP | T-IA Connect |
| --- | --- | --- | --- |
| Product type | Desktop IDE with built-in agent (VS Code-style workbench) | MCP server plus web UI for your AI client | .NET service with REST API, MCP server and Copilot |
| Exposes MCP to other AI clients | No; a separate product, TIA Openness Manager MCP, does | Yes | Yes |
| TIA versions | V15–V21 | V17–V21.1 (V15–V16 preview) | V17–V21 |
| Other platforms | CODESYS 3.5, OMRON Sysmac, ABB RAPID, EPLAN P8, MQTT, FUXA SCADA | SIMATIC AX; migration from Beckhoff, B&R, CODESYS, Schneider | CODESYS V3 |
| Live plant access | Own S7 client (encrypted, S7-1200/1500) and OPC UA client; read, write, force, trace | OPC UA, CPU Web API, S7 PUT/GET, Unified GraphQL | Through Openness online only |
| Project without TIA Portal | Opens .ap15–.ap21 files read-only without TIA | No | No |
| Write gate | Per-tool level (ask, session, always, deny); diff before import; an “allow all tools” mode exists | Global write lock, snapshot before every write, plans | Per tool; 134 tools without approval |
| Real-PLC download by AI | Possible, behind tool approval plus Studio’s stop/reinitialize dialogs | Off by default; switch, 5-minute token, device name retyped | One local approval |
| Telemetry | None; licence server only | Usage stats and error reports on by default (switchable) | “Anonymous usage statistics”, no opt-out stated |
| Offline | Works about 2 weeks between online checks | Fully offline with licence file | Needs internet to install and activate |
| Price per seat per year | CHF 110 Basic / 330 Pro / 550 Pro+ | €295 (€220 from 10 seats) | €1,788 at monthly list price |
| Free trial | 14 days on Pro+, no card | 7 days, 50 writes | None (€100 first month) |
| Vendor | AnyAutomation, Inh. Brzozowski: sole proprietorship, Effretikon, Switzerland | Sole trader, Czech Republic | Individual entrepreneur or SAS, France |

**Main risks for AnyAutomation Studio:**

- An “allow all tools” mode can remove most confirmations.
- MCP servers declared in a trusted project folder start without a separate approval.
- Unit tests can run against a real S7 PLC.
- Signing in with a Claude Pro/Max or ChatGPT subscription must be checked against those providers’ terms.
- The EULA forbids use in EU AI Act high-risk settings (including energy and water infrastructure) without the user’s own conformity assessment.
- The vendor is a sole proprietor.

## Scope, method and evidence levels

This comparison applies the method of the [TIA MCP due diligence report](tia_mcp_benesl_automation_technical_due_diligence_report.md) to AnyAutomation Studio. It covers all 118 English pages in the anyautomation.ch sitemap (product pages, 70 documentation pages, blog guides, legal pages) and the site’s 119 KB `llms.txt`, all fetched on 2026-12-26. T-IA Connect appears as a third column where it helps, with figures from the [T-IA Connect comparison](t_ia_connect_vs_tia_mcp_technical_due_diligence_comparison.md). No product was installed or run, and no vendor was contacted.

**Evidence levels** are the same as in the earlier reports:

| Level | Meaning |
| --- | --- |
| Stated | The vendor says how it is done |
| Inferred | The vendor names only the outcome; the mechanism is reconstructed from the interfaces available |
| Unverified | Needs a hands-on trial or a vendor answer |

AnyAutomation publishes no tool or endpoint count, so depth is compared feature by feature, not by number.

## Vendor and product overview

AnyAutomation is a Swiss sole proprietorship that ships one IDE plus a separate MCP server, priced in three tiers.

| Item | AnyAutomation Studio | TIA MCP |
| --- | --- | --- |
| Legal entity | AnyAutomation, Inh. Brzozowski (a Swiss sole proprietorship), Rappenstrasse 9, 8307 Effretikon; UID CHE-341.595.058 ([Imprint](https://anyautomation.ch/en/imprint)). Describes itself as “a Swiss software company” ([About](https://anyautomation.ch/en/about)) | Ing. Tomáš Benešl, sole trader, Slavkov, Czech Republic |
| History | © 2025–2026; version 1.149.1 on 16 Dec 2026, according to the T-IA Connect comparison page. The site’s own release-notes page loads its data from a script that could not be read | 2.9 on 3 Oct 2026; 2.28.1 on 23 Dec 2026 |
| Product form | Signed Windows installer, admin rights, system-wide; optional components (forge, codesys, unittesting, hwsim, eplan, codebaseindex, clirunner); `/VERYSILENT` deployment ([Installation](https://anyautomation.ch/en/docs/installation)) | Per-user installer, no admin; Python source |
| UI | VS Code-style workbench: Command Palette, Activity Bar, Marketplace, Agents window, 14 display languages *(stated)*. It is most likely built on Code-OSS *(inferred)* | Localhost web UI in 4 languages |
| Companion product | [TIA Openness Manager MCP](https://tiaopenessmanager.ch/en): an MCP server for TIA V15–V21 that serves Claude Code, Codex, Cursor, Copilot and Gemini CLI. A desktop window shows every call and asks “Allow Once” before each change | – |
| Services | Custom extensions, remote training (EN/DE) | Integration services, training |
| Support | support@anyautomation.ch; priority for Pro+ | E-mail |

**Plans** ([Studio pricing](https://anyautomation.ch/en/studio), [Licensing](https://anyautomation.ch/en/docs/licensing)), per named user, excl. VAT:

| Plan | Price | What it unlocks |
| --- | --- | --- |
| Basic | CHF 10 per month or 110 per year | Connect, browse, AI chat, Canvas, compare, project search, small import/export (up to 50 files) |
| Pro | CHF 30 per month or 330 per year | Engineering toolset: offline project opening, block creation, hardware, Unified editing, libraries, VCI, CODESYS engineering; manual use of OPC UA, S7, MQTT, PLCSIM, SCADA; Visual Context |
| Pro+ | CHF 50 per month or 550 per year | Test and commissioning: unit tests, online commissioning, FAT/SAT report, hardware simulation; the AI working on live PLCs, PLCSIM and SCADA; Forge, EPLAN, OMRON, ABB |
| Teams | Offer on invoice, fixed term | Pro or Pro+ seats at plan price; organisation with up to two admins |

**5 seats for a year:** Studio Pro+ costs CHF 2,750, against €1,250 for TIA MCP and €8,940 for T-IA Connect at monthly list price. No currency conversion is applied. The licence binds to one named person on one machine at a time. Machine switches are self-service up to a limit, and the software keeps working offline for about two weeks between checks.

## Feature inventory

The table lists Studio’s feature areas as its [Feature overview](https://anyautomation.ch/en/docs/features) and 70 documentation pages describe them, maps each to TIA MCP, and gives the lowest Studio plan that includes it.

| Studio feature | Vendor description (condensed) | Plan | TIA MCP equivalent | Edge |
| --- | --- | --- | --- | --- |
| AI chat and agent | Project-aware chat; per-message model picker; skills; sub-agents; `/compact`, `/cost`; context explorer; Agents window running sessions side by side to compare models | Basic | Your own MCP client, or the web UI copilot | Studio on UX; TIA MCP on client choice |
| SCL generation and refactoring | SCL with real tag names, STL-to-SCL conversion, explanation, documentation; diff before every import; compile gate | Basic / Pro | SCL, LAD, FBD generation, compile-fix loop, refactoring | TIA MCP for LAD/FBD |
| Project explorer and search | Code display, graphical block view, Quick Open, project-wide search, where-used, find unused | Basic | Reading, cross references, unused objects | Even |
| Offline project opening | Opens .ap15–.ap21 and .zap archives without TIA Portal; SCL/STL editable in session only; graphics read-only; the agent can read it | Pro | Not available | Studio |
| Import / export and compare | Bulk export of blocks, types, HMI and hardware to Git-friendly text; Compare Editor for project vs project or folder; Automation Compare Tool | Basic (50 files) / Pro | Text export, SIMATIC SD, diff | Even |
| Git and CI | Built-in Git client (stage, commit, branch, sync); `tia-test-runner` CLI with JUnit XML for GitLab and Jenkins; re-run only affected suites | Pro / Pro+ | Git and CI with JUnit, releases, company standard | Even |
| Unit testing | JSON test suites; runs on PLCSIM Advanced V3+ **or a real S7 PLC**; coverage and mutation runs; flaky-test detection; values restored after the run; CODESYS tests | Pro+ | Unit tests, scenarios, virtual FAT with process models, Test Suite | Studio on test tooling; TIA MCP on plant-level FAT |
| PLC / OPC UA / MQTT client | OPC UA with endpoint and security choice and user certificates; own S7 client with TLS; MQTT with Sparkplug B; watch tables, write, force, CSV logger | Pro (manual) / Pro+ (AI) | OPC UA, Web API, PUT/GET reads for diagnostics; live writes off by default | Studio on breadth |
| Trace | Record OPC UA, S7 and MQTT signals with triggers and measurements; AI analyses the samples cycle by cycle | Pro / Pro+ | Fault recorder, TIA Trace import | Studio |
| Going online, download | Go online, online/offline compare, full download via TIA Portal with stop and reinitialize prompts, upload, protected-CPU sign-in, drive parameter upload | Pro+ | Download gated off by default; online compare | Different gates |
| Commissioning report | FAT/SAT report from the project, tick IO points on site, live checks over S7 or OPC UA, PDF with company cover | Pro+ | FAT/SAT checklists, live I/O test | Even |
| Hardware and drives | Hardware editor (PROFINET names, IPs, addresses, ports), AML exchange; SINAMICS drive editor with download to the drive and online parameters | Pro | Hardware, IP plan, Startdrive tools | Even |
| PLCSIM and hardware simulation | PLCSIM Advanced instances with live tags; simulation of field devices | Pro / Pro+ | PLCSIM Advanced, process models, SIMIT | Even |
| WinCC Unified | Read and export on every plan; create, change and delete screens, tags, alarms, scripts on Pro | Pro | Over 100 Unified tools, Comfort migration, runtime, HMI tests | TIA MCP |
| Forge library | Reusable block-type library built from existing blocks, deployed to a PLC in one command | Pro+ | Library tools, BA block library | Studio |
| EPLAN Electric P8 | 17 doc pages: hardware import into TIA, tag tables from EPLAN signals, reports, wiring, revisions, macros, project check, live link to a running EPLAN | Pro+ | EPLAN PDF lookup in diagnostics, AML exchange | Studio |
| SCADA | Builds FUXA web dashboards from PLC signals over OPC UA, S7 or MQTT | Pro / Pro+ | Export to BAVIS web SCADA | Even |
| Canvas | The agent builds live dashboards bound to controller values | Basic | Not available | Studio |
| Visual Context | The agent lists windows, reads them, takes screenshots and, after confirmation, clicks or types in allowed applications | Pro | Not available | Studio (with risk) |
| Codebase index | Local semantic search over project code | Pro | Tool search, project notes | Studio |
| Security and passwords | Project security view (users, roles, policies, certificates); AES-256-GCM vault for know-how passwords with bulk protect/unprotect | Pro | UMAC, protection tools; passwords from files | Studio on the vault |
| Multi-user | Open, edit and commit TIA Multiuser sessions without TIA staying open | Pro | Multiuser tools | Even |
| Other platforms | CODESYS 3.5 (edit, compile, online, tests), OMRON Sysmac (ST and ladder as XML, import, simulator), ABB RAPID on IRC5 and OmniCore | Pro / Pro+ | Migration from other platforms only | Studio |
| External MCP servers | Studio is an MCP client: add stdio or HTTP servers; built-in GitHub MCP server, off by default | Basic | – (TIA MCP is itself a server) | Different role |

**Only in TIA MCP:** a TIA Portal add-in; WinCC Unified runtime access and Playwright HMI tests; migration from other PLC brands into TIA; a 48-rule F-program review; firmware vulnerability check and SBOM; IEC 62443 service map; operator manuals and handover PDFs; and use from any MCP client without changing IDE.

## Technical implementation by interface

Studio puts Openness, its own S7 and OPC UA stacks, and the AI agent in one desktop process; TIA MCP is a separate server that relies on Siemens’ documented runtime interfaces.

| Interface | AnyAutomation Studio: how it is done | TIA MCP: how it is done | Assessment |
| --- | --- | --- | --- |
| TIA Openness | Official Openness for V15–V21; user in the “Siemens TIA Openness” group; attach to a running instance or open by path *(stated)*. Blocks imported from SCL or SimaticML with a diff shown first, then compiled *(stated)* | Python + pythonnet over `Siemens.Engineering.dll` | Same API. Studio supports two older TIA versions (V15, V16) officially |
| Project files without TIA | Reads .ap15–.ap21 and .zap archives directly; SCL and STL editable in session; LAD, FBD, GRAPH and DBs read-only; file never changed *(stated)* | – | Implies a parser for Siemens’ proprietary project format *(inferred)*. Useful, but it can break with any TIA update; ask how it is maintained |
| TIA Portal add-in | None. Studio is its own IDE next to TIA; it can “go online in TIA Portal” through Openness *(stated)* | Read-only context-menu add-in | TIA MCP only |
| MCP | Client only: stdio or HTTP servers added by the user; a built-in GitHub MCP server; “Studio does not expose itself as an MCP server” *(stated)*. Server role is in TIA Openness Manager MCP, which has a desktop approval window with “Allow Once” per change *(stated)* | Server: stdio locally, HTTP with OAuth remotely | Different architecture. AnyAutomation’s MCP product gets human confirmation out of band, a stronger pattern than in-band confirmation |
| AI providers | Sign-in with Claude Pro/Max (reuses a Claude Code login), ChatGPT/Codex, xAI, Qwen; API keys for 20+ providers; Azure OpenAI, Vertex AI, Bedrock; local Ollama, LM Studio, vLLM, SGLang; Cloudflare AI Gateway *(stated)* | Any MCP client; web UI copilot with a key or local model | Studio widest. Subscription sign-in to a third-party app must be checked against each provider’s terms |
| Tool approvals | Per tool or group: Ask Every Time, Allow in This Session, Always Allow, Always Deny. Destructive actions say they cannot be undone; diff before import; read tools run silently. A mode where “the chat approves tools on its own” exists, but Always Deny still holds *(stated)* | Global write lock, snapshot before every write, plans, audit log | Studio’s model is flexible; TIA MCP’s is harder to weaken by accident |
| S7 communication | Own “S7 Native” client for S7-1200/1500. Every connection is encrypted with TLS, with certificate trust prompts; it browses the CPU address space, opens block source straight from an S7-1500, and reads, writes and forces values *(stated)*. This is Siemens’ current secure protocol (S7CommPlus with TLS), implemented independently *(inferred)* | S7 PUT/GET (legacy S7comm), for reads only | Studio’s stack is far more capable and works with modern S7-1500 security. An independent implementation of a proprietary protocol carries maintenance and support-boundary risk with Siemens; ask the vendor |
| OPC UA | Full client: endpoint discovery, security mode and policy, user certificates (PFX, P12, PEM, DER), server-certificate management, metadata, events, alarms *(stated)* | Client for live reads; server interfaces through Openness | Studio deeper. Note that unit-test connectivity checks accept the server certificate without asking *(stated)* |
| CPU Web API | Not mentioned | JSON-RPC to the S7-1500 web server | TIA MCP only |
| PLCSIM Advanced | Instance management and live tags; unit tests on PLCSIM V3.0+ *(stated)* | Simulation Runtime API, unit tests, scenarios, process models, SIMIT | Even |
| Unit-test runner | JSON suites, cycle-based Arrange-Act-Assert, watch timelines up to 100,000 cycles, coverage, mutation, flaky quarantine; `tia-test-runner` CLI for CI; values written by the test are restored when it ends *(stated)* | Generated `UT_<block>` FBs plus result DB; PC-side SCL interpreter | Studio’s runner is the most mature of the three |
| Download | Full download (program plus hardware) through TIA Portal only while TIA is offline with the PLC. Studio never stops the CPU or reinitializes DBs silently: it asks “Stop \<CPU> at \<address>…?” first *(stated)*. The assistant can trigger a download *(stated)* | Off by default; person-enabled switch, token, retyped device name | TIA MCP stricter by default; Studio’s stop/reinit prompts are good practice |
| UI computer use | Visual Context reads windows of allowed processes through UI Automation and screenshots, and clicks or types after confirmation *(stated; mechanism inferred)* | – | Powerful, and a new attack surface |
| Credentials | OS credential vault for API keys, OAuth tokens, PLCSIM secrets, Git tokens, MCP credentials; AES-256-GCM vault with PBKDF2 for know-how passwords *(stated)* | Passwords from file or environment variable; API keys in `.env` | Studio best |
| Licensing | Online validation with signed responses, about 2 weeks offline grace, account-bound *(stated)* | Offline signed key | TIA MCP for air-gapped sites |
| Other platforms | CODESYS (PLCopenXML, compile, online), OMRON Sysmac (IEC 61131-10 XML import through Sysmac Studio), ABB (RobotStudio or Robot Communication Runtime) *(stated)* | SIMATIC AX, migration converters | Studio widest |

## Architecture

Studio is one desktop IDE that holds the agent, the Openness tools, its own PLC clients, a test runner and connectors to other vendors’ tools.

*Diagram: Studio puts the agent, Openness and its own PLC clients in one desktop app (AnyAutomation Studio architecture · reconstructed from vendor pages)*

Engineering workstation, Windows 10/11<br>
AnyAutomation Studio (desktop IDE)<br>
AI agent and chat · per-tool approvals · diff before import · skills, sub-agents<br>
MCP client · external stdio/HTTP · servers, GitHub MCP · not an MCP server<br>
TIA tools (Openness) · V15–V21, import, compile · offline .ap reader<br>
PLC clients · S7 Native (TLS), OPC UA · MQTT, trace, logger<br>
Test runner · PLCSIM or real S7 PLC · tia-test-runner CLI<br>
Other platforms · CODESYS, OMRON, ABB · EPLAN P8, FUXA SCADA<br>
Visual Context · reads and clicks apps<br>
Secrets · OS vault, AES-256 vault<br>
TIA Portal V15–V21 · Openness API · downloads go through TIA<br>
PLCSIM Advanced · instances, live tags, tests<br>
Vendor tools on the PC · CODESYS IDE, Sysmac Studio · RobotStudio, EPLAN P8<br>
Allowlisted apps · clicks after confirmation<br>
Plant controllers · S7-1200/1500, CODESYS · ABB IRC5, OmniCore<br>
AI providers · Claude, GPT, Gemini… · or Ollama, vLLM<br>
MCP servers · user-added, stdio · or HTTP<br>
Licence server · IDs and timestamp · no telemetry

The plant link runs straight from Studio’s S7 and OPC UA clients, not through TIA Portal, which is why its approval settings matter. Compared with the [TIA MCP architecture](tia_mcp_benesl_automation_technical_due_diligence_report.md), Studio replaces “your AI client plus a server” with one IDE. It adds CODESYS, OMRON, ABB, EPLAN and offline project reading, but has no TIA add-in, CPU Web API or Unified runtime link.

## Security, safety and OT risk compared

Studio has the best data hygiene of the three; TIA MCP has the hardest default gates on writes. Studio reaches deeper into running plants, so its approval settings matter more.

| Control | AnyAutomation Studio | TIA MCP | Stricter |
| --- | --- | --- | --- |
| Telemetry | None: “no usage statistics, no tracking and no automatically sent error reports”; logs leave only when the user exports them ([Security](https://anyautomation.ch/en/security)) | Usage stats and error reports on by default; switchable | Studio |
| Outbound connections | Licence server only: customer ID, hardware ID, Windows account ID, timestamp; signed responses; EU backend | Licence, update check, telemetry, optional vulnerability DB download | Studio |
| Project data to AI | Only what the user adds to the chat or the agent reads through tools; local models supported | Same principle | Even |
| Project writes | Per-tool approval levels; diff before import; destructive actions flagged; an auto-approve mode exists | Global lock, snapshot before every write, plans, JSONL audit | TIA MCP |
| Live PLC writes | AI writes after confirmation (Pro+); the one-line preview “is what the assistant states and is not checked against the” controller *(stated)* | Off by default; person switch, token, device name retyped | TIA MCP |
| Download | Assistant can download; stop and reinitialize always asked separately | Off by default, triple gate | TIA MCP |
| Tests on real hardware | Unit tests can run on a real S7 PLC; written values restored after the run | PLCSIM only for tests | TIA MCP |
| MCP supply chain | MCP servers declared in a trusted project folder start without a separate approval; EULA disclaims harm from external MCP servers | Not applicable (no client) | TIA MCP |
| Computer use | Visual Context clicks and types in allowlisted apps after confirmation (or pre-allowed) | None | TIA MCP |
| Credentials | OS credential vault; AES-256-GCM know-how vault (CSV export is clear text, the EULA warns) | File or environment variable | Studio |
| Code signing | SHA-256 code-signing certificate, timestamped; signed auto-updates; SmartScreen and GPO can enforce publisher | Signed updates; SHA-256 on installer; SmartScreen warning | Studio |
| Safety blocks | Reads, compares, imports and generates F-blocks; EULA requires four-eyes review and voids liability otherwise; compare can hide safety blocks | Read and review only; F-changes need the safety login and explicit confirmation | TIA MCP |
| Vulnerability policy | Security page plus EULA clause 17 (disclosure and update availability) | security.txt, 5-day acknowledgement | Even |

**Prompt injection** is the shared risk. Studio widens it because the agent can also read other applications’ windows, take screenshots and connect external MCP servers. Keep Visual Context off, or allow only TIA Portal, and keep every write tool on “Ask Every Time”.

## Licensing, commercial and legal compared

Studio’s EULA is the most detailed of the three and the most restrictive on where the software may be used.

| Term | AnyAutomation Studio ([EULA](https://anyautomation.ch/en/eula), [Terms](https://anyautomation.ch/en/terms)) | TIA MCP (EULA 1.3) |
| --- | --- | --- |
| Grant | Non-exclusive, non-transferable, time-limited; one named person, one machine at a time; limited machine switches | One workstation per hardware ID |
| Code access | Closed; reverse engineering banned except where Swiss copyright law (URG Art. 21) allows | Source readable; no modification |
| Liability cap | Licence fee paid; no liability for downtime, data loss, lost profits or engineering errors; excludes intent, gross negligence and personal injury | Fees paid in the last 12 months |
| Safety blocks | AI output must never be applied to F-blocks without a second independent review; a breach voids all provider liability | Software is not a safety component |
| EU AI Act | User must not deploy it in high-risk applications (critical infrastructure such as energy, water, gas, district heating, transport; machine safety components) without their own conformity assessment under Articles 16 ff. | Not addressed |
| External AI and MCP | User responsible for AI providers’ terms and data transfer; provider not liable for malicious or faulty external MCP servers | AI clients under their own terms |
| Data protection | EULA has a data-processing clause (DPA) and a data-portability clause; EU backend | Czech GDPR terms; telemetry tied to order number |
| Payment | Stripe; EU and UK consumers via Link as merchant of record (60-day refund); invoice with 30-day terms; licence can be suspended for non-payment | Stripe; card or Google Pay |
| Law and courts | Swiss law, excluding the UN sales convention; courts of Effretikon | Czech law and courts |
| Siemens position | Independent; requires a licensed TIA Portal | Independent; requires Openness |

**Points for a buyer to note**

- Utilities and water companies, and anyone using it on safety-related machinery, fall under the EULA’s high-risk restriction. They need their own AI Act conformity assessment, or a written carve-out from the vendor.
- Signing in with a Claude Pro/Max or ChatGPT subscription moves compliance with those consumer terms to the customer (EULA clause 5). For company use, an API key or an enterprise agreement (Azure OpenAI, Vertex AI, Bedrock) is the safer route.
- The organisation licence supports up to two administrators and fixed-term invoices that do not auto-renew. That suits procurement better than T-IA Connect’s monthly card subscription.

## Risk register, open questions and recommendation

**Recommendation.** Use the free trials of both. Choose AnyAutomation Studio Pro+ for engineers who want one IDE across TIA, CODESYS, OMRON, ABB and EPLAN, with strict confidentiality (no telemetry) and live commissioning tools. Choose TIA MCP for teams that already use Claude Code, Copilot or Cursor, work mostly in Siemens with WinCC Unified, and want the strictest default gates at the lowest price. Choose T-IA Connect only where a REST API is required. Before a Studio pilot, set every write tool to “Ask Every Time”, disable auto-approve and Visual Context, and run unit tests only on PLCSIM.

| # | Risk (AnyAutomation Studio) | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| A1 | Auto-approve or “Always Allow” lets the agent write to projects or PLCs unchecked | Medium | High on live PLCs | Lock approval levels by policy; Always Deny for download and live write |
| A2 | Malicious MCP server declared in a project folder starts automatically | Low | High | Review project roots before trusting; disable external MCP by policy |
| A3 | Visual Context acts in the wrong application | Low | Medium | Keep it off, or allow only TIA Portal |
| A4 | Unit test writes to a real PLC on a running machine | Low | High | Restrict tests to PLCSIM; separate test CPUs |
| A5 | Independent S7 stack or project-file parser breaks after a Siemens update | Medium | Medium | Keep TIA Portal as fallback; check release notes before TIA upgrades |
| A6 | AI Act high-risk clause blocks use in utilities or safety machinery | Certain for those sectors | Medium | Written carve-out or own conformity assessment |
| A7 | Consumer AI subscription used for company data | Medium | Medium | Use API keys or enterprise cloud contracts |
| A8 | Vendor continuity (sole proprietorship) | Medium | High | Fixed-term contracts; escrow or continuity clause for Teams |
| A9 | Online licence check on isolated networks | Medium | Low (2-week grace) | Plan monthly connectivity, or ask for an offline licence |

**Questions to put to AnyAutomation**

1. How large is the team behind “AnyAutomation, Inh. Brzozowski”, and is a company formation planned?
2. Can administrators lock tool-approval levels and disable auto-approve, Visual Context and external MCP servers centrally?
3. Is a backup or snapshot taken before each AI import, beyond the diff?
4. How is the S7 Native client implemented and tested across S7-1500 firmware versions? Has Siemens been consulted?
5. How is the project-file reader kept current with new TIA versions?
6. Can unit tests be restricted to PLCSIM only by policy?
7. Is an offline or air-gapped licence available?
8. What is the release history? The public release-notes page did not load its data.
9. Can the EU AI Act high-risk restriction be waived or scoped for utilities that do their own risk assessment?
10. Do the Claude and ChatGPT subscription sign-ins comply with those providers’ current terms for third-party apps?

**Questions still open for TIA MCP** are in the [TIA MCP report](tia_mcp_benesl_automation_technical_due_diligence_report.md). The out-of-band “Allow Once” window in AnyAutomation’s MCP product is a useful benchmark for TIA MCP’s device-name confirmation.

## Appendix: sources

All 118 English pages in the [anyautomation.ch sitemap](https://anyautomation.ch/sitemap.xml) were fetched on 2026-12-26 and returned HTTP 200. The pages cited for facts in this report:

| Page | What it contributed |
| --- | --- |
| [llms.txt](https://anyautomation.ch/llms.txt) | Product summary, platforms, plans, page index |
| [Studio](https://anyautomation.ch/en/studio) | Positioning, plan badges, pricing |
| [Security](https://anyautomation.ch/en/security) | No telemetry, licence payload, credentials, vault, signing |
| [Licensing](https://anyautomation.ch/en/docs/licensing) | Plan contents, trial, offline grace, machine switches |
| [Installation](https://anyautomation.ch/en/docs/installation) | Installer, components, silent deployment |
| [AI chat](https://anyautomation.ch/en/docs/ai-chat), [AI integration](https://anyautomation.ch/en/docs/ai-integration), [Agents window](https://anyautomation.ch/en/docs/agents-window) | Providers, approvals, MCP client role |
| [MCP in Studio (blog)](https://anyautomation.ch/en/blog/tia-portal-mcp-integration) | “Studio does not expose itself as an MCP server” |
| [Visual Context](https://anyautomation.ch/en/docs/visual-context) | Screen reading and UI actions |
| [PLC / OPC UA / MQTT](https://anyautomation.ch/en/docs/opc-ua), [AI OPC UA client](https://anyautomation.ch/en/ai-opc-ua-client), [Trace](https://anyautomation.ch/en/docs/trace) | S7 Native with TLS, OPC UA security, AI writes |
| [Going online and download](https://anyautomation.ch/en/docs/commissioning) | Download path, stop and reinitialize prompts |
| [Unit testing](https://anyautomation.ch/en/docs/unit-testing) | Test runner, real PLC option, CI |
| [Project management](https://anyautomation.ch/en/docs/project-management) | Opening projects without TIA Portal |
| [Feature overview](https://anyautomation.ch/en/docs/features), [EPLAN](https://anyautomation.ch/en/docs/eplan), [CODESYS](https://anyautomation.ch/en/docs/codesys), [OMRON](https://anyautomation.ch/en/docs/omron-sysmac), [ABB](https://anyautomation.ch/en/docs/abb-robotics) | Feature inventory |
| [EULA](https://anyautomation.ch/en/eula), [Terms](https://anyautomation.ch/en/terms), [Imprint](https://anyautomation.ch/en/imprint), [About](https://anyautomation.ch/en/about), [Roadmap](https://anyautomation.ch/en/roadmap), [FAQ](https://anyautomation.ch/en/faq) | Legal entity, contract terms, plans |
| [TIA Openness Manager MCP](https://tiaopenessmanager.ch/en) and its [EULA](https://anyautomation.ch/en/mcp-eula) | Companion MCP server and its approval window |
| [T-IA Connect comparison](https://t-ia-connect.com/en/mcp-tia-portal-comparison) | Studio version 1.149.1 and first release in 2025 (third-party source) |

The [release notes page](https://anyautomation.ch/en/release-notes) returned HTTP 200 but loads its content by script; the content was not retrieved.
