"""Actions that change a PLC are for a person, never for an AI agent.

The project's rule: a human programmer authors every change, and the AI only drafts and checks.
A download, a write or a force can move a machine, so these refuse to run inside an AI agent's
shell. Claude Code marks its shells and the programs they start with ``CLAUDECODE=1``, Kilo Code's engine
carries ``KILO_CLIENT``.

This guards against mistakes, not against an attacker: a process can drop the variable. The other
layers are the deny rules in ``.claude/settings.json`` and the confirmation a person gives in VS
Code or in TIA Portal.
"""
import os

AGENT_MARKERS = ("CLAUDECODE", "KILO_CLIENT")


class HumanOnly(PermissionError):
    pass


def agent():
    """The marker that shows an AI agent started this process, or None."""
    return next((name for name in AGENT_MARKERS if os.environ.get(name)), None)


def require_person(action):
    """Raises HumanOnly when an AI agent runs this process."""
    marker = agent()
    if marker:
        raise HumanOnly(f"{action} changes a PLC and is for a person only: it is refused here because "
                        f"{marker} is set (an AI agent started this process). Run it yourself from "
                        "VS Code or a terminal you opened, or do it in TIA Portal.")
