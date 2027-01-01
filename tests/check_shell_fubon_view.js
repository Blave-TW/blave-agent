// 富邦本機開通的狀態機(shell/renderer/fubon.js 的純邏輯段,從原文切出來跑)+ 畫面用到的字串兩語都有。
//   fubon_connect(runtime/fubon_connect.py 寫的那一份)+ 畫面自己的狀態 → spec fubon-connect-2026-12-24 §5 的哪一態。
//   逐一列舉 probe.state 與登入停住的每個原因(從 .py 原文讀)、每種「在跑」、兩個失敗來源誰說了算、表單錯誤掛在哪一格、主鈕何時能按、
//   機器會不會收到用戶沒按的步驟(fbAdvance)、讀帳失敗那一行、送上雲端那道。
// 跑法:node tests/check_shell_fubon_view.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const ROOT = path.join(__dirname, ".."), R = path.join(ROOT, "shell", "renderer"), rd = (...p) => fs.readFileSync(path.join(ROOT, ...p), "utf8");
const src = rd("shell", "renderer", "fubon.js"), sino = rd("shell", "renderer", "sinopac.js"), trade = rd("shell", "renderer", "trade.js");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const seg = (s) => { const a = s.indexOf("/* ── 純邏輯"), b = s.indexOf("/* ── 純邏輯到此 ── */"); if (a < 0 || b < a) { console.log("FAIL  找不到純邏輯段的記號"); process.exit(1); } return s.slice(a, b); };
const cut = (s, n) => { const i = s.indexOf("function " + n + "("); if (i < 0) throw new Error("沒有 " + n); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error(n); };
const NAMES = ["spSec", "fbBlank", "fbBusy", "fbRunning", "fbLoginFail", "fbcView", "fbMsgPlace", "fbFormReady", "fbAcctErrKey", "fbEqView", "FB_CALM", "FB_PROBE_VIEW", "FB_STOP_VIEW", "FB_ERR_KEY", "FB_FRAME_ERR", "FB_REFILL", "FB_FEATURE", "FB_STUCK_MS", "FB_EQ_WAIT_MS", "FB_HOLD_MS"];
const ctx = vm.createContext({});
vm.runInContext(sino.slice(0, sino.indexOf("let SP = spBlank();")) + "\n" + seg(sino) + "\n" + src.slice(0, src.indexOf("let FB = fbBlank();")) + "\n" + seg(src) + "\n" + NAMES.map((n) => `this.${n} = ${n};`).join(" "), ctx);
const { fbBlank, fbcView, fbRunning, fbMsgPlace, fbFormReady, fbAcctErrKey, fbEqView } = ctx;

const NOW = Date.UTC(2027, 0, 13, 2, 0, 0), S = NOW / 1000;   // 週三台北 10:00
const ui = (o) => Object.assign(fbBlank(), { phase: "flow" }, o || {});
const sc = (o) => Object.assign({ v: 1, updated_at: S - 5, busy: null, setup: { status: "ok", at: S - 100 }, cert: { status: "ok", at: S - 90, not_after: "2028-10-15T15:59:59Z" },
  probe: { status: "idle", at: null }, worker: { status: "idle", at: null } }, o || {});
const view = (c, u, now) => fbcView(c, u || ui(), now || NOW);
const failed = (state, extra) => sc({ probe: Object.assign({ status: "failed", state, at: S - 3 }, extra || {}) });

// ── 走得到完成的那一條 ──
ok("表單;沒有回報、清單剛開 → r-setup", view(null, ui({ phase: "form" })) === "f" && view(null) === "r-setup" && view(sc({ setup: { status: "idle", at: null } })) === "r-setup");
ok("元件沒裝成 → r-setup-fail;裝好、沒登入過 → r-ready", view(sc({ setup: { status: "failed", at: S } })) === "r-setup-fail" && view(sc()) === "r-ready");
ok("在跑:setup／probe／worker 各自那一列,busy 四種、剛按下(pend、sent)也是", view(sc({ setup: { status: "running", at: S } })) === "r-setup" && view(sc({ probe: { status: "running", at: S } })) === "r-login"
  && view(sc({ probe: { status: "ok", at: S - 9 }, worker: { status: "running", at: S } })) === "w-run"
  && JSON.stringify(["setup", "probe", "start", "resume"].map((b) => view(sc({ busy: "fubon_local:" + b })))) === JSON.stringify(["r-setup", "r-login", "w-run", "r-login"])
  && view(sc(), ui({ pend: { step: "probe" } })) === "r-login" && view(sc(), ui({ sent: { step: "start", at: NOW } })) === "w-run");
