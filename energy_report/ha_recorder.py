"""Read-only access to Home Assistant's recorder database.

On this HA version, `states.entity_id` is always empty (`CHAR(0)`) -- the
real entity_id lives in `states_meta`, joined via `metadata_id`.
Timestamps are UTC float epoch seconds (`last_updated_ts`). Confirmed
directly against the live database on domus, not assumed from HA's general
docs (schemas have changed across HA versions).

This module never writes to the database, and the recorder DB is opened in
SQLite's own read-only URI mode as a second layer of protection against
accidental writes -- on top of that, the DB runs in WAL mode, which is safe
for concurrent read-only access alongside HA's own recorder process.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import sqlite3
import time

from .archive_loader import LOCAL_TZ

# States the recorder can report that mean "no real value," not "off"/"0".
_GAP_STATES = frozenset({"unknown", "unavailable", "none", ""})


def open_recorder_db(db_path: Path) -> sqlite3.Connection:
    """Open the recorder DB read-only -- never writes, even by accident."""
    uri = f"file:{db_path}?mode=ro"
    return sqlite3.connect(uri, uri=True)


def _metadata_id(conn: sqlite3.Connection, entity_id: str) -> int | None:
    row = conn.execute(
        "SELECT metadata_id FROM states_meta WHERE entity_id = ?", (entity_id,)
    ).fetchone()
    return row[0] if row else None


def _state_at_or_before(conn: sqlite3.Connection, entity_id: str, at: datetime) -> str | None:
    """Most recent raw state at or before `at`, or None if none exists.

    Unlike get_latest_state() (always "now"), this answers "what was the
    state as of this specific past instant" -- needed because
    _state_changes() only returns rows strictly inside [start, end), so an
    entity that's held the same state since before that window (e.g. a car
    parked in the carport for days without a new tracker row, since HA only
    writes a row when a state actually changes) would otherwise look like
    it never happened at all for the entire window.
    """
    metadata_id = _metadata_id(conn, entity_id)
    if metadata_id is None:
        return None
    row = conn.execute(
        """
        SELECT state FROM states
        WHERE metadata_id = ? AND last_updated_ts <= ?
        ORDER BY last_updated_ts DESC LIMIT 1
        """,
        (metadata_id, at.timestamp()),
    ).fetchone()
    return row[0] if row else None


def _numeric_value_at_or_before(conn: sqlite3.Connection, entity_id: str, at: datetime) -> float | None:
    """Same as _state_at_or_before(), but parsed as a number (gap-safe)."""
    raw = _state_at_or_before(conn, entity_id, at)
    if raw is None or raw.lower() in _GAP_STATES:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _to_local(ts: float, tz: ZoneInfo = LOCAL_TZ) -> datetime:
    return datetime.fromtimestamp(ts, tz=tz)


@dataclass(frozen=True)
class StateChange:
    """One raw state-change row, resolved to local time."""

    at_local: datetime
    state: str  # raw string; gap states are NOT filtered here, see _GAP_STATES


def _state_changes(
    conn: sqlite3.Connection, entity_id: str, start: datetime, end: datetime
) -> list[StateChange]:
    metadata_id = _metadata_id(conn, entity_id)
    if metadata_id is None:
        return []
    rows = conn.execute(
        """
        SELECT state, last_updated_ts
        FROM states
        WHERE metadata_id = ?
          AND last_updated_ts >= ?
          AND last_updated_ts < ?
        ORDER BY last_updated_ts
        """,
        (metadata_id, start.timestamp(), end.timestamp()),
    ).fetchall()
    return [StateChange(at_local=_to_local(ts), state=state) for state, ts in rows]


@dataclass(frozen=True)
class OnOffInterval:
    """A span of time a binary_sensor held one on/off state."""

    start_local: datetime
    end_local: datetime
    is_on: bool


def get_binary_sensor_intervals(
    conn: sqlite3.Connection, entity_id: str, start: datetime, end: datetime
) -> list[OnOffInterval]:
    """Reconstruct on/off intervals for a binary_sensor between start/end.

    Gap states (unknown/unavailable) produce no interval for that span --
    callers must not assume 100% coverage between `start` and `end`.
    """
    changes = _state_changes(conn, entity_id, start, end)
    intervals: list[OnOffInterval] = []
    for change, next_change in zip(changes, changes[1:] + [None]):
        span_end = next_change.at_local if next_change else end
        state = change.state.lower()
        if state in _GAP_STATES:
            continue
        intervals.append(
            OnOffInterval(start_local=change.at_local, end_local=span_end, is_on=state == "on")
        )
    return intervals


@dataclass(frozen=True)
class ZoneInterval:
    """A span of time a device_tracker held one zone state (lowercased)."""

    start_local: datetime
    end_local: datetime
    zone: str  # e.g. "carport", "home", "not_home" -- never a gap state


def get_device_tracker_zone_intervals(
    conn: sqlite3.Connection, entity_id: str, start: datetime, end: datetime
) -> list[ZoneInterval]:
    """Reconstruct zone-membership intervals for a device_tracker between start/end.

    Same reconstruction as get_binary_sensor_intervals(), but keeps the raw
    zone string (lowercased) instead of collapsing to on/off, since
    device_tracker has more than two meaningful states ("home", "not_home",
    any zone name, or a gap). Entity-id-agnostic -- not specific to any
    particular zone; callers filter for the zone they care about.

    Anchors on the state in effect at `start` itself (via
    _state_at_or_before()) when there's no change exactly at `start` --
    otherwise a device that's held the same state since before the window
    would show zero coverage for the entire window, which is wrong for the
    common case of a car parked somewhere for days without a new row.
    """
    changes = _state_changes(conn, entity_id, start, end)
    if not changes or changes[0].at_local != start:
        anchor_state = _state_at_or_before(conn, entity_id, start)
        if anchor_state is not None:
            changes = [StateChange(at_local=start, state=anchor_state)] + changes

    intervals: list[ZoneInterval] = []
    for change, next_change in zip(changes, changes[1:] + [None]):
        span_end = next_change.at_local if next_change else end
        state = change.state.lower()
        if state in _GAP_STATES:
            continue
        intervals.append(ZoneInterval(start_local=change.at_local, end_local=span_end, zone=state))
    return intervals


@dataclass(frozen=True)
class NumericSample:
    """One numeric sensor reading, or None if the state was a gap marker."""

    at_local: datetime
    value: float | None


def get_numeric_sensor_samples(
    conn: sqlite3.Connection, entity_id: str, start: datetime, end: datetime
) -> list[NumericSample]:
    """Numeric sensor samples (e.g. charger power in kW) between start/end.

    unknown/unavailable states become `value=None` -- an explicit gap, not
    a 0 reading. Non-numeric-but-not-gap states (shouldn't happen for a
    numeric sensor, but defensively) are also treated as a gap rather than
    raising, since a single malformed row shouldn't crash the whole report.
    """
    changes = _state_changes(conn, entity_id, start, end)
    samples: list[NumericSample] = []
    for change in changes:
        if change.state.lower() in _GAP_STATES:
            samples.append(NumericSample(at_local=change.at_local, value=None))
            continue
        try:
            samples.append(NumericSample(at_local=change.at_local, value=float(change.state)))
        except ValueError:
            samples.append(NumericSample(at_local=change.at_local, value=None))
    return samples


def get_weather_temperature_samples(
    conn: sqlite3.Connection, entity_id: str, start: datetime, end: datetime
) -> list[NumericSample]:
    """Outdoor temperature samples from a weather entity's `temperature` attribute.

    A weather entity's own `state` column holds a condition string (e.g.
    "sunny"), not a number -- the actual reading lives in
    `state_attributes.shared_attrs` (a JSON blob), joined via
    `states.attributes_id`. A row with no attributes, unparseable JSON, or a
    missing "temperature" key becomes `value=None` -- an explicit gap, same
    convention as `get_numeric_sensor_samples()`, never a fabricated 0.
    """
    metadata_id = _metadata_id(conn, entity_id)
    if metadata_id is None:
        return []
    rows = conn.execute(
        """
        SELECT sa.shared_attrs, s.last_updated_ts
        FROM states s
        LEFT JOIN state_attributes sa ON s.attributes_id = sa.attributes_id
        WHERE s.metadata_id = ?
          AND s.last_updated_ts >= ?
          AND s.last_updated_ts < ?
        ORDER BY s.last_updated_ts
        """,
        (metadata_id, start.timestamp(), end.timestamp()),
    ).fetchall()

    samples: list[NumericSample] = []
    for shared_attrs, ts in rows:
        value = None
        if shared_attrs is not None:
            try:
                value = float(json.loads(shared_attrs)["temperature"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                value = None
        samples.append(NumericSample(at_local=_to_local(ts), value=value))
    return samples


def get_latest_state(conn: sqlite3.Connection, entity_id: str) -> str | None:
    """The most recent raw state string for any entity, or None.

    None means either the entity has no recorded state at all, or its most
    recent state is a gap marker (unknown/unavailable) -- same convention
    as the rest of this module, never a fabricated value.
    """
    metadata_id = _metadata_id(conn, entity_id)
    if metadata_id is None:
        return None
    row = conn.execute(
        "SELECT state FROM states WHERE metadata_id = ? ORDER BY last_updated_ts DESC LIMIT 1",
        (metadata_id,),
    ).fetchone()
    if row is None or row[0].lower() in _GAP_STATES:
        return None
    return row[0]


@dataclass(frozen=True)
class LastNumericReading:
    """An entity's most recent numeric state, and how long it has been
    silent since.

    `value` survives a trailing gap: it is the last real number recorded,
    even if "unavailable"/"unknown" rows follow it. None only when the
    entity has never recorded a number at all.

    `gap_seconds` is how long the entity has been in that trailing gap --
    measured from the first gap row after `value`, i.e. from when it went
    quiet, not from the last time its value happened to change. None when
    the latest state is itself numeric (no gap), or when there is no state
    at all.
    """

    value: float | None
    gap_seconds: float | None


def get_last_numeric_reading(conn: sqlite3.Connection, entity_id: str, now: datetime) -> LastNumericReading:
    """Unlike get_latest_state(), which collapses "currently unavailable" to
    None and so can't tell a one-second blip from a sensor that died last
    week, this keeps both halves: the last good value and the age of the
    gap. A caller can then ride out a short gap on the last good value and
    still report a long one honestly.
    """
    metadata_id = _metadata_id(conn, entity_id)
    if metadata_id is None:
        return LastNumericReading(value=None, gap_seconds=None)

    placeholders = ",".join("?" for _ in _GAP_STATES)
    numeric_row = conn.execute(
        f"SELECT state, last_updated_ts FROM states WHERE metadata_id = ? "
        f"AND lower(state) NOT IN ({placeholders}) ORDER BY last_updated_ts DESC LIMIT 1",
        (metadata_id, *sorted(_GAP_STATES)),
    ).fetchone()

    value: float | None = None
    value_ts = float("-inf")
    if numeric_row is not None:
        value_ts = numeric_row[1]
        try:
            value = float(numeric_row[0])
        except ValueError:
            value = None

    gap_started_ts = conn.execute(
        "SELECT MIN(last_updated_ts) FROM states WHERE metadata_id = ? AND last_updated_ts > ?",
        (metadata_id, value_ts),
    ).fetchone()[0]
    gap_seconds = None if gap_started_ts is None else max(0.0, now.timestamp() - gap_started_ts)
    return LastNumericReading(value=value, gap_seconds=gap_seconds)


def get_last_numeric_value_at_or_before(
    conn: sqlite3.Connection, entity_id: str, at: datetime
) -> tuple[float, datetime] | None:
    """The last real number `entity_id` recorded at or before `at`, and when.

    Unlike _numeric_value_at_or_before(), which answers None if the state
    in force at `at` happened to be "unknown" (e.g. right after an
    integration reload), this skips gap rows and keeps looking back. The
    timestamp comes back too, so a caller can show how old the value is.
    None when there's no numeric row at or before `at` at all.
    """
    metadata_id = _metadata_id(conn, entity_id)
    if metadata_id is None:
        return None
    placeholders = ",".join("?" for _ in _GAP_STATES)
    rows = conn.execute(
        f"SELECT state, last_updated_ts FROM states WHERE metadata_id = ? AND last_updated_ts <= ? "
        f"AND lower(state) NOT IN ({placeholders}) ORDER BY last_updated_ts DESC",
        (metadata_id, at.timestamp(), *sorted(_GAP_STATES)),
    )
    for state, ts in rows:
        try:
            return float(state), _to_local(ts)
        except ValueError:
            continue  # a non-numeric, non-gap state: keep looking back
    return None


@dataclass(frozen=True)
class KnownState:
    """An entity's last real (non-gap) state and when it was recorded."""

    state: str
    at_local: datetime


