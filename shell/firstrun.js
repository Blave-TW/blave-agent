/* 電腦版首開「第一支固定官方策略」的主行程那一半(spec .claude/output/specs/first-run-one-answer-2026-12-16 §7、§9;畫面在 renderer/firstrun.js)。
   - 開關:public_tiers 的 desktop.first_run,逐欄驗,壞了整格當問不到(null)。
   - ui-prefs 兩格:firstLayout(solo 置中／docked 平常三欄)、firstRun { sid, value, at }(只有 sid 相同的對話送出時帶 --first-run)。
   - 送出每一輪之前判要不要清旗標;回測出現那一刻(main.js listStrategies)送 fr_backtest 再清。
   - 第二段(spec §8):改法鈕那一輪的 --first-change,和兩版並排的數字與判定(compareOf)。
   純邏輯,讀寫 ui-prefs 由 main.js 傳進來;tests/check_shell_first_run.js 直接 require。 */
const MARKETS = ["crypto", "twstock", "usstock", "txf"];
const WEB_MARKETS = ["crypto", "twstock", "txf"];
const LAYOUTS = ["solo", "docked"];
// 同 runtime agent_turn._FIRST_RUN_RE(測試兩邊對同一組值)
const VALUE_RE = /^(?:official:[1-9][0-9]{0,8}|(?:web|scratch):(?:crypto|twstock|txf))$/;
const TTL_MS = 24 * 3600 * 1000;   // 寫入超過一天就不再帶(spec §7)
const SID_RE = /^desktop-[a-z0-9]{4,16}$/;   // 同 main.js okSessionId

const obj = (v) => !!v && typeof v === "object" && !Array.isArray(v);

/* public_tiers body → { on, web, ids } 或 null(問不到／形狀不對)。web 只留三個市場;ids 只留正整數,沒列到的市場那格就是沒有(畫面當關) */
function confOf(body) {
  const d = obj(body) ? body.desktop : null, f = obj(d) ? d.first_run : null;
  if (!obj(f) || typeof f.on !== "boolean" || !Array.isArray(f.web) || !obj(f.ids)) return null;
  const ids = {};
  for (const m of MARKETS) if (Number.isInteger(f.ids[m]) && f.ids[m] > 0) ids[m] = f.ids[m];
  return { on: f.on, web: WEB_MARKETS.filter((m) => f.web.includes(m)), ids };
}

/* ui-prefs 那兩格讀出來(壞值當沒有) */
function layoutOf(prefs) { return obj(prefs) && LAYOUTS.includes(prefs.firstLayout) ? prefs.firstLayout : null; }
function flagOf(prefs) {
  const f = obj(prefs) ? prefs.firstRun : null;
  return obj(f) && typeof f.sid === "string" && SID_RE.test(f.sid) && typeof f.value === "string" && VALUE_RE.test(f.value) && Number.isFinite(f.at) ? { sid: f.sid, value: f.value, at: f.at } : null;
}
/* 畫面要寫的那一格驗過才寫:{ firstLayout } 或 { firstRun: { sid, value } | null }。回 patch 或 null(不寫) */
function patchOf(p, now) {
  if (!obj(p)) return null;
  if ("firstLayout" in p) return LAYOUTS.includes(p.firstLayout) ? { firstLayout: p.firstLayout } : null;
  if (!("firstRun" in p)) return null;
  if (p.firstRun === null) return { firstRun: null };
  const f = p.firstRun;
  return obj(f) && typeof f.sid === "string" && SID_RE.test(f.sid) && typeof f.value === "string" && VALUE_RE.test(f.value) ? { firstRun: { sid: f.sid, value: f.value, at: now } } : null;
}
/* 送出前要不要清(spec §7):任一成立就清、之後不再帶。o = { backtest(本機有一支策略有回測), included(資料權限已含), now } */
function clearWhy(f, o) {
  if (!f) return null;
  if (o.backtest) return "backtest";
  if (f.value.startsWith("web:") && o.included) return "data";
  if (!(o.now - f.at < TTL_MS)) return "ttl";
  return null;
}
/* 這一輪帶什麼:那條對話、人在這台電腦按的(手機來的不帶)、本機視角(雲端視角不帶)、旗標沒被清 */
function argFor(f, o) {
  if (!f || o.sid !== f.sid || o.origin !== "desktop" || o.cloud || clearWhy(f, o)) return null;
  return f.value;
}
// fr_backtest 的值:旗標的種類
const kindOf = (value) => (typeof value === "string" ? value.split(":")[0] : null);

