// 群益本機的憑證那一段 — 畫面的狀態機(shell/renderer/capital_local.js 的純邏輯段,從原文切出來跑)+ 原文的幾條規矩。
//   列舉每一種組合 → 設計 mockup 的哪一態;每一態的腳(提醒那一格、還是要開、主鈕、取消鈕的字);系統地區不是繁中時沒有主鈕;
//   雲端已連群益只換提醒那一句、主鈕照常;埋點名字在白名單裡、「還是要開」只在精靈真的打開時記;畫面這層碰不到 thumbprint / 身分證 / 檔名。
// 跑法:node tests/check_shell_capital_local_view.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const file = path.join(__dirname, "..", "shell", "renderer", "capital_local.js"), src = fs.readFileSync(file, "utf8");
const a = src.indexOf("/* ── 純邏輯"), b = src.indexOf("/* ── 純邏輯到此 ── */");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
if (a < 0 || b < 0) { console.log("FAIL  capital_local.js 找不到純邏輯段的記號"); process.exit(1); }
const head = src.slice(0, src.indexOf("let CAPL = caplBlank();"));
const ctx = {}; vm.createContext(ctx);
vm.runInContext(head + "\n" + src.slice(a, b) + "\nthis.caplView = caplView; this.caplFootSpec = caplFootSpec; this.caplBlank = caplBlank; this.caplCloudOn = caplCloudOn; this.CAPL_FEATURE = CAPL_FEATURE; this.caplFlowView = caplFlowView; this.caplWhy = caplWhy; this.caplUnsure = caplUnsure; this.caplRunning = caplRunning; this.CAPL_FLOW = CAPL_FLOW; this.caplSetupFailMsg = caplSetupFailMsg;", ctx);
const { caplView, caplFootSpec, caplCloudOn } = ctx;
const W = { win: true };
const ui = (o) => Object.assign(ctx.caplBlank(), o || {});
const NONE = { usable: 0, expiry: null, expired: null }, EXP = { usable: 0, expiry: null, expired: "2026/10/12" };
const LOC_BAD = { ok: false, names: "en" }, LOC_OK = { ok: true, names: "en" }, LOC_UNK = { ok: null, names: "en" };
const v = (o, x) => caplView(ui(o), x || W);

// 設計 spec §3 的 29 態裡這一段要做的(l-cloud-warn-b 是 Wei 沒選的 B;l-flow / l-old-* / w-dual 是下一段)
const CASES = [
  ["m-mac", {}, { win: false }],
  ["l-cert-load", {}],
  ["l-cert-none", { scan: NONE }],
  ["l-cert-new", { scan: NONE, choice: "new" }],
  ["l-cert-new", { scan: NONE, choice: "new", loc: LOC_OK }],
  ["l-cert-new", { scan: NONE, choice: "new", loc: LOC_UNK }],   // 讀不到系統地區:不擋
  ["l-cloud-warn", { scan: NONE, choice: "new", cloud: true }],
  ["l-cert-have", { scan: NONE, choice: "have" }],
  ["l-cert-have", { scan: NONE, choice: "have", loc: LOC_BAD }],   // 匯入不受系統地區影響
  ["l-cert-picked", { scan: NONE, choice: "have", picked: true }],
  ["l-cert-picked", { scan: NONE, choice: "have", picked: true, pfxErr: "PFX_NOT_CAPITAL" }],   // 檔案類的錯畫在卡下,不是密碼欄
  ["l-cert-picked-err", { scan: NONE, choice: "have", picked: true, pfxErr: "PFX_PASSWORD" }],
  ["l-cert-expired", { scan: EXP }],   // 預設停在展延
  ["l-cert-expired", { scan: EXP, choice: "renew" }],
  ["l-cert-expired-have", { scan: EXP, choice: "have" }],
  ["l-cert-expired-cloud", { scan: EXP, cloud: true }],
  ["l-cert-expired-locale", { scan: EXP, loc: LOC_BAD }],
  ["l-cert-expired-locale", { scan: EXP, loc: LOC_BAD, cloud: true }],
  ["l-locale", { scan: NONE, choice: "new", loc: LOC_BAD }],
  ["l-locale", { scan: NONE, choice: "new", loc: { ok: false, names: "zh" } }],   // l-locale-zhwin:同一態,字串來源不同
  ["l-wiz", { scan: NONE, choice: "new", wiz: true }],
  ["l-wiz-busy", { scan: NONE, choice: "new", wiz: true, err: "busy" }],
  ["l-cert-new", { scan: NONE, choice: "new", wiz: false }],   // l-wiz-none:精靈關了、沒有新證 = 回到這一頁、分段鈕停在申請新憑證
  ["l-err-dl", { scan: NONE, choice: "new", err: "dl" }],
  ["l-err-sig", { scan: NONE, choice: "new", err: "sig" }],
  ["l-err-launch", { scan: NONE, choice: "new", err: "launch" }],
  ["l-err-list", { scan: NONE, choice: "new", err: "list" }],
  ["l-cert-expired", { scan: EXP, err: "dl" }],   // 過期頁的錯行疊在同一頁
  ["l-locale", { scan: NONE, choice: "new", loc: LOC_BAD, err: "launch" }],   // 「還是要開」之後失敗:錯行疊在系統地區頁
  ["l-nokey", { scan: NONE, choice: "new", nokey: true, wiz: false }],
  ["l-nokey", { scan: NONE, choice: "have", picked: true, nokey: true }],
  ["l-form", { scan: { usable: 1, expiry: "2027/10/20", expired: null }, done: "2027/10/20" }],
  ["l-form", { scan: NONE, choice: "new", wiz: false, done: "2027/10/20" }],
];
for (const [want, o, x] of CASES) ok(`${want} ← ${JSON.stringify(o)}`, v(o, x) === want, v(o, x));
const SEGMENT = ["m-mac", "l-cert-load", "l-cert-none", "l-cert-new", "l-cloud-warn", "l-cert-have", "l-cert-picked", "l-cert-picked-err", "l-cert-expired",
  "l-cert-expired-have", "l-cert-expired-cloud", "l-cert-expired-locale", "l-locale", "l-wiz", "l-wiz-busy", "l-err-dl", "l-err-sig", "l-err-launch", "l-err-list", "l-nokey", "l-form"];
ok("這一段的每一態都列舉到了", SEGMENT.every((s) => CASES.some((c) => c[0] === s)));