def get_last_known_state(
    conn: sqlite3.Connection, entity_id: str, at: datetime | None = None
) -> KnownState | None:
    """The last state that wasn't a gap marker, at or before `at` (default:
    the latest), and when it was recorded.

    get_latest_state() answers None while an entity is "unknown", which
    Tesla Fleet entities are after every integration reload; for a parked,
    sleeping car the last real state is still the true one. None when the
    entity has never recorded a real state.
    """
    metadata_id = _metadata_id(conn, entity_id)
    if metadata_id is None:
        return None
    placeholders = ",".join("?" for _ in _GAP_STATES)
    bound = float("inf") if at is None else at.timestamp()
    row = conn.execute(
        f"SELECT state, last_updated_ts FROM states WHERE metadata_id = ? AND last_updated_ts <= ? "
        f"AND lower(state) NOT IN ({placeholders}) ORDER BY last_updated_ts DESC LIMIT 1",
        (metadata_id, bound, *sorted(_GAP_STATES)),
    ).fetchone()
    if row is None:
        return None
    return KnownState(state=row[0], at_local=_to_local(row[1]))


def get_current_state_since(conn: sqlite3.Connection, entity_id: str) -> KnownState | None:
    """The entity's current state and when it took that state, i.e. HA's
    `last_changed`: the start of the unbroken run of rows holding it. Rows
    that only changed attributes don't restart the run; a gap row does.

    None when the entity has no recorded state or its latest state is a
    gap marker -- same convention as get_latest_state().
    """
    metadata_id = _metadata_id(conn, entity_id)
    if metadata_id is None:
        return None
    latest = conn.execute(
        "SELECT state FROM states WHERE metadata_id = ? ORDER BY last_updated_ts DESC LIMIT 1",
        (metadata_id,),
    ).fetchone()
    if latest is None or latest[0].lower() in _GAP_STATES:
        return None
    state = latest[0]
    previous = conn.execute(
        "SELECT MAX(last_updated_ts) FROM states WHERE metadata_id = ? AND state != ?",
        (metadata_id, state),
    ).fetchone()[0]
    since = conn.execute(
        "SELECT MIN(last_updated_ts) FROM states WHERE metadata_id = ? AND state = ? AND last_updated_ts > ?",
        (metadata_id, state, float("-inf") if previous is None else previous),
    ).fetchone()[0]
    return KnownState(state=state, at_local=_to_local(since))


