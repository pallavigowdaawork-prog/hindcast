"""An agent is a function from (question text, search) to an Answer. That is the one seam.

`search` is already bound to the moment the question was asked: an agent cannot
choose a time, and never sees one.
"""
import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Callable

import httpx
from google import genai
# The SDK has no public name for these yet; pyproject.toml holds google-genai to the version this was tested with.
from google.genai._interactions_errors import APIConnectionError, APIStatusError
from google.genai.types import HttpOptions, HttpRetryOptions

from .model import Answer, Hit

Search = Callable[[str], list[Hit]]
Agent = Callable[[str, Search], Answer]

DONT_KNOW = "I don't know"
BASELINE_MAX_SCORE = -30.0  # bm25 is negative; a best hit scoring above this is too weak to answer with
# model -> (thinking level, release date). Nothing written after release can be in a model's training data.
GEMINI_MODELS = {
    "gemini-3.1-flash-lite": ("minimal", datetime(2026, 5, 7, tzinfo=timezone.utc)),
    "gemini-3.5-flash-lite": ("minimal", datetime(2026, 7, 21, tzinfo=timezone.utc)),
}
DEFAULT_GEMINI = "gemini-3.1-flash-lite"
RELEASED = {name: released for name, (_, released) in GEMINI_MODELS.items()}
PASSAGES, PASSAGE_CHARS, QUESTION_CHARS, MAX_SEARCHES = 8, 2000, 4000, 5
MAX_WAIT_SECONDS, MAX_ATTEMPTS, REQUEST_TIMEOUT, OVERLOADED_WAIT = 120, 3, 180, 30


class AgentError(RuntimeError):
    pass


class QuotaExhausted(AgentError):
    pass


def baseline(question: str, search: Search) -> Answer:
    hits = search(question)
    looked = [{"query": question[:200], "found": [h.source for h in hits]}]
    if not hits or hits[0].score > BASELINE_MAX_SCORE:
        return Answer(DONT_KNOW, abstained=True, searches=looked)
    return Answer(hits[0].text, [hits[0].source], searches=looked)


INSTRUCTIONS = (
    "You answer questions about a Python library. Use the `search` tool (the library's documentation and source "
    "code, exactly as they were when the question was asked) at most 5 times, then call `answer`. You may also "
    "use your own general knowledge of Python and its ecosystem. The person asking uses the library and cannot "
    "change it: tell them what to do in their own code or versions, not how to patch the library. If the cause "
    "is a known bug or a missing feature, say so plainly. Be concrete and short. In `sources` list only "
    "files that `search` returned to you. If you cannot answer with confidence, set `know` to false.")
TOOLS = [
    {"type": "function", "name": "search", "description": "Search the library's documentation and source code.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"type": "function", "name": "answer", "description": "Give the final answer.",
     "parameters": {"type": "object", "required": ["answer", "sources", "know"], "properties": {
         "answer": {"type": "string"}, "sources": {"type": "array", "items": {"type": "string"}},
         "know": {"type": "boolean"}}}}]


def gemini_client(api_key: str, http: httpx.Client | None = None) -> genai.Client:
    options = HttpOptions(timeout=REQUEST_TIMEOUT * 1000, retry_options=HttpRetryOptions(attempts=1),  # we retry
                          headers={"User-Agent": "hindcast/0.1"}, httpx_client=http)
    return genai.Client(api_key=api_key, http_options=options)


