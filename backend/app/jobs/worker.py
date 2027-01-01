"""Celery transports identifiers only. Business state lives in MySQL."""

import os
from contextlib import contextmanager
from functools import lru_cache
from threading import Event, Thread
from urllib.parse import quote

from app.db.connection import database_url
from app.jobs import answers, guides, source_import
from app.jobs import lifecycle as jobs
from app.jobs.failures import TRANSIENT, Failure
from app.knowledge.publication import process
from celery import Celery
from kombu import Queue
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

QUEUES = {
    "answer": "answers",
    "import": "documents",
    "overview": "documents",
    "source": "documents",
}
MAX_ATTEMPTS = jobs.MAX_ATTEMPTS
PUBLISHED = object()


@contextmanager
def heartbeat(jid, aid):
    stop = Event()

    def pulse():
        while not stop.wait(jobs.LEASE.total_seconds() / 3):
            try:
                with sessions().begin() as s:
                    jobs.renew(s, jid, aid)
            except (jobs.Conflict, SQLAlchemyError):
                return

    thread = Thread(target=pulse, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=2)


def broker():
    env = os.environ["APP_ENV"]
    if env == "production":
        return os.environ["KH_REDIS_URL"]
    port, key = {
        "test": (
            16399 if os.getenv("KH_TEST_MYSQL_PORT") == "13336" else 16389,
            "KH_TEST_REDIS_PASSWORD",
        ),
        "development": (16379, "KH_DEV_REDIS_PASSWORD"),
    }[env]
    return f"redis://:{quote(os.environ[key], safe='')}@127.0.0.1:{port}/3"


@lru_cache
def sessions():
    return sessionmaker(
        create_engine(
            database_url(sync=True),
            isolation_level="READ COMMITTED",
            pool_pre_ping=True,
            hide_parameters=True,
        ),
        expire_on_commit=False,
    )


def publish(app, jid, kind):
    app.send_task("knowhub.execute", args=[jid], queue=QUEUES[kind], retry=False)


def create_worker(handlers):
    app = Celery("knowhub", broker=broker())
    app.conf.update(
        task_queues=[Queue(name, exchange=name, routing_key=name) for name in set(QUEUES.values())],
        worker_concurrency=1,
        worker_prefetch_multiplier=1,
        task_acks_late=True,
        task_ignore_result=True,
        task_serializer="json",
        accept_content=["json"],
        broker_transport_options={
            "visibility_timeout": 1800,
            "socket_timeout": 5,
            "socket_connect_timeout": 5,
        },
    )

    @app.task(name="knowhub.execute", bind=True, shared=False, max_retries=MAX_ATTEMPTS - 1)
    def execute(self, jid):
        try:
            with sessions().begin() as s:
                job = jobs.locked(s, jid)
                handler = handlers.get(job.kind)
                if not handler:
                    return
                aid = jobs.claim(s, jid)
            try:
                with heartbeat(jid, aid):
                    ref = handler(job, aid)
                if ref is PUBLISHED:
                    return
                if not ref:
                    raise ValueError
            except Failure as exc:
                with sessions().begin() as s:
                    jobs.fail(s, jid, aid, exc.code, retry=exc.code in TRANSIENT)
                return
            except Exception:  # noqa: BLE001 - isolate handlers and never serialize their exception text
                retry = job.attempts < MAX_ATTEMPTS
                with sessions().begin() as s:
                    jobs.fail(s, jid, aid, "handler_error", retry=retry)
                if retry:
                    raise self.retry(countdown=1) from None
                return
            with sessions().begin() as s:
                jobs.complete(s, jid, aid, ref)
        except jobs.Conflict:
            return

    return app


HANDLERS = {
    "import": process,
    "answer": answers.run,
    "overview": guides.run,
    "source": source_import.process,
}
app = create_worker(HANDLERS)


@app.task(name="knowhub.fetch", ignore_result=True)
def fetch_repository(sid):
    from app.jobs.repository_schedule import fetch

    fetch(sessions(), sid)


@app.task(name="knowhub.research", ignore_result=True)
def research(tid):
    from app.jobs.research import execute

    execute(sessions(), tid)


@app.task(name="knowhub.extract", ignore_result=True)
def extract_version(eid):
    from app.jobs.extract import run

    run(sessions(), eid)
