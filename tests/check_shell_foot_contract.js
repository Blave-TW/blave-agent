// 策略頁金額框的〔到策略組合〕:框裡填的口數與合約一起到表上,以框裡為準。trade.js、portfolio.js 整份真的跑:
//   〔自動下單〕→ 框裡換合約、填口數 → 按框腳 → 看策略組合表那一列的合約與口數 → 按〔儲存〕看送出的內容。兩個視角都走。
// 跑法:node tests/check_shell_foot_contract.js
const { world } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify;

// o = { sym 策略的標的, lots 存著的口數(0 = 還沒在策略組合裡), can 主機能不能換合約, draft 表上原本的草稿 { lots, ct, basis 換算基準 } }
async function open(env, o) {
  const name = o.sym === "BTCUSDT" ? "btc" : "txf", cfg = { amounts: o.lots ? { [name]: o.lots } : {}, exchanges: o.lots ? { [name]: "sinopac" } : {} };
  const v = { credentials: true, pair: true, order: true, account: true };
  const w = world({ env, po: true, pf: true, report: { can_wait_start: true, can_switch_contract: o.can !== false, can_trade_portfolio: true, config: cfg, venues: { [name === "btc" ? "binance" : "sinopac"]: v },
    account: { ok: true, venues: { [name === "btc" ? "binance" : "sinopac"]: { ok: true, equity: 1e6 } } }, halt: { halted: true, source: "user_web", at: 1 }, states: { [name]: { symbol: o.sym, position: 1 } } } });
  const q0 = w.El.prototype.querySelector; w.El.prototype.querySelector = function (q) { return q0.call(this, q) || (q === "th:last-child" ? new w.El("th") : null); };   // 雲端存完待對上的那張表會找它
  w.El.prototype.insertAdjacentElement = function (_at, k) { return this.parent.insertBefore(k, this.nextSibling); };
  delete w.report.trade_accounts; delete w.report.daemon;
  const S = w.S; w.S.listLoaded = true; S.list = [{ name, displayName: name, hasBacktest: true, symbol: o.sym, market: name === "btc" ? "swap" : "futures", universe: [] }];
  w.run("(b) => { confirmBox = (x) => { b.push(x); delCtx = { box: x }; $('del-scrim').hidden = false; }; }")(w.boxes);
  w.run(`spView = () => ({ st: "add", name: ${J(name)}, market: "crypto" }); spHeadSig = () => ""; spOosFail = () => false; trPickOff = () => false; presFirstGate = undefined; RP = RPC = { name: ${J(name)}, data: {} };
    poHelpGroup = () => document.createElement("span"); poOpen = async () => { TR.view = "po"; };`);
  const d = o.draft; if (d) { S.edits[name] = d.lots; if (d.ct) { S.ct.edits[name] = d.ct; S.ct.basis[name] = d.basis || 1e6; } }
  await w.run("spAmt")(S, { name, market: "crypto" }, null); await w.tick();
  const box = w.boxes[w.boxes.length - 1], all = () => box.extra.all(), inp = () => all().find((x) => x._id === "cf-in"), sel = () => all().find((x) => x.cls.has("set-sel"));
  return { w, S, name, box, sel,
    pick: (c) => { const s = sel(); s.value = c; s.on.change.forEach((f) => f({})); }, type: (x) => { const i = inp(); i.value = x; i.on.input.forEach((f) => f({})); },
    go: async () => { w.$("del-scrim").hidden = true; box.link.onClick(); await w.tick(); w.S.sig.cfg = null; w.run("poPaintCfg()"); },
    row: () => { const i = w.$("po-cfg").all().find((x) => x.dataset.amt === name), r = i.parent.parent.parent, txt = r.textContent, m = /tr\.txfProd\.(tmf|mxf|txf)/.exec(txt); return [i.value, m ? m[1].toUpperCase() : null]; },
    boxes: () => w.boxes.length, sv: () => w.$("po-cfg").all().find((x) => x.tagName === "BUTTON" && x.textContent === "tr.save"),
    bar() { const i = w.$("po-cfg").all().find((x) => x.dataset.amt === name); return { red: i.attrs["aria-invalid"], why: (w.$("po-cfg").all().find((x) => x._id === "tr-bad-" + name) || {}).textContent || "", off: this.sv().disabled }; },
    press() { const b = this.sv(); if (!b.disabled) b.click(); }, fix: (x) => { const i = w.$("po-cfg").all().find((y) => y.dataset.amt === name); i.value = x; i.on.input.forEach((f) => f({})); i.on.blur.forEach((f) => f({})); },
    save: async () => { w.run("trCfOpen")({ names: w.run("trNames()"), stored: w.run("trBase()"), opener: null }); const b = w.boxes[w.boxes.length - 1]; b.onOk && await b.onOk(); await w.tick(); return w.sent.filter((x) => x[0] === "amounts").map((x) => x[1]); } };
}
const last = (a) => a[a.length - 1] || {};

