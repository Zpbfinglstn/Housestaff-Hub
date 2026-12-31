import { useId } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { Button, IconButton } from './Button';
import { useDialog } from './useDialog';

const WIDTHS = { sm: 'sm:max-w-sm', md: 'sm:max-w-lg', lg: 'sm:max-w-3xl' };

/**
 * There is no `open` prop: render the modal when it should be open, so its
 * form state starts fresh every time.
 *
 *   {editing && <EventModal event={editing} onClose={() => setEditing(null)} />}
 *
 * With `onSubmit` the body and footer become one <form>: put a
 * <Button type="submit"> in the footer.
 */
export function Modal({ title, description, onClose, onSubmit, footer, size = 'md', children }) {
  const titleId = useId();
  const ref = useDialog(onClose);
  const Body = onSubmit ? 'form' : 'div';
  const submit =
    onSubmit &&
    ((event) => {
      event.preventDefault();
      onSubmit();
    });

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex animate-fade-in items-end justify-center bg-black/50 sm:items-center sm:p-4"
      // A stray click must not throw away a half-filled form.
      onMouseDown={(e) => !onSubmit && e.target === e.currentTarget && onClose()}
    >
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className={`flex max-h-[92dvh] w-full animate-slide-up flex-col rounded-t-xl border border-line bg-surface
          shadow-overlay outline-none sm:max-h-[85dvh] sm:rounded-xl ${WIDTHS[size]}`}
      >
        <header className="flex items-start gap-3 border-b border-line py-3 pl-5 pr-3">
          <div className="min-w-0 flex-1 py-1">
            <h2 id={titleId} className="font-semibold">
              {title}
            </h2>
            {description && <p className="mt-0.5 text-sm text-muted">{description}</p>}
          </div>
          <IconButton icon={X} label="Close" onClick={onClose} />
        </header>
        <Body onSubmit={submit || undefined} className="flex min-h-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">{children}</div>
          {footer && <footer className="flex justify-end gap-2 border-t border-line px-5 py-3">{footer}</footer>}
        </Body>
      </div>
    </div>,
    document.body,
  );
}

/**
 * For anything that cannot be undone. Say what will be lost in `children`.
 * `danger={false}` for a question where nothing is lost.
 */
export function ConfirmModal({ title, confirmLabel = 'Delete', danger = true, loading, onConfirm, onClose, children }) {
  return (
    <Modal
      title={title}
      size="sm"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose} data-autofocus>
            Cancel
          </Button>
          <Button variant={danger ? 'danger' : 'primary'} loading={loading} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="text-sm text-muted">{children}</div>
    </Modal>
  );
}
