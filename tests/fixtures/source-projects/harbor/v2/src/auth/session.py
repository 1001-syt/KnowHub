def login(badge: str) -> str:
    badge = badge.strip()
    if not badge.startswith("H-"):
        raise ValueError("需要港区工牌")
    return "南港临时票"
