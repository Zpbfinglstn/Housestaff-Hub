import { ShiftDot } from '../ui';

/**
 * One shift, shown as a compact chip. Shared by the month grid and the list view.
 * `full` adds the shift-type name (list view). `interactive` makes it a button:
 * chief edits, a fellow requests a swap for their own shift.
 */
export function ShiftChip({ shift, viewerId, isChief, interactive, highlight, full = false, onClick }) {
  const mine = shift.fellow_id === viewerId;
  const tone = highlight || (mine && !isChief) ? 'border-accent bg-accent-soft' : 'border-line bg-surface';
  // Draft months: the server only sends `draft: true` to the chief, so this marks shifts
  // fellows cannot see. A dashed border keeps it visible without a new colour token.
  const draft = Boolean(shift.draft);
  const label = `${shift.shift_type_name} — ${shift.fellow_name}${draft ? ' — draft month (only visible to the chief)' : ''}`;
  const content = (
    <>
      <ShiftDot color={shift.shift_type_color} />
      <span className="truncate">
        {full ? `${shift.fellow_name} · ${shift.shift_type_name}` : shift.fellow_name}
        {draft && full && <span className="text-muted"> · draft</span>}
      </span>
    </>
  );
  const base = `flex w-full min-w-0 items-center gap-1 rounded border px-1 py-0.5 text-left text-xs ${tone}${draft ? ' border-dashed' : ''}`;

  if (!interactive) {
    return (
      <span className={base} title={label}>
        {content}
      </span>
    );
  }
  return (
    <button
      type="button"
      title={label}
      onClick={(e) => {
        e.stopPropagation();
        onClick?.(shift);
      }}
      onKeyDown={(e) => e.stopPropagation()} // the day cell also reacts to Enter
      className={`${base} cursor-pointer transition-colors hover:bg-raised touch:min-h-10 touch:px-2`}
    >
      {content}
    </button>
  );
}