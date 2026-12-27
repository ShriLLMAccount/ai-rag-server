// The status page of the administration: desktop and phone, light and dark, with a server that goes away.
// Driven by tests/e2e/test_browser.py. Env: BASE, AIRAG_E2E_USER, AIRAG_E2E_PASSWORD, OUT.
const { chromium } = require('playwright');
const { BASE, OUT } = process.env;
const EXPECTED = [/HTTP 401 GET .*\/api\/auth\/me$/, /Failed to load resource/, /ERR_/];
(async () => {
  let failures = 0;
  const browser = await chromium.launch();
  const problems = [];
  const open = async (options) => {
    const page = await (await browser.newContext(options)).newPage();
    page.setDefaultTimeout(12000);
    page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') problems.push(`console.${m.type()}: ${m.text()}`); });
    page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
    page.on('response', (r) => { if (r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`); });
    await page.goto(BASE + '/');
    await page.fill('input[name=username]', process.env.AIRAG_E2E_USER);
    await page.fill('input[name=password]', process.env.AIRAG_E2E_PASSWORD);
    await page.click('button[type=submit]');
    await page.waitForSelector('#topbar:not([hidden])');
    await page.goto(BASE + '/#/admin/status');
    await page.waitForSelector('.overall');
    return page;
  };
  const step = async (name, page, fn) => {
    try { await fn(); console.log('OK  ', name); } catch (e) {
      failures++;
      console.log('FAIL', name, '-', e.message.split('\n').slice(0, 3).join(' '));
      await page.screenshot({ path: `${OUT}/fail-${name.replace(/\W+/g, '_')}.png`, fullPage: true }).catch(() => {});
    }
  };
  const inside = async (page) => {
    const wide = await page.evaluate(() => {
      const over = [...document.querySelectorAll('.page *')].filter((e) => !e.closest('.table-wrap') && e.getBoundingClientRect().right > window.innerWidth + 1);
      return [document.documentElement.scrollWidth - window.innerWidth, over.slice(0, 3).map((e) => e.outerHTML.slice(0, 80))];
    });
    if (wide[0] > 1 || wide[1].length) throw new Error(`wider than the window: ${JSON.stringify(wide)}`);
  };
  // WCAG contrast of every text against what is behind it
  const contrast = async (page) => {
    const bad = await page.evaluate(() => {
      const canvas = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
      const rgba = (c) => { canvas.clearRect(0, 0, 1, 1); canvas.fillStyle = c; canvas.fillRect(0, 0, 1, 1); const d = canvas.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
      const lum = (c) => { const [r, g, b] = c.slice(0, 3).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
      const behind = (el) => { const over = []; for (let e = el; e; e = e.parentElement) { const c = rgba(getComputedStyle(e).backgroundColor); if (c[3] > 0) { over.push(c); if (c[3] > 0.99) break; } }
        let c = over.length && over[over.length - 1][3] > 0.99 ? over.pop() : [255, 255, 255, 1]; while (over.length) { const t = over.pop(); c = [0, 1, 2].map((i) => t[i] * t[3] + c[i] * (1 - t[3])).concat(1); } return c; };
      const out = [];
      for (const el of document.querySelectorAll('.page *')) {
        if (![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) || !el.offsetParent || el.disabled) continue;
        const a = lum(rgba(getComputedStyle(el).color)), b = lum(behind(el)), r = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
        if (r < 4.5) out.push(`${r.toFixed(2)} ${el.className || el.tagName}: ${el.textContent.slice(0, 40)}`);
      }
      return out;
    });
    if (bad.length) throw new Error(`too little contrast: ${bad.slice(0, 4).join(' | ')}`);
  };

  const page = await open({ viewport: { width: 1400, height: 900 }, colorScheme: 'light' });
  await step('the first line says how it is, and what is missing', page, async () => {
    await page.waitForSelector('.overall:has-text("to look after")');
    await page.waitForSelector('.attention li:has-text("there is no backup yet")');
    for (const t of ['Memory', 'Disk with the data']) await page.waitForSelector(`.usage:has-text("${t}")`);
    await page.waitForSelector('.card:has-text("Whole machine")');
    await page.waitForSelector('.card:has-text("Now"):has-text("1 command asks for approval")');
  });
  await step('a backup is made, checked, and the notice goes away', page, async () => {
    await page.focus('button:has-text("Make a backup now")');
    await page.keyboard.press('Enter');
    await page.waitForSelector('#backups td:has-text("airag-backup-")');
    await page.waitForSelector('[role=status]:has-text("The backup is finished.")', { state: 'attached' });
    if (await page.evaluate(() => document.activeElement.getAttribute('data-key')) !== 'backup') throw new Error('the button lost the focus');
    await page.waitForSelector('#backups .badge:has-text("good, just now")');
    await page.waitForSelector('#backups :text("and passed its check")');
    await page.waitForSelector('.attention li:has-text("there is no backup yet")', { state: 'detached' });
    await page.click('#backups button:has-text("Check")');
    await page.waitForSelector('#backups button:has-text("Check"):not([aria-disabled])');
  });
  await step('no restore and no delete on this page', page, async () => {
    if (await page.$('.page button:has-text("Restore"), .page button:has-text("Delete")')) throw new Error('found one');
  });
  await step('the keyboard stays where it was when the values are drawn again', page, async () => {
    await page.focus('button:has-text("Make a backup now")');
    await page.waitForResponse((r) => r.url().endsWith('/api/admin/operations'), { timeout: 20000 });
    await page.waitForTimeout(200);
    const key = await page.evaluate(() => document.activeElement.getAttribute('data-key'));
    if (key !== 'backup') throw new Error(`the focus is on ${key}`);
  });
  await step('desktop, light: fits and is readable', page, async () => { await inside(page); await contrast(page); await page.screenshot({ path: `${OUT}/admin-desktop-light.png`, fullPage: true }); });
  await step('a server that does not answer is told, and it goes on by itself', page, async () => {
    await page.route('**/api/admin/operations', (r) => r.abort());
    await page.waitForSelector('.overall:has-text("does not answer")', { timeout: 20000 });
    await page.waitForSelector('.overall');
    await page.unroute('**/api/admin/operations');
    await page.waitForSelector('.overall:has-text("does not answer")', { state: 'detached', timeout: 10000 });
  });
  const small = await open({ viewport: { width: 320, height: 640 }, colorScheme: 'light', isMobile: true, hasTouch: true });
  await step('the smallest phone: nothing is cut off', small, async () => { await inside(small); });
  await small.close();
  const phone = await open({ viewport: { width: 375, height: 740 }, colorScheme: 'dark', isMobile: true, hasTouch: true });
  await step('phone, dark: fits and is readable', phone, async () => { await inside(phone); await contrast(phone); await phone.screenshot({ path: `${OUT}/admin-phone-dark.png`, fullPage: true }); });
  const unexpected = problems.filter((p) => !EXPECTED.some((re) => re.test(p)));
  console.log('\nUnexpected browser problems:', unexpected.length ? '\n' + unexpected.join('\n') : 'none');
  await browser.close();
  process.exit(failures || unexpected.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
