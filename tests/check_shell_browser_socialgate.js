// 列名的社群站:agent 只讀(shell/browser/socialgate.js 的白名單、policy.js 的 SOCIAL 與「開了就生效」的網址)。
// 字表與網址表只能加,不能為了過而拿掉。整條接線(真的工具、真的頁面)在 check_shell_browser_write_e2e.js。
// 跑法:node tests/check_shell_browser_socialgate.js
const S = require("../shell/browser/socialgate"), P = require("../shell/browser/policy"), G = require("../shell/browser/gate");
let red = 0; const t = (n, bad) => { console.log((bad.length ? "FAIL  " : "PASS  ") + n + (bad.length ? "  " + bad.map((x) => JSON.stringify(x)).join(" ") : "")); if (bad.length) red++; };
const btn = (n, o) => Object.assign({ tag: "button", role: "", type: "button", name: n, text: n, ariaLabel: "", inForm: false, isSubmit: false, href: "", pageUrl: "https://x.com/a", path: [[]], consent: "" }, o);
const link = (n, o) => btn(n, Object.assign({ tag: "a", type: "", href: "https://x.com/b" }, o));
const click = (d) => S.classify("click", d), refused = (r) => !r.ok && r.error === "not_allowed", asks = (r) => !r.ok && r.error === "needs_user" && r.kind === "action";

// ── 名單 ──
const SITES = [
  "x.com", "twitter.com", "threads.com", "threads.net", "instagram.com", "facebook.com", "messenger.com", "reddit.com", "discord.com", "telegram.org", "telegram.me",
  "t.me", "linkedin.com", "youtube.com", "tiktok.com", "bsky.app", "medium.com", "substack.com", "quora.com", "stocktwits.com", "news.ycombinator.com", "dcard.tw",
  "plurk.com", "mobile01.com", "cmoney.tw/forum", "weibo.com", "weibo.cn", "xiaohongshu.com", "zhihu.com", "xueqiu.com", "line.me", "whatsapp.com", "pinterest.com",
];
t("名單就是這 33 個", SITES.length === 33 && SITES.every((s) => P.SOCIAL.includes(s)) && P.SOCIAL.every((s) => SITES.includes(s)) ? [] : [P.SOCIAL.filter((s) => !SITES.includes(s)), SITES.filter((s) => !P.SOCIAL.includes(s))]);
t("每一個都認得:本身、子網域、大小寫、結尾多一點、http", SITES.flatMap((s) => {
  const [h, ...p] = s.split("/"), tail = "/" + p.join("/");
  return ["https://" + h + tail, "https://www." + h + tail, "https://a.b." + h + tail + "?q=1", "https://" + h.toUpperCase() + tail, "https://" + h + "." + tail, "http://" + h + tail].filter((u) => !P.social(u));
}));
t("長得像的不算", ["https://notx.com/", "https://x.com.evil.test/", "https://xx.com/", "https://evil.test/x.com", "https://evil.test/?u=https://x.com", "https://nott.me/", "https://myreddit.com/", "https://ycombinator.com/", "https://www.cmoney.tw/", "https://www.cmoney.tw/forums", "https://www.cmoney.tw/finance", "x.com", "", null].filter((u) => P.social(u)));

