import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, ExternalLink, Pencil, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../contexts/AuthContext';
import { Badge, Button, Card, ConfirmModal, QueryState } from './ui';
import { ArticleEditModal } from './library/ArticleEditModal';
import { ArticleSummaries } from './library/ArticleSummaries';
import { LabelChip, StatusBadge, dayOf } from './library/shared';

/** Article detail: stays at /articles/:id, restyled with the design system. */
export default function ArticleDetail() {
  const { id } = useParams();
  const { isChief } = useAuth();
  const navigate = useNavigate();
  const [confirming, setConfirming] = useState(false);
  const [editing, setEditing] = useState(false);

  const article = useQuery({
    queryKey: ['article', id],
    queryFn: () => api.articles.get(id),
    meta: { inlineError: true },
  });

  const remove = useMutation({
    mutationFn: () => api.articles.delete(id),
    meta: { success: 'Article deleted' },
    onSuccess: () => navigate('/library'),
  });

  return (
    <div className="animate-slide-up">
      <Link
        to="/library"
        className="mb-4 inline-flex items-center gap-1 text-sm font-medium text-muted transition-colors hover:text-accent"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to the library
      </Link>

      <QueryState query={article}>
        {(a) => (
          <Card bodyClassName="space-y-5">
            <div>
              <div className="flex items-start justify-between gap-3">
                <h1 className="min-w-0 text-xl font-semibold leading-tight sm:text-2xl">{a.title}</h1>
                <Button size="sm" icon={Pencil} onClick={() => setEditing(true)}>
                  Edit
                </Button>
              </div>
              {a.doi && (
                <a
                  href={`https://doi.org/${a.doi}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-1.5 inline-flex items-center gap-1 text-sm font-medium text-accent hover:underline"
                >
                  {a.doi} <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                </a>
              )}
              <div className="mt-3 flex flex-wrap gap-1.5">
                {a.is_recommended && <Badge tone="success">Recommended</Badge>}
                {a.is_required && <Badge tone="danger">Required</Badge>}
                <StatusBadge status={a.status} />
              </div>
              {a.labels?.length > 0 && (
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  {a.labels.map((label) => (
                    <LabelChip key={label.id} label={label} />
                  ))}
                </div>
              )}
            </div>

            {a.abstract && (
              <section className="border-t border-line pt-5">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">Abstract</h2>
                <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed">{a.abstract}</p>
              </section>
            )}

            <ArticleSummaries key={a.id} articleId={a.id} />

            {/* A link, because the content security policy forbids framing the PDF. */}
            {a.pdf_url && (
              <section className="border-t border-line pt-5">
                <a
                  href={a.pdf_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-sm font-medium text-accent hover:underline"
                >
                  Open the PDF in a new tab <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                </a>
              </section>
            )}

            {a.presentations?.length > 0 && (
              <section className="border-t border-line pt-5">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">Presentations</h2>
                <ul className="mt-2.5 space-y-2">
                  {a.presentations.map((p) => (
                    <li key={p.id} className="rounded-md border border-line bg-canvas p-3">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <span className="text-sm font-medium">{p.fellow_name}</span>
                        <span className="text-xs text-muted">{dayOf(p.date)}</span>
                      </div>
                      {p.notes && <p className="mt-1.5 text-sm leading-relaxed">{p.notes}</p>}
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {a.similar_articles?.length > 0 && (
              <section className="border-t border-line pt-5">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">Similar articles</h2>
                <ul className="mt-2.5 space-y-2">
                  {a.similar_articles.map((s) => (
                    <li
                      key={s.id}
                      className="flex items-center gap-3 rounded-md border border-line bg-canvas p-3 transition-colors hover:border-accent/40"
                    >
                      <Link to={`/articles/${s.id}`} className="flex-1 text-sm font-medium text-accent hover:underline">
                        {s.title}
                      </Link>
                      <Badge tone="accent">{Math.round(s.similarity * 100)}% match</Badge>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            {isChief && (
              <div className="flex justify-end border-t border-line pt-5">
                <Button variant="danger" icon={Trash2} onClick={() => setConfirming(true)}>
                  Delete article
                </Button>
              </div>
            )}
          </Card>
        )}
      </QueryState>

      {editing && article.data && <ArticleEditModal article={article.data} onClose={() => setEditing(false)} />}
      {confirming && (
        <ConfirmModal
          title="Delete this article?"
          loading={remove.isPending}
          onConfirm={() => remove.mutate()}
          onClose={() => setConfirming(false)}
        >
          It will be removed from the library and from every reading list. This cannot be undone.
        </ConfirmModal>
      )}
    </div>
  );
}