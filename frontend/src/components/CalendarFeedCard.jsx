/**
 * Calendar-feed control for the Settings page (chief only).
 * Contract: api-home.md — the token comes back exactly once, so the full
 * URL is shown right after creating it and never again.
 */
import { useState } from 'react';
import { CalendarDays, Copy, Plus, Trash2 } from 'lucide-react';
import { useCreateFeedToken, useFeedStatus, useRevokeFeedToken } from '../api/hooks';
import { Badge, Button, Card, ConfirmModal, IconButton, QueryState, toast } from './ui';
import { NotInDemo } from './shell/Demo';
import { copyText } from '../lib/clipboard';
import { formatTimestamp } from '../lib/dates';
import { wordForms } from '../lib/words';

export function CalendarFeedCard() {
  const forms = wordForms();
  const feed = useFeedStatus();
  const [issuedUrl, setIssuedUrl] = useState(null); // shown once, straight after creating
  const [confirming, setConfirming] = useState(false);
  const create = useCreateFeedToken({
    onSuccess: (data) => setIssuedUrl(window.location.origin + data.feed_url),
  });
  const revoke = useRevokeFeedToken({
    onSuccess: () => {
      setIssuedUrl(null);
      setConfirming(false);
    },
  });

  const copy = async () => {
    if (await copyText(issuedUrl)) toast.success('Link copied');
    else toast.error('Your browser does not allow copying. Select the link and press Ctrl+C.');
  };

  return (
    <Card title="Calendar feed" icon={CalendarDays} className="mt-4">
      <NotInDemo />
      <QueryState query={feed}>
        {({ exists, created_at }) => (
          <div className="space-y-3">
            <p className="text-sm text-muted">
              A public .ics link lets a calendar app show the call schedule without signing in.
              {' '}
              <strong className="font-semibold text-ink">
                Anyone with the link can read {forms.many}&rsquo; names and call dates.
              </strong>{' '}
              Treat it like a shared password.
            </p>

            {issuedUrl && (
              <div className="rounded-md border border-line bg-raised p-3">
                <p className="text-xs font-medium">
                  Copy it now — this is the only time the link is shown:
                </p>
                <div className="mt-1.5 flex items-center gap-2">
                  <code className="min-w-0 flex-1 break-all text-xs text-ink">{issuedUrl}</code>
                  <IconButton icon={Copy} label="Copy link" onClick={copy} />
                </div>
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2">
              {exists ? (
                <>
                  <Badge tone="success">Link exists</Badge>
                  {created_at && (
                    <span className="text-xs text-muted">
                      Created {formatTimestamp(created_at)}
                    </span>
                  )}
                </>
              ) : (
                <Badge tone="neutral">No link yet</Badge>
              )}
              <Button
                size="sm"
                icon={Plus}
                loading={create.isPending}
                onClick={() => create.mutate()}
              >
                {exists ? 'Replace with a new link' : 'Create link'}
              </Button>
              {exists && (
                <Button size="sm" variant="danger" icon={Trash2} onClick={() => setConfirming(true)}>
                  Revoke
                </Button>
              )}
            </div>
          </div>
        )}
      </QueryState>

      {confirming && (
        <ConfirmModal
          title="Revoke the calendar link?"
          confirmLabel="Revoke"
          loading={revoke.isPending}
          onConfirm={() => revoke.mutate()}
          onClose={() => setConfirming(false)}
        >
          The link stops working at once and anyone using it loses access. A new link must be
          created and shared again.
        </ConfirmModal>
      )}
    </Card>
  );
}
