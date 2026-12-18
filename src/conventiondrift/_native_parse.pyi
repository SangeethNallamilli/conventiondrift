def analyze(
    data: bytes,
    is_test_file: bool,
    is_script: bool,
    checker_mask: int,
) -> tuple[int, tuple[tuple[str, tuple[tuple[int, int, str], ...]] | None, ...]] | None: ...
