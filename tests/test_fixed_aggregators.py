"""Exercise both fixed endpoints through the real SDK without network access."""
from __future__ import annotations

import json

import httpx
import pytest

from eval_agents.config import load_agents
from eval_agents.providers.base import ChatMessage, MissingCredentials, ToolResult, ToolSpec
from eval_agents.registry import create_provider

CASES = [
    ("cheaper-inference", "CHEAPER_INFERENCE_API_KEY", "gpt-4.1-mini", "https://api.cheaperinference.com/v1"),
    ("freeai", "FREEAI_API_KEY", "auto/chat:free", "https://www.freeai.com/api/v1"),
]


@pytest.mark.parametrize("provider,env,model,url", CASES)
def test_chat_and_tool_turns(monkeypatch, provider, env, model, url):
    seen = []

    def respond(_, request):
        seen.append(request)
        message = {"role": "assistant", "content": "done"}
        if len(seen) == 2:
            message["tool_calls"] = [{"id": "call1", "type": "function",
                                      "function": {"name": "lookup", "arguments": '{"id": 7}'}}]
        return httpx.Response(200, json={
            "model": "served-model", "choices": [{"index": 0, "message": message}],
            "usage": {"prompt_tokens": 14, "completion_tokens": 6, "total_tokens": 20},
        })

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    for key in ("OPENAI_API_KEY", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID", "OPENAI_ADMIN_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(key, "unrelated")
    for key in ("OPENAI_BASE_URL", "OPENROUTER_BASE_URL", env.replace("_API_KEY", "_BASE_URL")):
        monkeypatch.setenv(key, "https://other.example")
    for _, other_key, _, _ in CASES:
        monkeypatch.setenv(other_key, "other-provider")
    monkeypatch.setenv(env, " dedicated ")
    monkeypatch.delenv("OPENAI_CUSTOM_HEADERS", raising=False)
    adapter = create_provider(provider, model)
    assert adapter.supports_tools and not seen
    with pytest.raises(ValueError, match="effort"):
        adapter.set_effort("low")

    history = [ChatMessage("user", "ticket")]
    tools = [ToolSpec("lookup", "Look up a ticket", {"type": "object"})]
    with adapter.client:
        reply = adapter.complete(history, system="triage", max_tokens=40)
        turn = adapter.complete_with_tools(history, tools, system="triage", max_tokens=40)
        result = ToolResult("call1", "lookup", "open")
        adapter.complete_with_tools([*history, turn, [result]], tools, system="triage", max_tokens=40)

    assert reply.text == "done"
    assert reply.model == turn.model == "served-model"
    assert (reply.input_tokens, reply.output_tokens) == (14, 6)
    assert turn.tool_calls[0].arguments == {"id": 7}
    assert len(seen) == 3
    for request in seen:
        assert str(request.url) == url + "/chat/completions"
        assert request.headers.get_list("authorization") == ["Bearer dedicated"]
        assert "openai-organization" not in request.headers and "openai-project" not in request.headers
        paid = provider == "cheaper-inference"
        assert request.headers.get("x-ci-model-lock") == ("1" if paid else None)
        assert request.headers.get("x-ci-techniques") == ("off" if paid else None)
        body = json.loads(request.content)
        assert body["model"] == model and body["max_tokens"] == 40
        assert "max_completion_tokens" not in body and "reasoning_effort" not in body
        assert body["messages"][0] == {"role": "system", "content": "triage"}
    assert body["tools"][0]["function"]["name"] == "lookup"
    assert body["messages"][-1] == {"role": "tool", "tool_call_id": "call1", "content": "open"}


@pytest.mark.parametrize("provider,env,model,url", CASES)
def test_requires_dedicated_key_and_explicit_model(monkeypatch, provider, env, model, url):
    monkeypatch.setenv("OPENAI_API_KEY", "other")
    monkeypatch.setenv(env, "  ")
    with pytest.raises(MissingCredentials, match=env):
        create_provider(provider, model)
    monkeypatch.setenv(env, "dedicated")
    with pytest.raises(ValueError, match="model"):
        create_provider(provider, " ")
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", "Authorization: Bearer unrelated")
    with pytest.raises(ValueError, match="OPENAI_CUSTOM_HEADERS"):
        create_provider(provider, model)


@pytest.mark.parametrize("provider,env,model,url", CASES)
@pytest.mark.parametrize("status", [307, 400])
def test_redirects_and_error_bodies_stay_private(monkeypatch, provider, env, model, url, status):
    seen = []

    def respond(_, request):
        seen.append(request)
        return httpx.Response(status, headers={"location": "https://other.example"}, text="private prompt")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    monkeypatch.setenv(env, "dedicated")
    monkeypatch.delenv("OPENAI_CUSTOM_HEADERS", raising=False)
    adapter = create_provider(provider, model)
    with adapter.client, pytest.raises(RuntimeError, match=str(status)) as exc:
        adapter.complete([ChatMessage("user", "ticket")])
    assert "private" not in str(exc.value)
    assert len(seen) == 1 and str(seen[0].url) == url + "/chat/completions"


def test_keys_alone_do_not_enable_candidates(monkeypatch):
    for _, env, _, _ in CASES:
        monkeypatch.setenv(env, "dedicated")
    spec = {"name": "offline", "provider": "mock", "model": "mock-judge"}
    candidates, _ = load_agents({"candidates": [spec], "judge": spec})
    assert [a.name for a in candidates] == ["offline"]
