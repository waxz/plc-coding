<!-- Generated from the slide HTML by html2md.py; edit this file and rebuild with build.py -->

<!-- slide: cover | title -->
<!-- kicker: Competitor analysis and business plan · December 2026 -->
# A safety-first AI assistant for TIA Portal

What five competitors, Siemens included, do well, where they stop, and the product we propose to build

\[Project name\] · \[Team\] · \[Date\]

<!-- notes: Good morning. Today we present two things together: an analysis of the AI tools that now work inside Siemens TIA Portal, and a proposal for our own product. Our position is simple: PLC automation is safety first, so the programmer must stay the author of every change. We will show where the five competitors, Siemens included, are strong, where they stop, and how we would close that gap. -->

<!-- slide: b_plc | slide -->
<!-- kicker: Background 1 · the machine -->
## What a PLC does: the same small program, in a fast loop, for years

**Engineering PC · TIA Portal** write, compile, download

download

**Sensors** buttons, light barriers, encoders

**PLC** every 1–100 ms: 1 · read inputs 2 · run the program 3 · write outputs

**Actuators** motors, valves, robots

**The machine:** parts move, motors turn, people work next to it

![A simulated conveyor line with parcels, sensors and a robot cell](img/conveyor_line_view.jpg)

A conveyor line (view from our simulator)

A wrong line of PLC code acts on real motors within milliseconds. That is why every step before the download matters.

<!-- source: PLC: programmable logic controller, the industrial computer that runs a machine -->
<!-- notes: Before we talk about AI, a minute on what we are programming. A PLC is the small industrial computer that runs a machine. It runs one program in a fast loop, every few milliseconds: read the sensors, run the logic, switch the motors and valves. It does that for years. The program is written on an engineering PC in Siemens TIA Portal, compiled there and downloaded into the PLC. The important point for this talk: whatever the program says, the machine does, almost immediately, next to people. So every step before the download matters. -->

<!-- slide: b_make | slide -->
<!-- kicker: Background 2 · the work -->
## How PLC software is made today, and where mistakes are caught

| **1 · Specify** Customer spec, I/O list, sequence | **2 · Write** Ladder, FBD or SCL code in TIA Portal | **3 · Compile** TIA Portal checks syntax and types | **4 · Simulate** PLCSIM: a virtual PLC, usually without the plant | **5 · FAT** Factory acceptance test at the builder, with the customer | **6 · Commission** Download on site, tune, site acceptance (SAT) | **7 · Run, change** Diagnose stops; small changes for years |
|---|---|---|---|---|---|---|

**What each step catches**

| Missing functions | Logic the engineer can see | Typos, wrong types | Wrong logic, if tests exist | Wrong sequences on the real machine | Timing, wiring, real sensors | Rare faults, wear |
|---|---|---|---|---|---|---|

![diagram](svg/b_make_1.svg)

<!-- source: Typical flow for machine builders and integrators; bars are qualitative, not measured -->
<!-- notes: Here is how PLC software is made today, by a machine builder or an integrator. Someone writes the specification and the list of inputs and outputs. An engineer writes the code in TIA Portal, in ladder diagrams or in SCL, a text language. TIA Portal compiles it, which catches typing mistakes. The engineer can run it on PLCSIM, a virtual PLC, but usually without any model of the machine, so only some logic errors show up. The real test comes at the factory acceptance test, on the real machine with the customer, and then on site, at commissioning. The later a mistake is found, the more it costs: on site a bug stops a production line. AI tools mostly speed up steps two to four. The question is what they do to the steps after. -->

<!-- slide: b_why | slide -->
<!-- kicker: Background 3 · the constraint -->
## Why PLC code is not ordinary software

| **1 · It moves real things** A wrong output starts a motor or opens a valve. Mistakes damage equipment and can hurt people, not only data. | **2 · Safety logic is separate** Emergency stops and guards run as certified safety programs (F-blocks), validated to ISO 13849 or IEC 62061. A change means re-validation. |
|---|---|
| **3 · The plant cannot be rolled back** A download to a running PLC can stop production. Changes are planned, tested and signed off, often at night. | **4 · Correct only with the plant** Logic is right or wrong relative to motors, sensors and timing. Tests without the plant miss sequence faults. |

> So the key question for an AI tool is not “can it write code?” but **“who decides what reaches the machine, and with what evidence?”**

<!-- source: EU Machinery Regulation 2023/1230 applies from 20 Jan 2027 and covers software with safety functions -->
<!-- notes: Why can't we simply use the AI coding tools that ordinary software teams use? Four reasons. PLC code moves real things, so a mistake can hurt people. Safety functions like emergency stops run as separate, certified safety programs, and changing them means validating them again. A running plant cannot be rolled back like a website; a download can stop production. And PLC logic is only correct relative to the machine: its motors, sensors and timing. So for any AI tool, the key question is not whether it can write code. All of them can. It is who decides what reaches the machine, and with what evidence. That question runs through the rest of this deck. -->

<!-- slide: b_ai | slide -->
<!-- kicker: Background 4 · the technology -->
## How an AI reaches a PLC: layer by layer

|  | TIA MCP | T-IA Connect | Any­Automation | Coilmind | Siemens Eigen | Ours (planned) |
|---|---|---|---|---|---|---|
| **Model** · The LLM that writes text and code: cloud (Claude, GPT, Gemini, Siemens) or local | yours | yours | yours | included | Siemens cloud | yours |
| **Agent** · Plans the steps, calls tools, reads results, tries again | your client | Copilot | in the IDE | included | Siemens | your client |
| **Tools** · Named actions: “create block”, “compile”, “run test”, offered over MCP or an API | 607 tools | REST + MCP | built in | built in | built in | tools + review |
| **Openness** · Siemens’ official programming interface into TIA Portal | TIA | TIA | TIA | TIA | TIA | TIA |
| **TIA Portal, PLC** · Project → compile → PLCSIM (virtual PLC) → download to the real PLC | TIA | TIA | TIA | TIA | TIA | + plant sim |
| **Online access** · OPC UA, S7 or Web API: reads (or writes) the running PLC directly | read | via TIA | read, trace | none | none | read only |
| **■** supplied by the product · **┅** your choice · **■** Siemens TIA Portal for all · **□** ours, planned |  |  |  |  |  |  |

<!-- source: MCP: Model Context Protocol, an open standard for giving an AI agent a set of tools -->
<!-- notes: This is the one technical picture to keep in mind. An AI reaches a PLC through five layers. At the top, the model, the large language model that writes code. Then the agent, the loop that plans steps, calls tools and reads the results. Then the tools themselves: named actions like create a block, compile, run a test, offered over MCP, an open standard, or over an ordinary API. Under that sits Openness, Siemens' official programming interface into TIA Portal; every product uses it. And at the bottom, TIA Portal compiles the project, simulates it in PLCSIM, and downloads it to the real PLC. Separately, some tools also read the running PLC directly, over OPC UA or the S7 protocol. The products differ in which layers they supply. TIA MCP and T-IA Connect mainly supply tools, and you bring your own AI. AnyAutomation puts agent and tools in an IDE. Coilmind and Siemens Eigen bundle the whole stack, model included. Our plan supplies tools, a review layer and a plant simulator, and leaves the model to the customer. -->

<!-- slide: b_terms | slide -->
<!-- kicker: Background 5 · words used in this deck -->
## Ten terms, in plain words

| **TIA Portal** · Siemens’ engineering software for PLCs, HMIs and drives | **PLCSIM Advanced** · A virtual Siemens PLC on a PC, for testing without hardware |
|---|---|
| **Openness** · Siemens’ API that lets programs read and change TIA projects | **LAD, FBD, SCL** · Ladder and function-block diagrams; SCL is a Pascal-like text language |
| **F-blocks** · The certified safety program: emergency stops, guards | **FAT, SAT** · Factory and site acceptance tests, signed with the customer |
| **Download** · Loading the compiled program into the real PLC | **LLM, agent** · The AI model, and the loop that lets it plan and call tools |
| **MCP** · Model Context Protocol: an open standard for AI tools | **Virtual commissioning** · Testing PLC code against a simulated machine before site |

<!-- source: Product names and features come from each vendor’s public pages -->
<!-- notes: Ten terms we use from here on. You can come back to this slide at any time. The ones that matter most: PLCSIM, the virtual PLC; Openness, the interface every AI tool uses to reach TIA Portal; F-blocks, the certified safety program; the download, which is the moment code reaches the machine; and virtual commissioning, testing against a simulated machine, which is where our own work started. -->

<!-- slide: shift | slide -->
<!-- kicker: The workflow shift -->
## Traditional versus AI agentic PLC engineering

| **Traditional** engineer clicks in TIA Portal | Specify the change | Write code by hand | Compile and fix | Test in PLCSIM | Review, if any | Download | Commission on site |
|---|---|---|---|---|---|---|---|
| **AI agentic** an agent calls tools | Specify the change | AI drafts and edits | AI compiles and fixes | AI runs the tests | Approval, often optional | Download, human or AI | Commission on site |

Teal: a person does it · Blue: the AI does it · Amber: a person may or may not be asked

| **What gets faster** Drafting, compile loops and test runs: the middle of the work. | **Where risk moves** To the approval and download steps, which most tools make optional. | **What a buyer now needs** Acceptance of each change, an independent review, and a release record. |
|---|---|---|

<!-- source: Generic workflows; product-by-product detail on the next slide -->
<!-- notes: Before we look at products, let's compare two ways of working. In the traditional workflow an engineer does every step by hand in TIA Portal: specify, write, compile, test, maybe a review, download, commission. In the agentic workflow an AI agent takes over the middle: it drafts the code, runs the compile loop and the tests. That is where the speed comes from. But the risk moves to the end: the approval and the download, which most tools treat as optional. So what a safety-minded buyer now needs is acceptance of each change, an independent review, and a record of what was released. -->

<!-- slide: market | slide -->
<!-- kicker: Why now -->
## Six entrants in thirty months, and Siemens is one of them

**Jul 2024** Siemens Industrial Copilot

**Jul 2025** T-IA Connect v1.0

**May 2026** TiaCommander

**2025** AnyAutomation Studio

**Apr 2026** Siemens Eigen Engineering Agent

**Oct 2026** TIA MCP public (v2.9)

| **Siemens moved in** Its Eigen agent runs on Siemens-chosen models in the Siemens cloud, for recent TIA versions only. | **Rules tighten** EU Machinery Regulation 2023/1230 applies from 20 Jan 2027; the Cyber Resilience Act adds duties for software makers. | **Buyers ask first** Who checked the code? Where does project data go? Can the AI touch the plant? |
|---|---|---|

<!-- source: Dates: vendor pages and the T-IA Connect comparison (16 Dec 2026); AnyAutomation month not published -->
<!-- notes: Why now? In thirty months six products arrived. Siemens started with Industrial Copilot in 2024 and launched the Eigen Engineering Agent in April 2026. Independent tools followed: AnyAutomation Studio, T-IA Connect, TiaCommander, and TIA MCP this autumn. At the same time the rules are tightening: the EU Machinery Regulation applies from January 2027 and the Cyber Resilience Act adds duties for software makers. And buyers now ask three questions before anything else: who checked the code, where does the data go, and can the AI touch the plant. -->

<!-- slide: landscape | slide -->
<!-- kicker: Competitive landscape -->
## Five offers, three business models

| Product | Form | AI | TIA versions | List price | Vendor |
|---|---|---|---|---|---|
| **TIA MCP** | MCP server + web UI | Customer's own client or model | V17–V21.1 | €295 / seat / yr | Sole trader, CZ |
| **T-IA Connect** | .NET service: REST API, MCP, Copilot | Own key or local | V17–V21 | €149 / seat / month | Small vendor, FR |
| **AnyAutomation Studio** | Desktop IDE with built-in agent | Own key, subscription or local | V15–V21 | CHF 110–550 / yr | Sole proprietor, CH |
| **Coilmind** | Desktop agent, task-based | Included (US cloud); own key optional | V17–V21 | €29–149 / month | One developer |
| **Siemens Eigen** | Local app on Openness + Siemens cloud AI | Siemens-chosen; EU, US or China cloud | V19–V21.1 | Annual seat on DEX; 1-month trial | Siemens |

Every independent vendor is a one- or few-person business. Trust, continuity and liability are open questions for buyers.

<!-- source: Sources: vendor sites and EULAs (Dec 2026). Eigen from siemens.com and its docs v2.3.0. Coilmind from search excerpts. -->
<!-- notes: Here is the landscape. Three business models compete. Tool servers such as TIA MCP connect the AI you already have. Platforms and IDEs such as T-IA Connect and AnyAutomation Studio bring their own environment. Bundled agents such as Coilmind, and Siemens Eigen, include the model. Prices spread widely, from under three hundred euros to about eighteen hundred euros per seat and year. One thing stands out in the last column: every independent vendor is a one- or few-person business. That matters to buyers who need continuity and someone liable. -->

<!-- slide: viewpoint | slide -->
<!-- kicker: Every product, one viewpoint -->
## Who does each of the eight steps

| Step | Traditional | TIA MCP | T-IA Connect | AnyAutomation | Coilmind | Siemens Eigen | Our project |
|---|---|---|---|---|---|---|---|
| **Design** | Human | Human | Human | Human | Human | Human | Human |
| **Write code** | Human | AI, approval optional | AI, 134 tools ungated | AI, asks per tool | AI, whole task | AI, asks permission | AI drafts, human accepts |
| **Compile, fix** | Human | AI loop, backed up | AI loop | AI, asks per tool | AI, compile gate | AI iterates | Human accepts fixes |
| **Test** | Human, PLCSIM | AI: unit, FAT | AI: test harness | AI: unit tests | AI: unit tests | AI: Test Suite, PLCSIM | AI runs, human sets checks |
| **Plant check** | On site, at FAT | Process models, SIMIT | Not covered | Device simulation | Not covered | Not covered | Physics plant, any PLC |
| **Review** | Colleague, if any | Not enforced | Not enforced | Not enforced | Not covered | Not enforced | 2nd programmer, enforced |
| **Release record** | Manual notes | Audit log only | Action history | Chat and Git | None found | Local chat history | Signed record |
| **Download** | Human, on site | Off, 3 gates | AI, 1 approval | AI, after approval | Not offered | Not documented | Human only |

<!-- source: Teal: human · Amber: AI with a human gate · Blue: AI on its own · Grey: not covered or partial. Our column is planned. -->
<!-- notes: Now every product through the same lens: who does each of the eight steps. Read it by colour. Teal is a person, blue is the AI on its own, amber is the AI behind a human gate, grey is not covered. The traditional column is all teal and slow. The five products turn the middle blue, which is the speed. Siemens Eigen asks permission before it acts and tests with Siemens' own tools, but like the others it leaves review and release grey, and its documentation says nothing about downloading. Our column keeps the speed in drafting and testing, makes design, acceptance, review, release and download human again, and adds verification on a physics-based plant. -->

<!-- slide: summary | slide -->
<!-- kicker: Executive summary -->
## The tools speed up the middle of PLC work. The end is still left to the customer.

| **The market** At least six AI tools now work inside TIA Portal, and Siemens launched its own agent in April 2026. List prices run from CHF 110 to €1,788 per seat per year. | **The gap** In the public documentation of the five tools we studied, Siemens’ included, review and release are left to the customer’s own process. | **Our proposal** An assistant where the programmer accepts every change and each change is tested on a simulated plant. Today we have the simulator; the assistant is a plan. |
|---|---|---|

**Decision we ask for:** fund a three-month phase 0 with design partners, \[€\_\_\] and \[\_\_\] people.

