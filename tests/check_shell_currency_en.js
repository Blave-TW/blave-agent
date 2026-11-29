/* 外語面幣別的實畫(en,lib.fxRate = 30;zh 對照):手訂價對照、換算格式、各家族一句。不起 Electron。跑法:node tests/check_shell_currency_en.js
 * 靜態那一半(字串歸類、{fx} 有沒有傳)在 check_shell_currency.js。 */
const fs = require("fs"), path = require("path"), vm = require("vm");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
let bad = 0;
const ok = (name, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + name + (c || info === undefined ? "" : "\n      " + info)); if (!c) bad++; };
const read = (f) => fs.readFileSync(f, "utf8"), J = JSON.stringify;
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
  + ["libAmount", "libTwd", "libWalletPrice", "libBbText", "libByRate", "libFxRate", "libFxPlan", "libFxLine", "libEl"].map((n) => cutFn(lib, n)).join("\n") + "\n"
  + /const libFx = [^\n]*/.exec(lib)[0].replace(/^const/, "var") + "\n" + cutFn(app, "balNum"), ctx);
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
  en("p3T('p3.a.trialSub', { at: '2026-12-13T00:00:00', d: 30, p: 888, fx: p3FxHand(888) })") === "888 TWD every 30 days (about 30 USD) from 12/13. Cancel before then to pay nothing."
  && en("p3T('p3.a.verifyLine', { v: 10, fx: fxParen(fxByRate(10)) })") === "Today: a 10 TWD (about 0.3 USD) card check, added to your balance.");
ok("② 門檻＋儲值:門檻 USD、儲值那筆 TWD＋換算(p3T 自己補);AI 超額 USD;zh 照舊",
  en("p3T('p3.set.topupTip', { lo: 50, a: 300 })") === "Below 1.7 USD, your card on file adds 300 TWD (about 10 USD)."
  && en("p3T('p3.set.over', { o: 123.4 })") === "4.1 USD over this period, paid from your balance."
  && zh("p3T('p3.set.over', { o: 123.4 })") === zh("t('p3.set.over', { o: '123' })") && zh("p3T('p3.set.topupTip', { lo: 50, a: 300 })") === zh("t('p3.set.topupTip', { lo: '50', a: '300' })"));
ok("② 加購框合計列下一行:整期讀手訂價、補差額 ÷ 匯率", en("fxLine(p3Hand(1440))") === "about 48 USD" && en("fxLine(fxByRate(317))") === "about 10.6 USD");
ok("② 策略庫結果句:錢包付寫外幣、刷卡寫 TWD＋換算;含方案那一期的讀手訂價",
  en("libBbText({ key: 'lib.pb.doneWallet', p: 50 })") === "Paid 1.7 USD from your balance."
  && en("libBbText({ key: 'lib.pb.doneCard', p: 300 })") === "Charged 300 TWD (about 10 USD) to your card."
  && en("libBbText({ key: 'lib.bb.planFail', p: 888 })") === "The plan didn't start. 888 TWD (about 30 USD) is in your balance."
  && zh("libBbText({ key: 'lib.pb.doneWallet', p: 50 })") === zh("t('lib.pb.doneWallet', { p: '50 TWD' })"), en("libBbText({ key: 'lib.pb.doneWallet', p: 50 })"));
ok("② 換算到 1 位小數是 0 的不出括號(不印 about 0 USD)", en("fxParen(fxByRate(1)) + fxLine(fxByRate(1))") === "" && en("fxParen(fxByRate(2))") === " (about 0.1 USD)");
ok("② 非整數售價照實寫到 2 位小數(api 照原值刷卡)", en("libTwd(99.5)") === "99.5 TWD" && en("libTwd(300)") === "300 TWD" && zh("libTwd(99.5)") === "99.5 TWD");
ok("② 錢包類餘額與錢包付的售價:1 位小數(同設定頁)", en("libWalletPrice(50)") === "1.7 USD" && en("libWalletPrice(30.01)") === "1.1 USD");
ok("② 一鍵購買框刷卡那一列下的換算行;zh 不出", en("libFxLine(libByRate(300)).textContent") === "about 10 USD" && zh("libFxLine(libByRate(300))") === null);
// ③ 設定 › 帳號與方案那幾句吃 planVars 那一包(fx／fxx／fxv 換算括號、ph／ccy 方案價)
vm.runInContext(["planVars", "planMo", "planDate", "p3Prices", "p3On", "p3Live"].map((n) => cutFn(n === "p3Prices" || n === "p3On" || n === "p3Live" ? p3 : app, n)).join("\n")
  + "\nvar planTierLabel = () => 'Linux Basic', cur = 'blave', MP = {}, P3 = { q: null }, hasToken = true;", ctx);
