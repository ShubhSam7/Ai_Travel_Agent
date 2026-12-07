"""One place to call LLMs. Agents ask for a *role*, not a provider.

Roles:
  - "reasoner":  big tool-calling model (Groq Llama 3.3 70B → Gemini Flash fallback)
  - "extractor": small fine-tuned model for TripRequest/Insight JSON (HF Space → reasoner fallback)
"""

from __future__ import annotations

from typing import Any, Literal

from litellm import Router

from .config import Settings, get_settings

Role = Literal["reasoner", "extractor"]


def build_router(settings: Settings | None = None) -> Router:
    s = settings or get_settings()
    models: list[dict[str, Any]] = []
    fallbacks: list[dict[str, list[str]]] = []

    if s.groq_api_key:
        models.append({"model_name": "reasoner", "litellm_params": {"model": s.groq_model, "api_key": s.groq_api_key}})
    if s.gemini_api_key:
        name = "reasoner" if not s.groq_api_key else "reasoner-fallback"
        models.append({"model_name": name, "litellm_params": {"model": s.gemini_model, "api_key": s.gemini_api_key}})
        if name == "reasoner-fallback":
            fallbacks.append({"reasoner": ["reasoner-fallback"]})

    if s.extractor_base_url:
        models.append({
            "model_name": "extractor",
            "litellm_params": {"model": s.extractor_model, "api_base": s.extractor_base_url, "api_key": "none"},
        })
        fallbacks.append({"extractor": ["reasoner"]})
    elif models:
        # Until the fine-tuned model exists, the extractor role is served by the reasoner's provider.
        first = models[0]["litellm_params"]
        models.append({"model_name": "extractor", "litellm_params": dict(first)})

    if not models:
        raise RuntimeError("No LLM configured: set GROQ_API_KEY and/or GEMINI_API_KEY in .env")

    return Router(model_list=models, fallbacks=fallbacks, num_retries=2, retry_after=2)


_router: Router | None = None


def router() -> Router:
    global _router
    if _router is None:
        _router = build_router()
    return _router


async def complete(role: Role, messages: list[dict[str, Any]], **kwargs: Any) -> str:
    resp = await router().acompletion(model=role, messages=messages, **kwargs)
    return resp.choices[0].message.content or ""
