"""The setup questions: every fact is asked, nothing is assumed, and the answers land in the files the program reads."""
import shutil
import stat

import pytest
import yaml

from jobagent import config, interview
from tests.conftest import REPO

FACTS = {  # fictional
    "Legal first name": "Alex", "Email for": "alex@example.com", "School (.edu)": "alex@school.example.edu",
    "Phone number": "(555) 010-0199", "ZIP": "01234", "LinkedIn": "https://linkedin.example/alex",
    "GitHub address": "https://github.example/alex", "Website": "", "middle name": "", "Apartment": "", "Honors": "",
    "Exact degree name": "Bachelor of Science in Computer Science", "Level of that degree": "1", "Start month": "2024-09",
    "Graduation month": "2028-05", "still working on": "yes", "GPA": "", "legally authorized": "yes",
    "need visa sponsorship, now": "no", "U.S. citizen or permanent resident?": "yes", "permanently, without an end": "yes",
    "time zone": "America/New_York", "Companies never": "Acme, Globex", "Country of citizenship": "Canada, France"}


@pytest.fixture
def home(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    for name in ("profile", "answers", "settings"):
        shutil.copyfile(REPO / f"config/{name}.example.yaml", tmp_path / f"config/{name}.yaml")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    return tmp_path / "config"


def load(home, name):
    return yaml.safe_load((home / f"{name}.yaml").read_text(encoding="utf-8"))


def person(monkeypatch, capsys, facts=FACTS, stop_after=None, review=("confirm",)):
    """Answers each printed question; returns every question seen."""
    seen, review = [], list(review)

    def reply(prompt):
        text = capsys.readouterr().out.strip()
        if "every line is right" in prompt or "Press Enter to go on" in prompt:
            return review.pop(0) if review else "quit"
        if stop_after is not None and len(seen) >= stop_after:
            raise KeyboardInterrupt
        seen.append(text)
        if "How many college" in text:
            return "1"
        if "Press Enter for:" in text:
            return ""
        return next((v for k, v in facts.items() if k in text), "Example answer")
    monkeypatch.setattr("builtins.input", reply)
    interview.run()
    return seen


def test_every_fact_is_asked_and_saved(home, monkeypatch, capsys):
    person(monkeypatch, capsys)
    p, answers = load(home, "profile"), load(home, "answers")
    left = config.unfilled(p, answers)
    assert not left
    assert p["contact"]["address"]["zip"] == "01234" and p["education"][0]["gpa"] is None
    assert p["work_authorization"]["requires_sponsorship_now_or_future"] is False
    assert p["work_authorization"]["citizenship"] == ["Canada", "France"]
    s = load(home, "settings")["applying"]
    assert s["timezone"] == "America/New_York" and s["hold_companies"] == ["Acme", "Globex"]
    said = {a["ask"]: a["answer"] for a in answers}
    assert said["When do you graduate?"] == "May 2028" and said["Will you need visa sponsorship now or in the future?"] == "No"
    assert said["What degree are you working on now?"] == "Bachelor of Science in Computer Science"
    for name in ("profile", "answers", "settings"):
        assert stat.S_IMODE((home / f"{name}.yaml").stat().st_mode) == 0o600


def test_every_blank_in_the_templates_has_a_question(home):
    asked = {(q.file.name, q.line) for q in interview.questions()}
    for name in ("profile.yaml", "answers.yaml"):
        for i, line in enumerate((home / name).read_text(encoding="utf-8").split("\n")):
            if config.FILL_IN in line and not line.startswith("#"):
                assert (name, i) in asked, line


def test_stopping_keeps_the_answers_and_continues_there(home, monkeypatch, capsys):
    person(monkeypatch, capsys, stop_after=6)
    assert load(home, "profile")["name"]["first"] == "Alex" and config.FILL_IN in str(load(home, "profile"))
    seen = person(monkeypatch, capsys)
    assert not any("Legal first name" in x for x in seen)
    assert not config.unfilled(load(home, "profile"), load(home, "answers"))


def test_a_skipped_question_is_no_longer_an_answer(home, monkeypatch, capsys):
    person(monkeypatch, capsys, facts={**FACTS, "export-control": "skip"})
    assert not any("export control" in a["match"] for a in load(home, "answers"))
    assert "# skipped: - match: \"export control" in (home / "answers.yaml").read_text(encoding="utf-8")


def test_contradicting_work_answers_cannot_be_confirmed(home, monkeypatch, capsys):
    person(monkeypatch, capsys, facts={**FACTS, "need visa sponsorship, now": "yes"}, review=("confirm", ""))
    out = capsys.readouterr().out
    assert "Stopped" in out and "Confirmed" not in out


def test_an_answer_can_be_changed_before_confirming(home, monkeypatch, capsys):
    person(monkeypatch, capsys, facts={**FACTS, "Legal first name": "Alexx"}, review=("quit",))
    person(monkeypatch, capsys, review=("1", "confirm"))
    assert load(home, "profile")["name"]["first"] == "Alex"


@pytest.mark.parametrize("kind, bad", [("yesno", "maybe"), ("yesno", ""), ("text", ""), ("text", "FILL_IN"), ("list", " , "),
                                       ("timezone", "Vermont"), (interview._YM, "May 2028"), (interview._YM, "2028-13")])
def test_unclear_answers_are_asked_again(home, kind, bad):
    with pytest.raises(ValueError):
        interview.parse(interview.Question(home / "profile.yaml", 0, "Question", kind), bad)


def test_text_is_saved_as_text(home):
    q = next(q for q in interview.questions() if q.text == "Legal last name")
    for odd in ('O"Neil: #1', "No", "007", "{x}", "Zoë"):
        interview.save(q, interview.parse(q, odd))
        assert load(home, "profile")["name"]["last"] == odd
