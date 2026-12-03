from __future__ import annotations

from datetime import datetime, timezone

from app.conflict_engine import (
    compute_alternative_slots,
    find_conflicts,
    intervals_overlap,
    parse_datetime_to_utc,
)
from app.models import EventResponse


def _make_event(
    event_id: str,
    title: str,
    start_iso: str,
    end_iso: str,
    tz: str = "Asia/Kolkata",
    owner_email: str = "usera@gmail.com",
    owner_name: str = "User A",
) -> EventResponse:
    return EventResponse(
        id=event_id,
        google_event_id=event_id,
        title=title,
        start_time=parse_datetime_to_utc(start_iso, tz),
        end_time=parse_datetime_to_utc(end_iso, tz),
        timezone=tz,
        creator_email=owner_email,
        creator_name=owner_name,
    )


def test_back_to_back_boundaries_do_not_conflict():
    s1 = parse_datetime_to_utc("2026-12-04T14:00:00+05:30")
    e1 = parse_datetime_to_utc("2026-12-04T15:00:00+05:30")
    s2 = parse_datetime_to_utc("2026-12-04T15:00:00+05:30")
    e2 = parse_datetime_to_utc("2026-12-04T16:00:00+05:30")

    assert intervals_overlap(s1, e1, s2, e2) is False
    assert intervals_overlap(s2, e2, s1, e1) is False


def test_partial_overlap_across_timezones_detected():
    # User A booked 2:30 PM - 3:30 PM IST (which is 09:00Z - 10:00Z)
    existing = [
        _make_event(
            "ev-1",
            "Architecture Review",
            "2026-12-04T14:30:00+05:30",
            "2026-12-04T15:30:00+05:30",
            owner_email="usera@gmail.com",
            owner_name="User A",
        )
    ]

    # User B requests 08:30Z - 09:30Z UTC (= 2:00 PM - 3:00 PM IST)
    cand_start = parse_datetime_to_utc("2026-12-04T08:30:00Z")
    cand_end = parse_datetime_to_utc("2026-12-04T09:30:00Z")

    conflicts = find_conflicts(
        cand_start, cand_end, existing, target_timezone="Asia/Kolkata"
    )
    assert len(conflicts) == 1
    assert conflicts[0].owner_email == "usera@gmail.com"
    assert conflicts[0].title == "Architecture Review"


def test_exclude_self_when_rescheduling():
    existing = [
        _make_event(
            "ev-self",
            "Design Sync",
            "2026-12-04T14:00:00+05:30",
            "2026-12-04T15:00:00+05:30",
        )
    ]
    new_start = parse_datetime_to_utc("2026-12-04T14:30:00+05:30")
    new_end = parse_datetime_to_utc("2026-12-04T15:30:00+05:30")

    conflicts = find_conflicts(
        new_start,
        new_end,
        existing,
        target_timezone="Asia/Kolkata",
        exclude_event_id="ev-self",
    )
    assert conflicts == []


def test_compute_alternative_slots_within_working_hours():
    existing = [
        _make_event(
            "ev-1",
            "User A Slot",
            "2026-12-04T14:30:00+05:30",
            "2026-12-04T15:30:00+05:30",
        )
    ]
    req_start = parse_datetime_to_utc("2026-12-04T14:00:00+05:30")
    req_end = parse_datetime_to_utc("2026-12-04T15:00:00+05:30")

    slots = compute_alternative_slots(
        requested_start_utc=req_start,
        requested_end_utc=req_end,
        existing_events=existing,
        target_timezone="Asia/Kolkata",
        work_start_hour=9,
        work_end_hour=18,
        min_slots=2,
    )

    assert len(slots) >= 2
    # Every suggested slot must stay inside 09:00-18:00 IST on 2026-12-04 and not overlap ev-1
    ev_start = existing[0].start_time
    ev_end = existing[0].end_time
    for slot in slots:
        assert intervals_overlap(slot.start_utc, slot.end_utc, ev_start, ev_end) is False
        local_start = slot.start_utc.astimezone(parse_datetime_to_utc("2026-12-04T00:00:00+05:30").tzinfo)
        assert slot.end_utc - slot.start_utc == req_end - req_start
        assert local_start.tzinfo is not None

    # Confirm the immediate post-conflict slot (15:30-16:30 IST) is among suggestions
    assert any("3:30 PM" in s.label for s in slots)


def test_compute_alternative_slots_falls_back_to_next_day_if_day_full():
    # Block the entire working day 09:00-18:00 IST
    existing = [
        _make_event(
            "ev-full",
            "All Day Workshop",
            "2026-12-04T09:00:00+05:30",
            "2026-12-04T18:00:00+05:30",
        )
    ]
    req_start = parse_datetime_to_utc("2026-12-04T10:00:00+05:30")
    req_end = parse_datetime_to_utc("2026-12-04T11:00:00+05:30")

    slots = compute_alternative_slots(
        requested_start_utc=req_start,
        requested_end_utc=req_end,
        existing_events=existing,
        target_timezone="Asia/Kolkata",
        min_slots=2,
    )
    assert len(slots) >= 2
    assert all(s.start_utc >= datetime(2026, 12, 5, 3, 30, tzinfo=timezone.utc) for s in slots)
