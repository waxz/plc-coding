# AI in TIA Portal: workflow, roles and assurance across four products

Dec 26, 2026

**PLC automation is safety first, so a responsible PLC programmer must stay in the loop as the author of every change, not only as a reviewer at the end.** The AI drafts, explains and checks. The programmer designs the change, reads and edits every line, decides what is written to the project, writes or approves the tests, and performs the download. Measured against that standard, the four products share the basics but differ in three ways:

- **Where the AI lives.**
  - TIA MCP and T-IA Connect are tool servers for an AI the customer brings.
  - AnyAutomation Studio is an IDE with its own agent.
  - Coilmind runs a second AI model of its own behind a task interface.
- **What stops a bad change.**
  - TIA MCP enforces one global gate in its server: a write lock plus a snapshot before every write.
  - The others ask per tool or per action, and those settings can be loosened.
- **How far the AI can reach.**
  - Coilmind stops at the simulator.
  - TIA MCP reads the live plant but writes to it only through a triple human gate.
  - T-IA Connect and Studio can download to a real PLC after an approval.

None of them makes the programmer the author by default. All four can let the AI write to the project before the programmer has read the change, and none ties a programmer-signed, independently reviewed release to the download. Those controls must come from configuration and from the team’s own process, set out in the last two sections.

This note builds on four earlier due-diligence reports ([TIA MCP](tia_mcp_benesl_automation_technical_due_diligence_report.md), [T-IA Connect](t_ia_connect_vs_tia_mcp_technical_due_diligence_comparison.md), [AnyAutomation Studio](anyautomation_studio_vs_tia_mcp_technical_due_diligence_comparison.md), [Coilmind](coilmind_vs_tia_mcp_technical_due_diligence_comparison.md)). It is based on vendor documentation, not hands-on tests; Coilmind’s evidence is the weakest.

## Principle: the programmer owns every change

A reviewer checks finished work; a programmer in the loop decides each step while it happens. For PLC code that controls machines and people’s safety, the second is required. The AI works for the programmer, at the programmer’s pace, one change at a time.

| Who | Owns | Does not do |
| --- | --- | --- |
| **Responsible programmer** (named, qualified for the machine) | The functional design and interfaces; reading, editing and accepting or rejecting every AI draft before it enters the project; the test cases and their expected results; the decision to download; the check at the machine | Hand a whole task to the AI and only look at the result |
| **AI assistant** | Drafts of one block or one change at a time; explanations of existing code; checks against the coding standard; proposals for tests | Write to the project unseen; touch safety programs; go online, force, write live values or download |
| **TIA Portal and PLCSIM** | Compiling, consistency, simulation | Nothing beyond what the programmer runs |
| **Second programmer** | An independent review of the diff and test evidence before release | Rubber-stamp work they did not see being designed |
| **Safety engineer** | Any change that touches F-programs, F-I/O, safety functions or interlocks | Delegate safety validation to any tool |

**Hard limits for safety-first use, whatever the product:**

- The AI never edits F-blocks, F-I/O parameters, safety interlocks or emergency-stop logic.
- The AI never downloads, goes online in write mode, forces or writes values to a real PLC; only the programmer does that, from TIA Portal.
- No autonomous multi-step runs. The programmer sees and accepts each write before it happens.
- Every change is small enough for the programmer to read completely: one block, one interface change, one screen.
- If the AI’s output is not understood, it is rejected, even when it compiles and passes tests.

**How well each product supports programmer-led work** (from vendor documentation, December 2026):

| Capability | TIA MCP | T-IA Connect | AnyAutomation Studio | Coilmind |
| --- | --- | --- | --- | --- |
| Programmer sees each write before it lands | Yes, if agent self-approval is off and writes go through plans | Only for the 168 tools with local approval | Yes, with “Ask Every Time” and the diff before import | No: the inner model executes a whole task; snapshots afterwards |
| AI can be stopped from writing at all | Global read-only lock; only a person unlocks | Not natively; external proxy | Always Deny per tool | No read-only mode found |
| Programmer controls the download | Yes: off by default, triple gate | One approval; must be blocked by policy | Approval plus stop prompts; must be blocked by policy | Yes: no download feature |
| Safety program kept out | Read and review only; F-changes need the safety login | Not stated | Four-eyes required by EULA; tool can still generate F-blocks | F-blocks excluded |
| Change small enough to read | Fine-grained tools, targeted block edits | Fine-grained tools | Per-tool calls with diff | Whole tasks |
| Record of who did what | JSONL write audit | Action history | Chat history and Git | None found |

