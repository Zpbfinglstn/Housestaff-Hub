import { HardDrive } from 'lucide-react';
import { useStorage, useUpdateStorage } from '../../api/hooks';
import { formatSize } from '../../lib/files';
import { useForm } from '../../lib/useForm';
import { Button, Card, Input, QueryState } from '../ui';

const MB = 1024 * 1024;

/** Upload limits for the Documents page and the library's PDFs, and what is in use. */
export function StorageCard() {
  const storage = useStorage();
  return (
    <Card title="Storage for uploads" icon={HardDrive}>
      <QueryState query={storage}>
        {(data) => (
          <div className="space-y-5">
            <Usage data={data} />
            {/* The key brings the saved values into the form. */}
            <LimitsForm key={`${data.max_file_mb}/${data.max_total_mb}`} data={data} />
          </div>
        )}
      </QueryState>
    </Card>
  );
}

function Usage({ data }) {
  const used = data.library_bytes + data.documents_bytes;
  const total = data.max_total_mb * MB;
  const share = Math.min(100, Math.round((used / total) * 100));
  return (
    <div>
      <p className="text-sm">
        <span className="font-medium">
          {formatSize(used)} of {formatSize(total)} in use
        </span>{' '}
        <span className="text-muted">({share}%)</span>
      </p>
      <div className="mt-2 h-2 overflow-hidden rounded-full bg-raised" aria-hidden="true">
        <div className={`h-full rounded-full ${share >= 90 ? 'bg-red-700' : 'bg-primary-600'}`} style={{ width: `${share}%` }} />
      </div>
      <p className="mt-2 text-xs text-muted">
        Documents {formatSize(data.documents_bytes)}, article PDFs {formatSize(data.library_bytes)}. The server&rsquo;s
        disk has room for another {formatSize(data.disk_free_bytes)}.
      </p>
    </div>
  );
}

function LimitsForm({ data }) {
  const form = useForm({ max_file_mb: String(data.max_file_mb), max_total_mb: String(data.max_total_mb) });
  const save = useUpdateStorage({ onError: () => {} }); // the reason is shown in the form
  const { max_file_mb, max_total_mb } = form.values;
  const changed = max_file_mb !== String(data.max_file_mb) || max_total_mb !== String(data.max_total_mb);
  const [file, total] = [Number(max_file_mb), Number(max_total_mb)];
  const free = (data.disk_free_bytes + data.library_bytes + data.documents_bytes) / MB;
  const fields = save.error?.fields ?? {};
  const number = { type: 'number', inputMode: 'numeric', min: 1, step: 1, required: true };

  return (
    <form
      className="max-w-xl space-y-4 border-t border-line pt-5"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate({ max_file_mb: file, max_total_mb: total });
      }}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Input
          label="Largest file (MB)"
          hint={`For one upload. At most ${data.file_ceiling_mb.toLocaleString('en-US')}.`}
          max={data.file_ceiling_mb}
          error={fields.max_file_mb}
          {...number}
          {...form.field('max_file_mb')}
        />
        <Input
          label="Total storage for uploads (MB)"
          hint={max_total_mb && total > 0 ? `That is ${formatSize(total * MB)}. Backups hold a copy of it.` : undefined}
          max={data.total_ceiling_mb}
          error={fields.max_total_mb}
          {...number}
          {...form.field('max_total_mb')}
        />
      </div>
      {file > total && (
        <p className="text-xs text-red-700 dark:text-red-400">The largest file cannot be larger than the total storage.</p>
      )}
      {total > free && total >= file && (
        <p className="text-xs text-muted">
          The disk is smaller than that. Uploads stop before it is full, whatever is set here.
        </p>
      )}
      {save.isError && !fields.max_file_mb && !fields.max_total_mb && (
        <p role="alert" className="text-xs text-red-700 dark:text-red-400">
          {save.error.message}
        </p>
      )}
      <Button type="submit" variant="primary" disabled={!changed || file > total} loading={save.isPending}>
        Save limits
      </Button>
      <div className="space-y-2 text-xs text-muted">
        <p>Both apply at once, to the Documents page and to PDFs in the Library. Lower limits delete nothing.</p>
        <p>
          If your site is behind a proxy, it may have a limit of its own, which cannot be changed here. Cloudflare, for
          example, refuses uploads above 100 MB on its Free and Pro plans.
        </p>
      </div>
    </form>
  );
}
