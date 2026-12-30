// Browser end-to-end walkthrough of the UI against a running server (driven by tests/e2e/test_browser.py).
// Env: BASE (server URL), AIRAG_E2E_USER, AIRAG_E2E_PASSWORD, OUT (directory for failure screenshots).
const { chromium } = require('playwright');
const BASE = process.env.BASE || 'http://127.0.0.1:8080';
const OUT = process.env.OUT || '.';
const USER = process.env.AIRAG_E2E_USER || 'admin';
const PASSWORD = process.env.AIRAG_E2E_PASSWORD || '';
// Responses that are expected during the walk (probe before sign-in, git status of a non-repository).
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /HTTP 404 GET .*\/git\/status$/, /Failed to load resource: .* (401|404)/];
(async () => {
  let failures = 0;
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] }); // no outside service
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const problems = [];
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') problems.push(`console.${m.type()}: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  let dialogs = 0;
  page.on('dialog', async (d) => { dialogs++; await d.dismiss(); });
  const step = async (name, fn) => {
    try { await fn(); console.log('OK  ', name); } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n')[0]);
      await page.screenshot({ path: `${OUT}/fail-${name.replace(/\W+/g, '_')}.png` }).catch(() => {});
    }
  };

  await page.goto(BASE + '/');
  await step('login', async () => {
    await page.fill('input[name=username]', USER);
    await page.fill('input[name=password]', PASSWORD);
    await page.click('button[type=submit]');
    await page.waitForSelector('#topbar:not([hidden])', { timeout: 5000 });
  });
  await step('chat: new conversation + stream', async () => {
    await page.waitForSelector('h1:has-text("First steps")'); // nothing exists yet
    await page.click('#nav a[data-route=chat]');
    await page.click('text=New conversation');
    await page.waitForSelector('.chat textarea');
    await page.fill('.chat textarea', 'Hello **world**, show me `code`');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.msg.assistant >> text=Simulated response', { timeout: 10000 });
    await page.waitForSelector('.composer button.danger', { state: 'hidden', timeout: 10000 });
    await page.waitForSelector('.msg.assistant strong:has-text("Simulated response")');
  });
  await step('chat: model output is not rendered as HTML', async () => {
    await page.fill('.chat textarea', 'Show <img src=x onerror="alert(1)"> and <script>alert(2)</script> [x](javascript:alert(3))');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.composer button.danger', { state: 'hidden', timeout: 10000 });
    await page.waitForTimeout(300);
    const injected = await page.$$eval('.msg-body img, .msg-body script, .msg-body a[href^="javascript"]', (els) => els.length);
    if (injected) throw new Error(`${injected} injected element(s) rendered`);
    if (dialogs) throw new Error('a script dialog was opened');
  });
  await step('chat: rename', async () => {
    await page.click('.chat-header .conv-title');
    await page.fill('.modal input', 'Renamed chat');
    await page.click('.modal button.primary');
    await page.waitForSelector('.conv-title >> text=Renamed chat');
  });
  await step('code: create project', async () => {
    await page.click('#nav a[data-route=code]');
    await page.waitForSelector('.toolbar');
    const hasProject = await page.$('.code-layout');
    if (!hasProject) {
      await page.click('text=New project');
      await page.fill('.modal input', 'demo');
      await page.click('.modal button.primary');
    }
    await page.waitForSelector('.code-layout', { timeout: 5000 });
  });
  await step('code: new file + edit + save', async () => {
    await page.click('button[title="New file"]');
    await page.fill('.modal input', 'src/app.py');
    await page.click('.modal button.primary');
    await page.waitForSelector('textarea.editor');
    await page.click('textarea.editor');
    await page.keyboard.type('def add(a, b):\n    return a + b\n');
    await page.keyboard.press('Control+s');
    await page.waitForSelector('.toast.ok', { timeout: 5000 });
  });
  await step('code: assistant proposes patch from message', async () => {
    await page.click('.tabs button:has-text("Assistant")');
    await page.waitForSelector('.side-panel .empty button, .side-panel .chat textarea', { timeout: 5000 });
    if (await page.$('.side-panel .empty button')) await page.click('.side-panel .empty button');
    await page.waitForSelector('.side-panel .chat textarea');
    await page.fill('.side-panel .chat textarea', 'Please apply:\n<<<FILE src/hello.py\nprint("hi")\nFILE>>>');
    await page.click('.side-panel .chat button.primary:has-text("Send")');
    await page.waitForSelector('.side-panel .msg.assistant >> text=Simulated response', { timeout: 10000 });
    await page.waitForTimeout(800);
    await page.click('.side-panel .msg.assistant button:has-text("patch")');
    await page.waitForSelector('.patch-detail .diff', { timeout: 5000 });
  });
  await step('code: approve patch', async () => {
    await page.click('.patch-detail button:has-text("Approve")');
    await page.click('.modal button.primary');
    await page.waitForSelector('.patch-detail .badge:has-text("applied")', { timeout: 5000 });
    await page.waitForSelector('.node:has-text("hello.py"), .node:has-text("src")');
  });
  await step('code: revert patch', async () => {
    await page.click('.patch-detail button:has-text("Revert")');
    await page.click('.modal button.primary');
    await page.waitForSelector('.patch-detail .badge:has-text("reverted")', { timeout: 5000 });
  });
  await step('code: run tab disabled message', async () => {
    await page.click('.tabs button:has-text("Run")');
    await page.waitForSelector('.side-panel >> text=Code execution is disabled', { timeout: 5000 });
  });
  await step('code: git init + commit', async () => {
    await page.click('.tabs button:has-text("Git")');
    await page.click('.side-panel button:has-text("Initialize repository")');
    await page.waitForSelector('.side-panel textarea[placeholder="Commit message"]', { timeout: 5000 });
    await page.fill('.side-panel textarea[placeholder="Commit message"]', 'Initial commit');
    await page.click('.side-panel button:has-text("Commit")');
    await page.waitForSelector('.side-panel >> text=Initial commit', { timeout: 5000 });
  });
  await step('code: index + search', async () => {
    await page.click('.tabs button:has-text("Search")');
    await page.click('.side-panel button:has-text("Update index")');
    await page.waitForSelector('.toast.ok >> text=Index updated', { timeout: 10000 });
    await page.waitForSelector('.side-panel >> text=/[1-9][0-9]* passages/', { timeout: 5000 });
    await page.waitForTimeout(300);
    await page.fill('.side-panel input[aria-label="Search"]', 'add');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.side-panel .source', { timeout: 5000 });
  });
  await step('code: find text, open at the line, several open files', async () => {
    await page.fill('.side-panel input[aria-label="Text in files"]', 'return a');
    await page.keyboard.press('Enter');
    await page.click('.side-panel .hit a:has-text("src/app.py:2")');
    const chosen = await page.$eval('textarea.editor', (t) => t.value.slice(t.selectionStart, t.selectionEnd));
    if (chosen.trim() !== 'return a + b') throw new Error('selected: ' + chosen);
    await page.click('button[title="New file"]');
    await page.fill('.modal input', 'notes.md');
    await page.click('.modal button.primary');
    await page.waitForSelector('.file-tab.active:has-text("notes.md")');
    await page.click('textarea.editor');
    await page.keyboard.type('unsaved words');
    await page.click('.file-tab button:has-text("app.py")');
    await page.waitForSelector('.file-tab:has-text("● notes.md")');
    if (!(await page.inputValue('textarea.editor')).startsWith('def add')) throw new Error('wrong file is shown');
    await page.click('#nav a[data-route=reviews]');
    await page.click('#nav a[data-route=code]');
    await page.click('.file-tab button:has-text("notes.md")');
    if ((await page.inputValue('textarea.editor')) !== 'unsaved words') throw new Error('unsaved text was lost');
    await page.keyboard.press('Control+p');
    await page.keyboard.type('app');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.file-tab.active:has-text("app.py")');
    await page.click('.file-tab:has-text("notes.md") .close');
    await page.click('.modal button:has-text("Discard")');
    await page.waitForSelector('.file-tab:has-text("notes.md")', { state: 'detached' });
  });
  await step('theme: light, dark, auto; kept after a reload', async () => {
    const bg = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    await page.click('#whoami');
    await page.click('#btn-theme');
    const light = await bg();
    await page.click('#btn-theme');
    const dark = await bg();
    if (light === dark) throw new Error('light and dark look the same');
    await page.reload();
    await page.waitForSelector('#topbar:not([hidden])');
    if ((await bg()) !== dark) throw new Error('the choice was not kept');
    await page.click('#whoami');
    await page.click('#btn-theme');
    await page.keyboard.press('Escape');
    if (await page.isVisible('#btn-theme')) throw new Error('the menu of the account stays open');
  });
  await step('reviews: start run', async () => {
    await page.click('#nav a[data-route=reviews]');
    await page.click('text=Start review');
    await page.fill('textarea[placeholder^="Code or text"]', 'def f(x):\n    return eval(x)\n');
    await page.click('button:has-text("Check and start")');
    await page.waitForSelector('.modal .warn-box:has-text("All reviewers are simulated")');
    await page.click('.modal button:has-text("Start review")');
    await page.waitForSelector('.badge.ok:has-text("completed")', { timeout: 20000 });
    await page.waitForSelector('section[aria-label=Findings] summary:has-text("eval() runs whatever text it gets")');
  });
  await step('reviews: handoff record', async () => {
    await page.goto(BASE + '/#/reviews/tasks');
    await page.click('button:has-text("New record")');
    await page.fill('.modal textarea >> nth=0', 'Ship UI');
    await page.click('.modal button.primary');
    await page.waitForSelector('h3:has-text("Ship UI")', { timeout: 5000 });
  });
  await step('admin: provider quick preset fills the form safely', async () => {
    await page.goto(BASE + '/#/admin/providers');
    await page.click('button:has-text("Add provider")');
    await page.selectOption('.modal select >> nth=0', { label: 'Google AI Studio (Gemini)' });
    const key = await page.inputValue('.modal input[placeholder^="AIRAG_KEY"]');
    if (key !== 'AIRAG_KEY_GEMINI') throw new Error('preset did not fill the key reference: ' + key);
    const approved = await page.$$eval('.modal fieldset input[type=checkbox]:checked', (els) => els.length);
    if (approved !== 1) throw new Error('cloud preset must start approved for exactly one classification, got ' + approved);
    await page.click('.modal button:has-text("Close")');
  });
  await step('admin: a test does not call a canned provider verified', async () => {
    await page.goto(BASE + '/#/admin/providers');
    await page.click('button:has-text("Test…")');
    await page.click('.modal button:has-text("Run test")');
    await page.waitForSelector('.modal :text("no model was asked, nothing is verified")', { timeout: 15000 });
    if (await page.$('.modal .badge.ok:has-text("verified")')) throw new Error('shown as verified');
    await page.click('.modal button:has-text("Close")');
  });
  for (const tab of ['status', 'providers', 'embeddings', 'workers', 'jobs', 'batch', 'audit']) {
    await step(`admin: ${tab}`, async () => {
      await page.goto(BASE + `/#/admin/${tab}`);
      await page.waitForSelector('.page > *', { timeout: 5000 });
      await page.waitForTimeout(300);
    });
  }
  await step('logout + login screen', async () => {
    await page.click('#whoami');
    await page.click('#btn-logout');
    await page.waitForSelector('input[name=username]', { timeout: 5000 });
  });
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
