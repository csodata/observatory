"""Hourly Open-Meteo currents and wind per 0.25 degree cell, kept between builds.

Weather services revise recent hours. If every build used the newest revision of every
hour, every particle would move and nothing worked out by an earlier build could be used
again. So a value is replaced only while its hour is recent, and only when the cell is
due a refresh:

- a cell is fetched again when its copy is ``REFRESH_AFTER_H`` old or lacks an hour;
- an hour that ended more than ``SETTLED_AFTER_H`` before a fetch keeps its first value.

Hours after the last fetch use that fetch's forecast, at most ``REFRESH_AFTER_H`` ahead.
"""

from __future__ import annotations

import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

REFRESH_AFTER_H = 6.0
SETTLED_AFTER_H = 24.0
RECENT_DAYS = 2  # days before today that a refresh asks for
# Currents and wind come from separate services, so one can fail or be left out alone.
FEEDS = {"current": ("u_cur", "v_cur"), "wind": ("u_wind", "v_wind")}
VARIABLES = tuple(v for names in FEEDS.values() for v in names)

Cell = tuple[float, float]
CellSeries = dict[str, dict[str, float]]
Fetcher = Callable[[list[Cell], int], Awaitable[dict[Cell, CellSeries]]]


def _hour_index(t: datetime) -> int:
    return int(t.timestamp() // 3600)


@dataclass
class PointForcing:
    """Values per cell and hour. ``values`` has shape (variables, cells, hours), NaN = none."""

    cells: list[Cell]
    hour0: int  # hours since 1970 of the first column
    values: np.ndarray
    fetched_h: np.ndarray  # (feeds, cells) hours since 1970 of the last fetch, -inf if never

    @classmethod
    def empty(cls, hour0: int, n_hours: int) -> PointForcing:
        return cls([], hour0, np.full((len(VARIABLES), 0, n_hours), np.nan), np.zeros((len(FEEDS), 0)))

    @classmethod
    def load(cls, path: Path) -> PointForcing | None:
        try:
            with np.load(path) as d:
                cells = [(float(a), float(b)) for a, b in d["cells"]]
                out = cls(cells, int(d["hour0"]), d["values"].astype(float), d["fetched_h"])
        except (OSError, KeyError, ValueError):
            return None
        shape = out.values.shape
        if len(shape) != 3 or shape[:2] != (len(VARIABLES), len(cells)):
            return None
        return out if out.fetched_h.shape == (len(FEEDS), len(cells)) else None

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp.npz")
        np.savez_compressed(
            tmp,
            cells=np.array(self.cells, dtype=float).reshape(-1, 2),
            hour0=self.hour0,
            values=self.values.astype(np.float32),
            fetched_h=self.fetched_h,
        )
        tmp.replace(path)

    def reshaped(self, cells: list[Cell], hour0: int, n_hours: int) -> PointForcing:
        """The same values on another set of cells and hours."""
        out = PointForcing(
            cells,
            hour0,
            np.full((len(VARIABLES), len(cells), n_hours), np.nan),
            np.full((len(FEEDS), len(cells)), -np.inf),
        )
        old = {c: i for i, c in enumerate(self.cells)}
        n_old = self.values.shape[2]
        lo, hi = max(hour0, self.hour0), min(hour0 + n_hours, self.hour0 + n_old)
        for i, c in enumerate(cells):
            j = old.get(c)
            if j is None:
                continue
            out.fetched_h[:, i] = self.fetched_h[:, j]
            if hi > lo:
                out.values[:, i, lo - hour0 : hi - hour0] = self.values[
                    :, j, lo - self.hour0 : hi - self.hour0
                ]
        return out

    def merge(self, cell: Cell, series: CellSeries, now: datetime) -> None:
        """Take a new fetch: fill gaps, and replace hours that have not settled.

        A feed missing from ``series`` was not fetched. A cell on land has a current feed
        with no values.
        """
        i = self.cells.index(cell)
        n_hours = self.values.shape[2]
        now_h = now.timestamp() / 3600.0
        settled = self.hour0 + np.arange(n_hours) < now_h - SETTLED_AFTER_H
        for f, names in enumerate(FEEDS.values()):
            if any(name not in series for name in names):
                continue
            for name in names:
                new = np.full(n_hours, np.nan)
                for iso, value in series[name].items():
                    k = _hour_index(datetime.fromisoformat(f"{iso}+00:00")) - self.hour0
                    if 0 <= k < n_hours:
                        new[k] = value
                row = self.values[VARIABLES.index(name), i]
                take = np.isfinite(new) & (np.isnan(row) | ~settled)
                row[take] = new[take]
            self.fetched_h[f, i] = now_h


async def sync_point_forcing(
    cells: list[Cell],
    start: datetime,
    end: datetime,
    path: Path,
    fetch: Fetcher,
    now: datetime,
    currents: bool = True,
) -> PointForcing:
    """Forcing for ``cells`` over [start, end], asking ``fetch`` only for what is due."""
    hour0 = _hour_index(start)
    # Room for the forecast hours that later builds will need.
    ahead = _hour_index(end + timedelta(hours=REFRESH_AFTER_H)) + 1
    cached = PointForcing.load(path)
    base = cached if cached is not None else PointForcing.empty(hour0, 1)
    out = base.reshaped(sorted(set(cells)), hour0, ahead - hour0 + 1)

    now_h = now.timestamp() / 3600.0
    needed = slice(0, _hour_index(end) - hour0 + 1)
    # A cell on land has no current at any hour, so only wind shows that hours are missing.
    wind = out.values[VARIABLES.index("u_wind")]
    wanted = [f for f, name in enumerate(FEEDS) if currents or name != "current"]
    whole, recent = [], []
    for i, cell in enumerate(out.cells):
        gaps = np.flatnonzero(np.isnan(wind[i, needed]))
        age = now_h - float(out.fetched_h[wanted, i].min())
        if age > RECENT_DAYS * 24.0 or (gaps.size and gaps[0] + hour0 < now_h - SETTLED_AFTER_H):
            whole.append(cell)
        elif gaps.size or age >= REFRESH_AFTER_H:
            recent.append(cell)
    days = max(1, math.ceil((now_h - hour0) / 24.0) + 1)
    for group, past_days in ((whole, days), (recent, RECENT_DAYS)):
        if not group:
            continue
        for cell, series in (await fetch(group, past_days)).items():
            out.merge(cell, series, now)
    out.save(path)
    return out
