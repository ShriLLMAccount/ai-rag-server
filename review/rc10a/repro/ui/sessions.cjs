// Purpose: what the page says and does when the session or the server is not as it expects: wrong password vs server away vs HTTP 500 at
// sign-in; CSRF token of a second tab after a new sign-in; expired session with unsent text; another person signing in to the same tab.
// How: python run.py sessions.cjs      Demonstrates existing behaviour of RC9; lines with DEFECT are findings.
const L = require('./lib.cjs');
(async () => {
  const { browser, context } = await L.start();
  const p = await L.page(context);
  // 1. sign-in while the server fails
  await p.goto(L.BASE); await p.waitForSelector('form');
  const tryLogin = async () => { await p.fill('input[name=username]', 'admin'); await p.fill('input[name=password]', L.PW); await p.click('button[type=submit]'); await p.waitForTimeout(500); return p.innerText('form .error'); };
  await context.route('**/api/auth/login', (r) => r.abort()); console.log('sign-in, server away  ->', JSON.stringify(await tryLogin()));
  await context.unroute('**/api/auth/login');
  await context.route('**/api/auth/login', (r) => r.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"internal error"}' })); console.log('sign-in, HTTP 500     ->', JSON.stringify(await tryLogin()));
  await context.unroute('**/api/auth/login');
  await context.route('**/api/auth/login', (r) => r.fulfill({ status: 503, contentType: 'text/html', body: '<h1>503</h1>' })); console.log('sign-in, proxy 503    ->', JSON.stringify(await tryLogin()));
  await context.unroute('**/api/auth/login');
  await L.login(p);
  // 2. a page load while /me fails once although the session is fine
  await context.route('**/api/auth/me', (r) => r.fulfill({ status: 503, body: 'x' })); await p.goto('about:blank'); await p.goto(L.BASE + '/#/chat/c_a'); await p.waitForTimeout(800);
  console.log('signed in, page loaded while the server answers 503 ->', JSON.stringify((await p.innerText('body')).slice(0, 80)));
  await context.unroute('**/api/auth/me'); await p.waitForTimeout(6500);
  console.log('  6.5 s after the server is back ->', JSON.stringify((await p.innerText('body')).slice(0, 60)), (await p.locator('input[name=password]').count()) ? 'DEFECT still asks for the password although the session is valid' : 'PASS');
  // 3. second tab with an old CSRF token
  await p.goto('about:blank'); await p.goto(L.BASE + '/#/chat/c_a'); await p.waitForSelector('[aria-label=Message]');
  const q = await L.page(context); await q.goto(L.BASE + '/#/chat'); await q.waitForSelector('#account'); await q.click('#whoami'); await q.click('#btn-logout'); await q.waitForSelector('input[name=username]');
  await L.login(q);
  await p.fill('[aria-label=Message]', 'from the first tab'); await p.keyboard.press('Enter'); await p.waitForTimeout(1500);
  console.log('tab 1 after sign-out/in in tab 2, sending ->', JSON.stringify((await p.innerText('.messages')).split('\n').slice(-3).join(' | ')), '| field:', JSON.stringify(await p.inputValue('[aria-label=Message]')));
  await p.waitForTimeout(1000); await p.fill('[aria-label=Message]', 'again'); await p.keyboard.press('Enter'); await p.waitForTimeout(1500);
  console.log('  second try ->', JSON.stringify((await p.innerText('.messages')).split('\n').slice(-3).join(' | ')));
  await L.go(p, '#/admin/providers'); await p.locator('button:has-text("Check connection")').first().click(); await p.waitForTimeout(700);
  console.log('  other action ->', JSON.stringify(await p.innerText('#toasts')));
  // 4. another person signs in to the tab after the session of the first one has ended
  await p.goto('about:blank'); await p.goto(L.BASE + '/#/agent/memory/p_00000000000000000000000000000001'); await p.waitForTimeout(700);
  await p.goto('about:blank'); await p.goto(L.BASE + '/#/chat/c_a'); await p.waitForSelector('[aria-label=Message]'); await p.fill('[aria-label=Message]', 'private draft of admin'); await p.waitForTimeout(600);
  await context.clearCookies(); await L.go(p, '#/documents/p_00000000000000000000000000000001'); await p.waitForTimeout(700);
  console.log('session ended, page ->', JSON.stringify((await p.innerText('body')).slice(0, 40)), 'hash', new URL(p.url()).hash);
  await p.fill('input[name=username]', 'bea'); await p.fill('input[name=password]', L.PW); await p.click('button[type=submit]'); await p.waitForTimeout(900);
  const kept = await p.evaluate(() => Object.entries(sessionStorage).filter(([k, v]) => /draft of admin/.test(v)).map(([k]) => k));
  console.log('bea signed in; text of admin still in this tab:', JSON.stringify(kept), kept.length ? 'DEFECT' : 'PASS', '| page:', JSON.stringify((await p.innerText('#view')).slice(0, 80)));
  console.log(p.log.filter((x) => /pageerror/.test(x)));
  await browser.close();
})();
