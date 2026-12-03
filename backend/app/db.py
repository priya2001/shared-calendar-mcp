from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Protocol
import uuid

import certifi
from pymongo import ASCENDING, DESCENDING, MongoClient

from app.models import ConflictLogEntry, EventResponse, OAuthUserUpsertRequest, UserPublic


class CalendarRepository(Protocol):
    def upsert_user(self, payload: OAuthUserUpsertRequest) -> UserPublic: ...
    def get_user(self, email: str) -> Optional[Dict[str, Any]]: ...
    def get_any_token_user(self) -> Optional[Dict[str, Any]]: ...
    def list_users(self) -> List[UserPublic]: ...
    def sync_events(
        self,
        events: List[EventResponse],
        window_start: Optional[datetime] = None,
        window_end: Optional[datetime] = None,
    ) -> None: ...
    def upsert_event(self, event: EventResponse) -> EventResponse: ...
    def get_event(self, event_id: str) -> Optional[EventResponse]: ...
    def list_events(
        self,
        start_utc: Optional[datetime] = None,
        end_utc: Optional[datetime] = None,
    ) -> List[EventResponse]: ...
    def delete_event(self, event_id: str) -> bool: ...
    def add_conflict_log(self, log: ConflictLogEntry) -> ConflictLogEntry: ...
    def list_conflict_logs(self, limit: int = 25) -> List[ConflictLogEntry]: ...


class InMemoryCalendarRepository:
    """Thread-safe-enough in-memory store for local unit/integration tests."""

    def __init__(self) -> None:
        self.users: Dict[str, Dict[str, Any]] = {}
        self.events: Dict[str, EventResponse] = {}
        self.conflict_logs: List[ConflictLogEntry] = []

    def upsert_user(self, payload: OAuthUserUpsertRequest) -> UserPublic:
        email = payload.email.strip().lower()
        existing = self.users.get(email, {})
        now = datetime.now(timezone.utc)
        refresh_token = payload.refresh_token or existing.get("refresh_token")
        record = {
            "email": email,
            "name": payload.name or existing.get("name", ""),
            "picture": payload.picture or existing.get("picture", ""),
            "access_token": payload.access_token or existing.get("access_token", ""),
            "refresh_token": refresh_token,
            "expires_at": payload.expires_at or existing.get("expires_at"),
            "updated_at": now,
        }
        self.users[email] = record
        return UserPublic(
            email=record["email"],
            name=record["name"],
            picture=record["picture"],
            has_refresh_token=bool(record.get("refresh_token")),
            updated_at=now,
        )

    def get_user(self, email: str) -> Optional[Dict[str, Any]]:
        return self.users.get(email.strip().lower())

    def get_any_token_user(self) -> Optional[Dict[str, Any]]:
        for u in self.users.values():
            if u.get("refresh_token") or u.get("access_token"):
                return u
        return None

    def list_users(self) -> List[UserPublic]:
        return [
            UserPublic(
                email=u["email"],
                name=u.get("name", ""),
                picture=u.get("picture", ""),
                has_refresh_token=bool(u.get("refresh_token")),
                updated_at=u["updated_at"],
            )
            for u in self.users.values()
        ]

    def sync_events(
        self,
        events: List[EventResponse],
        window_start: Optional[datetime] = None,
        window_end: Optional[datetime] = None,
    ) -> None:
        incoming_ids = {e.id for e in events}
        # Remove events within the synced window that no longer exist in Google Calendar
        to_delete = []
        for ev_id, ev in self.events.items():
            if ev_id in incoming_ids:
                continue
            in_window = True
            if window_start and ev.end_time <= window_start:
                in_window = False
            if window_end and ev.start_time >= window_end:
                in_window = False
            if in_window:
                to_delete.append(ev_id)
        for ev_id in to_delete:
            del self.events[ev_id]

        for ev in events:
            existing = self.events.get(ev.id)
            if existing:
                # Preserve recorded creator metadata if Google didn't override it
                creator_email = ev.creator_email or existing.creator_email
                creator_name = ev.creator_name or existing.creator_name
                created_at = ev.created_at or existing.created_at
                self.events[ev.id] = ev.model_copy(
                    update={
                        "creator_email": creator_email,
                        "creator_name": creator_name,
                        "created_at": created_at,
                    }
                )
            else:
                self.events[ev.id] = ev

    def upsert_event(self, event: EventResponse) -> EventResponse:
        self.events[event.id] = event
        return event

    def get_event(self, event_id: str) -> Optional[EventResponse]:
        return self.events.get(event_id)

    def list_events(
        self,
        start_utc: Optional[datetime] = None,
        end_utc: Optional[datetime] = None,
    ) -> List[EventResponse]:
        items = list(self.events.values())
        if start_utc:
            items = [e for e in items if e.end_time > start_utc]
        if end_utc:
            items = [e for e in items if e.start_time < end_utc]
        items.sort(key=lambda e: e.start_time)
        return items

    def delete_event(self, event_id: str) -> bool:
        return self.events.pop(event_id, None) is not None

    def add_conflict_log(self, log: ConflictLogEntry) -> ConflictLogEntry:
        self.conflict_logs.insert(0, log)
        return log

    def list_conflict_logs(self, limit: int = 25) -> List[ConflictLogEntry]:
        return self.conflict_logs[:limit]


_mongo_client: Optional[MongoClient] = None


def _get_mongo_client(uri: str) -> MongoClient:
    global _mongo_client
    if _mongo_client is None:
        # tz_aware=True ensures MongoDB always returns UTC-aware datetimes
        _mongo_client = MongoClient(
            uri,
            tz_aware=True,
            tlsCAFile=certifi.where(),
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
        )
    return _mongo_client


