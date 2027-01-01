// What an administrator sees after a restore on another machine, and when a backup lacks something. Desktop and phone.
// Driven by tests/e2e/test_browser.py. Env: BASE, AIRAG_E2E_USER, AIRAG_E2E_PASSWORD, OUT.
const { chromium } = require('playwright');
const { inside, contrast } = require('./looks.cjs');
const { BASE, OUT } = process.env;
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /Failed to load resource/];
(async () => {
  let failures = 0;
  const problems = [];
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] }); // no outside service
  const open = async (options) => {
    const page = await (await browser.newContext(options)).newPage();
    page.setDefaultTimeout(12000);
    page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') problems.push(`console.${m.type()}: ${m.text()}`); });
    page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
    page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
    await page.goto(BASE + '/');
    await page.fill('input[name=username]', process.env.AIRAG_E2E_USER);
    await page.fill('input[name=password]', process.env.AIRAG_E2E_PASSWORD);
    await page.click('button[type=submit]');
    await page.waitForSelector('#topbar:not([hidden])');
    return page;
  };
  const step = async (name, page, fn) => {
    try { await fn(); console.log('OK  ', name); } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n').slice(0, 3).join(' '));
      await page.screenshot({ path: `${OUT}/fail-${name.replace(/\W+/g, '_')}.png`, fullPage: true }).catch(() => {});
    }
  };
  const page = await open({ viewport: { width: 1400, height: 900 }, colorScheme: 'light' });
  await step('the page says that a reconciliation is owed', page, async () => {
    await page.goto(BASE + '/#/admin/status');
    await page.waitForSelector('.attention li:has-text("airag reconcile")');
  });
  await step('a backup that was changed since its check is not called good', page, async () => {
    await page.waitForSelector('#backups .badge.warn:has-text("changed since its check")');
    await page.waitForSelector('#backups :text("A check says what was found when it was made")');
    await page.waitForSelector('#backups :text("The file has changed since")');
    if (await page.$('#backups .badge:has-text("good")')) throw new Error('it is called good');
    await inside(page); await contrast(page);
  });
  await step('an incomplete backup is not called good, and it is said what it lacks', page, async () => {
    await page.click('button:has-text("Make a backup now")');
    await page.waitForSelector('#backups .badge:has-text("incomplete, just now")');
    await page.waitForSelector('#backups :text("1 upload not what was uploaded")');
    await page.waitForSelector('#backups .warn-box:has-text("The archive is undamaged")');
    if (await page.$('#backups .badge:has-text("good")')) throw new Error('it is called good as well');
    await inside(page); await contrast(page);
  });
  await step('the connections say why nothing leaves the own network, and the normal mode cannot be chosen', page, async () => {
    await page.goto(BASE + '/#/admin/costs');
    await page.waitForSelector('#held:has-text("./airagctl reconcile")');
    await page.waitForSelector('#held li:has-text("no data of this installation from before")');
    const status = await page.evaluate(async () => (await (await fetch('/api/connections')).json()).modes.find((m) => m.value === 'normal').possible);
    if (status !== false) throw new Error('the normal mode is offered');
    await inside(page); await contrast(page);
  });
  const phone = await open({ viewport: { width: 375, height: 740 }, colorScheme: 'dark', isMobile: true, hasTouch: true });
  for (const [where, what] of [['admin/status', '#backups .badge'], ['admin/costs', '#held']]) {
    await step(`phone, dark: ${where} fits and is readable`, phone, async () => {
      await phone.goto(BASE + '/#/' + where);
      await phone.waitForSelector(what);
      await inside(phone); await contrast(phone);
    });
  }
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
