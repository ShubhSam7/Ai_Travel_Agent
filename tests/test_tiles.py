"""Map tiles: proxied from Ola with the key kept server-side, cached on disk, bad requests refused."""

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from backend.app import main, tiles
from backend.app.config import get_settings

PNG = b"\x89PNG\r\n\x1a\nfake-tile"
OLA = "https://api.olamaps.io/tiles/v1/styles/default-dark-standard/13/5776/3739.png"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(tiles, "tile_dir", lambda: tmp_path / "tiles")
    monkeypatch.setattr(tiles, "_client", None)
    monkeypatch.setattr(get_settings(), "ola_maps_api_key", "sekret-ola-key")
    return TestClient(main.app)


@respx.mock
def test_tile_is_fetched_once_then_served_from_disk(client, tmp_path):
    ola = respx.get(OLA).mock(return_value=httpx.Response(200, content=PNG, headers={"content-type": "image/png"}))
    for _ in range(2):
        r = client.get("/api/map/tiles/default-dark-standard/13/5776/3739.png")
        assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"
        assert "max-age=604800" in r.headers["cache-control"]
    assert ola.call_count == 1
    assert ola.calls[0].request.url.params["api_key"] == "sekret-ola-key"
    assert (tmp_path / "tiles/default-dark-standard/13/5776/3739.png").read_bytes() == PNG


@respx.mock
def test_rate_limited_tile_returns_503_with_retry_after(client):
    respx.get(OLA).mock(return_value=httpx.Response(429, json={"message": "rate limited"},
                                                    headers={"x-ratelimit-reset": "36.2"}))
    r = client.get("/api/map/tiles/default-dark-standard/13/5776/3739.png")
    assert r.status_code == 503 and r.headers["retry-after"] == "36"
    assert "sekret" not in r.text


@pytest.mark.parametrize("path", ["satellite/13/1/1.png", "default-dark-standard/13/99999/1.png",
                                  "default-dark-standard/25/1/1.png"])
def test_bad_tiles_are_refused_without_calling_ola(client, path):
    with respx.mock(assert_all_called=False) as mock:
        assert client.get(f"/api/map/tiles/{path}").status_code == 404
        assert not mock.calls
