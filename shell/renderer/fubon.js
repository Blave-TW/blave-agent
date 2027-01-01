/* 富邦期貨 本機開通(只有電腦版「這台電腦」視角;designer fubon-connect-spec-2026-12-24 + mockup)。照 sinopac.js 那一條:
   連接帳戶框(#cx-scrim,trade.js)選到富邦時整個框交給這個檔畫——一頁表單 → 開通清單(三列)→ 完成。
   - 狀態只有一個來源:這台電腦 daemon 回報的 `fubon_connect`(runtime/fubon_connect.py;TR_BAGS.local.st.report)。
   - 金鑰、身分證字號、憑證密碼只在這個框的欄位裡,送進主行程(fubon_local.js)後就清掉;檔名與路徑不進這裡。
   - 登入過了機器端自己接著連上(run_connect):畫面不送 start,只有第三列失敗、用戶按〔再試一次〕才送。
   - 連接後自動登入一次;登入失敗不自動再登,每次都要用戶按。
   用到 sinopac.js 的 spSec / spHm / spP / spWhy / spDesc / SP_ID_RE、capital.js 的 capRow / capBtn / capActs / capErr / capFrag / capDate、
   trade.js 的 $ / t / trEl / CXF / TR_BAGS / TR_FB_REASON / trFbReason、app.js 的 waitBegin / waitEnd / trackFeature——都在呼叫時才取。 */
const FUBON = "fubon";
const FB_KEY_URL = "https://www.fbs.com.tw/TradeAPI/docs/key";
const FB_STUCK_MS = 25 * 60 * 1000;
const FB_NO_MOVE_MS = 90000;
const FB_EQ_WAIT_MS = 195000;   // = trade.js TR_SP_BOOT_MS
const FB_HOLD_MS = 10000;
/* runtime fubon_connect.probe_state 的值 → 登入那一列的態(spec §5.3)。no_credentials 不在這裡:那是存著的那組沒了,回表單(fbAdvance) */
const FB_PROBE_VIEW = { no_futures: "r-nofut", multi_account: "r-multi", not_signed: "r-sign", no_key: "r-nokey", tested: "r-tested", sdk_log: "r-log", version: "r-setup-fail", timeout: "r-net", read: "r-net",
  disk: "r-disk", not_open: "r-old", unknown: "r-unknown" };
// 下單程式登入停了(login_stop.reason = lib/fubon_worker 的 LoginError 類別與 KEY_REVOKED)→ 同一組畫面
const FB_STOP_VIEW = { NO_FUTURES: "r-nofut", MULTI_ACCOUNT: "r-multi", NOT_SIGNED: "r-sign", NO_KEY: "r-nokey", TESTED: "r-tested", KEY_REVOKED: "r-revoked", SDK_LOG: "r-log", VERSION: "r-setup-fail", UNKNOWN: "r-unknown" };
const FB_ERR_KEY = { "r-nofut": "fb.err.noFut", "r-multi": "fb.err.multi", "r-sign": "fb.err.notSigned", "r-nokey": "fb.err.noKey", "r-tested": "fb.err.tested", "r-revoked": "fb.err.revoked", "r-log": "fb.err.log", "r-net": "fb.err.net",
  "r-disk": "fb.err.disk", "r-old": "fb.err.old", "r-int": "pres.err.generic", "r-unknown": "fb.err.unknown" };
const FB_CALM = ["r-net", "r-sign", "r-tested"];   // 等一等就會好、不是用戶填錯:列首是目前這一步的點、句子前是灰記號,不用紅的
const FB_PFX_FILE = ["PFX_INVALID", "PFX_TOO_LARGE", "READ_FAILED"];
const FB_PFX_NONE = ["NO_PFX", "NO_CERT"];   // 還沒選檔／機器上沒有那張:憑證卡換回〔選憑證檔〕,不出錯誤句
// 存著的那組對不上或不在了:回表單整份重填
const FB_REFILL = ["REBOUND", "NO_SECRETS", "SECRETS_STALE", "NO_CREDS", "NOT_BOUND", "SEAL_INVALID"];
const FB_FRAME_ERR = Object.assign({ APP_UPDATING: "tr.updating", NO_SEAL: "sp.err.noSeal", NOT_OPEN: "fb.err.old", WORKSPACE_OLD: "fb.err.old", DAEMON_DOWN: "side.stopped", TIMEOUT: "side.stopped",
  BUSY: "cap.err.busy", SENT: "pres.noMove", WORKER_RUNNING: "fb.err.workerOn" }, Object.fromEntries(FB_REFILL.map((c) => [c, "fb.err.rebound"])));
// 每開一次框每個名字最多一次,不帶內容;fubf_probe_fail 另帶失敗類別(fbTrackFail)。〔到富邦建金鑰〕沿用 cx_key_page
const FB_FEATURE = { form: "fubf_form_saved", probe: "fubf_probe_ok", ready: "fubf_ready", relogin: "fubf_relogin" };

/* phase:"form"(表單)/"flow"(清單)。fix:從登入失敗回表單時只清哪一類("key" | "cert" | null)。capw:「憑證密碼」那一格展開了沒有。
   relogin:從〔重新登入〕進來(主鈕是〔確認登入〕)。hold:剛存好新的那組、回報還是舊的那一份({ upd, at }):這段時間不看舊的失敗。
   added:從〔新增帳戶〕進來、金鑰存進去了 = 新帳戶的 id,完成頁按下去跳策略組合(關框重開的〔繼續〕沒有它)。
   busy = 在途旗標;pendStep = 清單上按的那一步,出環後(waitShown)那一列才畫成進行中 */
