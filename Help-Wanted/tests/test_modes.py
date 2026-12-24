"""Command-line safety: submitting needs two keys (A5), zero means zero (A18), a dry run says what it does (A15),
and the inbox is read with the model only when asked (A20). Runner and daily are replaced: no browser, no network."""
from pathlib import Path
from types import SimpleNamespace

import sys
import pytest

from jobagent import cli, config, daily, inbox, llm, pipeline, report
from jobagent.apply import runner

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def calls(monkeypatch, tmp_path):
    """Set calls["mode"] / calls["daily"] to the settings under test; calls["runs"] records what would have run."""
    seen = {"runs": [], "mode": "dry_run", "daily": {}}
    real = config.settings()
    monkeypatch.setattr(config, "settings", lambda: {**real, "daily": seen["daily"],
                                                     "applying": {**real["applying"], "mode": seen["mode"]}})
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "j.db")

    def run_apply(db, mode, target=None, *a, **k):
        seen["runs"].append((mode, target))
        return []
    monkeypatch.setattr(runner, "run_apply", run_apply)
    monkeypatch.setattr(runner, "write_review", lambda results, mode: config.ROOT / "reviews/x.md")
    monkeypatch.setattr(report, "write_shortlist", lambda *a: tmp_path / "s.md")
    monkeypatch.setattr(report, "write_manual_list", lambda *a: tmp_path / "m.md")
    monkeypatch.setattr(report, "append_run_log", lambda *a: tmp_path / "l.md")
    stats = pipeline.ScreenStats()
    monkeypatch.setattr(pipeline, "fetch", lambda db: pipeline.FetchStats())
    monkeypatch.setattr(pipeline, "screen_pending", lambda *a, **k: stats)
    return seen


@pytest.fixture
def daily_calls(calls, monkeypatch):
    calls["daily_modes"] = []

    def run_daily(db, most, workers, mode, resume=False, headless=None):
        calls["daily_modes"].append((most, mode))
        path = config.DB_PATH.parent / "d.md"
        path.write_text("report")
        return path
    monkeypatch.setattr(daily, "run_daily", run_daily)
    return calls


@pytest.mark.parametrize("setting", ["dry_run", "submit"])
def test_without_submit_flag_nothing_is_submitted(daily_calls, setting, capsys):
    daily_calls["mode"] = setting
    cli.main(["apply"])
    cli.main(["run", "--apply"])
    cli.main(["daily"])
    cli.main(["daily", "--dry-run"])
    assert [m for m, _ in daily_calls["runs"]] == ["dry_run", "dry_run"]
    assert [m for _, m in daily_calls["daily_modes"]] == ["dry_run", "dry_run"]
    out = capsys.readouterr().out
    assert out.count(cli.DRY_RUN_NOTICE) == 4 and "REAL" not in out


@pytest.mark.parametrize("argv", [["apply", "--submit"], ["run", "--apply", "--submit"], ["daily", "--submit"]])
def test_submit_flag_needs_the_setting_too(daily_calls, argv):
    with pytest.raises(SystemExit, match="applying.mode: submit"):
        cli.main(argv)
    assert not daily_calls["runs"] and not daily_calls["daily_modes"]


def test_both_keys_submit_and_say_the_limit(daily_calls, capsys):
    daily_calls["mode"] = "submit"
    cli.main(["apply", "--submit", "--target", "3"])
    cli.main(["run", "--apply", "--submit"])
    cli.main(["daily", "--submit", "--max", "2"])
    assert [m for m, _ in daily_calls["runs"]] == ["submit", "submit"]
    assert daily_calls["daily_modes"] == [(2, "submit")]
    out = capsys.readouterr().out
    assert "REAL submission" in out and "up to 3 application" in out and "up to 2 application" in out


def test_unknown_mode_and_bad_flags_are_refused(daily_calls):
    daily_calls["mode"] = "Submit"
    with pytest.raises(SystemExit, match="must be dry_run or submit"):
        cli.main(["apply"])
    daily_calls["mode"] = "submit"
    for argv in (["daily", "--submit", "--dry-run"], ["run", "--submit"], ["apply", "--target", "-1"],
                 ["daily", "--max", "-1"], ["apply", "--workers", "0"]):
        with pytest.raises(SystemExit) as e:
            cli.main(argv)
        assert e.value.code == 2, argv
    assert not daily_calls["runs"] and not daily_calls["daily_modes"]


def test_zero_target_runs_nothing(calls):
    cli.main(["apply", "--target", "0"])
    assert calls["runs"] == []


def test_review_command(monkeypatch):
    import sys
    seen = []
    monkeypatch.setitem(sys.modules, "jobagent.approvals", SimpleNamespace(review=lambda: seen.append(1)))
    import jobagent
    monkeypatch.setattr(jobagent, "approvals", sys.modules["jobagent.approvals"], raising=False)
    cli.main(["review"])
    assert seen == [1]


def test_help_needs_no_config(monkeypatch, capsys):
    monkeypatch.setattr(config, "settings", lambda: pytest.fail("config read"))
    for argv in (["--help"], ["resume", "--help"]):
        with pytest.raises(SystemExit) as e:
            cli.main(argv)
        assert e.value.code == 0


