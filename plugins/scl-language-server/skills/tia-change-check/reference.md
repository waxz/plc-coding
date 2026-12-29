# Findings and their fixes

Severity follows TIA V21 where it was measured (`tia_rules.json`): an **error** is something TIA refuses, a **warning** is something TIA accepts but that is risky, or that this folder can't confirm.

## SCL

| Finding | Fix |
|---|---|
| `= compares: write := to assign` | an assignment is `:=` |
| `#x is not declared` | declare it in the right section (`VAR`, `VAR_TEMP`, `VAR_INPUT` …) or fix the name |
| `write the local variable as #x` | locals carry `#`; globals (DBs, tags) are in quotes: `"DB".member` |
| `#t has no member m` | check the UDT or FB; find the right name with the `LSP` tool's hover or definition |
| `x is an output: use =>` / `x is not an output: use :=` | outputs are read back with `=>`, inputs and in-outs are given with `:=` |
| `the call of "F" needs p` | an FC needs every parameter; an FB only its in-outs of a struct, array or PLC data type |
| `"F" is an FB: call it through an instance` | declare `#m : "F";` in `VAR` and call `#m(...)`, or call its instance DB `"F_DB"(...)` |
| `TON is a function block: declare an instance` | `#t : TON_TIME;` then `#t(IN := ..., PT := T#2s);` and read `#t.Q` |
| `X_TO_Y: Y is not a data type` | conversions are `<from>_TO_<to>` with elementary type names: `INT_TO_REAL`, `UDINT_TO_DINT` |
| `Real into Int: … the fraction is lost` (warning) | write `ROUND(...)`, `TRUNC(...)` or `REAL_TO_INT(...)` to show it's meant |
| `the text has n characters; String[k] holds k` (warning) | shorten the text or widen the String |
| `index n is outside #a [lo..hi]` | arrays keep their declared bounds |
| `#x is an input: writing it has no effect outside the block` (warning) | write an output or a static instead |
| `"X" is not a block of the project` | the block doesn't exist (check the name), or add its source to the folder |
| `"X" is not a DB of this folder` (warning, no tag table) | a library folder: the DB is in the project, not here; check the name against the project |
| `... has no parameter P` on TCON, TSEND, TRCV, TDISCON | TCON(REQ, ID, CONNECT), TSEND(REQ, ID, LEN, DATA), TRCV(EN_R, ID, LEN, ADHOC, DATA), TDISCON(REQ, ID). Outputs: DONE/NDR, BUSY, ERROR, STATUS, RCVD_LEN |

## LAD/FBD as SimaticML (.xml)

- **Every `UId` is unique in a network.** Parts, operands (`Access`) and wires each have their own.
- **A wire connects UIds that exist.** `IdentCon` points at an operand, `NameCon` at a part's pin (`in`, `out`, `operand`, `en`, …).
- **A coil or contact needs an operand and a wire on its left** (`Powerrail` or another part's `out`).
- **Global operands** are `<Access Scope="GlobalVariable"><Symbol><Component Name="DB" /><Component Name="member" /></Symbol></Access>`.
- **A contact needs a Bool operand.**
- **Keep the shape of a file TIA exported.** Change operands and wiring; don't invent elements.

## TIA behaviours worth knowing

- **S7-1500 IEC timers:** reading `#t.Q` outside the call updates the timer. Keep a pulse in a variable: `#t(IN := NOT #p, PT := ...); #p := #t.Q;`.
- **`Serialize` / `Deserialize`** use the standard (not optimized) layout: big-endian, Bools packed, 16-bit and longer types on even bytes, structs padded to even.
- **OPC UA names array elements from 0**, whatever the declared bounds.
