# Two PLCs and shared libraries

`north/` and `south/` each hold the source code of one PLC. Both use `shared/scale`; only `south` also has the
library `tcpstd` that comes with PLC Proof. `plc-project.json` says so.

Open this folder in the editor and press **Verify**, or the check mark on one PLC.
