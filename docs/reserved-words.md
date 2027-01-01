# Reserved words

Made by `python workbench/python/reserved_words.py`: don't edit.

Which names TIA Portal refuses for a variable, declared without quotes in a function block and used with `#`, and what the offline check says about the same.

Measured in TIA Portal V21, CPU 1511-1 PN on 2027-01-01, one block per word ([the probe project](../workbench/probes/reserved-words/)). **This is not every word TIA reserves:** only the words below were tried. They are the keywords and identifiers of Siemens' [S7-SCL V5.3 manual for S7-300/400](https://cache.industry.siemens.com/dl/files/793/5581793/att_66783/v1/SCL_e.pdf) and later names chosen here. A word TIA takes can still fail elsewhere: written alone, without `#`, or as a tag.

| Group | Words | TIA refuses | of these the check misses | Check reports what TIA takes |
|---|---|---|---|---|
| Keywords of the manual (section 5.3) | 87 | 54 | 0 | 0 |
| Standard identifiers of the manual (sections 5.6 to 5.9) | 18 | 1 | 0 | 0 |
| Later names, not in that manual | 24 | 16 | 0 | 0 |
| Refused by TIA V21, in neither list | 0 | 0 | 0 | 0 |

## Keywords of the manual (section 5.3)

| Word | TIA V21 | Offline check | What it says |
|---|---|---|---|
| `AND` | takes it | nothing |  |
| `ANY` | refused | error | ANY is a reserved word: TIA refuses a variable of this name |
| `ARRAY` | refused | error | ARRAY is a reserved word: TIA refuses a variable of this name |
| `AT` | refused | error | AT is a reserved word: TIA refuses a variable of this name |
| `BEGIN` | refused | error | BEGIN is a reserved word: TIA refuses a variable of this name |
| `BLOCK_DB` | refused | error | BLOCK_DB is a reserved word: TIA refuses a variable of this name |
| `BLOCK_FB` | refused | error | BLOCK_FB is a reserved word: TIA refuses a variable of this name |
| `BLOCK_FC` | refused | error | BLOCK_FC is a reserved word: TIA refuses a variable of this name |
| `BLOCK_SDB` | refused | error | BLOCK_SDB is a reserved word: TIA refuses a variable of this name |
| `BLOCK_SFB` | refused | error | BLOCK_SFB is a reserved word: TIA refuses a variable of this name |
| `BLOCK_SFC` | refused | error | BLOCK_SFC is a reserved word: TIA refuses a variable of this name |
| `BOOL` | refused | error | BOOL is a reserved word: TIA refuses a variable of this name |
| `BY` | takes it | nothing |  |
| `BYTE` | refused | error | BYTE is a reserved word: TIA refuses a variable of this name |
| `CASE` | takes it | nothing |  |
| `CHAR` | refused | error | CHAR is a reserved word: TIA refuses a variable of this name |
| `CONST` | takes it | nothing |  |
| `CONTINUE` | takes it | nothing |  |
| `COUNTER` | refused | error | COUNTER is a reserved word: TIA refuses a variable of this name |
| `DATA_BLOCK` | refused | error | DATA_BLOCK is a reserved word: TIA refuses a variable of this name |
| `DATE` | refused | error | DATE is a reserved word: TIA refuses a variable of this name |
| `DATE_AND_TIME` | refused | error | DATE_AND_TIME is a reserved word: TIA refuses a variable of this name |
| `DINT` | refused | error | DINT is a reserved word: TIA refuses a variable of this name |
| `DIV` | takes it | nothing |  |
| `DO` | takes it | nothing |  |
| `DT` | refused | error | DT is a reserved word: TIA refuses a variable of this name |
| `DWORD` | refused | error | DWORD is a reserved word: TIA refuses a variable of this name |
| `ELSE` | takes it | nothing |  |
| `ELSIF` | takes it | nothing |  |
| `EN` | does not compile | error | EN is the enable of every block: TIA does not find a variable of this name |
| `END_CASE` | takes it | nothing |  |
| `END_CONST` | refused | error | END_CONST is a reserved word: TIA refuses a variable of this name |
| `END_DATA_BLOCK` | refused | error | END_DATA_BLOCK is a reserved word: TIA refuses a variable of this name |
| `END_FOR` | takes it | nothing |  |
| `END_FUNCTION` | refused | error | END_FUNCTION is a reserved word: TIA refuses a variable of this name |
| `END_FUNCTION_BLOCK` | refused | error | END_FUNCTION_BLOCK is a reserved word: TIA refuses a variable of this name |
| `END_IF` | takes it | nothing |  |
| `END_LABEL` | takes it | nothing |  |
| `END_ORGANIZATION_BLOCK` | refused | error | END_ORGANIZATION_BLOCK is a reserved word: TIA refuses a variable of this name |
| `END_REPEAT` | takes it | nothing |  |
| `END_STRUCT` | refused | error | END_STRUCT is a reserved word: TIA refuses a variable of this name |
| `END_TYPE` | refused | error | END_TYPE is a reserved word: TIA refuses a variable of this name |
| `END_VAR` | refused | error | END_VAR is a reserved word: TIA refuses a variable of this name |
| `END_WHILE` | takes it | nothing |  |
| `ENO` | does not compile | error | ENO is the enable of every block: TIA does not find a variable of this name |
| `EXIT` | takes it | nothing |  |
| `FALSE` | refused | error | FALSE is a reserved word: TIA refuses a variable of this name |
| `FOR` | takes it | nothing |  |
| `FUNCTION` | refused | error | FUNCTION is a reserved word: TIA refuses a variable of this name |
| `FUNCTION_BLOCK` | refused | error | FUNCTION_BLOCK is a reserved word: TIA refuses a variable of this name |
| `GOTO` | takes it | nothing |  |
| `IF` | takes it | nothing |  |
| `INT` | refused | error | INT is a reserved word: TIA refuses a variable of this name |
| `LABEL` | takes it | nothing |  |
| `MOD` | takes it | nothing |  |
| `NIL` | takes it | nothing |  |
| `NOT` | takes it | nothing |  |
| `OF` | refused | error | OF is a reserved word: TIA refuses a variable of this name |
| `OK` | takes it | nothing |  |
| `OR` | takes it | nothing |  |
| `ORGANIZATION_BLOCK` | refused | error | ORGANIZATION_BLOCK is a reserved word: TIA refuses a variable of this name |
| `POINTER` | refused | error | POINTER is a reserved word: TIA refuses a variable of this name |
| `PROGRAM` | takes it | nothing |  |
| `REAL` | refused | error | REAL is a reserved word: TIA refuses a variable of this name |
| `REPEAT` | takes it | nothing |  |
| `RETURN` | takes it | nothing |  |
| `S5TIME` | refused | error | S5TIME is a reserved word: TIA refuses a variable of this name |
| `STRING` | refused | error | STRING is a reserved word: TIA refuses a variable of this name |
| `STRUCT` | refused | error | STRUCT is a reserved word: TIA refuses a variable of this name |
| `THEN` | takes it | nothing |  |
| `TIME` | refused | error | TIME is a reserved word: TIA refuses a variable of this name |
| `TIMER` | refused | error | TIMER is a reserved word: TIA refuses a variable of this name |
| `TIME_OF_DAY` | refused | error | TIME_OF_DAY is a reserved word: TIA refuses a variable of this name |
| `TO` | takes it | nothing |  |
| `TOD` | refused | error | TOD is a reserved word: TIA refuses a variable of this name |
| `TRUE` | refused | error | TRUE is a reserved word: TIA refuses a variable of this name |
| `TYPE` | refused | error | TYPE is a reserved word: TIA refuses a variable of this name |
| `UNTIL` | takes it | nothing |  |
| `VAR` | refused | error | VAR is a reserved word: TIA refuses a variable of this name |
| `VAR_INPUT` | refused | error | VAR_INPUT is a reserved word: TIA refuses a variable of this name |
| `VAR_IN_OUT` | refused | error | VAR_IN_OUT is a reserved word: TIA refuses a variable of this name |
| `VAR_OUTPUT` | refused | error | VAR_OUTPUT is a reserved word: TIA refuses a variable of this name |
| `VAR_TEMP` | refused | error | VAR_TEMP is a reserved word: TIA refuses a variable of this name |
| `VOID` | refused | error | VOID is a reserved word: TIA refuses a variable of this name |
| `WHILE` | takes it | nothing |  |
| `WORD` | refused | error | WORD is a reserved word: TIA refuses a variable of this name |
| `XOR` | takes it | nothing |  |

