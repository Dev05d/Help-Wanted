"""The final check passes only when sure: an explicit verdict, every value explained, the right file (A8, A17, A35)."""
import hashlib
from types import SimpleNamespace

import pytest

from jobagent import config
from jobagent.apply import audit, forms
from jobagent.apply.adapters import Adapter

ROW = {"id": "j1", "company": "Example Robotics", "title": "Intern", "resume": "SWE"}
RESUME = config.ROOT / "materials/SWE.pdf"
SPONSOR = "Will you now or in the future require sponsorship?"


@pytest.fixture(autouse=True)
def _private_store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)


class Judge:
    def __init__(self, reply=None):
        self.reply, self.prompts = {"ok": True, "problems": []} if reply is None else reply, []

    def json_chat(self, system, user, max_tokens):
        self.prompts.append(system + "\n" + user)
        return self.reply


@pytest.mark.parametrize("reply", [
    {}, [], {"ok": "true"}, {"ok": 1}, {"problems": []}, {"ok": False}, {"ok": True, "problems": "none"},
    {"ok": True, "problems": ["all good"]}, {"ok": True, "problems": [{"expected": "x"}]}])
def test_the_judge_passes_only_with_a_clear_verdict(reply):
    llm = Judge()
    llm.reply = reply
    [p] = audit.judge(llm, config.profile(), ROW, [], "", [])
    assert p.fix is None and len(llm.prompts) == 2                     # asked once more, then stop


def test_problems_count_even_when_the_judge_says_ok():
    llm = Judge({"ok": True, "problems": [{"field": "Favourite tool", "shown": "x", "expected": "y", "fix": "rm -rf"}]})
    [p] = audit.judge(llm, config.profile(), ROW, [], "", [])
    assert p.field == "Favourite tool" and p.fix is None               # its value is never typed
    assert audit.judge(Judge(), config.profile(), ROW, [], "", []) == []


def _entry(company="Initech", title="Software Engineer Intern", start="2025-05"):
    rows = [("Company", company), ("Job Title", title), ("From", start)]
    return [{"id": k, "kind": "text", "label": f"Work Experience 3 — {k}", "value": v, "nth": 0, "options": [],
             "required": True} for k, v in rows]


def _complain(items, item, expected, seen=None):
    f = items[item]
    named = {"item": item} if seen is None else {"item": None}
    llm = Judge({"ok": False, "problems": [{**named, "field": f["label"], "shown": f["value"], "expected": expected,
                                            "fix": None}]})
    return audit.judge(llm, config.profile(), ROW, items if seen is None else [], "" if seen is None else "Review", [], seen)


def test_a_complaint_the_resume_disproves_does_not_stop_the_job():
    """Qwen mixed up jobs on every correct form; the parsed resume knows which date belongs to which company."""
    good = _entry()
    assert _complain(good, 2, "2026-07") == [] and _complain(good, 1, "AI Engineer Intern") == []
    assert _complain(good, 2, "2026-07", seen=good) == []                 # the same on a review page
    tool = [{"id": "t", "kind": "text", "label": "Favourite tool", "value": "Vim", "nth": 0, "options": []}]
    assert _complain(tool, 0, "vim") == [] and len(_complain(tool, 0, "Emacs")) == 1


def test_a_model_does_not_overrule_an_approved_answer_but_the_review_shows_its_remark():
    from jobagent import approvals
    f = {"id": "o", "kind": "checkbox", "label": "Which offices would you work from?", "nth": 0, "required": True,
         "options": ["Austin", "Boston"], "value": ["Austin", "Boston"]}
    reply = {"ok": False, "problems": [{"item": 0, "field": f["label"], "shown": "Austin, Boston", "expected": "Austin"}]}
    ask = lambda items, qa: audit.judge(Judge(reply), config.profile(), ROW, items, "", qa)  # noqa: E731
    assert len(ask([f], [])) == 1                                          # nobody approved it: stop
    approvals.propose(f, ROW["company"], ROW["title"], ROW["id"], "", "none")
    [entry] = approvals.pending()
    approvals.approve(entry["id"], ["Austin", "Boston"], "general")
    qa = []
    assert ask([f], qa) == [] and "the model expected" in qa[0]["value"]
    assert len(ask([dict(f, value=["Austin"])], [])) == 1                  # the page shows something else: stop


