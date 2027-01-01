// 電腦版多帳戶 F 批(spec desktop-multi-account-2026-12-17;稽核 desktop-ma-r2 R-P3-b)的外殼純邏輯與接線:
//   trMulti / trAcctList / trAcctState / trAcctWholeLifts   多帳戶判斷、帳戶清單、狀態詞(跟網頁同一份的對照在 check_web_desktop_parity.js)
//   trAcctCanAddLocal   本機〔新增帳戶〕的三個條件(§5.1)
//   trHeldPartial / trHeldCodeKey   整機啟動部分成功「reconciler restarted; held: <id> <CODE>」
//   trRecRunning / trRecAll   daemon.reconcilers(每個帳戶一支)
//   accounts_runtime_missing   本機 P1 通知(main.js)與事件列
// 跑法:node tests/check_shell_multi_account.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const src = fs.readFileSync(path.join(R, "trade.js"), "utf8"), main = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
const a = src.indexOf("/* ── 純邏輯("), b = src.indexOf("/* ── 純邏輯到此");
if (a < 0 || b < 0) throw new Error("找不到純邏輯區塊的標記");
globalThis.t = (k, v) => k + (v ? JSON.stringify(v) : "");
globalThis.SINOPAC_LOCAL_ON = globalThis.FUBON_LOCAL_ON = true;   // sinopac.js、fubon.js 的開關
globalThis.envCloudKind = (st) => (st && st.kind) || null;
eval(src.slice(a, b).replace(/^const /gm, "var "));
const cutF = (s, n) => { const i = s.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = s.indexOf("{", s.indexOf(")", i)); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("no " + n); };
let red = 0; const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify;
const PENDING = [];

// ── trMulti(= 網頁 pfMultiRaw)──
ok("trMulti:trade_accounts 非空陣列、或設定有 allocations 才算;空陣列、沒有、壞的都不算",
  trMulti({ trade_accounts: [{ id: "binance" }] }) && trMulti({ config: { allocations: { a: { binance: 1 } } } }) && trMulti({ trade_accounts: [], config: { allocations: { a: {} } } })
  && !trMulti({ trade_accounts: [] }) && !trMulti({}) && !trMulti(null) && !trMulti({ config: { allocations: {} } }) && !trMulti({ trade_accounts: "x" }));
ok("七處「多帳戶就不做」都改叫 trMulti,沒有殘留只看 Array.isArray 的判斷",
  !/Array\.isArray\(r\.trade_accounts\)/.test(src.replace(cutF(src, "trMulti"), "").replace(cutF(src, "trAcctList"), "").replace(cutF(src, "trHasAccount"), "").replace(cutF(src, "trAllAcctsPaused"), ""))
  && ["trStopVens", "trReroute", "trBookReset", "trSetupZ", "trRefillGo", "trCfgCxDraft"].every((n) => /trMulti\(r\)/.test(cutF(src, n)))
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
{ const pr = (w, more) => ({ president_connect: Object.assign({ worker: w }, more) }), ca = (w) => ({ capital_local_connect: { worker: w } }), hold = {}, on = (v, r, env) => { globalThis.TR = env ? { env } : undefined; const s = trAcctState(r, { id: v, venue: v, bound: true, halt: hold, account: { ok: true, equity: 1 } }); globalThis.TR = undefined; return s; };
  const bad = { status: "failed", ok_at: 1, error: "LOGIN_FAILED:PASSWORD" }, off = { status: "failed", ok_at: 1, error: "WORKER_FAILED" };
  ok("trAcctState:統一、群益在這台電腦的下單程式停了(登入停了、起不來)= fail,五分鐘內的舊快照還讀得到帳也一樣;在跑的、雲端視角不算",
    [bad, off].every((w) => on("president", pr(w), "local") === "fail" && on("capital", ca(w), "local") === "fail") && on("president", pr({ status: "ok", ok_at: 1, wanted: true }, { login_stop: { kind: "PASSWORD" } }), "local") === "fail"
    && on("president", pr({ status: "ok", ok_at: 1, wanted: true }), "local") === "run" && on("capital", ca({ status: "ok", ok_at: 1 }), "local") === "run" && on("capital", ca(bad), "cloud") === "run",
    [on("president", pr(bad), "local"), on("capital", ca(off), "local"), on("capital", ca(bad), "cloud")]);
  const sp = (probe, w, c) => ({ sinopac_local: { secrets: true }, sinopac_connect: Object.assign({ probe: { status: probe }, worker: Object.assign({ status: "idle", ok_at: 1 }, w), updated_at: Date.now() / 1000 }, c) });
  ok("trAcctState:永豐換金鑰後接不回來(停在登入、下單程式沒起來)= fail;還在接的不算、雲端視角不算", on("sinopac", sp("failed"), "local") === "fail" && on("sinopac", sp("ok", { status: "failed" }), "local") === "fail"
    && on("sinopac", sp("running", {}, { busy: "sinopac_local:resume" }), "local") !== "fail" && on("sinopac", sp("failed"), "cloud") !== "fail", [on("sinopac", sp("failed"), "local"), on("sinopac", sp("running", {}, { busy: "sinopac_local:resume" }), "local")]);
  { const both = Object.assign(sp("failed"), { fubon_connect: { worker: { status: "ok", ok_at: 1 } } });
    ok("trAcctState:永豐接不回來只影響永豐那一列,同台的富邦照自己的狀態", on("sinopac", both, "local") === "fail" && on("fubon", both, "local") === "run", [on("sinopac", both, "local"), on("fubon", both, "local")]); }
  hold.halted = true; hold.source = "web";
  ok("trAcctState:本來就暫停、換完停在登入失敗的:寫連接失敗(要處理的那一件);接回來的寫已暫停,不會變成運作中", on("president", pr(bad), "local") === "fail" && on("president", pr({ status: "ok", ok_at: 1, wanted: true }), "local") === "paused" && on("capital", ca({ status: "ok", ok_at: 1 }), "local") === "paused"); }
const WORDS = ["run", "noamt", "paused", "auto", "agent", "unreach", "fail", "setup", "connecting", "retry", "wait", "unknown", "may"];
ok("狀態詞每一個詞都有 key、讀不到也有自己的詞、認不得的寫「—」(每一態出什麼詞、點、鈕在 fixtures/macct_row_states.json,check_web_desktop_parity 兩邊一起跑)",
  J(Object.keys(TR_ACCT_WORD_KEY)) === J(WORDS) && trAcctWord("unknown") === "tm.stUnknown" && trAcctWord("may") === "tr.cloud.mayTrade" && trAcctWord("toString") === "—" && trAcctWord("noamt") === "macct.st.noamt");

{ const nowS = () => Date.now() / 1000, rec = (o) => Object.assign({ alive: false, heartbeat_at: nowS() - 30 }, o);
  ok("整台停著:主機重開停單、這台電腦沒有一支在跑也沒人要它跑 → 是;沒能確認停住、回報停了、還有一支在跑或等著起來、看不出來 → 都不是",
    trWholeStop({ reported_at: nowS() - 5, reconciler: rec({ stopped: { reason: "machine_restart", gated: true } }) }) === true
    && trWholeStop({ reported_at: nowS() - 5, reconciler: rec({ stopped: { reason: "machine_restart", gated: false } }) }) === false
    && trWholeStop({ reported_at: nowS() - 86400, reconciler: rec({ stopped: { reason: "machine_restart", gated: true } }) }) === false
    && trWholeStop({ reported_at: nowS() - 5, daemon: { reconcilers: { binance: { running: false, wanted: false } } } }) === true
    && trWholeStop({ reported_at: nowS() - 5, daemon: { reconcilers: { binance: { running: false, wanted: true } } } }) === false
    && trWholeStop({ reported_at: nowS() - 5, daemon: { reconcilers: { binance: { running: false, wanted: false }, okx__a2: { running: true, wanted: true } } } }) === false
    && trWholeStop({ reported_at: nowS() - 5, reconciler: rec({ alive: true }) }) === false && trWholeStop(null) === false);
  ok("主機收不收只啟動一個帳戶:只認 caps.start_one ≥ 1", trStartOne({ caps: { start_one: 1 } }) && !trStartOne({ caps: {} }) && !trStartOne({}) && !trStartOne(null) && !trStartOne({ caps: 1 }));
  const F2 = new Function("trAcctHeld", "trAcctLens", "trWholeStop", "trAcctDead", "trHaltStopsAll", cutF(src, "trAcctStopsOff") + "\nreturn trAcctStopsOff;"), off = (held, whole, dead) => F2(() => held, (r) => r, () => !!whole, () => !!dead, () => false);
  const P = { word: "paused" }, H = (fz) => ({ id: "okx__a2", halt: Object.assign({ halted: true }, fz === undefined ? {} : { freeze: fz }) });
  ok("「停損也不執行」只在帳上有 Blave 部位、又真的不會跑時寫:暫停還會管停損的、沒部位的、不是已暫停的都不寫;回報沒帶 freeze 當不會跑",
    off(true)({}, H(true), P) === true && off(true)({}, H(undefined), P) === true && off(true)({}, H(false), P) === false && off(true, true)({}, H(false), P) === true && off(true, false, true)({}, H(false), P) === true
    && off(false)({}, H(true), P) === false && off(true)({}, H(true), { word: "run" }) === false && off(true)({}, H(true), { word: "paused", still: true }) === false); }

// 形狀照 runtime 量到的(tests/check_local_accounts_add.py H 段):被 hold 的那支 wanted false、running false,旁邊起來的那支 true／true
{ const R0 = (inf, bn) => ({ daemon: { reconcilers: { binance: bn || { wanted: true, running: true }, okx__a2: inf } } }), A2 = { id: "okx__a2", venue: "okx", bound: true, halt: {} };
  ok("trAcctStateHere(只有這台電腦):這支沒在跑、同台有別支在跑、trAcctState 判運作中 → down(沒有在下單、紅點);整台都沒在跑也沒人要它跑 → 已暫停;沒有 reconcilers、沒有這格、別的狀態都照 trAcctState",
    trAcctStateHere(R0({ wanted: false, running: false }), A2) === "down" && trAcctStateHere(R0({ wanted: true, running: false }), A2) === "down"
    && trAcctStateHere(R0({ wanted: true, running: true }), A2) === "run"
    && trAcctStateHere(R0({ wanted: false, running: false }, { wanted: false, running: false }), A2) === "paused" && trAcctStateHere({}, A2) === "run"
    && trAcctStateHere({ daemon: { reconcilers: { binance: { running: true } } } }, A2) === "run"
    && trAcctStateHere(R0({ wanted: false, running: false }), Object.assign({}, A2, { halt: { halted: true, source: "web" } })) === "paused"
); }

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
  /const part = !fail && trHeldPartial\(res\);\n  if \(part\) \{ trSlotAlert\(S, acct, trHeldPartialText\(S\.st && S\.st\.report, part\), acct \? "running" : null\); if \(!acct\) S\.heldPart = true; \}/.test(saveStart)
  && /!trHeldVenue\(res\) && !trHeldAccts\(res\) && slot\(\) === mine && !\(o\.acct \? trRecRunningAcct\(S\.st, o\.acct\) : trRecAll\(S\.st\)\)\) res = await trSend\(S, "restart_reconciler", trRestartArgs\(S\.st, o\.acct\)\);/.test(saveStart));
{ const P = new Function("trExecState", "trAcctList", "trAcctStateHere", "trAcctRuns", cutF(src, "trPendState") + "; return trPendState;")(() => "running", trAcctList, trAcctStateHere, trAcctRuns);
  const RA = new Function(cutF(src, "trRestartArgs") + "; return trRestartArgs;")();
  const mk = (h2, run2, x) => ({ alive: true, report: { trade_accounts: [{ id: "binance", bound: true, halt: {} }, Object.assign({ id: "okx__a2", bound: true, halt: h2 }, x || {})], daemon: { restart_account: true, reconcilers: { binance: { running: true }, okx__a2: { running: run2 } } } } });
  ok("帳戶範圍的啟動等回報(trPendState):看那個帳戶,不看整機——整台在跑、這個帳戶還暫停著／對帳器沒起來就還沒收斂;整機範圍照 trExecState",
    P(mk({ halted: true, source: "web" }, true), { want: "running" }) === "running" && P(mk({ halted: true, source: "web" }, true), { acct: "okx__a2" }) === "paused"
    && P(mk({}, false), { acct: "okx__a2" }) === "down" && P(mk({}, true), { acct: "okx__a2" }) === "running" && P(mk({ halted: true, source: "reconciler" }, true), { acct: "okx__a2" }) === "auto"
    && P(mk({}, true), { acct: "okx__a9" }) === null
    // §0 H3:新增後還沒心跳的 starting／nobeat 也算起來了(稽核 ma-hotfix-web-shell 存活突變 2)
    && P(mk({}, true, { alive: false, heartbeat_at: null, starting: true }), { acct: "okx__a2" }) === "running"
    && P(mk({}, true, { alive: false, heartbeat_at: null, starting: false }), { acct: "okx__a2" }) === "running");
  ok("補起對帳器的參數(trRestartArgs):帳戶範圍而且 daemon 說收 {account} 才帶;舊 daemon、整機範圍都是 {}",
    J(RA(mk({}, false), "okx__a2")) === J({ account: "okx__a2" }) && J(RA(mk({}, false), null)) === "{}" && J(RA({ report: { daemon: {} } }, "okx__a2")) === "{}" && J(RA(null, "okx__a2")) === "{}"); }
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