## Standard identifiers of the manual (sections 5.6 to 5.9)

| Word | TIA V21 | Offline check | What it says |
|---|---|---|---|
| `DB1` | takes it | nothing |  |
| `FB1` | refused | error | FB1 is a reserved word: TIA refuses a variable of this name |
| `FC1` | takes it | nothing |  |
| `OB1` | takes it | nothing |  |
| `SDB1` | takes it | nothing |  |
| `SFC1` | takes it | nothing |  |
| `SFB1` | takes it | nothing |  |
| `UDT1` | takes it | nothing |  |
| `T1` | takes it | nothing |  |
| `C1` | takes it | nothing |  |
| `Z1` | takes it | nothing |  |
| `I` | takes it | nothing |  |
| `Q` | takes it | nothing |  |
| `M` | takes it | nothing |  |
| `E` | takes it | nothing |  |
| `A` | takes it | nothing |  |
| `MW10` | takes it | nothing |  |
| `PQW5` | takes it | nothing |  |

## Later names, not in that manual

| Word | TIA V21 | Offline check | What it says |
|---|---|---|---|
| `SINT` | refused | error | SINT is a reserved word: TIA refuses a variable of this name |
| `USINT` | refused | error | USINT is a reserved word: TIA refuses a variable of this name |
| `UINT` | refused | error | UINT is a reserved word: TIA refuses a variable of this name |
| `UDINT` | refused | error | UDINT is a reserved word: TIA refuses a variable of this name |
| `LINT` | refused | error | LINT is a reserved word: TIA refuses a variable of this name |
| `ULINT` | refused | error | ULINT is a reserved word: TIA refuses a variable of this name |
| `LWORD` | refused | error | LWORD is a reserved word: TIA refuses a variable of this name |
| `LREAL` | refused | error | LREAL is a reserved word: TIA refuses a variable of this name |
| `LTIME` | takes it | nothing |  |
| `LTOD` | takes it | nothing |  |
| `LDT` | takes it | nothing |  |
| `DTL` | takes it | nothing |  |
| `WCHAR` | refused | error | WCHAR is a reserved word: TIA refuses a variable of this name |
| `WSTRING` | refused | error | WSTRING is a reserved word: TIA refuses a variable of this name |
| `VARIANT` | takes it | nothing |  |
| `REF_TO` | refused | error | REF_TO is a reserved word: TIA refuses a variable of this name |
| `REGION` | takes it | nothing |  |
| `END_REGION` | takes it | nothing |  |
| `DB_ANY` | takes it | nothing |  |
| `CONSTANT` | refused | error | CONSTANT is a reserved word: TIA refuses a variable of this name |
| `NULL` | refused | error | NULL is a reserved word: TIA refuses a variable of this name |
| `TITLE` | refused | error | TITLE is a reserved word: TIA refuses a variable of this name |
| `VERSION` | refused | error | VERSION is a reserved word: TIA refuses a variable of this name |
| `NAME` | refused | error | NAME is a reserved word: TIA refuses a variable of this name |

## Refused by TIA V21, in neither list

| Word | TIA V21 | Offline check | What it says |
|---|---|---|---|
