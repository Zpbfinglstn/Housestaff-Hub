import { useState } from 'react';
import { Pencil, Plus } from 'lucide-react';
import { useCreateShiftType, useGroups, useUpdateShiftType } from '../../api/hooks';
import { Badge, Button, Checkbox, IconButton, Input, Modal, PhiNotice, Select, ShiftDot } from '../ui';
import { freeColor } from '../../lib/colors';
import { formatDate, todayISO } from '../../lib/dates';
import { useForm } from '../../lib/useForm';

const DAY_CLASSES = [
  { value: 'weekday', label: 'Weekdays' },
  { value: 'weekend', label: 'Weekends' },
  { value: 'holiday', label: 'Holidays only' },
  { value: 'any', label: 'Any day' },
];
const LEVELS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];
const sameIds = (a, b) => a.length === b.length && [...a].sort().join() === [...b].sort().join();

/** One rule as a line of plain text: "from Sep 1, 2026: levels 1, 2 and the ICU team". */
function ruleText(rule, groups) {
  const parts = [];
  if (rule.levels.length) parts.push(`level ${rule.levels.join(', ')}`);
  if (rule.group_ids.length) {
    const names = rule.group_ids.map((id) => groups.find((g) => g.id === id)?.name ?? id);
    parts.push(names.join(', '));
  }
  const who = parts.length ? parts.join(' and ') : 'everybody';
  return `${rule.starts_on ? `From ${formatDate(rule.starts_on, { month: 'short', day: 'numeric', year: 'numeric' })}` : 'From the beginning'}: ${who}`;
}

