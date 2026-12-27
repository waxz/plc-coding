# Bridge test case: SCL, LAD and an OB on PLCSIM, driven over OPC UA

First run 2026-12-27, through the HTTP bridge and Cloudflare: deployed to PLCSIM Advanced V8, and all 13 steps of `motor_test.txt` passed.

| Block | Language | Does |
|---|---|---|
| `src/Motor.scl` | SCL function block | start/stop latch; speed ramps +5 per cycle to the setpoint, −20 when stopped |
| `src/Motor_DB.db` | instance DB | of `Motor` |
| `src/Cmd.db`, `src/Status.db` | global DBs | commands in; the lamp out |
| `blocks/Lamp.xml` | LAD function (SimaticML) | one network: `"Motor_DB".running` → coil `"Status".lamp` |
| `src/Cycle.scl` | SCL OB (program cycle) | calls `"Motor_DB"` and `"Lamp"` |

## Run it

1. **Make a project whose CPU matches the PLCSIM instance.** Type and firmware must fit: the instance here simulates a CPU 1511-1 PN. V2.9 needs passwords for confidential configuration data before OPC UA compiles, so V2.6 was used:
   ```python
   tia.create_project(r"C:\Projects\TIA", "BridgeTest1511v26")
   tia.add_device("OrderNumber:6ES7 511-1AK02-0AB0/V2.6", "PLC1")
   tia.plc("PLC1").set_ip("192.168.10.20")                                   # the instance's address
   tia.run("device", "attribute", "OpcUaServer", "true", "--device", "PLC1")
   tia.run("device", "attribute", "OpcUaPurchasedLicense", "1", "--device", "PLC1")   # else the hardware compile fails
   tia.set_simulation(True)
   ```
2. **Pull, copy the program in, push** (`Cycle.scl` last, after the blocks it calls exist):
   ```bash
   python -m plcc pull ~/plc/bt --project 'C:\Projects\TIA\BridgeTest1511v26\BridgeTest1511v26.ap21' --via https://<bridge>
   cp src/{Cmd.db,Status.db,Motor.scl,Motor_DB.db} ~/plc/bt/software/PLC1/src/; mkdir -p ~/plc/bt/software/PLC1/blocks; cp blocks/Lamp.xml ~/plc/bt/software/PLC1/blocks/
   python -m plcc push ~/plc/bt
   cp src/Cycle.scl ~/plc/bt/software/PLC1/src/
   ```
3. **Deploy to PLCSIM.** In "TCP/IP Single Adapter" mode on Loopback, the interface is Windows' loopback adapter:
   ```bash
   python -m plcc deploy ~/plc/bt --device PLC1 --interface "Microsoft KM-TEST Loopback Adapter" \
       --hardware --allow-stop --trust-plc --answer ResetModule=DeleteAll --answer OverwriteSystemData=Overwrite
   ```
4. **Test:**
   ```bash
   python -m bridge test https://<bridge> --address 192.168.10.20 motor_test.txt
   ```

`ResetModule=DeleteAll`, `OverwriteSystemData=Overwrite` and `--trust-plc` are right for a simulator. For a real PLC, the person confirming at the PC sees them in the confirmation window.
