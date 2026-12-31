import { useState } from 'react';
import { ShiftDot } from '../ui';
import { ShiftChip } from './ShiftChip';
import { linesFor } from './grouping';

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MAX_CHIPS = 3;
const CROWDED = 4; // a day with more shifts than this reads better as one line per type

/**
 * Month calendar grid. Weekends and holidays are shaded; chips show fellow +
 * shift-type colour. On a crowded day (`compact`) the cell becomes one line per
 * shift type, for the chief with "2/3" counts and open places marked; a click
 * on the day opens the names panel. Otherwise a chief clicks a day to add, a chip
 * to edit; a fellow clicks their own chip to request a swap.
 */
export function MonthGrid({
  year,
  month,
  shifts,
  holidayMap,
  today,
  isChief,
  viewerId,
  onDayClick,
  onChipClick,
  coverage = null,
  compact = false,
  panelMode = false,
  shiftTypes = [],
}) {
  const [expanded, setExpanded] = useState(null); // the one day that shows all its shifts
  const firstWeekday = new Date(year, month, 1).getDay();
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  const byDate = new Map();
  shifts.forEach((shift) => {
    if (!byDate.has(shift.date)) byDate.set(shift.date, []);
    byDate.get(shift.date).push(shift);
  });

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
          const iso = `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
          const weekend = index % 7 === 0 || index % 7 === 6;
          const holiday = holidayMap[iso];
          const dayShifts = byDate.get(iso) ?? [];
          const isToday = iso === today;
          const clickable = onDayClick ?? null;
          // Crowded days read as one line per type; a filtered month (one service
          // or person) keeps names in the cells. A type with nobody on it yet is
          // what the chief is looking for, so coverage adds those lines.
          const needs = compact && coverage?.[iso] ? Object.values(coverage[iso]) : [];
          const crowded = dayShifts.length > CROWDED || needs.reduce((sum, cell) => sum + cell.needed, 0) > CROWDED;
          const lines = compact && crowded ? linesFor(dayShifts, needs, shiftTypes) : null;
          return (
            <div
              key={iso}
              role={clickable ? 'button' : undefined}
              tabIndex={clickable ? 0 : undefined}
              aria-label={clickable ? (panelMode ? `See who covers ${iso}` : `Add a shift on ${iso}`) : undefined}
              onClick={clickable ? () => clickable(iso) : undefined}
              onKeyDown={
                clickable
                  ? (e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        clickable(iso);
                      }
                    }
                  : undefined
              }
              className={`flex min-h-20 min-w-0 flex-col gap-1 p-1 sm:min-h-24 ${
                holiday ? 'bg-raised' : weekend ? 'bg-raised/50' : 'bg-surface'
              } ${clickable ? 'cursor-pointer hover:bg-accent-soft/50' : ''}`}
            >
              <div className="flex items-center gap-1">
                <span
                  className={`flex h-5 w-5 items-center justify-center rounded-full text-xs tabular-nums ${
                    isToday ? 'bg-primary-600 font-semibold text-white' : 'text-muted'
                  }`}
                >
                  {day}
                </span>
                {holiday && (
                  <span className="hidden truncate text-xs text-muted sm:inline" title={holiday}>
                    {holiday}
                  </span>
                )}
              </div>
              {lines ? (
                lines.map((row) => {
                  const cell = coverage?.[iso]?.[row.key];
                  const open = cell?.open ?? 0;
                  const names = row.shifts.map((s) => s.fellow_name).join(', ');
                  const mine = !isChief && row.shifts.some((s) => s.fellow_id === viewerId);
                  return (
                    <div
                      key={row.key}
                      className={`flex min-w-0 items-center gap-1 rounded px-0.5 text-xs ${mine ? 'bg-accent-soft font-medium' : ''}`}
                      title={`${row.name}: ${names || 'nobody yet'}${open ? ` (${open} open)` : ''}`}
                    >
                      <ShiftDot color={row.color} />
                      <span className="min-w-0 truncate">{row.name}</span>
                      {/* The colour marks open places; the title and the day panel say it in words. */}
                      <span
                        className={`ml-auto shrink-0 tabular-nums ${
                          open ? 'rounded bg-amber-100 px-1 font-medium text-amber-950 dark:bg-amber-500/10 dark:text-amber-200' : 'text-muted'
                        }`}
                      >
                        {cell ? `${cell.assigned}/${cell.needed}` : row.shifts.length}
                      </span>
                    </div>
                  );
                })
              ) : (
                <>
                  {(expanded === iso ? dayShifts : dayShifts.slice(0, MAX_CHIPS)).map((shift) => (
                    <ShiftChip
                      key={shift.id}
                      shift={shift}
                      viewerId={viewerId}
                      isChief={isChief}
                      interactive={isChief || shift.fellow_id === viewerId}
                      onClick={onChipClick}
                    />
                  ))}
                  {dayShifts.length > MAX_CHIPS && (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        setExpanded(expanded === iso ? null : iso);
                      }}
                      onKeyDown={(e) => e.stopPropagation()} // the day cell also reacts to Enter
                      className="self-start rounded px-1 text-xs font-medium text-accent hover:underline"
                    >
                      {expanded === iso ? 'Show fewer' : `+${dayShifts.length - MAX_CHIPS} more`}
                    </button>
                  )}
                </>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}