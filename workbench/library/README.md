# SCL library

One block per file. In the VS Code extension, **+** on a folder makes it a shared library of the open
project (`plc-project.json`), where you tick the blocks that each PLC imports, and **Send to TIA Source** copies its blocks into the project instead. Each block then has to be called from your program (from OB1, say) with its instance block.

| Folder | Block | What it does | Tried |
|---|---|---|---|
| `tcp` | `TcpClient` | connects to a TCP server, sends two numbers twice a second, receives two | compiles; ran on PLCSIM Advanced with `python/workflow_tcp_plcsim.py` |
| `tcpframe` | `TcpFrame_*` | framed TCP telegrams: a receiver for coalesced and fragmented TRCV data (resync, CRC-16, timeout, backpressure), frame builder, UDT ↔ payload with Serialize/Deserialize, a client FB. See [`tcpframe/README.md`](tcpframe/README.md) | compiles (V21, 1511, no warnings); runs in softplc against `python/tcpframe.py` in five stream modes; **ran on PLCSIM Advanced** (240 replies in order with junk between frames) |
| `tcpstd` | `Tcp_*` | any framed TCP protocol from one parser (robot_studio's fieldbus, text lines, Modbus TCP, TcpFrame or your own), client or server, and generated serializers for your PLC data types in either byte order. See [`tcpstd/README.md`](tcpstd/README.md) | compiles in TIA V21, runs in softplc; not run on PLCSIM |
| `mqtt` | `MqttPublisher` | publishes text to an MQTT broker: QoS 0, no TLS, no password, no subscribing | compiles only; **not run against a broker** |

Both set `InterfaceId := 64` (PROFINET X1 of an S7-1500). `connectionId` must differ from any other
connection of the CPU.
