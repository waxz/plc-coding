# softplc: SCL coverage

Made by `python coverage_report.py` on 2027-01-01; don't edit by hand.

Each row is a small program run in the interpreter (Python) and compiled (C++).
**yes** means it ran, the value in the last column (where one is given) came out, and C++ gave the same values as Python.
**PLCSIM**: yes means TIA Portal V21 compiled the row's program and a CPU 1511-1 PN in PLCSIM Advanced gave the same value (measured 2027-01-01, `verify.py --against`). Empty means it was **not** compared with a CPU: the expected value is then our reading of Siemens' documentation.

## Summary

| Group | Python | C++ | PLCSIM | Rows |
|---|---|---|---|---|
| Bit logic and edges | 2 | 2 | 2 | 2 |
| Timers | 6 | 6 | 6 | 6 |
| Counters | 3 | 3 | 3 | 3 |
| Comparison | 1 | 1 | 1 | 1 |
| Math | 17 | 17 | 17 | 17 |
| Move and arrays | 18 | 18 | 16 | 18 |
| Mapped data | 13 | 13 | 9 | 13 |
| Conversion and selection | 13 | 13 | 13 | 13 |
| Strings | 10 | 10 | 10 | 10 |
| Words | 4 | 4 | 4 | 4 |
| Program control | 13 | 13 | 12 | 13 |
| Communication | 10 | 10 | 0 | 10 |
| Date and time | 8 | 8 | 5 | 8 |
| Extended: hardware, files, diagnostics | 0 | 0 | 0 | 21 |
| **All** | **118** | **118** | **98** | **139** |

## Runs here, not compared with a CPU

| Why | Rows |
|---|---|
| it would change the CPU: its clock, its time zone or its load memory | `ReadFromArrayDBL`, `WriteToArrayDBL`, `WR_SYS_T`, `WR_LOC_T`, `SET_TIMEZONE` |
| not in the PLC program yet: it could be | `"DB".%DBX .%DBB .%DBW .%DBD` |
| the program reaches a data block by its number, which TIA gives | `%DB1.DBW0 (by block number)`, `POKE`, `POKE_BLK` |
| no value to compare | `STP` |
| needs a partner | `TCON, TDISCON`, `TSEND, TRCV`, `TSEND_C`, `TRCV_C`, `PUT`, `GET`, `MB_CLIENT`, `MB_SERVER`, `TUSEND`, `TURCV` |

## Missing, by priority

P1: common in programs, needs no hardware. P2: less common. P3: needs hardware.

| Priority | Missing |
|---|---|
| P1 | none |
| P2 | none |
| P3 | `UPDAT_PI`, `UPDAT_PO`, `RDREC`, `WRREC`, `GETIO`, `SETIO`, `RALRM`, `RD_DPAR`, `ATTACH`, `DETACH`, `QRY_CINT`, `SRT_DINT`, `CREATE_DB`, `DELETE_DB`, `DataLogCreate`, `DataLogWrite`, `GEN_DIAG`, `GET_DIAG`, `DeviceStates`, `ModuleStates`, `LED` |

## Bit logic and edges

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `AND, &, OR, XOR, NOT` | yes | yes | yes |  | q = True |  |
| `R_TRIG, F_TRIG` | yes | yes | yes |  | up = 1, down = 1 |  |
| `SR, RS` | n/a | n/a | | | | LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference) |

## Timers

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `TON` | yes | yes | yes |  | q = True |  |
| `TOF` | yes | yes | yes |  | q = True |  |
| `TP` | yes | yes | yes |  | q = True |  |
| `TONR` | yes | yes | yes |  | q = True |  |
| `RESET_TIMER` | yes | yes | yes |  | e = 0 |  |
| `PRESET_TIMER` | yes | yes | yes |  | e = 2000 |  |

## Counters

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `CTU` | yes | yes | yes |  | n = 1 |  |
| `CTD` | yes | yes | yes |  | n = 7 |  |
| `CTUD` | yes | yes | yes |  | n = 1 |  |

## Comparison

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `=, <>, <, <=, >, >=` | yes | yes | yes |  | q = True |  |
| `IN_RANGE` | n/a | n/a | | | | LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference) |
| `OUT_RANGE` | n/a | n/a | | | | LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference) |
| `OK` | n/a | n/a | | | | LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference) |
| `NOT_OK` | n/a | n/a | | | | LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference) |

