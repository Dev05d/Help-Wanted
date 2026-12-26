"""Long dropdowns are searched for setup's answer instead of being read to the end. Local, made-up pages."""
import json

import pytest
from playwright.sync_api import sync_playwright

from jobagent.apply import answers, forms


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    page = browser.new_page()
    yield page
    page.close()


TOWNS = [f"Town {i:04d} College (OH)" for i in range(1790)]
SEARCHED = """<input data-ja-id="c" role="combobox"><div id="list" style="height:200px;overflow-y:auto"></div><script>
  const all = OPTIONS, creates = CREATES, screen = SCREEN, box = document.querySelector('input'), list = document.getElementById('list');
  window.typed = []; window.picked = null; let shown = 0, hits = [];
  const more = () => { for (const t of hits.slice(shown, shown + screen)) { const o = document.createElement('div'); o.setAttribute('role', 'option');
      o.style.height = '30px'; o.textContent = t; o.onclick = () => { window.picked = t; box.value = t; list.innerHTML = ''; }; list.append(o); } shown += screen; };
  const draw = () => { const w = box.value.toLowerCase(); hits = all.filter((t) => t.toLowerCase().includes(w));
      if (creates && box.value) hits.push('Create "' + box.value + '"'); list.innerHTML = hits.length ? '' : '<div role="option">No options</div>'; shown = 0; more(); };
  box.addEventListener('click', draw); box.addEventListener('input', () => { if (box.value) window.typed.push(box.value); draw(); });
  box.addEventListener('keydown', (e) => { if (e.key === 'Escape') list.innerHTML = ''; });
  list.addEventListener('scroll', () => { if (list.scrollTop + list.clientHeight > list.scrollHeight - 60) more(); });
</script>"""


def _list(page, options, creates=False, screen=5000, **more):
    page.set_content(SEARCHED.replace("OPTIONS", json.dumps(options)).replace("CREATES", json.dumps(creates)).replace("SCREEN", str(screen)))
    return {"id": "c", "kind": "combobox", "label": "Which college did you attend?", "editable": True, "value": "", "options": [], "required": True, **more}


def _wants(value):
    """As answers.to_type: the words without the choices, one of the choices with them."""
    return lambda f: (forms.best_option(value, f["options"], fuzzy=False) if f["options"] else value)


@pytest.mark.parametrize("screen", [5000, 70])
def test_a_long_list_is_searched_not_read(page, screen):
    f = _list(page, [*TOWNS, "Quillfeather University"], screen=screen)
    forms.load_dropdown_options(page, [f], _wants("Quillfeather University"))
    assert f["options"] == ["Quillfeather University"]
    assert page.evaluate("[window.picked, document.querySelector('input').value]") == [None, ""]   # nothing chosen, no text left
    assert forms.fill_field(page, f, f["options"][0], lambda v: None) is None and page.evaluate("window.picked") == "Quillfeather University"


@pytest.mark.parametrize("value, options, found", [
    ("Yes", ["Yes", "No", "Unsure"], ["Yes"]), ("No", ["Yes", "No", "Not now"], ["No", "Not now"]),
    ("Illinois", ["CA", "IL", "OH"], ["IL"]), ("United States", ["Freedonia", "USA"], ["USA"]), ("The Quill School", ["Quill School", "Other"], ["Quill School"])])
def test_a_short_list_is_typed_into_too(page, value, options, found):
    f = _list(page, options, label="Something")
    forms.load_dropdown_options(page, [f], _wants(value))
    assert f["options"] == found and page.evaluate("[window.picked, document.querySelector('input').value]") == [None, ""]


def test_nothing_that_matches_shows_all_the_choices(page):
    f = _list(page, ["Red", "Green"], label="Favourite colour")
    forms.load_dropdown_options(page, [f], _wants("Blue"))
    assert f["options"] == ["Red", "Green"] and page.evaluate("window.typed.length") > 0