<!-- source: Sources: vendor documentation read 26 Dec 2026; our desk review, nothing installed -->
<!-- notes: Here is the short version. The market for AI inside TIA Portal is crowded and moving fast, and Siemens itself entered in April. The tools are good at the middle of the work: drafting code, compiling, testing in the simulator. What happens after, who reviews a change and what proof exists of what reached the machine, is left to each customer's own process. That is where we think a new product can help. We should be clear that today we have a plant simulator, not the assistant; the assistant is a plan, and the first phase is to test whether customers want it. At the end we ask for one decision: funding for a three-month phase zero with design partners. -->

<!-- slide: positioning | slide -->
<!-- kicker: Positioning -->
## Where each tool sits on autonomy and plant reach

| Default AI autonomy ↓ · reach into the plant → | Project and simulator only | Writes to live PLCs |
|---|---|---|
| **High: the AI acts without asking** | **Sandboxed autonomy.** Coilmind: simulator only | **Highest exposure.** T-IA Connect: fewest default gates. AnyAutomation Studio moves here if auto-approve is on |
| **Low: every write is gated** | **Contained.** Siemens Eigen: asks permission (near the middle). TIA MCP: plant writes need 3 gates. **Our project (planned): every write gated** | **Plant reach, gated.** AnyAutomation Studio: asks per tool |

**Reading the map** Risk grows with what the AI may do without asking, and how close it gets to a running machine.

**Where we aim** Bottom left by design: the programmer gates every write, and the product has no way to write to a PLC at all.

<!-- source: Positions are qualitative, from each vendor’s documented defaults (Dec 2026) -->
<!-- notes: This map places the tools on two axes. Upwards: how much the AI may do without asking. To the right: how close it gets to a running machine. Coilmind stays in the simulator but its own model acts on whole tasks. T-IA Connect has the fewest gates by default, which suits scripted pipelines but puts more on the customer. TIA MCP reads the plant but gates every write. AnyAutomation Studio asks per tool, unless someone turns on auto-approve. Siemens Eigen sits in the middle: it acts autonomously but asks permission first, and documents no live-plant tools. Our planned design aims for the bottom left, not by setting: every write is gated by the programmer, and our product has no path to write to a PLC at all. -->

<!-- slide: philosophy | slide -->
<!-- kicker: Design philosophies -->
## Each profile is a design choice, not an accident

| Product | Design bet | Optimizes | Accepts as the cost | Serves |
|---|---|---|---|---|
| **TIA MCP** | Give the AI every tool, catch mistakes in the server | Breadth, live diagnostics, rollback | Approval optional; speed over maturity | The AI agent |
| **T-IA Connect** | Make TIA Portal a programmable API | Scripts, CI and MES integration | Loose write defaults; online licence | The pipeline |
| **AnyAutomation** | A software engineer’s IDE for every PLC brand | Scope, testing, privacy | Safety left to user settings | The engineer’s IDE |
| **Coilmind** | Sell the finished task, not the tools | Simplicity, AI included | Transparency, teams, breadth | The one-off task |
| **Siemens Eigen** | The platform owner’s agent: Siemens knowledge, Siemens cloud | Integration depth, frameworks, verification | No model choice; cloud only; V19 and up | The Siemens platform |
| Our project | Accountability first: a named programmer, and proof | Human in loop, safety, verification | Breadth and live tools, at first | The accountable person |

<!-- source: Our reading of each vendor’s documented defaults and positioning (Dec 2026) -->
<!-- notes: These products are not better or worse by accident. Each one follows from a design bet. TIA MCP bets on giving the AI every tool and catching mistakes in the server. T-IA Connect bets on TIA Portal as an API for scripts and pipelines. AnyAutomation bets on a software engineer's IDE for every brand. Coilmind sells the finished task. Siemens bets on the platform owner's advantage: its own knowledge, frameworks and test tools, in its own cloud, which means one curated model and no local option. The last column says whom each design serves: the agent, the pipeline, the IDE, the task, or the Siemens platform. We serve the accountable person: the programmer who signs, and the safety lead who has to prove it. Because every product is designed for a different goal, we need a fair way to compare them, which is the next slide. -->

<!-- slide: principle | slide -->
<!-- kicker: A fair evaluation principle -->
## Every design is a trade-off, so judge it in three layers, in order

| 1 **Same hazards for all** Unseen writes, safety code, the live plant, wrong logic, no proof, data loss. The plant does not care about a vendor’s philosophy. | 2 **Grade how, not whether** A hazard removed by design beats a guard that is on by default, which beats an optional guard, which beats a warning in the manual. | 3 **Then fit for the job** Only tools that clear the safety floor, as shipped or after stated set-up, are compared on benefit, with the buyer’s weights. |
|---|---|---|

| **3 · Inherent** cannot happen by design | **2 · Default guard** on out of the box | **1 · Optional guard** off by default, or partial | **0 · Instructions** or nothing |
|---|---|---|---|

<!-- source: After ISO 12100’s three-step risk reduction and the EU Cyber Resilience Act’s “secure by default” -->
<!-- notes: Because every capability is a design choice, a radar alone is not fair: it rewards breadth and hides trade-offs. So we use a principle borrowed from machine safety. First, the same hazards apply to every tool, whatever its philosophy: an unseen write, a change to safety code, an AI acting on the live plant, wrong logic that compiles, no proof of who released what, and data leaving the company. Second, we grade how each hazard is handled, in the order ISO 12100 uses for machines: removed by design is best, then a guard that is on by default, then an optional guard, and last a warning in the manual. The Cyber Resilience Act says the same thing: secure by default. Third, only tools that clear a safety floor are compared on benefit, and the weights belong to the buyer and the job. -->

<!-- slide: hazards | slide -->
<!-- kicker: Layer 1 and 2: same hazards, graded mitigation -->
## How each tool handles the six hazards, as shipped

| Hazard | Floor | TIA MCP | T-IA Connect | AnyAutomation | Coilmind | Siemens Eigen | Our project |
|---|---|---|---|---|---|---|---|
| **Unseen write** | 2 | 1 · lock off by default | 1 · 134 tools ungated | 2 · asks per tool | 0 · whole tasks | 2 · asks permission | 3 · no write unaccepted |
| **Safety code** | 2 | 2 · login and confirm | 0 · not stated | 0 · EULA rule only | 3 · F-blocks excluded | 0 · not stated | 3 · fenced |
| **Live plant** | 2 | 2 · off, 3 gates | 1 · 1 approval | 1 · allow-all possible | 3 · no download | 2 · asks permission | 3 · no download |
| **Wrong logic** | 1 | 1 · tests optional | 1 · harness optional | 1 · tests optional | 1 · compile gate | 2 · automatic verification | 2 · plant test required |
| **No proof** | 1 | 1 · audit log | 1 · action history | 1 · chat and Git | 0 · none found | 1 · local chat history | 2 · signed record |
| **Data leaves** | 1 | 1 · telemetry on | 1 · local AI possible | 2 · nothing leaves | 1 · US cloud default | 1 · Siemens cloud only | 2 · local, no telemetry |
| **Floor met?** |  | **No** (writes) | **No** (3 hazards) | **No** (safety, plant) | **No** (writes, proof) | **No** (safety code) | Designed to |

<!-- source: Grades: 3 inherent · 2 default guard · 1 optional or partial · 0 instructions or none. TIA Portal’s own F-password applies to all. Our column is planned. -->
<!-- notes: Here is layers one and two in one table. The rows are the same six hazards for every tool: an unseen write, a change to safety code, the AI acting on the live plant, wrong logic, no proof of release, and data leaving the company. Each cell grades how the tool handles the hazard as shipped, from three, removed by design, to zero, instructions or nothing. The floor is a two for the three hazards that can hurt people or machines, and a one for the rest. Every product wins somewhere. Siemens Eigen asks permission before every action and verifies new code automatically with Test Suite and PLCSIM Advanced; its documentation does not mention downloading, so its plant grade rests on that permission step. But it sets no boundary for safety code, so like every other product it does not clear the floor as shipped. Our design aims to clear it by construction. -->

<!-- slide: costfloor | slide -->
<!-- kicker: What it takes to reach the floor -->
## The cost of each trade-off falls on the customer

| Product | What the customer must add | Effort | Residual risk |
|---|---|---|---|
| **TIA MCP** | Read-only lock on, agent self-approval off, telemetry off | Low: settings | Low |
| **Siemens Eigen** | A house rule for safety code and downloads; accept processing in Siemens’ cloud | Medium: policy | Medium: cloud dependence |
| **AnyAutomation** | Lock approval levels, Always Deny download and live writes, safety-code process | Medium: policy and process | Medium: settings can drift |
| **T-IA Connect** | Approval rules for all write tools or a filtering proxy; autonomous mode off; safety-code process | High: extra infrastructure | Medium |
| **Coilmind** | Cannot reach the floor by settings: drafting only, on project copies, re-read by hand | High: manual process | High |
| Our project | Nothing to configure for the floor; we must prove it with an external assessment | Ours to carry | To be shown |

<!-- source: Our assessment from vendor documentation (Dec 2026); effort and risk are qualitative -->
<!-- notes: A fair comparison also counts what each trade-off costs the customer. TIA MCP is closest: a few settings bring it to the floor. Siemens Eigen needs a house rule for safety code and downloads, because its documentation sets none, and the customer must accept that prompts and project context go to Siemens' cloud. AnyAutomation needs locked policies and a process for safety code. T-IA Connect needs approval rules for every write tool or an extra proxy. Coilmind cannot reach the floor by configuration at all. For us the cost sits on our side: nothing to configure, but we must prove our claims with an external assessment. -->

<!-- slide: fit | slide -->
<!-- kicker: Layer 3: fit for the job -->
## Each design wins a different job

| Job | Best fit today | Why its design bet pays off here | Our position |
|---|---|---|---|
| **Standard Siemens project, vendor-backed** | Siemens Eigen | Siemens frameworks, ECAD import, one vendor to call | Verify its output on the plant |
| **Diagnose a stopped machine** | TIA MCP | Read-only live values traced back to EPLAN devices | Later, read-only |
| **Drive TIA from CI, MES or scripts** | T-IA Connect | A documented REST API is its whole point | Not our focus |
| **Engineer across several PLC brands** | AnyAutomation | One IDE for Siemens, CODESYS, OMRON, ABB | Verification across brands |
| **Quick drafts by one engineer** | Coilmind | AI included, nothing to set up | Not our focus |
| **Migrate a project to Siemens** | TIA MCP | Converters from Beckhoff, B&R, CODESYS, Schneider | Verify the result on the plant |
| **Release a proven, reviewed change** | None today | No tool enforces acceptance, review and a signed record | Our core job |

<!-- source: Benefit is weighted by the buyer’s job; capability detail follows as radars. Our assessment (Dec 2026) -->
<!-- notes: Layer three is fit for the job, and here each design gets its due. For a standard Siemens project where the customer wants one vendor behind the tool, Siemens Eigen is the natural choice, with Siemens frameworks and ECAD import built in. For diagnosing a stopped machine, TIA MCP's live tracing is best. For driving TIA Portal from pipelines and plant systems, T-IA Connect. For several PLC brands in one place, AnyAutomation. For quick drafts by one engineer, Coilmind. For migrations, TIA MCP's converters. One job has no good answer today, not even from Siemens: releasing a change that is proven, reviewed and recorded. That is the job we choose. Our simulator also helps the other jobs, including verifying what Eigen generates. -->

<!-- slide: rating_method | slide -->
<!-- kicker: Rating method · how a point is earned -->
## Every score is a count of checkable facts, not an opinion

| **1 · Score points** Seven capabilities, five yes-or-no criteria each. One point per criterion met: a score of 0 to 5, 35 points in all. | **2 · Evidence rule** A point needs public, dated evidence: docs, EULA, changelog, the vendor’s page. Not stated, or not readable, earns no point. | **3 · As shipped** Defaults count. A guard you must switch on earns “exists”, not “on by default”; a bypass mode loses “cannot be bypassed”. |
|---|---|---|
| **4 · Same sheet for all** Criteria fixed before scoring, applied to every product and to our design, which stays marked “planned” until built. | **5 · Separate from hazards** Points measure capability. Hazard grades 0–3 measure risk control and set the safety floor first. | **6 · Re-score and check** Two reviewers score alone, then settle differences against the source. Re-scored at each vendor release. |

<!-- source: Each product gets a rating table: every point linked to the feature, or the gap, behind it -->
<!-- notes: Before any score, here is how a score is earned, so anyone can check it. One: each capability has five yes-or-no criteria, and each criterion met is one point. Two: a point needs public, dated evidence, from the documentation, the licence, the changelog or the vendor's own page. If a feature is not stated, or we could not read the page, there is no point, even if the product might have it. Three: we score the product as shipped. A guard you must switch on counts as existing, not as on by default, and a mode that removes confirmations loses the point for not being bypassable. Four: the same sheet for everyone, fixed before scoring, and we score our own design with it, marked as planned. Five: these points describe capability; the hazard grades still decide the safety floor first. Six: two reviewers score independently and resolve differences against the source, and we re-score with every vendor release. -->

<!-- slide: rubric | slide -->
<!-- kicker: Rating method · the score sheet -->
## 35 score points: five yes-or-no criteria per capability

| Capability | 1 point | 1 point | 1 point | 1 point | 1 point |
|---|---|---|---|---|---|
| **Breadth** How much of the engineering work can it touch? | SCL plus LAD or FBD | HMI screens or scripts | Hardware, network or drives | Project work: libraries, Git or migration | Beyond one TIA project: other PLC or ECAD |
| **Write safety** How safely does a change enter the project? | Automatic backup before each write | Diff or preview before a change lands | Compile gate: failing code not applied | Consent for every write, on by default | No mode lets the AI write unconfirmed |
| **Human in loop** How does the human take part? | AI shows a plan before it acts | Human approval on by default | Human accepts or rejects each change | Second-person review in the tool | Every AI write kept in a log or history |
| **Verification** What evidence shows the logic is right? | Compiles generated code in TIA | Generates and runs unit tests on PLCSIM | Tests run automatically: CI, Test Suite, migration check | Plant-level check with a process model | Test report kept as evidence |
| **Live diagnostics** Can it read the running machine? | Reads live values from a PLC | Own client, without TIA online | Trace or logging over time | AI explains faults from live data | Two or more protocols |
| **Data control** Who controls the data and the AI? | Project files stay on the workstation | Choice of AI provider or client | Local model supported | Nothing sent to the vendor by default | Offline licence |
| **Maturity** Can a buyer rely on the vendor? | On the market over 12 months | A team or company, not one person | Published customers or pilots | Versioned or signed releases, changelog | Formal terms: EULA and support |

<!-- source: Score = criteria met, 0 to 5 · criteria fixed before any product was scored · applied to our design too -->
<!-- notes: This is the whole score sheet. Each of the seven capabilities asks one question, and is answered by five yes-or-no criteria, so a score is simply the number of criteria a product meets, from zero to five. Thirty-five points in all. Breadth counts areas of work: code in more than one language, HMI, hardware, project-level work such as libraries or migration, and reach beyond one TIA project. Write safety counts how a change enters: a backup, a diff, a compile gate, consent on by default, and no mode that bypasses it. Human in the loop counts a plan, approval by default, per-change acceptance, a second reviewer, and a log. Verification counts compiling, unit tests, automatic test runs, a plant model and a kept report. Live diagnostics, data control and maturity follow the same pattern. Some criteria favour other designs, for example live diagnostics and maturity, where we score low ourselves. -->

<!-- slide: scorecard | slide -->
<!-- kicker: Layer 3 detail: capability profile -->
## Seven capabilities, 35 score points

