"""Deterministic bitemporal state machine reconstructing SpillEvents from poll snapshots."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from csodata.schema import SpillEvent, StatusCode, ensure_utc
from csodata.storage import LakehouseStore

MUTATION_TOLERANCE_SECS = 60.0


def _make_event_uid(asset_uid: str, start_utc: datetime) -> str:
    return f"live:{asset_uid}:{start_utc.strftime('%Y%m%dT%H%M%SZ')}"


def _append_state(
    event: SpillEvent,
    observed_at: datetime,
    state: str,
    ts: datetime | None = None,
) -> None:
    """Append a normal lifecycle transition (never tagged as a retrospective mutation)."""
    history = json.loads(event.status_history_json)
    history.append(
        {
            "observed_at_utc": observed_at.isoformat(),
            "state": state,
            "timestamp_utc": ts.isoformat() if ts else None,
        }
    )
    event.status_history_json = json.dumps(history)


def _append_mutation(
    event: SpillEvent,
    observed_at: datetime,
    field: str,
    old_val: datetime | None,
    new_val: datetime | None,
) -> None:
    history = json.loads(event.status_history_json)
    history.append(
        {
            "observed_at_utc": observed_at.isoformat(),
            "mutation": field,
            "old": old_val.isoformat() if old_val else None,
            "new": new_val.isoformat() if new_val else None,
        }
    )
    event.status_history_json = json.dumps(history)


def reconstruct_events_for_asset(
    asset_uid: str, observations: list[dict[str, Any]]
) -> list[SpillEvent]:
    """Reconstruct SpillEvents from chronologically sorted MonitorObservations for one asset."""
    ordered = sorted(observations, key=lambda o: o["observed_at_utc"])
    events: list[SpillEvent] = []
    open_event: SpillEvent | None = None
    # Events whose start or end is a poll time, not a time the feed supplied.
    # Replacing one of these with the feed's own value is not a revision.
    estimated_start: set[str] = set()
    estimated_end: set[str] = set()
    # Start each open event was first reported with.
    first_start: dict[str, datetime] = {}
    prev_poll: datetime | None = None

    def _close(start_t: datetime, end_t: datetime) -> bool:
        return abs((start_t - end_t).total_seconds()) <= MUTATION_TOLERANCE_SECS

    def _set_duration(ev: SpillEvent, until: datetime) -> None:
        ev.duration_mins = round(max(0.0, (until - ev.start_utc).total_seconds() / 60.0), 2)

    def _find_recorded(
        start_t: datetime, end_t: datetime | None, source_id: str | None
    ) -> SpillEvent | None:
        for ev in reversed(events):
            if _close(ev.start_utc, start_t):
                return ev
            if source_id and ev.source_event_id:
                if source_id == ev.source_event_id:
                    return ev
                continue
            # An estimated end is an upper bound, so an overlap with it proves nothing.
            if (
                end_t is not None
                and ev.end_utc is not None
                and ev.event_uid not in estimated_end
                and start_t < ev.end_utc
                and ev.start_utc < end_t
            ):
                return ev
        return None

    def _apply_start(ev: SpillEvent, start_t: datetime, observed_at: datetime) -> None:
        if ev.event_uid in estimated_start:
            estimated_start.discard(ev.event_uid)
            _append_state(ev, observed_at, "start_supplied", start_t)
        elif _close(ev.start_utc, start_t):
            return
        else:
            _append_mutation(ev, observed_at, "start_utc", ev.start_utc, start_t)
        ev.start_utc = start_t

    def _apply_end(ev: SpillEvent, end_t: datetime, observed_at: datetime) -> None:
        if ev.event_uid in estimated_end:
            estimated_end.discard(ev.event_uid)
            _append_state(ev, observed_at, "end_supplied", end_t)
        elif ev.end_utc is None or _close(ev.end_utc, end_t):
            return
        else:
            _append_mutation(ev, observed_at, "end_utc", ev.end_utc, end_t)
        ev.end_utc = end_t

    def _record_completed(
        start_t: datetime | None,
        end_t: datetime | None,
        observed_at: datetime,
        source_id: str | None = None,
    ) -> None:
        start_t = ensure_utc(start_t)
        end_t = ensure_utc(end_t)
        if start_t is None or end_t is None or end_t < start_t:
            return

        existing = _find_recorded(start_t, end_t, source_id)
        if existing is not None:
            if existing.is_ongoing:
                return
            _apply_start(existing, start_t, observed_at)
            _apply_end(existing, end_t, observed_at)
            if existing.end_utc is not None:
                _set_duration(existing, existing.end_utc)
            return

        ev = SpillEvent(
            event_uid=_make_event_uid(asset_uid, start_t),
            asset_uid=asset_uid,
            source_event_id=source_id,
            start_utc=start_t,
            end_utc=end_t,
            is_ongoing=False,
            status_current="Live Observed",
            status_history_json=json.dumps(
                [{"observed_at_utc": observed_at.isoformat(), "state": "completed_from_feed"}]
            ),
        )
        _set_duration(ev, end_t)
        events.append(ev)

    def _supersede(ev: SpillEvent, observed_at: datetime, next_start: datetime) -> None:
        """Close an event whose end was never seen because the feed moved to another one."""
        last_seen = prev_poll or observed_at
        end = min(last_seen, next_start) if next_start > ev.start_utc else last_seen
        ev.end_utc = max(end, ev.start_utc)
        ev.is_ongoing = False
        ev.status_current = "Live Observed"
        estimated_end.add(ev.event_uid)
        _set_duration(ev, ev.end_utc)
        _append_state(ev, observed_at, "superseded_end_estimated", ev.end_utc)

    def _is_other_event(
        ev: SpillEvent, start_t: datetime | None, end_t: datetime | None, source_id: str | None
    ) -> bool:
        """True when the feed now describes a different discharge from the open one."""
        if start_t is None:
            return False
        if source_id and ev.source_event_id and source_id != ev.source_event_id:
            return True
        if ev.event_uid in estimated_start:
            # Our start is the poll that first saw it running, so it began by then.
            return start_t > ev.start_utc
        if start_t > ev.start_utc:
            # A feed can move a start back and then restore it.
            return not (_close(ev.start_utc, start_t) or _close(first_start[ev.event_uid], start_t))
        return end_t is not None and end_t <= ev.start_utc and not _close(ev.start_utc, start_t)

    for obs in ordered:
        obs_at = ensure_utc(obs["observed_at_utc"])
        assert obs_at is not None
        status = int(obs["status_code"])
        latest_start = ensure_utc(obs.get("latest_event_start_utc"))
        latest_end = ensure_utc(obs.get("latest_event_end_utc"))
        if latest_start is not None and latest_end is not None and latest_end < latest_start:
            latest_end = None
        extra = json.loads(obs.get("extra_json") or "{}")
        source_id = extra.get("discharge_id")

        if (
            open_event is not None
            and status != StatusCode.OFFLINE
            and latest_start is not None
            and _is_other_event(open_event, latest_start, latest_end, source_id)
        ):
            _supersede(open_event, obs_at, latest_start)
            open_event = None

        # Scottish Water also exposes *_PREVIOUS completed event
        if extra.get("previous_event_start_utc") and extra.get("previous_event_end_utc"):
            prev_s = datetime.fromisoformat(
                str(extra["previous_event_start_utc"]).replace("Z", "+00:00")
            )
            prev_e = datetime.fromisoformat(
                str(extra["previous_event_end_utc"]).replace("Z", "+00:00")
            )
            _record_completed(prev_s, prev_e, obs_at, extra.get("previous_discharge_id"))

        if status == StatusCode.DISCHARGING:
            ev_start = latest_start or obs_at
            if open_event is None:
                recorded = next(
                    (ev for ev in reversed(events) if _close(ev.start_utc, ev_start)), None
                )
                if recorded is not None:
                    # The feed says a discharge we had closed is still running.
                    if recorded.event_uid not in estimated_end:
                        _append_mutation(recorded, obs_at, "end_utc", recorded.end_utc, None)
                    else:
                        _append_state(recorded, obs_at, "resumed")
                    estimated_end.discard(recorded.event_uid)
                    recorded.end_utc = None
                    recorded.is_ongoing = True
                    recorded.status_current = "Live Discharging"
                    open_event = recorded
                    first_start.setdefault(recorded.event_uid, ev_start)
                else:
                    open_event = SpillEvent(
                        event_uid=_make_event_uid(asset_uid, ev_start),
                        asset_uid=asset_uid,
                        source_event_id=source_id,
                        start_utc=ev_start,
                        end_utc=None,
                        is_ongoing=True,
                        status_current="Live Discharging",
                        status_history_json=json.dumps(
                            [{"observed_at_utc": obs_at.isoformat(), "state": "opened"}]
                        ),
                    )
                    if latest_start is None:
                        estimated_start.add(open_event.event_uid)
                    first_start[open_event.event_uid] = ev_start
                    events.append(open_event)
            elif latest_start is not None:
                _apply_start(open_event, latest_start, obs_at)
            _set_duration(open_event, obs_at)

        elif status == StatusCode.NOT_DISCHARGING:
            if open_event is not None:
                if latest_start is not None:
                    _apply_start(open_event, latest_start, obs_at)
                close_end = latest_end or obs_at
                if close_end < open_event.start_utc:
                    close_end = obs_at
                    latest_end = None
                if latest_end is None:
                    estimated_end.add(open_event.event_uid)
                open_event.end_utc = close_end
                open_event.is_ongoing = False
                open_event.status_current = "Live Observed"
                _set_duration(open_event, close_end)
                _append_state(open_event, obs_at, "closed", close_end)
                open_event = None
            else:
                # Capture short spills that started and stopped between polls!
                _record_completed(latest_start, latest_end, obs_at, source_id)

        else:  # StatusCode.OFFLINE
            if open_event is not None:
                open_event.interrupted_by_offline = True
                open_event.is_ongoing = False
                open_event.end_utc = obs_at
                open_event.status_current = "Interrupted Offline"
                estimated_end.add(open_event.event_uid)
                _set_duration(open_event, obs_at)
                _append_state(open_event, obs_at, "offline_interrupt", obs_at)
                open_event = None

        prev_poll = obs_at

    return events


def reconstruct_all_live_events(store: LakehouseStore) -> int:
    """Reconstruct SpillEvents from all monitor_observations in DuckDB and upsert them."""
    # Most polls repeat the previous one. Keep each change, the poll just before it
    # (the last time the old state was seen) and the latest poll of each monitor.
    obs_df = store.query_df(
        """
        WITH marked AS (
            SELECT
                asset_uid, observed_at_utc, status_code, latest_event_start_utc,
                latest_event_end_utc, extra_json,
                ROW_NUMBER() OVER w = 1
                    OR status_code IS DISTINCT FROM LAG(status_code) OVER w
                    OR latest_event_start_utc IS DISTINCT FROM LAG(latest_event_start_utc) OVER w
                    OR latest_event_end_utc IS DISTINCT FROM LAG(latest_event_end_utc) OVER w
                    OR extra_json IS DISTINCT FROM LAG(extra_json) OVER w AS changed
            FROM monitor_observations
            WINDOW w AS (PARTITION BY asset_uid ORDER BY observed_at_utc)
        )
        SELECT * EXCLUDE (changed) FROM marked
        QUALIFY changed
            OR COALESCE(LEAD(changed) OVER (PARTITION BY asset_uid ORDER BY observed_at_utc), TRUE)
        ORDER BY asset_uid, observed_at_utc
        """
    )
    if obs_df.is_empty():
        return 0

    by_asset: dict[str, list[dict[str, Any]]] = {}
    for row in obs_df.to_dicts():
        by_asset.setdefault(row["asset_uid"], []).append(row)

    all_events: list[SpillEvent] = []
    for asset_uid, rows in by_asset.items():
        all_events.extend(reconstruct_events_for_asset(asset_uid, rows))

    return store.upsert_spill_events(all_events)
