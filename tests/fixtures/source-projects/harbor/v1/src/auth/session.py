def login(badge: str) -> str:
    if not badge.strip():
        raise ValueError("需要工牌")
    return "北港通行证"