def has_real_state_at(conn: sqlite3.Connection, entity_id: str, at: datetime) -> bool:
    """Whether the entity's state as of `at` was a real value, not a gap
    marker ("unknown", "unavailable", ...) and not missing altogether.

    Tells a reading the integration actually had data for from one it
    wrote right after a reload, before the device had reported anything.
    """
    raw = _state_at_or_before(conn, entity_id, at)
    return raw is not None and raw.lower() not in _GAP_STATES


def get_latest_attributes(conn: sqlite3.Connection, entity_id: str) -> dict:
    """The most recent full attributes dict for any entity, or {}.

    Empty dict means the entity has no recorded state, no attributes row,
    or unparseable JSON -- callers should treat missing keys as gaps, same
    convention as the rest of this module.
    """
    metadata_id = _metadata_id(conn, entity_id)
    if metadata_id is None:
        return {}
    row = conn.execute(
        """
        SELECT sa.shared_attrs
        FROM states s
        LEFT JOIN state_attributes sa ON s.attributes_id = sa.attributes_id
        WHERE s.metadata_id = ?
        ORDER BY s.last_updated_ts DESC LIMIT 1
        """,
        (metadata_id,),
    ).fetchone()
    if row is None or row[0] is None:
        return {}
    try:
        return json.loads(row[0])
    except json.JSONDecodeError:
        return {}


