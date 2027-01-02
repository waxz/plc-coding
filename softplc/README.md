# PLC Proof (`softplc`): run, sanitize and profile a TIA Portal program on any machine, before it goes to TIA

**PLC Proof** is the product name; the folder, the Python package and the command line stay `softplc`.

Status: proof of concept, 2026-12-29. A project of its own inside plc-coding (`plc-coding/softplc`), kept apart so it can be released on its own. It runs [`../examples/motor`](../examples/motor/README.md) and the folder pulled from `BridgeTest1511v26`:
- `tests/motor.txt` passes 13/13 in simulated time (1.5 s simulated in 9 ms);
- it also passes 13/13 in real time over OPC UA, through the same test runner the bridge uses on PLCSIM.

**It is a first check only.** A run here shows the program as this runner understands it. The TIA compile and PLCSIM remain the checks before a real PLC.

## Setup: Windows and Ubuntu

To use it: `python3 scripts/install-softplc.py` from the repository's root installs the commands `softplc` and `scl-lsp` (the language server). To work on it, in this folder:

```
python build.py                 (Ubuntu: python3 build.py)   environment, C++ compiler, all tests
python build.py --no-tests      the environment only
python build.py --native ../examples/motor ../examples/motor/tests/motor.txt --no-tests
```

- Each system gets its own virtual environment in `build/<system>/venv`, with `asyncua` and `python-snap7`, so Windows and WSL can share a checkout. Python 3.10 or newer.
- The C++ compiler is needed only for `native`: the `CXX` variable, else `g++` or `clang++`, else Visual Studio's C++ tools. Ubuntu: `sudo apt install g++ python3-venv`.
- `--native` leaves the program in `build/<system>/`.

## Use

From this folder, with the environment's Python (`build/windows/venv/Scripts/python` or `build/linux/venv/bin/python`). `sclang` (the SCL/LAD front end) is found as an installed package, in `SCLANG_PATH`, or in plc-coding's `workbench/python`. `asyncua` is needed only for `serve`, `python-snap7` only for S7 (`--s7-port`, and `PUT`/`GET` in the interpreter).


```
python -m softplc check <folder>                     what loads, what is refused, the OB schedule, one cycle
python -m softplc test  <folder> <script.txt> ...    test scripts in simulated time: fast and repeatable
python -m softplc serve <folder> [--port 4840]       real time; tags over OPC UA, named as on PLCSIM
                        [--control]                  "stop" / "start" on stdin (STOP keeps values)
                        [--s7-port 102]              S7 communication as well: see below
python -m softplc native <folder> [script.txt ...]   compiled to C++ and run: see below
                        [--cycles N] [--keep-cpp FILE]
python -m softplc profile <folder> [script.txt ...]  where the cycle goes: blocks, lines, variables, TCP
                        [--cycles 200] [--json]
python -m softplc scl   <block.xml>                  a LAD block as the SCL that runs
```

`check`, `test` and `serve` take `--sanitize` and `--cpu`: see below.

The folder can be:
- the editor's layout (`tia-project.json` + `tia-source/<PLC>/`);
- plcc's legacy layout;
- any folder of `.scl`, `.db`, `.udt` and `.xml` files.

`check`, `test` and `serve` first compile offline with sclang's checker (types, members, tags, addresses); with an error, nothing runs.

One folder is one project. A block or data type declared in two source files is refused, naming both.

`serve` publishes every DB member and tag with the names an S7-1500 uses: the Siemens namespace URI, NodeIds such as `"Cmd"."start"`. The bridge's OPC UA client, the web monitor and the test scripts reach it as they reach PLCSIM.

## S7 communication

