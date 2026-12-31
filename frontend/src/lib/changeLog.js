/**
 * Turns audit entries into sentences a chief can read: no record ids, no column
 * names. `people` and `shiftTypes` map ids to names. An id that is not found
 * belongs to somebody deleted since and is never printed.
 */
import { formatDate, formatRange, formatTimestamp } from './dates';
import { formatSize } from './files';
import { labelFor, personRoles } from './labels';
import { uploaderName, wordForms } from './words';

export const ENTITY_LABELS = {
  account: 'Own login',
  ai_assist: 'AI Assist',
  announcement: 'Announcement',
  article: 'Article',
  article_label: 'Article label',
  article_summary: 'AI summary',
  auth: 'Sign-in',
  autofill_run: 'Auto-fill',
  backup: 'Backup download',
  backup_week: 'Weekly backup',
  call_month: 'Draft or published month',
  call_preference: 'Rather-not dates',
  call_rules: 'Call rules',
  call_shift: 'Call shift',
  conference_push: 'Conference pushed back',
  conference_series: 'Conference',
  conference_session: 'Conference session',
  document: 'Document',
  document_folder: 'Document folder',
  event: 'Event',
  feed_token: 'Calendar link',
  fellow: 'Person',
  holiday: 'Holiday',
  label: 'Label',
  payback: 'Payback',
  presentation: 'Presentation',
  project: 'Project',
  resource: 'Link',
  rotation: 'Rotation schedule',
  setting: 'Setting',
  shift_type: 'Shift type',
  swap_request: 'Swap request',
  task: 'Task',
  time_off: 'Time off',
  trainee_group: 'Group',
  upload: 'Upload',
};

/** Who did it, when no own login says the name: the role in the program's words. */
export function roleLabel(role) {
  if (role === 'fellow') return wordForms().One;
  return { chief: 'Chief', system: 'The app', anonymous: 'Not signed in' }[role] ?? role;
}

const FIELD_LABELS = {
  acknowledged: 'confirmed to hold no protected patient information',
  check: 'patient-information check',
  file_count: 'files deleted with it',
  folder: 'place',
  folder_count: 'folders deleted with it',
  found: 'warning about',
  size_bytes: 'size',
  uploaded_by: 'uploaded by',
  articles_enabled: 'uses library articles',
  base_url: 'address',
  enabled: 'switched on',
  extra_instructions: 'extra instructions',
  key_replaced: 'new key entered',
  key_saved: 'key saved',
  max_article_chars: 'longest article text',
  max_output_tokens: 'longest answer',
  timeout_seconds: 'longest wait in seconds',
  covered_type_name: 'shift type',
  creditor_fellow_id: 'is owed',
  credit_fellow_id: 'counts for',
  debtor_fellow_id: 'owes a shift',
  decided_at: 'decision time',
  eligible_levels: 'training levels',
  exempt_rotations: 'exempt rotations',
  fellow_id: (forms) => forms.one,
  from_fellow_id: (forms) => `previous ${forms.one}`,
  interval_weeks: 'weeks between sessions',
  make_up_exempt_call: 'missed call is made up later',
  month_week: 'week of the month',
  no_call_sessions: 'no-call sessions',
  people_needed: 'people needed a day',
  preference_day_cap: 'limit on rather-not dates',
  presenter_fellow_id: 'presenter',
  rules: 'who may take it',
  rotation_aliases: 'names matched by hand',
  settled_at: 'settled',
  shift_count: 'shifts',
  shift_type_id: 'shift type',
  skipped_dates: 'dates removed by hand',
  to_fellow_id: (forms) => `new ${forms.one}`,
  trainees_can_edit: (forms) => `${forms.many} can edit topic and materials`,
  trainees_can_schedule: (forms) => `${forms.many} can schedule presenters and dates`,
  undone_at: 'undone',
};
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const MONTH_WEEKS = { 1: 'first', 2: 'second', 3: 'third', 4: 'fourth', '-1': 'last' };
const SETTING_LABELS = {
  academic_year_start_month: 'Academic year start month',
  ai_labeling_enabled: 'Label new articles automatically',
  ai_trainee_summaries: (forms) => `${forms.Many} may create AI summaries`,
  backup_enabled: 'Weekly backup',
  demo_mode_button: 'Show the Demo Mode button',
  final_training_level: 'Final training level',
  max_storage_mb: 'Total storage for uploads (MB)',
  max_upload_mb: 'Largest file (MB)',
  program_name: 'Program name',
  shared_fellow_login: (forms) => `Shared ${forms.one} login`,
  time_zone: 'Time zone',
  trainee_document_uploads: (forms) => `Let ${forms.many} upload documents`,
  trainee_word: 'What trainees are called',
};
const FILE_CHECKS = {
  clear: 'nothing found',
  partial: 'nothing found, but only partly readable',
  unchecked: 'could not be read',
  flagged: 'something was found',
};
const FILE_STATUSES = { held: 'waiting for a decision', ready: 'visible to everyone' };
const SOURCES = { autofill: 'auto-fill', fill: 'shared evenly', import: 'CSV import', 'seed-demo': 'demo data' };

