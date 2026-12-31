// Browser walk: the application tests itself, a "model" is evaluated after a preview, two runs are compared, code runs only after it was read.
const { walk } = require('./walk.cjs');
walk([], async ({ page, step, must, sizes, shot, api, BASE }) => {
  const done = () => page.waitForSelector('.evaluation h1 ~ .badge.ok:has-text("completed")', { timeout: 60000 });
  const text = () => page.locator('.evaluation').textContent();
  const start = async (fill) => {
    await page.goto(BASE + '/#/evaluation/new');
    await page.waitForSelector('form');
    await fill();
    await page.click('button:has-text("Show what would be sent")');
    await page.waitForSelector('section[aria-label=Preview]');
  };
  await step('an empty page says where to begin', async () => {
    await page.click('#nav a:has-text("Evaluation")');
    await page.waitForSelector('text=No evaluation yet');
  });
  await sizes('evaluation-empty');
  await step('the application tests itself, twice, and every check can be read', async () => {
    await page.click('button:has-text("Test the application")');
    await page.selectOption('.modal select', '2');
    await page.click('.modal button:has-text("Start")');
    await done();
    must(/58passed/.test(await text()) && /yesthe same every time/.test(await text()) && /No model took part/.test(await text()), await text());
    await page.click('summary:has-text("An answer that is stopped")').catch(() => page.locator('.eval-item summary').first().click());
    await page.waitForSelector('table[aria-label=Checks] td:has-text("✓")');
  });
  await sizes('evaluation-app');
  await step('nothing is sent before the preview was seen', async () => {
    await start(async () => {
      await page.selectOption('form label:has-text("Data set") select', 'harbour-development');
      await page.selectOption('form label:has-text("Provider") select', 'reader');
      await page.selectOption('form label:has-text("How strictly") select', 'assisted');
    });
    must(/14requests at most/.test(await text()) && /says? nothing about the quality|nothing about the quality/.test(await text()), await text());
    must((await api('get', '/api/evaluations')).length === 1, 'nothing was started');
  });
  await sizes('evaluation-preview');
  await step('the answers are graded, with what a right answer needs beside them', async () => {
    await page.click('section[aria-label=Preview] button:has-text("Start")');
    await done();
    must(/Simulated/.test(await text()) && /Claims without support/.test(await text()) && /Mean reciprocal rank/.test(await text()), await text());
    await page.selectOption('select[aria-label="Which ones"]', '!');
    await page.locator('.eval-item summary').first().click();
    await page.waitForSelector('dt:has-text("A right answer contains"), dt:has-text("The documents")');
  });
  await sizes('evaluation-quality');
  await step('a person can disagree with the rule', async () => {
    await page.locator('.eval-item[open] button:has-text("Right")').first().click();
    await page.fill('.modal input', 'said in other words');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('text=You judged 1 answer(s) and changed the grade of 1');
  });
  await step('a second run stands beside the first one', async () => {
    await start(async () => {
      await page.selectOption('form label:has-text("Data set") select', 'harbour-development');
      await page.selectOption('form label:has-text("Provider") select', 'guesser');
    });
    await page.click('section[aria-label=Preview] button:has-text("Start")');
    await done();
    await page.goto(BASE + '/#/evaluation');
    await page.waitForSelector('article.task >> nth=2');
    await page.selectOption('select[aria-label=Kind]', 'quality');
    await page.locator('article.task input[type=checkbox]').nth(0).check();
    await page.locator('article.task input[type=checkbox]').nth(1).check();
    await shot('evaluation-list');
    await page.click('button:has-text("Compare two")');
    await page.waitForSelector('h1:has-text("Comparison")');
    must(/Worse than before \(\d+\)/.test(await text()) && /provider id/.test(await text()) && /simulated provider takes part/.test(await text()), await text());
  });
  await sizes('evaluation-compare');
  await step('the answers to a held-out set stay closed until somebody decides to read them', async () => {
    const set = async () => {
      await page.selectOption('form label:has-text("Data set") select', 'bakery-held-out');
      await page.selectOption('form label:has-text("Provider") select', 'reader');
      await page.selectOption('form label:has-text("How strictly") select', 'assisted');
    };
    await start(set);
    must(/held out/.test(await text()), 'the preview says what the set is for');
    await page.click('section[aria-label=Preview] button:has-text("Start")');
    await done();
    await page.locator('.eval-item summary').first().click();
    await page.waitForSelector('.eval-item >> text=Not shown: the set is held out');
    must(!/rye/.test(await text()), 'the questions are closed');
  });
  await sizes('evaluation-held-out');
  await step('reading them is remembered', async () => {
    await page.click('button:has-text("Read the answers")');
    await page.click('.modal button:has-text("Read them")');
    await page.waitForSelector('.eval-item:has-text("rye")');
    await page.goto(BASE + '/#/evaluation/new');
    await page.waitForSelector('form');
    await page.selectOption('form label:has-text("Data set") select', 'bakery-held-out');
    await page.selectOption('form label:has-text("Provider") select', 'reader');
    await page.click('button:has-text("Show what would be sent")');
    await page.waitForSelector('text=It is not unseen any more');
  });
  await step('code of a model waits until it was read', async () => {
    await start(async () => {
      await page.selectOption('form label:has-text("Data set") select', 'code-development');
      await page.selectOption('form label:has-text("Provider") select', 'programmer');
    });
    await page.click('section[aria-label=Preview] button:has-text("Start")');
    await page.waitForSelector('button:has-text("Read the code and decide")', { timeout: 20000 });
    must(/not tested/.test(await text()), 'the answers are not graded yet');
    await page.click('button:has-text("Read the code and decide")');
    await page.waitForSelector('.modal pre.code');
    await shot('evaluation-code');
    await page.click('.modal button:has-text("Run these 4 in the sandbox")');
    await done();
    must(/3 of 4/.test(await text()), await text());
  });
  await step('the results can be taken along', async () => {
    const [file] = await Promise.all([page.waitForEvent('download'), page.click('a.button:has-text("CSV")')]);
    must(/^evaluation-ev_.*\.csv$/.test(file.suggestedFilename()) || /\.csv$/.test(file.suggestedFilename()), file.suggestedFilename());
  });
  await step('the page of tasks knows about it', async () => {
    await page.goto(BASE + '/#/tasks');
    await page.waitForSelector('article.task a:has-text("Test of the application")');
  });
});
