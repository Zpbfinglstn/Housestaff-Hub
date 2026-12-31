import { Link } from 'react-router-dom';
import { Badge } from '../ui';
import { formatDate } from '../../lib/dates';

/** The four article statuses, with the Badge tone each one uses. */
export const ARTICLE_STATUSES = [
  { value: 'proposed', label: 'Proposed', tone: 'neutral' },
  { value: 'assigned', label: 'Assigned', tone: 'info' },
  { value: 'presented', label: 'Presented', tone: 'success' },
  { value: 'in_pool', label: 'In pool', tone: 'accent' },
];

export const statusMeta = (value) =>
  ARTICLE_STATUSES.find((s) => s.value === value) ?? { value, label: value, tone: 'neutral' };

/** '2026-12-26T10:00:00' -> 'Dec 26, 2026'. With the year: the library spans several. */
export const dayOf = (timestamp) =>
  formatDate(String(timestamp).slice(0, 10), { month: 'short', day: 'numeric', year: 'numeric' });

export function StatusBadge({ status }) {
  const meta = statusMeta(status);
  return <Badge tone={meta.tone}>{meta.label}</Badge>;
}

/** Small segmented control for a short filter set. */
export function Segmented({ label, items, value, onChange }) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1">
      {items.map((item) => (
        <button
          key={item.value}
          type="button"
          aria-pressed={item.value === value}
          onClick={() => onChange(item.value)}
          className={`rounded-md px-3 py-1.5 text-sm font-medium transition-colors touch:min-h-9 ${
            item.value === value
              ? 'bg-accent-soft text-accent'
              : 'text-muted hover:bg-raised hover:text-ink'
          }`}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}

/** Prev/next plus "Showing x–y of N"; renders nothing when there is nothing to page. */
export function Pagination({ offset, limit, total, onPage }) {
  if (!total) return null;
  const from = offset + 1;
  const to = Math.min(offset + limit, total);
  return (
    <div className="flex items-center justify-between gap-3 border-t border-line px-4 py-2.5">
      <button
        type="button"
        disabled={offset === 0}
        onClick={() => onPage(Math.max(0, offset - limit))}
        className="rounded-md px-3 py-1.5 text-sm font-medium text-muted transition-colors hover:bg-raised hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 touch:min-h-9"
      >
        Previous
      </button>
      <span className="text-xs text-muted">
        Showing {from}–{to} of {total}
      </span>
      <button
        type="button"
        disabled={offset + limit >= total}
        onClick={() => onPage(offset + limit)}
        className="rounded-md px-3 py-1.5 text-sm font-medium text-muted transition-colors hover:bg-raised hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 touch:min-h-9"
      >
        Next
      </button>
    </div>
  );
}

/** One labelled chip: colour dot, name, optional count. */
export function LabelChip({ label, count, active = false, onClick }) {
  const Tag = onClick ? 'button' : 'span';
  return (
    <Tag
      {...(onClick ? { type: 'button', 'aria-pressed': active, onClick } : {})}
      className={`inline-flex max-w-full items-center gap-1.5 rounded-md border px-2 py-1 text-xs font-medium transition-colors ${
        active
          ? 'border-accent bg-accent-soft text-accent'
          : 'border-line text-muted hover:text-ink'
      } ${onClick ? 'touch:min-h-8' : ''}`}
    >
      <span
        aria-hidden="true"
        className="h-2 w-2 shrink-0 rounded-full"
        style={{ backgroundColor: label.color || 'rgb(var(--muted))' }}
      />
      <span className="truncate">{label.name}</span>
      {count !== undefined && <span className="tabular-nums">{count}</span>}
    </Tag>
  );
}

/** A ranked hit from the semantic search endpoint. */
export function SearchResultCard({ item }) {
  return (
    <article className="p-4">
      <div className="flex items-start justify-between gap-3">
        <h3 className="min-w-0 text-sm font-semibold">
          <Link to={`/articles/${item.article_id}`} className="line-clamp-2 hover:text-accent">
            {item.title}
          </Link>
        </h3>
        <Badge tone="accent">{Math.round(item.similarity * 100)}% match</Badge>
      </div>
      {item.abstract && <p className="mt-1.5 line-clamp-2 text-sm text-muted">{item.abstract}</p>}
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
        {item.doi && <span>{item.doi}</span>}
        {item.presentations?.length > 0 && (
          <span>
            Presented by{' '}
            {item.presentations.map((p) => `${p.fellow_name} (${p.date})`).join(', ')}
          </span>
        )}
      </div>
    </article>
  );
}