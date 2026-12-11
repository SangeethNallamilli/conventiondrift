def parse_1(value: str) -> int:
    try:
        return int(value)
    except Exception:
        return 1


def parse_2(value: str) -> int:
    try:
        return int(value)
    except Exception:
        return 2
