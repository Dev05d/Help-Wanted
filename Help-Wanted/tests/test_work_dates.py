"""Month and year boxes of work history on Greenhouse: single-dash ids for jobs,
double-dash ids for schools, the same bare "Start date month" in both, month lists nested deep, and a "Current role" box
that switches the end date off. The first job used to get the school's dates."""
from collections import Counter
from types import SimpleNamespace

import pytest

from jobagent import config
from jobagent.apply import adapters, answers, forms, resume_fill

DATA = {
    "experience": [
        {"company": "Acme Cloud", "title": "Engineer", "location": "Seattle", "start": "2025-07", "end": "present", "bullets": []},
        {"company": "Globex", "title": "Trainee", "location": "Toronto", "start": "2024-01", "end": "2024-11", "bullets": []}],
    "education": [{"school": "University of Michigan", "degree": "M.S.", "level": "master", "field": "Computer Science",
                   "start": "2026-09", "end": "2028-05", "gpa": ""}],
    "skills": {}}


def _month(field_id):
    deep = "<div>" * 9, "</div>" * 9
    options = "".join(f"<option>{m}</option>" for m in ["", *resume_fill._MONTHS])
    label = "Start" if field_id.startswith("start") else "End"
    return f'{deep[0]}<label for="{field_id}">{label} date month*</label><select id="{field_id}" required>{options}</select>{deep[1]}'


def _year(field_id):
    label = "Start" if field_id.startswith("start") else "End"
    return f'<label for="{field_id}">{label} date year*</label><input id="{field_id}" required>'


def _job(n):
    return f"""<div class="job"><label for="company-name-{n}">Company name*</label><input id="company-name-{n}" required>
      <label for="title-{n}">Title*</label><input id="title-{n}" required>
      {_month(f"start-date-month-{n}")}{_year(f"start-date-year-{n}")}{_month(f"end-date-month-{n}")}{_year(f"end-date-year-{n}")}
      <fieldset><legend>Employment</legend><input type="checkbox" id="current-role-{n}_1" onchange="
        for (const p of ['month', 'year']) document.getElementById('end-date-' + p + '-{n}').disabled = this.checked">
        <label for="current-role-{n}_1">Current role</label></fieldset></div>"""


PAGE = f"""<form id="application-form"><div>{_job(0)}{_job(1)}</div>
  <div><div class="school"><label for="school--0">School*</label><input id="school--0" required>
    {_month("start-month--0")}{_year("start-year--0")}{_month("end-month--0")}{_year("end-year--0")}</div></div>
  <label for="question_1">Title of your favourite project</label><input id="question_1"></form>"""


@pytest.fixture
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        page.set_content(PAGE)
        yield page
        b.close()


def _fields(page):
    return forms.snapshot(page, "#application-form").fields


def _dom(page, f):
    return page.locator(f'[data-ja-id="{f["id"]}"]').get_attribute("id")


def test_every_box_says_which_job_or_school_it_belongs_to(page):
    labels = {_dom(page, f): f["label"] for f in _fields(page)}
    assert labels["company-name-0"] == "Work Experience 1 — Company name"
    assert labels["start-date-month-1"] == "Work Experience 2 — Start date month"
    assert labels["end-date-year-1"] == "Work Experience 2 — End date year"
    assert labels["current-role-0_1"] == "Work Experience 1 — Current role"
    assert labels["start-month--0"] == "Education 1 — Start date month"
    assert labels["end-year--0"] == "Education 1 — End date year"
    assert labels["question_1"] == "Title of your favourite project"


def test_filling_the_page_gives_each_job_its_own_dates(page, monkeypatch):
    monkeypatch.setattr(answers, "structured_resume", lambda kind: DATA)
    monkeypatch.setattr(answers, "resume_key", lambda row: "SWE")
    llm = SimpleNamespace(json_chat=lambda *a, **k: {"answers": {}}, usage=Counter())
    row = {"id": "1", "company": "Acme", "title": "Intern", "url": "https://jobs.example/1", "resume": "SWE"}
    plan = answers.plan(_fields(page), llm, config.profile(), row, None)
    assert plan.unknown == [] and plan.ask == []
    for it in plan.items:
        assert forms.fill_field(page, it.field, it.value, lambda v: None) is None, it.field["label"]
    value = lambda i: page.locator(f'[id="{i}"]').input_value()  # noqa: E731
    assert [value(f"start-date-{p}-0") for p in ("month", "year")] == ["July", "2025"]
    assert [value(f"{e}-date-{p}-1") for e in ("start", "end") for p in ("month", "year")] == ["January", "2024", "November", "2024"]
    assert [value(f"{e}-{p}--0") for e in ("start", "end") for p in ("month", "year")] == ["September", "2026", "May", "2028"]
    assert page.locator('[id="current-role-0_1"]').is_checked() and not page.locator('[id="current-role-1_1"]').is_checked()
    assert value("end-date-month-0") == value("end-date-year-0") == ""     # still working there
    assert forms.missing_required(_fields(page)) == []
    fields = _fields(page)
    f = next(f for f in fields if _dom(page, f) == "start-date-month-1")
    assert "January" in resume_fill.expected(f, fields, DATA)       # the pre-submit check agrees


def _f(i, label, kind="text", nth=0):
    return {"id": i, "label": label, "kind": kind, "nth": nth, "value": "", "options": [], "required": True}


@pytest.mark.parametrize("company", [["Company name", "Title"], ["Work Experience 1 — Company name", "Work Experience 1 — Title"]])
def test_a_date_that_could_be_a_job_or_a_school_is_left_alone(company):
    fields = [_f("c", company[0]), _f("t", company[1]), _f("sm", "Start date month", "combobox"), _f("sy", "Start date year"),
              _f("em", "End date month", "combobox"), _f("ey", "End date year"), _f("s", "Education 1 — School")]
    got = resume_fill.resolve(fields, DATA)
    assert got["c"] == "Acme Cloud" and got["s"] == "University of Michigan"
    assert not {"sm", "sy", "em", "ey"} & set(got)


def test_an_end_date_is_only_skipped_when_the_current_role_box_is_there():
    fields = [_f("c", "Work Experience 1 — Company name"), _f("em", "Work Experience 1 — End date month", "combobox")]
    assert resume_fill.not_asked(fields, DATA) == set() and "em" not in resume_fill.resolve(fields, DATA)
    fields.append(_f("now", "Work Experience 1 — Current role", "checkbox_single"))
    assert resume_fill.not_asked(fields, DATA) == {"em"}


def test_a_blank_job_date_is_noticed(monkeypatch):
    from jobagent import resume
    monkeypatch.setattr(resume, "structured", lambda kind: DATA)
    monkeypatch.setattr(resume, "of", lambda row: "SWE")
    names = [{**_f("a", "Work Experience 1 — Company name"), "value": "Acme Cloud"}, {**_f("b", "Work Experience 2 — Company name"), "value": "Globex"}]
    for label in ("Work Experience 2 — Start date month", "Work Experience 2 — Start date year"):
        snap = forms.Snapshot([*names, _f("x", label)], [], [], False, "", "", "", [])
        assert any(label in p for p in adapters.entry_problems(snap, SimpleNamespace(row={})))
