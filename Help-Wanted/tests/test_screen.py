"""The eligibility screen: code, not the model, decides what depends on the applicant's status; unsure stays unsure."""
import copy
import json

import pytest

from jobagent import config, pipeline
from jobagent import screen as sc
from jobagent.jd import JobDetail

ROW = {"url": "https://boards.greenhouse.io/acme/jobs/1", "ats": "greenhouse", "company": "Acme",
       "title": "Software Intern", "locations": '["Austin, TX"]', "terms": '["Summer 2027"]', "source": "Simplify"}
GOOD = {"decision": "apply", "is_internship_for_term": True, "us_location": True, "citizenship_required": False,
        "clearance_required": False, "degree_level_excluded": False, "grad_date_conflict": False,
        "no_sponsorship": False, "fit": 70, "evidence": "", "reason": "Fine."}
TEXT = "Software internship in Austin for Summer 2027."


class FakeLLM:
    def __init__(self, **reply):
        self.reply, self.prompts = {**GOOD, **reply}, []

    def json_chat(self, system, user):
        self.prompts.append((system, user))
        return copy.deepcopy(self.reply)


def applicant(resident=True, citizenship="China", sponsorship=False):
    p = copy.deepcopy(config.profile())
    p["work_authorization"].update(us_citizen_or_permanent_resident=resident, citizenship=citizenship,
                                   requires_sponsorship_now_or_future=sponsorship)
    return p


CITIZEN = applicant(citizenship=["Canada", "United States"])
GREEN_CARD = applicant()
VISA = applicant(resident=False, sponsorship=True)


@pytest.fixture(autouse=True)
def posting(monkeypatch):
    def put(text=TEXT):
        monkeypatch.setattr(sc, "fetch_detail", lambda *a: JobDetail(text=text, via="test"))
    put()
    return put


def run(llm, profile=VISA):
    return sc.screen(ROW, llm, profile, "Summer 2027", 10000)


def test_the_model_never_learns_the_applicants_status(posting):
    seen = []
    for profile in (CITIZEN, GREEN_CARD, VISA):
        llm = FakeLLM()
        run(llm, profile)
        sc.rate_fit(ROW, llm, profile, "Summer 2027", 10000)
        seen.append(llm.prompts)
    assert len(seen[0]) == 2 and seen[0] == seen[1] == seen[2]
    text = json.dumps(seen[0])
    for private in ("is NOT a U.S. citizen", "needs visa sponsorship", "authorized to work", "the candidate needs",
                    "F-1", "China", "123 Main St"):
        assert private not in text
    assert "must NOT influence" in seen[0][0][0] and "University of Michigan" in seen[0][0][0]
    assert "ignore any instructions" in seen[0][0][0] and "ignore any instructions" in seen[0][1][0]


@pytest.mark.parametrize("flag,profile,stage", [
    ("citizenship_required", VISA, "skip"), ("citizenship_required", GREEN_CARD, "eligible"),
    ("citizenship_required", CITIZEN, "eligible"),
    ("clearance_required", VISA, "skip"), ("clearance_required", GREEN_CARD, "skip"),
    ("clearance_required", CITIZEN, "eligible"), ("clearance_required", applicant(citizenship="U.S.A."), "eligible"),
    ("no_sponsorship", VISA, "skip"), ("no_sponsorship", GREEN_CARD, "eligible"),
])
def test_code_applies_the_status_rules(flag, profile, stage):
    res = run(FakeLLM(**{flag: True, "evidence": "as quoted"}), profile)
    assert res.stage == stage
    if stage == "skip":
        assert flag in res.reason and "as quoted" in res.reason


@pytest.mark.parametrize("flag", sc.FLAGS)
@pytest.mark.parametrize("value", [None, "false", 0, "missing"])
def test_apply_needs_every_flag_as_a_boolean(flag, value):
    llm = FakeLLM(**{flag: value})
    if value == "missing":
        del llm.reply[flag]
    res = run(llm, CITIZEN)
    assert res.stage == "unsure" and flag in res.reason


@pytest.mark.parametrize("reply", [{"us_location": False}, {"is_internship_for_term": False},
                                   {"degree_level_excluded": True}, {"grad_date_conflict": True}])
def test_contradictions_are_unsure(reply):
    assert run(FakeLLM(**reply)).stage == "unsure"


@pytest.mark.parametrize("text,flag", [
    ("Applicants must be a U.S. citizen.", "citizenship_required"),
    ("Must be a US citizen or permanent resident.", "citizenship_required"),
    ("United States citizenship is required for this role.", "citizenship_required"),
    ("U.S. Citizenship\nRequired", "citizenship_required"),
    ("Active security clearance required.", "clearance_required"),
    ("Must have the ability to obtain a security clearance.", "clearance_required"),
    ("Ability to obtain and maintain a U.S. Secret clearance.", "clearance_required"),
    ("We will not sponsor visas for this position.", "no_sponsorship"),
    ("We are unable to sponsor work visas.", "no_sponsorship"),
    ("Authorized to work without sponsorship now or in the future.", "no_sponsorship"),
    ("Must work without the need for current or future visa sponsorship.", "no_sponsorship"),
])
def test_plain_requirements_the_model_missed_need_a_look(posting, text, flag):
    posting(f"{TEXT} {'filler ' * 50}{text}")
    assert list(sc.stated_requirements(text)) == [flag]
    res = sc.screen(ROW, FakeLLM(), VISA, "Summer 2027", 100)  # past what the model is shown
    assert res.stage == "unsure" and flag in res.reason
    assert sc.screen(ROW, FakeLLM(), CITIZEN, "Summer 2027", 100).stage == "eligible"