// 全組合:每一種都落在這一段的態名裡(沒有 undefined、沒有半成品名字)
{ const seen = new Set(); let stray = null;
  for (const win of [true, false]) for (const scan of [null, NONE, EXP]) for (const choice of [null, "new", "renew", "have"]) for (const loc of [null, LOC_OK, LOC_BAD, LOC_UNK])
    for (const cloud of [false, true]) for (const wiz of [false, true]) for (const err of [null, "dl", "sig", "launch", "busy", "list"]) for (const picked of [false, true])
      for (const pfxErr of [null, "PFX_PASSWORD", "PFX_OLDER"]) for (const nokey of [false, true]) for (const done of [null, "2027/10/20"]) {
        const s = caplView(ui({ scan, choice, loc, cloud, wiz, err, picked, pfxErr, nokey, done }), { win }); seen.add(s);
        if (SEGMENT.indexOf(s) < 0) stray = s;
        const f = caplFootSpec(s, ui({ cloud }));
        if (/locale/.test(s) && (f.go || !f.anyway)) stray = "locale-with-go:" + s;
        if (f.go && !(f.msg || /have|picked|l-form/.test(s))) stray = "go-without-msg:" + s;
      }
  ok("全組合都落在這一段的態名裡", stray === null, stray);
  ok("全組合摸得到這一段的每一態", SEGMENT.every((s) => seen.has(s)), SEGMENT.filter((s) => !seen.has(s))); }

// 主行程與下單程式擋下另一個身分證:有自己的一句,不落到「沒有接受這一步」
ok("ID_CHANGED 有自己的句子", /ID_CHANGED: "capl\.idChanged"/.test(src));
ok("ID_UNREADABLE 有自己的句子", /ID_UNREADABLE: "capl\.idUnreadable"/.test(src));
ok("BOOK_NOT_RESET(以前的帳本沒清掉,什麼都沒綁)→ 沒有存成那一句", /BOOK_NOT_RESET: "cap\.err\.notStopped"/.test(src));

// 腳
const F = (s, cloud) => JSON.stringify(caplFootSpec(s, ui({ cloud: !!cloud })));
ok("l-cert-none:沒有主鈕、只有稍後再來", F("l-cert-none") === JSON.stringify({ msg: null, anyway: false, go: null, cancel: "pres.later" }));
ok("l-cert-new:撤銷提醒 + 稍後再來 + 開啟憑證精靈", F("l-cert-new") === JSON.stringify({ msg: "revoke", anyway: false, go: "capl.open", cancel: "pres.later" }));
ok("l-cloud-warn:同一格換雲端那句,主鈕照常可按(不擋)", F("l-cloud-warn", true) === JSON.stringify({ msg: "cloud", anyway: false, go: "capl.open", cancel: "pres.later" }));
ok("過期頁:一樣的腳(展延走同一個精靈、一樣會撤銷);雲端已連也換那句", F("l-cert-expired") === F("l-cert-new") && F("l-cert-expired-cloud", true) === F("l-cloud-warn", true));
ok("錯行那四態:腳不變(主鈕就是再試一次)", ["l-err-dl", "l-err-sig", "l-err-launch", "l-err-list"].every((s) => F(s) === F("l-cert-new")));
ok("系統地區頁:沒有主鈕;提醒那一格還在;腳左側「還是要開」", F("l-locale") === JSON.stringify({ msg: "revoke", anyway: true, go: null, cancel: "pres.later" })
  && F("l-cert-expired-locale", true) === JSON.stringify({ msg: "cloud", anyway: true, go: null, cancel: "pres.later" }));
ok("已經有憑證:主鈕選擇憑證檔案;選好檔:主鈕匯入;都沒有撤銷提醒(匯入不撤銷)", JSON.parse(F("l-cert-have")).go === "capl.pick" && JSON.parse(F("l-cert-expired-have")).go === "capl.pick"
  && JSON.parse(F("l-cert-picked")).go === "capl.import" && JSON.parse(F("l-cert-picked-err")).go === "capl.import" && [ "l-cert-have", "l-cert-picked"].every((s) => JSON.parse(F(s)).msg === null));
ok("帳密表單:取消 + 開始開通", F("l-form") === JSON.stringify({ msg: null, anyway: false, go: "cap.go", cancel: "del.cancel" }));
ok("精靈開著 / 找憑證中 / Mac:只有取消;私鑰用不了:只有關閉(不給再申請)", ["l-wiz", "l-wiz-busy", "l-cert-load", "m-mac"].every((s) => F(s) === JSON.stringify({ msg: null, anyway: false, go: null, cancel: "del.cancel" }))
  && F("l-nokey") === JSON.stringify({ msg: null, anyway: false, go: null, cancel: "set.close" }));