| Capability (what we score) | TIA MCP | T-IA Connect | AnyAutomation | Coilmind | Siemens Eigen | Our target |
|---|---|---|---|---|---|---|
| **Breadth**: areas of work it can touch | 4 | 4 | 5 | 3 | 5 | 3 |
| **Write safety**: backup, diff, gate, consent, no bypass | 2 | 1 | 3 | 2 | 1 | 5 |
| **Human in loop**: plan, approval, per change, review, log | 2 | 2 | 3 | 0 | 3 | 5 |
| **Verification**: compile, unit tests, automation, plant, report | 5 | 4 | 4 | 3 | 4 | 5 |
| **Live diagnostics**: read, own client, trace, explain, protocols | 4 | 1 | 5 | 0 | 0 | 2 |
| **Data control**: local files, choice, local model, nothing sent, offline | 4 | 3 | 4 | 3 | 1 | 5 |
| **Maturity**: time, team, customers, releases, terms | 2 | 3 | 3 | 0 | 4 | 0 |
| **Total of 35** | **23** | **18** | **27** | **11** | **18** | 25 |

<!-- source: Each score = criteria met (score sheet, previous slide). Public evidence only, 26 Dec 2026. Our column is planned. -->
<!-- notes: Here is the result of the score sheet for every product. Each number is the count of criteria met, so every cell can be traced to features in the rating tables that follow. AnyAutomation has the most points, twenty-seven of thirty-five, then TIA MCP with twenty-three; T-IA Connect and Siemens Eigen have eighteen each, Coilmind eleven. Siemens Eigen leads on breadth and maturity but scores low on write safety and data control, because no backup, diff or gate is documented and its AI runs only in Siemens' cloud. TIA MCP has the most complete verification. We score our own design with the same sheet: twenty-five, which is not the highest total. We get full marks on the four axes our rules address, but low on breadth, live diagnostics and maturity, where competitors are ahead. These are capability points; the hazard grades still decide the safety floor. -->

<!-- slide: review_loop | slide -->
<!-- kicker: How we review each product -->
## A closed loop, not a score: every rating has a reason and a response

**1 · Promise** Their headline and features, in their words, with their own screenshot

**2 · Workflow** Map each feature to the workflow steps: who acts, and which gate stops it

**3 · Evidence** Docs, EULA, changelog: is the guard inherent, default, optional or absent?

**4 · Rating, with reason** Hazard grade and capability score; why not higher, and what would raise it

**5 · Our response** Adopt what works; answer each gap with one of our six rules

**6 · Re-check** Score our own design on the same sheet; re-score at each vendor release

<!-- source: Applied to each competitor: promise → assessment → rating table → closed-loop table -->
<!-- notes: Before the five products, here is how we review them, because a radar score on its own says nothing about why. Every review runs the same loop. One: we start from the vendor's promise, in their own words. Two: we place each feature in the workflow, who acts at that step and which gate stops it. Three: we check the evidence in the documentation, the licence and the changelog, and ask whether the guard is built in, on by default, optional, or only a sentence in the manual. Four: that gives the rating, always with its reason and what would raise it. Five: we decide what we adopt from them and which of our six rules answers each gap. Six: we score our own design on the same sheet, and we re-score when a vendor ships a new release. So the review closes back on itself; it is never a one-off grade. -->

<!-- slide: p_tiamcp | slide -->
<!-- kicker: What they sell · TIA MCP, in its own words -->
## “Let AI work inside your TIA Portal – safely and locally”

> *Vendor screenshot (not redistributed): TIA MCP web interface: a four-step workplan proposed by the agent, waiting for approval, with Approve, Run and Discard buttons*

Official screenshot (benesl-automation.cz): a multi-step plan waits for approval

**Their promise**

- 607 tools your AI client calls inside TIA Portal V17–V21.1
- SCL, LAD and FBD generation, compile and fix in one loop
- WinCC Unified, Comfort migration, hardware and networks
- Service diagnostics: why the machine stopped, with live values
- Virtual FAT in PLCSIM Advanced with process models
- Backup before every write, plans with approval, read-only lock

**Sold to:** integrators and machine builders · **Price:** €295 per seat per year

<!-- source: Source: benesl-automation.cz/en/tia-mcp (26 Dec 2026); claims are the vendor’s -->
<!-- notes: Before we judge any product, let's hear what it promises, in its own words. TIA MCP says: let AI work inside your TIA Portal, safely and locally. The screenshot is from its website: the agent has proposed a four-step plan, and nothing runs until someone approves it. Its promise is breadth: six hundred seven tools your own AI client can call, from code generation and WinCC Unified migration to service diagnostics with live values and a virtual factory acceptance test in PLCSIM Advanced, all with backups and approvals. It sells to integrators and machine builders for two hundred ninety-five euros per seat and year. -->

<!-- slide: t_tiamcp | slide -->
<!-- kicker: A closer look · TIA MCP, from its own screenshots -->
## TIA MCP: a control centre around the AI you already use

> *Vendor screenshot (not redistributed): TIA MCP dashboard: TIA Portal connected, write mode enabled with snapshots, one workplan waiting for approval, licence and signed updates*

**1 ·** Dashboard: TIA connection, write mode, snapshots before writes, plans waiting for approval

> *Vendor screenshot (not redistributed): TIA MCP project browser showing a ladder block drawn as in TIA Portal, with tabs for blocks, tags, UDTs, hardware and HMI*

**2 ·** Project browser: ladder drawn as in TIA; edits go through tools that take a snapshot

> *Vendor screenshot (not redistributed): TIA MCP copilot using a local Ollama model offline, listing PLC tags after a tool call*

**3 ·** Copilot on a local model, offline; its changes also arrive as plans to approve

**How work flows:** your AI client (Claude, Copilot, Cursor) → TIA MCP’s tools → a plan → your approval → snapshot and write → compile, test in PLCSIM, virtual FAT

<!-- source: Screenshots: benesl-automation.cz/en/tia-mcp (Czech interface, v2.8.x) -->
<!-- notes: Here is TIA MCP through its own screenshots, so we judge what it actually is. It is a control centre around the AI you already use. The dashboard shows the TIA Portal connection, whether writing is allowed, the snapshots taken before each write, and plans waiting for approval. The project browser draws ladder logic as TIA Portal does; changes go through its tools, which take a snapshot first. And it has its own copilot, which can run a local model with no internet; those changes also arrive as plans to approve. The flow: your AI client calls its tools, it makes a plan, you approve, it backs up and writes, then compiles and tests in PLCSIM. It is a serious, carefully built product. -->

<!-- slide: tiamcp | slide -->
<!-- kicker: Competitor 1 of 5 · Benešl Automation, Czech Republic -->
## TIA MCP: the deepest verification, guards you must switch on

Python MCP server for your own AI client · v2.28.1 · 607 tools · €295 per seat per year

![diagram](svg/tiamcp_2.svg)

**━ TIA MCP** (scores) · **╍ Our target**

**Delivers on the promise** • Breadth is real: 607 tools, three languages, WinCC, diagnostics • Write lock and backup enforced in the server, not in a prompt • PLC download off by default; three human steps to enable

**Stops short** • Public only since Oct 2026; one-person vendor, very fast releases • By default the AI may write and approve its own plans • Telemetry on by default

**Best for:** A Siemens integrator who wants the widest toolset in their own AI client and will set the guards

<!-- source: Scores = criteria met on the score sheet. Source: benesl-automation.cz, EULA 1.3, user guide 2.22 (26 Dec 2026) -->
<!-- notes: Competitor one, TIA MCP, twenty-three of thirty-five points. Its radar is wide: breadth four, verification five, live diagnostics and data control four. Write safety and human in the loop are only two, because its guards exist but are off by default and the AI may approve its own plans. Maturity two: public for three months, one person behind it. Against our dashed target it is wider, but we go further on write safety, human in the loop and data control. The next slide shows every point. -->

<!-- slide: tiamcp_rating | slide -->
<!-- kicker: Rating table · TIA MCP -->
## TIA MCP: 23 of 35 points, each tied to a feature

| Capability | Score | Criterion 1 | Criterion 2 | Criterion 3 | Criterion 4 | Criterion 5 |
|---|---|---|---|---|---|---|
| **Breadth** | 4 | SCL plus LAD or FBD **✓ SCL, LAD, FBD** | HMI screens or scripts **✓ WinCC Unified, Comfort** | Hardware, network or drives **✓ Hardware and networks** | Project work: libraries, Git or migration **✓ Git; Comfort migration** | Beyond one TIA project: other PLC or ECAD **✗ TIA Portal only** |
| **Write safety** | 2 | Automatic backup before each write **✓ Atomic backup, rollback** | Diff or preview before a change lands **✓ Plan preview; download preview** | Compile gate: failing code not applied **✗ Compile-fix loop, no gate stated** | Consent for every write, on by default **✗ Write lock off by default** | No mode lets the AI write unconfirmed **✗ AI may self-approve** |
| **Human in loop** | 2 | AI shows a plan before it acts **✓ Multi-step plans** | Human approval on by default **✗ Approval optional** | Human accepts or rejects each change **✗ Approve per plan, not per change** | Second-person review in the tool **✗ Not offered** | Every AI write kept in a log or history **✓ Audit log of every write** |
| **Verification** | 5 | Compiles generated code in TIA **✓ Compile-fix loop** | Generates and runs unit tests on PLCSIM **✓ UT\_ test blocks in PLCSIM** | Tests run automatically: CI, Test Suite, migration check **✓ Excel scenarios, Test Suite** | Plant-level check with a process model **✓ Closed-loop process models** | Test report kept as evidence **✓ Virtual FAT report** |
| **Live diagnostics** | 4 | Reads live values from a PLC **✓ Live values** | Own client, without TIA online **✓ OPC UA, Web API, PUT/GET** | Trace or logging over time **✗ Not stated** | AI explains faults from live data **✓ Why the machine stopped** | Two or more protocols **✓ Three protocols** |
| **Data control** | 4 | Project files stay on the workstation **✓ Runs locally** | Choice of AI provider or client **✓ Any MCP client** | Local model supported **✓ Local model** | Nothing sent to the vendor by default **✗ Telemetry on by default** | Offline licence **✓ Licence checked offline** |
| **Maturity** | 2 | On the market over 12 months **✗ Public since Oct 2026** | A team or company, not one person **✗ One-person vendor** | Published customers or pilots **✗ None published** | Versioned or signed releases, changelog **✓ Signed updates, changelog** | Formal terms: EULA and support **✓ EULA 1.3** |

<!-- source: ✓ point earned, with the feature that earns it · ✗ no point, with the reason. Evidence: benesl-automation.cz, user guide 2.22, EULA 1.3 (26 Dec 2026) -->
<!-- notes: This is TIA MCP's rating table. Every point is linked to the feature that earns it, and every missing point to its reason. Twenty-three of thirty-five. Verification gets all five points: it compiles, generates test blocks, runs scenarios and Test Suite, checks against closed-loop process models and produces a factory acceptance report. Write safety gets only two: the backup and the preview are real, but there is no stated compile gate, the write lock is off by default, and the AI may approve its own plans. Maturity is two because it is young and run by one person, even though its releases are signed. -->

<!-- slide: tiamcp_loop | slide -->
<!-- kicker: Closed-loop review · TIA MCP -->
## TIA MCP: from promise to rating

| Workflow step | Their feature | As shipped (evidence) | Rating (points from the rating table) | Our response |
|---|---|---|---|---|
| **Write code, compile** | 607 tools; SCL, LAD, FBD; compile-fix loop | Backup before every write, in the server; write lock off by default | **Write safety 2**: has backup, diff; lacks compile gate, consent by default, no bypass | Adopt backup per write · fix: rule 1 |
| **Approve, review, release** | Plans with approval; audit log | AI may write and approve its own plans by default; no second reviewer | **Human in loop 2**: has plan, write log; lacks approval by default, per-change accept, second reviewer | Fix: rules 4 and 5 |
| **Test, plant check** | Virtual FAT in PLCSIM Advanced with process models | Real simulator tests and FAT reports; not required before a change lands | **Verification 5**: has compile, unit tests, automatic runs, plant model, report | Adopt PLCSIM runs · fix: physics plant |
| **Safety code, download** | Download behind three human steps | Off by default; F-code needs login and confirm | **Grade 2 each** (default guard); not 3: the path exists | Fix: rules 2 and 3 |
| **Diagnose live plant** | Why the machine stopped, with live values | Reads via OPC UA, Web API and S7 PUT/GET, without TIA online | **Live diagnostics 4**: has live read, own client, fault explanation, 2+ protocols; lacks trace | Adopt read-only diagnosis (roadmap) |
| **Data, AI model** | Local; any AI client or local model | Runs locally; telemetry on by default | **Data control 4**: has local files, AI choice, local model, offline licence; lacks nothing sent | Match any client · no telemetry |

**Breadth 4**: has code, HMI, hardware, project work; lacks beyond TIA · **Maturity 2**: has releases, terms; lacks 12 months, team, customers

> **Loop closed →** we adopt: server-side backup, PLCSIM test runs, read-only diagnostics · we fix: self-approval (rules 1, 4), download path (rule 3), telemetry (rule 6) · re-scored at each release

<!-- source: Reviewed: v2.28.1, user guide 2.22, EULA 1.3 (26 Dec 2026). Grades: 3 inherent · 2 default · 1 optional · 0 none -->
<!-- notes: This slide closes the loop for TIA MCP, one workflow step per row: its promise, what actually ships, the points it earns from the rating table, and what we do about it. Writing earns two write-safety points, for the backup and the preview; the compile gate, consent by default and protection against self-approval are missing. Verification earns all five. Download sits behind three human steps, a default guard. Diagnostics is strong. The bottom band is what we take from it and which of our rules answer its gaps; we re-score at every release, because it changes weekly. -->

<!-- slide: p_tiaconnect | slide -->
<!-- kicker: What they sell · T-IA Connect, in its own words -->
## “Automate TIA Portal engineering from API to validation”

> *Vendor screenshot (not redistributed): T-IA Connect Desktop showing the workplan view: a list of workplans, phase counters for implemented, verified and blocked, and a verification panel*

Official screenshot (t-ia-connect.com): T-IA Connect Desktop, workplans with verification

**Their promise**

- 577 REST endpoints and 500 MCP tools over TIA Openness
- Workplan-guided execution: plan, act, verify
- PLCSIM Advanced control, test harness, FAT and SAT reports
- Git source control and CI/CD pipelines for PLC projects
- Built-in Copilot with your own key or a local model
- CODESYS V3 and a VS Code extension; 100% on premises

**Sold to:** integrators, OEMs, DevOps teams · **Price:** €149 per seat per month

<!-- source: Source: t-ia-connect.com (26 Dec 2026); claims are the vendor’s -->
<!-- notes: T-IA Connect promises to automate TIA Portal engineering from API to validation. The screenshot from its website shows its desktop application with workplans, where each phase is counted as implemented, verified or blocked. Its promise is integration: a documented REST interface with five hundred seventy-seven endpoints next to five hundred MCP tools, so scripts, pipelines and plant systems can drive TIA Portal. Around it: simulator control, a test harness, factory and site acceptance reports, Git and pipelines, its own Copilot, CODESYS and a VS Code extension, all on premises. It sells to integrators, machine builders and DevOps teams at one hundred forty-nine euros per seat and month. -->

<!-- slide: t_tiaconnect | slide -->
<!-- kicker: A closer look · T-IA Connect, from its own screenshots -->
## T-IA Connect: TIA Portal as a service your scripts and AI can drive

> *Vendor screenshot (not redistributed): T-IA Connect Desktop block editor showing an SCL function block for a conveyor with commented sections and a Compile button*

**1 ·** Block editor: SCL with comments, compile from the desktop app

> *Vendor screenshot (not redistributed): T-IA Connect Desktop ladder editor with two networks, running lamp and fault lamp*

