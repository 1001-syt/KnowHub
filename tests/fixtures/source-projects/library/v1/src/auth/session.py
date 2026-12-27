def login(card: str) -> str:
    if not card.isdecimal():
        raise ValueError("借阅卡只能包含数字")
    return "阅览室座位号"
