"""Connections to a bridge on another machine that stay open between requests.

Through a Cloudflare Tunnel a new connection is a TCP and a TLS handshake before the request itself: three times the
distance to Cloudflare instead of one, for each value read. So what only looks is asked on a connection that is open.

A request that was lost with a connection is asked again, and nobody can know whether the bridge had done it. So only
requests that may be done twice go out on an open connection (``again``); a write, a download or a command of TIA Portal
gets a new one, which later requests then use.
"""
import functools
import gzip
import http.client
import ssl
import time
import urllib.request
from urllib.parse import urlparse

IDLE = 15  # seconds: an older one may be dead without a word (a laptop that slept, another network)
STALE = 30  # seconds to wait for an answer on an open connection, longer than the bridge lets a request wait


@functools.lru_cache(maxsize=1)  # reading the system's certificates takes longer than a request
def _context():
    return ssl.create_default_context()


def possible(url):
    """Not for a bridge on this machine, where a connection costs nothing, nor through a proxy, which urllib knows how to use."""
    parsed = urlparse(url)
    return (parsed.scheme in ("http", "https") and parsed.hostname not in ("127.0.0.1", "::1", "localhost")
            and (parsed.scheme not in urllib.request.getproxies() or bool(urllib.request.proxy_bypass(parsed.hostname))))


def plain(body, headers):
    """A body as it was before it was compressed for the way."""
    return gzip.decompress(body) if (headers.get("Content-Encoding") or "").lower() == "gzip" else body


class Kept:
    def __init__(self, url):
        parsed = urlparse(url)
        self.secure, self.host, self.base = parsed.scheme == "https", parsed.netloc, parsed.path.rstrip("/")
        self._open = []  # (connection, when it was used last): one for each request under way at the same time

    def _new(self, timeout):
        if self.secure:
            return http.client.HTTPSConnection(self.host, timeout=timeout, context=_context())
        return http.client.HTTPConnection(self.host, timeout=timeout)

    def _idle(self):
        while self._open:
            try:
                connection, used = self._open.pop()
            except IndexError:  # another thread took it
                return None
            if time.monotonic() - used < IDLE:
                return connection
            connection.close()
        return None

    def ask(self, method, path, data, headers, timeout, again):
        """(status, body). Raises OSError or http.client.HTTPException when the bridge is not reached."""
        connection = self._idle() if again else None
        if connection is not None:
            connection.sock.settimeout(min(timeout, STALE))
            try:
                return self._exchange(connection, method, path, data, headers)
            except (OSError, http.client.HTTPException):
                self.close()  # the others are no better
        return self._exchange(self._new(timeout), method, path, data, headers)

    def _exchange(self, connection, method, path, data, headers):
        try:
            connection.request(method, self.base + path, body=data, headers=headers)
            answer = connection.getresponse()
            body, ends = answer.read(), answer.will_close
        except BaseException:
            connection.close()
            raise
        if ends:
            connection.close()
        else:
            self._open.append((connection, time.monotonic()))
        return answer.status, plain(body, answer.headers)

    def close(self):
        while self._open:
            try:
                self._open.pop()[0].close()
            except IndexError:
                return
