// Purpose: a new installation used for the first time: guided start, project, documents (12 at once, empty, unsupported, too large to read,
// duplicate, same name), index, question with citation, reload. After each step the page is compared with the API.
// How: AIRAG_EMPTY=1 python run.py first_owner.cjs     All data is invented.
const L = require('./lib.cjs');
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context);
  const T = (await p.request.get(L.BASE + '/')).headers(); console.log('headers', JSON.stringify(Object.fromEntries(Object.entries(T).filter(([k]) => /security|frame|content-type-|referrer|permissions|opener|cache/.test(k)))));
  await L.login(p); await p.waitForTimeout(600);
  console.log('first page:', await p.title(), '| lang', await p.getAttribute('html', 'lang'), '|', new URL(p.url()).hash);
  await p.click('text=Try everything without a model'); await p.waitForSelector('text=Open the sample project', { timeout: 20000 }); await p.waitForTimeout(500);
  console.log('demo ready:', (await p.innerText('#toasts')).replace(/\n/g, ' | '), '| progress', await p.locator('h2 .muted').innerText());
  await p.goto(L.BASE + '/#/documents'); await p.waitForSelector('text=Add documents');
  await p.click('.toolbar >> text=New project'); await p.fill('.modal input', 'Harbour'); await p.keyboard.press('Enter'); await p.waitForTimeout(700);
  const pid = (await L.json(p, '/api/projects')).find((x) => x.name === 'Harbour').id;
  const f = (name, text, mimeType = 'text/plain') => ({ name, mimeType, buffer: Buffer.from(text) });
  const files = [...Array(12)].map((_, i) => f(`quay-${i}.md`, `# Quay ${i}\n\nThe quay number ${i} opens at ${6 + i}:15 in the morning.\n`, 'text/markdown'));
  files.push(f('empty.txt', ''), f('tool.exe', 'MZ\u0000\u0001\u0002binary', 'application/octet-stream'), f('big.txt', 'word '.repeat(1200000)), f('copy.md', '# Quay 3\n\nThe quay number 3 opens at 9:15 in the morning.\n', 'text/markdown'));
  const t0 = Date.now(); await p.locator('.drop-zone input[type=file]').setInputFiles(files);
  await p.waitForSelector('.doc-list li >> nth=10', { timeout: 40000 }); await p.waitForTimeout(2500);
  console.log(`16 files added in ${Date.now() - t0} ms; toasts:`, (await p.innerText('#toasts')).replace(/\n/g, ' | ')); console.log('  lines that failed:', (await p.locator('.chip.failed').allInnerTexts()).join(' || '));
  const api = await L.json(p, `/api/projects/${pid}/documents?limit=100`);
  console.log('  API', JSON.stringify(api.counts), 'total', api.total, '| page', (await p.locator('.chip-button').allInnerTexts()).join(', '), '| rows', await p.locator('.doc-list li').count());
  console.log('  not normal:', (await p.locator('.doc-list li').allInnerTexts()).filter((x) => !/quay-/.test(x)).map((x) => x.replace(/\n/g, ' / ')).join(' || ')); console.log('  index card:', (await p.innerText('[aria-label=Index]')).replace(/\n/g, ' / '));
  await p.locator('.drop-zone input[type=file]').setInputFiles([f('quay-1.md', '# Quay 1\n\nThe quay number 1 now opens at 11:45.\n', 'text/markdown')]); await p.waitForSelector('.modal'); console.log('same name:', (await p.innerText('.modal')).replace(/\n/g, ' / ')); await p.click('text=Replace it'); await p.waitForTimeout(2000);
  console.log('  after replacing:', (await L.json(p, `/api/projects/${pid}/documents?q=quay-1.md`)).items.map((d) => `${d.path} ${d.size} B ${d.status}`).join(', '));
  // ask
  await p.goto(L.BASE + '/#/chat'); await p.waitForSelector('[aria-label="Conversations of"]'); await p.selectOption('[aria-label="Conversations of"]', pid); await p.click('.sidebar .primary'); await p.waitForSelector('[aria-label=Message]');
  console.log('new conversation: provider', await p.locator('[aria-label=Provider] option:checked').innerText(), '| answers', await p.locator('[aria-label="Answer mode"] option:checked').innerText());
  await p.fill('[aria-label=Message]', 'When does the quay number 7 open?'); await p.keyboard.press('Enter'); await p.waitForTimeout(3500);
  console.log('answer:', (await p.innerText('.messages')).replace(/\n/g, ' / ').slice(-420)); const src = p.locator('text=/^Sources \\(/').last();
  if (await src.count()) { await src.click(); await p.waitForTimeout(300); console.log('sources:', (await p.innerText('.sources')).replace(/\n/g, ' / ').slice(0, 300)); }
  const before = await p.innerText('.messages'); await p.reload(); await p.waitForSelector('.msg.assistant'); await p.waitForTimeout(500); console.log('reload shows the same messages:', before === await p.innerText('.messages'));
  console.log(p.log.filter((x) => !/auth\/me|401/.test(x))); await browser.close();
})();
