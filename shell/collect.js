// Blave 電腦版 — 收集腳本(接資料批 2a)的主行程那一半。spec .claude/output/specs/data-sources-scripts-2026-12-03.md。
//
// 為什麼長這樣:
//   - 腳本、job.json、runs.jsonl 都在 workspace(agent 寫得到):這裡讀回來的一律當不可信輸入,形狀先驗、字只用 textContent 畫。
//   - 啟用框的事實只來自「這個行程自己跑的那次 lib.collect try」加 show-draft,兩個雜湊記在這個行程的記憶體裡,
//     按啟用時原樣交給 enable(稽核 M3);畫面只送草稿 id 與用戶的選擇,送不進雜湊或金鑰對應。
//   - try／現在跑一次:自己一個行程群組(detached),90 秒收整棵樹(lib 的時限由內到外:子行程 15、抓取 40、整次 75)。
//   - 「下次」與清單狀態在顯示當下從檔案算(spec §10.2),不經 runtime。cron 在台北牆上時間求值(固定 +8,台北沒有日光節約)。
//
// 這個檔不 require electron;workspace、python、spawn、時鐘都由呼叫端注入(測試用假的)。
const fs = require("fs"), path = require("path"), { spawn, execFile } = require("child_process");

const ID_RE = /^ud_[a-z0-9]{8}$/, DRAFT_RE = /^cd_[a-z0-9]{12}$/;
const PY_COLLECT = "import sys; sys.path.insert(0, sys.argv[1]); from lib.collect import main; sys.exit(main(sys.argv[2:]))";
const RUN_MS = 90 * 1000, CALL_MS = 30 * 1000, END_MS = 5 * 1000;
const DRAFT_KEEP_MS = 7 * 24 * 3600 * 1000;      // 同 lib/collect.py DRAFT_KEEP_S、attach.js INBOUND_KEEP_MS
const JOB_MAX = 64 * 1024, RUNS_MAX = 1024 * 1024, LOG_MAX = 64 * 1024;
const TPE_MS = 8 * 3600 * 1000;
const STATUSES = ["ok", "empty", "failed", "timeout", "blocked", "changed", "gate"];
const TRIGGERS = ["sched", "catchup", "first", "now"];
const LAGS = [0, 7, 14, 30, 60];                  // = shell/userdata.js LAGS(發布延遲五個選項)
const HUMAN_MAX = 40;

/* ── 純邏輯(tests/check_shell_collect.js 直接 require)── */
const RANGES = [[0, 59], [0, 23], [1, 31], [1, 12], [0, 7]];
function parseCron(expr) {
  if (typeof expr !== "string" || !/^[0-9*,/ -]+$/.test(expr)) return null;
  const f = expr.trim().split(/\s+/);
  if (f.length !== 5 || !/^\d{1,2}$/.test(f[0]) || Number(f[0]) > 59) return null;
  const sets = [];
  for (let i = 0; i < 5; i++) {
    const [lo, hi] = RANGES[i], s = new Set();
    for (const part of f[i].split(",")) {
      const [base, stepS] = part.split("/");
      const step = stepS === undefined ? 1 : Number(stepS);
      if (!Number.isInteger(step) || step < 1) return null;
      let a, b;
      if (base === "*") { a = lo; b = hi; }
      else if (/^\d+-\d+$/.test(base)) { [a, b] = base.split("-").map(Number); }
      else if (/^\d+$/.test(base)) { a = Number(base); b = stepS === undefined ? a : hi; }
      else return null;
      if (a < lo || b > hi || a > b) return null;
      for (let v = a; v <= b; v += step) s.add(i === 4 && v === 7 ? 0 : v);
    }
    sets.push(s);
  }
  return { m: sets[0], h: sets[1], dom: sets[2], mon: sets[3], dow: sets[4], domAny: f[2].startsWith("*"), dowAny: f[4].startsWith("*") };
}
// 從 fromMs 那一分鐘(含)起,往後(dir 1)或往前(dir -1)找第一個格子(ms),台北牆上時間;同 runtime/report_runner.cron_next 的規則(兩個日欄都有限制時任一符合即可)
function cronSeek(expr, fromMs, dir) {
  const c = parseCron(expr); if (!c) return null;
  const from = Math.floor((fromMs + TPE_MS) / 60000) * 60000, day0 = Math.floor(from / 86400000) * 86400000;   // 以 UTC 欄位表示
  const order = (s) => [...s].sort((a, b) => (a - b) * dir);
  for (let k = 0; k <= 366; k++) {
    const day = day0 + dir * k * 86400000, d = new Date(day);
    if (!c.mon.has(d.getUTCMonth() + 1)) continue;
    const domOk = c.dom.has(d.getUTCDate()), dowOk = c.dow.has(d.getUTCDay());
    if (!((c.domAny || c.dowAny) ? (domOk && dowOk) : (domOk || dowOk))) continue;
    for (const h of order(c.h)) for (const m of order(c.m)) {
      const t = day + h * 3600000 + m * 60000;
      if ((t - from) * dir >= 0) return t - TPE_MS;
    }
  }
  return null;
}
const cronNext = (expr, nowMs) => cronSeek(expr, nowMs + 60000, 1);   // 下一格(不含現在這一分鐘)
// 設定卡的排程選項 → cron(外殼產生;分鐘欄一律單一數字 = 最密每小時)
function presetCron(p) {
  const o = p && typeof p === "object" ? p : {};
  const hh = Number(o.hh), mm = Number(o.mm), dw = Number(o.dow);
  const hm = Number.isInteger(hh) && hh >= 0 && hh <= 23 && Number.isInteger(mm) && mm >= 0 && mm <= 59;
  if (o.kind === "hourly") return `${Number.isInteger(mm) && mm >= 0 && mm <= 59 ? mm : 0} * * * *`;
  if (!hm) return null;
  if (o.kind === "daily") return `${mm} ${hh} * * *`;
  if (o.kind === "tdays") return `${mm} ${hh} * * 1-5`;
  if (o.kind === "weekly" && Number.isInteger(dw) && dw >= 0 && dw <= 6) return `${mm} ${hh} * * ${dw}`;
  return null;
}
/* agent 寫的 cron → 設定卡下拉那四種之一＋時間(打開時就選好 agent 的那一種;設計定稿 §3.4)。對不到四種回 null,
   畫面才在最上面多一個選項顯示 agent 的 human。tw = 每個交易日(cron 1-5,休市日由 lib 照台股交易日曆跳過) */