def test_a_field_named_without_its_number_is_found_only_when_unmistakable():
    good = _entry()
    reply = {"ok": True, "problems": [{"item": None, "field": good[2]["label"], "shown": "2025-05", "expected": "2025/05"}]}
    assert audit.judge(Judge(reply), config.profile(), ROW, good, "", []) == []
    twice = [dict(good[2], label="Start"), dict(good[2], label="Start", nth=1)]
    reply["problems"][0]["field"] = "Start"
    assert [p.item for p in audit.judge(Judge(reply), config.profile(), ROW, twice, "", [])] == [None]


def test_a_complaint_about_a_really_wrong_value_still_stops():
    for item, items in ((0, _entry(company="Umbrella")), (1, _entry(title="CTO")), (2, _entry(start="2024-05"))):
        assert len(_complain(items, item, "something else")) == 1
        assert len(_complain(items, item, "something else", seen=items)) == 1
    unnamed = _entry()[1:]                                                 # no company shown: which job is it?
    assert len(_complain(unnamed, 1, "2026-07")) == 1


@pytest.fixture(scope="module")
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        # an https address served from here: file hashing needs a secure page, which about:blank isn't
        page.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<html></html>"))
        page.goto("https://form.test/")
        yield page
        browser.close()


def _run(page, html, qa=(), llm=None, files=None, **ctx):
    page.set_content(f"<form id='f'>{html}</form>")
    for selector, payload in (files or {}).items():
        page.set_input_files(selector, payload)
    adapter = Adapter()
    adapter.root = "#f"
    values = {"llm": llm or Judge(), "profile": config.profile(), "row": ROW, "corrections": {}, "seen": [],
              "field_options": {}, "resume_path": RESUME,
              "resume_sha256": hashlib.sha256(RESUME.read_bytes()).hexdigest()}
    values.update(ctx)
    _, problems = audit.run(page, adapter, forms.snapshot(page, "#f"), SimpleNamespace(**values), list(qa))
    return problems


def _select(label, selected, i="s"):
    opts = "".join(f"<option{' selected' if o == selected else ''}>{o}</option>" for o in ("Yes", "No"))
    return f"<label for='{i}'>{label}</label><select id='{i}'><option></option>{opts}</select>"


def _text(i, label, value):
    return f"<label for='{i}'>{label}</label><input id='{i}' value='{value}'>"


def _q(label, value, kind="select", **kw):
    return {"label": label, "kind": kind, "value": value, "error": None, "nth": 0, **kw}


THREE = _text("a", "First Name", "Alex") + _text("b", "Favourite tool", "Vim")


def test_a_changed_or_unexplained_value_stops(page):
    qa = [_q(SPONSOR, "No"), _q("Favourite tool", "Vim", "text")]
    assert _run(page, THREE + _select(SPONSOR, "No"), qa) == []
    [p] = _run(page, THREE + _select(SPONSOR, "Yes"), qa[1:])          # a changed legal answer: ours goes back
    assert p.field == SPONSOR and p.fix == "No"
    llm = Judge()
    [p] = _run(page, THREE + _select(SPONSOR, "No"), qa[:1], llm)       # pre-filled by the site, not by us
    assert (p.field, p.fix, p.expected) == ("Favourite tool", None, "not entered by the program") and not llm.prompts
    [p] = _run(page, THREE + _select(SPONSOR, "No"), [qa[0], _q("Favourite tool", "Vim", "text", error="failed")])
    assert p.field == "Favourite tool"


def test_the_judge_never_sees_legal_or_contact_answers(page):
    llm = Judge()
    html = THREE + _select(SPONSOR, "No") + _text("p", "Phone", "(555) 010-0199") + _text("c", "City", "Ann Arbor")
    assert _run(page, html, [_q("Favourite tool", "Vim", "text")], llm) == []
    [prompt] = llm.prompts
    assert "Favourite tool" in prompt
    for hidden in (SPONSOR, "010-0199", "Ann Arbor", "China", "F-1", "alex.rivera@"):
        assert hidden not in prompt


