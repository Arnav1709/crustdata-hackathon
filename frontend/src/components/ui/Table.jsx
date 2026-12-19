import { cx } from './cx'

const ALIGN = { left: 'text-left', right: 'text-right', center: 'text-center' }

// columns: [{ key, header, render?(row), align?: 'left'|'right'|'center', className? }]
export default function Table({ columns, rows, rowKey = 'id', empty, caption, className, onRowClick }) {
  return (
    <div className={cx('relative overflow-x-auto rounded-card border-2 bg-surface shadow-hard', className)}>
      <table className="w-full border-collapse text-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead className="bg-surface-2">
          <tr>
            {columns.map((c) => (
              <th
                key={c.key}
                scope="col"
                className={cx('whitespace-nowrap border-b-2 px-3 py-2 text-xs font-bold uppercase tracking-wide text-muted', ALIGN[c.align || 'left'])}
              >
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td colSpan={columns.length}>{empty}</td>
            </tr>
          ) : (
            rows.map((row) => (
              <tr
                key={row[rowKey]}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                className={cx('border-b border-ink/15 last:border-0', onRowClick && 'cursor-pointer hover:bg-surface-2')}
              >
                {columns.map((c) => (
                  <td key={c.key} className={cx('px-3 py-2', ALIGN[c.align || 'left'], c.className)}>
                    {c.render ? c.render(row) : row[c.key]}
                  </td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  )
}
