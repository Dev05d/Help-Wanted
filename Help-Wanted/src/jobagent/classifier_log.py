"""Log-only mode of the question classifier (`applying.classifier: log`; the owner, 2026-12-24).

During a dry run every required question the program has no answer to is written down, with its choices and the job's places. The
classifier's own answer is added next to it later, by a run outside the forms, and the applicant marks it right or wrong. Nothing in
these files is ever read while a form is filled: this module writes for apply/, it gives nothing back."""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone

from . import approvals, config

log = logging.getLogger("jobagent")
QUESTIONS, ANSWERS, MARKS = "classifier-log.json", "classifier-answers.json", "classifier-marks.json"
MOST_OPTIONS = 400


def on() -> bool:
    return (config.settings().get("applying") or {}).get("classifier") == "log"


def _read(name: str) -> list[dict]:
    path = config.DATA_DIR / name
    try:
        items = json.loads(path.read_text(encoding="utf-8"))["items"]
        if not isinstance(items, list) or not all(isinstance(x, dict) and isinstance(x.get("id"), str) for x in items):
            raise ValueError("unexpected contents")
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError(f"{path.name} can't be read. It was left as it is: move it away to start a new one.") from e
    return items


def _ident(job_id: str, label: str, kind: str, options: list[str]) -> str:
    return hashlib.sha256(json.dumps([job_id, label, kind, options], ensure_ascii=False).encode()).hexdigest()[:16]


def _places(row) -> list[str]:
    try:
        found = json.loads(row["locations"] or "[]")
    except (KeyError, IndexError, TypeError, ValueError):
        return []
    return [str(x) for x in found] if isinstance(found, list) else []


def record(fields: list[dict], row) -> int:
    """Writes the questions down once per job. A failure here only costs the note: the form goes on exactly as without it."""
    try:
        with approvals._locked():
            items = _read(QUESTIONS)
            known, new = {x["id"] for x in items}, 0
            for f in fields:
                label, kind = str(f.get("label") or ""), str(f.get("kind") or "")
                options = [str(o) for o in f.get("options") or []]
                if not label or kind == "file" or (ident := _ident(str(row["id"]), label, kind, options)) in known:
                    continue
                known.add(ident)
                new += 1
                items.append({"id": ident, "label": label, "kind": kind, "options": options[:MOST_OPTIONS], "all_options": len(options) <= MOST_OPTIONS,
                              "job_id": str(row["id"]), "company": str(row["company"] or ""), "title": str(row["title"] or ""), "places": _places(row),
                              "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
            if new:
                approvals._write(QUESTIONS, items)
        if new:
            log.info("   Written down for the classifier's test: %d question(s)", new)
        return new
    except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
        log.warning("   The classifier's test notes couldn't be written (%s); the form isn't affected", type(e).__name__)
        return 0


def entries() -> dict:
    """Every question with the classifier's answer and the applicant's mark. A mark counts only for the answer it was given to."""
    answers, marks = {a["id"]: a for a in _read(ANSWERS)}, {m["id"]: m for m in _read(MARKS)}
    out, counts = [], {"questions": 0, "answered": 0, "right": 0, "wrong": 0}
    for q in reversed(_read(QUESTIONS)):
        a, m = answers.get(q["id"]), marks.get(q["id"])
        value = a.get("value") if a else None
        mark = m if m and m.get("value") == value else None
        counts["questions"] += 1
        if value not in (None, "", []):
            counts["answered"] += 1
            if mark:
                counts["right" if mark["right"] else "wrong"] += 1
        out.append({**{k: q[k] for k in ("id", "label", "kind", "options", "job_id", "company", "title", "at")}, "looked": a is not None,
                    "value": value, "sure": a.get("sure") if a else None, "why": str(a.get("why") or "") if a else "",
                    "mark": {"right": mark["right"], "answer": mark.get("answer") or ""} if mark else None})
    return {"on": on(), "counts": counts, "questions": out}


def mark(ident: str, value, right: bool, answer: str = "") -> None:
    """The applicant's word on one answer, `value`: the one the page showed. It is a test result, not an approval: no form is ever filled from it."""
    if len(answer) > 2000:
        raise ValueError("That answer is too long.")
    with approvals._locked():
        if ident not in {q["id"] for q in _read(QUESTIONS)}:
            raise LookupError("That question isn't in the log.")
        now = next((a.get("value") for a in _read(ANSWERS) if a["id"] == ident), None)
        if now != value:
            raise ValueError("The classifier's answer changed in the meantime. Reload the page and look again.")
        if value in (None, "", []):
            raise ValueError("The classifier gave no answer here, so there is nothing to mark.")
        marks = [m for m in _read(MARKS) if m["id"] != ident]
        marks.append({"id": ident, "value": value, "right": right, "answer": "" if right else answer.strip(),
                      "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        approvals._write(MARKS, marks)
