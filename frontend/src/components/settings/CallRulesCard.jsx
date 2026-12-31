/**
 * The chief's "Call rules" card on the Settings page (contract: api-v2.md).
 *
 * Checkbox rows come from the names in the uploaded rotation schedule, plus
 * free entry for names a file may spell differently. Each exempt rotation
 * says what it exempts: weekday call, and only if ticked, weekend and
 * holiday call. Nothing is exempt until the chief saves something.
 */
import { useEffect, useState } from 'react';
import { ClipboardList, Plus } from 'lucide-react';
import { useCallRules, useScheduleNames, useUpdateCallRules } from '../../api/hooks';
import { Badge, Button, Card, Checkbox, Input, PhiNotice, QueryState, Select } from '../ui';
import { useViewer } from '../../contexts/ViewerContext';
import { formatRange } from '../../lib/dates';
import { wordForms } from '../../lib/words';

const same = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();

function fromRules(rules) {
  return {
    exempt: rules.exempt_rotations.map((r) => ({
      name: r.name,
      weekdays: r.exempt_weekdays,
      weekends: r.exempt_weekends,
    })),
    sessions: [...rules.no_call_sessions],
    makeUp: rules.make_up_exempt_call,
    cap: String(rules.preference_day_cap),
    aliases: Object.fromEntries(rules.rotation_aliases.map((a) => [a.name, a.fellow_id])),
  };
}

/** What is sent to the server, in a fixed order so that two versions can be compared. */
function toRules(draft) {
  return {
    exempt_rotations: draft.exempt
      .filter((r) => r.weekdays || r.weekends) // both off is no rule: the server refuses it
      .map(({ name, weekdays, weekends }) => ({ name, exempt_weekdays: weekdays, exempt_weekends: weekends }))
      .sort((a, b) => a.name.localeCompare(b.name)),
    no_call_sessions: [...draft.sessions].sort(),
    make_up_exempt_call: draft.makeUp,
    preference_day_cap: Number(draft.cap),
    rotation_aliases: Object.entries(draft.aliases)
      .filter(([, fellowId]) => fellowId)
      .map(([name, fellow_id]) => ({ name, fellow_id }))
      .sort((a, b) => a.name.localeCompare(b.name)),
  };
}

