from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
import time
from typing import Callable, Coroutine, List, Optional, TypeVar
import uuid

from app.config import Settings
from app.conflict_engine import (
    compute_alternative_slots,
    find_conflicts,
    format_human_slot,
    format_local_iso,
    get_zoneinfo,
    parse_datetime_to_utc,
)
from app.db import CalendarRepository
from app.google_calendar import GoogleCalendarClient, GoogleCalendarError
from app.models import (
    ConflictErrorResponse,
    ConflictLogEntry,
    EventCreateRequest,
    EventResponse,
    EventUpdateRequest,
    OAuthUserUpsertRequest,
)

T = TypeVar("T")


class ConflictException(Exception):
    def __init__(self, payload: ConflictErrorResponse) -> None:
        super().__init__(payload.message)
        self.payload = payload


class NotFoundException(Exception):
    pass


class CalendarSyncService:
    def __init__(
        self,
        repo: CalendarRepository,
        gcal: GoogleCalendarClient,
        settings: Settings,
    ) -> None:
        self.repo = repo
        self.gcal = gcal
        self.settings = settings

    async def _resolve_user_token(
        self, user_email: Optional[str], allow_fallback_user: bool = False
    ) -> tuple[str, str, str]:
        """Return (access_token, resolved_email, resolved_name)."""
        user = self.repo.get_user(user_email) if user_email else None
        if not user and allow_fallback_user:
            user = self.repo.get_any_token_user()
        if not user:
            target = user_email or "any user"
            raise GoogleCalendarError(
                f"No Google OAuth credentials found for {target}. Sign in via the web app first.",
                status_code=401,
            )

        email = user["email"]
        name = user.get("name") or email.split("@")[0]
        access_token = user.get("access_token") or ""
        refresh_token = user.get("refresh_token")
        expires_at = user.get("expires_at")

        now_ts = int(time.time())
        is_expired = expires_at is not None and now_ts >= int(expires_at) - 60

        if (not access_token or is_expired) and refresh_token:
            refreshed = await self.gcal.refresh_access_token(refresh_token)
            access_token = refreshed["access_token"]
            new_expires = now_ts + int(refreshed.get("expires_in", 3600))
            self.repo.upsert_user(
                OAuthUserUpsertRequest(
                    email=email,
                    name=name,
                    access_token=access_token,
                    refresh_token=refreshed.get("refresh_token") or refresh_token,
                    expires_at=new_expires,
                )
            )

        if not access_token:
            raise GoogleCalendarError(
                f"Missing usable Google access token for {email}. Please sign in again.",
                status_code=401,
            )
        return access_token, email, name

    async def _with_token_retry(
        self,
        user_email: Optional[str],
        allow_fallback_user: bool,
        fn: Callable[[str, str, str], Coroutine[object, object, T]],
    ) -> T:
        token, resolved_email, resolved_name = await self._resolve_user_token(
            user_email, allow_fallback_user=allow_fallback_user
        )
        try:
            return await fn(token, resolved_email, resolved_name)
        except GoogleCalendarError as exc:
            if exc.status_code != 401:
                raise
            # Force refresh once on 401
            user = self.repo.get_user(resolved_email)
            if not user or not user.get("refresh_token"):
                raise
            refreshed = await self.gcal.refresh_access_token(user["refresh_token"])
            new_token = refreshed["access_token"]
            self.repo.upsert_user(
                OAuthUserUpsertRequest(
                    email=resolved_email,
                    name=resolved_name,
                    access_token=new_token,
                    refresh_token=refreshed.get("refresh_token") or user["refresh_token"],
                    expires_at=int(time.time()) + int(refreshed.get("expires_in", 3600)),
                )
            )
            return await fn(new_token, resolved_email, resolved_name)

    async def list_events(
        self,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        timezone: Optional[str] = None,
        user_email: Optional[str] = None,
    ) -> List[EventResponse]:
        tz_name = timezone or self.settings.default_timezone
        now = datetime.now(dt_timezone.utc)
        window_start = (
            parse_datetime_to_utc(start_time, tz_name)
            if start_time
            else now - timedelta(days=14)
        )
        window_end = (
            parse_datetime_to_utc(end_time, tz_name)
            if end_time
            else now + timedelta(days=45)
        )

        if not self.settings.google_shared_calendar_id:
            return self.repo.list_events(window_start, window_end)

        async def _fetch(token: str, _email: str, _name: str) -> List[EventResponse]:
            return await self.gcal.list_events(
                access_token=token,
                calendar_id=self.settings.google_shared_calendar_id,
                time_min=window_start,
                time_max=window_end,
            )

        events = await self._with_token_retry(
            user_email, allow_fallback_user=True, fn=_fetch
        )
        self.repo.sync_events(events, window_start=window_start, window_end=window_end)
        return self.repo.list_events(window_start, window_end)

    async def _sync_day_window(
        self,
        center_utc: datetime,
        tz_name: str,
        user_email: Optional[str],
    ) -> List[EventResponse]:
        tz = get_zoneinfo(tz_name)
        local_day = center_utc.astimezone(tz).date()
        day_start = datetime.combine(
            local_day - timedelta(days=1), datetime.min.time(), tzinfo=tz
        ).astimezone(dt_timezone.utc)
        day_end = datetime.combine(
            local_day + timedelta(days=2), datetime.min.time(), tzinfo=tz
        ).astimezone(dt_timezone.utc)

        if not self.settings.google_shared_calendar_id:
            return self.repo.list_events(day_start, day_end)

        async def _fetch(token: str, _email: str, _name: str) -> List[EventResponse]:
            return await self.gcal.list_events(
                access_token=token,
                calendar_id=self.settings.google_shared_calendar_id,
                time_min=day_start,
                time_max=day_end,
            )

        fresh = await self._with_token_retry(
            user_email, allow_fallback_user=True, fn=_fetch
        )
        self.repo.sync_events(fresh, window_start=day_start, window_end=day_end)
        return self.repo.list_events(day_start, day_end)

    def _raise_conflict(
        self,
        title: str,
        actor_email: str,
        req_start_utc: datetime,
        req_end_utc: datetime,
        tz_name: str,
        existing_events: List[EventResponse],
        exclude_event_id: Optional[str] = None,
    ) -> None:
        conflicts = find_conflicts(
            candidate_start_utc=req_start_utc,
            candidate_end_utc=req_end_utc,
            existing_events=existing_events,
            target_timezone=tz_name,
            exclude_event_id=exclude_event_id,
        )
        if not conflicts:
            return

        alternatives = compute_alternative_slots(
            requested_start_utc=req_start_utc,
            requested_end_utc=req_end_utc,
            existing_events=existing_events,
            target_timezone=tz_name,
            work_start_hour=self.settings.workday_start_hour,
            work_end_hour=self.settings.workday_end_hour,
            min_slots=2,
            exclude_event_id=exclude_event_id,
        )

        primary = conflicts[0]
        conflict_range = format_human_slot(primary.start_utc, primary.end_utc, tz_name)
        msg = (
            f"Time slot overlaps with {primary.owner_name} ({primary.owner_email})'s "
            f"booking '{primary.title}' ({conflict_range})."
        )

        self.repo.add_conflict_log(
            ConflictLogEntry(
                id=str(uuid.uuid4()),
                attempted_by=actor_email,
                requested_title=title,
                requested_start_utc=req_start_utc,
                requested_end_utc=req_end_utc,
                conflicting_with_users=sorted({c.owner_email for c in conflicts}),
                suggested_slots=[s.label for s in alternatives],
                created_at=datetime.now(dt_timezone.utc),
            )
        )

        raise ConflictException(
            ConflictErrorResponse(
                message=msg,
                requested_start_local=format_local_iso(req_start_utc, tz_name),
                requested_end_local=format_local_iso(req_end_utc, tz_name),
                timezone=tz_name,
                conflicts=conflicts,
                alternative_slots=alternatives,
            )
        )

    async def create_event(
        self,
        req: EventCreateRequest,
        acting_user_email: Optional[str] = None,
        acting_user_name: Optional[str] = None,
    ) -> EventResponse:
        tz_name = req.timezone or self.settings.default_timezone
        start_utc = parse_datetime_to_utc(req.start_time, tz_name)
        end_utc = parse_datetime_to_utc(req.end_time, tz_name)
        if end_utc <= start_utc:
            raise ValueError("end_time must be strictly after start_time")

        actor_email = (acting_user_email or req.user_email or "").strip().lower()
        actor_name = acting_user_name or req.user_name or (
            actor_email.split("@")[0] if actor_email else ""
        )

        existing = await self._sync_day_window(start_utc, tz_name, actor_email or None)
        self._raise_conflict(
            title=req.title,
            actor_email=actor_email or "unknown",
            req_start_utc=start_utc,
            req_end_utc=end_utc,
            tz_name=tz_name,
            existing_events=existing,
        )

        if not self.settings.google_shared_calendar_id:
            now = datetime.now(dt_timezone.utc)
            ev_id = str(uuid.uuid4())
            created = EventResponse(
                id=ev_id,
                google_event_id=ev_id,
                title=req.title,
                description=req.description,
                start_time=start_utc,
                end_time=end_utc,
                timezone=tz_name,
                creator_email=actor_email or "local@example.com",
                creator_name=actor_name or "Local User",
                created_at=now,
                updated_at=now,
            )
            return self.repo.upsert_event(created)

        async def _create(token: str, resolved_email: str, resolved_name: str) -> EventResponse:
            return await self.gcal.create_event(
                access_token=token,
                calendar_id=self.settings.google_shared_calendar_id,
                title=req.title,
                start_utc=start_utc,
                end_utc=end_utc,
                tz_name=tz_name,
                description=req.description,
                creator_email=actor_email or resolved_email,
                creator_name=actor_name or resolved_name,
            )

        created = await self._with_token_retry(
            actor_email or None, allow_fallback_user=False, fn=_create
        )
        return self.repo.upsert_event(created)

    async def update_event(
        self,
        event_id: str,
        req: EventUpdateRequest,
        acting_user_email: Optional[str] = None,
        acting_user_name: Optional[str] = None,
    ) -> EventResponse:
        existing_event = self.repo.get_event(event_id)
        if not existing_event:
            # Attempt a refresh before declaring 404
            await self.list_events(user_email=acting_user_email or req.user_email)
            existing_event = self.repo.get_event(event_id)
        if not existing_event:
            raise NotFoundException(f"Event '{event_id}' not found")

        tz_name = req.timezone or existing_event.timezone or self.settings.default_timezone
        new_start_utc = (
            parse_datetime_to_utc(req.start_time, tz_name)
            if req.start_time
            else existing_event.start_time
        )
        new_end_utc = (
            parse_datetime_to_utc(req.end_time, tz_name)
            if req.end_time
            else existing_event.end_time
        )
        if new_end_utc <= new_start_utc:
            raise ValueError("end_time must be strictly after start_time")

        new_title = req.title if req.title is not None else existing_event.title
        new_description = (
            req.description if req.description is not None else existing_event.description
        )
        actor_email = (acting_user_email or req.user_email or existing_event.creator_email).lower()
        actor_name = (
            acting_user_name
            or req.user_name
            or existing_event.creator_name
            or actor_email.split("@")[0]
        )

        day_events = await self._sync_day_window(new_start_utc, tz_name, actor_email)
        self._raise_conflict(
            title=new_title,
            actor_email=actor_email,
            req_start_utc=new_start_utc,
            req_end_utc=new_end_utc,
            tz_name=tz_name,
            existing_events=day_events,
            exclude_event_id=existing_event.id,
        )

        if not self.settings.google_shared_calendar_id:
            updated = existing_event.model_copy(
                update={
                    "title": new_title,
                    "description": new_description,
                    "start_time": new_start_utc,
                    "end_time": new_end_utc,
                    "timezone": tz_name,
                    "updated_at": datetime.now(dt_timezone.utc),
                }
            )
            return self.repo.upsert_event(updated)

        async def _patch(token: str, resolved_email: str, resolved_name: str) -> EventResponse:
            return await self.gcal.patch_event(
                access_token=token,
                calendar_id=self.settings.google_shared_calendar_id,
                event_id=existing_event.google_event_id,
                title=new_title,
                start_utc=new_start_utc,
                end_utc=new_end_utc,
                tz_name=tz_name,
                description=new_description,
                creator_email=existing_event.creator_email or resolved_email,
                creator_name=existing_event.creator_name or resolved_name,
            )

        updated = await self._with_token_retry(
            actor_email, allow_fallback_user=True, fn=_patch
        )
        return self.repo.upsert_event(updated)

    async def delete_event(
        self,
        event_id: str,
        acting_user_email: Optional[str] = None,
    ) -> bool:
        existing_event = self.repo.get_event(event_id)
        if not existing_event:
            await self.list_events(user_email=acting_user_email)
            existing_event = self.repo.get_event(event_id)
        if not existing_event:
            raise NotFoundException(f"Event '{event_id}' not found")

        actor_email = (acting_user_email or existing_event.creator_email).lower()

        if self.settings.google_shared_calendar_id:
            async def _delete(token: str, _email: str, _name: str) -> None:
                await self.gcal.delete_event(
                    access_token=token,
                    calendar_id=self.settings.google_shared_calendar_id,
                    event_id=existing_event.google_event_id,
                )

            await self._with_token_retry(
                actor_email, allow_fallback_user=True, fn=_delete
            )

        return self.repo.delete_event(existing_event.id)
