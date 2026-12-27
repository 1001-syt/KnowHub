"""Upgrade and rollback drill in an empty disposable MySQL instance."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from app.db.connection import database_url
from drill import blank
from sqlalchemy import create_engine, text


@pytest.mark.skipif(not os.getenv("KH_DRILL_MYSQL"), reason="temporary MySQL required")
def test_88(tmp_path, monkeypatch):
    assert os.environ["APP_ENV"] == "test" and os.environ["KNOWHUB_INTEGRATION"] == "test"
    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    assert head
    with blank(tmp_path, monkeypatch):

        def run(*args, ok=True):
            proc = subprocess.run(
                [sys.executable, "-m", "alembic", *args], capture_output=True, check=False
            )
            assert (proc.returncode == 0) == ok, args

        run("upgrade", "p66")
        db = create_engine(database_url(True))
        try:

            def check(version):
                with db.connect() as c:
                    assert c.scalar(text("select version_num from alembic_version")) == version
                    assert c.scalar(text("select name from release_marker")) == "stable"

            with db.begin() as c:
                c.execute(text("create table release_marker(name varchar(20))"))
                c.execute(text("insert into release_marker values('stable')"))
            run("upgrade", "head")
            run("current", "--check-heads")
            check(head)
            run("downgrade", "p66")
            check("p66")
            with db.begin() as c:
                c.execute(text("create table guide_points (id int)"))
            run("upgrade", "head", ok=False)
            check("p66")
            run("current", "--check-heads", ok=False)
            marker = tmp_path / "started"
            env = os.environ.copy()
            env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
            gate = [
                "D:/Git/bin/bash.exe",
                "deploy/start.sh",
                "python",
                "-c",
                f"from pathlib import Path;Path({marker.as_posix()!r}).touch()",
            ]
            assert (
                subprocess.run(gate, env=env, check=False).returncode != 0 and not marker.exists()
            )
            with db.begin() as c:
                c.execute(text("drop table guide_points"))
            check("p66")
            run("upgrade", "head")
            check(head)
            subprocess.run(gate, env=env, check=True)
            assert marker.exists()
        finally:
            db.dispose()
