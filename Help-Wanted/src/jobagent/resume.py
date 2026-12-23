"""Which resume file a job gets, and structured resumes. The types are defined in settings.yaml; a PDF in
materials/tailored/<job ID>.pdf wins for that job. A missing file stops the job: another resume is never sent instead.

Each resume file is parsed once (by the LLM) into config/resumes/<type>.yaml, which you can read and correct. Form fields that just copy the resume (work experience, education, skills) are then filled straight from
it, with no LLM call per job. If the resume file changes, the YAML is stale and is ignored until `jobagent resume parse`.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import unicodedata
from datetime import date
from pathlib import Path

import yaml

from . import config, sites

log = logging.getLogger("jobagent")

DIR = config.CONFIG_DIR / "resumes"
MIN_TEXT = 200  # characters; a resume with less is a scan or an export gone wrong
_ID = re.compile(r"[A-Za-z0-9_-]+")
_KEY = re.compile(r"(tailored/)?[A-Za-z0-9_-]+")  # a type name, or tailored/<job ID>
_DATE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_LEVELS = ("master", "bachelor", "phd", "associate", "other")
_BULLET_MARK = re.compile(r"^\s*(?:(?:[-*–]\s+|[•·]\s*))+")  # "-40%" keeps its sign: a dash needs a space after it

PROMPT = """Turn the resume below into JSON. Copy names exactly as written on the resume (company, job title, school,
degree, location); never invent or embellish anything. Keep entries in the order they appear (most recent first).
"education" is for colleges and universities only: leave out high schools. When a school has no start date, its start is
"". A job that ends in "Present" has the end "present".

{{"experience": [{{"company": "...", "title": "...", "location": "...", "start": "YYYY-MM", "end": "YYYY-MM or present",
                  "bullets": ["one string per bullet, verbatim"]}}],
 "education": [{{"school": "...", "degree": "e.g. M.S. in Computer Science", "level": "master|bachelor|phd|associate|other",
                 "field": "the major, e.g. Computer Science", "location": "...", "start": "YYYY-MM", "end": "YYYY-MM",
                 "gpa": "as written, or empty", "honors": "as written, or empty"}}],
 "projects": [{{"name": "...", "url": "...", "tech": ["..."], "bullets": ["..."]}}],
 "skills": {{"<category as written>": ["skill", "..."]}}}}

Resume:
<resume>
{text}
</resume>"""


def _tailored(job: str) -> str:
    return f"materials/tailored/{job}.pdf"


def of(row) -> str | None:
    """The resume key for this job: "tailored/<job ID>" when there is a file for it, else its resume type."""
    if row is None or "resume" not in row.keys() or not row["resume"]:
        return None
    job = str(row["id"] or "") if "id" in row.keys() else ""
    # lexists: a broken link must stop the job in source(), not quietly give way to the type's file
    if _ID.fullmatch(job) and os.path.lexists(config.ROOT / _tailored(job)):
        return f"tailored/{job}"
    return row["resume"]


def source(key: str | None) -> Path:
    """The one file applications upload for this key. Raises sites.Blocked rather than ever choosing another."""
    if not key:
        raise sites.Blocked("No resume type is set for this job, so no resume can be sent")
    if key.startswith("tailored/") and _KEY.fullmatch(key):
        rel = _tailored(key.partition("/")[2])
    elif key in (types := config.resume_types()):
        rel = types[key]["file"]
    else:
        raise sites.Blocked(f"Resume type {key} isn't defined in settings.yaml")
    path = config.ROOT / rel
    try:
        if not path.resolve().is_relative_to((config.ROOT / "materials").resolve()):
            raise sites.Blocked(f"The resume file {rel} points outside materials/; put the file itself there")
        if not path.is_file():
            raise sites.Blocked(f"The resume file {rel} is missing; put it there, nothing else is sent instead")
        with path.open("rb") as f:
            if f.read(5) != b"%PDF-":
                raise sites.Blocked(f"The resume file {rel} is not a PDF")
    except (OSError, RuntimeError) as e:  # unreadable, or a link that loops
        raise sites.Blocked(f"The resume file {rel} can't be read: {e}") from e
    return path


def keys() -> list[str]:
    """Every resume there is to parse: the types, then each tailored file."""
    tailored = sorted(p.stem for p in (config.ROOT / "materials/tailored").glob("*.pdf") if _ID.fullmatch(p.stem))
    return [*config.resume_types(), *(f"tailored/{job}" for job in tailored)]


def file_names() -> list[str]:
    """The names of the applicant's resume files, to tell old uploads of them apart from other attachments."""
    names = [Path(t["file"]).name for t in config.resume_types().values()]
    return sorted({*names, *(p.name for p in (config.ROOT / "materials/tailored").glob("*.pdf"))})


