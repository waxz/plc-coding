# SCL library

One block per file. In the VS Code extension, **Push to TIA** on a folder puts its blocks into the
project. Each block then has to be called from your program (from OB1, say) with its instance block.

| Folder | Block | What it does | Tried |
|---|---|---|---|
| `tcp` | `TcpClient` | connects to a TCP server, sends two numbers twice a second, receives two | compiles; ran on PLCSIM Advanced as `examples/tcp` |
| `tcpframe` | `TcpFrame_*` | framed TCP telegrams: a receiver for coalesced and fragmented TRCV data (resync, CRC-16, timeout, backpressure), frame builder, UDT ↔ payload with Serialize/Deserialize, a client FB. See [`tcpframe/README.md`](tcpframe/README.md) | compiles (V21, 1511, no warnings); runs in softplc against `python/tcpframe.py` in five stream modes; **ran on PLCSIM Advanced** (240 replies in order with junk between frames) |
| `mqtt` | `MqttPublisher` | publishes text to an MQTT broker: QoS 0, no TLS, no password, no subscribing | compiles only; **not run against a broker** |

Both set `InterfaceId := 64` (PROFINET X1 of an S7-1500). `connectionId` must differ from any other
connection of the CPU.
