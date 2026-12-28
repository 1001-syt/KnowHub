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


def test_179_upgrade_and_rebuild(tmp_path, monkeypatch):
    import hashlib

    import pytest
    from app.db.models import (
        Document,
        DocumentVersion,
        Membership,
        ModelConfiguration,
        SourceEvidence,
        SourceHit,
    )
    from app.knowledge.source_query import definitions
    from app.knowledge.source_read import history
    from app.knowledge.storage import Storage
    from source_history_sample import seed

    from deploy.snapshot import rebuild

    assert os.environ["APP_ENV"] == os.environ["KNOWHUB_INTEGRATION"] == "test"
    origin, clean = tmp_path / "legacy", tmp_path / "clean"
    origin.mkdir()
    clean.mkdir()
    root, bundle, target = tmp_path / "volume", tmp_path / "bundle", tmp_path / "restored"
    monkeypatch.setenv("KH_DOCUMENT_ROOT", str(root))
    for name in KEYS:
        monkeypatch.setenv(name, secrets.token_hex(32))
    key = Fernet.generate_key()
    command = [sys.executable, "-m", "alembic", "upgrade"]
    with blank(origin, monkeypatch):
        subprocess.run([*command, "p67"], check=True)
        db = create_engine(database_url(True))
        try:
            with Session(db) as s, s.begin():
                s.add_all(
                    User(id=i, email=email, hashed_password="unused", must_change=False)
                    for i, email in [(1, "editor"), (2, "reader")]
                )
                s.flush()
                s.add(Project(id=1, name="v1", creator_id=1))
                s.flush()
                s.add(Membership(project_id=1, user_id=2, role="member"))
                s.add(Document(id=1, project_id=1, path="legacy.md"))
                s.flush()
                now = datetime.now(UTC).replace(tzinfo=None)
                body = b"# Legacy\nOriginal"
                s.add(
                    DocumentVersion(
                        id=1,
                        number=1,
                        document_id=1,
                        digest=hashlib.sha256(body).hexdigest(),
                        user_id=1,
                        uploaded_at=now,
                        published_at=now,
                    )
                )
                s.flush()
                s.get(Document, 1).current_id = 1
                p = root / "versions/1/1/1"
                p.parent.mkdir(parents=True)
                p.write_bytes(body)
            subprocess.run([*command, "head"], check=True)
            with Session(db) as s, s.begin():
                s.add(
                    ModelConfiguration(
                        id=1,
                        provider="deepseek",
                        model="deepseek-flash",
                        address="unused",
                        encrypted_key="unused",
                        created_by=1,
                    )
                )
                s.flush()
                seed(s, 1)
                from app.jobs.stage_cleanup import collect

                assert collect(s) == 2
            save(database_url(True), root, bundle, key)
        finally:
            db.dispose()
    with blank(clean, monkeypatch):
        missing = next(p for p in (bundle / "versions/sources").rglob("*") if p.is_file())
        saved = missing.read_bytes()
        missing.unlink()
        with pytest.raises(ValueError, match=missing.relative_to(bundle).as_posix()):
            restore(database_url(True), target, bundle, key)
        db = create_engine(database_url(True))
        try:
            assert not inspect(db).get_table_names() and not target.exists()
            missing.write_bytes(saved)
            restore(database_url(True), target, bundle, key)
            monkeypatch.setenv("KH_DOCUMENT_ROOT", str(target))
            with Session(db) as s, s.begin():
                assert Storage().read(1, 1, s.get(Document, 1).current_id) == body
                assert s.get(Membership, (1, 2)).role == "member"
                assert s.get(Membership, (2, 2)).role == "member"
                assert s.query(SourceRequest).filter_by(state="published").count() == 2
                previous = s.query(SourceHit).count()
                s.query(SourceHit).delete()
                assert rebuild(s) == previous > 0
                assert len(definitions(s, 2, 2, "login")) == 1
                job = s.query(Job).filter_by(kind="answer").one()
                parts = [history(s, job, r) for r in s.query(SourceEvidence)]
                assert {p["status"] for p in parts} == {"updated", "moved", "deleted"}
                assert any(
                    p["first"] == 1 and p["last"] == 2 and "原始长行" in p["text"] for p in parts
                )
                assert any("新版" in read_version(v).decode() for v in s.query(FileVersion))
        finally:
            db.dispose()
