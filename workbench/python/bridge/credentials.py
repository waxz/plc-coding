"""Where a client keeps the bridge's secrets: a file only its owner can read, one entry per bridge.

    ~/.config/plc-coding/credentials.json        (PLC_CODING_CREDENTIALS replaces the path)
    {"https://tia-pc.example.com": {"bridge_token": "...", "cf_access_client_id": "...", "cf_access_client_secret": "..."}}

Environment variables (PLC_BRIDGE_TOKEN, CF_ACCESS_CLIENT_ID, CF_ACCESS_CLIENT_SECRET) win over the file.
The file is refused when others can read it (on Linux and macOS), so a slip with chmod is noticed.
Fill it with ``python -m bridge login <url>``, which asks without echoing. After a login with a user name and a
password, "bridge_token" is that login's session and "user" says whose it is; the password is not kept.
"""
import functools
import http.client
import json
import urllib.request
import re
import os
import socket
import stat
from pathlib import Path
from urllib.parse import urlparse

FIELDS = ("bridge_token", "cf_access_client_id", "cf_access_client_secret")
ENVIRONMENT = {"bridge_token": "PLC_BRIDGE_TOKEN", "cf_access_client_id": "CF_ACCESS_CLIENT_ID",
               "cf_access_client_secret": "CF_ACCESS_CLIENT_SECRET"}


class CredentialsError(Exception):
    pass


def path():
    configured = os.environ.get("PLC_CODING_CREDENTIALS")
    if configured:
        return Path(configured)
    base = os.environ.get("XDG_CONFIG_HOME") or (os.environ.get("APPDATA") if os.name == "nt" else None) \
        or Path.home() / ".config"
    return Path(base) / "plc-coding" / "credentials.json"


def key(url):
    """One entry per bridge: scheme and host, without path or trailing slash."""
    parsed = urlparse(url.strip())
    return f"{parsed.scheme}://{parsed.netloc}".lower()


def direct(url):
    """The URL to connect to. The bridge listens on 127.0.0.1 only: for "localhost" Windows tries ::1 first, and takes
    about two seconds, at every connection, to see that nothing is there."""
    return re.sub(r"^(https?://)localhost(?=[:/]|$)", r"\g<1>127.0.0.1", url.strip(), flags=re.IGNORECASE)


class _HereConnection(http.client.HTTPConnection):
    """To this machine. Waiting for a connection with a timeout often ends only at Windows' next clock tick, up to
    16 ms later, where the connection itself takes 0.3 ms: it is made without one, as nothing here stays unanswered."""

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port))
        self.sock.settimeout(self.timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)


class _Here(urllib.request.HTTPHandler):
    def http_open(self, request):
        return self.do_open(_HereConnection, request)


@functools.lru_cache(maxsize=8)  # making one takes longer than a request on this machine
def _opener(here, handlers):
    return urllib.request.build_opener(*([urllib.request.ProxyHandler({}), _Here()] if here else []), *handlers)


def opened(request, timeout, *handlers):
    """urlopen for a request to the bridge; one on this machine is never reached through a proxy."""
    return _opener(urlparse(request.full_url).hostname in ("127.0.0.1", "::1"), handlers).open(request, timeout=timeout)


def not_running_hint(url):
    """What to do when nothing answers at url; "" for a bridge on another machine."""
    if urlparse(url.strip()).hostname not in ("localhost", "127.0.0.1"):
        return ""
    return ("\nNo bridge is running at this address. On the TIA PC, start it in a window of its own and leave that "
            "window open:  .\\scripts\\start-bridge.ps1  (from the repository root)")


def _read(file):
    if not file.exists():
        return {}
    if os.name != "nt":
        mode = file.stat().st_mode
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise CredentialsError(f"{file} can be read by others (mode {stat.S_IMODE(mode):o}): run chmod 600 {file}")
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except ValueError as error:
        raise CredentialsError(f"{file} is not valid JSON: {error}") from None


def load(url):
    """{field: value} for the bridge at url: the environment first, then the file."""
    stored = _read(path()).get(key(url), {})
    return {field: os.environ.get(ENVIRONMENT[field]) or stored.get(field) for field in FIELDS}


def user(url):
    """Whose login is stored for url, or "" (the bridge's own token, or nothing)."""
    return "" if os.environ.get("PLC_BRIDGE_TOKEN") else _read(path()).get(key(url), {}).get("user", "")


def save(url, values, user=""):
    """Adds or replaces the entry for url; empty values keep what was stored. user: whose login the token is."""
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(file.parent, 0o700)
    everything = _read(file)
    entry = everything.get(key(url), {})
    entry.update({k: v for k, v in values.items() if k in FIELDS and v})
    if values.get("bridge_token"):
        entry.pop("user", None)
        if user:
            entry["user"] = user
    everything[key(url)] = entry
    data = json.dumps(everything, indent=1).encode("utf-8")
    descriptor = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as out:
        out.write(data)
    if os.name != "nt":
        os.chmod(file, 0o600)
    return file


def forget(url):
    file = path()
    everything = _read(file)
    if everything.pop(key(url), None) is not None:
        save_all = json.dumps(everything, indent=1).encode("utf-8")
        descriptor = os.open(file, os.O_WRONLY | os.O_TRUNC)
        with os.fdopen(descriptor, "wb") as out:
            out.write(save_all)
        return True
    return False
