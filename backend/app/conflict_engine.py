from __future__ import annotations

from datetime import datetime, time, timedelta, timezone as dt_timezone
from typing import Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.models import AlternativeSlot, ConflictInfo, EventResponse


def get_zoneinfo(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown timezone: {tz_name}") from exc


def parse_datetime_to_utc(value: str | datetime, default_tz: str = "Asia/Kolkata") -> datetime:
    """Parse an ISO-8601 datetime string (or datetime) into a UTC-aware datetime.

    - Aware strings (e.g. ending in 'Z' or '+05:30') preserve their offset and convert to UTC.
    - Naive strings are localized using `default_tz` before converting to UTC.
    """
    if isinstance(value, datetime):
        dt = value
    else:
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)

    if dt.tzinfo is None:
        tz = get_zoneinfo(default_tz)
        dt = dt.replace(tzinfo=tz)

    return dt.astimezone(dt_timezone.utc)


def format_local_iso(dt_utc: datetime, tz_name: str) -> str:
    tz = get_zoneinfo(tz_name)
    return dt_utc.astimezone(tz).isoformat()


def format_human_slot(start_utc: datetime, end_utc: datetime, tz_name: str) -> str:
    tz = get_zoneinfo(tz_name)
    local_start = start_utc.astimezone(tz)
    local_end = end_utc.astimezone(tz)
    tz_abbr = local_start.tzname() or tz_name
    start_str = local_start.strftime("%I:%M %p").lstrip("0")
    end_str = local_end.strftime("%I:%M %p").lstrip("0")
    date_str = local_start.strftime("%b %d")
    return f"{date_str}, {start_str} – {end_str} {tz_abbr}"


def intervals_overlap(
    start_a: datetime,
    end_a: datetime,
    start_b: datetime,
    end_b: datetime,
) -> bool:
    """Return True if two half-open intervals [start_a, end_a) and [start_b, end_b) overlap.

    Exact back-to-back boundaries (e.g. 14:00-15:00 and 15:00-16:00) do NOT overlap.
    """
    return start_a < end_b and start_b < end_a


def find_conflicts(
    candidate_start_utc: datetime,
    candidate_end_utc: datetime,
    existing_events: Iterable[EventResponse],
    target_timezone: str = "Asia/Kolkata",
    exclude_event_id: Optional[str] = None,
) -> List[ConflictInfo]:
    if candidate_end_utc <= candidate_start_utc:
        raise ValueError("end_time must be strictly after start_time")

    conflicts: List[ConflictInfo] = []
    for event in existing_events:
        if exclude_event_id and (
            event.id == exclude_event_id or event.google_event_id == exclude_event_id
        ):
            continue

        ev_start = parse_datetime_to_utc(event.start_time, event.timezone)
        ev_end = parse_datetime_to_utc(event.end_time, event.timezone)
        if intervals_overlap(candidate_start_utc, candidate_end_utc, ev_start, ev_end):
            conflicts.append(
                ConflictInfo(
                    event_id=event.id,
                    title=event.title,
                    owner_email=event.creator_email,
                    owner_name=event.creator_name or event.creator_email,
                    start_utc=ev_start,
                    end_utc=ev_end,
                    start_local=format_local_iso(ev_start, target_timezone),
                    end_local=format_local_iso(ev_end, target_timezone),
                    timezone=target_timezone,
                )
            )
    conflicts.sort(key=lambda c: c.start_utc)
    return conflicts


