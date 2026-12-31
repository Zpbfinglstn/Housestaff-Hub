import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ExternalLink } from 'lucide-react';
import { Badge } from '../ui';
import { LabelChip, StatusBadge, dayOf } from './shared';

/** One article in the card grid: title, badges, labels, abstract, footer. */
export function ArticleCard({ article }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <article className="flex flex-col rounded-lg border border-line bg-surface p-4 transition-colors hover:border-accent/40">
      <h3 className="text-sm font-semibold">
        <Link to={`/articles/${article.id}`} className="flex items-center hover:text-accent touch:min-h-10">
          <span className="line-clamp-2">{article.title}</span>
        </Link>
      </h3>

      <div className="mt-2 flex flex-wrap gap-1.5">
        {article.is_recommended && <Badge tone="success">Recommended</Badge>}
        {article.is_required && <Badge tone="danger">Required</Badge>}
        <StatusBadge status={article.status} />
      </div>

      {article.labels?.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {article.labels.map((label) => (
            <LabelChip key={label.id} label={label} />
          ))}
        </div>
      )}

      {article.abstract && (
        <button
          type="button"
          onClick={() => setExpanded((open) => !open)}
          aria-expanded={expanded}
          className="mt-2 text-left text-sm text-muted touch:min-h-10"
        >
          <span className={expanded ? '' : 'line-clamp-2'}>{article.abstract}</span>
        </button>
      )}

      <div className="mt-auto flex items-center justify-between gap-2 pt-3 text-xs text-muted">
        <span>
          {article.presentation_count} presentation{article.presentation_count !== 1 ? 's' : ''}
        </span>
        <span className="flex items-center gap-3">
          {article.pdf_url && (
            <a
              href={article.pdf_url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 font-medium text-accent hover:underline touch:min-h-10 touch:px-2"
            >
              PDF <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </a>
          )}
          <span>{dayOf(article.updated_at)}</span>
        </span>
      </div>
    </article>
  );
}