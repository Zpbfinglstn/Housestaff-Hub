/**
 * Desktop month grid for the Rotations page: weekday header, day cells and
 * per-fellow assignment chips. Phones get the day list in RotationScheduleView.
 */

export const MONTHS = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

// Categorical identity colours for fellows (like shift-type colours): the
// light/dark pairs keep the chips readable in both themes.
const AVATAR_COLORS = [
  'bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-200',
  'bg-sky-100 text-sky-800 dark:bg-sky-500/20 dark:text-sky-200',
  'bg-amber-100 text-amber-900 dark:bg-amber-500/20 dark:text-amber-200',
  'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-200',
  'bg-violet-100 text-violet-800 dark:bg-violet-500/20 dark:text-violet-200',
  'bg-pink-100 text-pink-800 dark:bg-pink-500/20 dark:text-pink-200',
  'bg-teal-100 text-teal-800 dark:bg-teal-500/20 dark:text-teal-200',
  'bg-orange-100 text-orange-800 dark:bg-orange-500/20 dark:text-orange-200',
];

/** Stable colour for a fellow's name, so the legend, filter and chips agree. */
export const getFellowColor = (name) => {
  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = name.charCodeAt(i) + ((hash << 5) - hash);
  return AVATAR_COLORS[Math.abs(hash) % AVATAR_COLORS.length];
};

const pad = (n) => String(n).padStart(2, '0');

function AssignmentChip({ entry }) {
  const full = [
    entry.fellow_name,
    entry.rotation ? `(${entry.rotation})` : '',
    entry.am ? `AM: ${entry.am}` : '',
    entry.pm ? `PM: ${entry.pm}` : '',
  ]
    .filter(Boolean)
    .join(' — ');

  return (
    <div
      title={full}
      className={`overflow-hidden rounded-md px-1 py-0.5 text-xs leading-tight ${getFellowColor(entry.fellow_name)}`}
    >
      <span className="font-semibold">{entry.fellow_name.split(' ')[0]}</span>
      {entry.am && <span className="block truncate">AM {entry.am}</span>}
      {entry.pm && <span className="block truncate">PM {entry.pm}</span>}
    </div>
  );
}

/**
 * Monday-first month grid. `byDate` maps 'YYYY-MM-DD' to the entries to show;
 * days outside the uploaded range are dimmed, today is highlighted.
 */
export function RotationMonthGrid({ viewYear, viewMonth, byDate, startDate, endDate, today }) {
  const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
  const firstWeekday = (new Date(viewYear, viewMonth, 1).getDay() + 6) % 7;

  return (
    <div>
      <div className="mb-1.5 hidden grid-cols-7 gap-1.5 sm:grid">
        {WEEKDAYS.map((day) => (
          <div
            key={day}
            className="py-1 text-center text-xs font-semibold uppercase tracking-wider text-muted"
          >
            {day}
          </div>
        ))}
      </div>
      <div className="hidden grid-cols-7 gap-1.5 sm:grid">
        {Array.from({ length: firstWeekday }).map((_, i) => (
          <div key={`empty-${i}`} className="min-h-[110px]" />
        ))}
        {Array.from({ length: daysInMonth }).map((_, idx) => {
          const day = idx + 1;
          const date = `${viewYear}-${pad(viewMonth + 1)}-${pad(day)}`;
          const entries = byDate[date] || [];
          const isToday = date === today;
          const inRange = date >= startDate && date <= endDate;

          return (
            <div
              key={day}
              className={`relative flex min-h-[110px] flex-col overflow-hidden rounded-lg border p-1 transition-colors ${
                isToday
                  ? 'border-accent bg-accent-soft'
                  : inRange
                    ? 'border-line bg-surface'
                    : 'border-line bg-canvas opacity-60'
              }`}
            >
              <div
                className={`mb-1 flex-shrink-0 text-xs font-semibold ${
                  isToday ? 'text-accent' : 'text-muted'
                }`}
              >
                {day}
              </div>
              <div className="flex flex-1 flex-col gap-0.5 overflow-hidden">
                {entries.map((entry, i) => (
                  <AssignmentChip key={i} entry={entry} />
                ))}
                {!entries.length && inRange && <span className="text-xs text-muted">—</span>}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}