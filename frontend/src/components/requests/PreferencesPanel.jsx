/**
 * The "Rather not" tab of the Requests page (contract: api-v2.md). Date ranges
 * a fellow would rather not be called on. A preference, never a guarantee: it
 * changes which dates a fellow gets, never how many points they earn.
 */
import { useState } from 'react';
import { CalendarX2, HeartHandshake, Trash2 } from 'lucide-react';
import { useCreatePreference, useDeletePreference, usePreferences } from '../../api/hooks';
import { Button, Card, EmptyState, IconButton, Input, PhiNotice, QueryState, Select, Table, Textarea } from '../ui';
import { academicYear, daysBetween, formatRange, todayISO } from '../../lib/dates';
import { useForm } from '../../lib/useForm';
import { wordForms } from '../../lib/words';

/** Days of one preference that fall inside the current academic year. */
function usedDays(rows) {
  const year = academicYear();
  return rows.reduce((sum, row) => {
    const from = row.start_date > year.start ? row.start_date : year.start;
    const to = row.end_date < year.end ? row.end_date : year.end;
    return from <= to ? sum + daysBetween(from, to) + 1 : sum;
  }, 0);
}

export function PreferencesPanel({ isChief, viewerId, fellows }) {
  const forms = wordForms();
  // Fellows only ever see their own list; the chief may look at anyone's.
  const [fellowId, setFellowId] = useState(viewerId ?? '');
  const effectiveId = isChief ? fellowId : viewerId;
  const prefs = usePreferences(effectiveId ? { fellow_id: effectiveId } : undefined);
  const form = useForm({ fellow_id: viewerId ?? '', start_date: todayISO(), end_date: todayISO(), note: '' });
  const create = useCreatePreference();
  const remove = useDeletePreference();
  const errors = create.error?.fields ?? {};
  const data = prefs.data;
  const year = academicYear();
  const used = data ? usedDays(data.preferences) : 0;

  const submit = (e) => {
    e.preventDefault();
    create.mutate(form.payload(), { onSuccess: () => form.set('note', '') });
  };

  const columns = [
    ...(isChief && !effectiveId
      ? [{ key: 'fellow_name', header: forms.One, render: (p) => <span className="font-medium">{p.fellow_name}</span> }]
      : []),
    { key: 'dates', header: 'Dates', render: (p) => formatRange(p.start_date, p.end_date) },
    { key: 'note', header: 'Note', render: (p) => p.note ?? <span className="text-muted">–</span> },
    {
      key: 'actions',
      header: <span className="sr-only">Actions</span>,
      align: 'right',
      render: (p) => (
        <IconButton
          icon={Trash2}
          label={`Delete ${formatRange(p.start_date, p.end_date)}`}
          danger
          onClick={() => remove.mutate(p.id)}
        />
      ),
    },
  ];

  return (
    <div className="mt-4 grid items-start gap-4 xl:grid-cols-2">
      <Card title="Rather-not dates" icon={HeartHandshake}>
        <p className="mb-3 text-sm text-muted">
          Dates {isChief ? `a ${forms.one}` : 'you'} would rather not be on call. Auto-fill avoids them when it can, but this
          is not a guarantee, and the amount of call stays the same. For days that must be free, request time off.
        </p>
        <form className="space-y-4" onSubmit={submit}>
          <PhiNotice />
          {isChief && (
            <Select
              label={forms.One}
              required
              placeholder={`Choose a ${forms.one}`}
              options={fellows.map((f) => ({ value: f.id, label: f.name }))}
              error={errors.fellow_id}
              {...form.field('fellow_id')}
            />
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <Input label="Starts" type="date" required error={errors.start_date} {...form.field('start_date')} />
            <Input
              label="Ends"
              type="date"
              required
              min={form.values.start_date || undefined}
              error={errors.end_date}
              {...form.field('end_date')}
            />
          </div>
          <Textarea label="Note" hint="Everyone can see it. A few words are plenty." error={errors.note} {...form.field('note')} />
          <Button type="submit" variant="primary" loading={create.isPending}>
            Save dates
          </Button>
        </form>
      </Card>

      <Card flush title="Listed dates" icon={CalendarX2}>
        <QueryState query={prefs}>
          {(d) => (
            <>
              {d.preferences.length > 0 && effectiveId && (
                <p className="border-b border-line px-4 py-2 text-xs text-muted">
                  {used} of {d.day_cap} rather-not days used in the {year.start.slice(0, 4)}–{year.end.slice(0, 4)}{' '}
                  academic year; {Math.max(0, d.day_cap - used)} left.
                </p>
              )}
              {d.preferences.length ? (
                <Table caption="Rather-not dates" columns={columns} rows={d.preferences} />
              ) : (
                <EmptyState icon={CalendarX2} title="No dates listed">
                  {isChief && !effectiveId
                    ? 'Nobody has added any yet.'
                    : 'Dates you add are listed here. Everyone can see them.'}
                </EmptyState>
              )}
            </>
          )}
        </QueryState>
      </Card>
    </div>
  );
}