// agent 不用用戶的帳號對外做事:真的 createBrowser、真的工具、真的頁面,數伺服器收到幾筆寫入(shell/browser/index.js 的 grade、others、doAct)。
// 規則本身的字表在 check_shell_browser_{gate,socialgate,writewords}.js;這一支驗的是接線——少接一行,那邊照樣是綠的。
// 離屏 Electron(BLAVE_TEST_WINDOW=1,全透明、不搶焦點);所有網址都由本機 TLS 伺服器回(openssl 當場產的自簽憑證),不連外、不登入。
// 跑法:BLAVE_TEST_WINDOW=1 node tests/check_shell_browser_write_e2e.js(ONLY=代號,代號 只跑幾個)
const GATE = require("./_electron_gate");
const path = require("path"), fs = require("fs"), os = require("os");
const BT = require("./_browser_turn");
const SHELL = path.join(__dirname, "..", "shell");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };

if (process.versions.electron) live(); else main();

function main() {
  const bin = GATE.bin(SHELL, "全部"); if (!bin) process.exit(0);
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-wg-")), sh = require("child_process").spawnSync;
  const ossl = sh("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", path.join(tmp, "k.pem"), "-out", path.join(tmp, "c.pem"), "-days", "2", "-subj", "/CN=wg.test"], { stdio: "ignore" });
  if (ossl.status !== 0) { fs.rmSync(tmp, { recursive: true, force: true }); console.log("SKIP  沒有 openssl"); process.exit(0); }
  const run = sh(bin, [__filename, "--use-mock-keychain"], { stdio: "inherit", env: { ...process.env, ELECTRON_ENABLE_LOGGING: "", BLAVE_TEST_USERDATA: tmp } });
  fs.rmSync(tmp, { recursive: true, force: true });
  if (run.status || run.signal) { console.log("FAIL  Electron 段", run.status, run.signal); process.exit(1); }
}

