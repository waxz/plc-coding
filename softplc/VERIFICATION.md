# softplc: verified from outside

Made by `python verify.py` on 2027-01-01; don't edit by hand.

`softplc serve` ran the programs; asyncua, snap7, pymodbus and sockets watched and drove them. This page is about
softplc alone. Which instructions gave the same value on PLCSIM is in [COVERAGE.md](COVERAGE.md); the communication
checks are compared with one by partner.py.

## Summary

| Backend | Instruction values | Communication checks |
|---|---|---|
| python | 128 of 128 | 27 of 27 |
| cpp | 128 of 128 | 27 of 27 |

## python: communication

| Instruction | Check | Result |
|---|---|---|
| monitor | written over OPC UA and over S7, the sum read over OPC UA | pass |
| monitor | the same sum read over S7 | pass |
| monitor | the cycle counter runs | pass |
| TCON, TSEND, TRCV | active: connects, sends hello, receives HELLO | pass |
| TDISCON | closes the connection | pass |
| TCON, TSEND, TRCV | passive: a socket client sends 4 bytes and gets each plus one | pass |
| TSEND_C, TRCV_C | open, send world, receive WORLD | pass |
| TSEND_C, TRCV_C | CONT = FALSE closes | pass |
| PUT | snap7's server has the bytes in DB10 | pass |
| GET | reads them back | pass |
| MB_SERVER | pymodbus connects | pass |
| MB_SERVER | functions 16, 6, 3: holding registers are MB_HOLD_REG | pass |
| MB_SERVER | a value written over OPC UA is read over Modbus | pass |
| MB_SERVER | functions 15, 5, 1: coils are %Q | pass |
| MB_SERVER | function 2: discrete inputs are %I | pass |
| MB_SERVER | function 4: input registers are %IW | pass |
| MB_SERVER | a register beyond MB_HOLD_REG: exception 2, STATUS 16#8383 | pass |
| MB_SERVER | NDR and DR counted by the program | pass |
| MB_CLIENT | all jobs finished | pass |
| MB_CLIENT | function 16: pymodbus's server has the registers | pass |
| MB_CLIENT | function 3: and they come back | pass |
| MB_CLIENT | function 15: the server has the coils | pass |
| MB_CLIENT | function 1: and they come back | pass |
| MB_CLIENT | function 2: discrete inputs | pass |
| MB_CLIENT | function 4: input registers | pass |
| MB_CLIENT | an unknown address: STATUS 16#8383 | pass |
| all | the PLC is still in RUN | pass |

## python: instructions