**2 ·** Ladder networks edited directly, with an instruction palette

> *Vendor screenshot (not redistributed): T-IA Connect project reports screen with customer, developer, FAT and SAT report types and selectable sections*

**3 ·** Reports: customer, developer, FAT and SAT, generated as PDF

**How work flows:** scripts, CI pipelines or an AI client → REST API or MCP → T-IA Connect service → TIA Portal → workplan with verification → reports and Git

<!-- source: Screenshots: t-ia-connect.com (French interface; they show API v2.8.907, newer than the v2.7.365 we reviewed) -->
<!-- notes: T-IA Connect, through its own screenshots. Its idea is to turn TIA Portal into a service that scripts, pipelines and AI can drive. Its desktop app edits SCL and ladder blocks directly and compiles them, and it generates project reports, including factory and site acceptance test reports, as PDFs. The flow: a script, a pipeline or an AI client calls its REST API or MCP tools, the service drives TIA Portal, a workplan tracks what was done and verified, and the results go into reports and Git. Note that these screenshots show a newer version than the one we reviewed, so some of our findings may already be out of date. -->

<!-- slide: tiaconnect | slide -->
<!-- kicker: Competitor 2 of 5 · FeelAutom, France -->
## T-IA Connect: the best integration platform, the loosest defaults

.NET service: REST API, MCP and Copilot · v2.7.365 · €149 per seat per month

![diagram](svg/tiaconnect_3.svg)

**━ T-IA Connect** (scores) · **╍ Our target**

**Delivers on the promise** • Documented REST API: scripts, CI and MES can drive TIA • 18 months on the market; CODESYS and VS Code • Workplans track implemented, verified and blocked phases

**Stops short** • 134 write tools need no approval • A real-PLC download after a single approval • Online activation only; the highest price

**Best for:** A DevOps-minded team putting PLC projects into pipelines

<!-- source: Scores = criteria met on the score sheet. Source: t-ia-connect.com, terms and llms.txt (26 Dec 2026) -->
<!-- notes: Competitor two, T-IA Connect, eighteen points. It leans towards breadth and verification, four each, and maturity three. Control is its weak side: write safety one and human in the loop two, because most writes need no consent and a real PLC is one approval away. Live diagnostics one, since it reads the PLC only through TIA Portal. Our target covers the gaps it leaves open. -->

<!-- slide: tiaconnect_rating | slide -->
<!-- kicker: Rating table · T-IA Connect -->
## T-IA Connect: 18 of 35 points, each tied to a feature

| Capability | Score | Criterion 1 | Criterion 2 | Criterion 3 | Criterion 4 | Criterion 5 |
|---|---|---|---|---|---|---|
| **Breadth** | 4 | SCL plus LAD or FBD **✓ SCL, LAD, FBD blocks** | HMI screens or scripts **✗ WinCC not stated** | Hardware, network or drives **✓ Network and hardware** | Project work: libraries, Git or migration **✓ Libraries; Git** | Beyond one TIA project: other PLC or ECAD **✓ CODESYS V3** |
| **Write safety** | 1 | Automatic backup before each write **✓ Snapshots and archives** | Diff or preview before a change lands **✗ Not stated** | Compile gate: failing code not applied **✗ Not stated** | Consent for every write, on by default **✗ 134 write tools ungated** | No mode lets the AI write unconfirmed **✗ Writes run unconfirmed** |
| **Human in loop** | 2 | AI shows a plan before it acts **✓ Workplan: plan, act, verify** | Human approval on by default **✗ Not enforced** | Human accepts or rejects each change **✗ Not stated** | Second-person review in the tool **✗ Not offered** | Every AI write kept in a log or history **✓ Action history** |
| **Verification** | 4 | Compiles generated code in TIA **✓ Compile with diagnostics** | Generates and runs unit tests on PLCSIM **✓ Test harness on PLCSIM** | Tests run automatically: CI, Test Suite, migration check **✓ CI/CD pipelines** | Plant-level check with a process model **✗ No plant model** | Test report kept as evidence **✓ FAT and SAT reports** |
| **Live diagnostics** | 1 | Reads live values from a PLC **✓ Watch tables via TIA** | Own client, without TIA online **✗ Needs TIA online** | Trace or logging over time **✗ Not stated** | AI explains faults from live data **✗ Not stated** | Two or more protocols **✗ Through TIA only** |
| **Data control** | 3 | Project files stay on the workstation **✓ 100% on premises** | Choice of AI provider or client **✓ Own key or MCP client** | Local model supported **✓ Ollama, vLLM** | Nothing sent to the vendor by default **✗ Online activation** | Offline licence **✗ Online activation** |
| **Maturity** | 3 | On the market over 12 months **✓ About 18 months** | A team or company, not one person **✗ Team size not stated** | Published customers or pilots **✗ None published** | Versioned or signed releases, changelog **✓ v2.7.365, changelog** | Formal terms: EULA and support **✓ Terms published** |

<!-- source: ✓ point earned, with the feature that earns it · ✗ no point, with the reason. Evidence: t-ia-connect.com, docs, terms, llms.txt (26 Dec 2026) -->
<!-- notes: T-IA Connect earns eighteen points. Its breadth and verification are solid: three languages, hardware, libraries, Git, CODESYS, a test harness, pipelines and acceptance reports. It loses most on write safety, one point, because only snapshots are documented and one hundred thirty-four write tools run without consent, and on live diagnostics, one point, because it reads the PLC only through TIA Portal. Online activation costs two data-control points. -->

<!-- slide: tiaconnect_loop | slide -->
<!-- kicker: Closed-loop review · T-IA Connect -->
## T-IA Connect: from promise to rating

| Workflow step | Their feature | As shipped (evidence) | Rating (points from the rating table) | Our response |
|---|---|---|---|---|
| **Write code, compile** | 577 REST endpoints, 500 MCP tools | 134 write tools run with no approval | **Write safety 1**: has backup; lacks diff, compile gate, consent by default, no bypass | Fix: rule 1, every write accepted |
| **Approve, review, release** | Workplan: plan, act, verify; action history | Phases are tracked, not gated; no reviewer step | **Human in loop 2**: has plan, write log; lacks approval by default, per-change accept, second reviewer | Adopt workplan phases · fix: rules 4, 5 |
| **Test, plant check** | PLCSIM control, test harness, FAT and SAT reports | Harness optional; no plant model | **Verification 4**: has compile, unit tests, automatic runs, report; lacks plant model | Adopt FAT/SAT reports · fix: plant test |
| **Safety code, download** | Download and PLC control through the API | Real-PLC download after one approval; safety code not addressed | **Live plant 1, safety code 0**: one gate, no fence | Fix: rules 2 and 3 |
| **Diagnose live plant** | Online functions through TIA Portal | No own PLC client; needs TIA online | **Live diagnostics 1**: has live read; lacks own client, trace, fault explanation, 2+ protocols | Same limit today; read-only client planned |
| **Data, AI model** | Copilot, own key or local model; on premises | Local; licence activation needs internet | **Data control 3**: has local files, AI choice, local model; lacks nothing sent, offline licence | Fix: rule 6, offline licence |

**Breadth 4**: has code, hardware, project work, beyond TIA; lacks HMI · **Maturity 3**: has 12 months, releases, terms; lacks team, customers

> **Loop closed →** we adopt: an API for CI pipelines, workplan phases, FAT/SAT report format · we fix: ungated writes (rule 1), one-approval download (rule 3), safety code (rule 2) · re-scored at each release

<!-- source: Reviewed: v2.7.365, terms and llms.txt (26 Dec 2026). Grades: 3 inherent · 2 default · 1 optional · 0 none -->
<!-- notes: For T-IA Connect the loop explains its shape. Its API promise is real, but one hundred thirty-four write tools run without consent, so write safety earns one point, for snapshots. The workplan shows plan, act and verify, and the action history is kept, but nothing is enforced: two points. Testing and acceptance reports earn four verification points; there is no plant model. A real PLC is one approval away. We adopt its integration, workplan phases and report format, and answer the gaps with rules one, two and three. -->

<!-- slide: p_anyautomation | slide -->
<!-- kicker: What they sell · AnyAutomation Studio, in its own words -->
## “Your AI agent for TIA Portal and CODESYS”

> *Vendor screenshot (not redistributed): AnyAutomation Studio: a TIA project tree on the left, an SCL function block in the editor, and the AI chat on the right reviewing where the block is called and what happens when a conveyor faults*

Official screenshot (anyautomation.ch): project tree, SCL editor and the agent reviewing a block

**Their promise**

- An agentic IDE with full project context and any AI model
- SCL generation with a diff before import and a compile gate
- SCL unit tests on PLCSIM Advanced or a real S7, in CI
- Built-in OPC UA and S7 client: watch, trace, data logger
- TIA Portal V15–V21, CODESYS, OMRON, ABB robots, EPLAN
- Git client, block library, FUXA SCADA; no telemetry

**Sold to:** PLC programmers and commissioning teams · **Price:** CHF 110–550 per seat per year

<!-- source: Source: anyautomation.ch/en/studio and llms.txt (26 Dec 2026); claims are the vendor’s -->
<!-- notes: AnyAutomation promises an AI agent for TIA Portal and CODESYS. The screenshot from its website shows the whole idea: the project tree, an SCL block in the editor, and the agent answering where the block is called and what happens when a conveyor faults. Its promise is a complete engineering workbench: any AI model, a diff before every import, unit tests on the simulator or a real PLC, its own OPC UA and S7 client for live work, four platforms plus EPLAN, Git and a block library, and no telemetry. It sells to PLC programmers and commissioning teams for one hundred ten to five hundred fifty Swiss francs per seat and year. -->

<!-- slide: t_anyautomation | slide -->
<!-- kicker: A closer look · AnyAutomation Studio, from its own screenshots -->
## AnyAutomation Studio: a full engineering IDE with an agent inside

> *Vendor screenshot (not redistributed): AnyAutomation Studio editor: TIA project tree with hardware, blocks, EPLAN plant and library folders; SCL function block with code completion*

**1 ·** IDE: project tree with hardware, blocks and an EPLAN plant; SCL editor with completion

> *Vendor screenshot (not redistributed): AnyAutomation Studio test bench: 36 unit tests passed on PLCSIM, with assertions and a signal timeline*

**2 ·** Test bench: 36 unit tests passed on PLCSIM, with assertions and a signal timeline

**How work flows:** you ask in the chat → the agent reads the project → proposes SCL as a diff → you approve → import and compile → unit tests on PLCSIM or a real S7 → commit to Git

<!-- source: Screenshots: anyautomation.ch (Editor, UnitTesting); the agent chat appears on the previous slide -->
<!-- notes: AnyAutomation Studio, from its own screenshots. It is a complete engineering IDE with an agent inside. The project tree holds hardware, blocks, an EPLAN plant and a block library, next to a proper SCL editor. Its test bench is the most developed we saw: here thirty-six unit tests pass on PLCSIM, with assertions and a timeline of the signals. The flow: you ask, the agent reads the project, proposes code as a diff, you approve, it imports and compiles, runs unit tests, and commits to Git. For a PLC programmer this is the most complete workbench on the market. -->

<!-- slide: anyautomation | slide -->
<!-- kicker: Competitor 3 of 5 · AnyAutomation, Switzerland -->
## AnyAutomation Studio: the most complete IDE, settings decide safety

IDE with built-in agent · TIA V15–V21, CODESYS, OMRON, ABB · CHF 110–550 per seat per year

![diagram](svg/anyautomation_4.svg)

**━ AnyAutomation** (scores) · **╍ Our target**

**Delivers on the promise** • Four platforms plus EPLAN in one IDE • Own S7 and OPC UA clients; the best test runner • No telemetry; credentials in the Windows vault

**Stops short** • “Allow all tools” mode skips confirmations • Tests can run on real PLCs; the agent clicks in other apps • An IDE to adopt; EULA bars high-risk sectors

**Best for:** Programmers and commissioning teams who want one workbench across vendors

<!-- source: Scores = criteria met on the score sheet. Source: anyautomation.ch, docs, EULA, llms.txt (26 Dec 2026) -->
<!-- notes: Competitor three, AnyAutomation Studio, has the most rounded radar and the highest competitor total, twenty-seven: breadth and live diagnostics five, verification and data control four. Write safety and human in the loop three, because the guards can be switched off with allow-all. It is our strongest competitor. We beat it by making acceptance and review rules, not settings, and by verifying against a physics-based plant. -->

<!-- slide: anyautomation_rating | slide -->
<!-- kicker: Rating table · AnyAutomation -->
## AnyAutomation: 27 of 35 points, each tied to a feature

| Capability | Score | Criterion 1 | Criterion 2 | Criterion 3 | Criterion 4 | Criterion 5 |
|---|---|---|---|---|---|---|
| **Breadth** | 5 | SCL plus LAD or FBD **✓ SCL, STL, LAD, FBD** | HMI screens or scripts **✓ WinCC Unified, FUXA** | Hardware, network or drives **✓ Hardware; EPLAN import** | Project work: libraries, Git or migration **✓ Git client, block library** | Beyond one TIA project: other PLC or ECAD **✓ CODESYS, OMRON, ABB, EPLAN** |
| **Write safety** | 3 | Automatic backup before each write **✗ Not stated** | Diff or preview before a change lands **✓ Diff before import** | Compile gate: failing code not applied **✓ Compile gate** | Consent for every write, on by default **✓ Asks per tool** | No mode lets the AI write unconfirmed **✗ “Allow all tools” mode** |
| **Human in loop** | 3 | AI shows a plan before it acts **✗ Not stated** | Human approval on by default **✓ Per-tool approval** | Human accepts or rejects each change **✓ Approve the diff** | Second-person review in the tool **✗ Not offered** | Every AI write kept in a log or history **✓ Chat and Git history** |
| **Verification** | 4 | Compiles generated code in TIA **✓ Compile gate** | Generates and runs unit tests on PLCSIM **✓ SCL unit tests** | Tests run automatically: CI, Test Suite, migration check **✓ Tests in CI** | Plant-level check with a process model **✗ Device simulation only** | Test report kept as evidence **✓ CI test results** |
| **Live diagnostics** | 5 | Reads live values from a PLC **✓ Watch tables** | Own client, without TIA online **✓ Own OPC UA and S7 client** | Trace or logging over time **✓ Trace, data logger** | AI explains faults from live data **✓ AI analyses PLC data** | Two or more protocols **✓ OPC UA, S7, MQTT** |
| **Data control** | 4 | Project files stay on the workstation **✓ Local-first processing** | Choice of AI provider or client **✓ 20+ providers** | Local model supported **✓ Ollama, LM Studio** | Nothing sent to the vendor by default **✓ No telemetry** | Offline licence **✗ Account-bound licence** |
| **Maturity** | 3 | On the market over 12 months **✓ Since 2025** | A team or company, not one person **✗ One owner** | Published customers or pilots **✗ None published** | Versioned or signed releases, changelog **✓ Versioned, changelog** | Formal terms: EULA and support **✓ EULA published** |

<!-- source: ✓ point earned, with the feature that earns it · ✗ no point, with the reason. Evidence: anyautomation.ch, docs, EULA, llms.txt (26 Dec 2026) -->
<!-- notes: AnyAutomation earns the most of any competitor, twenty-seven points. Breadth and live diagnostics are full: four platforms plus EPLAN, its own OPC UA and S7 client with traces. Write safety is three: the diff, the compile gate and per-tool consent are real, but there is no stated backup, and the allow-all mode loses the no-bypass point. Its human-in-the-loop score is three because there is no plan step stated and no second reviewer. -->

<!-- slide: anyautomation_loop | slide -->
<!-- kicker: Closed-loop review · AnyAutomation -->
## AnyAutomation Studio: from promise to rating

