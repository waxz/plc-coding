# Two PLCs, with ladder, SCL and shared libraries

`north/` and `south/` each hold the source code of one PLC. Both use `shared/scale`; only `south` also has the
library `tcpstd` that comes with PLC Proof. `plc-project.json` says so.

Open this folder in the editor and press **Verify**, or the check mark on one PLC.

| | `north`: a tank, 0 to 100 % | `south`: compressed air, 0 to 16 bar |
|---|---|---|
| LAD | `blocks/PumpControl.xml` (FB): start and hold, a timer for the lamp; `blocks/Limits.xml` (FC): two comparisons | `blocks/Relief.xml` (FC): the valve is set at 12 bar and reset at 8 |
| SCL | `Tank.scl`: a tank that answers the pump, and the average of 10 values (array, loop) | `Compressor.scl`: a step sequence with `CASE` |
| Tags | `tags/IO.xml` | `tags/IO.xml` |
| Tests | [`level`](tests/north/level.txt), [`pump`](tests/north/pump.txt), [`auto`](tests/north/auto.txt) | [`level`](tests/south/level.txt), [`relief`](tests/south/relief.txt) |

`Tank` and `Compressor` take the place of the plant: they move the sensor value `"Level".raw` themselves. In a real
machine, leave them out and copy the analog input there.

**Watch it run:** start the simulation of a PLC, and open **Monitor** on its node. A watch table and two trends are there
already. Set `"Cmd".auto` (north) or `"Cmd".run` (south) to `true`: the level goes up and down by itself. Then open
`blocks/PumpControl.xml` with **Show Ladder**, or `Tank.scl`, and switch the monitor on.

TIA Portal V21 compiled both PLCs without errors on 2026-12-29 (CPU 1511-1 PN, V2.6). The program has run in PLC Proof only, not on
PLCSIM or a PLC yet.
