// Browser walk: a specification is imported and divided, its first milestone is carried out, and the page of tasks shows what works and waits.
const { walk } = require('./walk.cjs');
walk([], async ({ page, step, must, sizes, shot, api, BASE }) => {
  const project = await api('post', '/api/projects', { name: 'Prices', classification: 'private' });
  for (const [path, content] of Object.entries(JSON.parse(process.env.FILES))) await api('put', `/api/projects/${project.id}/files/content`, { path, content });
  const milestone = (n) => page.locator('details.milestone').nth(n);
  await page.goto(BASE + '/#/tasks');
  await step('an empty page says what appears here', async () => { await page.waitForSelector('text=Nothing works or waits'); });
  await step('a specification is divided, and what is unclear is named', async () => {
    await page.goto(BASE + '/#/agent/specs');
    await page.click('a:has-text("Import a specification")');
    await page.selectOption('select[aria-label=Project]', project.id);
    await page.fill('textarea[aria-label=Specification]', process.env.SPEC);
    await page.waitForSelector('h4:has-text("2. Milestone 2: Totals")');
    const text = await page.locator('form').textContent();
    must(/No model was asked/.test(text) && /1 point not clear enough/.test(text) && /calc\/report\.py/.test(text) && /Do not add dependencies/.test(text), text);
  });
  await sizes('spec-new');
  await step('the headings can be chosen', async () => {
    await page.click('summary:has-text("Choose the headings yourself")');
    await page.click('details[open] label:has-text("General requirements")');
    await page.waitForSelector('h4:has-text("3. General requirements")');
    await page.click('summary:has-text("Choose the headings yourself")');
    await page.click('details[open] label:has-text("General requirements")');
    await page.waitForFunction(() => document.querySelectorAll('form h4').length === 2);
    await page.click('button:has-text("Keep this specification")');
    await page.waitForSelector('h2:has-text("Price service")');
    must(/0 of 2 milestones shown by tests/.test(await page.locator('.page').textContent()), 'nothing is shown yet');
  });
  await step('a run is prepared, not started', async () => {
    await milestone(0).locator('button:has-text("Prepare a run")').click();
    await page.waitForSelector('.info-box:has-text("carries out the milestone")');
    must((await api('get', '/api/agent/runs')).length === 0, 'nothing was started');
    must(/The rest of the specification/.test(await page.inputValue('textarea[placeholder^="Paste a specification"]')), 'what holds for all is part of it');
    await page.locator('select[aria-label=Provider]').first().selectOption('coder');
    await page.click('form button:has-text("Start")');
    await page.waitForSelector('button:has-text("Approve")', { timeout: 20000 });
  });
  await step('the page of tasks leads to what waits, and approves nothing itself', async () => {
    await page.waitForFunction(() => document.querySelector('#tasks-waiting').textContent === '1' || window.dispatchEvent(new Event('hashchange')), null, { timeout: 25000 });
    await page.click('#nav a:has-text("Tasks")');
    const task = page.locator('article.task.waiting');
    await task.waitFor();
    must(await task.locator('button:has-text("Approve")').count() === 0 && await task.locator('button:has-text("Pause")').count() === 1, 'the actions');
  });
  await step('pausing and going on from the page of tasks', async () => {
    await page.click('article.task button:has-text("Pause")');
    await page.waitForSelector('article.task.stopped');
    await page.click('article.task button:has-text("Continue")');
    await page.waitForSelector('article.task.waiting');
    await sizes('tasks');
    await page.click('article.task a:has-text("Look at it")');
  });
  await step('the milestone counts what tests have shown', async () => {
    for (let i = 0; i < 8; i++) {
      const run = (await api('get', '/api/agent/runs'))[0];
      if (run.state === 'COMPLETED') break;
      const full = await api('get', `/api/agent/runs/${run.id}`);
      if (!full.approval) { await page.waitForTimeout(150); i--; continue; }
      await api('post', `/api/agent/runs/${run.id}/decision`, { approval_id: full.approval.id, digest: full.approval.digest, decision: 'approve', ...(full.approval.kind === 'final' ? { acknowledge: true } : { run_tests: true, command: 'python -m pytest -v -p no:cacheprovider' }) });
    }
    await page.goto(BASE + '/#/agent/specs');
    await page.click('article a:has-text("Price service")');
    await page.waitForSelector('details.milestone.applied');
    await milestone(0).locator('summary').first().click();
    const text = await milestone(0).textContent();
    must(/4 of 5 requirements shown/.test(text) && /The file is/.test(text), text);
  });
  await sizes('spec-progress');
  await step('the owner decides, and it is shown as a decision', async () => {
    await milestone(0).locator('button:has-text("Declare done")').click();
    await page.fill('.modal textarea', 'I looked at the file.');
    await page.click('.modal button:has-text("Declare it done")');
    await page.waitForSelector('details.milestone.done .badge:has-text("done, says you")');
    must(/0 of 2 milestones shown by tests, 1 declared done by you/.test(await page.locator('.page').textContent()), 'kept apart');
  });
  await step('the text of a milestone is corrected', async () => {
    await milestone(1).locator('button:has-text("Correct the text")').click();
    await page.fill('.modal textarea', '## Totals\n\n- `total([])` returns `0`.\n');
    await page.click('.modal button:has-text("Save")');
    await page.waitForFunction(() => !/not clear enough/.test(document.querySelector('.page').textContent));
  });
  await step('the list of tasks can be narrowed', async () => {
    await page.click('#nav a:has-text("Tasks")');
    await page.waitForSelector('article.task.finished');
    await page.selectOption('select[aria-label=Kind]', 'review');
    await page.waitForSelector('text=Nothing here with this choice');
    await page.selectOption('select[aria-label=Kind]', '');
    await page.click('.stat:has-text("Finished")');
    await page.waitForSelector('article.task.finished');
  });
  await step('dark', async () => { await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; }); await shot('tasks-dark'); });
});
