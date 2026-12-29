# Three games that run in the PLC

Bolt Rally, Night Shift and Reversi: every rule is in SCL, and the page in the web monitor only draws. A larger program than the other examples, with loops, arrays and state.

| File | Does |
|---|---|
| `src/Input.scl` | what the page writes, and a watchdog that pauses the games when the page is gone |
| `src/Rally.scl`, `NightShift.scl`, `Reversi.scl` | the games |
| `tests/reversi.txt`, `tests/page_gone.txt` | the opening of Reversi; the watchdog |

How to play: "games run by the PLC" in [the workbench README](../../workbench/README.md).
