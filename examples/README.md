# Example projects

Each folder is a complete small PLC program with its own tests. Open one in the editor and press **Verify**: it is compiled, run in the simulation and tested. No TIA Portal and no PLC is needed.

| Folder | What it shows |
|---|---|
| [`motor`](motor/README.md) | **Start here.** A motor in SCL, a lamp in LAD, data types and a tag table. It has also run on PLCSIM |
| [`traffic-light`](traffic-light/README.md) | A step sequence with `CASE` and one timer |
| [`conveyor`](conveyor/README.md) | Ladder: start and hold, a timer, a call of an SCL function |
| [`tank`](tank/README.md) | Analog values, two alarms, and a simulated plant that answers the program |
| [`temperature`](temperature/README.md) | A PI controller in a cyclic interrupt; minutes of plant time in a moment |
| [`alarms`](alarms/README.md) | Delay, acknowledgement, horn, and which alarm came first |
| [`parts-queue`](parts-queue/README.md) | Tracking parts with a ring buffer |
| [`find-the-bug`](find-the-bug/README.md) | **Fails on purpose:** three mistakes no compiler sees, found by the sanitizer |
| [`two-plcs`](two-plcs/README.md) | Two PLCs in one folder, each with ladder and SCL, and shared libraries: `plc-project.json` |
| [`instructions`](instructions/README.md) | Every instruction softplc runs, each with the value it must give |
| [`communication`](communication/README.md) | TCP, UDP, S7 and Modbus, each with a real partner on the PC |
| [`monitor`](monitor/README.md) | Values that move, for watch tables and trends |
| [`game`](game/README.md) | Three games whose rules run in the PLC: a larger program |
| [`tcpframe`](tcpframe/README.md) | Framed TCP telegrams, with the library `tcpframe` |
| [`tcpstd`](tcpstd/README.md) | A fieldbus client over TCP, with the library `tcpstd` |

**Layout:** `src/` (SCL, data blocks, types), `blocks/` (LAD), `tags/` (tag tables), `tests/` (test scripts), and `softplc.json` where the simulation needs settings.

**Without the editor,** from `softplc/`:

```bash
python -m softplc test ../examples/tank ../examples/tank/tests/*.txt --sanitize
```

**All of them at once,** also from `softplc/`: `python -m unittest tests.test_examples`. A new folder is included by itself; it needs a `README.md`, a line in the table above, and at least one script in `tests/`.

**In TIA Portal:** on 2026-12-29, V21 compiled `motor`, `traffic-light`, `conveyor`, `tank`, `temperature`, `alarms`, `parts-queue`, `find-the-bug` and `two-plcs` without errors (CPU 1511-1 PN, V2.6); `tcpframe` and `tcpstd` were compiled earlier, see their libraries. On 2027-01-01 it compiled `instructions`, and PLCSIM Advanced gave all its 115 values as expected; `communication` ran there too, every exchange right. The other new ones have run in PLC Proof only, not on PLCSIM or a PLC. TIA warns that an output "might not be initialized" where a block reads its own output before writing it; that is meant, as the instance keeps the value.

The PowerShell scripts that drive TIA Portal are in [`workbench/powershell`](../workbench/README.md).