| Workflow step | Their feature | As shipped (evidence) | Rating (points from the rating table) | Our response |
|---|---|---|---|---|
| **Write code, compile** | SCL generation, diff before import, compile gate | Asks per tool; “allow all tools” skips confirmations | **Write safety 3**: has diff, compile gate, consent by default; lacks backup, no bypass | Adopt diff before import · fix: no allow-all |
| **Approve, review, release** | Agent chat; Git client | Per-tool approval; review not enforced; record is chat and Git | **Human in loop 3**: has approval by default, per-change accept, write log; lacks plan, second reviewer | Fix: rules 4 and 5 |
| **Test, plant check** | SCL unit tests on PLCSIM or real S7, in CI | Best test runner; tests optional; device-level simulation | **Verification 4**: has compile, unit tests, automatic runs, report; lacks plant model | Adopt unit tests in CI · fix: plant test |
| **Safety code, download** | Download; tests on a real PLC | Safety code: a EULA rule only; allow-all reaches the PLC | **Safety code 0, live plant 1**: instructions, optional guard | Fix: rules 2 and 3 |
| **Diagnose live plant** | OPC UA and S7 client: watch, trace, logger | Own clients, independent of TIA Portal | **Live diagnostics 5**: has live read, own client, trace, fault explanation, 2+ protocols | Adopt read-only trace (roadmap) |
| **Data, AI model** | Any model, 20+ providers or local; no telemetry | Credentials in the Windows vault; nothing leaves | **Data control 4**: has local files, AI choice, local model, nothing sent; lacks offline licence | Match, plus admin-locked policy |

**Breadth 5**: has code, HMI, hardware, project work, beyond TIA · **Maturity 3**: has 12 months, releases, terms; lacks team, customers

> **Loop closed →** we adopt: diff before import, unit tests in CI, multi-vendor reach, read-only trace · we fix: allow-all mode (rule 1), real-PLC tests (rule 3), safety code (rule 2) · re-scored at each release

<!-- source: Reviewed: docs, EULA, llms.txt (26 Dec 2026). Grades: 3 inherent · 2 default · 1 optional · 0 none -->
<!-- notes: AnyAutomation keeps most of its promises: a diff before import, a compile gate, per-tool approval, strong tests and its own S7 and OPC UA clients. What costs it points is that the guards are settings: the allow-all mode loses the no-bypass point and can reach a real PLC, and safety code is covered only by a licence rule. We adopt the diff, tests in CI and the multi-vendor reach, and make the guards rules that cannot be switched off. -->

<!-- slide: p_coilmind | slide -->
<!-- kicker: What they sell · Coilmind, in its own words -->
## “AI that writes ladder logic into your TIA Portal project, applied only if it compiles”

**No screenshot**

The vendor’s site, svghmi.pro, blocks automated access, so we could not take an image from it. Open svghmi.pro/coilmind in a browser to see the product.

Features from search excerpts of the vendor’s own pages

**Their promise**

- LAD and SCL written into the open project, with a compile gate
- A snapshot before each block or screen change; one-click restore
- Unit tests on PLCSIM Advanced; never downloads to real hardware
- STL to SCL or LAD, checked by the original’s tests
- WinCC Unified screens, scripts and tags
- AI included, or your own key or a local model; works for Claude Code

**Sold to:** individual PLC engineers · **Price:** €29–149 per month, task-capped

<!-- source: Source: svghmi.pro/coilmind via search excerpts (26 Dec 2026); claims are the vendor’s -->
<!-- notes: Coilmind promises AI that writes ladder logic into your TIA Portal project and applies it only if it compiles. We have no screenshot, because the vendor's site blocks automated access; please look at it in a browser. Its promise is simplicity: the AI is included, a block is applied only when it compiles, every change is snapshotted, tests run on the simulator, and it never touches a real PLC. It also converts old STL code and checks the result against the original's tests, and it can act as a helper for Claude Code. It sells to individual engineers from twenty-nine euros a month. -->

<!-- slide: coilmind | slide -->
<!-- kicker: Competitor 4 of 5 · svghmi.pro, individual developer -->
## Coilmind: simple and contained, but the AI works out of sight

Desktop agent with AI included · TIA V17–V21 · €29–149 per month, task-capped

![diagram](svg/coilmind_5.svg)

**━ Coilmind** (scores) · **╍ Our target**

**Delivers on the promise** • AI included, from €29 per month • Compile gate; never touches a real PLC • STL migration checked by the original’s tests

**Stops short** • Its inner model runs whole tasks out of sight • Default inference in the US • No Git, audit trail or team features

**Best for:** A single engineer who wants quick ladder help at low cost

<!-- source: Scores = criteria met on the score sheet; weakest evidence (vendor site blocks automated access) -->
<!-- notes: Competitor four, Coilmind, has the smallest radar, eleven points, and the least certain evidence. Breadth and verification three, data control three. Human in the loop, live diagnostics and maturity are zero: its model runs whole tasks with no approval step, it has no online access, and we could not read its terms. -->

<!-- slide: coilmind_rating | slide -->
<!-- kicker: Rating table · Coilmind -->
## Coilmind: 11 of 35 points, each tied to a feature

| Capability | Score | Criterion 1 | Criterion 2 | Criterion 3 | Criterion 4 | Criterion 5 |
|---|---|---|---|---|---|---|
| **Breadth** | 3 | SCL plus LAD or FBD **✓ LAD and SCL** | HMI screens or scripts **✓ WinCC Unified** | Hardware, network or drives **✗ No hardware** | Project work: libraries, Git or migration **✓ STL migration** | Beyond one TIA project: other PLC or ECAD **✗ TIA Portal only** |
| **Write safety** | 2 | Automatic backup before each write **✓ Snapshot per change** | Diff or preview before a change lands **✗ Not stated** | Compile gate: failing code not applied **✓ Applied only if it compiles** | Consent for every write, on by default **✗ Whole tasks run unseen** | No mode lets the AI write unconfirmed **✗ Not stated** |
| **Human in loop** | 0 | AI shows a plan before it acts **✗ Not stated** | Human approval on by default **✗ No per-change approval** | Human accepts or rejects each change **✗ Restore after, not accept before** | Second-person review in the tool **✗ Not offered** | Every AI write kept in a log or history **✗ No audit trail** |
| **Verification** | 3 | Compiles generated code in TIA **✓ Compile gate** | Generates and runs unit tests on PLCSIM **✓ PLCSIM unit tests** | Tests run automatically: CI, Test Suite, migration check **✓ STL checked by original tests** | Plant-level check with a process model **✗ No plant model** | Test report kept as evidence **✗ Not stated** |
| **Live diagnostics** | 0 | Reads live values from a PLC **✗ Not offered** | Own client, without TIA online **✗ Not offered** | Trace or logging over time **✗ Not offered** | AI explains faults from live data **✗ Not offered** | Two or more protocols **✗ Not offered** |
| **Data control** | 3 | Project files stay on the workstation **✓ Desktop app** | Choice of AI provider or client **✓ Own key** | Local model supported **✓ Ollama** | Nothing sent to the vendor by default **✗ Default AI in the US** | Offline licence **✗ Not stated** |
| **Maturity** | 0 | On the market over 12 months **✗ Not stated** | A team or company, not one person **✗ One developer** | Published customers or pilots **✗ None published** | Versioned or signed releases, changelog **✗ Not readable** | Formal terms: EULA and support **✗ Terms not readable** |

<!-- source: ✓ point earned, with the feature that earns it · ✗ no point, with the reason. Evidence: svghmi.pro via search excerpts (site blocks automated access) (26 Dec 2026) -->
<!-- notes: Coilmind earns eleven points, and its evidence is the weakest, because the vendor site blocks automated access, so several criteria score zero as not stated. What is documented: LAD and SCL, WinCC Unified, STL migration checked against the original's tests, snapshots and a compile gate. Human in the loop is zero, because its model runs whole tasks with no approval step or log, and maturity is zero because we could not read its terms or version history. -->

<!-- slide: coilmind_loop | slide -->
<!-- kicker: Closed-loop review · Coilmind -->
## Coilmind: from promise to rating

| Workflow step | Their feature | As shipped (evidence) | Rating (points from the rating table) | Our response |
|---|---|---|---|---|
| **Write code, compile** | LAD and SCL into the open project, compile gate | Inner model runs whole tasks; applied only if it compiles | **Write safety 2**: has backup, compile gate; lacks diff, consent by default, no bypass | Adopt snapshot per change · fix: rule 1 |
| **Approve, review, release** | Snapshot and one-click restore | No per-change approval; no Git or audit trail | **Human in loop 0**: lacks plan, approval by default, per-change accept, second reviewer, write log | Fix: rules 1, 4 and 5 |
| **Test, plant check** | PLCSIM unit tests; STL checked by original tests | Simulator tests; no plant model | **Verification 3**: has compile, unit tests, automatic runs; lacks plant model, report | Adopt equivalence tests for migration |
| **Safety code, download** | Never downloads to real hardware | No download path; F-blocks excluded | **Grade 3 each**: removed by design | Same choice: rules 2 and 3 |
| **Diagnose live plant** | Not offered | No online access | **Live diagnostics 0**: lacks live read, own client, trace, fault explanation, 2+ protocols | Not a gap we must close |
| **Data, AI model** | AI included; own key or Ollama | Default inference in the US | **Data control 3**: has local files, AI choice, local model; lacks nothing sent, offline licence | Fix: rule 6, local by default |

**Breadth 3**: has code, HMI, project work; lacks hardware, beyond TIA · **Maturity 0**: lacks 12 months, team, customers, releases, terms

> **Loop closed →** we adopt: no path to the plant, safety code excluded, migration equivalence tests · we fix: whole tasks out of sight (rule 1), no record (rules 4, 5), US default (rule 6) · re-scored at each release

<!-- source: Reviewed: search excerpts of svghmi.pro (26 Dec 2026). Grades: 3 inherent · 2 default · 1 optional · 0 none -->
<!-- notes: Coilmind removes the plant by design and excludes safety blocks, so those two hazards get the top grade, and we make the same choice. Its weakness is visibility: the model runs whole tasks out of sight, so human in the loop earns no points and there is no record of who changed what. We adopt its no-plant design and its migration equivalence tests, and fix visibility and records with rules one, four and five. The evidence here is the weakest. -->

<!-- slide: p_eigen | slide -->
<!-- kicker: What they sell · Siemens Eigen Engineering Agent, in its own words -->
## “An industrial AI solution directly connected to TIA Portal”

> *Vendor screenshot (not redistributed): Siemens key visual: an engineer at a desk with TIA Portal on one monitor and the Eigen chat window asking How can I help you today on the other*

Official key visual (siemens.com): TIA Portal next to the Eigen chat window

**Their promise**

> *Vendor screenshot (not redistributed): Siemens banner: Eigen Engineering Agent, AI built for TIA Portal, not adapted for it; 2 to 5x faster task execution, 80% higher solution quality, 50% greater engineering efficiency*

- SCL, LAD and FBD; fixes compile errors; tests verified with Test Suite and PLCSIM Advanced
- WinCC Unified scripts, SINAMICS drives, hardware, ECAD import
- Projects generated to Siemens standards from a description

**Sold to:** the 600,000 TIA Portal users · **Price:** annual seat on DEX, 1-month trial

<!-- source: Source: siemens.com product page, press releases (20 Apr, 17 Jun 2026), docs v2.3.0, Xcelerator blog (May 2026); figures are Siemens’ own, method not shown -->
<!-- notes: Siemens describes Eigen as an industrial AI solution directly connected to TIA Portal. The image is Siemens' own key visual: TIA Portal on one screen, the Eigen chat on the other. Its promise is the platform owner's: it creates and adapts SCL, ladder and function block code and fixes compile errors, generates tests and verifies them with Siemens' own Test Suite and PLCSIM Advanced, writes WinCC Unified scripts, sets up SINAMICS drives and hardware, imports electrical designs, and generates projects that follow Siemens' automation frameworks. Siemens' own banner claims two to five times faster task execution, eighty percent higher solution quality and fifty percent greater efficiency; we have not seen how these were measured, but they show what Siemens is selling: speed and quality inside the tool engineers already use. It is aimed at all six hundred thousand TIA Portal users, sold as an annual seat on Siemens' marketplace with a one-month trial. -->

<!-- slide: eigen | slide -->
<!-- kicker: Competitor 5 of 5 · Siemens, Germany -->
## Siemens Eigen: the platform owner’s agent, on Siemens’ cloud

Local app on TIA Openness with Siemens cloud AI · TIA V19–V21.1 · annual seat on DEX

![diagram](svg/eigen_6.svg)

**━ Siemens Eigen** (scores) · **╍ Our target**

**Delivers on the promise** • Siemens frameworks, drives and ECAD import built in • Verifies code with Test Suite and PLCSIM Advanced • Asks permission to act; no training on your data

**Stops short** • Siemens cloud only; no model choice or local AI • No stated limit for safety code or download • No review gate or release record; V19 and up

**Best for:** Siemens-standard shops that accept Siemens’ cloud AI

<!-- source: Scores = criteria met on the score sheet. Source: siemens.com, press releases (Apr, Jun 2026), docs.tia.siemens.cloud v2.3.0 (26 Dec 2026) -->
<!-- notes: Competitor five is Siemens itself, with the Eigen Engineering Agent, eighteen points. Breadth five, maturity and verification four: the platform owner's strengths, with Siemens frameworks, drives and ECAD import, and testing through Test Suite and PLCSIM Advanced. Human in the loop three, because it asks permission. But write safety and data control are one: no backup, diff or gate is documented, and the AI runs only in Siemens' cloud. Live diagnostics zero, none documented. Its documentation sets no boundary for safety code or download, and has no review gate or release record. -->

<!-- slide: eigen_rating | slide -->
<!-- kicker: Rating table · Siemens Eigen -->
## Siemens Eigen: 18 of 35 points, each tied to a feature

| Capability | Score | Criterion 1 | Criterion 2 | Criterion 3 | Criterion 4 | Criterion 5 |
|---|---|---|---|---|---|---|
| **Breadth** | 5 | SCL plus LAD or FBD **✓ SCL, LAD, FBD** | HMI screens or scripts **✓ WinCC Unified JavaScript** | Hardware, network or drives **✓ SINAMICS, PROFINET** | Project work: libraries, Git or migration **✓ VB migration; SAF generation** | Beyond one TIA project: other PLC or ECAD **✓ ECAD XML/AML import** |
| **Write safety** | 1 | Automatic backup before each write **✗ Not stated** | Diff or preview before a change lands **✗ Not stated** | Compile gate: failing code not applied **✗ Fixes errors; no gate stated** | Consent for every write, on by default **✓ Asks permission per action** | No mode lets the AI write unconfirmed **✗ Not stated** |
| **Human in loop** | 3 | AI shows a plan before it acts **✗ Not stated** | Human approval on by default **✓ Permission by default** | Human accepts or rejects each change **✓ Allow or deny each action** | Second-person review in the tool **✗ Not offered** | Every AI write kept in a log or history **✓ Local chat history** |
| **Verification** | 4 | Compiles generated code in TIA **✓ Fixes compile errors** | Generates and runs unit tests on PLCSIM **✓ Generates tests, PLCSIM Adv.** | Tests run automatically: CI, Test Suite, migration check **✓ TIA Test Suite** | Plant-level check with a process model **✗ No plant model** | Test report kept as evidence **✓ Test Suite results** |
| **Live diagnostics** | 0 | Reads live values from a PLC **✗ None documented** | Own client, without TIA online **✗ None documented** | Trace or logging over time **✗ None documented** | AI explains faults from live data **✗ None documented** | Two or more protocols **✗ None documented** |
| **Data control** | 1 | Project files stay on the workstation **✓ Project files local** | Choice of AI provider or client **✗ Siemens AI only** | Local model supported **✗ No local model** | Nothing sent to the vendor by default **✗ Prompts to Siemens cloud** | Offline licence **✗ Online SaaS seat** |
| **Maturity** | 4 | On the market over 12 months **✗ GA April 2026** | A team or company, not one person **✓ Siemens** | Published customers or pilots **✓ 100+ pilots; ANDRITZ** | Versioned or signed releases, changelog **✓ Changelog 1.0–2.3** | Formal terms: EULA and support **✓ DEX terms, support** |