const fbBlank = () => ({ phase: "form", fix: null, apiKey: "", id: "", caPw: "", capw: false, idBad: false, picked: false, busy: false, rekey: false, msg: null,
  sent: null, hold: null, info: null, seen: {}, sig: null, started: false, relogin: false, reloginAt: 0, setupSent: false, probeSent: false, openedAt: 0, added: null,
  view: null, timer: null, pendStep: null });
let FB = fbBlank();

/* ── 純邏輯(tests/check_shell_fubon_view.js 從原文切出來跑;這一段不准碰 DOM)── */
// resume = 換金鑰後機器自己確認登入、再把下單程式接回來(runtime fubon_local.RESUME_STEP):先畫登入那一列在跑。clear_log 不畫成在跑,鈕鎖著就好
const FB_BUSY_STEP = { "fubon_local:setup": "setup", "fubon_local:probe": "probe", "fubon_local:start": "start", "fubon_local:resume": "probe" };
// 機器在跑一個步驟,而且狀態檔還新鮮(daemon 死在步驟中留下的舊 busy 不鎖畫面)
function fbBusy(sc, now) {
  if (!sc || typeof sc.busy !== "string" || !sc.busy) return false;
  return typeof sc.updated_at === "number" ? now - sc.updated_at * 1000 < FB_STUCK_MS : true;
}
function fbRunning(sc, sent, now) {
  const s = (k) => { const x = spSec(sc, k); return x.status === "running" && (typeof x.at !== "number" || now - x.at * 1000 < FB_STUCK_MS); };
  if (s("worker")) return "start";
  if (s("probe")) return "probe";
  if (s("setup")) return "setup";
  const step = sent && sent.step !== "clear_log" ? sent.step : null;
  if (!fbBusy(sc, now)) return step;
  // 換金鑰的接回在等再試一次:登入那一列照失敗那一態畫,鈕由 fbBusy 鎖住
  if (sc.busy === "fubon_local:resume" && spSec(sc, "probe").status === "failed") return step;
  return FB_BUSY_STEP[sc.busy] || step;
}
/* 登入那一步現在的失敗是哪一態;null = 沒有失敗。兩個來源(確認登入 probe、下單程式自己停住 login_stop)比較晚的那個說了算;
   停住之後換過金鑰的不再算,元件重裝過的 → r-ready 接著登入 */
function fbLoginFail(sc) {
  const setup = spSec(sc, "setup"), probe = spSec(sc, "probe"), ls = spSec(sc, "login_stop"), at = (x) => (typeof x.at === "number" ? x.at : 0);
  const reset = (v, when) => (v === "r-setup-fail" && at(setup) > when ? "r-ready" : v);
  if (ls.reason !== undefined && !(["ok", "failed"].indexOf(probe.status) >= 0 && at(probe) > at(ls)) && !(probe.status === "idle" && at(spSec(sc, "cert")) > at(ls)))
    return reset(FB_STOP_VIEW[String(ls.reason)] || "r-unknown", at(ls));
  if (probe.status !== "failed") return null;
  if (probe.error) return "r-int";   // 步驟中斷(runtime _end_step 只寫 error,沒有 state)
  return reset(FB_PROBE_VIEW[String(probe.state || "")] || "r-unknown", at(probe));
}
/* (fubon_connect, 畫面自己的狀態, 現在) → 態的名字。在跑的最先(鈕全鎖),再來是要用戶做事的 */
function fbcView(sc, ui, now) {
  if (ui.phase === "form") return "f";
  const setup = spSec(sc, "setup"), probe = spSec(sc, "probe"), worker = spSec(sc, "worker");
  if (ui.hold) return setup.status === "ok" ? "r-login" : "r-setup";
  const run = fbRunning(sc, ui.sent || ui.pend, now);
  if (run === "start") return "w-run";
  if (run === "probe") return "r-login";
  if (run === "setup") return "r-setup";
  if (setup.status === "failed") return "r-setup-fail";
  if (setup.status !== "ok") return "r-setup";
  const bad = fbLoginFail(sc);
  if (bad) return bad;
  if (worker.status === "ok") return "done";
  // 登入過了、沒有步驟在跑、下單程式也沒起來:機器不會自己再接,出口同失敗
  if (worker.status === "failed" || probe.status === "ok") return "w-fail";
  return "r-ready";
}
/* 表單的錯畫在哪:key = 金鑰欄下、pfx = 憑證卡下、id = 身分證欄下、capw = 憑證密碼欄下、frame = 整框一句 */
function fbMsgPlace(m, capw) {
  if (!m) return null;
  if (FB_PFX_FILE.indexOf(m.code) >= 0 || m.code === "PFX_EXPIRED") return "pfx";
  if (FB_PFX_NONE.indexOf(m.code) >= 0) return null;
  if (m.code === "BAD_KEY") return "key";
  if (m.code === "PFX_PASSWORD") return capw ? "capw" : "id";
  if (m.code === "BAD_ID") return "id";
  return "frame";
}
// 表單主鈕能不能按:這一輪要填的格都填了、身分證格式對(fix 只看那一類;〔換金鑰〕沿用機器上存著的那張憑證)
function fbFormReady(ui, info) {
  const pfx = !!(info && info.picked) || ui.picked || (ui.fix === "key" && !!(info && info.saved)), capw = !ui.capw || !!ui.caPw;
  if (!pfx || !capw) return false;
  if (ui.fix === "cert") return true;
  return !!ui.apiKey.trim() && (ui.fix === "key" || SP_ID_RE.test(ui.id.trim().toUpperCase()));
}
// 讀帳失敗那一行(不是登入停了、不是重試中):不出原文。err = 回報那一筆的 error(物件;reason 是代號)
function fbAcctErrKey(err) {
  const e = err && typeof err === "object" ? err : { msg: err };
  if (e.reason === "BOTH_SIDES") return "fb.acct.bothSides";
  return /\[fubon_worker_down\]/.test(String(e.msg || "")) ? "fb.acct.down" : "fb.acct.readFail";
}
// 富邦在讀帳裡的那一格:加開的帳戶照帳戶 id 放(fubon__a2),一台只有一個
const fbEntry = (r) => { const vs = (r && r.account && r.account.venues) || {}, k = vs[FUBON] ? FUBON : Object.keys(vs).find((x) => /^fubon__a\d{1,3}$/.test(x)), a = k && vs[k]; return a && typeof a === "object" ? a : null; };
/* 完成頁的權益數 → { v } 數字 | { wait } 等富邦回報 | {} 「—」。帳戶讀取每 60 秒一輪,下單程式剛 ok 時多半還沒跟上 */
function fbEqView(r, sc, now) {
  const a = fbEntry(r), w = spSec(sc, "worker"), okAt = w.status === "ok" && typeof w.at === "number" ? w.at : null;
  if (a && typeof a.equity === "number" && isFinite(a.equity)) return { v: a.equity };
  if (okAt === null || now - okAt * 1000 >= FB_EQ_WAIT_MS) return {};
  const readAt = r && r.account && typeof r.account.read_at === "number" ? r.account.read_at : 0;
  return readAt < okAt || !a ? { wait: true } : {};
}
/* ── 純邏輯到此 ── */

