"""Everything the local pages read, plus the question and mark actions. Each call returns JSON-ready data.

LookupError means something unknown was asked for, ValueError that the input is bad."""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .. import approvals, config, dashboard, history, pipeline, problems as saved_problems, reasons, report, resume, sites
from ..apply import legal
from ..db import DB
from ..rules import canonical_key, coop_title, is_us_location

log = logging.getLogger("jobagent")

PAGE = 100
GROUPS = ("ready", "held", "essay", "submitted", "unscreened", "dropped")
RECENT = 12
ESSAYS = (reasons.ESSAY, reasons.ESSAY_NO_AI)
KEPT = (*ESSAYS, reasons.COVER_LETTER)
HELD_STAGES = ("manual", "unsure", "blocked", "failed", "unconfirmed")
UNSCREENED = ("new", "pending", "error")
KINDS = {
    "questions": ("Questions for you", "Answer these and the job goes back in the queue.", "Waiting for your answers"),
    "check_inbox": ("Check your inbox", "These may already have been sent. Look for a confirmation first.", "Check your inbox"),
    "unsure": ("Needs a look", "Screening couldn't decide whether you qualify.", "Needs a look"),
    "cover_letter": ("Cover letters", "The form requires a cover letter.", "Needs a cover letter"),
    "manual": ("Apply by hand", "The program couldn't finish these.", "Apply by hand"),
}
_COLUMNS = "id, company, title, url, ats, locations, date_posted, active, stage, reason, resume, fit"
_LATEST = "SELECT id, job_id, at, mode, status, reason FROM attempts WHERE id IN (SELECT MAX(id) FROM attempts GROUP BY job_id)"


