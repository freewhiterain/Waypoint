"""Public map tile configuration and resilient route geometry."""

from typing import Literal

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.config import settings
from app.mcp_core.reliability import ExternalServiceError, ResilientExecutor


router = APIRouter(prefix="/map", tags=["地图"])
route_executor = ResilientExecutor(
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
        "key": settings.amap_api_key,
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
    if not settings.enable_external_tools or not settings.amap_api_key:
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
