"""First-run setup: `jobagent init` copies the example config into place, `jobagent check` says what is still missing.

These are the first things a new user (or the agent setting things up) runs.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from dotenv import dotenv_values

from . import config

EXAMPLES = [  # (example file, the file the program reads)
    ("config/settings.example.yaml", "config/settings.yaml"),
    ("config/profile.example.yaml", "config/profile.yaml"),
    ("config/answers.example.yaml", "config/answers.yaml"),
    (".env.example", ".env"),
    ("credentials.example.txt", "credentials.txt"),
]
SECRET = {".env", "credentials.txt"}


def init() -> None:
    for example, target in EXAMPLES:
        src, dst = config.ROOT / example, config.ROOT / target
        if dst.exists():
            print(f"· exists, left as is: {target}")
            continue
        shutil.copyfile(src, dst)
        if target in SECRET:
            dst.chmod(0o600)
        print(f"✓ created: {target}  (from {example})")
    for d in ("materials", "materials/tailored", "data"):
        (config.ROOT / d).mkdir(exist_ok=True)
    print("\nNext:\n"
          "  1. Put your resume PDFs in materials/ (names in config/settings.yaml), fill in config/profile.yaml and .env\n"
          "  2. uv run jobagent check          # see what is still missing\n"
          "  3. uv run jobagent resume parse   # parse the resumes into config/resumes/*.yaml")


def _ok(msg: str) -> tuple[str, str]:
    return "✅", msg


def _warn(msg: str) -> tuple[str, str]:
    return "⚠️ ", msg


def _bad(msg: str) -> tuple[str, str]:
    return "❌", msg


def _profile_checks(p: dict) -> list[tuple[str, str]]:
    out = []
    missing = [k for k in ("name", "contact", "education", "availability", "work_authorization", "eeo", "defaults")
               if not p.get(k)]
    if missing:
        return [_bad(f"profile.yaml is missing: {', '.join(missing)}")]
    out.append(_ok(f"profile.yaml: {p['name']['first']} {p['name']['last']}, {p['contact']['email']}"))
    if p.get("transcript") and not (config.ROOT / p["transcript"]).exists():
        out.append(_warn(f"transcript not found (used only when a form requires it): {p['transcript']}"))
    return out


def _resume_checks() -> list[tuple[str, str]]:
    from . import resume, sites
    out, types = [], config.resume_types()
    for key in resume.keys():
        try:
            path = resume.source(key)
        except sites.Blocked as e:
            out.append(_bad(f"resume {key}: {e}"))
            continue
        if key in types:
            out.append(_ok(f"resume {key}: {path.relative_to(config.ROOT)}"))
        if not resume.structured(key):
            out.append(_bad(f"resume {key} not parsed yet: run `jobagent resume parse`"))
    return out


def _env_checks(test_llm: bool, test_mail: bool) -> list[tuple[str, str]]:
    out = []
    env = {**dotenv_values(config.ROOT / ".env"), **{k: v for k, v in os.environ.items() if k.startswith("GMAIL_")}}
    from .llm import LLM, NotConfigured
    try:
        llm = LLM(private=False)
        reply = f" → {llm.json_chat('Reply with JSON', 'Reply with {\"ok\": true}', max_tokens=500)}" if test_llm else " (add --llm to test it)"
        out.append(_ok(f"Model: {llm.model}, {'on this computer' if llm.use == 'ollama' else 'your Claude plan'}{reply}"))
    except (Exception, NotConfigured) as e:  # noqa: BLE001  any failure is the answer here
        out.append(_bad(f"Model: {str(e)[:200]}"))
    if not env.get("GMAIL_APP_PASSWORD"):
        out.append(_warn("Gmail not set (optional): codes and confirmations can't be read, so "
                         "applications that need an emailed code become manual"))
    elif test_mail:
        from .apply.mail import open_gmail
        try:
            with open_gmail() as m:
                m.login(env.get("GMAIL_ADDRESS") or "", str(env["GMAIL_APP_PASSWORD"]).replace(" ", ""))
            out.append(_ok(f"Gmail IMAP login OK: {env.get('GMAIL_ADDRESS')}"))
        except Exception as e:  # noqa: BLE001
            out.append(_bad(f"Gmail IMAP login failed: {str(e)[:200]}"))
    else:
        out.append(_ok(f"Gmail: {env.get('GMAIL_ADDRESS')} (add --mail to test the login)"))
    return out


def _credentials_check() -> tuple[str, str]:
    from .apply.runner import read_credentials
    creds = read_credentials(config.ROOT / "credentials.txt")
    if not creds or creds[0].endswith("@example.com"):
        return _warn("credentials.txt not filled in (optional): "
                     "Workday needs it to sign in. Run `uv run jobagent setup --workday`")
    return _ok(f"credentials.txt: {creds[0]}")


def _browser_check() -> tuple[str, str]:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:  # started the way applications start it: a file check looked for the wrong build
            pw.chromium.launch(headless=True).close()
        return _ok("Browser for filling forms starts")
    except Exception:  # noqa: BLE001
        pass
    return _bad("Playwright Chromium not installed: run `uv run playwright install chromium`")


def check(test_llm: bool = False, test_mail: bool = False) -> bool:
    """Print what is ready and what is missing. True when nothing required is missing."""
    rows: list[tuple[str, str]] = []
    for _, target in EXAMPLES[:3]:
        if not (config.ROOT / target).exists():
            rows.append(_bad(f"missing {target}: run `uv run jobagent init` first"))
    if not any(r[0] == "❌" for r in rows):
        rows += [_bad(f"not filled in: {x}") for x in config.missing_facts()]
    if not any(r[0] == "❌" for r in rows):
        p = config.profile()
        rows += _profile_checks(p)
        s = config.settings()
        mode = s["applying"].get("mode")
        rows.append(_ok(f"settings.yaml: term {s.get('term')}, applying.mode = {mode}")
                    if mode == "dry_run" else
                    _warn(f"settings.yaml: applying.mode = {mode}: a run that also has --submit really submits"))
        rows += _resume_checks()
    rows += _env_checks(test_llm, test_mail)
    rows.append(_credentials_check())
    rows.append(_browser_check())
    for mark, msg in rows:
        print(f"{mark} {msg}")
    ready = not any(r[0] == "❌" for r in rows)
    print("\n" + ("Ready: run `uv run jobagent run` first, then `uv run jobagent apply --dry-run`"
                  if ready else "Fix the ❌ items first"))
    return ready
