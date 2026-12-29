// 雲端群益開通的狀態機(shell/renderer/capital.js 的純邏輯段,從原文切出來跑)。
//   capital_connect(runtime/capital_connect.py 寫的那一份)+ 畫面自己的狀態 → spec-capital-connect-v2 §2 的哪一態。
//   逐一列舉 probe.state(契約表上的每一個)、每種「在跑」、過渡期(主機不認得 capital_*)、主機不是 Windows、
//   上傳失敗比確認帳密新、307 只試一次、卡住的 running 不算在跑。
// 跑法:node tests/check_shell_capital_view.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "capital.js"), "utf8");
const a = src.indexOf("/* ── 純邏輯"), b = src.indexOf("/* ── 純邏輯到此 ── */");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
if (a < 0 || b < 0) { console.log("FAIL  capital.js 找不到純邏輯段的記號"); process.exit(1); }
const head = src.slice(0, src.indexOf("const capBlank"));   // 常數(CAP_STEP_OF_BUSY、CAP_STUCK_MS…)
const blank = /const capBlank = \(\) => \((\{[\s\S]*?\})\);/.exec(src)[1];
const ctx = {}; vm.createContext(ctx);
vm.runInContext(head + "\nconst capBlank = () => (" + blank + ");\n" + src.slice(a, b) + "\nthis.capView = capView; this.capIsWindows = capIsWindows; this.capRunning = capRunning; this.capProbeRow = capProbeRow; this.capDate = capDate; this.capBlank = capBlank; this.capCertFailed = typeof capCertFailed === \"function\" ? capCertFailed : () => null;", ctx);
const { capView, capIsWindows, capRunning, capProbeRow, capDate } = ctx;

const NOW = 1790000000 * 1000, S = NOW / 1000;
const W = { win: true, now: NOW };
const ui = (o) => Object.assign(ctx.capBlank(), { phase: "flow" }, o || {});
const cc = (o) => Object.assign({ v: 1, updated_at: S - 5, busy: null, vault: true,
  setup: { status: "ok", at: S - 100 }, cert: { status: "idle", at: null }, probe: { status: "idle", at: null }, worker: { status: "idle", at: null } }, o || {});
const view = (c, u, x) => capView(c, u || ui(), x || W);

// 入口
ok("主機不是 Windows → c-win(表單不出)", view(null, ui({ phase: "form" }), { win: false, now: NOW }) === "c-win");
ok("還不知道是不是 Windows(報告沒 platform)→ 不擋", view(null, ui({ phase: "form" }), { win: null, now: NOW }) === "c-form");
ok("platform=Windows / Linux / 沒有時看 os_type", capIsWindows({ platform: "Windows" }) === true && capIsWindows({ platform: "Linux" }) === false
  && capIsWindows({}, { machine: { os_type: "windows" } }) === true && capIsWindows({}, { machine: { os_type: "linux" } }) === false && capIsWindows(null, null) === null);