def get_gated_temperature_samples(
    conn: sqlite3.Connection,
    sources: dict[str, tuple[str, str]],
    zone: str,
    start: datetime,
    end: datetime,
) -> list[NumericSample]:
    """Ambient temperature reconstructed from N zone-gated sensors.

    `sources` maps an arbitrary label to (temperature_entity_id,
    tracker_entity_id) pairs. Each source's temperature only counts while
    its own device_tracker reports being in `zone`. When more than one
    source is present at a given instant, their (non-gap) values are
    averaged; when none are present, or the present source(s) all have a
    gap reading at that instant, the sample's value is None -- an explicit
    gap, never a fabricated value, same convention as the rest of this
    module.

    Correlates two independently-timestamped signals (zone membership,
    temperature updates) via an event-driven merge: computes one output
    sample at every timestamp where the gated value could change (a zone
    entry, exit, or a temperature update while already inside the zone),
    using zero-order-hold to look up each present source's temperature at
    that instant (the same assumption disaggregation.py's EV-charging
    integration already makes for charger power between samples).

    Both the zone intervals and the temperature history are anchored at
    `start` (via get_device_tracker_zone_intervals()'s and this function's
    own as-of-start lookups), so a source that's been in `zone` since
    before the window opened is still correctly recognized as present from
    `start` onward, not treated as a false gap.
    """
    zone_lc = zone.lower()

    per_car_intervals: dict[str, list[ZoneInterval]] = {}
    per_car_temps: dict[str, list[NumericSample]] = {}
    for car, (temp_entity, tracker_entity) in sources.items():
        per_car_intervals[car] = [
            iv
            for iv in get_device_tracker_zone_intervals(conn, tracker_entity, start, end)
            if iv.zone == zone_lc
        ]

        temps = get_numeric_sensor_samples(conn, temp_entity, start, end)
        if not temps or temps[0].at_local != start:
            anchor_value = _numeric_value_at_or_before(conn, temp_entity, start)
            temps = [NumericSample(at_local=start, value=anchor_value)] + temps
        per_car_temps[car] = temps

    def present_at(car: str, t: datetime) -> bool:
        return any(iv.start_local <= t < iv.end_local for iv in per_car_intervals[car])

    def value_at(car: str, t: datetime) -> float | None:
        value = None
        for s in per_car_temps[car]:
            if s.at_local > t:
                break
            value = s.value
        return value

    def gated_value_at(t: datetime) -> float | None:
        present_values = [value_at(car, t) for car in sources if present_at(car, t)]
        real = [v for v in present_values if v is not None]
        return sum(real) / len(real) if real else None

    event_times = {start}
    for car in sources:
        for iv in per_car_intervals[car]:
            if start <= iv.start_local < end:
                event_times.add(iv.start_local)
            if start <= iv.end_local < end:
                event_times.add(iv.end_local)
        for s in per_car_temps[car]:
            if start <= s.at_local < end and present_at(car, s.at_local):
                event_times.add(s.at_local)

    return [NumericSample(at_local=t, value=gated_value_at(t)) for t in sorted(event_times)]


