import json

from app.jobs.bridge import AnswerRefs


def test_short_refs():
    a = AnswerRefs()
    b = AnswerRefs()
    assert a.expose([{"id": "long1"}]) == [{"id": "E1"}]
    assert a.expose([{"id": "long2"}]) == [{"id": "E2"}]
    raw = '[{"text":"E2","refs":["E2","E1"]}]'
    assert json.loads(a.restore(raw)) == [{"text": "E2", "refs": ["long2", "long1"]}]
    assert b.restore(raw) == "[]"
    for key in ("E3", "long1", "e1"):
        assert a.restore(json.dumps([{"refs": [key]}])) == "[]"
