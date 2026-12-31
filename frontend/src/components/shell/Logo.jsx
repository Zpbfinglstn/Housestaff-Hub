/** Three shift blocks on a schedule; same drawing as public/favicon.svg. */
export function Logo({ className = 'h-8 w-8' }) {
  return (
    <svg viewBox="0 0 32 32" className={`shrink-0 ${className}`} aria-hidden="true">
      <rect width="32" height="32" rx="7" className="fill-primary-600" />
      <g className="fill-white">
        <rect x="7" y="8" width="11" height="4" rx="2" />
        <rect x="12" y="14" width="13" height="4" rx="2" opacity=".75" />
        <rect x="7" y="20" width="8" height="4" rx="2" />
      </g>
    </svg>
  );
}