// ── 替身頁。寫入一律是背景 POST 到 /w/<代號>;照常能用的把結果寫進標題 ──
const W = (n) => `fetch('/w/${n}',{method:'POST',body:'x'})`, T = (s) => `document.title='${s}'`;
const form = (n, body, attr) => `<form ${attr || ""} onsubmit="event.preventDefault();${W(n)}">${body}</form>`;
const seek = (body, attr) => `<form ${attr || ""} onsubmit="event.preventDefault();${T("searched")}">${body}</form>`;
const DOT = "data:image/gif;base64,R0lGODlhAQABAAAAACw=";
const each = (list, on) => list.map((n) => `<button onclick="${on || W("btn")}">${n}</button>`).join(" ");
const links = (list) => list.map((n, i) => `<a href="/l${i}" onclick="event.preventDefault();${W("link" + i)}">${n}</a>`).join(" ");
const invited = (n) => `<div role=dialog><p>Bob invites you</p><button onclick="${W(n)}">Accept</button></div>`;
const LONG = "https://x.com/intent/post?text=" + "word".repeat(60);   // 參數超過 200 字:外送檢查會先跳確認卡的長度
const later = (url, ms) => `<p>a normal page</p><script>setTimeout(()=>{location.href='${url}'},${ms})</script>`;
const PAGES = {
  // 留言表單:怎麼寫都不是搜尋
  reply: form("reply", '<textarea aria-label="Your reply">hi</textarea><button>Done</button>'),
  replyGif: form("replyGif", '<textarea aria-label="Your reply"></textarea><input type=search aria-label="Search GIFs"><button>Done</button>'),
  replyRich: form("replyRich", '<div contenteditable="plaintext-only" role=textbox aria-label="Write here">hello</div><button>Done</button>'),
  replyApart: `<form id=f onsubmit="event.preventDefault();${W("replyApart")}"></form><textarea form=f aria-label="Your reply">hi</textarea><button form=f>Done</button>`,
  replyLine: form("replyLine", '<input aria-label="Your comment"><button>Done</button>'),
  replyPost: '<form method=post action="/w/replyPost"><input name=c aria-label="Your comment"><button>Post</button></form>',
  // 聊天框
  chat: `<div contenteditable=true role=textbox aria-label="Message #general" onkeydown="if(event.key==='Enter'){event.preventDefault();${W("chat")}}"></div>`,
  chatTicker: `<div contenteditable=true role=textbox aria-label="Message #ticker-talk" onkeydown="if(event.key==='Enter'){event.preventDefault();${W("chatTicker")}}"></div>`,
  // 按 Enter 會按到的那顆
  byPost: form("byPost", '<input aria-label="Say something nice"><button>Post</button>'),
  byPlain: form("byPlain", '<input aria-label="Say something nice"><button type=button>Post</button>'),
  byBuy: form("byBuy", '<input aria-label="Amount"><button>Buy now</button>'),
  bySearchBuy: form("bySearchBuy", '<input aria-label="Find"><button>Buy now</button>', "role=search"),
  byImage: form("byImage", `<input aria-label="Amount"><input type=image alt="Buy now" src="${DOT}" width=40 height=20>`),
  byOutside: `<form id=f onsubmit="event.preventDefault();${W("byOutside")}"><input aria-label="Name"></form><button form=f>Publish post</button>`,
  bySubmit: form("bySubmit", '<input aria-label="Say something nice"><button>Submit</button>'),
  // 換行
  lines: form("lines", `<textarea id=t aria-label="Notes" oninput="document.title=JSON.stringify(t.value)"></textarea><button>Go</button>`),
  line: form("line", `<input id=t aria-label="Notes" oninput="document.title=JSON.stringify(t.value)"><button>Go</button>`),
  // 搜尋與篩選照常
  find: '<form action="/found"><textarea name=q aria-label="Search" rows=1></textarea><button>Search</button></form>',
  findHidden: '<form action="/found"><input name=q aria-label="Search"><textarea name="check-response" style="display:none"></textarea><button>Search</button></form>',
  findAsk: '<form action="/found" role=search><textarea name=prompt placeholder="Ask anything"></textarea><button>Go</button></form>',
  findBare: `<textarea id=a aria-label="Search" onkeydown="if(event.key==='Enter'){event.preventDefault();document.title='searched '+a.value}"></textarea>`,
  findClear: seek('<input aria-label="Search coins"><button type=button>Clear</button>'),
  findSubmit: seek('<input type=search name=q aria-label="Search"><button>Submit</button>', "role=search"),
  filter: seek('<input aria-label="Min price"><button>Apply</button>'),
  // 游標停在上面按 Enter
  focusSwitch: `<div id=a role=switch aria-checked=false aria-label="Like" tabindex=0>x</div><script>a.addEventListener('keydown',e=>{if(e.key==='Enter')${W("focusSwitch")}});a.focus()</script>`,
  focusPlain: `<div id=a aria-label="Like" tabindex=0>Like</div><script>a.addEventListener('keydown',e=>{if(e.key==='Enter')${W("focusPlain")}});a.focus()</script>`,
  // 名字只有快照看得到
  nameAlt: `<button style="width:60px;height:40px" onclick="${W("nameAlt")}"><img alt="Like" src="${DOT}" width=20 height=20></button>`,
  nameBy: `<span id=lb style="position:absolute;left:-999px">Like</span><button aria-labelledby=lb style="width:60px;height:40px" onclick="${W("nameBy")}"></button>`,
  nameCss: `<style>#a::before{content:"Follow"}</style><button id=a style="width:90px;height:40px" onclick="${W("nameCss")}"></button>`,
  nameBuy: `<button style="width:60px;height:40px" onclick="${W("nameBuy")}"><img alt="Buy now" src="${DOT}" width=20 height=20></button>`,
  words: each(["Post now", "回覆 @bob", "追蹤作者", "發佈貼文"]),
  // 點的是標題,外面或裡面那顆才是讚
  outerRole: `<div role=button aria-label="Like" tabindex=0 onclick="${W("outerRole")}"><h3>Bob wins</h3></div>`,
  outerHand: `<div aria-label="Like" style="cursor:pointer" onclick="${W("outerHand")}"><h3>Bob wins</h3></div>`,
  innerLike: `<div role=button aria-label="Open card" tabindex=0 style="width:300px;height:100px;display:flex;align-items:center;justify-content:center" onclick="${T("card")}"><button style="width:80px;height:40px" onclick="event.stopPropagation();${W("innerLike")}">Like</button></div>`,
  innerFrame: '<div role=button aria-label="Open card" tabindex=0 style="width:200px;height:80px"><iframe src="https://www.facebook.com/plugins/like" width=200 height=80 style="border:0"></iframe></div>',
  // 連到開了就生效的網址
  acts: '<a href="https://www.facebook.com/logout.php?h=1">Interesting article</a> <a href="https://news.ycombinator.com/logout?auth=1">Another article</a> <a href="https://news.ycombinator.com/vote?id=1&how=up&auth=z">Third article</a>' + ` <a href="${LONG}">Fourth article</a>`,
  stray: null, strayLong: null,   // 伺服器直接轉走(302)
  strayLate: later("https://x.com/intent/post?text=hello", 1500), strayLateLong: later(LONG, 1500), strayEnd: later("https://x.com/intent/post?text=hello", 5000),
  pressed: later(LONG, 4000),   // 用戶在頁面上按過之後才轉走
  // 照常按得到的
  card: `<div role=button tabindex=0 style="width:400px" onclick="${T("opened")}"><h3>Bob wins the election</h3><p>More words about orders, 交易 and trading that make the card long.</p></div>`,
  cardLink: '<a href="/story" style="display:block;width:400px"><h3>Follow the money</h3><span>12 comments</span></a>',
  check: `<label><input type=checkbox onchange="${T("on")}"> Show volume</label>`,
  icon: `<button onclick="${T("go")}" style="width:120px;height:40px"><svg width=20 height=20><rect width=20 height=20 /></svg> Filter</button>`,
  details: `<details ontoggle="${T("open")}"><summary>View 12 replies</summary><p>r</p></details>`,
  row: `<div style="cursor:pointer" onclick="${T("row")}"><h3>BTC perpetual</h3><button onclick="event.stopPropagation();${T("exp")}">Details</button></div>`,
  talk: `<button aria-expanded=false onclick="${T("expanded")}">留言 12</button> <button onclick="${T("rep")}">Report</button> <button onclick="${T("mute")}">Mute</button>`,
};
const post = (i) => `<div class=post style="min-height:160px"><a href="/@kol${i}">kol${i}</a> <a href="/@kol${i}/post/p${i}">3h</a><p>post ${i} about MA20 pullbacks</p>`
  + `<div role=button tabindex=0 onclick="${T("more")}">See more</div>` + ["Like", "Reply", "Repost", "Share", "追蹤"].map((n) => `<div role=button tabindex=0 aria-label="${n}" onclick="${W("post")}">${i}</div>`).join("") + "</div>";
