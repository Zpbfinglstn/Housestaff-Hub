import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Ticket } from 'lucide-react';
import { api } from '../api/client';
import SignedOutLayout from '../components/shell/SignedOutLayout';
import { Button, Input } from '../components/ui';
import { useAuth } from '../contexts/AuthContext';
import { formatTimestamp } from '../lib/dates';
import { wordForms } from '../lib/words';

/**
 * Accepting a one-time invite code (/join). The code lives behind the "#", so
 * it never reaches a server log: read it from the hash, then take it out of
 * the address bar. Without a hash, the code is typed in.
 */
export default function JoinPage() {
  const { acceptInvite, isAuthenticated, isChief, personName } = useAuth();
  const navigate = useNavigate();
  const signedInAs = personName ?? `the shared ${isChief ? 'chief' : wordForms().one} login`;
  const backLink = (
    <p className="text-center text-sm">
      <Link to="/" className="font-medium text-accent hover:underline">
        {isAuthenticated ? 'Cancel and go to Home' : 'Back to sign in'}
      </Link>
    </p>
  );
  const [code, setCode] = useState('');
  const [invite, setInvite] = useState(null); // what invite/check answered: { name, program_name, expires_at }
  const [password, setPassword] = useState('');
  const [repeat, setRepeat] = useState('');
  const [error, setError] = useState('');
  const [codeError, setCodeError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    document.title = 'Join · Housestaff Hub';
  }, []);

  // A code from the link is checked at once; the hash goes afterwards.
  useEffect(() => {
    const fromHash = window.location.hash.replace(/^#/, '').trim();
    if (!fromHash) return;
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
    setCode(fromHash);
    check(fromHash);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const check = async (value) => {
    setError('');
    setCodeError('');
    setBusy(true);
    try {
      setInvite(await api.auth.inviteCheck(value));
    } catch (err) {
      setInvite(null);
      setCodeError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError('');
    if (password !== repeat) {
      setError('The two passwords do not match.');
      return;
    }
    setBusy(true);
    try {
      await acceptInvite({ code, password }); // signs in and replaces whoever was here
      navigate('/', { replace: true });
    } catch (err) {
      // 422: the password rule; the code still works. 404: gone; back to the code.
      if (err.status === 404) {
        setInvite(null);
        setCodeError(err.message);
      } else {
        setError(err.message);
      }
      setBusy(false);
    }
  };

  return (
    <SignedOutLayout subtitle={invite ? invite.program_name : 'One-time code from your chief'}>
      {!invite ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (code.trim()) check(code.trim());
          }}
          className="space-y-4 rounded-lg border border-line bg-surface p-5"
        >
          <p className="text-sm text-muted">
            Enter the code your chief gave you. It works once, and only for a few days.
          </p>
          <Input
            label="Invite code"
            name="code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="RA5S-JQ9J-4Y1N-JD0Y"
            hint="Dashes, spaces and lower case are fine."
            error={codeError}
            autoFocus
          />
          <Button type="submit" variant="primary" icon={Ticket} loading={busy} disabled={!code.trim()} className="w-full">
            Check code
          </Button>
          {backLink}
        </form>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4 rounded-lg border border-line bg-surface p-5">
          <p className="text-sm">
            <strong className="font-semibold">Welcome, {invite.name}.</strong> You will sign in with this name.
            {invite.expires_at && (
              <span className="mt-0.5 block text-xs text-muted">
                The code works until {formatTimestamp(invite.expires_at)}.
              </span>
            )}
          </p>
          {isAuthenticated && (
            <p className="rounded-md border border-line bg-raised px-3 py-2 text-xs text-muted">
              This browser is signed in with {signedInAs}. Finishing here signs you in as {invite.name} instead.
            </p>
          )}
          <Input label="Your name" value={invite.name} readOnly autoComplete="username" />
          <Input
            label="New password"
            name="password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            hint="At least 12 characters, for example four random words. Not your name."
            autoComplete="new-password"
            error={error}
            autoFocus
          />
          <Input
            label="New password again"
            name="repeat"
            type="password"
            value={repeat}
            onChange={(e) => setRepeat(e.target.value)}
            autoComplete="new-password"
          />
          <Button type="submit" variant="primary" loading={busy} disabled={!password || !repeat} className="w-full">
            Choose password and sign in
          </Button>
          {backLink}
        </form>
      )}
    </SignedOutLayout>
  );
}