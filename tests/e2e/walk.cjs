// What the later browser walks have in common: a signed-in page, steps with names, and a list of everything that went wrong on the way.
const { chromium } = require('playwright');
const { BASE, OUT = '.', AIRAG_E2E_USER: USER, AIRAG_E2E_PASSWORD: PASSWORD } = process.env;

/** ``expected``: answers and messages that belong to the walk. Everything else at the console or with a status from 400 on fails it. */
exports.walk = async (expected, body) => {
  let failures = 0;
  const known = [/HTTP 401 GET .*\/api\/auth\/me$/, /Failed to load resource: .*401/, ...expected];
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] });
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true })).newPage();
  page.setDefaultTimeout(8000);
  const problems = [];
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') problems.push(`console.${m.type()}: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
  const w = { page, OUT, BASE, allowed: /^$/ };
  w.step = async (name, fn) => {
    try {
      await fn();
      const stray = (await page.innerText('body')).match(/^.*((?<!\/dev\/)\bnull\b|\bundefined\b|\[object |\bNaN\b).*$/m); // a value that nobody meant to show
      if (stray && !w.allowed.test(stray[0])) throw new Error('the page shows: ' + stray[0].slice(0, 200));
      console.log('OK  ', name);
    } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n').slice(0, 4).join(' '));
      await page.screenshot({ path: `${OUT}/fail-${name.replace(/\W+/g, '_').slice(0, 80)}.png` }).catch(() => {});
      await page.keyboard.press('Escape').catch(() => {});
    }
  };
  w.must = (ok, what) => { if (!ok) throw new Error(what); };
  w.shot = (name) => page.screenshot({ path: `${OUT}/${name}.png` });
  /** The page in the four sizes of the assignment. Nothing may be wider than the window. ``at``: what the picture is to show. */
  w.sizes = async (name, at = '') => {
    for (const [width, height] of [[1440, 900], [1366, 768], [1024, 768], [390, 844]]) {
      await page.setViewportSize({ width, height });
      if (at) await page.locator(at).first().scrollIntoViewIfNeeded();
      await page.waitForTimeout(120);
      const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      await w.shot(`${name}-${width}`);
      w.must(over <= 1, `${name} is ${over} px too wide at ${width}`);
    }
    await page.setViewportSize({ width: 1440, height: 900 });
  };
  w.api = (method, path, data) => page.evaluate(async ([m, p, d]) => {
    const api = await import('/static/js/api.js');
    return m === 'get' ? api.get(p) : api[m](p, d);
  }, [method, path, data]);
  await page.goto(BASE + '/');
  await page.fill('input[name=username]', USER);
  await page.fill('input[name=password]', PASSWORD);
  await page.click('button[type=submit]');
  await page.waitForSelector('#topbar:not([hidden])');
  try { await body(w); } catch (e) { failures++; console.log('FAIL the walk itself -', e.message.split('\n').slice(0, 4).join(' ')); }
  const bad = problems.filter((p) => !known.some((k) => k.test(p)));
  for (const p of bad) console.log(p);
  await browser.close();
  process.exit(failures || bad.length ? 1 : 0);
};
