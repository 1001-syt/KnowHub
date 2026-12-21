from app.db.models import ModelConfiguration
from app.jobs.bridge import generate
from app.jobs.worker import create_worker, sessions


def run(job, aid):
    with sessions()() as s:
        mid = s.query(ModelConfiguration).one().id
    result = generate(job, mid, "依据原文", {"question": "天枢"})
    assert "北岸" in result
    return "test"


app = create_worker({"answer": run})
