"""The two places a prompt may go (finding A4): Ollama on this computer, or the user's own Claude subscription.

There is no address, key or provider to configure, so neither a setting nor a leftover environment variable can send
the applicant's facts anywhere else. `llm.use` in settings.yaml picks one. There is no automatic switch between them:
when Ollama is down the job waits.

- ollama: http://127.0.0.1:11434 only, ignoring proxies and OLLAMA_HOST, and never one of Ollama's cloud models.
- claude: the Claude Code program (`claude -p`), signed in with the user's plan. It gets no tools, no project or user
  settings, no MCP servers, no API key from the environment, and an empty folder to run in.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections import Counter

import requests

from . import config

log = logging.getLogger("jobagent")

OLLAMA = "http://127.0.0.1:11434"
TRIES = 3              # replies that aren't usable JSON before giving up
PATIENCE = 120         # seconds to wait for Ollama to come back (a restart, a model update)
TIMEOUT = 900          # seconds for one reply: a local model can take minutes on a long form
CHARS_PER_TOKEN = 2.5  # deliberately low, so a prompt that might not fit is refused rather than cut


class Throttled(RuntimeError):
    """The model isn't answering right now (Ollama is down, or the Claude plan's limit is reached): try the job later."""


class NotConfigured(SystemExit):
    """The model settings can't be used. Stops the program before any browser starts."""


def model_settings() -> dict:
    s = config.settings().get("llm") or {}
    use = s.get("use")
    if use not in ("ollama", "claude"):
        raise NotConfigured(f"settings.yaml: llm.use must be ollama or claude, not {use!r}. No other provider is supported")
    model = str(s.get(f"{use}_model") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][\w.:/-]*", model):
        raise NotConfigured(f"settings.yaml: set llm.{use}_model to a model name")
    sort_model = str(s.get("sort_model") or "").strip()   # sorts form questions by meaning (apply/understand.py), only when asked to
    if (config.settings().get("applying") or {}).get("classifier") is not True:
        sort_model = ""
    elif not re.fullmatch(r"[A-Za-z0-9][\w.:/-]*", sort_model):
        raise NotConfigured("settings.yaml: set llm.sort_model to a model name")
    return {"use": use, "model": model, "sort_model": sort_model, "reader": str(s.get("ollama_model") or "").strip() if sort_model else "", "context": int(s.get("context") or 32768), "thinking": bool(s.get("thinking", False))}


