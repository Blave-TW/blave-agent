// 「組字中不切視角」的旗標不能卡住(shell/renderer/trade.js envCanSwitch / envComposing)。
// 0.1.74 Wei 實機:用注音打字後策略庫〔安裝並回測〕按了沒反應,重開才好。CDP 實測:組到一半輸入框被程式寫值
// (stopRestore、換分頁)或那一格被拿掉,都不發 compositionend,旗標停在 true,envCanSwitch 一直回 false。
// 這裡把 trade.js 那一段切出來,配假的 document 跑;另釘兩個會寫輸入框值的地方有放掉旗標。
// 跑法:node tests/check_shell_ime_guard.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "trade.js"), "utf8");
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };

const a = src.indexOf("let ENV_COMPOSING"), b = src.indexOf("function envOpenVisible"), c = src.indexOf("function envCanSwitch"), d = src.indexOf("\n", c);
if (a < 0 || b < a || c < 0) { console.log("FAIL  trade.js 找不到 ENV_COMPOSING / envCanSwitch"); process.exit(1); }

const handlers = {};
const document = { activeElement: null, addEventListener(t, f) { (handlers[t] = handlers[t] || []).push(f); } };
const fire = (t, target, extra) => (handlers[t] || []).forEach((f) => f(Object.assign({ type: t, target, defaultPrevented: false }, extra)));
const node = (id) => { const n = { id, isConnected: true, kids: [], contains(x) { return x === n || n.kids.includes(x); } }; return n; };
const els = {}; const $ = (id) => (els[id] = els[id] || { hidden: true });
$("view-ws").hidden = false;
const run = new Function("document", "$", src.slice(a, b) + src.slice(c, d) + "\nreturn { envCanSwitch, reset: typeof envImeReset === 'function' ? envImeReset : null };");
const G = run(document, $);

const ta = node("ta"), btn = node("lib-cta"), inner = node("ta-inner"); ta.kids.push(inner);
const start = (el) => { document.activeElement = el; el.isConnected = true; fire("compositionstart", el); };

start(ta);
ok("組字中:不放行(原本的保護)", G.envCanSwitch() === false);
fire("compositionend", ta);
ok("compositionend 之後放行", G.envCanSwitch() === true);

start(ta); fire("mousedown", inner);
ok("組字中在同一格裡按滑鼠:照樣擋", G.envCanSwitch() === false);
fire("mousedown", btn, { defaultPrevented: true });
ok("組字中按到擋掉預設的鈕(焦點沒走、字還在組):照樣擋", G.envCanSwitch() === false);
fire("mousedown", btn);
ok("組字中被程式寫值、沒有 compositionend:按別處的鈕就放行", G.envCanSwitch() === true);

start(ta); ta.isConnected = false;
ok("組字的那一格被拿掉(重畫):放行", G.envCanSwitch() === true);

start(ta); document.activeElement = btn;
ok("焦點已經不在組字的那一格:放行", G.envCanSwitch() === true);

start(ta);
ok("有 envImeReset 給寫值的人叫", !!G.reset);
if (G.reset) { G.reset(); ok("envImeReset 之後放行(鍵盤、選單入口不經 mousedown)", G.envCanSwitch() === true); }

const app = fs.readFileSync(path.join(R, "app.js"), "utf8"), tabs = fs.readFileSync(path.join(R, "chattabs.js"), "utf8");
const body = (s, name) => { const i = s.indexOf("function " + name + "("); return i < 0 ? "" : s.slice(i, s.indexOf("\n}\n", i)); };
ok("stopRestore 寫回輸入框後放掉組字旗標", /ta\.value = [^\n]*envImeReset\(\)/.test(body(app, "stopRestore")));
ok("tabShow 換分頁寫輸入框後放掉組字旗標", /\$\("ta"\)\.value = T\.composer\.text[^\n]*envImeReset\(\)/.test(body(tabs, "tabShow")));

if (red) { console.log(`${red} FAIL`); process.exit(1); }
console.log("all pass");
