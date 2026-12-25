"""Rules for wordings that came back to the applicant although setup covers them, and wordings that must stop."""
from datetime import date

import pytest

from jobagent import rules
from jobagent.apply import answers, decide, resolve
from test_resolve import ROW, YN, _exact, ask, box, person

LEVELS = ["High School or Equivalent", "Associates", "Bachelors", "Some College"]


@pytest.mark.parametrize("label", ["What is the highest level of schooling you have finished?", "Highest education level"])
def test_some_college_for_someone_who_is_enrolled(label):
    said = {**{k: v for k, v in _said().items() if not k.startswith("What is the highest degree")}, "What is the highest degree you have COMPLETED?": "High school", "Are you currently enrolled in a degree program?": "Yes"}
    p = person()
    p["education"] = [{**p["education"][0], "level": "bachelor", "degree": "Bachelor of Science"}]
    assert ask("degree_done", label, LEVELS, "combobox", profile=p, said=said) == "Some College"
    assert ask("degree_done", label, LEVELS[:3], "combobox", profile=p, said=said) == "High School or Equivalent"


def _said():
    from test_resolve import SAID
    return dict(SAID)


@pytest.mark.parametrize("today, want", [(date(2026, 12, 1), 1), (date(2027, 9, 1), 2), (date(2025, 1, 1), 0)])
def test_a_graduation_counted_in_years_from_now(monkeypatch, today, want):
    class Day(date):
        @classmethod
        def today(cls):
            return today
    monkeypatch.setattr(resolve, "date", Day)
    options = ["I will finish more than 2 years from now", "I will finish between 1-2 years from now", "I will finish less than 1 year from now", "I finished less than 1 year ago"]
    assert ask("graduation", "When do you finish college?", options, "combobox") == options[want]   # May 2028


@pytest.mark.parametrize("label", ["What did the main household earner do for a living when you were 14?", "Did you get free school meals?"])
def test_questions_about_the_childhood_home_are_declined(label):
    f = {"id": "1", "label": label, "kind": "combobox", "options": ["Yes", "No", "Prefer not to say"], "required": True, "nth": 0, "value": ""}
    assert answers._settled(f, person(), ROW) == "Prefer not to say"
    assert answers._settled({**f, "options": ["Yes", "No"]}, person(), ROW) is None


def test_offices_to_tick():
    p = person()
    p["defaults"] = {**p["defaults"], "willing_to_relocate": "yes"}
    said = {**_said(), "Which locations are you open to?": "Anywhere in the U.S."}
    tick = lambda label: ask("location_choice", label, ["Boston", "San Francisco"], "checkbox", profile=p, said=said)  # noqa: E731
    assert tick("Please check all that apply:") == ["Boston", "San Francisco"]
    assert tick("Which offices have you applied to?") is None


@pytest.mark.parametrize("label, want", [
    ("Do you have the right to work in Wales?", None), ("Are you authorized to work in Bermuda?", None), ("Are you authorized to work in Freedonia?", None),
    ("Are you authorized to work in the United States?", "Yes"), ("Are you authorized to work in San Francisco?", "Yes"), ("Are you authorized to work in the country of this job?", "Yes")])
def test_a_right_to_work_somewhere_unknown_is_asked(label, want):
    assert ask("auth_us", label) == want


@pytest.mark.parametrize("intent, label", [
    ("screening_agree", "Are you unwilling to undergo a background check?"), ("screening_agree", "Would you refuse to submit to a drug test?"),
    ("auth_us", "Do you lack authorization to work in the United States?")])
def test_a_hidden_no_turns_no_answer_round(intent, label):
    assert ask(intent, label) is None


def test_start_windows_and_days_that_dont_work():
    assert _exact("dates_ok", "Can you start any time between May 17 and June 14, 2027?") == "Yes"    # free from June 3
    assert _exact("dates_ok", "Can you start any time between May 3 and May 17, 2027?") == "No"
    assert _exact("start_date", "Which of these days can you NOT start on?", ["June 7, 2027 - August 6, 2027", "May 3, 2027 - July 2, 2027"], "combobox") is None


@pytest.mark.parametrize("place, us", [("LA", True), ("DC", True), ("LAX, Mexico", False), ("Delhi", None)])
def test_short_names_of_us_cities(place, us):
    assert rules.us_sign(place) is us