ok("下單程式起來 → done;登入過了、什麼都沒在跑、下單程式沒起來 → w-fail(有再試一次,不是轉個不停)", view(sc({ probe: { status: "ok", state: "ok", at: S }, worker: { status: "ok", at: S } })) === "done"
  && view(sc({ probe: { status: "ok", state: "ok", at: S } })) === "w-fail" && view(sc({ probe: { status: "ok", state: "ok", at: S }, worker: { status: "failed", at: S } })) === "w-fail");
ok("卡在 running、busy 超過 25 分鐘不算在跑(daemon 死在步驟中)", fbRunning(sc({ updated_at: S - 3600, busy: "fubon_local:probe", probe: { status: "running", at: S - 3600 } }), null, NOW) === null);
ok("刪紀錄檔那一步不畫成登入中", fbRunning(sc({ busy: "fubon_local:clear_log" }), { step: "clear_log" }, NOW) === null);
ok("剛存好新的那組:回報還沒換之前不看舊的失敗", view(failed("no_futures"), ui({ hold: { upd: S - 5, at: NOW } })) === "r-login");
ok("換金鑰後機器在等再試一次(resume 還佔著、那次登入沒過):畫失敗那一態", view(Object.assign(failed("timeout"), { busy: "fubon_local:resume" })) === "r-net");

// ── 失敗的每一類(值從 .py 原文讀:那邊多一種,這裡就紅)──
const conn = rd("runtime", "fubon_connect.py"), worker = rd("lib", "fubon_worker.py");
const states = [...conn.slice(conn.indexOf("LOGIN_STATES = {"), conn.indexOf("}", conn.indexOf("LOGIN_STATES = {"))).matchAll(/: "([a-z_]+)"/g)].map((m) => m[1])
  .concat([...conn.slice(conn.indexOf("def probe_state("), conn.indexOf("def run_probe(")).matchAll(/return "([a-z_]+)"/g)].map((m) => m[1]));
const why = [...new Set([...worker.matchAll(/raise LoginError\([^\n]*(?:\n[^\n]*)?"([A-Z_]+)"\)/g)].map((m) => m[1]).concat([...worker.matchAll(/_login_stopped\([^\n]*, "([A-Z_]+)"\)/g)].map((m) => m[1]), ["UNKNOWN"]))];
ok("probe.state 的每一個值都有自己的一態(no_credentials 回表單、ok 不是失敗)", new Set(states).size === 14 && states.every((s) => s === "ok" || s === "no_credentials" || s in ctx.FB_PROBE_VIEW), states);
ok("probe.state → 對的態;沒見過的當原因不明", JSON.stringify(["no_futures", "multi_account", "not_signed", "sdk_log", "version", "timeout", "read", "disk", "not_open", "unknown", "weird"].map((s) => view(failed(s))))
  === JSON.stringify(["r-nofut", "r-multi", "r-sign", "r-log", "r-setup-fail", "r-net", "r-net", "r-disk", "r-old", "r-unknown", "r-unknown"]));
{ const row = (view0, relogin) => { const el = (tag, cls, txt) => ({ tag, cls, txt, kids: [] }), x = vm.createContext({ FB: { relogin, msg: null }, t: (k, a) => k + (a ? JSON.stringify(a) : ""), capErr: (s, calm) => el("err", calm ? "calm" : "", s), spP: el, capDo: (s) => Object.assign(el("do", "", s), { setAttribute() {} }),
    capBtn: (cls, txt, _f, id) => el("btn", cls, id), capActs: (...a) => ({ kids: a.filter(Boolean) }), capFrag: (...a) => ({ kids: a.filter(Boolean) }), fbOff: () => false, fbNotSent: () => null, FB_CALM: ctx.FB_CALM, FB_ERR_KEY: ctx.FB_ERR_KEY, Date, JSON });
    vm.runInContext('const fbRetry = (s, off) => capBtn("btn-out", "", null, "fb-retry", off);' + cut(src, "fbLoginBody"), x);
    const flat = (n) => (n.kids && n.kids.length ? n.kids.flatMap(flat) : n.tag ? [n] : []); x.v = view0; x.c = failed("not_signed", { at: Date.UTC(2026, 11, 25, 2) / 1000 }); return flat(vm.runInContext("fbLoginBody(v, c)", x)).map((n) => [n.tag, n.cls, n.txt].join("|")); };
  ok("r-sign:一句灰的加兩行,只有一顆主鈕(〔重新登入〕進來是〔確認登入〕)", JSON.stringify(row("r-sign", false)) === JSON.stringify(["err|calm|fb.err.notSigned", "cx-hint|fb.err.notSignedWhere|", "cx-hint|fb.err.notSignedDo|", "btn|btn-out|fb-retry"])
    && row("r-sign", true).filter((s) => s.startsWith("btn")).join() === "btn|btn-fill|fb-confirm", row("r-sign", false));
  ok("r-nokey:紅的一句、沒有第二行,一顆〔換金鑰〕(〔重新登入〕進來多〔確認登入〕);r-tested:一般句(不是失敗)、沒有第二行,只有〔確認登入〕",
    row("r-nokey", false).join() === "err||fb.err.noKey,btn|btn-out|fb-fix-key" && row("r-nokey", true).join() === "err||fb.err.noKey,btn|btn-fill|fb-confirm,btn|btn-quiet|fb-fix-key"
    && row("r-tested", false).join() === "do||fb.err.tested,btn|btn-out|fb-confirm" && row("r-tested", true).join() === "do||fb.err.tested,btn|btn-fill|fb-confirm" && ctx.FB_CALM.includes("r-tested"), [row("r-nokey", false), row("r-nokey", true), row("r-tested", false)]);
  ok("別的拒絕訊息照舊:紅的〔富邦不接受這次登入〕加三顆鈕", row("r-unknown", false)[0] === "err||fb.err.unknown" && row("r-unknown", false).filter((s) => s.startsWith("btn")).length === 3 && !row("r-unknown", false).join().includes("notSigned"), row("r-unknown", false)); }
