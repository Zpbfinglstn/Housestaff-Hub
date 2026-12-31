/**
 * One hook per endpoint.
 *
 * Reads:  const events = useEvents({ start, end });   // events.data is the array itself
 * Writes: const add = useCreateEvent({ onSuccess: onClose });   add.mutate({ ...fields })
 *
 * A write shows its success message and any server refusal as a toast, then
 * refreshes everything on screen. Hooks marked (chief) answer 403 for fellows:
 * hide the control with `isChief` from useAuth().
 */
import { useMutation, useQuery } from '@tanstack/react-query';
import { api } from './client';
import { todayISO } from '../lib/dates';
import { wordForms } from '../lib/words';

function useRead(queryKey, queryFn, options) {
  return useQuery({ queryKey, queryFn, meta: { inlineError: true }, ...options });
}

const write = (mutationFn, success, meta) =>
  function useWrite(options) {
    return useMutation({ mutationFn, meta: { success, ...meta }, ...options });
  };

// `update` and `decide` hooks take one object: { id, ...fields }.
const withId = (fn) => ({ id, ...data }) => fn(id, data);

// ── Home ──────────────────────────────────────────────
/** The server decides what "today" is; the date in the key only reloads the page after midnight. */
export function useDashboard(fellowId) {
  return useRead(['dashboard', fellowId, todayISO()], () => api.dashboard({ fellow_id: fellowId }));
}

// ── People ──────────────────────────────────────────────
/** Everyone in the registry. For the trainees who take call use useViewer().fellows. */
export const useFellows = () => useRead(['fellows'], () => api.fellows.list(), { select: (d) => d.fellows });
export const useCreateFellow = write(api.fellows.create, 'Person added'); // (chief)
export const useUpdateFellow = write(withId(api.fellows.update), 'Changes saved'); // (chief)
export const useDeleteFellow = write(api.fellows.delete, 'Person removed'); // (chief) mutate(id)
/** A whole class at once: mutate({ people: [{ name, role?, training_year? }] }). (chief) */
export const useCreateFellowsBulk = write(
  api.fellows.bulk,
  (d) => (d.created.length ? `${d.created.length} ${d.created.length === 1 ? 'person' : 'people'} added` : 'Nobody added'),
); // (chief)

// ── Own logins (chief) ──────────────────────────────────
/** data = { accounts }, sorted by name. Somebody without an entry has no own login. */
export const useAccounts = () => useRead(['accounts'], () => api.accounts.list(), { select: (d) => d.accounts });
/** mutate({ fellow_ids, role? }) -> { invites: [{ account, code }] }; the codes are in this answer only. */
export const useCreateAccounts = write(api.accounts.create, 'Invites created'); // (chief)
/** A new code; the old password, the old code and all their sessions stop at once. (chief) */
export const useResetAccount = write((id) => api.accounts.reset(id), 'New code created'); // (chief) mutate(id)
export const useUpdateAccount = write(withId(api.accounts.update), 'Login updated'); // (chief) { id, active?, role? }
export const useDeleteAccount = write(api.accounts.delete, 'Login removed'); // (chief) mutate(id) — the person stays

// ── Settings (chief) ────────────────────────────────────
/** data = { settings } with key, value, description, category, value_type. */
export const useSettings = () => useRead(['settings'], () => api.settings.list(), { select: (d) => d.settings });
export const useUpdateSetting = write(({ key, value }) => api.settings.update(key, value), 'Setting saved');

export const useStorage = () => useRead(['storage'], api.settings.storage); // (chief)
export const useUpdateStorage = write(api.settings.updateStorage, 'Limits saved'); // (chief)

/** data = { last_downloaded_at, size_bytes, unavailable, downloading }. (chief) */
export const useBackupStatus = () =>
  useRead(['backup'], api.settings.backup, { refetchInterval: (query) => (query.state.data?.downloading ? 2000 : false) });
/** mutate({ password }) -> { url }, which the browser has to fetch within a minute. (chief) */
export const usePrepareBackup = write(api.settings.prepareBackup, null); // (chief)

