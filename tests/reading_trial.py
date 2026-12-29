"""Depot v1. Synthetic holdout for rehearsal only, independent review pending."""

prompts = [
    ("short", "reserve 怎样拒绝负库存？"),
    ("short", "fee 对大件如何收费？"),
    ("long", "dispatch 在何时处理 oversize？"),
    ("long", "reconcile 如何处理欠款？"),
    ("cross", "reserve 和 dispatch 分别如何处理库存和大件？"),
    ("cross", "fee 和 reconcile 如何计费及追账？"),
    ("dependency", "flask 的版本要求是什么？"),
    ("dependency", "vue 的声明版本是什么？"),
    ("synonym", "预订库存不足时会怎样？"),
    ("synonym", "运费对超重包裹怎样调整？"),
]


DIGESTS = {
    "depot.py": "912981a72c5f15b555c58908fce3dd0a8e036f199e5c8a07bbbe0032d448c5f9",
    "dispatch.py": "518860ad5d004526574b1300b4cbd256aefaafc64c3b6f0ca2474db42d93a5aa",
    "requirements.txt": "707687beedf8b2b71ead394f627e21d40b931f6401700721a5195e37c60271bd",
    "ui/package.json": "3f53e48ff3f6a96b45df9dbbb7d5793b21792c90f9e00228c27f9dec5ab1ceed",
}


def project():
    from hashlib import sha256

    data = {
        "depot.py": (
            "def reserve(stock):\n    # 预订库存\n    if stock < 0: raise ValueError('不足')\n    return stock\n"
            "def fee(weight):\n    # 超重包裹运费\n    return 9 if weight > 20 else 3\n"
        ).encode(),
        "dispatch.py": (
            "def dispatch(size):\n"
            + "    size += 1\n" * 64
            + "    if size > 100: return 'oversize'\n    return 'ok'\n"
            "def reconcile(balance):\n"
            + "    balance -= 1\n" * 64
            + "    if balance < 0: return '欠款'\n    return 'ok'\n"
        ).encode(),
        "requirements.txt": b"flask>=3\n",
        "ui/package.json": b'{"dependencies":{"vue":"^3.5"}}\n',
    }
    if {p: sha256(raw).hexdigest() for p, raw in data.items()} != DIGESTS:
        raise ValueError("changed trial corpus")
    return data
