/**
 * Time off and shift swaps: fellows ask, the chief decides (api-requests.md).
 * The requesting fellow is prefilled from the sidebar's "Viewing as" picker.
 */
import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { CalendarCheck, Inbox, Plus, Repeat, UserRound } from 'lucide-react';
import {
  useCancelSwap,
  useCancelTimeOff,
  useDecideSwap,
  useDecideTimeOff,
  useSwapPreview,
  useSwaps,
  useTimeOff,
} from '../api/hooks';
import {
  Button,
  Card,
  ConfirmModal,
  EmptyState,
  PageHeader,
  QueryState,
  Select,
  Table,
  Tabs,
  toast,
} from '../components/ui';
import { ViewerPicker } from '../components/shell/Sidebar';
import {
  cancelColumn,
  decideColumn,
  swapColumns,
} from '../components/requests/RequestColumns';
import { ConflictsModal, GiveAwayModal, OverrideModal, SwapWarningsModal } from '../components/requests/DecisionModals';
import { PreferencesPanel } from '../components/requests/PreferencesPanel';
import { SwapForm, TimeOffForm } from '../components/requests/RequestForms';
import { TimeOffTab } from '../components/requests/TimeOffTab';
import { useAuth } from '../contexts/AuthContext';
import { useViewer } from '../contexts/ViewerContext';
import { REQUEST_STATUSES } from '../lib/labels';

const HISTORY_FILTERS = [
  { value: '', label: 'All decided' },
  ...REQUEST_STATUSES.filter((s) => s.value !== 'pending').map((s) => ({ value: s.value, label: s.label })),
];

const involvesViewer = (swap, viewerId) =>
  swap.from_fellow_id === viewerId || swap.to_fellow_id === viewerId;

