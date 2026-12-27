"""A source grant never delegates the connection owner's private credential."""

from types import SimpleNamespace

from app.db.models import Membership, Repository, RepositoryGrant, Source
from app.domain.access import memberships
from app.repositories import Provider, RemoteError
from sqlalchemy.util import await_only
from starlette.concurrency import run_in_threadpool


def probe(kind, row, uid, personal):
    try:
        Provider(kind, row).pin()
        if uid != row.owner_id and (row.encrypted or personal):
            reader = SimpleNamespace(**{**vars(row), "encrypted": personal or ""})
            Provider(kind, reader).pin()
        return "verified"
    except RemoteError as exc:
        return "unavailable" if str(exc) in ("unavailable", "limited") else "denied"
    except Exception:  # noqa: BLE001 - never authorize on a malformed response or invalid key
        return "denied"


def access(s, source, uid):
    row = s.get(Repository, source.id)
    if not row or row.status == "disconnected":
        return "denied"
    if not s.scalar(
        memberships(row.owner_id).where(
            Membership.project_id == source.project_id, Membership.role == "owner"
        )
    ):
        return "denied"
    grant = s.get(RepositoryGrant, (source.id, uid))
    args = (source.kind, row, uid, grant.encrypted if grant else None)
    if s.get_bind().dialect.is_async:
        return await_only(run_in_threadpool(probe, *args))
    return probe(*args)


def verified(s, pid, uid):
    from app.domain.sources import readable_sources

    query = readable_sources(pid, uid)
    remote = Source.kind.in_(("github", "gitlab"))
    allowed = [
        src.id for src in s.scalars(query.where(remote)) if access(s, src, uid) == "verified"
    ]
    return query.where(~remote | Source.id.in_(allowed))
