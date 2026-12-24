"""Playwright session with a dedicated, persistent browser profile (kept under data/, separate from your Chrome)."""
from __future__ import annotations

import logging
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import BrowserContext, Page, sync_playwright

from .. import config
from . import nosend

log = logging.getLogger("jobagent")
# where Playwright looks for the ordinary Google Chrome that a visible window uses
CHROME = (Path("/opt/google/chrome/chrome"), Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))


def chrome_installed() -> bool:
    return any(p.exists() for p in CHROME)


class BrowserSession:
    def __init__(self, profile_dir: Path, headless: bool = True, sends: bool = False, workday: bool = False):
        """`sends`: only a real submission run may send form data; `workday`: a dry run may on Workday (sign-in)."""
        self.profile_dir, self.headless, self.sends, self.workday = profile_dir, headless, sends, workday
        self.stopped: list[str] = []   # requests a dry run held back
        self._pw = None
        self.context: BrowserContext | None = None

    def __enter__(self) -> "BrowserSession":
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        opts = dict(
            user_data_dir=str(self.profile_dir), headless=self.headless,
            # no time zone set: the computer's own
            viewport={"width": 1280, "height": 900}, locale="en-US",
            timezone_id=config.settings()["applying"].get("timezone") or None,
            # a page gets no files onto this computer and no device permissions
            accept_downloads=False, permissions=[],
        )
        if not self.sends:
            opts["service_workers"] = "block"   # their requests would go around the guard
        if not self.headless:
            opts["channel"] = "chrome"  # your installed Google Chrome, with this separate profile
        self.context = self._pw.chromium.launch_persistent_context(**opts)
        self.context.set_default_timeout(15000)
        if not self.sends:
            self.stopped = nosend.install(self.context, config.profile(), self.workday)
        return self

    def new_page(self) -> Page:
        return self.context.new_page()

    def alive(self) -> bool:
        """False once the browser has crashed or was closed."""
        try:
            self.context.new_page().close()
            return True
        except PlaywrightError:
            return False

    def __exit__(self, *exc) -> None:
        if self.stopped:
            log.info("Dry run: held back %d request(s) that would have sent form data", len(self.stopped))
        try:
            if self.context:
                self.context.close()
        finally:
            if self._pw:
                self._pw.stop()
