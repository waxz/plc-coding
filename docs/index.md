---
layout: home
title: Home
---

# AI for PLC programming: survey and business plan

This is research for a proposed safety-first AI assistant for Siemens TIA Portal. In it, a human programmer authors every change. The AI drafts and checks, and never downloads to a PLC.

All material comes from public vendor documentation and public forums, read in December 2026. No competitor product was installed or tested, and no vendor was contacted. Vendor claims are marked as claims.

## The prototype
[`workbench/`](https://github.com/waxz/plc-coding/tree/main/workbench) holds the working prototype:
- `tia.exe`, a command line over TIA Portal V21 Openness, with a Python API;
- `sclang`, an offline SCL checker and language server (with a Claude Code plugin);
- a VS Code extension;
- a web monitor.

A download, or writing a value to a real PLC, is for a person only; see [the safety boundary](https://github.com/waxz/plc-coding#safety-boundary-what-only-a-person-may-do).

Design and setup:
- [System design](https://github.com/waxz/plc-coding/blob/main/workbench/docs/architecture.md): the workflow (pull, verify, push, compile), vendor adapters, the project folder, safety layers, status.
- [Siemens adapter: the Windows side](https://github.com/waxz/plc-coding/blob/main/workbench/docs/siemens-adapter.md): tia-cli, its remote mode, the HTTP bridge, the session clients.
- [Deploy guide](https://github.com/waxz/plc-coding/blob/main/workbench/docs/deploy.md): build on Windows, start the bridge, Cloudflare Tunnel and Access, client setup, acceptance tests, operations.

## Start here
- [**Market survey: what PLC engineers say about AI**](market-survey.md). It covers 1,326 r/PLC posts (2023–2025) and a hand-labelled validation sample of 151 comments. The pain weights come from that sample, and every product is re-rated against them, with uncertainty.
- [**Slides**](slides/index.html) ([PDF](slides/deck.pdf)). The competitor analysis and business plan, 69 slides built with Typst from Markdown. Press N for speaker notes and G for the overview. A [text outline](deck-outline.md) is also available.

## How we work with AI
- [Coding with an AI assistant in PLC Proof: workflow, verification and permission boundary](reports/ai_coding_workflow_and_permission_boundary.md). The person decides on each change, each push and each load; what enforces that, and what was tested.

## Competitor due diligence
- [TIA MCP (Beneš Automation): technical due diligence](reports/tia_mcp_benesl_automation_technical_due_diligence_report.md)
- [T-IA Connect vs TIA MCP](reports/t_ia_connect_vs_tia_mcp_technical_due_diligence_comparison.md)
- [AnyAutomation Studio vs TIA MCP](reports/anyautomation_studio_vs_tia_mcp_technical_due_diligence_comparison.md)
- [Coilmind vs TIA MCP](reports/coilmind_vs_tia_mcp_technical_due_diligence_comparison.md). The evidence here is weaker, because the vendor site blocks automated access.
- [AI in TIA Portal: workflow, roles and assurance across four products](reports/ai_in_tia_portal_workflow_roles_and_assurance_across_four_products.md)
- [Software stack: TIA Openness and Add-Ins, open IEC compilers, PLC4X, SCADA and GUI tools](reports/software_stack.md)
- [Offline checker and language server for SCL, LAD and FBD: survey and design](reports/plc_language_server.md)

## Method
- [Business-plan and competitive-analysis guidance](business-plan-guidance.md): CMU Swartz Center and others, with a check of our deck against them.

## Key findings
- **Proof is the main pain.** On AI for engineering work, engineers mostly discuss generated code and whether it can be trusted. Proof before trust carries 38 of 100 pain points, followed by specification and context (22) and ladder and vendor formats (22).
- **Two products lead.** Re-rated on those pains, Siemens Eigen (88) and TIA MCP (85) lead and cannot be separated. Our plan scores about 65, and only as a plan.
- **One of our first findings was wrong.** Our keyword counts overstated the need to explain existing code; hand labels show it in 3% of comments. The survey page explains the correction.

Source code, data scripts and the deck source: [github.com/waxz/plc-coding](https://github.com/waxz/plc-coding).
