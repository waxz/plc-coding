"""The web monitor's PLC link over both S7 and OPC UA, so the watch table and trends see every variable.

- A variable with an absolute address (a tag in %I/%Q/%M, a member of a DB without optimized access)
  is read over S7: fast, many values per request. That needs PUT/GET on the PLC.
- A member of an optimized DB has no absolute address at all; it is read by its symbol over OPC UA
  ('"Data".speed'). That needs the PLC's OPC UA server.
- When the PLC refuses S7 (PUT/GET off), OPC UA takes the absolute ones too.

On the TIA PC the links are local (python-snap7, asyncua); elsewhere (PLC_BRIDGE_URL) they go through
the bridge, which asks a person before writing to a PLC that needs it.
"""
import os
from dataclasses import replace

from .s7 import decode


def _remote():
    return bool(os.environ.get("PLC_BRIDGE_URL", "").strip())


class _BridgeOpcUa:
    def __init__(self, session, address):
        self.plc = session.connect_plc("opcua", address)

    def read(self, symbols):
        return self.plc.read(*symbols)

    def write(self, values):
        self.plc.write(values)

    def close(self):
        self.plc.close()


class _LocalOpcUa:
    def __init__(self, address):
        from bridge.plc import OpcUaLink
        self.link = OpcUaLink(address)

    def read(self, symbols):
        return self.link.read(symbols)

    def write(self, values):
        from human_only import require_person
        require_person("writing a PLC value")  # as the S7 link does: not from a process an AI agent started
        self.link.write(values)

    def close(self):
        self.link.close()


_MAKE = object()  # "not given": the link makes its own connection


class HybridLink:
    """Same interface as s7.S7Link: read(variables) -> (values, errors), write(variable, data), cpu(), close()."""

    def __init__(self, address, rack=0, slot=1, port=102, s7=_MAKE, opcua=_MAKE, session=None):
        """s7, opcua: a link to use, None for none, or left out to connect."""
        self.address, self.problems, self.s7_refused = address, {}, False
        self.used = set()  # which protocols the last read took: "S7", "OPC UA"
        self.session = None
        if s7 is _MAKE or opcua is _MAKE:
            if _remote():
                if session is None:
                    from tia import bridge_session
                    session = bridge_session(lease=False)  # a PLC's values take nobody's turn at TIA Portal
                self.session = session
            if s7 is _MAKE:
                s7 = None
                try:
                    if self.session is not None:
                        from .bridge_link import BridgeS7Link
                        s7 = BridgeS7Link(address, rack, slot, session=self.session)
                    else:
                        from .s7 import S7Link
                        s7 = S7Link(address, rack, slot, port)
                except Exception as error:
                    self.problems["s7"] = str(error)
            if opcua is _MAKE:
                opcua = None
                try:
                    opcua = _BridgeOpcUa(self.session, address) if self.session is not None else _LocalOpcUa(address)
                except Exception as error:
                    self.problems["opcua"] = str(error)
        self.s7, self.opcua = s7, opcua
        if self.s7 is None and self.opcua is None:
            raise ConnectionError(f"neither S7 nor OPC UA answers at {address}: "
                                  + "; ".join(f"{k}: {v}" for k, v in self.problems.items()))

    def _opcua_read(self, variables):
        values, errors = {}, {}
        if not variables:
            return values, errors
        if self.opcua is None:
            reason = self.problems.get("opcua", "no OPC UA connection")
            return values, {v.name: f"no absolute address, and OPC UA is not available: {reason}" for v in variables}
        try:
            found = self.opcua.read([v.symbol for v in variables])
            return {v.name: found[v.symbol] for v in variables if v.symbol in found}, errors
        except Exception:  # one unknown node fails the whole request: read them one by one to find it
            for variable in variables:
                try:
                    values[variable.name] = self.opcua.read([variable.symbol])[variable.symbol]
                except Exception as error:
                    errors[variable.name] = f"OPC UA {variable.symbol}: {str(error)[:120]}"
        return values, errors

    def read(self, variables):
        variables = list(variables)
        by_s7 = [v for v in variables if v.absolute] if self.s7 is not None and not self.s7_refused else []
        values, errors = self.s7.read(by_s7) if by_s7 else ({}, {})
        if by_s7 and not values and errors and self.opcua is not None:
            self.s7_refused = True  # nothing came back over S7: PUT/GET off, most likely; OPC UA takes over
            self.problems["s7"] = next(iter(errors.values()))
            errors = {}
        later = [v for v in variables if v not in by_s7 or (self.s7_refused and v.absolute)]
        self.used = ({"S7"} if values else set()) | ({"OPC UA"} if later else set())
        more, failed = self._opcua_read(later)
        values.update(more)
        errors.update(failed)
        return values, errors

    def write(self, variable, data):
        if variable.absolute and self.s7 is not None and not self.s7_refused:
            self.s7.write(variable, data)
            return
        if self.opcua is None:
            raise ValueError(f"{variable.name}: no absolute address, and OPC UA is not available")
        value = decode(replace(variable, bit=0) if variable.type == "Bool" else variable, bytes(data))
        self.opcua.write({variable.symbol: value})

    def cpu(self):
        via = " + ".join(sorted(self.used)) or ("S7" if self.s7 is not None and not self.s7_refused else "OPC UA")
        if "S7" in self.used or (not self.used and via == "S7"):
            try:
                return dict(self.s7.cpu(), via=via)
            except Exception:
                pass
        return {"state": "?", "type": f"PLC at {self.address}", "via": via}

    def close(self):
        for link in (self.s7, self.opcua):
            try:
                if link is not None:
                    link.close()
            except Exception:
                pass
        if self.session is not None:
            try:
                self.session.close()
            except Exception:
                pass