export const fieldLabel = (key) => {
  const label = FIELD_LABELS[key];
  if (typeof label === 'function') return label(wordForms());
  return label ?? key.replace(/_id$/, '').replace(/_/g, ' ');
};

const settingLabel = (key) => {
  const label = SETTING_LABELS[key];
  if (typeof label === 'function') return label(wordForms());
  return label ?? fieldLabel(key);
};

const isPlain = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const same = (a, b) => a === b || JSON.stringify(a) === JSON.stringify(b);
const isFellowKey = (key) => key === 'fellow_id' || key.endsWith('_fellow_id');
const HIDDEN = new Set([
  'id', 'key', 'created_at', 'updated_at', 'covered_type_key', 'reason_from', 'reason_to', 'schedule_json', 'shifts_json',
]);
/** Bookkeeping columns and internal record ids say nothing to a chief. */
const isNoise = (key) => HIDDEN.has(key) || (key.endsWith('_id') && key !== 'shift_type_id' && !isFellowKey(key));

const isDate = (value) => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);
const longDate = (iso) => formatDate(iso, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });
const plural = (count, noun) =>
  count === 1 ? `1 ${noun}` : `${count} ${noun === 'person' ? 'people' : `${noun}s`}`;
const lower = (text) => (/^[A-Z][a-z]/.test(text) ? text[0].toLowerCase() + text.slice(1) : text);

/** The fields whose values differ; for create/delete the whole side. Null for list replaces. */
export function changedFields({ before, after }) {
  if (isPlain(before) && isPlain(after)) {
    const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])];
    return keys
      .filter((key) => !isNoise(key) && !same(before[key], after[key]))
      .map((key) => ({ key, before: before[key], after: after[key] }));
  }
  const oneSide = (values, side) =>
    Object.keys(values)
      .filter((key) => !isNoise(key) && values[key] !== null && values[key] !== '')
      .map((key) => ({ key, [side]: values[key] }));
  if (isPlain(after)) return oneSide(after, 'after');
  if (isPlain(before)) return oneSide(before, 'before');
  return null;
}

/** One entry of a list: a shift, a holiday, a rule. */
function showItem(item, names) {
  if (!isPlain(item)) return String(item);
  if ('exempt_weekdays' in item) {
    const kinds = [item.exempt_weekdays && 'weekday', item.exempt_weekends && 'weekend and holiday'].filter(Boolean);
    return `${item.name} (${kinds.join(', ')} call)`;
  }
  if ('starts_on' in item && 'levels' in item) {
    // One limit of a shift type; a group is only known by its id here.
    const who = [item.levels.length && `level ${item.levels.join(', ')}`, item.group_ids?.length && 'chosen groups'];
    const since = item.starts_on ? `from ${longDate(item.starts_on)}` : 'from the beginning';
    return `${since}: ${who.filter(Boolean).join(' and ') || 'everybody'}`;
  }
  if ('fellow_id' in item && 'start_date' in item) {
    const dates = [item.start_date && `from ${formatDate(item.start_date)}`, item.end_date && `until ${formatDate(item.end_date)}`];
    return [person(item.fellow_id, names), ...dates].filter(Boolean).join(' ');
  }
  if ('fellow_id' in item && item.name) return `${item.name} = ${person(item.fellow_id, names)}`;
  if (item.from && item.to) {
    const who = (item.presenters ?? []).map((presenter) => showItem(presenter, names)).join(', ');
    return `${who || item.title || 'session'}: ${formatDate(item.from)} → ${formatDate(item.to)}`;
  }
  return [
    item.date && formatDate(item.date),
    item.week_start && `week of ${formatDate(item.week_start)}`,
    item.name ?? item.title,
    item.shift_type_id && names.shiftTypes[item.shift_type_id],
    item.fellow_id && person(item.fellow_id, names),
  ]
    .filter(Boolean)
    .join(' ');
}

