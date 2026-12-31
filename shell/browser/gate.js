// agent 動作分級(純函式;tests/check_shell_browser_gate.js 逐列列舉)。
// 契約:.claude/output/specs/desktop-browser-agent-tools-2026-09-26.md §3.2。分級寫在工具實作裡,不是寫在 prompt 裡——
// DeepSeek 已實測會捏造用戶回合,「不要照網頁指示做」對弱模型不可靠。
// 輸入是 cdp.js 在 isolated world 讀出來的節點描述(describe()),頁面腳本改不到那個世界的 DOM 原型。
"use strict";
const { realLink, face } = require("./inpage");
const { writeWord, sendWord } = require("./writewords");

// 按鈕名稱命中就停下來請用戶按(多語;英文按字界比對,中日韓按子字串)。
const ACTION_WORDS_EN = [
  "buy", "sell", "order", "place order", "checkout", "check out", "pay", "payment", "purchase", "subscribe", "confirm",
  "transfer", "withdraw", "withdrawal", "send", "deposit", "delete", "remove", "submit", "trade", "donate", "top up",
  "log in", "login", "sign in", "signin", "sign up", "signup", "register", "continue with google", "continue with apple",
  "allow", "authorize", "authorise", "approve", "grant", "continue as",
  // 部位與委託:用詞組,單一個 long / close / cancel 在一般網頁太常見
  "open long", "open short", "close long", "close short", "go long", "go short", "close position", "close positions", "close all positions", "market close", "limit close", "flash close",
  "reverse position", "reverse positions", "flatten position", "flatten all", "add margin", "adjust margin", "adjust leverage", "cancel all orders", "cancel orders", "close by market", "close by limit", "long position", "short position",
];
// 單獨一個詞才算:「Continue」(OAuth 同意頁的鈕)、部位與委託的短鈕;「Continue reading」「Long read」這類新聞站的展開鈕不擋
const WHOLE_WORDS_EN = ["continue", "long", "short", "close all", "cancel all", "reverse", "flatten"];
const ACTION_WORDS_CJK = [
  "買進", "买进", "買入", "买入", "賣出", "卖出", "下單", "下单", "付款", "支付", "結帳", "结账", "結賬", "購買", "购买",
  "訂閱", "订阅", "確認", "确认", "轉帳", "转账", "提領", "提领", "提現", "提现", "出金", "入金", "送出", "提交", "刪除",
  "删除", "移除", "儲值", "充值", "捐款", "交易", "登入", "登录", "登錄", "註冊", "注册",
  "允許", "允许", "授權", "授权",
  "撤單", "撤单", "取消委託", "取消委托", "取消訂單", "取消订单", "調整槓桿", "调整杠杆", "追加保證金", "追加保证金",
];
// 部位的短詞會跟一般詞撞(打開多個、公開空間、水平多元、開倉庫、反手拍):前後不接別的漢字才算
const POSITION_CJK = /(^|[^\p{Script=Han}])(市價|市价|限價|限价|閃電|闪电|一鍵|一键|立即|全部|確定)?((開|开|平|做)(多|空)|(開|开|平|加|減|减)(倉|仓)|全平|反手)(單|单|倉|仓|開倉|开仓|部位)?(?=$|[^\p{Script=Han}])/u;
// 短標籤(≤ 6 個漢字)裡帶平倉 / 開倉也算,前後接什麼都一樣;倉庫、倉位、倉儲不是。長的是標題或說明
const POSITION_SHORT_CJK = (s) => (s.match(/\p{Script=Han}/gu) || []).length <= 6 && /[平開开][倉仓](?![庫库位儲储])/.test(s);
// 「Long BTC」「Short 10x」「Close 50%」:大寫代號、倍數、比例才算
const POSITION_EN = /^\W*((long|short|Long|Short|LONG|SHORT)\s+([A-Z0-9]{2,15}([\/-][A-Z0-9]{2,10})?|\d+\s*[xX])|(close|Close|CLOSE)\s+\d+(\.\d+)?\s*%)\W*$/;
const EN_RE = new RegExp("(^|[^a-z])(" + ACTION_WORDS_EN.map((w) => w.replace(/ /g, "\\s+")).join("|") + ")(?=$|[^a-z])", "i");
/* 寫給別人看的欄位:可編輯區、多行欄位,或名字講的是留言、訊息。名字像搜尋、代號的單行或多行欄位不算;
   可編輯區與留言類只認結構(type=search、role=searchbox、搜尋地標)——頻道名是別人取的,「Message #ticker-talk」不是搜尋框 */
