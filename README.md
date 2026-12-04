# Multi-User Shared Google Calendar with Real-Time Conflict Detection & MCP Integration

A cloud-native, multi-user shared Google Calendar system featuring:
1. **FastAPI Backend + Stateless Streamable HTTP MCP Server** (`backend/`) backed by **MongoDB Atlas** and **Google Calendar API v3**, deployable on **Vercel Serverless Functions**.
2. **Next.js Custom Web Calendar** (`frontend/`) deployed on **Vercel** with Google OAuth Sign-In (multi-user attribution), Day/Week views, 4-second live polling, manual CRUD modals, and 1-click conflict resolution suggestions (**strictly zero frontend AI chatbots**).
3. **AI Skill & Remote MCP Server** (`.agents/skills/shared-calendar/SKILL.md` + `/mcp`) for voice/text scheduling inside **Google Gemini (`gemini.google.com`)** or MCP-compatible hosts.

---

## Live Deployments

- **Frontend Web App (Vercel):** https://sharedcalendar-pi.vercel.app
- **Backend API & MCP Server (Vercel Serverless):** https://shared-calendar-mcp-six.vercel.app
- **Health Check:** https://shared-calendar-mcp-six.vercel.app/health
- **Remote MCP Endpoint (Streamable HTTP):** `https://shared-calendar-mcp-six.vercel.app/mcp`

### Reviewer Demo Access
- Opening https://sharedcalendar-pi.vercel.app immediately displays the **Shared Google Calendar** in live sync mode (4-second auto-polling + manual Refresh) with user color-coding and badges — no Gmail passwords required.
- Multi-user create/edit/delete and cross-user conflict flows across **User A** and **User B** are demonstrated in the split-screen walkthrough video and can be tested by any OAuth Test User added in the GCP OAuth Consent Screen.

---

## Architecture

```text
+--------------------------+        HTTPS /mcp         +----------------------------------+
| Google Gemini / MCP Host | <-----------------------> | FastAPI + Stateless FastMCP      |
| (gemini.google.com)      |   Bearer Token Auth       | (Vercel Serverless / Local)      |
| + SKILL.md               |                           |  - Conflict Engine (UTC/IST)     |
+--------------------------+                           |  - Working-Hours Slot Finder     |
                                                       |  - Google Calendar v3 Sync       |
+--------------------------+   Next.js Server Proxy    |  - MongoDB Atlas Persistence     |
| Next.js Calendar UI      | <-----------------------> +----------------------------------+
| (Vercel, No AI Chatbot)  |   X-API-Key + Session                   ^
| - 4s Auto-Polling        |                                         | OAuth2 Tokens
| - Manual Conflict Banner |                                         v
+--------------------------+                           +----------------------------------+
                                                       | Shared Google Calendar           |
                                                       | (User A + User B Test Accounts)  |
                                                       +----------------------------------+
```

---

## 1. Google Cloud Console & Shared Calendar Setup (Free Tier — No Billing Card)

