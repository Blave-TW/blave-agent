/* 聊天結果卡(blave-canon output/designer/spec-desktop-result-card-0.1.8.md,mockup A)。
   回合結束中欄一律不動:這一輪做出來的報告 / 策略,在思考過程下、那一則 agent 回覆的文字之上各出一張卡(resSlotPut),用戶按了才換中欄。
   殼同 web 工作頁的轉出卡 .xp(bg-body、md、內距 12、無框無陰影、右邊一顆實心鈕);一輪超過 3 張收在「還有 N 個」。
   卡是那一輪的紀錄:存在主行程 state/chat-results/<session>/(每輪一列 { ts, items }),重開 app 照時間插回那一輪,
   畫之前對一次現況——不在了畫成無鈕的已刪除態、之後又改過加「之後有更新」。
   一輪的生命週期(app.js 接線):submitMessage → resTurnStart(記策略快照)→ onTurnEnd 開頭 resTurnClose()
   → stratRefresh / rptTurnEnd 之後 resTurnParts(rt, 報告)→ onTurnEnd 最後 resTurnEnd(rt, 碰過雲端)——那時回覆泡泡已定稿,卡才掛上去。
   雲端的報告 / 策略晚到(平台入庫最多 10 分鐘):resAdd(rt, items) 插回那一輪,不追加到對話最底。
   用到 app.js 的 $ / t / LANG / sessionId / RP / addMsg / scrollChat / srSay / trackFeature / stratSelect / rpShowTab / rpCloudSelect / LIMIT_READONLY、
   reports.js 的 RPT / rptOpen / rptLoad / rptBag / rptShowRead / rptKey / rptFmtStamp / rptTypeKey、library.js 的 libEnv、
   trade.js 的 ENV / TR_BAGS / envCloudList / envSwitchGuarded、browser.js 的 BR / brCollapse——都在呼叫時才取(這支比它們先載)。 */

/* ── 純邏輯(tests/check_shell_results.js 從原文切出來跑;這一段不准碰 DOM / 全域)── */
const RES_CAP = 3;
const RES_CLOUD_POLL_MS = 30 * 1000, RES_CLOUD_WAIT_MS = 10 * 60 * 1000, RES_CLOUD_SLACK_S = 120;
/* 一支策略的三個簽章。回測 = stats.json 的 Generated At:只有明確回測會重蓋,更新績效(手動或每天報告前自動一次)重寫 stats.json 但不動它
   (lib/runner.py _carry_over)——拿 stats 的 mtime 會把上線中的策略每次更新績效都認成「回測」。舊檔沒有這欄才退回 mtime */
function resSig(x) { return { bt: typeof x.generatedAt === "number" ? x.generatedAt : x.statsMtime || 0, scan: x.scanMtime || 0, code: x.codeMtime || 0 }; }
function resStratVer(x) { const s = resSig(x); return s.bt + "|" + s.scan + "|" + s.code; }
function resSnapOf(list) { return new Map((Array.isArray(list) ? list : []).filter((x) => x && typeof x.name === "string").map((x) => [x.name, x])); }
// 這一輪對這支做了什麼(一支只出一張):新策略 > 回測 > 參數掃描 > 只改程式碼;沒動 = null
function resStratSub(prev, x) {
  if (!prev) return "new";
  const a = resSig(prev), b = resSig(x);
  if (b.bt && b.bt !== a.bt) return "backtest";
  if (b.scan && b.scan !== a.scan) return "scan";
  if (b.code !== a.code) return "code";
  return null;
}
const resNum = (v) => (typeof v === "number" && isFinite(v) ? v : null);
function resStratItem(x, prev, sub) {
  const f = { has_bt: !!x.hasBacktest };
  // 數字固定三個(canon › 聊天結果卡):年化、Sharpe、最大回撤——年化能跨期間比,總報酬不能。舊存檔只有 total_return 的由 resFacts 照舊畫總報酬
  if ((sub === "new" || sub === "backtest") && x.hasBacktest) { f.ann_return = resNum(x.annReturn); f.sharpe = resNum(x.sharpe); f.max_dd = resNum(x.maxDrawdown);
    if (x.bh) { f.bh_ann = resNum(x.bh.ann); f.bh_sym = x.bh.sym; } }   // 選股類才有:同期單純持有的年化
  // 版號只在這一輪真的定了新版才帶(lib/runner.py 只在明確回測時 mint);沒定版的回測寫「回測更新」。
  // 新策略這一輪就定到第 2 版以上時也帶,跟送進聊天那張圖的「留下第 n 版」對得上(spec clarify-form-v2 A3 第 4 點);只有 v1 不寫
  if (sub === "backtest" && Number.isInteger(x.version) && (!prev || x.version !== prev.version)) f.version = x.version;
  if (sub === "new" && Number.isInteger(x.version) && x.version >= 2) f.version = x.version;
  const at = sub === "code" ? x.codeMtime : sub === "scan" ? x.scanMtime : Math.max(x.statsMtime || 0, x.codeMtime || 0);
  return { kind: "strategy", env: "local", ref: x.name, ver: resStratVer(x), sub, title: x.displayName || x.name, facts: f, at: at || 0 };
}
// snap = 回合開始時的清單(name → 摘要);沒有快照就不下結論(分不出新舊,寧可不出卡)
function resStratItems(snap, list) {
  if (!snap) return [];
  const out = [];
  for (const x of Array.isArray(list) ? list : []) {
    if (!x || typeof x.name !== "string") continue;
    const prev = snap.get(x.name), sub = resStratSub(prev, x);
    if (sub) out.push(resStratItem(x, prev, sub));
  }
  return out;
}
// key = 報告的版本鍵(reports.js rptKey:id + mtime / stored_at),重開時拿來比「之後有更新」。
// label = 閱讀頁類型標籤的那個字(meta.report_type;主行程從本機檔讀。雲端清單 api 沒給這一欄 → null)
function resReportItem(r, env, key) {
  return { kind: "report", env, ref: r.id, ver: key, sub: "report", title: r.title,
    facts: { created_at: resNum(r.created_at), type: typeof r.type === "string" ? r.type.slice(0, 32) : null, label: typeof r.label === "string" && r.label ? r.label.slice(0, 40) : null },
    at: env === "cloud" ? (resNum(r.stored_at) || 0) * 1000 : resNum(r.mtime) || 0 };
}
/* 雲端策略:清單只有 updated_at、沒有數字,卡上就沒有數字(spec §11-3)。
   updated_at 是平台收到內容換過的時間:跑著的策略每根 K 都重送績效,它一直在變——組合裡的那幾支只認「新出現」,不認「更新」。
   snap = 回合開始時的 name → updated_at(null = 那時還沒讀到雲端清單,只能講「更新」、不能講「新策略」) */
