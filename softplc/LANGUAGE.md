# SCL: grammar, reserved words and instructions

Made by `python language_report.py` on 2027-01-01; don't edit by hand.

Two things read SCL here, and they are not the same: the **offline check** (the language server, and the check before a push) and the **SoftPLC compilers** (Python and C++). TIA Portal is a third, and the only proof: what of the instructions it compiled, and a CPU gave the same value for, is the PLCSIM column of [COVERAGE.md](COVERAGE.md). **The rows of the basic grammar were not compiled by TIA.**

- **Offline check**: `ok` means it reports nothing. An `error` or `warning` on a row that SoftPLC runs is likely a mistake of the check.
- **SoftPLC**: `yes` means it ran, gave the expected value, and C++ agreed with Python.
- **Reserved words** as variable names: [docs/reserved-words.md](../docs/reserved-words.md), measured in TIA. The offline check reports them as errors. SoftPLC names them as a problem of the program, and runs it.

| Part | Rows | Check: ok | Python | C++ |
|---|---|---|---|---|
| Basic grammar | 53 | 53 | 52 | 52 |
| Built-in instructions and features | 139 | 139 | 118 | 118 |

## Basic grammar

### Statements

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| assignment `:=` | ok | yes | yes |  |
| compound assignment `+= -= *= /=` | ok | yes | yes |  |
| IF / ELSIF / ELSE | ok | yes | yes |  |
| CASE with a list and a range | ok | yes | yes |  |
| FOR with BY | ok | yes | yes |  |
| WHILE | ok | yes | yes |  |
| REPEAT / UNTIL | ok | yes | yes |  |
| EXIT and CONTINUE | ok | yes | yes |  |
| RETURN | ok | yes | yes |  |
| GOTO and a label | ok | yes | yes |  |
| REGION / END_REGION | ok | yes | yes |  |
| comments `//`, `(* *)`, `/* */` | ok | yes | yes |  |

### Expressions and literals

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| order of `* / + -`, brackets | ok | yes | yes |  |
| `**` power | ok | yes | yes |  |
| MOD | ok | yes | yes |  |
| comparison and `= <>` | ok | yes | yes |  |
| NOT, AND, OR, XOR order | ok | yes | yes |  |
| `16#`, `8#`, `2#` and `_` | ok | yes | yes |  |
| typed literals `INT#`, `BYTE#16#` | ok | yes | yes |  |
| `T#` and `TIME#` | ok | yes | yes |  |
| `D#`, `TOD#`, `DTL#` | ok | yes | yes |  |
| `D#` and `TOD#` as numbers | ok | yes | yes |  |
| a `DTL#` start value, DTL_TO_DATE, DTL_TO_TOD | ok | yes | yes |  |
| `LT#` (nanoseconds) | ok | yes | yes |  |
| `LT#` below a millisecond | ok | no | no | a LTime literal with less than a millisecond (line 55) |
| `S5T#` | ok | yes | yes |  |
| `LTOD#`, `LDT#` (nanoseconds) | ok | yes | yes |  |
| operators next to a typed literal | ok | yes | yes |  |
| typed literals as CASE labels | ok | yes | yes |  |
| `WSTRING#'..'`, `STRING#'..'` | ok | yes | yes |  |
| strings with `$` escapes | ok | yes | yes |  |
| constants (VAR CONSTANT) | ok | yes | yes |  |
| the whole range of a LInt and a ULInt | ok | yes | yes |  |
| comments inside comments | ok | yes | yes |  |
| AND and OR work out both sides | ok | yes | yes |  |
| typed literals `REAL#`, `LREAL#`, `BOOL#` | ok | yes | yes |  |
| sized types `String[n]`, cut off at n | ok | yes | yes |  |

### Declarations and data

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| ARRAY of 3 dimensions | ok | yes | yes |  |
| ARRAY of instances | ok | yes | yes |  |
| ARRAY of STRUCT | ok | yes | yes |  |
| start values of an ARRAY, `3(7)` | ok | yes | yes |  |
| REF_TO, REF() and `^` | ok | yes | yes |  |
| start values with a typed literal | ok | yes | yes |  |
| start values | ok | yes | yes |  |
| VAR_TEMP | ok | yes | yes |  |
| VAR RETAIN | ok | yes | yes |  |
| STRUCT | ok | yes | yes |  |
| ARRAY of several dimensions | ok | yes | yes |  |
| user data type (UDT) | ok | yes | yes |  |
| slices `.%X0 .%B1` | ok | yes | yes |  |
| attributes `{ }` | ok | yes | yes |  |
| a function's value | ok | yes | yes |  |
| timer in the instance, `=>` output | ok | yes | yes |  |

