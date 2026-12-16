"""Resolve the CI legs an event runs from ``tests/ci_shards.json``.

The manifest's ``skip_ledger`` holds every leg a JUnit check may see. Its top-level
``events`` map names the legs each GitHub event runs: ``pull_request`` uses the sharded
lanes, ``push`` uses the serial 3.11 lanes, and ``schedule``/``workflow_dispatch`` use the
serial 3.11 to 3.15 matrix. A manifest without ``events`` is the legacy single-event shape
and selects every ``skip_ledger`` entry.
"""

from __future__ import annotations

from typing import Final, cast

EVENTS: Final = ("pull_request", "push", "schedule", "workflow_dispatch")


def select_legs(manifest: dict[str, object], event: str) -> dict[str, object]:
    """The ``skip_ledger`` entries the given event runs, in manifest order."""
    raw = manifest.get("skip_ledger")
    if not isinstance(raw, dict) or not raw:
        raise ValueError("skip_ledger must be a non-empty object")
    events = manifest.get("events")
    if events is None:
        return raw
    if not isinstance(events, dict) or not events:
        raise ValueError("events must be a non-empty object")
    for event_name, names in events.items():
        if not isinstance(event_name, str) or event_name not in EVENTS:
            raise ValueError(f"unknown event name in events: {event_name!r}")
        if not isinstance(names, list) or not names:
            raise ValueError(f"events.{event_name} must be a non-empty list of leg names")
        if not all(isinstance(name, str) for name in names):
            raise ValueError(f"events.{event_name} must contain only leg names")
        if len(set(names)) != len(names):
            raise ValueError(f"events.{event_name} lists a leg twice")
        unknown = [name for name in names if name not in raw]
        if unknown:
            raise ValueError(f"events.{event_name} names unknown legs: {unknown}")
    if event not in events:
        raise ValueError(f"unknown CI event {event!r}; manifest declares {sorted(events)}")
    names = cast(list[str], events[event])
    return {name: raw[name] for name in names}