function resCloudItems(snap, list, sinceMs, live, seen, noBt) {
  const out = [], since = Math.floor(sinceMs / 1000) - RES_CLOUD_SLACK_S;
  for (const x of Array.isArray(list) ? list : []) {
    if (!x || typeof x.name !== "string" || seen.has(x.name)) continue;
    const isNew = !!snap && !snap.has(x.name), fresh = typeof x.mtime === "number" && x.mtime >= since;
    if (isNew ? !(x.mtime == null || fresh) : !(fresh && (!snap || x.mtime !== snap.get(x.name)) && !live.has(x.name))) continue;
    seen.add(x.name);
    out.push({ kind: "strategy", env: "cloud", ref: x.name, ver: typeof x.mtime === "number" ? x.mtime : null, sub: "cloud", title: x.displayName || x.name,
      // noBt = 這一輪搬的是沒有回測的那一類(Type B):新出現而且清單說沒有回測才寫。其餘雲端卡照舊不講回測——清單比回測早到時會講錯
      facts: noBt && isNew && x.hasBacktest === false ? { is_new: isNew, no_bt: true } : { is_new: isNew }, at: (typeof x.mtime === "number" ? x.mtime : since) * 1000 });
  }
  return out;
}
/* 報告卡第二行的類型字:一律用卡專用的三個詞(res.type.*)。不用閱讀頁的 label:那是 agent 自己寫的 report_type,
   可能是「一次性」這種當不了主詞的字,最長 40 字會把卡撐成三行;閱讀頁打開就看得到。認不得的類型回空字串,由呼叫端寫「報告」 */
