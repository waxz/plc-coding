# TIA Portal coverage: what works through Openness, and how far it was tested

Status: 2026-12-29, TIA Portal V21, extension 0.38.0. What follows from it (scope, fallbacks, plan) is in
[architecture.md](architecture.md#scope). Every function of TIA's scripting API is counted in [api-coverage.md](api-coverage.md).

| Mark | Meaning |
|---|---|
| **Live** | run against TIA Portal V21 or PLCSIM Advanced, and the result checked |
| **Partly** | live, with the limit named in the row |
| **Tested** | runs without TIA Portal; tested on this side |
| **Untested** | written, or tested only against the stand-in for `tia.exe` |
| **Refused** | tried live; TIA Portal gives a program no access |
| **Not built** | no command here |

"Files" is a project built from the folder alone. "Copy" is `build --copy-of <original project>`: a copy of the original with
the changed files on top.

**The live projects:** two machine projects (12 and 9 PLCs: S7-1512SP and S7-1200 CPU 1214C V4.2, I-devices up to three levels deep),
and small test projects with an S7-1511 and an S7-1513.

## Hardware and network

| Capability | Read | Files | Copy | Notes |
|---|---|---|---|---|
| **Station and rack** | | | | |
| CPU, signal and communication modules | Live | Live | Live | |
| ET 200SP bus adapter | Live | Refused | Live | cannot be plugged; the station gets the one its CPU comes with |
| IP address, subnet mask | Live | Live | Live | |
| CPU and module settings | Partly | Partly | Live | only those Openness lists. An S7-1200 lists few: six on the CPU itself |
| MRP role and prioritized start-up of the PROFINET interface | Live | Partly | Live | seen refused on an S7-1512SP; named in a warning |
| **Start addresses of modules** (`station io`) | Live | Live | Live | all addresses of 9 PLCs the same as in the original; read back after setting |
| High-speed counters (HSC) | Partly | Partly | Live | addresses only: Openness lists no counting mode, **so files do not hold it** |
| Pulse outputs (PTO/PWM) without an axis | Refused | Refused | Live | the mode is not listed. With an axis, the axis sets it |
| **PROFINET** | | | | |
| Subnet, IO system with its number | Live | Live | Live | |
| IO controller and IO device connections, device number | Live | Live | Live | also with several IO systems of one name |
| I-device mode | Live | Live | Live | |
| **I-device transfer areas, S7-1500 and ET 200SP CPU** | Live | Live | Live | with the addresses on both sides |
| **I-device transfer areas, S7-1200** | Refused | Refused | Live | see [below](#i-device-transfer-areas) |
| I-device transfer areas, S7-1200 G2 | Live | Live | Untested | created on a 1212C G2 in a trial |
| GSDML export of an I-device (`station gsd`) | Live | – | – | shows the size of the transfer areas, not the controller's addresses |
| Drives and remote IO by GSD: controller, number, addresses | Partly | Not built | Live | known issue: `network devices` names many of them after their interface |
| PROFINET device name, topology, update time, IRT | Not built | Not built | Live | comes along in the copy; not compared |
| Multicast (MSI/MSO), PN/PN coupler areas | Untested | Untested | Untested | |
| S7 connections, PROFIBUS, OPC UA client interfaces | Not built | Not built | Untested | |
| Hardware as AutomationML (`station cax-export`, `cax-import`) | Partly | Untested | – | the export of one station named no transfer area; import never tried |
| Stations through a library (`station save`, `load`) | Partly | – | – | the controller's addresses of transfer areas are lost: **do not use for I-devices** |

### I-device transfer areas

`TransferAreas.Create` was tried with an S7-1500 beside it as a control:

| CPU | State | Create | Hardware compile |
|---|---|---|---|
| 1214C V4.2 | empty, I-device mode off | Refused | 0 errors |
| 1214C V4.2 | empty, I-device mode on, connected | Refused | "There is no IO-controller/device address assignment" |
| 1214C V4.2 | configured, its areas made in TIA Portal | Refused | 0 errors |
| 1214C V4.0; 1215C V4.2 to V4.7 | empty | Refused | – |
| 1212C G2 V4.1 | empty | Works | – |
| 1512SP V2.1 | empty, I-device mode on, connected | Works | 0 errors |

- The message is always "The feature is not available at the given object". The configuration is not the cause.
- **The CPU supports the areas:** made in TIA Portal, they work and compile. Openness does not even list them (0 areas).
- **A build from files** keeps the connection, warns "I-device skipped", and does not count this one compile error.

## Technology objects

| Capability | Read | Files | Copy | Notes |
|---|---|---|---|---|
| **`TO_PositioningAxis` V6.0 on S7-1200 V4.2**, pulse output (`technology list`, `set`) | Live | Live | Live | all 198 parameters and the number are the same |
| The same with PROFIdrive or analog drive | Untested | Untested | Untested | |
| `TO_CommandTable` | Untested | Untested | Untested | |
| `PID_Compact`, `PID_3Step`, `PID_Temp` | Untested | Untested | Untested | same command; Siemens' manual lists them |
| Motion objects of an S7-1500 | Untested | Untested | Untested | connections between objects are not text, so they are not saved |
| Export as XML | Not built | – | – | for S7-1200 axes Siemens' manual names firmware V4.4 or newer |
| Drives (Startdrive) | Not built | Not built | Untested | |

## Software

| Capability | Pull | Files | Push | Notes |
|---|---|---|---|---|
| SCL blocks, data blocks, data types (UDT) | Live | Live | Live | |
| LAD and FBD blocks (SimaticML) | Live | Live | Live | |
| Tag tables | Live | Live | Live | an axis may leave one unused tag of TIA's own (`<axis>_Direction`) |
| TIA watch tables | Partly | Live | Live | some are refused by TIA's export |
| Block numbers; numbers of axes | Live | Live | – | |
| Block folders | Live | Partly | – | some data blocks end up on the top level |
| Texts in Chinese and other project languages | Live | Live | – | |
| Instance data of instructions (timers, communication) | Live | Partly | – | TIA may no longer make an old library version and takes a newer one: named in a warning |
| Blocks that are inconsistent in the project | Refused | – | – | TIA exports only compiled blocks: compile first |
| Know-how protected blocks | Refused | – | – | names only; kept by the copy |
| STL sources, software units, SIMATIC SD text | Untested | Untested | Untested | |
| GRAPH, CEM, force tables | Not built | Not built | Not built | |
| Compile hardware and software, messages mapped to the source line | Live | | | |
| Checksums of two projects, PLC by PLC, on the TIA PC | Live | | | software, settings, modules, addresses and technology objects |

## Project

| Capability | State | Notes |
|---|---|---|
| New, open, save, close, archive, retrieve | Live | not while the project is open in the TIA window |
| Copy with only changed files imported (`build --copy-of`) | Live | 12 PLCs, 30 device interfaces and 234 addresses the same |
| Several PLCs in one project, or one PLC of it | Live | |
| Project languages, simulation support | Live | |
| Backup before a change | Live | |
| HMI, safety (F) programs | Not built | HMIs come along in a copy; not compared. Safety is for people only |
| Project users (UMAC), multiuser, project server | Not built | git on the files instead |

## Verification without a PLC, and online

| Capability | State | Notes |
|---|---|---|
| Offline check of SCL, LAD/FBD, types, tags, addresses (`sclang`) | Partly | own checker, not TIA's compiler. On machine projects it reports errors that TIA does not (next row) |
| Completion, signatures, references, symbols, call hierarchy | Tested | no rename |
| Run and test the program without TIA (`softplc`) | Partly | the test projects run, with a sanitizer and a profiler. **Of the 21 PLCs of the two machine projects, 17 pass the offline check; TIA refuses the other 4 too** (2026-12-29). Few have a main program to run: TIA did not export `Main` where it was not compiled |
| Scan for devices, CPU state, start and stop | Live | PLCSIM Advanced; start and stop only there |
| **Download**, after a person confirms | Live on PLCSIM | **a real PLC not yet** |
| Upload from a device | Live on PLCSIM | into a new project |
| Test scripts over OPC UA and S7 | Live on PLCSIM | |
| Watch tables, trends, writing after confirmation, values beside the code | Live | |
| Compare the project with what the PLC runs (`compare-online`) | Untested | in the extension; no live run is recorded |
| Diagnostics buffer, trace, breakpoints, force jobs | Not built | |
| Assign a PROFINET name or IP to a device, firmware, memory card | Not built | commissioning: in TIA Portal |

## Keeping this list true

- A row says **Live** only after a run against TIA Portal or PLCSIM whose result was read back.
- With a new TIA version, CPU family or firmware, try the rows again: what Openness allows depends on all three.
- Use a control: a refused call proves nothing until the same call works on a CPU that supports it.
