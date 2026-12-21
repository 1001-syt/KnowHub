import os

import pytest
import test_phase3
from app.jobs import lifecycle

from deploy.metrics import summary

sessions = test_phase3.sessions


@pytest.mark.skipif(os.getenv("KNOWHUB_INTEGRATION") != "test", reason="test DB only")
def test_metrics(sessions, tmp_path):
    ledger = tmp_path / "cost.json"
    ledger.write_text('[{"id":"sensitive","hold":42}]')
    with sessions.begin() as s:
        for i in range(2):
            jid = lifecycle.submit(s, 1, 2, "import", f"private-{i}")
            aid = lifecycle.claim(s, jid)
            if i:
                lifecycle.complete(s, jid, aid, "secret")
            else:
                lifecycle.fail(s, jid, aid, "network")
        report = summary(s, ledger)
        assert report["model_reservations"] == 1
        assert report["tasks"]["import"]["failure_ratio"] == 0.5
        assert report["tasks"]["import"]["mean_seconds"] >= 0
        assert not any(word in str(report) for word in ("sensitive", "private", "secret"))
