import { Badge } from '../ui';
import { formatDate, formatTime } from '../../lib/dates';

const when = (time) => (time ? formatTime(time) : 'All day');
const shortDate = (iso) => formatDate(iso, { month: 'short', day: 'numeric' });

function Group({ title, children }) {
  return (
    <div>
      <p className="text-xs font-medium uppercase tracking-wide text-muted">{title}</p>
      <div className="mt-1">{children}</div>
    </div>
  );
}

/** One session that gets another date, with the server's warnings on it. */
export function MoveRow({ move }) {
  const place =
    move.to_date && move.from_location !== move.to_location
      ? ` · ${move.from_location ?? 'no place'} → ${move.to_location ?? 'no place'}`
      : '';
  return (
    <li className="py-1.5">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="text-sm font-medium">{move.title}</span>
        {move.presenters.length > 0 && (
          <span className="text-xs text-muted">{move.presenters.join(', ')}</span>
        )}
        {move.holiday && <Badge tone="warning">Holiday: {move.holiday}</Badge>}
        {move.on_time_off.length > 0 && (
          <Badge tone="warning">On time off: {move.on_time_off.join(', ')}</Badge>
        )}
      </div>
      <p className="mt-0.5 text-xs text-muted">
        {formatDate(move.from_date)} → {move.to_date ? formatDate(move.to_date) : 'no date left'}
        {move.to_date &&
          move.from_start_time !== move.to_start_time &&
          ` · ${when(move.from_start_time)} → ${when(move.to_start_time)}`}
        {place}
      </p>
    </li>
  );
}

/** The moved sessions of a change, complete: no session outside this list changes date. */
export function MoveList({ moves }) {
  return (
    <ul className="divide-y divide-line">
      {moves.map((move) => (
        <MoveRow key={move.session_id} move={move} />
      ))}
    </ul>
  );
}

const MAX_DATES = 24;

function Dates({ dates }) {
  const shown = dates.slice(0, MAX_DATES);
  return (
    <p className="flex flex-wrap gap-1">
      {shown.map((date) => (
        <span key={date} className="rounded border border-line bg-raised px-1.5 py-0.5 text-xs">
          {shortDate(date)}
        </span>
      ))}
      {dates.length > shown.length && (
        <span className="text-xs text-muted">+{dates.length - shown.length} more</span>
      )}
    </p>
  );
}

/**
 * What saving a series would do (or did): the answer of POST/PUT /series.
 * Sessions nobody had touched are removed; filled-in ones stay as extra dates.
 */
export function ChangeSummary({ data }) {
  const { created = [], moved = [], updated = 0, removed = [], kept = [], holidays = [] } = data;
  // A weekly conference moves 52 dates; only those with a talk need a look.
  const isOpen = (move) => !move.presenters.length && move.title === data.series?.name && !move.holiday && move.to_date;
  const open = moved.filter(isOpen);
  const listed = open.length > 5 ? moved.filter((move) => !isOpen(move)) : moved;
  const nothing =
    !created.length && !moved.length && !updated && !removed.length && !kept.length && !holidays.length;
  if (nothing) return <p className="text-sm text-muted">Nothing would change.</p>;
  return (
    <div className="space-y-3">
      {created.length > 0 && (
        <Group title={`${created.length} new ${created.length === 1 ? 'date' : 'dates'}`}>
          <Dates dates={created} />
        </Group>
      )}
      {moved.length > 0 && (
        <Group title={moved.length === 1 ? '1 session gets another date' : `${moved.length} sessions get another date`}>
          {listed.length > 0 && <MoveList moves={listed} />}
          {listed.length < moved.length && (
            <p className="py-1 text-sm text-muted">
              {listed.length > 0 && 'Also '}
              {moved.length - listed.length} sessions nobody has filled in yet, the first from{' '}
              {formatDate(open[0].from_date)} to {formatDate(open[0].to_date)}.
            </p>
          )}
        </Group>
      )}
      {updated > 0 && (
        <p className="text-sm text-muted">
          {updated} {updated === 1 ? 'session' : 'sessions'} get the new usual time or place. Sessions
          with a time of their own keep it.
        </p>
      )}
      {removed.length > 0 && (
        <Group title={`${removed.length} ${removed.length === 1 ? 'date' : 'dates'} removed`}>
          <Dates dates={removed} />
          <p className="mt-1 text-xs text-muted">Only sessions nobody had touched.</p>
        </Group>
      )}
      {kept.length > 0 && (
        <Group title={`${kept.length} filled-in ${kept.length === 1 ? 'session' : 'sessions'} stay`}>
          <ul className="divide-y divide-line">
            {kept.map((item) => (
              <li key={item.session_id} className="py-1.5 text-sm">
                <span className="font-medium">{item.title}</span>
                {item.presenters.length > 0 && (
                  <span className="text-xs text-muted"> · {item.presenters.join(', ')}</span>
                )}
                <span className="block text-xs text-muted">
                  {formatDate(item.date)} — the new rule has no date for it, so it stays where it is.
                </span>
              </li>
            ))}
          </ul>
        </Group>
      )}
      {holidays.length > 0 && (
        <Group title="Upcoming sessions on a holiday">
          <ul className="space-y-1">
            {holidays.map((flag) => (
              <li key={`${flag.session_id}-${flag.date}`} className="flex flex-wrap items-center gap-2 text-sm">
                <Badge tone="warning">{formatDate(flag.date)}</Badge>
                <span>{flag.name}</span>
              </li>
            ))}
          </ul>
          <p className="mt-1 text-xs text-muted">Holidays are flagged, never skipped.</p>
        </Group>
      )}
    </div>
  );
}