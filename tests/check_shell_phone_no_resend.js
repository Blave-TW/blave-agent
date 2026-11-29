// 手機那一輪失敗:電腦上的錯誤卡不出〔再送一次〕、按到也不送。舊碼 resendLast 送的是 lastUserText——上一輪電腦前那句,
// 可能是另一道下單指令。改送手機那句也不行:手機那邊可能已經自己重送,同一句會跑兩次。
// 卡上的鈕現在綁那一輪的記錄(turnRec;spec desktop-turn-failed §4):手機那一輪的記錄沒有原句,上一輪電腦前那張卡仍送它自己那句。
// 照原文切出 tabsOnEvent 與重送那幾支實跑。跑法:node tests/check_shell_phone_no_resend.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const app = fs.readFileSync(path.join(R, "app.js"), "utf8"), ct = fs.readFileSync(path.join(R, "chattabs.js"), "utf8");
const fnOf = (src, name) => { const i = src.search(new RegExp("(async )?function " + name + "\\(")); if (i < 0) throw new Error("找不到 " + name); return src.slice(i, src.indexOf("\n}", i) + 2); };
const lineOf = (src, re) => { const m = src.match(re); return m ? m[0] : ""; };
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };

const sent = [];
const env = {
  T: { sid: "s1" }, CS: { main: new Map() }, MP: { model: null }, t: (k) => k,
  tabsOf: () => env.T, tabsQueued() {}, tabsPaint() {}, withTab: (_T, fn) => fn(), busyStart() {}, busySendTell() {}, envCloudGated: () => false, $: () => ({ focus() {} }), sysLz: (fn) => fn(),
  submitMessage: (msg) => { sent.push(msg); return Promise.resolve(true); },
};
// canResend 是單行函式:fnOf 從它切到下一個 "\n}"(recGated 的結尾),中間的 resendLast、recNew、recCan 都在這一段裡
const names = ["canResend", "resendRec", "resendState", "resendSecond"].concat(/function turnFresh\(/.test(app) ? ["turnFresh"] : []);
const vars = "var running = false, turnSeq = 0, turnSeqMine = 0, liveBubble = null, faultShown = false, turnLimit = false, turnChanged = false, pendingErr = [], turnAiBubbles = [], turnFaultEl = null,"
  + " turnModel = null, turnGotReply = false, turnErrored = false, turnFaulted = false, turnCap = false, turnCards = [], turnBubble = null, turnHadTool = false, lastUserTyped = true, lastUserText = '幫我市價買 0.1 BTC', lastUserAttachments = [], turnDone = false, turnRaw = '', turnAsk = false, turnOwn = null, turnEnv = 'local', turnFromKf = null,"
  + " turnRec = { mine: true, text: '幫我市價買 0.1 BTC', attachments: [], note: null, typed: true, viewing: { env: 'local' }, handoff: false, kf: null, cards: [], kfEl: null };";
const S = new Function("env", "with (env) { " + vars + "\n" + lineOf(app, /^const resendable = [^\n]*/m) + "\n" + names.map((n) => fnOf(app, n)).join("\n") + "\n" + fnOf(ct, "tabsOnEvent")
  + "\nreturn { ev: tabsOnEvent, end: () => { running = false; }, resendLast, resendRec, resendState, resendSecond, rec: () => turnRec }; }")(env);

const deskRec = S.rec();   // 上一輪電腦前那句的記錄(那一輪的卡拿著它)
S.ev({ sid: "s1", type: "started" }); S.end();
(async () => {
  const phoneRec = S.rec();   // 手機那一輪畫的卡綁的是這一份
  ok("手機那一輪開跑:這一輪的記錄換成新的一份,不是這個畫面送出的、沒有原句", phoneRec !== deskRec && phoneRec.mine === false && phoneRec.text === "", phoneRec);
  await S.resendLast();
  ok("手機那一輪失敗後按〔再送一次〕:不送出上一輪電腦前那句", sent.length === 0, sent);
  await S.resendRec(phoneRec);
  ok("綁手機那一輪記錄的鈕就算被按到也不送", sent.length === 0, sent);
  const st = S.resendState({ set() {}, rec: phoneRec }, "可以了");
  ok("錯誤卡(resendState)不出〔再送一次〕鈕", !st.label && !st.on, st.label);
  const sec = S.resendSecond({ rec: phoneRec });
  ok("額度卡的第二顆〔再送一次〕也不出", !(sec && sec.label), sec && sec.label);
  // 對照組:同一支函式,綁電腦前那一輪記錄的卡照樣有鈕,送的是它自己那句(證明上面不是因為函式壞了才沒鈕)
  const st0 = S.resendState({ set() {}, rec: deskRec }, "可以了"), sec0 = S.resendSecond({ rec: deskRec });
  await st0.on();
  ok("對照:上一輪電腦前那張卡仍有〔再送一次〕,按了送那一輪自己的句子", st0.label === "fault.resend" && !!(sec0 && sec0.label) && sent.length === 1 && sent[0] === "幫我市價買 0.1 BTC", [st0.label, sent]);
  console.log(red ? "\n" + red + " FAIL" : "\nall PASS");
  process.exit(red ? 1 : 0);
})();
