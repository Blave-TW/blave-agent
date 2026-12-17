// 連接交易所框:交易所說是哪一格的錯(Binance 金鑰被拒 IP_OR_KEY、格式不對、密鑰錯),錯誤句綁到那一格——
// aria-describedby 指到錯誤句、aria-invalid,原本的說明(Passphrase 提示)留著;別的錯(網路、時間)不綁任何一格。不起 Electron
// 跑法:node tests/check_shell_cx_err_field.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || got === undefined ? "" : "  " + JSON.stringify(got))); if (!c) red++; };
const cutF = (n) => { const i = src.indexOf("function " + n + "("); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("no " + n); };
const ctx = vm.createContext({});
vm.runInContext((src.match(/^const CX_BAD_FIELD = [^\n]*\n/m) || [""])[0].replace(/^const /, "var ") + cutF("cxBindErr"), ctx);
const field = (id, desc) => ({ id, attrs: desc ? { "aria-describedby": desc } : {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; } });
const world = () => { const f = { "cx-api": field("cx-api"), "cx-secret": field("cx-secret"), "cx-pass": field("cx-pass", "cx-pass-hint") }; return { f, box: { querySelector: (q) => f[q.replace(/^#/, "")] || null }, p: { id: "" } }; };
const run = (code) => { const w = world(); ctx.W = w; const got = vm.runInContext("cxBindErr(W.box, W.p, " + JSON.stringify(code) + ")", ctx); return { w, got }; };
{ const { w, got } = run("IP_OR_KEY");
  ok("Binance 金鑰被拒(IP_OR_KEY):API Key 那格 aria-invalid、aria-describedby 指到錯誤句(cx-err)", got === w.f["cx-api"] && w.p.id === "cx-err" && w.f["cx-api"].attrs["aria-invalid"] === "true" && w.f["cx-api"].attrs["aria-describedby"] === "cx-err" && !("aria-invalid" in w.f["cx-secret"].attrs), w.f["cx-api"].attrs); }
{ const { w } = run("BAD_SECRET");
  ok("密鑰錯(BAD_SECRET):Secret 那格", w.f["cx-secret"].attrs["aria-invalid"] === "true" && w.f["cx-secret"].attrs["aria-describedby"] === "cx-err" && !("aria-invalid" in w.f["cx-api"].attrs)); }
{ const { w } = run("BAD_KEY_FORMAT");
  ok("格式不對(BAD_KEY_FORMAT):API Key 那格", w.f["cx-api"].attrs["aria-invalid"] === "true"); }
{ const bad = ["NETWORK", "CLOCK", "RATE_LIMITED", "SEND_FAILED", "toString", undefined].filter((c) => { const { w, got } = run(c); return got !== null || w.p.id !== "" || Object.values(w.f).some((x) => "aria-invalid" in x.attrs); });
  ok("網路、時間、限速、送不出去(不是哪一格的錯)不綁任何一格、錯誤句不掛 id", bad.length === 0, bad); }
{ const w = world(); ctx.W = w; vm.runInContext("CX_BAD_FIELD.TEST_PASS = 'cx-pass'; cxBindErr(W.box, W.p, 'TEST_PASS'); delete CX_BAD_FIELD.TEST_PASS;", ctx);
  ok("那一格原本的說明(提示句)留著,錯誤句接在後面", w.f["cx-pass"].attrs["aria-describedby"] === "cx-pass-hint cx-err", w.f["cx-pass"].attrs); }
ok("接線:連接框畫錯誤句時呼 cxBindErr(冷靜的灰字與服務停了不綁);送出後焦點走同一張表",
  /if \(!down && !calm && CXF\.res\) cxBindErr\(box, p, CXF\.res\.code\);/.test(src) && (src.match(/\(Object\.prototype\.hasOwnProperty\.call\(CX_BAD_FIELD, c\) && \$\(CX_BAD_FIELD\[c\]\)\) \|\| \$\("cx-go"\)/g) || []).length === 2);
console.log(red ? "\n" + red + " 紅" : "\nALL PASS"); process.exit(red ? 1 : 0);
