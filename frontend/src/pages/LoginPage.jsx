import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Eye, EyeOff } from 'lucide-react';
import { useAuthMethods } from '../api/hooks';
import SignedOutLayout from '../components/shell/SignedOutLayout';
import { Button, IconButton, Input, Loading } from '../components/ui';
import { useAuth } from '../contexts/AuthContext';
import { wordForms } from '../lib/words';

/** Shown at any URL while there is no session; signing in reveals the page behind it. */
export default function LoginPage() {
  const { login } = useAuth();
  const methods = useAuthMethods();
  // No own logins yet (or the answer did not load): the one password field of old.
  const ownLogins = methods.data?.own_logins ?? false;
  const sharedFellow = methods.data?.shared_fellow_login ?? true;
  // The word the program uses for its trainees, from the public methods endpoint.
  const forms = wordForms(methods.data?.trainee_word);
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [useShared, setUseShared] = useState(false);
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    document.title = 'Sign in · Housestaff Hub';
  }, []);

  const askingName = ownLogins && !useShared;

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError('');
    setLoading(true);
    // An empty name means the shared login, whatever the field showed.
    const usedName = askingName ? name.trim() : '';
    try {
      await login(usedName ? { name: usedName, password } : { password }); // unmounts this page
    } catch (err) {
      setError(
        err.status === 401
          ? usedName
            ? 'Name or password is not right. Forgot it? Ask your chief for a new code.'
            : 'That password is not correct.'
          : err.message,
      );
      setLoading(false);
    }
  };

  if (methods.isPending) {
    return (
      <SignedOutLayout subtitle="Call, conferences and projects">
        <Loading label="Loading sign-in options" />
      </SignedOutLayout>
    );
  }

  return (
    <SignedOutLayout subtitle="Call, conferences and projects">
      <form onSubmit={handleSubmit} className="space-y-4 rounded-lg border border-line bg-surface p-5">
        {askingName && (
          <Input
            label="Your name"
            name="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            hint={`First and last name. ${
              sharedFellow ? 'For the shared password, leave this empty.' : 'For the shared chief password, leave this empty.'
            }`}
            autoComplete="username"
            autoFocus
          />
        )}
        <div className="relative">
          <Input
            label="Password"
            name="password"
            type={visible ? 'text' : 'password'}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            hint={
              askingName
                ? 'The password you chose with your code.'
                : sharedFellow
                  ? `Use the ${forms.one} password or the chief password.`
                  : 'Use the chief password.'
            }
            error={error}
            autoComplete="current-password"
            autoFocus={!askingName}
          />
          <IconButton
            icon={visible ? EyeOff : Eye}
            label={visible ? 'Hide password' : 'Show password'}
            onClick={() => setVisible((v) => !v)}
            className="absolute right-0.5 top-[26px] touch:top-6"
          />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          {ownLogins ? (
            <button
              type="button"
              onClick={() => setUseShared((v) => !v)}
              className="font-medium text-accent hover:underline"
            >
              {useShared ? 'Use my own name and password' : sharedFellow ? 'Use the shared password' : 'Shared chief password'}
            </button>
          ) : (
            <span />
          )}
          <Link to="/join" className="font-medium text-accent hover:underline">
            I have a code
          </Link>
        </div>
        <Button type="submit" variant="primary" loading={loading} disabled={!password} className="w-full">
          Sign in
        </Button>
      </form>
    </SignedOutLayout>
  );
}