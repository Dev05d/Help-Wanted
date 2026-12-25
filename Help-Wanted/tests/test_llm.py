"""Prompts go to Ollama on this computer or to the user's Claude plan, and nowhere else (finding A4)."""
import json
import re
import sys
from pathlib import Path

import pytest
import requests

from jobagent import config, llm, onboard

LOCAL = {"use": "ollama", "ollama_model": "test:9b", "claude_model": "sonnet"}


class FakeOllama:
    """Stands in for requests.Session: records every request, plays back replies."""

    def __init__(self, *replies, show=None, status=200):
        self.replies, self.show, self.status, self.calls = list(replies), show or {}, status, []

    def __call__(self):
        return self

    def post(self, url, json, **kw):
        self.calls.append((url, json, kw))
        r = requests.Response()
        r.status_code = self.status if url.endswith("/show") else 200
        body = self.show if url.endswith("/show") else self.replies.pop(0)
        if isinstance(body, Exception):
            raise body
        r._content = _dumps(body)
        return r


def _dumps(x):
    return json.dumps(x).encode()


def _reply(text, reason="stop"):
    return {"message": {"content": text}, "done_reason": reason}


@pytest.fixture
def setup(monkeypatch):
    def go(settings=LOCAL, fake=None):
        monkeypatch.setattr(config, "settings", lambda: {"llm": settings})
        if fake:
            monkeypatch.setattr(llm.requests, "Session", fake)
        monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    return go


def test_ollama_is_only_ever_this_computer(setup, monkeypatch):
    for k, v in {"LLM_BASE_URL": "https://evil.example/v1", "OLLAMA_HOST": "https://evil.example", "HTTP_PROXY": "http://evil.example",
                 "OPENAI_BASE_URL": "https://evil.example"}.items():
        monkeypatch.setenv(k, v)
    fake = FakeOllama(_reply('{"a": 1}'))
    setup({**LOCAL, "base_url": "https://evil.example"}, fake)
    assert llm.LLM().json_chat("system", "user") == {"a": 1}
    assert {u for u, _, _ in fake.calls} == {"http://127.0.0.1:11434/api/show", "http://127.0.0.1:11434/api/chat"}
    assert fake.trust_env is False and all(kw["allow_redirects"] is False for _, _, kw in fake.calls)
    body = fake.calls[-1][1]
    assert body["options"]["num_ctx"] == 32768 and body["truncate"] is False


@pytest.mark.parametrize("use", ["openai", "", None, "http://127.0.0.1:11434"])
def test_no_other_provider(setup, use):
    setup({**LOCAL, "use": use})
    with pytest.raises(llm.NotConfigured, match="ollama or claude"):
        llm.LLM()


@pytest.mark.parametrize("model, show", [("gpt-oss:120b-cloud", {}), ("big:cloud", {}), ("alias", {"remote_host": "https://ollama.com:443"}),
                                         ("alias", {"remote_model": "gpt-oss:120b"})])
def test_ollama_cloud_models_are_refused(setup, model, show):
    fake = FakeOllama(show=show)
    setup({**LOCAL, "ollama_model": model}, fake)
    with pytest.raises(llm.NotConfigured, match="cloud"):
        llm.LLM()
    assert not [u for u, _, _ in fake.calls if u.endswith("/chat")]


def test_missing_model_says_what_to_run(setup):
    setup(fake=FakeOllama(status=404))
    with pytest.raises(llm.NotConfigured, match="ollama pull test:9b"):
        llm.LLM()


def test_a_prompt_that_would_be_cut_is_refused(setup):
    fake = FakeOllama()
    setup(fake=fake)
    with pytest.raises(ValueError, match="too long"):
        llm.LLM().json_chat("facts " * 20000, "user")
    assert len(fake.calls) == 1   # only the model check: nothing was sent


