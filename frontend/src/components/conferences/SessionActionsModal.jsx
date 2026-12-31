import { useState } from 'react';
import { CalendarArrowRight, CalendarCheck, CalendarX, Undo2 } from 'lucide-react';
import {
  useFromHere,
  usePushBack,
  usePushBackPreview,
  useUndoPush,
  useUpdateConferenceSession,
} from '../../api/hooks';
import { Button, Input, Modal, PhiNotice } from '../ui';
import { ChangeSummary, MoveList } from './ChangeSummary';
import { formatDate } from '../../lib/dates';

/**
 * The chief's controls for one session: move or cancel it — just this one, or
 * pushing everyone after it back (previewed first, as the contract asks) —
 * restore a cancelled session, undo a push, and change this session and all
 * future ones. Trainees never see this; the server would refuse anyway.
 */
export function SessionActionsModal({ session, onClose }) {
  const cancelled = session.status === 'cancelled';
  // The server refuses a push for a cancelled session and for an entry without a conference.
  const canPush = !cancelled && Boolean(session.series_id);
  // After a push the session given here has another date: 'pushDone' never leads back to 'main'.
  const [view, setView] = useState('main'); // main | pushPreview | pushDone | herePreview
  const [planKind, setPlanKind] = useState(null); // move | cancel
  const [plan, setPlan] = useState(null);
  const [newDate, setNewDate] = useState(session.date);
  const [extraDate, setExtraDate] = useState('');
  const [applied, setApplied] = useState(null);
  const [here, setHere] = useState({
    date: session.date,
    start_time: (session.start_time ?? '').slice(0, 5),
    location: session.location ?? '',
  });
  const [herePreview, setHerePreview] = useState(null);

  const update = useUpdateConferenceSession();
  const previewPush = usePushBackPreview();
  const pushBack = usePushBack();
  const undoPush = useUndoPush();
  const fromHere = useFromHere();

  const moveDate = newDate && newDate !== session.date;
  const laterDate = moveDate && newDate > session.date;
  const needsExtra = Boolean(plan?.needs_date) && !extraDate;

  const startPushPreview = (kind) => {
    const body = kind === 'move' ? { id: session.id, new_date: newDate } : { id: session.id };
    previewPush.mutate(body, {
      onSuccess: (data) => {
        setPlan(data);
        setPlanKind(kind);
        setView('pushPreview');
      },
    });
  };

  const applyPush = () => {
    const body = { id: session.id, plan_id: plan.plan_id };
    if (planKind === 'move') body.new_date = newDate;
    if (plan.needs_date) body.extra_date = extraDate;
    pushBack.mutate(body, {
      onSuccess: (data) => {
        setApplied(data);
        setView('pushDone');
      },
    });
  };

  const undoApplied = () => {
    if (applied?.push) undoPush.mutate(applied.push.id, { onSuccess: onClose });
    else {
      // Nobody else moved: the contract says undo with a plain PUT.
      const body = planKind === 'move' ? { date: session.date } : { status: 'scheduled' };
      update.mutate({ id: session.id, ...body }, { onSuccess: onClose });
    }
  };

  const previewHere = () => {
    const body = { id: session.id, preview: true };
    if (here.date && here.date !== session.date) body.date = here.date;
    if (here.start_time) body.start_time = here.start_time;
    else body.start_time = null;
    if (here.location.trim()) body.location = here.location.trim();
    else body.location = null;
    fromHere.mutate(body, { onSuccess: (data) => { setHerePreview(data); setView('herePreview'); } });
  };

  const applyHere = () => {
    const body = { id: session.id };
    if (here.date && here.date !== session.date) body.date = here.date;
    if (here.start_time) body.start_time = here.start_time;
    else body.start_time = null;
    if (here.location.trim()) body.location = here.location.trim();
    else body.location = null;
    fromHere.mutate(body, { onSuccess: onClose });
  };

  if (view === 'pushDone') {
    return (
      <Modal
        title={applied?.push ? 'Pushed back' : 'Done'}
        onClose={onClose}
        footer={
          <>
            <Button onClick={onClose}>Close</Button>
            <Button icon={Undo2} loading={undoPush.isPending || update.isPending} onClick={undoApplied}>
              Undo
            </Button>
          </>
        }
      >
        <p className="text-sm">
          {applied?.push
            ? `${applied.push.moved_count} ${applied.push.moved_count === 1 ? 'session' : 'sessions'} moved after it. Undo puts them all back.`
            : 'Only this session changed. Undo puts it back.'}
        </p>
      </Modal>
    );
  }

  if (view === 'pushPreview') {
    return (
      <Modal
        title={planKind === 'move' ? 'Push back after the move' : 'Push back after the cancellation'}
        description="Exactly what would change. Nothing is saved until you apply."
        onClose={onClose}
        footer={
          <>
            <Button onClick={() => setView('main')}>Back</Button>
            <Button
              variant="primary"
              loading={pushBack.isPending}
              disabled={needsExtra}
              onClick={applyPush}
            >
              Apply
            </Button>
          </>
        }
      >
        {!plan.pushes_others && (
          <p className="text-sm text-muted">Nobody else is affected — only this session changes.</p>
        )}
        {plan.moves.length > 0 && <MoveList moves={plan.moves} />}
        {plan.absorbed && (
          <p className="text-sm text-muted">
            The open session on {formatDate(plan.absorbed.date)} takes up the shift
            {plan.absorbed.note ? ' and keeps its note' : ''}
            {plan.absorbed.links ? ` and its ${plan.absorbed.links} link(s)` : ''}.
          </p>
        )}
        {plan.added_date && (
          <p className="text-sm text-muted">
            No open session was left, so {formatDate(plan.added_date)} is added at the end for the last talk.
          </p>
        )}
        {plan.needs_date && (
          <div className="rounded-md border border-line bg-raised p-3">
            <p className="mb-2 text-sm">
              This conference has no free date after that, so choose one for the last talk.
            </p>
            <Input
              label="Date for the last talk"
              type="date"
              required
              hint={`After ${formatDate(plan.moves[plan.moves.length - 1].from_date)}`}
              value={extraDate}
              onChange={(e) => setExtraDate(e.target.value)}
            />
          </div>
        )}
        {plan.cancelled_date && (
          <p className="text-sm text-muted">
            {formatDate(plan.cancelled_date)} stays in the calendar as cancelled.
          </p>
        )}
        {plan.freed_date && (
          <p className="text-sm text-muted">After the move, no session is left on {formatDate(plan.freed_date)}.</p>
        )}
      </Modal>
    );
  }

  if (view === 'herePreview') {
    return (
      <Modal
        title="This and all future sessions"
        description="Exactly what would change. Nothing is saved until you apply."
        onClose={onClose}
        footer={
          <>
            <Button onClick={() => setView('main')}>Back</Button>
            <Button variant="primary" loading={fromHere.isPending} onClick={applyHere}>
              Apply
            </Button>
          </>
        }
      >
        <ChangeSummary data={herePreview} />
      </Modal>
    );
  }

  return (
    <Modal
      title={`Session · ${formatDate(session.date, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' })}`}
      description={session.display_title}
      onClose={onClose}
      size="lg"
    >
      <PhiNotice />

      <section>
        <h3 className="text-sm font-semibold">Move to another date</h3>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          <Input label="New date" type="date" value={newDate} onChange={(e) => setNewDate(e.target.value)} />
        </div>
        <div className="mt-2 flex flex-wrap gap-2">
          <Button
            icon={CalendarArrowRight}
            loading={update.isPending}
            disabled={!moveDate}
            onClick={() => update.mutate({ id: session.id, date: newDate }, { onSuccess: onClose })}
          >
            Move only this one
          </Button>
          {canPush && (
            <Button
              icon={CalendarArrowRight}
              loading={previewPush.isPending}
              disabled={!laterDate}
              onClick={() => startPushPreview('move')}
            >
              Move and push everyone back
            </Button>
          )}
        </div>
        {canPush && !laterDate && (
          <p className="mt-1 text-xs text-muted">
            Pushing everyone back needs a date after {formatDate(session.date)}. You see a preview first.
          </p>
        )}
      </section>

      <section className="border-t border-line pt-3">
        <h3 className="text-sm font-semibold">{cancelled ? 'Restore' : 'Cancel'}</h3>
        {cancelled ? (
          <Button
            icon={CalendarCheck}
            className="mt-2"
            loading={update.isPending}
            onClick={() => update.mutate({ id: session.id, status: 'scheduled' }, { onSuccess: onClose })}
          >
            Restore this session
          </Button>
        ) : (
          <div className="mt-2 flex flex-wrap gap-2">
            <Button
              icon={CalendarX}
              loading={update.isPending}
              onClick={() => update.mutate({ id: session.id, status: 'cancelled' }, { onSuccess: onClose })}
            >
              Cancel only this one
            </Button>
            {canPush && (
              <Button
                icon={CalendarX}
                loading={previewPush.isPending}
                onClick={() => startPushPreview('cancel')}
              >
                Cancel and push everyone back
              </Button>
            )}
          </div>
        )}
        <p className="mt-1 text-xs text-muted">
          {canPush
            ? 'Only this one: nobody else moves. Push everyone back: this talk takes the next date, that one the date after, up to the first session with no presenter and no topic. You see a preview first.'
            : cancelled
              ? 'It goes back on the calendar as it was.'
              : 'It stays on the calendar, marked as cancelled. You can restore it.'}
        </p>
      </section>

      {canPush && (
        <section className="border-t border-line pt-3">
          <h3 className="text-sm font-semibold">This and all future sessions</h3>
          <p className="mt-1 text-xs text-muted">
            Change the usual date, time or place from this session on. Everyone after keeps the same rhythm.
          </p>
          <div className="mt-2 grid gap-2 sm:grid-cols-3">
            <Input
              label="Date"
              type="date"
              value={here.date}
              disabled={!session.rule_date}
              hint={session.rule_date ? undefined : 'Added by hand: time and place only'}
              onChange={(e) => setHere({ ...here, date: e.target.value })}
            />
            <Input
              label="Start time"
              type="time"
              value={here.start_time}
              onChange={(e) => setHere({ ...here, start_time: e.target.value })}
            />
            <Input
              label="Location"
              value={here.location}
              onChange={(e) => setHere({ ...here, location: e.target.value })}
            />
          </div>
          <Button className="mt-2" icon={CalendarCheck} loading={fromHere.isPending} onClick={previewHere}>
            Preview for this and all future
          </Button>
        </section>
      )}
    </Modal>
  );
}