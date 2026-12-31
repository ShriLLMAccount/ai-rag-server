// Purpose: axe-core (WCAG 2.x A/AA + best-practice rules) on every page, both colour themes, desktop and phone width, and on open dialogs.
// How: AXE=<node_modules/axe-core/axe.min.js> python run.py axe.cjs        Prints counts by rule and impact, and DEFECT lines per rule.
const L = require('./lib.cjs'), seed = require('./seed.cjs'), fs = require('fs');
(async () => {
  const { browser, context } = await L.start({ bypassCSP: true });
  const p = await L.page(context);
  const rows = []; let checks = 0;
  const look = async (where) => {
    await p.addScriptTag({ path: process.env.AXE }).catch(() => {});
    const r = await p.evaluate(async () => { const r = await axe.run(document, { resultTypes: ['violations', 'incomplete'] }); return r.violations.map((v) => ({ id: v.id, impact: v.impact, tags: v.tags.filter((t) => /wcag|best/.test(t)).join(','), n: v.nodes.length, ex: v.nodes.slice(0, 3).map((n) => n.html.slice(0, 160) + ' :: ' + (n.any[0] || n.all[0] || n.none[0] || {}).message) })); });
    checks++;
    for (const v of r) rows.push({ where, ...v });
  };
  await p.goto(L.BASE); await p.waitForSelector('form'); await look('sign-in light');
  await L.login(p);
  const s = await seed(L, p);
  const pages = ['#/start', '#/chat', '#/chat/c_a', '#/documents/p_00000000000000000000000000000001', '#/code|assistant', '#/code|agent', '#/code|patches', '#/code|run', '#/code|git', '#/code|search', '#/agent', `#/agent/run/${s.run.id}`, '#/agent/new/p_00000000000000000000000000000002', '#/agent/specs', `#/agent/specs/${s.spec.id}`, '#/agent/memory/p_00000000000000000000000000000001', '#/reviews', '#/reviews/new', '#/reviews/workflows', '#/reviews/tasks', `#/reviews/runs/${s.review.id}`, '#/tasks', '#/evaluation', '#/evaluation/new', '#/admin/status', '#/admin/providers', '#/admin/embeddings', '#/admin/usage', '#/admin/costs', '#/admin/workers', '#/admin/jobs', '#/admin/batch', '#/admin/audit'];
  for (const [theme, w] of [['light', 1440], ['dark', 1440], ['light', 390], ['dark', 390]]) {
    await p.setViewportSize({ width: w, height: 900 });
    for (const at of pages.filter((x) => !process.argv[2] || x.includes(process.argv[2]))) { // first argument: only addresses with this text (the whole takes more than two minutes)
      const [hash, tab] = at.split('|');
      await p.evaluate(([t, th]) => { sessionStorage.setItem('code.project', 'p_00000000000000000000000000000001'); localStorage.setItem('theme', th); if (t) sessionStorage.setItem('code.tab', t); }, [tab, theme]);
      await p.goto('about:blank'); await p.goto(L.BASE + '/' + hash); await p.waitForSelector('#topbar:not([hidden])'); await p.waitForTimeout(500);
      if (tab === 'patches') { await p.click('.tab-body ul a'); await p.waitForTimeout(200); }
      await p.evaluate(() => document.querySelectorAll('#view details').forEach((d) => { d.open = true; }));
      if (tab === 'assistant') { await p.click('.node:has-text("a.py")').catch(() => {}); await p.waitForTimeout(200); }
      await look(`${at} ${theme} ${w}`);
      if (w === 1440 && at === '#/admin/providers') { await p.click('text=Add provider'); await p.waitForTimeout(300); await look(`dialog add provider ${theme}`); await p.keyboard.press('Escape'); }
      if (w === 1440 && at === '#/chat/c_a') { await p.click('.chat-header >> text=Settings'); await p.waitForTimeout(200); await look(`dialog conversation settings ${theme}`); await p.keyboard.press('Escape'); await p.click('.chat-header .menu-button'); await look(`menu open ${theme}`); await p.keyboard.press('Escape'); }
      if (at === '#/reviews/new') { await p.click('text=Keep these reviewers'); await p.waitForTimeout(200); await p.keyboard.press('Escape'); }
    }
  }
  const by = {};
  for (const r of rows) { const k = r.id; by[k] = by[k] || { impact: r.impact, tags: r.tags, views: new Set(), nodes: 0, ex: r.ex }; by[k].views.add(r.where); by[k].nodes += r.n; }
  console.log(`axe views checked: ${checks}`);
  for (const [k, v] of Object.entries(by).sort((a, b) => b[1].views.size - a[1].views.size)) console.log(`DEFECT ${k} impact=${v.impact} [${v.tags}] views=${v.views.size} nodes=${v.nodes}\n     e.g. ${[...v.views].slice(0, 4).join(' ; ')}\n     ${v.ex.join('\n     ')}`);
  if (process.env.OUT) fs.writeFileSync(process.env.OUT + '/axe.json', JSON.stringify(rows, null, 1));
  await browser.close();
})();
