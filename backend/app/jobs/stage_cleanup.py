"""Reclaim only unreferenced project-stage keys. Never traverse the version tree."""

import logging
from datetime import UTC, datetime

from app.db.models import SourceRequest, SourceStage
from app.knowledge.staging import Staging
from sqlalchemy import and_, or_, select

FINISHED = ("succeeded", "failed", "cancelled", "candidate", "published", "unchanged")


def collect(s, stage_id=None):
    now = datetime.now(UTC).replace(tzinfo=None)
    query = (
        select(SourceStage)
        .outerjoin(SourceRequest)
        .where(
            SourceStage.state != "cleared",
            or_(
                and_(
                    SourceRequest.id.is_(None),
                    or_(
                        SourceStage.state == "cancelled",
                        and_(SourceStage.state == "preview", SourceStage.expires_at <= now),
                    ),
                ),
                SourceRequest.state.in_(FINISHED),
            ),
        )
    )
    if stage_id is not None:
        query = query.where(SourceStage.id == stage_id)
    count = 0
    for row in s.scalars(query.with_for_update(skip_locked=True)):
        # Deferred tasks and running workers retain ownership even past the preview deadline.
        request = s.scalar(select(SourceRequest).filter_by(stage_id=row.id).with_for_update())
        if request and request.state not in FINISHED:
            continue
        store = Staging()
        keep = False
        for item in row.items:
            if "key" not in item:
                continue
            try:
                path = store.staged(item["key"])
                # A published original may still share this inode via Storage.publish.
                if path.stat().st_nlink != 1 or not path.is_file():
                    keep = True
                    continue
                path.unlink()
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                logging.getLogger(__name__).warning("Project stage cleanup deferred %s", row.id)
                keep = True
        if not keep:
            row.state = "cleared"
            row.items = []
            row.review = None
            if not request or request.state not in ("published", "candidate"):
                row.records = None
            count += 1
    return count
