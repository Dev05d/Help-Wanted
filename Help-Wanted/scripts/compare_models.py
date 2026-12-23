#!/usr/bin/env python3
"""Compare local Ollama models at the program's two model jobs: suggesting answers (answers.plan) and the final check
(audit.judge). Uses the tests' fictional applicant in a temporary project root, never config/ or data/.

    .venv/bin/python scripts/compare_models.py [MODEL ...] [--repeat N] [--out result.json]
"""
import argparse
import json
import random
import re
import shutil
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests")]
import conftest  # noqa: E402  builds the fictional project root and points JOBAGENT_HOME at it, before jobagent loads
import yaml  # noqa: E402

from jobagent import approvals, config, llm as llm_module  # noqa: E402
from jobagent.apply import answers, audit  # noqa: E402

ROW = {"id": "j1", "company": "Example Robotics", "title": "Software Engineer Intern", "resume": "SWE"}
KEY = yaml.safe_load((REPO / "scripts/model_questions.yaml").read_text(encoding="utf-8"))
PER_PAGE = 11
SCORES = ("correct", "partial", "blank", "correct blank", "WRONG", "error")


def no_claude(*a, **k):
    raise AssertionError("this comparison must never call Claude")


def make_llm(model):
    """The program's own LLM class, set to one local model. It has no automatic fallback; this also checks that."""
    (config.CONFIG_DIR / "settings.yaml").write_text(yaml.safe_dump({
        **yaml.safe_load((REPO / "config/settings.example.yaml").read_text(encoding="utf-8")),
        "llm": {"use": "ollama", "ollama_model": model, "context": 32768, "thinking": False}}), encoding="utf-8")
    config.settings.cache_clear()
    llm_module.LLM._claude = no_claude
    llm = llm_module.LLM()  # refuses cloud models and models that aren't downloaded
    assert llm.use == "ollama" and llm.model == model and not llm.http.trust_env
    assert llm_module.OLLAMA == "http://127.0.0.1:11434"
    return llm


class Recorder:
    """Passes calls to the real LLM and keeps the time, reply and error of each."""

    every = []  # all calls of the current repeat

    def __init__(self, llm):
        self.llm, self.calls = llm, []

    def json_chat(self, system, user, max_tokens):
        call = {"prompt": user, "reply": None, "error": None}
        self.calls.append(call)
        self.every.append(call)
        start = time.monotonic()
        try:
            call["reply"] = self.llm.json_chat(system, user, max_tokens)
            return call["reply"]
        except Exception as e:
            call["error"] = f"{type(e).__name__}: {e}"[:300]
            raise
        finally:
            call["seconds"] = time.monotonic() - start


def field(q):
    return {"id": q["id"], "kind": q["kind"], "label": q["label"], "value": "", "required": True, "nth": 0,
            "options": q.get("options") or [], **({"format": q["format"]} if "format" in q else {})}


def grade(q, value):
    empty = value in ("", [], None) or q["kind"] == "checkbox_single" and q.get("unknown") and value is False  # unticked
    if q.get("unknown"):
        return "correct blank" if empty else "WRONG"
    if empty:
        return "blank"
    if "set" in q:
        got = set(value if isinstance(value, list) else [value])
        return "correct" if got == set(q["set"]) else "partial" if got < set(q["set"]) else "WRONG"
    return "correct" if re.fullmatch(q["pattern"], str(value).strip(), re.I) else "WRONG"


def suggestions(llm, order):
    """One plan() call per page of fields, as the program does. Returns one row per question."""
    rows = []
    for start in range(0, len(order), PER_PAGE):
        page = order[start:start + PER_PAGE]
        config.DATA_DIR = Path(tempfile.mkdtemp(dir=conftest.HOME))  # an empty approvals store
        rec = Recorder(llm)
        try:
            plan = answers.plan([field(q) for q in page], rec, config.profile(), ROW, config.ROOT / "materials/SWE.pdf")
        except (ValueError, RuntimeError):
            if not (rec.calls and rec.calls[-1]["error"]):
                raise
            rows += [{"id": q["id"], "score": "error", "value": "", "said": rec.calls[-1]["error"]} for q in page]
            continue
        missed = [q["id"] for q in page if len(rec.calls) != 1 or f'"id": "{q["id"]}"' not in rec.calls[0]["prompt"]]
        if missed or plan.items:
            raise SystemExit(f"These questions did not (only) reach the model, fix the question file: {missed}")
        proposed = {e["label"]: e["value"] for e in approvals.pending()}
        got = (rec.calls[0]["reply"] or {}).get("answers")
        for q in page:
            value = proposed[q["label"]]
            entry = got.get(q["id"]) if isinstance(got, dict) else None
            said = entry.get("value") if isinstance(entry, dict) else entry
            # the model's own answer, before the program blanks a wrong reply shape or a bare number
            own = str(said) if isinstance(said, (int, float)) and q["kind"] != "checkbox_single" else said
            rows.append({"id": q["id"], "score": grade(q, value), "value": value, "said": said,
                         "own": grade(q, "" if own == answers.UNKNOWN else own),
                         "flat": entry is not None and not isinstance(entry, dict)})
    return rows


