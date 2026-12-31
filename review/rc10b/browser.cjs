// Run with browser.py. Sign in, use two tabs, add a large file and inspect the index.
const {chromium} = require("playwright");
const {BASE, TEST_SESSION, OUT} = process.env;
const assert = require("node:assert/strict");
(async () => {
  const browser = await chromium.launch({args: ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"]});
  try {
    const context = await browser.newContext({ viewport: {width:1280,height:840} });
    const a = await context.newPage(), b = await context.newPage();
    const results = {browser: browser.version(), errors: [], sizes: []};
    for (const page of [a,b]) {
      page.setDefaultTimeout(20000);
      page.on("pageerror", e => results.errors.push(e.name));
    }
    await a.goto(BASE);
    await a.fill("input[name=username]", "tester");
    await a.keyboard.press("Tab");
    results.tabToPassword = await a.evaluate(() => document.activeElement.name === "password");
    await a.fill("input[name=password]", TEST_SESSION);
    await a.keyboard.press("Enter");
    await a.waitForSelector(".start h1");
    await a.click('#nav a[data-route="documents"]');
    await a.click(".card button:has-text('New project')");
    await a.waitForSelector(".modal input");
    results.focusInDialog = await a.evaluate(() => !!document.activeElement.closest(".modal"));
    results.dialogSemantics = await a.getByRole("dialog").count();
    await a.fill(".modal input","Winter workshop");
    await a.keyboard.press("Enter");
    await a.waitForSelector("text=No document has been read yet");
    await b.goto(a.url());
    await b.waitForSelector("text=No document has been read yet");
    const filename = "Maintenance-" + "longname".repeat(14) + ".txt";
    const body = Buffer.from("Winter workshop. Replace the spindle every 42 days.\n".repeat(4000));
    results.bytes = body.length;
    await a.setInputFiles(".drop-zone input", {name:filename, mimeType:"text/plain", buffer:body});
    await a.waitForSelector("ul.doc-list > li");
    await a.waitForSelector("section[aria-label=Index]:has-text('Last run')");
    results.indexed = await a.locator("section[aria-label=Index]").innerText().then(t => t.includes("1 read"));
    const rows = page => page.locator("ul.doc-list > li").count();
    results.beforeRefresh = [await rows(a),await rows(b)];
    await b.reload();
    await b.waitForSelector("ul.doc-list > li");
    results.afterRefresh = [await rows(a),await rows(b)];
    assert.deepEqual(results.afterRefresh,[1,1]);
    for (const theme of ["light","dark"]) {
      if (!await a.locator("#btn-theme").isVisible()) await a.click("#whoami");
      await a.click("#btn-theme");
      await a.keyboard.press("Escape");
      for (const width of [1280,390,320]) {
        await a.setViewportSize({width,height:800});
        await a.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        const measures = await a.evaluate(() => ({
          width: innerWidth, theme: document.documentElement.dataset.theme,
          over: document.documentElement.scrollWidth-innerWidth,
          unlabelledButtons: Array.from(document.querySelectorAll("button")).filter(el => el.offsetWidth &&
            !el.innerText.trim() && !el.title && !el.ariaLabel && !el.hasAttribute("aria-labelledby")).length
        }));
        results.sizes.push(measures);
        await a.screenshot({path:OUT+"/"+theme+"-"+width+".png"});
      }
    }
    await a.setViewportSize({width:1280,height:840});
    await a.locator("ul.doc-list li .link").first().click();
    await a.waitForSelector(".modal .source");
    results.sourceContainsFact = (await a.locator(".modal").innerText()).includes("42 days");
    await a.keyboard.press("Escape");
    await a.click("#whoami");
    await a.click("#btn-logout");
    await a.waitForSelector("input[name=username]");
    results.secondTabRowsAtLogout = await rows(b);
    await b.reload();
    await b.waitForSelector("input[name=username]");
    results.secondTabRowsAfterReload = await rows(b);
    console.log(JSON.stringify(results,null,2));
  } finally { await browser.close(); }
})().catch(e => {console.error(e);process.exitCode=1;});
