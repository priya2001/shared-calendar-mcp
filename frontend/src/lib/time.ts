export const SUPPORTED_TIMEZONES = [
  { value: "Asia/Kolkata", label: "IST (Asia/Kolkata)" },
  { value: "UTC", label: "UTC" },
  { value: "America/New_York", label: "EST/EDT (America/New_York)" },
  { value: "America/Los_Angeles", label: "PST/PDT (America/Los_Angeles)" },
  { value: "Europe/London", label: "GMT/BST (Europe/London)" },
  { value: "Asia/Singapore", label: "SGT (Asia/Singapore)" },
];

export interface ZonedParts {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
  second: number;
  dateKey: string; // YYYY-MM-DD
}

export function getZonedParts(dateInput: Date | string, timeZone: string): ZonedParts {
  const date = typeof dateInput === "string" ? new Date(dateInput) : dateInput;
  const formatter = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
  const parts = formatter.formatToParts(date);
  const lookup = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((p) => p.type === type)?.value ?? "00";

  const year = Number(lookup("year"));
  const month = Number(lookup("month"));
  const day = Number(lookup("day"));
  const hour = Number(lookup("hour")) % 24;
  const minute = Number(lookup("minute"));
  const second = Number(lookup("second"));
  const dateKey = `${String(year).padStart(4, "0")}-${String(month).padStart(
    2,
    "0"
  )}-${String(day).padStart(2, "0")}`;

  return { year, month, day, hour, minute, second, dateKey };
}

export function formatTimeInZone(dateInput: Date | string, timeZone: string): string {
  const date = typeof dateInput === "string" ? new Date(dateInput) : dateInput;
  return new Intl.DateTimeFormat("en-US", {
    timeZone,
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  }).format(date);
}

export function formatDayHeader(dateKey: string): {
  weekday: string;
  dayNum: string;
  monthLabel: string;
} {
  const [y, m, d] = dateKey.split("-").map(Number);
  const utcMidday = new Date(Date.UTC(y, m - 1, d, 12, 0, 0));
  return {
    weekday: new Intl.DateTimeFormat("en-US", {
      weekday: "short",
      timeZone: "UTC",
    }).format(utcMidday),
    dayNum: String(d),
    monthLabel: new Intl.DateTimeFormat("en-US", {
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    }).format(utcMidday),
  };
}

export function addDaysToDateKey(dateKey: string, deltaDays: number): string {
  const [y, m, d] = dateKey.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays, 12, 0, 0));
  return dt.toISOString().slice(0, 10);
}

export function getWeekDateKeys(anchorDateKey: string): string[] {
  const [y, m, d] = anchorDateKey.split("-").map(Number);
  const anchor = new Date(Date.UTC(y, m - 1, d, 12, 0, 0));
  const dayOfWeek = anchor.getUTCDay(); // 0 = Sun, 1 = Mon
  const mondayOffset = dayOfWeek === 0 ? -6 : 1 - dayOfWeek;
  const monday = addDaysToDateKey(anchorDateKey, mondayOffset);
  return Array.from({ length: 7 }, (_, i) => addDaysToDateKey(monday, i));
}

export function toLocalInputPair(
  isoString: string,
  timeZone: string
): { date: string; time: string } {
  const parts = getZonedParts(isoString, timeZone);
  return {
    date: parts.dateKey,
    time: `${String(parts.hour).padStart(2, "0")}:${String(parts.minute).padStart(
      2,
      "0"
    )}`,
  };
}

export function buildNaiveDateTimeString(date: string, time: string): string {
  return `${date}T${time}:00`;
}

export function getUserColorScheme(email: string): {
  bg: string;
  border: string;
  text: string;
  badge: string;
  dot: string;
} {
  const palettes = [
    {
      bg: "bg-emerald-50 hover:bg-emerald-100/90",
      border: "border-l-4 border-emerald-500 border-emerald-200",
      text: "text-emerald-950",
      badge: "bg-emerald-600 text-white",
      dot: "bg-emerald-500",
    },
    {
      bg: "bg-indigo-50 hover:bg-indigo-100/90",
      border: "border-l-4 border-indigo-500 border-indigo-200",
      text: "text-indigo-950",
      badge: "bg-indigo-600 text-white",
      dot: "bg-indigo-500",
    },
    {
      bg: "bg-amber-50 hover:bg-amber-100/90",
      border: "border-l-4 border-amber-500 border-amber-200",
      text: "text-amber-950",
      badge: "bg-amber-600 text-white",
      dot: "bg-amber-500",
    },
    {
      bg: "bg-rose-50 hover:bg-rose-100/90",
      border: "border-l-4 border-rose-500 border-rose-200",
      text: "text-rose-950",
      badge: "bg-rose-600 text-white",
      dot: "bg-rose-500",
    },
  ];
  const normalized = email.trim().toLowerCase();
  let hash = 0;
  for (let i = 0; i < normalized.length; i++) {
    hash = (hash * 31 + normalized.charCodeAt(i)) >>> 0;
  }
  return palettes[hash % palettes.length];
}
