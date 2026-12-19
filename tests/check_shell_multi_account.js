// 電腦版多帳戶 F 批(spec desktop-multi-account-2026-12-17;稽核 desktop-ma-r2 R-P3-b、CTPro UX F11)的外殼純邏輯與接線:
//   trMulti / trAcctList / trAcctState / trAcctWholeLifts   多帳戶判斷、帳戶清單、狀態詞(跟網頁同一份的對照在 check_web_desktop_parity.js)
//   trAcctCanAddLocal   本機〔新增帳戶〕的三個條件(§5.1)
//   trHeldPartial / trHeldCodeKey   整機啟動部分成功「reconciler restarted; held: <id> <CODE>」
//   trRecRunning / trRecAll   daemon.reconcilers(每個帳戶一支)
//   trCtpMulti   CTPro 送單選單在選的那一刻就擋同券商第二個帳戶
//   accounts_runtime_missing   本機 P1 通知(main.js)與事件列
// 跑法:node tests/check_shell_multi_account.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "trade.js"), "utf8"), main = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
const a = src.indexOf("/* ── 純邏輯("), b = src.indexOf("/* ── 純邏輯到此");
if (a < 0 || b < 0) throw new Error("找不到純邏輯區塊的標記");
globalThis.t = (k, v) => k + (v ? JSON.stringify(v) : "");
eval(src.slice(a, b).replace(/^const /gm, "var "));
const cutF = (s, n) => { const i = s.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = s.indexOf("{", s.indexOf(")", i)); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("no " + n); };
let red = 0; const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify;

// ── trMulti(= 網頁 pfMultiRaw)──
ok("trMulti:trade_accounts 非空陣列、或設定有 allocations 才算;空陣列、沒有、壞的都不算",
  trMulti({ trade_accounts: [{ id: "binance" }] }) && trMulti({ config: { allocations: { a: { binance: 1 } } } }) && trMulti({ trade_accounts: [], config: { allocations: { a: {} } } })
  && !trMulti({ trade_accounts: [] }) && !trMulti({}) && !trMulti(null) && !trMulti({ config: { allocations: {} } }) && !trMulti({ trade_accounts: "x" }));
ok("七處「多帳戶就不做」都改叫 trMulti,沒有殘留只看 Array.isArray 的判斷",
  !/Array\.isArray\(r\.trade_accounts\)/.test(src.replace(cutF(src, "trMulti"), "").replace(cutF(src, "trAcctList"), ""))
  && ["trHeadSimple", "trReroute", "trBookReset", "trSetupZ", "trRefillGo", "trCfgCxDraft"].every((n) => /trMulti\(r\)/.test(cutF(src, n)))
  && /multi: trMulti\(r\),/.test(fs.readFileSync(path.join(R, "portfolio.js"), "utf8")));

// ── 清單與狀態 ──
const TA = [
  { id: "okx__a3", name: "  OKX\u0007 主力  ", bound: true, halt: {} },
  { id: "binance", name: "", bound: true, halt: {} },
  { id: "bybit__a2", name: "B".repeat(30), bound: true, halt: { halted: true, source: "account_added" } },
  { id: "BAD id", name: "x" },
];
const L = trAcctList({ trade_accounts: TA }, (v) => v.toUpperCase());
ok("trAcctList:原本那個帳戶第一、其餘照序號;壞 id 丟掉;名字清掉控制字元、摺空白、截 20 字;沒名字用交易所名",
  J(L.map((x) => x.id)) === J(["binance", "bybit__a2", "okx__a3"]) && L[0].name === "BINANCE" && L[2].name === "OKX 主力" && L[1].name === "B".repeat(20) && L[2].venue === "okx");
const D = trAcctList({ config: { allocations: { s1: { binance: 5, okx__a2: 3 }, s2: { "../x": 1 } } } });
ok("trAcctList:回報還沒帶清單時從 allocations 推(derived,狀態 unknown);單帳戶回 []",
  J(D.map((x) => [x.id, !!x.derived])) === J([["binance", true], ["okx__a2", true]]) && trAcctState({}, D[0]) === "unknown" && J(trAcctList({ venues: {} })) === "[]");
