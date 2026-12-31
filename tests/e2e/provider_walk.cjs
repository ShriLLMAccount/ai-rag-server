// From an empty installation to answers with sources: provider, embedding model, sample project, faults, change of provider, a job by hand.
// Driven by tests/e2e/test_browser.py. Env: BASE, AIRAG_E2E_USER, AIRAG_E2E_PASSWORD, OUT, MODEL_SERVER (tests/fixtures/model_server.py),
// PYTHON, BATCH_RUNNER (workers/common/airag_batch.py). The model server gives prepared answers: no model runs here.
const { chromium } = require('playwright');
const { spawnSync } = require('child_process');
const { inside, contrast } = require('./looks.cjs');
const { BASE, OUT, MODEL_SERVER } = process.env;
const EXPECTED = [/ApiError: no approved provider is available/, /ConnectionError: No connection to AIRAG/, /net::ERR_FAILED/, /HTTP 409 POST .*\/messages$/, /HTTP (409|410) GET .*\/batch\/jobs\/\w+\/file$/, /ApiError: (the data of this job is|job is cancelled)/, /Failed to load resource: .* (400|409|410)/, /HTTP 401 GET .*\/api\/auth\/me$/, /HTTP 404 GET .*\/git\/status$/, /Failed to load resource: .* (401|404)/];
(async () => {
  let failures = 0;
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] }); // no outside service
  const problems = [];
  const open = async (options) => {
    const page = await (await browser.newContext({ acceptDownloads: true, ...options })).newPage();
    page.setDefaultTimeout(12000);
    page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') problems.push(`console.${m.type()}: ${m.text()}`); });
    page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
    page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
    await page.goto(BASE + '/');
    await page.fill('input[name=username]', process.env.AIRAG_E2E_USER);
    await page.fill('input[name=password]', process.env.AIRAG_E2E_PASSWORD);
    await page.click('button[type=submit]');
    await page.waitForSelector('#topbar:not([hidden])');
    return page;
  };
  let page;
  const step = async (name, fn) => {
    try { await fn(); console.log('OK  ', name); } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n').slice(0, 4).join(' '));
      await page.screenshot({ path: `${OUT}/fail-${name.replace(/\W+/g, '_')}.png`, fullPage: true }).catch(() => {});
      await page.evaluate(() => document.getElementById('modal-root').replaceChildren()).catch(() => {});
    }
  };
  const model = async (path, method = 'GET') => (await fetch(MODEL_SERVER + path, { method })).json();
  const must = (ok, text) => { if (!ok) throw new Error(text); };
  const card = (id) => `section[data-provider="${id}"]`;
  const admin = async (tab) => { await page.goto(`${BASE}/#/admin/${tab}`); await page.waitForSelector(`.tab-link.active[href="#/admin/${tab}"]`); await page.waitForSelector('.page > *'); };
  const search = async () => { await page.goto(BASE + '/#/code'); await page.click('.side-panel .tabs button:has-text("Search")'); await page.waitForSelector('button:has-text("Update index")'); };
  const answered = async (n) => { await page.waitForSelector(`.msg.assistant >> nth=${n - 1}`); await page.waitForSelector('.composer button.danger', { state: 'hidden' }); };
  const ask = async (text) => {
    const n = await page.locator('.msg.assistant').count();
    await page.fill('.composer textarea', text);
    await page.keyboard.press('Enter');
    await answered(n + 1);
    await page.waitForSelector(`.msg.assistant[data-id]:not([data-id=pending]) >> nth=${n}`);
  };

  page = await open({ viewport: { width: 1400, height: 900 }, colorScheme: 'light' });
  await step('a new installation offers the sample project', async () => {
    await page.goto(BASE + '/#/code');
    await page.click('button:has-text("Create the sample project")');
    await page.waitForSelector('.modal h2:has-text("The sample project is ready")');
    must(await page.locator('.modal li').count() === 9, 'nine questions are expected');
    await page.click('.modal button:has-text("Close")');
    await search();
    await page.waitForSelector('.side-panel :text("Found by keywords and similar words")');
  });
  await step('its questions can be read again, and there is still only one', async () => {
    await page.click('.toolbar button:has-text("Sample project")');
    await page.waitForSelector('.modal h2:has-text("The sample project is ready")');
    must(await page.locator('.modal li').count() === 9, 'nine questions are expected');
    await page.click('.modal button:has-text("Close")');
    must(await page.locator('.toolbar select option').count() === 1, 'a second sample project was made');
  });

  await step('a key that is typed in by mistake is not sent', async () => {
    await admin('providers');
    await page.click('button:has-text("Add provider")');
    await page.selectOption('.modal select >> nth=0', { label: 'OpenRouter, free models only' });
    must(await page.inputValue('.modal input[placeholder="AIRAG_KEY_EXAMPLE"]') === 'AIRAG_KEY_OPENROUTER', 'the name of the key is not filled in');
    must((await page.$$eval('.modal fieldset input:checked', (e) => e.length)) === 1, 'a cloud provider starts with public data only');
    must(await page.isDisabled('.modal fieldset label:has-text("local_only") input'), 'local_only can be chosen for a cloud provider');
    let sent = false;
    page.on('request', (r) => { if (r.method() === 'PUT' && r.url().includes('/api/providers/')) sent = true; });
    await page.fill('.modal input[placeholder="AIRAG_KEY_EXAMPLE"]', 'sk-or-made-up-0000');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.toast:has-text("not the name of a variable")');
    must(!sent, 'it was sent to the server');
    await page.fill('.modal input[placeholder="AIRAG_KEY_EXAMPLE"]', 'AIRAG_KEY_OPENROUTER');
    await page.mouse.click(5, 5); // beside the dialog
    await page.waitForSelector('.modal h2:has-text("Discard your text?")');
    await page.locator('.modal-overlay').last().locator('button:has-text("Go back")').click();
    must(await page.inputValue('.modal input[placeholder="AIRAG_KEY_EXAMPLE"]') === 'AIRAG_KEY_OPENROUTER', 'what was typed is gone');
    await page.keyboard.press('Escape');
    await page.click('.modal button:has-text("Discard")');
    await page.waitForSelector('.modal', { state: 'detached' });
  });

  await step('add a server on this computer and see a real request succeed', async () => {
    await admin('providers');
    await page.click('button:has-text("Add provider")');
    await page.selectOption('.modal select >> nth=0', { label: 'llama.cpp on this computer' });
    must((await page.inputValue('.modal label:has-text("Address") input')).endsWith(':9931/v1'), 'wrong address suggested');
    await page.waitForSelector('.modal .info-box:has-text("--cache-ram")');
    await page.fill('.modal label:has-text("Address") input', MODEL_SERVER + '/v1');
    await page.fill('.modal label:has-text("Name") input', 'Laptop');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.modal h2:has-text("Test Laptop")');
    await page.click('.modal button:has-text("Run test")');
    await page.waitForSelector('.modal .badge.ok:has-text("Generation verified")');
    await page.click('.modal button:has-text("Use small-chat")');
    await page.waitForSelector('.modal :text("Conversations use small-chat from now on")');
    await page.click('.modal button:has-text("Run test")');
    await page.waitForSelector('.modal :text("Conversations use small-chat from now on")', { state: 'detached' });
    await page.waitForSelector('.modal .badge.ok:has-text("Generation verified")');
    must(!(await page.$('.modal button:has-text("Use small-chat")')), 'the dialog has forgotten the choice');
    await page.click('.modal button:has-text("Close")');
    await page.waitForSelector(`${card('llama-cpp')} .badge.ok`);
    for (const t of ['Reachable: yes', 'Generation verified: yes', 'Embeddings verified: not checked']) await page.waitForSelector(`${card('llama-cpp')} .levels li:has-text("${t}")`);
    await page.click(`${card('llama-cpp')} summary`);
    await page.waitForSelector(`${card('llama-cpp')} tr:has-text("Chat"):has-text("tested")`);
    await page.waitForSelector(`${card('llama-cpp')} tr:has-text("Tool calls"):not(:has-text("not implemented"))`);
  });
  await step('a dialog does not outlive its page', async () => {
    await page.goto(BASE + '/#/chat');
    await page.waitForSelector('.conv-list');
    await admin('providers');
    await page.click(`${card('llama-cpp')} button:has-text("Test")`);
    await page.click('.modal button:has-text("Run test")');
    await page.waitForSelector('.modal .badge.ok:has-text("Generation verified")');
    await page.goBack();
    await page.waitForSelector('.conv-list');
    must(!(await page.$('.modal')), 'the dialog is still there');
    await page.waitForTimeout(300);
    must(!(await page.$('.tab-link')) && page.url().endsWith('#/chat'), 'the administration is drawn over the chat');
    await admin('providers');
  });
  await step('the keyboard stays in a dialog', async () => {
    await page.click('button:has-text("Add provider")');
    await page.waitForSelector('.modal');
    for (let i = 0; i < 40; i++) {
      await page.keyboard.press(i % 3 ? 'Tab' : 'Shift+Tab');
      must(await page.evaluate(() => Boolean(document.activeElement.closest('.modal'))), `left after ${i + 1} steps`);
    }
    for (let i = 0; i < 30; i++) await page.keyboard.press('Tab');
    must(await page.evaluate(() => Boolean(document.activeElement.closest('.modal'))), 'left');
    await page.keyboard.press('Escape');
    must(!(await page.$('.modal')), 'Escape does not close it');
  });
  await step('a second server of the same kind is added beside the first', async () => {
    await page.click('button:has-text("Add provider")');
    await page.selectOption('.modal select >> nth=0', { label: 'Notebook (Kaggle, Colab), by hand' });
    must(await page.inputValue('.modal label:has-text("Model") input >> nth=0') === 'smollm2-1.7b-q4', 'no model that the notebooks know');
    await page.selectOption('.modal select >> nth=0', { label: 'Google AI Studio (Gemini)' });
    must(await page.inputValue('.modal label:has-text("Model") input >> nth=0') === '', 'the model of the other choice is still there');
    await page.selectOption('.modal select >> nth=0', { label: 'llama.cpp on this computer' });
    await page.fill('.modal label:has-text("Address") input', MODEL_SERVER + '/v1');
    await page.fill('.modal label:has-text("Its context") input', '4096');
    await page.click('.modal button:has-text("Save")');
    await page.click('.modal button:has-text("Run test")');
    await page.click('.modal button:has-text("Use small-chat")');
    await page.waitForSelector('.modal :text("Conversations use small-chat from now on")');
    await page.click('.modal button:has-text("Close")');
    await page.waitForSelector(card('llama-cpp-2'));
    await page.waitForSelector(`${card('llama-cpp')} h3:has-text("Laptop")`);
    const cfg = await page.evaluate(async () => (await (await fetch('/api/providers')).json()).find((p) => p.id === 'llama-cpp-2').config);
    must(JSON.stringify(cfg.models) === '[{"context_length":4096,"id":"small-chat"}]', `the context that was typed in is lost: ${JSON.stringify(cfg.models)}`);
  });
  await step('settings of a model that have no field are kept', async () => {
    const cfg = async () => page.evaluate(async () => (await (await fetch('/api/providers')).json()).find((p) => p.id === 'llama-cpp-2').config.models);
    const save = async (json) => {
      await page.click(`${card('llama-cpp-2')} button:has-text("Edit")`);
      if (json) { await page.click('.modal summary:has-text("More settings")'); await page.fill('.modal textarea', json); }
      await page.click('.modal button:has-text("Save")');
      await page.waitForSelector('.modal', { state: 'detached' });
    };
    await save('{"models": [{"id": "small-chat", "vision": true, "omit_params": ["top_p"]}, {"id": "other", "vision": true}]}');
    const want = JSON.stringify([{ context_length: 4096, id: 'small-chat', omit_params: ['top_p'], vision: true }, { id: 'other', vision: true }]);
    must(JSON.stringify(await cfg()) === want, `saved as ${JSON.stringify(await cfg())}`);
    await save('');
    must(JSON.stringify(await cfg()) === want, `changed by saving again: ${JSON.stringify(await cfg())}`);
  });
  await step('a new address is no reason to send the key there without a word', async () => {
    await page.click(`${card('box')} button:has-text("Edit")`);
    await page.fill('.modal input[placeholder="AIRAG_KEY_EXAMPLE"]', 'AIRAG_KEY_BOX');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.modal', { state: 'detached' });
    await page.click(`${card('box')} button:has-text("Edit")`);
    await page.fill('.modal label:has-text("Address") input', 'http://127.0.0.2:9/v1');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.modal h2:has-text("May such data leave this computer?")');
    await page.click('.modal button:has-text("I understand")');
    await page.waitForSelector('.modal h2:has-text("Send the key to the new address?")');
    await page.waitForSelector('.modal :text("sent to 127.0.0.2:9")');
    await page.locator('.modal-overlay').last().locator('button:has-text("Go back")').click();
    await page.fill('.modal input[placeholder="AIRAG_KEY_EXAMPLE"]', '');
    await page.fill('.modal label:has-text("Address") input', MODEL_SERVER + '/v1');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.modal', { state: 'detached' });
  });
  await step('a provider without a choice from the list gets its ID from its name; a notebook asks too', async () => {
    await page.click('button:has-text("Add provider")');
    await page.fill('.modal label:has-text("Name") input', 'My Notebook 7');
    await page.click('.modal summary:has-text("More settings")');
    await page.selectOption('.modal label:has-text("Kind") select', 'batch_export');
    await page.fill('.modal label:has-text("Model") input >> nth=0', 'smollm2-1.7b-q4');
    await page.check('.modal fieldset label:has-text("private") input');
    must(await page.isDisabled('.modal fieldset label:has-text("local_only") input'), 'local_only can be chosen for a notebook');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.modal h2:has-text("May such data leave this computer?")');
    await page.waitForSelector('.modal :text("in a notebook")');
    await page.click('.modal button:has-text("I understand")');
    await page.waitForSelector(card('my-notebook-7'));
    await page.waitForSelector('.toast:has-text("Choose it as the provider of a conversation")');
    await page.click('button:has-text("Add provider")');
    await page.fill('.modal label:has-text("Name") input', 'My workers');
    await page.click('.modal summary:has-text("More settings")');
    await page.selectOption('.modal label:has-text("Kind") select', 'worker_pool');
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.toast:has-text("once a worker is enrolled")');
    await page.waitForSelector(card('my-workers'));
    await page.click(`${card('my-notebook-7')} button:has-text("Edit")`);
    await page.click('.modal button:has-text("Save")');
    await page.waitForSelector('.modal', { state: 'detached' });
    for (const id of ['my-notebook-7', 'my-workers', 'llama-cpp-2']) {
      await page.click(`${card(id)} button:has-text("Delete")`);
      await page.click('.modal button:has-text("Delete")');
      await page.waitForSelector(card(id), { state: 'detached' });
    }
  });
  await step('a button on a card leaves the page where it is', async () => {
    const button = `${card('box')} button:has-text("Check connection")`;
    await page.setViewportSize({ width: 1400, height: 420 });
    await page.locator(button).scrollIntoViewIfNeeded();
    const at = await page.evaluate(() => document.querySelector('.page').scrollTop);
    must(at > 50, 'the page is too short for this check');
    const drawn = await page.locator(card('box')).elementHandle();
    await page.focus(button); await page.keyboard.press('Enter');
    await page.waitForFunction((e) => !e.isConnected, drawn);
    await page.waitForFunction(([b, y]) => document.activeElement.textContent === 'Check connection' && Math.abs(document.querySelector('.page').scrollTop - y) < 60, [button, at]);
    await page.setViewportSize({ width: 1400, height: 900 });
  });
  await step('a server that only answers is not called verified', async () => {
    await page.click(`${card('box')} button:has-text("Check connection")`);
    await page.waitForSelector(`${card('box')} .levels li:has-text("Generation verified: not checked")`);
    await page.waitForSelector(`${card('box')} :text("no answer of a model has been seen yet")`);
  });
  await step('a refusal is told with its reason, also after a restart, and a wait in a unit that fits', async () => {
    const said = await page.evaluate(async () => {
      const { nextStep } = await import('/static/js/providers.js');
      const p = (status) => nextStep({ status, config: { api_key_ref: 'env:K' }, availability: {} });
      return [p({ state: 'auth_failed', last_error: 'authentication failed (403: FREE_TIER_VERIFICATION_REQUIRED): denied' }),
        p({ state: 'auth_failed', last_error: '', levels: { authenticated: { state: 'no', detail: 'authentication failed (403): not in this region' } } }),
        p({ state: 'auth_failed', last_error: 'authentication failed (401)' }), p({ state: 'rate_limited', retry_in_s: 30 }), p({ state: 'rate_limited', retry_in_s: 36000 })];
    });
    must(/refused access.*FREE_TIER_VERIFICATION/.test(said[0]) && /refused access.*region/.test(said[1]) && /refused the key/.test(said[2]), said.slice(0, 3).join(' | '));
    must(/30 seconds/.test(said[3]) && /10 hours/.test(said[4]), said.slice(3).join(' | '));
  });

  await step('desktop, light: providers fit and are readable', async () => { await inside(page); await contrast(page); await page.screenshot({ path: `${OUT}/providers-desktop-light.png`, fullPage: true }); });

  await step('choose an embedding model here: tried first, nothing leaves', async () => {
    await admin('embeddings');
    await page.selectOption('select[aria-label="How documents are found"]', 'provider');
    await page.selectOption('label:has-text("Provider") select', 'llama-cpp');
    await page.fill('label:has-text("Embedding model") input', 'small-chat');
    await page.click('button:has-text("Try it and show what it means")');
    await page.waitForSelector('.page .error:has-text("It cannot be used")');
    await page.fill('label:has-text("Embedding model") input', 'nomic-embed-text');
    await page.keyboard.press('Tab');
    must(await page.inputValue('label:has-text("Prefixes the model") select') === 'nomic-embed-text', 'the prefixes are not suggested');
    await page.click('button:has-text("Try it and show what it means")');
    await page.waitForSelector('.badge.ok:has-text("Embeddings verified")');
    await page.waitForSelector('tr:has-text("public"):has-text("13")');
    await page.selectOption('label:has-text("Prefixes the model") select', 'own');
    must(!(await page.$('button:has-text("Use it from now on")')), 'other settings than those that were tried can be put to use');
    await page.click('button:has-text("Try it and show what it means")');
    await page.waitForSelector('button:has-text("Use it from now on")');
    await page.fill('label:has-text("Before a document") input', 'NEW: ');
    must(!(await page.$('button:has-text("Use it from now on")')), 'a text that was typed in after the try is dropped without a word');
    await page.selectOption('label:has-text("Prefixes the model") select', 'nomic-embed-text');
    await page.click('button:has-text("Try it and show what it means")');
    await page.waitForSelector('.badge.ok:has-text("Embeddings verified")');
    await contrast(page); await inside(page);
    await page.screenshot({ path: `${OUT}/embeddings-desktop-light.png`, fullPage: true });
    await page.click('button:has-text("Use it from now on")');
    await page.waitForSelector('.card:has-text("In use"):has-text("by meaning, with nomic-embed-text of Laptop")');
    await search();
    await page.waitForSelector('.warn-box:has-text("13 documents are waiting")');
    await page.waitForSelector('.side-panel p:has-text("Everything is found by keywords only at the moment")');
    await page.click('button:has-text("Update index")');
    await page.waitForSelector('.side-panel p:has-text("13 of 13 documents found by keywords and by meaning")');
    must(!(await page.$('.modal')), 'a server on this computer needs no agreement');
  });

  await step('an embedding model elsewhere gets nothing before the owner agrees', async () => {
    await admin('embeddings');
    await page.selectOption('label:has-text("Provider") select', 'box');
    await page.click('button:has-text("Try it and show what it means")');
    await page.waitForSelector('.warn-box:has-text("would be sent out")');
    await page.click('button:has-text("Use it from now on")');
    await page.waitForSelector('.card:has-text("In use"):has-text("Attic box")');
    const before = (await model('/seen')).embedded;
    await search();
    await page.click('button:has-text("Update index")');
    await page.waitForSelector('.modal h2:has-text("Send the text of this project out?")');
    for (const t of ['13 documents', 'public: 13', 'nomic-embed-text of Attic box', 'on another computer of yours', 'every question']) await page.waitForSelector(`.modal :text("${t}")`);
    await contrast(page, '.modal');
    await page.screenshot({ path: `${OUT}/consent-desktop-light.png` });
    await page.click('.modal button:has-text("Close")');
    await page.waitForSelector('.warn-box:has-text("nobody has agreed")');
    must((await model('/seen')).embedded === before, 'text was sent without agreement');
    await page.fill('input[aria-label="Search"]', 'ticket for an adult');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.warn-box:has-text("Searched by keywords only")');
    await page.waitForSelector('.side-panel .source');
    must((await model('/seen')).embedded === before, 'the question was sent without agreement');
    await page.click('button:has-text("Look at it and decide")');
    await page.click('.modal button:has-text("Send it")');
    await page.waitForSelector('.side-panel p:has-text("13 of 13 documents found by keywords and by meaning")');
    must((await model('/seen')).embedded > before, 'nothing was sent after the agreement');
  });
  await step('the agreement can be taken back, and given again', async () => {
    await page.click('.side-panel button:has-text("Stop sending")');
    await page.click('.modal button:has-text("Stop sending")');
    await page.waitForSelector('.warn-box:has-text("No question is sent to Attic box")');
    must(!(await page.textContent('.side-panel')).includes('when none is waiting'), 'a wrong reason: no document waits');
    const before = (await model('/seen')).embedded;
    await page.fill('input[aria-label="Search"]', 'ticket for a child');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.warn-box:has-text("Searched by keywords only")');
    must((await model('/seen')).embedded === before, 'the question was sent after the agreement was taken back');
    await page.click('button:has-text("Look at it and decide")');
    await page.waitForSelector('.modal dd:has-text("no document now")');
    await page.click('.modal button:has-text("Send it")');
    await page.waitForSelector('.side-panel button:has-text("Stop sending")');
    await page.waitForSelector('.side-panel p:has-text("Found before this page was brought up to date")');
    await page.waitForTimeout(300); // time for a request that must not come
    must((await model('/seen')).embedded === before, 'documents that have vectors already, or the last question, were sent again and nobody asked for it');
    await page.click('.side-panel button:has-text("Rebuild")');
    await page.click('.modal button:has-text("Rebuild")');
    for (let i = 0; i < 50 && (await model('/seen')).embedded < before + 13; i++) await page.waitForTimeout(100);
    must((await model('/seen')).embedded >= before + 13, 'nothing was embedded again');
    await page.waitForSelector('.side-panel p:has-text("13 of 13 documents found by keywords and by meaning")');
  });

  await step('ask the documents: provider, model, sources and place are shown', async () => {
    await page.goto(BASE + '/#/chat');
    await page.selectOption('.sidebar select', { label: 'Project: Ferry desk (sample)' });
    await page.click('button:has-text("New conversation")');
    await page.selectOption('select[aria-label="Provider"]', 'llama-cpp');
    await page.waitForSelector('.chat-header .where:has-text("Stays on this computer")');
    await page.selectOption('select[aria-label="Answer mode"]', 'assisted');
    await ask('How much does a ticket for an adult cost?');
    await page.waitForSelector('.msg.assistant .role:has-text("llama-cpp / small-chat")');
    await page.click('.msg.assistant button:has-text("Sources (")');
    await page.waitForSelector('.sources code:has-text("fares")');
    await page.click('.sources button:has-text("Close")');
  });
  await step('stop an answer', async () => {
    const n = await page.locator('.msg.assistant').count();
    await page.fill('.composer textarea', 'Tell me slowly about the ferries');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.msg.assistant .msg-body:has-text("costs") >> nth=' + n);
    await page.click('.composer button.danger');
    await page.waitForSelector('.msg.assistant .badge:has-text("cancelled")');
  });
  await step('a provider that is off: the reason is shown and the text is not lost', async () => {
    await model('/fault/down', 'POST');
    await ask('Is the server there?');
    await page.waitForSelector('.msg.assistant .error:has-text("503")');
    await page.waitForSelector('.msg.user:has-text("Is the server there?")');
    await model('/fault/none', 'POST');
  });
  await step('a rate limit is told with the time to wait, and nobody steps in', async () => {
    await model('/fault/limited', 'POST');
    await ask('And now?');
    await page.waitForSelector('.msg.assistant .error:has-text("rate")');
    await page.waitForSelector('.chat-header .where .badge.warn:has-text("Rate limited")'); // without opening the page again
    await admin('providers');
    await page.waitForSelector(`${card('llama-cpp')} .badge.warn`);
    await page.waitForSelector(`${card('llama-cpp')} :text("no other provider is used instead")`);
    await model('/fault/none', 'POST');
  });
  await step('another provider goes on with the same conversation', async () => {
    await page.goto(BASE + '/#/chat');
    await page.click('.conv-list a');
    await page.waitForSelector('.msg.user:has-text("How much does a ticket")');
    await page.selectOption('select[aria-label="Provider"]', 'box');
    await page.waitForSelector('.chat-header .where:has-text("Goes to another computer of yours")');
    await page.selectOption('select[aria-label="Answer mode"]', 'general');
    await ask('What did I ask first?');
    await page.waitForSelector('.msg.assistant .role:has-text("box / small-chat")');
    await page.waitForSelector('.msg.assistant .role:has-text("llama-cpp / small-chat")');
    must((await model('/seen')).messages > 3, 'the earlier messages were not sent along');
  });
  await step('what is typed survives a change of the provider, and goes to the new one', async () => {
    await page.fill('.composer textarea', 'A draft that nobody wants to type twice');
    await page.selectOption('select[aria-label="Provider"]', 'llama-cpp');
    await page.waitForSelector('.chat-header .where:has-text("Stays on this computer")');
    must(await page.inputValue('.composer textarea') === 'A draft that nobody wants to type twice', 'the text is gone');
    // A slow server: the message is sent while the change is still on its way.
    await page.route('**/api/conversations/*', async (r) => { if (r.request().method() === 'PATCH') await new Promise((ok) => setTimeout(ok, 700)); await r.continue(); });
    const n = await page.locator('.msg.assistant').count();
    await page.selectOption('select[aria-label="Provider"]', 'box');
    await page.fill('.composer textarea', 'Who gets this?');
    await page.press('.composer textarea', 'Enter');
    await answered(n + 1);
    await page.waitForSelector(`.msg.assistant[data-id]:not([data-id=pending]) >> nth=${n}`);
    await page.unroute('**/api/conversations/*');
    const by = await page.locator('.msg.assistant .role').nth(n).textContent();
    must(by.includes('box / small-chat'), `answered by ${by}`);
    must(await page.inputValue('.composer textarea') === '', 'the text was sent and is still there');
  });

  await step('a refused message: the reason stays, the text stays, and it can be tried again', async () => {
    await page.selectOption('select[aria-label="Data classification"], select[aria-label="Data"]', 'sensitive');
    await page.waitForSelector('.chat-header .warn-box:has-text("not approved for sensitive")');
    await page.fill('.composer textarea', 'Is this one refused?');
    await page.press('.composer textarea', 'Enter');
    await page.waitForSelector('.messages .warn-box:has-text("Not answered"):has-text("not approved for")');
    await page.waitForSelector('.msg.user:has-text("Is this one refused?")');
    await page.selectOption('select[aria-label="Data classification"], select[aria-label="Data"]', 'public');
    await page.waitForSelector('.chat-header .warn-box:has-text("not approved for sensitive")', { state: 'detached' });
    const n = await page.locator('.msg.assistant').count();
    await page.click('.messages .warn-box button:has-text("Try again")');
    await answered(n + 1);
    must(await page.locator('.msg.user:has-text("Is this one refused?")').count() === 1, 'it was stored twice');
  });
  await step('a message that never reached the server goes back into its field', async () => {
    await page.route('**/messages', (r) => r.abort());
    await page.fill('.composer textarea', 'Lost on the way');
    await page.press('.composer textarea', 'Enter');
    await page.waitForFunction(() => document.querySelector('.composer textarea').value === 'Lost on the way');
    await page.waitForSelector('.messages .warn-box:has-text("was not taken")');
    must(!(await page.$('.messages .warn-box button:has-text("Try again")')), 'another message would be tried again');
    await page.unroute('**/messages');
    await page.fill('.composer textarea', '');
  });
  await step('a message that arrived although its answer got lost is not asked for again', async () => {
    const n = await page.locator('.msg.assistant').count();
    await page.route('**/messages', async (r) => { await r.fetch().catch(() => {}); await r.abort(); });
    await page.fill('.composer textarea', 'Did this one arrive?');
    await page.press('.composer textarea', 'Enter');
    // Only the reloaded conversation knows the number of the answer.
    await page.waitForSelector(`.msg.assistant[data-id]:not([data-id=pending]) >> nth=${n}`);
    await answered(n + 1);
    await page.unroute('**/messages');
    must(await page.inputValue('.composer textarea') === '', 'the text is back in its field');
    must(!(await page.$('.messages .warn-box:has-text("was not taken")')), 'it is said to be lost');
    must(await page.locator('.msg.user:has-text("Did this one arrive?")').count() === 1, 'it was stored twice');
  });
  await step('nor is it lost if the next one is being typed already', async () => {
    await page.route('**/messages', async (r) => { await new Promise((ok) => setTimeout(ok, 600)); await r.abort(); });
    await page.fill('.composer textarea', 'The first one');
    await page.press('.composer textarea', 'Enter');
    await page.fill('.composer textarea', 'the next one');
    await page.waitForFunction(() => document.querySelector('.composer textarea').value === 'The first one\n\nthe next one');
    await page.unroute('**/messages');
    await page.fill('.composer textarea', '');
  });

  await step('a job by hand: read, download, run, import', async () => {
    await page.selectOption('select[aria-label="Provider"]', 'notebook');
    await page.waitForSelector('.chat-header .where:has-text("You carry it to a notebook yourself")');
    await ask('What does a ticket cost?');
    await page.waitForSelector('.msg.assistant button:has-text("Show what is sent")');
    await page.click('.msg.assistant button:has-text("Show what is sent")');
    await page.waitForSelector('.modal pre:has-text("What does a ticket cost?")');
    await page.click('.modal button:has-text("Close")');
    const as = (c) => page.selectOption('select[aria-label="Data classification"], select[aria-label="Data"]', c);
    const refusal = '.modal .warn-box:has-text("cannot be downloaded at the moment")';
    for (const [c, may] of [['private', true], ['sensitive', false], ['public', true]]) {
      await as(c);
      await page.waitForTimeout(400);
      await page.click('.msg.assistant button:has-text("Show what is sent")');
      await page.waitForSelector('.modal pre:has-text("What does a ticket cost?")');
      must(Boolean(await page.$(refusal)) !== may, `${c}: the notice about the download is wrong`);
      await page.click('.modal button:has-text("Close")');
      if (may) continue;
      await page.click('.msg.assistant button:has-text("Download job file")');
      await page.waitForSelector('.toast:has-text("is not approved for that")');
    }
    await page.click('.msg.assistant >> nth=-1 >> button:has-text("Regenerate")');
    await page.waitForSelector('.modal :text("can no longer be imported")');
    await page.click('.modal button:has-text("Go back")');
    const [download] = await Promise.all([page.waitForEvent('download'), page.click('.msg.assistant button:has-text("Download job file")')]);
    await download.saveAs(`${OUT}/job.json`);
    const run = spawnSync(process.env.PYTHON, [process.env.BATCH_RUNNER, '--job', `${OUT}/job.json`, '--inference-url', MODEL_SERVER + '/v1', '--model', 'small-chat', '--out', `${OUT}/result.json`], { encoding: 'utf8' });
    must(run.status === 0, `the runner failed: ${run.stdout}${run.stderr}`);
    await page.setInputFiles('.msg.assistant input[type=file]', `${OUT}/result.json`);
    await page.click('.msg.assistant button:has-text("Import result")');
    await page.waitForSelector('.msg.assistant .warn-box:has-text("written by small-chat, not by the model you asked for")');
    must(!(await page.$('button:has-text("Import result")')), 'the job can be imported twice');
  });
  await step('a job can be withdrawn', async () => {
    await ask('And for a child?');
    await page.click('.msg.assistant button:has-text("Cancel job")');
    await page.click('.modal button:has-text("Cancel job")');
    await page.waitForSelector('.msg.assistant:has-text("The notebook job for this answer was cancelled.")');
    must(!(await page.$('.grounding[data-outcome=pending]')), 'it still says that the answer will be checked');
  });
  await step('a job that has ended elsewhere is not offered any more', async () => {
    await ask('And for a dog?');
    await page.waitForSelector('.msg.assistant button:has-text("Download job file")');
    const other = await page.context().newPage(); // a second window
    await other.goto(BASE + '/#/admin/batch');
    await other.click('.card button:has-text("Cancel job")');
    await other.click('.modal button:has-text("Cancel job")');
    await other.waitForSelector('.card button:has-text("Cancel job")', { state: 'detached' });
    await other.close();
    await page.click('.msg.assistant button:has-text("Download job file")');
    await page.waitForSelector('.toast:has-text("job is cancelled")');
    await page.waitForSelector('.msg.assistant button:has-text("Download job file")', { state: 'detached' });
    await ask('And for a bicycle?');
    await page.waitForSelector('.msg.assistant button:has-text("Download job file")');
    await page.route('**/api/batch/jobs/*', async (r) => { const a = await r.fetch(); await r.fulfill({ response: a, json: { ...(await a.json()), status: 'expired' } }); });
    await page.reload(); // days later
    await page.waitForSelector('.msg.assistant .warn-box:has-text("This job has expired")');
    must(!(await page.$('.msg.assistant button:has-text("Import result")')), 'a result can be chosen for it');
    await page.unroute('**/api/batch/jobs/*');
    await admin('batch');
    await page.waitForSelector('.card:has(.badge:has-text("cancelled"))');
    await page.waitForSelector('.card:has(.badge:has-text("imported"))');
  });

  for (const [name, options] of [['phone, dark', { viewport: { width: 375, height: 740 }, colorScheme: 'dark' }], ['the smallest phone, light', { viewport: { width: 320, height: 640 }, colorScheme: 'light' }]]) {
    page = await open({ ...options, isMobile: true, hasTouch: true });
    const shot = (what) => page.screenshot({ path: `${OUT}/${what}-${name.replace(/\W+/g, '-')}.png`, fullPage: true });
    await step(`${name}: providers, embeddings, jobs`, async () => {
      for (const tab of ['providers', 'embeddings', 'batch']) { await admin(tab); await page.waitForSelector('.page .card'); await inside(page); await contrast(page); await shot(tab); }
      const field = await page.locator('.job input[type=file]').first().boundingBox();
      must(field.width > 200, `the name of the chosen file cannot be read: ${field.width} px`);
    });
    await step(`${name}: the form for a provider`, async () => {
      await admin('providers');
      await page.click('button:has-text("Add provider")');
      await page.selectOption('.modal select >> nth=0', { label: 'Google AI Studio (Gemini)' });
      await page.click('.modal summary:has-text("More settings")');
      await inside(page, '.modal'); await contrast(page, '.modal'); await shot('form');
      await page.click('.modal button:has-text("Close")');
    });
    await step(`${name}: a conversation with sources`, async () => {
      await page.goto(BASE + '/#/chat');
      await page.click('.conv-list a');
      await page.waitForSelector('.msg.assistant');
      await inside(page, '.chat'); await contrast(page, '.chat');
      const seen = await page.evaluate(() => { const r = [...document.querySelectorAll('.msg')].at(-1).getBoundingClientRect(), c = document.querySelector('.composer').getBoundingClientRect(); return { top: r.top, bottom: r.bottom, composer: c.top, end: c.bottom, height: window.innerHeight }; });
      must(seen.top < seen.composer - 40 && seen.bottom > 60 && seen.end <= seen.height + 1, `the last message cannot be read: ${JSON.stringify(seen)}`);
      await shot('chat');
      await page.evaluate(() => { document.querySelector('.layout').scrollTop = 0; });
      const sources = page.locator('.msg.assistant button:has-text("Sources (")').first();
      await sources.click();
      await page.waitForFunction(() => { const r = document.querySelector('.sources').getBoundingClientRect(), c = document.querySelector('.composer').getBoundingClientRect(); return r.top >= 0 && r.top < c.top - 100; });
      await shot('sources');
      await page.click('.sources button:has-text("Close")');
      await page.waitForFunction(() => { const r = [...document.querySelectorAll('.msg.assistant')].find((m) => m.querySelector('button.link') && /Sources \(/.test(m.textContent)).getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; });
    });
    await page.close();
  }
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