def _sha1(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def _squash(s: str) -> str:
    # NFKC: a PDF's "ﬁ" ligature must equal the "fi" the model writes
    return re.sub(r"[^a-z0-9]+", "", unicodedata.normalize("NFKC", str(s)).lower())


_HIGH_SCHOOL = re.compile(r"(?i)\b(high|secondary|middle) school\b|\bged\b")


def clean(data: dict) -> dict:
    """Take off the bullet marks a model copies along with the text: forms and the check below want the sentence only.
    A high school listed under a degree is not a college entry of its own."""
    if isinstance(data.get("education"), list):
        data["education"] = [e for e in data["education"] if not (isinstance(e, dict) and _HIGH_SCHOOL.search(
            f"{e.get('school')} {e.get('level')}"))]
    for e in [*(data.get("experience") or []), *(data.get("projects") or [])]:
        if isinstance(e, dict) and isinstance(e.get("bullets"), list):
            e["bullets"] = [t for b in e["bullets"] if (t := _BULLET_MARK.sub("", str(b)).strip())]
    return data


def add_dates(data: dict, profile: dict) -> dict:
    """Student resumes often give only the graduation month: a missing date is the one the applicant stated for that
    same school in profile.yaml. Another school's date is never used."""
    for e in data.get("education") or []:
        own = [p for p in profile.get("education") or [] if _squash(e.get("school") or "") in
               {_squash(n) for n in (p.get("school"), *(p.get("aliases") or [])) if n}]
        for k in ("start", "end"):
            if not e.get(k) and len(own) == 1 and _DATE.match(str(own[0].get(k) or "")):
                e[k] = str(own[0][k])
    return data


def validate(data: dict, text: str) -> list[str]:
    """Problems that mean the parse can't be trusted: text not on the resume, malformed dates, missing parts."""
    problems, flat = [], _squash(text)
    if not data.get("education"):
        problems.append("no education was parsed")
    if not data.get("experience") and not data.get("projects"):
        problems.append("no work experience or project was parsed")
    for kind, keys in (("experience", ("company", "title")), ("education", ("school",)), ("projects", ("name",))):
        for i, e in enumerate(data.get(kind) or [], 1):
            for k in keys:
                if not e.get(k) or _squash(e[k]) not in flat:
                    problems.append(f"{kind} #{i}: {k} {e.get(k)!r} does not appear in the resume text")
            for k in ("start", "end") if kind != "projects" else ():
                v = str(e.get(k, ""))
                if not (_DATE.match(v) or (k == "end" and v == "present")):
                    problems.append(f"{kind} #{i}: wrong date format for {k}: {v!r}")
    def check(where: str, value) -> None:
        if not _squash(value) or _squash(value) not in flat:
            problems.append(f"{where} {str(value)[:80]!r} does not appear in the resume text")

    def items(where: str, value) -> list:
        if value and not isinstance(value, list):
            problems.append(f"{where} is not a list")
            return []
        return value or []

    for kind in ("experience", "projects"):
        for i, e in enumerate(data.get(kind) or [], 1):
            for b in items(f"{kind} #{i}: bullets", e.get("bullets")):
                check(f"{kind} #{i}: bullet", b)
    skills = data.get("skills") or {}
    if not isinstance(skills, dict):
        problems.append("skills are not grouped by category")
        skills = {}
    for name, group in skills.items():
        for skill in items(f"skills {name!r}", group):
            check("skill", skill)
    for i, e in enumerate(data.get("education") or [], 1):
        check(f"education #{i}: degree", e.get("degree") or "")
        for k in ("field", "gpa", "honors"):
            if e.get(k) not in (None, ""):
                check(f"education #{i}: {k}", e[k])
        if e.get("level") not in _LEVELS:
            problems.append(f"education #{i}: unknown level: {e.get('level')!r}")
    return problems


def parse(kind: str, llm) -> Path:
    """Parse one resume with the LLM, check it against the original text, and write config/resumes/<key>.yaml."""
    from .apply.answers import resume_text
    path = source(kind)
    text = resume_text(str(path))
    if len(text.strip()) < MIN_TEXT:
        raise ValueError(f"{path.relative_to(config.ROOT)}: no readable text: export it as a text PDF, not a scan")
    data = llm.json_chat("You convert resumes into structured JSON. Reply with JSON only.", PROMPT.format(text=text),
                         max_tokens=8000)
    data = {k: data.get(k) or ([] if k != "skills" else {}) for k in ("experience", "education", "projects", "skills")}
    data = add_dates(clean(data), config.profile())
    problems = validate(data, text)
    if problems:
        raise ValueError("The parsed resume doesn't match the original text, not saved:\n  " + "\n  ".join(problems))
    out = DIR / f"{kind}.yaml"
    out.parent.mkdir(parents=True, exist_ok=True)
    header = (f"# Parsed from {path.relative_to(config.ROOT)} by `jobagent resume parse` ({date.today()}); please check it.\n"
              "# You can edit this file directly. If the resume file changes, run `uv run jobagent resume parse` again.\n")
    body = yaml.safe_dump({"source": str(path.relative_to(config.ROOT)), "source_sha1": _sha1(path), **data},
                          allow_unicode=True, sort_keys=False, width=120)
    out.write_text(header + body, encoding="utf-8")
    _cache.clear()
    return out


_cache: dict[str, dict | None] = {}
_lock = threading.Lock()
_warned: set[str] = set()


def structured(kind: str | None) -> dict | None:
    """The parsed resume for this key, or None when there is none or it no longer matches the resume file."""
    if not kind or not _KEY.fullmatch(kind):
        return None
    with _lock:
        if kind in _cache:
            return _cache[kind]
        path, data = DIR / f"{kind}.yaml", None
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            try:
                src = source(kind)
            except sites.Blocked:
                return None  # not cached: the file may be put back
            if data.get("source") != str(src.relative_to(config.ROOT)) or data.get("source_sha1") != _sha1(src):
                if kind not in _warned:
                    log.warning("Resume %s changed, so its parsed copy is out of date: the LLM reads the resume for now; run `uv run jobagent resume parse` to update", kind)
                    _warned.add(kind)
                data = None
        _cache[kind] = data
        return data
