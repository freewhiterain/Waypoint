"""Authenticated trial tickets. Never persist plaintext invitation codes."""

import secrets
from contextlib import contextmanager
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app import abuse, budget, trial_transport
from app.config import get_settings

WEEK = 7 * 86400
Site = Literal["waypoint", "lockoffer"]


class Issue(BaseModel):
    site: Site
    cents: int = Field(default=300, ge=1, le=300, strict=True)


class Redeem(BaseModel):
    code: str = Field(min_length=16, max_length=80)


class Ticket(BaseModel):
    ticket: str = Field(pattern="^[a-f0-9]{32}$")


def owner(user):
    uid = get_settings().model_owner_id
    return uid is not None and uid == user.id


def require_owner(user):
    if not owner(user):
        raise HTTPException(403, "仅管理员可操作")
    return str(user.id)


@contextmanager
def ledger():
    try:
        with budget.transaction() as pair:
            yield pair
    except budget.Unavailable as exc:
        raise HTTPException(503, "体验服务暂不可用，基础功能不受影响") from exc


def event(db, now, uid, action, target):
    db.execute("INSERT INTO audit VALUES(?,?,?,?,?)", (now, budget.SITE, uid, action, target))


def issue(uid, body):
    code = secrets.token_urlsafe(24)
    key = uuid4().hex
    with ledger() as (db, now):
        db.execute(
            "INSERT INTO tickets VALUES(?,?,?,NULL,?,0,?,?,?)",
            (
                key,
                body.site,
                abuse.digest(code),
                now + WEEK,
                body.cents * 10000,
                5 if body.site == "waypoint" else 3,
                now,
            ),
        )
        event(db, now, uid, "issue", key)
    return {"code": code, "ticket": key, "expires": now + WEEK}


def redeem(uid, code):
    with ledger() as (db, now):
        if budget.active(db, now, budget.SITE, uid):
            raise HTTPException(409, "当前账号已有有效体验权限")
        ticket = db.execute(
            "UPDATE tickets SET uid=?,digest=NULL,expires=? WHERE site=? AND digest=? "
            "AND uid IS NULL AND revoked=0 AND expires>? RETURNING id",
            (uid, now + WEEK, budget.SITE, abuse.digest(code), now),
        ).fetchone()
        if not ticket:
            raise HTTPException(400, "邀请码无效、已被使用或已过期")
        event(db, now, uid, "redeem", ticket["id"])


def revoke(uid, key):
    with ledger() as (db, now):
        if not db.execute(
            "UPDATE tickets SET revoked=1,digest=NULL WHERE id=? AND revoked=0", (key,)
        ).rowcount:
            raise HTTPException(404, "未找到可撤销的邀请")
        event(db, now, uid, "revoke", key)
    return {"revoked": True}


def balance(user):
    uid = str(user.id)
    data = {"owner": owner(user), "site": budget.SITE, "enabled": False, "balance": None}
    with ledger() as (db, now):
        data["enabled"] = trial_transport.configured() and not budget.paused(db, budget.SITE)
        row = budget.active(db, now, budget.SITE, uid)
        if row:
            totals = budget.usage(db, now, budget.Trial(budget.SITE, uid, "", row["id"]))
            data["balance"] = {
                "expires": row["expires"],
                "total": row["credit"],
                "remaining": max(0, row["credit"] - totals["spent"]),
                "left": max(0, row["tasks"] - totals["used"]),
                "tasks": row["tasks"],
                "today": max(
                    0,
                    min(
                        budget.USER_DAILY - totals["personal"],
                        budget.SITE_DAILY - totals["daily"],
                        budget.MONTHLY - totals["monthly"],
                        row["credit"] - totals["spent"],
                    ),
                )
                if data["enabled"]
                else 0,
            }
    return data


class Control(BaseModel):
    site: Literal["waypoint", "lockoffer", "all"]
    paused: bool = Field(strict=True)


class Credit(Ticket):
    cents: int = Field(ge=1, le=300, strict=True)


