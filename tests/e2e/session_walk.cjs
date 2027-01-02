// RC10D.3A: signing in and out with several tabs, two people at one device, sessions that end, and a server that does not answer.
// Driven by tests/e2e/test_browser.py. Env: BASE, OUT, AIRAG_E2E_PASSWORD (of everybody), PYTHON, DATA, PROJECT (of bob). "admin", "bob" and "carol" (who waits after a restore) are there.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const { BASE, OUT = '.', AIRAG_E2E_PASSWORD: PASSWORD, PYTHON, DATA } = process.env;
/** What the administrator does at the machine, in another process, as in reality. */
const airag = (...args) => execFileSync(PYTHON, ['-c', 'from airag.cli import main; import sys; sys.exit(main())', ...args], { env: { ...process.env, AIRAG_DATA_DIR: DATA }, encoding: 'utf8' });
(async () => {
  let failures = 0;
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] });
  const errors = [];
  let context, page;
  const tab = async () => { const p = await context.newPage(); p.setDefaultTimeout(8000); p.on('pageerror', (e) => errors.push(e.message)); return p; };
  const begin = async () => { if (context) await context.close(); context = await browser.newContext({ viewport: { width: 1300, height: 850 } }); page = await tab(); };
  const step = async (name, fn) => {
    try { await begin(); await fn(); console.log('OK  ', name); } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n').slice(0, 3).join(' '));
      await page.screenshot({ path: `${OUT}/fail-${name.replace(/\W+/g, '_')}.png` }).catch(() => {});
    }
  };
  const must = (ok, what) => { if (!ok) throw new Error(what); };
  const fill = async (p, name, password = PASSWORD) => {
    await p.fill('input[name=username]', name);
    await p.fill('input[name=password]', password);
    await p.click('button[type=submit]');
  };
  const enter = async (p, name) => { await p.goto(BASE + '/'); await fill(p, name); await p.waitForSelector(`#whoami:has-text("${name}")`); };
  const out = (p) => p.waitForSelector('input[name=password]');
  const signOut = async (p, button = '#btn-logout') => { await p.click('#whoami'); await p.click(button); };
  const text = (p) => p.evaluate(() => document.body.innerText);
  const stored = (p) => p.evaluate(() => JSON.stringify(Object.entries(sessionStorage)));
  const SECRET = 'the plans that only the administrator knows';
  /** A tab of the administrator with text in the store of the tab, text in a dialog, and a view that only administrators have. */
  const private_ = async (p) => {
    await p.goto(BASE + '/#/admin/status');
    await p.waitForSelector('.page > *');
    await p.evaluate((s) => sessionStorage.setItem('draft:c_1', JSON.stringify({ text: s, files: [] })), SECRET);
    await p.click('#whoami');
    await p.click('#btn-password');
    await p.fill('.modal input[type=password]', 'typed-into-a-dialog');
  };
  const nothingLeft = async (p, kept = false) => {
    const seen = await text(p);
    must(!/Administration|Storage|admin \(admin\)/.test(seen), `something of the one before is in sight: ${seen.slice(0, 200)}`);
    must(!(await p.$('.modal')), 'a dialog of the one before is still open');
    must(!(await p.isVisible('#nav')), 'the navigation of the one before is in sight');
    must(kept === (await stored(p)).includes(SECRET), kept ? 'the draft is gone' : 'a draft of the one before is in the tab');
  };

  await step('a wrong password, a server in trouble and no connection are three different things', async () => {
    await page.goto(BASE + '/');
    await fill(page, 'bob', 'wrong-wrong-wrong');
    await page.waitForSelector('.error:has-text("do not go together")');
    await page.route('**/api/auth/login', (r) => r.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"the database is busy"}' }));
    await page.click('button[type=submit]');
    await page.waitForSelector('.error:has-text("not about your password")');
    await page.unroute('**/api/auth/login');
    await page.route('**/api/auth/login', (r) => r.abort());
    await page.click('button[type=submit]');
    await page.waitForSelector('.error:has-text("Your password was not checked")');
    must((await page.inputValue('input[name=username]')) === 'bob', 'the name has to be typed again');
  });
  await step('whoever waits after a restore is told so, and only with the right password', async () => {
    await page.goto(BASE + '/');
    await fill(page, 'carol', 'wrong-wrong-wrong');
    await page.waitForSelector('.error:has-text("do not go together")');
    await fill(page, 'carol');
    await page.waitForSelector('.error:has-text("came back with a backup")');
    airag('user', 'confirm', 'carol');
    await page.click('button[type=submit]');
    await page.waitForSelector('#whoami:has-text("carol")');
  });
  await step('a server that does not answer is not a reason to ask for a password', async () => {
    await enter(page, 'bob');
    await page.route('**/api/auth/me', (r) => r.abort());
    await page.reload();
    await page.waitForSelector('.failed:has-text("No connection")');
    must(!(await page.$('input[name=password]')), 'it asks for a password');
    await page.unroute('**/api/auth/me');
    await page.waitForSelector('#whoami:has-text("bob")'); // by itself
  });
  await step('signing out in one tab ends the others, and nothing stays in sight there', async () => {
    await enter(page, 'admin');
    const other = await tab();
    await other.goto(BASE + '/');
    await other.waitForSelector('#whoami:has-text("admin")');
    await private_(page);
    await signOut(other);
    await out(other);
    await out(page);
    await nothingLeft(page, true);
  });
  await step('somebody else signs in with another tab: the first one forgets everything', async () => {
    await enter(page, 'admin');
    await private_(page);
    const other = await tab();
    await other.goto(BASE + '/');
    await other.evaluate(() => fetch('/api/auth/me').then((r) => r.json()).then((me) => fetch('/api/auth/logout', { method: 'POST', headers: { 'X-CSRF-Token': me.csrf_token } }))); // without a word to other tabs
    await other.reload();
    await fill(other, 'bob');
    await other.waitForSelector('#whoami:has-text("bob")');
    await page.waitForSelector('#whoami:has-text("bob")');
    must(!(await stored(page)).includes(SECRET), 'the draft of the administrator is in the tab of bob');
    must(!(await page.$('.modal')) && !(await page.isVisible('a[data-route=admin]')) && !/Administration/.test(await text(page)), 'bob sees what the administrator had open');
  });
  await step('a session that has ended covers what was open, and the draft waits for the same person', async () => {
    await enter(page, 'admin');
    await private_(page);
    airag('user', 'end-sessions', 'admin');
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await page.waitForSelector('.info-box:has-text("not signed in any more")');
    await nothingLeft(page, true);
    await fill(page, 'admin');
    await page.waitForSelector('#whoami:has-text("admin")');
    must((await stored(page)).includes(SECRET), 'the draft is gone');
  });
  await step('and not for somebody else', async () => {
    await enter(page, 'admin');
    await private_(page);
    airag('user', 'end-sessions', '--everybody');
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await out(page);
    await fill(page, 'bob');
    await page.waitForSelector('#whoami:has-text("bob")');
    await page.waitForFunction(() => !document.querySelector('input[name=password]'));
    must(!(await stored(page)).includes(SECRET) && !(await page.isVisible('a[data-route=admin]')), 'bob has something of the administrator');
  });
  await step('a request that meets the end of the session is sent once, and not again after signing in', async () => {
    await enter(page, 'bob');
    const sent = [];
    page.on('request', (r) => { if (r.method() === 'POST' && /\/api\/projects$/.test(r.url())) sent.push(r.url()); });
    airag('user', 'end-sessions', 'bob');
    await page.evaluate(async () => { const { post } = await import('/static/js/api.js'); post('/api/projects', { name: 'once' }).catch(() => {}); });
    await out(page);
    await fill(page, 'bob');
    await page.waitForSelector('#whoami:has-text("bob")');
    await page.waitForTimeout(500);
    must(sent.length === 1, `sent ${sent.length} times`);
  });
  await step('after signing in anew in another tab, the first one goes on working', async () => {
    await enter(page, 'bob');
    const other = await tab();
    await other.goto(BASE + '/');
    const made = await other.evaluate(async (password) => { // the same person, without a word to other tabs
      await fetch('/api/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: 'bob', password }) });
      return (await (await fetch('/api/projects')).json()).length;
    }, PASSWORD);
    const n = await page.evaluate(async () => { const { get, post } = await import('/static/js/api.js'); await post('/api/projects', { name: 'with the new token' }); return (await get('/api/projects')).length; });
    must(n === made + 1, `${n - made} projects instead of one`);
  });
  await step('signing out that did not work does not look as if it had', async () => {
    await enter(page, 'bob');
    await page.route('**/api/auth/logout', (r) => r.abort());
    await signOut(page);
    await page.waitForSelector('.modal:has-text("You are still signed in")');
    await page.unroute('**/api/auth/logout');
    await page.click('.modal button:has-text("Try again")');
    await out(page);
    must((await page.evaluate(() => fetch('/api/auth/me').then((r) => r.status))) === 401, 'the session is still there');
  });
  await step('going back after signing out shows nothing', async () => {
    await enter(page, 'admin');
    await page.goto(BASE + '/#/admin/status');
    await page.waitForSelector('.page > *');
    await signOut(page);
    await out(page);
    await page.goBack().catch(() => {});
    await page.waitForTimeout(500);
    await out(page);
    await nothingLeft(page);
  });
  await step('leaving a page that is still being built does not ask for things named after the next one', async () => {
    await enter(page, 'admin');
    const wrong = [];
    page.on('response', (r) => { if (r.status() === 404) wrong.push(r.url()); });
    for (const from of ['chat', 'agent', 'reviews']) {
      await page.goto(BASE + '/#/admin/usage');
      await page.waitForSelector('.page > *');
      await page.evaluate((h) => { // the address changes after the last answer that the page waits for, and before the page goes on
        const json = Response.prototype.json;
        Response.prototype.json = async function () {
          const mine = this.url.endsWith('/api/projects'), d = await json.call(this);
          if (mine) { await new Promise((ok) => setTimeout(ok, 300)); Response.prototype.json = json; window.left = true; location.hash = '#/admin/status'; }
          return d;
        };
        window.left = false;
        location.hash = h;
      }, `#/${from}`);
      await page.waitForFunction(() => window.left);
      await page.waitForSelector('#nav a.active[data-route="admin"]');
      await page.waitForTimeout(300);
    }
    must(!wrong.length, `asked for: ${wrong}`);
  });
  await step('signing out everywhere', async () => {
    await enter(page, 'bob');
    const far = await browser.newContext(), there = await far.newPage();
    await enter(there, 'bob');
    await signOut(page, '#btn-logout-everywhere');
    await out(page);
    must((await there.evaluate(() => fetch('/api/auth/me').then((r) => r.status))) === 401, 'the other browser is still signed in');
    await far.close();
  });
  await step('a changed password leads to the sign-in, and the page says why', async () => {
    await enter(page, 'carol');
    await page.click('#whoami');
    await page.click('#btn-password');
    const [cur, next] = await page.$$('.modal input[type=password]');
    await cur.fill(PASSWORD);
    await next.fill('the-next-long-password');
    await page.click('.modal button:has-text("Change")');
    await page.waitForSelector('.info-box:has-text("Your password was changed")');
    await fill(page, 'carol', 'the-next-long-password');
    await page.waitForSelector('#whoami:has-text("carol")');
  });
  await step('rights that were taken away leave the page', async () => {
    airag('user', 'grant-admin', 'bob');
    await enter(page, 'bob');
    await page.goto(BASE + '/#/admin/status');
    await page.waitForSelector('.page > *');
    airag('user', 'revoke-admin', 'bob');
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await page.waitForFunction(() => location.hash === '#/chat' && document.querySelector('a[data-route=admin]').hidden);
  });
  await step('who may not push is told so before trying', async () => {
    await enter(page, 'bob');
    await page.evaluate((id) => sessionStorage.setItem('code.project', id), process.env.PROJECT);
    await page.goto(BASE + '/#/code');
    await page.click('.side-panel .tabs button:has-text("Git")');
    await page.waitForSelector('button:has-text("Push…")');
    must(await page.isDisabled('button:has-text("Push…")'), 'the button can be pressed');
    await page.waitForSelector('.side-panel :text("belongs to its owner")');
    airag('user', 'allow-push', 'bob');
    await page.reload();
    await page.waitForSelector('button:has-text("Push…"):not([disabled])');
  });
  await step('too many attempts: how long to wait', async () => {
    await page.goto(BASE + '/');
    for (let i = 0; i < 6; i++) { await fill(page, 'nobody', `wrong-wrong-${i}`); await page.waitForSelector('button[type=submit]:not([disabled])'); await page.waitForFunction(() => document.querySelector('.error').textContent); }
    await page.waitForSelector('.error:has-text("Try again in 5 minutes")');
  });
  console.log('\nErrors in the pages:', errors.length ? '\n' + errors.join('\n') : 'none');
  await browser.close();
  process.exit(failures || errors.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
