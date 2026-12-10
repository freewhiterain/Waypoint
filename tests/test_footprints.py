from datetime import date, datetime, timezone
from types import SimpleNamespace

from app.services.footprints import build_footprints


def saved(identifier, version, updated, destination, title):
    return {
        "id": identifier,
        "conversation_id": "same-trip",
        "version": version,
        "updated_at": updated,
        "title": title,
        "content": {"requirement": {"destination": destination, "departure_date": "2026-10-01"}},
    }


def test_footprints_merge_saved_and_history_without_double_counting_versions():
    result = build_footprints(
        [
            saved("it-1", 1, datetime(2026, 1, 1, tzinfo=timezone.utc), "北京", "北京旧版"),
            saved("it-2", 2, datetime(2026, 2, 1, tzinfo=timezone.utc), "北京 → 上海", "京沪旅行"),
        ],
        [
            {"source_itinerary_id": "it-1", "destination": "北京", "start_date": date(2026, 10, 1)},
            {"source_itinerary_id": "history-only", "destination": "苏州", "start_date": date(2025, 5, 3)},
        ],
    )

    assert result["total_trips"] == 2
    assert result["total_cities"] == 3
    cities = {item["name"]: item for item in result["cities"]}
    assert cities["北京"]["count"] == 1
    assert cities["北京"]["titles"] == ["京沪旅行"]
    assert cities["上海"]["lat"] == 31.2304
    assert cities["苏州"]["latest_date"] == "2025-05-03"


def test_footprints_use_catalog_centroid_for_other_cities():
    class Catalog:
        def places(self, city, category):
            if city == "景德镇":
                return [SimpleNamespace(latitude=29.3, longitude=117.2), SimpleNamespace(latitude=29.5, longitude=117.4)]
            return []

    result = build_footprints(
        [],
        [{"source_itinerary_id": "h1", "destination": "景德镇市", "start_date": date(2024, 1, 2)}],
        catalog=Catalog(),
    )

    city = result["cities"][0]
    assert (city["lat"], city["lng"]) == (29.4, 117.3)
    assert result["total_trips"] == 1
