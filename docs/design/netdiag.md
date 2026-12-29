# netdiag: why the network is slow, or a device isn't reached

Status (2026-12-28):
- **Tested:** the analysis, file reading and scan (20 tests). A real scan ran on w1.
- **Live capture works on the TIA PC** through the bridge and Npcap, on the PLCSIM adapter: 6,983 frames in 30 s while the TcpFrame demo ran. One connection, 0 retransmissions, 0 zero windows. It also showed about 156 data segments per second, which was the test server cutting replies into 1–3 byte pieces on purpose.
- **The scan ran on the PC** through the bridge, on 192.168.10.0/24, after a person confirmed. Four addresses answered, all with S7 (102) and OPC UA (4840) open:
  - .20 was the PLCSIM instance;
  - .2 and .11 were the PC itself (Siemens' S7 online service `s7oiehsx64`, and the OPC UA discovery server `opcualds`);
  - .1 was most likely the PC too.

  The scan now marks the PC's own addresses, names the local service on each open port, and flags an address without a hardware address that answers like the PC.
- **On Linux,** capture needs root or CAP_NET_RAW.
- **Not yet run on a plant network.**

Three tools, in `python/netdiag`. They run on any machine, and on the TIA PC through the bridge:

| Tool | What it does | Sends anything? |
|---|---|---|
| `analyze FILE` | reads a capture (pcap or pcapng, from Wireshark, tshark, tcpdump, pktmon) and says what slows the network | no |
| `capture ADAPTER` | listens on an adapter for up to 300 s, keeps the headers only (128 bytes per frame), then analyzes | no: passive |
| `scan SUBNET` | finds the devices on a subnet: ping, then a TCP connect to industrial ports | yes, carefully (below) |

```
python -m netdiag analyze plant.pcapng
python -m netdiag capture eth0 --seconds 60 -o plant.pcap
python -m netdiag scan 192.168.0.0/24

# on the TIA PC, through the bridge
python -m bridge adapters https://tia-pc
python -m bridge capture https://tia-pc --adapter "Plant" --seconds 60
python -m bridge netscan https://tia-pc 192.168.0.0/24          # a real network: a person confirms at the PC
python -m bridge diagnose https://tia-pc --plc 192.168.0.10 --client '"DB".client'   # TCP client won't connect
```

## What the analysis looks for

| Topic | Evidence | Usual cause |
|---|---|---|
| link | the PC's adapter at 10 Mbit/s or half duplex; utilisation over 50% | bad cable or connector; duplex mismatch; a busy link |
| broadcast | broadcast and multicast over 300/s (warning) or 2,000/s (error), PROFINET not counted | a loop without spanning tree; a faulty device |
| arp | over 50 ARP frames/s | a scanner; addresses that keep expiring |
| duplicate ip | one IP address answered by two MAC addresses | an address given twice |
| tcp | retransmissions over 1% / 5% of a connection's data; zero windows; resets; slow handshakes; over 50 data segments/s of under 8 bytes on average | packet loss (cable, duplex, overloaded switch port, noise); a receiver too slow; closed ports or firewalls; a sender writing a few bytes at a time |
| s7, modbus | response time per PLC (median, 95th percentile); over 100 ms / 500 ms | the PLC's communication load or cycle time, if TCP shows no loss |
| profinet | cyclic frames per device: interval, jitter, gaps over 3× the interval | missing priority (QoS) on a switch; loss; three missed frames trip the device's watchdog |
| icmp, ip | destination unreachable; fragmentation | routes, firewalls, MTU |

The thresholds are rules of thumb for automation networks (in `analyze.py`). They say where to look, not what is certain.

**Where to capture:** a switch only sends a PC its own traffic, plus broadcasts and multicasts. To see two other devices talk, use the switch's mirror (SPAN) port or a TAP.

## Safety

- **The scan:**
  - only the subnet named, at most 256 addresses;
  - a ping, then a plain TCP connect to a few ports, closed at once (102, 502, 4840, 44818, 80, 443, 20000, 2404, 1883); no SYN tricks, no UDP, no payload;
  - 20 probes per second by default, 8 at a time, never more than 100 per second.

  Some older devices misbehave under aggressive scans; this one is meant to look like a few HMI connections. Through the bridge, a scan of a real network waits for a person to confirm, as a write does. The confirmation shows the subnet, the ports and the rate. It's refused before anyone is asked if the subnet is too big.
- **Capture is passive.** By default it keeps 128 bytes of each frame, enough for every check, so payloads (which can hold passwords of plain-text protocols) aren't kept. Through the bridge, the capture file stays on the PC under `<root>/captures` for Wireshark (the ten newest are kept). The file channel can't fetch it; only the analysis goes back.
