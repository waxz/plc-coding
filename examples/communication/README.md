# The communication instructions, each with a real partner

TCP, UDP, S7 and Modbus between a PLC and a PC. The PLC repeats every exchange by itself and counts the good ones in its instance data block; [`softplc/partner.py`](../../softplc/partner.py) on the PC is the other side. It works the same with a PLC, with PLCSIM Advanced and with the simulation.

| Block | Instructions | Partner on the PC |
|---|---|---|
| `ActiveTcp` | `TCON` `TSEND` `TRCV` `TDISCON` as a client | a server on port 2010: four bytes come back in reverse order |
| `PassiveTcp` | the same as a server on the PLC's port 2020 | two clients, one after the other |
| `CompactSend` | `TSEND_C` | a server on port 2011 |
| `CompactReceive` | `TRCV_C` | a server on port 2013 that sends |
| `Datagrams` | `TUSEND` `TURCV` from the PLC's port 2022 | UDP port 2012 |
| `S7Link` | `PUT` `GET` | snap7's S7 server on port 102, with DB10 |
| `ModbusServer` | `MB_SERVER` on the PLC's port 2502 | pymodbus's client |
| `ModbusClient` | `MB_CLIENT` | pymodbus's server on port 2503 |

In each instance data block: `good` and `bad` count, `status` is that of the last error. 16#FFFF there means that no answer came.

`SourceVersion` and `WriteSourceVersion` are the extension's: the checksum of these sources, which the PLC can be asked for.

## In the simulation

From `softplc/`: `python partner.py`. It runs the program in both backends, with the partner at 127.0.0.1.

`tests/communication/idle.txt` only checks that the program stays quiet when it is switched off: a test script has no partner.

## On PLCSIM Advanced or a PLC

**Use a PLC that holds nothing you need:** the download replaces its program, `Main` included.

1. **The PC's address** is in `src/Partner.db`, as four bytes. It has to be the one the PLC reaches: `partner.py` says so when it is another one.
2. **The PLC:** its PROFINET interface has the hardware identifier 64 here, as a CPU 1511-1 PN gives it. The OPC UA server is on, as for [`instructions`](../instructions/README.md).
3. **For `PUT` and `GET` only:** in the extension, the button **PLC Settings** in the TIA Portal panel, add an S7 connection with the PC's address and the ID 100, then download the hardware. Or in TIA Portal, network view: an S7 connection from this CPU to an unspecified partner at that address, with the local ID 16#100. **Enable PUT/GET** is something else: it lets others access this PLC. Without the connection they give the status 1, and `partner.py` leaves them out.
4. Deploy, and set the PLC to RUN.
5. From `softplc/`: `python partner.py --against opc.tcp://<its address>:4840`. `--record` notes what passed for softplc's coverage table.

The PC's firewall has to let the PLC in on the ports above. The script opens them on the one address that leads to the PLC, and closes them when it ends.

**Not encrypted, no login:** these are test servers, for a network you trust. Over OPC UA the script only reads. What it sends to the PLC goes to this program's own two servers; `MB_SERVER` would also let any client write `%Q`, but the script does not.

**Compared with a CPU on 2027-01-01:** TIA Portal V21 compiled this program, and on a CPU 1511-1 PN in PLCSIM Advanced every exchange came right, `PUT` and `GET` too, over an S7 connection that **PLC Settings** made. What that CPU did, and softplc does since then:

- Nobody listens at the partner: `TCON`, `TSEND_C`, `TRCV_C` and `MB_CLIENT` end with 16#80C5. The program has to try again.
- The partner leaves: `TRCV`, `TRCV_C` and `MB_SERVER` say 16#80C5. **`TSEND_C` says nothing:** it connects again by itself, with the `STATUS` 16#7002, and then sends what was asked for.
- Modbus exceptions: 1 is 16#8381, 2 is 16#8383, 3 is 16#8382, any other 16#8384, and so is a wrong coil value.
- The CPU closes its connections with a reset, which softplc does not copy: a partner on the PC has to expect both.
