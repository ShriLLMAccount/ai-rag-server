// Purpose: what a double click really leaves behind when the answer of the server takes 700 ms (slow network, busy laptop). Requests are NOT
// dropped here: each changing request is held 700 ms and then goes to the server. Counts the objects before and after through the API/page.
// How: python run.py dup_effects.cjs [delay in ms, default 700]      DEFECT lines show existing defects of RC9.
const DELAY = Number(process.argv[2] || 700), L = require('./lib.cjs'), seed = require('./seed.cjs');
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context); await L.login(p); const s = await seed(L, p);
  await s.call('POST', '/api/conversations', { title: 'edits', mode: 'code', project_id: 'p_00000000000000000000000000000001', provider_id: 'llm' });
  let sent = [];
  await context.route('**/api/**', async (r) => { const q = r.request(); if (q.method() === 'GET') return r.continue(); sent.push(`${q.method()} ${q.url().replace(L.BASE, '')}`); await L.wait(DELAY); r.continue().catch(() => {}); });
  const n = async (path, f = (x) => x.length) => f(await L.json(p, path));
  const tab = async (t, proj = 'p_00000000000000000000000000000001') => { await p.evaluate(([t, x]) => { sessionStorage.setItem('code.project', x); sessionStorage.setItem('code.tab', t); }, [t, proj]); await L.go(p, '#/start'); await L.go(p, '#/code'); await p.waitForTimeout(400); };
  const check = async (what, count, act, want = 1) => {
    sent = []; const a = await count(); let err = '';
    try { await act(); } catch (e) { err = e.message.split('\n')[0]; }
    await p.waitForTimeout(3200); const b = await count(), made = b - a, toast = (await p.innerText('#toasts')).replace(/\n/g, ' | ');
    console.log(`${made === want ? (sent.length > 1 && new Set(sent).size < sent.length ? 'sent twice, one result' : 'PASS') : 'DEFECT'}  ${what}: ${made} made, wanted ${want}; requests ${sent.length}${toast ? '; page says: ' + toast.slice(0, 140) : ''}${err ? ' ERR ' + err : ''}`);
    await p.keyboard.press('Escape');
  };
  await L.go(p, '#/chat');
  await check('New conversation (side bar)', () => n('/api/conversations?mode=chat'), () => p.dblclick('.sidebar button.primary'));
  await tab('run');
  await check('Run a command', () => n('/api/projects/p_00000000000000000000000000000001/executions', (x) => x.items.length), async () => { await p.fill('[aria-label=Command]', 'python a.py >> ran.txt; echo x >> ran.txt'); await p.dblclick('.tab-body button.primary >> nth=0'); });
  console.log('   lines written by the command:', await n('/api/projects/p_00000000000000000000000000000001/files/content?path=ran.txt', (x) => (x.content || '').split('\n').filter(Boolean).length));
  await check('Run a command with Enter pressed twice', () => n('/api/projects/p_00000000000000000000000000000001/executions', (x) => x.items.length), async () => { await p.fill('[aria-label=Command]', 'python a.py'); await p.focus('[aria-label=Command]'); await p.keyboard.press('Enter'); await p.keyboard.press('Enter'); });
  await L.go(p, '#/agent/memory/p_00000000000000000000000000000001');
  await check('Add to the project memory', () => n('/api/projects/p_00000000000000000000000000000001/memory', (x) => x.items.length), async () => { await p.locator('#view textarea').last().fill('The quay opens at six.'); await p.locator('#view button.primary').last().dblclick(); });
  await L.go(p, '#/agent/specs/new');
  await check('Keep this specification', () => n('/api/specifications').catch(() => n('/api/projects/p_00000000000000000000000000000001/specifications')), async () => { await p.selectOption('form [aria-label=Project]', 'p_00000000000000000000000000000001', { timeout: 4000 }); await p.fill('[aria-label=Specification]', '# Milestone 1\n\n- the list has pages\n\n# Milestone 2\n\n- the list has a search\n'); await p.waitForTimeout(2200); await p.locator('form button[type=submit]').dblclick({ timeout: 4000 }); });
  await tab('git');
  await check('Commit', () => n('/api/projects/p_00000000000000000000000000000001/git/log?limit=100'), async () => { await p.fill('.tab-body textarea', 'my change'); await p.dblclick('.tab-body button.primary'); });
  await L.go(p, `#/agent/run/${s.run.id}`); await p.waitForTimeout(500);
  await check('Approve plan (agent)', () => n(`/api/agent/runs/${s.run.id}/events`, (x) => x.filter((e) => /approv|decid/i.test(e.type + e.message) && e.actor === 'user').length), async () => { await p.dblclick('text=Approve plan'); });
  await L.go(p, '#/reviews/new');
  await check('Start a review', () => n('/api/workflow-runs'), async () => { await p.locator('form textarea').nth(1).fill('x = 1'); await p.dblclick('text=Check and start'); await p.waitForTimeout(1800); await p.locator('.modal-actions .primary').last().dblclick(); });
  await L.go(p, '#/reviews/new');
  await check('Start a review (double click on "Check and start", then one click on "Start review" in every dialog that is there)', () => n('/api/workflow-runs'), async () => { await p.locator('form textarea').nth(1).fill('y = 1'); await p.dblclick('text=Check and start'); await p.waitForTimeout(1800); console.log('   dialogs on the page:', await p.locator('.modal').count()); await p.locator('.modal-actions .primary').last().click(); await p.waitForTimeout(500); });
  console.log('   dialogs still open:', await p.locator('.modal').count());
  console.log(p.log.filter((x) => /pageerror|HTTP [45]/.test(x)).slice(-12));
  await browser.close();
})();
