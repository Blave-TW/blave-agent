// 列名的社群站:agent 只能讀(純函式;tests/check_shell_browser_socialgate.js)。
// 這裡是**白名單**,照 tvgate.js 的前例:認得是讀的才放,其餘一律 not_allowed。過了這一關還要再過 gate.js。
// 名單在 policy.js(SOCIAL):網址政策與這裡共用同一份。
"use strict";
const gate = require("./gate"), policy = require("./policy"), { writeWord, clean, tooLong } = require("./writewords");
const fields = (d) => [d.name, d.text, d.label, d.ariaLabel, d.value, d.title, d.alt, d.ax], names = (d) => fields(d).map(clean).filter(Boolean);

const N = "[^\\p{L}]*";   // 符號、數字、空白;不能用 \W(它把中文也算進去)
const whole = (list) => new RegExp("^" + N + "(?:" + list.join("|") + ")" + N + "$", "iu");
const SEE = "(?:show|see|view|read|load|expand|collapse|reveal|toggle|continue)";
const WHAT = "(?:text|content|posts?|replies|reply|comments?(?: threads?)?|answers?|results?|threads?|description|transcript|translations?|messages|spoilers?|original|bio)";
const WHICH = "(?: this| the| all| more| less| fewer| previous| earlier| older| newer| full| original| hidden| probable spam|[^\\p{L}])*";   // 迴圈裡不能再放 +:網頁給的長字串會讓比對卡住
const READ = whole([
  `${SEE}${WHICH}(?: ${WHAT})?(?:\\s*\\(${N}${WHAT}\\))?(?<!^${N}${SEE}${N})`,
  "(?:\\d[\\d.,]*[kmb]? )?more", "less", "spoiler", "translate(?: (?:post|bio|tweet|comment))?", "(?:next|previous)(?: page)?", "sort by:? \\p{L}+",
  "(?:顯示|查看|看|展開|載入|讀取|閱讀|收合|收起|显示|展开|加载|阅读)"
    + "(?:更多|全部|全文|較少|较少|其他|其餘|另|原文|翻譯|翻译|完整|內容|内容|留言|回覆|回复|回應|回应|評論|评论|討論串|讨论串|劇透|則|则|條|条|個|个|篇|的|[^\\p{L}])*",
  "更多(?:留言|回覆|回复|回應|評論|评论|內容)?", "全文", "翻譯(?:年糕|貼文)?|翻译", "上一頁|下一頁|上一页|下一页", "收起",
  "もっと見る|さらに表示|(?:返信|翻訳|全文)を表示", "더 ?보기|답글 보기|번역 보기", "xem thêm|xem bản dịch", "(?:ver|mostrar|leer|ler) (?:más|mais)(?: \\p{L}+)?|ver traducci[oó]n|ver tradu[cç][aã]o",
]);
// 「12 replies」「共 12 則回應」「還有 3 則回覆」:只有數量加名詞。要是展開鈕、或不在表單裡
const NUM = "\\p{N}[\\p{N}.,]*";
const COUNT = whole([
  `${NUM}[kmb萬万]?\\s+(?:more\\s+)?(?:repl(?:y|ies)|comments?|answers?|posts?|messages)`,
  `(?:共|還有|还有|另有)?\\s*${NUM}\\s*[萬万]?\\s*(?:則|则|條|条|個|个|篇)\\s*(?:回覆|回复|回應|回应|留言|評論|评论|貼文)`,
]);
const CLOSE = whole(["close", "dismiss", "not now", "maybe later", "關閉", "关闭", "稍後再說", "稍后再说", "現在不要", "以後再說", "閉じる", "닫기", "đóng", "cerrar", "fechar"]);
// 同意橫幅:整句只由這些字組成。外面那一層的 id / class 寫著 cookie 才放(consent = box);只是對話框裡有 cookie 這個字(talk),
// 鈕自己也寫了 cookie 的交給用戶按,只寫 Accept、Allow 的拒絕——別人取的名字裡也會有 cookie
const COOKIE_EN = "(?:accept|allow|agree|reject|refuse|decline|deny|use|only|all|optional|necessary|essential|non|required|strictly|the|and|to|cookies?)";
const COOKIE_ZH = "(?:全部|僅|仅|只|使用|接受|拒絕|拒绝|允許|允许|同意|所有|必要|非必要|選用|的|cookies?|\\s)";
const COOKIE = new RegExp(`^(?:${COOKIE_EN}[\\s\\-,.]*)+$|^${COOKIE_ZH}+$`, "i");
const LOGIN = whole([
  "(?:log|sign) ?in", "sign ?up", "register", "create(?: a)?(?: new)? account", "continue as .{1,40}",
  "(?:continue|log ?in|sign ?in|sign ?up) with .{1,24}",
  "登入|登录|登錄|註冊|注册|建立(?:新)?帳號|创建(?:新)?账号", "[使改]用.{1,16}(?:登入|繼續|登录|继续|註冊|注册)",
]);
const FOLLOWING_TAB = /^(?:following|追蹤中|正在关注|正在關注|フォロー中)$/i;
const KEYS = new Set(["Escape", "PageUp", "PageDown", "Home", "End"]);

