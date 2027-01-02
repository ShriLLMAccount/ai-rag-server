// Browser walk: what a project prefers, who would be asked and why not the others, what was sent, what failed, and the limits with their source.
const { walk } = require('./walk.cjs');
walk([], async ({ page, step, must, sizes, api, BASE }) => {
  const page_ = () => page.locator('#view .page').textContent();
  await api('post', '/api/projects', { name: 'Harbour', classification: 'public' });
  await step('the settings of a project name its providers and its test command', async () => {
    await page.goto(BASE + '/#/code');
    await page.click('.toolbar button:has-text("Settings")');
    await page.waitForSelector('.project-settings');
    const chat = page.locator('.project-settings select[aria-label=Provider]').first();
    await chat.selectOption('one');
    await page.locator('.project-settings details:visible summary').first().click();
    await page.click('.project-settings label:has-text("Two"):visible input');
    must(await page.locator('.project-settings label:has-text("Paid"):visible input').first().isEnabled(), 'approved for public data, so it can be named');
    await page.locator('.project-settings select[aria-label=Provider]').nth(1).selectOption('two');
    await page.fill('.project-settings label:has-text("Usual test command") input', "python -m pytest -k 'a or b'");
  });
  await sizes('project-settings');
  await step('what was chosen is kept, and a new conversation begins with it', async () => {
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.modal', { state: 'detached' });
    await page.click('.toolbar button:has-text("Settings")');
    await page.waitForSelector('.project-settings');
    must(await page.inputValue('.project-settings label:has-text("Usual test command") input') === "python -m pytest -k 'a or b'", 'the command');
    must(await page.locator('.project-settings label:has-text("Two") input').first().isChecked(), 'the fallback');
    await page.click('.modal button:has-text("Close")');
    const p = (await api('get', '/api/projects'))[0];
    const c = await api('post', '/api/conversations', { project_id: p.id, classification: 'public', choose_provider: true });
    must(c.provider_id === 'one' && c.settings.fallbacks.join() === 'two', JSON.stringify(c));
  });
  await step('a lower class is asked about, because more providers may then receive the files', async () => {
    const p = await api('post', '/api/projects', { name: 'Diary', classification: 'sensitive' });
    await page.evaluate((id) => sessionStorage.setItem('code.project', id), p.id);
    await page.reload();
    await page.click('.toolbar button:has-text("Settings")');
    await page.selectOption('.project-settings label:has-text("Its files") select', 'public');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('text=Make this project public?');
    await page.locator('.modal button:has-text("Close")').last().click();
    must((await api('get', `/api/projects/${p.id}`)).classification === 'sensitive', 'nothing was saved');
    await page.click('.modal button:has-text("Close")');
    await page.click('.modal button:has-text("Discard")').catch(() => {});
  });
  await step('the agent form suggests what the project names', async () => {
    const p = (await api('get', '/api/projects')).find((x) => x.name === 'Harbour');
    await page.goto(BASE + `/#/agent/new/${p.id}`);
    await page.waitForSelector('select[aria-label=Provider]');
    must(await page.locator('select[aria-label=Provider]').first().inputValue() === 'two', 'the provider for code');
    must(await page.locator('input[placeholder^="python -m pytest -v (empty"]').inputValue() === "python -m pytest -k 'a or b'", 'the command');
  });
  await step('the page says who would be asked, in which order, and why not the others', async () => {
    await page.goto(BASE + '/#/admin/usage');
    const p = (await api('get', '/api/projects')).find((x) => x.name === 'Harbour');
    await page.selectOption('#routing select[aria-label=Project]', p.id);
    await page.selectOption('#routing select[aria-label="Class of the data"]', 'public');
    await page.waitForSelector('#routing td:has-text("if that fails")'); // the answer for this project: before the choice, the page already names one that is asked first
    const rows = await page.locator('#routing table').first().locator('tbody tr').allTextContents();
    must(rows.length === 2 && /asked first.*one/.test(rows[0]) && /if that fails.*two/.test(rows[1]), rows.join('\n'));
    await page.locator('#routing summary').first().click();
    must(/no: nothing is sent to it before you decide|no: .*cost/.test(await page.locator('#routing').textContent()), await page.locator('#routing').textContent());
  });
  await step('limits name their source, and what is not known is called unknown', async () => {
    const t = await page.locator('#limits').textContent();
    must(/39 requests of 40 requests left|39 requests of 40/.test(t) && /said by the provider/.test(t) && /set by you, counted here/.test(t) && /unknown/.test(t), t);
  });
  await step('failures are listed by kind', async () => { must(/asked to wait/.test(await page_()) && /no answer in time/.test(await page_()), await page_()); });
  await sizes('usage');
});
