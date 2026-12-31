import { useState } from 'react';
import { Link } from 'react-router-dom';
import { LoaderCircle, RefreshCw, Sparkles, Trash2 } from 'lucide-react';
import { useArticleSummaries, useDeleteSummary, useWriteSummary } from '../../api/hooks';
import { useAuth } from '../../contexts/AuthContext';
import { Badge, Button, ConfirmModal, IconButton } from '../ui';
import { formatTimestamp } from '../../lib/dates';

const KINDS = [
  { kind: 'abstract', action: 'Summarize abstract', title: 'Summary of the abstract' },
  { kind: 'article', action: 'Summarize article', title: 'Summary of the article' },
];

/** One stored summary. The text is only ever shown as text, never as markup. */
function Summary({ articleId, kind, title, state, canWrite, onWrite, writing }) {
  const { isChief } = useAuth();
  const [deleting, setDeleting] = useState(false);
  const remove = useDeleteSummary({ onSuccess: () => setDeleting(false) });
  const { summary, running } = state;
  const remarks = [
    summary.outdated && (kind === 'abstract' ? 'The title or abstract changed since.' : 'The PDF changed since.'),
    summary.input_cut && 'Only the beginning was read, because the text is long.',
    summary.output_cut && 'It stops early, because it reached the length limit.',
  ].filter(Boolean);
  return (
    <div className="rounded-md border border-line bg-canvas p-3">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-sm font-medium">{title}</h3>
          <Badge tone="warning" className="mt-1 !whitespace-normal">
            AI generated — check against the article
          </Badge>
        </div>
        <div className="flex shrink-0">
          {canWrite && (
            <IconButton icon={RefreshCw} label={`Write the ${title.toLowerCase()} again`} disabled={running || writing} onClick={onWrite} />
          )}
          {isChief && <IconButton icon={Trash2} label={`Delete the ${title.toLowerCase()}`} danger onClick={() => setDeleting(true)} />}
        </div>
      </div>
      <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed">{summary.text}</p>
      <p className="mt-2 text-xs text-muted">
        {remarks.length > 0 && <span className="font-medium text-ink">{remarks.join(' ')} </span>}
        Written by {summary.model} ({summary.provider}), {formatTimestamp(summary.created_at)}.
      </p>
      {deleting && (
        <ConfirmModal
          title="Delete this summary?"
          loading={remove.isPending}
          onConfirm={() => remove.mutate({ articleId, kind })}
          onClose={() => setDeleting(false)}
        >
          The article stays. A new summary can be written at any time.
        </ConfirmModal>
      )}
    </div>
  );
}

/** AI summaries on the article page. Absent while AI Assist is off and there are none. */
export function ArticleSummaries({ articleId }) {
  const { isChief } = useAuth();
  const query = useArticleSummaries(articleId);
  const write = useWriteSummary();
  const state = query.data;
  if (!state) return null;

  const stored = KINDS.filter(({ kind }) => state[kind].summary);
  if (!state.on && !stored.length) {
    return isChief ? (
      <p className="text-sm text-muted">
        Short AI summaries can be shown here.{' '}
        <Link to="/settings?tab=ai" className="font-medium text-accent hover:underline">
          Set up AI Assist
        </Link>
      </p>
    ) : null;
  }

  const start = (kind) => write.mutate({ articleId, kind });
  const starting = (kind) => write.isPending && write.variables.kind === kind;
  const missing = state.may_generate ? KINDS.filter(({ kind }) => !state[kind].summary) : [];
  const possible = missing.filter(({ kind }) => !state[kind].unavailable);
  if (!stored.length && !missing.length) return null;

  return (
    <section className="border-t border-line pt-5">
      <h2 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
        <Sparkles className="h-3.5 w-3.5" aria-hidden="true" /> AI summary
      </h2>
      <div className="mt-2.5 space-y-3">
        {stored.map(({ kind, title }) => (
          <Summary
            key={kind}
            {...{ articleId, kind, title }}
            state={state[kind]}
            canWrite={state.may_generate && !state[kind].unavailable}
            writing={starting(kind)}
            onWrite={() => start(kind)}
          />
        ))}
        {possible.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {possible.map(({ kind, action }) => (
              <Button
                key={kind}
                icon={Sparkles}
                loading={state[kind].running || starting(kind)}
                onClick={() => start(kind)}
              >
                {action}
              </Button>
            ))}
          </div>
        )}
        <div role="status" className="space-y-1 text-sm empty:hidden">
          {KINDS.filter(({ kind }) => state[kind].running).map(({ kind, title }) => (
            <p key={kind} className="flex items-center gap-2 text-muted">
              <LoaderCircle className="h-4 w-4 shrink-0 animate-spin" aria-hidden="true" />
              Writing the {title.toLowerCase()}. You can leave this page; it is saved when it is done.
            </p>
          ))}
          {KINDS.filter(({ kind }) => state[kind].error).map(({ kind, title }) => (
            <p key={kind} className="text-red-700 dark:text-red-400">
              The {title.toLowerCase()} could not be written. {state[kind].error}.
            </p>
          ))}
        </div>
        {missing.some(({ kind }) => kind === 'article' && state.article.unavailable) && (
          <p className="text-xs text-muted">Whole article: {state.article.unavailable.replace(/^This/, 'this')}.</p>
        )}
        {missing.length > 0 && (
          <p className="text-xs text-muted">The title and the text to summarize are sent to {state.sent_to}.</p>
        )}
      </div>
    </section>
  );
}
