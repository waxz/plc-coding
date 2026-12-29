# A tank with a simulated plant

Shows analog scaling (`NORM_X`, `SCALE_X`), switching between two levels, two alarms, and **testing against a plant**: the tank answers the pump, so the tests check what the plant does and not only the outputs.

| File | Does |
|---|---|
| `src/LevelControl.scl` | the control: the pump runs from 30 to 80 %, stops without flow or with a broken sensor |
| `tank_plant.py`, `softplc.json` | the tank, in Python, for softplc only: it never goes into the PLC |
| `tests/fill.txt` | normal operation |
| `tests/blocked_pipe.txt` | no flow, then acknowledged |
| `tests/broken_wire.txt` | a broken sensor wire is not an empty tank |

`SimPipeBlocked` and `SimWireBroken` are read by the plant model only.

**softplc runs `tank_plant.py` on your computer.** That holds for any project with `extensions` in `softplc.json`: look at the file before you verify a project from someone else.