const st = (o) => trAcctState({}, Object.assign({ id: "okx__a2", venue: "okx", bound: true, halt: {} }, o));
ok("trAcctState:由上往下第一條(問帳本 > 剛新增 > 用戶暫停 > 自動暫停 > agent 暫停 > 金鑰沒綁 > 讀不到 30 分 > 讀帳失敗 > 運作中)",
  st({ account_guard: { book_hold: { venue: "okx" } }, halt: { halted: true, source: "reconciler" } }) === "confirm"
  && st({ halt: { halted: true, source: "account_added" } }) === "idle"
  && st({ halt: { halted: true, source: "web" } }) === "paused" && st({ halt: { halted: true, source: "reconciler", user_paused: true } }) === "paused"
  && st({ halt: { halted: true } }) === "paused"
  && st({ halt: { halted: true, source: "reconciler" } }) === "auto" && st({ halt: { halted: true, source: "desktop-agent" } }) === "agent"
  && st({ halt: { halted: true, source: "reconciler" }, unbind_after_close: { at: 1 } }) === "paused"
  && st({ bound: false }) === "fail" && st({ outage: { long: true }, account: { ok: false } }) === "unreach" && st({ account: { ok: false } }) === "fail" && st({}) === "run");
ok("trAcctState:永豐登入停了 = fail(排在剛新增之前)", trAcctState({ sinopac_connect: { login_stop: { reason: "KEY" } } }, { id: "sinopac", venue: "sinopac", halt: { halted: true, source: "account_added" } }) === "fail");
ok("狀態詞每一態都有 key、紅點只在 auto／agent／fail／unreach",
  ["run", "paused", "confirm", "auto", "agent", "idle", "fail", "unreach", "setup"].every((s) => typeof TR_ACCT_STATE_KEY[s] === "string")
  && J(["run", "paused", "confirm", "auto", "agent", "idle", "fail", "unreach", "setup"].filter(trAcctAlert)) === J(["auto", "agent", "fail", "unreach"]));

// 形狀照 runtime 量到的(tests/check_local_accounts_add.py H 段):被 hold 的那支 wanted false、running false,旁邊起來的那支 true／true
{ const R0 = (inf, bn) => ({ daemon: { reconcilers: { binance: bn || { wanted: true, running: true }, okx__a2: inf } } }), A2 = { id: "okx__a2", venue: "okx", bound: true, halt: {} };
  ok("trAcctStateHere(只有這台電腦):這支沒在跑、同台有別支在跑、trAcctState 判運作中 → down(沒有在下單、紅點);整台都沒在跑、沒有 reconcilers、沒有這格、別的狀態都照 trAcctState",
    trAcctStateHere(R0({ wanted: false, running: false }), A2) === "down" && trAcctStateHere(R0({ wanted: true, running: false }), A2) === "down"
    && trAcctStateHere(R0({ wanted: true, running: true }), A2) === "run"
    && trAcctStateHere(R0({ wanted: false, running: false }, { wanted: false, running: false }), A2) === "run" && trAcctStateHere({}, A2) === "run"
    && trAcctStateHere({ daemon: { reconcilers: { binance: { running: true } } } }, A2) === "run"
    && trAcctStateHere(R0({ wanted: false, running: false }), Object.assign({}, A2, { halt: { halted: true, source: "web" } })) === "paused"
    && trAcctAlert("down") && TR_ACCT_STATE_KEY_HERE.down === "tr.s.notTrading" && TR_ACCT_STATE_KEY_HERE.run === "macct.st.run" && !("down" in TR_ACCT_STATE_KEY)); }

// ── §5.1 本機〔新增帳戶〕三個條件 ──
const one = { venues: { binance: { credentials: true, pair: true, order: true, account: true } }, caps: { accounts: 1 } };
const five = { trade_accounts: ["binance", "okx__a2", "okx__a3", "bybit__a4", "gateio__a5"].map((id) => ({ id })), caps: { accounts: 1 } };
ok("trAcctCanAddLocal:api 名單 true＋caps.accounts ≥ 1＋帳戶數 < 5 才出;api 沒給、不是 true、caps 缺或 0、到 5 個都不出",
  trAcctCanAddLocal(one, true) && trAcctCanAddLocal(Object.assign({}, five, { trade_accounts: five.trade_accounts.slice(0, 4) }), true)
  && !trAcctCanAddLocal(one, undefined) && !trAcctCanAddLocal(one, "true") && !trAcctCanAddLocal(one, 1)
  && !trAcctCanAddLocal(Object.assign({}, one, { caps: null }), true) && !trAcctCanAddLocal(Object.assign({}, one, { caps: { accounts: 0 } }), true)
  && !trAcctCanAddLocal(Object.assign({}, one, { caps: ["first_signal_wait"] }), true) && !trAcctCanAddLocal(Object.assign({}, one, { caps: { accounts: "2" } }), true)
  && !trAcctCanAddLocal(five, true) && !trAcctCanAddLocal(null, true));

