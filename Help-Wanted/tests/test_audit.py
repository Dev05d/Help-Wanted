"""Pre-submit check: read back what the page shows, compare with the facts, correct what can be corrected."""
from types import SimpleNamespace

import pytest

from jobagent import config
from jobagent.apply import audit
from jobagent.apply.adapters import Adapter, Failed, Greenhouse, sections_on_page
from jobagent.apply.forms import Snapshot

ROW = {"company": "Example Robotics", "title": "Intern", "resume": "SWE"}


def _f(i, kind, label, value, **kw):
    return {"id": f"f{i}", "kind": kind, "label": label, "value": value, "required": True, "nth": 0, "options": [], **kw}


def test_rules_catch_the_wrong_phone_country():
    profile = config.profile()
    dial = ["China +86", "United States +1", "Canada +1"]
    bad = [_f(0, "select", "Country", "China +86", options=dial), _f(1, "tel", "Phone", "0555 010 0199"),
           _f(2, "email", "Email", "someone@else.com"), _f(3, "text", "First Name", "Alex")]
    problems = audit.rule_problems(bad, profile, ROW)
    assert [(p.item, p.fix) for p in problems] == [(0, "United States +1"), (1, profile["contact"]["phone"]),
                                                   (2, profile["contact"]["email"])]
    good = [_f(0, "select", "Country", "United States +1", options=dial), _f(1, "tel", "Phone", "+1 555-010-0199"),
            _f(2, "combobox", "Country", "+1"), _f(3, "email", "Email", profile["contact"]["email"])]
    assert audit.rule_problems(good, profile, ROW) == []
    assert audit.rule_problems([_f(0, "combobox", "Country", "Canada +1")], profile, ROW)[0].fix == "United States"


def test_judge_maps_problems_to_fields():
    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            assert "[1] Education 1 — End date year (text, required) = 2027" in user and "Applicant facts" in system
            return {"ok": False, "problems": [{"item": 1, "field": "Education 1 — End date year", "shown": "2027",
                                               "expected": "2028", "fix": "2028"},
                                              {"item": None, "field": "Work Experience 1 — From", "shown": "07/2025",
                                               "expected": "07/2026", "fix": "07/2026"}]}
    items = [_f(0, "text", "Education 1 — School", "University of Michigan"), _f(1, "text", "Education 1 — End date year", "2027")]
    qa = [{"label": "Education 1 — End date year", "kind": "text", "value": "2028"}]
    got = audit.judge(FakeLLM(), config.profile(), ROW, items, "", qa)
    assert [(p.item, p.field, p.fix) for p in got] == [(1, "Education 1 — End date year", "2028"),
                                                       (None, "Work Experience 1 — From", None)]   # not ours: stop


def test_corrections_are_used_on_refill():
    ctx = SimpleNamespace(corrections={})
    audit.remember(ctx, [audit.Problem("Work Experience 1 — From", "07/2025", "07/2026", "07/2026"),
                         audit.Problem("Start date month", "May", "July", "July", item=3, nth=2)])
    assert audit.correction(ctx, {"label": "Work Experience 1 — From", "nth": 0}) == "07/2026"
    assert audit.correction(ctx, {"label": "Start date month", "nth": 2}) == "July"
    assert audit.correction(ctx, {"label": "Start date month", "nth": 0}) is None   # another entry's month


PAGE = """<form id="f"><label for="c">Country</label>
<select id="c"><option></option><option>China +86</option><option>United States +1</option></select>
<label for="p">Phone</label><input id="p" type="tel" value="(555) 010-0199">
<label for="s">Will you now or in the future require sponsorship?</label>
<select id="s"><option></option><option>Yes</option><option selected>No</option></select></form>"""


def test_final_audit_fixes_the_page_then_passes():
    from playwright.sync_api import sync_playwright
    from jobagent.apply.runner import _final_audit

    class FakeLLM:
        calls = 0

        def json_chat(self, system, user, max_tokens):
            FakeLLM.calls += 1   # never: this page has contact fields only, which code checks
            return {"ok": True, "problems": []}

    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content(PAGE)
        page.select_option("#c", label="China +86")
        adapter, qa, shots = Adapter(), [], []
        adapter.root = "#f"
        ctx = SimpleNamespace(llm=FakeLLM(), profile=config.profile(), row=ROW, corrections={}, audit_rounds=0,
                              audit_settled={})
        _final_audit(page, adapter, ctx, qa, shots.append)   # returns: passed after the fix
        assert page.eval_on_selector("#c", "e => e.options[e.selectedIndex].text") == "United States +1"
        assert ctx.corrections and FakeLLM.calls == 0 and qa[-1]["value"] == "passed" and not shots

        page.select_option("#c", label="China +86")   # keeps coming back wrong: give up, never submit
        ctx.audit_rounds = audit.MAX_ROUNDS
        try:
            _final_audit(page, adapter, ctx, qa, shots.append)
            raise AssertionError("should not pass")
        except Failed as e:
            assert "Pre-submit check failed, not submitted" in str(e) and shots == ["before-submit"]
        b.close()


def test_greenhouse_unrecognized_section_blocks_submission(monkeypatch):
    snap = Snapshot([_f(0, "text", "Company name", "Acme Cloud"), _f(1, "text", "Title", "AI Engineer Intern"),
                     _f(2, "text", "Why us?", "")], [], [], False, "", "", "", [])
    assert sections_on_page(snap) == {"work"}
    page = SimpleNamespace(evaluate=lambda js, arg: {"edu": 0, "work": 0})   # the counter sees no blocks at all
    ctx = SimpleNamespace(row={"resume": "SWE"})
    problems = Greenhouse().check(page, snap, ctx)
    assert any("structure isn't recognized" in p for p in problems)


def test_judge_cannot_override_fixed_rules_or_guess_fields():
    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            assert "Work Experience 1 — Job Title = AI Engineer Intern" in user
            return {"ok": False, "problems": [
                {"item": None, "field": "I have a preferred name", "shown": "No", "expected": "Yes", "fix": "Yes"},
                {"item": None, "field": "Phone Number", "shown": "+86 0555 010 0199", "expected": "+1", "fix": "+1"},
                {"item": None, "field": "Job Title", "shown": "AI Engineer Intern Seattle", "expected": "AI Engineer Intern",
                 "fix": "AI Engineer Intern"},
                {"item": None, "field": "Work Experience 1 — Job Title", "shown": "AI Engineer Intern Seattle",
                 "expected": "AI Engineer Intern", "fix": "AI Engineer Intern"}]}
    qa = [{"label": "I have a preferred name", "kind": "checkbox_single", "value": "unchecked"},
          {"label": "Phone Number", "kind": "tel", "value": "(555) 010-0199"},
          {"label": "Work Experience 1 — Job Title", "kind": "text", "value": "AI Engineer Intern"}]
    profile = config.profile()
    got = {p.field: p.fix for p in audit.judge(FakeLLM(), profile, ROW, [], "Review\\nMy Information ...", qa)}
    assert "I have a preferred name" not in got                 # intentionally unchecked: the judge was wrong
    assert "Phone Number" not in got                            # never shown to the judge: code compares it
    assert got["Job Title"] is None                              # which entry? don't guess: stop instead
    assert got["Work Experience 1 — Job Title"] == "AI Engineer Intern"



