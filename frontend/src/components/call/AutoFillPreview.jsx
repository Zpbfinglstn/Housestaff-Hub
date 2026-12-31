import { useState } from 'react';
import { Badge, Button, Checkbox, ShiftDot } from '../ui';
import { CircleAlert } from 'lucide-react';
import { formatDate, formatRange } from '../../lib/dates';
import { formatPoints } from '../../lib/points';
import { wordForms } from '../../lib/words';

const CONSTRAINTS = {
  back_to_back: 'shifts on consecutive days',
  consecutive_weekend: 'two weekends in a row',
  same_day: 'two shifts on one day',
  weekend_as_block: 'weekend split between {many}',
};

/** The server's two reasons for an unfilled place, in words that say what to do. */
const UNMET = {
  'no available fellow': 'everybody who may take it is away or already on call',
  'nobody is eligible': 'nobody has the level or group it needs. Change it with the gear button on the calendar page',
};

/** Unfilled slots read as "ICU night: 3 slots on 2 days", not as one line each. */
function groupUnmet(unmet) {
  const groups = new Map();
  unmet.forEach((u) => {
    const key = `${u.shift_type_key}|${u.reason}`;
    if (!groups.has(key)) groups.set(key, { key: u.shift_type_key, reason: u.reason, count: 0, dates: [] });
    const g = groups.get(key);
    g.count += 1;
    if (!g.dates.includes(u.date)) g.dates.push(u.date); // one entry per missing person
  });
  return [...groups.values()];
}

/** Proposed shifts, counted per type, for the summary badges. */
function byTypeCounts(assignments) {
  const counts = new Map();
  assignments.forEach((a) => counts.set(a.shift_type_key, (counts.get(a.shift_type_key) ?? 0) + 1));
  return [...counts.entries()].map(([key, count]) => ({ key, count }));
}

/**
 * The preview step of the auto-fill dialog. Shows everything the chief needs to
 * judge the proposal before applying: keep-as-draft choice, compromises, unfilled
 * slots, rotation-schedule gaps, broken rather-not dates, the balance table with
 * closed-day counts, the projected tally, and each proposed shift with its reason.
 */
