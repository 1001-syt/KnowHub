import os
import secrets
import time
from hashlib import sha256

from app.db.models import LoginLimit
from fastapi import HTTPException, Request, Response
from fastapi_users.authentication import CookieTransport
from sqlalchemy import delete
from sqlalchemy.dialects.mysql import insert

TTL = 8 * 3600


def secure():
    return os.getenv("APP_ENV") == "production" or not (
        os.getenv("APP_ENV") in ("development", "test")
        and os.getenv("KH_ORIGIN", "").startswith(("http://127.0.0.1:", "http://localhost:"))
    )


def name(key):
    return ("__Host-" if secure() else "") + "kh_" + key


def transport():
    return CookieTransport(
        cookie_name=name("session"),
        cookie_secure=secure(),
        cookie_max_age=TTL,
        cookie_samesite="strict",
    )


def issue_csrf(request: Request, response: Response):
    value = request.cookies.get(name("csrf")) or secrets.token_urlsafe(32)
    response.set_cookie(name("csrf"), value, secure=secure(), httponly=True, samesite="strict")
    return {"csrf": value}


async def protect(request: Request):
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = os.getenv("KH_ORIGIN")
    token = request.cookies.get(name("csrf"))
    header = request.headers.get("x-csrf-token", "")
    if (
        not origin
        or request.headers.getlist("origin") != [origin]
        or not token
        or not secrets.compare_digest(header.encode(), token.encode())
    ):
        raise HTTPException(403)


async def reserve(s, account, ip):
    now = int(time.time())
    await s.execute(delete(LoginLimit).where(LoginLimit.until <= now))
    for key, limit in [("ip:" + ip, 60), ("account:" + account, 5)]:
        digest = sha256(key.encode()).hexdigest()
        stmt = insert(LoginLimit).values(key=digest, until=now + 60, attempts=1)
        await s.execute(stmt.on_duplicate_key_update(attempts=LoginLimit.attempts + 1))
        row = await s.get(LoginLimit, digest)
        if row.attempts > limit:
            raise HTTPException(429)
    await s.commit()
    return row