ok("步驟中斷(只有 error、沒有 state)→ r-int", view(sc({ probe: { status: "failed", error: "INTERRUPTED", at: S } })) === "r-int");
ok("登入停住的每一個原因都有自己的一態", why.length === 9 && why.every((k) => k in ctx.FB_STOP_VIEW) && Object.keys(ctx.FB_STOP_VIEW).length === why.length, why);
ok("登入那一列的每一態都有錯誤句(r-setup-fail 那一列自己有)", Object.values(ctx.FB_PROBE_VIEW).concat(Object.values(ctx.FB_STOP_VIEW)).every((v) => v === "r-setup-fail" || ctx.FB_ERR_KEY[v]));

{ const a = new Function("return " + /^const TR_FB_REASON = (\{[^}]*\});/m.exec(trade)[1])(), i = trade.indexOf('["NO_FUTURES", "fb.err.noFut"]'), b = Object.fromEntries([...trade.slice(i, trade.indexOf("].map(", i)).matchAll(/\["([A-Z_]+)", "([a-zA-Z.]+)"\]/g)].map((m) => [m[1], m[2]]));
  ok("原因 → 句子:帳戶列與交給通知的那份逐一相同,每一類都在", why.every((k) => a[k]) && Object.keys(a).length === why.length && JSON.stringify(a) === JSON.stringify(Object.assign({}, a, b)) && Object.keys(b).length === why.length, [a, b]); }

// ── 兩個失敗來源:比較晚的那個說了算 ──
const stop = (reason, at, o) => sc(Object.assign({ probe: { status: "ok", state: "ok", at: S - 5000 }, worker: { status: "ok", at: S - 4990 }, login_stop: { reason, at } }, o || {}));
ok("下單程式停住了:worker 那段還寫著 ok 也不當完成", why.every((k) => view(stop(k, S - 60)) === ctx.FB_STOP_VIEW[k]));
ok("停住後按〔確認登入〕又沒過 → 看這一次的;過了 → 不再看停住那個", view(stop("NO_FUTURES", S - 60, { probe: { status: "failed", state: "timeout", at: S - 3 } })) === "r-net"
  && view(stop("NO_FUTURES", S - 60, { probe: { status: "ok", state: "ok", at: S - 3 } })) === "done");
ok("停住後換過金鑰(cert 較新、probe 清回 idle)→ r-ready,不再講舊的那個原因;還沒換 → 照講", view(stop("KEY_REVOKED", S - 60, { cert: { status: "ok", at: S - 10 }, probe: { status: "idle", at: null }, worker: { status: "idle", at: null } })) === "r-ready"
  && view(stop("KEY_REVOKED", S - 60, { probe: { status: "idle", at: null }, worker: { status: "idle", at: null } })) === "r-revoked");
