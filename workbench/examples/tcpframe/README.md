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
| `softplc.json` | for softplc: the library's blocks come from `../../library/tcpframe` |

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

## On PLCSIM Advanced (not run yet)

1. Add `library/tcpframe` and `src/` to a project, as `TcpFrame` was built on 2026-12-28. TIA reported no errors.
2. Set `"TcpDemo_DB".ip1..ip4` to the PC's address on the network the instance uses. With the KM-TEST loopback adapter, that's the adapter's address.
3. Start the server on the PC: `python -m tcpframe serve --host 0.0.0.0 --port 2000 --mode all`.
4. Download (a person confirms), then watch `"TcpDemo_DB".inOrder` grow while `outOfOrder` stays 0.
