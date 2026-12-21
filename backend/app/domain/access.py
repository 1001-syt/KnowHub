from app.db.models import Membership, User
from fastapi import HTTPException
from sqlalchemy import select


def memberships(uid):
    return (
        select(Membership)
        .join(User)
        .where(
            Membership.user_id == uid,
            User.is_active,
            ~User.must_change,
            Membership.role.in_(("owner", "member")),
        )
    )


async def authorize(s, pid, uid, action, conversation_owner=None):
    role = await s.scalar(
        memberships(uid).with_only_columns(Membership.role).where(Membership.project_id == pid)
    )
    if role and (
        action == "content"
        or (action == "manage" and role == "owner")
        or (action == "private" and conversation_owner == uid)
    ):
        return role
    raise HTTPException(403)


async def require_owner(s, pid, uid):
    return await authorize(s, pid, uid, "manage")