<!-- source: ✓ point earned, with the feature that earns it · ✗ no point, with the reason. Evidence: siemens.com, press releases, docs.tia.siemens.cloud v2.3.0 (26 Dec 2026) -->
<!-- notes: Siemens Eigen earns eighteen points, with a clear profile. Breadth five: code, WinCC Unified, drives and PROFINET, migration and project generation, and ECAD import. Verification four, through Test Suite and PLCSIM Advanced. Maturity four: Siemens, more than a hundred pilots, a changelog and formal terms, losing only the point for twelve months on the market. But write safety is one: the documentation describes per-action permission, and no backup, diff, compile gate or bypass protection. Data control is one: project files stay local, but the AI is only Siemens' and runs in its cloud. -->

<!-- slide: eigen_loop | slide -->
<!-- kicker: Closed-loop review · Siemens Eigen -->
## Siemens Eigen: from promise to rating

| Workflow step | Their feature | As shipped (evidence) | Rating (points from the rating table) | Our response |
|---|---|---|---|---|
| **Write code, compile** | Creates SCL, LAD, FBD; fixes compile errors | Asks permission before each action in TIA | **Write safety 1**: has consent by default; lacks backup, diff, compile gate, no bypass | Adopt consent prompt · fix: diff per change |
| **Approve, review, release** | Chat next to TIA Portal | No review gate; local chat history only | **Human in loop 3**: has approval by default, per-change accept, write log; lacks plan, second reviewer | Fix: rules 4 and 5 |
| **Test, plant check** | Tests verified with TIA Test Suite and PLCSIM Advanced | Automatic verification; not on F-PLCs; no plant model | **Verification 4**: has compile, unit tests, automatic runs, report; lacks plant model | Adopt Test Suite · fix: plant test |
| **Safety code, download** | No claim made | No stated limit for safety code or download | **Safety code 0, live plant 2**: permission is the only guard | Fix: rules 2 and 3 |
| **Diagnose live plant** | No claim made | None documented | **Live diagnostics 0**: lacks live read, own client, trace, fault explanation, 2+ protocols | Same limit today |
| **Data, AI model** | Siemens cloud AI; no training on your data | Files stay local; prompts go to Siemens cloud; no local model | **Data control 1**: has local files; lacks AI choice, local model, nothing sent, offline licence | Fix: rule 6 |

**Breadth 5**: has code, HMI, hardware, project work, beyond TIA · **Maturity 4**: has team, customers, releases, terms; lacks 12 months

> **Loop closed →** we adopt: Test Suite and PLCSIM verification, consent before acting, Siemens standards · we fix: safety code and download (rules 2, 3), no review or record (rules 4, 5), cloud only (rule 6) · re-scored at each release

<!-- source: Reviewed: docs v2.3.0, press releases (26 Dec 2026). Grades: 3 inherent · 2 default · 1 optional · 0 none -->
<!-- notes: For Siemens Eigen, permission per action earns the consent point, but no backup, diff or compile gate is documented, so write safety is one. Verification earns four with Siemens' own Test Suite and PLCSIM Advanced, but not on safety PLCs and without a plant. Its documentation makes no claim about safety code or downloading. Files stay local, but the AI runs only in Siemens' cloud, so data control is one. We adopt the test integration and the consent prompt, and our rules two to six answer the rest. -->

<!-- slide: v_method | slide -->
<!-- kicker: Voice of the market · method -->
## We added a fourth lens: what engineers say hurts

| **1 · Promise** · each vendor in its own words and screenshots | **2 · Built** · six hazards, 35-point rubric, products as shipped | **3 · Loop** · each feature against the workflow step, our response | **4 · Voice (new)** · the pains engineers name, then every product re-rated on them |
|---|---|---|---|

**How we listened**

| **1 · Find** Internet Archive index of r/PLC: 36 threads that name AI, ChatGPT, Claude, Copilot, agents | **2 · Collect** Archived copies only; sites that block bots were respected. 31 threads, 1,326 posts | **3 · Label** 151 comments, 50 a year at random, read and labelled by hand | **4 · Validate** Keyword rules checked against the labels; weak rules dropped | **5 · Weigh** Pain weights from the labels; 95% ranges by resampling threads | **6 · Re-rate** Each product, and our plan, scored on the six pains |
|---|---|---|---|---|---|

| **Why this is a strength** • Repeatable: one script, one afternoon, rerun every quarter • Checkable: every thread is public and listed in our repo • Self-correcting: the hand check overturned our first keyword result • The same lens for every vendor, our own plan included | **Its limits** • One forum: self-selected, Rockwell-heavy, often sarcastic • Ends Aug 2025, before Eigen and the MCP agents • One coder so far; nothing on willingness to pay: interviews next |
|---|---|

<!-- source: Data, scripts and thread list: github.com/waxz/plc-coding, folder market\_survey -->
<!-- notes: So far we judged each product three ways: what it promises, what it actually ships against the same hazards and rubric, and how each feature serves a step of the workflow. All three look at products. None asks the people who would use them. So we added a fourth lens: what PLC engineers themselves say about AI. We used the Internet Archive's index of the r/PLC forum to find thirty-six threads about AI, ChatGPT, Claude, Copilot and agents, and read only archived copies; where a site blocks automated readers, we respected that. Thirty-one threads came through, with one thousand three hundred and twenty-six posts and comments. Then we drew a random sample of one hundred and fifty-one comments, fifty from each year, and read and labelled every one by hand. We checked our keyword rules against those labels and dropped the weak ones; in fact the check overturned one of our first results. The pain weights come from the hand labels, with ninety-five percent ranges from resampling the threads, and every product, and our own plan, is re-rated on them. We think the method is a strength: it is cheap, repeatable every quarter, public and checkable, it corrects itself, and it applies the same lens to everyone, including us. Its limits are real: one forum, self-selected and often sarcastic, one coder so far, ending before the agentic tools of 2026, and silent on willingness to pay. That is what our interviews are for. -->

<!-- slide: v_data | slide -->
<!-- kicker: Voice of the market · the evidence -->
## What the evidence is, and what it is not

| 36 r/PLC threads about AI found in the archive index | 1,326 posts and comments from 31 threads, 2023–2025 | 151 read and labelled by hand: 50 a year, random | 78 about AI for engineering work, from 19 threads | 14% precision of our first “explain code” keyword rule |
|---|---|---|---|---|

**Only about half of the talk is about our topic** (hand-labelled sample)

![Stacked bars by year: AI for engineering work 44% in 2023, 68% in 2024, 43% in 2025; the rest is AI inside the plant, jobs, and off-topic banter](img/f1_topics.png)

**Keyword rules against hand labels** Rules over- or under-count. All weights now come from the hand labels.

<!-- source: Sample: 151 comments, stratified by year, seed fixed; labelled by one coder (our AI assistant). A second, human coder is still needed -->
<!-- notes: Before we draw conclusions, here is exactly what the evidence is. We found thirty-six r/PLC threads about AI in the Internet Archive's index and read thirty-one, with one thousand three hundred and twenty-six posts and comments. Then we did what keyword counting cannot do: we drew a random sample of one hundred and fifty-one comments, fifty from each year, and read and labelled every one by hand. Two lessons. First, only about half of the talk is about our topic, AI for engineering work. The rest is about AI inside the plant, such as vision and predictive maintenance, about jobs, or plain banter; in 2025 a quarter of the comments are about AI in the plant. So raw counts over the whole forum mislead. Second, our own first keyword rules were unreliable. The rule for "explaining code" had a precision of fourteen percent: it caught words like documentation. Our earlier slide said explaining code was the most widespread need. The hand labels show it is raised in only two of seventy-eight comments. We were wrong, and we corrected it. From here on, every weight comes from the hand labels. One caveat: the labels were made by one coder, our AI assistant. A second, human coder is the next step. -->

<!-- slide: v_voice | slide -->
<!-- kicker: Voice of the market · what engineers talk about -->
## The talk is about generated code, and whether it can be trusted

![Dot plot with 95% ranges, share of 78 engineering-work comments: generating PLC code 24%, wrong or broken output 19%, must check 13%, scripts 12%, ladder quality 12%, lacks context 10%, manuals 9%, hype 8%, prompting effort 6%, training data 6%, confidential data 5%, safety 5%, troubleshooting 3%, explain existing code 3%, deskilling 3%](img/f3_prevalence.png)

**1 · Proof is the core pain** Wrong output (19%) and “must check” (13%) are the top concerns. Of 25 comments on generating code, only 7 are positive.

**2 · Then context and ladder** The AI lacks the process and customer context (10%); ladder output is poor (12%); too little PLC code to learn from (6%).

**3 · Rare, but decisive** Safety and confidentiality: 5% each. Few raise them, but when they do, they end the discussion.

**4 · We were wrong** Explaining existing code: 2 of 78 comments, not the top need our keyword count suggested.

<!-- source: Hand-labelled: 78 comments on AI for engineering work (19 threads, r/PLC 2023–2025); lines are 95% Wilson ranges; a comment can carry several themes -->
<!-- notes: Here is what engineers actually talk about, from the seventy-eight hand-labelled comments on AI for engineering work. Each dot is the share of comments raising a theme, and the line is its ninety-five percent range; with seventy-eight comments these ranges are wide, so read the order of the top themes, not the decimals. The conversation is dominated by one thing: generating PLC code, and whether the result works. Wrong or broken output is the top concern, nineteen percent, and "I have to check everything, I can't trust it" is next, thirteen percent. Of twenty-five comments about generating code, only seven are positive. Next come missing process and customer context, poor ladder logic, and too little public PLC code to learn from. Engineers do use AI, for scripts, emails, Excel and looking things up in manuals. Safety and confidentiality are raised in only five percent of comments each, but when they come up they are deal-breakers, so we weigh them by severity as well as frequency. And one correction: explaining existing code, which our first keyword count called the top need, appears in only two of seventy-eight comments. -->

<!-- slide: v_stance | slide -->
<!-- kicker: Voice of the market · mood and tools -->
## More negative than positive, and no warming trend yet

**Stance of comments on AI for engineering work** (hand-labelled)

![Diverging bars: 2023 36% negative, 41% positive (n 22); 2024 44% negative, 21% positive (n 34); 2025 41% negative, 27% positive (n 22); all years 41% negative, 28% positive (n 78)](img/f2_stance.png)

**Brands and tools named** (all 1,326 posts)

![Line chart, mentions per 100 posts: ChatGPT 12, 13, 6 in 2023 to 2025; Rockwell 4, 6, 6; Siemens 3, 4, 5; Copilot 0, 6, 3.5; Claude 0, 1.4, 1.4](img/f5_tools.png)

| **41% negative, 28% positive.** After the 2023 novelty, the critics outnumber the fans. The yearly samples are small (22–34) and their ranges overlap: no proven trend. | **ChatGPT is the reference point.** Vendor copilots appear in 2024 (Rockwell’s FactoryTalk Copilot); Claude is rare. Rockwell is named more than Siemens: this forum leans Rockwell. | **Before the agents.** The data ends in mid-2025, before Siemens Eigen and the TIA MCP tools shipped. Whether they changed the mood is unknown. |
|---|---|---|

<!-- source: Stance: 78 hand-labelled comments; tool mentions: keyword counts over all posts, per 100 posts per year (2023: 192, 2024: 360, 2025: 774) -->
<!-- notes: What is the mood? Among the hand-labelled comments on AI for engineering work, forty-one percent are negative and twenty-eight percent positive; the rest are mixed or neutral. In 2023, when ChatGPT was new, fans and critics were about even. In 2024 and 2025 the critics outnumber the fans. But be careful: each year has only twenty-two to thirty-four labelled comments, and the ranges overlap, so we cannot claim a trend, only that there is no sign of warming. On the right, which tools and brands people name. ChatGPT is the reference point throughout. Copilot appears in 2024, partly Microsoft's and partly Rockwell's FactoryTalk Design Studio Copilot. Claude is rarely named. Rockwell is mentioned more often than Siemens, which tells us this forum leans toward Rockwell users, a bias to remember. Most importantly, the data ends in mid-2025, before Siemens Eigen and the TIA MCP tools shipped. Whether agents with compile and test gates change the mood is exactly what our interviews and the next survey round must find out. -->

<!-- slide: v_quotes | slide -->
<!-- kicker: Voice of the market · in their words -->
## What PLC engineers say about AI

| Where it helps “I have made so many AI-generated Python scripts… it’s like AI just handed me a scripting language.” “Take an existing program and have it write out a sequence of operations based on the old code… that could be huge.” | Where it fails “All the LLMs I’ve tried were useless at writing ladder and bad at STX.” “I’ve seen AI muck up a basic starter circuit with a seal-in.” | What blocks it “Show me proof it never hallucinates and I’ll look at it as something other than a child’s toy.” “Machinery that WILL kill someone if it doesn’t work properly. It’s my name, my license, my liberty on the line.” “A non-starter for damn near every client I work with is that it’s cloud.” | What it costs “It would be easier to code it yourself than go through the hassle of explaining what you want.” “Programming is not really where I lose most of my time.” “Look at AI more like an intern than an engineer. You delegate low-value tasks and you check the result carefully.” |
|---|---|---|---|

<!-- source: r/PLC threads 2024–2025 (Copilot, “AI tools for PLC programming”, “Using AI as a controls engineer” and others); lightly trimmed, usernames omitted -->
<!-- notes: Numbers are easier to believe with voices behind them, so here are ten comments, lightly trimmed. Where AI helps: scripts, and turning an old program into a readable sequence of operations. Where it fails: ladder logic, even a basic start-stop circuit with a seal-in. What blocks it is the strongest column. Show me proof it never hallucinates. Machinery that will kill someone if it is wrong: my name, my license, my liberty. And for many clients, anything in the cloud is a non-starter. What it costs: explaining what you want can take longer than writing it, and programming is often not where the time goes. The last quote is the attitude we want to design for: treat the AI like an intern, give it low-value tasks, and check the result carefully. That is the programmer-in-the-loop principle in the engineers' own words. -->

<!-- slide: v_recap | slide -->
<!-- kicker: Voice of the market · the workflow, recapped -->
## Where the pain sits in the PLC workflow

|  | **1 · Specify** | **2 · Write** | **3 · Compile** | **4 · Simulate** | **5 · FAT** | **6 · Commission** | **7 · Run, change** |
|---|---|---|---|---|---|---|---|
| Engineers say | **Lacks context 10%,** prompting effort 6%: “easier to code it yourself” | Generating code is 24% of the talk; ladder poor 12% | Rarely raised: already solved by TIA Portal | **Biggest pain:** wrong output 19%, must check 13% | AI lacks “real world context from the application layer” | Safety 5%: rare, but “my license on the line” | Rarely raised: explain code 3%, troubleshooting 3% |
| Tools today | Eigen: description to project, ECAD import. Others: little | All five generate; LAD via SimaticML | All five: compile gate | PLCSIM unit tests in all; TIA MCP adds process models | TIA MCP virtual FAT; T-IA, AnyAutomation reports | Download gated (TIA MCP), one approval, or never (Coilmind) | All explain code; Rockwell’s Copilot praised for it |
| Our plan | **Our biggest gap.** Idea to test: spec to test cases first | Same Openness route; no edge claimed | Compile gate | **Plant-simulator run** as evidence (simulator built) | Plant scenarios to prepare FAT | AI never downloads; programmer does | Read-only explain as a low-risk entry; weak demand |