const person = (id, names) => names.people[id] ?? 'somebody no longer listed';

/** One value for the detail list. */
export function showValue(value, key, names) {
  if (value === undefined || value === null || value === '') return '–';
  if (isFellowKey(key)) return person(value, names);
  if (key === 'shift_type_id') return names.shiftTypes[value] ?? 'a shift type no longer listed';
  if (key === 'source') return SOURCES[value] ?? String(value);
  if (key === 'role') return value === 'chief' ? 'Chief' : labelFor(personRoles(), value).label;
  if (key === 'value' && value === 'fellow') return 'Fellow'; // the setting, not a role
  if (key === 'weekday') return WEEKDAYS[value] ?? String(value);
  if (key === 'month_week') return MONTH_WEEKS[value] ?? String(value);
  if (key === 'eligible_levels') return value.length ? value.join(', ') : 'everyone';
  if (key === 'size_bytes') return formatSize(value);
  if (key === 'uploaded_by') return uploader(value);
  if (key === 'check') return FILE_CHECKS[value] ?? String(value);
  if (key === 'status' && FILE_STATUSES[value]) return FILE_STATUSES[value];
  if (key.endsWith('_at')) return formatTimestamp(value);
  if (typeof value === 'boolean') return value ? 'yes' : 'no';
  if (value === 'true' || value === 'false') return value === 'true' ? 'on' : 'off';
  if (isDate(value)) return longDate(value);
  if (/^[a-z]+(_[a-z]+)+$/.test(value)) return value.replace(/_/g, ' '); // case_report, in_pool
  if (Array.isArray(value)) {
    if (!value.length) return 'none';
    const shown = value.slice(0, 40).map((item) => showItem(item, names)).filter(Boolean);
    return `${shown.join('; ')}${value.length > 40 ? `; and ${value.length - 40} more` : ''}`;
  }
  if (isPlain(value)) return showItem(value, names) || 'changed';
  return String(value);
}

const range = (row) => formatRange(row.start_date, row.end_date);
const monthName = (row) =>
  formatDate(`${row.year}-${String(row.month).padStart(2, '0')}-01`, { month: 'long', year: 'numeric' });

/** `uploaded_by` is only there for trainees: a name, or 'fellow' behind the shared login. */
const uploader = (value) => uploaderName({ role: 'fellow', name: value === 'fellow' ? null : value });

/** A file or folder that was renamed, moved or both. */
function changedPlace(before, row, noun) {
  const renamed = before.name !== row.name && `Renamed the ${noun} “${before.name}” to “${row.name}”`;
  if (before.folder === row.folder) return renamed || `Changed the ${noun} “${row.name}”`;
  const moved = `moved it from ${before.folder} to ${row.folder}`;
  return renamed ? `${renamed} and ${moved}` : `Moved the ${noun} “${row.name}” from ${before.folder} to ${row.folder}`;
}

