import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir:    './tests/e2e',
  timeout:    15_000,
  retries:    0,
  workers:    1,
  reporter:   [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],

  use: {
    baseURL:          'http://localhost:8000',
    headless:         true,
    screenshot:       'only-on-failure',
    video:            'off',
    ignoreHTTPSErrors: true,
  },

  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
  ],
})