<!-- source: Shares: 78 hand-labelled r/PLC comments, 2023–2025; tool cells: vendor documentation, Dec 2026; our row is a plan, only the simulator exists -->
<!-- notes: Let us recap the workflow from the start of the deck, now with the engineers' voice on top, as shares of the seventy-eight hand-labelled comments. In the first row, what engineers say at each step; in the second, what today's AI tools cover; in the third, our plan. The tools crowd into writing and compiling code. Engineers do talk most about generating code, a quarter of all comments, but mainly about whether it works. The biggest pain sits in testing: wrong output nineteen percent, and "I must check everything" thirteen percent. The second pain is at the start: the AI lacks the process and customer context, and explaining what you want takes effort; only Siemens Eigen attacks that, with project generation and electrical-plan import. Safety is raised rarely, five percent, but it is decisive when it is. And explaining existing code, which we first thought was the top need, is rarely raised, three percent. Our plan meets the biggest pain with something we have built: a plant-simulator run as evidence. Its biggest gap is the specification step. We keep read-only explanation only as a low-risk entry point, not because engineers ask for it. -->

<!-- slide: v_pain | slide -->
<!-- kicker: Voice of the market · re-evaluation -->
## Re-rated on the pains engineers name, the order changes

| Pain · weight (95% range) | TIA MCP | T-IA Connect | AnyAutomation | Coilmind | Siemens Eigen | Ours (planned) |
|---|---|---|---|---|---|---|
| **Proof before trust** 38 (29–51) | ● Unit tests, virtual FAT with process models | ◐ Black-box PLCSIM harness | ● Test runner, coverage, mutation | ◐ Compile gate, PLCSIM tests | ● Test Suite, PLCSIM Adv. (claimed) | ● Plant-simulator evidence |
| **Specification and context** 22 (14–32) | ◐ Guided workflows, templates | ◐ Workplans, 40 block patterns | ○ Not addressed | ◐ Tests scaffolded from a spec | ● Description to project; ECAD import | ○ Open question |
| **Ladder and vendor formats** 22 (13–31) | ● LAD, FBD via SimaticML, compiled | ● SCL, LAD, FBD, GRAPH | ◐ SCL first | ● LAD with topology check | ● SCL, LAD, FBD | ◐ Same Openness route, unproven |
| **Safety and liability** 7 (2–14) | ● Download off by default; F-code read-only | ○ 134 writes unapproved; 1-approval download | ◐ Approvals can be loosened | ● Never downloads; no F-blocks | ◐ Asks per action; download not documented | ● Programmer authors; AI never downloads |
| **Confidential data, no cloud** 7 (0–13) | ◐ Local, offline; telemetry on by default | ◐ On premises; online activation, usage stats | ● No telemetry; local models | ○ Default model in a US cloud | ○ Siemens cloud AI, online seat | ● Local model, no telemetry |
| **Understand existing code** 3 (0–6) | ● Reading, cross refs, review | ◐ Block reading, doc search | ● Explorer, where-used, offline projects | ● Explains blocks, call graphs | ◐ Project-aware chat; not detailed | ◐ Read-only explain, planned |
| **Pain-weighted score** | 85 first in 27% | 58 | 63 | 63 | 88 first in 73% | 65 planned |
| Feature rubric, for comparison | 23 / 35 | 18 / 35 | 27 / 35 | 11 / 35 | 18 / 35 | 25 / 35 |

● meets it by default ◐ partly or optional ○ no or not stated. Score = sum of weight × (2, 1, 0) ÷ 2. Weights: share of 78 hand-labelled comments raising each pain.

<!-- source: Weights: r/PLC hand-labelled sample; cells: vendor documentation, Dec 2026; Eigen’s test claims are Siemens’ own; our column is a design target -->
<!-- notes: Now the re-evaluation, with weights taken from what engineers actually raise. Proof before trust carries thirty-eight of a hundred points; specification and context, and ladder and vendor formats, twenty-two each; safety and confidential data seven each; understanding existing code only three. A full dot means a product meets the pain by default, a half dot partly or as an option, an empty dot not at all or not stated. On these weights Siemens Eigen scores 88 and TIA MCP 85. Both are strong on proof and ladder; Eigen is the only one that really reduces specification effort, with project generation from a description and electrical-plan import, and TIA MCP is stronger on safety and local use. AnyAutomation and Coilmind score 63: AnyAutomation is the strongest on confidentiality and testing but has nothing for specification; Coilmind fits safety but sends data to a US cloud by default. T-IA Connect scores 58, mainly because writes run without approval. Our plan scores 65, as a plan only. Compare the feature rubric below: AnyAutomation had the most features, but features are not what engineers ask about first. And the platform owner, Siemens, is best placed against the real pains. -->

<!-- slide: v_robust | slide -->
<!-- kicker: Voice of the market · our framework -->
## A framework built on data, with its uncertainty shown

| **Weights from engineers.** Share of hand-labelled comments raising each pain, with 95% ranges | **Scores from documents.** Each product 2, 1 or 0 per pain, from vendor documentation | **Uncertainty from resampling.** Threads redrawn 4,000 times; weights and ranks recomputed |
|---|---|---|

**Pain weights**

![Pain weights: proof before trust 38 (range 29 to 51), specification and context 22, ladder and vendor formats 22, safety 7, confidential data 7, understand existing code 3](img/f6_weights.png)

**Pain-weighted score, 0–100**

![Scores with 95% bands: Siemens Eigen 88, first in 73% of resamples; TIA MCP 86, first in 27%; AnyAutomation 63; Coilmind 63; T-IA Connect 58; ours planned 65, range 56 to 75](img/f7_robust.png)

> Robust: Eigen and TIA MCP lead and cannot be separated; AnyAutomation and Coilmind tie; T-IA Connect is last in 80% of resamples. Our plan sits in the middle, with the widest range.

<!-- source: 78 hand-labelled comments, 19 threads; product points in the speaker notes of the previous slide; Eigen’s test claims are Siemens’ own -->
<!-- notes: This is our evaluation framework, rebuilt on real data. It has three inputs, each with a stated source. The weights come from engineers: the share of hand-labelled comments that raise each pain. Proof before trust carries thirty-eight of a hundred points, with a ninety-five percent range from twenty-nine to fifty-one; specification and context, and ladder and vendor formats, twenty-two each; safety and confidential data seven each; understanding existing code three. The product scores come from vendor documentation, two, one or zero per pain, as on the previous slide. And the uncertainty comes from resampling: we redraw the threads four thousand times, recompute the weights and the ranks, and see what holds. What holds: Siemens Eigen and TIA MCP lead, and we cannot separate them; Eigen comes first in seventy-three percent of resamples, TIA MCP in twenty-seven. Both cover proof and ladder well; Eigen also covers specification effort. AnyAutomation and Coilmind tie in the low sixties. T-IA Connect is last in eighty percent of resamples. Our plan scores about sixty-five, with the widest range, from fifty-six to seventy-five, because our biggest gap, specification and context, sits on a heavily weighted pain. That is an honest picture, and it tells us where to work. -->

<!-- slide: v_impact | slide -->
<!-- kicker: Voice of the market · what changes -->
## What the evidence changes in our plan

| **Confirmed: keep** • **Proof first.** The largest pain (38 of 100). Plant-simulator evidence answers it with a run, not a promise • **Programmer authors, AI never downloads.** Rarely raised, but decisive when it is • **Local first.** Cloud is a deal-breaker where it matters | **Changed** • **Specification and context become a priority** (22 of 100): our biggest gap, and Eigen’s strength • **Ladder output matters** (22 of 100): import as SimaticML and compile, never ASCII ladder • **Read-only explain is downgraded** to a low-risk entry: demand is weak (3%) | **Unknown: test next** • **Does “spec to test cases first” cut the effort?** Try it with design partners • **A second, human coder** for the 151 labels • **After the agents:** 10 interviews in Q1 and a survey rerun each quarter, including who pays |
|---|---|---|

> On the pains engineers name, Siemens Eigen and TIA MCP lead today. We score about 65 as a plan. To matter, we must win on proof and close the specification gap.

<!-- source: Based on 78 hand-labelled r/PLC comments and the pain-weighted re-rating; everything in our plan is design, not product -->
<!-- notes: So what does the evidence change? Some of our plan is confirmed. Proof first: it is by far the largest pain, thirty-eight of a hundred points, and a plant-simulator run answers it with evidence rather than a promise. The programmer stays the author and the AI never downloads: safety is rarely raised in numbers, but when it is, it decides. And local-first stays, because the cloud is a deal-breaker where it matters. Some things change. Specification and context become a priority: twenty-two points, our biggest gap, and exactly where Siemens Eigen is strongest. Ladder output matters: twenty-two points; we will import ladder as SimaticML through Openness and compile it, never paste text-art ladder. And read-only explanation is downgraded: we keep it only as a low-risk way in, because engineers rarely ask for it. Some things we do not know. Whether turning a specification into test cases first really cuts the effort; that needs design partners. Whether a second, human coder agrees with our labels. And how views have changed since the agentic tools of 2026, and who pays; that is what ten interviews in the first quarter and a quarterly survey rerun are for. The honest summary: on the pains engineers name, Siemens Eigen and TIA MCP lead today; our plan scores about sixty-five. To matter, we must win on proof and close the specification gap. -->

<!-- slide: gap | slide -->
<!-- kicker: The gap -->
## Every tool speeds up the middle of the work. Review and release are left to the customer.

| **Authorship** AI can write before a programmer reads | **Four eyes** No tool we studied requires a second reviewer | **Release record** No documented link from review to the downloaded code | **Hidden input** Project text can steer the AI unchecked |
|---|---|---|---|

<!-- source: From the public documentation of all five tools, Siemens Eigen included (Dec 2026); a tool may do more than it documents -->
<!-- notes: So here is the gap, in one sentence. Every tool speeds up the middle of the work. Review and release are left to the customer. In the public documentation, four things are missing: authorship, a required second programmer, a release record tied to the downloaded code, and protection against text inside the project steering the AI. In PLC automation, where safety comes first, these are not extras. We believe a safety-minded customer needs them; our first phase is to check that belief with real customers. -->

<!-- slide: proposal | slide -->
<!-- kicker: Our proposal -->
## \[Project name\]: the programmer’s AI assistant for TIA Portal

The AI drafts and checks. The programmer designs, accepts, tests and releases every change. Safety code and the plant stay out of the AI’s reach.

| **For the programmer** Faster drafts, explanations and checks, one small change at a time, always under their name. | **For the safety and quality lead** A required second review and a signed record of every release, ready for audits and handover. | **For the plant owner** No AI path to running machines, data kept in-house, and an offline licence for OT networks. |
|---|---|---|

Built on TIA Portal Openness and the Model Context Protocol, plus our own plant simulator with a PLC gateway, which works today.

<!-- source: Working name and scope to be confirmed by the team -->
<!-- notes: Here is our proposal. Working name to be decided. It is an AI assistant for TIA Portal built around the programmer. The AI drafts and checks. The programmer designs, accepts, tests and releases every change, and safety code and the running plant are out of the AI's reach by design. For the programmer it means faster work under their own name. For the safety and quality lead it means a required second review and a signed record of every release. For the plant owner it means no AI path to the machines and data that stays in-house. Technically we build on TIA Openness and the Model Context Protocol, and we bring our own plant simulator with a PLC gateway, which works today. Plant simulation itself is not new, as the next slides show; what we add is making it a routine step for every change. -->

<!-- slide: n_today | slide -->
<!-- kicker: Where we are today -->
## We have a plant simulator. The assistant itself is still a plan.

| **Built and measured** • Physics plant simulator: robots, conveyors, parcels, sensors • Fieldbus gateway: PLC to plant over TCP, 2.9–14.9 ms round trip • 22 library assets, 8 robot models • I/O code and test vectors, for SIMATIC AX (not yet TIA Portal) | **Not built yet** • TIA Portal Openness integration • The AI assistant: drafting, diff and accept • Safety fence, review workflow, signed release • Licensing, support, any customer | **Open questions** • Will programmers accept one-change-at-a-time review? • Will buyers pay for review and release records? • Can customer plants be modelled cheaply enough? • How far will Siemens take Eigen? |
|---|---|---|

Every competitor in this deck ships a working product today. We do not, and the plan is built to test our assumptions before we build much.

<!-- source: From here on, “planned” means design, not product. Built items: our robot\_studio repo, Dec 2026 -->
<!-- notes: Before the proposal, an honest status. What we have built and measured is a physics-based plant simulator with a fieldbus gateway, so a real PLC program can drive a simulated plant, with round trips between three and fifteen milliseconds. We have a library of twenty-two assets and eight robot models, and a generator for input and output code and test vectors, today for Siemens SIMATIC AX, not yet for TIA Portal. What we have not built is the assistant itself: no TIA Portal integration, no drafting, no review workflow, no signed release, no customers. And we have open questions that only users can answer. Every competitor in this deck ships a working product today; we do not. So the plan starts by testing our assumptions with design partners before we build much. -->

<!-- slide: flexible | slide -->
<!-- kicker: Flexible by design -->
## Work like each of them, with one safety core underneath

| like TIA MCP **Server for your AI** Claude, Copilot or Cursor call our tools over MCP | like T-IA Connect **API for scripts and CI** Pipelines run checks and plant tests on each change | like AnyAutomation **Inside your editor** Diffs and acceptance in VS Code or our web studio | like Coilmind **Quick tasks** A bundled or local model for one-off drafts |
|---|---|---|---|

**Same safety core in every mode**

Programmer accepts each write · Safety code fenced · No AI writes to a PLC · Signed release

> Simulated plant and PLC gateway Every mode verifies here · already built

<!-- source: Modes are planned; the simulated plant and gateway exist today -->
<!-- notes: We do not need to be different in every respect. Each competitor found a way of working that its users like, and we can offer the same convenience. A server for the AI client you already use, like TIA MCP. An interface for scripts and build pipelines, like T-IA Connect. Work inside your editor, like AnyAutomation. Quick one-off tasks with a bundled or local model, like Coilmind. What stays the same in every mode is the safety core: the programmer accepts each write, safety code is fenced, the AI never writes to a PLC, and every release is signed. And underneath all of it sits our simulated plant and PLC gateway, which exist today. So we learn from what they do well, and add what we think is missing. -->

<!-- slide: rules | slide -->
<!-- kicker: What we intend to build -->
## Six design rules, meant as product rules rather than settings

| **1 · Programmer accepts** Each AI draft is one small change shown as a diff. Nothing enters the project unaccepted. No autonomous mode exists. | **2 · Safety fenced** F-blocks, F-I/O, interlocks and emergency-stop logic are read-only to the AI, enforced by the product. | **3 · No path to the plant** No download, force or live write. The programmer downloads in TIA Portal under the plant procedure. |
|---|---|---|
| **4 · Four eyes built in** A second programmer reviews the diff and test evidence before release; the safety engineer joins when needed. | **5 · Signed release** Commit, tests, reviewers, AI model and block checksums in one signed record, checked at the machine. | **6 · Data stays yours** Any MCP client or local model, offline licence, no telemetry by default, policy locked by the admin. |

