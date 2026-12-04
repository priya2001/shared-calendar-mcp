from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app.config import Settings
from app.db import InMemoryCalendarRepository
from app.main import create_app
from app.mcp_oauth import _encode_jwt


def _make_test_client() -> TestClient:
    settings = Settings(
        google_shared_calendar_id="",  # Local repo mode for deterministic unit/API tests
        mcp_bearer_token="test-mcp-secret",
        backend_internal_api_key="test-internal-secret",
        mcp_user_tokens_json=json.dumps(
            {
                "token-user-a": "usera@gmail.com",
                "token-user-b": "userb@gmail.com",
            }
        ),
        default_timezone="Asia/Kolkata",
    )
    repo = InMemoryCalendarRepository()
    app = create_app(custom_settings=settings, custom_repo=repo)
    return TestClient(app)


def test_health_and_auth_enforcement():
    with _make_test_client() as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # Unauthenticated REST call must fail
        unauth = client.get("/events")
        assert unauth.status_code == 401

        # Authenticated REST call succeeds
        auth = client.get(
            "/events",
            headers={"X-API-Key": "test-internal-secret"},
        )
        assert auth.status_code == 200
        assert auth.json() == []


def test_cross_user_conflict_and_crud_flow():
    with _make_test_client() as client:
        headers_a = {
            "X-API-Key": "test-internal-secret",
            "X-User-Email": "usera@gmail.com",
        }
        headers_b = {
            "X-API-Key": "test-internal-secret",
            "X-User-Email": "userb@gmail.com",
        }

        # User A creates 14:30 - 15:30 IST
        create_a = client.post(
            "/events",
            headers=headers_a,
            json={
                "title": "Architecture Review",
                "start_time": "2026-12-04T14:30:00+05:30",
                "end_time": "2026-12-04T15:30:00+05:30",
                "timezone": "Asia/Kolkata",
                "user_name": "User A",
            },
        )
        assert create_a.status_code == 201
        ev_a = create_a.json()
        assert ev_a["creator_email"] == "usera@gmail.com"

        # User B attempts overlapping 14:00 - 15:00 IST -> 409 Conflict + alternatives
        conflict_b = client.post(
            "/events",
            headers=headers_b,
            json={
                "title": "Design Sync",
                "start_time": "2026-12-04T14:00:00+05:30",
                "end_time": "2026-12-04T15:00:00+05:30",
                "timezone": "Asia/Kolkata",
                "user_name": "User B",
            },
        )
        assert conflict_b.status_code == 409
        body = conflict_b.json()
        assert body["error"] == "TIME_CONFLICT"
        assert body["conflicts"][0]["owner_email"] == "usera@gmail.com"
        assert len(body["alternative_slots"]) >= 2

        # User B books the first suggested alternative slot -> 201 Created
        chosen = body["alternative_slots"][0]
        create_b = client.post(
            "/events",
            headers=headers_b,
            json={
                "title": "Design Sync",
                "start_time": chosen["start_local"],
                "end_time": chosen["end_local"],
                "timezone": "Asia/Kolkata",
                "user_name": "User B",
            },
        )
        assert create_b.status_code == 201
        ev_b_id = create_b.json()["id"]

        # Conflict log recorded
        logs = client.get("/conflicts", headers=headers_a)
        assert logs.status_code == 200
        assert len(logs.json()) == 1
        assert logs.json()[0]["attempted_by"] == "userb@gmail.com"

        # User B updates event back-to-back at 15:30 - 16:30 IST -> 200 OK
        patch_b = client.patch(
            f"/events/{ev_b_id}",
            headers=headers_b,
            json={
                "start_time": "2026-12-04T15:30:00+05:30",
                "end_time": "2026-12-04T16:30:00+05:30",
                "timezone": "Asia/Kolkata",
            },
        )
        assert patch_b.status_code == 200

        # Delete User B event
        del_b = client.delete(f"/events/{ev_b_id}", headers=headers_b)
        assert del_b.status_code == 200


def test_mcp_stateless_http_auth_and_tools():
    with _make_test_client() as client:
        # Unauthenticated /mcp call rejected
        unauth = client.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert unauth.status_code == 401

        mcp_headers_a = {
            "Authorization": "Bearer token-user-a",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        mcp_headers_b = {
            "Authorization": "Bearer token-user-b",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }

        # List tools via Streamable HTTP (stateless, no 307 redirect)
        tools_resp = client.post(
            "/mcp",
            headers=mcp_headers_a,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            follow_redirects=False,
        )
        assert tools_resp.status_code == 200
        tool_names = {t["name"] for t in tools_resp.json()["result"]["tools"]}
        assert {
            "list_events",
            "create_event",
            "update_event",
            "delete_event",
            "find_free_slots",
        }.issubset(tool_names)

        # User A creates an event via MCP
        create_resp = client.post(
            "/mcp",
            headers=mcp_headers_a,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "create_event",
                    "arguments": {
                        "title": "Design Sync",
                        "start_time": "2026-12-05T15:00:00+05:30",
                        "end_time": "2026-12-05T16:00:00+05:30",
                        "timezone": "Asia/Kolkata",
                    },
                },
            },
        )
        assert create_resp.status_code == 200
        create_payload = json.loads(create_resp.json()["result"]["content"][0]["text"])
        assert create_payload["status"] == "created"
        assert create_payload["event"]["creator_email"] == "usera@gmail.com"

        # User B tries overlapping slot via MCP -> conflict returned cleanly
        conflict_resp = client.post(
            "/mcp",
            headers=mcp_headers_b,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "create_event",
                    "arguments": {
                        "title": "Sprint Planning",
                        "start_time": "2026-12-05T15:30:00+05:30",
                        "end_time": "2026-12-05T16:30:00+05:30",
                        "timezone": "Asia/Kolkata",
                    },
                },
            },
        )
        assert conflict_resp.status_code == 200
        conflict_payload = json.loads(conflict_resp.json()["result"]["content"][0]["text"])
        assert conflict_payload["status"] == "conflict"
        assert len(conflict_payload["conflict_details"]["alternative_slots"]) >= 2

        # User A updates event by match_title
        update_resp = client.post(
            "/mcp",
            headers=mcp_headers_a,
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "update_event",
                    "arguments": {
                        "match_title": "Design Sync",
                        "new_start_time": "2026-12-05T16:30:00+05:30",
                        "new_end_time": "2026-12-05T17:30:00+05:30",
                        "timezone": "Asia/Kolkata",
                    },
                },
            },
        )
        assert update_resp.status_code == 200
        update_payload = json.loads(update_resp.json()["result"]["content"][0]["text"])
        assert update_payload["status"] == "updated"

        # User A deletes event by match_title
        del_resp = client.post(
            "/mcp",
            headers=mcp_headers_a,
            json={
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "delete_event",
                    "arguments": {
                        "match_title": "Design Sync",
                        "date_hint": "2026-12-05",
                    },
                },
            },
        )
        assert del_resp.status_code == 200
        del_payload = json.loads(del_resp.json()["result"]["content"][0]["text"])
        assert del_payload["status"] == "deleted"


