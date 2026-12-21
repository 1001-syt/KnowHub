"""Explicit, paid verification only. Excluded from normal test discovery."""

import os
from pathlib import Path

import pytest
import test_phase5 as phase
from cryptography.fernet import Fernet

api = phase.api
anyio_backend = phase.anyio_backend
sessions = phase.sessions
runtime = phase.runtime
pytestmark = phase.pytestmark


async def test_50_live(api, runtime, monkeypatch, caplog):
    if os.getenv("KH_LIVE_PROBE") != "yes":
        pytest.fail("explicit live opt-in required")
    secret = os.environ.pop("DEEPSEEK_API_KEY", "")
    if not secret.strip():
        pytest.fail("missing credential")
    monkeypatch.setenv("KH_MODEL_MASTER_KEY", Fernet.generate_key().decode())
    saved = await api("POST", phase.MODELS, 4, json=phase.config(secret))
    if saved.status_code != 201:
        pytest.fail("configuration save failed")
    path = phase.MODELS + "/" + str(saved.json()["version"])
    tested = await api("POST", path + "/test", 4)
    if tested.status_code != 200:
        pytest.fail("probe: " + tested.json()["error"]["code"])
    enabled = await api("POST", path + "/enable", 4)
    if not tested.json()["verified"] or not enabled.json()["enabled"]:
        pytest.fail("activation failed")
    if any(
        secret in text
        for text in [
            caplog.text,
            saved.text,
            tested.text,
            enabled.text,
            Path(".local/deepseek-costs.json").read_text(),
        ]
    ):
        pytest.fail("credential exposure")
    print("deepseek-flash: one tool, one text delta, transport aborted, no late text, enabled")