## Math

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `+, -, *, /, MOD, **` | yes | yes | yes |  | n = 2, r = 8.0 |  |
| `ABS` | yes | yes | yes |  | v = 3 |  |
| `MIN` | yes | yes | yes |  | v = 2 |  |
| `MAX` | yes | yes | yes |  | v = 4 |  |
| `LIMIT` | yes | yes | yes |  | v = 5 |  |
| `SQR` | yes | yes | yes |  | v = 9.0 |  |
| `SQRT` | yes | yes | yes |  | v = 3.0 |  |
| `EXP` | yes | yes | yes |  | v = 1.0 |  |
| `LN` | yes | yes | yes |  | v = 0.0 |  |
| `SIN` | yes | yes | yes |  | v = 0.0 |  |
| `COS` | yes | yes | yes |  | v = 1.0 |  |
| `TAN` | yes | yes | yes |  | v = 0.0 |  |
| `ASIN` | yes | yes | yes |  | v = 0.0 |  |
| `ACOS` | yes | yes | yes |  | v = 0.0 |  |
| `ATAN` | yes | yes | yes |  | v = 0.0 |  |
| `FRAC` | yes | yes | yes |  | v = 0.5 |  |
| `NEG` | yes | yes | yes |  | n = -3 | written as unary minus in SCL |

## Move and arrays

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `:=, +=, -=, *=, /=` | yes | yes | yes |  | n = 3 |  |
| `MOVE_BLK` | yes | yes | yes |  | n = 5 |  |
| `UMOVE_BLK` | yes | yes | yes |  | n = 5 |  |
| `FILL_BLK` | yes | yes | yes |  | n = 4 |  |
| `UFILL_BLK` | yes | yes | yes |  | n = 4 |  |
| `MOVE_BLK_VARIANT` | yes | yes | yes |  | n = 7 |  |
| `Start values of arrays` | yes | yes | yes |  | n = 7 |  |
| `SWAP` | yes | yes | yes |  | w = 13330 |  |
| `Serialize` | yes | yes | yes |  | n = 4 |  |
| `Deserialize` | yes | yes | yes |  | n = 9 |  |
| `LOWER_BOUND, UPPER_BOUND` | yes | yes | yes |  | n = 7 |  |
| `CountOfElements` | yes | yes | yes |  | n = 4 |  |
| `Array[*] parameter of an FC` | yes | yes | yes |  | n = 6 |  |
| `Variant parameter of an FC` | yes | yes | yes |  | n = 4 |  |
| `ReadFromArrayDB` | yes | yes | yes |  | n = 0, s = -32126 | an index outside gives 16#8282 |
| `WriteToArrayDB` | yes | yes | yes |  | n = 42, s = 0 |  |
| `ReadFromArrayDBL` | yes | yes |  |  | n = 0, q = True | REQ starts it, done at the next call; load memory is the same memory here; not in the PLC program |
| `WriteToArrayDBL` | yes | yes |  |  | n = 7, q = True | REQ starts it, done at the next call; load memory is the same memory here; not in the PLC program |

## Mapped data

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `Slices .%X .%B .%W .%D` | yes | yes | yes |  | x = True, b = 3, w = 258 |  |
| `AT overlay` | yes | yes | yes |  | n = 1 | standard access only |
| `"DB".%DBX .%DBB .%DBW .%DBD` | yes | yes |  |  | w = 772, b = 2 | standard access only |
| `%DB1.DBW0 (by block number)` | yes | yes |  |  | w = 258, b = 2 | standard access only |
| `%I, %Q, %M written in SCL` | yes | yes | yes |  | w = 258, b = 2 |  |
| `PEEK` | yes | yes | yes |  | v = 18 |  |
| `PEEK_BOOL` | yes | yes | yes |  | v = True |  |
| `PEEK_WORD` | yes | yes | yes |  | v = 4660 |  |
| `PEEK_DWORD` | yes | yes | yes |  | v = 305397760 |  |
| `PEEK_LWORD` | yes | yes | yes |  | v = 1311673391471656960 |  |
| `POKE` | yes | yes |  |  | w = 48879 |  |
| `POKE_BOOL` | yes | yes | yes |  | v = 4 |  |
| `POKE_BLK` | yes | yes |  |  | w = 258 |  |

