// Purpose: long lists: are all conversations reachable, how long do the lists take.   How: AIRAG_MANY=1500 python run.py lists.cjs
const L = require('./lib.cjs'), P2 = 'p_00000000000000000000000000000002';
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context); await L.login(p, 'admin', '#/start'); await p.waitForTimeout(500);
  const t = async (what, hash, sel) => { const a = Date.now(); await p.evaluate((h) => { location.hash = h; }, hash); await p.waitForSelector(sel, { timeout: 40000 }); console.log(what, Date.now() - a, 'ms'); };
  await t('chat list', '#/chat', '.conv-list a'); const shown = await p.locator('.conv-list a').count(); console.log('conversations shown', shown, 'of 1503');
  console.log('a word at the end of the list:', JSON.stringify((await p.locator('.conv-list li').last().innerText()).slice(0, 80)));
  await p.fill('[aria-label="Search conversations"]', 'many 3'); await p.waitForTimeout(900); console.log('search "many 3":', await p.locator('.conv-list a').count(), 'of', [...Array(1500).keys()].filter((i) => `many ${i}`.startsWith('many 3')).length);
  await p.fill('[aria-label="Search conversations"]', 'many 0'); await p.waitForTimeout(900); console.log('the oldest is found by a search:', await p.locator('.conv-list a', { hasText: /^many 0$/ }).count());
  await p.evaluate((x) => sessionStorage.setItem('code.project', x), P2); await t('code page, 1500 files in the project', '#/code', '.node'); const a = Date.now(); await p.click('.node[data-key=many]'); await p.waitForSelector('.node[data-key="many/f9.txt"]'); console.log('open the folder', Date.now() - a, 'ms, rows', await p.locator('.node').count());
  await L.go(p, `#/documents/${P2}`); await p.waitForSelector('text=Update index'); const b = Date.now(); await p.click('text=Update index'); await p.waitForSelector('.doc-list li', { timeout: 40000 }); console.log('index 1505 files and show', Date.now() - b, 'ms; rows', await p.locator('.doc-list li').count(), await p.locator('.chip-button').first().innerText());
  await browser.close();
})();