def test_resume_kinds_come_from_the_config(monkeypatch, tmp_path):
    from jobagent import resume
    monkeypatch.setattr(config, "resume_types", lambda: {"Cyber": {}, "Generic": {}}, raising=False)
    monkeypatch.setattr(resume, "keys", lambda: ["Cyber", "Generic", "tailored/abc"], raising=False)
    monkeypatch.setattr(resume, "DIR", tmp_path)
    monkeypatch.setattr(resume, "structured", lambda k: None)
    monkeypatch.setattr(resume, "parse", lambda k, m: seen.append(k))
    monkeypatch.setattr(resume, "source", lambda k: None)
    monkeypatch.setattr(llm, "LLM", lambda private=True: None)
    monkeypatch.setattr(config, "ROOT", tmp_path)
    seen: list[str] = []
    (tmp_path / "materials/tailored").mkdir(parents=True)
    (tmp_path / "materials/tailored/abc.pdf").write_bytes(b"x")
    cli.main(["resume", "parse"])
    cli.main(["resume", "parse", "--kind", "Cyber"])
    cli.main(["resume", "parse", "--id", "abc"])
    assert seen == ["Cyber", "Generic", "tailored/abc", "Cyber", "tailored/abc"]
    for argv, why in ((["--kind", "SDE"], "Unknown resume kind"), (["--id", "nope"], "Missing"),
                      (["--id", "../x"], "Not a job ID")):
        with pytest.raises(SystemExit, match=why):
            cli.main(["resume", "parse", *argv])
    assert len(seen) == 5


def test_a_missing_resume_is_a_plain_message_that_names_the_files(monkeypatch, tmp_path):
    from jobagent import resume
    monkeypatch.setattr(config, "resume_types", lambda: {"Cyber": {"file": "materials/Cyber.pdf"},
                                                         "Generic": {"file": "materials/Generic.pdf"}})
    monkeypatch.setattr(resume, "parse", lambda k, m: pytest.fail("parsed"))
    monkeypatch.setattr(config, "ROOT", tmp_path)
    (tmp_path / "materials").mkdir()
    (tmp_path / "materials/Alex_Cyber.pdf").write_bytes(b"%PDF-1.4")
    with pytest.raises(SystemExit) as e:
        cli.main(["resume", "parse"])
    for part in ("materials/Cyber.pdf", "materials/Generic.pdf", "Alex_Cyber.pdf", "settings.yaml"):
        assert part in str(e.value)


@pytest.fixture
def real_daily(calls, monkeypatch, tmp_path):
    """run_daily itself, with its outside work replaced."""
    calls.update(scans=0, reports={})

    class Backlog:
        stats = pipeline.ScreenStats()

        def __init__(self, *a): pass
        def start(self): pass
        def join(self): pass
        def is_alive(self): return False

    def scan(db, model, **k):
        assert model.private
        calls["scans"] += 1
    monkeypatch.setattr(pipeline, "BacklogScreen", Backlog)
    monkeypatch.setattr(llm, "LLM", lambda private=True: SimpleNamespace(private=private))
    monkeypatch.setattr(inbox, "scan", scan)
    monkeypatch.setattr(daily, "_confirmations", lambda since: None)
    monkeypatch.setattr(daily, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(daily, "_stats", lambda db: [])
    return calls


def _daily(**kw) -> str:
    from jobagent.db import DB
    return daily.run_daily(DB(config.DB_PATH), **kw).read_text()


def test_daily_defaults_to_a_dry_run_without_reading_the_inbox(real_daily):
    text = _daily()
    assert real_daily["runs"] == [("dry_run", sys.maxsize)] and real_daily["scans"] == 0
    assert "Inbox scanning is off" in text and "Dry run: nothing was submitted" in text


def test_only_mail_is_kept_from_claude(real_daily, monkeypatch):
    """Form and screening prompts hold no private facts (test_planner, test_final_check, test_screen); mail does."""
    from jobagent.apply import runner
    made = []
    monkeypatch.setattr(llm, "LLM", lambda private=True: made.append(private) or SimpleNamespace(private=private))
    real_daily["daily"] = {"scan_inbox": True}
    _daily()
    assert made == [False, True]
    import inspect
    assert "LLM(private=False)" in inspect.getsource(runner._run_apply)


def test_daily_scans_the_inbox_only_when_asked(real_daily):
    real_daily["daily"] = {"scan_inbox": True}
    assert "Inbox scanning is off" not in _daily()
    assert real_daily["scans"] == 2


@pytest.mark.parametrize("kw, cfg", [({"max_submissions": 0}, {}), ({}, {"max_submissions": 0})])
def test_daily_zero_limit_applies_to_nothing(real_daily, kw, cfg):
    real_daily["daily"] = cfg
    assert "daily limit is 0" in _daily(**kw)
    assert real_daily["runs"] == []


def test_daily_without_a_limit_goes_on_until_the_queue_is_empty(real_daily):
    real_daily["daily"] = {"max_submissions": None}
    _daily()
    assert len(real_daily["runs"]) == 1 and real_daily["runs"][0][1] == sys.maxsize


def test_schedule_never_claims_to_submit():
    plist = (REPO / "ops/com.jobagent.daily.plist").read_text()
    script = (REPO / "ops/install_schedule.sh").read_text()
    assert "run --frozen jobagent daily" in plist and "--submit" not in plist
    assert "real submissions" not in plist and "submits for real" not in script and "never submits" in script
