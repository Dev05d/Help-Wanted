"""Answers the applicant approved, and the questions waiting for them.

A model (or a setup answer) only suggests. A value is reused when the question has the same words, the same kind of box
and the same options, within the scope the applicant chose. Kept in data/approved.json and data/pending.json, private,
replaced atomically and locked, because several workers propose at once. A damaged file stops the program: if it were
read as empty, the next save would erase every approval."""
from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import os
import re
import tempfile
import threading
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

CHOICE_KINDS = {"select", "radio", "buttons", "combobox", "checkbox"}   # as in apply/forms.py, without the browser
SCOPES = ("general", "company", "job")
SOURCES = ("model", "setup answers", "none")
_ORDER = {"job": 3, "company": 2, "general": 1}
_THREADS = threading.Lock()


def _legal():
    from .apply import legal
    return legal


@contextmanager
def _locked():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _THREADS:
        fd = os.open(config.DATA_DIR / "approved.lock", os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def _read(name: str) -> list[dict]:
    path = config.DATA_DIR / name
    try:
        items = json.loads(path.read_text(encoding="utf-8"))["items"]
        needed = {"key", "scope", "company", "job_id", "value"} if name == "approved.json" else \
            {"id", "key", "label", "kind", "options", "company", "jobs", "value", "source"}
        if not isinstance(items, list) or not all(isinstance(x, dict) and needed <= x.keys()
                                                  and isinstance(x["key"], list) for x in items):
            raise ValueError("unexpected contents")
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise SystemExit(f"{path} can't be read ({e}). It was left as it is: repair or move it, then run again") from e
    return items


def _write(name: str, items: list[dict]) -> None:
    fd, tmp = tempfile.mkstemp(dir=config.DATA_DIR, prefix=name, suffix=".tmp")   # created 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "items": items}, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, config.DATA_DIR / name)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _squash(text) -> str:
    return " ".join(str(text or "").split())


def _key(field: dict) -> list:
    """Exact wording, kind and options: a changed question is a new question."""
    label = _squash(field.get("label")).rstrip("* ").casefold()
    return _plain_key([label, str(field.get("kind") or ""), [_squash(o).casefold() for o in field.get("options") or []]])


_PLACEHOLDER = re.compile(r"[-– ]*(?:please )?(?:select|choose)(?: one| an option)?[-–. ]*")


def _plain_key(key: list) -> list:
    """Without "Select One": no choice, though it was saved as one until 2026-12-25."""
    return [*key[:2], [o for o in key[2] if not _PLACEHOLDER.fullmatch(o)], *key[3:]] if len(key) > 2 and isinstance(key[2], list) else key


def _co(company) -> str:
    return "".join(c for c in str(company or "").casefold() if c.isalnum())


def _scopes(field: dict) -> tuple[str, ...]:
    """How far one approval may reach. Essays, held questions and consents are read for every job; history with a
    company and agreements that restrict the applicant differ from company to company."""
    legal, label, options = _legal(), field.get("label"), field.get("options") or []
    if field.get("kind") == "textarea" or legal.HOLD(label, options):
        return ("job",)
    found = legal.categories(label, options)
    if "consent" in found:
        return ("company", "job") if legal.privacy_notice(label, options) else ("job",)
    return ("company", "job") if found & {"history", "restriction"} else SCOPES


def _safe(text) -> str:
    """Page and model text for the terminal and for storage: no escape, control or direction-changing characters."""
    text = str(text).replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c)[0] != "C" and c not in "\u2028\u2029")


def _line(text) -> str:
    return _squash(_safe(text))


