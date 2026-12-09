import { useEffect, useState, type FormEvent } from 'react';
import { api, ApiError } from './api';

type ModelVersion = { id: string; version: string; artifact_checksum: string | null; feature_schema_version: string | null; stage: 'candidate' | 'validated' | 'production' | 'archived'; evaluation_metrics: Record<string, unknown> | null; created_at: string };
type ModelPage = { model_versions: ModelVersion[]; pagination: { page: number; total: number; total_pages: number } };
type MonitoringMetric = { id: string; model_version: string; metric_name: string; metric_value: number; dimensions: Record<string, unknown>; observed_at: string; status: 'ok' | 'warning' | 'critical' | 'unconfigured'; reason: string; thresholds: { direction: string; warning: number; critical: number } | null };
type MonitoringSummary = { model_version: string; metrics: MonitoringMetric[]; alerts: MonitoringMetric[] };
type NotificationSummary = { counts: { pending: number; delivered: number; failed: number }; latest_failure: { last_error: string | null } | null; latest_delivery_at: string | null };
const transitions: Record<ModelVersion['stage'], ModelVersion['stage'][]> = { candidate: ['validated', 'archived'], validated: ['production', 'archived'], production: ['archived'], archived: [] };
const date = (value: string) => { const parsed = new Date(value); return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString(); };

