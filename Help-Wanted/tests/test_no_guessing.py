"""Nothing is guessed, accepted or clicked on the applicant's behalf (findings A6, A12, A14, A15, A19). Inline pages only."""
import json
from types import SimpleNamespace

import fake_site
import pytest
from playwright.sync_api import sync_playwright

from jobagent.apply import adapters, answers, forms
from jobagent.apply.forms import Snapshot, best_option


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


@pytest.mark.parametrize("options, pick", [(["Freedonia", "USA"], "USA"), (["United States Minor Outlying Islands", "United States of America"], "United States of America"),
                                          (["U.S.A.", "Freedonia"], "U.S.A."), (["US", "USA"], None), (["United States Minor Outlying Islands"], None)])
def test_the_united_states_by_its_other_names(options, pick):
    assert forms.best_option("United States", options, fuzzy=False) == pick


@pytest.mark.parametrize("want, options", [
    ("Yes", ["Yes, but only with sponsorship", "No"]),
    ("Yes", ["Yes, I will require sponsorship", "No"]),
    ("Yes", ["Yes, I am a citizen", "Yes, I hold a visa", "No"]),
    ("No", ["Yes", "No, I do not require sponsorship"]),
    ("1-2 years", ["2-3 years", "3-4 years"]),
    ("$20", ["$25", "$30"]),
    ("3", ["1-3 years", "3-5 years"]),
    ("Male", ["Female", "Woman"]),
    ("authorized to work", ["unauthorized to work"]),
    ("I am a veteran", ["I am not a veteran"]),
    ("I am a veteran", ["I am a protected veteran"]),
    ("United States", ["United States Minor Outlying Islands", "Canada"]),
    ("Chicago", ["Chicago Heights, Illinois, United States"]),
    ("Software Engineer", ["Software Engineering", "Hardware Engineer"]),
    ("University of Michigan", ["University of Michigan - Dearborn", "University of Michigan - Ann Arbor"]),
    ("Mobile", ["Home Cellular", "Work Cellular"]),
    ("Decline to answer", ["Yes", "No"]),
    ("University of Michigan", ["University of Michigan - Dearborn"]),
    ("University of Michigan", ["University of Michigan at Flint"]),
    ("University of Michigan", ["University of Michigan Online"]),
    ("University of Michigan", ["University of Michigan Law School"]),
    ("University of Michigan", ["University of Michigan (Dearborn)"]),
    ("University of Michigan - Dearborn", ["University of Michigan"]),
    ("Globex", ["Globex Advisory"]),
    ("Computer Science", ["Computer and Information Science"]),
    ("Chicago", ["Chicago, Illinois, United States"]),
    ("Bachelor's degree", ["Bachelor's Degree in Physics"]),
])
def test_a_near_miss_is_never_picked(want, options):
    assert best_option(want, options) is None


@pytest.mark.parametrize("want, options, hit", [
    ("Yes", ["Yes, I am authorized to work in the United States", "No"], 0),
    ("3", ["0-1 years", "2-4 years", "5+ years"], 1),
    ("6", ["0-1 years", "2-4 years", "5+ years"], 2),
    ("Michigan", ["MA", "MI", "MN"], 1),
    ("MI", ["Maine", "Michigan"], 1),
    ("United States", ["Canada", "United States of America"], 1),
    ("No, I do not require sponsorship", ["Yes", "No"], 1),
    ("University of Michigan", ["The University of Michigan (UM)", "Other"], 0),
    ("Chicago", ["Chicago, United States", "Boston, United States"], 0),
])
def test_clear_matches_still_work(want, options, hit):
    assert best_option(want, options) == options[hit]


def _combo(page, options, label, picks=True):
    """A type-ahead that always lists the same options; `picks` False: clicking one changes nothing."""
    page.set_content(f"""<input data-ja-id="c" role="combobox"><ul id="list"></ul><script>
      const box = document.querySelector('input'), list = document.getElementById('list');
      box.addEventListener('input', () => {{ list.innerHTML = {options!r}.map((t) => `<li role="option">${{t}}</li>`).join(''); }});
      list.addEventListener('click', (e) => {{ if ({str(picks).lower()}) box.value = e.target.innerText; list.innerHTML = ''; }});
    </script>""")
    return {"id": "c", "kind": "combobox", "label": label, "editable": True, "value": "", "options": []}


