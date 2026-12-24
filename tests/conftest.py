import pytest

from mcp_servers.common import http


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Each test gets an empty HTTP cache so mocked responses are never shadowed by real ones."""
    monkeypatch.setattr(http, "_cache", http.Cache(tmp_path / "cache.db"))
    monkeypatch.setattr(http, "MIN_INTERVAL", {})


@pytest.fixture(autouse=True)
def no_geoapify(monkeypatch):
    """Tests use mocked Overpass unless they opt in to Geoapify by setting a key."""
    from backend.app.config import get_settings

    monkeypatch.setattr(get_settings(), "geoapify_api_key", None)


@pytest.fixture(autouse=True)
def no_railradar(monkeypatch):
    """No live RailRadar calls from tests unless a test sets a key."""
    from backend.app.config import get_settings

    monkeypatch.setattr(get_settings(), "railradar_api_key", None)


@pytest.fixture(autouse=True)
def no_ola(monkeypatch):
    """Tests use mocked OSRM / Open-Meteo unless they set an Ola Maps key."""
    from backend.app.config import get_settings

    monkeypatch.setattr(get_settings(), "ola_maps_api_key", None)


@pytest.fixture(autouse=True)
def no_real_llm_or_mappls(monkeypatch):
    """No real LLM calls (the place normaliser would call Groq) and no Mappls unless a test opts in."""
    from backend.app.config import get_settings

    monkeypatch.setattr(get_settings(), "ai_enabled", False)
    monkeypatch.setattr(get_settings(), "mappls_api_key", None)


@pytest.fixture(autouse=True)
def no_real_llm_calls(monkeypatch):
    """Even when a test switches AI on, a model call that the test didn't stub fails fast instead of reaching Groq.
    (The agents treat that failure like an outage and keep their deterministic result.)"""
    from backend.app import llm

    class _Blocked:
        async def acompletion(self, *a, **k):
            raise RuntimeError("real LLM call blocked in tests")

    monkeypatch.setattr(llm, "router", lambda: _Blocked())


@pytest.fixture(autouse=True)
def no_elevation(monkeypatch):
    """No live elevation lookups; heights are whatever a test sets."""
    from mcp_servers.geo import logic

    async def skip(acts):
        return None

    monkeypatch.setattr(logic, "add_altitudes", skip)
