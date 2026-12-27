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


test('compact backup metrics keep recovery details collapsed and preserve them on refresh', async ({page,request}) => {
  const captured='2026-01-01T00:00:00+00:00', pending='2026-01-02T00:00:00+00:00';
  const account={id:'fixture',name:'测试网盘',state:'ready',auto_backup:true,
    backup:{state:'running',progress:{resource:'data',total_bytes:null,verified_bytes:1048576,stale:false}},
    coverage:{resources:[{resource:'data',committed:true,captured_at:captured,pending_at:pending},{resource:'database',committed:true,captured_at:null}],newer_files:'yes'}};
  const publish=()=>fixture(request,'cloud-progress',{cloud:{prepared:true,accounts:[account]}});
  await publish();await login(page);await page.getByRole('link',{name:'备份',exact:true}).click();
  await expect(page.locator('.cloud-metric')).toHaveCount(3);
  await expect(page.locator('.cloud-verified dd')).toHaveText('1.0 MiB');
  await expect(page.locator('.cloud-remaining')).toBeHidden();
  await expect(page.locator('.cloud-capture-target')).toBeHidden();
  await expect(page.locator('.cloud-transferred')).toHaveCount(0);
  await page.locator('.cloud-coverage summary').click();
  await page.locator('.cloud-coverage summary').focus();
  await expect(page.locator('.cloud-remaining')).toHaveText('总量尚未确定');
  await expect(page.locator('.cloud-capture-target')).toContainText('2026');
  await expect(page.locator('.cloud-coverage')).toContainText('捕获时间未记录');
  account.backup.progress.verified_bytes=2097152;await publish();
  await expect(page.locator('.cloud-verified dd')).toHaveText('2.0 MiB',{timeout:10000});
  await expect(page.locator('.cloud-remaining')).toBeVisible();
  await expect(page.locator('.cloud-coverage summary')).toBeFocused();
  account.backup.progress.remaining_bytes=2097152;await publish();
  await expect(page.locator('.cloud-remaining')).toHaveText('2.0 MiB',{timeout:10000});
  account.backup.progress.stale=true;await publish();
  await expect(page.locator('.cloud-verified dd')).toHaveText('待确认',{timeout:10000});
  await expect(page.locator('.cloud-remaining')).toHaveText('待确认（状态已过期）');
  account.backup.state='failed';await publish();await expect(page.locator('.cloud-metrics')).toHaveCount(0,{timeout:10000});
  await expect(page.locator('.cloud-remaining')).toHaveCount(0);
  expect(await page.locator('progress').count()).toBe(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBeTruthy();
});

test('compact live metrics distinguish transfer, waiting and unavailable reports', async ({page,request}) => {
  const now=Date.now()/1000;
  const account={id:'live-fixture',name:'实时网盘',state:'ready',auto_backup:true,
    backup:{state:'running',progress:{task:'one',resource:'data',uploaded_bytes:2097152,downloaded_bytes:1048576,verified_bytes:1048576,uploaded_recent_speed:1024,downloaded_recent_speed:512,updated_at:now,last_progress_at:now,activity:'progressing',stale:false}}};
  const publish=()=>fixture(request,'cloud-progress',{cloud:{prepared:true,accounts:[account]}});
  await publish();await login(page);await page.getByRole('link',{name:'备份',exact:true}).click();
  await expect(page.locator('.cloud-upload-speed dd')).toHaveText('1.0 KiB/s');
  await expect(page.locator('.cloud-read-speed dd')).toHaveText('512 B/s');
  await expect(page.locator('.cloud-account-heading .cloud-activity-state')).toHaveText('正在推进');
  await expect(page.locator('.cloud-progress-time')).toHaveCount(0);
  if(test.info().project.name==='mobile')await page.setViewportSize({width:320,height:800});
  await page.evaluate(()=>window.scrollTo(0,0));
  await page.screenshot({path:test.info().outputPath('compact-backup.png'),fullPage:true});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBeTruthy();
  account.backup.progress={...account.backup.progress,uploaded_recent_speed:0,downloaded_recent_speed:0,activity:'waiting',updated_at:Date.now()/1000,last_progress_at:now-60};await publish();
  await expect(page.locator('.cloud-activity-state')).toHaveText('等待进展',{timeout:10000});
  await expect(page.locator('.cloud-upload-speed dd')).toHaveText('0 B/s');
  await expect(page.locator('.cloud-progress-time')).toContainText('最近进展');
  account.backup.progress={...account.backup.progress,stale:true,activity:'stale',uploaded_recent_speed:999};await publish();
  await expect(page.locator('.cloud-activity-state')).toHaveText('进度更新中断',{timeout:10000});
  await expect(page.locator('.cloud-upload-speed dd')).toHaveText('未知');
  account.backup.progress={task:'two',resource:'data',stale:false,activity:'observing'};await publish();
  await expect(page.locator('.cloud-verified dd')).toHaveText('未知',{timeout:10000});
  await expect(page.locator('.cloud-upload-speed dd')).toHaveText('待测');
  await page.route('**/api/status',route=>route.abort());
  await expect(page.locator('.cloud-activity-state')).toHaveText('进度更新中断',{timeout:10000});
  await expect(page.locator('.cloud-upload-speed dd')).toHaveText('未知');
  await page.unroute('**/api/status');
  account.backup.state='success';await publish();await expect(page.locator('.cloud-metrics')).toHaveCount(0,{timeout:10000});
});
