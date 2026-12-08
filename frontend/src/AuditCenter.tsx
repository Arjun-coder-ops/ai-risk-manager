import { useEffect, useState } from 'react';
import { api, ApiError } from './api';

type AuditEvent = { id: string; actor_user_id: string | null; action: string; entity_type: string; entity_id: string | null; payload: Record<string, unknown>; created_at: string };
type AuditPage = { events: AuditEvent[]; pagination: { page: number; limit: number; total: number; total_pages: number } };
const date = (value: string) => { const parsed = new Date(value); return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString(); };

export function AuditCenter({ token, onExpired }: { token: string; onExpired: () => void }) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState<AuditPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(''); setData(null);
    api<AuditPage>(`/api/v1/audit-events?page=${page}&limit=25`, { headers: { Authorization: `Bearer ${token}` }, signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
        setError(err instanceof Error ? err.message : 'Audit events could not be loaded.');
      }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [page, token, onExpired, reload]);

  return <main className="main-content" id="audit"><div className="heading"><div><p className="eyebrow">YOUR ORGANIZATION</p><h1>Audit center<span className="period">.</span></h1><p className="muted">Immutable tenant activity recorded by the platform.</p></div></div>
    <section className="directory" aria-labelledby="audit-title"><div className="section-head"><div><h2 id="audit-title">Event history</h2><p className="muted">Newest events first</p></div>{data && <span className="count">{data.pagination.total} events</span>}</div>
      {loading && <div className="state" role="status">Loading audit events…</div>}
      {error && <div className="state" role="alert"><strong>Unable to load audit events</strong><p>{error}</p><button className="secondary" onClick={() => setReload(value => value + 1)}>Try again</button></div>}
      {data && data.events.length === 0 && <div className="state"><strong>No audit events yet</strong><p>Recorded tenant actions will appear here.</p></div>}
      {data && data.events.length > 0 && <><div className="table-wrap"><table><thead><tr><th scope="col">Time</th><th scope="col">Action</th><th scope="col">Actor</th><th scope="col">Entity</th><th scope="col">Details</th></tr></thead><tbody>{data.events.map(event => <tr key={event.id}><td className="muted">{date(event.created_at)}</td><td><strong>{event.action}</strong></td><td className="mono">{event.actor_user_id || 'System'}</td><td className="mono">{event.entity_type}{event.entity_id ? `/${event.entity_id}` : ''}</td><td><details><summary>View payload</summary><pre className="audit-payload">{JSON.stringify(event.payload, null, 2)}</pre></details></td></tr>)}</tbody></table></div><div className="pagination"><span>Page {data.pagination.page} of {data.pagination.total_pages}</span><div><button className="secondary" disabled={page <= 1} onClick={() => setPage(value => value - 1)}>Previous</button><button className="secondary" disabled={page >= data.pagination.total_pages} onClick={() => setPage(value => value + 1)}>Next</button></div></div></>}
    </section><p className="disclosure">Audit records are tenant-scoped and displayed as stored; sensitive notes are represented by event identifiers where applicable.</p>
  </main>;
}