def dashboard(page):
    with ledger() as (db, now):
        day, month = budget.periods(now)
        stats = db.execute(
            """SELECT site, SUM(amount) monthly, COUNT(*) calls,
            COALESCE(SUM(amount) FILTER(WHERE created>=?),0) daily,
            COUNT(*) FILTER(WHERE status='unknown' OR
                (status='held' AND created<=?)) uncertain,
            COUNT(*) FILTER(WHERE status='held' AND created>?) pending
            FROM charges WHERE created>=? GROUP BY site""",
            (day, now - 900, now - 900, month),
        ).fetchall()
        tickets = db.execute(
            """SELECT t.id,t.site,t.uid,t.credit,t.expires,t.revoked,
                COALESCE(SUM(c.amount),0) spent, COUNT(DISTINCT c.task) used,t.tasks
                FROM (SELECT * FROM tickets ORDER BY created DESC,id DESC LIMIT 11 OFFSET ?) t
                LEFT JOIN charges c ON c.ticket=t.id GROUP BY t.id
                ORDER BY t.created DESC,t.id DESC""",
            (page * 10,),
        ).fetchall()
        activities = db.execute(
            "SELECT created,site,action,target FROM audit ORDER BY rowid DESC LIMIT 10"
        ).fetchall()
        return {
            "stats": [dict(r) for r in stats],
            "monthly": budget.MONTHLY,
            "daily": budget.SITE_DAILY,
            "paused": [r[0] for r in db.execute("SELECT name FROM switches WHERE paused=1")],
            "level": db.execute(
                "SELECT COALESCE(MAX(level),0) FROM alerts WHERE period=?", (str(month),)
            ).fetchone()[0],
            "tickets": [dict(r) for r in tickets[:10]],
            "more": len(tickets) > 10,
            "recent": [dict(r) for r in activities],
        }


def switch(uid, body):
    with ledger() as (db, now):
        db.execute("INSERT OR REPLACE INTO switches VALUES(?,?)", (body.site, int(body.paused)))
        event(db, now, uid, "pause" if body.paused else "resume", body.site)
    return {"paused": body.paused}


def adjust(uid, body):
    amount = body.cents * 10000
    with ledger() as (db, now):
        spent = db.execute(
            "SELECT COALESCE(SUM(amount),0) FROM charges WHERE ticket=?", (body.ticket,)
        ).fetchone()[0]
        if amount < spent:
            raise HTTPException(409, "额度不能低于已使用和预留的金额")
        if not db.execute(
            "UPDATE tickets SET credit=? WHERE id=? AND revoked=0 AND expires>?",
            (amount, body.ticket, now),
        ).rowcount:
            raise HTTPException(404, "邀请已失效")
        event(db, now, uid, "credit", f"{body.ticket}/{body.cents}")
    return {"credit": amount}


def no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store"


def routes(current_user):
    identity = Depends(current_user)
    router = APIRouter(prefix="/trial", dependencies=[Depends(no_cache)])

    @router.get("")
    def status(user=identity):
        return balance(user)

    @router.post("/redeem")
    def claim(body: Redeem, user=identity):
        uid = str(user.id)
        abuse.limit(("redeem:" + uid, 60, 6))
        redeem(uid, body.code.strip())
        return balance(user)

    @router.post("/issue")
    def create(body: Issue, user=identity):
        return issue(require_owner(user), body)

    @router.post("/revoke")
    def remove(body: Ticket, user=identity):
        return revoke(require_owner(user), body.ticket)

    @router.get("/admin")
    def overview(user=identity, page: int = 0):
        require_owner(user)
        if not 0 <= page <= 100000:
            raise HTTPException(400, "无效页码")
        return dashboard(page)

    @router.post("/switch")
    def control(body: Control, user=identity):
        return switch(require_owner(user), body)

    @router.post("/credit")
    def update(body: Credit, user=identity):
        return adjust(require_owner(user), body)

    return router