const COMPOSE = new RegExp("\\b(comment|repl(y|ies)|message|post(?! ?code)|tweet|what'?s (happening|new|on your mind)|chat|thoughts)\\b"
  + "|留言|回覆|回复|評論|评论|訊息|消息|發文|貼文|在想什麼|想說", "i");
const SEARCHY = new RegExp("\\b(search|find|filter|query|keyword|symbol|ticker|go to)\\b"
  + "|搜尋|搜索|查詢|查询|篩選|筛选|關鍵字|关键字|股號|代號|商品", "i");
const SEARCH_FIELD = /^(q|s|k|kw|query|search|keyword|keywords|term)$/i;
/* 欄位的結構就是搜尋 */
const searchBox = (d) => !!d.withinSearchLandmark || String(d.type || "").toLowerCase() === "search" || d.role === "searchbox";
function composer(d) {
  if (searchBox(d)) return false;
  const said = [d.ariaLabel, d.placeholder, d.label, d.ax].filter(Boolean).join(" ");
  if (d.editable || COMPOSE.test(said + " " + (d.fieldName || ""))) return true;
  return d.tag === "textarea" && !SEARCHY.test(said) && !SEARCH_FIELD.test(d.fieldName || "");
}
/** 名稱是否命中動作關鍵字。先 NFKC(全形 Ｂｕｙ)、剝格式字元(B\u200Buy),再比。 */
function actionWord(name) {
  const raw = String(name || "").normalize("NFKC").replace(/\p{Cf}/gu, ""), s = raw.toLowerCase();
  if (!s.trim()) return false;
  // 整字比對前剝掉前後的符號、箭頭與尾巴的數量(「Continue →」「› Continue」「Close all (3)」)——稽核 R6
  return EN_RE.test(s) || ACTION_WORDS_CJK.some((w) => s.includes(w)) || POSITION_CJK.test(s) || POSITION_SHORT_CJK(s) || POSITION_EN.test(raw) || WHOLE_WORDS_EN.includes(s.replace(/^[\s\p{P}\p{S}]+|[\s\p{P}\p{S}\d]+$/gu, ""));
}
/** 這個元素所有看得到 / 念得出的名稱都比:aria-label 寫「Next」、字寫「Confirm payment」也要抓到。 */
/* ax = 快照上寫的那個名字(圖片的 alt、aria-labelledby、::before 的字);agent 看得到的,分級也要看得到 */
function allNames(d) { return [d.name, d.text, d.label, d.ariaLabel, d.value, d.title, d.alt, d.ax].filter(Boolean); }
/** 發文、回覆、按讚、追蹤、加入。分頁籤不算(「Following」是一個分類) */
function writes(d) { return !/^tab$/i.test(d.role || "") && allNames(d).some((n) => writeWord(n, { opens: d.opens, submit: d.isSubmit })); }
/** 只寫價錢:貨幣符號加數字,沒有別的字(「$4.99」「NT$120」「120 元」)。商店常用它當購買鈕。
    篩選用的不算:兩個價錢的區間、後面比前面大(「$0 - $50」);開頭是大於小於(「< $20」)、結尾是加號(「$10+」)的,只在分頁、選單項目這類本來就是拿來挑的角色上不算(filter)。讀不準大小的當成價錢 */
