"""Client-side commands for a bridge:

    python -m bridge login  https://tia-pc.example.com     asks for the secrets (not echoed), saves them, checks
    python -m bridge login  https://... --user anna        with a user name and its password instead of the token
    python -m bridge logout https://...                    ends that login
    python -m bridge activity https://... [--last 50]      who did what, and whether that log was changed since the last look
    python -m bridge check  https://tia-pc.example.com     health through Cloudflare Access and the bridge
    python -m bridge forget https://tia-pc.example.com     removes the stored secrets
    python -m bridge instances https://...                 PLCSIM Advanced instances on the PC
    python -m bridge read  https://... --address 192.168.0.1 '"Data".speed' ...          (--protocol s7: %MW10 ...)
    python -m bridge write https://... --address 192.168.0.1 '"Cmd".start=true'
    python -m bridge test  https://... --address 192.168.0.1 test.txt                    (set / expect / wait)
    python -m bridge download https://... --project 'C:\\Projects\\X\\X.ap21' --device PLC1 --interface PLCSIM
"""
import argparse
import getpass
import json
import re
import sys
import uuid
import urllib.error
import urllib.request
from urllib.parse import urlparse

from . import credentials, identity

AGENT = "plc-coding-bridge-client/1"


def headers_for(url, token=True):
    found = credentials.load(url)
    headers = {"User-Agent": AGENT, "X-Client": identity.header()}
    if token and found["bridge_token"]:
        headers["Authorization"] = f"Bearer {found['bridge_token']}"
    if found["cf_access_client_id"]:
        headers["CF-Access-Client-Id"] = found["cf_access_client_id"]
        headers["CF-Access-Client-Secret"] = found["cf_access_client_secret"] or ""
    return headers


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # a password goes where it was sent, and nowhere else


def _login_of(url):
    """The headers of the login that is stored, None without one."""
    return headers_for(url) if credentials.user(url) else None


def _end(url, headers):
    """Ends a login that another one took the place of: programs that still run with it then take up the new one."""
    if headers:
        try:
            credentials.opened(urllib.request.Request(credentials.direct(credentials.key(url)) + "/v1/logout", method="POST", data=b"{}",
                                                          headers=headers), timeout=20).close()
        except (urllib.error.URLError, OSError):
            pass  # unused, it ends by itself


def _ask(url, path, headers, body=None):
    """One request that a login is made of. A redirect is not followed: it is Cloudflare Access's own login page."""
    request = urllib.request.Request(credentials.direct(credentials.key(url)) + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={**headers, "Content-Type": "application/json"})
    try:
        with credentials.opened(request, 20, _Stay) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        try:
            why = json.loads(error.read())["error"]
        except (ValueError, KeyError, TypeError):
            why = "Cloudflare Access refuses this machine: its client ID or secret is missing or wrong" if error.code in (302, 303, 307, 403) \
                else f"HTTP {error.code}"
        raise ValueError(why) from None
    except ValueError:
        raise ValueError("this address does not answer as a bridge") from None
    except (urllib.error.URLError, OSError) as error:
        raise ValueError(f"not reachable: {getattr(error, 'reason', error)}{credentials.not_running_hint(url)}") from None


def _with(headers, access):
    """The headers with new Cloudflare Access keys, before those are stored."""
    names = {"cf_access_client_id": "CF-Access-Client-Id", "cf_access_client_secret": "CF-Access-Client-Secret"}
    return {**headers, **{names[k]: v for k, v in access.items() if v}}


def sign_in(url, user, password, access=None):
    """Trades a user name and its password for a login of this machine, and keeps that. ValueError: why not.
    access: new Cloudflare Access keys, kept when the login works."""
    before = _login_of(url)
    try:
        said = _ask(url, "/v1/login", _with(headers_for(url, token=False), access or {}), {"user": user, "password": password})
    except ValueError as error:
        raise ValueError("this bridge is older than logins: update it on the TIA PC and restart it"
                         if str(error) == "missing or wrong token" else str(error)) from None
    credentials.save(url, {**(access or {}), "bridge_token": said["token"]}, user=said["user"])
    _end(url, before)
    return said["user"]


