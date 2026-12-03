// 設定以外的「登入 Blave」直接開瀏覽器登入(app.js planSignIn → planLogin),不先開設定 › 帳號與方案再要他按一次。
// 跑法:node tests/check_shell_signin_direct.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const cut = (src, name) => { const i = src.indexOf("function " + name + "("); if (i < 0) throw new Error("找不到 " + name); return src.slice(src.lastIndexOf("\n", i) + 1, src.indexOf("\n}", i) + 2); };
const app = read("app.js"), lib = read("library.js"), wel = read("welcome.js"), shr = read("report-share.js"), shl = read("report-sharelist.js");

let red = 0;
const ok = (name, c, extra) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || !extra ? "" : "  " + extra)); if (!c) red++; };
const btn = () => ({ textContent: "", isConnected: true, dataset: {}, h: null, addEventListener(_, f) { this.h = f; }, click() { return this.h && this.h(); } });

/* 1. 列舉:renderer 裡每一個開「帳號與方案」的呼叫點都要在這張表裡,而且沒有一個是登入鈕。
   新增一個 planOpen / setCat("plan") 就得來這裡說它為什麼不是登入(登入一律走 planSignIn) */
const NOT_SIGNIN = {   // 檔 → 所在函式:登出之後切到這一類、查不到狀態 / 舊 api、看方案、綁卡 / 儲值、看完整方案
  // mvBlock:設定 › 隱私「前往登入」切到同一個設定裡的帳號與方案(mockup-desktop-mobile-view-toggle A 版 mv.leadOut;登入失效同一句);phBlock:「允許手機對話」沒登入時同一句
  // dataGateAction:資料卡與事件列共用的出口表,planOpen 那一列是〔看方案〕(登入那兩列走 planSignIn)
  // sideCvClick:左下角帳號那一格的「升級」「已停機」開帳號與方案(spec sidebar-conversion §3.1);「登入」那一種走 planSignIn
  // amPaint:左下第一格選單的「帳號與方案」(spec first-strategy-sidebar §A4,只對已登入的人出);沒登入的選單沒有這一項,登入走膠囊
  "app.js": ["acctSignOut", "setCat", "dataCardState", "dataGateAction", "planOpen", "mvBlock", "phBlock", "sideCvClick", "amPaint"],
  "library.js": ["libGateBtn", "libBuyBox", "libSeePlan", "libBindBuyBox", "libPlanBox"],   // libSeePlan:閘門「看方案」(v3 開方案框,舊制才開這一頁);
  // libBindBuyBox:框 3「開通方案」(spec library-buy-with-bind §3 決定 2);libPlanBox:框 ③ 讀不到自動儲值的數字時退回方案頁(0.1.50 一步開通)
  "welcome.js": ["wdNote"],
  // 0.1.57 改價 v3:p3OpenAgent 在報價說「方案或試用已有效」(agent_offer.kind active)時改看方案頁,不再賣一次;登入走 planSignIn
  "planv3.js": ["p3OpenAgent"],
  // 方案狀態橫幅的〔看方案〕(後端回 action view_plan;只有登入的人讀得到橫幅)
  "planbanner.js": ["pbnGo"],
};
const SIGNIN_KEYS = /"(cn\.blave\.btn|pv\.signin|shr\.gateGo|wd\.note\.out(NoNum|\.m)?)"/;
const sites = [];
fs.readdirSync(R).filter((f) => f.endsWith(".js")).forEach((f) => {
  let fn = null;
  read(f).split("\n").forEach((line, i) => {
    const m = /^(?:async )?function (\w+)\(/.exec(line); if (m) fn = m[1];
    if (/^\s*(\/\/|\/\*|\*)/.test(line)) return;
    if (/\bplanOpen\(\)|setCat\("plan"\)/.test(line)) sites.push({ f, i: i + 1, fn, line });
  });
});
const stray = sites.filter((s) => !(NOT_SIGNIN[s.f] || []).includes(s.fn));
ok("每一個開帳號與方案的呼叫點都有登記(共 " + sites.length + " 處)", sites.length >= 8 && stray.length === 0, stray.map((s) => s.f + ":" + s.i + " " + s.fn).join(", "));
const signinRoutedToPlan = sites.filter((s) => SIGNIN_KEYS.test(s.line));
ok("沒有一顆登入鈕開的是帳號與方案", signinRoutedToPlan.length === 0, signinRoutedToPlan.map((s) => s.f + ":" + s.i).join(", "));
ok("report-share / report-sharelist 不再開帳號與方案", !/setCat\("plan"\)/.test(shr) && !/setCat\("plan"\)/.test(shl));

{ // 按登入的埋點:三個開瀏覽器的入口都在 startOAuth 之前送 login_click(planSignIn 的入口都經 planLogin)
  const before = (body) => { const a = body.indexOf('trackFeature("login_click")'), b = body.indexOf("oauthStart("); return a > 0 && b > a; };
  const flow = cut(app, "blaveLoginFlow"), start = flow.slice(flow.indexOf("async function start()"));
  ok("login_click 在 blaveGoNow / blaveLoginFlow.start / planLogin 的 startOAuth 之前各送一次", before(cut(app, "blaveGoNow")) && before(start) && before(cut(app, "planLogin"))
    && (app.match(/trackFeature\("login_click"\)/g) || []).length === 3);
  ok("授權網址帶 src=desktop_app(註冊來源)", /device_label: [^\n]*\n(?:\s*\/\/[^\n]*\n)?\s*src: "desktop_app",\n\s*\}\);\n\s*const authUrl = /.test(fs.readFileSync(path.join(R, "..", "main.js"), "utf8")));
}