const PUB = { trial: { days: 14, verify_amount: 10 }, plan: { v3_active: true, period_days: 30, annual_period_days: 365, v3: PV } };
const pvRun = (lang, acct, code) => { ctx.acct = acct; ctx.pub = PUB; return run(lang, "var v = planVars(); " + code); };
const AC = { v3_active: true, data_paths: {}, plan: { state: "running", tier: "agent", next_charge_twd: 888, paid_until: "2026-12-29T00:00:00+08:00", cycle: "monthly" }, verify_amount: 10, trial_days: 14 };
ok("③ planVars en:方案價讀手訂價(ph／ccy)、刷卡那一筆帶括號(fx／fxx／fxv)",
  pvRun("en", AC, "t('pv.d.plan.m', v)") === "Blave data comes with a Blave Agent plan (from 30 USD every 30 days). Without one, this app runs on public data only."
  && pvRun("en", AC, "t('pv.f.offer.v3', { ...v, v: v.vf })") === "Adding a card charges 10 TWD (about 0.3 USD) to verify it, added to your balance. The trial lasts 14 days. Then the first period is 888 TWD (about 30 USD), renewing every 30 days. Cancel during the trial and nothing is charged."
  && pvRun("en", AC, "t('pv.f.running.m', v)") === "Monthly 888 TWD (about 30 USD) · next payment " + pvRun("en", AC, "v.u"), pvRun("en", AC, "t('pv.f.running.m', v)"));
ok("③ planVars zh:同幾句照舊(不帶括號、方案價寫 TWD)",
  pvRun("zh", AC, "t('pv.d.plan.m', v)") === pvRun("zh", AC, "t('pv.d.plan.m', { ...v, fx: undefined, ph: undefined, ccy: undefined })")
  && !/約|USD/.test(pvRun("zh", AC, "t('pv.f.offer.v3', { ...v, v: v.vf }) + t('pv.f.running.m', v) + t('pv.d.plan.m', v)")));
