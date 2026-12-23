"""Degrees follow the applicant's own profile (finding A34): a B.S. is never entered as another kind of degree."""
import copy

import pytest

from jobagent import config, degrees
from jobagent.apply import answers, audit, forms, resume_fill

BS, MS, BENG, BA = "B.S. in Computer Science", "Master of Science in Cybersecurity", "B.Eng. in Robotics", "B.A. in Computer Science"


@pytest.mark.parametrize("text, level, types", [
    ("B.S.", "bachelor", "science"), ("BS", "bachelor", "science"), ("Bachelor of Science (B.S.)", "bachelor", "science"),
    ("B.S. Computer Science", "bachelor", "science"), ("B. S.", "bachelor", "science"), ("B.E. Computer Science", "bachelor", "engineering"),
    ("Bachelor of Science in Engineering", "bachelor", "science"), ("B.S.E.", "bachelor", "science engineering"),
    ("Bachelor of Engineering", "bachelor", "engineering"), ("B.E/B.Tech", "bachelor", "engineering technology"),
    ("Bachelors of Arts or Science (Bachelors)", "bachelor", "arts science"), ("Bachelor of Laws", "bachelor", "other"),
    ("Bachelor of Applied Science", "bachelor", "applied-science"), ("Bachelor of Fine Arts", "bachelor", "fine-arts"),
    ("Bachelor's Degree (ex: BA, BS)", "bachelor", ""), ("University/Bachelors Degree or Equivalent", "bachelor", ""),
    ("Bachelors degree in progress", "bachelor", ""), ("MASTER - IN PROGRESS", "master", ""), ("M.S.", "master", "science"),
    ("MBA", "master", "business"), ("Ph.D.", "phd", ""), ("Associate of Arts (AA)", "associate", "arts"),
    ("To be decided", None, ""), ("Tell me more", None, ""), ("High School", None, ""), ("", None, "")])
def test_reading_a_degree(text, level, types):
    assert degrees.level_of(text) == level and degrees.types_of(text) == frozenset(types.split())


LISTS = [
    ["Bachelor of Arts", "Bachelor of Engineering", "Bachelor of Science", "Master of Science"],
    ["AA", "BA", "BE", "BS", "BTECH", "MS", "MBA", "PhD"],
    ["Bachelor of Engineering (B.E.)", "Bachelor of Science (B.S.)", "Bachelor of Technology", "Bachelor of Arts (B.A.)"],
    ["Bachelor of Engineering", "Bachelor's Degree", "Master's Degree"],
    ["Bachelors of Technology", "Bachelors of Arts or Science (Bachelors)", "Masters of Technology (Masters)"],
]


@pytest.mark.parametrize("options, want", list(zip(LISTS, ["Bachelor of Science", "BS", "Bachelor of Science (B.S.)", "Bachelor's Degree",
                                                      "Bachelors of Arts or Science (Bachelors)"])))
def test_a_bs_takes_the_science_or_general_option(options, want, monkeypatch):
    school = {"school": "Example State", "degree": BS, "level": "bachelor", "end": "2999-05"}
    monkeypatch.setattr(answers, "structured_resume", lambda kind: {"education": [school]})
    for shown in ("", options[0]):   # also when the site's resume parser picked the wrong one
        fields = [{"id": "s", "kind": "combobox", "label": "Education 1 — School", "value": "Example State", "options": []},
                  {"id": "d", "kind": "select", "label": "Education 1 — Degree", "value": shown, "options": options}]
        got = answers._education_by_school(fields, {"resume": "SWE"}).get("d")
        assert (got.value if got else shown) == want
    f = {"id": "d", "kind": "select", "label": "Degree", "options": options}
    assert resume_fill._edu_value(f, "degree", school) == want
    assert forms.best_option("Bachelor of Science", options) == want
    assert forms.best_option(BS, options) in (want, None)   # it may leave a mixed list open, never name another degree


@pytest.fixture
def bs_profile(monkeypatch):
    p = copy.deepcopy(config.profile())
    p["education"] = [{"school": "Example State", "degree": BS, "level": "bachelor", "start": "2024-09", "end": "2028-05",
                       "expected": True, "gpa": None}]
    monkeypatch.setattr(config, "profile", lambda: p)
    return p


def test_a_general_answer_follows_the_profile(bs_profile):
    assert forms.best_option("Bachelor's degree", ["BA", "BE", "BS"]) == "BS"
    assert forms.best_option("Bachelor's degree", ["Bachelor of Engineering", "Bachelor of Science"]) == "Bachelor of Science"


@pytest.mark.parametrize("own", [BS, BA])
def test_when_the_degree_is_not_offered_nothing_is_picked(own, monkeypatch):
    options = ["Bachelor of Engineering", "Bachelor of Technology", "BE", "Master of Science"]
    school = {"school": "Example State", "degree": own, "level": "bachelor", "end": "2999-05"}
    monkeypatch.setattr(answers, "structured_resume", lambda kind: {"education": [school]})
    fields = [{"id": "s", "kind": "combobox", "label": "Education 1 — School", "value": "Example State", "options": []},
              {"id": "d", "kind": "select", "label": "Education 1 — Degree", "value": "", "options": options}]
    assert answers._education_by_school(fields, {"resume": "SWE"}) == {}
    assert resume_fill._edu_value({"id": "d", "kind": "select", "label": "Degree", "options": options}, "degree", school) is None
    assert forms.best_option(degrees.words(own)[0], options) is None


def _shown(label, value):
    return [{"id": "d", "kind": "select", "label": label, "value": value, "options": [], "nth": 0}]


@pytest.mark.parametrize("label", ["Degree", "Education 1 — Degree", "Highest level of education", "What degree are you pursuing?"])
def test_a_degree_the_profile_does_not_have_stops_the_submission(bs_profile, label):
    row = {"company": "Acme", "title": "Intern", "resume": "SWE"}
    for wrong in ("Bachelor of Engineering", "BE", "BA", "Master of Science", "Master's Degree", "Doctorate"):
        [p] = audit.rule_problems(_shown(label, wrong), bs_profile, row)
        assert p.fix is None and BS in p.expected
    for right in ("Bachelor of Science", "BS", "Bachelor's Degree", "Bachelors", "Bachelor's Degree (ex: BA, BS)"):
        assert audit.rule_problems(_shown(label, right), bs_profile, row) == []


def test_an_unfinished_degree_is_not_a_completed_one(bs_profile):
    q = "What is the highest degree you have completed?"
    [p] = audit.rule_problems(_shown(q, "Bachelor's Degree"), bs_profile, None)
    assert p.fix is None
    assert audit.rule_problems(_shown(q, "High School"), bs_profile, None) == []


def test_other_degrees_work_the_same_way():
    assert degrees.words(BENG)[0] == "Bachelor of Engineering" and degrees.words(MS)[0] == "Master of Science"
    assert degrees.fit("Bachelor of Arts", BA) == 4 and degrees.fit("Bachelor of Science", BA) == 0
    assert degrees.fit("Masters of Technology", MS) == 0 and degrees.fit("MS", MS) == 4
    assert degrees.fit("Bachelor of Science in Nursing", "B.S. in Nursing") == 4
