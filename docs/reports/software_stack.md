# Software stack for a safety-first PLC assistant: what each piece is good for

Researched 2026-12-27 from public documentation, release notes and the GitHub API. No tool was installed or tested. Where a line is our own judgement rather than a documented fact, it says **(our view)**.

The question for each piece: does it help a human programmer get **evidence before a change reaches the machine**, without the AI ever downloading to a PLC?

## Summary

| Layer | Tool | Licence | State (Dec 2026) | Fit for our plan |
|---|---|---|---|---|
| Engineering API | TIA Portal Openness | Siemens, with TIA Portal | V21 out, V21.1 shipping Nov–Dec 2026; V21 has breaking API changes | **Core.** Only supported way to export, import (SimaticML), compile and drive PLCSIM from code |
| In-IDE UI | TIA Portal Add-In | Siemens, with TIA Portal | Built with Visual Studio 2019/2022 or VS Code; packaged as `.addin` | **Core for the human loop.** The programmer reviews and accepts inside TIA Portal; permissions are shown to the user |
| Siemens alternative | SIMATIC AX | Siemens, subscription | S7-1500 and, since June 2026, S7-1200 G2; XLad ladder added | **Watch.** Git, packages (Apax) and unit tests (AxUnit) built in; a different IDE from TIA Portal |
| Open IEC compiler | MatIEC (beremiz/matiec) | GPL-3.0 | Active (commits Nov 2026) | **Optional pre-check** for portable ST logic; not a Siemens SCL compiler |
| | sm1820/matiec | GPL-3.0 | **Last push March 2021** | Do not use; take the Beremiz repo instead |
| | RuSTy (PLC-lang/rusty) | LGPL-3.0 | v1.0.9, Nov 2026 | Alternative ST front end (LLVM); same SCL caveat |
| Open PLC IDE + runtime | Beremiz | IDE GPLv2+, Python runtime LGPLv2+, C++ runtime GPLv3+ | v1.6.2, Nov 2026 | **Test bench:** run portable logic on Linux against our plant simulator; has a CLI |
| Data collection | Apache PLC4X | Apache-2.0 | **v1.0.0, Sept 2026** | **Good** for logging tests: S7 (PUT/GET), OPC UA (better S7-1500 support in 1.0), Modbus, more |
| SCADA / HMI | FUXA | MIT | v1.3.6, Nov 2026, very active | **Good** for a quick test or FAT dashboard: S7, OPC UA, Modbus, MQTT and more |
| | PyScada | AGPL-3.0 | Last release July 2024 | Weak fit: no S7 driver listed; AGPL for anything served |
| GUI tools | EEZ Studio | GPL-3.0 (generated code is the user's) | v0.30.0, Dec 2026 | **Not SCADA.** LVGL GUI designer and SCPI instrument automation |
| | Slint | GPL-3.0, or royalty-free (desktop/mobile/web, with attribution), or paid (embedded) | v1.19.1, Nov 2026 | **Not SCADA.** A GUI toolkit for building our own app |

## 1. TIA Portal Openness and Add-Ins

**What it is.** Openness is the .NET API (`Siemens.Engineering`) that scripts TIA Portal. It can open projects, export and import blocks as SimaticML XML, compile, and work with PLCSIM. Add-Ins are C# extensions that run inside TIA Portal and use the same API.

**Facts.**
- NuGet packages track TIA versions (20.* for V20, 21.* for V21). V21 introduces **breaking changes** in the Openness API, so code must be built per TIA version.
- Siemens says V21.1 decouples the installed software from the licence ("buy features rather than versions"), with download from end of November 2026.
- Add-Ins depend on Openness being installed. The DLL is packaged as `.addin` with `Siemens.Engineering.AddIn.Publisher.exe`, and an Add-In Tester runs it without installing.
- The Add-Ins task card shows each add-in's description and **required permissions**. We did not find the full permission list publicly; it is in the Add-In Development Tools manual on the TIA Portal media.
- PLCSIM Advanced has its own API and, over the virtual Ethernet adapter (not the Softbus), an OPC UA server; reports say only without security, logging on as guest or anonymous.

**For our plan (our view).**
- Openness is the only route to the real compiler, so the "compile gate" depends on it.
- An Add-In is the natural place for the **human approval step**: the programmer sees the diff, the compile result and the simulator evidence, and accepts or rejects it inside TIA Portal. Download stays a manual TIA action.
- Risks: Windows-only, a TIA licence on every machine, and an API that breaks between major versions.

## 2. Open IEC 61131-3 compilers: MatIEC, Beremiz, RuSTy

**What they are.**
- **MatIEC** translates IEC 61131-3 (ST, IL, SFC) into C.
- **Beremiz** is an IDE built around it: graphical editors (LD and FBD via PLCopen XML), HMI tools, a CLI, and runtimes for Linux and Windows.
- **RuSTy** is a newer ST compiler built on LLVM.

**Facts.**
- The repository named in the request, **sm1820/matiec, has not changed since March 2021**. The maintained MatIEC is **beremiz/matiec**, with fixes as recent as November 2026 (STRING and TIME conversions, VAR_EXTERNAL).
- Beremiz v1.6.2 (November 2026) has CI tests and a CLI that builds a PLC program and controls the runtime from a script.

**For our plan (our view).**
- **Siemens SCL is not IEC ST.** It differs in several ways:
  - `#` locals and `"DB".tag` access;
  - `REGION`;
  - Siemens system instructions and data types;
  - optimized blocks.

  So MatIEC or RuSTy cannot replace the TIA compile. Use them only for logic written in a portable ST subset, or for a fast first syntax and type check before the real compile.
- Beremiz is useful as a **free, Linux-side test bench**: run a portable version of a sequence against our plant simulator in CI, without a Siemens licence. Evidence from it is **not** evidence about the Siemens program, so the final run must still be PLCSIM.
- The licences are fine for internal tools. If we ship MatIEC or Beremiz inside a product, GPL applies.

## 3. Data collection: Apache PLC4X

**What it is.** It is a set of protocol drivers behind one API. Java is the most complete version; Go, C and Python are partial.

**Facts.**
- **v1.0.0 (September 2026)** added:
  - OPC UA browse and structured values, with "improved Siemens S7-1500 support";
  - subscriptions emulated by polling for Modbus, EtherNet/IP and others;
  - a reworked connection cache;
  - new UMAS and Mitsubishi SLMP drivers.
- The S7 driver uses PUT/GET (S7comm). On S7-1200 and S7-1500 this needs "Permit PUT/GET" enabled and works on **non-optimized** data blocks. We found no evidence of S7comm-plus (optimized access) support.

**For our plan (our view).**
- **Prefer OPC UA** to talk to an S7-1500 or PLCSIM Advanced. It avoids enabling PUT/GET, which weakens the controller's protection.
- PLC4X can **record the signals of a test run** (PLCSIM to plant simulator) as evidence logs. It is read-mostly; any write path must stay limited to the simulator.
- On the Python side, PLC4X Python is partial, so `asyncua` (OPC UA) or `python-snap7` are simpler for a first proof of concept.

## 4. SCADA and HMI: FUXA, PyScada, EEZ Studio, Slint

These four are not the same kind of thing. Only FUXA and PyScada are SCADA.

- **FUXA** (MIT, Node.js and Angular, about 5,400 GitHub stars, v1.3.6): web-based SCADA, HMI and dashboards.
  - Drivers: Siemens S7 (via node-snap7), OPC UA, Modbus, BACnet, MQTT, EtherNet/IP, ADS, MELSEC and more.
  - **Our view:** the quickest way to give a FAT witness a live view of the simulated plant and PLC tags. The MIT licence is easy.
- **PyScada** (AGPL-3.0, Django): HTML5 HMI with Modbus, OPC UA, BACnet and others, but **no S7 driver listed**. The last release was July 2024.
  - **Our view:** skip, unless we want a Python and Django stack; the AGPL licence also covers anything served over a network.
- **EEZ Studio** (GPL-3.0; code it generates belongs to the user): a low-code designer for LVGL embedded GUIs and desktop dashboards, plus SCPI instrument automation (EEZ Flow).
  - **Our view:** useful for test-bench instruments or a small panel, not for plant SCADA.
- **Slint** (Rust, with C++, JavaScript and Python bindings): a declarative GUI toolkit.
  - It is free under GPL-3.0, or under a royalty-free licence for desktop, mobile and web apps that credit Slint. **Embedded products need a paid licence.**
  - **Our view:** a candidate if we later build our own review desktop app outside TIA Portal; not a SCADA.

## Suggested minimal stack (our view)

1. **TIA Openness** for export, import and compile, plus a **TIA Add-In** for the programmer's review and approval. The AI never downloads.
2. **PLCSIM Advanced** (its API and OPC UA) coupled to **our plant simulator**: the evidence run.
3. **PLC4X or asyncua** to record the run's signals into an evidence log.
4. **FUXA** for a live view during virtual FAT.
5. Optional: **Beremiz/MatIEC** in CI, for portable ST logic and quick checks only.
6. Watch **SIMATIC AX**: it already has git, packages and unit tests, which overlaps with our verification idea.

## Open questions to check hands-on
- What the Add-In permission model allows and blocks (from the Development Tools manual).
- Whether the PLCSIM Advanced OPC UA server is stable enough for long test runs; one 2025 report describes a crash.
- How much real project SCL a portable subset can cover.
- The licence cost of Openness, PLCSIM Advanced and the Add-In tools under the V21.1 feature licensing.

## Sources
- TIA Portal V20 licensing: https://docs.tia.siemens.cloud/r/en-us/v20/installation/licensing/handling-licenses-and-license-keys
- Openness Extensions NuGet (V21 breaking changes): https://www.nuget.org/packages/Siemens.Collaboration.Net.TiaPortal.Openness.Extensions/
- V21.1 licensing press release: https://press.siemens.com/global/en/node/7501
- Add-In basics (V21): https://docs.tia.siemens.cloud/r/it-it/v21/introduzione-al-tia-portal/ampliamento-delle-funzioni-di-tia-portal-tramite-add-ins/nozioni-di-base-sugli-add-ins
- Add-In build package: https://feed.nuget.org/packages/Siemens.Collaboration.Net.TiaPortal.AddIn.Build
- Openness overview: https://assets.new.siemens.com/siemens/assets/api/uuid:0fdd52a4-c384-4e55-a89d-ba9181d17fc7/tia-openness.pdf
- PLCSIM Advanced function manual: https://cache.industry.siemens.com/dl/files/578/109955578/att_1267815/v1/s7-plcsim_advanced_function_manual_en-US.pdf
- PLCSIM Advanced OPC UA forum report (2025): https://support.industry.siemens.com/forum/cl/en/post/1260248
- SIMATIC AX: https://www.siemens.com/en-gb/products/simatic-ax/logic-control-engineering/ and https://press.siemens.com/global/en/pressrelease/siemens-expands-accessibility-software-defined-automation-simatic-ax
- Beremiz: https://beremiz.org/ and https://github.com/beremiz/beremiz
- MatIEC: https://github.com/beremiz/matiec and https://github.com/sm1820/matiec
- RuSTy: https://github.com/PLC-lang/rusty
- PLC4X S7 driver: https://plc4x.apache.org/plc4x/latest/users/protocols/s7.html; 1.0.0 release notes: https://linuxpackages.cs.utah.edu/plc4x/1.0.0/RELEASE_NOTES
- FUXA: https://github.com/frangoteam/FUXA
- PyScada: https://github.com/pyscada/PyScada
- EEZ Studio: https://github.com/eez-open/studio
- Slint licence: https://raw.githubusercontent.com/slint-ui/slint/HEAD/LICENSE.md