// ── Documents ───────────────────────────────────────────
/** data = { folders, files, held, can_upload, trainees_can_upload, max_file_mb, max_depth }. UploadModal does the uploading. */
export const useDocuments = () => useRead(['documents'], api.documents.list);
export const useReleaseDocument = write(api.documents.release, 'File uploaded'); // (chief) mutate(id)
export const useCancelDocument = write(api.documents.delete, 'Upload cancelled, the file was deleted'); // (chief) mutate(id)
export const useUpdateDocument = write(withId(api.documents.update), 'File saved'); // (chief) { id, name?, folder_id? }
export const useDeleteDocument = write(api.documents.delete, 'File deleted'); // (chief) mutate(id)
export const useCreateDocumentFolder = write(api.documents.createFolder, 'Folder created'); // (chief)
export const useUpdateDocumentFolder = write(withId(api.documents.updateFolder), 'Folder saved'); // (chief)
export const useDeleteDocumentFolder = write(api.documents.deleteFolder, 'Folder deleted'); // (chief) mutate(id)

// ── AI Assist ───────────────────────────────────────────
export const useAiSettings = () => useRead(['ai-settings'], api.ai.settings); // (chief)
export const useSaveAiSettings = write(api.ai.save, (d) => (d.on ? 'AI Assist is on' : 'AI Assist is off')); // (chief)
export const useRemoveAiSettings = write(() => api.ai.remove(), 'Setup and key removed'); // (chief)
/** Both ask the provider in the form; nothing is saved. (chief) */
export const useAiModels = write(api.ai.models, null, { readOnly: true });
export const useTestAiSettings = write(api.ai.test, null, { readOnly: true });
/** Asks again every two seconds while a summary is being written. */
export const useArticleSummaries = (id) =>
  useRead(['article', id, 'summaries'], () => api.articles.summaries(id), {
    refetchInterval: ({ state: { data } }) => (data?.abstract.running || data?.article.running ? 2000 : false),
  });
export const useWriteSummary = write(({ articleId, kind }) => api.articles.writeSummary(articleId, kind)); // { articleId, kind }
export const useDeleteSummary = write(
  ({ articleId, kind }) => api.articles.deleteSummary(articleId, kind),
  'Summary deleted',
); // (chief)

/** What the sign-in page has to offer. Public: { own_logins, shared_fellow_login }. */
export const useAuthMethods = () => useRead(['auth-methods'], api.auth.methods);

// ── Call ──────────────────────────────────────────────
export const useShiftTypes = () =>
  useRead(['call', 'shift-types'], () => api.call.shiftTypes(), { select: (d) => d.shift_types });
export const useCreateShiftType = write(api.call.createShiftType, 'Shift type added'); // (chief)
export const useUpdateShiftType = write(withId(api.call.updateShiftType), 'Shift type saved'); // (chief)

export const useShifts = (range) =>
  useRead(['call', 'shifts', range], () => api.call.shifts(range), { select: (d) => d.shifts });
export const useCreateShift = write(api.call.createShift, 'Shift added'); // (chief)
export const useUpdateShift = write(withId(api.call.updateShift), 'Shift saved'); // (chief)
export const useDeleteShift = write(api.call.deleteShift, 'Shift removed'); // (chief) mutate(id)

/** data = { start, end, note, fellows }. Always show `note` beside the warnings. */
export const useTally = (range, options) =>
  useRead(['call', 'tally', range], () => api.call.tally(range), options);

export const useHolidays = () =>
  useRead(['call', 'holidays'], () => api.call.holidays(), { select: (d) => d.holidays });
export const useAddUsHolidays = write(
  api.call.addUsHolidays,
  (d) => `${d.added} holidays added for ${d.year}`,
); // (chief) mutate(year)

