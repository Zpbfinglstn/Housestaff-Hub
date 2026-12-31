import { Plus } from 'lucide-react';
import { Badge, Button, Modal, ShiftDot } from '../ui';
import { formatDate } from '../../lib/dates';
import { linesFor } from './grouping';
import { ShiftChip } from './ShiftChip';

/**
 * The names of one day, by shift type (contract: api-pools.md). Opened by a
 * click on a crowded month cell. For the chief `needs` (coverage) marks open
 * places, and the Add buttons fill them.
 */
export function DayPanel({ date, shifts, needs, shiftTypes, holiday, isChief, viewerId, onChipClick, onAdd, onClose }) {
  const rows = linesFor(shifts, needs, shiftTypes);
  const openOf = (row) => needs.find((cell) => cell.shift_type_key === row.key)?.open ?? 0;
  const add = (typeId) => {
    onClose();
    onAdd(date, typeId);
  };
  return (
    <Modal
      title={formatDate(date, { weekday: 'long', month: 'long', day: 'numeric' })}
      description={holiday || undefined}
      onClose={onClose}
      footer={
        <>
          {isChief && (
            <Button icon={Plus} className="mr-auto" onClick={() => add()}>
              Add shift
            </Button>
          )}
          <Button variant="primary" onClick={onClose}>
            Done
          </Button>
        </>
      }
    >
      {rows.length ? (
        rows.map((row) => {
          const open = openOf(row);
          return (
            <section key={row.key}>
              <div className="mb-1 flex flex-wrap items-center gap-1.5">
                <h3 className="flex min-w-0 items-center gap-1.5 text-sm font-medium">
                  <ShiftDot color={row.color} />
                  {row.name}
                </h3>
                <span className="text-xs text-muted">
                  {row.shifts.length} {row.shifts.length === 1 ? 'person' : 'people'}
                </span>
                {open > 0 && <Badge tone="warning">{open} open</Badge>}
                {open > 0 && isChief && (
                  <button
                    type="button"
                    onClick={() => add(shiftTypes.find((t) => t.key === row.key)?.id)}
                    className="ml-auto text-xs font-medium text-accent hover:underline touch:min-h-10"
                  >
                    + Add somebody
                  </button>
                )}
              </div>
              <div className="grid grid-cols-1 gap-1.5">
                {row.shifts.map((shift) => (
                  <ShiftChip
                    key={shift.id}
                    shift={shift}
                    viewerId={viewerId}
                    isChief={isChief}
                    interactive={isChief || shift.fellow_id === viewerId}
                    onClick={onChipClick}
                  />
                ))}
              </div>
            </section>
          );
        })
      ) : (
        <p className="py-4 text-center text-sm text-muted">No shifts on this day.</p>
      )}
    </Modal>
  );
}
