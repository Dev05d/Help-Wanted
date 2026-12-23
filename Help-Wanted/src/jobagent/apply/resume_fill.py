"""Fill resume-copy fields (work experience, education, skills) straight from the structured resume (jobagent.resume).

Entries are matched by position: the n-th "Job Title" box on the page is the n-th job on the resume, and a picker
labelled "Work Experience 2 — From" is the second job's start date. An entry that already shows another company or
school is left alone, and a list gets a value only when one option clearly says the same: anything else is for the applicant.
"""
from __future__ import annotations

import re

from .. import degrees
from .forms import CHOICE_KINDS, best_option, broader_majors, norm

_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"]
_ENTRY = re.compile(r"^(work experience|experience|employment|education)\s*(\d+)\s*(.*)$")

_WORK = {
    "title": re.compile(r"^(job )?title$|^position( title)?$|^role$"),
    "company": re.compile(r"^company( name)?$|^employer( name)?$|^organization$"),
    "location": re.compile(r"^location$|^city$"),
    "current": re.compile(r"^i currently work here$|^current(ly)? (employer|job|position|role)$"),
    "description": re.compile(r"^(role )?description$|^responsibilities$|^summary$"),
    "start": re.compile(r"^(from|start date|start)$"),
    "end": re.compile(r"^(to|end date|end)( actual or expected)?$"),
    "start_month": re.compile(r"^start date month$"),
    "start_year": re.compile(r"^start date year$"),
    "end_month": re.compile(r"^end date month$"),
    "end_year": re.compile(r"^end date year$"),
}
_ENDS = ("end", "end_month", "end_year")
_DATES = ("start", "start_month", "start_year", *_ENDS)
_EDU = {
    "school": re.compile(r"^(school|university|school or university|institution|college)( name)?$"),
    "degree": re.compile(r"^degree( type| level| earned)?$"),
    "field": re.compile(r"^(field of study|major|discipline|area of study|program)$"),
    "gpa": re.compile(r"^(overall result( gpa)?|gpa|cumulative gpa|grade point average)$"),
    "start": re.compile(r"^(from|start date|start|start year)$"),
    "end": re.compile(r"^(to|end date|end|end year|(expected )?graduation( date)?)( actual or expected)?$"),
    "start_month": re.compile(r"^start date month$"),
    "start_year": re.compile(r"^start date year$"),
    "end_month": re.compile(r"^end date month$"),
    "end_year": re.compile(r"^end date year$"),
}
_SKILLS = re.compile(r"skill")
def _ym(v: str) -> tuple[int, int] | None:
    m = re.match(r"^(\d{4})-(\d{2})$", str(v))
    return (int(m.group(1)), int(m.group(2))) if m else None


def _choice(f: dict, candidates: list[str], prefix: bool = False) -> str | None:
    """The one option that says a candidate: word for word, or with only a bracketed note added (`prefix`: or the only
    one starting with it, for degree lists already narrowed to the right kind). No options: the first candidate."""
    opts = f.get("options") or []
    if not (f["kind"] in CHOICE_KINDS and opts):
        return candidates[0] if candidates else None
    for c in candidates:
        if (hit := next((o for o in opts if norm(o) == norm(c)), None)):
            return hit
    for c in candidates:
        hits = [o for o in opts if norm(re.sub(r"\(.*?\)", " ", o)) == norm(c)
                or prefix and norm(o).startswith(norm(c) + " ")]
        if len(hits) == 1:
            return hits[0]
    return None


def top_skills(data: dict, n: int = 5) -> list[str]:
    groups = list((data.get("skills") or {}).items())
    groups.sort(key=lambda kv: "language" not in kv[0].lower())  # programming languages first
    out: list[str] = []
    for i, (_, items) in enumerate(groups):
        for s in (items or [])[: 3 if i == 0 else 2]:
            s = re.sub(r"\s*\(.*?\)", "", str(s)).strip()
            if s and s not in out:
                out.append(s)
    return out[:n]


def in_entry(label: str) -> bool:
    """The label itself says which work or education entry it belongs to ("Education 2 — City")."""
    return bool(_ENTRY.match(norm(label)))