def test_duplicate_labels_are_told_apart():
    # Nissan (2026-10-31): a fix for "Field of Study" landed in the master's entry instead of the bachelor's
    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            assert "- Field of Study #1 = Computer Science" in user and "- Field of Study #2 = Artificial Intelligence" in user
            return {"ok": False, "problems": [
                {"item": None, "field": "Field of Study #2", "shown": "Robotics", "expected": "Artificial Intelligence",
                 "fix": "Artificial Intelligence"},
                {"item": None, "field": "Field of Study", "shown": "x", "expected": "y", "fix": "y"}]}
    qa = [{"label": "Field of Study", "kind": "combobox", "value": "Computer Science", "nth": 0},
          {"label": "Field of Study", "kind": "combobox", "value": "Artificial Intelligence", "nth": 1}]
    got = audit.judge(FakeLLM(), config.profile(), ROW, [], "Review", qa)
    assert [(p.field, p.nth, p.fix) for p in got] == [("Field of Study", 1, "Artificial Intelligence"),
                                                      ("Field of Study", None, None)]   # ambiguous: stop, don't guess


WORKDAY = """<form id="f"><h2>{title}</h2>{body}
<button type="button" onclick="go({back})">Back</button>{next}</form>"""


def test_review_page_fixes_go_back_to_that_page_only():
    """Review shows a wrong job title: go back to My Experience, change only that field, Next back to Review."""
    from playwright.sync_api import sync_playwright
    from jobagent.apply.runner import _fix_on_earlier_pages
    pages = {
        0: WORKDAY.format(title="My Information", back=0, next='<button type="button" data-automation-id="pageFooterNextButton" onclick="go(1)">Save and Continue</button>',
                          body='<label for="n">Legal Name</label><input id="n" value="Alex Rivera">'),
        1: WORKDAY.format(title="My Experience", back=0, next='<button type="button" data-automation-id="pageFooterNextButton" onclick="go(2)">Save and Continue</button>',
                          body='<label for="t">Work Experience 1 — Job Title</label><input id="t" value="AI Engineer Intern Seattle">'
                               '<label for="d">Work Experience 1 — Role Description</label><input id="d" value="untouched">'),
        2: WORKDAY.format(title="Review", back=1, next='<button type="button" data-automation-id="pageFooterNextButton">Submit</button>', body="<p>Review</p>"),
    }
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content("<div id='app'></div>")
        page.evaluate("""(pages) => {
          window.store = {t: 'AI Engineer Intern Seattle'};
          window.go = (n) => { const t = document.getElementById('t'); if (t) store.t = t.value;
            document.getElementById('app').innerHTML = pages[n];
            const t2 = document.getElementById('t'); if (t2) t2.value = store.t; };
          go(2); }""", {str(k): v for k, v in pages.items()})
        from jobagent.apply.adapters import Workday
        adapter = Workday()
        adapter.root = "#f"
        fixed = _fix_on_earlier_pages(page, adapter, [audit.Problem("Work Experience 1 — Job Title", "AI Engineer Intern Seattle",
                                                                    "AI Engineer Intern", "AI Engineer Intern")])
        assert fixed and page.inner_text("h2") == "Review"
        assert page.evaluate("store.t") == "AI Engineer Intern"
        b.close()


def test_prefilled_fields_can_be_fixed_too():
    # Nissan: Workday's parser pre-filled "AI Engineer Intern Seattle"; the planner kept it, so it isn't in qa
    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            assert "- Work Experience 1 — Job Title = AI Engineer Intern Seattle" in user
            return {"ok": False, "problems": [{"item": None, "field": "Work Experience 1 — Job Title",
                                               "shown": "AI Engineer Intern Seattle", "expected": "AI Engineer Intern",
                                               "fix": "AI Engineer Intern"}]}
    seen = [{"label": "Work Experience 1 — Job Title", "kind": "text", "nth": 0, "value": "AI Engineer Intern Seattle"}]
    got = audit.judge(FakeLLM(), config.profile(), ROW, [], "Review", [], seen)
    assert [(p.field, p.fix) for p in got] == [("Work Experience 1 — Job Title", None)]   # the judge's words aren't typed


def test_workday_skips_skills_and_steps_are_told_apart():
    from playwright.sync_api import sync_playwright
    from jobagent.apply.answers import _deterministic
    from jobagent.apply.forms import page_signature
    f = {"id": "s", "kind": "combobox", "prompt": True, "label": "Type to Add Skills", "value": "", "required": False}
    assert _deterministic(f, config.profile(), {"resume": "SWE", "ats": "workday"}).value == ""      # left alone
    assert _deterministic({**f, "required": True}, config.profile(), {"resume": "SWE", "ats": "workday"}).value.count(",") == 2
    assert _deterministic(f, config.profile(), {"resume": "SWE", "ats": "greenhouse"}).value.count(",") > 5
    with sync_playwright() as p:  # same URL, same job-title header: only the step heading changes
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content('<h1 data-automation-id="pageHeaderTitleText">Intern</h1><div data-automation-id="applyFlowPage"><h2>My Experience</h2></div>')
        one = page_signature(page)
        page.evaluate("document.querySelector('h2').innerText = 'Application Questions 1 of 2'")
        assert page_signature(page) != one
        b.close()


def test_glued_location_is_cut_from_job_titles():
    from jobagent.apply.answers import _deterministic
    row = {"resume": "Cyber", "ats": "workday"}
    f = lambda v: {"id": "t", "kind": "text", "label": "Work Experience 2 — Job Title", "value": v}  # noqa: E731
    assert _deterministic(f("Technology Consultant Trainee Toronto"), config.profile(), row).value == "Technology Consultant Trainee"
    assert _deterministic(f("Technology Consultant Trainee"), config.profile(), row) is None   # already right
    assert _deterministic(f("Senior Engineer Toronto"), config.profile(), row) is None       # not a resume title


def test_judge_sees_options_of_earlier_dropdowns():
    degrees = ["Select One"] + [f"Certificate {i}" for i in range(40)] + ["Bachelor of Engineering", "Bachelor of Science (B.S.)"]
    hint = audit._options_hint("Bachelor of Science (B.S.)", degrees)
    assert "Bachelor of Engineering" in hint and "Certificate 3" not in hint and "Select One" not in hint
    assert audit._options_hint("Yes", ["Select One", "Yes", "No"]) == "   (options: Yes | No)"


def test_education_degree_follows_the_school_shown():
    from jobagent.apply.answers import _education_by_school
    opts = ["Select One", "Bachelor of Science (B.S.)", "Master of Science (M.S.)", "Doctor of Philosophy (Ph.D.)"]
    fields = [  # Workday listed the bachelor's school first and the planner gave it the Master's (Regeneron, 2026-10-31)
        {"id": "s1", "kind": "combobox", "label": "Education 1 — School or University", "value": "University of Toronto"},
        {"id": "d1", "kind": "combobox", "label": "Education 1 — Degree", "value": "Master of Science (M.S.)", "options": opts},
        {"id": "f1", "kind": "combobox", "prompt": True, "label": "Field of Study", "nth": 0, "value": "Computer Science"},
        {"id": "s2", "kind": "combobox", "label": "Education 2 — School or University", "value": "The University of Michigan"},
        {"id": "d2", "kind": "combobox", "label": "Education 2 — Degree", "value": "Master of Science (M.S.)", "options": opts},
        {"id": "f2", "kind": "combobox", "prompt": True, "label": "Field of Study", "nth": 1, "value": "Computer and Information Science"},
    ]
    got = {k: v.value for k, v in _education_by_school(fields, {"resume": "Cyber"}).items()}
    assert got == {"d1": "Bachelor of Science (B.S.)"}   # an existing major stays; the master's entry is already right


