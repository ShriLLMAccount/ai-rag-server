// Purpose: how long the page is blocked for each key in the editor, by length of the file (median and maximum of 15 keys, 250 ms apart).
// How: python run.py editor_speed.cjs
const L = require('./lib.cjs'), P1 = 'p_00000000000000000000000000000001';
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context); await L.login(p); const csrf = (await L.json(p, '/api/auth/me')).csrf_token;
  for (const lines of [200, 1000, 2000, 5000, 20000]) {
    const path = `k${lines}.py`, content = 'def f(x):  # words "text" 12\n    return x + 1\n'.repeat(lines / 2);
    await p.evaluate(async ([u, path, content, t]) => fetch(u, { method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': t }, body: JSON.stringify({ path, content }) }), [`/api/projects/${P1}/files/content`, path, content, csrf]);
    await p.evaluate((x) => { sessionStorage.clear(); sessionStorage.setItem('code.project', x); }, P1); await p.goto('about:blank'); await p.goto(L.BASE + '/#/code'); await p.click(`.node[data-key="${path}"]`); await p.waitForSelector('textarea.editor'); await p.waitForTimeout(800);
    await p.focus('textarea.editor'); const ms = [], js = [];
    for (let i = 0; i < 15; i++) { const r = await p.evaluate(async () => { const ta = document.querySelector('textarea.editor'); const a = performance.now(); document.execCommand('insertText', false, 'x'); const b = performance.now(); await new Promise((d) => requestAnimationFrame(() => setTimeout(d))); return [performance.now() - a, b - a]; }); ms.push(r[0]); js.push(r[1]); await p.waitForTimeout(250); }
    const med = (x) => Math.round([...x].sort((a, b) => a - b)[7]); console.log(`${lines} lines, ${Math.round(content.length / 1000)} KB: key to picture median ${med(ms)} ms, max ${Math.round(Math.max(...ms))} ms (script part ${med(js)} ms)`);
  }
  await browser.close();
})();
