// Purpose: (1) one coding run through the page: plan, a rejection with a reason, reload in the middle, tests, applying, and the state on the
// page against the API after each step; (2) DEFENSIVE check: harmless markers in messages, file names, titles and document text stay text.
// How: python run.py agent_xss.cjs     The model is a script; the tests of the invented project really run in a temporary folder.
const L = require('./lib.cjs'), P1 = 'p_00000000000000000000000000000001', P2 = 'p_00000000000000000000000000000002';
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context); await L.login(p); let dialogs = 0; p.on('dialog', (d) => { dialogs++; d.dismiss(); });
  await L.go(p, `#/agent/new/${P2}`); await p.fill('label:has-text("Task") textarea', 'discounted(200, 10) must be 180.');
  await p.selectOption('form select[aria-label=Provider], form select >> nth=2', 'coder').catch(() => {}); console.log('models offered:', (await p.locator('form select').evaluateAll((s) => s.map((x) => `${x.getAttribute('aria-label') || ''}=${x.value}`))).join(' '));
  await p.click('form button[type=submit]'); await p.waitForTimeout(1500); console.log(new URL(p.url()).hash.slice(0, 14), (await p.locator('.complaint').allInnerTexts()).join());
  let id = new URL(p.url()).hash.split('/')[3]; if (!id) { const runs = await L.json(p, '/api/agent/runs'); id = (runs[0] || {}).id; }
  if (id) for (let i = 0, rejected = false; i < 14; i++) {
    let r = await L.json(p, `/api/agent/runs/${id}`); for (let k = 0; k < 30 && r.group === 'active'; k++) { await p.waitForTimeout(500); r = await L.json(p, `/api/agent/runs/${id}`); }
    await p.waitForTimeout(1700); if (i === 1) { await p.reload(); await p.waitForSelector('.run-head'); await p.waitForTimeout(500); }
    const card = p.locator('.decision'), head = (await card.locator('h3').first().innerText().catch(() => '-')).replace(/\n/g, ' '); console.log(i, 'API', r.state, r.reason_code || '', '| page', (await p.innerText('.run-head')).replace(/\n/g, ' ').slice(0, 80), '|', head);
    if (r.group === 'finished') { console.log('  file:', JSON.stringify((await L.json(p, `/api/projects/${P2}/files/content?path=calc/prices.py`)).content.match(/def disc[\s\S]*?\n    return.*/)[0].slice(-45))); break; }
    if (r.group === 'stopped') { console.log('  reason', r.reason); break; }
    const kind = r.approval.kind; if (kind === 'patch' && !rejected) { rejected = true; await card.locator('summary:has-text("Ask for a different change")').click(); await card.locator('textarea[aria-label="What should be different?"]').fill('Percent means of the price.'); await card.locator('details button:has-text("Ask for a different change")').click(); continue; }
    const seen = card.locator('label.inline:has-text("I have looked"), label.inline:has-text("I know")').locator('input'); if (await seen.count()) await seen.first().check();
    await card.locator('button.primary').first().click(); await p.waitForTimeout(600); const t = await p.innerText('#toasts'); if (t) console.log('  page says', JSON.stringify(t));
  }
  // markers
  const csrf = (await L.json(p, '/api/auth/me')).csrf_token, mark = '<img src=x data-mark=1><b data-mark=1>m</b><script data-mark=1></scr' + 'ipt>';
  const call = (m, u, b) => p.evaluate(async ([m, u, b, t]) => { const r = await fetch(u, { method: m, headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': t }, body: JSON.stringify(b) }); return r.json().catch(() => r.status); }, [m, u, b, csrf]);
  await call('PATCH', '/api/conversations/c_a', { title: mark }); await call('PUT', `/api/projects/${P1}/files/content`, { path: 'a<b data-mark=1>.md', content: `# ${mark}\n\nHigh tide ${mark}\n` }); await call('PATCH', `/api/projects/${P1}`, { name: mark }); await call('POST', `/api/projects/${P1}/memory`, { kind: 'decision', text: mark }); await call('POST', '/api/tasks', { objective: mark, status: 'open' }); await call('POST', `/api/projects/${P1}/index`, {});
  let bad = 0, n = 0; for (const h of ['#/chat/c_a', `#/documents/${P1}`, '#/code', `#/agent/memory/${P1}`, '#/reviews/tasks', '#/tasks', '#/reviews/new', '#/admin/status', '#/admin/audit']) { await p.evaluate((x) => sessionStorage.setItem('code.project', x), P1); await L.go(p, h); if (h === '#/chat/c_a') { await p.selectOption('[aria-label=Provider]', 'slow'); await p.waitForTimeout(300); await p.fill('[aria-label=Message]', `${mark} [l](javascript:void(1)) [d](data:text/html,x) $\\href{javascript:1}{x}$ \`${mark}\`\n\n| ${mark} |\n|---|\n| ${mark} |`); await p.keyboard.press('Enter'); await p.waitForTimeout(3500); }
    const r = await p.evaluate(() => [document.querySelectorAll('[data-mark]').length, [...document.querySelectorAll('a[href]')].filter((a) => /^(javascript|data):/i.test(a.getAttribute('href'))).length, document.body.innerText.includes('data-mark')]); n++; if (r[0] || r[1]) bad++; console.log('  markers', h, JSON.stringify(r)); }
  console.log(bad || dialogs ? 'DEFECT markup was drawn' : `PASS markers stayed text on ${n} pages`); console.log(p.log.filter((x) => /pageerror|HTTP [45]/.test(x)).slice(0, 8)); await browser.close();
})();
