"""Which program talks to the bridge: sent with every request (X-Client), so that the bridge can say who holds the turn.

{"id", "program", "host", "pid", "folder"?, "account"?}. The editor gives its own to the Python it starts, in PLC_CLIENT, so all of
one window count as one. It is what a program says about itself, for people to read: it decides nothing. The user
beside it comes from the login to the bridge; the account is who is logged in to PLC Proof in that editor.
"""
import json
import os
import platform
import re
import secrets
import sys
from pathlib import Path

FIELDS = ("id", "program", "host", "pid", "folder", "account")
_own = secrets.token_hex(3)


def mine():
    try:
        given = json.loads(os.environ.get("PLC_CLIENT") or "{}")
    except ValueError:
        given = {}
    if not isinstance(given, dict) or not given.get("program"):
        script = Path(sys.argv[0] or "python")
        name = f"-m {script.parent.name}" if script.name == "__main__.py" else script.name
        word = sys.argv[1] if len(sys.argv) > 1 and re.fullmatch(r"[a-z-]{2,20}", sys.argv[1]) else ""
        given = {"id": _own, "program": f"python {name} {word}".strip()}
    return {**given, "host": platform.node(), "pid": os.getpid()}


def header():
    return json.dumps(mine())  # ASCII: other letters are escaped


def read(text):
    """The fields of a header, as short plain text; {} for an older client, which sends none."""
    try:
        said = json.loads(text or "{}")
    except ValueError:
        return {}
    if not isinstance(said, dict):
        return {}
    return {k: "".join(c for c in str(said[k]) if c.isprintable())[:80] for k in FIELDS if said.get(k)}


class Asker(str):
    """Who asks for a change, as text for the person who confirms it, and where that person is asked: user is proven by
    the login; window is the id of the editor's window that asked, "" for a script (only for showing); real: whether the user's
    role covers real PLCs."""

    def __new__(cls, text, user="", window="", real=False):
        made = super().__new__(cls, text)
        made.user, made.window, made.real = user or "", window or "", real
        return made


def is_editor(who):
    """Whether it is a window of the editor: one that shows confirmations."""
    return str(who.get("program", "")).startswith("PLC Proof") and bool(who.get("id"))


def describe(who):
    """'PLC Proof 0.46.0 #3fa1c2 on TIA-PC (bridge-test), user anna'"""
    text = who.get("program") or "an older program that does not say its name"
    text += f" #{who['id']}" if who.get("id") else ""
    text += f" on {who['host']}" if who.get("host") else ""
    text += f" ({who['folder']})" if who.get("folder") else ""
    return text + (f", user {who.get('account') or who['user']}" if who.get("account") or who.get("user") else "")


def person(who, role=""):
    """'anna (bridge login line1, commissioner)': the account the editor names, with the login that proves it; the login
    alone when they are the same or there is no account."""
    user, account = who.get("user") or "the bridge token", who.get("account")
    login = "" if not who.get("user") else f"bridge login {user}" if account and account != user else ""
    inside = ", ".join(x for x in (login, role) if x)
    return (account or user) + (f" ({inside})" if inside else "")
