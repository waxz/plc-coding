"""STATUS of the open user communication instructions (TCON, TSEND, TRCV, TDISCON) in words.

The 16#80xx meanings and remedies are from Siemens' "Examples of Open User Communication: TCP"
(entry 109747710, V1.0, 09/2018, section 2.5, S7-1200/S7-1500). The 16#70xx job states are the
instructions' usual ones from the TIA help. A code not listed here is shown as unknown, not guessed.
"""

CODES = {
    0x0000: ("done", "the job finished without an error", ""),
    0x7000: ("no job", "no job is active", ""),
    0x7001: ("started", "the job has started (connection establishment or a first send)", ""),
    0x7002: ("busy", "the job is running: for TCON, the connection is being established", ""),
    0x80A1: ("in use / no connection",
             "TCON: the connection number or port is already used by another connection. TSEND/TRCV: the "
             "connection is not established, is being disconnected, or is being reinitiated",
             "use a different connection number and port for each connection; check the cable and that the "
             "partner is ready"),
    0x80A3: ("establish during disconnect",
             "TCON was triggered while the connection was being disconnected, or the connection already exists",
             "retrigger the connection establishment after TDISCON is done"),
    0x80A4: ("partner address invalid",
             "the partner's IP address is invalid or equals the CPU's own (broadcast and network addresses "
             "are invalid)",
             "check RemoteAddress in TCON_IP_v4"),
    0x80A7: ("TDISCON before TCON ended",
             "the connection establishment was cancelled by a TDISCON before TCON finished",
             "let TCON end (DONE or ERROR) before disconnecting"),
    0x809B: ("wrong hardware identifier",
             "InterfaceId does not reference a CPU or CM/CP interface, or is 0",
             "set InterfaceId to the hardware identifier of the local interface (64 for X1 of an S7-1500 by "
             "default; see the interface's properties, System constants)"),
    0x80B6: ("connection type",
             "ConnectionType is not valid", "use 16#0B (TCP with TCON_IP_v4) or 16#11"),
    0x80B7: ("port or address 0",
             "a needed port is 0 (the remote port when active, the local port when passive), or the partner's "
             "IP is 0.0.0.0", "ports 1 to 49151; set RemoteAddress"),
    0x80C4: ("temporary error / blocked",
             "the partner's IP is not right, a firewall on the path does not let the port through, the "
             "interface is getting new parameters, or a TDISCON is removing the connection",
             "check RemoteAddress and the firewall on the partner (and between); retrigger"),
    0x80C5: ("partner refuses",
             "the partner denies the connection: nothing listens on that port (or it is passive too), or the "
             "ports do not match", "start the server; the remote port here must be the server's local port"),
    0x80C6: ("partner not reachable",
             "the connection partner cannot be reached (network error): no path from the CPU's interface to "
             "that address",
             "check the cable and the network; the address must be on the network the CPU's interface is on "
             "(PLCSIM Advanced: the PC's address on the PLCSIM Virtual Ethernet Adapter)"),
    0x8102: ("watchdog (passive)",
             "a passive connection was not established within the watchdog time", "check cable and partner"),
}


def decode(status):
    """{code, short, meaning, remedy} for a STATUS (int, or text such as "16#80C6" or "32966")."""
    if isinstance(status, str):
        text = status.strip().upper().replace("16#", "0X").replace("W#", "")
        status = int(text, 0) if text.startswith("0X") else int(text)
    status = int(status) & 0xFFFF
    short, meaning, remedy = CODES.get(status, ("unknown", "not in the table (see the instruction's help in TIA, F1)", ""))
    return {"code": f"16#{status:04X}", "short": short, "meaning": meaning, "remedy": remedy}
