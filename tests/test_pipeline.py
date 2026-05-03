import argparse
import datetime

import pytest

from imos_live_visualization.daily_pipeline import _resolve_dates


def _ns(**kwargs: object) -> argparse.Namespace:
    return argparse.Namespace(**{"date": None, "date_range": None, "dates": None, **kwargs})


def test_resolve_single_date():
    assert _resolve_dates(_ns(date="2026-04-15")) == [datetime.datetime(2026, 4, 15)]


def test_resolve_date_range():
    dates = _resolve_dates(_ns(date_range=["2026-04-01", "2026-04-03"]))
    assert dates == [datetime.datetime(2026, 4, d) for d in (1, 2, 3)]


def test_resolve_explicit_dates():
    dates = _resolve_dates(_ns(dates=["2026-04-01", "2026-04-10"]))
    assert dates == [datetime.datetime(2026, 4, 1), datetime.datetime(2026, 4, 10)]


def test_resolve_invalid_range_raises():
    with pytest.raises(ValueError, match="start.*after.*end"):
        _resolve_dates(_ns(date_range=["2026-04-10", "2026-04-01"]))