export function ModelLab({ token, role, onExpired }: { token: string; role: string; onExpired: () => void }) {
  const [data, setData] = useState<ModelPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const [version, setVersion] = useState('');
  const [checksum, setChecksum] = useState('');
  const [schema, setSchema] = useState('');
  const [prAuc, setPrAuc] = useState('');
  const [precision, setPrecision] = useState('');
  const [latency, setLatency] = useState('');
  const [artifactVerified, setArtifactVerified] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [monitoring, setMonitoring] = useState<{ model: ModelVersion; summary: MonitoringSummary; notifications: NotificationSummary } | null>(null);
  const [monitoringBusy, setMonitoringBusy] = useState(false);
  const [monitoringError, setMonitoringError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError('');
    api<ModelPage>('/api/v1/model-versions?limit=50', { headers: { Authorization: `Bearer ${token}` }, signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
        setError(err instanceof Error ? err.message : 'Model releases could not be loaded.');
      }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [token, onExpired, reload]);

  async function register(event: FormEvent) {
    event.preventDefault();
    if (busy || !version.trim()) return;
    setBusy(true); setError(''); setNotice('');
    try {
      await api<ModelVersion>('/api/v1/model-versions', { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ version: version.trim(), ...(checksum.trim() ? { artifact_checksum: checksum.trim() } : {}), ...(schema.trim() ? { feature_schema_version: schema.trim() } : {}) }) });
      setVersion(''); setChecksum(''); setSchema(''); setNotice('Candidate release registered.'); setReload(value => value + 1);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
      setError(err instanceof Error ? err.message : 'Model release could not be registered.');
    } finally { setBusy(false); }
  }

  async function move(model: ModelVersion, stage: ModelVersion['stage']) {
    if (busy) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const metrics = stage === 'validated' || stage === 'production' ? { validation_pr_auc: Number(prAuc), high_precision: Number(precision), artifact_verified: artifactVerified, ...(stage === 'production' ? { p95_latency_ms: Number(latency) } : {}) } : undefined;
      await api<ModelVersion>(`/api/v1/model-versions/${encodeURIComponent(model.id)}/stage`, { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ stage, ...(metrics ? { metrics } : {}) }) });
      setNotice(`${model.version} moved to ${stage}.`); setReload(value => value + 1);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
      setError(err instanceof Error ? err.message : 'Model stage could not be updated.');
    } finally { setBusy(false); }
  }

  async function rollback(model: ModelVersion) {
    if (busy) return;
    setBusy(true); setError(''); setNotice('');
    try {
      await api<ModelVersion>(`/api/v1/model-versions/${encodeURIComponent(model.id)}/rollback`, { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ metrics: { validation_pr_auc: Number(prAuc), high_precision: Number(precision), artifact_verified: artifactVerified, p95_latency_ms: Number(latency) } }) });
      setNotice(`${model.version} rolled back to production.`); setReload(value => value + 1);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
      setError(err instanceof Error ? err.message : 'Model rollback could not be completed.');
    } finally { setBusy(false); }
  }

  async function viewMonitoring(model: ModelVersion) {
    if (monitoringBusy) return;
    setMonitoringBusy(true); setMonitoringError('');
    try {
      const headers = { Authorization: `Bearer ${token}` };
      const [summary, notifications] = await Promise.all([
        api<MonitoringSummary>(`/api/v1/model-versions/${encodeURIComponent(model.id)}/monitoring/summary`, { headers }),
        api<NotificationSummary>('/api/v1/monitoring-notifications/summary', { headers }),
      ]);
      setMonitoring({ model, summary, notifications });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { onExpired(); return; }
      setMonitoringError(err instanceof Error ? err.message : 'Monitoring summary could not be loaded.');
    } finally { setMonitoringBusy(false); }
  }

  return <main className="main-content" id="model-lab"><div className="heading"><div><p className="eyebrow">ML OPERATIONS</p><h1>Model laboratory<span className="period">.</span></h1><p className="muted">Trace releases and promote only reviewed artifacts.</p></div></div>
    {error && <div className="state" role="alert"><strong>Model lifecycle unavailable</strong><p>{error}</p><button className="secondary" onClick={() => setReload(value => value + 1)}>Try again</button></div>}
    {notice && <p className="success" role="status">{notice}</p>}
    {role === 'admin' && <form className="model-register" onSubmit={register}><h2>Register candidate</h2><p className="muted">Registration does not change the serving artifact.</p><label htmlFor="model-version">Release version</label><input id="model-version" required maxLength={128} value={version} onChange={event => setVersion(event.target.value)} disabled={busy} /><label htmlFor="model-checksum">Artifact SHA-256 (optional)</label><input id="model-checksum" inputMode="text" pattern="[0-9a-fA-F]{64}" value={checksum} onChange={event => setChecksum(event.target.value)} disabled={busy} /><label htmlFor="model-schema">Feature schema version (optional)</label><input id="model-schema" maxLength={64} value={schema} onChange={event => setSchema(event.target.value)} disabled={busy} /><fieldset><legend>Promotion evidence</legend><p className="muted">Required before validated/production promotion.</p><label htmlFor="model-pr-auc">Validation PR-AUC</label><input id="model-pr-auc" type="number" min="0" max="1" step="0.001" value={prAuc} onChange={event => setPrAuc(event.target.value)} disabled={busy} /><label htmlFor="model-precision">High-risk precision</label><input id="model-precision" type="number" min="0" max="1" step="0.001" value={precision} onChange={event => setPrecision(event.target.value)} disabled={busy} /><label htmlFor="model-latency">P95 latency (ms)</label><input id="model-latency" type="number" min="0" step="1" value={latency} onChange={event => setLatency(event.target.value)} disabled={busy} /><label><input type="checkbox" checked={artifactVerified} onChange={event => setArtifactVerified(event.target.checked)} disabled={busy} /> Artifact verified</label></fieldset><button className="secondary" type="submit" disabled={busy || !version.trim()}>{busy ? 'Saving…' : 'Register candidate'}</button></form>}
    <section className="directory" aria-labelledby="model-list-title"><div className="section-head"><div><h2 id="model-list-title">Release registry</h2><p className="muted">Organization-scoped model lineage</p></div>{data && <span className="count">{data.pagination.total} releases</span>}</div>
      {loading && <div className="state" role="status">Loading model releases…</div>}
      {data && data.model_versions.length === 0 && <div className="state"><strong>No releases registered</strong><p>Register a candidate after its artifact and evaluation evidence are available.</p></div>}
      {data && data.model_versions.length > 0 && <div className="table-wrap"><table><thead><tr><th scope="col">Release</th><th scope="col">Stage</th><th scope="col">Feature schema</th><th scope="col">Artifact checksum</th><th scope="col">Created</th><th scope="col">Action</th></tr></thead><tbody>{data.model_versions.map(model => <tr key={model.id}><td><strong>{model.version}</strong></td><td><span className={`model-stage stage-${model.stage}`}>{model.stage}</span></td><td className="mono">{model.feature_schema_version || 'Not recorded'}</td><td className="mono checksum">{model.artifact_checksum || 'Not recorded'}</td><td className="muted">{date(model.created_at)}</td><td><div className="stage-actions"><button className="secondary" type="button" disabled={monitoringBusy} onClick={() => viewMonitoring(model)}>View monitoring</button>{role === 'admin' && (transitions[model.stage].length > 0 || model.stage === 'archived') ? <>{transitions[model.stage].map(stage => <button key={stage} className="secondary" type="button" disabled={busy} onClick={() => move(model, stage)}>{stage}</button>)}{model.stage === 'archived' && <button className="secondary" type="button" disabled={busy} onClick={() => rollback(model)}>rollback</button>}</> : <span className="muted">Read only</span>}</div></td></tr>)}</tbody></table></div>}
    </section>
    {monitoringError && <div className="state" role="alert"><strong>Monitoring unavailable</strong><p>{monitoringError}</p></div>}
    {monitoring && <section className="directory monitoring-panel" aria-labelledby="monitoring-title"><div className="section-head"><div><p className="eyebrow">MONITORING</p><h2 id="monitoring-title">{monitoring.model.version} health</h2><p className="muted">Latest tenant-scoped drift and quality observations</p></div><button className="secondary" type="button" onClick={() => setMonitoring(null)}>Close</button></div>{monitoring.summary.alerts.length > 0 && <div className="monitoring-alert" role="alert"><strong>{monitoring.summary.alerts.length} active alert{monitoring.summary.alerts.length === 1 ? '' : 's'}</strong><span>{monitoring.summary.alerts.map(alert => `${alert.metric_name}: ${alert.status}`).join(' · ')}</span></div>}{monitoring.summary.alerts.length === 0 && <p className="monitoring-ok" role="status">All configured metrics are within policy.</p>}<div className="monitoring-grid">{monitoring.summary.metrics.map(metric => <article className="monitoring-card" key={metric.metric_name}><div><span className="mono">{metric.metric_name}</span><span className={`monitoring-status status-${metric.status}`}>{metric.status}</span></div><strong>{metric.metric_value}</strong><p>{metric.reason}</p><small>Observed {date(metric.observed_at)}</small></article>)}</div><div className="monitoring-delivery" aria-label="Notification delivery"><div><h3>Notification delivery</h3><p className="muted">Durable outbox status for this workspace</p></div><div className="delivery-counts"><span><strong>{monitoring.notifications.counts.pending}</strong> pending</span><span><strong>{monitoring.notifications.counts.delivered}</strong> delivered</span><span className={monitoring.notifications.counts.failed > 0 ? 'delivery-failed' : ''}><strong>{monitoring.notifications.counts.failed}</strong> failed</span></div>{monitoring.notifications.latest_failure?.last_error && <p className="delivery-error" role="status">Latest delivery error: {monitoring.notifications.latest_failure.last_error}</p>}</div></section>}
    <p className="disclosure">Promotion records intent and lineage; monitoring reflects recorded observations and does not switch a live artifact.</p>
  </main>;
}
