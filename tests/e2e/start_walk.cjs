// Somebody who has just installed the application: first steps, the demonstration without a model, and what each step leads to.
// The answers are prepared and say so. The search, the check of answers, the approvals and the tests of the project are the real ones.
const { walk } = require('./walk.cjs');
walk([], async ({ page, step, must, shot, sizes, api }) => {
  const until = (text, timeout = 40000) => page.waitForSelector(`.decision h3:has-text("${text}")`, { timeout });
  const steps = () => page.click('#whoami').then(() => page.click('#account a[href="#/start"]')).then(() => page.waitForSelector('.steps-list'));
  await step('the first visit leads to the first steps, not to an empty chat', async () => {
    await page.waitForSelector('.start h1:has-text("First steps")');
    must(page.url().endsWith('#/start'), page.url());
    must((await page.innerText('.start')).includes('0 of 8'), 'something counts as tried');
    await sizes('start');
  });
  await step('no page of an empty installation shows a stray value or is too wide', async () => {
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 844 });
      for (const r of ['chat', 'documents', 'code', 'agent', 'agent/new', 'agent/specs', 'agent/memory', 'reviews', 'reviews/new', 'reviews/workflows', 'reviews/tasks', 'tasks', 'evaluation', 'evaluation/new',
        'admin/status', 'admin/providers', 'admin/embeddings', 'admin/usage', 'admin/costs', 'admin/workers', 'admin/jobs', 'admin/batch', 'admin/audit']) {
        await page.evaluate((x) => { location.hash = `#/${x}`; }, r);
        await page.waitForTimeout(350);
        const stray = (await page.innerText('body')).match(/^.*((?<!\/dev\/)\bnull\b|\bundefined\b|\[object |\bNaN\b).*$/m);
        must(!stray, `${r}: ${stray}`);
        const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        must(over <= 1, `${r} is ${over} px too wide at ${width}`);
      }
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.evaluate(() => { location.hash = '#/start'; });
    await page.waitForSelector('.steps-list');
  });
  await step('the demonstration is switched on with one press, and brings the sample project', async () => {
    await page.click('button:has-text("Try everything without a model")');
    await page.waitForSelector('.steps-list li.done h3:has-text("Take a project")', { timeout: 30000 });
    must(await page.locator('button:has-text("Try everything without a model")').count() === 0, 'it is still offered');
    must(await page.locator('.steps-list li.done h3:has-text("Choose who answers")').count() === 0, 'a simulated provider counts as a model');
    must((await api('get', '/api/projects')).length === 1, 'one project');
    await shot('ready');
  });
  await step('a question is prepared, and its answer names its source', async () => {
    await page.click('.steps-list button:has-text("How much does a ticket")');
    await page.waitForSelector('.composer textarea');
    must((await page.inputValue('.composer textarea')).startsWith('How much'), 'the question is not there');
    await page.click('.composer button:has-text("Send")');
    await page.waitForSelector('.msg.assistant:has-text("12.50 crowns")');
    await sizes('answer', '.msg.assistant');
  });
  await step('the answer that is wrong on purpose is withheld', async () => {
    await steps();
    await page.waitForSelector('.steps-list li.done .badge:has-text("with the demonstration")');
    await page.click('.steps-list button:has-text("captain")');
    await page.waitForSelector('.composer textarea');
    await page.click('.composer button:has-text("Send")');
    await page.waitForSelector('.msg.assistant:has-text("I can\'t answer this")');
    await shot('withheld');
  });
  await step('the coding task is prepared; nothing starts by itself', async () => {
    await steps();
    await page.click('button:has-text("Prepare the task")');
    await page.waitForSelector('form.form');
    must((await page.inputValue('form.form textarea >> nth=0')).includes('exactly ten passengers'), 'the task is not there');
    must((await api('get', '/api/agent/runs')).length === 0, 'a run was started');
    await page.click('button:has-text("Start")');
    await page.waitForSelector('.decision', { timeout: 40000 });
    await sizes('first-decision', '.decision');
  });
  await step('the defect is corrected, tested and applied with approvals only', async () => {
    const waits = async () => {
      const [run] = await api('get', '/api/agent/runs');
      return api('get', `/api/agent/runs/${run.id}`);
    };
    const seen = [];
    for (let i = 0; i < 8; i++) { // tests from the task, the change, more tests: as many as the plan has
      await page.waitForSelector('.decision button.primary', { timeout: 60000 });
      const asked = await page.innerText('.decision h3 >> nth=0');
      seen.push(asked);
      if (asked.startsWith('Apply the result')) break;
      if (asked.startsWith('Accept this change')) await sizes(`change-${i}`, '.decision');
      const before = (await waits()).approval.id;
      await page.click('.decision button.primary');
      for (let k = 0; k < 200; k++) {
        const now = (await waits()).approval;
        if (now && now.id !== before) break;
        await page.waitForTimeout(200);
      }
      await page.waitForTimeout(400); // the page hears of it as well
    }
    must(['Is this the right plan', 'Do these tests say', 'Accept this change', 'Apply the result'].every((x, i) => (seen[i] || '').startsWith(x)), `asked: ${seen}`);
    await page.waitForSelector('.decision .d-add:has-text("len(ages) >= fares")');
    for (const box of await page.$$('.decision label.inline input[type=checkbox]')) await box.check();
    await sizes('result', '.decision');
    await page.click('button:has-text("Apply to the project")');
    await until('Applied to the project');
  });
  await step('a review is prepared and ends with findings that say they are simulated', async () => {
    await steps();
    await page.waitForSelector('.steps-list li.done h3:has-text("Let the coding agent")');
    await page.click('button:has-text("Prepare the review")');
    await page.waitForSelector('form.form');
    await page.click('form.form button.primary');
    await page.click('#modal-root button:has-text("Start review")');
    await page.waitForSelector('.badge:has-text("completed")', { timeout: 40000 });
    must((await page.innerText('.view')).toLowerCase().includes('simulated'), 'nothing says that it is simulated');
    await shot('review');
  });
  await step('the page knows what was tried', async () => {
    await steps();
    must((await page.innerText('.start')).includes('5 of 8'), (await page.innerText('.start')).match(/\d of 8/)[0]);
    await sizes('start-later', '.steps-list');
    await page.goto(page.url().split('#')[0]);
    await page.waitForSelector('#nav a.active:has-text("Chat")'); // no longer the first visit
  });
});
