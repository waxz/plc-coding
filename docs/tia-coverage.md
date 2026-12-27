# TIA Portal workflow coverage of the VS Code extension

Version 0.6.0. **Yes**: in the extension. **Viewer**: in the project viewer tab (the web UI).
**CLI**: only `tia.exe` or the Python package. **No**: not available here.

"Checked" says how far it was verified: *live* = run against TIA Portal or PLCSIM Advanced,
*code* = written, not run.

| TIA Portal workflow step | Here | Checked | Limits |
|---|---|---|---|
| **1. Project** | | | |
| Open an existing project | Yes | live | not while it is open in the TIA window |
| New project, retrieve, archive, upgrade | CLI | earlier CLI tests | |
| Back up before a change | Yes | live | automatic on push and tag save |
| **2. Hardware** | | | |
| Scan accessible devices | Yes | live (PLCSIM) | needs Npcap |
| Assign IP address or PROFINET name to a device, flash LED | No | | |
| Add a device | CLI | earlier CLI tests | |
| Modules, IP address, some CPU settings | Viewer | earlier | no graphical device view |
| Network and topology view, PROFINET IO assignment | No | | |
| **3. Program** | | | |
| SCL, data blocks, data types | Yes | live | pull, edit, push |
| STL | Yes | code | as source text |
| LAD, FBD, GRAPH, CEM | No | | not pulled |
| Protected blocks | No | | |
| Highlighting, live errors, go to definition, outline | Yes | live | own checker, not TIA's compiler |
| Completion, rename, find all references, cross-reference list | No | | |
| Call structure, dependency view, assignment list | No | | |
| Reusable blocks | Yes | live (TCP) | a folder, not TIA global libraries; MQTT never run |
| Compile | Yes | live | software; hardware is compiled on download |
| **4. Tags** | | | |
| Tag tables: view, add, edit, delete | Viewer | earlier | page “PLC tags” lists them all |
| User constants, Excel import and export | No | | |
| **5. Online** | | | |
| Download to device | Yes | live on PLCSIM (hardware and software) | the two software-only choices: code |
| Upload from device | Yes | live (bridge) | into a new project; for PLCSIM, simulation support is switched on in it |
| Start, stop, restart CPU | Yes | live on PLCSIM | PLCSIM Advanced only |
| Memory reset, set clock, firmware, memory card | No | | |
| CPU state | Yes | live | |
| Go online: compare offline and online | Partly | Compare in the extension: TIA Source files ↔ project | Nothing is compared with what the PLC runs |
| Diagnostics buffer, device diagnostics | No | | |
| **6. Test** | | | |
| Watch table | Viewer | live in the web UI | PUT/GET, standard-access blocks |
| Modify a value | Viewer | earlier | |
| Force | Viewer | earlier | repeated writes, not a CPU force job |
| Trends | Viewer | earlier | |
| Trace | No | | |
| Values beside the code (monitor on), breakpoints | No | | |
| Create PLCSIM instances | No | | |
| **7. Other** | | | |
| HMI (WinCC), Safety, drives (Startdrive) | No | | |
| Users, protection, know-how protection | No | | |
| Multiuser | No | | git on the pulled files instead |

## What to add next

1. **Diagnostics buffer** and **compare offline / online**: the two things missed first when a
   download does not behave.
2. **Values beside the code**, from the same connection as the watch table.
3. **Assign IP and name** to a scanned device (DCP), so a new device needs no TIA window.
4. **Start / stop of a real S7-1500** through its web server API (needs a web server user).
5. **Completion, references, rename** in the editor.
