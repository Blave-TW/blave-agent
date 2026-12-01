// shell/daemon.js:daemon 以 exit 3(另一支還握著 workspace 的鎖)退出時的退讓重試。假的 spawn,不起 python、不碰 ~/Blave。
// 跑法:node tests/check_shell_daemon_lock.js
const fs = require("fs"), os = require("os"), path = require("path");
const { EventEmitter } = require("events");
const { createDaemonHost } = require("../shell/daemon.js");
const BASE = fs.mkdtempSync(path.join(os.tmpdir(), "blave-dl-"));
let red = 0;
const t = (name, ok, d) => { console.log((ok ? "PASS  " : "FAIL  ") + name + (ok || d === undefined ? "" : "  " + JSON.stringify(d))); if (!ok) red++; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* codes[i] = 第 i 次 spawn 出來的假 daemon 幾毫秒後以什麼 code 退出;null = 一直活著。
   假 child 沒有 kill 以外的能力:宿主要是去殺「持鎖的行程」,這裡也看不到——那一條由下面的原始碼檢查守。 */
function fakeHost(name, codes, opts = {}) {
  const ws = path.join(BASE, name); fs.mkdirSync(ws, { recursive: true });
  const spawned = [];
  const spawnFn = () => {
    const c = new EventEmitter(); c.stdin = new EventEmitter(); c.stdin.write = () => true; c.stdin.end = () => {};
    c.stderr = new EventEmitter(); c.kill = () => { setTimeout(() => c.emit("exit", 0, null), 5); return true; };
    const code = codes[spawned.length]; spawned.push(Date.now());
    if (code !== null && code !== undefined) setTimeout(() => c.emit("exit", code, null), 10);
    return c;
  };
  const host = createDaemonHost({ python: "x", script: "x.py", base: BASE, workspace: ws, env: {}, spawnFn,
    lockRetryMs: [40, 80, 120], lockSettleMs: 100, ...opts });
  return { host, spawned };
}

(async () => {
  // 鎖被占 → 依序重試 → 第三次拿到
  const a = fakeHost("a", [3, 3, null]);
  a.host.start(); await sleep(25);
  let st = a.host.status();
  t("exit 3:不算在跑、lockRetry 標出第 1/3 次與下一次嘗試的時間", !st.running && st.lastExit.code === 3 && st.lockRetry
    && st.lockRetry.attempt === 1 && st.lockRetry.max === 3 && st.lockRetry.nextAt > Date.now());
  await sleep(60); st = a.host.status();
  t("第二次還是 3 → 第 2/3 次", a.spawned.length === 2 && st.lockRetry && st.lockRetry.attempt === 2);
  await sleep(100); st = a.host.status();
  t("第三次起來了:剛起來的頭一段仍標 lockRetry(nextAt:null),畫面不閃回「正常」", a.spawned.length === 3 && st.running && st.lockRetry && st.lockRetry.nextAt === null);
  await sleep(120); st = a.host.status();
  t("撐過 settle → lockRetry 回 null、在跑", st.running && st.lockRetry === null && a.spawned.length === 3);
  const gaps = a.spawned.slice(1).map((x, i) => x - a.spawned[i]);
  t("間隔照表遞增(40 → 80)", gaps[0] >= 40 && gaps[1] >= 80 && gaps[1] > gaps[0]);
  await a.host.stop();

  // 重試用完 → 落到原本的失敗狀態,不再試
  const b = fakeHost("b", [3, 3, 3, 3, 3]);
  b.host.start(); await sleep(400);
  st = b.host.status();
  t("重試用完:共 spawn 1+3 次就停、lockRetry 是 null、lastExit.code 仍是 3", b.spawned.length === 4 && !st.running && st.lockRetry === null && st.lastExit.code === 3);

  // 非 3 不走這條
  const c = fakeHost("c", [2]);
  c.host.start(); await sleep(200);
  st = c.host.status();
  t("exit 2:不重試、沒有 lockRetry", c.spawned.length === 1 && st.lockRetry === null && st.lastExit.code === 2 && st.restarts === 0);
  const d = fakeHost("d", [1, null]);
  d.host.start(); await sleep(60);
  st = d.host.status();
  t("exit 1:走原本的當機重啟(restarts),不標 lockRetry", st.lockRetry === null && st.restarts === 1 && d.spawned.length === 1);
  await d.host.stop();

  // 等鎖期間 app 要關:stop() 之後不能再冒出一支 daemon
  const e = fakeHost("e", [3, null]);
  e.host.start(); await sleep(25);
  await e.host.stop(); await sleep(80);
  t("等鎖期間 stop():重試取消,不再 spawn", e.spawned.length === 1 && !e.host.isRunning() && e.host.status().lockRetry === null);

  // 等鎖期間有人又叫了一次 start()(引擎裝完與開場各叫一次):舊的重試 timer 要清掉,不然 stop() 清不到它,之後還會冒一支出來
  const f = fakeHost("f", [3, 3, null, null, null]);
  f.host.start(); await sleep(25); f.host.start(); await sleep(10);
  await f.host.stop(); const atStop = f.spawned.length; await sleep(250);
  t("等鎖期間第二次 start() → 之後 stop():不再冒出任何一支", atStop === 2 && f.spawned.length === 2 && !f.host.isRunning() && f.host.status().lockRetry === null);

  // 只等不殺:宿主的原始碼裡沒有任何對「別的 pid」下手的路
  const src = fs.readFileSync(path.join(__dirname, "..", "shell", "daemon.js"), "utf8").replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "");
  t("daemon.js 不讀 lock 檔、不 process.kill 任何 pid(只會 kill 自己起的 child)", !/process\.kill|local_daemon\.lock|pkill|killall/.test(src));

  // 平倉指令送出後 30 秒內 status().closing = true(狀態檔的 flattening 還沒跟上的空窗;main.js moveClosing)
  { const real = Date.now; let skew = 0; Date.now = () => real() + skew;
    const run = async (name, cmd, args, ack) => { const g = fakeHost(name, [null]); g.host.start(); const ws = path.join(BASE, name), inDir = path.join(ws, "state", "local_cmd", "in"), before = g.host.status().closing;
      const p = g.host.send(cmd, args, { timeoutMs: 60000 }); for (let i = 0; i < 50 && !fs.existsSync(inDir); i++) await sleep(5);
      const id = fs.readdirSync(inDir).find((f) => /\.json$/.test(f)).slice(0, -5), sent = g.host.status().closing; skew += 10000;   // ack 晚 10 秒才到:30 秒從 ack 重新起算
      fs.mkdirSync(path.join(ws, "state", "local_cmd", "ack"), { recursive: true }); fs.writeFileSync(path.join(ws, "state", "local_cmd", "ack", id + ".json"), JSON.stringify(ack)); await p;
      const acked = g.host.status().closing; skew += 29000; const in29 = g.host.status().closing; skew += 2000; const in31 = g.host.status().closing; await g.host.stop();
      return [before, sent, acked, in29, in31].map((x) => (x ? 1 : 0)).join(""); };
    const UB = { env: ["PAPER_API_KEY"], request_id: "r1" };
    t("close_all 送出就算、ack started 起算 30 秒", (await run("ca", "close_all", {}, { ok: true, result: "close_all=started" })) === "01110");
    t("close_then_unbind、already_running、restart_stopped 前綴同", (await run("cu", "close_then_unbind", UB, { ok: true, result: "close_then_unbind=started" })) === "01110" && (await run("cr", "close_all", {}, { ok: true, result: "close_all=restart_stopped:already_running" })) === "01110");
    t("只掛了暫停、沒東西可平、失敗:ack 一到就不算", (await run("ch", "close_all", {}, { ok: true, result: "close_all=halted_only" })) === "01000" && (await run("cn", "close_then_unbind", UB, { ok: true, result: "close_then_unbind=held" })) === "01000" && (await run("cf", "close_all", {}, { ok: false, error: "X" })) === "01000");
    // 並行兩道、逾時:一道一筆
    { const g = fakeHost("two", [null]); g.host.start(); const ws = path.join(BASE, "two"), inDir = path.join(ws, "state", "local_cmd", "in"), ackDir = path.join(ws, "state", "local_cmd", "ack"); fs.mkdirSync(ackDir, { recursive: true });
      const ids = () => (fs.existsSync(inDir) ? fs.readdirSync(inDir).filter((f) => /\.json$/.test(f)).map((f) => f.slice(0, -5)) : []), ack = (id, a) => { fs.writeFileSync(path.join(ackDir, id + ".json"), JSON.stringify(a)); fs.unlinkSync(path.join(inDir, id + ".json")); };
      const next = async (known) => { for (let i = 0; i < 400; i++) { const x = ids().find((y) => known.indexOf(y) < 0); if (x) return x; await sleep(5); } };
      const p1 = g.host.send("close_all", {}, { timeoutMs: 60000 }), a = await next([]), p2 = g.host.send("close_then_unbind", UB, { timeoutMs: 60000 }), b = await next([a]);
      skew += 10000; ack(a, { ok: true, result: "close_all=started" }); await p1; skew += 25000;   // 第二道送出已 35 秒、還沒回;第一道 ack 起算 25 秒
      const mid = g.host.status().closing; ack(b, { ok: true, result: "close_then_unbind=flatten_busy" }); await p2; const kept = g.host.status().closing; skew += 6000; const gone = g.host.status().closing;
      t("第二道被拒不清掉第一道;第一道的 ack 照自己的起算;過了 30 秒就不算", mid === true && kept === true && gone === false);
      const q = g.host.send("close_all", {}, { timeoutMs: 300 }), c = await next([]); fs.unlinkSync(path.join(inDir, c + ".json")); const rq = await q; skew += 25000; const unk = g.host.status().closing;
      const u = await g.host.send("close_all", {}, { timeoutMs: 300 }); skew += 6000; const wd = g.host.status().closing;
      const late = g.host.send("close_all", {}, { timeoutMs: 300 }), d = await next([]); fs.unlinkSync(path.join(inDir, d + ".json")); skew += 20000; fs.writeFileSync(path.join(ackDir, d + ".json"), JSON.stringify({ ok: true, result: "close_all=started" })); await late; skew += 15000; const lt = g.host.status().closing;
      t("逾時:已被收走、結果不明 → 從那一刻再算 30 秒;撤回的不算;逾時後才到的 ack 重新起算", rq.error === "UNKNOWN_RESULT" && unk === true && u.error === "TIMEOUT" && wd === false && lt === true, [rq, unk, u, wd, lt]);
      await g.host.stop(); }
    t("別的指令不算", (await run("co", "halt", {}, { ok: true, result: "x" })) === "00000");
    Date.now = real; }

  fs.rmSync(BASE, { recursive: true, force: true });
  console.log(red ? `\n${red} FAILED` : "\nall ok");
  process.exit(red ? 1 : 0);
})();
