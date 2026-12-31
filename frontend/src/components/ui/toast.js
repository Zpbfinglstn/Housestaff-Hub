/**
 * Toast messages, callable from anywhere: toast.success('Saved'), toast.error(message).
 * The hooks in api/hooks.js already call these for every write.
 */
let toasts = [];
let nextId = 1;
const listeners = new Set();

function update(next) {
  toasts = next;
  listeners.forEach((listener) => listener());
}

function show(tone, message, duration) {
  // The same message twice (e.g. several requests failing together) stays one toast.
  const others = toasts.filter((t) => t.message !== message);
  const id = nextId++;
  update([...others, { id, tone, message }].slice(-4));
  setTimeout(() => dismissToast(id), duration);
}

export const toast = {
  success: (message) => show('success', message, 4000),
  error: (message) => show('error', message, 9000),
};

export function dismissToast(id) {
  if (toasts.some((t) => t.id === id)) update(toasts.filter((t) => t.id !== id));
}

export const toastStore = {
  subscribe: (listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  getSnapshot: () => toasts,
};
