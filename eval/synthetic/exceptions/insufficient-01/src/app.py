def parse_1(value: str) -> int:
    try:
        return int(value)
    except:
        return 1


def parse_ok_1(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        return 1
