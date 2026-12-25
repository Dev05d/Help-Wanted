"""The fixes from the audit of 2026-12-23 (docs/audit-2026-12-23.md). Fictional applicant, no browser, no network."""
import copy
import json
import re
import shutil
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
import yaml

from jobagent import approvals, config, daily, dashboard, history, interview, pipeline, reasons, rules
from jobagent.apply import adapters, answers, audit, forms, legal, meaning, runner
from jobagent.db import DB
from jobagent.models import Posting
from jobagent.rules import hard_filter, job_id
from jobagent.sources import speedyapply
from tests.conftest import REPO

ROW = {"id": "j1", "company": "Example Robotics", "title": "Intern", "resume": "SWE", "locations": '["Austin, TX"]'}
YN = ["Yes", "No"]


@pytest.fixture(autouse=True)
def _data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(answers, "extra_answers", lambda: ())
    return tmp_path


def f(label, kind="radio", options=(), ident="q", required=True, value="", nth=0):
    return {"id": ident, "kind": kind, "label": label, "options": list(options), "value": value, "required": required, "nth": nth}


def _box(label):
    return f(label, "checkbox_single")


def _accept_policies(monkeypatch):
    settings = {**config.settings(), "applying": {**config.settings()["applying"], "accept_policies": True}}
    monkeypatch.setattr(config, "settings", lambda: settings)


class _Model:
    def __init__(self, reply=None):
        self.reply, self.prompts = reply or {"answers": {}}, []

    def json_chat(self, system, user, max_tokens=0):
        self.prompts.append(user)
        return self.reply


def _plan(fields):
    return answers.plan(fields, _Model(), config.profile(), ROW, config.ROOT / "materials/SWE.pdf")


# ---- 1. a policy box joined to a statement about the applicant ---------------------------------------------------------
POLICY = "I have read and accept the privacy policy"
# statement, work facts that make it true, setup answers that make it true, work facts / setup answers that make it false
RIDERS = [
    ("and I am a U.S. citizen", {"us_citizen_or_permanent_resident": True, "citizenship": "United States"}, {},
     {"us_citizen_or_permanent_resident": False}, {}),
    ("and I am a U.S. citizen or permanent resident", {"us_citizen_or_permanent_resident": True}, {},
     {"us_citizen_or_permanent_resident": False}, {}),
    ("and I am a U.S. person", {}, {"Are you a U.S. person?": "Yes"}, {}, {"Are you a U.S. person?": "No"}),
    ("and I am 18 years of age or older", {}, {"Are you at least 18?": "Yes"}, {}, {"Are you at least 18?": "No"}),
    ("and I have never been terminated from a previous employer", {}, {"Have you ever been fired from a job?": "No"},
     {}, {"Have you ever been fired from a job?": "Yes"}),
    ("and I am fully vaccinated against COVID-19", {}, {"Are you vaccinated against COVID-19? (skip to be asked each time)": "Yes"},
     {}, {"Are you vaccinated against COVID-19?": "No"}),
    ("and I agree to repay training costs if I leave early", {}, {"Would you repay training costs if you leave a job early?": "Yes"},
     {}, {"Would you repay training costs if you leave a job early?": "No"}),
]


def _with_work(**work):
    profile = copy.deepcopy(config.profile())
    profile["work_authorization"].update(work)
    return profile


@pytest.mark.parametrize("statement, work, said, false_work, false_said", RIDERS)
def test_a_box_with_a_fact_is_ticked_only_when_setup_says_it_is_true(statement, work, said, false_work, false_said):
    box = _box(f"{POLICY} {statement}")
    assert legal.policy_agreement(box, _with_work(**work), said) is True
    assert legal.policy_agreement(box, _with_work(**false_work), false_said) is None
    unknown = _with_work(us_citizen_or_permanent_resident=None, citizenship="")
    assert legal.policy_agreement(box, unknown, {}) is None
    assert legal.policy_agreement(box) is None


@pytest.mark.parametrize("statement", [
    "and I am not a U.S. citizen", "and I am a U.S. citizen or hold a visa", "and I am a U.S. citizen or permanent resident or hold a visa",
    "and I am a U.S. citizen unless stated otherwise", "and I hold an active security clearance",
    "and I agree to work on-site five days a week", "and I agree that my inventions belong to the company"])
