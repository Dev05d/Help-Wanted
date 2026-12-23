"""The Gmail and Workday settings: read for the page, saved from it. A saved password is never handed back.

Workday lives in credentials.txt, Gmail in .env, both git-ignored. No error here contains a submitted value."""
from __future__ import annotations

import imaplib
import re
import ssl

from dotenv import dotenv_values

from .. import config, interview

_PLACEHOLDERS = ("you@example.com", "choose-a-strong-password")
_ADDRESS = r"[^\s@=\"'`$\\]+@[^\s@=\"'`$\\]+\.[^\s@=\"'`$\\]+"  # nothing that could add a line or change the file's meaning
_GMAIL_LINE = re.compile(r"\s*(?:export\s+)?(GMAIL_ADDRESS|GMAIL_APP_PASSWORD)\s*=")


def _address(value) -> str:
    text = value if isinstance(value, str) else ""
    if not (text.isprintable() and len(text) <= 254 and re.fullmatch(_ADDRESS, text)):
        raise ValueError("Enter a plain email address, without spaces, quotes or = signs.")
    return text


def _workday() -> tuple[str, str]:
    """The saved email and password, "" for whatever isn't really set."""
    from ..apply.runner import read_credentials
    known = read_credentials(config.ROOT / "credentials.txt")
    if not known or known[0] in _PLACEHOLDERS:
        return "", ""
    return known[0], "" if known[1] in _PLACEHOLDERS else known[1]


def _gmail() -> tuple[str, str]:
    env = dotenv_values(config.ROOT / ".env")
    address = (env.get("GMAIL_ADDRESS") or "").strip()
    return "" if address in _PLACEHOLDERS else address, (env.get("GMAIL_APP_PASSWORD") or "").replace(" ", "")


def read() -> dict:
    from ..apply.runner import may_create_accounts
    email, password = _workday()
    address, app_password = _gmail()
    return {"workday": {"email": email, "password_set": bool(password),
                        "create_accounts": may_create_accounts(config.ROOT / "credentials.txt")},
            "gmail": {"address": address, "password_set": bool(app_password)}}


def save_workday(email: str, password: str | None, create_accounts: bool) -> None:
    email = _address(email)
    if not isinstance(create_accounts, bool):
        raise ValueError("Say yes or no to creating accounts.")
    if password:
        if not isinstance(password, str) or not password.isprintable():
            raise ValueError("The password has characters that can't be used.")
        if why := interview._weak(password, email):
            raise ValueError(why)
    elif not (password := _workday()[1]):
        raise ValueError("No password is saved yet, so enter one.")
    path = config.ROOT / "credentials.txt"
    kept = [line for line in (interview._read(path) if path.exists() else [])
            if not re.match(r"(?i)\s*(e-?mail|password|create accounts)\s*[:=]", line)]
    while kept and not kept[-1].strip():
        kept.pop()
    interview._write(path, [*kept, f"email: {email}", f"password: {password}",
                            f"create accounts: {'yes' if create_accounts else 'no'}", ""])


def save_gmail(address: str, password: str | None) -> None:
    new = {"GMAIL_ADDRESS": _address(address)}
    if password:
        password = password.replace(" ", "") if isinstance(password, str) else ""
        if not re.fullmatch(r"[A-Za-z]{16}", password):
            raise ValueError("A Gmail app password is 16 letters. Spaces are fine.")
        new["GMAIL_APP_PASSWORD"] = password
    elif not _gmail()[1]:
        raise ValueError("No app password is saved yet, so enter one.")
    path = config.ROOT / ".env"
    lines, done = [], set()
    for line in interview._read(path) if path.exists() else []:
        if (m := _GMAIL_LINE.match(line)) and m.group(1) in new:
            if m.group(1) not in done:  # in its old place; a second copy would win over it, so it goes
                lines.append(f"{m.group(1)}={new[m.group(1)]}")
                done.add(m.group(1))
        else:
            lines.append(line)
    while lines and not lines[-1].strip():
        lines.pop()
    lines += [f"{k}={v}" for k, v in new.items() if k not in done]
    interview._write(path, [*lines, ""])


def test_gmail() -> dict:
    """Log in and out again. The messages are fixed text, so none can carry the password."""
    from ..apply.mail import open_gmail
    address, password = _gmail()
    if not (address and password):
        return {"ok": False, "message": "Save a Gmail address and app password first."}
    try:
        with open_gmail() as mailbox:  # leaving the block logs out
            mailbox.login(address, password)
    except ssl.SSLCertVerificationError:
        return {"ok": False, "message": "The server couldn't prove it is Gmail, so the password was not sent."}
    except imaplib.IMAP4.error:
        return {"ok": False, "message": "Gmail refused the login. Check the address and the app password."}
    except (OSError, UnicodeError):
        return {"ok": False, "message": "Couldn't reach Gmail. Check the network and try again."}
    return {"ok": True, "message": "Gmail accepted the login."}