def make_gemini(client: genai.Client, model: str, pace: float = 4.2, sleep: Callable[[float], None] = time.sleep) -> Agent:
    """Free tier allows about 15 requests a minute: pace calls, and wait on a 429 for as long as Google says."""
    thinking = GEMINI_MODELS[model][0]

    def generate(history: list, must_answer: bool) -> tuple:
        allowed = ["answer"] if must_answer else ["search", "answer"]
        for attempt in range(1, MAX_ATTEMPTS + 1):
            sleep(pace)
            try:
                # store=False: the default keeps the conversation at Google. Our two functions are the only tools.
                return client.interactions.create(
                    model=model, input=history, tools=TOOLS, system_instruction=INSTRUCTIONS, store=False,
                    generation_config={"thinking_level": thinking,
                                       "tool_choice": {"allowed_tools": {"mode": "any", "tools": allowed}}}), attempt
            except APIConnectionError as error:  # name the kind only: transport messages can quote headers
                raise AgentError(f"could not reach Gemini ({type(error.__cause__ or error).__name__})") from None
            except APIStatusError as error:
                status, body = error.status_code, error.body
            message = error_message(body)
            if status not in (429, 503):  # 503: "high demand", usually brief
                raise AgentError(f"Gemini returned {status}: {message}")
            wait = retry_delay(body) if status == 429 else OVERLOADED_WAIT
            if status == 503 and attempt == MAX_ATTEMPTS:
                raise AgentError(f"Gemini is overloaded (503): {message} Run the same command later; answers so far are saved.")
            if wait > MAX_WAIT_SECONDS or attempt == MAX_ATTEMPTS:
                raise QuotaExhausted(f"Gemini quota used up (asks for a {wait:.0f}s wait): {message} "
                                     f"Run the same command later; answers so far are saved.")
            sleep(wait)

    def gemini(question: str, search: Search) -> Answer:
        history: list = [{"type": "user_input", "content": [{"type": "text", "text": question[:QUESTION_CHARS]}]}]
        returned: set[str] = set()  # files and sections search really returned for this question
        looked: list[dict] = []
        tokens = requests = 0
        while True:
            interaction, attempts = generate(history, must_answer=len(looked) >= MAX_SEARCHES)
            requests += attempts
            tokens += (interaction.usage and interaction.usage.total_tokens) or 0
            calls = [step for step in interaction.steps or [] if step.type == "function_call"]
            if not calls:
                raise AgentError("Gemini replied without calling a tool")
            history.extend(interaction.steps)  # exactly as received: thought signatures must come back
            for call in calls:
                if call.name == "answer":
                    return final_answer(call.arguments, returned, tokens=tokens, searches=looked, requests=requests)
                if call.name != "search":
                    raise AgentError(f"Gemini called an unknown tool {call.name!r}")
                if len(looked) == MAX_SEARCHES:
                    output = {"error": "search limit reached: call answer now"}
                else:
                    hits = search(call.arguments["query"])[:PASSAGES]
                    looked.append({"query": call.arguments["query"], "found": [h.source for h in hits]})
                    returned.update(h.path for h in hits)
                    returned.update(h.source for h in hits)
                    output = {"results": [{"source": h.source, "text": h.text[:PASSAGE_CHARS]} for h in hits]}
                history.append({"type": "function_result", "name": call.name, "call_id": call.id,
                                "result": [{"type": "text", "text": json.dumps(output)}]})

    return gemini


def final_answer(args: dict, returned: set[str], **spent) -> Answer:
    cited = [s for s in dict.fromkeys(args.get("sources", [])) if s in returned]
    if not args.get("know"):
        return Answer(DONT_KNOW, cited, abstained=True, **spent)
    return Answer(args["answer"], cited, **spent)


def error_message(body) -> str:
    try:
        return body["error"]["message"]
    except (KeyError, TypeError):
        return str(body)[:200]


def retry_delay(body) -> float:
    try:
        details = body["error"]["details"]
    except (KeyError, TypeError):
        return 60.0
    for item in details:
        if item.get("@type", "").endswith("RetryInfo") and (match := re.fullmatch(r"([\d.]+)s", item.get("retryDelay", ""))):
            return float(match.group(1))
    return 60.0


def get_agent(name: str) -> Agent:
    if name == "baseline":
        return baseline
    if name in GEMINI_MODELS:
        if not (key := os.environ.get("GEMINI_API_KEY", "").strip()):
            raise AgentError(f"the {name} agent needs GEMINI_API_KEY in the environment (not set); "
                             "run with --agent baseline, which needs no key")
        return make_gemini(gemini_client(key), name)
    raise AgentError(f"unknown agent {name!r}; choose baseline or one of {', '.join(GEMINI_MODELS)}")
