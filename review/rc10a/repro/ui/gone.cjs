// Purpose: a message sent to a conversation that was deleted in another tab.   How: python run.py gone.cjs    DEFECT shows existing behaviour of RC9.
const L = require('./lib.cjs');
(async () => {
  const { browser, context } = await L.start(); const p = await L.page(context); await L.login(p, 'admin', '#/chat/c_b'); await p.waitForSelector('[aria-label=Message]');
  const csrf = (await L.json(p, '/api/auth/me')).csrf_token; await p.evaluate((t) => fetch('/api/conversations/c_b', { method: 'DELETE', headers: { 'X-CSRF-Token': t } }), csrf);
  await p.fill('[aria-label=Message]', 'a long question'); await p.keyboard.press('Enter'); await p.waitForTimeout(12000);
  const t = await p.innerText('.messages'); console.log(/Waiting for the model/.test(t) ? 'DEFECT 12 s after the refusal the page still says "Waiting for the model…"' : 'PASS', '| field:', JSON.stringify(await p.inputValue('[aria-label=Message]')), '| toasts now:', JSON.stringify(await p.innerText('#toasts')));
  await browser.close();
})();
