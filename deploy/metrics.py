"""Operator-only aggregate counts. Never emit questions, keys or individual identifiers."""

import json
import sys
from pathlib import Path

from app.db.connection import database_url
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session


def summary(session, ledger):
    rows = session.execute(
        text("""
        SELECT j.kind, count(*) AS finished, sum(j.state='failed') AS failed,
               avg(timestampdiff(SECOND,a.started_at,a.ended_at)) AS mean_seconds
        FROM jobs j JOIN job_attempts a ON a.id=j.attempt_id
        WHERE j.state IN ('succeeded','failed') GROUP BY j.kind
    """)
    )
    return {
        "tasks": {
            r.kind: {
                "finished": r.finished,
                "failed": int(r.failed),
                "failure_ratio": float(r.failed / r.finished),
                "mean_seconds": float(r.mean_seconds),
            }
            for r in rows
        },
        "model_reservations": len(json.loads(ledger.read_text(encoding="utf8"))),
    }


if __name__ == "__main__":
    with Session(create_engine(database_url(True), hide_parameters=True)) as s:
        print(json.dumps(summary(s, Path(sys.argv[1]))))
