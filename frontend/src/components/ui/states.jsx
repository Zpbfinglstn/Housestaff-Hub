import { CircleAlert, LoaderCircle, ShieldAlert } from 'lucide-react';
import { Button } from './Button';

/** <EmptyState icon={Inbox} title="No requests" action={<Button .../>}>What to do next.</EmptyState> */
export function EmptyState({ icon: Icon, title, action, children }) {
  return (
    <div className="flex flex-col items-center px-6 py-10 text-center">
      {Icon && <Icon className="mb-3 h-6 w-6 text-muted" aria-hidden="true" />}
      <p className="text-sm font-medium">{title}</p>
      {children && <div className="mt-1 max-w-md text-sm text-muted">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Loading({ label = 'Loading' }) {
  return (
    <div role="status" className="flex items-center justify-center gap-2 py-10 text-sm text-muted">
      <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
      {label}
    </div>
  );
}

/**
 * Loading and error handling for one query; children get the loaded data.
 *
 *   <QueryState query={events}>{(rows) => <Table rows={rows} ... />}</QueryState>
 */
export function QueryState({ query, children }) {
  if (query.data !== undefined) return children(query.data);
  if (query.isError) {
    return (
      <EmptyState
        icon={CircleAlert}
        title="This could not be loaded"
        action={<Button onClick={() => query.refetch()}>Try again</Button>}
      >
        {query.error.message}
      </EmptyState>
    );
  }
  return <Loading />;
}

/** Goes on the login page and into every form with free text. */
export function PhiNotice({ className = '' }) {
  return (
    <p
      className={`flex items-start gap-2 rounded-md bg-amber-100 px-3 py-2 text-xs text-amber-950
        dark:bg-amber-500/10 dark:text-amber-200 ${className}`}
    >
      <ShieldAlert className="mt-px h-4 w-4 shrink-0" aria-hidden="true" />
      <span>
        <strong className="font-semibold">No patient information.</strong> Never enter names, dates of birth, record
        numbers or other details about a patient.
      </span>
    </p>
  );
}
