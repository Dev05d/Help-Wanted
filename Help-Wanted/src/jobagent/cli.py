"""jobagent command line.

  jobagent init                copy the example config into place (config/*.yaml, .env, credentials.txt)
  jobagent check [--llm] [--mail]   what is set up and what is still missing (optionally call the LLM / log in to Gmail)
  jobagent daily [--submit] [--resume]   fetch + screen + apply (dry run) + daily_reports/YYYY-MM-DD.md; --resume goes
                               on with the last run where it stopped. Usually started with the button in `jobagent ui`
  jobagent problems [ID]       what went wrong in applications that couldn't be finished; with an ID, the whole report
  jobagent run [--apply [--submit]]   fetch + screen + shortlist (+ apply) + run log
  jobagent fetch               pull both lists and apply hard rules
  jobagent resume parse|show   parse each resume once into config/resumes/<KIND>.yaml (used to fill experience fields);
                               --id JOB parses materials/tailored/<JOB>.pdf
  jobagent ui                  open the front end in your browser: see everything, answer questions, change passwords
  jobagent review              answer new questions waiting for your approval
  jobagent inbox [done ID]     scan Gmail for assessments / interviews / tasks; list what's open, or mark one done
  jobagent brief               today's briefing: applications counted from confirmation emails + open tasks
  jobagent screen [--limit N]  read JDs and let the LLM screen pending jobs
  jobagent apply [--submit]    fill applications for eligible jobs (dry run; really submits only with --submit AND
                               applying.mode: submit)
  jobagent shortlist           rewrite today's shortlist file
  jobagent handover --id ID    fill one form in a visible window; you check it and click Submit
  jobagent stats               counts per stage
  jobagent show ID             everything stored about one job
  jobagent mark ID apply|next|skip|applied   decide a job by hand (next = first in the next run)
"""
from __future__ import annotations

import argparse
import json
import logging
import re

from pathlib import Path

from . import classifier_log, config, pipeline, report, sites
from .db import DB

DRY_RUN_NOTICE = ("Dry run: Submit is never clicked, but each employer's page is opened and your answers are typed there. "
                  "Nothing leaves this computer, so your resume is chosen but not uploaded: the page may show it as missing.")


def submit_mode(args) -> str:
    """Real submission needs two keys, --submit and applying.mode: submit (finding A5): neither alone is enough."""
    setting = config.settings()["applying"].get("mode", "dry_run")
    if setting not in ("dry_run", "submit"):
        raise SystemExit(f"settings.yaml: applying.mode must be dry_run or submit, not {setting!r}")
    if not args.submit:
        return "dry_run"
    if setting != "submit":
        raise SystemExit("Not submitting: --submit also needs `applying.mode: submit` in config/settings.yaml. "
                         "Set that first.")
    return "submit"


def _announce(mode: str, limit: int | None) -> None:
    up_to = "every ready job" if limit is None else f"up to {limit} application(s)"
    print(f"REAL submission: this run clicks Submit, for {up_to}." if mode == "submit"
          else DRY_RUN_NOTICE, flush=True)


def _hand_over(db: DB, ids: list[str]) -> None:
    """Real applications, sent by the applicant: everything that can be wrong is checked before a window opens."""
    from .apply import browser, runner
    for i in ids:
        row = db.get(i)
        if row is None:
            raise SystemExit(f"Job not found: {i}")
        if row["ats"] not in ("greenhouse", "ashby"):
            raise SystemExit(f"{row['company']}: handing over works on Greenhouse and Ashby only")
    if not browser.chrome_installed():
        raise SystemExit("Google Chrome isn't installed, and a visible window needs it. Nothing was opened.")
    print("These are REAL applications. The program fills each form in a Chrome window and never clicks Submit.\n"
          "Wait until it says the form is ready, check every answer, then click Submit yourself, or close the tab to leave it.\n"
          "Ashby saves answers on its site while they are typed, even if you don't submit.", flush=True)
    results = runner.run_apply(db, runner.HAND_OVER, ids=ids, headless=False, workers=1)
    review = runner.write_review(results, runner.HAND_OVER)
    report.write_manual_list(db)
    report.append_run_log(None, None, None, db, results, runner.HAND_OVER, review)
    print(f"\nApplication record: {review}")


def _count(text: str, least: int = 0) -> int:
    n = int(text)
    if n < least:
        raise argparse.ArgumentTypeError(f"must be {least} or more, not {n}")
    return n


def _workers(text: str) -> int:
    return _count(text, 1)