const fbReport = () => (TR_BAGS.local.st && TR_BAGS.local.st.report) || null;
const fbSC = () => { const r = fbReport(), c = r && r.fubon_connect; return c && typeof c === "object" ? c : null; };
const fbDown = () => !(TR_BAGS.local.st && TR_BAGS.local.st.running);
const fbUpd = (sc) => (sc ? sc.updated_at : null);
function fbTrack(k) { if (!FB.seen[k]) { FB.seen[k] = true; trackFeature(FB_FEATURE[k]); } }
function fbTrackFail(state) { if (!FB.seen.fail) { FB.seen.fail = true; trackFeature("fubf_probe_fail", { why: state }); } }
function fbBurst() { ENV.burst = trBurstBump(ENV.burst, Date.now(), TR_BURST_MS, TR_BURST_MAX_MS); trPollSoon(1500); }
function fbForget() {
  if (FB.timer) clearTimeout(FB.timer);
  FB = fbBlank(); waitDrop("fb");
  // 主行程丟掉這次選的檔(旗標關時那支 IPC 不在,不叫)
  if (FUBON_LOCAL_ON) { try { window.blave.fubonClose().catch(() => {}); } catch (_) { } }
}
// 設定 › 帳戶那一列的〔換金鑰〕:開框直接停在表單、只清金鑰那格(同 sinopac.js spRekeyOpen)。fbAsk 跨過 cxModalOpen 裡的 fbForget 帶到 fbResume
let fbAsk = null;
function fbRekeyOpen(b) {
  fbAsk = "key"; cxModalOpen(b, FUBON);
  if ($("cx-scrim").hidden || CXF.venue !== FUBON) fbAsk = null;
}
/* 開框時決定從哪裡開始:存了那一組、這台電腦有開通紀錄 → 直接回清單(〔繼續〕〔重新登入〕);否則表單 */
async function fbResume() {
  const me = FB, ask = fbAsk; fbAsk = null;
  let info = null; try { info = await window.blave.fubonInfo(); } catch (_) { }
  if (FB !== me) return;
  FB.info = info;
  const sc = fbSC();
  if (info && info.saved && spSec(sc, "cert").status === "ok") {
    if (ask === "key") { FB.fix = "key"; FB.rekey = true; }
    else {
      FB.phase = "flow";
      if (sc.login_stop && typeof sc.login_stop === "object") { FB.relogin = true; FB.reloginAt = sc.login_stop.at || 0; }
    }
  }
  fbPaint();
}
async function fbPick() {
  if (FB.busy) return;
  const me = FB; let r = null; try { r = await window.blave.fubonPick(); } catch (_) { }
  if (FB !== me) return;
  if (r && r.code === "OK") { FB.picked = true; if (fbMsgPlace(FB.msg, FB.capw) === "pfx") FB.msg = null; }
  else if (!r || r.code !== "CANCELED") FB.msg = { code: (r && r.code) || "PFX_INVALID" };
  FB.sig = null; fbPaint();
}
const fbRefill = (code) => { FB.phase = "form"; FB.fix = null; FB.capw = false; FB.picked = false; FB.rekey = false; FB.msg = { code }; };
// 表單送出:本機打開憑證(不登入富邦)→ 過了就進清單;錯掛在欄位下,框不關
async function fbGo() {
  if (FB.busy || fbDown() || !fbFormReady(FB, FB.info)) return;
  const add = !!CXF.acct && CXF.acct.kind === "add";
  const me = FB, upd = fbUpd(fbSC());   // 等回應的時候關框再開:結果屬於上一個框,不寫進新開的
  FB.busy = true; FB.msg = null; fbPaint();
  // null = 沿用存著的那組;"" = 憑證密碼就是身分證字號
  const a = { apiKey: FB.fix === "cert" ? null : FB.apiKey.trim(), personId: FB.fix ? null : FB.id.trim().toUpperCase(), caPassword: FB.capw ? FB.caPw : FB.fix ? null : "", add };
  let r = null; try { r = await window.blave.fubonBind(a); } catch (_) { }
  if (add && !me.added && r && r.code === "OK") trackEvent("macct_added", { kind: cxAcctKind("local", FUBON) });   // 帳戶這時就有了,框關了也算;同一個框裡再換金鑰不算
  if (!add && r && (r.code === "OK" || r.code === "SENT") && typeof trOvDrop === "function") trOvDrop(TR_BAGS.local);   // 可能換了帳戶:總覽留著的上一份不是它的;框關了也要丟
  if (FB !== me) return;
  FB.busy = false;
  // 只有 OK 才往下走:SENT(回條沒等到)時主行程沒存新的那組,接著登入會拿到舊的;留在表單,再按一次就有結果
  if (r && r.code === "OK") {
    fbTrack("form");
    Object.assign(FB, { apiKey: "", caPw: "", id: "", capw: false, fix: null, phase: "flow", relogin: false, rekey: false, setupSent: false, probeSent: false,
      hold: { upd, at: Date.now() } }, add ? { added: r.account || null } : {});
    fbBurst(); FB.sig = null; fbPaint();
    let info = null; try { info = await window.blave.fubonInfo(); } catch (_) { }
    if (FB === me) FB.info = info;
    return;
  }
  const code = (r && r.code) || "FAILED", refused = add && !!trAcctRefuse(code) && { error: code + ": " + FUBON };   // 帳戶那一組的拒收:句子照〔新增帳戶〕,點名富邦
  if (refused) trAcctRefuseTrack(refused);
  if (FB_REFILL.indexOf(code) >= 0) fbRefill(code);
  else {
    FB.msg = Object.assign({ code, notAfter: r && r.notAfter }, refused ? { text: trAcctRefuseText(refused, "add") } : {});
    if (FB_PFX_NONE.indexOf(code) >= 0) { FB.picked = false; FB.info = Object.assign({}, FB.info, { saved: false, picked: false }); }
    if (code === "PFX_PASSWORD" && FB.capw) FB.caPw = "";
    if (code === "BAD_ID") FB.idBad = true;
  }
  FB.sig = null; fbPaint();
  const f = { pfx: "fb-pfx", id: "fb-id", capw: "fb-capw", key: "fb-key" }[fbMsgPlace(FB.msg, FB.capw)];
  if (f && $(f)) $(f).focus();
}
async function fbStep(name) {
  if (FB.busy || fbDown()) return;
  const me = FB, upd = fbUpd(fbSC());
  FB.busy = true; FB.msg = null; FB.pendStep = name; if (name === "setup") FB.probeSent = false;   // 重裝好之後照第一次的順序接著登入
  waitBegin("fb", fbPaint); fbPaint();
  let r = null; try { r = await window.blave.fubonStep(name); } catch (_) { }
  if (FB !== me) return;
  await waitEnd("fb"); if (FB !== me) return;
  FB.busy = false; FB.pendStep = null;
  const code = (r && r.code) || "FAILED";
  if (name === "clear_log") {
    if (code === "OK") return fbStep("probe");
    FB.msg = { code, step: name };   // 沒等到回條(SENT)不當刪好了:不接著登入
  } else if (code === "OK" || code === "SENT") FB.sent = { step: name, at: Date.now(), upd };
  else if (FB_REFILL.indexOf(code) >= 0) fbRefill(code);
  else FB.msg = { code, step: name };
  fbBurst(); fbPaint();
}
// 〔換金鑰〕〔換憑證〕:回表單,只清那一類
function fbFix(kind) {
  if (FB.busy) return;
  Object.assign(FB, { phase: "form", fix: kind, capw: false, msg: null, sig: null }, kind === "key" ? { apiKey: "" } : { picked: false, info: Object.assign({}, FB.info, { picked: false }) });
  fbPaint();
}
/* 看回報推進(每開一次框各一次):元件沒裝也沒在裝 → setup;裝好、沒登入過、沒停住 → probe。登入失敗後不自動再登 */
function fbAdvance(view, sc) {
  if (FB.hold && (fbUpd(sc) !== FB.hold.upd || Date.now() - FB.hold.at >= FB_HOLD_MS)) FB.hold = null;
  if (FB.sent && fbUpd(sc) !== FB.sent.upd) FB.sent = null;
  if (FB.hold || FB.phase !== "flow") return;
  const probe = spSec(sc, "probe"), worker = spSec(sc, "worker"), since = (x) => (typeof x.at === "number" ? x.at : 0) * 1000 >= FB.openedAt;
  if (probe.status === "ok" && since(probe)) { fbTrack("probe"); if (FB.relogin && probe.at > FB.reloginAt) fbTrack("relogin"); }
  if (probe.status === "failed" && since(probe)) fbTrackFail(probe.state);
  if (worker.status === "ok" && since(worker)) fbTrack("ready");
  if (FB.busy || FB.sent || fbDown() || fbBusy(sc, Date.now())) return;
  if (probe.status === "failed" && probe.state === "no_credentials") { fbRefill("NOT_BOUND"); return; }
  if (view === "r-setup" && !FB.setupSent) { FB.setupSent = true; fbStep("setup"); return; }
  if (view === "r-ready" && !FB.probeSent) { FB.probeSent = true; fbStep("probe"); }
}

