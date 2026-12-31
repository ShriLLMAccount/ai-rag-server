// Purpose: main journeys with the keyboard alone: is every stop visible and marked, is there a trap, do dialogs keep and give back the focus,
// does Escape work, can menu, tree, tabs and editor be used.   How: python run.py keyboard.cjs
const L = require('./lib.cjs');
const P1 = 'p_00000000000000000000000000000001';
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context);
  const at = () => p.evaluate(() => { const e = document.activeElement; if (!e || e === document.body) return null; const b = e.getBoundingClientRect(), s = getComputedStyle(e);
    const cx = Math.min(innerWidth - 1, Math.max(0, b.x + b.width / 2)), cy = Math.min(innerHeight - 1, Math.max(0, b.y + b.height / 2)), top = document.elementFromPoint(cx, cy);
    return { n: `${e.localName}:${(e.getAttribute('aria-label') || (e.labels && e.labels[0] && e.labels[0].textContent) || e.textContent || e.placeholder || '').trim().slice(0, 34)}`, ring: s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0, seen: b.width > 0 && b.bottom > 0 && b.top < innerHeight && b.right > 0 && b.left < innerWidth && !!top && (e.contains(top) || top.contains(e) || (e.labels && [...e.labels].some((l) => l.contains(top)))) }; });
  const say = (ok, what, more = '') => console.log(ok ? 'PASS  ' : 'DEFECT', what, more);
  const press = async (k, n = 1) => { for (let i = 0; i < n; i++) await p.keyboard.press(k); };
  await p.goto(L.BASE); await p.waitForSelector('form');
  await p.keyboard.type('admin'); await press('Tab'); await p.keyboard.type(L.PW); await press('Enter'); await p.waitForSelector('#topbar:not([hidden])'); say(true, 'sign in with the keyboard');
  for (const hash of ['#/start', '#/chat/c_a', `#/documents/${P1}`, '#/code', `#/agent/new/${P1}`, '#/reviews/new', '#/tasks', '#/admin/providers', '#/admin/status', '#/evaluation']) {
    await p.goto('about:blank'); await p.goto(L.BASE + '/' + hash); await p.waitForSelector('#topbar:not([hidden])'); await p.waitForTimeout(700);
    const noring = new Set(), hidden = new Set(); let steps = 0, first = null, end = 'more than 150 stops', stuck = 0, last = '';
    for (; steps < 150; steps++) { await press('Tab'); const x = await at(); if (!x) { end = 'reached the end'; break; } first = first || x.n; if (!x.ring) noring.add(x.n); if (!x.seen) hidden.add(x.n); stuck = x.n === last ? stuck + 1 : 0; last = x.n; if (stuck > 6) { end = 'STUCK at ' + x.n; break; } }
    say(!noring.size && !hidden.size && !end.startsWith('STUCK'), `tab through ${hash}`, `${steps} stops, first "${first}", ${end}${noring.size ? ', no ring: ' + [...noring].slice(0, 5).join(' ; ') : ''}${hidden.size ? ', not in sight: ' + [...hidden].slice(0, 5).join(' ; ') : ''}`);
  }
  // dialog: focus stays inside, Escape, back to the opener
  await p.goto('about:blank'); await p.goto(L.BASE + '/#/chat/c_a'); await p.waitForSelector('[aria-label=Message]');
  await p.focus('.chat-header button:has-text("Settings")'); await press('Enter'); await p.waitForSelector('.modal'); let out = false;
  for (let i = 0; i < 25; i++) { await press('Tab'); if (!(await p.evaluate(() => !!document.activeElement.closest('.modal')))) out = true; }
  say(!out, 'dialog keeps the focus (25 x Tab)'); await press('Shift+Tab', 3); await press('Escape'); await p.waitForTimeout(200);
  say(!(await p.locator('.modal').count()) && /Settings/.test((await at() || {}).n), 'Escape closes it and gives the focus back', JSON.stringify(await at()));
  await p.focus('.chat-header .menu-button'); await press('Enter'); await press('ArrowDown', 2); const m = (await at()).n; await press('Escape'); say(/menu|button/.test(m) && /More about/.test((await at()).n), 'menu: arrows, Escape, focus back', m);
  await p.focus('[aria-label=Message]'); await p.keyboard.type('What is new?'); await press('Enter'); await p.waitForTimeout(1500); say(/Message/.test((await at() || {}).n), 'after sending the focus is still in the field', JSON.stringify(await at()));
  // files: tree, open, edit, save, leave
  await L.go(p, '#/code'); await p.waitForSelector('.node'); await press('Control+p'); say(/Find a file/.test((await at()).n), 'Ctrl+P'); await p.keyboard.type('a.py'); await press('Enter'); await p.waitForSelector('textarea.editor'); await p.waitForTimeout(300);
  console.log('      focus after the file was opened:', JSON.stringify(await at()));
  await p.focus('textarea.editor'); await press('Control+End'); await p.keyboard.type('z = 1'); await press('Control+s'); await p.waitForTimeout(500);
  say(((await L.json(p, `/api/projects/${P1}/files/content?path=a.py`)).content || '').includes('z = 1'), 'edit and save with Ctrl+S'); await press('Escape'); await press('Tab'); say(!/Editor/.test((await at() || { n: '' }).n), 'Escape, Tab leaves the editor', JSON.stringify(await at()));
  await p.focus('.tabs [role=tab][aria-selected=true]'); await press('ArrowRight'); await p.waitForTimeout(400); const t = await at(); say(t && /Patches/.test(t.n), 'tool tabs with the arrow keys', JSON.stringify(t));
  await press('Tab'); await press('Enter'); await p.waitForTimeout(500); say(await p.locator('text=Approve & apply').count() > 0, 'open a patch with the keyboard', JSON.stringify(await at()));
  await p.focus('text=Approve & apply'); await press('Enter'); await p.waitForSelector('.modal'); await press('Escape'); await p.waitForTimeout(200); say(/Approve/.test((await at() || { n: '' }).n), 'patch: Escape at the question applies nothing', (await L.json(p, `/api/projects/${P1}/patches`))[0].status);
  console.log(p.log.filter((x) => /pageerror/.test(x))); await browser.close();
})();
