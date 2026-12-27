import json
from pathlib import Path

import pytest
from app.protocol import WIRE, parse_message

ROOT = Path(__file__).resolve().parents[1] / "contracts"
CASES = json.loads((ROOT / "cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("message", CASES["valid"])
def test_valid(message):
    assert parse_message(json.dumps(message).encode()).model_dump(exclude_unset=True) == message


@pytest.mark.parametrize("message", CASES["invalid"])
def test_invalid(message):
    with pytest.raises(ValueError):
        parse_message(json.dumps(message).encode())


def test_boundaries():
    raw = json.dumps(CASES["valid"][5], ensure_ascii=False).encode()
    assert parse_message(raw.ljust(65536))
    for data in [raw.ljust(65537), b"\xff", b"{"]:
        with pytest.raises(ValueError):
            parse_message(data)


def test_schema():
    assert WIRE.json_schema() == json.loads(
        (ROOT / "protocol.schema.json").read_text(encoding="utf-8")
    )


def test_stale_source_attempt():
    from app.jobs.bridge import callback
    from app.jobs.failures import Failure

    with pytest.raises(Failure):
        callback(None, {"run_id": "run-01", "attempt_id": "expired"}, CASES["valid"][8])
