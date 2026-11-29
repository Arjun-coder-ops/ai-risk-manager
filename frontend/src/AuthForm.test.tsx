import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { AuthForm } from './AuthForm';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const renderForm = () => render(<AuthForm initialError="" onSignedIn={() => {}} />);
function createMode() { fireEvent.click(screen.getByRole('button', { name: 'Create account' })); }
function fillRegistration(password: string, confirm: string) {
  fireEvent.change(screen.getByLabelText('Organization name'), { target: { value: 'Example Org' } });
  fireEvent.change(screen.getByLabelText('Organization slug'), { target: { value: 'example-org' } });
  fireEvent.change(screen.getByLabelText('Email address'), { target: { value: 'test@example.test' } });
  fireEvent.change(screen.getByLabelText('Password', { exact: true }), { target: { value: password } });
  fireEvent.change(screen.getByLabelText('Confirm password'), { target: { value: confirm } });
  fireEvent.click(screen.getByRole('button', { name: 'Create account' }));
}

it('shows and hides the sign-in password without submitting', () => {
  renderForm();
  const field = screen.getByLabelText('Password') as HTMLInputElement;
  expect(field.type).toBe('password');
  fireEvent.click(screen.getByRole('button', { name: 'Show password' }));
  expect(field.type).toBe('text');
  fireEvent.click(screen.getByRole('button', { name: 'Hide password' }));
  expect(field.type).toBe('password');
});

it('blocks short or mismatched passwords before sending a request', async () => {
  const mock = vi.fn(); vi.stubGlobal('fetch', mock); renderForm(); createMode();
  fillRegistration('short', 'short');
  expect(screen.getByRole('alert').textContent).toContain('at least 12 characters');
  fillRegistration('a-long-password', 'different-password');
  expect(screen.getByRole('alert').textContent).toContain('do not match');
  expect(mock).not.toHaveBeenCalled();
});

it('sends only the registration contract and explains disabled signup', async () => {
  const mock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ reason: 'Bootstrap registration is disabled.' }), { status: 404 }));
  vi.stubGlobal('fetch', mock); renderForm(); createMode();
  fillRegistration('a-long-password', 'a-long-password');
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Account creation is not enabled'));
  expect(JSON.parse(mock.mock.calls[0][1].body)).toEqual({ email: 'test@example.test', password: 'a-long-password', organization_name: 'Example Org', organization_slug: 'example-org' });
  expect(screen.getByLabelText('Confirm password').getAttribute('type')).toBe('password');
  fireEvent.click(screen.getByRole('button', { name: 'Show confirmation password' }));
  expect(screen.getByLabelText('Confirm password').getAttribute('type')).toBe('text');
});
