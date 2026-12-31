/** Column builders and the status badge shared by the Requests page tables. */
import { Check, X } from 'lucide-react';
import { Badge, Button } from '../ui';
import { formatDate, formatRange, formatTimestamp } from '../../lib/dates';
import { REQUEST_STATUSES, TIME_OFF_KINDS, labelFor } from '../../lib/labels';
import { wordForms } from '../../lib/words';

export const statusBadge = (row) => {
  const status = labelFor(REQUEST_STATUSES, row.status);
  return <Badge tone={status.tone}>{status.label}</Badge>;
};

const actionsHeader = <span className="sr-only">Actions</span>;

/** What the wide table has in columns of its own; phones show it under the main cell. */
const PhoneDetails = ({ children }) => (
  <span className="mt-0.5 block text-xs text-muted [overflow-wrap:anywhere] sm:hidden">{children}</span>
);

/** Breaks a long link in a note, which would push the buttons out of view. */
const note = (row) => <span className="[overflow-wrap:anywhere]">{row.note ?? '–'}</span>;

/** Approve / Deny pair for the chief's pending queue. `busyId` is the row being decided. */
export function decideColumn({ busyId, onDecide }) {
  return {
    key: 'actions',
    header: actionsHeader,
    align: 'right',
    render: (row) => (
      <span className="inline-flex flex-col gap-2 sm:flex-row">
        <Button
          size="sm"
          variant="primary"
          icon={Check}
          loading={busyId === row.id}
          onClick={() => onDecide(row, 'approved')}
        >
          Approve
        </Button>
        <Button size="sm" icon={X} disabled={busyId === row.id} onClick={() => onDecide(row, 'denied')}>
          Deny
        </Button>
      </span>
    ),
  };
}

/** Cancel button, shown only while the row is still pending. */
export function cancelColumn({ onCancel }) {
  return {
    key: 'actions',
    header: actionsHeader,
    align: 'right',
    render: (row) =>
      row.status === 'pending' && (
        <Button size="sm" variant="ghost" onClick={() => onCancel(row)}>
          Cancel
        </Button>
      ),
  };
}

/** Withdraw button for the chief's history: approved time off only. */
export function withdrawColumn({ onWithdraw }) {
  return {
    key: 'actions',
    header: actionsHeader,
    align: 'right',
    render: (row) =>
      row.status === 'approved' && (
        <Button size="sm" variant="ghost" onClick={() => onWithdraw(row)}>
          Withdraw
        </Button>
      ),
  };
}

/** `pendingOnly`: every row has the same status, so phones leave that column out. */
export function timeOffColumns({ isChief, actions, pendingOnly = false }) {
  const forms = wordForms();
  const kind = (r) => labelFor(TIME_OFF_KINDS, r.kind).label;
  const columns = [];
  if (isChief) {
    columns.push({
      key: 'fellow_name',
      header: forms.One,
      render: (r) => <span className="font-medium">{r.fellow_name}</span>,
    });
  }
  columns.push(
    {
      key: 'dates',
      header: 'Dates',
      render: (r) => (
        <>
          {formatRange(r.start_date, r.end_date)}
          <PhoneDetails>{[kind(r), r.note].filter(Boolean).join(' · ')}</PhoneDetails>
        </>
      ),
    },
    { key: 'kind', header: 'Kind', hideOnPhone: true, render: kind },
    { key: 'status', header: 'Status', hideOnPhone: pendingOnly, render: statusBadge },
    { key: 'note', header: 'Note', hideOnPhone: true, render: note },
    { key: 'created_at', header: 'Asked', hideOnPhone: true, render: (r) => formatTimestamp(r.created_at) },
  );
  if (actions) columns.push(actions);
  return columns;
}

export function swapColumns({ actions, pendingOnly = false }) {
  const people = (s) => (s.to_fellow_name ? `${s.from_fellow_name} → ${s.to_fellow_name}` : `${s.from_fellow_name} → anyone (give-away)`);
  const columns = [
    {
      key: 'shift',
      header: 'Shift',
      render: (s) => (
        <>
          {formatDate(s.shift_date)} · {s.shift_type_name}
          {s.draft && <Badge tone="warning" className="ml-1.5">Draft</Badge>}
          <PhoneDetails>
            {people(s)}
            {s.note && ` · ${s.note}`}
          </PhoneDetails>
        </>
      ),
    },
    { key: 'people', header: 'From → To', hideOnPhone: true, render: people },
    { key: 'status', header: 'Status', hideOnPhone: pendingOnly, render: statusBadge },
    { key: 'note', header: 'Note', hideOnPhone: true, render: note },
    { key: 'created_at', header: 'Asked', hideOnPhone: true, render: (s) => formatTimestamp(s.created_at) },
  ];
  if (actions) columns.push(actions);
  return columns;
}
