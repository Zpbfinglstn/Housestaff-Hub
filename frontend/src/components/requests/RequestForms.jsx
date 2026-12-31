/**
 * The two request forms (Requests page). Fellows fill them in for themselves;
 * the chief may enter a request for anyone. Give each form a `key` with the
 * viewer's id, so that choosing another name starts a fresh form.
 */
import { CalendarOff, Repeat } from 'lucide-react';
import { useCreateTimeOff, useCreateSwap, useShifts } from '../../api/hooks';
import { Button, Card, Checkbox, Input, PhiNotice, QueryState, Select, Textarea } from '../ui';
import { addDays, formatDate, todayISO } from '../../lib/dates';
import { TIME_OFF_KINDS } from '../../lib/labels';
import { useForm } from '../../lib/useForm';
import { wordForms } from '../../lib/words';

export function TimeOffForm({ viewerId, fellows, locked = false }) {
  const forms = wordForms();
  const form = useForm({
    fellow_id: viewerId ?? '',
    start_date: todayISO(),
    end_date: todayISO(),
    kind: 'vacation',
    note: '',
  });
  const create = useCreateTimeOff();
  const errors = create.error?.fields ?? {};

  const setStart = (event) => {
    const start = event.target.value;
    form.set('start_date', start);
    if (start && form.values.end_date < start) form.set('end_date', start);
  };

  return (
    <Card title="Request time off" icon={CalendarOff}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate(form.payload(), { onSuccess: () => form.set('note', '') });
        }}
      >
        <PhiNotice />
        {/* An own login is always oneself: the field is preset and hidden. */}
        {!locked && (
          <Select
            label={forms.One}
            required
            placeholder="Choose a name"
            options={fellows.map((f) => ({ value: f.id, label: f.name }))}
            error={errors.fellow_id}
            {...form.field('fellow_id')}
          />
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Input
            label="Starts"
            type="date"
            required
            error={errors.start_date}
            {...form.field('start_date')}
            onChange={setStart}
          />
          <Input
            label="Ends"
            type="date"
            required
            min={form.values.start_date || undefined}
            error={errors.end_date}
            {...form.field('end_date')}
          />
        </div>
        <Select label="Kind" options={TIME_OFF_KINDS} {...form.field('kind')} />
        <Textarea label="Note" hint="A few words are plenty." error={errors.note} {...form.field('note')} />
        <Button type="submit" variant="primary" loading={create.isPending}>
          Send request
        </Button>
      </form>
    </Card>
  );
}

/** Without a `viewerId` (a chief who has not picked a name) every upcoming shift is offered.
 * `allowGiveAway` adds the "give away" option: no receiver, the chief picks one at approval. */
export function SwapForm({ viewerId, fellows, pendingShiftIds, initialShiftId = '', allowGiveAway = false }) {
  const shifts = useShifts({ start: todayISO(), end: addDays(todayISO(), 120) });
  const form = useForm({ shift_id: initialShiftId, to_fellow_id: '', note: '', give_away: false });
  const create = useCreateSwap();
  const errors = create.error?.fields ?? {};
  const giveAway = allowGiveAway && form.values.give_away;
  const available = (shifts.data ?? []).filter(
    (s) => (!viewerId || s.fellow_id === viewerId) && !pendingShiftIds.has(s.id),
  );
  const options = available.map((s) => ({
    value: s.id,
    label: [formatDate(s.date), s.shift_type_name, !viewerId && s.fellow_name].filter(Boolean).join(' · '),
  }));
  const chosen = available.find((s) => s.id === form.values.shift_id);
  const holderId = viewerId ?? chosen?.fellow_id;

  return (
    <Card title="Request a swap" icon={Repeat}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          const { give_away, ...payload } = form.payload();
          create.mutate(giveAway ? { ...payload, to_fellow_id: null } : payload, {
            onSuccess: () =>
              ['shift_id', 'to_fellow_id', 'note', 'give_away'].forEach((name) => form.set(name, name === 'give_away' ? false : '')),
          });
        }}
      >
        <PhiNotice />
        <QueryState query={shifts}>
          {() => (
            <>
              <Select
                label={viewerId ? 'Your shift' : 'Shift'}
                required
                placeholder={options.length ? 'Pick an upcoming shift' : 'No upcoming shifts to swap'}
                options={options}
                error={errors.shift_id}
                {...form.field('shift_id')}
                value={chosen?.id ?? ''} // the linked shift may be past or already in a request
              />
              {allowGiveAway && (
                <Checkbox
                  label="Give it away to anyone"
                  hint="The chief chooses who takes it. It stays yours until then."
                  checked={form.values.give_away}
                  onChange={(e) => form.set('give_away', e.target.checked)}
                />
              )}
              {!giveAway && (
                <Select
                  label="Colleague"
                  required
                  placeholder="Who takes it?"
                  options={fellows.filter((f) => f.id !== holderId).map((f) => ({ value: f.id, label: f.name }))}
                  error={errors.to_fellow_id}
                  {...form.field('to_fellow_id')}
                />
              )}
            </>
          )}
        </QueryState>
        <Textarea label="Note" hint="Why the swap helps." error={errors.note} {...form.field('note')} />
        <Button type="submit" variant="primary" loading={create.isPending}>
          Send request
        </Button>
      </form>
    </Card>
  );
}