def test_mcp_oauth_discovery_dcr_and_pkce_flow():
    settings = Settings(
        google_client_id="test-google-client-id",
        google_client_secret="test-google-client-secret",
        google_shared_calendar_id="",
        mcp_bearer_token="test-mcp-secret",
        backend_internal_api_key="test-internal-secret",
        default_timezone="Asia/Kolkata",
    )
    repo = InMemoryCalendarRepository()
    app = create_app(custom_settings=settings, custom_repo=repo)

    with TestClient(app) as client:
        # 1. Unauthenticated /mcp returns 401 with WWW-Authenticate resource_metadata
        unauth = client.post(
            "/mcp",
            headers={
                "Host": "api.example.com",
                "X-Forwarded-Proto": "https",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert unauth.status_code == 401
        www_auth = unauth.headers.get("www-authenticate", "")
        assert "https://api.example.com/.well-known/oauth-protected-resource" in www_auth

        # 2. Protected resource & authorization server metadata endpoints
        prm = client.get(
            "/.well-known/oauth-protected-resource",
            headers={"Host": "api.example.com", "X-Forwarded-Proto": "https"},
        )
        assert prm.status_code == 200
        assert prm.json()["resource"] == "https://api.example.com/mcp"

        asm = client.get(
            "/.well-known/oauth-authorization-server",
            headers={"Host": "api.example.com", "X-Forwarded-Proto": "https"},
        )
        assert asm.status_code == 200
        assert asm.json()["registration_endpoint"] == "https://api.example.com/oauth/register"
        assert asm.json()["code_challenge_methods_supported"] == ["S256"]

        # 3. Dynamic client registration
        dcr = client.post(
            "/oauth/register",
            json={
                "client_name": "Gemini Web",
                "redirect_uris": ["https://oauth-redirect.googleusercontent.com/r/gemini"],
                "token_endpoint_auth_method": "none",
            },
        )
        assert dcr.status_code == 201
        client_id = dcr.json()["client_id"]

        # 4. Authorize endpoint redirects to Google OAuth
        verifier = "test-pkce-verifier-string-1234567890"
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
            .rstrip(b"=")
            .decode("ascii")
        )
        auth_resp = client.get(
            "/oauth/authorize",
            headers={"Host": "api.example.com", "X-Forwarded-Proto": "https"},
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": "https://oauth-redirect.googleusercontent.com/r/gemini",
                "state": "gemini-state-xyz",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
            follow_redirects=False,
        )
        assert auth_resp.status_code == 302
        google_url = urlparse(auth_resp.headers["location"])
        assert google_url.netloc == "accounts.google.com"
        google_qs = parse_qs(google_url.query)
        assert google_qs["redirect_uri"][0] == "https://api.example.com/oauth/google-callback"

        # 5. Mint auth code & exchange via /oauth/token with PKCE
        auth_code = _encode_jwt(
            {
                "typ": "mcp_oauth_code",
                "sub": "userb@gmail.com",
                "client_id": client_id,
                "redirect_uri": "https://oauth-redirect.googleusercontent.com/r/gemini",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "scope": "calendar",
            },
            settings,
            ttl_seconds=300,
        )
        tok_resp = client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": auth_code,
                "redirect_uri": "https://oauth-redirect.googleusercontent.com/r/gemini",
                "client_id": client_id,
                "code_verifier": verifier,
            },
        )
        assert tok_resp.status_code == 200
        oauth_access = tok_resp.json()["access_token"]

        # 6. Call /mcp using the OAuth Bearer token -> binds actor to userb@gmail.com
        mcp_call = client.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {oauth_access}",
                "Accept": "application/json, text/event-stream",
            },
            json={
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "create_event",
                    "arguments": {
                        "title": "Gemini OAuth Event",
                        "start_time": "2026-12-06T11:00:00+05:30",
                        "end_time": "2026-12-06T12:00:00+05:30",
                        "timezone": "Asia/Kolkata",
                    },
                },
            },
        )
        assert mcp_call.status_code == 200
        created = json.loads(mcp_call.json()["result"]["content"][0]["text"])
        assert created["status"] == "created"
        assert created["event"]["creator_email"] == "userb@gmail.com"
