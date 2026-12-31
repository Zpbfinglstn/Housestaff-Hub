import { useState } from 'react';
import { FlaskRound, LogOut } from 'lucide-react';
import { api, reloadApp } from '../../api/client';
import { useAuth } from '../../contexts/AuthContext';
import { Button, ConfirmModal, toast } from '../ui';

/** Runs `change` (enter or exit), then loads the app afresh with the other data. */
function useDemoSwitch(change) {
  const [busy, setBusy] = useState(false);
  const start = async () => {
    setBusy(true);
    try {
      await change();
      reloadApp();
    } catch (error) {
      toast.error(error.message);
      setBusy(false);
    }
  };
  return [busy, start];
}

/** At the bottom of the sidebar. The server says whether to offer it: chiefs only, unless switched off. */
export function DemoButton() {
  const { demoAvailable } = useAuth();
  const [asking, setAsking] = useState(false);
  const [busy, enter] = useDemoSwitch(api.demo.enter);
  if (!demoAvailable) return null;
  return (
    <>
      <Button size="sm" icon={FlaskRound} className="w-full" onClick={() => setAsking(true)}>
        Demo Mode
      </Button>
      {asking && (
        <ConfirmModal
          title="Open the demo?"
          confirmLabel="Open the demo"
          danger={false}
          loading={busy}
          onConfirm={enter}
          onClose={() => setAsking(false)}
        >
          The app fills with made-up people, schedules and files, so you can try everything. Your real data is not shown
          or changed, and everybody else keeps seeing the real app. The demo starts afresh each time.
        </ConfirmModal>
      )}
    </>
  );
}

/** On every page while this browser is in the demo. */
export function DemoBanner() {
  const { isDemo } = useAuth();
  const [busy, leave] = useDemoSwitch(api.demo.exit);
  if (!isDemo) return null;
  return (
    <div
      role="region"
      aria-label="Demo Mode"
      className="sticky top-14 z-20 flex shrink-0 items-center gap-3 border-b border-amber-300 bg-amber-100 px-4 py-2 text-sm text-amber-950 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100 sm:px-6 lg:top-0 lg:px-8"
    >
      <p className="min-w-0 flex-1">
        <strong className="font-semibold">Demo Mode.</strong> Everything here is made up. Nothing you do changes your real
        data.
      </p>
      <Button size="sm" icon={LogOut} loading={busy} onClick={leave}>
        Exit demo
      </Button>
    </div>
  );
}

/** Above settings that belong to the real app; the server refuses to change them in the demo. */
export function NotInDemo() {
  const { isDemo } = useAuth();
  if (!isDemo) return null;
  return (
    <p className="mb-4 rounded-md bg-amber-100 px-3 py-2 text-sm text-amber-950 dark:bg-amber-500/10 dark:text-amber-200">
      You can look at this in the demo, but not change it: it belongs to the real app.
    </p>
  );
}
