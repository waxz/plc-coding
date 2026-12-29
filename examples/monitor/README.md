# Something to watch: a motor, a tank and a wave

Made for the **Monitor** page and the web monitor: values that move, set points to change, and tags of several types.

| File | Does |
|---|---|
| `src/Demo.scl` | `Rig` (motor and tank, commands in `"Cmd"`), `Wave` (a sine, set up in `"Settings"`), and `Main` |
| `tags/IO.xml` | seven tags in I, Q and M |
| `tests/rig.txt`, `tests/wave.txt` | what they should do |

Start the simulation, open **Monitor**, and add `"Wave_DB".sine` and `"Rig_DB".speed` to a trend. `workbench/python/workflow_monitor_demo.py` builds it as a TIA project.
