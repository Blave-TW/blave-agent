// 回合失敗卡(spec desktop-turn-failed-2026-11-29)。純 node:切 renderer 原文跑在假 DOM 上,不起 Electron。
//   1. 白名單:四個事件外殼這份 = api 那份(逐字逐序),每日去重、畫面可送
//   2. faultPick:spec §10 的 30 列配表(每列同時斷言 fault_shown 的來源)＋性質測試(講「沒有跑」的三張,工具一定沒跑過)
//   3. 「錯誤訊息」摺疊的原文:哪些進、哪些不進;上畫面前先過主行程遮蔽、用 textContent
//   4. 重送綁在卡上:兩輪之後按第一張卡,送出第一句、它的附件與對象
//   5. 那一輪出了「中途斷了」:餘額卡、登入卡、資料卡都沒有〔再送一次〕;沒出的都有;每輪上限卡永遠有;付完款不自動接續
//   6. 句子選本機或雲端;卡上對象是雲端、雲端主機不能接指令時不送、講一句、鈕不變
// 跑法:node tests/check_shell_turn_fault.js
const fs = require("fs"), path = require("path");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const app = read("app.js"), ct = read("chattabs.js"), ak = read("apikey.js"), p3 = read("planv3.js"), trade = read("trade.js");
const STR = new Function(read("strings.js") + "; return STRINGS;")();
const { EVENTS, FROM_RENDERER } = require(path.join(SHELL, "telemetry.js"));
const tmSrc = fs.readFileSync(path.join(SHELL, "telemetry.js"), "utf8");
const cut = (src, a, b) => { const i = src.indexOf(a), j = src.indexOf(b, i + a.length); if (i < 0 || j < 0) throw new Error("找不到標記:" + a); return src.slice(i, j); };
const fnOf = (src, name) => { const i = src.search(new RegExp("(async )?function " + name + "\\(")); if (i < 0) throw new Error("找不到 " + name); return src.slice(i, src.indexOf("\n}", i) + 2); };
const lineOf = (src, re) => { const m = src.match(re); if (!m) throw new Error("找不到 " + re); return m[0]; };
const show = (d) => { try { return JSON.stringify(d); } catch (_) { return String(d); } };   // 失敗細節裡有互相指的物件(卡 ↔ 記錄)時不要讓印細節自己丟例外
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + show(d))); if (!c) red++; };

// ── 1. 白名單 ──
const SPEC = {
  fault_shown: ["k", ["up.chunk", "up.text", "ns.chunk", "ns.text", "ns.exit", "ns.none", "part.chunk", "part.text", "part.exit", "part.none", "max.chunk", "net.text", "net.exit"]],
  fault_act: ["on", ["up_resend", "ns_resend", "net_resend", "check", "narrow", "details"]],
  fault_again: ["kind", ["up", "ns", "part", "max", "net"]],
  fault_recover: ["kind", ["up", "ns", "part", "max", "net"]],
};
ok("1 telemetry.js:四個事件各一個屬性、值逐字逐序同 spec §7", Object.keys(SPEC).every((e) => JSON.stringify(EVENTS[e]) === JSON.stringify({ [SPEC[e][0]]: SPEC[e][1] })), Object.keys(SPEC).map((e) => EVENTS[e]));
ok("1 事件名與每個值 ≤16 字、不含去重鍵的分隔符 ':'", Object.keys(SPEC).every((e) => e.length <= 16 && SPEC[e][1].every((v) => v.length <= 16 && v.indexOf(":") < 0)));
{ const dl = cut(tmSrc, "const DAILY = [", "];");
  ok("1 四個都由畫面送(FROM_RENDERER)、每日去重(DAILY)", Object.keys(SPEC).every((e) => FROM_RENDERER.includes(e) && dl.includes('"' + e + '"'))); }
{ const apiPy = path.join(process.env.BLAVE_API_DIR || path.join(__dirname, "..", "..", "api"), "openclaw", "desktop_telemetry.py");
  if (!fs.existsSync(apiPy)) console.log("SKIP  api 白名單比對(設 BLAVE_API_DIR 或用 monorepo 版面)");
  else { const api = fs.readFileSync(apiPy, "utf8"), parsed = {};
    for (const m of api.matchAll(/"([a-z_]+)": \{"props": \{"([a-z_]+)": \(([^)]*)\)\}, "once": False\}/g)) parsed[m[1]] = [m[2], [...m[3].matchAll(/"([^"]+)"/g)].map((x) => x[1])];
    ok("1 api 白名單有這四個,屬性名與值逐字逐序相同(api 要先上:舊 api 對不認得的事件回 400、不落表)", Object.keys(SPEC).every((e) => JSON.stringify(parsed[e]) === JSON.stringify(SPEC[e])), Object.keys(SPEC).map((e) => parsed[e] || null)); } }

// ── 2. faultPick ──
const P = new Function(lineOf(app, /^const TURN_NET_RE = [^\n]*/m) + "\n" + cut(app, "const KF = {", "function kfShow(") + "\nreturn { KF, KF_CODE, KF_RAW_RE, faultPick, kfRawText };")();
// 沒寫到的欄位取預設:零工具、沒有既有卡、沒有錯誤訊號、沒有泡泡、沒有 done、結束碼 0。faulted 照 turnEndPost 的判準從其他欄位算(列上自己寫了就用列上的)
const mkIn = (o) => { const i = { stopped: false, code: null, errChunk: false, raw: "", own: null, changed: false, hadTool: false, done: false, gotReply: false, ask: false, exit: 0, errTail: "", ...o };
  if (i.code && !("errChunk" in o)) i.errChunk = true;
  if (i.changed) i.hadTool = true;
  if (!("faulted" in o)) i.faulted = !i.stopped && (i.exit !== 0 || !!i.own || i.errChunk || !i.gotReply);
  return i; };
const NET_TAIL = "Traceback (most recent call last):\n  x = get(timeout=30)\nError: getaddrinfo ENOTFOUND api.blave.org";
const ROWS = [   // [#, 輸入, 結果("卡.來源" 或 null)]
  [1, { stopped: true, code: "max_turns", hadTool: true, exit: 1 }, null],
  [2, { code: "max_turns" }, "max.chunk"],
  [3, { own: "card", code: "max_turns" }, "max.chunk"],
  [4, { own: "card", changed: true, code: "partial" }, "part.chunk"],
  [5, { own: "card", changed: true, exit: 1 }, "part.exit"],
  [6, { own: "card", hadTool: true, code: "partial" }, null],
  [7, { own: "card" }, null],
  [8, { own: "card", changed: true }, "part.none"],            // 回合結束才判出沒登入(那張卡不設 turnFaulted,own 由呼叫端另外帶)
  [9, { own: "card" }, null],
  [10, { own: "cap", changed: true, code: "partial" }, null],
  [11, { changed: true, code: "partial" }, "part.chunk"],      // 資料卡不算既有專屬卡:own 是 null
  [12, { code: "partial" }, "part.chunk"],
  [12.1, { code: "partial", changed: true }, "part.chunk"],
  [13, { done: true, gotReply: true }, null],
  [14, { done: true, gotReply: true, exit: 1, hadTool: true }, null],
  [15, { done: true, gotReply: true, exit: 1, errTail: NET_TAIL }, null],
  [16, { ask: true, hadTool: true }, null],
  [17, { gotReply: true, exit: 1, hadTool: true }, "part.exit"],
  [18, { exit: 1, hadTool: true }, "part.exit"],
  [19, { raw: "API Error: 500 upstream", hadTool: true }, "part.text"],
  [20, { gotReply: true, raw: "API Error: 500 upstream", hadTool: true, faulted: false }, "part.text"],
  [21, { gotReply: true, exit: 1 }, "part.exit"],
  [22, { raw: "API Error: Connection error." }, "net.text"],
  [23, { exit: 1, errTail: NET_TAIL }, "net.exit"],
  [24, { code: "not_started_upstream" }, "up.chunk"],
  [25, { raw: "API Error: 529 overloaded" }, "up.text"],
  [25.1, { raw: "API Error: Request timed out." }, "up.text"],
  [25.2, { raw: "API Error: 429 rate limited" }, "up.text"],
  [26, { code: "not_started" }, "ns.chunk"],
  [26.1, { code: "weird_new_code" }, "ns.chunk"],
  [26.2, { errChunk: true }, "ns.chunk"],
  [26.3, { raw: "API Error: 400 bad request" }, "ns.text"],
  // 已經回了一半才斷(沒有 done):跟第 21 列同一種,有沒有錯誤訊號都是中途斷了——講「沒有跑」跟上面那半則對不上
  [27, { gotReply: true, code: "not_started" }, "part.chunk"],
  [27.1, { gotReply: true, raw: "API Error: 500 upstream" }, "part.text"],
  [27.2, { gotReply: true, code: "not_started", reason: "network" }, "part.chunk"],
  [27.3, { gotReply: true, raw: "API Error: 400 bad", faulted: false }, "part.text"],
  [28, { exit: 1, errTail: "Traceback\nValueError: boom" }, "ns.exit"],
  [29, {}, "ns.none"],
  [30, { done: true, gotReply: true }, null],                   // 回覆內文中段出現 API Error:不在段首,原文沒被記下(raw 是空的)
  // 稽核補的列:第 5、6 步都要「沒有錯誤訊號」、第 6 步還要結束碼 0;第 9 步 stderr 那條要「失敗」;第 11 步「有錯誤訊號」自己就夠(不必失敗)
  [31, { done: true, gotReply: true, errChunk: true }, "ns.chunk"],                    // 講完了又收到沒帶碼的 error chunk:不算第 5 步
  [32, { done: true, gotReply: true, raw: "API Error: 400 bad", faulted: false }, "ns.text"],   // 有泡泡、結束碼 0、零工具、引擎原文:原文被收走,卡一定要出
  [33, { ask: true, exit: 1 }, "ns.exit"],                                             // 互動卡＋非 0:不算第 6 步
  [34, { ask: true, errChunk: true }, "ns.chunk"],                                     // 互動卡＋錯誤訊號:不算第 6 步
  [35, { ask: true, raw: "API Error: 503" }, "up.text"],
  [36, { gotReply: true, errTail: NET_TAIL, faulted: false }, null],                    // 沒失敗:stderr 尾行有網路字樣也不出「連不上」
  [37, { hadTool: true, exit: 1, errTail: NET_TAIL }, "part.exit"],
  [38, { hadTool: true, raw: "API Error: 500", gotReply: false }, "part.text"],
  // 不是從頭看到的回合(blind:重開視窗、重載、開成分頁才接上):當成工具跑過、做過會改東西的步驟,不講「沒有跑」
  [39, { blind: true, exit: 1, errTail: NET_TAIL }, "part.exit"],
  [40, { blind: true, raw: "API Error: Connection error" }, "part.text"],
  [41, { blind: true, code: "not_started_upstream" }, "part.chunk"],
  [42, { blind: true }, "part.none"],                                                  // 沒有 done、沒有泡泡、結束碼 0
  [43, { blind: true, own: "card" }, "part.none"],                                     // 接上的回合撞既有卡:多一張中途斷了(偏保守)
  [44, { blind: true, done: true }, null],                                             // 接上時回覆已經送完、只看到 done:正常結束,不出卡
  [45, { blind: true, done: true, errChunk: true }, "part.chunk"],                     // 有 done 也有錯誤訊號:照出
  [46, { blind: true, done: true, exit: 1 }, "part.exit"],                             // 有 done 但非 0 結束、沒看到泡泡:照出
  // runtime 判好的 reason=network:零工具 → 連不上(不是「沒有跑起來」);工具跑過、不是從頭看到、按了停止都照原本的規則
  [48, { code: "not_started", reason: "network" }, "net.text"],
  [49, { code: "not_started_upstream", reason: "network" }, "net.text"],
  [50, { code: "partial", hadTool: true, reason: "network" }, "part.chunk"],
  [51, { code: "not_started", blind: true, reason: "network" }, "part.chunk"],
  [52, { code: "not_started", reason: "model" }, "ns.chunk"],
  // 第二道保證自己那一行:有碼、errChunk 卻是假(實際接線不會發生)、工具跑過、沒失敗 → 第 7 步攔不到,第 9 步前那一行要擋住
  [47, { code: "not_started_upstream", errChunk: false, hadTool: true, gotReply: true, faulted: false }, null],
];
const kOf = (r) => (r ? r.card + "." + r.src : null);
{ const bad = ROWS.filter(([, i, want]) => kOf(P.faultPick(mkIn(i))) !== want).map(([n, i]) => [n, kOf(P.faultPick(mkIn(i)))]);
  ok("2 配表 " + ROWS.length + " 列:出哪一張卡、fault_shown 記哪個來源,逐列對", bad.length === 0, bad); }
