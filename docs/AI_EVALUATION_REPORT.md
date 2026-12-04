# AI Code Evaluation & Testing Report

## 1. AI Assistants & Prompting Strategy

- **AI Assistant Used:** Google Antigravity Agent
- **Workflow & Prompting Approach:**
  - Built incrementally in verified stages:
    1. Pure timezone-aware conflict detection & slot recommendation engine (`backend/app/conflict_engine.py`)
    2. Google Calendar v3 async client + MongoDB repository + FastAPI REST CRUD (`backend/app/`)
    3. Stateless Streamable HTTP MCP server (`backend/app/mcp_server.py`) + `.agents/skills/shared-calendar/SKILL.md`
    4. Next.js calendar frontend (`frontend/src/`) with Google OAuth proxy and zero frontend AI chatbots

---

## 2. Bugs & Edge Cases Identified and Resolved

1. **FastAPI `Depends(get_settings)` Dependency Override Bug (Caught by `pytest`)**
   - *Issue:* During integration testing, `create_app(custom_settings=settings)` passed custom settings into the service, but `require_api_auth` still resolved the cached default `get_settings()` singleton, causing unauthenticated requests to bypass `401` in test mode.
   - *Fix:* Bound `app.dependency_overrides[get_settings] = lambda: settings` inside `create_app`, immediately caught and verified by `test_health_and_auth_enforcement`.

2. **MCP `TransportSecuritySettings` Host Validation on Cloud Deployments (`mcp==2.3.0`)**
   - *Issue:* `MCPServer.streamable_http_app()` enables DNS rebinding protection defaulting to `host="127.0.0.1"`, which blocks remote `*.vercel.app` host headers unless configured.
   - *Fix:* Explicitly configured `TransportSecuritySettings(enable_dns_rebinding_protection=False)` behind `MCPBearerAuthMiddleware`, plus `stateless_http=True` and `json_response=True` for Vercel Serverless compatibility.

3. **Starlette `/mcp` Trailing-Slash `307` Redirect Prevention**
   - *Issue:* Mounting an MCP sub-app at `/mcp` with internal route `/` triggers `307 Temporary Redirect` on `POST /mcp`, which breaks strict HTTP MCP clients.
   - *Fix:* Configured `streamable_http_path="/mcp"` and mounted the secured ASGI app at `"/"` after REST routes, verified with `follow_redirects=False` in `test_mcp_stateless_http_auth_and_tools`.

4. **MongoDB Naive Datetime Pitfall**
   - *Issue:* `pymongo` strips timezone info by default when reading `datetime` documents back from MongoDB, causing `TypeError: can't compare offset-naive and offset-aware datetimes`.
   - *Fix:* Initialized `MongoClient(..., tz_aware=True)` in `backend/app/db.py` so every timestamp returned from MongoDB remains UTC-aware.

5. **Back-to-Back Boundaries & Pre-Write Google Calendar Refresh**
   - *Issue:* Stale DB caches could miss events created directly on `calendar.google.com` seconds earlier.
   - *Fix:* `_sync_day_window` refreshes live Google Calendar events right before conflict evaluation in `create_event` and `update_event`, and `intervals_overlap` uses strict half-open logic (`start_a < end_b and start_b < end_a`) so `14:00–15:00` and `15:00–16:00` never false-conflict.

6. **MongoDB Atlas TLS Root Certificates on macOS Python 3.14**
   - *Issue:* `pymongo` threw `SSL: CERTIFICATE_VERIFY_FAILED` against MongoDB Atlas because Python 3.14 on macOS lacks default system CA roots.
   - *Fix:* Added `certifi` (`tlsCAFile=certifi.where()`) and lazy collection initialization in `backend/app/db.py`.

7. **Vercel Python Builder Skipping `requirements.txt` Due to `pyproject.toml`**
   - *Issue:* Having `backend/pyproject.toml` (only for `[tool.pytest.ini_options]`) caused Vercel's Python builder to skip `requirements.txt`, resulting in `500: FUNCTION_INVOCATION_FAILED` (`could not import "api/index.py"`).
   - *Fix:* Replaced `backend/pyproject.toml` with `backend/pytest.ini`, added a stateless per-request MCP `session_manager` fallback in `backend/app/mcp_server.py`, and verified live production endpoints (`/` `200`, `/health` `200`, `/mcp` `200`).

---

## 3. Automated Test Results

### Backend Unit & Integration Suite (`pytest -v`)

Executed after final backend edit (`backend/tests/`):

- `test_back_to_back_boundaries_do_not_conflict` — **PASSED**
- `test_partial_overlap_across_timezones_detected` — **PASSED**
- `test_exclude_self_when_rescheduling` — **PASSED**
- `test_compute_alternative_slots_within_working_hours` — **PASSED**
- `test_compute_alternative_slots_falls_back_to_next_day_if_day_full` — **PASSED**
- `test_health_and_auth_enforcement` — **PASSED**
- `test_cross_user_conflict_and_crud_flow` — **PASSED**
- `test_mcp_stateless_http_auth_and_tools` — **PASSED**

**Summary:** `8 passed in 0.70s`

### Frontend Production Build (`npm run build`)

Verified TypeScript compilation and Next.js production bundle in `frontend/`.