**Reading it:** TIA MCP and Studio can be set up for real programmer-in-the-loop work: TIA MCP by default, Studio once approvals are locked. T-IA Connect needs a proxy or strict approval rules. Coilmind’s delegated-task design conflicts with the principle; it fits only as a drafting tool whose output the programmer re-reads before accepting it into a project copy.

## Three ways to divide the work

The products split into three patterns, depending on who supplies the AI and where the rules that stop a bad write are enforced.

*Diagram: Where the write rules live: in the server, in IDE settings, or inside the vendor agent (three workflow patterns · engineer, AI, product, TIA Portal, PLC)*

Your AI + tool server<br>
TIA MCP, T-IA Connect<br>
IDE with built-in agent<br>
AnyAutomation Studio<br>
Delegated task agent<br>
Coilmind<br>
Engineer · states task, approves plans<br>
Your AI client · Claude, Copilot, Cursor, local<br>
Tool server · TIA MCP: lock and snapshot here<br>
TIA Portal · compiles, holds the project<br>
PLC · TIA MCP: only if a person enables<br>
Engineer in the IDE · reads diffs, approves calls<br>
Agent inside Studio · model of your choice<br>
Studio tools · approval levels, user-set<br>
TIA Portal, S7, OPC UA · compiles; live data direct<br>
PLC · download after approval<br>
Engineer or outer agent · hands over a whole task<br>
Coilmind's inner model · bundled, own key or local<br>
Coilmind executor · compile gate, snapshots<br>
TIA Portal · attached open project<br>
PLC · never touched<br>
Highlighted: where write rules are enforced. Dashed: no connection.

In the tool-server pattern the AI is interchangeable and the server is the trust boundary; how strict it is depends on the vendor (TIA MCP enforces a lock, T-IA Connect marks tools). In the IDE pattern the rules are settings the engineer controls. In the delegated pattern the vendor’s own model plans and acts, and the scope is narrow enough that it never reaches a PLC. For a programmer-in-the-loop workflow the first two patterns fit better, because the programmer can see and accept each write; the delegated pattern hides the steps inside the vendor’s model.

## Roles compared

In every product TIA Portal stays the system of record and the compiler, and the engineer stays accountable. What moves is who chooses the model, who plans, and who presses “go”.

| Role | TIA MCP | T-IA Connect | AnyAutomation Studio | Coilmind |
| --- | --- | --- | --- | --- |
| **Engineer** | Describes the task in their own AI client; approves plans on the Workplans page; alone can unlock writes and enable PLC download | Describes the task in an MCP client, the built-in Copilot or a script; answers per-tool approval prompts | Works in the IDE; approves each tool call and reads the diff before import; sets approval levels | Gives a task in the app or via an outer agent; restores snapshots if needed |
| **AI** | Customer’s choice (Claude, ChatGPT, Copilot, Cursor, local); calls 607 fine-grained tools; prepares multi-step plans | Customer’s choice; 500 MCP tools or the Copilot’s 128-tool subset; Workplans; an autonomous mode exists | Customer’s choice inside Studio (20+ providers, subscriptions, local); also reads screens via Visual Context | Coilmind’s bundled model by default (or own key, or Ollama); an outer agent only hands over whole tasks |
| **Product layer** | Enforces the write lock, snapshots, plans, audit log and the real-PLC gate in the server | Exposes Openness as REST and MCP; marks tools Read, Write or Local approval; job queue | Hosts the agent, Openness tools, its own S7 and OPC UA clients, test runner | Plans and executes tasks with its own model; compile gate; snapshots |
| **TIA Portal** | Compiles, holds the project, performs downloads through Openness | Same | Same; can also be bypassed for reads (offline project files) and live data (own S7 stack) | Same; Coilmind only attaches to an open project |
| **Plant (PLC)** | Read for diagnostics; writes only through the triple gate | Download after one approval | Download after approval; live write and force after confirmation; tests can run on a real PLC | Never touched |

**The key structural difference:** in TIA MCP the safety rules live in the server and apply whatever the AI client does. In Studio and T-IA Connect they live in approval settings that a user can relax. In Coilmind an inner model makes decisions the outer agent cannot inspect step by step.

