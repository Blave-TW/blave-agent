// 電腦版 自動下單 › 設定 › 下單方式(0.1.26;整個組合一種,機器端 runtime/exec_style.py)。不起 Electron:
//   ① 允許清單:execution 在 daemon.js UI_COMMANDS、ENV_CLOUD_CMDS、main.js CLOUD_SHIPPED;argsOk 只收 execution_default
//      (+ 每一項都等於它的展開 map),時長整數 1–1440、bool 不收、custom 模組名同機器端
//   ② 純函式:spec ↔ 鍵、送出的兩份(市價 = 空 map)、時長輸入、現值讀報告的 execution_effective(沒有才讀 config)
//   ③ 畫面(假 DOM):三選一;TWAP 多時長格;custom 是現值才列;統一／群益 → 停用、顯示市價、那一行說明;設定檔讀不到不給改
//   ④ 互動:選單改了立即送、時長格看不懂不送並講一行;送出失敗退回並講原因;成功記 exec_set
//   ⑤ 文案:「每支策略的下單方式在網頁」那兩句不在了
// 跑法:node tests/check_shell_exec_global.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
let red = 0; const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || !info ? "" : "\n      " + info)); if (!c) red++; };
const J = JSON.stringify;
const read = (f) => fs.readFileSync(f, "utf8");
const cutF = (s, n) => { const i = s.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return (s.slice(Math.max(0, i - 6), i) === "async " ? "async " : "") + s.slice(i, k + 1); } throw new Error("unclosed " + n); };
const trade = read(path.join(R, "trade.js")), main = read(path.join(SHELL, "main.js")), S = read(path.join(R, "strings.js"));

// ── ① 允許清單 ──
const { UI_COMMANDS, argsOk } = require(path.join(SHELL, "daemon.js"));
ok("① daemon.js UI_COMMANDS、ENV_CLOUD_CMDS、CLOUD_SHIPPED 都有 execution", UI_COMMANDS.has("execution")
  && /const ENV_CLOUD_CMDS = \[[^\]]*"execution"/.test(trade) && /const CLOUD_SHIPPED = \[[^\]]*"execution"/.test(main));
const TW = { type: "twap", duration_min: 30 };
const GOOD = [{ execution_default: { type: "market" } }, { execution_default: { type: "market" }, execution: {} },
  { execution_default: { type: "chase" }, execution: { a: { type: "chase" }, "b-2_x": { type: "chase" } } },
  { execution_default: TW, execution: { a: TW } }, { execution_default: { type: "twap", duration_min: 1 } }, { execution_default: { type: "twap", duration_min: 1440 } }];
ok("① argsOk 收:市價／追價／TWAP 1 與 1440 分,展開 map 選填", GOOD.every((a) => argsOk("execution", a)));
const BAD = [{}, { execution: { a: TW } }, { execution_default: { type: "custom", module: "my_exec" } }, { execution_default: null }, { execution_default: "market" }, { execution_default: { type: "limit" } },
  { execution_default: { type: "market", x: 1 } }, { execution_default: { type: "twap" } }, { execution_default: { type: "twap", duration_min: 0 } },
  { execution_default: { type: "twap", duration_min: 1441 } }, { execution_default: { type: "twap", duration_min: 30.5 } },
  { execution_default: { type: "twap", duration_min: "30" } }, { execution_default: { type: "twap", duration_min: true } },
  { execution_default: { type: "custom", module: "../x" } }, { execution_default: { type: "custom", module: "Mod" } },
  { execution_default: TW, execution: { a: { type: "market" } } }, { execution_default: TW, execution: { a: { duration_min: 30, type: "twap" } } },
  { execution_default: TW, execution: { "../x": TW } }, { execution_default: TW, execution: ["a"] }, { execution_default: TW, x: 1 },
  { execution_default: { type: "chase" }, execution: Object.fromEntries(Array.from({ length: 201 }, (_, i) => ["s" + i, { type: "chase" }])) }, null, []];
ok("① argsOk 拒:custom(只能跟 agent 設)、少 execution_default、壞型別／時長／模組名、map 跟 execution_default 不一樣、多欄位、超過 200 支", BAD.every((a) => !argsOk("execution", a)),
  J(BAD.filter((a) => argsOk("execution", a))));

