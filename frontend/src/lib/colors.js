// Told apart at a glance as small squares, on the light and on the dark theme.
const PALETTE = [
  '#14746f', '#2563eb', '#d97706', '#9333ea', '#dc2626', '#0891b2',
  '#65a30d', '#db2777', '#4f46e5', '#a16207', '#64748b', '#059669',
];

/** The first colour nothing in `items` has yet, so that new ones do not all look alike. */
export function freeColor(items) {
  const used = items.map((item) => item.color?.toLowerCase());
  return PALETTE.find((color) => !used.includes(color)) ?? PALETTE[items.length % PALETTE.length];
}
