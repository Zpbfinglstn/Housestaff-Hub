import { useState } from 'react';
import { useUpdateFellow } from '../../api/hooks';
import { useAuth } from '../../contexts/AuthContext';
import { Button, Checkbox, ConfirmModal, Input, Modal, PhiNotice, Select } from '../ui';
import { personRoles, roleHint } from '../../lib/labels';
import { useForm } from '../../lib/useForm';
import { leavingReminders } from './reminders';

/**
 * Edit one person. The training level shown is the computed value for today;
 * sending it back changes nothing, another number corrects it. A person past
 * the program's last level (finishing) gets the chief's explicit decision here
 * — nothing is ever removed automatically.
 */
export function EditPersonModal({ person, account, onClose }) {
  const { refreshSession } = useAuth();
  const form = useForm({
    name: person.name,
    role: person.role,
    training_year: person.training_year ?? '',
    active: person.active,
  });
  const [confirmLeave, setConfirmLeave] = useState(false);

  const save = useUpdateFellow({
    onSuccess: () => {
      refreshSession(); // the presentation calendar reads names from the session
      onClose();
    },
  });
  const leave = useUpdateFellow({
    onSuccess: () => {
      refreshSession();
      leavingReminders(account);
      onClose();
    },
  });

  const stays = () =>
    save.mutate({ id: person.id, training_year: Number(form.values.training_year) });

  return (
    <Modal
      title={`Edit ${person.name}`}
      onClose={onClose}
      onSubmit={() => save.mutate({ id: person.id, ...form.payload() })}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={save.isPending}>
            Save changes
          </Button>
        </>
      }
    >
      <PhiNotice />
      <Input
        label="Name"
        required
        maxLength={255}
        hint="Program members only, never a patient."
        error={save.error?.fields?.name}
        {...form.field('name')}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <Select label="Role" options={personRoles()} hint={roleHint()} {...form.field('role')} />
        <Input
          label="Training level"
          type="number"
          min={1}
          max={10}
          hint="The level today. It goes up by itself every academic year; change it only to correct it."
          error={save.error?.fields?.training_year}
          {...form.field('training_year')}
        />
      </div>

      {person.finishing ? (
        <div className="space-y-3 rounded-md border border-line bg-raised/40 p-3">
          <p className="text-sm text-muted">
            <strong className="font-medium text-ink">Past the program&apos;s last level.</strong> Nothing happens by
            itself — decide: they have left, or they stay at the level above.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button variant="danger" onClick={() => setConfirmLeave(true)}>
              Has left
            </Button>
            <Button
              variant="primary"
              loading={save.isPending}
              disabled={form.values.training_year === ''}
              onClick={stays}
            >
              Stays, at this level
            </Button>
          </div>
        </div>
      ) : (
        <Checkbox
          label="Active"
          hint="Inactive people keep their history but take no call and present nothing. Making somebody inactive also ends their own login and its sessions."
          {...form.checkbox('active')}
        />
      )}

      {confirmLeave && (
        <ConfirmModal
          title={`Make ${person.name} inactive?`}
          confirmLabel="Has left"
          loading={leave.isPending}
          onConfirm={() => {
            setConfirmLeave(false);
            leave.mutate({ id: person.id, active: false });
          }}
          onClose={() => setConfirmLeave(false)}
        >
          They keep their history but take no call and present nothing, and their own login and its sessions end at
          once.
        </ConfirmModal>
      )}
    </Modal>
  );
}