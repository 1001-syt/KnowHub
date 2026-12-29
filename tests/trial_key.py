"""Provisional human-readable anchors, never part of project()."""

reserve = ["depot.py", 1, 3, "ValueError", "负库存抛出异常"]
fee = ["depot.py", 5, 7, "weight > 20", "超过20收费9，否则3"]
dispatch = ["dispatch.py", 66, 66, "oversize", "调整后大于100算大件"]
debt = ["dispatch.py", 133, 133, "欠款", "余额调整后小于零返回欠款"]
expected = [
    [reserve],
    [fee],
    [dispatch],
    [debt],
    [reserve, dispatch],
    [fee, debt],
    [["requirements.txt", 1, 1, "flask>=", "Flask 至少3"]],
    [["ui/package.json", 1, 1, "vue", "Vue ^3.5"]],
    [reserve],
    [fee],
]
