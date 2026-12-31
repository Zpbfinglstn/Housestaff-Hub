import { useLocation } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';
import SignedOutLayout from '../components/shell/SignedOutLayout';
import { Button, Loading } from '../components/ui';
import JoinPage from './JoinPage';
import LoginPage from './LoginPage';
import SetupPage from './SetupPage';

/** Before sign-in: first-run setup on a new install, the invite screen on /join, the login form afterwards. */
export default function SignedOut() {
  const { pathname } = useLocation();
  const status = useQuery({
    queryKey: ['setup-status'],
    queryFn: api.auth.setupStatus,
    meta: { inlineError: true },
  });

  if (status.isPending) return <Loading />;
  // A new install has no codes to accept yet; setup comes first.
  if (!status.data?.needed && pathname === '/join') return <JoinPage />;
  if (!status.data?.needed) return <LoginPage />;
  if (status.data.open) return <SetupPage />;
  return (
    <SignedOutLayout subtitle="Setup is not finished">
      <div className="space-y-4 rounded-lg border border-line bg-surface p-5 text-sm">
        <p>
          For safety, a new install can only be set up during the first hour after it starts.
          Restart the app, then press the button.
        </p>
        <Button variant="primary" onClick={() => status.refetch()} className="w-full">
          Try again
        </Button>
      </div>
    </SignedOutLayout>
  );
}
