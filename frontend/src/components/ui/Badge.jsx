const TONES = {
  neutral: 'bg-raised text-muted',
  accent: 'bg-accent-soft text-accent',
  success: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300',
  warning: 'bg-amber-100 text-amber-900 dark:bg-amber-500/15 dark:text-amber-300',
  danger: 'bg-red-100 text-red-800 dark:bg-red-500/15 dark:text-red-300',
  info: 'bg-sky-100 text-sky-800 dark:bg-sky-500/15 dark:text-sky-300',
};

/** <Badge tone="warning">Pending</Badge>. Tones: neutral, accent, success, warning, danger, info. */
export function Badge({ tone = 'neutral', className = '', children }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center whitespace-nowrap rounded px-1.5 py-0.5 text-xs font-medium
        ${TONES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

/** Colour mark of a call shift type (`shift_type_color`, may be null). */
export function ShiftDot({ color, className = '' }) {
  return (
    <span
      aria-hidden="true"
      className={`inline-block h-2.5 w-2.5 shrink-0 rounded-sm bg-muted ${className}`}
      style={color ? { backgroundColor: color } : undefined}
    />
  );
}
