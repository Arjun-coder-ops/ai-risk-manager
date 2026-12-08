import { useEffect, useState } from 'react';
import { api, ApiError } from './api';

type Merchant = { id: string; merchant_id: string; display_name: string | null };
type Observation = { date: string; n_transactions: number; n_failed: number; avg_amount: number };
type Assessment = { id: string; date: string; status: string; risk_score: number | null; risk_level: string | null; model_version: string; case_id: string | null };
type Pagination = { page: number; total_pages: number; total: number };
type History<T> = { pagination: Pagination } & T;

function useHistory<T>(path: string, token: string, onExpired: () => void) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(''); setData(null);
    api<T>(path, { headers: { Authorization: `Bearer ${token}` }, signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setData(value); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
        setError(err instanceof Error ? err.message : 'History could not be loaded.');
      }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [path, token, onExpired, reload]);
  return { data, loading, error, retry: () => setReload(n => n + 1) };
}

function Pager({ page, totalPages, onPage }: { page: number; totalPages: number; onPage: (page: number) => void }) {
  return <div className="pagination"><span>Page {page} of {totalPages}</span><div><button className="secondary" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button><button className="secondary" disabled={page >= totalPages} onClick={() => onPage(page + 1)}>Next</button></div></div>;
}

export function MerchantDetail({ merchant, token, role, onExpired, onBack, onAssess, onOpenCase }: { merchant: Merchant; token: string; role: string; onExpired: () => void; onBack: () => void; onAssess: (merchant: string, date: string) => void; onOpenCase: (id: string) => void }) {
  const [observationPage, setObservationPage] = useState(1);
  const [assessmentPage, setAssessmentPage] = useState(1);
  const base = `/api/v1/merchants/${encodeURIComponent(merchant.id)}`;
  const observations = useHistory<History<{ observations: Observation[] }>>(`${base}/observations?page=${observationPage}&limit=10`, token, onExpired);
  const assessments = useHistory<History<{ assessments: Assessment[] }>>(`${base}/assessments?page=${assessmentPage}&limit=10`, token, onExpired);
  const canAssess = role === 'admin' || role === 'analyst';
  return <main className="main-content"><button className="text-button back-link" onClick={onBack}>← Back to merchants</button><div className="heading"><div><p className="eyebrow">MERCHANT</p><h1>{merchant.display_name || merchant.merchant_id}<span className="period">.</span></h1><p className="mono">{merchant.merchant_id}</p></div></div>
    <section className="directory history-section" aria-labelledby="observations-title"><div className="section-head"><div><h2 id="observations-title">Merchant-day observations</h2><p className="muted">Most recent stored days</p></div></div>
      {observations.loading && <div className="state" role="status">Loading observations…</div>}{observations.error && <div className="state" role="alert"><strong>Unable to load observations</strong><p>{observations.error}</p><button className="secondary" onClick={observations.retry}>Retry observations</button></div>}
      {observations.data && observations.data.observations.length === 0 && <div className="state">No observations on this page.</div>}
      {observations.data && observations.data.observations.length > 0 && <><div className="table-wrap"><table><thead><tr><th scope="col">Date</th><th scope="col">Transactions</th><th scope="col">Failed</th><th scope="col">Average amount</th>{canAssess && <th scope="col">Action</th>}</tr></thead><tbody>{observations.data.observations.map(row => <tr key={row.date}><td>{row.date}</td><td>{row.n_transactions}</td><td>{row.n_failed}</td><td>{row.avg_amount}</td>{canAssess && <td><button className="secondary" onClick={() => onAssess(merchant.merchant_id, row.date)}>Assess {row.date}</button></td>}</tr>)}</tbody></table></div><Pager page={observations.data.pagination.page} totalPages={observations.data.pagination.total_pages} onPage={setObservationPage} /></>}
    </section>
    <section className="directory history-section" aria-labelledby="history-title"><div className="section-head"><div><h2 id="history-title">Assessment history</h2><p className="muted">Model scores are not calibrated probabilities.</p></div></div>
      {assessments.loading && <div className="state" role="status">Loading assessments…</div>}{assessments.error && <div className="state" role="alert"><strong>Unable to load assessments</strong><p>{assessments.error}</p><button className="secondary" onClick={assessments.retry}>Retry assessments</button></div>}
      {assessments.data && assessments.data.assessments.length === 0 && <div className="state">No assessments on this page.</div>}
      {assessments.data && assessments.data.assessments.length > 0 && <><div className="table-wrap"><table><thead><tr><th scope="col">Date</th><th scope="col">Status</th><th scope="col">Risk level</th><th scope="col">Model score</th><th scope="col">Investigation</th></tr></thead><tbody>{assessments.data.assessments.map(row => <tr key={row.id}><td>{row.date}</td><td>{row.status.replaceAll('_', ' ')}</td><td>{row.risk_level || 'Unavailable'}</td><td>{row.risk_score ?? 'Unavailable'}</td><td>{row.case_id ? <button className="secondary" onClick={() => onOpenCase(row.case_id!)}>Open investigation</button> : 'None'}</td></tr>)}</tbody></table></div><Pager page={assessments.data.pagination.page} totalPages={assessments.data.pagination.total_pages} onPage={setAssessmentPage} /></>}
    </section>
  </main>;
}
