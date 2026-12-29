# Files and blocks

One block for each file, named after the block. All text is UTF-8. After a change, `verify`.

| File | Holds |
|---|---|
| `Name.scl` | an OB, FB or FC in SCL |
| `Name.db` | a data block, also an instance DB |
| `Name.udt` | a PLC data type |
| `blocks/Name.xml` | a LAD or FBD block, as TIA Portal exports it |
| `tags/Table.xml` | a tag table, as TIA Portal exports it |

**Several PLCs:** `plc-project.json` lists them, each with its own folder; `project_status` shows them. A block belongs to the PLC whose folder holds it. Folders under `shared/` or `libraries` are used by more than one PLC: a change there changes all of them. A PLC has only the library blocks it imports (`blocks` of the library's entry); an error `"X" is not imported` means that a person has to tick it on the Shared Libraries page.

## Templates

An FB keeps its values in an instance DB. Local names carry `#`, global names stand in quotes.

```scl Motor.scl
FUNCTION_BLOCK "Motor"
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
   VAR_INPUT
      start : Bool;
      stop : Bool;
   END_VAR
   VAR_OUTPUT
      running : Bool;
   END_VAR
   VAR
      delay {InstructionName := 'TON_TIME'; LibVersion := '1.0'} : TON_TIME;
   END_VAR
BEGIN
   #delay(IN := #start AND NOT #stop, PT := T#200ms);
   #running := (#delay.Q OR #running) AND NOT #stop;
END_FUNCTION_BLOCK
```

```scl Motor_DB.db
DATA_BLOCK "Motor_DB"
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
"Motor"

BEGIN

END_DATA_BLOCK
```

```scl Setpoints.udt
TYPE "Setpoints"
VERSION : 0.1
   STRUCT
      speed : Real;
      enable : Bool;
   END_STRUCT;

END_TYPE
```

```scl Cmd.db
DATA_BLOCK "Cmd"
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
   VAR
      start : Bool;
      stop : Bool;
      wanted : "Setpoints";
   END_VAR
BEGIN

END_DATA_BLOCK
```

```scl Limit.scl
FUNCTION "Limit" : Real
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
   VAR_INPUT
      value : Real;
      highest : Real;
   END_VAR
BEGIN
   #Limit := MIN(IN1 := #value, IN2 := #highest);
END_FUNCTION
```

The CPU calls only OBs, so a new FB or FC does nothing until an OB, or a block that an OB calls, calls it. TIA takes an OB's number from its name: `Main` is OB1 (every cycle), `Startup` is OB100, `Cyclic interrupt` is OB30.

```scl Main.scl
ORGANIZATION_BLOCK "Main"
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
BEGIN
   "Motor_DB"(start := "Cmd".start, stop := "Cmd".stop);
   "Cmd".wanted.speed := "Limit"(value := "Cmd".wanted.speed, highest := 1500.0);
END_ORGANIZATION_BLOCK
```

## Before you change something

- **Look for its uses first,** with `find_symbol`: a member, parameter, tag or data type may be used in other SCL files and in LAD `.xml`.
- **LAD and FBD `.xml`:** change operands and wiring of a file that TIA exported; don't write one from nothing. The rules are in the guide `fixes`.
- **Existing data blocks:** another structure means that TIA sets the block's values back at the next download. Say so to the person.
- Keep names, numbers and comments that you were not asked to change.
