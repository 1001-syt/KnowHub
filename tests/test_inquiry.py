from app.knowledge.inquiry import focus


def test_253_focus():
    p = focus("生产登录超时")
    assert p["topic"] == "登录超时"
    assert focus("测试环境呢", p) == dict(p, environment="测试")
    assert focus("测试环境呢")["topic"] == ""
    q = focus("2025-01-01 到 2025-06-30 上传进度", p)
    assert q["dates"] == ["2025-01-01", "2025-06-30"] and q["operation"] == "上传"
    assert q["environment"] is None


def test_254_split():
    from app.knowledge.inquiry import split

    q = "现在用什么、为什么选它、哪天上线、何时发布上线"
    assert len(split(q)) == 3
    parts = split(q, {"topic": "登录"})
    assert [p["kind"] for p in parts] == ["plan", "decision", "development"]
    assert [p["question"] for p in parts] == q.split("、")[:3]
    assert all(p["focus"]["topic"] == "登录" for p in parts)
    assert len(split("何时上线")) == 1
    assert [p["focus"]["topic"] for p in split("登录当前方案、上传当前方案")] == ["登录", "上传"]
    assert len(split("登录何时上线，登录进度")) == 2
