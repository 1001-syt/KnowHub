"""Check an offline source backup on two successive, disposable MySQL instances."""

import os
import secrets
import subprocess
import sys
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta

from app.db.connection import database_url
from app.db.models import FileVersion, Job, Project, Source, SourceRequest, SourceStage, User
from app.jobs.lifecycle import submit
from app.knowledge.project_diff import review
from app.knowledge.snapshots import manifest, prepare, store_next
from app.knowledge.source_cache import bound
from app.knowledge.source_versions import read_version
from app.knowledge.staging import Staging, stage_file
from cryptography.fernet import Fernet
from drill import blank
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from deploy.snapshot import KEYS, restore, save


def test_backup_source(tmp_path, monkeypatch):
    assert os.getenv("APP_ENV") == os.getenv("KNOWHUB_INTEGRATION") == "test"
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    for name in KEYS:
        monkeypatch.setenv(name, secrets.token_hex(32))
    root, dest, target = tmp_path / "original", tmp_path / "bundle", tmp_path / "restored"
    monkeypatch.setenv("KH_DOCUMENT_ROOT", str(root))
    key = Fernet.generate_key()
    command = [sys.executable, "-m", "alembic"]
    with blank(old, monkeypatch):
        subprocess.run([*command, "upgrade", "head"], check=True)
        engine = create_engine(database_url(True))
        try:
            with Session(engine) as s, s.begin(), ExitStack() as cleanup:
                s.add(User(id=1, email="backup", hashed_password="unused"))
                s.flush()
                s.add(Project(id=1, name="test", creator_id=1))
                s.flush()
                s.add(Source(id=1, project_id=1, kind="directory", name="demo"))
                s.flush()
                now = datetime.now(UTC).replace(tzinfo=None)
                for content in [b"one", b"two"]:
                    item = stage_file(Staging(), cleanup, "sample.py", content)
                    stage = SourceStage(
                        id=Staging.key(),
                        project_id=1,
                        source_id=1,
                        user_id=1,
                        state="confirmed",
                        created_at=now,
                        expires_at=now + timedelta(hours=1),
                        items=[item],
                    )
                    review(stage, None)
                    s.add(stage)
                    s.flush()
                    jid = submit(s, 1, 1, "source", stage.id)
                    s.add(
                        SourceRequest(
                            id=jid,
                            stage_id=stage.id,
                            token=stage.review["token"],
                            decisions={},
                            state="pending",
                            created_at=now,
                        )
                    )
                    s.flush()
                    if content == b"one":
                        archived = jid
                        prepare(s, jid)
                        while store_next(s, jid):
                            pass
                        s.get(Job, jid).state = "succeeded"
                cleanup.pop_all()
            save(database_url(True), root, dest, key)
            result = subprocess.run(
                [*command, "downgrade", "p107"], check=False, capture_output=True
            )
            assert result.returncode != 0
            assert "facts" in {
                column["name"] for column in inspect(engine).get_columns("file_versions")
            }
            assert (dest / "project-stage" / item["key"]).read_bytes() == b"two"
        finally:
            engine.dispose()
    with blank(new, monkeypatch):
        restore(database_url(True), target, dest, key)
        monkeypatch.setenv("KH_DOCUMENT_ROOT", str(target))
        engine = create_engine(database_url(True))
        try:
            with Session(engine) as s, s.begin():
                assert read_version(manifest(s, archived)["sample.py"]) == b"one"
                parsed = bound(s, archived, "sample.py")
                assert (
                    parsed["status"] == "ok"
                    and parsed["chunks"][0]["version_id"] == parsed["version_id"]
                )
                assert s.get(Job, jid).state == "queued"
                prepare(s, jid)
                while store_next(s, jid):
                    pass
                assert read_version(manifest(s, jid)["sample.py"]) == b"two"
                assert s.query(FileVersion).count() == 2
        finally:
            engine.dispose()
