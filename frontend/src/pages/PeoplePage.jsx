import { useState } from 'react';
import { Link } from 'react-router-dom';
import { KeyRound, Pencil, Trash2, UserPlus, UserRoundCheck, UserRoundX, Users } from 'lucide-react';
import {
  useAccounts,
  useDeleteFellow,
  useFellows,
  useSettings,
  useUpdateFellow,
} from '../api/hooks';
import { AddPeopleModal } from '../components/people/AddPeopleModal';
import { EditPersonModal } from '../components/people/EditPersonModal';
import { LoginModal } from '../components/people/LoginModal';
import { leavingReminders } from '../components/people/reminders';
import {
  Badge,
  Button,
  Card,
  ConfirmModal,
  EmptyState,
  IconButton,
  Modal,
  PageHeader,
  QueryState,
  Table,
  Tabs,
  toast,
} from '../components/ui';
import { useAuth } from '../contexts/AuthContext';
import { labelFor, personRoles } from '../lib/labels';
import { wordForms } from '../lib/words';

const LOGIN_STATUS = {
  ready: { tone: 'success', label: 'Own login' },
  invited: { tone: 'info', label: 'Invited' },
  needs_code: { tone: 'warning', label: 'Code expired' },
  off: { tone: 'neutral', label: 'Login off' },
};

/** Delete only works when nothing refers to the person; otherwise the server
 *  says why and the chief should make them inactive instead (api-people.md). */
function DeletePersonModal({ person, account, onClose }) {
  const { refreshSession } = useAuth();
  const [error, setError] = useState('');
  const remove = useDeleteFellow({
    onSuccess: () => {
      refreshSession();
      onClose();
    },
    onError: (err) => setError(err.message), // shown here, not only as a toast
  });
  const leave = useUpdateFellow({
    onSuccess: () => {
      refreshSession();
      leavingReminders(account);
      onClose();
    },
  });

  return (
    <Modal
      title={`Delete ${person.name}?`}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          {person.active && (
            <Button loading={leave.isPending} onClick={() => leave.mutate({ id: person.id, active: false })}>
              Make inactive
            </Button>
          )}
          <Button variant="danger" icon={Trash2} loading={remove.isPending} onClick={() => remove.mutate(person.id)}>
            Delete
          </Button>
        </>
      }
    >
      <p className="text-sm text-muted">
        Delete only works when nothing refers to this person — for a mistake, for example. History is never deleted:
        if the server refuses, make them inactive instead so the history stays complete.
      </p>
      {error && <p className="mt-3 text-sm text-red-700 dark:text-red-400">{error}</p>}
    </Modal>
  );
}

