/** The browser's own zone, e.g. 'America/Chicago'. */
export const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';

/** Options for a time zone <Select>; `current` is listed even if the browser omits it. */
export function zoneOptions(current) {
  const known = Intl.supportedValuesOf?.('timeZone') ?? [];
  const all = [...new Set(['UTC', current, browserZone(), ...known].filter(Boolean))];
  return all.sort().map((zone) => ({ value: zone, label: zone.replaceAll('_', ' ') }));
}
