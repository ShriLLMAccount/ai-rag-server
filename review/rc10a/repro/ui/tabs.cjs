// Purpose: the same thing changed in two tabs or sessions: provider, project settings, file, conversation, conversation settings, memory.
// Compares what the page says with what the server has.   How: python run.py tabs.cjs     DEFECT lines show existing defects of RC9.
const L = require('./lib.cjs');
(async () => {
  const { browser, context } = await L.start(); const a = await L.page(context); await L.login(a);
  const b = await L.page(context);
  const prov = async () => (await L.json(a, '/api/providers')).find((x) => x.id === 'box');
  // provider: A opens the dialog, B switches it off and takes "private" away, A changes the name and saves
  for (const x of [a, b]) { await x.goto(L.BASE + '/#/admin/providers'); await x.waitForSelector('[data-provider=box]'); }
  await a.click('[data-provider=box] >> text=Edit'); await a.waitForSelector('.modal');
  await b.click('[data-provider=box] >> text=Edit'); await b.waitForSelector('.modal');
  await b.uncheck('.modal label:has-text("private") input'); await b.uncheck('.modal label:has-text("nabled") input, .modal label:has-text("Switched on") input').catch(() => {});
  await b.click('.modal-actions .primary'); await b.waitForSelector('.modal', { state: 'hidden' }).catch(() => {}); await b.waitForTimeout(600); await b.keyboard.press('Escape');
  const mid = await prov(); console.log('B saved      ', mid.approved_classifications, 'enabled', mid.enabled);
  await a.fill('.modal label:has-text("Name") input', 'Box in the attic'); await a.click('.modal-actions .primary'); await a.waitForTimeout(800);
  const end = await prov(); console.log('A saved name ', end.approved_classifications, 'enabled', end.enabled, '| toast A:', await a.innerText('#toasts'));
  console.log(end.approved_classifications.includes('private') && !mid.approved_classifications.includes('private') ? 'DEFECT a withdrawn approval is given again by saving an older form, without a word' : 'PASS');
  await a.keyboard.press('Escape'); await b.keyboard.press('Escape');
  // project settings
  for (const x of [a, b]) { await x.evaluate(() => sessionStorage.setItem('code.project', 'p_00000000000000000000000000000001')); await L.go(x, '#/code'); await x.waitForSelector('.toolbar >> text=Settings'); await x.click('.toolbar >> text=Settings'); await x.waitForSelector('.modal'); }
  await b.selectOption('.modal label:has-text("Its files") select', 'local_only'); await b.click('.modal-actions .primary'); await b.waitForTimeout(700);
  const p1 = async () => (await L.json(a, '/api/projects')).find((x) => x.id === 'p_00000000000000000000000000000001');
  console.log('project after B', (await p1()).classification);
  await a.fill('.modal label:has-text("About"), .modal label:has-text("Description") input', 'x').catch(() => {});
  await a.fill('.modal label:has-text("Name") input', 'Shop 2'); await a.click('.modal-actions .primary'); await a.waitForTimeout(700);
  const pr = await p1(); console.log('project after A', pr.classification, '| toast A:', (await a.innerText('#toasts')).slice(-90), pr.classification !== 'local_only' ? 'DEFECT the protection chosen in the other tab is lowered again without a word' : 'PASS');
  // conversation: B changes class/provider, A sends with the old display
  await a.goto(L.BASE + '/#/chat/c_a'); await b.goto(L.BASE + '/#/chat/c_a'); await a.waitForSelector('[aria-label=Message]'); await b.waitForSelector('[aria-label=Message]');
  await b.selectOption('[aria-label=Provider]', 'slow'); await b.waitForTimeout(400);
  await a.fill('[aria-label=Message]', 'From A'); const shown = await a.inputValue('[aria-label=Provider]'); await a.keyboard.press('Enter'); await a.waitForTimeout(4000);
  const c = await L.json(a, '/api/conversations/c_a'), last = c.messages.at(-1);
  console.log(`conversation: tab A showed provider "${shown}" when it sent; the answer came from "${last.provider_id}"`, shown !== last.provider_id ? 'DEFECT the question went to another provider than the page showed' : 'PASS');
  await b.waitForTimeout(500); const inB = (await b.innerText('.messages')).includes('From A');
  console.log('tab B shows the new messages without a reload:', inB);
  // two tabs send at the same time
  await a.reload(); await b.reload(); await a.waitForSelector('[aria-label=Message]'); await b.waitForSelector('[aria-label=Message]');
  await a.fill('[aria-label=Message]', 'A same time'); await b.fill('[aria-label=Message]', 'B same time');
  await Promise.all([a.keyboard.press('Enter'), b.keyboard.press('Enter')]); await a.waitForTimeout(7000);
  const m = (await L.json(a, '/api/conversations/c_a')).messages.slice(4).map((x) => `${x.role}:${x.content.slice(0, 30).replace(/\n/g, ' ')}:${x.status}`); console.log('both at once:', m);
  console.log('A shows', (await a.innerText('.messages')).split('\n').filter((x) => /same time|not taken/.test(x)), '| field A', await a.inputValue('[aria-label=Message]')); console.log('B shows', (await b.innerText('.messages')).split('\n').filter((x) => /same time|not taken/.test(x)), '| field B', await b.inputValue('[aria-label=Message]'));
  // file
  await a.evaluate(() => sessionStorage.setItem('code.project', 'p_00000000000000000000000000000002')); await b.evaluate(() => sessionStorage.setItem('code.project', 'p_00000000000000000000000000000002'));
  for (const x of [a, b]) { await L.go(x, '#/code'); await x.waitForSelector('.node:has-text("README")'); await x.click('.node:has-text("README")'); await x.waitForSelector('textarea.editor'); }
  await b.fill('textarea.editor', 'B wrote\n'); await b.keyboard.press('Control+s'); await b.waitForTimeout(500);
  await a.fill('textarea.editor', 'A wrote\n'); await a.keyboard.press('Control+s'); await a.waitForTimeout(700);
  console.log('file conflict dialog in A:', await a.locator('.modal h2').innerText().catch(() => 'none')); 
  console.log([...a.log, ...b.log].filter((x) => /pageerror|HTTP 5/.test(x)));
  await browser.close();
})();