`serve --s7-port 102` (or `"s7_port"` in `softplc.json`) answers S7 clients (PUT/GET: an HMI, snap7, another PLC's partner test) beside OPC UA.

- I, Q, M and the **non-optimized, numbered** data blocks, in S7's standard layout. Optimized blocks have no addresses, as on a CPU; they are named at start.
- Off by default, and bound to `--host` (127.0.0.1). **S7 has no authentication:** whoever reaches the port can write.
- A CPU's port is 102. On Ubuntu a port below 1024 needs root; on Windows TIA Portal or PLCSIM may hold it. Use another, such as 1102, if the client allows.
- Tested with the `python-snap7` client only.

## CPU types: how long it takes on a real CPU

`--cpu 1511` (or `"cpu"` in `softplc.json`) counts the operations of each cycle and charges the CPU's typical times. The simulated clock moves on by that time when it is longer than the cycle time, a cycle over `--max-cycle` ms (150, TIA Portal's default) puts the CPU in STOP, and data blocks that don't fit the data work memory are refused.

| `--cpu` | Article | Bit / word / integer / real, ns | Data work memory |
|---|---|---|---|
| `1511` | 6ES7511-1AL03 | 6 / 7 / 9 / 37 | 1.5 MB |
| `1511-AK` | 6ES7511-1AK0x | 60 / 72 / 96 / 384 | 1 MB |
| `1513` | 6ES7513-1AM03 | 25 / 32 / 42 / 170 | 2.5 MB |
| `1515` | 6ES7515-2AM0x | 30 / 36 / 48 / 192 | 3 MB |
| `1516` | 6ES7516-3AN02 | 10 / 12 / 16 / 64 | 5 MB |
| `1518` | 6ES7518-4AX00 | 1 / 2 / 2 / 6 | 20 MB |

The times are the "typ." values of Siemens' data sheets and manuals. **The result is a lower bound, not a measurement:** Siemens gives no times for block calls, array indexing or system instructions, so they cost nothing here beyond the values they move. Measure on the real CPU before relying on a cycle time.

The interpreter is often slower than the CPU it stands for (about 4.5 µs per loop pass on the PC it was measured on). `serve` says so once when it can't keep the cycle.

## Native: the program as C++

`python -m softplc native <folder> [script.txt ...]` translates the program and its test scripts to one C++20 file, compiles it and runs it, for long or heavy tests.

- `serve --backend cpp` runs the simulation this way: the program is compiled into a library (kept in `~/.cache/softplc`), which runs the cycles, and OPC UA and S7 work as with Python. Values cross between the two after every cycle, so the gain is in the program's own work.
- In VS Code: **Verify → Backend** switches the simulations and the test runs between Python and C++ (`tiaScl.softplcBackend`). The check, the profile, Verify and the assistant's test runs stay on Python.
- Of the sanitizer's checks, only those that stop the CPU (array index, integer division by zero, endless loop), each with its block and line. No profiler and no `--cpu`.
- It covers most of what the interpreter runs, the SCL instructions, strings, `Serialize`, TCP and FCs with `Variant` or `Array[*]` parameters included. A `WString` holds only characters that fit in a byte there. Refused by name, so use `test` for them: a `Variant` in an FB, `Array[*]` in an FB, tags of a data type, extensions, `--cpu` and the profiler. A simulation with `--backend cpp` says why it can't and runs on Python.
- `tests/test_cpp.py` compares it with the interpreter step by step on the examples.
- `--cycles N` times cycles. The compiler may remove most of a small program's work, so a very small time says little.

## Transfer areas between PLCs

As PROFINET IO exchanges them, one simulated PLC's outputs (or marks) are another's inputs. `softplc-io.json` in the project folder:

```json
{"transfers": [{"from": "north %Q100", "to": "south %I100", "bytes": 8},
               {"from": "south %Q100", "to": "north %I100", "bytes": 8}]}
```

```
python -m softplc serve north --io softplc-io.json --plc north
python -m softplc serve south --io softplc-io.json --plc south --port 4841
```

- From `%Q` or `%M`, to `%I` or `%M`. Exchanged once a cycle, through files in `.softplc/io/`, on one machine.
- A partner in STOP sends zeros. A partner that is not running gives zeros and is said.
- It is not PROFINET: no network, no device names, no update time, and no diagnostics OBs. It works with both backends, not with test scripts.

## Status

With `--control`, a running CPU says its status every two seconds (`STATUS {...}`): the program's cycle time on this PC (and on the CPU type), data block bytes, how far the tags reach into I, Q and M, the source size, and the process's memory.

## The sanitizer: runtime errors a CPU does not explain

