// How the pages show a cost that is known, small and not zero. DEMONSTRATES AN EXISTING DEFECT of RC9 (lines that begin with DEFECT).
// The formatting code is cut out of the page's own source and executed. Run: node small_amounts.cjs   (AIRAG_SRC=<source root> if needed)
const fs = require("fs"), path = require("path");
let root = process.env.AIRAG_SRC;
for (let d = __dirname; !root && d !== path.dirname(d); d = path.dirname(d)) if (fs.existsSync(path.join(d, "frontend/static/js/costs.js"))) root = d;
const src = (f) => fs.readFileSync(path.join(root, "frontend/static/js", f), "utf8");
const h = (t, a, ...c) => c.join(""), plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const review = new Function("plural", src("review_run.js").match(/(function cost\(c\)|const cost = \(c\) =>)[\s\S]*?\n}?;?\n(?=\n|\S)/)[0].replace(/^/, "") + "\nreturn cost;")(plural);
const costs = new Function(src("costs.js").match(/const usd = .*\n/)[0] + "return usd;")();
const u = { requests: 3, tokens: 60, paid_requests: 3, usd: 0.00003, unknown: 0 };
const task = new Function("u", "plural", "return " + src("specs.js").match(/`\$\{plural\(u\.requests, "request"\)\}.*`(?=\),)/)[0] + ";")(u, plural);
for (const [where, text] of [["review page", review({ requests: 1, usd: 0.00003, estimated: 1, unknown: 0 })], ["task page", task], ["costs page", costs(0.00003)]])
  console.log((/\$0\.0000(?!\d)/.test(text) ? "DEFECT " : "PASS   ") + `${where}: a known cost of $0.00003 is shown as "${text}"`);