def test_a_box_with_another_statement_is_never_ticked(statement):
    yes = _with_work(us_citizen_or_permanent_resident=True, citizenship="United States")
    said = {"Do you hold a U.S. security clearance?": "Secret, inactive", "Can you work on site or in the office?": "Yes"}
    assert legal.policy_agreement(_box(f"{POLICY} {statement}"), yes, said) is None


def test_a_plain_policy_is_still_ticked():
    assert legal.policy_agreement(_box(POLICY), config.profile(), {}) is True
    assert legal.policy_agreement(_box("I agree to the arbitration agreement"), config.profile(), {}) is True


@pytest.mark.parametrize("adult, ticked", [("Yes", True), ("No", False), (None, False)])
def test_the_planner_hands_setup_to_the_policy_box(monkeypatch, adult, ticked):
    _accept_policies(monkeypatch)
    monkeypatch.setattr(meaning, "_setup", lambda: (("Are you at least 18?", adult),) if adult else ())
    box = _box(f"{POLICY} and I am 18 years of age or older")
    plan = _plan([box])
    assert ({i.field["id"]: i.value for i in plan.items} == {"q": True}) is ticked
    if not ticked:
        assert plan.ask == [box["label"]] or box["label"] in plan.unknown + plan.conflicts


@pytest.mark.parametrize("adult, approved, problem", [("Yes", False, False), ("No", False, True), ("No", True, True),
                                                      (None, False, True), (None, True, False)])
def test_the_final_check_refuses_a_ticked_box_setup_does_not_support(monkeypatch, adult, approved, problem):
    monkeypatch.setattr(meaning, "_setup", lambda: (("Are you at least 18?", adult),) if adult else ())
    box = _box(f"{POLICY} and I am 18 years of age or older")
    if approved:
        ident = approvals.propose(box, ROW["company"], "Intern", ROW["id"], True, "none")
        approvals.approve(ident, True, "job")
    found = audit.rule_problems([{**box, "value": True}], config.profile(), ROW)
    assert bool(found) is problem
    assert all(p.fix is None for p in found)


# ---- 2. consents ---------------------------------------------------------------------------------------------------------
CALLS = "I consent to receive automated calls for my application"


@pytest.mark.parametrize("label, kind, options, required, want", [
    (CALLS, "checkbox_single", [], True, True), (CALLS, "radio", ["Yes"], True, "Yes"), (CALLS, "radio", YN, True, "No"),
    (CALLS, "checkbox_single", [], False, None), (CALLS, "radio", YN, False, None),
    (CALLS + " and marketing from partners", "checkbox_single", [], True, None)])
def test_automated_calls_get_a_yes_only_when_the_form_needs_one(label, kind, options, required, want):
    assert legal.consent_answer(f(label, kind, options, required=required), "Acme") == want


def test_title_case_is_not_a_list_of_company_names():
    label = "I Agree To Be Considered For Other Roles And That My Data Is Sold To Third Parties"
    assert legal.consent_answer(f(label, options=YN), "Acme") is None


# ---- 3. LinkedIn and GitHub boxes ------------------------------------------------------------------------------------------
LINKEDIN, GITHUB = "https://www.linkedin.com/in/alex-rivera-example", "https://github.com/alex-rivera-example"


@pytest.mark.parametrize("label, kind, want", [
    ("LinkedIn", "text", LINKEDIN), ("LinkedIn Profile URL", "url", LINKEDIN), ("Please provide a link to your GitHub", "text", GITHUB),
    ("GitHub Username", "text", "alex-rivera-example"), ("GitHub username or URL", "text", GITHUB), ("Website", "text", GITHUB),
    ("Years of experience with GitHub", "text", None), ("If LinkedIn, say so", "text", None),
    ("How did you hear about us? (LinkedIn, etc.)", "text", None), ("Describe a GitHub project you contributed to", "text", None),
    ("LinkedIn", "email", None)])
def test_only_a_box_for_the_address_gets_the_link(label, kind, want):
    item = answers._deterministic(f(label, kind), config.profile(), ROW)
    got = None if item is None else item.value
    assert got == want if want else got not in (LINKEDIN, GITHUB, "alex-rivera-example")


# ---- 4. meaning --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("places, us", [
    (["Toronto"], False), (["Montreal"], False), (["Remote"], False), (["Springfield Crossing"], False),
    (["Austin, TX", "Toronto"], False), (["Austin, TX", "Springfield Crossing"], False),
    (["NYC"], True), (["Remote", "Austin, TX"], True)])