Like `-fsanitize` of g++: the program runs as always, and each error is reported once, with its block, line, values, callers and how often it happened.

```
Main.scl:5:1: warning: "D".u is a USInt (0..255): 300 does not fit [overflow; cycle 0, 10 times]
```

| Kind | Reports |
|---|---|
| `index` | an array index outside its bounds, with the variable that held it (stops the run); not in a block that asks for the error itself with `GET_ERROR` or `GET_ERR_ID` |
| `division` | division by zero (an integer one stops the run); NaN or infinity stored in a Real |
| `overflow` | a number that doesn't fit its variable, or the type it is computed in (`Int * Int` into a DInt) |
| `conversion` | `DINT_TO_INT` and the like of a value the target can't hold |
| `string` | text cut off by a `String[n]` |
| `unset` | a temporary read, or an FC's output or result returned, before anything in that call wrote it |
| `buffer` | `TSEND` or `Serialize` beyond the array |

- With `--sanitize`, any report makes `check` and `test` fail. In VS Code it is always on for them, and reports go to Problems without failing a test.
- It sees only what runs: use test scripts that reach the limits. The language server warns beforehand about indices it can work out.
- Byte, Word, DWord and LWord are bits, so cutting them isn't reported.
- Structs and arrays among temporaries aren't followed by `unset`.
- For a LAD block, the line is that of its SCL form (`softplc scl`).

## The profiler: where the cycle goes

`python -m softplc profile` runs a number of cycles or a test script, and shows:
- **blocks:** calls, own time, time with the blocks they call;
- **lines:** own time and how often each ran (VS Code draws this as a heat map);
- **variables:** reads, writes and values moved, so a copied array counts with its size;
- **TCP connections:** bytes, sends, receives, the longest gap, most bytes waiting, errors.

**Counts are exact. Times are this PC's**, and an instruction's cost here is not its cost on a CPU: use the shares to find the bottleneck, not to predict a cycle time. For milliseconds, a baseline has to be measured on a real CPU; `--json` gives `perCallMs` per block to compare with it.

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
  - startup: OB100, `Startup`;
  - cyclic interrupts: `Cyclic interrupt` every 100 ms, as TIA Portal makes it, and OB30–38 with S7's default periods.

  `softplc.json` can set any OB.
- **Time:** a simulated clock that advances by the cycle time, 10 ms by default. In `serve`, the wall clock.
- **Faults** put the CPU in STOP with the reason, as on a CPU without an error OB: division by zero, an index out of range, a loop that never ends, calls nested too deep. Each fault is a report too, with or without the sanitizer: block, file, line, and the calls that led there (the C++ program says block and line).
- **Refusals:** an instruction, data type or LAD part the runner doesn't model stops the run and names it. Nothing is guessed. Today that includes Modbus RTU, `REF` of a tag, `DATE_AND_TIME`, an `LT#`, `LTOD#` or `LDT#` literal with less than a millisecond, STL blocks, and SCL that the parser skipped.

## SCL: grammar, reserved words, instructions

[LANGUAGE.md](LANGUAGE.md) shows, row by row, what the offline check and the two compilers take. Made by
`python language_report.py`. In short:

- **Grammar:** statements, expressions, literals and declarations run in both backends. Missing: long times below a
  millisecond.
- **References:** `REF_TO`, `REF()`, `^` and `NULL` run in both. `^` on NULL stops the CPU. The C++ backend refuses a data
  type that refers to itself, and a program that keeps references in an instance, a data block or an output while it also
  takes one of a temporary variable or a parameter. Inputs and temporaries of an FC, `REF()` of
  data block members and elements, and reading and writing through `^` gave the same values in PLCSIM Advanced (TIA V21,
  CPU 1511-1 PN). SoftPLC runs more than TIA takes: assigning `NULL` and comparing two references are errors of the check.
- **Against STruC++:** the last section there holds its feature list, the baseline, against this one.
- **Reserved words:** a variable whose name TIA V21 was seen to refuse is named as a problem of the program:
  [docs/reserved-words.md](../docs/reserved-words.md).
