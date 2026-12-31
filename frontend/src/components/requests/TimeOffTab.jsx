/**
 * The Requests page's time-off tab: the chief's two queues, or a fellow's
 * form and list. Moved out of RequestsPage to keep that page under the
 * line budget; the confirm modals stay on the page.
 */
import { CalendarCheck, CalendarOff, Inbox } from 'lucide-react';
import { Card, EmptyState, QueryState, Table } from '../ui';
import { cancelColumn, decideColumn, timeOffColumns, withdrawColumn } from './RequestColumns';
import { TimeOffForm } from './RequestForms';

export function TimeOffTab({
  isChief,
  viewerId,
  fellows,
  locked = false,
  timeOff,
  decideTimeOff,
  historySelect,
  inHistory,
  onWithdraw,
  onCancel,
}) {
  if (isChief) {
    return (
      <>
        <Card flush title="Waiting for a decision" icon={Inbox} className="mt-4">
          <QueryState query={timeOff}>
            {(rows) => {
              const pending = rows.filter((r) => r.status === 'pending');
              return pending.length ? (
                <Table
                  caption="Pending time-off requests"
                  columns={timeOffColumns({
                    isChief,
                    pendingOnly: true,
                    actions: decideColumn({
                      busyId: decideTimeOff.isPending ? decideTimeOff.variables.id : null,
                      onDecide: (row, decision) => decideTimeOff.mutate({ id: row.id, decision }),
                    }),
                  })}
                  rows={pending}
                />
              ) : (
                <EmptyState icon={CalendarCheck} title="Nothing waiting">
                  No time-off requests need a decision.
                </EmptyState>
              );
            }}
          </QueryState>
        </Card>
        <Card flush title="History" className="mt-4" actions={historySelect}>
          <QueryState query={timeOff}>
            {(rows) => {
              const history = rows.filter(inHistory);
              return history.length ? (
                <Table
                  caption="Time-off history"
                  columns={timeOffColumns({
                    isChief,
                    actions: withdrawColumn({ onWithdraw }),
                  })}
                  rows={history}
                />
              ) : (
                <EmptyState icon={Inbox} title="Nothing here yet">
                  Decided requests will show up here.
                </EmptyState>
              );
            }}
          </QueryState>
        </Card>
      </>
    );
  }
  return (
    <div className="mt-4 grid items-start gap-4 xl:grid-cols-2">
      <TimeOffForm key={viewerId} viewerId={viewerId} fellows={fellows} locked={locked} />
      <Card flush title="Your time-off requests" icon={CalendarOff}>
        <QueryState query={timeOff}>
          {(rows) =>
            rows.length ? (
              <Table
                caption="Your time-off requests"
                columns={timeOffColumns({
                  isChief,
                  actions: cancelColumn({ onCancel }),
                })}
                rows={rows}
              />
            ) : (
              <EmptyState icon={CalendarOff} title="No requests yet">
                Anything you send will show up here.
              </EmptyState>
            )
          }
        </QueryState>
      </Card>
    </div>
  );
}