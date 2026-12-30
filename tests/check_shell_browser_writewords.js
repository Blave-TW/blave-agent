// 發文、回覆、按讚、追蹤、加入這類字(shell/browser/writewords.js、gate.js 的 click):要停的一律停,長得像的一般字照按。
// 字表只能加,不能為了過而拿掉。
// 跑法:node tests/check_shell_browser_writewords.js
const { writeWord, clean } = require("../shell/browser/writewords"), G = require("../shell/browser/gate");
let red = 0; const t = (n, bad) => { console.log((bad.length ? "FAIL  " : "PASS  ") + n + (bad.length ? "  " + bad.map((x) => JSON.stringify(x)).join(" ") : "")); if (bad.length) red++; };
const btn = (n, o) => Object.assign({ tag: "button", role: "", type: "button", name: n, text: n, ariaLabel: "", inForm: false, isSubmit: false, href: "", pageUrl: "https://a.test/", path: [[]] }, o);
const click = (d) => G.classify("click", d), stops = (d) => { const r = click(d); return !r.ok && r.error === "needs_user" && r.kind === "action"; };

const STOP = [
  "Post now", "Publish now", "Publish post", "Publish comment", "Post message", "Post update", "Post tweet", "Reply to thread", "Reply to Bob", "Reply @bob",
  "Follow Bob", "Follow page", "Follow topic", "Follow user", "Like post", "Like comment", "Like 12", "❤ 12", "👍", "Boost", "Comment now", "Leave reply",
  "Write a comment", "Add reply", "Add a reply", "Add friend", "Request to join", "Join now", "Join community", "Join group", "Join the group", "Join us", "Report post",
  "Report user", "Accept request", "Accept friend request", "Send message", "發佈貼文", "立即發佈", "發表文章", "發表回覆", "發表回應", "發表意見", "送出留言", "張貼", "張貼留言", "貼出", "加入社團", "加入會員",
  "加入社群", "加入聊天室", "追蹤作者", "追蹤他", "+ 追蹤", "按讚並追蹤", "讚好", "加為好友", "加好友", "关注作者", "发表回复", "发布评论", "發布留言", "回覆留言", "回覆此留言", "回覆 @bob", "留言給作者", "發帖", "转发微博", "檢舉留言",
  "封鎖用戶", "投稿", "コメントする", "いいね！", "フォロー", "フォローする", "返信", "좋아요", "팔로우", "Thích", "Bình luận", "Me gusta", "Seguir", "Comentar", "Curtir", "Post", "Vote", "Comment",
  "Join", "留言", "回覆", "喜歡", "評論", "加入", "发表", "登出", "JOIN", "Subscribe", "Follow @bob", "12 Likes. Like", "Like this post", "Like Bob's post", "Request to join group",
  "Leave group", "Accept invite", "Log out", "退出群組", "追蹤 @bob", "Đăng xuất", "参加",
];
const KEEP = [
  "Report", "Mute", "Following", "留言 12", "留言(12)", "回覆 3", "回應 5", "3 則回覆", "貼文", "评论 12", "Block 123,456", "Blocks", "Report · PDF", "Mute video", "React, Vue",
  "Inner Join", "Join, Left", "Report 2026", "Post-market", "Post market", "Reply 3", "Comment 12", "Posts", "Post code", "Followers", "Share price", "Comments (12)",
  "Join our newsletter", "Vote results", "追蹤誤差", "追蹤止損", "回覆數", "加入自選", "加入比較", "退出", "離開", "退出全螢幕", "發佈日期", "發布時間", "Follow The Money", "Follow us on X",
  "Like What You See?",
];
t("寫入字停下來請用戶按(" + STOP.length + ")", STOP.filter((n) => !stops(btn(n))));
t("長得像的一般字照按(" + KEEP.length + ")", KEEP.filter((n) => !click(btn(n)).ok));
t("兩張表是完整的", STOP.length === 109 && KEEP.length === 42 && new Set([...STOP, ...KEEP]).size === STOP.length + KEEP.length ? [] : [STOP.length, KEEP.length]);

const WRITE = ["Like", "Post now", "Follow @bob", "回覆 @bob", "發佈貼文"];
// 名字寫在哪裡都要認得:看得到的字、唸出來的字、快照上寫的(圖片的 alt、aria-labelledby、::before)
t("名字放在每一種地方都停", ["name", "text", "label", "ariaLabel", "value", "title", "alt", "ax"].flatMap((k) => WRITE.filter((n) => !stops(btn("", { [k]: n }))).map((n) => k + ":" + n)));
t("另一個名字是一般字也停(唸「Next」、字是「Like」)", WRITE.filter((n) => !stops(btn("Next", { text: "Next", ax: n }))));
t("全形、夾零寬字元、大小寫、前後的符號與數量都認得", ["ＬＩＫＥ", "L\u200Bike", "LIKE", "♥ Like", "Like (3)", "1.2K Like", "Like · 12", "+ Follow", "「發佈」"].filter((n) => !stops(btn(n))));
t("帶 write 記號:TradingView 其他頁靠它維持拒絕(index.js grade)", WRITE.filter((n) => click(btn(n)).write !== true));
t("一般動作字沒有這個記號", ["Buy", "Confirm"].filter((n) => click(btn(n)).write));

// 留言、回覆:展開討論串照按,會送出表單的不行
t("展開鈕照按", ["Comment", "Reply", "回覆", "留言"].filter((n) => !click(btn(n, { opens: true })).ok));
t("…展開鈕、帶數量的,只要會送出表單就停", ["Comment", "Reply", "回覆 3", "留言 12"].filter((n) => click(btn(n, { opens: true, isSubmit: true, inForm: true, formMethod: "get" })).ok));
t("讚、追蹤、發佈是不是展開鈕都停", ["Like", "Follow", "Post now", "發佈"].filter((n) => !stops(btn(n, { opens: true }))));
t("分頁籤不算", ["Following", "Comments", "Posts", "回覆"].filter((n) => !click(btn(n, { tag: "div", role: "tab" })).ok));

t("名字正規化之後最長 200 字", ["⑽", "a", "()"].filter((c) => clean(c.repeat(200)).length > 200));

// 網頁給的名字可以很長:比對不能卡住(整個 app 會跟著停)。每一種開頭配一段重複字
{ writeWord("warm up", {});
  const HEADS = ["", "like ", "follow ", "reply to ", "join ", "12 likes. ", "發佈", "留言"], FILLS = ["1", "1 ", "-", "a", "the ", "1.", "留言", "@", "'s ", "()", "⑽"];
  const slow = () => { for (const n of [14, 16, 18, 20, 22, 24, 200]) for (const head of HEADS) for (const fill of FILLS) { const a = Date.now(); writeWord(head + fill.repeat(n).slice(0, n) + "x", {}); if (Date.now() - a > 250) return [head + fill + " × " + n]; } return []; };   // 從短的開始,一慢就停;describe 給的名字最長 120 字
  t("很長的名字也很快判完", slow()); }

console.log(red ? `\n${red} FAILED` : "\nALL PASS");
process.exit(red ? 1 : 0);