- **Built-in instructions:** see the next section and [COVERAGE.md](COVERAGE.md).
- **TIA Portal is the only proof.** It compiled the instruction rows marked in COVERAGE.md's PLCSIM column. The rows of the basic grammar were not compiled by TIA.

## SCL instructions

[COVERAGE.md](COVERAGE.md) lists each one with what runs in which backend; `python coverage_report.py` makes it by running them. Its **PLCSIM** column says which ones a CPU gave the same value for. In short, the same in both unless said:

| Group | Supported |
|---|---|
| Bit logic, edges | `AND` `&` `OR` `XOR` `NOT`, `R_TRIG`, `F_TRIG` |
| Timers, counters | `TON` `TOF` `TP` `TONR`, `RESET_TIMER`, `PRESET_TIMER`, `CTU` `CTD` `CTUD` |
| Compare, math | the operators, `ABS` `MIN` `MAX` `LIMIT` `SQR` `SQRT` `EXP` `LN` `SIN` `COS` `TAN` `ASIN` `ACOS` `ATAN` `FRAC` |
| Move, arrays | `MOVE_BLK` `UMOVE_BLK` `FILL_BLK` `UFILL_BLK` `SWAP` `Serialize` `Deserialize` `LOWER_BOUND` `UPPER_BOUND` `CountOfElements` `MOVE_BLK_VARIANT`, `ReadFromArrayDB` `WriteToArrayDB` `ReadFromArrayDBL` `WriteToArrayDBL` |
| Convert, select | `X_TO_Y`, `STRING_TO_INT` and the like (`S_CONV` in TIA's list) `STRG_VAL` `VAL_STRG`, `ATH` `HTA`, `ROUND` (a half goes to the even number) `TRUNC` `CEIL` `FLOOR` `NORM_X` `SCALE_X` `DECO` `ENCO` `SEL` `MUX` `DEMUX` |
| Strings | `LEN` `LEFT` `RIGHT` `MID` `FIND` `CONCAT` `INSERT` `DELETE` `REPLACE`, `Chars_TO_Strg`, `Strg_TO_Chars` |
| Words | `SHL` `SHR` `ROL` `ROR`, slices `.%X0` `.%B0` `.%W0` `.%D0` |
| Mapped data | `AT` overlays, `%DB1.DBX0.0` `.DBB0` `.DBW0` `.DBD0`, `PEEK` `PEEK_BOOL` `PEEK_WORD` `PEEK_DWORD` `PEEK_LWORD`, `POKE` `POKE_BOOL` `POKE_BLK` |
| Program control | `IF` `CASE` `FOR` `WHILE` `REPEAT` `EXIT` `CONTINUE` `GOTO` `RETURN` `REGION`, `STP`, `WAIT`, `INIT_RD`, `GET_ERROR`, `GET_ERR_ID` |
| Communication | `TCON` `TSEND` `TRCV` `TDISCON` `TSEND_C` `TRCV_C` `TUSEND` `TURCV` (UDP) `PUT` `GET` `MB_SERVER` `MB_CLIENT` |
| Clocks | `RD_SYS_T` `RD_LOC_T` `WR_SYS_T` `WR_LOC_T` `T_ADD` `T_SUB` `T_DIFF` `CONCAT_DATE_TOD` (`T_COMBINE` in TIA's list) `SET_TIMEZONE` `RUNTIME`; `T_CONV` by its data types, `TIME_TO_DINT` |
| Addresses in SCL | `%I` `%Q` `%M` (`%M0.0` `%MB0` `%MW0` `%MD0` `%ML0`) |

Not modelled: the extended instructions that need hardware (process image updates, data records, PWM, alarms, diagnostics, recipes, data logs, files). `SR`, `RS`, `IN_RANGE`, `OUT_RANGE`, `OK` and `NOT_OK` are left out: we know them as LAD and FBD boxes, not as SCL instructions (not confirmed in the SCL reference).

[COVERAGE.md](COVERAGE.md) ranks what is missing: P1 common and needing no hardware (none left), P2 less common (none left), P3 needs hardware. `RE_TRIGR` restarts the cycle monitoring of a `--cpu` run; the C++ program has none.

## Strings and the clock

- `STRG_VAL`, `VAL_STRG`, `S_CONV` follow the TIA help for V20 as far as it could be read. On an S7-1500 (V21) one value of each was compared: `VAL_STRG` leaves `P` as it is. Without ENO, a text that is no number reads 0, and a number that doesn't fit its field is written as blanks or not at all.
- `S_CONV` of a number to a String is refused: its format isn't certain enough. `VAL_STRG` says the format exactly.
- `WR_SYS_T` / `WR_LOC_T` set softplc's clock, not the machine's.

## Array data blocks, local errors, time zone, UDP

These follow Siemens' online help, read on 2027-01-01. COVERAGE.md's PLCSIM column says which a CPU has confirmed: not the `DBL` ones, `SET_TIMEZONE` and UDP, nor `INIT_RD` with `REQ`. `tests/test_extended.py` runs them in both backends.

- **`ReadFromArrayDB`, `WriteToArrayDB`:** on a data block that is an `ARRAY[..] of` one type; `"DB".THIS[i]` works too. The result is 16#8282 for an index outside the limits, 16#80B4 for another data type. The `DBL` ones start on an edge of `REQ` and are done a call later; softplc has no load memory of its own, so they use the data block's values.
- **`GET_ERROR`, `GET_ERR_ID`:** a block that holds one of them handles its own errors: an index outside the limits doesn't stop the CPU, and the block goes on.
- **`INIT_RD`:** sets every data block to its start values and clears `%M`, in a startup OB only; elsewhere it gives 16#80B5. Without `REQ` it gives 0, as a CPU did.
- **`WAIT`:** takes time in a run with a CPU type (`--cpu`) only.
- **`SET_TIMEZONE`:** changes softplc's local time until the simulation is started anew, not the machine's. Without it, local time is the machine's.
- **`TUSEND`, `TURCV`:** over a `TCON` of connection type 16#13. `TSEND`, `TRCV`, `TSEND_C`, `TRCV_C` and Modbus refuse UDP.

## Mapped data: AT, absolute addresses, PEEK and POKE

A variable's bytes in S7's standard layout (`softplc/memory.py`), big-endian, the same in both backends.

- As in TIA Portal, they need standard access: `{ S7_Optimized_Access := 'FALSE' }` on the block that declares the overlay or holds the data. An optimized block is refused by name.
- `PEEK`/`POKE` areas: 16#81 %I, 16#82 %Q, 16#83 %M, 16#84 a data block, found by its number (`tia-project.json`, or `softplc.json` `numbers`).
- `POKE` takes its width from the data type of `VALUE`; a number without a type is refused.
- Padding bytes and the unused part of a `String` hold nothing: they read 0, and what is written there is lost. A CPU keeps them.
- A byte outside the block or area puts the CPU in STOP.
- Each access converts the variable to bytes and back, so a large block reached in a long loop is slow here.
- Not yet compared with a CPU.

## Communication and serialization

- **TCP:** `TCON`, `TSEND`, `TRCV` (ad hoc or fixed length) and `TDISCON` run on real sockets of this machine, with `TCON_IP_v4`. A program that uses them makes the CPU follow the wall clock, so a partner on the network sees real cycle times. Where nobody listens, an active TCON ends with the error 16#80C5, and the program has to start it again; a partner that closes gives 16#80C5 too. Both as a CPU 1511-1 PN in PLCSIM Advanced did. That CPU closed its own connections with a reset, which softplc does as a normal close.
- **`TSEND_C` / `TRCV_C`:** the connection of `CONNECT` is open while `CONT` is TRUE and closed when it is not; the two share it when their `TCON_IP_v4` has the same `ID`. STATUS: 7000 closed, 7001 opening, 7002 waiting for data, 7004 open and idle. After an error the connection is closed and opened again at the next call with `CONT`. The STATUS sequence hasn't been compared with a CPU.
- **`PUT` / `GET`:** see below.
- **`Serialize` / `Deserialize`:** S7's standard memory layout (`softplc/layout.py`): Bools packed, 16-bit and longer types on even bytes, structs and arrays padded to even, `String[n]` with its two length bytes. The layout agrees with a hand-written one (the TcpFrame demo telegram). A CPU's own output hasn't been compared yet.
- **`Variant` parameters** pass the caller's variable by reference. The C++ backend translates such an FC once for each data type it is given.
- **`softplc.json` `sources`:** blocks from other folders, a library for example: `{"sources": ["../../library/tcpframe"]}`.

First user: the TcpFrame library (`workbench/library/tcpframe`), run against `workbench/python/tcpframe.py`.

## PUT and GET

In TIA Portal the `ID` belongs to an S7 connection of the hardware configuration, which the program's sources don't hold. Say in `softplc.json` where each leads: another CPU, PLCSIM through a gateway, or a second softplc started with `serve --s7-port`.

```json
{"s7_connections": {"16#100": "192.168.0.2", "16#101": {"host": "127.0.0.1", "port": 1102, "rack": 0, "slot": 1}}}
```

```scl
#get(REQ := #start, ID := W#16#100, ADDR_1 := P#DB10.DBX0.0 BYTE 8, RD_1 := "Data".received);
#put(REQ := #start, ID := W#16#100, ADDR_1 := P#M20.0 WORD 2, SD_1 := "Data".command);
```

- `ADDR_i` is a `P#` pointer into I, Q, M or a data block of the partner: `BOOL` (one bit), `BYTE`, `CHAR`, `WORD`, `INT`, `DWORD`, `DINT`, `REAL`. `SD_i` / `RD_i` is a variable or a `P#` pointer of this program, of the same number of bytes. A CPU needs standard access for the data blocks behind them. softplc checks that for a `P#` pointer into its own data block and for the blocks a partner softplc serves, but not for a variable given as `SD_i` / `RD_i`.
- A job starts on a rising edge of `REQ` and runs in a thread beside the cycle; `DONE` / `NDR` / `ERROR` is TRUE for one call after it ended. The CPU follows the wall clock.
- STATUS with `ERROR`: 1 no connection, 4 pointer and variable don't fit, 8 the partner refused the access. These follow TIA's numbers but the cases haven't been compared with a CPU.
- The interpreter uses `python-snap7`; the C++ program has its own small S7 client. Both are tested against snap7's server, not against a CPU.
- A CPU answers only with "Permit access with PUT/GET" enabled in its protection settings.

## Modbus TCP

`MB_SERVER` and `MB_CLIENT` run on this machine's sockets, with a `TCON_IP_v4`, in both backends.

- **`MB_SERVER`**, one request each call: coils (functions 1, 5, 15) are %Q0.0..%Q1023.7, discrete inputs (2) %I, input registers (4) %IW0..%IW1022, holding registers (3, 6, 16) the words of `MB_HOLD_REG`. `NDR`: a client wrote; `DR`: a client read. One client at a time. `LocalPort` of the `TCON_IP_v4` is the port (502 needs root on Ubuntu).
- **`MB_CLIENT`**: while `REQ` is TRUE and no job runs, one starts. `MB_DATA_ADDR` 1.. coils, 10001.. discrete inputs, 30001.. input registers, 40001.. or 400001.. holding registers; `MB_MODE` 0 reads, 1 writes, 2 writes with function 15 or 16. Unit ID 1.
- STATUS, as a CPU 1511-1 PN in PLCSIM Advanced gave it: 16#8381, 16#8383 and 16#8382 for the Modbus exceptions 1, 2 and 3, 16#8384 for any other and for a wrong coil value, 16#80C5 when the partner refuses or has closed.
- STATUS, not compared with a CPU: 16#80C8 no connection within 10 s or no answer within 2 s, 16#8188 / 8189 / 818A a bad mode, address or length. `MB_HOLD_REG` isn't checked for standard access.

## Verified from outside

`python verify.py` serves PLC programs and watches and drives them with Python's protocol libraries: asyncua and snap7 read each instruction's result, by name and by the byte, and pymodbus, snap7's server and plain sockets are the partners of the communication instructions ([verify/Comm.scl](verify/Comm.scl)). Both backends; the result is [VERIFICATION.md](VERIFICATION.md). `build.py` runs it as a test.

**Against a CPU:** [examples/instructions](../examples/instructions/README.md) is the same program as a TIA project. With it on PLCSIM or a spare PLC, `python verify.py --against opc.tcp://<address>:4840` compares each value; it only reads. With `--record`, and when the program's steps ran once only, it notes the rows that are right in `plcsim.json`, and `python coverage_report.py` fills the PLCSIM column from it. A row that is changed later says "changed since".

**Communication against a CPU:** `python partner.py --against opc.tcp://<address>:4840` makes this PC the partner of [examples/communication](../examples/communication/README.md): sockets, snap7 and pymodbus. Without `--against` it does the same with softplc, in both backends.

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

- **Cycle time:** fixed (or modelled with `--cpu`), where PLCSIM's varies. Logic that counts cycles, like the ramp in `Motor`, moves at a different speed per second. Tests should give such checks a time margin (`within`).
- **IEC timers** update when called. On an S7-1500 they also update when `Q` or `ET` is read.
- **ENO** is not modelled: an overflow doesn't clear it.
- **Interrupts:** cyclic interrupts run after the program cycle that is due, not in the middle of it. Process and time-of-day interrupts are not run.
- **Retentive data, startup modes (warm or cold), and the memory card** are not modelled: every start of an instance is a cold start; only STOP and Start on a running instance keeps the values.

## In the VS Code extension

The side bar's **softplc (this machine)** section has:
- **Instances:** one per PLC, with Start, STOP, Restart, Deploy and Download (`softplc/instance.py`), OPC UA from `tiaScl.softplcPort` (4841 by default) upwards;
- **Check program;**
- **Monitor:** watch tables and trends over OPC UA; each PLC has its own page, which reads the PLC itself after switching from Simulation to Bridge.
- **Profile:** the heat map;
- **Run all tests,** and a ▶ on each script (`tests/*.txt`, `*_test.txt`, `*.plctest`); the folder it runs is chosen in the section's first row. A failing step is marked on its line in the script.

## Files

- `softplc/`: `instance.py` (one CPU per PLC: deploy, load), `program.py` (loading), `interpreter.py`, `cpu.py`, `values.py`, `memory.py` (AT, absolute addresses, PEEK/POKE), `timing.py` (CPU types), `exchange.py` (transfer areas), `status.py`, `s7.py`, `cpp.py`, `cpp_runtime.hpp`, `cpp_comm.hpp` and `native.py` (the C++ backend), `instructions/`, `extensions.py`, `scripts.py` (the test script format), `script.py` (running one), `opcua.py`, `sanitizer.py`, `profiler.py`, `areas.py` (tags of a PLC data type), `_frontend.py` (where sclang comes from), `__main__.py`.
- `build.py`: environment, tests and native programs, on Windows and Ubuntu.
- `tests/test_s7_and_cpu.py`, `tests/test_cpp.py`, `tests/test_memory.py`: S7, CPU types, the C++ backend, mapped data.
- `coverage_report.py`: writes `COVERAGE.md`.
- `tests/test_extended.py`: array data blocks, local errors, `ATH`, `HTA`, the time zone and UDP, in both backends.
- `tests/test_partner.py`: `partner.py` with softplc, in both backends.
- `tests/test_instance.py`: instances. `tests/test_softplc.py`: 20 tests (`python -m unittest discover -s tests`).
- `tests/test_examples.py`: every folder in `../examples` compiles, runs and passes its own scripts.
- `tests/test_real_programs.py`: what programs pulled from real projects use. `tests/test_sanitizer.py`: each error is caught, correct programs stay silent.
- `../examples/motor`: the blocks run on PLCSIM on 2026-12-27.
- Outside this folder: `workbench/python/sclang/lad2scl.py` (LAD → SCL, part of the front end), and `workbench/python/test_softplc_link.py` (the editor's path, and the same script format as the bridge).

## Before a release

- `scripts/build-softplc.py` packs sclang (parser, ladder reader, lad2scl, language server) into softplc's wheel. To publish on PyPI, make sclang a package of its own and list it in `dependencies`.
- Choose a licence.
- Decide the name.
