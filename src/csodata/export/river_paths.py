"""Which monitored overflows are upstream of which, for the monitor and place pages.

The full river file is about 1.9 MB compressed, too much for a phone to fetch to answer
"what is discharging upstream?". This keeps only the order of the monitors down each
river, and the river that each river flows into.

Layout of ``river_paths.json``:

- ``monitors``: monitor IDs, each followed at once by everything upstream of it. All
  overflows upstream of one monitor are therefore a single run in the list.
- ``next``: for each monitor, the position of the next one downstream, or -1.
- ``river``: for each monitor, its position in ``rivers``, or -1 on unnamed water.
- ``rivers``: ``[position in names, position of the river it flows into or -1]``.
- ``mouth``: for each monitor, the position of its river mouth in ``mouths``, or -1.
- ``mouths``: ``[lon, lat]``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from csodata.storage import LakehouseStore

RIVER_PATHS_FILE = "river_paths.json"
RULE_VERSION = 1


def build_river_paths(store: LakehouseStore, monitors: Iterable[str] | None = None) -> dict[str, Any]:
    """Order the monitors on each river. ``monitors`` limits the result to those IDs."""
    wanted = set(monitors) if monitors is not None else None
    links: dict[str, tuple[str | None, str | None, str | None]] = {
        lid: (nxt, name, outlet)
        for lid, nxt, name, outlet in store.conn.execute(
            "SELECT link_id, next_link_id, watercourse_name, outlet_node_id FROM river_links"
        ).fetchall()
    }

    on_link: dict[str, list[tuple[float, str]]] = defaultdict(list)
    link_of: dict[str, str] = {}
    for uid, lid, chainage in store.conn.execute(
        "SELECT asset_uid, link_id, chainage_m FROM asset_river_snap"
    ).fetchall():
        if lid in links and (wanted is None or uid in wanted):
            on_link[lid].append((float(chainage), uid))
            link_of[uid] = lid
    for hits in on_link.values():
        hits.sort()

    # First monitor met when walking downstream from the top of each reach.
    first_met: dict[str, str | None] = {}

    def first_from(start: str | None) -> str | None:
        walked: list[str] = []
        cur, found = start, None
        while cur is not None and cur in links:
            if cur in first_met:
                found = first_met[cur]
                break
            if cur in on_link:
                found = first_met[cur] = on_link[cur][0][1]
                break
            first_met[cur] = None  # also ends the walk if the network ever loops
            walked.append(cur)
            cur = links[cur][0]
        for lid in walked:
            first_met[lid] = found
        return found

    downstream: dict[str, str | None] = {}
    for lid, hits in on_link.items():
        for (_, uid), (_, below) in zip(hits, hits[1:], strict=False):
            downstream[uid] = below
        downstream[hits[-1][1]] = first_from(links[lid][0])

    # Each monitor, then everything upstream of it, river by river.
    upstream: dict[str | None, list[str]] = defaultdict(list)
    for uid, below in downstream.items():
        upstream[below].append(uid)
    order: list[str] = []
    stack = sorted(upstream[None], key=lambda u: (links[link_of[u]][2] or "", u), reverse=True)
    while stack:
        uid = stack.pop()
        order.append(uid)
        stack.extend(sorted(upstream.get(uid, ()), reverse=True))
    position = {uid: i for i, uid in enumerate(order)}

    # Named rivers met on the way to the sea, nearest first.
    names_from: dict[str, tuple[str, ...]] = {}

    def river_names(start: str) -> tuple[str, ...]:
        walked: list[str] = []
        cur: str | None = start
        while cur is not None and cur in links and cur not in names_from:
            names_from[cur] = ()
            walked.append(cur)
            cur = links[cur][0]
        rest = names_from[cur] if cur is not None and cur in links else ()
        for lid in reversed(walked):
            name = links[lid][1]
            if name and name not in rest:
                rest = (name, *rest)
            names_from[lid] = rest
        return rest

    names: list[str] = []
    name_at: dict[str, int] = {}
    rivers: list[list[int]] = []
    river_at: dict[tuple[str | None, tuple[str, ...]], int] = {}

    def river_index(outlet: str | None, path: tuple[str, ...]) -> int:
        """Rivers of the same name in different basins stay separate."""
        into = -1
        for depth in range(len(path) - 1, -1, -1):
            key = (outlet, path[depth:])
            if key not in river_at:
                name_at.setdefault(path[depth], len(name_at))
                if len(names) < len(name_at):
                    names.append(path[depth])
                river_at[key] = len(rivers)
                rivers.append([name_at[path[depth]], into])
            into = river_at[key]
        return into

    mouth_xy = {
        node: [round(float(lon), 4), round(float(lat), 4)]
        for node, lon, lat in store.conn.execute(
            "SELECT node_id, lon, lat FROM river_nodes WHERE is_sea_outlet AND lon IS NOT NULL AND lat IS NOT NULL"
        ).fetchall()
    }
    mouths: list[list[float]] = []
    mouth_at: dict[str, int] = {}

    def mouth_index(outlet: str | None) -> int:
        if outlet is None or outlet not in mouth_xy:
            return -1
        if outlet not in mouth_at:
            mouth_at[outlet] = len(mouths)
            mouths.append(mouth_xy[outlet])
        return mouth_at[outlet]

    river: list[int] = []
    mouth: list[int] = []
    for uid in order:
        lid = link_of[uid]
        outlet = links[lid][2]
        river.append(river_index(outlet, river_names(lid)))
        mouth.append(mouth_index(outlet))

    return {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "rule_version": RULE_VERSION,
        "monitors": order,
        "next": [position[below] if (below := downstream[uid]) is not None else -1 for uid in order],
        "river": river,
        "mouth": mouth,
        "names": names,
        "rivers": rivers,
        "mouths": mouths,
    }


def shared_river_names(paths: dict[str, Any], river_of: Mapping[str, str]) -> dict[str, int]:
    """River names (lower case) carried by more than one separate river, and by how many.

    ``river_of`` gives the river each monitor is on. Two stretches are one river when one flows
    into the other. The Derwents that join the Trent and the Ouse never meet under that name,
    so they are two.
    """
    names, rivers = paths["names"], paths["rivers"]
    found: dict[str, set[int]] = defaultdict(set)
    for uid, at in zip(paths["monitors"], paths["river"], strict=True):
        name = river_of.get(uid, "").strip().lower()
        while at >= 0 and names[rivers[at][0]].strip().lower() != name:
            at = rivers[at][1]
        if at >= 0:
            found[name].add(at)
    return {name: len(ids) for name, ids in found.items() if len(ids) > 1}
