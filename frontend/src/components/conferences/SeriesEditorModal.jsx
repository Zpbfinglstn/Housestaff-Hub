import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Trash2 } from 'lucide-react';
import {
  useCreateConferenceSeries,
  useCreateConferenceSessions,
  useDeleteConferenceSeries,
  useUpdateConferenceSeries,
} from '../../api/hooks';
import { Button, Checkbox, ConfirmModal, Input, Modal, PhiNotice, Select, Textarea } from '../ui';
import { ChangeSummary } from './ChangeSummary';
import { DatesEditor } from './DatesEditor';
import { TemplatePicker } from './TemplatePicker';
import { todayISO } from '../../lib/dates';
import { useForm } from '../../lib/useForm';
import { wordForms } from '../../lib/words';

const RECURRENCE = [
  { value: 'weekly', label: 'Every week, or every few weeks' },
  { value: 'monthly', label: 'Monthly, on a weekday' },
  { value: 'none', label: 'I pick the dates' },
];
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'].map(
  (label, value) => ({ value: String(value), label }),
);
const MONTH_WEEKS = [
  { value: '1', label: '1st' },
  { value: '2', label: '2nd' },
  { value: '3', label: '3rd' },
  { value: '4', label: '4th' },
  { value: '-1', label: 'Last' },
];

/**
 * The series form: details, rule, presenters, the two trainee switches,
 * hand-picked dates. `series` given means edit, otherwise new from `template`.
 * Changing the rule offers a preview first, as the contract asks.
 */
