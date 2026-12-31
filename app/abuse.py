"""Registration admission and ingress controls. Never accept a client-supplied user ID."""

import hashlib
import hmac
import ipaddress
import os
import secrets
import smtplib
import sqlite3
import ssl
import time
from threading import BoundedSemaphore
from contextlib import closing, contextmanager
from email.message import EmailMessage
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from starlette.datastructures import Headers

from app.config import get_settings

APP = "waypoint"
router = APIRouter(prefix="/api/v1/guard")
MINUTE = 60
HOUR = 3600
DAY = 86400


def enabled():
    env = get_settings().app_env.lower()
    return env not in {"development", "dev", "test"} or os.getenv("GUARD_ENABLE") == "1"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def client_ip(scope):
    host = (scope.get("client") or ("unknown",))[0]
    try:
        peer = ipaddress.ip_address(host)
        trusted = os.getenv("GUARD_TRUSTED_PROXIES", "").split(",")
        for proxy in reversed(Headers(scope=scope).get("x-forwarded-for", "").split(",")):
            if not proxy.strip() or not any(
                peer in ipaddress.ip_network(net.strip()) for net in trusted if net.strip()
            ):
                break
            peer = ipaddress.ip_address(proxy.strip())
        return str(peer)
    except ValueError:
        return host


@contextmanager
def transaction():
    directory = Path(os.getenv("GUARD_DIR", ".guard"))
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(directory / f"{APP}-access.db", timeout=2)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS hits (k TEXT, t INTEGER)")
            db.execute("CREATE INDEX IF NOT EXISTS hits_by_key ON hits(k,t)")
            db.execute("CREATE INDEX IF NOT EXISTS hits_by_time ON hits(t)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS codes "
                "(k TEXT PRIMARY KEY, proof TEXT, expires INTEGER, tries INTEGER)"
            )
            now = int(time.time())
            db.execute("DELETE FROM hits WHERE t<=?", (now - DAY,))
            db.execute("DELETE FROM codes WHERE expires<=?", (now,))
            yield db, now
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(503, "验证服务暂不可用") from exc


def count(db, key, since):
    return db.execute(
        "SELECT COUNT(*) FROM hits WHERE k=? AND t>?", (digest(key), since)
    ).fetchone()[0]


def limit(*rules):
    with transaction() as (db, now):
        for key, period, maximum in rules:
            if count(db, key, now - period) >= maximum:
                raise HTTPException(429, "操作过于频繁，请稍后再试")
        for key in {item[0] for item in rules}:
            db.execute("INSERT INTO hits VALUES (?,?)", (digest(key), now))


def configured(*names):
    values = [os.getenv("GUARD_" + name, "").strip() for name in names]
    if not all(values):
        raise HTTPException(503, "安全验证尚未配置，请联系管理员")
    return values


@router.get("/policy")
def policy():
    return {"enabled": enabled(), "sitekey": os.getenv("GUARD_SITE_KEY", "")}


async def human(ip, token, action):
    if not token or len(token) > 2048:
        raise HTTPException(428, "请完成人机验证")
    secret, hostname = configured("TURNSTILE_SECRET", "HOSTNAME")
    try:
        async with httpx.AsyncClient(timeout=6, trust_env=False) as client:
            response = await client.post(
                "https://challenges.cloudflare.com/turnstile/v0/siteverify",
                data={"secret": secret, "remoteip": ip, "response": token},
            )
            response.raise_for_status()
            data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, "人机验证暂不可用") from exc
    if not isinstance(data, dict) or not (
        data.get("success") is True
        and data.get("hostname") == hostname
        and data.get("action") == action
    ):
        raise HTTPException(403, "人机验证失败")
    await run_in_threadpool(limit, ("challenge:" + token, 360, 1))


def send_email(email, code):
    host, username, password, sender = configured(
        "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM"
    )
    message = EmailMessage()
    message["From"] = sender
    message["To"] = email
    message["Subject"] = APP + " 注册验证"
    message.set_content(f"你的 {APP} 注册验证码为 {code}，5 分钟内有效。请勿转发。")
    try:
        with smtplib.SMTP_SSL(host, 465, timeout=8, context=ssl.create_default_context()) as mail:
            mail.login(username, password)
            mail.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        raise HTTPException(503, "暂时无法发送邮件") from exc


class Verification(BaseModel):
    email: EmailStr
    token: str = Field(min_length=1, max_length=2048)