function cronKind(expr) {
  const c = typeof expr === "string" ? expr.trim().split(/\s+/) : [];
  if (c.length !== 5 || !parseCron(expr) || c[2] !== "*" || c[3] !== "*") return null;
  const mm = Number(c[0]);
  if (c[1] === "*" && c[4] === "*") return { kind: "hourly", hh: 0, mm, dow: 1 };
  if (!/^\d{1,2}$/.test(c[1])) return null;
  const hh = Number(c[1]);
  if (c[4] === "*") return { kind: "daily", hh, mm, dow: 1 };
  if (c[4] === "1-5") return { kind: "tdays", hh, mm, dow: 1 };
  if (/^[0-6]$/.test(c[4])) return { kind: "weekly", hh, mm, dow: Number(c[4]) };
  return null;
}
// runs.jsonl 的行(不可信)→ 驗過形狀的紀錄
function cleanRuns(text) {
  const out = [];
  for (const l of String(text || "").split("\n")) {
    if (!l.trim()) continue;
    let r; try { r = JSON.parse(l); } catch (_) { continue; }
    if (!r || typeof r !== "object" || !STATUSES.includes(r.status) || !Number.isInteger(r.started_at)) continue;
    out.push({ started_at: r.started_at, finished_at: Number.isInteger(r.finished_at) ? r.finished_at : r.started_at, status: r.status,
      trigger: TRIGGERS.includes(r.trigger) ? r.trigger : "sched", rows: Number.isInteger(r.rows) ? r.rows : 0,
      ...(Number.isInteger(r.slot) && r.slot <= r.started_at ? { slot: r.slot } : {}), ...(Number.isInteger(r.next_at) ? { next_at: r.next_at } : {}), ...(r.tries > 0 ? { again: r.why ? "giveup" : "retry" } : {}), ...(r.shut === true ? { shut: true } : {}),
      added: Number.isInteger(r.added) ? r.added : 0, err: typeof r.err === "string" ? r.err.slice(0, 200) : "",
      ...(Array.isArray(r.missing_keys) ? { missing_keys: r.missing_keys.filter((k) => typeof k === "string" && KEY_SHAPE.test(k)).slice(0, 8) } : {}) });
  }
  return out;
}
/* 當天會自己再試的那一筆:next_at(秒)是 lib 寫的,只信「今天之內(台北)、早於下一格」的;其他當沒有。
   時間到了、那次還沒跑完寫回來之前(runtime 一分鐘看一次)仍算在等,不然會閃一下紅:多給 5 分鐘 */
const RETRY_GRACE_MS = 5 * 60 * 1000;
const tpeDay = (ms) => Math.floor((ms + TPE_MS) / 86400000);
function retryAt(r, nowMs, slotMs) {
  const t = r && r.next_at ? r.next_at * 1000 : 0;
  return t > nowMs - RETRY_GRACE_MS && tpeDay(t) === tpeDay(nowMs) && r.finished_at * 1000 <= nowMs && (!slotMs || t < slotMs) ? t : null;
}
// 休市那天(lib 記的)抓空:本來就不會有資料,紅點、圓點、埋點都不算
const shutEmpty = (r) => r.shut === true && r.status === "empty";
const HOST_RE = /\b((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63})\b/;
/* 失敗幾格才亮:看排定的時間隔多久,不看排法的名字(不照紀錄算:電腦沒開、休市都會把紀錄拉遠)。
   下一格在 7 天以後 1 格;前後兩格都隔 20 小時以上 2 格;其他 3 格。改時間之前、照舊時間跑的那一次不套新的門檻 */
