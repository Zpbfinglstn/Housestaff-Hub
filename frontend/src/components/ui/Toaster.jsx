import { useSyncExternalStore } from 'react';
import { CircleAlert, CircleCheck, X } from 'lucide-react';
import { IconButton } from './Button';
import { dismissToast, toastStore } from './toast';

/** Rendered once in main.jsx. To show a message call toast.success() or toast.error(). */
export function Toaster() {
  const toasts = useSyncExternalStore(toastStore.subscribe, toastStore.getSnapshot);

  return (
    <div
      aria-live="assertive"
      // At the top: dialogs have their buttons at the bottom, and a message must not cover them.
      className="pointer-events-none fixed inset-x-4 top-3 z-[100] mx-auto flex flex-col items-center gap-2 sm:max-w-md"
    >
      {toasts.map(({ id, tone, message }) => (
        <div
          key={id}
          className="pointer-events-auto flex w-full animate-slide-up items-start gap-3 rounded-lg border border-line
            bg-surface py-2 pl-4 pr-2 text-sm shadow-overlay"
        >
          {tone === 'error' ? (
            <CircleAlert className="mt-1.5 h-4 w-4 shrink-0 text-red-700 dark:text-red-400" aria-hidden="true" />
          ) : (
            <CircleCheck className="mt-1.5 h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
          )}
          <p className="min-w-0 flex-1 break-words py-1.5">{message}</p>
          <IconButton icon={X} label="Dismiss" onClick={() => dismissToast(id)} />
        </div>
      ))}
    </div>
  );
}
