"""Versioned, administrator-only model settings. Never return an ORM object."""

import os

from app.api.admin import Admin
from app.api.auth import Session
from app.db.models import Audit, ModelConfiguration
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select

router = APIRouter(prefix="/api/admin/models")


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(pattern=r"^[a-z0-9_-]{1,48}$")
    address: str = Field(
        pattern=r"^https://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._/-]*)?$", max_length=256
    )
    model: str = Field(pattern=r"^[a-zA-Z0-9._/-]{1,128}$")
    key: SecretStr = Field(min_length=1, max_length=512)


def problem(code, status=503):
    return JSONResponse(status_code=status, content={"error": {"code": code}})


def cipher():
    return Fernet(os.environ.get("KH_MODEL_MASTER_KEY", "").encode())


def decrypt(row):
    value = cipher().decrypt(row.encrypted_key.encode()).decode()
    prefix = f"{row.id}:"
    if not value.startswith(prefix):
        raise InvalidToken
    return value[len(prefix) :]


def masked(row):
    return {
        "version": row.id,
        "provider": row.provider,
        "address": row.address,
        "model": row.model,
        "key": "********",
        "verified": row.verified,
        "enabled": bool(row.active),
    }


@router.get("")
async def configurations(admin: Admin, s: Session):
    rows = await s.scalars(select(ModelConfiguration).order_by(ModelConfiguration.id.desc()))
    return [masked(row) for row in rows]


@router.post("", status_code=201)
async def save(settings: Settings, admin: Admin, s: Session):
    raw = settings.key.get_secret_value()
    if not raw.isascii() or not raw.isprintable() or any(c.isspace() for c in raw):
        return problem("invalid_key", 422)
    try:
        box = cipher()
    except ValueError:
        return problem("master_key_unavailable")
    row = ModelConfiguration(
        **settings.model_dump(exclude={"key"}), created_by=admin.id, encrypted_key=""
    )
    s.add(row)
    await s.flush()
    row.encrypted_key = box.encrypt(f"{row.id}:{raw}".encode()).decode()
    s.add(Audit(actor_id=admin.id, target_id=row.id, action="model.create"))
    await s.commit()
    return masked(row)


@router.post("/{version}/test")
async def test_connection(version: int, admin: Admin, s: Session):
    from app.internal import check_model
    from starlette.concurrency import run_in_threadpool

    row = await s.get(ModelConfiguration, version)
    if not row:
        return problem("not_found", 404)
    if row.address != "https://api.deepseek.com":
        return problem("address", 422)
    if row.provider != "deepseek" or row.model != "deepseek-flash":
        return problem("model", 422)
    try:
        raw = decrypt(row)
    except (ValueError, InvalidToken):
        return problem("master_key_unavailable")
    settings = {"provider": row.provider, "address": row.address, "model": row.model, "key": raw}
    uid = admin.id
    await s.commit()  # Release the pool connection during remote I/O.
    outcome = await run_in_threadpool(check_model, uid, settings)
    row = await s.get(ModelConfiguration, version, with_for_update=True, populate_existing=True)
    row.verified = outcome == "ok"
    if not row.verified:
        row.active = None
    s.add(Audit(actor_id=uid, target_id=version, action="model.test", result=outcome))
    await s.commit()
    if not row.verified:
        return problem(outcome, 502 if outcome in ("auth", "tool", "stream", "transport") else 503)
    return masked(row)


@router.post("/{version}/enable")
async def enable(version: int, admin: Admin, s: Session):
    from sqlalchemy import update

    # Lock versions in stable order for concurrent administrator switches.
    rows = await s.scalars(
        select(ModelConfiguration).order_by(ModelConfiguration.id).with_for_update()
    )
    row = next((r for r in rows if r.id == version), None)
    if not row:
        return problem("not_found", 404)
    if not row.verified:
        return problem("verification_required", 409)
    try:
        decrypt(row)
    except (ValueError, InvalidToken):
        return problem("master_key_unavailable")
    await s.execute(
        update(ModelConfiguration)
        .where(ModelConfiguration.active.is_(True), ModelConfiguration.id != version)
        .values(active=None)
    )
    row.active = True
    s.add(Audit(actor_id=admin.id, target_id=version, action="model.enable"))
    await s.commit()
    return masked(row)
