import pytest

from private_files import refusal


@pytest.mark.parametrize("tool, args", [
    ("Read", {"file_path": "/x/Help-Wanted/credentials.txt"}), ("Read", {"file_path": "/x/.env"}),
    ("Read", {"file_path": "/x/Help-Wanted/config/profile.yaml"}), ("Grep", {"path": "Help-Wanted/config/answers.yaml"}),
    ("Read", {"file_path": "/x/Help-Wanted/materials/a.pdf"}), ("Bash", {"command": "cd Help-Wanted && cat credentials.txt"}),
    ("Bash", {"command": "grep -r x Help-Wanted/config/profile.yaml"}), ("Bash", {"command": "python3 x < .env"}),
    ("Bash", {"command": "head Help-Wanted/data/approved.json"}), ("Bash", {"command": "git add -f data"})])
def test_private_files_stay_closed(tool, args):
    assert refusal(tool, args)


@pytest.mark.parametrize("tool, args", [
    ("Read", {"file_path": "/x/Help-Wanted/config/profile.example.yaml"}), ("Read", {"file_path": "/x/credentials.example.txt"}),
    ("Read", {"file_path": "src/jobagent/apply/answers.py"}), ("Bash", {"command": "uv run jobagent dashboard"}),
    ("Bash", {"command": "git add Help-Wanted && git commit -m x"}), ("Bash", {"command": "grep -n profile src/jobagent/config.py"}),
    ("Write", {"file_path": "docs/x.md"})])
def test_ordinary_work_goes_on(tool, args):
    assert refusal(tool, args) == ""
