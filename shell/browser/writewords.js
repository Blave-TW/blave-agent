// 發文、回覆、按讚、追蹤、加入這類「用用戶的帳號對外做事」的字(純函式;tests/check_shell_browser_writewords.js 的正反字表)。
// 認的是整顆鈕的字:去掉前後的符號與數量之後,整句要符合。包含不算——「Post code」「Followers」「追蹤誤差」都不是。
"use strict";
const NAME_MAX = 200;   // 正規化會把一個字展成好幾個,展完再切
const flat = (s) => String(s || "").normalize("NFKC").replace(/[\p{Cf}\uFE0F]/gu, "").replace(/\s+/g, " ").trim();
const clean = (s) => flat(s).slice(0, NAME_MAX), tooLong = (s) => flat(s).length > NAME_MAX;
const strip = (s) => s.replace(/^[\s\p{P}\p{S}\p{N}]+/u, "").replace(/[\s\p{P}\p{S}\p{N}]+$/u, "");

const DET = "(?: (?:a|an|the|this|that|my|your|their|his|her|new|another))*";
const THING = "(?:post|comment|reply|message|update|tweet|thread|answer|review|story|video|photo|article|question|discussion|topic|status|note|reel|clip)s?";
const WHO = "(?:user|author|account|profile|page|topic|tag|channel|group|community|creator|seller|company|person|member|thread|conversation|discussion|company|organization|them|him|her)";
const PLACE = "(?:group|community|channel|server|chat|discussion|conversation|room|chat ?room|club|forum|subreddit|circle|team)";
const EN = [
  `(?:post|publish|tweet|repost|retweet|reblog|boost|restack|upvote|downvote|vote|like|unlike|dislike|clap)(?: it)?(?: now| anyway| again)?`,
  `(?:post|publish|repost|like|unlike|dislike|upvote|downvote|vote on|boost)${DET} ${THING}(?: now)?`,
  `(?:post|publish) (?:all|anonymously)`, `vote (?:up|down)`, `quote (?:post|tweet)`,
  `(?:follow|unfollow|follow back)(?: now)?`, `(?:follow|unfollow|block|unblock|mute|unmute|report|message)${DET} (?:${WHO}|${THING}(?<!video|photo|reel|clip))`, `report${DET} (?:video|photo|reel|clip)`,
  `(?:request to )?join(?: now| us)?`, `(?:request to )?join${DET}(?: \\w+)? ${PLACE}`, `leave${DET} ${PLACE}`,
  `add (?:as )?(?:a )?friend`, `accept (?:friend |follow |group |channel |the )?(?:request|invite|invitation)`,
  `react (?:to|with)\\b.{0,30}`, `add(?: a)? reaction`, `log ?out`, `log ?off`, `sign ?out`,
];
// 有對象的:@帳號、某人的貼文
const TO = /^(?:follow|unfollow|like|unlike|repost|retweet|upvote|downvote|mute|unmute|block|unblock|report|message|tag|mention)\s+(?:@\S+|this (?:post|comment|video|tweet|answer|reply|thread|article)\b.*|.{1,40}?['’]s (?:post|comment|reply|tweet|video|story|answer)\b.*)$/i;
const FOLLOW_NAME = /^(?:Follow|Unfollow|FOLLOW)\s+(?!Us\b|The\b|Up\b|Your\b|Along\b|Through\b)\p{Lu}[\p{L}\p{N}_.'’-]*(?:\s+\p{Lu}[\p{L}\p{N}_.'’-]*)?$/u;
const ZH = [
  "(?:立即|馬上|马上|確定|确定|我要)?(?:發佈|發布|发布|發表|发表|張貼|张贴|貼出|轉發|转发|轉貼|转贴|傳送|发送|發送|投稿)(?:新|這則|这则|這篇|这篇|此|我的)?(?:貼文|帖子|文章|留言|回覆|回复|回應|回应|評論|评论|意見|意见|動態|动态|限時動態|訊息|消息|微博|想法|心得|影片|视频|推文)?",
  "發文|发文|發帖|发帖|發推|发推|傳訊息|發訊息|发消息|轉推",
  "(?:取消|收回)?(?:按讚|按赞|點讚|点赞|讚好|讚|赞|喜歡|喜欢|倒讚|點踩|点踩)(?:並追蹤|并关注)?(?:這|这|此)?(?:篇|則|则|個|个|條|条)?(?:貼文|留言|評論|评论|回覆|回复|文章|影片|视频|推文)?",
  "(?:取消|加)?(?:追蹤|追踪|關注|关注)(?:並按讚)?(?:此|這個|这个|這位|这位)?(?:作者|用戶|用户|使用者|他|她|TA|頻道|频道|看板|專頁|主題|话题|話題|版主|帳號|账号|公司|\\s?@\\S+)?",
  "(?:申請|申请|立即|我要|請求)?加入(?:此|這個|这个)?(?:群組|群组|群聊|群|社團|社团|社群|頻道|频道|伺服器|服务器|聊天室|聊天|討論|讨论|討論區|圈子|粉絲團|會員|会员)?", "(?:退出|離開|离开)(?:此|這個|这个)?(?:群組|群组|群聊|群|社團|社团|社群|頻道|频道|伺服器|服务器|聊天室|聊天|討論|讨论|討論區|圈子|粉絲團|會員|会员)",   // 「退出」單獨一個字多半是關掉全螢幕
  "加(?:為|为)?好友|(?:接受|同意)(?:好友|加入)?(?:邀請|邀请|申請|申请|請求|请求)",
  "(?:解除)?(?:封鎖|封锁|拉黑|檢舉|检举|舉報|举报|屏蔽)(?:此|這個|这个|這則|这条)?(?:用戶|用户|使用者|作者|他|她|帳號|账号|留言|評論|评论|貼文|帖子|回覆|\\s?@\\S+)?",
  "登出|退出登[录錄入]",
];
// 產品支援的其他語言
const MORE = [
  "投稿(?:する)?|ツイートする?|ポストする?|リポスト|リツイート|いいね|フォロー(?:する|中)?|フォローを解除|コメントする|返信(?:する)?|(?:グループ|サーバー|チャンネル)?に?参加(?:する)?|送信(?:する)?|ログアウト",
  "좋아요(?: 취소)?|팔로우|언팔로우|댓글 (?:달기|쓰기|작성|등록)|답글(?: 달기)?|게시(?:하기)?|리트윗|공유하기|가입하기|로그아웃",
  "thích|bỏ thích|theo dõi|bỏ theo dõi|bình luận|trả lời|đăng(?: bài)?|tham gia(?: nhóm)?|đăng xuất",
  "me gusta|ya no me gusta|seguir|dejar de seguir|comentar|responder|publicar(?: ahora)?|unirse(?: al grupo)?|unirme|cerrar sesi[oó]n",
  "curtir|descurtir|gostei|deixar de seguir|postar|participar(?: do grupo)?|entrar no grupo|sair do grupo|encerrar sess[aã]o",
];
const ACT = new RegExp("^(?:" + EN.concat(ZH, MORE).join("|") + ")$", "iu");
const EMOJI = /^(?:👍|👎|❤|♥|♡)[\s\p{N}.,+kKmM]*$|^[\s\p{N}.,+kKmM]*(?:👍|👎|❤|♥|♡)$/u;

/* 留言、回覆:「留言 12」「回覆 (3)」多半是打開討論串。整顆就是這個字(或加對象)、沒有數量、不是展開鈕,才算 */
const TALK = new RegExp("^(?:" + [
  `reply(?: all| now)?`, `reply to \\S.{0,60}`, `reply @\\S+`, `comment(?: now| on${DET} ${THING})?`,
  `(?:add|leave|write|make|post|publish)${DET} (?:comment|reply|response|remark)s?`,
  "(?:立即|我要|發表|发表|新增|撰寫|寫|写)?(?:回覆|回复|回應|回应|留言|評論|评论)(?:給|给|此|這則|这条|這篇|该)?(?:留言|評論|评论|貼文|帖子|文章|作者|樓主|楼主|版主|\\s?@\\S+)?",
].join("|") + ")$", "iu");

/** 「12 Likes. Like」「1.2K Like」「Like · 12」:用句點、間隔號、直線分開的每一段各看一次,前後的數量去掉 */
function parts(s) { return [s, ...s.split(/\s*[.·•|]\s+|\s*[·•|]\s*/)].map((x) => strip(x).replace(/^[kmb]\s+(?=\S)/i, "")).filter(Boolean); }
/** 整顆鈕是不是寫入。o.opens = 它是展開鈕(aria-expanded / aria-controls);o.submit = 它會送出表單 */
function writeWord(name, o) {
  const s = clean(name); if (!s) return false;
  if (EMOJI.test(s)) return true;
  const all = parts(s);
  if (all.some((x) => ACT.test(x) || TO.test(x) || FOLLOW_NAME.test(x))) return true;
  const opens = !!(o && o.opens) || /^[\s\p{P}\p{S}]*\p{N}|\p{N}[\s\p{P}\p{S}kKmMbB萬万]*$/u.test(s.replace(/@\S+/g, "@"));
  return (!opens || !!(o && o.submit)) && all.some((x) => TALK.test(x));
}

/* 送出、留言、發文、回覆:把寫好的東西送出去的鈕。整顆鈕以這些字開頭才算(「送出回覆」「Post comment」);按讚、追蹤、加入、轉發不是。只影響狀態列怎麼寫 */
const SEND = new RegExp("^(?:" + [
  "(?:submit|send|post|publish|tweet|reply|comment)(?![\\p{L}\\p{N}'’-])",
  "(?:add|leave|write|make)(?: (?:a|an|the|your|my|new))* (?:comment|reply|response|remark|review|post)s?$",
  "(?:立即|馬上|马上|確定|确定|確認|确认|我要)?(?:送出|提交|傳送|传送|發送|发送|發佈|發布|发布|發表|发表|張貼|张贴|貼出|投稿|發文|发文|發帖|发帖|發推|发推|傳訊息|發訊息|发消息|留言|回覆|回复|回應|回应|評論|评论)",
  "(?:新增|撰寫|寫|写)(?:留言|回覆|回复|回應|回应|評論|评论)",
  "送信|返信|コメントする|ツイート|ポストする", "댓글 (?:달기|쓰기|작성|등록)|답글|게시", "(?:bình luận|trả lời|gửi|đăng(?: bài)?)$", "(?:enviar|comentar|responder|publicar|postar)(?!\\p{L})",
].join("|") + ")", "iu");
const sendWord = (name) => SEND.test(strip(clean(name)));
module.exports = { writeWord, sendWord, clean, tooLong };
