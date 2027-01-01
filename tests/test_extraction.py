from app.knowledge import extraction as e


def test_274():
    text = "# 复盘\n## 工单 A-1\n登录超时。\n### 处理续文\n扩容后恢复。\n## 工单 B-2\n上传失败。\n\n无归属：凌晨报警"
    rows = list(e.segments("d6", text))
    assert [(r["ref"], r["manual"]) for r in rows] == [
        ({"key": "d6", "first": a, "last": b}, m)
        for a, b, m in [(2, 5, False), (6, 7, False), (9, 9, True)]
    ]
    assert "扩容" in rows[0]["text"] and "报警" not in rows[1]["text"]


def extract(text):
    return list(e.extract("d8", text))


def test_275():
    text = "# 工单 A-1\n生产高峰期出现登录超时。排查确认根因是连接池耗尽。\n处理时采取扩容连接池，随后恢复正常。"
    (row,) = extract(text)
    assert row["values"] == {
        "condition": "生产高峰期",
        "symptom": "登录超时",
        "cause": "连接池耗尽",
        "fix": "扩容连接池",
        "result": "恢复正常",
    }
    for k, v in row["values"].items():
        span = row["proof"][k]
        assert span["key"] == "d8" and v in text.splitlines()[span["first"] - 1]
    assert extract("用户反馈登录超时。")[0]["values"] == {"symptom": "登录超时"}
    assert extract("建议重启服务。")[0]["kind"] == "note"
    assert not extract("普通入门指南。")


def test_276():
    a, b = extract(
        "# 会议纪要\n会议日期：2026-11-09\n## 议题一：登录\n提出密码和单点认证，否决密码，最终决定采用单点认证。\n## 议题二：支付\n提出月结，延期讨论。"
    )
    assert a["values"] == {
        "question": "登录",
        "options": "密码和单点认证",
        "rejected": "密码",
        "choice": "单点认证",
        "date": "2026-11-09",
    }
    assert b["values"]["discussion"] == "延期讨论" and "choice" not in b["values"]
    assert a["state"] == b["state"] == "pending" and b["proof"]["date"]["first"] == 2


def test_277():
    text = "登录模块计划于2026-01-01上线。\n登录模块延期至2026-01-08。\n登录模块已合并 2026-01-07。\n登录模块取消发布。\n登录模块于2026-01-09实际发布。"
    rows = extract(text)
    assert [r["values"]["status"] for r in rows] == ["计划", "延期", "已合并", "取消", "实际发布"]
    assert rows[0]["values"]["planned"] == "2026-01-01"
    assert rows[-1]["values"]["actual"] == "2026-01-09"
    assert all(
        "actual" not in r["values"]
        for r in extract(text.rsplit("\n", 1)[0] + "\n工单已关闭 2026-01-10")
    )


def test_unconfirmed():
    (row,) = extract("用户反馈登录超时。尚未确认根因是证书。")
    assert not row["values"].get("cause")
    (row,) = extract("用户反馈登录超时。证书变更后超时，回滚后恢复。")
    assert "cause" not in row["values"] and "回滚后恢复" in row["values"]["sequence"]


def test_proposal_is_not_a_fix():
    (row,) = extract("用户反馈登录超时。建议重启服务。")
    assert "fix" not in row["values"] and "fix" not in row["proof"]
