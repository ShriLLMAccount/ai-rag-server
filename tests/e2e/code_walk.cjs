// Browser walk through the workspace: find and replace, undo, lines, unsaved text, differences, deleting and bringing back, a part of a
// proposal, commits, questions about lines, sizes, read only. Env as in ui_walk.cjs.
const { chromium } = require('playwright');
const { BASE, OUT = '.', AIRAG_E2E_USER: USER, AIRAG_E2E_PASSWORD: PASSWORD, PROJECT } = process.env;
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /Failed to load resource: .*(401|404|409)/, /HTTP 404 GET .*\/git\/(status|log)/, /HTTP 409 PUT .*\/files\/content$/, /ApiError/];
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
  const ed = 'textarea.editor';
  const value = () => page.inputValue(ed);
  const open = async (name) => { await page.click(`.tree .node:has-text("${name}")`); await page.waitForSelector(`.file-tab.active:has-text("${name}")`); };
  const tab = (name) => page.click(`.side-panel .tabs button:has-text("${name}")`);
  const saved = async (path) => (await page.evaluate(async ([p, f]) => (await (await fetch(`/api/projects/${p}/files/content?path=${f}`)).json()).content, [PROJECT, path]));
  const more = async (label) => { await page.click('.editor-bar .menu-button'); await page.click(`.menu button:has-text("${label}")`); };
  const caret = (a, b = a) => page.evaluate(([x, y]) => { const t = document.querySelector('textarea.editor'); t.focus(); t.setSelectionRange(x, y); }, [a, b]);

  await page.goto(BASE + '/');
  await page.fill('input[name=username]', USER);
  await page.fill('input[name=password]', PASSWORD);
  await page.click('button[type=submit]');
  await page.waitForSelector('#topbar:not([hidden])');
  await page.goto(BASE + '/#/code');
  await page.waitForSelector('.tree .node');

  await step('typing, indenting and commenting can be undone step by step', async () => {
    await open('prices.py');
    const before = await value();
    await caret(before.length);
    await page.keyboard.type('def tax(x):');
    await page.keyboard.press('Enter');
    await page.keyboard.type('return x');
    must((await value()).endsWith('def tax(x):\n    return x'), 'the next line is indented');
    await page.keyboard.press('Control+/');
    must((await value()).endsWith('    # return x'), 'commented');
    await page.keyboard.press('Control+/');
    await caret(0, 20);
    await page.keyboard.press('Tab');
    must((await value()).startsWith('    '), 'indented');
    await page.keyboard.press('Shift+Tab');
    for (let i = 0; i < 12 && (await value()) !== before; i++) await page.keyboard.press('Control+z');
    must((await value()) === before, 'back to the beginning');
    must(await page.locator('.editor-bar .dirty').textContent() === '', 'not changed any more');
    for (let i = 0; i < 12; i++) await page.keyboard.press('Control+y');
    must((await value()).endsWith('    return x'), 'and forth again');
  });
  await step('find and replace, with case and patterns', async () => {
    await page.click(ed);
    await page.keyboard.press('Control+f');
    await page.keyboard.type('PRICE');
    await page.waitForSelector('.find-bar :text("1 of ")');
    await page.check('.find-bar label:has-text("Same case") input');
    await page.waitForSelector('.find-bar :text("nothing found")');
    await page.uncheck('.find-bar label:has-text("Same case") input');
    await page.check('.find-bar label:has-text("Pattern") input');
    await page.fill('.find-bar [aria-label="Find in this file"]', 'def (\\w+)');
    await page.fill('.find-bar [aria-label="Replace with"]', 'def new_$1');
    const was = await value();
    await page.click('.find-bar button:has-text("Replace all")');
    must((await value()).includes('def new_discounted(') && (await value()).includes('def new_tax('), await value());
    await page.keyboard.press('Escape');
    must(await page.locator('.find-bar').isHidden(), 'closed');
    await page.keyboard.press('Control+z');
    must((await value()) === was, 'one step brings all of them back');
    await page.keyboard.press('Control+g');
    await page.fill('.modal input', '2');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.editor-bar :text("Line 2,")');
  });
  await step('text that was not saved survives a reload and is compared with the file', async () => {
    await page.waitForTimeout(700);
    await page.reload();
    await page.waitForSelector('.file-tab.active:has-text("prices.py")');
    must((await value()).endsWith('    return x'), 'still there');
    await more('Compare with the saved file');
    await page.waitForSelector('.diff .d-add:has-text("def tax(x):")');
    await page.click('.diff-tab button:has-text("side by side")');
    must(await page.locator('.diff.sides td.d-add').count() === 2, 'side by side');
    await page.screenshot({ path: `${OUT}/code-sides.png` });
    await page.click('.diff-tab button:has-text("below each other")');
    await page.click('.file-tab:has-text("prices.py") >> nth=0');
  });
  await step('a file that changed meanwhile is not overwritten without being shown', async () => {
    await page.evaluate(async (p) => { const { put } = await import('/static/js/api.js'); await put(`/api/projects/${p}/files/content`, { path: 'prices.py', content: '# from elsewhere\n' }); }, PROJECT);
    must((await saved('prices.py')) === '# from elsewhere\n', 'changed elsewhere');
    await page.click(ed);
    await page.keyboard.press('Control+s');
    await page.waitForSelector('.modal .d-del:has-text("# from elsewhere")');
    await page.click('.modal button:has-text("Save mine over it")');
    await page.waitForFunction(() => !document.querySelector('.editor-bar .dirty').textContent);
    must((await saved('prices.py')).endsWith('    return x'), 'mine');
  });
  await step('commits: some files, what a commit changed, the commits of a file', async () => {
    await tab('Git');
    await page.click('button:has-text("Initialize repository")');
    await page.waitForSelector('.side-panel h4:has-text("Commit the ticked files")');
    await page.uncheck('.side-panel input[aria-label^="Commit notes.md"]');
    await page.fill('.side-panel textarea', 'only the code');
    await page.click('.side-panel button:text-is("Commit")');
    await page.waitForSelector('.commits button:has-text("only the code")');
    await page.waitForSelector('.branch button:has-text("1 changed")');
    await page.click('.commits button:has-text("only the code")');
    await page.waitForSelector('.diff-tab .d-add:has-text("def tax(x):")');
    must(!(await page.locator('.diff-tab').textContent()).includes('Notes'), 'the other file is not in it');
    await page.click('.file-tab:has-text("prices.py") >> nth=0');
    await more('Commits of this file');
    await page.click('.modal .commits button');
    await page.waitForSelector('.diff-tab .d-add');
    await page.waitForSelector('.modal', { state: 'detached' });
  });
  await step('a deleted file comes back', async () => {
    await page.click('.tree .node:has-text("notes.md")', { button: 'right' });
    await page.click('.modal button:has-text("Delete")');
    await page.click('.modal button.danger');
    await page.waitForSelector('.tree .node:has-text("notes.md")', { state: 'detached' });
    await tab('Patches');
    await page.click('.side-panel a:has-text("Deleted notes.md")');
    await page.click('.patch-detail button:has-text("Revert")');
    await page.click('.modal button.primary');
    await page.waitForSelector('.tree .node:has-text("notes.md")');
  });
  await step('a part of a proposal is taken', async () => {
    await page.click('.side-panel a:has-text("Two changes")');
    await page.uncheck('.patch-detail input[aria-label="Take notes.md"]');
    await page.click('.patch-detail button:has-text("Approve & apply 1 of 2")');
    await page.click('.modal button.primary');
    await page.waitForSelector('.side-panel li:has-text("Rest of: Two changes") :text("proposed")');
    must((await saved('extra.py')) === 'EXTRA = 1\n' && (await saved('notes.md')).startsWith('# Notes'), 'only one');
  });
  await step('a question about the selected lines', async () => {
    await open('prices.py');
    await page.click(ed);
    await page.keyboard.press('Control+g');
    await page.fill('.modal input', '2');
    await page.keyboard.press('Enter');
    await page.click('.editor-bar button:has-text("Ask")');
    await page.waitForSelector('.assistant-pane .chip.file:has-text("prices.py:2-2")');
    await page.fill('.assistant-pane .composer textarea', 'What does this line do?');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.assistant-pane .basis:has-text("1 passage from source code")', { timeout: 15000 });
    must(await page.locator('.assistant-pane .composer .chip.file').count() === 1, 'stays for the next question');
    await page.click('.assistant-pane .msg.user .chip.file button');
    await page.waitForSelector('.editor-bar :text("Line 2,")');
    await page.screenshot({ path: `${OUT}/code-wide.png` });
  });
  await step('the parts can be made wider with mouse and keyboard, and stay so', async () => {
    const width = () => page.locator('.explorer').evaluate((e) => e.getBoundingClientRect().width);
    const was = await width();
    await page.focus('[aria-label="Width of the file list"]');
    await page.keyboard.press('ArrowRight');
    must(Math.abs(await width() - was - 20) < 2, `${was} ${await width()}`);
    const box = await page.locator('[aria-label="Width of the file list"]').boundingBox();
    await page.mouse.move(box.x + 2, box.y + 200);
    await page.mouse.down();
    await page.mouse.move(box.x + 62, box.y + 200, { steps: 4 });
    await page.mouse.up();
    must(Math.abs(await width() - was - 80) < 4, `${was} ${await width()}`);
    await page.reload();
    await page.waitForSelector('.explorer.sized');
    must(Math.abs(await width() - was - 80) < 4, 'after a reload');
  });
  await step('a project that is read only cannot be changed', async () => {
    await open('prices.py');
    await page.check('.toolbar label:has-text("Read only") input');
    await page.waitForSelector('.editor-wrap .info-box:has-text("read only")');
    must(await page.locator(ed).evaluate((t) => t.readOnly) && await page.locator('.editor-bar button:has-text("Save")').isDisabled(), 'locked');
    await page.uncheck('.toolbar label:has-text("Read only") input');
    await page.waitForFunction(() => !document.querySelector('textarea.editor').readOnly);
  });
  await step('smaller screens', async () => {
    for (const [w, h] of [[1024, 768], [390, 844]]) {
      await page.setViewportSize({ width: w, height: h });
      await page.waitForTimeout(250);
      must(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `sideways at ${w}`);
      await page.screenshot({ path: `${OUT}/code-${w}.png` });
    }
  });
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