// ── 按鈕 ──
const READ = [
  "12 more replies", "12 replies", "1 more reply", "5 more replies", "View 12 replies", "View more replies", "View all 12 comments", "View replies (3)",
  "── View replies (3)", "Show more replies", "Show probable spam", "Show more", "...more", "…more", "… more", "See more", "…see more", "See translation",
  "Translate post", "Show original", "More", "Toggle Comment Thread", "Expand comment", "Collapse comment", "Load more comments", "load more comments (12 replies)",
  "continue this thread", "Continue this thread", "View more comments", "View 3 more replies", "View all 5 replies", "View previous comments", "Show this thread",
  "Show full post", "Read more", "Show transcript", "Show 5 more", "Reveal spoiler", "View spoiler", "Spoiler", "顯示更多", "查看更多", "查看更多留言", "查看全部 12 則留言", "載入更多留言",
  "查看其他 3 則回覆", "查看另 3 則回覆", "顯示更多回覆", "共 12 則回應", "12 則回覆", "12 則留言", "還有 3 則回覆", "更多回覆", "顯示原文", "查看翻譯", "顯示內容", "展開討論串", "顯示較少內容", "…更多", "顯示完整內容", "全文", "展开全文",
  "展开", "查看更多评论", "查看 3 条回复", "もっと見る", "返信を表示", "Next", "Previous", "下一頁", "Reject all", "Accept all", "Not now", "Sort by: Best",
];
const REFUSE = [
  "Follow Cookies Only", "Reply to Only Cookies", "追蹤 cookie 接受", "按讚 More", "送出 more", "讚 Close", "发布 See more", "Load", "Read", "Post See more", "Hide replies",
  "More options", "Yes, I'm over 18", "View NSFW content", "Continue", "Skip", "Best", "Top", "Like", "Reply", "Repost", "Follow", "讚", "回覆", "轉發", "追蹤", "發佈",
  "More from Bob", "Hide reply",
];
const LINK_OPEN = [
  "12 comments", "1,204 Likes", "3h", "kol1", "@kol1", "Following", "1,234 Following", "12 replies", "See more", "查看全部 12 則回覆", "留言 12", "Follow the money: MA20",
  "How to buy bitcoin", "Join our newsletter", "Posts", "Replies", "最新", "熱門", "Comments", "Trading",
];
const LINK_REFUSE = [
  "Like", "Follow @bob", "Follow", "Reply", "Post", "Send", "Submit", "Delete", "Share", "Subscribe", "Save", "讚", "赞", "追蹤", "發佈", "送出", "分享", "訂閱", "❤ 12",
];
t("字表是完整的", [READ.length, REFUSE.length, LINK_OPEN.length, LINK_REFUSE.length].join() === "74,29,20,19" ? [] : [READ.length, REFUSE.length, LINK_OPEN.length, LINK_REFUSE.length]);
t("展開、更多、翻譯、關閉、翻頁照按(" + READ.length + ")", READ.filter((n) => !click(btn(n, { opens: true, consent: "box" })).ok));
t("其他鈕一律拒絕,不出請求卡(" + REFUSE.length + ")", REFUSE.filter((n) => !refused(click(btn(n, { opens: true, consent: "box" })))));
t("真的連結照開(" + LINK_OPEN.length + ")", LINK_OPEN.filter((n) => !click(link(n)).ok));
t("做成連結的寫入鈕拒絕(" + LINK_REFUSE.length + ")", LINK_REFUSE.filter((n) => !refused(click(link(n)))));
t("只要有一個名字不在讀的那邊就拒絕(字寫 See more、唸 Like)", ["ariaLabel", "title", "alt", "ax", "label", "value"].filter((k) => !refused(click(btn("See more", { [k]: "Like" })))));
t("連結也是", ["ariaLabel", "ax", "title"].filter((k) => !refused(click(link("See more", { [k]: "Follow @bob" })))));
t("沒有名字的鈕、內嵌框架、量不到的:拒絕", [btn(""), btn("", { tag: "iframe" }), { tag: "iframe", name: "See more" }, null, undefined, {}].filter((d) => !refused(click(d))));
t("拒絕時說得出是哪一顆", refused(click(btn("Like"))) && click(btn("Like")).what === "Like" && click(btn("")).what === "" ? [] : [click(btn("Like"))]);
t("只有數量的「12 replies」:在表單裡、又不是展開鈕的拒絕", !refused(click(btn("12 replies", { inForm: true }))) || !click(btn("12 replies", { inForm: true, opens: true })).ok || !click(btn("12 replies")).ok ? ["12 replies"] : []);
t("分頁籤照按;名字是寫入字的不行", ["Following", "最新", "熱門", "Posts", "Media"].filter((n) => !click(btn(n, { tag: "div", role: "tab" })).ok).concat(["Like", "Follow", "Buy", "發佈"].filter((n) => !refused(click(btn(n, { tag: "div", role: "tab" }))))));