def test_middle_name_is_cleared():
    from jobagent.apply.answers import _deterministic
    f = {"id": "m", "kind": "text", "label": "Middle Name", "value": "Alex"}
    it = _deterministic(f, config.profile(), ROW)
    assert it.value == "" and it.basis == "clear"
    assert _deterministic({**f, "value": ""}, config.profile(), ROW).basis == "default"

    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            return {"ok": False, "problems": [{"item": 0, "field": "Middle Name", "shown": "Alex", "expected": "", "fix": ""}]}
    other = _f(1, "text", "Favourite language", "C")
    got = audit.judge(FakeLLM(), config.profile(), ROW, [f, other], "", [])
    assert [(p.fix, p.item) for p in got] == [("", 0)]   # clearing is a fix, not "can't tell"


def test_rule_values_are_compared_exactly():
    assert not audit._agrees("Alex Rivera", "Alex Alex Rivera")
    assert audit._agrees("Alex Rivera", "alex  rivera")
    assert audit._agrees("United States +1", "+1") and not audit._agrees("United States +1", "China +86")
    assert audit._agrees("(555) 010-0199", "+1 555 010 0199") and not audit._agrees("(555) 010-0199", "0555 010 0199")


def test_experience_follows_the_company_shown():
    from jobagent.apply.answers import _experience_by_company
    import yaml
    jobs = yaml.safe_load(open(config.ROOT / "config/resumes/SWE.yaml"))["experience"]
    fields = [
        {"id": "c1", "kind": "text", "label": "Work Experience 1 — Company", "value": "ACME CLOUD"},
        {"id": "t1", "kind": "text", "label": "Work Experience 1 — Job Title", "value": "AI Engineer Intern"},
        {"id": "d1", "kind": "textarea", "label": "Work Experience 1 — Role Description",
         "value": "Software Development) Seattle\n• " + jobs[0]["bullets"][0]},
        {"id": "c2", "kind": "text", "label": "Work Experience 2 — Company", "value": "Globex— Advisory"},
        {"id": "t2", "kind": "text", "label": "Work Experience 2 — Job Title", "value": jobs[1]["title"]},
        {"id": "d2", "kind": "textarea", "label": "Work Experience 2 — Role Description",
         "value": "\n".join("• " + b for b in jobs[1]["bullets"])},
    ]
    got = _experience_by_company(fields, {"resume": "SWE"})
    assert set(got) == {"t1", "d1"}                            # Globex's entry is already right
    assert got["t1"].value == jobs[0]["title"] and got["d1"].value.startswith("• " + jobs[0]["bullets"][0][:20])


def test_degree_levels_match_abbreviation_only_lists():
    from jobagent.apply.forms import best_option
    wawa = ["Select One", "Certificate", "DCS", "GED", "HS", "A.A.", "B.A.", "B.S.", "M.A.", "M.S.", "MBA", "JD", "PhD", "No Degree"]
    assert best_option("Bachelor's degree", wawa) == "B.S." and best_option("Master's Degree", wawa) == "M.S."
    assert best_option("Bachelor of Engineering", wawa + ["B.E."]) == "B.E."
    assert best_option("Bachelor's degree", wawa, fuzzy=False) is None   # strict checks stay strict
    assert best_option("Bachelor's degree", ["Masters Degree", "Bachelors Degree"]) == "Bachelors Degree"
    assert best_option("Master of Science", ["Bachelor of Science"]) is None
    assert best_option("Bachelor of Engineering", ["B.S.", "B.A.", "B.E/B.Tech", "M.S."]) == "B.E/B.Tech"   # Elanco


def test_degree_rule_never_picks_another_field():
    from jobagent.apply.answers import _education_by_school
    jj = ["Select One", "Masters Degree or Equivalent", "Master of Science in Medicine or Surgery (MSc, MS, MSurg)",
          "University/Bachelors Degree or Equivalent"]
    fields = [{"id": "s1", "kind": "combobox", "label": "Education 1 — School or University", "value": "University of Michigan"},
              {"id": "d1", "kind": "combobox", "label": "Education 1 — Degree", "value": "Masters Degree or Equivalent", "options": jj}]
    assert _education_by_school(fields, {"resume": "Cyber"}) == {}   # already a master's: keep it
    fields[1]["options"] = jj + ["Master of Science (M.S.)"]
    assert _education_by_school(fields, {"resume": "Cyber"})["d1"].value == "Master of Science (M.S.)"


def test_bachelor_of_engineering_takes_bs_from_an_abbreviation_list():
    # Salesforce (2026-11-13): "GED / HS / AA / BA / BS / …" with no B.E.; the planner's "B.Eng." failed, the retry
    # reads the options and asks this rule, which must take BS (a science degree), never BA
    from jobagent.apply.answers import _education_by_school
    sf = ["Select One", "GED", "HS", "AA", "BA", "BS", "MA", "MS", "MBA", "PhD"]
    fields = [{"id": "s1", "kind": "text", "label": "Education 1 — School or University", "value": "University of Michigan"},
              {"id": "d1", "kind": "combobox", "label": "Education 1 — Degree", "value": "MS", "options": sf},
              {"id": "s2", "kind": "text", "label": "Education 2 — School or University", "value": "University of Toronto"},
              {"id": "d2", "kind": "combobox", "label": "Education 2 — Degree", "value": "", "options": sf}]
    got = _education_by_school(fields, {"resume": "Cyber"})
    assert {k: v.value for k, v in got.items()} == {"d2": "BS"}   # the master's already holds MS


def test_judge_never_rewrites_application_questions():
    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            return {"ok": False, "problems": [
                {"item": None, "field": "Master Required", "shown": "Master", "expected": "Bachelor's", "fix": "Bachelor's degree"},
                {"item": None, "field": "Education 2 — Degree", "shown": "B.S.", "expected": "B.E/B.Tech", "fix": "B.E/B.Tech"}]}
    seen = [{"label": "Master Required", "kind": "combobox", "nth": 0, "value": "Master"},
            {"label": "Education 2 — Degree", "kind": "combobox", "nth": 0, "value": "B.S."}]
    got = {p.field: p.fix for p in audit.judge(FakeLLM(), config.profile(), ROW, [], "Review", [], seen)}
    assert got == {"Master Required": None, "Education 2 — Degree": None}   # nothing the program entered: stop