ok("2 列 20 的 faulted 真的是假(先有泡泡、後有引擎原文、結束碼 0):靠「有錯誤訊號」那一半攔成中途斷了", mkIn(ROWS.find((r) => r[0] === 20)[1]).faulted === false);
ok("2 回覆內文中段的 API Error 不算引擎原文(只認整段開頭);開頭的三種形狀都認", !P.KF_RAW_RE.test("你問的 API Error: 500 是上游的錯") && !P.KF_RAW_RE.test("原因是 API Error: Connection error")
  && ["API Error: 500 x", "Failed to authenticate. API Error: 404", "API Error: Connection error.", "API Error: Request timed out."].every((s) => P.KF_RAW_RE.test(s)));
// 性質:窮舉輸入。講「沒有跑」「什麼都沒動」的三張(up、ns、net)只在工具沒跑過時出;每個輸出都在白名單上,而且白名單的十三個值都走得到
{ const B = [false, true], seen = new Set(); let n = 0; const broke = [];
  const CODES = [null, "max_turns", "partial", "not_started", "not_started_upstream", "zzz"], RAWS = ["", "API Error: Connection error", "API Error: 503", "API Error: Request timed out", "API Error: 400"];
  for (const stopped of B) for (const code of CODES) for (const chunkNoCode of B) for (const raw of RAWS) for (const own of [null, "card", "cap"]) for (const changed of B) for (const hadTool of B)
    for (const done of B) for (const gotReply of B) for (const ask of B) for (const exit of [0, 1]) for (const errTail of ["", NET_TAIL]) for (const faulted of B) for (const blind of B) {
      const i = { stopped, code, errChunk: chunkNoCode, raw, own, changed, hadTool: hadTool || changed, done, gotReply, ask, exit, errTail, faulted, blind };
      const r = P.faultPick(i); n++;
      if (!r) continue;
      seen.add(kOf(r));
      if (["up", "ns", "net"].includes(r.card) && (i.hadTool || i.blind)) broke.push(i);
      if (stopped) broke.push(i);
    }
  ok("2 性質(窮舉 " + n + " 組):出 up／ns／net 時工具一定沒跑過、而且這一輪是從頭看到的(碼與 errChunk 各自獨立窮舉);按了停止一律不出", broke.length === 0, broke.slice(0, 3));
  ok("2 窮舉出來的值 = fault_shown 白名單那十三個(一個不多、一個不少)", seen.size === SPEC.fault_shown[1].length && [...seen].every((k) => SPEC.fault_shown[1].includes(k)), [...seen].sort()); }
ok("2 四個碼對到哪一張卡;每張卡一顆鈕(up／ns／net 再送一次、part 確認做到哪、max 縮小範圍再問);只有 max 是灰記號",
  JSON.stringify(P.KF_CODE) === JSON.stringify({ not_started_upstream: "up", not_started: "ns", partial: "part", max_turns: "max" })
  && JSON.stringify(Object.keys(P.KF).map((k) => [k, P.KF[k].act, !!P.KF[k].gray])) === JSON.stringify([["up", "resend", false], ["ns", "resend", false], ["part", "check", false], ["max", "narrow", true], ["net", "resend", false]]));

// ── 3. 「錯誤訊息」的原文 ──
ok("3 認得碼的 chunk 那句不進摺疊;不認得的碼／沒帶碼的 message 進", P.kfRawText([{ code: "partial", msg: "中途斷了" }], "", 0, "") === "" && P.kfRawText([{ code: "zzz", msg: "boom" }, { code: null, msg: "bang" }], "", 0, "") === "boom\n\nbang");
ok("3 引擎原文整段;非 0 結束 = exit N 換行接 stderr 最後 300 字", P.kfRawText([], "API Error: 500 x", 0, "") === "API Error: 500 x"
  && P.kfRawText([], "", 3, "a".repeat(400)) === "exit 3\n" + "a".repeat(300) && P.kfRawText([], "", 1, "") === "exit 1" && P.kfRawText([], "", 0, "") === "");
ok("3 多段的順序固定:引擎原文 → error chunk 的訊息 → 結束碼與 stderr,段與段空一行", P.kfRawText([{ code: "zzz", msg: "chunk 訊息" }], "API Error: 500 x", 2, "stderr 尾") === "API Error: 500 x\n\nchunk 訊息\n\nexit 2\nstderr 尾");
ok("3 行程被訊號收掉(結束碼 null):寫 exit signal,不寫 exit null", P.kfRawText([], "", null, "killed") === "exit signal\nkilled" && !/null/.test(P.kfRawText([], "", null, "")));
{ const long = P.kfRawText([{ code: null, msg: "m".repeat(9000) }], "API Error: 500 " + "r".repeat(9000), 1, "最後的 stderr");
  ok("3 引擎原文與 chunk 訊息很長:各自截短,整段在主行程收的 8192 字以內,結束碼與 stderr 沒被切掉", long.length < 8192 && /\n\nexit 1\n最後的 stderr$/.test(long) && long.indexOf("API Error: 500") === 0, long.length); }

// ── 假 DOM ──
class El {
  constructor(tag) { this.tagName = String(tag).toUpperCase(); this.children = []; this.parentNode = null; this.attrs = {}; this.dataset = {}; this.hidden = false; this.disabled = false; this.open = false; this.value = "";
    this._text = ""; this._cls = new Set(); this._on = {};
    const s = this._cls; this.classList = { add: (...c) => c.forEach((x) => s.add(x)), remove: (...c) => c.forEach((x) => s.delete(x)), contains: (c) => s.has(c),
      toggle: (c, f) => { const on = f === undefined ? !s.has(c) : !!f; if (on) s.add(c); else s.delete(c); return on; } }; }
  set className(v) { this._cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach((c) => this._cls.add(c)); }
  get className() { return [...this._cls].join(" "); }
  set textContent(v) { this.children.forEach((c) => { c.parentNode = null; }); this.children = []; this._text = String(v); }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
  set innerHTML(_v) { throw new Error("innerHTML 不准用"); }
  get firstChild() { return this.children[0] || null; }
  get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === ROOT; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  appendChild(c) { if (c.parentNode) c.remove(); c.parentNode = this; this.children.push(c); return c; }
  append(...cs) { cs.forEach((c) => this.appendChild(c)); }
  before(c) { if (c.parentNode) c.remove(); const p = this.parentNode; c.parentNode = p; p.children.splice(p.children.indexOf(this), 0, c); }
  remove() { if (this.parentNode) { const p = this.parentNode; p.children.splice(p.children.indexOf(this), 1); this.parentNode = null; } }
  addEventListener(t, f) { (this._on[t] = this._on[t] || []).push(f); }
  fire(t) { return Promise.all((this._on[t] || []).map((f) => f({ type: t }))); }
  focus() { FOCUS.el = this; }
}
const ROOT = new El("root"), CHAT = new El("div"), TA = new El("textarea"), TAWAIT = new El("p"), FOCUS = { el: null };
ROOT.append(CHAT, TA, TAWAIT);
const LOG = { sent: [], ev: [], redact: [], busyTold: 0 }, resent = { n: 0 };
const env = {
  document: { createElement: (t) => new El(t) }, window: { blave: { redactText: (x) => { LOG.redact.push(x); return Promise.resolve("⟦遮過⟧ " + x.length + " 字"); } } },
  $: (id) => (id === "ta" ? TA : id === "ta-wait" ? TAWAIT : new El("div")), chatEl: () => CHAT, busyPin() {}, scrollChat() {}, srSay() {}, autosize() {}, LANG: "zh",
  t: (k, v) => { let s = STR.zh[k]; if (typeof s !== "string") throw new Error("沒有這個字串:" + k); for (const x of Object.keys(v || {})) s = s.split("{" + x + "}").join(v[x]); return s; },
  SYS_RELANG: new WeakMap(), tabBound: (f) => f, trackEvent: (e, p) => LOG.ev.push([e, p]), trackFeature() {}, busySendTell: () => { LOG.busyTold++; },
  submitMessage: (m, o) => { LOG.sent.push([m, o]); return Promise.resolve(env.SEND_OK); }, SEND_OK: true,
  resent, VIEW_ENV: "local", chatViewing: () => ({ env: env.VIEW_ENV }), CS: { cur: "tab-1" }, TR_BAGS: { cloud: { st: null } }, creditCards: [], LOCAL_FAULTS: [], cmdLine: () => "cmd", hasData: () => true, dataReadyText: () => "資料可以用了", dataCardState: () => ({ text: "還拿不到" }),
  hasToken: true, authRevoked: () => false, acctSub: () => null, acctAction: () => ({ label: "儲值" }), acctCrypto: () => null, laiSecond: () => null, acctShown() {}, acctBackTrack() {}, acctFreeUpText: () => "", acctBuiltText: () => "",
  dataCardSync() {}, planWatch() {}, RP: { list: [] }, cur: "blave", P3: {}, akTurnProvider: () => "DeepSeek", setOpen: () => Promise.resolve(), setCat() {}, mpOpen() {}, akOpen() {},
  agentLoginRun: () => Promise.resolve({ ok: true }),
};
const VARS = "var SYS_QUIET = false, running = false, turnFaultEl = null, turnOwn = null, turnEnv = 'local', turnFromKf = null, tabKf = null, turnRec = null, acct = null, acctCard = null, acctGone = null, dataCard = null,"
  + " loginPending = null, oauthPending = false, lastUserText = '', lastUserAttachments = [], turnSeqMine = 0, turnReason = null, turnDetail = '', turnHadTool = true, turnChanged = false, turnSeen = true, acctRetry = 0, acctPending = 0, acctSettled = false, acctAt = 0;";
const SRC = [VARS, lineOf(app, /^const recNew = [^\n]*/m), lineOf(app, /^const recCan = [^\n]*/m), lineOf(app, /^const resendable = [^\n]*/m), lineOf(app, /^function sysLz\(fn\)[^\n]*/m),
  lineOf(app, /^function cloudGateTell\(\)[^\n]*/m), lineOf(app, /^function resendSecond\(card\)[^\n]*/m), lineOf(app, /^function localAuthFault\(kind, status\)[^\n]*/m),
  cut(app, "function faultCard()", "/* 「再送一次」"), cut(app, "const KF = {", "/* 回合進行中的文字先不進回覆區"),
  lineOf(app, /^function canResend\(\)[^\n]*/m), ...["recGated", "resendRec", "resendState", "addFault", "localLoginFlow", "creditFlow", "acctCardKind", "acctPaint", "dataCardSync"].map((n) => fnOf(app, n)),
  fnOf(app, "blaveLoginFlow"), fnOf(trade, "envCloudKind"), lineOf(trade, /^function envCloudGated\(\)[^\n]*/m), cut(ak, "const AK_FAULT_RE", "\n}\n") + "\n}", lineOf(p3, /^function p3TurnDirty\(\)[^\n]*/m), fnOf(p3, "p3ResumeToken"), fnOf(p3, "p3Resume"),
  fnOf(app, "acctCheck").replace("async function acctCheck(", "async function acctCheckReal("), "function acctCheck() {} function p3FreeCardPaint() {} function waitChanged() {} function acctSet(x) { acct = x; } function planWatchIdle() {} async function authSync() {} var AUTH = { revoked: false }; function resendLast() { resent.n++; return Promise.resolve(true); }",
  "return { run: (code) => eval(code), faultCard, kfShow, addFault, akFault, recNew, resendState, resendSecond, resendRec, acctPaint, dataCardSync, p3ResumeToken, p3Resume, faultPick, acctCheckReal };"].join("\n");
const S = new Function("env", "with (env) { " + SRC + " }")(env);
const tick = () => new Promise((r) => setImmediate(r));
const mineRec = (o) => ({ ...S.recNew(), mine: true, text: "幫我市價買 0.1 BTC", typed: true, viewing: { env: "local" }, ...o });
const cardOf = (el) => { const body = el.children[1], [text, act, sub] = body.children, [b1, b2] = act.children; return { el, text, b1, b2, sub, label: b1.hidden ? null : b1.textContent, second: b2.hidden ? null : b2.textContent }; };
const last = () => cardOf(CHAT.children[CHAT.children.length - 1]);
const startTurn = (rec, envv) => { S.run("turnRec = null"); env.__rec = rec; S.run("turnRec = env.__rec; turnEnv = " + JSON.stringify(envv || "local") + "; turnOwn = null; turnFromKf = null; running = false; turnReason = null; turnHadTool = true; turnChanged = false; turnSeen = true;"); return rec; };
const reset = () => { LOG.sent.length = 0; LOG.ev.length = 0; LOG.redact.length = 0; LOG.busyTold = 0; env.SEND_OK = true; TA.value = ""; TAWAIT.textContent = ""; delete TAWAIT.dataset.i18n; env.creditCards.length = 0; env.TR_BAGS.cloud.st = null; };
const cloudState = (state) => { env.TR_BAGS.cloud.st = { cloud: { code: "OK", machine: { state } } }; };