1. Go to [Google Cloud Console](https://console.cloud.google.com/) and create a new project.
2. Open **APIs & Services -> Library**, search for **Google Calendar API**, and click **Enable**.
3. Configure **APIs & Services -> OAuth consent screen**:
   - Select **External** (keep Publishing status in **Testing**).
   - Add scopes:
     - `https://www.googleapis.com/auth/calendar.events`
     - `https://www.googleapis.com/auth/calendar.readonly`
     - `openid`, `email`, `profile`
   - Under **Test users**, add **both Gmail accounts** (`User A` and `User B`).
4. Create **Credentials -> Create Credentials -> OAuth client ID -> Web application**:
   - Authorized redirect URIs:
     - `http://localhost:3000/api/auth/callback/google`
     - `https://<your-frontend>.vercel.app/api/auth/callback/google`
   - Save your `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.
5. Provision the **Shared Google Calendar**:
   - Signed in as **User A** at `calendar.google.com`, click **+ (Other calendars) -> Create new calendar**.
   - Open **Settings and sharing** for that calendar:
     - Under **Share with specific people or groups**, add **User B**'s Gmail with **"Make changes to events"** permission.
     - Copy the **Calendar ID** (`...@group.calendar.google.com`) into `GOOGLE_SHARED_CALENDAR_ID`.
   - Accept the calendar invitation from **User B**'s Gmail.

---

## 2. MongoDB Atlas Setup (Free M0 Tier)

1. Create a free cluster on [MongoDB Atlas](https://www.mongodb.com/atlas).
2. Create a database user and allow network access (`0.0.0.0/0` for Vercel serverless IP ranges).
3. Copy the connection string into `MONGODB_URI`.

---

## 3. Local Development

### Backend + MCP Server (`backend/`)

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # Fill in Google OAuth, Calendar ID, MongoDB URI, and secrets

# Run unit & MCP integration tests
pytest -v

# Start FastAPI + /mcp server locally
uvicorn app.main:app --reload --port 8000
```

### Frontend (`frontend/`)

```bash
cd frontend
npm install
cp .env.example .env.local   # Fill in NEXTAUTH_SECRET, Google OAuth, BACKEND_API_URL

npm run dev
```

Open `http://localhost:3000` and sign in with **User A**, then test signing in with **User B** in an incognito window so both users' OAuth refresh tokens are synced to MongoDB.

---

## 4. Vercel Deployment (Backend + Frontend)

Deploy **two Vercel projects** from this same GitHub repository:

1. **Backend & MCP API Project (`Root Directory: backend`)**:
   - Uses [backend/vercel.json](backend/vercel.json) and [backend/api/index.py](backend/api/index.py).
   - Set env vars from `backend/.env.example`.
   - Endpoints exposed:
     - `GET /health`
     - `GET /events`, `POST /events`, `PATCH /events/{id}`, `DELETE /events/{id}`
     - `POST /mcp` (Stateless Streamable HTTP MCP endpoint protected by Bearer token)

2. **Frontend Calendar UI Project (`Root Directory: frontend`)**:
   - Set env vars from `frontend/.env.example`, pointing `BACKEND_API_URL` to your deployed backend Vercel URL and `NEXTAUTH_URL` to your deployed frontend Vercel URL.
   - Add `https://<your-frontend>.vercel.app/api/auth/callback/google` to Google OAuth Authorized Redirect URIs.

---

## 5. Connecting Remote MCP + `SKILL.md` to Gemini / Claude

- **MCP Server URL:** `https://shared-calendar-mcp-six.vercel.app/mcp`
- **Transport:** Streamable HTTP (`stateless_http=True`, `json_response=True`)
- **Authentication Header:** `Authorization: Bearer <MCP_BEARER_TOKEN>` (or user-scoped token from `MCP_USER_TOKENS_JSON`)
- **Skill Package:** [.agents/skills/shared-calendar/SKILL.md](.agents/skills/shared-calendar/SKILL.md)

### Option A: Google Gemini Web (`gemini.google.com`) / Gemini CLI
- In `gemini.google.com`: open **Customize -> Connectors -> `+ Custom`**, enter `https://shared-calendar-mcp-six.vercel.app/mcp`, and complete authentication.
- Or via **Gemini CLI** (using a user-scoped token for User A or User B):
  ```bash
  gemini mcp add shared-calendar https://shared-calendar-mcp-six.vercel.app/mcp \
    --transport http \
    --header "Authorization: Bearer <USER_MCP_TOKEN>"
  ```

### Option B: Claude (`claude.ai` Custom Connector / Claude Desktop)
- In `claude.ai` -> **Settings -> Connectors -> Add custom connector**, enter `https://shared-calendar-mcp-six.vercel.app/mcp`.
- Or test directly via HTTP:
  ```bash
  curl -s -X POST https://shared-calendar-mcp-six.vercel.app/mcp \
    -H "Authorization: Bearer <USER_MCP_TOKEN>" \
    -H "Accept: application/json, text/event-stream" \
    -H "Content-Type: application/json" \
    -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
  ```

- Supported voice/natural-language commands:
  - *"Schedule a 1-hour design sync tomorrow at 3 PM IST."*
  - *"Move my architecture review to 4:30 PM today."*
  - *"Cancel the design sync tomorrow at 3 PM."*