ok("過渡期:主機不認得 capital_* → c-handoff(不管狀態)", view(cc(), ui({ notCapable: true })) === "c-handoff");
ok("表單", view(null, ui({ phase: "form" })) === "c-form");
// 在跑的最先
ok("剛送 setup、回報還沒動(capital_connect 還不存在)→ 選做法那一態、元件列轉圈", view(null, ui({ sent: { step: "setup", at: NOW } })) === "c-pick" && capRunning(null, { step: "setup" }, NOW) === "setup");
ok("busy=capital_pfx → c-importing", view(cc({ busy: "capital_pfx" })) === "c-importing");
ok("上傳那一步的後半(busy 還是 capital_pfx、probe running)→ c-probe", view(cc({ busy: "capital_pfx", cert: { status: "ok", at: S - 3 }, probe: { status: "running", at: S - 2 } })) === "c-probe");
ok("cert importing → c-importing", view(cc({ cert: { status: "importing", at: S - 3 } })) === "c-importing");
ok("busy=capital_probe → c-probe", view(cc({ busy: "capital_probe" })) === "c-probe");
ok("剛按「我已解鎖」(sent unlock)→ c-probe", view(cc(), ui({ sent: { step: "unlock", at: NOW } })) === "c-probe");
ok("worker running → c-finish", view(cc({ worker: { status: "running", at: S - 3 } })) === "c-finish");
ok("卡在 running 超過 25 分鐘(主機重開打斷)不算在跑", capRunning(cc({ updated_at: S - 3600, probe: { status: "running", at: S - 3600 } }), null, NOW) === null);
ok("busy 但 updated_at 很久以前 → 不算在跑", capRunning(cc({ busy: "capital_setup", updated_at: S - 3600, setup: { status: "ok", at: S - 3600 } }), null, NOW) === null);
// 元件
ok("setup failed → c-setup-fail", view(cc({ setup: { status: "failed", at: S - 5, error: "SETUP_FAILED:script" } })) === "c-setup-fail");
ok("setup running 時可以先選做法(上傳鈕另外鎖)", view(cc({ setup: { status: "running", at: S - 5 } }), ui({ route: "pfx" })) === "c-pfx");
// 選做法
ok("元件好了、還沒選 → c-pick", view(cc()) === "c-pick");
ok("選了匯入 → c-pfx;選了遠端桌面 → c-rdp", view(cc(), ui({ route: "pfx" })) === "c-pfx" && view(cc(), ui({ route: "rdp" })) === "c-rdp");
ok("上傳失敗(cert failed)→ c-pfx(不管畫面選了什麼)", view(cc({ cert: { status: "failed", at: S - 5, error: "PFX_PASSWORD" } })) === "c-pfx");
ok("匯入成功、還沒確認帳密 → c-probe-idle", view(cc({ cert: { status: "ok", at: S - 5 } })) === "c-probe-idle");
// probe.state 逐一(契約表)
const P = (state, extra) => cc({ cert: { status: "ok", at: S - 60 }, probe: Object.assign({ status: state === "ok" ? "ok" : "failed", at: S - 30, state, code: null, futures: true, securities: true }, extra || {}) });
const TABLE = { ok: "c-finish", no_accounts: "c-sign", pw_wrong: "c-pw-err", pw_locked: "c-pw-locked", verify_needed: "c-verify",
  cert_old: "c-cert-bad", cert_unusable: "c-cert-bad", cert_expired: "c-cert-bad", device_code: "c-probe-fail", api_version: "c-setup-fail",
  no_credentials: "c-pw-err", vehicle_failed: "c-probe-fail", timeout: "c-probe-fail", unknown: "c-probe-fail" };
