/**
 * The chief's "apply payback" dialog: pick one of the creditor's upcoming
 * shifts for the debtor to work (contract: api-v2.md). Same shift type only
 * unless the chief ticks the override; a time-off 409 gets its own turn.
 * `onOther(kind)`: 'repaid', 'forgive' or 'undo-cover' instead of a shift.
 */
import { useState } from 'react';
import { CalendarX2 } from 'lucide-react';
import { useApplyPayback, usePaybackOptions } from '../../api/hooks';
import { Badge, Button, Checkbox, ConfirmModal, EmptyState, Modal, QueryState, ShiftDot, toast } from '../ui';
import { formatDate } from '../../lib/dates';

export function ApplyPaybackModal({ payback, onOther, onClose }) {
  const [showAll, setShowAll] = useState(false);
  const [selectedId, setSelectedId] = useState('');
  const [typeOverride, setTypeOverride] = useState(false);
  const [timeOffTurn, setTimeOffTurn] = useState(false);
  const [eligTurn, setEligTurn] = useState(false);
  const apply = useApplyPayback({
    onSuccess: onClose,
    onError: (error) => {
      // Time off is refused first, then eligibility (contract: api-pools.md).
      if (error.status === 409 && /time off/i.test(error.message)) setTimeOffTurn(true);
      else if (error.status === 409 && /level or group|override_eligibility/i.test(error.message)) setEligTurn(true);
      else toast.error(error.message);
    },
  });

  // Every write reloads what is on screen, but a settled debt has no options any more (409).
  const options = usePaybackOptions(payback.id, showAll ? { all_types: true } : undefined, {
    enabled: apply.isIdle || apply.isError,
  });
  const found = options.data?.options ?? [];
  const chosen = found.find((o) => o.shift.id === selectedId);
  const needsTypeOverride = Boolean(chosen && !chosen.same_type);
  const send = (extra = {}) =>
    apply.mutate({
      id: payback.id,
      shift_id: selectedId,
      override_shift_type: needsTypeOverride,
      ...extra,
    });

  return (
    <>
      <Modal
        title={`${payback.debtor_name} owes ${payback.creditor_name} a shift`}
        size="lg"
        onClose={onClose}
        description={`For covering ${formatDate(payback.covered_date)} (${payback.shift_type_name}). Choose one of ${payback.creditor_name}'s upcoming shifts for ${payback.debtor_name} to work. It keeps counting for ${payback.creditor_name}.`}
        footer={
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button
              variant="primary"
              loading={apply.isPending}
              disabled={!chosen || (needsTypeOverride && !typeOverride)}
              onClick={() => send()}
            >
              Apply payback
            </Button>
          </>
        }
      >
        <Checkbox
          label="Also show other shift types"
          hint={`Otherwise only ${payback.shift_type_name} shifts are listed, the same type that was covered.`}
          checked={showAll}
          onChange={(e) => {
            setShowAll(e.target.checked);
            setSelectedId('');
            setTypeOverride(false);
          }}
        />
        <QueryState query={options}>
          {(data) =>
            data.options.length ? (
              // Kept short, so that the other ways to settle below it are seen.
              <ul className="max-h-72 divide-y divide-line overflow-y-auto rounded-md border border-line">
                {data.options.map((o) => (
                  <li key={o.shift.id}>
                    <label
                      className={`flex cursor-pointer items-start gap-3 px-3 py-2 text-sm ${
                        selectedId === o.shift.id ? 'bg-accent-soft' : ''
                      }`}
                    >
                      <input
                        type="radio"
                        name="payback-shift"
                        className="mt-1 h-4 w-4 shrink-0"
                        checked={selectedId === o.shift.id}
                        onChange={() => {
                          setSelectedId(o.shift.id);
                          setTypeOverride(false);
                        }}
                      />
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-1.5 font-medium">
                          <ShiftDot color={o.shift.shift_type_color} />
                          {formatDate(o.shift.date)} · {o.shift.shift_type_name}
                          {!o.same_type && <Badge tone="warning">Different type</Badge>}
                        </span>
                        {o.debtor_time_off && (
                          <span className="mt-0.5 flex items-center gap-1.5">
                            <Badge tone="warning">Time off</Badge>
                            <span className="text-xs text-muted">
                              {payback.debtor_name} has approved time off on this date.
                            </span>
                          </span>
                        )}
                        {o.warnings.map((w) => (
                          <span key={w.code} className="mt-0.5 block text-xs text-muted">
                            {w.message}
                          </span>
                        ))}
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            ) : (
              <EmptyState icon={CalendarX2} title="No upcoming shifts to offer">
                {showAll
                  ? `${payback.creditor_name} has no upcoming shift that ${payback.debtor_name} could take.`
                  : 'Tick the box above to look at other shift types.'}
              </EmptyState>
            )
          }
        </QueryState>
        {needsTypeOverride && (
          <Checkbox
            label="Use this different shift type anyway"
            checked={typeOverride}
            onChange={(e) => setTypeOverride(e.target.checked)}
          />
        )}
        {found.length > 0 && <p className="text-xs text-muted">{options.data.note}</p>}
        <div className="border-t border-line pt-4">
          <p className="mb-2 text-sm font-medium">Or close it without moving a shift</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={() => onOther('repaid')}>
              Mark as repaid
            </Button>
            <Button size="sm" onClick={() => onOther('forgive')}>
              Forgive
            </Button>
            <Button size="sm" onClick={() => onOther('undo-cover')}>
              Undo the cover
            </Button>
          </div>
        </div>
      </Modal>
      {timeOffTurn && (
        <ConfirmModal
          title="Approved time off in the way"
          confirmLabel="Apply anyway"
          loading={apply.isPending}
          onConfirm={() => {
            setTimeOffTurn(false);
            send({ override_time_off: true });
          }}
          onClose={() => setTimeOffTurn(false)}
        >
          {payback.debtor_name} has approved time off on {formatDate(chosen?.shift.date)}. Applying anyway gives
          them that shift.
        </ConfirmModal>
      )}
      {eligTurn && (
        <ConfirmModal
          title="Outside the level or group"
          confirmLabel="Apply anyway"
          loading={apply.isPending}
          onConfirm={() => {
            setEligTurn(false);
            send({ override_eligibility: true });
          }}
          onClose={() => setEligTurn(false)}
        >
          {payback.debtor_name}&apos;s level or group may not take this shift on {formatDate(chosen?.shift.date)}.
          Applying anyway gives it to them, and the fair share counts it for them.
        </ConfirmModal>
      )}
    </>
  );
}