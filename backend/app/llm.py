"""One place to call LLMs. Agents ask for a *role*, not a provider.

Roles:
  - "reasoner":  big tool-calling model (Groq gpt-oss-120b → Gemini Flash fallback)
  - "fast":      several short JSON judgements at once (Gemini Flash → Groq fallback). Groq's free tier allows 8k
                 tokens a minute, less than one plan needs, so the parallel agents don't compete for it
  - "chat":      plan-page chat; CHAT_MODEL if set (falls back to the reasoner), else the reasoner itself
  - "extractor": small fine-tuned model for TripRequest/Insight JSON (HF Space → reasoner fallback)

Helpers:
  - complete()       → plain text
  - complete_json()  → a validated Pydantic object (JSON mode, one repair retry)
  - stream()         → async events: {"type": "token", "text"} … then {"type": "message", "message", "tool_calls"}
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from typing import Any, Literal, TypeVar

import litellm
from litellm import Router
from pydantic import BaseModel, ValidationError

from .config import Settings, get_settings

Role = Literal["reasoner", "fast", "chat", "extractor"]
CALL_TIMEOUT_S = 20
BUSY_WAIT_S = 3
BUSY = (litellm.RateLimitError, litellm.ServiceUnavailableError, litellm.InternalServerError)
M = TypeVar("M", bound=BaseModel)


class LLMUnavailable(RuntimeError):
    """No provider is configured, so AI features are switched off (the rule-based plan still works)."""


def build_router(settings: Settings | None = None) -> Router:
    s = settings or get_settings()
    models: list[dict[str, Any]] = []
    fallbacks: list[dict[str, list[str]]] = []

    def add(name: str, params: dict[str, Any]) -> None:
        models.append({"model_name": name, "litellm_params": {"drop_params": True, **params}})

    if s.groq_api_key:
        # Low effort: the same JSON in about two thirds of the time and tokens.
        effort = {"reasoning_effort": "low"} if "gpt-oss" in s.groq_model else {}
        add("reasoner", {"model": s.groq_model, "api_key": s.groq_api_key, **effort})
    if s.gemini_api_key:
        name = "reasoner" if not s.groq_api_key else "reasoner-fallback"
        add(name, {"model": s.gemini_model, "api_key": s.gemini_api_key})
        if name == "reasoner-fallback":
            fallbacks.append({"reasoner": ["reasoner-fallback"]})

    if not models:
        raise LLMUnavailable("No LLM configured: set GROQ_API_KEY and/or GEMINI_API_KEY in .env")
    reasoner = dict(models[0]["litellm_params"])
    add("fast", dict(models[-1]["litellm_params"]))  # Gemini when there is one, else the only provider
    if len(models) > 2:
        fallbacks.append({"fast": ["reasoner"]})

    if s.chat_model:
        key = s.groq_api_key if s.chat_model.startswith("groq/") else s.gemini_api_key
        add("chat", {"model": s.chat_model, "api_key": key})
        fallbacks.append({"chat": ["reasoner"]})
    else:
        add("chat", reasoner)
        if s.groq_api_key and s.gemini_api_key:
            fallbacks.append({"chat": ["reasoner-fallback"]})

    if s.extractor_base_url:
        add("extractor", {"model": s.extractor_model, "api_base": s.extractor_base_url, "api_key": "none"})
        fallbacks.append({"extractor": ["reasoner"]})
    else:
        # Until the fine-tuned model exists, the extractor role is served by the reasoner's provider.
        add("extractor", reasoner)
        if s.groq_api_key and s.gemini_api_key:
            fallbacks.append({"extractor": ["reasoner-fallback"]})

    # With two providers, a rate limit (Groq says "wait 16-49 s") goes straight to the other one; waiting it out
    # used to add most of a minute to a plan.
    both = bool(s.groq_api_key and s.gemini_api_key)
    return Router(model_list=models, fallbacks=fallbacks, num_retries=0 if both else 2, retry_after=2, timeout=CALL_TIMEOUT_S)


_router: Router | None = None


def router() -> Router:
    global _router
    if _router is None:
        _router = build_router()
    return _router


def available() -> bool:
    s = get_settings()
    return s.ai_enabled and bool(s.groq_api_key or s.gemini_api_key)


async def _call(**params: Any) -> Any:
    """One router call. The router already tried both providers without waiting; when both were busy at the same
    moment (a per-minute limit on one, a 503 on the other), a single short pause usually clears it."""
    try:
        return await router().acompletion(**params)
    except BUSY:
        await asyncio.sleep(BUSY_WAIT_S)
        return await router().acompletion(**params)


async def complete(role: Role, messages: list[dict[str, Any]], **kwargs: Any) -> str:
    resp = await _call(model=role, messages=messages, **kwargs)
    return resp.choices[0].message.content or ""


def parse_json(text: str) -> Any:
    """JSON from a model reply, tolerating ```json fences and prose around the object."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start:end + 1])
        raise


def without_nulls(data: Any) -> Any:
    """Models write null for "not said". Leave such fields out, so each gets its own empty value."""
    if isinstance(data, dict):
        return {k: without_nulls(v) for k, v in data.items() if v is not None}
    return [without_nulls(v) for v in data if v is not None] if isinstance(data, list) else data


def read_json(text: str, model: type[M]) -> M:
    """The model's answer as a `model`. An entry inside it that misses what it needs (a question with no text, a stop
    with no place) is dropped: one half-filled line must not lose the whole answer."""
    data = without_nulls(parse_json(text))
    try:
        return model.model_validate(data)
    except ValidationError as e:
        half = {x["loc"][:-1] for x in e.errors() if x["type"] == "missing" and len(x["loc"]) > 1}
        if not half or any(x["type"] != "missing" for x in e.errors()):
            raise
        for *path, last in sorted(half, key=lambda loc: [f"{k:09}" if isinstance(k, int) else k for k in loc], reverse=True):
            at = data  # last entries first, so the places of the others don't shift
            for k in path:
                at = at[k]
            del at[last]
        return model.model_validate(data)


async def complete_json(role: Role, messages: list[dict[str, Any]], model: type[M], **kwargs: Any) -> M:
    """Ask for JSON matching `model`; if it doesn't validate, show the model its error once and retry."""
    msgs = list(messages)
    last: Exception | None = None
    for _ in range(2):
        text = await complete(role, msgs, response_format={"type": "json_object"}, **kwargs)
        try:
            return read_json(text, model)
        except (json.JSONDecodeError, ValidationError) as e:
            last = e
            msgs = [*msgs, {"role": "assistant", "content": text},
                    {"role": "user", "content": f"That JSON was invalid: {str(e)[:800]}\nReply again with only the corrected JSON object."}]
    raise ValueError(f"LLM returned invalid JSON for {model.__name__}: {last}")


async def stream(role: Role, messages: list[dict[str, Any]], tools: list[dict] | None = None,
                 **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
    """Stream one assistant turn. Yields token events as they arrive, then one final "message" event
    carrying the full assistant message (OpenAI format) and any tool calls."""
    params: dict[str, Any] = {"model": role, "messages": messages, "stream": True, **kwargs}
    if tools:
        params["tools"] = tools
        params["tool_choice"] = "auto"
    chunks = []
    response = await _call(**params)
    async for chunk in response:
        chunks.append(chunk)
        delta = chunk.choices[0].delta if chunk.choices else None
        if delta is not None and delta.content:
            yield {"type": "token", "text": delta.content}
    full = litellm.stream_chunk_builder(chunks, messages=messages)
    msg = full.choices[0].message
    calls = [{"id": c.id, "type": "function", "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"}}
             for c in (msg.tool_calls or [])]
    message: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
    if calls:
        message["tool_calls"] = calls
    yield {"type": "message", "message": message, "tool_calls": calls}