def _latest_state_with_timestamp(conn: sqlite3.Connection, entity_id: str) -> tuple[str | None, float | None]:
    """Same as get_latest_state(), but also returns the raw UTC epoch
    timestamp of that reading (None if the entity has no recorded state at
    all). The state itself still follows the same gap convention (None for
    a gap marker), independent of the timestamp -- a caller reasoning about
    staleness needs the age even when the value itself turns out to be a
    gap.
    """
    metadata_id = _metadata_id(conn, entity_id)
    if metadata_id is None:
        return None, None
    row = conn.execute(
        "SELECT state, last_updated_ts FROM states WHERE metadata_id = ? ORDER BY last_updated_ts DESC LIMIT 1",
        (metadata_id,),
    ).fetchone()
    if row is None:
        return None, None
    state, ts = row
    if state.lower() in _GAP_STATES:
        return None, ts
    return state, ts


def get_current_gated_temperature(
    conn: sqlite3.Connection,
    sources: dict[str, tuple[str, str]],
    zone: str,
    max_age: timedelta = timedelta(hours=1),
    now_ts: float | None = None,
) -> float | None:
    """Current ambient temperature from whichever gated source(s) are
    presently in `zone`, averaged if more than one.

    Built on get_latest_state() (most-recent-only, unbounded lookback) --
    not the windowed reconstruction above -- because a source that's been
    in `zone` for hours without a new tracker row must still read as
    present, not as a gap the way a narrow recent time window would.

    A present source's temperature reading only counts if it's no older
    than `max_age` (default 1 hour). Once a car's been asleep long enough
    that its last-known reading exceeds this, presenting it as "the
    current temperature" would be actively misleading -- real outdoor
    temperature can change meaningfully over that span -- so it's excluded
    entirely rather than shown as if it were fresh. `now_ts` (a raw UTC
    epoch, matching this module's `last_updated_ts` convention) defaults to
    the real current time; overridable for deterministic tests.
    """
    if now_ts is None:
        now_ts = time.time()
    zone_lc = zone.lower()
    present_values: list[float] = []
    for temp_entity, tracker_entity in sources.values():
        zone_state = get_latest_state(conn, tracker_entity)
        if zone_state is None or zone_state.lower() != zone_lc:
            continue
        temp_state, temp_ts = _latest_state_with_timestamp(conn, temp_entity)
        if temp_state is None or temp_ts is None:
            continue
        if now_ts - temp_ts > max_age.total_seconds():
            continue
        try:
            present_values.append(float(temp_state))
        except ValueError:
            continue
    return sum(present_values) / len(present_values) if present_values else None


