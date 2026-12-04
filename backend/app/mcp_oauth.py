from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import time
from typing import Any, Dict, Optional
from urllib.parse import urlencode, urlparse
import uuid

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
import httpx
import jwt

from app.config import Settings
from app.db import CalendarRepository
from app.models import OAuthUserUpsertRequest

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_SCOPES = (
    "openid email profile "
    "https://www.googleapis.com/auth/calendar.events "
    "https://www.googleapis.com/auth/calendar.readonly"
)


def get_signing_key(settings: Settings) -> bytes:
    seed = (
        settings.backend_internal_api_key
        or settings.mcp_bearer_token
        or settings.google_client_secret
        or "local-dev-insecure-seed"
    )
    return hashlib.sha256(seed.encode("utf-8")).digest()


def get_public_base_url(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}".rstrip("/")


def get_public_base_url_from_scope(scope: Dict[str, Any]) -> str:
    headers = {k.lower(): v for k, v in scope.get("headers", [])}
    proto = headers.get(b"x-forwarded-proto", b"").decode("latin1") or scope.get("scheme", "https")
    host = (
        headers.get(b"x-forwarded-host", b"").decode("latin1")
        or headers.get(b"host", b"").decode("latin1")
    )
    if not host:
        server = scope.get("server")
        if server:
            host = f"{server[0]}:{server[1]}"
    return f"{proto}://{host}".rstrip("/")


def _is_valid_redirect_uri(uri: str) -> bool:
    parsed = urlparse(uri)
    if parsed.scheme == "https" and parsed.netloc:
        return True
    if parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1"):
        return True
    return False


def _pkce_s256_matches(code_verifier: str, code_challenge: str) -> bool:
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(computed, code_challenge)


def _encode_jwt(payload: Dict[str, Any], settings: Settings, ttl_seconds: int) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        **payload,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    return jwt.encode(claims, get_signing_key(settings), algorithm="HS256")


def _decode_jwt(token: str, settings: Settings, expected_type: str) -> Optional[Dict[str, Any]]:
    try:
        data = jwt.decode(token, get_signing_key(settings), algorithms=["HS256"])
        if data.get("typ") != expected_type:
            return None
        return data
    except jwt.PyJWTError:
        return None


def verify_mcp_oauth_access_token(token: str, settings: Settings) -> Optional[str]:
    claims = _decode_jwt(token, settings, expected_type="mcp_oauth_access")
    if not claims:
        return None
    sub = claims.get("sub")
    return str(sub).strip().lower() if sub else None


def mint_mcp_oauth_tokens(email: str, settings: Settings, scope: str = "calendar") -> Dict[str, Any]:
    access_token = _encode_jwt(
        {"typ": "mcp_oauth_access", "sub": email.lower(), "scope": scope},
        settings,
        ttl_seconds=3600,
    )
    refresh_token = _encode_jwt(
        {"typ": "mcp_oauth_refresh", "sub": email.lower(), "scope": scope},
        settings,
        ttl_seconds=30 * 24 * 3600,
    )
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": 3600,
        "refresh_token": refresh_token,
        "scope": scope,
    }