def find(field: dict, company: str, job_id: str = ""):
    """The approved value for exactly this question here, the narrowest scope first; None when there is none."""
    key, co, job = _key(field), _co(company), str(job_id or "")
    with _locked():
        items = _read("approved.json")
    allowed = _scopes(field)
    here_too = lambda a: a["scope"] in allowed and (  # noqa: E731
        a["scope"] == "general" or a["scope"] == "company" and co and _co(a["company"]) == co
        or a["scope"] == "job" and job and a["job_id"] == job)
    hits = [a for a in items if _plain_key(a["key"]) == key and here_too(a)]
    if not hits:
        return _still_shown(field, [a for a in items if a["key"][:2] == key[:2] and here_too(a)])
    value = copy.deepcopy(max(hits, key=lambda a: _ORDER[a["scope"]])["value"])
    # hand back the options as this page writes them
    here = {_squash(o).casefold(): o for o in field.get("options") or []}
    if field.get("kind") in CHOICE_KINDS and here:
        if isinstance(value, list):
            return [here[_squash(v).casefold()] for v in value]
        return here[_squash(value).casefold()]
    return value


def same_words(field: dict, company: str, job_id: str = "") -> bool:
    """The applicant approved an answer to these words here, whatever the choices were."""
    label, co, job = _key(field)[0], _co(company), str(job_id or "")
    with _locked():
        items = _read("approved.json")
    return any(a["key"][0] == label and (a["scope"] == "general" or a["scope"] == "company" and _co(a["company"]) == co or a["scope"] == "job" and a["job_id"] == job) for a in items)


def _still_shown(field: dict, same_wording: list[dict]) -> str | None:
    """A draft's dropdown whose list wasn't opened, so its options are unknown: what it shows is kept when the applicant
    approved exactly that for these words. It never fills or changes anything."""
    shown = field.get("value")
    if field.get("kind") != "combobox" or field.get("options") or not isinstance(shown, str) or not shown.strip() or not same_wording:
        return None
    top = max(_ORDER[a["scope"]] for a in same_wording)
    said = {_squash(a["value"]).casefold() if isinstance(a["value"], str) else None for a in same_wording if _ORDER[a["scope"]] == top}
    return shown if said == {_squash(shown).casefold()} else None


def usable(company: str, job_id: str = "") -> list[dict]:
    """Approved answers whose scope covers this company and job, whatever their question."""
    co, job = _co(company), str(job_id or "")
    with _locked():
        items = _read("approved.json")
    return [copy.deepcopy(a) for a in items if "label" in a and (
        a["scope"] == "general" or a["scope"] == "company" and co and _co(a["company"]) == co
        or a["scope"] == "job" and job and a["job_id"] == job)]


def propose(field: dict, company: str, title: str, job_id: str, value, source: str, note: str = "") -> str:
    """Put a question in front of the applicant, once per wording and company; returns its id. Approves nothing."""
    if source not in SOURCES:
        raise ValueError(f"unknown suggestion source: {source!r}")
    key, job = _key(field), {"job_id": str(job_id or ""), "title": str(title or "")}
    ident = hashlib.sha256(json.dumps([key, _co(company)]).encode()).hexdigest()[:12]
    if isinstance(value, str):
        value = _safe(value).strip()
    elif isinstance(value, list):
        value = [_safe(v) if isinstance(v, str) else v for v in value]
    elif value is None:
        value = ""
    with _locked():
        items = _read("pending.json")
        entry = next((p for p in items if p["id"] == ident), None)
        if not entry:
            entry = {"id": ident, "key": key, "label": str(field.get("label") or ""), "kind": key[1],
                     "options": [str(o) for o in field.get("options") or []], "company": str(company or ""), "jobs": []}
            items.append(entry)
        entry.update(value=value, source=source, note=str(note or ""))
        if job not in entry["jobs"]:
            entry["jobs"] = [j for j in entry["jobs"] if j["job_id"] != job["job_id"] or not job["job_id"]] + [job]
        _write("pending.json", items)
    return ident


