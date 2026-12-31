/**
 * The API sends dates as 'YYYY-MM-DD'. `new Date('2026-09-04')` is midnight UTC
 * and shows the day before in America, so always go through parseDate().
 */
const pad = (n) => String(n).padStart(2, '0');

export function parseDate(iso) {
  const [year, month, day] = iso.split('-').map(Number);
  return new Date(year, month - 1, day);
}

export function toISO(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

let timeZone; // the program's, from the session; until then the browser's

export function setTimeZone(name) {
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: name });
    timeZone = name;
  } catch {
    timeZone = undefined; // a browser that does not know the zone
  }
}

/** Today for the program, wherever the browser is. Never use toISO(new Date()). */
export function todayISO() {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date());
  const part = (type) => parts.find((p) => p.type === type).value;
  return `${part('year')}-${part('month')}-${part('day')}`;
}

export function addDays(iso, days) {
  const date = parseDate(iso);
  date.setDate(date.getDate() + days);
  return toISO(date);
}

/** Whole days from `from` to `to`; negative when `to` is earlier. */
export function daysBetween(from, to) {
  return Math.round((parseDate(to) - parseDate(from)) / 86_400_000);
}

let academicStartMonth = 7; // the program's, from the session; July until then

export function setAcademicStartMonth(month) {
  const value = Number(month);
  academicStartMonth = value >= 1 && value <= 12 ? value : 7;
}

/** The academic year that contains the date: the start month to the month
 *  before. */
export function academicYear(iso = todayISO()) {
  const date = parseDate(iso);
  const month = academicStartMonth;
  const first = date.getMonth() + 1 >= month ? date.getFullYear() : date.getFullYear() - 1;
  const end = new Date(first + 1, month - 1, 1);
  end.setDate(end.getDate() - 1);
  return { start: `${first}-${pad(month)}-01`, end: toISO(end) };
}

/** 'Fri, Sep 4' by default; pass Intl options for another shape. */
export function formatDate(iso, options = { weekday: 'short', month: 'short', day: 'numeric' }) {
  return parseDate(iso).toLocaleDateString('en-US', options);
}

/** 'Sep 5–6' or 'Oct 31 – Nov 1' */
export function formatRange(start, end) {
  const short = { month: 'short', day: 'numeric' };
  if (start === end) return formatDate(start, short);
  if (start.slice(0, 7) === end.slice(0, 7)) return `${formatDate(start, short)}–${parseDate(end).getDate()}`;
  return `${formatDate(start, short)} – ${formatDate(end, short)}`;
}

/** 'Today', 'Tomorrow', 'in 5 days', '3 days ago' */
export function relativeDay(iso, today = todayISO()) {
  const days = daysBetween(today, iso);
  if (days === 0) return 'Today';
  if (days === 1) return 'Tomorrow';
  if (days === -1) return 'Yesterday';
  return days > 0 ? `in ${days} days` : `${-days} days ago`;
}

/** '13:30:00' -> '1:30 PM' */
export function formatTime(time) {
  const [hour, minute] = time.split(':').map(Number);
  return `${hour % 12 || 12}:${pad(minute)} ${hour < 12 ? 'AM' : 'PM'}`;
}

/** For created_at / decided_at: UTC without a zone suffix, shown in the program's time zone. */
export function formatTimestamp(
  value,
  options = { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' },
) {
  return new Date(`${value}Z`).toLocaleString('en-US', { timeZone, ...options });
}
