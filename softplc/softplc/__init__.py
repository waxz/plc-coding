"""softplc: run a Siemens S7-1500 PLC project (SCL, LAD) on any machine, before it goes to TIA Portal.

    from softplc import Cpu, load, run_script
    cpu = Cpu(load("my-project")).start()
    cpu.advance(1.0)
"""
from . import _frontend  # noqa: F401  (makes sclang importable)
from .cpu import Cpu
from .program import load
from .script import run as run_script

__version__ = "0.1.0"
__all__ = ["Cpu", "load", "run_script", "__version__"]
