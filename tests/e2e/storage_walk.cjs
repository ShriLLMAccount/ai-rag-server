// Browser walk while the storage refuses something: what the page says of it, and what can be done. Env as in ui_walk.cjs; FAULT: a file with what is refused.
const { chromium } = require('playwright');
const { BASE, OUT = '.', AIRAG_E2E_USER: USER, AIRAG_E2E_PASSWORD: PASSWORD, PROJECT, FAULT } = process.env;
const fs = require('fs');
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /Failed to load resource: .*(401|404|503|507)/, /HTTP 404 GET .*\/git\/(status|log)/, /HTTP 50[37] POST .*\/(decision|finish)$/, /ApiError/];
(async () => {
  let failures = 0;
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  const problems = [];
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') problems.push(`console.${m.type()}: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  page.on('dialog', (d) => d.accept()); // "leave the page?" with text that is not saved
  const step = async (name, fn) => {
    try { await fn(); console.log('OK  ', name); } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n').slice(0, 3).join(' '));
      await page.screenshot({ path: `${OUT}/fail-${name.replace(/\W+/g, '_')}.png` }).catch(() => {});
      await page.keyboard.press('Escape').catch(() => {});
    }
  };
  const must = (ok, what) => { if (!ok) throw new Error(what); };
  const fault = (match) => (match ? fs.writeFileSync(FAULT, match) : fs.rmSync(FAULT, { force: true })); // see test_browser.py
  const toast = (text) => page.waitForSelector(`.toast:has-text("${text}")`);
  const content = async (path) => (await page.evaluate(async ([p, f]) => (await (await fetch(`/api/projects/${p}/files/content?path=${f}`)).json()).content, [PROJECT, path]));

  await page.goto(BASE + '/');
  await page.fill('input[name=username]', USER);
  await page.fill('input[name=password]', PASSWORD);
  await page.click('button[type=submit]');
  await page.waitForSelector('#topbar:not([hidden])');
  await page.goto(BASE + '/#/code');
  await page.waitForSelector('.tree .node');

  await step('a patch that stops half way names its files, and a button puts them back', async () => {
    await page.click('.side-panel .tabs button:has-text("Patches")');
    fault('put');
    await page.click('.side-panel a:has-text("Two changes")');
    await page.click('.patch-detail button:has-text("Approve & apply")');
    await page.click('.modal button.primary');
    await toast('could not be restored');
    must((await page.textContent('.toast:has-text("could not be restored")')).includes('a.py'), 'the file is named');
    must(await content('a.py') === 'a = 2\n' && await content('b.py') === 'b = 1\n', 'one is changed');
    const back = '.patch-detail button:has-text("Put the files back")';
    await page.waitForSelector(back);
    await page.click(back);
    await page.waitForSelector('.toast:has-text("not in order yet")');
    await page.screenshot({ path: `${OUT}/patch.png` });
    fault('');
    await page.waitForSelector(back);
    await page.click(back);
    await page.waitForSelector(back, { state: 'detached' });
    must(await content('a.py') === 'a = 1\n' && await content('b.py') === 'b = 1\n', 'both as before');
  });

  await step('a file is saved, and the page says that its entry is missing', async () => {
    await page.click('.tree .node:has-text("a.py")');
    await page.waitForSelector('.file-tab.active:has-text("a.py")');
    await page.fill('textarea.editor', 'a = 7\n');
    fault('INSERT INTO audit');
    await page.keyboard.press('Control+s');
    await toast('is added later');
    fault('');
    must(await content('a.py') === 'a = 7\n', 'saved');
  });

  await step('an answer that cannot be stored is shown, and the page says so', async () => {
    await page.goto(BASE + '/#/chat/c_1');
    await page.fill('.composer textarea', 'hello from a full disk');
    fault('SET content = ?, status');
    await page.keyboard.press('Enter');
    await toast('could not be stored');
    await page.waitForSelector('.msg.assistant:has-text("not stored yet")');
    must((await page.textContent('.msg.assistant .msg-body')).includes('full disk'), 'the answer is there');
    must(await page.locator('.toast:has-text("could not be stored")').count() === 1, 'said once');
    await page.reload();
    await page.waitForSelector('.msg.assistant:has-text("not stored yet") .msg-body:has-text("full disk")');
    await page.screenshot({ path: `${OUT}/answer.png` });
    fault('');
    const last = () => page.evaluate(async () => (await (await fetch('/api/conversations/c_1')).json()).messages.at(-1));
    must((await last()).stored === false, 'not stored yet');
    for (let i = 0; i < 100 && (await last()).stored === false; i++) await page.waitForTimeout(150);
    const m = await last();
    must(m.stored === undefined && m.status === 'complete', 'stored when there is room again');
    await page.reload();
    await page.waitForSelector('.msg.assistant .msg-body:has-text("full disk")');
    must(await page.locator('text="not stored yet"').count() === 0, 'stored by now');
  });
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