(async () => {
  for (const env of ["local", "cloud"]) {
    const tag = env === "cloud" ? "雲端" : "電腦";
    for (const [from, to, old, put] of [["MXF", "TMF", 1, 3], ["TMF", "MXF", 5, 2]]) {
      for (const draft of [null, { lots: 7 }, { lots: 9, ct: "TXF" }]) {
        const p = await open(env, { sym: from, lots: old, draft }); p.pick(to); p.type(String(put)); await p.go();
        const r = p.row(), s = await p.save();
        ok(`${tag}:${from}→${to} 填 ${put} 口${draft ? "(表上原本有草稿 " + J(draft) + ")" : ""} → 表上是 ${to} ${put} 口,存出去也是`, J(r) === J([String(put), to]) && last(s).amounts.txf === put && last(s).contracts && last(s).contracts.txf === to, [r, s]);
      }
    }
    { const p = await open(env, { sym: "MXF", lots: 1 }); p.type("3"); await p.go(); const r = p.row(), s = await p.save();
      ok(`${tag}:沒改合約 → 只帶口數,不送合約`, J(r) === J(["3", "MXF"]) && s.length === 1 && s[0].amounts.txf === 3 && !("contracts" in s[0]), [r, s]); }
    { const p = await open(env, { sym: "MXF", lots: 1, draft: { lots: 5, ct: "TMF" } }); p.type("3"); await p.go(); const r = p.row(), s = await p.save();
      ok(`${tag}:沒改合約、表上有待換的合約 → 以框裡為準,回到存著的合約`, J(r) === J(["3", "MXF"]) && s.length === 1 && s[0].amounts.txf === 3 && !("contracts" in s[0]), [r, s]); }
    { const p = await open(env, { sym: "MXF", lots: 1 }); p.pick("TMF"); p.pick("MXF"); p.type("2"); await p.go(); const r = p.row();
      ok(`${tag}:換過去又換回來 → 沒有待換的合約`, J(r) === J(["2", "MXF"]) && J(p.S.ct.edits) === "{}", [r, p.S.ct.edits]); }
    { const p = await open(env, { sym: "MXF", lots: 0 }); p.pick("TMF"); p.type("3"); await p.go(); const r = p.row(), s = await p.save();
      ok(`${tag}:還沒在策略組合裡 → 合約也一起帶`, J(r) === J(["3", "TMF"]) && last(s).contracts && last(s).contracts.txf === "TMF" && last(s).amounts.txf === 3, [r, s]); }
    for (const raw of ["1.5", "abc"]) for (const draft of [null, { lots: 9 }]) { const p = await open(env, { sym: "TMF", lots: 5, draft }); p.pick("MXF"); p.type(raw); await p.go(); const r = p.row(), b = p.bar(), n = p.boxes(); p.press(); const held = p.boxes() === n && !p.w.sent.length;
      p.fix("2"); const r2 = p.row(), b2 = p.bar(), s = await p.save();
      ok(`${tag}:換了合約、口數打成 ${raw}${draft ? "(表上有草稿)" : ""} → 原字帶過去、那一格標紅、〔儲存〕鎖住;改成 2 口才存得了`, J(r) === J([raw, "MXF"]) && b.red === "true" && /tr\.badLots/.test(b.why) && b.off && held && J(r2) === J(["2", "MXF"]) && b2.red !== "true" && !b2.off && last(s).amounts.txf === 2 && last(s).contracts.txf === "MXF", [r, b, held, r2, b2, s]); }
    { const p = await open(env, { sym: "TMF", lots: 5, draft: { lots: 1, ct: "MXF", basis: 30 } }); p.pick("MXF"); p.type("1"); await p.go(); p.w.run("trWith")(p.S, () => p.w.run("trCtPick")("txf", "TMF"));
      ok(`${tag}:帶過去之後在表上再換合約 → 照剛帶的口數換算(小台 1 口 = 微台 5 口),不用表上舊的基準`, J(p.row()) === J(["5", "TMF"]), p.row()); }
    for (const draft of [null, { lots: 9 }]) { const p = await open(env, { sym: "TMF", lots: 5, draft }); p.pick("MXF"); p.type(""); await p.go(); const r = p.row();
      ok(`${tag}:換了合約、口數空著${draft ? "(表上有草稿)" : ""} → 合約帶過去、口數留空,不拿舊的口數配新合約`, J(r) === J(["", "MXF"]) && p.S.edits.txf === 0, [r, p.S.edits]); }
    { const p = await open(env, { sym: "MXF", lots: 1, draft: { lots: 5, ct: "TMF" } }); p.type(""); await p.go(); const r = p.row();
      ok(`${tag}:框裡什麼都沒填 → 表上的草稿不動`, J(r) === J(["5", "TMF"]), r); }
    { const p = await open(env, { sym: "MXF", lots: 1, can: false }); const none = !p.sel(); p.type("3"); await p.go(); const r = p.row(), s = await p.save();
      ok(`${tag}:主機不支援換合約 → 框裡沒有合約可選,只帶口數`, none && J(r) === J(["3", "MXF"]) && s.length === 1 && s[0].amounts.txf === 3 && !("contracts" in s[0]), [none, r, s]); }
    { const p = await open(env, { sym: "MXF", lots: 1 }); p.pick("TMF"); p.type("3"); p.w.report.can_switch_contract = false; await p.go(); const s = await p.save();
      ok(`${tag}:框開著時主機變成不能換 → 合約照帶、存檔被擋下講原因,不會用原本的合約存`, s.length === 0 && p.S.save === "failed" && p.S.ct.edits.txf === "TMF", [s, p.S.save, p.S.saveErr]); }
    { const p = await open(env, { sym: "BTCUSDT", lots: 500, draft: { lots: 700 } }); const none = !p.sel(); p.type("1200"); await p.go(); const r = p.row(), s = await p.save();
      ok(`${tag}:加密貨幣不變 → 只帶金額,沒有合約`, none && r[0].replace(",", "") === "1200" && r[1] === null && J(p.S.ct.edits) === "{}" && s.length === 1 && s[0].amounts.btc === 1200 && !("contracts" in s[0]), [none, r, s, p.S.ct.edits]); }
  }
  if (red) { console.log(red + " 條沒過"); process.exitCode = 1; } else console.log("全過");
})().catch((e) => { console.log("FAIL  沒跑完 " + (e && e.stack)); process.exitCode = 1; });
