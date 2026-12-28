# Example: a motor (SCL FB), a lamp (LAD FC) and an OB

The blocks plc-coding ran on PLCSIM Advanced on 2026-12-27, where `motor_test.txt` passed 13/13. The data types, the tag table and the four tag lines in `Cycle` were added since and have run on softplc only.

```
python -m softplc check examples/bridge-test
python -m softplc test  examples/bridge-test examples/bridge-test/motor_test.txt
python -m softplc test  examples/bridge-test examples/bridge-test/tags_test.txt
python -m softplc serve examples/bridge-test --port 4841
```

| File | Language | Does |
|---|---|---|
| `src/Motor.scl` | SCL function block | start/stop latch; speed ramps +5 per cycle to the setpoint, −20 when stopped |
| `src/Motor_DB.db` | instance DB | of `Motor` |
| `src/typeMotorCmd.udt`, `src/typeMotorStatus.udt` | data types (UDT) | what the two DBs hold |
| `src/Cmd.db`, `src/Status.db` | global DBs of those types | commands in; the lamp out |
| `tags/IO.xml` | tag table (SimaticML) | `StartButton` %I0.0, `StopButton` %I0.1, `RunLamp` %Q0.0, `SpeedOut` %QW2 |
| `blocks/Lamp.xml` | LAD function (SimaticML, as TIA exports it) | `"Motor_DB".running` → coil `"Status".lamp` |
| `src/Cycle.scl` | SCL OB (program cycle) | calls `"Motor_DB"` (commands or buttons) and `"Lamp"`, writes the two output tags |