const RES_TYPE_KEYS = { research: "res.type.research", morning: "res.type.morning", performance: "res.type.performance" };
function resTypeText(item, f) {
  const ty = (item.facts || {}).type;
  return typeof ty === "string" && Object.prototype.hasOwnProperty.call(RES_TYPE_KEYS, ty) ? f.t(RES_TYPE_KEYS[ty]) : "";
}
// 首開改版那一輪:並排卡已經畫了 name 那一支(firstrun.js frChangeEnd)→ 它的結果卡不畫;其他產出照畫
const resHidden = (name, it) => !!name && it.kind === "strategy" && it.env === "local" && it.ref === name;
const resSame = (a, b) => a.kind === b.kind && a.env === b.env && a.ref === b.ref;
// 依產出時間由舊到新(報告與策略混排,跟回覆敘事的先後一致);同時間照原順序
function resOrder(items) { return items.map((x, i) => [x, i]).sort((p, q) => (p[0].at - q[0].at) || (p[1] - q[1])).map((p) => p[0]); }
/* 重開時對現況:cur = undefined(那份清單沒讀到,不知道)/ null(清單上沒有)/ { ver }。雲端策略沒有數字,不講「之後有更新」 */
function resState(item, cur) {
  if (cur === undefined) return "ok";
  if (cur === null) return "gone";
  if (item.kind === "strategy" && item.env === "cloud") return "ok";
  return cur.ver !== item.ver ? "later" : "ok";
}
function resTab(item) { return item.sub === "scan" ? "rob" : item.sub === "code" || !item.facts.has_bt ? "code" : "bt"; }
function resBtnKey(item) {
  if (item.kind === "userdata") return "ud.go";
  if (item.kind === "collect") return (item.facts && (item.facts.missing || []).length) ? "sc.f.addKey" : item.sub === "reconfirm" ? "sc.reconfirm" : "sc.enable";   // 只差金鑰:〔加金鑰〕   // 收集腳本的草稿卡(renderer/userdata.js scResItems)
  if (item.kind === "report") return "res.open.report";
  if (item.env === "cloud") return "res.open.strat";
  return { rob: "res.open.scan", code: "res.open.code", bt: "res.open.bt" }[resTab(item)];
}
/* 卡的第二行是一句話(canon 介面標點 2、14:會折行的列不用「·」):一組一組([段, 段…]),組尾接 res.sep(子句)或 res.sepList(兩組都是數字),
   分隔字在前一組裡,換行只在分隔字之後或左括號之前(括號自成一組,前面不接分隔字)。策略卡數字在前、卡種與版號在後。段 = { text, cls }:cls "v" = 數字(mono、ink-2)/ "mono" / "tag" = 雲端記號;缺值的那一組整組不放。
   f = { t, pct, fixed, stamp }:i18n 與格式由呼叫端交進來(回測頁同一支 fmtSignedPct / fmtFixed、報告清單同一支時間) */
function resFacts(item, state, f) {
  const x = item.facts || {}, W = (text, cls) => ({ text, cls: cls || "" });
  if (state === "gone") return [[W(f.t(item.kind === "report" ? "res.gone.report" : item.kind === "userdata" ? "ud.gone" : "res.gone.strat"))]];
  const g = [];
  if (item.kind === "userdata" || item.kind === "collect") return [[W(f.ud ? f.ud(item) : "")]];   // 手動資料:一句事實列(renderer/userdata.js udResFacts;字在那邊組好)
  const kv = (label, v, fmt) => { const s = typeof v === "number" ? (fmt || f.pct)(v) : null; if (s) { const grp = [W(f.t(label) + " "), W(s, "v")]; grp.num = true; g.push(grp); } return !!s; };
  if (item.kind === "report") {
    const one = item.env === "cloud" ? [W(f.t("env.cloud"), "tag")] : [], stamp = f.stamp(x.created_at), kind = resTypeText(item, f);
    if (stamp) f.t("res.report").split(/(\{type\}|\{time\})/).forEach((p) => { if (p === "{time}") one.push(W(stamp, "mono")); else if (p) one.push(W(p === "{type}" ? kind || f.t("rpt.nav") : p)); });
    else one.push(W(kind || f.t("rpt.nav")));
    g.push(one);
  } else if (item.env === "cloud") {
    g.push([W(f.t("env.cloud"), "tag"), W(f.t(x.is_new ? "res.kind.new" : "res.kind.cloudUpd"))]);
    if (x.no_bt === true) g.push([W(f.t("res.noBt"))]);
  } else if (item.sub === "scan") {
    const one = [W(f.t("res.kind.scan"))];
    if (x.single === true && Number.isInteger(x.grid_rows)) { const [a, b] = f.t("rob.cells").split("{n}"); one.push(W(" "), ...[W(a), W(String(x.grid_rows), "mono"), W(b || "")].filter((s) => s.text)); }   // 單參數:「20 格」,不寫 N×1
    else if (Number.isInteger(x.grid_rows) && Number.isInteger(x.grid_cols)) one.push(W(" "), W(x.grid_rows + "×" + x.grid_cols, "mono"));
    g.push(one);
    // 落點用卡專用的句中字(rob.tag.* 帶冒號);atPlateau1 = 單參數版,句中字同一句
    const pos = typeof x.tag === "string" && /^rob\.tag\.(peak|inside|outside|outscan|atPlateau)1?$/.exec(x.tag);
    if (pos) g.push([W(f.t("res.pos." + pos[1]))]);
  } else if (item.sub === "code") {
    g.push([W(f.t("res.kind.code"))]);
    if (x.has_bt) g.push([W(f.t("res.notRerun"))]);
  } else {
    const ver = (key) => { const [a, b] = f.t(key).split("{v}"); g.push([W(a), W("v" + x.version, "mono"), W(b || "")].filter((s) => s.text)); };
    const bh = () => {   // 「（0050 持有 +18.47%）」:裡外都是年化
      const s = typeof x.bh_ann === "number" && typeof x.bh_sym === "string" && x.bh_sym ? f.pct(x.bh_ann) : null;
      if (!s) return;
      const [a, b] = f.t("res.bh").split("{bh}"), name = f.t("bt.benchmarkBh").split(/(\{sym\})/).filter(Boolean).map((p) => (p === "{sym}" ? W(x.bh_sym, "mono") : W(p)));
      const grp = [W(a), ...name, W(" "), W(s, "v"), W(b)]; grp.num = grp.bh = true; g.push(grp);
    };
    if (x.has_bt && (typeof x.ann_return === "number" || typeof x.sharpe === "number")) { if (kv("bt.annReturn", x.ann_return)) bh(); kv("bt.sharpe", x.sharpe, f.fixed); kv("bt.maxDrawdown", x.max_dd); }
    else if (x.has_bt) { kv("bt.totalReturn", x.total_return); kv("bt.maxDrawdown", x.max_dd); }   // 0.1.18 以前存的卡只有總報酬
    if (item.sub === "new") { if (Number.isInteger(x.version)) ver("res.kind.newV"); else g.push([W(f.t("res.kind.new"))]); }
    else if (Number.isInteger(x.version)) ver("res.kind.bt");
    else g.push([W(f.t("res.kind.btUpd"))]);
    if (!x.has_bt) g.push([W(f.t("res.noBt"))]);
  }
  if (state === "later") g.push([W(f.t("res.later"))]);
  for (let i = 0; i < g.length - 1; i++) if (!g[i + 1].bh) g[i].push(W(f.t(g[i].num && g[i + 1].num ? "res.sepList" : "res.sep")));
  return g;
}
/* ── 純邏輯到此 ── */

