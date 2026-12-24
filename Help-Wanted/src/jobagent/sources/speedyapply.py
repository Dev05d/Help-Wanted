"""SpeedyApply 2027 SWE list: the USA internship tables live in README.md."""
from __future__ import annotations

import html
import re
import time

from .. import http
from ..models import Posting

_TAG = re.compile(r"<[^>]+>")
_COLUMNS = ("Company", "Position", "Location", "Posting", "Age")
_HREF = re.compile(r'href="([^"]+)"')


def _plain(cell: str) -> str:
    return html.unescape(_TAG.sub("", cell)).replace("**", "").strip()


def _age_days(cell: str) -> int | None:
    """"5h", "3d", "2w", "2mo", "1y" in days; None when it says nothing this program can read."""
    m = re.fullmatch(r"(\d+)\s*(h|d|w|mo|y)[a-z]*\.?(?: ago)?", cell.strip().lower())
    return int(int(m.group(1)) * {"h": 0, "d": 1, "w": 7, "mo": 30.5, "y": 365}[m.group(2)]) if m else None


def parse(md: str, section: str, now: float | None = None) -> list[Posting]:
    now = time.time() if now is None else now
    start = md.find(section)
    if start < 0:
        raise ValueError(f"{section!r} not found in the SpeedyApply README; its layout may have changed")
    nxt = md.find("\n## ", start + len(section))
    body = md[start: nxt if nxt > 0 else len(md)]

    out, header, rows = [], None, 0
    for line in body.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            if line.startswith("#"):
                header = None
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if set(line) <= set("|-: "):
            continue
        if header is None:   # the first row of a table names its columns
            if missing := [c for c in _COLUMNS if c not in cells]:
                raise ValueError(f"The SpeedyApply table has no column named {', '.join(missing)}; its layout may have changed")
            header = cells
            continue
        rows += 1
        if len(cells) != len(header):
            continue
        row = dict(zip(header, cells))
        href = _HREF.search(row.get("Posting", ""))
        if not href:
            continue
        location = _plain(row.get("Location", ""))
        out.append(Posting(
            source="SpeedyApply",
            company=_plain(row["Company"]),
            title=_plain(row["Position"]),
            url=html.unescape(href.group(1)),
            locations=[location] if location else [],
            category="Software",
            # an age that can't be read is "no date", never "posted today"
            date_posted=int(now - age * 86400) if (age := _age_days(_plain(row["Age"]))) is not None else 0,
        ))
    if not out:
        raise ValueError(f"No jobs could be read from the SpeedyApply list ({rows} row(s) found); its layout may have changed")
    return out


def fetch(cfg: dict, term: str) -> list[Posting]:
    return parse(http.get_text(cfg["url"]), cfg["section"])
