// What the last look at the corrections found in the page: a key pressed twice, a question that is asked while one is away, text that goes into another field.
const { walk } = require('./walk.cjs');
const { PROJECT } = process.env;
walk([/ERR_FAILED/, /No connection to AIRAG/, /HTTP 409 POST .*\/messages$/, /status of 409/, /HTTP 50[234] (POST|GET) .*\/conversations\/c_[fijkln]/, /status of 50[234]/, /the disk of the server is full/], async (w) => {
  const { page, step, must, api, BASE } = w;
  page.on('dialog', (d) => d.accept());
  const field = '.composer textarea', stop = '.composer button.danger';
  const messages = async (id) => (await api('get', `/api/conversations/${id}`)).messages;
  const show = async (id) => { await page.goto(`${BASE}/#/chat/${id}`); await titled(id); };
  const titled = (id) => page.waitForFunction((t) => (document.querySelector('.conv-title') || {}).textContent === t, `conv ${id}`);
  const choose = async (id) => { await page.click(`.conv-list a:has-text("conv ${id}")`); await titled(id); };
  const send = async (text) => { await page.fill(field, text); await page.keyboard.press('Enter'); };
  const finished = (n) => page.waitForFunction((k) => document.querySelectorAll('.msg.assistant').length === k && document.querySelector('.composer button.danger').hidden, n, { timeout: 15000 });

  await step('the next question is written into its own field, although an earlier one is being changed', async () => {
    await show('c_a');
    await page.click('.msg.user button:has-text("Edit")');
    await page.keyboard.type(' (later)');
    await page.click(field);
    await page.keyboard.type('a new question');
    await page.keyboard.press('Enter');
    await page.waitForSelector(stop, { state: 'visible' });
    await page.focus(field);
    await page.keyboard.type('and the ');
    await finished(2);
    await page.waitForTimeout(400);
    await page.keyboard.type('next one');
    must(await page.inputValue(field) === 'and the next one', `the field for the next question has: ${await page.inputValue(field)}`);
    must(await page.inputValue('textarea[aria-label="Change the message"]') === 'earlier text (later)', 'what was changed is still there, and nothing else');
  });
  for (const [id, how] of [['c_b', 'to another conversation and back'], ['c_d', 'by loading the page again']]) {
    await step(`a question whose passages are looked for is not asked twice by going ${how}`, async () => {
      await show(id);
      await send('please search slowly for this');
      await page.waitForTimeout(400);
      if (id === 'c_b') { await choose('c_c'); await choose('c_b'); } else { await page.reload(); await titled(id); }
      await page.waitForSelector('.messages [role=status]:has-text("Your question has arrived")');
      must(await page.inputValue(field) === '' && await page.isVisible(stop) && await page.locator('.msg.user:has-text("slowly")').count() === 1, 'the question is shown as asked, and the field is empty');
      await finished(1);
      const there = await messages(id);
      must(there.length === 2 && there[1].status === 'complete', `on the server: ${there.map((m) => `${m.role} ${m.status}`)}`);
      must(await page.inputValue(field) === '', 'the field stays empty');
    });
  }
  await step('such a question can be stopped after coming back, and then stands in the field again', async () => {
    await show('c_e');
    await send('search slowly and stop');
    await page.waitForTimeout(300);
    await page.reload();
    await titled('c_e');
    await page.click(stop);
    await page.waitForFunction(() => document.querySelector('.composer textarea').value === 'search slowly and stop');
    await page.waitForTimeout(3000);
    must((await messages('c_e')).length === 0, 'nothing was stored, and no model was asked');
  });
  await step('a proxy that lost patience during the search does not make the question be asked twice', async () => {
    await show('c_f');
    await page.route('**/api/conversations/c_f/messages', async (r) => {
      r.fetch().catch(() => {}); // it arrives, and the server goes on with it
      await new Promise((f) => setTimeout(f, 800));
      await r.fulfill({ status: 504, contentType: 'text/html', body: '<html>Gateway Time-out</html>' });
    });
    await send('please search slowly behind a proxy');
    await page.waitForResponse((r) => r.status() === 504);
    await page.waitForSelector('.messages [role=status]:has-text("Your question has arrived")');
    must(await page.inputValue(field) === '' && await page.locator('.messages .warn-box').count() === 0, 'it is not in the field again, and nothing says that it was not taken');
    await page.unroute('**/api/conversations/c_f/messages');
    await finished(1);
    must((await messages('c_f')).length === 2 && await page.inputValue(field) === '', 'one question, one answer');
  });
  await step('a question that never got past the proxy stands in the field again', async () => {
    await show('c_i');
    await page.route('**/api/conversations/c_i/messages', (r) => r.fulfill({ status: 502, contentType: 'text/html', body: '<html>Bad Gateway</html>' }));
    await send('nobody hears this');
    await page.waitForSelector('.messages .warn-box:has-text("It is in the field below")');
    await page.unroute('**/api/conversations/c_i/messages');
    must(await page.inputValue(field) === 'nobody hears this' && (await messages('c_i')).length === 0, 'the text is there, and the server has nothing');
  });
  await step('a question that is sent while the server starts again behind a proxy is not lost', async () => {
    await show('c_j');
    await page.route(/\/api\/conversations\/c_j(\/messages)?$/, (r) => r.fulfill({ status: 502, contentType: 'text/html', body: '<html>Bad Gateway</html>' }));
    await send('sent during a restart');
    await page.waitForSelector('.messages [role=status]:has-text("No connection to AIRAG")');
    await page.unrouteAll({ behavior: 'wait' });
    await page.waitForFunction(() => document.querySelector('.composer textarea').value === 'sent during a restart', null, { timeout: 20000 });
    must(!(await page.innerText('.messages')).includes('<html') && (await page.innerText('.messages .warn-box')).includes('HTTP 502'), `the reason is said in words: ${await page.innerText('.messages')}`);
    must((await messages('c_j')).length === 0, 'the server has nothing');
  });
  await step('a conversation whose server is away does not keep questions from another one', async () => {
    await show('c_l');
    await page.route(/\/api\/conversations\/c_l(\/messages)?$/, (r) => r.fulfill({ status: 503, contentType: 'text/plain', body: 'Service Unavailable' }));
    await send('nobody answers here');
    await page.waitForSelector('.messages [role=status]:has-text("No connection to AIRAG")');
    await choose('c_m');
    must(await page.isEnabled('.composer button.primary'), '"Send" can be pressed');
    await send('and here somebody does');
    await finished(1);
    must((await messages('c_m')).length === 2, 'the question was asked and answered');
    await page.unrouteAll({ behavior: 'wait' });
  });
  await step('a reason that AIRAG itself gives is shown, and is no lost connection', async () => {
    await show('c_n');
    await page.route(/\/api\/conversations\/c_n(\/messages)?$/, (r) => r.fulfill({ status: 503, json: { detail: 'the disk of the server is full' } }));
    await send('is there room?');
    await page.waitForSelector('.toast:has-text("the disk of the server is full")');
    must(await page.locator('.messages [role=status]:has-text("No connection to AIRAG")').count() === 0, 'nothing says that the connection is lost');
    await page.unrouteAll({ behavior: 'wait' });
    await page.reload();
    await titled('c_n');
    must(await page.inputValue(field) === 'is there room?', `the question stands in the field again: ${await page.inputValue(field)}`);
  });
  await step('whoever stops a question after the proxy gave up is not told that it was not taken', async () => {
    await show('c_k');
    await page.route('**/api/conversations/c_k/messages', async (r) => { r.fetch().catch(() => {}); await new Promise((f) => setTimeout(f, 500)); await r.fulfill({ status: 504, contentType: 'text/html', body: '<html>Gateway Time-out</html>' }); });
    await send('search slowly, then stop');
    await page.waitForSelector('.messages [role=status]:has-text("Your question has arrived")');
    await page.click(stop);
    await page.waitForFunction(() => document.querySelector('.composer textarea').value === 'search slowly, then stop');
    must(await page.locator('.messages .warn-box').count() === 0, 'no complaint about what the person wanted');
    await page.unrouteAll({ behavior: 'ignoreErrors' });
    await page.waitForTimeout(3000);
    must((await messages('c_k')).length === 0, 'nothing was stored');
  });
  await step('a slow look at one conversation does not keep a question from another one', async () => {
    await show('c_g');
    await send('search slowly as well');
    await page.waitForTimeout(300);
    await page.reload();
    await titled('c_g');
    await page.waitForSelector('.messages [role=status]:has-text("Your question has arrived")');
    let looks = 0;
    await page.route('**/api/conversations/c_g', async (r) => { looks += 1; await new Promise((f) => setTimeout(f, 5000)); await r.continue().catch(() => {}); });
    for (let i = 0; i < 30 && !looks; i++) await page.waitForTimeout(100);
    await choose('c_h');
    await send('a question in another one');
    await page.waitForSelector('.msg.user:has-text("a question in another one")', { timeout: 3000 });
    must(looks > 0 && await page.inputValue(field) === '', 'the look was still on its way, and the question was sent');
    await finished(1);
    await page.unrouteAll({ behavior: 'ignoreErrors' });
  });
  await step('"Stop" keeps the keyboard while the index is made', async () => {
    let seen = 0;
    await page.route(/\/api\/projects\/[^/]+\/index$/, (r) => { seen += 1; return r.fulfill({ json: { status: 'indexing', progress: { seen, total: 900, current: `docs/part-${seen}.md` } } }); });
    await page.goto(`${BASE}/#/documents`);
    await page.waitForSelector('section[aria-label="Index"] button:has-text("Stop")');
    await page.focus('section[aria-label="Index"] button:has-text("Stop")');
    const from = seen;
    await page.waitForFunction((n) => (document.querySelector('section[aria-label="Index"] [role=status]').textContent.match(/part-(\d+)/) || [])[1] > n, from + 1, { timeout: 8000 });
    must(await page.evaluate(() => document.activeElement.textContent) === 'Stop', `after ${seen - from} new pictures of the card the focus is on: ${await page.evaluate(() => document.activeElement.textContent.slice(0, 30) || document.activeElement.localName)}`);
    await page.unrouteAll({ behavior: 'wait' });
  });
  await step('a conversation that cannot be loaded does not leave a dead piece of an answer', async () => {
    await show('c_c');
    await send('a question with a longer answer');
    await page.waitForSelector('.msg.assistant .msg-body:has-text("Simulated")');
    await page.route('**/api/conversations/c_a', (r) => r.abort());
    await page.click('.conv-list a:has-text("conv c_a")');
    await page.waitForTimeout(500);
    await page.unroute('**/api/conversations/c_a');
    await finished(1);
    const words = (t) => t.match(/[a-z]+/gi), answer = words((await messages('c_c'))[1].content), shown = words(await page.innerText('.msg.assistant .msg-body'));
    must(answer.at(-1) === shown.at(-1) && await page.innerText('.conv-title') === 'conv c_c', `the whole answer is shown, up to "${answer.at(-1)}": it ends with "${shown.at(-1)}"`);
    must(page.url().endsWith('#/chat/c_c'), `the address belongs to what is shown: ${page.url()}`);
    await choose('c_a');
  });
  await step('"Reject" pressed twice refuses one command', async () => {
    await page.evaluate(() => sessionStorage.setItem('code.tab', 'run'));
    await page.goto(`${BASE}/#/code/${PROJECT}`);
    await page.locator('.exec-row button:has-text("Reject")').first().focus();
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.querySelectorAll('.exec-row').length === 3 && [...document.querySelectorAll('.exec-row button')].filter((b) => b.textContent === 'Reject').length === 2);
    await page.keyboard.press('Enter');
    await page.waitForTimeout(500);
    const states = (await api('get', `/api/projects/${PROJECT}/executions`)).items.map((x) => x.status);
    must(states.filter((x) => x === 'pending_approval').length === 2, `the others still wait: ${states}`);
  });
  await step('a button of the next decision is not the button that was pressed', async () => {
    const at = await page.evaluate(async () => {
      const box = document.createElement('div');
      document.querySelector('#view').append(box);
      const draw = (id, text) => { box.innerHTML = '<section class="card"><h3>Accept this change?</h3><p></p><button>Accept without running</button></section>'; box.firstChild.dataset.row = id; box.querySelector('p').textContent = text; };
      const found = [];
      for (const [first, second] of [[['a1', 'one'], ['a2', 'one']], [['a3', 'x'], ['a3', 'y']]]) {
        draw(...first); box.querySelector('button').focus();
        draw(...second); await new Promise((r) => setTimeout(r, 60));
        found.push(document.activeElement === box.querySelector('button'));
        document.activeElement.blur();
      }
      box.remove();
      return found;
    });
    must(!at[0] && at[1], `another decision, the same decision drawn again: ${at}`);
  });
  await step('a file whose lines end in another way says so', async () => {
    await page.click('.tree .node:has-text("cr.txt")');
    await page.waitForSelector('text=mixed line ends');
  });
  await step('what is typed while a new index is shown is not lost', async () => {
    await page.click('.side-panel [role=tab]:has-text("Search")');
    await page.waitForSelector('.side-panel input[aria-label="Search"]');
    let asked = 0;
    await page.route(/\/api\/projects\/[^/]+\/index$/, async (r) => { if (r.request().method() === 'GET') { asked += 1; await new Promise((f) => setTimeout(f, 900)); } await r.continue(); }); // a slow connection
    await page.click('.side-panel button:has-text("Update index")');
    await page.focus('.side-panel input[aria-label="Search"]');
    await page.waitForSelector('.toast.ok:has-text("Index updated")');
    await page.keyboard.type('one two', { delay: 40 });
    must(asked > 0 && await page.inputValue('.side-panel input[aria-label="Search"]') === 'one two', `every letter is there: ${await page.inputValue('.side-panel input[aria-label="Search"]').catch(() => 'no field')}`);
    await page.keyboard.press('Control+a');
    await page.keyboard.type('progress');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.side-panel .source:has-text("cr.txt")');
    await page.waitForTimeout(1000);
  });
  for (const [name, wait] of [['before', 0], ['after', 1500]]) await step(`a search that is answered ${name} the new index is shown keeps its results`, async () => {
    await page.unrouteAll({ behavior: 'wait' });
    await page.selectOption('.side-panel select[aria-label="Way of searching"]', 'keyword');
    let shown = 0;
    await page.route(/\/api\/projects\/[^/]+\/index$/, async (r) => { if (r.request().method() === 'GET') { await new Promise((f) => setTimeout(f, 700)); await r.continue(); shown += 1; } else await r.continue(); });
    await page.route(/\/search$/, async (r) => { await new Promise((f) => setTimeout(f, wait)); await r.continue(); });
    const updated = page.waitForResponse((r) => /\/index\?/.test(r.url()) && r.request().method() === 'POST');
    await page.click('.side-panel button:has-text("Update index")');
    await updated;
    await page.fill('.side-panel input[aria-label="Search"]', 'done');
    await page.keyboard.press('Enter');
    await page.waitForResponse(/\/search$/);
    await page.waitForTimeout(wait ? 200 : 1200);
    must(shown > 0 && await page.locator('.side-panel .source:has-text("cr.txt")').count() === 1, 'the results are there');
    must(!(await page.textContent('.side-panel')).includes('Found before'), 'they were found in the new index');
    must(await page.inputValue('.side-panel select[aria-label="Way of searching"]') === 'keyword', 'the chosen way stays');
  });
  await step('the part Search, opened twice over a slow connection, shows what is found', async () => {
    await page.unrouteAll({ behavior: 'wait' });
    let asked = 0;
    await page.route(/\/api\/projects\/[^/]+\/index$/, async (r) => { if (r.request().method() === 'GET' && !asked++) await new Promise((f) => setTimeout(f, 900)); await r.continue(); }); // only the first answer is late
    await page.click('.side-panel [role=tab]:has-text("Search")');
    await page.click('.side-panel [role=tab]:has-text("Search")');
    await page.waitForSelector('.side-panel input[aria-label="Search"]');
    must(asked === 2, 'both were on their way');
    await page.waitForTimeout(1200); // the late one has arrived
    must(await page.locator('.side-panel .source').count() > 0, 'what was found before is shown');
    await page.fill('.side-panel input[aria-label="Search"]', 'notawordofthisproject');
    await page.keyboard.press('Enter');
    await page.waitForSelector('.side-panel :text("No results.")', { timeout: 3000 });
  });
  await step('the assistant, opened twice over a slow connection, shows the session that is chosen', async () => {
    await page.unrouteAll({ behavior: 'wait' });
    const old = await api('post', '/api/conversations', { title: 'about the crane', project_id: PROJECT, mode: 'code', provider_id: 'slow' });
    await api('post', `/api/conversations/${old.id}/messages`, { content: 'what does the crane do?', stream: false });
    await api('post', '/api/conversations', { title: 'nothing yet', project_id: PROJECT, mode: 'code', provider_id: 'slow' });
    let asked = 0;
    await page.route(/\/api\/conversations\?project_id=.*mode=code$/, async (r) => { if (!asked++) await new Promise((f) => setTimeout(f, 900)); await r.continue(); });
    await page.click('.side-panel [role=tab]:has-text("Assistant")');
    await page.click('.side-panel [role=tab]:has-text("Assistant")');
    await page.waitForSelector('.side-panel select[aria-label="Session with the assistant"]');
    must(asked === 2, 'both were on their way');
    await page.waitForTimeout(1200); // the late one has arrived
    await page.selectOption('.side-panel select[aria-label="Session with the assistant"]', old.id);
    await page.waitForSelector('.side-panel .msg.user:has-text("what does the crane do?")', { timeout: 3000 });
  });
  await step('the page is quick again', () => page.unrouteAll({ behavior: 'wait' }));
  await step('a file that git cannot be told about is not ticked, and the others are committed', async () => {
    await page.click('.side-panel [role=tab]:has-text("Git")');
    await page.waitForSelector('text=cannot be committed here');
    must(await page.locator('.side-panel li input:disabled:not(:checked)').count() === 1, 'it cannot be ticked');
    await page.fill('.side-panel textarea', 'all that can be');
    await page.click('.side-panel button:has-text("Commit")');
    await page.waitForFunction(() => document.querySelectorAll('.side-panel li input[type=checkbox]').length === 1);
  });
});
