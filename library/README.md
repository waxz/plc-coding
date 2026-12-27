# SCL library

One block per file. In the VS Code extension, **Push to TIA** on a folder puts its blocks into the
project. Each block then has to be called from your program (from OB1, say) with its instance block.

| Folder | Block | What it does | Tried |
|---|---|---|---|
| `tcp` | `TcpClient` | connects to a TCP server, sends two numbers twice a second, receives two | compiles; ran on PLCSIM Advanced as `examples/tcp` |
| `mqtt` | `MqttPublisher` | publishes text to an MQTT broker: QoS 0, no TLS, no password, no subscribing | compiles only; **not run against a broker** |

Both set `InterfaceId := 64` (PROFINET X1 of an S7-1500). `connectionId` must differ from any other
connection of the CPU.
