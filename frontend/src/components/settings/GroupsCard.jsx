/**
 * The chief's "Trainee groups" card on the Settings page (contract: api-pools.md).
 * A group is named people: by training level, by hand, or both, with optional
 * membership dates. Below the list, "Check the set-up" shows who may take each
 * shift type today, straight from /api/call/pools.
 */
import { useState } from 'react';
import { Pencil, Plus, Trash2, Users } from 'lucide-react';
import { useCreateGroup, useDeleteGroup, useGroups, usePools, useShiftTypes, useUpdateGroup } from '../../api/hooks';
import { Badge, Button, Card, Checkbox, ConfirmModal, IconButton, Input, Modal, PhiNotice, QueryState, ShiftDot } from '../ui';
import { useViewer } from '../../contexts/ViewerContext';
import { freeColor } from '../../lib/colors';
import { todayISO } from '../../lib/dates';
import { wordForms } from '../../lib/words';

const LEVELS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];

/** One group row in the list. */
function GroupRow({ group, types, onEdit, onDelete }) {
  const using = types.filter((t) => group.shift_type_keys.includes(t.key));
  return (
    <li className="flex items-center gap-3 px-4 py-2.5">
      <ShiftDot color={group.color} />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium">{group.name}</span>
        <span className="block text-xs text-muted">
          {group.fellow_ids.length} {group.fellow_ids.length === 1 ? 'person' : 'people'} today
          {group.levels.length > 0 && ` · level ${group.levels.join(', ')}`}
          {using.length > 0 && ` · used by ${using.map((t) => t.name).join(', ')}`}
        </span>
      </span>
      <IconButton icon={Pencil} label={`Edit ${group.name}`} onClick={() => onEdit(group)} />
      <IconButton icon={Trash2} label={`Delete ${group.name}`} danger onClick={() => onDelete(group)} />
    </li>
  );
}

