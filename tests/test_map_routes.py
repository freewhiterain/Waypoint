import httpx
from fastapi.testclient import TestClient

from app.api.v1 import maps
from app.config import settings
from app.main import app
from app.mcp_core.reliability import ResilientExecutor


def test_route_uses_amap_polyline_and_decodes_lng_lat(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(settings, "enable_external_tools", True)
    monkeypatch.setattr(settings, "amap_api_key", "test-key")
    monkeypatch.setattr(maps, "route_executor", ResilientExecutor(max_retries=0))
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "status": "1",
                "route": {
                    "paths": [
                        {"steps": [
                            {"polyline": "104.000,30.000;104.010,30.010"},
                            {"polyline": "104.010,30.010;104.020,30.020"},
                        ]}
                    ]
                },
            },
            request=request,
        )

    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(maps.httpx, "AsyncClient", lambda **kwargs: original_client(transport=transport, **kwargs))

    response = client.post(
        "/api/v1/map/route",
        json={
            "mode": "driving",
            "points": [
                {"lat": 30.0, "lng": 104.0},
                {"lat": 30.01, "lng": 104.01},
                {"lat": 30.02, "lng": 104.02},
            ],
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "polyline": [[30.0, 104.0], [30.01, 104.01], [30.02, 104.02]],
        "source": "amap",
    }
    assert requests[0].url.params["waypoints"] == "104.01,30.01"
    assert requests[0].url.params["key"] == "test-key"


def test_route_returns_straight_line_when_external_tools_are_disabled(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(settings, "enable_external_tools", False)
    monkeypatch.setattr(settings, "amap_api_key", "test-key")

    response = client.post(
        "/api/v1/map/route",
        json={"points": [{"lat": 30.0, "lng": 104.0}, {"lat": 30.1, "lng": 104.1}]},
    )

    assert response.status_code == 200
    assert response.json() == {"polyline": [[30.0, 104.0], [30.1, 104.1]], "source": "straight"}


def test_route_falls_back_when_amap_request_fails(monkeypatch):
    client = TestClient(app)
    monkeypatch.setattr(settings, "enable_external_tools", True)
    monkeypatch.setattr(settings, "amap_api_key", "test-key")
    monkeypatch.setattr(maps, "route_executor", ResilientExecutor(max_retries=0))

    def handler(request):
        return httpx.Response(503, request=request)

    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(maps.httpx, "AsyncClient", lambda **kwargs: original_client(transport=transport, **kwargs))

    response = client.post(
        "/api/v1/map/route",
        json={"mode": "walking", "points": [{"lat": 30.0, "lng": 104.0}, {"lat": 30.1, "lng": 104.1}]},
    )

    assert response.status_code == 200
    assert response.json() == {"polyline": [[30.0, 104.0], [30.1, 104.1]], "source": "straight"}
