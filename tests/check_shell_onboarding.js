// 首頁(shell/renderer/welcome.js #wf + trade.js 連接框)。0.2.4 起入門步驟清單(#wc,spec agent-onboarding-e-f)對所有人拿掉(spec first-run-one-answer-2026-12-16 §3)。
//   ① 入門步驟與歡迎頁策略卡拿掉:畫面節點、程式、樣式、字串、送出點都不在;設定〔重看〕、市場題、④ 早就拿掉的也還是不在
//   ② 首頁原文接假 DOM 跑:onbData × onbPaint 真值表(回測過、狀態讀到、沒存金額、沒有草稿才出〔加到策略組合〕)、雲端藏資料清單、指紋、
//      〔加到策略組合〕記 wf_po_add 走 poPick(到策略組合頁、開框、不替用戶勾;框開之前重讀這台電腦的清單)、雲端停機／過時那一行
//   ③ 連接框(0.1.52 案一)cxModalOpen／cxVenueField 原文接假 DOM 跑:不預選、綁模擬不鎖、統一照舊、每次打開記 cx_open;
//      期貨磚(Mac 不出)、建金鑰網址、權限句、被拒時帶 IP 的純邏輯
//   ④ 主行程 welcome-prefs 的清洗(原文接暫存檔跑):形狀不對當沒設、只動有帶的鍵(0.2.4 起外殼不讀,舊值留著)
// 跑法:node tests/check_shell_onboarding.js(不起 Electron)
const fs = require("fs"), path = require("path"), vm = require("vm"), os = require("os");
const R = path.join(__dirname, "..", "shell", "renderer");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 800))); if (!c) red++; };
const read = (f) => fs.readFileSync(f, "utf8");
const cutFn = (s, name) => { const i = s.indexOf("function " + name + "("); if (i < 0) throw new Error("no " + name); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } throw new Error("unbalanced " + name); };
const src = read(path.join(R, "welcome.js")), trade = read(path.join(R, "trade.js")), mainSrc = read(path.join(__dirname, "..", "shell", "main.js"));
const noCmt = (x) => x.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "");