for (const [st, want] of Object.entries(TABLE)) ok(`probe.state=${st} → ${want}`, view(P(st)) === want, view(P(st)));
ok("沒見過的 state 也有出口 → c-probe-fail", view(P("something_new")) === "c-probe-fail");
// 簽署三態
ok("no_accounts:開過簽署頁 → c-sign-wait;按過我簽好了、還是讀不到 → c-sign-none", view(P("no_accounts"), ui({ signOpened: true })) === "c-sign-wait" && view(P("no_accounts"), ui({ signOpened: true, signChecked: true })) === "c-sign-none");
// 307 只試一次、300 重填
ok("307 還沒按過我已解鎖 → c-pw-locked;按過 → c-pw-change(只剩改密碼)", view(P("pw_locked")) === "c-pw-locked" && view(P("pw_locked"), ui({ unlockUsed: true })) === "c-pw-change");
ok("307 按過〔到群益解鎖〕→ c-pw-unlock-wait(兩顆鈕主次對調),按過我已解鎖還是 → c-pw-change", view(P("pw_locked"), ui({ unlockOpened: true })) === "c-pw-unlock-wait" && view(P("pw_locked"), ui({ unlockOpened: true, unlockUsed: true })) === "c-pw-change" && view(P("pw_wrong"), ui({ unlockOpened: true })) === "c-pw-err");
{ const s = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "capital.js"), "utf8"), i = s.indexOf("function capUnlockActs("), out = [];   // 真的那一支:哪一顆實心、順序、按下去叫誰
  const f = new Function("t", "capBtn", "capActs", s.slice(i, s.indexOf("\n}\n", i) + 3) + "\nreturn capUnlockActs;")((k) => k, (cls, text, on, id, off) => ({ cls, text, on, id, off: !!off }), (...b) => b);
  const a = f(false, () => out.push("confirm"), () => out.push("open"), "x", true), b = f(true, () => out.push("confirm"), () => out.push("open"), "x", false); a[0].on(); b[0].on();
  ok("〔到群益解鎖〕先是實心、按過換〔我已解鎖〕實心;只有〔我已解鎖〕會鎖", JSON.stringify(a) === JSON.stringify([{ cls: "btn-fill", text: "cap.unlockOpen", id: "x-open", off: false }, { cls: "btn-quiet", text: "cap.unlocked", id: "x", off: true }])
    && JSON.stringify(b) === JSON.stringify([{ cls: "btn-fill", text: "cap.unlocked", id: "x", off: false }, { cls: "btn-quiet", text: "cap.unlockOpen", id: "x-open", off: false }]) && out.join() === "open,confirm");
  ok("解鎖頁連到群益官網的密碼解鎖頁", s.includes('const CAP_UNLOCK_URL = "https://tradeweb.capital.com.tw/Password/UnLockPwd.aspx"')); }
ok("主機當場回 PW_RECHECK_NEEDED(recheck)→ 重填帳密,蓋過其他態", view(P("no_accounts"), ui({ recheck: true })) === "c-pw-err" && view(P("pw_locked"), ui({ recheck: true, unlockUsed: true })) === "c-pw-change");
ok("重填之後在跑的那一步優先(probe running 蓋過 recheck)", view(cc({ busy: "capital_probe" }), ui({ recheck: true })) === "c-probe");
// 上傳失敗比確認帳密新 → 講上傳的錯;比較舊 → 看 probe
ok("上傳失敗比上一次確認帳密新 → c-pfx", view(Object.assign(P("cert_unusable"), { cert: { status: "failed", at: S - 5, error: "PFX_OLDER" } })) === "c-pfx");
ok("上傳失敗比上一次確認帳密舊 → 照 probe", view(Object.assign(P("no_accounts"), { cert: { status: "failed", at: S - 90, error: "PFX_OLDER" } })) === "c-sign");
// 完成
ok("worker ok + 兩個市場 → c-done;只讀到證券 → c-done-ts", view(Object.assign(P("ok"), { worker: { status: "ok", at: S } })) === "c-done"
  && view(Object.assign(P("ok", { futures: false }), { worker: { status: "ok", at: S } })) === "c-done-ts");
ok("worker failed → c-finish-fail(不自動重送)", view(Object.assign(P("ok"), { worker: { status: "failed", at: S, error: "SNAPSHOT_TIMEOUT" } })) === "c-finish-fail");
// 稽核 S-1:這次開框重存過帳密(credsUpd = 送出前主機那份的 updated_at)→ 之前的確認帳密與下單程式不算數
const OLD = Object.assign(P("ok"), { worker: { status: "ok", at: S - 20 } });
ok("S-1 重綁後:舊的 worker ok 不算「已連接」、舊的 probe ok 不送 finish → c-probe-idle", view(OLD, ui({ credsUpd: S - 5 })) === "c-probe-idle"
  && view(Object.assign(P("ok"), { worker: { status: "idle", at: null } }), ui({ credsUpd: S - 5 })) === "c-probe-idle", view(OLD, ui({ credsUpd: S - 5 })));
