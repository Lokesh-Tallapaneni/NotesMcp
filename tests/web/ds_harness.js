// Loads ds.js in node with a minimal browser stand-in and prints the JSON value of DS_EXPR.
const fs = require("fs"), vm = require("vm");
const listeners = {};
const on = (name, fn) => { (listeners[name] = listeners[name] || []).push(fn); };
class El {
  constructor(tag) { this.tag = tag; this.children = []; this.parentNode = null; this.textContent = "";
    this.attrs = {}; const cls = new Set(); this.classList = { add: (c) => cls.add(c),
      remove: (c) => cls.delete(c), contains: (c) => cls.has(c) }; this.className = ""; this.offsetHeight = 40;
    this.style = { props: {}, setProperty(k, v) { this.props[k] = v; } }; }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { this.children = this.children.filter((x) => x !== c); c.parentNode = null; return c; }
  get firstChild() { return this.children[0]; }
  setAttribute(k, v) { this.attrs[k] = v; }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  addEventListener(name, fn) { this["on_" + name] = fn; }
  matches() { return false; } // nothing here is ever hovered or focused
}
const store = new Map();
// The shell's <meta name=...> elements, as the server renders them (DS_META: {name: content}).
const metas = JSON.parse(process.env.DS_META || "{}");
const metaFor = (sel) => { const m = /^meta\[name="([^"]+)"\]$/.exec(sel); return m && m[1] in metas ? { content: metas[m[1]] } : null; };
const document = { addEventListener: on, querySelector: metaFor, querySelectorAll: () => [],
  getElementById: () => null, hidden: false, createElement: (t) => new El(t), body: new El("body"), documentElement: new El("html") };
Object.assign(document.body.attrs, JSON.parse(process.env.DS_BODY_ATTRS || "{}"));
// The shell renders the toast region empty on load, as the first child here.
const toastRegion = document.body.appendChild(new El("div"));
toastRegion.className = "toast-stack";
Object.assign(toastRegion.attrs, { role: "status", "aria-live": "polite" });
document.querySelector = (sel) => (sel === ".toast-stack" ? toastRegion : metaFor(sel));
// A desktop window: no query matches, as in a wide browser with no motion preference.
const window = { addEventListener: on, assigned: [],
  matchMedia: (query) => ({ media: query, matches: false, addEventListener: on }),
  location: { pathname: "/notes", search: "?x=1", assign(u) { window.assigned.push(u); } } };
const ctx = { window, document, console, setTimeout, clearTimeout, setInterval, Promise, Date,
  JSON, Math, crypto: globalThis.crypto, listeners, AbortController, URLSearchParams,
  sessionStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) } };
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.env.DS_PATH, "utf8"), ctx);
// ds.js is split across files that load after it, in the order the shell loads them.
if (process.env.DS_PATH.endsWith("ds.js")) {
  for (const name of ["api", "liststeps", "live", "charts", "pickers", "capture", "palette", "chrome"]) {
    const file = process.env.DS_PATH.replace(/ds\.js$/, name + ".js");
    if (fs.existsSync(file)) vm.runInContext(fs.readFileSync(file, "utf8"), ctx);
  }
}
for (const extra of (process.env.DS_EXTRA || "").split("|").filter(Boolean)) vm.runInContext(fs.readFileSync(extra, "utf8"), ctx);
const NM = window.NM;
const run = vm.runInContext("(function (NM) { return (" + process.env.DS_EXPR + "); })", ctx);
Promise.resolve(run(NM)).then(
  (out) => { process.stdout.write(JSON.stringify(out === undefined ? null : out)); process.exit(0); },
  (err) => { console.error(err); process.exit(1); });
