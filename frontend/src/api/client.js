const BASE = '/api';

// The server rejects writes without this header (cross-site request protection).
const CSRF_HEADERS = { 'X-Requested-With': 'housestaff-hub' };

/** Thrown for every failed request. `message` is ready to show to the user. */
export class ApiError extends Error {
  constructor(message, status, fields = {}) {
    super(message);
    this.status = status; // 0 when the server could not be reached
    this.fields = fields; // { note: 'why it was refused' } for field validation errors
  }
}

let handleSignedOut = () => {};
/** AuthContext registers here to learn that the session has expired. */
export function onSignedOut(callback) {
  handleSignedOut = callback;
}

/** Loads the whole app again: the demo and the real data share nothing on the page. */
export const reloadApp = () => window.location.assign('/');

let shownData = null;
/** AuthContext says which data this page shows. Every request carries it, and the
 *  server refuses when another tab has entered or left the demo in the meantime. */
export function setShownData(demo) {
  shownData = demo ? 'on' : 'off';
}
const DEMO_HEADER = 'X-Demo-Mode';
const commonHeaders = () => ({ ...CSRF_HEADERS, ...(shownData && { [DEMO_HEADER]: shownData }) });

const leaveEndedDemo = () =>
  fetch(`${BASE}/demo/exit`, { method: 'POST', headers: CSRF_HEADERS, credentials: 'same-origin' }).catch(() => {});

let reloading = false;
/** `state`: the header of a refusal, 'changed' or 'ended' (the demo is gone from the server). */
function onOtherData(state) {
  if (!state || reloading) return;
  reloading = true;
  (state === 'ended' ? leaveEndedDemo() : Promise.resolve()).then(reloadApp);
}

const capitalize = (text) => text.charAt(0).toUpperCase() + text.slice(1);

/** The patient-information guard names its internal rule, which says nothing to a reader. */
const withoutRule = (text) => text.replace(/ \(rule: [\w-]+\)/g, '');

/** `detail` is a string, or a list of field errors ({ loc: ['body', 'note'], msg }). */
function toApiError(status, detail) {
  if (typeof detail === 'string') return new ApiError(withoutRule(detail), status);
  if (status === 413) {
    // Our own refusal has a text. This one came from something in front of the app.
    return new ApiError(
      'The file is too large for the proxy in front of this app, which has a limit of its own. Ask the person who runs the server.',
      status,
    );
  }
  if (!Array.isArray(detail)) return new ApiError(`Request failed (${status})`, status);

  const fields = {};
  const lines = detail.map(({ loc = [], msg = '' }) => {
    // loc[0] says where the value was sent ('body', 'query'); a field may itself be called "body".
    const field = loc.slice(1).filter((part) => typeof part === 'string').pop();
    const reason = withoutRule(msg.replace(/^Value error, /, ''));
    if (!field) return capitalize(reason);
    fields[field] = capitalize(reason);
    return `${capitalize(field.replace(/_/g, ' '))}: ${reason}`;
  });
  return new ApiError([...new Set(lines)].join('. '), status, fields);
}

async function request(path, { as = 'json', ...options } = {}) {
  const headers = commonHeaders();
  if (!(options.body instanceof FormData)) headers['Content-Type'] = 'application/json';
  let res;
  try {
    res = await fetch(`${BASE}${path}`, { ...options, headers, credentials: 'same-origin' });
  } catch {
    throw new ApiError('Could not reach the server. Check your connection and try again.', 0);
  }
  if (!res.ok) {
    // A wrong password is also a 401; only an expired session goes back to login.
    if (res.status === 401 && path !== '/auth/login') {
      handleSignedOut();
      throw new ApiError('Your session has ended. Sign in again.', 401);
    }
    onOtherData(res.headers.get(DEMO_HEADER));
    const body = await res.json().catch(() => null);
    throw toApiError(res.status, body?.detail);
  }
  return res[as]();
}

/** Path plus query string; empty, null and undefined values are left out. */
function withQuery(path, params = {}) {
  const used = Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== '');
  return used.length ? `${path}?${new URLSearchParams(used)}` : path;
}

