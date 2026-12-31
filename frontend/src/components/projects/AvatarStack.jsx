import { labelFor, personRoles } from '../../lib/labels';
import { initials } from './constants';

/**
 * Stacked initials avatars for a set of contributors. `people` is an array of
 * `{ id, name, role }`. Shows at most `max` avatars and collapses the rest.
 */
export default function AvatarStack({ people = [], max = 4, size = 'md' }) {
  const dim =
    size === 'sm' ? 'h-6 w-6 text-xs' : size === 'lg' ? 'h-9 w-9 text-xs' : 'h-7 w-7 text-xs';
  const shown = people.slice(0, max);
  const extra = people.length - shown.length;

  if (people.length === 0) {
    return (
      <span
        className={`inline-flex ${dim} items-center justify-center rounded-full bg-raised font-semibold text-muted`}
        title="No contributors"
      >
        –
      </span>
    );
  }

  return (
    <div className="flex items-center -space-x-1.5">
      {shown.map((p, i) => (
        <span
          key={p.id || p.name}
          className={`${dim} flex items-center justify-center rounded-full bg-accent-soft font-semibold text-accent ring-2 ring-surface`}
          title={`${p.name} (${labelFor(personRoles(), p.role || 'fellow').label})`}
          style={{ zIndex: shown.length - i }}
        >
          {initials(p.name)}
        </span>
      ))}
      {extra > 0 && (
        <span
          className={`${dim} flex items-center justify-center rounded-full bg-raised font-semibold text-muted ring-2 ring-surface`}
          title={people.slice(max).map((p) => p.name).join(', ')}
        >
          +{extra}
        </span>
      )}
    </div>
  );
}