---
name: shared-calendar
description: Manage a multi-user shared Google Calendar via the remote MCP server, handling voice/text add, edit, and delete commands with timezone-aware conflict detection and alternative slot booking.
---

# Shared Google Calendar & Conflict Resolver Skill

Use this skill whenever the user asks to view, schedule, reschedule, move, cancel, or check availability on the **Shared Google Calendar** using the connected `shared-google-calendar` MCP tools (`list_events`, `create_event`, `update_event`, `delete_event`, `find_free_slots`).

## Core Rules

1. **Identify the Acting User (`user_email`)**
   - Always pass the user's Gmail address in `user_email` if known (or rely on the user-scoped MCP bearer token if configured).
   - If you are unsure whether User A or User B is issuing the command and no default/token-bound email is active, ask briefly once before mutating events.

2. **Normalize Dates, Times & Timezones**
   - Default timezone is `Asia/Kolkata` (`+05:30`, IST) unless the user specifies another timezone (e.g., UTC, PST, EST).
   - Always convert relative phrases ("tomorrow at 3 PM", "today at 4:30 PM") into full ISO-8601 timestamps with explicit offset (e.g. `2026-12-04T15:00:00+05:30`).
   - If the user omits duration when creating an event, default to **1 hour** (or ask if ambiguous).

3. **Three Mandatory Operations**
   - **Add Event (`create_event`)**: Pass `title`, `start_time`, `end_time`, `timezone`, `user_email`, and optional `description`.
   - **Edit / Reschedule Event (`update_event`)**: Prefer `match_title` (or `event_id` if already retrieved via `list_events`). Keep the original duration if the user only says "Move my architecture review to 4:30 PM today" — first call `list_events` to read its original duration, compute the new `end_time`, then call `update_event`.
   - **Remove / Cancel Event (`delete_event`)**: Pass `match_title` (plus `date_hint` if helpful) or `event_id`. If multiple events match, list the candidates and confirm which one to remove.

4. **Proactive Conflict Handling & Two-Turn Resolution**
   - When `create_event` or `update_event` returns `"status": "conflict"`:
     1. **Do NOT force or silently overwrite** the conflicting booking.
     2. Clearly tell the user **who owns the conflicting slot**, the event title, and the exact conflicting time range (in the user's local timezone). Example:
        > "That time slot overlaps with User A's booking ('Architecture Review') from 2:30 PM to 3:30 PM IST."
     3. Present **all alternative open slots** returned in `conflict_details.alternative_slots` cleanly as numbered options.
     4. Wait for the user's reply, and in the **next turn**, immediately book or reschedule into their chosen slot by calling `create_event` or `update_event`.

5. **Confirm Every Mutation Clearly**
   - After any successful create, update, or delete, summarize the event title, local time range + timezone, and owner/creator so the user can verify it on Google Calendar and the web UI.
