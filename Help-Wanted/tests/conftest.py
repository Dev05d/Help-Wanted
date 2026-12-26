"""Tests run against a fictional applicant in a temporary JOBAGENT_HOME, never against your own config/ or data/.

Set up at import time, before any test module imports jobagent (config.ROOT is read once, on import).
"""
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
HOME = Path(tempfile.mkdtemp(prefix="jobagent-test-home-"))

PROFILE = """
name: {first: Alex, last: Rivera, middle: "", preferred: Al}
contact:
  email: alex.rivera@example.com
  phone: "(555) 010-0199"
  school_email: arivera@umich.example.edu
  address: {street: 123 Main St, city: Ann Arbor, county: Washtenaw, state: Michigan, zip: "48104", country: United States}
links: {linkedin: https://www.linkedin.com/in/alex-rivera-example, github: https://github.com/alex-rivera-example}
education:
  - {school: University of Michigan, aliases: [UMich], degree: M.S. in Computer Science, level: master,
     start: "2026-09", end: "2028-05", expected: true, gpa: null}
  - {school: University of Toronto, aliases: [UofT], degree: B.Eng. in Computer Engineering, level: bachelor,
     start: "2022-09", end: "2026-06", expected: false, gpa: "3.70/4.00", honors: Dean's List}
availability: Summer 2027 (May/June 2027)
work_authorization:
  authorized_to_work_in_us: true
  requires_sponsorship_now_or_future: false
  us_citizen_or_permanent_resident: false
  permanent_or_indefinite: false
  visa_status: F-1 student
  green_card: none
  citizenship: China
eeo: {gender: Male, race: Decline to answer, hispanic_or_latino: Decline to answer,
      disability: Decline to answer, veteran: "I am not a veteran (have never served in the military)",
      sexual_orientation: Decline to answer, other_voluntary: Decline to answer}
defaults: {how_did_you_hear: Online job board / GitHub, willing_to_relocate: "Yes", previously_worked_here: "No",
           salary_expectation: Negotiable, cover_letter: skip_job_if_required, open_ended_required: skip_job,
           transcript: upload_only_if_required}
transcript: materials/Transcript.pdf
"""

EXPERIENCE = """experience:
- company: Acme Cloud
  title: AI Engineer Intern (Software Development)
  location: Seattle
  start: 2026-07
  end: 2026-08
  bullets:
  - Built a FastAPI service that generates slide decks from templates, cutting generation latency by ~40%.
  - Wrote 150+ pytest unit and integration tests used as CI release gates.
- company: Globex — Advisory (Technology Risk)
  title: Technology Consultant Trainee
  location: Toronto
  start: 2026-01
  end: 2026-04
  bullets:
  - Co-developed an automated vulnerability assessment pipeline integrating 30+ scanning tools.
  - Security-tested a mobile banking app and documented findings in the client report.
- company: Initech
  title: Software Engineer Intern
  location: Austin, TX
  start: 2025-05
  end: 2025-08
  bullets:
  - Modelled the order lifecycle as a state machine with reconciliation jobs.
education:
- {school: University of Michigan, degree: M.S. in Computer Science, level: master, field: Computer Science,
   location: "Ann Arbor, MI", start: 2026-09, end: 2028-05, gpa: '', honors: ''}
- {school: University of Toronto, degree: B.Eng. in Computer Engineering, level: bachelor, field: Computer Engineering,
   location: Toronto, start: 2022-09, end: 2026-06, gpa: '', honors: Dean's List}
skills:
  Languages: [Python, Java, TypeScript, C++, SQL, Go]
  Backend & Systems: [FastAPI, PostgreSQL, Redis, Docker]
  AI & ML: [PyTorch, LangChain]
"""


def write_pdf(path: Path, lines: list[str]) -> None:
    """A minimal one-page PDF whose text pypdf reads back line by line."""
    esc = lambda s: s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")  # noqa: E731
    text = "".join(f"BT /F1 10 Tf 50 {750 - 14 * i} Td ({esc(line)}) Tj ET\n" for i, line in enumerate(lines)).encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(text) + text + b"endstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    path.write_bytes(out)


def _build_home() -> None:
    (HOME / "config/resumes").mkdir(parents=True)
    (HOME / "materials").mkdir()
    (HOME / "config/profile.yaml").write_text(PROFILE, encoding="utf-8")
    shutil.copyfile(REPO / "config/settings.example.yaml", HOME / "config/settings.yaml")
    shutil.copyfile(REPO / "tests/fixtures/answers.yaml", HOME / "config/answers.yaml")  # the example file holds no answers
    for kind in ("SWE", "Cyber", "Generic"):
        doc = HOME / f"materials/{kind}.pdf"
        write_pdf(doc, ["Alex Rivera", "Acme Cloud  AI Engineer Intern", "University of Michigan  M.S. in Computer Science",
                        "Technical Skills", "Languages: Python, Java, TypeScript, C++, SQL, Go"])
        sha1 = hashlib.sha1(doc.read_bytes()).hexdigest()
        (HOME / f"config/resumes/{kind}.yaml").write_text(
            f"source: {doc.relative_to(HOME)}\nsource_sha1: {sha1}\n{EXPERIENCE}", encoding="utf-8")

_build_home()
os.environ["JOBAGENT_HOME"] = str(HOME)


@pytest.fixture(autouse=True)
def _no_desktop_messages(monkeypatch):
    from jobagent.apply import runner
    monkeypatch.setattr(runner, "_notify", lambda *a: None)


@pytest.fixture(autouse=True)
def _in_memory_pages(request, monkeypatch):
    """Pages built with set_content have the address about:blank. Let those tests fill them; tests/test_sites.py runs
    against the real list."""
    if request.module.__name__.rpartition(".")[2] == "test_sites":
        return
    from jobagent import sites
    real = sites.system_of
    monkeypatch.setattr(sites, "system_of", lambda url: real(url) or ("generic" if url == "about:blank" else None))


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(HOME, ignore_errors=True)