def test_your_education_headings_are_entries():
    # RBC: "Your Education 1" / "Your Work Experience 2" headings
    from playwright.sync_api import sync_playwright
    from jobagent.apply import forms
    from jobagent.apply.adapters import _ENTRIES_JS
    html = """<form id="f"><h3>Your Education</h3><div><h4>Your Education 1</h4>
      <label for="s">School or University</label><input id="s" value="The University of Michigan"></div>
      <div><h4>Your Education 2</h4><label for="t">School or University</label><input id="t" value="UofT">
      <button type="button">Delete</button></div><button type="button">Add Another</button></form>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content(html)
        labels = [f["label"] for f in forms.snapshot(page, "#f").fields]
        assert labels == ["Education 1 — School or University", "Education 2 — School or University"]
        assert page.evaluate(_ENTRIES_JS, None) == {"edu": 1}   # one Delete button: entry 1 has none
        b.close()



def test_work_or_other_experience_headings_are_entries():
    # Jabil's Workday: "Work or Other Experience" with entries "Work or Other Experience 5". Unrecognized, the parser's
    # extra entry (a project read as a job) wasn't deleted and its empty Job Title / From / To sent the job to you
    from playwright.sync_api import sync_playwright
    from jobagent.apply import forms
    from jobagent.apply.adapters import _ENTRIES_JS
    from jobagent.apply.audit import missing_entries
    html = """<form id="f"><h3>Work or Other Experience</h3><div><h4>Work or Other Experience 1</h4>
      <label for="a">Job Title</label><input id="a" value="AI Engineer Intern"><button type="button">Delete</button></div>
      <div><h4>Work or Other Experience 2</h4><label for="b">Job Title</label><input id="b" value="Medical-Assistant">
      <button type="button">Delete</button></div><button type="button">Add Another</button></form>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content(html)
        labels = [f["label"] for f in forms.snapshot(page, "#f").fields]
        assert labels == ["Work Experience 1 — Job Title", "Work Experience 2 — Job Title"]
        assert page.evaluate(_ENTRIES_JS, None) == {"work": 2}
        b.close()
    text = "Work or Other Experience\nWork or Other Experience 1\nJob Title\nAI Engineer Intern\n"
    assert [p.field for p in missing_entries(text, {"work": 2})] == ["work experience entry count"]


def test_optional_and_required_tags_in_section_headings():
    # Salesforce's Workday (2026-11-13): "Work History (Optional)" / "Education (Required)", entries "Work History
    # (Optional) 5". Unrecognized, the parser's extra entry (a project read as a job) kept its empty From / To
    from playwright.sync_api import sync_playwright
    from jobagent.apply import forms
    from jobagent.apply.adapters import _ENTRIES_JS
    from jobagent.apply.audit import missing_entries
    html = """<form id="f"><h3>Work History (Optional)</h3>
      <div><h4>Work History (Optional) 1</h4><label for="a">Company</label><input id="a" value="Acme">
      <button type="button">Delete</button></div>
      <div><h4>Work History (Optional) 2</h4><label for="b">Company</label><input id="b" value="">
      <button type="button" onclick="this.parentElement.remove()">Delete</button></div>
      <button type="button">Add Another</button>
      <h3>Education (Required)</h3><div><h4>Education (Required) 1</h4>
      <label for="s">School or University</label><input id="s" value="State University"></div></form>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content(html)
        labels = [f["label"] for f in forms.snapshot(page, "#f").fields]
        assert labels == ["Work Experience 1 — Company", "Work Experience 2 — Company",
                          "Education 1 — School or University"]
        assert page.evaluate(_ENTRIES_JS, None) == {"work": 2, "edu": 0}
        assert page.evaluate(_ENTRIES_JS, "work") is True       # deletes the last work entry
        assert page.evaluate(_ENTRIES_JS, None) == {"work": 1, "edu": 0}
        b.close()
    text = "Work History (Optional)\nWork History (Optional) 1\nCompany\nAcme\nEducation (Required)\n"
    assert [p.field for p in missing_entries(text, {"work": 2})] == ["work experience entry count"]


@pytest.mark.parametrize("offered, picked", [
    (["Salem, MA, USA", "Salem, OR, USA"], "Salem, OR, USA"), (["Salem, MA, USA"], "")])
def test_lever_never_picks_the_same_city_in_another_state(offered, picked):
    from playwright.sync_api import sync_playwright
    from jobagent.apply.adapters import pick_lever_location
    rows = "".join(f'<div class="dropdown-location">{o}</div>' for o in offered)
    html = f"""<input id="location-input"><input type="hidden" id="selected-location" value="">{rows}<script>
      document.querySelectorAll('.dropdown-location').forEach((d) => d.onclick = () => {{
        document.getElementById('location-input').value = d.innerText;
        document.getElementById('selected-location').value = d.innerText; }});</script>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content(html)
        assert pick_lever_location(page, {"contact": {"address": {"city": "Salem", "state": "Oregon"}}}) is bool(picked)
        assert page.input_value("#selected-location") == page.input_value("#location-input") == picked
        b.close()


def test_lever_location_is_picked_from_its_suggestions():
    # Lever keeps only a picked suggestion (hidden selectedLocation); typed text alone failed five times
    from playwright.sync_api import sync_playwright
    from jobagent.apply.adapters import pick_lever_location
    html = """<input id="location-input" name="location" required><input type="hidden" id="selected-location" value="">
      <div class="dropdown-results"></div>
      <script>
        const box = document.getElementById('location-input'), res = document.querySelector('.dropdown-results');
        box.addEventListener('input', () => {
          res.innerHTML = box.value.length > 3 ? '<div class="dropdown-location">Chicago, IL, USA</div>' : '';
          const hit = res.querySelector('.dropdown-location');
          if (hit) hit.onclick = () => { box.value = hit.innerText;
            document.getElementById('selected-location').value = '{"name":"Chicago, IL, USA"}'; res.innerHTML = ''; };
        });
      </script>"""
    profile = {"contact": {"address": {"city": "Chicago", "state": "Illinois"}}}
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content(html)
        page.fill("#location-input", "Chicago, Illinois, United States")   # what the planner typed
        assert pick_lever_location(page, profile) is True
        assert page.input_value("#location-input") == "Chicago, IL, USA"
        assert pick_lever_location(page, profile) is False                  # already picked: left alone
        b.close()

def test_listed_countries_are_left_to_legal_and_only_a_plain_f1_is_taken():
    from jobagent.apply.answers import _deterministic
    hp = ("Please indicate if you are a citizen or permanent resident of ONE OR MORE of the countries listed below. The "
          "countries are: Armenia, China (People's Republic of China), Cuba, Iran.")
    f = {"id": "x", "kind": "select", "label": hp, "options": ["Select One", "Yes", "No"], "value": ""}
    assert _deterministic(f, config.profile(), ROW) is None
    f = {"id": "v", "kind": "select", "label": "Please indicate your current US employment visa status",
         "options": ["Select One", "F-1 OPT", "F-1 CPT", "F-1 Student", "H-1B"], "value": ""}
    assert _deterministic(f, config.profile(), ROW).value == "F-1 Student"
    for options in (["F-1 OPT", "F-1 CPT", "H-1B"], ["F-1 OPT", "H-1B"]):
        assert _deterministic({**f, "options": options}, config.profile(), ROW) is None


def test_parser_junk_in_address_line_2_is_cleared():
    from jobagent.apply.answers import _deterministic
    it = _deterministic({"id": "a", "kind": "text", "label": "Address Line 2", "value": "0705"}, config.profile(), ROW)
    assert it.value == "" and it.basis == "clear"


