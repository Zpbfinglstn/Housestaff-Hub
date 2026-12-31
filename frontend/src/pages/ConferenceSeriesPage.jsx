import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { CalendarCog, CalendarDays, MapPin, Pencil, Plus, Undo2, UserRoundPlus, Users } from 'lucide-react';
import {
  useConferencePushBacks,
  useConferenceSeriesOne,
  useConferenceSessions,
  useConferenceTally,
  useUndoPush,
} from '../api/hooks';
import { Badge, Button, Card, EmptyState, IconButton, PageHeader, QueryState, Table } from '../components/ui';
import { AddSessionModal } from '../components/conferences/AddSessionModal';
import { EditSeriesModal } from '../components/conferences/SeriesEditorModal';
import { SessionActionsModal } from '../components/conferences/SessionActionsModal';
import { SessionEditorModal } from '../components/conferences/SessionEditorModal';
import { SuggestModal } from '../components/conferences/SuggestModal';
import { useAuth } from '../contexts/AuthContext';
import { academicYear, formatDate, formatTime, formatTimestamp, todayISO } from '../lib/dates';
import { wordForms } from '../lib/words';

const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const MONTH_WEEKS = { 1: 'first', 2: 'second', 3: 'third', 4: 'fourth', '-1': 'last' };

/** "Every 2 weeks on Friday, 12:00 PM, Room 4." */
function rhythmText(series) {
  const day = WEEKDAYS[series.weekday];
  const rule =
    series.recurrence === 'weekly'
      ? `Every ${series.interval_weeks === 1 ? day : `${series.interval_weeks} weeks on ${day}`}`
      : series.recurrence === 'monthly'
        ? `Every ${MONTH_WEEKS[series.month_week]} ${day} of the month`
        : null;
  const text = [rule, series.start_time && formatTime(series.start_time), series.location].filter(Boolean).join(', ');
  return text ? `${text}.` : '';
}

