// Purpose: how long a conversation of AIRAG_LONG*2 messages, a large document list and a long file take to show; how much one drawing costs
// while an answer arrives.   How: AIRAG_LONG=300 python run.py perf.cjs
const L = require('./lib.cjs');
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context); await L.login(p, 'admin', '#/chat');
  await p.waitForSelector('.conv-list a');
  const n = (await L.json(p, '/api/conversations/c_long')).messages.length;
  const t = async (what, act, ready) => { await p.evaluate(() => { window.__long = []; if (!window.__po) { window.__po = new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__long.push(e.duration); }); window.__po.observe({ entryTypes: ['longtask'] }); } }); const a = Date.now(); await act(); while (!(await p.evaluate(ready))) { if (Date.now() - a > 60000) throw new Error('timeout ' + what); await p.waitForTimeout(10); } const ms = Date.now() - a; await p.waitForTimeout(200); const long = await p.evaluate(() => window.__long); console.log(`${what}: ${ms} ms, longest task ${Math.round(Math.max(0, ...long))} ms, sum ${Math.round(long.reduce((x, y) => x + y, 0))} ms`); };
  await t(`open a conversation with ${n} messages`, () => p.evaluate(() => { location.hash = '#/chat/c_long'; }), `document.querySelectorAll('.msg').length >= ${n}`);
  console.log('DOM nodes', await p.evaluate(() => document.querySelectorAll('*').length));
  await t('change the model (whole conversation is drawn again)', async () => { await p.selectOption('[aria-label=Provider]', 'slow'); }, "document.querySelector('[aria-label=Provider]').value === 'slow'");
  await t('type 20 letters', async () => { await p.focus('[aria-label=Message]'); await p.keyboard.type('abcdefghijklmnopqrst'); }, 'true');
  await t('send and receive a short answer', async () => { await p.selectOption('[aria-label=Provider]', 'llm'); await p.waitForTimeout(500); await p.fill('[aria-label=Message]', 'Hi'); await p.keyboard.press('Enter'); await p.waitForTimeout(300); }, "document.querySelector('.composer .danger').hidden && [...document.querySelectorAll('.msg.assistant')].at(-1).innerText.includes('Reply to')");
  // a long file
  const csrf = (await L.json(p, '/api/auth/me')).csrf_token;
  const put = (path, content) => p.evaluate(async ([path, content, t]) => (await fetch('/api/projects/p_00000000000000000000000000000001/files/content', { method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': t }, body: JSON.stringify({ path, content }) })).status, [path, content, csrf]);
  for (const [name, lines] of [['k2.py', 2000], ['k20.py', 20000]]) {
    console.log('PUT', name, await put(name, 'def f(x):  # words "text" 12\n    return x + 1\n'.repeat(lines / 2)));
    await p.evaluate(() => sessionStorage.setItem('code.project', 'p_00000000000000000000000000000001')); await L.go(p, '#/start'); await L.go(p, '#/code'); await p.waitForSelector(`.node:has-text("${name}")`);
    await t(`open a file of ${lines} lines`, () => p.click(`.node:has-text("${name}")`), `document.querySelector('textarea.editor') && document.querySelector('textarea.editor').value.length > ${lines * 10}`);
    await t('type 20 letters in it', async () => { await p.focus('textarea.editor'); await p.keyboard.type('abcdefghijklmnopqrst'); }, 'true');
  }
  await browser.close();
})();
