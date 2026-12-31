// What the engineering review found in the interface of a coding run: lost input, choices that had no effect, text that hid itself.
// Env as for agent_walk.cjs. Two scripted models: "coder" is down, "other" answers. The tests of the project take a few seconds.
const { chromium } = require('playwright');
const { BASE, OUT, AIRAG_E2E_USER: USER, AIRAG_E2E_PASSWORD: PASSWORD } = process.env;
// 409: the project was changed meanwhile, which this walk does on purpose.
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /HTTP 409 POST .*\/decision$/, /ApiError: you changed these files/, /Failed to load resource: .* (401|409)/];
const SECRET = 'ghp_' + 'aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5'; // synthetic, has the shape of a real one
(async () => {
  let failures = 0;
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] }); // no outside service
  const page = await browser.newPage({ viewport: { width: 1400, height: 950 } });
  page.setDefaultTimeout(12000);
  const problems = [];
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) problems.push(`console.${m.type()}: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  const step = async (name, fn) => {
    if (failures) return; // each step needs the one before it
    try {
      await fn();
      const stray = (await page.innerText('body')).match(/.*(\bnull\b|undefined|\[object|NaN).*/);
      if (stray) throw new Error('the page shows: ' + stray[0]);
      console.log('OK  ', name);
    } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n').slice(0, 3).join(' '));
      await page.screenshot({ path: `${OUT}/fail-${name.replace(/\W+/g, '_')}.png` }).catch(() => {});
    }
  };
  const until = (text, timeout = 30000) => page.waitForSelector(`.decision h3:has-text("${text}")`, { timeout });
  const is = (what, have, want) => { if (have !== want) throw new Error(`${what}: ${have} instead of ${want}`); };
  const COMMAND = 'input[aria-label="Test command"], input[aria-label="Command"]';
  await page.goto(BASE + '/');
  await step('sign in', async () => {
    await page.fill('input[name=username]', USER);
    await page.fill('input[name=password]', PASSWORD);
    await page.click('button[type=submit]');
    await page.waitForSelector('#topbar:not([hidden])');
  });
  await step('a form that was left keeps what was typed (C-10)', async () => {
    await page.click('#nav a[data-route=agent]');
    await page.click('.tab-link:has-text("New run")');
    const task = 'label:has-text("Task") >> textarea >> nth=0';
    await page.fill(task, `The discount is wrong. The service uses ${SECRET}.`);
    await page.click('.tab-link:has-text("Runs")');
    await page.waitForSelector('text=Start the first run');
    await page.click('.tab-link:has-text("New run")');
    if (!(await page.inputValue(task)).startsWith('The discount is wrong')) throw new Error('the task is gone');
    await page.selectOption('select[aria-label="Project"]', { label: 'calc' });
    await page.selectOption('select[aria-label="Provider"] >> nth=0', 'coder');
    await page.click('summary:has-text("Limits and format")');
    await page.selectOption('select[aria-label="Ask a model for a plan"]', 'always');
    await page.selectOption('select[aria-label="Write tests from the task before the change"]', 'never');
    await page.fill('label:has-text("Test command") >> input', 'python -m pytest -q');
    await page.uncheck('label:has-text("Add a step that writes tests") input');
    await page.click('button:has-text("Start")');
  });
  await step('"Continue" uses the model that was chosen (C-9)', async () => {
    await until('The run stopped');
    await page.selectOption('.decision select[aria-label="Provider"] >> nth=0', 'other');
    await page.click('.decision button:has-text("Continue")');
    await until('Is this the right plan?');
  });
  await step('the plan says that something was hidden, and a command is only replaced by a click', async () => {
    await page.waitForSelector('.decision .info-box:has-text("looks like a password or key")');
    is('command', await page.inputValue(COMMAND), 'python -m pytest -q');
    await page.click('.decision button:has-text("Use this command")');
    if (!(await page.inputValue(COMMAND)).startsWith('python -m pytest -v')) throw new Error('the longer command was not used');
    await page.click('button:has-text("Approve plan")');
    await until('Accept this change?');
  });
  await step('a character that hides text is shown (A-9)', async () => {
    await page.waitForSelector('.d-add .d-ctl');
  });
  await step('an edited file is not lost by a click beside the dialog (C-10)', async () => {
    await page.click('.decision button:has-text("Edit")');
    const box = await page.waitForSelector('.modal textarea');
    const text = (await box.inputValue()).replace(/[\u202a-\u202e]/g, '');
    await box.fill(text);
    await page.mouse.click(5, 5);
    await page.waitForSelector('.modal >> text=Discard your text?');
    await page.click('.modal >> nth=1 >> button:has-text("Go back")');
    is('text', await page.inputValue('.modal textarea'), text);
    await page.click('.modal button:has-text("Use my version")');
    await page.waitForSelector('.badge:has-text("your version")');
  });
  await step('running tests can be stopped (C-12)', async () => {
    await page.click('button:has-text("Accept and run this command")');
    // Not before the tests run: a run that is asked to pause between two steps pauses there, and there is nothing to stop.
    await page.waitForSelector('.run-head .badge:has-text("Running tests")');
    await page.click('.run-head button:has-text("Pause")'); // after the tests; the button then offers to stop them
    await page.click('button:has-text("Stop the tests now"):not([disabled])');
    await until('Paused');
    await page.click('.decision button:has-text("Continue")');
    await until('Run this command?');
    await page.click('.decision button:has-text("Run it")');
    await until('Apply the result');
    await page.waitForSelector('.info-box:has-text("Exactly this content was tested, tests passed")');
  });
  await step('changes of the user are found at "Apply" and can be taken over (C-3, B-3)', async () => {
    await page.evaluate(async () => {
      const { get, put } = await import('/static/js/api.js');
      const id = (await get('/api/projects')).find((x) => x.name === 'calc').id;
      const url = `/api/projects/${id}/files/content`;
      const text = (await get(`${url}?path=calc%2Fprices.py`)).content;
      await put(url, { path: 'calc/prices.py', content: text.replace('Prices with discount.', 'My own words.') });
    });
    await page.click('button:has-text("Apply to the project")');
    await page.click('button:has-text("Take my changes over into this run")');
    await until('Run this command?');
    await page.click('.decision button:has-text("Run it")');
    await until('Apply the result');
    await page.waitForSelector('.info-box:has-text("Exactly this content was tested, tests passed")');
    await page.click('button:has-text("Apply to the project")');
    await until('Applied to the project');
  });
  await step('tabs show their own content on a slow connection (C-13)', async () => {
    await page.route('**/events?*', async (r) => { await new Promise((ok) => setTimeout(ok, 700)); await r.continue(); });
    await page.click('.tabs button:has-text("History")');
    await page.click('.tabs button:has-text("Task")');
    await page.waitForSelector('.tab-page >> text=The discount is wrong');
    await page.waitForTimeout(1100);
    if (await page.$('.tab-page .timeline')) throw new Error('the history appeared in another tab');
    if ((await page.innerText('body')).includes(SECRET.slice(0, 20)) && !(await page.innerText('.tab-page')).includes(SECRET)) throw new Error('the token is shown outside of the task');
  });
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