export default function RequestsPage() {
  const { isChief } = useAuth();
  const { viewerId, fellows, locked } = useViewer();
  // A chief with an own login enters requests for others: preset nobody, or
  // the forms would offer only their own shifts, and faculty have none.
  const chosenId = isChief && locked ? null : viewerId;
  const [params] = useSearchParams();
  const linkedShift = params.get('swap') ?? undefined; // a shift clicked on the call calendar
  const [tab, setTab] = useState(linkedShift ? 'swaps' : 'time-off');
  const [entering, setEntering] = useState(false); // the chief's own form
  const [historyFilter, setHistoryFilter] = useState('');
  const [conflicts, setConflicts] = useState(null); // shifts inside an approved time off
  const [overrideSwap, setOverrideSwap] = useState(null); // the swap refused because of time off
  const [eligSwap, setEligSwap] = useState(null); // the swap refused because of level or group
  const [swapWarnings, setSwapWarnings] = useState(null); // { swap, warnings, note } from the preview
  const [cancelling, setCancelling] = useState(null); // { kind, row }
  const [giveAway, setGiveAway] = useState(null); // give-away row awaiting a receiver pick
  const [decideVars, setDecideVars] = useState(null); // approval vars to resend after warnings/override

  const timeOff = useTimeOff(isChief || !viewerId ? undefined : { fellow_id: viewerId });
  const swaps = useSwaps();
  const pendingShiftIds = new Set(
    (swaps.data ?? []).filter((s) => s.status === 'pending').map((s) => s.shift_id),
  );

  const decideTimeOff = useDecideTimeOff({
    onSuccess: (data) => {
      if (data.conflicts?.length) setConflicts(data.conflicts);
    },
  });
  const decideSwap = useDecideSwap({
    onError: (error, variables) => {
      // Time off is refused first, then eligibility (contract: api-pools.md).
      if (error.status === 409 && /time off/i.test(error.message)) {
        const row = swaps.data.find((s) => s.id === variables.id);
        setOverrideSwap({
          row,
          name: variables.to_fellow_id
            ? fellows.find((f) => f.id === variables.to_fellow_id)?.name
            : row?.to_fellow_name,
          extra: variables.to_fellow_id
            ? { to_fellow_id: variables.to_fellow_id, create_payback: variables.create_payback }
            : {},
        });
      } else if (error.status === 409 && /level or group|override_eligibility/i.test(error.message)) {
        const row = swaps.data.find((s) => s.id === variables.id);
        setEligSwap({
          row,
          name: variables.to_fellow_id
            ? fellows.find((f) => f.id === variables.to_fellow_id)?.name
            : row?.to_fellow_name,
          extra: variables.to_fellow_id
            ? { to_fellow_id: variables.to_fellow_id, create_payback: variables.create_payback }
            : {},
        });
      } else {
        toast.error(error.message);
      }
    },
  });
  const cancelTimeOff = useCancelTimeOff({ onSuccess: () => setCancelling(null) });
  const cancelSwap = useCancelSwap({ onSuccess: () => setCancelling(null) });

  // Approve looks first: the preview lists the scheduling checks the swap
  // would newly add (a warning, never a block). No warnings -> decide as today.
  // A give-away has no receiver, so the chief picks one (GiveAwayModal) first;
  // the preview then runs for that receiver.
  const previewSwap = useSwapPreview();
  const runApprovalPreview = (row, vars) => {
    setDecideVars(vars);
    previewSwap
      .mutateAsync({ id: row.id, toFellowId: vars.to_fellow_id })
      .then((data) =>
        data.warnings?.length
          ? setSwapWarnings({ swap: row, ...data })
          : decideSwap.mutate(vars),
      )
      .catch(() => {}); // the mutation cache already toasted the failure
  };
  const approveSwap = (row) => {
    if (!row.to_fellow_id) {
      setGiveAway(row);
      return;
    }
    runApprovalPreview(row, { id: row.id, decision: 'approved' });
  };
  const approvalBusyId = previewSwap.isPending
    ? previewSwap.variables?.id
    : decideSwap.isPending
      ? decideSwap.variables?.id
      : null;

  const pendingTimeOff = (timeOff.data ?? []).filter((r) => r.status === 'pending');
  const pendingSwaps = (swaps.data ?? []).filter(
    (s) => s.status === 'pending' && (isChief || involvesViewer(s, viewerId)),
  );

  const historySelect = (
    <div className="w-36">
      <Select
        aria-label="Filter history by status"
        options={HISTORY_FILTERS}
        value={historyFilter}
        onChange={(e) => setHistoryFilter(e.target.value)}
      />
    </div>
  );
  const inHistory = (row) => row.status !== 'pending' && (!historyFilter || row.status === historyFilter);

  if (!isChief && !viewerId) {
    return (
      <>
        <PageHeader title="Requests" description="Time off and shift swaps" />
        <Card title="Who is asking?" icon={UserRound}>
          <p className="mb-3 text-sm text-muted">
            Pick your name first — the forms and lists below are yours. This browser remembers it.
          </p>
          <ViewerPicker label="Your name" />
        </Card>
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Requests"
        description={isChief ? 'Decide time-off and swap requests' : 'Ask for time off or swap a call shift'}
        actions={
          isChief && (
            <Button icon={Plus} aria-expanded={entering} onClick={() => setEntering((open) => !open)}>
              New request
            </Button>
          )
        }
      />

      <Card flush>
        <Tabs
          label="Request type"
          value={tab}
          onChange={setTab}
          items={[
            { value: 'time-off', label: 'Time off', count: pendingTimeOff.length },
            { value: 'swaps', label: 'Shift swaps', count: pendingSwaps.length },
            { value: 'preferences', label: 'Rather not' },
          ]}
        />
      </Card>

      {isChief && entering && tab !== 'preferences' && (
        <div className="mt-4 max-w-2xl">
          {tab === 'time-off' ? (
            <TimeOffForm key={chosenId} viewerId={chosenId} fellows={fellows} />
          ) : (
            <SwapForm key={chosenId} viewerId={chosenId} fellows={fellows} pendingShiftIds={pendingShiftIds} />
          )}
        </div>
      )}

      {tab === 'preferences' ? (
        <PreferencesPanel key={chosenId} isChief={isChief} viewerId={chosenId} fellows={fellows} />
      ) : tab === 'time-off' ? (
        <TimeOffTab
          isChief={isChief}
          viewerId={viewerId}
          fellows={fellows}
          locked={locked}
          timeOff={timeOff}
          decideTimeOff={decideTimeOff}
          historySelect={historySelect}
          inHistory={inHistory}
          onWithdraw={(row) => setCancelling({ kind: 'withdraw', row })}
          onCancel={(row) => setCancelling({ kind: 'time-off', row })}
        />
      ) : isChief ? (
        <>
          <Card flush title="Waiting for a decision" icon={Inbox} className="mt-4">
            <QueryState query={swaps}>
              {(rows) => {
                const pending = rows.filter((s) => s.status === 'pending');
                return pending.length ? (
                  <Table
                    caption="Pending swap requests"
                    columns={swapColumns({
                      pendingOnly: true,
                      actions: decideColumn({
                        busyId: approvalBusyId,
                        onDecide: (row, decision) =>
                          decision === 'approved'
                            ? approveSwap(row)
                            : decideSwap.mutate({ id: row.id, decision }),
                      }),
                    })}
                    rows={pending}
                  />
                ) : (
                  <EmptyState icon={CalendarCheck} title="Nothing waiting">
                    No swap requests need a decision.
                  </EmptyState>
                );
              }}
            </QueryState>
          </Card>
          <Card flush title="History" className="mt-4" actions={historySelect}>
            <QueryState query={swaps}>
              {(rows) => {
                const history = rows.filter(inHistory);
                return history.length ? (
                  <Table caption="Swap history" columns={swapColumns({})} rows={history} />
                ) : (
                  <EmptyState icon={Inbox} title="Nothing here yet">
                    Decided requests will show up here.
                  </EmptyState>
                );
              }}
            </QueryState>
          </Card>
        </>
      ) : (
        <div className="mt-4 grid items-start gap-4 xl:grid-cols-2">
          <SwapForm
            key={viewerId}
            viewerId={viewerId}
            fellows={fellows}
            pendingShiftIds={pendingShiftIds}
            initialShiftId={linkedShift}
            allowGiveAway
          />
          <Card flush title="Your swap requests" icon={Repeat}>
            <QueryState query={swaps}>
              {(rows) => {
                const mine = rows.filter((s) => involvesViewer(s, viewerId));
                return mine.length ? (
                  <Table
                    caption="Your swap requests"
                    columns={swapColumns({
                      actions: cancelColumn({ onCancel: (row) => setCancelling({ kind: 'swap', row }) }),
                    })}
                    rows={mine}
                  />
                ) : (
                  <EmptyState icon={Repeat} title="No swaps yet">
                    Anything you send will show up here.
                  </EmptyState>
                );
              }}
            </QueryState>
          </Card>
        </div>
      )}

      {conflicts && <ConflictsModal conflicts={conflicts} onClose={() => setConflicts(null)} />}

      {overrideSwap && (
        <OverrideModal
          swap={overrideSwap.row}
          receiverName={overrideSwap.name}
          pending={decideSwap.isPending}
          onApprove={() => {
            decideSwap.mutate({
              ...overrideSwap.extra,
              id: overrideSwap.row.id,
              decision: 'approved',
              override_time_off: true,
            });
            setOverrideSwap(null);
          }}
          onClose={() => setOverrideSwap(null)}
        />
      )}

      {eligSwap && (
        <ConfirmModal
          title="Outside the level or group"
          confirmLabel="Approve anyway"
          loading={decideSwap.isPending}
          onConfirm={() => {
            decideSwap.mutate({
              ...eligSwap.extra,
              id: eligSwap.row.id,
              decision: 'approved',
              override_eligibility: true,
            });
            setEligSwap(null);
          }}
          onClose={() => setEligSwap(null)}
        >
          {eligSwap.name ?? 'They'} may not take this shift on its date — the level or group limit says no. Approving
          gives it to them anyway, and the fair share counts it for them.
        </ConfirmModal>
      )}

      {swapWarnings && (
        <SwapWarningsModal
          preview={swapWarnings}
          pending={decideSwap.isPending}
          onApprove={() => {
            decideSwap.mutate(decideVars);
            setSwapWarnings(null);
          }}
          onClose={() => setSwapWarnings(null)}
        />
      )}

      {giveAway && (
        <GiveAwayModal
          swap={giveAway}
          fellows={fellows}
          onSubmit={(receiverId, createPayback) => {
            const vars = {
              id: giveAway.id,
              decision: 'approved',
              to_fellow_id: receiverId,
              create_payback: createPayback,
            };
            setGiveAway(null);
            runApprovalPreview(giveAway, vars);
          }}
          onClose={() => setGiveAway(null)}
        />
      )}

      {cancelling && (
        <ConfirmModal
          title={cancelling.kind === 'withdraw' ? 'Withdraw this approval?' : 'Cancel this request?'}
          confirmLabel={cancelling.kind === 'withdraw' ? 'Withdraw' : 'Delete'}
          loading={cancelling.kind === 'swap' ? cancelSwap.isPending : cancelTimeOff.isPending}
          onConfirm={() =>
            (cancelling.kind === 'swap' ? cancelSwap : cancelTimeOff).mutate(cancelling.row.id)
          }
          onClose={() => setCancelling(null)}
        >
          {cancelling.kind === 'withdraw'
            ? 'The days become available for call again; the request stays cancelled and cannot be reopened.'
            : 'It leaves the pending queue and cannot be reopened; a new request can be sent instead.'}
        </ConfirmModal>
      )}
    </>
  );
}
