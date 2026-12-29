"""Only a new, temporary MySQL instance may be used for this recovery drill."""

import os
import secrets
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import pymysql
import pytest
import test_phase6 as qa
from app.api.jobs import reference
from app.api.models import decrypt
from app.db.connection import database_url
from app.db.models import DocumentVersion, Job, LoginToken, ModelConfiguration, Outbox
from app.domain.access import authorize
from app.jobs import lifecycle, outbox
from app.knowledge.storage import Storage
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import Session

from deploy.snapshot import restore, save

sessions = qa.sessions
api = qa.api
anyio_backend = qa.anyio_backend
pytestmark = qa.pytestmark


@contextmanager
def blank(root, monkeypatch):
    import socket

    port = 13336 if os.getenv("KH_TEST_MYSQL_PORT") == "13336" else 13326
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
    base = Path(os.environ["KH_DRILL_MYSQL"])
    monkeypatch.setenv("PATH", str(base / "bin") + os.pathsep + os.environ["PATH"])
    opts = [
        str(base / "bin/mysqld.exe"),
        "--no-defaults",
        f"--basedir={base}",
        f"--datadir={root / 'data'}",
        f"--port={port}",
        "--bind-address=127.0.0.1",
        "--mysqlx=OFF",
    ]
    subprocess.run([*opts, "--initialize-insecure"], check=True)
    pwd = secrets.token_hex(24)
    init = root / "init.sql"
    init.write_text(
        f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{pwd}';\nCREATE DATABASE knowhub_test;\nCREATE USER 'knowhub_test'@'localhost' IDENTIFIED BY '{pwd}';\nGRANT ALL ON knowhub_test.* TO 'knowhub_test'@'localhost';\n"
    )
    with subprocess.Popen([*opts, f"--init-file={init}"]) as p:
        try:
            for _ in range(120):
                assert p.poll() is None
                try:
                    conn = pymysql.connect(host="127.0.0.1", port=port, user="root", password=pwd)
                    conn.close()
                    break
                except pymysql.Error:
                    time.sleep(0.25)
            else:
                pytest.fail("temporary instance timeout")
            init.unlink()
            monkeypatch.setenv("KH_TEST_MYSQL_PORT", str(port))
            monkeypatch.setenv("KH_TEST_MYSQL_PASSWORD", pwd)
            yield
        finally:
            if p.poll() is None:
                subprocess.run(
                    [
                        str(base / "bin/mysqladmin.exe"),
                        "--no-defaults",
                        "--protocol=tcp",
                        f"--port={port}",
                        "--host=127.0.0.1",
                        "--user=root",
                        "shutdown",
                    ],
                    env={**os.environ, "MYSQL_PWD": pwd},
                    check=True,
                )
                p.wait(timeout=20)


@pytest.mark.skipif(not os.getenv("KH_DRILL_MYSQL"), reason="requires separate MySQL binaries")
async def test_87(api, sessions, tmp_path, monkeypatch):
    mid = await qa.setup(api, sessions, monkeypatch)
    with sessions.begin() as s:
        ref = qa.finish(s, qa.start(s))
    await qa.docs.imported(api, sessions, {"a.md": "天枢 南岸".encode()})
    with sessions.begin() as s:
        jid = lifecycle.submit(s, 1, 1, "answer", "unfinished", 1)
        s.get(Outbox, jid).sent_at = lifecycle.now(s)
        assert s.query(LoginToken).count() > 0
    for k in ("KH_SERVICE_KEY", "KH_EXECUTION_KEY"):
        monkeypatch.setenv(k, secrets.token_hex(32))
    key = Fernet.generate_key()
    dest = tmp_path / "backup"
    # The existing fixture uses tmp_path itself as storage. Only stage and versions are archived.
    with blank(tmp_path, monkeypatch):
        original = sessions.kw["bind"].url
        save(original, tmp_path, dest, key)
        target = tmp_path / "restored"
        monkeypatch.setenv("KH_MODEL_MASTER_KEY", Fernet.generate_key().decode())
        with pytest.raises(InvalidToken):
            restore(database_url(True), target, dest, Fernet.generate_key())
        keys = restore(database_url(True), target, dest, key)
        monkeypatch.setenv("KH_MODEL_MASTER_KEY", keys["KH_MODEL_MASTER_KEY"])
        with pytest.raises(ValueError):
            restore(database_url(True), target, dest, key)
        engine = create_engine(database_url(True))
        with Session(engine) as s:
            assert s.query(LoginToken).count() == 0 and s.query(DocumentVersion).count() == 2
            assert decrypt(s.get(ModelConfiguration, mid)) == "good"
            assert s.get(Outbox, jid).sent_at is None and outbox.reconcile(s) == 0
            assert s.get(Job, jid).state == "queued"
        engine.dispose()
        db = create_async_engine(database_url())
        try:
            async with AsyncSession(db) as s:
                from types import SimpleNamespace

                old = await reference(ref, SimpleNamespace(id=1), s)
                assert old["status"] == "updated" and "北岸" in str(old)
                assert await authorize(s, 1, 1, "content") == "member"
                with pytest.raises(HTTPException):
                    await authorize(s, 1, 4, "content")
                with pytest.raises(HTTPException):
                    await reference(ref, SimpleNamespace(id=2), s)
                from app.db.models import Document

                doc = await s.scalar(select(Document))
                assert "南岸" in Storage(target).read(1, doc.id, doc.current_id).decode()
        finally:
            await db.dispose()
