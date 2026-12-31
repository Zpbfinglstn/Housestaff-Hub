import { useState } from 'react';
import { useAuth } from '../contexts/AuthContext';
import { Button, Input, Modal, toast } from './ui';

/**
 * Changing one's own password (own logins only; the server refuses behind a
 * shared one). The answer is a fresh session: other devices are signed out.
 */
export default function ChangePasswordModal({ onClose }) {
  const { changeOwnPassword } = useAuth();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [repeat, setRepeat] = useState('');
  const [error, setError] = useState('');
  const [currentError, setCurrentError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    setError('');
    setCurrentError('');
    if (next !== repeat) {
      setError('The two new passwords do not match.');
      return;
    }
    setBusy(true);
    try {
      await changeOwnPassword({ current_password: current, new_password: next });
      toast.success('Password changed. Your other devices are signed out.');
      onClose();
    } catch (err) {
      // 403: the current password was wrong — not a sign-out, just try again.
      if (err.status === 403) setCurrentError(err.message);
      else setError(err.message);
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Change your password"
      description="Your other devices are signed out."
      onClose={onClose}
      onSubmit={submit}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={busy} disabled={!current || !next}>
            Change password
          </Button>
        </>
      }
    >
      <Input
        label="Current password"
        name="current"
        type="password"
        value={current}
        onChange={(e) => setCurrent(e.target.value)}
        autoComplete="current-password"
        error={currentError}
        required
      />
      <Input
        label="New password"
        name="next"
        type="password"
        value={next}
        onChange={(e) => setNext(e.target.value)}
        hint="At least 12 characters, for example four random words."
        autoComplete="new-password"
        error={error}
        required
      />
      <Input
        label="New password again"
        name="repeat"
        type="password"
        value={repeat}
        onChange={(e) => setRepeat(e.target.value)}
        autoComplete="new-password"
        required
      />
    </Modal>
  );
}