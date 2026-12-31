/**
 * const [tab, setTab] = useState('pending');
 * <Tabs label="Requests" value={tab} onChange={setTab}
 *       items={[{ value: 'pending', label: 'Pending', count: 3 }, ...]} />
 * Render the content for `tab` yourself below it.
 */
export function Tabs({ label, items, value, onChange }) {
  return (
    <div role="group" aria-label={label} className="flex gap-1 overflow-x-auto overflow-y-hidden border-b border-line">
      {items.map((item) => {
        const active = item.value === value;
        return (
          <button
            key={item.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(item.value)}
            className={`flex h-10 shrink-0 items-center gap-2 border-b-2 px-3 text-sm font-medium
              transition-colors focus-visible:-outline-offset-2 ${
                active ? 'border-accent text-accent' : 'border-transparent text-muted hover:text-ink'
              }`}
          >
            {item.label}
            {item.count !== undefined && (
              <span className="rounded bg-raised px-1.5 text-xs tabular-nums text-muted">{item.count}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}
