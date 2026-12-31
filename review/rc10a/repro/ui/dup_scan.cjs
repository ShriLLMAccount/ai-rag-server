// Purpose: systematic look for buttons that send the same change twice on a double click while the server is slow.
// Every visible button of every page (and every action button of the dialog it opens) is double-clicked on a freshly loaded page; every
// changing request is held for 900 ms and then dropped before it reaches the server, so the scan itself changes nothing.
// Lists all buttons that sent the same method+URL+body twice (an "unguarded" button). Whether that harms is checked in dup_effects.cjs.
// How: python run.py dup_scan.cjs     Demonstrates an existing defect of RC9.
const L = require('./lib.cjs');
(async () => {
  const { browser, context } = await L.start();
  const p = await L.page(context);
  await L.login(p);
  const csrf = (await L.json(p, '/api/auth/me')).csrf_token;
  const call = (m, u, b) => p.evaluate(async ([m, u, b, t]) => { const r = await fetch(u, { method: m, headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': t }, body: JSON.stringify(b || {}) }); const x = await r.text(); try { return JSON.parse(x); } catch { return x; } }, [m, u, b, csrf]);
  // states that offer decisions
  const run = await call('POST', '/api/projects/p_00000000000000000000000000000002/agent/runs', { request: 'discounted(200, 10) must be 180.', kind: 'bugfix', roles: { default: { provider_id: 'coder' } }, add_tests: false, strategy: 'standard', plan: 'always', acceptance_tests: 'never', key: 'k1' });
  await call('POST', '/api/projects/p_00000000000000000000000000000001/memory', { kind: 'decision', text: 'Fares are whole euros.' });
  await call('POST', '/api/projects/p_00000000000000000000000000000001/index');
  const spec = await call('POST', '/api/projects/p_00000000000000000000000000000001/specifications', { title: 'Spec', text: '# One\n\n- do a\n\n# Two\n\n- do b\n' });
  await call('POST', '/api/tasks', { objective: 'o', status: 'open' });
  await L.wait(1500);
  const pages = ['#/start', '#/chat', '#/chat/c_a', '#/documents/p_00000000000000000000000000000001', '#/code|assistant', '#/code|agent', '#/code|patches', '#/code|run', '#/code|git', '#/code|search', `#/agent/run/${run.id}`, '#/agent/new/p_00000000000000000000000000000002', '#/agent/specs/new', '#/agent/memory/p_00000000000000000000000000000001', '#/reviews', '#/reviews/new', '#/reviews/workflows', '#/reviews/tasks', '#/tasks', '#/evaluation', '#/evaluation/new', '#/admin/status', '#/admin/providers', '#/admin/embeddings', '#/admin/usage', '#/admin/costs', '#/admin/workers', '#/admin/batch'];
  let sent = [];
  await context.route('**/api/**', async (r) => {
    const q = r.request();
    if (['GET', 'HEAD'].includes(q.method())) return r.continue();
    if (/search$|preview$|\/check$|auth/.test(q.url())) return r.continue();
    sent.push(`${q.method()} ${q.url().replace(L.BASE, '')} ${(q.postData() || '').slice(0, 300)}`);
    await L.wait(900); r.abort().catch(() => {});
  });
  const open = async (at) => {
    const [hash, tab] = at.split('|');
    await p.evaluate(([t]) => { sessionStorage.clear(); sessionStorage.setItem('code.project', 'p_00000000000000000000000000000001'); if (t) sessionStorage.setItem('code.tab', t); }, [tab]);
    await p.goto('about:blank'); await p.goto(L.BASE + '/' + hash);
    await p.waitForSelector('#topbar:not([hidden])'); await p.waitForTimeout(450);
    await p.evaluate(() => document.querySelectorAll('#view details').forEach((d) => { d.open = true; }));
    if (tab === 'patches') { await p.click('.tab-body ul a').catch(() => {}); await p.waitForTimeout(250); }
    if (tab === 'run') await p.fill('[aria-label=Command]', 'python a.py');
    if (tab === 'git') await p.fill('.tab-body textarea', 'message');
    if (hash === '#/agent/new/p_00000000000000000000000000000002') await p.fill('form textarea >> nth=0', 'Do it');
    if (hash.startsWith('#/agent/memory')) await p.fill('#view textarea >> nth=0', 'A fact').catch(() => {});
    if (hash === '#/chat/c_a') await p.fill('[aria-label=Message]', 'Hello');
    if (hash === '#/reviews/new') await p.fill('textarea >> nth=1', 'text');
    if (hash === '#/agent/specs') { await p.fill('form textarea, #view textarea >> nth=0', '# A\n\n- b').catch(() => {}); }
  };
  const SEL = '#view button:visible, #view [role=menuitem]:visible';
  const dups = new Map(); let tried = 0, mutating = 0; const guarded = new Set();
  const note = (where) => {
    const n = {}; for (const s of sent) n[s] = (n[s] || 0) + 1;
    for (const [s, k] of Object.entries(n)) { mutating++; if (k > 1) dups.set(where + '  ->  ' + s.slice(0, 130), k); else guarded.add(where + '  ->  ' + s.split(' ').slice(0, 2).join(' ')); }
  };
  const only = process.argv[2];
  for (const at of pages.filter((x) => !only || x.includes(only))) {
    await open(at);
    const names = await p.$$eval(SEL.replaceAll(':visible', ''), (e) => e.filter((x) => x.getClientRects().length).map((x) => (x.disabled ? '!' : '') + (x.getAttribute('aria-label') || x.textContent).trim().slice(0, 50)));
    const seen = {};
    for (let i = 0; i < Math.min(names.length, 70); i++) {
      if (names[i].startsWith('!') || (seen[names[i]] = (seen[names[i]] || 0) + 1) > 1) continue;
      await open(at); sent = []; tried++;
      const b = p.locator(SEL).nth(i);
      try { await b.dblclick({ timeout: 1500, force: false }); } catch (e) { /* the second click may hit something else, that is fine */ }
      await p.waitForTimeout(300);
      note(`${at} [${names[i]}]`);
      // a dialog, or a menu
      for (const kind of ['.modal', '[role=menu]']) {
        const inner = kind === '.modal' ? '.modal-actions button:not(.leave)' : '[role=menuitem]';
        const n = await p.locator(`${kind} ${inner}`).count();
        for (let j = 0; j < n; j++) {
          await open(at); sent = [];
          try { await p.locator(SEL).nth(i).click({ timeout: 1500 }); await p.waitForTimeout(200);
            for (const f of await p.locator('.modal input:not([type=checkbox]):not([type=file]):not([type=number]):visible, .modal textarea:visible').all()) if (!(await f.inputValue()) && await f.isEnabled()) await f.fill('zz');
            const x = p.locator(`${kind} ${inner}`).nth(j), label = await x.textContent(); tried++;
            await x.dblclick({ timeout: 1500 }); await p.waitForTimeout(300);
            // menu item that opened a dialog
            const m = p.locator('.modal-actions button:not(.leave)').first();
            if (!sent.length && await m.count()) { for (const f of await p.locator('.modal input:not([type=checkbox]):not([type=file]):visible, .modal textarea:visible').all()) if (!(await f.inputValue())) await f.fill('zz'); await m.dblclick({ timeout: 1500 }); await p.waitForTimeout(300); }
            note(`${at} [${names[i]}] > [${label}]`);
          } catch (e) { /* not reachable */ }
        }
      }
    }
    console.log('scanned', at, names.length, 'buttons');
  }
  console.log(`\nbuttons double-clicked: ${tried}; changing requests seen (distinct): ${mutating}; sent once: ${guarded.size}; sent twice: ${dups.size}`);
  console.log('SENT ONCE'); for (const g of guarded) console.log('  ', g);
  console.log('SENT TWICE'); for (const [d, k] of dups) console.log('  DEFECT', k, d);
  await browser.close();
})();