## Conversion and selection

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `X_TO_Y` | yes | yes | yes |  | d = 5, w = 65535 |  |
| `ROUND (a half to even), TRUNC, CEIL, FLOOR` | yes | yes | yes |  | n = 10232 |  |
| `NORM_X, SCALE_X` | yes | yes | yes |  | r = 50.0 |  |
| `SEL` | yes | yes | yes |  | n = 2 |  |
| `MUX` | yes | yes | yes |  | n = 20 |  |
| `DEMUX` | yes | yes | yes |  | b = 7 |  |
| `DECO` | yes | yes | yes |  | d = 8 |  |
| `ENCO` | yes | yes | yes |  | n = 3 |  |
| `STRING_TO_INT (S_CONV)` | yes | yes | yes |  | n = -42 | text to number; number to text is not modelled |
| `STRG_VAL` | yes | yes | yes |  | r = 12.5 |  |
| `VAL_STRG` | yes | yes | yes |  | s = ' +72.5', p = 1 |  |
| `ATH` | yes | yes | yes |  | w = 2595, s = 0 |  |
| `HTA` | yes | yes | yes |  | t = '0123', s = 0 |  |

## Strings

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `LEFT` | yes | yes | yes |  | s = 'he' |  |
| `RIGHT` | yes | yes | yes |  | s = 'lo' |  |
| `MID` | yes | yes | yes |  | s = 'el' |  |
| `CONCAT` | yes | yes | yes |  | s = 'abcd' |  |
| `INSERT` | yes | yes | yes |  | s = 'abcd' |  |
| `DELETE` | yes | yes | yes |  | s = 'ad' |  |
| `REPLACE` | yes | yes | yes |  | s = 'axd' |  |
| `LEN, FIND` | yes | yes | yes |  | n = 33 |  |
| `Chars_TO_Strg, Strg_TO_Chars` | yes | yes | yes |  | s = 'hi', n = 2 |  |
| `WString, WChar` | yes | yes | yes |  | s = 'abc', c = 'd', n = 3 | C++: characters that a byte holds |

## Words

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `SHL` | yes | yes | yes |  | w = 9024 |  |
| `SHR` | yes | yes | yes |  | w = 291 |  |
| `ROL` | yes | yes | yes |  | w = 9025 |  |
| `ROR` | yes | yes | yes |  | w = 16675 |  |

## Program control

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `IF, ELSIF, ELSE` | yes | yes | yes |  | n = 2 |  |
| `CASE` | yes | yes | yes |  | n = 2 |  |
| `FOR, EXIT, CONTINUE` | yes | yes | yes |  | n = 8 |  |
| `WHILE, REPEAT` | yes | yes | yes |  | n = 6 |  |
| `GOTO, labels` | yes | yes | yes |  | n = 4 |  |
| `RETURN, REGION, comments` | yes | yes | yes |  | n = 1 |  |
| `Calls of FCs and FBs` | yes | yes | yes |  | n = 8 |  |
| `STP` | yes | yes |  |  |  | the CPU goes to STOP |
| `RE_TRIGR` | yes | yes | yes |  | n = 1 | counts only with a CPU type; C++ has no cycle monitoring |
| `WAIT` | yes | yes | yes |  | n = 1 | takes time only with a CPU type |
| `GET_ERROR` | yes | yes | yes |  | n = 9507 | the block goes on after a write outside an array |
| `GET_ERR_ID` | yes | yes | yes |  | v = 0, n = 9506 | a read outside an array gives 0, and the block goes on |
| `INIT_RD` | yes | yes | yes |  | s = 0 | without REQ; with it, 16#80B5 outside a startup OB and in one: tests/test_extended.py |

## Communication

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `TCON, TDISCON` | yes | yes |  |  |  | exchange with a loopback partner: tests/test_cpp.py |
| `TSEND, TRCV` | yes | yes |  |  |  | the same |
| `TSEND_C` | yes | yes |  |  |  | exchange with a loopback partner: tests/test_compact_putget.py |
| `TRCV_C` | yes | yes |  |  |  | exchange with a loopback partner: tests/test_compact_putget.py |
| `PUT` | yes | yes |  |  |  | against snap7's S7 server: tests/test_compact_putget.py |
| `GET` | yes | yes |  |  |  | against snap7's S7 server: tests/test_compact_putget.py |
| `MB_CLIENT` | yes | yes |  |  |  | against pymodbus: verify.py |
| `MB_SERVER` | yes | yes |  |  |  | against pymodbus: verify.py |
| `TUSEND` | yes | yes |  |  |  | datagrams from and to a loopback partner: tests/test_extended.py |
| `TURCV` | yes | yes |  |  |  | datagrams from and to a loopback partner: tests/test_extended.py |

