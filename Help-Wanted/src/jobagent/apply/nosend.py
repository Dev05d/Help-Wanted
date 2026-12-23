"""A dry run sends nothing it typed.

Some application pages don't wait for Submit: Ashby saves every answer to its server as it is typed (seen 2026-12-21),
and an upload leaves as soon as a file is chosen. So in a dry run the browser may load pages and look things up, and
every request that carries form data is stopped here, whatever the page's own code tries."""
from __future__ import annotations

import json
import logging
import re
from urllib.parse import unquote_plus, urlsplit

from .. import sites

log = logging.getLogger("jobagent")


def personal(profile: dict) -> list[str]:
    """What must not appear in any request, not even in a lookup's address."""
    c = profile.get("contact") or {}
    phone = re.sub(r"\D", "", str(c.get("phone") or ""))[-10:]
    words = [c.get("email"), c.get("school_email"), phone, (c.get("address") or {}).get("street")]
    return [str(w).casefold() for w in words if w and len(str(w)) > 5]


def refusal(method: str, url: str, body: bytes | None, words: list[str], workday: bool = False) -> str:
    """"" for a request that may go out, else why it may not."""
    parts = urlsplit(url)
    if parts.scheme in ("data", "blob", "about"):
        return ""
    if parts.scheme != "https":
        return "not https"
    text = (body or b"").decode("utf-8", "replace")
    if workday and sites.system_of(url) == "workday":
        return ""   # accounts_in_dry_run: the applicant let dry runs sign in there, and Workday saves each step
    if any(w in unquote_plus(url).casefold() or w in text.casefold() for w in words):
        return "holds personal data"
    if method in ("GET", "HEAD", "OPTIONS") and not body:
        return ""
    if method == "POST" and sites.system_of(url) == "ashby" and parts.path.startswith("/api/non-user-graphql"):
        try:
            query = json.loads(text)["query"]
        except (ValueError, KeyError, TypeError):
            return "form data"
        if isinstance(query, str) and re.match(r"\s*query\b", query) and not re.search(r"\b(mutation|subscription)\b", query):
            return ""   # how Ashby loads a public posting
    return "form data"


def install(context, profile: dict, workday: bool = False) -> list[str]:
    """Guard a browser context; returns the list that blocked requests are added to."""
    words, stopped = personal(profile), []

    def check(route, request) -> None:
        try:
            why = refusal(request.method, request.url, request.post_data_buffer, words, workday)
        except Exception as e:  # can't tell what it is: it doesn't go out
            why = f"unreadable ({type(e).__name__})"
        if not why:
            route.fallback()
            return
        stopped.append(f"{request.method} {urlsplit(request.url).hostname}: {why}")
        route.abort("blockedbyclient")
    context.route("**/*", check)
    # never connected to its server, so what the page sends goes nowhere. Closing it in here would freeze the browser
    context.route_web_socket("**/*", lambda ws: None)
    return stopped
