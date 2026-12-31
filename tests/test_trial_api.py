from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app import budget, trial_api as api


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("GUARD_DIR", str(tmp_path))
    budget.initialize()


def test_atomic_redeem_and_revocation(ledger):
    invite = api.issue("admin", api.Issue(site=budget.SITE))

    def enter(i):
        uid = str(i)
        try:
            api.redeem(uid, invite["code"])
            return uid
        except HTTPException as exc:
            assert exc.status_code == 400

    with ThreadPoolExecutor(max_workers=8) as pool:
        winners = list(filter(None, pool.map(enter, range(12))))
    assert len(winners) == 1
    uid = winners[0]
    with budget.transaction() as (db, _):
        assert db.execute("SELECT digest FROM tickets").fetchone()[0] is None
    with pytest.raises(HTTPException):
        api.redeem(uid, api.issue("admin", api.Issue(site=budget.SITE))["code"])
    t = budget.lookup(uid, "new")
    api.revoke("admin", invite["ticket"])
    with pytest.raises(budget.Unavailable):
        budget.reserve(t, 1)


def test_expiry_site_and_task_count(ledger):
    other = "lockoffer" if budget.SITE == "waypoint" else "waypoint"
    with pytest.raises(HTTPException):
        api.redeem("me", api.issue("owner", api.Issue(site=other))["code"])
    issued = api.issue("owner", api.Issue(site=budget.SITE))
    api.redeem("me", issued["code"])
    for i in range(5 if budget.SITE == "waypoint" else 3):
        charge = budget.reserve(budget.lookup("me", str(i)), 2)
        budget.settle(charge, 1)
    assert budget.lookup("me", "new") is None
    assert budget.lookup("me", "0")
    with budget.transaction() as (db, now):
        db.execute("UPDATE tickets SET expires=?", (now,))
    assert budget.lookup("me", "0") is None
    stale = api.issue("owner", api.Issue(site=budget.SITE))
    with budget.transaction() as (db, now):
        db.execute("UPDATE tickets SET expires=?", (now,))
    with pytest.raises(HTTPException):
        api.redeem("me", stale["code"])


def test_http_access_balance_and_audit(ledger, monkeypatch):
    owner, member = uuid4(), uuid4()
    monkeypatch.setattr(api, "get_settings", lambda: SimpleNamespace(model_owner_id=owner))
    current = SimpleNamespace(id=member)
    app = FastAPI()
    app.include_router(api.routes(lambda: current))
    with TestClient(app) as client:
        body = {"site": budget.SITE, "cents": 125}
        assert client.post("/trial/issue", json=body).status_code == 403
        current.id = owner
        response = client.post("/trial/issue", json=body)
        assert response.headers["cache-control"] == "no-store"
        issued = response.json()
        current.id = member
        result = client.post("/trial/redeem", json={"code": issued["code"]}).json()
        assert not result["owner"]
        assert result["balance"]["remaining"] == 1250000
        assert client.post("/trial/revoke", json={"ticket": issued["ticket"]}).status_code == 403
        assert issued["code"] not in str(client.get("/trial").json())
    with budget.transaction() as (db, _):
        assert issued["code"] not in "".join(db.iterdump())
