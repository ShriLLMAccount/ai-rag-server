// Helpers for the browser scripts here (not a test by itself). Env: BASE, OUT, set by run.py.
const { chromium } = require('playwright');
const BASE = process.env.BASE, PW = 'correct-horse-battery-staple';
async function start(opts = {}) {
  const browser = await chromium.launch({ args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'] });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1, ...opts });
  return { browser, context };
}
async function page(context, log = []) {
  const p = await context.newPage();
  p.log = log;
  p.on('pageerror', (e) => log.push(`pageerror ${e.message}`));
  p.on('console', (m) => { if (m.type() === 'error') log.push(`console ${m.text()}`); });
  p.on('response', (r) => { if (r.status() >= 400) log.push(`HTTP ${r.status()} ${r.request().method()} ${r.url().replace(BASE, '')}`); });
  return p;
}
async function login(p, user = 'admin', hash = '') {
  await p.goto(`${BASE}/${hash}`);
  await p.fill('input[name=username]', user);
  await p.fill('input[name=password]', PW);
  await p.click('button[type=submit]');
  await p.waitForSelector('#topbar:not([hidden])');
}
const go = async (p, hash) => { await p.evaluate((h) => { location.hash = h; }, hash); await p.waitForTimeout(700); };
const json = (p, path) => p.evaluate(async (x) => (await fetch(x)).json(), path);
module.exports = { BASE, PW, start, page, login, go, json, wait: (ms) => new Promise((r) => setTimeout(r, ms)) };
