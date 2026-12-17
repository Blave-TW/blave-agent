/* 電腦版首開「第一支固定官方策略」的主行程那一半(spec .claude/output/specs/first-run-one-answer-2026-12-16 §7、§9;畫面在 renderer/firstrun.js)。
   - 開關:public_tiers 的 desktop.first_run,逐欄驗,壞了整格當問不到(null)。
   - ui-prefs 兩格:firstLayout(solo 置中／docked 平常三欄)、firstRun { sid, value, at }(只有 sid 相同的對話送出時帶 --first-run)。
   - 送出每一輪之前判要不要清旗標;回測出現那一刻(main.js listStrategies)送 fr_backtest 再清。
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

module.exports = { MARKETS, WEB_MARKETS, VALUE_RE, TTL_MS, confOf, layoutOf, flagOf, patchOf, clearWhy, argFor, kindOf };
