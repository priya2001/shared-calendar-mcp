from __future__ import annotations

from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.auth import require_api_auth
from app.config import Settings, get_settings
from app.db import CalendarRepository, InMemoryCalendarRepository, MongoCalendarRepository
from app.google_calendar import GoogleCalendarClient, GoogleCalendarError
from app.mcp_oauth import create_mcp_oauth_router
from app.mcp_server import build_mcp_server, build_secured_mcp_asgi
from app.models import (
    ConflictErrorResponse,
    ConflictLogEntry,
    EventCreateRequest,
    EventResponse,
    EventUpdateRequest,
    OAuthUserUpsertRequest,
    UserPublic,
)
from app.service import CalendarSyncService, ConflictException, NotFoundException


def create_app(
    custom_settings: Optional[Settings] = None,
    custom_repo: Optional[CalendarRepository] = None,
    custom_gcal: Optional[GoogleCalendarClient] = None,
) -> FastAPI:
    settings = custom_settings or get_settings()

    if custom_repo is not None:
        repo: CalendarRepository = custom_repo
    elif settings.mongodb_uri.strip():
        repo = MongoCalendarRepository(
            mongodb_uri=settings.mongodb_uri,
            db_name=settings.mongodb_db_name,
        )
    else:
        repo = InMemoryCalendarRepository()

    gcal = custom_gcal or GoogleCalendarClient(
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        default_timezone=settings.default_timezone,
    )
    service = CalendarSyncService(repo=repo, gcal=gcal, settings=settings)

    mcp_server = build_mcp_server(
        service_getter=lambda: service,
        settings_getter=lambda: settings,
    )
    secured_mcp_asgi = build_secured_mcp_asgi(
        mcp_server=mcp_server,
        settings_getter=lambda: settings,
        service_getter=lambda: service,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with mcp_server.session_manager.run():
            yield

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        lifespan=lifespan,
    )
    app.dependency_overrides[get_settings] = lambda: settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(ConflictException)
    async def conflict_exception_handler(_request, exc: ConflictException):
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=exc.payload.model_dump(mode="json"),
        )

    @app.exception_handler(NotFoundException)
    async def not_found_exception_handler(_request, exc: NotFoundException):
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"error": "NOT_FOUND", "message": str(exc)},
        )

    @app.exception_handler(GoogleCalendarError)
    async def google_error_handler(_request, exc: GoogleCalendarError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": "GOOGLE_CALENDAR_ERROR", "message": str(exc)},
        )

    @app.exception_handler(ValueError)
    async def value_error_handler(_request, exc: ValueError):
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"error": "VALIDATION_ERROR", "message": str(exc)},
        )

    @app.get("/")
    async def root_info():
        return {
            "service": settings.app_name,
            "status": "ok",
            "health": "/health",
            "mcp": "/mcp",
        }

    @app.get("/health")
    async def health_check():
        return {
            "status": "ok",
            "db": "mongodb" if isinstance(repo, MongoCalendarRepository) else "in_memory",
            "shared_calendar_configured": bool(settings.google_shared_calendar_id),
            "mcp_endpoint": "/mcp",
        }

    @app.post("/auth/sync-user", response_model=UserPublic)
    async def sync_oauth_user(
        payload: OAuthUserUpsertRequest,
        _actor: Optional[str] = Depends(require_api_auth),
    ):
        return repo.upsert_user(payload)

    @app.get("/users", response_model=List[UserPublic])
    async def list_users(
        _actor: Optional[str] = Depends(require_api_auth),
    ):
        return repo.list_users()

    @app.get("/events", response_model=List[EventResponse])
    async def get_events(
        start_time: Optional[str] = Query(default=None),
        end_time: Optional[str] = Query(default=None),
        timezone: Optional[str] = Query(default=None),
        user_email: Optional[str] = Query(default=None),
        actor_email: Optional[str] = Depends(require_api_auth),
    ):
        return await service.list_events(
            start_time=start_time,
            end_time=end_time,
            timezone=timezone,
            user_email=actor_email or user_email,
        )

    @app.post(
        "/events",
        response_model=EventResponse,
        status_code=status.HTTP_201_CREATED,
        responses={409: {"model": ConflictErrorResponse}},
    )
    async def create_event(
        payload: EventCreateRequest,
        actor_email: Optional[str] = Depends(require_api_auth),
    ):
        return await service.create_event(
            payload,
            acting_user_email=actor_email or payload.user_email,
            acting_user_name=payload.user_name,
        )

    @app.patch(
        "/events/{event_id}",
        response_model=EventResponse,
        responses={409: {"model": ConflictErrorResponse}},
    )
    async def patch_event(
        event_id: str,
        payload: EventUpdateRequest,
        actor_email: Optional[str] = Depends(require_api_auth),
    ):
        return await service.update_event(
            event_id=event_id,
            req=payload,
            acting_user_email=actor_email or payload.user_email,
            acting_user_name=payload.user_name,
        )

    @app.delete("/events/{event_id}")
    async def delete_event(
        event_id: str,
        user_email: Optional[str] = Query(default=None),
        actor_email: Optional[str] = Depends(require_api_auth),
    ):
        deleted = await service.delete_event(
            event_id=event_id,
            acting_user_email=actor_email or user_email,
        )
        if not deleted:
            raise HTTPException(status_code=404, detail="Event not found")
        return {"status": "deleted", "id": event_id}

    @app.get("/conflicts", response_model=List[ConflictLogEntry])
    async def list_conflicts(
        limit: int = Query(default=25, ge=1, le=100),
        _actor: Optional[str] = Depends(require_api_auth),
    ):
        return repo.list_conflict_logs(limit=limit)

    app.include_router(
        create_mcp_oauth_router(
            settings_getter=lambda: settings,
            repo_getter=lambda: repo,
        )
    )

    # Mount the secured stateless Streamable HTTP MCP server at root so POST /mcp
    # matches directly without trailing-slash 307 redirects.
    app.mount("/", secured_mcp_asgi)
    return app


app = create_app()
