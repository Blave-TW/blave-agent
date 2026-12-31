// shell/daemon.js 的權益紀錄:每個帳戶各自一條、哪裡該斷、當日損益怎麼算(spec equity-account-swap、equity-per-account)。
// 真的 createDaemonHost 配假的狀態檔與紀錄檔,不起下單機、不連網路。跑法:node tests/check_shell_equity.js
const fs = require("fs"), os = require("os"), path = require("path"), { EventEmitter } = require("events");
const { createDaemonHost } = require("../shell/daemon.js");
let red = 0; const J = JSON.stringify, ok = (name, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || got === undefined ? "" : "  " + J(got))); if (!c) red++; };
const BASE = fs.mkdtempSync(path.join(os.tmpdir(), "blave-equity-")), WS = path.join(BASE, "workspace"), ST = path.join(WS, "state");
fs.mkdirSync(ST, { recursive: true });
const HIST = path.join(ST, "equity_history.jsonl"), REP = path.join(ST, "local_status.json"), sec = () => Math.floor(Date.now() / 1000), now = sec();
const spawnFn = () => { const c = new EventEmitter(); c.stdin = new EventEmitter(); c.stdin.write = () => true; c.stdin.end = () => {};
  c.stderr = new EventEmitter(); c.kill = () => { setTimeout(() => c.emit("exit", 0, null), 5); return true; }; return c; };
const boot = () => { const h = createDaemonHost({ python: "python3", script: "/nonexistent", base: BASE, workspace: WS, env: {}, spawnFn }); h.start(); return h; };
const on = { credentials: true, account: true }, half = { credentials: true, account: false };
const acct = (equity, o) => ({ ok: true, equity, currency: "USDT", ...(o || {}) });
// 一份回報:accts = { 帳戶 id: 讀到的 };加開的帳戶(__aN)與兩個以上才有清單,同 portfolio_reporter.trade_accounts
const report = (accts, o) => { const ids = Object.keys(accts), many = ids.length > 1 || ids.some((i) => /__a/.test(i));
  fs.writeFileSync(REP, J({ venues: Object.fromEntries(ids.map((i) => [i, /__a/.test(i) ? half : on])), ...(many ? { trade_accounts: ids.map((id) => ({ id, bound: true })) } : {}),
    daemon: { heartbeat_at: Date.now() / 1000 }, account: { read_at: sec(), venues: accts }, ...(o || {}) })); };