def proof(email, code):
    (secret,) = configured("CODE_SECRET")
    return hmac.digest(secret.encode(), f"{APP}/{email}/{code}".encode(), "sha256").hex()


def issue(ip, email):
    limit(
        ("send:" + ip, HOUR, 6),
        ("send:" + email, MINUTE, 1),
        ("send:" + email, DAY, 5),
        ("send:total", HOUR, 50),
    )
    code = f"{secrets.randbelow(1000000):06d}"
    value = proof(email, code)
    send_email(email, code)
    with transaction() as (db, now):
        db.execute(
            "INSERT OR REPLACE INTO codes VALUES (?,?,?,5)", (digest(email), value, now + 300)
        )


@router.post("/code")
async def verification_code(request: Request, body: Verification):
    if not enabled():
        raise HTTPException(404)
    ip = client_ip(request.scope)
    await run_in_threadpool(limit, ("challenge-ip:" + ip, MINUTE, 10))
    await human(ip, body.token, "signup")
    await run_in_threadpool(issue, ip, body.email.lower())
    return {"sent": True}


def validate_code(email, code):
    key = digest(email)
    with transaction() as (db, _):
        row = db.execute("SELECT proof,tries FROM codes WHERE k=?", (key,)).fetchone()
        valid = bool(row and row[1] > 0 and hmac.compare_digest(row[0], proof(email, code)))
        if valid or (row and row[1] <= 1):
            db.execute("DELETE FROM codes WHERE k=?", (key,))
        elif row:
            db.execute("UPDATE codes SET tries=tries-1 WHERE k=?", (key,))
    if not valid:
        raise HTTPException(403, "验证码无效或已过期")


def signup(request: Request, email: str):
    if not enabled():
        return
    ip = client_ip(request.scope)
    limit(("signup-try:" + ip, MINUTE, 12))
    code = request.headers.get("x-email-code", "")
    if len(code) != 6 or not code.isascii() or not code.isdecimal():
        raise HTTPException(428, "请验证邮箱")
    validate_code(email.lower(), code)
    limit(("signup:" + ip, HOUR, 3), ("signup:" + ip, DAY, 5))


def login_attempt(ip, account):
    key = "fails:" + account.casefold()
    limit(("login:" + ip, MINUTE, 20), ("login:" + account.casefold(), HOUR, 50))
    with transaction() as (db, now):
        needs_check = count(db, key, now - 900) >= 5
        if not needs_check:
            db.execute("INSERT INTO hits VALUES (?,?)", (digest(key), now))
    return key, needs_check


async def login(request: Request, account: str):
    if not enabled():
        return
    ip = client_ip(request.scope)
    key, check = await run_in_threadpool(login_attempt, ip, account)
    if check:
        await human(ip, request.headers.get("x-human-token", ""), "login")
    request.state.login_key = key


def success(request: Request):
    key = getattr(request.state, "login_key", None)
    if key:
        with transaction() as (db, _):
            db.execute("DELETE FROM hits WHERE k=?", (digest(key),))


class Ingress:
    def __init__(self, app):
        self.app = app
        self.uploads = BoundedSemaphore(3)

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or not enabled()
            or scope["method"] not in {"POST", "PUT", "PATCH"}
        ):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        upload = "multipart/" in headers.get("content-type", "").lower()
        size = (15 if upload else 4) * 1024 * 1024
        try:
            if int(headers.get("content-length", "0")) > size:
                raise HTTPException(413, "请求体过大")
            limited = upload or "/import/" in scope["path"]
            if limited:
                ip = client_ip(scope)
                await run_in_threadpool(
                    limit, ("upload:" + ip, MINUTE, 5), ("upload:" + ip, DAY, 30)
                )
        except (HTTPException, ValueError) as exc:
            status = getattr(exc, "status_code", 400)
            return await JSONResponse({"detail": getattr(exc, "detail", "请求格式错误")}, status)(
                scope, receive, send
            )

        async def bounded():
            nonlocal size
            msg = await receive()
            size -= len(msg.get("body", b""))
            if size < 0:
                raise HTTPException(413, "请求体过大")
            return msg

        if not limited:
            return await self.app(scope, bounded, send)
        if not self.uploads.acquire(blocking=False):
            return await JSONResponse({"detail": "上传繁忙，请稍后重试"}, 429)(scope, receive, send)
        try:
            await self.app(scope, bounded, send)
        finally:
            self.uploads.release()