// ── DOM ────────────────────────────────────────────────────────────────────
function fbInput(id, label, key, o) {
  const opts = o || {}, l = trEl("label", "fld"), i = trEl("input", "f-input txt" + (opts.plain ? " cap-idf" : "") + (opts.err ? " is-err" : "")), d = [];
  l.appendChild(trEl("span", "fld-l", label));
  i.id = id; i.type = opts.plain ? "text" : "password"; i.autocomplete = opts.plain ? "off" : "new-password"; i.spellcheck = false; i.setAttribute("autocapitalize", opts.plain ? "characters" : "off");
  i.value = FB[key]; i.readOnly = !!FB.busy;
  i.addEventListener("input", () => {
    if (opts.plain) { const p = i.selectionStart; i.value = i.value.toUpperCase(); try { i.setSelectionRange(p, p); } catch (_) { } }
    FB[key] = i.value; if (key === "id") FB.idBad = false; fbSyncGo();
  });
  if (opts.blur) i.addEventListener("blur", opts.blur);
  i.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); fbPrimary(); } });
  l.appendChild(i);
  if (opts.err) { const e = trEl("p", "cap-err", opts.err); e.id = id + "-err"; e.setAttribute("role", "status"); d.push(e.id); l.appendChild(e); }
  else if (opts.hint) { const h = spP("cx-hint", opts.hint); h.id = id + "-hint"; d.push(h.id); l.appendChild(h); }
  if (d.length) i.setAttribute("aria-describedby", d.join(" "));
  if (opts.after) l.appendChild(opts.after);
  return l;
}
function fbKeyPageBtn() {
  const w = trEl("div", "cx-chipw cx-kp"), b = trEl("button", "btn-out", t("fb.keyPage"));
  b.type = "button"; b.id = "fb-keypage"; b.appendChild(cxIcon("ext"));
  b.addEventListener("click", () => { trackFeature("cx_key_page"); window.blave.openExternal(FB_KEY_URL); });
  w.appendChild(b); return w;
}
// 憑證檔那一格:還沒選 = 〔選憑證檔〕+ 提示;選了 = 卡 +〔換一個〕。檔名不出(可能帶身分證)
function fbPfxField(place) {
  const w = trEl("div", "fld"), info = FB.info || {}; w.appendChild(trEl("span", "fld-l", t("sp.pfx")));
  const picked = FB.picked || info.picked || (FB.fix === "key" && info.saved);
  if (!picked) w.appendChild(capBtn("btn-out", t("sp.pfxPick"), fbPick, "fb-pfx", FB.busy));
  else {
    const card = trEl("div", "pres-found"), mk = trEl("span", "cap-mk"), tx = trEl("div", "capl-tx");
    mk.appendChild(trEl("span", "cur")); mk.setAttribute("aria-hidden", "true"); tx.appendChild(trEl("div", "t", t("fb.pfxPicked")));
    card.append(mk, tx, capBtn("btn-quiet", t("sp.pfxOther"), fbPick, "fb-pfx", FB.busy)); w.appendChild(card);
  }
  if (place === "pfx") {
    const cert = spSec(fbSC(), "cert");
    const e = trEl("p", "cap-err", FB.msg.code === "PFX_EXPIRED" ? t("fb.err.pfxExp", { date: capDate(FB.msg.notAfter || (cert.error === "PFX_EXPIRED" ? cert.not_after : null)) || "—" }) : t("fb.err.pfxFile"));
    e.setAttribute("role", "status"); w.appendChild(e);
  } else if (!picked) w.appendChild(spP("cx-hint", t("fb.pfxHint")));
  return w;
}
function fbFormBody() {
  const f = document.createDocumentFragment(), place = fbMsgPlace(FB.msg, FB.capw);
  f.appendChild(cxVenueField(cxBag(), true));
  if (!FB.fix) { const st = trEl("div", "cx-note"); st.appendChild(spP("", t("fb.stops"))); f.appendChild(st); }   // 第一次連才講;換金鑰、換憑證的人已經看過
  const s1 = cxStep("1"); s1.lastChild.append(fbKeyPageBtn(), ...["fb.sign", "fb.perm", "fb.net"].map((k) => spP("cx-hint is-ink2", t(k)))); f.appendChild(s1);
  const s2 = cxStep("2"), b2 = s2.lastChild;
  if (FB.fix !== "cert") b2.appendChild(fbInput("fb-key", t("cx.secretKey"), "apiKey", { err: place === "key" ? t("fb.err.keyFormat") : null }));
  b2.appendChild(fbPfxField(place));
  // 打不開憑證:句子下面接〔我的憑證密碼不是身分證字號〕;從〔換金鑰〕〔換憑證〕回來時身分證那格不在,接在憑證卡下
  const shut = place === "id" && FB.msg.code === "PFX_PASSWORD";
  const other = shut ? capBtn("btn-quiet", t("sp.pwOther"), () => { FB.capw = true; FB.msg = null; FB.sig = null; fbPaint(); if ($("fb-capw")) $("fb-capw").focus(); }, "fb-pw-other") : null;
  if (!FB.fix) {
    const bad = FB.idBad || (place === "id" && FB.msg.code === "BAD_ID");
    b2.appendChild(fbInput("fb-id", t("sp.id"), "id", { plain: true, err: bad ? t("sp.err.idFmt") : shut ? t("sp.err.pfxOpen") : null, hint: FB.capw ? null : t("sp.idHint"), after: other,
      blur: () => { const v = FB.id.trim(), was = FB.idBad; FB.idBad = !!v && !SP_ID_RE.test(v.toUpperCase()); if (was !== FB.idBad) { FB.sig = null; fbPaint(); } } }));
  } else if (shut) b2.append(capErr(t("sp.err.pfxOpen")), capActs(other));
  if (FB.capw) b2.appendChild(fbInput("fb-capw", t("sp.caPw"), "caPw", { err: place === "capw" ? t("sp.err.caPw") : null, hint: t("sp.caPwHint") }));
  const kp = trEl("p", "cx-hint cx-keyat"), tw = trEl("span", "cx-tipw"), tg = trEl("span", "mp-tip", t("sp.store")), tip = trEl("span", "tip", t("sp.storeTip"));
  tg.tabIndex = 0; tg.id = "fb-keyat"; tip.id = "fb-store"; tip.setAttribute("role", "tooltip"); tg.setAttribute("aria-describedby", tip.id);
  tw.append(tg, tip); kp.appendChild(tw); b2.appendChild(kp);
  f.appendChild(s2);
  return f;
}
const fbShown = () => waitShown("fb");
const fbOff = (sc) => fbShown() || fbDown() || fbBusy(sc, Date.now());
const fbRetry = (step, off) => capBtn("btn-out", t("pres.retry"), () => fbStep(step), "fb-retry", off);
// 按了沒開始(機器拒收、沒有整框那一句的碼):掛在按的那一列
const fbNotSent = (step) => (FB.msg && FB.msg.step === step && !FB_FRAME_ERR[FB.msg.code] ? capErr(t("pres.err.generic")) : null);
/* 登入那一列的失敗(spec §5.3):講哪一類、給那一類的出口。主鈕 = 從〔重新登入〕進來是填色〔確認登入〕,其餘〔再試一次〕 */
function fbLoginBody(view, sc) {
  const off = fbOff(sc), re = FB.relogin, confirm = (cls) => capBtn(cls || "btn-fill", t("sp.confirm"), () => fbStep("probe"), "fb-confirm", off), main = () => (re ? confirm() : fbRetry("probe", off));
  const fix = (kind, cls) => capBtn(cls, t(kind === "key" ? "sp.fixKey" : "sp.fixCert"), () => fbFix(kind), "fb-fix-" + kind, off);
  if (view === "r-log") {
    const code = FB.msg && FB.msg.step === "clear_log" ? FB.msg.code : null;
    if (code === "LOG_NOT_SDK") return capFrag(capErr(t("fb.err.logOther")), capActs(main()));
    const stuck = code === "LOG_NOT_REMOVED";
    return capFrag(capErr(t(stuck ? "fb.err.logStuck" : "fb.err.log")), stuck ? null : spP("cx-hint", t("fb.err.logHint")), stuck ? null : fbNotSent("clear_log"), fbNotSent("probe"),
      capActs(capBtn(re ? "btn-fill" : "btn-out", t("fb.logClear"), () => fbStep("clear_log"), "fb-log-clear", off)));
  }
  if (view === "r-tested") {   // 不是失敗:一般句、沒有失敗記號,等富邦隔天開通再確認
    const p = capDo(t("fb.err.tested")); p.setAttribute("role", "status"); return capFrag(p, fbNotSent("probe"), capActs(confirm(re ? "btn-fill" : "btn-out")));
  }
  const key = ["r-nofut", "r-multi", "r-revoked", "r-nokey"].indexOf(view) >= 0;
  const acts = key ? [re ? confirm() : null, fix("key", re ? "btn-quiet" : "btn-out")] : view === "r-unknown" ? [main(), fix("key", "btn-quiet"), fix("cert", "btn-quiet")] : [main()];
  return capFrag(capErr(t(FB_ERR_KEY[view] || "fb.err.unknown"), FB_CALM.indexOf(view) >= 0), view === "r-unknown" ? spP("cx-hint", t("fb.err.unknownHint")) : null,
    ...(view === "r-sign" ? ["fb.err.notSignedWhere", "fb.err.notSignedDo"].map((k) => spP("cx-hint", t(k))) : []), view === "r-int" ? null : fbNotSent("probe"), capActs(...acts));
}
// 第三列失敗:下單程式自己會在 {time} 再試就照實講、平靜,鈕停用到那時;同月多空並存是用戶要到富邦處理的,講那一句
function fbFailRow(sc) {
  const at = fbRetryAt(fbReport()), wait = !!at && Date.now() < at * 1000, again = capBtn("btn-out", t("pres.retry"), () => fbStep("start"), "fb-retry", fbOff(sc) || wait);
  if (wait) return capRow("cur", t("fb.s.worker"), "", capFrag(spWhy(capErr(t("fb.s.workerRetry", { time: spHm(at) }), true)), capActs(spDesc(again, true))));
  const e = fbEntry(fbReport()), both = !!e && fbAcctErrKey(e.error) === "fb.acct.bothSides";
  return capRow("bad", t("fb.s.worker"), "", capFrag(capErr(t(both ? "fb.acct.bothSides" : "fb.s.workerFail")), fbNotSent("start"), capActs(again)));
}
/* 態 → 清單三列:① 安裝富邦元件 ② 登入富邦 ③ 連上富邦 */
function fbRows(view, sc) {
  const setup = spSec(sc, "setup"), off = fbOff(sc), ol = trEl("ol", "cap-steps");
  const stale = !!FB.sent && Date.now() - FB.sent.at >= FB_NO_MOVE_MS;
  // 在跑的那一列。機器一直沒回報、按了沒開始、該自己開始卻沒有東西在跑:換成講那一句 + 再試一次,不留一個不會停的圓環
  const row = (step, name, right) => {
    if (stale) return capRow("cur", name, "", capFrag(capDo(t("pres.noMove")), capActs(capBtn("btn-out", t("pres.retry"), () => { FB.sent = null; fbStep(step); }, "fb-nomove"))));
    if (FB.msg && FB.msg.step === step) return capRow("bad", name, "", capFrag(fbNotSent(step), capActs(fbRetry(step, off))));
    const idle = !FB.hold && !FB.sent && !FB.busy && !fbBusy(sc, Date.now()) && (view === "r-setup" ? FB.setupSent : view === "r-ready" && FB.probeSent);
    return idle ? capRow("cur", name, "", capActs(fbRetry(step, off))) : capRow("run", name, right);
  };
  // ①
  if (view === "r-setup") ol.appendChild(row("setup", t("fb.s.setup"), t("sp.s.setupRun")));
  else if (view === "r-setup-fail") ol.appendChild(capRow("bad", t("fb.s.setup"), "", capFrag(capErr(t(setup.status === "failed" ? "fb.s.setupFail" : "fb.err.version")), fbNotSent("setup"), capActs(fbRetry("setup", off)))));
  else ol.appendChild(capRow("done", t("fb.s.setup")));
  // ②
  const past = ["w-run", "w-fail"].indexOf(view) >= 0;
  if (view === "r-login" || view === "r-ready") ol.appendChild(row("probe", t("fb.s.login"), t("sp.s.loginRun")));
  else if (FB_ERR_KEY[view]) ol.appendChild(capRow(FB_CALM.indexOf(view) >= 0 ? "cur" : "bad", t("fb.s.login"), "", fbLoginBody(view, sc)));
  else ol.appendChild(capRow(past ? "done" : "todo", t("fb.s.login"), past ? t("sp.s.loginDone") : ""));
  // ③
  if (view === "w-run") ol.appendChild(row("start", t("fb.s.worker"), t("sp.s.workerRun")));
  else ol.appendChild(view === "w-fail" ? fbFailRow(sc) : capRow("todo", t("fb.s.worker")));
  return ol;
}
function fbEqWait() { const v = trEl("div", "v"), b = trEl("span", "spin16 pres-eq-spin"); b.setAttribute("aria-hidden", "true"); v.append(b, trEl("span", "sr-only", trPosWaitSay("fubon"))); return v; }
function fbDoneBody(sc) {
  const a = fbEntry(fbReport()) || {}, cert = spSec(sc, "cert"), f = document.createDocumentFragment();
  const lede = trEl("p", "cap-lead pres-ok"); lede.append(trEl("i", "dot"), trEl("span", "", t("fb.done.lead"))); f.appendChild(lede);
  const eq = fbEqView(fbReport(), sc, Date.now()), big = trEl("div", "pres-big");
  big.append(trEl("div", "l", t("pres.done.equity")), eq.wait ? fbEqWait() : trEl("div", "v mono", eq.v !== undefined ? trTwd(eq.v) + " " + TR_TXF_CCY : "—"));
  f.appendChild(big);
  const dl = trEl("dl", "cap-acct"), kv = (k, v, cls) => { const d = trEl("div", ""); d.append(trEl("dt", "", k), trEl("dd", cls || "", v)); dl.appendChild(d); };
  if (typeof a.account_masked === "string" && a.account_masked) kv(t("pres.done.acct"), a.account_masked, "mono");
  kv(t("pres.done.can"), t("pres.done.canV"));
  const exp = capDate(cert.not_after);
  if (exp) kv(t("pres.done.exp"), t("pres.done.expV", { date: exp, n: Math.floor((Date.parse(cert.not_after) - Date.now()) / 86400000) }), "mono");
  f.appendChild(dl);
  const note = trEl("div", "cx-note"); note.appendChild(spP("", t("fb.done.n1"))); f.appendChild(note);
  return f;
}
function fbFoot(view) {
  const go = $("cx-go"), cancel = $("cx-cancel"), spin = view === "f" && FB.busy;
  $("cx-where").hidden = true; $("cx-where").textContent = "";
  const label = view === "f" ? t(FB.busy ? "cx.connecting" : FB.rekey ? "cx.changeKey" : "cx.connect") : view === "done" ? t("pres.done.ok") : null;
  // 換金鑰:送出鈕正上方講下單會先停
  let msg = $("fb-foot-msg");
  if (view === "f" && FB.rekey) { if (!msg) { msg = trEl("span", "foot-msg"); msg.id = "fb-foot-msg"; go.parentNode.insertBefore(msg, go.parentNode.firstChild); } msg.textContent = t("sp.rekeyNote"); }
  else if (msg) msg.remove();
  go.hidden = !label;
  if (label && (go.textContent.trim() !== label || !!go.querySelector(".spin16") !== spin)) {
    go.textContent = "";
    if (spin) { const sp = trEl("span", "spin16"); sp.setAttribute("aria-hidden", "true"); go.append(sp, " "); }
    go.append(label);
  }
  cancel.hidden = view === "done"; cancel.textContent = t(view === "f" ? "del.cancel" : "set.close");
  go.classList.toggle("is-busy", spin);
  fbSyncGo(view);
}
function fbSyncGo(view) {
  const f = (view || FB.view) === "f", go = $("cx-go"), blank = f && !fbFormReady(FB, FB.info);
  go.classList.remove("is-lock");
  go.disabled = blank && !FB.busy;
  go.setAttribute("aria-disabled", fbDown() || FB.busy || blank ? "true" : "false");
}
function fbPrimary() {
  if ($("cx-go").getAttribute("aria-disabled") === "true") return;
  if (FB.view === "f") return fbGo();
  if (FB.view === "done" && FB.added) { const id = FB.added; cxModalClose(true); trPollSoon(800); return cxAcctGo(TR_BAGS.local, id); }
  if (FB.view === "done") { cxModalClose(true); if (!(TR.open && TR.view === "tr") && !(typeof cfgAutoStay === "function" && cfgAutoStay())) trOpen(); }
}
function fbPaint() {
  if ($("cx-scrim").hidden || CXF.venue !== FUBON) return;
  if (!FB.openedAt) FB.openedAt = Date.now();
  const sc = fbSC(), now = Date.now();
  const ui = () => Object.assign({}, FB, { pend: fbShown() && FB.pendStep ? { step: FB.pendStep } : null });
  fbAdvance(fbcView(sc, ui(), now), sc);
  const view = fbcView(sc, ui(), now);
  // 清單上按出來的錯誤句只屬於按的那一態:之後往下走了就不留
  if (FB.msg && FB.msg.step) { if (!FB.msg.view) FB.msg.view = view; else if (FB.msg.view !== view) FB.msg = null; }
  FB.view = view;
  const box = $("cx-body"), eqWait = view === "done" && !!fbEqView(fbReport(), sc, now).wait, formBusy = view === "f" ? FB.busy : fbShown();
  $("cx-title").textContent = t(view === "f" && FB.rekey ? "cx.changeKey" : "fb.title");
  $("cx-modal").querySelector(".modal-head").classList.remove("cloud");
  $("cx-env").hidden = false; $("cx-env").textContent = t("env.local");
  fbFoot(view);
  box.setAttribute("aria-busy", formBusy || eqWait || ["r-setup", "r-login", "r-ready", "w-run"].indexOf(view) >= 0 ? "true" : "false");
  // 下單程式自動再試的時刻、按了一直沒回報:到點重畫一次
  if (FB.timer) { clearTimeout(FB.timer); FB.timer = null; }
  const due = view === "w-fail" ? (fbRetryAt(fbReport()) || 0) * 1000 : FB.sent ? FB.sent.at + FB_NO_MOVE_MS : FB.hold ? FB.hold.at + FB_HOLD_MS : 0;
  if (due > now) FB.timer = setTimeout(() => { FB.sig = null; fbPaint(); }, Math.min(due - now + 500, 2 ** 31 - 1));
  const sig = LANG + "|" + JSON.stringify([view, sc, formBusy, FB.busy, FB.msg, FB.fix, FB.capw, FB.idBad, FB.picked, FB.info, FB.relogin, FB.setupSent, FB.probeSent, !!FB.sent, !!FB.hold, due, due > now,
    fbDown(), ["done", "w-fail"].indexOf(view) >= 0 && fbReport() && fbReport().account, eqWait]);
  if (FB.sig === sig && box.firstChild) return;
  FB.sig = sig;
  const hadId = capFocusKey(box);
  box.textContent = "";
  box.appendChild(view === "f" ? fbFormBody() : view === "done" ? fbDoneBody(sc) : fbRows(view, sc));
  const slot = trEl("div", ""), code = FB.msg && (view !== "f" || fbMsgPlace(FB.msg, FB.capw) === "frame") ? FB.msg.code : null; slot.setAttribute("role", "status"); box.appendChild(slot);
  const m = fbDown() ? "side.stopped" : code && (FB_FRAME_ERR[code] || (view === "f" ? "pres.err.generic" : null)), own = !fbDown() && code && FB.msg.text;
  if (own || m) slot.appendChild(capErr(own || t(m), !fbDown() && (code === "BUSY" || code === "SENT")));
  fbSyncGo(view);
  capRefocus(box, hadId);
}
function fbFootRestore() { $("cx-go").classList.remove("is-busy"); const msg = $("fb-foot-msg"); if (msg) msg.remove(); }

