import { useState } from 'react';
import { DatabaseBackup, Download } from 'lucide-react';
import { useBackupStatus, usePrepareBackup } from '../../api/hooks';
import { useAuth } from '../../contexts/AuthContext';
import { formatTimestamp } from '../../lib/dates';
import { formatSize } from '../../lib/files';
import { Button, Card, Input, QueryState } from '../ui';

const DAY = 24 * 60 * 60 * 1000;
const OLD_AFTER_DAYS = 30;

/** The browser fetches the file itself, so a large one goes straight to its disk. */
function fetchFile(url) {
  const link = document.createElement('a');
  link.href = url;
  link.download = '';
  document.body.append(link);
  link.click();
  link.remove();
}

/** "Download backup": one file with everything, of which nothing stays on the server. */
export function BackupDownloadCard() {
  const status = useBackupStatus();
  return (
    <Card title="Backup" icon={DatabaseBackup}>
      <QueryState query={status}>
        {(data) => (
          <div className="max-w-2xl space-y-4">
            <p className="text-sm">
              One file with everything in the app: people, schedules, requests, projects, articles with their PDFs, and
              documents. It goes to your computer; nothing is kept on the server.
            </p>
            <LastDownload at={data.last_downloaded_at} />
            <p className="text-sm">
              <strong className="font-semibold">Store it somewhere private.</strong> The file is not encrypted: whoever
              has it can read all the data. It also holds everybody&rsquo;s passwords in scrambled (hashed) form, so that
              everyone can sign in as before after a restore.
            </p>
            {data.unavailable ? (
              <p className="text-sm">No backup is possible here: {data.unavailable}.</p>
            ) : (
              <DownloadForm data={data} />
            )}
            <div className="space-y-2 border-t border-line pt-4 text-xs text-muted">
              <p>
                <strong className="font-semibold text-ink">What is left out:</strong> files that wait for your decision,
                the AI Assist key and the key for sign-ins.
              </p>
              <p>
                <strong className="font-semibold text-ink">To restore,</strong> whoever runs the server uses a command in a
                terminal with this file. It replaces everything, so there is no button for it. The steps are under
                &ldquo;Restore&rdquo; in docs/DEPLOY.md, which comes with the app.
              </p>
            </div>
          </div>
        )}
      </QueryState>
    </Card>
  );
}

function LastDownload({ at }) {
  const days = at ? Math.floor((Date.now() - new Date(`${at}Z`)) / DAY) : null;
  const remind = days === null || days >= OLD_AFTER_DAYS;
  return (
    <div className={`rounded-md px-3 py-2 text-sm ${remind ? 'bg-amber-100 text-amber-950 dark:bg-amber-500/10 dark:text-amber-200' : 'bg-raised'}`}>
      <p className="font-medium">
        Last downloaded: {at ? formatTimestamp(at, { dateStyle: 'medium', timeStyle: 'short' }) : 'never'}
      </p>
      <p className="mt-0.5 text-xs">
        {remind
          ? 'If the server’s disk fails, everything is lost unless there is a copy somewhere else. Download one now and then, and keep it on another device.'
          : 'Keep the file on another device than the server.'}
      </p>
    </div>
  );
}

function DownloadForm({ data }) {
  const { isDemo, personName } = useAuth();
  const [password, setPassword] = useState('');
  const [started, setStarted] = useState(false);
  const prepare = usePrepareBackup({
    onSuccess: ({ url }) => {
      setPassword('');
      setStarted(true);
      fetchFile(url);
    },
    onError: () => setStarted(false), // the reason is shown in the form
  });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        prepare.mutate({ password });
      }}
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <Input
          label={personName ? 'Your password' : 'Chief password'}
          type="password"
          autoComplete="current-password"
          required
          disabled={isDemo}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          hint="Asked again, because the file holds everything."
          error={prepare.error?.message}
          className="sm:w-72"
        />
        <Button
          type="submit"
          variant="primary"
          icon={Download}
          className="sm:mt-6"
          disabled={isDemo || !password || data.downloading}
          loading={prepare.isPending}
        >
          Download backup
        </Button>
      </div>
      <p className="mt-2 text-xs text-muted" role="status">
        {data.downloading
          ? 'A backup is being downloaded. Your browser shows how far it is.'
          : started
            ? 'If your browser reports that the download failed, try again.'
            : `Up to about ${formatSize(data.size_bytes)}.`}
      </p>
    </form>
  );
}
