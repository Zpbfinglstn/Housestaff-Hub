import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CalendarDays, ChevronLeft, ChevronRight, Plus, Users } from 'lucide-react';
import { useConferenceSeries, useConferenceSessions, useConferenceTally } from '../api/hooks';
import { Button, Card, EmptyState, IconButton, PageHeader, QueryState, Table } from '../components/ui';
import { AddSessionModal } from '../components/conferences/AddSessionModal';
import { ConferenceDayList } from '../components/conferences/ConferenceDayList';
import { ConferenceGrid } from '../components/conferences/ConferenceGrid';
import { NewSeriesModal } from '../components/conferences/SeriesEditorModal';
import { SessionActionsModal } from '../components/conferences/SessionActionsModal';
import { SessionEditorModal } from '../components/conferences/SessionEditorModal';
import { useAuth } from '../contexts/AuthContext';
import { addDays, academicYear, formatDate, formatTime, parseDate, relativeDay, toISO, todayISO } from '../lib/dates';
import { wordForms } from '../lib/words';

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const UPCOMING_DAYS = 60;

/** The combined calendar: every session of every active series, in its colour. */
export default function ConferencesPage() {
  const forms = wordForms();
  const { isChief } = useAuth();
  const today = todayISO();
  const [cursor, setCursor] = useState(() => {
    const now = parseDate(today);
    return { year: now.getFullYear(), month: now.getMonth() };
  });
  // null | { date } (add) | { session } (edit)
  const [modal, setModal] = useState(null);

  const navigate = useNavigate();
  const { data: allSeries = [] } = useConferenceSeries({ include_archived: true });
  const series = allSeries.filter((s) => !s.archived);
  const archived = allSeries.filter((s) => s.archived);
  const start = toISO(new Date(cursor.year, cursor.month, 1));
  const end = toISO(new Date(cursor.year, cursor.month + 1, 0));
  const sessions = useConferenceSessions({ start, end });
  const upcoming = useConferenceSessions({ start: today, end: addDays(today, UPCOMING_DAYS) });
  const tally = useConferenceTally(academicYear());

  // A trainee may add sessions only where a series allows it; one-offs are chief-only.
  const canAdd = isChief || series.some((s) => s.trainees_can_schedule);

  const move = (delta) => {
    const date = new Date(cursor.year, cursor.month + delta, 1);
    setCursor({ year: date.getFullYear(), month: date.getMonth() });
  };
  const goToday = () => {
    const now = parseDate(today);
    setCursor({ year: now.getFullYear(), month: now.getMonth() });
  };

  const onDayClick = canAdd ? (date) => setModal({ date }) : undefined;
  const onSessionClick = (session) =>
    session.can_edit.length ? setModal({ session }) : navigate(`/conferences/${session.series_id}`);

  const upcomingItems = useMemo(
    () =>
      (upcoming.data ?? [])
        .filter((s) => s.status !== 'cancelled')
        .map((s) => ({
          id: s.id,
          date: s.date,
          time: s.start_time,
          title: s.display_title,
          series: s.series_name,
          presenters: s.presenters.map((p) => p.name).join(', '),
        }))
        .sort(
          (a, b) => a.date.localeCompare(b.date) || (a.time ?? '99:99').localeCompare(b.time ?? '99:99'),
        ),
    [upcoming.data],
  );

  const upcomingColumns = [
    {
      key: 'date',
      header: 'Date',
      render: (row) => (
        <span className="whitespace-nowrap">
          {formatDate(row.date)}
          <span className="block text-xs text-muted">{relativeDay(row.date, today)}</span>
        </span>
      ),
    },
    {
      key: 'title',
      header: 'What',
      render: (row) => (
        <>
          <span className="block font-medium">{row.title}</span>
          <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
            {row.series}
            {row.time && formatTime(row.time)}
            <span className="sm:hidden">{row.presenters}</span>
          </span>
        </>
      ),
    },
    { key: 'presenters', header: 'Presenter', hideOnPhone: true, render: (row) => row.presenters || '–' },
  ];

  const tallyRows = useMemo(
    () =>
      [...(tally.data?.rows ?? [])].sort((a, b) => a.total - b.total || a.name.localeCompare(b.name)),
    [tally.data],
  );

  const tallyColumns = [
    { key: 'name', header: forms.One, render: (row) => <span className="font-medium">{row.name}</span> },
    { key: 'presented', header: 'Presented', align: 'right' },
    { key: 'upcoming', header: 'Upcoming', align: 'right' },
    { key: 'total', header: 'Total', align: 'right' },
  ];

  return (
    <>
      <PageHeader
        title="Conferences"
        description="All conferences and deadlines in one calendar"
        actions={
          <>
            {isChief && (
              <Button icon={Plus} onClick={() => setModal({ series: true })}>
                New conference
              </Button>
            )}
            {canAdd && (
              <Button variant="primary" icon={Plus} onClick={() => setModal({ date: today })}>
                Add session
              </Button>
            )}
          </>
        }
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
        <QueryState query={sessions}>
          {(rows) => (
            <>
              <div className="hidden sm:block">
                <ConferenceGrid
                  year={cursor.year}
                  month={cursor.month}
                  sessions={rows}
                  today={today}
                  onDayClick={onDayClick}
                  onSessionClick={onSessionClick}
                />
              </div>
              <div className="sm:hidden">
                <ConferenceDayList
                  year={cursor.year}
                  month={cursor.month}
                  sessions={rows}
                  today={today}
                  onDayClick={onDayClick}
                  onSessionClick={onSessionClick}
                />
              </div>
            </>
          )}
        </QueryState>
      </Card>

      <div className="mt-4 grid items-start gap-4 lg:grid-cols-2">
        <Card title="Upcoming" icon={CalendarDays} flush>
          <QueryState query={upcoming}>
            {() =>
              upcomingItems.length ? (
                <div className="max-h-[32rem] overflow-y-auto">
                  <Table caption="Upcoming conferences" columns={upcomingColumns} rows={upcomingItems} />
                </div>
              ) : (
                <EmptyState icon={CalendarDays} title={`Nothing in the next ${UPCOMING_DAYS} days`}>
                  {canAdd ? 'Add a session with the button above.' : 'The chief adds sessions.'}
                </EmptyState>
              )
            }
          </QueryState>
        </Card>

        <Card title="Who has presented" icon={Users} flush>
          <QueryState query={tally}>
            {(data) => (
              <>
                {tallyRows.length ? (
                  <div className="max-h-[32rem] overflow-y-auto">
                    <Table
                      caption="Presenter tally"
                      columns={tallyColumns}
                      rows={tallyRows}
                      rowKey={(row) => row.fellow_id ?? row.name}
                    />
                  </div>
                ) : (
                  <EmptyState icon={Users} title={`No active ${forms.many} to count`} />
                )}
                {data.others?.length > 0 && (
                  <p className="border-t border-line px-4 py-2 text-xs text-muted">
                    Also presented:{' '}
                    {data.others.map((row) => `${row.name} (${row.total})`).join(', ')}
                  </p>
                )}
              </>
            )}
          </QueryState>
        </Card>
      </div>

      {/* Not in the menu any more, so this is the way back to them. */}
      {archived.length > 0 && (
        <p className="mt-4 text-sm text-muted">
          Archived:{' '}
          {archived.map((s, index) => (
            <span key={s.id}>
              {index > 0 && ', '}
              <Link to={`/conferences/${s.id}`} className="font-medium text-accent hover:underline">
                {s.name}
              </Link>
            </span>
          ))}
        </p>
      )}

      {modal?.date && <AddSessionModal date={modal.date} onClose={() => setModal(null)} />}
      {modal?.series && <NewSeriesModal onClose={() => setModal(null)} />}
      {modal?.session && (
        <SessionEditorModal
          session={modal.session}
          onManage={isChief ? (session) => setModal({ manage: session }) : undefined}
          onClose={() => setModal(null)}
        />
      )}
      {modal?.manage && <SessionActionsModal session={modal.manage} onClose={() => setModal(null)} />}
    </>
  );
}