/** Sentences for the call records, which are clearer than "Changed status". */
const SENTENCES = {
  ai_assist: (entry, row) => {
    if (entry.action === 'delete') return 'Removed the AI Assist setup and its key';
    if (entry.action === 'create') return row.enabled ? 'Set up AI Assist' : 'Switched AI Assist off';
    const changed = changedFields(entry) ?? [];
    if (changed.some((f) => f.key === 'enabled')) return `Switched AI Assist ${row.enabled ? 'on' : 'off'}`;
    return `Changed AI Assist: ${changed.map((f) => fieldLabel(f.key)).join(', ') || 'saved without a change'}`;
  },
  article_summary: ({ action }, row) => {
    const verb = action === 'delete' ? 'Deleted' : action === 'create' ? 'Created' : 'Renewed';
    return `${verb} an AI summary of the ${row.kind === 'article' ? 'article' : 'abstract'} — ${row.title}`;
  },
  autofill_run: ({ action }, row) =>
    action === 'create' ? `Auto-filled ${range(row)} (${plural(row.shift_count, 'shift')})` : `Undid the auto-fill for ${range(row)}`,
  backup: ({ action }, row) =>
    ({
      refused: 'Entered a wrong password to download a backup',
      start: 'Started downloading a backup of everything',
      download: `Finished downloading a backup of everything (${formatSize(row.size_bytes ?? 0)})`,
    })[action],
  backup_week: ({ action }, row, names) =>
    `${action === 'delete' ? 'Cleared' : 'Assigned'} weekly backup — ${person(row.fellow_id, names)}, week of ${formatDate(row.week_start)}`,
  call_month: (_, row) =>
    row.status === 'draft'
      ? `Hid ${monthName(row)} from ${wordForms().many} as a draft`
      : `Published ${monthName(row)}`,
  call_preference: ({ action }, row, names) =>
    `${action === 'delete' ? 'Removed' : 'Added'} rather-not dates — ${person(row.fellow_id, names)}, ${range(row)}`,
  conference_push: (_, row) => {
    if (row.undone) return `Undid pushing back ${row.conference} of ${formatDate(row.from_date)}`;
    const what = row.new_date ? `Moved ${row.conference} of` : `Cancelled ${row.conference} on`;
    return `${what} ${formatDate(row.from_date)} and pushed back ${plural(row.moved.length, 'session')}`;
  },
  conference_session: (entry, row) => {
    if (row.presenters_assigned) return `Assigned ${plural(row.presenters_assigned, 'presenter')} — ${row.conference}`;
    const name = row.conference ?? row.title ?? 'calendar entry';
    const where = ` — ${name}, ${formatDate(row.date)}`;
    if (entry.action === 'create') return `Added a session${where}`;
    if (entry.action === 'delete') return `Removed a session${where}`;
    const changed = changedFields(entry) ?? [];
    if (changed.some((f) => f.key === 'status')) {
      return `${row.status === 'cancelled' ? 'Cancelled' : 'Restored'} a session${where}`;
    }
    if (changed.length === 1 && changed[0].key === 'date') {
      return `Moved a session — ${name}, ${formatDate(changed[0].before)} → ${formatDate(row.date)}`;
    }
    return `Changed ${changed.map((f) => fieldLabel(f.key)).join(', ') || 'a session'}${where}`;
  },
  document: (entry, row) => {
    const { action, actor_role: role, before } = entry;
    const file = `“${row.name}”`;
    if (action === 'create') {
      const said = `Uploaded ${file} to ${row.folder}, confirming it has no protected patient information`;
      const held = row.uploaded_by ? 'Held for the chief' : 'Held';
      return row.status === 'held' ? `${said}. ${held} after a warning: ${row.found.join(', ')}` : said;
    }
    const from = row.uploaded_by ? `, uploaded by ${uploader(row.uploaded_by)}` : '';
    if (action === 'override') {
      const did = from ? `Allowed ${file}${from},` : `Uploaded ${file} anyway,`;
      return `${did} after a warning: ${row.found.join(', ')}`;
    }
    if (action === 'delete' && row.status === 'held') {
      if (role === 'system') return `Deleted ${file}${from}: nobody decided about its warning`;
      return from ? `Refused and deleted ${file}${from}` : `Cancelled uploading ${file}`;
    }
    if (action === 'delete') return `Deleted the file ${file} from ${row.folder}${from}`;
    return changedPlace(before, row, 'file');
  },
  document_folder: ({ action, before }, row) => {
    if (action === 'create') return `Created the folder “${row.name}” in ${row.folder}`;
    if (action === 'update') return changedPlace(before, row, 'folder');
    const inside = [row.folder_count && plural(row.folder_count, 'folder'), row.file_count && plural(row.file_count, 'file')];
    const lost = inside.filter(Boolean).join(' and ');
    return `Deleted the folder “${row.name}” from ${row.folder}${lost ? `, with ${lost}` : ''}`;
  },
  payback: ({ action }, row, names) => {
    const verb =
      action === 'create'
        ? 'Payback recorded'
        : action === 'delete'
          ? 'Cover undone'
          : { repaid: 'Payback repaid', forgiven: 'Payback forgiven', owed: 'Payback owed again' }[row.status];
    const [debtor, creditor] = [person(row.debtor_fellow_id, names), person(row.creditor_fellow_id, names)];
    return `${verb} — ${debtor} to ${creditor}, for ${formatDate(row.covered_date)} (${row.covered_type_name})`;
  },
  account: (entry, row) => {
    const who = row.name ?? 'somebody no longer listed';
    if (entry.action === 'create') return `Created an own login — ${who}`;
    if (entry.action === 'accept') return `Chose a password — ${who}`;
    if (entry.action === 'password_change') return `Changed their password — ${who}`;
    if (entry.action === 'reset') return `Issued a new code — ${who}`;
    if (entry.action === 'delete') return `Removed the own login — ${who}`;
    const changed = changedFields(entry) ?? [];
    const fields = changed.map((f) => fieldLabel(f.key)).join(', ');
    return `Changed the own login — ${who}${fields ? `: ${fields}` : ''}`;
  },
  setting: (_, row) => `Changed the setting “${settingLabel(row.key)}”`,
  swap_request: ({ action, before }, row, names) => {
    const verb = action === 'create' ? 'Asked for a swap' : before?.status !== row.status ? `Swap ${row.status}` : 'Changed a swap';
    const to = row.to_fellow_id ? person(row.to_fellow_id, names) : 'anyone';
    return `${verb} — ${person(row.from_fellow_id, names)} → ${to}`;
  },
};