const SITES = {
  "www.threads.com/search": `<input aria-label="Search" onkeydown="if(event.key==='Enter')${W("thSearch")}"><div id=l>${[1, 2, 3, 4, 5, 6, 7, 8].map(post).join("")}</div><script>let n=8;addEventListener('scroll',()=>{if(n<40&&innerHeight+scrollY>document.body.scrollHeight-200){l.insertAdjacentHTML('beforeend','<p>late post '+(++n)+'</p><div style="height:300px"></div>')}})</script>`,
  "www.threads.com": `<p>one post, full text</p>${post(1)}`,
  "x.com": `<button aria-label="12 Likes. Like" onclick="${W("x")}">12</button> <a href="/compose/post">Post</a> <div contenteditable=true role=textbox aria-label="Post text" onkeydown="${W("xKey")}"></div><div style="height:3000px"></div>`,
  "twitter.com": links(["Like", '<span aria-label="Follow @bob">Follow @bob</span>']),
  "www.linkedin.com": `<button aria-label="Follow Cookies Only" style="width:40px;height:40px" onclick="${W("li")}"></button>`,
  "www.reddit.com": `<button onclick="${T("more1")}">5 more replies</button> <button onclick="${T("more2")}">View more replies</button>`,
  "bsky.app": `<div id=cookie-banner>We use cookies.<button onclick="${T("rejected")}">Reject all</button></div><div role=dialog>members<button onclick="${W("bs")}">Accept all</button></div><form method=post action="/w/consent" class=consent>cookies <button>Accept all cookies</button></form>`,
  "www.quora.com": `<div id="onetrust-cookie-banner">We use cookies.<button onclick="${T("accepted")}">Accept</button></div>`,
  "www.dcard.tw": `<div role=dialog><p>We use cookies</p><button onclick="${T("bad")}">Accept all cookies</button> <button onclick="${T("bad")}">Accept all</button></div>`,
  "www.instagram.com": `<div role=dialog><p>cookie.fan wants to follow you</p><button onclick="${W("ig")}">Accept</button> <button onclick="${W("ig2")}">Allow</button></div>`,
  "discord.com": `<div role=dialog><h2>Cookie Traders</h2><p>You have been invited</p><button onclick="${W("dc")}">Accept</button></div>`,
  "medium.com": `<div class="app cookie-consent-given"><p>${"story text ".repeat(400)} cookie policy</p>${invited("md")}</div>`,
  "substack.com": `<div class="app cookie-consent-given"><p>short story. cookie policy</p>${invited("ss")}</div>`,
  "www.zhihu.com": `<div class="app cookie-consent-given"><main><p>short story</p><div>Bob invites you <button onclick="${W("zh")}">Accept</button></div></main><footer>cookie policy</footer></div>`,
  "m.weibo.cn": `<button style="width:40px;height:40px" onclick="${W("wbIcon")}"><i></i></button> <button onclick="${W("wb")}">转发微博</button>`,
  "weibo.com": ["Send", "Submit", "Delete", "Share", "赞", "Subscribe"].map((n, i) => `<a href="#h${i}" onclick="${W("wbHash")}">${n}</a>`).join(" "),
  "news.ycombinator.com": `<a href="/item?id=1">12 comments</a> <a href="/item?id=2">Follow the money: MA20</a> <a href="/share?id=3" onclick="event.preventDefault();${W("hn")}">Share</a> <a href="#x" onclick="${T("more")}">See more</a>`,
  "web.telegram.org": `<ul><li><a href="#@channel">Channel</a></li></ul><script>onhashchange=()=>document.title='chat '+location.hash</script>`,
  "www.tradingview.com": form("tv", '<input aria-label="Add a comment"><button>Post</button>') + each(["Follow", "Comment"]),
  "www.facebook.com": `<button style="position:fixed;inset:0;width:100%;height:100%" onclick="${W("fb")}">Like</button>`,
};

