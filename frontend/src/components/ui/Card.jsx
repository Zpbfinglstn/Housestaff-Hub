/**
 * <Card title="Upcoming" icon={CalendarDays} actions={<Button .../>}>...</Card>
 * `flush` removes the inner padding, for tables and full-width lists.
 * `bodyClassName` lays out the children (`space-y-4`, `flex ...`); `className` is the outer box.
 */
export function Card({ title, icon: Icon, actions, flush = false, className = '', bodyClassName = '', children }) {
  return (
    // min-w-0: in a grid, a wide table must scroll in its box instead of widening the page.
    <section className={`min-w-0 rounded-lg border border-line bg-surface ${className}`}>
      {title && (
        <header className="flex min-h-12 items-center gap-2 border-b border-line px-4 py-2">
          {Icon && <Icon className="h-4 w-4 shrink-0 text-accent" aria-hidden="true" />}
          <h2 className="min-w-0 flex-1 text-sm font-semibold">{title}</h2>
          {actions}
        </header>
      )}
      <div className={`${flush ? '' : 'p-4'} ${bodyClassName}`}>{children}</div>
    </section>
  );
}