/** The editable body; `draft` is initialised from the saved rules once. */
function RulesBody({ draft, setDraft, saved, names, save, fellows }) {
  const forms = wordForms();
  // Unticked names stay listed until the page is left, so a wrong click can be put right.
  const [extraSessions, setExtraSessions] = useState(draft.sessions);
  const [rotation, setRotation] = useState('');
  const [session, setSession] = useState('');
  const schedule = names.data ?? {};

  const rotationNames = [
    ...(schedule.rotations ?? []),
    ...draft.exempt.filter((r) => !(schedule.rotations ?? []).some((n) => same(n, r.name))).map((r) => r.name),
  ];
  const sessionNames = [
    ...(schedule.sessions ?? []),
    ...extraSessions.filter((s) => !(schedule.sessions ?? []).some((n) => same(n, s))),
  ];
  const aliasNames = [
    ...(schedule.unmatched_names ?? []),
    ...Object.keys(draft.aliases).filter((n) => !(schedule.unmatched_names ?? []).some((u) => same(u, n))),
  ];

  const setRule = (name, patch) =>
    setDraft((d) => {
      const known = d.exempt.some((r) => same(r.name, name));
      const exempt = known ? d.exempt : [...d.exempt, { name, weekdays: false, weekends: false }];
      return { ...d, exempt: exempt.map((r) => (same(r.name, name) ? { ...r, ...patch } : r)) };
    });

  const addRotation = () => {
    const name = rotation.trim();
    if (!name || rotationNames.some((n) => same(n, name))) return;
    // A new rule exempts weekday call by default; weekend call stays off.
    setDraft((d) => ({ ...d, exempt: [...d.exempt, { name, weekdays: true, weekends: false }] }));
    setRotation('');
  };

  const toggleSession = (name, checked) =>
    setDraft((d) => ({
      ...d,
      sessions: checked ? [...new Set([...d.sessions, name])] : d.sessions.filter((s) => !same(s, name)),
    }));

  const addSession = () => {
    const name = session.trim();
    if (!name) return;
    const listed = sessionNames.find((s) => same(s, name));
    if (!listed) setExtraSessions((current) => [...current, name]);
    if (!draft.sessions.some((s) => same(s, name)))
      setDraft((d) => ({ ...d, sessions: [...d.sessions, listed ?? name] }));
    setSession('');
  };

  // Fellows the file leaves out, unless a name chosen above is theirs.
  const missing = (schedule.fellows_not_in_schedule ?? []).filter(
    (f) => !Object.values(draft.aliases).includes(f.fellow_id),
  );

  const cap = Number(draft.cap);
  const capValid = Number.isInteger(cap) && cap >= 0 && cap <= 366;

  const changed = JSON.stringify(toRules(draft)) !== JSON.stringify(toRules(fromRules(saved)));
  const saveRules = () => save.mutate(toRules(draft), { onSuccess: (data) => setDraft(fromRules(data)) });

  const addForm = (value, setValue, placeholder, onSubmit, ariaLabel) => (
    <form
      className="mt-2 flex gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
    >
      <div className="flex-1">
        <Input aria-label={ariaLabel} placeholder={placeholder} value={value} onChange={(e) => setValue(e.target.value)} />
      </div>
      <Button icon={Plus} type="submit" disabled={!value.trim()}>
        Add
      </Button>
    </form>
  );

  return (
    <div className="space-y-5">
      <PhiNotice />
      <p className="text-sm text-muted">
        {schedule.has_schedule
          ? `The names below come from the uploaded rotation schedule (${formatRange(schedule.start_date, schedule.end_date)}).`
          : 'No rotation schedule is uploaded yet. Upload one on the Rotations page to choose from its names, or type them below.'}{' '}
        Auto-fill follows these rules. When you assign a shift by hand you only get a warning.
      </p>
      {schedule.rules_not_in_schedule?.length > 0 && (
        <p className="rounded-md border border-line bg-raised px-3 py-2 text-xs text-muted">
          <Badge tone="warning" className="mr-1.5">
            Not in schedule
          </Badge>
          The current file does not contain: {schedule.rules_not_in_schedule.join(', ')}. If the file spells it
          differently, tick the new spelling, otherwise the rule has no effect.
        </p>
      )}

      <section>
        <h3 className="mb-1 text-sm font-medium">Exempt rotations</h3>
        <p className="mb-2 text-xs text-muted">
          Tick the call that {forms.many} on this rotation do not take. Leave the weekend box off if weekend call is
          assigned separately from rotations. A weekend counts as part of the rotation of the weekday before it.
        </p>
        <div className="divide-y divide-line rounded-md border border-line">
          {!rotationNames.length && <p className="px-3 py-2 text-sm text-muted">No rotation names yet.</p>}
          {rotationNames.map((name) => {
            const rule = draft.exempt.find((r) => same(r.name, name));
            return (
              <div key={name} className="px-3 py-2">
                <p className="text-sm font-medium">{name}</p>
                <div className="sm:flex sm:gap-6">
                  <Checkbox
                    label="Weekday call"
                    checked={Boolean(rule?.weekdays)}
                    onChange={(e) => setRule(name, { weekdays: e.target.checked })}
                  />
                  <Checkbox
                    label="Weekend and holiday call"
                    checked={Boolean(rule?.weekends)}
                    onChange={(e) => setRule(name, { weekends: e.target.checked })}
                  />
                </div>
              </div>
            );
          })}
        </div>
        {addForm(rotation, setRotation, 'A rotation the file does not list', addRotation, 'Add a rotation name')}
      </section>

      <section>
        <h3 className="mb-1 text-sm font-medium">No-call sessions</h3>
        <p className="mb-2 text-xs text-muted">A {forms.one} with a ticked morning or afternoon entry, such as a clinic, gets no call that day.</p>
        <div className="grid gap-x-6 rounded-md border border-line px-3 py-1 sm:grid-cols-2 lg:grid-cols-3">
          {!sessionNames.length && <p className="py-2 text-sm text-muted">No session names yet.</p>}
          {sessionNames.map((name) => (
            <Checkbox
              key={name}
              label={name}
              checked={draft.sessions.some((s) => same(s, name))}
              onChange={(e) => toggleSession(name, e.target.checked)}
            />
          ))}
        </div>
        {addForm(session, setSession, 'A session the file does not list', addSession, 'Add a session name')}
      </section>

      <Checkbox
        label="Missed call is made up later"
        hint={`Off: ${forms.many} on an exempt rotation do fewer shifts over the year, and that counts as fair. On: they catch up afterwards, as after time off.`}
        checked={draft.makeUp}
        onChange={(e) => setDraft((d) => ({ ...d, makeUp: e.target.checked }))}
      />

      <section className="max-w-xs">
        <h3 className="mb-1 text-sm font-medium">Limit on rather-not dates</h3>
        <Input
          label={`Days per ${forms.one}, per academic year`}
          type="number"
          min="0"
          max="366"
          value={draft.cap}
          error={capValid ? undefined : 'A whole number from 0 to 366.'}
          hint="0 turns rather-not dates off."
          onChange={(e) => setDraft((d) => ({ ...d, cap: e.target.value }))}
        />
      </section>

      {aliasNames.length > 0 && (
        <section>
          <h3 className="mb-1 text-sm font-medium">Names that match no {forms.one}</h3>
          <p className="mb-2 text-xs text-muted">
            The schedule file spells these differently from the People page. Choose who each one is, so that the rules
            reach them.
          </p>
          <div className="grid gap-4 sm:grid-cols-2">
            {aliasNames.map((name) => (
              <Select
                key={name}
                label={name}
                placeholder="Not matched"
                options={fellows.map((f) => ({ value: f.id, label: f.name }))}
                value={draft.aliases[name] ?? ''}
                onChange={(e) =>
                  setDraft((d) => ({ ...d, aliases: { ...d.aliases, [name]: e.target.value } }))
                }
              />
            ))}
          </div>
        </section>
      )}

      {schedule.has_schedule && missing.length > 0 && (
        <p className="text-xs text-muted">
          Not in the schedule file: {missing.map((f) => f.name).join(', ')}. No rotation rule reaches them.
        </p>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" loading={save.isPending} disabled={!capValid || !changed} onClick={saveRules}>
          Save rules
        </Button>
        {changed && <span className="text-sm text-muted">You have unsaved changes.</span>}
      </div>
    </div>
  );
}

export function CallRulesCard() {
  const { fellows } = useViewer();
  const rules = useCallRules();
  const names = useScheduleNames();
  const save = useUpdateCallRules();
  const [draft, setDraft] = useState(null);

  useEffect(() => {
    if (rules.data && !draft) setDraft(fromRules(rules.data));
  }, [rules.data, draft]);

  return (
    <Card title="Call rules" icon={ClipboardList}>
      <QueryState query={rules}>
        {(saved) =>
          draft && (
            <RulesBody draft={draft} setDraft={setDraft} saved={saved} names={names} save={save} fellows={fellows} />
          )
        }
      </QueryState>
    </Card>
  );
}