## The assurance chain from intent to plant

A change is safe to deploy only after it passes a chain of steps. In a safety-first workflow the responsible programmer owns every decision in that chain: design, acceptance, test expectations, sign-off, release and download. The AI and TIA Portal only do the work in between.

*Diagram: The programmer owns every step; the AI only drafts and checks (assurance chain · 13 steps from intent to plant, by owner)*

Responsible programmer<br>
AI assistant<br>
TIA Portal and PLCSIM<br>
Reviewer and safety<br>
Designs the change<br>
Drafts one change<br>
Reads, edits, accepts<br>
Backup, then compile<br>
Checks the standard<br>
Defines the tests<br>
Runs tests in PLCSIM<br>
Signs off the change<br>
Independent review<br>
Safety engineer check<br>
Records the release<br>
Downloads from TIA<br>
Checks at the machine<br>
Dashed: no product enforces this step today. Highlighted: only the programmer downloads.<br>
Any failed check returns to the programmer, not to the AI. The safety check applies when a safety function is near the change.

Bold steps are the programmer’s. The AI never moves a change forward on its own: every arrow out of the AI lane goes back to the programmer or to TIA Portal under the programmer’s control. The four dashed steps are pure process today: sign-off, independent review, the safety check and the release record. No product enforces them.

## How each product covers the gates

Coverage is strongest at compile and rollback and weakest at independent review and release records.

| Gate | TIA MCP | T-IA Connect | AnyAutomation Studio | Coilmind |
| --- | --- | --- | --- | --- |
| 1. Scope and permissions | Global read-only lock (only a person unlocks); tool profiles; remote clients read-only | Per-tool classes; API key; external AgentGateway for deny rules | Per-tool levels (ask, session, always, deny); “allow all” mode exists | Fixed scope: no hardware, drives or online tools |
| 2. Plan before change | Multi-step plans on a Workplans page; agent self-approval can be switched off | Workplans with phases | Agent proposes, card per action | Inner model plans; not shown to an outer agent |
| 3. Backup before change | Snapshot before every write; no backup, no write | Manual `create_snapshot` | Diff before import; Git client | Snapshot for blocks and HMI screens only |
| 4. Compile gate | Compile after write; compile-fix loop | Compile tools | Compile before an import counts as done | Applied only if it compiles |
| 5. Static review | Code review, naming standard, cross-PLC checks, F-program review (48 rules), change impact | Patterns, reports | Find unused, compare, where-used | Inconsistency checks, dashboards |
| 6. Behaviour test | Unit tests in PLCSIM, Excel scenarios, virtual FAT with process models, HMI tests, SIMIT | Test harness on PLCSIM (black-box JSON) | Unit-test runner with coverage, mutation and flaky detection; PLCSIM or real PLC | Unit tests on PLCSIM; STL migration checked against the original’s tests |
| 7. Human review of the diff | Git diff, change report, backup diff | Git (SimaticML diff) | Diff view before import, Compare Editor, Git | Snapshot history |
| 8. Record | JSONL audit of every write; Git commits; handover PDF | Action history; Git | Chat history; Git | None found |
| 9. Download to plant | Off by default; person enables; preview, one-time 5-minute token, device name retyped | One local approval | Tool approval plus separate stop and reinitialize prompts | Not offered |
| 10. After deployment | Read-only diagnostics (OPC UA, Web API, PUT/GET), online/offline compare | Online diagnostics via Openness | Live watch, trace, commissioning report | None |

**Reading the table:** TIA MCP is the only one that enforces gates 1, 3, 8 and 9 by default. Studio has the strongest gate 6 tooling. Coilmind is safe at gate 9 by omission but thin on gates 7 and 8. T-IA Connect relies most on the customer configuring approvals or a proxy.

## Positioning: autonomy against plant reach

Risk grows with two things: how much the AI may do without asking, and how close it can get to a running machine.

*Diagram: TIA MCP gates plant reach by default; T-IA Connect and Studio rely on settings (AI autonomy vs reach into the plant · four products)*

Sandboxed autonomy<br>
Highest exposure<br>
Contained<br>
Plant reach, gated<br>
Coilmind · inner model acts; simulator only<br>
TIA MCP · reads plant; writes need 3 gates<br>
T-IA Connect · 134 unapproved writes; 1-click download<br>
AnyAutomation · Studio · asks per tool · by default · if auto-approve<br>
Reach into the plant<br>
project and simulator only<br>
writes to live PLCs<br>
Default AI autonomy<br>
every write gated<br>
acts without asking<br>
Positions are qualitative, from each vendor's documented defaults (Dec 2026).

