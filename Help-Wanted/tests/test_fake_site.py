"""The fake Greenhouse and Ashby pages (tests/fake_site.py): the program reads every field as expected.yaml says, can
fill and submit them, and nothing reaches the network."""
from pathlib import Path

import fake_site
import pytest
import yaml

from jobagent.apply import adapters, forms

EXPECTED = yaml.safe_load((Path(__file__).parent / "fake_forms/expected.yaml").read_text(encoding="utf-8"))
PAGES = list(fake_site.JOBS)


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def context(browser):
    c = browser.new_context()
    c.set_default_timeout(5000)
    yield c
    c.close()


def _expected(name):
    return [e for e in EXPECTED if e["page"] == name]


def _open(context, name, **settings):
    site = fake_site.install(context)
    vars(site).update(settings)
    page = context.new_page()
    row = site.row(name)
    page.goto(adapters.adapter_for(row["ats"]).start_url(row), wait_until="load")
    return site, page


def _fields(page, name):
    adapter = adapters.adapter_for(fake_site.JOBS[name][0])
    return {f["label"]: f for f in forms.snapshot(page, adapter.root).fields if adapter.relevant(f)}


@pytest.mark.parametrize("name", PAGES)
def test_every_field_is_read(context, name):
    _, page = _open(context, name)
    if any("after" in e for e in _expected(name)):
        assert page.evaluate(adapters._GH_BLOCKS_JS, "edu") is True
    fields = _fields(page, name)
    assert sorted(fields) == sorted(e["label"] for e in _expected(name))
    for e in _expected(name):
        f = fields[e["label"]]
        assert (f["kind"], f["required"]) == (e["field"], e["required"]), e["label"]
        options = f.get("options")
        if f["kind"] == "combobox":  # listed only once open (load_dropdown_options waits much longer for real sites)
            page.locator(f'[data-ja-id="{f["id"]}"]').click()
            options = forms.visible_option_texts(page)
            page.keyboard.press("Escape")
        if "options" in e:
            assert options == e["options"], e["label"]
    assert not forms.snapshot(page, None).captcha


@pytest.mark.parametrize("name", PAGES)
def test_the_expected_answers_can_be_entered_and_submitted(context, name, tmp_path):
    """No model: enter expected.yaml with the program's own fill_field. Fields to ask about get a stand-in."""
    site, page = _open(context, name)
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4")
    if any("after" in e for e in _expected(name)):
        page.evaluate(adapters._GH_BLOCKS_JS, "edu")
    fields = _fields(page, name)
    for e in _expected(name):
        if e.get("blank"):
            continue
        f = fields[e["label"]]
        value = e.get("value")
        if e.get("ask"):
            value = True if f["kind"] == "checkbox_single" else "test"
            if f["kind"] == "combobox":
                value = e["options"][0]
        # fill_field waits like it does on a real site (~1 s a dropdown): use it for two of them, click through the rest
        if f["kind"] == "combobox" and f["label"] not in ("Country", "Location (City)"):
            page.locator(f'[data-ja-id="{f["id"]}"]').click()
            page.locator(".select__menu").get_by_role("option", name=value, exact=True).click()
        else:
            f["options"] = e.get("options")
            assert forms.fill_field(page, f, value, lambda _: resume) is None, e["label"]
    adapter = adapters.adapter_for(fake_site.JOBS[name][0])
    adapters.click_button(page, adapter.submit_button(forms.snapshot(page, None)))
    page.wait_for_url("**/confirmation")
    assert adapter.is_success(forms.snapshot(page, None))
    [sent] = site.submissions
    assert sent["page"] == name and list(sent["files"].values()) == ["resume.pdf"]
    assert len(sent["fields"]) >= len(_expected(name)) - 1
    assert site.blocked == []


def _fill_minimum(page, tmp_path):
    """Just enough of the Ashby page to pass its own required-field check."""
    resume = tmp_path / "my resume.pdf"
    resume.write_bytes(b"%PDF-1.4")
    for selector in ("#_systemfield_name", "#_systemfield_email", "#phone", "#q_why"):
        page.fill(selector, "alex@example.com")
    page.set_input_files("#_systemfield_resume", str(resume))
    for yes in page.get_by_role("button", name="Yes").all():
        yes.click()
    page.check("#q_level_1")
    page.check("#q_offices_0")


def test_an_incomplete_form_is_not_posted(context):
    site, page = _open(context, "ashby_simple")
    page.click("text=Submit Application")
    assert "required fields" in page.inner_text("[role=alert]")
    assert site.submissions == []


@pytest.mark.parametrize("mode", fake_site.AFTER_SUBMIT)
def test_after_submit(context, tmp_path, mode):
    site, page = _open(context, "ashby_simple", after_submit=mode)
    _fill_minimum(page, tmp_path)
    assert page.inner_text(".file-name") == "my resume.pdf"
    with page.expect_response("**/_submit"):
        page.click("text=Submit Application")
    page.wait_for_timeout(200)
    assert [s["files"] for s in site.submissions] == [{"_systemfield_resume": "my resume.pdf"}]
    assert site.submissions[0]["fields"]["q_offices"] == ["Austin, TX"]
    snap = forms.snapshot(page, None)
    assert adapters.adapter_for("ashby").is_success(snap) == (mode == "confirm")
    assert snap.captcha == (mode == "captcha")
    assert bool(snap.errors) == (mode == "error")
    assert site.off_site == ([fake_site.OFF_SITE] if mode == "redirect_off_site" else [])
    assert ("security code" in snap.text) == (mode == "code")
    if mode == "code":
        for i, ch in enumerate("ABCD1234"):
            page.fill(f"#security-input-{i}", ch)
        page.click("text=Submit Application")
        page.wait_for_url("**/confirmation")
        assert site.codes == ["ABCD1234"] and len(site.submissions) == 1


def test_nothing_else_is_reachable(context):
    site, page = _open(context, "greenhouse_simple")
    others = ["https://tracker.example/pixel.png", "https://job-boards.greenhouse.io/otherboard/jobs/1",
              "http://jobs.ashbyhq.com/examplecorp/3001"]
    page.evaluate("""(urls) => Promise.all(urls.map((u) => new Promise((done) => {
      const img = document.createElement('img'); img.onerror = img.onload = done; img.src = u;
      document.body.appendChild(img); })))""", others[:2])
    with pytest.raises(Exception, match="net::"):
        page.goto(others[2])
    assert site.blocked == others


def test_the_cookie_banner_records_the_choice(context):
    _, page = _open(context, "greenhouse_simple")
    assert page.evaluate("window.__cookies") is None
    page.click("text=Reject all")
    assert page.evaluate("window.__cookies") == "reject"


def test_the_pre_submit_thank_you_text_can_be_left_out(context):
    site, page = _open(context, "greenhouse_simple")
    assert "Thank you for your interest in Example Corp" in page.inner_text("body")
    site.interest_text = False
    page.reload()
    assert "Thank you" not in page.inner_text("body")
