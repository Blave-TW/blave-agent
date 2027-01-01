/* 一次只啟動一個帳戶,從畫面送的指令一路跑到交易所(真錢路徑;spec multi-acct-start-one §11):真的 shell/daemon.js 簽章送出 →
   真的 runtime/local_daemon.py、command_listener → 每個帳戶一支真的 manager/reconciler.py(當掉由 daemon 補起)→ 假的交易所。
   三個帳戶:binance、okx__a2、永豐 sinopac__a3(世界在 tests/_accounts_world.py;永豐走真的 worker)。每一步看三個帳戶各收到幾張單。
   指令的形狀 = renderer/trade.js trSaveStart(整台停著帶 alone、自己一個停著不帶),由 check_shell_acct_start_one.js 釘住畫面那一段。
   第四個世界的永豐是這台原本的帳戶(sinopac),另外兩個是加開的。約 9 分鐘。不開視窗、不連網。跑法:node tests/check_shell_start_one_chain.js */
const fs = require("fs"), os = require("os"), path = require("path"), { execFileSync } = require("child_process");
const { createDaemonHost } = require("../shell/daemon.js");
const ROOT = path.join(__dirname, "..");
// 真的 runtime 與對帳器要這幾個套件:這棵樹的 .venv → worktree 的話主目錄的 .venv → python3
const venvOf = (dir) => path.join(dir, ".venv", "bin", "python"), main = () => path.dirname(execFileSync("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], { cwd: ROOT, encoding: "utf8" }).trim());
const has = (py) => { try { execFileSync(py, ["-c", "import pandas, dotenv, cryptography, requests"], { stdio: "ignore" }); return true; } catch (_) { return false; } };
const PY = [() => process.env.BLAVE_TEST_PYTHON, () => venvOf(ROOT), () => venvOf(main()), () => "python3"].map((f) => { try { return f(); } catch (_) { return null; } }).find((py) => py && has(py));
if (!PY) { console.log("FAIL  找不到裝了 pandas、python-dotenv、cryptography、requests 的 Python(設 BLAVE_TEST_PYTHON)"); process.exit(1); }
const A = "binance", X = "okx__a2", S = "sinopac__a3", THREE = [A, X, S];
let red = 0;
let now = () => "";   // 每一格三個帳戶各收到幾張
const ok = (name, good, info) => { console.log((good ? "PASS  " : "FAIL  ") + name + now() + (good || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!good) red++; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(pred, s) { for (const end = Date.now() + s * 1000; Date.now() < end; await sleep(300)) { try { if (pred()) return true; } catch (_) { /* 還沒寫出來 */ } } return false; }
const ROUNDS = 25000;   // 對帳 5 秒一輪:多看四輪以上

const worlds = [];
function world(ids = THREE) {
  const KEYS = { K1: 0, K2: 1, K3: 2 }, [A, X, S] = ids;
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "start-chain-"));
  const w = JSON.parse(execFileSync(PY, [path.join(__dirname, "_accounts_world.py"), base, ...ids], { encoding: "utf8" }).trim().split("\n").pop()), ws = w.workspace, log = [];
  const host = createDaemonHost({ python: w.python, script: w.script, base, workspace: ws, log: (m) => log.push(m), env: { PATH: w.path, HOME: base } });
  const rep = () => host.status().report || {}, acct = (id) => (rep().trade_accounts || []).find((a) => a.id === id) || {};
  const orders = () => { let t = ""; try { t = fs.readFileSync(path.join(ws, "state", "exchange_orders.jsonl"), "utf8"); } catch (_) { /* 一張都沒有 */ } return t.split("\n").filter(Boolean).map(JSON.parse); };
  const sent = () => { const n = [0, 0, 0]; orders().forEach((o) => { n[KEYS[o.key]]++; }); return n; };
  const it = {
    base, ws, host, rep, orders, sent, log,
    // 開 app:起 daemon、交出永豐的帳密(= shell/sinopac_local.js resend),等永豐的 worker 讀完帳
    open: async () => {
      host.start();
      if (!await until(() => host.status().alive, 30)) return false;
      const r = await host.send("sinopac_local", { op: "secrets", sealed: host.sealSinopac(w.sinopac) }, { trusted: true });
      return r.ok && await until(() => JSON.parse(fs.readFileSync(path.join(ws, "state", "sinopac_account.json"), "utf8")).ok === true, 90);
    },
    // 金額用美元、台指期用口;每次都是三個帳戶那一整份(畫面送的就是整份)
    save: (x) => host.send("amounts", { allocations: { btc: { [A]: 300, [X]: x }, tx: { [S]: 1 } } }),
    signal: (dir) => { for (const [n, s] of [["btc", "BTCUSDT"], ["tx", "TMF"]]) fs.writeFileSync(path.join(ws, "strategies", n, "state.json"), JSON.stringify({ symbol: s, position: dir })); },
    running: () => [A, X, S].map((id) => !!(((rep().daemon || {}).reconcilers || {})[id] || {}).running),
    pid: (id) => ((rep().daemon || {}).reconcilers || {})[id].pid,
    settled: async (want, s = 90) => { const hit = await until(() => JSON.stringify(sent()) === JSON.stringify(want), s); await sleep(ROUNDS); return hit && JSON.stringify(sent()) === JSON.stringify(want); },
    why: () => { const tail = (f) => { try { return fs.readFileSync(path.join(ws, "state", f), "utf8").slice(-1500); } catch (_) { return null; } };
      return { sent: sent(), orders: orders(), running: it.running(), halts: [A, X, S].map((id) => acct(id).halt), halt: rep().halt, log: log.slice(-5), rec: tail("reconciler.log") }; },
  };
  now = () => "  [" + [A, X, S].map((id, i) => id + " " + sent()[i]).join("、") + "]";
  worlds.push(it); return it;
}
// 按一個帳戶的〔啟動下單〕:整台停著帶 alone,主機自己起程式;不帶 alone 而那一支沒在跑,畫面再補一則只起它的 restart_reconciler
async function one(w, id) {
  const alone = !!(w.rep().halt || {}).halted || !w.running().some(Boolean), up = w.running()[THREE.indexOf(id)];
  const r = await w.host.send("resume", Object.assign({ accounts: [id] }, alone ? { alone: true } : {}));
  return Object.assign(!alone && r.ok && !up ? await w.host.send("restart_reconciler", { account: id }) : r, { alone });
}

(async () => {
  { // 一、整台暫停,三支程式都在跑
    const w = world(); ok("一:起得來,永豐讀得到帳", await w.open(), w.why());
    const halt = await w.host.send("halt", { reason: "paused by hand" }), amt = await w.save(200), up = await w.host.send("restart_reconciler", {});
    const ran = await until(() => w.running().every(Boolean), 40); await sleep(ROUNDS);
    ok("一:整台暫停、三支程式都在跑:一張都沒有", halt.ok && amt.ok && up.ok && ran && w.sent().join() === "0,0,0", [halt, amt, up, w.why()]);
    ok("一:主機說它收得了只啟動一個", (w.rep().caps || {}).start_one >= 1, w.rep().caps);

    let r = await one(w, X);
    ok("一:只啟動 " + X + ":它一張,另外兩個沒有", r.ok && r.alone && await w.settled([0, 1, 0]), [r, w.why()]);

    const was = w.pid(A); process.kill(was, "SIGKILL");
    ok("一:" + A + " 的程式當掉,自己補起來:還是停著,沒有新的單", await until(() => w.pid(A) && w.pid(A) !== was && w.running()[0], 60) && await w.settled([0, 1, 0]), w.why());

    r = await w.host.send("halt", { reason: "paused by hand", account: X }); w.signal(-1); await sleep(ROUNDS);
    ok("一:再停 " + X + "、訊號翻了:三個都沒有新的單", r.ok && w.sent().join() === "0,1,0", [r, w.why()]);

    r = await one(w, S);
    ok("一:單獨啟動永豐:它一張(空 1 口),另外兩個沒有", r.ok && await w.settled([0, 1, 1]) && w.orders().filter((o) => o.key === "K3").every((o) => o.qty === -1 && /^TMF/.test(o.sym)), [r, w.why()]);

    r = await one(w, A);
    ok("一:再單獨啟動 " + A + ":它一張,永豐不多送," + X + " 還停著", r.ok && await w.settled([1, 1, 1]), [r, w.why()]);
    await w.host.stop();
  }
  { // 二、重開 app(程式都沒在跑):先單獨啟動永豐,再存金額接著啟動加密帳戶
    const w = world(); ok("二:起得來", await w.open() && (await w.save(200)).ok, w.why());
    await sleep(ROUNDS); ok("二:重開後沒按啟動:一張都沒有,程式沒在跑", w.sent().join() === "0,0,0" && !w.running().some(Boolean), w.why());
    let r = await one(w, S);
    ok("二:只啟動永豐:它一張,兩個加密帳戶沒有", r.ok && r.alone && await w.settled([0, 0, 1], 120), [r, w.why()]);

    const amt = await w.save(600); r = await one(w, X);
    const mine = () => w.orders().filter((o) => o.key === "K2");
    ok("二:存金額接著啟動 " + X + ":只有它送,張數照新金額(600 / 100)", amt.ok && r.ok && !r.alone && await w.settled([0, 1, 1]) && Math.abs(mine()[0].qty - 6) < 1e-9, [amt, r, w.why()]);
    await w.host.stop();
  }
  { // 三、舊畫面:整台一起啟動照收
    const w = world(); ok("三:起得來", await w.open() && (await w.host.send("halt", { reason: "paused by hand" })).ok && (await w.save(200)).ok, w.why());
    const r = await w.host.send("resume", {}), up = await w.host.send("restart_reconciler", {});
    ok("三:舊指令(整台啟動):三個帳戶各一張", r.ok && up.ok && await w.settled([1, 1, 1], 120), [r, up, w.why()]);
    await w.host.stop();
  }
  { // 四、帳戶清單讀不到,永豐是這台原本的帳戶:訊號的單照送,它自己暫停就不送
    const w = world(["binance__a2", "okx__a3", "sinopac"]); ok("四:起得來", await w.open() && (await w.save(200)).ok, w.why());
    const r = await w.host.send("resume", {}), up = await w.host.send("restart_reconciler", {});
    ok("四:整台啟動:三個帳戶各一張", r.ok && up.ok && await w.settled([1, 1, 1], 120), [r, up, w.why()]);
    fs.writeFileSync(path.join(w.ws, "manager", "accounts.json"), '{"accounts": '); w.signal(0);
    ok("四:清單讀不到、訊號要平倉:三個都平掉", await w.settled([2, 2, 2], 120) && w.orders().filter((o) => o.key === "K3").reduce((n, o) => n + o.qty, 0) === 0, w.why());
    w.signal(1); ok("四:訊號又要買:三個都買", await w.settled([3, 3, 3], 120), w.why());
    const halt = await w.host.send("halt", { reason: "paused by hand", account: "sinopac" }); w.signal(0);
    ok("四:只暫停永豐、訊號要平倉:另外兩個平掉,永豐不送", halt.ok && await w.settled([4, 4, 3], 120), [halt, w.why()]);
    await w.host.stop();
  }
})().catch((e) => ok("跑完沒有例外", false, String(e && e.stack))).then(async () => {
  for (const w of worlds) { await w.host.stop(); if (!process.env.KEEP_WORLD) fs.rmSync(w.base, { recursive: true, force: true, maxRetries: 5 }); else console.log(w.base); }
  console.log(red ? `\n${red} 個沒過` : "\n全過"); process.exit(red ? 1 : 0);
});
