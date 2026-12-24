"""`jobagent setup`: asks for every fact in plain words and writes the answers to the git-ignored config files.

It runs in the applicant's own terminal: no model, no network. Each answer is saved at once, so it can be stopped and
continued. Nothing is assumed: a suggestion only repeats an earlier answer and still needs Enter, and the whole list is
shown for confirmation at the end. A skipped question is commented out in answers.yaml.
Resume files are not asked for here: they go in materials/, named as the resume types in settings.yaml say."""
from __future__ import annotations

import getpass
import json
import os
import re
import warnings
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import config

DECLINE = "Decline to answer"
_YM = r"(19|20)\d\d-(0[1-9]|1[0-2])"
# path in profile.yaml → (question, kind, choices). Kinds: text, optional, yesno, or a regular expression to match.
PROFILE = {
    "name.first": ("Legal first name", "text"),
    "name.last": ("Legal last name", "text"),
    "name.middle": ("Legal middle name (Enter if none)", "optional"),
    "name.preferred": ("Preferred first name", "text"),
    "contact.email": ("Email for applications", r"\S+@\S+\.\S+"),
    "contact.phone": ("Phone number", r"[\d\s()+.-]{10,}"),
    "contact.school_email": ("School (.edu) email", r"\S+@\S+\.\S+"),
    "contact.address.street": ("Home address for applications: street", "text"),
    "contact.address.line2": ("Apartment or suite (Enter if none)", "optional"),
    "contact.address.city": ("City", "text"),
    "contact.address.county": ("County", "text"),
    "contact.address.state": ("State, spelled out", "text"),
    "contact.address.zip": ("ZIP code", r"\d{5}(-\d{4})?"),
    "contact.address.country": ("Country", "text"),
    "links.linkedin": ("LinkedIn address", r"https://\S+"),
    "links.github": ("GitHub address", r"https://\S+"),
    "links.website": ("Website or portfolio (Enter if none: GitHub is used)", r"(https://\S+)?"),
    "education.school": ("College name", "text"),
    "education.degree": ("Exact degree name, as the college writes it", "text"),
    "education.level": ("Level of that degree", "text", ["bachelor", "master", "phd", "associate"]),
    "education.start": ("Start month, as YYYY-MM", _YM),
    "education.end": ("Graduation month (expected, if still studying), as YYYY-MM", _YM),
    "education.expected": ("Are you still working on this degree?", "yesno"),
    "education.gpa": ("GPA, such as 3.50/4.00 (Enter to leave GPA boxes blank)", r"(\d\.\d+(/\d(\.\d+)?)?)?"),
    "education.honors": ("Honors at this college (Enter if none)", "optional"),
    "availability": ("Earliest start and latest end for the internship", "text"),
    "work_authorization.authorized_to_work_in_us": ("Are you legally authorized to work in the U.S.?", "yesno"),
    "work_authorization.requires_sponsorship_now_or_future": ("Will you need visa sponsorship, now or in the future?", "yesno"),
    "work_authorization.us_citizen_or_permanent_resident": ("Are you a U.S. citizen or permanent resident?", "yesno"),
    "work_authorization.permanent_or_indefinite": ("Are you authorized to work in the U.S. permanently, without an end date?", "yesno"),
    "work_authorization.visa_status": ("Visa status (none if you have no visa)", "text"),
    "work_authorization.green_card": ("Green card status (none if you don't have one)", "text"),
    "work_authorization.citizenship": ("Country of citizenship (separate several with commas)", "list"),
    "eeo.gender": ("Voluntary: gender", "text", ["Male", "Female", "Non-binary", DECLINE]),
    "eeo.race": ("Voluntary: race or ethnicity", "text",
                 ["American Indian or Alaska Native", "Asian", "Black or African American",
                  "Native Hawaiian or Other Pacific Islander", "White", "Two or more races", DECLINE]),
    "eeo.hispanic_or_latino": ("Voluntary: are you Hispanic or Latino?", "text", ["Yes", "No", DECLINE]),
    "eeo.disability": ("Voluntary: do you have a disability?", "text", ["Yes", "No", DECLINE]),
    "eeo.veteran": ("Voluntary: veteran status", "text",
                    ["I am not a protected veteran", "I am a protected veteran", DECLINE]),
    "eeo.sexual_orientation": ("Voluntary: sexual orientation", "text", [DECLINE]),
    "eeo.other_voluntary": ("Any other voluntary question about identity", "text", [DECLINE]),
    "defaults.how_did_you_hear": ("Usual answer to \"How did you hear about us?\"", "text"),
    "defaults.willing_to_relocate": ("Are you willing to relocate?", "text", ["Yes", "No"]),
    "defaults.previously_worked_here": ("\"Have you worked here before?\", for every company and its subsidiaries", "text",
                                         ["Yes", "No"]),
    "defaults.salary_expectation": ("Pay you expect, as forms should show it", "text"),
}
SETTINGS = {"applying.timezone": ("Your time zone, such as America/New_York", "timezone"),
            "applying.hold_companies": ("Companies never to apply to automatically: interviewing you, on hold, or already "
                                        "applied to (separate with commas; Enter if none)", "list?")}
