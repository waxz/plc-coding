"""Transfer areas between simulated PLCs, as PROFINET IO exchanges them: one PLC's outputs (or marks) are another's
inputs. softplc-io.json, in the project folder:

    {"transfers": [{"from": "north %Q100", "to": "south %I100", "bytes": 8},
                   {"from": "south %Q100", "to": "north %I100", "bytes": 4}]}

Every PLC is a process of its own. Each writes the areas it sends into a shared file after its cycle, and reads what
is sent to it before its cycle. As with an IO device: a partner in STOP sends zeros, and a partner that is not there
gives zeros and is said. A link of the serving loop (opcua.Server): before_cycle(), after_cycle(), stop().
"""
import json
import mmap
import re
import struct
import time
from pathlib import Path

SIZE = 65536
HEADER = struct.Struct("<Qd")  # a counter, odd while the areas are written; when they last were
AREAS = {"Q": 0, "M": SIZE}  # what a PLC sends, and where it is in its file
ADDRESS = re.compile(r"(.+?)\s+%?([IQM])B?(\d+)\s*", re.I)


def read_config(path):
    """[{"from": (plc, area, byte), "to": (plc, area, byte), "bytes": n}], checked."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        found = []
        for entry in data["transfers"]:
            ends = {}
            for end, areas in (("from", "QM"), ("to", "IM")):
                said = ADDRESS.fullmatch(str(entry[end]))
                if not said or said[2].upper() not in areas:
                    raise ValueError(f'"{end}": "{entry[end]}" is not "<PLC> %{areas[0]}<byte>" or "<PLC> %M<byte>"')
                ends[end] = (said[1], said[2].upper(), int(said[3]))
            count = int(entry["bytes"])
            if count < 1 or max(ends["from"][2], ends["to"][2]) + count > SIZE:
                raise ValueError(f"{count} bytes do not fit into the area")
            found.append({**ends, "bytes": count})
        return found
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ValueError(f"{Path(path).name}: {error}") from None


class Exchange:
    def __init__(self, cpu, config, plc, say=print, folder=None):
        self.cpu, self.plc, self.say = cpu, plc, say
        transfers = read_config(config)
        same = lambda a, b: a.casefold() == b.casefold()  # noqa: E731
        self.sends = [t for t in transfers if same(t["from"][0], plc)]
        self.takes = [t for t in transfers if same(t["to"][0], plc)]
        self.folder = Path(folder or Path(config).resolve().parent / ".softplc" / "io")
        self.maps, self.present, self.counter = {}, {}, 0

    def _map(self, name):
        key = re.sub(r"[^\w.-]", "_", name.casefold())
        if key not in self.maps:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / f"{key}.bin"
            with open(path, "a+b") as file:  # made if it is not there, never emptied: the other side may hold it
                file.seek(0, 2)
                if file.tell() < HEADER.size + 2 * SIZE:
                    file.write(bytes(HEADER.size + 2 * SIZE - file.tell()))
                    file.flush()
                self.maps[key] = mmap.mmap(file.fileno(), HEADER.size + 2 * SIZE)
        return self.maps[key]

    def _area(self, name):
        return {"I": self.cpu.inputs, "Q": self.cpu.outputs, "M": self.cpu.memory}[name]

    def _read(self, shared, transfer):
        """The bytes a partner sends, or None when it is not there."""
        _, area, byte = transfer["from"]
        start = HEADER.size + AREAS[area] + byte
        for _ in range(100):
            counter, when = HEADER.unpack_from(shared, 0)
            data = shared[start:start + transfer["bytes"]]
            if not counter & 1 and HEADER.unpack_from(shared, 0)[0] == counter:
                return data if time.time() - when < max(1.0, self.cpu.cycle_ms / 200) else None
            time.sleep(0.0001)
        return None

    def before_cycle(self):
        for transfer in self.takes:
            partner, (_, area, byte), count = transfer["from"][0], transfer["to"], transfer["bytes"]
            data = self._read(self._map(partner), transfer)
            there = data is not None
            if self.present.get(partner) != there:
                self.present[partner] = there
                self.say(f"IO {'ok' if there else 'missing'} {partner}: " + (
                    "its data arrives" if there else f"no data from it, so what it sends to %{area}{byte} is 0"))
            self._area(area)[byte:byte + count] = data if there else bytes(count)

    def after_cycle(self):
        if not self.sends:
            return
        shared = self._map(self.plc)
        counter = HEADER.unpack_from(shared, 0)[0] | 1
        HEADER.pack_into(shared, 0, counter, time.time())
        for transfer in self.sends:
            _, area, byte = transfer["from"]
            count, start = transfer["bytes"], HEADER.size + AREAS[area] + byte
            shared[start:start + count] = bytes(self._area(area)[byte:byte + count]) if self.cpu.state == "RUN" else bytes(count)
        HEADER.pack_into(shared, 0, counter + 1, time.time())

    def status(self):
        partners = sorted({t["from"][0] for t in self.takes})
        return {"sends": sum(t["bytes"] for t in self.sends), "takes": sum(t["bytes"] for t in self.takes),
                "partners": [{"plc": p, "there": bool(self.present.get(p))} for p in partners]}

    def stop(self):
        if self.sends:  # gone: what it sent is old at once
            HEADER.pack_into(self._map(self.plc), 0, 0, 0.0)
        for shared in self.maps.values():
            shared.close()
        self.maps = {}