@pytest.mark.parametrize("label, value, options", [
    ("Location", "Chicago", ["Boston"]),                                   # a lone search hit is not the answer
    ("How did you hear about us?", "Job board", ["Agency", "Other"]),      # no neutral or first choice
    ("Phone Device Type", "Mobile", ["Main"]),
    ("School", "University of Michigan", ["University of Michigan - Flint", "University of Michigan - Dearborn", "Other"]),
])
def test_a_dropdown_without_the_answer_stays_empty(page, label, value, options):
    f = _combo(page, options, label)
    assert forms.fill_field(page, f, value, lambda v: None)
    assert page.locator("input").input_value() == ""


def test_a_school_that_is_not_listed_is_never_entered_as_other(page):
    f = _combo(page, ["Boston College", "Other"], "School")
    assert "NO_OPTION" in forms.fill_field(page, f, "University of Michigan", lambda v: None)
    assert page.locator("input").input_value() == ""


def test_a_click_that_picks_nothing_is_reported(page):
    f = _combo(page, ["Chicago, Illinois, United States"], "Location", picks=False)
    assert "page shows" in forms.fill_field(page, f, "Chicago, Illinois", lambda v: None)
    assert page.locator("input").input_value() == ""


def test_a_lone_workday_search_hit_is_taken_back(page):
    page.set_content("""<div data-automation-id="multiSelectContainer"><input data-ja-id="p"><div id="pills"></div></div>
      <script>document.querySelector('input').addEventListener('keydown', (e) => { if (e.key !== 'Enter') return;
        const pill = document.createElement('div'); pill.dataset.automationId = 'selectedItem'; pill.textContent = 'Referral';
        const x = document.createElement('span'); x.dataset.automationId = 'DELETE_charm'; x.textContent = 'x';
        x.onclick = () => pill.remove(); pill.append(x); document.getElementById('pills').append(pill); });</script>""")
    f = {"id": "p", "kind": "combobox", "prompt": True, "label": "How did you hear about us?", "value": "", "options": []}
    assert forms.fill_field(page, f, "Job board", lambda v: None)
    assert page.locator('[data-automation-id="selectedItem"]').count() == 0


def test_every_kind_of_field_is_read_back(page):
    page.set_content("""
      <input data-ja-id="t" value="old" oninput="if (this.value !== 'old') this.value = this.value.slice(0, 3)">
      <input data-ja-id="ph" type="tel" oninput="this.value = '+1 ' + this.value">
      <select data-ja-id="s" onchange="this.selectedIndex = 0"><option></option><option>Yes</option></select>
      <input data-ja-id="c" type="checkbox" onclick="setTimeout(() => this.checked = false, 0)">
      <div role="group"><button data-ja-id="b" type="button" aria-pressed="false">Yes</button></div>
      <input data-ja-id="x" type="checkbox">""")
    def fill(jid, kind, value, **kw):
        return forms.fill_field(page, {"id": jid, "kind": kind, "label": "Q", **kw}, value, lambda v: None)
    assert fill("t", "text", "Alexander") and page.locator('[data-ja-id="t"]').input_value() == "old"
    assert fill("ph", "tel", "(555) 010-0199") is None          # an added country code is the same number
    assert fill("s", "select", "Yes", options=["Yes"])
    assert fill("c", "checkbox_single", True)
    assert fill("g", "buttons", "Yes", options=["Yes"], option_ids=["b"])
    assert fill("g", "checkbox", ["Java", "Go"], options=["Java"], option_ids=["x"])
    assert not page.locator('[data-ja-id="x"]').is_checked()    # none ticked when one of them isn't offered


FORM = '<form><input type="text" id="name"></form>'


def _cookies(page, banner):
    page.set_content(FORM + banner + "<script>window.clicked = [];"
                     "document.addEventListener('click', (e) => window.clicked.push(e.target.innerText))</script>")
    adapters.dismiss_cookies(page, forms.snapshot(page))
    return page.evaluate("window.clicked")


def test_cookies_are_rejected_never_accepted(page):
    buttons = "<button>Accept all</button><button>OK</button><button>Got it</button>"
    assert _cookies(page, f'<div id="cookie-banner">We use cookies {buttons}<button>Reject all</button></div>') == ["Reject all"]
    assert _cookies(page, f'<div id="cookie-banner">We use cookies {buttons}</div>') == []
    assert page.locator("#cookie-banner").is_visible()          # not in the way: left alone
    assert _cookies(page, "<div><button>Close</button><button>Decline</button></div>") == []   # no cookie banner there


