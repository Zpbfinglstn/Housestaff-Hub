/**
 * Paybacks: the cover ledger (contract: api-v2.md). Everyone sees the balances
 * and the ledger; the reason and note of a cover are chief-only (the server
 * nulls them for fellows, and the columns are hidden here too). Chief actions:
 * apply a payback, mark repaid, forgive, undo.
 */
import { useState } from 'react';
import { Handshake, Undo2 } from 'lucide-react';
import {
  useForgivePayback,
  useMarkRepaid,
  usePaybacks,
  useShiftTypes,
  useUndoCover,
  useUndoPayback,
} from '../api/hooks';
import {
  Badge,
  Button,
  Card,
  ConfirmModal,
  EmptyState,
  IconButton,
  PageHeader,
  QueryState,
  Table,
  Tabs,
} from '../components/ui';
import { ApplyPaybackModal } from '../components/paybacks/ApplyPaybackModal';
import { useAuth } from '../contexts/AuthContext';
import { formatDate, formatTimestamp } from '../lib/dates';
import { wordForms } from '../lib/words';

const REASONS = { sick: 'Sick', emergency: 'Emergency', other: 'Other' };

/** "Weekend call ×1, Weeknight ×2" per shift type key. */
function Breakdown({ counts, typeName }) {
  const entries = Object.entries(counts ?? {});
  if (!entries.length) return <span className="text-muted">–</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {entries.map(([key, n]) => (
        <Badge key={key} tone="neutral">
          {typeName(key)} ×{n}
        </Badge>
      ))}
    </span>
  );
}

