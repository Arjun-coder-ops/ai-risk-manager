import { expect, test, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

async function checkAccessibility(page: Page) {
  const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
  expect(result.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(node => node.target) }))).toEqual([]);
}

async function signIn(page: Page, email: string, organization = 'browser-test') {
  await page.getByLabel('Organization slug').fill(organization);
  await page.getByLabel('Email address').fill(email);
  await page.getByLabel('Password', { exact: true }).fill('browser-test-password');
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  await expect(page.getByRole('heading', { name: /merchant explorer/i })).toBeVisible();
}

test('investigates a real case, handles a stale update and enforces tenant roles', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await checkAccessibility(page);
  await page.getByRole('button', { name: 'Show password' }).click();
  await expect(page.getByLabel('Password', { exact: true })).toHaveAttribute('type', 'text');
  await page.getByRole('button', { name: 'Hide password' }).click();
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByText('Use at least 12 characters. A long, unique passphrase is recommended.')).toBeVisible();
  await expect(page.getByLabel('Confirm password')).toBeVisible();
  await checkAccessibility(page);
  await page.getByRole('button', { name: 'Sign in instead' }).click();
  await page.reload();
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('Organization slug')).toBeFocused();
  await signIn(page, 'admin@browser.test');
  await expect(page.getByText('Browser Test Merchant')).toBeVisible();
  await checkAccessibility(page);
  await page.getByRole('button', { name: 'Data ingestion' }).click();
  await page.getByLabel('CSV file').setInputFiles({ name: 'merchant-days.csv', mimeType: 'text/csv', buffer: Buffer.from('merchant_id,date,n_transactions,n_failed,avg_amount,amount_std,n_unique_users,n_new_users,n_devices,distinct_regions_seen\nM-UPLOAD,2026-01-01,100,5,50,10,80,10,60,2\nM-BAD,2026-01-01,-1,5,50,10,80,10,60,2\n') });
  await page.getByRole('button', { name: 'Upload CSV' }).click();
  await expect(page.getByText('Received: 2 · Accepted: 1 · Rejected: 1')).toBeVisible();
  await expect(page.getByText(/Line 3:/)).toBeVisible();
  await checkAccessibility(page);
  await page.getByRole('button', { name: 'Merchants', exact: true }).click();
  await expect(page.getByRole('button', { name: 'View M-UPLOAD' })).toBeVisible();
  await page.getByRole('button', { name: 'View M-UPLOAD' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Merchant-day observations' })).toBeVisible();
  await checkAccessibility(page);
  await page.getByRole('button', { name: 'Assess 2026-01-01' }).click();
  await expect(page.getByLabel('Merchant ID')).toHaveValue('M-UPLOAD');
  await expect(page.getByLabel('Observation date')).toHaveValue('2026-01-01');
  await page.getByRole('button', { name: 'Create assessment' }).click();
  await expect(page.getByRole('heading', { name: 'Assessment result' })).toBeVisible();
  await checkAccessibility(page);
  await page.getByRole('button', { name: 'Open investigation' }).click();
  await expect(page.getByRole('heading', { name: 'Activity' })).toBeVisible();
  await expect(page.getByText('Observed value: below historical baseline')).toBeVisible();
  await expect(page.getByText('Model attribution: increases model estimated risk')).toBeVisible();
  await expect(page.getByText('Review synthetic case.')).toBeVisible();
  await page.getByLabel('Assign case to').selectOption({ label: 'admin@browser.test (admin)' });
  await page.getByRole('button', { name: 'Update assignment' }).click();
  await expect(page.getByText('Assignment updated.')).toBeVisible();
  await expect(page.getByText('admin@browser.test', { exact: true }).last()).toBeVisible();
  await checkAccessibility(page);
  await page.getByLabel('Comment', { exact: true }).fill('Browser test investigation note');
  await page.getByRole('button', { name: 'Add comment' }).click();
  await expect(page.getByText('Browser test investigation note')).toBeVisible();

  const login = await request.post('/api/v1/auth/login', { data: { email: 'admin@browser.test', password: 'browser-test-password', organization_slug: 'browser-test' } });
  expect(login.ok()).toBeTruthy();
  const token = (await login.json()).access_token;
  const headers = { Authorization: `Bearer ${token}` };
  const list = await request.get('/api/v1/cases', { headers });
  expect(list.ok()).toBeTruthy();
  const caseRecord = (await list.json()).cases[0];
  const concurrent = await request.post(`/api/v1/cases/${caseRecord.id}/transitions`, { headers, data: { status: 'ESCALATED', expected_version: caseRecord.version, note: 'Concurrent review' } });
  expect(concurrent.ok()).toBeTruthy();

  await page.getByLabel('New status').selectOption('IN_REVIEW');
  await page.getByRole('button', { name: 'Update status' }).click();
  await expect(page.getByRole('alert')).toContainText('This case changed');
  await expect(page.getByRole('button', { name: 'Update status' })).toBeDisabled();
  await page.getByRole('button', { name: 'Refresh case' }).click();
  await expect(page.getByText('Concurrent review')).toBeVisible();
  await page.getByLabel('New status').selectOption('RESOLVED');
  await page.getByLabel('Final decision').fill('cleared');
  await page.getByLabel('Decision note (required)').fill('Reviewed and resolved');
  await page.getByRole('button', { name: 'Update status' }).click();
  await expect(page.getByText('Reviewed and resolved')).toBeVisible();
  await expect(page.getByText('cleared', { exact: true })).toBeVisible();

  const persisted = await request.get(`/api/v1/cases/${caseRecord.id}`, { headers });
  expect((await persisted.json()).status).toBe('RESOLVED');
  await page.getByRole('button', { name: 'Merchants', exact: true }).click();
  await page.getByRole('button', { name: 'View M-UPLOAD' }).click();
  await expect(page.getByRole('heading', { name: 'Assessment history' })).toBeVisible();
  await page.getByRole('button', { name: 'Open investigation' }).click();
  await expect(page.getByText('Reviewed and resolved')).toBeVisible();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, 'viewer@browser.test');
  await page.getByRole('button', { name: 'Data ingestion' }).click();
  await expect(page.getByText(/Your role has read-only access/)).toBeVisible();
  await expect(page.getByLabel('CSV file')).toHaveCount(0);
  await page.getByRole('button', { name: 'Investigations' }).click();
  await page.getByRole('button', { name: /M-UPLOAD/ }).click();
  await expect(page.getByText('Your role has read-only access to this case.')).toBeVisible();
  await checkAccessibility(page);
  await expect(page.getByRole('button', { name: 'Add comment' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Update assignment' })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true);

  const viewerLogin = await request.post('/api/v1/auth/login', { data: { email: 'viewer@browser.test', password: 'browser-test-password', organization_slug: 'browser-test' } });
  const viewerToken = (await viewerLogin.json()).access_token;
  const forbidden = await request.post(`/api/v1/cases/${caseRecord.id}/comments`, { headers: { Authorization: `Bearer ${viewerToken}` }, data: { note: 'Unauthorized' } });
  expect(forbidden.status()).toBe(403);
  const foreignLogin = await request.post('/api/v1/auth/login', { data: { email: 'other@browser.test', password: 'browser-test-password', organization_slug: 'other-test' } });
  const foreignToken = (await foreignLogin.json()).access_token;
  const foreign = await request.get(`/api/v1/cases/${caseRecord.id}`, { headers: { Authorization: `Bearer ${foreignToken}` } });
  expect(foreign.status()).toBe(404);
});
