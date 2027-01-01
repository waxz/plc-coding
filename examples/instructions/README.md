# Every SCL instruction, with the value it must give

One function block per instruction or language feature of [`softplc/COVERAGE.md`](../../softplc/COVERAGE.md). `"Runner"` calls them for three cycles (timers for 200 ms), then copies each result to `"Values"` and compares it into `"Results".ok[]`.

| File | Does |
|---|---|
| `src/T<n>.scl`, `src/T<n>_DB.db` | one instruction and its instance |
| `src/Runner.scl`, `src/Main.scl` | calls them, then compares |
| `src/Values.db`, `src/Results.db` | what came out, and whether it was expected |
| `tests/instructions/values.txt` | every `"Results".ok[]` is TRUE |

`plc-project.json` names `src/` as the PLC's folder; without it the editor would not see these files when it compares with TIA Portal.

**Don't edit these files:** they are made from softplc's coverage rows. From `softplc/`: `python verify.py --export`.

**Compared with a CPU on 2027-01-01:** TIA Portal V21 compiled this program, and a CPU 1511-1 PN in PLCSIM Advanced gave all 115 values as expected, in one run after a restart. A difference on another CPU is worth reading: the CPU is right until shown otherwise.

**Don't write `"Results".cycle`**, in a watch table for example: the program then goes through its steps again, on edges and timers that were used already, and `R_TRIG, F_TRIG` and `TP` give other values. softplc does the same. Switching the CPU to STOP and RUN puts it right: `"Results"` and `"Values"` are `NON_RETAIN`, so all data blocks get their start values and the steps run once. Do that after a download too.

After a sync the files are laid out as TIA writes them (`TON` as `TON_TIME`, a version, attributes). That is the same program.

Left out: `WR_SYS_T`, `WR_LOC_T` and `SET_TIMEZONE`, which would set the PLC's clock and time zone; `ReadFromArrayDBL` and `WriteToArrayDBL`, which use its load memory; the instructions that reach a data block by its number (TIA gives the numbers); and communication, whose partners need ports and addresses written into the PLC.

## On PLCSIM Advanced

**Use a PLC that holds nothing you need:** the download replaces its program, `Main` included.

1. In TIA Portal: a new project with an S7-1500, the address of the spare instance. In the CPU's properties, activate the OPC UA server (with its runtime license) and, for this test only, allow access without security and as guest.
2. From `softplc/`, `python verify.py --export` also writes `verify/plcsim.scl`, every block in one file. Add it under "External source files", right-click it, "Generate blocks from source", and compile.
3. Download to the instance and set it to RUN.
4. From `softplc/`: `python verify.py --against opc.tcp://<its address>:4840`. It only reads. `--record` notes the result for softplc's coverage table.
