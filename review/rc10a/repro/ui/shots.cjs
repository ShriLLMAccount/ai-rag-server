// Purpose: six small pictures for the report (invented data).   How: OUT=<folder> python run.py shots.cjs
const L = require('./lib.cjs'), seed = require('./seed.cjs');
(async () => {
  const { browser, context } = await L.start({ viewport: { width: 1100, height: 700 } }); const p = await L.page(context); await L.login(p); const s = await seed(L, p); const shot = (n) => p.screenshot({ path: `${process.env.OUT}/${n}.png` });
  await context.route('**/workflow-runs/check', async (r) => { await L.wait(500); r.continue(); });
  await L.go(p, '#/reviews/new'); await p.locator('form textarea').nth(1).fill('x = 1'); await p.dblclick('text=Check and start'); await p.waitForTimeout(1500); await shot('two-dialogs-after-a-double-click');
  await context.route('**/api/auth/me', (r) => r.fulfill({ status: 503, body: 'x' })); await p.goto('about:blank'); await p.goto(L.BASE + '/#/chat/c_a'); await p.waitForSelector('form'); await context.route('**/api/auth/login', (r) => r.abort()); await p.fill('input[name=username]', 'admin'); await p.fill('input[name=password]', 'x'); await p.click('button[type=submit]'); await p.waitForTimeout(400); await shot('server-away-looks-like-a-wrong-password'); await context.unroute('**/api/auth/me'); await context.unroute('**/api/auth/login');
  await p.evaluate(() => localStorage.setItem('theme', 'dark')); await p.goto('about:blank'); await p.goto(L.BASE + `/#/agent/run/${s.run.id}`); await p.waitForTimeout(1200); await shot('agent-plan-dark');
  await p.goto('about:blank'); await p.goto(L.BASE + '/#/chat/c_a'); await p.waitForTimeout(1000); await shot('chat-dark');
  const csrf = (await L.json(p, '/api/auth/me')).csrf_token; await p.evaluate((t) => { localStorage.setItem('theme', 'light'); return fetch('/api/conversations/c_b', { method: 'GET' }); }, csrf); await p.goto('about:blank'); await p.goto(L.BASE + '/#/chat/c_b'); await p.waitForSelector('[aria-label=Message]'); await p.evaluate((t) => fetch('/api/conversations/c_b', { method: 'DELETE', headers: { 'X-CSRF-Token': t } }), csrf); await p.fill('[aria-label=Message]', 'a long question'); await p.keyboard.press('Enter'); await p.waitForTimeout(9500); await shot('deleted-elsewhere-waits-for-ever');
  await p.setViewportSize({ width: 390, height: 760 }); await L.go(p, '#/admin/audit'); await shot('phone-audit-log');
  await browser.close();
})();
