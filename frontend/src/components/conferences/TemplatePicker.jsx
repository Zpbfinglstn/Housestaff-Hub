import { QueryState } from '../ui';
import { useConferenceTemplates } from '../../api/hooks';

/** "Every 2 weeks" / "Monthly" / "Dates by hand" for a template card. */
function rhythm(t) {
  if (t.recurrence === 'weekly') return `Every ${t.interval_weeks} ${t.interval_weeks === 1 ? 'week' : 'weeks'}`;
  if (t.recurrence === 'monthly') return 'Monthly';
  return 'Dates by hand';
}

/**
 * The starting points for a new conference. Clicking one prefills the form;
 * the chief may change every value afterwards.
 */
export function TemplatePicker({ onPick }) {
  const templates = useConferenceTemplates();
  return (
    <QueryState query={templates}>
      {(rows) => (
        <div className="grid gap-2 sm:grid-cols-2">
          {rows.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => onPick(t)}
              className="rounded-md border border-line bg-surface p-3 text-left transition-colors hover:bg-raised touch:min-h-11"
            >
              <span className="flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className="h-3 w-3 shrink-0 rounded-full"
                  style={{ backgroundColor: t.color }}
                />
                <span className="text-sm font-medium">{t.name}</span>
              </span>
              <span className="mt-1 block text-xs text-muted">{t.description}</span>
              <span className="mt-1 block text-xs text-muted">{rhythm(t)}</span>
            </button>
          ))}
        </div>
      )}
    </QueryState>
  );
}