# --- Long-term statistics ---------------------------------------------------
#
# HA's `statistics` table holds one row per hour per statistic and
# `statistics_short_term` one row per 5 minutes (kept ~10 days). A row's
# `start_ts` is the START of its period (UTC epoch seconds); its `state` is
# the sensor's value at the end of that period, and `sum` is HA's running
# total of increases up to the end of that period. Confirmed against the live
# database on domus (2026-12-11). Imported (external) statistics such as
# `rocky_mountain_power:energy_consumption` use the same tables and columns.

HOUR_SECONDS = 3600
SHORT_TERM_SECONDS = 300

# How to turn consecutive statistics rows into usage.
#
# MODE_SUM: the increase of HA's `sum` column. Right for statistics whose sum
#   HA keeps correctly: `total_increasing` sensors (gas) and imported
#   statistics (electricity).
# MODE_REGISTER: the increase of the `state` column, treating any decrease as
#   the register restarting from zero (so the increment is the new value).
#   Right for a `total` sensor whose reset HA doesn't know about -- the water
#   integration's billing_usage resets at each billing cycle but declares a
#   calendar-month last_reset, so its `sum` drops at every cycle start.
MODE_SUM = "sum"
MODE_REGISTER = "register"


@dataclass(frozen=True)
class StatisticPoint:
    start_ts: float
    period_seconds: int
    state: float | None
    sum: float | None


@dataclass(frozen=True)
class DailyUsage:
    """One local calendar day's usage from a statistic.

    `amount` is None when no period of the day has data. `covered_hours` is
    how much of the day the data spans; `expected_hours` is the day's length
    (23 or 25 on DST days), or the part that has elapsed for today.
    """

    day: date
    amount: float | None
    covered_hours: float
    expected_hours: float

    @property
    def complete(self) -> bool:
        return self.amount is not None and self.covered_hours >= self.expected_hours - 1e-6


def _statistic_meta_id(conn: sqlite3.Connection, statistic_id: str) -> int | None:
    row = conn.execute(
        "SELECT id FROM statistics_meta WHERE statistic_id = ?", (statistic_id,)
    ).fetchone()
    return row[0] if row else None