## Date and time

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `RD_SYS_T, RD_LOC_T, DTL` | yes | yes | yes |  | q = True | a clock: the time is not compared; the status and a sensible year are checked |
| `T_ADD, T_SUB, T_DIFF` | yes | yes | yes |  | t = 3000 |  |
| `RUNTIME` | yes | yes | yes |  | q = True | a clock: checked to be not negative |
| `CONCAT_DATE_TOD (T_COMBINE), T_DIFF of two DTL` | yes | yes | yes |  | ms = 90000, y = 1990 |  |
| `WR_SYS_T` | yes | yes |  |  | y = 1990 | sets softplc's clock only; not in the PLC program |
| `WR_LOC_T` | yes | yes |  |  | y = 1990 | sets softplc's clock only; not in the PLC program |
| `T_CONV (TIME_TO_DINT, DINT_TO_TIME)` | yes | yes | yes |  | d = 1000, t = 5 | SCL writes T_CONV by the data types |
| `SET_TIMEZONE` | yes | yes |  |  | m = 5400000 | sets softplc's time zone only; the two clocks are not compared; not in the PLC program |

## Extended: hardware, files, diagnostics

| Instruction or feature | Python | C++ | PLCSIM | Priority | Checked value | Note |
|---|---|---|---|---|---|---|
| `UPDAT_PI` | no | no |  | P3 |  | UPDAT_PI (line 52): not a variable, block or instruction the runner knows |
| `UPDAT_PO` | no | no |  | P3 |  | UPDAT_PO (line 52): not a variable, block or instruction the runner knows |
| `RDREC` | no | no |  | P3 |  | RDREC (line 55) |
| `WRREC` | no | no |  | P3 |  | WRREC (line 55) |
| `GETIO` | no | no |  | P3 |  | GETIO (line 52): not a variable, block or instruction the runner knows |
| `SETIO` | no | no |  | P3 |  | SETIO (line 52): not a variable, block or instruction the runner knows |
| `RALRM` | no | no |  | P3 |  | RALRM (line 55) |
| `RD_DPAR` | no | no |  | P3 |  | RD_DPAR (line 52): not a variable, block or instruction the runner knows |
| `ATTACH` | no | no |  | P3 |  | ATTACH (line 52): not a variable, block or instruction the runner knows |
| `DETACH` | no | no |  | P3 |  | DETACH (line 52): not a variable, block or instruction the runner knows |
| `QRY_CINT` | no | no |  | P3 |  | QRY_CINT (line 52): not a variable, block or instruction the runner knows |
| `SRT_DINT` | no | no |  | P3 |  | SRT_DINT (line 52): not a variable, block or instruction the runner knows |
| `CREATE_DB` | no | no |  | P3 |  | CREATE_DB (line 52): not a variable, block or instruction the runner knows |
| `DELETE_DB` | no | no |  | P3 |  | DELETE_DB (line 52): not a variable, block or instruction the runner knows |
| `DataLogCreate` | no | no |  | P3 |  | DataLogCreate (line 52): not a variable, block or instruction the runner knows |
| `DataLogWrite` | no | no |  | P3 |  | DataLogWrite (line 52): not a variable, block or instruction the runner knows |
| `GEN_DIAG` | no | no |  | P3 |  | GEN_DIAG (line 52): not a variable, block or instruction the runner knows |
| `GET_DIAG` | no | no |  | P3 |  | GET_DIAG (line 52): not a variable, block or instruction the runner knows |
| `DeviceStates` | no | no |  | P3 |  | DeviceStates (line 52): not a variable, block or instruction the runner knows |
| `ModuleStates` | no | no |  | P3 |  | ModuleStates (line 52): not a variable, block or instruction the runner knows |
| `LED` | no | no |  | P3 |  | LED (line 52): not a variable, block or instruction the runner knows |
