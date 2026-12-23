// Blave 電腦版 — agent 改側欄資料夾(spec agent-strat-folders-2026-12-03 §4.3)。主行程用,不 require electron。
// lib/strat_folders.py 打 127.0.0.1 接收端的 POST /strat-groups(main.js startImageServer 轉進 serve),依這一輪送出當下的視角
// (main.js startTurn 記的 rec.view)寫本機 ui-prefs.json 或代寫雲端 /oauth/desktop/cloud/prefs 的 strat_groups_ops。
// 套用動作的規則跟 api openclaw/agent_strategies.py `_apply_strat_group_ops` 同一套,tests/check_shell_strat_agent.js 拿同一組測資比兩邊。
const crypto = require("crypto");

const OPS_MAX = 50, STRATS_PER_OP_MAX = 500, FOLDERS_MAX = 20, NAME_MAX = 20, MAP_MAX = 1000, KEY_MAX = 200, KNOWN_MAX = 500;
const ID_CHARS = "0123456789abcdefghijklmnopqrstuvwxyz";
const BODY_MAX = 64 * 1024;
const TOTAL_MS = 20000;   // 含排隊、refresh、begin、flush、POST;lib 那邊等 30 秒,不會在 lib 講沒寫成之後才寫進去
const ASK_MS = 1500;
const USER_CODES = ["FOLDERS_FULL", "MAP_FULL", "AMBIGUOUS_FOLDER", "BAD_NAME", "BAD_OPS"];
const TRACKED = { FOLDERS_FULL: "folders_full", MAP_FULL: "map_full" };
// Python str.strip() 去掉的字元(str.isspace):JS 的 trim 少 \x1c–\x1f、\x85,多
const PY_WS = /[\t\n\v\f\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/g;
const pyBlank = (s) => s.replace(PY_WS, "") === "";
const cpLen = (s) => [...s].length;   // = Python len()
const plain = (v) => !!v && typeof v === "object" && !Array.isArray(v);

// 用函式不用 class:tests/check_shell_tdz.js 的掃描會把 class 宣告自己的名字算成宣告前讀取
function OpsError(code) { const e = new Error(code); e.code = code; return Object.setPrototypeOf(e, OpsError.prototype); }
OpsError.prototype = Object.create(Error.prototype, { constructor: { value: OpsError } });

function newId() { let s = "f"; for (let i = 0; i < 8; i++) s += ID_CHARS[crypto.randomInt(ID_CHARS.length)]; return s; }

/* groups(清過的整包)套用 ops 後的新整包;任一條不合格 throw OpsError,輸入不動。known = 修剪 map 用的全部策略鍵,null = 不修剪 */
function applyOps(groups, ops, known, mkId) {
  mkId = mkId || newId;
  if (!Array.isArray(ops) || !ops.length || ops.length > OPS_MAX) throw new OpsError("BAD_OPS");
  const folders = groups.folders.map((f) => ({ ...f }));
  const map = new Map(Object.entries(groups.map));   // Map:鍵是 agent 給的字串,"__proto__" 之類不能碰到原型
  const find = (name) => {
    const hits = folders.filter((f) => f.name === name);
    if (hits.length > 1) throw new OpsError("AMBIGUOUS_FOLDER");
    return hits[0] || null;
  };
  const strategyKeys = (op) => {
    const keys = op.strategies;
    if (!Array.isArray(keys) || !keys.length || keys.length > STRATS_PER_OP_MAX) throw new OpsError("BAD_OPS");
    for (const k of keys) if (typeof k !== "string" || pyBlank(k) || cpLen(k) > KEY_MAX) throw new OpsError("BAD_OPS");
    return keys;
  };
  for (const op of ops) {
    const kind = plain(op) ? op.op : undefined;
    if (kind === "create") {
      const name = op.name;
      if (typeof name !== "string") throw new OpsError("BAD_OPS");
      if (pyBlank(name) || cpLen(name) > NAME_MAX || /[\p{Cc}\p{Cf}]/u.test(name)) throw new OpsError("BAD_NAME");
      if (!find(name)) {
        const taken = new Set(folders.map((f) => f.id));
        let fid = mkId();
        while (taken.has(fid)) fid = mkId();
        folders.push({ id: fid, name, emoji: null });
      }
    } else if (kind === "assign") {
      const name = op.folder;
      if (typeof name !== "string") throw new OpsError("BAD_OPS");
      const keys = strategyKeys(op), folder = find(name);
      if (!folder) throw new OpsError("BAD_OPS");
      for (const k of keys) map.set(k, folder.id);
    } else if (kind === "unassign") {
      for (const k of strategyKeys(op)) map.delete(k);
    } else throw new OpsError("BAD_OPS");
  }
  if (folders.length > FOLDERS_MAX) throw new OpsError("FOLDERS_FULL");
  if (map.size > MAP_MAX && known != null) { const keep = new Set(known); for (const k of [...map.keys()]) if (!keep.has(k)) map.delete(k); }
  if (map.size > MAP_MAX) throw new OpsError("MAP_FULL");
  return { v: 1, folders, map: Object.fromEntries(map) };
}

/* 策略名對這個視角的鍵(同 lib/strat_folders._resolve):對不到的進 unknown;整個動作的策略都對不到就拿掉那個動作。
   不是字串的原樣留著,交給 applyOps 判 BAD_OPS */
function resolveOps(ops, keys) {
  const out = [], unknown = [];
  for (const op of ops) {
    const names = op.strategies;
    if (!Array.isArray(names) || !names.length) { out.push(op); continue; }
    const got = [];
    for (const n of names) {
      if (typeof n !== "string") got.push(n);
      else if (!keys.has(n)) unknown.push(n);
      else if (!got.includes(n)) got.push(n);
    }
    if (got.length) out.push({ ...op, strategies: got });
  }
  return { ops: out, unknown };
}

const fail = (status, code, reason) => ({ status, body: { ok: false, code, reason: reason || "" } });
const busy = () => fail(409, "WRITE_FAILED", "busy");
const conflict = () => fail(409, "WRITE_FAILED", "conflict");

/* o = {
     okSessionId, turnOf(sid) → rec | null,
     win() → 已載入完的主視窗 | null,
     local: { keys() → 這台電腦側欄的策略鍵, display(key) → 顯示名, read() → 檔案現值(讀壞 throw), write(groups) → 寫入後的整包(寫不進去 throw) },
     cloud: { refresh() → 快照, applyGroupOps(ops, known, deadline) → { ok, strat_groups } | { ok: false, code | status, error_code } },
     track(r), now?, setTimer?, clearTimer? } */
function createStratAgent(o) {
  const now = o.now || Date.now, setT = o.setTimer || setTimeout, clearT = o.clearTimer || clearTimeout;
  let chain = Promise.resolve(), seq = 0;
  const pending = new Map();

  // 主行程問畫面一句、等回覆(同 updAsk 的 id＋逾時):逾時、視窗沒了 → null
  function ask(win, msg, ms) {
    if (!(ms > 0)) return Promise.resolve(null);
    const id = ++seq;
    return new Promise((resolve) => {
      const t = setT(() => { pending.delete(id); resolve(null); }, ms);
      const done = (r) => { clearT(t); pending.delete(id); resolve(r); };
      pending.set(id, { wc: win.webContents, done });
      try { win.webContents.send("sg-agent", { id, ...msg }); } catch (_) { done(null); }
    });
  }
  function reply(sender, id, r) {
    const p = pending.get(id);
    if (!p || p.wc !== sender) return false;
    p.done(plain(r) ? r : null);
    return true;
  }

  async function localJob(j, job, left) {
    const keys = new Set(o.local.keys());
    if (j.action === "show")
      return { status: 200, body: { ok: true, view: "local", strat_groups: o.local.read(), strategies: [...keys].map((k) => ({ key: k, display_name: o.local.display(k) || k })) } };
    const { ops, unknown } = resolveOps(j.ops, keys);
    if (!ops.length) return { status: 200, body: { ok: true, view: "local", strat_groups: o.local.read(), unknown } };
    const win = o.win();
    if (win) {
      const r = await ask(win, { kind: "begin", env: "local" }, Math.min(ASK_MS, left()));
      if (!r || r.ok !== true) return busy();
    }
    if (job.abandoned) return busy();
    let groups;
    try { groups = applyOps(o.local.read(), ops, [...keys]); } catch (e) {
      if (!(e instanceof OpsError)) throw e;
      if (TRACKED[e.code]) o.track(TRACKED[e.code]);
      return fail(400, e.code, e.code.toLowerCase());
    }
    job.committed = true;
    groups = o.local.write(groups);
    if (win) {
      const r = await ask(win, { kind: "push", env: "local", groups }, ASK_MS);   // 已經開始寫:handle 會等真的結果,push 不被總時限壓短(壓到 1 毫秒會把沒處理到的當成已套用)
      if (r && r.applied === false) { o.track("conflict"); return conflict(); }   // 逾時沒回 = 已套用:檔案寫了,畫面沒有更新的修改計數可蓋
    }
    o.track("ok");
    return { status: 200, body: { ok: true, view: "local", strat_groups: groups, unknown } };
  }

  async function cloudJob(j, job, left) {
    const TIMEOUT = {};
    let t;
    const snap = await Promise.race([Promise.resolve(o.cloud.refresh()).catch(() => null), new Promise((r) => { t = setT(() => r(TIMEOUT), Math.max(left(), 0)); })]);
    clearT(t);
    if (snap === TIMEOUT) return busy();
    // transient = 這次沒抓到、手上是上一份;沒有主機的人沒有雲端側欄
    if (!snap || snap.code !== "OK" || snap.transient || snap.strategies_ok !== true || !snap.machine || snap.machine.state === "none")
      return fail(503, "CLOUD_UNAVAILABLE", snap ? String(snap.transient || snap.code || "").toLowerCase() : "unreachable");
    const list = Array.isArray(snap.strategies) ? snap.strategies : [];
    if (j.action === "show")
      return { status: 200, body: { ok: true, view: "cloud", strat_groups: snap.strat_groups, strategies: list.map((s) => ({ key: s.name, display_name: typeof s.display_name === "string" && s.display_name ? s.display_name : s.name })), ...(snap.strategies_partial ? { strategies_partial: true } : {}) } };
    const names = list.map((s) => s.name);
    const { ops, unknown } = resolveOps(j.ops, new Set(names));
    if (!ops.length) return { status: 200, body: { ok: true, view: "cloud", strat_groups: snap.strat_groups, unknown } };
    // 清單讀不全時不帶 known:api 拿它修剪 map,只缺摘要的策略的歸屬會被刪掉(稽核 N1);超過 MAP_MAX 由 api 回 MAP_FULL
    const known = !snap.strategies_partial && names.length <= KNOWN_MAX && names.every((n) => n && n.length <= KEY_MAX) ? names : null;
    const win = o.win();
    // 等畫面回 begin 時不佔 cloud.js 的 prefsChain:畫面送出排著的修改要經它
    if (win) {
      const r = await ask(win, { kind: "begin", env: "cloud" }, Math.min(ASK_MS, left()));
      if (!r || r.ok !== true) return busy();
    }
    if (job.abandoned) return busy();
    job.committed = true;
    const r = await o.cloud.applyGroupOps(ops, known, job.deadline);
    if (!r || r.ok !== true) {
      const code = r && (r.code || r.error_code);
      if (code === "API_TOO_OLD") return fail(502, "API_TOO_OLD", "api does not take strat_groups_ops");
      if (code === "NO_LOGIN") return fail(503, "CLOUD_UNAVAILABLE", "no_login");
      if (code === "TIMEOUT" || code === "BUSY") return busy();
      if (r && r.status === 400 && USER_CODES.includes(code)) return fail(400, code, code.toLowerCase());
      return fail(503, "WRITE_FAILED", String(code || (r && r.status ? "http " + r.status : "unreachable")).toLowerCase());
    }
    if (win) {
      const p = await ask(win, { kind: "push", env: "cloud" }, ASK_MS);
      if (p && p.applied === false) return conflict();
    }
    return { status: 200, body: { ok: true, view: "cloud", strat_groups: r.strat_groups, unknown } };
  }

  async function handle(j) {
    if (!plain(j) || !o.okSessionId(j.session_id) || (j.action !== "show" && j.action !== "apply")) return fail(400, "BAD_OPS", "bad request");
    if (j.action === "apply" && !(Array.isArray(j.ops) && j.ops.length >= 1 && j.ops.length <= OPS_MAX && j.ops.every(plain))) return fail(400, "BAD_OPS", "ops must be 1 to 50 objects");
    const rec = o.turnOf(j.session_id);
    if (!rec || rec.phase === "queued") return fail(409, "NO_TURN", "no running turn for this session");
    const work = rec.view === "cloud" ? cloudJob : localJob;
    const job = { deadline: now() + TOTAL_MS, abandoned: false, committed: false };
    const left = () => job.deadline - now();
    const err = () => fail(503, "WRITE_FAILED", "internal");
    // 多個分頁的請求一條鏈逐一處理,每次整段走完才換下一個
    const run = chain.then(() => (job.abandoned ? busy() : work(j, job, left))).catch(err);
    chain = run;
    const TIMEOUT = {};
    let t;
    let r = await Promise.race([run, new Promise((res) => { t = setT(() => res(TIMEOUT), TOTAL_MS); })]);
    clearT(t);
    if (r === TIMEOUT) {
      if (job.committed) r = await run;   // 已經開始寫:等它真的結果,不講沒寫成
      else { job.abandoned = true; r = busy(); }
    }
    return r;
  }

  // POST /strat-groups(main.js 只在 method 與路徑都對時轉進來)。token 只認 header;不加任何 CORS header
  function serve(req, res, authOk) {
    const send = (r) => { res.writeHead(r.status, { "Content-Type": "application/json" }); res.end(JSON.stringify(r.body)); };
    if (!authOk(req.headers["x-api-key"])) { res.writeHead(403); res.end(); return; }
    const bufs = []; let size = 0, over = false;
    req.on("data", (c) => { if (over) return; size += c.length; if (size > BODY_MAX) { over = true; send(fail(413, "BAD_OPS", "body too large")); req.destroy(); return; } bufs.push(c); });
    req.on("end", () => {
      if (over) return;
      let j;
      try { j = JSON.parse(Buffer.concat(bufs).toString("utf8")); } catch (_) { send(fail(400, "BAD_OPS", "not json")); return; }
      handle(j).then(send, () => send(fail(503, "WRITE_FAILED", "internal")));
    });
  }

  return { handle, serve, reply };
}

module.exports = { applyOps, resolveOps, createStratAgent, OpsError, OPS_MAX, TOTAL_MS, ASK_MS, BODY_MAX };