export default function PeoplePage() {
  const forms = wordForms();
  const { refreshSession } = useAuth();
  const people = useFellows();
  const accounts = useAccounts();
  const settings = useSettings();
  const [tab, setTab] = useState('active');
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState(null);
  const [loggingIn, setLoggingIn] = useState(null);
  const [deleting, setDeleting] = useState(null);
  const [deactivating, setDeactivating] = useState(null);

  const accountFor = (person) => (accounts.data ?? []).find((row) => row.fellow_id === person.id);

  const leave = useUpdateFellow({
    onSuccess: (_data, variables) => {
      refreshSession();
      leavingReminders((accounts.data ?? []).find((row) => row.fellow_id === variables.id));
      setDeactivating(null);
    },
  });
  const reactivate = useUpdateFellow({
    onSuccess: (_data, variables) => {
      refreshSession();
      const account = (accounts.data ?? []).find((row) => row.fellow_id === variables.id);
      if (account) toast.success('Their own login is still off. Use the key button to switch it on.');
      setDeactivating(null);
    },
  });

  return (
    <QueryState query={people}>
      {(rows) => {
        const active = rows.filter((p) => p.active);
        const inactive = rows.filter((p) => !p.active);
        const shown = tab === 'active' ? active : inactive;
        const finishing = active.filter((p) => p.finishing);
        const trainees = active.filter((p) => p.role === 'fellow');
        const sharedOn = (settings.data ?? []).some(
          (s) => s.key === 'shared_fellow_login' && s.value === 'true',
        );
        const allHaveLogins =
          trainees.length > 0 && trainees.every((t) => accountFor(t)?.status === 'ready');

        const columns = [
          { key: 'name', header: 'Name', render: (p) => <span className="font-medium">{p.name}</span> },
          {
            key: 'role',
            header: 'Role',
            hideOnPhone: true,
            render: (p) => {
              const role = labelFor(personRoles(), p.role);
              return <Badge tone={role.tone}>{role.label}</Badge>;
            },
          },
          {
            key: 'training_year',
            header: 'Level',
            align: 'right',
            render: (p) =>
              p.finishing ? (
                <Badge tone="warning">Finishing</Badge>
              ) : (
                (p.training_year ?? '–')
              ),
          },
          {
            key: 'login',
            header: 'Own login',
            hideOnPhone: true,
            render: (p) => {
              const account = accountFor(p);
              if (!account) return <span className="text-xs text-muted">None</span>;
              const status = LOGIN_STATUS[account.status];
              return (
                <span className="inline-flex flex-wrap gap-1">
                  <Badge tone={status.tone}>{status.label}</Badge>
                  {account.role === 'chief' && <Badge tone="accent">Chief</Badge>}
                </span>
              );
            },
          },
          {
            key: 'actions',
            header: <span className="sr-only">Actions</span>,
            align: 'right',
            render: (p) => (
              <span className="whitespace-nowrap">
                <IconButton icon={Pencil} label={`Edit ${p.name}`} onClick={() => setEditing(p)} />
                <IconButton
                  icon={KeyRound}
                  label={`Own login for ${p.name}`}
                  onClick={() => setLoggingIn(p)}
                />
                {p.active ? (
                  <IconButton
                    icon={UserRoundX}
                    label={`Make ${p.name} inactive`}
                    onClick={() => setDeactivating(p)}
                  />
                ) : (
                  <IconButton
                    icon={UserRoundCheck}
                    label={`Make ${p.name} active again`}
                    onClick={() => reactivate.mutate({ id: p.id, active: true })}
                  />
                )}
                <IconButton
                  icon={Trash2}
                  label={`Delete ${p.name}`}
                  danger
                  onClick={() => setDeleting(p)}
                />
              </span>
            ),
          },
        ];

        return (
          <>
            <PageHeader
              title="People"
              description={`${forms.Many}, attendings and others in the program`}
              actions={
                <Button variant="primary" icon={UserPlus} onClick={() => setAdding(true)}>
                  Add people
                </Button>
              }
            />

            {finishing.length > 0 && (
              <div className="mb-4 rounded-lg border border-line bg-accent-soft px-4 py-3 text-sm">
                Past the program&apos;s last level: {finishing.map((p) => p.name).join(', ')}. Open each person to
                decide — they have left, or they stay at a level. Nothing is removed automatically.
              </div>
            )}

            {sharedOn && allHaveLogins && (
              <div className="mb-4 rounded-lg border border-line bg-accent-soft px-4 py-3 text-sm">
                Every active {forms.one} has an own login. You can switch the shared {forms.one} password off in{' '}
                <Link to="/settings" className="font-medium text-accent hover:underline">
                  Settings
                </Link>
                .
              </div>
            )}

            <Card flush>
              <Tabs
                label="Filter people"
                value={tab}
                onChange={setTab}
                items={[
                  { value: 'active', label: 'Active', count: active.length },
                  { value: 'inactive', label: 'Inactive', count: inactive.length },
                ]}
              />
              {shown.length ? (
                <Table caption="People" columns={columns} rows={shown} />
              ) : (
                <EmptyState icon={Users} title={tab === 'active' ? 'No people yet' : 'Nobody is inactive'}>
                  {tab === 'active' && `Add the ${forms.many} first: call, requests and conferences all use this list.`}
                </EmptyState>
              )}
            </Card>

            {adding && <AddPeopleModal onClose={() => setAdding(false)} />}
            {editing && (
              <EditPersonModal person={editing} account={accountFor(editing)} onClose={() => setEditing(null)} />
            )}
            {loggingIn && <LoginModal person={loggingIn} onClose={() => setLoggingIn(null)} />}
            {deleting && (
              <DeletePersonModal person={deleting} account={accountFor(deleting)} onClose={() => setDeleting(null)} />
            )}
            {deactivating && deactivating.active && (
              <ConfirmModal
                title={`Make ${deactivating.name} inactive?`}
                confirmLabel="Make inactive"
                loading={leave.isPending}
                onConfirm={() => leave.mutate({ id: deactivating.id, active: false })}
                onClose={() => setDeactivating(null)}
              >
                They keep their history but take no call and present nothing, and their own login and its sessions end
                at once.
              </ConfirmModal>
            )}
          </>
        );
      }}
    </QueryState>
  );
}