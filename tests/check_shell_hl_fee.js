// Hyperliquid 的 Blave 費,畫面這一側(renderer/trade.js):連接框的一句、設定 › 帳戶的〔Blave 費授權〕、總覽總權益卡正下方請一次。
//   1. api 沒給收費地址與費率、讀不到、舊 api:三處都跟沒有這件事一樣
//   2. 請一次:什麼時候出、什麼時候先收起來;別家帳戶壞著不影響;同一個主錢包一條
//   3. ✕:收得掉(進重畫的指紋)、記在 api、焦點
//   4. 開過授權頁回來會重讀;換人清掉
// 整支 trade.js 真的跑、讀畫出來的節點。主行程那一側在 check_shell_hyperliquid_local.js。跑法:node tests/check_shell_hl_fee.js
const fs = require("fs"), path = require("path");
const { world, T0 } = require("./_macct_world.js");
process.on("beforeExit", () => { console.log("FAIL  非同步測試沒有跑到結尾"); process.exit(1); });
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify, NOW = T0 / 1000, DAY = 86400000, HL = "hyperliquid", A2 = HL + "__a2", A3 = HL + "__a3";
const OWN = { credentials: true, pair: true, order: true, account: true }, RAW = { credentials: true, pair: true, order: false, account: false };
const WAL = (x) => ({ ok: true, equity: 10, positions: {}, api_wallet: Object.assign({ agent_check: "ok", valid_until: T0 + 90 * DAY, checked_at: NOW - 60 }, x || {}) });
const row = (account, ask, g) => ({ account, ask, g: g || 0 }), ON = (...rows) => ({ on: true, accounts: rows });

/* o.multi = [HL, okx__a2, HL a3] 三個帳戶;沒有 = 只有一個 Hyperliquid。o.fee = 主行程回的那一包("none" = 這版 preload 沒有這支) */
function mk(o) {
  o = Object.assign({ env: "local", fee: ON(row(HL, true)) }, o);
  const acct = (id, x) => Object.assign({ id, name: id, bound: true, halt: {}, alive: true, heartbeat_at: NOW, account: { ok: true } }, x || {});
  const rep = o.multi
    ? { venues: { [HL]: OWN, okx__a2: RAW, [A3]: RAW }, account: { read_at: NOW, venues: { [HL]: WAL(o.w1), okx__a2: { ok: true, equity: 20 }, [A3]: WAL(o.w3) } }, trade_accounts: [acct(HL, o.a1), acct("okx__a2", o.a2), acct(A3, o.a3)],
      config: { amounts: { a: 5 }, exchanges: { a: HL }, allocations: { a: { [HL]: 5, okx__a2: 5, [A3]: 5 } } }, daemon: { reconcilers: { [HL]: { wanted: true, running: true }, okx__a2: { wanted: true, running: true }, [A3]: { wanted: true, running: true } }, restart_account: true } }
    : { trade_accounts: undefined, venues: { [HL]: OWN }, account: { read_at: NOW, venues: { [HL]: WAL(o.w1) } }, last_reconcile: { ts: NOW - 60 }, config: { amounts: { a: 5 }, exchanges: { a: HL } }, daemon: o.env === "cloud" ? undefined : { reconciler: { wanted: true, running: true } } };
  const w = world({ env: o.env, report: Object.assign(rep, o.rep || {}) });
  w.calls = []; w.feats = []; w.fee = o.fee;
  w.run("(b) => Object.assign(window.blave, b)")(Object.assign({ hlFeeOpen: async (...a) => { w.calls.push(["open", ...a]); return true; }, hlFeeDismiss: async (...a) => { w.calls.push(["dismiss", ...a]); if (o.noSave) throw new Error("x"); return true; } },
    o.fee === "none" ? {} : { hlFee: async (...a) => { w.calls.push(["fee", ...a]); if (w.fee === "throw") throw new Error("x"); return w.fee; } }));
  w.focus = []; w.run("(f) => { window.addEventListener = f; }")((k, f) => { if (k === "focus") w.focus.push(f); });
  w.run("(e, f, m) => { libExtIcon = () => document.createElement('svg'); document.createElementNS = (n, x) => document.createElement(x); trackFeature = f; teamCloudMember = () => m; TR_BAGS.cloud.env = 'cloud'; TR_BAGS.local.env = 'local'; }")(w.El, (n) => w.feats.push(n), o.member === true);
  Object.assign(w.st, { running: true }, o.st || {}); w.st.cloud = o.env === "cloud" ? Object.assign(w.st.cloud, o.cloud || {}) : {};
  if (o.scope) w.S.scope = o.scope; if (o.pending) w.S.pending = o.pending; if (o.kind) w.run("(k) => { envCloudKind = () => k; }")(o.kind);
  w.$("cx-scrim").hidden = true; w.run("trPaint = () => trPaintOver()");
  w.over = async () => { w.run("trPaintOver")(); await w.tick(); w.run("trPaintOver")(); return w.$("tr-over"); };
  w.asks = () => w.$("tr-over").querySelectorAll(".hl-fee-ask");
  return w;
}
const dump = (n) => (typeof n === "string" ? n : [n.tagName, n.className, n._t, n.attrs, n.title, n.kids.map(dump)]);
const names = (w) => w.asks().map((x) => x.kids[0].textContent);
const shown = async (o) => { const w = mk(o); await w.over(); return names(w); };

