import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { BookMarked } from 'lucide-react';
import { api } from '../../api/client';
import { Card, EmptyState, QueryState } from '../ui';
import { ArticleCard } from './ArticleCard';
import { Pagination, Segmented } from './shared';

const LIMIT = 50;

const POOLS = [
  { value: 'all', label: 'All' },
  { value: 'recommended', label: 'Recommended' },
  { value: 'required', label: 'Required' },
];

/** The reading list: articles in the pool, filterable by recommended/required. */
export default function ReadingListTab() {
  const [pool, setPool] = useState('all');
  const [offset, setOffset] = useState(0);

  const list = useQuery({
    queryKey: ['pool', pool, offset],
    queryFn: () =>
      api.articles.list({
        status: 'in_pool',
        pool: pool === 'all' ? null : pool,
        limit: LIMIT,
        offset,
      }),
    meta: { inlineError: true },
  });

  useEffect(() => setOffset(0), [pool]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmented label="Pool" value={pool} onChange={setPool} items={POOLS} />
        {list.data && (
          <p className="text-xs text-muted">
            {list.data.total} article{list.data.total !== 1 ? 's' : ''} in the pool
          </p>
        )}
      </div>

      <QueryState query={list}>
        {(data) =>
          data.articles.length ? (
            <>
              <Card>
                <div className="grid gap-3 sm:grid-cols-2">
                  {data.articles.map((article) => (
                    <ArticleCard key={article.id} article={article} />
                  ))}
                </div>
              </Card>
              <Pagination offset={offset} limit={LIMIT} total={data.total} onPage={setOffset} />
            </>
          ) : (
            <EmptyState icon={BookMarked} title="The pool is empty">
              Articles added to the pool show up here. Use the Add tab to contribute one.
            </EmptyState>
          )
        }
      </QueryState>
    </div>
  );
}