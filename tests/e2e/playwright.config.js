const { defineConfig, devices } = require('@playwright/test');
const os = require('node:os');
const path = require('node:path');
const output = process.env.GARDEN_TEST_OUTPUT || path.join(os.tmpdir(), 'garden-e2e-results');
module.exports = defineConfig({
  testDir: '.', testMatch: '*.spec.js', workers: 1, fullyParallel: false,
  forbidOnly: !!process.env.CI, retries: 0, timeout: 45000, globalTimeout: 300000,
  outputDir: path.join(output, 'artifacts'),
  reporter: [['list'], ['html', { outputFolder: path.join(output, 'html'), open: 'never' }]],
  use: { baseURL: 'http://127.0.0.1:18767', trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  projects: [
    { name: 'desktop', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile', use: { ...devices['iPhone 13'], defaultBrowserType: 'chromium' } },
  ],
  webServer: { command: 'python3 -B harness.py', url: 'http://127.0.0.1:18767/health',
    reuseExistingServer: false, timeout: 30000, gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 } },
});
