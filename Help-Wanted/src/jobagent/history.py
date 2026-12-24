"""Read and append applications.csv. The file is append-only.

Company and title come from job postings, so a value a spreadsheet would run as a formula is written with a leading
single quote, which every reader here strips again (finding A30).
"""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Iterator

from . import reasons
from .rules import canonical_key, company_title_key

COLUMNS = ["applied_at", "company", "title", "category", "resume", "url", "source", "status", "failure_reason"]
SUBMITTED, FAILED, SKIPPED = "submitted", "failed", "skipped"
UNCONFIRMED = "unconfirmed"  # Submit was clicked, the result is unknown: may already be sent
REQUEUED = "requeued"  # written when you queue a job again by hand: earlier rows stop blocking, except submitted
MANUAL = "manual"  # `source` of a row recorded with `jobagent mark <ID> applied`
_FORMULA = re.compile(r"'*[=+\-@\t\r]")  # leading quotes count too, so that stripping one is always reversible


@dataclass
class History:
    # each entry is (CSV row number, status), so a row found by both its link and its company+title counts once
    by_url: dict[str, list[tuple[int, str]]] = field(default_factory=lambda: defaultdict(list))
    by_name: dict[str, list[tuple[int, str]]] = field(default_factory=lambda: defaultdict(list))

    def blocking_status(self, url: str, company: str, title: str, max_failures: int = 3) -> str | None:
        """Dedup: never redo submitted / unconfirmed / skipped; retry failed up to max_failures times. A requeued row
        clears everything before it except submitted."""
        rows = dict(self.by_url.get(canonical_key(url), []) + self.by_name.get(company_title_key(company, title), []))
        statuses = [rows[i] for i in sorted(rows)]  # CSV row order
        if SUBMITTED in statuses:
            return SUBMITTED
        if REQUEUED in statuses:
            statuses = statuses[len(statuses) - statuses[::-1].index(REQUEUED):]
        if UNCONFIRMED in statuses:
            return UNCONFIRMED
        if SKIPPED in statuses:
            return SKIPPED
        if statuses.count(FAILED) >= max_failures:
            return f"{FAILED} {max_failures} times"
        return None


def _escape(value):
    return "'" + value if isinstance(value, str) and _FORMULA.match(value) else value


def _unescape(value):
    return value[1:] if isinstance(value, str) and value.startswith("'") and _FORMULA.match(value[1:]) else value


def read_rows(path: Path) -> Iterator[dict]:
    """The CSV's rows with the spreadsheet quoting removed; nothing when there is no file."""
    if not path.exists():
        return
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            yield {k: _unescape(v) for k, v in row.items()}


def _status(row: dict) -> str:
    """Older versions filed a click with an unknown result as failed; its reason code still says what happened."""
    status = (row.get("status") or "").strip()
    if status == FAILED and reasons.has(row.get("failure_reason"), reasons.AFTER_CLICK):
        return UNCONFIRMED
    return status


def load(path: Path) -> History:
    hist = History()
    for i, row in enumerate(read_rows(path)):
        status = _status(row)
        if status == SKIPPED and reasons.has(row.get("failure_reason"), reasons.ESSAY):
            status = "skipped (essay, rule changed)"  # 2026-10-30: essays are written by the LLM now, so these may be retried
        if row.get("url"):
            hist.by_url[canonical_key(row["url"])].append((i, status))
        if status == SKIPPED and reasons.closed(row.get("failure_reason")):
            continue   # that posting was closed; the same job under a new link is a new chance
        hist.by_name[company_title_key(row.get("company") or "", row.get("title") or "")].append((i, status))
    return hist


def append(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    new_file = not path.exists() or path.stat().st_size == 0
    if not new_file:
        with path.open("rb") as f:
            f.seek(-1, 2)
            needs_newline = f.read(1) != b"\n"
    with path.open("a", encoding="utf-8-sig" if new_file else "utf-8", newline="") as f:
        if not new_file and needs_newline:
            f.write("\n")
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        if new_file:
            w.writeheader()
        for r in rows:
            w.writerow({**{c: "" for c in COLUMNS}, **{k: _escape(v) for k, v in r.items()}})


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def submitted_to(path: Path, company: str) -> list[datetime]:
    """When applications to this company went out (rows marked submitted, by the agent or by you), oldest first."""
    key = lambda c: re.sub(r"[^a-z0-9]+", " ", str(c).lower()).strip()  # noqa: E731
    if not key(company):
        return []
    out = []
    for row in read_rows(path):
        if (row.get("status") or "").strip() == SUBMITTED and key(row.get("company", "")) == key(company):
            try:
                out.append(datetime.strptime((row.get("applied_at") or "").strip(), "%Y-%m-%d %H:%M"))
            except ValueError:
                continue
    return sorted(out)


def clicks_on(path: Path, day: date) -> int:
    """Submit clicks by the agent on `day`, for the daily limit: its submissions plus the unconfirmed ones."""
    return sum((row.get("applied_at") or "").strip().startswith(day.isoformat())
               and (_status(row) == UNCONFIRMED or (_status(row) == SUBMITTED and row.get("source") != MANUAL))
               for row in read_rows(path))
