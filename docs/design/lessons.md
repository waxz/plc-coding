# Lessons learned

What went wrong, or was measured, while programs were written, pushed, loaded and compared with TIA Portal V21 and a CPU 1511-1 PN in PLCSIM Advanced, and what the tools do since. For an AI's work the short form is in [`vscode/guide/tia.md`](../../vscode/guide/tia.md).

## TIA Portal and the PLC

| What we saw | What follows |
|---|---|
| A download was reported as done, and the PLC still ran something else | A download is a success only when files, TIA project and PLC were compared afterwards. The same comparison comes before it |
| Several buttons deployed or downloaded, each with other checks | One Deploy panel for everything that goes to a PLC |
| TIA compares and loads at the address in the project, whatever address is chosen | A load is refused when the two addresses differ |
| Two folders deployed to one address replace each other | The panel's first line says which PLC goes to which address |
| TIA writes a source in its own layout, so a checksum of the file as it was sent is wrong after the push | The checksum is made after the compile, from the text TIA gives back, and the file gets that text |
| A download in RUN keeps the values of data blocks | The checksum in the PLC is written by an OB, not given as a start value |
| A changed data block structure can be loaded only with all its values reset | The download stops before anything is loaded, and asks |
| OPC UA, PUT/GET and S7 connections belong to the hardware | **PLC Settings** changes them together, and they need a hardware download |
| `PUT` and `GET` of a PLC need an S7 connection; **PUT/GET access** only lets others in | Both are in PLC Settings, and are named apart |
| S7 reaches only data blocks without optimized access, by number | Names become addresses from the files and TIA's numbers. A block that was edited and not deployed is refused, not read at a wrong address |
| For `%MW50` without a tag, TIA makes one named `Tag__<number>` | It is left out of comparisons, and the address goes back into the source |
| With LF line ends TIA reports each line one too low; without a byte order mark it loses characters that are not ASCII | Sources are sent with CRLF and a byte order mark |
| A program that runs its steps once gave other values after a download or a write to its step | STOP and RUN before it is compared |

## The simulation against a CPU

- **The CPU is right until shown otherwise.** Status codes for refused and lost connections, and Modbus exceptions, were changed in softplc after the comparison. [COVERAGE](../../softplc/COVERAGE.md) says for each instruction whether a CPU confirmed it.
- **Generated probe projects beat documents** for what TIA accepts: the [reserved words](../reserved-words.md) come from TIA's own refusals.
- **A stand-in is not TIA.** Tests with a stand-in find mistakes in our code, not in what we assume about TIA. What was tried only there is said to be so.

## People, AI and confirmations

- **Everything automatic except the decision.** Check, test, compare, push, compile, load and compare again are one job, and the person answers once, with the objects, the project and the address in view.
- **A confirmation is never answered by a program.** Freeing writes is a person's decision too, and it is shown as long as it holds.
- **Show a button where it is looked for.** Source version… was at the end of the PLC section, and only there once a PLC was chosen: it was not found. It is at the top of **Project** now, always.
- **Say what was not checked.** "Not read" is neither the same nor different.

## Building and testing

- **An installed build is not the running one.** A window runs the old code until it is reloaded, and the bridge until it is restarted. So each build has its own version, the installer asks the editor which one it has, and **Version** compares window, installation and bridge.
- **Too many editor tests at once fail for no fault of the code:** programs don't start, files are locked. At most three together, never beside an install.
- **Run the package, not only the sources.** A module that was left out of a package was found only when it did not start.

## Open

- The source version went through TIA Portal V21 to PLCSIM Advanced once, on 2027-01-01, with `examples/communication`: files, last push and PLC gave the same checksum, read over OPC UA. Over S7 it was read from the simulation only.
- S7 as a source of the Monitor was compared with OPC UA on PLCSIM, directly (56 values, all equal). Through the bridge it was tried with a test server only.