const HOUR_MS = 3600000;
function failNeed(cron, r, upd) {
  const at = (r.slot || r.started_at) * 1000, cur = cronSeek(cron, at, -1);
  if (cur === null || (r.trigger === "sched" && at < upd && at - cur >= 10 * 60000)) return 3;
  const next = cronNext(cron, cur), prev = cronSeek(cron, cur - 60000, -1);
  const after = next === null ? Infinity : next - cur, before = prev === null ? Infinity : cur - prev;
  return after >= 7 * 24 * HOUR_MS ? 1 : Math.min(after, before) >= 20 * HOUR_MS ? 2 : 3;
}
// 算哪一天:排定的那次排隊拖過午夜(一小時內)照原本那格;補抓、睡醒才跑的照真的跑的那天
const slotDay = (r) => tpeDay((r.trigger === "sched" && r.started_at - r.slot < 3600 ? r.slot : r.started_at) * 1000);
/* 清單狀態與詳情頁那一句(spec §10.2,先中先停):changed／gate 一次、blocked 一次、只因缺金鑰失敗一次(nokey)、
   empty 連續兩格(下一格在 7 天以後的,一格就算)、failed／timeout／與 empty 交錯照 failNeed 的格數 → 失敗;過期 → stale;暫停 → paused;其他 → ok。
   格照台北日期算(同一天的補抓和排定是一格;門檻 3 格的照舊數次數);用戶自己按的那次沒成功不算,成功就重新起算。once = 只失敗一格就亮的。
   stale 由呼叫端照 meta.freq 算好交進來;upd = job.json 最後一次改動(ms)。
   has(名稱) = 這台電腦現在有沒有那把(.env 的變數名);缺的那把已經補上就不再講缺金鑰,照其他規則判 */
function scState(runs, enabled, stale, has, cron, upd) {
  const last = runs[runs.length - 1];
  if (last && (last.status === "changed" || last.status === "gate")) return { state: "fail", why: last.status };
  if (last && last.status === "blocked") { const m = HOST_RE.exec(last.err); return { state: "fail", why: "blocked", host: m ? m[1] : null }; }
  const missing = last && (last.status === "failed" || last.status === "timeout") && Array.isArray(last.missing_keys) ? last.missing_keys.filter((k) => !(has && has(k))) : [];
  if (missing.length) return { state: "fail", why: "nokey", missing };
  const slots = runs.filter((r) => r.status === "ok" || r.trigger !== "now"), tail = slots.slice(-2);
  if (tail.length > 1 && tail.every((r) => r.status === "empty")) return { state: "fail", why: "empty" };
  const end = tail[tail.length - 1];
  if (end && end.status === "empty" && cronNext(cron, end.started_at * 1000) - end.started_at * 1000 > 7 * 86400000) return { state: "fail", why: "empty" };
  const bad = slots.slice(slots.findLastIndex((r) => !["failed", "timeout", "empty"].includes(r.status)) + 1);
  if (bad.some((r) => r.status !== "empty")) {
    const days = new Set(bad.map(slotDay)).size, need = failNeed(cron, end, upd);
    if ((need === 3 ? bad.length : days) >= need) return { state: "fail", why: "fail", ...(need === 1 && days === 1 ? { once: true } : {}) };
  }
  if (stale) return { state: "stale" };
  if (!enabled) return { state: "paused" };
  return { state: "ok" };
}
// job.json(不可信)→ 畫面要的欄位;壞掉回 null
function cleanJob(doc) {
  if (!doc || typeof doc !== "object" || doc.v !== 1 || typeof doc.enabled !== "boolean") return null;
  const s = doc.schedule && typeof doc.schedule === "object" ? doc.schedule : {};
  if (!parseCron(s.cron)) return null;
  const doms = Array.isArray(doc.domains) ? doc.domains.filter((d) => typeof d === "string" && HOST_RE.test(d)).slice(0, 5) : [];
  const keys = doc.keys && typeof doc.keys === "object" && !Array.isArray(doc.keys)
    ? Object.entries(doc.keys).filter(([k, v]) => /^DATA_[A-Z0-9]{1,24}_[A-Z][A-Z0-9_]{0,31}$/.test(k) && Array.isArray(v)).slice(0, 16)
      .map(([k, v]) => ({ name: k, hosts: v.filter((h) => typeof h === "string" && doms.includes(h)) })) : [];
  return { enabled: doc.enabled, cron: s.cron, tw: s.tw_days === true, human: typeof s.human === "string" ? s.human.slice(0, HUMAN_MAX) : "",
    what: typeof doc.what === "string" ? doc.what.slice(0, 200) : "", domains: doms, keys, upd: Date.parse(doc.updated_at) };
}
// DATA_<來源>_<欄位> → { src, field }(資料頁金鑰區顯示的名字是來源);形狀不對回 null
const KEY_SHAPE = /^DATA_([A-Z0-9]{1,24})_([A-Z][A-Z0-9_]{0,31})$/;
function keyParts(k) { const m = typeof k === "string" ? KEY_SHAPE.exec(k) : null; return m ? { src: m[1], field: m[2] } : null; }
function keySrc(k) { const p = keyParts(k); return p ? p.src : null; }
/* 只差金鑰時要加的金鑰,照來源分組:[{ src, fields: [欄名], hosts: [host] }]。輸入只用外殼自己那次 try 的 missing_keys／missing_hosts
   (舊版 lib 只有 missing_keys:hosts 空) */
