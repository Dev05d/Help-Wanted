"""Resume types come from settings.yaml, and a job gets exactly its own file or stops (finding A9)."""
import pytest
import yaml

from conftest import write_pdf
from jobagent import config, resume, sites
from jobagent.apply import runner
from jobagent.apply.adapters import _REMOVE_OLD_RESUMES_JS
from jobagent.rules import pick_resume

TITLES = [
    ("Software Engineer Intern", "SWE"),
    ("Machine Learning Engineer Intern", "SWE"),
    ("Full-Stack Developer Intern", "SWE"),
    ("Site Reliability Engineering Intern", "SWE"),
    ("Data Engineer Intern - Summer 2027", "SWE"),
    ("Embedded Firmware Intern", "SWE"),
    ("iOS Intern", "SWE"),
    ("AI/ML Engineering Intern", "SWE"),
    ("Security Software Engineer Intern", "Cyber"),
    ("Cybersecurity Analyst Intern", "Cyber"),
    ("SOC Analyst Intern", "Cyber"),
    ("Threat Intelligence Intern", "Cyber"),
    ("Vulnerability Management Intern", "Cyber"),
    ("Penetration Testing Intern", "Cyber"),
    ("AppSec Intern", "Cyber"),
    ("Incident Response Intern", "Cyber"),
    ("GRC Intern", "Cyber"),
    ("Identity and Access Management Intern", "Cyber"),
    ("Data Analyst Intern", "Generic"),
    ("Technology Consultant Intern", "Generic"),
    ("Social Security Benefits Intern", "Generic"),
    ("Securities Research Intern", "Generic"),
    ("SoC Design Verification Intern", "Generic"),
    ("Email Marketing Intern", "Generic"),
]


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An own materials/ folder; each file says which type it is."""
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(resume, "DIR", tmp_path / "config/resumes")
    monkeypatch.setattr(resume, "_cache", {})
    (tmp_path / "materials/tailored").mkdir(parents=True)
    for kind in ("SWE", "Cyber", "Generic"):
        write_pdf(tmp_path / f"materials/{kind}.pdf", [f"resume {kind}"])
    return tmp_path


def _upload(row, accept=""):
    return runner.resolve_file({}, row, "resume", accept)


@pytest.mark.parametrize(("title", "kind"), TITLES)
def test_title_picks_the_type(title, kind):
    assert pick_resume(title, "Software") == kind


def test_each_type_gets_its_own_file(home):
    for kind in config.resume_types():
        assert _upload({"id": "abc", "resume": kind}) == home / f"materials/{kind}.pdf"


@pytest.mark.parametrize("key", [None, "", "SDE", "AIE", "../x", "tailored/../SWE"])
def test_unknown_type_stops(home, key):
    with pytest.raises(sites.Blocked):
        resume.source(key)
    with pytest.raises(sites.Blocked):
        _upload({"id": "abc", "resume": key})


def test_missing_file_stops_and_no_other_is_sent(home):
    (home / "materials/Cyber.pdf").unlink()
    (home / "materials/Cyber.docx").write_bytes(b"%PDF-1.4")  # no .docx fallback either
    with pytest.raises(sites.Blocked, match="materials/Cyber.pdf is missing"):
        _upload({"id": "abc", "resume": "Cyber"})
    assert resume.structured("Cyber") is None


def test_not_a_pdf_stops(home):
    (home / "materials/SWE.pdf").write_bytes(b"PK\x03\x04 a renamed docx")
    with pytest.raises(sites.Blocked, match="not a PDF"):
        resume.source("SWE")


def test_link_out_of_materials_stops(home):
    write_pdf(home / "outside.pdf", ["someone else's"])
    (home / "materials/SWE.pdf").unlink()
    (home / "materials/SWE.pdf").symlink_to(home / "outside.pdf")
    with pytest.raises(sites.Blocked, match="outside materials"):
        resume.source("SWE")


@pytest.mark.parametrize("file", ["../x.pdf", "materials/../x.pdf", "/etc/x.pdf", "config/x.pdf", "materials"])
def test_path_out_of_materials_is_refused(monkeypatch, file):
    monkeypatch.setattr(config, "settings", lambda: {"resumes": {"A": {"file": file}}})
    with pytest.raises(SystemExit, match="under materials"):
        config.resume_types()


def test_tailored_file_wins_for_its_job_only(home):
    write_pdf(home / "materials/tailored/abc123.pdf", ["tailored"])
    row = {"id": "abc123", "resume": "SWE"}
    assert resume.of(row) == "tailored/abc123" and _upload(row) == home / "materials/tailored/abc123.pdf"
    assert _upload({"id": "other", "resume": "SWE"}) == home / "materials/SWE.pdf"
    assert "tailored/abc123" in resume.keys() and "abc123.pdf" in resume.file_names()
    assert resume.of({"id": "../SWE", "resume": "Cyber"}) == "Cyber"
    assert resume.of(None) is None and resume.of({"id": "abc123"}) is None


def test_a_broken_tailored_file_stops_instead_of_using_the_type(home):
    (home / "materials/tailored/abc.pdf").symlink_to(home / "materials/tailored/gone.pdf")
    with pytest.raises(sites.Blocked):
        _upload({"id": "abc", "resume": "SWE"})


def test_form_that_takes_no_pdf_stops(home):
    row = {"id": "abc", "resume": "SWE"}
    assert _upload(row, ".pdf,.docx") == home / "materials/SWE.pdf"
    with pytest.raises(sites.Blocked, match="doesn't take PDF"):
        _upload(row, ".doc,.docx")


def test_missing_transcript_stops(home):
    with pytest.raises(sites.Blocked, match="transcript"):
        runner.resolve_file({"transcript": "materials/Transcript.pdf"}, None, "transcript", "")


def test_parsed_copy_of_a_tailored_resume(home):
    write_pdf(home / "materials/tailored/abc.pdf", ["Acme University Diploma", "Initech Intern", "Built things. " * 20])

    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            when = {"start": "2020-01", "end": "2021-01"}
            return {"experience": [{"company": "Initech", "title": "Intern", **when}],
                    "education": [{"school": "Acme University", "degree": "Diploma", "level": "other", **when}]}

    assert resume.parse("tailored/abc", FakeLLM()) == home / "config/resumes/tailored/abc.yaml"
    assert resume.structured("tailored/abc")["education"][0]["school"] == "Acme University"


@pytest.mark.parametrize(("types", "why"), [
    (None, "at least one"),
    ({}, "at least one"),
    ({"A": {"file": "materials/a.pdf", "titles": "x"}}, "exactly one"),
    ({"A": {"file": "materials/a.pdf"}, "B": {"file": "materials/b.pdf"}}, "exactly one"),
    ({"A": {"file": "materials/a.pdf", "titles": "("}, "B": {"file": "materials/b.pdf"}}, "not a valid pattern"),
    ({"A": {"file": "materials/a.pdf", "titles": ""}, "B": {"file": "materials/b.pdf"}}, "must be a pattern"),
    ({"a/b": {"file": "materials/a.pdf"}}, "type name"),
    ({"A": {}}, "under materials"),
])
def test_wrong_settings_stop(monkeypatch, types, why):
    monkeypatch.setattr(config, "settings", lambda: {"resumes": types})
    with pytest.raises(SystemExit, match=why):
        config.resume_types()


WHEN = {"start": "2020-01", "end": "2021-01"}
SCHOOL = {"school": "Acme University", "degree": "Diploma", "level": "other", **WHEN}
JOB = {"company": "Initech", "title": "Intern", **WHEN}


def _replies(data):
    class FakeLLM:
        def json_chat(self, system, user, max_tokens):
            return data
    return FakeLLM()


@pytest.mark.parametrize("lines", [[], ["Acme University", "Initech Intern"]])
def test_a_resume_without_readable_text_is_not_parsed(home, lines):
    write_pdf(home / "materials/SWE.pdf", lines)
    with pytest.raises(ValueError, match="no readable text: export it as a text PDF, not a scan"):
        resume.parse("SWE", _replies({"education": [SCHOOL], "experience": [JOB]}))
    assert not (home / "config/resumes/SWE.yaml").exists()


@pytest.mark.parametrize(("data", "why"), [
    ({"experience": [JOB]}, "no education"),
    ({"education": [SCHOOL]}, "no work experience or project"),
    ({"education": [SCHOOL], "projects": [{"name": "Invented"}]}, "does not appear"),
])
def test_an_incomplete_parse_is_not_saved(home, data, why):
    write_pdf(home / "materials/SWE.pdf", ["Acme University Diploma", "Initech Intern", "Built things. " * 20])
    with pytest.raises(ValueError, match=why):
        resume.parse("SWE", _replies(data))
    assert not (home / "config/resumes/SWE.yaml").exists()


def test_high_school_is_left_out_and_a_missing_start_comes_from_the_same_school(home):
    write_pdf(home / "materials/SWE.pdf", ["University of Michigan M.S.", "Toronto College B.A.", "Lincoln High School",
                                           "Initech Intern", "Built things. " * 20])
    mine = {"school": "University of Michigan", "degree": "M.S.", "level": "master", "start": "", "end": "2028-05"}
    school = {"school": "Lincoln High School", "degree": "", "level": "high school", "start": "", "end": "2022-06"}
    resume.parse("SWE", _replies({"education": [mine, school], "experience": [JOB]}))
    [only] = resume.structured("SWE")["education"]
    assert only["school"] == "University of Michigan" and only["start"] == "2026-09"      # as stated in profile.yaml
    other = {"school": "Toronto College", "degree": "B.A.", "level": "bachelor", "start": "", "end": "2026-05"}
    with pytest.raises(ValueError, match="wrong date format for start"):
        resume.parse("SWE", _replies({"education": [other], "experience": [JOB]}))


def test_projects_can_stand_in_for_experience(home):
    write_pdf(home / "materials/SWE.pdf", ["Acme University Diploma", "Compiler", "Built things. " * 20])
    assert resume.parse("SWE", _replies({"education": [SCHOOL], "projects": [{"name": "Compiler"}]})).exists()


def _upload_row(name):
    return (f"<li><div><span>{name}</span></div><button aria-label='Delete' "
            f"onclick=\"window.gone.push('{name}'); this.parentElement.remove()\">x</button></li>")


@pytest.fixture
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b.new_page()
        b.close()


def test_only_the_applicants_other_resume_files_are_removed(page):
    known = ["Cyber.pdf", "Generic.pdf", "SWE.pdf", "abc.pdf"]
    rows = ["SWE.pdf", "Cyber.pdf", "abc.pdf", "Transcript.pdf", "My SWE.pdf", "SWE.pdf.pdf", "Cover.pdf"]
    page.set_content(f"<script>window.gone = []</script><ul>{''.join(map(_upload_row, rows))}</ul>")
    assert page.evaluate(_REMOVE_OLD_RESUMES_JS, ["SWE.pdf", known]) == 2
    assert page.evaluate("window.gone") == ["Cyber.pdf", "abc.pdf"]


@pytest.mark.parametrize("other", ["SWE.pdf", "Transcript.pdf"])
def test_an_old_upload_without_its_own_button_takes_no_other_files_button(page, other):
    page.set_content(f"<script>window.gone = []</script><ul><li><span>Cyber.pdf</span></li>{_upload_row(other)}</ul>")
    assert page.evaluate(_REMOVE_OLD_RESUMES_JS, ["SWE.pdf", ["Cyber.pdf", "SWE.pdf"]]) == 0
    assert page.evaluate("window.gone") == []


TEXT = ["Acme University  Diploma in Widget Studies  GPA 3.9/4.0  Dean's List", "Initech  Intern",
        "- Built a payment recon-", "ciliation service in Python", "Compiler", "- Wrote a parser", "Skills: PostgreSQL, Amazon Web",
        "Services, C++", "Padding line so the text is long enough. " * 4]


def _parsed(**changes):
    data = {"education": [{**SCHOOL, "field": "Widget Studies", "gpa": "3.9/4.0", "honors": "Dean's List"}],
            "experience": [{**JOB, "bullets": ["• Built a payment reconciliation service in Python"]}],
            "projects": [{"name": "Compiler", "bullets": ["  - Wrote a parser  "]}],
            "skills": {"Tools": ["PostgreSQL", "Amazon Web Services", "C++"]}}
    for path, value in changes.items():
        part, key = path.split("_")
        (data[part] if part == "skills" else data[part][0])[key] = value
    return data


def test_text_split_across_lines_matches_and_bullet_marks_are_removed(home):
    write_pdf(home / "materials/SWE.pdf", TEXT)
    out = yaml.safe_load(resume.parse("SWE", _replies(_parsed())).read_text(encoding="utf-8"))
    assert out["experience"][0]["bullets"] == ["Built a payment reconciliation service in Python"]
    assert out["projects"][0]["bullets"] == ["Wrote a parser"]


@pytest.mark.parametrize("mark", ["- ", "• ", "* ", "– ", "· ", "•", "  - • "])
def test_each_bullet_mark(mark):
    assert resume.clean({"experience": [{"bullets": [f"{mark}Built it ", mark]}]})["experience"][0]["bullets"] == ["Built it"]
    assert resume.clean({"projects": [{"bullets": ["-40% latency"]}]})["projects"][0]["bullets"] == ["-40% latency"]


@pytest.mark.parametrize(("change", "why"), [
    ({"experience_bullets": ["Led a payment reconciliation service"]}, "experience #1: bullet"),
    ({"projects_bullets": ["Designed a parser"]}, "projects #1: bullet"),
    ({"experience_bullets": "Wrote a parser"}, "not a list"),
    ({"education_degree": "Doctorate"}, "education #1: degree"),
    ({"education_degree": ""}, "education #1: degree"),
    ({"education_field": "Astrophysics"}, "education #1: field"),
    ({"education_gpa": "4.0/4.0"}, "education #1: gpa"),
    ({"education_honors": "summa cum laude"}, "education #1: honors"),
    ({"skills_Tools": ["PostgreSQL", "Kubernetes"]}, "skill 'Kubernetes'"),
])
def test_invented_or_reworded_text_is_not_saved(home, change, why):
    write_pdf(home / "materials/SWE.pdf", TEXT)
    with pytest.raises(ValueError, match=why):
        resume.parse("SWE", _replies(_parsed(**change)))
    assert not (home / "config/resumes/SWE.yaml").exists()


def test_empty_optional_fields_are_fine():
    data = {"education": [{**SCHOOL, "field": "", "gpa": None, "honors": ""}], "experience": [JOB]}
    assert resume.validate(data, "Acme University Diploma Initech Intern") == []


def test_ligatures_in_the_pdf_text_match():
    data = {"education": [SCHOOL], "experience": [{**JOB, "bullets": ["Fixed the workflow"]}]}
    assert resume.validate(data, "Acme University Diploma Initech Intern \ufb01xed the work\ufb02ow") == []


def test_kerned_capitals_stay_part_of_their_word(tmp_path):
    """LaTeX resumes shift letters after a capital T, F or A; read plainly that gave "T ravel Notes"."""
    from jobagent.apply.answers import resume_text
    stream = b"BT /F1 11 Tf 72 700 Td [(T) 400 (ravel) -300 (Notes)] TJ ET"
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
            b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream),
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"]
    out, at = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        at.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (n, o)
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at)
    out += b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % xref
    (tmp_path / "k.pdf").write_bytes(out)
    assert resume_text(str(tmp_path / "k.pdf")) == "Travel Notes"
