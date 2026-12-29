# A conveyor in ladder (LAD)

Shows a LAD block with start and hold, an on-delay timer and a call of an SCL function. Click `blocks/Conveyor.xml` to see it drawn; **Monitor** in that view shows the live values.

| File | Does |
|---|---|
| `blocks/Conveyor.xml` | three networks: start and hold; the lamp after 2 s; the speed through `"Scale"` |
| `src/Scale.scl` | the SCL function that network 3 calls |
| `tests/start_stop.txt`, `tests/speed.txt` | stop wins over start; the scaling |

`blocks/Conveyor.xml` was written by hand in the form TIA exports. TIA V21 imports and compiles it (2026-12-29).