def test_prefilled_workday_dropdown_keeps_its_question():
    from playwright.sync_api import sync_playwright
    from jobagent.apply import forms
    html = """<form id="f"><div><label id="q">Please indicate your current US employment visa status</label>
      <div><button type="button" aria-haspopup="listbox" aria-label="F-1 OPT Required">F-1 OPT</button></div></div>
      <div><label id="q2">Are you 18 or older?</label>
      <div><button type="button" aria-haspopup="listbox" aria-label="Select One Required">Select One</button></div></div></form>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content(html)
        labels = [f["label"] for f in forms.snapshot(page, "#f").fields]
        assert labels == ["Please indicate your current US employment visa status", "Are you 18 or older?"]
        b.close()


def test_closest_major_is_not_a_problem():
    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            return {"ok": False, "problems": [
                {"item": None, "field": "Field of Study #1", "shown": "Computer Science and Mathematics",
                 "expected": "Computer Science", "fix": "Computer Science"},
                {"item": None, "field": "Field of Study #2", "shown": "Mechanical Engineering",
                 "expected": "Artificial Intelligence", "fix": "Artificial Intelligence"}]}
    seen = [{"label": "Field of Study", "kind": "combobox", "nth": 0, "value": "Computer Science and Mathematics"},
            {"label": "Field of Study", "kind": "combobox", "nth": 1, "value": "Mechanical Engineering"}]
    got = audit.judge(FakeLLM(), config.profile(), ROW, [], "Review", [], seen)
    assert [(p.nth, p.fix) for p in got] == [(0, None), (1, None)]   # nothing here was entered by the program


def test_degree_of_another_field_is_replaced():
    from jobagent.apply.answers import _education_by_school
    opts = ["Select One", "Associate of Arts (AA)", "Bachelor of Arts (BA)", "Bachelor of Science (BS)",
            "Master of Arts (MA)", "Master of Science (MS)", "MBA"]
    fields = [  # Jain Global (2026-11-01): the B.Eng. stayed "Bachelor of Arts (BA)" because it is a bachelor's
        {"id": "s1", "kind": "combobox", "label": "Education 1 — School or University", "value": "University of Toronto"},
        {"id": "d1", "kind": "combobox", "label": "Education 1 — Degree", "value": "Bachelor of Arts (BA)", "options": opts},
        {"id": "s2", "kind": "combobox", "label": "Education 2 — School or University", "value": "University of Michigan"},
        {"id": "d2", "kind": "combobox", "label": "Education 2 — Degree", "value": "MBA", "options": opts},
    ]
    got = {k: v.value for k, v in _education_by_school(fields, {"resume": "Cyber"}).items()}
    assert got == {"d1": "Bachelor of Science (BS)", "d2": "Master of Science (MS)"}
    expedia = ["Select One", "Associates", "Bachelors", "MBA", "Masters", "PhD"]
    fields = [fields[2], {**fields[3], "value": "MBA", "options": expedia}]
    assert _education_by_school(fields, {"resume": "Cyber"})["d2"].value == "Masters"   # not MBA again


def test_synonyms_inside_longer_options():
    from jobagent.apply.forms import best_option
    assert best_option("Mobile", ["Select One", "Personal Cell", "Personal Landline"]) == "Personal Cell"   # Nelnet
    assert best_option("United States", ["Canada", "Other", "USA"]) == "USA"                               # RBC
    assert best_option("United States of America", ["Canada", "United States", "Other"]) == "United States"


def test_judge_leaves_the_profile_gender_alone():
    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            return {"ok": False, "problems": [{"item": 0, "field": "How would you describe your gender identity?",
                                               "shown": "Man", "expected": "I don't wish to answer", "fix": None}]}
    f = {"id": "g", "kind": "select", "label": "How would you describe your gender identity?", "value": "Man",
         "options": ["Man", "Woman", "I don't wish to answer"]}
    assert audit.judge(FakeLLM(), config.profile(), ROW, [f], "", []) == []   # F&G, 2026-11-01


def test_judge_retries_a_cut_off_reply():
    calls = []

    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            calls.append(1)
            if len(calls) == 1:
                raise ValueError("The LLM did not return valid JSON: '{\"'")
            return {"ok": True, "problems": []}
    assert audit.judge(FakeLLM(), config.profile(), ROW, [], "", []) == [] and len(calls) == 2


def test_degree_prefers_the_general_option_of_the_field():
    from jobagent.apply.answers import _education_by_school
    from jobagent.degrees import fit
    kla = ["Select One", "Bachelors of Arts or Science (Bachelors)", "Masters of Technology (Masters)",
           "Masters of Arts or Science or Business Administration (Masters)", "Doctorate (PhD)"]
    fields = [{"id": "s2", "kind": "combobox", "label": "Education 2 — School or University", "value": "The University of Michigan"},
              {"id": "d2", "kind": "combobox", "label": "Education 2 — Degree", "value": "Masters of Technology (Masters)",
               "options": kla}]
    got = _education_by_school(fields, {"resume": "Cyber"})   # KLA, 2026-11-01: the review kept the parsed M.Tech.
    assert got["d2"].value == "Masters of Arts or Science or Business Administration (Masters)"
    assert fit("MASTER - IN PROGRESS", "M.S. in Computer Science") == 3
    assert fit("Master of Science in Medicine or Surgery", "M.S. in Computer Science") == 0
    assert fit("Bachelor of Arts (BA)", "B.Eng. in Robotics") == 0 and fit("B.S.", "B.Eng. in Robotics") == 3


def test_degree_lists_with_bracketed_abbreviations_and_general_options():
    from jobagent.apply.forms import best_option
    reg = ["Select One", "Certificate: Diploma (Japan)", "High School (HS)", "Associate of Arts (A.A.)",
           "Bachelor of Science (B.S.)", "Bachelor of Arts (B.A.)", "Master of Business Administration (MBA)",
           "Master of Science (M.S.)", "Master of Health Administration (MHA)"]          # Regeneron, 2026-11-01
    assert best_option("Bachelor's degree", reg) == "Bachelor of Science (B.S.)"
    assert best_option("Bachelor of Engineering", reg) == "Bachelor of Science (B.S.)"
    jj = ["Select One", "Chartered Management Accountant", "MD", "Masters Degree or Equivalent",
          "Master of Science in Medicine or Surgery (MSc, MS, MSurg)", "University/Bachelors Degree or Equivalent"]
    assert best_option("Bachelor's degree", jj) == "University/Bachelors Degree or Equivalent"   # J&J C&SP
    assert best_option("Master's Degree", jj) == "Masters Degree or Equivalent"
    assert best_option("Master of Science", jj) == "Masters Degree or Equivalent"   # never the medicine one


def test_degree_complaint_is_dropped_only_for_the_programs_own_pick():
    def judge(shown, fix, entered):
        llm = SimpleNamespace(json_chat=lambda system, user, max_tokens: {"ok": False, "problems": [
            {"item": 0, "field": "Education 2 — Degree", "shown": shown, "expected": fix, "fix": fix}]})
        item = {"kind": "select", "label": "Education 2 — Degree", "value": shown, "options": [], "nth": 0}
        qa = [{"label": "Education 2 — Degree", "kind": "select", "value": entered}] if entered else []
        return [p.fix for p in audit.judge(llm, config.profile(), ROW, [item], "", qa)]
    assert judge("BTECH", "Bachelors", "BTECH") == []                # picked by school from the resume (NVIDIA)
    assert judge("BTECH", "Bachelors", None) == [None]               # the site's pre-fill: stop, type nothing
    assert judge("Masters", "Bachelors", "Bachelors") == ["Bachelors"]   # ours didn't save: enter it again


def test_an_answer_that_did_not_save_is_entered_again_but_a_disagreement_is_not():
    """HP: the planned salary "30" showed "No Response" on the review page: re-enter it. A judge that wants a different
    answer to an application question still stops the job (Elanco)."""
    def judge(shown, fix, planned):
        llm = SimpleNamespace(json_chat=lambda system, user, max_tokens: {"ok": False, "problems": [
            {"item": None, "field": "What is your minimum annual salary requirement?", "shown": shown,
             "expected": fix, "fix": fix}]})
        label = "What is your minimum annual salary requirement?"
        qa = [{"label": label, "kind": "textarea", "nth": 0, "value": planned}]
        seen = [{"label": label, "kind": "textarea", "nth": 0, "value": shown}]
        return [p.fix for p in audit.judge(llm, config.profile(), ROW, [], "Review", qa, seen)]
    assert judge("No Response", "30", "30") == ["30"]
    assert judge("25", "30", "25") == [None]
    assert judge("No Response", "40", "30") == [None]


def test_major_the_list_does_not_offer_is_not_a_problem():
    """Greenhouse (Deeplocal, NYT): Discipline lists no "Artificial Intelligence"; "Computer Science" is the closest pick,
    so the judge asking for the missing option must not stop the job. A major the list does offer is still corrected."""
    def judge(options, fix):
        llm = SimpleNamespace(json_chat=lambda system, user, max_tokens: {"ok": False, "problems": [
            {"item": 0, "field": "Education 2 — Discipline", "shown": "Computer Science", "expected": fix, "fix": fix}]})
        item = {"kind": "select", "label": "Education 2 — Discipline", "value": "Computer Science", "options": options, "nth": 0}
        qa = [{"label": "Education 2 — Discipline", "kind": "select", "value": "Computer Science"}]
        return [p.fix for p in audit.judge(llm, config.profile(), ROW, [item], "", qa)]
    # the program entered the resume's own major: whatever else the judge would like, it is not a contradiction
    assert judge(["Computer Science", "Engineering", "Mathematics"], "Artificial Intelligence") == []
    assert judge(["Computer Science", "Artificial Intelligence", "Engineering"], "Artificial Intelligence") == []


def test_empty_optional_section_is_not_a_problem():
    """UPS: the judge wanted the GitHub link in an empty optional Websites section."""
    llm = SimpleNamespace(json_chat=lambda system, user, max_tokens: {"ok": False, "problems": [
        {"item": None, "field": "Websites", "shown": "No Response", "expected": "https://github.com/x", "fix": "https://github.com/x"}]})
    assert audit.judge(llm, config.profile(), ROW, [], "Review", [], [{"label": "Websites", "kind": "text", "nth": 0, "value": ""}]) == []
    # Trinity's Workday skills box, left empty on purpose
    llm = SimpleNamespace(json_chat=lambda system, user, max_tokens: {"ok": False, "problems": [
        {"item": None, "field": "Type to Add Skills", "shown": "No Response", "expected": "AI & ML: PyTorch", "fix": None}]})
    seen = [{"label": "Type to Add Skills", "kind": "combobox", "nth": 0, "value": ""}]
    assert audit.judge(llm, config.profile(), ROW, [], "Review", [], seen) == []


def test_computing_major_correction_does_not_send_the_agent_back():
    llm = SimpleNamespace(json_chat=lambda system, user, max_tokens: {"ok": False, "problems": [
        {"item": None, "field": "Field of Study", "shown": "Computer Science", "expected": "Artificial Intelligence",
         "fix": "Artificial Intelligence"}]})
    seen = [{"label": "Field of Study", "kind": "combobox", "nth": 0, "value": "Computer Science"}]  # the fill's own pick
    assert audit.judge(llm, config.profile(), ROW, [], "Review", seen, seen) == []


def test_unoffered_major_keeps_the_current_pick_on_this_page(monkeypatch):
    """Biodesix (Greenhouse): the judge asked for "Artificial Intelligence", the Discipline list has none, and the
    closest pick "Computer Science" was already there: settled, not failed. A blank major or another field still fails."""
    from jobagent.apply import forms
    monkeypatch.setattr(forms, "fill_field", lambda page, f, v, cb: "NO_OPTION: 'Artificial Intelligence' is not in the dropdown (options seen: none)")
    page = SimpleNamespace(keyboard=SimpleNamespace(press=lambda k: None), wait_for_timeout=lambda ms: None)
    items = [{"label": "Discipline", "kind": "combobox", "value": "Computer Science"},
             {"label": "Discipline", "kind": "combobox", "value": ""},
             {"label": "Degree", "kind": "combobox", "value": "Bachelor's Degree"}]
    p = lambda i, shown: audit.Problem("Discipline" if i < 2 else "Degree", shown, "AI", "Artificial Intelligence", i)  # noqa: E731
    settled: dict = {}
    assert audit.fix_here(page, items, [p(0, "Computer Science")], settled)
    assert settled == {("discipline", 0, "Computer Science"): True}
    assert not audit.fix_here(page, items, [p(1, "(blank)")], {})
    assert not audit.fix_here(page, items, [p(2, "Bachelor's Degree")], {})


def test_a_prefilled_other_major_or_degree_is_not_kept():
    """The list lacks the wanted value: what the site pre-filled stays only when it is true too."""
    profile = config.profile()
    assert audit.close_enough("Discipline", "Computer Science", "Artificial Intelligence", profile)
    assert audit.close_enough("Degree", "Master of Science", "M.S. in Computer Science", profile)
    for label, value in (("Field of Study", "Fine Arts"), ("Major", "Computer Science and Nursing"),
                         ("Degree", "Doctor of Medicine"), ("Degree", "Master of Business Administration")):
        assert not audit.close_enough(label, value, "Artificial Intelligence", profile), value


def test_a_prefilled_other_major_stops_the_check_on_this_page(monkeypatch):
    from jobagent.apply import forms
    monkeypatch.setattr(forms, "fill_field", lambda page, f, v, cb: "NO_OPTION: not in the dropdown")
    page = SimpleNamespace(keyboard=SimpleNamespace(press=lambda k: None), wait_for_timeout=lambda ms: None)
    items, settled = [{"label": "Discipline", "kind": "combobox", "value": "Fine Arts"}], {}
    p = audit.Problem("Discipline", "Fine Arts", "AI", "Artificial Intelligence", 0)
    assert not audit.fix_here(page, items, [p], settled, config.profile()) and settled == {}


def test_broader_majors_for_fields_lists_leave_out():
    from jobagent.apply.forms import broader_majors
    assert broader_majors("Artificial Intelligence")[0] == "Computer Science"
    assert broader_majors("B.Eng. in Artificial Intelligence")[0] == "Computer Science"
    assert broader_majors("Data Science")[0] == "Data Science"
    assert broader_majors("Mechanical Engineering") == []


def test_highest_completed_degree_is_not_the_one_in_progress():
    """J.M. Smucker (2026-11-10): "Highest Degree … you have completed?" went out as the M.S. still in progress."""
    profile = config.profile()
    opts = ["High School", "Bachelor's Degree (ex: BA, BS)", "Master's Degree (ex. MA, MS, ME'd)", "Doctorate"]
    q = "What is the Highest Degree or Level of Education you have completed?"
    [p] = audit.rule_problems([_f(0, "select", q, "Master's Degree (ex. MA, MS, ME'd)", options=opts)], profile, ROW)
    assert p.fix == "Bachelor's Degree (ex: BA, BS)"
    assert audit.rule_problems([_f(0, "select", q, "Bachelor's Degree (ex: BA, BS)", options=opts)], profile, ROW) == []
    assert audit.rule_problems([_f(0, "combobox", "What is the highest degree you have achieved?", "Masters Degree")],
                               profile, ROW)[0].fix == "Bachelor's degree"
    for ok in ("What is the highest level of education you are pursuing or have completed?", "Highest level of education"):
        assert audit.rule_problems([_f(0, "select", ok, "Master's Degree (ex. MA, MS, ME'd)", options=opts)], profile, ROW) == []


def test_selected_placeholder_option_reads_as_empty():
    # Zotec (JazzHR): "-- No answer --" is selected and has a value; "No" in it passed for the answer No
    from playwright.sync_api import sync_playwright
    from jobagent.apply import forms
    html = """<form id="f"><label for="q">Will you now or in the future require visa sponsorship?</label>
      <select id="q" required><option value="x" selected>-- No answer --</option><option value="1">Yes</option>
      <option value="2">No</option></select></form>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content(html)
        f = forms.snapshot(page, "#f").fields[0]
        assert f["value"] == "" and f["options"] == ["Yes", "No"] and forms.is_empty(f)
        b.close()