def test_a_banner_over_the_form_is_hidden_not_accepted(page):
    banner = '<div id="onetrust-banner" style="position:fixed;inset:0;background:#fff">Cookies <button>I agree</button></div>'
    assert _cookies(page, banner) == []
    assert not page.locator("#onetrust-banner").is_visible()


def _dialog(page, text):
    page.set_content(f'<div role="dialog">{text}<button onclick="document.title=\'agreed\'">I agree</button></div>')


def test_a_privacy_notice_is_accepted_only_when_allowed(page, monkeypatch):
    _dialog(page, "Please read our privacy notice.")
    with pytest.raises(adapters.Blocked, match="accept a privacy notice first"):
        adapters.accept_privacy_notice(page)
    monkeypatch.setattr(answers, "extra_answers", lambda: ())       # no saved answer: the adapter passes "not allowed"
    with pytest.raises(adapters.Blocked):
        adapters.Adapter().check(page, None, None)
    assert page.title() != "agreed"
    for extra in ("terms of use", "arbitration agreement", "a background check", "SMS messages"):
        _dialog(page, f"Privacy notice and {extra}.")
        with pytest.raises(adapters.Blocked):
            adapters.accept_privacy_notice(page, True)
        assert page.title() != "agreed"
    _dialog(page, "Please read our privacy notice.")
    assert adapters.accept_privacy_notice(page, True) and page.title() == "agreed"


@pytest.mark.parametrize("answer, allowed", [("Yes", True), ("True", True), ("No", False),
                                             ("Yes, except arbitration", False), ("FILL_IN", False), (None, False)])
def test_only_a_clear_yes_allows_privacy_notices(monkeypatch, answer, allowed):
    saved = () if answer is None else (("privacy (notice|policy|statement)|candidate privacy", answer),)
    monkeypatch.setattr(answers, "extra_answers", lambda: saved)
    assert adapters.ctx_allows_privacy(None) is allowed


def _workday(page, html):
    page.route("**/*", lambda route: route.fulfill(body=html, content_type="text/html"))
    page.goto("https://acme.wd5.myworkdayjobs.com/login")
    ctx = SimpleNamespace(mode="submit", accounts_in_dry_run=False, credentials=("alex@example.com", "test-password"),
                          workday_auth_attempts=0, workday_signin_tried=False, mailbox=None, create_accounts=False,
                          workday_account_created=False)
    with pytest.raises(adapters.Blocked, match="needs an account"):
        adapters.ADAPTERS["workday"].handle_auth(page, None, ctx)


def test_workday_creates_no_account_without_permission(page):
    _workday(page, """<input data-automation-id="email"><input type="password" data-automation-id="password">
      <input type="checkbox" data-automation-id="createAccountCheckbox">
      <button data-automation-id="createAccountSubmitButton" onclick="document.title='created'">Create Account</button>""")
    assert page.title() != "created" and not page.locator("input[type=checkbox]").is_checked()
    assert page.locator("input[type=password]").input_value() == ""


def test_workday_sign_in_that_fails_does_not_move_on_to_sign_up(page):
    _workday(page, """<input data-automation-id="email"><input type="password" data-automation-id="password">
      <button data-automation-id="signInSubmitButton">Sign In</button>
      <button data-automation-id="createAccountLink" onclick="document.title='creating'">Create Account</button>""")
    assert page.title() != "creating"


def test_greenhouse_codes_come_from_greenhouse_only():
    asked = {}
    mailbox = SimpleNamespace(wait_for=lambda *a, **kw: asked.update(kw))
    adapters.ADAPTERS["greenhouse"].email_code(SimpleNamespace(mailbox=mailbox, row=None), None)
    assert asked["domains"] == ("greenhouse.io", "greenhouse-mail.io")


def _snap(text, url="https://jobs.ashbyhq.com/acme/1/application", form=False):
    fields = [{"kind": "file", "label": "Resume"}] if form else []
    return Snapshot(fields, [], [], False, url, "", text, [])


