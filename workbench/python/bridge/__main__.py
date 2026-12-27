"""Client-side commands for a bridge:

    python -m bridge login  https://tia-pc.example.com     asks for the secrets (not echoed), saves them, checks
    python -m bridge check  https://tia-pc.example.com     health through Cloudflare Access and the bridge
    python -m bridge forget https://tia-pc.example.com     removes the stored secrets
"""
import argparse
import getpass
import json
import sys
import urllib.error
import urllib.request

from . import credentials

AGENT = "plc-coding-bridge-client/1"


def check(url):
    """0 when the bridge answers through Access; prints what went wrong otherwise."""
    found = credentials.load(url)
    if not found["bridge_token"]:
        print(f"no bridge token for {credentials.key(url)}: python -m bridge login {credentials.key(url)}")
        return 2
    headers = {"Authorization": f"Bearer {found['bridge_token']}", "User-Agent": AGENT}
    if found["cf_access_client_id"]:
        headers["CF-Access-Client-Id"] = found["cf_access_client_id"]
        headers["CF-Access-Client-Secret"] = found["cf_access_client_secret"] or ""
    request = urllib.request.Request(credentials.key(url) + "/v1/health", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            print(f"ok: {json.loads(response.read())}")
            return 0
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        if error.code == 401 and "missing or wrong token" in body:
            print("401 from the bridge: the bridge token is wrong (or was rotated)")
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
        print(f"not reachable: {error}")
        return 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m bridge", description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=("login", "check", "forget"))
    parser.add_argument("url")
    arguments = parser.parse_args(argv)
    try:
        if arguments.action == "forget":
            print("removed" if credentials.forget(arguments.url) else "nothing stored for it")
            return 0
        if arguments.action == "login":
            if not sys.stdin.isatty():
                print("login asks for secrets: run it in a terminal of your own", file=sys.stderr)
                return 2
            print(f"Secrets for {credentials.key(arguments.url)} (input is not shown; Enter keeps a stored value)")
            values = {
                "bridge_token": getpass.getpass("  bridge token: ").strip(),
                "cf_access_client_id": getpass.getpass("  CF Access client id (ends in .access): ").strip(),
                "cf_access_client_secret": getpass.getpass("  CF Access client secret: ").strip(),
            }
            print(f"saved to {credentials.save(arguments.url, values)} (readable by you only)")
        return check(arguments.url)
    except credentials.CredentialsError as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
