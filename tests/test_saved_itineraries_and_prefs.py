from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.api.v1 import planning
from app.main import app
from app.schemas.governance import PreferenceRecord


class FakeItineraryRepository:
    def __init__(self, records):
        self.records = records

    async def list_by_user(self, user_id):
        return sorted(
            [record for record in self.records if record["user_id"] == user_id],
            key=lambda record: record["updated_at"],
            reverse=True,
        )


class FakePreferenceRepository:
    def __init__(self, records):
        self.records = records

    async def list_by_user(self, user_id):
        return [record for record in self.records if record.user_id == user_id]

    async def delete(self, user_id, key):
        remaining = [record for record in self.records if not (record.user_id == user_id and record.key == key)]
        deleted = len(remaining) != len(self.records)
        self.records = remaining
        return deleted


def test_saved_itineraries_and_preferences_are_user_scoped(monkeypatch):
    owner, other = str(uuid4()), str(uuid4())
    actor = {"id": owner}
    now = datetime.now(timezone.utc)
    itineraries = [
        {"id": "old", "user_id": owner, "conversation_id": str(uuid4()), "version": 1, "title": "旧行程", "content": {"requirement": {"destination": "成都"}}, "updated_at": now.replace(year=now.year - 1)},
        {"id": "new", "user_id": owner, "conversation_id": str(uuid4()), "version": 2, "title": "北京", "content": {"requirement": {"destination": "北京"}}, "updated_at": now},
        {"id": "private", "user_id": other, "conversation_id": str(uuid4()), "version": 1, "title": "他人行程", "content": {}, "updated_at": now},
    ]
    preferences = [
        PreferenceRecord(user_id=owner, key="origin", value="杭州"),
        PreferenceRecord(user_id=owner, key="pace", value="轻松"),
        PreferenceRecord(user_id=other, key="diet", value="素食"),
    ]
    itinerary_repo = FakeItineraryRepository(itineraries)
    preference_repo = FakePreferenceRepository(preferences)
    monkeypatch.setattr(planning, "PostgresItineraryRepository", lambda: itinerary_repo)
    monkeypatch.setattr(planning, "PostgresPreferenceRepository", lambda: preference_repo)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: SimpleNamespace(id=actor["id"]))

    try:
        with TestClient(app) as client:
            saved = client.get("/api/v1/itineraries").json()["items"]
            prefs = client.get("/api/v1/preferences").json()["items"]

            assert [item["id"] for item in saved] == ["new", "old"]
            assert [item["key"] for item in prefs] == ["origin", "pace"]

            response = client.delete("/api/v1/preferences/origin")
            assert response.status_code == 200
            assert [record.key for record in preference_repo.records] == ["pace", "diet"]

            missing = client.delete("/api/v1/preferences/diet")
            assert missing.status_code == 404
            assert [record.key for record in preference_repo.records if record.user_id == other] == ["diet"]
    finally:
        app.dependency_overrides.clear()