function keyGroups(missingKeys, missingHosts) {
  const out = new Map(), mh = missingHosts && typeof missingHosts === "object" && !Array.isArray(missingHosts) ? missingHosts : {};
  for (const k of Array.isArray(missingKeys) ? missingKeys : []) {
    const p = keyParts(k); if (!p) continue;
    if (!out.has(p.src)) out.set(p.src, { src: p.src, fields: [], hosts: [] });
    const g = out.get(p.src);
    if (!g.fields.includes(p.field)) g.fields.push(p.field);
    for (const h of Array.isArray(mh[k]) ? mh[k] : []) if (typeof h === "string" && HOST_RE.test(h) && !g.hosts.includes(h)) g.hosts.push(h);
  }
  return [...out.values()].slice(0, 8);
}
/* ── 純邏輯到此 ── */

/* opts:{ ws, python, now?, spawnFn?, kill?, stateDir?, keyNames?() → [DATA_…] | null }。keyNames = 這台電腦 .env 現有的金鑰變數名(datasrc.js),
   只拿來判詳情「缺金鑰」那句還成不成立 */
function createCollect(opts) {
  const now = opts.now || (() => Date.now());
  const sp = opts.spawnFn || spawn;
  const tried = new Map();        // 草稿 id → 這個行程那次 try 的結果(雜湊、金鑰對應、要不要問發布延遲)
  const sent = new Map();         // 送過啟用／重新確認、沒收到成功的草稿 → 是不是重新確認:可能其實已經寫好了(逾時),下一步先認 job.json(landed)
  const late = new Map();         // 草稿 id → 逾時收掉、還沒真的結束的啟用行程(Windows 收行程不等它),再送一次、刪草稿之前都要等它
  const running = new Map();      // 資料 id → 這個行程起的 run(停用、刪除前收掉)
  const ud = (id) => path.join(opts.ws, "userdata", id);

  function env(extra) {
    const e = {};
    for (const [k, v] of Object.entries(process.env)) if (!k.startsWith("BLAVE_") && !k.startsWith("DATA_")) e[k] = v;
    return Object.assign(e, { BLAVE_AGENT_LOCAL: "1", PYTHONIOENCODING: "utf-8" }, opts.extraEnv || {}, extra || {});
  }
  function killTree(child) {
    if (!child || child.exitCode !== null) return;
    if (opts.kill) return opts.kill(child);
    try {
      if (process.platform === "win32") execFile("taskkill", ["/T", "/F", "/PID", String(child.pid)], { windowsHide: true, timeout: 10000 }, () => {});
      else process.kill(-child.pid, "SIGKILL");
    } catch (_) { try { child.kill("SIGKILL"); } catch (_e) { /* 已經結束 */ } }
  }
  function keepLate(cd, child) {
    if (child.exitCode != null || child.signalCode != null) return;   // 已經結束,只是輸出還沒關
    const set = late.get(cd) || new Set(); late.set(cd, set.add(child));
    child.once("exit", () => { set.delete(child); if (!set.size) late.delete(cd); });
  }
  // 這份草稿逾時的那幾支都結束了嗎:再收一次,最多等 END_MS;沒有逾時過的馬上回 true
  function ended(cd) {
    const left = late.get(cd); if (!left) return Promise.resolve(true);
    return new Promise((done) => {
      const tm = setTimeout(() => done(false), END_MS);
      for (const c of [...left]) { c.once("exit", () => { if (!left.size) { clearTimeout(tm); done(true); } }); killTree(c); }
    });
  }
  // 一次 lib.collect 呼叫 → 最後一行 JSON;ms 到了收整棵樹(detached = 自己一個行程群組)
  function call(args, o) {
    const x = o || {};
    return new Promise((done) => {
      if (!opts.python || !fs.existsSync(opts.python)) return done({ ok: false, error: "NO_ENGINE" });
      let child, out = "", finished = false;
      const finish = (r) => { if (finished) return; finished = true; clearTimeout(tm); if (x.id) running.delete(x.id); done(r); };
      try {
        child = sp(opts.python, ["-I", "-c", PY_COLLECT, opts.ws, ...args],
          { cwd: opts.ws, env: env(x.env), stdio: ["ignore", "pipe", "ignore"], windowsHide: true, detached: process.platform !== "win32" });
      } catch (_) { return done({ ok: false, error: "SPAWN_FAILED" }); }
      if (x.id) running.set(x.id, child);
      const tm = setTimeout(() => { if (x.cd) keepLate(x.cd, child); killTree(child); finish({ ok: false, error: "TIMEOUT" }); }, x.ms || CALL_MS);
      child.stdout.on("data", (b) => { if (out.length < 2 * 1024 * 1024) out += b; });
      child.on("error", () => finish({ ok: false, error: "SPAWN_FAILED" }));
      child.on("close", (code) => {
        if (code === 3) return finish({ ok: false, error: "BUSY" });   // 同一筆正在跑(排程那一次拿著鎖)
        const line = out.trim().split("\n").pop() || "";
        let r = null; try { r = JSON.parse(line); } catch (_) { r = null; }
        finish(r && typeof r === "object" ? r : { ok: false, error: "BAD_OUTPUT" });
      });
    });
  }
  const slim = (r) => (r && r.ok ? r : { ok: false, error: r && typeof r.error === "string" ? r.error : "FAILED" });

  function readJson(p, cap) { const st = fs.lstatSync(p); if (!st.isFile() || st.size > cap) throw new Error("BAD_FILE"); return JSON.parse(fs.readFileSync(p, "utf8")); }
  function readRuns(id) { try { const p = path.join(ud(id), "runs.jsonl"); const st = fs.lstatSync(p); if (!st.isFile() || st.size > RUNS_MAX) return []; return cleanRuns(fs.readFileSync(p, "utf8")); } catch (_) { return []; } }
  function dataName(id) { try { const n = readJson(path.join(ud(id), "meta.json"), JOB_MAX).name; return typeof n === "string" ? n.slice(0, 40) : ""; } catch (_) { return ""; } }
  function job(id) { if (!ID_RE.test(id)) return null; try { return cleanJob(readJson(path.join(ud(id), "job.json"), JOB_MAX)); } catch (_) { return null; } }

  // 一筆腳本資料的狀態(清單、詳情、報告舊資料句共用);stale 由 userdata.js 照 freq 算好交進來。
  // 「新版本還沒確認」(pendingFor)只有詳情頁要:由 userdata.js detail 另外問,清單每支腳本不必各掃一次草稿
  function status(id, stale) {
    const j = job(id), runs = readRuns(id);
    if (!j) return { broken: true, state: "fail", why: "changed", runs: [] };
    let have = null; try { have = opts.keyNames ? opts.keyNames() : null; } catch (_) { have = null; }
    const slot = j.enabled ? cronNext(j.cron, now()) : null, wait = (r) => (j.enabled && !(r.started_at * 1000 < j.upd) ? retryAt(r, now(), slot) : null);   // 開始跑之後暫停過、改過時間、重新確認過:那個等作廢
    const over = runs.filter((r) => !shutEmpty(r) && (r.status === "ok" || !wait(r)));   // 還會再試的那一格先不算
    const st = scState(over, j.enabled, stale, Array.isArray(have) ? (k) => have.includes(k) : null, j.cron, j.upd);
    const okRun = [...runs].reverse().find((r) => r.status === "ok");
    return { ...st, enabled: j.enabled, human: j.human, cron: j.cron, tw: j.tw, what: j.what, domains: j.domains, keys: j.keys,
      lastOk: okRun ? okRun.finished_at : null, next: runs.map(wait).find((t) => t > now()) || slot,
      recent: over.slice(-7).map((r) => (r.status === "ok" ? "ok" : "bad")), running: running.has(id) };
  }

  function draftDir(cd) {
    if (!DRAFT_RE.test(cd)) return null;
    try {
      const want = path.join(fs.realpathSync(opts.ws), "tmp", "collect");
      if (fs.realpathSync(path.join(opts.ws, "tmp", "collect")) !== want) return null;
      const d = path.join(want, cd);
      return fs.lstatSync(d).isDirectory() ? d : null;
    } catch (_) { return null; }
  }

  async function tryDraft(cd) {
    if (!draftDir(cd)) return { ok: false, error: "NO_DRAFT" };
    const show = await call(["show-draft", cd]);
    if (!show.ok) return slim(show);
    if (show.expired) return { ok: false, error: "EXPIRED" };
    // 重新確認:用戶上次確認過的網站與金鑰(job.json),畫面拿來標「新增」。讀不到就不往下走,不能沒標就讓人按
    let old = null;
    if (show.replace) {
      const j = job(show.replace); if (!j) { tried.delete(cd); return { ok: false, error: "OLD_UNREAD" }; }
      old = { name: dataName(show.replace), domains: j.domains, keys: j.keys };
    }
    const t = await call(["try", cd], { ms: RUN_MS });
    if (!t.ok) { tried.delete(cd); return slim(t); }
    if (t.script_sha256 !== show.script_sha256 || t.draft_sha256 !== show.draft_sha256) { tried.delete(cd); return { ok: false, error: "DRAFT_CHANGED" }; }
    tried.set(cd, { sha: t.script_sha256, dsha: t.draft_sha256, keys: t.keys || {}, needsPublish: !!t.needs_publish,
      missing: Array.isArray(t.missing_keys) ? t.missing_keys : [], status: t.status, replace: show.replace || null });
    return { ok: true, draft: cd, show, old, result: t, need: keyGroups(t.missing_keys, t.missing_hosts), keyOnly: t.status !== "ok" && t.key_only === true };   // 缺的金鑰與去向(只看這次試跑)
  }
  // 啟用框的選擇 → lib 參數;雜湊與金鑰對應只用這個行程記住的那份
  function enableArgs(cd, choice) {
    const t = tried.get(cd); if (!t) return { error: "NEED_TRY" };
    if (t.status !== "ok") return { error: "TRY_FAILED" };
    if (t.missing.length) return { error: "NEED_KEYS" };
    const c = choice && typeof choice === "object" ? choice : {};
    const args = ["--expect-sha", t.sha, "--expect-draft-sha", t.dsha, "--keys", JSON.stringify(t.keys)];
    if (c.schedule) {
      const cron = presetCron(c.schedule);
      const human = typeof c.human === "string" ? c.human.trim() : "";
      if (!cron || !human || human.length > HUMAN_MAX || /[\u0000-\u001f\u007f]/.test(human)) return { error: "BAD_SCHEDULE" };
      args.push("--cron", cron, "--human", human);
      if (c.schedule.kind === "tdays") args.push("--tw-days");   // 每個交易日:lib 照台股交易日曆跳過休市日
    }
    if (c.publish != null) { if (!LAGS.includes(c.publish)) return { error: "BAD_PUBLISH" }; args.push("--publish", String(c.publish)); }
    else if (t.needsPublish) return { error: "NEED_PUBLISH" };   // 舊資料要先答發布延遲(批 1 needs_publish;稽核 M4)
    if (c.name != null) {
      const n = String(c.name).trim();
      if (!n || n.length > 40 || /[\u0000-\u001f\u007f]/.test(n)) return { error: "BAD_NAME" };
      args.push("--name", n);
    }
    return { args, t };
  }
  const landed = (cd) => (sent.has(cd) ? draftTarget(cd) : null);
  /* 啟用／重新確認的結果。沒收到成功也先看 job.json 記的是不是這份草稿:是就算成功(逾時但已經寫好)。
     試跑紀錄只在成功或草稿被改過時忘掉:其他失敗同一個框要能再按,lib 每次都會重新核對兩個雜湊,留著不會放過改過的腳本 */
  function settle(cd, r, want) {
    const at = r.ok ? want || r.id : draftTarget(cd), id = want && at !== want ? null : at;
    if (id || r.error === "DRAFT_CHANGED") tried.delete(cd);
    if (!id) return slim(r);
    sent.delete(cd);
    return { ok: true, id };
  }
  // 送出去等結果;逾時的先等那支真的結束再下結論(可能剛好那一刻才寫好),不然會說「沒有啟用」其實有
  async function submit(cd, args, want) { const r = await call(args, { cd }); await ended(cd); return settle(cd, r, want); }
  // 再按一次之前:上一次逾時的其實寫好了 → 照成功辦;那支還沒真的結束 → 等它,等不到算失敗。回 null = 可以送(不然兩支前後腳各建一筆)
  async function before(cd, want) {
    const hit = () => { const at = landed(cd); return at && (!want || at === want) ? settle(cd, { ok: true, id: at }, want) : null; };
    return hit() || ((await ended(cd)) ? hit() : settle(cd, { ok: false, error: "TIMEOUT" }, want));
  }
  async function enable(cd, choice) {
    const last = await before(cd); if (last) return last;
    if (!draftDir(cd)) return { ok: false, error: "NO_DRAFT" };
    const a = enableArgs(cd, choice); if (a.error) return { ok: false, error: a.error };
    if (a.t.replace) return { ok: false, error: "BAD_DRAFT" };
    sent.set(cd, false);
    return submit(cd, ["enable", cd, ...a.args]);
  }
  async function reconfirm(id, cd, choice) {
    if (!ID_RE.test(id)) return { ok: false, error: "BAD_ARGS" };
    const last = await before(cd, id); if (last) return last;
    if (!draftDir(cd)) return { ok: false, error: "NO_DRAFT" };
    const a = enableArgs(cd, Object.assign({}, choice, { name: null })); if (a.error) return { ok: false, error: a.error };
    if (a.t.replace !== id) return { ok: false, error: "BAD_DRAFT" };
    sent.set(cd, true);
    return submit(cd, ["reconfirm", id, cd, ...a.args], id);
  }
  /* 送過啟用、其實已經寫好的不當成「已刪除」:回那筆資料的 id,畫面開它的詳情。
     逾時的那支還沒真的結束就不刪(它可能刪完才寫好 job.json);等不到就算刪除失敗,可以再按。刪完再看一次 */
  async function discard(cd) {
    if (!DRAFT_RE.test(cd)) return { ok: false, error: "BAD_ARGS" };
    const on = () => { const id = landed(cd), again = sent.get(cd); if (!id) return null; settle(cd, { ok: true, id }); return { ok: false, error: "ENABLED", id, again }; };
    const hit = on(); if (hit) return hit;
    if (!(await ended(cd))) return on() || { ok: false, error: "TIMEOUT" };
    const wrote = on(); if (wrote) return wrote;
    tried.delete(cd);
    const r = slim(await call(["discard", cd]));
    return on() || r;
  }
  // 現在跑一次／啟用後第一次:外殼自己起,帶 BLAVE_COLLECT_JOB,90 秒收整棵樹
  async function run(id, trigger) {
    if (!ID_RE.test(id) || !["now", "first"].includes(trigger)) return { ok: false, error: "BAD_ARGS" };
    if (running.has(id)) return { ok: false, error: "BUSY" };
    const r = await call(["run", id, "--trigger", trigger], { ms: RUN_MS, id, env: { BLAVE_COLLECT_JOB: id } });
    return r.ok ? { ok: true, status: r.run && r.run.status } : slim(r);
  }
  function stop(id) { const c = running.get(id); if (c) { killTree(c); running.delete(id); } }

  /* tmp/collect 裡試跑過的草稿(試跑成功,或只差金鑰):對話卡、資料頁待啟用列、詳情頁「新版本還沒確認」共用。
     draft.json／try.json 是 agent 寫得到的:只拿來決定出不出入口,事實在設定卡由外殼重跑 */
  function triedDrafts() {
    let names = [];
    try {
      const base = path.join(fs.realpathSync(opts.ws), "tmp", "collect");
      if (fs.realpathSync(path.join(opts.ws, "tmp", "collect")) !== base) return [];
      names = fs.readdirSync(base).filter((n) => DRAFT_RE.test(n));
    } catch (_) { return []; }
    const out = [];
    for (const cd of names) {
      const d = draftDir(cd); if (!d) continue;
      try {
        const doc = readJson(path.join(d, "draft.json"), 64 * 1024), tr = readJson(path.join(d, "try.json"), 256 * 1024);
        const keyOnly = !!tr && tr.status !== "ok" && tr.key_only === true && Array.isArray(tr.missing_keys) && tr.missing_keys.length > 0;
        if (!doc || !tr || (tr.status !== "ok" && !keyOnly)) continue;
        out.push({ cd, doc, tr, keyOnly, at: fs.lstatSync(path.join(d, "try.json")).mtimeMs, born: fs.lstatSync(path.join(d, "draft.json")).mtimeMs,
          replace: typeof doc.replace === "string" && ID_RE.test(doc.replace) ? doc.replace : null });
      } catch (_) { continue; }
    }
    return out.sort((a, b) => b.at - a.at);
  }
  // 還能啟用的:draft.json 沒過 7 天(同 lib show-draft 的 expired 時鐘),也沒有啟用過(啟用會刪草稿;這條只防刪失敗的殘留)
  // used = jobDrafts():一次讀取建一次,不要每份草稿各把 job.json 讀一遍
  const live = (x, used) => now() - x.born <= DRAFT_KEEP_MS && !used.has(x.cd);

  // 對話結果卡:這條對話(sid)的 agent 寫的、已經試跑過的草稿。只是入口:卡上的事實在設定卡由外殼重跑
  function draftCards(sid) {
    if (typeof sid !== "string" || !/^[A-Za-z0-9_-]{1,64}$/.test(sid)) return [];
    return triedDrafts().filter((x) => x.doc.sid === sid).slice(0, 3).map((x) => {
      const fields = Array.isArray(x.doc.fields) ? x.doc.fields.filter((f) => f && typeof f.label === "string").slice(0, 8).map((f) => f.label.slice(0, 40)) : [];
      const missing = x.keyOnly ? [...new Set(x.tr.missing_keys.map(keySrc).filter(Boolean))].slice(0, 4) : [];
      return { draft: x.cd, name: String(x.doc.name || "").slice(0, 40), fields, human: String((x.doc.schedule || {}).human || "").slice(0, HUMAN_MAX), missing, replace: x.replace, at: x.at };
    });
  }
  // 資料頁清單的待啟用列:不看 sid(手機那一輪寫的也出)、不截支數;replace 草稿放詳情頁(pendingFor),不出列
  function draftList() {
    const used = jobDrafts();
    return triedDrafts().filter((x) => !x.replace && live(x, used)).map((x) => ({ draft: x.cd, name: String(x.doc.name || "").slice(0, 40), at: x.at }));
  }
  // 詳情頁:這筆資料最新一份還沒確認的新版本(agent 用 draft --replace <id> 寫的),沒有回 null
  function pendingFor(id) {
    const used = jobDrafts(), x = triedDrafts().find((d) => d.replace === id && live(d, used));
    return x ? x.cd : null;
  }

  // 啟用過的草稿 → 那筆資料的 id(job.json 的 draft;對話裡那張卡按下去改開詳情,設計定稿 M7)。只拿來帶路,不當權限
  function jobDrafts() {
    const out = new Map();
    let ids = []; try { ids = fs.readdirSync(path.join(opts.ws, "userdata")).filter((n) => ID_RE.test(n)); } catch (_) { return out; }
    for (const id of ids) { try { const d = readJson(path.join(ud(id), "job.json"), JOB_MAX); if (d && typeof d.draft === "string" && DRAFT_RE.test(d.draft) && !out.has(d.draft)) out.set(d.draft, id); } catch (_) { /* 下一支 */ } }
    return out;
  }
  function draftTarget(cd) { return DRAFT_RE.test(cd) ? jobDrafts().get(cd) || null : null; }
  // tmp/collect/ 放超過 7 天的草稿(同 attach.prune 的 tmp/inbound/)
  function prune() {
    let removed = 0;
    try {
      const base = path.join(fs.realpathSync(opts.ws), "tmp", "collect");
      if (fs.realpathSync(path.join(opts.ws, "tmp", "collect")) !== base) return 0;
      const cutoff = now() - DRAFT_KEEP_MS;
      for (const n of fs.readdirSync(base)) {
        if (!DRAFT_RE.test(n)) continue;
        const p = path.join(base, n), st = fs.lstatSync(p);
        if (st.isDirectory() && !st.isSymbolicLink() && st.mtimeMs < cutoff) { fs.rmSync(p, { recursive: true, force: true }); removed++; }
      }
    } catch (_) { /* 目錄不存在 = 沒有草稿 */ }
    return removed;
  }

  /* ud_sc_run 埋點(spec §16):每支 job 最後送過的 started_at 當游標,存在外殼自己的 state(不在 workspace)。
     第一次看到一支 job 從現在起算、不回送歷史;外殼重開讀回游標,不重送也不漏送 */
  function runEvents(cursorFile) {
    let cur = {};
    try { const c = JSON.parse(fs.readFileSync(cursorFile, "utf8")); if (c && typeof c === "object" && !Array.isArray(c)) cur = c; } catch (_) { cur = {}; }
    const events = [], next = {};
    let ids = [];
    try { ids = fs.readdirSync(path.join(opts.ws, "userdata")).filter((n) => ID_RE.test(n)); } catch (_) { ids = []; }
    for (const id of ids) {
      const all = readRuns(id), k = all.findIndex((r) => r.next_at && tpeDay(r.next_at * 1000) === tpeDay(now()));   // 今天還會再試:等它寫回來或過了今天,一格只送一次
      const runs = k < 0 ? all : all.slice(0, k), last = runs.length ? runs[runs.length - 1].started_at : 0;
      // 第一次看到:游標設成現在(還沒跑過的那一支也設,剛啟用的第一次才送得出去;稽核 P2-2),不回送歷史
      if (!Number.isInteger(cur[id])) { next[id] = Math.max(last, Math.floor(now() / 1000)); continue; }
      for (const r of runs) if (r.started_at > cur[id] && !shutEmpty(r)) events.push({ st: r.status, t: r.again || r.trigger });
      next[id] = Math.max(cur[id], last);
    }
    try { fs.mkdirSync(path.dirname(cursorFile), { recursive: true }); fs.writeFileSync(cursorFile + ".tmp", JSON.stringify(next)); fs.renameSync(cursorFile + ".tmp", cursorFile); } catch (_) { /* 下一輪再寫 */ }
    return events;
  }

  return {
    status, job, tryDraft, enable, reconfirm, discard, run, stop, draftCards, draftList, draftTarget, pendingFor, prune, runEvents,
    showDraft: (cd) => (DRAFT_RE.test(cd) ? call(["show-draft", cd]).then(slim) : Promise.resolve({ ok: false, error: "BAD_ARGS" })),
    pause: (id) => (ID_RE.test(id) ? call(["pause", id]).then(slim) : Promise.resolve({ ok: false, error: "BAD_ARGS" })),
    resume: (id) => (ID_RE.test(id) ? call(["resume", id]).then(slim) : Promise.resolve({ ok: false, error: "BAD_ARGS" })),
    log: (id) => (ID_RE.test(id) ? call(["log", id]).then((r) => (r.ok ? { ok: true, log: String(r.log || "").slice(-4096) } : slim(r))) : Promise.resolve({ ok: false, error: "BAD_ARGS" })),
  };
}

module.exports = { createCollect, keyGroups, keyParts, parseCron, cronNext, cronKind, presetCron, cleanRuns, cleanJob, scState, retryAt, PY_COLLECT, ID_RE, DRAFT_RE, LOG_MAX };