def _resume(args) -> None:
    """`resume parse|show`: the kinds come from the config when the command runs, so --help works without one."""
    from . import resume
    from .llm import LLM
    if args.job:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", args.job):
            raise SystemExit(f"Not a job ID: {args.job!r}")
        if not (config.ROOT / "materials" / "tailored" / f"{args.job}.pdf").is_file():
            raise SystemExit(f"Missing materials/tailored/{args.job}.pdf")
        keys = [f"tailored/{args.job}"]
    elif args.kind:
        if args.kind not in (types := config.resume_types()):
            raise SystemExit(f"Unknown resume kind {args.kind!r}; the configured ones are: {', '.join(types)}")
        keys = [args.kind]
    else:
        keys = list(resume.keys())
    if args.action == "parse":
        problems = []
        for k in keys:  # every file first, so one message names them all
            try:
                resume.source(k)
            except sites.Blocked as e:
                problems.append(f"{k}: {e}")
        if problems:
            have = ", ".join(sorted(p.name for p in (config.ROOT / "materials").glob("*.pdf"))) or "none"
            raise SystemExit("\n".join(problems) + f"\nPDFs in materials/ now: {have}\nRename the file, or put its name "
                             "under `resumes:` in config/settings.yaml. Nothing was parsed.")
        llm = LLM(private=False)  # the resume text only
        failed = []
        for k in keys:
            try:
                print(f"{k}: saved {resume.parse(k, llm)}", flush=True)
            except ValueError as e:
                failed.append(f"{k}: {e}")
        if failed:
            raise SystemExit("\n".join(failed))
    for k in keys:
        path = resume.DIR / f"{k}.yaml"
        state = "ready" if resume.structured(k) else ("outdated: the resume file changed" if path.exists() else "not parsed yet")
        print(f"\n===== {k} ({state}) =====")
        if path.exists():
            print(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="jobagent", description="Internship application agent")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ui = sub.add_parser("ui", help="open the front end: jobs, questions, resumes, tests, progress and settings, on this computer only")
    ui.add_argument("--port", type=_count, default=8765)
    ui.add_argument("--no-browser", action="store_true", help="only print the address")
    sub.add_parser("init", help="create config/*.yaml, .env and credentials.txt from the examples")
    st = sub.add_parser("setup", help="answer the setup questions in the terminal; stop and continue at any time")
    st.add_argument("--workday", action="store_true", help="only set the one email and password used for Workday sites")
    chk = sub.add_parser("check", help="show what is configured and what is missing")
    chk.add_argument("--llm", action="store_true", help="also send one request to the LLM")
    chk.add_argument("--mail", action="store_true", help="also log in to Gmail over IMAP")
    run = sub.add_parser("run", help="fetch + screen + shortlist (+ apply) + run log")
    run.add_argument("--limit", type=_count, help="max JDs to screen this run")
    run.add_argument("--apply", action="store_true", help="also fill applications (a dry run unless --submit)")
    run.add_argument("--submit", action="store_true", help="with --apply: really submit (needs applying.mode: submit too)")
    daily = sub.add_parser("daily", help="fetch + screen + fill applications (dry run) + write today's report")
    daily.add_argument("--max", type=_count, help="most submissions today (default daily.max_submissions; no limit when that is empty)")
    daily.add_argument("--workers", type=_workers, help="parallel browsers (default daily.workers)")
    mode = daily.add_mutually_exclusive_group()
    mode.add_argument("--submit", action="store_true", help="really submit (needs applying.mode: submit too)")
    mode.add_argument("--dry-run", action="store_true", help="fill but never submit (the default)")
    daily.add_argument("--resume", action="store_true", help="go on with the last run where it stopped, instead of starting over")
    window = daily.add_mutually_exclusive_group()
    window.add_argument("--headed", action="store_true", help="show the browser window")
    window.add_argument("--hidden", action="store_true", help="hide it (default: applying.headless)")
    prob = sub.add_parser("problems", help="reports of applications that couldn't be finished")
    prob.add_argument("id", nargs="?")
    sub.add_parser("fetch", help="pull job lists and apply hard rules")
    ib = sub.add_parser("inbox", help="recruiting emails that need you (assessments, interviews, tasks)")
    ib.add_argument("action", nargs="?", default="scan", choices=["scan", "done", "list"])
    ib.add_argument("item", nargs="?", type=int, help="item ID for 'done'")
    ib.add_argument("--days", type=int, default=30, help="first scan: how many days back")
    ib.add_argument("--since", help="read mail from this date (YYYY-MM-DD), e.g. to backfill the cumulative stats")
    sub.add_parser("brief", help="scan the inbox and print today's briefing (also daily_reports/<day>-brief.md)")
    rs = sub.add_parser("resume", help="structured resumes used to fill experience / education / skills")
    rs.add_argument("action", choices=["parse", "show"])
    which = rs.add_mutually_exclusive_group()
    which.add_argument("--kind", help="only this resume type from the config (default: all)")
    which.add_argument("--id", dest="job", help="the tailored resume of this job ID (materials/tailored/<ID>.pdf)")
    sub.add_parser("review", help="answer new questions waiting for your approval")
    dash = sub.add_parser("dashboard", help="save the answers you gave on the dashboard page")
    dash.add_argument("--export", type=Path, metavar="FILE", help="write the waiting questions for the page, without private answers")
    scr = sub.add_parser("screen", help="LLM-screen pending jobs")
    scr.add_argument("--limit", type=_count)
    scr.add_argument("--id", action="append", dest="ids", help="only this job ID (repeatable)")
    app = sub.add_parser("apply", help="fill applications for eligible jobs")
    mode = app.add_mutually_exclusive_group()
    mode.add_argument("--submit", action="store_true", help="really submit (needs applying.mode: submit too)")
    mode.add_argument("--dry-run", action="store_true", help="fill but never submit (the default)")
    app.add_argument("--target", type=_count, help="stop after this many submissions (default applying.batch_size)")
    app.add_argument("--workers", type=_workers, help="parallel browsers (default applying.workers)")
    app.add_argument("--id", action="append", dest="ids", help="only this job ID (repeatable)")
    app.add_argument("--headed", action="store_true", help="show the browser window")
    app.add_argument("--allow-accounts", action="store_true", help="dry run may sign in / sign up on Workday")
    hand = sub.add_parser("handover", help="fill a form in a visible window; you check it and click Submit")
    hand.add_argument("--id", action="append", dest="ids", required=True, help="the job ID (repeatable; one form at a time)")
    sub.add_parser("shortlist", help="rewrite today's shortlist")
    sub.add_parser("stats", help="job counts per stage")
    show = sub.add_parser("show", help="show one job")
    show.add_argument("id")
    mk = sub.add_parser("mark", help="manually decide a job")
    mk.add_argument("id")
    mk.add_argument("decision", choices=["apply", "next", "skip", "applied"],
                    help="apply = queue it again; next = queue it first for the next run; skip = never apply; "
                         "applied = you applied by hand")
    mk.add_argument("--reason")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("urllib3",):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if args.cmd == "setup":
        from . import interview
        return interview.run(args.workday)
    if args.cmd in ("init", "check"):
        from . import onboard
        if args.cmd == "init":
            return onboard.init()
        raise SystemExit(0 if onboard.check(args.llm, args.mail) else 1)
    if args.cmd == "review":
        from . import approvals
        return approvals.review()
    if args.cmd == "dashboard":
        from . import dashboard
        if args.export:
            args.export.write_text(json.dumps(dashboard.export(), ensure_ascii=False, indent=1), encoding="utf-8")
            return
        if not (answers := config.DATA_DIR / "dashboard-answers.json").is_file():
            raise SystemExit("No answers from the dashboard yet.")
        dashboard.take(answers)
        return
    if args.cmd == "problems":
        from . import problems
        if args.id:
            try:
                return print(problems.as_text(problems.read(args.id)))
            except LookupError:
                raise SystemExit(f"No such report: {args.id}") from None
        found = problems.listing()
        for r in found:
            print(f"{r['id']}  {r['result']:<11} {r['job']['company']} — {r['job']['title'][:50]}: {r['reason'][:110]}"
                  + (f"  (seen {r['times']} times)" if r["times"] > 1 else ""))
        return print(f"{len(found)} report(s)." + (" Read one with `jobagent problems ID`." if found else ""))
    if args.cmd == "resume":
        return _resume(args)
    if args.cmd == "ui":
        from .ui import server
        return server.serve(args.port, open_browser=not args.no_browser)

    mode = "dry_run"
    if args.cmd == "run" and args.submit and not args.apply:
        ap.error("--submit needs --apply")
    if args.cmd in ("apply", "daily") or (args.cmd == "run" and args.apply):
        mode = submit_mode(args)  # before anything is fetched or opened

    from . import inbox
    db = DB(config.DB_PATH)
    cap = config.settings()["applying"].get("batch_size", 20)
    try:
        inbox.forget_after_submit(db)  # left over from a run that was killed
        if args.cmd == "daily":
            from .daily import run_daily
            _announce(mode, args.max if args.max is not None
                      else (config.settings().get("daily") or {}).get("max_submissions"))
            headless = False if args.headed else True if args.hidden else None
            if args.headed:
                from .apply import browser
                if not browser.chrome_installed():
                    raise SystemExit("Google Chrome isn't installed, and a visible window needs it. Nothing was opened.")
            before = db.last_run()
            path = run_daily(db, args.max, args.workers, mode, resume=args.resume, headless=headless)
            print(f"\n===== Daily report: {path} =====\n")
            print(path.read_text(encoding="utf-8"))
            if (last := db.last_run()) is not None and last["state"] == "crashed" and (before is None or tuple(last) != tuple(before)):
                raise SystemExit("The run stopped early because the browser kept failing. It can be continued.")
        elif args.cmd == "run":
            fs = pipeline.fetch(db)
            ss = pipeline.screen_pending(db, args.limit)
            sl = report.write_shortlist(db, cap)
            results, review = None, None
            if args.apply:
                from .apply import runner
                _announce(mode, cap)
                results = runner.run_apply(db, mode)
                review = runner.write_review(results, mode)
                sl = report.write_shortlist(db, cap)
                report.write_manual_list(db)
            log_path = report.append_run_log(fs, ss, sl, db, results, mode, review)
            print(f"\nShortlist: {sl}\nRun log: {log_path}" + (f"\nApplication record: {review}" if review else ""))
            if getattr(results, "ended", "finished") == "crashed":
                raise SystemExit(f"Not finished: {results.why}")
        elif args.cmd == "apply":
            from .apply import runner
            if args.target == 0:  # the runner would read 0 as "use the default"
                print("--target 0: nothing to apply to.")
                return
            _announce(mode, args.target if args.target is not None else len(args.ids) if args.ids else cap)
            watched = mode == "submit" or classifier_log.on()   # an emailed code, or the classifier's test, needs a window the applicant sees
            if watched:
                from .apply import browser
                if not browser.chrome_installed():
                    raise SystemExit("Google Chrome isn't installed, and a real submission or a run for the classifier's test needs a visible window. Nothing was opened.")
            results = runner.run_apply(db, mode, args.target, args.ids, headless=False if args.headed or watched else None,
                                       allow_accounts=args.allow_accounts, workers=args.workers)
            review = runner.write_review(results, mode)
            report.write_shortlist(db, cap)
            manual = report.write_manual_list(db)
            report.append_run_log(None, None, None, db, results, mode, review)
            print(f"\nApplication record: {review}\nTo apply by hand: {manual}")
            if getattr(results, "ended", "finished") == "crashed":
                raise SystemExit(f"Not finished: {results.why}")
        elif args.cmd == "handover":
            _hand_over(db, args.ids)
        elif args.cmd in ("inbox", "brief"):
            from .llm import LLM
            if args.cmd == "inbox" and args.action == "done":
                if args.item is None or not inbox.mark(db, args.item):
                    raise SystemExit("ID not found (run `jobagent inbox list` to see them)")
                print(f"{args.item} → done")
            else:
                if args.cmd == "brief" or args.action == "scan":
                    from datetime import datetime
                    since = getattr(args, "since", None)
                    inbox.scan(db, LLM(), days=getattr(args, "days", 30),
                               since=datetime.fromisoformat(since).astimezone() if since else None)
                if args.cmd == "brief":
                    from datetime import date
                    text = "\n".join([f"# Daily briefing {date.today()}", ""] + inbox.briefing(db)) + "\n"
                    path = config.ROOT / "daily_reports" / f"{date.today()}-brief.md"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text, encoding="utf-8")
                    print(text + f"\n(saved: {path})")
                else:
                    for i in inbox.open_items(db):
                        print(f"[{i['id']}] {inbox.LABEL[i['kind']]} | {i['company']} | {i['summary'] or i['subject']} | "
                              f"due {i['deadline'] or '-'} | {i['link'] or '-'}")
        elif args.cmd == "fetch":
            fs = pipeline.fetch(db)
            print(json.dumps({"per_source": fs.per_source, "new": fs.new, "stages": fs.stages, "errors": fs.errors},
                             ensure_ascii=False, indent=2))
        elif args.cmd == "screen":
            ss = pipeline.screen_pending(db, args.limit, ids=args.ids)
            print(json.dumps({"attempted": ss.attempted, "outcomes": ss.outcomes}, ensure_ascii=False, indent=2))
        elif args.cmd == "shortlist":
            print(report.write_shortlist(db, cap))
        elif args.cmd == "stats":
            for stage, n in sorted(db.stage_counts().items(), key=lambda kv: -kv[1]):
                print(f"{report.STAGE_LABEL.get(stage, stage):10s} {stage:11s} {n}")
        elif args.cmd == "show":
            r = db.get(args.id)
            if r is None:
                raise SystemExit(f"Job not found: {args.id}")
            d = dict(r)
            for k in ("locations", "degrees", "terms", "screen_json"):
                if d.get(k):
                    d[k] = json.loads(d[k])
            print(json.dumps(d, ensure_ascii=False, indent=2))
        elif args.cmd == "mark":
            pipeline.mark(db, args.id, args.decision, args.reason)
            print(f"{args.id} → {args.decision}")
            report.write_shortlist(db, cap)
            report.write_manual_list(db)
    finally:
        try:
            inbox.forget_after_submit(db)  # after the daily report, which still needs them
        finally:
            db.close()


if __name__ == "__main__":
    main()
