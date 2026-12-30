// Browser walk through conversations: change a question, earlier versions, going on elsewhere, search, pins, drafts, pictures,
// what would be sent, formulas, and a connection that breaks. Env as in ui_walk.cjs, and SLOW: a conversation whose answers take a while.
const { chromium } = require('playwright');
const { BASE, OUT = '.', AIRAG_E2E_USER: USER, AIRAG_E2E_PASSWORD: PASSWORD, SLOW, WITH_PROJECT } = process.env;
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /Failed to load resource: .*(401|409|ERR_INTERNET_DISCONNECTED)/, /HTTP 409 POST .*\/(messages|edit)$/, /ApiError/, /TypeError: (network error|Failed to fetch)/];
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAIAAAACUFjqAAAAEklEQVR42mP8z8Dwn4EIwDiqEAB6bAoCq0V8rwAAAABJRU5ErkJggg==', 'base64');
(async () => {
  let failures = 0;
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] });
  const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
  const page = await context.newPage();
  page.setDefaultTimeout(8000);
  const problems = [];
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') problems.push(`console.${m.type()}: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  const step = async (name, fn) => {
    try { await fn(); console.log('OK  ', name); } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n').slice(0, 3).join(' '));
      await page.screenshot({ path: `${OUT}/fail-${name.replace(/\W+/g, '_')}.png` }).catch(() => {});
    }
  };
  const must = (ok, what) => { if (!ok) throw new Error(what); };
  const field = '.composer textarea';
  const idle = () => page.waitForSelector('.composer button.danger', { state: 'hidden', timeout: 15000 });
  const say = async (text) => { const n = await page.locator('.msg.assistant').count(); await page.fill(field, text); await page.keyboard.press('Enter'); await page.waitForFunction((k) => document.querySelectorAll('.msg.assistant .basis').length > k, n, { timeout: 15000 }); await idle(); };
  const questions = () => page.$$eval('.msg.user .msg-body', (els) => els.map((e) => e.textContent));
  const choose = async (opener, label) => { await opener.click(); await page.click(`.menu button:has-text("${label}")`); };

  await page.goto(BASE + '/');
  await page.fill('input[name=username]', USER);
  await page.fill('input[name=password]', PASSWORD);
  await page.click('button[type=submit]');
  await page.waitForSelector('#topbar:not([hidden])');

  await step('a new conversation begins with a provider that costs nothing, and says what an answer is based on', async () => {
    await page.click('.sidebar button:has-text("New conversation")');
    await page.waitForSelector(field);
    await say('first question');
    await page.waitForSelector('.msg.assistant .basis:has-text("Simulated")');
  });
  await step('formulas, tables and prices are drawn as what they are', async () => {
    await say('Energy $E = mc^2$ and \\(\\frac{a}{\\sqrt{b}}\\), it costs $5 or $6.\n\n$$\\sum_{i=1}^{n} x_i = \\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix}$$\n\n$\\unknowncommand{x}$');
    const last = page.locator('.msg.user').last();
    must(await last.locator('math').count() === 3, `formulas: ${await last.locator('math').count()}`);
    must(await last.locator('math mfrac msqrt').count() === 1 && await last.locator('math mtable mtr').count() === 2, 'parts');
    must((await last.textContent()).includes('it costs $5 or $6.'), 'prices');
    must(await last.locator('code.tex').textContent() === '$\\unknowncommand{x}$', 'what is not known stays as it was written');
    must((await last.locator('math msup').first().boundingBox()).height > 5, 'drawn');
  });
  await step('a changed question takes the place of the old one, which can still be read', async () => {
    await say('third question');
    await page.locator('.msg.user').first().locator('button:has-text("Edit")').click();
    await page.waitForSelector('.msg.user textarea');
    must((await page.textContent('.msg.user:has(textarea)')).includes('5 messages'), 'what is set aside is said');
    await page.fill('.msg.user textarea', 'a better first question');
    await page.click('.msg.user button:has-text("Send again")');
    await page.waitForSelector('.msg.user button:has-text("Earlier versions (1)")', { timeout: 15000 });
    must(JSON.stringify(await questions()) === '["a better first question"]', JSON.stringify(await questions()));
    await page.click('button:has-text("Earlier versions (1)")');
    await page.waitForSelector('.modal .msg.user:has-text("third question")');
    await page.click('.modal .msg.assistant >> nth=0 >> button:has-text("Continue from here")');
    await page.waitForSelector('.title-row:has-text("continued from")');
    must(JSON.stringify(await questions()) === '["first question"]', JSON.stringify(await questions()));
  });
  await step('a refused change keeps what was typed', async () => {
    await page.selectOption('select[aria-label="Provider"]', '');
    await page.waitForTimeout(300);
    await page.locator('.msg.user').first().locator('button:has-text("Edit")').click();
    await page.fill('.msg.user textarea', 'words that must not be lost');
    await page.click('.msg.user button:has-text("Send again")');
    await page.waitForSelector('.toast.error');
    must(await page.inputValue('.msg.user textarea') === 'words that must not be lost', 'the text');
    await page.click('.msg.user button:has-text("Cancel")');
    must(JSON.stringify(await questions()) === '["first question"]', JSON.stringify(await questions()));
    await page.selectOption('select[aria-label="Provider"]', 'simulated');
    await page.waitForTimeout(300);
  });
  await step('asking again keeps the first answer', async () => {
    await page.click('.msg.assistant button:has-text("Regenerate")');
    await page.waitForSelector('button:has-text("Earlier versions (1)")', { timeout: 15000 });
    await idle();
  });
  await step('a picture is shown, and a model that cannot see is not said to have seen it', async () => {
    await page.setInputFiles('input[type=file]', { name: 'kiln.png', mimeType: 'image/png', buffer: PNG });
    await page.waitForSelector('.composer .chip.picture img');
    must(!(await page.$('.composer .warn-box')), 'the simulated provider accepts pictures');
    await page.selectOption('select[aria-label="Provider"]', 'blind');
    await page.waitForSelector('.composer .warn-box:has-text("not known to accept pictures")');
    await page.click('.composer .chip.picture button >> nth=0');
    await page.waitForSelector('.modal .preview-image');
    await page.waitForSelector('.modal .info-box:has-text("does not read text in pictures")');
    await page.click('.modal button:has-text("Close")');
    await page.selectOption('select[aria-label="Provider"]', 'simulated');
    await page.waitForSelector('.composer .warn-box', { state: 'detached' });
  });
  await step('what is typed and attached survives a reload', async () => {
    await page.fill(field, 'a draft');
    await page.waitForTimeout(600);
    await page.reload();
    await page.waitForSelector('.composer .chip.picture');
    must(await page.inputValue(field) === 'a draft', await page.inputValue(field));
    await page.click('.composer button[aria-label="Remove kiln.png"]');
  });
  await step('what would be sent can be read before it is sent', async () => {
    const before = await page.locator('.msg').count();
    await choose(page.locator('.chat-header .menu-button'), 'Show what would be sent');
    await page.waitForSelector('.modal .room-bar .p-question');
    must((await page.textContent('.modal')).includes('Nothing has been sent') && (await page.textContent('.modal')).includes('a draft'), 'preview');
    await page.click('.modal button:has-text("Close")');
    must(await page.locator('.msg').count() === before, 'nothing was sent');
    await page.fill(field, '');
  });
  await step('search finds words in messages; pinned ones stand first', async () => {
    await choose(page.locator('.chat-header .menu-button'), 'Pin to the top');
    await page.waitForSelector('.chat-header .badge:has-text("pinned")');
    await page.fill('input[aria-label="Search conversations"]', 'better');
    await page.waitForSelector('.conv-list .found:has-text("a better first question")');
    must(await page.locator('.conv-list a').count() === 1, 'one is found');
    await page.fill('input[aria-label="Search conversations"]', '');
    await page.waitForSelector('.conv-list .group:has-text("Pinned")');
    must((await page.textContent('.conv-list a >> nth=0')).includes('(continued)'), 'the pinned one is first');
  });
  await step('a conversation moves to a project and uses its memory', async () => {
    await choose(page.locator('.chat-header .menu-button'), 'Move to a project');
    await page.selectOption('.modal select', WITH_PROJECT);
    await page.click('.modal button.primary');
    await page.waitForSelector('.title-row .badge.info');
    await say('hello');
    await page.waitForSelector('.basis:has-text("1 entry of the project memory")');
    await choose(page.locator('.msg.assistant').last().locator('.menu-button'), 'Save to the project memory');
    await page.waitForSelector('.modal .warn-box:has-text("A model wrote this")');
    await page.fill('.modal textarea', 'Glazes are mixed on Mondays.');
    await page.selectOption('.modal select', 'convention');
    await page.click('.modal button.primary');
    await page.waitForSelector('.toast.ok');
    await say('hello again');
    await page.waitForSelector('.basis:has-text("2 entries of the project memory")');
  });
  await step('an answer that was begun is complete after the connection was lost', async () => {
    await page.goto(BASE + '/#/chat/' + SLOW);
    await page.waitForSelector('.title-row:has-text("slow")');
    await page.fill(field, 'one two three four five six seven eight nine ten');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.msg.assistant .msg-body:has-text("Simulated")', { timeout: 15000 });
    await context.setOffline(true);
    await page.waitForSelector('.msg.warn-box:has-text("No connection to AIRAG")', { timeout: 15000 });
    must(await page.isDisabled('.composer button.primary'), 'nothing can be sent now');
    await context.setOffline(false);
    await page.waitForSelector('.msg.assistant .basis', { timeout: 30000 });
    must((await questions()).length === 1 && await page.locator('.msg.assistant').count() === 1, 'asked once');
    must((await page.textContent('.msg.assistant .msg-body')).includes('Data classification'), 'the whole answer');
  });
  await step('a long conversation gets a summary that can be read and changed', async () => {
    await page.goto(BASE + '/#/chat');
    await page.click('.conv-list a:has-text("(continued)")');
    await page.waitForSelector('.title-row:has-text("continued from")');
    for (const q of ['and', 'so', 'on']) await say(q);
    await choose(page.locator('.chat-header .menu-button'), 'Summarize the beginning');
    await page.click('.modal button:has-text("Ask for a summary")');
    await page.waitForSelector('.modal p:has-text("Simulated text")', { timeout: 15000 });
    await page.fill('.modal textarea', 'They greeted each other.');
    await page.click('.modal button:has-text("Save")');
    await say('go on');
    await page.waitForSelector('.basis:has-text("summary of earlier messages")');
  });
  await step('delete takes the answer along', async () => {
    const n = await page.locator('.msg.assistant').count();
    await choose(page.locator('.msg.user').first().locator('.menu-button'), 'Delete with its answer');
    await page.click('.modal button.danger');
    await page.waitForFunction((k) => document.querySelectorAll('.msg.assistant').length === k - 1, n);
  });
  await step('a phone shows the same without scrolling sideways', async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(300);
    must(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'sideways');
    must(await page.locator('.chat-header .menu-button').isHidden(), 'the choices are folded away');
    await page.click('.chat-header .fold');
    await page.locator('.chat-header .menu-button').click();
    const box = await page.locator('.menu[role=menu]').boundingBox();
    must(box.x >= 0 && box.x + box.width <= 390, `menu at ${JSON.stringify(box)}`);
    await page.keyboard.press('Escape');
    must(await page.locator('.menu[role=menu]').count() === 0, 'closed by Escape');
    await page.screenshot({ path: `${OUT}/chat-phone.png` });
  });
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