/* ── 連好之後(trade.js 用)── */
const fbConn = (r) => { const c = r && r.fubon_connect; return c && typeof c === "object" ? c : null; };
// 開通中:存了那一組、下單程式還沒起來過。重新連接會把 worker 段清回 idle,所以又是開通中
function fbWip(r) { const c = fbConn(r); return !!c && spSec(c, "worker").status !== "ok"; }
/* 開通到一半、登入沒過:頁首寫哪一種(同登入那一列的句子)。null = 照舊寫開通中:在跑、還沒登入過、測試過了等富邦開通、步驟中斷、存著的那組沒了 */
function fbSetupWhy(r, now) {
  const c = fbConn(r); if (!c || !fbWip(r) || spSec(c, "probe").state === "no_credentials") return null;
  const v = fbcView(c, { phase: "flow" }, now);
  if (v === "r-setup-fail") return spSec(c, "setup").status === "failed" ? null : t("fb.err.version");
  return v === "r-tested" || v === "r-int" || !FB_ERR_KEY[v] ? null : t(FB_ERR_KEY[v]);
}
// 登入停了(STOP 檔;只有確認登入清得掉):新單與平倉都送不出去
function fbLoginStopped(r) { const c = fbConn(r); return !!c && !fbWip(r) && !!c.login_stop && typeof c.login_stop === "object"; }
// 連不上、自動重試中:回 retry_at(秒;0 = 沒有時刻)或 null
function fbRetryAt(r) {
  if (fbLoginStopped(r)) return null;
  const lr = (fbConn(r) || {}).login_retry, a = fbEntry(r), x = lr && typeof lr === "object" ? lr : a && a.waiting === "login_retry" ? a : null;
  return !x ? null : typeof x.retry_at === "number" ? x.retry_at : 0;
}