/** One session row: date, time, place, presenters, topic, links, articles, cancelled state. */
function SessionRow({ session, places, onEdit, onManage }) {
  const cancelled = session.status === 'cancelled';
  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="text-sm font-medium">
          {formatDate(session.date, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' })}
        </span>
        <span className="text-xs text-muted">
          {session.start_time ? formatTime(session.start_time) : 'All day'}
        </span>
        {cancelled && <Badge tone="danger">Cancelled</Badge>}
        {session.holiday && <Badge tone="warning">Holiday: {session.holiday}</Badge>}
        {onManage && (
          <IconButton
            icon={CalendarCog}
            label={`Move, cancel or restore the session of ${formatDate(session.date)}`}
            className="ml-auto"
            onClick={() => onManage(session)}
          />
        )}
        {onEdit && (
          <IconButton
            icon={Pencil}
            label={`Edit the session of ${formatDate(session.date)}`}
            className={onManage ? '' : 'ml-auto'}
            onClick={() => onEdit(session)}
          />
        )}
      </div>

      {/* Every row repeating the conference's own name would say nothing. */}
      <p
        className={`mt-1 text-sm [overflow-wrap:anywhere] ${
          cancelled ? 'text-muted line-through' : session.title || session.articles.length ? 'font-medium' : 'text-muted'
        }`}
      >
        {session.title || session.articles.length ? session.display_title : 'No topic yet'}
      </p>

      {(session.presenters.length > 0 || places > 0) && (
        <p className="mt-0.5 text-sm [overflow-wrap:anywhere]">
          {session.presenters.length ? (
            session.presenters.map((p) => (p.on_time_off ? `${p.name} (on time off)` : p.name)).join(', ')
          ) : (
            <span className="text-muted">No presenter yet</span>
          )}
          {session.presenters.length > 0 && session.open_places > 0 && !cancelled && (
            <span className="text-muted"> · {session.open_places} more needed</span>
          )}
        </p>
      )}
      {session.note && (
        <p className="mt-0.5 whitespace-pre-line text-xs text-muted [overflow-wrap:anywhere]">{session.note}</p>
      )}
      {session.location && (
        <p className="mt-0.5 flex items-center gap-1 text-xs text-muted">
          <MapPin className="h-3 w-3 shrink-0" aria-hidden="true" />
          {session.location}
        </p>
      )}

      {(session.links.length > 0 || session.articles.length > 0) && (
        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
          {session.links.map((link) => (
            <a
              key={link.url}
              href={link.url}
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium text-accent hover:underline"
            >
              {link.title}
            </a>
          ))}
          {session.articles.map((article) => (
            <Link key={article.id} to={`/articles/${article.id}`} className="text-accent hover:underline">
              {article.title}
            </Link>
          ))}
        </div>
      )}
    </li>
  );
}

const FIRST_ROWS = 8; // a weekly conference has 52 sessions ahead

function SessionList({ sessions, places, emptyText, onEdit, onManage }) {
  const [all, setAll] = useState(false);
  if (!sessions.length) {
    return <EmptyState icon={CalendarDays} title="Nothing here">{emptyText}</EmptyState>;
  }
  return (
    <>
      <ul className="divide-y divide-line">
        {(all ? sessions : sessions.slice(0, FIRST_ROWS)).map((session) => (
          <SessionRow
            key={session.id}
            session={session}
            places={places}
            onEdit={session.can_edit.length ? onEdit : undefined}
            onManage={onManage}
          />
        ))}
      </ul>
      {sessions.length > FIRST_ROWS && (
        <div className="border-t border-line px-4 py-2">
          <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>
            {all ? 'Show fewer' : `Show all ${sessions.length}`}
          </Button>
        </div>
      )}
    </>
  );
}

/** Recent push-backs of one series, newest first; undo where not undone yet. (chief) */
function PushBackList({ seriesId }) {
  const pushes = useConferencePushBacks(seriesId);
  const undo = useUndoPush();
  return (
    <QueryState query={pushes}>
      {(rows) =>
        rows.length ? (
          <ul className="divide-y divide-line">
            {rows.map((push) => (
              <li key={push.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5">
                <span className="text-sm">
                  {formatDate(push.from_date)} → {push.new_date ? formatDate(push.new_date) : 'cancelled'}
                </span>
                <span className="text-xs text-muted">
                  {push.moved_count} {push.moved_count === 1 ? 'session' : 'sessions'} moved ·{' '}
                  {formatTimestamp(push.created_at)}
                </span>
                {push.undone_at ? (
                  <Badge tone="neutral">Undone</Badge>
                ) : (
                  <Button
                    size="sm"
                    icon={Undo2}
                    className="ml-auto"
                    loading={undo.isPending}
                    onClick={() => undo.mutate(push.id)}
                  >
                    Undo
                  </Button>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState icon={CalendarDays} title="No push-backs yet">
            Cancelling or moving a session with “push back” shows up here, and can be undone.
          </EmptyState>
        )
      }
    </QueryState>
  );
}

/** Who has presented in this series: every active trainee, zeros included. */
function SeriesTally({ seriesId }) {
  const forms = wordForms();
  const tally = useConferenceTally({ series_id: seriesId, ...academicYear() });
  const rows = [...(tally.data?.rows ?? [])].sort((a, b) => a.total - b.total || a.name.localeCompare(b.name));
  const columns = [
    { key: 'name', header: forms.One, render: (row) => <span className="font-medium">{row.name}</span> },
    { key: 'presented', header: 'Presented', align: 'right' },
    { key: 'upcoming', header: 'Upcoming', align: 'right' },
    { key: 'total', header: 'Total', align: 'right' },
  ];
  return (
    <QueryState query={tally}>
      {(data) => (
        <>
          {rows.length ? (
            <div className="max-h-96 overflow-y-auto">
              <Table caption="Who has presented" columns={columns} rows={rows} rowKey={(row) => row.fellow_id ?? row.name} />
            </div>
          ) : (
            <EmptyState icon={Users} title={`No active ${forms.many} to count`}>
              Add people on the People page and they will show up here.
            </EmptyState>
          )}
          {data.others?.length > 0 && (
            <p className="border-t border-line px-4 py-2 text-xs text-muted">
              Also presented: {data.others.map((row) => `${row.name} (${row.total})`).join(', ')}
            </p>
          )}
        </>
      )}
    </QueryState>
  );
}

/** One conference's own page: description, upcoming sessions, then past ones. */
export default function ConferenceSeriesPage() {
  const { seriesId } = useParams();
  const { isChief } = useAuth();
  const series = useConferenceSeriesOne(seriesId);
  const today = todayISO();
  // The whole series, past and future: one series is a small list, and the
  // server tops sessions up about a year ahead.
  const sessions = useConferenceSessions({ series_id: seriesId });
  const [editing, setEditing] = useState(null);
  const [managing, setManaging] = useState(null);
  const [adding, setAdding] = useState(false);
  const [editingSeries, setEditingSeries] = useState(false);
  const [suggesting, setSuggesting] = useState(false);

  return (
    <QueryState query={series}>
      {(data) => {
        return (
          <>
            <PageHeader
              title={
                <span className="flex items-center gap-2">
                  <span
                    aria-hidden="true"
                    className="h-3 w-3 shrink-0 rounded-full"
                    style={{ backgroundColor: data.color }}
                  />
                  {data.name}
                  {data.archived && <Badge tone="neutral">Archived</Badge>}
                </span>
              }
              description={[data.description, rhythmText(data)].filter(Boolean).join(' ')}
              actions={
                <>
                  {!data.archived && (isChief || data.trainees_can_schedule) && (
                    <Button icon={Plus} onClick={() => setAdding(true)}>
                      Add session
                    </Button>
                  )}
                  {isChief && (
                  <>
                    {data.presenters_per_session > 0 && !data.archived && (
                      <Button icon={UserRoundPlus} onClick={() => setSuggesting(true)}>
                        Suggest presenters
                      </Button>
                    )}
                    <Button icon={Pencil} onClick={() => setEditingSeries(true)}>
                      Edit conference
                    </Button>
                  </>
                  )}
                </>
              }
            />

            <QueryState query={sessions}>
              {(rows) => {
                const upcoming = rows.filter((s) => s.date >= today);
                const past = rows.filter((s) => s.date < today).reverse(); // newest first
                const manage = isChief ? setManaging : undefined;
                return (
                  <div className="grid items-start gap-4">
                    <Card title="Upcoming" icon={CalendarDays} flush>
                      <SessionList
                        key={`upcoming-${seriesId}`}
                        sessions={upcoming}
                        places={data.presenters_per_session}
                        emptyText={isChief ? 'No sessions ahead. Add dates under “Edit conference”.' : 'No sessions ahead.'}
                        onEdit={setEditing}
                        onManage={manage}
                      />
                    </Card>
                    <Card title="Past" icon={CalendarDays} flush>
                      <SessionList
                        key={`past-${seriesId}`}
                        sessions={past}
                        places={data.presenters_per_session}
                        emptyText="No past sessions."
                        onEdit={setEditing}
                        onManage={manage}
                      />
                    </Card>
                    {isChief && (
                      <Card title="Recent push-backs" icon={CalendarDays} flush>
                        <PushBackList seriesId={seriesId} />
                      </Card>
                    )}
                    <Card title="Who has presented" icon={Users} flush>
                      <SeriesTally seriesId={seriesId} />
                    </Card>
                  </div>
                );
              }}
            </QueryState>
            {editing && (
              <SessionEditorModal
                session={editing}
                onManage={
                  isChief
                    ? (session) => {
                        setEditing(null);
                        setManaging(session);
                      }
                    : undefined
                }
                onClose={() => setEditing(null)}
              />
            )}
            {adding && <AddSessionModal seriesId={seriesId} onClose={() => setAdding(false)} />}
            {managing && <SessionActionsModal session={managing} onClose={() => setManaging(null)} />}
            {editingSeries && <EditSeriesModal series={data} onClose={() => setEditingSeries(false)} />}
            {suggesting && <SuggestModal seriesId={seriesId} onClose={() => setSuggesting(false)} />}
          </>
        );
      }}
    </QueryState>
  );
}