def test_visible_recaptcha_checkbox_is_a_captcha_but_the_invisible_badge_is_not():
    # Zotec (JazzHR): a required "I'm not a robot" box; the run filled the form, clicked Submit and got "Please verify."
    from playwright.sync_api import sync_playwright
    from jobagent.apply import forms
    frame = '<iframe src="data:text/html,recaptcha/api2/anchor?k=x&size={size}" style="width:304px;height:{h}px"></iframe>'
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content("<form id='f'><input id='a'>" + frame.format(size="normal", h=78) + "</form>")
        assert forms.snapshot(page, "#f").captcha is True
        page.set_content("<form id='f'><input id='a'>" + frame.format(size="invisible", h=60) + "</form>")
        assert forms.snapshot(page, "#f").captcha is False
        b.close()


ASHBY_ENTRY = 'class="_fieldEntry_1jxsh_28 ashby-application-form-field-entry"'
ASHBY_TITLE = "ashby-application-form-question-title"


def test_ashby_marks_required_questions_only_in_the_title_and_names_each_box():
    # the type-ahead box and the checkbox group were read as optional and left blank
    from playwright.sync_api import sync_playwright
    from jobagent.apply import forms

    def group(mark, n):
        boxes = "".join(f'<div><span><input type="checkbox" id="{n}{o}" name="{o}"></span><label for="{n}{o}">{o}</label></div>'
                        for o in ("Hybrid", "Remote"))
        return (f'<fieldset class="_container_8c4kb_28 _fieldEntry_1jxsh_28 ashby-application-form-input-checkbox-group">'
                f'<label class="_heading_f7 {mark} {ASHBY_TITLE}" for="x{n}">Arrangement {n}?</label>{boxes}</fieldset>')

    html = f"""<form id="f">
      <div {ASHBY_ENTRY}><label class="_heading_f7 _required_f7cvd_91 {ASHBY_TITLE}" for="u1">Where are you based?</label>
        <div><input role="combobox" aria-haspopup="listbox" placeholder="Start typing..."></div></div>
      <div {ASHBY_ENTRY}><label class="_heading_f7 {ASHBY_TITLE}" for="u2">Favourite city?</label>
        <div><input role="combobox" aria-haspopup="listbox"></div></div>{group("_required_f7cvd_91", 1)}{group("", 2)}</form>"""
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content(html)
        got = {f["label"]: (f["kind"], f["required"], f["options"]) for f in forms.snapshot(page, "#f").fields}
        b.close()
    assert got == {"Where are you based?": ("combobox", True, []), "Favourite city?": ("combobox", False, []),
                   "Arrangement 1?": ("checkbox", True, ["Hybrid", "Remote"]),
                   "Arrangement 2?": ("checkbox", False, ["Hybrid", "Remote"])}


