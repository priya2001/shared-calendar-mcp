from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
import json
from typing import Any, Callable, Dict, List, Optional

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.auth import mcp_authenticated_user_email, resolve_token_identity
from app.config import Settings
from app.mcp_oauth import get_public_base_url_from_scope
from app.conflict_engine import (
    compute_alternative_slots,
    format_human_slot,
    format_local_iso,
    get_zoneinfo,
    parse_datetime_to_utc,
)
from app.models import EventCreateRequest, EventResponse, EventUpdateRequest
from app.service import CalendarSyncService, ConflictException, NotFoundException


def _serialize_event(ev: EventResponse, tz_name: str) -> Dict[str, Any]:
    return {
        "id": ev.id,
        "title": ev.title,
        "description": ev.description,
        "start_local": format_local_iso(ev.start_time, tz_name),
        "end_local": format_local_iso(ev.end_time, tz_name),
        "human_time": format_human_slot(ev.start_time, ev.end_time, tz_name),
        "timezone": tz_name,
        "creator_email": ev.creator_email,
        "creator_name": ev.creator_name,
        "html_link": ev.html_link,
    }


def _match_events_by_title(
    events: List[EventResponse],
    match_title: str,
    date_hint: str = "",
    tz_name: str = "Asia/Kolkata",
) -> List[EventResponse]:
    needle = match_title.strip().lower()
    exact = [e for e in events if e.title.strip().lower() == needle]
    candidates = exact if exact else [e for e in events if needle in e.title.lower()]

    if date_hint and candidates:
        hint_date = parse_datetime_to_utc(
            date_hint if "T" in date_hint else f"{date_hint}T00:00:00",
            tz_name,
        ).astimezone(get_zoneinfo(tz_name)).date()
        tz = get_zoneinfo(tz_name)
        dated = [e for e in candidates if e.start_time.astimezone(tz).date() == hint_date]
        if dated:
            candidates = dated

    return candidates


