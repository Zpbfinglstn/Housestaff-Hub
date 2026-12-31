import { Badge, Button, Card, Select } from '../ui';
import { formatPoints } from '../../lib/points';

/**
 * The group/level controls the equity page grows when a program uses groups or
 * limits (contract: api-pools.md): filter selects, a name search, and the
 * group/level summary. Clicking a summary row filters the table to it.
 */
export function PoolControls({
  groups,
  levels,
  groupFilter,
  levelFilter,
  search,
  onFilter,
  onSearch,
  byGroup,
  byLevel,
  showSummary,
}) {
  return (
    <div className="grid gap-4 sm:grid-cols-3">
      <Select
        label="Group"
        placeholder="All groups"
        value={groupFilter}
        onChange={(e) => onFilter('group', e.target.value)}
        options={groups.map((g) => ({ value: g.id, label: g.name }))}
      />
      <Select
        label="Level"
        placeholder="All levels"
        value={levelFilter}
        onChange={(e) => onFilter('level', e.target.value)}
        options={levels.map((level) => ({ value: String(level), label: `Level ${level}` }))}
      />
      <label className="block">
        <span className="mb-1 block text-sm font-medium">Search</span>
        <input
          type="search"
          placeholder="Find a name"
          value={search}
          onChange={(e) => onSearch(e.target.value)}
          className="h-9 w-full rounded-md border border-line bg-surface px-3 text-base text-ink sm:h-10 sm:text-sm"
        />
      </label>
      {showSummary && (byGroup.length > 0 || byLevel.length > 0) && (
        <div className="sm:col-span-3">
          <GroupSummary byGroup={byGroup} byLevel={byLevel} onPick={onFilter} active={{ groupFilter, levelFilter }} />
        </div>
      )}
    </div>
  );
}

/** One summary row: the group or level together, on average per person. */
function SummaryRow({ label, row, active, onClick }) {
  return (
    <tr
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onClick();
        }
      }}
      className={`cursor-pointer hover:bg-raised/50 ${active ? 'bg-accent-soft' : ''}`}
    >
      <td className="px-3 py-1.5 text-left font-medium">
        {label}
        {active && <Badge tone="accent" className="ml-2">Shown</Badge>}
      </td>
      <td className="px-3 py-1.5 text-right tabular-nums">{row.people}</td>
      <td className="px-3 py-1.5 text-right tabular-nums">{formatPoints(row.mean_points)}</td>
      <td className="px-3 py-1.5 text-right tabular-nums">{formatPoints(row.mean_expected)}</td>
      <td className="hidden px-3 py-1.5 text-right tabular-nums sm:table-cell">
        {formatPoints(row.lowest_delta)} to {formatPoints(row.highest_delta)}
      </td>
    </tr>
  );
}

function GroupSummary({ byGroup, byLevel, onPick, active }) {
  return (
    <Card title="Groups and levels, together" flush>
      <p className="border-b border-line px-4 py-2 text-xs text-muted">
        The same people as the table, averaged. Click a row to see just them; the fair share is per person, so this
        never replaces the table.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-line text-xs text-muted">
              <th className="px-3 py-1.5 text-left font-medium">Group or level</th>
              <th className="px-3 py-1.5 text-right font-medium">People</th>
              <th className="px-3 py-1.5 text-right font-medium">Mean points</th>
              <th className="px-3 py-1.5 text-right font-medium">Mean fair share</th>
              <th className="hidden px-3 py-1.5 text-right font-medium sm:table-cell">Furthest over / under</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {byGroup.map((row) => (
              <SummaryRow
                key={row.group_id}
                label={row.name}
                row={row}
                active={active.groupFilter === row.group_id}
                onClick={() => onPick('group', active.groupFilter === row.group_id ? '' : row.group_id)}
              />
            ))}
            {byLevel.map((row) => (
              <SummaryRow
                key={row.level ?? 'none'}
                label={row.level === null ? 'No level' : `Level ${row.level}`}
                row={row}
                active={active.levelFilter === String(row.level)}
                onClick={() => onPick('level', active.levelFilter === String(row.level) ? '' : String(row.level))}
              />
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/** The sort choices the contract offers: distance from fair share first, name as the option. */
export const SORT_OPTIONS = [
  { value: 'delta', label: 'Furthest from fair share' },
  { value: 'points', label: 'Points' },
  { value: 'name', label: 'Name' },
];