function SeriesForm({ series, template, onClose }) {
  const forms = wordForms();
  const navigate = useNavigate();
  const editing = Boolean(series);
  const from = series ?? template ?? {};
  const form = useForm({
    name: !editing && template.key === 'blank' ? '' : (from.name ?? ''),
    color: from.color ?? '#475569',
    description: from.description ?? '',
    start_time: (series?.start_time ?? '').slice(0, 5),
    location: series?.location ?? '',
    recurrence: from.recurrence ?? 'weekly',
    interval_weeks: String(from.interval_weeks ?? 1),
    weekday: series?.weekday == null ? '' : String(series.weekday),
    month_week: series?.month_week == null ? '' : String(series.month_week),
    start_date: series?.start_date ?? todayISO(), // hidden, and not sent, while there is no rule
    end_date: series?.end_date ?? '',
    presenters_per_session: String(from.presenters_per_session ?? 1),
    trainees_can_edit: from.trainees_can_edit ?? false,
    trainees_can_schedule: from.trainees_can_schedule ?? false,
    articles_enabled: from.articles_enabled ?? false,
    archived: series?.archived ?? false,
  });
  const [levels, setLevels] = useState(series?.eligible_levels ?? []);
  const [dates, setDates] = useState([]);
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  const create = useCreateConferenceSeries();
  const update = useUpdateConferenceSeries();
  const remove = useDeleteConferenceSeries();
  const addDates = useCreateConferenceSessions();
  const saving = editing ? update : create;
  const errors = saving.error?.fields ?? {};
  const v = form.values;
  const hand = dates.filter(Boolean);

  // The rule fields: changing one of these reschedules sessions, so preview first.
  const ruleChanged =
    !editing ||
    v.recurrence !== series.recurrence ||
    (v.recurrence === 'weekly' && Number(v.interval_weeks) !== series.interval_weeks) ||
    (v.weekday !== '' && Number(v.weekday) !== (series.weekday ?? -2)) ||
    (v.recurrence === 'monthly' && v.month_week !== '' && Number(v.month_week) !== (series.month_week ?? -2)) ||
    (v.recurrence !== 'none' &&
      (v.start_date !== (series.start_date ?? '') || v.end_date !== (series.end_date ?? '')));

  const fields = () => {
    const payload = {
      name: v.name.trim(),
      color: v.color,
      description: v.description.trim() || null,
      start_time: v.start_time || null,
      location: v.location.trim() || null,
      recurrence: v.recurrence,
      presenters_per_session: Number(v.presenters_per_session) || 0,
      eligible_levels: levels,
      trainees_can_edit: v.trainees_can_edit,
      trainees_can_schedule: v.trainees_can_schedule,
      articles_enabled: v.articles_enabled,
    };
    if (editing) payload.archived = v.archived;
    if (v.recurrence === 'none') return payload; // no rule: the dates of one do not matter
    payload.end_date = v.end_date || null; // null clears an old end date
    if (v.recurrence === 'weekly') {
      payload.interval_weeks = Number(v.interval_weeks) || 1;
      if (v.weekday !== '') payload.weekday = Number(v.weekday);
    }
    if (v.recurrence === 'monthly') {
      if (v.month_week !== '') payload.month_week = Number(v.month_week);
      if (v.weekday !== '') payload.weekday = Number(v.weekday);
    }
    if (v.start_date) payload.start_date = v.start_date;
    return payload;
  };

  const submit = () => {
    if (editing) {
      if (ruleChanged) update.mutate({ id: series.id, ...fields(), preview: true }, { onSuccess: setPreview });
      else save();
      return;
    }
    const payload = { template: template.key, ...fields() };
    if (hand.length) payload.dates = hand;
    create.mutate(payload, {
      onSuccess: (data) => (data.created.length ? setResult(data) : navigate(`/conferences/${data.series.id}`)),
    });
  };

  const save = () =>
    update.mutate(
      { id: series.id, ...fields() },
      {
        onSuccess: () => {
          // Dates typed but not added yet belong to what the chief just saved.
          if (hand.length) addDates.mutate({ series_id: series.id, dates: hand }, { onSuccess: onClose });
          else onClose();
        },
      },
    );

  if (result) {
    return (
      <Modal
        title={`${result.series.name} is ready`}
        onClose={onClose}
        footer={
          <>
            <Button onClick={onClose}>Close</Button>
            <Button variant="primary" onClick={() => navigate(`/conferences/${result.series.id}`)}>
              Open its page
            </Button>
          </>
        }
      >
        <ChangeSummary data={result} />
      </Modal>
    );
  }

  // Its own step, so that what is applied is always what was shown.
  if (preview) {
    return (
      <Modal
        title={`Check the changes · ${series.name}`}
        description="This is what saving would do. Nothing is saved yet."
        onClose={onClose}
        size="lg"
        footer={
          <>
            <Button onClick={() => setPreview(null)}>Back to editing</Button>
            <Button variant="primary" loading={update.isPending || addDates.isPending} onClick={save}>
              Apply changes
            </Button>
          </>
        }
      >
        <ChangeSummary data={preview} />
      </Modal>
    );
  }

  const footer = (
    <>
      {editing && (
        <Button variant="danger" icon={Trash2} className="mr-auto" onClick={() => setConfirmingDelete(true)}>
          Delete
        </Button>
      )}
      <Button onClick={onClose}>Cancel</Button>
      <Button type="submit" variant="primary" loading={saving.isPending || addDates.isPending} disabled={!v.name.trim()}>
        {editing ? (ruleChanged ? 'Preview changes' : 'Save changes') : 'Create conference'}
      </Button>
    </>
  );

  return (
    <>
      <Modal
        title={editing ? `Edit · ${series.name}` : `New conference · ${template.name}`}
        description={
          editing
            ? 'Changes to the rule are previewed before they touch any session.'
            : 'Check the details, then create it. You can change everything afterwards.'
        }
        onClose={onClose}
        onSubmit={submit}
        footer={footer}
        size="lg"
      >
        <PhiNotice />
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Name" required error={errors.name} {...form.field('name')} />
          <Input label="Color" type="color" hint="Shows on the calendar" {...form.field('color')} />
        </div>
        <Textarea label="Description" error={errors.description} {...form.field('description')} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Start time" type="time" hint="Empty means all day" error={errors.start_time} {...form.field('start_time')} />
          <Input label="Location" error={errors.location} {...form.field('location')} />
          <Select label="How often" options={RECURRENCE} error={errors.recurrence} {...form.field('recurrence')} />
          {v.recurrence === 'weekly' && (
            <Input label="Every how many weeks" type="number" min="1" max="12" error={errors.interval_weeks} {...form.field('interval_weeks')} />
          )}
          {v.recurrence !== 'none' && (
            <Select label="On which weekday" placeholder="Same as the start date" options={WEEKDAYS} error={errors.weekday} {...form.field('weekday')} />
          )}
          {v.recurrence === 'monthly' && (
            <Select label="Which one" placeholder="Same as the start date" options={MONTH_WEEKS} error={errors.month_week} {...form.field('month_week')} />
          )}
          {v.recurrence !== 'none' && (
            <>
              <Input
                label="Starts on"
                type="date"
                required
                hint="A past date also fills in history"
                error={errors.start_date}
                {...form.field('start_date')}
              />
              <Input
                label="Ends on (optional)"
                type="date"
                hint="Empty: it goes on, always about a year ahead"
                min={v.start_date || undefined}
                error={errors.end_date}
                {...form.field('end_date')}
              />
            </>
          )}
          <Input label="Presenters per session" type="number" min="0" max="10" error={errors.presenters_per_session} {...form.field('presenters_per_session')} />
        </div>

        <div>
          <span className="mb-1 block text-sm font-medium">Who may present</span>
          <div className="flex flex-wrap gap-1.5">
            {Array.from({ length: 10 }, (_, i) => i + 1).map((level) => (
              <button
                key={level}
                type="button"
                aria-pressed={levels.includes(level)}
                className={`rounded border px-2.5 py-1 text-xs touch:min-h-8 ${
                  levels.includes(level) ? 'border-accent bg-accent-soft text-accent' : 'border-line bg-raised text-muted'
                }`}
                onClick={() => setLevels(levels.includes(level) ? levels.filter((l) => l !== level) : [...levels, level])}
              >
                Level {level}
              </button>
            ))}
          </div>
          <p className="mt-1 text-xs text-muted">
            {levels.length
              ? `Suggestions only offer ${forms.many} at level ${[...levels].sort((a, b) => a - b).join(', ')}.`
              : 'None chosen: everyone may present.'}
          </p>
        </div>

        <Checkbox
          label={`${forms.Many} can edit topic and materials`}
          hint="They may fill in the topic, links and articles — nothing else."
          {...form.checkbox('trainees_can_edit')}
        />
        <Checkbox
          label={`${forms.Many} can schedule presenters and dates`}
          hint="Off by default: until you turn this on, only the chief moves conferences and picks presenters."
          {...form.checkbox('trainees_can_schedule')}
        />
        <Checkbox
          label="Uses articles from the library"
          hint="Adds a place on each session to choose an article, as in a journal club."
          {...form.checkbox('articles_enabled')}
        />
        {editing && (
          <Checkbox
            label="Archived"
            hint="Hides it from the menu, the calendar, Home and the feed, and stops new dates. Nothing is deleted; find it again under the calendar."
            {...form.checkbox('archived')}
          />
        )}

        {editing ? (
          <div>
            <DatesEditor dates={dates} onChange={setDates} label="Add dates by hand" />
            <p className="mt-1 text-xs text-muted">
              Extra sessions on dates the rule does not propose. Dates the conference already has are skipped.
            </p>
            <Button
              size="sm"
              className="mt-2"
              disabled={!hand.length}
              loading={addDates.isPending}
              onClick={() => addDates.mutate({ series_id: series.id, dates: hand }, { onSuccess: () => setDates([]) })}
            >
              Add {hand.length || ''} {hand.length === 1 ? 'date' : 'dates'}
            </Button>
          </div>
        ) : (
          <DatesEditor
            dates={dates}
            onChange={setDates}
            label={v.recurrence === 'none' ? 'Dates' : 'Extra dates (optional)'}
          />
        )}
      </Modal>

      {confirmingDelete && (
        <ConfirmModal
          title={`Delete ${series.name}?`}
          confirmLabel="Delete"
          loading={remove.isPending}
          onConfirm={() =>
            remove.mutate(series.id, {
              onSuccess: () => navigate('/conferences'), // its own page is gone
              onError: () => setConfirmingDelete(false), // the message says to archive it
            })
          }
          onClose={() => setConfirmingDelete(false)}
        >
          All its dates go with it. This only works while no session has a presenter, topic or link; after that,
          archive the conference instead.
        </ConfirmModal>
      )}
    </>
  );
}

/** New conference: pick a starting point, then check the details. (chief) */
export function NewSeriesModal({ onClose }) {
  const [template, setTemplate] = useState(null);
  if (!template) {
    return (
      <Modal
        title="New conference"
        description="Pick a starting point. You can change everything afterwards."
        onClose={onClose}
        size="lg"
      >
        <TemplatePicker onPick={setTemplate} />
      </Modal>
    );
  }
  return <SeriesForm template={template} onClose={onClose} />;
}

/** Edit an existing conference: details, rule, switches, archive, delete. (chief) */
export function EditSeriesModal({ series, onClose }) {
  return <SeriesForm series={series} onClose={onClose} />;
}