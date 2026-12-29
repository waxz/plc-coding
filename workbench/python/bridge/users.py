"""Who may log in to the bridge with a user name and a password. Runs on the TIA PC.

    python -m bridge.users add anna --role engineer    asks for the password twice, not echoed (again: a new password)
    python -m bridge.users role anna commissioner      viewer, engineer or commissioner (bridge/roles.py)
    python -m bridge.users list
    python -m bridge.users remove anna

A login (POST /v1/login) gives the client a session token of its own; the password is stored nowhere, here only
its salted scrypt hash. A session ends after 30 days without use, on logout, and when its user gets a new password
or is removed. The bridge's own token (bridge.token) keeps working beside this, for programs.

Two files, readable by their owner only: the users, which this command writes, and beside it the sessions, which
the running bridge writes. A session is kept as the hash of its token, so neither file lets anyone in.
"""
import argparse
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path

from .activity import Activity
from .roles import ROLES

DAYS = 30
SHORTEST = 10
TRIES = 5  # wrong passwords before the first pause
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")


class LoginRefused(Exception):
    def __init__(self, text, status=401):
        super().__init__(text)
        self.status = status


def default_file():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".config") / "plc-coding" / "bridge.users.json"


def _hash(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


def _read(file):
    try:
        return json.loads(Path(file).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _write(file, content):
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    fresh = file.with_name(file.name + ".new")
    fresh.unlink(missing_ok=True)
    with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        json.dump(content, out, indent=1)
    os.replace(fresh, file)  # whole or not at all


class Users:
    def __init__(self, file, clock=time.time):
        self.file = Path(file)
        self.sessions_file = self.file.with_name(self.file.stem + ".sessions.json")
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions = _read(self.sessions_file)  # sha256 of the token -> {user, salt, used}
        self._wrong = {}  # user ("" for names that do not exist) -> (tries, none before this time)

    def names(self):
        return sorted(_read(self.file))

    def role_of(self, name):
        """Read each time: a changed role counts from the next request on. A user without one only looks."""
        role = _read(self.file).get(name, {}).get("role", "viewer")
        return role if role in ROLES else "viewer"

    def set_role(self, name, role):
        if role not in ROLES:
            raise ValueError("a role: " + ", ".join(ROLES))
        users = _read(self.file)
        if name.lower() not in users:
            return False
        users[name.lower()]["role"] = role
        _write(self.file, users)
        return True

    def set_password(self, name, password, role=None):
        """A new user, or a new password for one. Without a role, a user keeps the one they have; a new one only looks."""
        if not NAME.fullmatch(name):
            raise ValueError("a user name: letters, digits, '.', '_' and '-', at most 40")
        if len(password) < SHORTEST:
            raise ValueError(f"the password needs at least {SHORTEST} characters")
        if role is not None and role not in ROLES:
            raise ValueError("a role: " + ", ".join(ROLES))
        users, salt = _read(self.file), secrets.token_hex(16)
        role = role or users.get(name.lower(), {}).get("role", "viewer")
        users[name.lower()] = {"salt": salt, "hash": _hash(password, salt), "role": role}
        _write(self.file, users)

    def remove(self, name):
        users = _read(self.file)
        if users.pop(name.lower(), None) is None:
            return False
        _write(self.file, users)
        return True

    def login(self, name, password):
        """A new session token. One at a time: a guesser gets no speed from many connections."""
        name = str(name).strip().lower()
        with self._lock:
            users = _read(self.file)
            if not users:
                raise LoginRefused("this bridge has no users yet: on the TIA PC, python -m bridge.users add <name>", 404)
            entry = users.get(name)
            who = name if entry else ""
            count, until = self._wrong.get(who, (0, 0))
            if self._clock() < until:
                raise LoginRefused(f"too many wrong passwords: try again in {int(until - self._clock()) + 1} s", 429)
            # the same work for a name that does not exist: the time taken tells nothing
            found = _hash(str(password), entry["salt"] if entry else "00" * 16)
            if not (entry and hmac.compare_digest(found, entry["hash"])):
                count += 1
                pause = 0 if count < TRIES else min(30 * 2 ** (count - TRIES), 900)
                self._wrong[who] = (count, self._clock() + pause)
                raise LoginRefused("wrong user name or password")
            self._wrong.pop(name, None)
            token, now = secrets.token_urlsafe(32), self._clock()
            self._sessions = {k: s for k, s in self._sessions.items() if self._alive(s, users, now)}
            self._sessions[self._key(token)] = {"user": name, "salt": entry["salt"], "used": now}
            _write(self.sessions_file, self._sessions)
            return token

    @staticmethod
    def _key(token):
        return hashlib.sha256(token.encode()).hexdigest()

    @staticmethod
    def _alive(session, users, now):
        # the salt changes with the password: a new password, or no such user, ends the sessions
        return now - session["used"] < DAYS * 86400 and users.get(session["user"], {}).get("salt") == session["salt"]

    def user_of(self, token):
        """The user a session token belongs to, or None."""
        with self._lock:
            session = self._sessions.get(self._key(token))
            if not session or not self._alive(session, _read(self.file), self._clock()):
                return None
            if self._clock() - session["used"] > 3600:  # written once an hour, not with every request
                session["used"] = self._clock()
                _write(self.sessions_file, self._sessions)
            return session["user"]

    def logout(self, token):
        with self._lock:
            if self._sessions.pop(self._key(token), None) is None:
                return False
            _write(self.sessions_file, self._sessions)
            return True


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m bridge.users", description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=("add", "role", "list", "remove"))
    parser.add_argument("name", nargs="?")
    parser.add_argument("new_role", nargs="?", metavar="role", choices=ROLES)
    parser.add_argument("--role", choices=ROLES, help="viewer looks; engineer also changes TIA projects and simulators; "
                                                      "commissioner also real PLCs")
    parser.add_argument("--file", default=str(default_file()))
    arguments = parser.parse_args(argv)
    users = Users(arguments.file)
    log = Activity(Path(arguments.file).parent / "activity")
    me = {"user": f"{getpass.getuser()} at the PC", "program": "bridge.users"}
    if arguments.action == "list":
        print("\n".join(f"{name:<20} {users.role_of(name)}" for name in users.names()) or "no users yet: python -m bridge.users add <name>")
        return 0
    if not arguments.name:
        parser.error("which user?")
    if arguments.action == "role":
        role = arguments.new_role or arguments.role
        if not role:
            parser.error("which role? " + ", ".join(ROLES))
        if arguments.name.lower() not in users.names():
            print("no such user", file=sys.stderr)
            return 2
        log.record("user role", me, what=f"{arguments.name.lower()}: {users.role_of(arguments.name.lower())} -> {role}")
        users.set_role(arguments.name, role)
        print(f"{arguments.name} is {role} from the next request on")
        return 0
    if arguments.action == "remove":
        log.record("user removed", me, what=arguments.name.lower())
        print("removed; its logins have ended" if users.remove(arguments.name) else "no such user")
        return 0
    if not sys.stdin.isatty():
        print("a password is asked for: run this in a terminal of your own", file=sys.stderr)
        return 2
    try:
        password = getpass.getpass(f"  password for {arguments.name} (at least {SHORTEST} characters): ")
        if password != getpass.getpass("  once more: "):
            print("not the same: nothing changed", file=sys.stderr)
            return 2
        known = arguments.name.lower() in users.names()
        role = arguments.role or arguments.new_role
        if not known and not role:
            role = input("  role: viewer (looks), engineer (TIA projects and simulators) or commissioner (real PLCs too): ").strip().lower()
        users.set_password(arguments.name, password, role)
        log.record("user password" if known else "user added", me, what=f"{arguments.name.lower()}: {users.role_of(arguments.name.lower())}")
    except (KeyboardInterrupt, EOFError):
        print("\ncancelled: nothing changed")
        return 2
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    print(f"{arguments.name} can log in now as {users.role_of(arguments.name.lower())}, without a restart of the bridge")
    return 0


if __name__ == "__main__":
    sys.exit(main())