// ── ① 入門步驟與歡迎頁策略卡拿掉 ──
{ const html = read(path.join(R, "index.html")), app = read(path.join(R, "app.js")), css = read(path.join(R, "welcome.css")) + read(path.join(R, "app.css")), lib = read(path.join(R, "library.js"));
  const S0 = new Function(read(path.join(R, "strings.js")) + "\nreturn STRINGS;")();
  const all = fs.readdirSync(R).filter((n) => /\.js$/.test(n)).map((n) => noCmt(read(path.join(R, n)))).join("\n");
  ok("① #wc 與裡面的步驟、①的卡、①②的籤、③的鈕、原因句都不在 index.html",
    !/id="(wc|wc-alert|onb-steps|onb-h[123]|onb-b[123]|onb-po|onb-lib|onb-wait|wc-cards|chat-idea|chat-ns)"/.test(html) && !/class="(wc-inner|wc-mark|onb-[a-z]+)"/.test(html));
  ok("① welcome.js 沒有入門步驟與策略卡的程式(onbSteps／onbPhase／onbEval／onbHead／onbToggle／onbSave／ONB_FLAG／wcCard／wcSkel／wcSince／wcUse／wcSignIn／wcDetail／wcBusySync),也不讀入門偏好(welcomePrefs)",
    !/onbSteps|onbPhase|onbEval|onbHead|onbToggle|onbSave|ONB_FLAG|\bONB\b|wcCard|wcSkel|wcSince|wcUse|wcSignIn|wcDetail|wcBusySync|welcomePrefs|ONB_WAIT_MS/.test(noCmt(src)));
  ok("① renderer 沒有人再叫那些函式或掛那些 id(wcBusySync／wcReco／chat-idea／chat-ns／ONB.v),library.js 的 from: \"welcome\" 接續一起拿掉(libAsk 只剩兩個參數、libSignIn 不帶 from、沒有 LIB.loginFrom)",
    !/\bwcBusySync\b|\bwcReco\b|"chat-idea"|"chat-ns"|ONB\.v|onbV\b/.test(all) && /^function libAsk\(s, opener\) \{/m.test(lib) && /^async function libSignIn\(b, go, direct\) \{/m.test(lib) && !/loginFrom|from: "welcome"|o\.from/.test(noCmt(lib)));
  ok("① 送出點停掉:onb_done／onb_reopen／onb_go_po(各自 _cloud)與 wcard_* 在 renderer 沒有任何 trackFeature／libTrack(api 白名單照留,舊外殼還在送)",
    !/"(onb_done|onb_reopen|onb_go_po)(_cloud)?"|"wcard_/.test(all));
  ok("① 樣式:.wc-inner／.wc-mark／.onb-*／.wc-card／.wc-stat／.wc-since／.wc-cards／骨架 .skt 都沒有規則(.ln-arrow 留給停機那一行)",
    !/\.wc-inner|\.wc-mark\b|\.onb-|\.wc-card|\.wc-stat|\.wc-since|\.wc-cards|\.skt\b|is-skel/.test(noCmt(css)) && /\.ln-arrow \{/.test(css));
  ok("① 字串:onb.s1–s3、onb.doneSr、onb.wait、set.onb 兩語都拿掉;〔加到策略組合〕用現成的 po.add(Add to Portfolio／加到策略組合)",
    ["onb.s1", "onb.s2", "onb.s3", "onb.doneSr", "onb.wait", "set.onb"].every((k) => !(k in S0.zh) && !(k in S0.en)) && S0.en["po.add"] === "Add to Portfolio" && S0.zh["po.add"] === "加到策略組合");
  ok("① 設定 › 一般「入門步驟〔重看〕」整列拿掉:#set-onb、app.js 點擊處理、onbReplay、onb_replay 送出點、set.onb.replay 字串都不在",
    !/id="set-onb"|set\.onb\.replay/.test(html) && !/set-onb|onbReplay|onb_replay/.test(app) && !/onbReplay|ONB\.replay|onb_replay/.test(noCmt(src))
    && !/set\.onb\.replay/.test(read(path.join(R, "strings.js"))));
  ok("① 不分市場(0.1.29 起):沒有市場題、沒有④(onbMkt／onbChoice／prefs.mkt／onb_mkt_*／onb_done_tw 都不在);主行程偏好不讀不寫 mkt",
    !/onbMkt|onbChoice|onbIdeaMkt|onbApplyMkt|ONB_MKT|prefs\.mkt|onb_mkt|onb_done_tw|onb_done_trade|onb_go_paper|onb_go_trade|onbCx|ONB\.target/.test(noCmt(src))
    && !/id="onb-mkt"|id="onb-h4"|id="onb-bt"|id="onb-paper"|id="onb-real"|id="onb-tr"|id="onb-futmac"/.test(html)
    && !/onbIdeaMkt/.test(lib) && !/mkt/.test(cutFn(mainSrc, "onbPrefsGet") + cutFn(mainSrc, "onbPrefsSet"))); }

// ── ② 首頁 ──
{ const html = read(path.join(R, "index.html")), css = read(path.join(R, "welcome.css"));
  const wf = html.slice(html.indexOf('id="wf"'), html.indexOf("</section>", html.indexOf('id="wf"')));
  const S0 = new Function(read(path.join(R, "strings.js")) + "\nreturn STRINGS;")();
  ok("② #main-empty 裡只有 #wf(預設 hidden):記號 → .fin-grp(停機那一行 → 籤列:實心〔加到策略組合〕#wf-po(po.add、預設 hidden)、找靈感、畫線回測、新增策略 → 資料摺疊 #wl-fold → #wl)",
    /<div class="main-empty" id="main-empty">\s*(<!--[^]*?-->\s*)?<div class="wc-fin" id="wf" hidden>/.test(html)
    && /<button class="btn-fill" id="wf-po" type="button" data-i18n="po\.add" hidden><\/button>/.test(wf)
    && ['class="wc-fin-mark"', 'class="fin-grp"', 'id="wf-alert"', 'id="wf-po"', 'id="wf-idea"', 'id="wf-draw"', 'id="wf-ns"', 'id="wl-fold"', 'id="wl"', 'id="wl-seg"', 'id="wl-all"'].every((x, i, a) => wf.includes(x) && (i === 0 || wf.indexOf(a[i - 1]) < wf.indexOf(x)))
    && wf.indexOf('class="wc-fin-acts"') < wf.indexOf('id="wf-po"') && wf.indexOf('id="wl"') < wf.lastIndexOf("</div>"));
  ok("② 「都設好了」那一行整個拿掉(Wei):畫面節點、畫面碼、樣式、兩語字串都沒有", !html.includes("onb-fin") && !/onb-fin|V\.fin|"fin"/.test(src) && !/onb-fin/.test(css) && !("onb.fin" in S0.zh) && !("onb.fin" in S0.en));
  ok("② .fin-grp 置中(間距 8);資料摺疊鈕跟籤同一條中線、展開的清單寬照中欄、最寬 760(cqw = .main-empty 內容寬)",
    /\.fin-grp \{ display: flex; flex-direction: column; align-items: center; gap: var\(--space-8\); \}/.test(css)
    && /\.fin-grp \.wl-fold \{ align-self: center; \}/.test(css) && /\.fin-grp \.wl \{ width: min\(760px, 100cqw\); \}/.test(css) && /\.main-empty \{ container-type: inline-size; \}/.test(css)); }
// 籤列放不下時最後一顆不單獨掉一行(設計師 12-28):行內排版 + balance;flex 沒有 balance,改回去就紅
{ const css = noCmt(read(path.join(R, "welcome.css"))), box = (/\.wc-fin-acts \{([^}]*)\}/.exec(css) || [])[1] || "", kid = (/\.wc-fin-acts > button \{([^}]*)\}/.exec(css) || [])[1] || "";
  ok("② 籤列換行平均分(text-wrap: balance、不是 flex),間距由鈕自己的 margin 出,字級 0 不留空白", /text-wrap: balance/.test(box) && /text-align: center/.test(box) && /font-size: 0/.test(box) && !/flex/.test(box) && /margin: var\(--space-4\)/.test(kid) && /vertical-align: top/.test(kid), box + "|" + kid); }
// onbData × onbPaint 原文接假 DOM:真值表、雲端、指紋
let mkHome;
{ const el = (id) => ({ id, hidden: true, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; } });
  const mk = (o) => {
    const els = {}; ["wf", "wf-po", "wf-draw", "wl-fold", "wl"].forEach((id) => { els[id] = el(id); }); els["wl-fold"].hidden = false;
    const log = [];
    const C = { $: (id) => els[id], LANG: "zh", JSON, Object, Number, WC: { shown: o.shown !== false, key: null }, ENVNOW: "local", onbEnv: () => C.ENVNOW, wcPaint: () => log.push("wcPaint"), wlPin: (on) => log.push("pin:" + on),
      RP: { list: [{ name: "a", hasBacktest: !!o.bt }] }, trExecState: () => "idle", trWith: (L, f) => f(), trStored: () => C.STORED, trZDraft: () => !!o.draft, STORED: o.stored || {},
      TR_BAGS: { local: { st: o.known === false ? { report: null } : { report: {} } }, cloud: { st: { report: {} }, list: [{ name: "c", hasBacktest: !!o.cbt }], listLoaded: o.cloaded !== false } } };
    vm.createContext(C); vm.runInContext(cutFn(src, "onbData") + "\n" + cutFn(src, "onbPaint"), C);
    return { C, els, log };
  }; mkHome = mk;
  const show = (o) => { const x = mk(o); x.C.onbPaint(); return x.els.wf.hidden ? "wf-hidden" : x.els["wf-po"].hidden ? "off" : "on"; };
  const T = { base: show({ bt: true }), noBt: show({ bt: false }), notKnown: show({ bt: true, known: false }), funded: show({ bt: true, stored: { a: 5 } }),
    zero: show({ bt: true, stored: { a: 0 } }), draft: show({ bt: true, draft: true }), notShown: show({ bt: true, shown: false }) };
  ok("② 〔加到策略組合〕只在 回測過 × 狀態檔讀到 × 沒有一支金額 > 0 × 沒有勾了沒存／存了全 0 時出;其餘收起;首頁在第一次清單讀完(WC.shown)前不出",
    JSON.stringify(T) === JSON.stringify({ base: "on", noBt: "off", notKnown: "off", funded: "off", zero: "off", draft: "off", notShown: "wf-hidden" }), JSON.stringify(T));
  { const x = mk({ bt: false, cbt: true }); x.C.ENVNOW = "cloud"; x.C.onbPaint(); const a = x.els["wf-po"].hidden;
    const y = mk({ bt: true, cbt: true, cloaded: false }); y.C.ENVNOW = "cloud"; y.C.onbPaint();
    ok("② 雲端視角看雲端那一份(本機沒回測、雲端回測過 → 出);雲端清單還沒載入不下結論(不出)", a === false && y.els["wf-po"].hidden === true, JSON.stringify([a, y.els["wf-po"].hidden])); }
  { const x = mk({ bt: true }), f = x.els["wl-fold"], w = x.els.wl, seen = [], pins = () => x.log.filter((l) => /^pin/.test(l)).join();
    const snap = (tag) => seen.push([tag, f.hidden, w.hidden, f.attrs["aria-expanded"] || null].join());
    w.hidden = false; f.attrs["aria-expanded"] = "true"; x.C.onbPaint(); snap("local-open");
    x.C.ENVNOW = "cloud"; x.C.onbPaint(); snap("cloud"); const pinCloud = pins();
    x.C.ENVNOW = "local"; x.C.onbPaint(); snap("local");
    ok("② 雲端視角不出「可以回測的資料」(雲端主機含資料,免費 vs Blave 兩欄會講錯事實):#wl-fold 收掉、#wl 收起、aria-expanded false;本機照舊(展開著的不被收);切回本機 #wl-fold 再出現",
      JSON.stringify(seen) === JSON.stringify(["local-open,false,false,true", "cloud,true,true,false", "local,false,true,false"]) && pinCloud === "pin:false", JSON.stringify([seen, pinCloud])); }
  { const x = mk({ bt: true }); x.C.onbPaint(); x.els["wf-po"].hidden = "untouched"; x.C.onbPaint(); const same = x.els["wf-po"].hidden;
    x.C.STORED = { a: 5 }; x.C.onbPaint(); const flip = x.els["wf-po"].hidden;
    ok("② 指紋沒變第二次不碰 DOM(trPoll 每輪都叫);加過了(金額 > 0)指紋變、那顆收起;每一輪都先叫 wcPaint(在指紋 return 之前:切視角、雲端停機也要跟)",
      same === "untouched" && flip === true && x.log.length === 3 && cutFn(src, "onbPaint").indexOf("wcPaint();") < cutFn(src, "onbPaint").indexOf("if (key === WC.key) return;"), JSON.stringify([same, flip, x.log])); }
  { const line = /^\$\("wf-po"\)\.addEventListener\("click", [^\n]*\n/m.exec(src), log = [];
    const C = { $: (id) => ({ addEventListener(e, f) { C.fire = f; } }), trackFeature: (n) => log.push("track:" + n), poPick: (...a) => log.push("poPick:" + a.length) };
    vm.createContext(C); if (line) vm.runInContext(line[0], C); if (C.fire) C.fire();
    ok("② 〔加到策略組合〕按下:記 wf_po_add、走 poPick 不帶參數(到策略組合頁開選擇策略框,不替用戶勾、不經 poAdd)", !!line && log.join() === "track:wf_po_add,poPick:0" && !/poAdd\(/.test(src), log.join()); } }
// 〔畫線回測〕:跟左下選單〔TradingView〕同一個條件,條件變了那一輪就跟著;按下記 wf_tv_open、開圖表
{ const seen = [], x = mkHome({ bt: true }), at = (can, env) => { x.C.CAN = can; x.C.ENVNOW = env || "local"; x.C.onbPaint(); seen.push(x.els["wf-draw"].hidden); };
  x.C.tdCan = () => x.C.CAN && x.C.ENVNOW === "local"; at(true); at(false); at(true); at(true, "cloud"); at(true);
  const y = mkHome({ bt: true }); y.C.onbPaint();
  ok("② 〔畫線回測〕:入口開著、在這台電腦才出;設定關掉、切到雲端就收,切回來再出;tv-draw.js 還沒載入不出", JSON.stringify(seen) === "[false,true,false,true,false]" && y.els["wf-draw"].hidden === true, JSON.stringify(seen));
  const line = /^\$\("wf-draw"\)\.addEventListener\("click", [^\n]*\n/m.exec(src), log = [], C = { $: () => ({ addEventListener(e, f) { C.fire = f; } }), trackFeature: (n) => log.push("track:" + n), tdOpen: (...a) => log.push("tdOpen:" + a.length) };
  vm.createContext(C); if (line) vm.runInContext(line[0], C); if (C.fire) C.fire();
  const S0 = new Function(read(path.join(R, "strings.js")) + "\nreturn STRINGS;")(), pine = read(path.join(R, "pine-install.js"));
  ok("② 〔畫線回測〕按下:記 wf_tv_open、直接開圖表;外框鈕、兩語字串;設定裡切內建瀏覽器後重畫首頁", log.join() === "track:wf_tv_open,tdOpen:0" && /<button class="wc-chip" id="wf-draw" type="button" data-i18n="wf\.draw" hidden><\/button>/.test(read(path.join(R, "index.html")))
    && S0.zh["wf.draw"] === "畫線回測" && !!S0.en["wf.draw"] && /onbPaint\(\)/.test(cutFn(pine, "tvPrefs")), log.join()); }
// 雲端停機／過時那一行(wcAlert 只畫 #wf-alert)與 wcPaint
{ const seen = [];
  const mkEl = (tag, cls, txt) => ({ tag, className: cls || "", kids: [], attrs: {}, text: txt == null ? "" : String(txt), on: {}, append(...x) { this.kids.push(...x); }, appendChild(x) { this.kids.push(x); return x; }, setAttribute(k, v) { this.attrs[k] = v; }, addEventListener(k, f) { this.on[k] = f; } });
  const box = () => { const b = mkEl("p", "wc-alert"); b.hidden = true; Object.defineProperty(b, "textContent", { set() { b.kids = []; } }); b.classList = { toggle(c, on) { b.calm = !!on; } }; return b; }, A = box(), asked = [];
  const C2 = { $: (id) => { asked.push(id); return id === "wf-alert" ? A : null; }, t: (k) => k, LANG: "zh", WC: {}, wdEl: mkEl, trackFeature: (n) => seen.push(n), trOpen: () => seen.push("trOpen") }; vm.createContext(C2); vm.runInContext(cutFn(src, "wcAlert"), C2);
  const flat = (n) => n.kids.map((k) => (k.kids && k.kids.length ? flat(k) : k.text || k)).join("|");
  C2.wcAlert("stopped");
  ok("② 停機:#wf-alert 一行,句子＋到自動下單;只查 #wf-alert(#wc-alert 不在了)", !A.hidden && !A.calm && flat(A).includes("wc.stopped|wc.goTrade") && asked.join() === "wf-alert", flat(A) + " " + asked.join());
  A.kids.find((k) => k.className === "ln-arrow").on.click();
  ok("② 停機的箭頭開自動下單頁、記 wc_stopped_go", seen.join() === "wc_stopped_go,trOpen", seen.join());
  C2.wcAlert("stale");
  ok("② 過時:灰記號、沿用 tr.cloud.unknown、沒有鈕", A.calm === true && flat(A).includes("tr.cloud.unknown") && !A.kids.some((k) => k.className === "ln-arrow"), flat(A));
  C2.wcAlert("live"); const a1 = A.hidden; C2.wcAlert(null);
  ok("② 恢復(live)或本機(null):那一行收掉", a1 && A.hidden);
  const calls = [], W = { WC: { shown: false }, frSync: () => calls.push("fr"), wcAlert: (c) => calls.push("alert:" + c), onbEnv: () => W.E, libCloud: () => "stopped", E: "local" };
  vm.createContext(W); vm.runInContext(cutFn(src, "wcPaint"), W);
  W.wcPaint(); W.WC.shown = true; W.wcPaint(); W.E = "cloud"; W.wcPaint();
  ok("② wcPaint:每次都叫首開卡 frSync;首頁出來之後才畫停機那一行,本機給 null、雲端給 libCloud()", calls.join() === "fr,fr,alert:null,fr,alert:stopped", calls.join()); }
// 展開資料清單不讓首頁跳(設計稽核 home-wc-removal 必修 1):wlPin 原文接假 DOM、摺疊鈕與縮放的接線;必修 2:分段鈕在首頁裡靠左
{ const wf = { style: { marginTop: "", marginBottom: "" }, getBoundingClientRect: () => ({ top: 342 }) }, me = { scrollTop: 30, getBoundingClientRect: () => ({ top: 100 }) };
  const C = { $: (id) => (id === "wf" ? wf : me), getComputedStyle: () => ({ paddingTop: "24px" }), parseFloat, Math };
  vm.createContext(C); vm.runInContext(cutFn(src, "wlPin"), C);
  C.wlPin(true); const on = [wf.style.marginTop, wf.style.marginBottom].join(); C.wlPin(false); const off = [wf.style.marginTop, wf.style.marginBottom].join();
  const fold = /^\$\("wl-fold"\)\.addEventListener\("click", \(\) => \{\n[\s\S]*?\n\}\);/m.exec(src), css = read(path.join(R, "welcome.css"));
  ok("② 展開清單:#wf 上緣釘在展開前的位置(相對中欄內容,算進已捲的距離)、下緣 auto 讓清單往下長;收合放掉回到置中;摺疊鈕先釘再展開;縮放視窗放掉;雲端收起清單也放掉",
    on === "248px,auto" && off === "," && !!fold && fold[0].indexOf("wlPin(open);") > 0 && fold[0].indexOf("wlPin(open);") < fold[0].indexOf('$("wl").hidden = !open;')
    && /window\.addEventListener\("resize", \(\) => wlPin\(false\)\);/.test(src) && /fold\.setAttribute\("aria-expanded", "false"\); wlPin\(false\); \}/.test(cutFn(src, "onbPaint")), JSON.stringify([on, off]));
  ok("② 首頁裡市場分段鈕靠左(.fin-grp .wl-top flex-start),跟小標、資料列同一條左緣", /\.fin-grp \.wl-top \{ justify-content: flex-start; \}/.test(css)); }
// ── en Title Case(設計稽核 P2-5)──
{ const S = {}; vm.createContext(S); vm.runInContext(read(path.join(R, "strings.js")).replace(/^const STRINGS/m, "var STRINGS"), S);
  ok("② en:tr.pick／tr.pick.title = Pick Strategies、po.goAmounts = Set Amounts(同一位置的兩種字一起 Title Case);zh 選擇策略／設定金額",
    S.STRINGS.en["tr.pick"] === "Pick Strategies" && S.STRINGS.en["tr.pick.title"] === "Pick Strategies" && S.STRINGS.en["po.goAmounts"] === "Set Amounts"
    && S.STRINGS.zh["tr.pick"] === "選擇策略" && S.STRINGS.zh["po.goAmounts"] === "設定金額"); }

// ── ② 首頁〔加到策略組合〕→ 策略組合頁＋選擇策略框 ──
{ const portfolio = read(path.join(R, "portfolio.js"));
  const run = async (o) => {
    const log = [], el = (id) => ({ id, hidden: true, isConnected: true, disabled: false, textContent: "", dataset: {}, classList: { add() {}, remove() {}, toggle() {} }, focus() { log.push("focus:" + id); },
      kids: [], appendChild(x) { this.kids.push(x); return x; }, querySelector: () => null, querySelectorAll: () => [] });
    const els = { "ps-scrim": el("ps-scrim"), "ps-modal": Object.assign(el("ps-modal"), { querySelector: () => el("head") }), "ps-env": el("ps-env"), "ps-list": el("ps-list"), "ps-cancel": el("ps-cancel"), "ps-ok": el("ps-ok"), "view-ws": el("view-ws"), "tr-pick": el("tr-pick") };
    const L = { env: "local", list: o.list, listLoaded: true, meta: new Map(), st: null, view: "tr",
      api: { listStrategies: async () => { log.push("list"); if (o.onList) o.onList(L); if (o.listFail) throw new Error("x"); return o.fresh; }, loadStrategy: async () => ({ stats: { symbol: "BTCUSDT" }, code: "" }) } };
    const C = { TR: L, TR_BAGS: { local: L, cloud: {} }, ENV: { cur: "local" }, $: (id) => els[id] || null, t: (k) => k, requestAnimationFrame: (f) => f(),
      PAPER: "paper", trSigAsk() {}, trackFeature: (n) => log.push("track:" + n), trPickOff: () => !L.listLoaded, trNames: () => [], trReport: () => ({}), trVenueId: () => null, trPaperTwOk: () => true, trTwBroker: () => false, trTwdVenueLock: () => null, trTwStockSelf: () => null,
      trPickPrefs: () => ({ order: [], flags: {} }), envDotsUp: () => false, envRunDot: () => false, trUniverse: () => [], trIsTwd: () => false, trAllTwd: () => false,
      trEl: (tag, cls, txt) => ({ tag, cls, txt, kids: [], dataset: {}, setAttribute() {}, appendChild(x) { this.kids.push(x); return x; }, append() {} }),
      psRow: (r) => ({ row: r.name }), mgMembers: () => [], psOpener: null, psMode: "", Map, Set, JSON, Object, Number, Promise, Error,
      poOpen: async (tab) => { log.push("poOpen:" + tab); L.view = "po"; L.open = true; }, trFocusFirstAmt: () => log.push("focusAmt"),
      trWith: (b, f) => f(), trSetEq: (a, b) => a.size === b.size && [...a].every((x) => b.has(x)), trNamesOf: () => [], trPoAcct: () => null, trPvOf: () => null, trPvHost: () => false, poPaintCfg() {}, trackA1: null };
    els["po-cfg"] = el("po-cfg"); els["po-h"] = el("po-h");
    vm.createContext(C);
    vm.runInContext(cutFn(trade, "trPickRows") + "\n" + cutFn(trade, "trStaleBacktest") + "\n" + cutFn(trade, "psAmountRows") + "\n" + ["trPoAcctHere", "trPoVenue", "trPoUnit", "trPoEquity"].map((n) => cutFn(trade, n)).join("\n") + "\nvar trAutoFor = () => null, psAutoTrack = () => {};\nasync " + cutFn(trade, "trLoadStrategies") + "\nvar psLoading = false, psOpener = null, psMode = '';\nvar psOpen = async " + cutFn(trade, "psOpen").replace(/^function psOpen/, "function")
      + "\nvar poPick = async " + cutFn(portfolio, "poPick").replace(/^function poPick/, "function")
      + "\nvar poAdd = async " + cutFn(portfolio, "poAdd").replace(/^function poAdd/, "function"), C);
    L.save = null; L.raw = {}; L.edits = {}; L.sig = {};
    if (o.drive) await o.drive(C, L, els); else await C.poPick(o.amt);
    return { log, rows: els["ps-list"].kids.map((x) => x.row), open: !els["ps-scrim"].hidden, list: L.list.map((x) => x.name) };
  };
  return Promise.resolve().then(async () => {
    const A = { name: "a", hasBacktest: true, mtime: 1 }, B = { name: "b_new", hasBacktest: true, mtime: 2 };
    const r1 = await run({ list: [{ name: "a", hasBacktest: true }], fresh: [A, B] });
    ok("② 剛裝好一支(手上的清單還是舊的、listLoaded 已經是 true):poPick 到策略組合頁 → 開框前重讀清單 → 框裡列得到新那支;不替用戶勾、不送 po_add",
      r1.open && JSON.stringify(r1.rows) === '["a","b_new"]' && r1.log.indexOf("poOpen:cfg") === 0 && r1.log.indexOf("list") > 0 && !r1.log.some((x) => /po_add/.test(x)), JSON.stringify(r1));
    const r2 = await run({ list: [{ name: "a", hasBacktest: true }], fresh: null, listFail: true });
    ok("② 重讀失敗:照舊用手上那份開框(不是悶不吭聲不開)", r2.open && JSON.stringify(r2.rows) === '["a"]', JSON.stringify(r2));
    const cnt = (r, x) => r.log.filter((y) => y === x).length;
    const r4 = await run({ list: [A], fresh: [A, B], drive: async (C, L, els) => { L.view = "po"; L.open = true; await Promise.all([C.psOpen(els["tr-pick"]), C.psOpen(els["tr-pick"])]); } });
    ok("② 重讀還沒回來又按一次〔選擇策略〕:只讀一次、只開一個框(psLoading 守門)", r4.open && cnt(r4, "list") === 1 && cnt(r4, "track:strategy_picker") === 1, JSON.stringify(r4));
    const r5 = await run({ list: [A], fresh: [A, B], onList: (L) => { L.open = false; }, drive: async (C, L, els) => { L.view = "po"; L.open = true; await C.psOpen(els["tr-pick"]); } });
    const r5b = await run({ list: [A], fresh: [A, B], onList: (L) => { L.view = "tr"; }, drive: async (C, L, els) => { L.view = "po"; L.open = true; await C.psOpen(els["tr-pick"]); } });
    ok("② 重讀那一下切走了(離開策略組合頁／換到自動下單頁):不開框", !r5.open && !r5b.open && cnt(r5, "list") === 1, JSON.stringify([r5, r5b]));
    const r6 = await run({ list: [A], fresh: [A, B], drive: async (C, L) => { L.view = "po"; L.open = true; await C.poAdd(L, "b_new", false); C.trackFeature("picked:" + (L.picked ? [...L.picked].join() : "")); } });
    ok("② listLoaded 已經是 true 時,策略頁首〔加到策略組合〕照樣先重讀:剛裝好的那支直接進草稿、不退成開框", cnt(r6, "list") === 1 && cnt(r6, "track:picked:b_new") === 1 && !r6.open && cnt(r6, "track:strategy_picker") === 0, JSON.stringify(r6));
    const r7 = await run({ list: [A], fresh: [A], drive: async (C, L) => { L.view = "po"; L.open = true; await C.poAdd(L, "gone_one", false); await new Promise((res) => setTimeout(res, 0)); } });
    ok("② poAdd 找不到那支(鎖住那條)改開選擇策略框:整段只讀一次清單(psOpen 帶 fresh 不重讀)", r7.open && cnt(r7, "list") === 1, JSON.stringify(r7));
    const r3 = await run({ list: [A], fresh: [A], amt: true });
    ok("② poPick(amt):到策略組合頁、焦點落在第一個金額格,不開選擇策略框", !r3.open && JSON.stringify(r3.log) === '["poOpen:cfg","focusAmt"]', JSON.stringify(r3));
  }).catch((e) => ok("② poPick／psOpen 跑得起來", false, e && e.stack)).then(rest);
}
function rest() {
let signupLate = null;
// ── ② 連接框(0.1.52 案一,spec connect-account-plan1)──
{ const open = (venue, bound, env = "local", keyed = []) => {
    const log = [], el = () => ({ hidden: true, classList: { add() {}, remove() {}, toggle() {} }, focus() { log.push("focus"); }, querySelector: () => null });
    const els = { "cx-scrim": el(), "view-ws": el(), "cx-body": el(), "cx-close": el(), "cx-cancel": el() };
    const C = { ENV: { cur: env }, TR: { env }, TR_BAGS: { local: { sig: {} }, cloud: {} }, trAcctCred: (r, id) => keyed.includes(id), trOwnerEp: () => null, PAPER: "paper", CAPITAL: "capital", CX_VENUES: { binance: {}, okx: {} },
      CXF: { env: "local", venue: null, ip: "1.2.3.4" }, cxForget() {}, cxBag: () => C.TR_BAGS.local, trVenueIds: () => (Array.isArray(bound) ? bound : bound ? [bound] : []), trSetupOnly: () => false, envCloudKind: () => "running",
      trackFeature: (n) => log.push(n), $: (id) => els[id] || null, requestAnimationFrame: (f) => f(), cxModalPaint() {}, capResume() {}, cxIpLookup() {}, cxFocusStart: () => log.push("focusStart"), cxOpener: null, CXW: { cb: null }, trTwFutVenue: (id) => ["capital", "president", "sinopac", "fubon"].includes(id), SINOPAC_LOCAL_ON: true, FUBON_LOCAL_ON: true, cxAcctMode: (a) => a || null, trAcctVenue: (id) => id, HYPERLIQUID: "hyperliquid", cxSignupLoad: () => log.push("signup") };
    C.t = (k) => k;
    vm.createContext(C); vm.runInContext(cutFn(trade, "cxModalOpen").replace("function cxModalOpen", "var cxModalOpen = function"), C);
    C.cxModalOpen(null, venue); return { venue: C.CXF.venue, bound: C.CXF.bound, paperBound: C.CXF.paperBound, log: log.join() }; };
  const a = open(), d = open("president"), e = open(null, "okx"), f = open(null, "paper");
  ok("③ 連接框不預選:沒帶參數 → venue = null(交易所磚),焦點交給 cxFocusStart;每次打開記一次 cx_open、開戶連結問一次",
    a.venue === null && a.bound === false && a.paperBound === false && a.log.split(",").filter((x) => x === "cx_open").length === 1 && /focusStart,signup$/.test(a.log), JSON.stringify(a));
  ok("③ 帶統一照舊開在統一那條", d.venue === "president", JSON.stringify(d));
  ok("③ 綁著真實帳戶:停在那一家、bound 為真;綁著模擬:不鎖、回磚(paperBound),連上真實帳戶直接取代",
    e.venue === "okx" && e.bound === true && e.paperBound === false && f.venue === null && f.bound === false && f.paperBound === true, JSON.stringify([e, f]));
  { const g = open(null, ["paper", "president"]);
    ok("③ 模擬跟統一同綁(paper 排第一):算綁著真實帳戶、停在統一,不出「取代模擬」那一態(連上別家會把統一一起擠掉)", g.bound === true && g.paperBound === false && g.venue === "president", JSON.stringify(g)); }
  { const got = ["sinopac", "capital", "president"].map((v) => open(v, ["binance", "capital", "president", "sinopac"], "cloud").venue);
    ok("③ 雲端視角、第一家不是它:從那一列開的永豐、群益是它自己的框;統一在這裡沒有框,照舊停在第一家", JSON.stringify(got) === JSON.stringify(["sinopac", "capital", "binance"]), JSON.stringify(got)); }
  { const got = ["sinopac", "president", "capital"].map((v) => [open(v, ["binance", "capital", "president", "sinopac"]), open(v, ["binance"])]);
    ok("③ 多帳戶、第一家不是它:從那一列按的〔繼續〕〔重新登入〕〔換金鑰〕開在那一家,不是第一家(Binance)的框;那一家沒綁就照舊停在綁著的", got.every(([a, b], i) => a.venue === ["sinopac", "president", "capital"][i] && a.bound === true && b.venue === "binance"), JSON.stringify(got)); }
  { const got = ["fubon", "sinopac"].map((v) => [open(v, ["coinw"], "local", [v]), open(v, ["coinw"], "local", []), open(v, ["coinw"], "cloud", [v])].map((x) => x.venue));
    ok("③ 新增的富邦、永豐開通到一半(還不能下單,不在清單裡):〔繼續〕照樣回到那一家;金鑰沒存就停在綁著的,雲端不變", JSON.stringify(got) === JSON.stringify([["fubon", "coinw", "coinw"], ["sinopac", "coinw", "coinw"]]), JSON.stringify(got)); }
  { const paint = cutFn(trade, "cxModalPaint"), conn = cutFn(trade, "cxConnect"), pg = cutFn(trade, "cxPaperGo"), vf = cutFn(trade, "cxVenueField");
    ok("③ 磚那一態沒有主鈕、Enter 不送;框腳模擬綁著任何一種都不出、驗證碼那一步不出、送出中停用;綁著真實帳戶主鈕寫「換金鑰」、沒有「換一家」;帳戶模式(新增帳戶)框腳沒有模擬、主鈕寫「連接帳戶」",
      /go\.hidden = kc \? kc\.view\.dead : !picked;/.test(paint) && /^function cxConnect\(\) \{\n  if \(!CXF\.venue\) return;/.test(conn)
      && /pb\.hidden = !!kc \|\| CXF\.bound \|\| CXF\.paperBound \|\| !!CXF\.acct; pb\.disabled = !!L\.cx\.busy \|\| down;/.test(paint)
      && /CXF\.bound \? t\("cx\.changeKey"\) : CXF\.acct \? t\("macct\.addOk"\) : t\("cx\.connect"\)/.test(paint) && /if \(!CXF\.bound\) \{ const b = trEl\("button", "btn-quiet", t\("cx\.change"\)\)/.test(vf)
      && /if \(L\.cx\.busy \|\| CXF\.bound \|\| CXF\.paperBound \|\| CXF\.kc \|\| CXF\.acct\) return;\n  CXF\.venue = PAPER;/.test(pg)); }
  // 純邏輯:期貨磚、建金鑰網址、權限句、被拒時帶 IP
  { const C = { CAPITAL: "capital", BINANCE: "binance", PRES_LOCAL_ON: true, CAPL_LOCAL_ON: true, SINOPAC_LOCAL_ON: false, CXF: { venue: null } };   // 永豐旗標關(0.1.58 隨附、旗標關著)
    vm.createContext(C);
    vm.runInContext([/const CX_VENUES = \{[\s\S]*?\};\n/.exec(trade)[0].replace("const CX_VENUES", "var CX_VENUES"), "var BITGET_VERIFIED_MODES = [];", /const BITUNIX_VERIFIED_MODES = [^\n]*\n/.exec(trade)[0].replace("const ", "var "), /const COINW_VERIFIED_MODES = [^\n]*\n/.exec(trade)[0].replace("const ", "var "), /const KUCOIN_VERIFIED_MODES = [^\n]*\n/.exec(trade)[0].replace("const ", "var "),
      /const cxPresListed = [^\n]*\n/.exec(trade)[0].replace("const ", "var "), /const cxCaplListed = [^\n]*\n/.exec(trade)[0].replace("const ", "var "),
      /const cxPermKey = [^\n]*\n/.exec(trade)[0].replace("const ", "var "), /const CX_IPADD_SKIP = [^\n]*\n/.exec(trade)[0].replace("const ", "var "),
      ...["cxTwTiles", "cxKeyUrl", "cxIpAddFor", "trHlTag", "trErrToken"].map((n) => cutFn(trade, n))].join("\n"), C);
    const J = JSON.stringify;
    ok("③ 台灣期貨磚:Mac(不是 win32)不出磚(null → 原位講 cx.macTw);Windows 列群益、統一;雲端只列群益",
      C.cxTwTiles("local", "darwin") === null && C.cxTwTiles("local", "linux") === null && J(C.cxTwTiles("local", "win32")) === J([["capital", "cap.venue"], ["president", "pres.venue"]])
      && J(C.cxTwTiles("cloud", "darwin")) === J([["capital", "cap.venue"]]), J([C.cxTwTiles("local", "win32"), C.cxTwTiles("cloud", "darwin")]));
    const order = JSON.parse(/^const CX_TILE_ORDER = (\[[^\]]*\]);/m.exec(trade)[1]);
    ok("③ 磚的順序 = OKX、Binance、Hyperliquid、Bybit、BingX、Gate.io、Bitget、StockCoin、Bitunix、CoinW、KuCoin(同網頁);表上每一家都排到、沒有多的",
      J(order) === J(["okx", "binance", "hyperliquid", "bybit", "bingx", "gateio", "bitget", "stockcoin", "bitunix", "coinw", "kucoin"]) && J([...order].sort()) === J(Object.keys(C.CX_VENUES).concat("hyperliquid").sort()));
    ok("③ 建金鑰網址:Binance、BingX、OKX、Gate.io、Bybit、Bitunix、CoinW、KuCoin 有不帶語系段的 https keyUrl;Bitget(待 Wei 定)、StockCoin 沒有(不出鈕)",
      J(Object.keys(C.CX_VENUES).filter((id) => C.cxKeyUrl(id))) === J(["binance", "bingx", "okx", "gateio", "bybit", "bitunix", "coinw", "kucoin"])
      && Object.keys(C.CX_VENUES).every((id) => !C.cxKeyUrl(id) || (/^https:\/\//.test(C.cxKeyUrl(id)) && !/\/(zh|en)[-_/]/i.test(C.cxKeyUrl(id)))) && C.cxKeyUrl("nope") === null);
    ok("③ 權限句:Binance、Gate.io 講合約交易,CoinW 講建好後再編輯,KuCoin 講選 API 交易,其他講交易", C.cxPermKey("binance") === "cx.perm.futures" && C.cxPermKey("gateio") === "cx.perm.futures" && C.cxPermKey("coinw") === "cx.perm.coinw" && C.cxPermKey("kucoin") === "cx.perm.kucoin" && ["okx", "bingx", "bybit", "bitget", "stockcoin", "bitunix"].every((v) => C.cxPermKey(v) === "cx.perm"));
    { // 第 1 步(designer connect-step1):有事可以做才留。每個節點簡化成 class 與字
      const el = (tag, cls, txt) => ({ tag, cls: cls || "", txt: txt || "", kids: [], attr: {}, setAttribute(k, v) { this.attr[k] = v; }, appendChild(x) { this.kids.push(x); return x; }, append(...x) { this.kids.push(...x); }, get lastChild() { return this.kids[this.kids.length - 1]; } });
      const D = { t: (k) => k, trEl: el, BINANCE: "binance", cxPermKey: C.cxPermKey, cxKeyUrl: (v) => (v === "coinw" ? "https://example.test/api" : C.cxKeyUrl(v)), cxKeyPageBtn: (v) => el("button", "KEY:" + v), cxIpSlot: () => el("div", "IP"), cxJoin: (a, b) => a + "+" + b };
      vm.createContext(D); vm.runInContext(["cxStep", "cxKeySteps"].map((n) => cutFn(trade, n)).join("\n"), D);
      const see = (v, cloud) => { const s = D.cxKeySteps(v, cloud, null), n1 = s.nodes[0]; return { n: s.nodes.map((n) => n.cls), no: s.nodes.map((n) => (n.kids[0] || {}).txt || ""), first: s.nodes.length === 2 ? n1.lastChild.kids.map((k) => k.txt || k.cls) : null, in: s.fields === (s.nodes.length === 2 ? s.nodes[1].lastChild : n1), perm: s.perm }; };
      const bare = (v) => J(see(v, false)) === J({ n: ["cx-nostep"], no: [""], first: null, in: true, perm: "cx.perm" }), two = (v, cloud, first) => J(see(v, cloud)) === J({ n: ["cx-step", "cx-step"], no: ["1", "2"], first, in: true, perm: null });
      ok("③ 這台電腦的 Bitget、StockCoin 沒有建金鑰鈕:不編號、欄位直接放,權限句交給 API Key 欄位", bare("bitget") && bare("stockcoin"), J([see("bitget", false), see("stockcoin", false)]));
      ok("③ 有建金鑰鈕的照舊兩步(CoinW 有網址後也是);Binance 的 IP 常駐不動", two("okx", false, ["KEY:okx", "cx.perm"]) && two("gateio", false, ["KEY:gateio", "cx.perm.futures"]) && two("coinw", false, ["KEY:coinw", "cx.perm.coinw"]) && two("binance", false, ["KEY:binance", "cx.perm.futures+cx.ip.line", "IP"]));
      ok("③ 雲端每一家都留編號(第 1 步有主機 IP 可以複製)", two("bitget", true, ["cx.perm+cx.ip.lineCloud", "IP"]) && two("stockcoin", true, ["cx.perm+cx.ip.lineCloud", "IP"]) && two("coinw", true, ["KEY:coinw", "cx.perm.coinw+cx.ip.lineCloud", "IP"]));
      const paint = cutFn(trade, "cxModalPaint");
      ok("③ 權限句接到 API Key 欄位(aria-describedby 指到它),只有這一格用較深的字色", /fld\("cx-api", t\("cx\.apiKey"\), "apiKey", ks\.perm, true\);/.test(paint) && /h\.id = id \+ "-hint"; i\.setAttribute\("aria-describedby", h\.id\);/.test(paint) && (paint.match(/, true\); fld\(/g) || []).length === 1); }
    const r = (code, reason) => ({ code, detail: { reason } });
    ok("③ 被拒時帶 IP(只有這台電腦):Binance 一律不帶(IP 在步驟 1);其他家 IP_OR_KEY／TRADING_DISABLED／REJECTED 帶,REJECTED 已講真原因的不帶;雲端每一家都不帶(IP 常駐步驟 1);其他錯不帶",
      ["IP_OR_KEY", "REJECTED", "TRADING_DISABLED"].every((c) => !C.cxIpAddFor(r(c, "x"), "binance", false))
      && C.cxIpAddFor(r("IP_OR_KEY"), "okx", false) && C.cxIpAddFor(r("TRADING_DISABLED"), "bybit", false) && C.cxIpAddFor(r("REJECTED", "Invalid API-key, IP"), "gateio", false)
      && ["IP_OR_KEY", "TRADING_DISABLED"].every((c) => ["okx", "bybit", "stockcoin", "binance"].every((v) => !C.cxIpAddFor(r(c), v, true)))
      && ["[okx_account_mode] x", "[bitget_account_mode:uta] x", "[bitget_copy_trading_key] x", "KuCoin [kucoin_account_mode:unified] x", ...["site", "third_party", "expired", "no_futures", "old", "newer"].map((k) => `KuCoin [kucoin_key_${k}] x`)].every((x) => !C.cxIpAddFor(r("REJECTED", x), "okx", false))
      && !C.cxIpAddFor(r("REJECTED", "x"), "okx", true) && !C.cxIpAddFor(r("NETWORK"), "okx", false) && !C.cxIpAddFor(r("IP_OR_KEY"), "paper", false) && !C.cxIpAddFor(null, "okx", false)); }
  // 磚那一態接假 DOM 跑:已綁模擬那一句、兩組磚、Mac 那一句、點磚記 cx_venue_pick
  { const mk = (tag) => { const n = { tag, className: "", id: "", textContent: "", children: [], attrs: {}, on: {}, disabled: false,
      appendChild(c) { this.children.push(c); return c; }, append(...c) { c.forEach((x) => this.children.push(x)); }, setAttribute(k, v) { this.attrs[k] = String(v); },
      addEventListener(e, fn) { this.on[e] = fn; } }; return n; };
    const run = (o) => {
      const log = [], C = { document: { createElement: mk }, CAPITAL: "capital", PAPER: "paper", BINANCE: "binance", PRES_LOCAL_ON: true, CAPL_LOCAL_ON: true, SINOPAC_LOCAL_ON: false,
        HL_ON: !!o.hl, cxHlOther: () => null, cxHlReplaces: () => !!o.replaces, CXF: { env: o.env || "local", venue: null, paperBound: !!o.paperBound, bound: false }, window: { blave: { platform: o.platform || "win32" } },
        t: (k) => k, trackFeature: (n) => log.push(n), cxForget() {}, cxModalPaint: () => log.push("paint"), cxIpLookup: () => log.push("ip"), cxFocusStart: () => log.push("focus"),
        cxVenuesFor: () => ["binance", "bingx", "okx"], trVenueLabel: (id) => id.toUpperCase(), $: () => null, CX_SU: { links: o.links || [] } };
      C.window.blave.openExternal = (u) => log.push("open:" + u);
      vm.createContext(C);
      vm.runInContext([cutFn(trade, "trEl"), /const cxPresListed = [^\n]*\n/.exec(trade)[0].replace("const ", "var "), /const cxCaplListed = [^\n]*\n/.exec(trade)[0].replace("const ", "var "),
        "var CX_VENUES = { binance: {}, bingx: {}, okx: {} };", ...["cxTwTiles", "cxPick", "cxSignupRow", "cxTiles", "cxVenueField"].map((n) => cutFn(trade, n))].join("\n"), C);
      const L = { cx: { busy: !!o.busy }, sig: {} }, w = C.cxVenueField(L);
      return { C, L, log, w, flat: (function walk(n, out) { out.push(n); (n.children || []).forEach((c) => walk(c, out)); return out; })(w, []) };
    };
    const a = run({}), tiles = a.flat.filter((n) => n.className === "cx-tile");
    ok("③ 還沒選:兩組磚(加密貨幣三家＋台灣期貨群益、統一),磚是 type=button、id 帶交易所、組有 role=group 指到組標籤;沒有已綁模擬那一句",
      JSON.stringify(tiles.map((n) => n.id)) === JSON.stringify(["cx-tile-binance", "cx-tile-bingx", "cx-tile-okx", "cx-tile-capital", "cx-tile-president"])
      && tiles.every((n) => n.type === "button" && !n.disabled) && a.flat.filter((n) => n.className === "cx-tiles").every((g) => g.attrs.role === "group" && /^cx-grp-/.test(g.attrs["aria-labelledby"]))
      && !a.flat.some((n) => n.className === "cx-replace"), JSON.stringify(tiles.map((n) => n.id)));
    tiles[2].on.click();
    ok("③ 點磚:記 cx_venue_pick(不帶交易所名)、進那一家、重畫、加密貨幣先查 IP、焦點交給 cxFocusStart", a.C.CXF.venue === "okx" && a.log.join() === "cx_venue_pick,paint,ip,focus", a.log.join());
    const b = run({ paperBound: true, platform: "darwin" });
    ok("③ 已綁模擬:磚上方一句 cx.replacePaper;Mac:台灣期貨標籤下是 cx.macTw、不出期貨磚",
      b.w.children[0].className === "cx-replace" && b.w.children[0].textContent === "cx.replacePaper" && b.flat.some((n) => n.className === "cx-macnote" && n.textContent === "cx.macTw")
      && !b.flat.some((n) => /cx-tile-(capital|president)/.test(n.id)));
    ok("③ 已綁模擬:Hyperliquid 不會取代時那一句講 Hyperliquid 除外;會取代就是一般那句", run({ paperBound: true, hl: true }).w.children[0].textContent === "cx.replacePaperHl" && run({ paperBound: true, hl: true, replaces: true }).w.children[0].textContent === "cx.replacePaper");
    { // 開戶連結(spec exchange-signup-links §3 A2):加密貨幣那組的標籤與那一行包一層;沒有名單時 DOM 跟以前一樣
      const s = run({ links: [{ venue: "okx", url: "https://okx.com/join/T" }, { venue: "bingx", url: "https://bingx.com/invite/T/" }] }), h = s.flat.filter((n) => n.className === "cx-grph"), row = s.flat.find((n) => n.className === "cx-signup"), bs = row ? row.children[1].children : [];
      ok("③ 開戶連結:只在加密貨幣那組、標籤照舊有 id、後面接那一組磚;每家一顆鈕,讀得到完整名字與提示",
        h.length === 1 && h[0].children[0].id === "cx-grp-crypto" && s.w.children[s.w.children.indexOf(h[0]) + 1].className === "cx-tiles" && bs.map((b) => [b.id, b.type, b.textContent, b.attrs["aria-label"], b.attrs["aria-describedby"]].join()).join("|") === "cx-su-okx,button,OKX,cx.signup.open,cx-su-tip|cx-su-bingx,button,BINGX,cx.signup.open,cx-su-tip"
        && row.children[2].id === "cx-su-tip" && row.children[2].attrs.role === "tooltip" && row.children[2].textContent === "cx.signup.tip", bs.map((b) => b.id));
      if (bs[1]) bs[1].on.click();
      ok("③ 點開戶連結:記一次 cx_signup(不帶哪一家)、開那個網址,不選交易所、不重畫", s.log.join() === "cx_signup,open:https://bingx.com/invite/T/" && s.C.CXF.venue === null, s.log.join());
      ok("③ 沒有名單:沒有那一行,也不多包一層", !a.flat.some((n) => /cx-grph|cx-signup/.test(n.className))); }
    { // 名單晚到:只在框開著、還沒選交易所時補畫;形狀不對、問不到 = 沒有
      const load = async (reply, o = {}) => { let n = 0; const C = { CX_VENUES: { okx: {} }, CX_SU: { links: ["舊"] }, CXF: { venue: o.venue || null }, $: () => ({ hidden: !!o.closed }), cxModalPaint: () => n++, window: { blave: { signupLinks: reply } } };
        vm.createContext(C); vm.runInContext(cutFn(trade, "cxSignupLoad").replace(/^(async )?function/, "async function"), C); await C.cxSignupLoad(); return [C.CX_SU.links.length, n].join(); };
      const good = async () => [{ venue: "okx", url: "u" }, { venue: "constructor", url: "u" }, null];
      signupLate = Promise.all([load(good), load(good, { venue: "okx" }), load(good, { closed: true }), load(async () => ({ length: 1 })), load(async () => { throw new Error("x"); })])
        .then((r) => ok("③ 名單晚到:還在磚那一步才補畫;選了交易所、框關了不畫;不認得的名字、不是陣列、丟錯都當沒有", r.join("|") === "1,1|1,0|1,0|0,1|0,1", r.join("|"))); }
    ok("③ 重畫的判斷含名單,填金鑰時不含(正在打的字不會被蓋掉)", /picked \? 0 : CX_SU\.links\]\);/.test(cutFn(trade, "cxModalPaint")));
    const c = run({ busy: true });
    ok("③ 模擬送出中:磚停用", c.flat.filter((n) => n.className === "cx-tile").every((n) => n.disabled));
    // replace-paper A 案:綁著模擬、自動下單正在跑、選了一家 → 主鈕正上方 cx.replacePaperRun;沒在跑(暫停、停了、不知道)、還在磚、驗證碼那一步、沒綁模擬都不出
    { const X = {}; vm.createContext(X); vm.runInContext(cutFn(trade, "cxStopsRun"), X);
      const paint = cutFn(trade, "cxModalPaint");
      ok("③ 已綁模擬＋正在跑:選了一家才出「連上後模擬交易停止」;halted／dead／unknown／unconfirmed 等其他態／磚／驗證碼／沒綁模擬不出;框腳自己一格、每次重畫先藏(群益、統一提早 return 的路不留)",
        X.cxStopsRun(true, true, false, "running") === true
        && ["halted", "dead", "unknown", "loading", "unconfirmed", "setup", "noaccount", null].every((h) => X.cxStopsRun(true, true, false, h) === false)
        && X.cxStopsRun(true, false, false, "running") === false && X.cxStopsRun(true, true, true, "running") === false && X.cxStopsRun(false, true, false, "running") === false
        && /^function cxModalPaint\(\) \{\n(?:  \/\/[^\n]*\n)?[^\n]*\$\("cx-stops"\)\.hidden = true;\n  if \(CXF\.venue === CAPITAL/.test(paint)
        && /const stops = cxStopsRun\(CXF\.paperBound && \(!hl \|\| paperHl === "replaced"\), picked, !!kc, envHeadState\(L\.st, Date\.now\(\)\)\);/.test(paint) && /\n  \$\("cx-stops"\)\.hidden = !stops; \$\("cx-stops"\)\.textContent = stops \? t\("cx\.replacePaperRun"\) : "";/.test(paint)
        && /<span class="del-where" id="cx-stops" hidden><\/span>/.test(read(path.join(R, "index.html")))); }
    // 頭列(稽核 v052 建議 7):標題已是「連接群益期貨／連接統一期貨」的那幾步傳 noName,只留「換一家」;綁著又不講名字 → 頭列整個不出
    const head = (venue, noName, bound) => { const d = run({}); d.C.CXF.venue = venue; d.C.CXF.bound = bound; const w = d.C.cxVenueField(d.L, noName), h = w.children[0];
      return h ? h.children.map((x) => x.textContent).join("|") : "-"; };
    ok("③ 頭列:一般「名稱|換一家」;群益本機／統一 noName 只剩「換一家」;綁著＋noName 不出頭列;呼叫端只在標題帶名字那幾步傳 noName",
      head("okx", false, false) === "OKX|cx.change" && head("president", true, false) === "cx.change" && head("capital", true, true) === "-" && head("capital", false, true) === "CAPITAL"
      && /f\.appendChild\(cxVenueField\(TR_BAGS\.local, true\)\);/.test(read(path.join(R, "capital_local.js")))
      && /view\.indexOf\("d-prep"\) === 0\) \{ box\.appendChild\(cxVenueField\(TR_BAGS\.local, true\)\);/.test(read(path.join(R, "president.js")))
      && /view === "d-mac"\) \{ box\.appendChild\(cxVenueField\(TR_BAGS\.local\)\);/.test(read(path.join(R, "president.js")))
      && /box\.appendChild\(cxVenueField\(TR_BAGS\.cloud\)\);/.test(read(path.join(R, "capital.js")))); }
  ok("③ 綁定成功的埋點:本機 cxConnected 與雲端成功那一條都分模擬／真實;框標題與自動下單頁入口鈕同一句 cx.title",
    /trackFeature\(CXF\.venue === PAPER \? "cx_paper_ok" : "cx_real_ok"\);/.test(cutFn(trade, "cxConnected")) && /trackFeature\(venue === PAPER \? "cx_paper_ok" : "cx_real_ok"\);/.test(cutFn(trade, "cxConnectCloud"))
    && /<h6 id="cx-title" data-i18n="cx\.title"><\/h6>/.test(read(path.join(R, "index.html"))) && !/t\("cx\.connect"\)\); b\.type = "button"; b\.id = "tr-connect"/.test(trade));
  ok("③ 建金鑰鈕記 cx_key_page(不帶交易所名),外開走 open-external;雲端每一家都把主機 IP 寫進剪貼簿(同網頁),這台電腦只有 Binance",
    /trackFeature\("cx_key_page"\);\n    const url = cxKeyUrl\(venue\); if \(url\) window\.blave\.openExternal\(url\);\n    const ip = CXF\.env === "cloud" \? cxCloudIp\(\) : venue === BINANCE \? CXF\.ip : null;/.test(cutFn(trade, "cxKeyPageBtn")));
  ok("③ 框腳有「先用模擬交易」(#cx-paper,data-i18n cx.paperFoot),接到 cxPaperGo", /<button type="button" class="btn-quiet" id="cx-paper" data-i18n="cx\.paperFoot" hidden><\/button>/.test(read(path.join(R, "index.html")))
    && /\$\("cx-paper"\)\.addEventListener\("click", cxPaperGo\);/.test(trade));
  ok("③ 「先用模擬交易」熱區補到 44 高、寬至少 44(設計稽核 0153 #5,同 #cx-change)",
    /#cx-paper::before \{ inset: auto; left: 50%; top: 50%; width: max\(44px, calc\(100% \+ 8px\)\); height: 44px; transform: translate\(-50%, -50%\); \}/.test(read(path.join(R, "trade.css"))));
  ok("③ 金鑰去向是提示泡:觸發點 tabindex=0、aria-describedby 指到 role=tooltip 的 .tip(Esc 由 app.js tipEsc 認);展開列 cx-store-q 拿掉",
    /tg\.tabIndex = 0; tg\.id = "cx-keyat"; tip\.id = "cx-store"; tip\.setAttribute\("role", "tooltip"\); tg\.setAttribute\("aria-describedby", tip\.id\);/.test(cutFn(trade, "cxModalPaint"))
    && /trEl\("span", "mp-tip", t\(cloud \? "cx\.fact\.keyCloud" : "cx\.fact\.key"\)\), tip = trEl\("span", "tip", t\(cloud \? "cx\.leadCloud" : "cx\.lead"\)\)/.test(cutFn(trade, "cxModalPaint")) && !/cx-store-q|storeOpen/.test(trade)); }

// ── ③ 主行程偏好清洗 ──
{ const dir = fs.mkdtempSync(path.join(os.tmpdir(), "onb-prefs-")), file = path.join(dir, "ui-prefs.json");
  const C = { fs, uiPrefsPath: () => file }; vm.createContext(C);
  vm.runInContext(["uiPrefsPatch", "onbPrefsGet", "onbPrefsSet"].map((n) => cutFn(mainSrc, n)).join("\n"), C);
  const g0 = JSON.stringify(C.onbPrefsGet());
  fs.writeFileSync(file, JSON.stringify({ theme: "dark", onbMkt: "us", onbDone: "yes" }));
  const g1 = JSON.stringify(C.onbPrefsGet());
  const s1 = JSON.stringify(C.onbPrefsSet({ mkt: "tw" })), s2 = JSON.stringify(C.onbPrefsSet({ done: true })), s3 = JSON.stringify(C.onbPrefsSet({ mkt: "bogus" })), raw = JSON.parse(fs.readFileSync(file, "utf8"));
  ok("④ welcome-prefs:沒檔 / 形狀不對 → 沒進 F;set 只動有帶的鍵、別的偏好(theme)留著;0.1.28 存的 onbMkt 不讀、不回(市場題退役)",
    g0 === '{"done":false,"cloudDone":false}' && g1 === '{"done":false,"cloudDone":false}' && s1 === '{"done":false,"cloudDone":false}' && s2 === '{"done":true,"cloudDone":false}' && s3 === '{"done":true,"cloudDone":false}' && raw.theme === "dark" && raw.onbMkt === "us"
    && JSON.stringify(C.onbPrefsSet({ cloudDone: true })) === '{"done":true,"cloudDone":true}' && JSON.stringify(C.onbPrefsSet({ cloudDone: "yes" })) === '{"done":true,"cloudDone":false}',
    JSON.stringify([g0, g1, s1, s2, s3, raw]));
  fs.rmSync(dir, { recursive: true, force: true }); }

signupLate.then(() => { console.log(red ? red + " FAILED" : "all passed"); process.exit(red ? 1 : 0); });
}