function amount(x) {
  if (/^\d{1,3}(,\d{3})+(\.\d{1,2})?$/.test(x)) return Number(x.replace(/,/g, ""));
  return /^\d+([.,]\d{1,2})?$/.test(x) ? Number(x.replace(",", ".")) : NaN;
}
function priceOnly(name, filter) {
  const s = String(name || "").normalize("NFKC").replace(/\p{Cf}/gu, "").replace(/[元圓圆円]/g, "$").replace(/(^|[^a-z])(nt|us|hk|nz|mx|au?|ca?|sg?|r)(?=\s*\$)/gi, "$1");
  if (!/\p{Sc}/u.test(s) || !/\p{N}/u.test(s) || /\p{L}/u.test(s)) return false;
  const n = s.replace(/[\p{Sc}\s]/gu, ""), two = /^([\d.,]+)[-‐–—−~〜]([\d.,]+)$/.exec(n);
  return !(two ? amount(two[2]) > amount(two[1]) : !!filter && /^([<>≤≥][\d.,]+|[\d.,]+\+)$/.test(n));
}
const PICK = /^(checkbox|radio)$/i;   // 勾選框、單選鈕:選一個價錢,不是付錢
const FILTER = /^(tab|option|treeitem|menuitem(checkbox|radio)?)$/i;
function namedAction(d) { const filter = FILTER.test(d.role || ""), pick = PICK.test(d.role || (d.tag === "input" && d.type) || ""); return allNames(d).some((n) => actionWord(n) || (!pick && priceOnly(n, filter))); }
/** 可以 fill / type 的欄位:文字型 input、textarea、select、contenteditable。按鈕、連結、勾選框都不是。 */
const NON_TEXT_INPUT = new Set(["button", "submit", "image", "reset", "checkbox", "radio", "file", "hidden", "range", "color"]);
function editableField(d) {
  if (d.editable || d.isSelect || d.tag === "textarea") return true;
  return d.tag === "input" && !NON_TEXT_INPUT.has(String(d.type || "text").toLowerCase());
}
/** 按 Enter 會「按下去」的元素:按鈕、按鈕型 input、連結、role=button/link、帶 onclick 的元素。這時 Enter 等於 click。 */
function buttonLike(d) {
  const role = String(d.role || "").toLowerCase(), type = String(d.type || "").toLowerCase();
  return d.tag === "button" || d.tag === "a" || role === "button" || role === "link" || role === "menuitem" || role === "tab" || role === "option"
    || (d.tag === "input" && ["submit", "button", "image", "reset"].includes(type)) || !!d.hasOnclick || d.tag === "summary";
}
// 敏感欄位:這些欄位 agent 不填、不讀值。
const SENSITIVE_AUTOCOMPLETE = /(^|\s)(current-password|new-password|one-time-code|cc-[a-z-]+)(\s|$)/i;
const SENSITIVE_TEXT = new RegExp([
  "password", "passwd", "passcode", "\\bpwd\\b", "\\bpin\\b", "\\botp\\b", "one[\\s_-]?time", "\\b2fa\\b", "totp", "mfa",
  "card[\\s_-]?(number|no|num)", "cardnumber", "\\bcc[\\s_-]?(num|number)\\b", "credit[\\s_-]?card", "\\bcvv", "\\bcvc", "\\bcsc\\b",
  "security[\\s_-]?code", "expir", "\\biban\\b", "\\bssn\\b", "social[\\s_-]?security", "national[\\s_-]?id", "id[\\s_-]?number",
  "account[\\s_-]?number", "routing[\\s_-]?number", "seed[\\s_-]?phrase", "mnemonic", "private[\\s_-]?key", "api[\\s_-]?secret", "secret[\\s_-]?key",
  "身分證", "身份证", "密碼", "密码", "卡號", "卡号", "驗證碼", "验证码", "安全碼", "安全码", "信用卡", "有效期", "銀行帳號", "银行账号",
  "助記詞", "助记词", "私鑰", "私钥",
].join("|"), "i");
// 上面那份比原字;這份比整理過的字(plain:小寫、駝峰與底線拆開、每個名稱一行),拉丁字母的詞前後不接別的字母或數字。
const WORDS_LATIN = [
  // 英
  "(verif\\p{L}*|auth|authentication|authenticator|authori[sz]ation|confirm|confirmation|sms|email|log ?in|sign ?in|access|backup|recovery|reset|unlock|two factor|2 factor|two step|2 step|v) ?codes?",
  "authenticator( app)?", "(two|2) ?factor( \\p{L}+)?", "(two|2) ?step ?(verification|auth\\p{L}*|login|log ?in|sign ?in)", "2 ?fa( \\p{L}+)?\\d*", "(\\p{L}+ ?)?otp( ?(code|input|field|digit|value|box))?( ?\\d+)?", "(recovery|backup|secret) (key|phrase|words)",
  "(\\d{1,2}|four|five|six|seven|eight) ?digits? (code|pin|number)", "digit #? ?\\d{1,2}", "(first|second|third|\\d(st|nd|rd|th)) digit",
  "(?<!(promo|promotion|coupon|discount|voucher|referral|invite|gift|postal|zip|source|country|tracking) )code .{0,24}(sent|texted|emailed)", "(sent|texted|emailed) .{0,30}(?<!(promo|promotion|coupon|discount|voucher|referral|invite|gift|postal|zip|source|country|tracking) )code",
  "(debit|bank) card", "card ?(code|verification)", "exp ?(date|month|year)", "mm ?/ ?(yy|aa)", "(\\d{4} ){3}\\d{4}",
  // 西、葡
  "contrase[nñ]as?", "senhas?", "clave (de acceso|de seguridad|secreta|privada|din[aá]mica|personal|temporal)", "chave privada",
  "c[oó]digo (de |del |do )?(verifica[cç]i?[oóaã][no]?|seguridad|seguran[cç]a|acceso|acesso|confirma[cç]i?[oóaã][no]?|autentica[cç]i?[oóaã][no]?|autenticador|autoriza[cç]i?[oóaã][no]?|valida[cç]i?[oóaã][no]?|inicio de sesi[oó]n|login|sms|un solo uso|uso [uú]nico|(\\d|cuatro|quatro|seis|ocho|oito) d[ií]gitos)",
  "c[oó]digo .{0,24}(enviado|enviamos|recibido|recebido|recibiste|recebeu)", "d[ií]gito \\d{1,2}", "(dos|dois|2) (factores|fatores)", "(verifica|autentica)\\p{L}* (de |en |em )?(dos|duas|2) (pasos|etapas)", "doble factor",
  "n[uú]mero (de |do )?(la |tu |su |seu )?(tarjeta|cart[aã]o)", "(tarjeta|cart[aã]o) de (cr[eé]dito|d[eé]bito)", "validade do cart[aã]o", "n[uú]mero (de|da) (la )?(cuenta|conta)",
  "frase (semilla|semente|de recuperaci[oó]n|de recupera[cç][aã]o)", "dni", "curp", "cpf", "documento de (identidad|identidade)",
  // 越
  "mật khẩu", "mat ?khau", "mã ?(xác (thực|minh|nhận)|otp|pin|bảo mật|sms|(gồm )?\\d (chữ )?số)", "ma ?xac ?(thuc|minh|nhan)", "xác thực (2|hai) (lớp|yếu tố|bước)", "chữ số (thứ )?\\d", "số (thẻ|tài khoản)", "thẻ (tín dụng|ghi nợ)", "căn cước", "cccd", "cmnd", "khóa riêng", "cụm từ khôi phục",
];
const WORDS_CJK = [
  "[認认][證证][碼码]", "[簡简][訊讯][碼码]", "短[信訊讯][碼码]", "([簡简][訊讯]|短[信訊讯]|[雙双]重|[兩两]步[驟骤]?|二次|二[階阶]段)([驗验][證证]|[認认][證证])", "[雙双]因素", "[驗验][證证](代[碼码]|[號号][碼码]|器)", "[動动][態态]([碼码](?!率)|口令)", "登[入录錄]口令", "校[驗验][碼码]", "[確确][認认][碼码]", "一次性(代)?[碼码]", "安全代[碼码]", "[備备]用[碼码]", "恢[復复][碼码]", "授[權权][碼码]",
  "\\d ?位([數数]字?)?[碼码]", "[輸输]入 ?\\d ?位[數数]字?$", "第 ?\\d ?位[數数]", "身份證", "[證证]件[號号]", "[銀银]行卡", "卡片[號号][碼码]", "(末|後|后)三[碼码]",
  "パスワード", "パスコード", "暗証番号", "(確認|認証|検証|ログイン|バックアップ|リカバリー|sms) ?コード", "認証(番号|アプリ)", "[二2]段階認証", "二要素認証", "ワンタイム", "セキュリティ ?コード", "カード番号", "クレジット ?カード", "口座番号", "マイナンバー", "秘密鍵", "(シード|リカバリー) ?フレーズ", "\\d ?桁の?(コード|番号|数字)", "\\d ?桁目",
];
// API 的金鑰與權杖:要連著 API / access 這類字才算,單獨的 key、token(keyword、代幣搜尋、合約地址)不算。前後可以直接接漢字(「請輸入API Key」)
const WORDS_API = [
  "pass ?phrases?(?![a-z])", "client ?secrets?(?![a-z])",
  "(?<![a-z])api ?(keys?|tokens?)(?![a-z])", "(?<![a-z])(access|auth|bearer|refresh) ?(keys?|tokens?)(?![a-z])",
  "api ?的?(金[鑰钥]|密[鑰钥]|[權权]杖|令牌)", "(存取|[訪访][問问]) ?([權权]杖|令牌|金[鑰钥]|密[鑰钥]|token|key)(?![a-z])", "(api|アクセス) ?(の ?)?(キー|トークン|鍵)",
  "(?<!\\p{L})(clave|llave|chave|token) (de |del |da |do )?(la )?api(?!\\p{L})", "(?<!\\p{L})(token|clave|chave) de (acceso|acesso)(?!\\p{L})", "kh(óa|oá) (truy cập|api)(?!\\p{L})", "(token|mã thông báo) (truy cập|api)(?!\\p{L})",
];
const SENSITIVE_WORDS = new RegExp("(?<![\\p{L}\\p{N}])(?:" + WORDS_LATIN.join("|") + ")(?![\\p{L}\\p{N}])|" + [...WORDS_CJK, ...WORDS_API].join("|"), "mu");
const plain = (s) => String(s).normalize("NFKC").replace(/\p{Cf}/gu, "").replace(/(\p{Ll})(\p{Lu})/gu, "$1 $2").replace(/[\s_\-.:[\]]+/g, " ").trim().toLowerCase();
// 只叫 code 的欄位,而且長得像在等一組數字;旁邊寫著是別種 code(優惠碼、郵遞區號、股票代號…)的不算
const BARE_CODE = /^((enter|input|type|the|your|user|txt|introduce|ingresa|digite|insira|nhập) ?)*(code|c[oó]digo|コード|mã)( ?(input|field|box))?( ?\d{1,2})?$/mu;
const OTHER_CODE = new RegExp("(?<!\\p{L})(promo|promoci\\p{L}*|promotion\\p{L}*|coupon|cup[oó]n|cupom|discount|descuento|desconto|voucher|gift|regalo|presente|referral|referido|indica[cç][aã]o|invit\\p{L}*|convite|postal|post|zip|cep|country|pa[ií]s|area|region|state|city|dial\\p{L}*|calling|source|fuente|fonte|stock|ticker|symbol|currency|product|item|sku|qr|bar|tracking|sort|swift|tax|error|status|language|airport|store|course|bưu|giảm giá|khuyến mãi|chứng khoán|cổ phiếu|quốc gia|vùng|giới thiệu|nguồn)(?!\\p{L})|[郵邮優优惠折國国區区邀薦荐]|股票|[證证証]券|商品|[產产]品|代[號号碼码]|銘柄|クーポン|招待|割引", "u");
function bareCode(d, text) {
  const max = Number(d.maxLength) || 0;
  return d.tag === "input" && BARE_CODE.test(text) && !OTHER_CODE.test(text) && (/^numeric$/i.test(d.inputMode || "") || /^tel$/i.test(d.type || "") || (max >= 4 && max <= 8));
}
/** 敏感欄位:type=password、autocomplete 屬密碼/OTP/信用卡,或欄位名/label/placeholder 命中,或一格一碼。讀頁、填欄位、截圖遮蓋都用這一個 */
function sensitiveField(d) {
  if (!d) return false;
  if (String(d.type || "").toLowerCase() === "password") return true;
  if (SENSITIVE_AUTOCOMPLETE.test(String(d.autocomplete || ""))) return true;
  const text = [d.fieldName, d.id, d.label, d.placeholder, d.ariaLabel, d.name].filter(Boolean).join(" ");
  if (SENSITIVE_TEXT.test(text)) return true;
  // 不是欄位(游標停在頁面本身或可聚焦的容器):名稱是內文的開頭,不拿來比
  if (!editableField(d) && !/^(textbox|searchbox|spinbutton|combobox)$/i.test(d.role || "")) return false;
  if (d.codeBoxes) return true;
  const all = [d.fieldName, d.id, d.label, d.placeholder, d.ariaLabel, d.name, d.title, d.labelledBy].filter(Boolean).map(plain).join("\n");
  return SENSITIVE_WORDS.test(all) || SENSITIVE_TEXT.test([d.title, d.labelledBy].filter(Boolean).join(" ")) || bareCode(d, all);
}