_SET = "  # set by jobagent setup"
_LINE = re.compile(r"^(\s*)(- )?(\w+): ?(.*)$")


class Stop(Exception):
    """The applicant typed quit, or closed the input."""


@dataclass
class Question:
    file: Path
    line: int
    text: str
    kind: str = "text"
    choices: list[str] = field(default_factory=list)
    same_as: str = ""
    entry: range | None = None   # the lines of an answers.yaml entry: only those can be skipped


def _read(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").split("\n")


def _write(path: Path, lines: list[str]) -> None:
    """Private from the start, and never half-written."""
    tmp = path.with_name(path.name + ".tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    tmp.chmod(0o600)
    os.replace(tmp, path)


def _value(line: str):
    return yaml.safe_load(_LINE.match(line).group(4) or "null")


def _keyed(path: Path, asked: dict) -> list[Question]:
    """The questions of a nested file, in order; a list entry has its parent's path ("education.school")."""
    out, parents, n = [], [], 0
    for i, line in enumerate(_read(path)):
        if not (m := _LINE.match(line)):
            continue
        indent = len(m.group(1)) + len(m.group(2) or "")
        parents = [(d, k) for d, k in parents if d < indent] + [(indent, m.group(3))]
        where = ".".join(k for _, k in parents)
        n += where == "education.school"
        if where in asked:
            text, kind, *choices = asked[where]
            out.append(Question(path, i, f"College {n}: {text}" if where.startswith("education.") else text, kind,
                                choices[0] if choices else []))
    return out


def _saved_answers(path: Path) -> list[Question]:
    lines = _read(path)
    starts = [i for i, line in enumerate(lines) if line.startswith("- match: ")]
    out = []
    for s in starts:
        end = s + 1
        while end < len(lines) and lines[end].startswith("  "):
            end += 1
        keys = {_LINE.match(line).group(3): i for i, line in enumerate(lines[s:end], s) if _LINE.match(line)}
        text = _value(lines[keys["ask"]]) if "ask" in keys else str(_value(lines[s].replace("- ", "", 1)))
        out.append(Question(path, keys["answer"], text, same_as=_value(lines[keys["same_as"]]) if "same_as" in keys else "",
                            entry=range(s, end)))
    return out


def questions() -> list[Question]:
    c = config.CONFIG_DIR
    return _keyed(c / "profile.yaml", PROFILE) + _keyed(c / "settings.yaml", SETTINGS) + _saved_answers(c / "answers.yaml")


def _pending(q: Question) -> bool:
    line = _read(q.file)[q.line]
    return _SET not in line if q.file.name == "settings.yaml" else config.FILL_IN in line


def _suggestion(q: Question) -> str:
    """The earlier answer this one repeats, worded for a form."""
    if not q.same_as:
        return ""
    got = yaml.safe_load((config.CONFIG_DIR / "profile.yaml").read_text(encoding="utf-8"))
    for key in q.same_as.split("."):
        got = got[int(key)] if key.isdigit() else got.get(key)
    if isinstance(got, bool):
        return "Yes" if got else "No"
    if re.fullmatch(_YM, str(got)):
        return f"{datetime.strptime(str(got), '%Y-%m'):%B %Y}"
    return "" if got is None or config.FILL_IN in str(got) else str(got)


def parse(q: Question, typed: str):
    """The value to save, or ValueError with what to type instead."""
    typed = typed.strip()
    if q.choices and typed.isdigit() and 1 <= int(typed) <= len(q.choices):
        return q.choices[int(typed) - 1]
    if config.FILL_IN in typed:
        raise ValueError("Type your own answer.")
    if q.kind == "yesno":
        if typed.lower() not in ("y", "yes", "n", "no"):
            raise ValueError("Type yes or no.")
        return typed.lower().startswith("y")
    if q.kind in ("list", "list?"):
        got = [x.strip() for x in typed.split(",") if x.strip()]
        if not got and q.kind == "list":
            raise ValueError("This one needs an answer.")
        return got
    if q.kind == "timezone":
        try:
            return ZoneInfo(typed).key
        except (KeyError, ValueError, OSError):
            raise ValueError("Type a name such as America/New_York.") from None
    if q.kind == "optional":
        return typed
    if q.kind != "text":
        if not re.fullmatch(q.kind, typed):
            raise ValueError("That doesn't look right. Check the format.")
        return typed or (None if "GPA" in q.text else "")
    if not typed:
        raise ValueError("This one needs an answer." + (" Type skip to leave it for later." if q.entry else ""))
    if q.text.endswith("Level of that degree") and typed not in q.choices:
        raise ValueError("Pick one of the numbers.")
    return typed


def _current(q: Question):
    """The value saved for this question now, also one written as a block ("- Name" lines below the key)."""
    if q.file.name != "settings.yaml":
        return _value(_read(q.file)[q.line])
    return (yaml.safe_load(q.file.read_text(encoding="utf-8")).get("applying") or {}).get(_LINE.match(_read(q.file)[q.line]).group(3))


def _names(value) -> list[str]:
    return [str(x) for x in value] if isinstance(value, list) else [str(value)] if value else []


def save(q: Question, value) -> None:
    lines = _read(q.file)
    m = _LINE.match(lines[q.line])
    if q.file.name == "settings.yaml":   # the block under the key belongs to the old value
        end = q.line + 1
        while end < len(lines) and re.match(rf"{m.group(1)}(- | )", lines[end]) and not (_LINE.match(lines[end]) and re.match(rf"{m.group(1)}\w", lines[end])):
            end += 1
        while end > q.line + 1 and not lines[end - 1].strip().startswith("-"):
            end -= 1   # a comment after the block stays
        del lines[q.line + 1:end]
    lines[q.line] = f"{m.group(1)}{m.group(2) or ''}{m.group(3)}: {json.dumps(value, ensure_ascii=False)}" + \
        (_SET if q.file.name == "settings.yaml" else "")
    _write(q.file, lines)


def skip(q: Question) -> None:
    """Out of the program's sight: a question nobody answered must stop the job, not be guessed."""
    lines = _read(q.file)
    for i in q.entry:
        lines[i] = "# skipped: " + lines[i]
    _write(q.file, lines)


def _input(prompt: str) -> str:
    try:
        typed = input(prompt)
    except (EOFError, KeyboardInterrupt):
        raise Stop from None
    if typed.strip().lower() == "quit":
        raise Stop
    return typed


def ask(q: Question, count: str = "") -> None:
    print(f"\n{count}{q.text}")
    for i, choice in enumerate(q.choices, 1):
        print(f"   {i}. {choice}")
    if (hint := _suggestion(q)):
        print(f"   Press Enter for: {hint}")
    kept = _names(_current(q)) if q.kind == "list?" else []
    if kept:
        print(f"   Now: {', '.join(kept)}\n   Press Enter to keep them, type the whole list to change it, or none to empty it.")
    while True:
        typed = _input("> ")
        if q.entry and typed.strip().lower() == "skip":
            return skip(q)
        try:
            if q.kind == "list?" and typed.strip().lower() in ("", "none"):
                return save(q, [] if typed.strip() else kept)
            return save(q, parse(q, typed.strip() or hint))
        except ValueError as e:
            print(f"   {e}")


def _new_questions(path: Path) -> int:
    """Questions added to the example since this answers.yaml was made. One the applicant has, or skipped, isn't added again."""
    example = config.ROOT / "config" / "answers.example.yaml"
    if not example.is_file() or not path.exists():
        return 0
    have, lines = path.read_text(encoding="utf-8"), example.read_text(encoding="utf-8").split("\n")
    starts = [i for i, line in enumerate(lines) if line.startswith("- match: ")]
    new = []
    for s in starts:
        entry = [lines[s]]
        for line in lines[s + 1:]:
            if not line.startswith("  "):
                break
            entry.append(line)
        ask = next((line.strip() for line in entry if line.strip().startswith("ask: ")), None)
        if ask and ask not in have:
            new.append("\n".join(entry))
    if new:
        _write(path, (have.rstrip("\n") + "\n" + "\n".join(new) + "\n").split("\n"))
    return len(new)


def _colleges(path: Path) -> None:
    """One education entry per degree, before the first one is filled in."""
    lines = _read(path)
    starts = [i for i, line in enumerate(lines) if line.startswith("  - school:")]
    if len(starts) != 1 or config.FILL_IN not in lines[starts[0]]:
        return
    print("\nHow many college degrees have you finished or are you working on? The one you're working on comes first.")
    while (typed := _input("> ").strip()) not in ("1", "2", "3", "4"):
        print("   Type a number from 1 to 4.")
    end = starts[0] + 1
    while lines[end].startswith("    "):
        end += 1
    lines[starts[0]:end] = lines[starts[0]:end] * int(typed)
    _write(path, lines)


def contradictions(p: dict) -> list[str]:
    """Work-authorization answers that can't all be true. Setup points them out; it never picks one."""
    wa, out = p["work_authorization"], []
    if wa["us_citizen_or_permanent_resident"] is True:
        if wa["requires_sponsorship_now_or_future"]:
            out.append("You said you are a citizen or permanent resident, and also that you need sponsorship.")
        if not wa["authorized_to_work_in_us"] or not wa["permanent_or_indefinite"]:
            out.append("You said you are a citizen or permanent resident, but not permanently authorized to work.")
    if wa["permanent_or_indefinite"] and not wa["authorized_to_work_in_us"]:
        out.append("You said you are permanently authorized to work, but not authorized to work.")
    return out


def _show(value) -> str:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return ", ".join(value) if isinstance(value, list) else str(value) if value not in (None, "") else "(blank)"


def _review() -> bool:
    while True:
        qs = questions()
        print("\n===== Check every answer. Employers will see these as your statements. =====")
        for i, q in enumerate(qs, 1):
            print(f"{i:3}. {q.text}\n       {_show(_current(q))}")
        problems = contradictions(yaml.safe_load((config.CONFIG_DIR / "profile.yaml").read_text(encoding="utf-8")))
        for x in problems:
            print(f"\n!! {x}")
        typed = _input("\nType a number to change that answer, or \"confirm\" if every line is right: ").strip().lower()
        if typed.isdigit() and 1 <= int(typed) <= len(qs):
            ask(qs[int(typed) - 1])
        elif typed == "confirm" and not problems:
            return True
        elif typed == "confirm":
            _input("Fix the lines marked !! first. Press Enter to go on. ")


def _weak(password: str, email: str) -> str:
    """Why Workday sites may refuse it, or "". Their rules differ, so this asks for what the strict ones want."""
    if re.search(r"\s", password):
        return "It can't contain spaces."
    if not (12 <= len(password) <= 64):
        return "Use 12 to 64 characters."
    if not all(re.search(p, password) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]")):
        return "Use at least one small letter, one capital, one digit and one symbol."
    if email.split("@")[0].casefold() in password.casefold():
        return "It can't contain your email name."
    return ""


def _hidden(prompt: str) -> str:
    """Typed without being shown. Where that isn't possible, nothing is asked."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass(prompt)
    except getpass.GetPassWarning:
        raise SystemExit("This window can't hide what you type. Run `jobagent setup --workday` in a normal terminal.") from None
    except (EOFError, KeyboardInterrupt):
        raise Stop from None


def workday() -> None:
    """One email and password for every Workday site, and whether the program may create the accounts. They go only to
    credentials.txt, which git ignores."""
    path = config.ROOT / "credentials.txt"
    print("\n----- Workday accounts -----\n"
          "Every company on Workday has its own account. The program can use one email and password for all of them.\n"
          "Pick a password you use nowhere else: whoever gets it could open all of these accounts.\n"
          "It is saved as plain text in credentials.txt, only on this computer. git ignores that file.")
    suggested = str((config.profile().get("contact") or {}).get("email") or "")
    while not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",
                           email := _input(f"Email for these accounts (press Enter for {suggested}): ").strip() or suggested):
        print("   That isn't an email address.")
    while True:
        password = _hidden("Password (nothing shows while you type): ")
        if why := _weak(password, email):
            print(f"   {why}")
        elif _hidden("The same password again: ") != password:
            print("   The two don't match. Try again.")
        else:
            break
    print("\nMay the program create an account at a company you apply to, and accept Workday's account terms for you?")
    while (typed := _input("Type yes or no: ").strip().lower()) not in ("yes", "no"):
        pass
    kept = [line for line in (_read(path) if path.exists() else [])
            if not re.match(r"(?i)\s*(e-?mail|password|create accounts)\s*[:=]", line)]
    while kept and not kept[-1].strip():
        kept.pop()
    _write(path, [*kept, f"email: {email}", f"password: {password}", f"create accounts: {typed}", ""])
    print("Saved. Run `jobagent setup --workday` to change it.")


def _workday_later() -> None:
    from .apply.runner import read_credentials
    known = read_credentials(config.ROOT / "credentials.txt")
    if known and not known[0].endswith("@example.com"):
        return
    if _input("\nSet up one password for Workday sites now? (yes, or Enter to skip): ").strip().lower() == "yes":
        workday()


def run(only_workday: bool = False) -> None:
    from . import onboard
    if only_workday:
        try:
            workday()
        except Stop:
            print("\nStopped. Nothing was changed.")
        return
    if not all((config.ROOT / target).exists() for _, target in onboard.EXAMPLES[:3]):
        onboard.init()
    print("\nYour answers stay in config/ on this computer, which git ignores.\n"
          "Each one is saved as you go. Type quit to stop; run this again to continue.\n"
          "Don't type passwords here, unless it says that typing is hidden.")
    if (added := _new_questions(config.CONFIG_DIR / "answers.yaml")):
        print(f"{added} question(s) are new since last time.")
    try:
        _colleges(config.CONFIG_DIR / "profile.yaml")
        total = len([q for q in questions() if _pending(q)])
        done, told = 0, False
        while (q := next((x for x in questions() if _pending(x)), None)):
            if q.entry and not told:
                told = True
                print("\n----- Common form questions. Type skip to leave one unanswered: it is never sent as your answer. -----")
            done += 1
            ask(q, f"[{done}/{total}] ")
        _review()
        _workday_later()
    except Stop:
        print("\nStopped. Your answers so far are saved. Run `jobagent setup` to continue.")
        return
    print("\nConfirmed. Now put your resume PDFs in materials/, with the file names listed under `resumes` in "
          "config/settings.yaml.")
