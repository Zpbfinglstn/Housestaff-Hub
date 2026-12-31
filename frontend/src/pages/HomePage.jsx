import { Link } from 'react-router-dom';
import {
  CalendarDays,
  ExternalLink,
  FlaskConical,
  Inbox,
  Link as LinkIcon,
  Megaphone,
  Moon,
  Pin,
  Repeat,
  UserRound,
  Users,
} from 'lucide-react';
import { useDashboard, useResources } from '../api/hooks';
import { stageLabel } from '../components/projects/constants';
import { ViewerPicker } from '../components/shell/Sidebar';
import { Badge, Button, Card, PageHeader, QueryState, ShiftDot, Table } from '../components/ui';
import { useAuth } from '../contexts/AuthContext';
import { useViewer } from '../contexts/ViewerContext';
import { addDays, formatDate, formatRange, formatTime, parseDate, relativeDay } from '../lib/dates';
import { EVENT_KINDS, labelFor } from '../lib/labels';
import { wordForms } from '../lib/words';

const Quiet = ({ children }) => <p className="text-sm text-muted">{children}</p>;

// ── Call ──────────────────────────────────────────────
function OnCallList({ shifts, viewerId, large = false }) {
  if (!shifts.length) return <Quiet>Nobody is scheduled.</Quiet>;
  return (
    <ul className={large ? 'space-y-3' : 'space-y-1.5'}>
      {shifts.map((shift) => (
        <li key={shift.id} className="flex items-baseline gap-2.5">
          <ShiftDot color={shift.shift_type_color} />
          <span className="min-w-0 flex-1">
            <span className={large ? 'text-lg font-semibold leading-tight' : 'text-sm font-medium'}>
              {shift.fellow_name}
            </span>
            {shift.fellow_id === viewerId && (
              <Badge tone="accent" className="ml-2 align-middle">
                You
              </Badge>
            )}
            {shift.draft && (
              <Badge tone="warning" className="ml-2 align-middle">
                Draft
              </Badge>
            )}
            <span className={`text-muted ${large ? 'block text-sm' : 'ml-2 text-xs'}`}>{shift.shift_type_name}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

function WeekendCard({ start, shifts, viewerId }) {
  const days = [start, addDays(start, 1)];
  return (
    <Card title={`Weekend, ${formatRange(days[0], days[1])}`} icon={Users}>
      <div className="space-y-4">
        {days.map((day) => (
          <div key={day}>
            <h3 className="mb-1.5 text-xs font-medium text-muted">{formatDate(day, { weekday: 'long' })}</h3>
            <OnCallList shifts={shifts.filter((s) => s.date === day)} viewerId={viewerId} />
          </div>
        ))}
      </div>
    </Card>
  );
}

function MyShiftsCard({ shifts, today }) {
  const { viewer } = useViewer();
  return (
    <Card
      title="Your next shifts"
      icon={UserRound}
      actions={
        viewer && (
          <Button size="sm" variant="ghost" to="/requests" className="-mr-2">
            Request a change
          </Button>
        )
      }
    >
      {!viewer && (
        <div className="space-y-3">
          <Quiet>Choose your name to see your own shifts. This browser remembers it.</Quiet>
          <ViewerPicker label="Your name" />
        </div>
      )}
      {viewer && !shifts.length && <Quiet>No upcoming shifts.</Quiet>}
      {viewer && shifts.length > 0 && (
        <ul className="space-y-2">
          {shifts.map((shift) => (
            <li key={shift.id} className="flex items-center gap-2.5 text-sm">
              <ShiftDot color={shift.shift_type_color} />
              <span className="w-24 shrink-0 font-medium tabular-nums">{formatDate(shift.date)}</span>
              <span className="min-w-0 flex-1 truncate text-muted">{shift.shift_type_name}</span>
              <span className="shrink-0 text-xs text-muted">{relativeDay(shift.date, today)}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

// ── Agenda ────────────────────────────────────────────
function AgendaItem({ item }) {
  const kind = item.series_id ? null : labelFor(EVENT_KINDS, item.event_kind);
  const details = [item.start_time && formatTime(item.start_time), item.presenter_name, item.location];
  return (
    <li className="flex flex-wrap items-start gap-x-3 gap-y-1 py-2.5">
      <div className="min-w-0 flex-1 basis-40">
        <p className="text-sm font-medium [overflow-wrap:anywhere]">{item.title}</p>
        <p className="text-sm text-muted [overflow-wrap:anywhere]">
          {details.filter(Boolean).join(' · ') || 'All day'}
        </p>
      </div>
      {item.holiday && <Badge tone="warning">{item.holiday}</Badge>}
      {kind ? (
        <Badge tone={kind.tone}>{kind.label}</Badge>
      ) : (
        <Link
          to={`/conferences/${item.series_id}`}
          className="flex min-w-0 max-w-full items-center gap-1.5 text-xs font-medium text-muted hover:text-ink hover:underline touch:min-h-10"
        >
          <span
            aria-hidden="true"
            className="h-2 w-2 shrink-0 rounded-full"
            style={{ backgroundColor: item.color }}
          />
          <span className="truncate">{item.series_name}</span>
        </Link>
      )}
    </li>
  );
}

function AgendaCard({ items, today }) {
  const days = [...new Set(items.map((item) => item.date))];
  return (
    <Card
      title="Next two weeks"
      icon={CalendarDays}
      flush
      actions={
        <Button size="sm" variant="ghost" to="/conferences" className="-mr-2">
          All conferences
        </Button>
      }
    >
      {!days.length && (
        <div className="p-4">
          <Quiet>No conferences or deadlines in the next two weeks.</Quiet>
        </div>
      )}
      <div className="divide-y divide-line">
        {days.map((day) => (
          <div key={day} className="flex gap-4 px-4 py-1">
            <div className="w-16 shrink-0 py-2.5">
              <p className="text-sm font-semibold tabular-nums">
                {formatDate(day, { weekday: 'short' })} {parseDate(day).getDate()}
              </p>
              <p className="text-xs text-muted">{relativeDay(day, today)}</p>
            </div>
            <ul className="min-w-0 flex-1 divide-y divide-line">
              {items
                .filter((item) => item.date === day)
                .map((item) => (
                  <AgendaItem key={`${item.kind}-${item.id}`} item={item} />
                ))}
            </ul>
          </div>
        ))}
      </div>
    </Card>
  );
}

const rotationColumns = () => [
  { key: 'fellow_name', header: wordForms().One, render: (row) => <span className="font-medium">{row.fellow_name}</span> },
  { key: 'rotation', header: 'Rotation', render: (row) => row.rotation || '–' },
  { key: 'am', header: 'Morning', render: (row) => row.am || '–' },
  { key: 'pm', header: 'Afternoon', render: (row) => row.pm || '–' },
];

// ── Side column ───────────────────────────────────────
function AnnouncementsCard({ announcements }) {
  const { isChief } = useAuth();
  if (!announcements.length && !isChief) return null;
  return (
    <Card
      title="Announcements"
      icon={Megaphone}
      flush
      actions={
        isChief && (
          <Button size="sm" variant="ghost" to="/announcements" className="-mr-2">
            Manage
          </Button>
        )
      }
    >
      {!announcements.length && (
        <div className="p-4">
          <Quiet>Nothing posted.</Quiet>
        </div>
      )}
      <ul className="divide-y divide-line">
        {announcements.map((item) => (
          <li key={item.id} className="px-4 py-3">
            <p className="flex items-start gap-1.5 text-sm font-medium">
              {item.pinned && (
                <Pin className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent" role="img" aria-label="Pinned" />
              )}
              {item.title}
            </p>
            <p className="mt-0.5 whitespace-pre-line break-words text-sm text-muted">{item.body}</p>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function RequestsCard({ timeOff, swaps, documents }) {
  const { isChief } = useAuth();
  const rows = [
    ['Time off', timeOff],
    ['Shift swaps', swaps],
  ];
  return (
    <Card
      title={isChief ? 'Waiting for your decision' : 'Requests waiting for the chief'}
      icon={Inbox}
      actions={
        <Button size="sm" variant="ghost" to="/requests" className="-mr-2">
          Open
        </Button>
      }
    >
      <dl className="space-y-2 text-sm">
        {rows.map(([label, count]) => (
          <div key={label} className="flex items-center justify-between">
            <dt className="text-muted">{label}</dt>
            <dd>
              <Badge tone={count ? 'warning' : 'neutral'}>{count}</Badge>
            </dd>
          </div>
        ))}
        {documents > 0 && (
          <div className="flex items-center justify-between">
            <dt>
              <Link to="/documents" className="inline-flex items-center text-accent hover:underline touch:min-h-10">
                Documents with a warning
              </Link>
            </dt>
            <dd>
              <Badge tone="warning">{documents}</Badge>
            </dd>
          </div>
        )}
      </dl>
    </Card>
  );
}

function ProjectTargetsCard({ projects, today }) {
  if (!projects.length) return null;
  return (
    <Card title="Project target dates" icon={FlaskConical} flush>
      <ul className="divide-y divide-line">
        {projects.map((project) => (
          <li key={project.id}>
            <Link to={`/projects?open=${project.id}`} className="block px-4 py-2.5 hover:bg-raised">
              <span className="block text-sm font-medium">{project.title}</span>
              <span className="text-sm text-muted">
                {stageLabel(project.stage)} · {formatDate(project.target_date, { month: 'short', day: 'numeric' })} (
                {relativeDay(project.target_date, today)})
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function LinksCard() {
  const { data: links = [] } = useResources();
  if (!links.length) return null;
  return (
    <Card title="Links" icon={LinkIcon} flush>
      <ul className="py-1.5">
        {links.map((link) => (
          <li key={link.id}>
            <a
              href={link.url}
              target="_blank"
              rel="noopener noreferrer"
              className="flex items-center gap-2 px-4 py-1.5 text-sm hover:bg-raised touch:min-h-10"
            >
              <span className="min-w-0 flex-1 font-medium text-accent">{link.title}</span>
              {link.category && <span className="max-w-[40%] truncate text-xs text-muted">{link.category}</span>}
              <ExternalLink className="h-3.5 w-3.5 shrink-0 text-muted" aria-label="opens in a new tab" />
            </a>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export default function HomePage() {
  const { viewerId } = useViewer();
  const dashboard = useDashboard(viewerId);

  return (
    <QueryState query={dashboard}>
      {(data) => (
        <>
          <PageHeader
            title="Home"
            description={formatDate(data.today, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })}
          />

          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            <Card title="On call today" icon={Moon}>
              <OnCallList shifts={data.on_call_today} viewerId={viewerId} large />
              {data.backup && (
                <p className="mt-3 border-t border-line pt-2 text-xs text-muted">
                  Weekly backup: <span className="font-medium text-ink">{data.backup.fellow_name}</span> (
                  {formatRange(data.backup.week_start, data.backup.week_end)})
                  {data.backup.draft && (
                    <Badge tone="warning" className="ml-1.5 align-middle">
                      Draft
                    </Badge>
                  )}
                </p>
              )}
            </Card>
            <WeekendCard start={data.next_weekend_start} shifts={data.next_weekend} viewerId={viewerId} />
            <MyShiftsCard shifts={data.fellow_shifts} today={data.today} />
          </div>

          <div className="mt-4 grid items-start gap-4 xl:grid-cols-3">
            <div className="min-w-0 space-y-4 xl:col-span-2">
              <AgendaCard items={data.upcoming} today={data.today} />
              {data.rotations_today.length > 0 && (
                <Card title="Rotations today" icon={Repeat} flush>
                  <Table
                    caption="Rotations today"
                    columns={rotationColumns()}
                    rows={data.rotations_today}
                    rowKey={(row) => row.fellow_name}
                  />
                </Card>
              )}
            </div>
            <div className="min-w-0 space-y-4">
              <AnnouncementsCard announcements={data.announcements} />
              <RequestsCard
                timeOff={data.pending_time_off}
                swaps={data.pending_swaps}
                documents={data.pending_documents} // 0 unless a chief asks
              />
              <ProjectTargetsCard
                projects={data.project_targets.filter((p) => p.stage !== 'complete')}
                today={data.today}
              />
              <LinksCard />
            </div>
          </div>
        </>
      )}
    </QueryState>
  );
}
