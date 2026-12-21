import json
import traceback

import httpx
import pytest

from hindcast.agents import (DEFAULT_GEMINI, GEMINI_MODELS, AgentError, QuotaExhausted, baseline, gemini_client,
                             make_gemini)
from hindcast.model import Hit

HITS = [Hit("docs/a.md", "Alpha", "alpha text", -30.0), Hit("docs/b.md", "Beta", "beta text", -10.0)]


def test_baseline_answers_with_the_best_hit_or_abstains_below_the_threshold():
    assert baseline("q", lambda q: HITS).sources == ["docs/a.md > Alpha"]
    weak = baseline("q", lambda q: HITS[1:])
    assert weak.abstained and weak.text == "I don't know"
    assert baseline("q", lambda q: []).abstained


def call(name: str, args: dict, tokens=10):
    steps = [{"type": "thought", "signature": "sig"}, {"type": "function_call", "id": "c1", "name": name, "arguments": args}]
    return httpx.Response(200, json={"id": "i1", "status": "requires_action", "model": "m", "role": "model",
                                     "created": "2026-12-14T00:00:00Z", "updated": "2026-12-14T00:00:00Z",
                                     "steps": steps, "usage": {"total_tokens": tokens}})


def reply(payload: dict, tokens=42):
    return call("answer", payload, tokens)


def quota_error(delay: str):
    return httpx.Response(429, json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded.",
                                               "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo",
                                                            "retryDelay": delay}]}})


class FakeGoogle:
    def __init__(self, *responses):
        self.responses, self.requests, self.sleeps = list(responses), [], []

    def __call__(self, request):
        self.requests.append(request)
        return self.responses.pop(0)

    def agent(self):
        client = gemini_client("test-key", httpx.Client(transport=httpx.MockTransport(self)))
        return make_gemini(client, DEFAULT_GEMINI, pace=0, sleep=self.sleeps.append)


def test_gemini_searches_then_answers_and_cites_only_files_search_returned():
    searched = []
    fake = FakeGoogle(call("search", {"query": "alpha?"}), reply({"answer": "Use alpha.", "sources": ["docs/a.md", "docs/made_up.md"], "know": True}, 42))
    answer = fake.agent()("how?", lambda q: searched.append(q) or HITS)
    assert (answer.text, answer.sources, answer.abstained, answer.tokens) == ("Use alpha.", ["docs/a.md"], False, 52)
    assert searched == ["alpha?"] and answer.requests == 2
    assert answer.searches == [{"query": "alpha?", "found": ["docs/a.md > Alpha", "docs/b.md > Beta"]}]
    first, second = (json.loads(r.content) for r in fake.requests)
    assert first["model"] == DEFAULT_GEMINI and first["store"] is False  # stateless: nothing kept at Google
    assert first["generation_config"]["thinking_level"] == GEMINI_MODELS[DEFAULT_GEMINI][0]
    assert not {"temperature", "top_p", "top_k"} & set(first["generation_config"])
    assert {tool["name"] for tool in first["tools"]} == {"search", "answer"}  # no web search, no URL context
    assert [step["type"] for step in second["input"]] == ["user_input", "thought", "function_call", "function_result"]
    assert second["input"][1] == {"type": "thought", "signature": "sig"}  # model steps come back exactly as received
    assert "alpha text" in json.dumps(second["input"][-1])  # the search results went back to the model


def test_gemini_must_answer_after_five_searches():
    fake = FakeGoogle(*[call("search", {"query": "q"}) for _ in range(5)], reply({"answer": "x", "sources": [], "know": True}))
    fake.agent()("q", lambda q: HITS)
    last = json.loads(fake.requests[-1].content)
    assert last["generation_config"]["tool_choice"]["allowed_tools"]["tools"] == ["answer"]
    assert len(fake.requests) == 6


def test_gemini_says_i_dont_know_when_the_model_does():
    answer = FakeGoogle(reply({"answer": "guess", "sources": [], "know": False})).agent()("q", lambda q: HITS)
    assert answer.abstained and answer.text == "I don't know"


def test_gemini_waits_as_told_on_429_then_retries():
    fake = FakeGoogle(quota_error("37s"), reply({"answer": "ok", "sources": [], "know": True}))
    assert fake.agent()("q", lambda q: HITS).text == "ok"
    assert 37.0 in fake.sleeps and len(fake.requests) == 2


def test_gemini_gives_up_with_a_clear_message_when_told_to_wait_too_long():
    fake = FakeGoogle(quota_error("3600s"))
    with pytest.raises(QuotaExhausted, match="3600s.*Run the same command later"):
        fake.agent()("q", lambda q: HITS)


def refused(request):
    raise httpx.ConnectError(f"cannot connect, headers were {dict(request.headers)}", request=request)


@pytest.mark.parametrize("outcome", [
    httpx.Response(400, json={"error": {"code": 400, "message": "boom", "status": "INVALID_ARGUMENT"}}),
    httpx.Response(429, json={"error": {"code": 429, "message": "boom", "status": "RESOURCE_EXHAUSTED"}}),
    refused,
])
def test_the_api_key_never_appears_in_an_error(outcome):
    send = outcome if callable(outcome) else lambda request: outcome
    client = gemini_client("test-key", httpx.Client(transport=httpx.MockTransport(send)))
    with pytest.raises(AgentError) as caught:
        make_gemini(client, DEFAULT_GEMINI, pace=0, sleep=lambda _: None)("q", lambda q: HITS)
    shown = str(caught.value) + repr(caught.value) + "".join(traceback.format_exception(caught.value))
    assert "test-key" not in shown


def test_gemini_waits_out_a_brief_overload_then_retries_and_gives_up_if_it_lasts():
    overloaded = httpx.Response(503, json={"error": {"code": 503, "message": "high demand"}})
    fake = FakeGoogle(overloaded, reply({"answer": "ok", "sources": [], "know": True}))
    assert fake.agent()("q", lambda q: HITS).text == "ok" and 30 in fake.sleeps
    with pytest.raises(Exception, match="overloaded.*Run the same command later"):
        FakeGoogle(overloaded, overloaded, overloaded).agent()("q", lambda q: HITS)
