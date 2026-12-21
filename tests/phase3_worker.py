"""Only the integration worker registers these handlers."""

import os

from app.jobs.worker import create_worker


def probe(job, aid):
    if job.request_key == "lost":
        import time

        time.sleep(90)
    if job.request_key == "forced":
        raise RuntimeError("must not be persisted")
    return f"probe-{os.getpid()}"


app = create_worker({"import": probe, "answer": probe})
