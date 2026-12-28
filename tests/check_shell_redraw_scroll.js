// 自動下單每隔一陣子整塊重畫:焦點要回到同一顆鈕,但不能把畫面捲過去;總覽的事件清單留在原處
// 跑法:node tests/check_shell_redraw_scroll.js
const { world, src, T0 } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify;
const cut = (n) => { const i = src.indexOf("\nfunction " + n + "("); if (i < 0) throw new Error("no " + n); return src.slice(i + 1, src.indexOf("\n}\n", i) + 2); };

// 真的節點行為:查得到 data-fk、知道焦點在不在裡面、記下每一次 focus 帶了什麼
const mk = (env) => {
  const w = world({ env }), P = w.El.prototype, qa = P.querySelectorAll, foc = [];
  P.contains = function (n) { return this === n || this.all().includes(n); };
  P.querySelectorAll = function (q) { const m = /^\[data-fk="(.*)"\]$/.exec(q); return m || q === "[data-fk]" ? this.all().filter((x) => x.dataset.fk && (!m || x.dataset.fk === m[1])) : q === ".pf-strat, [data-fk]" ? this.all().filter((x) => x.dataset.fk || x.cls.has("pf-strat")) : qa.call(this, q); };
  P.focus = function (o) { foc.push([this, o]); w.run("(n) => { document.activeElement = n; }")(this); };
  w.run("(b) => { document.body = b; }")(new w.El("body"));
  w.S.api.tradeEquity = () => new Promise(() => {}); w.S.ov.curve = { code: "OK", curve: [] }; w.S.ov.at = T0;
  return Object.assign(w, { foc });
};
// 畫一次 → 焦點停在 pick 挑的鈕 → 重畫:新的那顆拿到焦點、帶 preventScroll、只有一次
const again = (w, id, paint, pick) => {
  const box = w.$(id); w.S.sig = {}; paint(); const old = pick(box); if (!old) return "沒有鈕";
  w.run("(n) => { document.activeElement = n; }")(old); w.foc.length = 0; w.S.sig = {}; paint(); const now = pick(box);
  return now !== old && w.foc.length === 1 && w.foc[0][0] === now && J(w.foc[0][1]) === J({ preventScroll: true }) ? "" : [now !== old, w.foc.map((x) => [x[0].dataset.fk || x[0].id, x[1]])];
};

for (const env of ["local", "cloud"]) {
  { const w = mk(env), r = again(w, "tr-over", () => w.run("trPaintOver")(), (b) => b.all().find((x) => x.dataset.fk)); ok(env + " 總覽:焦點回同一顆鈕,不捲動", r === "", r); }
  { const w = mk(env); w.run("trReport")().orders = [{ ts: T0 / 1000 - 60, symbol: "BTCUSDT", action: "BUY", exchange: "binance", signed_diff: 10, legs: [], fill_state: "unconfirmed" }];
    const r = again(w, "tr-hist", () => w.run("trPaintHist")(), (b) => b.all().find((x) => /^hist:/.test(x.dataset.fk || ""))); ok(env + " 交易歷史:焦點回同一顆鈕,不捲動", r === "", r); }
  // 部位與金額表共用這一支;找不到同一顆就退到標題,一樣不捲
  { const w = mk(env), box = w.$("tr-pos"), back = w.run("trPosFocusBack"), b = new w.El("button"); b.dataset.fk = "a"; box.appendChild(b); back(box, "fk:a", null); back(box, "fk:gone", w.$("po-h"));
    ok(env + " 部位與金額表:焦點回同一顆鈕、那顆不在了退到標題,都不捲動", w.foc.length === 2 && w.foc[0][0] === b && w.foc[1][0] === w.$("po-h") && w.foc.every((x) => J(x[1]) === J({ preventScroll: true })), w.foc.map((x) => x[1])); }
  // 事件清單:重畫後留在原處;換期間就是另一份清單,從頭看
  { const w = mk(env), paint = w.run("trPaintOver"), list = () => w.$("tr-over").querySelector(".ev-list"); w.run("trReport")().order_errors = [{ ts: T0 / 1000 - 60, symbol: "BTCUSDT", error: "x", account: "okx__a3" }];
    paint(); const a = list(); a.scrollTop = 150; w.S.sig = {}; paint(); const b = list(), kept = b.scrollTop; w.S.ov.days = 7; w.S.sig = {}; paint(); const c = list();
    ok(env + " 事件清單:重畫後捲動留在原處,換期間從頭", a !== b && kept === 150 && c !== b && !c.scrollTop, [kept, c.scrollTop]); }
}
// 設定(共用的假環境把這一頁換掉了,直接看收尾那一行):同一顆鈕、退到分頁鈕,兩條都不捲動
ok("設定:焦點回同一顆鈕或分頁鈕,都不捲動", /back\.focus\(\{ preventScroll: true \}\); else if \(hadFocus\) \$\("tr-tab-set"\)\.focus\(\{ preventScroll: true \}\);\n\}$/.test(cut("trPaintSet")));
// 用戶自己存完、刪掉一筆出入金或關框:焦點退到「新增」時照舊捲過去;自動重畫不捲
{ const w = mk("local"), box = w.$("tr-over"), b = new w.El("button"), back = (f) => { w.foc.length = 0; w.S.ov.focusFk = f; w.run("trFlFocusBack")(box); return w.foc.map((x) => [x[0] === b, x[1].preventScroll]); }; b.dataset.fk = "fl-add"; box.appendChild(b);
  const got = [back({ fk: "fe:gone", final: true }), back({ fk: "fe:gone", final: false }), back({ fk: "fl-add", final: false, keep: true })]; ok("出入金:用戶動作收尾會捲過去,自動重畫不捲", J(got) === "[[[true,false]],[],[[true,true]]]", got); }
// 最佳化分頁的輸入框與單位下拉
{ const p = require("fs").readFileSync(require("path").join(__dirname, "..", "shell", "renderer", "portfolio.js"), "utf8"), i = p.indexOf("\nfunction mgFocusBack("), fn = p.slice(i + 1, p.indexOf("\n}\n", i) + 2);
  for (const tag of ["SELECT", "INPUT"]) { const got = [], el = { tagName: tag, value: "", getClientRects: () => [1], focus: (o) => got.push(o), setSelectionRange() {} };
    new Function("$", "mgSzFundCcy", fn + "\nmgFocusBack({ id: 'x', value: '1', start: 0, end: 0 });")(() => el, () => "USDT"); ok("最佳化分頁 " + tag + ":焦點還回去,不捲動", J(got) === J([{ preventScroll: true }]), got); } }
// 重畫的收尾一律不准用會捲動的 focus()
for (const n of ["trPosFocusBack", "trFlFocusBack", "trPaintHist"]) ok(n + ":沒有會捲動的 focus()", !/\.focus\(\)/.test(cut(n)));
process.exit(red ? 1 : 0);
