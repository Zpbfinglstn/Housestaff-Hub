import { useState } from 'react';
import { History, Undo2 } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import { useAutofillRuns, useUndoAutofillRun } from '../../api/hooks';
import { Badge, Button, Card, ConfirmModal, EmptyState, Modal, QueryState, Table } from '../ui';
import { formatDate, formatRange, formatTimestamp, todayISO } from '../../lib/dates';

/**
 * Auto-fill history (api-v2b.md): every recorded apply with its range, count and
 * undo state. The chief can undo a run with a confirm; shifts that moved on since
 * are kept and reported with their reason.
 */
export function AutofillRunsCard() {
  const { isChief } = useAuth();
  const runs = useAutofillRuns();
  const undo = useUndoAutofillRun();
  const [confirming, setConfirming] = useState(null); // the run being confirmed
  const [result, setResult] = useState(null); // { run, deleted, kept } after an undo
  const columns = [
    { key: 'range', header: 'Range', render: (r) => formatRange(r.start_date, r.end_date) },
    { key: 'shift_count', header: 'Shifts', align: 'right' },
    {
      key: 'created_at',
      header: 'Applied',
      hideOnPhone: true,
      render: (r) => <span className="text-muted">{formatTimestamp(r.created_at)}</span>,
    },
    {
      key: 'status',
      header: 'Status',
      render: (r) =>
        r.undone_at ? (
          <Badge tone="neutral">Undone</Badge>
        ) : r.draft ? (
          <Badge tone="warning">Draft</Badge>
        ) : (
          <Badge tone="success">Published</Badge>
        ),
    },
    {
      key: 'actions',
      header: <span className="sr-only">Actions</span>,
      align: 'right',
      render: (r) =>
        isChief && !r.undone_at ? (
          <Button size="sm" variant="ghost" icon={Undo2} onClick={() => setConfirming(r)}>
            Undo
          </Button>
        ) : null,
    },
  ];
  return (
    <Card flush title="Auto-fill history" icon={History} className="mt-4">
      <QueryState query={runs}>
        {(rows) =>
          rows.length ? (
            <Table caption="Applied auto-fills, newest first" columns={columns} rows={rows} />
          ) : (
            <EmptyState icon={History} title="No auto-fill runs yet">
              Every auto-fill you apply is listed here and can be undone.
            </EmptyState>
          )
        }
      </QueryState>
      {confirming && (
        <ConfirmModal
          title={`Undo the auto-fill for ${formatRange(confirming.start_date, confirming.end_date)}?`}
          confirmLabel="Delete shifts"
          loading={undo.isPending}
          onConfirm={() =>
            undo.mutate(confirming.id, {
              onSuccess: (data) => {
                setConfirming(null);
                setResult({ run: confirming, ...data });
              },
            })
          }
          onClose={() => setConfirming(null)}
        >
          The shifts this run added are deleted. Those you changed since, or that are part of a cover or payback, are
          kept and listed afterwards.
          {confirming.start_date < todayISO() && (
            <strong className="mt-2 block font-medium text-ink">
              This run includes days that have passed. Shifts already worked are deleted too and stop counting in the
              tally.
            </strong>
          )}
        </ConfirmModal>
      )}
      {result && (
        <Modal
          title="Auto-fill undone"
          onClose={() => setResult(null)}
          footer={
            <Button onClick={() => setResult(null)}>Got it</Button>
          }
        >
          <p className="text-sm text-muted">
            {result.deleted} {result.deleted === 1 ? 'shift' : 'shifts'} deleted.
            {result.kept.length > 0 ? ' These were kept:' : ''}
          </p>
          {result.kept.length > 0 && (
            <ul className="mt-2 divide-y divide-line rounded-md border border-line">
              {result.kept.map((k) => (
                <li key={k.shift_id} className="px-3 py-1.5 text-sm">
                  <span className="font-medium tabular-nums">
                    {formatDate(k.date)} · {k.fellow_name}
                  </span>
                  <span className="text-muted"> — {k.reason}</span>
                </li>
              ))}
            </ul>
          )}
        </Modal>
      )}
    </Card>
  );
}