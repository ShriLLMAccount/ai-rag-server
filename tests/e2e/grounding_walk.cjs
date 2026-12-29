// Browser walkthrough of the answer modes and the evidence panel (driven by tests/e2e/test_browser.py).
// Env: BASE, AIRAG_E2E_USER, AIRAG_E2E_PASSWORD, OUT (screenshots of every state), CONVERSATION (id of a project chat).
const { chromium } = require('playwright');
const { BASE, OUT, CONVERSATION, AIRAG_E2E_USER: USER, AIRAG_E2E_PASSWORD: PASSWORD } = process.env;
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /Failed to load resource: .* 401/];
(async () => {
  let failures = 0;
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] }); // no outside service
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  const problems = [];
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') problems.push(`console.${m.type()}: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  const step = async (name, fn) => {
    let ok = true;
    try { await fn(); console.log('OK  ', name); } catch (e) { ok = false; failures++; console.log('FAIL', name, '-', e.message.split('\n')[0]); }
    await page.screenshot({ path: `${OUT}/${ok ? '' : 'fail-'}${name.replace(/\W+/g, '_')}.png` }).catch(() => {});
  };
  const last = '.chat .msg.assistant:last-of-type';
  const expect = async (selector, text) => {
    // Polls: after Stop the page shows the state of the server as soon as that has settled.
    const until = Date.now() + 8000;
    let got = '';
    do {
      got = (await page.locator(selector).last().innerText({ timeout: 8000 })).replace(/\s+/g, ' ');
      if (got.includes(text)) return got;
      await page.waitForTimeout(100);
    } while (Date.now() < until);
    throw new Error(`expected "${text}" in "${got.slice(0, 300)}"`);
  };
  const ask = async (text, { wait = true } = {}) => {
    await page.fill('.chat textarea', text);
    await page.keyboard.press('Enter');
    if (wait) await page.waitForSelector('.composer button.danger', { state: 'hidden', timeout: 15000 });
  };
  const mode = async (value) => {
    await page.selectOption('.chat select[aria-label="Answer mode"]', value);
    await page.waitForTimeout(200);
  };
  const absent = async (selector, text) => {
    const got = await page.locator(selector).last().innerText();
    if (got.includes(text)) throw new Error(`"${text}" must not be visible`);
  };

  await page.goto(BASE + '/');
  await page.fill('input[name=username]', USER);
  await page.fill('input[name=password]', PASSWORD);
  await page.click('button[type=submit]');
  await page.waitForSelector('#topbar:not([hidden])', { timeout: 5000 });
  await page.goto(`${BASE}/#/chat/${CONVERSATION}`);
  await page.waitForSelector('.chat textarea', { timeout: 5000 });

  await step('fast navigation draws one view only', async () => {
    await page.evaluate(async (id) => {  // each change arrives while the view before it is still loading
      for (const v of ['reviews', 'chat', `chat/${id}`]) { location.hash = `#/${v}`; await new Promise((r) => setTimeout(r, 5)); }
    }, CONVERSATION);
    await page.waitForTimeout(1500);
    const [views, boxes] = [await page.locator('#view .layout').count(), await page.locator('#view textarea').count()];
    if (views !== 1 || boxes !== 1) throw new Error(`${views} chat layouts and ${boxes} message boxes`);
  });
  await step('a request that hangs does not block the menu', async () => {
    let release;
    const held = new Promise((r) => { release = r; });
    await page.route('**/api/projects', async (r) => { await held; await r.continue(); }, { times: 1 });
    await page.evaluate(() => { location.hash = '#/code'; });
    await page.waitForTimeout(300);
    await page.evaluate(() => { location.hash = '#/reviews/new'; });
    try {
      await page.waitForSelector('#view .tab-link.active', { timeout: 3000 });
    } finally {
      release(); // otherwise closing the browser waits for this request for ever
    }
    await page.waitForTimeout(300);
    if (await page.locator('#view .code-area').count()) throw new Error('the view that was left has drawn itself');
    await page.evaluate((id) => { location.hash = `#/chat/${id}`; }, CONVERSATION);
    await page.waitForSelector('.chat textarea', { timeout: 5000 });
  });
  await step('new project chat starts in assisted mode', async () => {
    const v = await page.inputValue('.chat select[aria-label="Answer mode"]');
    if (v !== 'assisted') throw new Error(`mode is ${v}`);
  });
  await step('strict: progress is shown, the draft is not', async () => {
    await mode('strict');
    await ask('How heavy is the Skerry 14?', { wait: false });
    await page.waitForSelector('.chat [role=status]', { timeout: 3000 });
    if ((await page.innerText(last)).includes('Kestrel')) throw new Error('draft text is visible');
  });
  await step('strict: confirmed statement stays, invented one is withheld', async () => {
    await page.waitForSelector('.composer button.danger', { state: 'hidden', timeout: 15000 });
    await expect(`${last} .msg-body`, 'The Skerry 14 weighs 84 kg');
    await absent(`${last} .msg-body`, 'Kestrel');
    await expect(`${last} .grounding`, 'Partly confirmed');
    if (await page.locator(`${last} .cite.confirmed`).count() !== 1) throw new Error('citation is not marked as confirmed');
  });
  await step('evidence panel: statement, passage, withheld text', async () => {
    await page.click(`${last} .grounding button:has-text("Details")`);
    await expect('.sources', 'confirmed');
    await expect('.sources', 'confirms a statement');
    await page.click('.sources summary:has-text("Withheld")');
    await expect('.sources', 'Kestrel');
    await page.click('.sources summary:has-text("How this answer was made")');
    await expect('.sources', 'Search time');
  });
  await step('clicking a citation highlights its passage', async () => {
    await page.click(`${last} .cite`);
    await expect('.sources .source.highlight', 'boats.md');
  });
  await step('strict: unknown code is refused without a model', async () => {
    await ask('What does ZX-9917 mean?');
    await expect(`${last} .msg-body`, 'never mention “ZX-9917”');
    await expect(`${last} .msg-meta .role`, 'APPLICATION');
    await expect(`${last} .grounding`, 'Not answered');
  });
  await step('strict: conflicting documents are both quoted', async () => {
    await ask('How many days are reports kept on the server?');
    await expect(`${last} .msg-body`, 'The documents disagree');
    await expect(`${last} .grounding`, 'documents disagree');
  });
  await step('strict: a provider error shows no draft and can be retried', async () => {
    await ask('Please fail now: how heavy is the Skerry 11?');
    await expect(last, 'scripted outage');
    await expect(last, 'Retry');
  });
  await step('strict: cancel leaves no unchecked text', async () => {
    await ask('Slowly: how heavy is the Skerry 11?', { wait: false });
    await page.waitForSelector('.composer button.danger:visible', { timeout: 3000 });
    await page.waitForTimeout(300);
    await page.click('.composer button.danger');
    await page.waitForSelector('.composer button.danger', { state: 'hidden', timeout: 8000 });
    await expect(`${last} .msg-meta`, 'cancelled');
    await absent(`${last} .msg-body`, 'Skerry');
  });
  await step('assisted: nothing is removed, statements and citations are marked', async () => {
    await mode('assisted');
    await ask('Tell me about the workshop hours');
    await expect(`${last} .msg-body`, 'Workshops are often noisy');
    await expect(`${last} .grounding`, 'Checked');
    for (const s of ['confirmed', 'invalid']) {
      if (await page.locator(`${last} .cite.${s}`).count() !== 1) throw new Error(`no citation marked ${s}`);
    }
    await page.click(`${last} .grounding button:has-text("Details")`);
    await expect('.sources', 'named sources that do not exist');
  });
  await step('assisted: every citation shows its own result', async () => {
    await ask('Compare the Skerry 14 and the Skerry 11');
    await expect(`${last} .msg-body`, '58 kg');
    const got = await page.locator(`${last} .cite`).evaluateAll((els) => els.map((e) => e.className.replace('cite ', '')).join(' '));
    if (got !== 'unconfirmed confirmed unconfirmed confirmed') throw new Error(`citations are marked: ${got}`);
    if (await page.locator(`${last} code`).innerText() !== `row${await page.locator(`${last} .cite >> nth=0`).innerText()}`) throw new Error('code was changed');
  });
  await step('general: no sources, no marks', async () => {
    await mode('general');
    await ask('Say hello');
    await expect(`${last} .msg-body`, 'Hello');
    if (await page.locator(`${last} .grounding, ${last} .cite`).count()) throw new Error('general chat shows a check');
  });
  await step('after a reload the evidence is still there', async () => {
    await page.reload();
    await page.waitForSelector('.chat .msg.assistant');
    const first = '.chat .msg.assistant >> nth=0';
    await page.locator(first).locator('.grounding button').click();
    await expect('.sources', 'confirms a statement');
    if (await page.inputValue('.chat select[aria-label="Answer mode"]') !== 'general') throw new Error('the chosen mode was not kept');
  });
  await step('an index from an older version is announced and can be updated', async () => {
    await page.goto(`${BASE}/#/code`);
    await page.click('.tabs button:has-text("Search")');
    await expect('.warn-box', 'indexed by an older version');
    await page.click('button:has-text("Update index")');
    await page.waitForSelector('.warn-box:has-text("older version")', { state: 'detached', timeout: 8000 });
  });
  await step('narrow screen', async () => {
    await page.setViewportSize({ width: 420, height: 900 });
    await page.waitForTimeout(300);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    if (wide > 2) throw new Error(`the page scrolls sideways by ${wide}px`);
  });
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
