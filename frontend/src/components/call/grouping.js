/** Group shifts by type, keeping the order they first appear in. */
export function groupByType(list) {
  const rows = [];
  list.forEach((shift) => {
    let row = rows.find((r) => r.key === shift.shift_type_key);
    if (!row) {
      row = { key: shift.shift_type_key, name: shift.shift_type_name, color: shift.shift_type_color, shifts: [] };
      rows.push(row);
    }
    row.shifts.push(shift);
  });
  return rows;
}

/**
 * One row per type of a day, in the order of the shift types: those with
 * somebody on them, and those that still need somebody (`needs`, from coverage).
 */
export function linesFor(shifts, needs, shiftTypes) {
  const rows = groupByType(shifts);
  needs.forEach((cell) => {
    if (rows.some((row) => row.key === cell.shift_type_key)) return;
    const type = shiftTypes.find((t) => t.key === cell.shift_type_key);
    rows.push({ key: cell.shift_type_key, name: type?.name ?? cell.shift_type_key, color: type?.color, shifts: [] });
  });
  const place = (row) => shiftTypes.findIndex((t) => t.key === row.key);
  return rows.sort((a, b) => place(a) - place(b));
}

/** The coverage map for one month: { '2026-09-14': { icu: { needed, assigned, open } } }. */
export function coverageMap(data) {
  const map = {};
  (data?.days ?? []).forEach((day) => {
    map[day.date] = Object.fromEntries(day.shift_types.map((cell) => [cell.shift_type_key, cell]));
  });
  return map;
}