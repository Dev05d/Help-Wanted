"""Shared HTTP session with retries. Every request goes through get(), which only reaches public https hosts: the
addresses come from posting lists and job pages, and must not be able to point us at this computer or the home network
(finding A21)."""
from __future__ import annotations

import ipaddress
import socket
from functools import lru_cache
from urllib.parse import urljoin, urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPSConnection
from urllib3.connectionpool import HTTPSConnectionPool
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError
from urllib3.util.retry import Retry

from .sites import host_of

USER_AGENT = "jobagent/0.1"  # finding A28
TIMEOUT = 25
MAX_REDIRECTS = 5
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".home", ".lan", ".home.arpa")
_REDIRECTS = (301, 302, 303, 307, 308)


class Refused(requests.RequestException):
    """An address we won't request."""


def check_url(url: str) -> None:
    """Raise Refused unless the URL is https on a named host whose every address is public."""
    host = host_of(url)  # "" for single-label names, IPv6 literals, user@host, other ports and ambiguous spellings
    if not host or urlsplit(url).scheme != "https":
        raise Refused(f"Refused to fetch {url[:200]!r}: not a plain https address of a named host")
    last = host.rsplit(".", 1)[-1]
    if host.endswith(_LOCAL_SUFFIXES) or last.isdigit() or last.startswith("0x"):  # IPv4 in any spelling
        raise Refused(f"Refused to fetch from {host}: an IP address or a local name")
    public_addresses(host)


def public_addresses(host: str) -> list[str]:
    """The host's addresses. Raises Refused if any of them isn't public."""
    try:
        found = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as e:
        raise requests.ConnectionError(f"Can't resolve {host}: {e}") from e  # a network error: worth a retry
    addresses = []
    for *_, sockaddr in found:
        ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise Refused(f"Refused to fetch from {host}: it resolves to the non-public address {ip}")
        addresses.append(sockaddr[0])
    return addresses


class _PinnedConnection(HTTPSConnection):
    """Connects only to an address that was just checked, so a name can't answer "public" to check_url and then point
    somewhere else (DNS rebinding). TLS still verifies, and sends, the real hostname."""

    def _new_conn(self):
        name = self._dns_host  # what urllib3 resolves; `host`, used for TLS and the Host header, is read from it
        try:
            addresses = public_addresses(name)
        except requests.RequestException as e:
            raise NewConnectionError(self, str(e)) from e
        error = None
        for address in addresses:
            self._dns_host = address
            try:
                return super()._new_conn()
            except (NewConnectionError, ConnectTimeoutError) as e:
                error = e
            finally:
                self._dns_host = name
        raise error


class _PinnedPool(HTTPSConnectionPool):
    ConnectionCls = _PinnedConnection


class _PinnedAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kw):
        super().init_poolmanager(*args, **kw)
        self.poolmanager.pool_classes_by_scheme = {"https": _PinnedPool}


@lru_cache
def session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False  # no proxy from the environment: it would do its own resolving, past the address check
    s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
    retry = Retry(total=2, backoff_factor=1.0, status_forcelist=[429, 500, 502, 503, 504])
    adapter = _PinnedAdapter(max_retries=retry, pool_maxsize=16)
    s.mount("https://", adapter)
    return s


def get(url: str, **kw) -> requests.Response:
    """GET, following redirects by hand so that every hop is checked."""
    kw.pop("allow_redirects", None)
    for _ in range(MAX_REDIRECTS + 1):
        check_url(url)
        resp = session().get(url, timeout=TIMEOUT, allow_redirects=False, **kw)
        if resp.status_code in _REDIRECTS and resp.headers.get("Location"):
            url = urljoin(url, resp.headers["Location"])
            kw.pop("params", None)  # the new address carries its own query
            continue
        resp.raise_for_status()
        return resp
    raise Refused(f"More than {MAX_REDIRECTS} redirects, last to {url[:200]!r}")


def get_json(url: str, **kw):
    return get(url, headers={"Accept": "application/json"}, **kw).json()


def get_text(url: str, **kw) -> str:
    return get(url, **kw).text