def test_a_short_form_is_not_mistaken_for_a_review_page():
    # some forms ask only for a name, an email and a resume
    from types import SimpleNamespace
    ctx = SimpleNamespace(profile={}, corrections={})
    qa = [{"label": "Email", "kind": "email", "value": "alex@example.com", "nth": 0}]
    here = [_f(0, "email", "Email", "alex@example.com")]
    assert audit._not_on_review("Name Email Resume", ctx, qa, here) == []
    for items in ([], [_f(0, "email", "Email", "")]):                      # a real review page, or an emptied box
        assert [p.field for p in audit._not_on_review("Name Email Resume", ctx, qa, items)] == ["Email"]


def test_the_judge_is_not_asked_when_code_checks_every_field():
    class Never:
        def json_chat(self, *a, **k):
            raise AssertionError("asked about nothing")
    items = [_f(0, "text", "Name", "Alex Chen"), _f(1, "email", "Email", "alex@example.com")]
    qa = [{"label": "Name", "kind": "text", "value": "Alex Chen", "nth": 0}]
    assert audit.judge(Never(), config.profile(), ROW, items, "Name Email Resume", qa) == []
    with pytest.raises(AssertionError):
        audit.judge(Never(), config.profile(), ROW, items + [_f(2, "text", "Favourite language", "C")], "", qa)


@pytest.mark.parametrize("named, stops", [("[1] How did you hear about us?", False), ("How did you hear about us?", False),
                                          ("[1]", True), ("[1] Something else", True)])
def test_the_list_number_in_front_of_a_question_is_not_part_of_it(named, stops, monkeypatch):
    """"[7] How did you hear about this job?" wasn't recognised as the answer already approved."""
    class Judge:
        def json_chat(self, *a, **k):
            return {"ok": False, "problems": [{"item": None, "field": named, "shown": "Careers page", "expected": "", "fix": ""}]}
    items = [_f(0, "text", "Favourite language", "C"), _f(1, "text", "How did you hear about us?", "Careers page")]
    qa = [{"label": f["label"], "kind": "text", "value": f["value"], "nth": 0} for f in items]
    monkeypatch.setattr(audit, "_approval", lambda f, row: "Careers page" if "hear" in f["label"] else None)
    assert bool(audit.judge(Judge(), config.profile(), ROW, items, "", qa)) is stops


@pytest.mark.parametrize("shown, stops", [("Yes", False), ("No", True)])
def test_the_model_cannot_overrule_an_answer_worked_out_from_setup(shown, stops, monkeypatch):
    class Judge:
        def json_chat(self, *a, **k):
            return {"ok": False, "problems": [{"item": 0, "field": "x", "shown": shown, "expected": "Yes" if stops else "No", "fix": ""}]}
    label = "By June 2028, will you obtain a Bachelor's degree?"
    items = [_f(0, "combobox", label, shown)]
    monkeypatch.setattr(audit.meaning, "answer", lambda f, profile, row: ("setup answer: graduation", "Yes") if f["label"] == label else None)
    qa = [{"label": label, "kind": "combobox", "value": shown, "nth": 0}]
    assert bool(audit.judge(Judge(), config.profile(), ROW, items, "", qa)) is stops


@pytest.mark.parametrize("want, value, same", [
    ("United States", "United States of America (+1)", True), ("United States", "United States +1", True), ("United States", "+1", True),
    ("United States", "Canada (+1)", False), ("United States", "United States Minor Outlying Islands (+1)", False),
    ("United States", "China (+86)", False)])
def test_a_phone_country_is_compared_as_a_country(want, value, same):
    assert audit._matches({"kind": "combobox", "label": "Country Phone Code", "options": []}, want, value) is same


@pytest.mark.parametrize("shows, missing", [
    ("Phone Number (555) 010-0199", False), ("Phone Number +1 (555) 010-0199 (Mobile)", False), ("Phone Number (555) 010-0198", True),
    ("Phone Number", True)])
