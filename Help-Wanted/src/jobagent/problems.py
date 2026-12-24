"""A report for every application that couldn't be finished: what the program was doing, on which page, and what went wrong.
One JSON file each in data/problems/. They are for fixing bugs, so they hold questions but never answers: contact details and
everything that was typed are blanked out. The answers themselves are with the attempt in the database."""
from __future__ import annotations

import json
import logging
import os
import platform
import re
import subprocess
import traceback
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from . import config

log = logging.getLogger("jobagent")

RESULTS = ("failed", "blocked", "unconfirmed", "unfinished", "retry")
KEEP = 200
_ID = re.compile(r"[0-9]{8}-[0-9]{6}-[A-Za-z0-9_-]{1,64}")


def _folder() -> Path:
    return config.DATA_DIR / "problems"


@lru_cache
def versions() -> dict:
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=Path(__file__).parent, capture_output=True, text=True,
                                timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        commit = ""
    try:
        from importlib.metadata import version
        browser = version("playwright")
    except Exception:
        browser = ""
    return {"commit": commit or "unknown", "python": platform.python_version(), "playwright": browser, "system": platform.system()}


def _leaves(data) -> list[str]:
    if isinstance(data, dict):
        return [x for v in data.values() for x in _leaves(v)]
    if isinstance(data, list):
        return [x for v in data for x in _leaves(v)]
    return [str(data)] if isinstance(data, (str, int, float)) and not isinstance(data, bool) else []


def hide(text, profile: dict | None, answers: list[dict] | None = None) -> str:
    """The text without the applicant's details or anything that was typed on the form."""
    text = str(text or "")
    text = re.sub(r"(https?://[^\s?#\"'<>]+)[?#][^\s\"'<>)]*", r"\1", text)   # a link's end can hold answers or keys
    # the program's own messages put an answer after "→" and in "shows / expected / picked / could not pick"
    text = re.sub(r"→ [^;\n]*", "→ [answer]", text)
    text = re.sub(r"(shows|expected|picked|pick|is still|to|keeping|using|value) (\"[^\"\n]*\"|'[^'\n]*')", r"\1 [answer]", text)
    # Playwright quotes what it typed or looked for: fill("..."), get_by_text("..."), internal:text="..."
    text = re.sub(r"\b(?!locator\b)(\w+)\((\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')", r"\1([hidden]", text)
    text = re.sub(r"(internal:(?!role)[\w-]+=|(?:has-)?text[=(]|name=)(\\?[\"'])(?:(?!\2).)*\2", r"\1[hidden]", text)
    mine = {k: (profile or {}).get(k) for k in ("name", "contact", "links", "eeo", "work_authorization")}
    # "typed" also covers short ones ("No"), which can't be told from ordinary words and are caught by the patterns above
    typed = [str(a.get("value")) for a in answers or [] if a.get("kind") not in ("audit", "file")]
    for value, word in [(v, "[private]") for v in _leaves(mine)] + [(v, "[answer]") for v in typed]:
        if len(value.strip()) >= 4 and value.strip().casefold() not in ("true", "false", "none", "united states"):
            text = re.sub(rf"(?<!\w){re.escape(value.strip())}(?!\w)", word, text, flags=re.I)
    for value in _leaves((profile or {}).get("name")):   # a short name too, as it is written
        if 2 <= len(value.strip()) < 4:
            text = re.sub(rf"(?<!\w){re.escape(value.strip())}(?!\w)", "[private]", text)
    digits = re.sub(r"\D", "", str(((profile or {}).get("contact") or {}).get("phone") or ""))[-10:]
    if len(digits) == 10:
        text = re.sub(r"\D{0,3}".join(digits), "[private]", text)
    return text


def address(url) -> str:
    """Where the page was, without the part of the address that can hold answers or keys."""
    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return ""
    return f"{parts.scheme}://{parts.hostname}{parts.path}" if parts.hostname else ""


def look(snap) -> dict:
    """What the page showed: its questions and buttons, not what was in them."""
    from .apply import forms
    return {"address": address(getattr(snap, "url", "")), "title": str(getattr(snap, "title", ""))[:200],
            "errors": [str(e)[:300] for e in getattr(snap, "errors", [])][:10], "captcha": bool(getattr(snap, "captcha", False)),
            "dialogs": list(getattr(snap, "frames", []))[:6], "buttons": [str(b.get("text", ""))[:60] for b in getattr(snap, "buttons", [])][:25],
            "fields": [{"question": str(f.get("label") or "")[:200], "kind": f.get("kind"), "required": bool(f.get("required")),
                        "filled": not forms.is_empty(f), "choices": len(f.get("options") or [])} for f in getattr(snap, "fields", [])][:120]}


