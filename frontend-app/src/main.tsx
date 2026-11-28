import { useEffect, useState, type FormEvent } from 'react';
import './style.css';

type Session = { access_token: string; organization: { name: string }; user: { email: string; role: string } };
type Merchant = { id: string; merchant_id: string; display_name: string | null };
type Page = { merchants: Merchant[]; pagination: { page: number; total: number; total_pages: number } };

class ApiError extends Error { constructor(message: string, readonly status: number) { super(message); } }
async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${import.meta.env.VITE_API_BASE || ''}${path}`, init);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(typeof body.reason === 'string' ? body.reason : 'The request could not be completed.', response.status);
  return body as T;
}

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [slug, setSlug] = useState('');
  const [loginError, setLoginError] = useState('');
  const [busy, setBusy] = useState(false);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Page | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [reload, setReload] = useState(0);

  async function signIn(event: FormEvent) {
    event.preventDefault(); setBusy(true); setLoginError('');
    try {
      const result = await api<Session>('/api/v1/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, password, organization_slug: slug }) });
      setPassword(''); setPage(1); setSession(result);
    } catch (err) { setLoginError(err instanceof Error ? err.message : 'Unable to sign in. Please retry.'); }
    finally { setBusy(false); }
  }
  function signOut(message = '') { setSession(null); setPassword(''); setData(null); setError(''); setLoginError(message); }

  useEffect(() => {
    if (!session) return;
    const controller = new AbortController();
    setLoading(true); setError(''); setData(null);
    api<Page>(`/api/v1/merchants?page=${page}&limit=25`, { headers: { Authorization: `Bearer ${session.access_token}` }, signal: controller.signal })
      .then(setData)
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) { signOut('Your session is no longer active. Please sign in again.'); return; }
        setError(err instanceof Error ? err.message : 'Merchants could not be loaded.');
      }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [session, page, reload]);

  if (!session) return <main className="login-layout"><div className="login-intro"><Brand /><div><p className="eyebrow">MERCHANT RISK OPERATIONS</p><h1>Clarity for the<br /><em>decisions that matter.</em></h1><p className="intro-copy">A focused workspace for understanding merchant activity and supporting careful investigation.</p></div><p className="footnote">AI RISK INTELLIGENCE <span> / </span> ORGANIZATION WORKSPACE</p></div><section className="login-panel" aria-labelledby="login-title"><div className="form-wrap"><p className="eyebrow">WELCOME BACK</p><h2 id="login-title">Sign in to your workspace</h2><p className="muted">Use your organization credentials to continue.</p><form onSubmit={signIn}><label htmlFor="org">Organization slug</label><input id="org" autoComplete="organization" required value={slug} onChange={e => setSlug(e.target.value)} placeholder="your-organization" /><label htmlFor="email">Email address</label><input id="email" type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@company.com" /><label htmlFor="password">Password</label><input id="password" type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} />{loginError && <p className="error" role="alert">{loginError}</p>}<button className="primary" type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'} <span aria-hidden="true">↗</span></button></form><p className="login-help">Need access? Contact your organization administrator.</p></div></section></main>;

  return <div className="workspace"><aside className="sidebar"><Brand /><p className="nav-label">WORKSPACE</p><nav aria-label="Main navigation"><a className="nav-active" href="#merchants"><span aria-hidden="true">▦</span> Merchants</a></nav><div className="sidebar-bottom"><span className="session-mark" aria-hidden="true">●</span><div><strong>{session.organization.name}</strong><small>{session.user.role}</small></div></div></aside><div className="content"><header className="topbar"><span className="breadcrumb">Workspace <span>/</span> Merchants</span><div className="account"><span>{session.user.email}</span><button className="text-button" onClick={() => signOut()}>Sign out</button></div></header><main id="merchants" className="main-content"><div className="heading"><div><p className="eyebrow">YOUR ORGANIZATION</p><h1>Merchant explorer<span className="period">.</span></h1><p className="muted">A clear view of the merchants in your workspace.</p></div><span className="tenant-tag">{session.organization.name}</span></div><section className="directory" aria-labelledby="directory-title"><div className="section-head"><div><h2 id="directory-title">Merchant directory</h2><p className="muted">Organization-scoped records</p></div>{data && <span className="count">{data.pagination.total} {data.pagination.total === 1 ? 'merchant' : 'merchants'}</span>}</div>{loading && <div className="state" role="status">Loading merchants…</div>}{error && <div className="state" role="alert"><strong>Unable to load merchants</strong><p>{error}</p><button className="secondary" onClick={() => setReload(n => n + 1)}>Try again</button></div>}{data && data.merchants.length === 0 && <div className="state"><strong>{page > 1 ? 'No merchants on this page' : 'No merchants yet'}</strong><p>{page > 1 ? 'Return to the previous page.' : 'Merchant records will appear here after data is ingested.'}</p>{page > 1 && <button className="secondary" onClick={() => setPage(page - 1)}>Previous page</button>}</div>}{data && data.merchants.length > 0 && <><div className="table-wrap"><table><thead><tr><th scope="col">Merchant</th><th scope="col">Merchant ID</th><th scope="col">Record</th></tr></thead><tbody>{data.merchants.map(item => <tr key={item.id}><td><span className="merchant-mark" aria-hidden="true">{(item.display_name || item.merchant_id).slice(0, 1).toUpperCase()}</span><strong>{item.display_name || 'Unnamed merchant'}</strong></td><td className="mono">{item.merchant_id}</td><td className="muted">In directory</td></tr>)}</tbody></table></div><div className="pagination"><span>Page {data.pagination.page} of {data.pagination.total_pages}</span><div><button className="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button><button className="secondary" disabled={page >= data.pagination.total_pages} onClick={() => setPage(page + 1)}>Next</button></div></div></>}</section><p className="disclosure">Risk assessments and investigation tools are being added. This directory shows stored organization records only.</p></main></div></div>;
}
function Brand() { return <div className="brand"><span className="brand-symbol" aria-hidden="true">✳</span><span>risk<span className="brand-light">intelligence</span><small>MERCHANT OPERATIONS</small></span></div>; }
