import { Badge } from '../ui';
import { formatTime } from '../../lib/dates';
import { labelFor } from '../../lib/labels';

const KINDS = [
  { value: 'meeting', label: 'Meeting', tone: 'neutral' },
  { value: 'deadline', label: 'Deadline', tone: 'warning' },
  { value: 'other', label: 'Other', tone: 'neutral' },
];

const chipBase = 'w-full min-w-0 overflow-hidden rounded border px-1.5 py-1 text-left text-xs';
const clickable = 'cursor-pointer transition-colors hover:bg-raised touch:min-h-10';

/**
 * One session on the calendar: its topic, the series colour and the time; with
 * `full` (the phone list) also the conference and the presenters. A click edits
 * it, or opens the conference's page for somebody who may not change it.
 */
export function SessionChip({ session, onClick, full = false }) {
  const cancelled = session.status === 'cancelled';
  const editable = session.can_edit.length > 0;
  const kind = session.series_id ? null : labelFor(KINDS, session.kind);
  const when = session.start_time ? formatTime(session.start_time) : null;
  const presenters = session.presenters.map((p) => p.name).join(', ');
  const title = [session.series_name ?? kind?.label, session.display_title, when, presenters, session.location]
    .filter(Boolean)
    .join(' · ');
  const content = (
    <>
      <span className={`flex items-center gap-1 ${cancelled ? 'text-muted line-through' : ''}`}>
        {session.color && (
          <span
            aria-hidden="true"
            className="h-2 w-2 shrink-0 rounded-full"
            style={{ backgroundColor: session.color }}
          />
        )}
        <span className="truncate font-medium">{session.display_title}</span>
      </span>
      <span className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-1 gap-y-0.5">
        {kind && <Badge tone={kind.tone}>{kind.label}</Badge>}
        {cancelled && <Badge tone="danger">Cancelled</Badge>}
        {when && <span className="whitespace-nowrap text-muted">{when}</span>}
        {full && (
          <span className="text-muted [overflow-wrap:anywhere]">
            {[session.series_name !== session.display_title && session.series_name, presenters, session.location]
              .filter(Boolean)
              .join(' · ')}
          </span>
        )}
      </span>
    </>
  );
  if (!onClick || (!editable && !session.series_id)) {
    return (
      <span className={`border-line bg-surface ${chipBase}`} title={title}>
        {content}
      </span>
    );
  }
  return (
    <button
      type="button"
      title={`${title} (${editable ? 'click to edit' : 'click for the conference'})`}
      onClick={(e) => {
        e.stopPropagation();
        onClick(session);
      }}
      onKeyDown={(e) => e.stopPropagation()} // the day cell also reacts to Enter
      className={`border-line bg-surface ${chipBase} ${clickable}`}
    >
      {content}
    </button>
  );
}