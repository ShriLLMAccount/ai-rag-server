// Browser walk: a search service in the administration, one approved question, chosen excerpts, an answer with web sources, and an excerpt by hand.
const { walk } = require('./walk.cjs');
walk([], async ({ page, step, must, sizes, api, BASE }) => {
  const dialog = page.locator('.modal').first();
  await step('a search service is set up with the address and a limit', async () => {
    await page.goto(BASE + '/#/admin/providers');
    await page.click('button:has-text("Add search service")');
    await page.selectOption('.modal label:has-text("Kind") select', 'tavily');
    must((await dialog.textContent()).includes('it cannot be charged'), 'a service with an account asks about costs');
    await page.selectOption('.modal label:has-text("Kind") select', 'mediawiki');
    await page.fill('.modal label:has-text("Name") >> nth=0 >> input', 'Bird wiki');
    await page.fill('.modal label:has-text("Address") input', 'https://wiki.example.invalid/w/api.php');
    await page.fill('.modal label:has-text("Questions a day") input', '3');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('[data-service] >> text=today 0 of 3 questions');
  });
  await sizes('research-service', '[data-service]');
  let c;
  await step('it is off in a conversation until somebody allows it', async () => {
    c = await api('post', '/api/conversations', { title: 'Birds', provider_id: 'model', classification: 'public' });
    await page.goto(BASE + `/#/chat/${c.id}`);
    await page.fill('textarea[aria-label=Message]', 'How fast is the fastest falcon?');
    await page.click('button:has-text("From the web")');
    await page.waitForSelector('.research');
    must(!(await dialog.locator('button:has-text("Show what would be sent")').count()), 'nothing to ask with');
    await dialog.locator('label:has-text("Allow it in this conversation") input').check();
    await dialog.locator('button:has-text("Show what would be sent")').waitFor();
  });
  await step('a proposal is only text, and the exact question is shown before it leaves', async () => {
    await dialog.locator('button:has-text("Propose a question")').click();
    await page.waitForFunction(() => document.querySelector('.research .ask textarea').value === 'fastest falcon speed');
    await dialog.locator('.ask textarea').fill('peregrine falcon top speed');
    await dialog.locator('button:has-text("Show what would be sent")').click();
    await dialog.locator('.approve').waitFor();
    const t = await dialog.locator('.approve').textContent();
    must(t.includes('wiki.example.invalid') && t.includes('peregrine falcon top speed') && t.includes('Nothing has been sent yet. 3 questions left'), t);
    must((await api('get', `/api/conversations/${c.id}/research`)).queries.length === 0, 'nothing was sent');
  });
  await sizes('research-approve', '.approve');
  await step('a change after it was shown takes the approval back', async () => {
    await dialog.locator('.ask textarea').fill('peregrine falcon dive speed');
    must(!(await dialog.locator('.approve').count()), 'shown again first');
    await dialog.locator('button:has-text("Show what would be sent")').click();
    await dialog.locator('button:has-text("Approve and send")').click();
    await dialog.locator('.results').waitFor();
  });
  await sizes('research-results', '.results');
  await step('only the marked results go along', async () => {
    await dialog.locator('.results input[type=checkbox]').first().check();
    await dialog.locator('button:has-text("Use the marked ones")').click();
    await dialog.locator('.excerpt').first().waitFor();
    must(await dialog.locator('.excerpt').count() === 1, 'one of two');
  });
  await step('an excerpt by hand needs no service', async () => {
    const own = dialog.locator('details:has(> summary:has-text("Enter an excerpt yourself"))');
    if (await own.getAttribute('open') === null) await own.locator('summary').click();
    await dialog.locator('label:has-text("Title") input').fill('Notes of a falconer');
    await dialog.locator('label:has-text("Address of the page") input').fill('https://falconer.example.invalid/notes');
    await dialog.locator('label:has-text("Text") textarea').first().fill('Mira hunts at dawn.');
    await dialog.locator('button:has-text("Add, and use it")').click();
    await page.waitForFunction(() => document.querySelectorAll('.research .excerpt').length === 2);
    await dialog.locator('.modal-actions button:has-text("Close")').click();
    must(await page.locator('.composer .chip.web').count() === 2, 'both are at the message');
    must(await page.inputValue('textarea[aria-label=Message]') === 'How fast is the fastest falcon?', 'the message is still there');
  });
  await sizes('research-composer');
  await step('the answer names web sources with address and date', async () => {
    await page.click('.composer button:has-text("Send")');
    await page.waitForSelector('.msg.assistant .basis:has-text("2 excerpts from the web")');
    must(await page.locator('.composer .chip.web').count() === 0, 'they went along once');
    await page.click('.msg.assistant .basis button');
    const link = page.locator('.sources .source a').first();
    must((await link.getAttribute('href')).startsWith('https://') && await link.getAttribute('rel') === 'noopener noreferrer', 'a link that tells the page nothing');
    const t = await page.locator('.sources').textContent();
    must(t.includes('excerpt from Bird wiki') && t.includes('copied out of the page by you') && t.includes('web'), t);
  });
  await sizes('research-answer', '.sources .source');
  await step('a private conversation cannot ask, and says why', async () => {
    const p = await api('post', '/api/conversations', { title: 'Diary', provider_id: 'model', classification: 'private', settings: { web_research: true } });
    await page.goto(BASE + `/#/chat/${p.id}`);
    await page.click('button:has-text("From the web")');
    await page.waitForSelector('.research >> text=Only public ones can use a search service');
    must(!(await dialog.locator('.ask').count()), 'no field to ask with');
    await dialog.locator('.modal-actions button:has-text("Close")').click();
  });
});