ok("元件版本不對、重裝好了 → r-ready(接著登入),不停在安裝失敗", view(stop("VERSION", S - 60, { setup: { status: "ok", at: S - 10 } })) === "r-ready" && view(sc({ setup: { status: "ok", at: S - 1 }, probe: { status: "failed", state: "version", at: S - 3 } })) === "r-ready");

// ── 機器會收到什麼:用戶沒按的只有「裝元件」與「第一次登入」各一次 ──
{ const run = (c, F, view0) => { const sent = [], tr = [], x = vm.createContext({ Date: { now: () => NOW }, spSec: ctx.spSec, fbStep: (n) => sent.push(n), fbDown: () => false, trackFeature: (...a) => tr.push(a), Object, JSON });
    vm.runInContext("var FB; const FB_HOLD_MS = 10000, FB_FEATURE = " + JSON.stringify(ctx.FB_FEATURE) + ", FB_STUCK_MS = 1500000;" + ["fbBusy", "fbTrack", "fbTrackFail", "fbAdvance"].map((n) => cut(src, n)).join("\n")
      + "\nconst fbUpd = (sc) => (sc ? sc.updated_at : null); const fbRefill = (code) => { FB.phase = 'form'; FB.msg = { code }; };", x);
    x.FB = Object.assign(fbBlank(), { phase: "flow", openedAt: NOW - 60000 }, F || {}); x.c = c; x.v = view0 || fbcView(c, x.FB, NOW);
    vm.runInContext("fbAdvance(v, c); fbAdvance(v, c);", x); return { sent, tr, FB: x.FB }; };
  ok("沒裝 → 送一次 setup;裝好、沒登入過 → 送一次 probe", run(sc({ setup: { status: "idle", at: null } })).sent.join() === "setup" && run(sc()).sent.join() === "probe");
  const quiet = [...Object.keys(ctx.FB_PROBE_VIEW).filter((s) => s !== "version").map((s) => failed(s)), ...why.filter((k) => k !== "VERSION").map((k) => stop(k, S - 60)), stop("VERSION", S - 60), sc({ probe: { status: "ok", state: "ok", at: S } }), sc({ busy: "fubon_local:probe" })];
  ok("登入失敗過、登入停住、登入過了(不送 start)、有步驟在跑:一律不自己送任何一步", quiet.every((c) => run(c).sent.length === 0));
  ok("存著的那組沒了(no_credentials)→ 回表單整份重填", (() => { const r = run(failed("no_credentials")); return r.FB.phase === "form" && r.FB.msg.code === "NOT_BOUND" && r.sent.length === 0; })());
  ok("埋點:失敗帶類別、每開一次框一次;打開框之前就失敗的不算", JSON.stringify(run(failed("sdk_log")).tr) === JSON.stringify([["fubf_probe_fail", { why: "sdk_log" }]]) && run(sc({ probe: { status: "failed", state: "read", at: S - 600 } })).tr.length === 0);
  ok("原文:沒有任何地方自己送 start(只有〔再試一次〕)", [...src.matchAll(/fbStep\("start"\)/g)].length === 1 && /\(\) => fbStep\("start"\), "fb-retry"/.test(src)); }

// ── 表單 ──
const place = (code, capw) => fbMsgPlace({ code }, capw);
ok("錯掛在哪一格", ["PFX_INVALID", "PFX_TOO_LARGE", "READ_FAILED", "PFX_EXPIRED"].every((c) => place(c) === "pfx") && place("BAD_KEY") === "key" && place("PFX_PASSWORD") === "id" && place("PFX_PASSWORD", true) === "capw" && place("BAD_ID") === "id"
  && place("NO_PFX") === null && place("NO_CERT") === null && ["NO_SEAL", "NOT_OPEN", "BUSY", "REBOUND", "FAILED", "SENT"].every((c) => place(c) === "frame"));