def _is_token(url, secret, access):
    """Whether the bridge takes this as its own token. ValueError when it cannot be asked."""
    try:
        said = _ask(url, "/v1/health", {**_with(headers_for(url, token=False), access), "Authorization": f"Bearer {secret}"})
    except ValueError as error:
        if str(error) == "missing or wrong token":
            return False
        raise
    return not said.get("user")


def connect(url, user="", secret="", access_id="", access_secret=""):
    """What the editor's form says: a user and a password, or the bridge's token, and the Cloudflare Access keys.
    The name alone decides nothing: without a secret it stands for the login that is stored, and beside the bridge's
    token it is not used. Nothing is kept unless the bridge takes it. Returns {"user"}."""
    user = user.strip()
    access = {"cf_access_client_id": access_id.strip(), "cf_access_client_secret": access_secret.strip()}
    secret = secret if user else secret.strip()
    if not all(v.isascii() and v.isprintable() for v in [*access.values(), "" if user else secret]):
        raise ValueError("a token or key holds a character that none has: copy it again")
    if user and secret:
        if not re.fullmatch(r"[!-~]{32,}", secret.strip()) or not _is_token(url, secret.strip(), access):  # no bridge's token is shorter
            return {"user": sign_in(url, user, secret, access)}
        secret = secret.strip()
    elif user and credentials.user(url).lower() != user.lower():
        raise ValueError(f"type the password of {user}, or the bridge's token")
    before, headers = _login_of(url), _with(headers_for(url), access)
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    if "Authorization" not in headers:
        raise ValueError("type a user and the password, or the bridge's token")
    try:
        _ask(url, "/v1/health", headers)
    except ValueError as error:
        why = "the bridge refuses this token" if secret or not user else f"the login of {user} has ended: type the password"
        raise ValueError(why if str(error) == "missing or wrong token" else str(error)) from None
    credentials.save(url, {**access, "bridge_token": secret} if secret else access)
    if secret:
        _end(url, before)
    return {"user": credentials.user(url)}


def sign_out(url):
    """Ends the login at the bridge and forgets it here; the Cloudflare Access secrets stay. False: there was none."""
    if not credentials.user(url):
        return False
    _end(url, headers_for(url))  # here it is gone in any case
    kept = {k: v for k, v in credentials.load(url).items() if k != "bridge_token" and v}
    credentials.forget(url)
    if kept:
        credentials.save(url, kept)
    return True


def _seen_file(url):
    import hashlib
    return credentials.path().parent / f"seen-{hashlib.sha1(credentials.key(url).encode()).hexdigest()[:12]}.json"


def activity(url, last=200, anew=False):
    """The bridge's log of who did what: {"entries", "problems", "since", "head"}. ValueError: why there is none.

    The last line seen is kept on this machine, and looked for the next time (bridge/activity.py): so a log that was
    cut or rewritten on the TIA PC shows here. anew: forget that line, after the log was rightly started anew."""
    from .activity import digest, problems

    def get(query):
        try:
            with credentials.opened(urllib.request.Request(f"{credentials.direct(credentials.key(url))}/v1/activity?{query}",
                                                               headers=headers_for(url)), timeout=30) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            try:
                why = json.loads(error.read())["error"]
            except (ValueError, KeyError, TypeError):
                why = f"HTTP {error.code}"
            raise ValueError("this bridge is older than the activity log: update it on the TIA PC and restart it"
                             if why in ("not found", "take the lease first (POST /v1/lease)") else why) from None
        except (urllib.error.URLError, OSError) as error:
            raise ValueError(f"not reachable: {getattr(error, 'reason', error)}{credentials.not_running_hint(url)}") from None

    def number(line):
        try:
            return json.loads(line).get("n")
        except (ValueError, AttributeError):
            return None

    try:
        kept = {} if anew else json.loads(_seen_file(url).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    seen = (kept["n"], kept["hash"]) if kept.get("n") else None
    page = get(f"last={max(1, min(int(last), 500))}")
    lines, head = page["lines"], page["head"]
    first = next(filter(None, map(number, lines)), 0)
    if seen and seen[0] < first:  # everything since the last look
        lines, at = [], seen[0] - 1
        while at < head["n"]:
            more = get(f"since={at}")["lines"]
            reached = next(filter(None, map(number, reversed(more))), 0)
            if reached <= at:
                break
            lines, at = lines + more, reached
        first = next(filter(None, map(number, lines)), 0)
    wrong = problems(lines, "" if first == 1 else None, seen)
    since = kept.get("since", first)
    if lines and not wrong:
        file = _seen_file(url)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"n": number(lines[-1]), "hash": digest(lines[-1]), "since": since}), encoding="utf-8")
    entries = [json.loads(line) for line in lines if number(line)][-int(last):]
    return {"entries": entries, "problems": wrong, "since": since, "head": head}


