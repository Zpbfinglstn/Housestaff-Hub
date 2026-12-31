import { TriangleAlert } from 'lucide-react';
import { useCancelDocument, useReleaseDocument } from '../../api/hooks';
import { formatTimestamp } from '../../lib/dates';
import { uploaderName } from '../../lib/words';
import { Button } from '../ui';

/**
 * The warning about one flagged file, and the chief's decision. What was found
 * is never shown, only its kind. The server leaves the name out when the name is
 * the problem; `fallback` then says which file it is ("file 2 (.docx)"). `place`,
 * the folder, is for a list where somebody else may have uploaded the file.
 */
export default function HeldQuestion({ held, fallback, place, onDecided = () => {} }) {
  const release = useReleaseDocument({ onSuccess: (file) => onDecided('released', file) });
  const cancel = useCancelDocument({ onSuccess: () => onDecided('cancelled') });
  const busy = release.isPending || cancel.isPending;

  return (
    <div role="alert" className="rounded-md bg-amber-100 p-3 text-sm text-amber-950 dark:bg-amber-500/10 dark:text-amber-200">
      <div className="flex items-start gap-2">
        <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <div className="min-w-0 flex-1 space-y-1">
          <p className="font-medium [overflow-wrap:anywhere]">
            Protected information has been detected in {held.name ? 'file ' : 'the name of '}
            {held.name ?? fallback}, are you sure you wish to continue?
          </p>
          {place && (
            <p className="text-xs [overflow-wrap:anywhere]">
              Uploaded by <strong className="font-semibold">{uploaderName(held.uploader)}</strong> to {place},{' '}
              {formatTimestamp(held.created_at)}.
            </p>
          )}
          <p className="text-xs">
            Found: {held.check.found.join(', ')}. For safety the text itself is not shown here
            {held.uploader.role === 'chief'
              ? '; look at your own copy.'
              : ', and the file cannot be opened. If you do not know what is in it, ask whoever uploaded it, or cancel: a corrected copy can be uploaded again.'}
            {held.check.notes.length > 0 && ` Also: ${held.check.notes.join('; ')}.`}
          </p>
          <p className="text-xs">
            Only chiefs can see this. Cancel deletes the file from the server, and without a decision the app does so on{' '}
            {formatTimestamp(held.expires_at)}.
          </p>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap justify-end gap-2">
        <Button size="sm" disabled={busy} loading={cancel.isPending} onClick={() => cancel.mutate(held.id)}>
          Cancel
        </Button>
        <Button
          size="sm"
          variant="danger"
          disabled={busy}
          loading={release.isPending}
          onClick={() => release.mutate(held.id)}
        >
          Upload anyway
        </Button>
      </div>
    </div>
  );
}