| Instruction | Variable | Expected | OPC UA | S7 | In the PLC |
|---|---|---|---|---|---|
| `AND, &, OR, XOR, NOT` | q | `True` | pass | pass | pass |
| `R_TRIG, F_TRIG` | up | `1` | pass | pass | pass |
| `R_TRIG, F_TRIG` | down | `1` | pass | pass | pass |
| `TON` | q | `True` | pass | pass | pass |
| `TOF` | q | `True` | pass | pass | pass |
| `TP` | q | `True` | pass | pass | pass |
| `TONR` | q | `True` | pass | pass | pass |
| `RESET_TIMER` | e | `0` | pass | pass | pass |
| `PRESET_TIMER` | e | `2000` | pass | pass | pass |
| `CTU` | n | `1` | pass | pass | pass |
| `CTD` | n | `7` | pass | pass | pass |
| `CTUD` | n | `1` | pass | pass | pass |
| `=, <>, <, <=, >, >=` | q | `True` | pass | pass | pass |
| `+, -, *, /, MOD, **` | n | `2` | pass | pass | pass |
| `+, -, *, /, MOD, **` | r | `8.0` | pass | pass | pass |
| `ABS` | v | `3` | pass | pass | pass |
| `MIN` | v | `2` | pass | pass | pass |
| `MAX` | v | `4` | pass | pass | pass |
| `LIMIT` | v | `5` | pass | pass | pass |
| `SQR` | v | `9.0` | pass | pass | pass |
| `SQRT` | v | `3.0` | pass | pass | pass |
| `EXP` | v | `1.0` | pass | pass | pass |
| `LN` | v | `0.0` | pass | pass | pass |
| `SIN` | v | `0.0` | pass | pass | pass |
| `COS` | v | `1.0` | pass | pass | pass |
| `TAN` | v | `0.0` | pass | pass | pass |
| `ASIN` | v | `0.0` | pass | pass | pass |
| `ACOS` | v | `0.0` | pass | pass | pass |
| `ATAN` | v | `0.0` | pass | pass | pass |
| `FRAC` | v | `0.5` | pass | pass | pass |
| `NEG` | n | `-3` | pass | pass | pass |
| `:=, +=, -=, *=, /=` | n | `3` | pass | pass | pass |
| `MOVE_BLK` | n | `5` | pass | pass | pass |
| `UMOVE_BLK` | n | `5` | pass | pass | pass |
| `FILL_BLK` | n | `4` | pass | pass | pass |
| `UFILL_BLK` | n | `4` | pass | pass | pass |
| `MOVE_BLK_VARIANT` | n | `7` | pass | pass | pass |
| `Start values of arrays` | n | `7` | pass | pass | pass |
| `SWAP` | w | `13330` | pass | pass | pass |
| `Serialize` | n | `4` | pass | pass | pass |
| `Deserialize` | n | `9` | pass | pass | pass |
| `LOWER_BOUND, UPPER_BOUND` | n | `7` | pass | pass | pass |
| `CountOfElements` | n | `4` | pass | pass | pass |
| `Array[*] parameter of an FC` | n | `6` | pass | pass | pass |
| `Variant parameter of an FC` | n | `4` | pass | pass | pass |
| `ReadFromArrayDB` | n | `0` | pass | pass | pass |
| `ReadFromArrayDB` | s | `-32126` | pass | pass | pass |
| `WriteToArrayDB` | n | `42` | pass | pass | pass |
| `WriteToArrayDB` | s | `0` | pass | pass | pass |
| `ReadFromArrayDBL` | n | `0` | pass | pass | pass |
| `ReadFromArrayDBL` | q | `True` | pass | pass | pass |
| `WriteToArrayDBL` | n | `7` | pass | pass | pass |
| `WriteToArrayDBL` | q | `True` | pass | pass | pass |
| `Slices .%X .%B .%W .%D` | x | `True` | pass | pass | pass |
| `Slices .%X .%B .%W .%D` | b | `3` | pass | pass | pass |
| `Slices .%X .%B .%W .%D` | w | `258` | pass | pass | pass |
| `AT overlay` | n | `1` | pass | pass | pass |
| `"DB".%DBX .%DBB .%DBW .%DBD` | w | `772` | pass | pass | pass |
| `"DB".%DBX .%DBB .%DBW .%DBD` | b | `2` | pass | pass | pass |
| `%DB1.DBW0 (by block number)` | w | `258` | pass | pass | pass |
| `%DB1.DBW0 (by block number)` | b | `2` | pass | pass | pass |
| `%I, %Q, %M written in SCL` | w | `258` | pass | pass | pass |
| `%I, %Q, %M written in SCL` | b | `2` | pass | pass | pass |
| `PEEK` | v | `18` | pass | pass | pass |
| `PEEK_BOOL` | v | `True` | pass | pass | pass |
| `PEEK_WORD` | v | `4660` | pass | pass | pass |
| `PEEK_DWORD` | v | `305397760` | pass | pass | pass |
| `PEEK_LWORD` | v | `1311673391471656960` | pass | pass | pass |
| `POKE` | w | `48879` | pass | pass | pass |
| `POKE_BOOL` | v | `4` | pass | pass | pass |
| `POKE_BLK` | w | `258` | pass | pass | pass |
| `X_TO_Y` | d | `5` | pass | pass | pass |
| `X_TO_Y` | w | `65535` | pass | pass | pass |
| `ROUND (a half to even), TRUNC, CEIL, FLOOR` | n | `10232` | pass | pass | pass |
| `NORM_X, SCALE_X` | r | `50.0` | pass | pass | pass |
| `SEL` | n | `2` | pass | pass | pass |
| `MUX` | n | `20` | pass | pass | pass |
| `DEMUX` | b | `7` | pass | pass | pass |
| `DECO` | d | `8` | pass | pass | pass |
| `ENCO` | n | `3` | pass | pass | pass |
| `STRING_TO_INT (S_CONV)` | n | `-42` | pass | pass | pass |
| `STRG_VAL` | r | `12.5` | pass | pass | pass |
| `VAL_STRG` | s | `' +72.5'` | pass | pass | pass |
| `VAL_STRG` | p | `1` | pass | pass | pass |
| `ATH` | w | `2595` | pass | pass | pass |
| `ATH` | s | `0` | pass | pass | pass |
| `HTA` | t | `'0123'` | pass | pass | pass |
| `HTA` | s | `0` | pass | pass | pass |
| `LEFT` | s | `'he'` | pass | pass | pass |
| `RIGHT` | s | `'lo'` | pass | pass | pass |
| `MID` | s | `'el'` | pass | pass | pass |
| `CONCAT` | s | `'abcd'` | pass | pass | pass |
| `INSERT` | s | `'abcd'` | pass | pass | pass |
| `DELETE` | s | `'ad'` | pass | pass | pass |
| `REPLACE` | s | `'axd'` | pass | pass | pass |
| `LEN, FIND` | n | `33` | pass | pass | pass |
| `Chars_TO_Strg, Strg_TO_Chars` | s | `'hi'` | pass | pass | pass |
| `Chars_TO_Strg, Strg_TO_Chars` | n | `2` | pass | pass | pass |
| `WString, WChar` | s | `'abc'` | pass | pass | pass |
| `WString, WChar` | c | `'d'` | pass | pass | pass |
| `WString, WChar` | n | `3` | pass | pass | pass |
| `SHL` | w | `9024` | pass | pass | pass |
| `SHR` | w | `291` | pass | pass | pass |
| `ROL` | w | `9025` | pass | pass | pass |
| `ROR` | w | `16675` | pass | pass | pass |
| `IF, ELSIF, ELSE` | n | `2` | pass | pass | pass |
| `CASE` | n | `2` | pass | pass | pass |
| `FOR, EXIT, CONTINUE` | n | `8` | pass | pass | pass |
| `WHILE, REPEAT` | n | `6` | pass | pass | pass |
| `GOTO, labels` | n | `4` | pass | pass | pass |
| `RETURN, REGION, comments` | n | `1` | pass | pass | pass |
| `Calls of FCs and FBs` | n | `8` | pass | pass | pass |
| `RE_TRIGR` | n | `1` | pass | pass | pass |
| `WAIT` | n | `1` | pass | pass | pass |
| `GET_ERROR` | n | `9507` | pass | pass | pass |
| `GET_ERR_ID` | v | `0` | pass | pass | pass |
| `GET_ERR_ID` | n | `9506` | pass | pass | pass |
| `INIT_RD` | s | `0` | pass | pass | pass |
| `RD_SYS_T, RD_LOC_T, DTL` | q | `True` | pass | pass | pass |
| `T_ADD, T_SUB, T_DIFF` | t | `3000` | pass | pass | pass |
| `RUNTIME` | q | `True` | pass | pass | pass |
| `CONCAT_DATE_TOD (T_COMBINE), T_DIFF of two DTL` | ms | `90000` | pass | pass | pass |
| `CONCAT_DATE_TOD (T_COMBINE), T_DIFF of two DTL` | y | `1990` | pass | pass | pass |
| `WR_SYS_T` | y | `1990` | pass | pass | pass |
| `WR_LOC_T` | y | `1990` | pass | pass | pass |
| `T_CONV (TIME_TO_DINT, DINT_TO_TIME)` | d | `1000` | pass | pass | pass |
| `T_CONV (TIME_TO_DINT, DINT_TO_TIME)` | t | `5` | pass | pass | pass |
| `SET_TIMEZONE` | m | `5400000` | pass | pass | pass |

