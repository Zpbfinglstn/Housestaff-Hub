import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react';
import { Badge, Card } from '../ui';
import { formatDate } from '../../lib/dates';

/** One sortable table header. `short` replaces the label on phones. */
export function SortButton({ column, dir, onClick }) {
  const Icon = dir === 'asc' ? ArrowUp : dir === 'desc' ? ArrowDown : ArrowUpDown;
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-1 font-medium hover:text-ink touch:min-h-9 ${
        column.key === 'name' ? 'text-left' : 'text-right'
      }`}
    >
      {column.short && <span className="sm:hidden">{column.short}</span>}
      <span className={column.short ? 'hidden sm:inline' : ''}>{column.label}</span>
      <Icon className={`h-3 w-3 shrink-0 ${dir ? '' : 'opacity-40'}`} aria-hidden="true" />
    </button>
  );
}

/** Colour, sign and arrow: never colour alone. */
export function DeltaBadge({ delta }) {
  if (delta === 0) return <Badge tone="neutral">0</Badge>;
  const above = delta > 0;
  const Icon = above ? ArrowUp : ArrowDown;
  return (
    <Badge tone={above ? 'warning' : 'info'}>
      <Icon className="mr-0.5 h-3 w-3" aria-hidden="true" />
      {above ? '+' : '-'}
      {Math.abs(delta).toFixed(2)}
    </Badge>
  );
}

/** The scheduling checks, with the note the server sends beside them. */
export function WarningsCard({ fellows, note }) {
  const rows = fellows.flatMap((f) => f.warnings.map((w) => ({ ...w, name: f.name })));
  return (
    <Card title={`Scheduling checks (${rows.length})`} flush>
      <p className="border-b border-line px-4 py-2 text-xs text-muted">{note}</p>
      {rows.length ? (
        <ul className="max-h-96 divide-y divide-line overflow-y-auto">
          {rows.map((w, i) => (
            <li key={i} className="px-4 py-2 text-sm">
              <span className="font-medium">{w.name}</span>
              <span className="text-muted">
                {': '}
                {w.message}
                {w.dates?.length > 0 && ` (${w.dates.map((date) => formatDate(date)).join(', ')})`}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="px-4 py-3 text-sm text-muted">No scheduling warnings in this range.</p>
      )}
    </Card>
  );
}