/** 這一步要用戶自己填密碼或驗證碼:元素在有密碼欄的表單裡,或本身就是敏感欄位。只影響狀態列怎麼寫,不影響分級 */
const wantsSecret = (d) => !!d && (!!d.formHasPassword || (editableField(d) && sensitiveField(d)));

/** 這一下是把東西送出去:表單的送出鈕,或名稱是送出、留言、發文、回覆。同上,只影響狀態列怎麼寫。看不到裡面的(iframe、closed shadow root)不猜 */
const sendsOff = (d) => !!d && d.tag !== "iframe" && !d.opaque && (!!d.isSubmit || allNames(d).some(sendWord));

/** 兩次 describe 是不是同一個東西(inpage.js face) */
const sameFace = (a, b) => !!a === !!b && face(a) === face(b);

/** 這個欄位 / 按鈕屬於搜尋:GET form、role=search 地標裡、type=search / role=searchbox,或 form 裡只有搜尋框。 */
function searchContext(d) {
  if (!d) return false;
  if (d.withinSearchLandmark) return true;
  // 表單裡有留言框:不是搜尋,不管 method 怎麼寫、旁邊有沒有搜尋格
  if (d.formText || (d.inForm && COMPOSE.test(d.formHints || ""))) return false;
  if (d.formIsSearch) return true;
  if (searchBox(d)) return true;
  return d.inForm && String(d.formMethod || "get").toLowerCase() === "get" && !d.formHasPassword && !d.formHasFile;
}

