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

const other = node("sg-name");
start(ta); fire("mousedown", btn, { button: 2 }); fire("mousedown", btn, { button: 0 });
ok("組字中按滑鼠但焦點沒走(右鍵、拖捲軸、擋掉預設的鈕):照樣擋", G.envCanSwitch() === false);
document.activeElement = btn;
ok("焦點已經不在組字的那一格(點了別的鈕):放行", G.envCanSwitch() === true);

start(ta); ta.isConnected = false;
ok("組字的那一格被拿掉(重畫):放行", G.envCanSwitch() === true);

start(ta);
ok("有 envImeReset 給寫值的人叫", !!G.reset);
if (G.reset) {
  G.reset(ta); ok("寫輸入框值後 envImeReset(#ta):放行(鍵盤、選單入口)", G.envCanSwitch() === true);
  start(other); G.reset(ta); ok("別格在組字時 envImeReset(#ta):照樣擋", G.envCanSwitch() === false);
}

const app = fs.readFileSync(path.join(R, "app.js"), "utf8"), tabs = fs.readFileSync(path.join(R, "chattabs.js"), "utf8");
const body = (s, name) => { const i = s.indexOf("function " + name + "("); return i < 0 ? "" : s.slice(i, s.indexOf("\n}\n", i)); };
ok("stopRestore 寫回輸入框後放掉組字旗標(只放 #ta)", /ta\.value = [^\n]*envImeReset\(ta\)/.test(body(app, "stopRestore")));
ok("tabShow 換分頁寫輸入框後放掉組字旗標(只放 #ta)", /\$\("ta"\)\.value = T\.composer\.text[^\n]*envImeReset\(\$\("ta"\)\)/.test(body(tabs, "tabShow")));
ok("建議托盤看 taComposing()(輸入框不是焦點就不算組字)", /!taComposing\(\)/.test(fs.readFileSync(path.join(R, "suggest.js"), "utf8")));

// 輸入框自己的 composing(app.js):卡住的話 Enter 送不出去。從 let composing 切到 keydown 那一段結尾,配假的 #ta 跑
{
  const i = app.indexOf("let composing"), j = app.indexOf('$("ta").addEventListener("keydown"', i), k = app.indexOf("\n});\n", j);
  if (i < 0 || j < 0 || k < 0) ok("app.js 找得到 composing 與輸入框的 Enter", false);
  else {
    const h = {}, doc = { activeElement: null };
    const ta = { value: "", isConnected: true, addEventListener(t, f) { (h[t] = h[t] || []).push(f); } };
    const on = (t, extra) => (h[t] || []).forEach((f) => f(Object.assign({ type: t, target: ta }, extra)));
    let sent = 0;
    const T = new Function("document", "$", "sendDraft", "busySendTell", "running",
      app.slice(i, k + 4) + "\nreturn { reset: typeof taImeReset === 'function' ? taImeReset : null };")(doc, () => ta, () => { sent++; }, () => {}, false);
    const enter = () => { const n = sent; on("keydown", { key: "Enter", shiftKey: false, isComposing: false, keyCode: 13, preventDefault() {} }); return sent > n; };
    doc.activeElement = ta;
    on("compositionstart"); ok("輸入框組字中:Enter 不送(原本的保護)", enter() === false);
    on("compositionend"); ok("輸入框 compositionend 之後:Enter 送出", enter() === true);
    on("compositionstart"); on("blur");
    ok("輸入框組字中失焦(blur)後回來:Enter 送出", enter() === true);
    on("compositionstart"); doc.activeElement = null;
    ok("輸入框組字中焦點已不在它身上(沒有 blur):不算組字", enter() === true);
    doc.activeElement = ta; on("compositionstart"); ta.isConnected = false;
    ok("輸入框組字中被拿掉:不算組字", enter() === true);
    ta.isConnected = true; on("compositionstart");
    ok("輸入框有 taImeReset 給寫值的人叫", !!T.reset);
    if (T.reset) { T.reset(); ok("輸入框組字中被程式寫值(stopRestore / tabShow)後 taImeReset:Enter 送出", enter() === true); }
    ok("stopRestore 也放掉輸入框的組字旗標", /taImeReset\(\)/.test(body(app, "stopRestore")));
    ok("tabShow 也放掉輸入框的組字旗標", /taImeReset\(\)/.test(body(tabs, "tabShow")));
  }
}

if (red) { console.log(`${red} FAIL`); process.exit(1); }
console.log("all pass");