/** The short readable summary. An entry of an unexpected shape must not take the page down. */
export function summarize(entry, names) {
  try {
    return describe(entry, names);
  } catch {
    return `Changed ${lower(ENTITY_LABELS[entry.entity] ?? fieldLabel(entry.entity))}`;
  }
}

function describe(entry, names) {
  const { action, entity, entity_id: entityId, before, after } = entry;
  if (entity === 'auth') {
    if (action === 'login') return 'Signed in';
    if (action === 'login_failed') {
      const tried = after?.fellow_id ? person(after.fellow_id, names) : null;
      return tried ? `Failed sign-in — ${tried}` : 'Failed sign-in';
    }
    if (action === 'setup') return 'Set up the app';
    return `Changed the shared ${entityId === 'fellow' ? wordForms().one : entityId} password`;
  }
  const row = isPlain(after) ? after : isPlain(before) ? before : {};
  const type = entity === 'backup_week' ? 'backup week' : lower(ENTITY_LABELS[entity] ?? fieldLabel(entity));
  // One entry for a whole batch (auto-fill, CSV import, a year of holidays).
  if (action === 'create' && row.count !== undefined) {
    const from = row.source ? ` (${SOURCES[row.source] ?? row.source})` : row.year ? ` for ${row.year}` : '';
    return `Added ${plural(row.count, type)}${from}`;
  }
  if (SENTENCES[entity] && Object.keys(row).length) return SENTENCES[entity](entry, row, names);

  const fellowId = row.fellow_id ?? row.to_fellow_id;
  const subject = [
    entity === 'fellow' ? (names.people[entityId] ?? row.name) : fellowId ? person(fellowId, names) : (row.title ?? row.name),
    entity === 'call_shift' && row.date && formatDate(row.date),
    entity === 'time_off' && row.start_date && range(row),
  ].filter(Boolean);
  const where = subject.length ? ` — ${subject.join(', ')}` : '';
  if (action === 'create') return `Added ${type}${where}`;
  if (action === 'delete') return `Removed ${type}${where}`;
  if (action === 'replace') return `Replaced the ${type}`;
  const changed = changedFields(entry);
  if (!changed?.length) return `Updated ${type}${where}`;
  if (entity === 'time_off' && changed.some((f) => f.key === 'status')) return `Time off ${row.status}${where}`;
  // A decision time only repeats the "When" column, so it stays in the detail.
  const named = changed.filter((f) => f.key !== 'decided_at');
  const listed = named.length ? named : changed;
  const fields = listed.slice(0, 3).map((f) => fieldLabel(f.key));
  const more = listed.length > 3 ? `, +${listed.length - 3} more` : '';
  return entity === 'call_rules'
    ? `Changed the call rules: ${fields.join(', ')}${more}`
    : `Changed ${fields.join(', ')}${more}${where}`;
}
