"""Git ignores every place that docs/personal-data.md lists as holding personal details, and no such file is in git."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "personal-data.md"
pytestmark = pytest.mark.skipif(not shutil.which("git") or not (ROOT / ".git").exists(), reason="not a git checkout")


def ignored(path: str) -> bool:
    done = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", path.rstrip("/") + ("/x" if path.endswith("/") else "")])
    assert done.returncode in (0, 1)
    return done.returncode == 0


def test_every_listed_place_is_ignored():
    table = DOC.read_text(encoding="utf-8").split("## Outside this folder")[0]
    places = re.findall(r"^\| `([^`]+)` \|", table, re.M)
    assert len(places) > 20 and [p for p in places if not ignored(p)] == []


@pytest.mark.parametrize("path", ["resume.pdf", "Help-Wanted/Resume.pdf", "docs/cover.docx", "Help-Wanted/config/profile.yaml.bak",
                                  "Help-Wanted/config/answers-old.yaml", "jobs.db", "Help-Wanted/data/new-file.json", ".env.local",
                                  "Help-Wanted/credentials.txt.tmp", "Help-Wanted/.env.tmp"])
def test_a_personal_file_in_the_wrong_place_is_ignored(path):
    assert ignored(path)


def test_the_templates_stay_in_git():
    for path in ("config/profile.example.yaml", "config/answers.example.yaml", "config/settings.example.yaml", ".env.example",
                 "credentials.example.txt"):
        assert not ignored(f"Help-Wanted/{path}")


def test_nothing_in_git_should_be_ignored():
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-ci", "--exclude-standard"], capture_output=True, text=True, check=True)
    assert listed.stdout == ""
