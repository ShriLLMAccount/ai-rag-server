// A complete coding task in the browser: specification, plan, wrong change, failing tests, correction, result.
// Env: BASE, AIRAG_E2E_USER, AIRAG_E2E_PASSWORD, OUT (screenshots). The models answer from a script; the tests of the project really run.
const { chromium } = require('playwright');
const { BASE, OUT, AIRAG_E2E_USER: USER, AIRAG_E2E_PASSWORD: PASSWORD } = process.env;
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /Failed to load resource: .* 401/];
const SPEC = `# Prices

## Acceptance criteria

- [ ] A discount of 10 percent on 200 gives 180
- [ ] total still adds up its values

## Must not

- Do not change the public function names

The code is in calc/prices.py.
`;
(async () => {
  let failures = 0;
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] }); // no outside service
  const page = await browser.newPage({ viewport: { width: 1400, height: 950 }, deviceScaleFactor: Number(process.env.SCALE || 1) });
  page.setDefaultTimeout(12000);
  const problems = [];
  let dialogs = 0;
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) problems.push(`console.${m.type()}: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  page.on('dialog', async (d) => { dialogs++; await d.dismiss(); });
  const shot = (name) => page.screenshot({ path: `${OUT}/${name}.png` });
  const step = async (name, fn) => {
    try {
      await fn();
      const stray = (await page.innerText('body')).match(/.*(\bnull\b|undefined|\[object|NaN).*/);
      if (stray) throw new Error('the page shows: ' + stray[0]);
      console.log('OK  ', name);
    } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n').slice(0, 3).join(' '));
      await shot(`fail-${name.replace(/\W+/g, '_')}`).catch(() => {});
    }
  };
  const field = (label) => `label:has-text("${label}") >> textarea, label:has-text("${label}") >> input`;
  const until = (text, timeout = 30000) => page.waitForSelector(`.decision h3:has-text("${text}")`, { timeout });

  await page.goto(BASE + '/');
  await step('sign in', async () => {
    await page.fill('input[name=username]', USER);
    await page.fill('input[name=password]', PASSWORD);
    await page.click('button[type=submit]');
    await page.waitForSelector('#topbar:not([hidden])');
  });
  await step('empty dashboard leads to the form', async () => {
    await page.click('#nav a[data-route=agent]');
    await page.click('text=Start the first run');
    await page.waitForSelector('form.form');
  });
  await step('import a specification and start', async () => {
    await page.selectOption('select[aria-label="Project"]', { label: 'calc' });
    await page.fill(field('Task').split(',')[0], 'The discount is wrong. Make it a percentage.');
    await page.click('summary:has-text("Import a specification")');
    await page.fill('textarea[placeholder^="Paste a specification"]', SPEC);
    await page.waitForSelector('h4:has-text("Acceptance criteria")');
    await page.click('h4:has-text("Acceptance criteria") button');
    const criteria = await page.inputValue('textarea[placeholder^="One per line. These are checked"]');
    if (criteria.split('\n').length !== 2) throw new Error('criteria: ' + criteria);
    await page.selectOption('select[aria-label="Provider"] >> nth=0', 'coder');
    await page.click('summary:has-text("Limits and format")');
    await page.selectOption('select[aria-label="Ask a model for a plan"]', 'always');
    await page.selectOption('select[aria-label="Write tests from the task before the change"]', 'never');
    await shot('1-new-run');
    await page.click('button:has-text("Start")');
  });
  await step('the plan is shown, can be edited and is approved', async () => {
    await until('Is this the right plan?');
    await page.waitForSelector('.said:has-text("subtracts the number")');
    await shot('2-plan');
    await page.waitForSelector('.info-box:has-text("The last step was added by the application")');
    await page.click('.plan-step >> nth=1 >> button:has-text("Remove")');
    if ((await page.$$('.plan-step')).length !== 1) throw new Error('the step for tests is still there');
    await page.waitForSelector('.info-box:has-text("The last step was added")', { state: 'hidden' });
    await page.fill('input[aria-label="Title of step 1"]', 'Correct the discount');
    await page.fill('input[aria-label="Test command"]', 'python -m pytest -q');
    await page.check('label:has-text("Run it once now") input');
    await page.click('button:has-text("Approve plan")');
  });
  await step('a wrong change is shown as a diff', async () => {
    await until('Accept this change?');
    await page.waitForSelector('.work-items >> text=Correct the discount');
    await page.waitForSelector('.d-add:has-text("price * percent")');
    await shot('3-change');
  });
  await step('a reload in the middle loses nothing', async () => {
    await page.reload();
    await until('Accept this change?');
  });
  await step('tests fail, and the correction names the failure', async () => {
    await page.click('button:has-text("Accept and run this command")');
    await page.waitForSelector('.d-add:has-text("price * percent / 100")', { timeout: 30000 });
    await page.waitForSelector('.decision >> text=1 passed, 1 failed');
    await page.waitForSelector('.decision code:has-text("test_discounted")');
    await shot('4-correction');
  });
  await step('the result is verified and names the criteria', async () => {
    await page.click('button:has-text("Accept and run this command")');
    await until('Apply the result');
    await page.waitForSelector('.info-box:has-text("Exactly this content was tested, tests passed")');
    await page.waitForSelector('.decision .d-add');
    for (const box of await page.$$('.decision label.inline input[type=checkbox]')) await box.check();
    await shot('5-result');
  });
  await step('tests, history and requests can be inspected', async () => {
    await page.click('.tabs button:has-text("Tests")');
    await page.waitForSelector('.step summary:has-text("python -m pytest -q")');
    if ((await page.$$('.tab-page .step')).length !== 3) throw new Error('expected 3 test runs');
    await page.click('.tab-page .step >> nth=0');
    await page.waitForSelector('.tab-page .console:has-text("2 passed")');
    await page.click('.tabs button:has-text("Requests")');
    await page.click('.tab-page .step >> nth=0');
    await page.waitForSelector('.tab-page >> text=Why this model');
    await page.waitForSelector('.tab-page >> text=/Sent: \\d+ of \\d+ tokens/');
    await shot('6-requests');
    await page.click('.tabs button:has-text("History")');
    await page.waitForSelector('.timeline >> text=Correcting');
    await page.click('.tabs button:has-text("Task")');
    await page.waitForSelector('.tab-page >> text=The discount is wrong');
  });
  await step('apply', async () => {
    await page.click('button:has-text("Apply to the project")');
    await until('Applied to the project');
    if ((await page.$$('.card >> text=confirmed by you')).length !== 3) throw new Error('criteria not confirmed');
  });
  await step('dashboard', async () => {
    await page.click('.tab-link:has-text("Runs")');
    await page.waitForSelector('table.runs .badge:has-text("tests passed")');
    await page.waitForSelector('table.runs .badge:has-text("Completed")');
    await shot('7-dashboard');
  });
  await step('the workspace shows the change, the patch and the run', async () => {
    await page.click('#nav a[data-route=code]');
    await page.click('.node:has-text("calc")');
    await page.click('.node:has-text("prices.py")');
    await page.waitForFunction(() => (document.querySelector('textarea.editor') || {}).value?.includes('percent / 100'));
    await page.click('.side-panel .tabs button:has-text("Patches")');
    await page.waitForSelector('.side-panel >> text=applied');
    await page.click('.side-panel .tabs button:has-text("Agent")');
    await page.waitForSelector('.run-panel.compact >> text=Applied to the project');
    await shot('8-workspace');
  });
  await step('project memory: a noted fact is used only after it is confirmed', async () => {
    await page.click('#nav a[data-route=agent]');
    await page.click('.tab-link:has-text("Project memory")');
    await page.waitForSelector('h3:has-text("Used by the agent")');
    await page.waitForSelector('td:has-text("The tests run with: python -m pytest -q")');
    await page.fill('textarea[aria-label="Text"]', 'Prices are numbers, <img src=x onerror=alert(1)> not strings');
    await page.click('.card button:has-text("Add")');
    await page.waitForSelector('td:has-text("not strings")');
    if (dialogs || await page.$('td img')) throw new Error('text was used as HTML');
  });
  await step('a second run from the workspace, a refused plan, cancel', async () => {
    await page.click('#nav a[data-route=code]');
    await page.selectOption('.side-panel select[aria-label="Run"]', '');
    await page.fill('.side-panel ' + field('Task').split(',')[0], 'Something else');
    await page.selectOption('.side-panel select[aria-label="Provider"] >> nth=0', 'coder');
    await page.click('.side-panel button:has-text("Start")');
    await until('Is this the right plan?');
    await page.click('summary:has-text("Ask for a different plan")');
    await page.fill('textarea[aria-label="What should be different?"]', 'Smaller, please');
    await page.click('details[open] button:has-text("Ask for a different plan")');
    await page.waitForSelector('.said:has-text("the second plan")', { timeout: 30000 });
    if ((await page.textContent('#agent-waiting')) !== '1') throw new Error('the navigation does not show that a run waits');
    await shot('9-workspace-plan');
    await page.click('.run-panel button:has-text("Cancel run")');
    await page.click('.modal button:has-text("Cancel run")');
    await until('Cancelled');
  });
  await step('narrow window', async () => {
    await page.setViewportSize({ width: 480, height: 900 });
    await page.click('#nav a[data-route=agent]');
    await page.waitForSelector('.stats');
    await shot('10-narrow');
  });
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
