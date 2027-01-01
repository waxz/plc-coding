# Reserved words probe

Made by `python workbench/python/reserved_words.py --probe`.

Which words does TIA Portal refuse as a variable name? One function block per word declares such a variable.

1. Open this folder in the editor.
2. Run **PLC Proof: Make a TIA Project from the Sources…**. It makes a new project `ReservedWordsProbe_<time>` and reports each block TIA refuses. No other project is changed.
3. Each refused `P_<word>` is a word TIA does not take. The report saying that the project does not compile is expected.

**Do not use Deploy, Compare, Push or Download here.** They are refused for this folder (`newProjectOnly` in `plc-project.json`).
