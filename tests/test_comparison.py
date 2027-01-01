from app.knowledge import comparison as c


def test_265():
    a = {"module": "身份验证", "alias": "登录", "symptom": "认证超时"}
    b = {"module": "登录", "symptom": "登录超时"}
    u = {"module": "文件上传", "symptom": "上传超时"}
    assert c.select_cases([a], "登录超时") == ([a], [])
    assert c.select_cases([b, u], "登录超时") == ([b], [])
    a.pop("alias")
    rows = [a, {"module": "会话建立", "symptom": "连接超时"}]
    assert c.select_cases(rows, "登录超时")[1] == ["身份验证", "会话建立"]
    assert c.select_cases(rows, "登录超时", "身份验证") == ([a], [])
    assert not c.select_cases(rows, "登录超时")[0]


def test_266():
    refs = [{"effective": "2026-01-01"}]
    a = c.matrix(
        [{"kind": "configuration", "text": "生产 30s", "refs": [0]}], refs, "configuration"
    )
    assert "生产 30s" in a["configuration"]["text"] and "2026-01-01" in str(a)
    d = c.matrix(
        [{"kind": "decision", "text": "候选 A B，决定 A，理由 成本", "refs": [0]}], refs, "decision"
    )
    assert "成本" in str(d) and "configuration" not in d
    assert c.matrix([], [], "decision")["decision"]["refs"] == []
    assert "结果" in c.incident({"symptom": "超时", "result": "恢复"})


def test_267():
    assert "根因：连接池耗尽" in c.incident({"cause": "连接池耗尽"})
    text = c.incident({"cause": "10:00 证书变更后超时，11:00 回滚后恢复"})
    assert "根因：未知" in text and "经过：10:00" in text and "11:00" in text
    assert "根因：未知" in c.incident({"cause": "疑似过载"})


def test_268():
    case = {"condition": "生产环境且连接池耗尽", "cause": "连接池耗尽", "refs": [0]}
    for text, expected in [
        ("生产环境 连接池耗尽", ["符合", "符合"]),
        ("测试环境", ["不符合", "资料不足"]),
        ("生产环境", ["符合", "资料不足"]),
    ]:
        checks = c.assess(case, [{"text": text, "refs": [1]}])
        assert [r["state"] for r in checks] == expected
        assert checks[0]["source"] == [0] and checks[0]["target"] == [1]
    assert (
        c.assess({"condition": "版本 v2", "refs": [0]}, [{"text": "版本 v1", "refs": [1]}])[0][
            "state"
        ]
        == "不符合"
    )


def test_269():
    case = {
        "fix": "扩容",
        "result": "已恢复",
        "condition": "生产",
        "cause": "连接池耗尽",
        "checks": [{"requirement": "生产", "state": "符合"}],
    }
    assert "扩容" in c.recommend(case)
    for result in [None, "未恢复", "处理失败", "可能已恢复"]:
        assert "扩容" not in c.recommend(dict(case, result=result))
    for state, label in [("不符合", "不适用"), ("资料不足", "请补充")]:
        text = c.recommend(dict(case, checks=[{"requirement": "生产", "state": state}]))
        assert "扩容" not in text and label in text and "生产" in text
    assert not c.suggestions([], None)


def test_270():
    rows = [
        {"condition": x, "symptom": "登录超时"} for x in ["生产高峰期", "生产低峰", "测试高峰期"]
    ]
    assert c.narrow(rows, "只看生产高峰期") == rows[:1]
    assert c.narrow(rows, "已确认根因是证书变更") == rows
    assert "证书" not in str(rows)
    assert not c.narrow(rows, "只看上传")