## cpp: communication

| Instruction | Check | Result |
|---|---|---|
| monitor | written over OPC UA and over S7, the sum read over OPC UA | pass |
| monitor | the same sum read over S7 | pass |
| monitor | the cycle counter runs | pass |
| TCON, TSEND, TRCV | active: connects, sends hello, receives HELLO | pass |
| TDISCON | closes the connection | pass |
| TCON, TSEND, TRCV | passive: a socket client sends 4 bytes and gets each plus one | pass |
| TSEND_C, TRCV_C | open, send world, receive WORLD | pass |
| TSEND_C, TRCV_C | CONT = FALSE closes | pass |
| PUT | snap7's server has the bytes in DB10 | pass |
| GET | reads them back | pass |
| MB_SERVER | pymodbus connects | pass |
| MB_SERVER | functions 16, 6, 3: holding registers are MB_HOLD_REG | pass |
| MB_SERVER | a value written over OPC UA is read over Modbus | pass |
| MB_SERVER | functions 15, 5, 1: coils are %Q | pass |
| MB_SERVER | function 2: discrete inputs are %I | pass |
| MB_SERVER | function 4: input registers are %IW | pass |
| MB_SERVER | a register beyond MB_HOLD_REG: exception 2, STATUS 16#8383 | pass |
| MB_SERVER | NDR and DR counted by the program | pass |
| MB_CLIENT | all jobs finished | pass |
| MB_CLIENT | function 16: pymodbus's server has the registers | pass |
| MB_CLIENT | function 3: and they come back | pass |
| MB_CLIENT | function 15: the server has the coils | pass |
| MB_CLIENT | function 1: and they come back | pass |
| MB_CLIENT | function 2: discrete inputs | pass |
| MB_CLIENT | function 4: input registers | pass |
| MB_CLIENT | an unknown address: STATUS 16#8383 | pass |
| all | the PLC is still in RUN | pass |

