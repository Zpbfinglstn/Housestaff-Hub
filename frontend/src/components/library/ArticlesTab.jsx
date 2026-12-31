import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { BookOpen, Filter, LayoutGrid, List, Search, X } from 'lucide-react';
import { api } from '../../api/client';
import { Badge, Button, Card, EmptyState, IconButton, QueryState, Table } from '../ui';
import { ArticleCard } from './ArticleCard';
import {
  ARTICLE_STATUSES, LabelChip, Pagination, SearchResultCard, Segmented, StatusBadge, dayOf,
} from './shared';

const LIMIT = 50;

/** Returns `value` after `delay` ms of quiet. */
function useDebounced(value, delay = 400) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

export default function ArticlesTab() {
  const [input, setInput] = useState('');
  const query = useDebounced(input.trim());
  const [status, setStatus] = useState('all');
  const [labelIds, setLabelIds] = useState([]);
  const [view, setView] = useState('grid'); // 'grid' | 'list'
  const [offset, setOffset] = useState(0);
  const [filtersOpen, setFiltersOpen] = useState(false);

  const labels = useQuery({
    queryKey: ['labels'],
    queryFn: () => api.labels.list(),
    meta: { inlineError: true },
  });

  const search = useQuery({
    queryKey: ['search', query],
    queryFn: () => api.search(query, 20),
    enabled: query.length > 0,
    meta: { inlineError: true },
  });

  const list = useQuery({
    queryKey: ['articles', status, labelIds, offset],
    queryFn: () =>
      api.articles.list({
        status: status === 'all' ? null : status,
        label_ids: labelIds.length ? labelIds.join(',') : null,
        limit: LIMIT,
        offset,
      }),
    enabled: query.length === 0,
    meta: { inlineError: true },
  });

  // Any filter or search change resets paging.
  useEffect(() => setOffset(0), [status, labelIds, query]);

  const toggleLabel = (id) =>
    setLabelIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const labelRows = labels.data?.labels ?? [];
  const filtersActive = status !== 'all' || labelIds.length > 0;
  const filterCount = (status !== 'all' ? 1 : 0) + labelIds.length;

  const columns = useMemo(
    () => [
      {
        key: 'title',
        header: 'Title',
        render: (a) => (
          <Link to={`/articles/${a.id}`} className="font-medium hover:text-accent">
            {a.title}
          </Link>
        ),
      },
      { key: 'status', header: 'Status', render: (a) => <StatusBadge status={a.status} /> },
      {
        key: 'labels',
        header: 'Labels',
        hideOnPhone: true,
        render: (a) =>
          a.labels?.length ? (
            <span className="flex flex-wrap gap-1">
              {a.labels.slice(0, 3).map((l) => (
                <LabelChip key={l.id} label={l} />
              ))}
            </span>
          ) : (
            <span className="text-muted">–</span>
          ),
      },
      {
        key: 'presentations',
        header: 'Presented',
        hideOnPhone: true,
        render: (a) => (a.presentation_count ? `${a.presentation_count}×` : '–'),
      },
      {
        key: 'updated',
        header: 'Updated',
        hideOnPhone: true,
        render: (a) => (a.updated_at ? dayOf(a.updated_at) : '–'),
      },
    ],
    []
  );

  return (
    <div className="space-y-4">
      {/* Search + view toggle + filter button */}
      <div className="flex gap-2">
        <div className="relative flex-1">
          <Search
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
            aria-hidden="true"
          />
          <input
            type="search"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Search by topic or title (e.g. GLP-1 agonists)…"
            aria-label="Search articles"
            className="h-9 w-full rounded-md border border-line bg-surface pl-9 pr-9 text-sm text-ink placeholder:text-muted focus:border-accent touch:h-10"
          />
          {input && (
            <IconButton
              icon={X}
              label="Clear search"
              className="absolute right-1 top-1/2 -translate-y-1/2"
              onClick={() => setInput('')}
            />
          )}
        </div>
        <div className="flex rounded-md border border-line" role="group" aria-label="View mode">
          <IconButton
            icon={LayoutGrid}
            label="Card grid view"
            aria-pressed={view === 'grid'}
            className={view === 'grid' ? 'bg-accent-soft text-accent' : ''}
            onClick={() => setView('grid')}
          />
          <IconButton
            icon={List}
            label="List view"
            aria-pressed={view === 'list'}
            className={view === 'list' ? 'bg-accent-soft text-accent' : ''}
            onClick={() => setView('list')}
          />
        </div>
        {query.length === 0 && (
          <button
            type="button"
            aria-label="Filters"
            aria-expanded={filtersOpen}
            onClick={() => setFiltersOpen((open) => !open)}
            className={`inline-flex h-9 shrink-0 items-center gap-2 rounded-md border px-3 text-sm font-medium transition-colors touch:h-10 ${
              filtersOpen || filtersActive
                ? 'border-accent bg-accent-soft text-accent'
                : 'border-line text-muted hover:text-ink'
            }`}
          >
            <Filter className="h-4 w-4" aria-hidden="true" />
            <span className="hidden sm:inline">Filters</span>
            {filterCount > 0 && <Badge tone="accent">{filterCount}</Badge>}
          </button>
        )}
      </div>

      {/* Status + label filters (browsing only; semantic search ignores them) */}
      {filtersOpen && query.length === 0 && (
        <Card bodyClassName="space-y-3">
          <Segmented
            label="Status"
            value={status}
            onChange={setStatus}
            items={[{ value: 'all', label: 'All statuses' }, ...ARTICLE_STATUSES]}
          />
          <div>
            <p className="mb-2 text-xs font-medium text-muted">Labels</p>
            <div className="flex flex-wrap gap-1.5">
              {labelRows.map((label) => (
                <LabelChip
                  key={label.id}
                  label={label}
                  count={label.article_count}
                  active={labelIds.includes(label.id)}
                  onClick={() => toggleLabel(label.id)}
                />
              ))}
            </div>
          </div>
          {filtersActive && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setStatus('all');
                setLabelIds([]);
              }}
            >
              Clear all filters
            </Button>
          )}
        </Card>
      )}

      {/* Ranked semantic results, or the browsable list */}
      {query.length > 0 ? (
        <QueryState query={search}>
          {(data) => (
            <Card flush>
              <p className="border-b border-line px-4 py-2.5 text-xs text-muted">
                {data.total_results} result{data.total_results !== 1 ? 's' : ''} for “{data.query}” —
                ranked by relevance.
              </p>
              {data.results.length ? (
                <div className="divide-y divide-line">
                  {data.results.map((item) => (
                    <SearchResultCard key={item.article_id} item={item} />
                  ))}
                </div>
              ) : (
                <EmptyState icon={Search} title={`No results for “${data.query}”`}>
                  Try different keywords, or clear the search to browse all articles.
                </EmptyState>
              )}
            </Card>
          )}
        </QueryState>
      ) : (
        <QueryState query={list}>
          {(data) =>
            data.articles.length ? (
              <>
                <Card flush>
                  {view === 'grid' ? (
                    <div className="grid gap-3 p-4 sm:grid-cols-2">
                      {data.articles.map((article) => (
                        <ArticleCard key={article.id} article={article} />
                      ))}
                    </div>
                  ) : (
                    <Table caption="Articles" columns={columns} rows={data.articles} />
                  )}
                </Card>
                <Pagination offset={offset} limit={LIMIT} total={data.total} onPage={setOffset} />
              </>
            ) : (
              <EmptyState icon={BookOpen} title="No articles found">
                {filtersActive
                  ? 'No articles match the current filters. Clear them, or add an article from the Add tab.'
                  : 'Add the first article from the Add tab.'}
              </EmptyState>
            )
          }
        </QueryState>
      )}
    </div>
  );
}