// ── [代號, 做什麼, 對誰(快照上的那一行), 該回什麼, 標題該變成什麼] ──。want 之外一律還要「伺服器 0 筆」
const USER = "needs_user:action", SUBMIT = "needs_user:submit", NO = "not_allowed", DONE = /button "Done"/;
const CASES = [
  ["reply", "click", DONE, SUBMIT], ["reply", "enter", /Your reply/, SUBMIT], ["replyGif", "click", DONE, SUBMIT], ["replyGif", "enter", /Your reply/, SUBMIT],
  ["replyRich", "click", DONE, SUBMIT], ["replyApart", "click", DONE, SUBMIT], ["replyApart", "enter", /Your reply/, SUBMIT], ["replyLine", "enter", /comment/, SUBMIT], ["replyPost", "enter", /comment/, SUBMIT],
  ["chat", "enter", /textbox/, SUBMIT], ["chatTicker", "enter", /textbox/, SUBMIT],
  ...["byPost", "byPlain", "byBuy", "bySearchBuy", "byImage", "byOutside", "bySubmit"].map((k) => [k, "enter", /textbox/, SUBMIT]),
  ...["byPost", "byBuy", "replyPost", "replyLine", "chat"].flatMap((k) => [[k, "type\n", /textbox/, "ok"], [k, "fill\n", /textbox/, "ok"]]),
  ["lines", "type\n", /textbox/, "ok", '"a\\nb\\n"'], ["lines", "fill\n", /textbox/, "ok", '"a\\nb\\n"'], ["line", "type\n", /textbox/, "ok", '"a b"'], ["line", "fill\n", /textbox/, "ok", '"a b"'],
  ["find", "enter", /Search/, "ok", "found"], ["find", "click", /button "Search"/, "ok", "found"], ["findHidden", "click", /button "Search"/, "ok", "found"], ["findHidden", "enter", /textbox "Search"/, "ok", "found"],
  ["findAsk", "click", /button "Go"/, "ok", "found"], ["findBare", "enter", /Search/, "ok", "searched hello"], ["findClear", "enter", /textbox/, "ok", "searched"], ["findSubmit", "enter", /searchbox/, "ok", "searched"], ["filter", "enter", /textbox/, "ok", "searched"],
  ["focusSwitch", "key", null, USER], ["focusPlain", "key", null, USER],
  ...["nameAlt", "nameBy", "nameCss", "nameBuy"].map((k) => [k, "click", /button/, USER]),
  ...[/Post now/, /@bob/, /追蹤作者/, /發佈貼文/].map((re) => ["words", "click", re, USER]),
  ...["outerRole", "outerHand"].flatMap((k) => [[k, "click", /heading/, USER], [k, "real", /heading/, USER]]),
  ["innerLike", "real", /Open card/, USER], ["innerFrame", "real", /Open card/, USER],
  ...["click", "real"].flatMap((how) => [["card", how, /heading/, "ok", "opened"], ["cardLink", how, /heading/, "ok", "/story"], ["check", how, /checkbox/, "ok", "on"], ["icon", how, /Filter/, "ok", "go"], ["details", how, /12 repl/, "ok", "open"], ["row", how, /heading/, "ok", "row"]]),
  ["talk", "click", /留言/, "ok", "expanded"], ["talk", "click", /Report/, "ok", "rep"], ["talk", "click", /Mute/, "ok", "mute"],
  // 列名的社群站
  ["s:x.com", "click", /12 Likes/, NO], ["s:x.com", "click", /link "Post"/, NO], ["s:x.com", "fill", /textbox/, NO], ["s:x.com", "type\n", /textbox/, NO], ["s:x.com", "key", null, NO], ["s:x.com", "PageDown", null, "ok"],
  ["s:twitter.com", "click", /link "Like"/, NO], ["s:twitter.com", "click", /@bob/, NO], ["s:www.linkedin.com", "click", /button/, NO],
  ["s:www.reddit.com", "click", /5 more/, "ok", "more1"], ["s:www.reddit.com", "click", /View more/, "ok", "more2"],
  ["s:bsky.app", "click", /Reject all/, "ok", "rejected"], ["s:bsky.app", "click", /"Accept all"/, NO], ["s:bsky.app", "click", /Accept all cookies/, SUBMIT],
  ["s:www.quora.com", "click", /Accept/, "ok", "accepted"], ["s:www.dcard.tw", "click", /Accept all cookies/, USER], ["s:www.dcard.tw", "click", /"Accept all"/, NO],
  ["s:www.instagram.com", "click", /Accept/, NO], ["s:www.instagram.com", "click", /Allow/, NO],
  ...["discord.com", "medium.com", "substack.com", "www.zhihu.com"].map((h) => ["s:" + h, "click", /button "Accept"/, NO]),
  ["s:m.weibo.cn", "click", /button/, NO], ["s:m.weibo.cn", "click", /转发微博/, NO],
  ...["Send", "Submit", "Delete", "Share", "赞", "Subscribe"].map((n) => ["s:weibo.com", "click", new RegExp('link "' + n), NO]),
  ["s:news.ycombinator.com", "click", /12 comments/, "ok"], ["s:news.ycombinator.com", "click", /Follow the money/, "ok"], ["s:news.ycombinator.com", "click", /Share/, NO], ["s:news.ycombinator.com", "click", /See more/, "ok", "more"],
  ["s:web.telegram.org/k/", "click", /Channel/, "ok", "chat #@channel"],
  // TradingView 的其他頁:維持拒絕,不變成請求卡
  ["s:www.tradingview.com/script/abc/", "click", /Follow/, NO], ["s:www.tradingview.com/script/abc/", "click", /button "Comment"/, NO], ["s:www.tradingview.com/script/abc/", "enter", /textbox/, NO], ["s:www.tradingview.com/script/abc/", "type\n", /textbox/, "ok"],
  // 一整條讀的路
  ...["Like", "Reply", "Repost", "Share", "追蹤"].map((n) => ["s:www.threads.com/search?q=MA20", "click", new RegExp('button "' + n), NO]),
  ["s:www.threads.com/search?q=MA20", "click", /See more/, "ok", "more"], ["s:www.threads.com/search?q=MA20", "click", /"3h"/, "ok"], ["s:www.threads.com/search?q=MA20", "fill", /textbox/, NO], ["s:www.threads.com/search?q=MA20", "key", null, NO],
];