// ── ② 純函式 ──
const pure = vm.createContext({});
["trExecKey", "trExecSpec", "trExecArgs", "trExecMinutes", "trExecStored"].forEach((n) => vm.runInContext(cutF(trade, n), pure));
const P = (expr) => vm.runInContext(expr, pure);
ok("② trExecKey:twap 時長 Number() 後取整、clamp 到 1440;轉不出數字 / 不認得的型別 = 市價;custom 模組名不合法 = 市價",
  P(`[trExecKey({type:"twap",duration_min:"30"}), trExecKey({type:"twap",duration_min:2000}), trExecKey({type:"twap",duration_min:"x"}), trExecKey({type:"chase"}),
     trExecKey({type:"custom",module:"my_exec"}), trExecKey({type:"custom",module:"../x"}), trExecKey({type:"limit"}), trExecKey(null)].join()`)
  === "twap:30,twap:1440,market,chase,custom:my_exec,market,market,market");
const keys = ["market", "twap:15", "twap:1440", "chase"];
ok("② trExecArgs:每一個鍵送出的兩份都過 argsOk;市價的展開 map 是空的,其餘每支成員一份",
  keys.every((k) => argsOk("execution", JSON.parse(J(P(`trExecArgs(${J(k)}, {a: 100, b: 0})`)))))
  && J(P(`trExecArgs("market", {a: 1})`)) === J({ execution_default: { type: "market" }, execution: {} })
  && J(P(`trExecArgs("twap:15", {a: 1, b: 0})`)) === J({ execution_default: { type: "twap", duration_min: 15 }, execution: { a: { type: "twap", duration_min: 15 }, b: { type: "twap", duration_min: 15 } } })
  && J(P(`trExecArgs("chase", null)`)) === J({ execution_default: { type: "chase" }, execution: {} }));
ok("② trExecMinutes:只收 1–1440 的整數(可帶前後空白)", P(`[trExecMinutes("15"), trExecMinutes(" 90 "), trExecMinutes("1440"), trExecMinutes("0"), trExecMinutes("1441"),
  trExecMinutes("1.5"), trExecMinutes("-3"), trExecMinutes(""), trExecMinutes("abc"), trExecMinutes(null)].map(String).join()`) === "15,90,1440,null,null,null,null,null,null,null");
ok("② trExecStored:讀 execution_effective;沒有這欄(舊 runtime)讀 config.execution_default;設定檔讀不到 = null",
  P(`[trExecStored({config:{}, execution_effective:{type:"chase"}}), trExecStored({config:{execution_default:{type:"twap",duration_min:20}}}),
      trExecStored({config:{}}), trExecStored({config:null, execution_effective:null}), trExecStored(null)].map(String).join()`) === "chase,twap:20,market,null,null");

// ── ③④ 畫面與互動(假 DOM)──
function mk(tag) {
  return { tag, children: [], attrs: {}, dataset: {}, on: {}, textContent: "", value: "", disabled: false, className: "", id: "",
    appendChild(c) { this.children.push(c); return c; }, append(...cs) { cs.forEach((c) => this.children.push(typeof c === "string" ? { tag: "#text", textContent: c, children: [] } : c)); },
    setAttribute(k, v) { this.attrs[k] = v; }, addEventListener(e, f) { this.on[e] = f; } };
}
const all = (n) => [n].concat(...(n.children || []).map(all));
const find = (root, id) => all(root).find((n) => n.id === id);
const text = (root) => all(root).map((n) => n.textContent || "").join("|");
const note = (root) => (all(root).find((n) => n.className === "pfs-msg tr-exec-note") || {}).textContent;
// 「下單方式」(或「市價」)是 tr-tipb 鈕、aria-describedby 指到 role=tooltip 的氣泡 → 回氣泡的字;不是就回 null
const tipOf = (root, word) => { const b = all(root).find((n) => /\btr-tipb\b/.test(n.className)), tip = all(root).find((n) => n.attrs && n.attrs.role === "tooltip");
  return b && tip && b.attrs["aria-describedby"] === tip.id && b.textContent === word ? tip.textContent : null; }, howTip = (root) => tipOf(root, "tr.exec");