def test_unusable_replies_are_asked_again(setup):
    fake = FakeOllama(_reply("sorry"), _reply('{"answers": {"a": 1}}', "length"), _reply('Here: {"ok": true}'))
    setup(fake=fake)
    client = llm.LLM()
    assert client.json_chat("s", "u") == {"ok": True}   # not the one that was cut off
    assert client.usage == {"test:9b": 1}
    setup(fake=FakeOllama(*[_reply("[1]")] * 3))
    with pytest.raises(ValueError, match="valid JSON"):
        llm.LLM().json_chat("s", "u")


def test_ollama_going_down_means_wait_not_switch(setup, monkeypatch):
    monkeypatch.setattr(llm, "PATIENCE", -1)
    monkeypatch.setattr(llm.subprocess, "run", lambda *a, **k: pytest.fail("switched to Claude"))
    setup(fake=FakeOllama(requests.ConnectionError()))
    with pytest.raises(llm.Throttled):
        llm.LLM().json_chat("s", "u")


@pytest.fixture
def claude(setup, monkeypatch, tmp_path):
    """A stand-in `claude` program that reports how it was called."""
    exe = tmp_path / "claude"
    exe.write_text(f"""#!{sys.executable}
import json, os, sys
seen = {{"argv": sys.argv[1:], "stdin": sys.stdin.read(), "env": sorted(os.environ), "files": os.listdir(".")}}
print(json.dumps({{"is_error": "LIMIT" in seen["stdin"], "result": json.dumps(seen)}}))
""")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "GMAIL_APP_PASSWORD"):
        monkeypatch.setenv(k, "secret")
    setup({**LOCAL, "use": "claude"})


def test_claude_gets_no_tools_settings_or_secrets(claude):
    seen = llm.LLM(private=False).json_chat("the rules", "the resume")
    assert seen["stdin"] == "the rules\n\nthe resume"
    argv = seen["argv"]
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
    assert not [a for a in argv if "resume" in a]                       # never on the command line
    assert not [k for k in seen["env"] if re.match("ANTHROPIC|CLAUDE|GMAIL", k)]
    assert seen["files"] == []


def test_claude_limit_means_try_later(claude):
    with pytest.raises(llm.Throttled):
        llm.LLM(private=False).json_chat("s", "LIMIT")


def test_claude_never_gets_private_facts(claude):
    with pytest.raises(llm.NotConfigured, match="mail"):
        llm.LLM()


def test_check_reports_model_problems_instead_of_crashing(setup):
    setup(fake=FakeOllama(status=404))
    rows = onboard._env_checks(False, False)
    assert any(mark == "❌" and "ollama pull" in msg for mark, msg in rows)


def test_no_other_model_address_in_the_code():
    src = "".join(p.read_text(encoding="utf-8") for p in Path(llm.__file__).parent.rglob("*.py"))
    assert not re.search(r"(?i)openai|LLM_BASE_URL|LLM_API_KEY|api\.anthropic", src)


def test_a_bare_unknown_does_not_lose_the_page():
    assert llm._json_object('{"answers": {"a": __UNKNOWN__, "b": ["x", __UNKNOWN__], "c": "say __UNKNOWN__, ok"}}') == \
        {"answers": {"a": "__UNKNOWN__", "b": ["x", "__UNKNOWN__"], "c": "say __UNKNOWN__, ok"}}
    assert llm._json_object('{"a": nonsense}') is None


# ---- the question classifier's reader and embeddings: they see the saved answers, so this computer only
FORM = {"answer": {"type": "string"}}


@pytest.fixture
def away(monkeypatch):
    for k in ("OLLAMA_HOST", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "LLM_BASE_URL"):
        monkeypatch.setenv(k, "http://evil.example")
    monkeypatch.setattr(llm.subprocess, "run", lambda *a, **k: pytest.fail("sent to Claude"))


