"""The tank for softplc: the pump fills it, the consumers empty it, the sensor reads it. Not part of the PLC program."""
from softplc.extensions import Extension


class Tank(Extension):
    level = 50.0  # %

    def before_cycle(self, cpu):  # what the sensor says
        broken = cpu.read("%M100.1")
        cpu.write("%IW64:Int", -32768 if broken else int(self.level * 276.48))

    def after_cycle(self, cpu):  # what the pump and the consumers do in one cycle
        seconds = cpu.cycle_ms / 1000
        flow = 8.0 if cpu.read("%Q0.0") and not cpu.read("%M100.0") else 0.0
        self.level = min(100.0, max(0.0, self.level + (flow - 2.0) * seconds))