def test_a_review_page_is_checked_by_code_and_its_text_stays_here(page):
    seen = [_q("Favourite tool", "Vim", "text"), _q(SPONSOR, "No")]
    qa = [_q("Favourite tool", "Vim", "text"), _q(SPONSOR, "No"), _q("Street address", "123 Main St", "text")]
    review = f"<h2>Review</h2><p>123 Main St</p><p>{SPONSOR}</p><p>No</p><p>Born in Atlantis</p>"
    llm = Judge()
    assert _run(page, review, qa, llm, seen=seen) == []
    [prompt] = llm.prompts
    assert "Favourite tool = Vim" in prompt and "Atlantis" not in prompt and "Main St" not in prompt
    changed = review.replace("<p>No</p>", "<p>Yes</p>").replace("123 Main St", "9 Elm St")
    assert {p.field for p in _run(page, changed, qa, seen=seen)} == {SPONSOR, "Street address"}
    [p] = _run(page, review, qa, seen=[seen[0], _q(SPONSOR, "Yes")])    # it showed another answer when we left
    assert p.field == SPONSOR and p.fix == "No"


WHOLE = "123 Main St, Ann Arbor, Michigan 48104"


def test_a_whole_address_box_that_is_already_right_passes_without_a_record(page):
    assert _run(page, _text("a", "Physical Address", WHOLE)) == []


@pytest.mark.parametrize("showing", ["9 Elm St, Ann Arbor, Michigan 48104", "123 Main St"])
def test_a_whole_address_box_showing_something_else_is_typed_again(page, showing):
    [p] = _run(page, _text("a", "Physical Address", showing))
    assert p.field == "Physical Address" and p.fix == WHOLE


def _pdf(name="SWE.pdf", content=None):
    return {"name": name, "mimeType": "application/pdf", "buffer": content or RESUME.read_bytes()}


UPLOAD = "<label for='r'>Resume</label><input id='r' type='file'>"


def test_the_attached_file_must_be_the_resume(page, tmp_path):
    assert _run(page, UPLOAD, files={"#r": _pdf()}) == []
    swapped = bytearray(RESUME.read_bytes())
    swapped[-2] ^= 1                                                  # same name and size, other bytes
    for payload in (_pdf(content=bytes(swapped)), _pdf("Cyber.pdf"), _pdf(content=b"%PDF-1.4 other")):
        assert [p.fix for p in _run(page, UPLOAD, files={"#r": payload})] == [None]
    assert _run(page, UPLOAD, files={"#r": _pdf()}, resume_sha256="0" * 64)   # the file on disk changed


def test_a_cleared_upload_needs_the_name_or_the_record(page):
    [p] = _run(page, UPLOAD)
    assert p.shown == "no file"
    assert _run(page, UPLOAD + "<p>SWE.pdf</p>") == []
    assert _run(page, UPLOAD, [{"label": "Resume", "kind": "file", "value": "resume", "error": None}]) == []
    [p] = _run(page, "<p>Attached: Cyber.pdf</p>")
    assert "Cyber.pdf" in p.shown


def test_without_a_parsed_resume_nothing_passes(page, monkeypatch):
    from jobagent import resume
    monkeypatch.setattr(resume, "structured", lambda kind: None)
    assert any("isn't parsed" in p.expected for p in _run(page, "<p>Review</p>"))


def test_gender_and_race_follow_the_applicants_own_answers(page):
    """A35: any applicant's, not only the author's."""
    profile = {**config.profile(), "eeo": {**config.profile()["eeo"], "gender": "Female"}}
    html = "<label for='g'>Gender</label><select id='g'><option>Female</option><option selected>{}</option></select>"
    assert _run(page, html.format("Female"), profile=profile) == []
    [p] = _run(page, html.format("Male"), profile=profile)
    assert p.fix == "Female"
