// Purpose: what the page says when the server fails: every changing action answered with HTTP 500 or cut off, a slow list, offline, the server
// killed in the middle of an answer and started again. Success messages after a failure are defects.
// How: python run.py failures.cjs
const L = require('./lib.cjs'), { spawn } = require('child_process');
const P1 = 'p_00000000000000000000000000000001';
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context); await L.login(p); let mode = '';
  await context.route('**/api/**', async (r) => { const q = r.request(); if (!mode || q.method() === 'GET') return r.continue(); return mode === '500' ? r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"internal error"}' }) : r.abort(); });
  const act = async (what, hash, fn, tab) => { for (mode of ['500', 'cut']) { const m = mode; mode = ''; await p.evaluate(([t, x]) => { sessionStorage.setItem('code.project', x); if (t) sessionStorage.setItem('code.tab', t); }, [tab, P1]); await p.goto('about:blank'); await p.goto(L.BASE + '/' + hash); await p.waitForSelector('#topbar:not([hidden])'); await p.waitForTimeout(600); mode = m; let e = ''; try { await fn(); } catch (x) { e = x.message.split('\n')[0]; } await p.waitForTimeout(500);
    const said = [await p.innerText('#toasts'), ...(await p.locator('.complaint, .failed').allInnerTexts())].join(' | ').replace(/\n/g, ' | ').trim(); const good = await p.locator('.toast.ok').count(); mode = ''; console.log(good || !said ? 'DEFECT' : 'PASS  ', what, m, '->', JSON.stringify(said.slice(0, 130)), e ? 'ERR ' + e : ''); } };
  await act('new conversation', '#/chat', () => p.click('.sidebar .primary'));
  await act('change the provider', '#/chat/c_a', async () => { await p.selectOption('[aria-label=Provider]', 'slow'); await p.waitForTimeout(300); console.log('       shown after the failure:', await p.inputValue('[aria-label=Provider]')); });
  await act('save a file', '#/code', async () => { await p.click('.node[data-key="a.py"]'); await p.waitForSelector('textarea.editor'); await p.fill('textarea.editor', 'q = 1\n'); await p.keyboard.press('Control+s'); await p.waitForTimeout(300); console.log('       still marked unsaved:', await p.locator('.dirty').innerText()); });
  await p.evaluate(() => Object.keys(sessionStorage).filter((k) => k.startsWith('unsaved')).forEach((k) => sessionStorage.removeItem(k)));
  p.on('dialog', (d) => d.accept());
  await act('apply a patch', '#/code', async () => { await p.click('.tab-body ul a'); await p.click('text=Approve & apply'); await p.click('.modal-actions .primary'); }, 'patches');
  await act('project memory', `#/agent/memory/${P1}`, async () => { await p.fill('[aria-label=Text]', 'A fact'); await p.click('#view button.primary'); });
  await act('backup', '#/admin/status', () => p.click('text=Make a backup now'));
  await act('handoff record', '#/reviews/tasks', async () => { await p.click('text=New record'); await p.fill('.modal textarea >> nth=0', 'A long text that took ten minutes'); await p.click('.modal-actions .primary'); await p.waitForTimeout(400); console.log('       dialog with the typed text still there:', await p.locator('.modal').count() > 0); });
  await act('change password', '#/chat', async () => { await p.click('#whoami'); await p.click('#btn-password'); await p.fill('.modal input >> nth=0', 'x'); await p.fill('.modal input >> nth=1', 'y'.repeat(14)); await p.click('.modal-actions .primary'); });
  // offline while a list is asked for
  await L.go(p, '#/start'); await context.setOffline(true); await L.go(p, '#/tasks'); console.log('offline, page Tasks ->', JSON.stringify((await p.innerText('#view')).slice(0, 110))); await context.setOffline(false); await p.waitForTimeout(6000); console.log('  online again ->', JSON.stringify((await p.innerText('#view')).slice(0, 50)));
  // killed in the middle of an answer
  await p.goto('about:blank'); await p.goto(L.BASE + '/#/chat/c_b'); await p.waitForSelector('[aria-label=Message]'); await p.selectOption('[aria-label=Provider]', 'slow'); await p.waitForTimeout(400); await p.fill('[aria-label=Message]', 'Tell me a long story'); await p.keyboard.press('Enter'); await p.waitForTimeout(1500);
  process.kill(Number(process.env.SRV_PID), 'SIGKILL'); await p.waitForTimeout(1500); await p.fill('[aria-label=Message]', 'typed while it was away').catch(() => {}); console.log('killed ->', JSON.stringify((await p.innerText('.messages')).slice(-170)), '| Send disabled:', await p.locator('.composer .primary').isDisabled());
  const [cmd, ...args] = process.env.SERVER.split('\n'), again = spawn(cmd, args, { env: process.env, stdio: 'ignore' }); await p.waitForTimeout(12000);
  console.log('started again ->', JSON.stringify((await p.innerText('.messages')).slice(-230)), '| field:', await p.inputValue('[aria-label=Message]'), '| server:', (await L.json(p, '/api/conversations/c_b')).messages.slice(-2).map((m) => `${m.role} ${m.status}`));
  again.kill('SIGKILL'); console.log(p.log.filter((x) => /pageerror/.test(x))); await browser.close();
})();
