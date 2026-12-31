"""Single-host trial ledger shared by both backends. All amounts are micro-yuan."""

import logging
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

SITE = "waypoint"
ZONE = timezone(timedelta(hours=8))
YUAN = 1_000_000
MONTHLY = 60 * YUAN
SITE_DAILY = 3 * YUAN
USER_DAILY = YUAN
PER_TASK = YUAN // 2
LOGGER = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets(
 id TEXT PRIMARY KEY, site TEXT NOT NULL, digest TEXT UNIQUE, uid TEXT,
 expires INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0,
 credit INTEGER NOT NULL, tasks INTEGER NOT NULL, created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS holder ON tickets(site,uid);
CREATE TABLE IF NOT EXISTS charges(
 id TEXT PRIMARY KEY, ticket TEXT NOT NULL, site TEXT NOT NULL, uid TEXT NOT NULL,
 task TEXT NOT NULL, amount INTEGER NOT NULL, ceiling INTEGER NOT NULL,
 created INTEGER NOT NULL, status TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS spending ON charges(created);
CREATE INDEX IF NOT EXISTS redeemed ON charges(ticket,task);
CREATE TABLE IF NOT EXISTS switches(name TEXT PRIMARY KEY, paused INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS alerts(period TEXT, level INTEGER, PRIMARY KEY(period,level));
CREATE TABLE IF NOT EXISTS audit(
 created INTEGER NOT NULL, site TEXT NOT NULL, actor TEXT NOT NULL,
 action TEXT NOT NULL, target TEXT NOT NULL
);
"""


class Unavailable(RuntimeError):
    """No public provider call may be made if the allocation failed."""


def path() -> Path:
    directory = os.environ.get("GUARD_DIR")
    if not directory or not Path(directory).is_absolute():
        raise Unavailable("请配置持久化额度目录")
    return Path(directory).resolve() / "trial-v1.db"


def initialize() -> None:
    # Explicit provisioning. A lost mount must not silently reset every cap.
    file = path()
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(file)) as db:
        db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + "\nCOMMIT;")


@contextmanager
def transaction() -> Iterator[tuple[sqlite3.Connection, int]]:
    try:
        with closing(sqlite3.connect(path().as_uri() + "?mode=rw", uri=True, timeout=2)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db, int(datetime.now(ZONE).timestamp())
    except (OSError, sqlite3.Error) as exc:
        raise Unavailable("体验额度服务暂不可用") from exc


@dataclass(frozen=True)
class Trial:
    site: str
    uid: str
    task: str
    ticket: str


def periods(now: int) -> tuple[int, int]:
    day = datetime.fromtimestamp(now, ZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(day.timestamp()), int(day.replace(day=1).timestamp())


def paused(db, site):
    return bool(
        db.execute(
            "SELECT 1 FROM switches WHERE paused=1 AND name IN ('all',?)", (site,)
        ).fetchone()
    )


def usage(db, now, trial):
    day, month = periods(now)
    row = db.execute(
        """SELECT COALESCE(SUM(amount),0) monthly,
                  COALESCE(SUM(amount) FILTER(WHERE site=? AND created>=?),0) daily,
                  COALESCE(SUM(amount) FILTER(WHERE site=? AND uid=? AND created>=?),0) personal
           FROM charges WHERE created>=?""",
        (trial.site, day, trial.site, trial.uid, day, month),
    ).fetchone()
    task = db.execute(
        """SELECT COALESCE(SUM(amount),0) spent, COUNT(DISTINCT task) used,
                  COALESCE(SUM(amount) FILTER(WHERE task=?),0) current,
                  COUNT(*) FILTER(WHERE task=?) existing
           FROM charges WHERE ticket=?""",
        (trial.task, trial.task, trial.ticket),
    ).fetchone()
    return {**row, **task}


def available(db, now, trial, ticket):
    totals = usage(db, now, trial)
    if paused(db, trial.site) or (not totals["existing"] and totals["used"] >= ticket["tasks"]):
        return 0
    return max(
        0,
        min(
            MONTHLY - totals["monthly"],
            SITE_DAILY - totals["daily"],
            USER_DAILY - totals["personal"],
            PER_TASK - totals["current"],
            ticket["credit"] - totals["spent"],
        ),
    )


def active(db, now, site, uid):
    return db.execute(
        "SELECT * FROM tickets WHERE site=? AND uid=? AND revoked=0 AND expires>? "
        "ORDER BY created DESC LIMIT 1",
        (site, uid, now),
    ).fetchone()


def lookup(uid: str, task: str) -> Trial | None:
    with transaction() as (db, now):
        ticket = active(db, now, SITE, uid)
        if ticket:
            trial = Trial(SITE, uid, task, ticket["id"])
            if available(db, now, trial, ticket):
                return trial
    return None


def check_slots(db, now, trial):
    # A crashed worker keeps its full charge. Only the concurrency lease expires.
    slots = db.execute(
        "SELECT DISTINCT site,uid,task FROM charges WHERE status='held' AND created>?", (now - 900,)
    ).fetchall()
    if any((s["site"], s["uid"], s["task"]) == (trial.site, trial.uid, trial.task) for s in slots):
        return
    if len(slots) >= 3 or any((s["site"], s["uid"]) == (trial.site, trial.uid) for s in slots):
        raise Unavailable("正在处理其他任务，请稍后再试")


def alert(db, now):
    _, month = periods(now)
    spent = db.execute("SELECT SUM(amount) FROM charges WHERE created>=?", (month,)).fetchone()[0]
    for threshold in (50, 80, 100):
        if (
            spent * 100 >= MONTHLY * threshold
            and db.execute(
                "INSERT OR IGNORE INTO alerts VALUES(?,?)", (str(month), threshold)
            ).rowcount
        ):
            LOGGER.warning("Trial budget reached %s%% including reservations", threshold)


def reserve(trial: Trial, maximum: int) -> str:
    if type(maximum) is not int or not 0 < maximum <= PER_TASK:
        raise Unavailable("单次调用超过预算")
    with transaction() as (db, now):
        ticket = active(db, now, trial.site, trial.uid)
        if not ticket or ticket["id"] != trial.ticket:
            raise Unavailable("体验权限已失效")
        if maximum > available(db, now, trial, ticket):
            raise Unavailable("体验额度不足或已暂停")
        check_slots(db, now, trial)
        charge = uuid4().hex
        db.execute(
            "INSERT INTO charges VALUES(?,?,?,?,?,?,?,?,'held')",
            (charge, trial.ticket, trial.site, trial.uid, trial.task, maximum, maximum, now),
        )
        alert(db, now)
        return charge


def settle(charge: str, amount: int | None) -> None:
    with transaction() as (db, now):
        row = db.execute("SELECT * FROM charges WHERE id=? AND status='held'", (charge,)).fetchone()
        if row is None:
            return
        known = type(amount) is int and amount >= 0
        if known and amount > row["ceiling"]:
            db.execute("INSERT OR REPLACE INTO switches VALUES('all',1)")
            LOGGER.error("Trial pricing ceiling breached. Public inference paused.")
        db.execute(
            "UPDATE charges SET amount=?,status=? WHERE id=?",
            (amount if known else row["ceiling"], "final" if known else "unknown", charge),
        )


if __name__ == "__main__":
    initialize()