/* 改法鈕那一輪帶的 --first-change(同 runtime agent_turn._FIRST_CHANGE_RE):人在這台電腦按的、本機視角才帶;怪值不帶 */
const CHANGE_RE = /^(?:official:[1-9][0-9]{0,8}|web):[12]$/;
const changeArg = (v, o) => (typeof v === "string" && CHANGE_RE.test(v) && o.origin === "desktop" && !o.cloud ? v : null);

/* ── 兩版並排(spec §8):只比兩版都有的那一段;句子由這裡判,不問模型 ──
   吃兩份版本 blob(versions/v<N>.json:daily_dates、daily_returns、ret、mdd、code)。沒有重疊、讀不出每日報酬、兩份程式碼除了名稱與說明都一樣 → null(不出卡)。
   回 { from, to, short(重疊不到一年:比總報酬), orig, mine: { ret, mdd, line: [[x 0..1, 倍數]] }, key(判定,算不出來或沒交易 = null), r(fr_compare 的值), flat(重疊那段沒有交易的是哪一版:"mine"／"orig",兩版都沒有算 "mine";都有 = false), loss, sym } */
const DAY_MS = 86400000, YEAR_DAYS = 365, CMP_POINTS = 160;
const fin = (v) => typeof v === "number" && Number.isFinite(v);
const dayOf = (s) => { const m = typeof s === "string" && /^(\d{4})-(\d{2})-(\d{2})/.exec(s); return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : NaN; };
// 策略檔頂層的設定(SYMBOL、INTERVAL):只認字面字串,讀不到 = null
const constOf = (b, k) => { const m = typeof b.code === "string" && new RegExp("^" + k + "[ \\t]*=[ \\t]*[\"']([^\"'\\n]+)[\"']", "m").exec(b.code); return m ? m[1] : null; };
// 程式碼去掉名稱與說明那幾行(版本說明、規則說明也是文字)、整行註解、檔頭字串、空行;兩版這樣還相同 = 只是另存了一份,規則沒改
const PY_STR = /"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'/.source;
const NAME_RE = new RegExp(`^(?:STRATEGY_NAME|DISPLAY_NAME|DESCRIPTION|VERSION_NOTE|LOGIC)[ \\t]*=[ \\t]*(?:${PY_STR}|\\((?:\\s*(?:${PY_STR}))+\\s*\\))[ \\t]*(?:#.*)?$`, "gm");
const rulesOf = (b) => (typeof b.code !== "string" ? null : b.code.replace(/\r\n?/g, "\n").replace(NAME_RE, "").replace(/^[ \t]*#.*$/gm, "")
  .replace(new RegExp(`^\\s*(?:${PY_STR})[ \\t]*(?=\\n|$)`), "").replace(/[ \t]+$/gm, "").replace(/\n{2,}/g, "\n").trim());
function dailyOf(b) {
  const d = obj(b) ? b.daily_dates : null, r = obj(b) ? b.daily_returns : null;
  if (!Array.isArray(d) || !Array.isArray(r) || d.length !== r.length || d.length < 2) return null;
  const t = d.map(dayOf);
  return t.every((x, i) => Number.isFinite(x) && (!i || x > t[i - 1])) && r.every(fin) ? { t, r } : null;
}
function sideOf(s, from, to, whole, short) {
  let eq = 1, peak = 1, dd = 0, n = 0, moved = false;
  const line = [[0, 1]];
  s.t.forEach((t, i) => {
    if (t < from || t > to) return;
    n++; eq *= 1 + s.r[i]; if (s.r[i] !== 0) moved = true;
    peak = Math.max(peak, eq); dd = Math.min(dd, eq / peak - 1);
    line.push([(t - from) / (to - from), eq]);
  });
  // 兩版整段都在同一個區間:用回測自己的總報酬與最大回撤,跟上面那張結果卡同一個數字;只比一段時才從每日報酬算
  const total = whole ? whole.ret : (eq - 1) * 100, base = 1 + total / 100;
  const ret = short ? total : base > 0 ? (Math.pow(base, 365.25 / ((to - from) / DAY_MS)) - 1) * 100 : NaN;
  const step = Math.ceil(line.length / CMP_POINTS), thin = line.filter((_, i) => i % step === 0 || i === line.length - 1);
  return { n, moved, total, ret: fin(ret) ? ret : null, mdd: whole ? -Math.abs(whole.mdd) : dd * 100, line: thin };
}
/* 年化差 A 與回撤差 D(正 = 改的那版比較淺),差不到 1 個百分點算持平 → 句子的 key 與 fr_compare 的值 */
const VERDICT = { "0,0": ["same", "same"], "1,1": ["hs", "better"], "1,0": ["hf", "better"], "0,1": ["fs", "better"], "1,-1": ["hd", "mixed"], "-1,1": ["ls", "mixed"],
  "-1,0": ["lf", "worse"], "0,-1": ["fd", "worse"], "-1,-1": ["ld", "worse"] };
const band = (x) => (Math.abs(x) < 1 ? 0 : x > 0 ? 1 : -1);
function verdictOf(orig, mine) {
  if (![orig.ret, orig.mdd, mine.ret, mine.mdd].every(fin)) return null;
  return VERDICT[band(mine.ret - orig.ret) + "," + band(Math.abs(orig.mdd) - Math.abs(mine.mdd))];
}
function compareOf(origBlob, mineBlob) {
  const a = dailyOf(origBlob), b = dailyOf(mineBlob);
  if (!a || !b) return null;
  const rules = rulesOf(origBlob);
  if (rules && rules === rulesOf(mineBlob)) return null;   // 沒改到的複本:不說「兩版差不多」
  const last = (s) => s.t[s.t.length - 1], from = Math.max(a.t[0], b.t[0]), to = Math.min(last(a), last(b));
  if (!(from < to)) return null;
  const short = (to - from) / DAY_MS < YEAR_DAYS;
  const same = a.t[0] === b.t[0] && last(a) === last(b) && constOf(origBlob, "INTERVAL") === constOf(mineBlob, "INTERVAL")
    && [origBlob.ret, origBlob.mdd, mineBlob.ret, mineBlob.mdd].every(fin);
  const orig = sideOf(a, from, to, same ? origBlob : null, short), mine = sideOf(b, from, to, same ? mineBlob : null, short);
  if (orig.n < 2 || mine.n < 2) return null;
  const s0 = constOf(origBlob, "SYMBOL"), s1 = constOf(mineBlob, "SYMBOL"), flat = !mine.moved ? "mine" : !orig.moved ? "orig" : false, v = flat ? null : verdictOf(orig, mine);
  const iso = (t) => new Date(t).toISOString().slice(0, 10), pub = (x) => ({ ret: x.ret, mdd: x.mdd, line: x.line });
  return { from: iso(from), to: iso(to), short, orig: pub(orig), mine: pub(mine), key: v && v[0], r: v && v[1], flat,
    loss: !flat && orig.total < 0 && mine.total < 0, sym: !!s0 && !!s1 && s0 !== s1 };
}

module.exports = { MARKETS, WEB_MARKETS, VALUE_RE, TTL_MS, CHANGE_RE, confOf, layoutOf, flagOf, patchOf, clearWhy, argFor, kindOf, changeArg, verdictOf, compareOf };
