"""Run the built app against a dedicated, empty, migrated test schema."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
from app.db.connection import database_url
from app.db.models import Base, Membership, Project, Source, SourceRequest, SourceStage, User
from app.domain.accounts import passwords
from app.knowledge import project_diff, snapshots
from app.knowledge.staging import Staging, stage_file
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
DOCUMENTS = "--documents" in sys.argv
API_PORT, WEB_PORT = (18004, 13004) if DOCUMENTS else (8000, 13000)
if DOCUMENTS and os.getenv("KH_ALT_WEB_TEST") == "1":
    API_PORT, WEB_PORT = 18023, 13023
WEB_URL = f"http://127.0.0.1:{WEB_PORT}"
ORIGIN = WEB_URL
if os.getenv("KH_NGINX") and DOCUMENTS:
    from gateway import ORIGIN, proxy


def harbor_baseline(s, pid, uid):
    """Pin the demo's comparison to real originals without publishing a revision."""
    fixture = ROOT / "tests/fixtures/source-projects/harbor/v1"
    source = Source(project_id=pid, kind="directory", name="港口对照 v1")
    s.add(source)
    s.flush()
    store = Staging()
    now = datetime.now(UTC).replace(tzinfo=None)
    with ExitStack() as cleanup:
        items = [
            stage_file(store, cleanup, p.relative_to(fixture).as_posix(), p.read_bytes())
            for p in sorted(fixture.rglob("*.py"))
        ]
        stage = SourceStage(
            id=store.key(),
            project_id=pid,
            source_id=source.id,
            user_id=uid,
            items=items,
            state="confirmed",
            created_at=now,
            expires_at=now + timedelta(hours=24),
        )
        project_diff.review(stage, None)
        s.add(stage)
        s.flush()
        request = SourceRequest(
            id=store.key(),
            stage_id=stage.id,
            token=stage.review["token"],
            decisions={},
            state="pending",
            created_at=now,
        )
        s.add(request)
        s.flush()
        snapshots.prepare(s, request.id)
        while snapshots.store_next(s, request.id):
            pass
        versions = snapshots.manifest(s, request.id)
        source.comparison = {
            "ref": request.id,
            "files": {path: version.digest for path, version in versions.items()},
        }
        cleanup.pop_all()


@contextmanager
def example(engine, password, documents=False):
    with engine.begin() as c:
        for table in Base.metadata.sorted_tables:
            if c.execute(table.select().limit(1)).first():
                raise RuntimeError("Dedicated empty test schema required")
    with Session(engine) as s:
        for name in ("lin", "yu", "owner"):
            s.add(
                User(
                    email=name,
                    hashed_password=passwords.hash(
                        password if name != "owner" else secrets.token_urlsafe()
                    ),
                    must_change=name == "lin",
                )
            )
        s.flush()
        people = {u.email: u.id for u in s.query(User)}
        for title, desc, owner in [
            ("北辰计划", "团队协作与新人入项资料", "owner"),
            ("星图", "产品设计与研发记录", "lin"),
        ]:
            p = Project(name=title, description=desc, creator_id=people[owner])
            s.add(p)
            s.flush()
            s.add(Membership(project_id=p.id, user_id=people[owner], role="owner"))
            if owner != "lin":
                s.add(Membership(project_id=p.id, user_id=people["lin"], role="member"))
        if documents:
            for account in ("editor", "reader", "manager", "guideuser", "observer"):
                s.add(
                    User(
                        is_superuser=account == "manager",
                        email=account,
                        hashed_password=passwords.hash(password),
                        must_change=False,
                    )
                )
            s.flush()
            people = {u.email: u.id for u in s.query(User)}
            for title in ("远航", "青山"):
                p = Project(name=title, description="新人入项", creator_id=people["guideuser"])
                s.add(p)
                s.flush()
                s.add(Membership(project_id=p.id, user_id=people["guideuser"], role="owner"))
            for title in (
                "会话测试",
                "引用测试",
                "源码问答验收",
                "复验甲",
                "复验乙",
                "统一甲",
                "统一乙",
            ):
                chat = Project(name=title, description="问答", creator_id=people["editor"])
                s.add(chat)
                s.flush()
                if title == "源码问答验收":
                    s.add(Membership(project_id=chat.id, user_id=people["observer"], role="member"))
                for name, role in (("editor", "owner"), ("reader", "member")):
                    s.add(Membership(project_id=chat.id, user_id=people[name], role=role))
            project = Project(
                name="资料演示", description="Markdown 资料库验收", creator_id=people["editor"]
            )
            s.add(project)
            s.flush()
            harbor_baseline(s, project.id, people["editor"])
            for account, role in (("editor", "owner"), ("reader", "member")):
                s.add(Membership(project_id=project.id, user_id=people[account], role=role))
        s.commit()
    try:
        yield
    finally:
        with engine.begin() as c:
            for table in reversed(Base.metadata.sorted_tables):
                c.execute(table.delete())


