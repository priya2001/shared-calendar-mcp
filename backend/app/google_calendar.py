from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx

from app.conflict_engine import get_zoneinfo, parse_datetime_to_utc
from app.models import EventResponse

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_CALENDAR_BASE = "https://www.googleapis.com/calendar/v3"


class GoogleCalendarError(Exception):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class GoogleCalendarClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        default_timezone: str = "Asia/Kolkata",
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.default_timezone = default_timezone

    async def refresh_access_token(self, refresh_token: str) -> Dict[str, Any]:
        if not self.client_id or not self.client_secret:
            raise GoogleCalendarError(
                "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be configured",
                status_code=500,
            )
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        if resp.status_code != 200:
            raise GoogleCalendarError(
                f"Failed to refresh Google OAuth token: {resp.text}",
                status_code=401,
            )
        return resp.json()

    def parse_google_event(
        self, item: Dict[str, Any], fallback_tz: Optional[str] = None
    ) -> Optional[EventResponse]:
        if item.get("status") == "cancelled":
            return None

        start_obj = item.get("start", {})
        end_obj = item.get("end", {})
        tz_name = (
            start_obj.get("timeZone")
            or item.get("extendedProperties", {}).get("shared", {}).get("appTimezone")
            or fallback_tz
            or self.default_timezone
        )

        if "dateTime" in start_obj and "dateTime" in end_obj:
            start_utc = parse_datetime_to_utc(start_obj["dateTime"], tz_name)
            end_utc = parse_datetime_to_utc(end_obj["dateTime"], tz_name)
        elif "date" in start_obj and "date" in end_obj:
            tz = get_zoneinfo(tz_name)
            start_d = datetime.fromisoformat(start_obj["date"]).date()
            end_d = datetime.fromisoformat(end_obj["date"]).date()
            start_utc = datetime.combine(start_d, time(0, 0), tzinfo=tz).astimezone(
                timezone.utc
            )
            end_utc = datetime.combine(end_d, time(0, 0), tzinfo=tz).astimezone(
                timezone.utc
            )
            if end_utc <= start_utc:
                end_utc = start_utc + timedelta(days=1)
        else:
            return None

        shared_props = item.get("extendedProperties", {}).get("shared", {})
        creator = item.get("creator", {}) or item.get("organizer", {}) or {}
        creator_email = (
            shared_props.get("creatorEmail")
            or creator.get("email")
            or "unknown@google.com"
        ).lower()
        creator_name = (
            shared_props.get("creatorName")
            or creator.get("displayName")
            or creator_email.split("@")[0]
        )

        created_at = (
            parse_datetime_to_utc(item["created"], "UTC") if item.get("created") else None
        )
        updated_at = (
            parse_datetime_to_utc(item["updated"], "UTC") if item.get("updated") else None
        )

        event_id = item["id"]
        return EventResponse(
            id=event_id,
            google_event_id=event_id,
            title=item.get("summary") or "(Untitled Event)",
            description=item.get("description") or "",
            start_time=start_utc,
            end_time=end_utc,
            timezone=tz_name,
            creator_email=creator_email,
            creator_name=creator_name,
            html_link=item.get("htmlLink") or "",
            created_at=created_at,
            updated_at=updated_at,
        )

    async def list_events(
        self,
        access_token: str,
        calendar_id: str,
        time_min: Optional[datetime] = None,
        time_max: Optional[datetime] = None,
    ) -> List[EventResponse]:
        encoded_cal = quote(calendar_id, safe="")
        url = f"{GOOGLE_CALENDAR_BASE}/calendars/{encoded_cal}/events"
        headers = {"Authorization": f"Bearer {access_token}"}

        events: List[EventResponse] = []
        page_token: Optional[str] = None
        async with httpx.AsyncClient(timeout=20.0) as client:
            while True:
                params: Dict[str, Any] = {
                    "singleEvents": "true",
                    "orderBy": "startTime",
                    "maxResults": 250,
                }
                if time_min:
                    params["timeMin"] = time_min.astimezone(timezone.utc).isoformat()
                if time_max:
                    params["timeMax"] = time_max.astimezone(timezone.utc).isoformat()
                if page_token:
                    params["pageToken"] = page_token

                resp = await client.get(url, headers=headers, params=params)
                if resp.status_code == 401:
                    raise GoogleCalendarError("Google access token expired or invalid", 401)
                if resp.status_code >= 400:
                    raise GoogleCalendarError(
                        f"Google Calendar list_events failed ({resp.status_code}): {resp.text}",
                        resp.status_code,
                    )
                data = resp.json()
                cal_tz = data.get("timeZone") or self.default_timezone
                for item in data.get("items", []):
                    parsed = self.parse_google_event(item, fallback_tz=cal_tz)
                    if parsed:
                        events.append(parsed)
                page_token = data.get("nextPageToken")
                if not page_token:
                    break

        return events

    async def create_event(
        self,
        access_token: str,
        calendar_id: str,
        title: str,
        start_utc: datetime,
        end_utc: datetime,
        tz_name: str,
        description: str,
        creator_email: str,
        creator_name: str,
    ) -> EventResponse:
        encoded_cal = quote(calendar_id, safe="")
        url = f"{GOOGLE_CALENDAR_BASE}/calendars/{encoded_cal}/events"
        tz = get_zoneinfo(tz_name)
        body = {
            "summary": title,
            "description": description,
            "start": {
                "dateTime": start_utc.astimezone(tz).isoformat(),
                "timeZone": tz_name,
            },
            "end": {
                "dateTime": end_utc.astimezone(tz).isoformat(),
                "timeZone": tz_name,
            },
            "extendedProperties": {
                "shared": {
                    "creatorEmail": creator_email.lower(),
                    "creatorName": creator_name,
                    "appTimezone": tz_name,
                }
            },
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                url,
                headers={"Authorization": f"Bearer {access_token}"},
                json=body,
            )
        if resp.status_code == 401:
            raise GoogleCalendarError("Google access token expired or invalid", 401)
        if resp.status_code >= 400:
            raise GoogleCalendarError(
                f"Google Calendar create_event failed ({resp.status_code}): {resp.text}",
                resp.status_code,
            )
        parsed = self.parse_google_event(resp.json(), fallback_tz=tz_name)
        if not parsed:
            raise GoogleCalendarError("Failed to parse created Google Calendar event", 502)
        return parsed

    async def patch_event(
        self,
        access_token: str,
        calendar_id: str,
        event_id: str,
        title: str,
        start_utc: datetime,
        end_utc: datetime,
        tz_name: str,
        description: str,
        creator_email: str,
        creator_name: str,
    ) -> EventResponse:
        encoded_cal = quote(calendar_id, safe="")
        encoded_ev = quote(event_id, safe="")
        url = f"{GOOGLE_CALENDAR_BASE}/calendars/{encoded_cal}/events/{encoded_ev}"
        tz = get_zoneinfo(tz_name)
        body = {
            "summary": title,
            "description": description,
            "start": {
                "dateTime": start_utc.astimezone(tz).isoformat(),
                "timeZone": tz_name,
            },
            "end": {
                "dateTime": end_utc.astimezone(tz).isoformat(),
                "timeZone": tz_name,
            },
            "extendedProperties": {
                "shared": {
                    "creatorEmail": creator_email.lower(),
                    "creatorName": creator_name,
                    "appTimezone": tz_name,
                }
            },
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.patch(
                url,
                headers={"Authorization": f"Bearer {access_token}"},
                json=body,
            )
        if resp.status_code == 401:
            raise GoogleCalendarError("Google access token expired or invalid", 401)
        if resp.status_code >= 400:
            raise GoogleCalendarError(
                f"Google Calendar patch_event failed ({resp.status_code}): {resp.text}",
                resp.status_code,
            )
        parsed = self.parse_google_event(resp.json(), fallback_tz=tz_name)
        if not parsed:
            raise GoogleCalendarError("Failed to parse updated Google Calendar event", 502)
        return parsed

    async def delete_event(
        self,
        access_token: str,
        calendar_id: str,
        event_id: str,
    ) -> None:
        encoded_cal = quote(calendar_id, safe="")
        encoded_ev = quote(event_id, safe="")
        url = f"{GOOGLE_CALENDAR_BASE}/calendars/{encoded_cal}/events/{encoded_ev}"
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.delete(
                url,
                headers={"Authorization": f"Bearer {access_token}"},
            )
        if resp.status_code == 401:
            raise GoogleCalendarError("Google access token expired or invalid", 401)
        # 404 or 410 means already deleted on Google Calendar
        if resp.status_code in (200, 204, 404, 410):
            return
        raise GoogleCalendarError(
            f"Google Calendar delete_event failed ({resp.status_code}): {resp.text}",
            resp.status_code,
        )
