import { useState } from 'react';
import { formatDate } from '../../lib/dates';
import { SessionChip } from './chips';

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MAX_CHIPS = 3;

/**
 * Month calendar of conference sessions, one chip per session in its series
 * colour. Clicking a day adds a session there; without `onDayClick` (a trainee
 * who may not add any) the days are plain cells. Clicking a chip opens it.
 */
export function ConferenceGrid({ year, month, sessions, today, onDayClick, onSessionClick }) {
  const [expanded, setExpanded] = useState(null); // the one day that shows everything
  const prefix = `${year}-${String(month + 1).padStart(2, '0')}`;
  const byDate = new Map();
  sessions
    .filter((session) => session.date.startsWith(prefix))
    .forEach((session) => {
      if (!byDate.has(session.date)) byDate.set(session.date, []);
      byDate.get(session.date).push(session);
    });

  const firstWeekday = new Date(year, month, 1).getDay();
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const cells = [...Array(firstWeekday).fill(null)];
  for (let day = 1; day <= daysInMonth; day += 1) cells.push(day);
  while (cells.length % 7 !== 0) cells.push(null);

  return (
    <div>
      <div className="grid grid-cols-7 gap-px border-b border-line bg-line" aria-hidden="true">
        {WEEKDAYS.map((name) => (
          <div key={name} className="bg-surface py-1.5 text-center text-xs font-medium text-muted">
            {name}
          </div>
        ))}
      </div>
      <div className="grid grid-cols-7 gap-px bg-line">
        {cells.map((day, index) => {
          if (day === null) return <div key={`blank-${index}`} className="min-h-20 bg-canvas sm:min-h-24" />;
          const iso = `${prefix}-${String(day).padStart(2, '0')}`;
          const entries = byDate.get(iso) ?? [];
          const isToday = iso === today;
          const weekend = index % 7 === 0 || index % 7 === 6;
          return (
            <div
              key={iso}
              {...(onDayClick && {
                role: 'button',
                tabIndex: 0,
                'aria-label': `Add a session on ${formatDate(iso, { month: 'long', day: 'numeric' })}`,
                onClick: () => onDayClick(iso),
                onKeyDown: (e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    onDayClick(iso);
                  }
                },
              })}
              className={`flex min-h-20 min-w-0 flex-col gap-1 p-1 sm:min-h-24 ${
                onDayClick ? 'cursor-pointer transition-colors hover:bg-accent-soft/50' : ''
              } ${weekend ? 'bg-raised/50' : 'bg-surface'}`}
            >
              <span
                className={`flex h-5 w-5 items-center justify-center rounded-full text-xs tabular-nums ${
                  isToday ? 'bg-primary-600 font-semibold text-white' : 'text-muted'
                }`}
              >
                {day}
              </span>
              {(expanded === iso ? entries : entries.slice(0, MAX_CHIPS)).map((session) => (
                <SessionChip
                  key={session.id}
                  session={session}
                  onClick={onSessionClick}
                />
              ))}
              {entries.length > MAX_CHIPS && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setExpanded(expanded === iso ? null : iso);
                  }}
                  onKeyDown={(e) => e.stopPropagation()} // the day cell also reacts to Enter
                  className="self-start rounded px-1 text-xs font-medium text-accent hover:underline"
                >
                  {expanded === iso ? 'Show fewer' : `+${entries.length - MAX_CHIPS} more`}
                </button>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}