def test_a_box_that_only_suggests_is_left_for_filling(page):
    f = _list(page, ["Springfield, Illinois", "Springfield, Ohio"], label="Location (City)")
    page.evaluate("box.addEventListener('click', () => { list.innerHTML = ''; })")   # nothing until something is typed
    forms.load_dropdown_options(page, [f], _wants("Springfield"))
    assert f["options"] == [] and page.evaluate("window.typed") == []


def test_without_an_answer_a_short_list_is_only_read(page):
    f = _list(page, ["Yes", "No", "Unsure"])
    forms.load_dropdown_options(page, [f], lambda f: None)
    assert f["options"] == ["Yes", "No", "Unsure"] and page.evaluate("window.typed") == []


@pytest.mark.parametrize("creates", [False, True])
def test_not_found_by_typing_means_the_whole_list_is_read(page, creates):
    f = _list(page, [*TOWNS, "Other"], creates=creates)
    forms.load_dropdown_options(page, [f], _wants("Quillfeather University"))
    assert page.evaluate("window.typed.length") > 0 and len(f["options"]) == 1791 and "Other" in f["options"]
    assert page.evaluate("document.querySelector('input').value") == ""


def test_no_answer_in_setup_means_the_whole_list_is_read(page):
    f = _list(page, TOWNS)
    forms.load_dropdown_options(page, [f], lambda f: None)
    assert len(f["options"]) == 1790 and page.evaluate("window.typed") == []


def test_what_the_search_shows_must_still_settle_the_question(page):
    f = _list(page, [*TOWNS, "Quillfeather University--North", "Quillfeather University--South"])
    forms.load_dropdown_options(page, [f], _wants("Quillfeather University"))   # two campuses: not for the program to choose
    assert len(f["options"]) == 1792


def test_a_workday_search_box_is_left_for_filling(page):
    f = _list(page, [*TOWNS, "Quillfeather University"], prompt=True)
    forms.load_dropdown_options(page, [f], _wants("Quillfeather University"))
    assert f["options"] == [] and page.evaluate("window.typed") == []


BUTTON = """<button data-ja-id="c" aria-haspopup="listbox">Select One</button><div id="list" role="listbox" style="height:200px;overflow-y:auto"></div><script>
  const all = OPTIONS, list = document.getElementById('list'), button = document.querySelector('button'); window.picked = null; let word = '';
  button.onclick = () => { word = ''; list.innerHTML = all.map((t) => `<div role="option" style="height:30px">${t}</div>`).join(''); };
  button.addEventListener('keydown', (e) => { if (e.key === 'Escape') { list.innerHTML = ''; return; }
    if (e.key === ' ') { window.picked = 'space'; e.preventDefault(); return; }
    if (e.key.length === 1) { word += e.key.toLowerCase(); const at = [...list.children].find((o) => o.textContent.toLowerCase().startsWith(word)); if (at) list.scrollTop = at.offsetTop; } });
</script>"""


@pytest.mark.parametrize("listed, whole", [("Old Freedonia", False), ("Old Freedonia Islands", True)])
def test_a_list_without_a_search_box_jumps_there(page, listed, whole):
    page.set_content(BUTTON.replace("OPTIONS", json.dumps([*TOWNS[:200], listed])))
    f = {"id": "c", "kind": "combobox", "label": "Country", "value": "", "options": [], "required": True}
    asked = []
    forms.load_dropdown_options(page, [f], lambda f: asked.append(len(f["options"])) or _wants("Old Freedonia")(f))
    assert listed in f["options"] and page.evaluate("window.picked") is None   # a space would have picked something
    assert asked == ([0] if whole else [0, len(f["options"])])   # another name: not taken from a part of the list


def test_a_native_list_keeps_all_its_choices(page):
    page.set_content('<label for="s">College</label><select id="s"><option value="">Select</option>' + "".join(f"<option>{t}</option>" for t in TOWNS) + "</select>")
    assert len(forms.snapshot(page).fields[0]["options"]) == 1790


