# A fieldbus client over TCP

`Line_Client` talks to a gateway with the library `tcpstd`: it compares the layouts, asks for the outputs as they are (hold), then exchanges input and output images. The belt runs while the light barrier is free.

| File | Does |
|---|---|
| `src/Line_Client.scl` | the client, from the library's connection, parser and frames |
| `src/Line_Inputs.udt`, `Line_Outputs.udt` | the images |
| `src/*_Codec.scl` | their serializers, generated |
| `softplc.json` | takes the library from `../../workbench/library/tcpstd` |
| `tests/no_gateway.txt` | without a partner it stays not ready and leaves the outputs alone |

The exchange with a partner is tested by `workbench/python/test_tcpstd.py`. The library: [tcpstd](../../workbench/library/tcpstd/README.md).
