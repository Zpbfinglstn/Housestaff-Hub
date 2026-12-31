import { useState } from 'react';
import { LifeBuoy, Trash2 } from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import { useViewer } from '../../contexts/ViewerContext';
import { useBackupWeeks, useCreateBackupWeek, useDeleteBackupWeek, useFillBackupWeeks } from '../../api/hooks';
import { Badge, Button, Card, IconButton, Input, QueryState, Select } from '../ui';
import { addDays, formatRange, parseDate } from '../../lib/dates';
import { wordForms } from '../../lib/words';

/** Snap any date back to the Monday of its ISO week (the API only accepts Mondays). */
const mondayOf = (iso) => addDays(iso, -((parseDate(iso).getDay() + 6) % 7));

/**
 * Weekly backup row on the calendar (api-v2b.md). Shown only while the
 * `backup_enabled` setting is on. Fellows see the week's person read-only;
 * the chief can assign a week, clear one, or fill the free weeks of the range.
 */
export function BackupCard({ start, end }) {
  const { isChief } = useAuth();
  const forms = wordForms();
  const { fellows } = useViewer();
  const backup = useBackupWeeks({ start, end });
  const create = useCreateBackupWeek();
  const remove = useDeleteBackupWeek();
  const fill = useFillBackupWeeks();
  const [weekStart, setWeekStart] = useState('');
  const [fellowId, setFellowId] = useState('');
  if (!backup.data?.enabled) return null; // off by default: nothing to show
  const fellowOptions = fellows.map((f) => ({ value: f.id, label: f.name }));
  return (
    <Card title="Weekly backup" icon={LifeBuoy} className="mt-4">
      <QueryState query={backup}>
        {({ weeks }) => (
          <div className="space-y-3">
            <ul className="divide-y divide-line rounded-md border border-line">
              {!weeks.length && (
                <li className="px-3 py-2 text-sm text-muted">No backup weeks assigned in this month.</li>
              )}
              {weeks.map((w) => (
                <li key={w.id} className="flex items-center gap-2 px-3 py-2 text-sm">
                  <span className="w-28 shrink-0 tabular-nums text-muted">
                    {formatRange(w.week_start, w.week_end)}
                  </span>
                  <span className="min-w-0 flex-1 truncate font-medium">{w.fellow_name}</span>
                  {w.draft && <Badge tone="warning">Draft</Badge>}
                  {isChief && (
                    <IconButton
                      icon={Trash2}
                      label={`Clear backup for ${formatRange(w.week_start, w.week_end)}`}
                      danger
                      onClick={() => remove.mutate(w.id)}
                    />
                  )}
                </li>
              ))}
            </ul>
            {isChief && (
              <div className="flex flex-wrap items-end gap-2">
                <div className="w-40">
                  <Input
                    label="Any day of the week"
                    type="date"
                    value={weekStart}
                    onChange={(e) => setWeekStart(e.target.value)}
                  />
                </div>
                <div className="w-44">
                  <Select
                    label={forms.One}
                    placeholder="Choose"
                    options={fellowOptions}
                    value={fellowId}
                    onChange={(e) => setFellowId(e.target.value)}
                  />
                </div>
                <Button
                  disabled={!weekStart || !fellowId}
                  loading={create.isPending}
                  onClick={() =>
                    create.mutate(
                      { week_start: mondayOf(weekStart), fellow_id: fellowId },
                      {
                        onSuccess: () => {
                          setWeekStart('');
                          setFellowId('');
                        },
                      },
                    )
                  }
                >
                  Assign
                </Button>
                <Button variant="ghost" loading={fill.isPending} onClick={() => fill.mutate({ start, end })}>
                  Fill this month
                </Button>
              </div>
            )}
            {isChief && (
              <p className="text-xs text-muted">
                “Fill this month” shares the free weeks evenly and leaves out {forms.many} who are on time off or an
                exempt rotation. Backup weeks do not count as call points.
              </p>
            )}
          </div>
        )}
      </QueryState>
    </Card>
  );
}