class MongoCalendarRepository:
    def __init__(self, mongodb_uri: str, db_name: str = "shared_calendar") -> None:
        self._mongodb_uri = mongodb_uri
        self._db_name = db_name
        self._indexes_ensured = False

    def _collections(self):
        client = _get_mongo_client(self._mongodb_uri)
        db = client[self._db_name]
        users_col = db["users"]
        events_col = db["events"]
        conflicts_col = db["conflict_logs"]
        if not self._indexes_ensured:
            users_col.create_index([("email", ASCENDING)], unique=True)
            events_col.create_index([("id", ASCENDING)], unique=True)
            events_col.create_index([("start_time", ASCENDING), ("end_time", ASCENDING)])
            conflicts_col.create_index([("created_at", DESCENDING)])
            self._indexes_ensured = True
        return users_col, events_col, conflicts_col

    def upsert_user(self, payload: OAuthUserUpsertRequest) -> UserPublic:
        users_col, _, _ = self._collections()
        email = payload.email.strip().lower()
        existing = users_col.find_one({"email": email}) or {}
        now = datetime.now(timezone.utc)
        refresh_token = payload.refresh_token or existing.get("refresh_token")
        doc = {
            "email": email,
            "name": payload.name or existing.get("name", ""),
            "picture": payload.picture or existing.get("picture", ""),
            "access_token": payload.access_token or existing.get("access_token", ""),
            "refresh_token": refresh_token,
            "expires_at": payload.expires_at or existing.get("expires_at"),
            "updated_at": now,
        }
        users_col.update_one({"email": email}, {"$set": doc}, upsert=True)
        return UserPublic(
            email=doc["email"],
            name=doc["name"],
            picture=doc["picture"],
            has_refresh_token=bool(doc.get("refresh_token")),
            updated_at=now,
        )

    def get_user(self, email: str) -> Optional[Dict[str, Any]]:
        users_col, _, _ = self._collections()
        return users_col.find_one({"email": email.strip().lower()}, {"_id": 0})

    def get_any_token_user(self) -> Optional[Dict[str, Any]]:
        users_col, _, _ = self._collections()
        user = users_col.find_one(
            {"refresh_token": {"$exists": True, "$ne": None}},
            {"_id": 0},
        )
        if user:
            return user
        return users_col.find_one(
            {"access_token": {"$exists": True, "$ne": ""}},
            {"_id": 0},
        )

    def list_users(self) -> List[UserPublic]:
        users_col, _, _ = self._collections()
        docs = users_col.find({}, {"_id": 0})
        return [
            UserPublic(
                email=d["email"],
                name=d.get("name", ""),
                picture=d.get("picture", ""),
                has_refresh_token=bool(d.get("refresh_token")),
                updated_at=d.get("updated_at", datetime.now(timezone.utc)),
            )
            for d in docs
        ]

    def sync_events(
        self,
        events: List[EventResponse],
        window_start: Optional[datetime] = None,
        window_end: Optional[datetime] = None,
    ) -> None:
        _, events_col, _ = self._collections()
        incoming_ids = [e.id for e in events]
        delete_query: Dict[str, Any] = {"id": {"$nin": incoming_ids}}
        if window_start:
            delete_query["end_time"] = {"$gt": window_start}
        if window_end:
            delete_query["start_time"] = {"$lt": window_end}
        events_col.delete_many(delete_query)

        existing_map = {
            doc["id"]: doc
            for doc in events_col.find({"id": {"$in": incoming_ids}}, {"_id": 0})
        }
        for ev in events:
            existing = existing_map.get(ev.id)
            doc = ev.model_dump()
            if existing:
                doc["creator_email"] = ev.creator_email or existing.get("creator_email", "")
                doc["creator_name"] = ev.creator_name or existing.get("creator_name", "")
                doc["created_at"] = ev.created_at or existing.get("created_at")
            events_col.update_one({"id": ev.id}, {"$set": doc}, upsert=True)

    def upsert_event(self, event: EventResponse) -> EventResponse:
        _, events_col, _ = self._collections()
        events_col.update_one(
            {"id": event.id},
            {"$set": event.model_dump()},
            upsert=True,
        )
        return event

    def get_event(self, event_id: str) -> Optional[EventResponse]:
        _, events_col, _ = self._collections()
        doc = events_col.find_one({"id": event_id}, {"_id": 0})
        return EventResponse(**doc) if doc else None

    def list_events(
        self,
        start_utc: Optional[datetime] = None,
        end_utc: Optional[datetime] = None,
    ) -> List[EventResponse]:
        _, events_col, _ = self._collections()
        query: Dict[str, Any] = {}
        if start_utc:
            query["end_time"] = {"$gt": start_utc}
        if end_utc:
            query["start_time"] = {"$lt": end_utc}
        docs = events_col.find(query, {"_id": 0}).sort("start_time", ASCENDING)
        return [EventResponse(**d) for d in docs]

    def delete_event(self, event_id: str) -> bool:
        _, events_col, _ = self._collections()
        res = events_col.delete_one({"id": event_id})
        return res.deleted_count > 0

    def add_conflict_log(self, log: ConflictLogEntry) -> ConflictLogEntry:
        _, _, conflicts_col = self._collections()
        doc = log.model_dump()
        if not doc.get("id"):
            doc["id"] = str(uuid.uuid4())
        conflicts_col.insert_one(doc)
        return ConflictLogEntry(**doc)

    def list_conflict_logs(self, limit: int = 25) -> List[ConflictLogEntry]:
        _, _, conflicts_col = self._collections()
        docs = (
            conflicts_col.find({}, {"_id": 0})
            .sort("created_at", DESCENDING)
            .limit(limit)
        )
        return [ConflictLogEntry(**d) for d in docs]