def _checked(entry: dict, value):
    """The value as it may be stored, or ValueError with the reason."""
    kind, options = entry["kind"], entry["options"]
    if kind == "file":
        raise ValueError("files are not answered here")
    if kind == "checkbox_single":
        if isinstance(value, str) and value.strip().casefold() in ("yes", "no"):
            return value.strip().casefold() == "yes"
        if isinstance(value, bool):
            return value
        raise ValueError("answer yes or no")
    if kind == "checkbox" and options:
        if not isinstance(value, list) or not value or len(set(map(str, value))) != len(value) \
                or any(v not in options for v in value):
            raise ValueError("choose one or more of the listed options")
        return list(value)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("an answer is required")
    if kind in CHOICE_KINDS and options:
        if value not in options:
            raise ValueError("choose exactly one of the listed options")
        return value
    return value.strip()


def approve(ident: str, value, scope: str) -> None:
    """Record what the applicant decided and take the question off the list. "job" means one job: when the same question
    waits for several, the first listed is approved and the others keep waiting."""
    with _locked():
        waiting = _read("pending.json")
        entry = next((p for p in waiting if p["id"] == ident), None)
        if not entry:
            raise ValueError("no such pending question")
        if scope not in _scopes(entry):
            raise ValueError(f"this question can only be approved for: {', '.join(_scopes(entry))}")
        value = _checked(entry, value)
        job_id = entry["jobs"][0]["job_id"] if scope == "job" and entry["jobs"] else ""
        if scope == "job" and not job_id or scope == "company" and not _co(entry["company"]):
            raise ValueError(f"the question doesn't say which {scope} it is for")
        record = {"key": entry["key"], "scope": scope, "company": entry["company"] if scope != "general" else "",
                  "job_id": job_id, "value": value, "label": entry["label"],
                  "approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        same = (record["key"], scope, _co(record["company"]), job_id)
        approved = [a for a in _read("approved.json")
                    if (a["key"], a["scope"], _co(a["company"]), a["job_id"]) != same]
        _write("approved.json", approved + [record])
        if scope == "job":
            entry["jobs"] = entry["jobs"][1:]
            waiting = [p for p in waiting if p["id"] != ident or p["jobs"]]
        else:
            waiting = [p for p in waiting if p["id"] != ident and not (scope == "general" and p["key"] == entry["key"])]
        _write("pending.json", waiting)


def skip(ident: str) -> None:
    """Drop a question without approving anything; the next run that meets it asks again."""
    with _locked():
        _write("pending.json", [p for p in _read("pending.json") if p["id"] != ident])


def pending() -> list[dict]:
    with _locked():
        return _read("pending.json")


def forget(field: dict, company: str | None = None, job_id: str | None = None, scope: str | None = None) -> int:
    """Delete approvals of this question, narrowed by whatever else is given; returns how many went."""
    key = _key(field)
    with _locked():
        items = _read("approved.json")
        keep = [a for a in items if not (_plain_key(a["key"]) == key and (scope is None or a["scope"] == scope)
                                         and (company is None or _co(a["company"]) == _co(company))
                                         and (job_id is None or a["job_id"] == str(job_id)))]
        if len(keep) != len(items):
            _write("approved.json", keep)
    return len(items) - len(keep)


# ---- terminal review -------------------------------------------------------------------------------------------------
def _choices(entry: dict) -> list[str]:
    return ["Yes", "No"] if entry["kind"] == "checkbox_single" else entry["options"]


def _parse(entry: dict, typed: str):
    """What was typed, as a value: option numbers ("#2" when the options are numbers themselves) or the words."""
    choices, many = _choices(entry), entry["kind"] == "checkbox" and bool(entry["options"])
    if not choices:
        return typed

    def one(part: str) -> str:
        part = part.strip()
        number = int(part.lstrip("#")) if re.fullmatch(r"#?\d{1,4}", part) else None
        by_number = choices[number - 1] if number and number <= len(choices) else None
        by_words = next((c for c in choices if _line(c).casefold() == part.casefold()), None)
        if by_number and by_words and by_number != by_words and not part.startswith("#"):
            raise ValueError(f"\"{part}\" is both a number in this list and an option: type #{part} for the number")
        if (hit := by_number or by_words) is None:
            raise ValueError("that is not one of the options")
        return hit

    if many:
        whole = next((c for c in choices if _line(c).casefold() == typed.casefold()), None)
        if re.fullmatch(r"#?\d{1,4}", typed):
            whole = None   # a number means the list position, unless it is ambiguous
        return [whole] if whole else [one(p) for p in typed.split(",")]
    return one(typed)


def _show(entry: dict, legal: bool) -> None:
    print(f"\nCompany: {_line(entry['company']) or '(unknown)'}")
    for job in entry["jobs"]:
        print(f"  job: {_line(job['title'])} [{_line(job['job_id'])}]")
    print(f"Question ({_line(entry['kind'])}): {_line(entry['label'])}")
    for i, option in enumerate(_choices(entry), 1):
        print(f"  {i}. {_line(option)}")
    if legal:
        print("Legal question: answer only what you know to be true")
    value = entry["value"]
    if value in ("", []) or entry["source"] == "none":
        print("No suggestion.")
    else:
        if isinstance(value, bool):
            value = "Yes" if value else "No"
        shown = ", ".join(map(_line, value)) if isinstance(value, list) else _safe(value)
        print("Suggested by the model: check it" if entry["source"] == "model" else "From your setup answers")
        print(f"  {shown}")
    if entry["note"]:
        print(f"Note: {_line(entry['note'])}")


def _ask_value(entry: dict, legal: bool):
    """The checked answer, or "skip". Enter takes a suggestion only for a question with nothing legal about it."""
    suggested = entry["value"] if entry["source"] != "none" and entry["value"] not in ("", []) else None
    enter = suggested is not None and not legal
    while True:
        typed = input("Answer (Enter = suggestion, skip, quit): " if enter else "Answer (skip, quit): ").strip()
        if typed.casefold() in ("skip", "quit"):
            return typed.casefold()
        try:
            if not typed:
                if not enter:
                    raise ValueError("type the answer or its number")
                value = suggested
                if entry["kind"] == "checkbox" and entry["options"] and isinstance(value, str):
                    value = [value]
                return _checked(entry, value)
            return _checked(entry, _parse(entry, typed))
        except ValueError as e:
            print(f"  {e}")


def _ask_scope(entry: dict, legal: bool) -> str:
    """A scope name, "skip" or "quit"."""
    allowed = [s for s in _scopes(entry) if (s != "job" or (entry["jobs"] and entry["jobs"][0]["job_id"]))
               and (s != "company" or _co(entry["company"]))]
    if not allowed:
        print("  No job or company is recorded for this question, so it can't be approved.")
        return "skip"
    words = {"general": "1 every company", "company": "2 this company", "job": "3 this job"}
    default = "company" if not legal and "company" in allowed else ""
    menu = " / ".join(words[s] for s in allowed) + (" [Enter = 2]" if default else "")
    while True:
        typed = input(f"Use it for: {menu}: ").strip().casefold()
        if typed in ("skip", "quit"):
            return typed
        if not typed and default:
            return default
        if (scope := {"1": "general", "2": "company", "3": "job"}.get(typed)) in allowed:
            return scope


def review() -> int:
    """Go through the waiting questions in the terminal; returns how many were approved. Each is saved at once."""
    waiting, done = pending(), 0
    print(f"{len(waiting)} question(s) waiting for you.")
    try:
        for entry in waiting:
            entry = next((p for p in pending() if p["id"] == entry["id"]), None)
            if not entry:
                continue   # answered by an earlier "every company"
            label, options = entry["label"], entry["options"]
            legal = _legal().category(label, options) is not None or _legal().HOLD(label, options)
            _show(entry, legal)
            value = _ask_value(entry, legal)
            scope = _ask_scope(entry, legal) if value not in ("skip", "quit") else value
            if scope == "quit":
                break
            if scope == "skip":
                continue   # stays on the list for next time
            try:
                approve(entry["id"], value, scope)
                done += 1
            except ValueError as e:
                print(f"  Not saved: {e}")
    except (EOFError, KeyboardInterrupt):
        print()
    print(f"{done} approved, {len(pending())} still waiting.")
    return done
