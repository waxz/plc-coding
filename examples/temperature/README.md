# An oven: PI control in a cyclic interrupt

Shows a controller of one's own, a cyclic interrupt OB, and minutes of plant time tested in a moment, because the time is simulated.

| File | Does |
|---|---|
| `src/PiController.scl` | the controller; the integral waits while the output is at its limit |
| `src/OvenModel.scl` | the oven, in SCL, for tests: leave it and its call out of a real PLC |
| `src/Control.scl` | the OB; `softplc.json` makes it a cyclic interrupt of 100 ms |
| `tests/heat_up.txt`, `door.txt`, `windup.txt` | reaches and holds the setpoint; an open door; a setpoint out of reach |

In TIA Portal, `Control` has to be created as a **cyclic interrupt** OB with 100 ms: a source file can't say so.

Try it: remove `NOT #limited AND` in the controller. `windup.txt` fails.