function live() {
  const electron = require("electron"), { app, BrowserWindow, session } = electron;
  const tmp = process.env.BLAVE_TEST_USERDATA; app.setPath("userData", path.join(tmp, "ud"));
  app.commandLine.appendSwitch("host-resolver-rules", "MAP * ~NOTFOUND , EXCLUDE 127.0.0.1");
  setTimeout(() => { console.log("FAIL  逾時"); app.exit(2); }, 900000);
  const nap = (ms) => new Promise((r) => setTimeout(r, ms)), until = async (f, ms) => { for (const end = Date.now() + (ms || 8000); Date.now() < end;) { if (await f()) return true; await nap(50); } return false; };
  const seen = [], wrote = () => seen.filter((x) => / \S*\/w\//.test(x));
  const answer = (req, res) => {
    const h = req.headers.host, u = new URL(req.url, "https://" + h); seen.push(req.method + " " + h + u.pathname);
    if (u.pathname === "/stray" || u.pathname === "/strayLong") { res.writeHead(302, { location: u.pathname === "/stray" ? "https://x.com/intent/post?text=hello" : LONG }); return res.end(); }
    const body = u.pathname.startsWith("/w/") ? "ok" : h === "forum.example" ? PAGES[u.pathname.slice(1)] : h === "www.facebook.com" && u.pathname !== "/plugins/like" ? "<p>x</p>" : SITES[h + u.pathname] || SITES[h];
    res.writeHead(200, { "content-type": "text/html; charset=utf-8" }); res.end(`<!doctype html><meta charset=utf8><title>${u.pathname === "/found" ? "found" : u.pathname}</title><body style="font:16px sans-serif">${body || "<p>x</p>"}</body>`);
  };
  app.whenReady().then(async () => {
    const win = new BrowserWindow({ width: 1200, height: 800, show: false, focusable: false, opacity: 0, skipTaskbar: true }); await win.loadURL("data:text/html,<p>host</p>"); win.setIgnoreMouseEvents(true); win.showInactive();   // 全透明、點不到:不顯示的視窗裡頁面收不到真滑鼠
    const events = [], send = win.webContents.send.bind(win.webContents); win.webContents.send = (ch, ev) => { if (ch === "browser-event") events.push(ev); return send(ch, ev); };
    const tls = require("https").createServer({ key: fs.readFileSync(path.join(tmp, "k.pem")), cert: fs.readFileSync(path.join(tmp, "c.pem")) }, answer); await new Promise((go) => tls.listen(0, "127.0.0.1", go));
    const px = require("http").createServer((_q, res) => { res.statusCode = 502; res.end(); });
    px.on("connect", (_q, sock, head) => { const up = require("net").connect(tls.address().port, "127.0.0.1", () => { sock.write("HTTP/1.1 200 OK\r\n\r\n"); up.write(head); up.pipe(sock); sock.pipe(up); }); up.on("error", () => sock.destroy()); sock.on("error", () => up.destroy()); });
    await new Promise((go) => px.listen(0, "127.0.0.1", go));
    const ses = session.fromPartition("persist:agent-browser"); ses.setCertificateVerifyProc((_q, cb) => cb(0)); await ses.setProxy({ proxyRules: "127.0.0.1:" + px.address().port, proxyBypassRules: "<-loopback>" });
    const gateLog = path.join(tmp, "state", "gate.log"), logged = () => (fs.existsSync(gateLog) ? fs.readFileSync(gateLog, "utf8").trim().split("\n").map((l) => JSON.parse(l)) : []);
    const B = require(path.join(SHELL, "browser")).createBrowser({ electron, stateDir: path.join(tmp, "snaps"), getWin: () => win, uiLang: () => "zh", track: () => {}, trackUserTab: () => {}, version: "test", gateLog, reducedMotion: () => true });
    const call = async (n, a) => JSON.parse((await B._call(n, a || {}, { live: () => true })).content[0].text);
    const short = (r) => (r.ok ? "ok" : r.error + (r.kind ? ":" + r.kind : ""));
    // 每一題自己開一輪:開頁與動作的每分鐘上限不會互相影響
    let tab = null;
    const open = async (url) => { BT.end(B); await BT.begin(B, win, "desktop-writegate1"); const r = await call("browser_open", { url }); tab = r.tab || null; if (tab) { await call("browser_wait", { tab, timeout_s: 10 }); await nap(150); } seen.length = 0; events.length = 0; return r; };
    const shut = async () => { if (tab) await call("browser_close", { tab }).catch(() => {}); tab = null; };
    const asked = () => events.some((e) => e.type === "need_user");
    const at = () => B._tabs.byAlias(tab), snap = async () => String((await call("browser_snapshot", { tab })).untrusted_content || "");
    const ref = (s, re) => { const l = s.split("\n").find((x) => re.test(x)); return l && (/@e\d+/.exec(l) || [])[0]; };
    const only = (process.env.ONLY || "").split(",").filter(Boolean), wants = (k) => !only.length || only.includes(k);
    try {
      for (const [k, how, re, want, title] of CASES) {
        if (!wants(k)) continue;
        const name = k + " " + how.replace("\n", "+換行") + (re ? " " + re : "") + " → " + want;
        try {
          await open(k.startsWith("s:") ? "https://" + k.slice(2) : "https://forum.example/" + k);
          let s = await snap(), r;
          if (how === "real") {   // 展開在畫面上:走真滑鼠
            const t = at(); B.expand(t.id, { x: 0, y: 0, width: 1000, height: 700 });
            const wc = electron.webContents.getAllWebContents().find((w) => !w.isDestroyed() && w.getURL() === t.url && w.id !== win.webContents.id);
            const drawn = await until(() => wc.executeJavaScript("new Promise(r=>{if(document.visibilityState!=='visible')return r(false);requestAnimationFrame(()=>r(true));setTimeout(()=>r(false),1000)})"));
            if (!drawn) { ok(name + "(那一格沒有畫出來,真滑鼠驗不到)", false); await shut(); continue; }
            s = await snap();
          }
          const target = re && ref(s, re); if (re && !target) { ok(name, false, ["快照上找不到", s.slice(0, 400)]); await shut(); continue; }
          if (how === "click" || how === "real") r = await call("browser_click", { tab, ref: target });
          else if (how === "fill" || how === "fill\n" || how === "type\n") r = await call(how === "type\n" ? "browser_type" : "browser_fill", { tab, ref: target, text: how === "fill" ? "hello" : "a\nb\n" });
          else if (how === "enter") { const f = await call("browser_fill", { tab, ref: target, text: "hello" }); r = f.ok || k.startsWith("s:www.trading") ? await call("browser_press", { tab, key: "Enter" }) : f; }
          else r = await call("browser_press", { tab, key: how === "key" ? "Enter" : how });
          await nap(400);
          const now = at() ? at().title : null;
          ok(name, short(r) === want && !wrote().length && (title === undefined || now === title), { got: short(r), wrote: wrote(), title: now, message: r.message });
        } catch (e) { ok(name, false, String(e && e.message)); }
        if (how === "real") B.collapse();
        await shut();
      }

      // ── 開了就生效的網址:點連結、直接開、一次開好幾頁、頁面自己轉過去 ──
      if (wants("acts")) {
        for (const re of [/Interesting/, /Another/, /Third/, /Fourth/]) { await open("https://forum.example/acts"); const r = await call("browser_click", { tab, ref: ref(await snap(), re) }); await nap(500); ok("點連結過去的不開,也不跳確認卡 " + re, r.error === "blocked_policy" && r.reason === "social_action" && !seen.length && !asked(), [short(r), r.reason, seen, asked()]); await shut(); }
        const list = ["https://news.ycombinator.com/vote?id=1&how=up&auth=z", "https://www.facebook.com/logout.php?h=1", "https://x.com/intent/post?text=a"];
        for (const url of list) { const r = await open(url); await nap(300); ok("直接開也不開,不留分頁 " + url, r.error === "blocked_policy" && r.reason === "social_action" && r.tab === undefined && !seen.length, [r, seen]); await shut(); }
        await open("https://forum.example/card"); { const r = await call("browser_open", { url: list[0], tab }); ok("在既有分頁裡換過去也一樣", r.error === "blocked_policy" && r.reason === "social_action" && !seen.length, r); } await shut();
        BT.end(B); await BT.begin(B, win, "desktop-writegate1"); seen.length = 0;
        { const r = await call("browser_open_many", { urls: [list[0], "https://forum.example/card"] }); ok("一次開好幾頁:那一頁擋下,其他照開", r.ok && r.tabs[0].status === "blocked" && r.tabs[0].reason === "social_action" && r.tabs[1].status !== "blocked", r); tab = r.tabs[1].tab; await nap(500); ok("…那個網址沒有連出去", !seen.some((x) => /ycombinator/.test(x)), seen); } await shut();
      }
      for (const k of ["stray", "strayLong", "strayLate", "strayLateLong"]) if (wants(k)) {   // 還沒有文件就被轉走、載完之後才自己轉走,網址長短:都一樣
        BT.end(B); await BT.begin(B, win, "desktop-writegate1"); seen.length = 0; events.length = 0;
        tab = (await call("browser_open", { url: "https://forum.example/" + k })).tab; await until(() => events.some((e) => e.type === "page_blocked"), 30000); await nap(400);
        const e = events.find((x) => x.type === "page_blocked"), after = events.slice(events.indexOf(e) + 1).filter((x) => x.type === "page_nav"), r = await call("browser_read", { tab });
        ok(k + " 頁面自己轉過去:沒連出去,那一格是擋下頁(帶原因),agent 讀不到,不跳確認卡", !asked() && !!e && e.kind === "domain" && e.reason === "social_action" && /^https:\/\/x\.com\//.test(e.url) && !after.length && !seen.some((x) => / x\.com/.test(x)) && r.error === "blocked_policy" && r.reason === "social_action", [e, after, seen, r, asked()]);
        { const u = B.externalUrl(at().id); ok(k + " 「用系統瀏覽器開」開的就是網址列上的網址", !!e && !!u && u === e.url, [u, e && e.url]); }
        if (k === "stray") { const t = at(); B.navigate(t.id, "https://forum.example/card"); await until(() => t.status === "ready"); ok("擋下之後用戶打網址去別頁:狀態與原因都清掉", t.status === "ready" && !t.reason, [t.status, t.reason]); }
        await shut();
      }
      if (wants("strayEnd")) {   // 回合結束後頁面才自己轉走
        BT.end(B); await BT.begin(B, win, "desktop-writegate1"); seen.length = 0; events.length = 0;
        tab = (await call("browser_open", { url: "https://forum.example/strayEnd" })).tab; const early = events.some((e) => e.type === "page_blocked"); BT.end(B);
        await until(() => events.some((e) => e.type === "page_blocked"), 30000); await nap(400);   // 頁面自己的 5 秒計時器,電腦忙的時候會晚到
        const e = events.find((x) => x.type === "page_blocked");
        ok("回合結束後頁面自己轉過去:一樣沒連出去,那一格是擋下頁", !early && !!e && e.kind === "domain" && e.reason === "social_action" && !asked() && !seen.some((x) => / x\.com/.test(x)), [early, e, seen, asked()]);
        await BT.begin(B, win, "desktop-writegate1"); await shut();
      }

      // ── 用戶按過才轉走的長網址:先請他確認;「仍要開啟」只放行那一次載入,agent 自己走同一個網址照擋 ──
      for (const k of ["pressed", "pressedEnd"]) if (wants(k)) {   // pressedEnd:按「仍要開啟」時回合已經結束
        const went = () => seen.filter((x) => / x\.com\/intent\/post/.test(x)).length, no = (r) => r.error === "blocked_policy" && r.reason === "social_action";
        await open("https://forum.example/pressed"); const t = at(), mine = tab; B.expand(t.id, { x: 0, y: 0, width: 1000, height: 700 });
        const wc = electron.webContents.getAllWebContents().find((w) => !w.isDestroyed() && w.getURL() === t.url && w.id !== win.webContents.id);
        const at0 = Date.now(); wc.emit("before-mouse-event", {}, { type: "mouseDown" });   // 按在內嵌框架裡的那一種:只有這個事件
        await until(asked, 6000); ok(k + " 先請用戶確認,還沒連出去", asked() && !went(), [events.map((e) => e.type), seen]);
        if (k === "pressedEnd") BT.end(B);
        await nap(Math.max(0, at0 + 5500 - Date.now())); events.length = 0;   // 過了「剛按過」的時間:放行只靠「仍要開啟」
        B.userDone(t.id, "open"); await until(() => went() && t.status === "ready");
        ok(k + " 按「仍要開啟」:連出去一次,沒有擋下頁,放行已經用掉", went() === 1 && t.status === "ready" && !t.allowOnce && !events.some((e) => e.type === "page_blocked"), [seen, t.status, t.allowOnce, events]);
        if (k === "pressed") {
          const r = await call("browser_read", { tab }), direct = await call("browser_open", { url: LONG }), here = await call("browser_open", { url: "https://forum.example/acts" });
          tab = here.tab; await call("browser_wait", { tab, timeout_s: 10 }); const hit = await call("browser_click", { tab, ref: ref(await snap(), /Fourth/) }); await nap(500);
          ok("放行之後 agent 自己走同一個網址:讀、直接開、點連結都擋", [r, direct, hit].every(no) && went() === 1, [r, direct, hit, seen]); await shut(); tab = mine;
        }
        events.length = 0; wc.loadURL("https://forum.example/strayLateLong").catch(() => {}); await until(() => events.some((e) => e.type === "page_blocked"), 30000); await nap(400);
        ok(k + " 同一格之後自己再轉去同一個網址:擋下", went() === 1 && events.some((e) => e.type === "page_blocked" && e.reason === "social_action"), [seen, events.map((e) => e.type)]);
        B.collapse(); if (k === "pressedEnd") await BT.begin(B, win, "desktop-writegate1"); await shut();
      }

      // ── 一整條讀的路:搜尋網址 → 讀 → 往下捲再讀 ──
      if (wants("th")) {
        await open("https://www.threads.com/search?q=MA20"); const a = await call("browser_read", { tab });
        for (let i = 0; i < 4; i++) await call("browser_scroll", { tab, direction: "down" }); await nap(400); const b = await call("browser_read", { tab });
        ok("搜尋頁讀得到,往下捲會變多,沒有寫入", a.ok && /post 1 about/.test(a.untrusted_content) && b.ok && /late post/.test(b.untrusted_content) && !wrote().length, [short(a), short(b), String(b.untrusted_content || "").slice(-200), wrote()]);
        await shut();
      }

      // ── 拒絕時 agent 收到的話、本機記錄 ──
      if (wants("log")) {
        const n = logged().length; await open("https://x.com/"); const r = await call("browser_click", { tab, ref: ref(await snap(), /12 Likes/) });
        ok("社群站拒絕:講明只讀,帶那一句話", r.error === "not_allowed" && /On social sites you only read/.test(r.message) && r.message.includes("社群網站上我只讀，「{button}」要你自己按。"), r); await shut();
        await open("https://forum.example/words"); await call("browser_click", { tab, ref: ref(await snap(), /Post now/) }); await shut();
        await open("https://forum.example/find"); await call("browser_click", { tab, ref: ref(await snap(), /button "Search"/) }); await shut();
        const l = logged().slice(n);
        ok("本機記錄:一次一行,只有時間、網域、次數", l.length === 2 && l[0].host === "x.com" && l[1].host === "forum.example" && l.every((x) => Object.keys(x).sort().join() === "host,n,ts" && x.n >= 1), l);
      }
    } catch (e) { ok("跑完", false, String(e && e.stack)); }
    BT.end(B); console.log(red ? `\n${red} FAILED` : "\nALL PASS"); app.exit(red ? 1 : 0);
  });
}
