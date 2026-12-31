import { formatPoints } from '../../lib/points';

/** Horizontal bar chart of weighted points, built with plain divs (no chart library). */
export function PointsChart({ fellows }) {
  const max = Math.max(...fellows.map((f) => f.weighted_points), 1);
  return (
    <div className="space-y-2">
      {fellows.map((f) => (
        <div key={f.fellow_id} className="flex items-center gap-3">
          <span className="w-28 shrink-0 truncate text-sm sm:w-44" title={f.name}>
            {f.name}
          </span>
          <div className="h-5 min-w-0 flex-1 rounded bg-raised">
            <div
              className="h-5 rounded bg-accent"
              style={{ width: `${Math.max((f.weighted_points / max) * 100, f.weighted_points > 0 ? 2 : 0)}%` }}
              role="img"
              aria-label={`${f.name}: ${formatPoints(f.weighted_points)} points`}
            />
          </div>
          <span className="w-12 shrink-0 text-right text-sm tabular-nums text-muted">
            {formatPoints(f.weighted_points)}
          </span>
        </div>
      ))}
    </div>
  );
}