/* 外語面幣別的實畫(en,lib.fxRate = 30;zh 對照):手訂價對照、換算格式、各家族一句。不起 Electron。跑法:node tests/check_shell_currency_en.js
 * 靜態那一半(字串歸類、{fx} 有沒有傳)在 check_shell_currency.js。 */
const fs = require("fs"), path = require("path"), vm = require("vm");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
let bad = 0;
const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || info === undefined ? "" : "\n      " + info)); if (!c) bad++; };
const read = (f) => fs.readFileSync(f, "utf8"), J = JSON.stringify;
// 換算括號兩條 en 字串:除了開頭接在金額後的那一格,裡面只准不斷行空白
const STRINGS_EN_FX = () => { const st = eval(read(path.join(__dirname, "..", "shell", "renderer", "strings.js")) + ";STRINGS").en; return st["p3.fxParen"] === " (about\u00a0{x})" && st["p3.s.fx"] === "about\u00a0{x}"; };
const cutFn = (src, n) => { const i = src.indexOf("function " + n + "("); if (i < 0) throw new Error("no " + n); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error("unclosed " + n); };

// ① 主行程:public_tiers plan.v3.fx 帶進來、逐欄驗型別
const { publicV3 } = require(path.join(SHELL, "planv3.js"));
const good = { USD: { agent: { monthly: 30, annual: 300 }, addons: { linux_starter: { monthly: 18, annual: 216 }, bogus: { monthly: 1 } } } };
const fx1 = publicV3({ agent: {}, fx: good }).fx;
ok("① fx 照 api 下發的形狀留下,不認得的階丟掉", J(fx1) === J({ USD: { agent: { monthly: 30, annual: 300 }, addons: { linux_starter: { monthly: 18, annual: 216 } } } }), J(fx1));
const bads = [null, "x", [], { usd: good.USD }, { USD: "x" }, { "<b>": good.USD }];
ok("① 壞形狀(非物件、小寫或非三碼幣別、值不是物件)整張是 null", bads.every((b) => publicV3({ fx: b }).fx === null), J(bads.map((b) => publicV3({ fx: b }).fx)));
const neg = publicV3({ fx: { USD: { agent: { monthly: -30, annual: "300" }, addons: { linux_starter: { monthly: Infinity, annual: 216 } } } } }).fx;
ok("① 負數、字串、Infinity 當沒有那一格", J(neg) === J({ USD: { agent: { monthly: null, annual: null }, addons: { linux_starter: { monthly: null, annual: 216 } } } }), J(neg));
ok("① 加購的年繳價與合計也帶進來(手訂價對照要用)", J(publicV3({ addons: [{ tier: "linux_starter", addon_annual_twd: 6624, total_annual_twd: 15504 }] }).addons[0]).includes('"addon_annual_twd":6624,"total_annual_twd":15504'));

// ② 畫面:strings.js + i18n.js 的 helper + planv3／library 的換算函式,切語系跑
const ctx = { document: { documentElement: {}, createElement: (tag) => ({ tag, className: "", textContent: "", kids: [], append(...k) { this.kids.push(...k); }, appendChild(k) { this.kids.push(k); return k; } }), createDocumentFragment: () => ({ kids: [], append(...k) { this.kids.push(...k); } }) } };
vm.createContext(ctx);
vm.runInContext(read(path.join(R, "strings.js")).replace(/^const /gm, "var ") + "\n" + read(path.join(R, "i18n.js")).replace(/^let /gm, "var "), ctx);
const p3 = read(path.join(R, "planv3.js")), lib = read(path.join(R, "library.js")), app = read(path.join(R, "app.js"));
vm.runInContext(["p3Hand", "p3FxHand", "p3T", "p3Num", "p3Md", "p3Price"].map((n) => cutFn(p3, n)).join("\n")
  + "\nvar p3Tier = (x) => t('p3.tier.' + x); var p3El = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; };\n"
  + ["libAmount", "libTwd", "libWalletPrice", "libBbText", "libBbFx", "libBbLines", "libBbRes", "libBbDate", "libCardOut", "libBbCharged", "libByRate", "libFxRate", "libFxPlan", "libFxUnder", "libEl"].map((n) => cutFn(lib, n)).join("\n") + "\n"
  + /const libFx = [^\n]*/.exec(lib)[0].replace(/^const/, "var") + "\n" + /const libPriceText = [^\n]*/.exec(lib)[0].replace(/^const/, "var") + "\n" + cutFn(app, "balNum"), ctx);
