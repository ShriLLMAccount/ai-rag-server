// Browser walk through a review by several models: choosing reviewers and files, the check before the start, findings, decisions, a failure, the same review again.
const { walk } = require('./walk.cjs');
walk([/HTTP 400 PUT .*\/api\/workflows\//, /ApiError: reviewer c: choose the provider/, /Failed to load resource: .*400/], async ({ page, step, must, sizes, shot, api, BASE }) => {
  const project = await api('post', '/api/projects', { name: 'Shop', classification: 'private' });
  await api('put', `/api/projects/${project.id}/files/content`, { path: 'app.py', content: process.env.APP });
  const reviewer = (n) => page.locator('fieldset.reviewer').nth(n);
  const pick = (n, provider) => reviewer(n).locator('select[aria-label=Provider]').selectOption(provider);
  const finding = (text) => page.locator('details.finding-row', { hasText: text });
  const finished = (word = 'completed') => page.waitForSelector(`.page > .row .badge:has-text("${word}")`, { timeout: 20000 });
  await page.goto(BASE + '/#/reviews');
  await step('an empty list says what this is', async () => { await page.waitForSelector('text=No reviews yet'); await page.click('a:has-text("Start the first review")'); });
  await step('files are chosen from the project', async () => {
    await page.selectOption('label:has-text("Project") select', project.id);
    await page.click('button:has-text("Choose files")');
    await page.fill('.modal input[type=search]', 'app');
    await page.click('.modal label:has-text("app.py")');
    await page.waitForSelector('.modal :text("1 chosen")');
    await page.click('.modal button:has-text("Use these")');
    must(await page.inputValue('textarea[placeholder^="One path per line"]') === 'app.py', 'the path is in the field');
  });
  await step('reviewers are chosen without writing JSON', async () => {
    must(await reviewer(0).locator('option[value=far]').isDisabled(), 'a provider without permission for private data cannot be chosen');
    await reviewer(2).locator('button:has-text("Remove")').click();
    await page.waitForFunction(() => document.querySelectorAll('fieldset.reviewer').length === 2);
    await pick(0, 'ann'); await pick(1, 'bob');
    await reviewer(0).locator('input[aria-label="Its own part"]').fill('Only the arithmetic');
    await page.locator('label:has-text("Summary of the findings") select[aria-label=Provider]').selectOption('');
    await page.click('summary:has-text("Limits")');
    must(await page.inputValue('label:has-text("Minutes, at most") input') === '60', 'the limit is shown in minutes');
  });
  await sizes('review-new');
  await step('the choice can be kept', async () => {
    await page.click('button:has-text("Keep these reviewers")');
    await page.fill('.modal input', 'Ann and Bob');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.toast:has-text("Saved")');
  });
  await step('before the start it is said who gets what', async () => {
    await page.click('button:has-text("Check and start")');
    const text = await page.locator('.modal').textContent();
    must(/up to 4, limit 12/.test(text) && /1 file for each reviewer/.test(text) && /private/.test(text), text);
    must((await api('get', '/api/workflow-runs')).length === 0, 'nothing was started yet');
    await shot('review-check');
    await page.click('.modal button:has-text("Start review")');
    await finished();
  });
  await step('findings say what was checked and who disagrees', async () => {
    must(await page.locator('details.finding-row').count() === 3, 'three findings');
    must(/quoted text does not exist/.test(await finding('Password').textContent()) && /disputed by 1/.test(await finding('Password').textContent()), 'the invented one is marked');
    must(/quoted text is there/.test(await finding('SQL injection').textContent()) && /confirmed by 1 other model/.test(await finding('SQL injection').textContent()), 'the other one too');
    await finding('Division by zero').locator('summary').click();
    must(/To reproducetotal\(\[\], 0\)/.test(await finding('Division by zero').textContent()), 'how to reproduce it');
  });
  await step('the user decides, with a reason, and what was open stays open', async () => {
    await finding('Password').locator('summary').click();
    await finding('Password').locator('button:has-text("Reject")').click();
    await page.fill('.modal textarea', 'There is no log here.');
    await page.click('.modal button:has-text("Reject")');
    await page.waitForSelector('.badge:has-text("rejected by you")');
    must(await finding('Password').getAttribute('open') !== null && /There is no log here/.test(await finding('Password').textContent()), 'still open, with the note');
    await finding('Division by zero').locator('button:has-text("Confirm")').click();
    await page.waitForSelector('.badge:has-text("confirmed by you")');
  });
  await sizes('review-findings');
  await step('findings can be narrowed', async () => {
    await page.click('.chip-button:has-text("Quoted text missing 1")');
    await page.waitForFunction(() => document.querySelectorAll('details.finding-row').length === 1);
    await page.click('.chip-button:has-text("All 3")');
    await page.waitForFunction(() => document.querySelectorAll('details.finding-row').length === 3);
  });
  await step('the same review again is compared', async () => {
    await page.click('button:has-text("Review again")');
    await page.click('.modal button:has-text("Start")');
    await page.waitForSelector('h3:has-text("Compared with the earlier review")');
    await finished();
    const text = await page.locator('.card:has(h3:has-text("Compared"))').textContent();
    must(/2 reported again/.test(text) && /1 not reported again/.test(text) && /does not show that it is corrected/.test(text), text);
  });
  await step('a reviewer that fails can be left out or replaced', async () => {
    await page.click('a:has-text("Start review")');
    await page.selectOption('label:has-text("Begin with the workflow") select', { label: 'Ann and Bob' });
    await page.fill('textarea[placeholder^="Code or text"]', 'x = 1');
    await pick(1, 'gone');
    await reviewer(1).locator('.check input').uncheck();
    await page.click('button:has-text("Check and start")');
    await page.click('.modal button:has-text("Start review")');
    await finished('paused');
    await page.click('button:has-text("Go on")');
    must(/switched off/.test(await page.locator('.modal').textContent()), 'the reason is shown');
    await page.click('.modal label:has-text("Go on without this reviewer")');
    await page.click('.modal button:has-text("Go on")');
    await finished();
    must(/left out by you/.test(await page.locator('.page').textContent()), 'it says so');
  });
  await step('workflows are edited and deleted', async () => {
    await page.click('.tab-link:has-text("Workflows")');
    const mine = page.locator('section.card', { hasText: 'Ann and Bob' });
    await mine.locator('button:has-text("Edit")').click();
    await page.click('.modal button:has-text("Add a reviewer")');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.toast.error:has-text("reviewer c: choose the provider")'); // the new one has no model yet: the form stays open
    await page.locator('.modal fieldset.reviewer').nth(2).locator('select[aria-label=Provider]').selectOption('ann');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.toast:has-text("Workflow saved")');
    await mine.locator('button:has-text("Delete")').click();
    await page.click('.modal button:has-text("Delete")');
    await page.waitForFunction(() => { const p = document.querySelector('.page'); return p && /independent-review/.test(p.textContent) && !/Ann and Bob/.test(p.textContent); });
  });
  await step('a finding becomes the draft of a task, and nothing starts', async () => {
    await page.click('.tab-link:has-text("Reviews")');
    await page.waitForSelector('table.runs');
    await shot('review-list');
    await page.click('table.runs tbody tr:nth-child(3) a');
    await finding('Division by zero').locator('summary').click();
    // Scripted providers are of the simulated kind, and for their findings the button is not offered.
    must(await finding('Division by zero').locator('button:has-text("Prepare a task")').count() === 0, 'not for simulated findings');
    await finding('Division by zero').locator('button:has-text("Open the file")').click();
    await page.waitForSelector('.file-tab.active:has-text("app.py")');
  });
  await step('dark', async () => {
    await page.goBack();
    await page.waitForSelector('details.finding-row');
    await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    await shot('review-dark');
  });
});
