# Example: framed TCP telegrams (TcpFrame library)

`TcpDemo` sends a `TcpDemo_typeTelegram` every 200 ms through `TcpFrame_Client`, and checks each reply. A reply is in order when its `seq` is one more than the last reply's. The server (`python/tcpframe.py`) answers with:
- `cmd` 2;
- the setpoint doubled;
- the values reversed;
- `enable` inverted;
- the text `ok`.

| File | |
|---|---|
| `src/TcpDemo_typeTelegram.udt` | the telegram, 32 bytes when serialized (the layout is in the file) |
| `src/TcpDemo.scl`, `src/TcpDemo_DB.db` | the demo FB and its instance (IP and port are inputs, 127.0.0.1:2000 by default) |
| `src/TcpDemo_Main.scl` | a program cycle OB that calls it |
| `softplc.json` | for softplc: the library's blocks come from `../../workbench/library/tcpframe` |

## On this machine (softplc), no TIA

```
cd workbench/python
python -m tcpframe serve --port 2000 --mode all        # normal | split | coalesce | junk | all
python -m softplc serve ../examples/tcpframe          # then watch "TcpDemo_DB" over OPC UA (port 4841)
```

The automated version is `python -m unittest test_tcpframe`. It starts the server in each mode and runs the demo for 4.5 s in real time. Each run checks that:
- every reply arrived in order;
- the server read every telegram;
- the deserialized reply matches.

## On PLCSIM Advanced (run 2026-12-28)

1. Add `library/tcpframe` and `src/` to a project. TIA V21 compiles them without errors or warnings.
2. Set `"TcpDemo_DB".ip1..ip4` to the **PC's address on the PLCSIM Virtual Ethernet Adapter** (192.168.10.11 here). Not the KM-TEST loopback address: the PC reaches the instance through the loopback adapter, but the instance reaches the PC only on the PLCSIM adapter. Aimed at the loopback address, TCON reports 16#80C6, "partner cannot be reached".
3. Start the server on the PC: `python -m tcpframe serve --host 0.0.0.0 --port 2000 --mode all`.
4. Download (a person confirms), then watch `"TcpDemo_DB".inOrder` grow while `outOfOrder` and `unpackErrors` stay 0. On the first run: 240 replies in order, a false header caught before each one.

**When it doesn't connect,** ask the bridge. It reads the PLC's STATUS, and from the PC: the addresses, routes, the listener on the port, and the firewall profile and rules for it.

```
python -m bridge diagnose https://tia-pc --plc 192.168.10.20 --client '"TcpDemo_DB".client'
```

With `--client` it reads the client's server address, port, `lastError`, `connected` and `attempts`. A client that is connected now shows its last error as history, not as the fault. Without a TcpFrame client: `--server IP --port N --status 16#80C6` (or `--status-tag TAG`).

Live on 2026-12-28: aimed at the loopback address, the first finding was "aim the PLC's TCP client at 192.168.10.11". At .11 it found no errors, with the client connected after 20 attempts. (It had reconnected by itself each time the server was restarted.)
