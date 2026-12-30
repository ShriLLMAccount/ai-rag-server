// What the internal review found in the page: typed text, files and differences that were lost without a word. Env as in ui_walk.cjs, and
// PROJECT; the conversations c_a and c_b have answers that take a while.
const { walk } = require('./walk.cjs');
const { PROJECT } = process.env;
walk([/HTTP 409 (PUT|POST) .*\/files\/(content|upload)$/, /HTTP 409 POST .*\/messages$/, /Failed to load resource: .*(409|ERR_FAILED|ERR_INTERNET_DISCONNECTED)/, /ApiError/, /TypeError: (network error|Failed to fetch)/], async (w) => {
  const { page, must, step, api, BASE } = w;
  page.on('dialog', (d) => d.accept());
  const field = '.composer textarea', change = 'textarea[aria-label="Change the message"]', ed = 'textarea.editor';
  const messages = async (id) => (await api('get', `/api/conversations/${id}`)).messages.map((m) => [m.role, m.status, m.content]);
  const show = async (id) => { await page.goto(`${BASE}/#/chat/${id}`); await page.waitForFunction((t) => (document.querySelector('.conv-title') || {}).textContent === t, `conv ${id}`); };
  const send = async (text) => { await page.fill(field, text); await page.keyboard.press('Enter'); };

  await step('another conversation can be chosen while an answer arrives, and the answer goes on', async () => {
    await show('c_a');
    await send('a question that takes long enough to look at something else meanwhile, a few words more');
    await page.waitForSelector('.msg.assistant .msg-body:has-text("Simulated")');
    await page.click('.conv-list a:has-text("conv c_b")');
    await page.waitForFunction(() => document.querySelector('.conv-title').textContent === 'conv c_b');
    await page.waitForTimeout(600);
    must(await page.locator('.msg').count() === 0 && await page.isVisible('.composer button.primary') && await page.inputValue(field) === '', 'the other conversation, ready for a question');
    await page.click('.conv-list a:has-text("conv c_a")');
    await page.waitForSelector('.composer button.danger', { state: 'visible' });
    await page.waitForSelector('.composer button.danger', { state: 'hidden', timeout: 30000 });
    must((await messages('c_a')).length === 2 && (await messages('c_a'))[1][1] === 'complete', 'complete');
  });
  await step('a changed question that was not sent yet survives a setting and a reload', async () => {
    await page.click('.msg.user button:has-text("Edit")');
    await page.fill(change, 'a long and careful new wording');
    await page.selectOption('select[aria-label="Data classification"]', 'public');
    await page.waitForFunction(() => document.querySelector('select[aria-label="Data classification"]').value === 'public');
    await page.waitForTimeout(500);
    must(await page.inputValue(change) === 'a long and careful new wording', 'after the setting');
    await page.waitForTimeout(500);
    await page.reload();
    await page.waitForSelector(change);
    must(await page.inputValue(change) === 'a long and careful new wording', 'after the reload');
    await page.click('.msg.user button:has-text("Cancel")');
    await page.reload();
    await page.waitForSelector('.msg.user button:has-text("Edit")');
    must(await page.locator(change).count() === 0, 'given up');
  });
  await step('Stop before the first word: nothing is asked, and the text is back', async () => {
    await show('c_b');
    let go;
    const held = new Promise((done) => { go = done; });
    await page.route('**/messages', async (r) => { await held; await r.continue().catch(() => {}); }); // on its way to the server
    await send('please do not ask this after all');
    await page.click('.composer button:has-text("Stop")');
    await page.waitForFunction((f) => document.querySelector(f).value === 'please do not ask this after all', field);
    go();
    await page.unroute('**/messages');
    await page.waitForTimeout(1200);
    must((await messages('c_b')).length === 0, JSON.stringify(await messages('c_b')));
    await page.fill(field, '');
  });
  await step('a message that never reached the server is still there after a reload', async () => {
    await page.route('**/api/**', (r) => r.abort());
    await page.fill(field, 'typed for ten minutes');
    await page.keyboard.press('Enter');
    await page.waitForTimeout(800);
    await page.unroute('**/api/**');
    await page.reload();
    await page.waitForSelector(field);
    must(await page.inputValue(field) === 'typed for ten minutes', await page.inputValue(field));
    await page.fill(field, 'short');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.msg.assistant .msg-body:has-text("Simulated")');
    await page.reload();
    await page.waitForSelector('.msg.user');
    must(await page.inputValue(field) === '', 'what was stored is not typed a second time');
    await page.waitForSelector('.composer button.danger', { state: 'hidden', timeout: 30000 });
  });

  const open = async (name) => { await page.click(`.tree .node:has-text("${name}")`); await page.waitForSelector(`.file-tab.active:has-text("${name}")`); };
  const stored = async (path) => (await api('get', `/api/projects/${PROJECT}/files/content?path=${encodeURIComponent(path)}`)).content;
  await page.goto(BASE + '/#/code');
  await page.waitForSelector('.tree .node');
  await step('"New file" with the name of an existing file does not empty it', async () => {
    await page.click('button[title="New file"]');
    await page.fill('.modal input', 'mine.py');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.toast.error:has-text("exists already")');
    must(await stored('mine.py') === "hours = 'of work'\n", 'unchanged');
  });
  await step('an upload asks before it replaces a file', async () => {
    const upload = () => page.setInputFiles('.explorer input[type=file][multiple], input[type=file][multiple]', { name: 'mine.py', mimeType: 'text/plain', buffer: Buffer.from('other\n') });
    await upload();
    await page.waitForSelector('.modal:has-text("cannot be brought back")');
    await page.keyboard.press('Escape');
    await page.waitForSelector('.modal', { state: 'detached' });
    must(await stored('mine.py') === "hours = 'of work'\n", 'unchanged');
    await upload();
    await page.click('.modal button.danger:has-text("Replace")');
    await page.waitForSelector('.modal', { state: 'detached' });
    await page.waitForFunction(async (p) => (await (await fetch(`/api/projects/${p}/files/content?path=mine.py`)).json()).content === 'other\n', PROJECT);
  });
  await step('Windows line ends stay, and undoing leads back to the saved text', async () => {
    await open('dos.bat');
    must((await page.textContent('.editor-bar')).includes('Windows line ends'), 'it is said');
    await page.evaluate(() => { const t = document.querySelector('textarea.editor'); t.focus(); t.setSelectionRange(0, 0); });
    await page.keyboard.type('REM ');
    const typed = await page.inputValue(ed);
    for (let i = 0; i < 4; i++) await page.keyboard.press('Control+z');
    must(await page.textContent('.editor-bar .dirty') === '', 'nothing is unsaved');
    for (let i = 0; i < 4; i++) await page.keyboard.press('Control+y');
    must(await page.inputValue(ed) === typed, 'and forth again');
    await page.keyboard.press('Control+s');
    await page.waitForSelector('.toast.ok:has-text("Saved")');
    must(await stored('dos.bat') === 'REM @echo off\r\nset A=1\r\nset B=2\r\n', JSON.stringify(await stored('dos.bat')));
    const diff = (await api('get', `/api/projects/${PROJECT}/git/diff?path=dos.bat`)).diff;
    must(diff.split('\n').filter((l) => /^\+[^+]/.test(l)).length === 1, 'one line has changed: ' + diff);
  });
  await step('saving twice quickly is no conflict with oneself', async () => {
    await open('sub.py');
    await page.route('**/files/content', async (r) => { if (r.request().method() !== 'PUT') return r.continue(); const a = await r.fetch(); await new Promise((z) => setTimeout(z, 400)); await r.fulfill({ response: a }); });
    await page.click(ed);
    await page.keyboard.type('one ');
    await page.keyboard.press('Control+s');
    await page.waitForTimeout(100);
    await page.keyboard.type('two ');
    await page.keyboard.press('Control+s');
    await page.waitForTimeout(1300);
    await page.unroute('**/files/content');
    must(await page.locator('.modal').count() === 0, 'no question');
    must((await stored('sub.py')).includes('one two '), await stored('sub.py'));
  });
  await step('deleting a file says what of it was not saved', async () => {
    await open('open.py');
    await page.click(ed);
    await page.keyboard.type('UNSAVED ');
    await page.focus('.tree .node:has-text("open.py")');
    await page.keyboard.press('Delete');
    await page.waitForSelector('.modal:has-text("What you typed in open.py was not saved and cannot be brought back")');
    await page.keyboard.press('Escape');
    await page.waitForSelector('.modal', { state: 'detached' });
  });
  await step('a commit takes the files that were shown and ticked, no others', async () => {
    await page.click('.side-panel .tabs button:has-text("Git")');
    await page.waitForSelector('textarea[placeholder="Commit message"]');
    await api('put', `/api/projects/${PROJECT}/files/content`, { path: 'private notes.txt', content: 'x\n' }); // appears after the list was drawn
    await page.fill('textarea[placeholder="Commit message"]', 'only what is ticked');
    await page.click('.side-panel button.primary:has-text("Commit")');
    await page.waitForSelector('.toast.ok:has-text("Committed")');
    const left = (await api('get', `/api/projects/${PROJECT}/git/status`)).files.map((f) => f.path);
    must(JSON.stringify(left) === '["private notes.txt"]', JSON.stringify(left));
  });
});
