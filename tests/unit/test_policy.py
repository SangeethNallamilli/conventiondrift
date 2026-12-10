"""AC-F4.10 unit counterpart: the custom thresholds come from the real config parser.

The spec case (``tests/spec/test_f4_verdicts.py``) drives the CLI. This unit case parses
the same I-6 document through :func:`parse_side_config`, so the thresholds and the window
are proven to travel through the configuration path rather than a hand-built object.
"""

from __future__ import annotations

from conventiondrift.model import Thresholds
from conventiondrift.policy.validate import parse_side_config

CUSTOM_CONFIG = b"""\
version: 1
history-days: 30
thresholds:
  holds: 90
  stale: { overall: 30, recent: 30 }
  migrating: { overall: 60, recent: 60 }
  min-sites: 3
"""


def test_ac_f4_10_thresholds_parsed() -> None:
    """AC-F4.10 / SC-2.53: the config's thresholds, min-sites and window are parsed."""
    side = parse_side_config(CUSTOM_CONFIG)

    assert side.notes == ()
    assert side.history_days == 30
    assert side.thresholds == Thresholds(
        holds=90,
        stale_overall=30,
        stale_recent=30,
        migrating_overall=60,
        migrating_recent=60,
        min_sites=3,
    )