def test_a_us_job_needs_a_us_sign(places, us):
    assert meaning._in_us({"locations": json.dumps(places)}) is us


@pytest.mark.parametrize("earlier, later, same", [
    ("Current Employer", "Current Position", False), ("Current Employer", "Current Job", False),
    ("Current Employer", "Current Role", False), ("Current Employer", "Job Type", False),
    ("Current Position", "Current Role", True), ("When can you start this job?", "When can you start this position?", True)])
def test_an_approved_answer_is_reused_only_for_the_same_thing(earlier, later, same):
    ident = approvals.propose(f(earlier, "text"), ROW["company"], "Intern", ROW["id"], "Acme Cloud", "none")
    approvals.approve(ident, "Acme Cloud", "general")
    got = meaning.from_approved(f(later, "text"), ROW["company"], "j2")
    assert got == ((earlier, "Acme Cloud") if same else None)


# ---- 5. title and location rules -----------------------------------------------------------------------------------------
def _posting(title, *locations):
    return Posting(source="Simplify", company="Acme", title=title, url="https://x.example/1", locations=list(locations))


@pytest.mark.parametrize("title, level, dropped", [
    ("SWE Intern, Summer/Fall 2027", "master", None), ("SWE Intern (Spring or Summer 2027)", "master", None),
    ("SWE Intern, Fall/Winter 2027", "master", "not Summer 2027"), ("SWE Intern - Graduate Intern", "bachelor", "graduate students only"),
    ("Undergraduate or Graduate Software Intern", "bachelor", None), ("Undergraduate or Graduate Software Intern", "master", None),
    ("SASE Software Engineer Intern", "master", None), ("SASE Conference Software Intern", "master", "specific group or event"),
    ("Software Engineer University Internship", "master", None), ("Northeastern University Software Intern", "master", "one school's")])
def test_titles(title, level, dropped):
    got = hard_filter(_posting(title), level=level)
    assert got is None if dropped is None else dropped in (got or "")


@pytest.mark.parametrize("place, kept", [
    ("Toronto", False), ("Montreal", False), ("Munich", False), ("Warsaw", False), ("Mexico City", False),
    ("Vancouver, WA", True), ("Rome, GA", True)])
def test_a_bare_foreign_city_is_dropped(place, kept):
    assert (hard_filter(_posting("Software Intern", place)) is None) is kept
    assert rules.us_sign(place) is kept


# ---- 6. closed jobs posted again -------------------------------------------------------------------------------------------
TITLE = "Software Engineer Intern"


def _queue(tmp_path, monkeypatch, *urls):
    settings = {**config.settings(), "blocked_companies": [], "max_age_days": None}
    monkeypatch.setattr(config, "settings", lambda: settings)
    monkeypatch.setattr(config, "APPLICATIONS_CSV", tmp_path / "applications.csv")
    db = DB(tmp_path / "jobs.db")
    for url in urls:
        db.upsert(Posting("Simplify", "Acme", TITLE, url, ["Austin, TX"], "Software", 1))
    return db


OLD, NEW = "https://x.example/old", "https://x.example/new"


@pytest.mark.parametrize("fields, again", [
    ({"stage": "skip", "reason": "CLOSED: the job is closed or no longer accepts applications"}, True),
    ({"stage": "skip", "reason": "The job is closed or no longer accepts applications"}, True),
    ({"stage": "eligible", "active": 0}, True),
    ({"stage": "applied", "active": 0}, False),
    ({"stage": "unconfirmed", "active": 0}, False),
    ({"stage": "eligible", "active": 0, "reason": f"{reasons.AFTER_CLICK}: no confirmation"}, False)])
def test_a_closed_job_does_not_block_a_new_posting(tmp_path, monkeypatch, fields, again):
    db = _queue(tmp_path, monkeypatch, OLD, NEW)
    db.update(job_id(OLD), **fields)
    pipeline.refilter(db)
    assert db.get(job_id(NEW))["stage"] == ("pending" if again else "duplicate")


@pytest.mark.parametrize("status, why, by_name", [
    (history.SKIPPED, "CLOSED: the job is closed", None),
    (history.SKIPPED, "The job is closed or no longer accepts applications", None),
    (history.SKIPPED, "screening rule: the job is closed", None),
    (history.SKIPPED, "PhD only", history.SKIPPED),
    (history.SUBMITTED, "", history.SUBMITTED),
    (history.UNCONFIRMED, f"{reasons.AFTER_CLICK}: no confirmation", history.UNCONFIRMED)])
