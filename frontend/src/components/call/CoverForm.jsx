/**
 * "Someone is covering this shift" — the chief's cover recorder inside the
 * shift dialog (contract: api-v2.md). The coverer works the shift, it keeps
 * counting for the fellow who was due, and (by default) owes them one back.
 * A time-off 409 gets its own override turn, like swap approval.
 */
import { useState } from 'react';
import { Handshake } from 'lucide-react';
import { useCoverShift } from '../../api/hooks';
import { Button, Checkbox, ConfirmModal, PhiNotice, Select, Textarea, toast } from '../ui';
import { useViewer } from '../../contexts/ViewerContext';
import { formatDate } from '../../lib/dates';
import { useForm } from '../../lib/useForm';

const REASONS = [
  { value: 'sick', label: 'Sick' },
  { value: 'emergency', label: 'Emergency' },
  { value: 'other', label: 'Other' },
];

export function CoverForm({ shift, onDone }) {
  const { fellows } = useViewer();
  const [open, setOpen] = useState(false);
  const [timeOffTurn, setTimeOffTurn] = useState(false);
  const [eligTurn, setEligTurn] = useState(false);
  const form = useForm({
    coverer_fellow_id: '',
    payback_owed: true, // the debt is the point of a cover; on by default
    reason: 'other',
    note: '',
  });
  const cover = useCoverShift({
    onSuccess: onDone,
    onError: (error) => {
      // Time off is refused first, then eligibility (contract: api-pools.md).
      if (error.status === 409 && /time off/i.test(error.message)) setTimeOffTurn(true);
      else if (error.status === 409 && /level or group|override_eligibility/i.test(error.message)) setEligTurn(true);
      else toast.error(error.message);
    },
  });
  const errors = cover.error?.fields ?? {};

  const send = (extra = {}) =>
    cover.mutate({ id: shift.id, ...form.payload(), ...extra });

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="flex w-full items-center gap-2 rounded-md border border-line px-3 py-2 text-sm font-medium
          text-accent transition-colors hover:bg-raised touch:min-h-10"
      >
        <Handshake className="h-4 w-4" aria-hidden="true" />
        Someone is covering this shift
      </button>
    );
  }

  return (
    <>
      <div className="space-y-4 rounded-md border border-line p-3">
        <p className="text-sm text-muted">
          Somebody else works this shift. It still counts for {shift.credit_fellow_name ?? shift.fellow_name}, and{' '}
          {shift.fellow_name} owes the coverer a shift of the same type.
        </p>
        <PhiNotice />
        <Select
          label="Coverer"
          required
          placeholder="Who takes it?"
          options={fellows.filter((f) => f.id !== shift.fellow_id).map((f) => ({ value: f.id, label: f.name }))}
          error={errors.coverer_fellow_id}
          {...form.field('coverer_fellow_id')}
        />
        <Checkbox
          label="Payback owed"
          hint="Untick if nothing is owed. The shift then counts for the coverer."
          {...form.checkbox('payback_owed')}
        />
        {form.values.payback_owed && (
          <>
            <Select label="Reason" options={REASONS} error={errors.reason} {...form.field('reason')} />
            <Textarea
              label="Note"
              hint="Only the chief sees the reason and the note."
              error={errors.note}
              {...form.field('note')}
            />
          </>
        )}
        <div className="flex gap-2">
          <Button variant="primary" loading={cover.isPending} disabled={!form.values.coverer_fellow_id} onClick={() => send()}>
            Record cover
          </Button>
          <Button onClick={() => setOpen(false)}>Cancel</Button>
        </div>
      </div>
      {timeOffTurn && (
        <ConfirmModal
          title="Approved time off in the way"
          confirmLabel="Record anyway"
          loading={cover.isPending}
          onConfirm={() => {
            setTimeOffTurn(false);
            send({ override_time_off: true });
          }}
          onClose={() => setTimeOffTurn(false)}
        >
          {fellows.find((f) => f.id === form.values.coverer_fellow_id)?.name} has approved time off on{' '}
          {formatDate(shift.date)}. Recording the cover gives them the shift anyway.
        </ConfirmModal>
      )}
      {eligTurn && (
        <ConfirmModal
          title="Outside the level or group"
          confirmLabel="Record anyway"
          loading={cover.isPending}
          onConfirm={() => {
            setEligTurn(false);
            send({ override_eligibility: true });
          }}
          onClose={() => setEligTurn(false)}
        >
          The coverer&apos;s level or group may not take this shift on {formatDate(shift.date)}. Recording the cover
          gives it to them anyway, and the fair share counts it for them.
        </ConfirmModal>
      )}
    </>
  );
}