import { defineConfig } from '@playwright/test';

const e2ePython = process.env.E2E_PYTHON
  ? `"${process.env.E2E_PYTHON}"`
  : 'python';

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  retries: 0,
  use: {
    baseURL: 'http://127.0.0.1:18766',
    browserName: 'chromium',
    launchOptions: process.env.E2E_CHROME_PATH ? { executablePath: process.env.E2E_CHROME_PATH } : {},
    trace: 'retain-on-failure',
  },
  webServer: [
    { command: `${e2ePython} ../tests/e2e_server.py`, url: 'http://127.0.0.1:18765/health', reuseExistingServer: false, timeout: 120000 },
    { command: 'npm run dev -- --port 18766 --strictPort --bypass-lock', url: 'http://127.0.0.1:18766', reuseExistingServer: false, timeout: 120000, env: { E2E_API_PROXY: 'http://127.0.0.1:18765' } },
  ],
});
