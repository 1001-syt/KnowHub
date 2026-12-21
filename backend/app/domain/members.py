from app.db.models import Membership, Project, User
from fastapi import HTTPException
from sqlalchemy import select


async def lock_project(s, pid):
    if not await s.get(Project, pid, with_for_update=True):
        raise HTTPException(404)


async def require_other_owner(s, pid, uid):
    # The project lock serializes changes to the effective set of owners.
    other = await s.scalar(
        select(Membership.user_id)
        .join(User)
        .where(
            Membership.project_id == pid,
            Membership.user_id != uid,
            Membership.role == "owner",
            User.is_active,
        )
    )
    if other is None:
        raise HTTPException(409)


async def check_disable(s, uid):
    ids = await s.scalars(
        select(Membership.project_id)
        .where(Membership.user_id == uid, Membership.role == "owner")
        .order_by(Membership.project_id)
    )
    for pid in ids:
        await lock_project(s, pid)
        await require_other_owner(s, pid, uid)