ok("S-1 重綁後重新確認完(probe 比 credsUpd 新)→ c-finish;下單程式重起完 → c-done", view(Object.assign(P("ok", { at: S }), { worker: { status: "ok", at: S - 20 } }), ui({ credsUpd: S - 5 })) === "c-finish"
  && view(Object.assign(P("ok", { at: S }), { worker: { status: "ok", at: S + 5 } }), ui({ credsUpd: S - 5 })) === "c-done");
ok("S-1 舊的 pw_wrong 也不算:重綁後等新的結果", view(P("pw_wrong", { code: 300 }), ui({ credsUpd: S - 5 })) === "c-probe-idle");
ok("S-1 主機上本來沒有 capital_connect(credsUpd null)→ 有結果就算數", view(P("no_accounts"), ui({ credsUpd: null })) === "c-sign");
// 轉圈掛在哪一列
ok("重查掛在上一次結果那一列:簽署 / 檢核 / 帳密 / 憑證", capProbeRow(P("no_accounts")) === "sign" && capProbeRow(P("verify_needed")) === "verify" && capProbeRow(P("pw_locked")) === "pw" && capProbeRow(cc()) === "cert");
// 日期
ok("到期日 ISO → YYYY/MM/DD;壞的 → null", /^2027\/09\/2[67]$/.test(capDate("2027-09-26T15:59:59Z")) && capDate("nope") === null && capDate(null) === null);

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
{ const sec = (pr) => ({ capSec: (c, k) => (k === "probe" ? pr : { not_after: "2027-09-26T15:59:59Z" }), capDate: () => "2027/09/26" });
  const both = doneRows(src, "capDoneBody", sec, { futures: true, securities: true }, "c-done"), ts = doneRows(src, "capDoneBody", sec, { futures: false, securities: true }, "c-done-ts");
  const S2 = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "strings.js"), "utf8");
  ok("雲端開通結果框:只列期貨與憑證到期兩列、沒有證券列;期貨沒讀到(c-done-ts)照講 cap.tfMissing;cap.acct.ts 從字串表清掉",
    JSON.stringify(both.dt) === JSON.stringify(["cap.acct.tf", "cap.acct.exp"]) && !both.miss && JSON.stringify(ts.dt) === JSON.stringify(["cap.acct.tf", "cap.acct.exp"]) && ts.miss
    && !S2.includes('"cap.acct.ts"'), [both, ts]); }