@contextmanager
def server(cmd, env, url, log):
    process = subprocess.Popen(cmd, cwd=WEB, env=env, stdout=log, stderr=log)
    try:
        with httpx.Client(trust_env=False, timeout=2) as c:
            for _ in range(120):
                if process.poll() is not None:
                    raise RuntimeError("Service exited")
                try:
                    if c.get(url).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.25)
            else:
                raise RuntimeError("Startup timeout")
        yield
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def main():
    if os.getenv("APP_ENV") != "test" or os.getenv("KNOWHUB_INTEGRATION") != "test":
        raise SystemExit("Explicit test environment required")
    for port in (API_PORT, WEB_PORT):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    documents = "--documents" in sys.argv
    password = secrets.token_urlsafe(12)
    common = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "COMSPEC",
            "PATHEXT",
            "USERPROFILE",
            "TEMP",
            "TMP",
            "LOCALAPPDATA",
            "APPDATA",
            "PLAYWRIGHT_BROWSERS_PATH",
            "NEXT_TELEMETRY_DISABLED",
            "KH_ALT_WEB_TEST",
            "PYTHONUTF8",
        }
    }
    api_env = {
        **common,
        "APP_ENV": "test",
        "KH_ORIGIN": ORIGIN,
        "KH_TEST_MYSQL_PORT": os.getenv("KH_TEST_MYSQL_PORT", "13316"),
        "KH_TEST_MYSQL_PASSWORD": os.environ["KH_TEST_MYSQL_PASSWORD"],
    }
    engine = create_engine(database_url(True), hide_parameters=True)
    with ExitStack() as stack:
        stack.callback(engine.dispose)
        log = None if "--manual" in sys.argv else stack.enter_context(tempfile.TemporaryFile())
        if documents:
            root = stack.enter_context(tempfile.TemporaryDirectory())
            stack.enter_context(patch.dict(os.environ, KH_DOCUMENT_ROOT=root))
            api_env["KH_DOCUMENT_ROOT"] = root
            api_env["KH_TEST_REDIS_PASSWORD"] = os.environ["KH_TEST_REDIS_PASSWORD"]
        stack.enter_context(example(engine, password, documents))
        if documents:
            from cryptography.fernet import Fernet
            from local_data import isolated_broker, worker_command

            keys = {k: secrets.token_hex(32) for k in ("KH_EXECUTION_KEY", "KH_SERVICE_KEY")}
            runtime = stack.enter_context(
                subprocess.Popen(
                    ["node", "agent-runtime/test/offline.mjs"],
                    cwd=ROOT,
                    stdout=subprocess.PIPE,
                    stderr=log,
                    text=True,
                    env={
                        **keys,
                        "SystemRoot": os.environ["SystemRoot"],
                        "PORT": "0",
                        "KH_WEB_FIXTURE": "1",
                        "KH_TEST_DIR": stack.enter_context(tempfile.TemporaryDirectory()),
                    },
                )
            )
            stack.callback(runtime.terminate)
            url = runtime.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:")
            api_env.update(
                keys,
                KH_RUNTIME_PORT=url.rsplit(":", 1)[1],
                KH_MODEL_MASTER_KEY=Fernet.generate_key().decode(),
            )

            from app.db.models import ModelConfiguration

            with Session(engine) as s:
                row = ModelConfiguration(
                    provider="deepseek",
                    address="https://api.deepseek.com",
                    model="deepseek-flash",
                    created_by=s.query(User).filter_by(email="manager").one().id,
                    encrypted_key="",
                    verified=True,
                    active=True,
                )
                s.add(row)
                s.flush()
                row.encrypted_key = (
                    Fernet(api_env["KH_MODEL_MASTER_KEY"].encode())
                    .encrypt(f"{row.id}:offline".encode())
                    .decode()
                )
                if "134" in os.getenv("KH_WEB_TEST", "") or os.getenv("KH_WEB_TEST") == ".*":
                    from source_history_sample import seed

                    seed(s, row.id)
                s.commit()
            stack.enter_context(isolated_broker())

            env = {
                **api_env,
                "PYTHONPATH": os.pathsep.join(
                    [str(ROOT / "backend"), str(Path(httpx.__file__).resolve().parents[1])]
                ),
            }
            workers = [
                [
                    "celery",
                    "-A",
                    "app.jobs.worker:app",
                    "worker",
                    "-P",
                    "solo",
                    "-Q",
                    queue,
                    "-n",
                    queue + "@%h",
                    "--without-gossip",
                    "--without-mingle",
                    "--without-heartbeat",
                ]
                for queue in ("documents", "answers")
            ]
            for args in [*workers, ["app.jobs.outbox"]]:
                process = subprocess.Popen(
                    worker_command(*args), env=env, cwd=ROOT, stdout=log, stderr=log
                )
                stack.callback(process.wait, 10)
                stack.callback(process.terminate)
            common["KH_DOCUMENT_TEST"] = "1"
            common["KH_WEB_ORIGIN"] = ORIGIN
        stack.enter_context(
            server(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--app-dir",
                    str(ROOT / "backend"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(API_PORT),
                    "--no-access-log",
                ],
                api_env,
                f"http://127.0.0.1:{API_PORT}/health/live",
                log,
            )
        )
        stack.enter_context(
            server(
                [
                    "node",
                    "../node_modules/next/dist/bin/next",
                    "start",
                    "-H",
                    "127.0.0.1",
                    "-p",
                    str(WEB_PORT),
                ],
                common,
                WEB_URL,
                log,
            )
        )
        if ORIGIN != WEB_URL:
            stack.enter_context(proxy(engine, password))
            common["KH_HTTPS_TEST"] = "1"
        if "--manual" in sys.argv:
            names = "editor / reader / guideuser / manager" if documents else "lin / yu"
            print(f"{ORIGIN}   {names}   {password}", flush=True)
            print("Press Enter to close the demo...", flush=True)
            # EOF from the Windows launcher is also a request to exit.
            sys.stdin.readline()
        else:
            output = stack.enter_context(tempfile.TemporaryDirectory())
            subprocess.run(
                [
                    "node",
                    "../node_modules/@playwright/test/cli.js",
                    "test",
                    "--output",
                    output,
                    "--workers=1",
                    "--grep",
                    os.getenv("KH_WEB_TEST", ".*"),
                ],
                cwd=WEB,
                env={**common, "KH_DEMO_PASSWORD": password},
                check=True,
            )
            from app.db.models import Audit, LoginToken

            with Session(engine) as s:
                markers = [
                    password,
                    "PRIVATE-DOC-79",
                    "PRIVATE-QUESTION-79",
                    "TEST-KEY-79",
                    "KH-FAKE-105-ONLY",
                    "local-canary-149",
                    "kh_session=",
                    "kh_csrf=",
                    *s.scalars(LoginToken.__table__.select().with_only_columns(LoginToken.token)),
                ]
                audit = str(s.execute(Audit.__table__.select()).all()).encode()
            log.seek(0)
            output = log.read()
            if not output or any(m.encode() in output + audit for m in markers):
                raise RuntimeError("Service log or audit hygiene check failed")
            print("Log and audit marker scan passed", len(output), "log bytes")


if __name__ == "__main__":
    main()
