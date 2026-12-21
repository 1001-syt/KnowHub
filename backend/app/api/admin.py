from typing import Annotated

from app.api.auth import Ready, Session
from app.db.models import Audit, LoginToken, User
from app.domain.accounts import Credentials, Password, passwords
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

router = APIRouter(prefix="/api/admin")


async def administrator(user: Ready):
    if not user.is_superuser:
        raise HTTPException(403)
    return user


Admin = Annotated[User, Depends(administrator)]


@router.post("/users", status_code=201)
async def create_user(fields: Credentials, admin: Admin, s: Session):
    user = User(
        email=fields.account,
        hashed_password=await run_in_threadpool(passwords.hash, fields.password),
    )
    s.add(user)
    try:
        await s.flush()
    except IntegrityError as exc:
        if exc.orig.args[0] == 1062:
            raise HTTPException(409) from None
        raise
    s.add(Audit(actor_id=admin.id, target_id=user.id, action="user.create"))
    await s.commit()
    return {"id": user.id, "account": user.email}


class Reset(BaseModel):
    password: Password


async def target(s, user_id, admin):
    if user_id == admin.id:
        raise HTTPException(409)
    user = await s.get(User, user_id, with_for_update=True)
    if not user or not user.is_active:
        raise HTTPException(404)
    return user


async def revoke(s, admin, user, action):
    from app.db.models import Job
    from app.jobs.invalidate import invalidate

    await s.run_sync(invalidate, "access_changed", Job.user_id == user.id)
    await s.execute(delete(LoginToken).where(LoginToken.user_id == user.id))
    s.add(Audit(actor_id=admin.id, target_id=user.id, action=action))
    await s.commit()


@router.post("/users/{user_id}/reset", status_code=204)
async def reset(user_id: int, fields: Reset, admin: Admin, s: Session):
    user = await target(s, user_id, admin)
    same, _ = await run_in_threadpool(
        passwords.verify_and_update, fields.password, user.hashed_password
    )
    if same:
        raise HTTPException(409)
    user.hashed_password = await run_in_threadpool(passwords.hash, fields.password)
    user.must_change = True
    await revoke(s, admin, user, "user.reset")


@router.post("/users/{user_id}/disable", status_code=204)
async def disable(user_id: int, admin: Admin, s: Session):
    user = await target(s, user_id, admin)
    from app.domain.members import check_disable

    await check_disable(s, user_id)
    user.is_active = False
    await revoke(s, admin, user, "user.disable")


@router.get("/users")
async def accounts(admin: Admin, s: Session):
    rows = await s.execute(
        select(User.id, User.email, User.is_active, User.must_change).order_by(User.email)
    )
    return [
        {"id": i, "account": email, "active": enabled, "must_change": change}
        for i, email, enabled, change in rows
    ]


@router.get("/operations")
async def operations(admin: Admin, s: Session):
    from app.db.models import ImportBatch, ImportItem, Job, ModelConfiguration
    from app.jobs.failures import message

    events = await s.execute(
        select(Audit, User.email)
        .join(User, User.id == Audit.actor_id)
        .order_by(Audit.id.desc())
        .limit(100)
    )
    jobs = await s.execute(
        select(Job.id, Job.project_id, Job.kind, Job.created_at, Job.reason, Job.attempts)
        .where(Job.state == "failed")
        .order_by(Job.created_at.desc(), Job.id)
        .limit(50)
    )
    failures = [
        {
            "id": jid,
            "project": pid,
            "kind": kind,
            "time": created.isoformat() + "Z",
            "reason": message(reason),
            "attempts": attempts,
        }
        for jid, pid, kind, created, reason, attempts in jobs
    ]
    # A successful batch may contain failed items.
    items = await s.execute(
        select(ImportItem.id, ImportBatch.project_id, ImportBatch.uploaded_at, ImportItem.error)
        .join(ImportBatch)
        .where(ImportItem.state == "failed")
        .order_by(ImportItem.id.desc())
        .limit(50)
    )
    labels = {
        "parse": "文件解析失败",
        "index": "文件索引失败",
        "storage": "原件读取失败",
        "access": "负责人权限失效",
        "extension": "文件类型不支持",
        "encoding": "文件编码错误",
    }
    failures.extend(
        {
            "id": str(i),
            "project": p,
            "kind": "item",
            "time": stamp.isoformat() + "Z",
            "reason": labels.get(code, "文件处理失败"),
            "attempts": None,
        }
        for i, p, stamp, code in items
    )
    version = await s.scalar(
        select(ModelConfiguration.id).where(ModelConfiguration.active, ModelConfiguration.verified)
    )
    return {
        "model": version,
        "failures": failures,
        "events": [
            {
                "id": row.id,
                "actor": account,
                "project": row.project_id,
                "action": row.action,
                "target": row.target_id,
                "result": row.result,
                "time": row.created_at.isoformat() + "Z",
            }
            for row, account in events
        ],
    }