const PV = { agent: { monthly_twd: 888, annual_twd: 8880 }, addons: [
  { tier: "linux_starter", addon_monthly_twd: 552, addon_annual_twd: 6624, total_monthly_twd: 1440, total_annual_twd: 15504 },
  { tier: "windows_starter", addon_monthly_twd: 3100, addon_annual_twd: 37200, total_monthly_twd: 3988, total_annual_twd: 46080 }],
  fx: { USD: { agent: { monthly: 30, annual: 300 }, addons: { linux_starter: { monthly: 18, annual: 216 }, windows_starter: { monthly: 102, annual: 1224 } } } } };
let pv = PV;
ctx.p3Pv = () => pv;
const run = (lang, code) => { vm.runInContext(`setLang(${J(lang)})`, ctx); return vm.runInContext(code, ctx); };

ok("② p3Hand:方案、加購、合計(月繳與年繳)對得上才給手訂價", J(run("en", "[888, 8880, 552, 1440, 15504, 3988, 46080].map(p3Hand)")) === J([30, 300, 18, 48, 516, 132, 1524]));
ok("② p3Hand:對不上(補差額、別的數)、非整數、0 → null(不退回 ÷ 匯率)", J(run("en", "[999, 888.5, 0, -888, null].map(p3Hand)")) === J([null, null, null, null, null]));
pv = Object.assign({}, PV, { addons: PV.addons.concat([{ tier: "linux_premium", addon_monthly_twd: 888 }]), fx: { USD: { agent: PV.fx.USD.agent, addons: Object.assign({ linux_premium: { monthly: 31 } }, PV.fx.USD.addons) } } });
ok("② p3Hand:同一個 TWD 對到兩個外幣價 → null", run("en", "p3Hand(888)") === null);
pv = Object.assign({}, PV, { fx: null });
ok("② 外幣表讀不到或缺格:方案那一筆不出括號(不退回 ÷ 匯率)", run("en", "p3Hand(888)") === null && run("en", "p3FxHand(888)") === "");
pv = PV;
ok("② zh:手訂價一律 null、括號一律空字串", run("zh", "p3Hand(888)") === null && run("zh", "p3FxHand(888) + fxParen(10) + fxLine(10)") === "");

ok("② fxWallet:÷ 30、固定 1 位小數;還差多少無條件進位;-0 不印負號", J(run("en", "[fxWallet(1234.56), fxWallet(50), fxWallet(-0.4), fxWallet(-100), fxWallet(10.01, true), fxWallet(NaN)]")) === J(["41.2", "1.7", "0.0", "-3.3", "0.4", ""]), run("en", "JSON.stringify([fxWallet(1234.56), fxWallet(50), fxWallet(-0.4), fxWallet(-100), fxWallet(10.01, true), fxWallet(NaN)])"));
ok("② fxWallet／balNum zh:照舊四捨五入的整數 TWD", run("zh", "fxWallet(1234.5) + '|' + balNum(1234.5) + '|' + balNum(-0.4)") === "1,235|1,235|0");
ok("② balNum en 是錢包類:1 位小數的外幣數字", run("en", "balNum(1234.56) + '|' + balNum(-0.4)") === "41.2|0.0");

const en = (c) => run("en", c), zh = (c) => run("zh", c);
ok("② 方案框大字:en 手訂價＋USD 單位;表上沒有那一格照寫 TWD;zh 照舊",
  en("p3Price(888, 30).kids.map((k) => k.textContent).join(' ')") === "30 USD / 30 days"
  && en("p3Price(999, 30).kids.map((k) => k.textContent).join(' ')") === "999 TWD / 30 days"
  && zh("p3Price(888, 30).kids.map((k) => k.textContent).join(' ')") === "888 TWD／30 天", en("p3Price(888, 30).kids.map((k) => k.textContent).join(' ')"));
ok("② 刷卡句:方案那一期讀手訂價、驗證金 ÷ 匯率",
  en("p3T('p3.a.trialSub', { at: '2026-12-13T00:00:00', d: 30, p: 888, fx: p3FxHand(888) })") === "888 TWD (about\u00a030\u00a0USD) every 30 days from 12/13. Cancel before then to pay nothing."
  && en("p3T('p3.a.verifyLine', { v: 10, fx: fxParen(fxByRate(10)) })") === "Today: a 10 TWD (about\u00a00.3\u00a0USD) card check, added to your balance.");
