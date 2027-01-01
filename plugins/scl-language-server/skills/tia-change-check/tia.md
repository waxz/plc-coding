# From the files to TIA Portal and the PLC

The files are the source. They go one way: **files → TIA project → PLC**. What a person changed in TIA Portal comes back with a compare, where the person merges it.

## The workflow

| | Call | It ends when |
|---|---|---|
| 1. Where does it stand? | `project_status` | you know the PLC, its address and the TIA project |
| 2. Does the PLC run these files? | `check_source_version` | takes a second, and answers only for a program that has a source version |
| 3. What differs? | `compare_with_tia` | takes minutes; names the objects. Needed when step 2 can't answer, or when something may have been changed in TIA Portal |
| 4. Change and check | your file tools, `check_file`, `verify` | `verify` passes |
| 5. Bring it to the PLC | `deploy`, **only when the person asked for it** | it compares before and after by itself: no compare of your own is needed first |
| 6. Follow it | `deploy_status`, until its state is "ended" | "waiting": a person has to answer. Say so, and go on asking for the status |
| 7. Is it right on the PLC? | `read_values` with the source "plc" | the values are what the change was for. Reading only |

What a person does, and nobody else: answers every confirmation, merges what changed on both sides, downloads hardware, loads a PLC for the first time, switches a CPU to STOP or RUN.

## The result

- **`deployed: true`** means that files, TIA project and PLC were compared afterwards and agree. Nothing less is a success: report `why` as it stands.
- **The source version** is a checksum of the sources inside the PLC's program. "same": the PLC runs what was pushed from these files. "different": other files, or the download is missing. "not read" says nothing about the program.
- It doesn't see a block that somebody changed in TIA Portal and downloaded from there. `compare_with_tia` does.
- A program without one: the person adds it with **Source version…** at the top of **Project**. Don't write those two blocks yourself, nor the checksum in them.

## When it stops

| It says | Then |
|---|---|
| the TIA project was changed too | `show_in_editor` with `compare_with_tia`; the person merges. Don't make your file like TIA's to get past it |
| the TIA project no longer has some objects | the person decides there: write them back, or delete the files |
| a push does not compile | nothing was saved. Fix the files from the findings, `verify`, and ask before the next deploy |
| data blocks would be reset | the structure of a block changed, so its values go back to the start values. The person decides: setpoints and counters are lost |
| the PLC could not be compared | TIA compares only at the address the project holds for that PLC. The person checks the address |
| a setting of the CPU is missing (OPC UA, PUT/GET, an S7 connection) | the person sets it in **PLC Settings** and downloads the hardware: a deploy brings software only |

## Lessons learned with TIA V21 and PLCSIM Advanced

- **TIA lays sources out in its own way** (`TON` becomes `TON_TIME`, attributes and a version are added). After a push the files hold TIA's text. That is the same program: don't change it back.
- **A download in RUN leaves the values of data blocks as they are.** A new start value doesn't show until the CPU restarts. A program that runs its steps once needs STOP and RUN before it is read again.
- **One address, one program.** Deploying another folder or PLC to the same address replaces what was there.
- **S7 reads only data blocks without optimized access**, by number: the numbers come from TIA, with a compare or push. OPC UA reads by name.
- **The simulation is a first check.** When the PLC and the simulation differ, the PLC is right until shown otherwise; report it.
