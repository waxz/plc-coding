# market_survey: scripts and data

The survey report, with its charts, is [`docs/market-survey.md`](../docs/market-survey.md). It is also published on the project's GitHub Pages site.

| File | What it does |
|---|---|
| `extract.py` | Turns archived r/PLC thread HTML (Internet Archive copies) into a JSON file of posts and comments |
| `themes.py` | First-round keyword theme counts. Superseded: see the correction in the report |
| `code.py` | Rule codebook over all posts; draws the random sample of 151 comments, stratified by year |
| `analyse.py` | Checks rule precision and recall against the hand labels, estimates prevalence with Wilson ranges, counts tool mentions |
| `weights_hand.py` | Pain weights from the hand labels, thread bootstrap, pain-weighted product scores and ranks |
| `figs.py` | Draws the charts in `figures/` |
| `threads_index.csv` | Every thread: date, comment count, URL. The comment text is not redistributed |
| `validation/` | Hand labels (ids, topic, stance, themes), sample ids, analysis results |