ok("② 門檻＋儲值:門檻 USD、儲值那筆 TWD＋換算(p3T 自己補);AI 超額 USD;zh 照舊",
  en("p3T('p3.set.topupTip', { lo: 50, a: 300 })") === "Below 1.7 USD, your card on file adds 300 TWD (about\u00a010\u00a0USD)."
  && en("p3T('p3.set.over', { o: 123.4 })") === "4.1 USD over this period, paid from your balance."
  && zh("p3T('p3.set.over', { o: 123.4 })") === zh("t('p3.set.over', { o: '123' })") && zh("p3T('p3.set.topupTip', { lo: 50, a: 300 })") === zh("t('p3.set.topupTip', { lo: '50', a: '300' })"));
ok("② 方案框綁卡前那句(spec auto-topup-reminder E5):門檻 USD、儲值那筆 TWD＋換算(p3T 自己補 {fx});zh 兩個整數、不帶換算",
  en("p3T('p3.topupLine', { lo: 50, a: 300 })") === "Auto top-up after you add a card: when your balance is below 1.7\u00a0USD, your card adds 300 TWD (about\u00a010\u00a0USD)."
  && zh("p3T('p3.topupLine', { lo: 50, a: 300 })") === "綁卡後自動儲值：錢包低於 50 TWD 時刷卡 300 TWD。", en("p3T('p3.topupLine', { lo: 50, a: 300 })"));
ok("② 加購框合計列下一行:整期讀手訂價、補差額 ÷ 匯率", en("fxLine(p3Hand(1440))") === "about\u00a048\u00a0USD" && en("fxLine(fxByRate(317))") === "about\u00a010.6\u00a0USD");
ok("② 策略庫結果句:錢包付寫外幣、刷卡寫 TWD＋換算;含方案那一期的讀手訂價",
  en("libBbText({ key: 'lib.pb.doneWallet', p: 50 })") === "Paid 1.7 USD from your balance."
  && en("libBbText({ key: 'lib.pb.doneCard', p: 300 })") === "Charged 300 TWD (about\u00a010\u00a0USD) to your card."
  && en("libBbText({ key: 'lib.bb.planFail', p: 1188, plan: 888, price: 300, parts: ['plan', 'price'] })") === "The plan didn't start. 1,188 TWD (about\u00a040\u00a0USD) is in your balance."
  && en("libBbText({ key: 'lib.bb.planPart', p: 300, plan: 888, price: 300, parts: ['price'] })") === "Plan started, but the strategy wasn't bought. 300 TWD (about\u00a010\u00a0USD) is in your balance."
  && en("libBbText({ key: 'lib.bb.planActive', p: 888, plan: 888, price: 0, parts: ['plan'] })") === "Your plan was already on. 888 TWD (about\u00a030\u00a0USD) is in your balance."
  && en("libBbText({ key: 'lib.bb.wallet', p: 99.5 })") === "Charged 99.5 TWD (about\u00a03.3\u00a0USD). It went to your balance, but the strategy wasn't bought."
  && zh("libBbText({ key: 'lib.pb.doneWallet', p: 50 })") === zh("t('lib.pb.doneWallet', { p: '50 TWD' })"), en("libBbText({ key: 'lib.pb.doneWallet', p: 50 })"));
// 方案單結果句從 api 那一筆一路畫到字(libBbRes → libBbLines → libBbText):哪幾段留在錢包由 plan_status 決定,不靠金額相等
{ const R = (o) => J(run("en", "libBbLines(libBbRes(" + J(Object.assign({ strategy_id: 7, plan: true, plan_twd: 888, price_twd: 300 }, o)) + ", 7)).map(libBbText)"));
  ok("② 方案單 api 結果 → 句子(en):方案沒開 1,188 TWD (about 40 USD)、方案開了策略沒成 300 TWD (about 10 USD)",
    R({ status: "wallet", plan_status: "failed", wallet_twd: 1188 }) === J(["The plan didn't start. 1,188 TWD (about\u00a040\u00a0USD) is in your balance."])
    && R({ status: "wallet", plan_status: "ok", wallet_twd: 300, reason_code: "insufficient" }) === J(["Plan started, but the strategy wasn't bought. 300 TWD (about\u00a010\u00a0USD) is in your balance."]),
    R({ status: "wallet", plan_status: "failed", wallet_twd: 1188 }) + " ‖ " + R({ status: "wallet", plan_status: "ok", wallet_twd: 300 }));
  ok("② 策略價剛好等於方案價、方案開了策略沒成:錢包那筆是策略 ÷ 匯率(888 → about 29.6 USD),不誤當方案手訂價 30",
    J(run("en", "libBbLines(libBbRes(" + J({ strategy_id: 7, plan: true, plan_twd: 888, price_twd: 888, status: "wallet", plan_status: "ok", wallet_twd: 888, reason_code: "insufficient" }) + ", 7)).map(libBbText)"))
      === J(["Plan started, but the strategy wasn't bought. 888 TWD (about\u00a029.6\u00a0USD) is in your balance."]));
  ok("② 方案別處已開、策略也沒成:錢包那筆是方案＋策略(30 ＋ 10)", R({ status: "wallet", plan_status: "active", wallet_twd: 1188, reason_code: "insufficient" }) === J(["Plan started, but the strategy wasn't bought. 1,188 TWD (about\u00a040\u00a0USD) is in your balance."])); }
