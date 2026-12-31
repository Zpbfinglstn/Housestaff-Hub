import { useAuth } from '../../contexts/AuthContext';
import { useConferenceSeries, useCreateConferenceSessions } from '../../api/hooks';
import { Button, Input, Modal, PhiNotice, Select, Textarea } from '../ui';
import { todayISO } from '../../lib/dates';
import { useForm } from '../../lib/useForm';

const ONE_OFF_KINDS = [
  { value: 'meeting', label: 'Meeting' },
  { value: 'deadline', label: 'Deadline' },
  { value: 'other', label: 'Other' },
];

/**
 * The add-session form: a date in one conference series, or — for the chief —
 * a plain calendar entry with a kind. A trainee only gets series that allow
 * scheduling, and one-offs stay chief-only (the server would refuse them).
 * Time and place stay empty to take the series' defaults. The server refuses
 * the same date twice; the refusal arrives as a toast and the form keeps its
 * content.
 */
export function AddSessionModal({ date, seriesId, onClose }) {
  const { isChief, personId, personName } = useAuth();
  const { data: allSeries = [] } = useConferenceSeries();
  const series = isChief ? allSeries : allSeries.filter((s) => s.trainees_can_schedule);
  const form = useForm({
    series_id: seriesId ?? (!isChief && series.length === 1 ? series[0].id : ''),
    kind: 'meeting',
    title: '',
    date: date ?? todayISO(),
    start_time: '',
    location: '',
    note: '',
  });
  const create = useCreateConferenceSessions({ onSuccess: onClose });
  const errors = create.error?.fields ?? {};
  const oneOff = !form.values.series_id;
  // Time, place and note are the chief's; the topic needs the series' own switch.
  const canTopic = isChief || Boolean(series.find((s) => s.id === form.values.series_id)?.trainees_can_edit);
  const canDetails = isChief;

  const submit = () => {
    const values = form.values;
    const payload = { dates: [values.date] };
    if (values.series_id) payload.series_id = values.series_id;
    else payload.kind = values.kind;
    // Empty time and place: leave them out so the series' defaults apply.
    // With an own login a trainee may only add a session they present.
    if (!isChief && personId) payload.presenters = [{ fellow_id: personId }];
    if (canTopic && values.title.trim()) payload.title = values.title.trim();
    if (values.start_time) payload.start_time = values.start_time;
    if (values.location.trim()) payload.location = values.location.trim();
    if (values.note.trim()) payload.note = values.note.trim();
    create.mutate(payload);
  };

  return (
    <Modal
      title="Add a session"
      onClose={onClose}
      onSubmit={submit}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            type="submit"
            variant="primary"
            loading={create.isPending}
            disabled={!form.values.date || (oneOff && (!isChief || !form.values.title.trim()))}
          >
            Add session
          </Button>
        </>
      }
    >
      <PhiNotice />
      <div className="grid gap-4 sm:grid-cols-2">
        <Select
          label="Conference"
          placeholder={isChief ? 'One-off entry' : 'Choose a conference'}
          options={series.map((s) => ({ value: s.id, label: s.name }))}
          {...form.field('series_id')}
        />
        {oneOff && isChief && <Select label="Kind" options={ONE_OFF_KINDS} {...form.field('kind')} />}
        <Input label="Date" type="date" required error={errors.date} {...form.field('date')} />
        {canDetails && (
          <Input
            label="Start time"
            type="time"
            hint={oneOff ? 'Empty means all day' : "Empty takes the conference's time"}
            {...form.field('start_time')}
          />
        )}
      </div>
      {!isChief && personId && (
        <p className="text-sm text-muted">{personName} is put down as the presenter.</p>
      )}
      {canTopic && (
        <Input
          label={oneOff ? 'Title' : 'Topic'}
          required={oneOff}
          error={errors.title}
          hint={oneOff ? undefined : 'Can be filled in later'}
          {...form.field('title')}
        />
      )}
      {canDetails && (
        <>
          <Input
            label="Location"
            error={errors.location}
            hint={oneOff ? undefined : "Empty takes the conference's place"}
            {...form.field('location')}
          />
          <Textarea label="Note" error={errors.note} {...form.field('note')} />
        </>
      )}
    </Modal>
  );
}