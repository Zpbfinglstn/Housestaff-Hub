import { useState } from 'react';
import { KeyRound, PowerOff, RotateCcw, Trash2, UserRoundCheck } from 'lucide-react';
import {
  useAccounts,
  useCreateAccounts,
  useDeleteAccount,
  useResetAccount,
  useUpdateAccount,
} from '../../api/hooks';
import { useAuth } from '../../contexts/AuthContext';
import { Badge, Button, ConfirmModal, Modal, QueryState } from '../ui';
import { formatTimestamp } from '../../lib/dates';
import { InviteCodesModal } from './InviteCodes';
import { LoginRoleSelect } from './LoginRole';
import { leavingReminders } from './reminders';

const STATUS = {
  ready: { tone: 'success', label: 'Ready' },
  invited: { tone: 'info', label: 'Invited' },
  needs_code: { tone: 'warning', label: 'Code expired' },
  off: { tone: 'neutral', label: 'Off' },
};

/** Nobody has a login here yet: choose what it may do, then hand over the code. */
function NewLogin({ person, create }) {
  const [role, setRole] = useState('fellow');
  if (!person.active) {
    return (
      <p className="text-sm text-muted">
        {person.name} is inactive. Make them active again first, then you can give them a login.
      </p>
    );
  }
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">
        {person.name} signs in with the shared password for now. With an own login they choose their own password, and
        the change log shows their name.
      </p>
      <LoginRoleSelect value={role} onChange={(e) => setRole(e.target.value)} />
      <Button
        variant="primary"
        icon={KeyRound}
        loading={create.isPending}
        onClick={() => create.mutate({ fellow_ids: [person.id], role })}
      >
        Create invite
      </Button>
    </div>
  );
}

/**
 * One person's own login (api-people.md, the logins screen). The codes are in
 * the create/reset answer only and are shown once via InviteCodesModal. A reset
 * stops the old password, code and sessions at once, so it asks first; removing
 * a login reminds the chief about the shared passwords.
 */
export function LoginModal({ person, onClose }) {
  const { personId } = useAuth();
  const accounts = useAccounts();
  const account = (accounts.data ?? []).find((row) => row.fellow_id === person.id);
  const [codes, setCodes] = useState(null);
  const [confirming, setConfirming] = useState(null); // reset | off | remove | role
  const close = () => setConfirming(null);

  const create = useCreateAccounts({ onSuccess: (data) => setCodes(data.invites) });
  const reset = useResetAccount({ onSuccess: (data) => setCodes([data]) });
  const update = useUpdateAccount();
  const remove = useDeleteAccount({
    onSuccess: () => {
      leavingReminders(account);
      onClose();
    },
  });

  const isSelf = Boolean(account) && account.fellow_id === personId;
  const selfNote = isSelf ? ' This is your own login, so you are signed out at once.' : '';
  const status = account ? STATUS[account.status] : null;
  const otherRole = account?.role === 'chief' ? 'fellow' : 'chief';
  const run = (action) => () => {
    close();
    action();
  };

  return (
    <Modal title={`Own login: ${person.name}`} onClose={onClose} footer={<Button onClick={onClose}>Close</Button>}>
      <QueryState query={accounts}>
        {() =>
          !account ? (
            <NewLogin person={person} create={create} />
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={status.tone}>{status.label}</Badge>
                {account.status === 'invited' && account.code_expires_at && (
                  <span className="text-xs text-muted">
                    Code valid until {formatTimestamp(account.code_expires_at)}
                  </span>
                )}
                {isSelf && <Badge tone="warning">You</Badge>}
              </div>

              <LoginRoleSelect
                value={account.role}
                disabled={update.isPending}
                hint="Changing this signs the person out. Their password stays the same."
                onChange={() => setConfirming('role')}
              />

              <div className="flex flex-wrap gap-2">
                {/* A new code for oneself would sign out the only window that shows it. */}
                {account.status !== 'off' && !isSelf && (
                  <Button icon={RotateCcw} loading={reset.isPending} onClick={() => setConfirming('reset')}>
                    New code
                  </Button>
                )}
                {account.status === 'off' && person.active && (
                  <Button
                    icon={UserRoundCheck}
                    loading={update.isPending}
                    onClick={() => update.mutate({ id: account.id, active: true })}
                  >
                    Switch on
                  </Button>
                )}
                {(account.status === 'ready' || account.status === 'invited') && (
                  <Button icon={PowerOff} loading={update.isPending} onClick={() => setConfirming('off')}>
                    Switch off
                  </Button>
                )}
                <Button variant="danger" icon={Trash2} onClick={() => setConfirming('remove')}>
                  Remove login
                </Button>
              </div>
              <p className="text-xs text-muted">
                {isSelf
                  ? 'To change your own password, use the key button at the bottom of the menu.'
                  : 'Forgotten password: make a new code. Switching off signs the person out; the old password works again when you switch on. Removing the login does not remove the person.'}
              </p>
            </div>
          )
        }
      </QueryState>

      {codes && <InviteCodesModal invites={codes} onClose={() => setCodes(null)} />}

      {confirming === 'reset' && (
        <ConfirmModal
          title={`New code for ${person.name}?`}
          confirmLabel="Make new code"
          danger={false}
          onConfirm={run(() => reset.mutate(account.id))}
          onClose={close}
        >
          The old password, the old code and all their sessions stop working at once.
        </ConfirmModal>
      )}

      {confirming === 'role' && (
        <ConfirmModal
          title={otherRole === 'chief' ? `Give ${person.name} chief rights?` : `Take chief rights from ${person.name}?`}
          confirmLabel={otherRole === 'chief' ? 'Give chief rights' : 'Take chief rights'}
          danger={otherRole !== 'chief'}
          onConfirm={run(() => update.mutate({ id: account.id, role: otherRole }))}
          onClose={close}
        >
          {otherRole === 'chief'
            ? 'They can then change everything: call, people, logins and settings.'
            : 'They keep their login, but can only see things and act for themselves.'}{' '}
          They have to sign in again.{selfNote}
        </ConfirmModal>
      )}

      {confirming === 'off' && (
        <ConfirmModal
          title={isSelf ? 'Switch off your own login?' : `Switch off the login of ${person.name}?`}
          confirmLabel="Switch off"
          onConfirm={run(() => update.mutate({ id: account.id, active: false }))}
          onClose={close}
        >
          They are signed out and cannot sign in with it until you switch it on again.{selfNote}
        </ConfirmModal>
      )}

      {confirming === 'remove' && (
        <ConfirmModal
          title={`Remove the login of ${person.name}?`}
          confirmLabel="Remove login"
          onConfirm={run(() => remove.mutate(account.id))}
          onClose={close}
        >
          This removes the login, not the person.{selfNote}
        </ConfirmModal>
      )}
    </Modal>
  );
}
