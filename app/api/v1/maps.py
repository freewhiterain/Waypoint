"""Public map tile configuration and resilient route geometry."""

from typing import Literal

import httpx
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.dependencies import get_current_user
from app.config import settings
from app.mcp_core.reliability import ExternalServiceError, ResilientExecutor
from app.models.user import User
from app.places.catalog import PlaceCatalog, get_place_catalog, normalize_city, straight_line_km


router = APIRouter(prefix="/map", tags=["地图"])
route_executor = ResilientExecutor(
    timeout_seconds=settings.external_timeout_seconds,
    max_retries=settings.external_max_retries,
)
nearby_executor = ResilientExecutor(
    timeout_seconds=settings.external_timeout_seconds,
    max_retries=settings.external_max_retries,
)


class MapPoint(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class MapRouteRequest(BaseModel):
    points: list[MapPoint] = Field(min_length=2, max_length=15)
    mode: Literal["driving", "walking"] = "driving"


def _straight(points: list[MapPoint]) -> list[list[float]]:
    return [[point.lat, point.lng] for point in points]


def _decode_polyline(data: dict) -> list[list[float]]:
    paths = data.get("route", {}).get("paths") or []
    if not paths:
        raise ExternalServiceError("高德路线服务没有返回路线")
    decoded: list[list[float]] = []
    for step in paths[0].get("steps") or []:
        raw_polyline = step.get("polyline") or ""
        for pair in raw_polyline.split(";"):
            try:
                lng_text, lat_text = pair.split(",", 1)
                point = [float(lat_text), float(lng_text)]
            except (ValueError, TypeError):
                continue
            if not decoded or decoded[-1] != point:
                decoded.append(point)
    if len(decoded) < 2:
        raise ExternalServiceError("高德路线服务返回了无效路线")
    return decoded


async def _request_amap(points: list[MapPoint], mode: Literal["driving", "walking"]) -> list[list[float]]:
    coordinates = [f"{point.lng},{point.lat}" for point in points]
    params = {
        "key": settings.effective_amap_key,
        "origin": coordinates[0],
        "destination": coordinates[-1],
        "output": "JSON",
    }
    if len(coordinates) > 2:
        params["waypoints"] = "|".join(coordinates[1:-1])
    url = f"https://restapi.amap.com/v3/direction/{mode}"
    async with httpx.AsyncClient(timeout=settings.external_timeout_seconds, trust_env=False) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        data = response.json()
    if data.get("status") != "1":
        raise ExternalServiceError(f"高德路线服务失败：{data.get('info', '未知错误')}")
    return _decode_polyline(data)


@router.get("/tiles")
async def map_tiles():
    """Leaflet base map configuration; attribution is rendered as text by Leaflet."""
    from html import escape

    return {
        "url": settings.map_tile_url,
        "attribution": escape(settings.map_tile_attribution),
        "subdomains": [part.strip() for part in settings.map_tile_subdomains.split(",") if part.strip()],
    }


@router.post("/route")
async def map_route(data: MapRouteRequest):
    points = data.points
    straight = _straight(points)
    if not settings.enable_external_tools or not settings.effective_amap_key:
        return {"polyline": straight, "source": "straight"}

    cache_key = f"amap:route:{data.mode}:" + ";".join(f"{p.lat:.6f},{p.lng:.6f}" for p in points)
    try:
        polyline = await route_executor.execute(
            cache_key,
            lambda: _request_amap(points, data.mode),
            ttl_seconds=6 * 60 * 60,
        )
        return {"polyline": polyline, "source": "amap"}
    except Exception:
        # A route geometry is an enhancement; the map remains usable offline or on provider failures.
        return {"polyline": straight, "source": "straight"}


def _nearby_item(name: str, address: str, lat: float, lng: float, distance_m: int, category: str) -> dict:
    return {
        "name": name,
        "address": address,
        "lat": lat,
        "lng": lng,
        "distance_m": distance_m,
        "category": category,
    }


async def _request_amap_nearby(lat: float, lng: float, keyword: str, city: str, radius: int) -> list[dict]:
    params = {
        "key": settings.effective_amap_key,
        "location": f"{lng},{lat}",
        "keywords": keyword,
        "radius": radius,
        "offset": 8,
        "page": 1,
        "extensions": "all",
        "output": "JSON",
    }
    if city:
        params.update(city=city, citylimit="true")
    async with httpx.AsyncClient(timeout=settings.external_timeout_seconds, trust_env=False) as client:
        response = await client.get("https://restapi.amap.com/v3/place/around", params=params)
        response.raise_for_status()
        data = response.json()
    if data.get("status") != "1":
        raise ExternalServiceError(f"高德周边搜索失败：{data.get('info', '未知错误')}")
    items = []
    for poi in data.get("pois") or []:
        try:
            poi_lng, poi_lat = (float(value) for value in str(poi.get("location", "")).split(",", 1))
        except (TypeError, ValueError):
            continue
        distance = poi.get("distance")
        distance_m = int(float(distance)) if distance not in (None, "") else round(straight_line_km((lat, lng), (poi_lat, poi_lng)) * 1000)
        if distance_m > radius:
            continue
        items.append(_nearby_item(
            str(poi.get("name") or ""),
            str(poi.get("address") or ""),
            poi_lat,
            poi_lng,
            distance_m,
            str(poi.get("type") or ""),
        ))
    return sorted(items, key=lambda item: item["distance_m"])[:8]


def _catalog_nearby(catalog: PlaceCatalog, lat: float, lng: float, keyword: str, city: str, radius: int) -> list[dict]:
    query = keyword.strip().casefold()
    if not city or normalize_city(city) not in {normalize_city(item) for item in catalog.cities()}:
        return []
    category_aliases = {
        "餐厅": "food", "美食": "food", "餐饮": "food", "restaurant": "food",
        "景点": "attractions", "景区": "attractions", "attraction": "attractions",
        "住宿": "hotel", "酒店": "hotel", "hotel": "hotel",
    }
    wanted_category = category_aliases.get(query)
    items = []
    for category in ("attractions", "food", "hotel"):
        if wanted_category and category != wanted_category:
            continue
        for record in catalog.places(city, category):
            if record.latitude is None or record.longitude is None:
                continue
            text = f"{record.name} {record.type} {record.recommended_food}".casefold()
            if query and not wanted_category and query not in text:
                continue
            distance = round(straight_line_km((lat, lng), (record.latitude, record.longitude)) * 1000)
            if distance > radius:
                continue
            items.append((distance, record.rank, _nearby_item(
                record.name,
                city,
                record.latitude,
                record.longitude,
                distance,
                record.type or category,
            )))
    items.sort(key=lambda item: (item[0], item[1], item[2]["name"]))
    return [item[2] for item in items[:8]]


@router.get("/nearby")
async def map_nearby(
    lat: float = Query(ge=-90, le=90),
    lng: float = Query(ge=-180, le=180),
    keyword: str = Query(min_length=1, max_length=80),
    city: str = Query(default="", max_length=80),
    radius: int = Query(default=1000, ge=1, le=50000),
    _user: User = Depends(get_current_user),
):
    if settings.enable_external_tools and settings.effective_amap_key:
        cache_key = f"amap:nearby:{lat:.6f}:{lng:.6f}:{keyword.strip()}:{city.strip()}:{radius}"
        try:
            places = await nearby_executor.execute(
                cache_key,
                lambda: _request_amap_nearby(lat, lng, keyword.strip(), city.strip(), radius),
                ttl_seconds=6 * 60 * 60,
            )
            if places:
                return places[:8]
        except Exception:
            pass
    return _catalog_nearby(get_place_catalog(), lat, lng, keyword, city, radius)
