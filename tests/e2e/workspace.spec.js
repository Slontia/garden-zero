const { test, expect } = require('@playwright/test');
async function fixture(request, action, extra={}) {
  const response = await request.post('/__fixture', {data: {action, ...extra}, headers: {'X-NAS-Request':'1'}});
  expect(response.ok(), await response.text()).toBeTruthy();
}
async function login(page) {
  await page.goto('/login/local');
  await page.locator('#login input[name="password"]').fill('isolated-browser-password');
  await page.locator('#login button').click();
  await expect(page.locator('#modules')).toBeVisible();
  await expect(page.locator('#connection-badge')).toHaveText('管理服务已连接');
}
async function upgradePanel(page) {
  if (!await page.locator('#app-joplin').evaluate(el => el.open)) await page.locator('#app-joplin > summary').click();
  const panel = page.locator('#app-joplin details').filter({has:page.locator('h4', {hasText:'版本升级'})});
  if (!await panel.evaluate(el => el.open)) await panel.locator('summary').click();
  return panel;
}
async function prepare(panel) {
  await panel.getByRole('button', {name:'检查版本', exact:true}).click();
  await expect(panel.getByRole('button', {name:'升级', exact:true})).toBeEnabled();
}
let browserErrors = [];
test.beforeEach(async ({request, page}) => {
  browserErrors = []; page.on('pageerror', error => browserErrors.push(error.message));
  await fixture(request, 'reset');
});
test.afterEach(async () => {expect(browserErrors).toEqual([]);});

test('session, five pages and read-only file protection', async ({page, request}) => {
  expect((await request.get('/api/status')).status()).toBe(401);
  await login(page);
  await expect(page.locator('.side-nav a.nav-link')).toHaveCount(5);
  await page.getByRole('link', {name:'文件', exact:true}).click();
  await expect(page.locator('#file-list')).toContainText('example.txt');
  await expect(page.locator('#file-list')).not.toContainText('outside');
  const denied = await page.request.get('/files?path=outside');
  expect(denied.status()).toBe(403);
  expect((await page.request.put('/files', {data:'overwrite'})).status()).toBe(405);
  await page.getByRole('button', {name:'退出登录'}).click();
  await expect(page.locator('#login')).toBeVisible();
  expect((await page.request.get('/api/status')).status()).toBe(401);
});

test('file sharing hides its address while off and preserves state on reload', async ({page}) => {
  await login(page); await page.goto('/files');
  await expect(page.locator('#smb-state')).toHaveText('已停用');
  await expect(page.locator('#smb-address')).toBeHidden();
  await page.getByRole('switch', {name:'SMB 网络共享'}).click();
  await expect(page.getByRole('switch', {name:'SMB 网络共享'})).toBeChecked();
  await expect(page.locator('#smb-url')).toHaveText('smb://smb.fixture.invalid/nas');
  await page.reload(); await expect(page.locator('#smb-url')).toBeVisible();
  await page.getByRole('switch', {name:'SMB 网络共享'}).click();
  await expect(page.getByRole('switch', {name:'SMB 网络共享'})).not.toBeChecked();
  await expect(page.locator('#smb-address')).toBeHidden();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBeTruthy();
});

test('upgrade waits for backup handoff across refresh, then preserves stopped app', async ({page, request}) => {
  await login(page); let panel = await upgradePanel(page); await prepare(panel);
  await fixture(request, 'backup');
  await panel.getByRole('button', {name:'升级', exact:true}).click();
  await expect(panel.getByRole('button', {name:'升级中', exact:true})).toBeDisabled();
  await expect(panel).toContainText('等待备份安全结束');
  await page.reload(); panel = await upgradePanel(page);
  await expect(panel.getByRole('button', {name:'升级中', exact:true})).toBeDisabled();
  await fixture(request, 'release');
  await expect(panel).toContainText('版本已准备，应用保持关闭', {timeout:15000});
  await expect(page.locator('#app-joplin')).toContainText('已停止');
});

test('unknown backup requires explicit confirmation and cannot reuse old plan', async ({page, request}) => {
  await fixture(request, 'reset', {coverage:'unknown'});
  await login(page); const panel = await upgradePanel(page); await prepare(panel);
  await panel.getByRole('button', {name:'升级', exact:true}).click();
  await expect(panel.getByRole('button', {name:'仍然升级', exact:true})).toBeEnabled();
  await expect(panel).toContainText('无法确认');
  page.once('dialog', dialog => dialog.dismiss());
  await panel.getByRole('button', {name:'仍然升级', exact:true}).click();
  await expect(panel.getByRole('button', {name:'仍然升级', exact:true})).toBeEnabled();
  page.once('dialog', dialog => dialog.accept());
  await panel.getByRole('button', {name:'仍然升级', exact:true}).click();
  await expect(panel).toContainText('版本已准备，应用保持关闭', {timeout:15000});
  const rejected = await page.request.post('/api/action', {data:{action:'app-upgrade',app:'joplin',operation:'apply',plan_id:'stale'},headers:{'X-NAS-Request':'1'}});
  expect(rejected.status()).toBe(400);
});