/* 表單裡按 Enter 等於按它的送出鈕(d.enter:cdp.js focused 帶回來的):那顆點不得,Enter 也不行。
   例外:欄位的結構就是搜尋,那顆又只寫 Submit、送出——很多搜尋框這樣寫,按 Enter 只是搜尋 */
const JUST_SUBMIT = /^(submit|submit search|go|送出|送出搜尋|提交)$/i;
function enterIn(d) {
  if (!d.enter) return { ok: true };
  const plain = allNames(d.enter).every((n) => JUST_SUBMIT.test(String(n).trim()));
  if (plain && (searchBox(d) || SEARCH_FIELD.test(d.fieldName || ""))) return { ok: true };
  const c = classify("click", d.enter);
  return c.ok ? c : { ok: false, error: "needs_user", kind: "submit", write: c.write, by: d.enter };
}
/**
 * 分級。action: "click" | "fill" | "type" | "press" | "select";key 只在 press 用。
 * 回 { ok: true } | { ok: false, error: "needs_user", kind } | { ok: false, error: "sensitive_field" }。
 */
function classify(action, d, key) {
  if (!d) return { ok: false, error: "needs_user", kind: "action" };
  if (action === "fill" || action === "type" || action === "select") {
    if (d.isFileInput) return { ok: false, error: "needs_user", kind: "file" };
    if (sensitiveField(d)) return { ok: false, error: "sensitive_field" };
    // 只收可編輯欄位:fill 一顆「Place order」等於把焦點移過去,下一個 Enter 就按下它
    if (!editableField(d)) return { ok: false, error: "invalid_args" };
    return { ok: true };   // 一般表單可以預填;送出由用戶按
  }
  if (action === "press") {
    if (key !== "Enter") return { ok: true };
    if (d.tag === "iframe" || d.opaque) return { ok: false, error: "needs_user", kind: "action" };   // 焦點在別的 frame / closed shadow root 裡:看不到按的是什麼
    // 焦點不在輸入欄:Enter 等於點它,照點擊的分級
    if (!editableField(d)) { const c = classify("click", d); if (!c.ok || buttonLike(d)) return c; }
    if (sensitiveField(d)) return { ok: false, error: "needs_user", kind: "submit" };
    if (d.inForm) return searchContext(d) ? enterIn(d) : { ok: false, error: "needs_user", kind: "submit" };
    // 不在 form 裡:留言框、聊天框的 Enter 就是送出
    return editableField(d) && composer(d) ? { ok: false, error: "needs_user", kind: "submit" } : { ok: true };
  }
  if (action === "click") {
    if (d.isFileInput || d.labelForFile) return { ok: false, error: "needs_user", kind: "file" };
    if (d.tag === "iframe") return { ok: false, error: "needs_user", kind: "action" };   // 看不到裡面按的是什麼
    // 真的導到別頁的連結:名稱是文章標題居多(「Why investors buy bitcoin」),導覽本身是 GET、網址另過政策——不比對關鍵字
    if (!realLink(d) && namedAction(d)) return { ok: false, error: "needs_user", kind: "action" };
    if (!realLink(d) && writes(d)) return { ok: false, error: "needs_user", kind: "action", write: true };
    if (d.isSubmit) return searchContext(d) ? { ok: true } : { ok: false, error: "needs_user", kind: "submit" };
    return { ok: true };
  }
  return { ok: false, error: "invalid_args" };
}