const sent = [], said = [], tracked = [];
const ctx = vm.createContext({ LANG: "zh", J, document: { createElement: mk, createDocumentFragment: () => mk("#frag"), createTextNode: (s) => ({ tag: "#text", textContent: s, children: [] }) }, sent, said, tracked,
  t: (k, p) => k + (p ? J(p) : ""), srSay: (m) => said.push(m), trackFeature: (n) => tracked.push(n), trPollSoon() {}, trPaint() {}, trPaintSet() {},
  trTwBroker: (id) => id === "capital" || id === "president" || (id === "sinopac" && ctx.SINOPAC_LOCAL_ON), ENV: { cur: "local" }, trSendError: (res) => "ERR:" + (res && res.error),
  trSec: (label) => { const s = mk("div"); s.appendChild(label); return s; }, trVenueLabel: (v) => v });
const TA = { value: "", focused: 0, sel: null, focus() { this.focused++; }, setSelectionRange(a, b) { this.sel = [a, b]; } };
Object.assign(ctx, { $: (id) => (id === "ta" ? TA : null), autosize() {}, paneSt: { chat: { off: true } }, paneToggle(n, off) { ctx.paneSt.chat.off = off; } });
["trEl", "trTipLabel", "trExecKey", "trExecSpec", "trExecArgs", "trExecMinutes", "trExecStored", "trExecCurrent", "trExecAt", "trCatchHow", "trSetRow", "trSetTip", "trMulti", "trAcctVenue", "trAcctSeq", "trAcctNameClean", "trAcctList", "trAcctFillNames", "trScopeAcct", "trExecTw", "trExecSection", "trNotOwner", "trExecSend", "trExecAskCustom"].forEach((n) => vm.runInContext(cutF(trade, n), ctx));
vm.runInContext((trade.match(/^const TR_ACCT_(?:ID|SCOPED)_RE = .*$/gm) || []).join("\n").replace(/^const /gm, "var "), ctx);
vm.runInContext(`var SINOPAC_LOCAL_ON = false; var trTipSeq = 0; var TR_TWAP_DEFAULT_MIN = 15; var REP = null; var VID = "binance"; function trReport() { return REP; } function trVenueId() { return VID; }
  var TR = { env: "local", open: true, sig: {}, sending: {}, exec: { edit: null, err: null, raw: null },
    api: { tradeSend: async (cmd, args) => { sent.push([cmd, args]); return globalThis.NEXT || { ok: true }; } } };
  async function trSend(S, cmd, args) { return S.api.tradeSend(cmd, args); }`, ctx);
const paint = (rep, id) => { ctx.REP = rep; const box = mk("div"); vm.runInContext("(b, r, id) => trExecSection(b, r, id)", ctx)(box, rep, id); return box; };
const rep = (eff, cfg) => ({ config: Object.assign({ amounts: { a: 100, b: 0 } }, cfg || {}), execution_effective: eff });

let box = paint(rep({ type: "market" }), "okx"), sel = find(box, "tr-exec-sel");
ok("③ 市價:三個選項 + 常駐的「自訂，跟 agent 說」入口、選中市價、沒有時長格、沒有說明行(tr.exec.all 退役)",
  !!sel && J(sel.children.map((o) => o.value)) === J(["market", "twap", "chase", "custom-ask"]) && sel.children[3].textContent === "tr.exec.customAsk" && sel.value === "market" && !sel.disabled
  && !find(box, "tr-exec-min") && note(box) === undefined && !all(box).some((n) => n.className === "tip") && !/noteTwap|noteChase|tr\.exec\.tw\b/.test(text(box)));
