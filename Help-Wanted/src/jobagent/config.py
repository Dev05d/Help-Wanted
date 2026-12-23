"""Project paths and YAML config."""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path, PurePosixPath

import yaml

ROOT = Path(os.environ.get("JOBAGENT_HOME") or Path(__file__).resolve().parents[2])
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "jobagent.db"
SHORTLIST_DIR = ROOT / "shortlists"
RUN_LOG_DIR = ROOT / "run_logs"
APPLICATIONS_CSV = ROOT / "applications.csv"


def _load(name: str) -> dict:
    path = CONFIG_DIR / name
    if not path.exists():
        raise SystemExit(f"Missing {path}: run `uv run jobagent init`, then fill it in following the comments in "
                         f"config/{name.replace('.yaml', '.example.yaml')}")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@lru_cache
def settings() -> dict:
    return _load("settings.yaml")


def resume_types() -> dict[str, dict]:
    """settings.yaml `resumes`, in order. A mistake there stops the program: it decides which file an employer gets."""
    types = settings().get("resumes")

    def stop(why: str):
        raise SystemExit(f"settings.yaml > resumes: {why} (see config/settings.example.yaml)")

    if not isinstance(types, dict) or not types:
        stop("define at least one resume type")
    for name, t in types.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            stop(f"the type name {name!r} may only use letters, digits, - and _")
        file = t.get("file") if isinstance(t, dict) else None
        parts = PurePosixPath(file).parts if isinstance(file, str) else ()
        if len(parts) < 2 or parts[0] != "materials" or ".." in parts:
            stop(f"{name}: `file` must be a relative path under materials/")
        if "titles" in t:
            if not isinstance(t["titles"], str) or not t["titles"].strip():
                stop(f"{name}: `titles` must be a pattern; leave it out only for the type used when no other fits")
            try:
                re.compile(t["titles"])
            except re.error as e:
                stop(f"{name}: `titles` is not a valid pattern: {e}")
    if (n := sum("titles" not in t for t in types.values())) != 1:
        stop(f"exactly one type must have no `titles` (used when no other fits), found {n}")
    return types


FILL_IN = "FILL_IN"  # what the example files hold in place of a fact about the applicant
_YES_NO = ("authorized_to_work_in_us", "requires_sponsorship_now_or_future", "us_citizen_or_permanent_resident",
           "permanent_or_indefinite")


def _marked(data, where: str) -> list[str]:
    """Where FILL_IN is still in the data, e.g. "profile.yaml > name > first"."""
    if isinstance(data, dict):
        return [x for k, v in data.items() for x in _marked(v, f"{where} > {k}")]
    if isinstance(data, list):
        return [x for i, v in enumerate(data, 1) for x in _marked(v, f"{where} #{i}")]
    return [where] if FILL_IN in str(data) else []


def unfilled(prof: dict, answers: list | None) -> list[str]:
    """Facts nobody has filled in yet. A blank yes/no would read as "No" on a form, so those must be true or false."""
    wa = prof.get("work_authorization") or {}
    out = _marked(prof, "profile.yaml")
    out += [f"profile.yaml > work_authorization > {k} (must be true or false)" for k in _YES_NO
            if not isinstance(wa.get(k), bool) and FILL_IN not in str(wa.get(k))]
    out += [f"answers.yaml /{str(a.get('match'))[:50]}/" for a in answers or []
            if a.get("answer") in (None, "") or FILL_IN in str(a.get("answer"))]
    return out


def _answers() -> list | None:
    path = CONFIG_DIR / "answers.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None


def missing_facts() -> list[str]:
    return unfilled(_load("profile.yaml"), _answers())


@lru_cache
def profile() -> dict:
    """The applicant's facts. Stops the program while any fact, here or in answers.yaml, is not filled in: checked here,
    before any browser or worker starts, so a form can never receive a placeholder or a default."""
    p = _load("profile.yaml")
    if (left := unfilled(p, _answers())):
        raise SystemExit(f"{len(left)} answer(s) are not filled in yet: {'; '.join(left[:8])}"
                         f"{' ...' if len(left) > 8 else ''}. Run `uv run jobagent check` for the full list")
    return p


def degree_level(edu: dict) -> str:
    """master | bachelor | phd | associate | other: education[].level, else read from the degree name."""
    if edu.get("level"):
        return str(edu["level"]).lower()
    d = str(edu.get("degree", "")).lower()
    for level, pattern in (("phd", r"ph\.?\s?d|doctor"), ("master", r"master|\bm\.?\s?(s|sc|eng|a|phil)\b|\bmba\b"),
                           ("bachelor", r"bachelor|\bb\.?\s?(s|sc|eng|e|a|tech)\b"), ("associate", r"associate")):
        if re.search(pattern, d):
            return level
    return "other"


def applicant_level(p: dict | None = None) -> str:
    """The degree the applicant is studying for now (the first education entry)."""
    edu = (p or profile())["education"]
    return degree_level(edu[0]) if edu else "other"
