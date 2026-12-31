import { Badge, ShiftDot } from '../ui';
import { ShiftChip } from './ShiftChip';
import { linesFor } from './grouping';
import { formatDate } from '../../lib/dates';

/** "2 of 3" for the chief, who knows how many are needed; otherwise "2 people". */
const countOf = (row, cell) =>
  cell?.needed ? `${row.shifts.length} of ${cell.needed}` : `${row.shifts.length} ${row.shifts.length === 1 ? 'person' : 'people'}`;

/**
 * Day-by-day list of the shifts in range; the narrow-screen companion to
 * MonthGrid. With groups or limits in play (`byType`), each day collapses by
 * shift type so 100 people stay readable; open places show for the chief.
 */
export function ShiftList({
  shifts,
  holidayMap,
  today,
  isChief,
  viewerId,
  onDayClick,
  onChipClick,
  byType = false,
  coverage = null,
  shiftTypes = [],
}) {
  const byDate = new Map();
  shifts.forEach((shift) => {
    if (!byDate.has(shift.date)) byDate.set(shift.date, []);
    byDate.get(shift.date).push(shift);
  });
  // A day that still needs somebody belongs on the chief's list, also when nobody is on it.
  Object.entries(coverage ?? {}).forEach(([date, cells]) => {
    if (!byDate.has(date) && Object.values(cells).some((cell) => cell.open > 0)) byDate.set(date, []);
  });
  const dates = [...byDate.keys()].sort();

  if (!dates.length) {
    return <p className="px-4 py-8 text-center text-sm text-muted">No shifts in this range.</p>;
  }
  return (
    <ul className="divide-y divide-line">
      {dates.map((date) => {
        const weekend = [0, 6].includes(new Date(`${date}T12:00:00`).getDay());
        const holiday = holidayMap[date];
        const needs = Object.values(coverage?.[date] ?? {});
        const rows = linesFor(byDate.get(date), needs, shiftTypes);
        const open = needs.reduce((sum, cell) => sum + cell.open, 0);
        return (
          <li key={date} className={`px-4 py-2.5 ${holiday ? 'bg-raised' : weekend ? 'bg-raised/40' : ''}`}>
            <div className="mb-1.5 flex flex-wrap items-baseline gap-2">
              <span className={`text-sm font-medium ${date === today ? 'text-accent' : ''}`}>
                {formatDate(date)}
                {date === today && ' · Today'}
              </span>
              {holiday && <span className="text-xs text-muted">{holiday}</span>}
              {open > 0 && <Badge tone="warning">{open} open</Badge>}
              {isChief && (
                <button
                  type="button"
                  onClick={() => onDayClick(date)}
                  className="ml-auto text-xs font-medium text-accent hover:underline touch:min-h-9"
                >
                  {byType ? 'Open day' : '+ Add shift'}
                </button>
              )}
            </div>
            {byType ? (
              rows.map((row) => (
                <details key={row.key} className="mb-1 rounded-md border border-line">
                  <summary className="flex cursor-pointer items-center gap-2 px-2 py-1.5 text-sm font-medium touch:min-h-10">
                    <ShiftDot color={row.color} />
                    {row.name}
                    <span className="text-xs text-muted">
                      {countOf(row, coverage?.[date]?.[row.key])}
                    </span>
                    {row.shifts.some((s) => s.fellow_id === viewerId) && <Badge tone="accent">You</Badge>}
                  </summary>
                  <div className="grid grid-cols-1 gap-1.5 px-2 pb-2">
                    {row.shifts.map((shift) => (
                      <ShiftChip
                        key={shift.id}
                        shift={shift}
                        viewerId={viewerId}
                        isChief={isChief}
                        interactive={isChief || shift.fellow_id === viewerId}
                        full
                        onClick={onChipClick}
                      />
                    ))}
                  </div>
                </details>
              ))
            ) : (
              <div className="grid grid-cols-1 gap-1.5">
                {byDate.get(date).map((shift) => (
                  <ShiftChip
                    key={shift.id}
                    shift={shift}
                    viewerId={viewerId}
                    isChief={isChief}
                    interactive={isChief || shift.fellow_id === viewerId}
                    full
                    onClick={onChipClick}
                  />
                ))}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}