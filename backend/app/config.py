from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLMs (free tiers)
    groq_api_key: str | None = None
    gemini_api_key: str | None = None
    groq_model: str = "groq/openai/gpt-oss-120b"  # Groq retired its Llama 3.x chat models
    gemini_model: str = "gemini/gemini-3.5-flash-lite"
    # Optional cheaper model for plan-page chat, e.g. "groq/qwen/qwen3.8-27b" (falls back to the reasoner)
    chat_model: str | None = None
    ai_enabled: bool = True           # false → rule-based plans only, no AI summary/intake/chat
    # Fine-tuned extractor served from a Hugging Face Space (OpenAI-compatible), added in phase 7
    extractor_base_url: str | None = None
    extractor_model: str = "openai/travel-extractor"

    # Data sources
    ors_api_key: str | None = None
    railradar_api_key: str | None = None  # live check of shown trains (free: 500 calls/month)
    railradar_min_remaining: int = 20     # stop calling below this many calls left this month
    mappls_api_key: str | None = None    # Mappls (MapmyIndia) place search: primary Indian resolver when set
    ola_maps_api_key: str | None = None  # road routes + geocoding fallback (100,000 free calls/month per API)
    geoapify_api_key: str | None = None  # Places API for sights, stays, metro (3,000 free credits/day)
    opentripmap_api_key: str | None = None
    serpapi_api_key: str | None = None   # Google results for Reddit search (250 free/month); else DuckDuckGo
    youtube_api_key: str | None = None
    # A public page about this site, sent only to Wikipedia / Wikivoyage: their policy asks automated clients for a
    # contact, and they block cloud servers without one.
    wikimedia_contact: str | None = None
    searxng_url: str = "http://localhost:8888"
    # ScrapeCreators (Instagram / X / Reddit comments). ~1 credit per call; results cached 30 days.
    scrapecreators_api_key: str | None = None
    social_min_credits: int = 10      # stop calling ScrapeCreators below this balance
    social_max_stops: int = 3         # social research for at most this many stops per trip

    # Deploy: websites allowed to call this API from the browser, comma-separated
    # (e.g. "https://ai-travel-agent.vercel.app"). Localhost on any port is always allowed.
    cors_origins: str = ""
    # Optional pattern for more sites, e.g. Vercel preview links: r"https://ai-travel-agent-[\w-]+\.vercel\.app"
    cors_origin_regex: str | None = None
    app_db_path: str | None = None    # saved plans (default data/app.db); point at a persistent disk when deployed

    database_url: str = "sqlite:///./data/app.db"
    cache_path: str = "./data/cache.db"


@lru_cache
def get_settings() -> Settings:
    return Settings()