## Built-in instructions and features

The values checked and the priority of what is missing are in [COVERAGE.md](COVERAGE.md).

### Bit logic and edges

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `AND, &, OR, XOR, NOT` | ok | yes | yes |  |
| `R_TRIG, F_TRIG` | ok | yes | yes |  |
| `SR, RS` | n/a | n/a | n/a | LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference) |

### Timers

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `TON` | ok | yes | yes |  |
| `TOF` | ok | yes | yes |  |
| `TP` | ok | yes | yes |  |
| `TONR` | ok | yes | yes |  |
| `RESET_TIMER` | ok | yes | yes |  |
| `PRESET_TIMER` | ok | yes | yes |  |

### Counters

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `CTU` | ok | yes | yes |  |
| `CTD` | ok | yes | yes |  |
| `CTUD` | ok | yes | yes |  |

### Comparison

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `=, <>, <, <=, >, >=` | ok | yes | yes |  |
| `IN_RANGE` | n/a | n/a | n/a | LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference) |
| `OUT_RANGE` | n/a | n/a | n/a | LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference) |
| `OK` | n/a | n/a | n/a | LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference) |
| `NOT_OK` | n/a | n/a | n/a | LAD/FBD box, not SCL (not confirmed in Siemens' SCL reference) |

### Math

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `+, -, *, /, MOD, **` | ok | yes | yes |  |
| `ABS` | ok | yes | yes |  |
| `MIN` | ok | yes | yes |  |
| `MAX` | ok | yes | yes |  |
| `LIMIT` | ok | yes | yes |  |
| `SQR` | ok | yes | yes |  |
| `SQRT` | ok | yes | yes |  |
| `EXP` | ok | yes | yes |  |
| `LN` | ok | yes | yes |  |
| `SIN` | ok | yes | yes |  |
| `COS` | ok | yes | yes |  |
| `TAN` | ok | yes | yes |  |
| `ASIN` | ok | yes | yes |  |
| `ACOS` | ok | yes | yes |  |
| `ATAN` | ok | yes | yes |  |
| `FRAC` | ok | yes | yes |  |
| `NEG` | ok | yes | yes |  |

### Move and arrays

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `:=, +=, -=, *=, /=` | ok | yes | yes |  |
| `MOVE_BLK` | ok | yes | yes |  |
| `UMOVE_BLK` | ok | yes | yes |  |
| `FILL_BLK` | ok | yes | yes |  |
| `UFILL_BLK` | ok | yes | yes |  |
| `MOVE_BLK_VARIANT` | ok | yes | yes |  |
| `Start values of arrays` | ok | yes | yes |  |
| `SWAP` | ok | yes | yes |  |
| `Serialize` | ok | yes | yes |  |
| `Deserialize` | ok | yes | yes |  |
| `LOWER_BOUND, UPPER_BOUND` | ok | yes | yes |  |
| `CountOfElements` | ok | yes | yes |  |
| `Array[*] parameter of an FC` | ok | yes | yes |  |
| `Variant parameter of an FC` | ok | yes | yes |  |
| `ReadFromArrayDB` | ok | yes | yes |  |
| `WriteToArrayDB` | ok | yes | yes |  |
| `ReadFromArrayDBL` | ok | yes | yes |  |
| `WriteToArrayDBL` | ok | yes | yes |  |

### Mapped data

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `Slices .%X .%B .%W .%D` | ok | yes | yes |  |
| `AT overlay` | ok | yes | yes |  |
| `"DB".%DBX .%DBB .%DBW .%DBD` | ok | yes | yes |  |
| `%DB1.DBW0 (by block number)` | ok | yes | yes |  |
| `%I, %Q, %M written in SCL` | ok | yes | yes |  |
| `PEEK` | ok | yes | yes |  |
| `PEEK_BOOL` | ok | yes | yes |  |
| `PEEK_WORD` | ok | yes | yes |  |
| `PEEK_DWORD` | ok | yes | yes |  |
| `PEEK_LWORD` | ok | yes | yes |  |
| `POKE` | ok | yes | yes |  |
| `POKE_BOOL` | ok | yes | yes |  |
| `POKE_BLK` | ok | yes | yes |  |

### Conversion and selection

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `X_TO_Y` | ok | yes | yes |  |
| `ROUND (a half to even), TRUNC, CEIL, FLOOR` | ok | yes | yes |  |
| `NORM_X, SCALE_X` | ok | yes | yes |  |
| `SEL` | ok | yes | yes |  |
| `MUX` | ok | yes | yes |  |
| `DEMUX` | ok | yes | yes |  |
| `DECO` | ok | yes | yes |  |
| `ENCO` | ok | yes | yes |  |
| `STRING_TO_INT (S_CONV)` | ok | yes | yes |  |
| `STRG_VAL` | ok | yes | yes |  |
| `VAL_STRG` | ok | yes | yes |  |
| `ATH` | ok | yes | yes |  |
| `HTA` | ok | yes | yes |  |

### Strings

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `LEFT` | ok | yes | yes |  |
| `RIGHT` | ok | yes | yes |  |
| `MID` | ok | yes | yes |  |
| `CONCAT` | ok | yes | yes |  |
| `INSERT` | ok | yes | yes |  |
| `DELETE` | ok | yes | yes |  |
| `REPLACE` | ok | yes | yes |  |
| `LEN, FIND` | ok | yes | yes |  |
| `Chars_TO_Strg, Strg_TO_Chars` | ok | yes | yes |  |
| `WString, WChar` | ok | yes | yes |  |

### Words

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `SHL` | ok | yes | yes |  |
| `SHR` | ok | yes | yes |  |
| `ROL` | ok | yes | yes |  |
| `ROR` | ok | yes | yes |  |

### Program control

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `IF, ELSIF, ELSE` | ok | yes | yes |  |
| `CASE` | ok | yes | yes |  |
| `FOR, EXIT, CONTINUE` | ok | yes | yes |  |
| `WHILE, REPEAT` | ok | yes | yes |  |
| `GOTO, labels` | ok | yes | yes |  |
| `RETURN, REGION, comments` | ok | yes | yes |  |
| `Calls of FCs and FBs` | ok | yes | yes |  |
| `STP` | ok | yes | yes |  |
| `RE_TRIGR` | ok | yes | yes |  |
| `WAIT` | ok | yes | yes |  |
| `GET_ERROR` | ok | yes | yes |  |
| `GET_ERR_ID` | ok | yes | yes |  |
| `INIT_RD` | ok | yes | yes |  |

### Communication

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `TCON, TDISCON` | ok | yes | yes |  |
| `TSEND, TRCV` | ok | yes | yes |  |
| `TSEND_C` | ok | yes | yes |  |
| `TRCV_C` | ok | yes | yes |  |
| `PUT` | ok | yes | yes |  |
| `GET` | ok | yes | yes |  |
| `MB_CLIENT` | ok | yes | yes |  |
| `MB_SERVER` | ok | yes | yes |  |
| `TUSEND` | ok | yes | yes |  |
| `TURCV` | ok | yes | yes |  |

### Date and time

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `RD_SYS_T, RD_LOC_T, DTL` | ok | yes | yes |  |
| `T_ADD, T_SUB, T_DIFF` | ok | yes | yes |  |
| `RUNTIME` | ok | yes | yes |  |
| `CONCAT_DATE_TOD (T_COMBINE), T_DIFF of two DTL` | ok | yes | yes |  |
| `WR_SYS_T` | ok | yes | yes |  |
| `WR_LOC_T` | ok | yes | yes |  |
| `T_CONV (TIME_TO_DINT, DINT_TO_TIME)` | ok | yes | yes |  |
| `SET_TIMEZONE` | ok | yes | yes |  |

### Extended: hardware, files, diagnostics

| What | Offline check | SoftPLC Python | SoftPLC C++ | Note |
|---|---|---|---|---|
| `UPDAT_PI` | ok | no | no | UPDAT_PI (line 52): not a variable, block or instruction the runner knows |
| `UPDAT_PO` | ok | no | no | UPDAT_PO (line 52): not a variable, block or instruction the runner knows |
| `RDREC` | ok | no | no | RDREC (line 55) |
| `WRREC` | ok | no | no | WRREC (line 55) |
| `GETIO` | ok | no | no | GETIO (line 52): not a variable, block or instruction the runner knows |
| `SETIO` | ok | no | no | SETIO (line 52): not a variable, block or instruction the runner knows |
| `RALRM` | ok | no | no | RALRM (line 55) |
| `RD_DPAR` | ok | no | no | RD_DPAR (line 52): not a variable, block or instruction the runner knows |
| `ATTACH` | ok | no | no | ATTACH (line 52): not a variable, block or instruction the runner knows |
| `DETACH` | ok | no | no | DETACH (line 52): not a variable, block or instruction the runner knows |
| `QRY_CINT` | ok | no | no | QRY_CINT (line 52): not a variable, block or instruction the runner knows |
| `SRT_DINT` | ok | no | no | SRT_DINT (line 52): not a variable, block or instruction the runner knows |
| `CREATE_DB` | ok | no | no | CREATE_DB (line 52): not a variable, block or instruction the runner knows |
| `DELETE_DB` | ok | no | no | DELETE_DB (line 52): not a variable, block or instruction the runner knows |
| `DataLogCreate` | ok | no | no | DataLogCreate (line 52): not a variable, block or instruction the runner knows |
| `DataLogWrite` | ok | no | no | DataLogWrite (line 52): not a variable, block or instruction the runner knows |
| `GEN_DIAG` | ok | no | no | GEN_DIAG (line 52): not a variable, block or instruction the runner knows |
| `GET_DIAG` | ok | no | no | GET_DIAG (line 52): not a variable, block or instruction the runner knows |
| `DeviceStates` | ok | no | no | DeviceStates (line 52): not a variable, block or instruction the runner knows |
| `ModuleStates` | ok | no | no | ModuleStates (line 52): not a variable, block or instruction the runner knows |
| `LED` | ok | no | no | LED (line 52): not a variable, block or instruction the runner knows |

## Against STruC++

[STruC++](https://github.com/Autonomy-Logic/STruCpp) compiles IEC 61131-3 Structured Text to C++. It is the baseline for what a compiler of this kind takes. Its column is what its documentation says; it was not run here. It is no reference for Siemens SCL: what TIA Portal compiles stays the measure.

| What | STruC++ says | This project |
|---|---|---|
| Elementary types, typed literals, arrays, structures, strings | yes | yes, in the rows above |
| LTIME, LTOD, LDT | yes | yes, in whole milliseconds; a literal below that is refused |
| DATE_AND_TIME | yes | the check reads `DT#`; SoftPLC does not run it. DTL runs |
| LDATE | yes | no: not a data type of this project's SCL |
| IF, CASE, FOR, WHILE, REPEAT, EXIT, CONTINUE, RETURN | yes | yes, and GOTO |
| AND and OR work out both sides | yes | yes |
| TON, TOF, TP, CTU, CTD, CTUD, R_TRIG, F_TRIG | yes | yes, and TONR |
| SR, RS | yes | LAD/FBD boxes only |
| Located variables `%I %Q %M` | yes | yes, and `%DB1.DBW0` |
| Bits and bytes of a variable, `.%X0 .%B1` | no | yes |
| REF_TO, REF(), `^` | yes | yes: to a variable of a block or a data block, not to a tag (`%M`, `%Q`) |
| POINTER TO, ADR, __NEW, REFERENCE_TO | yes | no: CODESYS extensions |
| Methods, properties, interfaces, inheritance | yes | no |
| Enumerations, subranges, type aliases | yes | no |
| CONFIGURATION, RESOURCE, TASK | yes | no: organization blocks (OB) do this in TIA |
| LOG, ATAN2, UPPER, LOWER, TRIM, SIZEOF | yes | no |
| Tests | TEST blocks in ST, with mocks | scripts (`set`, `wait`, `expect`), without mocks |