def save(row, mode: str, status: str, reason: str, profile: dict | None, *, doing: str = "", trail: list | None = None, page: dict | None = None,
         error: BaseException | None = None, answers: list | None = None, screenshots: list | None = None) -> str:
    """Write the report and return its ID; "" when it couldn't be written. A report must never break a run."""
    try:
        clean = lambda t: hide(t, profile, answers)  # noqa: E731
        get = lambda k: str(row[k] or "") if k in row.keys() else ""  # noqa: E731
        now = datetime.now()
        ident = f"{now:%Y%m%d-%H%M%S}-{re.sub(r'[^A-Za-z0-9_-]', '', get('id'))[:60] or 'job'}"
        page = page or {}
        report = {
            "id": ident, "at": now.isoformat(timespec="seconds"), "mode": mode, "result": status, "reason": clean(reason), "doing": clean(doing),
            "job": {**{k: get(k) for k in ("id", "company", "title", "resume")}, "system": get("ats"), "address": address(get("url"))},
            "page": {**page, "title": clean(page.get("title")), "errors": [clean(e) for e in page.get("errors", [])],
                     "buttons": [clean(b) for b in page.get("buttons", [])],
                     "fields": [{**f, "question": clean(f["question"])} for f in page.get("fields", [])]} if page else {},
            "error": {"type": type(error).__name__, "message": clean(str(error))[:2000],
                      "trace": clean("".join(traceback.format_exception(error)))[-6000:]} if error is not None else {},
            "steps": [clean(t) for t in (trail or [])[-80:]],
            "answers_with_problems": [{"question": clean(a.get("label")), "kind": a.get("kind"), "from": a.get("basis"), "problem": clean(a.get("error"))}
                                      for a in answers or [] if a.get("error")],
            "answered": len(answers or []), "screenshots": [Path(p).name for p in screenshots or []], "versions": versions()}
        folder = _folder()
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o700)
        with os.fdopen(os.open(folder / f"{ident}.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        for old in sorted(folder.glob("*.json"))[:-KEEP]:
            old.unlink(missing_ok=True)
        log.info("   Problem report saved: %s", ident)
        return ident
    except Exception as e:
        log.warning("   The problem report could not be saved (%s)", type(e).__name__)
        return ""


def _same(report: dict) -> tuple:
    """Two reports with the same key are most likely one bug."""
    plain = re.sub(r"\[[a-z]+\]|\"[^\"]*\"|'[^']*'|\d+", "", report.get("reason") or "")
    return report["job"].get("system"), (report.get("error") or {}).get("type"), re.sub(r"\s+", " ", plain)[:80]


def listing() -> list[dict]:
    """Every report, newest first, with how many look like the same problem."""
    out = []
    for path in sorted(_folder().glob("*.json"), reverse=True) if _folder().is_dir() else []:
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            _same(report)
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            continue   # cut off while it was written
        out.append(report)
    times: dict[tuple, int] = {}
    for r in out:
        times[_same(r)] = times.get(_same(r), 0) + 1
    return [{**r, "times": times[_same(r)]} for r in out]


def read(ident: str) -> dict:
    if not _ID.fullmatch(ident or "") or not (path := _folder() / f"{ident}.json").is_file():
        raise LookupError("no such report")
    return json.loads(path.read_text(encoding="utf-8"))


def as_text(r: dict) -> str:
    """One report as plain text, to paste into a conversation about the bug."""
    job, page, error = r["job"], r.get("page") or {}, r.get("error") or {}
    lines = [f"Problem report {r['id']}", f"Job: {job['company']} — {job['title']} ({job['system']}, {job['address']})",
             f"Run: {r['mode']}, ended as {r['result']}", f"Reason: {r['reason']}", f"Doing: {r['doing'] or 'starting'}",
             "Versions: " + ", ".join(f"{k} {v}" for k, v in (r.get("versions") or {}).items())]
    if page:
        lines += ["", f"Page: {page.get('address')} ({page.get('title')})", f"Page errors: {'; '.join(page.get('errors') or []) or 'none'}",
                  f"Captcha: {'yes' if page.get('captcha') else 'no'}", f"Buttons: {' | '.join(page.get('buttons') or [])}", "Questions on the page:"]
        lines += [f"  - {f['question'] or '(no label)'} [{f['kind']}{', required' if f['required'] else ''}, {'filled' if f['filled'] else 'blank'}"
                  f"{', ' + str(f['choices']) + ' choices' if f['choices'] else ''}]" for f in page.get("fields") or []]
    if r.get("answers_with_problems"):
        lines += ["", "Answers that couldn't be entered:"] + [f"  - {a['question']} [{a['kind']}]: {a['problem']}" for a in r["answers_with_problems"]]
    if r.get("steps"):
        lines += ["", "What the program did:"] + [f"  {s}" for s in r["steps"]]
    if error:
        lines += ["", f"{error['type']}: {error['message']}", error["trace"]]
    return "\n".join(lines)