class LLM:
    """Thread-safe. `private=False` marks work whose prompts hold no legal, address, contact or self-identification
    facts; only that may go to Claude (see _refuse_private)."""

    def __init__(self, private: bool = True) -> None:
        s = model_settings()
        self.use, self.model, self.context, self.thinking = s["use"], s["model"], s["context"], s["thinking"]
        self.sort_model = s["sort_model"]
        self.reader = s["reader"]   # with llm.use claude: the local model that may see saved answers, for the question classifier
        self._here: dict[str, bool] = {}
        self.usage: Counter[str] = Counter()   # successful calls per model, for the run summary
        self._one_at_a_time = threading.Lock()  # one GPU: parallel requests would only wait inside Ollama and time out
        if self.use == "claude":
            _refuse_private(private)
            self.exe = shutil.which("claude")
            if not self.exe:
                raise NotConfigured("llm.use is claude, but the `claude` command isn't installed: see "
                                    "https://code.claude.com/docs, then run `claude` once to sign in with your plan")
        if self.use == "ollama" or self.sort_model:
            self.http = requests.Session()
            self.http.trust_env = False        # no proxy from the environment: the prompt stays on this computer
            self._check_local()

    # ---------------------------------------------------------------- shared

    def json_chat(self, system: str, user: str, max_tokens: int = 6000) -> dict:
        """One reply parsed into a dict. A reply that isn't a JSON object, or was cut off, is asked for again."""
        last = ""
        for attempt in range(TRIES):
            with self._one_at_a_time:
                last, complete = (self._claude(system, user) if self.use == "claude"
                                  else self._ollama(system, user, max_tokens, attempt))
            if complete and (data := _json_object(last)) is not None:
                self.usage[self.model] += 1
                return data
            log.info("%s did not return usable JSON%s, asking again", self.model, "" if complete else " (the reply was cut off)")
        raise ValueError(f"The LLM did not return valid JSON: {last[:200]!r}")

    def choose(self, state: dict, instructions: str, options: dict[str, str]) -> dict[str, float]:
        """How likely each of `options` (id: description) is, 0 to 1, from the decision model (llm.sort_model). It can only weigh
        the list, never write. Always on this computer, also when the rest uses Claude. {} without a usable reply."""
        if not self.sort_model:
            return {}
        r = self._post("/v1/systemone", {"model": self.sort_model, "keep_alive": "15m", "state": state,
                                         "questions": {"m": {"type": "choice", "instructions": instructions, "criteria": options}}})
        if r.status_code >= 500:
            raise Throttled(f"Ollama error {r.status_code}: {r.text[:200]}")
        if r.status_code == 404:
            raise NotConfigured(f"Ollama doesn't have {self.sort_model} on this computer, or is older than 0.40: run `ollama pull {self.sort_model}`")
        if r.status_code != 200:   # too long for the model: never cut, so the question is asked
            log.info("   The sorting model refused a question (%s)", r.status_code)
            return {}
        self.usage[self.sort_model] += 1
        try:
            likely = {str(k): float(v) for k, v in r.json()["answers"]["m"]["probabilities"].items()}
        except (ValueError, KeyError, TypeError, AttributeError):
            return {}
        return likely if set(likely) <= set(options) and all(0 <= v <= 1 for v in likely.values()) else {}

    def read(self, system: str, user: str, answer: dict) -> dict:
        """One reply in a fixed form, from the model on this computer (llm.ollama_model), whatever llm.use says: the prompt holds the
        saved answers. {} without a usable reply."""
        model = self.model if self.use == "ollama" else self.reader
        if not model or int((len(system) + len(user)) / CHARS_PER_TOKEN) + 1000 > self.context or not self._is_here(model):
            return {}
        r = self._post("/api/chat", {
            "model": model, "stream": False, "think": False, "truncate": False, "shift": False, "keep_alive": "10m",
            "format": {"type": "object", "properties": answer, "required": list(answer)},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"num_ctx": self.context, "num_predict": 420, "temperature": 0}})
        if r.status_code >= 500:
            raise Throttled(f"Ollama error {r.status_code}: {r.text[:200]}")
        if r.status_code != 200:
            log.info("   The reading model refused a question (%s)", r.status_code)
            return {}
        self.usage[model] += 1
        return _json_object((r.json().get("message") or {}).get("content") or "") or {}

    def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        """The texts as numbers, for the trained question classifier. On this computer only. [] when the model isn't here."""
        if not self._is_here(model):
            return []
        r = self._post("/api/embed", {"model": model, "input": texts, "keep_alive": "10m"})
        if r.status_code != 200:
            raise Throttled(f"Ollama error {r.status_code}: {r.text[:200]}")
        self.usage[model] += 1
        return r.json()["embeddings"]

    # ---------------------------------------------------------------- Ollama

    def _post(self, path: str, body: dict) -> requests.Response:
        deadline = time.monotonic() + PATIENCE
        while True:
            try:
                return self.http.post(OLLAMA + path, json=body, timeout=(5, TIMEOUT), allow_redirects=False)
            except requests.ConnectionError as e:
                if time.monotonic() > deadline:
                    raise Throttled("Ollama isn't answering on this computer; try again when it is running") from e
                time.sleep(5)
            except requests.Timeout as e:
                raise Throttled(f"Ollama took longer than {TIMEOUT // 60} minutes to answer") from e

    def _is_here(self, model: str) -> bool:
        """Checked once per model before saved answers go to it. In the middle of a run a missing model means no answer, not the end of the run."""
        if model not in self._here:
            r = self._post("/api/show", {"model": model})   # waits for an Ollama that is restarting, then Throttled
            info = r.json() if r.status_code == 200 else {}
            self._here[model] = r.status_code == 200 and not re.search(r"(?i)[:-]cloud$", model) and not (info.get("remote_host") or info.get("remote_model"))
            if not self._here[model]:
                log.warning("   %s isn't a model on this computer: questions that need it are asked", model)
        return self._here[model]

    def _check_local(self) -> None:
        for model in dict.fromkeys(filter(None, (self.model if self.use == "ollama" else "", self.sort_model, self.reader))):
            self._check_one(model)

    def _check_one(self, model: str) -> None:
        """The model must be downloaded here. A cloud model looks like a local one but runs on ollama.com."""
        cloud = NotConfigured(f"{model} is an Ollama cloud model: prompts would leave this computer. Choose a local model")
        if re.search(r"(?i)[:-]cloud$", model):
            raise cloud
        try:
            r = self.http.post(OLLAMA + "/api/show", json={"model": model}, timeout=30, allow_redirects=False)
        except requests.RequestException as e:
            raise NotConfigured("Ollama isn't running on this computer: start it, then try again") from e
        if r.status_code != 200:
            raise NotConfigured(f"Ollama doesn't have {model} on this computer: run `ollama pull {model}`")
        info = r.json()
        if info.get("remote_host") or info.get("remote_model"):
            raise cloud

    def _ollama(self, system: str, user: str, max_tokens: int, attempt: int) -> tuple[str, bool]:
        need = int((len(system) + len(user)) / CHARS_PER_TOKEN)
        if need + 1000 > self.context:  # Ollama would silently drop the start, which holds the facts and the rules
            raise ValueError(f"The prompt is too long for the model's context ({need} of {self.context} tokens): raise llm.context")
        r = self._post("/api/chat", {
            "model": self.model, "stream": False, "format": "json", "think": self.thinking, "truncate": False, "shift": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"num_ctx": self.context, "num_predict": min(max_tokens, self.context - need),
                        "temperature": 0.3 * attempt},  # the same request at 0 would fail the same way again
        })
        if r.status_code != 200:
            if r.status_code >= 500:
                raise Throttled(f"Ollama error {r.status_code}: {r.text[:200]}")
            raise RuntimeError(f"Ollama refused the request ({r.status_code}): {r.text[:200]}")
        data = r.json()
        return (data.get("message") or {}).get("content") or "", data.get("done_reason") == "stop"

    # ---------------------------------------------------------------- Claude

    def _claude(self, system: str, user: str) -> tuple[str, bool]:
        # Only what the program needs to find its own sign-in. No ANTHROPIC_* or cloud-provider variable gets through:
        # those could move the request to a paid API key or another address.
        env = {k: os.environ[k] for k in ("HOME", "PATH", "USER", "LOGNAME", "LANG", "TMPDIR") if k in os.environ}
        with tempfile.TemporaryDirectory(prefix="jobagent-claude-") as empty:
            cmd = [self.exe, "-p", "--model", self.model, "--output-format", "json", "--system-prompt", _CLAUDE_SYSTEM,
                   "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
                   "--no-session-persistence"]
            try:  # the prompt goes through stdin: arguments are visible to other programs on this computer
                p = subprocess.run(cmd, input=f"{system}\n\n{user}", capture_output=True, text=True, encoding="utf-8",
                                   cwd=empty, env=env, timeout=TIMEOUT)
            except subprocess.TimeoutExpired as e:
                raise Throttled(f"Claude took longer than {TIMEOUT // 60} minutes to answer") from e
        try:
            out = json.loads(p.stdout)
        except ValueError:
            out = {}
        if p.returncode or not isinstance(out, dict) or out.get("is_error") or "result" not in out:
            detail = str(out.get("result") if isinstance(out, dict) and out.get("result") else p.stderr or p.stdout).strip()[:200]
            raise Throttled(f"Claude did not answer (not signed in, or the plan's limit is reached?): {detail}")
        return str(out["result"]), True


_CLAUDE_SYSTEM = "Follow the instructions in the message and reply with one JSON object and nothing else."


def _refuse_private(private: bool) -> None:
    """Mail holds whatever people write to the applicant, so it is only ever read by the model on this computer. Forms,
    screening and the resume parser build prompts without private facts (answers.check_private) and pass private=False."""
    if private:
        raise NotConfigured("Claude can't sort mail: it holds private messages. Set llm.use to ollama, or leave "
                            "daily.scan_inbox off")


# Qwen writes the words prompts ask for (__UNKNOWN__) without quotes, which would lose the answers to a whole page
_BARE_WORD = re.compile(r"([:\[,]\s*)(__[A-Z_]+__)(?=\s*[,}\]])")


def _json_object(text: str) -> dict | None:
    found = [text, *(m.group(0) for m in [re.search(r"\{.*\}", text, re.S)] if m)]
    for candidate in (*found, *(_BARE_WORD.sub(r'\1"\2"', t) for t in found)):
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return None
