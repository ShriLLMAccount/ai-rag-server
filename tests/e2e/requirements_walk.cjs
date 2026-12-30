// From the points of a task to evidence for each: list, correction, tests before the change, a forgotten point, a wrong claim, the result.
// Also what the engineering review of RC6 found on the page (E-1 to E-15): what is typed stays, what is shown is current, green means shown.
// Env: BASE, AIRAG_E2E_USER, AIRAG_E2E_PASSWORD, OUT (screenshots). The model answers from a script; the tests of the project really run.
const { chromium } = require('playwright');
const { BASE, OUT, AIRAG_E2E_USER: USER, AIRAG_E2E_PASSWORD: PASSWORD } = process.env;
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /Failed to load resource: .* 401/,
  /HTTP 409 POST .*\/decision$/, /Failed to load resource: .* 409/, /what you saw is no longer current/, // two windows, on purpose
  /net::ERR_FAILED/, /ConnectionError: No connection to AIRAG/, /HTTP 404 POST .*\/requirements\/R\d\/test$/, /Failed to load resource: .* 404/, /has no test/]; // dialogs that fail, on purpose
const TASK = 'Correct `discounted` as agreed.\n\n- `discounted(200, 10)` returns `180`.\n- A percentage above 100 raises `ValueError`.\n- Do not change `total`.\n- Prices look <img src=x onerror=alert(1)> friendly.\n';
(async () => {
  let failures = 0;
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] }); // no outside service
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

  const box = async (p = page) => [await p.getAttribute('.decision .completion', 'class'), await p.innerText('.decision .completion')];
  const narrow = async (name) => { // every card on a small phone
    await page.setViewportSize({ width: 360, height: 800 });
    const [wide, who] = await page.evaluate(() => {
      const p = document.querySelector('.page');
      const edge = p.getBoundingClientRect().left + p.clientWidth;
      const over = [...p.querySelectorAll('*')].filter((e) => e.getBoundingClientRect().right > edge + 2 && !e.closest('pre'));
      return [p.scrollWidth - p.clientWidth, over.slice(-3).map((e) => `${e.tagName}.${e.className} ${e.textContent.slice(0, 40)}`).join(' | ')];
    });
    await shot(`phone-${name}`);
    await page.setViewportSize({ width: 1400, height: 1000 });
    if (wide > 2) throw new Error(`the ${name} card is ${wide} px too wide for a phone: ${who}`);
  };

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
    await narrow('plan');
  });
  await step('steps can be added and removed, except where that means nothing', async () => {
    if (await page.$('input[aria-label="Title of step 1"]')) throw new Error('the step for tests from the task looks as if it could be edited');
    if (!(await page.isDisabled('.plan-step >> nth=1 >> button:has-text("Remove")'))) throw new Error('the only step with a change can be removed');
    await page.click('text=+ Add a step');
    if ((await page.$$('.plan-step')).length !== 3) throw new Error('no step was added');
    await page.click('.plan-step >> nth=2 >> button:has-text("Remove")');
    if ((await page.$$('.plan-step')).length !== 2) throw new Error('the step was not removed');
  });
  await step('a dialog stays open with its text until the server took it', async () => {
    await page.click(`${row('R3')} button:has-text("Correct")`);
    await page.fill('.modal textarea[aria-label="Clarification"]', 'typed on a train');
    await page.route('**/requirements/R3', (r) => r.abort());
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.toast.error');
    await page.unroute('**/requirements/R3');
    if ((await page.inputValue('.modal textarea[aria-label="Clarification"]')) !== 'typed on a train') throw new Error('the text is lost');
    await page.fill('.modal textarea[aria-label="Clarification"]', '');
    await page.click('.modal button:has-text("Close")');
    const at = await page.evaluate(() => document.activeElement.closest('tr')?.id);
    if (at !== 'req-R3') throw new Error(`the focus is at ${at}`);
  });
  await step('a point is corrected, answered and waived', async () => {
    await page.fill('textarea[aria-label="Remark"]', 'keep this text');
    await page.fill('input[aria-label="Title of step 2"]', 'My title');
    await page.click(`${row('R5')} button:has-text("Not needed")`);
    await page.fill('.modal textarea', 'A matter of taste');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector(`${row('R5')} .badge:has-text("waived by you")`);
    const at = await page.evaluate(() => `${document.activeElement.closest('tr')?.id} ${document.activeElement.textContent}`);
    if (at !== 'req-R5 Take back') throw new Error(`the focus is at ${at}`);
    if ((await page.inputValue('input[aria-label="Title of step 2"]')) !== 'My title') throw new Error('the edited plan was lost');
    if ((await page.inputValue('textarea[aria-label="Remark"]')) !== 'keep this text') throw new Error('the remark was lost');
    await page.click(`${row('R1')} button:has-text("Correct")`);
    await page.fill('.modal textarea[aria-label="Requirement"]', 'Correct `discounted`.');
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
    await narrow('tests');
  });
  await step('a corrected test is the one that is shown, also after a point was changed', async () => {
    await page.click('summary:has-text("The complete file")');
    await page.click('.file-diff button:has-text("Edit")');
    const text = await page.inputValue('.modal textarea');
    await page.fill('.modal textarea', text.replace('discounted(300, 10) == 270', 'discounted(400, 10) == 360'));
    await page.click('.modal button:has-text("Use my version")');
    await page.waitForSelector('.tests-to-approve pre:has-text("== 360")');
    await page.click(`${row('R4')} button:has-text("Correct")`);
    await page.selectOption('.modal select[aria-label="Priority"]', 'optional');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector(`${row('R4')} >> text=optional`);
    await page.waitForSelector('.tests-to-approve pre:has-text("== 360")');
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
    await page.waitForSelector('.decision .finding .badge:has-text("the wrong exception, or none")');
    if (await page.$(`${row('R3')} button:has-text("It is fulfilled")`)) throw new Error('a failed point can be called fulfilled');
    await narrow('correction');
    await page.waitForSelector('.d-add:has-text("raise ValueError")');
    await shot('4-forgotten');
  });
  await step('the result names the evidence for each point', async () => {
    await page.click('button:has-text("Accept and run this command")');
    await until('Apply the result');
    for (const k of ['R1', 'R2', 'R3', 'R4']) await expect(k, 'verified');
    await page.waitForSelector('.decision .completion.ok:has-text("Every required point is verified")');
    if (!/Not needed, as you decided: R5/.test((await box())[1])) throw new Error('the box does not name what was left out');
    await page.click(`${row('R3')} details summary`);
    await page.waitForSelector(`${row('R3')} pre:has-text("pytest.raises")`);
    await shot('5-result');
    await narrow('result');
  });
  await step('the card follows a change of the points', async () => {
    await page.click(`${row('R2')} button:has-text("Correct")`);
    await page.fill('.modal textarea[aria-label="Clarification"]', 'Rounded down');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.decision .completion:not(.ok)');
    if (await page.$('.run-head .badge.ok')) throw new Error('green although the wording is new');
    await page.click(`${row('R2')} button:has-text("Name a test")`);
    await page.fill('.modal input >> nth=0', 'tests/test_prices.py');
    await page.fill('.modal input >> nth=1', 'test_nothing');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.toast.error:has-text("has no test")');
    await page.fill('.modal input >> nth=1', 'test_discounted');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.decision .completion.ok');
    await expect('R2', 'verified');
  });
  await step('the tests can run again before the decision', async () => {
    await page.click('.decision summary:has-text("Run the tests again")');
    await page.click('.decision button:has-text("Run the tests again")');
    await until('Run this command?');
    await page.click('button:has-text("Run it")');
    await until('Apply the result');
    await page.waitForSelector('.decision .completion.ok');
  });
  await step('nobody accepts a list that another window has changed', async () => {
    const other = await (await browser.newContext({ storageState: await page.context().storageState() })).newPage();
    await other.goto(page.url());
    await other.waitForSelector(row('R3'));
    await other.click('#req-add');
    await other.fill('.modal textarea[aria-label="Requirement"]', 'A negative percentage raises `ValueError`.');
    await other.click('.modal button:has-text("Save")');
    await other.waitForSelector(row('R6'));
    await page.click('button:has-text("Apply to the project")');
    await page.waitForSelector(row('R6'));
    if (!(await page.$('.decision h3:has-text("Apply the result")'))) throw new Error('applied without the new point');
    if (/\bok\b/.test((await box())[0])) throw new Error('green with a new point that nothing shows');
    await page.waitForSelector(`${row('R6')} >> text=No step is planned for it`);
    await page.click(`${row('R6')} button:has-text("Not needed")`);
    await page.fill('.modal textarea', 'Another time');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.decision .completion.ok');
    await other.close();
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
    await page.waitForSelector('table.runs .badge.ok:has-text("required points verified")');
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
    await page.waitForSelector('.card:has-text("Strategy") >> text=quick: examples in the task become tests');
    await page.click('button:has-text("Approve plan")');
    await until('Accept this change?');
    await page.click('button:has-text("Accept and run this command")');
    await until('Apply the result');
    if (await page.$('.completion.ok, .run-head .badge.ok')) throw new Error('green although nothing shows the points');
    await page.click(`${row('R1')} button:has-text("It is fulfilled")`);
    await page.waitForSelector(`${row('R1')} .badge.ok:has-text("confirmed by you")`);
    await shot('7-not-verified');
    for (const r of await page.$$eval('table.requirements tbody tr', (x) => x.map((e) => e.id.slice(4)))) {
      if (await page.$(`${row(r)} button:has-text("It is fulfilled")`)) await page.click(`${row(r)} button:has-text("It is fulfilled")`);
    }
    await page.waitForSelector('.decision .completion.info:has-text("confirmed by you")');
    await page.click('button:has-text("Apply to the project")');
    await until('Applied to the project');
    if (await page.$('.decision.done, .completion.ok, .run-head .badge.ok')) throw new Error('green for what only a person judged');
  });
  await step('tests that cannot work are left out only after a question', async () => {
    await page.click('.tab-link:has-text("New run")');
    await page.selectOption('select[aria-label="Project"]', { label: 'objects' });
    await page.fill('label:has-text("Task") >> textarea >> nth=0', 'Correct `discounted`.\n\n- `discounted(price, 10)` for a price of 200 cents returns 180.\n- A percentage above 100 raises `ValueError`.\n');
    await page.selectOption('label:has-text("How thorough") select', 'standard');
    await page.selectOption('select[aria-label="Provider"] >> nth=0', 'second');
    await page.click('button:has-text("Start")');
    await until('Is this the right plan?');
    await page.click('button:has-text("Approve plan")');
    await until('Do these tests say what you want?');
    await page.click('button:has-text("Accept and run them before the change")');
    await until('Leave these tests out?');
    await page.waitForSelector('.decision .warnings li:has-text("object has no attribute")');
    await page.waitForSelector('.decision >> text=R2 will not count as verified');
    if (await page.$('.decision >> text=says (not checked)')) throw new Error('a question of the application is shown as a claim of a model');
    await page.click('button:has-text("Leave them out and run the others")');
    await page.waitForSelector('text=Confirm that you have seen the warnings.');
    await page.click('.decision label:has-text("I have looked at these tests")');
    await narrow('aside');
    await shot('8-leave-out');
    await page.click('button:has-text("Leave them out and run the others")');
    await until('Accept this change?');
    await page.click('button:has-text("Accept and run this command")');
    await until('Apply the result');
    await expect('R3', 'verified');
    if ((await state('R2')) === 'verified') throw new Error('verified without its test');
    if (await page.$('.decision .completion.ok')) throw new Error('green although a test was left out');
  });
  await step('a test that the task does not confirm is a decision, with the reason next to it', async () => {
    await page.click('.tab-link:has-text("New run")');
    await page.selectOption('select[aria-label="Project"]', { label: 'doubts' });
    await page.fill('label:has-text("Task") >> textarea >> nth=0', 'Correct `discounted`.\n\n- The percentage is taken off the price.\n- A percentage above 100 raises `ValueError`.\n');
    await page.selectOption('label:has-text("How thorough") select', 'standard');
    await page.selectOption('select[aria-label="Provider"] >> nth=0', 'third');
    await page.click('button:has-text("Start")');
    await until('Is this the right plan?');
    await page.click('button:has-text("Approve plan")');
    await until('Do these tests say what you want?');
    await page.click('button:has-text("Accept and run them before the change")');
    await until('Accept this change?');
    await page.click('button:has-text("Accept and run this command")');
    await until('Correct or leave out these tests?');
    await page.waitForSelector('.decision .warnings li:has-text("expects 181; worked out from the task again it is 180")');
    await page.waitForSelector('.decision .warnings li:has-text("takes out a test that you approved: test_r3_too_much")');
    await page.waitForSelector('.decision >> text=R3 will not count as verified');
    await page.waitForSelector('.d-add:has-text("== 180")');
    await narrow('doubt');
    await page.click('.decision label:has-text("I have looked at these tests")');
    await shot('9-doubt');
    await page.click('button:has-text("Accept this and run the tests")');
    await until('Apply the result');
    await expect('R2', 'verified');
    if ((await state('R3')) === 'verified') throw new Error('verified without its test');
    if (await page.$('.decision .completion.ok')) throw new Error('green although a test was left out');
  });
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