ok("沒等到回條(SENT):講這台電腦沒回報、灰的,不講「沒有開始」;表單與刪紀錄檔都是", ctx.FB_FRAME_ERR.SENT === "pres.noMove" && /\(code === "BUSY" \|\| code === "SENT"\)/.test(src) && !/code === "SENT" \? "FAILED"/.test(src));
const F = (o) => Object.assign(fbBlank(), { apiKey: "k", id: "a123456789", picked: true }, o || {});
ok("主鈕:三格填好、身分證格式對才能按(小寫自動轉大寫算對);憑證密碼那一格出來了才要填", fbFormReady(F(), null) && !fbFormReady(F({ apiKey: " " }), null) && !fbFormReady(F({ id: "A12" }), null) && !fbFormReady(F({ picked: false }), null)
  && fbFormReady(F({ picked: false }), { picked: true }) && !fbFormReady(F({ capw: true }), null) && fbFormReady(F({ capw: true, caPw: "x" }), null));
ok("〔換金鑰〕沿用機器上那張憑證、不問身分證;〔換憑證〕只看憑證檔", fbFormReady(F({ fix: "key", id: "", picked: false }), { saved: true }) && !fbFormReady(F({ fix: "key", id: "", picked: false }), { saved: false }) && !fbFormReady(F({ fix: "key", apiKey: "" }), null)
  && fbFormReady(F({ fix: "cert", apiKey: "", id: "" }), null) && !fbFormReady(F({ fix: "cert", apiKey: "", id: "", picked: false }), { saved: true }));

// ── 連好之後 ──
{ const lib = rd("lib", "account_fubon.py");
  ok("讀帳失敗那一行:同月多空並存看 reason、下單程式沒在跑看標記,其他一律同一句,不出原文", fbAcctErrKey({ msg: "x", reason: "BOTH_SIDES" }) === "fb.acct.bothSides" && /\[fubon_worker_down\]/.test(lib) && fbAcctErrKey({ msg: "[fubon_worker_down] x" }) === "fb.acct.down"
    && fbAcctErrKey({ msg: "Traceback" }) === "fb.acct.readFail" && fbAcctErrKey(null) === "fb.acct.readFail" && /if \(id === "fubon"\) sub\.appendChild\(errLine\(t\(fbAcctErrKey\(e\.error\)\)\)\);/.test(trade));
  const acct = (a, readAt) => ({ account: { read_at: readAt, venues: { fubon: a } } }), w = sc({ worker: { status: "ok", at: S - 20 } });
  ok("完成頁權益:有數字寫數字(0 也是)、還沒輪到就等、等過頭寫「—」", fbEqView(acct({ equity: 0 }, S), w, NOW).v === 0 && fbEqView(acct({}, S - 60), w, NOW).wait === true && JSON.stringify(fbEqView(acct({}, S), w, NOW)) === "{}"
    && JSON.stringify(fbEqView(null, w, NOW + ctx.FB_EQ_WAIT_MS)) === "{}");
  const add = (id, a) => ({ account: { read_at: S, venues: { okx: { equity: 9 }, [id]: a } } });
  ok("完成頁權益:加開的富邦照它的帳戶 id 找,別家的數字不拿", fbEqView(add("fubon__a2", { equity: 5 }), w, NOW).v === 5 && fbEqView(add("fubon__x", { equity: 5 }), w, NOW).v === undefined && fbEqView(add("okx__a3", { equity: 5 }), w, NOW).v === undefined);
  const x = vm.createContext({ spSec: ctx.spSec });
  vm.runInContext("const FUBON = 'fubon';" + /^const fbEntry = .*$/m.exec(src)[0] + "\n" + /^const fbConn = .*$/m.exec(src)[0] + "\n" + ["fbWip", "fbLoginStopped", "fbRetryAt"].map((n) => cut(src, n)).join("\n") + "\nthis.o = { fbWip, fbLoginStopped, fbRetryAt };", x);
  const rep = (c, a) => ({ fubon_connect: c, account: { venues: { fubon: a || {} } } }), on = sc({ worker: { status: "ok", at: S } }), o = x.o;
  ok("帳戶列:開通中／登入停了／自動重試中 互斥;沒有回報三個都不是", o.fbWip(rep(sc())) && !o.fbWip(rep(on)) && !o.fbWip(null) && !o.fbLoginStopped(null) && o.fbRetryAt(null) === null
    && o.fbLoginStopped(rep(stop("UNKNOWN", S))) && o.fbRetryAt(rep(Object.assign(stop("UNKNOWN", S), { login_retry: { retry_at: S + 60 } }))) === null
    && o.fbRetryAt(rep(Object.assign({}, on, { login_retry: { retry_at: S + 60 } }))) === S + 60 && o.fbRetryAt(rep(on, { waiting: "login_retry" })) === 0 && o.fbRetryAt(rep(on)) === null); }

