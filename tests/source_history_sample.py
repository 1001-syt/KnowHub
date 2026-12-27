"""Validated private answer for Playwright, never mounted as an API."""

import json
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta

from app.db.models import (
    Conversation,
    Job,
    Membership,
    Project,
    Question,
    Source,
    SourceReader,
    SourceRequest,
    SourceStage,
    User,
)
from app.jobs import answers, lifecycle, tools
from app.knowledge import project_diff, snapshots, source_release
from app.knowledge.citations import Registry
from app.knowledge.staging import Staging, stage_file


def seed(s, model):
    uid = s.query(User).filter_by(email="editor").one().id
    reader = s.query(User).filter_by(email="reader").one().id
    project = Project(name="源码回看", creator_id=uid)
    s.add(project)
    s.flush()
    pid = project.id
    source = Source(project_id=pid, name="回看样本", kind="directory")
    chat = Conversation(project_id=pid, user_id=uid, title="已校验的源码回答")
    s.add_all(
        [
            source,
            chat,
            Membership(project_id=pid, user_id=uid, role="owner"),
            Membership(project_id=pid, user_id=reader, role="member"),
        ]
    )
    s.flush()
    s.add(SourceReader(project_id=pid, source_id=source.id, user_id=reader))

    def publish(files):
        now = datetime.now(UTC).replace(tzinfo=None)
        with ExitStack() as cleanup:
            stage = SourceStage(
                id=Staging.key(),
                project_id=pid,
                source_id=source.id,
                user_id=uid,
                items=[
                    stage_file(Staging(), cleanup, p, data.encode()) for p, data in files.items()
                ],
                state="confirmed",
                created_at=now,
                expires_at=now + timedelta(hours=1),
            )
            project_diff.review(stage, source.comparison)
            s.add(stage)
            s.flush()
            rid = lifecycle.submit(s, pid, uid, "source", stage.id)
            s.add(
                SourceRequest(
                    id=rid,
                    stage_id=stage.id,
                    token=stage.review["token"],
                    decisions=dict.fromkeys(stage.review["missing"], "remove"),
                    state="pending",
                    created_at=now,
                )
            )
            aid = lifecycle.claim(s, rid)
            snapshots.prepare(s, rid)
            while snapshots.store_next(s, rid):
                pass
            lifecycle.complete(s, rid, aid, rid)
            source_release.release(s, source, stage)
            return rid

    files = {
        "中文.py": "def login():\n    return '" + ("原始长行" * 150) + "'\n",
        "move.py": "def move(): return '移动前'",
        "delete.py": "def drop(): return '删除前'",
    }
    rid = publish(files)
    jid = lifecycle.submit(s, pid, uid, "answer", "history", chat.id)
    s.add(Question(job_id=jid, model_id=model, text="查看三个文件的旧版"))
    lifecycle.claim(s, jid)
    job = s.get(Job, jid)
    reg = Registry(job)
    versions = snapshots.manifest(s, rid)
    refs = [
        reg.offer_source(s, rid, versions[p].id, 1, 2 if p == "中文.py" else 1)["id"] for p in files
    ]
    answers.publish(s, tools.scope(job), reg, json.dumps([{"text": "原文已校验", "refs": refs}]))
    publish({"中文.py": "def login(): return '新版'", "new.py": files["move.py"]})
