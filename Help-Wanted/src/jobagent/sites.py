"""The only sites the browser may open or fill (findings A1 and A3). Everything else goes to the manual list.

The list is code on purpose: a job page, a posting list, the model or a settings file can't add to it.
Being on the list proves the site is really Greenhouse, Ashby or Workday, not that the employer posting there is real."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

ALLOWED = {
    "greenhouse": ("boards.greenhouse.io", "job-boards.greenhouse.io"),
    "ashby": ("jobs.ashbyhq.com",),
    "workday": ("*.myworkdayjobs.com", "*.myworkdaysite.com"),
}
_LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"


class Blocked(Exception):
    """Needs a human: a site that isn't on the list, CAPTCHA, unsupported login, unanswerable required question."""


def host_of(url: str) -> str:
    """The hostname the browser would connect to, in lower case, or "" if the URL can be read in more than one way."""
    if not isinstance(url, str) or re.search(r"[\s\\\x00-\x1f\x7f]", url):
        return ""  # browsers read "\" as "/" and drop tabs and newlines; Python doesn't
    try:
        p = urlsplit(url)
        host, port = p.hostname or "", p.port
    except ValueError:
        return ""
    if "@" in p.netloc or port not in (None, 443) or not re.fullmatch(rf"{_LABEL}(?:\.{_LABEL})+", host):
        return ""
    return host


def system_of(url: str) -> str | None:
    """greenhouse | ashby | workday when the URL is https and its real hostname is on the list, else None."""
    host = host_of(url)
    if not host or urlsplit(url).scheme != "https":
        return None
    for system, patterns in ALLOWED.items():
        for p in patterns:
            if host == p or (p.startswith("*.") and host.endswith(p[1:])):
                return system
    return None


def refusal(url: str) -> str:
    return f"Not on the allowed site list ({host_of(url) or 'unreadable address'}); nothing was filled in there, apply by hand"


def require(url: str) -> None:
    if system_of(url) is None:
        raise Blocked(refusal(url))


def check_page(page) -> None:
    """Stop unless the page is on an allowed site right now. Asks the page itself: page.url can lag behind a redirect."""
    require(page.evaluate("() => location.href"))


def go(page, url: str) -> None:
    """Open a URL only if it is allowed, and stop if it redirected somewhere that isn't."""
    require(url)
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    check_page(page)
