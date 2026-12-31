// Purpose: sideways scrolling of the page, and controls that lie outside of the window or are covered, at 390, 768, 1024, 1440 px and at 200 % zoom
// (720x450 CSS px). Screenshots go to OUT.   How: python run.py layout.cjs
const L = require('./lib.cjs'), seed = require('./seed.cjs');
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context); await L.login(p); const s = await seed(L, p);
  const pages = ['#/start', '#/chat', '#/chat/c_a', '#/documents/p_00000000000000000000000000000001', '#/code|assistant', '#/code|patches', '#/code|git', `#/agent/run/${s.run.id}`, '#/agent/new/p_00000000000000000000000000000002', `#/agent/specs/${s.spec.id}`, '#/agent/memory/p_00000000000000000000000000000001', '#/reviews', '#/reviews/new', `#/reviews/runs/${s.review.id}`, '#/tasks', '#/evaluation/new', '#/admin/status', '#/admin/providers', '#/admin/embeddings', '#/admin/usage', '#/admin/costs', '#/admin/audit'];
  let n = 0, bad = 0;
  for (const [name, w, h] of [['390', 390, 844], ['768', 768, 1024], ['1024', 1024, 768], ['1440', 1440, 900], ['zoom200', 720, 450]]) {
    await p.setViewportSize({ width: w, height: h });
    for (const at of pages) {
      const [hash, tab] = at.split('|');
      await p.evaluate(([t]) => { sessionStorage.setItem('code.project', 'p_00000000000000000000000000000001'); if (t) sessionStorage.setItem('code.tab', t); }, [tab]);
      await p.goto('about:blank'); await p.goto(L.BASE + '/' + hash); await p.waitForSelector('#topbar:not([hidden])'); await p.waitForTimeout(500);
      if (tab === 'patches') { await p.click('.tab-body ul a'); await p.waitForTimeout(200); }
      if (tab === 'assistant') { if (w < 700) await p.locator('.explorer-toggle').click().catch(() => {}); await p.locator('.node:has-text("a.py")').click({ timeout: 800 }).catch(() => {}); await p.waitForTimeout(200); }
      const r = await p.evaluate(() => {
        const W = innerWidth, out = { sideways: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - W, off: [], down: document.documentElement.scrollHeight - innerHeight, small: 0 };
        for (const e of document.querySelectorAll('#topbar a, #topbar button, #topbar summary, #view button, #view input, #view select, #view textarea, #view a')) {
          const b = e.getClientRects()[0]; if (!b || !b.width) continue;
          let inScroll = false; for (let x = e.parentElement; x; x = x.parentElement) { const o = getComputedStyle(x).overflowX; if ((o === 'auto' || o === 'scroll') && x.scrollWidth > x.clientWidth + 1) { inScroll = true; break; } }
          if (!inScroll && (b.right > W + 1 || b.left < -1)) out.off.push((e.getAttribute('aria-label') || e.textContent || e.placeholder || e.tagName).trim().slice(0, 30));
          if (b.height < 24 && b.width < 24) out.small++;
        }
        return out; });
      n++; if (r.sideways > 1 || r.off.length || r.down > 2) { bad++; console.log('DEFECT', name, at, JSON.stringify(r)); }
      await p.screenshot({ path: `${process.env.OUT}/lay_${name}_${at.replace(/\W+/g, '_').slice(0, 30)}.png` });
    }
  }
  console.log(`views: ${n}, with sideways scroll or controls outside: ${bad}`); await browser.close();
})();