def status(url, timeout=5):
    """For the editor's indicator, without printing: {"token": "missing"|"ok"|"wrong"|"untested", "connected": bool,
    "detail": why not, "user": whose login it is, "holder": who has the turn (None: free; absent: not known)}.
    Without a token the bridge answers 401, which still shows it is there."""
    try:
        headers, user = headers_for(url), credentials.user(url)
        access = "CF-Access-Client-Id" in headers
    except credentials.CredentialsError as error:
        return {"token": "missing", "connected": False, "detail": str(error)}
    token = "Authorization" in headers
    unproven = "untested" if token else "missing"
    try:
        with credentials.opened(urllib.request.Request(credentials.direct(credentials.key(url)) + "/v1/health", headers=headers),
                                    timeout=timeout) as response:
            said = json.loads(response.read())
        found = {"token": "ok" if token else "missing", "connected": True, "detail": "", "user": user, "access": access,
                 "role": said.get("role", ""), **({"opcua_auto": said["opcua_auto"]} if "opcua_auto" in said else {})}
        if "holder" in said:
            found["holder"] = said["holder"]
        elif "lease" in said:  # an older bridge says only whether, not who
            found["holder"] = {"text": "somebody; update the bridge to see who"} if said["lease"] else None
        return found
    except urllib.error.HTTPError as error:
        if error.code == 401 and "missing or wrong token" in error.read().decode("utf-8", "replace"):
            return {"token": "wrong" if token else "missing", "connected": True, "detail": "", "user": user, "access": access}
        return {"token": unproven, "connected": False, "access": access, "detail": f"HTTP {error.code}"}
    except (urllib.error.URLError, OSError, ValueError) as error:
        return {"token": unproven, "connected": False, "access": access, "detail": str(getattr(error, "reason", error))}