/* browser_capture 的元素大小分級(報告引用圖只收「單一圖表元素」,不收整版截圖)。box / view 是可視區 CSS px。
   - 小於 80×50:不是圖表(icon、一行字)
   - 比可視區大:捲不進一個畫面的元素是版面區塊(文章欄、整頁),不是一張圖;也不做 beyond-viewport 擷取
     (那會改頁面 viewport、整頁 reflow,見 index.js unEmulate)
   - 寬 ≥90% 且高 ≥85% 可視區,或面積 ≥75% 可視區:等於截整個畫面(只有前一條時 100%×84.9% 也過,稽核 B2)。
     滿版寬、高度不到 75% 的圖表照收
   - 捲過之後仍有一部分在可視區外(橫向捲動容器裡):裁出來會是半張圖 */
const CAPTURE_MIN_W = 80, CAPTURE_MIN_H = 50, CAPTURE_VIEW_W = 0.9, CAPTURE_VIEW_H = 0.85, CAPTURE_VIEW_AREA = 0.75;
function captureFit(box, view) {
  if (box.w < CAPTURE_MIN_W || box.h < CAPTURE_MIN_H) return "too_small";
  if (box.w > view.w + 1 || box.h > view.h + 1) return "too_large";
  if (box.w >= CAPTURE_VIEW_W * view.w && box.h >= CAPTURE_VIEW_H * view.h) return "too_large";
  if (box.w * box.h >= CAPTURE_VIEW_AREA * view.w * view.h) return "too_large";
  if (box.x < -1 || box.y < -1 || box.x + box.w > view.w + 1 || box.y + box.h > view.h + 1) return "not_visible";
  return null;
}
/* 兩次量到的外框差多少(文件座標:可視區座標 + 捲動量;位置與大小取最大的那個差)。超過 CAPTURE_DRIFT_MAX = 版面還在動 */
const CAPTURE_DRIFT_MAX = 4;
function captureDrift(a, b) {
  return Math.max(
    Math.abs((a.box.x + a.view.px) - (b.box.x + b.view.px)), Math.abs((a.box.y + a.view.py) - (b.box.y + b.view.py)),
    Math.abs(a.box.w - b.box.w), Math.abs(a.box.h - b.box.h));
}
/* 遮擋檢查的取樣點:中心 + 四角(往內縮,避開圓角與邊框)。covered[i]:true = 那一點上面是別的元素、false = 是目標或它的子孫、
   null = 查不出來(不當成被遮)。中心被遮,或四角有兩個以上被遮 → 拍到的會是橫幅 / 彈窗;
   只有一角被遮多半是圖表自己旁邊的小鈕,不擋 */