/** Preview only: `data` holds the proposal; nothing is saved until useApplyAutofill. */
export const useAutofillPreview = write(api.call.autofill, null, { readOnly: true }); // (chief)
export const useApplyAutofill = write(api.call.applyAutofill, (d) =>
  d.draft_months?.length ? `${d.created} shifts added, kept as draft` : `${d.created} shifts added`,
); // (chief) mutate({ assignments, keep_as_draft })
export const useCallMonths = (range, enabled = true) =>
  useRead(['call', 'months', range], () => api.call.months(range), { select: (d) => d.months, enabled }); // (chief)
export const useSetMonthStatus = write(
  ({ year, month, ...data }) => api.call.setMonthStatus(year, month, data),
  (d) => (d.status === 'draft' ? `Month hidden from ${wordForms().many}` : 'Month published'),
); // (chief) mutate({ year, month, status })
export const useAutofillRuns = () => useRead(['call', 'autofill-runs'], () => api.call.autofillRuns(), { select: (d) => d.runs });
export const useUndoAutofillRun = write(api.call.undoAutofillRun, (d) => `${d.deleted} shifts removed`); // (chief) mutate(id)
export const useBackupWeeks = (range) => useRead(['call', 'backup-weeks', range], () => api.call.backupWeeks(range)); // { enabled, weeks }
export const useCreateBackupWeek = write(api.call.createBackupWeek, 'Backup week assigned'); // (chief)
export const useDeleteBackupWeek = write(api.call.deleteBackupWeek, 'Backup week cleared'); // (chief) mutate(id)
export const useFillBackupWeeks = write(api.call.fillBackupWeeks, (d) =>
  d.filled.length
    ? `${d.filled.length} backup weeks filled${d.unfilled.length ? `, ${d.unfilled.length} left unfilled` : ''}`
    : 'No free weeks to fill in this range',
); // (chief) mutate({ start, end })
export const useImportShifts = write(
  ({ file, override }) => api.call.importCsv(file, override),
  (d) => (d.warnings?.length ? `${d.imported} shifts imported, ${d.warnings.length} with warnings` : `${d.imported} shifts imported`),
); // (chief) mutate({ file, override? }) — override for eligibility refusals

/** Call rules, rather-not dates and holiday history (api-v2.md). */
export const useCallRules = () => useRead(['call', 'rules'], () => api.call.rules());
export const useUpdateCallRules = write(api.call.updateRules, 'Call rules saved'); // (chief)
export const useScheduleNames = () => useRead(['call', 'schedule-names'], () => api.call.scheduleNames());
/** data = { day_cap, preferences } */
export const usePreferences = (filters) =>
  useRead(['call', 'preferences', filters], () => api.call.preferences(filters));
export const useCreatePreference = write(api.call.createPreference, 'Rather-not dates saved');
export const useDeletePreference = write(api.call.deletePreference, 'Preference deleted'); // mutate(id)
/** data = { years, holidays } */
export const useHolidayHistory = (params) =>
  useRead(['call', 'holiday-history', params], () => api.call.holidayHistory(params));

/** Covers and paybacks (api-v2.md). */
export const useCoverShift = write(withId(api.call.coverShift), 'Cover recorded'); // (chief) { id, ...fields }

// ── Groups, pools, coverage (api-pools.md) ────────────
export const useGroups = () => useRead(['call', 'groups'], () => api.call.groups.list(), { select: (d) => d.groups });
export const useCreateGroup = write(api.call.groups.create, 'Group added'); // (chief)
export const useUpdateGroup = write(withId(api.call.groups.update), 'Group saved'); // (chief) { id, ...fields }
export const useDeleteGroup = write(api.call.groups.delete, 'Group deleted'); // (chief) mutate(id)
/** data = { date, shift_types, people, without_shift_type } for one day; the person pickers use it. */
export const usePools = (date) => useRead(['call', 'pools', date], () => api.call.pools(date));
/** data = { start, end, open_total, days }; open places for the calendar. (chief) */
export const useCoverage = (range, enabled = true) =>
  useRead(['call', 'coverage', range], () => api.call.coverage(range), { enabled });
/** data = { paybacks, balances } — balances always cover every open debt. */
export const usePaybacks = (filters) =>
  useRead(['paybacks', filters], () => api.call.paybacks(filters));
