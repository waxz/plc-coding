"""Extensions: what a real plant or a Siemens feature adds around the program.

An extension can
- register instructions and instance data types (technology objects: MC_Power, MC_MoveAbsolute, ...);
- add data blocks (a technology object's DB, a PROFINET device's diagnostic data);
- run before and after each cycle: copy a plant model's sensors into %I, read %Q into its actuators,
  simulate a PROFINET IO device, an axis, a drive.

    from softplc.extensions import Extension

    class Tank(Extension):
        "A tank: the pump (%Q0.0) fills it, the level goes to %IW64."
        def before_cycle(self, cpu):
            self.level = getattr(self, "level", 0.0) + (0.5 if cpu.read("%Q0.0") else -0.1)
            cpu.write("%IW64:Int", max(0, int(self.level)))

Load them in code (Cpu(..., extensions=[Tank()])), with --extension module:Class, or from softplc.json
in the project folder: {"extensions": ["plant.tank:Tank"], "cycle_ms": 10}.
"""
import importlib


class Extension:
    name = ""

    def install(self, cpu):
        """When added to the CPU: register instructions here (cpu.registry.add(...))."""

    def started(self, cpu):
        """After the DBs are built, before the startup OBs: add DBs here (cpu.dbs["NAME"] = Struct)."""

    def before_cycle(self, cpu):
        """Before the program runs: write the inputs (the process image of inputs)."""

    def after_cycle(self, cpu):
        """After the program ran: read the outputs."""


def make(spec):
    """An Extension from an instance, a class, or "module:Class" (with optional "module:Class:arg=value,...")."""
    if isinstance(spec, Extension):
        return spec
    if isinstance(spec, type) and issubclass(spec, Extension):
        return spec()
    if isinstance(spec, str):
        module, _, rest = spec.partition(":")
        name, _, options = rest.partition(":")
        found = getattr(importlib.import_module(module), name or "Extension")
        kwargs = dict(item.split("=", 1) for item in options.split(",") if item) if options else {}
        return found(**kwargs)
    raise TypeError(f"not an extension: {spec!r}")