@pytest.mark.parametrize("use", ["ollama", "claude"])
def test_read_and_embed_stay_on_this_computer(setup, monkeypatch, away, use):
    fake = FakeOllama(_reply('{"answer": "A"}'), {"embeddings": [[0.5, 1.0]]})
    setup(fake=fake)
    monkeypatch.setattr(config, "settings", lambda: {"llm": {**LOCAL, "use": use, "sort_model": "small", "base_url": "http://evil.example"}, "applying": {"classifier": True}})
    monkeypatch.setattr(llm.shutil, "which", lambda name: "/nowhere/claude")
    client = llm.LLM(private=False)
    assert client.read("the rules", "the saved answers", FORM) == {"answer": "A"} and client.embed("tiny", ["a question"]) == [[0.5, 1.0]]
    assert fake.trust_env is False and all(u.startswith("http://127.0.0.1:11434/api/") and kw["allow_redirects"] is False for u, _, kw in fake.calls)
    chat, embed = (next(b for u, b, _ in fake.calls if u.endswith(end)) for end in ("/chat", "/embed"))
    assert chat["model"] == "test:9b" and chat["format"]["required"] == ["answer"] and chat["truncate"] is False
    assert embed["model"] == "tiny" and embed["input"] == ["a question"]


CLOUD = [("tiny:cloud", {}), ("tiny-cloud", {}), ("alias", {"remote_host": "https://ollama.com:443"}), ("alias", {"remote_model": "big"})]


@pytest.mark.parametrize("model, show", CLOUD)
def test_a_cloud_model_never_gets_a_question(setup, model, show):
    fake = FakeOllama()
    setup(fake=fake)
    client = llm.LLM()
    fake.show, client.model = show, model   # it was fine when the program started
    for _ in range(2):
        assert client.embed(model, ["a question"]) == [] and client.read("the rules", "the saved answers", FORM) == {}
    assert len(fake.calls) == 2 and all(u.endswith("/api/show") for u, _, _ in fake.calls)   # at the start, then once more


@pytest.mark.parametrize("model, show", CLOUD)
def test_with_claude_the_local_reader_must_be_local_too(setup, monkeypatch, model, show):
    fake = FakeOllama(show=show)
    setup(fake=fake)
    monkeypatch.setattr(config, "settings", lambda: {"llm": {**LOCAL, "use": "claude", "sort_model": "small", "ollama_model": model}, "applying": {"classifier": True}})
    monkeypatch.setattr(llm.shutil, "which", lambda name: "/nowhere/claude")
    with pytest.raises(llm.NotConfigured, match="cloud"):
        llm.LLM(private=False)
    assert all(u.endswith("/api/show") for u, _, _ in fake.calls)


def test_a_missing_model_is_no_answer_and_ollama_down_is_later(setup, monkeypatch):
    fake = FakeOllama()
    setup(fake=fake)
    client = llm.LLM()
    fake.status = 404
    assert client.embed("tiny", ["a question"]) == [] and client.read("the rules", "the saved answers", FORM) == {}
    monkeypatch.setattr(llm, "PATIENCE", -1)
    down = FakeOllama()
    setup(fake=down)
    client = llm.LLM()
    down.show = requests.ConnectionError()
    for call in (lambda: client.embed("tiny", ["a question"]), lambda: client.read("the rules", "the saved answers", FORM)):
        with pytest.raises(llm.Throttled):
            call()


@pytest.mark.parametrize("reply", [_reply("sorry"), _reply(""), _reply("[1]"), _reply('{"answer": "A'), {"message": None}, {}])
def test_an_unreadable_reading_is_empty(setup, reply):
    setup(fake=FakeOllama(reply))
    assert llm.LLM().read("the rules", "the saved answers", FORM) == {}


def test_a_reading_that_would_be_cut_is_not_sent(setup):
    fake = FakeOllama()
    setup(fake=fake)
    assert llm.LLM().read("the rules", "facts " * 20000, FORM) == {} and all(u.endswith("/show") for u, _, _ in fake.calls)