/** data = { options, note }; the creditor's upcoming shifts, same type unless all_types. (chief) */
export const usePaybackOptions = (id, params, options) =>
  useRead(['paybacks', id, 'options', params], () => api.call.paybackOptions(id, params), options);
export const useApplyPayback = write(withId(api.call.applyPayback), 'Payback applied'); // (chief) { id, shift_id, ... }
export const useMarkRepaid = write(api.call.markRepaid, 'Marked repaid'); // (chief) mutate(id)
export const useForgivePayback = write(api.call.forgivePayback, 'Payback forgiven'); // (chief) mutate(id)
export const useUndoPayback = write(api.call.undoPayback, 'Debt is owed again'); // (chief) mutate(id)
export const useUndoCover = write(api.call.undoCover, 'Cover undone'); // (chief) mutate(id)

// ── Requests ──────────────────────────────────────────
export const useTimeOff = (filters) =>
  useRead(['time-off', filters], () => api.timeOff.list(filters), { select: (d) => d.time_off });
export const useCreateTimeOff = write(api.timeOff.create, 'Time-off request sent');
export const useDecideTimeOff = write(withId(api.timeOff.decide), (d) => `Request ${d.request.status}`); // (chief)
export const useCancelTimeOff = write(api.timeOff.cancel, 'Request cancelled'); // mutate(id)

export const useSwaps = (filters) =>
  useRead(['swaps', filters], () => api.swaps.list(filters), { select: (d) => d.swaps });
export const useCreateSwap = write(api.swaps.create, 'Swap request sent');
export const useDecideSwap = write(withId(api.swaps.decide), (d) => `Swap ${d.status}`); // (chief)
export const useCancelSwap = write(api.swaps.cancel, 'Swap cancelled'); // mutate(id)
/** Preview only: `data.warnings` are the checks approving would newly add; nothing is saved. */
export const useSwapPreview = write(
  ({ id, toFellowId }) => api.swaps.preview(id, toFellowId ? { to_fellow_id: toFellowId } : undefined),
  null,
  { readOnly: true },
); // mutate({ id, toFellowId }) — a give-away needs toFellowId (422 without it)

// ── Conferences ───────────────────────────────────────
export const useEvents = (range) =>
  useRead(['events', range], () => api.events.list(range), { select: (d) => d.events });
export const useCreateEvent = write(api.events.create, (d) =>
  d.events.length === 1 ? 'Event added' : `${d.events.length} events added`,
); // (chief)
export const useUpdateEvent = write(withId(api.events.update), 'Event saved'); // (chief)
export const useDeleteEvent = write(api.events.delete, 'Event removed'); // (chief) mutate(id)
/** data = { start, end, note, fellows } */
export const usePresenterTally = (range) =>
  useRead(['events', 'tally', range], () => api.events.presenterTally(range));

// ── Conference series and sessions (api-series.md) ────
export const useConferenceTemplates = () =>
  useRead(['conferences', 'templates'], () => api.conferences.templates(), { select: (d) => d.templates });
/** data = the active series, sorted by name. Pass { include_archived: true } for all. */
export const useConferenceSeries = (params) =>
  useRead(['conferences', 'series', params], () => api.conferences.series(params), { select: (d) => d.series });
/** One series, archived or not; data is the series itself. */
export const useConferenceSeriesOne = (id) =>
  useRead(['conferences', 'series', id], () => api.conferences.getSeries(id));
export const useCreateConferenceSeries = write(api.conferences.createSeries, 'Conference created'); // (chief)
export const useUpdateConferenceSeries = write(withId(api.conferences.updateSeries), (d) =>
  d.preview ? null : 'Conference saved'); // (chief) { id, ...fields, preview? }
export const useDeleteConferenceSeries = write(api.conferences.deleteSeries, 'Conference deleted', { deletesPage: true }); // (chief) mutate(id)

