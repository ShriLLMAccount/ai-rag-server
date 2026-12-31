// Purpose: (1) a page whose program part was never loaded, opened without a connection: does "Try again" work afterwards? (2) are typed texts
// lost when saving a dialog fails? (3) is a login page part of (1)?   How: python run.py recover.cjs     DEFECT lines show existing defects of RC9.
const L = require('./lib.cjs');
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context); await L.login(p, 'admin', '#/start'); await p.waitForTimeout(500);
  await context.setOffline(true); await L.go(p, '#/tasks'); console.log('offline:', JSON.stringify((await p.innerText('.failed p')).slice(0, 90))); await context.setOffline(false); await p.waitForTimeout(6000);
  const auto = !(await p.locator('.failed').count()); console.log(auto ? 'PASS' : 'DEFECT', 'comes back by itself within 6 s');
  if (!auto) { await p.click('.failed button'); await p.waitForTimeout(1500); console.log(await p.locator('.failed').count() ? 'DEFECT "Try again" does not help' : 'PASS "Try again" helps'); await L.go(p, '#/start'); await L.go(p, '#/tasks'); console.log('  leaving and coming back:', await p.locator('.failed').count() ? 'still broken' : 'works'); }
  const lost = async (what, hash, open, field) => { await L.go(p, hash); await open(); await p.fill(field, 'Ten minutes of careful writing'); await context.route('**/api/**', (r) => (r.request().method() === 'GET' ? r.continue() : r.abort())); await p.click('.modal-actions .primary'); await p.waitForTimeout(700); await context.unroute('**/api/**'); const there = await p.locator('.modal').count(); console.log(there ? 'PASS  ' : 'DEFECT', what, there ? 'dialog stays open' : 'dialog closed, text gone; page says', JSON.stringify(await p.innerText('#toasts'))); await p.keyboard.press('Escape'); if (await p.locator('.modal').count()) { await p.locator('.modal-actions .danger').last().click().catch(() => {}); } await p.waitForTimeout(300); };
  await lost('handoff record', '#/reviews/tasks', () => p.click('text=New record'), '.modal textarea >> nth=0');
  await lost('system instructions of a conversation', '#/chat/c_a', () => p.click('.chat-header button:has-text("Settings")'), '.modal textarea >> nth=0');
  await lost('new workflow', '#/reviews/workflows', () => p.click('text=New workflow'), '.modal input >> nth=0');
  await browser.close();
})();
