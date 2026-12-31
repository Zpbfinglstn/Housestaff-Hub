import { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { CalendarPlus, ChevronLeft, ChevronRight, Download, Plus, Settings2, Upload, Wand2 } from 'lucide-react';
import { api } from '../api/client';
import { useCoverage, useGroups, useHolidays, useCallMonths, useSetMonthStatus, useShiftTypes, useShifts } from '../api/hooks';
import { Badge, Button, Card, ConfirmModal, IconButton, PageHeader, QueryState, Select } from '../components/ui';
import { AutoFillModal } from '../components/call/AutoFillModal';
import { AutofillRunsCard } from '../components/call/AutofillRunsCard';
import { BackupCard } from '../components/call/BackupCard';
import { DayPanel } from '../components/call/DayPanel';
import { ImportModal } from '../components/call/ImportModal';
import { MonthGrid } from '../components/call/MonthGrid';
import { ShiftList } from '../components/call/ShiftList';
import { ShiftModal } from '../components/call/ShiftModal';
import { ShiftTypesModal } from '../components/call/ShiftTypesModal';
import { UsHolidaysModal } from '../components/call/UsHolidaysModal';
import { coverageMap } from '../components/call/grouping';
import { useAuth } from '../contexts/AuthContext';
import { useViewer } from '../contexts/ViewerContext';
import { parseDate, toISO, todayISO } from '../lib/dates';
import { wordForms } from '../lib/words';

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const countOf = (n) => (n === 1 ? 'the 1 shift of this month' : `the ${n} shifts of this month`);
const EXPORT_CLASS =
  'inline-flex h-9 items-center justify-center gap-2 whitespace-nowrap rounded-md border border-line bg-surface px-4 text-sm font-medium text-ink transition-colors hover:bg-raised touch:h-10';

export default function CallPage() {
  const forms = wordForms();
  const { isChief } = useAuth();
  const { viewerId, fellows } = useViewer();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [cursor, setCursor] = useState(() => {
    const now = parseDate(todayISO());
    return { year: now.getFullYear(), month: now.getMonth() };
  });
  const [modal, setModal] = useState(null); // 'autofill' | 'import' | 'types' | 'holidays' | { shift } | { date }
  const [panelDate, setPanelDate] = useState(null); // the day whose names are open
  const [monthConfirm, setMonthConfirm] = useState(false);

  // The filters live in the URL so a view can be shared and survives a reload.
  const fType = params.get('type') ?? '';
  const fGroup = params.get('group') ?? '';
  const fLevel = params.get('level') ?? '';
  const fPerson = params.get('person') ?? '';
  const setFilter = (key, value) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const filtered = Boolean(fType || fGroup || fLevel || fPerson);

  const start = toISO(new Date(cursor.year, cursor.month, 1));
  const end = toISO(new Date(cursor.year, cursor.month + 1, 0));
  const shifts = useShifts({
    start,
    end,
    shift_type_key: fType || undefined,
    fellow_id: fPerson || undefined,
    group_id: fGroup || undefined,
    level: fLevel ? Number(fLevel) : undefined,
  });
  const types = useShiftTypes();
  const groups = useGroups();
  const holidays = useHolidays();
  // Month status is a chief-only endpoint (403 for fellows), so only fetch it for the chief.
  const months = useCallMonths({ start, end }, isChief);
  const monthInfo = (months.data ?? []).find((m) => m.year === cursor.year && m.month === cursor.month + 1);
  const setMonth = useSetMonthStatus({ onSuccess: () => setMonthConfirm(false) });
  const holidayMap = Object.fromEntries((holidays.data ?? []).map((h) => [h.date, h.name]));

  // Open places are chief-only information; a program without groups or limits
  // keeps the calendar exactly as it was.
  const shiftTypes = types.data ?? [];
  const usesLimits = (groups.data?.length ?? 0) > 0 || shiftTypes.some((t) => t.eligible_levels?.length || t.eligible_group_ids?.length);
  // Several people a day crowd the cells too, with or without limits.
  const usesPanel = usesLimits || shiftTypes.some((t) => t.active && t.people_needed > 1);
  const coverage = useCoverage({ start, end }, isChief && usesPanel);
  const cover = coverage.data ? coverageMap(coverage.data) : null;
  const levels = [...new Set(fellows.map((f) => f.training_year).filter(Boolean))].sort((a, b) => a - b);

  const move = (delta) => {
    const date = new Date(cursor.year, cursor.month + delta, 1);
    setCursor({ year: date.getFullYear(), month: date.getMonth() });
  };
  const goToday = () => {
    const now = parseDate(todayISO());
    setCursor({ year: now.getFullYear(), month: now.getMonth() });
  };

  // In a large program a day click opens the names panel (the chief can add from
  // there); in a small one the calendar behaves as before: the chief adds.
  const onDayClick = usesPanel ? setPanelDate : isChief ? (date) => setModal({ date }) : null;
  const onChipClick = (shift) => {
    if (isChief) setModal({ shift });
    else if (shift.fellow_id === viewerId) navigate(`/requests?swap=${shift.id}`);
  };

  // New entries start in the month on screen; in the current month, from today.
  const today = todayISO();
  const from = start <= today && today <= end ? today : start;

  const actions = isChief && (
    <>
      <Button variant="primary" icon={Wand2} onClick={() => setModal('autofill')}>
        Auto-fill
      </Button>
      <Button icon={Plus} onClick={() => setModal({ date: from })}>
        Add shift
      </Button>
      <Button icon={Upload} onClick={() => setModal('import')}>
        Import CSV
      </Button>
      <a href={api.call.exportUrl} download className={EXPORT_CLASS}>
        <Download className="h-4 w-4" aria-hidden="true" />
        Export CSV
      </a>
      <IconButton icon={Settings2} label="Manage shift types" onClick={() => setModal('types')} />
      <IconButton icon={CalendarPlus} label="Add US holidays for a year" onClick={() => setModal('holidays')} />
    </>
  );

  return (
    <>
      <PageHeader
        title="Call & Weekends"
        description="Who covers which night, weekend and holiday"
        actions={actions}
      />

      <Card
        flush
        title={`${MONTHS[cursor.month]} ${cursor.year}`}
        actions={
          <span className="flex items-center gap-1">
            <IconButton icon={ChevronLeft} label="Previous month" onClick={() => move(-1)} />
            <Button size="sm" onClick={goToday}>
              Today
            </Button>
            <IconButton icon={ChevronRight} label="Next month" onClick={() => move(1)} />
          </span>
        }
      >
        {usesLimits && (
          <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2">
            <Select
              aria-label="Shift type"
              placeholder="All services"
              className="w-36 sm:w-44"
              value={fType}
              onChange={(e) => setFilter('type', e.target.value)}
              options={shiftTypes.filter((t) => t.active || t.key === fType).map((t) => ({ value: t.key, label: t.name }))}
            />
            <Select
              aria-label="Group"
              placeholder="All groups"
              className="w-36 sm:w-44"
              value={fGroup}
              onChange={(e) => setFilter('group', e.target.value)}
              options={(groups.data ?? []).map((g) => ({ value: g.id, label: g.name }))}
            />
            <Select
              aria-label="Level"
              placeholder="All levels"
              className="w-32 sm:w-36"
              value={fLevel}
              onChange={(e) => setFilter('level', e.target.value)}
              options={levels.map((level) => ({ value: String(level), label: `Level ${level}` }))}
            />
            <Select
              aria-label="Person"
              placeholder="Everyone"
              className="w-36 sm:w-44"
              value={fPerson}
              onChange={(e) => setFilter('person', e.target.value)}
              options={[
                ...fellows.filter((f) => f.id === viewerId).map((f) => ({ value: f.id, label: `Mine (${f.name})` })),
                ...fellows
                  .filter((f) => f.id !== viewerId)
                  .sort((a, b) => a.name.localeCompare(b.name))
                  .map((f) => ({ value: f.id, label: f.name })),
              ]}
            />
            {filtered && (
              <Button size="sm" variant="ghost" onClick={() => setParams(new URLSearchParams(), { replace: true })}>
                Clear filters
              </Button>
            )}
            {isChief && coverage.data && coverage.data.open_total > 0 && (
              <span className="ml-auto text-xs text-muted">
                <Badge tone="warning">{coverage.data.open_total} open</Badge>{' '}
                {coverage.data.open_total === 1 ? 'place' : 'places'} this month
              </span>
            )}
          </div>
        )}
        {isChief && monthInfo && (
          <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2">
            <Badge tone={monthInfo.status === 'draft' ? 'warning' : 'neutral'}>
              {monthInfo.status === 'draft' ? 'Draft' : 'Published'}
            </Badge>
            <span className="text-xs text-muted">
              {monthInfo.shift_count} {monthInfo.shift_count === 1 ? 'shift' : 'shifts'}
              {monthInfo.backup_week_count > 0 &&
                ` · ${monthInfo.backup_week_count} backup ${monthInfo.backup_week_count === 1 ? 'week' : 'weeks'}`}
              {monthInfo.status === 'draft' && ` · ${forms.many} cannot see this month`}
            </span>
            <Button size="sm" className="ml-auto" onClick={() => setMonthConfirm(true)}>
              {monthInfo.status === 'draft' ? 'Publish' : 'Hide as draft'}
            </Button>
          </div>
        )}
        <QueryState query={shifts}>
          {(rows) => (
            <>
              <div className="hidden sm:block">
                <MonthGrid
                  year={cursor.year}
                  month={cursor.month}
                  shifts={rows}
                  holidayMap={holidayMap}
                  today={todayISO()}
                  isChief={isChief}
                  viewerId={viewerId}
                  onDayClick={onDayClick}
                  onChipClick={onChipClick}
                  coverage={filtered ? null : cover}
                  compact={usesPanel && !fType && !fPerson}
                  panelMode={usesPanel}
                  shiftTypes={shiftTypes}
                />
              </div>
              <div className="sm:hidden">
                <ShiftList
                  shifts={rows}
                  holidayMap={holidayMap}
                  today={todayISO()}
                  isChief={isChief}
                  viewerId={viewerId}
                  onDayClick={onDayClick}
                  onChipClick={onChipClick}
                  byType={usesPanel}
                  coverage={filtered ? null : cover}
                  shiftTypes={shiftTypes}
                />
              </div>
            </>
          )}
        </QueryState>
      </Card>

      <BackupCard start={start} end={end} />
      {isChief && <AutofillRunsCard />}

      {!isChief && (
        <p className="mt-3 text-sm text-muted">
          Only published months are shown. Your own shifts are highlighted
          {viewerId ? '' : ' once you pick your name under “Viewing as” in the menu'}. Click one of them to swap it or
          give it away.
        </p>
      )}

      {monthConfirm && monthInfo && (
        <ConfirmModal
          title={
            monthInfo.status === 'draft'
              ? `Publish ${MONTHS[cursor.month]}?`
              : `Hide ${MONTHS[cursor.month]} as draft?`
          }
          confirmLabel={monthInfo.status === 'draft' ? 'Publish' : 'Hide as draft'}
          loading={setMonth.isPending}
          onConfirm={() =>
            setMonth.mutate({
              year: cursor.year,
              month: cursor.month + 1,
              status: monthInfo.status === 'draft' ? 'published' : 'draft',
            })
          }
          onClose={() => setMonthConfirm(false)}
        >
          {monthInfo.status === 'draft'
            ? `${forms.Many} will see ${countOf(monthInfo.shift_count)} at once, here and in the calendar feed.`
            : monthInfo.shift_count
              ? `${forms.Many} will stop seeing ${countOf(monthInfo.shift_count)} at once. Nothing is deleted.`
              : `${forms.Many} will not see this month until you publish it.`}
        </ConfirmModal>
      )}

      {panelDate && shifts.data && (
        <DayPanel
          date={panelDate}
          shifts={shifts.data.filter((s) => s.date === panelDate)}
          needs={filtered ? [] : Object.values(cover?.[panelDate] ?? {})}
          shiftTypes={shiftTypes}
          holiday={holidayMap[panelDate]}
          isChief={isChief}
          viewerId={viewerId}
          onChipClick={onChipClick}
          onAdd={(date, typeId) => setModal({ date, typeId })}
          onClose={() => setPanelDate(null)}
        />
      )}

      {modal === 'autofill' && (
        <AutoFillModal
          shiftTypes={shiftTypes}
          holidays={holidays.data ?? []}
          start={from}
          end={end}
          onClose={() => setModal(null)}
        />
      )}
      {modal === 'import' && <ImportModal shiftTypes={shiftTypes} onClose={() => setModal(null)} />}
      {modal === 'types' && <ShiftTypesModal shiftTypes={shiftTypes} onClose={() => setModal(null)} />}
      {modal === 'holidays' && <UsHolidaysModal onClose={() => setModal(null)} />}
      {modal?.shift && <ShiftModal shift={modal.shift} shiftTypes={shiftTypes} onClose={() => setModal(null)} />}
      {modal?.date && <ShiftModal date={modal.date} typeId={modal.typeId} shiftTypes={shiftTypes} onClose={() => setModal(null)} />}
    </>
  );
}