// ── R-P3-b 部分成功 ──
ok("trHeldPartial:認「reconciler restarted; held: <id> <CODE>」一到多個;id 帶 __aN;不是這一種、id 或 CODE 不合格回 null",
  J(trHeldPartial({ ok: true, result: "reconciler restarted; held: capital__a9 CONTRACT_NEEDS_UPDATE" })) === J([{ id: "capital__a9", code: "CONTRACT_NEEDS_UPDATE" }])
  && J(trHeldPartial({ ok: true, result: "reconciler restarted; held: okx__a2 START_FAILED; held: president CONTRACT_NEEDS_UPDATE" })) === J([{ id: "okx__a2", code: "START_FAILED" }, { id: "president", code: "CONTRACT_NEEDS_UPDATE" }])
  && trHeldPartial({ ok: true, result: "reconciler restarted" }) === null && trHeldPartial({ ok: false, result: "reconciler restarted; held: okx__a2 START_FAILED" }) === null
  && trHeldPartial({ ok: true, result: "reconciler restarted; held: okx__a2 another reconciler holds the lock" }) === null
  && trHeldPartial({ ok: true, result: "reconciler restarted; held: ../x START_FAILED" }) === null && trHeldPartial({ ok: true, result: "held: binance awaits book_account_confirm" }) === null
  && trHeldVenue({ ok: true, result: "reconciler restarted; held: okx__a2 START_FAILED" }) === null);
ok("trHeldCodeKey:換合約要更新一句(含 CONTRACT_SWITCH_UNSUPPORTED),其他一律另一句",
  trHeldCodeKey("CONTRACT_NEEDS_UPDATE") === "macct.heldUpdate" && trHeldCodeKey("CONTRACT_SWITCH_UNSUPPORTED") === "macct.heldUpdate" && trHeldCodeKey("START_FAILED") === "macct.heldOther" && trHeldCodeKey("X") === "macct.heldOther");
const saveStart = cutF(src, "trSaveStart");
ok("啟動流程:部分成功照成功收(不走 trHeldVenue 那條)、沒起來的帳戶寫進頁首原因那一段;補 restart_reconciler 看「每一支都在跑」",
  /const part = !fail && trHeldPartial\(res\);\n  if \(part\) \{ trAlert\(trHeldPartialText\(S\.st && S\.st\.report, part\), null, S\); S\.heldPart = true; \}/.test(saveStart)
  && /!trHeldVenue\(res\) && S\.pending === mine && !trRecAll\(S\.st\)\) res = await trSend\(S, "restart_reconciler", \{\}\);/.test(saveStart));
{ const f = new Function("t", "trHeldCodeKey", "trAcctName", "trVenueLabel", "LANG", cutF(src, "trHeldPartialText") + "; return trHeldPartialText;")(globalThis.t, trHeldCodeKey, trAcctName, (v) => v.toUpperCase(), "zh");
  const r = { trade_accounts: [{ id: "binance", name: "主帳" }, { id: "capital__a9", name: "期貨" }] };
  const x = f(r, [{ id: "capital__a9", code: "CONTRACT_NEEDS_UPDATE" }, { id: "okx__a2", code: "START_FAILED" }, { id: "bybit__a3", code: "START_FAILED" }, { id: "gateio__a4", code: "START_FAILED" }, { id: "bitget__a5", code: "START_FAILED" }]);
  ok("trHeldPartialText:名字用清單上的、沒有用交易所名;最多三句,其餘併成「還有 n 個」",
    x === 'macct.heldUpdate{"name":"期貨"}macct.heldOther{"name":"OKX"}macct.heldOther{"name":"BYBIT"}macct.heldMore{"n":2}', x); }