const seed = (rows) => fs.writeFileSync(HIST, rows.map((r) => J(r) + "\n").join(""));
const rows = () => fs.readFileSync(HIST, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
const pt = (venue, ago, equity, o) => ({ ts: now - ago, venue, equity, basis: "equity", currency: "USDT", ...(o || {}) });
const RECENT = Math.min(3, now % 3600);   // 幾秒前、還在這個整點裡
const eqs = (e) => e.curve.map((r) => r.equity);
let host = boot();

// ── 1. 同一個帳戶 id 換了交易所帳戶(account_since) ──
{ const S = now - 90, A = [pt("okx", 7200, 10000), pt("okx", 60, 10000)];
  seed(A); report({ okx: acct(30000, { account_since: S }) });
  let e = host.equity({ days: "all" });
  ok("1 剛換、還沒有新的點:曲線是空的、沒有當日損益與起算點,不是接上去 +20,000", !e.curve.length && e.today === null && e.baseline_ts === null && e.total === 0 && e.now && e.now.equity === 30000, e);
  host._eqTick(); host._eqTick();
  ok("1 同一小時照記新帳戶的第一點,只記一筆,帶 account_since", rows().length === 3 && rows()[2].account_since === S && rows()[2].equity === 30000, rows());
  report({ okx: acct(30100, { account_since: S }) }); e = host.equity({ days: "all" });
  ok("1 之後只有新帳戶的點,當日損益不含差額", J(eqs(e)) === "[30000]" && e.today.pnl === 100, e);
  for (const o of [{ account_since: null }, {}]) { report({ okx: acct(30100, o) }); e = host.equity({ days: "all" }); host._eqTick();
    ok(`1 回報 ${J(o)}(記憶檔不見、那一輪讀不到):沿用最後一點的,不跳回舊帳戶`, J(eqs(e)) === "[30000]" && rows().length === 3, [e, rows()]); }
  seed(A); report({ okx: acct(10010, { account_since: null }) }); e = host.equity({ days: "all" }); host._eqTick();
  ok("1 沒換過:舊檔的點全部都在,寫進檔案的列沒有多欄位", J(eqs(e)) === "[10000,10000]" && rows().every((r) => !("account_since" in r)), [e, rows()]);
  report({ okx: { ok: false, account_since: S } }); e = host.equity({ days: "all" });
  ok("1 換了之後那一輪讀失敗:也不畫舊帳戶的線", !e.curve.length, e);
  // 檔尾是別的帳戶:沿用與去重都看自己的最後一點
  seed([pt("okx", 7200, 500), pt("okx", RECENT, 30000, { account_since: S }), pt("binance__a2", 0, 7)]); report({ okx: acct(30000, { account_since: null }) }); host._eqTick();
  ok("1 跟同一個帳戶的最後一點比,不是檔案最後一列", rows().length === 3, rows()); }

// ── 2. 每個連著的帳戶各記一條 ──
const three = (o) => report({ binance: acct(100), president: acct(50000, { currency: "TWD" }), binance__a2: acct(7), ...(o || {}) });
const last = () => rows()[rows().length - 1];
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
/* 假的下單機:把 in/ 的指令收走、回 ok。fn 在回覆之前跑(回報比回覆先換的情形) */
const send = async (cmd, args, before) => { const inDir = path.join(ST, "local_cmd", "in"), ackDir = path.join(ST, "local_cmd", "ack");
  const p = host.send(cmd, args, { timeoutMs: 5000 });
  for (let i = 0; i < 100; i++) { const f = fs.existsSync(inDir) ? fs.readdirSync(inDir).filter((x) => x.endsWith(".json")) : [];
    if (f.length) { if (before) before(); f.forEach((x) => { const id = path.basename(x, ".json"); fs.unlinkSync(path.join(inDir, x));
      fs.mkdirSync(ackDir, { recursive: true }); fs.writeFileSync(path.join(ackDir, id + ".json"), J({ id, ok: true, result: cmd === "close_then_unbind" ? "close_then_unbind=started" : "removed" })); }); break; }
    await wait(20); }
  return p; };
(async () => {
  seed([]); three(); host._eqTick(); host._eqTick();
  ok("2 三個帳戶:同一小時各一列,各記自己的幣", J(rows().map((r) => [r.venue, r.equity, r.currency])) === J([["binance", 100, "USDT"], ["president", 50000, "TWD"], ["binance__a2", 7, "USDT"]]), rows());
  await host.stop(); host = boot(); host._eqTick(); await host.stop(); host = boot(); host._eqTick();
  ok("2 重開兩次:每個帳戶看自己的最後一列,都不重複記", rows().length === 3, rows());
  seed([]); three({ president: { ok: false }, binance__a2: acct(7, { accounts: { futures: 7 }, accounts_partial: true }) }); host._eqTick();
  ok("2 一個讀失敗、一個錢包沒讀齊:只有它們不記", J(rows().map((r) => r.venue)) === J(["binance"]), rows());

  const H = () => [pt("binance", 7200, 100), pt("binance__a2", 7200, 7), pt("president", 7200, 50000), pt("binance", 3600, 101), pt("binance__a2", 3600, 8), pt("president", 3600, 50001)];
  const at = (id) => { report({ [id]: acct(1) }); return eqs(host.equity({ days: "all" })); };
  seed(H()); three(); const r1 = await send("credentials_remove", { account: "binance__a2" });
  ok("2 解除加開的那一個:只切它,別的曲線不動", r1.ok && last().venue === "binance__a2" && last().reset === true && J([at("binance"), at("binance__a2"), at("president")]) === J([[100, 101], [], [50000, 50001]]), rows());
  seed(H()); three(); await send("credentials_remove", { account: "binance" }, () => report({ president: acct(1), binance__a2: acct(1) }));
  ok("2 解除畫面上的那一個(回報比回覆先換):一樣只切它", last().venue === "binance" && J(at("president")) === J([50000, 50001]) && !at("binance").length, rows());
  // 解除那一刻的回報讀不到:看上一份讀得到的,不能當成一個都不剩
  seed(H()); three(); host.status(); fs.writeFileSync(REP, J({ venues: {}, venues_unread: true, daemon: { heartbeat_at: Date.now() / 1000 } }));
  await send("credentials_remove", { account: "binance__a2" });
  ok("2 解除 B 時回報是 venues_unread:A 的曲線不變", last().venue === "binance__a2" && J(at("binance")) === J([100, 101]), rows());
  await host.stop(); host = boot(); seed(H()); fs.writeFileSync(REP, J({ venues: {}, venues_unread: true, daemon: { heartbeat_at: Date.now() / 1000 } }));
  await send("credentials_remove", { account: "binance__a2" });
  ok("2 從來沒讀到過:只切那一個", last().venue === "binance__a2" && J(at("binance")) === J([100, 101]), rows());
  // 連續解除兩個、回報都還沒更新
  seed([pt("binance", 9000, 1), ...H().filter((r) => r.venue !== "president")]); report({ binance: acct(1), binance__a2: acct(1) });
  await send("credentials_remove", { account: "binance__a2" }); await send("credentials_remove", { account: "binance" });
  ok("2 連續解除兩個、回報還沒更新:第二個知道一個都不剩,全部切掉", last().reset === true && !("venue" in last()), rows());
  // Binance A → 直接改連模擬(不寫 reset)→ 解除模擬 → 連 Binance B
  seed([pt("binance", 9000, 100), pt("paper", 5000, 10000)]); report({ paper: acct(10000) }); await send("credentials_remove", { env: ["PAPER_API_KEY"] });
  ok("2 只接一個帳戶的解除:全部切掉,更早那一家的點不跟之後的 Binance B 接成一條", !("venue" in last()) && !at("binance").length, rows());
  // 平倉並解除:真的不見了才切
  seed(H()); three(); await send("close_then_unbind", { account: "president" }); host.status(); const waiting = rows().length;
  report({ binance: acct(1), binance__a2: acct(1) }); host.status();
  ok("2 平倉並解除:平倉中不切,回報裡不見了才切它", waiting === 6 && last().venue === "president" && rows().length === 7, rows());
  // 剛解除、讀數還是解除之前的那一份
  seed([pt("binance", 9000, 100)]); report({ binance: acct(100) }); await send("credentials_remove", { env: ["BINANCE_API_KEY"] });
  host._eqTick(); const held = rows().length; report({ binance: acct(550) }, { account: { read_at: sec() + 2, venues: { binance: acct(550) } } }); host._eqTick();
  ok("2 剛解除的那一輪不記解除前的讀數,新的讀數才記", held === 2 && rows().length === 3 && last().equity === 550, rows());
  // 不知道記哪一個
  const pick = (rs, r) => { seed(rs); fs.writeFileSync(REP, J(r || { venues: {}, venues_unread: true })); return eqs(host.equity({ days: "all" })); };
  ok("2 不知道記哪一個:照同一個順序挑,不隨檔案最後一列換人", J(pick(H())) === J([100, 101]), pick(H()));
  ok("2 …檔裡有更早就換掉的 Binance、現在是 OKX:還是 OKX", J(pick([pt("binance", 90000, 1), pt("okx", 7200, 550), pt("okx", 3600, 551)])) === J([550, 551]));
  // 快取:跟不用快取的一樣
  seed(H()); three(); const reads = []; const real = fs.readFileSync; fs.readFileSync = (f, ...a) => { if (f === HIST) reads.push(1); return real(f, ...a); };
  host.equity({ days: "all" }); host.equity({ days: "all" }); host._eqTick(); const n = reads.length, seen = eqs(host.equity({ days: "all" }));
  ok("2 檔案沒變只讀一次;自己寫一筆馬上看得到、也不重讀", n === 1 && reads.length === 1 && J(seen) === J([100, 101, 100]), [n, reads.length, seen]);
  fs.appendFileSync(HIST, J(pt("binance", 0, 102)) + "\n"); const other = eqs(host.equity({ days: "all" })); seed(H().slice(0, 1)); const cut = eqs(host.equity({ days: "all" })); fs.unlinkSync(HIST); const none = eqs(host.equity({ days: "all" }));
  ok("2 別的程式加一筆、截短、刪掉:下一次就照新的", J([other, cut, none]) === J([[100, 101, 100, 102], [100], []]), [other, cut, none]);
  seed(H()); host.equity({ days: "all" }); fs.chmodSync(HIST, 0o400); host._eqTick(); fs.chmodSync(HIST, 0o600);
  ok("2 寫不進去的那一筆不留在記憶體", process.getuid && process.getuid() === 0 || (rows().length === 6 && J(eqs(host.equity({ days: "all" }))) === J([100, 101])), rows());
  fs.readFileSync = real;

  // ── 3. 當日損益扣掉出入金(跟 api agent_overview.venue_anomalies、_period_pnl 同一套) ──
  const { dayPnl } = require("../shell/daemon.js");
  const P = (...v) => v.map((x, i) => ({ ts: 1000 + i * 3600, equity: x, currency: "USDT" })), F = (ts, amount, o) => ({ ts, direction: "in", currency: "USDT", amount, ...(o || {}) });
  const N = (ts, equity, o) => ({ ts, equity, currency: "USDT", ...(o || {}) });
  ok("3 OKX 10,000 入金 5,000、賺 30:紀錄拉到之前是 null,拉到之後 +30", dayPnl("okx", P(10000), N(2000, 15030), []) === null && dayPnl("okx", P(10000), N(2000, 15030), [F(1500, 5000)]) === 30);
  ok("3 出金同理;加開的帳戶照它的交易所", dayPnl("okx__a2", P(10000), N(2000, 4980), [F(1500, 5000, { direction: "out" })]) === -20);
  ok("3 落在哪一步就在那一步扣:前一筆的時間不含、後一筆的含", dayPnl("okx", P(10000, 15000), N(5000, 15010), [F(4600, 5000)]) === 10 && dayPnl("okx", P(10000, 15000), N(5000, 15010), [F(1000, 5000)]) === null);
  ok("3 落在錯的那一步:兩步都解釋不了", dayPnl("okx", P(10000, 10000), N(5000, 15000), [F(2000, 5000)]) === null);
  ok("3 Bybit、期貨商不扣:入金 5,000 是 null,低於門檻的 400 照舊 +400", dayPnl("bybit", P(10000), N(2000, 15000), [F(1500, 5000)]) === null && dayPnl("bybit", P(10000), N(2000, 10400), [F(1500, 400)]) === 400);
  ok("3 入金 BTC:null,不論大小;USDC 進 USDT 帳戶 1:1", dayPnl("binance", P(10000), N(2000, 10010), [F(1500, 0.0001, { currency: "BTC" })]) === null && dayPnl("binance", P(10000), N(2000, 11000), [F(1500, 1000, { currency: "USDC" })]) === 0);
  ok("3 起點以前的入金不扣", dayPnl("okx", P(10000), N(2000, 10030), [F(900, 5000)]) === 30);
  ok("3 門檻:剛好 10%、剛好 500 照給,超過才是 null", dayPnl("bybit", P(10000), N(2000, 11000), []) === 1000 && dayPnl("bybit", P(10000), N(2000, 11000.5), []) === null && dayPnl("bybit", P(400), N(2000, 900), []) === 500 && dayPnl("bybit", P(400), N(2000, 901), []) === null);
  ok("3 計價幣換了:null", dayPnl("okx", P(10000), N(2000, 10000, { currency: "USDC" }), []) === null);
  ok("3 模擬帳戶不套門檻:大賺大賠照給", dayPnl("paper", P(10000), N(2000, 15000), undefined) === 5000 && dayPnl("paper__a2", P(10000), N(2000, 1000), undefined) === -9000);
  ok("3 沒有出入金欄位(舊 lib):照扣完之前的規則", dayPnl("okx", P(10000), N(2000, 10030), undefined) === 30);
  { const t0 = now - RECENT; seed([{ ts: t0, venue: "okx", equity: 10000, basis: "equity", currency: "USDT" }]);
    report({ okx: acct(15030, { flows: [F(now, 5000)] }) }, { account: { read_at: now + 1, venues: { okx: acct(15030, { flows: [F(now, 5000)] }) } } });
    const e = host.equity({ days: "all" }); ok("3 equity() 用讀到的 flows:+30,起點照舊", RECENT === 0 || (e.today && e.today.pnl === 30 && e.today.start_equity === 10000), e.today); }

// ── 4. 指定帳戶、每個帳戶的當日損益(spec equity-per-account §3.3) ──
{ const t0 = now - RECENT, at = (venue, equity, o) => ({ ts: t0, venue, equity, basis: "equity", currency: "USDT", ...(o || {}) });
  seed([at("binance", 100), at("okx__a2", 500, { currency: "TWD" })]); report({ binance: acct(103), okx__a2: acct(490, { currency: "TWD" }), okx__a3: { ok: false } });
  const e = host.equity({ days: "all" }), a = host.equity({ days: "all", account: "binance" }), b = host.equity({ days: "all", account: "okx__a2" }), c = host.equity({ days: "all", account: "okx__a3" });
  ok("4 指定帳戶:各自的曲線、幣別、當日損益", a.venue === "binance" && J(eqs(a)) === "[100]" && a.today.pnl === 3 && b.venue === "okx__a2" && J(eqs(b)) === "[500]" && b.currency === "TWD" && b.today.pnl === -10, [a, b]);
  ok("4 清單上、還沒有紀錄的:是它自己的空的,不是別人的", c.venue === "okx__a3" && !c.curve.length && c.today === null && c.total === 0, c);
  for (const [name, id] of [["不在清單上", "bybit"], ["空字串", ""], ["原型上的名字", "constructor"]]) { const x = host.equity({ days: "all", account: id }); ok("4 指定的帳戶" + name + ":空的,不退回原本那一個", x.venue === null && !x.curve.length && x.today === null && x.now === null && x.total === 0 && x.baseline_ts === null, x); }
  ok("4 沒指定:照舊是原本那一個,多一份每個帳戶的當日損益,算不出來是 null", J({ ...e, accounts: 0 }) === J({ ...a, accounts: 0 }) && J(e.accounts.map((x) => [x.id, x.currency, x.today && x.today.pnl, x.total])) === J([["binance", "USDT", 3, 1], ["okx__a2", "TWD", -10, 1], ["okx__a3", null, null, 0]]) && !("accounts" in a), e.accounts);
  report({ binance: acct(103) }); const s1 = host.equity({ days: "all" }), s2 = host.equity({ days: "all", account: "binance" }), s3 = host.equity({ days: "all", account: "okx__a2" });
  ok("4 只接一個帳戶:沒有 accounts;指定它是它,指定解除了的是空的", !("accounts" in s1) && J(s1) === J(s2) && s3.venue === null && !s3.curve.length, [s1, s3]);
  fs.unlinkSync(REP); const n = host.equity({ days: "all", account: "binance" }); ok("4 還沒有狀態檔:認不得,空的", n.venue === null && !n.curve.length, n); }

fs.rmSync(BASE, { recursive: true, force: true });
console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
