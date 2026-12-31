import { useMemo, useState } from 'react';
import { CalendarRange, Download, Scale } from 'lucide-react';
import { useGroups, useShiftTypes, useTally } from '../api/hooks';
import { Badge, Button, Card, EmptyState, Input, PageHeader, QueryState, Select } from '../components/ui';
import { BalanceSummary } from '../components/equity/BalanceSummary';
import { HolidayHistoryTable } from '../components/equity/HolidayHistoryTable';
import { PointsChart } from '../components/equity/PointsChart';
import { PoolControls, SORT_OPTIONS } from '../components/equity/PoolControls';
import { DeltaBadge, SortButton, WarningsCard } from '../components/equity/TallyPieces';
import { useViewer } from '../contexts/ViewerContext';
import { academicYear, formatDate, parseDate, toISO, todayISO } from '../lib/dates';
import { formatPoints } from '../lib/points';
import { wordForms } from '../lib/words';

const PRESETS = [
  { value: 'year', label: 'This academic year' },
  { value: 'month', label: 'This month' },
  { value: 'next3', label: 'Next 3 months' },
  { value: 'custom', label: 'Custom range' },
];

const NO_FELLOWS = [];

/** CSV-safe cell: text that a spreadsheet would run as a formula gets a leading '. */
function csvCell(value) {
  let text = String(value ?? '');
  if (typeof value === 'string' && /^[=+\-@]/.test(text)) text = `'${text}`;
  return /[",\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

function thisMonth() {
  const now = parseDate(todayISO());
  return {
    start: toISO(new Date(now.getFullYear(), now.getMonth(), 1)),
    end: toISO(new Date(now.getFullYear(), now.getMonth() + 1, 0)),
  };
}

function nextThreeMonths() {
  const now = parseDate(todayISO());
  return { start: todayISO(), end: toISO(new Date(now.getFullYear(), now.getMonth() + 3, now.getDate())) };
}

const longDate = (iso) => formatDate(iso, { month: 'short', day: 'numeric', year: 'numeric' });

export default function EquityPage() {
  const forms = wordForms();
  const [preset, setPreset] = useState('year');
  const year = academicYear();
  const [custom, setCustom] = useState({ start: year.start, end: year.end });
  const range =
    preset === 'year' ? year : preset === 'month' ? thisMonth() : preset === 'next3' ? nextThreeMonths() : custom;
  const reversed = Boolean(range.start && range.end && range.end < range.start);
  const valid = Boolean(range.start && range.end) && !reversed;
  const types = useShiftTypes();
  const groups = useGroups();
  const { fellows: allFellows } = useViewer();
  const [groupFilter, setGroupFilter] = useState('');
  const [levelFilter, setLevelFilter] = useState('');
  const [search, setSearch] = useState('');
  const [showTypes, setShowTypes] = useState(false);
  const [sortMode, setSortMode] = useState(null); // null: auto; '' : a column header chose
  const [sort, setSort] = useState({ key: 'weighted_points', dir: 'desc' });

  const tally = useTally(
    {
      ...range,
      group_id: groupFilter || undefined,
      level: levelFilter ? Number(levelFilter) : undefined,
    },
    { enabled: valid },
  );
  const fellows = (valid && tally.data?.fellows) || NO_FELLOWS;
  // A retired type still counts in the totals, so its column stays while the range has such shifts.
  const typeList = (types.data ?? []).filter((t) => t.active || fellows.some((f) => f.by_type[t.key]));
  const hasExemptions = fellows.some((f) => f.exempt_days > 0);
  // Covers and paybacks: who worked a shift and whom it counts for can differ.
  const hasCovers = fellows.some((f) => f.worked_points !== f.weighted_points);
  const hasWarnings = fellows.some((f) => f.warnings.length > 0);
  const pooled = Boolean(tally.data?.pooled);
  // Groups or limits in play: the fair-share wording and the group controls appear.
  const usesLimits =
    (groups.data?.length ?? 0) > 0 ||
    typeList.some((t) => t.eligible_levels?.length || t.eligible_group_ids?.length);
  const showFair = hasExemptions || pooled || usesLimits;
  const showSummary = pooled || usesLimits || fellows.length > 20;
  // One column per shift type does not fit beside levels and groups.
  const manyColumns = usesLimits && typeList.length > 3;
  const levels = [...new Set(allFellows.map((f) => f.training_year).filter(Boolean))].sort((a, b) => a - b);
  const groupName = (id) => (groups.data ?? []).find((g) => g.id === id)?.name ?? id;

  const sorted = useMemo(() => {
    const mode = sortMode === null ? (showFair ? 'delta' : 'points') : sortMode;
    const rows = fellows.filter((f) => !search || f.name.toLowerCase().includes(search.toLowerCase()));
    if (mode === 'delta')
      return [...rows].sort((a, b) => Math.abs(b.delta_from_expected) - Math.abs(a.delta_from_expected));
    if (mode === 'name') return [...rows].sort((a, b) => a.name.localeCompare(b.name));
    if (mode === 'points') return [...rows].sort((a, b) => b.weighted_points - a.weighted_points);
    const value = (row) => {
      if (sort.key === 'warning_count') return row.warnings.length;
      if (sort.key === 'group_ids') return row.group_ids.map(groupName).join(', ');
      return sort.key in row ? row[sort.key] : row.by_type[sort.key] ?? 0;
    };
    return [...rows].sort((a, b) => {
      const [x, y] = [value(a), value(b)];
      const result = typeof x === 'string' ? x.localeCompare(y) : x - y;
      return sort.dir === 'asc' ? result : -result;
    });
  }, [fellows, sort, sortMode, showFair, search]);

  const onSort = (key) => {
    setSortMode('');
    setSort((current) => ({ key, dir: current.key === key && current.dir === 'desc' ? 'asc' : 'desc' }));
  };
  const onFilter = (kind, value) => (kind === 'group' ? setGroupFilter(value) : setLevelFilter(value));

  const withFair = (count, fair) =>
    usesLimits ? (
      <span className="whitespace-nowrap">
        {count} <span className="text-muted">({formatPoints(fair)})</span>
      </span>
    ) : (
      count
    );

  // `short` replaces the label on phones, where only the columns without `wide` fit.
  const columns = [
    { key: 'name', label: forms.One, render: (f) => <span className="font-medium">{f.name}</span> },
    ...(usesLimits
      ? [
          { key: 'level', label: 'Level', wide: true, render: (f) => f.level ?? '–' },
          { key: 'group_ids', label: 'Groups', wide: true, render: (f) => f.group_ids.map(groupName).join(', ') || '–' },
        ]
      : []),
    {
      key: 'weighted_points',
      label: hasCovers ? 'Counted points' : 'Points',
      short: 'Points',
      render: (f) => <span className="font-medium">{formatPoints(f.weighted_points)}</span>,
    },
    ...(showFair
      ? [{ key: 'expected_points', label: 'Fair share', wide: true, render: (f) => formatPoints(f.expected_points) }]
      : []),
    {
      // Not delta_from_mean: that makes an exempt fellow look behind (api-v2.md).
      key: 'delta_from_expected',
      label: 'Over or under',
      short: '+/−',
      render: (f) => <DeltaBadge delta={f.delta_from_expected} />,
    },
    ...(hasCovers
      ? [{ key: 'worked_points', label: 'Worked points', wide: true, render: (f) => formatPoints(f.worked_points) }]
      : []),
    ...(hasExemptions ? [{ key: 'exempt_days', label: 'Exempt days', wide: true }] : []),
    { key: 'total', label: 'Shifts' },
    ...(showTypes || !manyColumns
      ? typeList.map((type) => ({
          key: type.key,
          label: type.name,
          wide: true,
          render: (f) => f.by_type[type.key] ?? 0,
        }))
      : []),
    // With limits the fair number of weekends differs per person, so it stands beside the count.
    {
      key: 'weekend_shifts',
      label: usesLimits ? 'Weekend shifts (fair)' : 'Weekend shifts',
      wide: true,
      render: (f) => withFair(f.weekend_shifts, f.expected_weekend_shifts),
    },
    { key: 'weekends_worked', label: 'Weekends worked', short: 'Wknds' },
    {
      key: 'holiday_shifts',
      label: usesLimits ? 'Holidays worked (fair)' : 'Holidays worked',
      wide: true,
      render: (f) => withFair(f.holiday_shifts, f.expected_holiday_shifts),
    },
    ...(hasWarnings ? [{ key: 'warning_count', label: 'Warnings', wide: true, render: (f) => f.warnings.length }] : []),
  ];
  const cell = (column) =>
    `px-1.5 last:pr-3 sm:px-2 ${column.key === 'name' ? 'pl-3 text-left sm:pl-4' : 'text-right'} ${
      column.wide ? 'hidden sm:table-cell' : ''
    }`;

  const exportCsv = () => {
    const names = [
      forms.One,
      ...(usesLimits ? ['Level', 'Groups'] : []),
      'Shifts',
      ...typeList.map((t) => t.name),
      'Weekend shifts',
      'Weekends worked',
      'Holidays worked',
      ...(showFair ? ['Exempt days', 'Fair share'] : []),
      'Counted points',
      'Worked points',
      'Over or under',
    ];
    const rows = sorted.map((f) => [
      f.name,
      ...(usesLimits ? [f.level ?? '', f.group_ids.map(groupName).join('; ')] : []),
      f.total,
      ...typeList.map((t) => f.by_type[t.key] ?? 0),
      f.weekend_shifts,
      f.weekends_worked,
      f.holiday_shifts,
      ...(showFair ? [f.exempt_days, f.expected_points] : []),
      f.weighted_points,
      f.worked_points,
      f.delta_from_expected,
    ]);
    const text = [names, ...rows].map((row) => row.map(csvCell).join(',')).join('\n');
    const url = URL.createObjectURL(new Blob([text], { type: 'text/csv' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `equity-${range.start}-to-${range.end}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <>
      <PageHeader
        title="Equity"
        description="How evenly call is shared. Everyone can see this page."
        actions={
          <Button icon={Download} onClick={exportCsv} disabled={!fellows.length}>
            Export CSV
          </Button>
        }
      />

      <div className="mb-4 grid gap-4 sm:grid-cols-3">
        <Select label="Range preset" options={PRESETS} value={preset} onChange={(e) => setPreset(e.target.value)} />
        {preset === 'custom' && (
          <>
            <Input
              label="From"
              type="date"
              value={custom.start}
              onChange={(e) => setCustom({ ...custom, start: e.target.value })}
            />
            <Input
              label="To"
              type="date"
              value={custom.end}
              error={reversed ? 'This is before the start date.' : undefined}
              onChange={(e) => setCustom({ ...custom, end: e.target.value })}
            />
          </>
        )}
      </div>

      {valid ? (
        <QueryState query={tally}>
          {(t) =>
            t.fellows.length ? (
              <div className="space-y-4">
                {t.published_only && (
                  <p className="rounded-md border border-line bg-raised px-3 py-2 text-xs text-muted">
                    Counts published months only.
                  </p>
                )}
                {usesLimits && (
                  <PoolControls
                    groups={groups.data ?? []}
                    levels={levels}
                    groupFilter={groupFilter}
                    levelFilter={levelFilter}
                    search={search}
                    onFilter={onFilter}
                    onSearch={setSearch}
                    byGroup={t.by_group}
                    byLevel={t.by_level}
                    showSummary={showSummary}
                  />
                )}
                <div className="flex flex-wrap items-center gap-2">
                  <Select
                    label="Sort"
                    className="w-56"
                    options={SORT_OPTIONS}
                    value={sortMode === null ? (showFair ? 'delta' : 'points') : sortMode}
                    onChange={(e) => setSortMode(e.target.value)}
                  />
                  {(groupFilter || levelFilter || search) && (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="mt-5"
                      onClick={() => {
                        setGroupFilter('');
                        setLevelFilter('');
                        setSearch('');
                      }}
                    >
                      Clear filters
                    </Button>
                  )}
                  <span className="mt-5 text-xs text-muted">
                    {sorted.length} of {fellows.length} {fellows.length === 1 ? 'person' : 'people'} shown
                  </span>
                </div>
                <BalanceSummary fellows={t.fellows} heaviestShift={Math.max(1, ...typeList.map((type) => type.weight))} pooled={pooled} />

                <Card
                  flush
                  title={`Tally, ${longDate(t.start)} to ${longDate(t.end)}`}
                  actions={
                    manyColumns && (
                      <span className="hidden sm:inline">
                        <Button size="sm" onClick={() => setShowTypes(!showTypes)}>
                          {showTypes ? 'Hide shift types' : 'Show shift types'}
                        </Button>
                      </span>
                    )
                  }
                >
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <caption className="sr-only">Shifts and points per {forms.one}</caption>
                      <thead>
                        <tr className="border-b border-line text-xs text-muted">
                          {columns.map((column) => (
                            <th
                              key={column.key}
                              scope="col"
                              aria-sort={
                                sortMode === '' && sort.key === column.key
                                  ? sort.dir === 'asc'
                                    ? 'ascending'
                                    : 'descending'
                                  : undefined
                              }
                              className={`py-2.5 font-medium ${cell(column)}`}
                            >
                              <SortButton
                                column={column}
                                dir={sortMode === '' && sort.key === column.key ? sort.dir : null}
                                onClick={() => onSort(column.key)}
                              />
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line">
                        {sorted.map((f) => (
                          <tr key={f.fellow_id} className="hover:bg-raised/50">
                            {columns.map((column) => (
                              <td key={column.key} className={`py-2 tabular-nums ${cell(column)}`}>
                                {column.render ? column.render(f) : f[column.key]}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Card>

                {/* A hundred bars show nothing the table does not; choose a group or level to see them. */}
                {sorted.length > 0 && sorted.length <= 40 && (
                  <Card title={`Points per ${forms.one}`}>
                    <PointsChart fellows={sorted} />
                  </Card>
                )}

                <WarningsCard fellows={t.fellows} note={t.note} />

                <Card title="How points are counted">
                  <p className="text-sm text-muted">
                    Each shift is worth the points below. The fair share splits every day&rsquo;s points evenly over the
                    active {forms.many} who were not exempt that day; without exempt days it is the average. “Over or under”
                    is the distance from that share.
                    {showFair &&
                      ' Where a shift was open to only some levels or groups, the fair share splits it over the people who could take it, not over everybody.'}{' '}
                    A covered shift, or one that repays a cover, counts for the {forms.one} who was due (counted points),
                    not for the one who did the work (worked points). If somebody leaves before repaying, it counts for
                    the coverer. Changing a shift type&rsquo;s points changes past shifts too.
                  </p>
                  <ul className="mt-2 flex flex-wrap gap-2">
                    {typeList.map((type) => (
                      <li key={type.id}>
                        <Badge tone="neutral">
                          {type.name}: {type.weight}
                        </Badge>
                      </li>
                    ))}
                  </ul>
                </Card>
              </div>
            ) : (
              <Card flush>
                <EmptyState icon={Scale} title={`No active ${forms.many}`}>
                  The chief adds them on the People page.
                </EmptyState>
              </Card>
            )
          }
        </QueryState>
      ) : (
        <Card flush>
          <EmptyState icon={CalendarRange} title="Choose a date range">
            {reversed ? 'The end date is before the start date.' : 'Fill in both dates.'}
          </EmptyState>
        </Card>
      )}

      {valid && <HolidayHistoryTable />}
    </>
  );
}