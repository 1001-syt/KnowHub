"""Resume a confirmed project import one durable file at a time."""

from app.db.models import Membership, Project, Source, SourceRequest, SourceStage
from app.domain.access import memberships
from app.jobs import lifecycle
from app.jobs.failures import Failure
from app.knowledge.project_diff import fingerprint
from app.knowledge.snapshots import prepare, store_next


def check(s, job, aid):
    lifecycle.current(s, job.id, aid)
    s.get(Project, job.project_id, with_for_update=True)
    owner = s.scalar(
        memberships(job.user_id)
        .where(Membership.project_id == job.project_id, Membership.role == "owner")
        .with_for_update(read=True)
    )
    stage = s.get(SourceStage, job.request_key)
    if not owner or not stage or (stage.project_id, stage.user_id) != (job.project_id, job.user_id):
        raise Failure("access_changed")
    source = s.get(Source, stage.source_id, with_for_update=True)
    request = s.get(SourceRequest, job.id, with_for_update=True)
    if stage.remote:
        from app.db.models import Repository

        row = s.get(Repository, stage.source_id)
        if not row or row.stage != stage.id or row.status != "importing":
            raise Failure("access_changed")
    if not source.enabled or source.project_id != job.project_id:
        raise Failure("access_changed")
    if (
        not request
        or request.stage_id != stage.id
        or stage.state != "confirmed"
        or not stage.review
        or request.token != stage.review["token"]
        or stage.review["base"] != fingerprint(source.comparison)
    ):
        raise Failure("invalid_snapshot")


def process(job, aid, factory=None):
    from app.jobs.worker import PUBLISHED, sessions

    factory = factory or sessions()
    try:
        with factory.begin() as s:
            check(s, job, aid)
            prepare(s, job.id)
        while True:
            with factory.begin() as s:
                check(s, job, aid)
                if not store_next(s, job.id):
                    # Approved mirrors publish atomically. Local candidates wait for review.
                    lifecycle.complete(s, job.id, aid, job.id)
                    from app.jobs.repository_sync import published

                    published(s, job)
                    return PUBLISHED
    except (ValueError, FileNotFoundError) as exc:
        raise Failure("invalid_snapshot") from exc
