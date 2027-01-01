// shell/main.js 的 p1Pick:本機 P1 通知要發哪幾則、水位線推到哪。
// 從 main.js 把原文切出來跑(純函式,不依賴 electron)。跑法:node tests/check_shell_p1_notify.js
const fs = require("fs"), path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8");
const a = src.indexOf("const P1_TYPES"), b = src.indexOf("function p1Sync()");
if (a < 0 || b < 0) { console.log("FAIL  找不到 p1Pick 的原文"); process.exit(1); }
const path_ = path, app = { getPath: () => "/nonexistent" };   // 切出來的那段有 notifiedPath / p1Load 用到
const TT = require("../shell/traytext.js");   // main.js 頂端 require 的那一份(VENUE_ID、autoHalt、readFailing)
eval(src.slice(a, b).replace(/^const /gm, "var ").replace(/^let /gm, "var "));
const FB_PROD = /^const p1FbProd = .*\nconst p1Prod = .*\n/m.exec(src)[0];   // 富邦的通知寫商品名
let red = 0;
const t = (name, ok, why) => { console.log((ok ? "PASS  " : "FAIL  ") + name); if (!ok) { red++; if (typeof why === "string" && why.trim()) console.log("      " + why); } };
const NOW = 1_800_000_000, ev = (id, type, payload, ago = 10) => ({ id, ts: NOW - ago, type, payload });
const types = (o) => o.show.map((e) => e.type + ":" + e.id).join(",");

let o = p1Pick([ev(5, "order_error", { symbol: "BTCUSDT" }), ev(9, "halt", { source: "reconciler" })], null, NOW);
t("第一次跑(沒水位線):只記不發,水位線=最大 id", o.show.length === 0 && o.mark === 9);
t("沒水位線、也沒事件:水位線落 0(下次的新事件才會發)", p1Pick([], null, NOW).mark === 0);
o = p1Pick([ev(5, "order_error"), ev(9, "halt", { source: "reconciler" }), ev(12, "execution_stuck", { symbol: "ETHUSDT" })], 9, NOW);
t("只發水位線以上的", types(o) === "execution_stuck:12" && o.mark === 12);
o = p1Pick([ev(20, "halt", { source: "portfolio" }), ev(21, "order_error", { symbol: "BTCUSDT" })], 12, NOW);
t("halt / order_error 不從 events 來(lib/events.py 禁寫;走狀態檔現況),水位線照推", o.show.length === 0 && o.mark === 21);
o = p1Pick([ev(30, "exchange_unreachable"), ev(31, "strategy_failed"), ev(32, "bar_stale")], 22, NOW);
t("P2 不發,水位線照推", o.show.length === 0 && o.rem.length === 0 && o.mark === 32);
// spec halt-silent-b(Wei 12-15 裁示 1):讀不到滿 30 分每一家都升 P1、模擬除外;這種事件不走一般通知,交給重複提醒(p1RemindEvents)
o = p1Pick([ev(33, "exchange_unreachable", { venue: "capital", minutes: 30 }), ev(34, "exchange_unreachable", { venue: "okx", minutes: 29 }),
  ev(35, "exchange_unreachable", { venue: "okx", minutes: 600 }), ev(36, "exchange_unreachable", { venue: "paper", minutes: 600 }), ev(37, "exchange_unreachable", { venue: "sinopac", minutes: 25 }),
  ev(38, "exchange_unreachable", { venue: "sinopac", minutes: 30 }), ev(39, "exchange_unreachable", { venue: "Bad!", minutes: 300 })], 32, NOW);
t("讀不到 ≥30 分(每一家)交給重複提醒;29 分、模擬、永豐 25 分那則、壞 venue 都不收;一般通知一則都不發", o.show.length === 0 && o.rem.map((e) => e.id).join() === "33,35,38" && o.mark === 39);
o = p1Pick([ev(40, "exchange_recovered", { venue: "okx", gated: true }), ev(41, "exchange_recovered", { venue: "okx" }), ev(42, "exchange_recovered", { venue: "okx", gated: true }, 3600)], 39, NOW);
t("接回:只收 gated 的(過了帳戶守門);沒帶 gated 的舊版與超過 15 分鐘的不收", o.rem.map((e) => e.id).join() === "40" && o.show.length === 0);
t("p1Event 不再含讀不到(走重複提醒,不跟事件 2 小時一則的節奏重發)", !p1Event({ type: "exchange_unreachable", payload: { venue: "okx", minutes: 600 } }));
t("通知標題:反覆卡住代入帳戶名,其他照 head", /const title = hangAcct \? head\.replace\("\{name\}", \(\) => hangAcct \+ [^\n]*\) : head;/.test(src)
  && /notifTitle\(tmLabels\.notifPrefixLocal, title \+/.test(src));
{ // 多帳戶:只停了那一個帳戶,標題講是哪一個、內文講其他照常;單帳戶(沒帶 account)照整台的字
  var tmLabels = { brokerCapital: "群益", brokerPresident: "統一", brokerSinopac: "永豐", moneyPaper: "模擬" };
  const remVenueSrc = /^const remVenue = [\s\S]*?;\n/m.exec(src)[0], remVenue = eval("(" + remVenueSrc.replace(/^const remVenue = /, "").replace(/;\n$/, "") + ")");
  const require_ = require, fn = new Function("remVenue", "require", /^const P1_ACCT_TYPES = .*$/m.exec(src)[0] + /function p1HangAcct\(e, r\) \{[\s\S]*?\n\}/.exec(src)[0] + "; return p1HangAcct;")(remVenue, (m) => require_(m === "./daemon" ? "../shell/daemon.js" : m));
  const r = { trade_accounts: [{ id: "binance", name: "" }, { id: "binance__a2", name: "帶單 A" }, { id: "okx__a3", name: "壞\n名" }] }, h = (account) => fn({ type: "reconciler_hang_halted", payload: account === undefined ? {} : { account } }, r);
  t("反覆卡住的帳戶名:有取名用它;沒取名、名字不合格、清單裡沒有就寫交易所名;沒帶 account、id 不合格、別的型別 = 整台的字",
    h("binance__a2") === "帶單 A" && h("binance") === "Binance" && h("okx__a3") === "OKX" && h("sinopac__a4") === "永豐"
    && h() === "" && h("../x") === "" && h(7) === "" && fn({ type: "reconciler_hang_halted", payload: null }, r) === "" && fn({ type: "halt", payload: { account: "binance__a2" } }, r) === "" && fn({ type: "reconciler_hang_halted", payload: { account: "binance__a2" } }, null) === "Binance");
  t("…送單途中卡住或中斷(execution_interrupted)也認,沒帶 account 照整台的字",
    fn({ type: "execution_interrupted", payload: { account: "binance__a2", cause: "hang", keys: "BTCUSDT#market(market)" } }, r) === "帶單 A"
    && fn({ type: "execution_interrupted", payload: { keys: "BTCUSDT" } }, r) === "");
  { // 成品標題:跑 main.js 那一行本身,字取 zh.po／en.po 現行那句
    const titleSrc = /const title = (hangAcct[^\n]*? : head);/.exec(src)[1];
    const po = (lang) => /msgid "tm\.evHangHaltedAcct"\nmsgstr "([^"]*)"/.exec(fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", lang + ".po"), "utf8"))[1];
    const title = (lang, name) => new Function("head", "hangAcct", "uiLang", "return " + titleSrc)(po(lang), name, lang);
    t("…成品標題:英數結尾的帳戶名跟中文之間空一格,中文結尾與英文介面不多空格;名字裡的 $& 原樣",
      title("zh", "帶單 A") === "帶單 A 已自動暫停" && title("zh", "Binance") === "Binance 已自動暫停" && title("zh", "OKX 2") === "OKX 2 已自動暫停" && title("zh", "主帳") === "主帳已自動暫停"
      && title("en", "Binance") === "Binance auto-paused" && title("en", "主帳") === "主帳 auto-paused" && title("zh", "$&") .indexOf("$&") === 0, [title("zh", "帶單 A"), title("zh", "Binance"), title("en", "Binance")]);
  }
  t("…接線:標題代入帳戶名、內文走 _acct_n、60 秒節流照帳戶分",
    /const variant = hang \? [^\n]*\n\s*: hangAcct \? \(e\.payload\.cause === "hang" \? "_hang_acct" : "_acct"\) : star \? "_star" : mcr/.test(src)
    && /const hang = !hangAcct && e\.type === "execution_interrupted"/.test(src)
    && new Set(["okx", "okx__a2", "okx__a2"].map((account) => p1Throttle({ type: "execution_interrupted", payload: { account, keys: "BTCUSDT" } }))).size === 2);
}
{ // 門檻:main.js、trade.js、api 三份同一個數字(UNREACHABLE_P1_MIN)
  const num = (s, re) => { const m = re.exec(s); return m ? Number(m[1]) : null; };
  const trSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const mainMin = num(src, /^const P1_UNREACH_MIN = (\d+);/m), trMin = num(trSrc, /^const TR_EX_UNREACH_P1_MIN = (\d+);/m);
  t("讀不到升 P1 的門檻:main.js 與 trade.js 同一個數字(30)", mainMin === 30 && mainMin === trMin && P1_UNREACH_MIN === mainMin);
  const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "agent_events.py");
  if (!fs.existsSync(apiPy)) console.log("SKIP  api 端讀不到門檻比對(需要 monorepo 版面或 BLAVE_API_DIR)");
  else { const apiMin = num(fs.readFileSync(apiPy, "utf8"), /^UNREACHABLE_P1_MIN = (\d+)$/m);
    t("…api agent_events.UNREACHABLE_P1_MIN 也是同一個數字(api 還沒上就紅,出貨順序 api 先)", apiMin != null && apiMin === mainMin); } }
o = p1Pick([ev(40, "machine_restart_stopped", {}, 3600), ev(41, "machine_restart_stopped", {}, 60)], 32, NOW);
t("超過 15 分鐘的舊事件不發", types(o) === "machine_restart_stopped:41" && o.mark === 41);
t("舊型別 downtime_paused 不再發(被 machine_restart_stopped 取代),水位線照推", (() => { const x = p1Pick([ev(45, "downtime_paused", {})], 41, NOW); return x.show.length === 0 && x.mark === 45; })());
t("events 裡的 P1 型別都認得", ["execution_interrupted", "execution_stuck", "machine_restart_stopped", "venue_login_blocked"]
  .every((ty, i) => p1Pick([ev(100 + i, ty, {})], 50, NOW).show.length === 1));
t("改用市價單送出是 P2:本機不叫,水位線照推", (() => { const x = p1Pick([ev(110, "execution_fallback_market", { symbol: "BTCUSDT" })], 50, NOW); return x.show.length === 0 && x.mark === 110; })());
o = p1Pick([null, 7, { id: "x", type: "halt" }, { id: 60, type: 3 }, ev(61, "execution_stuck", null)], 50, NOW);
t("壞資料不炸、好的照發", types(o) === "execution_stuck:61" && o.mark === 61);
t("events 不是陣列:不動", (() => { const x = p1Pick(undefined, 61, NOW); return x.show.length === 0 && x.mark === 61; })());
// — halt / 拒單:從狀態檔現況推導(形狀照 runtime/portfolio_reporter.build_report:halt = {halted, at, reason, source},
//   order_errors = [{ts, symbol, error}])—
const R = (halt, errs) => ({ halt, order_errors: errs || [], venues: {} });
let s0 = p1FromState(R({ halted: true, at: NOW - 5, source: "reconciler" }, [{ ts: NOW - 3, symbol: "BTCUSDT", error: "x" }]), { halt: null, err: null }, NOW);
t("狀態:第一次跑只記不發", s0.show.length === 0 && s0.halt === NOW - 5 && s0.err === NOW - 3);
t("狀態:第一次跑、什麼都沒有 → 水位線落 0", (() => { const x = p1FromState(R({ halted: false }), { halt: null, err: null }, NOW); return x.halt === 0 && x.err === 0 && !x.show.length; })());
s0 = p1FromState(R({ halted: true, at: NOW - 5, source: "reconciler", reason: "3 strikes" }), { halt: 0, err: 0 }, NOW);
t("狀態:自動 HALT → 發一則,水位線=at", s0.show.map((e) => e.type).join() === "halt" && s0.halt === NOW - 5);
t("狀態:同一個 HALT 下一輪不再發", p1FromState(R({ halted: true, at: NOW - 5, source: "reconciler" }), { halt: NOW - 5, err: 0 }, NOW).show.length === 0);
t("狀態:用戶自己按的暫停不發(但水位線照推)", (() => { const x = p1FromState(R({ halted: true, at: NOW - 5, source: "desktop ui" }), { halt: 0, err: 0 }, NOW); return !x.show.length && x.halt === NOW - 5; })());
t("狀態:沒有 source 的 HALT 不發", p1FromState(R({ halted: true, at: NOW - 5 }), { halt: 0, err: 0 }, NOW).show.length === 0);
t("狀態:解除後再次自動 HALT(at 變大)會再發", p1FromState(R({ halted: true, at: NOW - 1, source: "portfolio" }), { halt: NOW - 500, err: 0 }, NOW).show.length === 1);
s0 = p1FromState(R({ halted: false }, [{ ts: NOW - 100, symbol: "A" }, { ts: NOW - 50, symbol: "ETHUSDT@spot" }, { ts: NOW - 5000, symbol: "OLD" }, null, { ts: "x" }]), { halt: 0, err: NOW - 200 }, NOW);
t("狀態:新的拒單各發一則、帶標的;舊的與壞的不發", s0.show.map((e) => e.payload.symbol).join() === "A,ETHUSDT@spot" && s0.err === NOW - 50);
t("狀態:拒單超過 15 分鐘只推水位線", (() => { const x = p1FromState(R({ halted: false }, [{ ts: NOW - 2000, symbol: "A" }]), { halt: 0, err: 0 }, NOW); return !x.show.length && x.err === NOW - 2000; })());
t("狀態:毫秒時間戳也認得", p1FromState(R({ halted: true, at: (NOW - 5) * 1000, source: "reconciler" }), { halt: 0, err: 0 }, NOW).show.length === 1);
t("狀態:report 缺欄位不炸", (() => { try { p1FromState({}, { halt: 0, err: 0 }, NOW); p1FromState(null, { halt: null, err: null }, NOW); return true; } catch (_) { return false; } })());
// — 真實形狀(稽核 M1'):halt.at = lib/guard.py 的 datetime.now(timezone.utc).isoformat()(帶 +00:00、微秒);
//   拒單 ts = lib/portfolio.py 的 datetime.utcnow().isoformat()(**不帶時區的 UTC**)。整支用 TZ=Asia/Taipei 跑也要過。
const isoAware = (sec) => new Date(sec * 1000).toISOString().replace("Z", "") + "000+00:00";   // 2026-…T03:39:08.940000+00:00
const isoNaive = (sec) => new Date(sec * 1000).toISOString().replace("Z", "") + "123";          // 2026-…T03:39:08.940123
s0 = p1FromState(R({ halted: true, at: isoAware(NOW - 5), source: "reconciler", reason: "x" }, [{ ts: isoNaive(NOW - 3), symbol: "BTCUSDT", exchange: "binance", error: "rejected" }]), { halt: 0, err: 0 }, NOW);
t("真實形狀:ISO 字串的 HALT 與拒單都會發", s0.show.map((e) => e.type).join() === "halt,order_error" && Math.abs(s0.halt - (NOW - 5)) < 0.01 && Math.abs(s0.err - (NOW - 3)) < 0.01);
t("真實形狀:不帶時區的拒單 ts 當 UTC(不是本地時間——台北會差 8 小時而被 15 分鐘門檻吃掉)", Math.abs(p1Sec(isoNaive(NOW)) - NOW) < 0.01 && Math.abs(p1Sec(isoAware(NOW)) - NOW) < 0.01);
t("真實形狀:同一輪再來一次不重發", p1FromState(R({ halted: true, at: isoAware(NOW - 5), source: "reconciler" }, [{ ts: isoNaive(NOW - 3), symbol: "BTCUSDT" }]), { halt: s0.halt, err: s0.err }, NOW).show.length === 0);
t("真實形狀:解除後同秒再 HALT 靠微秒分得開", p1Sec("2026-09-21T03:39:08.940001+00:00") > p1Sec("2026-09-21T03:39:08.940000+00:00"));
t("時間解析:垃圾不炸、回 NaN", [null, undefined, "", "yesterday", {}, []].every((v) => Number.isNaN(p1Sec(v))));
{ const tr = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  t("畫面交給主行程的字:重開那一型用定稿標題與 P1 內文(不講時間);舊的 downtime_paused 標籤退場",
    /ev_machine_restart_stopped: t\("tr\.ov\.evRestartStopped"\), ev_machine_restart_stopped_n: t\("tm\.evRestartStoppedNote"\), ev_machine_restart_stopped_paper_n: t\("tm\.evRestartStoppedNotePaper"\), ev_machine_restart_stopped_hl_n: t\("tm\.evRestartStoppedNoteHl"\)/.test(tr) && !/ev_downtime_paused/.test(tr + src)); }
t("每個 P1 型別在 tmLabels 都有標題與註解", P1_TYPES.every((ty) => src.includes("ev_" + ty + ":") && src.includes("ev_" + ty + "_n:")));
// — 下單結果不明(canon notifications §3 order_unconfirmed):order_errors[] 帶 kind 的那列分型,帶策略名與 stuck;沒 kind 的照舊是拒單
s0 = p1FromState(R({ halted: false }, [{ ts: NOW - 30, symbol: "BTCUSDT", kind: "order_unconfirmed", strategies: ["btc_trend"] },
  { ts: NOW - 20, symbol: "BTCUSDT", kind: "order_unconfirmed", stuck: true, strategies: ["btc_trend"] },
  { ts: NOW - 10, symbol: "ETHUSDT", strategies: ["a", "b"] }, { ts: NOW - 5, symbol: "SOLUSDT", kind: "halt" }]), { halt: 0, err: 0 }, NOW);
t("狀態:kind=order_unconfirmed 分成自己的型別、帶 stuck;沒 kind 或別的 kind 照舊拒單",
  s0.show.map((e) => e.type + (e.payload.stuck ? "!" : "")).join() === "order_unconfirmed,order_unconfirmed!,order_error,order_error");
{ const row = (x) => p1FromState(R({ halted: false }, [{ ts: NOW - 5, symbol: "BTCUSDT", ...x }]), { halt: 0, err: 0 }, NOW), n = (x) => row(x).show.length, U = { kind: "order_unconfirmed", stuck: true };
  t("重複提醒是 P2:拒單的 reminder、結果不明帶 days 的都不叫,水位線照推", n({ reminder: true, since: "x" }) === 0 && n({ ...U, days: 1 }) === 0 && n({ ...U, days: 14 }) === 0 && row({ ...U, days: 3 }).err === NOW - 5);
  t("…第一次拒單、一小時那則、全部平倉沒平到、days 不是正整數:照叫", n({ since: "x" }) === 1 && n({ reminder: "true" }) === 1 && n(U) === 1 && n({ ...U, days: 3, close_all: true }) === 1 && n({ ...U, days: 0 }) === 1 && n({ ...U, days: "3" }) === 1); }
t("狀態:策略名帶進 payload", s0.show[0].payload.strategies.join() === "btc_trend" && s0.show[2].payload.strategies.join() === "a,b");
t("order_unconfirmed 是 P1 型別、但不從 events 來", P1_TYPES.includes("order_unconfirmed") && !P1_EVENT_TYPES.includes("order_unconfirmed")
  && p1Pick([ev(70, "order_unconfirmed", {})], 61, NOW).show.length === 0);
var tmLabels = {}; tmLabels.stratOne = "策略 {name}"; tmLabels.stratTwo = "策略 {a}、{b}"; tmLabels.stratMany = "{name} 等 {n} 支策略"; tmLabels.withStrat = "{strat}：{note}";
t("通知內文:一支、兩支、三支以上、沒有策略", p1WithStrat(["a"], "N") === "策略 a：N" && p1WithStrat(["a", "b"], "N") === "策略 a、b：N"
  && p1WithStrat(["a", "b", "c"], "N") === "a 等 3 支策略：N" && p1WithStrat([], "N") === "N" && p1WithStrat(undefined, "N") === "N");
// 0.1.46:策略寫名稱(呼叫端給 label,同一份規則讀不到就是代號);zh 範本包「」
tmLabels.stratOne = "策略「{name}」"; tmLabels.stratTwo = "策略「{a}」、「{b}」"; tmLabels.stratMany = "「{name}」等 {n} 支策略";
const lbl = (c) => ({ a: "台指期 籌碼", b: "b" }[c] || c);
t("通知內文:策略名經 label 換成名稱、zh 包「」;沒 label 照舊代號", p1WithStrat(["a"], "N", lbl) === "策略「台指期 籌碼」：N"
  && p1WithStrat(["a", "b"], "N", lbl) === "策略「台指期 籌碼」、「b」：N" && p1WithStrat(["a"], "N") === "策略「a」：N");
t("系統通知:market_hold 這種只帶單一 strategy 的也帶策略,名稱照 p1StratLabel",
  /body: p1WithStrat\(e\.payload && \(Array\.isArray\(e\.payload\.strategies\) \? e\.payload\.strategies : typeof e\.payload\.strategy === "string" \? \[e\.payload\.strategy\] : null\), note, p1StratLabel\)/.test(src));
