// Blave 電腦版 — 資料頁(接資料批 1:手動更新＋補歷史)的主行程那一半。spec .claude/output/specs/agent-data-sources-2026-12-03.md;
// 畫面 output/designer/data-sources-batch1-2026-12-03/design-additions.md。
//
// 為什麼長這樣:
//   - workspace 的 `userdata/<id>/` 只有一支寫入程式 lib/userdata.py。這裡**讀**可以直接讀(meta.json、rows.jsonl),
//     **寫**一律走 python(`-I -c` 加 sys.path.insert,同 main.js strategyDataNeed;`-I -m lib.userdata` 找不到 lib,稽核 R6)。
//     子行程的環境拿掉 BLAVE_*(表單那條不是 agent 回合:沒有 BLAVE_TURN_ID → src=form),只補 BLAVE_AGENT_LOCAL=1 與呼叫端給的 extraEnv(總開關)。
//   - userdata/ 與 tmp/inbound/ 都是 agent 寫得到的地方:這裡讀回來的東西是不可信輸入,id 過白名單、大小有上限、字只用 textContent 畫。
//   - 補歷史:畫面交位元組(不交路徑,同 attach.js),這裡寫成 tmp/inbound/ud_<隨機>.<副檔名>(系統產生的檔名);agent 只寫欄位對應
//     (<同名>.map.json),摘要與寫入都由 python 從「檔案＋對應」重算(稽核 R5)。關框、拒收、寫完都當下刪檔。
//   - 「用它的策略」= 策略資料夾裡的 .py 出現這筆資料的 id 字面值(同 datasrc.js usage 的掃法,id 有固定前綴＋8 碼,不會誤判)。
//
// 這個檔不 require electron;workspace、python、策略清單、下單狀態都由呼叫端注入(測試用假的)。
const fs = require("fs"), path = require("path"), crypto = require("crypto"), { spawn } = require("child_process");

const ID_RE = /^ud_[a-z0-9]{8}$/;
const INBOUND_RE = /^ud_[a-z0-9]{12}\.(csv|txt|parquet)$/;
const EXTS = ["csv", "txt", "parquet"];
const MAX_BYTES = 5 * 1024 * 1024;           // = lib/userdata.py MAX_BYTES = attach.js ATTACH_MAX_BYTES
const META_MAX = 64 * 1024, ROWS_MAX = 64 * 1024 * 1024, CODE_MAX = 512 * 1024, MAX_SETS = 200;
const NAME_MAX = 40, LABEL_MAX = 40, MAX_FIELDS = 8;
const FREQS = ["daily", "tdays", "weekly", "none"];   // tdays = 每個交易日(收集腳本;n > 3 才算過期,Wei 12-03)
// fetch_mc_bars、lib.mc_data、mcdata = 用戶這台 MultiCharts 的歷史資料(lib/mc_data.py),同樣搬不走
const LOCAL_DATA_RE = /\b(?:fetch_userdata|align_userdata|fetch_mc_bars|lib\.userdata|lib\.collect|lib\.mc_data|mcdata|ud_[a-z0-9]{8})\b|\bfrom\s+lib\s+import\s+[^\n]*\b(?:userdata|collect|mc_data)\b/;
const LAGS = [0, 7, 14, 30, 60];              // 發布延遲的選項(當天／1 週內／2 週內／1 個月內／2 個月內,取上限天數;設計補件 §9)
const CALL_MS = 60 * 1000;
const PY_CALL = "import sys; sys.path.insert(0, sys.argv[1]); from lib.userdata import main; sys.exit(main(sys.argv[2:]))";

