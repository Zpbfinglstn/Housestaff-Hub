import { useRef, useState } from 'react';
import { Check, Copy, Info } from 'lucide-react';
import { Button, ConfirmModal, Modal } from '../ui';
import { copyText } from '../../lib/clipboard';

const joinLink = (code) => `${window.location.origin}/join#${code}`;

function CodeRow({ invite, copied, onCopied }) {
  const { account, code } = invite;
  const link = joinLink(code);
  const inputRef = useRef(null);
  const [hint, setHint] = useState('');

  const copy = async () => {
    if (await copyText(link)) {
      setHint('');
      onCopied(account.id);
      return;
    }
    inputRef.current?.focus();
    inputRef.current?.select();
    setHint('Your browser does not allow copying. The link is selected: press Ctrl+C.');
  };

  return (
    <li className="rounded-md border border-line bg-raised/40 p-3">
      <p className="text-sm font-medium">{account.name}</p>
      <p className="mt-0.5 select-all font-mono text-sm text-accent">{code}</p>
      <div className="mt-2 flex items-center gap-2">
        <input
          ref={inputRef}
          readOnly
          value={link}
          aria-label={`Invite link for ${account.name}`}
          onFocus={(e) => e.target.select()}
          className="h-8 min-w-0 flex-1 rounded-md border border-line bg-surface px-2 text-xs text-ink touch:h-10"
        />
        <Button size="sm" icon={copied ? Check : Copy} onClick={copy}>
          {copied ? 'Copied' : 'Copy link'}
        </Button>
      </div>
      {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
    </li>
  );
}

/**
 * One-time invite codes, shown once and nowhere else (api-people.md): the codes
 * are in the create/reset answer only, work for 7 days, and must be copied
 * before the window closes. Every way of closing asks until all links are copied.
 */
export function InviteCodesModal({ invites, onClose }) {
  const [copiedIds, setCopiedIds] = useState(() => new Set());
  const [confirmClose, setConfirmClose] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const allCopied = invites.every((invite) => copiedIds.has(invite.account.id));

  const markCopied = (id) => setCopiedIds((previous) => new Set(previous).add(id));

  const requestClose = () => (allCopied ? onClose() : setConfirmClose(true));

  const copyAll = async () => {
    // With the names: a bare list of links does not say who gets which.
    const lines = invites.map((invite) => `${invite.account.name}: ${joinLink(invite.code)}`);
    const done = await copyText(lines.join('\n'));
    setCopyFailed(!done);
    if (done) invites.forEach((invite) => markCopied(invite.account.id));
  };

  return (
    <>
      <Modal
        title={invites.length === 1 ? 'Invite code' : 'Invite codes'}
        description="Shown only once. Copy before you close."
        onClose={requestClose}
        footer={
          <>
            {invites.length > 1 && (
              <Button icon={allCopied ? Check : Copy} className="mr-auto" onClick={copyAll}>
                {allCopied ? 'All copied' : 'Copy all links'}
              </Button>
            )}
            <Button variant="primary" onClick={requestClose}>
              Done
            </Button>
          </>
        }
      >
        <p className="flex items-start gap-2 text-sm text-muted">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            Send each person their own link. It opens a page where they choose a password. A link works once, for 7
            days. If one gets lost, make a new code.
          </span>
        </p>
        {copyFailed && (
          <p role="alert" className="text-sm text-red-700 dark:text-red-400">
            Your browser does not allow copying. Select the links below and press Ctrl+C.
          </p>
        )}
        <ul className="space-y-3">
          {invites.map((invite) => (
            <CodeRow
              key={invite.account.id}
              invite={invite}
              copied={copiedIds.has(invite.account.id)}
              onCopied={markCopied}
            />
          ))}
        </ul>
      </Modal>
      {confirmClose && (
        <ConfirmModal
          title={invites.length === 1 ? 'Close without copying the link?' : 'You have not copied every link'}
          confirmLabel="Close anyway"
          danger={false}
          onConfirm={onClose}
          onClose={() => setConfirmClose(false)}
        >
          The codes are gone once this window closes. You can always make a new code for a person later.
        </ConfirmModal>
      )}
    </>
  );
}
