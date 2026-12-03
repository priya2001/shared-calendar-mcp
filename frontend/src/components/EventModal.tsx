"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  ExternalLink,
  Loader2,
  Trash2,
  X,
} from "lucide-react";
import type {
  AlternativeSlot,
  CalendarEvent,
  ConflictErrorResponse,
} from "@/types/calendar";
import {
  SUPPORTED_TIMEZONES,
  buildNaiveDateTimeString,
  formatTimeInZone,
  getUserColorScheme,
  toLocalInputPair,
} from "@/lib/time";

interface EventModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSaved: () => void;
  selectedTimezone: string;
  editingEvent: CalendarEvent | null;
  defaultDate: string;
  defaultStartTime: string;
  defaultEndTime: string;
  isAuthenticated: boolean;
  onSignIn: () => void;
}

export function EventModal({
  isOpen,
  onClose,
  onSaved,
  selectedTimezone,
  editingEvent,
  defaultDate,
  defaultStartTime,
  defaultEndTime,
  isAuthenticated,
  onSignIn,
}: EventModalProps) {
  const [title, setTitle] = useState("");
  const [date, setDate] = useState(defaultDate);
  const [startTime, setStartTime] = useState(defaultStartTime);
  const [endDate, setEndDate] = useState(defaultDate);
  const [endTime, setEndTime] = useState(defaultEndTime);
  const [timezone, setTimezone] = useState(selectedTimezone);
  const [description, setDescription] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [conflict, setConflict] = useState<ConflictErrorResponse | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    setErrorMsg(null);
    setConflict(null);

    if (editingEvent) {
      const tz = editingEvent.timezone || selectedTimezone;
      const startPair = toLocalInputPair(editingEvent.start_time, tz);
      const endPair = toLocalInputPair(editingEvent.end_time, tz);
      setTitle(editingEvent.title);
      setDate(startPair.date);
      setStartTime(startPair.time);
      setEndDate(endPair.date);
      setEndTime(endPair.time);
      setTimezone(tz);
      setDescription(editingEvent.description || "");
    } else {
      setTitle("");
      setDate(defaultDate);
      setStartTime(defaultStartTime);
      setEndDate(defaultDate);
      setEndTime(defaultEndTime);
      setTimezone(selectedTimezone);
      setDescription("");
    }
  }, [isOpen, editingEvent, defaultDate, defaultStartTime, defaultEndTime, selectedTimezone]);

  if (!isOpen) return null;

  async function submitWithTimes(override?: {
    startDate: string;
    startTime: string;
    endDate: string;
    endTime: string;
    tz: string;
  }) {
    if (!isAuthenticated) {
      onSignIn();
      return;
    }
    setErrorMsg(null);
    setConflict(null);
    setSubmitting(true);

    const sDate = override?.startDate ?? date;
    const sTime = override?.startTime ?? startTime;
    const eDate = override?.endDate ?? endDate;
    const eTime = override?.endTime ?? endTime;
    const tz = override?.tz ?? timezone;

    const payload = {
      title: title.trim(),
      start_time: buildNaiveDateTimeString(sDate, sTime),
      end_time: buildNaiveDateTimeString(eDate, eTime),
      timezone: tz,
      description: description.trim(),
    };

    try {
      const endpoint = editingEvent
        ? `/api/events/${encodeURIComponent(editingEvent.id)}`
        : "/api/events";
      const method = editingEvent ? "PATCH" : "POST";

      const resp = await fetch(endpoint, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      const data = await resp.json().catch(() => ({}));

      if (resp.status === 409) {
        setConflict(data as ConflictErrorResponse);
        return;
      }

      if (!resp.ok) {
        setErrorMsg(data.message || data.detail || "Failed to save event");
        return;
      }

      onSaved();
      onClose();
    } catch {
      setErrorMsg("Network error while contacting calendar server.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    await submitWithTimes();
  }

  async function handleDelete() {
    if (!editingEvent || !isAuthenticated) return;
    setDeleting(true);
    setErrorMsg(null);

    try {
      const resp = await fetch(
        `/api/events/${encodeURIComponent(editingEvent.id)}`,
        { method: "DELETE" }
      );
      if (!resp.ok) {
        const data = await resp.json().catch(() => ({}));
        setErrorMsg(data.message || data.detail || "Failed to delete event");
        return;
      }
      onSaved();
      onClose();
    } catch {
      setErrorMsg("Network error while deleting event.");
    } finally {
      setDeleting(false);
    }
  }

  function applySuggestion(slot: AlternativeSlot, autoSave: boolean) {
    const startPair = toLocalInputPair(slot.start_utc, slot.timezone);
    const endPair = toLocalInputPair(slot.end_utc, slot.timezone);
    setDate(startPair.date);
    setStartTime(startPair.time);
    setEndDate(endPair.date);
    setEndTime(endPair.time);
    setTimezone(slot.timezone);
    setConflict(null);

    if (autoSave && title.trim()) {
      void submitWithTimes({
        startDate: startPair.date,
        startTime: startPair.time,
        endDate: endPair.date,
        endTime: endPair.time,
        tz: slot.timezone,
      });
    }
  }

  const creatorScheme = editingEvent
    ? getUserColorScheme(editingEvent.creator_email)
    : null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
      <div className="max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-2xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
          <div className="flex items-center gap-2.5">
            <CalendarClock className="h-5 w-5 text-indigo-600" />
            <h2 className="text-lg font-semibold text-slate-900">
              {editingEvent ? "Edit Shared Event" : "New Shared Event"}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
            aria-label="Close modal"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 px-6 py-5">
          {!isAuthenticated && (
            <div className="flex items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
              <span>Sign in with Google to create, edit, or delete events.</span>
              <button
                type="button"
                onClick={onSignIn}
                className="shrink-0 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
              >
                Sign in
              </button>
            </div>
          )}

          {editingEvent && creatorScheme && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs">
              <div className="flex items-center gap-2">
                <span
                  className={`inline-flex items-center rounded-full px-2.5 py-0.5 font-semibold ${creatorScheme.badge}`}
                >
                  {editingEvent.creator_name || editingEvent.creator_email}
                </span>
                <span className="text-slate-500">{editingEvent.creator_email}</span>
              </div>
              {editingEvent.html_link && (
                <a
                  href={editingEvent.html_link}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 font-medium text-indigo-600 hover:underline"
                >
                  Google Calendar <ExternalLink className="h-3.5 w-3.5" />
                </a>
              )}
            </div>
          )}

          {conflict && (
            <div className="space-y-3 rounded-xl border border-rose-300 bg-rose-50 p-4">
              <div className="flex items-start gap-2.5">
                <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-600" />
                <div className="space-y-1 text-sm">
                  <p className="font-semibold text-rose-900">
                    Scheduling Conflict Detected
                  </p>
                  <p className="text-rose-800">{conflict.message}</p>
                  {conflict.conflicts.map((c) => (
                    <div
                      key={c.event_id}
                      className="mt-1 rounded-lg bg-white/80 px-2.5 py-1.5 text-xs text-rose-900 ring-1 ring-rose-200"
                    >
                      <span className="font-semibold">{c.title}</span> — booked by{" "}
                      <span className="font-semibold">{c.owner_name}</span> (
                      {c.owner_email}) from{" "}
                      {formatTimeInZone(c.start_utc, conflict.timezone)} to{" "}
                      {formatTimeInZone(c.end_utc, conflict.timezone)}
                    </div>
                  ))}
                </div>
              </div>

              {conflict.alternative_slots.length > 0 && (
                <div className="space-y-2 border-t border-rose-200 pt-3">
                  <p className="text-xs font-semibold uppercase tracking-wide text-rose-900">
                    One-Click Open Alternative Slots
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {conflict.alternative_slots.map((slot) => (
                      <button
                        key={slot.start_utc}
                        type="button"
                        onClick={() => applySuggestion(slot, true)}
                        className="rounded-lg border border-emerald-300 bg-white px-3 py-1.5 text-xs font-semibold text-emerald-800 shadow-xs transition hover:border-emerald-500 hover:bg-emerald-50"
                      >
                        Book {slot.label}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {errorMsg && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
              {errorMsg}
            </div>
          )}

          <div>
            <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Event Title
            </label>
            <input
              type="text"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Architecture Review"
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Start Date
              </label>
              <input
                type="date"
                required
                value={date}
                onChange={(e) => {
                  setDate(e.target.value);
                  if (endDate < e.target.value) setEndDate(e.target.value);
                }}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Start Time
              </label>
              <input
                type="time"
                required
                value={startTime}
                onChange={(e) => setStartTime(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                End Date
              </label>
              <input
                type="date"
                required
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                End Time
              </label>
              <input
                type="time"
                required
                value={endTime}
                onChange={(e) => setEndTime(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Time Zone
            </label>
            <select
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            >
              {SUPPORTED_TIMEZONES.map((tz) => (
                <option key={tz.value} value={tz.value}>
                  {tz.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
              Description
            </label>
            <textarea
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional meeting agenda or notes"
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <div className="flex items-center justify-between border-t border-slate-100 pt-4">
            {editingEvent ? (
              <button
                type="button"
                onClick={handleDelete}
                disabled={deleting || !isAuthenticated}
                className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-sm font-medium text-rose-700 transition hover:bg-rose-100 disabled:opacity-50"
              >
                {deleting ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Trash2 className="h-4 w-4" />
                )}
                Delete
              </button>
            ) : (
              <span />
            )}

            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={onClose}
                className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting || !isAuthenticated}
                className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-700 disabled:opacity-50"
              >
                {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                {editingEvent ? "Save Changes" : "Create Event"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