/** Add/edit a group: name, colour, levels, members with search and dates. */
function GroupModal({ group, groups, onClose }) {
  const { fellows } = useViewer();
  const [name, setName] = useState(group?.name ?? '');
  const [color, setColor] = useState(group?.color ?? freeColor(groups));
  const [levels, setLevels] = useState(group?.levels ?? []);
  // One row per member; `limited` puts the membership behind dates.
  const [members, setMembers] = useState(
    (group?.members ?? []).map((m) => ({
      fellow_id: m.fellow_id,
      limited: Boolean(m.start_date || m.end_date),
      start_date: m.start_date ?? '',
      end_date: m.end_date ?? '',
    })),
  );
  const [search, setSearch] = useState('');
  const create = useCreateGroup({ onSuccess: onClose });
  const update = useUpdateGroup({ onSuccess: onClose });
  const save = group ? update : create;
  const errors = save.error?.fields ?? {};
  // A group shift types already use: a new member starts today, not from the beginning.
  const used = (group?.shift_type_keys ?? []).length > 0;

  const toggle = (fellowId, checked) => {
    setMembers((current) =>
      checked
        ? [...current, { fellow_id: fellowId, limited: used, start_date: used ? todayISO() : '', end_date: '' }]
        : current.filter((m) => m.fellow_id !== fellowId),
    );
  };
  const patch = (fellowId, changes) =>
    setMembers((current) => current.map((m) => (m.fellow_id === fellowId ? { ...m, ...changes } : m)));

  const submit = () => {
    const payload = {
      name: name.trim(),
      color: color || null,
      levels: [...levels].sort((a, b) => a - b),
      members: members.map((m) => ({
        fellow_id: m.fellow_id,
        start_date: m.limited ? m.start_date || null : null,
        end_date: m.limited ? m.end_date || null : null,
      })),
    };
    save.mutate(group ? { id: group.id, ...payload } : payload);
  };

  const shown = fellows.filter((f) => f.name.toLowerCase().includes(search.toLowerCase()));
  return (
    <Modal
      title={group ? `Edit ${group.name}` : 'Add a group'}
      size="lg"
      onClose={onClose}
      onSubmit={submit}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={save.isPending} disabled={!name.trim()}>
            {group ? 'Save changes' : 'Add group'}
          </Button>
        </>
      }
    >
      <PhiNotice />
      <div className="grid gap-4 sm:grid-cols-2">
        <Input label="Name" required error={errors.name} hint='e.g. "ICU team"' value={name} onChange={(e) => setName(e.target.value)} />
        <Input
          label="Color"
          type="color"
          error={errors.color}
          hint="Marks the group on the calendar"
          value={color || '#94a3b8'}
          onChange={(e) => setColor(e.target.value)}
        />
      </div>
      <fieldset>
        <legend className="mb-1 text-sm font-medium">Levels</legend>
        <p className="mb-1 text-xs text-muted">Everybody at one of these training levels belongs, and moves up at the start of each academic year.</p>
        <div className="flex flex-wrap gap-x-4">
          {LEVELS.map((level) => (
            <Checkbox
              key={level}
              label={String(level)}
              checked={levels.includes(level)}
              onChange={(e) =>
                setLevels((current) => (e.target.checked ? [...current, level] : current.filter((l) => l !== level)))
              }
            />
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="mb-1 text-sm font-medium">Members</legend>
        <Input aria-label="Search people" placeholder="Search names" value={search} onChange={(e) => setSearch(e.target.value)} />
        <div className="mt-2 max-h-44 divide-y divide-line overflow-y-auto rounded-md border border-line">
          {shown.map((f) => (
            <div key={f.id} className="px-2">
              <Checkbox
                label={f.name}
                checked={members.some((m) => m.fellow_id === f.id)}
                onChange={(e) => toggle(f.id, e.target.checked)}
              />
            </div>
          ))}
          {!shown.length && <p className="px-3 py-2 text-sm text-muted">Nobody matches.</p>}
        </div>
        {members.length > 0 && (
          <ul className="mt-2 space-y-2">
            {members.map((m) => {
              const person = fellows.find((f) => f.id === m.fellow_id);
              return (
                <li key={m.fellow_id} className="rounded-md border border-line px-3 py-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium">{person?.name ?? m.fellow_id}</span>
                    <Checkbox
                      label="Only for a time"
                      checked={m.limited}
                      onChange={(e) => patch(m.fellow_id, { limited: e.target.checked })}
                    />
                  </div>
                  {m.limited && (
                    <div className="mt-1 grid gap-2 sm:grid-cols-2">
                      <Input label="From" type="date" value={m.start_date} onChange={(e) => patch(m.fellow_id, { start_date: e.target.value })} />
                      <Input label="To" type="date" value={m.end_date} onChange={(e) => patch(m.fellow_id, { end_date: e.target.value })} />
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {used && (
          <p className="mt-2 text-xs text-muted">
            Shift types use this group. When somebody leaves during the year, set an end date — do not untick them:
            that says they were never on the team, and everybody&apos;s fair share for the past changes.
          </p>
        )}
      </fieldset>
      {save.error && !Object.keys(errors).length && <p className="text-sm text-red-700 dark:text-red-400">{save.error.message}</p>}
    </Modal>
  );
}

/** Who may take each active shift type today, from /pools. */
function PoolCheck() {
  const pools = usePools();
  const types = useShiftTypes();
  return (
    <Card title="Check the set-up" icon={Users} className="mt-4">
      <QueryState query={pools}>
        {(data) => {
          const nameOf = (id) => data.people.find((p) => p.fellow_id === id)?.name ?? id;
          return (
            <div className="space-y-3">
              <ul className="divide-y divide-line rounded-md border border-line">
                {(types.data ?? []).filter((t) => t.active).map((type) => {
                  const pool = data.shift_types.find((s) => s.shift_type_id === type.id);
                  if (!pool) return null;
                  return (
                    <li key={type.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
                      <ShiftDot color={type.color} />
                      <span className="font-medium">{type.name}</span>
                      <span className="text-muted">
                        {pool.fellow_ids.length} of {data.people.length} can take it
                        {pool.limited && ' (limited)'}
                      </span>
                      {pool.too_few && <Badge tone="warning">Too few for one day</Badge>}
                    </li>
                  );
                })}
              </ul>
              {data.without_shift_type.length > 0 && (
                <p className="text-xs text-muted">
                  Can take none of the active types: {data.without_shift_type.map(nameOf).join(', ')}. Often a missing
                  training level on the People page.
                </p>
              )}
            </div>
          );
        }}
      </QueryState>
    </Card>
  );
}

export function GroupsCard() {
  const groups = useGroups();
  const types = useShiftTypes();
  const [editing, setEditing] = useState(null); // a group, or 'new'
  const [deleting, setDeleting] = useState(null);
  const remove = useDeleteGroup({ onSuccess: () => setDeleting(null) });

  return (
    <>
      <Card
        title={`${wordForms().One} groups`}
        icon={Users}
        flush
        actions={
          <Button size="sm" icon={Plus} onClick={() => setEditing('new')}>
            Add group
          </Button>
        }
      >
        <QueryState query={groups}>
          {(rows) =>
            rows.length ? (
              <ul className="divide-y divide-line">
                {rows.map((group) => (
                  <GroupRow
                    key={group.id}
                    group={group}
                    types={types.data ?? []}
                    onEdit={setEditing}
                    onDelete={setDeleting}
                  />
                ))}
              </ul>
            ) : (
              <p className="px-4 py-6 text-center text-sm text-muted">
                No groups yet. A group names people — by training level, by hand, or both — so a shift type can be
                limited to them. Nothing changes until a shift type uses one.
              </p>
            )
          }
        </QueryState>
      </Card>
      <PoolCheck />
      {editing && (
        <GroupModal key={editing === 'new' ? 'new' : editing.id} group={editing === 'new' ? null : editing} groups={groups.data ?? []} onClose={() => setEditing(null)} />
      )}
      {deleting && (
        <ConfirmModal
          title={`Delete ${deleting.name}?`}
          loading={remove.isPending}
          onConfirm={() => remove.mutate(deleting.id)}
          onClose={() => setDeleting(null)}
        >
          The group is removed. Shift types that name it refuse the deletion, and say why.
        </ConfirmModal>
      )}
    </>
  );
}