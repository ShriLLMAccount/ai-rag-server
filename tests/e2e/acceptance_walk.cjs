// The journeys A to T of the assignment, in one installation that began as 0.1.0rc8. Each step begins with the letter of its journey; test_acceptance.py checks that
// none is missing. What is prepared with a direct request instead of a click says so. The order is not alphabetical: old data first, what switches things off last.
const fs = require('fs');
const { walk } = require('./walk.cjs');
const { RESTORED, CONTROL, ADA, BEA, VEC, FILES, SPEC } = process.env;
const FACTS = JSON.parse(process.env.FACTS);
const outside = async (url, method = 'GET') => (await fetch(url, { method })).json();
const seen = (server) => outside(`${server}/seen`);
// While the application is dead the page hears nothing, and refusals are part of several journeys.
const EXPECTED = [/ERR_CONNECTION_REFUSED|ERR_CONNECTION_RESET|ERR_EMPTY_RESPONSE|ERR_INCOMPLETE_CHUNKED/, /Failed to load resource/, /HTTP (400|403|409|415|422|429) /, /HTTP 404 GET .*\/git\/status$/, /TypeError: (network error|Failed to fetch)/, /ConnectionError: No connection to AIRAG/, /ApiError/, /skipped entries/];

walk(EXPECTED, async ({ page, step, must, shot, sizes, api, BASE }) => {
  const field = '.composer textarea';
  const text = (sel = '.view') => page.locator(sel).first().innerText();
  const go = async (route) => { await page.goto(`${BASE}/#/${route}`); await page.waitForTimeout(300); };
  const answers = () => page.locator('.msg.assistant .basis').count();
  const ask = async (words) => { const n = await answers(); await page.fill(field, words); await page.click('.composer button:has-text("Send")'); await page.waitForFunction((k) => document.querySelectorAll('.msg.assistant .basis').length > k, n, { timeout: 20000 }); };
  const until = async (what, fn, timeout = 40000) => { const end = Date.now() + timeout; for (;;) { const x = await fn().catch(() => null); if (x) return x; if (Date.now() > end) throw new Error(`waited in vain: ${what}`); await page.waitForTimeout(200); } };
  const provider = (id, name, url, more = {}) => ({ id, kind: 'openai_compatible', display_name: name, locality: 'local', base_url: `${url}/v1`, approved_classifications: ['public', 'private', 'sensitive', 'local_only'], enabled: true, priority: 10,
    config: { models: [{ id: `${id}-model`, context_length: 32768 }], default_model: `${id}-model`, max_retries: 0, ...more } });
  const say = async (name) => page.selectOption('select[aria-label="Provider"]', name);
  /** Presses the first button of every decision until the run has the state, and notes what was asked. */
  const decide = async (id, last) => {
    const asked = [];
    for (let i = 0; i < 12; i++) {
      const run = await until('a decision', async () => { const r = await api('get', `/api/agent/runs/${id}`); return (r.approval || ['COMPLETED', 'BLOCKED', 'FAILED', 'PAUSED'].includes(r.state)) && r; }, 90000);
      if (!run.approval) return { run, asked };
      const button = page.locator('.decision button.primary').first();
      await button.waitFor({ timeout: 20000 });
      const title = await until('the page shows it', async () => { const t = await page.innerText('.decision h3 >> nth=0'); return t !== asked.at(-1) || i > 6 ? t : ''; }, 8000).catch(() => page.innerText('.decision h3 >> nth=0'));
      asked.push(title);
      if (title.startsWith(last)) return { run, asked };
      await button.click();
      await until('the decision is taken', async () => ((await api('get', `/api/agent/runs/${id}`)).approval || {}).id !== run.approval.id, 90000);
      await page.waitForTimeout(500);
    }
    throw new Error(`no end: ${asked}`);
  };

  // --- data of the version before ------------------------------------------------------------------------------------------------
  await step('L an installation of RC8 is upgraded at the first start: conversations, projects and runs are there', async () => {
    const list = await api('get', '/api/conversations');
    must(list.length === FACTS.counts.conversations, `${list.length} conversations`);
    await go(`chat/${FACTS.plain}`);
    await page.waitForSelector('.msg.user:has-text("Hello from the old version")');
    await go(`chat/${FACTS.asked}`);
    await page.waitForSelector('.msg.assistant');
    const status = await api('get', '/api/admin/status');
    must(JSON.stringify(status).includes('0.1.0'), 'the status page answers');
    const projects = (await api('get', '/api/projects')).map((p) => p.id);
    must([FACTS.sample, FACTS.runs.patch.project, FACTS.runs.completed.project].every((p) => projects.includes(p)), 'projects');
  });
  await step('L a run that waited for a person in RC8 goes on in this version, up to the project', async () => {
    const { run, project } = FACTS.runs.patch;
    await go(`agent/run/${run}`);
    const { asked } = await decide(run, 'Apply the result');
    must(asked[0].startsWith('Accept this change'), String(asked));
    for (const box of await page.$$('.decision label.inline input[type=checkbox]')) await box.check();
    await page.click('button:has-text("Apply to the project")');
    await until('applied', async () => (await api('get', `/api/agent/runs/${run}`)).state === 'COMPLETED');
    must((await api('get', `/api/projects/${project}/files/content?path=calc/prices.py`)).content.includes('/ 100'), 'the file of the project');
  });
  await step('L a provider outside that RC8 had approved is not asked until the owner has decided about costs', async () => {
    await go('admin/costs');
    const t = await text();
    must(/Somewhere outside/.test(t) && /not decided|decision|undecided|has not said/i.test(t), t.slice(0, 900));
    const c = await api('post', '/api/conversations', { title: 'to the outside', provider_id: 'outside', classification: 'public' });
    await go(`chat/${c.id}`);
    await page.fill(field, 'Is anybody there?');
    await page.click('.composer button:has-text("Send")');
    await page.waitForSelector('text=/Not answered|was not taken/');
    must(/cost/i.test(await text('.messages')), await text('.messages'));
    await sizes('L-costs-undecided');
  });
  await step('K a backup that RC8 wrote was restored into an empty directory, and this version opens it', async () => {
    const other = await page.context().browser().newPage();
    await other.goto(RESTORED);
    await other.fill('input[name=username]', process.env.AIRAG_E2E_USER);
    await other.fill('input[name=password]', process.env.AIRAG_E2E_PASSWORD);
    await other.click('button[type=submit]');
    await other.waitForSelector('#topbar:not([hidden])');
    await other.goto(`${RESTORED}/#/chat/${FACTS.plain}`);
    await other.waitForSelector('.msg.user:has-text("Hello from the old version")');
    await other.goto(`${RESTORED}/#/code`);
    await other.selectOption('.toolbar select', FACTS.sample);
    await other.click('.tree-item:has-text("docs"), .explorer :text("docs")');
    await other.click('.explorer :text("night.md")');
    await other.waitForFunction(() => [...document.querySelectorAll('textarea')].some((x) => x.value.includes('23:40')));
    await other.close();
  });

  // --- questions -----------------------------------------------------------------------------------------------------------------
  let talk, boats, calc;
  await step('A a general conversation: asked, renamed, and there after a reload', async () => {
    // Prepared with requests: two servers on this computer that answer, and one that only makes embeddings. Adding one by hand is part of provider_walk.cjs.
    await api('put', '/api/providers/ada', provider('ada', 'Ada', ADA));
    await api('put', '/api/providers/bea', provider('bea', 'Bea', BEA));
    await api('put', '/api/providers/vec', provider('vec', 'Vec', VEC));
    await api('put', '/api/providers/box', { ...provider('box', 'Other computer', BEA, { default_model: 'bea-model', models: [{ id: 'bea-model', context_length: 32768 }] }), locality: 'private_remote', approved_classifications: ['public', 'private'] });
    await page.reload();
    await go('chat');
    await page.click('.sidebar button:has-text("New conversation")');
    await page.waitForSelector(field);
    await say('ada');
    await page.waitForTimeout(400);
    await ask('Good morning');
    await ask('And again');
    await page.waitForSelector('.msg.assistant:has-text("this is question number 2 that I see")');
    await page.click('.chat-header .conv-title');
    await page.fill('.modal input', 'Morning talk');
    await page.click('.modal button.primary');
    await page.waitForSelector('.conv-title >> text=Morning talk');
    talk = (await api('get', '/api/conversations')).find((c) => c.title === 'Morning talk').id;
    await page.reload();
    await page.waitForSelector('.msg.user:has-text("Good morning")');
    must(await page.locator('.msg').count() === 4, 'four messages');
  });
  await step('H another provider goes on with the same conversation and sees all of it', async () => {
    const before = (await seen(BEA)).chats;
    await say('bea');
    await page.waitForTimeout(400);
    await ask('Who are you now?');
    await page.waitForSelector('.msg.assistant:has-text("This is bea, and this is question number 3")');
    const s = await seen(BEA);
    must(s.chats === before + 1 && s.text.includes('Good morning') && s.text.includes('This is ada'), 'the history went along');
    must(await page.locator('.msg.assistant:has-text("This is ada")').count() === 2, 'the answers of the first one stay');
    await sizes('H-conversation', '.msg.assistant');
  });
  await step('N embeddings come from one server and answers from another', async () => {
    await go('admin/embeddings');
    const form = page.locator('section.card:has(h3:has-text("Choose"))');
    await form.locator('label:has-text("How documents are found") select').selectOption('provider');
    await form.locator('label:has-text("Provider") select').selectOption('vec');
    await form.locator('label:has-text("Embedding model") input').fill('vec-model');
    await form.locator('button:has-text("Try it and show")').click();
    await form.locator('.badge:has-text("Embeddings verified")').waitFor();
    await form.locator('button:has-text("Use it from now on")').click();
    await until('the choice is stored', async () => (await api('get', '/api/admin/embedding')).choice.provider === 'vec');
  });
  await step('B documents are uploaded, and the answer cites the right one', async () => {
    await go('documents');
    await page.click('button:has-text("New project")');
    await page.fill('.modal input', 'Boats');
    await page.keyboard.press('Enter');
    await page.waitForSelector('text=No document has been read yet');
    await page.setInputFiles('.drop-zone input', ['boats.md', 'crew.docx'].map((f) => `${FILES}/${f}`));
    await page.waitForFunction(() => document.querySelectorAll('ul.doc-list > li').length === 2 && !/waiting/.test(document.querySelector('ul.doc-list').textContent));
    boats = (await api('get', '/api/projects')).find((p) => p.name === 'Boats').id;
    const c = await api('post', '/api/conversations', { title: 'Boats', project_id: boats, provider_id: 'ada', settings: { grounding: 'strict' } });
    await go(`chat/${c.id}`);
    await ask('How many passengers does the Heron take?');
    await page.waitForSelector('.msg.assistant:has-text("The Heron has room for 12 passengers")');
    await page.click('.msg.assistant .cite, .msg.assistant sup');
    await page.waitForSelector('.sources:has-text("boats.md")');
    await sizes('B-citation', '.sources');
  });
  await step('N the server for answers was never asked for embeddings, and the other one never for an answer', async () => {
    const [a, v] = [await seen(ADA), await seen(VEC)];
    must(a.embedded === 0 && v.embedded > 0 && v.chats === 0, JSON.stringify({ a: a.embedded, v: [v.embedded, v.chats] }));
  });

  // --- development ---------------------------------------------------------------------------------------------------------------
  await step('C a project is imported from a ZIP file and can be looked through', async () => {
    await go('code');
    await page.click('.toolbar button:has-text("New project")');
    await page.fill('.modal input', 'Calc');
    await page.click('.modal button.primary');
    await page.waitForSelector('.toolbar select option:checked:has-text("Calc")', { state: 'attached' });
    await page.setInputFiles('.explorer input[accept^=".zip"]', `${FILES}/hostile.zip`);
    await page.click('.modal button:has-text("Import, keep existing files")');
    await page.waitForSelector('.toast.error:has-text("path traversal")');
    must((await text('.explorer')).includes('Empty workspace'), 'nothing of it was written');
    await page.setInputFiles('.explorer input[accept^=".zip"]', `${FILES}/calc.zip`);
    await page.click('.modal button:has-text("Import, keep existing files")');
    await page.waitForSelector('.toast:has-text("Imported 4 file(s); skipped 0")');
    calc = (await api('get', '/api/projects')).find((p) => p.name === 'Calc').id;
    await page.keyboard.press('Control+p');
    await page.keyboard.type('prices');
    await page.click('.explorer :text("calc/prices.py")');
    await page.waitForFunction(() => [...document.querySelectorAll('textarea')].some((x) => x.value.includes('def discounted')));
    await page.click('.side-panel .tabs button:has-text("Search")');
    // The answer to this click, not only the message: the one about the documents of the step before can still be on the page.
    const updated = page.waitForResponse((r) => /\/index\?/.test(r.url()) && r.request().method() === 'POST', { timeout: 15000 });
    await page.click('.side-panel button:has-text("Update index")');
    await updated;
    await page.waitForSelector('.toast.ok:has-text("Index updated")');
    await page.fill('.side-panel input[aria-label="Search"]', 'total');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.side-panel .source');
    await sizes('C-project');
  });
  await step('D a file is edited, the difference is shown, and it is taken back', async () => {
    await page.click('.side-panel .tabs button:has-text("Git")');
    await page.click('button:has-text("Initialize repository")');
    await page.waitForSelector('.side-panel input[placeholder*="ommit"], .side-panel textarea[placeholder*="ommit"]');
    await page.fill('.side-panel input[placeholder*="ommit"], .side-panel textarea[placeholder*="ommit"]', 'as imported');
    await page.click('.side-panel button:has-text("Commit")');
    await page.waitForSelector('.commits:has-text("as imported")');
    const editor = page.locator('.editor-wrap textarea').first();
    await editor.click();
    await page.keyboard.press('Control+End');
    await page.keyboard.type('\nUNFINISHED = True\n');
    await page.keyboard.press('Control+s');
    await until('saved', async () => (await api('get', `/api/projects/${calc}/files/content?path=calc/prices.py`)).content.includes('UNFINISHED'));
    await page.click('.side-panel .tabs button:has-text("Git")');
    await page.click('.side-panel button:has-text("Show diff")');
    await page.waitForSelector('.side-panel .d-add:has-text("UNFINISHED = True")');
    await sizes('D-diff', '.side-panel .d-add');
    // The way back is a proposal like any other: shown as a difference, taken by a person, and taken back again.
    const was = (await api('get', `/api/projects/${calc}/files/content?path=calc/prices.py`)).content;
    const patch = await api('post', `/api/projects/${calc}/patches`, { title: 'Remove the line', edits: { 'calc/prices.py': was.replace('\nUNFINISHED = True\n', '') } });
    const patches = async () => (await api('get', `/api/projects/${calc}/patches`)).find((x) => x.id === patch.id);
    await page.reload();
    await page.waitForSelector('.side-panel .tabs');
    await page.click('.side-panel .tabs button:has-text("Patches")');
    await page.click('.side-panel button.link:has-text("Remove the line"), .side-panel a:has-text("Remove the line")');
    await page.click('.side-panel button:has-text("Approve & apply")');
    await page.click('.modal button.primary');
    await until('applied', async () => (await patches()).status === 'applied');
    must(!(await api('get', `/api/projects/${calc}/files/content?path=calc/prices.py`)).content.includes('UNFINISHED'), 'the line is gone');
    await page.locator('.side-panel button:has-text("Revert")').first().click();
    await page.locator('.modal button:has-text("Revert")').click();
    await until('reverted', async () => (await patches()).status === 'reverted');
    must((await api('get', `/api/projects/${calc}/files/content?path=calc/prices.py`)).content === was, 'exactly as before');
    await api('put', `/api/projects/${calc}/files/content`, { path: 'calc/prices.py', content: was.replace('\nUNFINISHED = True\n', '') });
  });
  let run;
  await step('E a specification is imported, and a plan is made from it', async () => {
    await go('agent/specs');
    await page.click('a:has-text("Import a specification")');
    await page.selectOption('select[aria-label=Project]', calc);
    await page.fill('textarea[aria-label=Specification]', SPEC);
    await page.waitForSelector('h4:has-text("2. Milestone 2: Totals")');
    await page.click('button:has-text("Keep this specification")');
    await page.waitForSelector('h2:has-text("Price service")');
    await page.locator('details.milestone').first().locator('button:has-text("Prepare a run")').click();
    await page.waitForSelector('.info-box:has-text("carries out the milestone")');
    await page.locator('select[aria-label=Provider]').first().selectOption('ada');
    await page.click('form button:has-text("Start")');
    await page.waitForSelector('.decision h3:has-text("Is this the right plan?")', { timeout: 30000 });
    run = (await api('get', '/api/agent/runs')).find((r) => r.project_id === calc).id;
    must((await api('get', `/api/projects/${calc}/files/content?path=calc/prices.py`)).content.includes('price - percent'), 'nothing was changed yet');
    await sizes('E-plan', '.decision');
  });
  await step('F each proposed change is shown and decided, tests run in the sandbox, and the result names its evidence', async () => {
    const { asked } = await decide(run, 'Apply the result');
    must(['Is this the right plan', 'Do these tests say', 'Accept this change'].every((x, i) => (asked[i] || '').startsWith(x)), String(asked));
    must(/4 of 5|requirement/.test(await text('.run-panel, .view')), 'requirements are counted');
    await page.waitForSelector('.decision .d-add:has-text("percent / 100")');
    must((await api('get', `/api/projects/${calc}/files/content?path=calc/prices.py`)).content.includes('price - percent\n'), 'the project is untouched until the end');
    await sizes('F-evidence', '.decision');
    for (const box of await page.$$('.decision label.inline input[type=checkbox]')) await box.check();
    await page.click('button:has-text("Apply to the project")');
    await until('applied', async () => (await api('get', `/api/agent/runs/${run}`)).state === 'COMPLETED');
    must((await api('get', `/api/projects/${calc}/files/content?path=calc/prices.py`)).content.includes('percent / 100'), 'written into the project');
  });
  await step('G two providers review independently, then judge the findings of each other', async () => {
    await api('put', `/api/projects/${calc}/files/content`, { path: 'app.py', content: 'import sqlite3\n\n\ndef total(prices, count):\n    return sum(prices) / count\n\n\ndef find(db, name):\n    return db.execute("SELECT * FROM users WHERE name = \'" + name + "\'")\n' });
    await go('reviews/new');
    await page.selectOption('label:has-text("Project") select', calc);
    await page.fill('textarea[placeholder^="One path per line"]', 'app.py');
    const reviewer = (n) => page.locator('fieldset.reviewer').nth(n);
    await reviewer(2).locator('button:has-text("Remove")').click();
    await reviewer(0).locator('select[aria-label=Provider]').selectOption('ada');
    await reviewer(1).locator('select[aria-label=Provider]').selectOption('bea');
    await page.locator('label:has-text("Summary of the findings") select[aria-label=Provider]').selectOption('');
    await page.click('button:has-text("Check and start")');
    await page.click('.modal button:has-text("Start review")');
    await page.waitForSelector('.page > .row .badge:has-text("completed")', { timeout: 30000 });
    const row = (t) => page.locator('details.finding-row', { hasText: t });
    must(await page.locator('details.finding-row').count() === 3, `${await page.locator('details.finding-row').count()} findings`);
    must(/quoted text does not exist/.test(await row('Password').textContent()) && /disputed by 1/.test(await row('Password').textContent()), 'the invented one');
    must(/confirmed by 1 other model/.test(await row('SQL injection').textContent()), 'the one that was confirmed');
    must(!/proof|proven/i.test(await row('Division by zero').textContent()), 'two that agree are no proof');
    await sizes('G-review');
  });

  // --- interruptions -------------------------------------------------------------------------------------------------------------
  let broken;
  await step('I the application is killed while a model works: the run says so, and goes on when a person says so', async () => {
    const spec = { request: '`discounted(50, 10)` returns `45`.\n\nA percentage above 100 raises `ValueError`.', kind: 'bugfix', test_command: 'python -m pytest -q -p no:cacheprovider', roles: { default: { provider_id: 'box' } }, acceptance_tests: 'auto', plan: 'auto' };
    const p = await api('post', '/api/projects', { name: 'Interrupted', classification: 'private' });
    for (const f of ['calc/__init__.py', 'tests/test_prices.py']) await api('put', `/api/projects/${p.id}/files/content`, { path: f, content: (await api('get', `/api/projects/${FACTS.runs.patch.project}/files/content?path=${f}`)).content });
    await api('put', `/api/projects/${p.id}/files/content`, { path: 'calc/prices.py', content: '"""Prices with discount."""\n\n\ndef discounted(price, percent):\n    """Price after a discount in percent."""\n    return price - percent\n\n\ndef total(prices):\n    return sum(prices)\n' });
    broken = (await api('post', `/api/projects/${p.id}/agent/runs`, spec)).id;
    await go(`agent/run/${broken}`);
    await page.waitForSelector('.decision h3:has-text("Is this the right plan?")', { timeout: 30000 });
    await outside(`${BEA}/mode/hold`, 'POST');
    const asked = (await seen(BEA)).chats;
    await page.click('.decision button.primary');
    await until('the model has the request', async () => (await seen(BEA)).chats === asked + 1);
    await outside(`${CONTROL}/kill`, 'POST');
    await outside(`${BEA}/mode/normal`, 'POST');
    await outside(`${CONTROL}/start`, 'POST');
    await page.goto(`${BASE}/#/agent/run/${broken}`);
    await page.reload();
    await page.waitForSelector('.decision:has-text("restarted")', { timeout: 20000 });
    must((await seen(BEA)).chats === asked + 1, 'the request was not repeated by itself');
    await sizes('I-interrupted', '.decision');
    await page.click('.decision button:has-text("Continue")');
    const { asked: titles } = await decide(broken, 'Apply the result');
    must(titles.at(-1).startsWith('Apply the result'), String(titles));
  });
  await step('J after a kill and a new start everything is as it was: talk, sources, choice of providers, runs, session', async () => {
    const before = { c: await api('get', `/api/conversations/${talk}`), r: await api('get', `/api/agent/runs/${broken}`), e: await api('get', '/api/admin/embedding') };
    await outside(`${CONTROL}/kill`, 'POST');
    await outside(`${CONTROL}/start`, 'POST');
    await page.goto(`${BASE}/#/chat/${talk}`);
    await page.reload();
    await page.waitForSelector('.msg.assistant:has-text("question number 3")');
    const after = { c: await api('get', `/api/conversations/${talk}`), r: await api('get', `/api/agent/runs/${broken}`), e: await api('get', '/api/admin/embedding') };
    must(JSON.stringify(before.c.messages) === JSON.stringify(after.c.messages), 'messages');
    must(before.r.state === after.r.state && before.r.approval.id === after.r.approval.id, 'the run waits at the same place');
    must(JSON.stringify(before.e) === JSON.stringify(after.e), 'the embedding model');
    must(await page.inputValue('select[aria-label="Provider"]') === 'bea', 'the provider of the conversation');
  });

  // --- research and evaluation ---------------------------------------------------------------------------------------------------
  await step('M an excerpt from the web is entered by hand, and the answer shows it as a source of its own kind', async () => {
    const c = await api('post', '/api/conversations', { title: 'Falcons', provider_id: 'ada', classification: 'public' });
    await go(`chat/${c.id}`);
    await page.fill(field, 'How fast is a falcon?');
    await page.click('button:has-text("From the web")');
    const dialog = page.locator('.modal').first();
    const own = dialog.locator('details:has(> summary:has-text("Enter an excerpt yourself"))');
    if (await own.getAttribute('open') === null) await own.locator('summary').click();
    await dialog.locator('label:has-text("Title") input').fill('Notes about falcons');
    await dialog.locator('label:has-text("Address of the page") input').fill('https://falcons.example.invalid/speed');
    await dialog.locator('label:has-text("Text") textarea').first().fill('A falcon was measured at 389 km/h in a dive.');
    await dialog.locator('button:has-text("Add, and use it")').click();
    await dialog.locator('.excerpt').first().waitFor();
    await dialog.locator('.modal-actions button:has-text("Close")').click();
    await page.click('.composer button:has-text("Send")');
    await page.waitForSelector('.msg.assistant .basis:has-text("1 excerpt from the web")', { timeout: 15000 });
    await page.click('.msg.assistant .basis button');
    const t = await text('.sources');
    must(t.includes('copied out of the page by you') && t.includes('falcons.example.invalid'), t);
    must(/found in the web excerpts|every statement|Confirmed/i.test(await text('.msg.assistant')), await text('.msg.assistant'));
    await sizes('M-research', '.sources');
  });
  const evaluated = async () => { await page.waitForSelector('h1 .badge:has-text("completed"), .page .badge:has-text("completed")', { timeout: 120000 }); };
  await step('O the evaluation of the application runs twice and gives the same', async () => {
    const ids = [];
    for (let i = 0; i < 2; i++) {
      await go('evaluation');
      await page.click('button:has-text("Test the application")');
      await page.selectOption('.modal select', '1');
      await page.click('.modal button:has-text("Start")');
      await evaluated();
      ids.push(page.url().split('/').pop());
    }
    const prints = async (id) => (await api('get', `/api/evaluations/${id}`)).items.map((i) => `${i.case_id} ${i.outcome} ${i.result.fingerprint}`).sort();
    const [a, b] = [await prints(ids[0]), await prints(ids[1])];
    must(ids[0] !== ids[1] && a.length === 29 && a.every((x, i) => x === b[i] && / passed \w{8}/.test(x)), a.filter((x, i) => x !== b[i]).concat(a.slice(0, 2)).join('; '));
    await go('evaluation');
    await page.selectOption('select[aria-label=Kind]', 'application').catch(() => {});
    await page.locator('article.task input[type=checkbox]').nth(0).check();
    await page.locator('article.task input[type=checkbox]').nth(1).check();
    await page.click('button:has-text("Compare two")');
    await page.waitForSelector('h1:has-text("Comparison")');
    await sizes('O-compare');
  });
  await step('P two reports about models stand beside each other, with what got better and worse', async () => {
    for (const who of ['ada', 'bea']) {
      await go('evaluation/new');
      await page.selectOption('form label:has-text("Data set") select', 'harbour-development');
      await page.selectOption('form label:has-text("Provider") select', who);
      await page.selectOption('form label:has-text("How strictly") select', 'assisted');
      await page.click('button:has-text("Show what would be sent")');
      await page.click('section[aria-label=Preview] button:has-text("Start")');
      await evaluated();
    }
    await go('evaluation');
    await page.selectOption('select[aria-label=Kind]', 'quality');
    await page.locator('article.task input[type=checkbox]').nth(0).check();
    await page.locator('article.task input[type=checkbox]').nth(1).check();
    await page.click('button:has-text("Compare two")');
    await page.waitForSelector('h1:has-text("Comparison")');
    const t = await text('.page');
    must(/(Worse|Better) than before \([1-9]\d*\)/.test(t) && /ada/i.test(t) && /bea/i.test(t), t.slice(0, 600));
    await sizes('P-compare');
  });

  // --- what is refused -----------------------------------------------------------------------------------------------------------
  await step('Q a provider whose quota is used up is told with the time to wait; the text stays and nobody else is asked', async () => {
    await go(`chat/${talk}`);
    await say('ada');
    await page.waitForTimeout(400);
    await outside(`${ADA}/mode/quota`, 'POST');
    const [a, b] = [(await seen(ADA)).chats, (await seen(BEA)).chats];
    await page.fill(field, 'One more question');
    await page.click('.composer button:has-text("Send")');
    await page.waitForSelector('.msg.assistant:has-text("rate limited")', { timeout: 15000 });
    await page.waitForSelector('.chat-header:has-text("asked to wait: about 60 minutes")');
    must((await text('.chat-header')).includes('no other provider is used instead') && (await text('.messages')).includes('One more question'), await text('.chat-header'));
    must((await seen(ADA)).chats === a + 1 && (await seen(BEA)).chats === b, 'one request, and none to the other');
    await sizes('Q-quota');
    await outside(`${ADA}/mode/normal`, 'POST');
  });
  await step('R what is not supported is refused with the reason', async () => {
    await go('documents');
    await page.selectOption('select[aria-label="Project"]', boats);
    await page.waitForSelector('ul.doc-list > li');
    await page.setInputFiles('.drop-zone input', [`${FILES}/tool.exe`]);
    await until('the program is listed as not read or refused', async () => /tool\.exe/.test(await page.innerText('body')) && /not read|cannot be read|not supported|program/i.test(await page.innerText('body')));
    await shot('R-refused-file');
    const refused = await api('put', `/api/projects/${calc}/files/content`, { path: '../../etc/evil', content: 'x' }).then(() => 'accepted', (e) => String(e));
    must(!/accepted/.test(refused), 'a path that leaves the project');
    const command = await api('post', `/api/projects/${calc}/executions`, { command: 'ls /', image: 'somebody/else:latest' }).then(() => 'accepted', (e) => String(e));
    must(!/accepted/.test(command), `another image: ${command}`);
  });
  await step('S everything outside is switched off: the provider there is refused before a request, the one here goes on', async () => {
    await go('admin/costs');
    await page.selectOption('select[aria-label="Where AIRAG may connect to"]', 'this_computer');
    await page.waitForSelector('.toast.ok:has-text("Changed")');
    const far = await api('post', '/api/conversations', { title: 'outside again', provider_id: 'outside', classification: 'public' });
    await go(`chat/${far.id}`);
    await page.fill(field, 'Hello out there');
    await page.click('.composer button:has-text("Send")');
    await page.waitForSelector('text=/Not answered|was not taken/');
    must(/offline/i.test(await text('.messages')), await text('.messages'));
    await sizes('S-offline');
    await go(`chat/${talk}`);
    await say('bea');
    await page.waitForTimeout(400);
    await ask('Do you still work?');
    await page.waitForSelector('.msg.assistant:has-text("This is bea")');
  });
  await step('T permission is taken from a provider in the middle of a run: it gets nothing more', async () => {
    const p = await api('post', '/api/projects', { name: 'Revoked', classification: 'private' });
    for (const f of ['calc/__init__.py', 'calc/prices.py', 'tests/test_prices.py']) await api('put', `/api/projects/${p.id}/files/content`, { path: f, content: (await api('get', `/api/projects/${FACTS.runs.patch.project}/files/content?path=${f}`)).content.replace('price - price * percent / 100', 'price - percent') });
    const id = (await api('post', `/api/projects/${p.id}/agent/runs`, { request: '`discounted(50, 10)` returns `45`.\n\nA percentage above 100 raises `ValueError`.', kind: 'bugfix', test_command: 'python -m pytest -q', roles: { default: { provider_id: 'bea' } }, acceptance_tests: 'auto', plan: 'auto' })).id;
    await go(`agent/run/${id}`);
    await page.click('.decision button.primary');
    await page.waitForSelector('.decision h3:has-text("Do these tests say")', { timeout: 40000 });
    const asked = (await seen(BEA)).chats;
    await go('admin/providers');
    await page.click('section[data-provider="bea"] button:has-text("Edit")');
    await page.locator('.modal fieldset label:has-text("private") input').first().uncheck();
    await page.click('.modal button:has-text("Save")');
    await until('stored', async () => !(await api('get', '/api/providers')).find((x) => x.id === 'bea').approved_classifications.includes('private'));
    await go(`agent/run/${id}`);
    await page.click('.decision button.primary');
    const end = await until('it stops', async () => { const r = await api('get', `/api/agent/runs/${id}`); return ['BLOCKED', 'PAUSED', 'FAILED'].includes(r.state) && r; }, 60000);
    must((await seen(BEA)).chats === asked, 'nothing was sent after the permission was gone');
    await page.waitForSelector('.decision h3:has-text("The run stopped"), .decision h3:has-text("Paused")');
    must(/private|approved|permission/i.test(await text('.decision')), await text('.decision'));
    must(end.state !== 'COMPLETED', end.state);
    await sizes('T-revoked', '.decision');
  });
});