def _merge_busy_intervals(
    intervals: List[Tuple[datetime, datetime]],
) -> List[Tuple[datetime, datetime]]:
    if not intervals:
        return []
    sorted_intervals = sorted(intervals, key=lambda pair: pair[0])
    merged: List[Tuple[datetime, datetime]] = [sorted_intervals[0]]
    for start, end in sorted_intervals[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def compute_alternative_slots(
    requested_start_utc: datetime,
    requested_end_utc: datetime,
    existing_events: Iterable[EventResponse],
    target_timezone: str = "Asia/Kolkata",
    work_start_hour: int = 9,
    work_end_hour: int = 18,
    min_slots: int = 2,
    step_minutes: int = 30,
    exclude_event_id: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> List[AlternativeSlot]:
    """Compute at least `min_slots` non-overlapping open slots on the same local day
    within working hours [work_start_hour, work_end_hour], ranked closest to the
    requested start time. Falls back to smaller step increments or next day only if
    the requested day has fewer than `min_slots` open windows.
    """
    duration = requested_end_utc - requested_start_utc
    if duration <= timedelta(0):
        raise ValueError("end_time must be strictly after start_time")

    tz = get_zoneinfo(target_timezone)
    local_requested_start = requested_start_utc.astimezone(tz)
    target_date = local_requested_start.date()

    busy: List[Tuple[datetime, datetime]] = []
    for event in existing_events:
        if exclude_event_id and (
            event.id == exclude_event_id or event.google_event_id == exclude_event_id
        ):
            continue
        ev_start = parse_datetime_to_utc(event.start_time, event.timezone)
        ev_end = parse_datetime_to_utc(event.end_time, event.timezone)
        busy.append((ev_start, ev_end))
    merged_busy = _merge_busy_intervals(busy)

    def _scan_day(day_date, step_mins: int) -> List[Tuple[datetime, datetime]]:
        day_start_local = datetime.combine(day_date, time(work_start_hour, 0), tzinfo=tz)
        if work_end_hour == 24:
            day_end_local = datetime.combine(
                day_date + timedelta(days=1), time(0, 0), tzinfo=tz
            )
        else:
            day_end_local = datetime.combine(day_date, time(work_end_hour, 0), tzinfo=tz)

        window_start_utc = day_start_local.astimezone(dt_timezone.utc)
        window_end_utc = day_end_local.astimezone(dt_timezone.utc)

        candidates: List[Tuple[datetime, datetime]] = []
        # Collect exact boundary anchors (free time starting right after busy events)
        # plus regular grid increments so back-to-back recovery slots like 3:30 PM are always found.
        anchor_starts: set[datetime] = set()
        cursor = window_start_utc
        while cursor + duration <= window_end_utc:
            anchor_starts.add(cursor)
            cursor += timedelta(minutes=step_mins)

        for _, busy_end in merged_busy:
            if window_start_utc <= busy_end and busy_end + duration <= window_end_utc:
                anchor_starts.add(busy_end)

        for _, busy_start in [(None, b_start) for b_start, _ in merged_busy]:
            candidate_before = busy_start - duration
            if window_start_utc <= candidate_before and busy_start <= window_end_utc:
                anchor_starts.add(candidate_before)

        for cand_start in sorted(anchor_starts):
            if now_utc and cand_start < now_utc:
                continue
            cand_end = cand_start + duration
            if not any(intervals_overlap(cand_start, cand_end, b_s, b_e) for b_s, b_e in merged_busy):
                candidates.append((cand_start, cand_end))

        # Rank by closeness to requested start time
        candidates.sort(key=lambda slot: (abs((slot[0] - requested_start_utc).total_seconds()), slot[0]))

        # Pick non-overlapping distinct recommendations so the user gets varied options
        selected: List[Tuple[datetime, datetime]] = []
        for cand_start, cand_end in candidates:
            if all(not intervals_overlap(cand_start, cand_end, s_s, s_e) for s_s, s_e in selected):
                selected.append((cand_start, cand_end))
        return selected

    selected_slots = _scan_day(target_date, step_minutes)

    # If still fewer than min_slots (e.g. heavy schedule), try 15-min granularity on same day
    if len(selected_slots) < min_slots and step_minutes > 15:
        selected_slots = _scan_day(target_date, 15)

    # If the day is completely booked out, look at the next working day so caller still gets >= min_slots
    extra_day_offset = 1
    while len(selected_slots) < min_slots and extra_day_offset <= 3:
        next_slots = _scan_day(target_date + timedelta(days=extra_day_offset), step_minutes)
        for s in next_slots:
            if len(selected_slots) >= min_slots:
                break
            selected_slots.append(s)
        extra_day_offset += 1

    # Return up to max(min_slots, 3) suggestions sorted chronologically for clean UX
    top_slots = sorted(selected_slots[: max(min_slots, 3)], key=lambda s: s[0])
    return [
        AlternativeSlot(
            start_utc=s_utc,
            end_utc=e_utc,
            start_local=format_local_iso(s_utc, target_timezone),
            end_local=format_local_iso(e_utc, target_timezone),
            timezone=target_timezone,
            label=format_human_slot(s_utc, e_utc, target_timezone),
        )
        for s_utc, e_utc in top_slots
    ]