def test_a_phone_number_in_a_plain_text_box_is_found_on_the_review_page(shows, missing):
    """Workday's phone box is an ordinary text box, and its review page writes the number its own way."""
    qa = [{"label": "Phone Number", "kind": "text", "nth": 0, "value": "5550100199", "error": None}]
    ctx = SimpleNamespace(corrections={}, seen=[])
    assert [p.field for p in audit._not_on_review(shows, ctx, qa)] == (["Phone Number"] if missing else [])


@pytest.mark.parametrize("box, language, wrong", [(1, "English", []), (0, "English", ["Please check one of the boxes below:"])])
def test_the_review_page_accepts_the_government_disability_form(box, language, wrong):
    """The records of earlier pages have no field ids."""
    from datetime import date
    boxes = ["Yes, I have a disability, or have had one in the past", "No, I do not have a disability and have not had one in the past", "I do not want to answer"]
    seen = [{"label": "Language", "kind": "combobox", "nth": 0, "value": language, "options": []},
            {"label": "Date", "kind": "date_parts", "nth": 0, "value": f"{date.today():%m/%d/%Y}", "format": "MM/DD/YYYY"},
            {"label": "Please check one of the boxes below:", "kind": "checkbox", "nth": 0, "value": [boxes[box]], "options": boxes}]
    profile = {**config.profile(), "eeo": {**config.profile()["eeo"], "disability": "No"}}
    ctx = SimpleNamespace(corrections={}, seen=seen, profile=profile, row=ROW)
    assert [p.field for p in audit._unentered(seen, ctx, [], earlier=True)] == wrong


def test_the_judge_cannot_stop_a_form_over_a_blank_optional_box_or_a_shorter_degree():
    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            return {"ok": False, "problems": [
                {"item": 0, "field": "Degree", "shown": "Master of Science", "expected": "Master of Science in Computer Science", "fix": None},
                {"item": 1, "field": "Honors", "shown": "(blank)", "expected": "Dean's List", "fix": "Dean's List"},
                {"item": 2, "field": "Education 2 — Degree", "shown": "Master of Arts", "expected": "Master of Science in Computer Science", "fix": None}]}
    items = [_f(0, "select", "Degree", "Master of Science"), _f(1, "text", "Honors", "", required=False), _f(2, "text", "Education 2 — Degree", "Master of Arts")]
    got = audit.judge(FakeLLM(), config.profile(), ROW, items, "", [])
    assert [p.field for p in got] == ["Education 2 — Degree"]   # another degree is still a problem


@pytest.mark.parametrize("named, text, second, asked, stops", [
    ("Education 1 — Degree", "", [], 2, False),              # told that the form has no such field, the model finds nothing else
    ("Education 1 — Degree", "", ["Honors/Activities"], 2, True),   # it insists: stop
    ("School name", "", [], 1, True), ("Education 1", "", [], 1, True),   # may mean a field that is there
    ("Education 1 — Degree", "Review", [], 1, True)])        # a review page doesn't list every field
def test_a_complaint_about_a_field_the_form_doesnt_have_is_asked_again(named, text, second, asked, stops):
    class FakeLLM:
        prompts = []

        def json_chat(self, system, user, max_tokens):
            self.prompts.append(user)
            names = [named] if len(self.prompts) == 1 else second
            return {"ok": not names, "problems": [{"item": None, "field": n, "shown": "blank", "expected": "Master of Science", "fix": None} for n in names]}
    llm = FakeLLM()
    llm.prompts = []
    items = [_f(0, "combobox", "Education 1 — School", "University of Michigan"), _f(1, "text", "LinkedIn Profile", "")]
    assert bool(audit.judge(llm, config.profile(), ROW, items, text, [])) is stops
    assert len(llm.prompts) == asked and (asked == 1 or f"no field for: {named}" in llm.prompts[1])


@pytest.mark.parametrize("basis, entered, stops", [("setup", "75000", False), ("read", "75000", True), ("setup", "80000", True)])
def test_the_model_cannot_overrule_an_answer_the_classifier_took_from_setup(basis, entered, stops):
    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            return {"ok": False, "problems": [{"item": 0, "field": "Hoped-for yearly pay?", "shown": "75000", "expected": "", "fix": None}]}
    items = [_f(0, "text", "Hoped-for yearly pay?", "75000")]
    qa = [{"label": "Hoped-for yearly pay?", "kind": "text", "value": entered, "basis": basis, "error": None, "nth": 0}]
    assert bool(audit.judge(FakeLLM(), config.profile(), ROW, items, "", qa)) is stops


@pytest.mark.parametrize("label, shows, same", [("Education 1 — From", "2026", True), ("Education 1 — From", "2025", False), ("Education 1 — To", "2026", True),
                                                ("Work Experience 1 — From", "2026", False), ("Notes", "2026", False)])
def test_a_box_for_the_year_only_shows_no_month(label, shows, same):
    assert audit._matches({"label": label, "kind": "text"}, "2026-09", shows) is same


@pytest.mark.parametrize("page, found", [
    ("Address 1 Main St, Ann Arbor, MI 48104 United States", True), ("Address 1 Main St, Ann Arbor, OH 48104", False), ("Email me at MI", False)])
def test_the_review_page_writes_the_state_inside_the_address(page, found):
    profile = {"contact": {"address": {"city": "Ann Arbor", "state": "Michigan", "zip": "48104"}}}
    ctx = SimpleNamespace(profile=profile, corrections={}, row=ROW)
    qa = [{"label": "State", "kind": "combobox", "value": "Michigan", "nth": 0, "error": None}]
    assert (audit._not_on_review(page, ctx, qa) == []) is found


HOME = "Address 1 Main St, Ann Arbor, MI 48104 United States"


@pytest.mark.parametrize("page, held, found", [
    (HOME, "Washtenaw", True), (HOME, "Wayne", False), (HOME, "", False), (HOME, None, False), (HOME + " County (empty)", "Washtenaw", False),
    ("Address 1 Main St, Ann Arbor", "Washtenaw", False), (HOME + " County Washtenaw", "", True)])
def test_a_review_page_that_leaves_the_county_out_of_the_address(page, held, found):
    profile = {"contact": {"address": {"city": "Ann Arbor", "state": "Michigan", "zip": "48104", "county": "Washtenaw"}}}
    seen = [] if held is None else [_f(0, "text", "County", held)]
    ctx = SimpleNamespace(profile=profile, corrections={}, row=ROW, seen=seen)
    qa = [{"label": "County", "kind": "text", "value": "Washtenaw", "nth": 0, "error": None}]
    assert (audit._not_on_review(page, ctx, qa) == []) is found


SIGNED = "If any answers change, I will tell my recruiter. I acknowledge this by entering today's date."


@pytest.mark.parametrize("page, found", [
    (SIGNED + " 12/26/2026", True), (SIGNED + " December 26, 2026", True), (SIGNED + " 2026-12-26", True), (SIGNED + " 12/25/2026", False), (SIGNED, False),
    ("Start date 12/26/2026 " + SIGNED + " (empty)", False)])
def test_a_review_page_writes_the_date_its_own_way(page, found):
    ctx = SimpleNamespace(profile={}, corrections={}, row=ROW, seen=[])
    qa = [{"label": SIGNED, "kind": "date_parts", "value": "2026-12-26", "nth": 0, "error": None}]
    assert (audit._not_on_review(page, ctx, qa) == []) is found
