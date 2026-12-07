from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLMs (free tiers)
    groq_api_key: str | None = None
    gemini_api_key: str | None = None
    groq_model: str = "groq/llama-3.3-70b-versatile"
    gemini_model: str = "gemini/gemini-2.5-flash"
    # Fine-tuned extractor served from a Hugging Face Space (OpenAI-compatible), added in phase 7
    extractor_base_url: str | None = None
    extractor_model: str = "openai/travel-extractor"

    # Data sources
    ors_api_key: str | None = None
    opentripmap_api_key: str | None = None
    reddit_client_id: str | None = None
    reddit_client_secret: str | None = None
    reddit_user_agent: str = "ai-travel-agent/0.1"
    youtube_api_key: str | None = None
    searxng_url: str = "http://localhost:8888"
    # ScrapeCreators (Instagram / X / Reddit comments). ~1 credit per call; results cached 30 days.
    scrapecreators_api_key: str | None = None
    social_min_credits: int = 10      # stop calling ScrapeCreators below this balance
    social_max_stops: int = 3         # social research for at most this many stops per trip

    database_url: str = "sqlite:///./data/app.db"
    cache_path: str = "./data/cache.db"


@lru_cache
def get_settings() -> Settings:
    return Settings()
