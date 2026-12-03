"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { signIn, signOut, useSession } from "next-auth/react";
import {
  Calendar as CalendarIcon,
  ChevronLeft,
  ChevronRight,
  Clock,
  Globe,
  LogIn,
  LogOut,
  Plus,
  RefreshCw,
  Users,
} from "lucide-react";
import type { CalendarEvent } from "@/types/calendar";
import {
  SUPPORTED_TIMEZONES,
  addDaysToDateKey,
  formatDayHeader,
  formatTimeInZone,
  getUserColorScheme,
  getWeekDateKeys,
  getZonedParts,
} from "@/lib/time";
import { EventModal } from "@/components/EventModal";

const START_HOUR = 7;
const END_HOUR = 21; // exclusive end -> 07:00 to 21:00
const HOUR_HEIGHT_PX = 56;
const POLL_INTERVAL_MS = 4000;

type ViewMode = "week" | "day";

export function CalendarBoard() {
  const { data: session, status: sessionStatus } = useSession();

  const [timezone, setTimezone] = useState("Asia/Kolkata");
  const [viewMode, setViewMode] = useState<ViewMode>("week");
  const [anchorDate, setAnchorDate] = useState(() =>
    getZonedParts(new Date(), "Asia/Kolkata").dateKey
  );
  const [events, setEvents] = useState<CalendarEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [lastSyncedAt, setLastSyncedAt] = useState<Date | null>(null);

  // Modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingEvent, setEditingEvent] = useState<CalendarEvent | null>(null);
  const [draftDate, setDraftDate] = useState(anchorDate);
  const [draftStartTime, setDraftStartTime] = useState("10:00");
  const [draftEndTime, setDraftEndTime] = useState("11:00");

  const visibleDateKeys = useMemo(() => {
    return viewMode === "day" ? [anchorDate] : getWeekDateKeys(anchorDate);
  }, [anchorDate, viewMode]);

  const fetchEvents = useCallback(
    async (manual = false) => {
      if (manual) setRefreshing(true);
      try {
        const rangeStart = addDaysToDateKey(visibleDateKeys[0], -1);
        const rangeEnd = addDaysToDateKey(
          visibleDateKeys[visibleDateKeys.length - 1],
          2
        );
        const params = new URLSearchParams({
          start_time: `${rangeStart}T00:00:00`,
          end_time: `${rangeEnd}T23:59:59`,
          timezone,
        });

        const resp = await fetch(`/api/events?${params.toString()}`, {
          cache: "no-store",
        });
        const data = await resp.json().catch(() => null);
        if (!resp.ok) {
          setFetchError(
            (data && (data.message || data.error)) ||
              "Unable to fetch shared calendar events."
          );
          return;
        }
        if (Array.isArray(data)) {
          setEvents(data);
          setFetchError(null);
          setLastSyncedAt(new Date());
        }
      } catch {
        setFetchError("Connection error while polling backend API.");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [visibleDateKeys, timezone]
  );

  // Initial load + automatic 4-second polling for real-time external reflection
  useEffect(() => {
    void fetchEvents(false);
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void fetchEvents(false);
      }
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(id);
  }, [fetchEvents]);

  const uniqueCollaborators = useMemo(() => {
    const map = new Map<string, string>();
    for (const ev of events) {
      if (ev.creator_email && !map.has(ev.creator_email)) {
        map.set(ev.creator_email, ev.creator_name || ev.creator_email);
      }
    }
    return Array.from(map.entries()).map(([email, name]) => ({ email, name }));
  }, [events]);

  const todayKey = useMemo(
    () => getZonedParts(new Date(), timezone).dateKey,
    [timezone]
  );
  const nowParts = useMemo(
    () => getZonedParts(new Date(), timezone),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [timezone, lastSyncedAt]
  );

  function openNewEventModal(dateKey?: string, hour?: number) {
    const targetDate = dateKey ?? anchorDate;
    const h = hour ?? 10;
    const endH = Math.min(h + 1, 23);
    setEditingEvent(null);
    setDraftDate(targetDate);
    setDraftStartTime(`${String(h).padStart(2, "0")}:00`);
    setDraftEndTime(`${String(endH).padStart(2, "0")}:00`);
    setModalOpen(true);
  }

  function openEditModal(ev: CalendarEvent) {
    setEditingEvent(ev);
    setModalOpen(true);
  }

  function shiftDate(direction: -1 | 1) {
    const step = viewMode === "day" ? 1 : 7;
    setAnchorDate((prev) => addDaysToDateKey(prev, direction * step));
  }

  const headerMonthLabel = formatDayHeader(visibleDateKeys[0]).monthLabel;
  const hours = Array.from(
    { length: END_HOUR - START_HOUR },
    (_, idx) => START_HOUR + idx
  );

  return (
    <div className="mx-auto flex min-h-screen max-w-7xl flex-col px-4 py-5 sm:px-6 lg:px-8">
      {/* Top Bar */}
      <header className="mb-4 flex flex-col gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs lg:flex-row lg:items-center lg:justify-between">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-xs">
            <CalendarIcon className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="text-lg font-bold tracking-tight text-slate-900 sm:text-xl">
                Shared Team Calendar
              </h1>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-emerald-200">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-500" />
                Live Sync (4s)
              </span>
            </div>
            <p className="text-xs text-slate-500">
              Real-time Google Calendar synchronization & conflict detection
              {lastSyncedAt
                ? ` • Updated ${formatTimeInZone(lastSyncedAt, timezone)}`
                : ""}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs">
            <Globe className="h-3.5 w-3.5 text-slate-500" />
            <select
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className="bg-transparent font-medium text-slate-700 outline-none"
              aria-label="Timezone"
            >
              {SUPPORTED_TIMEZONES.map((tz) => (
                <option key={tz.value} value={tz.value}>
                  {tz.label}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            onClick={() => void fetchEvents(true)}
            disabled={refreshing}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`}
            />
            Refresh
          </button>

          <button
            type="button"
            onClick={() => openNewEventModal()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-indigo-700"
          >
            <Plus className="h-4 w-4" />
            New Event
          </button>

          {sessionStatus === "authenticated" && session?.user ? (
            <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 py-1 pl-2.5 pr-1.5">
              {session.user.image && (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={session.user.image}
                  alt={session.user.name || "User"}
                  className="h-6 w-6 rounded-full"
                />
              )}
              <div className="leading-tight">
                <p className="text-xs font-semibold text-slate-800">
                  {session.user.name}
                </p>
                <p className="text-[11px] text-slate-500">{session.user.email}</p>
              </div>
              <button
                type="button"
                onClick={() => void signOut()}
                title="Sign out / Switch Google account"
                className="rounded-lg p-1.5 text-slate-500 transition hover:bg-slate-200 hover:text-slate-800"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => void signIn("google")}
              className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100"
            >
              <LogIn className="h-3.5 w-3.5" />
              Sign in with Google
            </button>
          )}
        </div>
      </header>

      {/* Navigation + Collaborators Legend */}
      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setAnchorDate(todayKey)}
            className="rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50"
          >
            Today
          </button>
          <div className="flex items-center rounded-xl border border-slate-200 bg-white p-0.5">
            <button
              type="button"
              onClick={() => shiftDate(-1)}
              className="rounded-lg p-1.5 text-slate-600 hover:bg-slate-100"
              aria-label="Previous"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => shiftDate(1)}
              className="rounded-lg p-1.5 text-slate-600 hover:bg-slate-100"
              aria-label="Next"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
          <h2 className="ml-1 text-base font-semibold text-slate-800">
            {headerMonthLabel}
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {uniqueCollaborators.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <Users className="h-3.5 w-3.5 text-slate-400" />
              {uniqueCollaborators.map((user) => {
                const scheme = getUserColorScheme(user.email);
                return (
                  <span
                    key={user.email}
                    title={user.email}
                    className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700"
                  >
                    <span className={`h-2 w-2 rounded-full ${scheme.dot}`} />
                    {user.name}
                  </span>
                );
              })}
            </div>
          )}

          <div className="inline-flex rounded-xl border border-slate-200 bg-white p-0.5 text-xs font-semibold">
            <button
              type="button"
              onClick={() => setViewMode("day")}
              className={`rounded-lg px-3 py-1.5 transition ${
                viewMode === "day"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-600 hover:bg-slate-50"
              }`}
            >
              Day
            </button>
            <button
              type="button"
              onClick={() => setViewMode("week")}
              className={`rounded-lg px-3 py-1.5 transition ${
                viewMode === "week"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-600 hover:bg-slate-50"
              }`}
            >
              Week
            </button>
          </div>
        </div>
      </div>

      {fetchError && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
          <span>{fetchError}</span>
          {sessionStatus !== "authenticated" && (
            <button
              type="button"
              onClick={() => void signIn("google")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
            >
              <LogIn className="h-3.5 w-3.5" />
              Sign in with Google
            </button>
          )}
        </div>
      )}

      {/* Calendar Timeline Grid */}
      <div className="flex-1 overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs">
        <div className={viewMode === "week" ? "min-w-[820px]" : "w-full"}>
          {/* Column Headers */}
          <div
            className="grid border-b border-slate-200 bg-slate-50/70"
            style={{
              gridTemplateColumns: `68px repeat(${visibleDateKeys.length}, minmax(0, 1fr))`,
            }}
          >
            <div className="flex items-center justify-center border-r border-slate-200 py-3 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
              <Clock className="h-3.5 w-3.5" />
            </div>
            {visibleDateKeys.map((dateKey) => {
              const info = formatDayHeader(dateKey);
              const isToday = dateKey === todayKey;
              return (
                <div
                  key={dateKey}
                  className="flex flex-col items-center justify-center border-r border-slate-200 py-2.5 last:border-r-0"
                >
                  <span
                    className={`text-[11px] font-semibold uppercase tracking-wider ${
                      isToday ? "text-indigo-600" : "text-slate-500"
                    }`}
                  >
                    {info.weekday}
                  </span>
                  <span
                    className={`mt-0.5 flex h-7 w-7 items-center justify-center rounded-full text-sm font-bold ${
                      isToday
                        ? "bg-indigo-600 text-white"
                        : "text-slate-800"
                    }`}
                  >
                    {info.dayNum}
                  </span>
                </div>
              );
            })}
          </div>

          {/* Time Slots + Events Overlay */}
          <div
            className="relative grid"
            style={{
              gridTemplateColumns: `68px repeat(${visibleDateKeys.length}, minmax(0, 1fr))`,
              height: `${hours.length * HOUR_HEIGHT_PX}px`,
            }}
          >
            {/* Hour labels column */}
            <div className="border-r border-slate-200 bg-slate-50/40">
              {hours.map((h) => {
                const label = `${h % 12 === 0 ? 12 : h % 12} ${h < 12 ? "AM" : "PM"}`;
                return (
                  <div
                    key={h}
                    className="relative border-b border-slate-100 pr-2 text-right text-[11px] font-medium text-slate-400"
                    style={{ height: `${HOUR_HEIGHT_PX}px` }}
                  >
                    <span className="relative -top-2">{label}</span>
                  </div>
                );
              })}
            </div>

            {/* Day columns */}
            {visibleDateKeys.map((dateKey) => {
              const dayEvents = events.filter((ev) => {
                const startParts = getZonedParts(ev.start_time, timezone);
                const endParts = getZonedParts(ev.end_time, timezone);
                return startParts.dateKey === dateKey || endParts.dateKey === dateKey;
              });

              const showNowLine =
                dateKey === todayKey &&
                nowParts.hour >= START_HOUR &&
                nowParts.hour < END_HOUR;
              const nowTopPx =
                ((nowParts.hour - START_HOUR) + nowParts.minute / 60) *
                HOUR_HEIGHT_PX;

              return (
                <div
                  key={dateKey}
                  className="relative border-r border-slate-200 last:border-r-0"
                >
                  {/* Clickable hourly slots */}
                  {hours.map((h) => {
                    const isWorkHour = h >= 9 && h < 18;
                    return (
                      <button
                        key={h}
                        type="button"
                        onClick={() => openNewEventModal(dateKey, h)}
                        title={`Schedule at ${h}:00`}
                        className={`block w-full border-b border-slate-100 text-left transition hover:bg-indigo-50/50 ${
                          isWorkHour ? "bg-white" : "bg-slate-50/50"
                        }`}
                        style={{ height: `${HOUR_HEIGHT_PX}px` }}
                      />
                    );
                  })}

                  {/* Current time indicator */}
                  {showNowLine && (
                    <div
                      className="pointer-events-none absolute left-0 right-0 z-10 flex items-center"
                      style={{ top: `${nowTopPx}px` }}
                    >
                      <span className="-ml-1 h-2 w-2 rounded-full bg-rose-500" />
                      <div className="h-[2px] flex-1 bg-rose-500" />
                    </div>
                  )}

                  {/* Event Cards */}
                  {dayEvents.map((ev) => {
                    const startP = getZonedParts(ev.start_time, timezone);
                    const endP = getZonedParts(ev.end_time, timezone);

                    const startDecimal =
                      startP.dateKey === dateKey
                        ? startP.hour + startP.minute / 60
                        : START_HOUR;
                    const endDecimal =
                      endP.dateKey === dateKey
                        ? endP.hour + endP.minute / 60
                        : END_HOUR;

                    const clampedStart = Math.max(startDecimal, START_HOUR);
                    const clampedEnd = Math.min(endDecimal, END_HOUR);
                    if (clampedEnd <= clampedStart) return null;

                    const topPx = (clampedStart - START_HOUR) * HOUR_HEIGHT_PX + 2;
                    const heightPx = Math.max(
                      (clampedEnd - clampedStart) * HOUR_HEIGHT_PX - 4,
                      28
                    );
                    const scheme = getUserColorScheme(ev.creator_email);

                    return (
                      <button
                        key={ev.id}
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          openEditModal(ev);
                        }}
                        style={{
                          top: `${topPx}px`,
                          height: `${heightPx}px`,
                        }}
                        className={`absolute left-1 right-1 z-20 flex flex-col justify-between overflow-hidden rounded-lg border p-1.5 text-left shadow-xs transition ${scheme.bg} ${scheme.border} ${scheme.text}`}
                      >
                        <div className="flex items-start justify-between gap-1">
                          <span className="truncate text-xs font-semibold leading-tight">
                            {ev.title}
                          </span>
                          <span
                            className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold ${scheme.badge}`}
                          >
                            {(ev.creator_name || ev.creator_email)
                              .split(" ")
                              .map((part) => part[0])
                              .join("")
                              .slice(0, 2)
                              .toUpperCase()}
                          </span>
                        </div>
                        {heightPx >= 42 && (
                          <span className="truncate text-[11px] opacity-80">
                            {formatTimeInZone(ev.start_time, timezone)} –{" "}
                            {formatTimeInZone(ev.end_time, timezone)}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              );
            })}
          </div>
        </div>

        {loading && (
          <div className="border-t border-slate-100 py-3 text-center text-xs text-slate-500">
            Syncing shared Google Calendar events...
          </div>
        )}
      </div>

      <EventModal
        isOpen={modalOpen}
        onClose={() => setModalOpen(false)}
        onSaved={() => void fetchEvents(true)}
        selectedTimezone={timezone}
        editingEvent={editingEvent}
        defaultDate={draftDate}
        defaultStartTime={draftStartTime}
        defaultEndTime={draftEndTime}
        isAuthenticated={sessionStatus === "authenticated"}
        onSignIn={() => void signIn("google")}
      />
    </div>
  );
}