## cpp: instructions

| Instruction | Variable | Expected | OPC UA | S7 | In the PLC |
|---|---|---|---|---|---|
| `AND, &, OR, XOR, NOT` | q | `True` | pass | pass | pass |
| `R_TRIG, F_TRIG` | up | `1` | pass | pass | pass |
| `R_TRIG, F_TRIG` | down | `1` | pass | pass | pass |
| `TON` | q | `True` | pass | pass | pass |
| `TOF` | q | `True` | pass | pass | pass |
| `TP` | q | `True` | pass | pass | pass |
| `TONR` | q | `True` | pass | pass | pass |
| `RESET_TIMER` | e | `0` | pass | pass | pass |
| `PRESET_TIMER` | e | `2000` | pass | pass | pass |
| `CTU` | n | `1` | pass | pass | pass |
| `CTD` | n | `7` | pass | pass | pass |
| `CTUD` | n | `1` | pass | pass | pass |
| `=, <>, <, <=, >, >=` | q | `True` | pass | pass | pass |
| `+, -, *, /, MOD, **` | n | `2` | pass | pass | pass |
| `+, -, *, /, MOD, **` | r | `8.0` | pass | pass | pass |
| `ABS` | v | `3` | pass | pass | pass |
| `MIN` | v | `2` | pass | pass | pass |
| `MAX` | v | `4` | pass | pass | pass |
| `LIMIT` | v | `5` | pass | pass | pass |
| `SQR` | v | `9.0` | pass | pass | pass |
| `SQRT` | v | `3.0` | pass | pass | pass |
| `EXP` | v | `1.0` | pass | pass | pass |
| `LN` | v | `0.0` | pass | pass | pass |
| `SIN` | v | `0.0` | pass | pass | pass |
| `COS` | v | `1.0` | pass | pass | pass |
| `TAN` | v | `0.0` | pass | pass | pass |
| `ASIN` | v | `0.0` | pass | pass | pass |
| `ACOS` | v | `0.0` | pass | pass | pass |
| `ATAN` | v | `0.0` | pass | pass | pass |
| `FRAC` | v | `0.5` | pass | pass | pass |
| `NEG` | n | `-3` | pass | pass | pass |
| `:=, +=, -=, *=, /=` | n | `3` | pass | pass | pass |
| `MOVE_BLK` | n | `5` | pass | pass | pass |
| `UMOVE_BLK` | n | `5` | pass | pass | pass |
| `FILL_BLK` | n | `4` | pass | pass | pass |
| `UFILL_BLK` | n | `4` | pass | pass | pass |
| `MOVE_BLK_VARIANT` | n | `7` | pass | pass | pass |
| `Start values of arrays` | n | `7` | pass | pass | pass |
| `SWAP` | w | `13330` | pass | pass | pass |
| `Serialize` | n | `4` | pass | pass | pass |
| `Deserialize` | n | `9` | pass | pass | pass |
| `LOWER_BOUND, UPPER_BOUND` | n | `7` | pass | pass | pass |
| `CountOfElements` | n | `4` | pass | pass | pass |
| `Array[*] parameter of an FC` | n | `6` | pass | pass | pass |
| `Variant parameter of an FC` | n | `4` | pass | pass | pass |
| `ReadFromArrayDB` | n | `0` | pass | pass | pass |
| `ReadFromArrayDB` | s | `-32126` | pass | pass | pass |
| `WriteToArrayDB` | n | `42` | pass | pass | pass |
| `WriteToArrayDB` | s | `0` | pass | pass | pass |
| `ReadFromArrayDBL` | n | `0` | pass | pass | pass |
| `ReadFromArrayDBL` | q | `True` | pass | pass | pass |
| `WriteToArrayDBL` | n | `7` | pass | pass | pass |
| `WriteToArrayDBL` | q | `True` | pass | pass | pass |
| `Slices .%X .%B .%W .%D` | x | `True` | pass | pass | pass |
| `Slices .%X .%B .%W .%D` | b | `3` | pass | pass | pass |
| `Slices .%X .%B .%W .%D` | w | `258` | pass | pass | pass |
| `AT overlay` | n | `1` | pass | pass | pass |
| `"DB".%DBX .%DBB .%DBW .%DBD` | w | `772` | pass | pass | pass |
| `"DB".%DBX .%DBB .%DBW .%DBD` | b | `2` | pass | pass | pass |
| `%DB1.DBW0 (by block number)` | w | `258` | pass | pass | pass |
| `%DB1.DBW0 (by block number)` | b | `2` | pass | pass | pass |
| `%I, %Q, %M written in SCL` | w | `258` | pass | pass | pass |
| `%I, %Q, %M written in SCL` | b | `2` | pass | pass | pass |
| `PEEK` | v | `18` | pass | pass | pass |
| `PEEK_BOOL` | v | `True` | pass | pass | pass |
| `PEEK_WORD` | v | `4660` | pass | pass | pass |
| `PEEK_DWORD` | v | `305397760` | pass | pass | pass |
| `PEEK_LWORD` | v | `1311673391471656960` | pass | pass | pass |
| `POKE` | w | `48879` | pass | pass | pass |
| `POKE_BOOL` | v | `4` | pass | pass | pass |
| `POKE_BLK` | w | `258` | pass | pass | pass |
| `X_TO_Y` | d | `5` | pass | pass | pass |
| `X_TO_Y` | w | `65535` | pass | pass | pass |
| `ROUND (a half to even), TRUNC, CEIL, FLOOR` | n | `10232` | pass | pass | pass |
| `NORM_X, SCALE_X` | r | `50.0` | pass | pass | pass |
| `SEL` | n | `2` | pass | pass | pass |
| `MUX` | n | `20` | pass | pass | pass |
| `DEMUX` | b | `7` | pass | pass | pass |
| `DECO` | d | `8` | pass | pass | pass |
| `ENCO` | n | `3` | pass | pass | pass |
| `STRING_TO_INT (S_CONV)` | n | `-42` | pass | pass | pass |
| `STRG_VAL` | r | `12.5` | pass | pass | pass |
| `VAL_STRG` | s | `' +72.5'` | pass | pass | pass |
| `VAL_STRG` | p | `1` | pass | pass | pass |
| `ATH` | w | `2595` | pass | pass | pass |
| `ATH` | s | `0` | pass | pass | pass |
| `HTA` | t | `'0123'` | pass | pass | pass |
| `HTA` | s | `0` | pass | pass | pass |
| `LEFT` | s | `'he'` | pass | pass | pass |
| `RIGHT` | s | `'lo'` | pass | pass | pass |
| `MID` | s | `'el'` | pass | pass | pass |
| `CONCAT` | s | `'abcd'` | pass | pass | pass |
| `INSERT` | s | `'abcd'` | pass | pass | pass |
| `DELETE` | s | `'ad'` | pass | pass | pass |
| `REPLACE` | s | `'axd'` | pass | pass | pass |
| `LEN, FIND` | n | `33` | pass | pass | pass |
| `Chars_TO_Strg, Strg_TO_Chars` | s | `'hi'` | pass | pass | pass |
| `Chars_TO_Strg, Strg_TO_Chars` | n | `2` | pass | pass | pass |
| `WString, WChar` | s | `'abc'` | pass | pass | pass |
| `WString, WChar` | c | `'d'` | pass | pass | pass |
| `WString, WChar` | n | `3` | pass | pass | pass |
| `SHL` | w | `9024` | pass | pass | pass |
| `SHR` | w | `291` | pass | pass | pass |
| `ROL` | w | `9025` | pass | pass | pass |
| `ROR` | w | `16675` | pass | pass | pass |
| `IF, ELSIF, ELSE` | n | `2` | pass | pass | pass |
| `CASE` | n | `2` | pass | pass | pass |
| `FOR, EXIT, CONTINUE` | n | `8` | pass | pass | pass |
| `WHILE, REPEAT` | n | `6` | pass | pass | pass |
| `GOTO, labels` | n | `4` | pass | pass | pass |
| `RETURN, REGION, comments` | n | `1` | pass | pass | pass |
| `Calls of FCs and FBs` | n | `8` | pass | pass | pass |
| `RE_TRIGR` | n | `1` | pass | pass | pass |
| `WAIT` | n | `1` | pass | pass | pass |
| `GET_ERROR` | n | `9507` | pass | pass | pass |
| `GET_ERR_ID` | v | `0` | pass | pass | pass |
| `GET_ERR_ID` | n | `9506` | pass | pass | pass |
| `INIT_RD` | s | `0` | pass | pass | pass |
| `RD_SYS_T, RD_LOC_T, DTL` | q | `True` | pass | pass | pass |
| `T_ADD, T_SUB, T_DIFF` | t | `3000` | pass | pass | pass |
| `RUNTIME` | q | `True` | pass | pass | pass |
| `CONCAT_DATE_TOD (T_COMBINE), T_DIFF of two DTL` | ms | `90000` | pass | pass | pass |
| `CONCAT_DATE_TOD (T_COMBINE), T_DIFF of two DTL` | y | `1990` | pass | pass | pass |
| `WR_SYS_T` | y | `1990` | pass | pass | pass |
| `WR_LOC_T` | y | `1990` | pass | pass | pass |
| `T_CONV (TIME_TO_DINT, DINT_TO_TIME)` | d | `1000` | pass | pass | pass |
| `T_CONV (TIME_TO_DINT, DINT_TO_TIME)` | t | `5` | pass | pass | pass |
| `SET_TIMEZONE` | m | `5400000` | pass | pass | pass |
