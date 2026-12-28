# softplc: run a TIA Portal project's program on any machine, before it goes to TIA

Status: proof of concept, 2026-12-28. A project of its own inside plc-coding (`plc-coding/softplc`), kept apart so it can be released on its own. It runs `examples/bridge-test` and the folder pulled from `BridgeTest1511v26`:
- `motor_test.txt` passes 13/13 in simulated time (1.5 s simulated in 9 ms);
- it also passes 13/13 in real time over OPC UA, through the same test runner the bridge uses on PLCSIM.

**It is a first check only.** A run here shows the program as this runner understands it. The TIA compile and PLCSIM remain the checks before a real PLC.

## Use

From this folder. `sclang` (the SCL/LAD front end) is found as an installed package, in `SCLANG_PATH`, or in plc-coding's `workbench/python`. `asyncua` is needed only for `serve`.


```
python -m softplc check <folder>                     what loads, what is refused, the OB schedule, one cycle
python -m softplc test  <folder> <script.txt> ...    test scripts in simulated time: fast and repeatable
python -m softplc serve <folder> [--port 4840]       real time; tags over OPC UA, named as on PLCSIM
                        [--control]                  "stop" / "start" on stdin (STOP keeps values)
python -m softplc scl   <block.xml>                  a LAD block as the SCL that runs
```

The folder can be:
- the editor's layout (`tia-project.json` + `tia-source/<PLC>/`);
- plcc's legacy layout;
- any folder of `.scl`, `.db`, `.udt` and `.xml` files.

`check`, `test` and `serve` first compile offline with sclang's checker (types, members, tags, addresses); with an error, nothing runs.

One folder is one project. A block or data type declared in two source files is refused, naming both.

`serve` publishes every DB member and tag with the names an S7-1500 uses: the Siemens namespace URI, NodeIds such as `"Cmd"."start"`. The bridge's OPC UA client, the web monitor and the test scripts reach it as they reach PLCSIM.

## How it works

```
 tia-source/<PLC>/  ──►  sclang parser (SCL)  ───────────────►  one SCL interpreter  ──►  OB schedule, clock
                    ──►  ladder.py ─► lad2scl.py (LAD → SCL) ─┘          │
                                                                instructions registry  ◄── extensions
                                                                memory: I, Q, M, DBs   ◄── extensions (plant, devices)
```

- **One language at run time.** LAD networks are translated to SCL (`sclang/lad2scl.py`), part by part in dependency order, and then run by the same interpreter as SCL:
  - edge contacts and coils use the memory bit the LAD part names;
  - a value used by several parts is computed once into a temp.

  `python -m softplc scl` shows the result. The same parse feeds the checker and the ladder view.
- **Types:** Int, DInt and the other integer types wrap when stored. Integer `/` rounds toward zero, `MOD` keeps the dividend's sign, and Real is rounded to 32 bits. `DWORD_TO_REAL`, `REAL_TO_DWORD`, `LWORD_TO_LREAL` and `LREAL_TO_LWORD` copy the bits (not compared with a CPU yet); the other conversions convert the number. Arrays have their declared bounds; structs, UDTs and FB instances are kept.
- **OBs:**
  - program cycle: OB1, `Main`, or any OB not known otherwise, in number order;
  - startup: OB100;
  - cyclic interrupts: OB30–38, with S7's default periods.

  `softplc.json` can set any OB.
- **Time:** a simulated clock that advances by the cycle time, 10 ms by default. In `serve`, the wall clock.
- **Faults** put the CPU in STOP with the reason, as on a CPU without an error OB: division by zero, an index out of range, a loop that never ends, calls nested too deep.
- **Refusals:** an instruction, data type or LAD part the runner doesn't model stops the run and names it. Nothing is guessed. Today that includes `PEEK`, GET/PUT, TCON, `MOVE_BLK`, slices (`.%X3`), absolute addresses inside SCL, STL blocks, and SCL that the parser skipped.

## Communication and serialization

- **TCP:** `TCON`, `TSEND`, `TRCV` (ad hoc or fixed length) and `TDISCON` run on real sockets of this machine, with `TCON_IP_v4`. A program that uses them makes the CPU follow the wall clock, so a partner on the network sees real cycle times. An active TCON keeps trying while BUSY, as on an S7-1500. A partner that closes gives STATUS 16#80A1.
- **`Serialize` / `Deserialize`:** S7's standard memory layout (`softplc/layout.py`): Bools packed, 16-bit and longer types on even bytes, structs and arrays padded to even, `String[n]` with its two length bytes. The layout agrees with a hand-written one (the TcpFrame demo telegram). A CPU's own output hasn't been compared yet.
- **`Variant` parameters** pass the caller's variable by reference.
- **`softplc.json` `sources`:** blocks from other folders, a library for example: `{"sources": ["../../library/tcpframe"]}`.

