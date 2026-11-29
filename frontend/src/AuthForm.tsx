import { useState, type FormEvent } from 'react';
import { api, ApiError } from './api';

export type Session = { access_token: string; organization: { name: string }; user: { id: string; email: string; role: string } };

function Eye({ visible }: { visible: boolean }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.7"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z" /><circle cx="12" cy="12" r="3" />{visible && <path d="M4 4l16 16" />}</svg>;
}

export function AuthForm({ onSignedIn, initialError }: { onSignedIn: (session: Session) => void; initialError: string }) {
  const [creating, setCreating] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [slug, setSlug] = useState('');
  const [organization, setOrganization] = useState('');
  const [visible, setVisible] = useState(false);
  const [confirmVisible, setConfirmVisible] = useState(false);
  const [error, setError] = useState(initialError);
  const [busy, setBusy] = useState(false);

  function toggleMode() { setCreating(value => !value); setPassword(''); setConfirm(''); setVisible(false); setConfirmVisible(false); setError(''); }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (creating && Array.from(password).length < 12) { setError('Password must contain at least 12 characters.'); return; }
    if (creating && password !== confirm) { setError('Passwords do not match.'); return; }
    setBusy(true); setError('');
    try {
      const body = creating ? { email, password, organization_name: organization, organization_slug: slug } : { email, password, organization_slug: slug };
      const result = await api<Session>(`/api/v1/auth/${creating ? 'register' : 'login'}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      setPassword(''); setConfirm(''); onSignedIn(result);
    } catch (err) {
      if (creating && err instanceof ApiError && err.status === 404) setError('Account creation is not enabled. Contact your organization administrator.');
      else setError(err instanceof Error ? err.message : 'The request could not be completed. Please retry.');
    } finally { setBusy(false); }
  }

  return <section className="login-panel" aria-labelledby="login-title"><div className="form-wrap"><p className="eyebrow">{creating ? 'GET STARTED' : 'WELCOME BACK'}</p><h2 id="login-title">{creating ? 'Create your workspace' : 'Sign in to your workspace'}</h2><p className="muted">{creating ? 'Create an organization and its first administrator when setup is enabled.' : 'Use your organization credentials to continue.'}</p><form onSubmit={submit}>
    {creating && <><label htmlFor="organization-name">Organization name</label><input id="organization-name" autoComplete="organization" required maxLength={160} value={organization} onChange={e => setOrganization(e.target.value)} /></>}
    <label htmlFor="org">Organization slug</label><input id="org" autoComplete={creating ? 'off' : 'organization'} required value={slug} onChange={e => setSlug(e.target.value)} placeholder="your-organization" />
    {creating && <p className="password-help">Use 3–64 lowercase letters, digits, or hyphens; start and end with a letter or digit.</p>}
    <label htmlFor="email">Email address</label><input id="email" type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} placeholder="you@company.com" />
    <label htmlFor="password">Password</label><div className="password-input"><input id="password" type={visible ? 'text' : 'password'} autoComplete={creating ? 'new-password' : 'current-password'} required value={password} aria-describedby={creating ? 'password-rules' : undefined} onChange={e => setPassword(e.target.value)} /><button type="button" className="password-toggle" aria-label={visible ? 'Hide password' : 'Show password'} aria-pressed={visible} onClick={() => setVisible(value => !value)}><Eye visible={visible} /></button></div>
    {creating && <><p id="password-rules" className="password-help">Use at least 12 characters. A long, unique passphrase is recommended.</p><label htmlFor="confirm-password">Confirm password</label><div className="password-input"><input id="confirm-password" type={confirmVisible ? 'text' : 'password'} autoComplete="new-password" required value={confirm} onChange={e => setConfirm(e.target.value)} /><button type="button" className="password-toggle" aria-label={confirmVisible ? 'Hide confirmation password' : 'Show confirmation password'} aria-pressed={confirmVisible} onClick={() => setConfirmVisible(value => !value)}><Eye visible={confirmVisible} /></button></div></>}
    {error && <p className="error" role="alert">{error}</p>}<button className="primary" type="submit" disabled={busy}>{busy ? (creating ? 'Creating…' : 'Signing in…') : (creating ? 'Create account' : 'Sign in')} <span aria-hidden="true">↗</span></button>
  </form><p className="login-help">{creating ? 'Already have access?' : 'Need an organization account?'} <button className="text-button" type="button" onClick={toggleMode} disabled={busy}>{creating ? 'Sign in instead' : 'Create account'}</button></p></div></section>;
}
