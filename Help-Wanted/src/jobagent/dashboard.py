"""The review page online: what may leave this computer, and how the answers come back.

The page holds the employers' questions and harmless suggestions. Work authorization, citizenship, clearance, address,
age, self-identification and similar facts stay here: for those the page only knows whether a saved answer exists. The
applicant can choose "use my saved answer" there, and sees and confirms the answer itself in this terminal.

What comes back is checked like anything typed in `jobagent review`. It can answer a waiting question and nothing else:
it can't submit, change settings or pick files."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import approvals, config
from .apply import answers, legal

PRIVATE = {"secret", "export", "clearance", "record", "authorization", "history", "identity", "address"}
SAVED, VALUE = "saved", "value"


def _field(entry: dict) -> dict:
    return {"id": "x", "kind": entry["kind"], "label": entry["label"], "options": entry["options"], "value": ""}


def _personal(profile: dict) -> list[str]:
    """Words that give away where the applicant lives or how to reach them."""
    contact = profile.get("contact") or {}
    address = {k: v for k, v in (contact.get("address") or {}).items() if k != "country"}
    found = [contact.get("email"), contact.get("phone"), contact.get("school_email"), *address.values()]
    return [w for v in found if len(w := legal.norm(v or "")) > 1]


def _mentions(value, profile: dict) -> bool:
    text = f" {legal.norm(' '.join(map(str, value)) if isinstance(value, list) else value)} "
    return any(f" {word} " in text for word in _personal(profile))


def is_private(entry: dict, profile: dict) -> bool:
    label = entry["label"]
    return bool(legal.categories(label, entry["options"]) & PRIVATE) or legal.norm(label) in ("location", "city") \
        or _mentions(entry["value"], profile)


def _work_fact(entry: dict, profile: dict):
    """The setup answer to a work authorization question whose wording code won't fill in by itself. It is only ever
    shown to the applicant to confirm. None when the wording doesn't fit one fact."""
    text, work = legal.norm(entry["label"]), profile.get("work_authorization") or {}
    options = {legal.norm(o): o for o in entry["options"]}
    citizen_or_resident = work.get("us_citizen_or_permanent_resident")
    if not options or re.search(r"\b(not|without|unless|except|outside|canada)\b", text.replace("not limited to", "")):
        return None
    if re.search(r"\bsponsor|\bimmigration case\b", text):
        named = [o for n, o in options.items() if re.search(r"\b(us|u s) citizen\b", n)]
        need = work.get("requires_sponsorship_now_or_future")
        if named:
            return named[0] if citizen_or_resident is True and need is False and len(named) == 1 else None
        if need is True and "future" not in text:
            return None   # "yes, now or later" doesn't say whether it is needed today
        return options.get("yes" if need else "no") if isinstance(need, bool) else None
    if re.search(r"\b(authorized|eligible) to (legally |lawfully )?work\b", text):
        allowed = work.get("authorized_to_work_in_us")
        return options.get("yes" if allowed else "no") if isinstance(allowed, bool) else None
    citizen = legal._us_citizen(work)
    resident = citizen is False and citizen_or_resident is True and legal.norm(work.get("green_card")) == "yes"
    status = r"\ba citizen of the united states$" if citizen else r"\ba lawful permanent resident of the united states\b"
    named = [o for n, o in options.items() if re.search(status, n)] if citizen or resident else []
    return named[0] if len(named) == 1 else None


def saved_answer(entry: dict, profile: dict):
    """What "use my saved answer" means for this question, checked against its options; None when there is none."""
    kinds = legal.categories(entry["label"], entry["options"])
    if "secret" in kinds or "consent" in kinds or legal.HOLD(entry["label"], entry["options"]):
        return None
    value = legal.answer(_field(entry), profile, entry["company"])
    if value is None and entry["source"] == "setup answers":
        value = entry["value"]
    if value in (None, "", []) and "authorization" in kinds:
        value = _work_fact(entry, profile)
    if value in (None, "", []) or answers.no_may_be_wrong(_field(entry), value, profile, entry["company"]):
        return None
    if entry["kind"] == "checkbox" and entry["options"] and isinstance(value, str):
        value = [value]
    try:
        return approvals._checked(entry, value)
    except ValueError:
        return None