def create_mcp_oauth_router(
    settings_getter,
    repo_getter,
) -> APIRouter:
    router = APIRouter(tags=["MCP OAuth 2.1"])

    @router.get("/.well-known/oauth-protected-resource")
    @router.get("/.well-known/oauth-protected-resource/mcp")
    async def protected_resource_metadata(request: Request):
        base = get_public_base_url(request)
        return {
            "resource": f"{base}/mcp",
            "authorization_servers": [base],
            "bearer_methods_supported": ["header"],
            "scopes_supported": ["calendar"],
        }

    @router.get("/.well-known/oauth-authorization-server")
    @router.get("/.well-known/openid-configuration")
    async def authorization_server_metadata(request: Request):
        base = get_public_base_url(request)
        return {
            "issuer": base,
            "authorization_endpoint": f"{base}/oauth/authorize",
            "token_endpoint": f"{base}/oauth/token",
            "registration_endpoint": f"{base}/oauth/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": [
                "none",
                "client_secret_post",
                "client_secret_basic",
            ],
            "scopes_supported": ["calendar"],
            "client_id_metadata_document_supported": True,
        }

    @router.post("/oauth/register", status_code=status.HTTP_201_CREATED)
    async def dynamic_client_registration(request: Request):
        body = await request.json()
        redirect_uris = body.get("redirect_uris") or []
        if not isinstance(redirect_uris, list) or not redirect_uris:
            raise HTTPException(
                status_code=400,
                detail="redirect_uris must be a non-empty list",
            )
        for uri in redirect_uris:
            if not isinstance(uri, str) or not _is_valid_redirect_uri(uri):
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid redirect_uri: {uri}",
                )

        client_id = f"mcp-client-{uuid.uuid4().hex[:16]}"
        auth_method = body.get("token_endpoint_auth_method", "none")
        resp_payload: Dict[str, Any] = {
            "client_id": client_id,
            "client_id_issued_at": int(time.time()),
            "client_name": body.get("client_name", "MCP Client"),
            "redirect_uris": redirect_uris,
            "grant_types": body.get("grant_types", ["authorization_code", "refresh_token"]),
            "response_types": body.get("response_types", ["code"]),
            "token_endpoint_auth_method": auth_method,
        }
        if auth_method in ("client_secret_post", "client_secret_basic"):
            resp_payload["client_secret"] = f"mcp-secret-{uuid.uuid4().hex}"
        return resp_payload

    @router.get("/oauth/authorize")
    async def oauth_authorize(
        request: Request,
        response_type: str = "code",
        client_id: str = "",
        redirect_uri: str = "",
        state: str = "",
        scope: str = "calendar",
        code_challenge: str = "",
        code_challenge_method: str = "S256",
        resource: str = "",
    ):
        settings: Settings = settings_getter()
        if response_type != "code":
            raise HTTPException(status_code=400, detail="Unsupported response_type")
        if not redirect_uri or not _is_valid_redirect_uri(redirect_uri):
            raise HTTPException(status_code=400, detail="Invalid or missing redirect_uri")
        if code_challenge and code_challenge_method != "S256":
            raise HTTPException(status_code=400, detail="Only S256 PKCE is supported")
        if not settings.google_client_id:
            raise HTTPException(
                status_code=500,
                detail="GOOGLE_CLIENT_ID is not configured on backend",
            )

        base = get_public_base_url(request)
        tx_token = _encode_jwt(
            {
                "typ": "mcp_oauth_tx",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "scope": scope or "calendar",
                "code_challenge": code_challenge,
                "code_challenge_method": code_challenge_method,
                "resource": resource,
                "base_url": base,
            },
            settings,
            ttl_seconds=600,
        )

        params = {
            "client_id": settings.google_client_id,
            "redirect_uri": f"{base}/oauth/google-callback",
            "response_type": "code",
            "scope": GOOGLE_SCOPES,
            "access_type": "offline",
            "prompt": "consent",
            "state": tx_token,
        }
        return RedirectResponse(url=f"{GOOGLE_AUTH_URL}?{urlencode(params)}", status_code=302)

    @router.get("/oauth/google-callback")
    async def oauth_google_callback(
        request: Request,
        code: str = "",
        state: str = "",
        error: str = "",
    ):
        settings: Settings = settings_getter()
        repo: CalendarRepository = repo_getter()

        tx = _decode_jwt(state, settings, expected_type="mcp_oauth_tx")
        if not tx:
            raise HTTPException(status_code=400, detail="Invalid or expired OAuth state")

        client_redirect = tx["redirect_uri"]
        client_state = tx.get("state", "")

        if error or not code:
            err_params = {"error": error or "access_denied"}
            if client_state:
                err_params["state"] = client_state
            sep = "&" if "?" in client_redirect else "?"
            return RedirectResponse(url=f"{client_redirect}{sep}{urlencode(err_params)}", status_code=302)

        base = tx.get("base_url") or get_public_base_url(request)
        callback_uri = f"{base}/oauth/google-callback"

        async with httpx.AsyncClient(timeout=15.0) as client:
            token_resp = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": callback_uri,
                },
            )
            if token_resp.status_code != 200:
                raise HTTPException(
                    status_code=502,
                    detail=f"Google token exchange failed: {token_resp.text}",
                )
            token_data = token_resp.json()
            google_access_token = token_data["access_token"]
            google_refresh_token = token_data.get("refresh_token")
            expires_at = int(time.time()) + int(token_data.get("expires_in", 3600))

            userinfo_resp = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {google_access_token}"},
            )
            if userinfo_resp.status_code != 200:
                raise HTTPException(
                    status_code=502,
                    detail=f"Failed to fetch Google userinfo: {userinfo_resp.text}",
                )
            userinfo = userinfo_resp.json()

        email = str(userinfo.get("email", "")).strip().lower()
        if not email:
            raise HTTPException(status_code=400, detail="Google account did not provide email")

        repo.upsert_user(
            OAuthUserUpsertRequest(
                email=email,
                name=userinfo.get("name", ""),
                picture=userinfo.get("picture", ""),
                access_token=google_access_token,
                refresh_token=google_refresh_token,
                expires_at=expires_at,
            )
        )

        auth_code = _encode_jwt(
            {
                "typ": "mcp_oauth_code",
                "sub": email,
                "client_id": tx.get("client_id", ""),
                "redirect_uri": client_redirect,
                "code_challenge": tx.get("code_challenge", ""),
                "code_challenge_method": tx.get("code_challenge_method", "S256"),
                "scope": tx.get("scope", "calendar"),
            },
            settings,
            ttl_seconds=300,
        )

        redirect_params = {"code": auth_code}
        if client_state:
            redirect_params["state"] = client_state
        sep = "&" if "?" in client_redirect else "?"
        return RedirectResponse(url=f"{client_redirect}{sep}{urlencode(redirect_params)}", status_code=302)

    @router.post("/oauth/token")
    async def oauth_token(request: Request):
        settings: Settings = settings_getter()
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            form_data: Dict[str, Any] = await request.json()
        else:
            form = await request.form()
            form_data = dict(form)

        grant_type = str(form_data.get("grant_type", ""))
        basic_client_id = ""
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("basic "):
            try:
                decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
                basic_client_id = decoded.split(":", 1)[0]
            except Exception:
                basic_client_id = ""

        if grant_type == "authorization_code":
            code = str(form_data.get("code", ""))
            redirect_uri = str(form_data.get("redirect_uri", ""))
            code_verifier = str(form_data.get("code_verifier", ""))
            client_id = str(form_data.get("client_id", "")) or basic_client_id

            claims = _decode_jwt(code, settings, expected_type="mcp_oauth_code")
            if not claims:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            if redirect_uri and claims.get("redirect_uri") != redirect_uri:
                return JSONResponse({"error": "invalid_grant", "error_description": "redirect_uri mismatch"}, status_code=400)
            if client_id and claims.get("client_id") and claims.get("client_id") != client_id:
                return JSONResponse({"error": "invalid_client"}, status_code=400)

            expected_challenge = claims.get("code_challenge", "")
            if expected_challenge:
                if not code_verifier or not _pkce_s256_matches(code_verifier, expected_challenge):
                    return JSONResponse({"error": "invalid_grant", "error_description": "PKCE verification failed"}, status_code=400)

            return mint_mcp_oauth_tokens(
                email=claims["sub"],
                settings=settings,
                scope=claims.get("scope", "calendar"),
            )

        if grant_type == "refresh_token":
            refresh_tok = str(form_data.get("refresh_token", ""))
            claims = _decode_jwt(refresh_tok, settings, expected_type="mcp_oauth_refresh")
            if not claims:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            return mint_mcp_oauth_tokens(
                email=claims["sub"],
                settings=settings,
                scope=claims.get("scope", "calendar"),
            )

        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    return router
