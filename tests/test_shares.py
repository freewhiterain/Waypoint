import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.main import app
from app.models.base import get_db
from app.models.governance import TripShare


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _ShareSession:
    def __init__(self):
        self.rows: list[TripShare] = []

    async def execute(self, statement):
        model = statement.column_descriptions[0]["entity"]
        assert model is TripShare
        matches = self.rows
        for condition in statement._where_criteria:
            field_name = condition.left.name
            expected = condition.right.value
            matches = [row for row in matches if getattr(row, field_name) == expected]
        return _Result(matches[0] if matches else None)

    def add(self, row):
        self.rows.append(row)

    async def refresh(self, _row):
        return None

    async def commit(self):
        return None

    async def delete(self, row):
        self.rows.remove(row)


@pytest.fixture
def share_client():
    db = _ShareSession()
    actor = {"user": SimpleNamespace(id=uuid.uuid4())}

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: actor["user"]
    try:
        yield TestClient(app), db, actor
    finally:
        app.dependency_overrides.clear()


def sample_plan():
    return {
        "requirement": {"destination": "成都", "departure_date": "2026-08-01", "days": 1},
        "itinerary": [],
        "worker_results": [],
        "evidence": [],
        "warnings": [],
        "status": "draft",
        "private_field": "discarded by plan validation",
    }


def test_create_share_and_allow_anonymous_public_read(share_client):
    client, _db, _actor = share_client

    created = client.post(
        "/api/v1/shares",
        json={"title": "成都行程", "plan": sample_plan(), "conversation_id": "conversation-1"},
    )

    assert created.status_code == 201
    payload = created.json()
    assert 24 <= len(payload["token"]) <= 48
    assert payload["share_url"] == f"/ui/?share={payload['token']}"
    assert payload["created_at"]

    public = client.get(f"/api/v1/shares/{payload['token']}")
    assert public.status_code == 200
    assert public.json()["title"] == "成都行程"
    assert public.json()["plan"]["requirement"]["destination"] == "成都"
    assert "private_field" not in public.json()["plan"]


def test_owner_can_delete_share(share_client):
    client, _db, _actor = share_client
    token = client.post("/api/v1/shares", json={"title": "计划", "plan": sample_plan()}).json()["token"]

    deleted = client.delete(f"/api/v1/shares/{token}")

    assert deleted.status_code == 200
    assert client.get(f"/api/v1/shares/{token}").status_code == 404


def test_non_owner_cannot_delete_share(share_client):
    client, _db, actor = share_client
    token = client.post("/api/v1/shares", json={"title": "计划", "plan": sample_plan()}).json()["token"]
    actor["user"] = SimpleNamespace(id=uuid.uuid4())

    response = client.delete(f"/api/v1/shares/{token}")

    assert response.status_code == 404
    assert client.get(f"/api/v1/shares/{token}").status_code == 200


def test_missing_share_token_returns_404(share_client):
    client, _db, _actor = share_client

    response = client.get("/api/v1/shares/missing-token")

    assert response.status_code == 404