/** Manage shift types: edit name/weight/colour/active/people/limits, or add a new one. */
export function ShiftTypesModal({ shiftTypes, onClose }) {
  const [editing, setEditing] = useState(null); // a type, or 'new'
  const groups = useGroups();

  return (
    <>
      <Modal
        title="Shift types"
        size="lg"
        onClose={onClose}
        footer={<Button variant="primary" onClick={onClose}>Done</Button>}
      >
        <p className="text-sm text-muted">
          Each kind of call, how many points it is worth and who may take it. Changing the points also changes past
          shifts. A type cannot be deleted; make it inactive instead.
        </p>
        <ul className="divide-y divide-line rounded-md border border-line">
          {shiftTypes.map((type) => (
            <li key={type.id} className="flex items-center gap-3 px-3 py-2">
              <ShiftDot color={type.color} />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium">{type.name}</span>
                <span className="block text-xs text-muted">
                  {type.weight} {type.weight === 1 ? 'point' : 'points'} ·{' '}
                  {DAY_CLASSES.find((d) => d.value === type.days)?.label.toLowerCase()}
                  {type.people_needed > 1 && ` · ${type.people_needed} people a day`}
                  {type.eligible_levels.length > 0 && ` · level ${type.eligible_levels.join(', ')}`}
                  {type.eligible_group_ids.length > 0 &&
                    ` · ${type.eligible_group_ids
                      .map((id) => (groups.data ?? []).find((g) => g.id === id)?.name ?? 'a group')
                      .join(', ')}`}
                  {' · in CSV files: '}
                  <code>{type.key}</code>
                </span>
              </span>
              {!type.active && <Badge tone="neutral">Inactive</Badge>}
              <IconButton icon={Pencil} label={`Edit ${type.name}`} onClick={() => setEditing(type)} />
            </li>
          ))}
        </ul>
        <Button icon={Plus} onClick={() => setEditing('new')}>
          Add shift type
        </Button>
      </Modal>
      {editing && (
        <ShiftTypeModal
          key={editing === 'new' ? 'new' : editing.id}
          type={editing === 'new' ? null : editing}
          groups={groups.data ?? []}
          shiftTypes={shiftTypes}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  );
}

/** The short name CSV files use: "ICU Night" becomes icu_night, or icu_night_2 if that is taken. */
function keyFor(name, taken) {
  const base =
    name
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^_+|_+$/g, '')
      .slice(0, 40) || 'shift';
  let key = base;
  for (let n = 2; taken.includes(key); n += 1) key = `${base}_${n}`;
  return key;
}

function ShiftTypeModal({ type, groups, shiftTypes, onClose }) {
  const form = useForm({
    name: type?.name ?? '',
    weight: type?.weight ?? 1,
    color: type ? type.color ?? '' : freeColor(shiftTypes),
    days: type?.days ?? 'any',
    active: type?.active ?? true,
    people_needed: type?.people_needed ?? 1,
    levels: type?.eligible_levels ?? [],
    groupIds: type?.eligible_group_ids ?? [],
    appliesFrom: todayISO(),
    alsoPast: false,
  });
  const create = useCreateShiftType({ onSuccess: onClose });
  const update = useUpdateShiftType({ onSuccess: onClose });
  const save = type ? update : create;
  const errors = save.error?.fields ?? {};
  const { levels, groupIds, appliesFrom, alsoPast } = form.values;
  const limitsChanged = !sameIds(levels, type?.eligible_levels ?? []) || !sameIds(groupIds, type?.eligible_group_ids ?? []);
  const dateChanged = alsoPast || appliesFrom !== todayISO();

  const toggle = (name, value, checked) =>
    form.set(name, checked ? [...form.values[name], value] : form.values[name].filter((v) => v !== value));

  const submit = () => {
    const values = form.payload();
    const weight = Number(values.weight);
    const needed = Number(values.people_needed);
    if (type) {
      // Send only what changed; color may be cleared to null. Limits go only
      // when they differ, so an untouched form never rewrites the rule history.
      const changes = {};
      if (values.name !== type.name) changes.name = values.name;
      if (weight !== type.weight) changes.weight = weight;
      if ((values.color || null) !== (type.color || null)) changes.color = values.color || null;
      if (values.days !== type.days) changes.days = values.days;
      if (values.active !== type.active) changes.active = values.active;
      if (needed !== type.people_needed) changes.people_needed = needed;
      if (limitsChanged) {
        changes.eligible_levels = [...levels].sort((a, b) => a - b);
        changes.eligible_group_ids = [...groupIds];
        changes.eligible_from = alsoPast ? null : appliesFrom;
      } else if (dateChanged) {
        // Same limits, new start: moves when the rule in force begins.
        changes.eligible_from = alsoPast ? null : appliesFrom;
      }
      save.mutate({ id: type.id, ...changes });
    } else {
      const { levels: _l, groupIds: _g, appliesFrom: _a, alsoPast: _p, ...rest } = values;
      save.mutate({
        ...rest,
        key: keyFor(values.name, shiftTypes.map((t) => t.key)),
        weight,
        color: values.color || null,
        people_needed: needed,
        eligible_levels: [...levels].sort((a, b) => a - b),
        eligible_group_ids: [...groupIds],
      });
    }
  };

  return (
    <Modal
      title={type ? `Edit ${type.name}` : 'Add shift type'}
      onClose={onClose}
      onSubmit={submit}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={save.isPending}>
            {type ? 'Save changes' : 'Add type'}
          </Button>
        </>
      }
    >
      <PhiNotice />
      <div className="grid gap-4 sm:grid-cols-2">
        <Input label="Name" required error={errors.name} hint='e.g. "Night float"' {...form.field('name')} />
        <Input
          label="Points"
          type="number"
          step="0.25"
          min="0.25"
          max="100"
          required
          error={errors.weight}
          hint="What one shift counts for. A weeknight is 1."
          {...form.field('weight')}
        />
        <Input
          label="Color"
          type="color"
          error={errors.color}
          hint="Marks the shift on the calendar"
          {...form.field('color')}
          value={form.values.color || '#94a3b8'} // a type may have no colour; the browser needs one to show
        />
        <Select label="Auto-fill days" options={DAY_CLASSES} {...form.field('days')} />
        <Input
          label="People needed a day"
          type="number"
          min="1"
          max="50"
          required
          error={errors.people_needed}
          hint="How many work this type each day"
          {...form.field('people_needed')}
        />
      </div>
      {type && <Checkbox label="Active" hint="Inactive types keep their history but are not offered." {...form.checkbox('active')} />}

      <fieldset className="rounded-md border border-line p-3">
        <legend className="px-1 text-sm font-medium">Who may take it</legend>
        <p className="mb-2 text-xs text-muted">
          Leave both empty for no limit. With both filled, someone needs one of the levels{' '}
          <em>and</em> one of the groups.
        </p>
        <p className="mb-1 text-xs font-medium text-muted">Training levels</p>
        <div className="flex flex-wrap gap-x-4">
          {LEVELS.map((level) => (
            <Checkbox
              key={level}
              label={String(level)}
              checked={levels.includes(level)}
              onChange={(e) => toggle('levels', level, e.target.checked)}
            />
          ))}
        </div>
        <p className="mb-1 mt-3 text-xs font-medium text-muted">Groups</p>
        {groups.length ? (
          <div className="flex flex-wrap gap-x-4">
            {groups.map((group) => (
              <Checkbox
                key={group.id}
                label={
                  <span className="flex items-center gap-1.5">
                    <ShiftDot color={group.color} /> {group.name}
                  </span>
                }
                checked={groupIds.includes(group.id)}
                onChange={(e) => toggle('groupIds', group.id, e.target.checked)}
              />
            ))}
          </div>
        ) : (
          <p className="text-xs text-muted">
            No groups yet. Make them under Settings → Groups, then come back.
          </p>
        )}
        {type && (limitsChanged || dateChanged) && (
          <div className="mt-3 grid gap-4 sm:grid-cols-2">
            <Input
              label="Applies from"
              type="date"
              disabled={alsoPast}
              hint={alsoPast ? undefined : 'A date ahead is fine: "from the start of the academic year".'}
              {...form.field('appliesFrom')}
            />
            <Checkbox
              label="Also to past shifts"
              hint="Past shifts keep counting for whoever could take them then."
              {...form.checkbox('alsoPast')}
            />
          </div>
        )}
        {type && (type.rules ?? []).length > 0 && (
          <div className="mt-3 border-t border-line pt-2">
            <p className="mb-1 text-xs font-medium text-muted">Rule history (read-only)</p>
            <ul className="space-y-0.5 text-xs text-muted">
              {type.rules.map((rule, i) => (
                <li key={i}>{ruleText(rule, groups)}</li>
              ))}
            </ul>
          </div>
        )}
      </fieldset>
      {save.error && !Object.keys(errors).length && (
        <p className="text-sm text-red-700 dark:text-red-400">{save.error.message}</p>
      )}
    </Modal>
  );
}