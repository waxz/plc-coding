# Tcp: any framed TCP protocol, and PLC data types to bytes and back (SCL, S7-1500)

TCP delivers a stream of bytes, not messages, and a partner's bytes seldom lie as S7's do. This library has the parts for both:
- a connection, as client or server;
- one parser and one frame builder for many protocols: a variable says how the frames look;
- a generator that writes the serializers of your own PLC data types, in either byte order.

`library/tcpframe` is the choice when both ends are yours: a CRC-protected frame, and `Serialize`. Use this one when the partner decides the format.

## Status

- **softplc:** every format, whole and byte by byte; every data type in every layout and both byte orders; the example's whole session with a stand-in for the gateway (`python/test_tcpstd.py`).
- **robot_studio's fieldbus:** frames, packing and layout fingerprint match the examples in its `docs/fieldbus.md`.
- **TIA Portal V21:** every block, the example and generated serializers in all three layouts compile without errors (CPU 1511-1 PN, V2.6).

## Blocks

| Block | Kind | Does |
|---|---|---|
| `Tcp_typeBuffer` | UDT | 2048 bytes: a frame, a payload, or what one TRCV brought |
| `Tcp_typeFormat` | UDT | how a protocol's frames look |
| `Tcp_Format` | FC | fills it for a known protocol: 1 fieldbus, 2 text lines (CR LF), 3 TcpFrame, 4 Modbus TCP |
| `Tcp_Connection` | FB | connects (again 2 s after an error), receives, sends one frame at a time |
| `Tcp_Parser` | FB | received bytes to frames, one per call; finds the next frame again after rubbish |
| `Tcp_Build` | FC | a payload to a frame |
| `Tcp_GetWord`, `DWord`, `LWord`, `Tcp_PutWord`, … | FC | a value at a byte offset, in either byte order |
| `Tcp_CrcStep` | FC | CRC-16/CCITT-FALSE |

**A protocol of your own** is a `Tcp_typeFormat` you fill in. It can have:
- up to 8 fixed bytes at the start and at the end;
- a length field of 1, 2 or 4 bytes, a fixed length, or an end mark only;
- a type byte and a node byte;
- a CRC-16.

## Your data types: the generator

```
cd workbench/python
python -m tcpstd generate MyTelegram.udt -o MyTelegram_Codec.scl
python -m tcpstd table MyTelegram.udt          # where each member lies
```

The first command writes two functions:

```
#len := "MyTelegram_ToBytes"(start := 0, little := FALSE, value := #tx, buffer := #txPayload);
#end := "MyTelegram_FromBytes"(start := 0, length := #parser.payloadLen, little := FALSE, value := #rx, buffer := #rxPayload);
```

Both return the offset after the image, or -1 when it doesn't fit. In that case nothing is written.

| `--layout` | The bytes |
|---|---|
| `packed` (default) | members in order, no gaps; Bools in a row share bytes, bit 0 first |
| `s7` | S7's standard layout, as `Serialize` writes it |
| `fieldbus` | robot_studio's image: every Bool first, then the values by type, `clock` last |

- **Types:** Bool, Byte, Char, all integers, Word to LWord, Real, LReal, Time, `String[n]`; structs, arrays and nested data types of them. Anything else is refused by name.
- **PC side:** `tcpstd.Layout.of("MyTelegram.udt").pack({...})` and `.unpack(data)` give the same bytes in Python.

## Byte order

- An S7 keeps values with the high byte first (big-endian), and `Serialize` writes them that way.
- These functions put each byte where `little` says, so the CPU's own order doesn't matter: `little := FALSE` is high byte first, `little := TRUE` low byte first.
- For the fieldbus, `little` must match `endian:` in `fieldbus.yaml`. With `endian: BE`, use `FALSE`.
- The fingerprint doesn't depend on the byte order, so the layout check can't tell you about a wrong one. The length field does: with the wrong order no frame arrives and `badFrames` counts.

## Use

`examples/tcpstd` is a complete fieldbus client: layout check, hold, then cyclic images. The core of any program is:

```
#okay := "Tcp_Format"(kind := 1, little := FALSE, format := #format);
#connection(enable := TRUE, server := FALSE, ip1 := 192, ip2 := 168, ip3 := 0, ip4 := 10, port := 5001,
            receive := #parser.ready, send := #sending, sendLen := #txLen, rxChunk := #rxChunk, txFrame := #txFrame);
#parser(newData := #connection.newData, rcvdLen := #connection.rcvdLen, reset := #connection.opened,
        format := #format, chunk := #rxChunk, payload := #rxPayload);
WHILE #parser.frameReady DO
   // use #parser.frameType, #parser.payloadLen, #rxPayload
   #parser(newData := FALSE, rcvdLen := 0, reset := FALSE, format := #format, chunk := #rxChunk, payload := #rxPayload);
END_WHILE;
```

- **Take every frame in the cycle it came.** At 250 images a second and a 10 ms cycle, two or three arrive together.
- **Formats without start bytes** (Modbus TCP, lines) can't be found again after a wrong length. Close the connection when `badFrames` counts.
- **Long frames** (over 2048 bytes of payload) are stepped over and counted in `skippedFrames`.
- **Connections:** `connectionId` must be unique in the CPU. `interfaceId` 64 is X1 of an S7-1500.

## Not yet checked

Not run on PLCSIM or a CPU. `softplc` is a first check only.
