"""Reads and writes Variables over classic S7 communication (needs PUT/GET on the PLC)."""
import math
import struct

from human_only import require_person

from .model import size_bits

FORMATS = {
    "Byte": ">B", "USInt": ">B", "SInt": ">b", "Word": ">H", "UInt": ">H", "Int": ">h",
    "DWord": ">I", "UDInt": ">I", "DInt": ">i", "Time": ">i",
    "LWord": ">Q", "ULInt": ">Q", "LInt": ">q", "Real": ">f", "LReal": ">d",
}
GAP = 16  # bytes: reading this much too much is cheaper than another request


def byte_length(variable):
    return max(1, size_bits(variable.type) // 8)


def decode(variable, data):
    """data holds the bytes from variable.byte on."""
    if variable.type == "Bool":
        return bool(data[0] >> variable.bit & 1)
    if variable.type == "Char":
        return chr(data[0])
    if variable.type.startswith("String"):
        length = min(data[1], byte_length(variable) - 2)
        return bytes(data[2:2 + length]).decode("latin-1")
    value = struct.unpack_from(FORMATS[variable.type], data)[0]
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)  # JSON has no NaN
    return value


def encode(variable, text):
    """The bytes for a value typed by a person; a Bool gives one byte, 0 or 1."""
    text = str(text).strip()
    if variable.type == "Bool":
        words = {"1": 1, "true": 1, "0": 0, "false": 0}
        if text.lower() not in words:
            raise ValueError("a Bool is true, false, 1 or 0")
        return bytes([words[text.lower()]])
    if variable.type == "Char":
        if len(text) != 1:
            raise ValueError("a Char is one character")
        return text.encode("latin-1")
    if variable.type.startswith("String"):
        limit = int(variable.type[7:-1]) if "[" in variable.type else 254
        data = text.encode("latin-1")
        if len(data) > limit:
            raise ValueError(f"at most {limit} characters")
        return bytes([limit, len(data)]) + data
    try:
        number = float(text) if variable.type in ("Real", "LReal") else int(text, 0)
        return struct.pack(FORMATS[variable.type], number)
    except (struct.error, OverflowError):
        raise ValueError(f"{text} is out of range for {variable.type}") from None


def plan(variables):
    """Groups variables into as few reads as possible: (area, db, start, size, variables)."""
    blocks = []
    for v in sorted(variables, key=lambda v: (v.area, v.db, v.byte)):
        end = v.byte + byte_length(v)
        if blocks:
            area, db, start, size, members = blocks[-1]
            if (area, db) == (v.area, v.db) and v.byte <= start + size + GAP:
                blocks[-1] = (area, db, start, max(size, end - start), members + [v])
                continue
        blocks.append((v.area, v.db, v.byte, end - v.byte, [v]))
    return blocks


class S7Link:
    """One connection. Not thread safe: the caller serializes access."""

    def __init__(self, address, rack=0, slot=1, port=102):
        from snap7.client import Client  # only needed when really connecting
        from snap7.type import Area, WordLen
        self._areas = {"I": Area.PE, "Q": Area.PA, "M": Area.MK, "DB": Area.DB}
        self._bit = WordLen.Bit
        self.client = Client()
        self.client.connect(address, rack, slot, port)

    def read(self, variables):
        """name -> value, plus name -> error text for reads the PLC refused."""
        values, errors = {}, {}
        for area, db, start, size, members in plan(variables):
            try:
                data = self.client.read_area(self._areas[area], db, start, size)
            except Exception as error:
                errors.update({v.name: str(error) for v in members})
                continue
            for v in members:
                values[v.name] = decode(v, data[v.byte - start:v.byte - start + byte_length(v)])
        return values, errors

    def write(self, variable, data):
        require_person("writing a PLC value")  # every write, force and test step comes through here
        area = self._areas[variable.area]
        if variable.type == "Bool":  # a bit write, so that the neighbours are not touched
            self.client.write_area(area, variable.db, variable.byte * 8 + variable.bit, bytearray(data),
                                   word_len=self._bit)
        else:
            self.client.write_area(area, variable.db, variable.byte, bytearray(data))

    def cpu(self):
        """RUN or STOP and what the CPU says it is. The description is read once per connection."""
        state = str(self.client.get_cpu_state())
        if getattr(self, "_identity", None) is None:
            identity = {}
            try:
                info = self.client.get_cpu_info()
                for key, field in (("type", "ModuleTypeName"), ("station", "ASName"), ("name", "ModuleName"),
                                   ("serial", "SerialNumber")):
                    identity[key] = getattr(info, field).decode(errors="replace").strip("\0 ")
                identity["order"] = self.client.get_order_code().OrderCode.decode(errors="replace").strip("\0 ")
            except Exception:  # some CPUs refuse parts of this; the state is still worth showing
                pass
            self._identity = identity
        return dict(self._identity, state="RUN" if state.endswith("Run") else "STOP" if state.endswith("Stop") else "?")

    def close(self):
        self.client.disconnect()