box = paint(rep({ type: "twap", duration_min: 45 }), "binance"); sel = find(box, "tr-exec-sel");
let min = find(box, "tr-exec-min");
ok("③ TWAP 45 分:選單停在 TWAP、時長格是 45;原理收進「下單方式」的 tooltip(稽核 W3),沒有說明行", sel.value === "twap" && !!min && min.value === "45" && howTip(box) === "tr.exec.noteTwap" && note(box) === undefined);
box = paint(rep({ type: "chase" }), "okx");
ok("③ 限價追價:原理收進「下單方式」的 tooltip,沒有說明行", howTip(box) === "tr.exec.noteChase" && note(box) === undefined);
box = paint(rep({ type: "custom", module: "my_exec" }), "okx"); sel = find(box, "tr-exec-sel");
ok("③ custom 是現值:列成第四個選項並選中(只能跟 agent 建,這裡不新增),入口項排最後", sel.children.length === 5 && sel.value === "custom:my_exec" && sel.children[4].value === "custom-ask");
// Hyperliquid 還不能限價追價,機器改送市價:列名下面一行講清楚、選單指到它;只有它時不掛「掛限價單跟著盤口移動」那個提示
{ const multi = (eff, l) => Object.assign(rep(eff), { trade_accounts: l.map((id) => ({ id })) }), CH = { type: "chase" }, look = (b) => { const s = find(b, "tr-exec-sel"); return [s && s.value, notes(b), howTip(b), (s && s.attrs["aria-describedby"]) || null]; };
  const notes = (b) => all(b).filter((n) => n.className === "pfs-msg tr-exec-note").map((n) => n.textContent).join();
  const got = [paint(rep(CH), "hyperliquid"), paint(multi(CH, ["hyperliquid", "okx__a2"]), "hyperliquid"), paint(multi(CH, ["okx", "hyperliquid__a2"]), "okx"), paint(multi(CH, ["president", "hyperliquid__a2"]), "president"),
    paint(rep({ type: "twap", duration_min: 30 }), "hyperliquid"), paint(rep({ type: "market" }), "hyperliquid"), paint(rep(CH), "okx")].map(look);
  ok("③ 限價追價＋Hyperliquid:多一行、選單留著限價追價;混了別家照掛提示;再加台灣期貨兩行都出;TWAP、市價、沒有 Hyperliquid 不出",
    J(got) === J([["chase", "tr.exec.chaseHl", null, "tr-exec-hl"], ["chase", "tr.exec.chaseHl", "tr.exec.noteChase", "tr-exec-hl"], ["chase", "tr.exec.chaseHl", "tr.exec.noteChase", "tr-exec-hl"], ["chase", "tr.exec.chaseHl,tr.exec.tw", null, "tr-exec-hl"],
      ["twap", "", "tr.exec.noteTwap", null], ["market", "", null, null], ["chase", "", "tr.exec.noteChase", null]]), got); }
{ const multi = (l) => Object.assign(rep({ type: "chase" }), { trade_accounts: l.map((id) => ({ id })) }), look = (b) => [all(b).filter((n) => n.className === "pfs-msg tr-exec-note").map((n) => n.textContent).join(), find(b, "tr-exec-sel").attrs["aria-describedby"] || null];
  const got = [paint(rep({ type: "chase" }), "coinw"), paint(multi(["hyperliquid", "coinw__a2"]), "hyperliquid"), paint(rep({ type: "market" }), "coinw"), paint(rep({ type: "twap", duration_min: 30 }), "coinw")].map(look);
  ok("③ 限價追價＋CoinW:同一個位置一行「出場一律用市價」,跟 Hyperliquid 那行並存;市價、TWAP 不出", J(got) === J([["tr.exec.chaseCoinw", "tr-exec-cw"], ["tr.exec.chaseHl,tr.exec.chaseCoinw", "tr-exec-hl tr-exec-cw"], ["", null], ["", null]]), got); }