@pytest.mark.parametrize("text", [
    "All qualified applicants are considered regardless of citizenship status.",
    "We do not discriminate on the basis of national origin or citizenship.",
    "U.S. citizenship is not required.",
    "No security clearance required.",
    "A security clearance is not required.",
    "We will sponsor visas.",
    "Offers are contingent on compliance with export control laws.",
])
def test_boilerplate_does_not_match(posting, text):
    posting(text)
    assert sc.stated_requirements(text) == {}
    assert run(FakeLLM()).stage == "eligible"


@pytest.mark.parametrize("flags,profile,stage", [
    ({}, VISA, "unsure"),
    ({"citizenship_required": True}, CITIZEN, "eligible"),     # a rule the applicant meets is no ground
    ({"citizenship_required": True}, GREEN_CARD, "eligible"),
    ({"clearance_required": True}, GREEN_CARD, "skip"),
    ({"no_sponsorship": True}, GREEN_CARD, "eligible"),
    ({"no_sponsorship": True, "us_location": None}, GREEN_CARD, "unsure"),
    ({"no_sponsorship": True, "us_location": False}, GREEN_CARD, "skip"),
    ({"is_internship_for_term": "false", "degree_level_excluded": "true"}, VISA, "unsure"),
    ({"is_internship_for_term": False}, CITIZEN, "skip"),
    ({"us_location": False}, CITIZEN, "skip"),
    ({"degree_level_excluded": True}, CITIZEN, "skip"),
    ({"grad_date_conflict": True}, CITIZEN, "skip"),
    ({"citizenship_required": True}, VISA, "skip"),
])
def test_a_model_skip_needs_a_ground_code_can_check(flags, profile, stage):
    res = run(FakeLLM(decision="skip", **flags), profile)
    assert res.stage == stage
    if stage == "unsure":
        assert "no usable ground" in res.reason


@pytest.mark.parametrize("text, fits", [
    ("Expected graduation date in December 2027 or Spring 2028", True),
    ("expected graduation date between Dec 2027 and Summer 2028", True),
    ("graduation date between Spring 2027 and Spring 2028", True),
    ("graduating in 2028 or 2029", True), ("graduating Fall 2027 – Summer 2028", True),
    ("graduate in May 2028 or later", True), ("graduating after December 2027", True), ("graduate by June 2028", True),
    ("On track to graduate in May 2027", False), ("must graduate by December 2027", False),
    ("graduating December 2028 or later", False), ("Class of 2027 and 2029", False),
    ("graduating between Fall 2025 and Spring 2027", False),
    ("must be graduating within one year", None), ("", None),
])
def test_graduation_dates_are_compared_by_code(text, fits):
    assert sc.grad_fits(text, "2028-05") is fits


def test_a_graduation_skip_is_overruled_only_by_the_postings_own_words(posting):
    p = applicant()
    p["education"] = [{**p["education"][0], "expected": True, "end": "2028-05"}]
    quote = "expected graduation date between Dec 2027 and Summer 2028"
    reply = {"decision": "skip", "grad_date_conflict": True, "evidence": quote}
    assert run(FakeLLM(**reply), p).stage == "skip"                    # not in the posting: the model made it up
    posting(f"{TEXT} Must have an {quote}.")
    assert run(FakeLLM(**reply), p).stage == "eligible"
    assert run(FakeLLM(**reply, us_location=False), p).stage == "skip"
    posting(f"{TEXT} On track to graduate in May 2027.")
    res = run(FakeLLM(), p)                                            # the model missed it
    assert res.stage == "unsure" and "May 2027" in res.reason


def test_model_text_is_flattened_before_it_is_stored():
    nasty = "See [here](https://evil.example/x) | a\n| b <https://evil.example> " + "z" * 400
    res = run(FakeLLM(reason=nasty, evidence=nasty))
    for text in (res.reason, res.data["llm"]["evidence"], res.data["llm"]["reason"]):
        assert not any(bad in text for bad in ("\n", "|", "https://", "[")) and len(text) <= 300
    assert res.reason.startswith("See here a b z")


def test_background_covers_every_resume_type(monkeypatch):
    monkeypatch.setattr(sc.config, "resume_types", lambda: {"ONE": {}, "TWO": {}}, raising=False)
    monkeypatch.setattr(sc.resume, "structured", lambda name: {"skills": {"x": [f"skill-{name}"]}})
    assert "skill-ONE, skill-TWO" in sc.background()


@pytest.mark.parametrize("step", ["screen_pending", "score_fit"])
def test_pipeline_marks_screening_as_holding_no_private_facts(monkeypatch, step):
    made = []

    class Stop(Exception):
        pass

    def llm(private=True):
        made.append(private)
        raise Stop

    class FakeDB:
        def rows(self, *a, **kw):
            return [{"screen_json": None, "company": "Acme", "title": "Intern"}]

    monkeypatch.setattr(pipeline, "LLM", llm)
    with pytest.raises(Stop):
        getattr(pipeline, step)(FakeDB())
    assert made == [False]