const get = (path, params) => request(withQuery(path, params));
const send = (method) => (path, data) =>
  request(path, { method, body: data === undefined ? undefined : JSON.stringify(data) });
const post = send('POST');
const put = send('PUT');
const del = send('DELETE');

function uploadFile(path, file) {
  const body = new FormData();
  body.append('file', file);
  return request(path, { method: 'POST', body });
}

/**
 * One file as the plain request body. fetch cannot report progress, so this is
 * an XMLHttpRequest. `onProgress` gets 0 to 1; `signal` stops the upload.
 */
function sendFile(path, file, headers, { onProgress, signal } = {}) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${BASE}${path}`);
    const all = { ...commonHeaders(), 'Content-Type': 'application/octet-stream', ...headers };
    Object.entries(all).forEach(([name, value]) => xhr.setRequestHeader(name, value));
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
    xhr.onload = () => {
      let body = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        // an error page of a proxy
      }
      if (xhr.status === 401) handleSignedOut();
      onOtherData(xhr.getResponseHeader(DEMO_HEADER));
      if (xhr.status === 201 && body) resolve(body);
      else reject(xhr.status === 401 ? new ApiError('Your session has ended. Sign in again.', 401) : toApiError(xhr.status, body?.detail));
    };
    xhr.onerror = () =>
      reject(new ApiError('The upload broke off. Check your connection, and that the file can still be opened.', 0));
    xhr.onabort = () => reject(new ApiError('Stopped', 0));
    signal?.addEventListener('abort', () => xhr.abort());
    xhr.send(file);
  });
}

const collection = (path) => ({
  list: (params) => get(path, params),
  create: (data) => post(path, data),
  update: (id, data) => put(`${path}/${id}`, data),
  delete: (id) => del(`${path}/${id}`),
});

export const api = {
  auth: {
    methods: () => get('/auth/methods'), // { own_logins, shared_fellow_login }
    login: (data) => post('/auth/login', data), // { name?, password }: a name means an own login
    logout: () => post('/auth/logout'),
    setupStatus: () => get('/auth/setup'), // { needed, open }
    setup: (data) => post('/auth/setup', data),
    inviteCheck: (code) => post('/auth/invite/check', { code }), // { name, program_name, expires_at }
    inviteAccept: (data) => post('/auth/invite/accept', data), // { code, password } -> the session
    changeOwnPassword: (data) => post('/auth/password', data), // -> the session
    // Plain fetch: "not signed in" is a normal answer here, not an error.
    verify: async () => {
      const ask = () => fetch(`${BASE}/auth/verify`, { credentials: 'same-origin' });
      let res = await ask();
      if (res.headers.get(DEMO_HEADER) === 'ended') {
        await leaveEndedDemo(); // for example after the server was restarted
        res = await ask();
      }
      return res.ok ? res.json() : null;
    },
  },
  // Demo Mode (chief), for this browser only. Call reloadApp() afterwards.
  demo: {
    enter: () => post('/demo/enter'),
    exit: () => post('/demo/exit'),
  },

  // Home, events, announcements, links, feed. Contract: api-home.md
  dashboard: (params) => get('/dashboard', params), // { fellow_id, today }
  events: {
    ...collection('/events'), // list({ start, end })
    presenterTally: (range) => get('/events/presenter-tally', range),
  },

  // Conference series and sessions. Contract: api-series.md
  conferences: {
    templates: () => get('/conferences/templates'), // { templates }
    series: (params) => get('/conferences/series', params), // { include_archived? } -> { series }
    getSeries: (id) => get(`/conferences/series/${id}`),
    createSeries: (data) => post('/conferences/series', data), // (chief)
    updateSeries: (id, data) => put(`/conferences/series/${id}`, data), // (chief)
    deleteSeries: (id) => del(`/conferences/series/${id}`), // (chief)
    sessions: (params) => get('/conferences/sessions', params), // { start, end, series_id, presenter_id, include_cancelled, include_archived }
    getSession: (id) => get(`/conferences/sessions/${id}`),
    createSessions: (data) => post('/conferences/sessions', data), // { series_id?, kind?, dates, ... }
    updateSession: (id, data) => put(`/conferences/sessions/${id}`, data),
    deleteSession: (id) => del(`/conferences/sessions/${id}`), // (chief)
    fromHere: (id, data) => post(`/conferences/sessions/${id}/from-here`, data), // (chief) { date?, start_time?, location?, preview? }
    pushBackPreview: (id, data) => post(`/conferences/sessions/${id}/push-back/preview`, data), // (chief) nothing saved
    pushBack: (id, data) => post(`/conferences/sessions/${id}/push-back`, data), // (chief) { plan_id, ... }
    pushBacks: (seriesId) => get(`/conferences/series/${seriesId}/push-backs`), // (chief) { pushes }
    undoPush: (id) => post(`/conferences/push-backs/${id}/undo`), // (chief)
    suggest: (seriesId, data) => post(`/conferences/series/${seriesId}/suggest`, data), // (chief) preview
    applySuggestions: (seriesId, data) => post(`/conferences/series/${seriesId}/suggest/apply`, data), // (chief) { assignments }
    tally: (params) => get('/conferences/tally', params), // { series_id?, start?, end? } -> { rows, others }
  },
  announcements: collection('/announcements'),
  resources: collection('/resources'),
  feed: {
    status: () => get('/feed/status'),
    createToken: () => post('/feed/token'),
    revokeToken: () => del('/feed/token'),
  },

  // Call scheduling. Contract: api-call.md
  call: {
    shiftTypes: () => get('/call/shift-types'),
    createShiftType: (data) => post('/call/shift-types', data),
    updateShiftType: (id, data) => put(`/call/shift-types/${id}`, data),
    shifts: (range) => get('/call/shifts', range), // { start, end, shift_type_key?, fellow_id?, group_id?, level? }
    createShift: (data) => post('/call/shifts', data),
    updateShift: (id, data) => put(`/call/shifts/${id}`, data),
    deleteShift: (id) => del(`/call/shifts/${id}`),
    tally: (range) => get('/call/tally', range), // { start, end, group_id?, level? }
    autofill: (data) => post('/call/autofill', data), // preview, writes nothing
    applyAutofill: (data) => post('/call/autofill/apply', data), // { assignments, keep_as_draft }
    months: (range) => get('/call/months', range), // (chief) { months: [{year, month, status, shift_count, backup_week_count}] }
    setMonthStatus: (year, month, data) => put(`/call/months/${year}/${month}`, data), // (chief) { status }
    autofillRuns: () => get('/call/autofill/runs'), // { runs }
    undoAutofillRun: (id) => post(`/call/autofill/runs/${id}/undo`), // (chief)
    backupWeeks: (range) => get('/call/backup-weeks', range), // { enabled, weeks }
    createBackupWeek: (data) => post('/call/backup-weeks', data), // (chief) { week_start, fellow_id }
    deleteBackupWeek: (id) => del(`/call/backup-weeks/${id}`), // (chief)
    fillBackupWeeks: (data) => post('/call/backup-weeks/fill', data), // (chief) { start, end }
    holidays: () => get('/call/holidays'),
    addUsHolidays: (year) => post(`/call/holidays/us/${year}`),
    // Trainee groups, who may take what, open places. Contract: api-pools.md
    groups: {
      list: () => get('/call/groups'), // { groups }
      create: (data) => post('/call/groups', data), // (chief)
      update: (id, data) => put(`/call/groups/${id}`, data), // (chief)
      delete: (id) => del(`/call/groups/${id}`), // (chief)
    },
    pools: (date) => get('/call/pools', { date }), // { shift_types, people, without_shift_type }
    coverage: (range) => get('/call/coverage', range), // { start, end, open_total, days }
    importCsv: (file, override = false) =>
      uploadFile(override ? '/call/import?override_eligibility=true' : '/call/import', file),
    exportUrl: `${BASE}/call/export.csv`, // for <a href download>
    // Call rules, rather-not dates, holiday history. Contract: api-v2.md
    rules: () => get('/call/rules'),
    updateRules: (data) => put('/call/rules', data),
    scheduleNames: () => get('/call/rules/schedule-names'),
    preferences: (params) => get('/call/preferences', params), // { fellow_id, start, end }
    createPreference: (data) => post('/call/preferences', data),
    deletePreference: (id) => del(`/call/preferences/${id}`),
    holidayHistory: (params) => get('/call/holiday-history', params), // { through, years }
    // Covers and paybacks. Contract: api-v2.md
    coverShift: (id, data) => post(`/call/shifts/${id}/cover`, data), // (chief)
    paybacks: (params) => get('/call/paybacks', params), // { status, fellow_id }
    paybackOptions: (id, params) => get(`/call/paybacks/${id}/options`, params), // (chief)
    applyPayback: (id, data) => post(`/call/paybacks/${id}/apply`, data), // (chief)
    markRepaid: (id) => post(`/call/paybacks/${id}/repaid`), // (chief)
    forgivePayback: (id) => post(`/call/paybacks/${id}/forgive`), // (chief)
    undoPayback: (id) => post(`/call/paybacks/${id}/undo`), // (chief)
    undoCover: (id) => post(`/call/paybacks/${id}/undo-cover`), // (chief)
  },

  // Time off and swaps. Contract: api-requests.md
  timeOff: {
    list: (params) => get('/time-off', params), // { fellow_id, status }
    create: (data) => post('/time-off', data),
    decide: (id, data) => post(`/time-off/${id}/decide`, data),
    cancel: (id) => post(`/time-off/${id}/cancel`),
  },
  swaps: {
    list: (params) => get('/swaps', params), // { status, shift_id }
    create: (data) => post('/swaps', data),
    decide: (id, data) => post(`/swaps/${id}/decide`, data),
    cancel: (id) => post(`/swaps/${id}/cancel`),
    preview: (id, params) => get(`/swaps/${id}/preview`, params), // scheduling checks before approving; give-away needs to_fellow_id
  },

  fellows: {
    ...collection('/fellows'),
    bulk: (data) => post('/fellows/bulk', data), // { people: [{name, role?, training_year?}] } (chief)
  },
  // Own logins, for the chief. Contract: api-people.md. The codes are in the
  // create/reset answer only: keep them in component state, never in storage.
  accounts: {
    list: () => get('/accounts'), // { accounts }
    create: (data) => post('/accounts', data), // { fellow_ids, role? } -> { invites: [{account, code}] }
    reset: (id) => post(`/accounts/${id}/reset`), // -> { account, code }
    update: (id, data) => put(`/accounts/${id}`, data), // { active?, role? }
    delete: (id) => del(`/accounts/${id}`),
  },
  rotations: {
    list: () => get('/rotations'),
    upload: (file) => uploadFile('/rotations/upload', file),
    sampleUrl: `${BASE}/rotations/sample.csv`, // for <a href download>
    sample: () => request('/rotations/sample.csv', { as: 'text' }),
  },
  schedule: {
    list: (year) => get('/schedule', { year }),
    upcoming: () => get('/schedule/upcoming'),
    create: (data) => post('/schedule', data),
    update: (id, data) => put(`/schedule/${id}`, data),
    delete: (id) => del(`/schedule/${id}`), // chief
  },
  articles: {
    list: (params) => get('/articles', params),
    get: (id) => get(`/articles/${id}`),
    update: (id, data) => put(`/articles/${id}`, data),
    delete: (id) => del(`/articles/${id}`),
    upload: (file) => uploadFile('/articles/upload', file),
    checkDuplicate: (title) => get('/articles/check', { title }),
    fromDoi: (doi) => get('/articles/from-doi', { doi }),
    addLabels: (articleId, labelIds) => post(`/articles/${articleId}/labels`, { label_ids: labelIds }),
    removeLabel: (articleId, labelId) => del(`/articles/${articleId}/labels/${labelId}`),
    // { on, may_generate, sent_to, abstract, article }; each kind: { summary, running, error, unavailable }
    summaries: (id) => get(`/articles/${id}/summaries`),
    writeSummary: (id, kind) => post(`/articles/${id}/summaries`, { kind }), // starts it; ask summaries() for the result
    deleteSummary: (id, kind) => del(`/articles/${id}/summaries/${kind}`), // (chief)
  },
  labels: {
    ...collection('/labels'),
    suggestions: (q) => get('/labels/suggestions', { q }),
    /** The server takes 200 at a time. -> how many were deleted */
    deleteMany: async (ids) => {
      let deleted = 0;
      for (let at = 0; at < ids.length; at += 200) {
        deleted += (await post('/labels/bulk-delete', { label_ids: ids.slice(at, at + 200) })).deleted;
      }
      return deleted;
    }, // (chief)
    starterSets: () => get('/labels/starter-sets'), // (public) { default, groups: [{ heading, specialties }] }
    starterSet: (setName) => post('/labels/starter-set', { set_name: setName }), // (chief) { set_name } -> { added, skipped }
  },
  search: (q, limit = 10) => get('/search', { q, limit }),
  files: (filename) => `${BASE}/files/${filename}`,
  // The shared drive. Everything but reading is for the chief, and uploading for whom `can_upload` says.
  documents: {
    list: () => get('/documents'), // { folders, files, held, can_upload, trainees_can_upload, max_file_mb, max_depth }: all of them at once
    /** Send this only after the box was ticked. -> { file } or, when something was found, { held } */
    upload: (file, folderId, options) =>
      sendFile(
        withQuery('/documents/files', { folder_id: folderId }),
        file,
        { 'X-File-Name': encodeURIComponent(file.name.toWellFormed?.() ?? file.name), 'X-Acknowledged': 'no-protected-patient-information' },
        options,
      ),
    release: (id) => post(`/documents/files/${id}/release`), // "Upload anyway"
    update: (id, data) => put(`/documents/files/${id}`, data), // { name?, folder_id? }
    delete: (id) => del(`/documents/files/${id}`), // also cancels a held one
    createFolder: (data) => post('/documents/folders', data), // { name, parent_id }
    updateFolder: (id, data) => put(`/documents/folders/${id}`, data),
    deleteFolder: (id) => del(`/documents/folders/${id}`), // -> { folders, files }: how many went with it
    downloadUrl: (id) => `${BASE}/documents/files/${id}/download`,
    previewUrl: (id) => `${BASE}/documents/files/${id}/preview`, // PDF only
  },
  projects: {
    ...collection('/projects'),
    get: (id) => get(`/projects/${id}`),
    setContributors: (id, fellowIds) => put(`/projects/${id}/contributors`, { fellow_ids: fellowIds }),
    moveStage: (id, stage) => post(`/projects/${id}/move`, { stage }),
    tasks: {
      list: (id) => get(`/projects/${id}/tasks`),
      create: (id, data) => post(`/projects/${id}/tasks`, data),
      update: (id, taskId, data) => put(`/projects/${id}/tasks/${taskId}`, data),
      delete: (id, taskId) => del(`/projects/${id}/tasks/${taskId}`),
      reorder: (id, taskIds) => put(`/projects/${id}/tasks/order`, { task_ids: taskIds }),
    },
  },
  settings: {
    list: () => get('/settings'),
    update: (key, value) => put(`/settings/${key}`, { value }),
    changePassword: (data) => post('/settings/password', data),
    storage: () => get('/settings/storage'), // upload limits and what is in use
    updateStorage: (data) => put('/settings/storage', data), // { max_file_mb, max_total_mb }
    backup: () => get('/settings/backup'), // { last_downloaded_at, size_bytes, unavailable, downloading }
    prepareBackup: (data) => post('/settings/backup', data), // { password } -> { url }: works once
  },
  // AI Assist (chief). The key goes in and never comes back: key_saved says whether there is one.
  ai: {
    settings: () => get('/settings/ai'), // { on, source, provider, base_url, model, key_saved, ..., providers }
    save: (data) => put('/settings/ai', data), // api_key null keeps the saved one -> the settings
    remove: () => del('/settings/ai'),
    models: (data) => post('/settings/ai/models', data), // { models: [{ id, free }] }, for the form as it is
    test: (data) => post('/settings/ai/test', data), // { success, message }
  },
  audit: {
    list: (params) => get('/audit', params), // (chief) { entity, action, since, until, limit, offset }
  },
};