def test_setup_gives_the_words_to_type():
    from jobagent import config
    p = config.profile()
    f = {"id": "1", "label": "Country", "kind": "combobox", "options": [], "required": True, "nth": 0, "value": ""}
    row = {"id": "j", "company": "Initech", "title": "Software Intern", "locations": '["Austin, TX"]', "ats": "greenhouse", "url": "", "description": "", "resume_type": None}
    country = p["contact"]["address"]["country"]
    assert answers.to_type(f, [f], p, row) == country
    assert answers.to_type({**f, "options": ["Old Freedonia", country]}, [f], p, row) == country
    assert answers.to_type({**f, "options": ["Old Freedonia"]}, [f], p, row) is None
    assert answers.to_type({**f, "label": "Favourite colour"}, [f], p, row) is None


ROW = {"id": "j", "company": "Initech", "title": "Software Intern", "locations": '["Austin, TX"]', "ats": "greenhouse", "url": "", "description": "", "resume_type": None}


@pytest.mark.parametrize("label, said, options, want", [
    ("Do you like tea?", "No", ["No", "Not now"], "No"), ("Do you like tea?", "No", ["No - I only drink coffee"], None),   # the rest of the list may hold a better one
    ("Degree", "Master's", ["Master of Science in Engineering Management"], None), ("Degree", "Master's Degree", ["Master's Degree"], "Master's Degree"),
    ("What is your home town?", "Springfield", ["Springfield (IL)"], "Springfield (IL)"), ("What is your citizenship?", "Freedonia", ["Freedonia"], "Freedonia"),
    ("What is your citizenship?", "Freedonia", ["Freedonia (by birth)"], None)])
def test_a_part_of_the_list_settles_only_what_is_sure(monkeypatch, label, said, options, want):
    from jobagent import config
    f = {"id": "1", "label": label, "kind": "combobox", "options": options, "required": True, "nth": 0, "value": "", "typed": said}
    monkeypatch.setattr(answers, "_settled", lambda *a: options[0])
    monkeypatch.setattr(answers, "_deterministic", lambda *a: None)
    assert answers.to_type(f, [f], config.profile(), ROW) == want


def test_an_approved_answer_keeps_its_whole_list(monkeypatch):
    from jobagent import approvals, config
    f = {"id": "1", "label": "Country", "kind": "combobox", "options": ["Freedonia", "Other"], "required": True, "nth": 0, "value": ""}
    approvals.approve(approvals.propose(f, "Initech", "Software Intern", "j", "", "none"), "Freedonia", "company")
    try:
        assert answers.to_type({**f, "options": []}, [f], config.profile(), ROW) is None
        assert answers.to_type({**f, "options": []}, [f], config.profile(), {**ROW, "company": "Another"}) is not None
    finally:
        approvals.forget(f)


DRAWN = """<input data-ja-id="c" role="combobox"><div id="list" style="height:200px;overflow-y:auto;position:relative"></div><script>
  const all = OPTIONS, box = document.querySelector('input'), list = document.getElementById('list'); window.typed = [];
  let hits = [], open = false;
  const rows = () => { if (!open) return; const at = Math.floor(list.scrollTop / 30); list.innerHTML = `<div style="height:${hits.length * 30}px"></div>` +
      hits.slice(at, at + ROWS).map((t, i) => `<div role="option" style="position:absolute;top:${(at + i) * 30}px;height:30px">${t}</div>`).join(''); };
  const draw = () => { open = true; hits = all.filter((t) => t.toLowerCase().includes(box.value.toLowerCase())); rows(); };
  box.addEventListener('click', draw); box.addEventListener('input', () => { if (box.value) window.typed.push(box.value); draw(); });
  box.addEventListener('keydown', (e) => { if (e.key === 'Escape') { open = false; list.innerHTML = ''; } }); list.addEventListener('scroll', rows);
</script>"""


