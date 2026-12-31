const ALIGN = { left: 'text-left', right: 'text-right', center: 'text-center' };

/**
 * columns: [{ key, header, render?: (row) => node, align?: 'right', hideOnPhone?: true }]
 * Without `render` the cell shows row[key]. The table scrolls sideways inside its own
 * box when it is too wide. Usually sits in a <Card flush>.
 */
export function Table({ columns, rows, rowKey = (row) => row.id, caption }) {
  const cell = (column) =>
    `px-3 sm:px-4 ${ALIGN[column.align ?? 'left']} ${column.hideOnPhone ? 'hidden sm:table-cell' : ''}`;

  return (
    <div className="relative overflow-x-auto overflow-y-hidden">
      <table className="w-full text-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr className="border-b border-line">
            {columns.map((column) => (
              <th
                key={column.key}
                scope="col"
                className={`whitespace-nowrap py-2.5 text-xs font-medium text-muted ${cell(column)}`}
              >
                {column.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map((row) => (
            <tr key={rowKey(row)} className="hover:bg-raised/50">
              {columns.map((column) => (
                <td key={column.key} className={`py-2 tabular-nums ${cell(column)}`}>
                  {column.render ? column.render(row) : row[column.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