First user: the TcpFrame library (`workbench/library/tcpframe`), run against `workbench/python/tcpframe.py`.

## Extending it (PROFINET devices, technology objects, the plant)

There are two kinds of extension point, both in Python:

| Point | For | How |
|---|---|---|
| **Instructions** (`softplc/instructions`) | system instructions, technology object blocks (`MC_Power`, `MC_MoveAbsolute`…) | a `Function` (stateless) or a `Block` (instance members + `run(cpu, state)`), registered with `cpu.registry.add(...)`. The instance data type name maps to it (`TON_TIME` → TON) |
| **Extensions** (`softplc/extensions.py`) | a plant model; a PROFINET IO device; an axis or drive behind a technology object; diagnostics DBs | `install` (register instructions), `started` (add DBs), `before_cycle` (write %I), `after_cycle` (read %Q) |

Extensions are loaded in three ways:
- in code: `Cpu(..., extensions=[...])`;
- on the command line: `--extension module:Class`;
- from `softplc.json` in the project folder: `{"extensions": ["plant.tank:Tank"], "cycle_ms": 10, "obs": {...}}`.

`test_softplc.ExtensionTests` has a tank model and a custom `BLINK` block as examples.

**Planned extensions:**
- **Technology objects:** the TO's DB (its `StatusWord`, `ActualPosition` and so on), and `MC_*` blocks as `Block`s acting on a simple axis model in `before_cycle`.
- **PROFINET IO:** devices from `hardware/` (their module addresses) and a plant model that writes and reads them. The devices' diagnostics would follow later (`DeviceStates`, `ModuleStates`).
- **More instructions:** each one with a test against PLCSIM's behaviour.

## What differs from an S7-1500 (known)

- **Array names over OPC UA** follow the CPU: elements are numbered from 0 whatever the declared bounds, so `"DB".a[0]` is the first element of an `Array[1..4]`. Test scripts run inside softplc (`softplc test`) use the declared bounds instead, as SCL does. For a script that runs on both, prefer arrays that start at 0.

- **Cycle time:** fixed, where PLCSIM's varies. Logic that counts cycles, like the ramp in `Motor`, moves at a different speed per second. Tests should give such checks a time margin (`within`).
- **IEC timers** update when called. On an S7-1500 they also update when `Q` or `ET` is read.
- **ENO** is not modelled: an overflow doesn't clear it.
- **Interrupts:** cyclic interrupts run after the program cycle that is due, not in the middle of it. Process and time-of-day interrupts are not run.
- **Retentive data, startup modes (warm or cold), and the memory card** are not modelled: every start of an instance is a cold start; only STOP and Start on a running instance keeps the values.

## In the VS Code extension

The side bar's **softplc (this machine)** section has:
- **Instances:** one per PLC, with Start, STOP, Restart, Deploy and Download (`softplc/instance.py`), OPC UA from `tiaScl.softplcPort` (4841 by default) upwards;
- **Check program;**
- **Monitor:** watch tables and trends over OPC UA; the same page reads a PLC by changing the data source URL.
- **Run all tests,** and a ▶ on each script (`tests/*.txt`, `*_test.txt`, `*.plctest`); the folder it runs is chosen in the section's first row. A failing step is marked on its line in the script.

## Files

- `softplc/`: `instance.py` (one CPU per PLC: deploy, load), `program.py` (loading), `interpreter.py`, `cpu.py`, `values.py`, `instructions/`, `extensions.py`, `scripts.py` (the test script format), `script.py` (running one), `opcua.py`, `_frontend.py` (where sclang comes from), `__main__.py`.
- `tests/test_instance.py`: instances. `tests/test_softplc.py`: 20 tests (`python -m unittest discover -s tests`).
- `examples/bridge-test`: the blocks run on PLCSIM on 2026-12-27.
- Outside this folder: `workbench/python/sclang/lad2scl.py` (LAD → SCL, part of the front end), and `workbench/python/test_softplc_link.py` (the editor's path, and the same script format as the bridge).

## Before a release

- Publish sclang (parser, ladder reader, lad2scl) as its own package, then list it in `dependencies`.
- Choose a licence.
- Decide the name.