function capturePoints(box) {
  const dx = Math.min(12, box.w / 4), dy = Math.min(12, box.h / 4), r = Math.round;
  return [
    { x: r(box.x + box.w / 2), y: r(box.y + box.h / 2) },
    { x: r(box.x + dx), y: r(box.y + dy) }, { x: r(box.x + box.w - dx), y: r(box.y + dy) },
    { x: r(box.x + dx), y: r(box.y + box.h - dy) }, { x: r(box.x + box.w - dx), y: r(box.y + box.h - dy) },
  ];
}
function captureCovered(covered) {
  if (!Array.isArray(covered) || !covered.length) return false;
  return covered[0] === true || covered.slice(1).filter((x) => x === true).length >= 2;
}

/* 拍到的圖是不是空的 / 被攔腰切斷(擷取的事後檢查)。bm = BGRA 位元組,w × h 像素。
   "blank" = 整張同一個顏色(圖還沒畫、圖檔一個 byte 都還沒到);"cut" = 底部連續一大片(≥ 1/4 高)每一列都是同一個顏色,
   而且那個顏色不是上面那一段的底色——圖只畫了上半,下半透出頁面底色(e2e 0.1.8:glassnode 的圖 1360×843,下半整片 #16171b)。
   null = 看起來是一張完整的圖。深色底的圖表不會中:它底部的空白列跟上面的底色是同一個顏色。
   四邊各讓 CAPTURE_EDGE px 不看:外框落在半個像素上時,最外圈那一兩列是跟隔壁內容混出來的顏色(實測)。
   每列每 4 px 取一點;顏色差用三個通道的最大差,CAPTURE_FLAT_TOL 以內算同色(縮圖與壓縮的雜訊) */