// 帳密之後:開通清單(capital_local_connect + 畫面狀態 → 態)
{ const { caplFlowView, caplRunning } = ctx, NOW2 = 1790000000 * 1000, S2 = NOW2 / 1000;
  const cc = (o) => Object.assign({ v: 1, updated_at: S2 - 5, busy: null, setup: { status: "ok", at: S2 - 100 }, probe: { status: "idle", at: null }, worker: { status: "idle", at: null } }, o || {});
  const fv = (c, o) => caplFlowView(c, ui(Object.assign({ flow: true }, o || {})), NOW2);
  const P = (state, extra) => ({ probe: Object.assign({ status: state === "ok" ? "ok" : "failed", state, at: S2 - 3 }, extra || {}) });
  const STOP = (why, p) => cc(Object.assign({}, p, { worker: { status: "failed", error: "LOGIN_FAILED:" + why, at: S2 - 5 } })), UNK = (p) => STOP("unknown", p);
  const FLOW = [
    ["l-setup", cc({ setup: { status: "idle", at: null } })], ["l-setup", cc({ setup: { status: "running", at: S2 - 2 } })], ["l-setup", cc({ busy: "capital_local:setup", setup: { status: "idle" } })],
    ["l-setup-fail", cc({ setup: { status: "failed", at: S2 - 2 } })],
    ["l-probe-idle", cc()], ["l-probe", cc({ probe: { status: "running", at: S2 - 2 } })], ["l-probe", cc(), { sent: { step: "bind", at: NOW2 } }],
    ["l-pw-err", cc(P("pw_wrong"))], ["l-pw-err", cc(P("no_credentials"))], ["l-pw-locked", cc(P("pw_locked"))], ["l-pw-unlock-wait", cc(P("pw_locked")), { unlockOpened: true }], ["l-pw-change", cc(P("pw_locked")), { unlockOpened: true, unlockUsed: true }], ["l-pw-err", cc(P("pw_wrong")), { unlockOpened: true }], ["l-pw-change", cc(P("pw_locked")), { unlockUsed: true }],
    // 確認帳密到一半 Blave 被關掉(runtime 寫 interrupted):自己一態,不自動送;停在原因不明的,之後那次被打斷也一樣
    ["l-probe-cut", cc(P("interrupted", { error: "INTERRUPTED" }))], ["l-probe-cut", UNK(P("interrupted", { error: "INTERRUPTED" }))],
    ["l-pw", cc(P("pw_wrong")), { recheck: true }], ["l-pw-change", cc(P("pw_locked")), { recheck: true, unlockUsed: true }],
    ["l-verify", cc(P("verify_needed"))], ["l-sign", cc(P("no_accounts"))], ["l-sign-wait", cc(P("no_accounts")), { signOpened: true }], ["l-sign-none", cc(P("no_accounts")), { signOpened: true, signChecked: true }],
    ["l-cert-bad", cc(P("cert_old"))], ["l-cert-bad", cc(P("cert_expired")), { old: { n: 0, keep: null } }], ["l-old-row", cc(P("cert_old")), { old: { n: 1, keep: "2027/10/20" } }],
    ["l-old-row", cc(P("cert_expired")), { old: { n: 2, keep: "2027/10/20" } }], ["l-cert-nokey", cc(P("cert_unusable"))],
    ["l-probe-fail", cc(P("timeout"))], ["l-probe-fail", cc(P("vehicle_failed"))], ["l-probe-fail", cc(P("api_version"))], ["l-probe-fail", cc(P("device_code"))], ["l-probe-fail", cc(P("weird"))],
    ["l-start", cc(P("ok"))], ["l-start", cc(Object.assign(P("ok"), { worker: { status: "running", at: S2 - 1 } }))],
    ["l-done", cc(Object.assign(P("ok"), { worker: { status: "ok", at: S2 - 1 } }))],
    ["l-start-fail", cc(Object.assign(P("ok"), { worker: { status: "failed", error: "SNAPSHOT_TIMEOUT", at: S2 - 1 } }))],
    ["l-pw-err", cc(Object.assign(P("ok", { at: S2 - 9 }), { worker: { status: "failed", error: "LOGIN_FAILED:pw_wrong", at: S2 - 1 } }))],
    ["l-start", cc(Object.assign(P("ok", { at: S2 - 1 }), { worker: { status: "failed", error: "LOGIN_FAILED:pw_wrong", at: S2 - 9 } }))],
    // 停了、原因不明(設計 capital-login-stopped §10.2):打開框先自己確認一次,有答案才講;沒有答案不說密碼不對
    ["l-probe-idle", UNK()], ["l-probe-idle", UNK(P("ok", { at: S2 - 9 }))], ["l-probe-idle", UNK(P("pw_wrong", { at: S2 - 9 }))], ["l-probe", UNK(), { sent: { step: "probe", at: NOW2 } }],
    ["l-probe-fail", UNK(), { probeSent: true }], ["l-probe-fail", UNK(P("pw_wrong", { at: S2 - 9 })), { probeSent: true }], ["l-pw-err", UNK(P("pw_wrong")), { probeSent: true }], ["l-pw-err", UNK(P("no_credentials"))],
    ["l-pw-locked", UNK(P("pw_locked"))], ["l-start", UNK(P("ok"))], ["l-pw", UNK(), { recheck: true }],
    // 停止紀錄壞了(no_credentials)、讀帳程式沒起來(vehicle_failed):照機器說的,不拿先前那次「密碼不對」來講
    ["l-pw-err", STOP("no_credentials", P("pw_wrong", { at: S2 - 9 }))], ["l-probe-fail", STOP("vehicle_failed", P("pw_wrong", { at: S2 - 9 }))],
  ];
  for (const [want, c, o] of FLOW) ok(`flow ${want} ← ${JSON.stringify(c.probe)} ${JSON.stringify(o || {})}`, fv(c, o) === want, fv(c, o));
  ok("flow:CAPL_FLOW 每一態都列舉到了", ctx.CAPL_FLOW.every((s) => FLOW.some((x) => x[0] === s)), ctx.CAPL_FLOW.filter((s) => !FLOW.some((x) => x[0] === s)));
  { // 那兩格的字:真的 caplPaintFlow 那幾行抽出來跑
    const pick = (re) => (re.exec(src) || [])[1], pw = pick(/caplPwBody\(t\((.+?)\)\)\)\);\n/), txt = pick(/const st = caplWhy\(cc\), key = ([^\n]+?);\n/), out = pick(/\n    const txt = ([^\n]+?);\n/);
    const say = (view, c) => new Function("view", "cc", "caplWhy", "caplUnsure", "return " + pw + ";")(view, c, ctx.caplWhy, ctx.caplUnsure);
    const fail = (c) => new Function("cc", "caplWhy", "caplUnsure", "t", "probe", "const st = caplWhy(cc), key = " + txt + "; return " + out + ";")(c, ctx.caplWhy, ctx.caplUnsure, (k, v) => k + (v ? ":" + v.code : ""), c.probe || {});
    const got = [say("l-pw-err", cc(P("pw_wrong"))), say("l-pw-err", cc(P("no_credentials"))), say("l-pw-err", UNK(P("pw_wrong"))), say("l-pw-err", STOP("no_credentials", P("pw_wrong", { at: S2 - 9 }))), say("l-pw", UNK()), say("l-pw", cc(P("pw_wrong"))),
      fail(UNK()), fail(UNK(P("pw_wrong", { at: S2 - 9, code: 300 }))), fail(cc(P("timeout"))), fail(cc(P("weird", { code: 555 }))), fail(cc(P("weird")))];
    ok("flow:原因不明的不說密碼不對、不編代碼", JSON.stringify(got) === JSON.stringify(["cap.err.pw", "capl.noCreds", "cap.err.pw", "capl.noCreds", "capl.noCreds", "cap.err.pw", "capl.stepFail", "capl.stepFail", "cap.err.timeout", "cap.err.unknownCode:555", "capl.stepFail"]), got); }
  { const cs = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "capital.js"), "utf8"), run = (s, fn, track, feat, box) => { const got = [], b = { seen: {} }, i = s.indexOf("function " + track + "("), j = s.indexOf("function " + fn + "(");
      new Function("window", box, "CAP_UNLOCK_URL", feat, "trackFeature", "capPaint", "caplPaint", s.slice(i, s.indexOf("\n", i)) + "\n" + s.slice(j, s.indexOf("\n", j)) + "\n" + fn + "(); " + fn + "();")({ blave: { openExternal: (u) => got.push(u) } }, b, "U", { unlock: new RegExp("unlock: \"([^\"]+)\"").exec(s.slice(s.indexOf("const " + feat)))[1] }, (n) => got.push(n), () => {}, () => {}); return got.join() + "/" + b.unlockOpened; };
    const got = [run(cs, "capUnlockOpen", "capTrack", "CAP_FEATURE", "CAP"), run(src, "caplUnlockOpen", "caplTrack", "CAPL_FEATURE", "CAPL")];
    ok("〔到群益解鎖〕兩個視角都有埋點,每開一次框一次;頁照開", got[0] === "U,cap_unlock_open,U/true" && got[1] === "U,capl_unlock_open,U/true", got); }
  ok("重存交易密碼:解鎖那兩個記號一起清(還沒去解鎖,主鈕不能是〔我已解鎖〕)", /CAPL\.unlockUsed = false; CAPL\.unlockOpened = false;/.test(src.slice(src.indexOf("async function caplRecheck()"))) && fv(cc(P("pw_locked")), { unlockOpened: false }) === "l-pw-locked");
  { const adv = src.slice(src.indexOf("function caplAdvance("), src.indexOf("\n}\n", src.indexOf("function caplAdvance(")));
    ok("flow:被打斷的登入不自動送(caplAdvance 不認這一態),鈕跟等確認那一態同一顆", adv.length > 0 && adv.indexOf("l-probe-cut") < 0 && /view === "l-probe-idle" \|\| view === "l-probe-cut"\) add\(capRow\("cur"/.test(src)); }
  ok("flow:在跑卡 25 分鐘以上不算在跑", caplRunning(cc({ updated_at: S2 - 3600, probe: { status: "running", at: S2 - 3600 } }), null, NOW2) === null);
  ok("flow:每一態的腳只有關閉;完成 = 完成鈕 + 「Blave 開著才下單」那句、沒有取消", ctx.CAPL_FLOW.filter((s) => s !== "l-done").every((s) => F(s) === JSON.stringify({ msg: null, anyway: false, go: null, cancel: "set.close" }))
    && F("l-done") === JSON.stringify({ msg: "local", anyway: false, go: "cap.finish", cancel: null }));
  const adv = src.slice(src.indexOf("function caplAdvance("), src.indexOf("// ── DOM"));
  ok("自動推進只有三步、各一次;不自動再登入(probe 只在 l-probe-idle、而且 probeSent 擋第二次)", /!CAPL\.setupSent && setup\.status !== "ok"/.test(adv) && /view === "l-probe-idle" && !CAPL\.probeSent/.test(adv)
    && /view === "l-start" && !CAPL\.startSent/.test(adv) && (adv.match(/caplStep\(/g) || []).length === 3 && !/afterUnlock/.test(adv));
  ok("改交易密碼:身分證不經畫面(caplConnect(null, …))", /window\.blave\.caplConnect\(null, CAPL\.pw\)/.test(src));
  ok("表單送出成功就清欄位", /if \(code === "OK" \|\| code === "SENT"\) \{ CAPL\.id = ""; CAPL\.pw = "";/.test(src));
  ok("刪舊證要先過確認框;確認框不帶指紋或身分證(只有張數與留下那張的到期)", /confirmBox\(\{ title: t\("capl\.oldTitle"\)/.test(src) && /t\("capl\.oldBody", \{ n \}\)/.test(src) && /window\.blave\.caplOld\(true\)/.test(src.slice(src.indexOf("function caplOldConfirm("))));
}

// 安裝群益元件失敗那一句:setup.error 的 vcredist / skcom 原因(runtime capital_local._ensure_vc / _ensure_skcom)→ 哪一句;讀不懂的照舊原本那句
{ const strings = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8"), sctx = {}; vm.createContext(sctx);
  vm.runInContext(strings.replace(/^\s*const STRINGS\s*=/m, "this.STRINGS =") + "\n" + fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "i18n.js"), "utf8").replace(/^let LANG\b/m, "var LANG") + "\nthis.t = t; this.setL = (l) => { LANG = l; };", sctx);
  const say = (err, lang) => { sctx.setL(lang); return sctx.t(...ctx.caplSetupFailMsg(err)); };
  const SAY = [
    ["SETUP_FAILED:vcredist:1618", "Windows 正在安裝其他程式或更新，等幾分鐘再試。", "Windows is installing something else, often updates. Try again in a few minutes."],
    ["SETUP_FAILED:vcredist:denied", "安裝被取消了。再試一次，Windows 詢問時按「是」。", "The install was cancelled. Try again and click Yes when Windows asks."],
    ["SETUP_FAILED:vcredist:reboot", "要重新開機才能裝完，開機後再試一次。", "Restart the computer to finish installing, then try again."],
    ["SETUP_FAILED:vcredist:1603", "群益元件沒裝好（代碼 1603）。", "The Capital components didn’t install (code 1603)."],
    ["SETUP_FAILED:vcredist:1618,cryptography", "Windows 正在安裝其他程式或更新，等幾分鐘再試。", null],
    ["SETUP_FAILED:vcredist:sig", "群益元件沒裝好。", "The Capital components didn’t install."],
    ["SETUP_FAILED:skcom:changed", "群益更新了元件，要等 Blave 更新後才能安裝。", "Capital updated its components. Install will work after Blave updates."],
    ["SETUP_FAILED:skcom:net", "連不上群益的下載網站。檢查網路後再試一次。", "Couldn’t reach Capital’s download site. Check your connection and try again."],
    ["SETUP_FAILED:skcom:changed,cryptography", "群益更新了元件，要等 Blave 更新後才能安裝。", null],
    ["SETUP_FAILED:skcom:constructor", "群益元件沒裝好。", null], ["SETUP_FAILED:skcom:x", "群益元件沒裝好。", null], ["skcom:changed", "群益元件沒裝好。", null],
    ["SETUP_FAILED:vcredist", "群益元件沒裝好。", null], ["SETUP_FAILED:skcom", "群益元件沒裝好。", null], ["SETUP_FAILED:python64,cryptography", "群益元件沒裝好。", null],
    ["SETUP_FAILED:vcredist:<b>", "群益元件沒裝好。", null], ["vcredist:1618", "群益元件沒裝好。", null], [undefined, "群益元件沒裝好。", null], [null, "群益元件沒裝好。", null],
  ];
  for (const [err, zh, en] of SAY) ok(`setup 失敗那一句 ← ${JSON.stringify(err)}`, say(err, "zh") === zh && (en === null || say(err, "en") === en), [say(err, "zh"), say(err, "en")]);
  // 字數照 canon 文案密度 › 長度怎麼算:漢字一個一字、英數詞整個一字、標點不算
  const zhLen = (x) => (x.match(/[\u4e00-\u9fff]|[A-Za-z0-9]+/g) || []).length;
  ok("setup 失敗那一句:zh 每句 ≤25 字、全形標點", ["capl.setupBusy", "capl.setupDenied", "capl.setupReboot", "capl.setupFailCode", "capl.setupChanged", "capl.setupNet"].every((k) => { sctx.setL("zh"); const x = sctx.t(k, { code: "1603" }); return zhLen(x) <= 25 && !/[,:;()]/.test(x); }));
  ok("l-setup-fail 那一列照 setup.error 講(不是寫死 cap.s.setupFail)", /view === "l-setup-fail"\) add\(capRow\("bad", t\("cap\.s\.setup"\), "", capFrag\(capDo\(t\(\.\.\.caplSetupFailMsg\(setup\.error\)\)\)/.test(src)); }

// trade.js:設定 › 帳戶 那一列(開通中 / 開通過又停掉 → 「繼續」回框;解除綁定走主行程)
{ const tsrc = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8");
  const a1 = tsrc.indexOf("function trCapCloudStop("), b1 = tsrc.indexOf("\n/* 統一在這台電腦開通中", a1);
  const tctx = {}; vm.createContext(tctx); vm.runInContext(tsrc.slice(a1, b1) + "\nthis.w = trCapWip; this.s = trCaplStopped;", tctx);
  const L = (w) => ({ capital_local_connect: { setup: { status: "ok" }, worker: w } });
  ok("trade.js:本機群益從沒 ok 過 = 開通中;ok 過(ok_at)又停掉 = 不是開通中、但「繼續」照給;雲端那條不變",
    tctx.w(L({ status: "idle" }), "capital") && tctx.w(L({ status: "failed" }), "capital") && !tctx.w(L({ status: "ok", ok_at: 1 }), "capital")
    && !tctx.w(L({ status: "failed", ok_at: 1 }), "capital") && tctx.s(L({ status: "failed", ok_at: 1 }), "capital") && !tctx.s(L({ status: "ok", ok_at: 1 }), "capital")
    && !tctx.w(L({ status: "idle" }), "president") && tctx.w({ capital_connect: { worker: { status: "running" } } }, "capital") && !tctx.w({ capital_connect: { worker: { status: "ok" } } }, "capital"));
  ok("trade.js:本機解除綁定走 caplUnbind(主行程先拿掉 .env 兩行,成功了才丟帳密)、「繼續」帶群益進這台電腦的框", /id === CAPITAL \? await window\.blave\.caplUnbind\(\)/.test(tsrc)
    && /CXF\.venue = CXF\.bound \? real : venue === CAPITAL \? CAPITAL :/.test(tsrc) && /if \(\(\(capWip && !presW && !spW && \(ro \|\| CAPL_LOCAL_ON\)\) \|\| caplStop\) && !headRelogin\)/.test(tsrc) && /caplStop = !ro && trCaplStopped\(r, id\) && CAPL_LOCAL_ON;/.test(tsrc)); }

// 雲端已連群益
ok("雲端:帳密綁著、或下單程式起來過 → 已連;讀不到 → 沒有", caplCloudOn({ venues: { capital: { credentials: true } } }) === true && caplCloudOn({ capital_connect: { worker: { status: "ok" } } }) === true
  && caplCloudOn({ capital_connect: { worker: { status: "failed" } } }) === false && caplCloudOn(null) === false && caplCloudOn({}) === false);

// 原文的規矩
const tel = fs.readFileSync(path.join(__dirname, "..", "shell", "telemetry.js"), "utf8");
ok("埋點四個名字都在 feature_used 白名單、都 ≤16 字", Object.values(ctx.CAPL_FEATURE).every((n) => tel.includes(`"${n}"`) && n.length <= 16 && /^capl_/.test(n)));
{ const ow = src.slice(src.indexOf("async function caplOpenWizard("), src.indexOf("function caplChoose("));
  ok("capl_wiz_open / capl_wiz_anyway 只在主行程回 OK 時記(失敗不埋)", /if \(code === "OK"\) \{ CAPL\.wiz = true; caplTrack\("wiz"\); if \(anyway\) caplTrack\("anyway"\);/.test(ow) && (ow.match(/caplTrack\(/g) || []).length === 2);
  ok("「還是要開」走 caplOpenWizard(true),主鈕走 caplOpenWizard(false)", /caplOpenWizard\(true\)/.test(src.slice(src.indexOf("function caplFoot("), src.indexOf("function caplSyncGo(")))
    && /if \(s\.go === "capl\.open"\) return caplOpenWizard\(false, "go"\);/.test(src)); }   // 第二個參數 = 環畫在哪一顆(spec loader-2026-12-11 CL1)
{ const sc = src.slice(src.indexOf("function caplNotBroken("), src.indexOf("function caplWatch("));
  ok("新證而且私鑰用得了才記 capl_cert_new;用不了 → nokey(不記)", /if \(r\.keyOk\) \{ CAPL\.done = r\.expiry \|\| "—"; caplTrack\("fresh"\); \} else CAPL\.nokey = true;/.test(sc));
  ok("精靈關了、這次沒認出新證(快照丟過),但庫裡有能用的 → 到帳密(不讓他再申請一次)", /CAPL\.wiz = false; CAPL\.err = null; caplWatch\(false\);\n[^\n]*\n\s+if \(ok && r\.usable > 0 && caplNotBroken\(r\)\) CAPL\.done = r\.expiry \|\| "—";/.test(sc));
  ok("找到能用的憑證就直接到帳密、停止輪詢(不用「我完成了」鈕)", /else if \(!CAPL\.wiz && ok && r\.usable > 0 && caplNotBroken\(r\)\) \{ CAPL\.done = r\.expiry \|\| "—"; caplWatch\(false\); \}/.test(sc)); }
ok("主行程列不出憑證庫(LIST_FAILED)→ 畫面講那一句、不當成別的失敗", /LIST_FAILED: "list"/.test(src) && /list: "capl\.errList"/.test(src));
ok("輪詢:框關了或換交易所 / 換視角就停", /if \(\$\("cx-scrim"\)\.hidden \|\| CXF\.venue !== CAPITAL \|\| CXF\.env !== "local"\) return caplWatch\(false\);/.test(src));
ok("畫面這層碰不到 thumbprint / 身分證 / 檔名(沒有那些欄位)", !/thumb|\.cn\b|subject|filePath|\.name\b/i.test(src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "")));
ok("匯出密碼送出後就清掉", /if \(code === "OK"\) \{ CAPL\.ppw = "";/.test(src) && /else if \(code === "NO_KEY"\) \{ CAPL\.ppw = "";/.test(src));
ok("地區設定的選單名不進 .po(兩組常數)、繁中介面那組是中文", /const CAPL_WIN_NAMES = \{/.test(src) && JSON.parse(JSON.stringify(eval("(" + src.slice(src.indexOf("const CAPL_WIN_NAMES = ") + 23, src.indexOf("};", src.indexOf("const CAPL_WIN_NAMES = ")) + 1) + ")"))).zh.cp === "控制台");
{ const strings = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
  const keys = [...new Set([...src.matchAll(/\bt\("([^"]+)"/g)].map((m) => m[1]).concat([...src.matchAll(/"(capl\.[\w.]+|cap\.[\w.]+|pres\.[\w.]+)"/g)].map((m) => m[1])))];
  const zh = strings.split("\n  zh: {")[1], en = strings.split("\n  zh: {")[0];
  const miss = keys.filter((k) => !en.includes(`"${k}":`) || !zh.includes(`"${k}":`));
  ok("用到的字串兩語都有(含 key 表裡的)", miss.length === 0, miss);
  const zhOf = (k) => (zh.match(new RegExp(`"${k.replace(/\./g, "\\.")}": "([^"]*)"`)) || [])[1];
  ok("zh 用全形標點(沒有半形冒號、逗號)", keys.filter((k) => /^capl\./.test(k)).every((k) => !/[:,]/.test(zhOf(k) || "")), keys.filter((k) => /[:,]/.test(zhOf(k) || ""))); }
ok("trade.js:群益本機受 CAPL_LOCAL_ON 管(0.1.50 起開);雲端那條不動", /^const CAPL_LOCAL_ON = (true|false);$/m.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8"))
  && /if \(CXF\.venue === CAPITAL && CXF\.env === "cloud"\) return capPaint\(\);/.test(fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "trade.js"), "utf8")));

// 開通結果框(Wei 10-21):只列「期貨」一列,證券那列拿掉;期貨沒讀到、證券有 → cap.tfMissing 提示照留
const doneRows = (fsrc, fname, extra, probe, arg) => {
  const i = fsrc.indexOf("function " + fname + "("); let d = 0, j = fsrc.indexOf("{", i);
  for (; j < fsrc.length; j++) { if (fsrc[j] === "{") d++; else if (fsrc[j] === "}" && --d === 0) break; }
  const el = (tag, cls, txt) => ({ tag, cls, text: txt || "", kids: [], append(...k) { this.kids.push(...k); }, appendChild(k) { this.kids.push(k); } });
  const dctx = Object.assign({ trEl: el, t: (k) => k, document: { createDocumentFragment: () => el("frag") }, capBtn: () => el("button"), capSign: null, caplSign: null }, extra(probe));
  vm.createContext(dctx); vm.runInContext(fsrc.slice(i, j + 1) + "\nthis.fn = " + fname + ";", dctx);
  const flat = (n) => [n].concat(...(n.kids || []).map(flat)), all = flat(dctx.fn({}, arg));
  return { dt: all.filter((n) => n.tag === "dt").map((n) => n.text), miss: all.some((n) => /^cap\.tfMissing/.test(n.text)) };
};
{ const sec = (pr) => ({ caplSec: (c, k) => (k === "probe" ? pr : {}), CAPL: { done: "2027/09/26" } });
  const both = doneRows(src, "caplDoneBody", sec, { futures: true, securities: true }), ts = doneRows(src, "caplDoneBody", sec, { futures: false, securities: true });
  ok("本機開通結果框:只列期貨與憑證到期兩列、沒有證券列;期貨沒讀到、證券有 → 照講 cap.tfMissing",
    JSON.stringify(both.dt) === JSON.stringify(["cap.acct.tf", "cap.acct.exp"]) && !both.miss && JSON.stringify(ts.dt) === JSON.stringify(["cap.acct.tf", "cap.acct.exp"]) && ts.miss, JSON.stringify([both, ts])); }

// 之前能用的憑證私鑰壞了(l-cert-nokey,D1 v2 §2.6):兩條路回到找憑證那頁、壞的那張不算能用(不繞回同一列);三顆鈕的順序與種類
{ const fnSrc = (name) => { const i = src.indexOf(name), j = src.indexOf("\n}\n", i); return src.slice(i, j + 2); };
  const run = async (choice, scan, wiz, later) => {
    // 焦點:畫完後的框裡有一顆按下的分段鈕;原本按的那顆已經不在(activeElement 在框外)
    const focused = [], seg = { focus: () => focused.push("seg") }, first = { focus: () => focused.push("first") };
    const body = { contains: () => false, querySelector: (q) => (q.indexOf("aria-pressed") >= 0 ? seg : first) };
    const c = { CAPL: null, tracked: [], painted: 0, watch: [], focused, $: () => body, document: { activeElement: null } };
    vm.createContext(c);
    vm.runInContext(head + "\nCAPL = caplBlank();\n" + "function caplTrack(k) { tracked.push(k); }\nfunction caplPaint() { painted++; }\nfunction caplWatch(on) { watch.push(on); }\n"
      + "var window = { blave: { caplScan: async () => SCAN } };\n" + fnSrc("function caplNotBroken(") + fnSrc("async function caplScanNow(") + fnSrc("function caplLeaveBroken(") + fnSrc("function caplFocusSeg(")
      + "\nthis.go = caplLeaveBroken; this.get = () => CAPL;", Object.assign(c, { SCAN: scan }));
    if (wiz) { c.get().wiz = true; }
    c.go(choice); await new Promise((r) => setImmediate(r));
    if (later) { c.SCAN = later; await vm.runInContext("caplScanNow()", c); }
    return { s: c.get(), tracked: c.tracked, focused: c.focused };
  };
  (async () => {
    const BROKEN = { code: "OK", usable: 1, expiry: "2027/10/20", expired: null, fresh: false };
    const h = await run("have", BROKEN), n = await run("new", BROKEN);
    ok("私鑰壞了 → 匯入備份:choice have、壞的那張不算能用(不跳回帳密)、落在 l-cert-have、記 capl_have_cert",
      h.s.choice === "have" && h.s.broken === true && !h.s.done && caplView(h.s, W) === "l-cert-have" && h.tracked.join() === "have", JSON.stringify(h));
    ok("私鑰壞了 → 重新申請:choice new、不跳回帳密、落在 l-cert-new(雲端已連 → l-cloud-warn),不記 have",
      n.s.choice === "new" && !n.s.done && caplView(n.s, W) === "l-cert-new" && caplView(Object.assign({}, n.s, { cloud: true }), W) === "l-cloud-warn" && n.tracked.length === 0, JSON.stringify(n));
    ok("按了匯入備份／重新申請:畫完後焦點給按下的那顆分段鈕(不掉回 body);〔再試一次〕同一條路",
      h.focused.join() === "seg" && n.focused.join() === "seg" && /CAPL = Object\.assign\(caplBlank\(\), keep\); caplScanNow\(\)\.then\(caplFocusSeg\); \}/.test(src), JSON.stringify([h.focused, n.focused]));
    const more = await run("new", BROKEN, false, Object.assign({}, BROKEN, { usable: 2, expiry: "2028/01/02" })), same = await run("new", BROKEN, false, BROKEN);
    ok("壞掉那條路:之後掃到比進來時多一張(自己去群益申請、沒經過精靈)→ 到帳密;張數沒變 → 留在原頁(稽核 A5)",
      more.s.done === "2028/01/02" && !same.s.done && same.s.brokenBase === 1, JSON.stringify([more.s.done, same.s.done, same.s.brokenBase]));
    ok("壞掉那條路匯入備份還是 NO_KEY:回到 l-cert-nokey 那列(caplBackToBroken),不落到 F10 的 l-nokey",
      /else if \(code === "NO_KEY" && CAPL\.broken\) \{ caplBackToBroken\(\); return; \}\n\s+else if \(code === "NO_KEY"\) \{ CAPL\.ppw = ""; CAPL\.nokey = true; \}/.test(src)
      && /function caplBackToBroken\(\) \{\n\s+const keep = \{ started: true, loc: CAPL\.loc, cloud: CAPL\.cloud, seen: CAPL\.seen, flow: true, probeSent: true, setupSent: true \};/.test(src)
      && ctx.caplFlowView({ setup: { status: "ok" }, probe: { status: "failed", state: "cert_unusable" }, worker: {} }, Object.assign(ctx.caplBlank(), { flow: true, probeSent: true, setupSent: true }), Date.now()) === "l-cert-nokey");
    ok("分段鈕群組名:壞掉那條路固定 capl.s.cert,不跟著選項變、不用 capl.none",
      src.includes('CAPL.broken ? t("capl.s.cert") : t("capl.none"));'));
    const ctl = Object.assign(ctx.caplBlank(), { started: true });
    ok("對照:一般回到找憑證那頁(沒帶 broken)庫裡有能用的照舊到帳密", (() => { const s = Object.assign({}, ctl, { scan: { usable: 1 }, done: "2027/10/20" }); return caplView(s, W) === "l-form"; })());
    ok("私鑰壞那列的腳:匯入備份 btn-fill 在前、重新申請 btn-out、再查一次 btn-quiet 最後;原因句與撤銷句在鈕上方",
      /add\(capRow\("bad", t\("capl\.s\.cert"\), "", capFrag\(capDo\(t\("capl\.certNoKey"\)\), capDo\(t\("capl\.reapplyCost"\)\),\n\s+capActs\(capBtn\("btn-fill", t\("capl\.importBak"\), \(\) => caplLeaveBroken\("have"\)[^\n]*\n\s+capBtn\("btn-out", t\("capl\.reapply"\), \(\) => caplLeaveBroken\("new"\)[^\n]*\n\s+capBtn\("btn-quiet", t\("cap\.retry"\), \(\) => caplStep\("probe"\)/.test(src));
    { // 登入正常按設定那一列的〔換金鑰〕:開在帳密表單;一般開框照舊進清單。送出後手上還是換之前那份回報:不能先畫完成頁
      const CC = { updated_at: 10, setup: { status: "ok" }, probe: { status: "ok", state: "ok", at: 1 }, worker: { status: "ok", at: 2, ok_at: 2 } }, sends = [], focused = [];
      const W = new Function("CC", "sends", "focused", "caplBlank", "caplView", "caplFlowView",
        "let CAPL = caplBlank(), done = null; const CAPITAL = 'capital', TR_BAGS = { cloud: {} }, caplCC = () => CC, caplCloudOn = () => false, caplPaint = () => {}, caplBurst = () => {}, caplTrack = () => {}, caplDown = () => false, caplScanNow = async () => {}, $ = (id) => ({ focus: () => focused.push(id) });\n"
        + "const CAPL_ID_RE = /^A1\\d{8}$/, caplBegin = () => (CAPL.busy = true), caplSettle = async () => { CAPL.busy = false; return true; };\n"
        + "const window = { blave: { caplLocale: async () => null, caplInfo: async () => ({ saved: true }), caplScan: async () => ({ code: 'OK', usable: 1, expiry: '2027/10/20', expired: null }), caplConnect: async (id, pw) => { sends.push([id, pw]); return { code: 'OK' }; } } };\n"
        + "const cxModalOpen = () => { CAPL = caplBlank(); done = caplStart(); };\n" + src.slice(src.indexOf("let caplAsk = false;"), src.indexOf("async function caplStart(")) + fnSrc("async function caplStart(") + /const caplFormReady = .*/.exec(src)[0] + "\n" + fnSrc("async function caplGo(")
        + "\nconst view = () => (CAPL.flow ? caplFlowView(CC, CAPL, 20000) : caplView(CAPL, { win: true }));\n"
        + "return { rekey: async () => { caplRekeyOpen(null); await done; return view(); }, open: async () => { cxModalOpen(); await done; return view(); }, go: async (id) => { CAPL.id = id || ''; CAPL.pw = 'x'; await caplGo(); return view(); }, S: () => CAPL };")(CC, sends, focused, ctx.caplBlank, caplView, ctx.caplFlowView);
      const v1 = await W.rekey(), r1 = W.S().rekey, f1 = focused.join(), v2 = await W.open(), r2 = W.S().rekey, n = sends.length; await W.rekey(); const v3 = await W.go(), up = W.S().sent && W.S().sent.upd;
      ok("換金鑰:登入正常開框 → 帳密表單;一般開框 → 完成頁;開框不送任何東西;送出後舊回報還在時畫確認帳密中,不是完成頁",
        v1 === "l-form" && r1 === true && v2 === "l-done" && r2 === false && n === 0 && v3 === "l-probe" && up === 10 && W.S().rekey === false && sends.length === 1, JSON.stringify([v1, r1, v2, r2, n, v3, up, sends]));
      ok("改交易密碼:開框游標就在密碼欄;一般開框不搶", f1 === "capl-pw" && focused.length === 2, [f1, focused]);
      ok("改交易密碼:只送密碼,身分證由主行程用存著的那個(送 null)", JSON.stringify(sends[0]) === JSON.stringify([null, "x"]), JSON.stringify(sends));
      await W.open(); W.S().flow = false; await W.go(); const none = sends.length; W.S().busy = false; await W.go("A123456789");
      ok("第一次開通:沒填身分證不送,填了照送", none === 1 && sends.length === 2 && sends[1][0] === "A123456789", JSON.stringify(sends));
      const form = fnSrc("function caplFormBody("), drawn = (rekey) => { const got = []; new Function("got", "rekey", "const CAPL = { id: '', pw: '', rekey, msg: null, done: 'x' }, CAPL_ID_RE = /x/, t = (k) => k, caplPrimary = null, caplP = (c, x) => x, caplStore = () => 'store', caplWithMono = (c, k) => k, caplField = (id) => id;\n"
        + "const document = { createDocumentFragment: () => ({ append: (...x) => got.push(...x), appendChild: (x) => got.push(x) }) };\n" + form + "\ncaplFormBody();")(got, rekey); return got.join(); };
      ok("改交易密碼的框沒有身分證欄,也不講帳密存在哪;第一次開通照舊兩欄", drawn(true) === "capl-pw,tw.rekeyNotePw" && drawn(false) === "capl.found,capl-id,capl-pw,store", [drawn(true), drawn(false)]); }
    { // 改交易密碼(登入被拒之後):機器自己接著做(resume)就不再送確認帳密,畫面停在確認帳密中;舊 runtime 沒回 resume 照舊由畫面送
      const go = async (resume, code) => { const steps = [], CC = { updated_at: 10, probe: { status: "failed", state: "pw_wrong", at: 1 }, worker: { status: "failed", ok_at: 1, at: 2 } };
        const S = await new Function("CC", "steps", "resume", "let CAPL = { busy: false, pw: 'n', sent: null, startSent: true, recheck: true }; const caplCC = () => CC, caplDown = () => false, caplPaint = () => {}, caplBurst = () => {}, caplBegin = () => (CAPL.busy = true), caplSettle = async () => { CAPL.busy = false; return true; }, caplStepSend = async (n) => { steps.push(n); CAPL.busy = false; };\n"
          + "const window = { blave: { caplConnect: async () => (resume ? { code: 'OK', resume: true } : { code: '" + (code || "OK") + "' }) } };\n" + fnSrc("async function caplRecheck(") + "\nreturn caplRecheck().then(() => CAPL);")(CC, steps, resume); return [steps.join(), S.sent && S.sent.step, S.sent && S.sent.upd, S.busy, S.recheck]; };
      const [auto, old] = [await go(true), await go(false)];
      ok("改交易密碼:機器自己接著做就不再送確認帳密;舊 runtime 照舊送", JSON.stringify(auto) === JSON.stringify(["", "probe", 10, false, false]) && old[0] === "probe" && old[1] === null, [auto, old]);
      const lost = await go(false, "SENT"); ok("改交易密碼、回條沒來:不送確認帳密,等回報動了再照它畫", lost[0] === "" && lost[1] === "bind" && lost[2] === 10 && lost[3] === false, lost);
      ok("機器自己那一步(capital_local:resume)畫成確認帳密在跑", ctx.caplFlowView({ updated_at: 11, busy: "capital_local:resume", setup: { status: "ok" }, probe: { status: "idle" }, worker: { status: "idle", ok_at: 1 } }, Object.assign(ctx.caplBlank(), { flow: true }), 20000) === "l-probe"); }
    { // 〔再查一次〕在途(CAPL.busy)時按匯入備份／重新申請:不換掉 CAPL(在途那一支才清得掉記號,框不會一直鎖著)。擋在 caplLeaveBroken 開頭(DOM 段不看 busy)
      const hs = [...src.matchAll(/\(\) => caplLeaveBroken\("(have|new)"\)/g)].map((m) => m[0]), lb = fnSrc("function caplLeaveBroken(");
      const go = (busy, choice) => { const calls = [], st = { CAPL: { busy, loc: "x" } };
        new Function("st", "calls", "var CAPL = st.CAPL; const caplBlank = () => ({}), caplTrack = (k) => calls.push('t:' + k), caplFocusSeg = () => {};\n"
          + "const caplScanNow = () => { calls.push('scan'); return { then: () => {} }; };\n" + lb + "\ncaplLeaveBroken(" + JSON.stringify(choice) + "); st.CAPL = CAPL;")(st, calls);
        return { s: st.CAPL, calls }; };
      const b1 = go(true, "have"), b2 = go(true, "new"), f1 = go(false, "have"), f2 = go(false, "new");
      ok("私鑰壞那列:〔再查一次〕在途時按匯入備份／重新申請什麼都不做,不在途才換路",
        hs.length === 2 && b1.calls.length === 0 && b2.calls.length === 0 && b1.s.busy === true && !b1.s.choice
        && f1.s.choice === "have" && f2.s.choice === "new" && f1.calls.join() === "t:have,scan" && f2.calls.join() === "scan", JSON.stringify([hs.length, b1, f1, f2])); }
    ok("從壞掉那列回來不講「還沒有群益憑證」;剛申請就用不了(l-nokey)照舊只有 capl.noKey",
      src.includes('if (!CAPL.broken) f.appendChild(exp ? caplWithMono("cap-lead", "capl.expired", "date", CAPL.scan.expired) : caplP("cap-lead", t("capl.none")));')
      && src.includes('if (view === "l-nokey") { f.appendChild(capErr(t("capl.noKey"))); return f; }'));
    const strings = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
    ok("四個新字串兩語都有", ["capl.certNoKey", "capl.reapplyCost", "capl.importBak", "capl.reapply"].every((k) => (strings.match(new RegExp('"' + k.replace(".", "\\.") + '":', "g")) || []).length === 2));
    console.log(red ? `\n${red} FAILED` : "\nall passed");
    process.exit(red ? 1 : 0);
  })();
}