ok("② 刷了卡沒買成的金額照實(有卡 /purchase 與一步開通 card_checkout 都不四捨五入)", run("en", "libCardOut(200, { status: 'partial', amount_twd: 99.5 }).amount") === 99.5 && run("en", "libBbCharged({ amount_twd: 99.5 }).amount") === 99.5);
ok("② 換算括號裡是不斷行空白(about 與數字、數字與 USD 之間都不能斷):en 字串與 fxUsd", STRINGS_EN_FX() && !/ /.test(en("fxParen(10)").slice(2)) && !/ /.test(en("fxLine(10)")) && en("fxParen(10)") === " (about\u00a010\u00a0USD)");
ok("② 換算到 1 位小數是 0 的不出括號(不印 about\u00a00\u00a0USD)", en("fxParen(fxByRate(1)) + fxLine(fxByRate(1))") === "" && en("fxParen(fxByRate(2))") === " (about\u00a00.1\u00a0USD)");
ok("② 非整數售價照實寫到 2 位小數(api 照原值刷卡)", en("libTwd(99.5)") === "99.5 TWD" && en("libTwd(300)") === "300 TWD" && zh("libTwd(99.5)") === "99.5 TWD");
ok("② 錢包付的策略售價:無條件進位到 0.1、整數不帶 .0(同網頁 library_rules amount);餘額照舊 fxWallet 四捨五入", en("libWalletPrice(50)") === "1.7 USD" && en("libWalletPrice(30.01)") === "1.1 USD" && en("libWalletPrice(31)") === "1.1 USD" && en("libWalletPrice(30)") === "1 USD"
  && en("fxWallet(31)") === "1.0");
// Wei 11-30:同一支策略的外幣售價處處同一個數:列表／鈕(libPriceText)＝錢包付的框(libWalletPrice),跟網頁同一套(進位到 0.1)
ok("② 策略售價 en:列表價 = 錢包付的框(100 → 3.4、500 → 16.7、300 → 10 USD);zh 照舊原值 TWD",
  [[100, "3.4 USD"], [500, "16.7 USD"], [300, "10 USD"]].every(([n, w]) => en("libPriceText({ price: " + n + " })") === w && en("libWalletPrice(" + n + ")") === w)
  && zh("libPriceText({ price: 100 })") === "100 TWD", [100, 500, 300].map((n) => en("libPriceText({ price: " + n + " })") + "/" + en("libWalletPrice(" + n + ")")).join(" "));
ok("② 換算掛在金額那格裡(span.cf-fx);zh 不出", en("(() => { const d = libEl('dd', '', '300 TWD'); libFxUnder(d, libByRate(300)); return d.kids.length === 1 && d.kids[0].className === 'cf-fx' ? d.kids[0].textContent : null; })()") === "about\u00a010\u00a0USD"
  && zh("(() => { const d = libEl('dd', '', '300 TWD'); libFxUnder(d, libByRate(300)); return d.kids.length; })()") === 0);
// ③ 設定 › 帳號與方案那幾句吃 planVars 那一包(fx／fxx／fxv 換算括號、ph／ccy 方案價)
vm.runInContext(["planVars", "planMo", "planDate", "p3Prices", "p3On", "p3Live"].map((n) => cutFn(n === "p3Prices" || n === "p3On" || n === "p3Live" ? p3 : app, n)).join("\n")
  + "\nvar planTierLabel = () => 'Linux Basic', cur = 'blave', MP = {}, P3 = { q: null }, hasToken = true;", ctx);
