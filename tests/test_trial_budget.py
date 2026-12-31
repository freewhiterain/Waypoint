from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from app import budget


@pytest.fixture(autouse=True)
def ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("GUARD_DIR", str(tmp_path))
    budget.initialize()


def grant(site=budget.SITE):
    uid = uuid4().hex
    with budget.transaction() as (db, now):
        db.execute(
            "INSERT INTO tickets VALUES(?,?,NULL,?,?,0,3000000,5,?)",
            (uid, site, uid, now + 10000, now),
        )
    return budget.Trial(site, uid, "task", uid)


def test_no_automatic_reset_on_storage_failure():
    budget.path().unlink()
    with pytest.raises(budget.Unavailable):
        budget.lookup("x", "y")
    assert not budget.path().exists()


def test_two_sites_race_for_remaining_credit(monkeypatch):
    monkeypatch.setattr(budget, "MONTHLY", 500000)
    trials = [grant("waypoint"), grant("lockoffer")]

    def claim(i):
        try:
            return budget.reserve(trials[i % 2], 100000)
        except budget.Unavailable:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(bool(x) for x in pool.map(claim, range(16))) == 5
    budget.initialize()
    with budget.transaction() as (db, _):
        assert db.execute("SELECT SUM(amount) FROM charges").fetchone()[0] == 500000
        assert sorted(r[0] for r in db.execute("SELECT level FROM alerts")) == [50, 80, 100]


def test_task_user_and_site_caps_survive_settlement():
    for _ in range(3):
        trial = grant()
        for i in range(2):
            t = budget.lookup(trial.uid, str(i))
            charge = budget.reserve(t, 500000)
            budget.settle(charge, None)
            budget.settle(charge, 0)
            assert budget.lookup(trial.uid, str(i)) is None
        assert budget.lookup(trial.uid, "another") is None
    assert budget.lookup(grant().uid, "task") is None


def test_released_credit_and_lease():
    t = grant()
    other = budget.lookup(t.uid, "another")
    request = budget.reserve(t, 450000)
    with pytest.raises(budget.Unavailable):
        budget.reserve(other, 1)
    budget.settle(request, 50000)
    budget.settle(request, 0)
    with pytest.raises(budget.Unavailable):
        budget.reserve(t, 450001)
    budget.settle(budget.reserve(other, 450000), 450000)
    budget.reserve(t, 450000)


def test_parallel_limit_and_unexpected_overage():
    held = [budget.reserve(grant(), 10) for _ in range(3)]
    t = grant()
    with pytest.raises(budget.Unavailable):
        budget.reserve(t, 1)
    budget.settle(held[0], 11)
    assert budget.lookup(t.uid, t.task) is None


def test_dead_worker_still_charged():
    t = grant()
    budget.reserve(t, 10000)
    with budget.transaction() as (db, _):
        db.execute("UPDATE charges SET created=created-901")
    budget.reserve(budget.lookup(t.uid, "new"), 1)
    with budget.transaction() as (db, _):
        assert db.execute("SELECT SUM(amount) FROM charges").fetchone()[0] == 10001