(async () => {
  // ── 1 沒有這件事 ──
  const NONE = [["preload 沒有這支", "none"], ["讀不到", null], ["IPC 丟錯", "throw"], ["沒給收費地址與費率", { on: false, accounts: [] }], ["形狀不對", { on: true }]];
  for (const env of ["local", "cloud"]) for (const multi of [false, true]) {
    const base = mk({ env, multi, fee: "none" }), b0 = J(dump(await base.over()));
    ok(`1 ${env} ${multi ? "多帳戶" : "單帳戶"} 對照:總覽真的有畫東西`, b0.length > 500 && !b0.includes("hl-fee"));
    for (const [n, fee] of NONE) { const w = mk({ env, multi, fee }); ok(`1 ${env} ${multi ? "多" : "單"} ${n}:總覽一模一樣、不記曝光`, J(dump(await w.over())) === b0 && !w.feats.length, w.feats); }
    { const w = mk({ env, multi, fee: { on: true, accounts: [row(HL, false)] } }); ok(`1 ${env} ${multi ? "多" : "單"} 已同意或關掉過(ask 不是 true):總覽一模一樣`, J(dump(await w.over())) === b0); }
    { const w = mk({ env, multi, fee: ON() }); ok(`1 ${env} ${multi ? "多" : "單"} 收費開了、這個帳戶讀不到同意了沒:不出`, J(dump(await w.over())) === b0); }
  }

  // ── 2 請一次 ──
  const STOP = (gated) => ({ alive: false, heartbeat_at: NOW - 900, stopped: { reason: "machine_restart", at: NOW - 600, gated } });
  const MINE1 = { halt: { halted: true, source: "web", at: NOW - 60 } };
  for (const env of ["local", "cloud"]) {
    ok(`2 ${env} 單帳戶、運作中:出一條`, J(await shown({ env })) === J(["Hyperliquid"]), await shown({ env }));
    { const w = mk({ env }); const b = await w.over(), i = b.kids.findIndex((x) => x.cls && x.cls.has("ov-stats")), a = w.asks()[0];
      ok(`2 ${env} 在總權益卡正下方;由左到右是名稱、句子、連結、✕`, i >= 0 && b.kids[i + 1].cls.has("hl-fee-asks") && a.kids[1].textContent === "tr.hl.feeAsk" && a.kids[2].textContent === "tr.hl.feeLink" && a.kids[3].getAttribute("aria-label") === "tr.hl.feeAskX" && a.kids[3].title === "tr.hl.feeAskX");
      ok(`2 ${env} 沒有 role=status;曝光只記一次`, !/role/.test(J(dump(b.kids[i + 1]))) && J(w.feats) === J(["hl_fee_shown"]), w.feats); }
    ok(`2 ${env} 沒設金額照常出`, (await shown({ env, rep: { config: { amounts: { a: 0 }, exchanges: { a: HL } } } })).length === 1);
    { const NEVER = { daemon: { reconciler: { wanted: false, running: false } }, reconciler: { alive: false, heartbeat_at: null } }, w = mk({ env, rep: NEVER }), tx = (await w.over(), w.run("() => trHeadParts(envHeadState(TR.st, Date.now()), null).top")());
      ok(`2 ${env} 從沒啟動過下單(頁首「尚未啟動」):照出`, w.asks().length === 1 && tx === "tr.s.off", [names(w), tx]); }
    ok(`2 ${env} 自己按的已暫停照常出`, (await shown({ env, rep: { halt: { halted: true, source: "web", at: NOW - 60 } } })).length === 1);
    const HIDE = [
      ["31 天內到期", { w1: { valid_until: T0 + 20 * DAY } }], ["已失效", { w1: { valid_until: T0 - DAY } }], ["要重新連接", { w1: { agent_check: "foreign" } }], ["到期日讀不到", { w1: { agent_check: "unknown", valid_until: null } }],
      ["自動暫停", { rep: { halt: { halted: true, source: "reconciler", at: NOW - 60 } } }], ["agent 按的暫停", { rep: { halt: { halted: true, source: "agent", at: NOW - 60 } } }],
      ["讀不到帳", { rep: { account: { read_at: NOW, venues: { [HL]: Object.assign(WAL(), { ok: false, error: "x" }) } } } }], ["正在啟停", { pending: { want: "halted", sentAt: T0, at: T0, p: {} } }],
      ["回報停了", { st: { alive: false } }], ["主機重開後停著", { rep: { reconciler: STOP(true) } }], ["主機重開、沒能確認停住(要更新)", { rep: { reconciler: STOP(false) } }], ["自己按了暫停、之後主機又重開", { rep: { ...MINE1, reconciler: STOP(true) } }],
      ["Blave 重開過", { rep: { daemon: { reconciler: { wanted: false, running: false } }, reconciler: { alive: false, heartbeat_at: NOW - 900 } } }], ["異常停止", { rep: { daemon: { reconciler: { wanted: true, running: false } }, reconciler: { alive: false, heartbeat_at: NOW - 900 } } }],
      ["要先確認帳戶", { rep: { halt: { halted: true, source: "web", at: NOW - 60 }, account_guard: { book_hold: { venue: HL, at: NOW - 60 } } } }],
      ["自己按了暫停、但頁首有原因句", { rep: { halt: { halted: true, source: "web", at: NOW - 60, unexplained: [{ park_id: "p1", sym: "BTC", kind: "x" }] } } }],
      ["自己按了暫停、停單原因是錢包的事", { w1: { agent_check: "unknown", valid_until: T0 + 90 * DAY }, rep: { halt: { halted: true, source: "web", at: NOW - 60, reason: "[hl_main_key] hyperliquid" } } }]];
    for (const [n, x] of HIDE) ok(`2 ${env} ${n}:先不出`, (await shown({ env, ...x })).length === 0, await shown({ env, ...x }));
    { const w = mk({ env }); w.S.alertText = "x"; w.S.alertSrc = "cmd"; await w.over(); ok(`2 ${env} 頁首有紅字:先不出`, w.asks().length === 0); w.S.alertText = ""; await w.over(); ok(`2 ${env} 紅字排除後自己回來,不算關掉`, w.asks().length === 1); }
  }
  ok("2 這台電腦找不到私鑰:先不出", (await shown({ st: { hlLost: [HL] } })).length === 0);
  ok("2 雲端主機沒在跑、這一輪沒問到、回報過舊:先不出", (await shown({ env: "cloud", kind: "stopped" })).length === 0 && (await shown({ env: "cloud", cloud: { transient: true } })).length === 0 && (await shown({ env: "cloud", cloud: { stale: true } })).length === 0);
  { const w = mk({ rep: MINE1 }); w.run("(f) => { trCloseLeft = f; }")(() => true); await w.over(); ok("2 還有部位沒平掉:先不出", !w.asks().length); }
  { const w = mk({ env: "cloud" }); w.run("(f) => { trOwnPausedText = f; }")(() => "x"); await w.over(); ok("2 頁首在講你自己的主機已暫停:先不出", !w.asks().length); }
  ok("2 雲端主機停著(多帳戶):先不出", !(await shown({ env: "cloud", multi: true, kind: "stopped" })).length);
  ok("2 團隊主機的成員:不出、也不問", await (async () => { const w = mk({ env: "cloud", member: true }); await w.over(); return !w.asks().length && !w.calls.length; })());
  ok("2 沒綁 Hyperliquid 的人不打這支", await (async () => { const w = mk({ rep: { venues: { binance: OWN }, account: { read_at: NOW, venues: { binance: { ok: true, equity: 1 } } }, config: { amounts: { a: 5 }, exchanges: { a: "binance" } } } }); await w.over(); return !w.calls.length && w.$("tr-over").kids.length > 0; })());

  const AUTO = { halt: { halted: true, source: "reconciler", at: NOW - 60 } }, FAIL = { account: { ok: false, error: "x" } }, MINE = { halt: { halted: true, source: "web", at: NOW - 60 } };
  for (const env of ["local", "cloud"]) {
    const two = ON(row(HL, true, 0), row(A3, true, 1)), same = ON(row(HL, true, 0), row(A3, true, 0)), m = (x) => shown({ env, multi: true, fee: two, ...x });
    ok(`2 ${env} 兩個不同的主錢包:各一條`, J(await m()) === J([HL, A3]), await m());
    ok(`2 ${env} 別家帳戶壞著(頂列紅點會亮):照出`, J(await m({ a2: AUTO })) === J([HL, A3]) && J(await m({ a2: FAIL })) === J([HL, A3]) && J(await m({ a2: { bound: false } })) === J([HL, A3]), [await m({ a2: AUTO }), await m({ a2: FAIL })]);
    ok(`2 ${env} 一個 Hyperliquid 壞了只收它自己那條`, J(await m({ a1: AUTO })) === J([A3]) && J(await m({ a3: AUTO })) === J([HL]) && J(await m({ w3: { valid_until: T0 + 5 * DAY } })) === J([HL]), [await m({ a1: AUTO }), await m({ a3: AUTO })]);
    ok(`2 ${env} 這個帳戶自己按的已暫停:照出`, J(await m({ a1: MINE })) === J([HL, A3]), await m({ a1: MINE }));
    ok(`2 ${env} 同一個主錢包:出一條,名字用排在前面的`, J(await m({ fee: same })) === J([HL]));
    ok(`2 ${env} 同一個主錢包:任一個有事就收`, !(await m({ fee: same, a1: AUTO })).length && !(await m({ fee: same, a3: AUTO })).length && !(await m({ fee: same, w3: { agent_check: "foreign" } })).length);
    ok(`2 ${env} 看著一個帳戶:只出那個帳戶的;看著別家不出`, J(await m({ scope: A3 })) === J([A3]) && !(await m({ scope: "okx__a2" })).length && J(await m({ fee: same, scope: A3 })) === J([A3]));
    ok(`2 ${env} 整台自動暫停、整台重開停著:都收`, !(await m({ rep: AUTO })).length && !(await m({ rep: { reconciler: { alive: false, heartbeat_at: NOW - 900, stopped: { reason: "machine_restart", at: NOW - 600, gated: false } } } })).length);
    { const w = mk({ env, multi: true, fee: two }); w.S.acctErrs = { [HL]: { text: "x", cmd: "halt" } }; await w.over(); ok(`2 ${env} 帳戶列上有失敗的句子:只收它自己那條`, J(names(w)) === J([A3]), names(w)); }
    { const w = mk({ env, multi: true, fee: two }); w.S.pendBy = { [A3]: { want: "halted", sentAt: T0, at: T0, p: { acct: A3 } } }; await w.over(); ok(`2 ${env} 帳戶正在暫停:只收它自己那條`, J(names(w)) === J([HL]), names(w)); }
    ok(`2 ${env} 只有一個主錢包還沒同意:只出它的`, J(await m({ fee: ON(row(HL, false, 0), row(A3, true, 1)) })) === J([A3]));
    const HOLD = { account_guard: { book_hold: { venue: HL, at: NOW - 60 } } }, PARK = { halt: { halted: true, source: "web", at: NOW - 60, unexplained: [{ park_id: "p1", sym: "BTC", kind: "x" }] } };
    ok(`2 ${env} 帳戶要先確認、帳戶對不上:只收它自己那條`, J(await m({ a1: HOLD })) === J([A3]) && J(await m({ a1: PARK })) === J([A3]), [await m({ a1: HOLD }), await m({ a1: PARK })]);
    ok(`2 ${env} 整台自己按的暫停:照出;整台重開後停著、正在啟停:都收`, J(await m({ rep: MINE })) === J([HL, A3]) && !(await m({ rep: { halt: MINE.halt, reconciler: { alive: true, heartbeat_at: NOW, stopped: { reason: "machine_restart", at: NOW - 600, gated: true } } } })).length && !(await m({ pending: { want: "halted", sentAt: T0, at: T0, p: {} } })).length,
      [await m({ rep: MINE }), await m({ rep: { halt: MINE.halt, reconciler: { alive: true, heartbeat_at: NOW, stopped: { reason: "machine_restart", at: NOW - 600, gated: true } } } }), await m({ pending: { want: "halted", sentAt: T0, at: T0, p: {} } })]);
    { const w = mk({ env, multi: true, fee: two, a1: MINE }); w.run("(f) => { trCloseLeft = f; }")((r) => !!r && r.__acct === HL); await w.over();
      ok(`2 ${env} 還有部位沒平掉:只收那個帳戶的`, J(names(w)) === J([A3]), names(w)); }
    { const w = mk({ env, multi: true, fee: two }); w.run("() => { const o = trAcctTblRows; trAcctTblRows = (r) => o(r).map((x) => (x.id === 'hyperliquid' ? Object.assign({}, x, { why: 'x' }) : x)); }")(); await w.over(); ok(`2 ${env} 列上有原因短句:只收它自己那條`, J(names(w)) === J([A3]), names(w)); }
    { const w = mk({ env, multi: true, fee: two }); w.S.ub = { id: "okx__a2", state: "run", multi: true, rows: [] }; await w.over(); const a = names(w); w.S.ub = { id: HL, state: "run", multi: true, rows: [] }; await w.over(); ok(`2 ${env} 平倉後解除:別家不影響,自己的收`, J(a) === J([HL, A3]) && J(names(w)) === J([A3]), [a, names(w)]); }
  }

  // ── 3 ✕ 與連結 ──
  for (const noSave of [false, true]) {
    const w = mk({ multi: true, fee: ON(row(HL, true, 0), row(A3, true, 1)), noSave }), foc = []; await w.over(); w.El.prototype.focus = function () { foc.push(this.id || this.className); };
    const x = w.asks()[0].kids[3]; x.click(); const left = names(w), f1 = foc.slice(); w.adv(299); w.asks()[0].kids[3].click(); await w.tick(); const left2 = w.asks().length; w.adv(1); w.asks()[0].kids[3].click(); await w.tick();
    ok(`3 按 ✕ 當下就收、記在 api;0.3 秒內連點的第二下不會關掉補上來的那條${noSave ? ";沒存成也收、不跳錯誤" : ""}`, J(left) === J([A3]) && left2 === 1 && !w.asks().length && J(w.calls.filter((c) => c[0] === "dismiss")) === J([["dismiss", "local", HL], ["dismiss", "local", A3]]) && w.S.alertText !== "x" && !w.S.alertText, [left, w.calls]);
    ok("3 焦點:有下一條移到它的 ✕,沒有就到頁面標題", f1.join() === "ph-notice-x" && foc.slice(1).join() === "tr-h", foc);
    ok("3 埋點:出現一次、每按一次 ✕ 一次", J(w.feats) === J(["hl_fee_shown", "hl_fee_close", "hl_fee_close"]), w.feats);
  }
  { const w = mk({ multi: true, fee: ON(row(HL, true, 0), row(A3, true, 0)) }); await w.over(); w.asks()[0].kids[3].click(); ok("3 同一個主錢包:關一次兩個帳戶都不再出", !w.asks().length); w.S.scope = A3; await w.over(); ok("3 切到另一個帳戶也不出", !w.asks().length); }
  { const w = mk(); await w.over(); w.asks()[0].kids[2].click(); await w.tick(); ok("3 邀請的連結:開授權頁、帶得出是從邀請來的", J(w.calls.pop()) === J(["open", "local", HL, true]) && w.feats.pop() === "hl_fee_open"); }

  { const w = mk(); await w.over(); w.run("(f) => { window.blave.hlFeeOpen = f; }")(async () => false); w.asks()[0].kids[2].click(); await w.tick(); ok("3 連按的那一下沒有多開一頁:不記一次", J(w.feats) === J(["hl_fee_shown"]), w.feats); }
  for (const env of ["local", "cloud"]) {
    const say = (w) => w.asks().map((x) => [x.kids[2].getAttribute("aria-label"), x.kids[3].getAttribute("aria-label")]), nm = (k, n) => "macct.rowAria" + J({ btn: k, name: n });
    const w = mk({ env, multi: true, fee: ON(row(HL, true, 0), row(A3, true, 1)) }); await w.over();
    ok(`3 ${env} 兩個 Hyperliquid 帳戶:連結與 ✕ 的讀屏名帶帳戶名,看得到的字不變`, J(say(w)) === J([HL, A3].map((n) => [nm("tr.hl.feeLink", n), nm("tr.hl.feeAskX", n)])) && w.asks()[0].kids[2].textContent === "tr.hl.feeLink" && w.asks()[0].kids[3].title === "tr.hl.feeAskX", say(w));
    const p = [HL, A3].map((id) => w.run("(id) => trHlFeeRow(id)")(id).kids[0].getAttribute("aria-label")); ok(`3 ${env} 設定頁那兩顆連結也帶`, J(p) === J([HL, A3].map((n) => nm("tr.hl.feeLink", n))), p);
    const q = mk({ env }); await q.over(); ok(`3 ${env} 只有一個:照原本的字`, J(say(q)) === J([[null, "tr.hl.feeAskX"]]) && q.run("(id) => trHlFeeRow(id)")(HL).kids[0].getAttribute("aria-label") === null, say(q));
    // 重畫(內容有變)之後焦點回到同一條的同一顆
    for (const i of [2, 3]) { const f = mk({ env, multi: true, fee: ON(row(HL, true, 0), row(A3, true, 1)) }), foc = []; await f.over(); const old = f.asks()[1].kids[i]; f.run("(n) => { document.activeElement = n; }")(old);
      const qs = f.El.prototype.querySelector; f.El.prototype.contains = function (n) { return this.all().includes(n); }; f.El.prototype.querySelector = function (q) { const m = /^\[data-fk="(.*)"\]$/.exec(q); return m ? this.all().find((x) => x.dataset && x.dataset.fk === m[1]) || null : qs.call(this, q); };
      f.El.prototype.focus = function () { foc.push(this); }; f.report.states = { a: { x: 1 } }; f.run("trPaintOver")(); const now2 = f.asks()[1].kids[i];
      ok(`3 ${env} 重畫不掉焦點(${i === 2 ? "連結" : "✕"})`, now2 !== old && foc.length === 1 && foc[0] === now2, foc.length); }
  }
  // 同一個主錢包在這台電腦和雲端都有:關掉一邊,另一邊切過去就不出,api 記好後重讀(不等 10 分鐘)
  for (const env of ["local", "cloud"]) for (const slow of [false, true]) {
    const o = env === "cloud" ? "local" : "cloud", w = mk({ env }), got = [], flip = (e) => w.run("(e) => { TR = TR_BAGS[e]; ENV.cur = e; TR.sig = {}; }")(e); let go = null, late = null;
    w.run("(o, s, a) => { TR_BAGS[o].st = Object.assign({}, s, { cloud: Object.assign({}, TR_BAGS.cloud.st && TR_BAGS.cloud.st.cloud) }); TR_BAGS[o].api = a; TR_BAGS[o].open = true; TR_BAGS[o].view = 'tr'; TR_BAGS[o].tab = 'over'; }")(o, w.st, {});
    w.run("(f, g) => { window.blave.hlFee = f; window.blave.hlFeeDismiss = g; }")((e) => { got.push(e); return e === o && slow && got.filter((x) => x === o).length === 2 ? new Promise((r) => { late = r; }) : Promise.resolve(w.fee); }, () => new Promise((r) => { go = r; }));
    const see = async () => { w.run("trPaintOver")(); await w.tick(); w.run("trPaintOver")(); return w.asks().length; };
    flip(o); const a = await see(); if (slow) { w.run("(e) => { TR_HL_FEE[e].at = 0; }")(o); await see(); }   // slow:另一邊正好有一趟還沒回來
    flip(env); const b = await see(); w.asks()[0].kids[3].click(); flip(o); w.run("trPaintOver")(); const c = w.asks().length;
    w.fee = ON(row(HL, false)); go(true); await w.tick(); if (late) { late(ON(row(HL, true))); await w.tick(); } const n = got.filter((x) => x === o).length, d = await see();
    ok(`3 在 ${env} 按 ✕:${o} 那邊馬上收、記好後重讀一次${slow ? "(當時正好有一趟沒回來,那趟的舊答案不算數)" : ""}`, a === 1 && b === 1 && c === 0 && d === 0 && got.filter((x) => x === o).length === (slow ? 3 : 2), [a, b, c, d, n, got]);
  }

  // ── 4 重讀 ──
  { const w = mk(); await w.over(); w.adv(30000); await w.over(); const n = () => w.calls.filter((c) => c[0] === "fee"); const a = n().length;
    w.focus.forEach((f) => f()); await w.tick(); ok("4 平常回到視窗、每一輪重畫都不重問", a === 1 && n().length === 1, w.calls);
    w.asks()[0].kids[2].click(); w.adv(20000); w.fee = ON(row(HL, false)); w.focus.forEach((f) => f()); await w.tick();
    ok("4 開過授權頁再回來:重問、要最新的;同意了就收", J(n()[1]) === J(["fee", "local", true]) && !w.asks().length, w.calls); }
  { const w = mk({ fee: null }); await w.over(); w.adv(61000); w.fee = ON(row(HL, true)); await w.over(); ok("4 沒讀到的一分鐘後再試", w.asks().length === 1, w.calls); }
  { const w = mk(); await w.over(); w.adv(601000); w.st.report.reported_at = w.now() / 1000; w.fee = null; await w.over(); ok("4 後來讀不到:邀請收起來,不當成沒同意", !w.asks().length); }
  { const w = mk(); await w.over(); w.fee = ON(); w.run("trHlFeeReset")(); await w.over(); ok("4 換人之後不留上一個人的", !w.asks().length && /trHlFeeReset\(\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "team.js"), "utf8").split("function teamReset() {")[1].split("\n}")[0])); }

  // ── 設定 › 帳戶那一行 ──
  { const at = (fee, o) => { const w = mk({ fee, ...o }); return [w, w.run("(r, id) => { const p = trHlFeeRow(id); return p; }")]; };
    for (const env of ["local", "cloud"]) {
      const [w, f] = at(ON(row(HL, false)), { env }); f(w.report, HL); await w.tick(); const p = f(w.report, HL); p.kids[0].click(); await w.tick();
      ok(`5 ${env} 收費開了:一顆連結,不寫狀態;按了開同一頁、不算從邀請來`, p.kids.length === 1 && p.textContent === "tr.hl.feeLink" && J(w.calls.pop()) === J(["open", env, HL, false]) && J(w.feats) === J(["hl_fee_set"]), [w.calls, w.feats]);
      for (const [n, fee] of NONE.slice(0, 4)) { const [q, g] = at(fee, { env }); g(q.report, HL); await q.tick(); ok(`5 ${env} ${n}:沒有這一行`, g(q.report, HL) === null); } }
    const [w, f] = at(ON(row(HL, true)), { env: "cloud", member: true }); f(w.report, HL); await w.tick(); ok("5 團隊主機的成員:沒有這一行", f(w.report, HL) === null); }

  // ── api 開關關著:清單照給、ask 全是 false ──
  for (const env of ["local", "cloud"]) { const w = mk({ env, multi: true, fee: ON(row(HL, false, 0), row(A2, false, 1)) }); await w.over();
    const at = w.run("(id) => trHlFeeRow(id)"); at(HL); await w.tick();
    ok(`5 ${env} api 開關關著:兩個帳戶的設定都有連結(撤得了),總覽一個都不請、不記曝光`, [HL, A2].every((id) => { const p = at(id); return !!p && p.textContent === "tr.hl.feeLink"; }) && !w.asks().length && !w.feats.length, [names(w), w.feats]); }

  // ── 連接框 ──
  { const W = async (fee, cxf) => { const w = mk({ fee }), draw = () => { const b = new w.El("div"); w.run("(b, x) => { Object.assign(CXF, { env: 'local', venue: HYPERLIQUID, hl: false, acct: null, bound: false }, x); cxHlBody(b, {}, null); }")(b, cxf || {}); return b.kids.map((k) => k.textContent); }; draw(); await w.tick(); return draw(); };
    ok("6 新連接:MetaMask 那句下面接收費那句", J(await W(ON())) === J(["cx.hl.note", "cx.hl.fee"]), await W(ON()));
    ok("6 加一個帳戶也是新連接", J(await W(ON(), { acct: { kind: "add" } })) === J(["cx.hl.note", "cx.hl.fee"]));
    ok("6 續期、換這個帳戶的錢包:不出", J(await W(ON(), { bound: true })) === J(["cx.hl.note"]) && J(await W(ON(), { bound: true, acct: { kind: "rekey", a: { id: A2 } } })) === J(["cx.hl.note"]));
    for (const [n, fee] of NONE.slice(0, 4)) ok(`6 ${n}:跟原本一樣只有一句`, J(await W(fee)) === J(["cx.hl.note"])); }

  // ── 字 ──
  { const S = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"), has = (k, v) => S.includes(`"${k}": "${v}"`);
    ok("7 三處的字照定稿,中英都有", has("cx.hl.fee", "Blave 每筆成交另收 0.02%，要在錢包簽名同意。") && has("cx.hl.fee", "Blave charges 0.02% per fill. You’ll agree to it in your wallet.") && has("tr.hl.feeLink", "Blave 費授權") && has("tr.hl.feeLink", "Blave Fee Approval")
      && has("tr.hl.feeAsk", "Blave 每筆成交另收 0.02%，同意後才收，續期前要先同意。") && has("tr.hl.feeAsk", "Blave charges 0.02% per fill once you agree, which you must do before renewing.") && has("tr.hl.feeAskX", "關掉，不再出現") && has("tr.hl.feeAskX", "Close and don’t show again")); }
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
