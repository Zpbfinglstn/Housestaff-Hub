import { useMemo, useState } from 'react';
import { Badge } from '../ui';
import { labelFor, personRoles } from '../../lib/labels';
import AvatarStack from './AvatarStack';

/**
 * Multi-select over the people registry (all roles are eligible project
 * contributors). Renders a compact list with search, showing who is picked.
 */
export default function ContributorPicker({ people = [], selected = [], onToggle }) {
  const [search, setSearch] = useState('');
  const selectedSet = useMemo(() => new Set(selected.map((p) => p.id)), [selected]);

  const filtered = people.filter(
    (p) => !search || p.name.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div>
      {selected.length > 0 && (
        <div className="mb-2 flex items-center gap-2">
          <AvatarStack people={people.filter((p) => selectedSet.has(p.id))} max={8} size="sm" />
          <span className="text-xs text-muted">{selected.length} selected</span>
        </div>
      )}
      <input
        type="search"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="Search people…"
        aria-label="Search people"
        className="mb-1.5 w-full rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-muted"
      />
      <div className="max-h-44 divide-y divide-line overflow-y-auto rounded-md border border-line">
        {people.length === 0 && (
          <div className="px-3 py-4 text-center text-xs text-muted">
            No people yet. The chief adds them on the People page.
          </div>
        )}
        {filtered.map((p) => {
          const checked = selectedSet.has(p.id);
          const role = labelFor(personRoles(), p.role || 'other');
          return (
            <label
              key={p.id}
              className={`flex cursor-pointer items-center gap-2.5 px-3 py-1.5 select-none hover:bg-raised ${
                checked ? 'bg-accent-soft/60' : ''
              }`}
            >
              <input
                type="checkbox"
                checked={checked}
                onChange={() => onToggle(p.id)}
                className="h-4 w-4 shrink-0"
              />
              <span className="min-w-0 flex-1 truncate text-sm">{p.name}</span>
              <Badge tone={role.tone}>{role.label}</Badge>
            </label>
          );
        })}
      </div>
    </div>
  );
}