// ── daemon.reconcilers ──
const S = (d, alive = true) => ({ alive, report: { daemon: d, reconciler: { alive: true } } });
ok("trRecRunning:有 daemon.reconcilers 時是「任一支在跑」;trRecAll 是「每一支都在跑」;沒有 reconcilers 照舊看 daemon.reconciler",
  trRecRunning(S({ reconciler: { running: false }, reconcilers: { binance: { running: false }, okx__a2: { running: true } } }))
  && !trRecAll(S({ reconciler: { running: true }, reconcilers: { binance: { running: true }, okx__a2: { running: false } } }))
  && trRecAll(S({ reconcilers: { binance: { running: true }, okx__a2: { running: true } } }))
  && !trRecRunning(S({ reconciler: { running: true }, reconcilers: { binance: { running: false } } }))
  && trRecRunning(S({ reconciler: { running: true } })) && !trRecAll(S({ reconciler: { running: false } })) && trRecAll(S({ reconciler: { running: true } }))
  && !trRecRunning(S({ reconcilers: { binance: { running: true } } }, false)) && !trRecAll(S({ reconcilers: { binance: { running: true } } }, false))
  && trRecRunning(S({ reconciler: { running: true }, reconcilers: {} })));

{ const V = { binance: { credentials: true, pair: true, order: true, account: true } };
  const rep = (a2, legacyAlive) => ({ venues: V, halt: {}, reconciler: { alive: !!legacyAlive }, trade_accounts: [{ id: "binance" }, { id: "okx__a2" }],
    daemon: { reconciler: { running: !!legacyAlive }, reconcilers: { binance: { wanted: !!legacyAlive, running: !!legacyAlive }, okx__a2: { wanted: a2, running: a2 } } } });
  ok("頁首(trExecState／trRecAlive)多帳戶時看任一支:原本那個帳戶被 hold、加開帳戶在跑 = running(不講成停了);全部沒在跑 = dead;daemon 不在 = dead;單帳戶照舊看頂層",
    trExecState({ alive: true, report: rep(true, false) }) === "running" && trRecAlive(rep(true, false)) === true
    && trExecState({ alive: true, report: rep(false, false) }) === "dead" && trRecAlive(rep(false, false)) === false
    && trExecState({ alive: false, report: rep(true, false) }) === "dead"
    && trExecState({ alive: true, report: { venues: V, halt: {}, reconciler: { alive: true }, daemon: { reconciler: { running: false } } } }) === "dead"
    && trExecState({ alive: true, report: { venues: V, halt: {}, reconciler: { alive: true }, daemon: { reconciler: { running: true } } } }) === "running"); }

// ── F11 CTPro ──
ok("trCtpMulti:同券商兩個帳戶 = multi;多帳戶但沒帶清單 = unread;單帳戶、別家第二個帳戶 = null",
  trCtpMulti({ trade_accounts: [{ id: "capital" }, { id: "capital__a2" }] }, "capital") === "multi"
  && trCtpMulti({ trade_accounts: [{ id: "capital" }, { id: "binance__a2" }] }, "capital") === null
  && trCtpMulti({ config: { allocations: { s: { capital: 1 } } } }, "capital") === "unread" && trCtpMulti({ venues: {} }, "capital") === null);
const ctp = cutF(src, "trCtproSection");
ok("CTPro 送單選單:還沒設定時同券商兩個帳戶(或讀不到清單)「交給 CTPro…」停用、原因句掛 aria-describedby;已經設定好的不擋",
  /const ma = !on \? trCtpMulti\(r, id\) : null;/.test(ctp) && /sel\.querySelector\('option\[value="c"\]'\)\.disabled = true; sel\.setAttribute\("aria-describedby", "tr-ctp-ma"\);/.test(ctp)
  && /t\(ma === "multi" \? "ctp\.multiAcct" : "ctp\.multiAcctUnread", \{ venue: trVenueLabel\(id, true\) \}\)\); p\.id = "tr-ctp-ma";/.test(ctp));