// ④ 實畫整個框:planv3.js 整支載入、library／app 切需要的函式;沒列到的全域一律是吞掉一切的假物件(只看框裡印了什麼)
{
  const mk = (tag) => ({ tag, className: "", textContent: "", kids: [], dataset: {}, attrs: {}, style: {}, classList: { add() {}, remove() {}, toggle() {} }, setAttribute(k, v) { this.attrs[k] = v; },
    append(...k) { this.kids.push(...k); }, appendChild(k) { this.kids.push(k); return k; }, prepend(k) { this.kids.unshift(k); }, addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }, contains() { return false; }, focus() {}, remove() {} });
  const real = { document: { documentElement: {}, createElement: mk, createDocumentFragment: () => mk("#frag"), querySelector: () => null, querySelectorAll: () => [], getElementById: () => mk("x"), addEventListener() {}, body: mk("body"), activeElement: null },
    console, Date, Math, JSON, Number, String, Object, Array, Map, Set, Intl, isNaN, isFinite, Promise, setTimeout, clearTimeout, RegExp, Error };
  const any = new Proxy(function () {}, { get: (o, k) => (k === Symbol.toPrimitive ? () => "" : k === "then" ? undefined : any), apply: () => any });
  const W = new Proxy(real, { has: () => true, get: (o, k) => (k in o ? o[k] : k === Symbol.unscopables ? undefined : any), set: (o, k, v) => { o[k] = v; return true; } });
  vm.createContext(W);
  const whole = (f) => read(path.join(R, f)).replace(/^(const|let) /gm, "var ");
  vm.runInContext(["strings.js", "i18n.js", "planv3.js"].map(whole).join("\n"), W);
  vm.runInContext(["libEl", "libTwd", "libWalletPrice", "libFxLine", "libByRate", "libFxRate", "libFxPlan", "libFeeLine", "libBuyOneBox", "libPlanBox", "libPbSrc", "libJoin", "libBbTopup", "libAmount"].map((n) => cutFn(lib, n)).join("\n")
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
  ok("④ 加購框 en:合計 1,440 TWD、下一行 about 48 USD(手訂價);框腳同一筆不再帶括號;鈕只寫 TWD",
    /\| 1,440 TWD \| about 48 USD/.test(txt(last().extra)) && !/\(about/.test(last().footWhere) && last().ok === "Pay 1,440 TWD and Start", txt(last().extra) + " ‖ " + last().footWhere);
  // 方案框(已綁卡付款、綁卡並付、錢包夠一期):大字手訂價,鈕上方那句寫實刷的 TWD 並換算
  W.p3AgentBox({ kind: "pay", price: 888, days: 30, src: "card", last4: "4242", aiPeriod: 300, pro: null }, null);
  const pay = txt(last().extra);
  ok("④ 方案框(刷卡)en:大字 30 USD / 30 days,鈕上方「888 TWD (about 30 USD) is charged today to the card ending 4242.」,鈕 Pay 888 TWD",
    /30 \| USD \/ 30 days/.test(pay) && pay.includes("888 TWD (about 30 USD) is charged today to the card ending 4242.") && last().ok === "Pay 888 TWD", pay);
  W.p3AgentBox({ kind: "pay", price: 888, days: 30, src: "wallet", aiPeriod: 300, pro: null }, null);
  ok("④ 方案框(錢包付)en:那句寫 888 TWD (about 30 USD) 從錢包付", txt(last().extra).includes("888 TWD (about 30 USD) is paid from your balance today."), txt(last().extra));
  W.p3AgentBox({ kind: "bindPay", price: 888, days: 30, wallet: true, aiPeriod: 300, pro: null }, null);
  ok("④ 方案框(綁卡並付、錢包也夠)en:鈕上方寫綁卡今天刷 888 TWD (about 30 USD),也可以從錢包付", txt(last().extra).includes("Adding your card charges 888 TWD (about 30 USD) today, or pay it from your balance."), txt(last().extra));
  vm.runInContext('setLang("zh")', W);
  W.p3AgentBox({ kind: "bindPay", price: 888, days: 30, wallet: true, aiPeriod: 300, pro: null }, null);
  ok("④ 方案框 zh:綁卡並付不多那一句、大字照寫 TWD", !txt(last().extra).includes("綁卡今天刷") && /888 \| TWD／30 天/.test(txt(last().extra)), txt(last().extra));
  vm.runInContext('setLang("en")', W);
  // 一鍵購買框:錢包付外幣 1 位小數、刷卡 TWD＋下一行換算
  W.libBuyOneBox({ title: "S", id: 1, price: 50 }, { price: 50, source: "wallet" }, null);
  ok("④ 一鍵購買框(錢包付)en:售價與鈕 1.7 USD,沒有 TWD", /Price \| 1\.7 USD/.test(txt(last().extra)) && last().ok === "Pay 1.7 USD" && !/TWD/.test(txt(last().extra)), txt(last().extra) + " ‖ " + last().ok);
  W.libBuyOneBox({ title: "S", id: 1, price: 300 }, { price: 300, source: "card" }, null);
  ok("④ 一鍵購買框(刷卡)en:300 TWD、下一行 about 10 USD,鈕 Pay 300 TWD", /Price \| 300 TWD \| .*about 10 USD/.test(txt(last().extra)) && last().ok === "Pay 300 TWD", txt(last().extra));
  W.libPlanBox({ title: "S", id: 1, price: 300 }, { kind: "cardplan", price: 300, plan: 888, total: 1188, source: "card" }, null);
  ok("④ 方案＋策略框 en:合計換算 = 方案手訂價 30 ＋ 策略 300 ÷ 30 = about 40 USD", txt(last().extra).includes("about 40 USD"), txt(last().extra));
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
}
console.log(bad ? `\n${bad} 項沒過` : "\nALL PASS");
process.exit(bad ? 1 : 0);
