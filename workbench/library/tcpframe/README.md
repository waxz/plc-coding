# TcpFrame: framed TCP and UDT serialization for S7-1200/1500 (SCL)

TCP delivers a stream of bytes, not messages. One TRCV may bring half a telegram, or three and the start of a fourth. This library:
- puts each telegram in a frame;
- rebuilds the frames from TRCV's chunks;
- turns any UDT into a frame's payload and back, with Serialize and Deserialize.

Status (2026-12-28):
- **Compiles in TIA Portal V21** for a CPU 1511-1 PN (V2.6), with **no errors and no warnings in the library**.
- **Runs in softplc** against the Python server `python/tcpframe.py` in five modes: normal, fragmented, coalesced, rubbish between frames, all together. Every reply arrived, in order (`python/test_tcpframe.py`, 17 tests).
- **Runs on PLCSIM Advanced V8** (CPU 1511, 2026-12-28) against the same server on the PC, in `junk` mode (a false header before every reply). 240 replies arrived in order: 0 out of order, 0 unpack errors, every false header caught, 5,454 junk bytes skipped.
- **The CPU's Serialize and Deserialize match the standard layout** used by softplc and by the server's hand-written layout: every PLC telegram decoded on the PC, every reply deserialized right (setpoint doubled, values reversed, `enable` inverted).

## The frame

```
 0      1      2   3         4 … 4+n-1    4+n  5+n
 16#A5  16#5A  length (n)    payload      CRC-16
               UInt, BE      n ≤ 1018     CCITT-FALSE over length and payload, BE
```

- **CRC-16/CCITT-FALSE:** polynomial 16#1021, start 16#FFFF, no reflection. `"123456789"` gives 16#29B1.
- **Total size:** 6 + n bytes, at most 1024.

## Blocks

| Block | Kind | Does |
|---|---|---|
| `TcpFrame_typeBuffer` | UDT | `data : Array[0..1023] of Byte`: a frame, a payload or a TRCV chunk |
| `TcpFrame_Crc16Step` | FC | one byte into the CRC |
| `TcpFrame_Build` | FC | payload → frame. Returns the frame's length, ready for TSEND's `LEN` (0 if the payload is over 1018 bytes) |
| `TcpFrame_Receiver` | FB | TRCV chunks → frames. Details below |
| `TcpFrame_Pack` | FC | any variable (UDT, struct, array; a `Variant` input) → payload, with `Serialize` |
| `TcpFrame_Unpack` | FC | payload → any variable, with `Deserialize`. Returns 1 when the payload's length isn't the data type's (another telegram version) |
| `TcpFrame_Client` | FB | the connection: TCON (again every 2 s after an error), TSEND of one frame per rising edge of `send`, TRCV in ad-hoc mode into the receiver, TDISCON on errors |

**The receiver** (`TcpFrame_Receiver`):
- **One frame per call.** It returns one frame per call, with `frameReady` for that call. Frames that arrived together come out in the following calls (`pending` says how many bytes are left). Call it every cycle.
- **Resynchronising.** Bytes that don't start a valid frame are dropped one at a time until a header with a good length and CRC turns up. Every drop is counted in `crcErrors`, `lengthErrors` and `droppedBytes`.
- **Timeout.** An unfinished frame that gets nothing new for `timeout` loses its first byte, and the search starts again (`timeouts`). A backlog of whole frames doesn't count as waiting.
- **Backpressure.** `ready` means there's room for a whole chunk. Use `TRCV.EN_R := connected AND ready`, as `TcpFrame_Client` does. Many small frames arriving faster than one per cycle then wait in the TCP connection instead of overflowing. A caller that ignores `ready` loses the kept bytes on an overflow, which is counted.

## Use

```
// a telegram UDT of your own, e.g. "MyTelegram"
#status := "TcpFrame_Pack"(data := #tx, payloadLen => #txLen, payload := #txBuf);
#client(enable := TRUE, ip1 := 192, ip2 := 168, ip3 := 0, ip4 := 10, port := 2000,
        send := #status = 0 AND #sendNow, txLen := #txLen, txPayload := #txBuf, rxPayload := #rxBuf);
IF #client.frameReady THEN
   #status := "TcpFrame_Unpack"(payloadLen := #client.rxLen, payload := #rxBuf, data := #rx);
END_IF;
```

`examples/tcpframe` is a complete program: it sends a telegram every 200 ms and checks every reply.

## The serialized layout

`Serialize` writes S7's standard (not optimized) memory layout, and the partner must use the same:
- big-endian;
- Bools packed into bytes from bit 0;
- Byte, Char, SInt and USInt on the next byte;
- every 16-bit or longer type, String, struct and array on an even byte, with structs and arrays padded to an even length;
- `String[n]` as max length, actual length, then n characters.

The demo's 32-byte telegram is written out in `TcpDemo_typeTelegram.udt`, and `python/tcpframe.py` packs it by hand. A CPU 1511 on PLCSIM, softplc and the hand layout all agree (2026-12-28).

## Notes

- **S7-1200:**
  - `TSEND.LEN` and `TRCV.RCVD_LEN` are UInt there, UDInt on an S7-1500. The library passes a UDInt to LEN and reads RCVD_LEN into a UDInt, which compiles on the 1500; not yet compiled for a 1200.
  - Serialize and Deserialize need firmware 4.2 or later.
- **Your values:** `interfaceId` is the PROFINET interface's hardware identifier (64 is X1 of an S7-1500 by default), and `connectionId` must be unique among the CPU's connections.
- **Telegram versions:** `TcpFrame_Unpack` writes the variable even when the length differs (it returns 1). Check that result before using the data.