const PUB = { trial: { days: 14, verify_amount: 10 }, plan: { v3_active: true, period_days: 30, annual_period_days: 365, v3: PV } };
const pvRun = (lang, acct, code) => { ctx.acct = acct; ctx.pub = PUB; return run(lang, "var v = planVars(); " + code); };
const AC = { v3_active: true, data_paths: {}, plan: { state: "running", tier: "agent", next_charge_twd: 888, paid_until: "2026-12-29T00:00:00+08:00", cycle: "monthly" }, verify_amount: 10, trial_days: 14 };
ok("③ planVars en:方案價讀手訂價(ph／ccy)、刷卡那一筆帶括號(fx／fxx／fxv)",
  pvRun("en", AC, "t('pv.d.plan.m', v)") === "Blave data comes with a Blave Agent plan (from 30 USD every 30 days). Without one, this app runs on public data only."
  && pvRun("en", AC, "t('pv.f.offer.v3', { ...v, v: v.vf })") === "Adding a card charges 10 TWD (about\u00a00.3\u00a0USD) to verify it, added to your balance. The trial lasts 14 days. Then the first period is 888 TWD (about\u00a030\u00a0USD), renewing every 30 days. Cancel during the trial and nothing is charged."
  && pvRun("en", AC, "t('pv.f.running.m', v)") === "Monthly 888 TWD (about\u00a030\u00a0USD) · next payment " + pvRun("en", AC, "v.u"), pvRun("en", AC, "t('pv.f.running.m', v)"));
ok("③ planVars zh:同幾句照舊(不帶括號、方案價寫 TWD)",
  pvRun("zh", AC, "t('pv.d.plan.m', v)") === pvRun("zh", AC, "t('pv.d.plan.m', { ...v, fx: undefined, ph: undefined, ccy: undefined })")
  && !/約|USD/.test(pvRun("zh", AC, "t('pv.f.offer.v3', { ...v, v: v.vf }) + t('pv.f.running.m', v) + t('pv.d.plan.m', v)")));
