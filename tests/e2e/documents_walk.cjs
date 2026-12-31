// Browser walk through the documents of a project: adding several, duplicates, a new version, reasons, passages, removing, sizes.
const fs = require('fs');
const { walk } = require('./walk.cjs');
const { FILES } = process.env;
walk([], async ({ page, step, must, sizes, shot, BASE }) => {
  const row = (name) => page.locator('ul.doc-list > li', { hasText: name });
  const act = async (name, label) => { await row(name).locator('.menu-button').click(); await page.click(`.menu button:has-text("${label}")`); };
  const idle = () => page.waitForFunction(() => /Last run/.test(document.querySelector('section[aria-label=Index]').textContent));
  await page.goto(BASE + '/#/documents');
  await step('a project can be made here', async () => {
    await page.click('.card button:has-text("New project")');
    await page.fill('.modal input', 'Harbour');
    await page.keyboard.press('Enter');
    await page.waitForSelector('text=No document has been read yet');
  });
  await step('several files are added, read and listed with reasons', async () => {
    await page.setInputFiles('.drop-zone input', ['tides.md', 'prices.xlsx', 'plan.docx', 'half.pdf', 'photo.png'].map((f) => `${FILES}/${f}`));
    await page.waitForFunction(() => document.querySelectorAll('ul.doc-list > li').length === 5);
    await idle();
    await page.waitForFunction(() => !/waiting/.test(document.querySelector('ul.doc-list').textContent));
    must(/not read/.test(await row('photo.png').textContent()) && /picture/.test(await row('photo.png').textContent()), 'the picture says why it is not read');
    must(/read in part/.test(await row('half.pdf').textContent()) && /1 of 2 pages/.test(await row('half.pdf').textContent()), 'the scan says what is missing');
  });
  await step('the same content is not stored twice', async () => {
    fs.copyFileSync(`${FILES}/tides.md`, `${FILES}/copy.md`);
    await page.setInputFiles('.drop-zone input', [`${FILES}/copy.md`]);
    await page.waitForSelector('.toast:has-text("tides.md has the same content")');
    must(await page.locator('ul.doc-list > li').count() === 5, 'still five');
  });
  await step('what a search finds in a table names columns, sheet and rows', async () => {
    await row('prices.xlsx').locator('.link').first().click();
    await page.waitForSelector('.modal .source');
    const text = await page.locator('.modal').textContent();
    must(/Prices, rows 1-3/.test(text) && /row 2: Rope \| 12.5 \| 2024-03-01/.test(text), text.slice(0, 300));
    await page.click('.modal button:has-text("Close")');
  });
  await step('a file with the same name is offered as a new version', async () => {
    fs.writeFileSync(`${FILES}/tides.md`, '# Tide\n\nHigh tide is at four now.\n');
    await page.setInputFiles('.drop-zone input', [`${FILES}/tides.md`]);
    await page.click('.modal button:has-text("Replace it")');
    await page.waitForFunction(() => /1 read, 4 unchanged/.test(document.querySelector('section[aria-label=Index]').textContent));
    must(await page.locator('ul.doc-list > li').count() === 5, 'it took the place of the old one');
    await act('tides.md', 'What a search finds');
    await page.waitForSelector('.modal .source:has-text("four now")');
    await page.click('.modal button:has-text("Close")');
  });
  await step('the list can be narrowed', async () => {
    await page.click('.chip-button:has-text("Not read")');
    await page.waitForFunction(() => document.querySelectorAll('ul.doc-list > li').length === 1);
    await page.click('.chip-button:has-text("All")');
    await page.fill('input[aria-label="Find a document by name"]', 'plan');
    await page.waitForFunction(() => document.querySelectorAll('ul.doc-list > li').length === 1);
    await page.fill('input[aria-label="Find a document by name"]', '');
    await page.waitForFunction(() => document.querySelectorAll('ul.doc-list > li').length === 5);
  });
  await step('what can be read is explained', async () => { await page.click('summary:has-text("What can be read")'); await page.waitForSelector('text=charts, comments, colours'); });
  await sizes('documents');
  await step('a document is removed after a question', async () => {
    await page.click('summary:has-text("What can be read")');
    await act('photo.png', 'Remove');
    await page.click('.modal button:has-text("Remove")');
    await page.waitForFunction(() => document.querySelectorAll('ul.doc-list > li').length === 4);
  });
  await step('dark', async () => { await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; }); await shot('documents-dark'); });
});
