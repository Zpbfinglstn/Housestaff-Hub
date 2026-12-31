import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Pencil, Plus, Search, Tag, Trash2, Wand2 } from 'lucide-react';
import { api } from '../../api/client';
import {
  Badge, Button, Card, ConfirmModal, EmptyState, IconButton, Input, Modal,
  PhiNotice, QueryState, Table,
} from '../ui';
import SpecialtyPicker, { DEFAULT_SPECIALTY } from '../SpecialtyPicker';
import { useAuth } from '../../contexts/AuthContext';
import { Segmented } from './shared';

const TYPE_FILTERS = [
  { value: 'all', label: 'All' },
  { value: 'system', label: 'System' },
  { value: 'custom', label: 'Custom' },
];

const count = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

/** The Labels tab: browse labels; the chief creates, renames, recolours and deletes. */
export default function LabelsTab() {
  const { isChief } = useAuth();
  const [type, setType] = useState('all');
  const [search, setSearch] = useState('');
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState(null);
  const [deleting, setDeleting] = useState(null); // the labels the question is about
  const [selected, setSelected] = useState(() => new Set()); // ids
  const [starterOpen, setStarterOpen] = useState(false);

  const labels = useQuery({
    queryKey: ['labels'],
    queryFn: () => api.labels.list(),
    meta: { inlineError: true },
  });
  const remove = useMutation({
    mutationFn: (gone) => api.labels.deleteMany(gone.map((l) => l.id)),
    meta: { success: (n) => `${count(n, 'label')} removed` },
    onSuccess: () => setDeleting(null),
  });

  const all = labels.data?.labels ?? [];
  const rows = all.filter((l) => {
    if (type !== 'all' && l.label_type !== type) return false;
    if (search && !l.name.toLowerCase().includes(search.toLowerCase())) return false;
    return true;
  });

  // Labels ticked before the filter changed stay ticked; the question names them.
  const ticked = all.filter((l) => selected.has(l.id));
  const allShown = rows.length > 0 && rows.every((l) => selected.has(l.id));
  const tick = (some, on) =>
    setSelected((before) => {
      const next = new Set(before);
      for (const l of some) {
        if (on) next.add(l.id);
        else next.delete(l.id);
      }
      return next;
    });

  const columns = [
    {
      key: 'name',
      header: 'Label',
      render: (l) => (
        <span className="inline-flex items-center gap-2 font-medium">
          <span
            aria-hidden="true"
            className="h-2.5 w-2.5 shrink-0 rounded-full"
            style={{ backgroundColor: l.color || 'rgb(var(--muted))' }}
          />
          {l.name}
        </span>
      ),
    },
    {
      key: 'label_type',
      header: 'Type',
      hideOnPhone: true,
      render: (l) => (
        <Badge tone={l.label_type === 'system' ? 'info' : 'neutral'}>
          {l.label_type === 'system' ? 'System' : 'Custom'}
        </Badge>
      ),
    },
    {
      key: 'article_count',
      header: 'Articles',
      align: 'right',
      render: (l) => l.article_count ?? 0,
    },
  ];
  if (isChief) {
    columns.unshift({
      key: 'select',
      header: <Tick label="Select all labels shown" checked={allShown} onChange={(on) => tick(rows, on)} />,
      render: (l) => (
        <Tick label={`Select ${l.name}`} checked={selected.has(l.id)} onChange={(on) => tick([l], on)} />
      ),
    });
    columns.push({
      key: 'actions',
      header: <span className="sr-only">Actions</span>,
      align: 'right',
      render: (l) => (
        <span className="whitespace-nowrap">
          {l.label_type !== 'system' && (
            <IconButton icon={Pencil} label={`Edit ${l.name}`} onClick={() => setEditing(l)} />
          )}
          <IconButton icon={Trash2} label={`Remove ${l.name}`} danger onClick={() => setDeleting([l])} />
        </span>
      ),
    });
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmented
          label="Label type"
          value={type}
          onChange={setType}
          items={TYPE_FILTERS.map((t) => ({
            ...t,
            label:
              t.value === 'all'
                ? `All (${all.length})`
                : `${t.label} (${all.filter((l) => l.label_type === t.value).length})`,
          }))}
        />
        {isChief && (
          <div className="flex flex-wrap gap-2">
            <Button icon={Wand2} onClick={() => setStarterOpen(true)}>
              Add a starter set
            </Button>
            <Button variant="primary" icon={Plus} onClick={() => setCreating(true)}>
              New label
            </Button>
          </div>
        )}
      </div>

      {!isChief && (
        <p className="text-xs text-muted">
          You can browse the labels. Only the chief can create, rename or delete them.
        </p>
      )}

      <div className="relative max-w-md">
        <Search
          className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
          aria-hidden="true"
        />
        <input
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter labels by name…"
          aria-label="Filter labels by name"
          className="h-9 w-full rounded-md border border-line bg-surface pl-9 pr-3 text-sm text-ink placeholder:text-muted focus:border-accent touch:h-10"
        />
      </div>

      {isChief && all.length > 0 && (
        <div className="flex min-h-10 flex-wrap items-center gap-2 text-sm">
          {ticked.length ? (
            <>
              <span className="font-medium">{count(ticked.length, 'label')} selected</span>
              <Button size="sm" variant="danger" icon={Trash2} onClick={() => setDeleting(ticked)}>
                Remove
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
                Clear selection
              </Button>
            </>
          ) : (
            <span className="text-muted">Tick the labels you do not need to remove them together.</span>
          )}
        </div>
      )}

      <Card flush>
        <QueryState query={labels}>
          {() =>
            rows.length ? (
              <Table caption="Labels" columns={columns} rows={rows} />
            ) : (
              <EmptyState icon={Tag} title="No labels match">
                {isChief
                  ? 'Create one with the button above, or clear the filter.'
                  : 'Clear the filter to see every label.'}
              </EmptyState>
            )
          }
        </QueryState>
      </Card>

      {creating && <LabelModal onClose={() => setCreating(false)} />}
      {editing && <LabelModal label={editing} onClose={() => setEditing(null)} />}
      {starterOpen && <StarterSetModal onClose={() => setStarterOpen(false)} />}
      {deleting && (
        <ConfirmModal
          title={deleting.length === 1 ? `Remove “${deleting[0].name}”?` : `Remove ${deleting.length} labels?`}
          confirmLabel="Remove"
          loading={remove.isPending}
          onConfirm={() => remove.mutate(deleting)}
          onClose={() => setDeleting(null)}
        >
          {deleting.length > 1 && (
            <ul className="mb-3 max-h-40 list-disc overflow-y-auto pl-5 text-ink">
              {deleting.map((l) => (
                <li key={l.id}>{l.name}</li>
              ))}
            </ul>
          )}
          {deleting.some((l) => l.article_count)
            ? 'Articles that carry it lose the label; the articles themselves stay.'
            : 'No article uses it.'}{' '}
          This cannot be undone.
        </ConfirmModal>
      )}
    </div>
  );
}

