import httpx
from types import SimpleNamespace
from uuid import uuid4
from fastapi.testclient import TestClient

from app.api.v1 import maps
from app.api.dependencies import get_current_user
from app.config import settings
from app.main import app
from app.mcp_core.reliability import ResilientExecutor
from app.places.catalog import PlaceCatalog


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


def test_nearby_uses_local_catalog_when_external_tools_are_disabled(monkeypatch):
    catalog = PlaceCatalog()
    place = next(item for item in catalog.places("成都", "attractions") if item.latitude is not None and item.longitude is not None)
    monkeypatch.setattr(maps, "get_place_catalog", lambda: catalog)
    monkeypatch.setattr(settings, "enable_external_tools", False)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: SimpleNamespace(id=uuid4()))
    client = TestClient(app)

    response = client.get(
        "/api/v1/map/nearby",
        params={"lat": place.latitude, "lng": place.longitude, "keyword": "景点", "city": "成都", "radius": 1000},
    )

    assert response.status_code == 200
    places = response.json()
    assert places
    assert len(places) <= 8
    assert places[0]["name"] == place.name
    assert places[0]["distance_m"] == 0
    assert set(places[0]) == {"name", "address", "lat", "lng", "distance_m", "category"}


def test_nearby_queries_amap_and_caches_results(monkeypatch):
    monkeypatch.setattr(settings, "enable_external_tools", True)
    monkeypatch.setattr(settings, "amap_api_key", "nearby-test-key")
    monkeypatch.setattr(maps, "nearby_executor", ResilientExecutor(max_retries=0))
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: SimpleNamespace(id=uuid4()))
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={
            "status": "1",
            "pois": [{
                "name": "滨江餐厅",
                "address": "滨江大道 1 号",
                "location": "104.001,30.002",
                "distance": "250",
                "type": "餐饮服务",
            }],
        }, request=request)

    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(maps.httpx, "AsyncClient", lambda **kwargs: original_client(transport=transport, **kwargs))
    client = TestClient(app)
    params = {"lat": 30, "lng": 104, "keyword": "餐厅", "city": "成都", "radius": 1000}

    first = client.get("/api/v1/map/nearby", params=params)
    second = client.get("/api/v1/map/nearby", params=params)

    expected = [{
        "name": "滨江餐厅",
        "address": "滨江大道 1 号",
        "lat": 30.002,
        "lng": 104.001,
        "distance_m": 250,
        "category": "餐饮服务",
    }]
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json() == expected
    assert len(requests) == 1
    assert requests[0].url.path == "/v3/place/around"
    assert requests[0].url.params["key"] == "nearby-test-key"
    assert requests[0].url.params["location"] == "104.0,30.0"