def _places(fields: list[dict]) -> list[tuple[dict, str | None, int, str]]:
    """(field, "work" | "edu" | None, entry index, label within the entry) for every field."""
    labels = [norm(f.get("label", "")) for f in fields]
    work_page = any(_WORK["title"].match(l) for l in labels) and any(_WORK["company"].match(l) for l in labels)
    edu_page = any(_EDU["school"].match(_ENTRY.sub(r"\3", l)) for l in labels)
    has_work = work_page or any(m and m.group(1) != "education" for m in map(_ENTRY.match, labels))
    out = []
    for f, label in zip(fields, labels):
        section, idx, base = None, f.get("nth", 0), label
        if (m := _ENTRY.match(label)):  # "Work Experience 2 — From": the entry is in the label
            section = "edu" if m.group(1) == "education" else "work"
            idx, base = int(m.group(2)) - 1, m.group(3).strip()
        if section is None and has_work and edu_page and any(_WORK[k].match(base) for k in _DATES):
            out.append((f, None, idx, base))  # a bare "From" on a page with both sections: which entry is it?
        elif section != "edu" and (work_page or section == "work") and any(p.match(base) for p in _WORK.values()):
            out.append((f, "work", idx, base))
        elif section != "work" and (edu_page or section == "edu") and any(p.match(base) for p in _EDU.values()):
            out.append((f, "edu", idx, base))
        else:
            out.append((f, None, idx, base))
    return out


_ANCHOR = {"work": "company", "edu": "school"}  # what names an entry


def _table(section: str) -> dict:
    return _WORK if section == "work" else _EDU


def _same_name(have: str, name: str) -> bool:
    bare = lambda v: norm(re.sub(r"(?i)^the\s+", "", str(v or "")))  # noqa: E731
    first = lambda v: bare(re.split(r"\s*[—-]\s+|\s+[—-]\s*", str(v or ""))[0])  # noqa: E731  "Acme — Adv." → "acme"
    return bool(bare(have)) and (bare(have) == bare(name) or first(have) == first(name))


def entries_shown(shown: dict[int, str], entries: list[dict], key: str, same=None) -> dict[int, dict]:
    """Which resume entry each entry on the page is, from the company or school it shows (position → name). Two roles at
    one company are told apart by their place when the whole page follows the resume, else by their order when the page
    shows as many of them as the resume has. Anything less certain is left out: the first role there would be a guess."""
    same = same or _same_name
    in_order = all(i < len(entries) and same(name, entries[i].get(key, "")) for i, name in shown.items())
    out = {}
    for idx, name in shown.items():
        mine = [e for e in entries if same(name, e.get(key, ""))]
        there = sorted(i for i, other in shown.items() if [e for e in entries if same(other, e.get(key, ""))] == mine)
        if len(mine) == 1 and len(there) == 1:
            out[idx] = mine[0]
        elif in_order:
            out[idx] = entries[idx]
        elif len(mine) == len(there):
            out[idx] = mine[there.index(idx)]
    return out


def _anchors(places: list) -> dict[tuple[str, int], str]:
    """The company or school each entry already shows."""
    return {(section, idx): f["value"] for f, section, idx, base in places
            if section and _table(section)[_ANCHOR[section]].match(base)
            and isinstance(f.get("value"), str) and f["value"]}


def resolve(fields: list[dict], data: dict) -> dict[str, object]:
    """field id → value for every field this module can answer from the structured resume."""
    places = _places(fields)
    anchors = _anchors(places)
    entries = {"work": data.get("experience") or [], "edu": data.get("education") or []}
    out: dict[str, object] = {}
    for f, section, idx, base in places:
        if _SKILLS.search(norm(f.get("label", ""))) and f["kind"] == "combobox":
            if not f.get("options") and (skills := top_skills(data)):
                out[f["id"]] = ", ".join(skills)
            continue
        if not section or idx >= len(entries[section]):
            continue
        entry = entries[section][idx]
        if (shown := anchors.get((section, idx))) and not _same_name(shown, entry.get(_ANCHOR[section], "")):
            continue  # the site shows another job or school here: position says nothing about this entry
        v = (_work_value if section == "work" else _edu_value)(f, base, entry)
        if isinstance(v, str) and f["kind"] in CHOICE_KINDS and f.get("options"):
            name = v
            v = _choice(f, [v, re.sub(r"(?i)^the\s+", "", v)])  # a list: only the option that clearly says it
            if v is None and section == "edu" and _EDU["school"].match(base) and f.get("editable") and len(f["options"]) >= 100:
                v = name  # Greenhouse shows the first 100 schools until you type: the filler searches for the rest
        if v is not None:
            out[f["id"]] = v
    return out


def not_asked(fields: list[dict], data: dict) -> set[str]:
    """End dates of the jobs whose "current role" box gets ticked: the form switches them off. If it doesn't, they are
    still required and empty before Submit, which stops the job."""
    places, got = _places(fields), resolve(fields, data)
    now = {idx for f, section, idx, base in places
           if section == "work" and _WORK["current"].match(base) and got.get(f["id"]) is True}
    return {f["id"] for f, section, idx, base in places
            if section == "work" and idx in now and any(_WORK[k].match(base) for k in _ENDS)}


