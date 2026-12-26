# Market survey: how PLC engineers talk about AI (r/PLC, 2023–2025)

> **Correction (2026-12-27): read this first.** A hand-labelled validation sample showed that the keyword counts below over- and under-count:
> - The "explain/document code" rule had a precision of 0.14.
> - Explaining existing code appears in only 2 of 78 engineering-work comments, so it is **not** a top need.
>
> Use the hand-labelled results in the "Validated analysis" section. The keyword sections below are kept for transparency.


Collected 2026-12-27 for the competitor analysis / business plan deck.

## Method
- Reddit and PLCtalk refuse automated reads (HTTP 403), so live pages were not used.
- Source: Internet Archive (Wayback Machine) copies of r/PLC threads whose URL slug names AI, ChatGPT, Claude, Copilot, LLM, agent, etc.
  The thread list comes from the Wayback CDX index; wiring threads about "AI" (analog input) cards were dropped.
- 36 threads found, 33 downloaded, 31 with text: **1,326 posts and comments**, Jan 2023 – Aug 2025, plus one Jan 2026 post.
- [`extract.py`](https://github.com/waxz/plc-coding/blob/main/market_survey/extract.py) turns the archived HTML into a JSON file of posts and comments; [`themes.py`](https://github.com/waxz/plc-coding/blob/main/market_survey/themes.py) counts themes with keyword rules.
- [`threads_index.csv`](https://github.com/waxz/plc-coding/blob/main/market_survey/threads_index.csv) lists every thread (date, comment count, URL). The comment text itself is not redistributed here; rerun [`extract.py`](https://github.com/waxz/plc-coding/blob/main/market_survey/extract.py) on Wayback copies to rebuild it, then [`code.py`](https://github.com/waxz/plc-coding/blob/main/market_survey/code.py) to rebuild the sample ([`validation/sample_ids.json`](https://github.com/waxz/plc-coding/blob/main/market_survey/validation/sample_ids.json) indexes into its output).
- Keyword counts are rough (they overcount and undercount); the top comments of every thread were also read by hand.

## Limits
- One community, self-selected, mostly North American, Rockwell-heavy, and often sarcastic.
- Coverage stops around August 2025: **before** Siemens Eigen (GA April 2026), the TIA MCP servers and other agentic tools.
  This shows attitudes to chat assistants, not to agents with compile/test gates.
- Only threads archived by the Wayback Machine are included, which biases toward popular threads.
- Not a measurement of market size or willingness to pay.

## Theme counts (comments matching, threads matching)

| Theme | Comments | Threads |
|---|---|---|
| Uses AI for scripts (Python, VBA, Excel, emails), not PLC code | 100 | 21 |
| Explaining / documenting existing code | 81 | 25 |
| Manuals, datasheets, search | 60 | 20 |
| Productivity gain on tedious work | 50 | 20 |
| Vendor IDE lock-in, no API, import/export friction | 48 | 19 |
| Safety, liability ("my name, my license") | 39 | 16 |
| Output must be checked by someone who already knows | 34 | 16 |
| Too little public PLC code to train on | 31 | 13 |
| Process / machine knowledge is the real work | 29 | 16 |
| Confidentiality, IP, cloud not allowed | 27 | 14 |
| Hallucinations, confident wrong answers | 26 | 14 |
| Ladder output poor | 16 | 7 |
| Testing / simulation mentioned | 15 | 12 |
| AI hype from management, HR, sales, clients | 14 | 10 |

## Findings
1. **Engineers already use AI, but around the PLC rather than in it.** The common uses are Python scripts, emails, reports, reading manuals, and explaining someone else's code.
   - "Python. I have made so many ai generated python scripts… it's like AI just handed me a scripting language."
   - "You can upload a VFD manual and then ask it… how to change the parameter to enable reversing."
2. **Code generation is judged weak, especially ladder; structured text is better.**
   - "All the LLMs I've tried were useless at writing ladder and bad at STX."
   - "If you give claude a good prompt beforehand, it will write you 95% working structured text code."
   - "GPT can SORTOF do ST/SCL. It needs reminders on proper syntax. And logic fixes."
3. **The most valued use is understanding and documenting old code.** Rockwell's Copilot drew the most interest when it explained programs.
   - "Take an existing program and have it write out a sequence of operations… that could be huge."
4. **Trust and verification are the main barrier, not capability.**
   - "Show me proof it never hallucinates and I'll look at it as something other than a child's toy."
   - "You need to look at AI more like an intern than an engineer… check the result carefully."
   - "Unless you are using it to perform tasks which you are fully capable of, you are just guessing."
5. **Safety and personal liability.**
   - "Machinery that WILL kill someone if it doesn't work properly. It's my name, my license, my liberty on the line."
   - "Better than a beginner, worse than an expert. I'm sure people will trust it with more than it can do and kill someone."
6. **Cloud and IP are deal-breakers for many sites.**
   - Rockwell Copilot demo: "the part that is a non-starter for damn near every client I work with is that it's cloud."
   - "Where's the documentation on how my process IP is protected?"
   - One poster reports company policy making AI use "grounds for termination."
7. **Writing the specification is the bottleneck, not typing the code.**
   - "It would be easier to code it yourself than go through the hassle of explaining what you want."
   - "Programming is not really where I lose most of my time."
8. **Code generation from templates is old news.** "People have had spreadsheets that will write a scaffold ladder logic and populated tags for conveyors, for 10 or maybe 20 years… The newer stuff works also on excel via TIA portal openness."
9. **Vendor assistants are met with scepticism.**
   - Siemens' documentation beta: "I asked it 5 of the questions I got today and it answered them all wrong."
   - Emerson DeltaV AI: "we would never allow it to touch a qualified system."
   - A minority find Rockwell's Copilot "more impressed than I thought I would be."
10. **Field work is seen as safe from AI.** "AI is not going to drive to plants in remote areas and upgrade hardware."
    Some worry that juniors lose the grunt work they learn on.

## What it means for our plan
- **Supports:**
  - A local or on-premises model as an option.
  - The human programmer as author.
  - Evidence before a change reaches the machine; checking against a plant model speaks to "show me proof".
  - Explaining and documenting existing code as an entry use.
- **Challenges:**
  - Writing the specification costs effort.
  - Engineers may not see code writing as their bottleneck.
  - Template/Openness code generators already exist.
  - Strong scepticism toward vendor AI means trust must be earned with small, verifiable wins.
- **Still unknown:** attitudes after agentic tools (2026), willingness to pay, and the integrator vs. end-user split. These need interviews.

## Sources
Thread URLs and dates are in [`threads_index.csv`](https://github.com/waxz/plc-coding/blob/main/market_survey/threads_index.csv). Quotes are from those threads; usernames are omitted.

## Validated analysis (2026-12-27)

### Method
1. [`code.py`](https://github.com/waxz/plc-coding/blob/main/market_survey/code.py) applies a rule codebook to all 1,326 posts and draws a random sample stratified by year: 151 comments, about 50 per year, seed 20261227.
2. Each sampled comment was read and labelled by hand for topic, stance and themes ([`validation/hand_labels.txt`](https://github.com/waxz/plc-coding/blob/main/market_survey/validation/hand_labels.txt)).
   - Topic: E = AI for engineering work, P = AI inside the plant, J = jobs, O = off-topic.
   - Stance: + positive, − negative, m mixed, 0 neutral.
   - Labelled by one coder, an AI assistant. A second, human coder is still needed.
3. [`analyse.py`](https://github.com/waxz/plc-coding/blob/main/market_survey/analyse.py) checks rule precision and recall against the hand labels, estimates prevalence with Wilson ranges, and counts tool mentions.
4. [`weights_hand.py`](https://github.com/waxz/plc-coding/blob/main/market_survey/weights_hand.py) derives the pain weights from the hand labels and bootstraps them by thread (4,000 draws) to rank the products.
5. [`figs.py`](https://github.com/waxz/plc-coding/blob/main/market_survey/figs.py) draws the charts below.

### Results
- **Topic.** 78 of 151 comments (52%) are about AI for engineering work. The rest are about AI inside the plant (18%), jobs (10%) or off-topic (20%).
- **Stance** (engineering work, n = 78): 41% negative, 28% positive, 17% mixed, 14% neutral.
  - 2023 was evenly split.
  - 2024 and 2025 lean negative, but the yearly samples are small and no trend is proven.
- **Themes** (share of the 78):

  | Theme | Share |
  |---|---|
  | Generating code | 24% |
  | Wrong output | 19% |
  | Must check | 13% |
  | Scripts | 12% |
  | Ladder quality | 12% |
  | Lacks context | 10% |
  | Manuals | 9% |
  | Hype | 8% |
  | Prompting effort | 6% |
  | Training data | 6% |
  | Safety | 5% |
  | Confidentiality | 5% |
  | Explain code | 3% |

- **Generated code.** Of 25 comments about generating code, 7 are positive.
- **Pain weights** (sum to 100, 95% range):

  | Pain | Weight | 95% range |
  |---|---|---|
  | Proof before trust | 38 | 29–51 |
  | Specification and context | 22 | 14–32 |
  | Ladder and vendor formats | 22 | 13–31 |
  | Safety | 7 | 2–14 |
  | Confidential data | 7 | 0–13 |
  | Understanding existing code | 3 | 0–6 |

- **Pain-weighted product scores:**

  | Product | Score | Note |
  |---|---|---|
  | Siemens Eigen | 88 | First in 73% of resamples |
  | TIA MCP | 85 | First in 27% |
  | AnyAutomation | 63 | |
  | Coilmind | 63 | |
  | T-IA Connect | 58 | |
  | Our plan | 65 | Range 56–75; a plan, not a product |

  Product points (2, 1 or 0) come from vendor documentation; see [`weights_hand.py`](https://github.com/waxz/plc-coding/blob/main/market_survey/weights_hand.py).

## Charts

**Topic mix by year** (hand-labelled sample of 151 comments)

![Topic mix by year](assets/survey/f1_topics.png)

**What engineers talk about** (78 comments on AI for engineering work, 95% Wilson ranges)

![Theme prevalence](assets/survey/f3_prevalence.png)

**Stance by year** (78 comments on AI for engineering work)

![Stance by year](assets/survey/f2_stance.png)

**Brands and tools named** (all 1,326 posts, mentions per 100 posts)

![Tools named](assets/survey/f5_tools.png)

**Pain weights from the hand labels** (95% ranges, thread bootstrap)

![Pain weights](assets/survey/f6_weights.png)

**Pain-weighted product scores** (4,000 resamples; our plan is a design, not a product)

![Product scores](assets/survey/f7_robust.png)