# ---- reading ---------------------------------------------------------------------------------------------------------
@contextmanager
def _db():
    """A read-only connection for one call; None while there is no database."""
    if not config.DB_PATH.exists():
        yield None
        return
    conn = sqlite3.connect(config.DB_PATH.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def _query(conn, sql: str, params: tuple = ()) -> list:
    return [] if conn is None else conn.execute(sql, params).fetchall()


def _waiting() -> set[str]:
    return {j["job_id"] for q in approvals.pending() for j in q["jobs"]}


def _place(job, last, waiting: set) -> tuple[str, str]:
    """The job's group and, when it waits for the applicant, its kind. Essays are a group of their own, not something that is held up
   ."""
    stage, why = job["stage"], job["reason"]
    tried = last["reason"] if last else ""
    status = last["status"] if last else ""
    if stage == "applied":
        return "submitted", ""
    essay = reasons.has(why, *ESSAYS) or reasons.has(tried, *ESSAYS)
    asked = status == "needs_approval" and job["id"] in waiting
    cut_off = stage == "eligible" and status == "submitting"  # a run is at the Submit click, or died there
    held = (stage in HELD_STAGES or stage == "skip" and reasons.has(why, *KEPT)
            or stage == "eligible" and (status == "skip" and reasons.has(tried, *KEPT) or asked or cut_off))
    if not held:
        if stage == "eligible" and job["active"]:
            return "ready", ""
        return ("unscreened" if stage in UNSCREENED else "dropped"), ""
    # possibly sent comes first: nothing else matters until the inbox is checked
    if cut_off or status == "unconfirmed" or reasons.has(why, reasons.AFTER_CLICK):
        kind = "check_inbox"
    elif essay:   # before its questions: answering them wouldn't get the form sent
        return "essay", "essay"
    elif asked:
        kind = "questions"
    elif reasons.has(why, reasons.COVER_LETTER) or reasons.has(tried, reasons.COVER_LETTER):
        kind = "cover_letter"
    else:
        kind = "unsure" if stage == "unsure" else "manual"
    return "held", kind


def _clean(reason: str | None) -> str:
    """A reason as shown on the page: no leading code and no commands to run."""
    text = re.sub(r"(^|screening rule: )[A-Z][A-Z_]{2,}:\s*", r"\1", reason or "")
    text = re.sub(r"\s*\([^()]*(?:jobagent |config/)[^()]*\)", "", text)
    text = re.sub(r"run `[^`]*jobagent [^`]*` or ", "", text)
    parts = re.split(r"([:;,] )", text)  # clauses at the even places, separators between them
    kept = parts[0]
    for sep, clause in zip(parts[1::2], parts[2::2]):
        if not re.search(r"`[^`]*jobagent [^`]*`", clause):
            kept += sep + clause
    kept = kept.replace(" ;; ", "; ").strip()
    return kept[:1].upper() + kept[1:]


def _locations(job) -> list[str]:
    return [str(x) for x in json.loads(job["locations"] or "[]")]


def _status(job, group: str, kind: str, how: str) -> str:
    if group == "submitted":
        return "Sent by the program" if how == "automatic" else "Sent by you"
    if group == "held":
        return KINDS[kind][2]
    if group == "essay":
        return "Has an essay question"
    if group == "ready":
        return "Ready"
    if group == "unscreened":
        return "Check failed, will retry" if job["stage"] == "error" else "Not checked yet"
    if not job["active"]:
        return "Closed"
    if reasons.has(job["reason"], reasons.TOO_OLD):
        return "Too old"
    if coop_title(job["title"]):
        return "Co-op"
    places = _locations(job)
    if places and not any(map(is_us_location, places)):
        return "Not in the U.S."
    return {"skip": "Not a match", "duplicate": "Duplicate", "done": "Already handled"}.get(job["stage"], "Not a match")


class _Jobs:
    """Every job with its latest attempt and group, read with three queries."""

    def __init__(self, conn):
        self.rows = _query(conn, f"SELECT {_COLUMNS} FROM jobs ORDER BY date_posted DESC, company, id")
        self.latest = {a["job_id"]: a for a in _query(conn, _LATEST)}
        self.auto = {a["job_id"]: a for a in _query(
            conn, "SELECT id, job_id, at FROM attempts WHERE mode = 'submit' AND status = 'submitted' ORDER BY id")}
        for jid, a in self.latest.items():   # the program clicked Submit, and the owner confirmed it later
            if a["mode"] == "submit" and a["status"] in ("unconfirmed", "submitting"):
                self.auto.setdefault(jid, a)
        waiting = _waiting()
        self.places = {r["id"]: _place(r, self.latest.get(r["id"]), waiting) for r in self.rows}
        self.by_id = {r["id"]: r for r in self.rows}

    def how(self, jid: str) -> str:
        if self.places[jid][0] != "submitted":
            return ""
        return "automatic" if jid in self.auto else "by_hand"

    def job(self, row) -> dict:
        jid = row["id"]
        group, kind = self.places[jid]
        last, how = self.latest.get(jid), self.how(jid)
        why = row["reason"]
        if group in ("held", "essay") and row["stage"] == "eligible" and last:
            why = last["reason"]  # what holds it is in the attempt, not in the screening reason
        posted = ""
        if row["date_posted"]:
            posted = datetime.fromtimestamp(row["date_posted"], timezone.utc).strftime("%Y-%m-%d")
        return {"id": jid, "company": row["company"], "title": row["title"], "url": row["url"], "system": row["ats"],
                "locations": _locations(row), "posted": posted, "stage": row["stage"], "reason": _clean(why),
                "resume": row["resume"] or "", "fit": row["fit"], "group": group, "status": _status(row, group, kind, how),
                "how": how, "kind": kind, "last": {k: last[k] for k in ("at", "mode", "status")} if last else None}

    def held(self, kind: str) -> list:
        return [r for r in self.rows if self.places[r["id"]] == ("held", kind)]


# ---- overview, jobs, held, submissions -------------------------------------------------------------------------------
def _run_settings() -> dict:
    try:
        cfg = config.settings()
    except SystemExit:  # no settings.yaml yet
        cfg = {}
    applying, llm = cfg.get("applying") or {}, cfg.get("llm") or {}
    return {"mode": applying.get("mode") or "", "term": cfg.get("term") or "", "max_age_days": cfg.get("max_age_days"),
            "essays": applying.get("essays") or "", "max_per_day": applying.get("max_per_day"),
            "model": llm.get(f"{llm.get('use')}_model") or ""}


def overview() -> dict:
    with _db() as conn:
        jobs = _Jobs(conn)
        recent = _query(conn, "SELECT job_id, at, mode, status, reason FROM attempts ORDER BY id DESC LIMIT ?", (RECENT,))
        fetched = _query(conn, "SELECT MAX(last_seen) FROM jobs")
    counts = dict.fromkeys(("found", "open", "ready", "held", "essay", "submitted", "automatic", "by_hand", "unscreened", "dropped"), 0)
    held = dict.fromkeys(KINDS, 0)
    for r in jobs.rows:
        group, kind = jobs.places[r["id"]]
        counts["found"] += 1
        counts["open"] += bool(r["active"])
        counts[group] += 1
        if group == "held":
            held[kind] += 1
        if how := jobs.how(r["id"]):
            counts[how] += 1
    return {"counts": counts, "held": [{"kind": k, "title": KINDS[k][0], "count": n} for k, n in held.items()],
            "questions": sum(not _essays_only(q, jobs.places) for q in approvals.pending()),
            "recent": [{"at": a["at"], "job": jobs.job(jobs.by_id[a["job_id"]]), "mode": a["mode"], "status": a["status"],
                        "reason": _clean(a["reason"])} for a in recent if a["job_id"] in jobs.by_id],
            "run": _run_settings(), "last_fetch": (fetched[0][0] if fetched else "") or ""}


def jobs(group: str = "", system: str = "", q: str = "", page: int = 1, sort: str = "newest") -> dict:
    if group not in ("", *GROUPS):
        raise ValueError("unknown group")
    if sort not in ("newest", "fit"):
        raise ValueError("sort must be newest or fit")
    try:
        page = int(page)
    except (TypeError, ValueError):
        raise ValueError("page must be a number") from None
    if page < 1:
        raise ValueError("page must be 1 or more")
    with _db() as conn:
        all_jobs = _Jobs(conn)
    needle = str(q or "").strip().casefold()
    match = [r for r in all_jobs.rows if (not system or r["ats"] == system)
             and (not needle or any(needle in s.casefold() for s in (r["company"], r["title"], *_locations(r))))]
    counts = {**dict.fromkeys(GROUPS, 0), "all": len(match)}  # per tab, for the same search
    for r in match:
        counts[all_jobs.places[r["id"]][0]] += 1
    found = [r for r in match if not group or all_jobs.places[r["id"]][0] == group]
    if sort == "fit":
        found.sort(key=lambda r: -1 if r["fit"] is None else r["fit"], reverse=True)  # stable: newest first within a score
    pages = max(1, -(-len(found) // PAGE))
    return {"total": len(found), "page": page, "pages": pages, "groups": counts, "systems": sorted({r["ats"] for r in all_jobs.rows}),
            "jobs": [all_jobs.job(r) for r in found[(page - 1) * PAGE:page * PAGE]]}


def job(id: str) -> dict:
    with _db() as conn:
        all_jobs = _Jobs(conn)
        attempts = _query(conn, "SELECT * FROM attempts WHERE job_id = ? ORDER BY id DESC", (str(id),))
    if id not in all_jobs.by_id:
        raise LookupError("no such job")
    return {"job": all_jobs.job(all_jobs.by_id[id]),
            "attempts": [{"id": a["id"], "at": a["at"], "mode": a["mode"], "status": a["status"],
                          "reason": _clean(a["reason"]), "answers": _answers(a),
                          "screenshots": len(_list(a["screenshots"])), "final_url": a["final_url"] or ""} for a in attempts],
            "questions": [q for q in _questions() if any(j["job_id"] == id for j in q["jobs"])]}


def _list(text: str | None) -> list:
    try:
        value = json.loads(text or "[]")
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _answers(attempt) -> list[dict]:
    def text(value) -> str:
        return ", ".join(map(str, value)) if isinstance(value, list) else "" if value is None else str(value)
    return [{k: text(a.get(k)) for k in ("label", "value", "basis", "error")}
            for a in _list(attempt["answers"]) if isinstance(a, dict)]


def held() -> dict:
    with _db() as conn:
        all_jobs = _Jobs(conn)
    return {"groups": [{"kind": kind, "title": title, "explain": explain,
                        "jobs": [all_jobs.job(r) for r in all_jobs.held(kind)]}
                       for kind, (title, explain, _) in KINDS.items()]}


def submissions() -> dict:
    with _db() as conn:
        all_jobs = _Jobs(conn)
        sent = {a["job_id"]: a for a in _query(
            conn, "SELECT id, job_id, at FROM attempts WHERE status = 'submitted' ORDER BY id")}
    by_hand_at = {canonical_key(r["url"]): r.get("applied_at") or "" for r in history.read_rows(config.APPLICATIONS_CSV)
                  if r.get("url") and (r.get("status") or "").strip() == history.SUBMITTED}
    out = {"automatic": [], "by_hand": [], "unclear": []}
    for r in all_jobs.rows:
        jid, (group, kind) = r["id"], all_jobs.places[r["id"]]
        if group == "submitted":
            how = all_jobs.how(jid)
            attempt = all_jobs.auto.get(jid) if how == "automatic" else sent.get(jid)
            at = attempt["at"] if attempt else by_hand_at.get(canonical_key(r["url"]), "")
        elif kind == "check_inbox":
            how, attempt = "unclear", all_jobs.latest.get(jid)
            at = attempt["at"] if attempt else ""
        else:
            continue
        out[how].append({"job": all_jobs.job(r), "at": at, "attempt_id": attempt["id"] if attempt else None})
    for items in out.values():
        items.sort(key=lambda i: i["at"].replace(" ", "T"), reverse=True)
    return out


# ---- the run and its problems ----------------------------------------------------------------------------------------
def last_run() -> dict:
    """The last run through the queue. "interrupted": it still says running, but nothing holds the browser."""
    out = {"state": "never", "mode": "", "started": "", "ended": "", "target": None, "finished": 0, "unfinished": 0, "counted": 0}
    with _db() as conn:
        try:
            found = _query(conn, "SELECT * FROM runs ORDER BY id DESC LIMIT 1")
            begun = _query(conn, "SELECT finished, counted FROM run_jobs WHERE run_id = ?", (found[0]["id"],)) if found else []
        except sqlite3.OperationalError as e:
            if "no such table" not in str(e):  # an older database
                raise
            found = []
    if not found:
        return out
    run = found[0]
    state = run["state"]
    if state == "running" and not pipeline.apply_running():
        state = "interrupted"
    target = run["target"]  # sys.maxsize: no limit
    done = sum(bool(j["finished"]) for j in begun)
    return {"state": state, "mode": run["mode"], "started": run["started"], "ended": run["ended"] or "",
            "target": None if target >= min(sys.maxsize, 1_000_001) else target,
            "finished": done, "unfinished": len(begun) - done, "counted": sum(bool(j["counted"]) for j in begun)}


def problems() -> list[dict]:
    """Every problem report, newest first, without its details."""
    out = []
    for r in saved_problems.listing():
        job = r.get("job") or {}
        out.append({**{k: r.get(k) or "" for k in ("id", "at", "mode", "result", "doing")}, "reason": _clean(r.get("reason")),
                    "times": r["times"], "job": {k: job.get(k) or "" for k in ("id", "company", "title", "system")}})
    return out


def problem(id: str) -> dict:
    found = saved_problems.read(str(id))
    return {"report": found, "text": saved_problems.as_text(found)}


# ---- questions and marks ---------------------------------------------------------------------------------------------
def _page_value(entry: dict, value):
    """A stored or saved value as the page sends it back; "" when it doesn't fit the question."""
    if value in (None, "", []):
        return ""
    if entry["kind"] == "checkbox" and entry["options"] and isinstance(value, str):
        value = [value]
    try:
        value = approvals._checked(entry, value)
    except (ValueError, TypeError):
        return ""
    return ("yes" if value else "no") if isinstance(value, bool) else value


def _questions() -> list[dict]:
    waiting = approvals.pending()
    try:
        profile = config.profile() if waiting else None
    except SystemExit:  # setup isn't finished: no saved answers to offer
        profile = None
    out = []
    for e in waiting:
        is_legal = bool(legal.categories(e["label"], e["options"])) or legal.HOLD(e["label"], e["options"])
        suggestion = "" if is_legal else _page_value(e, e["value"])
        source = e["source"]
        if suggestion == "" and profile is not None:
            suggestion, source = _page_value(e, dashboard.saved_answer(e, profile)), "setup answers"
        out.append({"id": e["id"], "company": e["company"], "label": e["label"], "kind": e["kind"], "options": e["options"],
                    "jobs": [{"job_id": j["job_id"], "title": j["title"]} for j in e["jobs"]],
                    "scopes": list(approvals._scopes(e)), "suggestion": suggestion,
                    "source": source if suggestion != "" else "none", "legal": is_legal})
    return out


def _essay_questions(*why: str | None) -> list[str]:
    """The questions runner.py put at the end of an essay reason."""
    for reason in why:
        if reasons.has(reason, *ESSAYS):
            parts = reason.split(": ", 2 if reason.startswith("screening rule: ") else 1)[-1]
            _, found, listed = parts.partition(": ")
            return [q.strip() for q in (listed if found else parts).split("; ") if q.strip()]
    return []


def _essays_only(question: dict, places: dict) -> bool:
    """Asked only for jobs that wait for an essay: it stays on their own pages, since answering it wouldn't get them sent."""
    groups = [places.get(j["job_id"], ("", ""))[0] for j in question["jobs"]]
    return bool(groups) and set(groups) == {"essay"}


def questions() -> dict:
    with _db() as conn:
        all_jobs = _Jobs(conn)
    essays = []
    for r in all_jobs.rows:
        last = all_jobs.latest.get(r["id"])
        tried = last["reason"] if last else None
        if all_jobs.places[r["id"]][0] == "essay":
            essays.append({"job": all_jobs.job(r), "questions": _essay_questions(tried, r["reason"])})
    return {"questions": [q for q in _questions() if not _essays_only(q, all_jobs.places)], "essays": essays}


def answer_question(id: str, action: str, value=None, scope: str = "") -> None:
    if action not in ("approve", "skip"):
        raise ValueError("action must be approve or skip")
    if not any(q["id"] == id for q in approvals.pending()):
        raise LookupError("no such pending question")
    if action == "approve":
        approvals.approve(id, value, scope)
        drop_answered()   # one answer can settle the same question in other words
    else:
        approvals.skip(id)


def drop_answered() -> int:
    """Take waiting questions off the list that setup or an earlier answer covers by now. If that fails they simply stay."""
    from ..apply import answers   # loads the browser library, which reading the pages doesn't need
    if not config.DB_PATH.exists() or not approvals.pending():
        return 0
    db = DB(config.DB_PATH)
    try:
        return answers.drop_answered(db)
    except Exception:
        log.exception("The waiting questions could not be checked again")
        return 0
    finally:
        db.close()


def mark(id: str, decision: str) -> None:
    if decision not in ("apply", "next", "skip", "applied"):
        raise ValueError("decision must be apply, next, skip or applied")
    with _db() as conn:
        found = _query(conn, "SELECT stage FROM jobs WHERE id = ?", (str(id),))
    if not found:
        raise LookupError("no such job")
    if found[0]["stage"] == "applied":  # a slip here would hide a real submission, or record it twice
        raise ValueError("this job is already recorded as submitted")
    db = DB(config.DB_PATH)
    try:
        pipeline.mark(db, id, decision, None)
        report.write_shortlist(db, config.settings()["applying"].get("batch_size", 20))
        report.write_manual_list(db)
    finally:
        db.close()


# ---- tests, resumes, progress ----------------------------------------------------------------------------------------
def tests() -> dict:
    with _db() as conn:
        all_jobs = _Jobs(conn)
        runs = _query(conn, "SELECT * FROM attempts WHERE id IN "
                            "(SELECT MAX(id) FROM attempts WHERE mode = 'dry_run' GROUP BY job_id) ORDER BY id DESC")
    dry_runs, totals = [], {}
    for a in runs:
        if a["job_id"] not in all_jobs.by_id:
            continue
        answers = _answers(a)
        dry_runs.append({"attempt_id": a["id"], "job": all_jobs.job(all_jobs.by_id[a["job_id"]]), "at": a["at"],
                         "status": a["status"], "reason": _clean(a["reason"]), "answers": len(answers),
                         "errors": sum(bool(x["error"]) for x in answers), "screenshots": len(_list(a["screenshots"]))})
        totals[a["status"]] = totals.get(a["status"], 0) + 1
    return {"dry_runs": dry_runs, "totals": totals, "code": _code_tests()}


def _code_tests() -> dict:
    """The last result of the code tests, as runs.py saved it."""
    out = {"state": "never", "at": "", "passed": 0, "failed": 0, "seconds": 0, "summary": ""}
    try:
        saved = json.loads((config.DATA_DIR / "ui" / "code-tests.json").read_text(encoding="utf-8"))
        out.update({k: saved[k] for k in out if k in saved})
    except (OSError, ValueError, TypeError):
        pass
    return out


def _resume(key: str, used: dict) -> dict:
    types = config.resume_types()
    tailored = key.startswith("tailored/")
    file = f"materials/{key}.pdf" if tailored else types[key]["file"]
    problem, path = "", None
    try:
        path = resume.source(key)
    except sites.Blocked as e:
        problem = str(e)
    stat = path.stat() if path else None
    try:
        parsed = "ready" if resume.structured(key) else "outdated" if (resume.DIR / f"{key}.yaml").exists() else "missing"
    except Exception:  # a hand-edited YAML that no longer reads; its text stays out of the message
        parsed, problem = "outdated", problem or "The parsed copy of this resume can't be read"
    return {"key": key, "file": file, "exists": (config.ROOT / file).is_file(), "size": stat.st_size if stat else 0,
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds") if stat else "",
            "parsed": parsed, "jobs": used.get(key, 0), "fallback": not tailored and "titles" not in types[key],
            "problem": problem}


def resumes() -> dict:
    with _db() as conn:
        all_jobs = _Jobs(conn)
    keys = resume.keys()
    used: dict[str, int] = {}
    for r in all_jobs.rows:
        if all_jobs.places[r["id"]][0] in ("ready", "held", "essay"):
            key = f"tailored/{r['id']}" if f"tailored/{r['id']}" in keys else r["resume"]
            used[key] = used.get(key, 0) + 1
    out = {"types": [], "tailored": []}
    for key in keys:
        if key.startswith("tailored/"):
            row = all_jobs.by_id.get(key.partition("/")[2])
            out["tailored"].append({**_resume(key, used), "job": all_jobs.job(row) if row else None})
        else:
            out["types"].append(_resume(key, used))
    return out


def resume_file(key: str) -> Path:
    if key not in resume.keys():
        raise LookupError("no such resume")
    try:
        return resume.source(key)
    except sites.Blocked:
        raise LookupError("that resume file can't be opened") from None


def screenshot_file(attempt, n) -> Path:
    try:
        attempt, n = int(attempt), int(n)
    except (TypeError, ValueError):
        raise ValueError("attempt and n must be numbers") from None
    if not (0 < attempt < 2**63 and n >= 0):
        raise LookupError("no such screenshot")
    with _db() as conn:
        rows = _query(conn, "SELECT screenshots FROM attempts WHERE id = ?", (attempt,))
    shots = _list(rows[0]["screenshots"]) if rows else []
    if n >= len(shots):
        raise LookupError("no such screenshot")
    try:  # resolved before it is checked, so a link can't lead out of the folder
        path = Path(str(shots[n])).resolve()
        ok = path.is_relative_to((config.DATA_DIR / "screenshots").resolve()) and path.suffix == ".png" and path.is_file()
    except (OSError, RuntimeError, ValueError):
        ok = False
    if not ok:
        raise LookupError("no such screenshot")
    return path


def _plain(text: str) -> str:
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\*\*|__|`", "", text).strip()


def _section(text: str, heading: str) -> str:
    """The text under a Markdown heading, up to the next heading."""
    found = re.search(rf"(?m)^#{{2,3}} {re.escape(heading)}[^\n]*\n(.*?)(?=^#{{1,3}} |\Z)", text, re.S)
    return found.group(1) if found else ""


def _table(text: str) -> list[list[str]]:
    """The rows of a Markdown table, without the heading and ruler."""
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]
    return rows[2:]


def progress() -> dict:
    out = {"available": False, "phases": [], "requirements": {"done": 0, "total": 0}, "todo": [], "recent": []}
    folder = config.ROOT.parent / ".planning"
    try:
        roadmap, needs, state = ((folder / f"{name}.md").read_text(encoding="utf-8")
                                 for name in ("ROADMAP", "REQUIREMENTS", "STATE"))
    except (OSError, ValueError):
        return out
    goals = {m[1]: _plain(m[2]) for m in re.finditer(
        r"(?ms)^### Phase ([\d.]+):[^\n]*\n(?:(?!^###).)*?^\*\*Goal\*\*:\s*([^\n]+)", roadmap)}
    for row in _table(_section(roadmap, "Progress")):
        if len(row) > 2 and (m := re.match(r"([\d.]*\d)\.\s+(.*)", row[0])):
            out["phases"].append({"number": m[1], "name": _plain(m[2]), "goal": goals.get(m[1], ""), "status": row[2]})
    boxes = re.findall(r"(?m)^- \[([ xX])\]", _section_all(needs, "v1 Requirements"))
    out["requirements"] = {"done": sum(b != " " for b in boxes), "total": len(boxes)}
    out["todo"] = [_plain(m) for m in re.findall(r"(?m)^(?:\d+\.|-) +(.+)$", _section(state, "Pending Todos"))]
    done = [{"description": _plain(r[1]), "date": r[2]} for r in _table(_section(state, "Quick Tasks Completed")) if len(r) > 2]
    done.reverse()  # the table grows downwards
    out["recent"] = sorted(done, key=lambda r: r["date"], reverse=True)[:10]
    out["available"] = True
    return out


def _section_all(text: str, heading: str) -> str:
    """The text under a second-level heading, its subheadings included."""
    found = re.search(rf"(?m)^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", text, re.S)
    return found.group(1) if found else ""