// 〔換一種做法〕(同 web 6452f07b6):按下記 { cert, probe } 兩段的 at,同一份回報的錯不再把人拉回匯入;新的回報照樣報
{ const bad = cc({ cert: { status: "failed", at: S - 20, error: "PFX_PASSWORD" } }), gone = { cert: S - 20, probe: null };
  ok("匯入失敗 → 換一種做法 → c-pick;再選匯入是沒有錯的表單;選遠端桌面 → c-rdp",
    view(bad) === "c-pfx" && view(bad, ui({ certDismissed: gone })) === "c-pick" && view(bad, ui({ certDismissed: gone, route: "pfx" })) === "c-pfx"
    && !ctx.capCertFailed(bad.cert, ui({ certDismissed: gone })) && ctx.capCertFailed(bad.cert, ui()) && view(bad, ui({ certDismissed: gone, route: "rdp" })) === "c-rdp");
  ok("之後的新失敗回報(at 換了)照樣 c-pfx 報錯", view(cc({ cert: { status: "failed", at: S - 10, error: "PFX_OLDER" } }), ui({ certDismissed: gone })) === "c-pfx"
    && ctx.capCertFailed({ status: "failed", at: S - 10 }, ui({ certDismissed: gone })));
  const okc = { status: "ok", at: S - 60, not_after: "2027-01-01T00:00:00Z" }, pr = (at) => cc({ cert: okc, probe: { status: "failed", at, state: "cert_expired" } });
  const g2 = () => ui({ certDismissed: { cert: S - 60, probe: S - 30 } });
  ok("確認帳密回憑證不能用(cert_*)也一樣:按掉回 c-pick,新的確認結果照樣 c-cert-bad",
    view(pr(S - 30)) === "c-cert-bad" && view(pr(S - 30), g2()) === "c-pick" && view(pr(S - 30), Object.assign(g2(), { route: "pfx" })) === "c-pfx" && view(pr(S - 29), g2()) === "c-cert-bad");
  const i0 = src.indexOf("function capPfxBody("), body = src.slice(i0, src.indexOf("\nfunction ", i0 + 1));
  ok("capPfxBody:錯誤碼經 capCertFailed(按掉的那份不再顯示);〔換一種做法〕記兩段 at、清掉已選檔案與匯出密碼、主行程的 pfx 歸零",
    /code = view === "c-pfx" && capCertFailed\(cert, CAP\) \? cert\.error : null;/.test(body)
    && /CAP\.certDismissed = \{ cert: cert\.at, probe: capSec\(cc, "probe"\)\.at \};/.test(body) && /CAP\.file = null; CAP\.ppw = "";/.test(body) && /window\.blave\.capitalForget\(\)/.test(body)
    && /JSON\.stringify\(\[view, cc, CAP\.route, CAP\.certDismissed,/.test(src)); }
{ // 主機拒收帳密的代號,各有自己的一句;機器端寫出來的那句(中英並列)跟這裡同字
  const { interpret } = require("../shell/cloud_capital.js");
  const i = src.indexOf("function capMsgText("), msg = new Function("t", "trSendError", src.slice(i, src.indexOf("\n}\n", i) + 3) + "\nreturn capMsgText;")((k) => k, () => "");
  const py = fs.readFileSync(path.join(__dirname, "..", "runtime", "capital_connect.py"), "utf8"), j = py.indexOf("_BIND_REFUSED = {"), said = py.slice(j, py.indexOf("\n}\n", j)).replace(/"\s*\n\s*"/g, "");
  const po = (lang, k) => { const s = fs.readFileSync(path.join(__dirname, "..", "shell", "i18n", lang + ".po"), "utf8"), m = new RegExp('msgid "' + k.replace(/\./g, "\\.") + '"\nmsgstr "(.*)"').exec(s); return m && m[1]; };
  for (const [code, key] of [["ID_CHANGED", "cap.err.idChanged"], ["ID_UNREADABLE", "cap.err.idUnreadable"], ["ID_NOT_CHECKED", "cap.err.idNotChecked"], ["WORKER_NOT_STOPPED", "cap.err.notStopped"]]) {
    const r = interpret({ ok: false, kind: "rejected", error: `ValueError: ${code}: 中文。 (English.)` });
    ok(`主機回 ${code} → ${key}`, r.code === code && msg(r) === key, [r, msg(r)]);
    ok(`${code}:機器端那句跟畫面同字`, said.includes(`"${code}": "${po("zh", key)} (${po("en", key)})"`), [po("zh", key), po("en", key)]); }
  { const r = interpret({ ok: false, kind: "rejected", error: "ValueError: BOOK_NOT_RESET: 中文。 (English.)" });
    ok("主機回 BOOK_NOT_RESET(以前的帳本沒清掉,什麼都沒綁)→ 同「沒有存成」那一句,機器端也是同一句", r.code === "BOOK_NOT_RESET" && msg(r) === "cap.err.notStopped"
      && py.includes('_BIND_REFUSED["BOOK_NOT_RESET"] = _BIND_REFUSED["WORKER_NOT_STOPPED"]'), [r, msg(r)]); }
  ok("連過群益的主機沒回結果 → 還沒回報進度,不說不確定存進去了沒", msg({ code: "NO_ANSWER" }) === "cap.err.noMoveRetry" && msg({ code: "UNKNOWN_RESULT" }) === "cap.err.credsUnknown");
}
console.log(red ? `${red} FAIL` : "ALL PASS");
process.exit(red ? 1 : 0);
