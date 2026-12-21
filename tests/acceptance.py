"""Fresh database, queue, document root, app processes and browser contexts."""

import os
import secrets
import subprocess
import sys

import pytest
from app.db.connection import database_url
from app.db.models import Base
from drill import blank
from sqlalchemy import create_engine, select
from test_recovery import temporary_redis


@pytest.mark.skipif(not os.getenv("KH_DRILL_MYSQL"), reason="local isolated drill only")
def test_92(tmp_path, monkeypatch):
    import socket

    assert os.environ["APP_ENV"] == "test" and os.environ["KNOWHUB_INTEGRATION"] == "test"
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("KH_NGINX", raising=False)
    monkeypatch.setenv("KH_TEST_REDIS_PASSWORD", secrets.token_hex(24))
    monkeypatch.setenv("KH_WEB_TEST", "80 ")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 16389))
    with blank(tmp_path, monkeypatch), temporary_redis(tmp_path) as client:
        assert not client.dbsize()
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
        subprocess.run([sys.executable, "-m", "alembic", "check"], check=True)
        subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)
        engine = create_engine(database_url(True))
        with engine.connect() as c:
            for table in Base.metadata.sorted_tables:
                assert c.execute(select(table).limit(1)).first() is None
        engine.dispose()
        assert not client.dbsize()
        print("Clean after E2E:", len(Base.metadata.tables), "empty tables, 0 Redis keys")
