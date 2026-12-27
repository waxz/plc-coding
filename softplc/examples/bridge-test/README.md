# Example: a motor (SCL FB), a lamp (LAD FC) and an OB

The same blocks plc-coding ran on PLCSIM Advanced on 2026-12-27, where `motor_test.txt` passed 13/13.

```
python -m softplc check examples/bridge-test
python -m softplc test  examples/bridge-test examples/bridge-test/motor_test.txt
python -m softplc serve examples/bridge-test --port 4841
```

| File | Language | Does |
|---|---|---|
| `src/Motor.scl` | SCL function block | start/stop latch; speed ramps +5 per cycle to the setpoint, −20 when stopped |
| `src/Motor_DB.db` | instance DB | of `Motor` |
| `src/Cmd.db`, `src/Status.db` | global DBs | commands in; the lamp out |
| `blocks/Lamp.xml` | LAD function (SimaticML, as TIA exports it) | `"Motor_DB".running` → coil `"Status".lamp` |
| `src/Cycle.scl` | SCL OB (program cycle) | calls `"Motor_DB"` and `"Lamp"` |