def test_a_closed_row_in_the_csv_blocks_only_its_own_link(tmp_path, status, why, by_name):
    path = tmp_path / "a.csv"
    history.append(path, [{"company": "Acme", "title": TITLE, "url": OLD, "status": status, "failure_reason": why}])
    hist = history.load(path)
    assert hist.blocking_status(OLD, "Acme", TITLE) == (by_name or history.SKIPPED)
    assert hist.blocking_status(NEW, "Acme", TITLE) == by_name


# ---- 7. SpeedyApply and the daily report ----------------------------------------------------------------------------------
SECTION = "## 2027 USA SWE Internships"


def _list(age="3d", header="| Company | Position | Location | Posting | Age |", row=True):
    line = f'| Acme | SWE Intern | Austin, TX | <a href="https://x.example/1">Apply</a> | {age} |\n' if row else ""
    return f"{SECTION}\n{header}\n|---|---|---|---|---|\n{line}"


NOW = 2_000_000_000


@pytest.mark.parametrize("age, days", [("5h", 0), ("3d", 3), ("3w", 21), ("2mo", 61), ("1y", 365), ("soon", None), ("", None)])
def test_the_age_column(age, days):
    [job] = speedyapply.parse(_list(age), SECTION, now=NOW)
    assert job.date_posted == (0 if days is None else NOW - days * 86400)


@pytest.mark.parametrize("text", [_list(header="| Company | Role | Location | Posting | Age |"), _list(row=False)])
def test_a_changed_or_empty_table_is_an_error(text):
    with pytest.raises(ValueError):
        speedyapply.parse(text, SECTION, now=NOW)


def test_jobs_still_in_the_queue_are_not_listed_to_apply_by_hand(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "REPORT_DIR", tmp_path)
    job = lambda i: {"id": i, "company": i, "title": "Intern", "url": f"https://x.example/{i}", "reason": ""}  # noqa: E731
    results = [(job("approval"), runner.Outcome("blocked", f"{reasons.NEEDS_APPROVAL}: a new question")),
               (job("limit"), runner.Outcome("blocked", f"{reasons.DAILY_LIMIT}: used up")),
               (job("halfway"), runner.Outcome("unfinished", "Stopped by you")),
               (job("byhand"), runner.Outcome("blocked", "A CAPTCHA"))]
    db = SimpleNamespace(rows=lambda *a, **k: [])
    text = daily.write_report(db, pipeline.FetchStats(), pipeline.ScreenStats(), results, [], datetime.now(timezone.utc), None,
                              mode="submit").read_text(encoding="utf-8")
    sections = {s.split("\n")[0]: s for s in text.split("\n## ")}
    by_hand = next(s for h, s in sections.items() if "Apply by hand" in h)
    queued = next((s for h, s in sections.items() if "Still in the queue" in h), "")
    assert "(ID `byhand`)" in by_hand
    for jid in ("approval", "limit", "halfway"):
        assert f"(ID `{jid}`)" in queued and f"(ID `{jid}`)" not in by_hand