def test_two_likely_meanings_with_one_answer_leave_nothing_unclear():
    q = decide._Question({"label": "Location", "kind": "text", "options": []}, ROW, [])
    q.votes, q.says = {"city_state": .45, "location_choice": .35, "unknown": .2}, {"city_state": "Ann Arbor, Michigan", "location_choice": "Ann Arbor, Michigan"}
    assert q.share("Ann Arbor, Michigan") == pytest.approx(.8) and decide._needed(q, "Ann Arbor, Michigan") == 0
    q.says["location_choice"] = "Anywhere"
    assert q.share("Ann Arbor, Michigan") == pytest.approx(.45) and decide._needed(q, "Ann Arbor, Michigan") == decide.JUDGED


@pytest.mark.parametrize("votes, want", [({"auth_us": .4, "sponsor_plain": .15}, "Yes"), ({"auth_us": .4, "onsite_ok": .3}, None)])
def test_only_legal_topics_with_the_same_answer_add_up_for_a_legal_one(votes, want):
    q = decide._Question({"label": "x", "kind": "radio", "options": YN}, ROW, [])
    q.votes, q.says = votes, dict.fromkeys(votes, "Yes")
    assert decide._confirms(q) == want


@pytest.mark.parametrize("label", ["Are you unwilling to relocate for this job?", "Are you not willing to relocate?", "Would you be unable to work on site?"])
def test_a_question_whether_someone_wont_move_is_asked(label):
    p = person()
    p["defaults"] = {**p["defaults"], "willing_to_relocate": "yes"}
    assert ask("relocate_ok", label, profile=p) is None and ask("onsite_ok", label, profile=p) is None
    assert ask("relocate_ok", "Are you willing to relocate?", profile=p) == "Yes"


@pytest.mark.parametrize("label, theirs", [
    ("Did you use A.I. to complete this application?", True), ("Did a machine fill out this form?", True), ("Is this application filled in by a person or by software?", True),
    ("Did you use a large language model to write your answers?", True), ("Are you an AI?", True),
    ("Are you applying for the software engineering internship?", False), ("Which software do you use to write code?", False), ("Which program did you apply to at your school?", False)])
def test_who_filled_in_the_form_is_the_applicants_to_say(label, theirs):
    assert bool(decide.WHO_FILLS.search(label)) is theirs


@pytest.mark.parametrize("label", ["Are you vaccinated?", "Do you use tobacco?", "Were you referred by an employee?", "Have you been barred from federal programs?",
                                   "Can you perform the essential duties of this job?", "Will you be 18 by June?"])
def test_the_reader_stays_away_from_more_legal_matters(label):
    assert decide._about_law(label)


def test_other_than_is_no_other_choice():
    q = decide._Question({"label": "If other than U.S. citizen, please state your status", "kind": "text", "options": []}, ROW, [("Are you a U.S. citizen?", "No")])
    assert decide._follows_a_no(q) is None


def test_an_essay_never_reaches_the_models(monkeypatch):
    monkeypatch.setattr(decide, "decide", lambda *a: pytest.fail("a model was asked for an essay"))
    f = {"id": "1", "label": "Why do you want to work on robots?", "kind": "textarea", "options": [], "required": True, "nth": 0, "value": ""}
    assert answers._decided(f, person(), ROW, None, {"page": [f]}) is None


def test_a_broken_classifier_file_turns_it_off(tmp_path, monkeypatch):
    from jobagent import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    (tmp_path / "classifier").mkdir()
    (tmp_path / "classifier" / "own.json").write_text("[]")
    (tmp_path / "classifier" / "own.f32").write_bytes(b"")
    assert decide.topics() is None


def test_an_embedding_of_another_size_means_the_questions_are_asked(monkeypatch):
    class Own:
        embedder = "tiny"

        def likely(self, text, vector):
            raise ValueError("the embedding has another size than the classifier was trained with")
    monkeypatch.setattr(decide, "topics", lambda: Own())
    llm = type("L", (), {"embed": lambda self, model, texts: [[0.0]] * len(texts)})()
    f = {"id": "1", "label": "Location", "kind": "text", "options": [], "required": True, "nth": 0, "value": ""}
    assert decide.decide([(f, ROW, [])], person(), llm) == [(None, "not ready")]


def test_some_college_needs_no_judge_when_only_that_can_be_meant():
    q = decide._Question({"label": "Highest education?", "kind": "combobox", "options": LEVELS}, ROW, [])
    q.votes, q.says = {"degree_done": .6, "degree_highest": .35}, {"degree_done": "Some College", "degree_highest": "Some College"}
    assert decide._needed(q, "Some College") == 0
    q.says["degree_highest"] = "Bachelors"
    assert decide._needed(q, "Some College") == decide.JUDGED
