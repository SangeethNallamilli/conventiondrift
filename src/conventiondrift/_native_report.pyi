from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any

def iter_sites(
    mode: int,
    sites: Sequence[Any],
    follow_map: Mapping[str, bool],
    recent_by_file: Mapping[str, frozenset[int]],
    string_bytes: Callable[[str], bytes],
) -> Iterator[bytes]: ...
