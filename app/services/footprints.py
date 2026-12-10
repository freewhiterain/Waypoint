"""Aggregate a user's confirmed itineraries and trip history by Chinese city."""

from __future__ import annotations

from datetime import date, datetime
import re
from statistics import mean
from typing import Any

from app.governance.postgres import PostgresItineraryRepository, PostgresTripHistoryRepository
from app.places.catalog import get_place_catalog

# Approximate city-center coordinates for common domestic destinations.
CITY_COORDINATES: dict[str, tuple[float, float]] = {
    "北京": (39.9042, 116.4074), "上海": (31.2304, 121.4737), "天津": (39.0842, 117.2010),
    "重庆": (29.5630, 106.5516), "香港": (22.3193, 114.1694), "澳门": (22.1987, 113.5439),
    "广州": (23.1291, 113.2644), "深圳": (22.5431, 114.0579), "珠海": (22.2710, 113.5767),
    "厦门": (24.4798, 118.0894), "福州": (26.0745, 119.2965), "泉州": (24.8741, 118.6757),
    "杭州": (30.2741, 120.1551), "苏州": (31.2989, 120.5853), "南京": (32.0603, 118.7969),
    "无锡": (31.4912, 120.3119), "宁波": (29.8683, 121.5440), "绍兴": (30.0303, 120.5802),
    "扬州": (32.3942, 119.4129), "黄山": (29.7147, 118.3376), "合肥": (31.8206, 117.2272),
    "青岛": (36.0671, 120.3826), "济南": (36.6512, 117.1201), "烟台": (37.4638, 121.4479),
    "郑州": (34.7466, 113.6254), "洛阳": (34.6197, 112.4540), "开封": (34.7972, 114.3076),
    "武汉": (30.5928, 114.3055), "长沙": (28.2282, 112.9388), "南昌": (28.6829, 115.8582),
    "西安": (34.3416, 108.9398), "成都": (30.5728, 104.0668), "绵阳": (31.4675, 104.6796),
    "贵阳": (26.6470, 106.6302), "昆明": (25.0389, 102.7183), "大理": (25.6065, 100.2676),
    "丽江": (26.8721, 100.2299), "拉萨": (29.6520, 91.1721), "西宁": (36.6171, 101.7782),
    "兰州": (36.0611, 103.8343), "银川": (38.4872, 106.2309), "乌鲁木齐": (43.8256, 87.6168),
    "哈尔滨": (45.8038, 126.5349), "长春": (43.8171, 125.3235), "沈阳": (41.8057, 123.4315),
    "大连": (38.9140, 121.6147), "呼和浩特": (40.8426, 111.7492), "太原": (37.8706, 112.5489),
    "石家庄": (38.0428, 114.5149), "海口": (20.0440, 110.1999), "三亚": (18.2528, 109.5119),
    "桂林": (25.2736, 110.2900), "南宁": (22.8170, 108.3665), "秦皇岛": (39.9354, 119.5996),
}


def _get(record: Any, key: str, default=None):
    return record.get(key, default) if isinstance(record, dict) else getattr(record, key, default)


def _city_names(destination: str) -> list[str]:
    parts = [part.strip() for part in re.split(r"\s*(?:→|->|、|,|，|/|和)\s*", destination) if part.strip()]
    names = []
    for part in parts:
        match = next((city for city in sorted(CITY_COORDINATES, key=len, reverse=True) if city in part), None)
        name = match or part.removesuffix("市").strip()
        if name and name not in names:
            names.append(name)
    return names


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _catalog_coordinates(city: str, catalog: Any | None) -> tuple[float, float] | None:
    if catalog is None:
        return None
    try:
        records = [record for category in ("attractions", "hotel", "food") for record in catalog.places(city, category)]
        points = [(record.latitude, record.longitude) for record in records
                  if record.latitude is not None and record.longitude is not None]
        return (round(mean(lat for lat, _ in points), 6), round(mean(lng for _, lng in points), 6)) if points else None
    except Exception:
        return None


def build_footprints(saved_itineraries: list[Any], trip_history: list[Any], *, catalog: Any | None = None) -> dict[str, Any]:
    """Pure aggregator used by the API and unit tests."""
    latest_saved: dict[str, Any] = {}
    saved_ids: set[str] = set()
    for item in saved_itineraries:
        saved_ids.add(str(_get(item, "id", "")))
        key = str(_get(item, "conversation_id") or _get(item, "id") or id(item))
        previous = latest_saved.get(key)
        current_date = _as_date(_get(item, "updated_at")) or _as_date(
            ((_get(item, "content", {}) or {}).get("requirement", {}) or {}).get("departure_date")
        )
        previous_date = _as_date(_get(previous, "updated_at")) if previous is not None else None
        if previous is None or (current_date and (not previous_date or current_date >= previous_date)):
            latest_saved[key] = item

    trips: list[tuple[str, date | None, list[str]]] = []
    for item in latest_saved.values():
        content = _get(item, "content", {}) or {}
        requirement = content.get("requirement", {}) if isinstance(content, dict) else {}
        destination = requirement.get("destination") or _get(item, "title", "")
        when = _as_date(requirement.get("departure_date"))
        title = str(_get(item, "title") or destination)
        trips.append((str(destination), when, [title]))
    for record in trip_history:
        source_id = str(_get(record, "source_itinerary_id", ""))
        if source_id in saved_ids:
            continue
        trips.append((str(_get(record, "destination", "")), _as_date(_get(record, "start_date")),
                      [str(_get(record, "destination", ""))]))

    cities: dict[str, dict[str, Any]] = {}
    for destination, trip_date, titles in trips:
        for name in _city_names(destination):
            row = cities.setdefault(name, {"name": name, "count": 0, "latest_date": None, "titles": []})
            row["count"] += 1
            if trip_date and (row["latest_date"] is None or trip_date > row["latest_date"]):
                row["latest_date"] = trip_date
            row["titles"] = list(dict.fromkeys([*row["titles"], *titles]))

    output = []
    for name, row in sorted(cities.items(), key=lambda pair: (-pair[1]["count"], pair[0])):
        coordinates = CITY_COORDINATES.get(name) or _catalog_coordinates(name, catalog)
        output.append({
            **row,
            "lat": coordinates[0] if coordinates else None,
            "lng": coordinates[1] if coordinates else None,
            "latest_date": row["latest_date"].isoformat() if row["latest_date"] else None,
        })
    return {"total_trips": len(trips), "total_cities": len(output), "cities": output}


async def get_user_footprints(user_id: str, *, itinerary_repository=None, history_repository=None) -> dict[str, Any]:
    saved_repo = itinerary_repository or PostgresItineraryRepository()
    history_repo = history_repository or PostgresTripHistoryRepository()
    saved = await saved_repo.list_by_user(user_id)
    history = await history_repo.list(user_id)
    try:
        catalog = get_place_catalog()
    except Exception:
        catalog = None
    return build_footprints(saved, history, catalog=catalog)
