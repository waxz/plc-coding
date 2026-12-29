# A pedestrian crossing: a step sequence

Shows a sequence with `CASE`, one timer that is started again for each step, and a check that the program makes on itself.

| File | Does |
|---|---|
| `src/TrafficLight.scl` | the steps and lamps. `conflict` stays set if cars and people ever had green together |
| `tests/crossing.txt` | one person crosses, with the times |
| `tests/impatient.txt` | the button held down: cars still get their time |
| `tests/bad_step.txt` | a step that doesn't exist leads to red for all |

Try it: set `allRed` to `T#0s`, or delete the `ELSE` branch, and press **Verify**.