def build_mcp_server(
    service_getter: Callable[[], CalendarSyncService],
    settings_getter: Callable[[], Settings],
) -> MCPServer:
    mcp = MCPServer(
        name="shared-google-calendar",
        title="Shared Google Calendar & Conflict Resolver",
        instructions=(
            "Manage a multi-user shared Google Calendar with real-time conflict detection "
            "and working-hours alternative slot recommendations. Always clarify the acting "
            "user_email when creating/editing/deleting if not bound to the API key, and when "
            "a TIME_CONFLICT occurs, tell the user who owns the conflicting slot and offer "
            "the alternative slots returned by the backend."
        ),
    )

    def _resolve_actor(user_email: str) -> Optional[str]:
        bound = mcp_authenticated_user_email.get()
        if bound:
            return bound
        cleaned = user_email.strip().lower()
        if cleaned:
            return cleaned
        default_email = settings_getter().default_mcp_user_email.strip().lower()
        return default_email or None

    @mcp.tool()
    async def list_events(
        start_date: str = "",
        end_date: str = "",
        timezone: str = "Asia/Kolkata",
        user_email: str = "",
    ) -> str:
        """List events on the shared Google Calendar.

        Args:
            start_date: Optional ISO date or datetime (e.g. '2026-12-04' or '2026-12-04T00:00:00+05:30').
            end_date: Optional ISO date or datetime.
            timezone: IANA timezone name (default 'Asia/Kolkata').
            user_email: Optional Gmail address of the acting user.
        """
        service = service_getter()
        actor = _resolve_actor(user_email)
        tz = get_zoneinfo(timezone)

        start_iso = start_date.strip()
        end_iso = end_date.strip()
        if start_iso and "T" not in start_iso:
            start_iso = f"{start_iso}T00:00:00"
        if end_iso and "T" not in end_iso:
            end_iso = f"{end_iso}T23:59:59"

        events = await service.list_events(
            start_time=start_iso or None,
            end_time=end_iso or None,
            timezone=timezone,
            user_email=actor,
        )
        return json.dumps(
            {
                "count": len(events),
                "timezone": timezone,
                "events": [_serialize_event(ev, timezone) for ev in events],
            },
            indent=2,
        )

    @mcp.tool()
    async def create_event(
        title: str,
        start_time: str,
        end_time: str,
        timezone: str = "Asia/Kolkata",
        user_email: str = "",
        description: str = "",
    ) -> str:
        """Create a new event on the shared Google Calendar with real-time conflict checking.

        Args:
            title: Event title.
            start_time: ISO 8601 start datetime (e.g. '2026-12-04T15:00:00+05:30').
            end_time: ISO 8601 end datetime (e.g. '2026-12-04T16:00:00+05:30').
            timezone: IANA timezone name (default 'Asia/Kolkata').
            user_email: Gmail address of the user creating the event (e.g. User A or User B).
            description: Optional event description.
        """
        service = service_getter()
        actor = _resolve_actor(user_email)
        try:
            created = await service.create_event(
                EventCreateRequest(
                    title=title,
                    start_time=start_time,
                    end_time=end_time,
                    timezone=timezone,
                    description=description,
                    user_email=actor,
                ),
                acting_user_email=actor,
            )
            return json.dumps(
                {
                    "status": "created",
                    "event": _serialize_event(created, timezone),
                },
                indent=2,
            )
        except ConflictException as exc:
            return json.dumps(
                {
                    "status": "conflict",
                    "conflict_details": exc.payload.model_dump(mode="json"),
                },
                indent=2,
            )

    @mcp.tool()
    async def update_event(
        event_id: str = "",
        match_title: str = "",
        new_title: str = "",
        new_start_time: str = "",
        new_end_time: str = "",
        timezone: str = "Asia/Kolkata",
        user_email: str = "",
        new_description: str = "",
    ) -> str:
        """Edit or reschedule an existing event by event_id or match_title, with conflict checking.

        Args:
            event_id: Exact event ID (optional if match_title is provided).
            match_title: Title (or partial title) to locate the event if event_id is omitted.
            new_title: Updated title (optional).
            new_start_time: Updated ISO 8601 start datetime (optional).
            new_end_time: Updated ISO 8601 end datetime (optional).
            timezone: IANA timezone name (default 'Asia/Kolkata').
            user_email: Gmail address of the acting user.
            new_description: Updated description (optional).
        """
        service = service_getter()
        actor = _resolve_actor(user_email)
        target_id = event_id.strip()

        if not target_id:
            if not match_title.strip():
                return json.dumps(
                    {"status": "error", "message": "Provide either event_id or match_title."}
                )
            events = await service.list_events(timezone=timezone, user_email=actor)
            matches = _match_events_by_title(events, match_title, tz_name=timezone)
            if not matches:
                return json.dumps(
                    {
                        "status": "not_found",
                        "message": f"No event matching '{match_title}' was found.",
                    }
                )
            if len(matches) > 1:
                return json.dumps(
                    {
                        "status": "ambiguous",
                        "message": "Multiple events matched. Ask the user which one to update.",
                        "candidates": [_serialize_event(m, timezone) for m in matches],
                    },
                    indent=2,
                )
            target_id = matches[0].id

        try:
            updated = await service.update_event(
                event_id=target_id,
                req=EventUpdateRequest(
                    title=new_title.strip() or None,
                    start_time=new_start_time.strip() or None,
                    end_time=new_end_time.strip() or None,
                    timezone=timezone,
                    description=new_description if new_description != "" else None,
                    user_email=actor,
                ),
                acting_user_email=actor,
            )
            return json.dumps(
                {
                    "status": "updated",
                    "event": _serialize_event(updated, timezone),
                },
                indent=2,
            )
        except ConflictException as exc:
            return json.dumps(
                {
                    "status": "conflict",
                    "conflict_details": exc.payload.model_dump(mode="json"),
                },
                indent=2,
            )
        except NotFoundException as exc:
            return json.dumps({"status": "not_found", "message": str(exc)})

    @mcp.tool()
    async def delete_event(
        event_id: str = "",
        match_title: str = "",
        date_hint: str = "",
        timezone: str = "Asia/Kolkata",
        user_email: str = "",
    ) -> str:
        """Remove an event from the shared Google Calendar by event_id or match_title.

        Args:
            event_id: Exact event ID (optional if match_title is provided).
            match_title: Title (or partial title) to locate the event if event_id is omitted.
            date_hint: Optional YYYY-MM-DD hint to disambiguate recurring/duplicate titles.
            timezone: IANA timezone name (default 'Asia/Kolkata').
            user_email: Gmail address of the acting user.
        """
        service = service_getter()
        actor = _resolve_actor(user_email)
        target_id = event_id.strip()
        deleted_title = ""

        if not target_id:
            if not match_title.strip():
                return json.dumps(
                    {"status": "error", "message": "Provide either event_id or match_title."}
                )
            events = await service.list_events(timezone=timezone, user_email=actor)
            matches = _match_events_by_title(
                events, match_title, date_hint=date_hint, tz_name=timezone
            )
            if not matches:
                return json.dumps(
                    {
                        "status": "not_found",
                        "message": f"No event matching '{match_title}' was found.",
                    }
                )
            if len(matches) > 1:
                return json.dumps(
                    {
                        "status": "ambiguous",
                        "message": "Multiple events matched. Ask the user which one to remove.",
                        "candidates": [_serialize_event(m, timezone) for m in matches],
                    },
                    indent=2,
                )
            target_id = matches[0].id
            deleted_title = matches[0].title

        try:
            await service.delete_event(target_id, acting_user_email=actor)
            return json.dumps(
                {
                    "status": "deleted",
                    "event_id": target_id,
                    "title": deleted_title,
                },
                indent=2,
            )
        except NotFoundException as exc:
            return json.dumps({"status": "not_found", "message": str(exc)})

    @mcp.tool()
    async def find_free_slots(
        date: str,
        duration_minutes: int = 60,
        timezone: str = "Asia/Kolkata",
        user_email: str = "",
    ) -> str:
        """Find available open slots on a specific date within working hours.

        Args:
            date: Date in YYYY-MM-DD format (e.g. '2026-12-04').
            duration_minutes: Desired meeting length in minutes (default 60).
            timezone: IANA timezone name (default 'Asia/Kolkata').
            user_email: Optional acting user email.
        """
        service = service_getter()
        settings = settings_getter()
        actor = _resolve_actor(user_email)
        tz = get_zoneinfo(timezone)

        day_start = parse_datetime_to_utc(f"{date.strip()}T{settings.workday_start_hour:02d}:00:00", timezone)
        req_end = day_start + timedelta(minutes=duration_minutes)
        day_window_start = datetime.combine(
            day_start.astimezone(tz).date(), datetime.min.time(), tzinfo=tz
        ).astimezone(dt_timezone.utc)
        day_window_end = day_window_start + timedelta(days=2)

        events = await service.list_events(
            start_time=day_window_start.isoformat(),
            end_time=day_window_end.isoformat(),
            timezone=timezone,
            user_email=actor,
        )
        slots = compute_alternative_slots(
            requested_start_utc=day_start,
            requested_end_utc=req_end,
            existing_events=events,
            target_timezone=timezone,
            work_start_hour=settings.workday_start_hour,
            work_end_hour=settings.workday_end_hour,
            min_slots=3,
        )
        return json.dumps(
            {
                "date": date,
                "duration_minutes": duration_minutes,
                "timezone": timezone,
                "available_slots": [s.model_dump(mode="json") for s in slots],
            },
            indent=2,
        )

    return mcp


