import { formatDate } from '../../lib/dates';
import { SessionChip } from './chips';

/** Day-by-day list of the month's sessions; the narrow-screen companion to ConferenceGrid. */
export function ConferenceDayList({ year, month, sessions, today, onDayClick, onSessionClick }) {
  const prefix = `${year}-${String(month + 1).padStart(2, '0')}`;
  const byDate = new Map();
  sessions
    .filter((session) => session.date.startsWith(prefix))
    .forEach((session) => {
      if (!byDate.has(session.date)) byDate.set(session.date, []);
      byDate.get(session.date).push(session);
    });

  const dates = [...byDate.keys()].sort();
  if (!dates.length) {
    return <p className="px-4 py-8 text-center text-sm text-muted">Nothing scheduled this month.</p>;
  }
  return (
    <ul className="divide-y divide-line">
      {dates.map((date) => (
        <li key={date} className="px-4 py-2.5">
          <div className="mb-1.5 flex flex-wrap items-baseline gap-2">
            <span className={`text-sm font-medium ${date === today ? 'text-accent' : ''}`}>
              {formatDate(date)}
              {date === today && ' · Today'}
            </span>
            {onDayClick && (
              <button
                type="button"
                onClick={() => onDayClick(date)}
                className="ml-auto text-xs font-medium text-accent hover:underline touch:min-h-9"
              >
                + Add session
              </button>
            )}
          </div>
          <div className="grid grid-cols-1 gap-1.5">
            {byDate.get(date).map((session) => (
              <SessionChip
                key={session.id}
                session={session}
                onClick={onSessionClick}
                full
              />
            ))}
          </div>
        </li>
      ))}
    </ul>
  );
}