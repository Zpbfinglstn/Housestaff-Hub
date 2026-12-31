import { useState } from 'react';
import { Trash2 } from 'lucide-react';
import { useCreateShift, useDeleteShift, usePools, useUpdateShift } from '../../api/hooks';
import { Badge, Button, ConfirmModal, Input, Modal, PhiNotice, Select, Textarea } from '../ui';
import { CoverForm } from './CoverForm';
import { useAuth } from '../../contexts/AuthContext';
import { useViewer } from '../../contexts/ViewerContext';
import { formatDate, todayISO } from '../../lib/dates';
import { useForm } from '../../lib/useForm';
import { wordForms } from '../../lib/words';

/** Adds a shift (`date` prefill when the chief clicked a day) or edits one. */
export function ShiftModal({ shift, date, typeId, shiftTypes, onClose }) {
  const { isChief } = useAuth();
  const forms = wordForms();
  const { fellows } = useViewer();
  const editing = Boolean(shift);
  const tied = Boolean(shift?.credit_fellow_id); // the server refuses to move it (409)
  const form = useForm({
    date: shift?.date ?? date ?? todayISO(),
    shift_type_id: shift?.shift_type_id ?? typeId ?? '',
    fellow_id: shift?.fellow_id ?? '',
    note: shift?.note ?? '',
  });
  const create = useCreateShift({ onSuccess: onClose });
  const update = useUpdateShift({ onSuccess: onClose });
  const remove = useDeleteShift();
  const [confirming, setConfirming] = useState(false);
  const [overriding, setOverriding] = useState(false); // ineligible pick, chief says save anyway
  const save = editing ? update : create;
  const errors = save.error?.fields ?? {};
  const typeOptions = shiftTypes
    .filter((t) => t.active || t.id === shift?.shift_type_id)
    .map((t) => ({ value: t.id, label: t.name }));

  // Who may take this type on this date, straight from the server (api-pools.md).
  const pools = usePools(form.values.date);
  const typePool = (pools.data?.shift_types ?? []).find((s) => s.shift_type_id === form.values.shift_type_id);
  const person = (pools.data?.people ?? []).find((p) => p.fellow_id === form.values.fellow_id);
  const ineligible = Boolean(
    typePool?.limited && form.values.fellow_id && !typePool.fellow_ids.includes(form.values.fellow_id),
  );
  const away = Boolean(person && (person.time_off || person.exempt || person.no_call));

  // Can take it first, away that day next, outside level or group last.
  const rank = (f) => {
    if (typePool?.limited && !typePool.fellow_ids.includes(f.id)) return 2;
    return personAway(f.id) ? 1 : 0;
  };
  const personAway = (id) => {
    const p = (pools.data?.people ?? []).find((x) => x.fellow_id === id);
    return Boolean(p && (p.time_off || p.exempt || p.no_call));
  };
  const suffix = (f) => {
    if (typePool?.limited && !typePool.fellow_ids.includes(f.id)) return ' — may not take this shift';
    if (personAway(f.id)) return ' — away that day';
    return '';
  };
  const fellowOptions = [...fellows]
    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name))
    .map((f) => ({ value: f.id, label: `${f.name}${suffix(f)}` }));
  if (editing && !fellows.some((f) => f.id === shift.fellow_id)) {
    fellowOptions.unshift({ value: shift.fellow_id, label: `${shift.fellow_name} (inactive)` });
  }

  const submit = () => save.mutate(editing ? { id: shift.id, ...form.payload() } : form.payload());
  const onSubmit = () => {
    if (ineligible && !overriding) setOverriding(true);
    else submit();
  };

  return (
    <>
      <Modal
        title={editing ? `Edit ${shift.fellow_name}'s ${shift.shift_type_name}` : 'Add a shift'}
        onClose={onClose}
        onSubmit={onSubmit}
        footer={
          <>
            {editing && (
              <Button variant="danger" icon={Trash2} className="mr-auto" onClick={() => setConfirming(true)}>
                Delete
              </Button>
            )}
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" loading={save.isPending}>
              {editing ? 'Save changes' : 'Add shift'}
            </Button>
          </>
        }
      >
        <PhiNotice />
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Date" type="date" required disabled={tied} error={errors.date} {...form.field('date')} />
          <Select
            label="Shift type"
            required
            disabled={tied}
            placeholder="Choose a shift type"
            options={typeOptions}
            error={errors.shift_type_id}
            {...form.field('shift_type_id')}
          />
        </div>
        <Select
          label={forms.One}
          required
          disabled={tied}
          placeholder={`Choose a ${forms.one}`}
          options={fellowOptions}
          error={errors.fellow_id}
          {...form.field('fellow_id')}
        />
        {ineligible && (
          <p className="rounded-md border border-line bg-raised px-3 py-2 text-xs text-muted">
            <span className="font-medium text-ink">
              {fellows.find((f) => f.id === form.values.fellow_id)?.name} may not take this shift on {formatDate(form.values.date)}
            </span>
            {away && ' They are also away that day.'} The level or group limit says no. Saving keeps the shift and
            marks it; the fair share then counts it for them.
          </p>
        )}
        <Textarea label="Note" hint="Optional. No patient information." error={errors.note} {...form.field('note')} />
        {editing && shift.reason && (
          <p className="rounded-md bg-raised px-3 py-2 text-xs text-muted">
            <span className="font-medium text-ink">Why this shift:</span> {shift.reason}
            <span className="block text-muted">Set by auto-fill; not editable here.</span>
          </p>
        )}
        {editing && shift.credit_fellow_name && (
          <p className="text-xs text-muted">
            Part of a cover or payback: {shift.fellow_name} works it, but it counts for{' '}
            <Badge tone="accent">{shift.credit_fellow_name}</Badge>. To change the date, type or {forms.one}, undo that on
            the Paybacks page first.
          </p>
        )}
        {editing && isChief && <CoverForm shift={shift} onDone={onClose} />}
      </Modal>
      {overriding && (
        <ConfirmModal
          title="Save a shift the limits say no to?"
          confirmLabel="Save anyway"
          loading={save.isPending}
          onConfirm={() => {
            setOverriding(false);
            submit();
          }}
          onClose={() => setOverriding(false)}
        >
          {fellows.find((f) => f.id === form.values.fellow_id)?.name} is outside the level or group for this shift on{' '}
          {formatDate(form.values.date)}. The server keeps the shift and marks it, and the fair share counts it for
          them.
        </ConfirmModal>
      )}
      {confirming && (
        <ConfirmModal
          title={`Delete ${shift.fellow_name}'s ${shift.shift_type_name}?`}
          loading={remove.isPending}
          onConfirm={() => remove.mutate(shift.id, { onSuccess: onClose })}
          onClose={() => setConfirming(false)}
        >
          {formatDate(shift.date)}. This cannot be undone.
          {shift.credit_fellow_name && (
            <>
              {' '}
              It is part of a cover or payback: {shift.credit_fellow_name} loses its points. If it repaid a debt, that
              debt is owed again. If it was a cover, the debt stays open; forgive it on the Paybacks page if the
              shift was never worked.
            </>
          )}
        </ConfirmModal>
      )}
    </>
  );
}