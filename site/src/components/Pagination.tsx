type Props = {
  page: number;
  pageSize: number;
  total: number;
  label: string;
  items: [singular: string, plural: string];
  controls: string;
  onPageChange: (page: number) => void;
};

export default function Pagination({ page, pageSize, total, label, items, controls, onPageChange }: Props) {
  const pages = Math.ceil(total / pageSize);
  const first = page * pageSize + 1;
  const end = Math.min(first + pageSize - 1, total);
  const range = first === end ? String(end) : `${first}–${end}`;
  const summary = total ? `${range} of ${total} ${items[total === 1 ? 0 : 1]}` : `No ${items[1]} to display.`;
  return (
    <div className="pagination">
      <p role="status">{summary}</p>
      {pages > 1 && (
        <nav className="pagination-controls" aria-label={`${label} pages`}>
          <button type="button" className="icon-btn" aria-controls={controls}
            disabled={page === 0} onClick={() => onPageChange(page - 1)}>Previous</button>
          <select className="icon-btn" value={page} aria-label={`${label} page`} aria-controls={controls}
            onChange={(event) => onPageChange(Number(event.currentTarget.value))}>
            {Array.from({ length: pages }, (_, i) => <option key={i} value={i}>Page {i + 1} of {pages}</option>)}
          </select>
          <button type="button" className="icon-btn" aria-controls={controls}
            disabled={page === pages - 1} onClick={() => onPageChange(page + 1)}>Next</button>
        </nav>
      )}
    </div>
  );
}
