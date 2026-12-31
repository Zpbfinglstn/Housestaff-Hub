import { useEffect, useRef } from 'react';

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled])';

// Open dialogs, last one on top; only that one reacts to the keyboard.
const stack = [];

/**
 * Keyboard behaviour shared by Modal and the mobile menu: focus moves in and
 * stays in, Escape closes, focus returns afterwards, the page does not scroll.
 * Put the returned ref on the dialog element (with tabIndex={-1}).
 */
export function useDialog(onClose) {
  const ref = useRef(null);
  const close = useRef(onClose);
  close.current = onClose;

  useEffect(() => {
    const dialog = ref.current;
    const previous = document.activeElement;
    stack.push(dialog);
    document.body.style.overflow = 'hidden';
    if (!dialog.contains(document.activeElement)) {
      (dialog.querySelector('[data-autofocus]') ?? dialog.querySelector('input, select, textarea') ?? dialog).focus();
    }

    const onKeyDown = (event) => {
      if (stack[stack.length - 1] !== dialog) return;
      if (event.key === 'Escape') {
        close.current();
      } else if (event.key === 'Tab') {
        const items = [...dialog.querySelectorAll(FOCUSABLE)];
        const first = items[0];
        const last = items[items.length - 1];
        const active = document.activeElement;
        if (event.shiftKey && (active === first || active === dialog)) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && active === last) {
          event.preventDefault();
          first?.focus();
        }
      }
    };

    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      stack.splice(stack.indexOf(dialog), 1);
      if (stack.length === 0) document.body.style.overflow = '';
      previous?.focus?.();
    };
  }, []);

  return ref;
}
