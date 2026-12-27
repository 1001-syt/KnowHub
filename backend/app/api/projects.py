from app.api.admin import Admin
from app.api.auth import Ready, Session
from app.db.models import Audit, Membership, Project, User
from app.domain.access import require_owner
from app.domain.members import lock_project, require_other_owner
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

router = APIRouter(prefix="/api")


class Metadata(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=1000)


class NewProject(Metadata):
    owner_id: int = Field(gt=0)


async def active(s, uid):
    user = await s.get(User, uid, with_for_update=True, populate_existing=True)
    if not user or not user.is_active:
        raise HTTPException(404)
    return user


@router.post("/admin/projects", status_code=201)
async def create_project(fields: NewProject, admin: Admin, s: Session):
    await active(s, fields.owner_id)
    project = Project(name=fields.name, description=fields.description, creator_id=admin.id)
    s.add(project)
    await s.flush()
    s.add(Membership(project_id=project.id, user_id=fields.owner_id, role="owner"))
    s.add(
        Audit(
            actor_id=admin.id,
            project_id=project.id,
            target_id=fields.owner_id,
            action="project.create",
        )
    )
    await s.commit()
    return {"id": project.id}


@router.get("/projects/{pid}/members")
async def members(pid: int, user: Ready, s: Session):
    await require_owner(s, pid, user.id)
    rows = await s.execute(
        select(User.id, User.email, User.is_active, Membership.role)
        .join(Membership)
        .where(Membership.project_id == pid)
    )
    return [
        {"id": i, "account": email, "active": enabled, "role": role}
        for i, email, enabled, role in rows
    ]


@router.api_route("/projects/{pid}/members/{uid}", methods=["PUT", "DELETE"], status_code=204)
async def edit_member(request: Request, pid: int, uid: int, user: Ready, s: Session):
    await require_owner(s, pid, user.id)
    adding = request.method == "PUT"
    if adding:
        await active(s, uid)
    await lock_project(s, pid)
    await require_owner(s, pid, user.id)
    row = await s.get(Membership, (pid, uid))
    if adding and row or not adding and (not row or row.role != "member"):
        raise HTTPException(409)
    if adding:
        s.add(Membership(project_id=pid, user_id=uid, role="member"))
    else:
        from app.db.models import Job
        from app.jobs.invalidate import invalidate

        await s.run_sync(invalidate, "access_changed", Job.user_id == uid, Job.project_id == pid)
        await s.delete(row)
    s.add(
        Audit(
            actor_id=user.id,
            project_id=pid,
            target_id=uid,
            action="member.add" if adding else "member.remove",
        )
    )
    await s.commit()


@router.api_route("/admin/projects/{pid}/owners/{uid}", methods=["PUT", "DELETE"], status_code=204)
async def edit_owner(request: Request, pid: int, uid: int, admin: Admin, s: Session):
    adding = request.method == "PUT"
    target = await s.get(User, uid, with_for_update=True)
    if not target or (adding and not target.is_active):
        raise HTTPException(404)
    await lock_project(s, pid)
    row = await s.get(Membership, (pid, uid))
    if adding:
        if row:
            row.role = "owner"
        else:
            s.add(Membership(project_id=pid, user_id=uid, role="owner"))
    else:
        if not row or row.role != "owner":
            raise HTTPException(404)
        await require_other_owner(s, pid, uid)
        from app.db.models import Job
        from app.jobs.invalidate import invalidate

        await s.run_sync(invalidate, "access_changed", Job.user_id == uid, Job.project_id == pid)
        await s.delete(row)
    s.add(
        Audit(
            actor_id=admin.id,
            project_id=pid,
            target_id=uid,
            action="owner.assign" if adding else "owner.remove",
        )
    )
    await s.commit()


@router.get("/projects")
async def my_projects(user: Ready, s: Session):
    from app.domain.access import memberships
    from app.knowledge.source_query import availability

    query = (
        memberships(user.id)
        .join(Project, Project.id == Membership.project_id)
        .with_only_columns(
            Project.id,
            Project.name,
            Project.description,
            Membership.role,
            Project.revision,
        )
        .order_by(Project.id)
    )
    return [
        {
            "id": pid,
            "name": name,
            "description": description,
            "role": role,
            "status": "ready"
            if await availability(s, pid, user.id, revision) != "empty"
            else "no_documents",
        }
        for pid, name, description, role, revision in await s.execute(query)
    ]


@router.get("/admin/projects")
async def catalog(admin: Admin, s: Session):
    projects = (
        await s.execute(
            select(Project.id, Project.name, Project.description).order_by(Project.id.desc())
        )
    ).all()
    owners = {}
    for pid, uid in await s.execute(
        select(Membership.project_id, Membership.user_id).where(Membership.role == "owner")
    ):
        owners.setdefault(pid, []).append(uid)
    return [
        {"id": i, "name": n, "description": d, "owners": owners.get(i, [])} for i, n, d in projects
    ]


@router.patch("/admin/projects/{pid}", status_code=204)
async def update(pid: int, fields: Metadata, admin: Admin, s: Session):
    project = await s.get(Project, pid, with_for_update=True)
    if not project:
        raise HTTPException(404)
    project.name = fields.name
    project.description = fields.description
    s.add(Audit(actor_id=admin.id, project_id=pid, target_id=pid, action="project.update"))
    await s.commit()


@router.get("/projects/{pid}/candidates")
async def candidates(pid: int, user: Ready, s: Session):
    await require_owner(s, pid, user.id)
    joined = select(Membership.user_id).where(Membership.project_id == pid)
    rows = await s.execute(
        select(User.id, User.email)
        .where(User.is_active, User.id.not_in(joined))
        .order_by(User.email)
    )
    return [{"id": i, "account": email} for i, email in rows]