@pytest.mark.parametrize("deep", [False, True])
def test_a_list_that_draws_only_what_shows_is_read_whole_after_a_failed_search(page, deep):
    page.set_content(DRAWN.replace("OPTIONS", json.dumps(TOWNS[:181])).replace("ROWS", "12"))
    f = {"id": "c", "kind": "combobox", "label": "Which college did you attend?", "editable": True, "value": "", "options": [], "required": True}
    forms.load_dropdown_options(page, [f], lambda f: None if f["options"] or deep and not f.get("deep") else "Quillfeather University")
    assert page.evaluate("window.typed.length") > 0 and f["options"] == TOWNS[:181]


def test_a_prefilled_degree_is_not_searched(page):
    f = _list(page, [*TOWNS, "Bachelor of Science"], label="Degree", value="Bachelor of Science")
    forms.load_dropdown_options(page, [f], lambda f: "Bachelor of Science")
    assert page.evaluate("window.typed") == []


@pytest.mark.parametrize("options, company, want", [(["Initech Jobs Career Site", "LinkedIn", "Job Fair"], "Initech", "Initech Jobs Career Site"), (["Campus", "Job Board", "Referral"], "Initech", "Job Board"),
                                                    (["Campus", "Referral"], "Initech", None), (["Campus", "Job Board", "Referral"], "", None)])
def test_how_did_you_hear_in_a_list_read_only_while_filling(options, company, want):
    f = {"label": "How Did You Hear About Us?", **({"company": company} if company else {})}
    assert forms._heard_here(f, "Career website or company website", options) == want
    assert forms._heard_here({**f, "label": "Which job board do you like?"}, "Career website or company website", options) is None


@pytest.mark.parametrize("label, digits_only, want", [("What hourly rate do you expect?", True, "31"), ("What hourly rate do you expect?", False, None), ("What salary do you expect?", True, None)])
def test_a_pay_box_records_what_it_really_holds(page, label, digits_only, want):
    page.set_content(f'<input data-ja-id="p" oninput="if ({str(digits_only).lower()}) this.value = this.value.replace(/[^0-9]/g, \'\')">')
    f = {"id": "p", "kind": "text", "label": label, "value": "", "options": []}
    err = forms.fill_field(page, f, "$31 or more, or the posted pay", lambda v: None)
    assert (err is None) is (want is not None or not digits_only)
    assert forms.kept_number(page, f, "$31 or more, or the posted pay") == want


FILLED = BUTTON.replace(">Select One<", ">None at all<")


@pytest.mark.parametrize("more, setup, read", [
    ({}, None, True), ({}, "Nothing", True),             # a draft from an earlier run: the answer in it has to be checked against the choices
    ({}, "None at all", False), ({"required": False}, None, False), ({"editable": True}, None, False), ({"prompt": True}, None, False)])
def test_a_dropdown_filled_by_an_earlier_draft_is_read_too(page, more, setup, read):
    page.set_content(FILLED.replace("OPTIONS", json.dumps(["None at all", "1 year", "2 years"])))
    f = {"id": "c", "kind": "combobox", "label": "How much experience do you have?", "value": "None at all", "options": [], "required": True, **more}
    forms.load_dropdown_options(page, [f], lambda f: setup)
    assert f["options"] == (["None at all", "1 year", "2 years"] if read else [])
    assert page.evaluate("window.picked") is None and page.locator("button").inner_text() == "None at all" and page.locator("[role=option]").count() == 0


ABOVE = """<form><label for="n">Name</label><input id="n"><div><h2>Terms</h2><p>I certify that my answers are true and complete.</p>
  <div><input type="checkbox" id="b" required><label for="b">LABEL</label></div></div></form>"""


@pytest.mark.parametrize("label, whole", [("Check this box to confirm the statement above.", True), ("I agree to the above terms", True), ("I like the work", False), ("I certify the above is true", False)])
def test_a_box_about_the_statement_above_carries_the_statement(page, label, whole):
    page.set_content(ABOVE.replace("LABEL", label))
    [box] = [f for f in forms.snapshot(page).fields if f["kind"] == "checkbox_single"]
    assert box["label"] == ("I certify that my answers are true and complete. " if whole else "Terms — ") + label
