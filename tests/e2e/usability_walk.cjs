// What the internal review of the interface found: low windows, the keyboard, contrast, failures that looked like "there is nothing", lost forms.
// Env as in ui_walk.cjs, and PROJECT; the conversation c_a is answered slowly, c_long is long.
const { walk } = require('./walk.cjs');
const { PROJECT } = process.env;
walk([/No connection to AIRAG/, /Failed to load resource/, /net::ERR/], async ({ page, must, step, shot, api, BASE }) => {
  const at = () => page.evaluate(() => { const e = document.activeElement; return e === document.body ? 'BODY' : `${e.localName} ${e.dataset.key || e.getAttribute('aria-label') || (e.textContent || '').trim().slice(0, 40)}`; });
  const box = (sel) => page.evaluate((s) => { const b = document.querySelector(s).getBoundingClientRect(); return { top: b.top, bottom: b.bottom, height: b.height }; }, sel);
  const focused = (want) => page.waitForFunction((w) => { const e = document.activeElement; return `${e.localName} ${e.dataset.key || e.getAttribute('aria-label') || (e.textContent || '').trim()}`.includes(w); }, want).catch(async () => { throw new Error(`the focus is at "${await at()}", not at "${want}"`); });
  const go = async (hash, sel) => { await page.goto(`${BASE}/#/${hash}`); await page.waitForSelector(sel); };
  const offline = async (f) => { await page.route('**/api/**', (r) => r.abort()); try { await f(); } finally { await page.unroute('**/api/**'); } };

  await page.setViewportSize({ width: 1440, height: 900 });
  await step('at 200 % and on a phone held sideways, a conversation can be read and answered', async () => {
    await go('chat/c_long', '.msg.assistant');
    for (const [width, height] of [[720, 450], [683, 384], [844, 390], [390, 844]]) {
      await page.setViewportSize({ width, height });
      await page.waitForTimeout(150);
      const c = await box('.composer'), last = await box('.msg:last-of-type');
      must(c.bottom <= height + 1, `the field ends at ${c.bottom} of ${height}`);
      await page.evaluate(() => { const l = document.querySelector('.layout'); l.scrollTop = 0; });
      const free = await page.evaluate(() => { const comp = document.querySelector('.composer').getBoundingClientRect().top, bar = document.querySelector('#topbar').getBoundingClientRect().bottom; return comp - bar; });
      must(free > height * 0.45, `${free} px of ${height} are left for the messages at ${width}x${height}`);
      must(last.height > 10 && await page.evaluate(() => { const l = document.querySelector('.layout'); l.scrollTop = l.scrollHeight; return l.scrollTop > 0; }), 'the page moves');
      await shot(`low-chat-${width}x${height}`);
    }
    await go('code', '.tree .node');
    for (const [width, height] of [[720, 450], [683, 384], [844, 390]]) {
      await page.setViewportSize({ width, height });
      await page.waitForTimeout(150);
      const t = await box('.tree');
      must(t.height > 40, `the list of files is ${t.height} px high at ${width}x${height}`);
      await shot(`low-code-${width}x${height}`);
    }
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await step('every page has a title, a heading, and names for its fields; a link leads into the page', async () => {
    for (const [name, title] of [['documents', 'Documents'], ['code', 'Code'], ['agent', 'Agent'], ['reviews', 'Reviews'], ['tasks', 'Tasks'], ['admin', 'Administration'], ['chat', 'Chat']]) {
      await page.focus(`#nav a[data-route=${name}]`);
      await page.keyboard.press('Enter');
      await page.waitForFunction((t) => document.title.startsWith(t) && document.querySelector('#view h1'), title);
      await page.waitForFunction(() => document.querySelector('#view').contains(document.activeElement));
      await page.waitForTimeout(150);
      const nameless = await page.evaluate(() => [...document.querySelectorAll('#view select, #view input:not([type=file]):not([type=hidden]), #view textarea')].filter((e) => e.getClientRects().length && !e.labels.length && !e.getAttribute('aria-label')).map((e) => e.outerHTML.slice(0, 100)));
      must(!nameless.length, `${name}: ${nameless.join(' | ')}`);
      must(await page.evaluate(() => document.querySelectorAll('#view h1').length) === 1, `${name}: one heading`);
    }
    must(await page.evaluate(() => !document.querySelector('main').hasAttribute('aria-live')), 'the whole page is not read out');
  });

  await step('without a connection a page says so, and is there again by itself', async () => {
    for (const [name, never] of [['documents', 'No project yet'], ['code', 'Create a project'], ['agent', 'No run'], ['start', 'Take a project']]) {
      await go('tasks', 'h1:has-text("Tasks")');
      await offline(async () => {
        await page.evaluate((n) => { location.hash = `#/${n}`; }, name);
        await page.waitForSelector('.failed:has-text("could not be loaded"):has-text("No connection to AIRAG")');
        must(!(await page.textContent('#view')).includes(never), `${name} says "${never}"`);
      });
      if (name === 'documents') await page.click('.failed button:has-text("Try again")');
      await page.waitForSelector('.failed', { state: 'detached', timeout: 9000 });
    }
  });

  await step('a question before something is lost: Enter that is still held down does not answer it', async () => {
    await go('chat/c_b', '.composer textarea');
    await page.focus('.chat-header .menu-button');
    await page.keyboard.press('Enter');
    await page.keyboard.press('ArrowUp');
    await focused('Delete conversation');
    await page.keyboard.down('Enter');
    for (let i = 0; i < 6; i++) { await page.waitForTimeout(40); await page.keyboard.down('Enter'); } // what a held key does
    await page.keyboard.up('Enter');
    must(await page.locator('.modal').count() === 1 && await at() === 'button Go back', `${await page.locator('.modal').count()} ${await at()}`);
    await page.keyboard.press('Enter');
    await page.waitForSelector('.modal', { state: 'detached' });
    must((await api('get', '/api/conversations/c_b')).id === 'c_b', 'it is still there');
    await focused('More about this conversation');
  });

  await step('an answer that arrives leaves the reader where they are, and is said once', async () => {
    await go('chat/c_a', '.msg.assistant');
    await page.evaluate(() => { window.said = []; new MutationObserver(() => { const t = document.querySelector('#said').textContent; if (t) window.said.push(t); }).observe(document.querySelector('#said'), { childList: true }); });
    await page.fill('.composer textarea', 'one more question, long enough for a while of writing');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.msg.assistant:last-child .msg-body:has-text("Simulated")');
    await page.evaluate(() => { document.querySelector('.messages').scrollTop = 0; });
    await page.waitForTimeout(700);
    must(await page.evaluate(() => document.querySelector('.messages').scrollTop) === 0, 'the page was moved while somebody read');
    await page.focus('.composer button.danger');
    await page.waitForSelector('.composer button.danger', { state: 'hidden', timeout: 30000 });
    await page.waitForTimeout(500);
    must(await page.evaluate(() => document.querySelector('.messages').scrollTop) === 0, 'moved at the end');
    await focused('Message');
    const said = await page.evaluate(() => window.said);
    must(said.length === 1 && said[0].startsWith('Answer: Simulated'), JSON.stringify(said).slice(0, 300));
    must(await page.getAttribute('.messages', 'aria-live') === 'off', 'the pieces are not read out');
  });

  await step('the list of files and the tabs work with the arrow keys and keep the focus', async () => {
    await go('code', '.tree .node');
    await page.focus('.tree .node[tabindex="0"]');
    await page.keyboard.press('Home');
    await focused('src');
    must(await page.evaluate(() => document.activeElement.getAttribute('aria-expanded')) === 'false', 'closed');
    await page.keyboard.press('ArrowRight');
    await page.waitForSelector('.node[data-key="src/app.py"]');
    await focused('src');
    must(await page.evaluate(() => document.activeElement.getAttribute('aria-expanded')) === 'true', 'open');
    await page.keyboard.press('ArrowRight');
    await focused('src/lib');
    await page.keyboard.press('ArrowDown');
    await focused('src/app.py');
    await page.keyboard.press('Enter');
    await page.waitForSelector('textarea.editor');
    await page.waitForSelector('.node[data-key="src/app.py"][aria-selected="true"]');
    must(await page.locator('.tree .node[tabindex="0"]').count() === 1, 'one stop for the Tab key');
    await page.focus('.node[data-key="src/app.py"]');
    await page.keyboard.press('ArrowLeft');
    await focused('src');
    await page.focus('.side-panel [role=tab][aria-selected=true]');
    await page.keyboard.press('Home');
    await focused('Agent');
    await page.keyboard.press('ArrowRight');
    await focused('Assistant');
    await page.waitForSelector('.side-panel [role=tab][aria-selected=true]:has-text("Assistant")');
    await page.focus('textarea.editor');
    must(await page.evaluate(() => getComputedStyle(document.querySelector('.editor-grid')).outlineStyle) === 'solid', 'the editor shows that it has the focus');
  });

  await step('parts that are drawn again keep the focus', async () => {
    await go('tasks', '.stat');
    await page.focus('.stat:has-text("Finished")');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.stat.active:has-text("Finished")');
    await focused('Finished');
    await go('reviews/new', 'form');
    await page.locator('button:has-text("Remove")').first().focus();
    const n = await page.locator('button:has-text("Remove")').count();
    await page.keyboard.press('Enter');
    await page.waitForFunction((k) => [...document.querySelectorAll('button')].filter((b) => b.textContent === 'Remove').length === k - 1, n);
    await page.waitForFunction(() => document.activeElement !== document.body);
  });

  await step('a form that was begun is there again, and what is wrong stands in it', async () => {
    await go('reviews/new', 'form');
    await page.fill('form textarea[placeholder^="Code or text"]', '');
    await page.click('button:has-text("Check and start")');
    await page.waitForSelector('.complaint:has-text("Say what is to be reviewed")');
    must(await page.evaluate(() => document.activeElement.getAttribute('aria-invalid')) === 'true', 'the field is marked and has the focus');
    await page.fill('form textarea[placeholder^="Code or text"]', 'def f(): return 1');
    await page.fill('form textarea[placeholder^="What to look at"]', 'input validation');
    await page.click('#nav a:has-text("Documents")');
    await page.waitForSelector('.drop-zone');
    await go('reviews/new', 'form');
    must(await page.inputValue('form textarea[placeholder^="Code or text"]') === 'def f(): return 1' && await page.inputValue('form textarea[placeholder^="What to look at"]') === 'input validation', 'the text is back');
    await go('agent/new', 'form');
    await page.click('form button[type=submit]');
    await page.waitForSelector('label:has(select[aria-invalid=true]) + .complaint:has-text("Choose a project")');
    await page.selectOption('form label:has-text("Project") select', PROJECT);
    await page.click('form button[type=submit]');
    await page.waitForSelector('.complaint:has-text("Say what should be done")');
    must(await page.evaluate(() => document.activeElement.getAttribute('aria-invalid')) === 'true', 'the field is marked');
  });

  await step('files that nobody has read yet are no "No documents"', async () => {
    await go('documents', '.drop-zone');
    await page.waitForSelector('text=No document has been read yet');
    must((await page.textContent('#view')).includes('press “Update index”'), 'what to do');
  });

  await step('over plain http a text can still be copied', async () => {
    await go('chat/c_long', '.msg.assistant');
    await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true }));
    await page.locator('.msg.assistant button:has-text("Copy")').last().click();
    await page.waitForSelector('.modal textarea[aria-label="Text to copy"]');
    await page.waitForFunction(() => { const t = document.querySelector('.modal textarea'); return t.selectionEnd === t.value.length && t.value.length > 5; });
    await page.keyboard.press('Escape');
  });

  await step('a message of thousands of quotation signs can be shown', async () => {
    const t = Date.now();
    await go('chat/c_quotes', '.msg.user');
    must(Date.now() - t < 5000 && await page.isVisible('.composer textarea'), `${Date.now() - t} ms`);
  });

  await step('texts and fields stand out enough in both themes', async () => {
    await go('chat/c_long', '.composer textarea');
    for (const theme of ['light', 'dark']) {
      const low = await page.evaluate((t) => {
        document.documentElement.dataset.theme = t;
        const css = getComputedStyle(document.documentElement), v = (n) => css.getPropertyValue(n).trim();
        const lum = (h) => { const c = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((x) => (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4)); return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
        const ratio = (a, b) => { const [x, y] = [lum(v(a)), lum(v(b))].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
        return [['--error-text', '--error', 4.5], ['--accent-text', '--accent', 4.5], ['--muted', '--panel', 4.5], ['--muted', '--bg', 4.5], ['--muted', '--panel-2', 4.5], ['--text', '--bg', 7], ['--warn-text', '--panel', 4.5], ['--error', '--panel', 4.5], ['--ok', '--panel', 4.5],
          ...['--tok-kw', '--tok-str', '--tok-com', '--tok-num', '--tok-fn'].flatMap((k) => [[k, '--code-bg', 4.5], [k, '--add', 4.5], [k, '--del', 4.5]]), ['--field', '--panel', 3], ['--field', '--bg', 3], ['--field', '--panel-2', 3]]
          .map(([a, b, min]) => [a, b, Math.round(ratio(a, b) * 100) / 100, min]).filter(([, , r, min]) => r < min);
      }, theme);
      must(!low.length, `${theme}: ${JSON.stringify(low)}`);
    }
    await page.evaluate(() => { delete document.documentElement.dataset.theme; });
  });
});
