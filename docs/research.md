# The research behind plc-coding

A survey, competitor analyses and a business plan for a safety-first AI assistant for PLC programming. In the plan, a human programmer authors every change. The AI drafts and checks, and never downloads to a PLC.

The material is from public vendor documentation and public forums, read in December 2026. No competitor product was installed or tested, and no vendor was contacted. Vendor claims are marked as claims. As web pages: [start here](index.md).

| Folder | What is in it |
|---|---|
| [`slides/`](https://github.com/waxz/plc-coding/tree/main/slides) | **Slide source**: `deck.md` (Markdown) and `deck.typ` (Typst), built into [`docs/slides/`](slides/) (HTML viewer and PDF) by `build.py` |
| [`docs/reports/`](reports/) | Technical due-diligence reports on TIA MCP (Beneš Automation), T-IA Connect, AnyAutomation Studio and Coilmind (each compared with TIA MCP), plus a cross-product note on workflow, roles and assurance |
| [`deck/`](https://github.com/waxz/plc-coding/tree/main/deck) | The competitor analysis and business plan slide deck (69 slides, including a 9-slide "Voice of the market" section). The readable version with speaker notes is [`docs/deck-outline.md`](deck-outline.md); `slides/*.html` is the source |
| [`market_survey/`](https://github.com/waxz/plc-coding/tree/main/market_survey) | How PLC engineers talk about AI: 1,326 posts and comments from 31 r/PLC threads (2023–2025). It holds a hand-labelled validation sample of 151 comments, pain weights with bootstrap ranges, a pain-weighted re-rating of each product, with the scripts and data. The report is [`docs/market-survey.md`](market-survey.md) |
| [`docs/business-plan-guidance.md`](business-plan-guidance.md) | Business-plan and competitive-analysis guidance (CMU Swartz Center and others), with a check of the deck against it |

## Reports
- [Coding with an AI assistant in PLC Proof: workflow, verification, permission boundary](reports/ai_coding_workflow_and_permission_boundary.md)
- [TIA MCP technical due diligence](reports/tia_mcp_benesl_automation_technical_due_diligence_report.md)
- [T-IA Connect vs TIA MCP](reports/t_ia_connect_vs_tia_mcp_technical_due_diligence_comparison.md)
- [AnyAutomation Studio vs TIA MCP](reports/anyautomation_studio_vs_tia_mcp_technical_due_diligence_comparison.md)
- [Coilmind vs TIA MCP](reports/coilmind_vs_tia_mcp_technical_due_diligence_comparison.md). This one rests on weaker evidence, because the vendor site blocks automated access.
- [AI in TIA Portal: workflow, roles and assurance across four products](reports/ai_in_tia_portal_workflow_roles_and_assurance_across_four_products.md)

The reports were exported from editable documents. Diagrams are kept as text, and links between reports point to the original claude.ai documents.

## Not included
- **Vendor screenshots and copies of vendor websites.** These are third-party material. The deck slides reference them as `/_blob/...` images, which do not resolve here; see each slide's source line for the vendor page.
- **The raw text of the Reddit comments.** `market_survey/threads_index.csv` lists the threads and `extract.py` rebuilds the dataset from Internet Archive copies.

## Rendering the deck
The slides are 1920×1080 HTML sections styled by `deck/deck.css`, ordered by `deck/deck.json`. The robot_studio simulator screenshots in `deck/images/` are our own. Survey charts are referenced as `/_blob/...` in the slides; the same PNGs are in `market_survey/figures/`.
