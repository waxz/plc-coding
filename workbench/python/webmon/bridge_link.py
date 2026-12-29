"""The web monitor's PLC link through the plc-coding bridge, for an editor that is not on the TIA PC.

Same interface as s7.S7Link (read, write, cpu, close), so the monitor, its watch table, trends and test
scripts work unchanged. Each variable becomes an absolute S7 tag (%DB1.DBW2:Int, %M0.1) that the bridge
reads on the PC. As over S7 directly, the PLC needs PUT/GET and DBs without optimized access. A write to
a real PLC waits until a person confirms at the PC; PLCSIM goes ahead.
"""
from dataclasses import replace

from .model import SIZES
from .s7 import decode

LETTER = {8: "B", 16: "W", 32: "D", 64: "L"}
TYPES = {"Byte", "USInt", "SInt", "Char", "Word", "UInt", "Int", "DWord", "UDInt", "DInt", "Real", "Time",
         "LWord", "ULInt", "LInt", "LReal", "Bool"}


def tag(variable):
    """The bridge's S7 tag for a variable, or None for a type it does not read (String, DTL, ...) or a
    variable without an absolute address."""
    if variable.type not in TYPES or getattr(variable, "byte", 0) < 0:
        return None
    if variable.type == "Bool":
        return (f"%DB{variable.db}.DBX{variable.byte}.{variable.bit}" if variable.area == "DB"
                else f"%{variable.area}{variable.byte}.{variable.bit}")
    letter = LETTER.get(SIZES.get(variable.type))
    if letter is None:
        return None
    where = f"%DB{variable.db}.DB{letter}{variable.byte}" if variable.area == "DB" else f"%{variable.area}{letter}{variable.byte}"
    return f"{where}:{variable.type}"


class BridgeS7Link:
    def __init__(self, address, rack=0, slot=1, port=102, session=None):
        self.own_session = session is None  # a session handed in belongs to whoever handed it in
        if session is None:
            from tia import bridge_session
            session = bridge_session(lease=False)  # a PLC's values take nobody's turn at TIA Portal
        self.tia = session
        self.plc = self.tia.connect_plc("s7", address, rack=rack, slot=slot)

    def read(self, variables):
        values, errors, asked = {}, {}, {}
        for variable in variables:
            found = tag(variable)
            if found is None:
                errors[variable.name] = f"{variable.type} is not read through the bridge"
            else:
                asked[found] = variable.name
        if asked:
            try:
                for found, value in self.plc.read(*asked).items():
                    values[asked[found]] = value
            except Exception as error:
                errors.update({name: str(error) for name in asked.values()})
        return values, errors

    def write(self, variable, data):
        found = tag(variable)
        if found is None:
            raise ValueError(f"{variable.type} is not written through the bridge")
        value = decode(replace(variable, bit=0) if variable.type == "Bool" else variable, bytes(data))
        self.plc.write({found: value})

    def cpu(self):
        return {"state": "?", "type": f"{self.plc.kind} PLC at {self.plc.address}, through the bridge"}

    def close(self):
        try:
            self.plc.close()
        finally:
            if self.own_session:
                self.tia.close()
