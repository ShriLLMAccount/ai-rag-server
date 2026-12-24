// From the points of a task to evidence for each: list, correction, tests before the change, a forgotten point, a wrong claim, the result.
// Env: BASE, AIRAG_E2E_USER, AIRAG_E2E_PASSWORD, OUT (screenshots). The model answers from a script; the tests of the project really run.
const { chromium } = require('playwright');
const { BASE, OUT, AIRAG_E2E_USER: USER, AIRAG_E2E_PASSWORD: PASSWORD } = process.env;
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /Failed to load resource: .* 401/];
const TASK = 'Correct `discounted` as agreed.\n\n- `discounted(200, 10)` returns `180`.\n- A percentage above 100 raises `ValueError`.\n- Do not change `total`.\n- Prices look <img src=x onerror=alert(1)> friendly.\n';
(async () => {
  let failures = 0;
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 }, deviceScaleFactor: Number(process.env.SCALE || 1) });
  page.setDefaultTimeout(8000);
  const problems = [];
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) problems.push(`console.${m.type()}: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  page.on('dialog', async (d) => { problems.push('dialog'); await d.dismiss(); });
  const shot = (name) => page.screenshot({ path: `${OUT}/${name}.png`, fullPage: false });
  const step = async (name, fn) => {
    try {
      await fn();
      const stray = (await page.innerText('body')).replaceAll('/dev/null', '').match(/.*(\bnull\b|undefined|\[object|NaN).*/);
      if (stray) throw new Error('the page shows: ' + stray[0]);
      console.log('OK  ', name);
    } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n').slice(0, 3).join(' '));
      await shot(`fail-${name.replace(/\W+/g, '_')}`).catch(() => {});
    }
  };
  const until = (text, timeout = 30000) => page.waitForSelector(`.decision h3:has-text("${text}")`, { timeout });
  const row = (key) => `#req-${key}`;
  const state = async (key) => (await page.innerText(`${row(key)} td >> nth=3`)).split('\n')[0].trim();
  const expect = async (key, text) => { const s = await state(key); if (s !== text) throw new Error(`${key} is "${s}", expected "${text}"`); };
  const green = async () => page.$$eval('.run-head .badge.ok, .requirements .badge.ok, .completion.ok', (x) => x.map((e) => e.textContent));

  await page.goto(BASE + '/');
  await step('sign in and describe a task', async () => {
    await page.fill('input[name=username]', USER);
    await page.fill('input[name=password]', PASSWORD);
    await page.click('button[type=submit]');
    await page.waitForSelector('#topbar:not([hidden])');
    await page.click('#nav a[data-route=agent]');
    await page.click('text=Start the first run');
    await page.selectOption('select[aria-label="Project"]', { label: 'calc' });
    await page.fill('label:has-text("Task") >> textarea >> nth=0', TASK);
    await page.selectOption('select[aria-label="Provider"] >> nth=0', 'coder');
    await shot('1-new-run');
    await page.click('button:has-text("Start")');
  });
  await step('the points are listed before the plan is approved', async () => {
    await until('Is this the right plan?');
    if ((await page.$$('table.requirements tbody tr')).length !== 5) throw new Error('expected 5 points');
    await page.waitForSelector('.warn-box:has-text("Not clear in the task")');
    if (await page.$('table.requirements img')) throw new Error('text was used as HTML');
    await expect('R3', 'not started');
    await page.waitForSelector('.card:has-text("Strategy") >> text=tests are written from the task');
    await shot('2-points');
  });
  await step('a point is corrected, answered and waived', async () => {
    await page.fill('textarea[aria-label="Remark"]', 'keep this text');
    await page.fill('input[aria-label="Title of step 2"]', 'My title');
    await page.click(`${row('R5')} button:has-text("Not needed")`);
    await page.fill('.modal textarea', 'A matter of taste');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector(`${row('R5')} .badge:has-text("waived by you")`);
    if ((await page.inputValue('input[aria-label="Title of step 2"]')) !== 'My title') throw new Error('the edited plan was lost');
    await page.click(`${row('R1')} button:has-text("Correct")`);
    await page.fill('.modal textarea[aria-label="Clarification"]', 'A percentage, not an amount');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector(`${row('R1')} >> text=Clarified: A percentage`);
  });
  await step('the plan is approved', async () => {
    await page.fill('input[aria-label="Test command"]', 'python -m pytest -v --tb=short --continue-on-collection-errors');
    await page.click('button:has-text("Approve plan")');
    await until('Do these tests say what you want?');
  });
  await step('tests stand next to the words they check', async () => {
    await page.waitForSelector('.tests-to-approve section:has-text("A percentage above 100") pre:has-text("pytest.raises(ValueError)")');
    await page.waitForSelector('.warn:has-text("Please work out: 270")');
    await shot('3-tests');
    if ((await green()).length) throw new Error('green before anything was shown: ' + (await green()));
    await page.click('button:has-text("Accept and run them before the change")');
  });
  await step('the change waits, and nothing is called verified', async () => {
    await until('Accept this change?');
    await expect('R3', 'a test is ready');
    await page.waitForSelector(`${row('R3')} >> text=/failed before the change/`, { state: 'attached' });
    await page.click('button:has-text("Accept and run this command")');
  });
  await step('a forgotten point is found', async () => {
    await page.waitForSelector(`${row('R3')} .badge:has-text("failed")`, { timeout: 30000 });
    await expect('R2', 'verified');
    await page.waitForSelector('.run-head .badge.error:has-text("not fulfilled")');
    await page.waitForSelector('.d-add:has-text("raise ValueError")');
    await shot('4-forgotten');
  });
  await step('the result names the evidence for each point', async () => {
    await page.click('button:has-text("Accept and run this command")');
    await until('Apply the result');
    for (const k of ['R1', 'R2', 'R3', 'R4']) await expect(k, 'verified');
    await page.waitForSelector('.decision .completion.ok:has-text("Every requirement is verified")');
    await page.click(`${row('R3')} details summary`);
    await page.waitForSelector(`${row('R3')} pre:has-text("pytest.raises")`);
    await shot('5-result');
  });
  await step('apply, dashboard and a narrow window', async () => {
    await page.click('button:has-text("Apply to the project")');
    await until('Applied to the project');
    await page.setViewportSize({ width: 420, height: 900 });
    await page.waitForSelector(row('R2'));
    const wide = await page.evaluate(() => document.querySelector('.page').scrollWidth - document.querySelector('.page').clientWidth);
    if (wide > 4) throw new Error(`the page is ${wide} px too wide for a phone`);
    await page.locator('table.requirements').scrollIntoViewIfNeeded();
    await shot('6-phone');
    await page.setViewportSize({ width: 1400, height: 1000 });
    await page.click('.tab-link:has-text("Runs")');
    await page.waitForSelector('table.runs .badge.ok:has-text("all requirements verified")');
  });
  await step('a quick run that leaves something open is not shown in green', async () => {
    await page.click('.tab-link:has-text("New run")');
    await page.selectOption('select[aria-label="Project"]', { label: 'calc' });
    await page.fill('label:has-text("Task") >> textarea >> nth=0', 'The sum in `total` should be rounded to two digits. The docstring of `total` says so.');
    await page.selectOption('label:has-text("How thorough") select', 'quick');
    await page.selectOption('select[aria-label="Provider"] >> nth=0', 'coder');
    await page.click('button:has-text("Start")');
    await until('Is this the right plan?');
    await page.waitForSelector('text=Chosen by you.');
    await page.click('button:has-text("Approve plan")');
    await until('Accept this change?');
    await page.click('button:has-text("Accept and run this command")');
    await until('Apply the result');
    if (await page.$('.completion.ok, .run-head .badge.ok')) throw new Error('green although nothing shows the points');
    await page.click(`${row('R1')} button:has-text("It is fulfilled")`);
    await page.waitForSelector(`${row('R1')} .badge.ok:has-text("confirmed by you")`);
    await shot('7-not-verified');
  });
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
