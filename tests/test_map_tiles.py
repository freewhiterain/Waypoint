from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


def test_map_endpoint_exposes_only_public_tile_settings(monkeypatch):
    url = "https://{s}.example.org/{z}/{x}/{y}.png"
    monkeypatch.setattr(settings, "map_tile_url", url)
    monkeypatch.setattr(settings, "map_tile_attribution", "© A & B")
    monkeypatch.setattr(settings, "map_tile_subdomains", "a, b,c")
    response = TestClient(app).get("/api/v1/map/tiles")
    assert response.status_code == 200
    assert response.json() == {
        "url": url, "attribution": "© A &amp; B", "subdomains": ["a", "b", "c"],
    }
