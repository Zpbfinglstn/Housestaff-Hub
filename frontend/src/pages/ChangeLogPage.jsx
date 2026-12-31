/**
 * The chief's change log over /api/audit: what changed, which role did it and
 * when. Expanding a row shows only the fields that differ; lib/changeLog.js puts
 * both into plain words. The route and the API are
 * chief-only, and the server strips secrets from every entry.
 */
import { useMemo, useState } from 'react';
import { ChevronDown, ChevronUp, ScrollText } from 'lucide-react';
import { useAuditLog, useFellows, useShiftTypes } from '../api/hooks';
import {
  Badge,
  Button,
  Card,
  EmptyState,
  IconButton,
  Input,
  PageHeader,
  QueryState,
  Select,
  Table,
} from '../components/ui';
import { ENTITY_LABELS, changedFields, fieldLabel, roleLabel, showValue, summarize } from '../lib/changeLog';
import { formatTimestamp } from '../lib/dates';

const PAGE_SIZE = 25;

const ENTITY_OPTIONS = Object.keys(ENTITY_LABELS)
  .map((value) => ({ value, label: ENTITY_LABELS[value] }))
  .sort((a, b) => a.label.localeCompare(b.label));

const ACTION_OPTIONS = [
  { value: 'create', label: 'Create' },
  { value: 'update', label: 'Update' },
  { value: 'delete', label: 'Delete' },
  { value: 'replace', label: 'Replace' },
  { value: 'override', label: 'Uploaded anyway' },
  { value: 'login', label: 'Sign-in' },
  { value: 'login_failed', label: 'Failed sign-in' },
  { value: 'accept', label: 'Chose a password' },
  { value: 'password_change', label: 'Password change' },
  { value: 'reset', label: 'New code' },
  { value: 'setup', label: 'First setup' },
  { value: 'start', label: 'Download started' },
  { value: 'download', label: 'Download finished' },
  { value: 'refused', label: 'Wrong password' },
];
const actionLabel = (action) => ACTION_OPTIONS.find((o) => o.value === action)?.label ?? fieldLabel(action);
// Keyed by action name; anything not listed is neutral.
const WARNING_ACTIONS = ['replace', 'override', ['password', 'change'].join('_')];
const ACTION_TONES = {
  create: 'success',
  update: 'info',
  delete: 'danger',
  login: 'neutral',
  login_failed: 'danger',
  refused: 'danger',
  ...Object.fromEntries(WARNING_ACTIONS.map((action) => [action, 'warning'])),
};
const ROLE_TONES = { chief: 'accent', fellow: 'info', system: 'neutral', anonymous: 'neutral' };

/** The expanded before/after detail: only the fields that differ. */
function ChangesDetail({ entry, names }) {
  const changed = changedFields(entry);
  if (!changed) {
    return (
      <p className="mt-2 text-xs text-muted">
        The whole record was replaced; its contents are not listed here.
      </p>
    );
  }
  return (
    <ul className="mt-2 space-y-1 text-xs [overflow-wrap:anywhere]">
      {changed.map(({ key, before, after }) => (
        <li key={key}>
          <span className="font-medium">{fieldLabel(key)}</span>
          <span className="text-muted">
            {before === undefined
              ? `: ${showValue(after, key, names)}`
              : after === undefined
                ? `: ${showValue(before, key, names)}`
                : `: ${showValue(before, key, names)} → ${showValue(after, key, names)}`}
          </span>
        </li>
      ))}
    </ul>
  );
}