/** A tick box with a finger-sized area around it. */
function Tick({ label, checked, onChange }) {
  return (
    <label className="-m-2 inline-flex cursor-pointer p-2 align-middle">
      <input
        type="checkbox"
        aria-label={label}
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="h-4 w-4"
      />
    </label>
  );
}

/** Adds a starter set's missing labels. Never removes any; the count comes from the answer. */
function StarterSetModal({ onClose }) {
  const [setName, setSetName] = useState(DEFAULT_SPECIALTY);

  const apply = useMutation({
    mutationFn: () => api.labels.starterSet(setName),
    meta: {
      success: (d) =>
        d.added.length
          ? `${d.added.length} ${d.added.length === 1 ? 'label' : 'labels'} added`
          : 'Nothing added — every label was already there',
    },
    onSuccess: onClose,
  });

  return (
    <Modal
      title="Add a starter set"
      description="Adds the labels that are missing. Nothing already on the install is removed."
      onClose={onClose}
      onSubmit={() => apply.mutate()}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={apply.isPending}>
            Add labels
          </Button>
        </>
      }
    >
      <SpecialtyPicker label="Specialty" value={setName} onChange={setSetName} allowNone={false} />
    </Modal>
  );
}

/** Create or edit one label. `label` null means create. */
function LabelModal({ label, onClose }) {
  const [name, setName] = useState(label?.name ?? '');
  const [color, setColor] = useState(label?.color ?? '#14746f');

  const save = useMutation({
    mutationFn: () =>
      label
        ? api.labels.update(label.id, { name: name.trim(), color })
        : api.labels.create({ name: name.trim(), color }),
    meta: { success: label ? 'Label saved' : 'Label created' },
    onSuccess: onClose,
  });

  return (
    <Modal
      title={label ? `Edit “${label.name}”` : 'New label'}
      onClose={onClose}
      onSubmit={() => save.mutate()}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={save.isPending} disabled={!name.trim()}>
            {label ? 'Save changes' : 'Create label'}
          </Button>
        </>
      }
    >
      <PhiNotice />
      <div className="flex gap-3">
        <div className="flex-1">
          <Input
            label="Name"
            required
            placeholder="e.g. Interventional Endoscopy"
            error={save.error?.fields?.name}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div>
          <label htmlFor="label-color" className="mb-1 block text-sm font-medium">
            Color
          </label>
          <input
            id="label-color"
            type="color"
            value={color}
            onChange={(e) => setColor(e.target.value)}
            className="h-9 w-12 cursor-pointer rounded-md border border-line bg-surface p-1 touch:h-10"
          />
        </div>
      </div>
    </Modal>
  );
}