for (const tw of ["president", "capital"]) {
  box = paint(rep({ type: "twap", duration_min: 30 }), tw);
  ok(`③ ${tw}(帳戶全部是台灣期貨券商):沒得選,寫「市價」、原因在它的 tooltip,不畫選單與時長格、不另寫一行`, !find(box, "tr-exec-sel") && !find(box, "tr-exec-min")
    && tipOf(box, "tr.exec.market") === "tr.exec.tw" && note(box) === undefined);
  box = paint(Object.assign(rep({ type: "twap", duration_min: 30 }), { trade_accounts: [{ id: tw }, { id: "okx__a2" }] }), tw); sel = find(box, "tr-exec-sel");
  ok(`③ ${tw}＋加密帳戶、全部帳戶:選單可以改、寫存著的值與時長、列「自訂，跟 agent 說」(同網頁)、那一行講台灣期貨一律市價`, !sel.disabled && sel.value === "twap" && find(box, "tr-exec-min").value === "30"
    && J(sel.children.map((o) => o.value)) === J(["market", "twap", "chase", "custom-ask"])
    && note(box) === "tr.exec.tw");
}
// 永豐開放後(旗標開)同樣停用、同一行;那一行不點名券商(設計稽核 11-24 必修 3:「台灣期貨一律以市價下單。」),之後再加券商不用改字
ok("③ trade.js 的 trTwBroker 在旗標開時認永豐、富邦", /function trTwBroker\(id\) \{ return id === "capital" \|\| id === "president" \|\| \(id === "sinopac" && SINOPAC_LOCAL_ON\) \|\| \(id === "fubon" && typeof FUBON_LOCAL_ON !== "undefined" && FUBON_LOCAL_ON\); \}/.test(trade));
ctx.SINOPAC_LOCAL_ON = true;
box = paint(rep({ type: "chase" }), "sinopac");
ok("③ 旗標開、只有 sinopac:寫「市價」、原因在 tooltip", !find(box, "tr-exec-sel") && tipOf(box, "tr.exec.market") === "tr.exec.tw" && note(box) === undefined);
box = paint(Object.assign(rep({ type: "chase" }), { trade_accounts: [{ id: "sinopac" }, { id: "binance__a2" }] }), "sinopac"); sel = find(box, "tr-exec-sel");
ok("③ 旗標開、sinopac＋加密帳戶、全部帳戶:選單可以改、寫存著的值、那一行是 tr.exec.tw", !sel.disabled && sel.value === "chase" && note(box) === "tr.exec.tw");
ctx.SINOPAC_LOCAL_ON = false;
box = paint({ config: null }, "okx");
ok("③ 設定檔讀不到:沒有選單,一行說明", !find(box, "tr-exec-sel") && /tr\.exec\.unread/.test(text(box)));

