import pytest

from mcp_servers.common import http


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Each test gets an empty HTTP cache so mocked responses are never shadowed by real ones."""
    monkeypatch.setattr(http, "_cache", http.Cache(tmp_path / "cache.db"))
    monkeypatch.setattr(http, "MIN_INTERVAL", {})