class MCPBearerAuthMiddleware:
    """ASGI wrapper enforcing Bearer token authentication on the /mcp endpoint.

    Also provides a stateless per-request fallback if the ASGI host (e.g. a
    serverless adapter) invokes requests without running FastAPI's lifespan.
    """

    def __init__(
        self,
        app: ASGIApp,
        settings_getter: Callable[[], Settings],
        mcp_server: MCPServer,
        fallback_factory: Optional[Callable[[], tuple[MCPServer, ASGIApp]]] = None,
    ) -> None:
        self.app = app
        self.settings_getter = settings_getter
        self.mcp_server = mcp_server
        self.fallback_factory = fallback_factory

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        settings = self.settings_getter()
        auth_required = bool(
            settings.mcp_bearer_token
            or settings.mcp_user_tokens
            or settings.google_client_id
        )
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        raw_auth = headers.get(b"authorization", b"").decode("latin1")
        token = raw_auth[7:].strip() if raw_auth.lower().startswith("bearer ") else ""
        header_user = headers.get(b"x-user-email", b"").decode("latin1").strip().lower()

        bound_email: Optional[str] = header_user or None
        if auth_required:
            resolved = resolve_token_identity(token, settings)
            if not resolved:
                base_url = get_public_base_url_from_scope(scope)
                resp = JSONResponse(
                    {"error": "unauthorized", "message": "Authentication required"},
                    status_code=401,
                    headers={
                        "WWW-Authenticate": (
                            f'Bearer resource_metadata="{base_url}/.well-known/oauth-protected-resource"'
                        )
                    },
                )
                await resp(scope, receive, send)
                return
            if resolved[1]:
                bound_email = resolved[1]

        ctx_token = mcp_authenticated_user_email.set(bound_email)
        try:
            task_group = getattr(self.mcp_server.session_manager, "_task_group", None)
            if task_group is not None or self.fallback_factory is None:
                await self.app(scope, receive, send)
            else:
                fresh_server, fresh_app = self.fallback_factory()
                async with fresh_server.session_manager.run():
                    await fresh_app(scope, receive, send)
        finally:
            mcp_authenticated_user_email.reset(ctx_token)


def _make_mcp_starlette_app(mcp_server: MCPServer) -> ASGIApp:
    return mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )


def build_secured_mcp_asgi(
    mcp_server: MCPServer,
    settings_getter: Callable[[], Settings],
    service_getter: Optional[Callable[[], CalendarSyncService]] = None,
) -> ASGIApp:
    starlette_app = _make_mcp_starlette_app(mcp_server)

    def _fallback_factory() -> tuple[MCPServer, ASGIApp]:
        assert service_getter is not None
        fresh = build_mcp_server(service_getter=service_getter, settings_getter=settings_getter)
        return fresh, _make_mcp_starlette_app(fresh)

    return MCPBearerAuthMiddleware(
        starlette_app,
        settings_getter=settings_getter,
        mcp_server=mcp_server,
        fallback_factory=_fallback_factory if service_getter is not None else None,
    )