// ── 設定 › 帳戶清單 ──
const set = cutF(src, "trPaintSet"), rows = cutF(src, "trAcctRows");
ok("設定 › 帳戶:多帳戶時在原本那一列下面畫帳戶清單(單帳戶 trAcctRows 回 null、畫面不變);重畫條件含清單",
  /const accts = trAcctRows\(r\); if \(accts\) box\.appendChild\(accts\);/.test(set) && /!!TR\.sending\.execution, trAcctRowsSig\(r\), trCtpAny\(\) && trCtpMulti\(r, id\),/.test(set)
  && /if \(!list\.length\) return null;/.test(rows) && /s = trAcctStateHere\(r, a\)/.test(rows) && /TR_ACCT_STATE_KEY_HERE\[s\]/.test(rows) && /nm\.title = a\.name/.test(rows) && !/innerHTML/.test(rows));

// 真的跑一次 trAcctRows 與 trCtproSection(假 DOM):名字只進 textContent、塞 <script> 與 30 個 W 都照字畫(截 20)、狀態點對、CTPro 選項真的停用
{ const node = (tag) => ({ tag, className: "", kids: [], text: "", title: "", id: "", dataset: {}, attrs: {}, disabled: false, value: "",
    appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); }, setAttribute(k, v) { this.attrs[k] = v; }, addEventListener() {},
    querySelector(q) { const m = /^option\[value="(\w+)"\]$/.exec(q); const walk = (n) => (n.tag === "option" && m && n.value === m[1] ? n : (n.kids || []).map(walk).find(Boolean) || null); return walk(this); },
    get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = String(v); this.kids = []; } });
  const flat = (n, out = []) => { if (n && n.tag) { out.push(n); n.kids.forEach((k) => flat(k, out)); } return out; };
  const document = { createElement: node };
  const ctx = { document, t: (k, v) => k + (v ? JSON.stringify(v) : ""), trVenueLabel: (v) => ({ okx: "OKX", binance: "Binance", capital: "群益" }[v] || v), LANG: "zh",
    trAcctList, trAcctStateHere, trAcctAlert, TR_ACCT_STATE_KEY_HERE, trMulti, trCtpMulti };
  const R = new Function(...Object.keys(ctx), cutF(src, "trEl") + cutF(src, "trAcctRows") + "; return trAcctRows;")(...Object.values(ctx));
  const rep = { trade_accounts: [{ id: "binance", name: "", bound: true, halt: {} }, { id: "okx__a2", name: "<script>x</script>", bound: true, halt: {} },
    { id: "okx__a3", name: "W".repeat(30), bound: true, halt: { halted: true, source: "reconciler" } }], daemon: { reconcilers: { binance: { wanted: true, running: true }, okx__a2: { wanted: false, running: false }, okx__a3: { wanted: false, running: false } } } };
  const ul = R(rep), lis = ul ? ul.kids : [];
  const nm = (li) => li.kids[0], stOf = (li) => li.kids.find((k) => /cn-st/.test(k.className));
  ok("trAcctRows 真的畫:三列照順序;名字是文字(<script> 原樣、30 個 W 截 20)、title 全名;名字就是交易所名時不重複寫交易所",
    lis.length === 3 && J(lis.map((li) => li.dataset.acct)) === J(["binance", "okx__a2", "okx__a3"]) && nm(lis[0]).textContent === "Binance" && lis[0].kids.length === 2
    && nm(lis[1]).textContent === "<script>x</script>" && nm(lis[1]).title === "<script>x</script>" && lis[1].kids[1].textContent === "OKX" && nm(lis[2]).textContent === "W".repeat(20)
    && flat(ul).every((n) => !("innerHTML" in n)), lis.map((li) => li.textContent));
  ok("trAcctRows 狀態:運作中綠點、對帳器沒在跑 → 沒有在下單＋紅記號、自動暫停 → 已自動暫停＋紅記號",
    /\bon\b/.test(stOf(lis[0]).className) && stOf(lis[0]).kids[0].tag === "i" && stOf(lis[0]).textContent === "macct.st.run"
    && stOf(lis[1]).kids[0].className === "fault-mark" && stOf(lis[1]).textContent === "tr.s.notTrading" && stOf(lis[2]).textContent === "macct.st.auto" && stOf(lis[2]).kids[0].className === "fault-mark");
  ok("trAcctRows:單帳戶回 null(畫面不變)", R({ venues: {} }) === null);
  const sec = (r, onRoute) => { const box = node("div");
    const c2 = Object.assign({}, ctx, { TR: { ctpNote: null }, trCtpShown: () => true, trCtpOn: () => onRoute, trCtpRoute: () => null, trCtpPaused: () => true, trSec: (x) => x, srSay() {}, trPaintSet() {}, trackFeature() {}, trRun() {}, trSend() {}, trCtpOpen() {}, trCtpBack() {}, trCtpWhyNot: () => null, window: { blave: {} } });
    new Function(...Object.keys(c2), cutF(src, "trEl") + cutF(src, "trCtproSection") + "; return trCtproSection;")(...Object.values(c2))(box, r, "capital"); return box; };
  const two = { trade_accounts: [{ id: "capital" }, { id: "capital__a2" }] }, b1 = sec(two, false), opt = b1.querySelector('option[value="c"]'), selN = flat(b1).find((n) => n.tag === "select"), note = flat(b1).find((n) => n.id === "tr-ctp-ma");
  const b2 = sec({ config: { allocations: { s: { capital: 1 } } } }, false), b3 = sec(two, true), b4 = sec({ venues: {} }, false);
  ok("CTPro 送單選單真的畫:同券商兩個帳戶 → 「交給 CTPro…」停用、aria-describedby 指原因句;讀不到清單換另一句;已經設定好、單帳戶都不擋",
    !!opt && opt.disabled === true && selN.attrs["aria-describedby"] === "tr-ctp-ma" && !!note && note.textContent === 'ctp.multiAcct{"venue":"群益"}'
    && flat(b2).find((n) => n.id === "tr-ctp-ma").textContent === 'ctp.multiAcctUnread{"venue":"群益"}'
    && b3.querySelector('option[value="c"]').disabled === false && !flat(b3).some((n) => n.id === "tr-ctp-ma")
    && b4.querySelector('option[value="c"]').disabled === false && !flat(b4).some((n) => n.id === "tr-ctp-ma")); }