(async () => {
  // ── 3(再續). 引擎原文 detail、額度與方案不給〔再送一次〕 ──
  { const keep = env.window.blave.redactText, KEY = "sk-" + "k".repeat(40), HOME = "/Users/someone";
    env.window.blave.redactText = (x) => { LOG.redact.push(x); return Promise.resolve(x.split(KEY).join("⟦key⟧").split(HOME).join("~")); };
    reset(); let r = startTurn(mineRec()); const det = HOME + "/x " + "d".repeat(270) + " " + KEY + " " + "e".repeat(200);
    S.kfShow({ card: "ns", src: "chunk" }, r, "exit 1", det); await tick(); await tick(); await tick();
    const pre = last().sub.children[0].children[1].textContent;
    ok("3 detail:先遮再截到 300 字(金鑰跨在 300 字的位置也不會露半截)、家目錄遮掉、排在結束碼前面", pre === (("~/x " + "d".repeat(270) + " ⟦key⟧ " + "e".repeat(200)).slice(0, 300) + "…\n\nexit 1") && !/sk-k|someone/.test(pre) && LOG.redact.includes(det), pre);
    r = startTurn(mineRec()); S.kfShow({ card: "ns", src: "chunk" }, r, "", "Quota exceeded."); await tick(); await tick(); await tick();
    ok("3 只有 detail 也出摺疊", last().sub.hidden === false && last().sub.children[0].children[1].textContent === "Quota exceeded.");
    env.window.blave.redactText = keep;
    const label = (kind, card, reason) => { reset(); env.cur = kind; const rr = startTurn(mineRec()); S.run("turnReason = " + JSON.stringify(reason)); S.kfShow({ card, src: "chunk" }, rr, ""); return last().label; };
    const RS = STR.zh["fault.resend"], got = [];
    for (const kind of ["codex", "claude", "blave", "apikey"]) for (const card of ["ns", "up"]) for (const reason of ["credit", "plan", "model", "http4xx", null]) {
      const want = (kind === "codex" || kind === "claude") && (reason === "credit" || reason === "plan") ? null : RS;
      if (label(kind, card, reason) !== want) got.push([kind, card, reason]); }
    ok("4 額度用完、方案不含:自己的 Codex、Claude 那張卡沒有〔再送一次〕;Blave AI、自帶金鑰與其他原因照舊有", got.length === 0, got);
    ok("4 …中途斷了那張照舊是〔確認做到哪〕;連不上照舊有〔再送一次〕", label("codex", "part", "credit") === STR.zh["kf.check"] && label("codex", "net", "network") === RS);
    // 卡出來之後才換 AI 或開下一輪:重畫不能把鈕變回來
    reset(); env.cur = "codex"; r = startTurn(mineRec()); S.run("turnReason = 'credit'"); S.kfShow({ card: "ns", src: "chunk" }, r, ""); S.run("turnReason = null"); env.cur = "blave"; const elc = CHAT.children[CHAT.children.length - 1]; env.SYS_RELANG.get(elc)();
    ok("4 …之後換 AI、換語言重畫,鈕也不會冒回來", cardOf(elc).label === null); env.cur = "blave"; S.run("turnReason = null"); }
  // ── 用量上限卡:真的 limitFault 與 addFault,只讀、動過東西兩種都沒有〔再送一次〕 ──
  { const LF = new Function("t", "LANG", "setOpen", "setCat", cut(app, "const LIMIT_RULES = [", "function classifyFault(") + "\nreturn { limitMatch, limitFault };")(env.t, "zh", env.setOpen, env.setCat), got = [];
    const RAW = "You’ve hit your usage limit. Upgrade to Plus to continue using Codex (https://chatgpt.com/explore/plus), or try again at 8:06 PM.";
    for (const changed of [false, true]) { reset(); const r = startTurn(mineRec()); S.run("turnChanged = " + changed); const mk = () => LF.limitFault(LF.limitMatch(RAW, "codex"), "codex"); S.addFault(mk(), mk); const el = CHAT.children[CHAT.children.length - 1];
      if (changed) S.kfShow({ card: "part", src: "chunk" }, r, ""); env.SYS_RELANG.get(el)(); const c0 = cardOf(el); got.push([c0.label, c0.second, changed ? last().label : null, /20:06/.test(c0.text.textContent)]); }
    ok("上限卡只有〔切換 AI〕;動過東西時下面接〔確認做到哪〕;兩種都沒有〔再送一次〕", JSON.stringify(got) === JSON.stringify([[STR.zh["fault.limitBtn"], null, null, true], [STR.zh["fault.limitBtn"], null, STR.zh["kf.check"], true]]), got); }
  // ── 滿 35 分鐘、一個字都沒回(看得到步驟用長句,看不到用短句) ──
  { const got = []; for (const [st, key] of [["", "kf.time"], ["turnHadTool = false", "kf.timeBare"], ["turnSeen = false", "kf.timeBare"]]) {
      reset(); const r = startTurn(mineRec()); S.run("turnReason = 'wall_clock';" + st); S.kfShow({ card: "part", src: "chunk" }, r, "exit 1", "x"); await tick(); await tick(); const c0 = last(); got.push([c0.text.textContent === STR.zh[key], c0.label, c0.sub.hidden, LOG.redact.length]); }
    ok("時間到的卡:從頭看到又有步驟用長句,其餘短句;鈕是〔確認做到哪〕;不出「錯誤訊息」、不問主行程", got.every((g) => g[0] && g[1] === STR.zh["kf.check"] && g[2] === true && g[3] === 0), got);
    const mark = (kind, reason) => { reset(); const r = startTurn(mineRec()); S.run("turnReason = " + JSON.stringify(reason)); S.kfShow({ card: kind, src: "chunk" }, r, ""); return last().el.className; };
    const time = mark("part", "wall_clock"), max = mark("max", null), part = mark("part", null);
    ok("…記號灰色(同步驟超限);一般的中途斷了不是", time === max && time !== part, [time, max, part]);
    S.run("turnReason = null");
    ok("三句兩語逐字(Wei 核准 12-30)", STR.zh["kf.timeEnd"] === "這一輪超過 35 分鐘，先停在這裡。沒做完的，說一聲就接著做。" && STR.en["kf.timeEnd"] === "This turn ran past 35 minutes, so it stopped here. If anything is unfinished, ask to continue."
      && STR.zh["kf.time"] === "這一輪超過 35 分鐘，停在半路。上面的步驟已經執行，最後一步可能只做到一半。" && STR.en["kf.time"] === "This turn ran past 35 minutes and stopped partway. The steps above ran, but the last one may be only half done."
      && STR.zh["kf.timeBare"] === "這一輪超過 35 分鐘，還沒回覆就停了。你剛才的要求可能只做完一部分。" && STR.en["kf.timeBare"] === "This turn ran past 35 minutes and stopped before it could reply. Your request may be only partly done."); }
  // ── 引擎的錯誤句不畫成回覆(engine_error 標的那一段) ──
  { const E = { t: (k) => k, ACT: {}, window: { blave: { slotFirstReply() {} } }, busyHide() {}, busy: null, turnAiBubbles: [], paintAi: (b, s) => { b._raw = s; b._cards = []; }, trackEvent: (e) => E.ev.push(e), scrollChat() {}, draftShow() {}, sugCollapse() {},
      addMsg: () => { const b = { _raw: "", _cards: [] }; E.bubbles.push(b); return b; }, addFault: (f) => { E.faults.push(f); E.turnOwn = "card"; }, classifyFault: (x) => (/^Not logged in/.test(x) ? { flow: "local" } : null), turnFailOf: (f) => (f ? "auth" : null), authFailSrc: () => null };
    const vm = require("vm"); vm.createContext(E);
    vm.runInContext([lineOf(app, /^const KF_RAW_RE = [^\n]*/m), lineOf(app, /^const DATA_CARD_CODES = [^\n]*/m), fnOf(app, "collectDraft"), fnOf(app, "draftEngineErr"), fnOf(app, "draftPromote"), fnOf(app, "turnEventIn")].join("\n"), E);
    const run = (...evs) => { Object.assign(E, { draft: "", liveBubble: null, bubbles: [], faults: [], ev: [], pendingErr: [], turnRaw: "", turnFail: null, turnFailSrc: null, turnGotReply: false, turnFaulted: false, turnErrored: false, faultShown: false, turnLimit: false, turnChanged: false, turnReason: null, turnDetail: "", turnDone: false, turnTimeUp: false, turnModel: null, turnOwn: null, sessionId: "s", cur: "claude" });
      evs.forEach((c) => E.turnEventIn(c)); return E; };
    const LOW = "Credit balance is too low", END = { type: "error", code: "not_started", message: "m", reason: "credit", detail: LOW }, tx = (s) => ({ type: "text", text: s }), mk = (s) => ({ type: "engine_error", text: s });
    let e = run(tx(LOW), mk(LOW), END);
    ok("引擎錯誤句(字樣認不出來的)被標了 → 不畫成回覆、不記第一次回覆,原文留給卡", e.bubbles.length === 0 && e.turnRaw === LOW && !e.turnGotReply && !e.ev.includes("first_reply_done") && e.turnFail === "other", [e.bubbles, e.turnRaw]);
    e = run(tx("真的回覆。"), tx(LOW), mk(LOW), END);
    ok("…前面的真回覆留著,只收走錯誤那一段", e.bubbles.length === 1 && e.bubbles[0]._raw === "真的回覆。" && e.turnRaw === LOW && e.turnGotReply, [e.bubbles, e.turnRaw]);
    e = run(tx("Not logged in"), mk("Not logged in"), END);
    ok("…現有分類先跑:登入那種照舊出專屬卡", e.faults.length === 1 && e.turnRaw === "" && e.bubbles.length === 0, e.faults);
    e = run(tx(LOW), { type: "done" });
    ok("沒被標的同一句(模型自己寫的)照舊是回覆", e.bubbles.length === 1 && e.turnRaw === "");
    e = run(tx("別的字"), mk(LOW), { type: "done" });
    ok("標的字對不上草稿:不動,照舊", e.bubbles.length === 1 && e.bubbles[0]._raw === "別的字" && e.turnRaw === "");
    e = run(tx("好了"), { type: "done", stopped: "time" }); const up = e.turnTimeUp; e = run(tx("好了"), { type: "done" });
    ok("done 帶 stopped:time 才記時間到", up === true && e.turnTimeUp === false); }
  // ── 3(續). 摺疊:遮過才上畫面、textContent、預設收合 ──
  reset(); let rec = startTurn(mineRec());
  S.kfShow({ card: "ns", src: "exit" }, rec, "exit 1\nKEY=sk-abcdef");
  let c = last();
  ok("3 卡先出、摺疊等主行程遮完才出(沒遮過的字不上畫面)", c.sub.hidden === true && c.text.textContent === STR.zh["kf.ns"] && c.el.textContent.indexOf("sk-abcdef") < 0);
  await tick(); await tick(); c = last();
  ok("3 交給主行程遮的是整段原文(判斷用遮之前的字,畫面用遮之後的)", LOG.redact.length === 1 && LOG.redact[0] === "exit 1\nKEY=sk-abcdef");
  { const det = c.sub.children[0], sm = det && det.children[0], pre = det && det.children[1];
    ok("3 摺疊 = details.eng-err:summary 用既有的「錯誤訊息」、內文是遮過的那份、預設收合", !!det && det.tagName === "DETAILS" && det.classList.contains("eng-err") && det.open === false
      && sm.textContent === STR.zh["eng.details"] && pre.tagName === "PRE" && pre.textContent.indexOf("⟦遮過⟧") === 0 && pre.textContent.indexOf("sk-abcdef") < 0, det && det.textContent);
    LOG.ev.length = 0; det.open = true; await det.fire("toggle"); det.open = false; await det.fire("toggle");
    ok("3 展開記 fault_act details;收起不記", JSON.stringify(LOG.ev) === JSON.stringify([["fault_act", { on: "details" }]]), LOG.ev);
    det.open = true; env.SYS_RELANG.get(c.el)();
    ok("3 換語言重畫:摺疊展開狀態留著(同一個節點)", last().sub.children[0] === det && det.open === true); }
  { const ks = cut(app, "function kfShow(", "\n}\n");
    ok("3 kfShow 不用 innerHTML,原文只經 pre.textContent 寫入,而且只寫遮過的那份", !/innerHTML|insertAdjacentHTML/.test(ks) && /pre\.textContent = safe;/.test(ks) && !/textContent = raw/.test(ks)
      && /Promise\.all\(\[mask\(detail\), mask\(raw\)\]\)/.test(ks) && /window\.blave\.redactText\(s\)/.test(ks)); }
  reset(); rec = startTurn(mineRec()); S.kfShow({ card: "up", src: "chunk" }, rec, ""); await tick();
  ok("3 認得碼的那一輪沒有原文:不問主行程、不出摺疊", LOG.redact.length === 0 && last().sub.hidden === true);
  { const keep = env.window.blave.redactText; env.window.blave.redactText = () => Promise.reject(new Error("x"));
    rec = startTurn(mineRec()); S.kfShow({ card: "ns", src: "exit" }, rec, "exit 1"); await tick(); await tick();
    ok("3 主行程遮不了(丟例外):不出摺疊,卡照在", last().sub.hidden === true && last().label === STR.zh["fault.resend"]);
    env.window.blave.redactText = keep; }
  { const keep = env.window.blave.redactText; env.window.blave.redactText = () => Promise.resolve("");
    rec = startTurn(mineRec()); S.kfShow({ card: "ns", src: "exit" }, rec, "exit 1"); await tick(); await tick();
    ok("3 主行程回空字串(整則只剩遮罩記號):不出摺疊", last().sub.hidden === true && last().label === STR.zh["fault.resend"]);
    env.window.blave.redactText = keep; }
  { const main = fs.readFileSync(path.join(SHELL, "main.js"), "utf8"), pre = fs.readFileSync(path.join(SHELL, "preload.js"), "utf8");
    ok("3 主行程 redact-text 走 shell/redact.js 同一支、帶已知值(.env 秘密、自帶金鑰、帳號 token),只收我們自己的頁面(handle);preload 只轉字串",
      /handle\("redact-text", \(_e, text\) => \{ const tk = loadToken\(\), R = require\("\.\/redact"\); const out = R\.redact\(String\(text == null \? "" : text\)\.slice\(0, 8192\), tk \? \[\.\.\.relayKnown\(\), tk\] : relayKnown\(\)\);\n\s*return out\.split\(R\.EXCLUDED\)\.join\(""\)\.split\(R\.MASK\)\.join\(""\)\.trim\(\) \? out : ""; \}, ""\);/.test(main)
      && /redactText: \(text\) => ipcRenderer\.invoke\("redact-text", typeof text === "string" \? text : ""\),/.test(pre));
    { const RD = require(path.join(SHELL, "redact.js")), gate = (out) => (out.split(RD.EXCLUDED).join("").split(RD.MASK).join("").trim() ? out : "");
      ok("3 整則只剩遮罩記號的兩種(認到私鑰整則排除、只有一個秘密)都回空;還有別的字的照回", gate(RD.redact("-----BEGIN RSA PRIVATE KEY-----\nabc", [])) === "" && gate(RD.redact("hunter2hunter2", ["hunter2hunter2"])) === ""
        && gate(RD.redact("exit 1 token hunter2hunter2", ["hunter2hunter2"])).indexOf("exit 1") === 0); }
    const { redact } = require(path.join(SHELL, "redact.js"));
    ok("3 那一支真的遮得掉已知值與像金鑰的字", redact("exit 1\nOPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz012345", []).indexOf("abcdefghijklmnop") < 0 && redact("token is hunter2hunter2", ["hunter2hunter2"]).indexOf("hunter2") < 0); }

  // ── 4. 重送綁在卡上 ──
  reset();
  const att1 = [{ name: "a.csv", file: {} }], view1 = { env: "cloud", strategy: "btc_4h", tab: "code" };
  const rec1 = startTurn(mineRec({ text: "幫我市價買 0.1 BTC", attachments: att1, viewing: view1, note: "report_once" }), "cloud");
  cloudState("running");
  S.kfShow({ card: "ns", src: "chunk" }, rec1, ""); const card1 = last();
  startTurn(mineRec({ text: "全部平倉", viewing: { env: "local" } })); S.run("lastUserText = '全部平倉'; lastUserAttachments = [];");
  S.kfShow({ card: "ns", src: "chunk" }, S.run("turnRec"), ""); const card2 = last();
  startTurn(mineRec({ text: "第三句" })); S.run("lastUserText = '第三句'");
  LOG.ev.length = 0; await card1.b1.fire("click");
  ok("4 兩輪之後按第一張卡:送出第一句、它的附件、它的對象(含當時看的策略與分頁)、它的 note,不是分頁當下的 lastUserText",
    LOG.sent.length === 1 && LOG.sent[0][0] === "幫我市價買 0.1 BTC" && LOG.sent[0][1].attachments === att1 && LOG.sent[0][1].viewing === view1 && LOG.sent[0][1].note === "report_once"
    && LOG.sent[0][1].typed === true && !("handoff" in LOG.sent[0][1]), LOG.sent);
  ok("4 這一輪記成從 ns 卡重送(fromKf);按鈕記 fault_act ns_resend", LOG.sent[0][1].fromKf === "ns" && JSON.stringify(LOG.ev) === JSON.stringify([["fault_act", { on: "ns_resend" }]]), LOG.ev);
  { const c1 = cardOf(card1.el), c2 = cardOf(card2.el);
    ok("4 按下後:那張卡鈕字換「已重新送出」、停用、記號退灰,焦點回輸入框;另一張卡不動", c1.label === STR.zh["fault.resendDone"] && c1.b1.disabled === true && c1.el.classList.contains("is-calm") && FOCUS.el === TA
      && c2.label === STR.zh["fault.resend"] && c2.b1.disabled === false && !c2.el.classList.contains("is-calm")); }
  LOG.sent.length = 0; await card2.b1.fire("click");
  ok("4 第二張卡送的是第二句", LOG.sent.length === 1 && LOG.sent[0][0] === "全部平倉" && LOG.sent[0][1].viewing.env === "local", LOG.sent);
  reset(); rec = startTurn(mineRec()); S.kfShow({ card: "net", src: "text" }, rec, ""); S.run("running = true"); await last().b1.fire("click");
  ok("4 別輪在跑時按:不送、原因寫在輸入框上方那一行(busySendTell)、鈕不鎖", LOG.sent.length === 0 && LOG.busyTold === 1 && last().b1.disabled === false && last().label === STR.zh["fault.resend"]);
  S.run("running = false"); env.SEND_OK = false; await last().b1.fire("click");
  ok("4 沒送成(submitMessage 回 false):鈕照舊,不換成已重新送出", LOG.sent.length === 1 && last().label === STR.zh["fault.resend"] && last().b1.disabled === false);
  ok("4 重送的回合又出卡:記 fault_again(這張卡的類別);不是從卡重送的那一輪不記", (() => { LOG.ev.length = 0; const r = startTurn(mineRec()); S.run("turnFromKf = 'ns'"); S.kfShow({ card: "up", src: "chunk" }, r, "");
    const a = JSON.stringify(LOG.ev); LOG.ev.length = 0; const r2 = startTurn(mineRec()); S.kfShow({ card: "up", src: "chunk" }, r2, "");
    return a === JSON.stringify([["fault_shown", { k: "up.chunk" }], ["fault_again", { kind: "up" }]]) && JSON.stringify(LOG.ev) === JSON.stringify([["fault_shown", { k: "up.chunk" }]]) && S.run("tabKf") === "up"; })(), LOG.ev);
  // 沒有可送的原句、帶 handoff 的那一輪:不出〔再送一次〕;〔確認做到哪〕照出
  reset(); rec = startTurn(S.recNew()); S.kfShow({ card: "ns", src: "none" }, rec, "");
  ok("4 手機送來的、重載後接上的那一輪(沒有原句):沒有〔再送一次〕", last().label === null);
  rec = startTurn(mineRec({ handoff: true })); S.kfShow({ card: "up", src: "chunk" }, rec, "");
  ok("4 帶 handoff 的那一輪:沒有〔再送一次〕(重送不帶 handoff)", last().label === null);
  rec = startTurn(S.recNew()); S.kfShow({ card: "part", src: "chunk" }, rec, ""); LOG.sent.length = 0; LOG.ev.length = 0; TA.value = ""; await last().b1.fire("click");
  ok("4 中途斷了、那一輪的操作對象記不到(手機發起、重載接上):〔確認做到哪〕照出,按了只把固定句放進輸入框、聚焦、不送出;鈕不變、沒有完成態;記 fault_act check",
    last().label === STR.zh["kf.check"] && LOG.sent.length === 0 && TA.value === STR.zh["kf.msgCheck"] && FOCUS.el === TA && last().b1.disabled === false && !last().el.classList.contains("is-calm")
    && LOG.ev.filter((e) => e[0] === "fault_act").map((e) => e[1].on).join() === "check", [LOG.sent, TA.value, last().label]);
  TA.value = "我正在打的字"; await last().b1.fire("click");
  ok("4 …輸入框已經有字:不蓋、只聚焦", TA.value === "我正在打的字" && LOG.sent.length === 0);
  TA.value = ""; env.VIEW_ENV = "cloud"; await last().b1.fire("click"); env.VIEW_ENV = "local";
  ok("4 …眼前是雲端視角:放進去的是雲端那份固定句", TA.value === STR.zh["kf.msgCheck.cloud"] && LOG.sent.length === 0); TA.value = "";
  rec = startTurn(mineRec({ text: "", attachments: [] })); S.kfShow({ card: "part", src: "chunk" }, rec, ""); LOG.sent.length = 0; await last().b1.fire("click");
  ok("4 中途斷了、這個畫面送出的(對象記得到):〔確認做到哪〕送本機那份固定句、對象是那一輪的;按下後「已送出,等回覆」", LOG.sent.length === 1 && LOG.sent[0][0] === STR.zh["kf.msgCheck"] && LOG.sent[0][1].viewing === rec.viewing
    && last().label === STR.zh["kf.checkDone"] && last().b1.disabled === true && last().el.classList.contains("is-calm"), [LOG.sent, last().label]);
  // 沒有步驟收據可指:短句
  rec = startTurn(mineRec()); S.run("turnHadTool = false"); S.kfShow({ card: "part", src: "exit" }, rec, ""); const bareZh = last().text.textContent, bareBtn = last().label;
  rec = startTurn(mineRec()); S.kfShow({ card: "part", src: "exit" }, rec, ""); const fullZh = last().text.textContent;
  rec = startTurn(mineRec()); S.run("turnHadTool = false"); S.kfShow({ card: "ns", src: "exit" }, rec, ""); const nsZh = last().text.textContent;
  rec = startTurn(mineRec()); S.run("turnSeen = false"); S.kfShow({ card: "part", src: "exit" }, rec, ""); const lateZh = last().text.textContent;
  ok("4 中途斷了、這一輪不是從頭看到的(接上之後有看到幾步也一樣):一律短句", lateZh === STR.zh["kf.partBare"] && S.run("turnHadTool") === true, lateZh);
  ok("4 中途斷了、畫面上這一輪沒有步驟收據(接上的回合、零工具寫到一半就斷):用短句,不講「上面是…步驟」;有收據用原句;鈕照舊;別張卡不受影響",
    bareZh === "這一輪中途斷了，你剛才的要求可能只做完一部分。" && bareZh === STR.zh["kf.partBare"] && STR.en["kf.partBare"] === "This turn broke off midway, so your request may be only partly done."
    && fullZh === STR.zh["kf.part"] && bareBtn === STR.zh["kf.check"] && nsZh === STR.zh["kf.ns"], [bareZh, fullZh]);
  // 〔縮小範圍再問〕
  reset(); rec = startTurn(mineRec({ text: "把十支策略全部重跑" })); S.kfShow({ card: "max", src: "chunk" }, rec, ""); c = last();
  ok("4 步驟超限:灰記號(is-gray,不是 is-calm:照樣拉到底、通知摘錄照用這一句)、〔縮小範圍再問〕、同一輪不給〔再送一次〕", c.el.classList.contains("is-gray") && !c.el.classList.contains("is-calm") && c.label === STR.zh["kf.narrow"] && rec.kf === "max" && S.run("turnFaultEl") === c.el);
  await c.b1.fire("click");
  ok("4 按〔縮小範圍再問〕:原句放回輸入框、聚焦、不送出;沒有完成態", TA.value === "把十支策略全部重跑" && FOCUS.el === TA && LOG.sent.length === 0 && last().label === STR.zh["kf.narrow"] && last().b1.disabled === false);
  TA.value = "我正在打的草稿"; await c.b1.fire("click");
  ok("4 輸入框已經有字:不覆蓋、只聚焦", TA.value === "我正在打的草稿" && LOG.sent.length === 0);
  rec = startTurn(S.recNew()); S.kfShow({ card: "max", src: "chunk" }, rec, "");
  ok("4 步驟超限、沒有原句:不出鈕", last().label === null);

  // ── 5. 那一輪出了「中途斷了」:同一輪所有卡都不給〔再送一次〕 ──
  const turnWith = (kf, changed) => {   // 回合中先畫既有卡(餘額、登入、自帶金鑰限流),回合結束才判出 kf
    reset(); const r = startTurn(mineRec());
    S.addFault({ flow: "credit" }); const credit = env.creditCards[0];
    S.addFault({ flow: "local", kind: "claude" }); const login = env.LOCAL_FAULTS[env.LOCAL_FAULTS.length - 1];
    S.addFault(S.akFault("API Error: 429 slow down", false), () => S.akFault("API Error: 429 slow down", false)); const rate = last();
    S.run("acct = { can_run: false, reason: 'NO_CARD' }"); S.acctPaint(); const cardBefore = cardOf(credit.el).text.textContent;
    S.run("acct = { can_run: false, reason: 'NO_CREDIT' }"); S.acctPaint(); const creditBefore = cardOf(credit.el).text.textContent, loginBefore = cardOf(login.card.el).text.textContent;
    S.addFault({ flow: "blave" }); const blave = last(), blaveBefore = blave.text.textContent;
    if (kf) S.kfShow({ card: kf, src: "chunk" }, r, "");
    const creditAfter = cardOf(credit.el).text.textContent, loginAfter = cardOf(login.card.el).text.textContent, blaveAfter = cardOf(blave.el).text.textContent;   // kfShow 當場照記錄重畫
    S.run("acct = { can_run: false, reason: 'NO_CARD' }"); S.acctPaint(); const cardAfter = cardOf(credit.el).text.textContent;
    S.run("acct = { can_run: false, reason: 'NO_CREDIT' }"); S.acctPaint(); const noCredit = cardOf(credit.el).second;
    S.run("acct = { can_run: true }"); S.acctPaint(); const paid = cardOf(credit.el).label;
    login.done(); const logged = cardOf(login.card.el).label;
    if (changed) r.changed = true;
    const data = S.faultCard(); data.rec = r; S.run("dataCard = null"); env.__dc = data; S.run("dataCard = env.__dc"); S.dataCardSync({});
    return { r, noCredit, paid, logged, dataHeld: S.run("dataCard") === data, data: cardOf(data.el).label, dataText: cardOf(data.el).text.textContent, rate: cardOf(rate.el).label, own: S.run("turnOwn"), words: { cardBefore, creditBefore, loginBefore, blaveBefore, cardAfter, creditAfter, loginAfter, blaveAfter } };
  };
  { const a = turnWith(null), RS = STR.zh["fault.resend"];
    ok("5 沒出中途斷了的回合:餘額卡(還沒儲值的第二顆、儲值後)、登入成功後、資料補上後、自帶金鑰限流卡,都有〔再送一次〕", a.noCredit === RS && a.paid === RS && a.logged === RS && a.data === RS && a.rate === RS && a.r.kf === null, a);
    ok("5 既有專屬卡畫過就記下(faultPick 第 3 步的 own)", a.own === "card");
    for (const kf of ["part", "max"]) { const b = turnWith(kf);
      ok("5 出了 " + kf + " 的回合:餘額卡儲值前後、登入成功後、資料補上後、回合中先畫的限流卡,都沒有〔再送一次〕", b.noCredit === null && b.paid === null && b.logged === null && b.data === null && b.rate === null && b.r.kf === kf, b); }
    const Z = STR.zh, nm = { name: "Claude Code" }, f = (k) => Z[k].split("{name}").join(nm.name);
    ok("5 沒出中途斷了:四張既有卡照舊寫「這一輪沒有跑」", a.words.creditBefore === Z["fault.noCredit"] && a.words.creditAfter === Z["fault.noCredit"] && a.words.cardAfter === Z["fault.needCard"] && a.words.loginAfter === f("fault.localAuth") && a.words.blaveAfter === Z["fault.authInvalid"], a.words);
    for (const kf of ["part", "max"]) { const w = turnWith(kf).words;
      ok("5 出了 " + kf + ":上面那張既有卡回合結束時重畫,「這一輪沒有跑」換成「這一輪沒有跑完」(餘額、綁卡、本機 AI 登入、Blave 登入四張);回合中先畫的是原句",
        w.creditBefore === Z["fault.noCredit"] && w.cardBefore === Z["fault.needCard"] && w.loginBefore === f("fault.localAuth") && w.blaveBefore === Z["fault.authInvalid"]
        && w.creditAfter === "Blave 餘額用完了，這一輪沒有跑完。" && w.cardAfter === "用 Blave AI 要先綁卡或儲值，這一輪沒有跑完。" && w.loginAfter === "Claude Code 目前沒有登入，這一輪沒有跑完。" && w.blaveAfter === "這台電腦的 Blave 登入已失效，這一輪沒有跑完。", w); }
    { reset(); const r = startTurn(mineRec()); S.addFault({ flow: "credit" }); const cc = env.creditCards[0]; env.window.blave.accountStatus = () => Promise.resolve(null);
      S.run("acct = null"); await S.acctCheckReal(); const fb0 = cardOf(cc.el).text.textContent, fb0b = cardOf(cc.el).second;
      S.kfShow({ card: "part", src: "chunk" }, r, ""); const fb1 = cardOf(cc.el).text.textContent; await S.acctCheckReal(); const fb2 = cardOf(cc.el).text.textContent, fb2b = cardOf(cc.el).second;
      ok("5 帳號狀態查不到時退回的那句(acctCheck)也跟著換:沒出卡是「沒有跑」＋再送一次,出了中途斷了是「沒有跑完」、沒有再送一次(當場重畫與之後重查都是)",
        fb0 === Z["fault.noCredit"] && fb0b === Z["fault.resend"] && fb1 === Z["fault.noCreditPart"] && fb2 === Z["fault.noCreditPart"] && fb2b === null, [fb0, fb0b, fb1, fb2, fb2b]); }
    ok("5 四句新字 en:現行句只把 didn’t run 換成 didn’t finish", ["noCredit", "needCard", "authInvalid", "localAuth"].every((k) => STR.en["fault." + k + "Part"] === STR.en["fault." + k].replace("didn’t run", "didn’t finish") && STR.en["fault." + k + "Part"] !== STR.en["fault." + k]
      && Z["fault." + k + "Part"] === Z["fault." + k].replace("這一輪沒有跑。", "這一輪沒有跑完。")) && /沒有跑完/.test(Z["fault.freeUpNoNum"]));
    { const c1 = turnWith(null, true), RS2 = STR.zh["fault.resend"];
      ok("5 那一輪做過會改東西的步驟(沒出卡、正常結束):資料補上後資料卡照樣換字,但沒有〔再送一次〕;只套資料卡,餘額、登入、自帶金鑰那幾張照舊有",
        c1.data === null && c1.dataText === "資料可以用了" && c1.paid === RS2 && c1.logged === RS2 && c1.rate === RS2 && c1.r.kf === null, c1);
      ok("5 …這張沒有鈕的資料卡資料補上後就放手(不再算「這條分頁有資料卡」);有〔再送一次〕的照舊留著等他按", c1.dataHeld === false && a.dataHeld === true, [c1.dataHeld, a.dataHeld]);
      // 之後同一條分頁另一輪只讀的回合正常結束、用戶去付款:沒有餘額卡也沒有資料卡 → 不產生接續記號,付完不會自動再送那句沒被擋過的話
      { env.creditCards.length = 0; startTurn(mineRec({ text: "之後另一句只讀的" })); S.run("lastUserText = '之後另一句只讀的'; turnSeqMine = 12; turnChanged = false");
        ok("5 …之後別輪去付款:拿不到自動接續的記號", S.run("dataCard") === null && S.p3ResumeToken() === null); }
      { reset(); const r0 = startTurn(S.recNew()); const d0 = S.faultCard(); d0.rec = r0; env.__dc = d0; S.run("dataCard = env.__dc"); S.dataCardSync({});
        ok("5 沒有原句的那一輪的資料卡(本來就沒有鈕):資料補上後同樣放手", cardOf(d0.el).label === null && S.run("dataCard") === null);
        const d1 = S.faultCard(); d1.rec = startTurn(mineRec()); env.__dc = d1; S.run("dataCard = env.__dc"); const keep = env.hasData; env.hasData = () => false; S.dataCardSync({}); env.hasData = keep;
        ok("5 資料還沒補上的資料卡不放手(還要跟著帳號狀態換字)", S.run("dataCard") === d1); S.run("dataCard = null"); }
      reset(); const rc = startTurn(mineRec()); rc.changed = true; S.addFault(S.akFault("API Error: 429 x", true), () => S.akFault("API Error: 429 x", true));
      ok("5 每輪上限卡不看這個條件:做過會改東西的步驟也照樣有〔再送一次〕", last().label === RS2); }
    const n = turnWith("ns");
    ok("5 出的是沒跑起來(ns)那張:既有卡的〔再送一次〕照舊", n.paid === RS && n.logged === RS && n.r.kf === null); }
  { reset(); const r = startTurn(mineRec()); S.addFault(S.akFault("API Error: 429 x", true), () => S.akFault("API Error: 429 x", true)); const cap = last();
    const pick = S.faultPick(mkIn({ own: S.run("turnOwn"), changed: true, code: "partial" }));
    ok("5 自帶金鑰的每輪上限卡:記成 cap、工具跑過又收到 partial 也不出中途斷了,〔再送一次〕永遠在", S.run("turnOwn") === "cap" && pick === null && r.kf === null && cap.label === STR.zh["fault.resend"]);
    LOG.sent.length = 0; await cap.b1.fire("click");
    ok("5 每輪上限卡的鈕送的是那一輪的記錄", LOG.sent.length === 1 && LOG.sent[0][0] === r.text); }
  { reset(); startTurn(S.recNew()); S.addFault(S.akFault("API Error: 429 x", true));
    ok("5 手機那一輪撞每輪上限:沒有可送的原句,不出鈕", last().label === null); }
  // 付完款的自動接續(planv3.js p3ResumeToken)
  { reset(); const r = startTurn(mineRec()); env.creditCards.push({}); S.run("lastUserText = env.__rec.text; turnSeqMine = 7");
    const tok = S.p3ResumeToken(); r.kf = "part"; const none = S.p3ResumeToken(); r.kf = "max"; const none2 = S.p3ResumeToken();
    ok("5 付款框打開時:沒出中途斷了／步驟超限的回合照舊產生接續記號;出了就不產生(付完款不自動再送)", !!tok && tok.why === "credit" && tok.text === r.text && tok.seq === 7 && none === null && none2 === null, [tok, none, none2]);
    r.kf = null; S.run("turnChanged = true"); const none3 = S.p3ResumeToken(); env.creditCards.length = 0; env.__dc = { _relogin: false }; S.run("dataCard = env.__dc"); const none4 = S.p3ResumeToken();
    S.run("turnChanged = false"); const tokData = S.p3ResumeToken(); S.run("dataCard = null");
    ok("5 那一輪做過會改東西的步驟(turnChanged)就不產生記號,不論有沒有出卡:撞餘額後按了停止的回合、步驟做完正常結束只是資料要付費的回合;只讀步驟的資料卡回合照舊",
      none3 === null && none4 === null && !!tokData && tokData.why === "data", [none3, none4, tokData]);
    ok("5 沒有記號時 p3Resume 直接返回、不送任何事件", /const k = P3\.resume; P3\.resume = null;[^\n]*\n  if \(!k\) return;/.test(p3));
    // 時間窗:回合還沒收尾就開了付款框(記號產生時 kf 還是空的),回合結束才出「中途斷了」→ 付完款送出前再看一次,不送
    const run = async (kfAtEnd) => { const r2 = startTurn(mineRec()); env.creditCards.length = 0; env.creditCards.push({}); S.run("lastUserText = env.__rec.text; turnSeqMine = 9; acct = { can_run: true }");
      env.P3.resume = S.p3ResumeToken(); const had = !!env.P3.resume; r2.kf = kfAtEnd; resent.n = 0; LOG.ev.length = 0; await S.p3Resume(); return { had, sent: resent.n, ev: LOG.ev.map((e) => e[0] + ":" + show(e[1])) }; };
    const a1 = await run(null), a2 = await run("part"), a3 = await run("max");
    { const r3 = startTurn(mineRec()); env.creditCards.length = 0; env.creditCards.push({}); S.run("lastUserText = env.__rec.text; turnSeqMine = 9; acct = { can_run: true }"); env.P3.resume = S.p3ResumeToken(); const had = !!env.P3.resume;
      S.run("turnChanged = true"); resent.n = 0; LOG.ev.length = 0; await S.p3Resume();
      ok("5 記號產生之後那一輪才做了會改東西的步驟:送出前再看一次,不送、不記事件", had && resent.n === 0 && LOG.ev.length === 0 && r3.kf === null, [had, resent.n, LOG.ev]); S.run("turnChanged = false"); }
    ok("5 開付款框時回合還沒收尾、之後才出中途斷了／步驟超限:記號有,但付完款不自動再送、也不送事件;沒出的照舊送一次並記 sent",
      a1.had && a1.sent === 1 && a1.ev.join() === 'auto_resume:{"r":"sent"}' && a2.had && a2.sent === 0 && a2.ev.length === 0 && a3.had && a3.sent === 0 && a3.ev.length === 0, [a1, a2, a3]); }

  // ── 6. 句子選本機或雲端;雲端主機不能接指令 ──
  const sentence = (kind, envv) => { reset(); const r = startTurn(mineRec(envv === "cloud" ? { viewing: { env: "cloud" } } : {}), envv); S.kfShow({ card: kind, src: "chunk" }, r, ""); return last().text.textContent; };
  ok("6 這個畫面對著這台電腦送出:本機那份(「電腦上什麼都沒動」)", sentence("up", "local") === STR.zh["kf.up"] && sentence("ns", "local") === STR.zh["kf.ns"] && /電腦上什麼都沒動。$/.test(STR.zh["kf.up"]) && /電腦上什麼都沒動。$/.test(STR.zh["kf.ns"]));
  ok("6 這個畫面對著雲端主機送出:雲端那份(「主機上什麼都沒動」)", sentence("up", "cloud") === STR.zh["kf.up.cloud"] && sentence("ns", "cloud") === STR.zh["kf.ns.cloud"] && /主機上什麼都沒動。$/.test(STR.zh["kf.up.cloud"]));
  ok("6 中途斷了、步驟超限、連不上:兩份同一句", ["part", "max", "net"].every((k) => sentence(k, "local") === sentence(k, "cloud") && sentence(k, "local") === STR.zh["kf." + k]));
  // 操作對象那個每輪狀態:初值本機、turnFresh 歸回本機、送出時在 turnFresh 之後才寫;手機來的那一輪(started → turnFresh(null))與重載後接上的(新分頁狀態的初值)都是本機
  { const tf = fnOf(app, "turnFresh"), sm = fnOf(app, "submitMessage");
    ok("6 turnFresh 把操作對象歸回本機、記錄換成「不是這個畫面送出的」", /turnEnv = "local";/.test(tf) && /turnRec = recNew\(\);/.test(tf) && /turnDone = false; turnRaw = ""; turnReason = null; turnDetail = ""; turnTimeUp = false; turnAsk = false; turnOwn = null;/.test(tf) && /turnFromKf = null;/.test(tf) && /turnSeen = true;/.test(tf) && (app.match(/turnSeen = true/g) || []).length === 1 && /if \(CS\.main && CS\.main\.get\(sessionId\)\) turnSeen = false;/.test(sm) && !/tabKf/.test(tf));
    ok("6 送出時:viewing 先存區域變數,turnFresh 跑完才寫進狀態(雲端 → cloud,其餘 local),同一處建這一輪的記錄",
      /turnFresh\(bubble\);\n\s*turnRec = \{ \.\.\.recNew\(\), mine: true, text: msg, attachments, note: lastUserNote, find: lastUserFind, typed: lastUserTyped, viewing, handoff: !!\(opts && opts\.handoff\), firstChange: \(opts && opts\.firstChange\) \|\| null \};\n\s*turnEnv = viewing && viewing\.env === "cloud" \? "cloud" : "local";\n\s*turnFromKf = \(opts && opts\.fromKf\) \|\| null;/.test(sm)
      && sm.indexOf("const viewing = ") < sm.indexOf("turnFresh(bubble)") && (sm.match(/turnEnv = /g) || []).length === 1);
    const keys = {}; for (const m of ct.matchAll(/^  \["([A-Za-z.]+)", \(\) => [^\n]*, \(\) => ([^\n]*)\],$/gm)) keys[m[1]] = m[2];
    ok("6 新的每輪狀態都在 TAB_KEYS(每條分頁一份);新分頁的操作對象初值是本機、記錄是空的",
      ["turnDone", "turnRaw", "turnAsk", "turnOwn", "turnEnv", "turnRec", "turnFromKf", "tabKf", "turnSeen"].every((k) => k in keys) && keys.turnSeen === "false" && keys.turnEnv === '"local"' && keys.turnRec === "recNew()" && keys.tabKf === "null", keys);
    // 上一輪雲端、下一輪手機:照原文跑 tabsOnEvent 的 started
    const E2 = { T: { sid: "s1" }, CS: { main: new Map() }, MP: { model: null }, tabsOf: () => E2.T, tabsQueued() {}, tabsPaint() {}, withTab: (_T, fn) => fn(), busyStart() {}, ansSettle() {} };
    const vars = "var running = false, turnSeq = 0, turnSeqMine = 0, liveBubble = null, faultShown = false, turnLimit = false, turnChanged = false, pendingErr = [], turnAiBubbles = [], turnFaultEl = null, turnModel = null, turnGotReply = false,"
      + " turnErrored = false, turnFaulted = false, turnCap = false, turnCards = [], turnDataCode = null, turnBubble = null, turnHadTool = false, lastUserTyped = true, lastUserText = 'x', lastUserAttachments = [], turnViewCloud = false,"
      + " turnDone = true, turnRaw = 'API Error: 500', turnAsk = true, turnOwn = 'card', turnEnv = 'cloud', turnFromKf = 'ns', tabKf = 'up', turnSeen = false, turnRec = { mine: true, text: '上一輪對著雲端那句', attachments: [], viewing: { env: 'cloud' }, kf: null, cards: [] };";
    const S2 = new Function("env", "with (env) { " + vars + "\n" + lineOf(app, /^const recNew = [^\n]*/m) + "\n" + lineOf(app, /^const recCan = [^\n]*/m) + "\n" + tf + "\n" + fnOf(ct, "tabsOnEvent")
      + "\nreturn { ev: tabsOnEvent, st: () => ({ turnEnv, mine: turnRec.mine, can: recCan(turnRec), turnDone, turnRaw, turnAsk, turnOwn, turnFromKf, tabKf, turnSeen }) }; }")(E2);
    S2.ev({ sid: "s1", type: "started" });
    ok("6 上一輪對著雲端、下一輪手機送來:操作對象回到本機、沒有可重送的原句、每輪狀態歸零;這條分頁出過哪張卡(tabKf)留著",
      JSON.stringify(S2.st()) === JSON.stringify({ turnEnv: "local", mine: false, can: false, turnDone: false, turnRaw: "", turnAsk: false, turnOwn: null, turnFromKf: null, tabKf: "up", turnSeen: true }), S2.st()); }
  // 固定句
  { reset(); const r = startTurn(mineRec({ viewing: { env: "cloud", strategy: "s" } }), "cloud"); cloudState("stopped"); S.kfShow({ card: "part", src: "chunk" }, r, ""); await last().b1.fire("click");
    ok("6 雲端那一輪按〔確認做到哪〕:送雲端那份固定句(同 web)、對象是那一輪的雲端視角;主機已停機不算被擋", LOG.sent.length === 1 && LOG.sent[0][0] === STR.zh["kf.msgCheck.cloud"] && LOG.sent[0][1].viewing === r.viewing
      && JSON.stringify(LOG.ev.filter((e) => e[0] === "fault_act")) === JSON.stringify([["fault_act", { on: "check" }]]), [LOG.sent, LOG.ev]); }
  // 雲端主機不能接指令
  for (const state of ["none", "starting"]) {
    reset(); const r = startTurn(mineRec({ viewing: { env: "cloud" } }), "cloud"); cloudState(state); S.kfShow({ card: "up", src: "chunk" }, r, ""); const before = last().label;
    await last().b1.fire("click");
    ok("6 卡上對象是雲端、雲端主機 " + state + ":按〔再送一次〕不送、輸入框上方出那一句、鈕沒變也沒鎖", LOG.sent.length === 0 && TAWAIT.textContent === STR.zh["kf.cloudGated"] && TAWAIT.dataset.i18n === "kf.cloudGated"
      && last().label === before && before === STR.zh["fault.resend"] && last().b1.disabled === false && !last().el.classList.contains("is-calm"), [LOG.sent, TAWAIT.textContent]);
    reset(); const r2 = startTurn(mineRec({ viewing: { env: "cloud" } }), "cloud"); cloudState(state); S.kfShow({ card: "part", src: "chunk" }, r2, ""); await last().b1.fire("click");
    ok("6 …〔確認做到哪〕也一樣被擋(" + state + ")", LOG.sent.length === 0 && TAWAIT.textContent === STR.zh["kf.cloudGated"] && last().label === STR.zh["kf.check"]);
  }
  reset(); env.TR_BAGS.cloud.st = null; { const r = startTurn(mineRec({ viewing: { env: "cloud" } }), "cloud"); S.kfShow({ card: "up", src: "chunk" }, r, ""); await last().b1.fire("click");
    ok("6 還沒問到雲端主機的狀態(loading)也算不能接", LOG.sent.length === 0 && TAWAIT.textContent === STR.zh["kf.cloudGated"]); }
  for (const state of ["running", "stopped"]) {
    reset(); const r = startTurn(mineRec({ viewing: { env: "cloud" } }), "cloud"); cloudState(state); S.kfShow({ card: "up", src: "chunk" }, r, ""); await last().b1.fire("click");
    ok("6 雲端主機 " + state + ":照送,對象仍是雲端", LOG.sent.length === 1 && LOG.sent[0][1].viewing.env === "cloud" && TAWAIT.textContent === "");
  }
  reset(); cloudState("none"); { const r = startTurn(mineRec({ viewing: { env: "local" } })); S.kfShow({ card: "up", src: "chunk" }, r, ""); await last().b1.fire("click");
    ok("6 卡上對象是這台電腦:不過雲端那道擋(雲端主機不在也照送)", LOG.sent.length === 1 && LOG.sent[0][1].viewing.env === "local" && TAWAIT.textContent === ""); }
  { reset(); const r = startTurn(mineRec({ viewing: { env: "cloud" } }), "cloud"); cloudState("none"); S.addFault({ flow: "local", kind: "claude" }); env.LOCAL_FAULTS[env.LOCAL_FAULTS.length - 1].done(); await last().b1.fire("click");
    ok("6 既有卡(登入成功後)的〔再送一次〕走同一道擋:照卡上的對象判", LOG.sent.length === 0 && TAWAIT.textContent === STR.zh["kf.cloudGated"] && last().label === STR.zh["fault.resend"]); }
  { const tw = fnOf(app, "taWaitShow"), sm = fnOf(app, "submitMessage");
    ok("6 那一行:雲端主機還不能接、還在同一條分頁時不被回合結束的重畫收掉;這條送出下一句就收", /!\(p\.dataset\.i18n === "kf\.cloudGated" && p\._tab === CS\.cur && envCloudGated\(\)\)/.test(tw) && /\|\| running\) return false;\n[^\n]*sugCollapse\(\);[^\n]*\n\s*cloudGateClear\(\);/.test(sm)); }

  // ── 接線 ──
  { const ev = cut(app, "function turnEventIn(c) {", "// turnFaulted:"), post = fnOf(app, "turnEndPost"), prom = cut(app, "function draftPromote(", "function turnEventIn(");
    ok("7 error chunk 不再當場印灰字:碼與 message 先記著(pendingErr),回合結束才決定出哪張卡", /pendingErr\.push\(\{ code: typeof c\.code === "string" \? c\.code : null, msg: typeof c\.message === "string" \? c\.message : "" \}\);/.test(ev) && !/sysLine\(/.test(ev) && !/turn\.error/.test(app));
    ok("7 收到 done、收到表單／答案鈕／搬策略卡各記一筆", /if \(c\.type === "done"\) turnDone = true;/.test(ev) && /if \(c\.type === "form" \|\| c\.type === "answers" \|\| c\.type === "handoff"\) turnAsk = true;/.test(ev));
    ok("7 引擎原文(未分類的 API Error):記下、不畫泡泡、不算回覆(不送 first_reply_done)、turn_failed 照記 other;排在既有專屬卡之後、畫泡泡之前",
      /if \(engineErr \|\| KF_RAW_RE\.test\(text\)\) \{ turnRaw = text; if \(!fail\) turnFail = "other"; liveBubble = null; return; \}/.test(prom) && prom.indexOf("if (f) { faultShown = true;") < prom.indexOf("KF_RAW_RE.test(text)")
      && prom.indexOf("KF_RAW_RE.test(text)") < prom.indexOf("turnGotReply = true;") && prom.indexOf("KF_RAW_RE.test(text)") < prom.indexOf('trackEvent("first_reply_done"'));
    ok("7 引擎原文那一輪不把模型標成可用", /if \(r\.code === 0 && turnGotReply && !faultShown && !turnRaw && turnModel\) mpMarkWorks\(turnModel\);/.test(app));
    ok("7 turnEndPost:回合結束才畫的卡(登入、每輪上限、找不到引擎／金鑰那一行)先畫,再判、再出回合失敗卡;卡不設 turnFaulted,而且排在 turn_fail_why 算完之後",
      post.indexOf("if (loggedOut) addFault(localAuthFault(cur));") < post.indexOf("const pick = faultPick(") && post.indexOf('trackEvent("turn_fail_why"') < post.indexOf("const pick = faultPick(")
      && /if \(pick\) kfShow\(pick, turnRec, kfRawText\(pendingErr, turnRaw, r\.code, r\.errTail\), turnRaw\.trim\(\) === turnDetail\.trim\(\) \? "" : turnDetail\);/.test(post) && !/turnFaulted = true/.test(cut(app, "function kfShow(", "\n}\n")));
    // turnEndPost 實跑:沒有點名的全域一律給空函式(with + Proxy),每輪狀態放在 base 上;faultPick／kfRawText／KF_CODE 用原文,kfShow 換成記錄器
    { const mkPost = (st) => { const calls = { kf: [], ev: [], order: [] };
        const base = { cur: "blave", liveBubble: null, turnCap: false, turnFail: null, turnFailSrc: null, turnFaulted: false, turnErrored: false, turnGotReply: false, turnOwn: null, turnChanged: false, turnHadTool: false, turnSeen: true,
          turnDone: false, turnRaw: "", turnReason: null, turnDetail: "", turnTimeUp: false, turnAsk: false, pendingErr: [], tabKf: null, turnRec: { id: "rec" }, running: true, turnStopping: false, lastUserTyped: false, planDonePending: null, sessionId: "s", rpcOwed: false,
          UPD: { turnCloud: false }, RPC: { name: null }, window: {}, KF_CODE: P.KF_CODE, faultPick: P.faultPick, kfRawText: P.kfRawText,
          kfShow: (pick, rec, raw, detail) => { calls.kf.push({ k: pick.card + "." + pick.src, rec, raw, detail, seen: base.turnSeen, changed: rec.changed }); calls.order.push("kf"); }, addFault: (f) => { calls.order.push("addFault"); base.turnOwn = f.cap ? "cap" : "card"; },
          trackEvent: (e, p2) => { calls.ev.push(e + ":" + Object.values(p2 || {}).join()); calls.order.push("ev:" + e); }, turnReasonOf: (_t, f) => f || "other", turnFailWhy: () => "no_reply", localAuthFault: (k) => ({ flow: "local", kind: k }),
          sysLine: (f) => { calls.order.push("sysLine"); calls.sys = typeof f === "function" ? f() : f; }, t: (k) => k, hoCardTurnEnd: () => { calls.order.push("cards"); }, chatSwitchFlush: () => { calls.order.push("flush"); }, whyState: () => false, ...st };
        const noop = () => {}, prox = new Proxy(base, { has: () => true, get: (t2, k) => (k === Symbol.unscopables ? undefined : k in t2 ? t2[k] : k in globalThis ? globalThis[k] : noop), set: (t2, k, v) => { t2[k] = v; return true; } });
        const fn = new Function("env", "with (env) { " + post + "\nreturn turnEndPost; }")(prox);
        return { end: (r, pre, d) => fn(r, { stopped: false, rt: null, exitLine: null, ...pre }, d || null), calls, base }; };
      let T = mkPost({ turnHadTool: true, turnGotReply: true, turnRaw: "API Error: 500 x" }); T.end({ code: 0, errTail: "" });
      ok("7 實跑 turnEndPost:先有泡泡、後有引擎原文、工具跑過、結束碼 0 → 出中途斷了(part.text),原文交給卡,綁這一輪的記錄", T.calls.kf.length === 1 && T.calls.kf[0].k === "part.text" && T.calls.kf[0].raw === "API Error: 500 x" && T.calls.kf[0].rec === T.base.turnRec && T.base.pendingErr.length === 0, T.calls.kf.map((x) => x.k));
      T = mkPost({ turnHadTool: true, turnChanged: true, pendingErr: [{ code: "partial", msg: "" }], turnErrored: true }); T.end({ code: 0, errTail: "" });
      ok("7 實跑:出卡的那一刻「從頭看到」還沒清掉(卡要靠它挑長句或短句),出完才清;這一輪做過會改東西的步驟已經記在記錄上(資料卡看它)", T.calls.kf[0].seen === true && T.base.turnSeen === false && T.calls.kf[0].changed === true && T.base.turnRec.changed === true, T.calls.kf);
      T = mkPost({ turnGotReply: true, turnDone: true, turnHadTool: true }); T.end({ code: 0, errTail: "" });
      ok("7 實跑:只跑只讀步驟的回合,記錄上不算做過會改東西的步驟", T.base.turnRec.changed === false);
      T = mkPost({ pendingErr: [{ code: "zzz", msg: "m1" }, { code: "partial", msg: "p" }], turnErrored: true }); T.end({ code: 0, errTail: "" });
      ok("7 實跑:多則 error chunk 時認得的碼優先(partial → 中途斷了);不認得那則的 message 進原文", T.calls.kf[0].k === "part.chunk" && T.calls.kf[0].raw === "m1", T.calls.kf);
      T = mkPost({ turnRaw: "API Error: 400 x", turnDetail: "API Error: 400 x", turnErrored: true, pendingErr: [{ code: "not_started", msg: "m" }] }); T.end({ code: 0, errTail: "" });
      const dup = T.calls.kf[0].detail; T = mkPost({ cur: "codex", turnReason: "network", turnDetail: "Connection failed: x", turnErrored: true, pendingErr: [{ code: "not_started", msg: "m" }] }); T.end({ code: 0, errTail: "" });
      ok("7 實跑:原因與引擎原文接到卡上;跟已經收走的原文是同一句就不放兩次", dup === "" && T.calls.kf[0].detail === "Connection failed: x" && T.calls.kf[0].k === "net.text", T.calls.kf);
      // Claude 的上限卡(從回覆文字畫的)也記 limit:分類、原因、細項都用原文那三支
      { const real = new Function([lineOf(app, /^const TURN_NET_RE = [^\n]*/m), lineOf(app, /^const TURN_REASONS = [^\n]*/m), fnOf(app, "turnFailOf"), lineOf(app, /^function turnReasonOf\([^\n]*/m), fnOf(app, "turnFailWhy")].join("\n") + "\nreturn { turnFailOf, turnReasonOf, turnFailWhy };")();
        const fail = real.turnFailOf({ limit: true }, "You've hit your session limit · resets 1:50pm (Asia/Taipei)"), seen = [];
        for (const reason of [null, "limit"]) { T = mkPost({ cur: "claude", turnFaulted: true, turnLimit: true, turnErrored: true, turnOwn: "card", turnFail: fail, turnReason: reason, turnReasonOf: real.turnReasonOf, turnFailWhy: real.turnFailWhy }); T.end({ code: 0, errTail: "" }); seen.push(T.calls.ev.join() + "/" + T.calls.kf.length); }
        ok("7 實跑:Claude 到上限 → turn_failed:other 加 turn_fail_why:limit(runtime 有沒有帶原因都一樣),不多一張卡", seen.every((x) => x === "turn_failed:other,turn_fail_why:limit/0"), seen); }
      // 滿 35 分鐘、講過話:照正常收尾,一行灰字接在最後;埋點另送,不記成失敗
      T = mkPost({ turnTimeUp: true, turnGotReply: true, turnDone: true, turnHadTool: true }); { const r = T.end({ code: 0, errTail: "" });
        ok("7 實跑:時間到而有回覆 → 沒有失敗卡、不記 turn_failed,只另送 turn_fail_why:wall_clock;灰字排在回合結束畫的卡後面", r.faulted === false && T.calls.kf.length === 0 && T.calls.ev.join() === "turn_fail_why:wall_clock" && T.calls.sys === "kf.timeEnd"
          && T.calls.order.indexOf("sysLine") > T.calls.order.indexOf("cards") && T.calls.order.indexOf("sysLine") < T.calls.order.indexOf("flush") && T.base.turnTimeUp === false, [T.calls.ev, T.calls.order]); }
      T = mkPost({ turnTimeUp: true, turnGotReply: true, turnDone: true }); T.end({ code: 0, errTail: "" }, { stopped: true });
      ok("7 實跑:按了停止就不講時間到、也不送", T.calls.ev.length === 0 && T.calls.sys === undefined && T.base.turnTimeUp === false, T.calls);
      T = mkPost({ turnReason: "wall_clock", turnErrored: true, turnHadTool: true, pendingErr: [{ code: "partial", msg: "p" }] }); T.end({ code: 0, errTail: "" });
      ok("7 實跑:時間到、一個字都沒回 → 中途斷了那張卡,沒有灰字那一行", T.calls.kf[0].k === "part.chunk" && T.calls.sys === undefined);
      T = mkPost({}); T.end({ code: 3, errTail: "Error: getaddrinfo ENOTFOUND x" });
      ok("7 實跑:零工具、非 0、stderr 尾行是網路錯 → 連不上(net.exit),原文是 exit 3 加 stderr;turn_failed／turn_fail_why 先記、卡後出", T.calls.kf[0].k === "net.exit" && /^exit 3\n/.test(T.calls.kf[0].raw)
        && T.calls.order.indexOf("ev:turn_fail_why") >= 0 && T.calls.order.indexOf("ev:turn_fail_why") < T.calls.order.indexOf("kf") && T.base.turnFaulted === false, T.calls.order);
      T = mkPost({ turnSeen: false }); T.end({ code: 1, errTail: "boom" });
      ok("7 實跑:不是從頭看到的回合(turnSeen 假)、沒帶碼的非 0 結束 → 中途斷了,不是「沒有跑起來」", T.calls.kf[0].k === "part.exit", T.calls.kf.map((x) => x.k));
      T = mkPost({ turnSeen: false, turnRaw: "API Error: Connection error" }); T.end({ code: 0, errTail: "" });
      ok("7 實跑:接上的回合只吐引擎原文(連線錯)→ 也是中途斷了,不講「這一輪沒有跑」", T.calls.kf[0].k === "part.text", T.calls.kf.map((x) => x.k));
      T = mkPost({ turnSeen: false, turnDone: true }); T.end({ code: 0, errTail: "" });
      ok("7 實跑:接上時只看到 done(回覆泡泡沒看到)、結束碼 0、沒有錯誤訊號 → 正常結束,不出卡", T.calls.kf.length === 0, T.calls.kf.map((x) => x.k));
      T = mkPost({}); T.end({ code: 1, errTail: "boom" }); const seenAfter = T.base.turnSeen; T.end({ code: 1, errTail: "boom" });
      ok("7 實跑:回合結束就清掉「從頭看到」:同一條分頁下一次結束若沒有經過 turnFresh(沒收到 started),當成沒看到開頭", seenAfter === false && T.calls.kf.map((x) => x.k).join() === "ns.exit,part.exit", T.calls.kf.map((x) => x.k));
      // 重開視窗、畫面重載、按重新登入重載:分頁是 tabsRestore 用 tabMake 建回來的,每輪狀態是 TAB_KEYS 的初值,主行程不補送 started。照原文算出那份初值直接結束一輪
      { const init = new Function("recNew", ct.slice(ct.indexOf("const TAB_KEYS = ["), ct.indexOf("function tabSave(")) + "\nconst st = {}; for (const [k, , , f] of TAB_KEYS) st[k] = f(); return st;")(S.recNew);
        ok("7 新建回來的分頁狀態:沒有「從頭看到」、沒有工具、沒有可送的記錄", init.turnSeen === false && init.turnHadTool === false && init.turnChanged === false && init.turnRec.mine === false, [init.turnSeen, init.turnHadTool]);
        const pickState = (o) => ({ turnSeen: init.turnSeen, turnHadTool: init.turnHadTool, turnChanged: init.turnChanged, turnDone: init.turnDone, turnRaw: init.turnRaw, turnAsk: init.turnAsk, turnOwn: init.turnOwn, turnGotReply: init.turnGotReply,
          turnErrored: init.turnErrored, turnFaulted: init.turnFaulted, pendingErr: [], turnRec: init.turnRec, ...o });
        T = mkPost(pickState({})); T.end({ code: 137, errTail: "Killed" });
        ok("7 實跑(重開視窗後的分頁):回合被殺、沒帶碼 → 中途斷了(part.exit),不是「電腦上什麼都沒動」", T.calls.kf.length === 1 && T.calls.kf[0].k === "part.exit", T.calls.kf.map((x) => x.k));
        T = mkPost(pickState({ turnRaw: "API Error: 500 x" })); T.end({ code: 0, errTail: "" });
        ok("7 實跑(重開視窗後的分頁):引擎只吐原文 → 中途斷了(part.text)", T.calls.kf[0].k === "part.text", T.calls.kf.map((x) => x.k));
        T = mkPost(pickState({ turnGotReply: true, turnDone: true })); T.end({ code: 0, errTail: "" });
        ok("7 實跑(重開視窗後的分頁):之後正常講完 → 不出卡", T.calls.kf.length === 0); }
      // 建回來的分頁畫面以為是閒的(running 假),用戶又送了一句:submitMessage 實跑到主行程回 busy,原本那一輪之後非 0 結束
      { const tf = fnOf(app, "turnFresh"), sm = fnOf(app, "submitMessage"), sent = [], mkSub = (mainHas, reply) => { const base = { sessionId: "s-restored", CS: { boot: null, loaded: { sid: "s-restored", composer: { files: [] } }, cur: null, main: new Map(mainHas ? [["s-restored", "running"]] : []) },
            running: false, turnSeen: false, turnHadTool: false, turnChanged: false, turnRec: S.recNew(), turnEnv: "local", turnFromKf: null, turnStopped: false, lastUserText: "", lastUserNote: null, lastUserTyped: false, lastUserAttachments: [],
            csTitle: "t", attachedFiles: [], faultCard: () => ({ set() {} }), sysLz: (fn) => fn(), attachKinds: () => [], t: (k, v) => { if (k === "turn.engineFailed") throw new Error("submitMessage 走到失敗卡:" + (v && v.msg)); return k; }, MP: { model: null }, UPD: {}, engineSeq: 0, turnSeq: 0, recNew: S.recNew, withTab: (_T, fn) => fn(), chatViewing: () => ({ env: "local" }), addMsg: () => ({ isConnected: true, remove() {}, dataset: {} }),
            window: { blave: { ensureEngine: async () => {}, sendMessage: async (p2) => { sent.push(p2.message); return reply; } } } };
          const noop = () => {}, prox = new Proxy(base, { has: () => true, get: (t2, k) => (k === Symbol.unscopables ? undefined : k in t2 ? t2[k] : k in globalThis ? globalThis[k] : noop), set: (t2, k, v) => { t2[k] = v; return true; } });
          base.turnFresh = new Function("env", "with (env) { " + tf + "\nreturn turnFresh; }")(prox);
          return { base, send: new Function("env", "with (env) { " + sm + "\nreturn submitMessage; }")(prox) }; };
        let X2 = mkSub(true, { busy: true }); const r1 = await X2.send("再送一句", { typed: true });
        ok("7 實跑 submitMessage(建回來的分頁、主行程那條還在跑):這一句被回 busy;送出途中與之後都不算從頭看到", r1 === false && sent.join() === "再送一句" && X2.base.turnSeen === false && X2.base.running === false, [r1, X2.base.turnSeen]);
        T = mkPost({ turnSeen: X2.base.turnSeen, turnHadTool: X2.base.turnHadTool, turnChanged: X2.base.turnChanged, turnRec: X2.base.turnRec }); T.end({ code: 137, errTail: "Killed" });
        ok("7 …原本那一輪之後被殺:出中途斷了(part.exit),不是「電腦上什麼都沒動」", T.calls.kf.length === 1 && T.calls.kf[0].k === "part.exit", T.calls.kf.map((x) => x.k));
        X2 = mkSub(false, { busy: true }); await X2.send("再送一句", {});
        ok("7 實跑:就算清單上沒記到那一輪(CS.main 沒有),主行程回 busy 也會把它記成沒看到開頭", X2.base.turnSeen === false);
        let mid = null; X2 = mkSub(true, { busy: true }); X2.base.window.blave.sendMessage = async () => { mid = X2.base.turnSeen; return { busy: true }; }; await X2.send("x", {});
        ok("7 實跑:等主行程回覆的那一段(原本那一輪可能剛好在這時結束)也已經是沒看到開頭", mid === false);
        X2 = mkSub(false, { started: true }); const r3 = await X2.send("正常的一句", {});
        ok("7 實跑:正常送出(那條沒有別的回合)→ 從頭看到;記錄是這一句", r3 === true && X2.base.turnSeen === true && X2.base.turnRec.mine === true && X2.base.turnRec.text === "正常的一句" && X2.base.running === true, [r3, X2.base.turnSeen]);
        X2 = mkSub(false, { queued: true }); const r4 = await X2.send("排隊的一句", {});
        ok("7 實跑:這個畫面送出、排到雲端名額後面的那句 → 照樣算從頭看到(輪到時的 started 不再歸零)", r4 === true && X2.base.turnSeen === true && X2.base.turnRec.text === "排隊的一句", [r4, X2.base.turnSeen]); }
      { const tr = cut(ct, "async function tabsRestore()", "\n}\n");
        ok("7 tabsRestore 先問主行程哪幾條在跑、再建分頁與接上(接上後輸入框就能送,那時 CS.main 已經填好)", tr.indexOf("window.blave.turnsState()") > 0 && tr.indexOf("window.blave.turnsState()") < tr.indexOf("tabShow(S);") && tr.indexOf("window.blave.turnsState()") < tr.indexOf("tabMake(")); }
      ok("7 tabsRestore 建回來的分頁不會收到補送的 started(主行程只在開跑當下送),csOpen 對已有的分頁直接返回:這條路只能靠初值", /for \(const x of rows\)[^\n]*tabMake\(|tabMake\(/.test(cut(ct, "async function tabsRestore()", "\n}\n")) && /turnSeen/.test(ct) && !/turnSeen = true/.test(ct));
      T = mkPost({ cur: "claude", turnChanged: true, turnHadTool: true }); T.end({ code: 0, errTail: "" }, {}, { claude: { installed: true, loggedIn: false } });
      ok("7 實跑:回合結束才判出沒登入＋做過會改東西的步驟 → 登入卡先畫,中途斷了接在後面", T.calls.order.indexOf("addFault") >= 0 && T.calls.order.indexOf("addFault") < T.calls.order.indexOf("kf") && T.calls.kf[0].k === "part.none", T.calls.order);
      T = mkPost({ turnCap: true, cur: "apikey", turnChanged: true, turnHadTool: true, pendingErr: [{ code: "partial", msg: "" }], turnErrored: true, akFault: () => ({ cap: true }) }); T.end({ code: 0, errTail: "" });
      ok("7 實跑:自帶金鑰的每輪上限卡在回合結束才畫的那條路:工具跑過又收到 partial 也不出中途斷了", T.calls.order.indexOf("addFault") >= 0 && T.calls.kf.length === 0, T.calls.order);
      T = mkPost({ turnGotReply: true, turnDone: true, tabKf: "ns" }); T.end({ code: 0, errTail: "" });
      ok("7 實跑:出過卡的分頁下一輪正常結束 → 不出卡、記 fault_recover(上一張的類別)、歸零", T.calls.kf.length === 0 && T.calls.ev.includes("fault_recover:ns") && T.base.tabKf === null, T.calls.ev);
      T = mkPost({ turnGotReply: true, turnDone: true, tabKf: "ns" }); T.end({ code: 0, errTail: "" }, { stopped: true });
      ok("7 實跑:按了停止 → 不出卡、不記 fault_recover、上一張的類別留著", T.calls.kf.length === 0 && !T.calls.ev.some((e) => /^fault_/.test(e)) && T.base.tabKf === "ns", T.calls.ev);
      T = mkPost({ tabKf: "ns" }); T.end({ code: 0, errTail: "" }, { exitLine: () => "找不到引擎" });
      ok("7 實跑:找不到引擎／金鑰那一行算既有專屬卡 → 不再出回合失敗卡;失敗的一輪不記 fault_recover,類別歸零", T.calls.kf.length === 0 && T.calls.order.includes("sysLine") && !T.calls.ev.includes("fault_recover:ns") && T.base.tabKf === null, T.calls.order); }
    ok("7 接線:csOpen 開成分頁時只有排隊中還沒開跑的算從頭看到;turnEndPost 把「不是從頭看到」交給 faultPick,結束時清掉",
      /turnSeqMine = turnSeq; turnViewCloud = true; turnUiSync\(\); turnSeen = ph === "queued"; if \(ph !== "queued"\) busyStart\(\);/.test(app) && /changed: turnChanged, hadTool: turnHadTool, blind: !turnSeen,/.test(post) && /\n  turnSeen = false;\n  pendingErr = \[\];/.test(post));
    ok("7 fault_recover:出過卡的那條分頁,下一輪沒出卡而且不是失敗、不是停止才記;記完歸零", /else if \(!stopped\) \{ if \(!faulted && tabKf\) trackEvent\("fault_recover", \{ kind: tabKf \}\); tabKf = null; \}/.test(post));
    ok("7 聊天欄不再出「出錯了:」與「引擎退出碼」:兩個 key 刪了,非 0 結束只剩找不到引擎／金鑰那幾句專屬字", ["turn.error", "turn.exit"].every((k) => !(k in STR.zh) && !(k in STR.en)) && !/t\("turn\.exit"/.test(app)
      && /\? \(\) => \(\/AGENT_BIN_BROKEN\/\.test\(tail\) \? t\("AGENT_BIN_BROKEN"\) : [^\n]*: t\("APIKEY_MISSING"\)\)\n\s*: null;/.test(app));
    ok("7 資料卡綁那一輪的記錄;同一輪已經有回合失敗卡時排到它前面", /card\.rec && card\.rec\.changed \? \{ calm: true, text: dataReadyText\(s\) \} : resendState\(card, \(\) => dataReadyText\(s\)\)/.test(fnOf(app, "dataCardSync")) && /dataCard\.rec = turnRec;\n\s*if \(turnRec\.kfEl && turnRec\.kfEl\.parentNode === dataCard\.el\.parentNode\) turnRec\.kfEl\.before\(dataCard\.el\);/.test(fnOf(app, "maybeDataCard")));
    ok("7 重送不再讀分頁當下的那一句:submitMessage(lastUserText 只剩 resendLast 一處,呼叫它的只有付完款的自動接續", ((app + ak + p3).match(/submitMessage\(lastUserText/g) || []).length === 1
      && ((app + ak).match(/resendLast\(\)/g) || []).length === 1 && (p3.match(/resendLast\(\)/g) || []).length === 1 && !/resendable\(\)/.test(ak)); }

  // ── 字串 ──
  { const KEYS = ["kf.up", "kf.up.cloud", "kf.ns", "kf.ns.cloud", "kf.part", "kf.partBare", "kf.max", "kf.net", "kf.timeEnd", "kf.time", "kf.timeBare", "kf.check", "kf.narrow", "kf.checkDone", "kf.msgCheck", "kf.msgCheck.cloud", "kf.cloudGated"];
    ok("8 十七個 kf.* key zh／en 都在,沒有多的", KEYS.every((k) => STR.zh[k] && STR.en[k]) && Object.keys(STR.zh).filter((k) => /^kf\./.test(k)).sort().join() === KEYS.slice().sort().join());
    ok("8 本機那份只把「主機」換成「電腦」(zh)、server 換成 computer(en)", ["up", "ns", "msgCheck"].every((k) => STR.zh["kf." + k] === STR.zh["kf." + k + ".cloud"].replace("主機", "電腦") && STR.en["kf." + k] === STR.en["kf." + k + ".cloud"].replace("server", "computer")));
    ok("8 定稿的兩句逐字", STR.zh["kf.cloudGated"] === "雲端主機現在不能接指令，這句沒有送出。" && STR.en["kf.cloudGated"] === "The cloud machine can't take messages right now, so this wasn't sent."
      && STR.zh["kf.net"] === "連不到模型服務，這一輪沒有跑。檢查網路後再送一次。" && STR.en["kf.net"] === "Couldn't reach the model service, so this turn didn't run. Check your connection, then send again.");
    ok("8 設定 › 隱私清單多一條講按鈕與之後那一輪(Wei 核定:拆兩條;第一條 12-30 加上「到時間上限」)", STR.zh["priv.c.stuck.1"] === "回合失敗或到時間上限、連不上 AI、策略庫用不了的原因類別" && STR.zh["priv.c.stuck.10"] === "回合失敗的提示上按了什麼、之後那一輪有沒有成功"
      && STR.en["priv.c.stuck.10"] === "What you pressed on a failed-turn notice, and whether the next turn worked" && /\["stuck", 17\]/.test(lineOf(app, /^const PRIV_COLLECT = [^\n]*/m))); }

  console.log(red ? "\n" + red + " FAILED" : "\nALL PASS");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  例外:" + (e && e.stack || e)); process.exit(1); });
