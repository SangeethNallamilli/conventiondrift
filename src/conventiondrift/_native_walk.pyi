from typing import Any

def walk(
    tree: Any,
    ctx: Any,
    path: str,
    checkers: tuple[tuple[str, Any, Any, Any], ...],
    failed: dict[str, str],
    site_type: type[Any],
    ast_type: type[Any],
    name_type: type[Any],
    name_fast: bool,
) -> int: ...
