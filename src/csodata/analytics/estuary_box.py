"""Tidal estuary step between the river model and the coastal model (prototype).

Not yet used by ``model-transport``. See docs/design/river-model.md for the test
results that decide whether it goes national.

An estuary is a chain of well-mixed segments from the tidal limit to the mouth. The
water level is the same along the chain and follows the tide at the mouth, so each
segment fills and drains, and the flow between segments follows from the change in
volume plus the river. Load leaves through the mouth only while water flows out. A
fraction of it waits outside and is carried back in on the next flood. This is a tidal
prism model (reviewed by Sheldon and Alber 2006) resolved within the tide.

Two properties are poorly known nationally: the depth left at low water, and the
fraction that returns. ``PARAMETER_SETS`` spans them.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SEGMENT_M = 1000.0
MIN_CHANNEL_WIDTH_M = 40.0


@dataclass(frozen=True)
class BoxParameters:
    low_water_depth_m: float  # mean depth of the channels at low water
    low_water_area: float  # share of the high-water area still wet at low water
    return_fraction: float  # share of the ebb's load that comes back on the flood


PARAMETER_SETS = {
    "low": BoxParameters(1.0, 0.3, 0.2),
    "central": BoxParameters(2.0, 0.45, 0.5),
    "high": BoxParameters(4.0, 0.6, 0.8),
}


@dataclass
class Estuary:
    """High-water area of each segment (m2), from the tidal limit (0) to the mouth."""

    area_m2: np.ndarray
    level_min_m: float  # lowest and highest tide levels the shape is defined for
    level_max_m: float


@dataclass
class BoxResult:
    exported: np.ndarray  # load leaving for the sea in each step, net of what returns
    mass: np.ndarray  # (steps + 1, segments) load in each segment
    volume: np.ndarray  # (steps + 1, segments) m3
    waiting: float  # load still outside the mouth, due back on the next flood
    decayed: float


def segment_areas(
    water: np.ndarray, cell_m: float, stem_xy: np.ndarray, max_from_stem_m: float = 4000.0
) -> np.ndarray:
    """High-water area by distance along the tidal stem, from the shoreline mask.

    ``water`` is the mask with its origin at (0, 0) in the same metres as ``stem_xy``,
    the river line from the tidal limit to the mouth. Each water cell joined to the stem
    counts towards the nearest point of the stem. Cells nearest to a short extension
    seaward of the mouth are outside the estuary.
    """
    from scipy import ndimage
    from scipy.spatial import cKDTree

    seg = np.hypot(*np.diff(stem_xy, axis=0).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(cum[-1])
    # Samples sit mid-interval, so a cell centre is not equally near to two of them.
    # Such ties are settled differently on different platforms.
    d = np.arange(50.0, total, 100.0) if total > 50.0 else np.array([0.5 * total])
    pts = np.column_stack([np.interp(d, cum, stem_xy[:, 0]), np.interp(d, cum, stem_xy[:, 1])])
    back = pts[max(0, len(pts) - 6)]
    heading = (stem_xy[-1] - back) / max(1.0, float(np.hypot(*(stem_xy[-1] - back))))
    beyond = stem_xy[-1] + heading * np.arange(100.0, max_from_stem_m, 100.0)[:, None]
    tree = cKDTree(np.vstack([pts, beyond]))

    labels, _ = ndimage.label(water, structure=np.ones((3, 3)))
    ij = np.floor(pts / cell_m).astype(int)
    ok = (ij[:, 0] >= 0) & (ij[:, 1] >= 0) & (ij[:, 0] < water.shape[1]) & (ij[:, 1] < water.shape[0])
    touched = np.unique(labels[ij[ok, 1], ij[ok, 0]])
    iy, ix = np.nonzero(np.isin(labels, touched[touched > 0]))
    dist, near = tree.query(np.column_stack([(ix + 0.5) * cell_m, (iy + 0.5) * cell_m]))
    inside = (near < len(pts)) & (dist <= max_from_stem_m)

    n = max(1, int(round(total / SEGMENT_M)))
    which = np.minimum((d[near[inside]] / total * n).astype(int), n - 1)
    area = np.bincount(which, minlength=n) * cell_m**2
    # Upper reaches narrower than a mask cell still hold a channel.
    return np.maximum(area.astype(float), MIN_CHANNEL_WIDTH_M * total / n)


def _volumes(est: Estuary, par: BoxParameters, level: np.ndarray) -> np.ndarray:
    """Segment volumes (steps, segments): wet area grows evenly from low to high water."""
    span = est.level_max_m - est.level_min_m
    x = np.clip((np.asarray(level) - est.level_min_m) / span, 0.0, 1.0)
    f = par.low_water_area
    depth = f * par.low_water_depth_m + span * (f * x + 0.5 * (1.0 - f) * x * x)
    return depth[:, None] * est.area_m2[None, :]


def run_box(
    est: Estuary,
    par: BoxParameters,
    dt_s: float,
    level_m: np.ndarray,
    river_m3s: np.ndarray,
    load: np.ndarray,
    decay_per_h: np.ndarray | float = 0.0,
    initial: np.ndarray | None = None,
) -> BoxResult:
    """Carry load through the estuary.

    ``level_m`` has one more value than the number of steps. ``river_m3s`` is the inflow
    per step at the tidal limit. ``load`` is (steps, segments): river load goes in
    segment 0 and each estuary outfall in its own segment.
    """
    steps, n = load.shape
    vol = _volumes(est, par, level_m)
    decay = np.exp(-np.broadcast_to(np.asarray(decay_per_h, dtype=float), (steps,)) * dt_s / 3600.0)
    mass = np.zeros((steps + 1, n))
    if initial is not None:
        mass[0] = initial
    exported = np.zeros(steps)
    waiting = 0.0  # returnable load outside the mouth
    outside = 0.0  # volume of the last ebb still outside
    decayed = 0.0
    for t in range(steps):
        m = mass[t].copy()
        # Seaward volume through the downstream face of each segment during the step.
        face = river_m3s[t] * dt_s - np.cumsum(vol[t + 1] - vol[t])
        sub = max(1, int(np.ceil(2.0 * float((np.abs(face) / vol[t]).max()))))
        for k in range(sub):
            v = vol[t] + (vol[t + 1] - vol[t]) * k / sub
            conc = m / v
            q = face / sub
            inner = np.where(q[:-1] > 0.0, q[:-1] * conc[:-1], q[:-1] * conc[1:])
            m[:-1] -= inner
            m[1:] += inner
            if q[-1] > 0.0:
                out = q[-1] * conc[-1]
                m[-1] -= out
                exported[t] += (1.0 - par.return_fraction) * out
                waiting += par.return_fraction * out
                outside += q[-1]
            elif outside > 0.0:
                back = waiting * min(1.0, -q[-1] / outside)
                m[-1] += back
                waiting -= back
                outside = max(0.0, outside + q[-1])
        if face[-1] > 0.0 and t + 1 < steps:
            turning = river_m3s[t + 1] * dt_s - float((vol[t + 2] - vol[t + 1]).sum()) <= 0.0
        else:
            turning = False
            if face[-1] <= 0.0 and outside <= 0.0 and waiting > 0.0:
                exported[t] += waiting
                waiting = 0.0
        if not turning and face[-1] <= 0.0 and t + 1 < steps:
            ebb_next = river_m3s[t + 1] * dt_s - float((vol[t + 2] - vol[t + 1]).sum()) > 0.0
            if ebb_next:  # high water: whatever the flood did not bring back is gone
                exported[t] += waiting
                waiting, outside = 0.0, 0.0
        m += load[t]
        kept = m * decay[t]
        lost = waiting * (1.0 - decay[t])
        decayed += float((m - kept).sum()) + lost
        waiting -= lost
        mass[t + 1] = kept
    return BoxResult(exported=exported, mass=mass, volume=vol, waiting=waiting, decayed=decayed)


def residence_time_days(
    est: Estuary,
    par: BoxParameters,
    dt_s: float,
    level_m: np.ndarray,
    river_m3s: float,
    start: int,
) -> float:
    """Days for the mean concentration to fall to 37% after filling the estuary with tracer.

    The definition used by the Environment Agency's INVEST study: a conservative tracer
    released through the whole estuary at low water, averaged over the estuary and tide.
    """
    level = level_m[start:]
    steps = len(level) - 1
    vol = _volumes(est, par, level)
    res = run_box(
        est, par, dt_s, level, np.full(steps, river_m3s), np.zeros((steps, len(est.area_m2))),
        initial=vol[0].copy(),
    )
    conc = res.mass.sum(axis=1) / res.volume.sum(axis=1)
    tide = max(1, int(round(12.42 * 3600.0 / dt_s)))
    mean = np.convolve(conc, np.ones(tide) / tide, mode="valid")
    below = np.nonzero(mean <= 0.37)[0]
    return float((below[0] + tide / 2) * dt_s / 86400.0) if below.size else float("inf")
