// What every page has to satisfy, whatever it shows. Used by the walks through the interface.
/** Nothing is wider than the window, except what can be scrolled by itself. */
const inside = async (page, root = '.page') => {
  const wide = await page.evaluate((root) => {
    const over = [...document.querySelectorAll(`${root} *`)].filter((e) => !e.closest('.table-wrap') && e.getBoundingClientRect().right > window.innerWidth + 1);
    return [document.documentElement.scrollWidth - window.innerWidth, over.slice(0, 3).map((e) => e.outerHTML.slice(0, 80))];
  }, root);
  if (wide[0] > 1 || wide[1].length) throw new Error(`wider than the window: ${JSON.stringify(wide)}`);
};
// WCAG contrast of every text against what is behind it
const contrast = async (page, root = '.page') => {
  const bad = await page.evaluate((root) => {
    const canvas = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
    const rgba = (c) => { canvas.clearRect(0, 0, 1, 1); canvas.fillStyle = c; canvas.fillRect(0, 0, 1, 1); const d = canvas.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
    const lum = (c) => { const [r, g, b] = c.slice(0, 3).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
    const behind = (el) => { const over = []; for (let e = el; e; e = e.parentElement) { const c = rgba(getComputedStyle(e).backgroundColor); if (c[3] > 0) { over.push(c); if (c[3] > 0.99) break; } }
      let c = over.length && over[over.length - 1][3] > 0.99 ? over.pop() : [255, 255, 255, 1]; while (over.length) { const t = over.pop(); c = [0, 1, 2].map((i) => t[i] * t[3] + c[i] * (1 - t[3])).concat(1); } return c; };
    const out = [];
    for (const el of document.querySelectorAll(`${root} *`)) {
      if (![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) || !el.offsetParent || el.disabled || el.closest('datalist, :disabled')) continue;
      const a = lum(rgba(getComputedStyle(el).color)), b = lum(behind(el)), r = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      if (r < 4.5) out.push(`${r.toFixed(2)} ${el.className || el.tagName}: ${el.textContent.slice(0, 40)}`);
    }
    return out;
  }, root);
  if (bad.length) throw new Error(`too little contrast: ${bad.slice(0, 4).join(' | ')}`);
};

module.exports = { inside, contrast };