/** Sessions in a range; always send start/end for the calendar. data is the array. */
export const useConferenceSessions = (params) =>
  useRead(['conferences', 'sessions', params], () => api.conferences.sessions(params), { select: (d) => d.sessions });
export const useConferenceSession = (id) =>
  useRead(['conferences', 'session', id], () => api.conferences.getSession(id));
export const useCreateConferenceSessions = write(api.conferences.createSessions, (d) =>
  d.sessions.length === 1 ? 'Session added' : `${d.sessions.length} sessions added`);
export const useUpdateConferenceSession = write(withId(api.conferences.updateSession), 'Session saved'); // { id, ...fields }
export const useDeleteConferenceSession = write(api.conferences.deleteSession, 'Session deleted'); // (chief) mutate(id)

/** Preview only when `preview: true`; otherwise saves. (chief) mutate({ id, date?, start_time?, location?, preview? }) */
export const useFromHere = write(withId(api.conferences.fromHere), (d) =>
  d.preview ? null : 'Schedule updated from this date'); // (chief)
/** Preview only: the plan lands in `data`; nothing is saved. (chief) mutate({ id, new_date? }) */
export const usePushBackPreview = write(withId(api.conferences.pushBackPreview), null, { readOnly: true }); // (chief)
/** Saves the plan from the preview: mutate({ id, plan_id, new_date? }). (chief) */
export const usePushBack = write(withId(api.conferences.pushBack), 'Schedule pushed back'); // (chief)
/** data = the pushes of one series, newest first; offer undo where undone_at is null. (chief) */
export const useConferencePushBacks = (seriesId) =>
  useRead(['conferences', seriesId, 'push-backs'], () => api.conferences.pushBacks(seriesId), { select: (d) => d.pushes }); // (chief)
export const useUndoPush = write((id) => api.conferences.undoPush(id), 'Push back undone'); // (chief) mutate(id)
/** Preview only: suggestions land in `data`; nothing is saved. (chief) mutate({ id, start?, end? }) */
export const useSuggest = write(withId(api.conferences.suggest), null, { readOnly: true }); // (chief)
export const useApplySuggestions = write(withId(api.conferences.applySuggestions), (d) =>
  `${d.sessions.length} ${d.sessions.length === 1 ? 'session' : 'sessions'} updated`); // (chief) mutate({ id, assignments })
/** data = { start, end, series_id, rows, others }; rows are every active trainee, zeros included. */
export const useConferenceTally = (params) =>
  useRead(['conferences', 'tally', params], () => api.conferences.tally(params));

// ── Announcements and links ───────────────────────────
export const useAnnouncements = () =>
  useRead(['announcements'], () => api.announcements.list(), { select: (d) => d.announcements });
export const useCreateAnnouncement = write(api.announcements.create, 'Announcement posted'); // (chief)
export const useUpdateAnnouncement = write(withId(api.announcements.update), 'Announcement saved'); // (chief)
export const useDeleteAnnouncement = write(api.announcements.delete, 'Announcement removed'); // (chief) mutate(id)

export const useResources = () =>
  useRead(['resources'], () => api.resources.list(), { select: (d) => d.resources });
export const useCreateResource = write(api.resources.create, 'Link added'); // (chief)
export const useUpdateResource = write(withId(api.resources.update), 'Link saved'); // (chief)
export const useDeleteResource = write(api.resources.delete, 'Link removed'); // (chief) mutate(id)

// ── Calendar feed ─────────────────────────────────────
/** data = { exists, created_at } */
export const useFeedStatus = () => useRead(['feed'], () => api.feed.status());
/** `data.feed_url` is shown once and cannot be read again. Call mutate() without arguments. */
export const useCreateFeedToken = write(() => api.feed.createToken(), 'New calendar link created'); // (chief)
export const useRevokeFeedToken = write(() => api.feed.revokeToken(), 'Calendar link revoked'); // (chief)

// ── Change log (chief) ────────────────────────────────
/** data = { total, limit, offset, entries } — the audit trail, newest first. */
export const useAuditLog = (filters) =>
  useRead(['audit', filters], () => api.audit.list(filters));
