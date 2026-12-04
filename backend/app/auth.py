from __future__ import annotations

from contextvars import ContextVar
import hmac
from typing import Optional

from fastapi import Depends, Header, HTTPException, status

from app.config import Settings, get_settings
from app.mcp_oauth import verify_mcp_oauth_access_token

# ContextVar populated by the /mcp ASGI auth middleware so MCP tools know which user
# owns a user-scoped bearer token.
mcp_authenticated_user_email: ContextVar[Optional[str]] = ContextVar(
    "mcp_authenticated_user_email", default=None
)


def _constant_time_eq(a: str, b: str) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def resolve_token_identity(token: str, settings: Settings) -> Optional[tuple[str, Optional[str]]]:
    """Validate a bearer token and return (auth_kind, bound_user_email_or_none), or None."""
    if not token:
        return None

    for configured_token, bound_email in settings.mcp_user_tokens.items():
        if _constant_time_eq(token, configured_token):
            return ("mcp_user_token", bound_email)

    if settings.mcp_bearer_token and _constant_time_eq(token, settings.mcp_bearer_token):
        return ("mcp_bearer", None)

    if settings.backend_internal_api_key and _constant_time_eq(
        token, settings.backend_internal_api_key
    ):
        return ("internal_api_key", None)

    oauth_email = verify_mcp_oauth_access_token(token, settings)
    if oauth_email:
        return ("mcp_oauth", oauth_email)

    return None


def require_api_auth(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
    x_user_email: Optional[str] = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> Optional[str]:
    """Authenticate REST API requests via Bearer token or X-API-Key.

    If neither `mcp_bearer_token`, `mcp_user_tokens_json`, nor `backend_internal_api_key`
    is configured (e.g. local quickstart without auth), falls back to allowing local access.
    In production, configure at least `BACKEND_INTERNAL_API_KEY` and `MCP_BEARER_TOKEN`.
    """
    any_secret_configured = bool(
        settings.mcp_bearer_token
        or settings.mcp_user_tokens
        or settings.backend_internal_api_key
    )

    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif x_api_key:
        token = x_api_key.strip()

    if any_secret_configured:
        resolved = resolve_token_identity(token, settings)
        if not resolved:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing API credentials",
            )
        _, bound_email = resolved
        if bound_email:
            return bound_email

    return x_user_email.strip().lower() if x_user_email else None
