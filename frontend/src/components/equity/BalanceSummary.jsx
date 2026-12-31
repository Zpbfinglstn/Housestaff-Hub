import { Badge } from '../ui';
import { formatPoints } from '../../lib/points';
import { wordForms } from '../../lib/words';

const count = (value) => String(value);

/**
 * The answer first: how far apart the busiest and the least busy fellow are.
 * One shift cannot be split, so a gap of up to one shift is as even as it gets.
 * With exempt days, or a pooled (limited) shift, the fair totals differ, so
 * compare the distance from each fellow's own share.
 */
export function BalanceSummary({ fellows, heaviestShift, pooled = false }) {
  const forms = wordForms();
  const exemptions = fellows.some((f) => f.exempt_days > 0) || pooled;
  const signed = (value) => `${value > 0 ? '+' : value < 0 ? '−' : ''}${formatPoints(Math.abs(value))}`;
  const measures = [
    exemptions
      ? { label: 'Points against fair share', key: 'delta_from_expected', format: signed, formatGap: formatPoints, limit: heaviestShift, even: 'Within one shift' }
      : { label: 'Points', key: 'weighted_points', format: formatPoints, limit: heaviestShift, even: 'Within one shift' },
    { label: 'Weekends worked', key: 'weekends_worked', format: count, limit: 1, even: 'Within one' },
    { label: 'Holiday shifts', key: 'holiday_shifts', format: count, limit: 1, even: 'Within one' },
  ];
  return (
    <dl className="grid gap-4 sm:grid-cols-3">
      {measures.map(({ label, key, format, formatGap = format, limit, even }) => {
        const values = fellows.map((f) => f[key]);
        const [low, high] = [Math.min(...values), Math.max(...values)];
        const gap = high - low;
        return (
          <div key={key} className="rounded-lg border border-line bg-surface px-4 py-3">
            <dt className="flex items-center justify-between gap-2 text-sm text-muted">
              {label}
              <Badge tone={gap <= limit ? 'success' : 'warning'}>
                {gap === 0 ? 'Equal' : gap <= limit ? even : 'Uneven'}
              </Badge>
            </dt>
            <dd className="mt-1">
              <span className="text-lg font-semibold tabular-nums">
                {gap === 0 ? format(low) : `${format(low)} to ${format(high)}`}
              </span>
              <span className="ml-2 text-xs text-muted">per {forms.one}, gap {formatGap(gap)}</span>
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