/* ── 純邏輯(tests/check_shell_userdata.js 直接 require)── */
// tz 那一天的 YYYY-MM-DD(資料的時區,固定 Asia/Taipei;不用機器時區,spec §5)
function dayIn(tz, ms) {
  const p = new Intl.DateTimeFormat("en-CA", { timeZone: tz || "Asia/Taipei", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(ms));
  const g = (k) => (p.find((x) => x.type === k) || {}).value;
  return `${g("year")}-${g("month")}-${g("day")}`;
}
const dayNum = (s) => Math.round(Date.parse(s + "T00:00:00Z") / 86400000);
const numDay = (n) => new Date(n * 86400000).toISOString().slice(0, 10);
// rows.jsonl 一行一版 → 每個日期 known_at 最晚(同時再看 seq)的那一版
function latestVersions(rows) {
  const out = new Map();
  [...rows].sort((a, b) => (Date.parse(a.known_at) - Date.parse(b.known_at)) || (a.seq - b.seq)).forEach((r) => out.set(r.date, r));
  return out;
}
/* 新鮮度(spec §7.4):n = 今天(資料時區)減最新一列的 date。daily n > 1 過期、weekly n > 7、none 不算。
   missing = 每天的那種從最新一列隔天到今天的日期(詳情頁「{日期}、{日期} 還沒填」);沒有列 = 不算過期(還沒開始填) */
/* 過期(spec §10.3;Wei 12-03 補充:兩種分開算)。daily:日曆日 n > 1;weekly n > 7;none 不過期。
   tdays(每個交易日):照台股交易日算,最新一列之後到今天的交易日超過 3 個才過期;交易日 = 週一到週五扣掉 closed
   (lib 照 lib.data 的台股交易日曆寫的 userdata/.tw_closed.json;讀不到就只扣週末)。n 一律是日曆日(句子講的天數)。
   missing = daily／tdays 從最新一列隔天到今天還沒有的那幾天(tdays 只列交易日)。認不得的 freq 當每天判(稽核 M5) */
function freshness(meta, latest, today, closed) {
  if (!latest) return { n: null, stale: false, latest: null, missing: [] };
  const n = dayNum(today) - dayNum(latest.date);
  const freq = FREQS.includes(meta.freq) ? meta.freq : "daily";
  const off = closed instanceof Set ? closed : new Set();
  const trading = [];
  if (freq === "tdays") for (let d = dayNum(latest.date) + 1; d <= dayNum(today); d++) {
    const wd = new Date(d * 86400000).getUTCDay();
    if (wd !== 0 && wd !== 6 && !off.has(numDay(d))) trading.push(numDay(d));
  }
  const stale = freq === "daily" ? n > 1 : freq === "tdays" ? trading.length > 3 : freq === "weekly" ? n > 7 : false;
  const missing = [];
  if (stale && freq === "daily") for (let d = dayNum(latest.date) + 1; d <= dayNum(today); d++) missing.push(numDay(d));
  if (stale && freq === "tdays") missing.push(...trading);
  return { n, stale, latest: latest.date, missing };
}
// 晚填(spec §5 N1):存檔時刻那種列,known_at 比「date 隔天 00:00(資料時區)」晚至少一天
function isLate(r, tzOffsetMin) {
  if (r.assumed) return false;
  const end = Date.parse(r.date + "T00:00:00Z") + 86400000 - tzOffsetMin * 60000;
  return Date.parse(r.known_at) - end >= 86400000;
}
/* 「什麼時候知道」那一欄的標記,一列最多一個,照這個順序取(設計補件 §11):補登 → 晚填 → 對話寫入 → 改過。
   r = 那個日期現在的版本;first = 第一版(晚填看的是第一次填的時候,後來的改值不算晚填) */
function rowTag(r, versions, tzOffsetMin, first) {
  if (r.assumed) return "assumed";
  if (isLate(first || r, tzOffsetMin)) return "late";
  if (r.src === "chat") return "chat";
  if (versions > 1) return "revised";
  return null;
}
/* 這次寫入會不會有列套用「隔天」假設、而且要先問發布延遲(同 lib/userdata.py add_rows / needs_publish;spec §5、12-03 主 session 裁定):
   只有會被套假設的列(早於這筆資料建立那天、還沒有值的日期)才問;那時期間資料(間距中位數 > 1 天)、不到 3 個日期、或每週的 → 問 */
function medianGap(days) {
  const ds = [...new Set(days)].map(dayNum).sort((a, b) => a - b), g = [];
  for (let i = 1; i < ds.length; i++) g.push(ds[i] - ds[i - 1]);
  if (!g.length) return null;
  g.sort((a, b) => a - b); const k = g.length >> 1;
  return g.length % 2 ? g[k] : (g[k - 1] + g[k]) / 2;
}
function needsPublish(meta, haveDates, newDates, born) {
  // 會套假設的 = 還沒有值、而且早於這筆資料建立那天的日期(B1,Wei 12-03;同 lib/userdata.py _kind_for)
  const have = new Set(haveDates);
  const assumes = newDates.some((d) => !have.has(d) && d < born);
  if (!assumes) return false;
  const all = haveDates.concat(newDates), gap = medianGap(all);
  return meta.freq === "weekly" || new Set(all).size < 3 || gap === null || gap > 1;
}
/* 貼上的 TSV(試算表複製出來)→ [{ date, values: [字串…] }]。第一欄日期(YYYY-MM-DD、YYYY/MM/DD、YYYY/M/D),其餘欄依序是數值;
   第一列不是日期就當表頭略過。回 { rows, bad }:bad = 認不出的列數 */
function parsePaste(text) {
  const rows = []; let bad = 0;
  String(text == null ? "" : text).split(/\r?\n/).forEach((line, i) => {
    if (!line.trim()) return;
    const cells = line.split("\t").map((c) => c.trim());
    const m = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(cells[0] || "");
    if (!m) { if (i > 0) bad++; return; }
    const d = `${m[1]}-${m[2].padStart(2, "0")}-${m[3].padStart(2, "0")}`;
    if (isNaN(Date.parse(d + "T00:00:00Z")) || numDay(dayNum(d)) !== d) { bad++; return; }
    rows.push({ date: d, values: cells.slice(1).map((c) => c.replace(/,/g, "")) });
  });
  return { rows, bad };
}
// 照補的段落(forced 的列連續日期合成一段)→ [[起, 迄]]
function forcedSpans(latestByDate) {
  const days = [...latestByDate.values()].filter((r) => r.forced).map((r) => r.date).sort();
  const out = [];
  for (const d of days) { const last = out[out.length - 1]; if (last && dayNum(d) - dayNum(last[1]) <= 7) last[1] = d; else out.push([d, d]); }
  return out;
}
// 下單中的策略用到的過期資料(自動下單頁那一句;設計補件 §3:只算正在下單、有金額的策略)
function tradeStale(list, amounts) {
  return list.filter((s) => s.stale && s.usedBy.some((u) => Number(amounts && amounts[u.name]) > 0));
}
// 這筆資料建立那天(資料時區;同 lib/userdata.py _born_day):讀不到、或寫在未來(時鐘亂掉、被改過)當成今天
function bornDay(meta, ms) {
  const c = Date.parse((meta && meta.created_at) || "");
  return isFinite(c) && c <= ms ? dayIn(meta.tz, c) : dayIn(meta && meta.tz, ms);
}
// 腳本資料抓不到(清單「失敗」那幾種)/ 要出舊資料句的資料(過期,或腳本抓不到而且已經有值)
const scFailed = (s) => !!(s && s.sc && s.sc.state === "fail");
const isOld = (s) => !!(s && (s.stale || (scFailed(s) && s.latest)));
const TW_CLOSED_MAX = 40;
function twClosedFrom(read) {
  let d; try { d = JSON.parse(read()); } catch (_) { return new Set(); }
  const years = Array.isArray(d && d.years) ? d.years.filter((y) => Number.isInteger(y)) : [];
  const out = new Set(), per = new Map();
  for (const x of Array.isArray(d && d.closed) ? d.closed : []) {
    if (typeof x !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(x) || numDay(dayNum(x)) !== x) continue;
    const y = Number(x.slice(0, 4)), wd = new Date(dayNum(x) * 86400000).getUTCDay();
    if (!years.includes(y) || wd === 0 || wd === 6) continue;
    out.add(x); per.set(y, (per.get(y) || 0) + 1);
  }
  return [...per.values()].some((n) => n > TW_CLOSED_MAX) ? new Set() : out;
}
/* ── 純邏輯到此 ── */

function tzOffsetMin(tz, ms) {
  // Asia/Taipei 是 +480;其他時區(這一批不開放)照 Intl 算當下的位移
  const p = new Intl.DateTimeFormat("en-US", { timeZone: tz || "Asia/Taipei", timeZoneName: "longOffset" }).formatToParts(new Date(ms));
  const m = /GMT([+-])(\d{2}):?(\d{2})?/.exec((p.find((x) => x.type === "timeZoneName") || {}).value || "");
  return m ? (m[1] === "-" ? -1 : 1) * (Number(m[2]) * 60 + Number(m[3] || 0)) : 480;
}

/* opts:{ ws, python, strategies() → [{ name, displayName, dir }], trading() → { live, amounts, cfgNull }, now?, spawnFn? } */
function createUserData(opts) {
  const now = opts.now || (() => Date.now());
  const base = () => path.join(opts.ws, "userdata");
  const inbound = () => path.join(opts.ws, "tmp", "inbound");
  // 這個行程自己寫進 tmp/inbound/ 的檔 → sha256:plan／apply 前比對,agent 在上傳到摘要之間改寫資料檔也擋得到(稽核 S1 建議)
  const written = new Map();
  const warned = new Set(), log = opts.log || (() => {});
  const sha = (p) => { try { return crypto.createHash("sha256").update(fs.readFileSync(p)).digest("hex"); } catch (_) { return null; } };
  const untouched = (file, p) => written.has(file) && sha(p) === written.get(file);

  function readCapped(p, cap) {
    const st = fs.lstatSync(p);
    if (!st.isFile() || st.size > cap) throw new Error("BAD_FILE");
    return fs.readFileSync(p, "utf8");
  }
  function readSet(id) {
    if (!ID_RE.test(id)) return null;
    const dir = path.join(base(), id);
    try { if (!fs.lstatSync(dir).isDirectory()) return null; } catch (_) { return null; }
    let meta;
    try { meta = JSON.parse(readCapped(path.join(dir, "meta.json"), META_MAX)); } catch (_) { return { id, broken: true }; }
    if (!meta || meta.id !== id || typeof meta.name !== "string" || !Array.isArray(meta.fields)) return { id, broken: true };
    let rows = [];
    try {
      rows = readCapped(path.join(dir, "rows.jsonl"), ROWS_MAX).split("\n").filter((l) => l.trim()).map((l) => JSON.parse(l))
        .filter((r) => r && typeof r.date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(r.date) && typeof r.known_at === "string" && r.values && typeof r.values === "object");
    } catch (e) { if (e.code !== "ENOENT") return { id, broken: true }; }
    const fields = meta.fields.filter((f) => f && typeof f.key === "string").slice(0, MAX_FIELDS)
      .map((f) => ({ key: f.key, label: String(f.label || f.key).slice(0, LABEL_MAX) }));
    if (!FREQS.includes(meta.freq) && !warned.has(id)) { warned.add(id); log(`userdata: ${id} has an unknown freq — judged as daily`); }
    const freq = FREQS.includes(meta.freq) ? meta.freq : String(meta.freq == null ? "" : meta.freq).slice(0, 16);
    const kind = meta.kind === "script" ? "script" : "manual";
    return { id, meta: { id, name: meta.name.slice(0, NAME_MAX), freq, kind, tz: meta.tz || "Asia/Taipei", fields, created_at: meta.created_at || null }, rows };
  }
  function ids() {
    try { return fs.readdirSync(base()).filter((n) => ID_RE.test(n)).sort().slice(0, MAX_SETS); } catch (_) { return []; }
  }
  // 哪些策略的程式碼裡出現這些 id(資料夾裡所有 .py,同 datasrc.js stratUses 的掃法)
  function stratList() { try { return (opts.strategies && opts.strategies()) || []; } catch (_) { return []; } }   // 讀不到就當沒有人用
  // 一支策略資料夾裡全部 .py 的內容(最多 50 支、每支 ≤ CODE_MAX、只認一般檔);讀不到回 null
  function codeOf(dir) {
    let code = "";
    try {
      for (const f of fs.readdirSync(dir).filter((x) => x.endsWith(".py")).slice(0, 50)) {
        const st = fs.lstatSync(path.join(dir, f)); if (st.isFile() && st.size <= CODE_MAX) code += fs.readFileSync(path.join(dir, f), "utf8");
      }
    } catch (_) { return null; }
    return code;
  }
  function usage(idList) {
    const out = new Map(idList.map((n) => [n, []]));
    for (const s of stratList()) {
      const code = codeOf(s.dir); if (code == null) continue;
      for (const n of idList) if (code.includes(n)) out.get(n).push({ name: s.name, label: String(s.displayName || s.name).slice(0, 80) });
    }
    return out;
  }
  const UNREAD = "UNREAD";
  function tradingNow() {
    try { const t = opts.trading && opts.trading(); if (!t || !t.live) return null; if (t.cfgNull) return UNREAD; return t.amounts && typeof t.amounts === "object" ? t.amounts : {}; }
    catch (_) { return null; }
  }
  // 台股休市日(lib.collect 照 lib.data 的交易日曆寫;只有「每個交易日」用得到)。讀不到 = 空集合,只扣週末。
  // 這個檔在 workspace(agent 寫得到):只認 years 範圍內的平日,任一年超過 TW_CLOSED_MAX 天就整份不用(把平日全寫成休市
  // 會讓資料永遠不過期;台股一年平日休市約 15–20 天;稽核複審 P3)
  function twClosed() { return twClosedFrom(() => readCapped(path.join(base(), ".tw_closed.json"), 64 * 1024)); }
  function summary(s, use, closed) {
    const lv = latestVersions(s.rows), dates = [...lv.keys()].sort(), latest = dates.length ? lv.get(dates[dates.length - 1]) : null;
    const today = dayIn(s.meta.tz, now());
    const f = freshness(s.meta, latest, today, s.meta.freq === "tdays" ? (closed || twClosed()) : null);
    const sc = s.meta.kind === "script" && opts.collect ? opts.collect.status(s.id, f.stale) : null;
    return { id: s.id, name: s.meta.name, freq: s.meta.freq, kind: s.meta.kind, fields: s.meta.fields, latest: latest ? { date: latest.date, values: latest.values } : null,
      count: lv.size, n: f.n, stale: f.stale, missing: f.missing, usedBy: use, sc };
  }

  function call(args, input) {
    return new Promise((done) => {
      if (!opts.python || !fs.existsSync(opts.python)) return done({ ok: false, error: "NO_ENGINE" });
      const env = {};
      for (const [k, v] of Object.entries(process.env)) if (!k.startsWith("BLAVE_")) env[k] = v;
      env.BLAVE_AGENT_LOCAL = "1"; env.PYTHONIOENCODING = "utf-8"; Object.assign(env, opts.extraEnv);
      let child, out = "", finished = false;
      const finish = (r) => { if (finished) return; finished = true; clearTimeout(tm); done(r); };
      try { child = (opts.spawnFn || spawn)(opts.python, ["-I", "-c", PY_CALL, opts.ws, ...args], { cwd: opts.ws, env, stdio: ["pipe", "pipe", "ignore"], windowsHide: true }); }
      catch (_) { return done({ ok: false, error: "SPAWN_FAILED" }); }   // EPERM 是同步 throw(shell/CLAUDE.md)
      const tm = setTimeout(() => { try { child.kill(); } catch (_) { /* 已經結束 */ } finish({ ok: false, error: "TIMEOUT" }); }, CALL_MS);
      child.stdout.on("data", (b) => { if (out.length < 4 * 1024 * 1024) out += b; });
      child.on("error", () => finish({ ok: false, error: "SPAWN_FAILED" }));
      child.on("close", () => {
        const line = out.trim().split("\n").pop() || "";
        let r = null; try { r = JSON.parse(line); } catch (_) { r = null; }
        finish(r && typeof r === "object" ? r : { ok: false, error: "BAD_OUTPUT" });
      });
      try { child.stdin.end(input == null ? "" : input); } catch (_) { /* 子行程已經死了:close 會收 */ }
    });
  }
  // 錯誤只往上交代號(訊息裡可能有路徑)
  const slim = (r) => (r && r.ok ? r : { ok: false, error: r && typeof r.error === "string" ? r.error : "FAILED" });

  function inboundDirOk() {
    const want = path.join(fs.realpathSync(opts.ws), "tmp", "inbound");
    fs.mkdirSync(inbound(), { recursive: true });
    return fs.realpathSync(inbound()) === want ? want : null;
  }
  function inboundPath(file) {
    if (typeof file !== "string" || !INBOUND_RE.test(file)) return null;
    let dir; try { dir = inboundDirOk(); } catch (_) { return null; }
    return dir ? path.join(dir, file) : null;
  }
  function discard(file) {
    const p = inboundPath(file); if (!p) return false;
    for (const f of [p, p.replace(/\.(csv|txt|parquet)$/, ".map.json")]) { try { fs.unlinkSync(f); } catch (_) { /* 本來就沒有 */ } }
    written.delete(file);
    return true;
  }

  return {
    // 這支策略用到哪幾筆資料(判準同 usage:資料夾裡的 .py 出現這台電腦上某筆資料的 id 字面值)。送上雲端前擋用(雲端主機讀不到這台電腦的資料)
    strategyUses(name) {
      const s = stratList().find((x) => x && x.name === name); if (!s) return [];
      const code = codeOf(s.dir); if (code == null) return [];
      return ids().filter((n) => code.includes(n));
    },
    /* 送上雲端前擋(spec data-sources-scripts §12-2):同一套掃法(codeOf),判準多了讀用戶資料的寫法本身——
       fetch_userdata、align_userdata、lib.userdata、lib.collect、from lib import … userdata／collect,以及任何 ud_ id 字面值
       (不只這台電腦現有的)。讀不到策略檔 = 不擋(雲端收件端 missing_modules(local=False) 還有一道) */
    usesLocalData(name) {
      const s = stratList().find((x) => x && x.name === name); if (!s) return false;
      const code = codeOf(s.dir); if (code == null) return false;
      return LOCAL_DATA_RE.test(code);
    },
    /* 收集腳本用到的金鑰(資料頁金鑰區「用到它的」;datasrc.js list 的 scripts):[{ id, label: 資料名, keys: [DATA_…] }]。
       只讀 meta.json 與 job.json(不讀資料列);名字只拿來顯示,一律 textContent */
    scriptKeys() {
      if (!opts.collect) return [];
      const out = [];
      for (const id of ids()) {
        const j = opts.collect.job(id); if (!j || !j.keys.length) continue;
        let m = null; try { m = JSON.parse(readCapped(path.join(base(), id, "meta.json"), META_MAX)); } catch (_) { continue; }
        if (m && m.id === id && m.kind === "script" && typeof m.name === "string") out.push({ id, label: m.name.slice(0, NAME_MAX), keys: j.keys.map((k) => k.name) });
      }
      return out;
    },
    list() {
      const sets = ids().map(readSet).filter((s) => s && !s.broken);
      const use = usage(sets.map((s) => s.id)), closed = sets.some((s) => s.meta.freq === "tdays") ? twClosed() : null;
      return { ok: true, sets: sets.map((s) => summary(s, use.get(s.id), closed)).sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0)) };
    },
    detail(id) {
      const s = readSet(id); if (!s) return { ok: false, error: "NOT_FOUND" }; if (s.broken) return { ok: false, error: "BROKEN" };
      const lv = latestVersions(s.rows), off = tzOffsetMin(s.meta.tz, now());
      const byDate = new Map(); [...s.rows].sort((a, b) => (Date.parse(a.known_at) - Date.parse(b.known_at)) || (a.seq - b.seq)).forEach((r) => { if (!byDate.has(r.date)) byDate.set(r.date, []); byDate.get(r.date).push(r); });
      const dates = [...lv.keys()].sort().reverse();
      const rows = dates.map((d) => { const r = lv.get(d), vs = byDate.get(d); return { date: d, values: r.values, known_at: r.known_at, tag: rowTag(r, vs.length, off, vs[0]), forced: !!r.forced }; });
      // 修改紀錄:同一個日期的後一版對前一版(依 known_at)
      const revisions = [];
      for (const [d, vs] of byDate) for (let i = 1; i < vs.length; i++) revisions.push({ at: vs[i].known_at, date: d, from: vs[i - 1].values, to: vs[i].values });
      revisions.sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
      const sum = summary(s, usage([id]).get(id));
      if (sum.sc && !sum.sc.broken && opts.collect.pendingFor) sum.sc.pending = opts.collect.pendingFor(id);   // 只有詳情頁要「新版本還沒確認」
      return { ok: true, ...sum, rows, revisions: revisions.slice(0, 50), earliest: dates.length ? dates[dates.length - 1] : null, spans: forcedSpans(lv), born: bornDay(s.meta, now()),
        seq: s.rows.reduce((m, r) => Math.max(m, r.seq || 0), 0), today: dayIn(s.meta.tz, now()) };
    },
    // 回合開始時各筆資料的最大 seq(結果卡用;畫面不知道 runtime 的 BLAVE_TURN_ID,所以用「這一輪開始之後多出來、由 agent 寫的列」)
    snap() { const out = {}; for (const id of ids()) { const s = readSet(id); if (s && !s.broken) out[id] = s.rows.reduce((m, r) => Math.max(m, r.seq || 0), 0); } return out; },
    /* 回合結束:snap 之後多出來、由這條對話(sid = 那一輪的 BLAVE_CHAT_SID,lib 寫進每一列)的 agent 回合寫的列。
       並行的別條對話(含補歷史開出來的那條)寫的不算(稽核 G1);表單那條沒有 sid。
       對話寫入 → { kind: "write", date, values, prev };對話補歷史(src file:…)→ { kind: "fill", start, end, count, forced } */
    turnRows(snapIn, sid) {
      const snapObj = snapIn && typeof snapIn === "object" && !Array.isArray(snapIn) ? snapIn : null;
      if (!snapObj || typeof sid !== "string" || !/^[A-Za-z0-9_-]{1,64}$/.test(sid)) return [];
      const out = [];
      for (const id of ids()) {
        const s = readSet(id); if (!s || s.broken) continue;
        const base = Number.isInteger(snapObj[id]) ? snapObj[id] : 0;
        const fresh = s.rows.filter((r) => (r.seq || 0) > base && typeof r.turn === "string" && r.turn && r.sid === sid);
        if (!fresh.length) continue;
        const turn = fresh[fresh.length - 1].turn, mine = fresh.filter((r) => r.turn === turn);
        const lv = latestVersions(s.rows.filter((r) => !mine.includes(r))), files = mine.filter((r) => String(r.src || "").startsWith("file:"));
        if (files.length) {
          const ds = files.map((r) => r.date).sort();
          out.push({ id, name: s.meta.name, kind: "fill", start: ds[0], end: ds[ds.length - 1], count: files.length, forced: files.some((r) => r.forced) });
          continue;
        }
        const r = mine[mine.length - 1], prevDate = [...lv.keys()].filter((d) => d < r.date).sort().pop();
        out.push({ id, name: s.meta.name, kind: "write", date: r.date, values: r.values, fields: s.meta.fields, prev: prevDate ? { date: prevDate, values: lv.get(prevDate).values } : null });
      }
      return out.slice(0, 5);
    },
    // 這幾支策略用到、而且過期的資料(策略頁那一句、自動下單頁那一句)
    // 這幾支策略用到、而且過期的資料(策略頁那一句、自動下單頁那一句)。腳本資料抓不到(失敗三種任一)也算,句子換成「抓不到」(spec §10.4)
    stale(names) {
      const want = Array.isArray(names) ? new Set(names.filter((n) => typeof n === "string")) : null;
      const r = this.list();
      return r.sets.filter((s) => isOld(s) && (!want || s.usedBy.some((u) => want.has(u.name))))
        .map((s) => ({ id: s.id, name: s.name, n: s.n, latest: s.latest ? s.latest.date : null, usedBy: s.usedBy.map((u) => u.name), kind: s.kind, failed: scFailed(s) }));
    },
    tradeStale() {
      const amounts = tradingNow(); if (!amounts || amounts === UNREAD) return [];
      return tradeStale(this.list().sets.map((s) => ({ ...s, stale: isOld(s) })), amounts)
        .map((s) => ({ id: s.id, name: s.name, n: s.n, latest: s.latest ? s.latest.date : null, kind: s.kind, failed: scFailed(s) }));
    },
    /* 新增(表單):{ name, freq, fields: [標籤…], rows?: [{ date, values: [字串…] }], publish?: 天數 }。先建,再寫第一筆／貼上的列;
       寫失敗就把剛建的整筆刪掉(不留一筆半套的資料),錯誤原樣交回(NEED_PUBLISH = 要問發布延遲) */
    async create(input) {
      const i = input && typeof input === "object" ? input : {};
      const name = typeof i.name === "string" ? i.name.trim() : "";
      if (!name || name.length > NAME_MAX || /[\u0000-\u001f\u007f]/.test(name)) return { ok: false, error: "BAD_NAME" };
      if (!FREQS.includes(i.freq)) return { ok: false, error: "BAD_FREQ" };
      const labels = Array.isArray(i.fields) ? i.fields.map((x) => String(x == null ? "" : x).trim()) : [];
      if (!labels.length || labels.length > MAX_FIELDS || labels.some((l) => !l || l.length > LABEL_MAX || /[\u0000-\u001f\u007f:]/.test(l))) return { ok: false, error: "BAD_FIELD" };
      if (this.list().sets.some((s) => s.name === name)) return { ok: false, error: "NAME_DUP" };
      const entries = rowsIn(i.rows, labels.map((_, k) => "f" + (k + 1)));
      if (entries === null) return { ok: false, error: "BAD_ROWS" };
      if (i.publish != null && !LAGS.includes(i.publish)) return { ok: false, error: "BAD_PUBLISH" };
      const fieldArgs = labels.flatMap((l, k) => ["--field", `f${k + 1}:${l}`]);
      const c = await call(["create", "--name", name, "--freq", i.freq, ...fieldArgs]);
      if (!c.ok) return slim(c);
      if (entries.length) {
        const a = await call(["add", c.id, "--rows", "-", "--source", "form", ...(i.publish != null ? ["--publish", String(i.publish)] : [])], JSON.stringify(entries));
        if (!a.ok) { await call(["delete", c.id]); return slim(a); }
      }
      return { ok: true, id: c.id };
    },
    // 加一筆／改一筆／貼多列(詳情頁):{ id, rows: [{ date, values: { key: 字串 } }], publish? }
    async add(input) {
      const i = input && typeof input === "object" ? input : {};
      const s = readSet(i.id); if (!s || s.broken) return { ok: false, error: "NOT_FOUND" };
      if (s.meta.kind === "script") return { ok: false, error: "SCRIPT_DATA" };   // 腳本抓的不能手動填(lib 也擋)
      const keys = s.meta.fields.map((f) => f.key);
      const entries = rowsIn(i.rows, keys);
      if (!entries || !entries.length) return { ok: false, error: "BAD_ROWS" };
      if (i.publish != null && !LAGS.includes(i.publish)) return { ok: false, error: "BAD_PUBLISH" };
      return slim(await call(["add", i.id, "--rows", "-", "--source", "form", ...(i.publish != null ? ["--publish", String(i.publish)] : [])], JSON.stringify(entries)));
    },
    needsPublish(input) {
      const i = input && typeof input === "object" ? input : {};
      const meta = { freq: FREQS.includes(i.freq) ? i.freq : "none" };
      let have = [], tz = "Asia/Taipei", born = null;
      if (i.id) {
        const s = readSet(i.id); if (!s || s.broken) return false;
        meta.freq = s.meta.freq; tz = s.meta.tz; have = [...latestVersions(s.rows).keys()];
        born = bornDay(s.meta, now());
      }
      const dates = Array.isArray(i.dates) ? i.dates.filter((d) => typeof d === "string" && /^\d{4}-\d{2}-\d{2}$/.test(d)).slice(0, 500000) : [];
      return needsPublish(meta, have, dates, born || dayIn(tz, now()));   // 新開一筆:建立那天就是今天
    },
    blockers(id) {
      if (!ID_RE.test(id)) return { ok: false, error: "BAD_ARGS" };
      const users = usage([id]).get(id), amounts = tradingNow();
      if (amounts === UNREAD && users.length) return { ok: true, state: "unread", users: users.map((u) => u.label) };
      const live = amounts ? users.filter((u) => Number(amounts[u.name]) > 0).map((u) => u.label) : [];
      return { ok: true, state: live.length ? "live" : users.length ? "used" : "free", users: users.map((u) => u.label), live };
    },
    // 刪除:按下去當下再查一次(畫面開框時查過,中間可能有人啟動下單)
    async remove(id) {
      const b = this.blockers(id); if (!b.ok) return b;
      if (b.state === "unread") return { ok: false, error: "CONFIG_UNREADABLE" };
      if (b.state === "live") return { ok: false, error: "IN_USE", names: b.live };
      return slim(await call(["delete", id]));
    },
    async rename(id, name) { if (!ID_RE.test(id)) return { ok: false, error: "BAD_ARGS" }; return slim(await call(["rename", id, "--name", String(name || "")])); },
    /* 補歷史第一步:畫面交 { ext, data(base64) },這裡檢查副檔名、大小、Excel 魔數,寫成 tmp/inbound/ud_<12 碼>.<副檔名>('wx' 不覆寫、不跟 symlink)。
       回 { ok, file } 或 { ok: false, error: EXCEL | TOO_BIG | BAD_TYPE | SAVE_FAILED } */
    inbound(input) {
      const i = input && typeof input === "object" ? input : {};
      const ext = String(i.ext || "").toLowerCase();
      if (["xlsx", "xls", "xlsm"].includes(ext)) return { ok: false, error: "EXCEL" };
      if (!EXTS.includes(ext)) return { ok: false, error: "BAD_TYPE" };
      if (typeof i.data !== "string" || i.data.length > Math.ceil(MAX_BYTES / 3) * 4 + 4 || !/^[A-Za-z0-9+/]*={0,2}$/.test(i.data)) return { ok: false, error: "TOO_BIG" };
      const bytes = Buffer.from(i.data, "base64");
      if (!bytes.length) return { ok: false, error: "BAD_TYPE" };
      if (bytes.length > MAX_BYTES) return { ok: false, error: "TOO_BIG" };
      const head = bytes.subarray(0, 8);
      if ((head[0] === 0x50 && head[1] === 0x4b && head[2] === 3 && head[3] === 4) || head.equals(Buffer.from([0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1]))) return { ok: false, error: "EXCEL" };
      let dir; try { dir = inboundDirOk(); } catch (_) { dir = null; }
      if (!dir) return { ok: false, error: "SAVE_FAILED" };
      const file = "ud_" + crypto.randomBytes(9).toString("base64").replace(/[^a-z0-9]/gi, "").toLowerCase().padEnd(12, "0").slice(0, 12) + "." + ext;
      try { fs.writeFileSync(path.join(dir, file), bytes, { flag: "wx" }); } catch (_) { return { ok: false, error: "SAVE_FAILED" }; }
      written.set(file, crypto.createHash("sha256").update(bytes).digest("hex"));
      return { ok: true, file };
    },
    hasMap(file) { const p = inboundPath(file); if (!p) return false; try { return fs.lstatSync(p.replace(/\.(csv|txt|parquet)$/, ".map.json")).isFile(); } catch (_) { return false; } },
    hasFile(file) { const p = inboundPath(file); if (!p) return false; try { return fs.lstatSync(p).isFile(); } catch (_) { return false; } },
    /* 摘要:python 從檔案＋agent 的欄位對應＋用戶在框裡答的發布延遲重算(o.publish = LAGS 之一;不寫回 map,稽核 M1)。
       回的 hash 由畫面留著,apply 時原樣帶回:檔案、對應、這筆資料或答案中間有變就 CHANGED(稽核 S1) */
    async plan(id, file, o) {
      const p = inboundPath(file); if (!p || !ID_RE.test(id)) return { ok: false, error: "BAD_ARGS" };
      const x = o && typeof o === "object" ? o : {};
      if (x.publish != null && !LAGS.includes(x.publish)) return { ok: false, error: "BAD_ARGS" };
      if (!untouched(file, p)) { discard(file); return { ok: false, error: "CHANGED" }; }   // 不是這個行程寫的那份(或被改過)
      const r = await call(["plan", id, p, p.replace(/\.(csv|txt|parquet)$/, ".map.json"), ...(x.publish != null ? ["--publish", String(x.publish)] : [])]);
      return r.ok ? r : slim(r);
    },
    async apply(id, file, o) {
      const p = inboundPath(file); if (!p || !ID_RE.test(id)) return { ok: false, error: "BAD_ARGS" };
      const x = o && typeof o === "object" ? o : {};
      if (!untouched(file, p)) { discard(file); return { ok: false, error: "CHANGED" }; }
      const args = ["apply", id, p, p.replace(/\.(csv|txt|parquet)$/, ".map.json"), "--source", "form"];
      if (x.forced === true) args.push("--forced");
      if (x.confirmColumn === true) args.push("--confirm-column");
      if (typeof x.expect === "string" && /^[0-9a-f]{64}$/.test(x.expect)) args.push("--expect", x.expect); else return { ok: false, error: "BAD_ARGS" };
      if (x.publish != null) { if (!LAGS.includes(x.publish)) return { ok: false, error: "BAD_ARGS" }; args.push("--publish", String(x.publish)); }
      const r = await call(args);
      if (r.ok) written.delete(file);   // 寫完 lib 已刪檔
      return r.ok ? r : slim(r);
    },
    discard,
  };
}
// 畫面交來的列 → lib/userdata.py 要的 [{ date, values: { key: number } }];形狀不對回 null。空值的欄跳過、整列沒值就丟掉
function rowsIn(rows, keys) {
  if (rows == null) return [];
  if (!Array.isArray(rows) || rows.length > 500000) return null;
  const out = [];
  for (const r of rows) {
    if (!r || typeof r !== "object" || typeof r.date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(r.date)) return null;
    const vals = {};
    const src = Array.isArray(r.values) ? r.values.map((v, k) => [keys[k], v]) : Object.entries(r.values || {});
    for (const [k, v] of src) {
      if (!keys.includes(k)) return null;
      const s = String(v == null ? "" : v).replace(/,/g, "").trim();
      if (!s) continue;
      const n = Number(s);
      if (!isFinite(n)) return null;
      vals[k] = n;
    }
    if (Object.keys(vals).length) out.push({ date: r.date, values: vals });
  }
  return out;
}

module.exports = { createUserData, bornDay, LOCAL_DATA_RE, isOld, scFailed, twClosedFrom, TW_CLOSED_MAX, ID_RE, INBOUND_RE, MAX_BYTES, LAGS, FREQS, dayIn, latestVersions, freshness, isLate, rowTag, needsPublish, medianGap, parsePaste, forcedSpans, tradeStale, rowsIn, PY_CALL };