def _points(conn: sqlite3.Connection, table: str, meta_id: int, after_ts: float, before_ts: float,
            period_seconds: int) -> list[StatisticPoint]:
    rows = conn.execute(
        f"SELECT start_ts, state, sum FROM {table} WHERE metadata_id = ? "
        f"AND start_ts >= ? AND start_ts < ? ORDER BY start_ts",
        (meta_id, after_ts, before_ts),
    ).fetchall()
    return [StatisticPoint(r[0], period_seconds, r[1], r[2]) for r in rows]


def _hourly_with_baseline(conn: sqlite3.Connection, meta_id: int, start_ts: float, end_ts: float) -> list[StatisticPoint]:
    """The newest hourly row before `start_ts` (the baseline the first
    increment is measured from), then every hourly row in [start_ts, end_ts)."""
    baseline = conn.execute(
        "SELECT start_ts, state, sum FROM statistics WHERE metadata_id = ? AND start_ts < ? "
        "ORDER BY start_ts DESC LIMIT 1",
        (meta_id, start_ts),
    ).fetchone()
    points = [StatisticPoint(baseline[0], HOUR_SECONDS, baseline[1], baseline[2])] if baseline else []
    return points + _points(conn, "statistics", meta_id, start_ts, end_ts, HOUR_SECONDS)


def get_statistic_points(
    conn: sqlite3.Connection, statistic_id: str, start: datetime, end: datetime
) -> list[StatisticPoint]:
    """Hourly rows covering [start, end), extended with 5-minute rows for the
    stretch after the last hourly row, plus the one row before `start` (the
    baseline the first increment is measured from).

    Hourly rows are preferred wherever they exist; short-term rows only fill
    the most recent, not-yet-compiled hour(s). [] if the statistic is unknown.
    """
    meta_id = _statistic_meta_id(conn, statistic_id)
    if meta_id is None:
        return []
    start_ts, end_ts = start.timestamp(), end.timestamp()
    points = _hourly_with_baseline(conn, meta_id, start_ts, end_ts)
    if points and points[0].start_ts >= start_ts:
        # No hourly row before the window: the statistic is newer than it.
        # Its first hourly row would otherwise only serve as the baseline and
        # lose its own usage, so take the earliest 5-minute row inside that
        # hour (if still kept) as the baseline instead.
        first = _points(conn, "statistics_short_term", meta_id, points[0].start_ts,
                        points[0].start_ts + HOUR_SECONDS, SHORT_TERM_SECONDS)
        if first:
            points = [first[0]] + points

    # With no hourly row at all (a statistic only minutes old), the first
    # short-term row becomes the baseline.
    short_after = points[-1].start_ts + HOUR_SECONDS if points else start_ts - SHORT_TERM_SECONDS
    short = _points(conn, "statistics_short_term", meta_id, short_after, end_ts, SHORT_TERM_SECONDS)
    return points + short


@dataclass(frozen=True)
class StatisticIncrement:
    """Usage between the end of the previous point and the end of `point`.

    `covered_seconds` is how much time that usage spans, capped at the
    point's own period: a gap before the point (missing hours) is not
    counted as covered, and a baseline that ends partway through the
    point's period (a statistic's first hour) covers only the remainder.
    """

    point: StatisticPoint
    amount: float
    covered_seconds: float


def statistic_increments(points: list[StatisticPoint], mode: str) -> list[StatisticIncrement]:
    """One increment for every point after the first. The first point is only
    a baseline; its own period's usage is unknown, so it is not returned. A
    missing value on either side, or a negative `sum` change, yields no
    increment for that point."""
    if mode not in (MODE_SUM, MODE_REGISTER):
        raise ValueError(f"unknown mode {mode!r}")
    increments: list[StatisticIncrement] = []
    for previous, current in zip(points, points[1:]):
        if mode == MODE_SUM:
            if previous.sum is None or current.sum is None:
                continue
            delta = current.sum - previous.sum
            if delta < 0:
                continue
        else:
            if previous.state is None or current.state is None:
                continue
            delta = current.state - previous.state
            if delta < 0:
                delta = current.state  # the register restarted from zero
        previous_end = previous.start_ts + previous.period_seconds
        current_end = current.start_ts + current.period_seconds
        covered = max(0.0, min(current_end - previous_end, current.period_seconds))
        increments.append(StatisticIncrement(current, delta, covered))
    return increments


