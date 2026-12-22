"""Tests for the prototype tidal estuary step."""

from __future__ import annotations

import numpy as np
import pytest

from csodata.analytics import estuary_box as eb

DT = 600.0
CENTRAL = eb.PARAMETER_SETS["central"]


def _tide(days: float, amplitude: float = 1.5) -> np.ndarray:
    h = np.arange(0.0, days * 24.0 + 1e-6, DT / 3600.0)
    return amplitude * np.cos(2.0 * np.pi * h / 12.42)


def _estuary(amplitude: float = 1.5) -> eb.Estuary:
    return eb.Estuary(np.full(8, 1.0e6), -amplitude, amplitude)


@pytest.mark.parametrize("name", list(eb.PARAMETER_SETS))
def test_load_is_conserved(name: str) -> None:
    level = _tide(10)
    steps = len(level) - 1
    rng = np.random.default_rng(3)
    load = rng.random((steps, 8)) * (rng.random((steps, 8)) < 0.05)
    river = 5.0 + 60.0 * rng.random(steps)
    res = eb.run_box(_estuary(), eb.PARAMETER_SETS[name], DT, level, river, load, decay_per_h=0.05)
    total = res.exported.sum() + res.mass[-1].sum() + res.waiting + res.decayed
    assert total == pytest.approx(load.sum(), rel=1e-9)
    assert res.mass.min() >= 0.0
    assert res.exported.min() >= 0.0


def test_load_leaves_on_the_ebb_and_part_returns_on_the_flood() -> None:
    level = _tide(4)
    steps = len(level) - 1
    est = _estuary()
    start = np.full(8, 100.0)
    none = np.zeros((steps, 8))
    par = eb.BoxParameters(2.0, 0.45, 0.6)
    res = eb.run_box(est, par, DT, level, np.zeros(steps), none, initial=start)
    rising = np.diff(level) > 0.0
    inside = res.mass.sum(axis=1)
    # Nothing leaves while the tide rises, apart from the step where the flood ends.
    leaving = res.exported > 0.0
    ends = np.append(rising[:-1] & ~rising[1:], False)
    assert not np.any(leaving & rising & ~ends)
    assert np.all(np.diff(inside)[~rising] <= 1e-9)
    assert np.any(np.diff(inside)[rising] > 1e-6)
    # With no return the flood brings nothing back.
    one_way = eb.run_box(
        est, eb.BoxParameters(2.0, 0.45, 0.0), DT, level, np.zeros(steps), none, initial=start
    )
    assert np.all(np.diff(one_way.mass.sum(axis=1)) <= 1e-9)


def test_residence_is_shorter_with_bigger_tides_and_more_river() -> None:
    def days(amplitude: float, river: float) -> float:
        # One shape, driven by a larger or smaller tide.
        est = eb.Estuary(np.full(8, 1.0e6), -2.5, 2.5)
        level = _tide(40, amplitude)
        return eb.residence_time_days(est, CENTRAL, DT, level, river, start=37)

    assert days(2.4, 5.0) < days(1.0, 5.0)
    assert days(1.0, 100.0) < days(1.0, 5.0)


def test_segment_areas_follow_the_stem_and_stop_at_the_mouth() -> None:
    water = np.zeros((200, 200), dtype=bool)
    water[:40, :] = True  # sea
    water[40:140, 95:105] = True  # 1 km wide, 10 km long estuary
    stem = np.array([[10_000.0, 14_000.0], [10_000.0, 4_000.0]])
    area = eb.segment_areas(water, 100.0, stem)
    assert len(area) == 10
    assert area.sum() == pytest.approx(10.0e6, rel=0.05)
    assert area[2:-2] == pytest.approx(1.0e6, rel=0.05)
