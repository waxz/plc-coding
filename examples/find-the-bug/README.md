# Find the bug: what a compiler does not see

**This project fails on purpose.** The block compiles without a warning, and the first test passes. The other three each reach a mistake that shows only while the program runs, and the sanitizer names the line, the values and the cause. Two of them stop the simulated CPU; the third gives a wrong number without a word. What a real CPU does depends on its type and its error OBs.

Press **Verify**, look at Problems, and repair `src/Statistics.scl` until all four tests pass.

| Test | Reaches |
|---|---|
| `tests/1_looks_fine.txt` | nothing: two light parts |
| `tests/2_heavy_parts.txt` | ten parts of 4 kg |
| `tests/3_eleventh_part.txt` | the eleventh part |
| `tests/4_taken_back.txt` | the only part is taken back |

<details><summary>The answers</summary>

1. `sum` is an Int: 10 × 4000 g is more than 32767. Make it a DInt, add with `INT_TO_DINT`, and convert the mean back with `DINT_TO_INT`.
2. `IF #next > 10` lets the index become 10, and the array ends at 9. It has to be `> 9`.
3. `#sum / #taken` divides by zero when the only part is taken back. Divide only when `#taken > 0`.

</details>
