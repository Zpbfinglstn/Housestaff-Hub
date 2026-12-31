import { useMutation, useQuery } from '@tanstack/react-query';
import { LifeBuoy } from 'lucide-react';
import { api } from '../../api/client';
import { Card, Checkbox, QueryState } from '../ui';
import { wordForms } from '../../lib/words';

/**
 * The weekly-backup switch (setting `backup_enabled`, off by default, api-v2b.md).
 * While on, the Call page shows a backup row and Home shows the week's person;
 * the ICS feed includes the backup too.
 */
export function BackupToggle() {
  // Same query key as the settings page, so the list is shared, not refetched.
  const settings = useQuery({
    queryKey: ['settings'],
    queryFn: () => api.settings.list(),
    select: (d) => d.settings.find((s) => s.key === 'backup_enabled'),
    meta: { inlineError: true },
  });
  const update = useMutation({
    mutationFn: (value) => api.settings.update('backup_enabled', value),
    meta: { success: 'Setting saved' },
  });
  return (
    <Card title="Weekly backup" icon={LifeBuoy}>
      <QueryState query={settings}>
        {(setting) => (
          <div className="space-y-2">
            <p className="text-sm text-muted">
              Names one {wordForms().one} per week who steps in when somebody calls out. You assign the weeks on the Call &
              Weekends page; everyone sees them there, on Home and in the calendar feed. Backup weeks do not count as
              call points.
            </p>
            <Checkbox
              label="Use a weekly backup person"
              checked={update.isPending ? update.variables : setting?.value === 'true'}
              disabled={update.isPending}
              onChange={(e) => update.mutate(e.target.checked)}
            />
          </div>
        )}
      </QueryState>
    </Card>
  );
}