def test_success_needs_new_wording_about_the_application():
    a = adapters.Adapter()
    done = "Thank you for applying."
    before = _snap("Join us", form=True)
    assert a.is_success(_snap(done), before)
    assert not a.is_success(_snap("Thank you for your interest in Acme."), before)
    assert not a.is_success(_snap("Thank you for your interest in Acme."))
    assert not a.is_success(_snap(done), _snap(f"{done} We read every one.", form=True))   # it was already there
    assert not a.is_success(_snap(done, form=True), before)                                # the form is still there
    assert a.is_success(_snap(done, "https://jobs.ashbyhq.com/acme/1/confirmation", form=True), before)
    assert not a.is_success(_snap("Apply now", "https://x/thank-you"), before)
    assert not a.is_success(_snap("You have already applied for this job. Application submitted."), before)
    assert adapters.ADAPTERS["workday"].is_success(_snap("Application Submitted"), before)


def _buttons(*texts, auto=""):
    return Snapshot([], [{"id": str(i), "text": t, "auto": auto} for i, t in enumerate(texts)], [], False, "", "", "", [])


@pytest.mark.parametrize("name", ["generic", "workday"])
def test_next_is_only_a_clear_next_step(name):
    a = adapters.adapter_for(name)
    for ok in ("Next", "Continue", "Save and Continue", "Review"):
        assert a.next_button(_buttons(ok))["text"] == ok
    for no in ("Submit", "Review and Submit", "Apply with LinkedIn", "Apply with Indeed", "Autofill with Resume",
               "I agree", "Confirm", "Finish", "OK", "Go"):
        assert a.next_button(_buttons(no)) is None
        assert no in ("Submit", "Finish") or a.submit_button(_buttons(no)) is None
    assert a.next_button(_buttons("Next", auto="submitButton")) is None


def test_an_unknown_workday_footer_button_is_not_next():
    snap = _buttons("Acknowledge", auto="pageFooterNextButton")
    snap.buttons.append({"id": "n", "text": "Next", "auto": ""})
    assert adapters.ADAPTERS["workday"].next_button(snap) is None


def test_a_school_alias_from_the_profile_counts():
    assert forms.school_match("University of Michigan", ["UMich", "Other"]) == "UMich"
    assert forms.school_match("University of Michigan", ["UMich", "University of Michigan"]) is None   # two of them
    assert forms.school_match("University of Michigan", ["University of Michigan - Dearborn", "Other"]) is None


AA = "Ann Arbor, Michigan, United States"


@pytest.mark.parametrize("want, options, hit", [
    ("Ann Arbor, Michigan", [AA, "Ann Arbor Charter Township, Michigan, United States"], 0),
    ("Ann Arbor, Michigan", ["Ann Arbor, MI, USA", "Ann Arbor, MN, USA"], 0),
    ("Ann Arbor, MI", ["Ann Arbor, Michigan, Washtenaw County, US", "Toledo, Ohio"], 0),
    ("Springfield, Illinois", ["Springfield, Missouri", "West Springfield, Illinois"], None),
    ("Springfield, Illinois", ["Springfield, IL, USA", "Springfield, Illinois, United States"], None),
    ("Springfield, Illinois", ["Springfield, Illinois Metropolitan Area", "Illinois"], None),
    ("Springfield, Illinois", ["Springfield, Illinois, Canada"], None),
])
def test_a_city_and_state_must_both_match(want, options, hit):
    assert best_option(want, options) == (None if hit is None else options[hit])


def test_the_greenhouse_location_type_ahead(browser):
    context = browser.new_context()
    site = fake_site.install(context)
    page = context.new_page()
    page.goto(site.url("greenhouse_simple"))
    f = next(f for f in forms.snapshot(page, "#application-form").fields if f["label"] == "Location (City)")
    assert forms.fill_field(page, f, "Ann Arbor, Michigan", lambda v: None) is None
    assert page.locator("#candidate-location").get_attribute("data-value") == AA
    context.close()


TWO_LEVELS = """<div data-automation-id="multiSelectContainer"><input data-ja-id="p"><div id="pills"></div></div>
  <div id="list" style="position:absolute;top:0;left:0;right:0;height:300px;background:#fff" hidden></div><button id="below">Below</button>
  <script>const menu = MENU, list = document.getElementById('list'), box = document.querySelector('input'); let level = 0;
    const show = (names, deep) => { list.hidden = false; list.style.top = '30px'; level = deep; list.replaceChildren(...names.map((n) => {
      const o = document.createElement('div'); o.setAttribute('role', 'option'); o.textContent = n;
      o.onclick = () => deep === 1 ? show(menu[n], 2) : pick(n); return o; })); };
    const pick = (n) => { const pill = document.createElement('div'); pill.dataset.automationId = 'selectedItem'; pill.textContent = n;
      document.getElementById('pills').append(pill); list.hidden = true; level = 0; };
    box.onclick = () => show(Object.keys(menu), 1);
    document.addEventListener('keydown', (e) => { if (e.key !== 'Escape') return;
      if (level === 2) show(Object.keys(menu), 1); else { list.hidden = true; level = 0; } });</script>"""