export function PreviewStep({ data, loading, error, shiftTypes, fellows, keepDraft, onKeepDraft, applyError }) {
  const forms = wordForms();
  // Thousands of proposals must not all be in the DOM at once (api-pools.md).
  const [showAll, setShowAll] = useState(false);
  if (loading) return <p className="py-6 text-center text-sm text-muted">Building the proposal…</p>;
  if (error) return (
    <p className="flex items-center justify-center gap-2 py-6 text-center text-sm text-muted">
      <CircleAlert className="h-4 w-4 shrink-0" aria-hidden="true" /> {error.message}
    </p>
  );
  if (!data) return null;
  const typeName = (key) => shiftTypes.find((t) => t.key === key)?.name ?? key;
  const typeColor = (key) => shiftTypes.find((t) => t.key === key)?.color ?? null;
  const fellowName = (id) => fellows.find((f) => f.id === id)?.name ?? id;
  // Default on only when no published month has shifts fellows can already see.
  const months = data.months ?? [];
  const visible = months.filter((m) => m.status === 'published' && m.shift_count > 0);
  const drafts = months.filter((m) => m.status === 'draft');
  const suggestDraft = !visible.length;
  const keep = keepDraft ?? suggestDraft;
  const monthNames = (list) =>
    list
      .map((m) => formatDate(`${m.year}-${String(m.month).padStart(2, '0')}-01`, { month: 'long', year: 'numeric' }))
      .join(' and ');
  const coverage = data.rotation_coverage ?? {};
  return (
    <div className="space-y-4">
      <div>
        <Checkbox
          label="Keep as draft until I publish"
          hint={`${forms.Many} see nothing of these months until you press Publish on the calendar.`}
          checked={keep}
          onChange={(e) => onKeepDraft(e.target.checked)}
        />
        {!suggestDraft && (
          <p className="mt-1 rounded-md bg-amber-100 px-3 py-2 text-xs text-amber-950 dark:bg-amber-500/10 dark:text-amber-200">
            {monthNames(visible)} {visible.length > 1 ? 'are' : 'is'} already published, so {forms.many} will see these
            shifts as soon as you apply. To check them in private first, close this and choose “Hide as draft” on the
            calendar for {visible.length > 1 ? 'those months' : 'that month'}.
          </p>
        )}
        {!keep && drafts.length > 0 && (
          <p className="mt-1 text-xs text-muted">
            {monthNames(drafts)} {drafts.length > 1 ? 'are drafts and stay drafts' : 'is a draft and stays one'} until
            you publish.
          </p>
        )}
      </div>
      {applyError && (
        <p className="rounded-md border border-line bg-raised px-3 py-2 text-sm" role="alert">
          <Badge tone="danger" className="mr-1.5">
            Not applied
          </Badge>
          {applyError}
        </p>
      )}
      {!data.assignments.length && !data.unmet.length && (
        <p className="rounded-md bg-raised px-3 py-2 text-sm">
          Nothing to add: every shift of these types is already filled in this range.
        </p>
      )}
      {data.relaxed.length > 0 && (
        <div className="rounded-md border border-line bg-raised/60 p-3">
          <p className="mb-1 text-sm font-medium">Compromises ({data.relaxed.length})</p>
          <ul className="space-y-0.5 text-xs text-muted">
            {data.relaxed.slice(0, 50).map((r, i) => (
              <li key={i}>
                {r.dates.map((date) => formatDate(date)).join(' and ')} · {typeName(r.shift_type_key)} ·{' '}
                {(CONSTRAINTS[r.constraint] ?? r.constraint).replace('{many}', forms.many)}
                {r.fellow_id ? ` · ${fellowName(r.fellow_id)}` : ''}
              </li>
            ))}
          </ul>
          {data.relaxed.length > 50 && (
            <p className="mt-1 text-xs text-muted">…and {data.relaxed.length - 50} more.</p>
          )}
        </div>
      )}
      {data.unmet.length > 0 && (
        <div className="rounded-md border border-line bg-raised/60 p-3">
          <p className="mb-1 text-sm font-medium">Unfilled ({data.unmet.length})</p>
          <ul className="space-y-0.5 text-xs text-muted">
            {groupUnmet(data.unmet).map((g) => (
              <li key={`${g.key}-${g.reason}`}>
                {typeName(g.key)}: {g.count} {g.count === 1 ? 'place' : 'places'} on {g.dates.length}{' '}
                {g.dates.length === 1 ? 'day' : 'days'} ({g.dates.slice(0, 6).map((date) => formatDate(date)).join(', ')}
                {g.dates.length > 6 && `, and ${g.dates.length - 6} more`}): {UNMET[g.reason] ?? g.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
      {coverage.rules_active &&
        ((coverage.uncovered_dates ?? []).length > 0 ||
          (coverage.unmatched_names ?? []).length > 0 ||
          (coverage.fellows_without_schedule ?? []).length > 0) && (
          <div className="rounded-md border border-line bg-raised/60 p-3">
            <p className="mb-1 text-sm font-medium">Exemptions may be missing</p>
            <ul className="space-y-0.5 text-xs text-muted">
              {(coverage.uncovered_dates ?? []).map((d, i) => (
                <li key={`u${i}`}>{formatRange(d.start, d.end)}: not in the uploaded rotation schedule, so nobody is exempt</li>
              ))}
              {(coverage.unmatched_names ?? []).map((name) => (
                <li key={name}>“{name}” matches nobody on the People page. Choose who it is under Settings, Call rules</li>
              ))}
              {(coverage.fellows_without_schedule ?? []).map((f) => (
                <li key={f.fellow_id}>
                  {f.name}: not in the rotation schedule on {f.days} {f.days === 1 ? 'day' : 'days'}, so no exemption applies
                </li>
              ))}
            </ul>
          </div>
        )}
      {(data.broken_preferences ?? []).length > 0 && (
        <div className="rounded-md border border-line bg-raised/60 p-3">
          <p className="mb-1 text-sm font-medium">
            Rather-not dates that could not be honoured ({data.broken_preferences.length})
          </p>
          <ul className="space-y-0.5 text-xs text-muted">
            {data.broken_preferences.slice(0, 50).map((p, i) => (
              <li key={i}>
                {p.name ?? fellowName(p.fellow_id)} · {formatDate(p.date)} · {typeName(p.shift_type_key)}
              </li>
            ))}
          </ul>
          {data.broken_preferences.length > 50 && (
            <p className="mt-1 text-xs text-muted">…and {data.broken_preferences.length - 50} more.</p>
          )}
        </div>
      )}
      {(data.repeated_holidays ?? []).length > 0 && (
        <div className="rounded-md border border-line bg-raised/60 p-3">
          <p className="mb-1 text-sm font-medium">Same holiday as last year ({data.repeated_holidays.length})</p>
          <ul className="space-y-0.5 text-xs text-muted">
            {data.repeated_holidays.map((h, i) => (
              <li key={i}>
                {h.name} · {h.holiday}, {formatDate(h.date)}
              </li>
            ))}
          </ul>
        </div>
      )}
      <BalanceTable balance={data.balance} />
      <ProjectedTally tally={data.projected_tally} />
      <div className={data.assignments.length ? '' : 'hidden'}>
        <p className="mb-1 text-sm font-medium">Proposed shifts ({data.assignments.length})</p>
        <div className="mb-1.5 flex flex-wrap gap-1.5">
          {byTypeCounts(data.assignments).map((row) => (
            <Badge key={row.key} tone="neutral">
              <span className="mr-1.5 inline-block align-middle">
                <ShiftDot color={typeColor(row.key)} />
              </span>
              {typeName(row.key)}: {row.count}
            </Badge>
          ))}
        </div>
        <ul className="max-h-56 divide-y divide-line overflow-y-auto rounded-md border border-line">
          {(showAll ? data.assignments : data.assignments.slice(0, 100)).map((a, i) => (
            <li key={i}>
              <details>
                <summary className="flex items-center gap-2 px-3 py-1.5 text-sm">
                  <span className="w-24 shrink-0 tabular-nums">{formatDate(a.date)}</span>
                  <span className="flex min-w-0 flex-1 items-center gap-1.5 text-muted">
                    <ShiftDot color={typeColor(a.shift_type_key)} />
                    <span className="truncate">{typeName(a.shift_type_key)}</span>
                  </span>
                  <span className="font-medium">{fellowName(a.fellow_id)}</span>
                </summary>
                <p className="border-t border-line px-3 py-1.5 text-xs text-muted">
                  <span className="font-medium text-ink">Why:</span> {a.reason}
                </p>
              </details>
            </li>
          ))}
        </ul>
        {data.assignments.length > 100 && (
          <Button size="sm" variant="ghost" className="mt-1" onClick={() => setShowAll(!showAll)}>
            {showAll ? 'Show fewer rows' : `Show all ${data.assignments.length} rows`}
          </Button>
        )}
        <p className="mt-1 text-xs text-muted">Click a shift to see why that {forms.one} was chosen.</p>
      </div>
    </div>
  );
}

function BalanceTable({ balance }) {
  const forms = wordForms();
  return (
    <div>
      <p className="mb-1 text-sm font-medium">Points this academic year</p>
      <div className="overflow-x-auto rounded-md border border-line">
        <table className="w-full text-sm">
          <caption className="sr-only">Points this academic year per {forms.one}</caption>
          <thead>
            <tr className="border-b border-line bg-raised text-xs text-muted">
              <th className="px-3 py-1.5 text-left font-medium">{forms.One}</th>
              <th className="px-3 py-1.5 text-right font-medium">Before</th>
              <th className="px-3 py-1.5 text-right font-medium">This fill</th>
              <th className="px-3 py-1.5 text-right font-medium">Total</th>
              <th className="px-3 py-1.5 text-right font-medium">Fair share</th>
              <th className="px-3 py-1.5 text-right font-medium">Time off</th>
              <th className="px-3 py-1.5 text-right font-medium">Exempt</th>
              <th className="px-3 py-1.5 text-right font-medium">No-call</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {balance.map((b) => (
              <tr key={b.fellow_id}>
                <td className="px-3 py-1.5">{b.name}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{formatPoints(b.history_points)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{formatPoints(b.range_points)}</td>
                <td className="px-3 py-1.5 text-right font-medium tabular-nums">{formatPoints(b.total_points)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{formatPoints(b.target_points)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{b.time_off_days}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{b.exempt_days}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{b.no_call_days}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-xs text-muted">
        The last three columns count the days in this range on which the {forms.one} cannot take call.
      </p>
    </div>
  );
}

function ProjectedTally({ tally }) {
  const forms = wordForms();
  return (
    <div>
      <p className="mb-1 text-sm font-medium">Shifts per {forms.one} in this range, existing ones included</p>
      <div className="flex flex-wrap gap-2">
        {tally.fellows.map((f) => (
          <Badge key={f.fellow_id} tone="neutral">
            {f.name}: {f.total} shifts · {formatPoints(f.weighted_points)} pts
          </Badge>
        ))}
      </div>
      <p className="mt-1 text-xs text-muted">{tally.note}</p>
    </div>
  );
}