Coilmind limits reach; TIA MCP limits both by default; Studio’s position depends on how its approvals are set; T-IA Connect’s defaults sit in the riskiest corner unless approvals or a proxy are added. For safety-first use, every product should be configured into the lower half: the programmer gates every write, and nothing reaches the plant through the AI.

## Gaps no product closes yet

Each product makes AI changes easier to undo; none makes them provably right or formally released.

- **Semantic correctness.** Compiling proves types and addresses, not behaviour. Tests exist in all four, but the AI usually writes both the code and its tests. A wrong requirement passes its own test.
- **Independent review.** No product enforces a second person, or even a separate review step, between “written” and “downloaded”. Approval prompts are answered by the same engineer who asked for the change.
- **A release record tied to the download.** Audit logs and Git commits exist, but no product binds “reviewed version X, tests Y passed, approved by Z” to the block checksums actually downloaded.
- **Prompt injection.** Block comments, HMI texts, PDFs, manuals and other applications’ windows reach the model as data. No vendor documents a defence. Approval prompts are the only barrier.
- **Safety programs.** All four keep F-programs out of AI generation or treat them as read-and-review only. None offers a validated workflow, and none should claim to.
- **Model accountability.** Which model and version produced a change is rarely recorded. With per-message model switching (Studio) or a hidden inner model (Coilmind), it may not be knowable later.

## A programmer-in-the-loop operating model

These rules put the programmer at the centre of every change. They work with any of the four products and map to settings or habits each one supports.

**Before any AI use**

1. **Name the responsible programmer** for each machine or project. Only that person, or someone they delegate in writing, may accept AI drafts into the project.
2. **Lock the configuration centrally.**
   - Every write tool asks every time.
   - Download, online writes, forcing, auto-approve, autonomous modes, Visual Context and auto-started MCP servers are disabled.
   - The programmer cannot loosen these alone.
3. **Fence off safety.** F-blocks, F-I/O, safety functions and interlocks are outside AI scope; where the tool supports it, mark them protected. Changes there follow the normal safety process with the safety engineer.
4. **Start read-only.** For the first weeks the AI only reads, explains and reviews, while programmers learn where it is right and wrong on their own projects.

**For each change**

5. **The programmer designs first:** purpose, interface, states, interlocks and expected behaviour, written down before the AI drafts anything.
6. **The AI drafts one small change** on a project copy or Git branch, never on the commissioning project.
7. **The programmer reads every line** and edits or rejects it. Accepting a change means being able to explain it. A change that compiles but is not understood is rejected.
8. **The programmer verifies:**
   1. Compile.
   2. Static review against the company standard.
   3. Unit tests whose expected results the programmer wrote or checked.
   4. A PLCSIM run of the affected sequence, including fault and restart cases.
9. **The programmer signs off** the change with the test evidence, and a **second programmer reviews** it independently. The safety engineer joins if anything near a safety function moved.

**Release and deployment**

10. **Record the release:** commit, test report, both names, and block checksums in one place.
11. **The programmer downloads from TIA Portal**, following the plant’s normal procedure (machine state, lock-out, permits), never through the AI tool.
12. **The programmer verifies at the machine:** online/offline compare, then a functional check of the changed behaviour before handing back to production.

The AI makes each step faster but owns none of them. A team that follows this model can use any of the four products more safely. A team that skips it is not made safe by any product’s defaults.

## Sources

This note synthesises four reports written from the vendors’ public material on 2026-12-26. Each lists its own sources:

- [TIA MCP (Benešl Automation) technical due diligence report](tia_mcp_benesl_automation_technical_due_diligence_report.md)
- [T-IA Connect vs TIA MCP](t_ia_connect_vs_tia_mcp_technical_due_diligence_comparison.md)
- [AnyAutomation Studio vs TIA MCP](anyautomation_studio_vs_tia_mcp_technical_due_diligence_comparison.md)
- [Coilmind vs TIA MCP](coilmind_vs_tia_mcp_technical_due_diligence_comparison.md): based on search excerpts and competitor pages, because the vendor site blocks automated access

No product was installed or tested. Statements about defaults and gates reflect vendor documentation as of that date.