(async () => {
  const flush = () => new Promise((r) => setImmediate(r));
  box = paint(rep({ type: "market" }), "okx"); sel = find(box, "tr-exec-sel");
  sel.value = "chase"; sel.on.change(); await flush();
  ok("④ 選追價:立即送 execution,兩份(execution_default + 每支成員),成功記 exec_set",
    sent.length === 1 && sent[0][0] === "execution" && J(sent[0][1]) === J({ execution_default: { type: "chase" }, execution: { a: { type: "chase" }, b: { type: "chase" } } })
    && tracked.join() === "exec_set");
  ctx.TR.exec = { edit: null, err: null, raw: null }; sent.length = 0;
  box = paint(rep({ type: "market" }), "okx"); sel = find(box, "tr-exec-sel");
  sel.value = "twap"; sel.on.change(); await flush();
  ok("④ 從市價選 TWAP:用預設 15 分送", sent.length === 1 && J(sent[0][1].execution_default) === J({ type: "twap", duration_min: 15 }));
  ctx.TR.exec = { edit: null, err: null, raw: null }; sent.length = 0;
  box = paint(rep({ type: "twap", duration_min: 15 }), "okx"); min = find(box, "tr-exec-min");
  min.value = "abc"; min.on.change(); await flush();
  ok("④ 時長格打 abc:不送、記下原字、講一行", sent.length === 0 && ctx.TR.exec.raw === "abc" && ctx.TR.exec.err === "tr.exec.badMin" && said.includes("tr.exec.badMin"));
  box = paint(rep({ type: "twap", duration_min: 15 }), "okx"); min = find(box, "tr-exec-min");
  { const errP = find(box, "tr-exec-err");
    ok("④ 重畫時時長格放回看不懂的原字;欄位錯誤:aria-invalid + aria-describedby 指向欄位下那一行紅字(.pfs-msg.err,不是 .plan-err)",
      min.value === "abc" && min.attrs["aria-invalid"] === "true" && min.attrs["aria-describedby"] === "tr-exec-err"
      && !!errP && errP.className === "pfs-msg err" && errP.textContent === "tr.exec.badMin" && !all(box).some((n) => n.className === "plan-err")); }
  min.value = "90"; min.on.change(); await flush();
  ok("④ 改成 90:送 TWAP 90 分、錯誤清掉", sent.length === 1 && J(sent[0][1].execution_default) === J({ type: "twap", duration_min: 90 }) && !ctx.TR.exec.err);
  ok("④ 報告還沒對上之前顯示送出的值;對上就放掉", (() => { box = paint(rep({ type: "twap", duration_min: 15 }), "okx"); const a = find(box, "tr-exec-min").value === "90";
    box = paint(rep({ type: "twap", duration_min: 90 }), "okx"); return a && ctx.TR.exec.edit === null; })());
  sent.length = 0; ctx.TR.exec = { edit: null, err: null, raw: null };
  box = paint(rep({ type: "market" }), "okx"); sel = find(box, "tr-exec-sel");
  sel.value = "chase"; sel.on.change(); sel.on.change();
  ok("④ 本機在途時再選一次:不送第二次", sent.length === 1 && !!ctx.TR.sending.execution);
  await flush();
  ok("④ 回來之後放開在途", !ctx.TR.sending.execution);
  sent.length = 0; tracked.length = 0; ctx.NEXT = { ok: false, error: "BUSY", kind: "rejected" };
  box = paint(rep({ type: "market" }), "okx"); sel = find(box, "tr-exec-sel");
  sel.value = "chase"; sel.on.change(); await flush();
  ok("④ 送出失敗:退回存的值、講原因、不記 exec_set", ctx.TR.exec.edit === null && ctx.TR.exec.err === "ERR:BUSY" && !tracked.length
    && find(paint(rep({ type: "market" }), "okx"), "tr-exec-sel").value === "market");
  { const b2 = paint(rep({ type: "market" }), "okx");
    ok("④ 送出失敗那一句是 .plan-err(整段操作失敗的長相),不是欄位紅字", all(b2).some((n) => n.className === "plan-err") && !find(b2, "tr-exec-err")); }
  ctx.NEXT = null;

  // ── ④b「自訂，跟 agent 說」(同網頁 chatAskCustomExec)──
  sent.length = 0; ctx.TR.exec = { edit: null, err: null, raw: null }; ctx.TR.env = "local";
  box = paint(rep({ type: "twap", duration_min: 45 }), "okx"); sel = find(box, "tr-exec-sel");
  sel.value = "custom-ask"; sel.on.change(); await flush();
  ok("④b 選入口:不送任何指令、選單彈回原值(TWAP)、聊天欄展開、空的輸入框放那一句、焦點與游標在句尾",
    sent.length === 0 && sel.value === "twap" && ctx.paneSt.chat.off === false && TA.value === "tr.exec.customPrefill" && TA.focused === 1 && J(TA.sel) === J([TA.value.length, TA.value.length]));
  TA.value = "我自己的草稿"; sel.value = "custom-ask"; sel.on.change();
  ok("④b 框裡已經有草稿:不覆蓋、只聚焦", TA.value === "我自己的草稿" && TA.focused === 2 && sent.length === 0);
  TA.value = "  "; ctx.TR.env = "cloud"; sel.value = "custom-ask"; sel.on.change();
  ok("④b 雲端視角:填本機聊天框的雲端版那一句(不送進雲端)", TA.value === "tr.exec.customPrefillCloud" && sent.length === 0);
  ctx.TR.env = "local";

  // ── ④c 樣式(設計稽核 A1／A2／P2)──
  { const css = read(path.join(R, "trade.css"));
    ok("0.1.26 複看:區段標籤的 tooltip 鈕行高 18,跟純文字標籤同高(下單方式在市價／TWAP 切換時選單不跳);只限 .pf-sec,總覽數字卡的標籤不動",
      /\.pf-sec \.tr-tipb \{ line-height: 18px; \}/.test(css) && !/^\.tr-tipb \{[^}]*line-height/m.test(css));
    ok("④c .f-input:disabled 灰階(ink-3 字、hairline 框、停用底色、not-allowed)、opacity 明寫 1 蓋掉 Chromium 內建 select:disabled 的 .7(0.1.26 稽核 M2)、chevron 一起退色",
      /\.f-input:disabled \{ color: var\(--ink-3\); border-color: var\(--border-hairline\); background: var\(--field-disabled-bg\); cursor: not-allowed; opacity: 1; \}/.test(css)
      && /\.f-selw:has\(\.f-input:disabled\)::after \{ border-color: var\(--border-hairline\); \}/.test(css) && !/\.f-input:disabled[^}]*opacity: (?!1;)/.test(css));
    ok("④c 分鐘格填錯紅框(聚焦也紅);下單方式選單長名出省略號",
      /\.pfs-min \.f-input\[aria-invalid="true"\], \.pfs-min \.f-input\[aria-invalid="true"\]:focus \{ border-color: var\(--color-redText\); \}/.test(css)
      && /\.pfs-ctl \.f-selw \.f-input \{[^}]*overflow: hidden; text-overflow: ellipsis; white-space: nowrap; \}/.test(css)); }

  // ── ⑤ 文案 ──
  const zh = S.slice(S.indexOf("\n  zh: {"));
  const en = S.slice(0, S.indexOf("\n  zh: {"));
  const KEYS = ["tr.exec", "tr.exec.market", "tr.exec.twap", "tr.exec.chase", "tr.exec.custom", "tr.exec.customAsk", "tr.exec.customPrefill", "tr.exec.customPrefillCloud", "tr.exec.minLabel", "tr.exec.minUnit", "tr.exec.badMin",
    "tr.exec.noteTwap", "tr.exec.noteChase", "tr.exec.chaseHl", "tr.exec.chaseCoinw", "tr.exec.tw", "tr.exec.unread"];
  ok("⑤ tr.exec.* 中英兩份都有,而且來源是 .po(strings.js 是產生的)", KEYS.every((k) => en.indexOf(`"${k}":`) >= 0 && zh.indexOf(`"${k}":`) >= 0)
    && ["en", "zh"].every((l) => { const po = read(path.join(SHELL, "i18n", l + ".po")); return KEYS.every((k) => po.indexOf(`msgid "${k}"\n`) >= 0) && !/onlyWebExec/.test(po); }));
  ok("⑤ tr.exec.tw 不點名券商:中文「台灣期貨一律以市價下單。」、英文一句;twSp 與旗標分支都不在了",
    /"tr\.exec\.tw": "台灣期貨一律以市價下單。"/.test(zh) && /"tr\.exec\.tw": "Taiwan futures orders always go out at market\."/.test(en)
    && !/twSp/.test(S + trade) && ["en", "zh"].every((l) => !/twSp/.test(read(path.join(SHELL, "i18n", l + ".po"))))
    && /if \(tw\.some && !tw\.every\) box\.appendChild\(trEl\("p", "pfs-msg tr-exec-note", t\("tr\.exec\.tw"\)\)\);/.test(trade));
  ok("⑤ tr.exec.chaseHl 照設計稿逐字", /"tr\.exec\.chaseHl": "Hyperliquid 會改用市價下單。"/.test(zh) && /"tr\.exec\.chaseHl": "Hyperliquid orders go out at market instead\."/.test(en));
  ok("⑤ tr.exec.all 退役:.po、strings.js、trade.js 都沒有", !/tr\.exec\.all\b/.test(S + trade) && ["en", "zh"].every((l) => !/msgid "tr\.exec\.all"/.test(read(path.join(SHELL, "i18n", l + ".po")))));
  ok("⑤ 入口那一句照網頁的字(workspace_pf_exec_custom_ask / _prefill)", /"tr\.exec\.customAsk": "自訂，跟 agent 說"/.test(zh) && /"tr\.exec\.customPrefill": "我想自訂下單方式："/.test(zh)
    && /"tr\.exec\.customAsk": "Custom — tell the agent"/.test(en) && /"tr\.exec\.customPrefill": "I want a custom execution style: "/.test(en));
  ok("⑤「每支策略的下單方式在網頁」那兩句不在了(tr.cloud.onlyWebExec 拿掉、pv.inc.web 改寫)",
    !/onlyWebExec/.test(S + trade) && !/每支策略的下單方式|per-strategy order handling/.test(S));
  // ── ⑥ 啟動框「補齊部位」說明跟著下單方式走(spec portfolio-help-icon §4;同網頁 pfCatchHow):讀值跟設定分頁同一條;模擬／真錢同一句(Real 後綴 key 已收掉) ──
  { const how = (eff, o) => { o = o || {}; ctx.VID = o.vid || "binance"; vm.runInContext("TR.exec.edit = " + J(o.edit == null ? null : o.edit), ctx);
      const r = o.rep || rep(eff); return vm.runInContext("(r) => trCatchHow(r)", ctx)(r); };
    const cases = [
      ["市價", how({ type: "market" }), "tr.opt.catchHow.market"],
      ["TWAP 30", how({ type: "twap", duration_min: 30 }), 'tr.opt.catchHow.twap{"min":"30"}'],
      ["限價追價", how({ type: "chase" }), "tr.opt.catchHow.chase"],
      ["自訂", how({ type: "custom", module: "my_exec" }), 'tr.opt.catchHow.custom{"module":"my_exec"}'],
      ["綁統一:一律市價", how({ type: "twap", duration_min: 30 }, { vid: "president" }), "tr.opt.catchHow.market"],
      ["綁群益:一律市價(送出中的也不算)", how({ type: "chase" }, { vid: "capital", edit: "twap:5" }), "tr.opt.catchHow.market"],
      ["Hyperliquid 限價追價:改用市價", how({ type: "chase" }, { vid: "hyperliquid" }), "tr.opt.catchHow.market"],
      ["Hyperliquid TWAP 照舊", how({ type: "twap", duration_min: 30 }, { vid: "hyperliquid" }), 'tr.opt.catchHow.twap{"min":"30"}'],
      ["送出中的值優先於報告", how({ type: "market" }, { edit: "twap:45" }), 'tr.opt.catchHow.twap{"min":"45"}'],
      ["舊 runtime(沒有 execution_effective)讀 config.execution_default", how(null, { rep: { config: { amounts: {}, execution_default: { type: "chase" } } } }), "tr.opt.catchHow.chase"],
      ["設定讀不到:當市價", how(null, { rep: { config: null } }), "tr.opt.catchHow.market"],
    ];
    vm.runInContext("TR.exec.edit = null", ctx);
    // 帳戶那一列開的框、還沒讀到帳(視圖裡沒有可用的交易所,trVenueId 是 null):照那個帳戶的交易所
    for (const [id, want] of [["capital__a2", "tr.opt.catchHow.market"], ["okx__a2", 'tr.opt.catchHow.twap{"min":"30"}']]) {
      ctx.VID = null; vm.runInContext("TR.exec.edit = null", ctx); cases.push([id + " 讀不到帳", vm.runInContext("(r) => trCatchHow(r, trVenueId())", ctx)(Object.assign(rep({ type: "twap", duration_min: 30 }), { __acct: id })), want]); }
    const bad = cases.filter((c) => c[1] !== c[2]).map((c) => c[0] + " 得 " + c[1]);
    ok("⑥ 補齊部位的「怎麼下」:四種、統一／群益一律市價、送出中優先、舊 runtime、讀不到設定", !bad.length, bad.join(";"));
    const ST = new Function(S + "\nreturn STRINGS;")(), fill = (s, v) => Object.keys(v).reduce((a, k) => a.split("{" + k + "}").join(v[k]), s);
    ok("⑥ 市價那句照 03-start-box A 版(兩語);TWAP 句子接得通;Real 後綴 key 已收掉",
      fill(ST.zh["tr.opt.catchDesc"], { how: ST.zh["tr.opt.catchHow.market"] }) === "現在用市價補到目前訊號，可能中途上車。"
      && fill(ST.en["tr.opt.catchDesc"], { how: ST.en["tr.opt.catchHow.market"] }) === "Catches up to the current signal now with market orders; you may join mid-trade."
      && fill(ST.en["tr.opt.catchDesc"], { how: ST.en["tr.opt.catchHow.chase"] }) === "Catches up to the current signal now with chase limit orders; you may join mid-trade."
      && !/tr\.opt\.(catchDesc|waitDesc|catchHow\.\w+)Real/.test(S + trade)
      && fill(ST.zh["tr.opt.catchDesc"], { how: fill(ST.zh["tr.opt.catchHow.twap"], { min: 30 }) }).startsWith("現在用 TWAP 30 分鐘分批補到目前訊號")
      // 頁首簡化(Wei 12-15 簡化稽核 #3):機制那句收進〔細節〕,選項底下只講「現在會怎樣」
      && /const catchDesc = mix \? [^\n]*\n\s*: t\("tr\.opt\.catchDesc", \{ how: trCatchHow\(r, whole \? other \|\| wv\[0\] : trVenueId\(\)\) \}\);\n\s*if \(canWait\) notes\.details\[notes\.details\.length - 1\]\.items\.unshift\(t\("tr\.opt\.named", \{ name: t\("tr\.opt\.catch"\), desc: catchDesc \}\),/.test(trade)); }
  console.log(red ? `\n${red} 紅` : "\nALL PASS");
  process.exit(red ? 1 : 0);
})();