// ── accounts_runtime_missing P1 ──
const p1a = main.indexOf("const P1_TYPES"), P1 = (0, eval)("(" + /const P1_TYPES = (\[[\s\S]*?\]);/.exec(main.slice(p1a))[1] + ")");
ok("accounts_runtime_missing 是本機 P1 型別;三種 reason 各一句(main.js 英文預設與畫面交過來的兩份都有),認不得的照 unset",
  P1.indexOf("accounts_runtime_missing") >= 0 && ["runtime", "unset", "venue"].every((x) => main.includes("ev_accounts_runtime_missing_" + x + "_n:") && src.includes("ev_accounts_runtime_missing_" + x + "_n: t(\"macct.amr." + x + "\")"))
  && /const amr = e\.type === "accounts_runtime_missing" \? \(e\.payload && P1_AMR_REASONS\.indexOf\(e\.payload\.reason\) >= 0 \? e\.payload\.reason : "unset"\) : null;/.test(main)
  && /: amr && tmLabels\["ev_accounts_runtime_missing_" \+ amr \+ "_n"\] \? tmLabels\["ev_accounts_runtime_missing_" \+ amr \+ "_n"\]\n/.test(main) && /const P1_AMR_REASONS = \["runtime", "unset", "venue"\];/.test(main));
ok("事件列不畫 accounts_runtime_missing(網頁 ovEventRow 也沒有;兩邊一起補,事件型別集合由 parity 釘著)", !/type === "accounts_runtime_missing"/.test(src));

// ── 字串兩語都有 ──
{ const S2 = new Function(fs.readFileSync(path.join(R, "strings.js"), "utf8") + "\nreturn STRINGS;")();
  const keys = ["macct.listLabel", "macct.st.run", "macct.st.auto", "macct.heldUpdate", "macct.heldOther", "macct.heldMore", "macct.amr.title", "macct.amr.runtime", "macct.amr.unset", "macct.amr.venue", "ctp.multiAcct", "ctp.multiAcctUnread"]
    .concat(Object.values(TR_ACCT_STATE_KEY));
  const miss = keys.filter((k) => !S2.zh[k] || !S2.en[k]);
  ok("新字 zh／en 都有(strings.js 由 .po 產生)", miss.length === 0, miss);
  ok("占位符兩語一致", ["macct.heldUpdate", "macct.heldOther", "macct.heldMore", "ctp.multiAcct", "ctp.multiAcctUnread"].every((k) => J((S2.zh[k].match(/\{\w+\}/g) || []).sort()) === J((S2.en[k].match(/\{\w+\}/g) || []).sort()))); }

console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
