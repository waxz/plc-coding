"""Time-based one-time codes (RFC 6238, the codes of Google Authenticator, Authy, Microsoft Authenticator).

The bridge uses them so that a change to a real PLC can be allowed from the editor without letting an AI
agent on the editor's machine allow it itself: the secret stays on the TIA PC (never sent anywhere), the
codes come from the person's phone.

    python -m bridge.totp new <file>     writes a new secret, prints what to enter in the phone's app
"""
import base64
import hmac
import os
import secrets
import struct
import sys
import time
from pathlib import Path
from urllib.parse import quote

STEP, DIGITS = 30, 6


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret):
    secret = secret.strip().replace(" ", "").upper()
    return base64.b32decode(secret + "=" * (-len(secret) % 8))


def code(secret, at=None):
    counter = int((time.time() if at is None else at) // STEP)
    digest = hmac.new(_key(secret), struct.pack(">Q", counter), "sha1").digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** DIGITS).zfill(DIGITS)


def matches(secret, given, at=None, drift=1):
    """The time step the code belongs to (now, or one step either side), or None."""
    given = (given or "").strip().replace(" ", "")
    if not given.isdigit() or len(given) != DIGITS:
        return None
    now = time.time() if at is None else at
    for step in range(-drift, drift + 1):
        when = now + step * STEP
        if hmac.compare_digest(code(secret, when), given):
            return int(when // STEP)
    return None


def uri(secret, label="plc-coding bridge"):
    return f"otpauth://totp/{quote(label)}?secret={secret}&issuer=plc-coding&digits={DIGITS}&period={STEP}"


def write(path):
    secret = new_secret()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as out:
        out.write(secret + "\n")
    return secret


def main(argv):
    if len(argv) != 2 or argv[0] != "new":
        print(__doc__)
        return 2
    secret = write(argv[1])
    print("In your phone's authenticator app, add an account with this key (time-based, 6 digits):")
    print(f"   {' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))}")
    print(f"or open this link on the phone: {uri(secret)}")
    print(f"Saved in {argv[1]}; it never leaves this PC. Check now: the app shows {code(secret)} (changes every 30 s).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