def export() -> list[dict]:
    """The waiting questions as the page may hold them. A private one carries no value, only whether one is saved."""
    profile, out = config.profile(), []
    for e in approvals.pending():
        kinds = legal.categories(e["label"], e["options"])
        private = is_private(e, profile)
        sensitive = bool(kinds) or legal.HOLD(e["label"], e["options"])
        suggest = not private and not sensitive and e["value"] not in ("", [])
        out.append({"id": e["id"], "company": e["company"], "jobs": e["jobs"], "label": e["label"], "kind": e["kind"],
                    "options": e["options"], "scopes": list(approvals._scopes(e)), "private": private,
                    "ready": private and saved_answer(e, profile) is not None, "sensitive": sensitive,
                    "suggestion": e["value"] if suggest else "", "source": e["source"] if suggest else "none"})
    return out


def _read(path: Path) -> list[dict]:
    items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(items, list) or not all(isinstance(i, dict) and isinstance(i.get("id"), str) for i in items):
        raise ValueError(f"{path} doesn't hold a list of answers")
    return items


def _shown(value) -> str:
    value = "Yes" if value is True else "No" if value is False else value
    return approvals._line(", ".join(value) if isinstance(value, list) else value)


def take(path: Path, ask=input) -> tuple[int, int]:
    """Save the answers given on the page; returns (saved, not saved). Private ones are listed here first and saved only
    after a typed "yes". Anything that doesn't fit its question is reported and keeps waiting."""
    profile, waiting = config.profile(), {e["id"]: e for e in approvals.pending()}
    saved = left = 0
    confirm = []
    for item in _read(path):
        entry = waiting.get(item["id"])
        if not entry:
            continue   # answered already
        try:
            scope = item.get("scope")
            if scope not in approvals._scopes(entry):
                raise ValueError("it can't be reused that widely")
            if item.get("answer") == SAVED:
                value = saved_answer(entry, profile)
                if value is None:
                    raise ValueError("there is no saved answer for it")
                confirm.append((entry, value, scope))
                continue
            if item.get("answer") != VALUE:
                raise ValueError("the page sent no answer")
            if is_private(entry, profile):
                raise ValueError("private answers are not taken from the page")
            approvals.approve(entry["id"], item.get("value"), scope)
            saved += 1
        except ValueError as e:
            left += 1
            print(f"Not saved: {approvals._line(entry['company'])}: {approvals._line(entry['label'])[:90]}: {e}")
    if confirm:
        print(f"\n{len(confirm)} answer(s) from your setup. Check each one:\n")
        for n, (entry, value, _) in enumerate(confirm, 1):
            print(f"{n:3}. {approvals._line(entry['company'])}: {approvals._line(entry['label'])}\n     -> {_shown(value)}\n")
        try:
            typed = ask("Type yes if all of them are right, or the numbers that are wrong (for example 3,7): ").strip()
        except (EOFError, KeyboardInterrupt):
            typed = ""
        wrong = {int(n) for n in re.findall(r"\d+", typed)} if re.fullmatch(r"\d+(\s*,\s*\d+)*", typed) else None
        if typed.casefold() == "yes":
            wrong = set()
        if wrong is None or not wrong <= set(range(1, len(confirm) + 1)):
            print("Nothing from this list was saved.")
            wrong = set(range(1, len(confirm) + 1))
        before = {e["id"] for e in approvals.pending()}   # the same command may have finished in another window meanwhile
        for n, (entry, value, scope) in enumerate(confirm, 1):
            if n in wrong:
                left += 1
                if entry["id"] not in before:
                    print(f"Number {n} was already saved in another window. Tell Claude it is wrong so it can be removed.")
            elif entry["id"] in {e["id"] for e in approvals.pending()}:   # "every company" for one can settle the next
                approvals.approve(entry["id"], value, scope)
                saved += 1
            elif entry["id"] in before:
                saved += 1
    print(f"{saved} saved, {len(approvals.pending())} still waiting.")
    return saved, left