// 台指期時鐘量不到(tw_clock_unchecked):自成型別;內文照列上的 clock 選三句之一(far 才講新倉暫停,同 api _CLOCK_UNCHECKED_EN);
// 冷卻同 api:交易所＋標的＋原因去數字,3600 秒(r3 Y2、Y3)
{ const U = (o) => ({ ts: NOW - 4, symbol: "TMF", exchange: "president", kind: "tw_clock_unchecked", error: "這台電腦的時鐘快了約 3 小時。", ...o });
  const st1 = (rows) => p1FromState(R({ halted: false }, rows), { halt: 0, err: 0 }, NOW).show;
  const [a, b, c, d] = [st1([U({ clock: "unmeasured" })]), st1([U({ clock: "far" })]), st1([U({ clock: "far_halt" })]), st1([U({ clock: "bogus" })])];
  t("tw_clock_unchecked:P1 型別、不從 events 來;payload 帶認得的 clock、不帶機器句",
    a.length === 1 && a[0].type === "tw_clock_unchecked" && a[0].payload.clock === "unmeasured" && b[0].payload.clock === "far"
    && c[0].payload.clock === "far_halt" && !("clock" in d[0].payload) && !("error" in a[0].payload)
    && P1_TYPES.includes("tw_clock_unchecked") && !P1_EVENT_TYPES.includes("tw_clock_unchecked"));
  { const K = ["position_left_open", "order_records_unread", "hand_close_broken", "close_book_unclear", "close_seen_filled", "book_unplaced", "settings_unread_all"];
    const shown = K.map((kind) => st1([{ ts: NOW - 4, symbol: kind === "position_left_open" || kind === "book_unplaced" ? "BTCUSDT" : kind.startsWith("close_") ? "TMF" : "*", exchange: "okx", kind, error: "close-all: 那一句" }])[0] || { payload: {} });
    t("帳本、紀錄與設定那七種:自成型別、不叫下單失敗;symbol 是 * 的標題不帶標的;內文照機器那句、不帶 close-all",
      shown.map((e) => e.type).join() === K.join() && shown.map((e) => e.payload.symbol).join() === "BTCUSDT,*,*,TMF,TMF,BTCUSDT,*" && /e\.payload\.symbol !== "\*" \?/.test(src)
      && shown.map((e) => e.payload.say).join() === K.map(() => "那一句").join() && K.every((k) => P1_TYPES.includes(k) && !P1_EVENT_TYPES.includes(k)));
    // 下單設定讀不到:平倉照送的那型(P2)不叫,也不落成下單失敗;修好後補標 released 的不叫
    t("settings_unread:真帳戶、模擬帳戶都不叫;什麼都不送的那型模擬帳戶不叫", ["okx", "paper"].every((exchange) => !st1([{ ts: NOW - 4, symbol: "*", exchange, kind: "settings_unread", error: "新倉先不送，平倉與停損照常。" }]).length)
      && !st1([{ ts: NOW - 4, symbol: "*", exchange: "paper", kind: "settings_unread_all", error: "x" }]).length);
    // 讀不到手動平倉紀錄:名單有標的才叫(P1);空的只停新倉,模擬帳戶都不叫
    const hu = (symbols, exchange = "okx") => st1([{ ts: NOW - 4, symbol: "*", exchange, kind: "hand_close_unread", ...(symbols === undefined ? {} : { symbols }), error: "那一句" }]);
    t("hand_close_unread:有標的叫自己的型別、內文照機器那句;名單空的、模擬帳戶不叫", hu("BTCUSDT,TMF").length === 1 && hu("BTCUSDT@spot")[0].type === "hand_close_unread" && hu("BTCUSDT")[0].payload.say === "那一句"
      && P1_TYPES.includes("hand_close_unread") && !P1_EVENT_TYPES.includes("hand_close_unread") && ![hu(undefined), hu(""), hu(" , "), hu("BTCUSDT", "paper")].some((x) => x.length));
    const sf = (o) => st1([{ ts: NOW - 4, symbol: "TMF", exchange: "sinopac", kind: "close_seen_filled", error: "close-all: 那一句", ...o }]).length;
    t("當作成交的平倉:再按全部平倉那列(silent)不叫;讀不到下單紀錄帶 silent 照叫(同 api);每一筆都叫,不進 60 秒節流", sf() === 1 && sf({ silent: true }) === 0
      && st1([{ ts: NOW - 4, symbol: "TMF", kind: "order_records_unread", silent: true, error: "x" }]).length === 1 && /if \(e\.type !== "close_seen_filled" && Date\.now\(\) - \(p1LastShown\[throttle\]/.test(src));
    // 帳戶少了、紀錄已扣:自己的型別、內文是機器那句,不是下單失敗;P2 不亮數字;模擬帳戶不叫
    { const ls = (o) => st1([{ ts: NOW - 4, symbol: "BTCUSDT", exchange: "okx", kind: "ledger_short", side: "long", qty: 0.1, unit: "base", mixed: true, paused: false, error: "那一句", ...o }]), one = ls();
      t("ledger_short:自己的型別、內文照機器那句、不算 P1;模擬帳戶不叫", one.length === 1 && one[0].type === "ledger_short" && one[0].payload.say === "那一句" && p2Notify(one[0]) && !P1_TYPES.includes("ledger_short") && ls({ exchange: "paper" }).length === 0);
      t("…全部平倉平得比紀錄少(close_all)、帳戶裡還有部位的亮數字;只剩停損停利單、一般扣帳、現貨少賣照舊", ["position", "both"].every((rest) => { const e = ls({ close_all: true, rest }); return e.length === 1 && e[0].type === "ledger_short" && !p2Notify(e[0]) && e[0].payload.say === "那一句"; })
        && [{ close_all: true }, { close_all: true, rest: "stops" }, { rest: "both" }, { close_all: "true", rest: "both" }, { close_all: true, rest: "both", symbol: "ETHUSDT@spot", coin: "ETH" }].every((o) => p2Notify(ls(o)[0])) && ls({ close_all: true, rest: "both", exchange: "paper" }).length === 0);
      t("…紀錄沒扣、出場後還有剩也各是自己的型別", ["ledger_short_unsure", "ledger_back", "exit_leftover", "netted_writeoff"].every((kind) => { const e = ls({ kind }); return e.length === 1 && e[0].type === kind && p2Notify(e[0]) && !P1_TYPES.includes(kind) && ls({ kind, exchange: "paper" }).length === 0; })); }
    // 機器端那一列最長 300 字(lib/portfolio._record_order_error):最後一步(取消停損)不能被切掉
    { const s = "a".repeat(296) + "LAST"; t("ledger_short:300 字的句子整句進通知,最後一步還在", st1([{ ts: NOW - 4, symbol: "BTCUSDT", exchange: "okx", kind: "ledger_short", error: s }])[0].payload.say === s); }
    // 跑真的 p1Sync:60 秒節流照帳戶分,沒帶帳戶的照交易所
    { const body = FB_PROD + src.slice(src.indexOf("const P1_MERGE = "), src.indexOf("\n/* 點了併成一則")) + "\n" + src.slice(src.indexOf("function p1Sync()"), src.indexOf("\n/* 重複提醒那三則的字")), ci = src.indexOf("function p1CloseAcct("), cutClose = src.slice(ci, src.indexOf("\n}\n", ci) + 2).replace('require("./daemon")', "D0");
      const all = (rows, accts, lab, halt, evs) => { const out = [], N = Object.assign(function (x) { out.push(x); return { on() {}, show() {} }; }, { isSupported: () => true });
        const _tradeHost = { status: () => ({ alive: true, report: { halt: halt || { halted: false }, events: evs || [], order_errors: rows, ...(accts ? { trade_accounts: accts } : {}) } }) }, tmLabels = { ...Object.fromEntries(P1_SAY_KINDS.map((k) => ["ev_" + k, "標題"])), ...lab }, uiLang = "zh", p1LastShown = {}, p1ErrCool = {}, p1Alive = new Set(), app = {}, BrowserWindow = {}, p1StratLabel = null;
        const Date = class extends globalThis.Date { static now() { return NOW * 1000; } }, Notification = N, p1Save = () => {}, p1Remind = () => ({ show: [], rem: {} }), p1RemindEvents = p1Remind, remLabelsIn = () => false, remNotify = () => {}, notifWatch = () => {}, showMain = () => {}, tradePaperOnly = () => false, venueName = String, p1HangAcct = () => "", D0 = require("../shell/daemon.js"), remVenue = TT.venueLabel;
        const p1CloseAcct = eval("(" + cutClose + ")"), rhs = (n) => { const i = src.indexOf("const " + n + " = ") + n.length + 9; return src.slice(i, src.indexOf(";\n", i)); }, p1LeftNote = eval(rhs("p1LeftNote")), p1StreakNote = eval(rhs("p1StreakNote")), si = src.indexOf("function p1SpotSay("), p1SpotSay = eval("(" + src.slice(si, src.indexOf("\n}\n", si) + 2) + ")");
        let p1Marks = { id: 0, halt: 0, err: 0, unx: [], rem: {} }, p1Badge = 0;
        eval(body + "\np1Sync();"); return out; };
      const go = (rows) => all(rows).map((x) => x.body).join(), titles = (rows, accts) => all(rows, accts).map((x) => x.title.replace(/^.*?標題/, "標題"));
      const W = (kind, exchange, account, error, ago = 4) => ({ ts: NOW - ago, symbol: "*", exchange, kind, symbols: "BTCUSDT", error, ...(account ? { account } : {}) });
      const K = P1_SAY_KINDS.filter((k) => k !== "close_seen_filled");
      t("兩個帳戶同一分鐘都讀不到:各叫一則(同一家兩個帳戶、沒帶帳戶的兩家);同一個帳戶 60 秒內還是一則", K.length === 12 && K.every((k) => go([W(k, "okx", "okx", "甲"), W(k, "okx", "okx__a2", "乙")]) === "甲,乙"
        && go([W(k, "okx", null, "甲"), W(k, "binance", null, "乙")]) === "甲,乙" && go([W(k, "okx", "okx__a2", "甲"), W(k, "okx", "okx__a2", "乙", 3)]) === "甲"));
      const AC = [{ id: "okx", name: "主力" }, { id: "okx__a2", name: "波段" }, { id: "binance", name: "Binance" }], L = (symbol, account, exchange = "okx") => ({ ...W("position_left_open", exchange, account, symbol + " 那句"), symbol });
      const eq = (m, got, want) => t(m + (JSON.stringify(got) === JSON.stringify(want) ? "" : " " + JSON.stringify(got)), JSON.stringify(got) === JSON.stringify(want));
      eq("多帳戶:標題接帳戶名,有標的再接標的;沒取名的(名字就是交易所名、清單裡沒有名字)寫交易所名,不空著", titles([W("order_records_unread", "okx", "okx", "甲"), W("order_records_unread", "okx", "okx__a2", "甲"), L("BTCUSDT", "okx__a2"), L("ETHUSDT", "binance", "binance"), { ...W("ledger_back", "bybit", null, "乙"), symbol: "SOLUSDT" }], AC),
        ["標題 · 主力", "標題 · 波段", "標題 · 波段 · BTCUSDT", "標題 · Binance · ETHUSDT", "標題 · Bybit · SOLUSDT"]);
      eq("…單帳戶(沒有清單、清單只有一個、列沒帶帳戶)不變", [titles([L("BTCUSDT", "okx")]), titles([L("BTCUSDT")], [AC[0]]), titles([W("order_records_unread", "okx", null, "甲")], [AC[0]])], [["標題 · BTCUSDT"], ["標題 · BTCUSDT"], ["標題"]]);
      { const LS = (o) => ({ ts: NOW - 4, symbol: "BTCUSDT", exchange: "okx", kind: "ledger_short", side: "long", qty: 0.1, error: "機器那句", ...o }), LB = { ev_ledger_short: "標題變少", ev_ledger_short_unread: "標題讀不到", ev_ledger_back: "標題又讀到" }, one = (o) => all([LS(o)], null, LB).map((x) => x.title.replace(/^.*?標題/, "") + "|" + x.body).join();
        const got = [one({ check: true }), one({ check: true, rest: "stops" }), one({ check: true, rest: "both" }), one({ check: true, rest: "position" }), one({}), one({ kind: "ledger_back", rest: "stops" })];
        t("ledger_short 帳戶讀不到才扣的:標題換「讀不到部位」,確定還有部位或沒帶 check 照舊;ledger_back 自己的標題;內文都照機器那句 " + got.join(), got.join() === ["讀不到", "讀不到", "變少", "變少", "變少", "又讀到"].map((x) => x + " · BTCUSDT|機器那句").join()); }
      // 現貨少賣、現貨紀錄沒有數量(機器帶 coin):標題與內文換自己的字、講是哪一家,標題後面不接代號
      { const po = (l) => { const s = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8"); return (k) => JSON.parse(new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr (".*")').exec(s)[1]); };
        const lab = (g) => ({ ev_ledger_short_spot: "標題" + g("tr.ov.evSpotLess"), ev_ledger_short_spot_n: g("tm.evSpotLessNote"), ev_ledger_short_spot_unread: "標題" + g("tr.ov.evSpotUnsold"), ev_ledger_short_spot_unread_n: g("tm.evSpotUnreadNote"), ev_close_book_unclear_spot: "標題" + g("tr.ov.evSpotUnsold"), ev_close_book_unclear_spot_n: g("tm.evSpotUnsoldNote") });
        const say = (l, o, ac) => all([{ ts: NOW - 4, symbol: "ETHUSDT@spot", exchange: "OKX", kind: "ledger_short", side: "long", qty: 2, unit: "base", paused: true, coin: "ETH", error: "機器那句", ...o }], ac, lab(po(l))).map((x) => x.title.replace(/^.*?標題/, "") + "|" + x.body).join(), Q = { kind: "close_book_unclear", reason: "no_quantity", qty: undefined };
        eq("現貨少賣、沒有數量:繁、英", [say("zh"), say("zh", Q), say("en"), say("en", Q)], ["現貨沒有全賣|OKX 錢包裡的 ETH 變少過，Blave 少賣了 2 ETH。剩下的 Blave 不會賣，要賣就自己賣。", "現貨沒有賣掉|ETH 沒有賣：紀錄裡沒有數量，分不出哪些是 Blave 的。要賣就自己到 OKX 賣。",
          "Spot not fully sold|ETH in your OKX wallet had dropped, so Blave sold 2 ETH less. It won’t sell the rest. Sell it yourself if you want to.", "Spot not sold|ETH wasn’t sold. The record has no amount, so Blave can’t tell which part is its own. To sell it, use OKX."]);
        eq("…平倉那次讀不到錢包(unread):說沒有賣,不說變少過;只認 true,紀錄沒有數量那種不看它", [say("zh", { unread: true }), say("en", { unread: true }), say("zh", { unread: 1 }) === say("zh"), say("zh", { ...Q, unread: true }) === say("zh", Q)], ["現貨沒有賣掉|Blave 的 2 ETH 沒有賣：先前讀不到錢包，分不出還在不在。要賣就自己到 OKX 賣。",
          "Spot not sold|Blave’s 2 ETH wasn’t sold. It couldn’t read your wallet earlier, so it can’t tell if the coins are still there. To sell them, use OKX.", true, true]);
        eq("…少賣多少照機器的寫法;讀不到才扣的(check)也是這一句;多帳戶標題接帳戶名", [say("zh", { qty: 0.00009 }).includes("少賣了 0.00009 ETH。"), say("zh", { check: true }) === say("zh"), say("zh", { account: "okx__a2", exchange: "okx" }, AC).split("|")[0]], [true, true, "現貨沒有全賣 · 波段"]);
        eq("…舊機器沒帶 coin、合約、別的原因、拿不到數量或哪一家:照一般的那兩則", [say("zh", { coin: undefined }), say("zh", { symbol: "ETHUSDT" }), say("zh", { qty: undefined }), say("zh", { ...Q, reason: "none" }), say("zh", { ...Q, exchange: "*" })], ["|機器那句 · ETHUSDT", "|機器那句 · ETHUSDT", "|機器那句 · ETHUSDT", "|機器那句 · ETHUSDT", "|機器那句 · ETHUSDT"].map(() => " · ETHUSDT|機器那句"));
        t("…畫面(trSpotCoin)跟通知(p1SpotCoin)認同一種列", /^const trSpotCoin = (.*)$/m.exec(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"))[1] === /^const p1SpotCoin = (.*)$/m.exec(src)[1]); }
      { const X = (o, ago = 4) => ({ ts: NOW - ago, symbol: "BTCUSDT", exchange: "okx", error: "機器那句", ...o }), lab = { ev_order_error: "標題拒", ev_order_error_n: "拒單", ev_order_error_unseen: "標題沒成交", ev_order_error_unseen_n: "讀不到" }, go2 = (rows) => all(rows, null, lab).map((x) => x.title.replace(/^.*?標題/, "") + "|" + x.body);
        eq("平倉沒成交、讀不到部位(unseen):自己的標題與內文,不說交易所拒單;一般拒單照舊", [go2([X({ unseen: true })]), go2([X({})])], [["沒成交 · BTCUSDT|讀不到"], ["拒 · BTCUSDT|拒單"]]);
        eq("…機器只寫一次,同一分鐘別的拒單、別的標的不壓掉它;同一個標的 60 秒內一則;模擬不叫", [go2([X({ symbol: "ETHUSDT", error: "x" }, 5), X({ unseen: true }), X({ unseen: true, symbol: "SOLUSDT" }, 3)]).length, go2([X({ unseen: true }, 5), X({ unseen: true })]).length, go2([X({ unseen: true, exchange: "paper" })]).length], [3, 1, 0]); }
      const five = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "ADAUSDT", "XRPUSDT"];
      eq("同一個帳戶、同一分鐘好幾個標的沒平到:每個標的各一則(檔案最多 5 列);同一個標的 60 秒內一則", [titles(five.map((x) => L(x, "okx"))).length, titles([L("BTCUSDT", "okx"), L("BTCUSDT", "okx")]).length, titles([L("BTCUSDT"), L("ETHUSDT")].map((x) => ({ ...x, kind: "close_book_unclear" }))).length], [5, 1, 2]);
      { const iso = (s) => new Date(s * 1000).toISOString().replace("Z", ""), U = (symbol, account, o = {}) => ({ ts: iso(NOW - 4), symbol, exchange: "president", kind: "order_unconfirmed", error: "x", ...(account ? { account } : {}), ...o });
        const late = { entry_waits: true, released: true, released_at: iso(NOW - 4), filled: true, after_close_all: true }, lab = { ev_order_unconfirmed: "標題不明", ev_order_unconfirmed_n: "句", ev_order_unconfirmed_entry_waits_n: "等", ev_order_unconfirmed_entry_streak_n: "連續 {n} 次", ev_order_unconfirmed_released: "標題沒平", ev_order_unconfirmed_released_n: "{broker}", ev_order_unconfirmed_released_any_n: "x" };
        const go2 = (rows, accts) => all(rows, accts, lab, { halted: true, at: iso(NOW - 900) }).filter((x) => /標題/.test(x.title)).map((x) => x.title.replace(/^.*?標題/, ""));
        for (const [n, o, want] of [["第 1 張", { entry_waits: true }, "不明"], ["連續第 3 次", { entry_waits: true, streak: 3 }, "不明"], ["全部平倉之後才成交", late, "沒平"]]) {
          eq("結果不明的單(" + n + "):同一分鐘兩個標的、同一家兩個帳戶各叫一則", [go2([U("TMF", null, o), U("MXF", null, o)]), go2([U("TMF", "president", o), U("TMF", "president__a2", o)])], [[want + " · TMF", want + " · MXF"], [want + " · TMF", want + " · TMF"]]);
          eq("…同一個帳戶、同一個標的 60 秒內還是一則(沒帶帳戶的算交易所那個)", [go2([U("TMF", null, o), U("TMF", null, o)]).length, go2([U("TMF", "president__a2", o), U("TMF", "president__a2", o)]).length, go2([U("TMF", null, o), U("TMF", "president", o)]).length], [1, 1, 1]);
          const AP = [{ id: "president", name: "主力" }, { id: "president__a2", name: "波段" }, { id: "president__a3", name: "" }];
          eq("…多帳戶:標題接帳戶名,兩則分得出是哪個帳戶;沒取名的寫券商名;清單只有一個帳戶不接", [go2([U("TMF", "president", o), U("TMF", "president__a2", o), U("TMF", "president__a3", o)], AP), go2([U("TMF", "president", o)], [AP[0]])], [[want + " · 主力 · TMF", want + " · 波段 · TMF", want + " · President · TMF"], [want + " · TMF"]]); } }
      // Wei 12-26:同一類問題每個標的、每個帳戶各跳一則。每一型都跑真的 p1Sync:兩個標的 2 則、同一家兩個帳戶 2 則、同一件事 60 秒內 1 則
      { const lab = Object.fromEntries(["order_error", "execution_stuck", "protect_not_resized", "venue_login_blocked", "halt_unexplained"].map((k) => ["ev_" + k, "標題"])), AP = [{ id: "okx", name: "主力" }, { id: "okx__a2", name: "波段" }, { id: "okx__a3", name: "" }];
        const go3 = (type, ps, accts) => all([], accts, lab, null, ps.map((p, i) => ({ id: i + 1, ts: NOW - 4, type, payload: p }))).map((x) => x.title.replace(/^.*?標題/, "標題"));
        const rowOf = (o) => ({ ts: NOW - 4, symbol: "BTCUSDT", exchange: "okx", error: "[order_reject:x] " + (o.symbol || "") + (o.account || ""), ...o }), rej = (ps, accts) => all(ps.map(rowOf), accts, lab).map((x) => x.title.replace(/^.*?標題/, "標題"));
        const ST = (o) => ({ venue: "coinw", symbol: "BTCUSDT", side: "long", reason: "failed", ...o }), LG = (o) => ({ venue: "okx", reason: "UNKNOWN", ...o }), EX = (o) => ({ venue: "okx", symbol: "BTCUSDT", kind: "overdue", ...o });
        for (const [n, run, a, b] of [["下單被拒", rej, {}, { symbol: "ETHUSDT" }], ["下單卡住", (ps, ac) => go3("execution_stuck", ps.map(EX), ac), {}, { symbol: "ETHUSDT" }],
          ["停損沒跟上", (ps, ac) => go3("protect_not_resized", ps.map(ST), ac), {}, { symbol: "ETHUSDT" }], ["登入被擋", (ps, ac) => go3("venue_login_blocked", ps.map(LG), ac), {}, { venue: "bybit" }]]) {
          eq(n + ":兩個標的(登入看交易所)各叫一則,同一件事 60 秒內一則", [run([a, b]).length, run([a, a]).length], [2, 1]);
          const got = run([{ account: "okx" }, { account: "okx__a2" }, { account: "okx__a2" }], AP), sym = n === "登入被擋" ? "" : " · BTCUSDT";
            eq("…同一家兩個帳戶各叫一則,標題分得出是哪一個", got, ["標題 · 主力" + sym, "標題 · 波段" + sym]); }
        eq("…拒單沒取名的帳戶寫交易所名;單帳戶標題不變", [rej([{ account: "okx__a3" }], AP), rej([{}]), rej([{ account: "okx" }], [AP[0]])], [["標題 · OKX · BTCUSDT"], ["標題 · BTCUSDT"], ["標題 · BTCUSDT"]]);
        eq("…同一個標的在兩家交易所被拒,各叫一則", rej([{}, { exchange: "binance" }]).length, 2);
        // 同一個標的 60 秒內前後兩件「不同的事」:第二件也要跳;同一件重複回報照舊一則
        { const lab2 = { ...lab, ev_order_unconfirmed: "標題" }, unc = (ps) => all(ps.map((o) => rowOf({ kind: "order_unconfirmed", ...o })), null, lab2);
          const pairs = [["進場被拒、平倉也被拒", (ps) => rej(ps), { leg: "entry", since: "x" }, { leg: "reduce", since: "x" }], ["結果不明、還是查不到結果", unc, { park_id: "p" }, { park_id: "p", stuck: true }],
            ["停損沒跟上、連掛 3 次都查不到", (ps) => go3("protect_not_resized", ps.map(ST)), {}, { gave_up: true }], ["停損沒補上、連掛 3 次都查不到", (ps) => go3("protect_not_resized", ps.map(ST)), { reason: "missing" }, { reason: "missing", gave_up: true }],
            ["群益密碼不對、被鎖", (ps) => go3("venue_login_blocked", ps.map(LG)), { venue: "capital", reason: "PASSWORD" }, { venue: "capital", reason: "LOCKED" }]];
          for (const [n, run, a, b] of pairs) eq("同一個標的先後兩件事都叫:" + n + ";各自重複回報不再叫", [run([a, b]).length, run([a, b, a, b]).length, run([b, b]).length], [2, 2, 1]);
          eq("…同一個標的兩張平倉結果不明(park_id 不同)還是一則:講的是同一句", unc([{ park_id: "p1", reduce_only: true }, { park_id: "p2", reduce_only: true }]).length, 1); }
        const at = new Date((NOW - 30) * 1000).toISOString(), UX = (o) => ({ park_id: o.id, venue: "okx", symbol: "BTCUSDT", at: NOW - 30, reason: "機器那句", ...o }), hx = (...u) => all([], null, lab, { halted: true, at, source: "web", unexplained: u }).filter((x) => x.body === "機器那句").length;
        eq("暫停中部位對不上:兩個標的、兩家交易所各叫一則,同一個標的 60 秒內一則", [hx(UX({ id: "a" }), UX({ id: "b", symbol: "ETHUSDT" }), UX({ id: "c", venue: "binance" })), hx(UX({ id: "a" }), UX({ id: "b" }))], [3, 1]);
        eq("…整台只有一個原因的(時鐘量不到、睡醒、反覆卡住)照舊一分鐘一則", ["tw_clock_unchecked", "machine_woke", "reconciler_hang_halted"].map((type) => p1Throttle({ type, payload: { symbol: "BTCUSDT" } }) === p1Throttle({ type, payload: { symbol: "ETHUSDT" } })), [true, true, true]); }
      t("…一輪最多 5 則的依據還在:order_errors 每一類留 5 列", /^ORDER_ERROR_ROWS = 5\b/m.test(fs.readFileSync(path.join(__dirname, "..", "lib", "portfolio.py"), "utf8"))); }
    { const S = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")();
      t("…標題照設計師 §10.2,英文備用同字", S.zh["tm.evHandCloseUnread"] === "部分標的的平倉與停損先不送" && S.en["tm.evHandCloseUnread"] === "Some exits and stops on hold" && src.includes('ev_hand_close_unread: "Some exits and stops on hold"')
        && fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8").includes('ev_hand_close_unread: t("tm.evHandCloseUnread")')); }
    t("讀不到誰在等新訊號(P2)、帳本分不清楚(silent)不叫", !st1([{ ts: NOW - 4, symbol: "*", kind: "signal_gate_unread", error: "x" }, { ts: NOW - 3, symbol: "TMF", kind: "book_unclear", silent: true, error: "x" }]).length);
    const cw = st1([{ ts: NOW - 4, symbol: "TMF", kind: "order_unconfirmed", close_waits: true, error: "x" }, { ts: NOW - 3, symbol: "TMF", kind: "order_unconfirmed", error: "x" }]);
    { const iso = (s) => new Date(s * 1000).toISOString().replace("Z", ""), late = { ts: NOW - 700, symbol: "TMF", exchange: "sinopac", kind: "order_unconfirmed", entry_waits: true, park_id: "sinopac:TMF@1", released: true, released_at: iso(NOW - 5), filled: true, after_close_all: true, error: "x" };
      const on = (s, o) => ({ halted: true, at: iso(NOW + s), ...o }), go = (o, halt, accts, more) => p1FromState({ ...R(halt || on(-300), [{ ...late, ...o }]), ...(accts ? { trade_accounts: accts } : {}), ...more }, { halt: NOW, err: NOW - 600, unx: [] }, NOW).show.filter((x) => x.type !== "halt");
      t("全部平倉之後新倉才成交(after_close_all):下單停著叫一則 P1,自己的標題與內文", go({}).length === 1 && go({})[0].type === "order_unconfirmed_released" && go({})[0].payload.symbol === "TMF" && !p2Notify(go({})[0])
        && src.includes("ev_order_unconfirmed_released:") && src.includes("ev_order_unconfirmed_released_n:"));
      t("…已經啟動、沒成交、只按暫停的、這一家對不上帳的都不叫;只停那個帳戶也叫", [go({}, { halted: false }), go({ filled: false }), go({ after_close_all: undefined }), go({}, on(-300, { unexplained: [{ park_id: "p", venue: "sinopac", at: NOW }] }))].every((x) => x.length === 0)
        && go({}, { halted: false }, [{ id: "sinopac", halt: on(-300) }]).length === 1);
      const shut = (s, venues) => ({ last_flatten: { close_id: "ca2", started_at: NOW + s, venues } }), a3 = { exchange: "sinopac", account: "sinopac__a3" };
      t("…成交之後啟動過(現在這次暫停比成交晚)、或又平過這個帳戶,都不叫;平的是別家、平在成交之前、別的帳戶照叫", [go({}, on(-2)), go({}, { halted: false }, [{ id: "sinopac", halt: on(-2) }]), go({}, null, null, shut(-3, ["sinopac"])),
          go(a3, null, [{ id: "sinopac__a3", halt: { halted: false }, ...shut(-3, ["sinopac__a3"]) }])].every((x) => x.length === 0)
        && [go({}, null, null, shut(-3, ["okx"])), go({}, null, null, shut(-200, ["sinopac"])), go(a3, null, null, shut(-3, ["sinopac"])), go({}, on(-2), [{ id: "sinopac", halt: on(-300) }])].every((x) => x.length === 1));
      const say = new Function("TT", "tmLabels", "remVenue", "uiLang", src.slice(src.indexOf("const p1LeftNote"), src.indexOf("\n", src.indexOf("const p1LeftNote"))) + "; return p1LeftNote;");
      const S = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), TT = require("../shell/traytext.js");
      const at = (lang, o) => say(TT, { ev_order_unconfirmed_released_n: S[lang]["tm.evEntryAfterCloseAllNote"], ev_order_unconfirmed_released_any_n: S[lang]["tm.evEntryAfterCloseAllNoteAny"] }, (v) => ({ sinopac: lang === "zh" ? "永豐" : "SinoPac" })[v] || v, lang)(go(o)[0].payload);
      t("…內文寫得出是哪一家:永豐(加開的帳戶也是)寫永豐 app,列上沒有 exchange 才寫券商 app",
        [at("zh", {}), at("zh", { exchange: "sinopac__a3", account: "sinopac__a3" })].every((x) => x === "這筆新倉在全部平倉之後才成交，部位還在。要平就到永豐 app 平掉。") && at("zh", { exchange: undefined }) === "這筆新倉在全部平倉之後才成交，部位還在。要平就到券商 app 平掉。"
        && at("en", {}).endsWith("To close it, use SinoPac’s app.") && at("en", { exchange: undefined }).endsWith("To close it, use your broker app.") && /e\.type === "order_unconfirmed_released" \? p1LeftNote\(e\.payload\)/.test(src)); }
    const ew = st1([{ ts: NOW - 4, symbol: "TMF", kind: "order_unconfirmed", entry_waits: true, error: "x" }]);
    t("新倉沒收到回覆(entry_waits):內文換另一句,沒帶的照舊", ew.length === 1 && ew[0].payload.entry_waits === true && !cw.some((x) => "entry_waits" in x.payload)
      && /!variant && e\.payload && e\.payload\.entry_waits && tmLabels\.ev_order_unconfirmed_entry_waits_n/.test(src));
    { // 連續沒有確認收單(designer sinopac-entry-wait-copy §9):第 2 張 silent 不叫、照樣把水位線帶過去;第 3 張起帶次數與券商換一句
      const E = (o) => ({ ts: NOW - 4, symbol: "TMF", exchange: "sinopac", kind: "order_unconfirmed", entry_waits: true, error: "x", ...o }), one = (o) => st1([E(o)]), pay = (o) => (one(o)[0] || {}).payload || {};
      const iso = (s) => new Date(s * 1000).toISOString().replace("Z", "");
      t("silent 的那張不叫(舊版會叫);卡住滿 1 小時、全部平倉沒平到的照叫;之後在全部平倉之後才成交照叫", one({ silent: true }).length === 0 && [{ stuck: true }, { close_all: true }].every((o) => one({ silent: true, ...o }).length === 1)
        && p1FromState(R({ halted: true, at: iso(NOW - 300) }, [E({ ts: NOW - 700, silent: true, park_id: "p", released: true, released_at: iso(NOW - 5), filled: true, after_close_all: true })]), { halt: NOW, err: NOW - 600, unx: [] }, NOW).show.some((x) => x.type === "order_unconfirmed_released"));
      t("streak 3 以上的整數才帶,加開的帳戶寫同一家;不到 3、字串、卡住、全部平倉、沒有券商的不帶", JSON.stringify([pay({ streak: 3 }), pay({ streak: 27, exchange: "sinopac__a3" })].map((p) => [p.streak, p.venue, p.entry_waits])) === JSON.stringify([[3, "sinopac", true], [27, "sinopac", true]])
        && [{ streak: 2 }, { streak: "3" }, { streak: 3.5 }, { streak: 3, stuck: true }, { streak: 3, close_all: true }, { streak: 3, exchange: "*" }, { streak: 3, exchange: undefined }, {}].every((o) => !("streak" in pay(o)) && !("venue" in pay(o))));
      const S = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), a = src.indexOf("const p1StreakNote"), body = src.slice(a, src.indexOf("\n", a));
      const say = (lang) => new Function("TT", "tmLabels", "remVenue", "uiLang", body + "; return p1StreakNote;")(require("../shell/traytext.js"), { ev_order_unconfirmed_entry_streak_n: S[lang]["tr.err.unconfirmedEntryStreak"] }, () => (lang === "zh" ? "永豐" : "SinoPac"), lang)(pay({ streak: 27 }));
      t("…內文前面寫券商、次數照機器寫的;排在 entry_waits 前面", say("zh") === "永豐連續 27 次沒有確認收單，到永豐 app 看委託。Blave 還會再送單，先不要自己買賣這個標的。"
        && say("en") === "SinoPac: 27 orders in a row weren’t confirmed. Check your orders in the SinoPac app. Blave will keep sending, so don’t trade this symbol yourself for now."
        && src.indexOf("? p1StreakNote(e.payload)") > 0 && src.indexOf("? p1StreakNote(e.payload)") < src.indexOf("? tmLabels.ev_order_unconfirmed_entry_waits_n")
        && src.includes(JSON.stringify(S.en["tr.err.unconfirmedEntryStreak"])), [say("zh"), say("en")].join(" | ")); }
    { // 平倉連續沒有確認收單(designer sinopac-entry-wait-copy §16):第 2 張起帶次數,換一句;中間那幾張 silent 不叫,帶了次數也一樣
      const E = (o) => ({ ts: NOW - 4, symbol: "TMF", exchange: "president", kind: "order_unconfirmed", close_waits: true, close_waits_short: true, reduce_only: true, error: "x", ...o }), pay = (o) => (st1([E(o)])[0] || {}).payload || {};
      const S = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), line = (n) => { const a = src.indexOf("const " + n + " = "); return src.slice(a, src.indexOf("\n", a)); }, a = src.indexOf("function p1CloseWaitsNote("), fnc = src.slice(a, src.indexOf("\n}\n", a) + 2);
      const say = (lang, o) => new Function("TT", "tmLabels", "remVenue", "uiLang", line("p1StreakNote") + "\n" + fnc + "; return p1CloseWaitsNote;")(require("../shell/traytext.js"), { ev_order_unconfirmed_entry_streak_n: "新倉", ev_order_unconfirmed_close_streak_n: [S[lang]["tr.err.closeStreak"], S[lang]["tr.err.closeStreakDo"]].join(lang === "zh" ? "" : " "), ev_order_unconfirmed_close_waits_short_n: "等", ev_order_unconfirmed_close_waits_short_part_n: "等一部分" }, () => (lang === "zh" ? "統一" : "President"), lang)("order_unconfirmed", pay(o));
      const zh2 = say("zh", { streak: 2 }), en21 = say("en", { streak: 21, exchange: "president__a2" });
      t("平倉連續沒有確認收單:第 2 張、之後帶次數的換一句,前面寫券商" + (zh2 && en21 ? "" : " " + zh2 + en21), zh2 === "統一連續 2 次平倉沒有確認收單，部位可能還在，Blave 還會再送。要自己平，先按「暫停下單」，再到統一 app 看過委託再平。"
        && en21 === "President: 21 closes in a row weren’t confirmed. The position may still be open, and Blave will keep sending. To close it yourself, press Pause Trading first, then check your orders in the President app before closing there."
        && src.includes(JSON.stringify(S.en["tr.err.closeStreak"] + " " + S.en["tr.err.closeStreakDo"])));
      t("…第 1 張、已成交幾口的照原本那句;silent 的不叫,帶了次數也不叫;不當成新倉那種", say("zh", {}) === "等" && say("zh", { streak: 3, part_filled: true }) === "等一部分" && !st1([E({ silent: true })]).length && !st1([E({ silent: true, streak: 3 })]).length
        && pay({ streak: 3 }).close_streak === 3 && !("streak" in pay({ streak: 3 })) && pay({ streak: 2, exchange: "sinopac__a3" }).venue === "sinopac" && [{ streak: 1 }, { streak: "2" }, { streak: 2, stuck: true }, { streak: 2, close_all: true }].every((o) => !("close_streak" in pay(o)))); }
    t("平倉還沒回報(close_waits):內文換另一句,沒帶的照舊", cw.length === 2 && cw[0].payload.close_waits === true && !("close_waits" in cw[1].payload)
      && src.indexOf(": e.payload && p1CloseWaitsNote(e.type, e.payload) ? p1CloseWaitsNote(e.type, e.payload)") > src.indexOf("? p1UnxNote(e.payload, closeAll)") && src.indexOf(": e.payload && p1CloseWaitsNote(") < src.indexOf("? p1StreakNote(e.payload)")
      && !/ev_order_unconfirmed_close_waits_n: "[^"]*closes still run/.test(src) && !/ev_tw_entry_hold_n: "[^"]*closes still run/.test(src));
    { // 富邦的單過了等的時間還是查不到(overdue,designer copy-lots §4):自己的內文,標題用「還是不明」;stuck、全部平倉、別家照舊
      const O = (o) => (st1([{ ts: NOW - 4, symbol: "TMF", exchange: "fubon", kind: "order_unconfirmed", overdue: true, error: "x", ...o }])[0] || {}).payload || {}, CL = { reduce_only: true, close_waits: true }, EN = { entry_waits: true };
      const S = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")(), a = src.indexOf("function p1CloseWaitsNote("), fnc = src.slice(a, src.indexOf("\n}\n", a) + 2);
      const L = { ev_order_unconfirmed_overdue_close_n: S.zh["tr.err.overdueClose"], ev_order_unconfirmed_overdue_entry_n: S.zh["tr.err.overdueEntry"] }, say = (p) => new Function("tmLabels", "remVenue", fnc + "; return p1CloseWaitsNote;")(L, () => "富邦")("order_unconfirmed", p);
      t("富邦過了等的時間還查不到:平倉、新倉各一句,叫他到富邦 app 平,不寫最多等多久;stuck、全部平倉、別家不走這句", JSON.stringify([O(CL), O(EN), O({ ...CL, exchange: "fubon__a2" })].map((p) => p.overdue)) === JSON.stringify(["close", "entry", "close"])
        && !O(CL).close_waits && [{ stuck: true }, { close_all: true }, { exchange: "sinopac" }, { overdue: "x" }].every((o) => !("overdue" in O({ ...CL, ...o })))
        && /這筆平倉.*到富邦 app/.test(say(O(CL))) && /這筆新倉.*到富邦 app/.test(say(O(EN))) && !/16/.test(say(O(CL)) + say(O(EN)))
        && src.includes(JSON.stringify(S.en["tr.err.overdueClose"])) && src.includes(JSON.stringify(S.en["tr.err.overdueEntry"])) && src.includes("(e.payload.stuck === true || !!e.payload.overdue)")); }
    { const row = (o) => st1([{ ts: NOW - 4, symbol: "TMF", symbols: "TMF", exchange: "sinopac", kind: "close_unconfirmed", reason: "no_report", error: "close-all: x", ...o }]);
      const P = (o) => { const g = row(o); return g.length === 1 && [g[0].payload.close_waits_short, g[0].payload.part_filled].map((x) => x === true); };
      t("全部平倉沒收到回覆:約 2 分鐘內查得到的、已成交幾口的各帶記號;查到停住過、結果不明(unsure)不說 2 分鐘,也不多一則;查到其餘沒成交(still_open)不說還沒回報", JSON.stringify([P({}), P({ close_waits_short: true }), P({ close_waits_short: true, part_filled: true }), P({ close_waits_short: true, unsure: true }), P({ part_filled: 1 }), P({ part_filled: true, still_open: true })])
        === JSON.stringify([[false, false], [true, false], [true, true], [false, false], [false, false], [false, false]]) && JSON.stringify(row({ unsure: true })) === JSON.stringify(row({}))); }
    for (const x of ["capital", "president", "sinopac", "fubon"]) { const N1 = (o) => st1([{ ts: NOW - 4, symbol: "TMF", symbols: "TMF", exchange: x, kind: "close_unconfirmed", reason: "no_report", close_waits_short: true, error: "close-all: x", ...o }]), W1 = (o) => st1([{ ts: NOW - 4, symbol: "TMF", exchange: x, kind: "order_unconfirmed", close_waits: true, error: "x", ...o }]).map((e) => [e.type, e.payload.close_waits, e.payload.close_waits_short]);
      t(x + " 沒回覆的平倉:全部平倉那列叫一則、寫是哪一家(統一帶 until 也是);對帳送的兩個記號都帶過去,收了單沒回報的、停放紀錄讀不到的只帶一個",
        [{}, { until: NOW + 140 }].every((o) => { const g = N1(o); return g.length === 1 && g[0].type === "close_unconfirmed" && g[0].payload.reason === "no_report" && g[0].payload.broker === x; })
        && JSON.stringify([W1({ close_waits_short: true, part_filled: true }), W1({ part_filled: true, close_waits_short: true, account: x + "__a2" }), W1({}), W1({ unparked: true })]) === JSON.stringify([[["order_unconfirmed", true, true]], [["order_unconfirmed", true, true]], [["order_unconfirmed", true, null]], [["order_unconfirmed", true, null]]])); }
    const cs = st1([{ ts: NOW - 4, symbol: "TMF", kind: "order_unconfirmed", close_waits: true, close_waits_short: true, error: "x" }]);
    t("平倉沒收到回覆(close_waits_short):內文寫約 2 分鐘,只帶 close_waits 的照舊", cs[0].payload.close_waits_short === true && !cw.some((x) => "close_waits_short" in x.payload)
      && [{ stuck: true }, { close_all: true }].every((o) => st1([{ ts: NOW - 4, symbol: "TMF", exchange: "sinopac", kind: "order_unconfirmed", close_waits: true, reduce_only: true, error: "x", ...o }]).every((x) => !x.payload.close_waits && !x.payload.close_sent)));
    { const S1 = (o) => { const g = st1([{ ts: NOW - 4, symbol: "TMF", exchange: "fubon", kind: "order_unconfirmed", reduce_only: true, error: "x", ...o }]); return g.length === 1 && [g[0].payload.close_sent, g[0].payload.part_filled].map((x) => x === true); };
      t("收了單、下一筆不等它的平倉(只帶 reduce_only):台灣四家另一句;有 close_waits 的照那句,別家不換", JSON.stringify([S1({}), S1({ part_filled: true }), S1({ exchange: "okx" }), S1({ close_waits: true }), S1({ reduce_only: "x" })]) === JSON.stringify([[true, false], [true, true], [false, false], [false, false], [false, false]])); } }
  // 停放的是「停損有沒有觸發」(stop_case):問停損平了多少,不說「這筆單可能已經成交」;欄位不齊照舊那句
  { const row = (o) => ({ ts: NOW - 4, symbol: "BTCUSDT", exchange: "coinw", kind: "order_unconfirmed", stop_case: "shrunk", stop_kind: "sl", side: "long", qty: "0.006 BTC", held: "0.005 BTC", error: "x", ...o });
    const i = src.indexOf("function p1StopAsk("), S = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")().zh, k = (x) => S["tr.ov." + x];
    const said = new Function("p", "tmLabels", "TT", "remVenue", "uiLang", src.slice(i, src.indexOf("\n}\n", i) + 2) + "; return p1StopAsk(p);");
    const L = { ev_stop_ask: k("evStopAsk"), ev_stop_ask_shrunk_n: k("evStopAskShrunk"), ev_stop_ask_gone_n: k("evStopAskGone"), ev_stop_ask_close_all_n: k("evStopAskCloseAll"), ev_stop_ask_close_all_only_n: k("evStopAskCloseAllOnly"), stop_ask_sl: k("evStopAskSl"), stop_tp: S["tm.stopTp"], stop_ask_both: k("evStopAskBoth") };
    const say = (o) => said(st1([row(o)])[0].payload, L, TT, TT.venueLabel, "zh");
    t("停損有沒有觸發:標題與內文照 029-review-round2 §13.6", JSON.stringify([say({}), say({ stop_case: "gone", stuck: true }), say({ stop_kind: "tp" })[0], say({ close_all: true })]) === JSON.stringify([
      ["停損有沒有觸發，等你回答", "少了 0.006 BTC，不是 Blave 平的，先留 0.005 BTC 不平倉。告訴 agent 停損平了多少，沒有就說 0。"],
      ["停損有沒有觸發，等你回答", "0.006 BTC 的停損不見了，查不到有沒有觸發，先留 0.005 BTC 不平倉。告訴 agent 它平了多少，沒觸發就說 0。"], "停利有沒有觸發，等你回答",
      [null, "有 0.005 BTC 沒有一起平倉，不確定停損平過沒有。先告訴 agent 停損平了多少，再到 CoinW app 平掉剩下的。"]]), JSON.stringify([say({}), say({ close_all: true })]));
    t("…兩種都有講停損停利;舊列沒有 held 用少的量", say({ stop_kind: "both" })[1].includes("告訴 agent 停損停利平了多少") && say({ held: undefined })[1].includes("先留 0.006 BTC 不平倉"), JSON.stringify(say({ held: undefined })));
    t("…認不得的 stop_case、缺 side 或 qty 照「下單結果不明」;沒帶的列 payload 不多欄位", [{ stop_case: "new" }, { side: null }, { qty: "" }].every((o) => say(o) === null) && !("stop_case" in st1([{ ts: NOW - 4, symbol: "BTCUSDT", kind: "order_unconfirmed", error: "x" }])[0].payload));
    t("…標題與內文先看它,主行程有英文退路、renderer 都有交", /\|\| \(ask && ask\[0\]\) \|\| \(!protect && tmLabels\["ev_" \+ e\.type \+ variant\]\)/.test(src) && /\n\s+: ask \? ask\[1\]\n/.test(src)
      && Object.keys(L).every((x) => new RegExp("\\b" + x + ": \"").test(src) && new RegExp("\\b" + x + ": t\\(").test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8")))); }
  const other = st1([{ ts: NOW - 4, symbol: "TMF", kind: "tw_entry_hold", error: "x", clock: "far" }]);
  t("…別的型別不帶 clock、沒有冷卻 key", other.length === 1 && !("clock" in other[0].payload) && other[0].cool === null);
  const k = a[0].cool, k3 = st1([U({ clock: "far", error: "這台電腦的時鐘快了約 4 小時。" })])[0].cool;
  t("…冷卻 key:同交易所＋標的＋原因去數字(快 3 小時、4 小時同一個);換標的另算", !!k && b[0].cool === k3
    && st1([U({ symbol: "MXF" })])[0].cool !== a[0].cool && k !== st1([{ ts: NOW - 4, symbol: "TMF", exchange: "president", error: "這台電腦的時鐘快了約 3 小時。" }])[0].cool);
  const seen = {}, T0 = 1_700_000_000_000;
  p1CoolStamp(seen, k, T0);
  t("…冷卻 3600 秒(同 api p1_cooldown_s),拒單照舊 3300", p1Cooling(seen, k, T0 + 3599 * 1000) && !p1Cooling(seen, k, T0 + 3600 * 1000)
    && P1_COOL_S.tw_clock_unchecked === 3600);
  const api = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "agent_events.py");
  if (fs.existsSync(api)) { const spec = (/^    "tw_clock_unchecked": \{([\s\S]*?)\n    \S/m.exec(fs.readFileSync(api, "utf8")) || [])[1] || "";
    t("…api 同秒數、同三個欄位", /"p1_cooldown_s": 3600\b/.test(spec) && /"p1_cool_on": \("exchange", "symbol", "error"\)/.test(spec)); }
  else console.log("SKIP  api 端 tw_clock_unchecked 冷卻比對(需要 BLAVE_API_DIR)");
  t("…內文照 clock 選(variant _<clock>),三句都有英文退路;不寫平倉照常",
    /: clock \? "_" \+ clock : cert && e\.payload\.stage === "expired" \? "_expired" : e\.type === "ledger_short" && e\.payload && e\.payload\.unread === true \? "_unread" : ""/.test(src) && ["unmeasured", "far", "far_halt"].every((c) => src.includes("ev_tw_clock_unchecked_" + c + "_n:"))
    && /ev_tw_clock_unchecked_far_n: "[^"]*New positions are paused/.test(src) && !/ev_tw_clock_unchecked_(unmeasured|far_halt)_n: "[^"]*New positions/.test(src)
    && !/ev_tw_clock_unchecked[^\n]*closes still run/.test(src));
  const tr = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  t("…renderer 交三句內文", ["unmeasured", "far", "far_halt"].every((c) => new RegExp("ev_tw_clock_unchecked_" + c + "_n: t\\(\"tm\\.evClockUnchecked").test(tr))); }
t("stuck 那則有自己的標題與內文", src.includes("ev_order_unconfirmed_stuck:") && src.includes("ev_order_unconfirmed_stuck_n:"));
{ const x = p1FromState(R({ halted: true, at: NOW - 5, source: "reconciler", reason: "[order_unconfirmed_unparked] BTCUSDT: unknown" }), { halt: 0, err: 0 }, NOW);
  t("追蹤不了而整台暫停:halt 那則帶 unconfirmed,內文用專屬那句(有英文退路)", x.show.length === 1 && x.show[0].payload.unconfirmed === true
    && p1FromState(R({ halted: true, at: NOW - 5, source: "reconciler", reason: "3 strikes" }), { halt: 0, err: 0 }, NOW).show[0].payload.unconfirmed === false
    && src.includes("ev_halt_unconfirmed_n:")); }
{ const tags = ["hl_agent_gone", "hl_main_key", "hl_agent_foreign", "hl_key_plain"], tr = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const pay = (reason) => p1FromState(R({ halted: true, at: NOW - 5, source: "portfolio", reason }), { halt: 0, err: 0 }, NOW).show[0].payload;
  t("Hyperliquid 錢包停單:內文換成那一種的原因與按哪顆鈕;別的原因照一般那句,原文不進 payload", tags.every((g) => pay("Hyperliquid (hyperliquid): 中文 [" + g + "]").hl === g && new RegExp("ev_halt_" + g + "_n: \"[^\"]+ Press (Renew|Reconnect|Change Wallet) in Settings\\.\"").test(src) && tr.includes("ev_halt_" + g + "_n: t("))
    && !("hl" in pay("3 strikes")) && !JSON.stringify(pay("Hyperliquid (hyperliquid): 中文 [hl_main_key]")).includes("中文")
    && src.includes('e.payload.hl && tmLabels["ev_halt_" + e.payload.hl + "_n"] ? tmLabels["ev_halt_" + e.payload.hl + "_n"]'));
  const po = (l, k) => fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", l + ".po"), "utf8").split('msgid "' + k + '"')[1].split("\n")[1];
  t("…主錢包私鑰那句叫人換錢包,不叫人重新連接、不寫已外洩", /換到新錢包/.test(po("zh", "tm.evHaltHlMainKey")) && /按「換錢包」/.test(po("zh", "tm.evHaltHlMainKey")) && /Press Change Wallet in Settings\./.test(po("en", "tm.evHaltHlMainKey"))
    && !["zh", "en"].some((l) => ["tm.evHaltHlMainKey", "tr.hl.haltMainKey"].some((k) => /外洩|leaked|重新連接|Reconnect/.test(po(l, k))))); }
{ const x = p1FromState(R({ halted: true, at: NOW - 5, source: "reconciler", reason: "[order_unconfirmed_unparked] BTCUSDT: unknown" }), { halt: 0, err: 0 }, NOW);
  t("追蹤不了而整台暫停:payload 帶標的(標題接「· BTCUSDT」)", x.show[0].payload.symbol === "BTCUSDT"); }
{ const x = p1FromState(R({ halted: false }, [{ ts: NOW - 9, symbol: "BTCUSDT", kind: "order_unconfirmed", manual: true, park_id: "manual:B:1" },
  { ts: NOW - 8, symbol: "ETHUSDT", kind: "order_unconfirmed", stuck: true, close_all: true, inflight_id: "ETHUSDT_market" }]), { halt: 0, err: 0 }, NOW);
  t("manual 停車第一列不叫(HALT 已叫);全部平倉沒平到那列帶 close_all", x.show.length === 1 && x.show[0].payload.close_all === true
    && src.includes("ev_order_unconfirmed_close_all:") && src.includes("ev_order_unconfirmed_close_all_n:")); }
// 全部平倉刻意沒送單那列(manager/flatten manual_close_required):不再當「下單失敗」叫;同 api 的分流與 reason
{ const MC = (extra) => Object.assign({ ts: NOW - 5, symbol: "TMF", kind: "manual_close_required", exchange: "capital", symbols: "TMF" }, extra);
  const pick = (row) => p1FromState(R({ halted: false }, [row]), { halt: 0, err: 0 }, NOW).show[0];
  const q = pick(MC({ reason: "queued", until: 1793899200 })), id = pick(MC({})), lag = pick(MC({ reason: "snapshot_lag", exchange: "president" }));
  t("manual_close_required:群益 queued／identity(或沒帶)、統一 snapshot_lag 都叫自己的型別,payload 帶 reason 與 until",
    q.type === "manual_close_required" && q.payload.reason === "queued" && q.payload.until === 1793899200
    && id.type === "manual_close_required" && id.payload.reason === "identity" && lag.payload.reason === "snapshot_lag");
  t("manual_close_required:永豐 snapshot_lag 也叫自己的型別(同 api agent_overview);永豐沒有身分問題那種",
    pick(MC({ exchange: "sinopac", reason: "snapshot_lag" })).type === "manual_close_required" && pick(MC({ exchange: "sinopac", reason: "identity" })).type === "order_error");
  t("manual_close_required:統一、永豐盤中的 queued(沒帶 open)同群益,不叫交易所拒單;只帶 open 的認不得",
    ["president", "sinopac"].every((exchange) => { const x = pick(MC({ exchange, reason: "queued", until: 1793899200 }));
      return x.type === "manual_close_required" && x.payload.reason === "queued" && x.payload.broker === exchange && pick(MC({ exchange, reason: "queued", open: 1793899200 })).type === "order_error"; }));
  t("manual_close_required:加密交易所的 snapshot_lag 也叫自己的型別(同 api notify.lag_crypto);沒有標的、模擬帳戶、別的 reason 照舊",
    ["binance", "coinw", "hyperliquid"].every((exchange) => { const x = pick(MC({ exchange, reason: "snapshot_lag", symbols: "BTCUSDT" })); return x.type === "manual_close_required" && x.payload.crypto === true && x.payload.broker === exchange; })
    && !("crypto" in lag.payload) && [{ symbols: "" }, { symbols: " , " }, { reason: "queued" }, { reason: "identity" }, { exchange: "touchance" }, { exchange: "*" }].every((o) => pick(MC({ exchange: "coinw", reason: "snapshot_lag", symbols: "BTCUSDT", ...o })).type === "order_error")
    && !pick(MC({ exchange: "paper", reason: "snapshot_lag", symbols: "BTCUSDT" })));
  t("manual_close_required:認不得的組合照舊當拒單(統一沒有身分問題、新 reason)",
    pick(MC({ exchange: "president", reason: "identity" })).type === "order_error" && pick(MC({ reason: "new_one" })).type === "order_error");
  t("本機通知的標題與內文按 reason 換",
    /ev_manual_close_required_queued_n: "The last order’s result isn’t confirmed yet\./.test(src)
    && !/Order failed|rejected/.test((src.match(/ev_manual_close_required[^\n]*/g) || []).join(" "))); }
{ const tr = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  t("畫面交給主行程的字:manual_close_required 三種標題與內文都有",
    ["ev_manual_close_required:", "ev_manual_close_required_n:", "ev_manual_close_required_lag:", "ev_manual_close_required_lag_n:",
     "ev_manual_close_required_queued:", "ev_manual_close_required_queued_n:"].every((k) => tr.includes(k) && src.includes(k))); }
// 平倉沒做成每一種 × 每一家(tests/_close_rows.js):跑真的 p1Sync,字取 strings.js(畫面交給主行程的那一份)。只有盤中部位還開著的才叫
{ const CR = require("./_close_rows.js"), RD = path.join(__dirname, "..", "shell", "renderer"), tr = fs.readFileSync(path.join(RD, "trade.js"), "utf8");
  const STR = new Function(fs.readFileSync(path.join(RD, "strings.js"), "utf8") + "; return STRINGS;")();
  const body = src.slice(src.indexOf("function p1CloseWaitsNote("), src.indexOf("\nfunction p1ManualClose(")) + src.slice(src.indexOf("const P1_MERGE = "), src.indexOf("\n/* 點了併成一則")) + "\n" + src.slice(src.indexOf("function p1Sync()"), src.indexOf("\n/* 重複提醒那三則的字")) + src.slice(src.indexOf("function p1QuotaNote("), src.indexOf("\n}\n", src.indexOf("function p1QuotaNote(")) + 3) + src.slice(src.indexOf("function p1SpotSay("), src.indexOf("\n}\n", src.indexOf("function p1SpotSay(")) + 3), rem = /const remVenue = [\s\S]*?;\n/.exec(src)[0] + src.slice(src.indexOf("function p1CloseAcct("), src.indexOf("// protect_not_resized 的 PROTECT_P1 reason")).replace(/require\("\.\/daemon"\)/g, "D0.DAEMON");
  const say = (lang, rows, accts, rep) => { const out = [], L = { notifPrefixLocal: "", remHaltTitle: "" };
    for (const m of tr.matchAll(/\b((?:ev_(?:manual_close_required|close_unconfirmed|order_error|order_unconfirmed\w*|close_quota_out\w*|halt_unexplained|unx|hl_vault_deposit)\w*)|broker(?:Capital|President|Sinopac|Fubon)|fb_(?:TXF|MXF|TMF)|stop_(?:tp|ask_sl|ask_both)): t\("([^"]+)"\)/g)) L[m[1]] = STR[lang][m[2]];
    for (const m of tr.matchAll(/\b(ev_(?:order_unconfirmed_close|close_unconfirmed|close_quota_out)\w*): pn\(\[([^\]]+)\]\)/g)) L[m[1]] = [...m[2].matchAll(/t\("([^"]+)"\)/g)].map((x) => STR[lang][x[1]]).join(lang === "zh" ? "" : " ");
    for (const m of tr.matchAll(/\b(ev_broker_cert_expiring_live\w*|tw_day): t\("([^"]+)"/g)) L[m[1]] = STR[lang][m[2]];
    for (const m of tr.matchAll(/\b(ev_manual_close_required_lag_crypto_n): pn\(\[([^\]]+)\]\)/g)) L[m[1]] = [...m[2].matchAll(/t\("([^"]+)", PN\)/g)].map((x) => STR[lang][x[1]]).join(lang === "zh" ? "" : " ");
    const T0 = CR.OPEN * 1000 - 299000; class D extends Date { static now() { return T0; } }
    const N = Object.assign(function (x) { out.push(x); return { on() {}, show() {} }; }, { isSupported: () => true });
    new Function("Notification", "tmLabels", "uiLang", "rows", "Date", "D0", "accts", "rep", `
      const _tradeHost = { status: () => ({ alive: true, report: { venues: {}, events: [], trade_accounts: accts, order_errors: rows, halt: { halted: false }, ...rep } }) }, app = {}, BrowserWindow = {};
      let p1Marks = { id: 0, halt: 0, err: 0, unx: [], rem: {} }, p1Badge = 0; const p1LastShown = {}, p1ErrCool = {}, p1Alive = new Set(), p1Num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
      const p1Save = () => {}, p1Remind = () => ({ show: [], rem: {} }), p1RemindEvents = () => ({ show: [], rem: {} }), remLabelsIn = () => true, remNotify = () => {}, notifWatch = () => {}, showMain = () => {}, tradePaperOnly = () => false, p1StratLabel = null, venueName = (x) => ({ capital: "群益期貨", sinopac: "永豐期貨" }[x] || x);
      ${/^const p1Str = .*$/m.exec(src)[0]}\n${rem}\n${body}\np1Sync();`.replace(/^/, "const { p1Pick, p1FromState, p1Cooling, p1CoolStamp, p2Notify, p1HangAcct, protectVariant, p1Fill, p1WithStrat, P1_AMR_REASONS, P1_SAY_KINDS, P1_UNSURE_TYPES, p1Throttle, TT } = D0;"))(N, L, lang, rows, D,
      { p1Pick, p1FromState, p1Cooling, p1CoolStamp, p2Notify, p1HangAcct: () => "", protectVariant, p1Fill: (n, p) => (p && "usdc" in p ? p1Fill(n, p) : n), p1WithStrat: (_s, n) => n, P1_AMR_REASONS, P1_SAY_KINDS, P1_UNSURE_TYPES, p1Throttle, TT, DAEMON: require("../shell/daemon.js") }, accts, rep);
    return out; };
  const SY = (lang, ex) => (String(ex).startsWith("fubon") ? { zh: "微台", en: "Micro TAIEX" }[lang] : "TMF");   // 富邦寫商品名(designer fubon-market-open copy-lots §1),別家寫代號
  const BR = { zh: { capital: "群益", president: "統一", sinopac: "永豐", fubon: "富邦" }, en: { capital: "Capital", president: "President", sinopac: "SinoPac", fubon: "Fubon" } };   // 內文逐字照 designer close-rows-review §7.3
  const Q = { zh: ["{b}部位這次沒平倉", "上一筆單的結果還沒確定。"], en: ["{b} positions not closed", "The last order’s result isn’t confirmed yet. "] }, CK = { zh: "到券商 app 看過委託再平。", en: "Check your orders in your broker app before closing there." };
  const WANT = { zh: { C1: ["{b}平倉還沒回報", CK.zh], C2: ["{b}平倉還沒回報", CK.zh], G2: [Q.zh[0], "部位還在。到券商 app 平掉。"],
      D1: [Q.zh[0], Q.zh[1] + CK.zh], "D1 沒有時間": [Q.zh[0], Q.zh[1] + CK.zh], D2: [Q.zh[0], "還沒讀到最新的部位。到{b} app 看過委託再平。"] },
    en: { C1: ["{b} close not reported yet", CK.en], C2: ["{b} close not reported yet", CK.en], G2: [Q.en[0], "The position is still open. Close it in your broker app."],
      D1: [Q.en[0], Q.en[1] + CK.en], "D1 沒有時間": [Q.en[0], Q.en[1] + CK.en], D2: [Q.en[0], "Blave hasn’t read the latest positions yet. Check your orders in {b}’s app before closing there."] } };
  const bad = [];
  for (const lang of ["zh", "en"]) for (const r of CR.ROWS.concat(CR.FUBON)) { const got = say(lang, [r.row]), w = WANT[lang][r.name];
    const okRow = r.level === 2 || r.level === 3 ? got.length === 0 : r.before === "identity" ? got.length === 1 && got[0].title === STR[lang]["tm.evCloseIdentity"] + " · " + SY(lang, r.row.exchange)
      : w ? got.length === 1 && got[0].title === w[0].replace("{b}", BR[lang][r.row.exchange]) + " · " + SY(lang, r.row.exchange) && got[0].body === w[1].replace("{b}", BR[lang][r.row.exchange]) : got.length === 1 && got[0].title === STR[lang]["tr.ov.evErr"] + " · " + SY(lang, r.row.exchange);
    if (!okRow) bad.push(lang + " " + r.id + " " + JSON.stringify(got)); }
  t("平倉沒做成每一種 × 每一家 × 兩語的系統通知(" + CR.ROWS.concat(CR.FUBON).length * 2 + " 格):開盤前那幾種不叫,沒回報、還在等、沒成交(盤中)叫自己的標題與內文,認不得的照舊叫拒單", bad.length === 0);
  if (bad.length) console.log(bad.join("\n"));
  { const F = (sym, ex) => ({ ts: new Date(CR.OPEN * 1000 - 304000).toISOString().replace("Z", ""), symbol: sym, exchange: ex, error: "x" }), ti = (lang, sym, ex) => say(lang, [F(sym, ex)]).map((x) => x.title).join();
    t("富邦的拒單通知寫商品名:大台、小台、微台,加開的帳戶也是;別家照舊寫代號", ["zh", "en"].every((l) => { const e = STR[l]["tr.ov.evErr"] + " · ", w = l === "zh" ? ["大台", "小台", "微台"] : ["Full-size TAIEX", "Mini TAIEX", "Micro TAIEX"];
      return ["TXF", "MXF", "TMF"].every((sym, i) => ti(l, sym, "fubon") === e + w[i] && ti(l, sym, "fubon__a2") === e + w[i] && ti(l, sym, "sinopac") === e + sym); }), ti("zh", "TMF", "fubon")); }
  // 加密交易所的快照落後:點名標的、先請他核對;對不上帳時也是這句。台灣券商那句在上面(D2)
  { const L = { symbol: "BTCUSDT,ETHUSDT", symbols: "BTCUSDT,ETHUSDT", ts: new Date(CR.OPEN * 1000 - 304000).toISOString().replace("Z", ""), exchange: "coinw", kind: "manual_close_required", reason: "snapshot_lag", error: "close-all: RAW" };
    const unx = { halt: { halted: true, at: new Date(CR.OPEN * 1000 - 400000).toISOString().replace("Z", ""), unexplained: [{ park_id: "z", venue: "coinw", at: "2020-01-01T00:00:00" }] } };
    const z = say("zh", [L]), e = say("en", [L]), m = say("zh", [L], [], unx).filter((x) => /沒平倉/.test(x.title));
    t("加密交易所的快照落後:標題同一個、內文點名標的先請他核對,不印機器原文", z.length === 1 && z[0].title === "部位這次沒平倉 · BTCUSDT,ETHUSDT"
      && z[0].body === "BTCUSDT、ETHUSDT 還沒讀到最新的部位，這次沒有平倉。先到 CoinW app 核對部位。Blave 的還在，就過 1 分鐘再跟 AI 說「全部平倉」。" && m.length === 1 && m[0].body === z[0].body
      && e.length === 1 && e[0].body === "Not closed: BTCUSDT, ETHUSDT. Blave hasn’t read the latest positions yet. Check CoinW’s app first. If Blave’s part is still open, tell the AI “close all positions” again after 1 minute.", JSON.stringify([z, e, m]));
    t("…英文退路跟字串表逐字同", src.includes("ev_manual_close_required_lag_crypto_n: " + JSON.stringify(STR.en["tr.ov.evLagCrypto"] + " " + STR.en["tr.ov.evLagCryptoDo"]))); }
  // 平倉結果不明:真的 p1Sync 跑出來的內文與 api agent_event_copy 那幾張表逐字同(去掉記號與「下單結果不明」那段開頭);標題同 api 的 _CLOSE_PART_TITLE
  { const apiNotify = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "notify.py"), at = CR.OPEN - 299 - 4;
    const run = fs.existsSync(apiNotify) && require("child_process").spawnSync(process.env.BLAVE_PYTHON || "python3", ["-I", "-c", `
import ast, json, sys
src = open(sys.argv[1], encoding="utf-8").read(); ns = {}
want = {"_join", "_NO_REPORT", "_NO_REPORT_PART", "_CHECK_ORDERS", "_WAIT_RESULT", "_CLOSE_WAITS_HEAD", "_CLOSE_WAITS_HANDS", "_CLOSE_WAITS_LONG", "_CLOSE_WAITS_TAIL", "_UNCONFIRMED_CLOSE_WAITS", "_UNCONFIRMED_CLOSE_SENT", "_CLOSE_PART_TITLE"}
for n in ast.parse(src).body:
    if (getattr(n, "name", None) or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None))) in want: exec(compile(ast.Module([n], []), "notify", "exec"), ns)
j = lambda a, b: ns["_join"](ns[a], ns[b])
print(json.dumps({"all": {"": j("_NO_REPORT", "_WAIT_RESULT"), "_part": j("_NO_REPORT_PART", "_WAIT_RESULT")}, "title": ns["_CLOSE_PART_TITLE"], "sent": {"_part" if k else "": v for k, v in ns["_UNCONFIRMED_CLOSE_SENT"].items()},
  "waits": {("_short" if k[1] else "") + ("_part" if k[0] else ""): v for k, v in ns["_UNCONFIRMED_CLOSE_WAITS"].items()}}))`, apiNotify], { encoding: "utf8" });
    let A = null; try { A = JSON.parse(run.stdout); } catch (e) { /* 下面記成紅 */ }
    if (!run) console.log("SKIP  平倉結果不明的通知跟 api 逐字比(需要 monorepo 版面或 BLAVE_API_DIR)");
    else { const bad = []; let n = 0;
      for (const [i, lang] of [[0, "en"], [1, "zh"]]) for (const x of ["capital", "president", "sinopac", "fubon"]) for (const part of [false, true]) {
        const row = (o) => say(lang, [{ ts: at, symbol: "TMF", symbols: "TMF", exchange: x, error: "x", ...(part ? { part_filled: true } : {}), ...o }]), b = BR[lang][x], app = lang === "zh" ? (b + " app ") : b, p = part ? "_part" : "";
        const body = (s) => s.replace(/^🚨 /, "").replace(lang === "zh" ? /^下單結果不明：.*?\{venue_zh_bare\}。/ : /^Order outcome unknown: .*?\{strat_en\}\. /, "").split("{broker_" + lang + "}").join(b).split("{firm_en}").join(b).split("{app_zh}").join(app);
        for (const [what, got, want] of [["all", row({ kind: "close_unconfirmed", reason: "no_report", close_waits_short: true }), A && A.all[p]], ["sent", row({ kind: "order_unconfirmed", reduce_only: true }), A && A.sent[p]],
          ["waits", row({ kind: "order_unconfirmed", close_waits: true }), A && A.waits[p]], ["waits_short", row({ kind: "order_unconfirmed", close_waits: true, close_waits_short: true }), A && A.waits["_short" + p]]]) { n++;
          const title = part && what === "all" && A ? A.title[lang === "zh" ? 0 : 2].replace("{broker_" + lang + "}", b) + " · " + SY(lang, x) : null;
          if (!want || got.length !== 1 || got[0].body !== body(want[i]) || (title && got[0].title !== title)) bad.push([lang, x, what + p, JSON.stringify(got), want && body(want[i]), title].join(" ")); } }
      t("平倉結果不明的通知:全部平倉、約 2 分鐘、最多 16 分鐘、下一筆不等它,各有沒有成交幾口,四家兩語跟 api 逐字同(" + n + " 格)", bad.length === 0, bad.slice(0, 3).join("\n") || String(run.stderr).slice(-300)); } }
  // 平倉單查到沒成交、部位還在(close_unconfirmed 列補 still_open):不說「還沒回報」,標題與內文跟 api 逐字同;判是哪種列跟頁面同一個
  { const apiNotify = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "notify.py"), now = CR.OPEN - 299, iso = (s) => new Date(s * 1000).toISOString().replace("Z", "");
    const E = (o) => ({ ts: iso(now - 200), symbol: "TMF", symbols: "TMF", exchange: "capital", kind: "close_unconfirmed", reason: "no_report", close_waits_short: true, park_id: "p1", error: "x", ...o }), OPEN = { still_open: true, still_open_at: (now - 5) * 1000 };
    const HALT = { halt: { halted: true, at: iso(now - 210) }, last_flatten: { started_at: iso(now - 205), done_at: iso(now - 199), venues: ["capital"] } }, AC = [{ id: "capital", name: "主力" }, { id: "capital__a2", name: "Main 2" }];
    const run = fs.existsSync(apiNotify) && require("child_process").spawnSync(process.env.BLAVE_PYTHON || "python3", ["-I", "-c", `
import ast, json, sys
ns = {}
for n in ast.parse(open(sys.argv[1], encoding="utf-8").read()).body:
    k = getattr(n.targets[0], "id", None) if isinstance(n, ast.Assign) else None
    if k in ("_CLOSE_NOT_FILLED", "_CLOSE_PART_FILLED", "_CLOSE_ALL_FAILED_TITLE"): ns[k] = ast.literal_eval(n.value)
    if k == "_P1_TITLES": ns["title"] = next(ast.literal_eval(v) for a, v in zip(n.value.keys, n.value.values) if getattr(a, "value", None) == "order_unconfirmed_released")
print(json.dumps(ns))`, apiNotify], { encoding: "utf8" });
    let A = null; try { A = JSON.parse(run.stdout); } catch (e) { /* 下面記成紅 */ }
    if (!run) console.log("SKIP  平倉單沒成交、部位還在的通知跟 api 逐字比(需要 monorepo 版面或 BLAVE_API_DIR)");
    else { const bad = []; let n = 0;
      for (const [i, lang] of [[0, "en"], [1, "zh"]]) for (const x of ["capital", "president", "sinopac", "fubon"]) for (const part of [false, true]) for (const [how, o] of [["之後查到", OPEN], ["寫下時就知道", { ts: iso(now - 5), park_id: undefined, close_waits_short: undefined, still_open: true, still_open_at: (now - 5) * 1000 + 500 }]]) { n++;
        const got = say(lang, [E({ exchange: x, ...(part ? { part_filled: true } : {}), ...o })], null, HALT), b = BR[lang][x], V = { symbol: SY(lang, x), acct_en: "", acct_zh: " ", where_en: b + "’s app", where_zh: b + " app " };
        const want = A && [(part ? A._CLOSE_ALL_FAILED_TITLE : A.title)[lang === "zh" ? 0 : 2] + " · " + SY(lang, x), (part ? A._CLOSE_PART_FILLED : A._CLOSE_NOT_FILLED)[i].replace(/^🚨 /, "").replace(/\{(\w+)\}/g, (_, k) => V[k]).replace(/微台 /g, "微台")];
        if (!want || got.length !== 1 || got[0].title !== want[0] || got[0].body !== want[1]) bad.push([lang, x, part, how, JSON.stringify(got), JSON.stringify(want)].join(" ")); }
      t("平倉單沒成交、只成交一部分,部位還在:標題與內文跟 api 逐字同(" + n + " 格:四家 × 兩語 × 之後查到、寫下時就知道)", n === 32 && !bad.length, bad.slice(0, 2).join("\n") || String(run.stderr).slice(-300)); }
    const two = say("zh", [E({ account: "capital", ...OPEN }), E({ account: "capital__a2", part_filled: true, ...OPEN })], AC, HALT).map((g) => g.title + "|" + g.body);
    t("…多帳戶:同一分鐘兩個帳戶各一則,標題接帳戶名", two.join("\n") === "平倉沒有成交 · 主力 · TMF|TMF 的平倉單沒有成交，部位還在。到群益 app 平掉。\n平倉沒有完成 · Main 2 · TMF|TMF 的平倉單只成交一部分，其餘部位還在。到群益 app 平掉。", two.join("\n"));
    const go = (rows, mark, rep, at = now) => p1FromState({ ...HALT, ...rep, order_errors: rows }, { halt: NOW, unx: [], err: mark }, at), ty = (g) => g.show.map((s) => s.type + (s.payload.not_filled ? ":" + s.payload.not_filled : s.payload.reason ? ":" + s.payload.reason : "")).join(), REL = "order_unconfirmed_released:";
    for (const [name, o, first] of [["還沒回報", {}, "close_unconfirmed:no_report"], ["已成交一部分、其餘還沒回報", { part_filled: true }, "close_unconfirmed:no_report"], ["等開盤(不叫)", { reason: "wait_open", open: now - 100, until: now - 40, accepted: true }, ""]]) {
      const a = go([E(o)], now - 600, {}, now - 195), b = go([E({ ...o, ...OPEN })], a.err), c = go([E({ ...o, ...OPEN })], b.err), w = REL + (o.part_filled ? "part" : "none");
      t("…先" + name + ",之後查到沒成交:再叫一則結果;同一列不叫第三次", ty(a) === first && ty(b) === w && ty(c) === "", [ty(a), ty(b), ty(c)].join(" | ")); }
    { const S = E({ ts: iso(now - 5), still_open: true, still_open_at: (now - 5) * 1000 + 500 }), a = go([S], now - 600), b = go([S, E({ ts: iso(now - 4.9), symbol: "TXF", symbols: "TXF" })], a.err);
      t("…寫下時就知道的只叫一則;半秒內另一個標的的那列照叫", ty(a) === REL + "none" && ty(b) === "close_unconfirmed:no_report" && b.show[0].payload.symbol === "TXF", ty(a) + " | " + ty(b)); }
    const NO = [["又在下單了", { halt: { halted: false } }], ["查到之後啟動過又停", { halt: { halted: true, at: iso(now - 2) } }], ["查到之後又平過這一家", { last_flatten: { started_at: iso(now - 3), venues: ["capital"] } }], ["這一家對不上帳", { halt: { ...HALT.halt, unexplained: [{ park_id: "z", venue: "capital", at: iso(now - 9999) }] } }]];
    t("…不能叫他自己平的(又在下單、之後啟動過、又平過這一家、對不上帳):叫過的那列不再叫,之後條件變了也不補叫", NO.every(([, rep]) => { const g = go([E(OPEN)], now - 199, rep); return !g.show.some((s) => s.payload.not_filled) && ty(go([E(OPEN)], g.err)) === ""; }));
    { const both = go([E({ ...OPEN, unsure: true })], now - 199), first = go([E({ ...OPEN, unsure: true })], now - 600);
      t("…同一列又帶結果不明(unsure):不叫他去平,之後也不補叫(同 api _still_open)", !both.show.some((s) => s.payload.not_filled) && ty(go([E(OPEN)], both.err)) === "" && !first.show.some((s) => s.payload.not_filled) && [false, null, 1].every((unsure) => ty(go([E({ ...OPEN, unsure })], now - 199)) === REL + "none"), ty(both) + " | " + ty(first)); }
    t("…只停那個帳戶也叫;查到的時間讀不到就照原本的", ty(go([E(OPEN)], now - 199, { halt: { halted: false }, trade_accounts: [{ id: "capital", halt: HALT.halt }] })) === REL + "none" && ty(go([E({ still_open: true })], now - 600)) === "close_unconfirmed:no_report");
    { const cut = (s, f) => { const i = s.indexOf("function " + f + "("); return s.slice(i, s.indexOf("\n}\n", i) + 2); }, one = /^function trCloseNotFilled\(.*$/m.exec(tr)[0], page = new Function(/^function trTwHm\(.*$/m.exec(tr)[0] + cut(tr, "trCloseCase") + one + "; return trCloseNotFilled;")();
      const cells = []; for (const kind of ["close_unconfirmed", "manual_close_required", "order_unconfirmed", null]) for (const exchange of ["capital", "fubon", "okx", "*"]) for (const reason of ["no_report", "wait_open", "no_fill", null]) for (const still_open of [true, 1, undefined]) for (const w of [{}, { open: now, until: now + 60 }]) cells.push({ kind, exchange, reason, still_open, ...w });
      const own = new Function(/^const p1TwAt = .*$/m.exec(src)[0] + cut(src, "p1CloseCase") + /^const p1CloseNotFilled = .*$/m.exec(src)[0] + " return p1CloseNotFilled;")();
      t("…算不算這種列跟頁面同一個判斷(" + cells.length + " 格)", cells.every((e) => own(e) === page(e)) && cells.some(own)); } }
  // 全部平倉那張結果不明的單(order_unconfirmed、close_all)查到沒成交、部位還在(released、still_open):同一型,字與條件同 api
  { const apiDir = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw"), apiNotify = path.join(apiDir, "notify.py"), now = CR.OPEN - 299, iso = (s) => new Date(s * 1000).toISOString().replace("Z", "");
    const E = (o) => ({ ts: iso(now - 200), symbol: "BTCUSDT", exchange: "okx", kind: "order_unconfirmed", stuck: true, close_all: true, reduce_only: true, park_id: "p1", error: "x", ...o }), REL = { released: true, released_at: iso(now - 5), filled: false, still_open: true };
    const HALT = { halt: { halted: true, at: iso(now - 210) }, last_flatten: { started_at: iso(now - 205), done_at: iso(now - 199), venues: ["okx"] } }, STOP = { stop_case: "gone", stop_kind: "sl", side: "long", qty: "0.01 BTC", held: "0.01 BTC", exchange: "coinw" };
    const VARS = [["none", {}], ["part", { part_filled: true }], ["fired", { stop_fired: true }], ["fired 有 stop_case", { ...STOP, stop_fired: true }], ["ask sl", STOP], ["ask tp", { ...STOP, stop_kind: "tp" }], ["ask both", { ...STOP, stop_kind: "both" }]];
    const VENUES = ["okx", "binance", "bingx", "bybit", "bitget", "gateio", "bitunix", "stockcoin", "coinw", "kucoin", "hyperliquid", "capital", "president", "sinopac", "fubon", "*"];
    const cells = []; for (const x of VENUES) for (const [name, o] of VARS) if (x !== "*" || !/ask/.test(name)) cells.push([x, name, E({ ...REL, ...o, exchange: x })]);
    const py = (code, input) => { const g = require("child_process").spawnSync(process.env.BLAVE_PYTHON || "python3", ["-I", "-c", code, apiDir], { input: JSON.stringify(input), encoding: "utf8", maxBuffer: 1 << 26 }); try { return JSON.parse(g.stdout); } catch (e) { console.log("      " + String(g.stderr).slice(-400)); return null; } };
    if (!fs.existsSync(apiNotify)) console.log("SKIP  全部平倉查到沒成交、部位還在的通知跟 api 比(需要 monorepo 版面或 BLAVE_API_DIR)");
    else {
      // 字:api 的 agent_event_copy、_pick_title 真的那幾張表,欄位照 _event_fields 的寫法代
      const A = py(`
import ast, json, re, sys
tree = ast.parse(open(sys.argv[1] + "/notify.py", encoding="utf-8").read()); ns = {"re": re}
want = {"_CLOSE_NOT_FILLED", "_CLOSE_PART_FILLED", "_STOP_FIRED_OPEN", "_STOP_NOT_FIRED_OPEN", "_STOP_FIRED_OPEN_TITLE", "_CLOSE_ALL_FAILED_TITLE", "_VENUE_NAMES", "_STOP_ASK_STOP", "_ASCII_ALNUM", "_pad", "_app_zh", "stop_ask", "_SIDES"}
for n in tree.body:
    k = getattr(n, "name", None) or (getattr(n.targets[0], "id", None) if isinstance(n, ast.Assign) else None)
    if k in want: exec(compile(ast.Module([n], []), "notify", "exec"), ns)
    if k == "_P1_TITLES": title = next(ast.literal_eval(v) for a, v in zip(n.value.keys, n.value.values) if getattr(a, "value", None) == "order_unconfirmed_released")
ns["_STOP_ASK"] = {"shrunk", "gone"}; out = []
for e in json.load(sys.stdin):
    ask, firm = ns["stop_ask"](e), ns["_VENUE_NAMES"].get(e["exchange"])
    copy, head = (ns["_STOP_FIRED_OPEN"], ns["_STOP_FIRED_OPEN_TITLE"]) if e.get("stop_fired") else (ns["_STOP_NOT_FIRED_OPEN"], ns["_STOP_FIRED_OPEN_TITLE"]) if ask else (ns["_CLOSE_PART_FILLED"], ns["_CLOSE_ALL_FAILED_TITLE"]) if e.get("part_filled") else (ns["_CLOSE_NOT_FILLED"], title)
    stop = ns["_STOP_ASK_STOP"].get(e.get("stop_kind"), ns["_STOP_ASK_STOP"]["sl"])
    f = dict(symbol=e["symbol"], acct_en="", acct_zh=" ", where_en=firm[0] + "’s app" if firm else "your exchange or broker app", where_zh=ns["_app_zh"](firm[1]) if firm else "交易所或券商 app ",
             app_en=firm[0] if firm else "exchange", app_zh=ns["_app_zh"](firm[1]) if firm else "交易所 app ", stop_en=stop[0], stop_zh=stop[1])
    out.append({"en": [head[2], copy[0].format(**f)], "zh": [head[0], copy[1].format(**f)]})
print(json.dumps(out))`, cells.map((c) => c[2]));
      const bad = []; for (const lang of ["en", "zh"]) cells.forEach(([x, name, e], i) => { const got = say(lang, [e], null, { ...HALT, last_flatten: undefined }), w = A && A[i][lang];
        if (!w || got.length !== 1 || got[0].title !== w[0] + " · BTCUSDT" || got[0].body !== w[1].replace(/^🚨 /, "")) bad.push([lang, x, name, JSON.stringify(got), JSON.stringify(w)].join(" ")); });
      t("全部平倉的單查到沒成交、部位還在:標題與內文跟 api 逐字同(" + cells.length * 2 + " 格:" + VENUES.length + " 家 × 沒成交、部分、停損觸發了、停損沒平到)", !bad.length, bad.slice(0, 3).join("\n"));
      const known = py(`
import ast, json, sys
print(json.dumps(next(list(ast.literal_eval(n.value)) for n in ast.parse(open(sys.argv[1] + "/notify.py", encoding="utf-8").read()).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "_VENUE_NAMES")))`, []);
      t("…認得的交易所名單跟 api 同一份", !!known && known.slice().sort().join() === JSON.parse((/^const P1_VENUES = (\[.*?\]);/m.exec(src) || ["", "[]"])[1]).sort().join());
      // 條件:api agent_overview 的 _still_open(與它用到的那幾個)真的函式,一格一格比
      const at = (s) => ({ halted: true, at: iso(now + s) }), off = { halted: false }, unx = (h, venue) => ({ ...h, unexplained: [{ park_id: "z", venue, at: iso(now - 9999) }] }), acct = (id, o) => ({ id, venue: id.replace(/__a\d+$/, ""), ...o }), F = (s, venues, more) => ({ last_flatten: { started_at: iso(now + s), done_at: iso(now + s + 1), venues, ...more } });
      const REPS = [HALT, { halt: off }, {}, { halt: at(-2) }, { halt: { halted: true } }, { halt: { halted: true, at: "x" } }, { halt: at(-210), ...F(-3, ["okx"]) }, { halt: at(-210), ...F(-3, ["binance"]) }, { halt: at(-210), ...F(-3, [], { done_at: null }) }, { halt: at(-210), ...F(-3, []) }, { halt: at(-210), ...F(-300, ["okx"], { closed_since: { okx: iso(now - 2) } }) },
        { halt: at(-210), last_flatten: { venues: ["okx"], started_at: "x" } }, { halt: at(-210), last_flatten: { started_at: iso(now - 3) } }, { halt: unx(at(-210), "okx") }, { halt: unx(at(-210), "binance") }, { halt: { ...at(-210), park_mismatch: { park_id: "q", venue: "okx" } } },
        { halt: off, trade_accounts: [acct("okx", { halt: at(-210) }), acct("okx__a2", { halt: off })] }, { halt: off, trade_accounts: [acct("okx", { halt: off }), acct("okx__a2", { halt: at(-210) })] }, { halt: off, trade_accounts: [acct("okx", { halt: at(-2) }), acct("okx__a2", { halt: at(-210) })] }, { halt: at(-210), trade_accounts: [acct("okx", { halt: at(-2) }), acct("okx__a2", { halt: unx(at(-210), "okx") })] },
        { halt: at(-210), trade_accounts: [acct("okx", F(-3, ["okx"])), acct("okx__a2", {})] }, { halt: at(-210), trade_accounts: [acct("okx", {}), acct("okx__a2", F(-3, ["okx__a2"]))] }];
      const ROWS = [{}, { account: "okx" }, { account: "okx__a2" }, { exchange: "*", park_id: undefined, inflight_id: "BTCUSDT_market" }, { exchange: "*", account: "okx__a2" }, { exchange: "paper" }, { still_open: 1 }, { still_open: undefined }, { filled: true }, { filled: undefined }, { unsure: true }, { interrupted: true }, { close_all: undefined }, { released: undefined }, { released_at: undefined }, { part_filled: true }, { stop_fired: true }];
      const grid = REPS.flatMap((rep) => ROWS.map((o) => [{ ...rep, reported_at: iso(now) }, E({ ...REL, ...o })]));
      const B = py(`
import ast, json, sys, re
from datetime import datetime, timedelta
sys.path.insert(0, sys.argv[1] + "/..")
names = {"_VENUE_NAMES"}; no = {}
for n in ast.parse(open(sys.argv[1] + "/notify.py", encoding="utf-8").read()).body:
    if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) in names: exec(compile(ast.Module([n], []), "notify", "exec"), no)
class A: venue_of = staticmethod(lambda v: re.sub(r"__a\\d+$", "", v) if isinstance(v, str) else v)
def when(v):
    try: return datetime.fromisoformat(v) if isinstance(v, str) else None
    except ValueError: return None
ns = {"accounts": A, "notify": type("N", (), no), "datetime": datetime, "timedelta": timedelta, "_when": when}
for n in ast.parse(open(sys.argv[1] + "/agent_overview.py", encoding="utf-8").read()).body:
    if getattr(n, "name", None) in {"_still_open", "_to_close", "_held_since", "_closed_after", "_levels", "_halts_of", "_recheck", "_off_venues", "_unexplained"} or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "_UNEXPLAINED_MAX"): exec(compile(ast.Module([n], []), "ov", "exec"), ns)
print(json.dumps([e.get("released") is True and ns["_still_open"](r, e, when(e.get("released_at"))) for r, e in json.load(sys.stdin)]))`, grid);
      const mine = grid.map(([r, e]) => p1FromState({ ...r, order_errors: [e] }, { halt: NOW, unx: ["z", "q"], err: now - 199 }, now).show.some((s) => !!s.payload.not_filled)), odd = B ? grid.filter((_, i) => mine[i] !== B[i]) : null;
      t("…要不要叫他自己平跟 api 的真函式同一個結果(" + grid.length + " 格:" + REPS.length + " 種暫停與平倉 × " + ROWS.length + " 種列)", !!odd && !odd.length && mine.filter(Boolean).length > 20 && mine.some((x) => !x), odd ? odd.slice(0, 4).map((x) => JSON.stringify(x)).join("\n") + " " + odd.length + " 格不同" : ""); }
    const go = (rows, mark, rep, at = now) => p1FromState({ ...HALT, ...rep, order_errors: rows }, { halt: NOW, unx: [], err: mark }, at), ty = (g) => g.show.map((s) => s.type + (s.payload.not_filled ? ":" + s.payload.not_filled : "")).join(), W = "order_unconfirmed_released:none";
    { const a = go([E()], now - 600, {}, now - 190), b = go([E(REL)], a.err), c = go([E(REL)], b.err);
      t("…先叫「沒有一起平倉」,查到沒成交再叫一則結果;同一列不叫第三次", ty(a) === "order_unconfirmed" && ty(b) === W && ty(c) === "", [ty(a), ty(b), ty(c)].join(" | ")); }
    { const I = { exchange: "*", park_id: undefined, inflight_id: "BTCUSDT_market" }, two = [E({ ...REL, ...I, ts: iso(now - 100) }), E({ ...REL, ...I })], pk = [E(REL), E({ ...REL, part_filled: true })];
      t("…同一張單寫成兩列(還在飛時又按一次)只叫一則;不同的單各叫一則", ty(go(two, now - 99)) === W && ty(go(pk, now - 99)) === W && ty(go([E(REL), E({ ...REL, park_id: "p2", symbol: "ETHUSDT" })], now - 99)) === W + "," + W);
      const TW = { exchange: "capital", symbol: "TMF" }, both = [E({ ...TW, kind: "close_unconfirmed", reason: "no_report", stuck: undefined, close_all: undefined, still_open: true, still_open_at: (now - 5) * 1000 }), E({ ...REL, ...TW })];
      t("…台灣券商那張在平倉列與「沒有一起平倉」列都有的,也只叫一則", ty(go(both, now - 99, { last_flatten: undefined })) === W); }
    { const g = go([E(REL)], now - 199, { halt: { halted: false } });
      t("…查到時已經啟動過的不叫,之後又停也不補叫;停放時機器自己掛暫停的(manual)照叫結果", ty(g) === "" && ty(go([E(REL)], g.err)) === "" && ty(go([E({ ...REL, manual: true, stuck: undefined })], now - 199)) === W); } }
  // 永豐當天查帳戶查滿、等結果的平倉(close_quota_out):標題與內文跟 api 逐字同;沒查到結果、當天的才叫,同一筆一天一則
  { const apiNotify = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "notify.py"), at = CR.OPEN - 299 - 4;
    const Q = (o) => ({ ts: at, symbol: "TMF", exchange: "sinopac", kind: "close_quota_out", lots: 2, park_id: "p1", error: "x", ...o }), AC = [{ id: "sinopac", name: "主力" }, { id: "sinopac__a2", name: "Main 2" }];
    const run = fs.existsSync(apiNotify) && require("child_process").spawnSync(process.env.BLAVE_PYTHON || "python3", ["-I", "-c", `
import ast, json, sys
got = {}; again = {"again_en": "", "again_zh": ""}
tree = ast.parse(open(sys.argv[1], encoding="utf-8").read())
for d in ast.walk(tree):
    for k, v in zip(getattr(d, "keys", ()), getattr(d, "values", ())) if isinstance(d, ast.Dict) else ():
        if isinstance(k, ast.Constant) and k.value == "close_quota_out" and isinstance(v, ast.Tuple): got[len(v.elts)] = ast.literal_eval(v)
for c in ast.walk(tree):   # 沒停著時接的最後一句:again_x="" if off else "..."
    for k in c.keywords if isinstance(c, ast.Call) else ():
        if k.arg in again and isinstance(k.value, ast.IfExp) and getattr(k.value.test, "id", "") == "off": again[k.arg] = ast.literal_eval(k.value.orelse)
print(json.dumps({"body": got[2], "title": got[3], "again": again}))`, apiNotify], { encoding: "utf8" });
    let A = null; try { A = JSON.parse(run.stdout); } catch (e) { /* 下面記成紅 */ }
    if (!run) console.log("SKIP  查滿那則跟 api 逐字比(需要 monorepo 版面或 BLAVE_API_DIR)");
    else { const bad = [];
      for (const [i, lang] of [[0, "en"], [1, "zh"]]) for (const lots of [1, 2, 1200]) for (const [acct, ac, who, zhPad] of [[undefined, null, null, ""], ["sinopac", AC, "主力", ""], ["sinopac__a2", AC, "Main 2", " "]]) {
        const got = say(lang, [Q({ lots, ...(acct ? { account: acct } : {}) })], ac), N = lots.toLocaleString("en-US"), zh = lang === "zh", b = who ? who + (zh ? zhPad : "") : BR[lang].sinopac;
        const V = { broker_en: b, broker_zh: b, firm_en: "SinoPac", app_zh: "永豐 app ", symbol: "TMF", lots_zh: N, lots_en: lots === 1 ? "1 contract" : N + " contracts", those_en: lots === 1 ? "that contract" : "those " + N + " contracts", ...(A && A.again) }, f = (x) => x && x.replace(/^🚨 /, "").replace(/\{(\w+)\}/g, (_, k) => V[k]);
        const want = A && [f(A.title[zh ? 0 : 2]), f(A.body[i])], off = say(lang, [Q({ lots, ...(acct ? { account: acct } : {}) })], ac, { halt: { halted: true } }), last = A && (A.again["again_" + (zh ? "zh" : "en")] || STR[lang]["tm.evCloseQuotaOutAgain"]); if (!want || off.length !== 1 || off[0].title !== got[0].title || !want[1].endsWith(last) || off[0].body !== want[1].slice(0, -last.length).trimEnd() || got.length !== 1 || got[0].title.replace(/ · TMF$/, "") !== want[0] || got[0].body !== want[1]) bad.push([lang, lots, who, JSON.stringify(got), JSON.stringify(want)].join(" ")); }
      t("永豐查滿、平倉 0 點前不會再送:標題與內文跟 api 逐字同(兩語 × 1、2、1,200 口 × 沒取名、兩種帳戶名)", !bad.length, bad.slice(0, 2).join("\n") || String(run.stderr).slice(-300)); }
    { const C = STR, H = { halted: true }, of = (l, rep, o, ac) => (say(l, [Q(o)], ac, rep)[0] || {}).body || "", last = (l) => C[l]["tm.evCloseQuotaOutAgain"];
      const full = (l, lots) => of(l, {}, { lots }), cut = (l, lots, rep, o, ac) => { const f = full(l, lots), g = of(l, rep, { lots, ...o }, ac); return f.endsWith(last(l)) && !!g && g === f.slice(0, -last(l).length).trimEnd(); };
      t("…發送那一刻下單停著(整台、或只有那個帳戶):只拿掉「0 點後會再送」那句;讀不到、停的是別的帳戶照講", ["zh", "en"].every((l) => [1, 2].every((n) => cut(l, n, { halt: H })
        && ((ac) => !of(l, {}, { lots: n, account: "sinopac__a2" }, ac).includes(last(l)) && of(l, {}, { lots: n, account: "sinopac" }, ac).endsWith(last(l)))([{ id: "sinopac" }, { id: "sinopac__a2", halt: H }])
        && [undefined, null, {}, { halted: "yes" }].every((h) => of(l, { halt: h }, { lots: n }) === full(l, n))))); }
    const n = (rows, ac) => say("zh", rows, ac).length, D0 = 20813 * 86400 + 57600;   // 台北 0 點
    const cross = (ts, now, o) => p1FromState({ halt: { halted: false }, order_errors: [Q({ ts, ...o })] }, { halt: 0, err: 0 }, now).show;
    t("…同一筆一天一則(1 小時多後再記一次也不叫),別筆、別的帳戶各叫一則", n([Q(), Q({ ts: at + 1 })]) === 1 && n([Q(), Q({ park_id: "p2" })]) === 2 && n([Q({ account: "sinopac" }), Q({ account: "sinopac__a2" })], AC) === 2);
    { const a = cross(D0 - 60, D0 - 50)[0], b = cross(D0 + 40000, D0 + 40050)[0], c = cross(D0 + 40000 + 4000, D0 + 40000 + 4050)[0], seen = {}; p1CoolStamp(seen, b.cool, (D0 + 40050) * 1000);
      t("…隔天又查滿是新的一則;同一天過了 1 小時的還是同一則", a.type === "close_quota_out" && a.cool !== b.cool && b.cool === c.cool && p1Cooling(seen, c.cool, (D0 + 44050) * 1000) && !p1Cooling(seen, a.cool, (D0 + 40050) * 1000)); }
    t("…過了 0 點才看到的、已經查到結果的都不叫", cross(D0 - 60, D0 + 30).length === 0 && n([Q({ released: true })]) === 0);
    t("…欄位不齊、別家帶這個 kind 的照舊是下單失敗", [{ lots: 0 }, { lots: "2" }, { exchange: "president" }, { symbol: "*" }, { symbol: "" }].every((o) => { const g = cross(D0 + 40000, D0 + 40050, o); return g.length === 1 && g[0].type === "order_error"; })); }
  const G2 = CR.ROWS.filter((r) => r.name === "G2").map((r) => r.row), C2 = CR.ROWS.filter((r) => r.name === "C2").map((r) => r.row);
  t("一次按平倉幾家各寫一列:每一家都叫,同一家每個標的也各叫一則;同一個標的同一個原因 60 秒內只叫一次", say("zh", [...G2, ...C2]).length === 5 && say("zh", [G2[0], { ...G2[0], symbol: "TXF", symbols: "TXF" }]).length === 2 && say("zh", [G2[0], { ...G2[0] }]).length === 1);
  // 多帳戶(designer close-rows-review §3):標題的券商名換成帳戶名、內文不變,同一家兩個帳戶同一分鐘各叫一則;名字就是券商名、沒取名、單帳戶照舊寫券商名
  { const AC = [{ id: "sinopac", name: "主力" }, { id: "sinopac__a2", name: "Main 2" }, { id: "capital", name: "群益期貨" }, { id: "president", name: "" }], C = (a, o = {}) => ({ ...C2[0], exchange: a.replace(/__a\d+$/, ""), account: a, ...o });
    const T = (lang, rows, ac = AC) => say(lang, rows, ac).map((n) => n.title), star = (a) => ({ ts: C2[0].ts, symbol: "*", exchange: a.replace(/__a\d+$/, ""), account: a, error: "close-all: x" });
    const D2 = CR.ROWS.find((r) => r.id === "D2 sinopac").row, ID = CR.ROWS.find((r) => r.id === "身分 capital").row;
    const eq = (m, got, want) => t(m, JSON.stringify(got) === JSON.stringify(want), got);
    eq("多帳戶:同一家兩個帳戶、同一個原因、同一分鐘 → 兩則,標題各寫帳戶名", T("zh", [C("sinopac"), C("sinopac__a2")]), ["主力平倉還沒回報 · TMF", "Main 2 平倉還沒回報 · TMF"]);
    eq("…英文", T("en", [C("sinopac"), C("sinopac__a2")]), ["主力 close not reported yet · TMF", "Main 2 close not reported yet · TMF"]);
    eq("…名字就是券商名、沒取名:寫券商名", T("zh", [C("capital"), C("president")]), ["群益平倉還沒回報 · TMF", "統一平倉還沒回報 · TMF"]);
    eq("…單帳戶(沒有 trade_accounts)照舊", T("zh", [C("sinopac")], null), ["永豐平倉還沒回報 · TMF"]);
    eq("…同一個帳戶同一個標的 60 秒內同一個原因還是一則,換標的照叫", [T("zh", [C("sinopac"), C("sinopac")]).length, T("zh", [C("sinopac"), C("sinopac", { symbol: "TXF", symbols: "TXF" })])], [1, ["主力平倉還沒回報 · TMF", "主力平倉還沒回報 · TXF"]]);
    eq("…快照落後、整家沒平成也寫是哪個帳戶", T("zh", [{ ...D2, account: "sinopac" }, star("sinopac"), star("sinopac__a2")]), ["主力部位這次沒平倉 · TMF", "主力的平倉沒有完成", "Main 2 的平倉沒有完成"]);
    eq("…登不進群益", T("zh", [{ ...ID, account: "capital" }], [{ id: "capital", name: "長線" }]), ["長線部位未平倉 · TMF"]);
    eq("…內文不變", say("zh", [C("sinopac")], AC)[0].body, say("zh", [C("sinopac")])[0].body); }
  // 有錢存進 Hyperliquid 金庫(designer close-rows-review §9.2):這台電腦的帳戶不經平台,只有這裡會叫;平倉途中按了啟動下單的列(§9.3)、API 錢包到期(§9.1)不叫
  { const at = Math.floor((CR.OPEN * 1000 - 299000) / 1000) - 5, E = (id, type, payload) => ({ id, ts: at, type, payload }), D = (id, o) => E(id, "hl_vault_deposit", { venue: "hyperliquid", usdc: 500, count: 1, vault: "0x1", tx: "0x" + id, ...o });
    const go = (lang, events, rows, ac) => say(lang, rows || [], ac || null, { events }).map((n) => n.title + "|" + n.body), eq = (m, got, want) => t(m + " " + (JSON.stringify(got) === JSON.stringify(want) ? "" : JSON.stringify(got)), JSON.stringify(got) === JSON.stringify(want));
    eq("金庫存入 zh:標題、金額(整數不帶小數、有小數兩位)、怎麼做;兩筆同一分鐘各叫一則", go("zh", [D(1), D(2, { usdc: 1234.5 })]), ["有錢存進 Hyperliquid 金庫|500 USDC。不是你存的，就立刻到 Hyperliquid 撤銷 API 錢包。", "有錢存進 Hyperliquid 金庫|1,234.50 USDC。不是你存的，就立刻到 Hyperliquid 撤銷 API 錢包。"]);
    eq("…en", go("en", [D(1)]), ["Hyperliquid vault deposit|500 USDC. If this wasn’t you, revoke the API wallet on Hyperliquid now."]);
    eq("…讀不到金額:拿掉金額,不留空格也不留 {usdc}", [...go("zh", [D(1, { usdc: null })]), ...go("en", [D(1, { usdc: undefined })])], ["有錢存進 Hyperliquid 金庫|不是你存的，就立刻到 Hyperliquid 撤銷 API 錢包。", "Hyperliquid vault deposit|If this wasn’t you, revoke the API wallet on Hyperliquid now."]);
    eq("…多帳戶:標題接帳戶名,同一分鐘兩個帳戶各一則;沒取名的不接", go("zh", [D(1, { account: "hyperliquid" }), D(1, { account: "hyperliquid__a2" }), D(3, { account: "hyperliquid__a3" })].map((e, i) => ({ ...e, id: i + 1 })), [], [{ id: "hyperliquid", name: "主力" }, { id: "hyperliquid__a2", name: "波段" }, { id: "hyperliquid__a3", name: "" }]).map((x) => x.split("|")[0]),
      ["有錢存進 Hyperliquid 金庫 · 主力", "有錢存進 Hyperliquid 金庫 · 波段", "有錢存進 Hyperliquid 金庫"]);
    const RS = { ts: C2[0].ts, symbol: "*", exchange: "hyperliquid", reason: "resumed", error: "close-all: 沒有平倉：中途按了「啟動下單」。 / Not closed: trading was started midway." };
    eq("平倉途中按了啟動下單:整家的、單一標的都不叫;同一列沒帶原因照舊叫平倉沒有完成", [go("zh", [], [RS, { ...RS, symbol: "BTCUSDT" }]).length, go("zh", [], [{ ...RS, reason: undefined }]).map((x) => x.split("|")[0])], [0, ["平倉沒有完成"]]);
    // API 錢包快到期／已到期(runtime local_daemon.hl_expiry_events;canon notifications §3 broker_cert_expiring 那兩列):P1 那型才發系統通知,P2 只在事件列
    const JAN20 = Date.UTC(2027, 0, 20, 3), C = (id, o) => E(id, "broker_cert_expiring_live", { venue: "hyperliquid", not_after: JAN20, stage: "7d", ...o });
    eq("API 錢包快到期 zh／en:標題與日期同事件列那兩句", [...go("zh", [C(1)]), ...go("en", [C(1)])], ["API 錢包快到期|1 月 20 日到期，到設定按「續期」", "API wallet expires soon|Expires Jan 20, press Renew in Settings"]);
    eq("…日期照台灣時間:UTC 前一天 16:00 起算隔天", go("zh", [C(1, { not_after: Date.UTC(2027, 0, 19, 16) })]), ["API 錢包快到期|1 月 20 日到期，到設定按「續期」"]);
    eq("…已到期", [...go("zh", [C(1, { stage: "expired" })]), ...go("en", [C(1, { stage: "expired" })])], ["API 錢包已到期|新單與平倉都送不出去，到設定按「續期」", "API wallet expired|New orders and closes can’t go out, press Renew in Settings"]);
    eq("…讀不出日期:只有標題,不留 {date}", go("zh", [C(1, { not_after: "x" })]), ["API 錢包快到期|"]);
    eq("…多帳戶:標題接帳戶名,同一分鐘兩個帳戶各一則", go("zh", [C(1, { account: "hyperliquid" }), C(2, { account: "hyperliquid__a2" })], [], [{ id: "hyperliquid", name: "主力" }, { id: "hyperliquid__a2", name: "波段" }]).map((x) => x.split("|")[0]), ["API 錢包快到期 · 主力", "API 錢包快到期 · 波段"]);
    eq("…P2 那型(剩 31 天、或那個帳戶沒有策略配錢)不發系統通知", go("zh", [E(1, "broker_cert_expiring", { venue: "hyperliquid", not_after: JAN20, stage: "31d" })]), []); }
  // 盤中平倉送出去了、沒回報或沒成交:每按一次一列,同交易所＋標的＋原因＋帳戶 55 分鐘最多一則(Wei 12-23;同 api agent_events.close_sent、_p1_cooling)
  { const key = (r, o) => p1CoolKey(r.kind, { ...r, ...o }), seen = {}, at = 1e12, L = (r) => p1CloseSent(r.kind, r);
    t("盤中送出去的才進 55 分鐘那一窗:沒回報、沒成交;還在等、快照落後、開盤前那幾種不進", CR.ROWS.filter((r) => L(r.row)).map((r) => r.name).filter((x, i, a) => a.indexOf(x) === i).sort().join() === "C1,C2,G2" && CR.ROWS.filter((r) => !L(r.row) && r.kind !== "order_error").every((r) => p1CoolKey(r.row.kind, r.row) === null), CR.ROWS.filter((r) => L(r.row)).map((r) => r.id).join());
    const a = C2.find((x) => x.exchange === "sinopac"), k = key(a);
    t("…鍵:再按一次(換 ts、換幾點)同一把;標的順序不算;換標的、原因、交易所、帳戶各自一把;原本那個帳戶當沒帶", key(a, { ts: "2027-01-14T07:00:00", until: 1 }) === k && key(a, { account: a.exchange }) === k && key(a, { symbols: "TXF,TMF" }) === key(a, { symbols: "TMF, TXF" })
      && new Set([k, key(a, { symbols: "TXF" }), key(a, { account: a.exchange + "__a2" }), key(G2.find((x) => x.exchange === a.exchange)), key(C2.find((x) => x.exchange !== a.exchange))]).size === 5);
    p1CoolStamp(seen, k, at); t("…55 分鐘內不叫、滿了照叫", p1Cooling(seen, k, at + 3299e3) && !p1Cooling(seen, k, at + 3300e3));
    t("…真的跑 p1Sync:同一件事兩次按,只叫一則", say("zh", [a, { ...a, ts: a.ts.replace(/\d\d$/, "59") }]).length === 1); }
  // 只停了一個帳戶之後才對不上(trade_accounts[].halt.unexplained):同一則,標題帶帳戶名;兩個帳戶同一分鐘各一則,同一筆不重發
  { const at = new Date((NOW - 30) * 1000).toISOString(), H = (...p) => ({ halted: true, at, source: "web", unexplained: p.map((x) => ({ park_id: x, venue: "sinopac", symbol: "TMF", at: NOW - 30, reason: "機器那句" })) });
    const rep = (accts, h) => ({ halt: h || { halted: false }, trade_accounts: accts }), base = { halt: 1, err: 1, unx: [] };
    const two = rep([{ id: "sinopac", name: "主力", halt: H("a") }, { id: "sinopac__a2", name: "", halt: H("b") }, { id: "capital", halt: { halted: false, unexplained: H("c").unexplained } }]), s = p1FromState(two, base, NOW);
    t("只停一個帳戶之後才對不上:每個帳戶一則、帶帳戶;沒在停的不算;整台那層照舊不帶帳戶", JSON.stringify(s.show.map((e) => [e.type, e.payload.account, e.payload.symbol])) === JSON.stringify([["halt", "sinopac", "TMF"], ["halt", "sinopac__a2", "TMF"]]) && s.unx.join() === "a,b"
      && !("account" in p1FromState(rep([], H("z")), base, NOW).show.slice(-1)[0].payload), JSON.stringify(s));
    t("…發過的不重發;整台與帳戶兩層都掛同一筆只發一則", p1FromState(two, { ...base, unx: s.unx }, NOW).show.length === 0 && p1FromState(rep([{ id: "sinopac", halt: H("a") }], H("a")), base, NOW).show.filter((e) => e.payload.unexplained).length === 1);
    const shown = say("zh", null, two.trade_accounts, two);
    t("…標題:帳戶名,沒取名寫券商;內文是機器那句", JSON.stringify(shown) === JSON.stringify([{ title: "主力部位對不上 · TMF", body: "機器那句" }, { title: "永豐部位對不上 · TMF", body: "機器那句" }]), JSON.stringify(shown));
    t("…英文", say("en", null, two.trade_accounts, two).map((n) => n.title).join() === "主力 position mismatch · TMF,SinoPac position mismatch · TMF"); }
  // 帳戶對不上時的內文(同畫面、同 api):對不上那家先核對,同一個暫停裡的別家照一般句;只停一個帳戶就只換它的;判法跟畫面逐列相同
  { const M = (...v) => ({ halted: true, at: new Date((NOW - 30) * 1000).toISOString(), source: "web", unexplained: v.map((x, i) => ({ park_id: "p" + i, venue: x, symbol: "TMF", at: 1, reason: "x" })) });
    const row = (id) => CR.ROWS.find((r) => r.id === id).row, star = (x) => ({ ts: C2[0].ts, symbol: "*", exchange: x, error: "close-all: x" }), left = { ts: C2[0].ts, symbol: "TMF", exchange: "sinopac", kind: "order_unconfirmed", close_all: true, stuck: true };
    const rows = [row("C2 sinopac"), row("G2 sinopac"), row("D2 sinopac"), star("sinopac"), star("*"), left], body = (l, h, a) => rows.map((e) => say(l, [e], a || null, { halt: h }).slice(-1)[0].body);
    const eq = (m, got, want) => t(m, JSON.stringify(got) === JSON.stringify(want), JSON.stringify(got)), Z = STR.zh["tr.ov.evUnxUnconfirmed"], CKZ = "到券商 app 看過委託再平。", CALM = [CKZ, "部位還在。到券商 app 平掉。", "還沒讀到最新的部位。到永豐 app 看過委託再平。", "部位可能還在。到交易所或券商 app 看過委託再平。", "部位可能還在。到交易所或券商 app 看過委託再平。", STR.zh["tr.ov.evUnconfirmedCloseAllNote"]];
    eq("帳戶對不上:對不上那家的通知內文", body("zh", M("sinopac")), ["先到永豐核對。", "先到永豐核對。", "先到永豐核對。", "先到永豐核對。", "先核對帳戶。", Z]);
    eq("…同一個暫停裡的別家照一般句;認不出是哪家的(*)當對不上的那一家", body("zh", M("capital")), CALM.map((x, i) => (i === 4 ? "先核對帳戶。" : x)));
    eq("…英文", body("en", M("sinopac"))[0] + body("en", M("capital"))[3], "Check at SinoPac first.Positions may still be open. Check your orders in your exchange or broker app before closing there.");
    eq("…機器自己停住(park_mismatch)也算", body("zh", { ...M(), source: "reconciler", park_mismatch: { park_id: null, venue: "sinopac", symbol: "TMF" } })[0], "先到永豐核對。");
    eq("…沒有對不上:請他到 app 平,不叫人按「暫停並關閉部位」(停住時沒有那顆鈕)", body("zh", M()), CALM);
    const fb = CR.FUBON.find((r) => r.id === "C2 fubon").row, one = (h) => say("zh", [fb], null, { halt: h })[0].body;
    eq("…富邦:對不上的是它就先核對,是別家就照一般句", [one(M("fubon")), one(M("sinopac")), body("zh", M("fubon"))[0]], ["先到富邦核對。", CKZ, CKZ]);
    const ac = [{ id: "sinopac", name: "主力", halt: { halted: false } }, { id: "sinopac__a2", name: "二", halt: M("sinopac") }], C = (a) => say("zh", [{ ...C2[0], exchange: "sinopac", account: a }], ac)[0].body;
    t("…只停一個帳戶:只換它的", C("sinopac__a2") === "先到永豐核對。" && C("sinopac") === CKZ, C("sinopac__a2") + C("sinopac"));
    const cut = (s, a, b) => s.slice(s.indexOf(a), s.indexOf(b, s.indexOf(a))), scr = new Function(cut(tr, "function trHaltUnexplained(", "// 群益的 park_id") + cut(tr, "function trUnxRows(", "// 列型 → [") + "return trUnxMode;")(), mine = new Function(cut(src, "function p1Unx(", "function p1FromState(") + "return p1Unx;")();
    const FIX = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "close_rows_mismatch.json"), "utf8")).rows; let n = 0, off = 0;
    for (const f of FIX) for (const h of [f.report.halt, M("capital"), M("fubon"), M("weird"), { halted: false }]) for (const e of f.report.order_errors || []) for (const a of ["", "sinopac", "sinopac__a2"]) { const r = { ...f.report, halt: h, trade_accounts: ac }, x = a ? { ...e, account: a } : e; n++; if ((scr(r, x) === "here") !== mine(r, x)) off++; }
    t("…判法跟畫面逐列相同(" + n + " 格)", n > 200 && off === 0, off);
    // 頁面跟通知叫不叫他自己平是同一個條件:叫了通知,頁面也請他去平,不退回「還沒回報」
    { const at = { halted: true, at: NOW - 60 }, X = (v, k) => (k ? { ...at, park_mismatch: { park_id: "z", venue: v } } : { ...at, unexplained: [{ park_id: "z", venue: v }] }), bad = [];
      const page = new Function("TR_BROKER_KEY", "CX_VENUES", cut(tr, "function trHaltUnexplained(", "// 群益的 park_id") + cut(tr, "function trUnxRows(", "// 列型 → [") + /^function trAnyUnx\(.*$/m.exec(tr)[0] + cut(tr, "function trStillOpenAsk(", "// 台灣券商的平倉單查到沒成交") + "const trCloseNotFilled = () => true; return (r, e) => [trUnxApart(r, e, trUnxMode(r, e)), trUnxMode(r, e), trStillOpenAsk(r, e)];")({ capital: 1, president: 1, sinopac: 1, fubon: 1 }, { binance: 1, okx: 1 });
      const ask = new Function(cut(src, "const p1Sec = ", "\n};") + "\n};\n" + cut(src, "const P1_VENUES = ", "\n") + "\n" + cut(src, "function p1ToClose(", "// 這份回報說得準停著") + "return p1ToClose;")(); let c = 0, apart = 0;
      for (const e of ["capital", "capital__a2", "sinopac", "okx", "okx__a2", "weird", "*"].map((id) => ({ exchange: id.replace("__a2", ""), ...(id.endsWith("__a2") ? { account: id } : {}) }))) for (const v of ["capital", "sinopac", "binance", "okx__a2", "weird", undefined]) for (const k of [false, true]) for (const where of ["whole", "capital", "capital__a2", "sinopac", "binance", "okx__a2"]) { c++;
        const r = { halt: where === "whole" ? X(v, k) : at, trade_accounts: ["capital", "capital__a2", "sinopac", "binance", "okx", "okx__a2"].map((id) => ({ id, halt: id === where ? X(v, k) : { halted: false } })) }, [m, was, open] = page(r, e), asks = ask(r, e, NOW - 30), tw = ["capital", "sinopac"].includes(e.exchange); if (m !== was) apart++;
        if (((tw && (m !== "here") !== asks) || open !== asks) && !(k && v === undefined)) bad.push(JSON.stringify([e, v, k, where, m, open])); }   // park_mismatch 沒寫哪一家:頁面當沒有這一筆(trHaltPark)
      t("…頁面請他自己平的(平倉列、查到結果的列),就是通知會叫他自己平的(" + c + " 格)", c === 504 && apart > 20 && !bad.length, apart + " " + bad.slice(0, 5).join("\n")); } }
  const def = src.slice(src.indexOf("let tmLabels = {"), src.indexOf("\n};", src.indexOf("let tmLabels = {")));   // 英文退路跟 en 那一份逐字同
  const lab = [...tr.matchAll(/\b(ev_(?:manual_close_required_(?:lag|queued|no_fill)|close_unconfirmed|unx)\w*): t\("([^"]+)"\)/g)];
  t("…英文退路跟字串表逐字同(" + lab.length + " 句)", lab.length === 11 && lab.every((m) => def.includes(`${m[1]}: ${JSON.stringify(STR.en[m[2]])}`)));
  const two = [...tr.matchAll(/\b(ev_(?:order_unconfirmed_close|close_unconfirmed|close_quota_out)\w*): pn\(\[t\("([^"]+)"\), t\("([^"]+)"\)\]\)/g)];
  t("…兩句接起來的那幾種也是(" + two.length + " 句)", two.length === 11 && two.every((m) => def.includes(`${m[1]}: ${JSON.stringify(STR.en[m[2]] + " " + STR.en[m[3]])}`))); }
const STR_EN = (k) => new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\nmsgstr "(.*)"').exec(fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", "en.po"), "utf8"))[1];
// 整家沒平成那列(symbol *、close-all、沒有 kind):不說「交易所拒絕了這筆單」
{ const S = (o) => (p1FromState(R({ halted: false }, [{ ts: NOW - 5, symbol: "*", exchange: "capital", error: "close-all: get_positions failed: x", ...o }]), { halt: 0, err: 0 }, NOW).show[0] || { payload: {} }).payload.star === true;
  t("整家沒平成 → payload.star(近似的現貨那句、token 在前也認);有標的、帶 kind、不是 close-all 的不算",
    S({}) && S({ exchange: "*" }) && S({ error: "close-all spot: scope read failed: x" }) && S({ error: "[order_reject:market_closed] close-all: x" })
    && !S({ symbol: "TMF" }) && !S({ kind: "x" }) && !S({ error: "boom" }));
  t("…模擬帳戶照舊不叫", p1FromState(R({ halted: false }, [{ ts: NOW - 5, symbol: "*", exchange: "paper", error: "close-all: x" }]), { halt: 0, err: 0 }, NOW).show.length === 0);
  const tr = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"), n = src.slice(src.indexOf("    const star = "), src.indexOf("    p1Alive.add(n); const drop"));
  const shown = (e, p1CloseWaitsNote = () => null) => { let o = null; const L = { ev_order_error: "REJ", ev_order_error_n: "rej", ev_order_error_star: "CLOSE", ev_order_error_star_n: "close" };
    new Function("e", "Notification", "tmLabels", "TT", "p1Fill", "p1WithStrat", "p1StratLabel", "tradePaperOnly", "protectVariant", "P1_AMR_REASONS", "venueName", "hangAcct", "p1CloseAcct", "P1_SAY_KINDS", "r", "p1CloseWaitsNote", FB_PROD + "const stopHeld = false, p1Words = () => null, p1SpotSay = () => null; for (const _ of [0]) {" + n + "}")(e,
      Object.assign(function (x) { o = x; }, { isSupported: () => true }), L, { notifTitle: (_p, x) => x }, (x) => x, (_s, x) => x, null, () => false, () => "", [], (x) => x, "", () => "", P1_SAY_KINDS, {}, p1CloseWaitsNote); return o; };
  const a = shown({ type: "order_error", payload: { symbol: "*", star: true } }), b = shown({ type: "order_error", payload: { symbol: "TMF" } });
  { const pay = (o) => (p1FromState(R({ halted: false }, [{ ts: NOW - 5, symbol: "TMF", exchange: "fubon", error: "x", ...o }]), { halt: 0, err: 0 }, NOW).show[0] || { payload: {} }).payload, no = "[order_reject:reduce_only_rejected] x";
    const held = "fubon: " + /f"\{venue\}: (the bound key's exchange account is not confirmed as the one )"/.exec(fs.readFileSync(path.join(__dirname, "..", "lib", "guard.py"), "utf8"))[1];
    t("富邦:可平的量不夠、還認不出帳戶各有自己的內文(同事件列);別家、別的原因、帶 kind 的照舊;第二次起(wont_clear)照共用那句", pay({ error: no }).own === "notClosable" && pay({ error: no, leg: "reduce" }).word === undefined && pay({ error: no, leg: "reduce", wont_clear: "reduce" }).word === "wont" && pay({ error: "close-all: " + no, exchange: "fubon__a2" }).own === "notClosable" && pay({ error: held }).own === "acctUnsure" && pay({ error: "close-all: " + held }).own === "acctUnsure"
      && [{ error: no, exchange: "sinopac" }, { error: held.replace("fubon", "okx"), exchange: "okx" }, { error: "[order_reject:insufficient_margin] x" }, { error: no, kind: "order_unconfirmed" }].every((o) => pay(o).own === undefined));
    const L2 = { fb_TMF: "微台", fb_notClosable: "{sym}的停損送不出去", fb_acctUnsure: "先確認帳戶" }, body = (own) => { let o = null; new Function("e", "Notification", "tmLabels", "TT", "p1Fill", "p1WithStrat", "p1StratLabel", "tradePaperOnly", "protectVariant", "P1_AMR_REASONS", "venueName", "hangAcct", "p1CloseAcct", "P1_SAY_KINDS", "r", "p1CloseWaitsNote", FB_PROD + "const uiLang = \"zh\", stopHeld = false, p1Words = () => null, p1SpotSay = () => null; for (const _ of [0]) {" + n + "}")(
      { type: "order_error", payload: { symbol: "TMF", exchange: "fubon", own } }, Object.assign(function (x) { o = x; }, { isSupported: () => true }), { ev_order_error: "REJ", ev_order_error_n: "rej", ...L2 }, { notifTitle: (_p, x) => x }, (x) => x, (_s, x) => x, null, () => false, () => "", [], (x) => x, "", () => "", P1_SAY_KINDS, {}, () => null); return o.body; };
    t("…內文寫商品名;沒有記號的照一般那句", body("notClosable") === "微台的停損送不出去" && body("acctUnsure") === "先確認帳戶" && body() === "rej", [body("notClosable"), body("acctUnsure"), body()].join());
    t("…畫面交字、英文退路與字串表同一句", tr.includes('fb_notClosable: t("fb.err.notClosable", { sym: "{sym}" })') && tr.includes('fb_acctUnsure: trAcctAskSay("fubon")') && src.includes("fb_notClosable: " + JSON.stringify(STR_EN("fb.err.notClosable"))) && src.includes("fb_acctUnsure: " + JSON.stringify(STR_EN("tr.acct.reason").replace("{v}", STR_EN("fb.venue"))))); }
  t("系統通知:自己的標題與內文、標題不帶 *;一般拒單照舊", a.title === "CLOSE" && a.body === "close" && b.title === "REJ · TMF" && b.body === "rej");
  // 重開後停住:接了 Hyperliquid(混了別家、加開的帳戶都算)不講「交易所上的停損單照常有效」;模擬＋加開的 Hyperliquid 也是這句,不是模擬那句
  { const RD = { credentials: true, pair: true, order: true, account: true }, cutFn = (nm) => { const i = src.indexOf("function " + nm + "("); return src.slice(i, src.indexOf("\n}\n", i) + 2); };
    const L = { ev_machine_restart_stopped: "T", ev_machine_restart_stopped_n: "all", ev_machine_restart_stopped_paper_n: "paper", ev_machine_restart_stopped_hl_n: "hl" };
    const F = new Function("TT", "_tradeHost", /^const venueReady = [^\n]*\n/m.exec(src)[0] + cutFn("tradePaperOnly") + "\n" + cutFn("tradeHasHl") + "\nreturn { tradePaperOnly, tradeHasHl };");
    const body = (venues, ta) => { const f = F(TT, { status: () => ({ report: { venues: Object.fromEntries(venues.map((v) => [v, RD])), trade_accounts: ta } }) }); let o = null;
      new Function("e", "Notification", "tmLabels", "TT", "p1Fill", "p1WithStrat", "p1StratLabel", "tradePaperOnly", "tradeHasHl", "protectVariant", "P1_AMR_REASONS", "hangAcct", "p1CloseAcct", "P1_SAY_KINDS", "r", "p1CloseWaitsNote", FB_PROD + "const stopHeld = false, p1Words = () => null, p1SpotSay = () => null; for (const _ of [0]) {" + n + "}")({ type: "machine_restart_stopped", payload: {} },
        Object.assign(function (x) { o = x; }, { isSupported: () => true }), L, { notifTitle: (_p, x) => x }, (x) => x, (_s, x) => x, null, f.tradePaperOnly, f.tradeHasHl, () => "", [], "", () => "", P1_SAY_KINDS, {}, () => null); return o.body; };
    const H2 = [{ id: "hyperliquid__a2", bound: true }], got = [body(["hyperliquid"]), body(["okx", "hyperliquid"]), body(["okx"], H2), body(["paper"], H2), body(["paper"]), body(["okx"]), body(["okx"], [{ id: "hyperliquid__a2", bound: false }])];
    t("重開後停住的內文:有 Hyperliquid 用它那句,只有模擬、只有別家照舊 " + JSON.stringify(got), JSON.stringify(got) === JSON.stringify(["hl", "hl", "hl", "hl", "paper", "all", "all"])); }
  t("…畫面交字、英文退路都有", ["ev_order_error_star:", "ev_order_error_star_n:", "ev_order_error_star_acct:"].every((k) => tr.includes(k) && src.includes(k))); }
// — HALT 已在(用戶按的)時停放單帳戶讀 3 次對不上:HALT 檔的 unexplained 出現新 park_id → 一則 halt,每個 park_id 一次 —
{ const U = (id, ago = 20, extra = {}) => ({ park_id: id, venue: "capital", symbol: "TMF", at: NOW - ago, reason: "群益 TMF 賣 2 口沒回報成交，帳戶讀了 3 次都對不上。", ...extra });
  const userHalt = (unx) => R({ halted: true, at: NOW - 600, source: "web", reason: "用戶按了全部平倉", ...(unx ? { unexplained: unx } : {}) });
  const base = { halt: NOW - 600, err: 0, unx: [] };
  let x = p1FromState(userHalt([U("capital:TMF@1")]), base, NOW);
  t("unexplained:用戶的 HALT 底下出現新的 park_id → 一則 halt,帶原因句與標的,記住這個 id",
    x.show.length === 1 && x.show[0].type === "halt" && x.show[0].payload.unexplained === true && x.show[0].payload.symbol === "TMF"
    && /對不上/.test(x.show[0].payload.reason) && x.unx.join() === "capital:TMF@1" && x.halt === NOW - 600);
  const again = p1FromState(userHalt([U("capital:TMF@1")]), { ...base, unx: x.unx }, NOW);
  t("unexplained:同一個 park_id 下一輪不重發", again.show.length === 0 && again.unx.join() === "capital:TMF@1");
  x = p1FromState(userHalt([U("capital:TMF@1"), U("president:TMFK6@2", 10)]), { ...base, unx: ["capital:TMF@1"] }, NOW);
  t("unexplained:只發新的那個 park_id", x.show.length === 1 && /president/.test(x.unx.join()) && x.unx.length === 2);
  const plain = p1FromState(userHalt(null), base, NOW), plainOld = p1FromState(userHalt(null), { halt: NOW - 600, err: 0 }, NOW);
  t("unexplained:沒有這個欄位 → 行為照舊(用戶的 HALT 不發、水位線不動;舊的 p1-notified 沒有 unx 也一樣)",
    plain.show.length === 0 && plain.halt === NOW - 600 && plain.unx.length === 0 && plainOld.show.length === 0);
  const auto = p1FromState(R({ halted: true, at: NOW - 5, source: "reconciler", reason: "3 strikes" }), { halt: 0, err: 0, unx: [] }, NOW);
  t("unexplained:自動 HALT 照舊一則,unx 不影響", auto.show.length === 1 && !auto.show[0].payload.unexplained);
  const first = p1FromState(userHalt([U("capital:TMF@1")]), { halt: null, err: null, unx: null }, NOW);
  t("unexplained:第一次跑(沒有 unx 紀錄)只記不發", first.show.length === 0 && first.unx.join() === "capital:TMF@1");
  t("unexplained:升級前的 p1-notified(有 halt 水位線、沒有 unx)照樣發新的",
    p1FromState(userHalt([U("capital:TMF@9")]), { halt: NOW - 600, err: 0 }, NOW).show.length === 1);
  t("unexplained:超過 15 分鐘的只記不發", p1FromState(userHalt([U("old", 2000)]), base, NOW).show.length === 0);
  t("unexplained:沒有 HALT(halted false)時不看", p1FromState(R({ halted: false, unexplained: [U("z")] }), base, NOW).show.length === 0);
  t("unexplained:壞資料不炸、不記", (() => { const y = p1FromState(userHalt([null, "x", { park_id: "" }, { park_id: 3 }]), base, NOW); return y.show.length === 0 && y.unx.length === 0; })());
  t("unexplained:記住的 id 有上限", p1FromState(userHalt([U("n")]), { ...base, unx: Array.from({ length: P1_UNX_KEEP + 5 }, (_, i) => "p" + i) }, NOW).unx.length === P1_UNX_KEEP);
  t("unexplained:p1-notified.json 存讀 unx", /unx: p1Ids\(j\.unx\)/.test(src) && /unx: stt\.unx/.test(src) && p1Ids(["a", 3, ""]).join() === "a" && p1Ids(undefined) === null);
  t("unexplained:通知標題是帳戶對不上(ev_halt_unexplained),內文是機器的原因句;不借主機重開那句;節流跟自動 HALT 分開",
    /const head = \(unexplained && tmLabels\.ev_halt_unexplained\) \|\|/.test(src) && /const note = unexplained \? e\.payload\.reason/.test(src)
    && !/ev_machine_restart_stopped_n \? " "/.test(src) && p1Throttle({ type: "halt", payload: { unexplained: true, symbol: "TMF" } }) !== p1Throttle({ type: "halt", payload: { unconfirmed: true, symbol: "TMF" } })
    && /ev_halt_unexplained: t\("tr\.ov\.evHaltUnexplained"\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"))); }
// — 收盤後按的全部平倉延到開盤／開盤前按啟動下單取消延後:用戶自己按的,不發 P1(水位線照推);要用戶再按一次的那兩種照舊拒單
s0 = p1FromState(R({ halted: true, at: NOW - 900, source: "web" }, [
  { ts: NOW - 40, symbol: "2330@spot", exchange: "paper", error: "close-all: 台股休市中,開盤後第一輪平倉", kind: "market_closed_deferred" },
  { ts: NOW - 39, symbol: "TMF", exchange: "president", error: "close-all: 台指期休市中,開盤後第一輪平倉", kind: "market_closed_deferred" },
  { ts: NOW - 38, symbol: "2330@spot,2317@spot", exchange: "paper", error: "close-all: 開盤前已按啟動下單,延後的台股平倉取消,改照策略目標下單" },
  { ts: NOW - 37, symbol: "TMF", exchange: "capital", error: "close-all: 機器重開後按了啟動下單(重開後要按它才會恢復下單),延後的台指期平倉一併取消,改照策略目標下單" },
  { ts: NOW - 36, symbol: "TMF", exchange: "capital", error: "close-all: 台指期休市中,而且機器重開後停止下單,無法排到開盤自動平倉——請在開盤後(08:45–13:45、15:00–05:00)再按一次全部平倉" },
  { ts: NOW - 35, symbol: "TMF", exchange: "capital", error: "close-all: 台指期現在不收單,開盤後再按一次全部平倉" }]), { halt: NOW - 900, err: 0 }, NOW);
t("狀態:全部平倉延到開盤與取消延後不發,水位線照推;要再按一次的兩種照舊拒單",
  s0.show.map((e) => e.type).join() === "order_error,order_error" && s0.show[0].ts === NOW - 36 && s0.err === NOW - 35);
{ // 取消延後那列沒帶 kind,三份認同一句:main.js、trade.js、api agent_overview._DEFER_CANCEL_RE
  const trSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const reOf = (s, re) => { const m = re.exec(s); return m ? m[1].replace(/\\u([0-9a-f]{4})/g, (_, h) => String.fromCharCode(parseInt(h, 16))) : null; };   // trade.js 寫成 \u 跳脫
  const mainRe = reOf(src, /^const P1_DEFER_CANCEL_RE = \/(.+)\/;$/m), trRe = reOf(trSrc, /^const TR_DEFER_CANCEL_RE = \/(.+)\/;$/m);
  t("取消延後那句:main.js 與 trade.js 同一條 regex", !!mainRe && mainRe === trRe);
  // 機器自己寫的那幾句(lib/portfolio 的 _*_TW_CANCEL* 常數)每一句都要認得:改了字沒跟著改,取消那列就會變回下單失敗 P1
  const pf = fs.readFileSync(path.join(__dirname, "..", "lib", "portfolio.py"), "utf8");
  const sents = [...pf.matchAll(/^_[A-Z_]*TW_CANCEL[A-Z_]* = \(?((?:\s*'[^']*')+)\)?$/gm)].map((m) => [...m[1].matchAll(/'([^']*)'/g)].map((x) => x[1]).join(""));
  t("lib/portfolio 取消延後的每一句(" + sents.length + " 句)都被認成取消延後、不發 P1",
    sents.length >= 2 && sents.every((x) => P1_DEFER_CANCEL_RE.test(x) && p1CloseDeferred({ error: x }) && new RegExp(trRe).test(x)), sents.join(" | "));
  const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "agent_overview.py");
  if (!fs.existsSync(apiPy)) console.log("SKIP  api 端取消延後 regex 比對(需要 monorepo 版面或 BLAVE_API_DIR)");
  else t("…api agent_overview._DEFER_CANCEL_RE 也是同一條(api 還沒上就紅,出貨順序 api 先)",
    reOf(fs.readFileSync(apiPy, "utf8"), /^_DEFER_CANCEL_RE = re\.compile\(r"(.+)"\)$/m) === mainRe);
  // 整家沒平成那列的判準也是三份同一條
  const starRe = reOf(src, /^const P1_CLOSE_STAR_RE = \/(.+)\/;$/m);
  t("整家沒平成的判準:main.js 與 trade.js 同一條", !!starRe && reOf(trSrc, /^const TR_CLOSE_STAR_RE = \/(.+)\/;/m) === starRe, starRe);
  if (!fs.existsSync(apiPy)) console.log("SKIP  整家沒平成的判準:找不到 api agent_overview.py(設 BLAVE_API_DIR)");
  else t("…api agent_overview._CLOSE_ALL_RE 也是同一條(出貨順序 api 先)", reOf(fs.readFileSync(apiPy, "utf8"), /^_CLOSE_ALL_RE = re\.compile\(r"(.+)"\)$/m) === starRe); }
// — 模擬帳戶拒單是 P2(api level_for),本機不叫;真帳戶拒單同交易所＋標的＋原因(去數字)55 分鐘只叫一次(api p1_cooldown_s／p1_cool_on)—
{ const E = (extra) => Object.assign({ ts: NOW - 5, symbol: "2330@spot", exchange: "binance", error: "[order_reject:insufficient_margin] need 100.5 have 3" }, extra);
  const st = (rows) => p1FromState(R({ halted: false }, rows), { halt: 0, err: 0 }, NOW);
  let x = st([E({ exchange: "paper", ts: NOW - 9 }), E({ exchange: "paper", symbol: "BTCUSDT@spot", error: "insufficient BTC to sell (1 < 2)", ts: NOW - 8 })]);
  t("模擬帳戶拒單(現金不夠、賣超過持有)都不叫,水位線照推", x.show.length === 0 && x.err === NOW - 8);
  x = st([E({ exchange: "paper", kind: "order_unconfirmed", ts: NOW - 7 }), E({ exchange: "paper", kind: "manual_close_required", reason: "x", ts: NOW - 6 }), E({})]);
  t("模擬帳戶帶 kind 的列照舊各自的型別(order_unconfirmed 照叫;manual_close 認不得退回拒單 → 模擬不叫);真帳戶拒單照叫",
    x.show.map((e) => e.type + "/" + e.payload.symbol).join() === "order_unconfirmed/2330@spot,order_error/2330@spot");
  { const K = ["position_left_open", "order_records_unread", "hand_close_broken", "close_book_unclear", "close_seen_filled", "book_unplaced", "settings_unread_all"], of = (exchange) => st(K.map((kind) => E({ kind, exchange, error: "x" })));
    const p = of("paper"), real = of("okx");
    t("模擬帳戶的帳本與紀錄那幾型都不叫,水位線照推;真帳戶照叫", !p.show.length && p.err === NOW - 5 && real.show.map((e) => e.type).join() === K.join()); }
  t("沒有 exchange 的舊列照叫(分不出模擬或真帳戶)", st([E({ exchange: undefined })]).show.length === 1);
  const k0 = st([E({})]).show[0].cool;
  // 機器端連 3 次才發(lib/portfolio._RejectBackoff):沒到通知點與擠出重寫的列帶 silent,本機不叫、水位線照推;
  // 第 3 次那列帶 since,不再套 3300 秒冷卻(第一列已經不叫了,冷卻只會吃掉第 3 次);24 小時提醒那列是 P2
  x = st([E({ silent: true, ts: NOW - 9 }), E({ silent: true, symbol: "2317@spot", ts: NOW - 8 })]);
  t("silent 的拒單列不叫,水位線照推", x.show.length === 0 && x.err === NOW - 8);
  x = st([E({ silent: true, ts: NOW - 9 }), E({ since: "2026-11-20T01:00:00", count: 3, ts: NOW - 4 })]);
  t("第 3 次那列(帶 since)照叫、沒有冷卻 key", x.show.length === 1 && x.show[0].type === "order_error" && x.show[0].cool === null);
  t("24 小時提醒那列(reminder、since)是 P2:不叫,水位線照推",
    (() => { const y = st([E({ since: "2026-11-19T01:00:00", count: 9, reminder: true, ts: NOW - 4 })]); return y.show.length === 0 && y.err === NOW - 4; })());
  t("沒有 since 的舊機器列照舊有冷卻 key", st([E({ count: 2 })]).show[0].cool === k0);
  t("停放的那列帶 silent 不叫、水位線照推;沒帶的照叫", (() => { const y = st([E({ silent: true, kind: "order_unconfirmed", park_id: "P1", ts: NOW - 4 })]); return y.show.length === 0 && y.err === NOW - 4; })()
    && st([E({ kind: "order_unconfirmed", park_id: "P1" })]).show.map((e) => e.type).join() === "order_unconfirmed");
  t("冷卻 key 只在 order_error 上,其他型別不帶", !!k0 && st([E({ kind: "order_unconfirmed" })]).show[0].cool === null);
  t("冷卻 key:只差數字算同一個原因", st([E({ error: "[order_reject:insufficient_margin] need 7,000.25 have 12" })]).show[0].cool === k0);
  t("冷卻 key:換標的、換交易所、換原因、換帳戶各算各的",
    [E({ symbol: "2317@spot" }), E({ exchange: "okx" }), E({ error: "[order_reject:below_min_size] need 100.5" }), E({ account: "a2" })].every((r) => st([r]).show[0].cool !== k0));
  t("冷卻 key:同交易所、同原因,兩個帳戶(binance__a1／binance__a2)各算各的(帳戶段不去數字)",
    st([E({ account: "binance__a1" })]).show[0].cool !== st([E({ account: "binance__a2" })]).show[0].cool);
  t("冷卻 key:同一個帳戶 id 換交易所各算各的(帳戶段不取代交易所段)",
    st([E({ account: "binance__a2" })]).show[0].cool !== st([E({ account: "binance__a2", exchange: "okx" })]).show[0].cool);
  t("冷卻 key:同一個帳戶的同一個原因算同一個", st([E({ account: "a2", error: "[order_reject:insufficient_margin] need 9 have 1" })]).show[0].cool === st([E({ account: "a2" })]).show[0].cool);
  const seen = {}, T0 = NOW * 1000;
  t("冷卻:沒叫過不擋", !p1Cooling(seen, k0, T0));
  p1CoolStamp(seen, k0, T0);
  t("冷卻:叫過後 3300 秒內擋、到點放行;null key 永遠不擋",
    p1Cooling(seen, k0, T0 + 3299 * 1000) && !p1Cooling(seen, k0, T0 + 3300 * 1000) && !p1Cooling(seen, null, T0));
  p1CoolStamp(seen, "other", T0 + 3300 * 1000);
  t("冷卻:蓋新章時清掉過期的 key", !Object.prototype.hasOwnProperty.call(seen, k0) && Object.keys(seen).join() === "other");
  t("接線:p1Sync 冷卻中的整則跳過(不加 Dock 數字),過了 60 秒節流才蓋章",
    /for \(const e of show\) try \{\n    if \(p1Cooling\(p1ErrCool, e\.cool, Date\.now\(\)\)\) continue;\n    if \(!tries\.has\(e\) && !p2Notify\(e\)\) p1Badge\+\+;/.test(src)
    && /p1LastShown\[throttle\] = Date\.now\(\);\n    p1CoolStamp\(p1ErrCool, e\.cool, Date\.now\(\)\);/.test(src));
  const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "agent_events.py");
  if (!fs.existsSync(apiPy)) console.log("SKIP  api 端拒單冷卻與模擬帳戶降級比對(需要 monorepo 版面或 BLAVE_API_DIR)");
  else { const py = fs.readFileSync(apiPy, "utf8"), spec = (/^    "order_error": \{([\s\S]*?)\n    \S/m.exec(py) || [])[1] || "";
    t("…api 拒單冷卻同秒數、同四個欄位(多帳戶 api cbe9d791 加 account)、同去數字規則;模擬帳戶拒單降 P2(api 還沒上就紅,出貨順序 api 先)",
      new RegExp('"p1_cooldown_s": ' + P1_ERR_COOL_S + "\\b").test(spec) && /"p1_cool_on": \("exchange", "symbol", "error", "account"\)/.test(spec)
      // 去數字規則:api 489aa48d 把它搬進 _error_reason(error)(冷卻鍵與舊機退避共用),冷卻鍵的 error 欄要經過它;舊寫法(就地 re.sub 在 v 上)也認
      && (py.includes('re.sub(r"\\d[\\d.,]*", "#", v)')
        || (/def _error_reason\(error\):\n    return hashlib\.sha256\(re\.sub\(r"\\d\[\\d\.,\]\*", "#", str\(error\)\)/.test(py) && (/if f == "error":\n\s+v = _error_reason\(v\)/.test(py) || /parts = \[_error_reason\(v\) if f == "error" else v for f, v in zip\(fields, _cause_parts\(fields, data\)\)\]/.test(py))))
      // 先不送的單(route_held)看現在用的那一家,其他看 exchange:搬進 notify.order_on_paper
      && (/if event_type == "order_error" and \(data or \{\}\)\.get\("exchange"\) == "paper":\n\s+return P2/.test(py)
        || (/if event_type == "order_error" and notify\.order_on_paper\(data\):\n\s+return P2/.test(py) && /def order_on_paper\(data\):[\s\S]*?if not route_held\("order_error", d\):\n\s+return d\.get\("exchange"\) == "paper"/.test(fs.readFileSync(apiPy.replace("agent_events.py", "notify.py"), "utf8"))))); } }
{ // 多帳戶只剩原本那個帳戶在下單(spec desktop-multi-account §4.3):本機狀態檔的事件照發 P1、亮紅點
  o = p1Pick([ev(950, "accounts_runtime_missing", { reason: "venue", accounts: ["capital__a2"] })], 949, NOW);
  t("accounts_runtime_missing:事件進來就發、算 P1(亮紅點)", types(o) === "accounts_runtime_missing:950" && o.mark === 950 && !p2Notify({ type: "accounts_runtime_missing", payload: {} })); }
{ // 0.1.58:反覆卡住已暫停(P1)發本機通知;睡醒(P2)也發但不亮紅點(Wei 11-17);卡住已重啟(P2)不發
  o = p1Pick([ev(900, "reconciler_hang_halted", {}), ev(901, "machine_woke", { minutes: 120, held: true }), ev(902, "reconciler_hang_restarted", {}), ev(903, "tw_feed_fallback", { venue: "sinopac" }), ev(904, "bar_stale", { strategy: "a" }), ev(905, "target_stale", { strategy: "a" })], 899, NOW);
  t("0.1.58 反覆卡住、睡醒發;自動處理好的(卡住已重啟、台指期行情改用 Blave)與 K 棒沒到、目標太久沒更新不發,只留頁面(Wei 12-27)", types(o) === "reconciler_hang_halted:900,machine_woke:901" && o.mark === 905);
  t("0.1.58 hang_watch 的 HALT 不在自動名單(P1 由 reconciler_hang_halted 承載)", HALT_AUTO_SOURCES.indexOf("hang_watch") < 0
    && p1FromState(R({ halted: true, at: NOW - 5, source: "hang_watch" }), { halt: 0, err: 0 }, NOW).show.length === 0);
  var tmLabels = { dur_min: "{m} 分鐘", dur_hour: "{h} 小時", dur_hour_min: "{h} 小時 {m} 分" };
  t("0.1.58 內文 {keys} 換成標的、{d} 換成睡多久", p1Fill("送單時卡住，{keys} 可能已成交。", { keys: "BTCUSDT#market(market), ETHUSDT@spot#market(market)" })
    === "送單時卡住，BTCUSDT, ETHUSDT 可能已成交。" && p1Fill("睡了 {d}", { minutes: 125 }) === "睡了 2 小時 5 分"
    && p1Fill("睡了 {d}", { minutes: 120 }) === "睡了 2 小時" && p1Fill("睡了 {d}", { minutes: 45 }) === "睡了 45 分鐘");
  t("0.1.58 卡住送單那則走 _hang 字、睡醒有等重算走 _held 字;睡醒不加紅點、紅點只看 P1",
    /const variant = hang \? "_hang" : held \? "_held" :/.test(src) && /if \(!tries\.has\(e\) && !p2Notify\(e\)\) p1Badge\+\+;/.test(src)
    && /if \(show\.some\(\(e\) => !p2Notify\(e\)\) && app\.dock\)/.test(src)
    && p2Notify({ type: "machine_woke", payload: {} }) && !p2Notify({ type: "reconciler_hang_halted", payload: {} })
    && /ev_execution_interrupted_hang: "Trading auto-paused"/.test(src) && /ev_machine_woke_held_n: /.test(src)); }
{ // 用戶自己的平倉單被 KuCoin 整張撤掉(close_order_cut gone,P2):叫、不亮紅點;改小的只進事件列
  const cut = (id, o) => ev(id, "close_order_cut", Object.assign({ venue: "kucoin", symbol: "BTCUSDT" }, o));
  o = p1Pick([cut(941, { gone: true, order: "1" }), cut(942, {}), cut(943, { gone: false })], 940, NOW);
  t("close_order_cut:整張撤掉才發本機通知,不亮紅點", types(o) === "close_order_cut:941" && p2Notify(cut(941, { gone: true })), types(o));
  t("…每個標的、每個帳戶各一則", new Set([cut(1, { gone: true }), cut(2, { gone: true, symbol: "ETHUSDT" }), cut(3, { gone: true, account: "kucoin__a2" })].map(p1Throttle)).size === 3);
  t("…標題與內文就是事件列那兩句;標題自己有 KuCoin,帳戶有取名才接", /const titled = [^;]*e\.type === "close_order_cut"/.test(src)
    && /ev_close_order_cut: t\("tr\.ov\.evCloseCut"\), ev_close_order_cut_n: t\("tr\.ov\.evCloseCutNote"\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"))); }
{ // 停損停利沒跟上部位數量(protect_not_resized,P2;Wei 11-29 定事件列＋本機推播):發通知、不亮紅點;內文照 reason／change 選、代入標的、多空、交易所
  o = p1Pick([ev(950, "protect_not_resized", { venue: "stockcoin", symbol: "BTCUSDT", side: "long", reason: "failed", change: "up" })], 949, NOW);
  t("protect_not_resized 發本機通知(P2_NOTIFY_TYPES)", types(o) === "protect_not_resized:950" && P2_NOTIFY_TYPES.indexOf("protect_not_resized") >= 0);
  o = p1Pick([ev(960, "protect_not_resized", { venue: "stockcoin", symbol: "BTCUSDT", side: "long", reason: "restored" })], 959, NOW);
  t("restored 推本機通知;missing／rejected／rejected_gave_up／locked_full／took_yours／stop_stuck／stop_short／stops_alike／no_stop_by_user／closed_by_blave 照 P1 亮紅點(同 api level_for),其他 reason 不亮",
    types(o) === "protect_not_resized:960"
    && JSON.stringify(PROTECT_P1) === JSON.stringify(["missing", "rejected", "rejected_gave_up", "locked_full", "took_yours", "stop_stuck", "stop_short", "stops_alike", "no_stop_by_user", "closed_by_blave"])
    && PROTECT_P1.every((r) => !p2Notify({ type: "protect_not_resized", payload: { reason: r } }))
    && ["restored", "failed", "partial", "locked", "resize_unseen", "left_to_user", "price_put_back", "larger_by_user"].every((r) => p2Notify({ type: "protect_not_resized", payload: { reason: r } })));
  t("left_to_user 只有 Blave 已出場(closed,讀不讀得到數量都算)照 P1 亮紅點;變大、變小、改回原數量不亮",
    [undefined, true].every((unsure) => !p2Notify({ type: "protect_not_resized", payload: { reason: "left_to_user", change: "closed", unsure } })
      && ["up", "down", "down_all", undefined].every((change) => p2Notify({ type: "protect_not_resized", payload: { reason: "left_to_user", change, unsure } })))
    && p2Notify({ type: "protect_not_resized", payload: { reason: "left_to_user", change: "up", unsure: true, stop_qty: "1 BTC", qty: "1 BTC" } })
    && p2Notify({ type: "protect_not_resized", payload: { reason: "failed", change: "closed" } }));
  { const V = { price: "50,000", stop_qty: "0.008 BTC", qty: "0.003 BTC", stop_kind: "sl", venue: "coinw" }, M = { maybe_yours: true }, F = { reason: "failed" }, L = { reason: "left_to_user" }, same = { ...L, change: "up", unsure: true, qty: "0.008 BTC" };
    const want = [[{ ...F, gave_up: true }, "_not_placed", 1], [{ ...M, gave_up: true }, "_not_placed", 1], [{ ...L, ...M, change: "closed" }, "_maybe_closed", 1], [{ ...L, ...M, change: "closed", count: 2 }, "_maybe_closed_many", 1],
      [{ ...L, ...M, change: "down" }, "_maybe_down", 1], [{ ...L, ...M, change: "down", count: 2 }, "_maybe_down_many", 1], [{ ...L, ...M, change: "down", count: 3 }, "_maybe_down_more", 1], [{ ...L, ...M, change: "down", unsure: true }, "_maybe_down_was", 1], [{ ...L, ...M, change: "down", unsure: true, count: 2 }, "_not_done", 1], [{ ...L, ...M, change: "closed", count: 3 }, "_maybe_closed_many", 1], [{ ...L, ...M, change: "up" }, "_maybe_up", 1], [{ reason: "stop_short", change: "stuck", ...M, count: 2 }, "_maybe_up_many", 1], [{ ...F, ...M, why: "tp_short", stop_kind: "tp", count: 4 }, "_maybe_up_more", 2], [{ ...F, ...M, why: "tp_short" }, "_not_done", 2],
      [{ ...L, ...M, change: "up", qty: "" }, "_not_done", 1], [{ ...L, ...M, change: "closed", unsure: true }, "_not_done", 1], [{ ...L, ...M, change: "down_all" }, "_not_done", 1], [{ ...same, ...M }, "_not_done", 2], [same, "_left_to_user_same", 2],
      [{ ...F, ...M, unsure: true }, "_unread_maybe", 2], [{ ...F, ...M, unsure: true, price: "" }, "_unread_maybe_any", 2], [{ ...F, unsure: true }, "_failed_unsure", 2], [{ reason: "stop_short", change: "fired", ...M }, "_not_done", 1], [{ reason: "stop_stuck", change: "moved", ...M }, "_not_done", 1], [{ reason: "took_yours", ...M }, "_took_yours", 1],
      [{ ...F, why: "price" }, "_old_price", 2], [{ reason: "stop_stuck", change: "price" }, "_old_price", 2], [{ reason: "stop_stuck", change: "price", price: "" }, "_stop_stuck_bare_any", 1], [{ ...F, why: "unread" }, "_over_unread", 2], [{ ...F, why: "unread", qty: "" }, "_not_done", 2],
      [{ reason: "stops_alike", count: 2 }, "_alike", 1], [{ reason: "stops_alike" }, "_not_done", 1], [F, "_not_done", 2], [{ ...F, venue: "coinw__a2" }, "_not_done", 2], [{ ...F, venue: "stockcoin" }, "_unaligned", 2], [{ reason: "no_stop_by_user" }, "_not_done", 1], [{ reason: "no_stop_by_user", change: "cancelled", price: "", stop_qty: "", qty: "" }, "_user_cancelled", 1], [{ reason: "no_stop_by_user", change: "resized", stop_qty: "0.003 BTC", qty: "0.008 BTC" }, "_user_resized", 1], [{ reason: "no_stop_by_user", change: "resized" }, "_not_done", 2], [{ reason: "no_stop_by_user", change: "resized", qty: "" }, "_user_resized_bare", 1],
      [{ reason: "price_put_back", user_price: "51,000" }, "_put_back", 2], [{ reason: "price_put_back" }, "_put_back_bare", 2], [{ reason: "price_put_back", user_price: "51,000", price: "" }, "_put_back_bare", 2], ...[[{}, "_enlarged"], [{ price: "" }, "_not_done"], [{ stop_qty: "" }, "_not_done"], [{ qty: "" }, "_not_done"], [M, "_not_done"]].map(([o, c]) => [{ reason: "larger_by_user", change: "down", ...o }, c, 2]),
      ...[{}, { venue: "kucoin", stops_follow_book: true, price: "", stop_qty: "", qty: "", stop_kind: undefined }].map((o) => [{ reason: "no_take_profit", ...o }, "_no_tp", 2]),
      ...[[{ venue: "kucoin", stops_follow_book: true, stop_qty: "" }, "_closed_by_blave"], [{ price: "" }, "_not_done"], [{ qty: "" }, "_not_done"]].map(([o, c]) => [{ reason: "closed_by_blave", ...o }, c, 1]),
      ...[[{ reason: "larger_many", change: "down", paused: true }, "_many_over", 2], [{ reason: "larger_many", frozen: true }, "_many_frozen", 2], [{ reason: "larger_many", frozen: true, unsure: true }, "_many_unread", 2], [{ reason: "failed", why: "unread_many" }, "_many_unread", 2], [{ reason: "stop_short", change: "stuck_many" }, "_stop_short_bare", 1]].flatMap(([o, c, l]) => [[o, c, l], [{ ...o, each_over: true }, /^_many/.test(c) ? c + "_all" : c, l], ...(/^_many/.test(c) ? [{ count: 1 }, { count: undefined }, { price: "" }, { stop_qty: "" }, { qty: "" }].map((g) => [{ ...o, ...g }, "_not_done", l]) : [])]).map(([o, c, l]) => [{ venue: "kucoin", stops_follow_book: true, count: 3, ...o }, c, l]),
      ...[[{}, "_one_over"], [{ frozen: true }, "_one_frozen"], [{ unsure: true }, "_one_unread"], [{ unsure: true, frozen: true, venue: "kucoin__a2" }, "_one_unread"], [{ price: "" }, "_not_done"], [{ qty: "" }, "_not_done"]].map(([o, c]) => [{ reason: "larger_paused", change: "down", paused: true, venue: "kucoin", stops_follow_book: true, ...o }, c, 2]),
      ...[[{}, "_larger_paused"], [{ unsure: true }, "_larger_paused_was"], [{ price: "" }, "_not_done"], [{ qty: "", unsure: true }, "_not_done"]].map(([o, c]) => [{ reason: "larger_paused", change: "down", paused: true, ...o }, c, 2]), [{ reason: undefined, change: "up" }, "_up", 2]];
    const got = want.map(([p]) => { const e = { ...V, ...p }; return [protectVariant(e), p2Notify({ type: "protect_not_resized", payload: e }) ? 2 : 1]; });
    t("CoinW 停損那幾種:哪一句與級別照 gave_up → maybe_yours → why(同 api _protect_case、protect_p1);欄位不齊用通用句", JSON.stringify(got) === JSON.stringify(want.map((x) => x.slice(1))));
    const apiDir = process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), py = path.join(apiDir, "openclaw", "notify.py");
    if (!fs.existsSync(py)) console.log("SKIP  api _protect_case 逐列比對(需要 monorepo 版面或 BLAVE_API_DIR)");
    else { // 每一種組合都跟 api 的真函式比:選哪一句、是不是 P1
      const rows = []; for (const reason of [undefined, "failed", "left_to_user", "stop_stuck", "stop_short", "stops_alike", "took_yours", "missing", "partial", "no_stop_by_user", "price_put_back", "larger_by_user", "larger_paused", "no_take_profit", "closed_by_blave", "larger_many", "oops"]) for (const change of [undefined, "up", "down", "closed", "price", "stuck", "stuck_many", "fired", "unfilled", "cancelled", "resized"]) for (const why of [undefined, "price", "unread", "unread_many", "tp_short"])
        for (const flags of [{}, M, { unsure: true }, { ...M, unsure: true }, { gave_up: true }, { frozen: true }, { each_over: true }]) for (const gap of [{}, { count: 2 }, { stop_kind: "tp", count: 3 }, { price: null }, { stop_qty: null }, { qty: null }, { qty: "0.008 BTC" }]) for (const who of [{ venue: "coinw" }, { venue: "stockcoin" }, { venue: "kucoin", stops_follow_book: true }]) rows.push({ ...V, reason, change, why, ...flags, ...gap, ...who });
      const run = require("child_process").spawnSync(process.env.BLAVE_PYTHON || "python3", ["-I", "-c", `
import ast, json, sys
src = open(sys.argv[1], encoding="utf-8").read(); want = {"stop_covers", "protect_unread", "_left_same", "_protect_case", "protect_p1", "_swap_end", "PROTECT_P1_REASONS", "_PROTECT_MAYBE", "_PROTECT_KNOWN", "_PROTECT_BY_REASON"}
ns = {"_P1_TITLES": __import__("collections").defaultdict(str)}
for n in ast.parse(src).body:
    name = getattr(n, "name", None) or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None)) or ""
    if name in want or name == "_PROTECT_P1_TITLES" or name.startswith("_PROTECT_") and "TITLE" not in name:
        exec(compile(ast.Module([n], []), "notify", "exec"), ns)
print(json.dumps([[ns["_protect_case"](r), bool(ns["protect_p1"](r))] for r in json.load(sys.stdin)]))`, py], { input: JSON.stringify(rows), encoding: "utf8", maxBuffer: 1 << 26 });
      let A = null; try { A = JSON.parse(run.stdout); } catch (e) { A = null; }
      const mine = (r) => { const c = protectCase(r); return [c ? c.slice(1).replace(/^(maybe_\w+?|larger_paused|many_\w+?)_(many|more|was|all)$/, "$1").replace(/_(any|bare)$/, "").replace("not_placed", "gave_up") : null, protectP1(r)]; };
      const bad = A ? rows.filter((r, i) => JSON.stringify(mine(r)) !== JSON.stringify(A[i])) : null;
      t("…" + rows.length + " 種組合跟 api 的真函式同一個結果", !!bad && bad.length === 0);
      if (!bad) console.log("      " + String(run.stderr).trim().split("\n").slice(-1)[0]); else for (const r of bad.slice(0, 5)) console.log("      " + JSON.stringify(r) + " 電腦版 " + JSON.stringify(mine(r)) + " api " + JSON.stringify(A[rows.indexOf(r)])); }
    // 用戶把停損改大或剛好蓋得住(api stop_covers):這台電腦的不通知、事件列也不列
    { const cut = (s, f) => { const i = s.indexOf("function " + f + "("); return i < 0 ? "function " + f + "() { return null; }" : s.slice(i, s.indexOf("\n}\n", i) + 2); }, tr = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
      const page = new Function(cut(tr, "trStopCovers") + "; return trStopCovers;")(), own = new Function(cut(src, "protectStopCovers") + "; return protectStopCovers;")(), Q = ["0.008 BTC", "0.003 BTC", "0.0030 BTC", "1,200 BTC", "1200 BTC", "3 張", "8 張", "0.008 ETH", "0.008", "", null, undefined, "x BTC", "0 BTC", "-1 BTC", ".5 BTC", "1e-3 BTC", "0.008  BTC", "0.008 BTC x", "0x10 BTC", "NaN BTC", 8, 0];
      const cells = []; for (const reason of ["no_stop_by_user", "stop_short", null]) for (const change of ["resized", "cancelled", null]) for (const stop_qty of Q) for (const qty of Q) cells.push({ reason, change, stop_qty, qty });
      const g = !fs.existsSync(py) ? null : require("child_process").spawnSync(process.env.BLAVE_PYTHON || "python3", ["-I", "-c", `
import ast, json, sys
ns = {}
for n in ast.parse(open(sys.argv[1], encoding="utf-8").read()).body:
    if getattr(n, "name", None) == "stop_covers": exec(compile(ast.Module([n], []), "notify", "exec"), ns)
print(json.dumps([ns["stop_covers"](r) for r in json.load(sys.stdin)]))`, py], { input: JSON.stringify(cells), encoding: "utf8", maxBuffer: 1 << 26 });
      if (!g) console.log("SKIP  api stop_covers 逐格比對(需要 monorepo 版面或 BLAVE_API_DIR)");
      else { let A = null; try { A = JSON.parse(g.stdout); } catch (e) { console.log("      " + String(g.stderr).slice(-300)); }
        const odd = A ? cells.filter((c, i) => page(c) !== A[i] || own(c) !== A[i]) : null;
        t("…停損蓋不蓋得住(改大、剛好、單位不同、數量讀不懂):主行程、頁面跟 api 的真函式同一個結果(" + cells.length + " 格)", !!odd && !odd.length && A.filter(Boolean).length > 10, odd ? odd.slice(0, 5).map((x) => JSON.stringify(x)).join("\n") : ""); }
      const ev = (o) => ({ id: 5, ts: NOW - 4, type: "protect_not_resized", payload: { ...V, reason: "no_stop_by_user", change: "resized", venue: "coinw", ...o } }), n = (o) => p1Pick([ev(o)], 4, NOW);
      t("…蓋得住的不通知(水位線照推);改小、單位不同、讀不懂、撤光的照叫", n({ stop_qty: "0.008 BTC", qty: "0.003 BTC" }).show.length === 0 && n({ stop_qty: "0.003 BTC", qty: "0.003 BTC" }).show.length === 0 && n({ stop_qty: "0.008 BTC", qty: "0.003 BTC" }).mark === 5
        && [{ stop_qty: "0.003 BTC", qty: "0.008 BTC" }, { stop_qty: "8 張", qty: "0.003 BTC" }, { stop_qty: "?", qty: "0.003 BTC" }, { change: "cancelled", stop_qty: "0.008 BTC", qty: "0.003 BTC" }].every((o) => n(o).show.length === 1)); }
    const L0 = (/^let tmLabels = \{[\s\S]*?\n\};/m.exec(src) || [""])[0], lb = (k) => (new RegExp("\\bev_protect_not_resized_" + k + ': "([^"]*)"').exec(L0) || [])[1];
    t("…標題:每一種都有,英文 {stop} 在句首的換成大寫;_many 與加減碼共用一個", ["old_price", "over_unread", "alike", "not_done", "maybe_closed", "maybe_size", "not_placed", "unread_maybe", "user_cancelled", "user_resized", "put_back", "enlarged", "larger_paused", "many_over", "many_frozen", "many_unread", "no_tp", "closed_by_blave"].every((k) => typeof lb(k) === "string")
      && (() => { const f = /protect((?:\.replace\(\/\S+\/, "[^"]*"\))+)\] \|\|/.exec(src), head = f && new Function("p", "return p" + f[1] + ";"); return !!head && want.filter(([, v]) => /^_(maybe|unread|user|put|enl|no|old|over|alike|closed)/.test(v)).every(([, v]) => !!lb(head(v).slice(1))) && head("_failed_unsure_any") === "_failed_unsure_any" && head("_stop_stuck_moved") === "_stop_stuck_moved"; })() && /: protect \? p1Fill\(head, e\.payload, venueName\(e\.payload\.venue\)\)\.replace\(\/\^\[a-z\]\/, \(c\) => c\.toUpperCase\(\)\) : head;/.test(src)); }
  { const key = p1Throttle;
    const left = (x) => key({ type: "protect_not_resized", payload: { reason: "left_to_user", change: "closed", symbol: "BTCUSDT", side: "long", price: "62,000", qty: "0 BTC", ...x } });
    t("Blave 已出場那則一張停損一則:同一分鐘換標的、多空或價格都照叫,同一張重複回報才擋", left() === left()
      && new Set([left(), left({ symbol: "ETHUSDT" }), left({ side: "short" }), left({ price: "61,000" })]).size === 4); }
  var tmLabels = { side_long: "多單", side_short: "空單", side_none: "position" }, uiLang = "zh";
  const zhFill = p1Fill("{venue} 上 {symbol} {side}部位大小變了。到 {venue} App 調整。", { symbol: "BTCUSDT@spot", side: "short" }, "StockCoin"),
    zhNone = p1Fill("{symbol} {side}部位", { symbol: "ETHUSDT" }, "");
  uiLang = "en";
  t("內文 {symbol}／{side}／{venue} 代入(交易所兩處都換、@spot 拿掉);side 讀不到時 en 寫 position、zh 連後面的空格一起拿掉(同 api)",
    zhFill === "StockCoin 上 BTCUSDT 空單部位大小變了。到 StockCoin App 調整。" && zhNone === "ETHUSDT 部位"
    && p1Fill("Your {symbol} {side} on {venue}.", { symbol: "ETHUSDT", side: "x" }, "OKX") === "Your ETHUSDT position on OKX."
    && p1Fill("Your {symbol} {side} on {venue}.", { symbol: "ETHUSDT" }, "OKX") === "Your ETHUSDT position on OKX.");
  const STUCK = (change, more) => ({ reason: "stop_stuck", change, price: "62,000", stop_qty: "1 BTC", ...more }), SHORT = (change, more) => ({ ...STUCK(change, { qty: "2 BTC" }), reason: "stop_short", ...more });
  t("接線:protect 變體照 reason／change／replaced／past／venue 選、標題照 reason、60 秒節流帶 reason,交易所名傳給 p1Fill",
    /const protect = e\.type === "protect_not_resized" && e\.payload \? protectVariant\(e\.payload\) : "";/.test(src)
    && JSON.stringify(PROTECT_REASONS) === JSON.stringify(["partial", "restored", "missing", "resize_unseen", "took_yours", "stop_stuck", "stop_short", "left_to_user", "rejected", "rejected_gave_up", "locked_full", "locked"])
    && [[{ reason: "failed", change: "up" }, "_up"], [{ reason: "failed", change: "down" }, "_down"], [{ reason: "failed" }, "_unaligned"], [{ reason: "failed", unsure: true, price: "62,000", stop_qty: "1 BTC" }, "_failed_unsure"], [{ reason: "failed", unsure: true }, "_failed_unsure_any"], [{ reason: "partial" }, "_partial"],
      [{ reason: "partial", venue: "bitunix" }, "_partial"], [{ reason: "rejected", replaced: false, past: false }, "_rejected"], [{ reason: "rejected", past: true }, "_rejected_past"],
      [{ reason: "rejected", replaced: true, past: true }, "_rejected_replaced"], [{ reason: "rejected_gave_up" }, "_rejected_gave_up"], [{ reason: "locked_full" }, "_locked_full"], [{ reason: "locked" }, "_locked"],
      [{ reason: "missing" }, "_missing"], [{ reason: "missing", paused: true }, "_missing_paused"], [{ reason: "missing", past: true, paused: true }, "_missing_past"], [{ reason: "missing", why: "region", paused: true }, "_missing_region"], [{ reason: "missing", why: "region", past: true }, "_missing_past"], [{ reason: "missing", why: "region", unsure: true }, "_missing_unsure"], [{ reason: "missing", past: true, unsure: true }, "_missing_unsure"], [{ reason: "missing", unsure: true }, "_missing_unsure"], [{ reason: "missing", paused: true, unsure: true }, "_missing_unsure_paused"], [{ reason: "resize_unseen" }, "_resize_unseen"], [{ reason: "took_yours" }, "_took_yours"], [{ reason: "took_yours", stop_qty: "2 BTC", qty: "1 BTC" }, "_took_yours"], [{ reason: "took_yours", stop_qty: "2 BTC", qty: "2 BTC" }, "_took_yours_all"],
      ...["closed", "moved", "both"].flatMap((c) => [[STUCK(c), "_stop_stuck_" + c], [STUCK(c, { stop_qty: "" }), "_stop_stuck_bare"], [STUCK(c, { price: "" }), "_stop_stuck_bare_any"], [STUCK(c, { paused: true }), "_stop_stuck_" + c + (c === "moved" ? "_paused" : "")]]), [STUCK("x"), "_stop_stuck_bare"], [STUCK(), "_stop_stuck_bare"],
      ...["stuck", "fired", "unfilled"].flatMap((c) => [[SHORT(c), "_stop_short_" + c], [SHORT(c, { qty: "" }), "_stop_short_bare"], [SHORT(c, { paused: true }), "_stop_short_" + c + (c === "stuck" ? "_paused" : "")]]), [SHORT("x"), "_stop_short_bare"],
      ...["up", "down", "down_all", "closed"].flatMap((c) => [[{ reason: "left_to_user", change: c }, "_left_to_user_" + c], [{ reason: "left_to_user", change: c, unsure: true }, "_left_to_user_" + c + "_unsure"]]),
      ...[["up", "same"], ["down", "same"], ["down_all", "same"], ["closed", "closed_unsure"]].map(([c, v]) => [{ reason: "left_to_user", change: c, unsure: true, stop_qty: "1 BTC", qty: "1 BTC" }, "_left_to_user_" + v])].every(([p, v]) => protectVariant(p) === v)
    && /\|\| \(protect && \(tmLabels\["ev_" \+ e\.type \+ protect\.replace\([^\n]*?\)\] \|\| tmLabels\["ev_" \+ e\.type \+ "_" \+ e\.payload\.reason\]\)\) \|\| tmLabels\["ev_" \+ e\.type\];/.test(src)
    && /\n    const throttle = p1Throttle\(e\);\n/.test(src)
    && /p1Fill\(tmLabels\["ev_" \+ e\.type \+ \(variant \|\| protect\) \+ "_n"\] \|\| tmLabels\["ev_" \+ e\.type \+ "_n"\], e\.payload, protect && venueName\(e\.payload\.venue\)\)/.test(src));
  const trSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const keys = ["ev_protect_not_resized", "ev_protect_not_resized_up_n", "ev_protect_not_resized_down_n", "ev_protect_not_resized_partial_n", "side_long", "side_short",
    "ev_protect_not_resized_restored", "ev_protect_not_resized_restored_n", ...["rejected", "rejected_n", "rejected_past_n", "rejected_replaced_n", "rejected_gave_up", "rejected_gave_up_n", "locked_full", "locked_full_n",
      "locked", "locked_n", "unaligned_n", "missing", "missing_n", "missing_paused_n", "missing_past_n", "stop_short_unfilled", "missing_unsure", "missing_unsure_n", "missing_unsure_paused_n", "resize_unseen_n",
      "took_yours", "took_yours_n", "took_yours_all_n", "stop_stuck", "stop_short", "failed_unsure", "failed_unsure_any", "old_price", "over_unread", "alike", "not_done", "maybe_closed", "maybe_size", "not_placed", "unread_maybe", "user_cancelled", "user_resized", "put_back", "enlarged", "larger_paused", "many_over", "many_frozen", "many_unread", "no_tp", "closed_by_blave", ...["one_over", "one_frozen", "one_unread", "many_over", "many_over_all", "many_frozen", "many_frozen_all", "many_unread", "many_unread_all", "no_tp", "closed_by_blave", "enlarged", "larger_paused", "larger_paused_was", "maybe_down_was", "maybe_down_more", "maybe_up_more", "unread_maybe", "unread_maybe_any", "user_cancelled", "user_resized", "user_resized_bare", "put_back", "put_back_bare", "failed_unsure", "failed_unsure_any", "stop_stuck_closed", "stop_stuck_moved", "stop_stuck_moved_paused", "stop_stuck_both", "old_price", "over_unread", "alike", "not_done", "maybe_closed", "maybe_closed_many", "maybe_down", "maybe_down_many", "maybe_up", "maybe_up_many", "not_placed", "stop_stuck_bare", "stop_stuck_bare_any", "stop_short_stuck", "stop_short_stuck_paused", "stop_short_fired", "stop_short_unfilled", "stop_short_bare"].map((c) => c + "_n"), "left_to_user", "left_to_user_closed", "left_to_user_closed_unsure", "left_to_user_same_n", ...["up", "down", "down_all", "closed"].flatMap((c) => ["left_to_user_" + c + "_n", "left_to_user_" + c + "_unsure_n"])].map((k) => "ev_protect_not_resized_" + k)];
  const pushed = (k) => new RegExp("\\b" + k + ": (t|pn)\\(").test(trSrc);
  const dflt = (/^let tmLabels = \{[\s\S]*?\n\};/m.exec(src) || [""])[0], lab = (k) => (new RegExp("\\b" + k + ': "([^"]*)"').exec(dflt) || [])[1];
  t("主行程預設字與畫面交過來的 key 同一組(畫面只蓋得掉預設表裡有的 key),每句 ≤400 字",
    keys.every((k) => typeof lab(k) === "string" && lab(k).length <= 400 && pushed(k)));
  const S = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8") + "; return STRINGS;")();
  const VAL = { venue: "StockCoin", symbol: "BTCUSDT" }, SIDE = { zh: S.zh["tm.sideLong"], en: S.en["tm.sideLong"] };
  const fill = (lang, ks) => ks.map((k) => String(S[lang][k] || "\u0000")).join(lang === "zh" ? "" : " ")
    .split("{venue}").join(VAL.venue).split("{symbol}").join(VAL.symbol).split("{side}").join(SIDE[lang]);
  const CASES = { up: ["tm.evProtectLead", "tm.evProtectGapUp", "tm.evProtectRetry"], down: ["tm.evProtectLead", "tm.evProtectGapDown", "tm.evProtectRetry"],
    partial: ["tm.evProtectPartial", "tm.evProtectPartialFix"], restored: ["tm.evProtectRestored"],
    rejected: ["tm.evProtectRejected", "tm.evProtectRejectedRetry", "tm.evProtectRejectedFix"], rejected_past: ["tm.evProtectRejected", "tm.evProtectRejectedPast", "tm.evProtectRejectedFix"],
    rejected_replaced: ["tm.evProtectRejected", "tm.evProtectRejectedReplaced"], rejected_gave_up: ["tm.evProtectGaveUp", "tm.evProtectGaveUpStop", "tm.evProtectGaveUpFix"], locked_full: ["tm.evProtectLockedFull", "tm.evProtectLockedFullFix"],
    locked: ["tm.evProtectLocked", "tm.evProtectLockedFix"], unaligned: ["tm.evProtectUnaligned", "tm.evProtectRetry"],
    missing: ["", "Why", "Retry", "Fix"].map((k) => "tm.evProtectMissing" + k), missing_paused: ["", "Why", "Paused", "Fix"].map((k) => "tm.evProtectMissing" + k),
    missing_past: ["tm.evProtectMissing", "tm.evProtectMissingPast", "tm.evProtectRejectedFix"], missing_region: ["tm.evProtectMissing", "tm.evProtectMissingRegion"], missing_unsure: ["Unsure", "UnsureWhy", "UnsureFix", "Fix"].map((k) => "tm.evProtectMissing" + k), missing_unsure_paused: ["Unsure", "UnsureWhy", "UnsurePausedFix", "UnsurePaused", "Fix"].map((k) => "tm.evProtectMissing" + k), resize_unseen: ["tm.evProtectResizeUnseen", "tm.evProtectResizeUnseenFix"],
    took_yours: ["", "How", "Fix"].map((k) => "tm.evProtectTook" + k), took_yours_all: ["", "AllHow", "Fix"].map((k) => "tm.evProtectTook" + k) };
  for (const [c, ks] of Object.entries({"failed_unsure": "Unread UnreadIf UnreadFix UnreadHold", "failed_unsure_any": "UnreadAny UnreadIf UnreadFix UnreadHold", "stop_stuck_closed": "StuckClosed StuckClosedHow StuckFix", "stop_stuck_moved": "StuckMoved StuckMovedHow StuckFixNoNew", "stop_stuck_moved_paused": "StuckMoved StuckMovedHow StuckFix StuckMovedPaused", "stop_stuck_both": "StuckBoth StuckBothHow StuckBothFix", "stop_stuck_bare": "StuckBare StuckFix", "stop_stuck_bare_any": "StuckBareAny StuckFix", "stop_short_stuck": "LeftGrew ShortStuck ShortRetry ShortStuckFix", "stop_short_stuck_paused": "LeftGrew ShortStuck ShortPaused ShortStuckFix", "stop_short_fired": "ShortFired ShortFiredHow ShortFiredFix", "stop_short_unfilled": "Unfilled UnfilledLeft UnfilledFix", "stop_short_bare": "ShortBare ShortBareFix",
    old_price: "OldPrice ShortRetry", over_unread: "OverUnread OverUnreadWas ShortRetry ShortStuckFix", alike: "Alike AlikeWho AlikeFix", not_done: "NotDone NotDoneFix", maybe_closed: "MaybeClosed MaybeClosedOne MaybeKeep MaybeCancelFix", maybe_closed_many: "MaybeClosed MaybeClosedMany MaybeKeepMany MaybeCancelFixMany", maybe_down: "MaybeShrank MaybeDown MaybeNoChange MaybeSetFix", maybe_down_many: "MaybeShrank MaybeDownMany MaybeNoChangeMany MaybeSetFixMany", maybe_up: "MaybeGrew MaybeUp MaybeNoChange MaybeSetFix", maybe_up_many: "MaybeGrew MaybeUpMany MaybeNoChangeMany MaybeSetFixMany", maybe_down_was: "MaybeShrank MaybeDownWas MaybeNoChange MaybeSetFix", maybe_down_more: "MaybeShrank MaybeDownMany MaybeNoChangeMany MaybeSetFixMore", maybe_up_more: "MaybeGrew MaybeUpMany MaybeNoChangeMany MaybeSetFixMore",
    unread_maybe: "Unread UnreadIf UnreadMaybeFix UnreadHold", unread_maybe_any: "UnreadAny UnreadIf UnreadMaybeFix UnreadHold", user_cancelled: "UserOff UserOffAsk", user_resized: "UserResized UserResizedAsk", user_resized_bare: "ShortBare ShortBareFix", put_back: "PutBack PutBackAsk", put_back_bare: "PutBackBare PutBackAsk", enlarged: "MaybeShrank Enlarged EnlargedFix", larger_paused: "MaybeShrank MaybeDown LargerPausedNo ShortStuckFix", larger_paused_was: "MaybeShrank MaybeDownWas LargerPausedNo ShortStuckFix", one_over: "OneShrank One OneFix ManyNone", one_frozen: "OneFrozen One OneFix ManyNone", one_unread: "OneUnread OneWas OneUnreadFix ManyNone", many_over: "ManyShrank Many ManyFix ManyRest", many_over_all: "ManyShrank Many ManyAllFix ManyNone", many_frozen: "ManyFrozen Many ManyFix ManyRest", many_frozen_all: "ManyFrozen Many ManyAllFix ManyNone",
    many_unread: "ManyUnread ManyWas ManyUnreadFix ManyRest", many_unread_all: "ManyUnread ManyWas ManyUnreadAllFix ManyNone", no_tp: "NoTp", closed_by_blave: "Closed ClosedPrice", not_placed: "NotPlaced NotPlacedMay NotPlacedFix MissingFix" })) CASES[c] = ks.split(" ").map((k) => "tm.evProtect" + k);
  t("不認得的 reason:通用句,不說沒有停損", protectVariant({ reason: "made_up_later", venue: "kucoin", stops_follow_book: true, price: "1", qty: "1 BTC" }) === "_not_done"
    && ["zh", "en"].every((L) => ["tr.ov.evProtectNotDone", "tr.ov.evProtectNotDoneNote", ...CASES.not_done].every((k) => S[L][k] && !/沒有停損|沒有有效|no stop-loss/i.test(S[L][k]))));
  const LEFT = [["up", "Up", "Fix", "Done", "Grew"], ["down", "Down", "Fix", "Done", "Shrank"], ["down_all", "All", "AllFix", "Done", "Shrank"], ["closed", "Closed", "ClosedFix", "ClosedDone"]];
  for (const [c, k, f, d, head] of LEFT) for (const u of [false, true]) CASES["left_to_user_" + c + (u ? "_unsure" : "")] = [head, k + (u ? "Was" : ""), f, u && d].filter(Boolean).map((x) => "tm.evProtectLeft" + x);
  CASES.left_to_user_same = ["tm.evProtectLeftBack", "tm.evProtectLeftBackFix"];
  { const line = (c, L, p) => { const was = [tmLabels, uiLang]; tmLabels = { side_long: S[L]["tm.sideLong"], stop_sl: S[L]["tm.stopSl"], qty_contracts: S[L]["tm.qtyContracts"], qty_contract: S[L]["tm.qtyContract"] }; uiLang = L;
      const x = p1Fill(CASES[c].map((k) => S[L][k]).join(L === "zh" ? "" : " "), { symbol: "BTCUSDT", side: "long", price: "62,000", stop_qty: "0.5 BTC", qty: "0.3 BTC", stop_kind: "sl", ...p }, "CoinW"); [tmLabels, uiLang] = was; return x; };
    const ask = { left_to_user_up: ["把數量改成 #。", "Set it to # in"], left_to_user_down_unsure: ["把數量改成 #。", "Set it to # in"], left_to_user_down_all: ["把數量改成 #，", "Set it to # in"], left_to_user_same: ["改回 #。", "set it back to # in"], stop_short_fired: ["或把這 #平掉", "close th"], maybe_up_more: ["留一張改成 #，", "to # and cancel"], enlarged: ["app 改成 #。", "set it to # in"], larger_paused: ["把那張改成 #，", "set that one to # in"], larger_paused_was: ["把那張改成 #，", "set that one to # in"],
      many_over: ["把這 3 筆撤到合計不超過 #。", "until the rest add up to # or less"], many_frozen: ["把這 3 筆撤到合計不超過 #。", "until the rest add up to # or less"], many_unread: ["合計超過 #就撤到不超過", "if they add up to more than #, cancel"] };
    const OF = (c) => (/^left/.test(c) ? { reason: "left_to_user", change: "up" } : c === "enlarged" ? { reason: "larger_by_user", change: "down" } : /^larger_paused/.test(c) ? { reason: "larger_paused", change: "down", paused: true } : /^many/.test(c) ? { ...(c === "many_unread" ? { reason: "failed", why: "unread_many" } : { reason: "larger_many", frozen: c === "many_frozen" }), count: 3 } : c === "maybe_up_more" ? { reason: "failed", why: "tp_short", stop_kind: "tp", maybe_yours: true, count: 3 } : { reason: "stop_short", change: "fired" });
    t("{qty} 是部位、不是要他填的那幾則不接張數(同 api)", [["stop_short_unfilled", { reason: "stop_short", change: "unfilled" }], ["user_resized", { reason: "no_stop_by_user", change: "resized" }], ["closed_by_blave", { reason: "closed_by_blave" }], ["one_over", { reason: "larger_paused", venue: "kucoin" }], ["one_unread", { reason: "larger_paused", venue: "kucoin", unsure: true }], ["took_yours", { reason: "took_yours" }]].every(([c, p]) => CASES[c] && ["zh", "en"].every((L) => line(c, L, { ...p, contracts: 3 }).includes("0.3 BTC") && !/張）|contract/.test(line(c, L, { ...p, contracts: 3 })))));
    t("要用戶到 app 填的那個數量接張數(CoinW 那格填的是張),同一句前面的不接;沒帶張數的照舊", lab("qty_contracts") === S.en["tm.qtyContracts"] && lab("qty_contract") === S.en["tm.qtyContract"] && pushed("qty_contracts") && pushed("qty_contract")
      && Object.entries(ask).every(([c, [zh, en]]) => { const z = line(c, "zh", { ...OF(c), contracts: 1300 }), e = line(c, "en", { ...OF(c), contracts: 1300 });
        return z.includes(zh.replace("#", "0.3 BTC（1,300 張）")) && e.includes(en.replace("#", "0.3 BTC (1,300 contracts)")) && z.split("張）").length === 2 && e.split(" contracts)").length === 2
          && z.split("0.3 BTC").length === 3 && line(c, "en", { ...OF(c), contracts: 1 }).includes("0.3 BTC (1 contract)") && [undefined, 0, "300", 1.5].every((n) => !/張）|contract/.test(line(c, "zh", { ...OF(c), contracts: n }) + line(c, "en", { ...OF(c), contracts: n }))); })); }
  t("畫面交過來的三種內文用這幾個 key 接(pn 照語言接句)",
    /ev_protect_not_resized_up_n: pn\(\[t\("tm\.evProtectLead", PN\), t\("tm\.evProtectGapUp"\), t\("tm\.evProtectRetry", PN\)\]\),/.test(trSrc)
    && /ev_protect_not_resized_down_n: pn\(\[t\("tm\.evProtectLead", PN\), t\("tm\.evProtectGapDown"\), t\("tm\.evProtectRetry", PN\)\]\),/.test(trSrc)
    && /ev_protect_not_resized_partial_n: pn\(\[t\("tm\.evProtectPartial", PN\), t\("tm\.evProtectPartialFix", PN\)\]\),/.test(trSrc)
    && /pn = \(parts\) => parts\.join\(LANG === "zh" \? "" : " "\);/.test(trSrc));
  t("觸發了沒平完:標題是「平倉沒成功,部位還在」,不是「有一部分沒有停損」;價格已越過的那則用「目前沒有停損」的標題", lab("ev_protect_not_resized_stop_short_unfilled") === S.en["xw.booked"]
    && /ev_protect_not_resized_stop_short_unfilled: t\("xw\.booked"\),/.test(trSrc) && lab("ev_protect_not_resized_missing_past") === undefined);
  t("停損不見:標題只有「讀不到」那一種另外一個,暫停中用同一個;畫面交過來的字也用那幾個 key 接", lab("ev_protect_not_resized_missing") === S.en["tr.ov.evProtectMissing"]
    && lab("ev_protect_not_resized_missing_unsure") === S.en["tr.ov.evProtectMissingUnsure"] && lab("ev_protect_not_resized_missing_paused") === undefined
    && lab("ev_protect_not_resized_resize_unseen") === undefined && ["missing", "missing_paused", "missing_past", "missing_unsure", "missing_unsure_paused", "resize_unseen", "took_yours", "took_yours_all", ...Object.keys(CASES).filter((c) => /^(left|stop|failed|old|over|alike|not|one|many|maybe|unread|user|put|enl|closed)/.test(c))].every((c) => { const m = new RegExp("ev_protect_not_resized_" + c + "_n: pn\\(\\[(.*)\\]\\),").exec(trSrc); return !!m && JSON.stringify(m[1].match(/tm\.\w+/g)) === JSON.stringify(CASES[c]); }));
  // 主行程的英文預設字(畫面交字之前用)跟 en 接出來的句子同一份
  t("main.js 英文預設每種 = en 接出來的句子(代入前)", Object.keys(CASES).every((c) =>
    lab("ev_protect_not_resized_" + c + "_n") === CASES[c].map((k) => S.en[k]).join(" ")));
  // 跟 api 推播句逐字同:讀 api openclaw/notify.py 原檔(api 改了字這裡就紅);去掉 ⚠️ 前綴(本機推播不帶 emoji)
  const apiNotify = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "notify.py");
  if (!fs.existsSync(apiNotify)) console.log("SKIP  api notify.py 推播句比對(需要 monorepo 版面或 BLAVE_API_DIR)");
  else {
    const py = fs.readFileSync(apiNotify, "utf8");
    const tuple = (re) => { const b = (py.match(re) || [])[1] || "", parts = []; let cur = "", m; const lit = /"((?:[^"\\]|\\.)*)"\s*(,?)/g;
      while ((m = lit.exec(b))) { cur += m[1]; if (m[2]) { parts.push(cur); cur = ""; } } if (cur) parts.push(cur); return parts; };
    const API = { up: tuple(/\n    "protect_not_resized": \(([\s\S]*?)\n    \),/), down: tuple(/\n_PROTECT_SHRUNK = \(([\s\S]*?)\n\)/), partial: tuple(/\n_PROTECT_PARTIAL = \(([\s\S]*?)\n\)/),
      restored: tuple(/\n_PROTECT_RESTORED = \(([\s\S]*?)\n\)/) };
    for (const [c, n] of [["rejected", "REJECTED"], ["rejected_past", "REJECTED_PAST"], ["rejected_replaced", "REJECTED_REPLACED"], ["rejected_gave_up", "GAVE_UP"], ["locked_full", "LOCKED_FULL"], ["locked", "LOCKED"],
      ["unaligned", "UNALIGNED"], ["missing", "MISSING"], ["missing_paused", "MISSING_PAUSED"], ["missing_past", "MISSING_PAST"], ["missing_region", "MISSING_REGION"], ["missing_unsure", "MISSING_UNSURE"], ["missing_unsure_paused", "MISSING_UNSURE_PAUSED"], ["resize_unseen", "RESIZE_UNSEEN"], ["took_yours", "TOOK_YOURS"], ["took_yours_all", "TOOK_YOURS_ALL"], ["left_to_user_same", "LEFT_SAME"]]) API[c] = tuple(new RegExp("\\n_PROTECT_" + n + " = \\(([\\s\\S]*?)\\n\\)"));
    // stop_stuck、stop_short:照 change 選的在表裡;欄位不齊的另一句,api 把「哪一張」當欄位填({that_*})
    for (const [r, table, cs] of [["stop_stuck", "STUCK", ["closed", "moved", "moved_paused", "both"]], ["stop_short", "SHORT", ["stuck", "stuck_paused", "fired", "unfilled"]]]) {
      const tb = (new RegExp("\n_PROTECT_" + table + " = (\\{[\\s\\S]*?\n\\})").exec(py) || [])[1] || "";
      for (const c of cs) { const b = new RegExp('\n    "' + c + '": \\(([\\s\\S]*?)\n    \\),').exec(tb); API[r + "_" + c] = b ? tuple({ [Symbol.match]: () => ["", b[1]] }) : []; }
      t(r + " 的 change 兩邊同一組", JSON.stringify([...tb.matchAll(/\n    "(\w+)": \(/g)].map((m) => m[1])) === JSON.stringify(cs)); }
    for (const [c, n] of [["old_price", "OLD_PRICE"], ["over_unread", "OVER_UNREAD"], ["alike", "ALIKE"], ["not_placed", "SENT_THRICE"], ["not_done", "NOT_DONE"], ["user_cancelled", "USER_CANCELLED"], ["user_resized", "USER_RESIZED"], ["user_resized_bare", "SHORT_BARE"], ["put_back", "PUT_BACK"], ["enlarged", "ENLARGED"], ["larger_paused", "LARGER_PAUSED"], ["no_tp", "NO_TP"], ["closed_by_blave", "CLOSED"], ["put_back_bare", "PUT_BACK_BARE"]]) API[c] = tuple(new RegExp("\\n_PROTECT_" + n + " = \\(([\\s\\S]*?)\\n\\)"));
    for (const [table, many] of [["MAYBE", ""], ["MAYBE_MANY", "_many"]]) { const tb = (new RegExp("\n_PROTECT_" + table + " = (\\{[\\s\\S]*?\n\\})").exec(py) || [])[1] || "";
      for (const c of ["maybe_closed", "maybe_down", "maybe_up"]) { const b = new RegExp('\n    "' + c + '": \\(([\\s\\S]*?)\n    \\),').exec(tb); API[c + many] = b ? tuple({ [Symbol.match]: () => ["", b[1]] }) : []; } }
    // 分不出、讀不到它現在幾張的那張寫「掛的時候是」;三張以上只換 _PROTECT_MAYBE_MANY 的最後一句(_PROTECT_MAYBE_MORE 裡一對一對的 (原句, 新句))
    API.maybe_down_was = API.maybe_down.map((s) => s.replace("{had_en}", "was {n} when placed").replace("{had_zh}", "掛的時候是")); API.maybe_down = API.maybe_down.map((s) => s.replace("{had_en}", "is still {n}").replace("{had_zh}", "還是"));
    API.larger_paused_was = API.larger_paused.map((s) => s.replace("{had_en}", "was {n} when placed").replace("{had_zh}", "掛的時候是")); API.larger_paused = API.larger_paused.map((s) => s.replace("{had_en}", "is still {n}").replace("{had_zh}", "還是"));
    // 停損拆成幾筆的:前半照讀不讀得到、會不會改,後半照是不是每一筆都太大
    { const of = (n, key) => { const tb = (new RegExp("\n_PROTECT_" + n + " = (\\{[\\s\\S]*?\n\\})").exec(py) || [])[1] || "", b = new RegExp("\n    " + key + ": \\(([\\s\\S]*?)\n    \\),").exec(tb); return b ? tuple({ [Symbol.match]: () => ["", b[1]] }) : ["", ""]; };
      for (const c of ["over", "frozen", "unread"]) API["one_" + c] = of("ONE", '"' + c + '"');
      for (const c of ["over", "frozen", "unread"]) for (const [k, n] of [["", "MANY_FEWER"], ["_all", "MANY_ALL"]]) { const head = of("MANY", '"' + c + '"'), tail = of(n, c === "unread" ? "True" : "False"); API["many_" + c + k] = head.map((s, i) => (s && tail[i] ? s + tail[i] : "")); } }
    { const lits = (re) => [...((re.exec(py) || [])[1] || "").matchAll(/"([^"\n]*)"/g)].map((x) => x[1]).filter((x) => !/^maybe_/.test(x)), m = lits(/\n_PROTECT_MAYBE_MORE = \{([\s\S]*?)\n\)\)\)/); for (const c of ["maybe_down", "maybe_up"]) API[c + "_more"] = m.length === 4 ? API[c + "_many"].map((s, i) => (s.endsWith(m[2 * i]) ? s.slice(0, -m[2 * i].length) + m[2 * i + 1] : "")) : [];
      API.unread_swap = lits(/\n_PROTECT_UNREAD_MAYBE = tuple\(([\s\S]*?)\)\)\)\n/); }
    API.stop_short_bare = tuple(/\n_PROTECT_SHORT_BARE = \(([\s\S]*?)\n\)/);
    { const b = tuple(/\n_PROTECT_STUCK_BARE = \(([\s\S]*?)\n\)/), that = (en, zh) => b.map((s) => s.replace("{that_en}", en).replace("{that_zh}", zh));
      API.stop_stuck_bare = that("the {stop} at {price}", "{price} 那張{stop}"); API.stop_stuck_bare_any = that("a {stop}", "有一張{stop}"); }
    { const b = tuple(/\n_PROTECT_UNREAD = \(([\s\S]*?)\n\)/), that = (en, zh) => b.map((s) => s.replace("{which_en}", en).replace("{which_zh}", zh));
      API.failed_unsure = that("the {stop} at {price}", " {price} 那張{stop}"); API.failed_unsure_any = that("an earlier {stop}", "先前掛的{stop}");
      const w = API.unread_swap; for (const k of ["", "_any"]) API["unread_maybe" + k] = w.length === 4 ? API["failed_unsure" + k].map((s, i) => (s.includes(w[i]) ? s.replace(w[i], w[2 + i]) : "")) : []; }
    // left_to_user:api 那邊讀不讀得到(unsure)是填欄位,這裡把 _protect_left_fields 的字代回去再比
    { const lb = (/\n_PROTECT_LEFT = \{([\s\S]*?)\n\}/.exec(py) || [])[1] || "", F = (u, closed) => ({ stop_en: "{stop}", stop_zh: "{stop}", price_en: "{price}", price_zh: "{price}", stop_qty: "{n}",
        had_en: u ? "was {n} when placed" : "is still {n}", had_zh: u ? "掛的時候是" : "還是", was_en: u ? "was {n} when placed" : "is {n}", was_zh: u ? "掛的時候是" : "是",
        there_en: u ? "may still be there" : "is still there", there_zh: u ? "可能還在" : "還在", done_en: u ? " Ignore this if you already did." : "", done_zh: !u ? "" : closed ? "撤過了就不用理。" : "改過了就不用理。" });
      const fn = (/\ndef _protect_left_fields\([\s\S]*?\n\n\n/.exec(py) || [""])[0], raw = (x) => x.replace("{n}", "{size}");
      t("left_to_user 的欄位字跟 api _protect_left_fields 同一份", [true, false].every((u) => Object.values(F(u, true)).concat(Object.values(F(u, false))).every((x) => !x || /^\{\w+\}$/.test(x) || fn.includes('"' + raw(x) + '"'))));
      for (const [c] of LEFT) for (const u of [false, true]) { const b = new RegExp('"' + c + '": \\(([\\s\\S]*?)\\n    \\),').exec(lb);
        API["left_to_user_" + c + (u ? "_unsure" : "")] = b ? tuple(new RegExp('\n    "' + c + '": \\((\\n        "' + (c === "closed" ? "🚨" : "⚠️") + '[\\s\\S]*?)\\n    \\),')).map((s) => Object.entries(F(u, c === "closed")).reduce((x, [k, v]) => x.split("{" + k + "}").join(v), s)) : []; } }
    const apiText = (c, i, lang) => (API[c][i] || "").replace(/^(⚠️|🚨|\{mark\}) /, "").replace(/\{(stop|price|user_price)_(en|zh)\}/g, "{$1}").split("{app_" + lang + "}").join(VAL.venue).split("{stop_qty}").join("{n}").split("{venue_" + lang + "}").join(VAL.venue).split("{symbol}").join(VAL.symbol)
      .split("{side_" + lang + "}").join(SIDE[lang]);
    const bad = [];
    for (const c of Object.keys(CASES)) for (const [i, lang] of [[0, "en"], [1, "zh"]]) {
      const a = apiText(c, i, lang), d = fill(lang, CASES[c]);
      if (!API[c][i] || a !== d) bad.push(c + " " + lang + ":api「" + a + "」 電腦版「" + d + "」");
    }
    t("本機推播每種 × 兩語跟 api notify.py 推播句逐字同(讀 api 原檔,去掉 ⚠️／🚨)", bad.length === 0);
    if (bad.length) console.log("      " + bad.join("\n      "));
  } }
// ── B4:close_symbol 平倉結果不明又追蹤不了時自己掛的暫停,當下發本機 P1(以前不在自動名單,一則都沒有)──
t("B4 close_symbol 的 HALT 當下發一則(帶 unconfirmed 與標的);hang_watch、execute 照舊不發(各有自己那則)",
  (() => { const x = p1FromState(R({ halted: true, at: NOW - 5, source: "close_symbol", reason: "[order_unconfirmed_unparked] BTCUSDT: a close's outcome is unknown" }), { halt: 0, err: 0 }, NOW);
    return x.show.length === 1 && x.show[0].payload.unconfirmed === true && x.show[0].payload.symbol === "BTCUSDT"; })()
  && p1FromState(R({ halted: true, at: NOW - 5, source: "execute" }), { halt: 0, err: 0 }, NOW).show.length === 0
  && p1FromState(R({ halted: true, at: NOW - 5, source: "hang_watch" }), { halt: 0, err: 0 }, NOW).show.length === 0);
// ── 重複提醒(spec halt-silent-b §4;Wei 12-15 裁示 1–3、12-16):p1Remind(現況)、p1RemindEvents(事件)、p1Seen ──
{ const H6 = 6 * 3600, BLANK = remClean(null), V2 = { binance: { credentials: true, pair: true, order: true, account: true } };
  const HR = (at, source = "reconciler", extra) => ({ venues: V2, halt: { halted: true, at, source, ...extra }, reconciler: { alive: false, heartbeat_at: 1 } });
  const OR = (venue, since, long = true, extra) => ({ venues: V2, halt: { halted: false }, reconciler: { alive: true, heartbeat_at: NOW, outage: { since, last: NOW - 5, venue, kind: "transient", minutes: Math.floor((NOW - since) / 60), long } }, ...extra });
  const types2 = (x) => x.show.map((e) => e.type + ":" + (e.payload.venue || "")).join();
  // 自動暫停(N2)
  let a = p1Remind(HR(NOW - 10), BLANK, NOW, true, true);
  t("N2:暫停剛掛上(N1 那一刻)不發,記下 at", a.show.length === 0 && a.rem.halt.at === NOW - 10 && a.rem.halt.last === null);
  let b = p1Remind(HR(NOW - 10), a.rem, NOW - 10 + H6 - 1, true, true);
  t("N2:未滿 6 小時不發", b.show.length === 0);
  b = p1Remind(HR(NOW - 10), a.rem, NOW - 10 + H6, true, true);
  t("N2:滿 6 小時發一則(從 at 起算),last 記成發的那一刻", types2(b) === "halt_remind:" && b.show[0].payload.at === NOW - 10 && b.rem.halt.last === NOW - 10 + H6);
  let c = p1Remind(HR(NOW - 10), b.rem, NOW - 10 + 2 * H6 - 1, true, true);
  t("N2:下一則從上一則起再 6 小時", c.show.length === 0 && p1Remind(HR(NOW - 10), b.rem, NOW - 10 + 2 * H6, true, true).show.length === 1);
  const up = p1Remind(HR(NOW - 4 * 86400), BLANK, NOW, true, true);
  t("N2:升級後第一次啟動(沒有紀錄)、已停超過 6 小時 → 馬上補一則(這次事故的情境;不套「第一次只記不發」「15 分鐘舊事件不發」)", up.show.length === 1);
  t("N2:睡醒錯過好幾則只補一則,下一則再等 6 小時", p1Remind(HR(NOW - 4 * 86400), up.rem, NOW + 60, true, true).show.length === 0);
  t("N2:用戶自己按的(web／user／flatten)不發、紀錄清掉;hang_watch、execute、close_symbol 算自動",
    ["web", "user", "flatten", "close_then_unbind"].every((src0) => { const x = p1Remind(HR(NOW - 4 * 86400, src0), up.rem, NOW, true, true); return !x.show.length && x.rem.halt === null; })
    && ["hang_watch", "execute", "close_symbol", "portfolio"].every((src0) => p1Remind(HR(NOW - 4 * 86400, src0), BLANK, NOW, true, true).show.length === 1));
  t("N2:按了啟動(暫停解除)→ 紀錄清掉、不再發;下一次暫停(at 不同)重新算",
    p1Remind({ venues: V2, halt: { halted: false } }, up.rem, NOW, true, true).rem.halt === null
    && p1Remind(HR(NOW - 4 * 86400 + 1), up.rem, NOW + 60, true, true).show.length === 1);
  t("N2:這一輪報告 build 失敗(只有 error)→ 什麼都不動(不當成已啟動,也不發)", (() => { const x = p1Remind({ error: "boom" }, up.rem, NOW + H6 * 3, true, true); return x.rem === up.rem && !x.show.length; })());
  t("N2:字還沒交(can=false)不發也不記 last,字到了照補", (() => { const x = p1Remind(HR(NOW - 4 * 86400), BLANK, NOW, true, false); return !x.show.length && x.rem.halt.last === null && p1Remind(HR(NOW - 4 * 86400), x.rem, NOW + 5, true, true).show.length === 1; })());
  const seenH = p1Seen(BLANK, { halt: NOW - 4 * 86400 });
  t("看過:在自動下單頁看過這一次暫停 → 不再發(還沒記的暫停也先記下);看過別次的不算",
    p1Remind(HR(NOW - 4 * 86400), seenH, NOW, true, true).show.length === 0 && p1Remind(HR(NOW - 4 * 86400), p1Seen(up.rem, { halt: NOW - 4 * 86400 }), NOW + H6 * 2, true, true).show.length === 0
    && p1Remind(HR(NOW - 4 * 86400 + 7), seenH, NOW, true, true).show.length === 1);
  t("看過:ISO 字串的 halt.at(真實形狀)跟記著的對得上", (() => { const iso = new Date((NOW - 86400) * 1000).toISOString().replace("Z", "+00:00");
    const r1 = p1Remind(HR(iso), BLANK, NOW, true, true); return r1.show.length === 1 && p1Remind(HR(iso), p1Seen(r1.rem, { halt: iso }), NOW + H6, true, true).show.length === 0; })());
  // 讀不到(N3,現況:對帳器的斷線鐘)
  let o3 = p1Remind(OR("okx", NOW - 1900), BLANK, NOW, true, true);
  t("N3:斷線鐘滿 30 分(long)發一則,帶交易所與起點", types2(o3) === "unreach:okx" && o3.show[0].payload.since === NOW - 1900);
  t("N3:未滿 30 分不發;沒有交易所、模擬帳戶、暫停中、對帳器沒在跑、常駐程式不在都不發",
    [p1Remind(OR("okx", NOW - 600, false), BLANK, NOW, true, true), p1Remind(OR(null, NOW - 1900), BLANK, NOW, true, true), p1Remind(OR("paper", NOW - 1900), BLANK, NOW, true, true),
      p1Remind(OR("okx", NOW - 1900, true, { halt: { halted: true, at: NOW - 100, source: "web" } }), BLANK, NOW, true, true),
      p1Remind(OR("okx", NOW - 1900, true, { reconciler: { alive: false, outage: { since: NOW - 1900, venue: "okx", long: true } } }), BLANK, NOW, true, true),
      p1Remind(OR("okx", NOW - 1900), BLANK, NOW, false, true)].every((x) => x.show.length === 0));
  t("N3:同一段斷線 6 小時內不再發,滿 6 小時再一則", p1Remind(OR("okx", NOW - 1900), o3.rem, NOW + H6 - 1, true, true).show.length === 0 && p1Remind(OR("okx", NOW - 1900), o3.rem, NOW + H6, true, true).show.length === 1);
  t("N3:升級後第一次啟動、斷線早就超過 30 分 → 馬上發(不套第一次只記不發)", p1Remind(OR("okx", NOW - 5 * 3600), BLANK, NOW, true, true).show.length === 1);
  t("N3:看過這一段就停;看過別一段(起點不同)不算", p1Remind(OR("okx", NOW - 1900), p1Seen(o3.rem, { venue: "okx", since: NOW - 1900 }, NOW), NOW + H6, true, true).show.length === 0
    && p1Remind(OR("okx", NOW - 1900), p1Seen(o3.rem, { venue: "okx", since: NOW - 9999 }, NOW), NOW + H6, true, true).show.length === 1);
  t("N3:讀到了(斷線鐘清掉)不再發,紀錄留著等接回", (() => { const x = p1Remind({ venues: V2, halt: { halted: false }, reconciler: { alive: true } }, o3.rem, NOW + H6, true, true); return !x.show.length && !!x.rem.out.okx; })());
  t("N3:新的一段(起點不同)重新算", p1Remind(OR("okx", NOW + 100), o3.rem, NOW + 2000, true, true).show.length === 1);
  t("N3 與 N2 同時:暫停中只講暫停", types2(p1Remind(OR("okx", NOW - 1900, true, { halt: { halted: true, at: NOW - 30000, source: "reconciler" } }), BLANK, NOW, true, true)) === "halt_remind:");
  // 事件那一半(永豐 worker 自己的斷線、舊 runtime)與接回(N4)
  const E1 = (id, venue, minutes, ago = 5) => ({ id, ts: NOW - ago, type: "exchange_unreachable", payload: { venue, minutes } });
  const B1 = (id, venue, ago = 5) => ({ id, ts: NOW - ago, type: "exchange_recovered", payload: { venue, gated: true } });
  const noOut = { venues: V2, halt: { halted: false }, reconciler: { alive: true } };
  let e1 = p1RemindEvents([E1(1, "sinopac", 30)], BLANK, noOut, true);
  t("事件:永豐 30 分那則發 N3(沒有斷線鐘的那一家)", types2(e1) === "unreach:sinopac" && Math.abs(e1.rem.out.sinopac.since - (NOW - 5 - 1800)) < 1);
  const ev150 = p1RemindEvents([{ ...E1(2, "sinopac", 150), ts: NOW - 5 + 7200 }], e1.rem, noOut, true), ev390 = p1RemindEvents([{ ...E1(4, "sinopac", 390), ts: NOW - 5 + 6 * 3600 }], ev150.rem, noOut, true);
  t("事件:同一段的 2 小時那幾則不發,6:30 那則(滿 6 小時)發", ev150.show.length === 0 && ev390.show.length === 1);
  t("事件:回報裡有同一家的斷線鐘 → 事件不另發(同一段只走一個節奏;對帳器剛被看門狗重開、這一輪 alive 還是 false 也一樣)", p1RemindEvents([E1(1, "okx", 30)], o3.rem, OR("okx", NOW - 1900), true).show.length === 0
    && p1RemindEvents([E1(1, "okx", 30)], BLANK, OR("okx", NOW - 1900, true, { reconciler: { alive: false, outage: { since: NOW - 1900, venue: "okx", long: true } } }), true).show.length === 0);
  const capBoth = (() => { let rem = BLANK, n = 0; const rp = OR("capital", NOW - 1900);
    for (const [now0, evs] of [[NOW, [E1(1, "capital", 30)]], [NOW + 7200, [{ ...E1(2, "capital", 150), ts: NOW + 7195 }]], [NOW + 14400, [{ ...E1(3, "capital", 270), ts: NOW + 14395 }]]]) {
      const x = p1Remind(rp, rem, now0, true, true), y = p1RemindEvents(evs, x.rem, rp, true); n += x.show.length + y.show.length; rem = y.rem; }
    return n; })();
  t("群益同一段斷線:斷線鐘＋30／150／270 三則事件,4 小時內只發一則", capBoth === 1);
  let back = p1RemindEvents([B1(9, "okx")], o3.rem, noOut, true);
  t("N4:發過 N3 的那一段接回 → 一則(只有標題);記成接回過", types2(back) === "unreach_back:okx" && back.rem.out.okx.back === true);
  t("N4:同一份報告還帶著剛清掉的斷線鐘,也不會被當成新的一段再發 N3", p1Remind(OR("okx", NOW - 1900), back.rem, NOW + 10, true, true).show.length === 0);
  t("N4:接回之後新的一段斷線,滿 30 分照發(Wei 12-16:接回把節流歸零)", p1Remind(OR("okx", NOW + 3000), back.rem, NOW + 4900, true, true).show.length === 1);
  t("N4:沒發過 N3 的(看過、模擬、沒記)不發", p1RemindEvents([B1(9, "okx")], p1Seen(BLANK, { venue: "okx", since: NOW - 1900 }, NOW), noOut, true).show.length === 0
    && p1RemindEvents([B1(9, "paper")], BLANK, noOut, true).show.length === 0 && p1RemindEvents([B1(9, "okx")], p1Remind(OR("okx", NOW - 1900), BLANK, NOW, true, false).rem, noOut, true).show.length === 0);
  t("N4:看過之後才接回,N3 發過就照發", p1RemindEvents([B1(9, "okx")], p1Seen(o3.rem, { venue: "okx", since: NOW - 1900 }, NOW), noOut, true).show.length === 1);
  t("N4:同一則接回只發一次", p1RemindEvents([B1(10, "okx")], back.rem, noOut, true).show.length === 0);
  // 存檔形狀
  const saved = remClean(JSON.parse(JSON.stringify({ halt: { at: 5.5, last: 9, seen: true }, out: { okx: { since: 1, last: null, seen: false, back: true }, "Bad!": { since: 1 }, x: { since: "1" } } })));
  t("存檔:p1-notified.json 的 rem 照形狀讀回;壞的丟掉;舊檔沒有 rem → 空的", JSON.stringify(saved) === JSON.stringify({ halt: { at: 5.5, last: 9, seen: true }, out: { okx: { since: 1, last: null, seen: false, back: true } } })
    && JSON.stringify(remClean(undefined)) === JSON.stringify({ halt: null, out: {} }) && JSON.stringify(p1Load().rem) === JSON.stringify({ halt: null, out: {} }));
  t("存檔:p1Sync 寫回時帶著 rem、held(少了它下一次存檔就把紀錄洗掉)", /p1Marks = \{ id: ev\.mark, halt: stt\.halt, err: stt\.err, unx: stt\.unx, held: stt\.held, rem: re\.rem, few: few\.few, redo \}; p1Save\(p1Marks\);/.test(src)
    && /JSON\.stringify\(re\.rem\) !== JSON\.stringify\(p1Marks\.rem\)/.test(src));
  t("看過:壞輸入不動紀錄", p1Seen(o3.rem, null) === o3.rem && p1Seen(o3.rem, { venue: "Bad!" }) === o3.rem && p1Seen(o3.rem, { halt: "nope" }) === o3.rem && p1Seen(BLANK, { venue: "sinopac" }) === BLANK);
  t("時間格式 MM/DD HH:mm(這台電腦時區)", /^\d\d\/\d\d \d\d:\d\d$/.test(p1Stamp(NOW)) && p1Stamp(new Date(2026, 11, 9, 7, 5).getTime() / 1000) === "12/09 07:05");
  t("REMIND_S 是 6 小時", REMIND_S === 21600);
  // 永豐的看過(稽核 M1、r2 R1;Wei 12-16 選 a):照其他家滿 30 分才算看過;看過只停重複的提醒,第一則 N3 照發
  { const T0 = NOW, SINCE = T0 - 600, ev30 = (dt, min) => ({ id: 1, ts: SINCE + dt, type: "exchange_unreachable", payload: { venue: "sinopac", minutes: min } });
    const run = (rem0) => { let rem = rem0, n = 0; for (const [dt, min] of [[1800, 30], [9000, 150], [16200, 270], [23400, 390], [30600, 510]]) { const y = p1RemindEvents([ev30(dt + 5, min)], rem, noOut, true); n += y.show.length; rem = y.rem; } return n; };
    t("R1:沒看過的對照組:30 分、6:30 各一則", run(BLANK) === 2);
    const early = p1Seen(BLANK, { venue: "sinopac", since: SINCE }, T0);
    t("R1:不滿 30 分(第 10 分鐘)回報的看過不收、不建紀錄 → 30 分那則照發", early === BLANK && run(early) === 2);
    t("R1:沒帶起點的看過不收", p1Seen(BLANK, { venue: "sinopac" }, T0) === BLANK && p1Seen(BLANK, { venue: "sinopac" }) === BLANK);
    const after = p1RemindEvents([ev30(1805, 30)], BLANK, noOut, true), seen2 = p1Seen(after.rem, { venue: "sinopac", since: SINCE }, SINCE + 1900);
    t("R1:N3 之後、滿 30 分看過 → 算這一段;之後 6 小時不再提醒", after.show.length === 1 && seen2.out.sinopac.seen === true
      && p1RemindEvents([ev30(23405, 390)], seen2, noOut, true).show.length === 0);
    const atThirty = p1Seen(BLANK, { venue: "sinopac", since: SINCE }, SINCE + 1800);
    t("H1:剛好滿 30 分、第一則還沒發就看過 → 記下這一段;第一則照發、之後 6 小時那則不發", atThirty.out.sinopac && atThirty.out.sinopac.seen === true && run(atThirty) === 1);
    const okSeen = p1Seen(BLANK, { venue: "okx", since: NOW - 1900 }, NOW);
    t("H1:現況那一半同一條:斷線鐘滿 30 分、第一則前看過 → 第一則照發,6 小時後不再發", (() => { const a = p1Remind(OR("okx", NOW - 1900), okSeen, NOW, true, true);
      return a.show.length === 1 && p1Remind(OR("okx", NOW - 1900), a.rem, NOW + H6, true, true).show.length === 0; })());
    t("H1:第一則還沒發(字還沒交)就接回 → 同一份回報還帶著那段斷線鐘,也不補發「重試中」", (() => { const a = p1Remind(OR("okx", NOW - 1900), BLANK, NOW, true, false);
      const b = p1RemindEvents([B1(9, "okx")], a.rem, noOut, true); return a.show.length === 0 && b.show.length === 0 && p1Remind(OR("okx", NOW - 1900), b.rem, NOW + 10, true, true).show.length === 0
        && p1RemindEvents([E1(10, "okx", 30)], b.rem, noOut, true).show.length === 0; })());
    t("H1:暫停不套這條(第一則是當下那則 N1):N2 前看過就不發", p1Remind(HR(NOW - 4 * 86400), p1Seen(BLANK, { halt: NOW - 4 * 86400 }, NOW), NOW, true, true).show.length === 0);
    // 兩段斷線起點差在 600 秒以內:前一段不滿 30 分就讀到了(沒紀錄、看過也不收),後一段照常第一則
    const segA = p1Seen(BLANK, { venue: "sinopac", since: SINCE }, SINCE + 1200), B0 = SINCE + 500;
    const segB = p1RemindEvents([{ id: 5, ts: B0 + 1805, type: "exchange_unreachable", payload: { venue: "sinopac", minutes: 30 } }], segA, noOut, true);
    t("R1:兩段斷線起點差 500 秒(前一段 20 分就讀到、那時看過)→ 後一段 30 分那則照發", segA === BLANK && segB.show.length === 1); }
  // 同一段的容差:現況、事件、看過三處同一個 REM_SAME_S(稽核建議 1)
  { const S0 = NOW - 1900, evFirst = p1RemindEvents([E1(1, "okx", 30)], BLANK, noOut, true);
    const thenClock = p1Remind(OR("okx", Math.round(evFirst.rem.out.okx.since) - 30), evFirst.rem, NOW + 10, true, true);
    t("容差:事件先到(那一輪沒有斷線鐘)、下一輪斷線鐘才出現、起點差 30 秒 → 只發一則", evFirst.show.length === 1 && thenClock.show.length === 0);
    t("容差:差 600 秒還算同一段、601 秒算新的一段", p1Remind(OR("okx", evFirst.rem.out.okx.since + 600), evFirst.rem, NOW + 10, true, true).show.length === 0
      && p1Remind(OR("okx", evFirst.rem.out.okx.since + 601), evFirst.rem, NOW + 10, true, true).show.length === 1 && REM_SAME_S === 600);
    const s1 = p1Remind(OR("okx", S0), BLANK, NOW, true, true);
    t("容差:看過帶的起點跟記著的差 30 秒也算這一段", p1Remind(OR("okx", S0), p1Seen(s1.rem, { venue: "okx", since: S0 + 30 }, NOW), NOW + H6, true, true).show.length === 0); } }
// remNotify:三則的字(真字串 zh/en,經 renderer 交給主行程那一組 key)、P1 數字、埋點
{ const STR = new Function(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8").replace(/^const STRINGS =/m, "return"))();
  const trSrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const i0 = src.indexOf("const REM_LABELS"), i1 = src.indexOf("/* Binance 金鑰重查出事");
  const KEYS = {}; for (const m of trSrc.matchAll(/(rem\w+|broker\w+|notifPrefixLocal|moneyPaper): t\("([\w.]+)"\)/g)) KEYS[m[1]] = m[2];
  const run = (lang, evs, report, focused) => {
    const shown = [], tracked = []; let badge = null;
    const labels = Object.fromEntries(Object.entries(KEYS).map(([k, key]) => [k, STR[lang][key]]));
    class Notification { constructor(o) { this.o = o; this.h = {}; } on(e, f) { this.h[e] = f; return this; } show() { shown.push(this.o); } static isSupported() { return true; } }
    const f = new Function("tmLabels", "uiLang", "TT", "Notification", "p1Alive", "p1Stamp", "notifWatch", "showMain", "tm", "app", "BrowserWindow", "p1Badge",
      src.slice(i0, i1) + "\nreturn { remNotify, remLabelsIn, get badge() { return p1Badge; } };")(labels, lang, TT, Notification, new Set(), p1Stamp, (n) => n, () => {}, () => ({ track: (_e, p) => tracked.push(p.name) }),
      { dock: { setBadge: (b) => { badge = b; } } }, { getFocusedWindow: () => (focused ? {} : null) }, 0);
    for (const e of evs) f.remNotify(e, report || {});
    return { shown, tracked, badge, ready: f.remLabelsIn() }; };
  const T0 = new Date(2026, 11, 11, 11, 53).getTime() / 1000, ACC = (ok0) => ({ halt: { halted: true, kind: "read", venue: "president", source: "reconciler" }, config: { amounts: { a: 1 } }, account: { read_at: Date.now() / 1000 - 30, venues: { president: { ok: ok0 } } } });
  const zh = run("zh", [{ type: "halt_remind", payload: { at: T0 } }, { type: "unreach", payload: { venue: "binance", since: T0 } }, { type: "unreach", payload: { venue: "capital", since: T0 } },
    { type: "unreach", payload: { venue: "president", since: T0 } }, { type: "unreach_back", payload: { venue: "okx" } }]);
  t("remNotify zh:N2「這台電腦：下單仍暫停中」＋從 MM/DD HH:mm 起…＋打開 Blave 看原因", zh.ready && zh.shown[0].title === "這台電腦：下單仍暫停中"
    && zh.shown[0].body === "從 12/11 11:53 起什麼單都不送，平倉與停損也不執行。打開 Blave 看原因。", JSON.stringify(zh.shown[0]));
  t("remNotify zh:N3 標題「讀不到 Binance 帳戶，重試中」、內文起點＋接回＋直接到交易所;統一寫短名不留空格;群益出口是檢查連線",
    zh.shown[1].title === "這台電腦：讀不到 Binance 帳戶，重試中" && zh.shown[1].body === "從 12/11 11:53 起沒有在下單，平倉與停損也不執行。讀到就自動接回。要處理部位就直接到 Binance 下單。"
    && zh.shown[2].title === "這台電腦：讀不到群益帳戶，重試中" && zh.shown[2].body === "從 12/11 11:53 起沒有在下單，平倉與停損也不執行。讀到就自動接回。請檢查群益連線。"
    && zh.shown[3].title === "這台電腦：讀不到統一帳戶，重試中" && /直接到統一下單。$/.test(zh.shown[3].body));
  t("remNotify zh:N4 只有標題「讀到 OKX 帳戶了，已接回下單」", zh.shown[4].title === "這台電腦：讀到 OKX 帳戶了，已接回下單" && !("body" in zh.shown[4]));
  t("remNotify:N2、N3 加 Dock 數字(P1),接回不加;埋點 ntf_remind／ntf_unreach／ntf_back", zh.badge === "4" && zh.tracked.join() === "ntf_remind,ntf_unreach,ntf_unreach,ntf_unreach,ntf_back");
  const up = run("zh", [{ type: "halt_remind", payload: { at: T0 } }], ACC(true)), down = run("zh", [{ type: "halt_remind", payload: { at: T0 } }], ACC(false));
  t("remNotify:讀帳類舊暫停的第二句照發的當下選(讀得到／還讀不到)", up.shown[0].body === "從 12/11 11:53 起什麼單都不送，平倉與停損也不執行。統一帳戶當時讀不到，現在正常，按「啟動下單」就恢復。"
    && down.shown[0].body === "從 12/11 11:53 起什麼單都不送，平倉與停損也不執行。現在還是讀不到統一帳戶，要處理部位就直接到統一下單。", JSON.stringify([up.shown, down.shown]));
  const en = run("en", [{ type: "halt_remind", payload: { at: T0 } }, { type: "unreach", payload: { venue: "binance", since: T0 } }, { type: "unreach_back", payload: { venue: "binance" } }]);
  t("remNotify en:句間隔一格、Binance 照寫", en.shown[0].body === "Nothing has gone out since 12/11 11:53, exits and stops included. Open Blave to see why."
    && en.shown[1].title === "This computer: Can't read the Binance account, retrying" && en.shown[2].title === "This computer: Binance account readable again, trading resumed", JSON.stringify(en.shown));
  t("remNotify:視窗在前景時不亮數字(同 P1)", run("zh", [{ type: "unreach", payload: { venue: "okx", since: T0 } }], {}, true).badge === null); }
// 「看過」(renderer trSeenNow／trSeenTick → preload p1Seen → main p1-seen):只在這台電腦的自動下單頁、視窗在前景、這一次的自動暫停／讀不到顯示著,連續 2 秒才報
{ const tr = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const fnOf = (n) => { const i = tr.indexOf("function " + n + "("); let d = 0; for (let k = tr.indexOf("{", tr.indexOf(")", i)); k < tr.length; k++) { if (tr[k] === "{") d++; else if (tr[k] === "}" && --d === 0) return tr.slice(i, k + 1); } throw new Error(n); };
  const W = { focus: true, vis: "visible", timers: [], sent: [], listeners: {} };
  const seenMs = Number((/^const TR_SEEN_MS = (\d+);/m.exec(tr) || [])[1]);
  t("看過:門檻是連續 2 秒(trade.js TR_SEEN_MS;1.9 秒就離開不算,見下面兩條)", seenMs === 2000);
  const p1Min = Number((/^const TR_EX_UNREACH_P1_MIN = (\d+);/m.exec(tr) || [])[1]);
  const ctx = { TR_SEEN_MS: seenMs, TR_EX_UNREACH_P1_MIN: p1Min, trSeenKey: null, trSeenSent: null, trSeenTimer: null, trSeenHooked: false, ENV: { cur: "local" }, TR_BAGS: { local: { open: true, view: "tr", pending: null, st: null } },
    document: { hasFocus: () => W.focus, get visibilityState() { return W.vis; } },
    window: { addEventListener: (ev, f) => { W.listeners[ev] = f; }, blave: { p1Seen: (x) => W.sent.push(x) } },
    setTimeout: (f, ms) => { const x = { f: () => { if (!x.off) f(); }, ms, off: false }; W.timers.push(x); return x; }, clearTimeout: (x) => { if (x) x.off = true; },
    trExecState: (st) => st.__state, trVenueIds: (r) => Object.keys((r && r.venues) || {}), trSpRetryAt: (r) => (r && r.__spRetry != null ? r.__spRetry : null), JSON };
  const vm = require("vm"); vm.createContext(ctx);
  vm.runInContext([fnOf("envAutoHalt"), fnOf("trReadFailRun"), fnOf("trPendAny"), fnOf("trSeenNow"), fnOf("trSeenTick")].join("\n"), ctx);
  const set = (state, report, o) => { ctx.TR_BAGS.local = Object.assign({ open: true, view: "tr", pending: null }, o || {}, { st: { __state: state, report } }); };
  const HR = (source) => ({ venues: { okx: {} }, halt: { halted: true, at: "2026-12-11T03:51:00+00:00", source } });
  const OR = { venues: { okx: {} }, halt: { halted: false }, reconciler: { alive: true, outage: { since: 1765424000, venue: "okx", long: true } } };
  const now = () => vm.runInContext("trSeenNow()", ctx);
  set("halted", HR("reconciler"));
  t("看過:自動暫停顯示著 → { halt: at }", JSON.stringify(now()) === JSON.stringify({ halt: "2026-12-11T03:51:00+00:00" }));
  set("halted", HR("web"));
  t("看過:自己按的暫停不算(那不是要停的提醒)", now() === null);
  set("halted", HR("close_then_unbind"));
  t("看過:平倉後解除連接補寫的 HALT(close_then_unbind)也是自己按的;三份清單同一組", now() === null
    && [["shell", "traytext.js"], ["shell", "schedupdate.js"]].every((f) => /const USER_HALT_SOURCES = \["web", "user", "flatten", "close_then_unbind"\];/.test(fs.readFileSync(path.join(__dirname, "..", ...f), "utf8")))
    && /\["web", "user", "flatten", "close_then_unbind"\]\.indexOf\(h\.source\) < 0/.test(fnOf("envAutoHalt")));
  set("running", OR);
  t("看過:讀不到滿 30 分 → { venue, since }", JSON.stringify(now()) === JSON.stringify({ venue: "okx", since: 1765424000 }));
  set("running", { ...OR, reconciler: { alive: true, outage: { since: 1, venue: "okx", long: false } } });
  t("看過:未滿 30 分(頁首還講執行中)不算", now() === null);
  const nowSec = () => Math.floor(Date.now() / 1000), SPR = (since) => ({ venues: { sinopac: {} }, __spRetry: 123, ...(since == null ? {} : { sinopac_connect: { login_retry: { since, retry_at: 0 } } }) });
  set("running", SPR(null));
  t("看過(R1):永豐重試中、回報沒有起點 → 不回報", now() === null);
  const sp31 = nowSec() - 1860; set("running", SPR(sp31));
  t("看過(R1):永豐滿 30 分 → 帶起點回報(同 worker 發 exchange_unreachable 那個起點)", JSON.stringify(now()) === JSON.stringify({ venue: "sinopac", since: sp31 }) && p1Min === 30);
  set("running", SPR(nowSec() - 600));
  t("看過(R1):永豐頁首已寫重試中、但不滿 30 分 → 不回報(第一則 N3 照發)", now() === null);
  set("halted", HR("reconciler")); ctx.ENV.cur = "cloud";
  t("看過:看的是雲端視角不算(雲端的暫停另有平台通知)", now() === null); ctx.ENV.cur = "local";
  set("halted", HR("reconciler"), { view: "po" });
  t("看過:在策略組合頁、不在自動下單頁不算", now() === null);
  set("halted", HR("reconciler"), { open: false });
  t("看過:自動下單頁沒開不算", now() === null);
  set("halted", HR("reconciler"), { pending: { want: "running" } });
  t("看過:剛按了啟動、過場中不算", now() === null);
  set("halted", { ...HR("reconciler"), error: "build failed" });
  t("看過:這一輪報告 build 失敗不算", now() === null);
  set("halted", HR("reconciler")); W.focus = false;
  t("看過:視窗不在前景不算", now() === null); W.focus = true; W.vis = "hidden";
  t("看過:視窗看不到(縮到 Dock)不算", now() === null); W.vis = "visible";
  // trSeenTick:2 秒後再確認一次才送;同一次只送一次;2 秒內離開就不送
  vm.runInContext("trSeenTick()", ctx);
  t("看過:先排 2 秒,還沒送", W.timers.length === 1 && W.timers[0].ms === 2000 && W.sent.length === 0 && typeof W.listeners.focus === "function" && typeof W.listeners.blur === "function");
  W.timers.shift().f();
  t("看過:2 秒後還是同一件 → 送一次", W.sent.length === 1 && W.sent[0].halt === "2026-12-11T03:51:00+00:00");
  vm.runInContext("trSeenKey = null; trSeenTick()", ctx);
  t("看過:同一次不重送", W.timers.length === 0 && W.sent.length === 1);
  set("running", OR); vm.runInContext("trSeenTick()", ctx); set("running", { venues: { okx: {} }, halt: { halted: false }, reconciler: { alive: true } }); W.timers.shift().f();
  t("看過:2 秒內讀到了(那一件不在了)→ 不送", W.sent.length === 1);
  // 1.9 秒就離開:計時器到點時再看一次已經不在 → 不送(門檻本身由上面 TR_SEEN_MS 釘住、計時器排的就是它)
  set("halted", { ...HR("reconciler"), halt: { halted: true, at: "2026-12-12T00:00:00+00:00", source: "reconciler" } }); vm.runInContext("trSeenTick()", ctx);
  const tm1 = W.timers.shift(); W.focus = false; vm.runInContext("trSeenTick()", ctx); W.focus = true; tm1.f();
  t("看過:計時器排的是 TR_SEEN_MS;不到 2 秒就切走(1.9 秒)→ 不送", tm1.ms === seenMs && W.sent.length === 1);
  // 稽核 M1:同一個 key 的下一段(永豐沒有起點時 key 永遠是 {venue:"sinopac"})、離開之後再回來都要送得出去
  W.timers.length = 0; W.sent.length = 0; vm.runInContext("trSeenKey = null; trSeenSent = null", ctx);
  const SP = SPR(nowSec() - 2000), OK = { venues: { sinopac: {} } };
  const look = () => { vm.runInContext("trSeenTick()", ctx); const x = W.timers.shift(); if (x) x.f(); };
  set("running", SP); look();
  set("running", OK); vm.runInContext("trSeenTick()", ctx);
  set("running", SP); look();
  t("看過(稽核 M1):同一個 key 離開再回來一樣送得出去(那一件不在時清掉 trSeenSent)", W.sent.length === 2 && W.sent.every((x) => x.venue === "sinopac"));
  set("running", OK); vm.runInContext("trSeenTick()", ctx); const SP2 = SPR(nowSec() - 1900); set("running", SP2); look();
  t("看過:下一段斷線(起點不同)送得出去", W.sent.length === 3 && W.sent[2].since === SP2.sinopac_connect.login_retry.since);
  set("running", SP2); look();
  t("看過:同一段還在、沒離開 → 不重送", W.sent.length === 3);
  const mainSrc = src;
  t("p1-seen:主行程只收自家頁面、只取認得的欄位(halt 或 venue＋since,字串 ≤64)", /ipcMain\.on\("p1-seen", \(e, x\) => \{\n\s*if \(!fromOurPage\(e\) \|\| !x \|\| typeof x !== "object"\) return;/.test(mainSrc)
    && /const pick = \(v\) => \(typeof v === "number" \|\| \(typeof v === "string" && v\.length <= 64\) \? v : null\);/.test(mainSrc)
    && /p1Seen: \(x\) => ipcRenderer\.send\("p1-seen", x && typeof x === "object" \? \{ halt: x\.halt, venue: x\.venue, since: x\.since \} : null\)/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "preload.js"), "utf8"))
    && /\n  trSeenTick\(\);\n/.test(tr)); }
console.log(red ? red + " 紅" : "ALL PASS"); process.exit(red ? 1 : 0);