const readable = (s, d) => READ.test(s) || CLOSE.test(s) || (COUNT.test(s) && !!(d.opens || !d.inForm)) || (COOKIE.test(s) && d.consent === "box");
const asksCookie = (s, d) => COOKIE.test(s) && /cookie/i.test(s) && d.consent === "talk";
// 做成連結的寫入鈕(頁面用程式接手):整句是這些字、或 writewords.js 認得的,不按。「12 comments」這種帶數量的照放
const ACTS = whole([
  "send|submit|delete|remove|share(?: now| this| post)?|crosspost|subscribe|unsubscribe|save|unsave|bookmark|report|block|mute|invite|connect",
  "award|buy(?: now)?|donate|accept|confirm|approve|ok|done",
  "送出|提交|刪除|删除|分享|訂閱|订阅|取消訂閱|取消订阅|收藏|檢舉|举报|封鎖|邀請|邀请|接受|同意|確認|确认|確定|确定|完成",
]);
const acts = (n) => ACTS.test(n) || (writeWord(n, {}) && !FOLLOWING_TAB.test(n));
/** Telegram Web 用同一頁的 # 換聊天(#@頻道、#-100123):換的是畫面,不是假連結。別站的 # 連結多半是按鈕 */
function hashLink(d) {
  if (d.tag !== "a" || String(d.role || "").toLowerCase() === "button") return false;
  let a, b; try { a = new URL(String(d.href)); b = new URL(String(d.pageUrl)); } catch (_) { return false; }
  if (!policy.hostOn(b.hostname, "telegram.org") || !/^#(?:@\w{3,64}|-?\d{3,20})(?:_\d+)*$/.test(a.hash)) return false;
  a.hash = b.hash = "";
  return a.href === b.href;
}
/** 回 { ok: true, nav? } | { ok: false, error: "not_allowed", what } | { ok: false, error: "needs_user", kind }(登入、同意橫幅照舊交給用戶按) */
function classify(action, d, key) {
  const all = d ? names(d) : [], go = { ok: true }, theirs = { ok: false, error: "needs_user", kind: "action" };
  const no = { ok: false, error: "not_allowed", what: action === "press" ? String(key) : (all[0] || "").slice(0, 80) };
  if (action === "press") return KEYS.has(key) ? go : no;
  if (action !== "click" || !d || d.tag === "iframe") return no;
  if (fields(d).some(tooLong)) return no;   // 名字沒看完整就不算認得
  if (gate.realLink(d)) return all.some(acts) ? no : go;   // 開了就生效的網址由 policy.agent 擋:點連結、直接開、轉址都算
  if (!all.length) return no;
  if (hashLink(d)) return all.some(acts) ? no : { ok: true, nav: true };   // 聊天名稱是別人取的,裡面有「交易」也只是換過去看
  if (all.every((n) => LOGIN.test(n))) return theirs;
  if (String(d.role).toLowerCase() === "tab") return all.some((n) => (writeWord(n, d) && !FOLLOWING_TAB.test(n)) || gate.actionWord(n)) ? no : go;
  if (all.every((n) => readable(n, d))) return go;   // 會送出表單的由後面的 gate.js 交給用戶
  return all.every((n) => readable(n, d) || asksCookie(n, d)) ? theirs : no;
}
module.exports = { classify };
