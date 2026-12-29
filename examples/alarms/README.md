# Alarms: delay, acknowledgement, horn and first-out

Shows an array of a data type that holds a timer, a `FOR` loop over it, and edges.

| File | Does |
|---|---|
| `src/typeAlarm.udt`, `src/AlarmList.scl` | one alarm; eight of them, with the horn and the first one |
| `src/Main.scl` | which input is which alarm. The emergency stop counts as an alarm when its wire is broken |
| `tests/first_out.txt`, `horn.txt`, `short_signal.txt` | what came first; silence; a short signal and a stuck button |

This only **reports** an emergency stop. The stop itself belongs in the safety program or in hardware.