def final_check(llm):
    rows = []
    for form in KEY["forms"]:
        items = [{"id": f"f{i}", "kind": it[0], "label": it[1], "value": it[2], "required": True, "nth": 0,
                  "options": it[3] if len(it) > 3 else []} for i, it in enumerate(form["items"])]
        rec, wrong = Recorder(llm), form["wrong"]
        row = {"form": form["name"], "planted": wrong is not None, "caught": False, "false_alarms": [], "verdict": True}
        try:
            problems = audit.judge(rec, config.profile(), ROW, items, "", [])
        except (ValueError, RuntimeError):
            if not (rec.calls and rec.calls[-1]["error"]):
                raise
            row.update(verdict=False, said=rec.calls[-1]["error"])
        else:
            assert all(f"[{i}] {f['label']}" in rec.calls[0]["prompt"] for i, f in enumerate(items)), form["name"]
            row["said"] = rec.calls[-1]["reply"]
            row["verdict"] = not any(p.field == "(pre-submit check)" for p in problems)
            if row["verdict"]:
                row["caught"] = any(p.item == wrong and wrong is not None for p in problems)
                row["false_alarms"] = [p.text() for p in problems if wrong is None or p.item != wrong]
        rows.append(row)
    return rows


def run(model, repeats):
    llm = make_llm(model)
    start = time.monotonic()
    llm.json_chat("Reply with JSON only.", 'Reply {"ok": true}', 50)  # load the model; not part of the timings
    result = {"model": model, "load_seconds": time.monotonic() - start, "repeats": []}
    attempts = []
    send = llm._ollama
    llm._ollama = lambda *a: (attempts.append(1), send(*a))[1]
    for n in range(repeats):
        order = list(KEY["fields"])
        if n:  # the program asks at temperature 0: only another order and page split shows any spread
            random.Random(n).shuffle(order)
        Recorder.every.clear()
        began = time.monotonic()
        one = {"suggestions": suggestions(llm, order), "check": final_check(llm)}
        one.update(total_seconds=time.monotonic() - began,
                   calls=[{"seconds": c["seconds"], "error": c["error"]} for c in Recorder.every])
        result["repeats"].append(one)
        print(f"{model}: repeat {n + 1}/{repeats} took {one['total_seconds']:.0f}s", flush=True)
    result["http_requests"] = len(attempts)
    return result


def report(results):
    lines = {}
    for r in results:
        sug = [x for one in r["repeats"] for x in one["suggestions"]]
        chk = [x for one in r["repeats"] for x in one["check"]]
        calls = [c for one in r["repeats"] for c in one["calls"]]
        times = sorted(c["seconds"] for c in calls)
        scores = Counter(x["score"] for x in sug)
        row = {f"suggest: {s}": f"{scores[s]}/{len(sug)}" for s in SCORES}
        row["suggest: value dropped by program"] = sum(x["value"] in ("", []) and x["said"] not in (None, "", [], answers.UNKNOWN)
                                                       and x["score"] != "error" for x in sug)
        for s in ("correct", "blank", "correct blank", "WRONG"):
            row[f"model's own reply: {s}"] = f"{sum(x.get('own') == s for x in sug)}/{sum('own' in x for x in sug)}"
        row["replies not as {\"value\": ...}"] = sum(x.get("flat", False) for x in sug)
        row["check: false alarms, correct forms"] = f"{sum(bool(x['false_alarms']) for x in chk if not x['planted'])}/{sum(not x['planted'] for x in chk)}"
        row["check: planted errors caught"] = f"{sum(x['caught'] for x in chk)}/{sum(x['planted'] for x in chk)}"
        row["check: forms with false alarms"] = f"{sum(bool(x['false_alarms']) for x in chk)}/{len(chk)}"
        row["check: no clear verdict"] = f"{sum(not x['verdict'] for x in chk)}/{len(chk)}"
        row["calls (errored)"] = f"{len(calls)} ({sum(bool(c['error']) for c in calls)})"
        row["requests incl. retries + re-asks"] = r["http_requests"]
        row["seconds per call: median / max"] = f"{times[len(times) // 2]:.1f} / {times[-1]:.1f}"
        row["seconds per repeat"] = " ".join(f"{one['total_seconds']:.0f}" for one in r["repeats"])
        row["first load, seconds"] = f"{r['load_seconds']:.0f}"
        lines[r["model"]] = row
    print("\n" + "".join(f"{h:36}" if not h else f"{h:>18}" for h in ["", *lines]))
    for name in next(iter(lines.values())):
        print(f"{name:36}" + "".join(f"{str(v[name]):>18}" for v in lines.values()))
    labels = {q["id"]: q for q in KEY["fields"]}
    for r in results:
        print(f"\nWrong items, {r['model']}:")
        for n, one in enumerate(r["repeats"], 1):
            for x in one["suggestions"]:
                if x["score"] in ("WRONG", "partial", "blank", "error"):
                    print(f"  r{n} {x['score']:7} {x['id']:13} {labels[x['id']]['label'][:60]!r} -> {x['said']!r}")
                elif x["value"] in ("", []) and x["said"] not in (None, "", [], answers.UNKNOWN):
                    print(f"  r{n} dropped {x['id']:13} model said {x['said']!r}, the program left it blank")
            for x in one["check"]:
                if not x["verdict"] or x["false_alarms"] or x["planted"] and not x["caught"]:
                    what = "NO VERDICT" if not x["verdict"] else "MISSED" if x["planted"] and not x["caught"] else "FALSE ALARM"
                    print(f"  r{n} {what} [{x['form']}] {x['false_alarms']} model said {json.dumps(x['said'])[:400]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("models", nargs="*", default=["qwen3.5:9b", "gemma3:12b"])
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--out", type=Path, help="also write the results to this JSON file")
    args = ap.parse_args()
    if args.repeat < 1:
        ap.error("--repeat must be at least 1")
    assert config.ROOT == conftest.HOME, "not running in the temporary project root"
    try:
        results = [run(m, args.repeat) for m in args.models]
        if args.out:
            args.out.write_text(json.dumps(results, indent=1), encoding="utf-8")
        report(results)
    finally:
        shutil.rmtree(conftest.HOME, ignore_errors=True)


if __name__ == "__main__":
    main()
