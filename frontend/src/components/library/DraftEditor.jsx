import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Check, ExternalLink, Plus, X } from 'lucide-react';
import { api } from '../../api/client';
import { Button, Card, IconButton, Input, PhiNotice, Textarea } from '../ui';
import { useAuth } from '../../contexts/AuthContext';
import { LabelChip } from './shared';

const SOURCE_NOTES = {
  pdf: 'Metadata extracted — review and edit below.',
  doi: 'DOI resolved — review and edit below.',
  manual: 'Add the abstract and labels, then save.',
};

/** Editable draft of a new article: fields, labels, save. */
export default function DraftEditor({ draft, onDone }) {
  const [title, setTitle] = useState(draft.title);
  const [abstract, setAbstract] = useState(draft.abstract);
  const [doi, setDoi] = useState(draft.doi);
  const [labelIds, setLabelIds] = useState([]);

  const save = useMutation({
    mutationFn: () =>
      api.articles.update('new', {
        title: title.trim(),
        abstract: abstract.trim(),
        doi: doi.trim() || null,
        pdf_url: draft.pdf_url || null,
        status: 'in_pool',
        is_recommended: false,
        is_required: false,
        label_ids: labelIds.length ? labelIds : null,
      }),
    meta: { success: 'Article added to the library' },
    onSuccess: onDone,
  });

  const errors = save.error?.fields ?? {};
  const canSave = title.trim() && abstract.trim();

  return (
    <Card bodyClassName="space-y-4">
      <div className="flex items-center gap-2">
        <Check className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
        <p className="text-sm font-medium text-emerald-700 dark:text-emerald-400">
          {SOURCE_NOTES[draft.source]}
        </p>
      </div>
      <PhiNotice />

      <Input
        label="Title"
        required
        error={errors.title}
        value={title}
        onChange={(e) => setTitle(e.target.value)}
      />
      <Input
        label="DOI"
        hint="Optional"
        placeholder="10.xxxx/xxxxx"
        error={errors.doi}
        value={doi}
        onChange={(e) => setDoi(e.target.value)}
      />
      <Textarea
        label="Abstract"
        required
        rows={6}
        error={errors.abstract}
        value={abstract}
        onChange={(e) => setAbstract(e.target.value)}
      />

      {draft.pdf_url && draft.source === 'pdf' && (
        <a
          href={draft.pdf_url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 text-sm font-medium text-accent hover:underline"
        >
          Preview PDF <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
        </a>
      )}

      <LabelPicker selected={labelIds} onChange={setLabelIds} />

      <div className="flex justify-end gap-2 border-t border-line pt-4">
        <Button onClick={onDone}>Discard</Button>
        <Button
          variant="primary"
          loading={save.isPending}
          disabled={!canSave}
          onClick={() => save.mutate()}
        >
          Save &amp; auto-label
        </Button>
      </div>
    </Card>
  );
}

/** Label autocomplete: suggestions, selected chips, system grid, chief-only create. */
export function LabelPicker({ selected, onChange }) {
  const { isChief } = useAuth();
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const boxRef = useRef(null);

  const labels = useQuery({
    queryKey: ['labels'],
    queryFn: () => api.labels.list(),
    meta: { inlineError: true },
  });
  const suggestions = useQuery({
    queryKey: ['labelSuggestions', query],
    queryFn: () => api.labels.suggestions(query),
    enabled: open && query.trim().length >= 2,
    meta: { inlineError: true },
  });
  const create = useMutation({
    mutationFn: (name) => api.labels.create({ name }),
    meta: { success: 'Label created' },
    // Select the freshly created label straight away.
    onSuccess: (label) =>
      onChange((prev) => (prev.includes(label.id) ? prev : [...prev, label.id])),
  });

  // Click outside closes the suggestion list.
  useEffect(() => {
    function onDown(e) {
      if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false);
    }
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, []);

  const all = labels.data?.labels ?? [];
  const toggle = (id) =>
    onChange(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);

  const trimmed = query.trim();
  const exact = all.find((l) => l.name.toLowerCase() === trimmed.toLowerCase());
  const suggestionRows = (suggestions.data ?? []).filter((s) => !selected.includes(s.id));
  const systemRows = all
    .filter((l) => l.label_type === 'system' && !selected.includes(l.id))
    .slice(0, 21);

  return (
    <div>
      <p className="mb-2 text-sm font-medium">Labels</p>

      {selected.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-1.5">
          {selected.map((id) => {
            const label = all.find((l) => l.id === id);
            return (
              <span key={id} className="inline-flex items-center gap-1">
                <LabelChip label={label ?? { id, name: id }} />
                <IconButton icon={X} label={`Remove label ${label?.name ?? id}`} onClick={() => toggle(id)} />
              </span>
            );
          })}
        </div>
      )}

      <div className="relative" ref={boxRef}>
        <Input
          aria-label="Search labels"
          placeholder={isChief ? 'Search or type to add labels…' : 'Search labels…'}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && trimmed) {
              e.preventDefault();
              if (exact) toggle(exact.id);
              else if (isChief) create.mutate(trimmed);
              setQuery('');
            }
          }}
        />
        {open && trimmed.length >= 2 && (
          <div className="absolute z-20 mt-1 max-h-60 w-full overflow-y-auto rounded-md border border-line bg-surface shadow-overlay">
            {suggestionRows.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => {
                  toggle(s.id);
                  setQuery('');
                }}
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-raised"
              >
                <span
                  aria-hidden="true"
                  className="h-2.5 w-2.5 shrink-0 rounded-full"
                  style={{ backgroundColor: s.color || 'rgb(var(--muted))' }}
                />
                {s.name}
              </button>
            ))}
            {!suggestionRows.length && !isChief && !suggestions.isPending && (
              <p className="px-3 py-2 text-sm text-muted">No other label matches.</p>
            )}
            {isChief && trimmed && !exact && (
              <button
                type="button"
                disabled={create.isPending}
                onClick={() => {
                  create.mutate(trimmed);
                  setQuery('');
                }}
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm text-accent hover:bg-raised disabled:opacity-50"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" /> Create “{trimmed}”
              </button>
            )}
          </div>
        )}
      </div>

      {systemRows.length > 0 && (
        <div className="mt-3 grid max-h-40 grid-cols-2 gap-1.5 overflow-y-auto sm:grid-cols-3">
          {systemRows.map((label) => (
            <button
              key={label.id}
              type="button"
              onClick={() => toggle(label.id)}
              className="truncate rounded-md border border-line px-2.5 py-1.5 text-left text-xs text-muted transition-colors hover:border-accent hover:text-ink touch:min-h-9"
            >
              <span
                aria-hidden="true"
                className="mr-1.5 inline-block h-2 w-2 rounded-full"
                style={{ backgroundColor: label.color || 'rgb(var(--muted))' }}
              />
              {label.name}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}