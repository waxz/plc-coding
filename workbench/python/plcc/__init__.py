"""plc-coding's core: one workflow (pull, verify, push, compile) for every PLC vendor, through adapters.

    python -m plcc pull ./line1 --vendor siemens --project 'C:\\Projects\\Line1\\Line1.ap21' --via https://tia-pc.example.com
    python -m plcc verify ./line1
    python -m plcc status ./line1
    python -m plcc push ./line1 [--dry-run]
    python -m plcc compile ./line1

Adapters: siemens (tia.exe). Sessions: local (on the Windows PC), https://... (bridge), ssh:user@host.
"""
from .adapter import Adapter, Entry, Report, changed, read_manifest

ADAPTERS = {}


def adapter_class(vendor):
    if vendor == "siemens":
        from .siemens import SiemensAdapter
        return SiemensAdapter
    raise ValueError(f"no adapter for vendor '{vendor}' yet (have: siemens)")


def session(via):
    """A TIA session for 'local', 'https://...' / 'http://...' (the bridge) or 'ssh:user@host'."""
    if via.startswith(("https://", "http://")):
        from bridge.client import HttpTia
        return HttpTia(via)
    if via.startswith("ssh:"):
        from tia.remote import RemoteTia
        return RemoteTia(via[4:], no_save=True)
    if via == "local":
        from tia import Tia
        return Tia(no_save=True)
    raise ValueError(f"--via: local, https://host or ssh:user@host, not '{via}'")


def connect(vendor, via):
    return adapter_class(vendor)(session(via), via=via)