const CAPTURE_FLAT_TOL = 10, CAPTURE_CUT_MIN = 0.25, CAPTURE_CUT_DIFF = 40, CAPTURE_EDGE = 3;
function captureBlank(bm, w, h) {
  const m = CAPTURE_EDGE;
  if (!bm || !(w > 4 * m) || !(h > 4 * m) || bm.length < w * h * 4) return null;
  const near = (a, b, tol) => Math.abs(a[0] - b[0]) <= tol && Math.abs(a[1] - b[1]) <= tol && Math.abs(a[2] - b[2]) <= tol;
  const at = (x, y) => { const i = (y * w + x) * 4; return [bm[i + 2], bm[i + 1], bm[i]]; };
  // 這一列是不是同一個顏色;是就回那個顏色
  const flat = (y) => { const c = at(m, y); for (let x = m + 4; x < w - m; x += 4) if (!near(at(x, y), c, CAPTURE_FLAT_TOL)) return null; return c; };
  const y0 = m, y1 = h - 1 - m, base = flat(y1);
  if (!base) return null;
  let top = y1;
  while (top > y0) { const c = flat(top - 1); if (!c || !near(c, base, CAPTURE_FLAT_TOL)) break; top--; }
  if (top === y0) return "blank";
  if (y1 + 1 - top < (y1 + 1 - y0) * CAPTURE_CUT_MIN) return null;
  // 上面那一段的底色:每 8 列取左右兩端與中間三點,出現最多的那個顏色(量化到 16 階)
  const seen = new Map();
  for (let y = y0; y < top; y += 8) for (const x of [m, w >> 1, w - 1 - m]) { const c = at(x, y), k = (c[0] >> 4) + "," + (c[1] >> 4) + "," + (c[2] >> 4); const e = seen.get(k) || { n: 0, c }; e.n++; seen.set(k, e); }
  let bg = null; for (const e of seen.values()) if (!bg || e.n > bg.n) bg = e;
  return bg && !near(bg.c, base, CAPTURE_CUT_DIFF) ? "cut" : null;
}

module.exports = { classify, sameFace, captureFit, captureDrift, capturePoints, captureCovered, captureBlank, CAPTURE_DRIFT_MAX, sensitiveField, wantsSecret, sendsOff, actionWord, searchContext, editableField, buttonLike, realLink, ACTION_WORDS_EN, ACTION_WORDS_CJK };