def _local_day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day, tzinfo=tz)
    nxt = day + timedelta(days=1)
    return start, datetime(nxt.year, nxt.month, nxt.day, tzinfo=tz)


def get_daily_usage(
    conn: sqlite3.Connection,
    statistic_id: str,
    first_day: date,
    last_day: date,
    now: datetime,
    mode: str = MODE_SUM,
    tz: ZoneInfo = LOCAL_TZ,
) -> list[DailyUsage]:
    """Usage per local calendar day, first_day..last_day inclusive, from a
    statistic. Day boundaries are local midnights, so DST days are 23 or 25
    hours long. Days with no data have amount None -- a gap, never a 0."""
    if last_day < first_day:
        return []
    window_start, _ = _local_day_bounds(first_day, tz)
    _, window_end = _local_day_bounds(last_day, tz)
    points = get_statistic_points(conn, statistic_id, window_start, min(window_end, now))

    amounts: dict[date, float] = {}
    covered: dict[date, float] = {}
    for inc in statistic_increments(points, mode):
        day = datetime.fromtimestamp(inc.point.start_ts, tz).date()
        if not first_day <= day <= last_day:
            continue
        amounts[day] = amounts.get(day, 0.0) + inc.amount
        covered[day] = covered.get(day, 0.0) + inc.covered_seconds / HOUR_SECONDS

    result: list[DailyUsage] = []
    day = first_day
    while day <= last_day:
        day_start, day_end = _local_day_bounds(day, tz)
        # Timestamps, not datetime subtraction: two aware datetimes sharing a
        # tzinfo subtract in wall-clock time, which is 24 h on a DST day.
        span_end_ts = min(day_end.timestamp(), now.timestamp())
        expected = max(0.0, (span_end_ts - day_start.timestamp()) / HOUR_SECONDS)
        result.append(
            DailyUsage(
                day=day,
                amount=amounts.get(day),
                covered_hours=covered.get(day, 0.0),
                expected_hours=expected,
            )
        )
        day += timedelta(days=1)
    return result


def get_statistic_hourly_amounts(
    conn: sqlite3.Connection, statistic_id: str, start: datetime, end: datetime, mode: str = MODE_SUM,
    tz: ZoneInfo = LOCAL_TZ,
) -> list[tuple[datetime, float]]:
    """(local hour start, usage) for each hourly row in [start, end). Only
    hourly rows: callers billing by the hour (electricity tariffs) need whole
    hours, not the 5-minute tail."""
    meta_id = _statistic_meta_id(conn, statistic_id)
    if meta_id is None:
        return []
    points = _hourly_with_baseline(conn, meta_id, start.timestamp(), end.timestamp())
    return [
        (datetime.fromtimestamp(inc.point.start_ts, tz), inc.amount)
        for inc in statistic_increments(points, mode)
        if inc.point.start_ts >= start.timestamp()
    ]


def get_latest_statistic_time(conn: sqlite3.Connection, statistic_id: str) -> datetime | None:
    """End of the newest hourly or 5-minute period recorded for a statistic
    (the "data as of" time), or None."""
    meta_id = _statistic_meta_id(conn, statistic_id)
    if meta_id is None:
        return None
    ends = []
    for table, period in (("statistics", HOUR_SECONDS), ("statistics_short_term", SHORT_TERM_SECONDS)):
        row = conn.execute(f"SELECT MAX(start_ts) FROM {table} WHERE metadata_id = ?", (meta_id,)).fetchone()
        if row and row[0] is not None:
            ends.append(row[0] + period)
    return datetime.fromtimestamp(max(ends), LOCAL_TZ) if ends else None


def get_numeric_change(
    conn: sqlite3.Connection, entity_id: str, start: datetime, end: datetime
) -> float | None:
    """How much a numeric sensor's state rose between two instants (its value
    at-or-before `end` minus its value at-or-before `start`). None if either
    end has no numeric value, or if it fell (a reset, not usage)."""
    before = _numeric_value_at_or_before(conn, entity_id, start)
    after = _numeric_value_at_or_before(conn, entity_id, end)
    if before is None or after is None or after < before:
        return None
    return after - before