def check(url):
    """0 when the bridge answers through Access; prints what went wrong otherwise."""
    found = credentials.load(url)
    if not found["bridge_token"]:
        print(f"no bridge token for {credentials.key(url)}: python -m bridge login {credentials.key(url)}")
        return 2
    request = urllib.request.Request(credentials.direct(credentials.key(url)) + "/v1/health", headers=headers_for(url))
    try:
        with credentials.opened(request, timeout=20) as response:
            said = json.loads(response.read())
            holder = said.pop("holder", None)
            print(f"ok: {said}")
            print(f"the turn: {holder['text']}; last used {holder['idle']} s ago, free after {holder['free_in']} s without use"
                  if holder else "the turn: free" if not said.get("lease") else "the turn: taken; this older bridge does not say by whom")
            return 0
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        if error.code == 401 and "missing or wrong token" in body:
            print("401 from the bridge: the bridge token is wrong (or was rotated), or the login has ended")
        elif error.code == 403 and "Cloudflare Access" in body:
            print("403 from Cloudflare Access: the service token is missing, wrong, or not in the Service Auth policy")
        elif error.code == 403 and "1010" in body:
            print("403 error 1010 from Cloudflare: the client was taken for a bot")
        elif error.code in (502, 530):
            print(f"{error.code}: the tunnel is down or the bridge is not running on the PC")
        else:
            print(f"HTTP {error.code}: {body[:200]}")
        return 1
    except (urllib.error.URLError, OSError) as error:
        print(f"not reachable: {error}{credentials.not_running_hint(url)}")
        return 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m bridge", description=__doc__.split("\n\n")[0])
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("login").add_argument("--user", help="log in with this user's password instead of the bridge's token")
    actions.choices["login"].add_argument("url")
    log = actions.add_parser("activity", help="who did what through the bridge, and whether that log is intact")
    log.add_argument("url")
    log.add_argument("--last", type=int, default=50)
    log.add_argument("--anew", action="store_true", help="the log was rightly started anew: check it from now on")
    for name in ("logout", "check", "forget", "instances", "scan"):
        actions.add_parser(name).add_argument("url")
    reach = actions.add_parser("reach", help="which PC interfaces reach a PLC (TIA goes online, then offline)")
    reach.add_argument("url")
    reach.add_argument("--project", required=True)
    reach.add_argument("--address", required=True)
    reach.add_argument("--device")
    for name, text in (("read", "read tags"), ("write", "write tags: TAG=VALUE ..."), ("test", "run a test script")):
        step = actions.add_parser(name, help=text)
        step.add_argument("url")
        step.add_argument("--protocol", choices=("opcua", "s7"), default="opcua")
        step.add_argument("--address", required=True, help="the PLC's IP address")
        step.add_argument("--rack", type=int)
        step.add_argument("--slot", type=int)
        step.add_argument("--port", type=int)
        step.add_argument("items", nargs="+", help={"read": "tags", "write": "TAG=VALUE", "test": "script file"}[name])
    diagnose = actions.add_parser("diagnose", help="why a PLC's TCP client cannot reach a server on the PC (reads only)")
    diagnose.add_argument("url")
    diagnose.add_argument("--plc", required=True, help="the PLC's IP address")
    diagnose.add_argument("--server", default="", help="the address the PLC connects to")
    diagnose.add_argument("--port", type=int, default=0, help="the server's TCP port")
    diagnose.add_argument("--status", help="a STATUS the PLC reported (16#80C6, 32966)")
    diagnose.add_argument("--status-tag", help="or read it from the PLC over OPC UA, e.g. '\"TcpDemo_DB\".client.lastError'")
    diagnose.add_argument("--client", help="a TcpFrame_Client instance, e.g. '\"TcpDemo_DB\".client': its server address and port, "
                                           "lastError, connected and attempts are read over OPC UA")
    diagnose.add_argument("--json", action="store_true")
    netscan = actions.add_parser("netscan", help="devices on a subnet of the PC (ping + TCP connect, slowly; "
                                                 "a real network needs a person to confirm)")
    netscan.add_argument("url")
    netscan.add_argument("subnet", help="e.g. 192.168.0.0/24, at most 256 addresses")
    netscan.add_argument("--ports", help="comma-separated, instead of the industrial default")
    netscan.add_argument("--rate", type=float, default=20)
    capture = actions.add_parser("capture", help="listen on a PC adapter (passive), keep headers, analyze")
    capture.add_argument("url")
    capture.add_argument("--adapter", required=True, help="the adapter's name or id (python -m bridge adapters)")
    capture.add_argument("--seconds", type=float, default=30)
    capture.add_argument("--json", action="store_true")
    actions.add_parser("adapters", help="the PC's network adapters").add_argument("url")
    download = actions.add_parser("download", help="download (PLCSIM directly; a real PLC after a person confirms at the PC)")
    download.add_argument("url")
    download.add_argument("--project", required=True, help="the project, as a path on the PC")
    download.add_argument("--device", required=True)
    download.add_argument("--interface", required=True, help="PC interface, e.g. PLCSIM or an adapter name")
    download.add_argument("--changes", action="store_true")
    download.add_argument("--hardware", action="store_true")
    download.add_argument("--allow-stop", action="store_true")
    download.add_argument("--answer", action="append", default=[], metavar="QUESTION=CHOICE")
    download.add_argument("--trust-plc", action="store_true")
    arguments = parser.parse_args(argv)
    try:
        if arguments.action == "forget":
            print("removed" if credentials.forget(arguments.url) else "nothing stored for it")
            return 0
        if arguments.action == "login":
            if not sys.stdin.isatty():
                print("login asks for secrets: run it in a terminal of your own", file=sys.stderr)
                return 2
            if arguments.user:
                try:
                    print(f"logged in as {sign_in(arguments.url, arguments.user, getpass.getpass('  password: '))}")
                except ValueError as error:
                    print(error, file=sys.stderr)
                    return 1
                except (KeyboardInterrupt, EOFError):
                    print("\nlogin cancelled: nothing changed")
                    return 2
                return check(arguments.url)
            print(f"Secrets for {credentials.key(arguments.url)} (input is not shown; Enter keeps a stored value)")
            try:
                values = {
                    "bridge_token": getpass.getpass("  bridge token: ").strip(),
                    "cf_access_client_id": getpass.getpass("  CF Access client id (ends in .access): ").strip(),
                    "cf_access_client_secret": getpass.getpass("  CF Access client secret: ").strip(),
                }
            except (KeyboardInterrupt, EOFError):  # Ctrl+C at a prompt is an answer, not a failure to report
                print("\nlogin cancelled: nothing changed")
                return 2
            print(f"saved to {credentials.save(arguments.url, values)} (readable by you only)")
            return check(arguments.url)
        if arguments.action == "activity":
            from .activity import text_of
            try:
                found = activity(arguments.url, arguments.last, arguments.anew)
            except ValueError as error:
                print(error, file=sys.stderr)
                return 1
            print("\n".join(map(text_of, found["entries"])))
            for problem in found["problems"]:
                print(f"NOT intact: {problem}", file=sys.stderr)
            if not found["problems"]:
                print(f"intact, as far as this machine has seen it: since entry {found['since']}")
            return 1 if found["problems"] else 0
        if arguments.action == "logout":
            print("logged out" if sign_out(arguments.url) else "no login with a user name is stored for it")
            return 0
        if arguments.action == "check":
            return check(arguments.url)
        return plc_action(arguments)
    except credentials.CredentialsError as error:
        print(error, file=sys.stderr)
        return 2


