"""llm_think 遇到 429 重試的測試（假 client，不用真金鑰）。"""
import json

import httpx
import pytest
from openai import RateLimitError

from agent.router import llm_think


def _rate_limit_error():
    request = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    response = httpx.Response(429, request=request)
    return RateLimitError("429 quota exceeded", response=response, body=None)


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, plan):
        self.message = _FakeMessage(json.dumps(plan))


class _FakeResponse:
    def __init__(self, plan):
        self.choices = [_FakeChoice(plan)]


class _FakeCompletions:
    def __init__(self, outcomes):
        self.outcomes = outcomes
        self.calls = 0

    def create(self, **kwargs):
        outcome = self.outcomes[self.calls]
        self.calls += 1
        if isinstance(outcome, Exception):
            raise outcome
        return _FakeResponse(outcome)


class _FakeChat:
    def __init__(self, outcomes):
        self.completions = _FakeCompletions(outcomes)


class _FakeClient:
    def __init__(self, outcomes):
        self.chat = _FakeChat(outcomes)


@pytest.fixture
def _llm_env(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "fake-key")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "fake-model")


def _run(monkeypatch, outcomes):
    waits = []
    monkeypatch.setattr("time.sleep", waits.append)
    fake = _FakeClient(outcomes)
    monkeypatch.setattr("agent.router.OpenAI", lambda **kwargs: fake)
    result = llm_think("2025-09-18 備轉為什麼這麼低？", [])
    return result, waits, fake.chat.completions.calls


def test_retry_after_429_then_success(monkeypatch, _llm_env):
    """429 兩次後成功：回傳計畫，等了 5 秒和 10 秒。"""
    result, waits, calls = _run(monkeypatch, [
        _rate_limit_error(), _rate_limit_error(),
        {"tool": "decompose_change", "args": {"date": "2025-09-18"}},
    ])
    assert result == {"tool": "decompose_change", "args": {"date": "2025-09-18"}}
    assert waits == [5, 10]
    assert calls == 3


def test_give_up_after_three_429s(monkeypatch, _llm_env):
    """429 三次都失敗：回傳 None，只等兩次。"""
    result, waits, calls = _run(monkeypatch, [_rate_limit_error()] * 3)
    assert result is None
    assert waits == [5, 10]
    assert calls == 3


def test_other_error_no_retry(monkeypatch, _llm_env):
    """不是 429 的錯誤不重試，直接 fallback。"""
    result, waits, calls = _run(monkeypatch, [ValueError("bad request")])
    assert result is None
    assert waits == []
    assert calls == 1
