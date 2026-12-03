from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class OAuthUserUpsertRequest(BaseModel):
    email: str
    name: str = ""
    picture: str = ""
    access_token: str = ""
    refresh_token: Optional[str] = None
    expires_at: Optional[int] = None


class UserPublic(BaseModel):
    email: str
    name: str = ""
    picture: str = ""
    has_refresh_token: bool = False
    updated_at: datetime


class EventCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=250)
    start_time: str = Field(..., description="ISO 8601 start datetime")
    end_time: str = Field(..., description="ISO 8601 end datetime")
    timezone: str = Field(default="Asia/Kolkata")
    description: str = Field(default="", max_length=4000)
    user_email: Optional[str] = None
    user_name: Optional[str] = None


class EventUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=250)
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    timezone: Optional[str] = None
    description: Optional[str] = Field(default=None, max_length=4000)
    user_email: Optional[str] = None
    user_name: Optional[str] = None


class EventResponse(BaseModel):
    id: str
    google_event_id: str
    title: str
    description: str = ""
    start_time: datetime
    end_time: datetime
    timezone: str = "Asia/Kolkata"
    creator_email: str
    creator_name: str = ""
    html_link: str = ""
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ConflictInfo(BaseModel):
    event_id: str
    title: str
    owner_email: str
    owner_name: str
    start_utc: datetime
    end_utc: datetime
    start_local: str
    end_local: str
    timezone: str


class AlternativeSlot(BaseModel):
    start_utc: datetime
    end_utc: datetime
    start_local: str
    end_local: str
    timezone: str
    label: str


class ConflictErrorResponse(BaseModel):
    error: str = "TIME_CONFLICT"
    message: str
    requested_start_local: str
    requested_end_local: str
    timezone: str
    conflicts: List[ConflictInfo]
    alternative_slots: List[AlternativeSlot]


class ConflictLogEntry(BaseModel):
    id: str
    attempted_by: str
    requested_title: str
    requested_start_utc: datetime
    requested_end_utc: datetime
    conflicting_with_users: List[str]
    suggested_slots: List[str]
    created_at: datetime