const RES = { turn: null, cw: null };
const RES_ICON = {   // Lucide file-text / chart-line(stroke 2,同轉出卡與 .ic 的畫法)
  report: ["M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z", "M14 2v4a2 2 0 0 0 2 2h4", "M16 13H8", "M16 17H8", "M10 9H8"],
  strategy: ["M3 3v16a2 2 0 0 0 2 2h16", "m19 9-5 5-4-4-3 3"],
  userdata: ["M3 5a9 3 0 1 0 18 0a9 3 0 1 0-18 0", "M3 5v14a9 3 0 0 0 18 0V5", "M3 12a9 3 0 0 0 18 0"],   // Lucide database(設計補件 §12)
};
function resEl(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
function resIcon(kind) {
  const NS = "http://www.w3.org/2000/svg", s = document.createElementNS(NS, "svg");
  s.setAttribute("class", "ic"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
  (RES_ICON[kind] || (kind === "collect" ? RES_ICON.userdata : null) || RES_ICON.strategy).forEach((d) => { const p = document.createElementNS(NS, "path"); p.setAttribute("d", d); s.appendChild(p); });
  return s;
}
function resFmt() {
  const R = window.BlaveReport || {};
  return { t, pct: (v) => (R.fmtSignedPct ? R.fmtSignedPct(v) : null), fixed: (v) => (R.fmtFixed ? R.fmtFixed(v) : null), stamp: rptFmtStamp, ud: typeof udResFacts === "function" ? udResFacts : null };
}

/* ── 一輪的生命週期 ── */
// submitMessage:記下回合開始與本機策略快照(當下重讀一次,不拿上一輪結束時的清單——那之後 live tick / 刪除都可能動過)
function resTurnStart(viewing, noBt) {
  const rt = { sid: sessionId, at: Date.now(), ts: 0, env: viewing && viewing.env === "cloud" ? "cloud" : "local", snap: null, cloudSnap: resCloudSnap(), noBt: noBt === true,
    items: [], host: null, anchor: null, cloud: false, ready: null, go: null, touched: new Set(), made: new Set(), overlap: false, viewStrat: viewing && viewing.strategy ? viewing.strategy : null };
  rt.ready = new Promise((r) => { rt.go = r; });
  rt.snapP = window.blave.listStrategies().then((l) => { rt.snap = resSnapOf(l); }, () => { rt.snap = resSnapOf(RP.list); });
  rt.udSnapP = rt.env === "local" && typeof udResSnap === "function" ? udResSnap() : Promise.resolve(null);   // 手動資料:回合開始各筆的最大 seq(renderer/userdata.js)
  RES.turn = rt;
}
/* 這一輪的 tool chunk 碰過哪幾支(摘要／受詞裡的 strategies/<name>/)。多條對話同時跑時,回合結束的清單差異會包含別條做的事:
   那時結果卡只認這一輪自己改過的(made;spec 技術方案 §1.2 結果卡會認錯輪),回合鎖照舊認碰過的(touched,含只讀);
   只有這一條在跑時照舊看整份差異(工具摘要不一定帶路徑) */
const RES_STRAT_PATH = /(?<![A-Za-z0-9_-])strategies[\\/]([A-Za-z0-9_-]{1,64})(?=[\\/"'\s]|$)/g;   // Windows 反斜線、`cd strategies/x` 的路徑尾
const RES_KIND_STRAT = new Set(["strategy_write", "strategy_read", "backtest", "live_tick", "scan", "validate"]);   // 這些 kind 的 kind_obj 是資料夾名(runtime _tool_kind;scan／validate 可能空著)
// 確定不碰策略資料夾的 kind(strategies/ 底下的讀寫 runtime 會判成 strategy_*)。其餘認不出碰哪支的一律當碰過(opaque):寧可多鎖,放過已經碰的會讓還原蓋掉進行中的修改
const RES_KIND_SAFE = new Set(["silent", "search", "web_read", "web_read_many", "web_act", "docs", "files", "file_read", "file_write", "cloud"]);
function resTurnTool(c) {
  const rt = RES.turn; if (!rt || !c || c.type !== "tool") return;
  const seen = [], obj = typeof c.kind_obj === "string" ? c.kind_obj : "";
  for (const s of [c.summary, c.kind_obj]) if (typeof s === "string") for (const m of s.matchAll(RES_STRAT_PATH)) seen.push(m[1]);
  // kind_obj 超長被截成「…」就不是完整名字(runtime KIND_OBJ_MAX)
  if (RES_KIND_STRAT.has(c.kind) && obj && !obj.endsWith("…")) seen.push(obj);
  let changed = false;
  for (const n of seen) if (!rt.touched.has(n)) { rt.touched.add(n); changed = true; }
  // 結果卡只認會改東西的步驟(app.js LIMIT_READONLY 以外):只讀過的那支,別條同時改了不算這一輪的(0.1.67 讀過就掛上別條的「改了程式碼」)
  if (typeof LIMIT_READONLY === "undefined" || LIMIT_READONLY.indexOf(c.kind) < 0) for (const n of seen) rt.made.add(n);
  if (!seen.length && !RES_KIND_SAFE.has(c.kind) && !rt.opaque) { rt.opaque = true; changed = true; }
  if (changed && typeof verBusy === "function") verBusy();   // 回合中才碰到眼前這支:還原鈕當場鎖
}
function resTurnOverlap() { const rt = RES.turn; if (rt) rt.overlap = true; }
function resTurnClose() { const rt = RES.turn; RES.turn = null; if (rt) rt.ts = Date.now() / 1000; return rt; }
// onTurnEnd 最後一步(回覆定稿、轉出卡都掛好之後):卡掛在哪一則由這一刻決定
function resTurnEnd(rt, cloudTouched) {
  if (!rt) return;
  rt.host = resHostNow(); rt.anchor = chatEl().lastElementChild; rt.cloud = !!cloudTouched;
  rt.go();
}
// stratRefresh + rptTurnEnd 回來之後:兩份產出到齊、回覆也定稿了才一次出(同 turnCards:回合結束才出卡,不插在串流中間)
async function resTurnParts(rt, reportsP) {
  if (!rt) return;
  await rt.snapP;
  let items = resStratItems(rt.snap, RP.list), reps = [];
  if (rt.overlap) items = items.filter((it) => rt.made.has(it.ref));
  try { reps = (await reportsP) || []; } catch (_) { reps = []; }
  items = items.concat(reps);
  if (typeof udResItems === "function") { try { items = items.concat(await udResItems(rt.udSnapP, rt.sid, rt.env, rt.at)); } catch (_) { /* 讀不到就不出那張卡 */ } }
  await rt.ready;
  if (rt.cmp) rt.hide = await rt.cmp;   // 等並排卡有結果再決定,不先畫再收
  for (const it of items) if (it.sub === "scan") await resScanFacts(it);   // 格數與落點要掃描本體:只對掃描卡讀
  resAdd(rt, items);
  if (rt.cloud) resCloudWatch(rt);
}
async function resScanFacts(it) {
  let d = null; try { d = await window.blave.loadStrategy(it.ref); } catch (_) { return; }
  const R = window.BlaveReport || {}, s = d && R.scanTag ? R.scanTag(d) : null;
  if (!s) return;
  it.facts.grid_rows = s.rows; it.facts.grid_cols = s.cols;
  if (s.single) it.facts.single = true;
  if (s.tag) it.facts.tag = s.tag;
}
// 這一輪的回覆泡泡:往回找到上一句用戶的話為止的第一則回覆——思考過程就插在它上面(busy.anchor),卡槽才會緊接在思考過程下。
// 同 export.js xpHost;沒有就回 null,真的要出卡才起一則
function resHostNow() {
  let host = null;
  for (let n = chatEl().lastElementChild; n && !n.classList.contains("you"); n = n.previousElementSibling)
    if (n.classList.contains("msg") && n.classList.contains("ai")) host = n;
  return host;
}
/* 結果卡(轉出檔、報告／回測／掃描／策略)放在思考過程下、回覆文字上(Wei 10-14,同 web .ai-results):每則一個槽,當那則的第一個子節點。
   卡只在回合結束 paintAi 定稿之後才掛——paintAi 清空整則泡泡,槽會跟著被清掉。槽裡轉出卡在前、結果卡組在後(兩份存檔各記 ts,
   重開時誰先畫不保證),結果卡組重畫時原地換。沒貼底不動 scrollTop:卡插在讀者畫面上方時 Chromium 的 scroll anchoring 已經讓
   正在讀的那行不跳,再自己補位會多跳一次 */
function resSlotPut(host, node) {
  const sc = $("chat-scroll"), atBottom = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 24;
  let slot = host.querySelector(":scope > .ai-results");
  if (!slot) { slot = resEl("div", "ai-results"); host.insertBefore(slot, host.firstChild); }
  const g = slot.querySelector(":scope > .res-group");
  if (node.classList.contains("res-group")) { if (g) g.replaceWith(node); else slot.appendChild(node); }
  else if (g) g.before(node);
  else slot.appendChild(node);
  if (atBottom) scrollChat();
}
function resHostFor(rt) {
  if (rt.host && rt.host.isConnected) return rt.host;
  // 對話分頁:那一輪的分頁還開著就到它的容器裡找(背景分頁做完、沒有回覆文字的那一輪也出卡);關掉收掉了才放棄
  const T = typeof CS !== "undefined" && rt.sid ? CS.tabs.get(rt.sid) : null;
  if (T && T.el) return withTab(T, () => resHostIn(rt));
  if (rt.sid !== sessionId) return null;
  return resHostIn(rt);
}
function resHostIn(rt) {
  const again = [...chatEl().querySelectorAll(".msg.ai")].find((n) => n.dataset.resTs === String(rt.ts));   // 切走又切回來(csOpen 重畫過)
  if (again) return again;
  if (rt.host || !rt.anchor || !rt.anchor.isConnected) return null;   // 原本那則被重畫掉了:不猜位置,紀錄已存,下次打開就在
  // 這一輪沒有回覆文字(出錯、被停止)但有產出:自己起一個 .msg.ai,接在回合結束時的最後一個東西後面
  const el = resEl("div", "msg ai"); rt.anchor.after(el); rt.host = el;
  return el;
}
/* 加卡(當場那一批,或雲端晚到的):去重、存檔、畫。晚到的插回那一輪的槽;捲動照 resSlotPut,不搶焦點 */
function resAdd(rt, items) {
  const add = items.filter((it) => !rt.items.some((x) => resSame(x, it)));
  if (!add.length) return;
  rt.items = resOrder(rt.items.concat(add));
  try { window.blave.saveTurnResults(rt.sid, { ts: rt.ts, items: add }).catch(() => {}); } catch (_) { /* 存不了:這一輪照畫,重開不回來 */ }
  const show = rt.items.filter((it) => !resHidden(rt.hide, it));   // 紀錄照存(上一行):重開之後靠結果卡找回那一支
  if (!show.length) return;
  const host = resHostFor(rt);
  if (!host) return;
  const prev = host._res, states = prev ? show.map((it) => { const i = prev.items.findIndex((x) => resSame(x, it)); return i >= 0 ? prev.states[i] : "ok"; }) : null;
  resPaint(host, show, states, add, rt.ts);
}

/* ── 畫 ── */
function resPaint(host, items, states, fresh, ts) {
  host.dataset.resTs = String(ts);
  host._res = { items, states: items.map((_, i) => (states && states[i]) || "ok") };
  const old = host.querySelector(".ai-results .res-group"), all = !!old && old.classList.contains("all");   // 晚到的卡重畫整組:展開過的保持展開
  const g = resEl("div", "res-group" + (all ? " all" : ""));
  items.forEach((it, i) => {
    const c = resCard(it, host._res.states[i], !(fresh && fresh.includes(it)));
    if (i >= RES_CAP) c.classList.add("extra");
    g.appendChild(c);
  });
  if (items.length > RES_CAP) {
    const more = resEl("button", "btn-quiet res-more", t("res.more", { n: String(items.length - RES_CAP) })); more.type = "button";
    more.addEventListener("click", () => {
      g.classList.add("all");
      const first = g.querySelector(".res.extra"), b = first && first.querySelector("button");   // 焦點給第一張新露出的卡的鈕(已刪除的沒有鈕:給卡本身)
      if (b) b.focus(); else if (first) { first.setAttribute("tabindex", "-1"); first.focus(); }
    });
    g.appendChild(more);
  }
  resSlotPut(host, g);
}
function resCard(it, state, still) {
  const card = resEl("div", "res" + (state === "gone" ? " is-gone" : "") + (still ? " is-still" : ""));
  const f = resEl("div", "f"), tx = resEl("div", "tx"), tt = resEl("div", "t", it.title), m = resEl("div", "m");
  tt.title = it.title;
  resFacts(it, state, resFmt()).forEach((grp) => {
    const kv = resEl("span", "kv");
    grp.forEach((s) => {
      if (s.cls === "tag") kv.appendChild(resEl("span", "wtag cloud", s.text));
      else if (s.cls) kv.appendChild(resEl("span", s.cls === "v" ? "v mono" : s.cls, s.text));
      else kv.append(s.text);
    });
    m.appendChild(kv);
  });
  tx.append(tt, m); f.append(resIcon(it.kind), tx); card.appendChild(f);
  if (state !== "gone") {   // 已刪除:不可點(不讓人點進死路)
    const label = t(resBtnKey(it)), b = resEl("button", "btn-fill", label); b.type = "button";
    b.setAttribute("aria-label", label + (LANG === "zh" ? "：" : ": ") + it.title);   // 一欄多顆「看回測」時讀屏分得出是哪一支
    b.addEventListener("click", () => resGo(it, card));
    card.appendChild(b);
    if (it.kind === "collect") { card._scRef = it.ref; card._scTitle = it.title; }   // 啟用之後換成「看資料」(userdata.js scCardDone)
  }
  return card;
}
// 按了才發現不在(檔案剛被刪):卡原地換成已刪除態,唸一句;中欄停在按下去之後到的地方(報告清單 / 歡迎頁)
function resGone(it, card) {
  const host = card.closest(".msg.ai"), g = resCard(it, "gone", true);
  if (card.classList.contains("extra")) g.classList.add("extra");
  card.replaceWith(g);
  if (host && host._res) { const i = host._res.items.findIndex((x) => resSame(x, it)); if (i >= 0) host._res.states[i] = "gone"; }
  srSay(t(it.kind === "report" ? "res.gone.report" : it.kind === "userdata" ? "ud.gone" : "res.gone.strat"));
}

/* ── 按了之後(spec §5)── */
async function resGo(it, card) {
  brYield();
  const now = typeof ENV !== "undefined" ? ENV.cur : "local";
  if (it.env !== now && !envSwitchGuarded(it.env)) return;   // 別的框開著 / 選字中:切不了就不動
  if (it.kind === "userdata") { const r = await resOpenUd(it); if (r === false) resGone(it, card); return; }
  if (it.kind === "collect") { if (typeof scCardGo === "function") scCardGo(it, card.querySelector("button")); return; }   // 設定卡由外殼重跑試跑;啟用過的開詳情
  trackFeature(it.kind === "report" ? "result_report" : "result_strategy");
  const r = it.kind === "report" ? await resOpenReport(it) : await resOpenStrat(it);
  if (r === false) resGone(it, card);
}
// 手動資料的〔看資料〕:那筆還在就開詳情,不在了回 false(卡換成已刪除態)
async function resOpenUd(it) {
  let r = null; try { r = await window.blave.udDetail(it.ref); } catch (_) { return null; }
  if (r && r.error === "NOT_FOUND") return false;
  if (typeof udOpenDetail === "function") await udOpenDetail(it.ref);
  return true;
}
// 回 true = 開了;false = 確定不在了;null = 等的時候切走了,不下結論
async function resOpenReport(it) {
  const env = it.env;
  if (!(await rptOpen())) return null;
  let list = RPT.data[env];
  if (!list || !list.some((r) => r.id === it.ref)) { await rptLoad(env, true); list = RPT.data[env]; }   // 這一輪剛寫的可能還不在手上那份清單裡
  if (libEnv() !== env || !rptBag(env).open) return null;
  if (list && !RPT.failed[env] && !list.some((r) => r.id === it.ref)) return false;
  rptShowRead(it.ref);   // 清單讀不到(雲端停機、斷線):照開,閱讀層自己講「讀不到這份報告」+ 重新查看
  return true;
}
async function resOpenStrat(it) {
  if (it.env === "cloud") {
    const st = typeof TR_BAGS !== "undefined" && TR_BAGS.cloud ? TR_BAGS.cloud.st : null;
    if (st && st.cloud && st.cloud.code === "OK" && !envCloudList(st).some((x) => x.name === it.ref)) return false;
    await rpCloudSelect(it.ref, true);
    resFocusHead();
    return true;
  }
  if (!RP.list.some((x) => x.name === it.ref)) return false;
  await stratSelect(it.ref, true);
  if (RP.name !== it.ref || !RP.data) return RP.name === null ? false : null;
  rpShowTab(RP.data.stats ? resTab(it) : "code");
  resFocusHead();
  return true;
}
function resFocusHead() {
  const h = $("rp-name");
  if (!h.hasAttribute("tabindex")) h.setAttribute("tabindex", "-1");   // 同 #tr-h:標題可被程式聚焦、不進 Tab 序
  if (h.offsetParent) h.focus();
}

/* ── 雲端策略:回合結束後跟著雲端清單等(清單是 trade.js 的輪詢在更新;最多 10 分鐘,新的一輪碰雲端就換它等)── */
function resCloudSnap() {
  const st = typeof TR_BAGS !== "undefined" && TR_BAGS.cloud ? TR_BAGS.cloud.st : null;
  return st && st.cloud && st.cloud.code === "OK" ? new Map(envCloudList(st).map((x) => [x.name, x.mtime])) : null;
}
// 雲端組合裡的那幾支(amounts / weights / exchanges 三張表的 key,同主行程 inPortfolio):跑著的,updated_at 每根 K 都在變
function resCloudLive(st) {
  const c = st && st.report && st.report.config, out = new Set();
  if (c) ["amounts", "weights", "exchanges"].forEach((k) => { if (c[k] && typeof c[k] === "object") Object.keys(c[k]).forEach((n) => out.add(n)); });
  return out;
}
function resCloudWatch(rt) {
  if (RES.cw) clearTimeout(RES.cw.timer);
  const w = RES.cw = { rt, until: Date.now() + RES_CLOUD_WAIT_MS, seen: new Set(rt.items.filter((x) => x.env === "cloud" && x.kind === "strategy").map((x) => x.ref)), timer: null };
  const tick = () => {
    if (RES.cw !== w) return;
    const st = typeof TR_BAGS !== "undefined" && TR_BAGS.cloud ? TR_BAGS.cloud.st : null;
    if (st && st.cloud && st.cloud.code === "OK") {
      const items = resCloudItems(rt.cloudSnap, envCloudList(st), rt.at, resCloudLive(st), w.seen, rt.noBt);
      if (items.length) resAdd(rt, items);
    }
    if (Date.now() > w.until) { RES.cw = null; return; }
    try { window.blave.cloudRefresh().catch(() => {}); } catch (_) { /* 下一輪輪詢會補 */ }
    w.timer = setTimeout(tick, RES_CLOUD_POLL_MS);
  };
  tick();
}

/* ── 重開 app / 切回舊對話(app.js csOpen):照時間跟逐字稿交錯,ts = 回合結束 → 排在那一輪回覆之後 ── */
async function resHistoryItems(sid) {
  let rows = []; try { rows = await window.blave.loadTurnResults(sid); } catch (_) { return []; }
  if (!Array.isArray(rows) || !rows.length) return [];
  const all = rows.flatMap((r) => r.items), need = (k, e) => all.some((x) => x.kind === k && x.env === e);
  const cur = {};   // `${kind}|${env}` → Map ref → ver;沒有這一格 = 那份清單不在手上(不知道)
  if (need("strategy", "local")) { try { cur["strategy|local"] = new Map((await window.blave.listStrategies()).map((x) => [x.name, resStratVer(x)])); } catch (_) { /* 不知道 */ } }
  if (need("report", "local")) {
    let d = RPT.data.local;
    if (!d) { try { const r = await window.blave.reportsList(); d = r && Array.isArray(r.reports) ? r.reports : null; } catch (_) { d = null; } }
    if (d) cur["report|local"] = new Map(d.filter((r) => r && typeof r.id === "string").map((r) => [r.id, rptKey(r)]));
  }
  const st = typeof TR_BAGS !== "undefined" && TR_BAGS.cloud ? TR_BAGS.cloud.st : null;   // 雲端:手上有成功讀過的清單才對,不另外去問
  if (st && st.cloud && st.cloud.code === "OK") cur["strategy|cloud"] = new Map(envCloudList(st).map((x) => [x.name, null]));
  if (RPT.data.cloud && !RPT.failed.cloud) cur["report|cloud"] = new Map(RPT.data.cloud.map((r) => [r.id, rptKey(r)]));
  const now = (it) => { const m = cur[it.kind + "|" + it.env]; return !m ? undefined : m.has(it.ref) ? { ver: m.get(it.ref) } : null; };
  return rows.map((r) => ({ ts: r.ts, res: { ts: r.ts, items: r.items, states: r.items.map((it) => resState(it, now(it))) } }));
}
function resRestore(e) {
  const host = resHostNow() || addMsg("ai", "");
  resPaint(host, e.items, e.states, null, e.ts);
}
/* 切語言(applyStatic):卡上的字是畫的當下 t() 填的,照 host._res 記著的項目與狀態原地重畫(0.1.11 Windows 真機:切 en 後卡還是中文) */
function resRelang() {
  $("chat-scroll").querySelectorAll(".msg.ai").forEach((host) => { if (host._res) resPaint(host, host._res.items, host._res.states, null, Number(host.dataset.resTs)); });
}