// ── 設定 › 帳戶清單 ──
const set = cutF(src, "trPaintSet"), rows = cutF(src, "trAcctRows");
{ const css = fs.readFileSync(path.join(R, "trade.css"), "utf8"), rule = (sel) => { const m = new RegExp("(?:^|\\n)" + sel.replace(/[.*+?^${}()|[\]\\>]/g, "\\$&") + " \\{([^}]*)\\}").exec(css); return m ? m[1] : ""; };
  const narrow = (css.split("@container tr-set (max-width: 560px) {")[1] || "").split("\n}\n")[0];
  ok("清單列照網頁 .pfs-acct(設計稽核 M4):列最小高 56、上下 12、列間 hairline;名稱格平時透明框、hover／focus 才 --border-field、13px 600;窄欄(#tr-set ≤560)交易所與狀態併名稱下一行",
    /container: tr-set \/ inline-size/.test(rule("#tr-set")) && /grid-template-columns: subgrid/.test(rule(".macct-list > .macct-row")) && /grid-template-columns: 20px auto minmax\(0, 1fr\) minmax\(96px, max-content\) auto/.test(rule(".macct-list")) && /min-height: 56px/.test(rule(".macct-list > .macct-row"))
    && /padding: var\(--space-12\) 0/.test(rule(".macct-list > .macct-row")) && /border-top: 1px solid var\(--border-hairline\)/.test(rule(".macct-list > .macct-row + .macct-row"))
    && /border: 1px solid transparent/.test(rule(".macct-nm")) && /font-size: 13px; font-weight: 600/.test(rule(".macct-nm")) && /border-color: var\(--border-field\)/.test(rule(".macct-nm:focus"))
    && /\.macct-nm:hover:not\(:disabled\) \{ border-color: var\(--border-field\); \}/.test(css) && /display: contents/.test(rule(".macct-meta")) && /display: none/.test(rule(".macct-sep"))
    && /\.macct-meta \{ grid-row: 2; grid-column: 2 \/ -1; display: flex/.test(narrow) && /\.macct-sep \{ display: inline/.test(narrow) && /\.macct-row \.macct-acts \{ grid-row: 1; grid-column: 3/.test(narrow)
    && !/"f-input macct-nm"/.test(src));
  { const rules = narrow.split("\n").map((l) => l.trim()).filter((l) => /^\.macct-/.test(l)), top = css.split("\n");
    ok("英文清單一律兩行排法:窄欄那 11 條在容器查詢外各有一份 :root[lang=\"en\"](英文鈕寬,寬欄會把交易所名擠掉;設定分頁複看 §9.2)", rules.length === 11 && rules.every((l) => top.indexOf(':root[lang="en"] ' + l) > 0), rules.filter((l) => top.indexOf(':root[lang="en"] ' + l) < 0)); } }
ok("清單版型:原本那一列的原因句(Binance 重查紅／灰句、IP 晶片、讀帳失敗)掛到那個帳戶的清單列下(.macct-sub);平倉沒有完成那一行掛在解除的那個帳戶列下、重開帶同一個帳戶",
  /const sub = rowSub\(id\);/.test(set) && /if \(v\.reason === "IP_CHANGED" && v\.ip\) \{ const w = trEl\("div", "cx-re-ip"\); w\.appendChild\(cxIpChip\(v\.ip\)\); sub\.appendChild\(w\); \}/.test(set)
  && /calm = \(text\) => \{ const p = errLine\(text\); p\.classList\.add\("is-calm"\); sub\.appendChild\(p\); \}/.test(set) && !/box\.appendChild\(errLine/.test(set)
  && /const ubAcct = listed \? TR\.ub\.id : null;/.test(set) && /trUnbind\(a, ubAcct \|\| undefined\)\); p\.appendChild\(a\); rowSub\(ubAcct\)\.appendChild\(p\);/.test(set)
  && /if \(!listed\) return own; const li = acct \? \[\.\.\.box\.querySelectorAll\("\.macct-row"\)\]\.find\(\(x\) => x\.dataset\.acct === acct\) : null; if \(!li\) return g1;/.test(set));
ok("設定 › 帳戶:單帳戶是只有一列的清單、多帳戶畫清單(trSetList,兩個視角);重畫條件含清單",
  /else \{ const accts = trAcctRows\(r\); if \(accts\) g1\.appendChild\(accts\); \}/.test(set) && /!!TR\.sending\.execution, trAcctRowsSig\(r\), !ro && id === "president" && /.test(set)
  && /if \(!listed\) \{ const ul = trEl\("ul", "pfs-card macct-list"\);[^\n]*row\.appendChild\(own\); ul\.appendChild\(row\); g1\.appendChild\(ul\); \}/.test(set) && /if \(!listed\) \{ const hw = trHlRow\(r, id\); if \(hw\) \{ sub\.appendChild\(hw\); const fr = trHlFeeRow\(id\); if \(fr\) sub\.appendChild\(fr\); \} \}/.test(set) && /function trSetList\(r\) \{ return MACCT_SET_LAYOUT === "list" && trMulti\(r\); \}/.test(src) && /s = trAcctStateHere\(r, a\)/.test(rows) && /if \(s === "fail"\) \{/.test(rows) && /nm\.title = a\.name/.test(rows) && !/innerHTML/.test(rows));

// 真的跑一次 trAcctRows(假 DOM):名字只進 textContent、塞 <script> 與 30 個 W 都照字畫(截 20)、狀態點對
{ const node = (tag) => ({ tag, className: "", kids: [], text: "", title: "", id: "", dataset: {}, attrs: {}, disabled: false, value: "",
    appendChild(c) { this.kids.push(c); return c; }, append(...c) { c.forEach((x) => this.kids.push(x)); }, setAttribute(k, v) { this.attrs[k] = v; }, addEventListener() {},
    querySelector(q) { const m = /^option\[value="(\w+)"\]$/.exec(q); const walk = (n) => (n.tag === "option" && m && n.value === m[1] ? n : (n.kids || []).map(walk).find(Boolean) || null); return walk(this); },
    get textContent() { return this.text + this.kids.map((k) => (typeof k === "string" ? k : k.textContent)).join(""); }, set textContent(v) { this.text = String(v); this.kids = []; } });
  const flat = (n, out = []) => { if (n && n.tag) { out.push(n); n.kids.forEach((k) => flat(k, out)); } return out; };
  const document = { createElement: node, createDocumentFragment: () => node("#frag") };
  const ctx = { document, TR_ACCT_LOGO: ["binance", "okx"], t: (k, v) => k + (v ? JSON.stringify(v) : ""), trVenueLabel: (v) => ({ okx: "OKX", binance: "Binance", capital: "群益" }[v] || v), LANG: "zh",
    trAcctList, trAcctStateHere, trAcctExit, trAcctWord, TR_ACCT_ACT_KEY: (0, eval)("(" + /const TR_ACCT_ACT_KEY = (\{[^}]*\});/.exec(src)[1] + ")"), trMulti, trAcctLegacy, TR_ACCT_MAX, CX_LOCAL_REAL: ["binance", "okx"], cxVenueOpen: () => true, CAPITAL: "capital",
    TR: { env: "cloud", cx: {} }, TR_ACCT_API: { ok: true }, trVenueId: () => "binance", trAcctCanAdd: () => false, trAcctRename() {}, trAcctKeyOpen() {}, trAcctStart() {}, trAcctPause() {}, trAcctUnbind() {}, trUbOther: () => null, trUbGateAcct: () => false, trPoUnbinding: () => false, trAcctConfirm() {}, cxRetest() {}, cxModalOpen() {}, CX_VENUES: { binance: {}, okx: {} }, cxCloudBehind: () => false, trAcctCloudFull: () => false, trHlRow: () => null, HYPERLIQUID: "hyperliquid", trHlBtnKey: () => "cx.hl.renew", cxHlOpen() {}, trTwFutVenue: (v) => ["capital", "president", "sinopac", "fubon"].includes(v), trTwRekeyOk: () => false, trTwRekeyOpen() {}, trTwRekeyKey: new Function(/^const trTwRekeyKey = .*$/m.exec(src)[0] + " return trTwRekeyKey;")(), trReadVenue: () => "群益" };
  const mkR = (c) => new Function(...Object.keys(c), cutF(src, "trEl") + cutF(src, "trAcctCanRekey") + cutF(src, "trAcctVenShown") + cutF(src, "trAcctLogo") + cutF(src, "trAcctSay") + cutF(src, "trStopText") + cutF(src, "trStopUnx") + cutF(src, "trSureIs") + cutF(src, "trStartOpen") + /^const TR_STILL_UNX = .*;$/m.exec(src)[0] + "\n" + cutF(src, "trStopSay") + ["trDeaf", "trRepAt", "trHostSilent", "trStartCut"].map((n) => cutF(src, n)).join("\n") + "\n" + /^const TR_SILENT_MS = [^\n]*\n/m.exec(src)[0] + cutF(src, "trCmdOff") + cutF(src, "trCmdOffText") + cutF(src, "trRetestGate") + cutF(src, "trAcctRows") + "; return trAcctRows;")(...Object.values(c));
  const R = mkR(ctx);
  const rep = { trade_accounts: [{ id: "binance", name: "", bound: true, halt: {} }, { id: "okx__a2", name: "<script>x</script>", bound: true, halt: {} },
    { id: "okx__a3", name: "W".repeat(30), bound: true, halt: { halted: true, source: "reconciler" } }], daemon: { reconcilers: { binance: { wanted: true, running: true }, okx__a2: { wanted: false, running: false }, okx__a3: { wanted: false, running: false } } } };
  { const shown = (venue, name) => new Function("trVenueLabel", "trReadVenue", "trTwFutVenue", cutF(src, "trAcctVenShown") + "; return trAcctVenShown;")((v) => ({ capital: "群益期貨", okx: "OKX" }[v]), () => "群益", (v) => v === "capital")({ venue, name });
    ok("第二行的交易所名:名字是全名、短名(舊版存的「群益」)或帶序號都不重複;自己取的照寫", ["群益期貨", "群益", "群益 2", "群益期貨 3"].every((n) => shown("capital", n) === "") && shown("capital", "群益主力") === "群益期貨" && shown("okx", "OKX 2") === "" && shown("okx", "群益") === "OKX"); }
  const ids = (li) => flat(li).filter((n) => n.tag === "button").map((b) => b.id.replace(/-[a-z0-9_]+$/, "-"));
  const stOf = (li) => flat(li).find((k) => /cn-st/.test(k.className)), metaOf = (li) => flat(li).find((k) => k.className === "macct-meta");
  { const fr = R(rep), lis = fr.kids[0].kids;
    ok("trAcctRows 雲端視角(Wei 裁 1A):三列照順序;名字是輸入格、值原樣(<script>);交易所與狀態併成名字下一格(macct-meta);列上只有〔換金鑰〕〔解除〕(暫停／啟動在總覽的帳戶表,同本機);〔換金鑰〕走連接框的帳戶模式(M8,雲端帶 account)",
      lis.length === 3 && J(lis.map((li) => li.dataset.acct)) === J(["binance", "okx__a2", "okx__a3"]) && lis[1].kids[1].kids[0].value === "<script>x</script>" && metaOf(lis[0]).kids.length === 1 && metaOf(lis[0]).kids[0].textContent === ""
      && metaOf(lis[1]).kids[0].textContent === "OKX" && [0, 1, 2].every((i) => J(ids(lis[i])) === J(["macct-rk-", "macct-ub-"]))
      && flat(fr).every((n) => !("innerHTML" in n)), lis.map((li) => li.textContent));
    ok("trAcctRows 狀態只在連接失敗時寫(spec multi-account-manage §5):運作中、沒有在下單、自動暫停都不寫、也不留分隔點", lis.every((li) => !stOf(li)) && metaOf(lis[1]).textContent === "OKX", lis.map((li) => metaOf(li).textContent)); }
  { const fr = R(rep); ok("trAcctRows 清單底:App 註帶原本那個帳戶的名字", fr.kids.some((n) => /macct-note/.test(n.className) && n.textContent === 'macct.appNote{"legacy":"Binance"}macct.appNote2')); }
  ok("trAcctRows:單帳戶、不能新增 → null(畫面不變)", R({ venues: {} }) === null);
  { const head = (can, busy) => { const c = Object.assign({}, ctx, { TR: { acctBusy: busy || null }, trAcctCanAdd: () => can }); return new Function(...Object.keys(c), cutF(src, "trEl") + cutF(src, "trAcctHead") + "; return trAcctHead;")(...Object.values(c))({ venues: {} }); };
    const a = head(true), b = head(false), c = head(true, "x"), add = a.kids[1];
    ok("標題列:〔新增帳戶〕在「帳戶」右邊,單帳戶也有(程式稽核 P1-1:主線第 2 下就在這裡);不能新增就沒有、送指令中停用",
      a.className === "pfs-head" && a.kids[0].tag === "h6" && a.kids[0].textContent === "tr.account" && add.id === "macct-add" && add.textContent === "macct.add" && !add.disabled && b.kids.length === 1 && c.kids[1].disabled
      && /g1\.appendChild\(trAcctHead\(r\)\);/.test(set) && /const addErr = trAcctAddErr\(\); if \(addErr\) g1\.appendChild\(addErr\);/.test(set)); }
  { const c3 = Object.assign({}, ctx, { TR: { env: "local", cx: {}, acctErrs: { okx__a3: { text: "ERR" } } }, trAcctCanAdd: () => true });
    const fr = mkR(c3)(rep), L = fr.kids[0].kids, inp = L[1].kids[1].kids[0];
    ok("trAcctRows 這台電腦:名字輸入格(maxLength 20、aria-label 帶交易所);每列只有〔換金鑰〕〔解除〕(暫停／啟動在總覽的帳戶表);錯誤句只掛那一列;每列前面是交易所圖或一樣寬的空位",
      inp.tag === "input" && inp.maxLength === 20 && inp.attrs["aria-label"] === "macct.name · OKX"
      && [0, 1, 2].every((i) => J(ids(L[i])) === J(["macct-rk-", "macct-ub-"]))
      && L[2].kids.some((n) => /macct-err/.test(n.className) && n.textContent === "ERR" && n.attrs.role === "alert") && !L[0].kids.some((n) => /macct-err/.test(n.className)) && L[1].kids[0].className === "acct-logo");
    const busy = mkR(Object.assign({}, ctx, { TR: { env: "local", cx: {}, acctBusy: "okx__a2" }, trAcctCanAdd: () => false }))(rep);
    ok("trAcctRows:送指令中整組停用", flat(busy).filter((n) => n.tag === "button" || n.tag === "input").every((n) => n.disabled));
    const five = { trade_accounts: ["binance", "okx__a2", "okx__a3", "okx__a4", "okx__a5"].map((id) => ({ id, bound: true, halt: {} })) };
    ok("trAcctRows:到 5 個帳戶講上限(設計稽核 M13)", flat(mkR(Object.assign({}, ctx, { TR: { env: "local", cx: {} } }))(five)).some((n) => n.textContent === 'macct.rej.limit{"n":5}'));
    const rf = mkR(Object.assign({}, ctx, { TR: { env: "local", cx: {} } }))({ trade_accounts: [{ id: "binance", bound: true, halt: {}, account: { ok: false } }, { id: "okx__a2", bound: true, halt: {}, account_guard: { book_hold: { venue: "okx" } } }] });
    ok("trAcctRows 這台電腦:原本那個帳戶連接失敗給〔重新測試〕取代〔換金鑰〕(版型 list 搬過來);加開帳戶要確認帳本給〔確認帳戶〕(程式稽核 P2-5);列上沒有暫停／啟動(在總覽的帳戶表)",
      J(ids(rf.kids[0].kids[0])) === J(["macct-rt-", "macct-ub-"]) && J(ids(rf.kids[0].kids[1])) === J(["macct-rk-", "macct-cf-", "macct-ub-"]));
    const tw = mkR(Object.assign({}, ctx, { TR: { env: "local", cx: {} }, trVenueId: () => "capital" }))({ trade_accounts: [{ id: "capital", bound: true, halt: {}, account: { ok: false } }, { id: "okx__a2", bound: true, halt: {} }] });
    ok("trAcctRows:原本那個帳戶是券商、連接失敗給〔重新登入〕(走同一個開通框)", J(ids(tw.kids[0].kids[0])) === J(["macct-cont-", "macct-ub-"]));
    globalThis.TR = { env: "local" };   // trAcctExit 看是哪個視角
    // 券商列登入正常:〔換金鑰〕照 trTwRekeyOk(哪些狀態給由 check_shell_tw_restart.js 驗),開那一家自己的框、不走連接框的帳戶模式
    for (const v of ["sinopac", "president", "capital"]) { const log = [], on = (ok1, acct) => mkR(Object.assign({}, ctx, { TR: { env: "local", cx: {} }, trVenueId: () => "binance", trTwRekeyOk: () => ok1, trTwRekeyOpen: (b, x) => log.push(["tw", x]), trAcctKeyOpen: () => log.push(["acct"]),
        document: { createDocumentFragment: () => node("#frag"), createElement: (tag) => { const n = node(tag); n.addEventListener = (k, f) => { n["on" + k] = f; }; return n; } } }))({ trade_accounts: [{ id: "binance", bound: true, halt: {} }, { id: v, bound: true, halt: {}, account: acct }] }).kids[0].kids[1];
      const good = on(true), rk = flat(good).find((n) => /^macct-rk-/.test(n.id)); if (rk) rk.onclick();
      ok(`trAcctRows ${v}:登入正常有〔換金鑰〕、開它自己的框;條件不成立就沒有;連接失敗只有〔重新登入〕,不疊兩顆`, J(ids(good)) === J(["macct-rk-", "macct-ub-"]) && rk.textContent === (v === "sinopac" ? "cx.changeKey" : "tw.changePw") && J(log) === J([["tw", v]])
        && J(ids(on(false))) === J(["macct-ub-"]) && J(ids(on(true, { ok: false }))) === J(["macct-cont-", "macct-ub-"]), [ids(good), log]); } }
  { // 新增的期貨商帳戶(<券商>__a2):登入、下單程式看那一家的;出口跟原本那種一樣,雲端照舊
    const was = globalThis.TR, A = (v, more) => Object.assign({ id: v + "__a2", venue: v, bound: true, halt: {}, account: { ok: true, equity: 1 } }, more), at = Date.now() / 1000;
    const R1 = (v, c, x) => ({ venues: { coinw: {}, [v]: {} }, account: { read_at: at }, [v + "_connect"]: c, trade_accounts: [{ id: "coinw", bound: true, halt: {} }, A(v, x)] });
    const see = (v, c, x, env) => { globalThis.TR = { env: env || "local" }; const r = R1(v, c, x), a = A(v, x); return [trAcctStateHere(r, a), trAcctExit(r, a), trAcctNoLogin(r, a)]; };
    for (const v of ["fubon", "sinopac"]) {
      const ok1 = { worker: { status: "ok", ok_at: 1, at: 1 } }, stop = Object.assign({ login_stop: { reason: "KEY" } }, ok1), down = { worker: { status: "failed", error: "WORKER_FAILED", at, ok_at: 1, wanted: false } };
      ok(`新增的 ${v}:登入停了、下單程式起不來都寫連接失敗、給〔重新登入〕;登入正常的照舊`, J([see(v, stop).slice(0, 2), see(v, down).slice(0, 2), see(v, ok1).slice(0, 2)]) === J([["fail", "relogin"], ["fail", "relogin"], ["run", "rekey"]]), [see(v, stop), see(v, down), see(v, ok1)]);
      const old = (started) => { globalThis.TR = { env: "local" }; const r = R1(v, ok1, { account: { ok: false } }); r.venues = { coinw: {}, [v + "__a2"]: { credentials: true, pair: true, order: true, account: true } }; r.account.venues = { coinw: { ok: true }, [v + "__a2"]: { ok: false, ever_ok: true, error: { type: "SnapshotStale", message: "x" } } };
        r[v + "_local"] = { worker_running: true, worker_started_at: started }; const a = r.trade_accounts[1]; return [trAcctStateHere(r, a), trAcctExit(r, a), trFailedIds(r).length]; };
      ok(`…${v} 重開 Blave、下單程式剛起來還沒讀到帳:連接中、不給〔重新登入〕;過了寬限才是連接失敗`, J([old(at - 5), old(at - 400)]) === J([["connecting", "rekey", 0], ["fail", "relogin", 1]]), [old(at - 5), old(at - 400)]);
      ok(`…${v} 雲端視角不變`, see(v, stop, {}, "cloud")[1] === "rekey" && trTwAid(A(v)) === v + "__a2");
      globalThis.TR = { env: "local" }; const asked = [], opened = [], row = mkR(Object.assign({}, ctx, { TR: { env: "local", cx: {} }, trVenueId: () => "coinw", trAcctLens, trTwRekeyOk: (r, id) => { asked.push([r.__acct, id]); return true; }, trTwRekeyOpen: (b, x) => opened.push(x),
        document: { createDocumentFragment: () => node("#frag"), createElement: (tag) => { const n = node(tag); n.addEventListener = (k, f) => { n["on" + k] = f; }; return n; } } }))(R1(v, ok1)).kids[0].kids[1];
      flat(row).find((n) => /^macct-rk-/.test(n.id)).onclick();
      ok(`…${v} 登入正常的那一列有〔換金鑰〕,問的是這個帳戶、開的是它自己的框`, J(asked) === J([[v + "__a2", v]]) && J(opened) === J([v]), [asked, opened]);
    }
    globalThis.TR = was; }
  { const hr = mkR(Object.assign({}, ctx, { TR: { env: "local", cx: {} } }))({ halt: { halted: true }, trade_accounts: [{ id: "binance", bound: true, halt: {}, account: { ok: false } }, { id: "okx__a2", bound: true, halt: {} }] });
    const stx = (li) => flat(li).find((k) => /cn-st/.test(k.className));
    ok("trAcctRows 整機暫停(Wei 29026):沒有綠點;讀帳失敗的那個帳戶照寫連接失敗、照給〔重新測試〕(設計稽核必修 10),本來在跑的不寫",
      !!stx(hr.kids[0].kids[0]) && !stx(hr.kids[0].kids[1]) && J(ids(hr.kids[0].kids[0])) === J(["macct-rt-", "macct-ub-"])); }
  { const cf = mkR(ctx)({ trade_accounts: [{ id: "binance", bound: true, halt: {}, account: { ok: false } }, { id: "okx__a2", bound: true, halt: {}, account_guard: { book_hold: { venue: "okx" } } }] });
    const sp = mkR(Object.assign({}, ctx, { trVenueId: () => "sinopac" }))({ sinopac_connect: { login_stop: { reason: "KEY" } }, trade_accounts: [{ id: "sinopac", bound: true, halt: {} }, { id: "okx__a2", bound: true, halt: {} }] });
    const behind = mkR(Object.assign({}, ctx, { cxCloudBehind: (v) => v === "okx" }))(rep);
    ok("trAcctRows 雲端視角(版型 list,F 第八刀):原本那個帳戶連接失敗給〔重新測試〕(retest_accounts)、永豐登入停了給〔重新登入〕,取代〔換金鑰〕;確認帳本給〔確認帳戶〕;雲端主機的程式太舊開不了那一家就不給〔換金鑰〕",
      J(ids(cf.kids[0].kids[0])) === J(["macct-rt-", "macct-ub-"]) && J(ids(cf.kids[0].kids[1])) === J(["macct-rk-", "macct-cf-", "macct-ub-"])
      && J(ids(sp.kids[0].kids[0])) === J(["macct-cont-", "macct-ub-"]) && J(ids(behind.kids[0].kids[1])) === J(["macct-ub-"]) && J(ids(behind.kids[0].kids[0])) === J(["macct-rk-", "macct-ub-"])); }
  ok("頂列帳戶觸發器兩個視角都畫(多帳戶就出,不看 TR.env)", /const r = trReport\(\) \|\| \{\}, on = trMulti\(r\) && trAcctList\(r\)\.length > 0,/.test(cutF(src, "trPaintAcctTrig")));
}

// ── F 第二刀:策略組合一次一個帳戶(allocations)──
{ const cfg = { amounts: { trend: 500, grid: 0, tw: 3 }, allocations: { trend: { binance: 500, okx__a2: 200 }, grid: { okx__a2: 100 } } };
  ok("trAllocCol:那一欄照 allocations;沒那一格時原本那個帳戶照 amounts、加開帳戶 0",
    J(trAllocCol(cfg, "okx__a2", "binance")) === J({ trend: 200, grid: 100, tw: 0 }) && J(trAllocCol(cfg, "binance", "binance")) === J({ trend: 500, grid: 0, tw: 3 })
    && J(trAllocCol({ amounts: { a: 7 } }, "binance", "binance")) === J({ a: 7 }));
  const w = trAllocWith(cfg, "okx__a2", "binance", { trend: 300, newb: 50 });
  ok("trAllocWith:只換這一欄;沒列到的策略這一欄寫 0(留在組合);新策略帶進來;沒有 allocations 那一格的策略補上原本那個帳戶的份",
    J(w) === J({ trend: { binance: 500, okx__a2: 300 }, grid: { okx__a2: 0 }, tw: { binance: 3, okx__a2: 0 }, newb: { okx__a2: 50 } }), w);
  ok("trAllocMulti:兩個以上帳戶有金額才算", trAllocMulti(w) && !trAllocMulti({ a: { binance: 5, okx__a2: 0 } }) && !trAllocMulti({}));
  const sv = cutF(src, "trCfOpen");
  ok("存檔:多帳戶(這台電腦與雲端視角)送 {allocations}(那一欄換進去),有待換合約先擋、自動儲存不送;雲端走 trSend、沿用鍵是帳戶＋整份 allocations;存完兩個以上帳戶有金額送 macct_alloc l／c;單帳戶照舊",
    /const poA = S\.view === "po" && typeof trPoAcct === "function" \? trWith\(S, \(\) => trPoAcct\(trReport\(\)\)\) : null;/.test(sv) && /if \(poA && ctPending\) \{ S\.save = "failed"; S\.saveErr = t\("macct\.ctNo"\);/.test(sv)
    && /if \(poA && opt\.auto\) \{ S\.save = null;[^\n]*opt\.onBusy\(\); return; \}/.test(sv)
    && sv.indexOf("if (poA && ctPending)") < sv.indexOf("trAllocSend(S, poA,") && sv.indexOf("if (poA && opt.auto)") < sv.indexOf("for (const step of steps)")
    && /const key = poA \? trAllocKey\(poA, sentAl\) : trAmountsKey\(step\.amounts\)/.test(sv) && sv.indexOf("if (poA) sentAl = ") < sv.indexOf("const key = poA ?")
    && /if \(poA\) res = cloud \? await trSend\(S, "amounts", \{ allocations: sentAl \}, null, undefined, owner\) : await S\.api\.tradeSend\("amounts", \{ allocations: sentAl \}\);\n\s+else res = cloud \? await trSend\(S, "amounts", step, null, undefined, owner\) : await S\.api\.tradeSend\("amounts", Object\.assign\(\{\}, step, more\)\);/.test(sv)
    && /if \(poA && res && res\.ok && trAllocMulti\(sentAl\)\) trackEvent\("macct_alloc", \{ env: cloud \? "c" : "l" \}\);/.test(sv)
    && /S\.sent = poA \? trAllocCol\(\{ allocations: sentAl \}, poA, null\) : sending; S\.sentAcct = poA \|\| null;/.test(sv));
  const T = { env: "local", poAcct: "okx__a2", view: "po" }, r = { trade_accounts: [{ id: "binance" }, { id: "okx__a2" }], config: cfg };
  const f = new Function("TR", "trReport", "trMulti", "trAcctList", "trAllocCol", "trAcctLegacy", cutF(src, "trPoUnread") + cutF(src, "trPoCol") + cutF(src, "trStored") + cutF(src, "trPoAcct") + "; return { trStored, trPoAcct };")(T, () => r, trMulti, trAcctList, trAllocCol, trAcctLegacy);
  const one = f.trStored(); T.view = "tr"; const whole = f.trStored(); T.view = "po"; T.poAcct = "gone"; const back = f.trPoAcct(r); T.poAcct = T.poNew = "okx__a9"; const fresh = f.trPoAcct(r), freshCol = f.trStored();
  T.poAcct = "okx__a2"; T.env = "cloud"; const cl = f.trStored(), clA = f.trPoAcct(r), clOne = f.trPoAcct({ venues: { binance: {} }, config: { amounts: { a: 1 } } });
  ok("trStored／trPoAcct:只有策略組合頁看選的那個帳戶的那一欄,別頁照舊整機(程式稽核 P2-1);選的不在清單退回原本那個帳戶,剛新增、回報還沒帶到的那個照舊選著、那一欄全 0(P2-2);雲端視角同一套(F 第八刀:雲端存 allocations 接好),單帳戶 null",
    J(one) === J({ trend: 200, grid: 100, tw: 0 }) && J(whole) === J(cfg.amounts) && back === "binance" && fresh === "okx__a9" && J(freshCol) === J({ trend: 0, grid: 0, tw: 0 })
    && J(cl) === J({ trend: 200, grid: 100, tw: 0 }) && clA === "okx__a2" && clOne === null); }

// ── 這個帳戶跑不了、在這裡金額又是 0 的策略不算在它的表裡(spec multi-acct-scope-next §11)──
(() => {
  const was = globalThis.TR, BTC = { name: "btc", symbol: "BTCUSDT", hasBacktest: true }, TXF = { name: "txf", symbol: "TXF", hasBacktest: true, srcMarket: "tw_index_futures", twdAll: true };
  const PAPER = "paper", CX_VENUES = { coinw: {}, okx: {} }, trReport = () => TR.st.report, trPaperTwOk = () => false, trTwBroker = (v) => trTwFutVenue(v);
  eval(["trVenueKind", "trIsTwdStrat", "trTwdVenueLock", "trPoCol", "trPoHolds", "trPoAcct", "trPoUnread", "trPoAcctHere", "trStored"].map((n) => cutF(src, n)).join("\n") + "\nvar TR_TW_MARKETS = " + /const TR_TW_MARKETS = ([^;]*);/.exec(src)[1] + ";");
  const A = (id, more) => Object.assign({ id, bound: true, halt: {}, heartbeat_at: 1, order_unconfirmed: [], deferred_close: [], account: { ok: true, positions: {} }, last_reconcile: { ts: 1, ledger: {} } }, more);
  const NEW = { halt: { halted: true, source: "account_added" }, last_reconcile: null };
  const cfg = { amounts: { btc: 1000, txf: 0 }, allocations: { btc: { coinw: 1000 }, txf: { fubon__a2: 1 } } };
  const see = (acct, o = {}) => { const report = Object.assign({ venues: { coinw: {}, fubon: {} }, config: o.cfg || cfg, trade_accounts: o.rows || [A("coinw", o.coinw), A("fubon__a2", o.fubon)], states: o.states || {} }, o.rep);
    globalThis.TR = { env: o.env || "local", view: o.view || "po", poAcct: acct, poNew: o.poNew || null, list: o.list || [BTC, TXF], st: { report } }; return trStored(); };
  const ks = (x) => Object.keys(x).join(), F = "fubon__a2";
  ok("加了富邦:富邦的表不列 BTC、CoinW 的表不列台指期,兩個視角同一套;自動下單頁照舊整機", J([see(F, { fubon: NEW }), see("coinw"), see(F, { env: "cloud" })]) === J([{ txf: 1 }, { btc: 1000 }, { txf: 1 }]) && J(see(F, { view: "tr" })) === J(cfg.amounts), [see(F, { fubon: NEW }), see("coinw")]);
  { const col = see(F, { fubon: NEW, cfg: { amounts: { btc: 1000 } } }), rows = trPickRows(TR.list, Object.keys(col), true, false, true, {}, null).map((x) => [x.name, x.checked, x.locked, x.note]);
    ok("…〔選擇策略〕:BTC 沒勾、鎖住、只講只能下台指期;台指期沒勾、可以勾(不替用戶勾)", J(rows) === J([["btc", false, true, "txf"], ["txf", false, false, null]]), rows); }
  ok("存檔:富邦存 1 口,CoinW 的 1,000 不變;CoinW 改金額,富邦的 1 口不變",
    J(trAllocWith({ amounts: { btc: 1000 } }, F, "coinw", Object.assign(see(F, { fubon: NEW, cfg: { amounts: { btc: 1000 } } }), { txf: 1 }))) === J({ btc: { coinw: 1000, [F]: 0 }, txf: { [F]: 1 } })
    && J(trAllocWith(cfg, "coinw", "coinw", Object.assign({}, see("coinw"), { btc: 500 }))) === J({ btc: { coinw: 500 }, txf: { [F]: 1, coinw: 0 } }));
  // 換過標的的那一支:現在寫 BTC,帳上還是它當初開的台指期
  const moved = { list: [BTC], states: { btc: { symbol: "TXF" } } }, kept = (fubon, more) => ks(see(F, Object.assign({ cfg: { amounts: { btc: 1000 } } }, moved, more, { fubon }))) === "btc";
  ok("在這個帳戶還有金額、部位、沒結果的單、延後平倉的照列", ks(see(F, { cfg: { amounts: { btc: 1000 }, allocations: { btc: { coinw: 1000, [F]: 2 } } } })) === "btc"
    && kept({ last_reconcile: { ts: 1, ledger: { MXF: { size: 1, side: "long" } } } }) && kept({ account: { ok: true, positions: { TXF: { size: 1, side: "short" } } } })
    && kept({ order_unconfirmed: [{ key: "TXF", venue_symbol: "TXFA7" }] }) && kept({ deferred_close: ["TXF"] }) && kept({}, { rep: { order_errors: [{ kind: "order_unconfirmed", symbol: "TXF", account: F, exchange: "fubon", park_id: "p1", ts: 5 }] } })
    && !kept({}));
  ok("帳本讀不到(啟動過的)、沒結果的單讀不到、回報沒有這個帳戶:照列;剛新增的不算讀不到",
    kept({ last_reconcile: null }) && kept({ last_reconcile: { ts: 1 } }) && kept({ order_unconfirmed: null }) && ks(see(F, { rows: [A("coinw")], poNew: F, cfg: { amounts: { btc: 1000 } } })) === ""
    && !kept(NEW) && !kept({ heartbeat_at: null, last_reconcile: null }) && J([(see("coinw"), TR.st.report.trade_accounts = [], trPoHolds(TR.st.report, F)("btc"))]) === "[true]");
  ok("標的看不出來、清單裡沒有的照列;投資組合富邦不列、CoinW 列;加密對加密一支都不少",
    ks(see(F, { list: [{ name: "btc", symbol: null }, TXF] })) === "btc,txf" && ks(see(F, { list: [] })) === "btc,txf"
    && ks(see(F, { list: [Object.assign({}, BTC, { symbol: null, portfolio: true }), TXF] })) === "txf" && ks(see("coinw", { list: [Object.assign({}, BTC, { symbol: null, portfolio: true }), TXF] })) === "btc"
    && ks(see("okx__a2", { rows: [A("coinw"), A("okx__a2")], cfg: { amounts: { btc: 1000, eth: 5 } }, list: [BTC, { name: "eth", symbol: "ETHUSDT" }] })) === "btc,eth");
  { const B = new Function("TR", "trPoAcctHere", "trSentHere", "trStored", "trAllocPin", "trReport", "trPoCol", cutF(src, "trBase") + "; return trBase();"), cut = (r0, a, m) => Object.fromEntries(Object.entries(m).filter(([k]) => k !== "btc"));
    const run = (env, sent, pin, acct, view = "po") => B({ env, sent, view }, () => acct, () => !!sent, () => ({ txf: 0 }), () => pin, () => ({}), cut);
    ok("剛存完、回報還沒跟上的那一份也照同一條,不會存完又冒出來;單帳戶、別頁原樣", J([run("cloud", { btc: 0, txf: 1 }, null, F), run("local", null, { btc: 0, txf: 1 }, F), run("cloud", { btc: 0, txf: 1 }, null, null), run("local", null, null, F)]) === J([{ txf: 1 }, { txf: 1 }, { btc: 0, txf: 1 }, { txf: 0 }])); }
  { const C = { env: "cloud", view: "po", poAcct: F, sent: { btc: 0, txf: 1 }, sentAcct: F, sentAt: 1, sentBefore: [{ btc: 0 }], save: "sent", picked: new Set(["txf"]), reqIds: {}, sig: {}, ct: {}, list: [BTC, TXF], st: { report: { config: cfg, trade_accounts: [A("coinw"), A(F, NEW)] } } }; globalThis.TR = C;
    new Function("trAllocCol", "trAcctLegacy", "trSentSettled", "trPickDirty", "trPickKeep", "trWith", "trPoCol", "C", "const TR_CONFIRM_CLOUD_MS = 1, envCloudKind = () => 'running', trCtReported = () => null, srSay = () => {}, t = (k) => k, envJustUndo = () => {}, ENV = { sig: {} };" + cutF(src, "trSentRepOf") + cutF(src, "trSentCheck") + "trSentCheck(C, 2);")(trAllocCol, trAcctLegacy, trSentSettled, trPickDirty, trPickKeep, (S, f) => f(), trPoCol, C);
    ok("雲端視角存完對上了:勾選草稿放掉(沒列的那支不算移出),不會一直算沒存", C.sent === null && C.picked === null && C.save === null, [C.sent, C.picked && [...C.picked]]); }
  globalThis.TR = was;
})();

// ── F 第八刀:雲端存 allocations 的沿用鍵與收斂(比那個帳戶那一欄)──
{ const al = { trend: { binance: 500, okx__a2: 300 }, grid: { okx__a2: 0 } };
  ok("trAllocKey:帳戶＋整份 allocations;順序不同同一把,別的帳戶那一欄變了、存的帳戶不同都是新的一把",
    trAllocKey("okx__a2", al) === trAllocKey("okx__a2", { grid: { okx__a2: 0 }, trend: { okx__a2: 300, binance: 500 } })
    && trAllocKey("okx__a2", al) !== trAllocKey("okx__a2", { trend: { binance: 600, okx__a2: 300 }, grid: { okx__a2: 0 } })
    && trAllocKey("okx__a2", al) !== trAllocKey("binance", al));
  const cfg0 = { amounts: { trend: 700, grid: 100 }, allocations: { trend: { binance: 500, okx__a2: 200 }, grid: { okx__a2: 100 } } };
  const sentAl = trAllocWith(cfg0, "okx__a2", "binance", { trend: 300 }), sentCol = trAllocCol({ allocations: sentAl }, "okx__a2", null);
  const TA2 = [{ id: "binance" }, { id: "okx__a2" }], rep0 = { trade_accounts: TA2, config: cfg0 }, rep1 = { trade_accounts: TA2, config: { amounts: { trend: 500, grid: 0 }, allocations: sentAl } };   // = runtime _allocations_save:amounts 是原本那個帳戶的份,每一格(含全 0 的策略)照留
  const F = new Function("trAllocCol", "trAcctLegacy", "TR_CONFIRM_CLOUD_MS", "trCtReported", "trSentSettled", "srSay", "t", "trPickDirty", "trPickKeep", "envCloudKind", "envJustUndo", "ENV", "trWith", "trPoCol",
    cutF(src, "trSentRepOf") + cutF(src, "trSentBeforeOf") + cutF(src, "trSentCheck") + "; return { trSentRepOf, trSentBeforeOf, trSentCheck };")(
    trAllocCol, trAcctLegacy, 60000, () => null, trSentSettled, () => {}, globalThis.t, () => false, () => null, () => "running", () => {}, { sig: {} }, (S, f) => f(), (r, a, m) => m);
  ok("trSentBeforeOf／trSentRepOf:帶帳戶取那個帳戶那一欄,不帶照整機 amounts",
    J(F.trSentBeforeOf({ st: { report: rep0 } }, "okx__a2")) === J({ trend: 200, grid: 100 }) && J(F.trSentBeforeOf({ st: { report: rep0 } }, null)) === J(cfg0.amounts)
    && J(F.trSentRepOf(rep1, "okx__a2")) === J({ trend: 300, grid: 0 }) && J(F.trSentRepOf(rep1, null)) === J(rep1.config.amounts));
  const bag = (rep, at) => ({ st: { report: rep }, sent: sentCol, sentAcct: "okx__a2", sentAt: at, sentBefore: [F.trSentBeforeOf({ st: { report: rep0 } }, "okx__a2")], save: "sent", reqIds: {}, sig: {}, ct: { sent: null }, list: [] });
  const w = bag(rep0, 1000); F.trSentCheck(w, 2000);
  const s1 = bag(rep1, 1000); F.trSentCheck(s1, 2000);
  const to = bag(rep0, 1000); F.trSentCheck(to, 40000); const toAcct = to.notAppliedAcct, toKept = !!to.notApplied; to.st = { report: rep1 }; F.trSentCheck(to, 41000);
  ok("雲端存完等回報(trSentCheck,多帳戶):送出的那一欄含 trAllocWith 補的 0 格;報告還是存之前那一欄 = 等;那一欄對上 = 收(整機 amounts 加總是 800 也照收);30 秒沒對上記「主機還沒套用」連同帳戶,之後那一欄對上才收掉",
    J(sentCol) === J({ trend: 300, grid: 0 }) && w.sent === sentCol && w.save === "sent" && s1.sent === null && s1.sentAcct === null && s1.save === null
    && toKept && toAcct === "okx__a2" && to.notApplied === null && to.notAppliedAcct === null, [w.sent, s1.sent, toKept, toAcct, to.notApplied]);
  const T3 = { env: "cloud", view: "po", sent: sentCol, sentAcct: "okx__a2", notApplied: sentCol, notAppliedAcct: "okx__a2" }; let cur = "okx__a2"; const REP3 = { v: {} };
  const H = new Function("TR", "trPoAcct", "trReport", "trStored", "function trAllocPin() { return null; } function trPoCol(r, a, m) { return m; }" + cutF(src, "trPoAcctHere") + cutF(src, "trColHere") + cutF(src, "trAcctColHere") + cutF(src, "trSentHere") + cutF(src, "trNotAppliedHere") + cutF(src, "trBase") + "; return { trSentHere, trNotAppliedHere, trBase };")(T3, () => cur, () => REP3.v, () => "STORED");
  const three = () => [H.trSentHere(), H.trNotAppliedHere(), H.trBase()];
  const here = three(); cur = "binance"; const away = three(); cur = "okx__a2"; T3.view = "tr"; const tr = three(); T3.view = "po"; REP3.v = { __acct: "okx__a2" }; const lens = three(); REP3.v = {};
  T3.sentAcct = null; T3.notAppliedAcct = null; cur = null; const single = three(); cur = "okx__a2"; const wholeInPo = three();
  ok("等回報那一份只管存的那個帳戶(trSentHere／trNotAppliedHere／trBase):策略組合頁看那個帳戶時當底、畫灰、講主機還沒套用;換到別的帳戶、自動下單頁、帳戶視圖(trStored 是整機或別的口徑)都不拿那一欄;單帳戶照舊;多帳戶在策略組合頁不拿整機那份當一欄",
    J(here) === J([true, true, sentCol]) && J(away) === J([false, false, "STORED"]) && J(tr) === J([false, false, "STORED"]) && J(lens) === J([false, false, "STORED"])
    && J(single) === J([true, true, sentCol]) && J(wholeInPo) === J([false, false, "STORED"]), [here, away, tr, lens, single, wholeInPo]);
  const B0 = { sent: sentCol, sentAcct: "okx__a2", sentAt: 1000 };
  ok("trAllocBusy(= 網頁 pfAllocLanded):別的帳戶那一欄還在等回報 → 擋(回它的 id);同一個帳戶不擋;「主機還沒套用」6 分鐘內擋、過了放;沒有在等不擋",
    trAllocBusy(B0, "binance", 2000) === "okx__a2" && trAllocBusy(B0, "okx__a2", 2000) === null
    && trAllocBusy({ notApplied: sentCol, notAppliedAcct: "okx__a2", sentAt: 1000 }, "binance", 1000 + 5 * 60000) === "okx__a2" && trAllocBusy({ notApplied: sentCol, notAppliedAcct: "okx__a2", sentAt: 1000 }, "binance", 1000 + 7 * 60000) === null
    && trAllocBusy({}, "binance", 1) === null);
  ok("…存檔接 trAllocBusy(兩邊都擋;擋下講 macct.allocPending 帶卡住那個帳戶的名字)", /const allocBusy = acct && !opt\.auto \? trAllocBusy\(S, acct, Date\.now\(\)\) : null;\n\s*if \(allocBusy\) \{ if \(S\.save !== "saving"\) S\.save = "failed"; S\.saveErrAcct = acct; S\.saveErr = t\("macct\.allocPending",/.test(cutF(src, "trCfOpen")));
  const pc = cutF(src, "trAmountTable"), oc = cutF(src, "trCloudOwnerCheck");
  ok("…儲存列與表格接的是 trSentHere／trNotAppliedHere;換人時連帳戶一起清",
    /sentOn = cloud && trSentHere\(\);/.test(pc) && /if \(cloud && trNotAppliedHere\(\) && !dirty/.test(pc) && /C\.sentAcct = null;/.test(oc) && /C\.notAppliedAcct = null;/.test(oc)); }

// ── 帳戶類拒收與縮碼 ──
ok("trAcctRefuse:認機器原句裡的碼與點名的帳戶;本機金鑰閘的三個碼也認;認不得 null",
  J(trAcctRefuse("ValueError: SAME_ACCOUNT: okx__a2 already")) === J({ code: "SAME_ACCOUNT", other: "okx__a2" }) && trAcctRefuse("ValueError: ACCOUNT_LIMIT: 5").code === "ACCOUNT_LIMIT"
  && trAcctRefuse("ValueError: REJECTED: (x) — not saved").code === "REJECTED" && trAcctRefuse("boom") === null
  && Object.keys(TR_ACCT_REFUSE_KEY).every((c) => trAcctRefuse(c).code === c));
{ const T = require("../shell/telemetry.js");
  ok("trMacctShort = shell/telemetry.js(macct_refused 的值同一份):縮碼表與列舉逐項相同、表外 UNKNOWN",
    J(TR_MACCT_SHORT) === J(T.MACCT_REFUSED_SHORT) && J(TR_MACCT_CODES) === J(T.EVENTS.macct_refused.code)
    && trMacctShort("ACCOUNT_ID_UNREADABLE") === "ID_UNREADABLE" && trMacctShort("SAME_ACCOUNT") === "SAME_ACCOUNT" && trMacctShort("WHAT") === "UNKNOWN");
  const api = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
  if (fs.existsSync(api)) { const py = fs.readFileSync(api, "utf8"), m = /MACCT_REFUSED_SHORT = (\{[^}]*\})/.exec(py);
    const pyMap = m ? (0, eval)("(" + m[1].replace(/\s+/g, " ") + ")") : null, ev = (n) => { const x = new RegExp('"' + n + '": \\{"props": \\{"(\\w+)": \\(([^)]*)\\)\\}').exec(py); return x ? [x[1], [...x[2].matchAll(/"(\w+)"/g)].map((y) => y[1])] : null; };
    const six = ["macct_scope", "macct_added", "macct_refused", "macct_removed", "macct_pause", "macct_alloc"];
    ok("六個 macct_* 與縮碼表 = api desktop_telemetry.py(屬性名、值、順序)", J(pyMap) === J(T.MACCT_REFUSED_SHORT)
      && six.every((n) => { const e = ev(n), k = Object.keys(T.EVENTS[n])[0]; return e && e[0] === k && J(e[1]) === J(T.EVENTS[n][k]); }), six.map(ev)); }
  else console.log("SKIP  api 不在旁邊,略過 macct_* 兩端比對"); }

// ── 頂列選了帳戶後的頁首主鈕(跟帳戶表列尾同一支 trAcctRowView;每一態出哪顆在 fixture)──
{ const mkB = () => { const b = { dataset: {}, attrs: {}, gone: false, insertBefore() {}, remove() { this.gone = true; }, classList: { on: new Set(), toggle(c, v) { v ? this.on.add(c) : this.on.delete(c); } }, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; }, removeAttribute(k) { delete this.attrs[k]; } }; return b; };
  const T = { env: "local", view: "tr", scope: "okx__a2", pending: null, st: null, cx: {} }, REP = { v: null }, calls = [], NOW = Date.now() / 1000;
  globalThis.TR = T; globalThis.envCloudKind = (st) => (st && st.kind) || "running";
  const slot = { x: null }, act = { insertBefore: (n) => { slot.x = n; }, appendChild() {} };
  const env = { TR: T, $: (id) => (id === "tr-act" ? act : id === "tr-acct-exit" ? (slot.x && !slot.x.gone ? slot.x : null) : null), trEl: (tag, className) => Object.assign(mkB(), { className, addEventListener() {} }), document: { activeElement: null, createElementNS: () => ({ setAttribute() {}, appendChild() {} }) }, trReport: () => REP.v, trMulti, trAcctList, trAcctRowView, trAcctLayerOf, trAcctExit, trAcctName, trVenueLabel: (v) => v, t: globalThis.t, trPaintGoStop() {}, trPaintCtpClose() {}, trPaintNoAmt() {}, trPaintGoCfg() {},
    TR_ACCT_ACT_KEY: (0, eval)("(" + /const TR_ACCT_ACT_KEY = (\{[^}]*\});/.exec(src)[1] + ")"), CX_LOCAL_REAL: ["okx"], cxVenueOpen: () => true, CX_VENUES: { okx: {} }, cxCloudBehind: () => false, HYPERLIQUID: "hyperliquid",
    trAcctStart: (b, a) => calls.push(["start", a.id]), trAcctPause: (b, a) => calls.push(["pause", a.id]), trAcctConfirm: (b, a) => calls.push(["confirm", a.id]), trAcctKeyOpen: (b, a) => calls.push(["rekey", a.id]), cxRetest: () => calls.push(["retest"]), cxModalOpen: (b, v) => calls.push(["cx", v]),
    trSetScope: (id, then) => { calls.push(["scope", id]); if (then) then(); }, trGoAmounts: () => calls.push(["amt"]), poPick: () => calls.push(["po"]), trZGo: (go) => calls.push(["zgo", go]), trackEvent() {}, trackFeature() {} };
  const F = new Function(...Object.keys(env), /const TR_ACCT_ROW_TM = [^\n]*\n/.exec(src)[0] + /const TR_GO_ICON = [\s\S]*?\};\n/.exec(src)[0] + /^const TR_SILENT_MS = [^\n]*\n/m.exec(src)[0] + ["trScopeAcct", "trScopeDrop", "trAcctGone", "trAcctIn", "trCfgUnread", "trPoName", "trAcctVenue", "trScopeLayer", "trScopeSeen", "trDeaf", "trRepAt", "trHostSilent", "trStartCut", "trHeard", "trDeafAll", "trCmdOff", "trCmdOffText", "trAcctFailRun", "trSetupLive", "trAcctHeld", "trSigned", "trAcctKeepStop", "trAcctHeadBtns", "trGoFace", "trAcctBtnLayer", "trAllStop", "trPaintAcctExit", "trPaintScopeBtn", "trUbGateAcct", "trUbLive", "trAcctActText", "trAcctCanRekey", "trAcctBtnGate", "trSlot", "trStartPending", "trAcctPend", "trAcctActNow", "trAcctSay", "trAcctSaySet", "trAcctAct", "trGoClick"].map((n) => cutF(src, n)).join("\n") + "\nfunction trScopeSave() {}" + /^const TR_ACCT_EXITS = \[.*?\];/m.exec(src)[0] + "; function trBootDrop() {} return { trScopeAcct, trPaintScopeBtn, trGoClick };")(...Object.values(env));
  const rep = (h2, x, amt) => ({ reported_at: NOW, venues: { binance: { credentials: true, pair: true, order: true, account: true } }, reconciler: { alive: true, heartbeat_at: NOW }, halt: {}, config: { amounts: { s1: 5 }, exchanges: { s1: "binance" }, allocations: { s1: { binance: 5, okx__a2: amt == null ? 5 : amt } } },
    trade_accounts: [{ id: "binance", bound: true, halt: {}, alive: true, heartbeat_at: NOW }, Object.assign({ id: "okx__a2", bound: true, halt: h2, alive: true, heartbeat_at: NOW }, x || {})] });
  const paint = (r) => { REP.v = r; T.st = { alive: true, report: r, kind: "running" }; const b = mkB(), on = F.trPaintScopeBtn(b); const x = slot.x && !slot.x.gone ? slot.x : null; return { on, b, act: b.dataset.act, text: b.textContent, exit: x ? [x.dataset.act, x.textContent, x.className] : null }; };
  const web = { halted: true, source: "web" };
  const c = [paint(rep({})), paint(rep(web)), paint(rep(web, {}, 0)), paint(rep({}, { account_guard: { book_hold: { venue: "okx" } } })), paint(rep({}, { account: { ok: false } }))];
  ok("頁首主鈕(選了帳戶):〔暫停下單〕描邊、〔啟動下單〕、沒有金額 →〔到策略組合設定〕、問帳本 →〔確認帳戶〕、金鑰壞了、沒停著 →〔換金鑰〕實心＋〔暫停下單〕描邊;按鈕不帶「這個帳戶」",
    J(c.map((x) => [x.on, x.act, x.text])) === J([[true, "pause", "tr.stopKeep"], [true, "start", "tr.start"], [true, "amt", "tr.goCfgSet"], [true, "confirm", "tr.acct.btn"], [true, "pause", "tr.stopKeep"]]) && J(c.map((x) => x.exit)) === J([null, null, null, null, ["rekey", "cx.changeKey", "btn-fill"]]) && c[4].b.className === "btn-out" && c[0].b.className === "btn-out" && c[1].b.className === "btn-fill", c.map((x) => [x.on, x.act, x.text, x.exit]));
  const whole = rep({}); whole.halt = { halted: true, source: "web" }; const w = paint(whole), allP = rep(web); allP.trade_accounts[0].halt = web; const ap = paint(allP);
  ok("…整機暫停 → 退回整機鈕(不留 scope);每個帳戶各自暫停、沒有整機暫停 → 照樣給這個帳戶的〔啟動下單〕(整機啟動不解用戶的暫停)", w.on === false && !("scope" in w.b.dataset) && ap.on && ap.act === "start", [w.on, ap.act]);
  const stale = paint(rep({}, { alive: false, heartbeat_at: NOW - 3600 }));
  ok("…心跳過期(沒有本機 daemon 可起它)→ 不出鈕,不換成整機鈕", stale.on && stale.b.gone === true && !stale.act, [stale.on, stale.b.gone, stale.act]);
  { const ubPaint = (ub, extra) => { T.ub = ub; const x = paint(rep(web, extra)); T.ub = null; return x.b.attrs["aria-disabled"]; };
    ok("程式稽核 r3 R1:別的帳戶在解除 → 這個帳戶的〔啟動下單〕不擋;解除的是它(TR.ub.id)或它自己的 unbind_after_close 在跑 → 擋;停住了(held)不擋",
      ubPaint({ id: "binance", state: "run" }) === "false" && ubPaint({ id: "okx__a2", state: "run" }) === "true" && ubPaint(null, { unbind_after_close: { at: 1 } }) === "true"
      && ubPaint(null, { unbind_after_close: { at: 1, held: true } }) === "false" && ubPaint({ id: "okx__a2", state: "fail" }) === "false"); }
  for (const r of [rep(web), rep({})]) F.trGoClick(paint(r).b);
  ok("…按下開帳戶範圍的框:啟動 → trAcctStart、暫停 → trAcctPause(帶清單上的帳戶)", J(calls) === J([["start", "okx__a2"], ["pause", "okx__a2"]]), calls);
  T.scope = "okx__a9"; REP.v = rep({}); const gone = F.trScopeAcct(REP.v), s0 = T.scope, on3 = paint(rep({})).on;
  T.scope = "okx__a2"; T.env = "cloud"; const cl = paint(rep(web)); T.st = { alive: true, kind: "stopped", report: rep(web) }; REP.v = T.st.report; const off = F.trPaintScopeBtn(mkB()); T.env = "local";
  T.pendBy = { okx__a2: { want: "running" } }; const b4 = paint(rep(web)).b; T.pendBy = { binance: { want: "running" } }; const b5 = paint(rep(web)).b; T.pendBy = { okx__a2: { want: "halted" } }; const b6 = paint(rep(web)).b; T.pendBy = null;
  ok("…選的帳戶不在清單了:退回全部(TR.scope 清掉、不退 list[0]),主鈕照整機;雲端視角同一套,雲端主機沒在跑照整機鈕;這個帳戶的指令在途時停用＋is-busy,別的帳戶在途不擋",
    gone === null && s0 === null && on3 === false && cl.on && cl.act === "start" && off === false && [b4, b6].every((b) => b.attrs["aria-disabled"] === "true" && b.classList.on.has("is-busy")) && b5.attrs["aria-disabled"] === "false" && !b5.classList.on.has("is-busy"));
  delete globalThis.TR; delete globalThis.envCloudKind; }
// §0 H3 觸發器:沒在下單的數 n 不算 starting／nobeat;只有 nobeat 的紅點(n 是 0)不念「0 個沒在下單」(= 網頁;稽核 ma-hotfix-web-shell)
ok("§0 H3 觸發器:看著一個帳戶不念數(設計稽核 §3.6);全部帳戶時 n 用 trAcctRuns 篩、aria 要有紅短劃而且 n 才用 macct.ariaN;trAcctRuns 收 run／starting／nobeat、不收 down 與暫停",
  /n = a \? 0 : list\.filter\(\(x\) => \{ const s = trAcctStateHere\(r, x\); return !trAcctRuns\(s\) && s !== "unknown" && !trAcctNoRow\(TR\.st\) && !trAcctRowView\(TR\.st, x\)\.still; \}\)\.length/.test(cutF(src, "trPaintAcctTrig"))
  && /t\(a \? "macct\.ariaOne" : mark && n \? "macct\.ariaN" : "macct\.aria", \{ label, n \}\)/.test(cutF(src, "trPaintAcctTrig"))
  && ["run", "starting", "nobeat"].every(trAcctRuns) && !["down", "paused", "auto", "unknown", "idle"].some(trAcctRuns));
// §0 H3 第 4 點:帳戶視圖、新增後還沒心跳(trAcctLens 的 __starting)時頁首寫開通中／沒有在下單,不講執行中(trStateParts 在跑的那一支之後蓋上去)
ok("§0 H3 頁首字:trStateParts 在帳戶視圖看 __starting,starting → cap.pending、nobeat → tr.s.notTrading",
  /if \(state === "running" && r\.__acct && r\.__starting\) \{ const w = t\(r\.__starting === "nobeat" \? "tr\.s\.notTrading" : "cap\.pending"\); p = P\(w, w\); \}/.test(cutF(src, "trStateParts"))
  && trAcctLens({ trade_accounts: [{ id: "binance", bound: true, halt: {} }, { id: "okx__a2", bound: true, halt: {}, alive: false, heartbeat_at: null, starting: false }], reconciler: { alive: true } }, "okx__a2").__starting === "nobeat");
{ const tr = [], boxes = [], T = { env: "local", scope: null, poAcct: "binance", edits: { x: 1 }, raw: {}, picked: null, ct: { edits: {} }, sig: {} }, dirty = { v: false };
  const F = new Function("TR", "trackEvent", "trPaint", "trPoAcct", "trReport", "trDraftUnsaved", "confirmBox", "t", "trAcctName", "trVenueLabel", "$", "trScopeSave", cutF(src, "trPoName") + cutF(src, "trSetScope") + "; return trSetScope;")(
    T, (e, p) => tr.push([e, p]), () => {}, () => T.poAcct, () => ({}), () => dirty.v, (o) => boxes.push(o), globalThis.t, () => "主", (v) => v, () => null, () => {});
  F("okx__a2"); const one = [T.scope, T.poAcct, J(T.edits)]; F(null); const all = [T.scope, T.poAcct];
  dirty.v = true; F("bybit__a3"); const asked = [boxes.length, T.scope]; boxes[0].onOk();
  ok("換範圍(trSetScope):選帳戶 → TR.scope 與策略組合一起換、清草稿、送 macct_scope l_one;全部 → 只換範圍、l_all;有草稿先問,按了才換",
    J(one) === J(["okx__a2", "okx__a2", "{}"]) && J(all) === J([null, "okx__a2"]) && J(asked) === J([1, null]) && T.scope === "bybit__a3"
    && J(tr) === J([["macct_scope", { to: "l_one" }], ["macct_scope", { to: "l_all" }], ["macct_scope", { to: "l_one" }]]) && boxes[0].ok === "macct.switchOk", [one, all, asked, tr]); }
{ const T = { env: "local", pending: null, reqIds: {}, st: null, alertWant: null }, alerts = [];
  const ta = (h) => [{ id: "binance", bound: true, halt: {} }, { id: "okx__a2", bound: true, halt: h }];
  const env = { TR: T, trExecState: () => "running", trAlert: (x) => alerts.push(x), trRecAll: () => true, trUnrouted: () => [], trReport: () => (T.st && T.st.report) || {}, trBookHold: () => null, trHaltByUser: () => false,
    trMs: (x) => (typeof x === "number" ? x * 1000 : null), trClearRunIds() {}, envCloudKind: () => "running", t: globalThis.t, trAcctList, trAcctStateHere, trAcctRuns, trPaint() {} };
  const F = new Function(...Object.keys(env), ["trPendState", "trPauseProven", "trWholeDone", "trWholeAllStopped", "trWholeClear", "trCloseSaid", "trAcctSay", "trDropStopIds", "trOwnPausedCheck", "trHaltNot", "trPendingCheck", "trAcctPendCheck", "trAcctPendDone", "trStartLifted", "trWholeReport", "trWholeSt", "trSlot", "trSlotSet", "trAcctSaySet", "trSlotAlert"].map((n) => cutF(src, n)).join("\n") + "; return trPendingCheck;")(...Object.values(env));
  const at = 1_800_000_000_000, st = (h) => ({ alive: true, report: { trade_accounts: ta(h), daemon: { reconcilers: { binance: { running: true }, okx__a2: { running: true } } } } });
  T.pendBy = { okx__a2: { want: "running", acct: "okx__a2", at, until: at + 1e12 } }; T.st = st({ halted: true, source: "reconciler", at: at / 1000 - 60 }); F(); const kept = !!T.pendBy.okx__a2;
  T.st = st({ halted: true, source: "reconciler", at: at / 1000 + 5 }); F(); const cleared = !T.pendBy.okx__a2;
  ok("帳戶範圍等回報:按之前就自動暫停著(回報還沒更新)不算收斂;那個帳戶在按下之後才又自動暫停才收(同整機那條比時間)", kept && cleared, [kept, cleared]); }
// ── 整機暫停時帳戶狀態(= 網頁 1ba998fdc;Wei 29026:解除永豐掛的整機 HALT,清單與選單卻寫運作中)──
{ const H = { halt: { halted: true, reason: "exchange unbound" } };
  const A = (o) => Object.assign({ id: "okx__a2", venue: "okx", bound: true, halt: {} }, o);
  const st0 = (o, r) => trAcctState(Object.assign({}, H, r || {}), A(o));
  ok("trAcctState:整機 halt.halted → 本來在跑的都是已暫停(不寫運作中),讀持倉滿 30 分讀不到的也是(會自己接回);帳戶自己有事的照寫:帳本確認、永豐登入停了、剛新增、讀帳失敗、自動暫停(設計稽核必修 10);own 只看帳戶自己的",
    st0({}) === "paused" && st0({ account: { ok: false } }) === "fail" && st0({ outage: { long: true } }) === "paused" && st0({ halt: { halted: true, source: "reconciler" } }) === "auto" && st0({ bound: false }) === "fail"
    && st0({ account_guard: { book_hold: { venue: "okx" } } }) === "confirm" && st0({ halt: { halted: true, source: "account_added" } }) === "idle"
    && trAcctState(Object.assign({ sinopac_connect: { login_stop: { reason: "KEY" } } }, H), A({ id: "sinopac", venue: "sinopac" })) === "fail"
    && trAcctState(H, A({ account: { ok: false } }), true) === "fail" && trAcctState(H, A({}), true) === "run" && trAcctState({ halt: { halted: false } }, A({})) === "run");
  const r = { halt: { halted: true }, venues: {}, trade_accounts: [{ id: "binance", bound: true, halt: {} }, { id: "okx__a2", bound: true, halt: {} }],
    daemon: { reconcilers: { binance: { running: true }, okx__a2: { running: false } } } };
  const lens = trAcctLens(r, "okx__a2"), lensRun = trAcctLens(Object.assign({}, r, { halt: { halted: false } }), "okx__a2");
  ok("…trAcctStateHere 跟著(整機暫停時不落 down);帳戶視圖照原回報的整機那一格(__mhalt),不拿換上去的帳戶 halt 當整機",
    trAcctStateHere(r, r.trade_accounts[1]) === "paused" && trAcctStateHere(r, r.trade_accounts[0]) === "paused"
    && lens.__mhalt === true && trAcctState(lens, r.trade_accounts[0]) === "paused" && lensRun.__mhalt === false && trAcctState(lensRun, r.trade_accounts[0]) === "run"
    && (() => { const r2 = Object.assign({}, r, { halt: { halted: false }, trade_accounts: [r.trade_accounts[0], { id: "okx__a2", bound: true, halt: { halted: true, source: "web" } }] }), l2 = trAcctLens(r2, "okx__a2");
      return l2.halt.halted === true && trAcctState(l2, r2.trade_accounts[0]) === "run"; })());   // 看的帳戶自己暫停著:換上去的 halt 不能把別的帳戶也算成整機暫停
  ok("…清單列的出口照帳戶自己的狀態挑(整機暫停時讀帳失敗照給〔重新測試〕、券商登入停了照給〔重新登入〕)",
    /const ex = trAcctExit\(r, a\);\n[^\n]*\n\s*if \(ex === "rekey" && a\.venue === HYPERLIQUID\) [^\n]*\n\s*else if \(ex === "retest"\)/.test(cutF(src, "trAcctRows")) && /const s = trAcctState\(r, trAcctUnhalted\(a\), true\)/.test(cutF(src, "trAcctExit"))
    && trAcctExit({ halt: { halted: true } }, { id: "binance", venue: "binance", bound: true, halt: {}, account: { ok: false } }) === "retest"
    && trAcctExit({ halt: { halted: true }, sinopac_connect: { login_stop: { reason: "KEY" } } }, { id: "sinopac", venue: "sinopac", bound: true, halt: {} }) === "relogin"); }
// ── 設計稽核 r2(12-21)N1、N3、N5、N8、M13、N6、N9、S7 ──
{ const pf = fs.readFileSync(path.join(R, "portfolio.js"), "utf8"), cutP = (n) => cutF(pf, n), css = fs.readFileSync(path.join(R, "trade.css"), "utf8");
  const TR_ACCT_REFUSE_KEY_C = (0, eval)("(" + /const TR_ACCT_REFUSE_KEY_C = (\{[\s\S]*?\});/.exec(src)[1] + ")");
  ok("N1 策略頁在多帳戶機器上不開金額框:spAmt 帶去策略組合(spToPo)、spRoute 直接開策略組合(= 網頁 spAmtBox／spRouteSave);存檔保底:多帳戶又不知道帳戶就不送舊形狀(macct.spMulti;自動儲存靜默跳過)",
    /if \(trMulti\(trReport\(\)\)\) return spToPo\(S, v\.name, null\);/.test(cutP("spAmt")) && cutP("spAmt").indexOf("if (trMulti(trReport()))") < cutP("spAmt").indexOf("trCfOpen(")
    && /if \(trMulti\(trReport\(\)\)\) return poOpen\("cfg"\);/.test(cutP("spRoute")) && cutP("spRoute").indexOf("return poOpen(\"cfg\")") < cutP("spRoute").indexOf("trCfOpen(")
    && /if \(!poA && trWith\(S, \(\) => trMulti\(trReport\(\)\)\)\) \{ S\.save = opt\.auto \? null : "failed"; S\.saveErr = opt\.auto \? null : t\("macct\.spMulti"\);/.test(cutF(src, "trCfOpen")));
  const r = { halt: { halted: true }, trade_accounts: [{ id: "binance", bound: true, halt: {} }, { id: "okx__a2", bound: true, halt: { halted: true, holds_all: true } }] };
  ok("S7 整機暫停時有帳戶自己的 HALT 連平倉停損都停:整機那句不講「平倉停損照常」(trAcctStopsAll);帳戶自己的 holds_all 是 false、整機沒暫停、帳戶視圖都不算",
    trAcctStopsAll(r) === true && trAcctStopsAll(Object.assign({}, r, { trade_accounts: [r.trade_accounts[0], { id: "okx__a2", bound: true, halt: { halted: true, holds_all: false } }] })) === false
    && trAcctStopsAll(Object.assign({}, r, { halt: {} })) === false && trAcctStopsAll(Object.assign({}, r, { __acct: "okx__a2" })) === false
    && /if \(H && !trAcctStopsAll\(r\) && rk !== "machine" && \/\^exchange unbound\//.test(src) && /if \(H && !trAcctStopsAll\(r\) && rk !== "machine" && \/\^venue rebind\//.test(src));
  ok("N3 帳戶視圖的全停句用 macct.haltReasonAll;N5 新增後還沒啟動過的在帳戶視圖只寫已暫停(同帳戶表)",
    /t\(z \? "tr\.haltReasonAllZ" : r && r\.__acct \? "macct\.haltReasonAll" : rows \? "tr\.haltReasonAllRows" : "tr\.haltReasonAll"\)/.test(src)
    && /else if \(state === "halted" && trAcctJustAdded\(r\)\) p = P\(t\("tr\.halted"\), t\("tr\.halted"\), ""\);/.test(cutF(src, "trStateParts")));
  ok("N8 雲端視角的拒收句講雲端主機(TR_ACCT_REFUSE_KEY_C,= 網頁 workspace_acct_*);UPDATE_WORKSPACE 在雲端叫人更新雲端主機;同名用 dupNameC;每個 C 鍵兩語都有",
    TR_ACCT_REFUSE_KEY_C.UPDATE_WORKSPACE === "macct.rej.updateCloud" && TR_ACCT_REFUSE_KEY_C.ACCOUNT_LIMIT === "macct.rej.limitC" && !("SAME_ACCOUNT" in TR_ACCT_REFUSE_KEY_C)
    && /const key = TR\.env === "cloud" && Object\.prototype\.hasOwnProperty\.call\(TR_ACCT_REFUSE_KEY_C, rf\.code\) \? TR_ACCT_REFUSE_KEY_C\[rf\.code\] : TR_ACCT_REFUSE_KEY\[rf\.code\];/.test(cutF(src, "trAcctRefuseText"))
    && /t\(TR\.env === "cloud" \? "macct\.dupNameC" : "macct\.dupName"\)/.test(cutF(src, "trAcctRename"))
    && (() => { const raw = fs.readFileSync(path.join(R, "strings.js"), "utf8"), S0 = (0, eval)("(" + raw.slice(raw.indexOf("{", raw.indexOf("const STRINGS")), raw.lastIndexOf("}") + 1) + ")"); const ks = Object.values(TR_ACCT_REFUSE_KEY_C).concat(["macct.dupNameC", "macct.spMulti", "macct.haltReasonAll", "macct.diedNoT", "macct.died", "macct.allocPending"]);
      return ks.every((k) => S0.zh && S0.en && S0.zh[k] && S0.en[k]) && /雲端主機/.test(S0.zh["macct.rej.limitC"]) && !/這台電腦/.test(S0.zh["macct.ubX0"]); })());
  { const say = (env, code, kind, ver, os) => new Function("TR", "t", "trReport", "trAcctRefuse", "trAcctList", "trTidyZh", "trAcctVenue", "CX_VENUES", "TR_ACCT_MAX", "TR_ACCT_REFUSE_KEY", "TR_ACCT_REFUSE_KEY_C", cutF(src, "trAcctRefuseText") + "; return trAcctRefuseText;")(
      { env, st: { cloud: { machine: { os_type: os === undefined ? "linux" : os } } } }, (k) => k, () => (ver ? { workspace_version: ver } : {}), trAcctRefuse, () => [], (x) => x, (id) => id, { okx: {} }, 5, TR_ACCT_REFUSE_KEY, TR_ACCT_REFUSE_KEY_C)({ ok: false, error: code }, kind),
      U = "MULTI_ACCOUNT_UNAVAILABLE", W = "ValueError: UPDATE_WORKSPACE: this workspace lib keeps no exchange accounts", N = "SINGLE_ONLY: okx cannot be added here until blave agent is updated";
    ok("雲端新增帳戶被擋:主機的程式真的太舊才叫人先更新;版本夠新、讀不到、Windows 主機、別的 SINGLE_ONLY 照「現在不能新增」;不是新增、這台電腦不變",
      say("cloud", U, "add", "2026-12-30") === "macct.rej.oldC" && say("cloud", U, "add", "2026-12-09-c") === "macct.rej.oldC" && say("cloud", W, "add") === "macct.rej.oldC" && say("cloud", N, "add") === "macct.rej.oldC"
      && ["2026-12-30-b", "2026-12-31", null, "dev"].every((v) => say("cloud", U, "add", v) === "macct.rej.unavailableC") && ["windows", null].every((os) => say("cloud", U, "add", "2026-12-09", os) === "macct.rej.unavailableC")
      && say("cloud", "SINGLE_ONLY: this machine keeps one exchange account in this version", "add", "2026-12-09") === "macct.rej.unavailableC"
      && say("cloud", U, "save", "2026-12-09") === "macct.changed" && say("cloud", W, "save") === "macct.rej.updateCloud" && say("local", U, "add", "2026-12-09") === "macct.rej.unavailable"); }
  const CF = new Function("trMulti", "trAcctList", "TR_ACCT_MAX", cutF(src, "trAcctCloudFull") + "; return trAcctCloudFull;")(trMulti, trAcctList, 5), five = { trade_accounts: ["binance", "okx__a2", "okx__a3", "bybit__a4", "gateio__a5"].map((id) => ({ id })) };
  ok("M13 雲端到上限也講(trAcctCloudFull + macct.rej.limitC)", CF(five, { multi_account: { can_add: true, max: 5 } }) === true && CF(five, { multi_account: { can_add: false, max: 5 } }) === false
    && CF({ trade_accounts: [{ id: "binance" }, { id: "okx__a2" }] }, { multi_account: { can_add: true, max: 5 } }) === false && /else if \(!canAdd && !local && trAcctCloudFull\(r, TR\.st && TR\.st\.cloud\)\) frag\.appendChild\(trEl\("p", "pfs-note macct-note", t\("macct\.rej\.limitC"/.test(cutF(src, "trAcctRows")));
  ok("N6 名稱格失焦時省略號、全名在 title、寬 160(窄欄一樣,同網頁);N9 沒內容的 .macct-sub 不佔高度",
    /text-overflow: ellipsis;/.test(css.slice(css.indexOf(".macct-nm {"), css.indexOf("}", css.indexOf(".macct-nm {")))) && /inp\.title = a\.name;/.test(cutF(src, "trAcctRows"))
    && /position: relative; width: 160px;/.test(css.slice(css.indexOf(".macct-nm {"), css.indexOf("}", css.indexOf(".macct-nm {")))) && !/\.macct-nm \{ width: 100%/.test(css) && /\.macct-sub:empty \{ display: none; \}/.test(css)); }
// ── 程式稽核 r2 N6:整機層逐帳戶算(29026 形狀:永豐當原本帳戶,金額只在 binance__a3)──
{ const V = { credentials: true, pair: true, order: true, account: true };
  const mk = (ex, halt) => ({ venues: { sinopac: V }, halt: halt || {}, reconciler: { alive: true }, states: { btc: { symbol: "BTCUSDT", position: 1 }, txf: { symbol: "TXF", position: 1 } },
    trade_accounts: ["sinopac", "binance__a3", "bingx__a4"].map((id) => ({ id, bound: true, halt: {}, account: { ok: true } })),
    config: { amounts: { btc: 0, txf: 0 }, exchanges: { btc: ex, txf: "sinopac" }, allocations: { btc: { binance__a3: 500 }, txf: { sinopac: 0 } } } });
  const now = mk("sinopac"), fixed = mk("binance"), held = mk("sinopac", { halted: true, reason: "exchange unbound" });
  const zh = trZView("halted", held);
  ok("29026 形狀:只有 binance__a3 有金額 → 整機能下的金額 > 0、不是 Z(整機〔啟動下單〕能按)、路由不算要存;runtime 改路由前後都一樣;整機 HALT 時整機鈕不停用(有出口)",
    trTradableFunded(now) === 1 && trNoAmounts(now) === false && trRouteDirty(now) === false && trTradableFunded(fixed) === 1 && trNoAmounts(fixed) === false && trRouteDirty(fixed) === false
    && trUnrouted(now).length === 0 && !zh.off, [trTradableFunded(now), trNoAmounts(now), trRouteDirty(fixed), zh]);
  const none = mk("sinopac"); none.config.allocations.btc = { binance__a3: 0 };
  const paused = mk("sinopac"); paused.trade_accounts[1].halt = { halted: true, source: "web" };
  ok("…真的沒有帳戶有金額 → 照舊 Z;有金額的帳戶是用戶自己暫停的(整機啟動不解)→ 不算進整機能下的金額;單帳戶照舊",
    trNoAmounts(none) === true && trTradableFunded(paused) === 0 && trTradableFunded({ venues: { binance: V }, config: { amounts: { btc: 5 }, exchanges: { btc: "binance" } }, states: {} }) === 1);
  // 程式稽核 r3 R2:「有沒有金額」看所有連著的帳戶——有金額的帳戶自己暫停,整機不是 Z(暫停框不講「沒有策略設金額、之後不會重建部位」);全部都自己暫停也一樣
  const allPaused = mk("sinopac"); allPaused.trade_accounts.forEach((x) => { x.halt = { halted: true, source: "web" }; });
  const pausedNone = mk("sinopac"); pausedNone.trade_accounts[1].halt = { halted: true, source: "web" }; pausedNone.config.allocations.btc = { binance__a3: 0 };
  ok("程式稽核 r3 R2:有金額的帳戶自己暫停 → 不是「沒有金額」(trNoAmounts false、trTradableFunded(…, all) 1);全部自己暫停一樣;真的沒金額照舊 true",
    trNoAmounts(paused) === false && trTradableFunded(paused, false, true) === 1 && trNoAmounts(allPaused) === false && trNoAmounts(pausedNone) === true, [trNoAmounts(paused), trNoAmounts(allPaused)]);
  // 程式稽核 r3 P3 #7:沒有原本帳戶能接時 runtime 把路由寫成 ""(command_listener)——逐帳戶算,不判成要路由、不進 Z
  const blank = mk("");
  ok("程式稽核 r3 P3 #7:29026 形狀、BTC 路由是 \"\" → 不算缺路由、能下的金額 1、不是 Z", trUnrouted(blank).length === 0 && trTradableFunded(blank) === 1 && trNoAmounts(blank) === false, [trUnrouted(blank), trNoAmounts(blank)]);
  // 設計稽核 r3 R1:整機暫停(用戶按的、對帳器活著、沒凍結),只有部分帳戶自己的 HALT 連平倉停損都停
  const hm = (ids) => { const x = mk("sinopac", { halted: true, source: "web" }); x.trade_accounts.forEach((a) => { if (ids.indexOf(a.id) >= 0) a.halt = { halted: true, source: "reconciler", holds_all: true }; }); x.trade_accounts[1].name = "幣安"; return x; };
  const one = hm(["binance__a3"]), two = hm(["binance__a3", "bingx__a4"]), base = mk("sinopac", { halted: true, source: "web" });
  const scopeHeld = one.trade_accounts.find((a) => a.id === "binance__a3"), scopeOk = one.trade_accounts.find((a) => a.id === "bingx__a4");
  ok("設計稽核 r3 R1:整機暫停＋一個帳戶 holds_all → 點名它(pausedSome)、兩個寫數(pausedSomeN),不講「平倉停損照常」;trExitsRun false;頂列選了那個帳戶 → 已暫停，停損也不執行;選別的照點名;都沒有 holds_all 照舊 pausedKeep",
    trExitsRun(one) === false && trHeadSimple(one, null).text === 'macct.head.pausedSome{"name":"幣安"}' && trHeadSimple(two, null).text === 'macct.head.pausedSomeN{"n":2}'
    && trHeadSimple(one, null, scopeHeld).text === "tr.head.pausedAll" && trHeadSimple(one, null, scopeOk).text === 'macct.head.pausedSome{"name":"幣安"}'
    && trHeadSimple(base, null).text === "tr.head.pausedKeep" && trExitsRun(base) === true, [trHeadSimple(one, null), trHeadSimple(two, null), trHeadSimple(base, null)]);
  const dark = hm(["binance__a3"]); dark.trade_accounts.forEach((a) => { a.account = { ok: false }; });
  ok("R7.11:沒有一個帳戶讀得到、其中一個自己連平倉停損也停 → 整句「已暫停，停損也不執行」,不只點名那一個", [dark, Object.assign({}, dark, { halt: { halted: true, source: "web", reason: "venue rebind (okx evicted)" } })].every((x) => trHeadSimple(x, null).text === "tr.head.pausedAll") && trExitsRun(dark) === false, trHeadSimple(dark, null));
  const each = (x) => { const o = mk("sinopac", { halted: true, source: "web" }); o.trade_accounts.forEach((a) => { delete a.account; Object.assign(a, x); }); return trExitsRun(o); };
  ok("R7.11 讀不到的另外兩種:還沒讀過帳、連續 30 分讀不到 → 不講平倉停損照常;讀不到過但現在讀得到照舊", each({}) === false && each({ account: { ok: false }, outage: { long: true } }) === false && each({ account: { ok: true }, outage: { long: true } }) === true, [each({}), each({ account: { ok: false }, outage: { long: true } })]);
  // 設計稽核 r4 S1:剛新增、從沒啟動過的帳戶(account_added)不算「連平倉停損也停」——沒有部位要平
  const idle = (o) => { o.trade_accounts[2].halt = { halted: true, source: "account_added" }; return o; };
  const oneIdle = idle(hm(["binance__a3"])), onlyIdle = idle(mk("sinopac", { halted: true, source: "web" }));
  ok("設計稽核 r4 S1:holds_all 一個＋剛新增一個 → 點名那一個(不是「2 個帳戶」);只有剛新增的 → 照舊平倉停損照常、trExitsRun true",
    trHeadSimple(oneIdle, null).text === 'macct.head.pausedSome{"name":"幣安"}' && trHeadSimple(onlyIdle, null).text === "tr.head.pausedKeep" && trExitsRun(onlyIdle) === true && trAcctStopsAll(onlyIdle) === false,
    [trHeadSimple(oneIdle, null), trHeadSimple(onlyIdle, null)]);
  // 第四輪稽核 P3:每個連著的帳戶都 holds_all → 不寫「3 個帳戶連平倉停損也停」,寫全停那句、帶停損提示;有一個剛新增(連著但沒算進)就照寫數
  const every = hm(["sinopac", "binance__a3", "bingx__a4"]), everyButIdle = idle(hm(["sinopac", "binance__a3"]));
  ok("第四輪稽核 P3:每個連著的帳戶都連平倉停損也停 → tr.head.pausedAll(帶停損提示);兩個 holds_all＋一個剛新增 → 照寫 2 個帳戶",
    trHeadSimple(every, null).text === "tr.head.pausedAll" && trHeadSimple(every, null).tip === "tr.head.stopTip" && trHeadSimple(everyButIdle, null).text === 'macct.head.pausedSomeN{"n":2}',
    [trHeadSimple(every, null), trHeadSimple(everyButIdle, null)]); }
// 純邏輯區的函式與常數交給 new Function 切出來的那幾支用(那些在模組作用域,new Function 看不到)
const PURE = (() => { const blk = src.slice(a, b), o = {}; for (const m of blk.matchAll(/^(?:async )?function (\w+)\(|^const (\w+) =/gm)) { const n = m[1] || m[2]; try { o[n] = eval(n); } catch (_) { } } return o; })();
const PURE_DECL = (skip) => "const { " + Object.keys(PURE).filter((n) => skip.indexOf(n) < 0 && ["PAPER", "SINOPAC_LOCAL_ON", "CX_VENUES", "TR_VENUE_CCY_OTHER", "trVenueCcy", "trPaperTwOk", "trIsTwdStrat", "trSrcMarket"].indexOf(n) < 0).join(", ") + " } = G;\n";
// ── 程式稽核 r2 N6 其餘(分類表 docs/desktop-multi-account-venue-sites.md):29026 帳戶形狀,照 runtime portfolio_reporter 的回報——
//    永豐是原本那個帳戶(venues 四格全有),加開的 binance__a3、bingx__a4 在 venues 是 order:false(lib/order_<id>.py 不存在),只有 binance__a3 有金額。
//    三個視角各驗一次:全部帳戶(整機層)、頂列選 binance__a3(帳戶視圖)、策略組合看 binance__a3 ──
{ const V = { credentials: true, pair: true, order: true, account: true }, VA = { credentials: true, pair: true, order: false, account: false };
  const R29 = (o) => Object.assign({ venues: { sinopac: V, binance__a3: VA, bingx__a4: VA }, halt: {}, reconciler: { alive: true },
    account: { read_at: 1, venues: { sinopac: { ok: true, equity: 300000, currency: "TWD", positions: {} }, binance__a3: { ok: true, equity: 1200, currency: "USDT", positions: { BTCUSDT: 0.01 } }, bingx__a4: { ok: true, equity: 0, currency: "USDT", positions: {} } } },
    states: { btc: { symbol: "BTCUSDT", position: 1 }, txf: { symbol: "TXF", position: 1 } },
    trade_accounts: [{ id: "sinopac", venue: "sinopac", bound: true, halt: {} }, { id: "binance__a3", venue: "binance", bound: true, halt: {} }, { id: "bingx__a4", venue: "bingx", bound: true, halt: {} }],
    config: { amounts: { btc: 0, txf: 0 }, exchanges: { btc: "sinopac", txf: "sinopac" }, allocations: { btc: { binance__a3: 500 }, txf: { sinopac: 0 } } } }, o || {});
  const SINGLE_TW = { venues: { sinopac: V }, halt: {}, account: { venues: { sinopac: { ok: true, equity: 300000, currency: "TWD" } } }, config: { amounts: { txf: 1 }, exchanges: { txf: "sinopac" } } };
  // 不在純邏輯區的那幾支(原文切出來,TR 由這裡給)
  const NAMES = ["trReport", "trVenueId", "trTwBroker", "trVenueLabel", "trCcy", "trUnit", "trEquity", "trPoAcct", "trPoAcctHere", "trPoVenue", "trPoUnit", "trPoEquity", "trLensRun", "trIsPaper", "trTbHas", "trVenueKind", "trTwdVenueLock", "trTwStockSelf", "trZRows", "envMoney"];
  const world = (TR) => new Function("G", "TR", "PAPER", "SINOPAC_LOCAL_ON", "CX_VENUES", "TR_VENUE_CCY_OTHER", "trVenueCcy", "trPaperTwOk", "trIsTwdStrat", "trSrcMarket",
    PURE_DECL(NAMES) + NAMES.map((n) => cutF(src, n)).join("\n") + "\nreturn {" + NAMES.join(",") + "};")(PURE, TR, "paper", true, { binance: { label: "Binance", ccy: "USDT" }, bingx: { label: "BingX", ccy: "USDT" } }, { paper: "USDT", sinopac: "TWD" },
    (id) => ({ paper: "USDT", sinopac: "TWD", binance: "USDT", bingx: "USDT" })[id] || null, () => false, (n) => n === "txf", () => null);
  const LIST = [{ name: "btc", symbol: "BTCUSDT", hasBacktest: true }, { name: "txf", symbol: "TXF", hasBacktest: true, twd: true }];
  const TRof = (rep, view, poAcct) => ({ st: { report: rep }, view, poAcct, poNew: null, listLoaded: true, list: LIST, env: "local" });
  const locked = (rows) => J(rows.filter((x) => x.locked).map((x) => x.name + ":" + x.note));
  // ① 全部帳戶(整機層)
  { const W = world(TRof(R29(), "tr", null)), halted = R29({ halt: { halted: true, source: "web" }, account_guard: { book_hold: { venue: "sinopac", ask: true } } });
    const hs = trHeadSimple(halted, null), hsTw = trHeadSimple(Object.assign({}, SINGLE_TW, { halt: { halted: true, source: "web" }, account_guard: { book_hold: { venue: "sinopac", ask: true } } }), null);
    const rows = W.trZRows(R29());
    ok("N6 ① 全部帳戶:停損提示看每個帳戶(永豐原本、binance__a3 加開 → 出;單帳戶永豐照舊不出);envMoney 真錢;trIsPaper false;頂列有帳戶;Z 的候選清單不照永豐鎖加密策略",
      !!hs && hs.tip === "tr.head.stopTip" && !!hsTw && hsTw.tip === null && W.envMoney({ report: R29() }) === "real" && W.trIsPaper() === false && W.trTbHas("running") === true
      && locked(rows) === "[]", [hs, hsTw, locked(rows)]);
    const paperOnly = { venues: { paper: V }, trade_accounts: [{ id: "paper", bound: true }], config: {} }, origGone = R29({ venues: { binance__a3: VA, bingx__a4: VA } });
    const paperPlus = R29({ venues: { paper: V, binance__a3: VA }, trade_accounts: [{ id: "paper", bound: true, halt: {} }, { id: "binance__a3", bound: true, halt: {} }] });   // 原本是模擬、加開真錢
    ok("N6 ① envMoney／trTbHas／trIsPaper:多帳戶只有模擬 → paper;原本模擬＋加開真錢 → 不是模擬;原本那個帳戶沒連、加開的連著 → 還是真錢、頂列照講(原本只看原本那個帳戶 → 沒連)",
      W.envMoney({ report: paperOnly }) === "paper" && W.envMoney({ report: origGone }) === "real" && world(TRof(origGone, "tr", null)).trTbHas("running") === true
      && world(TRof(paperPlus, "tr", null)).trIsPaper() === false && world(TRof({ venues: { paper: V } }, "tr", null)).trIsPaper() === true
      && W.envMoney({ report: SINGLE_TW }) === "real" && W.envMoney({ report: { venues: { paper: V } } }) === "paper" && W.envMoney({ report: {} }) === null);
    ok("N6 ① 整機框與雲端框腳的交易所:列每個會起來的帳戶(永豐、Binance、BingX),券商端停損那句只在全是台灣期貨券商時講;暫停著的帳戶不列",
      J(trWholeVenues(R29())) === J(["sinopac", "binance", "bingx"]) && !trWholeVenues(R29()).every((v) => v === "sinopac")
      && J(trWholeVenues(R29({ trade_accounts: [{ id: "sinopac", bound: true, halt: {} }, { id: "binance__a3", bound: true, halt: { halted: true, source: "web" } }] }))) === J(["sinopac"])); }
  // ② 頂列選 binance__a3(帳戶視圖:TR.st.report 換成視圖)
  { const lens = trAcctLens(R29(), "binance__a3"), W = world(TRof(lens, "tr", null));
    ok("N6 ② 帳戶視圖 binance__a3:trVenueId = binance、幣別 USDT、淨值 1200(不是永豐的 TWD／300000);停損提示照這家出;照 Binance 鎖(台指期下不了加密所),不照永豐",
      W.trVenueId() === "binance" && W.trUnit() === "USDT" && W.trEquity() === 1200 && W.trPoVenue() === "binance" && W.trPoUnit() === "USDT"
      && trHeadSimple(Object.assign({}, lens, { halt: { halted: true, source: "web" }, account_guard: { book_hold: { venue: "binance", ask: true } } }), null).tip === "tr.head.stopTip"
      && locked(W.trZRows(lens)) === J(["txf:twdVenue"]), [W.trVenueId(), W.trUnit(), W.trEquity(), locked(W.trZRows(lens))]);
    const tw = trAcctLens(R29(), "sinopac"), WT = world(TRof(tw, "tr", null));
    ok("N6 ② 帳戶視圖 sinopac(原本那個):照永豐——只下台指期、幣別 TWD", WT.trVenueId() === "sinopac" && WT.trUnit() === "TWD" && locked(WT.trZRows(tw)) === J(["btc:txf"]), locked(WT.trZRows(tw))); }
  // ③ 策略組合看 binance__a3(不換視圖;選擇策略框、金額表、優化同一套)
  { const W = world(TRof(R29(), "po", "binance__a3"));
    const rows = trPickRows(LIST, [], true, W.trPoVenue() === "paper", W.trTwBroker(W.trPoVenue()), {}, W.trTwdVenueLock(W.trPoVenue()), W.trTwStockSelf(W.trPoVenue()));
    const rowsOld = trPickRows(LIST, [], true, W.trVenueId() === "paper", W.trTwBroker(W.trVenueId()), {}, W.trTwdVenueLock(), W.trTwStockSelf());
    ok("N6 ③ 策略組合看 binance__a3:交易所 binance、幣別 USDT、淨值 1200;選擇策略框 BTC 能勾(照原本帳戶永豐會被鎖成只下台指期)、台指期鎖成台幣標的下不了加密所",
      W.trPoVenue() === "binance" && W.trPoUnit() === "USDT" && W.trPoEquity() === 1200 && locked(rows) === J(["txf:twdVenue"]) && locked(rowsOld) === J(["btc:txf"]), [W.trPoVenue(), W.trPoUnit(), locked(rows), locked(rowsOld)]);
    const W4 = world(TRof(R29(), "po", "bingx__a4")), Wn = world(Object.assign(TRof(R29(), "po", "okx__a5"), { poNew: "okx__a5" })), Ws = world(TRof(SINGLE_TW, "po", null));
    ok("N6 ③ 策略組合看沒金額的 bingx__a4:BingX／USDT／淨值 0;剛新增、回報還沒帶到的 okx__a5:交易所照 id、幣別照那一家、淨值不知道;單帳戶照原本那一家",
      W4.trPoVenue() === "bingx" && W4.trPoUnit() === "USDT" && W4.trPoEquity() === 0 && Wn.trPoVenue() === "okx" && Wn.trPoEquity() === null
      && Ws.trPoVenue() === "sinopac" && Ws.trPoUnit() === "TWD" && Ws.trPoEquity() === 300000, [W4.trPoUnit(), W4.trPoEquity(), Wn.trPoVenue(), Wn.trPoUnit()]); }
  // ① 整機層「還沒有{venue}能下的策略金額」(trPaintNoAmt,真的跑;DOM 用假的節點收字)
  { const el = () => ({ dataset: {}, classList: { toggle() {}, remove() {} }, textContent: "", parts: [], append(...x) { this.parts.push(...x); }, appendChild(x) { this.parts.push(x); }, contains: () => false, after() {}, setAttribute() {} });
    const NM = ["trPaintNoAmt", "trReport", "trVenueId", "trVenueLabel", "trTwBroker"];
    const run = (rep) => { const p = el(); new Function("G", "TR", "$", "document", "LANG", "trEl", "poOpen", "SINOPAC_LOCAL_ON", "CX_VENUES", "PAPER", PURE_DECL(NM) + NM.map((n) => cutF(src, n)).join("\n") + "\nreturn trPaintNoAmt;")(
      PURE, { st: { report: rep } }, (id) => (id === "tr-noamt" ? p : el()), { activeElement: null }, "zh", () => el(), () => {}, true, { binance: { label: "Binance" }, bingx: { label: "BingX" } }, "paper")("tr.startOffNoAmt"); return p.parts.join(""); };
    const onTw = R29(); onTw.config.allocations = { btc: { sinopac: 500 }, txf: { sinopac: 0 } };
    const single = { venues: { sinopac: V }, config: { amounts: { btc: 500 }, exchanges: { btc: "sinopac" } } };
    ok("N6 ① 整機層沒有能下的金額:點名有金額卻下不了的那個帳戶(BTC 只分給永豐 → 還沒有永豐能下的),不落成「讀不到設定」;單帳戶照舊",
      run(onTw) === 'tr.startOffNoVenueAmt{"venue":"sp.venue"}' && run(single) === 'tr.startOffNoVenueAmt{"venue":"sp.venue"}' && run(R29({ config: { amounts: {}, allocations: { btc: { binance__a3: 0 } } } })) === "tr.cfgNull",
      [run(onTw), run(single)]); }
  // ① 整機框的計畫句(trPlanTotal,真的跑;trZoneSum 收 go):會不會下單逐帳戶判。runtime 1.1.198 把 BTC 路由寫成永豐(原本帳戶),整機回報上判不下單、計畫句整句不見
  { const NM = ["trPlanTotal", "trWholeEach", "trLensRun", "trReport", "trContracts", "trVenueKind", "trTwBroker", "trVenueLabel", "trOrderAmounts", "trWillOrder", "trNoAutoRow", "trNoneBound", "trRouteOf", "trTradesRow", "trCfSymsOf"];
    const plan = (rep) => { let got = null; const TR = { st: { report: rep }, list: LIST };
      const p = new Function("G", "TR", "trCtPend", "trEquity", "trRowMoneyStored", "trZoneSum", "SINOPAC_LOCAL_ON", "CX_VENUES", "PAPER", "trUsNoAuto", "trFxOnly", "TR_AS_SAVED", PURE_DECL(NM.concat(["trUsNoAuto", "trFxOnly"])) + NM.map((n) => cutF(src, n)).join("\n") + "\nreturn trPlanTotal;")(
        PURE, TR, () => false, () => 300000, null, (am, eq, m, go) => { got = go; return { total: { segs: [], missing: false }, multText: "", mult: null }; }, true, { binance: { label: "Binance" }, bingx: { label: "BingX" } }, "paper", () => false, () => false, false)({ btc: 500, txf: 0 });
      return [p.n, J(got)]; };
    const legacy = plan(R29()), routed = plan(R29({ config: Object.assign({}, R29().config, { exchanges: { btc: "binance", txf: "sinopac" } }) }));
    ok("N6 ① 整機框計畫句:BTC 只分給 binance__a3 → 會下 1 支、500(runtime 路由寫永豐或寫 binance 都一樣;原本整機回報上判成 0 支)",
      legacy[0] === 1 && legacy[1] === J({ btc: 500, txf: 0 }) && routed[0] === 1 && routed[1] === J({ btc: 500, txf: 0 }), [legacy, routed]); }
  // 設計稽核 r3 R2:墊空格看頭尾;en 句子裡兩家用 and、三家逗號＋and,框腳照逗號;只列台灣期貨券商那幾家
  { const pad = (lang) => new Function("LANG", cutF(src, "trPadLatin") + "; return trPadLatin;")(lang);
    const txt = (lang) => new Function("G", "LANG", "trVenueLabel", PURE_DECL(["trWholeVenueText"]) + cutF(src, "trWholeVenueText") + "; return trWholeVenueText;")(PURE, lang, (v) => ({ sinopac: "永豐期貨", binance: "Binance", bingx: "BingX" })[v] || v);
    const z = pad("zh"), r3 = R29(), r2 = R29({ trade_accounts: R29().trade_accounts.slice(0, 2) }), tw = (v) => v === "sinopac";
    ok("設計稽核 r3 R2:trPadLatin 頭尾各自看(「永豐期貨、Binance」只墊後面、「Binance、永豐期貨」只墊前面、全英文兩邊、全中文不墊、en 不墊);trWholeVenueText en 句子兩家 and、三家逗號＋and、框腳逗號;只列台灣期貨券商",
      z("永豐期貨、Binance") === "永豐期貨、Binance " && z("Binance、永豐期貨") === " Binance、永豐期貨" && z("Binance") === " Binance " && z("永豐期貨") === "永豐期貨" && pad("en")("Binance") === "Binance"
      && txt("en")(r2, true) === "SinoPac Futures and Binance".replace("SinoPac Futures", "永豐期貨") && txt("en")(r3, true) === "永豐期貨, Binance, and BingX" && txt("en")(r3) === "永豐期貨, Binance, BingX"
      && txt("zh")(r3, true) === "永豐期貨、Binance、BingX" && txt("zh")(r3, true, tw) === "永豐期貨", [txt("en")(r2, true), txt("en")(r3, true)]); }
  // 設計稽核 r3 §3:視窗標題多帳戶不寫交易所(envCell 的 venue 空 → env.winTitle0);全部模擬才寫「模擬」
  { const MW = require("./_macct_world.js").world({ env: "local" }), cell = (rep) => { MW.S.st = { alive: true, running: true, report: rep }; return MW.run("envCell")("local", MW.S.st, null); };
    const paperOnly = { venues: { paper: V }, trade_accounts: [{ id: "paper", bound: true }], config: {} };
    ok("設計稽核 r3 §3:多帳戶視窗標題不寫交易所(venue null、money real);全部模擬 money paper(標題寫模擬);單帳戶照舊寫那一家",
      cell(R29()).venue === null && cell(R29()).money === "real" && cell(paperOnly).money === "paper" && cell(paperOnly).venue === null && cell(SINGLE_TW).venue === "sinopac", [cell(R29()), cell(SINGLE_TW)]); }
  // 設計稽核 r3 R4:策略組合頁的記號與讀屏的詞照觸發器選的帳戶(跟選單列尾同一個詞碼);自動下單頁看全部、單帳戶不放
  { const top = (rep, view, po) => { const w = require("./_macct_world.js").world({ env: "local" }); w.S.st = { alive: true, running: true, report: rep }; Object.assign(w.S, { view, poAcct: po, scope: null }); const x = w.run("trTopView")(); return [x.mark, x.word, x.top]; };
    const r = R29(); r.trade_accounts[1].halt = { halted: true, source: "reconciler" };
    const got = [top(r, "po", "binance__a3"), top(r, "po", "bingx__a4"), top(r, "tr", "binance__a3"), top(SINGLE_TW, "po", null)];
    ok("設計稽核 r3 R4:策略組合看自動暫停的 binance__a3 → 紅短劃、已自動暫停,不是整機的執行中;看沒設金額的 bingx__a4 → 空心圈、未設金額;自動下單頁看全部、單帳戶 → 沒有帳戶記號",
      J(got) === J([["bad", "auto", null], ["hollow", "noamt", null], [null, null, null], [null, null, null]]), got); }
  // 呼叫點接線:策略組合那一串改看 trPoVenue／trPoUnit／trPoEquity,不再直接讀 trVenueId／trUnit／trEquity
  const psrc = fs.readFileSync(path.join(R, "portfolio.js"), "utf8");
  const PO_FNS = [[src, "psAmountRows"], [src, "psRow"], [src, "trPaperTw"], [src, "trAmountTable"], [psrc, "spOffNote"], [psrc, "poAdd"], [psrc, "mgTableCcys"], [psrc, "mgFundDefault"], [psrc, "mgSuggestTable"]];
  const leak = PO_FNS.filter(([s, n]) => /trVenueId\(\)|trUnit\(\)|trEquity\(\)|trTwdVenueLock\(\)|trTwStockSelf\(\)/.test(cutF(s, n)) || !/trPo(Venue|Unit|Equity)\(\)/.test(cutF(s, n))).map((x) => x[1]);
  ok("N6 ③ 策略組合那一串(選擇策略框、金額表、策略頁加進策略組合、優化)都看策略組合的帳戶;訊號表 cfg 看策略組合、trade(自動下單 › 部位)照這一刻的帳戶;金額表合計帶 { vid: trPoVenue(), unit: trPoUnit() }",
    leak.length === 0 && /const po = mode === "cfg", vid = po \? trPoVenue\(\) : trVenueId\(\), unitHere = po \? trPoUnit\(\) : trUnit\(\)/.test(cutF(src, "poSigTable")) && !/trVenueId\(\)|trUnit\(\)|trPoUnit\(\)/.test(cutF(src, "poSigTable").replace(/const po = mode === "cfg"[^\n]*/, ""))
    && /trZoneSum\(am, eq, null, trAsSaved\(\(\) => trOrderAmounts\(am\)\), \{ vid: trPoVenue\(\), unit: trPoUnit\(\) \}\)/.test(cutF(src, "trAmountTable")), leak); }

// ── 程式稽核 r2 #33:同一家交易所同時有原本帳戶(binance)與加開帳戶(binance__a2),部位與淨值不同:讀帳各歸各的 ──
{ const V = { credentials: true, pair: true, order: true, account: true }, VA = { credentials: true, pair: true, order: false, account: false };
  const R2 = (acc) => ({ venues: { binance: V, binance__a2: VA }, halt: {}, reconciler: { alive: true },
    account: { read_at: 1, venues: acc }, trade_accounts: [{ id: "binance", venue: "binance", bound: true, halt: {} }, { id: "binance__a2", venue: "binance", bound: true, halt: {} }],
    orders: [{ exchange: "binance", symbol: "BTCUSDT", qty: 1 }, { exchange: "binance", account: "binance__a2", symbol: "ETHUSDT", qty: 2 }],
    config: { amounts: { btc: 100 }, exchanges: { btc: "binance" }, allocations: { btc: { binance: 100 }, eth: { binance__a2: 50 } } } });
  const ACC = { binance: { ok: true, equity: 1000, currency: "USDT", positions: { BTCUSDT: 0.5 } }, binance__a2: { ok: true, equity: 222, currency: "USDT", positions: { ETHUSDT: 3 } } };
  const NAMES = ["trReport", "trVenueId", "trEquity", "trCcy", "trUnit"];
  const W = (rep) => new Function("G", "TR", "trVenueCcy", PURE_DECL(NAMES) + NAMES.map((n) => cutF(src, n)).join("\n") + "\nreturn {" + NAMES.join(",") + "};")(PURE, { st: { report: rep } }, () => "USDT");
  const a1 = trAcctLens(R2(ACC), "binance"), a2 = trAcctLens(R2(ACC), "binance__a2");
  const pos = (l) => J((trLiveEntry(l, trVenueIds(l)[0]) || {}).positions || null);
  ok("#33 同家兩帳戶:binance__a2 的視圖讀它自己那一份(淨值 222、ETHUSDT 3),binance 的讀原本那一份(1000、BTCUSDT 0.5);兩個方向都不串",
    W(a2).trEquity() === 222 && W(a1).trEquity() === 1000 && pos(a2) === J({ ETHUSDT: 3 }) && pos(a1) === J({ BTCUSDT: 0.5 }) && trVenueIds(a2)[0] === "binance" && trVenueIds(a1)[0] === "binance",
    [W(a2).trEquity(), W(a1).trEquity(), pos(a2), pos(a1)]);
  ok("#33 訂單:帳戶欄是 binance__a2 的只在它的視圖(交易所改寫回 binance),沒帶帳戶的 exchange:binance 只在原本那個帳戶",
    J(a2.orders.map((o) => o.symbol)) === J(["ETHUSDT"]) && J(a1.orders.map((o) => o.symbol)) === J(["BTCUSDT"]) && a2.orders[0].exchange === "binance");
  const gone = trAcctLens(R2({ binance: ACC.binance }), "binance__a2");
  ok("#33 binance__a2 還沒讀到(account.venues 沒有它、trade_accounts 也沒帶 account):讀不到,不是拿原本 binance 的淨值與部位",
    trLiveEntry(gone, "binance") === null && W(gone).trEquity() === null && pos(gone) === "null", [trLiveEntry(gone, "binance")]);
  const viaTa = R2({ binance: ACC.binance }); viaTa.trade_accounts[1].account = { ok: true, equity: 77, currency: "USDT", positions: { SOLUSDT: 9 } };
  const l3 = trAcctLens(viaTa, "binance__a2");
  ok("#33 account.venues 沒有、trade_accounts[].account 有(舊回報):照它自己那一份", W(l3).trEquity() === 77 && pos(l3) === J({ SOLUSDT: 9 }), [W(l3).trEquity(), pos(l3)]); }
// ── 程式稽核 r2 N2:trSend 的單飛與 request_id 分帳戶(真的跑 trSend)──
PENDING.push((async () => {
  const mkSend = () => new Function("ENV", "trBurstBump", "TR_BURST_MS", "TR_BURST_MAX_MS", "trKindOf", "trSendKey", "trStopMark", ["trNotOwner", "trOwnerKey", "trOwnerEp", "trSameOwner"].map((n) => cutF(src, n)).join("\n") + cutF(src, "trStopIdSpent") + cutF(src, "trStartSeq") + cutF(src, "trDeaf") + "\n" + /const TR_START_CMDS = [^\n]*\n/.exec(src)[0] + "\nasync " + cutF(src, "trSend") + "; return trSend;")({ burst: null }, () => null, 1, 1, (r) => r && r.kind, trSendKey, trStopMark);
  const trSend = mkSend(), sent = []; let release;
  const S = { env: "cloud", sending: {}, reqIds: {}, api: { tradeSend: (cmd, args, rid) => { sent.push([cmd, args, rid]); return sent.length === 1 ? new Promise((r) => { release = r; }) : Promise.resolve({ ok: true }); } } };
  const pA = trSend(S, "halt", { account: "okx__a2", reason: "desktop ui" }), pW = trSend(S, "halt", { reason: "desktop ui" });
  await new Promise((r) => setImmediate(r)); const a = J(sent.map((x) => x[1]));   // 先看送了幾筆再放 A(單飛吃掉整機那筆時 pW 會跟著 A 卡住,不能先 await 它)
  release({ ok: true }); await pA; await pW;
  const sent3 = []; let rel3; const S3 = { env: "cloud", sending: {}, reqIds: {}, api: { tradeSend: (cmd, args) => { sent3.push(args); return new Promise((r) => { rel3 = r; }); } } };
  const q1 = trSend(S3, "halt", { account: "okx__a2", reason: "x" }), q2 = trSend(S3, "halt", { account: "okx__a2", reason: "x" });
  await new Promise((r) => setImmediate(r)); const dup = sent3.length; rel3({ ok: true }); await q1; await q2;
  ok("…同一個帳戶的暫停連按兩下照樣單飛(只送一筆)", dup === 1, dup);
  const sent2 = [], S2 = { env: "cloud", sending: {}, reqIds: {}, api: { tradeSend: async (cmd, args, rid) => { sent2.push([cmd, args, rid]); return sent2.length === 1 ? { ok: false, kind: "unknown", error: "UNKNOWN_RESULT", requestId: "RID_A_0000000000000" } : { ok: true }; } } };
  await trSend(S2, "halt", { account: "okx__a2", reason: "x" }); await trSend(S2, "halt", { account: "binance", reason: "x" }); await trSend(S2, "halt", { account: "okx__a2", reason: "x" });
  ok("帳戶 A 的暫停在途時按整機暫停:整機那筆真的送出(不拿 A 的結果);A 結果不明後暫停 B 用新的 request_id,再暫停 A 才沿用 A 那顆",
    a === J([{ account: "okx__a2", reason: "desktop ui" }, { reason: "desktop ui" }]) && sent2[1][2] === null && sent2[2][2] === "RID_A_0000000000000", [a, sent2]);
  // 送出啟動:部位表手上的事件先作廢;這台電腦的啟動等 ack 才記,成功後再作廢一次(送出到 ack 之間重載到的沒有它)
  { const go = new Function("ENV", "trBurstBump", "TR_BURST_MS", "TR_BURST_MAX_MS", "trKindOf", "trSendKey", "trStopMark", ["trNotOwner", "trOwnerKey", "trOwnerEp", "trSameOwner", "trStopIdSpent", "trStartSeq", "trEvOld", "trDeaf", "trRepAt", "trHostSilent", "trStartCut", "trSlot", "trStartAt"].map((n) => cutF(src, n)).join("\n") + /^const TR_SILENT_MS = [^\n]*\n/m.exec(src)[0] + /^const TR_START_CMDS = .*;$/m.exec(src)[0] + /^const TR_RUN_CMDS = .*;$/m.exec(src)[0] + "\nasync " + cutF(src, "trSend") + "; return trSend;")({ burst: null }, () => null, 1, 1, (r) => r && r.kind, trSendKey, trStopMark);
    const one = async (cmd, env) => { let at = null; const S = { env, sending: {}, reqIds: {}, ov: { uiAt: 9, uiSeq: 0, at: 9 } }; S.api = { tradeSend: async () => { at = S.ov.uiAt; S.ov.uiAt = 7; return { ok: true }; } }; await go(S, cmd, {}); return [at, S.ov.uiAt].join(); };
    const got = []; for (const c of ["resume", "resume_wait", "halt", "close_all", "amounts"]) got.push(await one(c, "local"), await one(c, "cloud"));
    ok("送出啟動、暫停、平倉:手上的事件馬上作廢;這台電腦成功後再一次;別的指令不動", got.join(" ") === "0,0 0,7 0,0 0,7 0,0 0,7 0,0 0,7 9,7 9,7", got.join(" ")); }
  ok("trSendKey:帶帳戶的指令分帳戶(halt／close_all／resume {accounts}…),不帶帳戶與存金額照舊只用指令名;收斂時帳戶那幾顆也清(trClearRunIds)",
    trSendKey("halt", { account: "a" }) === "halt|a" && trSendKey("resume", { accounts: ["b", "a"] }) === "resume|a,b" && trSendKey("halt", { reason: "x" }) === "halt" && trSendKey("amounts", { allocations: {} }) === "amounts"
    && (() => { const ids = { halt: 1, "halt|a": 2, "halt|b": 4, amounts: 3 }; trClearRunIds(ids, "a"); const x = J(ids); trClearRunIds(ids); return x === J({ halt: 1, "halt|b": 4, amounts: 3 }) && J(ids) === J({ "halt|b": 4, amounts: 3 }); })());
})());
// ── F 第八刀:雲端新增的 ack 帶回帳戶 id(裁 7B 自動開框要它)──
{ const CCM = require(path.join(__dirname, "..", "shell", "cloudcmd.js"));
  const ackRes = { status: 200, body: { status: "done", cmd: "credentials", ok: true, result: { credentials: 3, binance: null, account: "okx__a2" }, ts: 1 } };
  const run = () => CCM.createCloudCmd({ apiBase: "https://x", now: () => 1e12, getCreds: () => ({ token: "t".repeat(40), appSecret: "s".repeat(40) }), setTimer: (fn) => { fn(); return 0; },
    post: async (u) => (u.indexOf("/ack") >= 0 ? ackRes : { status: 200, body: { status: "queued", id: "a".repeat(32) } }) }).send("credentials", { venue: "okx", account: "new" }, { OKX_API_KEY: "k".repeat(20) });
  PENDING.push(run().then((r) => {
    const h = (() => { const i = main.indexOf('handle("cloud-connect"'); return main.slice(i, main.indexOf("}, cxDenied);", i)); })();
    ok("雲端新增:ack 的 result.account(runtime _cmd_account_credentials 回、api ack_view 原樣存)經真的 cloudcmd 到得了主行程;cloud-connect 把它交給畫面(cxAcctDone 自動開框)",
      r.ok === true && r.result.account === "okx__a2" && CCM.interpretConnect(r, {}).ok === true
      && /if \(out\.ok && args\.account\) out\.account = r && r\.result && typeof r\.result === "object" && typeof r\.result\.account === "string" && require\("\.\/daemon"\)\.ACCT_ID_RE\.test\(r\.result\.account\) \? r\.result\.account : null;/.test(h)
      && /const id = typeof account === "string" && TR_ACCT_ID_RE\.test\(account\) \? account : null;/.test(cutF(src, "cxAcctGo")) && /cxAcctGo\(S, r && r\.account\);/.test(cutF(src, "cxAcctDone")), r);
  })); }
// ── F 第八刀:看被 hold 的 down 帳戶時的頁首句(帳戶視圖)──
{ const r = { venues: { binance: { credentials: true, pair: true, order: true, account: true } }, halt: {}, reconciler: { alive: true, heartbeat_at: 1000 }, config: { amounts: {} },
    trade_accounts: [{ id: "binance", bound: true, halt: {}, heartbeat_at: 1000 }, { id: "okx__a2", bound: true, halt: {}, heartbeat_at: 900 }],
    daemon: { reconciler: { wanted: true, running: true }, reconcilers: { binance: { wanted: true, running: true }, okx__a2: { wanted: false, running: false } } } };
  const lens = trAcctLens(r, "okx__a2"), whole = trExecState({ report: r, alive: true }), one = trExecState({ report: lens, alive: true });
  const sp = cutF(src, "trStateParts"), hb = cutF(src, "trHeadBtn");
  const never = trAcctLens(Object.assign({}, r, { trade_accounts: [r.trade_accounts[0], Object.assign({}, r.trade_accounts[1], { heartbeat_at: null })] }), "okx__a2");
  const old = trAcctLens(Object.assign({}, r, { trade_accounts: [r.trade_accounts[0], { id: "okx__a2", bound: true, halt: {} }] }), "okx__a2");
  ok("S6 帳戶視圖的心跳照帳戶自己的(從沒跑過是 null,不退回整機的「剛剛」→ 句子用 macct.diedNoT);舊回報沒這個鍵才退回整機",
    lens.reconciler.heartbeat_at === 900 && never.reconciler.heartbeat_at === null && old.reconciler.heartbeat_at === 1000);
  ok("看 down 帳戶(別支在跑、它的對帳器沒起來;心跳檔還在):整機 running;帳戶視圖是 dead＋died(真的沒在下單,不是 Blave 重開過、不是已暫停)",
    whole === "running" && one === "dead" && trDeadKind(lens) === "died" && trRestartKind(lens) === null, [whole, one, trDeadKind(lens)]);
  ok("…帳戶視圖的句子用 macct.died;原因句的 {btn}(trHeadBtn)在帳戶視圖一律是 tr.start,同那個帳戶的主鈕",
    /t\(r\.__acct \? \(rec\.heartbeat_at \? "macct\.died" : "macct\.diedNoT"\) : zS \? "tr\.diedZ" : "tr\.died", \{ t:/.test(sp) && /if \(r\.__acct\) return \{ zg, key: "tr\.start" \};/.test(hb) && hb.indexOf("if (r.__acct)") < hb.indexOf('"tr.start" };')); }
// ── 帳戶動作的送出(真的跑 trAcctDo、帳戶範圍的暫停框、啟動框、改名)──
{ const sent = [], tracked = [], boxes = [];
  const T = { env: "local", sig: {}, open: true, view: "tr", cx: {} }, res = { v: { ok: true } }, REP = { v: { trade_accounts: [{ id: "binance", name: "主", bound: true, halt: {} }, { id: "okx__a2", name: "副", bound: true, halt: {} }], can_flatten: true } };
  const env = { trHlOutKey, trVenueIds, TR: T, trSend: async (S, cmd, args) => { sent.push([cmd, args]); return res.v; }, trackEvent: (e, p) => tracked.push([e, p]), confirmBox: (o) => boxes.push(o),
    trPaintSet() {}, trPaint() {}, trPollSoon() {}, trReport: () => REP.v, t: globalThis.t, trAcctRefuse, TR_ACCT_REFUSE_KEY, TR_ACCT_MAX, trAcctName, trAcctVenue, trAcctList,
    trVenueLabel: (v) => v, trSendError: () => "GENERIC", trAcctNameClean, trTidyZh: (x) => x, trPadLatin: (x) => x, CX_VENUES: { okx: {} },
    trHaltSnap: () => ({ was: false }), trHaltFreeze: () => false, trIsPaper: () => false, trStartPending: () => false, trackFeature() {}, trCloudBox: (o) => o, trNoAmounts: () => false,
    trStopAfterStartLead: () => null, trRestartUnconfirmed: () => false, trExStopSay, LANG: "zh", trRun: (...a) => { env.ran = a; }, trAcctStateHere, trMulti, trHeldPartial, trHeldPartialText: () => "HELD", askStart: null, trAskStart: (...a) => { env.askStart = a; }, TR_CONFIRM_MS: 60000, TR_CONFIRM_CLOUD_MS: 240000, trKindOf: (r) => (r && r.kind) || "rejected" };
  const F = new Function(...Object.keys(env), ["trNotOwner", "trOwnerEp", "trOwnPausedMark", "trOver", "trStopsSaid", "trWholeOff", "trStartSeq", "trCloseSaid", "trAcctIn", "trAcctGone", "trCfgUnread", "trCloseMissed", "trCloseNot", "trAcctRefuseText", "trAcctSay", "trAcctNote", "trAcctSaySet", "trAcctDo", "trAcctRename", "trDeaf", "trWholeSt", "trStopOut", "trStopCut", "trAskStop", "trFreezeLead", "trStopAllLines", "trAcctStart", "trSlot", "trSlotSet", "trPendHere"].map((n) => (n === "trAcctDo" ? "async " : "") + cutF(src, n)).join("\n")
    + "; return { trAcctDo, trAcctRename, trAskStop, trAcctStart };")(...Object.values(env));
  const A = { id: "okx__a2", name: "副", venue: "okx" };
  PENDING.push((async () => {
    { const say = () => (T.acctErrs || {}).okx__a2 || null; F.trAcctRename(A, { value: "主" }); const a = !!say(); F.trAcctRename(A, { value: "副" }); const b = say(); T.acctErrs = { okx__a2: { text: "PAUSE", want: "halted" } }; F.trAcctRename(A, { value: "" }); const c = say();
      ok("撞名提示:放棄改名就收掉;暫停沒送到那種不因此收掉", a && b === null && c && c.text === "PAUSE", [a, b, c]); T.acctErrs = {}; }
    const inp = { value: "  新\u0007名 " }; F.trAcctRename(A, inp); await new Promise((r) => setTimeout(r, 0));
    const inp2 = { value: " 副 " }; F.trAcctRename(A, inp2); const inp3 = { value: "主" }; F.trAcctRename(A, inp3);
    ok("改名送 account_rename(名字清過);沒變不送、輸入格還原;跟別的帳戶同名(不分大小寫)擋下、錯誤句掛那一列(設計稽核 M11)",
      J(sent[0]) === J(["account_rename", { account: "okx__a2", name: "新名" }]) && inp.value === "新名" && inp2.value === "副" && inp3.value === "副"
      && sent.filter((x) => x[0] === "account_rename").length === 1 && J(T.acctErrs) === J({ okx__a2: { text: "macct.dupName", want: null } }));
    F.trAskStop(null, A); const b = boxes[0];
    ok("帳戶暫停框沿用 trAskStop(設計稽核 M1):標題帶名字、一般那句拆兩段、主鈕〔暫停下單〕、平倉在 alt(描邊紅);不寫「其他帳戶照常下單」",
      b.title === 'macct.pauseTitle{"name":"副"}' && J(b.lines) === J(["macct.stopLead", 'macct.stopNamed{"name":"副"}', "tr.closeAllWarn2"]) && b.ok === "tr.stopKeep" && b.alt.danger === true && !b.choices);
    b.onOk(); await new Promise((r) => setTimeout(r, 0)); b.alt.onOk(); await new Promise((r) => setTimeout(r, 0));
    ok("…主鈕送 halt {account, reason}、alt 送 close_all {account};按下那一刻就記 macct_pause l_n／l_y", J(sent.slice(1, 3)) === J([["halt", { account: "okx__a2", reason: "desktop ui" }], ["close_all", { account: "okx__a2" }]])
      && J(tracked) === J([["macct_pause", { close: "l_n" }], ["macct_pause", { close: "l_y" }]]));
    { const n0 = boxes.length, self = Object.assign({}, REP.v, { self_ledger: true });
      REP.v = self; F.trAskStop(null); const w1 = boxes[n0];
      REP.v = Object.assign({}, self, { trade_accounts: undefined }); F.trAskStop(null); const w0 = boxes[n0 + 1];
      REP.v = Object.assign({}, self, { can_flatten: false }); env.trHaltFreeze = () => true;
      const F2 = new Function(...Object.keys(env), ["trDeaf", "trWholeSt", "trStopOut", "trStopCut", "trAskStop", "trFreezeLead", "trStopAllLines", "trSlot", "trPendHere"].map((n) => cutF(src, n)).join("\n") + "; return { trAskStop };")(...Object.values(env));
      F2.trAskStop(null); const wf = boxes[n0 + 2];
      // 凍結的第一段接停損單那句:整台算每個連著的帳戶,帳戶框只算那一個
      const at = (l, acct) => { REP.v = Object.assign({}, self, { trade_accounts: l.map((id) => ({ id, name: id, bound: true, halt: {} })) }); F2.trAskStop(null, acct); return boxes[boxes.length - 1].lines; };
      const two = ["hyperliquid", "okx__a2"], L = "tr.stopChoiceSelfFreeze", got = [at(two), at(two, { id: "hyperliquid", name: "H" }), at(two, A), at(["sinopac"])];
      ok("凍結的暫停框:Hyperliquid＋OKX 整台用混合那句、看 Hyperliquid 帳戶用它自己那句、看 OKX 用原本那句、只有台灣期貨不接",
        J(got.map((x) => x[0])) === J([L + "tr.head.stopTipHlMix", L + "tr.head.stopTipHl", L + "tr.head.stopTip", L]) && got[1][1] === L + "2", got);
      env.trHaltFreeze = () => false; REP.v = self;
      ok("整機暫停框(多帳戶、只平自己那組):「暫停並關閉部位」講所有帳戶(canon confirm-modal;= 網頁 allSelf);單帳戶照舊一句;凍結又平不了倉時不出第二句",
        J(w1.lines) === J(["macct.stopLead", "macct.stopAllSelf2", "tr.closeAllWarn2"]) && w1.title === "macct.stopAllTitle" && w1.ok === "tr.stopKeep"
        && J(w0.lines) === J(["tr.stopChoiceSelf", "tr.closeAllWarn2"]) && J(wf.lines) === J(["tr.stopChoiceSelfFreezetr.head.stopTip", "tr.closeAllWarn2"]), [w1.lines, w0.lines, wf.lines]);
      boxes.length = n0; }
    F.trAcctStart("OPENER", A);
    // 框本身(計畫句、補齊單、按下時重算、送 resume／resume_wait {accounts}、被 hold 補 restart_reconciler)在 check_shell_start_box.js 跑真的 trAskStart
    ok("啟動這個帳戶沿用整機啟動框(設計稽核 M2):trAskStart 帶帳戶範圍 { id, name },不另開簡化框", J(env.askStart) === J(["OPENER", false, false, null, false, null, null, { id: "okx__a2", name: "副" }]) && boxes.length === 1);
    res.v = { ok: false, kind: "rejected", error: "ValueError: UNBIND_BUSY: binance is disconnecting" }; tracked.length = 0;
    await F.trAcctDo(A, "credentials_remove", { account: "okx__a2" }, () => tracked.push("after"));
    ok("被拒:錯誤句掛在那一列(點名的帳戶用清單上的名字),不記成功事件", J(T.acctErrs) === J({ okx__a2: { text: 'macct.rej.unbindBusy{"name":"主","n":5,"venue":"binance","btn":"tr.start"}', want: null } }) && tracked.length === 0 && T.acctBusy === null);
    res.v = { ok: false, kind: "rejected", error: "ValueError: SAME_ACCOUNT: this exchange account is already here" }; await F.trAcctDo(A, "credentials", {});
    ok("拒收句的 other 只認清單裡真的有的 id(SAME_ACCOUNT: this… 不點名「this」,程式稽核 P3)", T.acctErrs.okx__a2.text === "macct.rej.sameNoName");
    res.v = { ok: false, error: "TIMEOUT" }; await F.trAcctDo(A, "halt", { account: "okx__a2" });
    ok("沒送到:照一般失敗句(停單那一組)", T.acctErrs.okx__a2.text === "GENERIC");
    // 雲端帶帳戶的指令被 api accounts.gate 擋下:用真的 cloudcmd(createCloudCmd.send ← 400 {error_code: BAD_COMMAND, error: <碼>})產出的回應
    const CCM = require(path.join(__dirname, "..", "shell", "cloudcmd.js"));
    const gated = async (code, cmd, args, secrets) => CCM.createCloudCmd({ apiBase: "https://x", now: () => 1e12, getCreds: () => ({ token: "t".repeat(40), appSecret: "s".repeat(40) }), setTimer: (fn) => { fn(); return 0; },
      post: async (u) => (u.indexOf("/ack") >= 0 ? { status: 200, body: { status: "pending" } } : { status: 400, body: { error_code: "BAD_COMMAND", error: code } }) }).send(cmd, args, secrets || null);
    res.v = await gated("MULTI_ACCOUNT_UNAVAILABLE", "halt", { account: "okx__a2" }); await F.trAcctDo(A, "halt", { account: "okx__a2" });
    const unav = T.acctErrs.okx__a2.text, cx = CCM.interpretConnect(await gated("ACCOUNT_LIMIT", "credentials", { venue: "okx", account: "okx__a2" }, { OKX_API_KEY: "k".repeat(20) }), {});
    const other = await gated("bad account", "halt", { account: "okx__a2" });
    ok("雲端被 api accounts.gate 擋下(真的 cloudcmd 串):帶 refused,暫停不是新增帳戶 → 列上講帳戶狀態剛變了(macct.changed),不講「沒送到、再按一次」;連接框那條 detail.refused 照帶;別的 400 原因不帶",
      res.v.refused === "MULTI_ACCOUNT_UNAVAILABLE" && unav === "macct.changed" && cx.code === "UNDELIVERED" && cx.detail.refused === "ACCOUNT_LIMIT" && trAcctRefuse(cx.detail.refused).code === "ACCOUNT_LIMIT"
      && !("refused" in other) && /const acctWhy = CXF\.res\.detail \? CXF\.res\.detail\.refused \|\| CXF\.res\.detail\.error : "";/.test(cutF(src, "cxConnectCloud")), [res.v, unav, cx]);
  })().catch((e) => ok("帳戶動作測試沒丟例外 " + e.stack, false)));
}
ok("帳戶視圖的金額存失敗也走帳戶拒收句(trErrText 帶帳戶)", /ck \? t\(ck\) : trErrText\(S, poA, res, "save"\)/.test(cutF(src, "trCfOpen")));
{ const ub = cutF(src, "trUbKeep"), uc = cutF(src, "trUbClose"), un = cutF(src, "trUnbind");
  ok("帳戶解除沿用 trUnbind(設計稽核 M3、程式稽核 P1-4):帳戶 id 進來時標題換 macct.ubAsk*／namedTitle、沒部位用 macct.ubX0;多帳戶一律送帶 account 的 credentials_remove／close_then_unbind(含券商、雲端;P2-4、P2-8),clear_book 照 unbind_clears_book;成功記 macct_removed",
    /function trUnbind\(opener, acctId, refused\)/.test(src) && /macct\.ubAsk1/.test(un) && /t\("macct\.ubX0", \{ name: an \}\)/.test(un) && /named\(trUbTitle\("tr\.ub\.closedTitle", p\.n\)\)/.test(un)
    && /const multi = trMulti\(trReport\(\)\), acctArgs = \{ account: id, \.\.\.clear \};/.test(ub) && /const res = multi \? \(cloud \? await trSend\(S, "credentials_remove", acctArgs, null, undefined, own\) : await S\.api\.tradeSend\("credentials_remove", acctArgs\)\)/.test(ub)
    && /if \(multi\) trackEvent\("macct_removed", \{ close: cloud \? "c_n" : "l_n" \}\);/.test(ub) && /\.\.\.\(multi \? \{ account: id \} : \{ env: trEnvNames\(id\) \}\)/.test(uc)
    && /if \(multi && res && res\.ok && !retry\) trackEvent\("macct_removed", \{ close: cloud \? "c_y" : "l_y" \}\);/.test(uc)
    && /function trAcctUnbind\(opener, a\) \{ trUnbind\(opener, a\.id\); \}/.test(src) && /function trAcctPause\(opener, a\) \{ trLensRun\(\{ id: a\.id, name: a\.name \}, \(\) => trAskStop\(opener, a\), \(\) => \{\}\); \}/.test(src)); }

// ── 新增框／換金鑰框(真的跑 trAcctKeyOpen 的 onOk)與策略組合頁的帳戶選單 ──
{ const mk = (tag) => ({ tag, className: "", kids: [], value: "", hidden: false, attrs: {}, parentNode: null, textContent: "", appendChild(c) { c.parentNode = this; this.kids.push(c); return c; },
    append(...c) { c.forEach((x) => { if (x && typeof x === "object") x.parentNode = this; this.kids.push(x); }); }, setAttribute(k, v) { this.attrs[k] = v; }, addEventListener() {} });
  const calls = [], tracked = [], boxes = [], T = { env: "local", sig: {}, acctBusy: null, view: "tr", edits: { x: 1 }, raw: {}, picked: null }, reply = { v: null };
  const env = { TR: T, document: { createElement: mk }, trEl: (tag, cls, text) => { const n = mk(tag); n.className = cls || ""; if (text != null) n.textContent = text; return n; },
    CX_LOCAL_REAL: ["binance", "okx"], CX_VENUES: { binance: { label: "Binance" }, okx: { label: "OKX", pass: true } }, cxVenueOpen: () => true, t: globalThis.t,
    confirmBox: (o) => boxes.push(o), delOkBusy() {}, delClose: () => calls.push("close"), BINANCE: "binance", trAcctKeyFail: (r) => "REFUSE:" + (r && r.detail && r.detail.error), srSay() {}, trPollSoon() {}, trPaint() {}, trackEvent: (e, p) => tracked.push([e, p]),
    poOpen: () => { calls.push("poOpen"); T.view = "po"; }, psOpen: () => calls.push("psOpen"), $: () => ({ hidden: true }), trAcctNameClean, TR_ACCT_ID_RE,
    trAcctRefuseText: (r) => "REFUSE:" + (r && r.detail && r.detail.error), trAcctRefuseTrack: (r) => tracked.push(["refused", r && r.detail && r.detail.error]),
    window: { blave: { acctAdd: async (a) => { calls.push(["acctAdd", a]); return reply.v; } } }, setTimeout: (f) => f() };
  // 設計稽核 M8:新增／換金鑰改開連接框的帳戶模式(cxModalOpen 的 acct);送出在 cxConnectAcct(本機)／cxConnectCloud(雲端),成功接 cxAcctDone
  const opened = [], K = new Function("cxModalOpen", cutF(src, "trAcctKeyOpen") + "; return trAcctKeyOpen;")((...a) => opened.push(a));
  K("OP", null); K("OP2", { id: "okx__a2", name: "副", venue: "okx" });
  ok("trAcctKeyOpen 開連接框的帳戶模式:新增不預選交易所({kind:add});換金鑰帶那一家與那個帳戶({kind:rekey,a})",
    J(opened[0]) === J(["OP", null, null, { kind: "add" }]) && opened[1][0] === "OP2" && opened[1][1] === "okx" && opened[1][3].kind === "rekey" && opened[1][3].a.id === "okx__a2", opened);
  const AM = new Function("TR_ACCT_ID_RE", "trAcctVenue", "CX_VENUES", "cxVenueOpen", cutF(src, "cxAcctMode") + "; return cxAcctMode;")(TR_ACCT_ID_RE, trAcctVenue, { okx: {}, binance: {} }, () => true);
  ok("cxAcctMode:只收 add 與合規的 rekey(id 合規、那一家是連接框連得了的加密交易所);其餘 null(不開帳戶模式)",
    J(AM({ kind: "add", junk: 1 })) === J({ kind: "add" }) && J(AM({ kind: "rekey", a: { id: "okx__a2", name: "副", x: 1 } })) === J({ kind: "rekey", a: { id: "okx__a2", name: "副" } })
    && AM({ kind: "rekey", a: { id: "BAD id" } }) === null && AM({ kind: "rekey", a: { id: "sinopac" } }) === null && AM({ kind: "rekey" }) === null && AM(null) === null && AM({ kind: "x" }) === null);
  const KD = new Function("CAPITAL", cutF(src, "cxAcctKind") + "; return cxAcctKind;")("capital");
  ok("macct_added 的 kind 照視角與交易所類別(= api desktop_telemetry l_crypto／l_txf／c_crypto／c_txf),不寫死",
    KD("local", "okx") === "l_crypto" && KD("cloud", "binance") === "c_crypto" && KD("local", "sinopac") === "l_txf" && KD("cloud", "capital") === "c_txf" && !/kind: "l_crypto"/.test(src));
  const cxSrc = "async " + cutF(src, "cxConnectAcct") + "\n" + cutF(src, "trAcctSaySet") + "\n" + cutF(src, "cxAcctDone") + "\nfunction trScopeSave() {}\n" + cutF(src, "cxAcctGo") + "\nasync " + cutF(src, "cxConnectCloud");
  const mkEnv = (cloud) => {
    const E = { calls: [], tracked: [], said: [], CXF: { env: "local", venue: "okx", apiKey: "k-1", secret: "s-1", passphrase: "p", acct: { kind: "add" }, acctName: " 主力\t2 ", lockUntil: 0, kc: null, res: null }, scrim: { hidden: false } };
    E.L = { cx: {}, sig: {}, acctBusy: null, view: "tr", edits: { x: 1 }, raw: {}, picked: null }; E.C = { cx: {}, sig: {}, acctBusy: null, view: "tr", edits: {}, raw: {}, picked: null, st: {} };
    E.TRB = { local: E.L, cloud: E.C }; E.reply = []; E.TRref = { v: cloud ? E.C : E.L }; if (cloud) E.CXF.env = "cloud";
    const g = { CXF: E.CXF, TR_BAGS: E.TRB, BINANCE: "binance", PAPER: "paper", LANG: "zh", $: (id) => (id === "cx-scrim" ? E.scrim : { focus() {}, hidden: true }), cxModalPaint() {}, cxForget: () => { E.CXF.apiKey = E.CXF.secret = E.CXF.passphrase = ""; },
      trAcctNameClean, TR_ACCT_ID_RE, srSay: (x) => E.said.push(x), trAcctKeyFail: (r) => "FAIL:" + ((r && r.detail && r.detail.error) || (r && r.code)), trAcctRefuseTrack: (r) => E.tracked.push(["refused", (r && r.detail && r.detail.error) || (r && r.error)]),
      cxRefusedTrack: (env, r) => E.tracked.push(["cx_refused", env, r && r.code]), trAcctRefuse, trAcctRefuseText: (r) => "REFUSE:" + (r.error || (r.detail && r.detail.error)),
      cxModalClose: (c) => { E.calls.push(["close", c]); E.CXF.acct = null; }, trPollSoon() {}, trPaint() {}, trackEvent: (e, p) => E.tracked.push([e, p]), trackFeature() {}, t: globalThis.t,
      poOpen: () => { E.calls.push("poOpen"); E.TRref.v.view = "po"; }, psOpen: () => E.calls.push("psOpen"), setTimeout: (f) => f(), cxAcctKind: KD,
      envCloudKind: () => "running", kcReady: (kc) => !!kc && /^\d{6}$/.test(kc.code || ""), kcNext: () => null, kcSay: () => "", kcFocus() {}, cxChkText: (r) => "CHK:" + r.code, CX_BAD_FIELD: {},
      ENV: { burst: 0 }, trBurstBump: () => 0, TR_BURST_MS: 1, TR_BURST_MAX_MS: 1, trVenueLabel: (v) => v, cxLost: () => false, trOvDrop() {}, cxMaySave: () => false,   // 真的跑:check_shell_ov_total.js
      window: { blave: { acctAdd: async (a) => { E.calls.push(["acctAdd", a]); return E.reply.shift(); }, cloudConnect: async (a) => { E.calls.push(["cloudConnect", a]); return E.reply.shift(); } } } };
    Object.defineProperty(g, "TR", { get: () => E.TRref.v, enumerable: true });
    const names = Object.keys(g); E.F = new Function(...names, cxSrc + "; return { cxConnectAcct, cxAcctDone, cxConnectCloud };")(...names.map((k) => g[k]));
    return E;
  };
  PENDING.push((async () => {
    let E = mkEnv();
    E.reply.push({ ok: false, code: "SEND_FAILED", detail: { error: "ValueError: SAME_ACCOUNT: okx__a2" } }); await E.F.cxConnectAcct();
    ok("帳戶模式、這台電腦(cxConnectAcct):送 acctAdd 帶 account new＋清過的名字;被拒框不關、錯誤句寫框底(帳戶那組句子)、記 macct_refused,金鑰留著可改",
      J(E.calls[0]) === J(["acctAdd", { venue: "okx", apiKey: "k-1", secret: "s-1", passphrase: "p", account: "new", name: "主力2" }]) && !E.calls.some((c) => c[0] === "close")
      && E.L.cx.err === "FAIL:ValueError: SAME_ACCOUNT: okx__a2" && E.tracked[0][0] === "refused" && E.CXF.apiKey === "k-1" && E.L.cx.busy === false && E.L.acctBusy === null, [E.calls, E.L.cx, E.tracked]);
    E.reply.push({ ok: true, account: "okx__a3" }); await E.F.cxConnectAcct();
    ok("…新增成功:清金鑰、關框、記 macct_added l_crypto、策略組合與自動下單的範圍都切到新帳戶、跳策略組合並自動開〔選擇策略〕(裁 7B)",
      E.CXF.apiKey === "" && E.calls.some((c) => c[0] === "close" && c[1] === true) && J(E.tracked[1]) === J(["macct_added", { kind: "l_crypto" }]) && E.L.poAcct === "okx__a3" && E.L.poNew === "okx__a3" && E.L.scope === "okx__a3"
      && J(E.L.edits) === "{}" && E.calls.indexOf("psOpen") > E.calls.indexOf("poOpen"), [E.calls, E.tracked]);
    E = mkEnv(); E.CXF.acct = { kind: "rekey", a: { id: "okx__a2", name: "副" } }; E.reply.push({ ok: true, account: "okx__a2" }); await E.F.cxConnectAcct();
    ok("…換金鑰:送 account＝那個帳戶 id、不帶名字;成功講一句,不記 macct_added、不跳頁",
      J(E.calls[0]) === J(["acctAdd", { venue: "okx", apiKey: "k-1", secret: "s-1", passphrase: "p", account: "okx__a2", name: undefined }]) && !E.tracked.length && !E.calls.includes("poOpen") && /macct\.rekeyed/.test(E.said[0]), [E.calls, E.said]);
    E = mkEnv(); E.reply.push({ ok: true, account: "okx__a3" }); const p0 = E.F.cxConnectAcct(); E.CXF.acct = { kind: "rekey", a: { id: "okx__a2" } }; await p0;
    ok("…等主行程的時候帳戶模式換了(關框又開成別的帳戶):結果不上畫面、不記、不跳頁", !E.tracked.length && !E.calls.includes("poOpen") && !E.calls.some((c) => c[0] === "close"));
    E = mkEnv(); E.reply.push({ ok: true }); await E.F.cxConnectAcct();
    ok("…機器沒回帳戶 id(舊 lib):清單底講「正在新增帳戶」,不猜 id、不跳頁", E.L.acctErrs && (E.L.acctErrs[""] || {}).text === "macct.adding" && !E.calls.includes("poOpen"));
    // 雲端:驗證碼前後兩趟都帶同一個 account 與名字;成功接 cxAcctDone(c_crypto)
    E = mkEnv(true); E.CXF.venue = "binance"; E.CXF.kc = { code: "123456" };
    E.reply.push({ ok: false, code: "KEY_CHANGE_CODE_EXPIRED", detail: {} }, { ok: true, code: "OK", account: "binance__a2" }); await E.F.cxConnectCloud();
    const cc = E.calls.filter((c) => c[0] === "cloudConnect").map((c) => c[1]);
    ok("帳戶模式、雲端(cxConnectCloud):驗證碼那一趟與碼過期重送那一趟都帶 account new＋名字(第二趟不帶碼);成功記 macct_added c_crypto、跳策略組合",
      cc.length === 2 && cc.every((a) => a.account === "new" && a.name === "主力2" && a.venue === "binance") && cc[0].keyChangeCode === "123456" && cc[1].keyChangeCode === undefined
      && J(E.tracked[0]) === J(["macct_added", { kind: "c_crypto" }]) && E.C.poAcct === "binance__a2" && E.calls.includes("psOpen"), [cc, E.tracked, E.C.poAcct, E.calls.filter((c) => typeof c === "string")]);
    E = mkEnv(true); E.CXF.acct = { kind: "rekey", a: { id: "okx__a2", name: "副" } };
    E.reply.push({ ok: false, code: "REJECTED", detail: { error: "ValueError: ACCOUNT_LIMIT: 5" } }); await E.F.cxConnectCloud();
    const c2 = E.calls.filter((c) => c[0] === "cloudConnect").map((c) => c[1]);
    ok("…雲端換金鑰:帶 account＝那個帳戶 id、不帶名字;帳戶類拒收照帳戶那組句子寫框底、框不關",
      c2.length === 1 && c2[0].account === "okx__a2" && !("name" in c2[0]) && E.C.cx.err === "REFUSE:ValueError: ACCOUNT_LIMIT: 5" && !E.calls.some((c) => c[0] === "close") && E.CXF.res === null, [c2, E.C.cx]);
    // 金鑰檢查擋下的(REJECTED／LIB_BROKEN 帶著交易所或讀帳程式的原因)不換成帳戶那組的通用句:跟單帳戶同一句,結果留在框裡
    for (const [kind, why, want] of [["rekey", "REJECTED: [order_reject:key_permission] OKX 50101", ["cx_refused", "cloud", "REJECTED"]], ["rekey", "LIB_BROKEN: account_okx", ["cx_refused", "cloud", "REJECTED"]],
      ["add", "REJECTED: OKX 50101", ["refused", "ValueError: REJECTED: OKX 50101"]]]) {
      E = mkEnv(true); E.CXF.acct = kind === "add" ? { kind } : { kind, a: { id: "okx__a2", name: "副" } };
      E.reply.push({ ok: false, code: "REJECTED", detail: { error: "ValueError: " + why } }); await E.F.cxConnectCloud();
      ok("…雲端" + (kind === "add" ? "新增" : "換金鑰") + "被金鑰檢查擋下(" + why.split(":")[0] + "):照連接框那句講、記一則、框不關",
        !E.C.cx.err && E.CXF.res && E.CXF.res.detail.error === "ValueError: " + why && J(E.said) === J(["CHK:REJECTED"]) && J(E.tracked) === J([want]) && !E.calls.some((c) => c[0] === "close"), [E.C.cx, E.said, E.tracked]);
    }
    E = mkEnv(true); E.CXF.acct = null; E.reply.push({ ok: false, code: "REJECTED", detail: { error: "x" } }); await E.F.cxConnectCloud();
    const c3 = E.calls.filter((c) => c[0] === "cloudConnect").map((c) => c[1]);
    ok("…一般連接(沒有帳戶模式):不帶 account／name(單帳戶的封包跟以前一樣)", c3.length === 1 && !("account" in c3[0]) && !("name" in c3[0]), c3);
    E = mkEnv(true); E.reply.push({ ok: true, account: "binance__a2" }); const p1 = E.F.cxConnectCloud(); E.CXF.acct = { kind: "rekey", a: { id: "okx__a2" } }; await p1;
    ok("…雲端等回條的時候帳戶模式換了:結果不上畫面、不記、不跳頁", !E.tracked.length && !E.calls.includes("poOpen") && !E.calls.some((c) => c[0] === "close"));
    E = mkEnv(true); E.CXF.venue = "paper"; await E.F.cxConnectCloud();
    ok("…帳戶模式選到模擬:不送、也不留在送出中(早退排在 busy 之前)", !E.calls.length && E.C.cx.busy !== true);
  })().catch((e) => ok("帳戶模式測試沒丟例外 " + e.stack, false)));
  { const open = cutF(src, "cxModalOpen"), close = cutF(src, "cxModalClose"), tiles = cutF(src, "cxTiles"), paint = cutF(src, "cxModalPaint"), conn = cutF(src, "cxConnect"), paper = cutF(src, "cxPaperGo");
    ok("帳戶模式帶了卻不合規(cxAcctMode 回 null):框不開,不落回一般模式", /if \(acct != null && !cxAcctMode\(acct\)\) return;/.test(open) && open.indexOf("cxAcctMode(acct)) return;") < open.indexOf("CXW.cb ="));
    ok("連接框的帳戶模式接線:每次開框都重設(CXF.acct = cxAcctMode(acct))、換金鑰鎖在那一家;關框清掉;新增的台灣期貨組走 cxAddTwTiles、框腳沒有模擬;本機帳戶模式一律走 cxConnectAcct(不走舊形狀 credentials)",
      /CXF\.acct = cxAcctMode\(acct\); CXF\.acctName = "";/.test(open) && /if \(CXF\.acct\) \{ CXF\.bound = CXF\.acct\.kind === "rekey"; CXF\.paperBound = false;/.test(open)
      && /CXF\.acct = null; CXF\.acctName = "";/.test(close) && /const tw = CXF\.acct \? cxAddTwTiles\(/.test(tiles) && /pb\.hidden = [^;]*\|\| !!CXF\.acct;/.test(paint)
      && /if \(CXF\.acct\) return CXF\.venue === PAPER \? undefined : cxConnectAcct\(\);/.test(conn) && conn.indexOf("cxConnectAcct()") < conn.indexOf("cxConnectBinance()") && /CXF\.kc \|\| CXF\.acct\) return;/.test(paper)); }
  { const CA = new Function("trMulti", "trAcctList", "trVenueIds", "TR_ACCT_MAX", cutF(src, "trAcctCanAddCloud") + "; return trAcctCanAddCloud;")(trMulti, trAcctList, (r) => Object.keys(r.venues || {}), 5);
    const one = { venues: { binance: {} } }, five = { trade_accounts: ["binance", "okx__a2", "okx__a3", "bybit__a4", "gateio__a5"].map((id) => ({ id })) };
    ok("雲端〔新增帳戶〕(trAcctCanAddCloud = 網頁 pfAcctCanAdd):api multi_account.can_add 為 true、主機在跑、帳戶數未到上限才出",
      CA(one, { multi_account: { can_add: true, max: 5 } }, "running") === true && CA(one, { multi_account: { can_add: false, max: 5 } }, "running") === false
      && CA(one, { multi_account: { can_add: true } }, "stopped") === false && CA(five, { multi_account: { can_add: true, max: 5 } }, "running") === false && CA(one, {}, "running") === false && CA(one, null, "running") === false); }
  { const cfa = cutF(main, "cloudConnectArgs"), D = require(path.join(__dirname, "..", "shell", "daemon.js"));
    const A = new Function("require", cfa + "; return cloudConnectArgs;")((m) => (m === "./daemon" ? D : require(m)));
    const cases = [[{ venue: "okx" }, {}], [{ venue: "okx", name: "x" }, null], [{ venue: "okx", account: "new", name: "主力" }, { venue: "okx", account: "new", name: "主力" }], [{ venue: "okx", account: "new" }, { venue: "okx", account: "new" }],
      [{ venue: "okx", account: "new", name: "a  b" }, null], [{ venue: "okx", account: "new", name: " a" }, null], [{ venue: "okx", account: "okx__a2" }, { venue: "okx", account: "okx__a2" }], [{ venue: "binance", account: "okx__a2" }, null],
      [{ venue: "okx", account: "okx__a2", name: "x" }, null], [{ venue: "paper", account: "new" }, null], [{ venue: "okx", account: "OKX" }, null], [{ venue: "okx", account: "../x" }, null], [null, null], [[], null]];
    const bad = cases.filter(([a, want]) => J(A(a)) !== J(want));
    const h = (() => { const i = main.indexOf('handle("cloud-connect"'); return main.slice(i, main.indexOf("}, cxDenied);", i)); })();
    ok("主行程 cloud-connect 自己驗帳戶參數(cloudConnectArgs = api _account_args_error):沒帶 = {}(舊呼叫照過);new 才帶名字、名字要已清過;換金鑰要同一家;模擬、壞 id 擋;id 與名字規則用 daemon.js 那份",
      !bad.length && h.indexOf("cloudConnectArgs(a)") >= 0 && h.indexOf("cloudConnectArgs(a)") < h.indexOf("connectSecrets") && /ownedSend\(owner\)\("credentials", args, built\.secrets/.test(h)
      && /D\.ACCT_ID_RE\.test\(a\.account\) && D\.acctVenue\(a\.account\) === venue/.test(cfa) && /D\.acctNameOk\(a\.name\)/.test(cfa) && !/\[a-z0-9\]\{2,20\}\(\?:__a/.test(main)
      && /account: a && a\.account, name: a && a\.name \}\),/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8")), bad); }
  const tg = cutF(src, "trPaintAcctTrig"), ms = cutF(src, "trAcctMenuShow");
  ok("N4 策略組合頁沒有第二個帳戶選單(頁頭 select 拿掉);頂列觸發器在策略組合頁寫看著的帳戶、選單不列「全部帳戶」(= 網頁 pfAcctTrigger(false)),選了走 trSetScope(換 poAcct、有草稿先問、macct_scope)",
    !/poAcctPick|poAcctSwitch|"po-acct"/.test(src) && /lost = po && trPoUnread\(TR, r\), a = lost \? \{ id: TR\.poSeen\.id, name: TR\.poSeen\.name, venue: trAcctVenue\(TR\.poSeen\.id\) \} : po \? list\.find\(\(x\) => x\.id === trPoAcct\(r\)\) \|\| null : trScopeAcct\(r\)/.test(tg)
    && /if \(!po\) \{ item\(t\("macct\.all"\)/.test(ms) && /\(\) => trSetScope\(a\.id\), a\.venue\)/.test(ms)
    && /trackEvent\("macct_scope", \{ to: S\.env === "cloud" \? \(id \? "c_one" : "c_all"\) : \(id \? "l_one" : "l_all"\) \}\)/.test(cutF(src, "trSetScope")));
  ok("〔新增帳戶〕:這台電腦 trAcctCanAddLocal＋api 名單,雲端視角照 multi_account(trAcctCanAddCloud)", /return TR\.env === "local" && trAcctCanAddLocal\(r, trAcctApiOk\(\)\);/.test(cutF(src, "trAcctCanAdd"))
    && /if \(TR\.env === "cloud"\) return trAcctCanAddCloud\(r, TR\.st && TR\.st\.cloud, envCloudKind\(TR\.st\)\);/.test(cutF(src, "trAcctCanAdd"))
    && !/MACCT_CLOUD_ADD/.test(src)   // 雲端存 allocations 接好(F 第八刀)才拿掉這道
    && /TR_ACCT_API\.ok = b \? b\.can_add_local === true : null;/.test(src));
  ok("版型選 list(設計稽核 12-19 §3),只限這台電腦", /const MACCT_SET_LAYOUT = "list";/.test(src)); }

// ── 主行程 acct-add 與 binance_link 的 extra ──
{ const main2 = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), pre = fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8");
  const h = /handle\("acct-add", async \(_e, a\) => \{([\s\S]*?)\n  \}, \{ ok: false, code: "NOT_ALLOWED", detail: \{\} \}\);/.exec(main2);
  ok("main.js acct-add:擋 paper 與壞 account;new 才帶 name;Binance 走 binance_link.connect(extra),其他家走 connectSecrets → sendTrustedCreds(extra);回帳戶 id",
    !!h && /a\.venue === "paper"\) return \{ ok: false, code: "BAD_ARGS"/.test(h[1]) && /account === "new" && typeof a\.name === "string" && a\.name \? \{ name: a\.name \} : \{\}/.test(h[1])
    && /binanceLink\(\)\.connect\([^\n]*, extra\)/.test(h[1]) && /sendTrustedCreds\(built\.secrets, extra\)/.test(h[1]) && /out\.account = /.test(h[1])
    && /acctAdd: \(a\) => ipcRenderer\.invoke\("acct-add",/.test(pre)); }
PENDING.push((async () => {
  const sent = [], states = [];
  const L = require("../shell/binance_link.js").createBinanceLink({ http: async () => ({ status: 200, body: {} }), myIp: async () => ({ status: 200, body: { ip: "1.2.3.4" } }),
    send: async (env, extra) => { sent.push([Object.keys(env), extra]); return { ok: true, result: { account: "binance__a2" } }; }, readEnv: () => null,
    loadState: () => { throw new Error("none"); }, saveState: (o) => states.push(o), notify() {}, onChange() {} });
  const BC = require("../shell/binance_check.js"), realCheck = BC.check; BC.check = async () => ({ ok: true, code: "OK", detail: { spot: true, futures: true } });
  try {
    const r = await L.connect("A".repeat(64), "B".repeat(64), { venue: "binance", account: "new", name: "副" });
    ok("binance_link.connect(extra):照樣先查權限、送 trusted 時帶 extra、回帳戶 id;不動原本那個帳戶的重查基準(不寫 state)",
      r.ok === true && r.account === "binance__a2" && J(sent[0]) === J([["BINANCE_API_KEY", "BINANCE_SECRET_KEY"], { venue: "binance", account: "new", name: "副" }]) && states.length === 0, [r, sent, states]);
  } finally { BC.check = realCheck; }
})().catch((e) => ok("binance_link extra 測試沒丟例外 " + e.message, false)));

// ── 程式稽核 12-19:頁首與主行程(P1-2、P1-3、P2-7)──
{ const V = { binance: { credentials: true, pair: true, order: true, account: true } }, HB = Math.floor(Date.now() / 1000) - 900;
  const held = { venues: V, halt: {}, reconciler: { alive: false, heartbeat_at: HB }, trade_accounts: [{ id: "binance", bound: true, halt: {} }, { id: "okx__a2", bound: true, halt: {} }],
    daemon: { reconciler: { wanted: false, running: false }, reconcilers: { binance: { wanted: false, running: false }, okx__a2: { wanted: true, running: true } } } };
  ok("頁首 P1-2:原本那個帳戶被擋下(心跳檔還在、15 分鐘前)、加開帳戶在跑 → running(不是 Blave 重開過的已暫停)", trExecState({ alive: true, report: held }) === "running");
  const allp = JSON.parse(JSON.stringify(held)); allp.trade_accounts.forEach((a) => { a.halt = { halted: true, source: "web" }; });
  ok("頁首 P2-7:每個帳戶都各自暫停、對帳器照跑 → halted(不講執行中)", trExecState({ alive: true, report: allp }) === "halted" && trAllAcctsPaused(allp) && !trAllAcctsPaused(held));
  const ADDED = { credentials: true, pair: true, order: false, account: false }, only = { venues: { okx__a2: ADDED }, halt: {}, reconciler: { alive: true, heartbeat_at: HB }, trade_accounts: [{ id: "okx__a2", bound: true, halt: {} }], daemon: { reconcilers: { okx__a2: { running: true } } } };
  ok("P1-3 只剩加開帳戶:trHasAccount 照 trade_accounts 的 bound 算、頁首不落 noaccount", trHasAccount(only) && trExecState({ alive: true, report: only }) === "running" && !trHasAccount({ venues: { okx__a2: ADDED } }));
  const TT = require("../shell/traytext.js");
  ok("traytext recAny／addedBound:任一支在跑 true、全停 false、沒有 reconcilers null;加開帳戶綁著的交易所", TT.recAny(held) === true && (allp.daemon.reconcilers.okx__a2.running = false, TT.recAny(allp)) === false && TT.recAny({ daemon: {} }) === null
    && J(TT.addedBound(only)) === J(["okx"]) && J(TT.addedBound(held)) === J(["okx"]));
  const ln = TT.localLine({ alive: true, running: true, report: held }), lo = TT.localLine({ alive: true, running: true, report: only });
  ok("系統匣 localLine:原本那個帳戶被擋、加開帳戶在跑 → on;只剩加開帳戶 → 照它的交易所、on(不是 none)", ln.state === "on" && lo.state === "on" && lo.venue === "okx");
  const M = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
  const aw = new Function("TT", "venueReady", "AWAKE_START_MS", cutF(M, "awakeWanted") + "; return awakeWanted;")(TT, (v) => !!(v && v.credentials && v.pair && v.order && v.account), 60000);
  const tl = new Function("TT", "venueReady", "_tradeHost", "lastVenue", cutF(M, "tradeLive") + cutF(M, "tradeMaybeLive") + "; return { tradeLive, tradeMaybeLive };")(TT, (v) => !!(v && v.credentials && v.pair && v.order && v.account), null, "binance");
  ok("主行程 awakeWanted／tradeLive／tradeMaybeLive:原本那支停著、加開帳戶在跑 → 醒著、在下單(更新閘與結束確認照它擋);只剩加開帳戶也醒著",
    aw({ keepAwake: true, st: { alive: true, report: held }, now: Date.now() }) === true && aw({ keepAwake: true, st: { alive: true, report: only }, now: Date.now() }) === true
    && J(tl.tradeLive({ alive: true, running: true, report: held })) === J({ venue: "binance" }) && J(tl.tradeLive({ alive: true, running: true, report: only })) === J({ venue: "okx" })
    && !!tl.tradeMaybeLive({ alive: true, running: true, report: held })
    && !!tl.tradeMaybeLive({ alive: false, running: true, report: held }) /* 回報不新鮮(tradeLive 不算)、原本那支停著:加開帳戶在跑就不算沒在下單 */
    && aw({ keepAwake: true, st: { alive: true, report: allp }, now: Date.now() }) === false);
  // 每個帳戶都各自暫停(對帳器照跑)= 已暫停:主行程、系統匣、更新跟頁首同一個答案
  const own = (s1, s2) => { const r = JSON.parse(JSON.stringify(held)); [s1, s2].forEach((s, i) => { r.trade_accounts[i].halt = s ? { halted: true, source: s, at: "2026-12-29T0" + i + ":00:00" } : {}; }); return { alive: true, running: true, report: r }; };
  const both = own("web", "user"), one = own("web", null), auto = own("web", "reconciler"), line = (s) => TT.localLine(s).state, SCH = require("../shell/schedupdate.js").schedHeld;
  ok("每個帳戶都各自暫停 → 不算在下單、系統匣寫已暫停;只暫停一個照舊", !tl.tradeLive(both) && !tl.tradeMaybeLive(both) && line(both) === "paused" && !!tl.tradeLive(one) && line(one) === "on" && trExecState(both) === "halted" && trExecState(one) === "running");
  ok("…其中有自動停的 → 系統匣掛點、不自動重開;都是自己按的 → 不掛、不擋", TT.localAlert(auto, TT.localLine(auto)) === true && SCH(auto.report).autoHalt === true && TT.localAlert(both, TT.localLine(both)) === false && SCH(both.report).autoHalt === false && SCH(own(null, "reconciler").report).autoHalt === false);
  const recs = (m) => ({ alive: true, running: true, report: { ...held, daemon: { reconciler: { wanted: false, running: false }, reconcilers: m } } }), OFF = { wanted: false, running: false };
  ok("原本那支停著、加開的當掉了正要再起來 → 可能還在下單;兩支都停著 → 沒有", !!tl.tradeMaybeLive(recs({ binance: OFF, okx__a2: { wanted: true, running: false } })) && !tl.tradeMaybeLive(recs({ binance: OFF, okx__a2: OFF }))); }

// ── 程式稽核 12-19 其他 ──
ok("trHeldPartial:CODE 只收大寫代碼(小寫單字也拒,突變 #9)", trHeldPartial({ ok: true, result: "reconciler restarted; held: okx__a2 start_failed" }) === null);
const trAcctRefuseCode = new Function("trAcctRefuse", "trMacctShort", (/const TR_ACCT_KEY_CODE = [^;]*;/.exec(src) || [""])[0] + cutF(src, "trAcctRefuseCode") + "; return trAcctRefuseCode;")(trAcctRefuse, trMacctShort);
ok("新增被拒的 macct_refused 碼(程式稽核 P2-3):帳戶類照原句;連接檢查的碼照表歸類,表外 UNKNOWN",
  trAcctRefuseCode({ detail: { error: "ValueError: ACCOUNT_ID_UNREADABLE: x" } }) === "ID_UNREADABLE" && trAcctRefuseCode({ code: "TRADING_DISABLED" }) === "REJECTED"
  && trAcctRefuseCode({ code: "LIB_BROKEN", detail: { reason: "x" } }) === "LIB_BROKEN" && trAcctRefuseCode({ code: "NETWORK" }) === "UNKNOWN" && trAcctRefuseCode(null) === "UNKNOWN");
{ const kf = cutF(src, "trAcctKeyFail"), CXF = { venue: "binance", env: "cloud" }, seen = [];
  const f = new Function("trAcctRefuse", "trAcctRefuseText", "CXF", "cxChkText", kf + "; return trAcctKeyFail;")(trAcctRefuse, () => "ACCT", CXF, (r) => { seen.push([CXF.venue, CXF.env, r.code]); return "CHK:" + r.code; });
  ok("新增框的失敗句:帳戶類拒收照帳戶句;其他照單帳戶連接框那一套(cxChkText,交易所與本機視角換進去、用完換回),不落「指令沒有送到」",
    f({ detail: { error: "ValueError: SAME_ACCOUNT: okx__a2" } }, "okx") === "ACCT" && f({ ok: false, code: "TRADING_DISABLED", detail: {} }, "okx") === "CHK:TRADING_DISABLED"
    && J(seen) === J([["okx", "local", "TRADING_DISABLED"]]) && CXF.venue === "binance" && CXF.env === "cloud"); }
{ const MV = require("../shell/mobileview.js");
  ok("mobileview cleanReconcile = api _clean_reconcile:needs_baseline 的 error／left_to_user 只留拒單 token、沒有清成空字串;不是物件不帶",
    J(MV.cleanReconcile({ ts: 1, needs_baseline: { error: "boom [order_reject:min_qty]", left_to_user: { a: "secret", b: 5 } } })) === J({ ts: 1, needs_baseline: { error: "[order_reject:min_qty]", left_to_user: { a: "", b: "" } } })
    && MV.cleanReconcile("x") === null && J(MV.cleanReconcile({ needs_baseline: 3 })) === "{}"
    && !("last_reconcile" in MV.cleanReport({ trade_accounts: [{ id: "okx__a2", last_reconcile: "x" }] }, "/Users/u").trade_accounts[0])); }
PENDING.push((async () => {
  const M = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), body = /handle\("acct-add", async \(_e, a\) => \{([\s\S]*?)\n  \}, \{ ok: false, code: "NOT_ALLOWED", detail: \{\} \}\);/.exec(M)[1];
  const sentArgs = [], CC = require("../shell/cloudcmd.js");
  const run = new Function("require", "binanceLink", "sendTrustedCreds", "return async (_e, a) => {" + body + "\n};")((m) => (m === "./cloudcmd" ? CC : m === "./daemon" ? require("../shell/daemon.js") : require(m)), () => ({ connect: async (k, s2, extra) => ({ ok: true, account: "binance__a3", extra }) }),
    async (env, extra) => { sentArgs.push([Object.keys(env), extra]); return { ok: true, result: { account: "okx__a4" } }; });
  const r1 = await run(null, { venue: "okx", apiKey: "k-123456", secret: "s-123456", passphrase: "p", account: "new", name: "副" });
  const r2 = await run(null, { venue: "okx", apiKey: "k-123456", secret: "s-123456", passphrase: "p", account: "okx__a2", name: "x" });
  const r3 = await run(null, { venue: "paper", account: "new" }), r4 = await run(null, { venue: "okx", account: "../x" }), r5 = await run(null, { venue: "binance", apiKey: "A", secret: "B", account: "new" });
  ok("主行程 acct-add 真的跑:非 Binance 也回帳戶 id(突變 #13);new 才帶 name、換金鑰不帶;paper 與壞 account 擋下;Binance 走 binance_link 帶 extra",
    r1.ok && r1.account === "okx__a4" && J(sentArgs[0][1]) === J({ venue: "okx", account: "new", name: "副" }) && J(sentArgs[1][1]) === J({ venue: "okx", account: "okx__a2" })
    && r3.code === "BAD_ARGS" && r4.code === "BAD_ARGS" && r5.account === "binance__a3" && J(r5.extra) === J({ venue: "binance", account: "new" }));
  const states = [], L = require("../shell/binance_link.js").createBinanceLink({ http: async () => ({ status: 200, body: {} }), myIp: async () => ({ status: 200, body: { ip: "1.2.3.4" } }),
    send: async () => ({ ok: true, result: { account: "binance" } }), readEnv: () => null, loadState: () => { throw new Error("none"); }, saveState: (o) => states.push(o), notify() {}, onChange() {} });
  const BC = require("../shell/binance_check.js"), realCheck = BC.check; BC.check = async () => ({ ok: true, code: "OK", detail: { spot: true, futures: true } });
  try { const r = await L.connect("A".repeat(64), "B".repeat(64), { venue: "binance", account: "binance" });
    ok("從清單換原本那個 Binance 帳戶(id binance)的金鑰:照一般連接更新重查基準(程式稽核 P2-6、突變 #14)", r.ok && r.account === "binance" && states.length === 1 && !!states[0].prev && states[0].prev.ok === true, [r, states]); }
  finally { BC.check = realCheck; }
})().catch((e) => ok("主行程 acct-add／binance_link 測試沒丟例外 " + e.stack, false)));

{ const css = fs.readFileSync(path.join(R, "trade.css"), "utf8"), str = new Function(fs.readFileSync(path.join(R, "strings.js"), "utf8") + "\nreturn STRINGS;")();
  ok("熱區 44:設定 › 帳戶列上的鈕(單帳戶那列同 class)與〔新增帳戶〕::before 外擴到 44(設計稽核 M6),選單、分鐘格、改名格也是", /#tr-set \.pf-act \{[^}]*height: 32px;/.test(css) && /#tr-set \.pf-act::before \{ content: ""; position: absolute; inset: -7px 0; \}/.test(css)
    && /\.pfs-min::before, \.macct-nmw::before \{ content: ""; position: absolute; inset: -6px 0; \}/.test(css) && /\.pfs-ctl \.f-selw \.f-input \{ height: 44px; margin: -6px 0;/.test(css));
  ok("macct.amr.runtime 的出口照事實(打包版更新會換上隨包的 lib:main.js syncOfficialOnUpdate)", str.zh["macct.amr.runtime"].endsWith("更新 Blave 後就會接回。")
    && /function syncOfficialOnUpdate\(\)[\s\S]*?copyOfficial\(\);/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8")) && /const OFFICIAL_DIRS = \["lib",/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"))); }

// ── accounts_runtime_missing P1 ──
const p1a = main.indexOf("const P1_TYPES"), P1 = (0, eval)("(" + /const P1_TYPES = (\[[\s\S]*?\]);/.exec(main.slice(p1a))[1] + ")");
ok("accounts_runtime_missing 是本機 P1 型別;三種 reason 各一句(main.js 英文預設與畫面交過來的兩份都有),認不得的照 unset",
  P1.indexOf("accounts_runtime_missing") >= 0 && ["runtime", "unset", "venue"].every((x) => main.includes("ev_accounts_runtime_missing_" + x + "_n:") && src.includes("ev_accounts_runtime_missing_" + x + "_n: t(\"macct.amr." + x + "\")"))
  && /const amr = e\.type === "accounts_runtime_missing" \? \(e\.payload && P1_AMR_REASONS\.indexOf\(e\.payload\.reason\) >= 0 \? e\.payload\.reason : "unset"\) : null;/.test(main)
  && /: amr && tmLabels\["ev_accounts_runtime_missing_" \+ amr \+ "_n"\] \? tmLabels\["ev_accounts_runtime_missing_" \+ amr \+ "_n"\]\n/.test(main) && /const P1_AMR_REASONS = \["runtime", "unset", "venue"\];/.test(main));
{ const TR_AMR_NOTE = (0, eval)("(" + /const TR_AMR_NOTE = (\{[^}]*\});/.exec(src)[1] + ")");
  const TR_AMR_NOTE_C = (0, eval)("(" + /const TR_AMR_NOTE_C = (\{[^}]*\});/.exec(src)[1] + ")");
  const f0 = new Function("t", "out", "d", "type", "TR_AMR_NOTE", "TR_AMR_NOTE_C", "TR", /\n  if \(type === "accounts_runtime_missing"\) \{[^\n]*\n/.exec(cutF(src, "trEventText"))[0]);
  const f = (tt, out, d, type, N, env) => f0(tt, out, d, type, N, TR_AMR_NOTE_C, { env: env || "local" });
  ok("事件列:accounts_runtime_missing 標題同通知、說明照 reason(認不得照 unset);列為 P1;雲端視角用雲端那一組(程式稽核 r3 P3)",
    f(globalThis.t, (h, n) => h + "|" + n, { reason: "venue" }, "accounts_runtime_missing", TR_AMR_NOTE) === "macct.amr.title|macct.amr.venue"
    && f(globalThis.t, (h, n) => h + "|" + n, { reason: "zzz" }, "accounts_runtime_missing", TR_AMR_NOTE) === "macct.amr.title|macct.amr.unset"
    && f(globalThis.t, (h, n) => h + "|" + n, { reason: "venue" }, "accounts_runtime_missing", TR_AMR_NOTE, "cloud") === "macct.amr.title|macct.amr.venueC"
    && f(globalThis.t, (h, n) => h + "|" + n, { reason: "zzz" }, "accounts_runtime_missing", TR_AMR_NOTE, "cloud") === "macct.amr.title|macct.amr.unsetC"
    && /"reconciler_hang_halted", "accounts_runtime_missing"\];\nconst TR_AMR_NOTE = /.test(src)); }

// ── 字串兩語都有 ──
{ const S2 = new Function(fs.readFileSync(path.join(R, "strings.js"), "utf8") + "\nreturn STRINGS;")();
  const keys = ["macct.also", "macct.listLabel", "macct.st.run", "macct.st.auto", "macct.heldUpdate", "macct.heldOther", "macct.heldMore", "macct.amr.title", "macct.amr.runtime", "macct.amr.unset", "macct.amr.venue"]
    .concat(Object.values(TR_ACCT_WORD_KEY));
  const miss = keys.filter((k) => !S2.zh[k] || !S2.en[k]);
  ok("新字 zh／en 都有(strings.js 由 .po 產生)", miss.length === 0, miss);
  ok("占位符兩語一致", ["macct.heldUpdate", "macct.heldOther", "macct.heldMore"].every((k) => J((S2.zh[k].match(/\{\w+\}/g) || []).sort()) === J((S2.en[k].match(/\{\w+\}/g) || []).sort()))); }

// ── 帳戶視圖(trAcctLens = 網頁 pfLens)、整機框的逐帳戶補齊單與「也會恢復」(設計稽核 M2、程式稽核 P1-4)──
{ const R0 = { venues: { binance: { credentials: true, pair: true, order: true, account: true }, okx__a2: { credentials: true, pair: true, order: false, account: false } },
    account: { read_at: 9, venues: { binance: { ok: true, positions: { BTCUSDT: 1 } } } }, last_reconcile: { ts: 1, actual: { BTCUSDT: 1 } }, halt: { halted: false },
    config: { amounts: { a: 100, b: 50 }, allocations: { a: { binance: 100, okx__a2: 30 } } }, reconciler: { alive: true, heartbeat_at: 5 },
    daemon: { reconciler: { running: true }, reconcilers: { binance: { running: true }, okx__a2: { running: false } } },
    orders: [{ exchange: "binance", id: 1 }, { account: "okx__a2", exchange: "okx__a2", id: 2 }],
    trade_accounts: [{ id: "binance", name: "主", bound: true, halt: {} }, { id: "okx__a2", name: "副", bound: true, halt: { halted: true, source: "web" }, heartbeat_at: 7,
      account: { ok: true, read_at: 8, positions: { ETHUSDT: 2 } }, last_reconcile: { ts: 2, actual: { ETHUSDT: 2 } }, account_guard: null }] };
  const L = trAcctLens(R0, "okx__a2"), L0 = trAcctLens(R0, "binance");
  ok("trAcctLens 加開帳戶:對帳快照、讀帳、暫停、心跳、對帳器、下單紀錄都換成這個帳戶的;金額是這一欄(沒列到的策略 0)、路由一律這家;venues 補 order／account(程式稽核 P1-3)",
    L.__acct === "okx__a2" && L.last_reconcile.ts === 2 && J(L.account.venues) === J({ okx: { ok: true, equity: undefined, currency: undefined, positions: { ETHUSDT: 2 }, holdings: undefined, error: undefined } })
    && L.halt.halted === true && L.halt.source === "web" && L.reconciler.heartbeat_at === 7 && L.daemon.reconciler.running === false && J(L.orders) === J([{ account: "okx__a2", exchange: "okx", id: 2 }])
    && J(L.config.amounts) === J({ a: 30, b: 0 }) && J(L.config.exchanges) === J({ a: "okx", b: "okx" }) && !("allocations" in L.config) && L.venues.okx.order === true && L.venues.okx.account === true, L);
  ok("trAcctLens 原本那個帳戶:金額照它那一欄(有 allocations 用那格、沒有那格照 amounts)、帳本照頂層;整台暫停時留整台的暫停;不在清單 → null;單帳戶回原報告",
    J(L0.config.amounts) === J({ a: 100, b: 50 }) && L0.last_reconcile.ts === 1 && L0.venues.binance.order === true
    && trAcctLens(Object.assign({}, R0, { halt: { halted: true, source: "desktop" } }), "okx__a2").halt.source === "desktop"
    && trAcctLens(R0, "okx__a9") === null && trAcctLens({ venues: {} }, "binance").venues !== undefined && !trAcctLens({ venues: {} }, "x").__acct);
  ok("trAcctLens 加開帳戶沒帶 last_reconcile(舊機器):當讀不到,不拿原本那個帳戶的帳本講它",
    trAcctLens(Object.assign({}, R0, { trade_accounts: [R0.trade_accounts[0], Object.assign({}, R0.trade_accounts[1], { last_reconcile: undefined })].map((x) => { const y = Object.assign({}, x); if (y.last_reconcile === undefined) delete y.last_reconcile; return y; }) }), "okx__a2").last_reconcile === null);
  { const Ld = trAcctLens(R0, "okx__a2"), Lr = trAcctLens(Object.assign({}, R0, { daemon: { reconcilers: { binance: { running: false }, okx__a2: { running: false, wanted: false } } } }), "okx__a2");
    ok("trAcctLens:這個帳戶的對帳器沒在跑、同台有別支在跑(被 hold 的 down)→ 記成 wanted,不讓 trRestartKind 判成 Blave 重開過;整台都沒在跑照原樣;視圖裡不留 reconcilers",
      Ld.daemon.reconciler.running === false && Ld.daemon.reconciler.wanted === true && !("reconcilers" in Ld.daemon) && Lr.daemon.reconciler.wanted === false); }
  ok("trWholeStartIn:連著的、沒暫停或暫停會被整機啟動解掉(= 網頁 pfWholeStartIn);用戶按的暫停、沒連著的不算",
    trWholeStartIn({ bound: true, halt: {} }) && trWholeStartIn({ bound: true, halt: { halted: true, source: "reconciler", at: 1 } }) && !trWholeStartIn({ bound: true, halt: { halted: true, source: "web", at: 1 } }) && !trWholeStartIn({ bound: false, halt: {} }));
  // 整機框:真的 trLensRun、trCatchWhole、trAlsoResumes;trCatchPlan 換成「讀視圖」的假的,證明每個帳戶各算一份
  const T = { st: { report: null } }, seen = [];
  const plans = { binance: { n: 1, items: [{ k: "+BTCUSDT", q: 9, exact: false }], rows: [{ side: "買進", sym: " BTC", n: "9" }] }, okx__a2: { n: 1, items: [{ k: "-ETHUSDT", q: 4, exact: false }], rows: [{ side: "賣出", sym: " ETH", n: "4" }] } };
  const mkEl = (tag, cls, text) => ({ tag, cls, text: text == null ? "" : text, kids: [], title: "", appendChild(k) { this.kids.push(k); return k; }, append(...k) { this.kids.push(...k); } });
  const envW = { TR: T, trReport: () => T.st.report, trAcctLens, trMulti, trAcctList, trWholeStartIn, trAcctWholeLifts, trHlDead: () => false, trVenueLabel: (v) => v.toUpperCase(), LANG: "zh", t: (k, v) => (k === "tr.opt.catchWillMore" ? v.side + v.sym + " " + v.n : k + (v ? J(v) : "")),
    trCatchPlan: (r) => { seen.push(r.__acct || "-"); return r.__acct ? plans[r.__acct] || null : { n: 7, items: [], rows: [] }; }, trEl: mkEl };
  const W = new Function(...Object.keys(envW), ["trLensRun", "trCatchWhole", "trAlsoResumes", "trAlsoBox", "trWholeGo", "trHaltWhyShort", "trHaltUnconfirmedSym", "trHangKeys", "trHlWhy", "trAcctVenue", "trFbSyms"].map((n) => cutF(src, n)).join("\n") + "\n" + src.match(/^const (?:trIsFb|trFbTidy|TR_ACCT_SCOPED_RE) = .*$/gm).join("\n") + "\nconst TR_ACCT_AUTO_SRC = [\"reconciler\", \"portfolio\", \"hang_watch\"];\nreturn { trLensRun, trCatchWhole, trAlsoResumes };")(...Object.values(envW));
  const RW = Object.assign({}, R0, { trade_accounts: [R0.trade_accounts[0], Object.assign({}, R0.trade_accounts[1], { halt: { halted: true, source: "reconciler", at: 3 } })] });
  T.st.report = RW; const cw = W.trCatchWhole(RW);
  ok("整機框補齊單(多帳戶;= 網頁 pfCatchAllAccts):整機啟動會起來的每個帳戶各在自己的視圖算一份,每筆帶帳戶名、items 的 k 前面接帳戶 id;算完視圖換回原報告",
    J(seen) === J(["binance", "okx__a2"]) && cw.who === true && cw.n === 2 && J(cw.rows) === J([{ who: "主", text: "買進 BTC 9" }, { who: "副", text: "賣出 ETH 4" }])
    && J(cw.items.map((x) => x.k)) === J(["binance:+BTCUSDT", "okx__a2:-ETHUSDT"]) && T.st.report === RW, cw);
  plans.okx__a2.over = true; const cwo = W.trCatchWhole(RW).over; delete plans.okx__a2.over;
  ok("…有一個帳戶的部位比 Blave 記的多:整機框也預選等新訊號", cwo === true && cw.over === false);
  seen.length = 0; T.st.report = R0; const cw2 = W.trCatchWhole(R0);
  ok("…用戶自己暫停的帳戶(整機啟動不會起來)不算進去", J(seen) === J(["binance"]) && cw2.n === 1, [seen, cw2]);
  plans.okx__a2 = null; seen.length = 0; T.st.report = RW;
  ok("…有一個帳戶列不出(讀不到帳、訊號還沒算出來):整份不知道(null),不悄悄少列一個帳戶", W.trCatchWhole(RW) === null);
  seen.length = 0; const single = { venues: {} }; T.st.report = single;
  ok("…單帳戶:trCatchPlan 原樣(不套視圖)", W.trCatchWhole(single).n === 7 && J(seen) === J(["-"]));
  T.st.report = RW; const al = W.trAlsoResumes(RW), al0 = W.trAlsoResumes(R0);
  ok("整機框「也會恢復」(canon confirm-modal 多帳戶;= 網頁 pfAlsoResumes):會被整機啟動解掉的自動暫停帳戶一列(名字＋已自動暫停);用戶按的暫停不列、沒有就不出",
    !!al && al.kids[0].text === "macct.also" && al.kids[1].kids.length === 1 && al.kids[1].kids[0].kids[0].text === "副" && al.kids[1].kids[0].kids[1].text === "macct.st.auto" && al0 === null, al);
  // spec multi-account-manage §0 H1:舊版留下的 account_added、1.1.200 回報 user:false → 整機啟動會解,列進「也會恢復」、原因寫「新增後沒啟動過」;舊回報(兩欄都沒帶)照留著、不列
  const RA = (h) => Object.assign({}, R0, { trade_accounts: [R0.trade_accounts[0], Object.assign({}, R0.trade_accounts[1], { halt: h })] });
  // 送單執行到一半中斷(source execute)也是可能已成交(稽核 ma-ui-026 R-1):機器寫的原句
  { const why = (h) => { T.st.report = RA(Object.assign({ halted: true, at: 3 }, h)); const x = W.trAlsoResumes(T.st.report); T.st.report = RW; return x && x.kids[1].kids[0].kids[1].text; };
    ok("「也會恢復」:送單中斷、帳本漏寫都講可能已成交;Hyperliquid 錢包失效(同樣是 portfolio)照舊只寫已自動暫停",
      why({ source: "execute", reason: "an order or async execution died mid-flight (BTCUSDT#market(market)) — ledger may be missing fills; verify positions before resuming" }) === 'macct.why.unconf{"sym":"BTCUSDT"}'
      && why({ source: "portfolio", reason: "orders.jsonl write failed (disk full) — the ledger just missed a real fill; verify positions before resuming" }) === "macct.why.unconfNosym"
      && why({ source: "portfolio", reason: "Hyperliquid (okx__a2): x [hl_agent_gone]" }) === "macct.st.auto", why({ source: "execute", reason: "x" })); }
  T.st.report = RA({ halted: true, source: "account_added", user: false, user_paused: false, at: 3 }); const alA = W.trAlsoResumes(T.st.report);
  T.st.report = RA({ halted: true, source: "account_added", at: 3 }); const alOld = W.trAlsoResumes(T.st.report);
  T.st.report = RA({ halted: true, source: "account_added", user: true, at: 3 }); const alUser = W.trAlsoResumes(T.st.report); T.st.report = RW;
  ok("§0 H1「也會恢復」:account_added＋user:false 列進來、原因 macct.alsoAdded(不印機器的英文 reason);兩欄都沒帶、user:true 不列",
    !!alA && alA.kids[1].kids.length === 1 && alA.kids[1].kids[0].kids[1].text === "macct.alsoAdded" && alOld === null && alUser === null, [alA, alOld, alUser]);
  let gone = null; const ran = W.trLensRun({ id: "okx__a9", name: "x" }, () => "ran", () => { gone = "gone"; return 1; });
  ok("trLensRun:帳戶不在清單 → 叫 gone、不跑、不換報告;acct 是 null 照原樣跑", ran === 1 && gone === "gone" && T.st.report === RW && W.trLensRun(null, () => T.st.report) === RW);
}
{ const f = new Function("TR_ACCT_ID_RE", cutF(src, "trHeldAccts") + "; return trHeldAccts;")(TR_ACCT_ID_RE);
  ok("trHeldAccts:帳戶範圍的啟動被帳本確認擋下(機器 _resume_accounts「held: <id>[,<id>] await book_account_confirm」)→ [id];整機那種(awaits)、部分成功、壞 id 都 null",
    J(f({ ok: true, result: "held: okx__a2 await book_account_confirm" })) === J(["okx__a2"]) && J(f({ ok: true, result: "held: okx__a2,binance await book_account_confirm" })) === J(["okx__a2", "binance"])
    && f({ ok: true, result: "held: binance awaits book_account_confirm" }) === null && f({ ok: true, result: "reconciler restarted; held: okx__a2 START_FAILED" }) === null && f({ ok: true, result: "held: ../x await book_account_confirm" }) === null && f({ ok: false }) === null); }

// ── 頁首與分頁跟著帳戶換(第七刀;= 網頁 pfLensId／pfLensSync)──
{ const T = { env: "local", scope: null, view: "tr", tab: "pos", st: null }, ST = { v: "running" };
  const env = { TR: T, trReport: () => T.st && T.st.report, trMulti, trAcctList, trAcctStateHere, trVenueLabel: (v) => v, t: globalThis.t, trAllAcctsPaused, trRestartKind: () => null,
    trExecState: () => ST.v, trAcctLens, trAcctRuns, trAcctLayerOf: () => ST.v === "running" };
  const F = new Function(...Object.keys(env), ["trScopeAcct", "trScopeDrop", "trAcctGone", "trAcctIn", "trCfgUnread", "trPoName", "trAcctVenue", "trScopeLayer", "trScopeSeen", "trDeaf", "trHeard", "trScopeHeadAcct", "trScopeTabAcct", "trLensRun"].map((n) => cutF(src, n)).join("\n") + "\nfunction trScopeSave() {}"
    + "; return { trScopeHeadAcct, trScopeTabAcct, trLensRun };")(...Object.values(env));
  const acc = (id, h, x) => Object.assign({ id, name: id === "binance" ? "主" : id === "okx__a2" ? "副" : "三", bound: true, halt: h || {} }, x || {});
  const rep = (list, recs) => ({ venues: { binance: { credentials: true, pair: true, order: true, account: true } }, trade_accounts: list, daemon: { reconcilers: recs || {} },
    account: { venues: { binance: { ok: true, equity: 100 }, okx__a2: { ok: true, equity: 7 } } }, config: { amounts: { s1: 5 }, allocations: { s1: { binance: 5, okx__a2: 2 } } },
    orders: [{ account: "binance", symbol: "BTC" }, { account: "okx__a2", symbol: "ETH" }] });
  const r1 = rep([acc("binance"), acc("okx__a2", { halted: true, source: "reconciler" })]);
  T.st = { report: r1 }; T.scope = "okx__a2";
  const h1 = F.trScopeHeadAcct(); ST.v = "halted"; const h2 = F.trScopeHeadAcct(); T.tab = "pos"; const t2 = F.trScopeTabAcct(); ST.v = "running";
  T.view = "po"; const h3 = F.trScopeHeadAcct(), t3 = F.trScopeTabAcct(); T.view = "tr"; T.tab = "over"; const t4 = F.trScopeTabAcct(); T.tab = "hist"; const t5 = F.trScopeTabAcct(); T.tab = "set"; const tSet = F.trScopeTabAcct(); T.tab = "pos";
  T.scope = null; const h4 = F.trScopeHeadAcct(), t6 = F.trScopeTabAcct(); T.scope = "okx__a2";
  ok("頁首跑在帳戶視圖上(trScopeHeadAcct):選了帳戶而且不在整機層;整機層(halted 且不是每個帳戶各自暫停)、策略組合頁、全部帳戶不換。"
    + "分頁(trScopeTabAcct):部位／資產／交易歷史選了帳戶就換(整機層也換),總覽、策略組合頁與設定不換",
    !!h1 && h1.id === "okx__a2" && h2 === null && !!t2 && t2.id === "okx__a2" && h3 === null && t3 === null && t4 === null && !!t5 && tSet === null && h4 === null && t6 === null, [h1, h2, t2, h3, t3, t4, t5, h4, t6]);
  const v = F.trLensRun(t5, () => { const r = T.st.report; return { ven: Object.keys(r.account.venues), orders: r.orders.map((o) => o.symbol), amt: r.config.amounts, acct: r.__acct }; });
  ok("…分頁在視圖上看到的只有那個帳戶:資產一家、交易歷史只剩它的單、部位的金額是它那一欄;跑完報告換回整機",
    J(v.ven) === J(["okx"]) && J(v.orders) === J(["ETH"]) && J(v.amt) === J({ s1: 2 }) && v.acct === "okx__a2" && T.st.report === r1, v);
  const head = cutF(src, "trPaintHead"), text = cutF(src, "trPaintHeadText"), paint = cutF(src, "trPaint"), tab = cutF(src, "trPaintTab"), setS = cutF(src, "trSetScope");
  ok("…接線:trPaintHead 文字那半(trPaintHeadText)才進視圖,主鈕(trPaintScopeBtn)、P1 已讀(trSeenTick)、觸發器、雲端紅字照整機;只把分頁包進視圖(trPaintTab 自己包,每個呼叫處都一樣);換範圍清三個分頁的指紋",
    /trLensRun\(sc, trPaintHeadText, trPaintHeadText\), trHeadRaw\(\)/.test(head) && /trPaintScopeBtn\(b\)/.test(head) && /trSeenTick\(\)/.test(head) && /trPaintAcctTrig\(\)/.test(head)
    && !/trPaintScopeBtn|trSeenTick|trPaintAcctTrig|envUnreachAlert/.test(text) && !/trAcctHeadTail/.test(src)
    && /const sc = trScopeTabAcct\(\);\s*if \(sc\) trLensRun\(sc, trPaintTabIn, trPaintTabIn\); else trPaintTabIn\(\);/.test(tab) && /\n  trPaintTab\(\);\n\}$/.test(paint) && (src.match(/trPaintTabIn\(\)/g) || []).length === 2 && /S\.sig\.pos = S\.sig\.assets = S\.sig\.hist = null/.test(setS));
}

// ── 存金額＋啟動的送出(spec multi-account-manage §4.2;真的跑 trSaveAcctStart):等新訊號不送 resume;還沒算過訊號先存 0,中途關框就不設金額 ──
{ const run = async (replies, cmd, opt) => { const o0 = opt || {}, sent = [], dom = {}, log = { saved: 0, half: null, redraw: null, feat: [], base: [] }, S = Object.assign({ env: "local", open: true, view: "po", sig: {}, st: null, reqFor: {}, reqIds: {} }, o0.S);
    const rep = { trade_accounts: [{ id: "binance", bound: true, halt: {} }, { id: "okx__a2", bound: true, halt: {} }], config: { amounts: { a: 5, b: 0 }, allocations: { a: { binance: 5, okx__a2: 3 }, b: {} } }, states: {} };
    Object.assign(rep, o0.rep);
    S.st = Object.assign({ alive: true, report: rep }, o0.st); S.api = { tradeSend: async (c, args) => { sent.push([c, J(args)]); if (o0.onSend) o0.onSend(S); return replies.shift() || { ok: true }; }, tradeStatus: async () => { if (o0.lost) throw new Error("no status"); if (o0.closeAt && sent.length >= o0.closeAt) $("del-scrim").hidden = true; else rep.states = { a: {}, b: {} }; return S.st; } };
    const el = () => ({ hidden: false, textContent: "", kids: [], appendChild(k) { this.kids.push(k); }, setAttribute() {}, querySelectorAll: () => [], focus() {} }), $ = (id) => dom[id] || (dom[id] = el());
    let now = 0; const clock = class extends Date { static now() { return now; } }, tick = (fn, ms) => { now += ms; setImmediate(fn); };
    const env = { TR: S, delCtx: {}, $, Date: clock, setTimeout: tick, trAllocBusy: () => null, trAllocSend() {}, trAllocAck() {}, trWith: (_S, f) => f(), trBaseMoved: (b) => { log.base.push(b); return false; }, trDraftSig: () => "d", trAllocWith, trAllocCol, trAcctList, trAcctIn, trAcctGone, trOwnerEp, trSameOwner, trPoElsewhere: () => false, trAcctLegacy, trAcctName: () => "x", trVenueLabel: (v) => v, trAllocKey: () => "k", trSend: async (_S, c, args) => S.api.tradeSend(c, args), trKindOf: () => "refused", trDisplay: (n) => n, t: globalThis.t,
      trAcctRefuse: () => null, trAcctRefuseText: () => "", trSendError: (r) => "ERR " + r.error, delOkBusy() {}, trEl: (tag, c, x) => ({ x, setAttribute() {} }), TR_CONFIRM_CLOUD_MS: 180000, TR_WARM_READY_MS: 4000, TR_WARM_RETRY_MS: 20000, TR_WARM_POLL_MS: 2000, srSay() {}, trPaint() {}, poPaintCfg() {}, trPollSoon() {}, trSigninGone: (_S, was) => { log.gone = [was]; },
      trackFeature: (n) => log.feat.push(n), delClose() { $("del-scrim").hidden = true; }, trSaveStart: async (_S, o) => { log.half = [o.cmd, o.acct, o.half]; }, trAlert() {}, trSetScope() {}, trOpen: async () => {}, trAcctRowOpener: el, trSlotAlert: (_S, id, text, want) => { log.alert = [id, text, want]; }, trSigSettle: async (_S, q) => { log.zero = (log.zero || []).concat(!!q.zero); if (o0.settle.shut) $("del-scrim").hidden = true; return o0.settle.end; } };
    const f = new Function(...Object.keys(env), ["trNotOwner", "trDeaf", "trRepAt", "trHostSilent", "trStartCut", "trSignalNames", "trSignalReady", "trStopSeq", "trHaltedNow", "trRestartStopped", "trRestartUnconfirmed"].map((n) => cutF(src, n)).join("\n") + "\n" + /^const TR_SILENT_MS = [^\n]*\n/m.exec(src)[0] + "async " + cutF(src, "trSaveAcctStart") + "; return trSaveAcctStart;")(...Object.values(env));
    await f(S, { cmd, how: "h", acct: { id: "okx__a2", name: "副", stored: o0.stored || { a: 3, b: 0 }, save: o0.save || { a: 30, b: 7 }, onSaved: () => { log.saved++; } }, settle: o0.settle ? { used: o0.settle.used, redraw: (e) => { log.settle = e; }, again: (e) => { log.again = e; } } : null, redraw: (x) => { log.redraw = x.err; } });
    return { sent, log, S, shut: $("del-scrim").hidden }; };
  const al = (a, b) => ({ a: { binance: 5, okx__a2: a }, b: { okx__a2: b } }), am = (v, w) => ["amounts", J(Object.assign({ allocations: v }, w ? { wait_account: "okx__a2" } : {}))];
  const NOSIG = () => ({ ok: false, error: "NO_SIGNAL_YET: 「b」" });
  PENDING.push((async () => {
    const c = await run([], "resume"), w = await run([], "resume_wait"), z = await run([NOSIG(), { ok: true }, { ok: true }], "resume_wait"), q = await run([NOSIG(), { ok: true }], "resume_wait", { closeAt: 2 }), u = await run([{ ok: false, error: "WAIT_ACCOUNT_UNSUPPORTED" }], "resume_wait"), l = await run([], "resume", { lost: true });
    ok("存金額＋啟動:補齊 = 先存(不帶 wait_account)再走 trSaveStart 只起這個帳戶", J(c.sent) === J([am(al(30, 7))]) && J(c.log.half) === J(["resume", "okx__a2", true]) && c.log.saved === 1, c);
    ok("…等新訊號 = 金額跟 wait_account 同一則,之後不送任何啟動指令(resume 會清掉等待)", J(w.sent) === J([am(al(30, 7), true)]) && w.log.half === null && w.log.saved === 1 && J(w.log.feat) === J(["amt_start"]), w);
    ok("…NO_SIGNAL_YET:先存一次(已有的金額不動、新加的寫 0、不帶 wait_account),訊號算好才存真的那份", J(z.sent) === J([am(al(30, 7), true), am(al(3, 0)), am(al(30, 7), true)]) && z.log.saved === 1, z.sent);
    ok("…等的時候關框:不再送,金額沒設上;儲存列講明(macct.warmLeft)、不算存好", J(q.sent) === J([am(al(30, 7), true), am(al(3, 0))]) && q.log.saved === 0 && q.S.save === "failed" && /^macct\.warmLeft/.test(q.S.saveErr) && q.log.half === null, [q.sent, q.S.saveErr]);
    ok("…存好後重讀狀態失敗:不送啟動(別處可能剛按了暫停),收框、那一列講啟動沒送", J(l.sent) === J([am(al(30, 7))]) && l.log.half === null && l.log.saved === 1 && J(l.log.alert) === J(["okx__a2", "tr.reroute.halfNotSent", "running"]), l);
    ok("…主機不支援、被拒:框留著講原因,不啟動", u.log.redraw === "macct.changed" && u.sent.length === 1 && u.log.half === null && u.log.saved === 0, u.log);
    // 補齊單裡有先算的訊號(trSigSettle 的四種結果;真的等那一段在 check_shell_start_sig.js)
    const st = (end, used, replies, rep) => run(replies || [], "resume", { settle: { end, used: used || ["a"] }, rep }), gone = J(["okx__a2", 'tr.start.heldWait{"why":"tr.opt.catchLate"}', "running"]);
    const s1 = await st("same"), s2 = await st("changed"), s3 = await st("late", ["b"]), TB = () => [{ ok: false, error: "WAIT_TYPE_B: 「a」" }, { ok: true }, { ok: true }], s4 = await st("changed", null, TB()), s5 = await st("late", null, TB()), s6 = await st("same", null, TB()), s7 = await st("gone", null, TB()), s8 = await run(TB(), "resume", { settle: { end: "same", used: ["a"], shut: true } });
    ok("先算的訊號:帶著等新訊號的閘存,核對一樣才送啟動", J(s1.sent) === J([am(al(30, 7), true)]) && J(s1.log.half) === J(["resume", "okx__a2", true]), s1);
    ok("…單變了:不送啟動,框重畫、講金額存了先等新訊號", s2.log.half === null && s2.log.settle === 'tr.start.heldWait{"why":"tr.opt.catchChanged"}' && !s2.log.alert, s2.log);
    ok("…等不到、剛存的金額還沒回報到:不重畫(會寫成沒有要補的單),收框、那一列講", s3.log.half === null && s3.log.settle === undefined && J(s3.log.alert) === gone, s3.log);
    // 組合裡有 Type B(不能帶閘存):先用 0 存、核對過才存金額;沒核對過的一律不存(這個帳戶沒停著,一存就下單)
    const tb0 = [am(al(30, 7), true), am(al(3, 0))];
    ok("…不能帶閘存:單變了、等不到都只存 0,框照最新的重畫,不說金額已存", [[s4, "changed"], [s5, "late"]].every(([x, e]) => J(x.sent) === J(tb0) && x.log.again === e && !x.log.settle && x.log.saved === 0 && x.log.half === null && J(x.log.zero) === "[true]"), [s4, s5]);
    ok("…不能帶閘存:核對一樣才不帶閘存金額,接著送啟動,不再等第二次", J(s6.sent) === J(tb0.concat([am(al(30, 7))])) && J(s6.log.half) === J(["resume", "okx__a2", true]) && s6.log.saved === 1 && J(s6.log.zero) === "[true]", s6);
    ok("…不能帶閘存:等的時候又按了暫停、關了框都不存金額", J([s7.sent, s8.sent]) === J([tb0, tb0]) && s7.log.half === null && s8.log.half === null && /^macct\.warmLeft/.test(s8.S.saveErr), [s7, s8]);
    ok("…不能帶閘存:等的時候又按了暫停 → 收框,不重畫、不寫沒存成;沒按暫停、單變了的框留著", s7.shut === true && s7.log.redraw === null && s7.log.again === undefined && !s7.S.save && !s7.log.alert && s4.shut === false, [s7.shut, s7.log, s7.S.save]);
    // 回報還停在上一筆之前(a 剛從 3 改成 300):先存 0 那一筆照開框那一份送,別支不寫回舊值;之後的底稿是存進去的那一份,上一筆的記號也清掉(兩條路同一支)
    globalThis.trOwnerKey = eval("(" + cutF(src, "trOwnerKey") + ")");   // 雲端那份才用到,不在純邏輯那一塊
    const stale = (replies, cmd, x) => run(replies, cmd, { stored: { a: 300, b: 0 }, save: { a: 300, b: 7 }, S: { env: "cloud", sent: { a: 300 }, sentAcct: "okx__a2", notApplied: { a: 300 }, notAppliedAcct: "okx__a2" }, ...x });
    const o1 = await stale(TB(), "resume", { settle: { end: "same", used: ["a"] } }), o2 = await stale([NOSIG(), { ok: true }, { ok: true }], "resume_wait"), b0 = { a: 300, b: 0 };
    ok("…回報比開框時舊:先存 0 不把別支寫回舊值(有 Type B、還沒算過訊號兩條都是)", J(o1.sent) === J([am(al(300, 7), true), am(al(300, 0)), am(al(300, 7))]) && J(o2.sent) === J([am(al(300, 7), true), am(al(300, 0)), am(al(300, 7), true)]), [o1.sent, o2.sent]);
    ok("…存完 0 之後:底稿換成存進去的那一份,上一筆的「已送出」「主機還沒套用」不留", [o1, o2].every((x) => J(x.log.base) === J([b0, b0, b0]) && x.log.base[2] !== x.log.base[0] && x.S.sent === null && x.S.sentAcct === null && x.S.notApplied === null && x.S.notAppliedAcct === null), [o1.log.base, o1.S.sent, o2.S.notApplied]);
    // 送的那一刻換了人(雲端):框收掉、不啟動;被擋下的那次講一句,要帶著開框的人是誰(少了它分不出是換了帳號還是換了主機)
    { const who = (epoch) => ({ cloud: { epoch } }), swap = (S) => { S.st = Object.assign({}, S.st, who("u2")); }, go = async (reply) => { let was = null; const x = await run([reply], "resume", { S: { env: "cloud" }, st: who("u1"), onSend: (S) => { was = trOwnerEp(S); swap(S); } }); return Object.assign(x, { was }); };
      const no = await go({ ok: false, error: "OWNER_CHANGED" }), yes = await go({ ok: true });
      ok("換了人、那次沒送成:收框、講一句,帶開框那一刻的人", no.shut === true && no.log.half === null && J(no.log.gone) === J(["u1"]) && no.was === "u1" && trOwnerEp(no.S) === "u2" && no.log.redraw === null, [no.log, no.was, trOwnerEp(no.S)]);
      ok("…那次已經存進去:只收框,不說沒存,也不啟動", yes.shut === true && yes.log.half === null && yes.log.gone === undefined && yes.log.saved === 0, yes.log); }
    // 等的這段時間機器自己停了:有新訊號也不會下單,不說「有新訊號才下單」。只看這個帳戶與整台;重開後沒確認停住的還在下單
    const hd = { halted: true }, two = (b, a) => ({ trade_accounts: [{ id: "binance", bound: true, halt: b }, { id: "okx__a2", bound: true, halt: a }] }), rs = (x) => ({ reconciler: { stopped: { reason: "machine_restart", ...x } } });
    const half = []; for (const r of [{ halt: hd }, two({}, hd), rs({}), two(hd, {}), rs({ gated: false })]) { const x = await st("changed", null, null, r), y = await st("late", ["b"], null, r); half.push([x.log.settle, (y.log.alert || [])[1]].map((s) => /^tr\.reroute\.half\{/.test(s)), x.log.half); }
    ok("…等的時候停住了:照「金額已存，啟動沒有成功」講,不送啟動;別的帳戶停著、重開後還在下單的照舊", J(half) === J([[true, true], null, [true, true], null, [true, true], null, [false, false], null, [false, false], null]), half);
  })()); }

// ── 機器說平不了(close_then_unbind=…):解除框換成不能平倉那一態,還是原本那個帳戶(稽核 hl-api-shell-026-b2 P2-2)──
{ const NOWS = Date.now() / 1000, POS = { BTCUSDT: { side: "long", size: 0.01, mark_price: 100000 } }, sent = [], boxes = [], ctx = { v: "unsupported" };
  const venue = (id, x) => Object.assign({ ok: true, equity: 100, positions: POS }, id.startsWith("hyperliquid") ? { api_wallet: { agent_check: x || "unknown", checked_at: Date.now() / 1000 - 600 } } : {});
  const report = (ids, multi, x) => Object.assign({ can_close_unbind: true, close_unbind_manual: [], unbind_clears_book: true,
    venues: Object.fromEntries(ids.map((id) => [id, { credentials: true, pair: true, order: true, account: true }])),
    account: { read_at: NOWS, venues: Object.fromEntries(ids.map((id) => [id, venue(id, x)])) } },
    multi ? { trade_accounts: ids.map((id) => ({ id, name: "名" + id, bound: true, halt: {} })) } : {});
  const T = { env: "local", open: true, ub: null, sig: {}, edits: {}, st: {}, reqIds: {}, api: { tradeSend: async (cmd, args) => { sent.push([cmd, args]); return { ok: true, result: cmd === "close_then_unbind" ? "close_then_unbind=" + ctx.v : "ok" }; }, tradeStatus: async () => T.st } };
  const env = { TR: T, trOwnerEp, trSameOwner, trReport: () => T.st.report, trVenueId: () => trVenueIds(T.st.report)[0], trSendKey: (c, a) => c + "|" + (a.account || ""), trVenueLabel: (v) => trAcctVenue(v), trPadLatin: (x) => x, trTidyZh: (x) => x, trLiveEntry, trMs, trReleaseRows, trUbView, trUbEntry, trAcctLens, trAcctList, TR_CONFIRM_CLOUD_MS: 90000, trUbRowsEl: (rows) => ({ rows }),
    trMulti, trAcctName, trAcctVenue, trHlNoSign, TR_HL_HALT: { hl_main_key: "tr.hl.haltMainKey", hl_key_plain: "tr.hl.haltPlain" }, trTwBroker: (id) => id === "president", trTwFutVenue: (id) => id === "president", trVenueIds, trRelTime: () => "08:45", TR_UB_OPENER: { back: 1 }, CAPITAL: "capital", PAPER: "paper", TR_STALE_MS: 600000,
    confirmBox: (o) => { boxes.push(o); }, trUbMark: (o) => o, trUbShow: (S) => { S.ub.box = true; }, trEnvNames: (id) => [id.toUpperCase() + "_KEY"], trackEvent() {}, trackFeature() {}, trPaintSet() {}, trPollSoon() {}, trAlert() {}, trSendError: () => "", delClose() {}, $: () => ({ focus() {} }), window: { blave: {} } };
  const F = new Function(...Object.keys(env), ["trNotOwner", "trUbPositions", "trUbKind", "trUbStateArg", "trUbMarker", "trUbMarkerOf", "trUbMarkerKey", "trUbRow", "trUbList", "trLensRun", "trUbTitle", "trUbSay", "trUbVenue", "trUbApp", "trUnbind", "trUbOther", "trPoUnbinding", "trUbGateAcct", "trUbLive", "trStopMark", "trUbTell", "trAcctSaySet", "trWholeOff", "trUbMoved", "trAcctIn", "trAcctGone", "trCfgUnread"].map((n) => cutF(src, n)).join("\n")
    + "\n" + ["trStartReread", "trUbKeep", "trUbClose"].map((n) => "async " + cutF(src, n)).join("\n") + "\nreturn { trUnbind, trUbClose, trUbKind };")(...Object.values(env));
  // 開框 → 按〔平倉並解除〕→ 機器回 v → 重開的框按主鈕;回 [第一個框, 重開的框, 主鈕送出的]
  const go = async (r, id, v) => { T.st.report = r; T.ub = null; boxes.length = sent.length = 0; ctx.v = v; F.trUnbind({}, id);
    if (!boxes[0].alt) return [boxes[0]]; await boxes[0].alt.onOk(); const b = boxes[1]; if (!b) return [boxes[0]]; await b.onOk(); return [boxes[0], b, sent[sent.length - 1]]; };
  PENDING.push((async () => {
    const A2 = "hyperliquid__a2", two = report(["binance", A2], true), has = (b, k) => b.lines.some((x) => String(x).indexOf(k) === 0), bad = [];
    for (const v of ["unsupported", "capital_manual", "market_closed"]) { const [a, b, s] = await go(two, A2, v);
      if (!(a.alt && b && !b.alt && b.title.includes("名" + A2) && s[0] === "credentials_remove" && s[1].account === A2 && b.opener === env.TR_UB_OPENER)) bad.push([v, b && b.title, !!(b && b.alt), s]); }
    ok("多帳戶解除第二個帳戶、機器說平不了:重開的框還是那個帳戶(標題有名字、主鈕送出它),不再給〔平倉並解除〕", !bad.length, bad);
    const [, one, sOne] = await go(report(["hyperliquid"]), null, "unsupported");
    ok("單帳戶也一樣:重開的框說平不了、去哪裡處理,沒有第二次〔平倉並解除〕;標題照舊不帶名字", !!one && !one.alt && has(one, "tr.ub.cantBlave") && has(one, "tr.ub.keepOld") && !/macct/.test(one.title) && J(sOne[1].env) === J(["HYPERLIQUID_KEY"]), one);
    const [, cap] = await go(report(["binance"]), null, "capital_manual"), [, cl] = await go(report(["binance"]), null, "market_closed");
    ok("…三種回覆各講自己的原因:群益要自己平、休市", !!cap && has(cap, "tr.ub.cantClose") && !!cl && has(cl, "tr.ub.closedWhenN"), [cap, cl]);
    const [pl, again] = await go(report(["binance", A2], true, "plain"), A2, "unsupported");
    const [mk2] = await go(report(["binance", A2], true, "main_key"), A2, "unsupported");
    ok("主錢包私鑰一開始就不給〔平倉並解除〕,先講原因、再講去哪裡處理", !mk2.alt && mk2.lines.findIndex((x) => /^tr\.hl\.haltMainKey/.test(x)) === mk2.lines.findIndex((x) => /^tr\.ub\.keepOld/.test(x)) - 1 && has(mk2, "tr.hl.haltMainKey"), mk2);
    ok("明文私鑰一開始就不給〔平倉並解除〕,原因講明文", !pl.alt && !again && has(pl, "tr.hl.haltPlain") && has(pl, "tr.ub.keepOld"), pl);
    const tag = (c) => Object.assign(report(["hyperliquid"], false, c), { halt: { halted: true, reason: "Hyperliquid (hyperliquid): x [hl_key_plain]" } });
    ok("…讀數先於停單原因:重新連接好了、停單原因還寫著明文 → 照樣給平倉鈕;還沒讀到才看停單原因", F.trUbKind(tag("ok"), "hyperliquid").kind === "ask" && F.trUbKind(tag("unknown"), "hyperliquid").kind === "cant");
  })().catch((e) => ok("解除框測試沒丟例外 " + e.stack, false)));
}

Promise.all(PENDING).then(() => { console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0); });
// 有一條非同步測試卡住(promise 永遠不 resolve)時事件迴圈會排空、行程以 0 結束卻沒印結果:當紅
process.on("beforeExit", () => { console.log("FAIL  有非同步測試沒跑完(卡住的 promise)"); process.exit(1); });
