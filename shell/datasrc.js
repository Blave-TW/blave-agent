// Blave 電腦版 — 自帶資料來源(BYO Data)的金鑰(主行程用)。資料頁金鑰區與加金鑰框的後半(0.1.71 從 設定 › 資料來源 搬過來)。
// 設計:blave-canon output/designer/mockup-desktop-telemetry-and-datasrc-2026-09.html 的 B;字串 src.*。
//
// 為什麼長這樣:
//   - 金鑰寫進 workspace 的 `.env`,名字是 DATA_<來源>_<欄位>——agent 和策略程式本來就要讀得到(這是給它們抓資料用的)。
//     機器端(runtime/command_listener.py 的 _is_data_cred_id)把 DATA_ 開頭的 id 一律當「不是交易所」:不驅逐、不進綁定清單、
//     不排程、不讀帳戶。所以這裡的東西**永遠不會被拿去下單**——前提是名字真的落在那個命名空間裡,見 venueShaped()。
//   - 只動自己那一塊(前後兩行標記包起來),同 main.js 的 syncDataEnv:交易所金鑰、用戶手放的東西一律原樣保留。
//   - `.env` 是 agent 寫得到的檔:這裡讀回來的名稱是不可信輸入,過了白名單才往上交;**值永遠不往上交**(連長度都不交)。
//   - 讀-改-寫要拿 `.env.lock`(同 command_listener._env_lock 的 flock):常駐程式綁交易所時也在改同一個檔。Node 沒有 flock,
//     所以借 venv 的 python 拿著鎖、我們在它拿著的期間同步做完讀-改-寫;python 的 stdin 一關就放鎖(主行程死了也會放)。
//     還沒有 venv = 還沒有常駐程式 = 沒有人跟我們搶,不拿鎖。
//
// 這個檔不 require electron;檔案系統、鎖、策略清單、下單狀態都由呼叫端注入(測試用假的)。
const fs = require("fs"), path = require("path"), { spawn } = require("child_process");
const wsfile = require("./wsfile");

const BEGIN = "# >>> blave desktop data sources (managed, do not edit) >>>";
const END = "# <<< blave desktop data sources <<<";
const SRC_RE = /^[A-Z0-9]{1,24}$/, FIELD_RE = /^[A-Z][A-Z0-9_]{0,31}$/;
const MAX_SOURCES = 32, MAX_FIELDS = 8, VALUE_MAX = 512, CODE_MAX = 512 * 1024;
// 交易所金鑰的形狀是 {ID}_API_KEY + {ID}_SECRET_KEY / _PASSWORD / _PASSPHRASE(command_listener._CRED_ENV_RE)
const VENUE_SUFFIX = ["_API_KEY", "_SECRET_KEY", "_PASSWORD", "_PASSPHRASE"];

const envName = (src, field) => `DATA_${src}_${field}`;
/* 這個變數名會不會被機器端讀成交易所金鑰:去掉金鑰尾碼之後的 id 不是 DATA_ 開頭就會。
   來源 API + 欄位 KEY = DATA_API_KEY,那是「名叫 DATA 的自訂交易所」的金鑰名;配上 DATA_SECRET_KEY 就成了一個綁定。 */
function venueShaped(name) {
  const suf = VENUE_SUFFIX.find((s) => name.endsWith(s));
  return !!suf && !name.slice(0, -suf.length).startsWith("DATA_");
}
// 回 null = 合法;否則回錯誤代號(renderer 對到 src.err*)
function checkName(name) {
  if (typeof name !== "string" || !name) return "NAME_EMPTY";
  if (!SRC_RE.test(name)) return "NAME_FORMAT";
  if (name.startsWith("DATA")) return "NAME_RESERVED";
  return null;
}
function checkField(src, field) {
  if (typeof field !== "string" || !FIELD_RE.test(field)) return "FIELD_FORMAT";
  if (venueShaped(envName(src, field))) return "FIELD_RESERVED";
  return null;
}
/* 值:頭尾空白去掉(貼上常帶換行)之後,只收看得見的 ASCII,而且不含會讓 python-dotenv 讀出別的東西的字——
   單引號(我們用單引號包)、反斜線(單引號裡唯一的跳脫字元)、`${`(dotenv 會代換變數)。一個換行就能在 .env 多塞一行設定。 */