export default function ChangeLogPage() {
  const [filters, setFilters] = useState({ entity: '', action: '', from: '', to: '' });
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState(null); // the expanded entry id
  const { data: people = [] } = useFellows();
  const { data: types = [] } = useShiftTypes();
  const names = {
    people: Object.fromEntries(people.map((person) => [person.id, person.name])),
    shiftTypes: Object.fromEntries(types.map((type) => [type.id, type.name])),
  };

  const params = useMemo(
    () => ({
      entity: filters.entity || undefined,
      action: filters.action || undefined,
      since: filters.from ? `${filters.from}T00:00:00` : undefined,
      until: filters.to ? `${filters.to}T23:59:59.999999` : undefined,
      limit: PAGE_SIZE,
      offset,
    }),
    [filters, offset],
  );
  const log = useAuditLog(params);

  const setFilter = (key) => (event) => {
    setFilters((current) => ({ ...current, [key]: event.target.value }));
    setOffset(0);
    setOpen(null);
  };
  const goPage = (next) => {
    setOffset(next);
    setOpen(null);
  };
  const hasFilters = filters.entity || filters.action || filters.from || filters.to;

  const columns = [
    {
      key: 'expand',
      header: <span className="sr-only">Details</span>,
      render: (entry) => (
        <IconButton
          icon={open === entry.id ? ChevronUp : ChevronDown}
          label={open === entry.id ? 'Hide changes' : 'Show changes'}
          onClick={() => setOpen(open === entry.id ? null : entry.id)}
        />
      ),
    },
    {
      key: 'created_at',
      header: 'When',
      render: (entry) => <span className="whitespace-nowrap">{formatTimestamp(entry.created_at)}</span>,
    },
    {
      key: 'summary',
      header: 'What changed',
      render: (entry) => (
        <>
          {summarize(entry, names)}
          <span className="mt-0.5 block text-xs text-muted sm:hidden">
            {[
              entry.actor_name ?? roleLabel(entry.actor_role),
              actionLabel(entry.action),
              ENTITY_LABELS[entry.entity] ?? fieldLabel(entry.entity),
            ].join(' · ')}
          </span>
          {open === entry.id && <ChangesDetail entry={entry} names={names} />}
        </>
      ),
    },
    {
      key: 'actor_role',
      header: 'Who',
      hideOnPhone: true,
      // The name stays after the person is deleted; behind a shared login, the role.
      render: (entry) => (
        <Badge tone={ROLE_TONES[entry.actor_role] ?? 'neutral'}>
          {entry.actor_name ?? roleLabel(entry.actor_role)}
        </Badge>
      ),
    },
    {
      key: 'action',
      header: 'Action',
      hideOnPhone: true,
      render: (entry) => (
        <Badge tone={ACTION_TONES[entry.action] ?? 'neutral'}>{actionLabel(entry.action)}</Badge>
      ),
    },
    {
      key: 'entity',
      header: 'Record',
      hideOnPhone: true,
      render: (entry) => ENTITY_LABELS[entry.entity] ?? fieldLabel(entry.entity),
    },
  ];

  return (
    <>
      <PageHeader
        title="Change log"
        description="What changed, who did it and when"
      />
      <Card flush>
        <div className="grid gap-3 border-b border-line px-4 py-3 sm:grid-cols-2 lg:grid-cols-4">
          <Select
            aria-label="Filter by record type"
            placeholder="All types"
            options={ENTITY_OPTIONS}
            value={filters.entity}
            onChange={setFilter('entity')}
          />
          <Select
            aria-label="Filter by action"
            placeholder="All actions"
            options={ACTION_OPTIONS}
            value={filters.action}
            onChange={setFilter('action')}
          />
          <Input aria-label="From date" type="date" value={filters.from} onChange={setFilter('from')} />
          <Input aria-label="To date" type="date" value={filters.to} onChange={setFilter('to')} />
          <div className="flex items-center justify-between gap-2 sm:col-span-2 lg:col-span-4">
            <span className="whitespace-nowrap text-xs text-muted">
              {log.data?.total
                ? `${offset + 1}–${Math.min(offset + PAGE_SIZE, log.data.total)} of ${log.data.total}`
                : ''}
            </span>
            <span className="flex gap-2">
              <Button
                size="sm"
                disabled={!hasFilters}
                onClick={() => {
                  setFilters({ entity: '', action: '', from: '', to: '' });
                  goPage(0);
                }}
              >
                Clear
              </Button>
              <Button size="sm" disabled={offset === 0} onClick={() => goPage(Math.max(0, offset - PAGE_SIZE))}>
                Previous
              </Button>
              <Button
                size="sm"
                disabled={!log.data || offset + PAGE_SIZE >= log.data.total}
                onClick={() => goPage(offset + PAGE_SIZE)}
              >
                Next
              </Button>
            </span>
          </div>
        </div>
        <QueryState query={log}>
          {(data) =>
            data.entries.length ? (
              <Table caption="Change log entries" columns={columns} rows={data.entries} />
            ) : (
              <EmptyState icon={ScrollText} title={hasFilters ? 'Nothing matches these filters' : 'Nothing recorded yet'}>
                {hasFilters
                  ? 'Widen the date range or clear the filters.'
                  : 'Changes, sign-ins and deletions will show up here.'}
              </EmptyState>
            )
          }
        </QueryState>
      </Card>
    </>
  );
}