@pytest.mark.parametrize("under, picked", [
    (["Corporate Website"], "Corporate Website"), (["Our careers page"], "Our careers page"),        # the only choice under a true heading
    (["Example.com", "Careers Website"], "Careers Website"), (["Example.com", "Example app"], None), (["Facebook"], None)])   # two others: not guessed
def test_a_two_level_how_did_you_hear_menu(page, under, picked):
    page.set_content(TWO_LEVELS.replace("MENU", json.dumps({"Job Board": ["Indeed", "LinkedIn"], "Corporate Website": under})))
    f = {"id": "p", "kind": "combobox", "prompt": True, "label": "How Did You Hear About Us?", "value": "", "options": []}
    err = forms.fill_field(page, f, "Corporate Website", lambda v: None)
    forms.close_list(page)
    pills = page.locator('[data-automation-id="selectedItem"]').all_inner_texts()
    assert (pills, bool(err)) == ([picked] if picked else [], not picked)
    assert not forms.visible_option_texts(page)          # an open list would cover the next fields
    page.locator("#below").click(timeout=1500)


def test_the_only_choice_of_another_menu_is_not_picked(page):
    page.set_content(TWO_LEVELS.replace("MENU", json.dumps({"United States": ["Puerto Rico"]})))
    f = {"id": "p", "kind": "combobox", "prompt": True, "label": "Country", "value": "", "options": []}
    assert forms.fill_field(page, f, "United States", lambda v: None)
    assert page.locator('[data-automation-id="selectedItem"]').count() == 0


def test_workdays_unnamed_upload_box_is_the_resume_only_in_its_resume_section(page):
    box = '<div data-fkit-id="{0}"><div data-automation-id="formField-"><label id="l{0}">{1}</label>' \
          '<div aria-labelledby="l{0}"><input type="file" aria-labelledby="l{0}"></div></div></div>'
    page.set_content(box.format("resumeAttachments--attachments", "Upload a file (5MB max)") + box.format("other--files", "Upload a file (5MB max)")
                     + box.format("resumeAttachments--x", "Transcript"))
    labels = [f["label"] for f in forms.snapshot(page).fields]
    assert labels == ["Resume/CV — Upload a file (5MB max)", "Upload a file (5MB max)", "Transcript"]


@pytest.mark.parametrize("menu, prompt, read", [
    ({"Partial List (First 500 Entries)": ["Art"], "All": ["Art"]}, True, []),
    ({"Partial List (First 500 Entries)": ["Art"], "All": ["Art"]}, False, ["Partial List (First 500 Entries)", "All"]),
    ({"Allergy Science": [], "All": []}, True, ["Allergy Science", "All"])])
def test_browse_headings_are_not_answers(page, menu, prompt, read):
    page.set_content(TWO_LEVELS.replace("MENU", json.dumps(menu)))
    f = {"id": "p", "kind": "combobox", "prompt": prompt, "label": "Field of Study", "value": "", "options": []}
    forms.load_dropdown_options(page, [f])
    assert f["options"] == read


@pytest.mark.parametrize("major, listed, picked", [
    ("Computer Science", ["Computer and Information Science", "Computer and Information Sciences", "Other"], "Computer and Information Science"),
    ("Computer Science", ["Computer and Information Science", "Computer Science"], "Computer Science"),
    ("Computer Science", ["Computer Science and Nursing", "Other"], None), ("Computer Science", ["Other"], None),
    ("Mechanical Engineering", ["Mechanical and Aerospace Engineering", "Other"], None)])
def test_a_major_takes_only_its_known_broader_field(page, major, listed, picked):
    f = _combo(page, listed, "Field of Study")
    err = forms.fill_field(page, f, major, lambda v: None)
    assert (page.locator("input").input_value(), bool(err)) == (picked or "", not picked)