// ④ 實畫整個框:planv3.js 整支載入、library／app 切需要的函式;沒列到的全域一律是吞掉一切的假物件(只看框裡印了什麼)
(async () => {
  const mk = (tag) => ({ tag, className: "", textContent: "", kids: [], dataset: {}, attrs: {}, style: {}, classList: { add() {}, remove() {}, toggle() {} }, setAttribute(k, v) { this.attrs[k] = v; },
    append(...k) { this.kids.push(...k); }, appendChild(k) { this.kids.push(k); return k; }, prepend(k) { this.kids.unshift(k); }, addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }, contains() { return false; }, focus() {}, remove() {} });
  const real = { document: { documentElement: {}, createElement: mk, createDocumentFragment: () => mk("#frag"), querySelector: () => null, querySelectorAll: () => [], getElementById: () => mk("x"), addEventListener() {}, body: mk("body"), activeElement: null },
    console, Date, Math, JSON, Number, String, Object, Array, Map, Set, Intl, isNaN, isFinite, Promise, setTimeout, clearTimeout, RegExp, Error };
  const any = new Proxy(function () {}, { get: (o, k) => (k === Symbol.toPrimitive ? () => "" : k === "then" ? undefined : any), apply: () => any });
  const W = new Proxy(real, { has: () => true, get: (o, k) => (k in o ? o[k] : k === Symbol.unscopables ? undefined : any), set: (o, k, v) => { o[k] = v; return true; } });
  vm.createContext(W);
  const whole = (f) => read(path.join(R, f)).replace(/^(const|let) /gm, "var ");
  vm.runInContext(["strings.js", "i18n.js", "planv3.js"].map(whole).join("\n"), W);
  vm.runInContext(["libEl", "libTwd", "libWalletPrice", "libFxUnder", "libByRate", "libFxRate", "libFxPlan", "libFeeLine", "libBuyOneBox", "libPlanBox", "libPbSrc", "libJoin", "libAmount"].map((n) => cutFn(lib, n)).join("\n")
    + "\n" + /const libFx = [^\n]*/.exec(lib)[0].replace(/^const/, "var") + "\n" + /const LIB_PB_MSG = [^\n]*/.exec(lib)[0].replace(/^const/, "var")
    + "\nvar LIB = { last4: '4242' }, balLast = null, stratRefresh = () => Promise.resolve();\n" + ["balNum", "balNow", "applyLangChoice"].map((n) => cutFn(app, n)).join("\n"), W);
  const boxes = []; W.confirmBox = (o) => boxes.push(o); W.$ = () => mk("x"); W.acct = { v3_active: true, trial_gen: "v3" }; W.hasToken = true; W.cur = "blave"; W.window = { addEventListener() {}, blave: {} };
  W.pub = { plan: { v3_active: true, v3: Object.assign({ ai_credit: {} }, PV) } };
  const txt = (n) => (typeof n === "string" ? n : [n.textContent || ""].concat((n.kids || []).map(txt)).filter(Boolean).join(" | "));
  const last = () => boxes[boxes.length - 1];
  vm.runInContext('setLang("en")', W);
  // 加購框:合計列下一行讀手訂價(Linux 基本 ＋ 方案 = 48),框腳同一個金額不再換算
  const cell = { today_twd: 1440, today_kind: "full", next_twd: 1440, next_at: "2026-12-29T00:00:00", source: "card" };
  vm.runInContext("P3.q = " + J({ has_card: true, card_last4: "4242", trial: { active: false }, plan: { state: "none", paid_tier: null, unlaunched_tier: null }, machine: { state: "none" },
    addon_offer: { kind: "pay", tiers: [{ tier: "linux_starter", monthly: cell, annual: null }] }, paid_launch_left_today: 3 }) + "; P3.busy = false;", W);
  W.p3AddonBox(null);
  ok("④ 加購框 en:合計 1,440 TWD、下一行 about\u00a048\u00a0USD(手訂價);框腳同一筆不再帶括號;鈕只寫 TWD",
    /\| 1,440 TWD \| about\u00a048\u00a0USD/.test(txt(last().extra)) && !/\(about/.test(last().footWhere) && last().ok === "Pay 1,440 TWD and Start", txt(last().extra) + " ‖ " + last().footWhere);
  // 方案框(已綁卡付款、綁卡並付、錢包夠一期):大字手訂價,鈕上方那句寫實刷的 TWD 並換算
  W.p3AgentBox({ kind: "pay", price: 888, days: 30, src: "card", last4: "4242", aiPeriod: 300, pro: null }, null);
  const pay = txt(last().extra);
  ok("④ 方案框(刷卡)en:大字 30 USD / 30 days,鈕上方「888 TWD (about\u00a030\u00a0USD) is charged today to the card ending 4242.」,鈕 Pay 888 TWD",
    /30 \| USD \/ 30 days/.test(pay) && pay.includes("888 TWD (about\u00a030\u00a0USD) is charged today to the card ending 4242.") && last().ok === "Pay 888 TWD", pay);
  W.p3AgentBox({ kind: "pay", price: 888, days: 30, src: "wallet", aiPeriod: 300, pro: null }, null);
  ok("④ 方案框(錢包付)en:那句寫 888 TWD (about\u00a030\u00a0USD) 從錢包付", txt(last().extra).includes("888 TWD (about\u00a030\u00a0USD) is paid from your balance today."), txt(last().extra));
  W.p3AgentBox({ kind: "bindPay", price: 888, days: 30, wallet: true, aiPeriod: 300, pro: null }, null);
  ok("④ 方案框(綁卡並付、錢包也夠)en:鈕上方只寫綁卡今天刷 888 TWD (about\u00a030\u00a0USD);錢包那條路由框腳〔Pay From Balance〕講,句子不重講", txt(last().extra).includes("Adding your card charges 888 TWD (about\u00a030\u00a0USD) today.") && !/from your balance/.test(txt(last().extra)) && last().link && last().link.label === "Pay From Balance", txt(last().extra));
  W.pub.plan.v3.ai_credit = { auto_topup_min: 50, auto_topup_amount: 300 };
  W.p3AgentBox({ kind: "bindPay", price: 888, days: 30, wallet: false, aiPeriod: 300, pro: null }, null);
  ok("④ 方案框(綁卡並付)en:自動儲值那句看得到、帶門檻 USD 與 300 TWD 換算,不放泡泡", txt(last().extra).includes("Auto top-up after you add a card: when your balance is below 1.7\u00a0USD, your card adds 300 TWD (about\u00a010\u00a0USD).") && !/Auto top-up covers/.test(txt(last().extra)), txt(last().extra));
  W.pub.plan.v3.ai_credit = {};
  W.p3AgentBox({ kind: "bindPay", price: null, days: 30, wallet: false, aiPeriod: 300, pro: null }, null);
  ok("④ 方案框讀不到金額:不畫「null TWD」那句,鈕不寫金額", !/null/.test(txt(last().extra) + last().ok) && !/Adding your card charges/.test(txt(last().extra)), txt(last().extra) + " ‖ " + last().ok);
  W.p3AgentBox({ kind: "pay", price: null, days: 30, src: "card", last4: "4242", aiPeriod: 300, pro: null }, null);
  ok("④ 已綁卡框讀不到金額:不畫「null TWD is charged」那句", !/null/.test(txt(last().extra) + last().ok), txt(last().extra) + " ‖ " + last().ok);
  // 年繳:大字是年費的手訂價、單位是年(M13:年繳配錯幣別要紅)
  W.p3AgentBox({ kind: "pay", price: 8880, days: 30, cycle: "annual", src: "card", last4: "4242", aiPeriod: 300, pro: null }, null);
  ok("④ 方案框年繳 en:大字 300 | USD / year,鈕上方 8,880 TWD (about\u00a0300\u00a0USD)", /300 \| USD \/ year/.test(txt(last().extra)) && txt(last().extra).includes("8,880 TWD (about\u00a0300\u00a0USD) is charged today"), txt(last().extra));
  // 扣了錢、主機沒開成:補差額 ÷ 匯率、整期讀手訂價
  { const cards = []; W.faultCard = () => { const c = { el: mk("div"), b1: mk("button"), last: null, set(x) { this.last = x; } }; cards.push(c); return c; }; W.sysLz = (f) => f();
    W.p3Unlaunched(null, 317, true); W.p3Unlaunched(null, 1440, false);
    ok("④ 扣了錢沒開成機:補差額 317 TWD (about\u00a010.6\u00a0USD)、整期 1,440 TWD (about\u00a048\u00a0USD)", cards[0].last.text.includes("317 TWD (about\u00a010.6\u00a0USD)") && cards[1].last.text.includes("1,440 TWD (about\u00a048\u00a0USD)"), cards.map((c) => c.last.text).join(" ‖ "));
    W.faultCard = any; W.sysLz = any; }
  // 加購框付款回「扣了錢、主機沒開成」:那一格是補差額就 ÷ 匯率(呼叫端 p3AddonGo 要把 prorated 帶進 p3After)
  { const cards = []; W.faultCard = () => { const c = { el: mk("div"), b1: mk("button"), last: null, set(x) { this.last = x; } }; cards.push(c); return c; }; W.sysLz = (f) => f();
    W.window = { addEventListener() {}, blave: { plan3Addon: async () => ({ status: 500, body: { error_code: "LAUNCH_FAILED", charged_twd: 317 } }) } };
    const go = async (kind, total) => { vm.runInContext("P3.busy = false;", W); await W.p3AddonGo({ tier: "linux_premium", cycle: "monthly", total, src: "card", route: "charge", capped: false, kind: "pay", cell: { today_kind: kind, today_twd: total } }, null); };
    await go("prorated", 317);
    W.window.blave.plan3Addon = async () => ({ status: 500, body: { error_code: "LAUNCH_FAILED", charged_twd: 1440 } }); await go("full", 1440);
    ok("④ 加購框(p3AddonGo)扣了錢沒開成機:補差額那格 317 TWD (about 10.6 USD)、整期那格 1,440 TWD (about 48 USD)",
      cards.length === 2 && cards[0].last.text.includes("317 TWD (about\u00a010.6\u00a0USD)") && cards[1].last.text.includes("1,440 TWD (about\u00a048\u00a0USD)"), cards.map((c) => c.last && c.last.text).join(" ‖ "));
    W.faultCard = any; W.sysLz = any; W.window = { addEventListener() {}, blave: {} }; }
  // 付款成功的埋點:年繳記 plan_annual、月繳記 plan_monthly(M6:年繳記成月繳要紅)
  { const feats = []; W.trackFeature = (n) => feats.push(n); W.window = { addEventListener() {}, blave: { plan3AgentStart: async () => ({ status: 200, body: {} }) } };
    const go = async (cycle) => { vm.runInContext("P3.busy = false;", W); await W.p3AgentGo({ kind: "pay", price: cycle === "annual" ? 8880 : 888, src: "card", cycle, pro: null }, null, false); };
    await go("annual"); await go("monthly");
    ok("④ 方案框付款成功:年繳送 plan_annual、月繳送 plan_monthly", JSON.stringify(feats.filter((f) => /^plan_/.test(f))) === JSON.stringify(["plan_annual", "plan_monthly"]), JSON.stringify(feats));
    W.trackFeature = any; W.window = { addEventListener() {}, blave: {} }; }
  vm.runInContext('setLang("zh")', W);
  W.p3AgentBox({ kind: "bindPay", price: 888, days: 30, wallet: true, aiPeriod: 300, pro: null }, null);
  ok("④ 方案框 zh:綁卡並付不多那一句、大字照寫 TWD", !txt(last().extra).includes("綁卡今天刷") && /888 \| TWD／30 天/.test(txt(last().extra)), txt(last().extra));
  vm.runInContext('setLang("en")', W);
  // 一鍵購買框:錢包付外幣 1 位小數、刷卡 TWD＋下一行換算
  W.libBuyOneBox({ title: "S", id: 1, price: 50 }, { price: 50, source: "wallet" }, null);
  ok("④ 一鍵購買框(錢包付)en:售價與鈕 1.7 USD,沒有 TWD", /Price \| 1\.7 USD/.test(txt(last().extra)) && last().ok === "Pay 1.7 USD" && !/TWD/.test(txt(last().extra)), txt(last().extra) + " ‖ " + last().ok);
  W.libBuyOneBox({ title: "S", id: 1, price: 300 }, { price: 300, source: "card" }, null);
  ok("④ 一鍵購買框(刷卡)en:300 TWD、下一行 about\u00a010\u00a0USD,鈕 Pay 300 TWD", /Price \| 300 TWD \| .*about\u00a010\u00a0USD/.test(txt(last().extra)) && last().ok === "Pay 300 TWD", txt(last().extra));
  { const dl = last().extra.kids.find((k) => k.tag === "dl"), rows = dl ? dl.kids : [];
    ok("④ 一鍵購買框(刷卡)en:換算掛在售價那格底下,不在付款方式列、表外沒有另一行", rows.length === 2 && rows[0].kids[1].kids.length === 1 && rows[0].kids[1].kids[0].className === "cf-fx" && rows[1].kids[1].kids.length === 0
      && last().extra.kids.filter((k) => k !== dl).every((k) => !/about/.test(txt(k))), J(rows.map((r) => txt(r)))); }
  W.libPlanBox({ title: "S", id: 1, price: 300 }, { kind: "cardplan", price: 300, plan: 888, total: 1188, source: "card" }, null);
  ok("④ 方案＋策略框 en:合計換算 = 方案手訂價 30 ＋ 策略 300 ÷ 30 = about\u00a040\u00a0USD", txt(last().extra).includes("about\u00a040\u00a0USD"), txt(last().extra));
  { const dl = last().extra.kids.find((k) => k.tag === "dl"), rows = dl ? dl.kids : [], fxIn = (r) => r.kids[1].kids.filter((k) => k.className === "cf-fx").map((k) => k.textContent);
    ok("④ 方案＋策略框 en:換算掛在今天合計(1,188 TWD)那格底下,續扣列(888 TWD)不換算、表外也沒有另一行換算",
      rows.length === 2 && rows[0].kids[1].textContent === "1,188 TWD" && J(fxIn(rows[0])) === J(["about\u00a040\u00a0USD"]) && rows[1].kids[1].textContent === "888 TWD" && fxIn(rows[1]).length === 0
      && last().extra.kids.filter((k) => k !== dl).every((k) => !/about/.test(txt(k))), J(rows.map((r) => txt(r)))); }
  W.pub = { plan: { v3_active: true, v3: Object.assign({}, PV, { fx: null }) } };
  W.libPlanBox({ title: "S", id: 1, price: 300 }, { kind: "cardplan", price: 300, plan: 888, total: 1188, source: "card" }, null);
  ok("④ 外幣表讀不到:方案＋策略框不出換算(不把方案 ÷ 匯率)", !/about/.test(txt(last().extra)), txt(last().extra));
  W.pub = { plan: { v3_active: true, v3: Object.assign({ ai_credit: {} }, PV) } };
  // 換語言:zh 的整數 TWD 餘額當場重排成外幣
  vm.runInContext('setLang("zh"); balLast = "1,235"; P3.bal = { balance: 1234.56 };', W);
  W.applyLangChoice("en");
  ok("④ 換語言(zh → en):餘額字當場用原值重排成 41.2(不留 zh 的 1,235 配 USD)", vm.runInContext("balLast", W) === "41.2", vm.runInContext("balLast", W));
  W.applyLangChoice("zh");
  ok("④ 換回 zh:餘額字回 1,235", vm.runInContext("balLast", W) === "1,235", vm.runInContext("balLast", W));
})().then(() => {
console.log(bad ? `\n${bad} 項沒過` : "\nALL PASS");
process.exit(bad ? 1 : 0);
}).catch((e) => { console.error(e); process.exit(1); });
