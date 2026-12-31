// Purpose: an old page (no dialog open, just a tab that was loaded earlier) and settings that were changed elsewhere meanwhile. Provider in the
// cloud (invented address, never contacted): tab B allows only public data and only free models; tab A then opens Edit, corrects the name, saves.
// How: python run.py stale.cjs      DEFECT lines show existing defects of RC9.
const L = require('./lib.cjs');
(async () => {
  const { browser, context } = await L.start(); const a = await L.page(context); await L.login(a);
  const csrf = (await L.json(a, '/api/auth/me')).csrf_token;
  const put = (over, cfg) => a.evaluate(async ([o, c, t]) => (await fetch('/api/providers/far', { method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': t }, body: JSON.stringify({ id: 'far', kind: 'openai_compatible', display_name: 'Far', locality: 'cloud', base_url: 'https://inference.example.invalid/v1', enabled: true, priority: 100, ...o, config: { keyless: true, models: ['m'], default_model: 'm', ...c } }) })).status, [over, cfg, csrf]);
  console.log('set up', await put({ approved_classifications: ['public', 'private'] }, { may_cost: true }));
  const now = async () => { const x = (await L.json(a, '/api/providers')).find((y) => y.id === 'far'); return { approved: x.approved_classifications, rule: x.cost_rule, enabled: x.enabled }; };
  await a.goto(L.BASE + '/#/admin/providers'); await a.waitForSelector('[data-provider=far]');
  console.log('changed elsewhere (as in another tab)', await put({ approved_classifications: ['public'], enabled: false }, { free_only: true }), JSON.stringify(await now()));
  await L.wait(500);
  await a.click('[data-provider=far] >> text=Edit'); await a.waitForSelector('.modal'); await a.waitForTimeout(300);
  await a.locator('.modal label:has-text("Name") input').first().fill('Far away'); await a.click('.modal-actions .primary'); await a.waitForTimeout(900);
  const dialogs = await a.locator('.modal h2').allInnerTexts();
  const x = await now(); console.log('after a rename in the older page:', JSON.stringify(x), '| dialogs still open:', JSON.stringify(dialogs), '| page says:', JSON.stringify(await a.innerText('#toasts')));
  console.log(x.approved.includes('private') || x.rule !== 'free_only' || x.enabled ? 'DEFECT withdrawn approval / cost rule / switch came back without a question' : 'PASS');
  await a.keyboard.press('Escape');
  console.log(await a.log.filter((y) => /pageerror/.test(y)));
  await browser.close();
})();
