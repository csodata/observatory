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

    def _find_overlapping(start_t: datetime) -> SpillEvent | None:
        for ev in reversed(events):
            # Same spill if start matches closely OR falls inside an already-recorded spill
            if abs((ev.start_utc - start_t).total_seconds()) <= 600:
                return ev
            if ev.end_utc is not None and ev.start_utc <= start_t < ev.end_utc:
                return ev
        return None

    def _maybe_record_completed(
        start_t: datetime | None,
        end_t: datetime | None,
        observed_at: datetime,
        source_id: str | None = None,
    ) -> None:
        if start_t is None or end_t is None or end_t < start_t:
            return
        start_t = ensure_utc(start_t)
        end_t = ensure_utc(end_t)
        assert start_t is not None and end_t is not None

        existing = _find_overlapping(start_t)
        if existing is not None:
            if abs((existing.start_utc - start_t).total_seconds()) > MUTATION_TOLERANCE_SECS:
                _append_mutation(existing, observed_at, "start_utc", existing.start_utc, start_t)
                existing.start_utc = start_t
            if (
                existing.end_utc is not None
                and abs((existing.end_utc - end_t).total_seconds()) > MUTATION_TOLERANCE_SECS
            ):
                _append_mutation(existing, observed_at, "end_utc", existing.end_utc, end_t)
                existing.end_utc = end_t
            existing.duration_mins = round((existing.end_utc - existing.start_utc).total_seconds() / 60.0, 2) if existing.end_utc else None
            return

        dur = round((end_t - start_t).total_seconds() / 60.0, 2)
        events.append(
            SpillEvent(
                event_uid=_make_event_uid(asset_uid, start_t),
                asset_uid=asset_uid,
                source_event_id=source_id,
                start_utc=start_t,
                end_utc=end_t,
                duration_mins=dur,
                is_ongoing=False,
                status_current="Live Observed",
                status_history_json=json.dumps(
                    [{"observed_at_utc": observed_at.isoformat(), "state": "completed_from_feed"}]
                ),
            )
        )

    for obs in ordered:
        obs_at = ensure_utc(obs["observed_at_utc"])
        assert obs_at is not None
        status = int(obs["status_code"])
        latest_start = ensure_utc(obs.get("latest_event_start_utc"))
        latest_end = ensure_utc(obs.get("latest_event_end_utc"))
        extra = json.loads(obs.get("extra_json") or "{}")

        # Scottish Water also exposes *_PREVIOUS completed event
        if extra.get("previous_event_start_utc") and extra.get("previous_event_end_utc"):
            prev_s = datetime.fromisoformat(
                str(extra["previous_event_start_utc"]).replace("Z", "+00:00")
            )
            prev_e = datetime.fromisoformat(
                str(extra["previous_event_end_utc"]).replace("Z", "+00:00")
            )
            _maybe_record_completed(prev_s, prev_e, obs_at, extra.get("previous_discharge_id"))

        if status == StatusCode.DISCHARGING:
            ev_start = latest_start or obs_at
            if open_event is None:
                open_event = SpillEvent(
                    event_uid=_make_event_uid(asset_uid, ev_start),
                    asset_uid=asset_uid,
                    source_event_id=extra.get("discharge_id"),
                    start_utc=ev_start,
                    end_utc=None,
                    duration_mins=round(max(0.0, (obs_at - ev_start).total_seconds() / 60.0), 2),
                    is_ongoing=True,
                    status_current="Live Discharging",
                    status_history_json=json.dumps(
                        [{"observed_at_utc": obs_at.isoformat(), "state": "opened"}]
                    ),
                )
                events.append(open_event)
            else:
                if (
                    latest_start is not None
                    and abs((open_event.start_utc - latest_start).total_seconds())
                    > MUTATION_TOLERANCE_SECS
                ):
                    _append_mutation(
                        open_event, obs_at, "start_utc", open_event.start_utc, latest_start
                    )
                    open_event.start_utc = latest_start
                open_event.duration_mins = round(
                    max(0.0, (obs_at - open_event.start_utc).total_seconds() / 60.0), 2
                )

        elif status == StatusCode.NOT_DISCHARGING:
            if open_event is not None:
                close_end = latest_end or obs_at
                if close_end < open_event.start_utc:
                    close_end = obs_at
                open_event.end_utc = close_end
                open_event.is_ongoing = False
                open_event.status_current = "Live Observed"
                open_event.duration_mins = round(
                    max(0.0, (close_end - open_event.start_utc).total_seconds() / 60.0), 2
                )
                _append_state(open_event, obs_at, "closed", close_end)
                open_event = None
            else:
                # Capture short spills that started and stopped between polls!
                _maybe_record_completed(
                    latest_start, latest_end, obs_at, extra.get("discharge_id")
                )

        else:  # StatusCode.OFFLINE
            if open_event is not None:
                open_event.interrupted_by_offline = True
                open_event.is_ongoing = False
                open_event.end_utc = obs_at
                open_event.status_current = "Interrupted Offline"
                open_event.duration_mins = round(
                    max(0.0, (obs_at - open_event.start_utc).total_seconds() / 60.0), 2
                )
                _append_state(open_event, obs_at, "offline_interrupt", obs_at)
                open_event = None

    return events


def reconstruct_all_live_events(store: LakehouseStore) -> int:
    """Reconstruct SpillEvents from all monitor_observations in DuckDB and upsert them."""
    obs_df = store.query_df(
        """
        SELECT
            asset_uid, observed_at_utc, status_code, status_start_utc,
            latest_event_start_utc, latest_event_end_utc, last_updated_utc,
            raw_status_label, snapshot_id, extra_json
        FROM monitor_observations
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