// ── 字 ──
const STR = new Function(rd("shell", "renderer", "strings.js") + "\nreturn STRINGS;")();
ok("聲明書那幾句不寫哪一天會好(待審多久富邦沒公布);表單第 1 步先講簽署、再權限、再網路", ["zh", "en"].every((l) => ["fb.sign", "fb.net", "fb.err.notSigned", "fb.err.notSignedWhere", "fb.err.notSignedDo"].every((k) => STR[l][k] && !/\{date\}|明天|隔天|tomorrow|next day/i.test(STR[l][k])))
  && src.includes('["fb.sign", "fb.perm", "fb.net"].map('));
const used = new Set([src, trade, rd("shell", "renderer", "handoff.js")].flatMap((s) => [...s.matchAll(/"((?:fb|sp|cx|cap|pres|side|tr|ho|del|set|env)\.[A-Za-z0-9.]+)"/g)].map((m) => m[1])).filter((k) => /^fb\./.test(k))
  .concat([...src.matchAll(/"((?:sp|cx|cap|pres|side|tr|del|set|env)\.[A-Za-z0-9.]+)"/g)].map((m) => m[1]), ["ho.err.localBroker", "tr.ov.brokerFubon", "tr.quote.short.fubon"]));
const miss = [...used].filter((k) => typeof STR.zh[k] !== "string" || !STR.zh[k] || typeof STR.en[k] !== "string" || !STR.en[k]);
ok("畫面用到的字 zh／en 都有(" + used.size + " 個)", used.size > 60 && miss.length === 0, miss);
const idle = Object.keys(STR.zh).filter((k) => /^fb\./.test(k) && ![src, trade, rd("shell", "renderer", "handoff.js"), rd("shell", "main.js")].some((s) => s.includes('"' + k + '"')));
ok("沒有寫了沒人用的 fb.* 字", idle.length === 0, idle);
{ const mine = Object.keys(STR.zh).filter((k) => /^fb\./.test(k)), ph = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join();
  ok("富邦的字不提別家、不露內部代號、兩語的代入值一樣", mine.every((k) => !/永豐|統一|群益|SinoPac|President|Capital Futures|fubon-neo|fubon_|[A-Z]{3,}_[A-Z]{3,}/.test(STR.zh[k] + STR.en[k]) && ph(STR.zh[k]) === ph(STR.en[k])), mine.filter((k) => /永豐|統一|群益|SinoPac|President|Capital Futures|fubon-neo|fubon_|[A-Z]{3,}_[A-Z]{3,}/.test(STR.zh[k] + STR.en[k]) || ph(STR.zh[k]) !== ph(STR.en[k]))); }

// ── 接線 ──
{ const tele = rd("shell", "telemetry.js"), names = Object.values(ctx.FB_FEATURE).concat("fubf_probe_fail");
  ok("五個埋點名字都在 telemetry.js 的名單裡", names.length === 5 && names.every((n) => tele.includes('"' + n + '"')), names);
  const idx = rd("shell", "renderer", "index.html"); ok("index.html 載入 fubon.js,在 sinopac.js 之後", idx.indexOf('src="fubon.js"') > idx.indexOf('src="sinopac.js"') && idx.indexOf('src="sinopac.js"') > 0);
  const ho = rd("shell", "renderer", "handoff.js"), maps = [new Map(), new Map()];
  const ask = new Function("window", "HO_UD", "HO_LB", cut(ho, "hoUdAsk") + "; return hoUdAsk;")({ blave: { transferUpCheck: async (n) => ({ ok: n === "free", error: { lb: "USES_LOCAL_BROKER", ud: "USES_USERDATA" }[n] }) } }, ...maps);
  ["lb", "ud", "free"].forEach(ask);
  setTimeout(() => {
    ok("送上雲端:下單走富邦的,畫鈕時就問到、按了不開確認框、講那一句;主行程那一道的代號也有同一句", JSON.stringify([...maps[1]]) === JSON.stringify([["lb", true], ["ud", false], ["free", false]]) && JSON.stringify([...maps[0]]) === JSON.stringify([["lb", false], ["ud", true], ["free", false]])
      && /HO_LB\.get\(id\) === true\) \{ hoNoteOnly\("ho\.err\.localBroker"\); return; \}/.test(ho) && /USES_LOCAL_BROKER: "ho\.err\.localBroker"/.test(ho));
    console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0); }, 20); }
