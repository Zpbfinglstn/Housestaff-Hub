import { Link } from 'react-router-dom';
import { LoaderCircle } from 'lucide-react';

const VARIANTS = {
  primary: 'bg-primary-600 text-white hover:bg-primary-700',
  secondary: 'border border-line bg-surface text-ink hover:bg-raised',
  ghost: 'text-muted hover:bg-raised hover:text-ink',
  danger: 'bg-red-700 text-white hover:bg-red-800',
};

const SIZES = {
  sm: 'h-8 px-3 text-sm touch:h-10',
  md: 'h-9 px-4 text-sm touch:h-10',
};

/**
 * <Button icon={Plus} onClick={...}>Add shift</Button>
 * `to` turns it into a link to another page, `loading` disables it and shows a spinner.
 */
export function Button({
  variant = 'secondary',
  size = 'md',
  icon: Icon,
  loading = false,
  disabled = false,
  to,
  type = 'button',
  className = '',
  children,
  ...props
}) {
  const classes = `inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-md font-medium
    transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${VARIANTS[variant]} ${SIZES[size]} ${className}`;
  const content = (
    <>
      {loading ? (
        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
      ) : (
        Icon && <Icon className="h-4 w-4" aria-hidden="true" />
      )}
      {children}
    </>
  );

  if (to) {
    return (
      <Link to={to} className={classes} {...props}>
        {content}
      </Link>
    );
  }
  return (
    <button type={type} disabled={disabled || loading} className={classes} {...props}>
      {content}
    </button>
  );
}

/** Icon without text. `label` is required: it is the tooltip and the screen-reader name. */
export function IconButton({ icon: Icon, label, danger = false, className = '', ...props }) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-muted transition-colors
        hover:bg-raised disabled:cursor-not-allowed disabled:opacity-50 touch:h-10 touch:w-10
        ${danger ? 'hover:text-red-700 dark:hover:text-red-400' : 'hover:text-ink'} ${className}`}
      {...props}
    >
      <Icon className="h-4 w-4" aria-hidden="true" />
    </button>
  );
}
