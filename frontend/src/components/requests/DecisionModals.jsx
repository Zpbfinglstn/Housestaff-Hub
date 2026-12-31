/** The three decision modals of the Requests page: conflicts, time-off override, swap warnings. */
import { useState } from 'react';
import { Button, Checkbox, ConfirmModal, Modal, Select, ShiftDot } from '../ui';
import { formatDate } from '../../lib/dates';
import { wordForms } from '../../lib/words';

/** Shifts that fell inside a time off the chief just approved. */
export function ConflictsModal({ conflicts, onClose }) {
  return (
    <Modal
      title={`Approved, but ${conflicts.length} call ${conflicts.length === 1 ? 'shift falls' : 'shifts fall'} inside`}
      onClose={onClose}
      footer={<Button onClick={onClose}>Got it</Button>}
    >
      <p className="text-sm text-muted">
        Give {conflicts.length === 1 ? 'it' : 'them'} to someone else on the Call & Weekends page.
      </p>
      <ul className="divide-y divide-line">
        {conflicts.map((s) => (
          <li key={s.id} className="flex items-center gap-2 py-2 text-sm">
            <ShiftDot color={s.shift_type_color} />
            <span className="font-medium">{formatDate(s.date)}</span>
            <span className="text-muted">{s.shift_type_name}</span>
          </li>
        ))}
      </ul>
    </Modal>
  );
}

/** The swap the server refused because the target has approved time off (the 409 flow). */
export function OverrideModal({ swap, receiverName, pending, onApprove, onClose }) {
  return (
    <Modal
      title="Approved time off in the way"
      size="sm"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={pending} onClick={onApprove}>
            Approve anyway
          </Button>
        </>
      }
    >
      <p className="text-sm text-muted">
        <strong className="font-medium text-ink">{receiverName ?? swap.to_fellow_name}</strong> has approved time off
        on {formatDate(swap.shift_date)}. Approving anyway gives them the {swap.shift_type_name} shift on that day.
      </p>
    </Modal>
  );
}

/**
 * A give-away has no receiver: the chief picks one here, with the optional
 * payback (default off). After this the same warnings preview runs for the
 * chosen receiver before the approval is sent.
 */
export function GiveAwayModal({ swap, fellows, onSubmit, onClose }) {
  const forms = wordForms();
  const [receiverId, setReceiverId] = useState('');
  const [createPayback, setCreatePayback] = useState(false);
  return (
    <Modal
      title={`Who takes ${swap.from_fellow_name}'s shift?`}
      description={`${formatDate(swap.shift_date)} · ${swap.shift_type_name}`}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!receiverId} onClick={() => onSubmit(receiverId, createPayback)}>
            Continue
          </Button>
        </>
      }
    >
      <Select
        label={forms.One}
        required
        placeholder={`Choose a ${forms.one}`}
        options={fellows.filter((f) => f.id !== swap.from_fellow_id).map((f) => ({ value: f.id, label: f.name }))}
        value={receiverId}
        onChange={(e) => setReceiverId(e.target.value)}
      />
      <Checkbox
        label="Payback owed"
        hint={`Tick if ${swap.from_fellow_name} should work a shift of the same type in return. Otherwise the shift simply counts for whoever takes it.`}
        checked={createPayback}
        onChange={(e) => setCreatePayback(e.target.checked)}
      />
      <p className="text-xs text-muted">You see any scheduling warnings before the shift moves.</p>
    </Modal>
  );
}

/**
 * The scheduling checks approving the swap would newly introduce for the
 * receiving fellow (GET /api/swaps/{id}/preview). A warning, never a block:
 * "Approve anyway" decides as usual, and the server's time-off 409 keeps its
 * own override turn afterwards.
 */
export function SwapWarningsModal({ preview, pending, onApprove, onClose }) {
  return (
    <ConfirmModal
      title={`Scheduling checks for ${preview.fellow_name}`}
      confirmLabel="Approve anyway"
      loading={pending}
      onConfirm={onApprove}
      onClose={onClose}
    >
      <ul className="mb-2 divide-y divide-line">
        {preview.warnings.map((warning) => (
          <li key={warning.code} className="py-1.5">
            <span className="font-medium text-ink">{warning.message}</span>
            <span className="text-muted"> ({warning.dates.map((date) => formatDate(date)).join('; ')})</span>
          </li>
        ))}
      </ul>
      {preview.note}
    </ConfirmModal>
  );
}
