# References probe

Made by `python workbench/python/references_probe.py`: don't edit.

Which uses of `REF_TO` does TIA Portal take? One block for each.

1. Open this folder in the editor.
2. Run **PLC Proof: Make a TIA Project from the Sources…**. It makes a new project `ReferencesProbe_<time>` and reports each block TIA refuses. No other project is changed, and nothing is downloaded.
3. A refused block is an answer, not a fault: the report saying that the project does not compile is expected.

| Block | Asks about |
|---|---|
| `R_FC_Temp` | a temporary of an FC |
| `R_FC_Output` | an output of an FC |
| `R_FC_InOut` | an in-out of an FC |
| `R_FC_Result` | the value of an FC |
| `R_FB_Temp` | a temporary of an FB |
| `R_FB_Static` | a static of an FB |
| `R_FB_Input` | an input of an FB |
| `R_OB_Temp` | a temporary of an OB |
| `R_DB_Member` | a member of a data block |
| `R_Type_Member` | a member of a PLC data type |
| `R_Type_Itself` | a data type that refers to itself |
| `R_Array_Of` | an array of references |
| `R_To_Array` | a reference to an array |
| `R_To_Bool` | a reference to a Bool |
| `R_To_String` | a reference to a String |
| `R_To_Reference` | a reference to a reference |
| `R_Of_Temp` | REF of a temporary |
| `R_Of_Input` | REF of an input |
| `R_Of_Static` | REF of a static |
| `R_Of_Standard` | REF into a data block with standard access |
| `R_Of_Tag` | REF of a memory address |
| `R_Write_Through` | writing through ^ |
| `R_Null` | NULL, and a comparison with it |
| `R_Equal` | comparing two references |
| `R_Wrong_Type` | a reference to an Int from a Word |
| `R_No_Caret` | a reference as a value, without ^ |
| `R_Attempt` | ?= from a Variant |