def plc_action(arguments):
    from tia import BridgeTurn, TiaError
    from .client import HttpTia
    try:
        with HttpTia(arguments.url, keep_lease=True, lease=False) as tia:  # shares this user's lease, when it needs one
            if arguments.action == "instances":
                print(json.dumps(tia.plc_instances(), indent=1))
                return 0
            if arguments.action == "scan":
                for entry in tia.plc_scan():
                    chosen = entry.get("interface", {})
                    print(f"{chosen.get('description') or chosen.get('name')} {chosen.get('addresses') or ''}")
                    for device in entry.get("devices", []):
                        print(f"   {json.dumps(device)}")
                    if entry.get("error"):
                        print(f"   ({entry['error']})")
                return 0
            if arguments.action == "reach":
                with BridgeTurn(uuid.uuid4().hex, url=arguments.url):  # no other job switches the project meanwhile
                    try:
                        tia.run("project", "use", arguments.project)
                        found = tia.reach(arguments.address, arguments.device)
                    finally:
                        tia.close(turn=True)
                for item in found["interfaces"]:
                    mark = "reached" if item["reached"] else "no     "
                    print(f"{mark} {item['interface']}  {item['state']} {item.get('reason', '')}".rstrip())
                return 0
            if arguments.action == "adapters":
                for a in tia.plc_adapters():
                    print(f"{a['name']:28} {', '.join(a.get('addresses') or []):18} {a['description']}  {a['id']}")
                return 0
            if arguments.action == "netscan":
                ports = [int(p) for p in arguments.ports.split(",")] if arguments.ports else None
                result = tia.net_scan(arguments.subnet, ports, arguments.rate)
                for d in result["devices"]:
                    ports = ", ".join(f"{p} {n}" for p, n in d["ports"].items())
                    ping = f"{d['ping_ms']} ms" if d["ping_ms"] is not None else ""
                    print(f"{d['ip']:15} {d['mac'] or '-':17} {d['vendor'] or '':20} {d['kind']:28} {ping:8} {ports}")
                for f in result["findings"]:
                    print(f"! {f['text']}  → {f['remedy']}")
                print(f"{len(result['devices'])} devices on {arguments.subnet} ({result['kind']} network)", file=sys.stderr)
                return 0
            if arguments.action == "capture":
                from netdiag import report as net_report
                result = tia.net_capture(arguments.adapter, arguments.seconds)
                print(json.dumps(result, indent=1) if arguments.json else net_report(result))
                if result.get("file"):
                    print(f"capture kept on the PC: {result['file']} (headers only, {result['snap']} bytes per frame)",
                          file=sys.stderr)
                return 1 if any(f["level"] == "error" for f in result["findings"]) else 0
            if arguments.action == "diagnose":
                from .diagnose import report
                status, connected, attempts = arguments.status, None, None
                if arguments.status_tag or arguments.client:
                    with tia.connect_plc("opcua", arguments.plc) as plc:
                        if arguments.client:
                            names = [f"{arguments.client}.{n}" for n in ("lastError", "connected", "attempts",
                                                                          "ip1", "ip2", "ip3", "ip4", "port")]
                            status, connected, attempts, *ip, port = plc.read(*names).values()
                            arguments.server = arguments.server or ".".join(str(b) for b in ip)
                            arguments.port = arguments.port or port
                            print(f"{arguments.client}: server {arguments.server}:{arguments.port}", file=sys.stderr)
                        else:
                            status = plc.read(arguments.status_tag)[arguments.status_tag]
                result = tia.diagnose_tcp(arguments.plc, arguments.server, arguments.port, status, connected, attempts)
                from .diagnose import analyze  # here too: the facts are the PC's, the judgement works on any bridge version
                result.update(analyze(result.get("facts", {}), status, result.get("plcsim", False), connected, attempts))
                print(json.dumps(result, indent=1) if arguments.json else report(result))
                return 1 if any(f["level"] == "error" for f in result["findings"]) else 0
            if arguments.action == "download":
                with BridgeTurn(uuid.uuid4().hex, url=arguments.url):  # else another job could switch the project before it
                    try:
                        tia.run("project", "use", arguments.project)
                        result = tia.download(arguments.device, arguments.interface, changes=arguments.changes,
                                              hardware=arguments.hardware, allow_stop=arguments.allow_stop,
                                              trust_plc=arguments.trust_plc,
                                              answers=dict(a.split("=", 1) for a in arguments.answer))
                    finally:
                        tia.close(turn=True)
                print(tia.notes.strip())
                print(json.dumps(result, indent=1) if result is not None else "done")
                return 0
            options = {k: getattr(arguments, k) for k in ("rack", "slot", "port") if getattr(arguments, k) is not None}
            with tia.connect_plc(arguments.protocol, arguments.address, **options) as plc:
                print(f"{plc.protocol} {plc.address}: {plc.kind}", file=sys.stderr)
                if arguments.action == "read":
                    for tag, value in plc.read(*arguments.items).items():
                        print(f"{tag} = {json.dumps(value)}")
                    return 0
                if arguments.action == "write":
                    values = dict(item.split("=", 1) for item in arguments.items)
                    plc.write(values)
                    print(f"written: {', '.join(values)}")
                    return 0
                result = plc.run(open(arguments.items[0], encoding="utf-8").read())
                for step in result["results"]:
                    mark = "ok  " if step.get("ok") else "FAIL"
                    extra = f" (read {json.dumps(step['read'])})" if "read" in step else ""
                    extra += f" ({step['error']})" if "error" in step else ""
                    print(f"{mark} line {step['line']}: {step['text']}{extra}  {step.get('ms', '')} ms")
                print("passed" if result["passed"] else "FAILED")
                return 0 if result["passed"] else 1
    except TiaError as error:
        print(f"error: {error}", file=sys.stderr)
        return error.code or 1


if __name__ == "__main__":
    sys.exit(main())
