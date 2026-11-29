import { useState, type FormEvent } from 'react';
import { api, ApiError } from './api';

type Batch = {
  id: string; status: string; received_count: number; accepted_count: number; rejected_count: number;
  idempotent_replay: boolean;
  error_summary: { reported_errors?: { line: number; reason: string }[]; errors_truncated?: boolean } | null;
};
const fields = 'merchant_id, date, n_transactions, n_failed, avg_amount, amount_std, n_unique_users, n_new_users, n_devices, distinct_regions_seen';

export function IngestionWorkspace({ token, role, onExpired }: { token: string; role: string; onExpired: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [key, setKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [batch, setBatch] = useState<Batch | null>(null);
  const canUpload = role === 'admin' || role === 'analyst';

  async function upload(event: FormEvent) {
    event.preventDefault();
    if (!file || !key || busy || batch) return;
    if (!file.name.toLowerCase().endsWith('.csv')) { setError('Select a CSV file.'); return; }
    setBusy(true); setError('');
    const form = new FormData(); form.append('file', file);
    try {
      const result = await api<Batch>('/api/v1/ingestions/merchant-days/csv', { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Idempotency-Key': key }, body: form });
      setBatch(result);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
      if (!(err instanceof ApiError) || err.status >= 500) setError('The upload outcome is unknown. Keep this page open and retry the same file; the retry uses the same request key.');
      else setError(err.message);
    } finally { setBusy(false); }
  }

  return <main id="ingestion" className="main-content"><div className="heading"><div><p className="eyebrow">YOUR ORGANIZATION</p><h1>Data ingestion<span className="period">.</span></h1><p className="muted">Upload merchant-day observations to your workspace.</p></div></div>
    <section className="directory" aria-labelledby="ingestion-title"><div className="section-head"><div><h2 id="ingestion-title">Merchant-day CSV</h2><p className="muted">Accepted rows are saved to your organization.</p></div></div><div className="case-body">
      <p className="muted">Provide a UTF-8 CSV with these exact column names: <span className="mono">{fields}</span>. Use dates in YYYY-MM-DD format. The server checks row and request limits.</p>
      {!canUpload ? <p>Your role has read-only access. Ask an administrator or analyst to upload data.</p> : <form className="case-form" onSubmit={upload}><label htmlFor="merchant-csv">CSV file</label><input id="merchant-csv" type="file" accept=".csv,text/csv" disabled={busy} onChange={event => { const selected = event.target.files?.[0] || null; setFile(selected); setKey(selected ? crypto.randomUUID() : ''); setError(''); setBatch(null); }} />
        <p className="muted">If a request is interrupted, retry the same file on this page to avoid duplicate batches. Selecting another file or leaving the page starts a new request.</p>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="secondary" type="submit" disabled={!file || busy || !!batch}>{busy ? 'Uploading…' : 'Upload CSV'}</button>
      </form>}
      {batch && <section className="ingestion-result" aria-labelledby="batch-title" role="status"><h3 id="batch-title">Upload result: {batch.status.toLowerCase()}</h3><p>Received: {batch.received_count} · Accepted: {batch.accepted_count} · Rejected: {batch.rejected_count}</p><p className="mono">Batch {batch.id}</p>{batch.idempotent_replay && <p>This is the result of the earlier request.</p>}
        {batch.error_summary?.reported_errors?.length ? <><h4>Row errors</h4><ul>{batch.error_summary.reported_errors.map((item, index) => <li key={index}>Line {item.line}: {item.reason}</li>)}</ul></> : null}
        {batch.error_summary?.errors_truncated && <p>Some errors are not shown. Review the source file before submitting corrections.</p>}
        {batch.accepted_count > 0 && <p>Accepted merchants are available in the merchant directory.</p>}
      </section>}
    </div></section></main>;
}