# ---- 8. setup ----------------------------------------------------------------------------------------------------------------
@pytest.fixture
def home(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    for name in ("profile", "answers", "settings"):
        shutil.copyfile(REPO / f"config/{name}.example.yaml", tmp_path / f"config/{name}.yaml")
    shutil.copyfile(REPO / "config/answers.example.yaml", tmp_path / "config/answers.example.yaml")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    return tmp_path / "config"


HELD = re.compile(r"(?m)^  hold_companies:.*$")


@pytest.mark.parametrize("block", ['  hold_companies: ["Acme", "Globex"]', "  hold_companies:\n    - Acme\n    - Globex",
                                   "  hold_companies:\n  - Acme\n  - Globex"])
@pytest.mark.parametrize("typed, want", [("", ["Acme", "Globex"]), ("none", []), ("Initech, Umbrella", ["Initech", "Umbrella"])])
def test_the_never_apply_list_is_kept_emptied_or_replaced(home, monkeypatch, block, typed, want):
    path = home / "settings.yaml"
    text = path.read_text(encoding="utf-8")
    assert HELD.search(text)
    text = HELD.sub(lambda m: block + "\n  # a note that stays\n  kept_after: 7", text, count=1)
    path.write_text(text, encoding="utf-8")
    before = yaml.safe_load(text)
    [q] = [q for q in interview.questions() if q.file.name == "settings.yaml" and q.kind == "list?"]
    monkeypatch.setattr("builtins.input", lambda prompt: typed)
    interview.ask(q)
    after = path.read_text(encoding="utf-8")
    saved = yaml.safe_load(after)
    assert saved["applying"].pop("hold_companies") == want
    before["applying"].pop("hold_companies")
    assert saved == before and "# a note that stays" in after


def test_new_example_questions_are_added_once(home):
    path = home / "answers.yaml"
    entries = re.split(r"(?m)^(?=- match: )", path.read_text(encoding="utf-8"))
    ask_of = lambda e: yaml.safe_load(e)[0]["ask"]  # noqa: E731
    gone, skipped = entries[-1], entries[-2]
    mine = entries[1].replace("FILL_IN", '"mine"')
    skipped = "".join(f"# skipped: {line}\n" for line in skipped.strip().split("\n"))
    path.write_text("".join([entries[0], mine, *entries[2:-2], skipped]), encoding="utf-8")
    assert interview._new_questions(path) == 1
    text = path.read_text(encoding="utf-8")
    asks = [e["ask"] for e in yaml.safe_load(text)]
    assert asks.count(ask_of(gone)) == 1 and ask_of(entries[-2]) not in asks and "mine" in text
    assert interview._new_questions(path) == 0 and path.read_text(encoding="utf-8") == text


def test_two_companies_asking_the_same_thing_can_both_be_confirmed(_data):
    label = "Are you authorized to work lawfully in the country for the position in which you are applying?"
    ids = [approvals.propose(f(label, options=YN), company, "Intern", str(n), "", "none")
           for n, company in enumerate(("Acme", "Globex"))]
    path = _data / "in.json"
    path.write_text(json.dumps([{"id": i, "answer": "saved", "scope": "general"} for i in ids]), encoding="utf-8")
    assert dashboard.take(path, ask=lambda prompt: "yes") == (2, 0)
    assert approvals.pending() == []


# ---- 9. school search and the emailed code ---------------------------------------------------------------------------------
def _search(monkeypatch, label, value, offered):
    tried = []

    def once(page, field, term, school, seen):
        tried.append(term)
        seen.extend(offered)
        return f"{reasons.NO_OPTION}: not in the list"
    monkeypatch.setattr(forms, "_fill_combobox_once", once)
    page = SimpleNamespace(keyboard=SimpleNamespace(press=lambda key: None), wait_for_timeout=lambda ms: None)
    return forms._fill_combobox(page, f(label, "combobox"), value), tried


@pytest.mark.parametrize("offered, tries", [([], 2), (["Example Institute of Art"], 1)])
def test_a_school_that_is_not_found_never_becomes_other(monkeypatch, offered, tries):
    err, tried = _search(monkeypatch, "School", "University of Michigan", offered)
    assert err and tried == ["University of Michigan"] * tries


def test_a_major_may_still_use_its_broader_field(monkeypatch):
    _, tried = _search(monkeypatch, "Field of Study", "Artificial Intelligence", ["History"])
    assert tried[1] == "Computer Science"


def _snap(*fields, prompts=0):
    snap = forms.Snapshot.__new__(forms.Snapshot)
    snap.__dict__.update(fields=list(fields), buttons=[], errors=[], captcha=False, url="about:blank", title="", text="", frames=[],
                         code_prompts=prompts)
    return snap


@pytest.mark.parametrize("label, new_box, before_says, after_says, needed", [
    ("Security code", True, 0, 1, True), ("", True, 0, 1, True), ("Verification code", True, 1, 1, True),
    ("Search", True, 1, 1, False), ("Security code", False, 0, 1, False)])
def test_an_emailed_code_is_asked_only_by_a_new_box(label, new_box, before_says, after_says, needed):
    old = f("First name", "text", ident="a")
    after = _snap(old, *([f(label, "text", ident="b")] if new_box else []), prompts=after_says)
    # the words "security code" are on the page either way, as in a job description
    page = SimpleNamespace(get_by_text=lambda pattern: SimpleNamespace(count=lambda: 1))
    assert adapters.Greenhouse().email_code_needed(page, after, _snap(old, prompts=before_says)) is needed


# ---- 10. the final check -----------------------------------------------------------------------------------------------------
def _ctx(llm, **kw):
    base = dict(llm=llm, profile=config.profile(), row=None, corrections={}, audit_rounds=0, seen=[], field_options={},
                audit_settled={}, resume_path=None, resume_sha256="", mode="dry_run")
    return SimpleNamespace(**{**base, **kw})


def _final(monkeypatch, fields, ctx, qa, text=""):
    monkeypatch.setattr(forms, "snapshot", lambda page, root: _snap(*fields))
    monkeypatch.setattr(forms, "missing_required", lambda fields: [])
    monkeypatch.setattr(audit, "_file_problems", lambda *a: [])
    page = SimpleNamespace(locator=lambda s: SimpleNamespace(inner_text=lambda: text))
    runner._final_audit(page, SimpleNamespace(relevant=lambda f: True, root=None), ctx, qa, lambda tag: None)


def _entered(label, value, nth=0):
    return {"label": label, "kind": "text", "value": value, "nth": nth, "error": None}


def _kept_pick(llm):
    """Entry 1: the list had no "Artificial Intelligence", so the closest pick was kept."""
    ctx = _ctx(llm, corrections={("field of study", 0): "Artificial Intelligence"})
    ctx.audit_settled[audit.settled_key("Field of Study", 0, "Computer Science") if hasattr(audit, "settled_key")
                      else ("field of study", "Computer Science")] = True
    return ctx


def test_a_kept_pick_does_not_switch_the_models_check_off(monkeypatch):
    llm = _Model({"ok": False, "problems": [{"item": 1, "field": "Job Title", "shown": "Chief Executive Officer", "expected": "Intern"}]})
    fields = [f("Field of Study", "text", ident="a", value="Computer Science"),
              f("Job Title", "text", ident="b", value="Chief Executive Officer")]
    with pytest.raises(runner.Failed, match="Job Title"):
        _final(monkeypatch, fields, _kept_pick(llm), [_entered("Job Title", "Chief Executive Officer")])
    assert llm.prompts


def test_a_kept_pick_does_not_hide_the_second_entry(monkeypatch):
    fields = [f("Field of Study", "text", ident="a", value="Computer Science"),
              f("Field of Study", "text", ident="b", value="Computer Science", nth=1)]
    corrected = []
    monkeypatch.setattr(audit, "fix_here", lambda page, items, problems, *a: corrected.extend(problems) or False)
    with pytest.raises(runner.Failed):
        _final(monkeypatch, fields, _kept_pick(_Model({"ok": True})), [_entered("Field of Study", "Mathematics", nth=1)])
    assert [(p.nth, p.fix) for p in corrected] == [(1, "Mathematics")]


def test_the_records_of_an_earlier_page_show_the_value_after_a_correction(monkeypatch):
    field = f("School or University", "text", value="Wrong U")
    ctx = _ctx(_Model(), seen=[dict(field)])
    monkeypatch.setattr(forms, "snapshot", lambda page, root: _snap(dict(field)))
    monkeypatch.setattr(forms, "fill_field", lambda page, f, value, resolve: field.update(value=value))
    monkeypatch.setattr(forms, "page_signature", lambda page: page.turns)
    page = SimpleNamespace(turns=0, keyboard=SimpleNamespace(press=lambda key: None), wait_for_timeout=lambda ms: None)

    def click(page, button, *a):
        page.turns += 1
    monkeypatch.setattr(runner, "_click", click)
    adapter = SimpleNamespace(root=None, relevant=lambda f: True, back_button=lambda s: {"text": "Back"},
                              next_button=lambda s: {"text": "Next"}, submit_button=lambda s: {"text": "Submit"})
    problem = audit.Problem("School or University", "Wrong U", "University of Michigan", "University of Michigan", None, 0)
    assert runner._fix_on_earlier_pages(page, adapter, [problem], lambda tag: None, {}, ctx)
    assert ctx.seen[0]["value"] == "University of Michigan"


@pytest.mark.parametrize("claim, ticked", [
    ("my family members do not work here", False), ("no relative of mine is employed here", False), ("my current employer agrees", False),
    ("my non-compete has ended", False), ("my personal data will be stored for two years", True), ("my application data may be kept", True)])
def test_a_claim_without_i_beside_a_policy_is_not_agreed_to(claim, ticked):
    field = {"label": f"I have read and accept the privacy policy and that {claim}", "kind": "checkbox_single", "options": []}
    assert (legal.policy_agreement(field, {}, {}) is not None) is ticked


def test_automated_calls_about_the_application_are_the_same_consent():
    field = {"label": "I consent to receive automated calls from Acme about my application", "kind": "checkbox_single", "options": [], "required": True}
    assert legal.consent_answer(field, "Acme") is not None
    assert legal.consent_answer({**field, "label": field["label"] + " and its marketing partners"}, "Acme") is None


@pytest.mark.parametrize("extra, agreed", [
    ("", True), (" I was never subsequently convicted.", False), (" I will subsequently repay any costs.", False),
    (" If later selected, I will relocate.", False), (" I authorize Acme to contact my references.", False)])
def test_my_answers_are_true_may_name_what_happens_to_someone_already_hired(extra, agreed):
    label = ("I certify that my answers to Acme on this form are correct to the best of my knowledge, and I understand that any omissions may "
             "lead to disqualification or, if subsequently employed or later selected, my dismissal." + extra)
    field = {"label": label, "kind": "combobox", "options": ["Yes", "No"], "required": True}
    assert (legal.consent_answer(field, "Acme") == "Yes") is agreed


# made up in the usual shape of this notice; the real ones are longer
E_RECORDS = ("ELECTRONIC RECORD AND SIGNATURE DISCLOSURE From time to time, Example Robotics may provide you with notices, authorizations and other "
             "documents. If you agree to this Electronic Record and Signature Disclosure, please confirm by providing your signature below. To get "
             "paper copies, email us your full name, mailing address and telephone number. By signing your name below, you confirm that you can read "
             "this disclosure and that, until you withdraw your consent, you consent to receive through electronic means documents from Example Robotics.")


@pytest.mark.parametrize("kind, options, want", [("text", (), "NAME"), ("checkbox_single", (), True), ("radio", ("I agree", "I do not agree"), "I agree")])
def test_electronic_documents_are_agreed_to_and_signed_with_the_profile_name(monkeypatch, kind, options, want):
    name = config.profile()["name"]
    want = f"{name['first']} {name['last']}" if want == "NAME" else want
    field = f(E_RECORDS, kind, options)
    assert _plan([field]).ask, "without applying.accept_policies it waits"
    _accept_policies(monkeypatch)
    plan = _plan([field])
    assert [i.value for i in plan.items] == [want] and not plan.ask and not plan.conflicts
    assert not audit.rule_problems([{**field, "value": "checked" if want is True else want}], config.profile(), ROW)


@pytest.mark.parametrize("more", [
    "You also authorize a background check.", "You waive your right to a jury trial.", "You agree to repay any signing bonus.",
    "I am a U.S. citizen.", "You certify that you have no convictions.", "You consent to receive text messages."])
def test_nothing_else_is_signed_along_with_it(monkeypatch, more):
    _accept_policies(monkeypatch)
    plan = _plan([f(f"{E_RECORDS} {more}", "text")])
    assert not plan.items and plan.ask


def test_other_signature_boxes_and_optional_ones_are_left_alone():
    profile = config.profile()
    assert legal.electronic_records(f("Signature", "text"), profile) is None
    assert legal.electronic_records(f("Please sign the offer electronically by typing your name", "text"), profile) is None
    assert legal.electronic_records(f(E_RECORDS, "text", required=False), profile) is None
    assert legal.electronic_records(f(E_RECORDS, "text"), {"name": {"first": "Alex", "last": ""}}) is None


@pytest.mark.parametrize("place, sign", [
    ("LA", True), ("DC", True), (" DC ", True), ("LAX warehouse, Mexico", False), ("LA warehouse, Mexico", False), ("Delhi", None), ("New Delhi", False),
    ("LAX", None), ("la", None), ("La Paz", None)])
def test_short_names_of_us_cities_count_only_alone(place, sign):
    assert rules.us_sign(place) is sign


def test_a_job_in_la_is_a_us_job():
    assert meaning._in_us({"locations": '["LA"]'}) and meaning._in_us({"locations": '["Remote", "DC"]'})
    assert not meaning._in_us({"locations": '["Delhi"]'}) and not meaning._in_us({"locations": '["LAX warehouse, Mexico"]'})