/* 2. planSignIn 本身:等待中鈕字換「取消等待」、結束還原;等待中再按 = planLogin 的取消;回合在跑照樣登入(回合中鎖減量放開登入);呼叫端已換掉字就不蓋回去 */
function harness() {
  const C = { planLoginBusy: false, planLoginOut: false, oauthPending: false, running: false, calls: 0, resolve: null, t: (k) => k };
  C.planLogin = () => { C.calls++; if (C.planLoginBusy) { C.resolve(); return Promise.resolve(); } C.planLoginBusy = C.oauthPending = true; return new Promise((r) => { C.resolve = () => { C.planLoginBusy = C.oauthPending = false; r(); }; }); };
  vm.createContext(C);
  vm.runInContext(cut(app, "planSignIn").replace(/^async function planSignIn/m, "var planSignIn = async function"), C);
  return C;
}
(async () => {
  let C = harness(), b = btn(); b.textContent = "cn.blave.btn";
  const p = C.planSignIn(b);
  ok("按下去就走 planLogin,鈕字換成取消等待", C.calls === 1 && b.textContent === "oauth.cancel");
  C.planSignIn(null); const b2 = btn(); b2.textContent = "cn.blave.btn"; C.planSignIn(b2);
  ok("等待中從字不是取消的地方再按(分享框、被重畫過的鈕):不取消正在走的那次", C.calls === 1 && C.planLoginBusy === true);
  C.planSignIn(b);
  ok("等待中按那顆「取消等待」= 取消(planLogin 自己的取消分支)", C.calls === 2);
  await p;
  ok("結束後鈕字還原", b.textContent === "cn.blave.btn", b.textContent);

  C = harness(); b = btn(); b.textContent = "pv.signin";
  const p2 = C.planSignIn(b); b.textContent = "fault.resend"; C.resolve(); await p2;
  ok("登入成功後呼叫端已經換掉鈕字(資料卡換〔再送一次〕):不蓋回去", b.textContent === "fault.resend");

  C = harness(); C.running = true; b = btn(); b.textContent = "cn.blave.btn";
  const pRun = C.planSignIn(b);
  ok("回合在跑:照樣登入(回合中鎖減量第一期放開登入,check_shell_busy_lock ②)", C.calls === 1 && b.textContent === "oauth.cancel");
  C.resolve(); await pRun;
  C = harness(); C.oauthPending = true; await C.planSignIn(null);
  ok("別的登入在等(模型接入那條):不另開一次", C.calls === 0);
  { // planLogin 回結果(策略庫分取消與失敗)、不換 AI:只拿 token,oauthStart 不帶 intent;token 換到之後查帳號失敗不算登入失敗
    const P = { t: (k) => k, planLoginBusy: false, oauthPending: false, planLoginOut: false, hasToken: false, planErr: 1, setHint() {}, planPaint() {}, waitChanged() {}, trackFeature() {}, acctPaintAcct() {}, balLoad() {}, LANG: "zh", document: { querySelectorAll: () => [] }, args: null, fail: null, acctFail: false, window: { blave: {} } };
    P.oauthStart = async (...a) => { P.args = a; if (P.fail) throw new Error(P.fail); return {}; }; P.acctCheck = async () => { if (P.acctFail) throw new Error("NETWORK_DOWN"); };
    vm.createContext(P); vm.runInContext(cut(app, "planLogin").replace(/^async function planLogin/m, "var planLogin = async function"), P);
    const r1 = await P.planLogin(), tok1 = P.hasToken, args1 = JSON.stringify(P.args);
    P.acctFail = true; P.hasToken = false; const r2 = await P.planLogin(), tok2 = P.hasToken; P.acctFail = false;
    P.hasToken = false; P.fail = "Error invoking remote method 'start-oauth': Error: OAUTH_TIMEOUT"; const r3 = await P.planLogin(), tok3 = P.hasToken;
    P.fail = "boom"; const r4 = await P.planLogin();
    ok("planLogin 回 { ok, code }:成功 ok;查帳號失敗仍算登入成功;IPC 包過的錯抽出代號;認不得的 code null;失敗不設 hasToken;等待旗標都收", r1.ok === true && tok1 === true && r2.ok === true && tok2 === true && r3.ok === false && r3.code === "OAUTH_TIMEOUT" && tok3 === false && r4.ok === false && r4.code === null && !P.planLoginBusy && !P.oauthPending, JSON.stringify([r1, r2, r3, r4]));
    ok("planLogin 不改連線:oauthStart 只帶語言(沒有 blave intent)、整支沒有 saveConnection / cur =", args1 === '["zh"]' && !/saveConnection|\bcur = /.test(cut(app, "planLogin")), args1);
    const S = harness(); S.planLogin = async () => ({ ok: false, code: "X" }); const rs = await S.planSignIn(null); ok("planSignIn 把 planLogin 的結果往回傳;等待中再按(取消)回空", rs.code === "X");
    const main = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), store = fs.readFileSync(path.join(__dirname, "..", "shell", "connstore.js"), "utf8");
    ok("主行程:start-oauth 只有 intent === \"blave\" 才算為了 Blave AI;reseal 只動 kind === blave 的連結紀錄", /handle\("start-oauth", \(_e, lang, intent\) => startOAuth\(lang === "en" \? "en" : "zh", intent === "blave"\)\)/.test(main) && /reseal\(\) \{ if \(cached && cached\.kind === "blave"\)/.test(store)); }
  C = harness(); const p3 = C.planSignIn(null); C.resolve(); await p3;
  ok("沒有鈕(分享框的確認鈕)也能登入", C.calls === 1);

  /* 2b. 稽核 M1:設定外面開始的登入,關設定不取消;設定裡面開始的(設定 › 帳號與方案的 planLogin、公開連結 shlSignIn)照舊取消 */
  C = harness(); C.planSignIn(btn());
  const outFlag = C.planLoginOut; C.resolve();
  C = harness(); C.planSignIn(btn(), true);
  ok("planSignIn 從設定外面開始 → planLoginOut = true;帶 inSettings(公開連結)→ false", outFlag === true && C.planLoginOut === false);
  { const sc = cut(app, "setClose"), pl = cut(app, "planLogin");
    ok("setClose 只取消設定裡開始的登入:oauthPending 而且不是(planLoginBusy 且 planLoginOut);planLogin 收尾清掉 planLoginOut;公開連結帶 inSettings",
      /if \(oauthPending && !\(planLoginBusy && planLoginOut\)\) window\.blave\.cancelOAuth\(\);/.test(sc) && !/oauthPending \|\| planLoginBusy/.test(sc)
      && /planLoginBusy = oauthPending = planLoginOut = false;/.test(pl) && /await planSignIn\(b, true\)/.test(cut(shl, "shlSignIn")));
    // setClose 的判斷原式在純 node 跑:四種狀態
    const cond = /if \((oauthPending && !\(planLoginBusy && planLoginOut\))\)/.exec(sc)[1], dec = (o, b, out) => vm.runInNewContext(cond, { oauthPending: o, planLoginBusy: b, planLoginOut: out });
    ok("關設定:外面開始的 planSignIn 在等 → 不取消;設定裡的 planLogin 在等 → 取消;模型接入(blaveGo)在等 → 取消;沒在等 → 不叫",
      dec(true, true, true) === false && dec(true, true, false) === true && dec(true, false, false) === true && dec(false, false, false) === false); }
  /* 2c. 稽核 S1:等待中重畫的登入鈕直接畫成「取消等待」,按了取消同一次;planLogin 收尾把這些鈕換回原字 */
  { const G = { t: (k) => k, planLoginBusy: true }; vm.createContext(G); vm.runInContext(cut(app, "signInLabel"), G);
    const b9 = G.signInLabel(btn(), "cn.blave.btn"); G.planLoginBusy = false; const b10 = G.signInLabel(btn(), "cn.blave.btn");
    ok("signInLabel:等待中建的鈕字是取消等待、原字記在 data-signin;沒在等就是原字", b9.textContent === "oauth.cancel" && b9.dataset.signin === "cn.blave.btn" && b10.textContent === "cn.blave.btn");
    ok("planLogin 收尾把 data-signin 的鈕從取消等待換回原字;策略庫、歡迎頁的登入鈕用 signInLabel 建;資料卡沒登入那態等待中鈕字是取消等待",
      /querySelectorAll\("button\[data-signin\]"\)\.forEach\(\(x\) => \{ if \(x\.textContent === t\("oauth\.cancel"\)\) x\.textContent = x\.dataset\.signin; \}\);/.test(cut(app, "planLogin"))
      && /signInLabel\(libEl\("button", cls \|\| "btn-fill"\), label \|\| t\(key \|\| "cn\.blave\.btn"\)\)/.test(cut(lib, "libSignInBtn")) && /if \(signIn\) signInLabel\(b, txt\);/.test(cut(wel, "wdNote"))
      && /label: t\(planLoginBusy \? "oauth\.cancel" : key\)/.test(cut(app, "dataGateAction")) && /if \(!hasToken\) return signIn\("pv\.signin", "out"\);/.test(cut(app, "dataGateAction"))); }
  ok("公開連結的登入鈕也用 signInLabel 建(稽核 r2 S4);資料卡沒登入那態記 data-signin = pv.signin,等待中才長出來的也換得回原字(r2 S2)",
    /signInLabel\(libEl\("button", "btn-out"\), t\("cn\.blave\.btn"\)\)/.test(shl) && /if \(b1\) \{ if \(!ready && \(!hasToken \|\| card\._relogin \|\| authRevoked\(\)\)\) b1\.dataset\.signin = t\(hasToken \? "fault\.authBtn" : "pv\.signin"\); else delete b1\.dataset\.signin; \}/.test(cut(app, "dataCardSync")));
  C = harness(); b = btn(); b.textContent = "oauth.cancel"; b.dataset.signin = "cn.blave.btn"; C.planLoginBusy = true; C.resolve = () => { C.planLoginBusy = false; };
  C.planSignIn(b);
  ok("等待中重畫過、畫成取消等待的那顆:按了就是取消同一次", C.calls === 1 && C.planLoginBusy === false);

  /* 3. 各入口真的叫 planSignIn */
  const hit = [];
  const L = { t: (k) => k, hit, planLoginBusy: false, signInLabel: (b, label) => { b.dataset.signin = label; b.textContent = label; return b; }, planSignIn: (x) => hit.push(["signin", x]), setOpen: () => { hit.push(["setOpen"]); return Promise.resolve(); }, setCat: () => hit.push(["setCat"]), planOpen: () => hit.push(["planOpen"]),
    libEl: () => btn() };
  vm.createContext(L);
  vm.runInContext(cut(lib, "libSignInBtn") + "\nvar libTrack = () => {}, oauthGaveUp = () => true, libSync = () => {}, libCtaFocusNow = () => {}, libFocusFree = () => false, libCtaMain = () => null, libBag = () => ({ detail: 1 }), libEnv = () => 'local', libClearFail = () => {}, libAgainSync = () => {}, oauthPending = false, LIB = { dlFail: null, loading: false }, $ = () => ({ hidden: false });\n" + cut(lib, "libSignIn"), L);
  const lb = L.libSignInBtn(); lb.click();
  ok("策略庫詳情「登入 Blave」:直接 planSignIn(帶著自己這顆鈕)", hit.length === 1 && hit[0][0] === "signin" && hit[0][1] === lb, JSON.stringify(hit.map((h) => h[0])));

  hit.length = 0;
  const W = { t: (k) => k, planMo: () => false, signInLabel: (b, label) => { b.dataset.signin = label; b.textContent = label; return b; }, planSignIn: (x) => hit.push(["signin", x]), planOpen: () => hit.push(["planOpen"]), wdEl: () => btn() };
  vm.createContext(W);
  vm.runInContext(cut(wel, "wdNote"), W);
  const into = { kids: [], append(...a) { this.kids.push(...a); }, appendChild(a) { this.kids.push(a); return a; } };
  W.wdNote("out", { t: 14 }, into); into.kids[0].click();
  ok("歡迎頁沒登入那句(登入並綁卡):直接 planSignIn", hit.length === 1 && hit[0][0] === "signin");
  hit.length = 0; into.kids.length = 0;
  W.wdNote("none", { t: 14 }, into); W.wdNote("noplan", {}, into); into.kids.filter((k) => k.click).forEach((k) => k.click());
  ok("已登入那幾句(綁卡 / 看方案)照舊開帳號與方案", hit.length === 2 && hit.every((h) => h[0] === "planOpen"), JSON.stringify(hit));
  hit.length = 0; into.kids.length = 0; W.planMo = () => true; W.bindGo = (src) => hit.push(["bind", src]);
  W.wdNote("none", { t: 14 }, into); W.wdNote("noplan", {}, into); into.kids.filter((k) => k.click).forEach((k) => k.click());
  ok("方案制:沒綁卡那句直開綁卡頁(bind_welcome),沒方案那句照舊開帳號與方案", JSON.stringify(hit) === JSON.stringify([["bind", "bind_welcome"], ["planOpen"]]), JSON.stringify(hit));

  hit.length = 0;
  let box = null;
  const S = { t: (k) => k, planSignIn: (x) => hit.push(["signin", x]), setOpen: L.setOpen, setCat: L.setCat, confirmBox: (o) => { box = o; } };
  vm.createContext(S);
  vm.runInContext(cut(shr, "shrGateAsk"), S);
  S.shrGateAsk({}); box.onOk();
  ok("報告分享沒登入的確認框:主鈕直接 planSignIn,不開設定", hit.length === 1 && hit[0][0] === "signin");

  const loads = [];
  const SL = { hasToken: false, planSignIn: async () => { SL.hasToken = SL.next; }, shlLoad: () => loads.push(1), next: true };
  vm.createContext(SL);
  vm.runInContext(cut(shl, "shlSignIn").replace(/^async function shlSignIn/m, "var shlSignIn = async function"), SL);
  await SL.shlSignIn(btn());
  ok("設定 › 公開連結沒登入:原地登入,登入回來重抓清單", loads.length === 1);
  SL.hasToken = false; SL.next = false; await SL.shlSignIn(btn());
  ok("取消了(還是沒登入):不重抓", loads.length === 1);
  ok("公開連結的登入鈕接的是 shlSignIn", /SHL\.view === "fail" \? shlLoad : \(\) => shlSignIn\(b\)/.test(shl));

  /* 4. 資料卡:沒登入那一態是〔登入 Blave〕+ planSignIn;查不到狀態那一態照舊開帳號與方案 */
  hit.length = 0;
  const D = { t: (k) => k, hasToken: false, acct: null, planLoginBusy: false, dataCard: { b1: "B1" }, planVars: () => ({ t: 14, p: 0 }), pvPriced: (_k, v) => !!v.p, pvK: (k) => k, planState: () => "none",
    revoked: false, authRevoked: () => D.revoked, hasData: (s) => !!(s && s.data_access === "included"), dataAccessOf: (s) => s && s.data_access, trackFeature: (n) => hit.push(["track", n]),
    planSignIn: (x) => hit.push(["signin", x]), planOpen: () => hit.push(["planOpen"]) };
  vm.createContext(D);
  vm.runInContext(cut(app, "dataGateAction") + "\n" + app.match(/^const gateBtn = [^\n]*$/m)[0].replace(/^const /, "var ") + "\n" + cut(app, "dataCardState"), D);
  let st = D.dataCardState(); await st.on();
  ok("資料卡沒登入:鈕字 pv.signin、按了先記 login_data 再 planSignIn(帶資料卡那顆鈕)", st.label === "pv.signin" && JSON.stringify(hit) === JSON.stringify([["track", "login_data"], ["signin", "B1"]]), JSON.stringify([st.label, hit]));
  hit.length = 0; D.planLoginBusy = true; st = D.dataCardState(); await st.on(); D.planLoginBusy = false;
  ok("登入等待中:鈕字是取消等待、按了不記 login_data(是取消)", st.label === "oauth.cancel" && JSON.stringify(hit) === JSON.stringify([["signin", "B1"]]), JSON.stringify(hit));
  hit.length = 0; D.hasToken = true; st = D.dataCardState(); st.on();
  ok("資料卡已登入但狀態查不到:照舊〔帳號與方案〕開設定", st.label === "pv.e.btn" && hit.length === 1 && hit[0][0] === "planOpen", JSON.stringify([st.label, hit]));
  // spec login-upgrade-buttons-0150 §1.2:登入失效(token 被撤)或這一輪 ERR005 → 同一張卡、句子換、主鈕〔重新登入 Blave〕、沒有第二顆
  hit.length = 0; D.revoked = true; st = D.dataCardState(); await st.on(); D.revoked = false;
  ok("登入失效:pv.e.relogin + fault.authBtn、planSignIn,沒有第二顆", st.text === "pv.e.relogin" && st.label === "fault.authBtn" && !st.second && JSON.stringify(hit) === JSON.stringify([["track", "login_data"], ["signin", "B1"]]), JSON.stringify([st, hit]));
  hit.length = 0; D.acct = { data_access: "included" }; D.dataCard = { b1: "B1", _relogin: true }; st = D.dataCardState();
  ok("ERR005 那張(_relogin):account_status 說有資料也照樣是重新登入那態", st.text === "pv.e.relogin" && st.label === "fault.authBtn", JSON.stringify(st));
  D.acct = null; D.dataCard = { b1: "B1" };

  /* 5. 等待中重開授權頁(0.1.67 W3)與歡迎卡直走登入(W1) */
  { const A = { t: (k) => k, feat: [], answer: true, oauthPending: false, planLoginBusy: false, cur: null, window: { blave: { reopenOAuth: async () => { if (A.answer === "throw") throw new Error("x"); return A.answer; } } }, trackFeature: (n) => A.feat.push(n), libTrack: (n) => A.feat.push(n), document: { activeElement: null }, nodes: {} };
    const el = (o) => { const n = Object.assign({ hidden: false, focused: 0, focus() { A.document.activeElement = n; n.focused++; } }, o); return n; };
    A.nodes["btn-blave-again"] = el({ hidden: true }); A.nodes["btn-blave"] = el({});
    const mkBox = () => { const box = { kids: [], querySelector: (q) => box.kids.find((k) => (q === ".lib-again" ? /lib-again/.test(k.cls) : !!k.signin)) || null };
      box.put = (o) => { const n = el(Object.assign({ cls: "" }, o)); n.after = (x) => box.kids.splice(box.kids.indexOf(n) + 1, 0, x); box.kids.push(n); return n; }; return box; };
    A.box = mkBox();
    A.$ = (id) => (id === "lib-cta" ? A.box : A.nodes[id]);
    A.libEl = (tag, cls, text) => { const n = el({ cls, textContent: text, addEventListener(_, f) { n.click = f; }, remove() { A.box.kids.splice(A.box.kids.indexOf(n), 1); } }); return n; };
    vm.createContext(A);
    vm.runInContext(["oauthAgain", "cnAgain", "againPaint"].map((n) => cut(app, n)).join("\n") + "\n" + ["libAgain", "libAgainSync"].map((n) => cut(lib, n)).join("\n"), A);
    const got = []; for (const a of [true, false, undefined, "throw"]) { A.answer = a; A.feat.length = 0; await A.cnAgain(); await A.libAgain(); got.push(A.feat.join("+")); }
    ok("重開成功才記(連結畫面 login_cn_again、策略詳情 login_lib_again);主行程說沒在等或丟例外都不記、不報錯", JSON.stringify(got) === JSON.stringify(["login_cn_again+login_lib_again", "", "", ""]), JSON.stringify(got));
    const main = A.box.put({ signin: true, textContent: "oauth.cancel" });
    A.againPaint(); const s0 = [A.nodes["btn-blave-again"].hidden, A.box.kids.length];
    A.oauthPending = A.planLoginBusy = true; A.againPaint(); A.againPaint(); const s1 = [A.nodes["btn-blave-again"].hidden, A.box.kids.map((k) => k.textContent).join()];
    A.box.kids[1].focus(); A.oauthPending = A.planLoginBusy = false; A.againPaint(); const s2 = [A.nodes["btn-blave-again"].hidden, A.box.kids.length, A.document.activeElement === main];
    A.oauthPending = true; A.againPaint(); const s3 = [A.nodes["btn-blave-again"].hidden, A.box.kids.length]; A.nodes["btn-blave-again"].focus(); A.oauthPending = false; A.againPaint();
    ok("跟著等待旗標:沒在等不出;等待中各一顆(重畫不重複);結束收掉、焦點在它身上就還主鈕;連結畫面那條登入(只有 oauthPending)不影響策略詳情",
      JSON.stringify([s0, s1, s2, s3]) === JSON.stringify([[true, 1], [false, "oauth.cancel,oauth.again"], [true, 1, true], [false, 1]]) && A.document.activeElement === A.nodes["btn-blave"], JSON.stringify([s0, s1, s2, s3]));
    A.box = mkBox(); A.box.put({ signin: true, textContent: "lib.bb.loginInstall" }); A.planLoginBusy = true; A.libAgainSync(); const twin = A.box.kids.length;
    A.box.kids[0].textContent = "oauth.cancel"; A.libAgainSync(); const own = A.box.kids.map((k) => k.cls).join();
    ok("主鈕還寫著登入(側欄開始的登入在等):它自己就是重開,不另放一顆;換成取消等待才放(hit44)", twin === 1 && own === ",btn-quiet hit44 lib-again", JSON.stringify([twin, own]));
    ok("自己按的登入:planSignIn 換完鈕字才補那一顆(waitChanged 那次鈕字還是登入)", /const p = planSignIn\(b\);\n  libAgainSync\(\);[^\n]*\n  const r = await p;/.test(cut(lib, "libSignIn")));
    A.box = mkBox(); A.planLoginBusy = true; A.libAgainSync();
    ok("詳情主鈕不是登入鈕(已登入、打開這支):等待中也不出", A.box.kids.length === 0);
    ok("接線:acctPaintAcct 叫 againPaint(waitChanged 經過它)、libPaintCta 重畫完補一次;側欄膠囊走同一支 oauthAgain", /\n  againPaint\(\);/.test(cut(app, "acctPaintAcct")) && /\n  libAgainSync\(\);/.test(cut(lib, "libPaintCta")) && /if \(await oauthAgain\(\)\) \{ trackFeature\("login_side_again"\); return; \}/.test(cut(app, "sideCvClick"))); }
  { // 從瀏覽器切回來會重偵測、重畫連結畫面的 Blave 鈕:等待中要維持「取消等待」,不然按下去是取消、字卻寫著先試
    const P = { t: (k) => k, hasToken: false, cur: null, localReady: false, oauthPending: true, conn: { hidden: false }, b: { dataset: {} }, acctPaintAcct() {}, mdlPaint() {}, cnFreePaint() {}, cnFreeMode: () => true,
      document: { querySelector: () => ({ classList: { toggle() {} }, setAttribute() {}, removeAttribute() {} }) } };
    P.$ = (id) => (id === "btn-blave" ? P.b : id === "view-connect" ? P.conn : {});
    vm.createContext(P); vm.runInContext(cut(app, "paintBlaveBtn"), P);
    const look = () => { P.paintBlaveBtn(); return P.b.textContent + ":" + P.b.dataset.mode; };
    const w1 = look(); P.oauthPending = false; const w0 = look(); P.oauthPending = true; P.conn.hidden = true; const w2 = look();
    ok("paintBlaveBtn:連結畫面上等待中重畫 = 取消等待、mode cancel;沒在等、或在設定裡等的照舊", w1 === "oauth.cancel:cancel" && w0 === "cn.blave.try:try" && w2 === "cn.blave.try:try", JSON.stringify([w1, w0, w2])); }
  { const W2 = { hits: [], planLoginBusy: false, oauthPending: false, env: "local", detail: null, state: "signedOut", hiddenLib: true, btn: {}, libSignIn: (b, go, direct, from) => W2.hits.push([b === W2.btn, go, direct, from].join(":")), t: (k) => k, srSay: (x) => W2.hits.push("say:" + x) };
    Object.assign(W2, { libEnv: () => W2.env, libBag: () => ({ detail: W2.detail }), libCtaOf: () => ({ state: W2.state }), wcDetail: async (s) => { W2.hits.push("detail"); W2.hiddenLib = false; W2.detail = W2.land === undefined ? s.id : W2.land; if (W2.onDetail) W2.onDetail(); },
      $: (id) => (id === "lib" ? { hidden: W2.hiddenLib } : { querySelector: () => W2.btn }) });
    vm.createContext(W2); vm.runInContext(cut(wel, "wcSignIn"), W2);
    const go = async (o) => { const keep = Object.assign({}, { planLoginBusy: false, oauthPending: false, env: "local", state: "signedOut", land: undefined, onDetail: null }, o); Object.assign(W2, keep, { hits: W2.hits }); W2.hits.length = 0; await W2.wcSignIn({ id: 7 }); return W2.hits.join(); };
    const base = await go({}), busy = await go({ planLoginBusy: true, oauthPending: true }), other = await go({ oauthPending: true }), moved = await go({ land: 8 }), cloud = await go({ env: "cloud" }), late = await go({ onDetail: () => { W2.state = "free"; } });
    ok("歡迎卡沒登入:切到詳情後直接按登入鈕、念給讀屏(oauth.opened);別的登入在等(那顆可能是取消)、已經換到別支、雲端視角、切過去那一刻已登入,都只停在詳情",
      base === "detail,true:true::welcome,say:oauth.opened" && [busy, other, moved, cloud, late].every((x) => x === "detail"), JSON.stringify([base, busy, other, moved, cloud, late])); }
  ok("cn_shown:連結畫面開始偵測(不是回前景那次)就記;等 Blave 登入中的回前景重偵測不清掉「已在瀏覽器開啟」", /if \(!quiet && !\$\("view-connect"\)\.hidden\) trackFeature\("cn_shown"\);/.test(cut(app, "detectRun")) && /if \(quiet && !loginPending && !oauthPending\) setHint\(null\);/.test(cut(app, "detectRun")));
  { // 按〔重新偵測〕(非 quiet)也不清等待句;沒在等照清
    const run = async (pending, quiet) => { const D2 = { hints: 0, detectAt: 0, oauthPending: pending, loginPending: null, lastDetect: null, localReady: true, PKG: { auto: null, snap: null }, AK: null, document: { activeElement: null }, $: () => ({ hidden: true }), detectingRows() {}, setHint() { D2.hints++; }, paintRows() {}, trackFeature() {}, trackEvent() {}, Date, window: { blave: { detectAgents: async () => ({ claude: {}, codex: {} }) } } };
      vm.createContext(D2); vm.runInContext(cut(app, "detectRun"), D2); await D2.detectRun(quiet); return D2.hints; };
    const got = [await run(true, false), await run(false, false), await run(true, true), await run(false, true)];
    ok("重新偵測:等 Blave 登入中不清「已在瀏覽器開啟」(按鈕與回前景都是);沒在等照清;登入成功進門前自己清(oauthPending 到 finally 才放),「手機對話已關」那句留著", got.join() === "0,1,0,1" && /if \(!\(lr && lr\.phoneOff\)\) setHint\(null\);[^\n]*\n    enterWorkspace\("blave", \{\}\);\n  \} catch/.test(cut(app, "blaveGoNow")), got.join()); }
  { // B1:等待中本機變成可用、換了語言,取消後照現況重畫,不是還原開始那一刻的字;設定那顆照舊還原
    const run = async (own) => { const G1 = { lang: "zh", LANG: "zh", hasToken: false, cur: null, localReady: false, oauthPending: false, feat: [], conn: { hidden: false }, b: { dataset: { mode: "try" }, textContent: "zh:cn.blave.try", isConnected: true, focus() {} }, reject: null,
        t: (k) => G1.lang + ":" + k, document: { activeElement: null, querySelector: () => ({ classList: { toggle() {} }, setAttribute() {}, removeAttribute() {} }) }, connectLock() {}, setHint() {}, waitChanged() {}, trackFeature() {}, trackEvent() {}, mktStart() {}, mktBack: () => false, oauthGaveUp: () => true, acctPaintAcct() {}, mdlPaint() {}, cnFreePaint() {}, cnFreeMode: () => !G1.localReady, enterWorkspace() {},
        window: { blave: { hasBlaveToken: async () => false } }, oauthStart: () => new Promise((_, no) => { G1.reject = no; }) };
      G1.other = { dataset: { mode: "m" }, textContent: "orig", isConnected: true, focus() {} };
      G1.$ = (id) => (id === "btn-blave" ? G1.b : id === "view-connect" ? G1.conn : {});
      vm.createContext(G1); vm.runInContext(cut(app, "paintBlaveBtn") + "\n" + cut(app, "blaveGoNow"), G1);
      const p = G1.blaveGoNow(own ? G1.b : G1.other); await new Promise((r) => setTimeout(r, 0));
      const mid = (own ? G1.b : G1.other).textContent; G1.localReady = true; G1.lang = "en"; G1.reject(new Error("OAUTH_CANCELLED")); await p;
      return own ? [mid, G1.b.textContent, G1.b.dataset.mode, G1.b.className].join("|") : [mid, G1.other.textContent, G1.other.dataset.mode].join("|"); };
    const a = await run(true), b2 = await run(false);
    ok("等待結束:連結畫面那顆照現況(本機可用 → 用 Blave AI、描邊、mode use、當下語言);設定那顆還原原字", a === "zh:oauth.cancel|en:cn.blave.use|use|btn-out" && b2 === "zh:oauth.cancel|orig|m", JSON.stringify([a, b2])); }
  { // 詳情重畫:焦點在〔重開授權頁〕上就還給它,不落到〔取消等待〕(再按 Enter 會把登入取消)
    const pc = cut(lib, "libPaintCta");
    ok("libPaintCta 重畫:重開鈕的焦點還給重開鈕", /hadAgain = hadFocus && document\.activeElement\.classList\.contains\("lib-again"\)/.test(pc) && pc.indexOf("libAgainSync();") < pc.indexOf('(hadAgain && box.querySelector(".lib-again"))') && /const b = \(hadAgain && box\.querySelector\("\.lib-again"\)\) \|\| box\.querySelector\("button:not\(:disabled\)"\); if \(b\) b\.focus\(\);/.test(pc)); }
  { const strs = {}; vm.runInNewContext(read("strings.js") + "\nthis.S = STRINGS;", strs);
    ok("字與樣式:oauth.opened 縮成一句(zh／en)、第二步兩顆文字鈕之間 16(gap 8 ＋ margin 8)", strs.S.zh["oauth.opened"] === "已在瀏覽器開啟授權頁" && strs.S.en["oauth.opened"] === "Authorization page opened in your browser" && /\.cn-wait \.btn-quiet \+ \.btn-quiet \{ margin-left: var\(--space-8\); \}/.test(read("app.css")) && /\.cn-wait \{ display: flex; align-items: center; gap: var\(--space-8\);/.test(read("app.css"))); }

  console.log(red ? "\n" + red + " 紅" : "\nALL PASS");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + e.stack); process.exit(1); });
process.on("beforeExit", () => { console.log("FAIL  非同步測試沒有跑到結尾"); process.exit(1); });
