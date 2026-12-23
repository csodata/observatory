"""Results of the coastal plume model that a later build can use again.

Two things are kept, both under ``data/cache/plume``:

- ``tiles/``: which mask cell each map pixel of a 50 km tile falls in. This depends only on
  the shoreline.
- ``hours/``: the field on each tile for each hour, as drawn on the map.

Every entry carries a digest of everything it was worked out from. A digest that does not
match is ignored, so a revised discharge or current changes exactly the tiles and hours it
reaches, and a missing or damaged cache costs only time.
"""

from __future__ import annotations

import json
import struct
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

# Field values are kept as steps of log10, about 2% apart. The map file uses 10% steps.
LOG_STEP = 0.01
LOG_MIN = -12.0
NO_VALUE = 0
Floors = tuple[float, float]


def to_codes(values: np.ndarray, floor: float = 0.0) -> np.ndarray:
    """Positive values as uint16 log steps. Zero, and anything below ``floor``, is 0."""
    out = np.zeros(values.shape, dtype=np.uint16)
    ok = values > max(floor, 10.0**LOG_MIN)
    out[ok] = np.clip(np.rint((np.log10(values[ok]) - LOG_MIN) / LOG_STEP), 1, 65535)
    return out


def from_codes(codes: np.ndarray) -> np.ndarray:
    values = 10.0 ** (LOG_MIN + codes.astype(np.float64) * LOG_STEP)
    return np.where(codes == NO_VALUE, 0.0, values)


@dataclass
class TileHour:
    """One tile for one hour: pixel index in the tile, and coded values of each tracer."""

    pix: np.ndarray  # int32, ascending
    pers: np.ndarray  # uint16 codes
    bact: np.ndarray
    # Values up to these were left out. Of no use to a map that draws fainter ones.
    floors: Floors = (0.0, 0.0)

    def covers(self, floors: Floors) -> bool:
        return self.floors[0] <= floors[0] and self.floors[1] <= floors[1]


@dataclass
class HourStore:
    """Tile fields of one hour, by digest."""

    path: Path | None
    entries: dict[str, TileHour] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None) -> HourStore:
        out = cls(path)
        if path is None:
            return out
        try:
            raw = path.read_bytes()
            (head_len,) = struct.unpack_from("<I", raw)
            head = json.loads(raw[4 : 4 + head_len])
            body = zlib.decompress(raw[4 + head_len :])
            total = sum(e["n"] for e in head)
            if len(body) != 8 * total:
                return out
            pix = np.frombuffer(body, "<i4", total)
            pers = np.frombuffer(body, "<u2", total, 4 * total)
            bact = np.frombuffer(body, "<u2", total, 6 * total)
            at = 0
            for e in head:
                part = slice(at, at + e["n"])
                out.entries[e["digest"]] = TileHour(
                    np.cumsum(pix[part], dtype=np.int32),
                    np.cumsum(pers[part], dtype=np.uint16),
                    np.cumsum(bact[part], dtype=np.uint16),
                    (float(e["floors"][0]), float(e["floors"][1])),
                )
                at += e["n"]
        except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error, zlib.error):
            out.entries.clear()
        return out

    def save(self) -> None:
        if self.path is None:
            return
        items = sorted(self.entries.items(), key=lambda item: item[0])
        head = json.dumps(
            [{"digest": d, "n": int(e.pix.size), "floors": e.floors} for d, e in items]
        ).encode()

        def steps(name: str, dtype: str) -> list[bytes]:
            return [np.diff(getattr(e, name), prepend=0).astype(dtype).tobytes() for _, e in items]

        # Neighbours are alike, so differences compress better than values.
        body = b"".join(steps("pix", "<i4") + steps("pers", "<u2") + steps("bact", "<u2"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(struct.pack("<I", len(head)) + head + zlib.compress(body, 5))
        tmp.replace(self.path)


def hour_path(cache_dir: Path | None, hour: datetime) -> Path | None:
    return None if cache_dir is None else cache_dir / "hours" / f"{hour:%Y%m%dT%H}.bin"


def prune_hours(cache_dir: Path | None, keep: list[datetime]) -> None:
    """Remove hours that have left the window."""
    if cache_dir is None:
        return
    names = {f"{h:%Y%m%dT%H}.bin" for h in keep}
    for old in (cache_dir / "hours").glob("*.bin"):
        if old.name not in names:
            old.unlink(missing_ok=True)
