import { useState } from 'react';
import { useCreateAccounts, useCreateFellowsBulk } from '../../api/hooks';
import { Button, Checkbox, Input, Modal, PhiNotice, Select, Textarea } from '../ui';
import { personRoles, roleHint } from '../../lib/labels';
import { useForm } from '../../lib/useForm';
import { InviteCodesModal } from './InviteCodes';

/**
 * Add one or many people at once (api-people.md, POST /api/fellows/bulk):
 * one name per line, one level and role for all, and the optional
 * "Give them their own logins too?" step from the suggested screen.
 * Names already on the list are left out by the server and shown here.
 */
export function AddPeopleModal({ onClose }) {
  const form = useForm({ names: '', role: 'fellow', level: '', giveLogins: false });
  const bulk = useCreateFellowsBulk();
  const accounts = useCreateAccounts();
  const [result, setResult] = useState(null); // { created, already_there }
  const [codes, setCodes] = useState(null);

  const names = form.values.names
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

  const submit = async () => {
    const level = form.values.level === '' ? undefined : Number(form.values.level);
    const people = names.map((name) => ({
      name,
      role: form.values.role,
      ...(level === undefined ? {} : { training_year: level }),
    }));
    try {
      const created = await bulk.mutateAsync({ people });
      setResult(created);
      if (form.values.giveLogins && created.created.length) {
        const made = await accounts.mutateAsync({
          fellow_ids: created.created.map((person) => person.id),
        });
        setCodes(made.invites);
      }
    } catch {
      // The refusal is already shown (toast, or the field errors above).
    }
  };

  if (result) {
    return (
      <Modal
        title="People added"
        onClose={onClose}
        footer={<Button variant="primary" onClick={onClose}>Done</Button>}
      >
        <p className="text-sm text-muted">
          {result.created.length
            ? `${result.created.length} ${result.created.length === 1 ? 'person' : 'people'} added.`
            : 'Nobody added — every name was already on the list.'}
        </p>
        {result.already_there.length > 0 && (
          <p className="text-sm text-muted">
            Already on the list (left out): {result.already_there.join(', ')}.
          </p>
        )}
        {codes && <InviteCodesModal invites={codes} onClose={() => setCodes(null)} />}
      </Modal>
    );
  }

  return (
    <Modal
      title="Add people"
      description="One name per line. Program members only, never a patient."
      onClose={onClose}
      onSubmit={submit}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            type="submit"
            variant="primary"
            loading={bulk.isPending || accounts.isPending}
            disabled={names.length === 0}
          >
            Add {names.length || ''} {names.length === 1 ? 'person' : 'people'}
          </Button>
        </>
      }
    >
      <PhiNotice />
      <Textarea
        label="Names"
        required
        rows={6}
        placeholder={'Avery Faux\nBlake Mock'}
        hint="One name per line. Names already on the list are left out."
        error={bulk.error?.fields?.name}
        {...form.field('names')}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <Select label="Role" options={personRoles()} hint={roleHint()} {...form.field('role')} />
        <Input
          label="Training level for all"
          type="number"
          min={1}
          max={10}
          hint="Empty: no level yet."
          error={bulk.error?.fields?.training_year}
          {...form.field('level')}
        />
      </div>
      <Checkbox
        label="Give them their own logins too?"
        hint="Creates an invite code per person, shown once for you to hand over."
        {...form.checkbox('giveLogins')}
      />
    </Modal>
  );
}