export default function PaybacksPage() {
  const forms = wordForms();
  const { isChief } = useAuth();
  const types = useShiftTypes();
  const paybacks = usePaybacks();
  const [tab, setTab] = useState('open');
  const [applying, setApplying] = useState(null); // an owed payback row
  const [confirming, setConfirming] = useState(null); // { kind, row }

  const markRepaid = useMarkRepaid({ onSuccess: () => setConfirming(null) });
  const forgive = useForgivePayback({ onSuccess: () => setConfirming(null) });
  const undo = useUndoPayback({ onSuccess: () => setConfirming(null) });
  const undoCover = useUndoCover({ onSuccess: () => setConfirming(null) });
  const typeName = (key) => (types.data ?? []).find((t) => t.key === key)?.name ?? key;

  const columns = [
    { key: 'debtor_name', header: 'Owes', render: (p) => <span className="font-medium">{p.debtor_name}</span> },
    { key: 'creditor_name', header: 'To' },
    {
      key: 'covered',
      header: 'For covering',
      render: (p) => (
        <span>
          {formatDate(p.covered_date)} · {p.shift_type_name}
          {p.draft && !p.repay_draft && <Badge tone="warning" className="ml-1.5">Draft</Badge>}
        </span>
      ),
    },
  ];
  if (isChief) {
    columns.push(
      { key: 'reason', header: 'Reason', hideOnPhone: true, render: (p) => REASONS[p.reason] ?? '–' },
      { key: 'note', header: 'Note', hideOnPhone: true, render: (p) => <span className="[overflow-wrap:anywhere]">{p.note ?? '–'}</span> },
    );
  }

  const openColumns = [
    ...columns,
    ...(isChief
      ? [
          {
            key: 'actions',
            header: <span className="sr-only">Actions</span>,
            align: 'right',
            render: (p) => (
              <Button size="sm" onClick={() => setApplying(p)} aria-label={`Settle — ${p.debtor_name} owes ${p.creditor_name}`}>
                Settle
              </Button>
            ),
          },
        ]
      : []),
  ];

  const historyColumns = [
    ...columns,
    {
      key: 'status',
      header: 'Outcome',
      render: (p) =>
        p.status === 'forgiven' ? (
          <Badge tone="neutral">Forgiven</Badge>
        ) : (
          <span className="flex flex-wrap items-center gap-1.5">
            <Badge tone="success">Repaid</Badge>
            {p.repay_date ? `with ${formatDate(p.repay_date)}` : 'without a shift'}
            {p.repay_draft && <Badge tone="warning">Draft</Badge>}
          </span>
        ),
    },
    { key: 'settled_at', header: 'Settled', hideOnPhone: true, render: (p) => (p.settled_at ? formatTimestamp(p.settled_at) : '–') },
    ...(isChief
      ? [
          {
            key: 'actions',
            header: <span className="sr-only">Actions</span>,
            align: 'right',
            render: (p) => (
              <IconButton
                icon={Undo2}
                label={`Reopen — ${p.debtor_name} owes ${p.creditor_name}`}
                onClick={() => setConfirming({ kind: 'undo', row: p })}
              />
            ),
          },
        ]
      : []),
  ];

  const confirmText = {
    repaid: (p) => (
      <>
        Use this when {p.debtor_name} has already worked a shift for {p.creditor_name}, or they settled it themselves. No
        shift moves.
      </>
    ),
    forgive: (p) => (
      <>
        {p.creditor_name} gets nothing back: the debt is waived and the covered shift keeps counting for{' '}
        {p.debtor_name}.
      </>
    ),
    'undo-cover': (p) => (
      <>
        The shift returns to {p.debtor_name} and the debt is deleted. Use this when the cover was a mistake.
      </>
    ),
    undo: (p) => (
      <>
        {p.debtor_name} owes {p.creditor_name} a shift again.
        {p.repay_date && ` The shift on ${formatDate(p.repay_date)} goes back to ${p.creditor_name}.`}
      </>
    ),
  };
  const confirmAction = { repaid: markRepaid, forgive, undo, 'undo-cover': undoCover };
  const confirmTitle = {
    repaid: (p) => `Mark ${p.debtor_name}'s debt as repaid?`,
    forgive: (p) => `Forgive ${p.debtor_name}'s debt?`,
    'undo-cover': () => 'Undo this cover?',
    undo: () => 'Reopen this debt?',
  };
  const confirmLabel = { repaid: 'Mark as repaid', forgive: 'Forgive', 'undo-cover': 'Undo cover', undo: 'Reopen' };

  return (
    <>
      <PageHeader
        title="Paybacks"
        description={`Who covered for whom, and who still owes a shift. A covered shift keeps counting for the ${forms.one} who was due, so points stay the same.`}
      />

      <Card flush title="Balances" icon={Handshake}>
        <QueryState query={paybacks}>
          {({ balances }) => {
            const open = balances.filter((b) => b.owes_total || b.is_owed_total);
            if (!open.length) return <p className="p-4 text-sm text-muted">Nobody owes a shift.</p>;
            return (
              <Table
                caption={`Open debts per ${forms.one}, by shift type`}
                rows={open}
                rowKey={(b) => b.fellow_id}
                columns={[
                  { key: 'name', header: forms.One, render: (b) => <span className="font-medium">{b.name}</span> },
                  { key: 'owes', header: 'Owes', render: (b) => <Breakdown counts={b.owes} typeName={typeName} /> },
                  { key: 'is_owed', header: 'Is owed', render: (b) => <Breakdown counts={b.is_owed} typeName={typeName} /> },
                ]}
              />
            );
          }}
        </QueryState>
      </Card>

      <Card flush className="mt-4">
        <Tabs
          label="Ledger"
          value={tab}
          onChange={setTab}
          items={[
            { value: 'open', label: 'Open' },
            { value: 'history', label: 'History' },
          ]}
        />
        <QueryState query={paybacks}>
          {(data) => {
            const rows = data.paybacks.filter((p) => (tab === 'open' ? p.status === 'owed' : p.status !== 'owed'));
            if (!rows.length)
              return (
                <EmptyState icon={Handshake} title={tab === 'open' ? 'No open paybacks' : 'Nothing settled yet'}>
                  {tab === 'open'
                    ? isChief
                      ? 'To record a cover, open the shift on the Call & Weekends page and choose “Someone is covering this shift”.'
                      : 'When the chief records that somebody covered a shift, the debt shows up here.'
                    : 'Settled and forgiven debts will show up here.'}
                </EmptyState>
              );
            return (
              <Table
                caption={tab === 'open' ? 'Open paybacks' : 'Payback history'}
                columns={tab === 'open' ? openColumns : historyColumns}
                rows={rows}
              />
            );
          }}
        </QueryState>
      </Card>

      {!isChief && (
        <p className="mt-3 text-sm text-muted">Shifts in months that are not published yet are not taken into account.</p>
      )}

      {applying && (
        <ApplyPaybackModal
          payback={applying}
          onOther={(kind) => {
            setConfirming({ kind, row: applying });
            setApplying(null);
          }}
          onClose={() => setApplying(null)}
        />
      )}
      {confirming && (
        <ConfirmModal
          title={confirmTitle[confirming.kind](confirming.row)}
          confirmLabel={confirmLabel[confirming.kind]}
          danger={confirming.kind !== 'repaid'}
          loading={confirmAction[confirming.kind].isPending}
          onConfirm={() => confirmAction[confirming.kind].mutate(confirming.row.id)}
          onClose={() => setConfirming(null)}
        >
          {confirmText[confirming.kind](confirming.row)}
        </ConfirmModal>
      )}
    </>
  );
}