// ── 同一頁的 # 連結 ──
const hash = (page, h, n, o) => link(n || "Channel", Object.assign({ pageUrl: page, href: page.replace(/#.*$/, "") + h }, o));
t("Telegram 換聊天照放(名字是別人取的,裡面有交易也一樣)", ["#@channel", "#-1001234567890", "#-100123_45", "#777000"].filter((h) => { const r = click(hash("https://web.telegram.org/k/", h, "交易 Trading 群")); return !(r.ok && r.nav); }));
t("…不像聊天代號、名字是寫入字、做成按鈕的:不放", [hash("https://web.telegram.org/k/", "#send"), hash("https://web.telegram.org/k/", "#@channel", "Send"), hash("https://web.telegram.org/k/", "#@channel", "Join"), hash("https://web.telegram.org/k/", "#@channel", "Channel", { role: "button" })].filter((d) => !refused(click(d))));
t("別站的 # 連結當成按鈕判", ["Send", "Submit", "Delete", "Share", "赞", "Subscribe", "Channel"].filter((n) => !refused(click(hash("https://weibo.com/a", "#x", n)))).concat(["#@channel", "#-1001234567890"].filter((h) => !refused(click(hash("https://weibo.com/a", h)))), click(hash("https://news.ycombinator.com/a", "#x", "See more")).ok ? [] : ["See more"]));

// ── 同意橫幅與登入 ──
const COOKIES = ["Accept", "Allow", "Accept all", "Reject all", "Accept all cookies", "Only necessary cookies", "接受全部", "拒絕非必要的 cookie"];
t("外層寫著 cookie 的橫幅:照按", COOKIES.filter((n) => !click(btn(n, { consent: "box" })).ok));
t("一般對話框:鈕自己寫了 cookie 的交給用戶,只寫 Accept 的拒絕", COOKIES.filter((n) => !(/cookie/i.test(n) ? asks : refused)(click(btn(n, { consent: "talk" })))));
t("哪裡都不是:拒絕", COOKIES.filter((n) => !refused(click(btn(n)))));
t("會送出表單的橫幅:過了這一關,後面的 gate.js 交給用戶", ((d) => (click(d).ok && G.classify("click", d).error === "needs_user" ? [] : [G.classify("click", d)]))(btn("Accept all cookies", { consent: "box", isSubmit: true, inForm: true, formMethod: "post" })));
t("登入、註冊交給用戶按(請求卡)", ["Log in", "Sign in", "Sign up", "Continue with Google", "Continue as Bob", "登入", "註冊", "使用 Instagram 帳號繼續"].filter((n) => !asks(click(btn(n)))));
t("…夾著別的字就不是登入", ["Log in to follow", "登入後按讚"].filter((n) => !refused(click(btn(n)))));

// ── 打字與按鍵 ──
t("填字、打字、選單、別的動作:一律拒絕", ["fill", "type", "select", "drag", ""].filter((a) => !refused(S.classify(a, btn("Search", { tag: "input", type: "search" })))));
t("按鍵只有這五個", ["Escape", "PageUp", "PageDown", "Home", "End"].filter((k) => !S.classify("press", null, k).ok).concat(["Enter", "Tab", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", " ", "a", "l", "Delete", "Control+Enter", "", undefined].filter((k) => !refused(S.classify("press", btn("See more"), k)))));

// ── 打開就會做事的網址 ──
const reason = (u) => { const r = P.agent(u); return r ? r.reason : null; }, list = (s) => s.trim().split(/\s+/).map((x) => "https://" + x);
const ACT = list(`
x.com/logout www.reddit.com/logout www.facebook.com/logout.php?h=1 news.ycombinator.com/logout?auth=1 medium.com/m/signout www.quora.com/log_out www.youtube.com/logout www.linkedin.com/m/logout/ x.com/LogOut x.com//logout x.com/%6Cogout
news.ycombinator.com/vote?id=1&how=up&auth=z news.ycombinator.com/hide?id=1 news.ycombinator.com/fave?id=1 news.ycombinator.com/flag?id=1 news.ycombinator.com/delete-confirm?id=1
x.com//intent/post?text=a x.com/intent/post?text=a x.com/intent/follow?screen_name=a twitter.com/intent/tweet?text=a twitter.com/share?text=a x.com/share x.com/compose/post?text=a twitter.com/compose/tweet?text=a www.threads.com/intent/post?text=a www.threads.net/intent/post bsky.app/intent/compose?text=a
www.facebook.com/sharer/sharer.php?u=a www.facebook.com/sharer.php www.facebook.com/share.php?u=a www.facebook.com/dialog/feed www.facebook.com/v19.0/dialog/share?href=a www.facebook.com/v19.0/dialog/feed www.linkedin.com/sharing/share-offsite/?url=a www.linkedin.com/shareArticle?mini=true
www.reddit.com/submit?url=a www.reddit.com/r/test/submit old.reddit.com/r/test/submit?title=a www.reddit.com/user/bob/submit?title=a api.whatsapp.com/send?text=a web.whatsapp.com/send?phone=1 t.me/share/url?url=a t.me/joinchat/AAA t.me/+AbCd telegram.me/share/url?url=a
line.me/R/msg/text/?a line.me/R/share?text=a line.me/R/ti/p/@a www.pinterest.com/pin/create/button/?url=a service.weibo.com/share/share.php?url=a`);
const OPEN = list(`
www.reddit.com/user/bob/submitted/ www.reddit.com/user/bob/ x.com/elonmusk/status/1 x.com/search?q=btc x.com/search?q=btc&f=live x.com/intents x.com/sharevalue www.reddit.com/r/algotrading/ www.reddit.com/r/test/comments/1/how_to_submit/ www.reddit.com/search/?q=btc www.reddit.com/r/submit_your_idea/
news.ycombinator.com/item?id=1 news.ycombinator.com/submitted?id=a www.threads.com/@bob/post/abc www.threads.com/search?q=btc www.facebook.com/somepage www.linkedin.com/company/x t.me/s/durov t.me/durov/1 web.telegram.org/k/
www.youtube.com/watch?v=x www.youtube.com/results?search_query=btc medium.com/@a/how-to-logout-users bsky.app/profile/a line.me/ www.pinterest.com/pin/123/ weibo.com/u/123 www.dcard.tw/f/stock`);
t("登出、投票、分享、發文、加入的網址:agent 不開(" + ACT.length + ")", ACT.filter((u) => reason(u) !== "social_action"));
t("一般頁照開(" + OPEN.length + ")", OPEN.filter((u) => reason(u) !== null));
t("用戶自己開都照常", [...ACT, ...OPEN].filter((u) => P.network(u, "main") !== null));
t("第三方登入的授權頁還是原本的原因", ["https://www.facebook.com/v19.0/dialog/oauth?client_id=1&redirect_uri=a", "https://www.facebook.com/dialog/oauth?client_id=1&redirect_uri=a"].filter((u) => reason(u) !== "oauth"));

{ const long = "See more " + "⑽".repeat(70), short = "See more " + "⑽".repeat(5);
  t("展開之後太長、沒看完整的名字:一律不按", [btn(long), link(long), btn("See more", { ax: long }), btn(long, { role: "tab" })].filter((d) => !refused(click(d))));
  t("…沒超過的照常", [btn(short), link(short)].filter((d) => !click(d).ok)); }

// 網頁給的名字可以很長:比對不能卡住(整個 app 會跟著停)
{ click(btn("warm up")); click(link("warm up"));
  const HEADS = ["", "show ", "view ", "sort by ", "continue with ", "展開", "accept ", "12 "], FILLS = ["1", "1 ", "。", "-", "a", "more ", "全部", "cookies ", "()", "⑽"];
  const slow = () => { for (const n of [14, 16, 18, 20, 22, 24, 60, 180]) for (const head of HEADS) for (const fill of FILLS) { const a = Date.now(); const s = head + fill.repeat(n).slice(0, n) + "x"; click(btn(s, { consent: "talk" })); click(link(s)); if (Date.now() - a > 250) return [head + fill + " × " + n]; } return []; };   // 從短的開始,一慢就停;describe 給的名字最長 120 字;加上開頭不超過 200,超過的在比對之前就拒絕了
  t("很長的名字也很快判完", slow()); }

// 頁面自己轉去發文頁被擋:擋下頁講的是沒去成的那個網址,網址列顯示它
(async () => {
  const path = require("path"), fs = require("fs"), os = require("os"), { EventEmitter } = require("events"), BT = require("./_browser_turn");
  const B = path.join(__dirname, "..", "shell", "browser"), cdp = require.resolve(path.join(B, "cdp"));
  const page = new Proxy({}, { get: (_, k) => (k === "guarded" ? () => false : async () => ({})) });
  require.cache[cdp] = { id: cdp, filename: cdp, loaded: true, exports: { createPage: () => page } };
  let before = null, wc = null; const sent = [];
  class View {
    constructor() { let url = ""; wc = this.webContents = Object.assign(new EventEmitter(), { id: 7, setAudioMuted() {}, setWindowOpenHandler() {}, getURL: () => url, _go: (u) => { url = u; }, getTitle: () => "", isDestroyed: () => false, isLoading: () => false, loadURL: async (u) => { url = u; }, close() {}, stop() {}, debugger: { sendCommand: async () => ({}) } }); }
    getBounds() { return { x: 0, y: 0, width: 1280, height: 800 }; } setBounds() {}
  }
  const ses = { setPermissionRequestHandler() {}, setPermissionCheckHandler() {}, setDevicePermissionHandler() {}, on() {}, resolveProxy: async () => "DIRECT", resolveHost: async () => ({ endpoints: [{ address: "93.184.216.34" }] }), webRequest: { onBeforeRequest(f) { before = f; }, onResponseStarted() {} } };
  const win = { isDestroyed: () => false, isVisible: () => true, isMinimized: () => false, contentView: { addChildView() {}, removeChildView() {} }, webContents: { send: (_c, e) => sent.push(e), getZoomFactor: () => 1 } };
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-social-")); process.on("exit", () => fs.rmSync(tmp, { recursive: true, force: true }));
  const Br = require(path.join(B, "index.js")).createBrowser({ electron: { WebContentsView: View, session: { fromPartition: () => ses }, nativeImage: {}, net: {} }, stateDir: tmp, reportsDir: tmp, gateLog: path.join(tmp, "gate.log"), getWin: () => win, uiLang: () => "en", track: () => {}, version: "test", reducedMotion: () => true, userPresent: () => true });
  await BT.begin(Br, win, "desktop-social1", { userSent: true });
  const EVENT = "https://forum.example/event", POST = "https://x.com/intent/post?text=hello";
  const o = JSON.parse((await Br._call("browser_open", { url: EVENT }, { live: () => true })).content[0].text); if (!o.ok) throw new Error(JSON.stringify(o));
  wc._go(EVENT); wc.emit("did-navigate", {}, EVENT, 200); wc.emit("did-stop-loading");
  const r = await new Promise((res) => before({ url: POST, resourceType: "mainFrame", webContentsId: 7, method: "GET" }, res)), e = sent.filter((x) => x.type === "page_blocked").pop();
  t("擋下的事件帶著沒去成的網址", r.cancel === true && e && e.reason === "social_action" && e.url === POST ? [] : [r, e]);
  // 「用系統瀏覽器開」開的就是網址列上那一個:從擋下到真的換了頁為止都是它,畫面換成別的就跟著換
  const other = [], opens = (name, want) => { const got = Br.externalUrl(e.id); if (got !== want) other.push([name, got]); }, go = (url) => new Promise((res) => before({ url, resourceType: "mainFrame", webContentsId: 7, method: "GET" }, res));
  opens("擋下", POST); const shown = Br.expand(e.id, null); if (!shown.refused || shown.refused.url !== POST || shown.refused.reason !== "social_action") other.push(["重新打開那一頁", shown.refused]);
  wc.emit("did-start-navigation", { url: "https://forum.example/slow", isMainFrame: true, isSameDocument: false }); opens("換頁剛開始、還沒換成", POST);
  wc._go("https://forum.example/slow"); wc.emit("did-navigate", {}, "https://forum.example/slow", 200); opens("換了頁", "https://forum.example/slow"); if (Br.expand(e.id, null).refused) other.push(["換了頁還帶著"]);
  await go(POST); opens("又擋一次", POST); await go("http://127.0.0.1/"); opens("接著被別的原因擋下(網址列回到這一頁)", "https://forum.example/slow");
  // 沒換成的換頁:不管哪一種,開的都是網址列上的那一頁(bar:照送給畫面的事件算,跟 renderer 同一套)
  const bar = () => { let url = "", blk = ""; for (const x of sent) { if (x.id !== e.id) continue; if (x.type === "page_nav") blk = ""; if ((x.type === "page_open" || x.type === "page_nav" || x.type === "page_loaded") && x.url) url = x.url; if (x.type === "page_blocked" && x.kind !== "download") blk = x.url || ""; } return blk || url; };
  const start = (url) => wc.emit("did-start-navigation", { url, isMainFrame: true, isSameDocument: false }), fail = (url, code) => { wc._go(url); wc.emit("did-fail-load", {}, code, "", url, true); };
  const same = (name, url) => { if (bar() !== url) other.push([name + ":網址列", bar()]); opens(name, url); };
  const DOC = "https://forum.example/doc", DOC2 = DOC + "?page=2", FAR = "https://far.example/c?d=" + "z".repeat(240);
  const land = () => { start(DOC); wc._go(DOC); wc.emit("did-navigate", {}, DOC, 200); wc._go(DOC2); wc.emit("did-stop-loading"); };   // 載入途中自己換過網址:網址列是載完那一個
  land(); same("一般頁", DOC2);
  start(FAR); const ask = await go(FAR); if (!ask.cancel) other.push(["沒有先問", ask]); fail(FAR, -20); opens("等用戶確認", null); Br.userDone(e.id, "skip"); same("略過", DOC2);
  land(); const AD = "https://doubleclick.net/x"; start(AD); if (!(await go(AD)).cancel) other.push(["這一種沒有取消"]); fail(AD, -20); same("不連的網域", DOC2);
  for (const code of [-20, -27, -3]) { land(); start(FAR); fail(FAR, code); same("取消 " + code, DOC2); }
  land(); start("https://forum.example/file.zip"); wc.emit("did-stop-loading"); wc._go(DOC); opens("沒有換頁就載完了,頁面之後自己換網址", DOC);   // 例如下載:還在同一頁
  land(); start(FAR); wc._go(FAR); same("還在換", DOC2); wc.emit("did-navigate", {}, FAR, 200); same("換成了", FAR);
  t("「用系統瀏覽器開」開的就是網址列上的網址", other);
  BT.end(Br);
  const src = fs.readFileSync(path.join(B, "..", "renderer", "browser.js"), "utf8");
  t("接線:畫面收下網址、網址列顯示它、換了網址會重畫", [/case "page_blocked":[\s\S]{0,400}url: typeof ev\.url === "string" \? ev\.url : ""/, /brAddr\(\(x\.blocked && x\.blocked\.url\) \|\| x\.url, x\.blocked\)/, /x\.blocked \? x\.blocked\.url \|\| "" : ""/, /if \(res && res\.refused\) brTab\(id\)\.blocked = \{ kind: "domain", reason: res\.refused\.reason, like: null, host: res\.refused\.host, url: res\.refused\.url \};/].filter((re) => !re.test(src)).map(String));
  console.log(red ? `\n${red} FAILED` : "\nALL PASS");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + e.stack); process.exit(1); });