function cleanValue(v) {
  if (typeof v !== "string") return null;
  const s = v.trim();
  if (!s || s.length > VALUE_MAX || !/^[\x21-\x7e]+$/.test(s) || /['\\]/.test(s) || s.includes("${")) return null;
  return s;
}

/* .env 全文 → { outside: 我們那塊以外的行, sources: Map<來源, { added, fields: Map<欄位, 原樣的那一行> }> }。
   塊裡認不得的非註解行不丟(可能是別人手放進去的金鑰):搬到塊外面原樣留著。 */
function parse(text) {
  const outside = [], sources = new Map();
  let inBlock = false;
  for (const l of String(text || "").split(/\r?\n/)) {
    const s = l.trim();
    if (s === BEGIN) { inBlock = true; continue; }
    if (s === END) { inBlock = false; continue; }
    if (!inBlock) { outside.push(l); continue; }
    // 我們的結尾行不見了(截斷的寫入、被人刪掉)而後面接著別人的塊:遇到任何 `# >>>` / `# <<<` 標記就當這一塊到此為止,
    // 那一行原樣留在塊外。不這樣做的話 syncDataEnv 那一塊的兩行標記會被當成塊內的註解丟掉,Blave 資料金鑰變成裸行、
    // 被判成「用戶自己放的」,登出 / 換帳號時就不再被清掉(稽核 S2)
    if (/^# (>>>|<<<)/.test(s)) { inBlock = false; outside.push(l); continue; }
    const meta = /^# source ([A-Z0-9]{1,24}) added=(\d{1,12})$/.exec(s);
    if (meta) { if (!checkName(meta[1])) touch(sources, meta[1]).added = Number(meta[2]); continue; }
    const kv = /^DATA_([A-Z0-9]{1,24})_([A-Z][A-Z0-9_]{0,31})=/.exec(s);
    if (kv && !checkName(kv[1]) && !checkField(kv[1], kv[2])) { touch(sources, kv[1]).fields.set(kv[2], s); continue; }
    if (s && !s.startsWith("#")) outside.push(l);
  }
  while (outside.length && outside[outside.length - 1] === "") outside.pop();
  for (const [k, v] of sources) if (!v.fields.size) sources.delete(k);   // 只剩一行註解的不算一個來源
  return { outside, sources };
}
function touch(map, name) { if (!map.has(name)) map.set(name, { added: 0, fields: new Map() }); return map.get(name); }
function render({ outside, sources }) {
  const out = outside.slice();
  if (sources.size) {
    out.push(BEGIN);
    for (const [name, s] of sources) { out.push(`# source ${name} added=${s.added || 0}`); for (const line of s.fields.values()) out.push(line); }
    out.push(END);
  }
  return out.length ? out.join("\n") + "\n" : "";
}

/* 借 python 拿 .env.lock:拿到才 resolve 一個 release();等太久 = BUSY(不硬寫)。python 起不來(沒有 venv)= 沒有人搶,直接過。
   鎖走 fcntl / msvcrt 雙軌(同 lib/order_paper.py):Windows 沒有 fcntl,msvcrt.locking 一次等 10 秒、等不到就丟 OSError,
   所以包成迴圈一直等——「等太久」由這邊的 timeoutMs 殺掉子行程來判 BUSY,兩個平台同一套語意。 */
const LOCK_PY = [
  "import os,sys",
  "fd=os.open(sys.argv[1],os.O_CREAT|os.O_RDWR,0o600)",
  "try:",
  " import fcntl;fcntl.flock(fd,fcntl.LOCK_EX)",
  "except ImportError:",
  " import msvcrt",
  " while True:",
  "  try:",
  "   msvcrt.locking(fd,msvcrt.LK_LOCK,1);break",
  "  except OSError:",
  "   pass",
  "sys.stdout.write('L\\n');sys.stdout.flush()",
  "sys.stdin.read()",
].join("\n") + "\n";
function pyLock({ python, lockFile, timeoutMs = 10000, spawnFn = spawn, exists = fs.existsSync }) {
  return () => new Promise((resolve, reject) => {
    if (!python || !exists(python)) return resolve(() => {});
    let done = false, child;
    try { child = spawnFn(python, ["-c", LOCK_PY, lockFile], { stdio: ["pipe", "pipe", "ignore"], windowsHide: true }); }
    catch (_) { return reject(new Error("LOCK_FAILED")); }
    const release = () => { try { child.stdin.end(); } catch (_) { /* 已經結束 */ } };
    const fail = (code) => { if (done) return; done = true; clearTimeout(tm); release(); try { child.kill(); } catch (_) {} reject(new Error(code)); };
    const tm = setTimeout(() => fail("BUSY"), timeoutMs);
    child.stdout.on("data", (b) => { if (done || !String(b).includes("L")) return; done = true; clearTimeout(tm); resolve(release); });
    child.on("error", () => fail("LOCK_FAILED"));
    child.on("exit", () => fail("LOCK_FAILED"));   // 還沒拿到鎖就結束了
  });
}

/* 一支策略用到的來源 → 欄位(正規式與判準同 main.js stratDataSources)。掃的檔案也同它:資料夾裡所有 .py(helper 檔也算),
   沒給 dir 才只讀 file——兩頁的「缺金鑰」口徑要一樣,不然策略頁講缺、資料來源頁卻沒有那一列可以按 */
function stratUses(s) {
  let files = [];
  if (s.dir) { try { files = fs.readdirSync(s.dir).filter((f) => f.endsWith(".py")).slice(0, 50).map((f) => path.join(s.dir, f)); } catch (_) { return new Map(); } }
  else if (s.file) files = [s.file];
  const out = new Map();
  for (const p of files) {
    let src = "";
    try { const st = fs.lstatSync(p); if (!st.isFile() || st.size > CODE_MAX) continue; src = fs.readFileSync(p, "utf8"); } catch (_) { continue; }
    for (const m of src.matchAll(/\bDATA_([A-Z0-9]{1,24})_([A-Z][A-Z0-9_]{0,31})\b/g)) {
      if (checkName(m[1]) || checkField(m[1], m[2])) continue;
      if (!out.has(m[1])) out.set(m[1], new Set());
      out.get(m[1]).add(m[2]);
    }
  }
  return out;
}
// 收集腳本用到的來源 → 欄位(job.json 的 keys 是 DATA_<來源>_<欄位> 的名字;判準同 stratUses)
function scriptUses(s) {
  const out = new Map();
  for (const k of Array.isArray(s && s.keys) ? s.keys : []) {
    const m = typeof k === "string" ? /^DATA_([A-Z0-9]{1,24})_([A-Z][A-Z0-9_]{0,31})$/.exec(k) : null;
    if (!m || checkName(m[1]) || checkField(m[1], m[2])) continue;
    if (!out.has(m[1])) out.set(m[1], new Set());
    out.get(m[1]).add(m[2]);
  }
  return out;
}
// 策略用到、清單裡沒有的來源(只比來源,不比欄位)。have = list() 的來源名
const missingOf = (used, have) => (Array.isArray(used) ? used : []).filter((n) => !have.includes(n));

/* opts:{ envFile, lock() → Promise<release>, strategies?() → [{ name, displayName, file, dir? }], scripts?() → [{ label, keys: [DATA_…] }],
         trading?() → { live, amounts }, now? }。scripts = 資料頁的收集腳本(job.json 的 keys;label 是資料名),只用在「用到它的」與缺金鑰列 */
function createDataSrc(opts) {
  const now = opts.now || (() => Math.floor(Date.now() / 1000));
  const read = () => { try { return fs.readFileSync(opts.envFile, "utf8"); } catch (e) { if (e.code === "ENOENT") return ""; throw e; } };
  function write(next) {
    if (!next) { try { fs.unlinkSync(opts.envFile); } catch (e) { if (e.code !== "ENOENT") throw e; } return; }
    // 先寫暫存檔再 rename:策略可能正在讀;rename 沒成功時暫存檔(明文金鑰)由 replace 刪掉
    wsfile.replace(opts.envFile, next);
  }
  // 讀-改-寫:拿到鎖之後**同步**做完(中間沒有 await,主行程裡別的 .env 寫入插不進來)
  async function mutate(fn) {
    let release;
    try { release = await opts.lock(); } catch (e) { return { ok: false, error: e && e.message === "BUSY" ? "BUSY" : "SAVE_FAILED" }; }
    try {
      const cur = read(), doc = parse(cur), err = fn(doc);
      if (err) return { ok: false, error: err };
      const next = render(doc);
      if (next !== cur) write(next);
      return { ok: true };
    } catch (_) { return { ok: false, error: "SAVE_FAILED" }; }   // 訊息不往上交:裡面可能有路徑
    finally { release(); }
  }
  // 哪些策略用到這個來源(判準與掃的檔案同 stratUses:資料夾裡所有 .py,helper 檔也算);顯示名來自策略檔,renderer 只能用 textContent 畫
  function usage(names) {
    const out = new Map(names.map((n) => [n, []]));
    let strategies = []; try { strategies = (opts.strategies && opts.strategies()) || []; } catch (_) { /* 讀不到就當沒有人用 */ }
    for (const s of strategies) {
      const used = stratUses(s);
      for (const n of names) if (used.has(n)) out.get(n).push({ name: s.name, label: String(s.displayName || s.name).slice(0, 80) });
    }
    return out;
  }
  /* 正在下單時各策略的金額;沒在下單 = null。**下單中但讀不到設定檔(cfgNull)= UNREAD**:不知道誰有金額,
     不可以當成「沒有人在用」放行刪除 */
  const UNREAD = "UNREAD";
  function tradingNow() {
    try { const t = opts.trading && opts.trading(); if (!t || !t.live) return null; if (t.cfgNull) return UNREAD; return t.amounts && typeof t.amounts === "object" ? t.amounts : {}; }
    catch (_) { return null; }
  }
  /* 一把的輸入 → { name, merge, isNew, want: Map<欄位, 值或 null> } 或 { error, field }。在拿鎖之前驗完,值的字元規則見 cleanValue */
  function checkInput(input) {
    const name = input && input.name, merge = !!(input && input.merge), isNew = !!(input && input.isNew), fields = input && input.fields;
    const bad = checkName(name); if (bad) return { error: bad };
    if (!Array.isArray(fields) || !fields.length || fields.length > MAX_FIELDS) return { error: "BAD_ARGS" };
    let drop = null;
    if (input.drop !== undefined) {
      if (isNew || merge || !Array.isArray(input.drop) || input.drop.length > MAX_FIELDS) return { error: "BAD_ARGS" };
      for (const f of input.drop) { const fe = checkField(name, f); if (fe) return { error: fe, field: typeof f === "string" ? f.slice(0, 32) : "" }; }
      drop = new Set(input.drop);
    }
    const want = new Map();
    for (const f of fields) {
      if (!f || typeof f !== "object") return { error: "BAD_ARGS" };
      const fe = checkField(name, f.name); if (fe) return { error: fe, field: typeof f.name === "string" ? f.name.slice(0, 32) : "" };
      if (want.has(f.name)) return { error: "FIELD_DUP", field: f.name };
      const v = f.value == null ? null : cleanValue(f.value);
      if (f.value != null && v == null) return { error: "BAD_VALUE", field: f.name };
      want.set(f.name, v);
    }
    return { name, merge, isNew, want, drop };
  }
  /* 在鎖裡改 doc。value null = 留著已存的那個(那個欄位要真的存在);沒列到的舊欄位 = 拿掉,merge 則照留;
     drop(加金鑰框的〔修改〕):只拿掉框裡按 ✕ 的那幾欄,框開著時別處加的欄位照留,來源已不在照樣 NOT_FOUND。
     merge(收集腳本、策略頁、送上雲端的加金鑰框;稽核 P3-g):不分新舊,在拿到 .env 鎖的同一步合併——沒有就建,有就照留原本的欄位、
     只設這次給的。畫面不必先讀清單,讀與寫之間別處加的欄位不會被拿掉 */
  function applyOne(doc, { name, merge, isNew, want, drop }) {
    const have = doc.sources.get(name);
    if (!merge && isNew && have) return "NAME_DUP";
    if (!merge && !isNew && !have) return "NOT_FOUND";
    if (!have && doc.sources.size >= MAX_SOURCES) return "TOO_MANY";
    const next = new Map();
    if ((merge || drop) && have) for (const [f, line] of have.fields) if (!want.has(f) && !(drop && drop.has(f))) next.set(f, line);
    for (const [f, v] of want) {
      if (v == null) { if (!have || !have.fields.has(f)) return "BAD_VALUE"; next.set(f, have.fields.get(f)); }
      else next.set(f, `${envName(name, f)}='${v}'`);
    }
    doc.sources.set(name, { added: have ? have.added : now(), fields: next });
    return null;
  }
  // 正在下單、而且有投入金額的策略用到它 → 不給刪(刪了它下一輪就抓不到資料)
  function blockers(name) {
    const amounts = tradingNow(); if (!amounts || amounts === UNREAD) return [];
    return usage([name]).get(name).filter((s) => Number(amounts[s.name]) > 0).map((s) => s.label);
  }

  return {
    /* 只回名稱、欄位名、建立時間、誰用到——**沒有值**。missing = 本機策略用到、清單裡沒有的來源(「還沒有金鑰」那幾列),
       usedBy 的判準同 stratUses,fields = 程式碼裡寫到的欄位名(給新增表單預填) */
    list() {
      let doc; try { doc = parse(read()); } catch (_) { return { ok: false, error: "READ_FAILED", sources: [], missing: [] }; }
      const names = [...doc.sources.keys()].slice(0, MAX_SOURCES), use = usage(names);
      let scripts = []; try { scripts = (opts.scripts && opts.scripts()) || []; } catch (_) { /* 讀不到就當沒有腳本用到 */ }
      const scUses = scripts.map((s) => ({ label: String((s && s.label) || "").slice(0, 80), uses: scriptUses(s) })).filter((s) => s.label);
      const sources = names.map((n) => ({ name: n, fields: [...doc.sources.get(n).fields.keys()], added: doc.sources.get(n).added || null,
        usedBy: use.get(n).map((s) => s.label).concat(scUses.filter((s) => s.uses.has(n)).map((s) => s.label)) }));
      const miss = new Map();
      let strategies = []; try { strategies = (opts.strategies && opts.strategies()) || []; } catch (_) { /* 讀不到就當沒有人用 */ }
      const addMiss = (label, used) => {
        for (const [n, fields] of used) {
          if (names.includes(n)) continue;
          if (!miss.has(n)) miss.set(n, { name: n, usedBy: [], fields: new Set() });
          const m = miss.get(n); m.usedBy.push(label); fields.forEach((f) => m.fields.add(f));
        }
      };
      for (const s of strategies) addMiss(String(s.displayName || s.name).slice(0, 80), stratUses(s));
      for (const s of scUses) addMiss(s.label, s.uses);
      const missing = [...miss.values()].sort((a, b) => (a.name < b.name ? -1 : 1)).slice(0, MAX_SOURCES)
        .map((m) => ({ name: m.name, usedBy: m.usedBy, fields: [...m.fields].sort().slice(0, MAX_FIELDS) }));
      return { ok: true, sources, missing };
    },
    // 策略頁(main.js loadStrategy)用:清單上的來源名,同 list() 的 sources,但不掃策略檔
    names() { try { return [...parse(read()).sources.keys()].slice(0, MAX_SOURCES); } catch (_) { return null; } },
    // 收集腳本詳情判「缺金鑰」用(collect.js):這台電腦有的變數名 DATA_<來源>_<欄位>,沒有值;讀不到回 null
    keyNames() { try { const out = []; for (const [n, s] of parse(read()).sources) for (const f of s.fields.keys()) out.push(envName(n, f)); return out; } catch (_) { return null; } },
    /* 新增或修改一把。fields:[{ name, value }];value 是字串 = 寫入 / 取代,null = 留著已存的那個。isNew 時名稱不可已存在;
       修改時必須已存在;merge 見 applyOne */
    save(input) { return this.saveMany([input]).then((r) => { if (!r.ok) delete r.name; return r; }); },
    /* 好幾把一次存(加金鑰框缺兩把以上;設計 data-keys-in-data-page §3):在同一次 mutate 裡寫完(拿一次 .env.lock),
       任何一把不行就整批不寫——一半存進去的話,策略頁那一格的字跟框的結果會對不上。錯誤多帶 name = 卡住的那一把 */
    saveMany(inputs) {
      if (!Array.isArray(inputs) || !inputs.length || inputs.length > MAX_SOURCES) return Promise.resolve({ ok: false, error: "BAD_ARGS" });
      const all = [];
      for (const input of inputs) {
        const v = checkInput(input);
        if (v.error) return Promise.resolve({ ok: false, ...v, name: input && typeof input.name === "string" ? input.name.slice(0, 24) : "" });
        if (all.some((x) => x.name === v.name)) return Promise.resolve({ ok: false, error: "BAD_ARGS" });
        all.push(v);
      }
      let stuck = null;
      return mutate((doc) => { for (const v of all) { const e = applyOne(doc, v); if (e) { stuck = v.name; return e; } } return null; })
        .then((r) => (r.ok || !stuck ? r : { ...r, name: stuck }));
    },
    blockers: (name) => (checkName(name) ? [] : blockers(name)),
    remove(name) {
      if (checkName(name)) return Promise.resolve({ ok: false, error: "BAD_ARGS" });
      // 讀不到設定檔、又有策略用到它:分不出有沒有在下單,擋下(沒有策略用到就照刪)
      if (tradingNow() === UNREAD && usage([name]).get(name).length) return Promise.resolve({ ok: false, error: "CONFIG_UNREADABLE" });
      const by = blockers(name);
      if (by.length) return Promise.resolve({ ok: false, error: "IN_USE", names: by });
      return mutate((doc) => (doc.sources.delete(name) ? null : "NOT_FOUND"));
    },
  };
}

module.exports = { createDataSrc, missingOf, stratUses, scriptUses, pyLock, parse, render, checkName, checkField, cleanValue, envName, venueShaped, BEGIN, END, MAX_FIELDS, MAX_SOURCES, VALUE_MAX };