def anchored(f: dict, fields: list[dict]) -> bool:
    """The page shows which job or school this field's entry is."""
    places = _places(fields)
    place = next((p for p in places if p[0] is f), None)
    return bool(place and place[1] and (place[1], place[2]) in _anchors(places))


def expected(f: dict, fields: list[dict], data: dict) -> list:
    """Every way the parsed resume would fill this field, for the pre-submit check. The entry is found by the company or
    school it shows, so a site that lists them in another order still agrees."""
    places = _places(fields)
    place = next((p for p in places if p[0] is f), None)
    if not place or not place[1]:
        return []
    _, section, idx, base = place
    entries = (data.get("experience") if section == "work" else data.get("education")) or []
    table, key = _table(section), _ANCHOR[section]
    have = str(f.get("value") or "")
    if table[key].match(base):
        return [have if _same_name(have, e.get(key, "")) else e.get(key) for e in entries]
    shown = {i: name for (s, i), name in _anchors(places).items() if s == section}
    if idx in shown:
        entry = entries_shown(shown, entries, key).get(idx)
    else:
        entry = entries[idx] if idx < len(entries) else None
    if not entry:
        return []
    value = (_work_value if section == "work" else _edu_value)(f, base, entry)
    out = [value] if value is not None else []
    for part in ("start", "end"):
        if not (ym := _ym(entry.get(part, ""))):
            continue
        if part in table and table[part].match(base):
            out.append(entry[part])
        if base == f"{part} date month":
            out += [_MONTHS[ym[1] - 1], f"{ym[1]:02d}", str(ym[1])]
    if section == "edu":
        if _EDU["degree"].match(base) and degrees.fit(have, entry.get("degree", ""), entry.get("level")) >= 3:
            out.append(have)
        if _EDU["field"].match(base) and entry.get("field"):
            out += [entry["field"], *broader_majors(entry["field"])]
    return out


def _work_value(f: dict, base: str, job: dict):
    if _WORK["title"].match(base):
        return job.get("title")
    if _WORK["company"].match(base):
        return job.get("company")
    if _WORK["location"].match(base):
        return job.get("location") or None
    if _WORK["current"].match(base):
        return job.get("end") == "present" if f["kind"] == "checkbox_single" else None
    if _WORK["description"].match(base):
        text = "\n".join(f"• {b}" for b in job.get("bullets") or [])
        return text[: f["maxlength"]] if f.get("maxlength") else text
    if (part := _month_or_year(f, _WORK, base, job)) is not None:
        return part
    if f["kind"] != "date_parts":
        return None  # free-text date boxes have site-specific formats: leave them to the LLM
    if _WORK["start"].match(base):
        return job.get("start")
    if _WORK["end"].match(base):
        return None if job.get("end") == "present" else job.get("end")
    return None


def _month_or_year(f: dict, table: dict, base: str, entry: dict) -> str | None:
    """A date asked for as two boxes. None for "present", or when the list doesn't offer it."""
    for part in ("start", "end"):
        if not (ym := _ym(entry.get(part, ""))):
            continue
        if table[f"{part}_month"].match(base):
            return _choice(f, [_MONTHS[ym[1] - 1], f"{ym[1]:02d}", str(ym[1])])
        if table[f"{part}_year"].match(base):
            return _choice(f, [str(ym[0])])
    return None


def _edu_value(f: dict, base: str, school: dict):
    start, end = _ym(school.get("start", "")), _ym(school.get("end", ""))
    if _EDU["school"].match(base):
        return school.get("school")
    if _EDU["degree"].match(base):
        own, level = school.get("degree", ""), school.get("level")
        if f["kind"] in CHOICE_KINDS and (opts := f.get("options")):
            f = {**f, "options": [o for o in opts if degrees.fit(o, own, level) >= 1]}
            if not f["options"]:
                return None  # the list doesn't offer this degree: not a guess to make
        return _choice(f, [*degrees.words(own, level), own], prefix=True)
    if _EDU["field"].match(base):
        return _choice(f, [school.get("field", "")]) if school.get("field") else None
    if _EDU["gpa"].match(base):
        return re.sub(r"\s*/.*$", "", school.get("gpa") or "") or None   # "3.70/4.00" → "3.70"
    if (part := _month_or_year(f, _EDU, base, school)) is not None:
        return part
    if _EDU["start"].match(base) and start:
        return school.get("start") if f["kind"] == "date_parts" else None
    if _EDU["end"].match(base) and end:
        return school.get("end") if f["kind"] == "date_parts" else None
    return None