<!-- source: Design goals, not yet built or tested; competitors already offer parts of rules 1, 3 and 6 -->
<!-- notes: These are six design rules we intend to build. Competitors already offer parts of them, often as settings: TIA MCP has gated downloads and backups, Coilmind never downloads, AnyAutomation keeps data local. Our intent is to make them rules the product enforces. None of this is built or tested yet. One: the programmer accepts every change, and there is no autonomous mode to switch on. Two: safety code is read-only to the AI. Three: the product has no path to the plant at all; downloads stay in TIA Portal. Four: a second programmer must review before release. Five: every release carries a signed record, including which AI model drafted what, and the block checksums we can check at the machine. Six: the customer keeps their data, with any AI client or a local model and an offline licence. -->

<!-- slide: n_vc | slide -->
<!-- kicker: Plant simulation is not new -->
## Virtual commissioning already exists; here is where our simulator fits

| Tool | Vendor | What it simulates | Typical use |
|---|---|---|---|
| **PLCSIM Advanced** | Siemens | A virtual S7-1500 PLC; no machine | Logic tests on a PC |
| **SIMIT** | Siemens | Signals, devices and process behaviour | Virtual commissioning, operator training |
| **NX MCD, Process Simulate** | Siemens | 3D mechatronics, robots, kinematics | Machine and cell design, virtual commissioning |
| **Emulate3D** | Rockwell | 3D material handling and machines | Virtual commissioning, throughput |
| **TIA MCP process models** | Benešl | Closed-loop models with PLCSIM | Virtual FAT by the AI agent |
| Our simulator | us | Physics robots, conveyors, parcels; any PLC over TCP | Routine plant test of each AI-assisted change (planned) |

Larger tools are more complete. What we try is narrower: make a plant test a cheap, routine step of every change, for any PLC brand.

<!-- source: Vendor product pages; capabilities summarised, not compared in depth -->
<!-- notes: Our simulator is not a new idea, and we should say so. Siemens alone offers PLCSIM Advanced, a virtual PLC; SIMIT for signal and process simulation; and NX Mechatronics Concept Designer and Process Simulate for 3D machines and robot cells. Rockwell has Emulate3D. And among our competitors, TIA MCP already runs closed-loop process models for a virtual factory test. These tools are more complete than ours. What we try is narrower: make a plant test a cheap, routine step for every AI-assisted change, for any PLC brand that can open a TCP socket. Whether that is valuable enough is one of the questions our first phase has to answer. -->

<!-- slide: simulator | slide -->
<!-- kicker: What we have built: a plant simulator with a PLC gateway -->
## The real PLC program runs against a simulated plant before it meets the machine

**Your PLC program** Real CPU, PLCSIM, or any PLC with TCP sockets

**Fieldbus gateway** I/O over TCP, layout check, watchdog to safe state

**Plant simulator** Robots, conveyors, parcels, sensors, in real time

![Merge line in our simulator: two feeder belts with laser scanners merging parcels onto a main belt that ends in chutes](img/merge_line_view.jpg)

![diagram](svg/simulator_7.svg)

Median PLC round trip, ms, by the PLC’s communication task

<!-- source: Measured on SIMATIC AX PLCSIM, Dec 2026 (our docs/fieldbus.md). Code generator: SIMATIC AX today -->
<!-- notes: This is what we have actually built, and it works. The real PLC program, on a real CPU, in PLCSIM, or on any PLC that can open a TCP socket, runs in closed loop against a simulated plant. On the left you see one of our lines: two feeders with laser scanners merging parcels onto a main belt. Our gateway exchanges the I/O images, refuses a PLC program whose layout is out of date, and puts the line into a safe state if the PLC stops talking. The chart on the right is measured, not promised: with the PLC's communication task at one millisecond, the median round trip is under three milliseconds. So we verify logic and algorithms, sequencing, interlocks and throughput, before anyone stands at the machine. One honest limit: the code generator writes SIMATIC AX today; TIA Portal and CODESYS are next. -->

<!-- slide: assets | slide -->
<!-- kicker: Simulation assets -->
## A starting library of plant assets

![Conveyor line in our simulator: a parcel source, belts, a lift, a pusher diverter with a reject chute and roller conveyors carrying parcels](img/conveyor_line_view.jpg)

![diagram](svg/assets_8.svg)

What a plant is built from (count)

Robot models

Conveyors

Equipment

Devices

Sensors

Safety

![A two-level elevator between a belt conveyor and roller conveyors in a factory layout in our simulator](img/equipment_view.jpg)

![Six industrial and collaborative robot arms side by side in our simulator](img/overview_view.jpg)

<!-- source: Our robot\_studio repo: 22 library assets, 8 robot models (ABB, FANUC, KUKA, UR, Franka, …); MuJoCo or Isaac Sim physics -->
<!-- notes: The simulation assets are a strength in their own right. Every line we test is built from a library: conveyors of every kind, from belts and rollers to diverters and wheel sorters; equipment such as lifts and chutes; devices like panels, emergency stops and signal towers; sensors such as light barriers and laser scanners; and eight robot models from ABB, FANUC, KUKA, Universal Robots and Franka. On the left is a full conveyor line with a reject diverter. Each asset carries its physics and its I/O signals, so a new customer line is assembled, not modelled from scratch. It is a starting library, small next to commercial simulation tools, but every project can make it larger. -->

<!-- slide: evalflow | slide -->
<!-- kicker: The plant evaluation workflow -->
## From a layout to evidence in the release record

built **1 · Build the plant** from the library or a DXF layout

built **2 · Map the I/O** channels and a checked I/O map

built **3 · Generate I/O code** ST plus unit-test vectors

built **4 · Run the real program** PLCSIM or a real CPU

planned **5 · Play scenarios** faults, jams, restarts, peak load

planned **6 · Sign the evidence** results into the release record

![Top view of a factory layout in our simulator: walls from a DXF plan, two conveyor lines and sketch lines being edited](img/layout_tab_view.jpg)

| **Catches before site** Wrong sequences, interlock gaps, throughput limits, lost communication | **Reuses every asset** Each customer line becomes a library entry for the next project |
|---|---|

<!-- source: Steps 1–4 exist in our robot\_studio repo; 5–6 are the plan -->
<!-- notes: Here is how a plant evaluation runs. One: we build the plant from the asset library or from the customer's DXF layout; you see a layout being drawn at the bottom left. Two: we map the I/O channels, and a report checks every signal. Three: we generate the PLC's I/O code with unit-test vectors. Four: the real PLC program runs against the plant, in PLCSIM or on a real CPU. These four steps work today. Five and six are the plan: scripted scenarios such as faults, jams, restarts and peak load, and the results signed into the release record. What it catches is exactly what usually surfaces on site: wrong sequences, interlock gaps, throughput limits and lost communication. And every line we build stays in the library for the next customer. -->

<!-- slide: workflow | slide -->
<!-- kicker: How it works -->
## Every step has a human owner

| Programmer **1 · Designs the change** | AI assistant **2 · Drafts one small change** | Programmer **3 · Reads, edits, accepts** | Simulator **4 · Compiles, runs against the plant** | Reviewer **5 · Reviews the evidence** | Programmer **6 · Releases and downloads** |
|---|---|---|---|---|---|

| **The product enforces** Acceptance of each write, the safety fence, review before release, and the signed release record. | **Stays with people and TIA Portal** Design, test expectations, the download under the plant procedure, and the check at the machine. |
|---|---|

<!-- source: Any failed compile, test or review returns to the programmer, never to the AI -->
<!-- notes: This is the workflow. Six steps, and every one has a human owner. The programmer designs the change. The AI drafts one small change. The programmer reads it, edits it and accepts it. TIA Portal compiles, and the program runs in closed loop against our simulated plant. A second programmer reviews the evidence. And the programmer releases and downloads. Below: what our product enforces, and what deliberately stays with people and TIA Portal. Any failure goes back to the programmer, never to the AI. -->

<!-- slide: compare | slide -->
<!-- kicker: How we compare -->
## What we plan to match, and what we plan to add

| Capability | TIA MCP | T-IA Connect | AnyAutomation | Coilmind | Siemens Eigen | Our project (planned) |
|---|---|---|---|---|---|---|
| **Programmer accepts every write** | Optional, via plans | 168 of 500 tools | If set to ask | No: whole tasks | Asks per action | Enforced |
| **Backup before change** | Every write | Manual | Diff only | Blocks, screens | Not stated | Every write |
| **Safety code fenced** | Read and review | Not stated | EULA rule only | F-blocks excluded | Not stated | Enforced |
| **No AI path to the PLC** | Off by default | 1 approval | Approval | Never downloads | Not documented | No such feature |
| **Logic verified on a simulated plant** | PLCSIM models, SIMIT | PLCSIM harness | Device simulation | PLCSIM unit tests | Test Suite, PLCSIM Adv. | Physics plant (simulator built) |
| **Second programmer required** | None | None | None | None | None | Enforced |
| **Signed release record** | Audit log only | Action history | Chat and Git | None found | Local chat history | Signed, with checksums |
| **Customer’s own AI or local model** | Yes | Yes | Yes, in the IDE | Optional | No: Siemens AI | Yes |
| **Fully offline licence** | Yes | No | 2-week grace | 14-day grace | No: online seat | Yes |

<!-- source: Competitor cells from vendor documentation (Dec 2026); our column is a design target; only the plant simulator exists -->
<!-- notes: Here is the comparison, now with Siemens Eigen. Where competitors have good safeguards, we plan to match them: TIA MCP backs up every write and gates downloads, Coilmind never downloads, most let the customer choose the AI. Where the public documentation shows nothing, we plan to add: required acceptance of each write, a required second reviewer, a signed release record, and routine tests on a simulated plant. Only the simulator exists today. Everything else in our column is a design target, and competitors may well add the same things; these are features others can copy, so our advantage would have to come from doing them well and early. -->

<!-- slide: bottleneck | slide -->
<!-- kicker: Strengthening our weak axes -->
## Close our three gaps without loosening the safety core

Each weak axis has a plan that keeps product rules 1–5 intact.

![diagram](svg/bottleneck_9.svg)

**Breadth** 3 → 4

**Data control** 5

**╍ 2027 target** · **━ Strengthened plan**

**Breadth: one simulator, every brand** TIA Portal SCL code, then CODESYS and Beckhoff adapters; a Modbus TCP fallback for any PLC.

**Live diagnostics: read, never write** Read-only OPC UA, CPU Web API and traces through our gateway; no live writes ever.

**Maturity: earn trust in public** Design partners, an external security assessment, an open gateway protocol, clear terms.

<!-- source: Scores 0–5, our assessment; strengthened values are a plan, not built -->
<!-- notes: Our radar also has a shape, and we should be honest about its weak side: breadth, live diagnostics and maturity. Each can be strengthened without loosening the safety core. Breadth: our simulator gateway already works with any PLC that speaks TCP. We add TIA Portal code generation first, then CODESYS and Beckhoff, which both have Openness-class interfaces, and a Modbus fallback for every other brand. Live diagnostics: we add reading, never writing, through OPC UA, the CPU web interface and traces in our gateway. Maturity cannot be bought, so we earn it in public: design partners, an external security assessment, an open protocol, and clear terms. The solid shape is where that plan takes us. -->

<!-- slide: business | slide -->
<!-- kicker: Business model -->
## Sell to teams that must prove their PLC changes are safe

| Machine buildersIn-house PLC teams under the EU Machinery Regulation. System integratorsFAT, SAT and handover documents for every project. Regulated plantsEnergy, water and process sites, where one rival’s EULA bars use. | Market anchors, per seat per yearTIA MCP €295 · AnyAutomation Pro+ CHF 550 · Coilmind €590–1,490 (Basic, Premium) · T-IA Connect €1,788 |
|---|---|

<!-- source: Tiers and prices are hypotheses to test with design partners; anchors are list prices (Dec 2026) -->
<!-- notes: Who pays? Teams that must prove their PLC changes are safe: machine builders under the new EU Machinery Regulation, system integrators who hand over FAT and SAT documents, and regulated plants in energy, water and process industries, where one competitor's licence even excludes use. We propose three tiers. A seat tier for the assistant, a team tier that adds the review workflow and signed releases, and an enterprise tier. The prices are blank on purpose: we will test them with design partners. For reference, the market today runs from about three hundred to eighteen hundred euros per seat and year. -->

<!-- slide: roadmap | slide -->
<!-- kicker: Plan -->
## Four phases, each with a gate before the next

| Q1 2027 · proposed **0 · Discover** Interview programmers and safety leads; sign 3–5 design partners; check secure-development needs. **Gate:** partners signed | Q2 2027 · proposed **1 · Read-only assistant** Explain, review and check against the company standard, on project copies only. **Gate:** weekly use by partners | Q3 2027 · proposed **2 · Drafting with acceptance** Diff-and-accept writes, safety fence, tests on our plant simulator, second review. **Gate:** no unaccepted write in pilots | Q4 2027 · proposed **3 · Signed releases** Release record with checksums, team admin and policy lock; external security assessment. **Gate:** first paying team |
|---|---|---|---|

<!-- source: Timing and scope are our proposal, to be confirmed after phase 0 -->
<!-- notes: The plan has four phases, and each ends with a gate. Phase zero: we talk to programmers and safety leads and sign three to five design partners. Phase one: a read-only assistant that explains and reviews, on project copies. Phase two: drafting, where every write is shown as a diff and accepted, with the safety fence and the second review. Phase three: signed releases and team administration, plus an external security assessment. We start reading-only on purpose, the same way we would ask any customer to start. -->

<!-- slide: risks | slide -->
<!-- kicker: Risks -->
## What could stop us, and how we answer it

| Risk | Our answer |
|---|---|
| **We have no product yet; the others ship today** | Start read-only and narrow; let design partners judge each phase before we build the next |
| **Siemens extends Eigen into our space** | Stay where Siemens does not: customer’s own or local AI, older TIA versions, offline sites, release records |
| **Competitors copy the safeguards** | Make rules 1–5 the product core, not settings; earn trust through an external assessment |
| **Openness changes with each TIA release** | Support fewer versions well; automated tests against every supported version |
| **Liability if a reviewed change still fails** | Never claim safety validation; clear terms; product liability insurance |
| **Programmers find acceptance too slow** | Small diffs and fast checks; measure time per change with design partners |
| **Plant models cost too much per customer** | Reuse library assets; measure modelling hours per line in phase 0 and stop if too high |
| **Small, price-sensitive market** | Charge for the team tier, where audit value sits, not the single seat |

<!-- source: Our assessment; to be revisited at each phase gate -->
<!-- notes: Eight risks. The first is plain: every competitor ships a working product and we do not, so we start narrow and let design partners judge each phase. The second biggest is Siemens itself. Our answer is to stay where Siemens does not go: customers' own or local AI, older TIA versions, offline sites, and release records. Competitors could copy our safeguards; we make them the core of the product and back them with an external assessment. TIA's interface changes with each release, so we support fewer versions well. On liability we never claim to validate safety. If programmers find acceptance too slow, we will see it early with design partners. Plant models may cost too much per customer, so we measure modelling hours early and are ready to stop. And because the market is small, we charge where the audit value sits: the team tier. -->

<!-- slide: ask | slide -->
<!-- kicker: The decision we need -->
## Fund phase 0: three months, \[\_\_\] people, \[€\_\_\], to sign 3–5 design partners.

| **Next week** Confirm the working name and the phase 0 team. | **Month 1** Interviews with programmers and safety leads at partner sites. | **Month 3** Gate review: partners signed, scope of the read-only assistant fixed. |
|---|---|---|

<!-- source: Questions and comments welcome -->
<!-- notes: That brings us to the decision. We ask for funding for phase zero: three months, a small team, and a budget we will confirm, with one goal: to sign three to five design partners. Next week we confirm the name and the team. In the first month we interview programmers and safety leads. At month three we hold a gate review. Thank you. We are happy to take your questions. -->
