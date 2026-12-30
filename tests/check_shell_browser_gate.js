// agent 動作分級(shell/browser/gate.js):**列舉**分級表每一列——敏感欄位、POST form 送出、每個關鍵字(繁簡英)、
// 檔案上傳、搜尋框必過、連結 / 展開必過。故意改壞 gate.js 任一條,這支要紅。
// 跑法:node tests/check_shell_browser_gate.js
const G = require("../shell/browser/gate");
let red = 0; const t = (n, ok) => { console.log((ok ? "PASS  " : "FAIL  ") + n); if (!ok) red++; };
const input = (o) => Object.assign({ tag: "input", role: "textbox", type: "text", name: "", fieldName: "", id: "", label: "", placeholder: "", ariaLabel: "", autocomplete: "", inForm: true, formMethod: "post" }, o);
const btn = (o) => Object.assign({ tag: "button", role: "button", type: "", name: "", inForm: false, isSubmit: false }, o);
const is = (r, e, k) => !r.ok && r.error === e && (k === undefined || r.kind === k);

// ── 敏感欄位:fill / type 一律拒,Enter 在裡面也是送出 ──
const sensitive = [
  input({ type: "password" }), input({ autocomplete: "current-password" }), input({ autocomplete: "new-password" }), input({ autocomplete: "one-time-code" }),
  input({ autocomplete: "cc-number" }), input({ autocomplete: "cc-csc" }), input({ autocomplete: "cc-exp" }), input({ fieldName: "password" }), input({ fieldName: "pwd" }),
  input({ fieldName: "otp" }), input({ label: "Card number" }), input({ placeholder: "CVV" }), input({ label: "Security code" }), input({ label: "身分證字號" }),
  input({ label: "密碼" }), input({ label: "密码" }), input({ label: "卡號" }), input({ placeholder: "驗證碼" }), input({ label: "信用卡" }), input({ fieldName: "ssn" }),
  input({ label: "IBAN" }), input({ label: "Seed phrase" }), input({ label: "API Secret" }), input({ label: "Private key" }), input({ ariaLabel: "2FA code" }),
];
t("敏感欄位 fill 一律 sensitive_field(" + sensitive.length + " 種)", sensitive.every((d) => is(G.classify("fill", d), "sensitive_field")));
t("敏感欄位 type 一律 sensitive_field", sensitive.every((d) => is(G.classify("type", d), "sensitive_field")));
t("在敏感欄位按 Enter = 送出 → needs_user", sensitive.every((d) => is(G.classify("press", d, "Enter"), "needs_user", "submit")));

// 每一種寫法各放在標籤、提示字、aria-label、title、aria-labelledby 都要認得;欄位名另列(底線、連字號、駝峰)
const words = {
  en: ["Verification code", "Verify code", "Authentication code", "Authenticator code", "Auth code", "Authorization code", "Confirmation code", "SMS code", "Email code", "Login code", "Log in code", "Sign-in code", "Access code", "Backup codes", "Recovery code", "Reset code", "Unlock code", "Two-factor code", "2-step code",
    "Authenticator app", "Two-step verification", "2FA", "Recovery key", "Secret phrase", "6-digit code", "Enter the 6 digit code", "Six-digit code", "4-digit PIN", "8-digit number", "Digit 1", "Digit 2 of 6", "First digit", "3rd digit", "Enter the code we sent you", "Code sent to your phone", "We texted you a code",
    "API key", "API keys", "Your API Key (required)", "API token", "API-Key", "Access token", "Personal access token", "Access key", "Auth token", "Bearer token", "Refresh token", "Debit card", "Bank card", "Card code", "Card verification", "Exp. date", "MM / YY", "MM/YY", "Card expiry (MM/YYYY)", "Passphrase", "API Passphrase", "Client secret", "Two-step login", "2-step authentication", "2-step verification: step 1", "1234 1234 1234 1234", "Ｖｅｒｉｆｉｃａｔｉｏｎ　ｃｏｄｅ", "Verifi\u200Bcation code"],
  zh: ["認證碼", "认证码", "簡訊碼", "简讯码", "短信码", "短訊碼", "簡訊驗證", "短信验证", "簡訊認證", "雙重驗證", "双重验证", "兩步驟驗證", "两步验证", "二次验证", "二階段驗證", "雙因素", "双因素", "驗證代碼", "验证代码", "驗證號碼", "驗證器", "動態碼", "动态码", "动态口令", "登入口令", "登录口令", "校驗碼", "校验码", "確認碼", "确认码", "一次性碼", "一次性代码", "安全代碼", "備用碼", "备用码", "恢復碼", "恢复码", "授權碼", "授权码", "6 位數碼", "請輸入 6 位數字", "请输入6位数字", "驗證碼第 3 碼", "第 2 位數", "身份證", "證件號碼", "证件号", "銀行卡", "银行卡", "卡片號碼", "末三碼", "后三码", "API 金鑰", "API金鑰", "API 密鑰", "API 密钥", "API 金钥", "API 的金鑰", "API 權杖", "API 令牌", "請輸入API Key", "你的API token", "存取權杖", "存取金鑰", "訪問令牌", "访问令牌", "访问密钥", "存取 token"],
  ja: ["パスワード", "パスコード", "暗証番号", "確認コード", "認証コード", "検証コード", "ログインコード", "バックアップコード", "SMSコード", "認証番号", "認証アプリ", "二段階認証", "２段階認証", "二要素認証", "ワンタイムコード", "セキュリティコード", "セキュリティ コード", "カード番号", "ｶｰﾄﾞ番号", "クレジットカード", "口座番号", "マイナンバー", "秘密鍵", "シードフレーズ", "リカバリーフレーズ", "6桁のコード", "6桁の数字", "1桁目", "APIキー", "API キー", "ＡＰＩキー", "APIトークン", "APIの鍵", "アクセストークン", "アクセス キー"],
  es: ["Contraseña", "Contrasena", "Clave de acceso", "Clave dinámica", "Código de verificación", "Codigo de verificacion", "Código de seguridad", "Código de acceso", "Código de confirmación", "Código de autenticación", "Código de autorización", "Código de un solo uso", "Código SMS", "Código de 6 dígitos", "Código que te enviamos", "Dígito 1", "Verificación en dos pasos", "Doble factor", "Número de tarjeta", "Número de la tarjeta", "Tarjeta de crédito", "Número de cuenta", "Frase semilla", "Frase de recuperación", "DNI", "Documento de identidad", "CURP", "Clave API", "Clave de API", "Clave de la API", "Llave API", "Token de API", "Token de la API", "Token de acceso"],
  pt: ["Senha", "Código de verificação", "Codigo de verificacao", "Código de segurança", "Código de acesso", "Código de confirmação", "Código de autenticação", "Código de 6 dígitos", "Código enviado por SMS", "Verificação em duas etapas", "Dois fatores", "Número do cartão", "Cartão de crédito", "Validade do cartão", "Número da conta", "Frase de recuperação", "Chave privada", "CPF", "Chave API", "Chave de API", "Chave da API", "Token da API", "Token de acesso", "Chave de acesso"],
  vi: ["Mật khẩu", "Mã xác thực", "Mã xác minh", "Mã xác nhận", "Mã OTP", "Mã bảo mật", "Mã gồm 6 chữ số", "Nhập mã 6 số", "Xác thực 2 lớp", "Xác thực hai yếu tố", "Chữ số thứ 1", "Số thẻ", "Thẻ tín dụng", "Thẻ ghi nợ", "Số tài khoản", "Căn cước công dân", "CCCD", "CMND", "Khóa riêng", "Khóa API", "Khoá API", "Khóa truy cập", "Token API", "Token truy cập", "Mã thông báo truy cập", "Cụm từ khôi phục", "Ma\u0323\u0302t kha\u0302\u0309u"],
};
for (const [lang, list] of Object.entries(words)) {
  const miss = list.filter((w) => !["label", "placeholder", "ariaLabel", "title", "labelledBy"].every((k) => is(G.classify("fill", input({ [k]: w })), "sensitive_field")));
  t("敏感欄位的寫法 " + lang + "(" + list.length + ")" + (miss.length ? " 漏:" + miss.join("、") : ""), !miss.length);
}
{ const ids = ["verification_code", "verificationCode", "verify-code", "authCode", "auth_code", "smsCode", "SMSCode", "sms-code", "loginCode", "email_code", "vcode", "otpCode", "otp_code", "otp1", "otp-0", "otp_input_3", "loginOtp", "OTPCode", "twoFactorCode", "two_factor_token", "2faCode", "cardCode", "exp_month", "expDate", "codigo_verificacion", "codigoSeguranca", "mat_khau", "maXacNhan", "ma_xac_thuc", "api_key", "apiKey", "APIKey", "apikey", "x-api-key", "okx_api_key", "api_token", "apiToken", "okx_passphrase", "apiPassphrase", "client_secret", "clientSecret", "access_token", "accessToken", "accessKey", "auth_token"];
  const miss = ids.filter((w) => !["fieldName", "id"].every((k) => is(G.classify("fill", input({ [k]: w })), "sensitive_field")));
  t("敏感欄位的欄位名(" + ids.length + ")" + (miss.length ? " 漏:" + miss.join("、") : ""), !miss.length); }
{ const code = (o) => G.sensitiveField(input(o)), bare = [{ fieldName: "code" }, { id: "code" }, { label: "Code" }, { placeholder: "Enter code" }, { fieldName: "code_1" }, { fieldName: "codeInput" }, { label: "Código" }, { label: "コード" }, { label: "Mã" }];
  t("只叫 code:要數字鍵盤、電話鍵盤、或最多 4–8 個字的才算", bare.every((o) => code({ ...o, inputMode: "numeric" }) && code({ ...o, type: "tel" }) && [4, 5, 6, 8].every((n) => code({ ...o, maxLength: n })) && !code(o) && !code({ ...o, maxLength: 3 }) && !code({ ...o, maxLength: 9 }) && !code({ ...o, maxLength: 100, inputMode: "text" })));
  const other = ["Promo code", "Promotion code", "Promotional code", "Coupon code", "Discount code", "Voucher", "Gift code", "Referral code", "Invite code", "Invitation code", "Postal code", "Post code", "Zip code", "ZIP", "Country code", "Area code", "State", "Dial code", "Source code", "Stock code", "Ticker code", "Currency code", "Product code", "QR code", "Tracking code", "優惠碼", "优惠码", "折扣碼", "郵遞區號", "邮编", "推薦碼", "邀請碼", "邀请码", "國碼", "国家代码", "區碼", "股票代號", "股票代码", "證券代碼", "商品編號", "銘柄コード", "証券コード", "郵便番号", "クーポンコード", "招待コード", "国コード", "Código postal", "Código promocional", "Código de descuento", "Código de país", "Cupón", "Código fuente", "CEP", "Cupom", "Código de desconto", "Código do convite", "Mã bưu chính", "Mã giảm giá", "Mã chứng khoán", "Mã cổ phiếu", "Mã quốc gia", "Mã giới thiệu"];
  const wrong = other.filter((w) => code({ label: w }) || code({ fieldName: "code", label: w, inputMode: "numeric", maxLength: 6 }) || code({ id: "code", placeholder: w, maxLength: 5 }));
  t("別種 code 照填,欄位名剛好叫 code、只收數字也一樣(" + other.length + ")" + (wrong.length ? " 誤擋:" + wrong.join("、") : ""), !wrong.length);
  const slug = ["promo_code", "promoCode", "couponCode", "postal_code", "postalCode", "zipcode", "zip-code", "countryCode", "country_code", "phoneCode", "sourceCode", "source_code", "stockCode", "currencyCode", "encode", "barcode", "vscode", "decode_rate"].filter((w) => code({ fieldName: w, inputMode: "numeric", maxLength: 6 }) || code({ id: w }));
  t("…欄位名也是" + (slug.length ? " 誤擋:" + slug.join("、") : ""), !slug.length);
  const plain = ["Price", "Price 1 (price)", "#1 (price, bar)", "#2 (price, bar)", "Bar", "Quantity", "Qty", "Units", "Order size, % of equity", "Take profit, ticks", "Stop loss", "Search", "Symbol, ISIN, or CUSIP", "Symbol search", "Length", "StdDev", "Decimal digits 2", "Digits", "Precision", "Lookback 2 steps", "MM/YYYY", "Start month (MM/YYYY)", "Two step", "2 step smoothing", "Level 0.618", "2024-05-01", "09:30", "UTC-5", "1234.5678", "0000", "Comment", "Notes", "Script name", "Layout name", "Alert name", "Message", "Author", "OAuth app name", "Textarea", "Encoding", "Bit rate", "Key", "Keys", "Keyword", "Keywords", "API keywords", "Access keyword", "Hotkey", "Keyboard shortcut", "Token", "Tokens", "Search tokens", "Search name or paste token address", "Token contract address", "Token symbol", "Token amount", "API", "API version", "API URL", "Access level", "Accessibility", "Author token",
    "價格", "价格", "數量", "数量", "搜尋商品", "搜索商品代码", "商品", "座標", "價格 1", "K 棒", "長度", "備註", "備用欄", "動態碼率", "默认码率", "確認價格", "取到小數第 2 位", "關鍵字", "关键词", "代幣", "搜尋代幣", "搜索代币", "代幣合約地址", "Token 合約地址", "Token 數量", "貼上 token 地址", "API 名稱", "API 網址", "訪問次數", "存取時間", "第 2 個目標價", "第 3 碼", "価格", "数量", "銘柄を検索", "座標", "期間", "キーワード", "トークン", "トークンを検索", "トークンアドレス", "アクセス数", "API名", "Precio", "Cantidad", "Suavizado de 2 pasos", "Buscar símbolo", "Palabra clave", "Frase clave", "Clave", "Buscar token", "Dirección del token", "Nivel de acceso", "Preço", "Quantidade", "Buscar ativo", "Palavra-chave", "Endereço do token", "Chave", "Từ khóa", "Địa chỉ token", "Tìm token", "Lượt truy cập", "Giá", "Số lượng", "Tìm mã", "Tọa độ", "So the price holds"];
  const hit = plain.filter((w) => code({ label: w }) || code({ ariaLabel: w, inputMode: "numeric", maxLength: 6 }) || code({ placeholder: w, inputMode: "decimal" }) || code({ title: w }) || code({ name: w }));
  t("圖表與一般網頁的欄位照填:價格、數量、商品搜尋、座標(" + plain.length + ")" + (hit.length ? " 誤擋:" + hit.join("、") : ""), !hit.length);
  t("沒有游標在哪一格(頁面本身):開頭提到驗證碼的文章不算", !G.sensitiveField({ tag: "body", name: "What is a verification code? Six-digit code explained" }) && G.sensitiveField({ tag: "div", editable: true, ariaLabel: "Verification code" }));
  const main = (name, o) => ({ tag: "main", role: "", type: "", name, text: name, ...o });
  t("…停在可聚焦的容器上也是(main tabindex=-1)", !G.sensitiveField(main("How a verification code keeps your account safe")) && !G.sensitiveField(main("API docs. Send your API key in the header", { role: "main" })));
  t("…可以打字的照認:contenteditable、自己做的輸入框;原本就擋的字不因此放行", ["textbox", "searchbox", "spinbutton", "combobox"].every((role) => G.sensitiveField({ tag: "div", role, ariaLabel: "Verification code" })) && G.sensitiveField(main("Verification code", { editable: true })) && G.sensitiveField(main("Enter your password"))); }
// 一格一碼與欄位的形狀:在頁裡量(describe 給讀頁與填欄位、fieldCandidates 給截圖遮蓋),兩邊量到的要一樣
{ const I = require("../shell/browser/inpage");
  const el = (o, kids = []) => { const e = { tagName: "INPUT", nodeType: 1, value: "", defaultValue: "", ...o, kids, getAttribute: (k) => (o.a && o.a[k] !== undefined ? o.a[k] : null), closest: () => null,
    querySelectorAll(q) { const out = []; const walk = (n) => n.kids.forEach((c) => { if (c.tagName === "INPUT") out.push(c); walk(c); }); walk(this); return q.startsWith("input") ? out : []; } }; kids.forEach((c) => { c.parentNode = c.parentElement = e; }); return e; };
  const div = (...kids) => el({ tagName: "DIV" }, kids), box = (a, o) => el({ a: { maxlength: "1", ...a }, value: "7", ...o });
  const both = (root, byId) => { const doc = { querySelectorAll: (q) => root.querySelectorAll(q), getElementById: (x) => (byId || {})[x] || null }, w = { __blaveEdited: false }, loc = { href: "https://a.test/" };
    const seen = new Function("window", "location", "document", I.fieldCandidates.toString() + "; return fieldCandidates();")(w, loc, doc), one = new Function("window", "location", "document", I.describe.toString() + "; return describe.call(arguments[3]);");
    return root.querySelectorAll("input").map((e, i) => [G.sensitiveField(one(w, loc, doc, e)), G.sensitiveField(seen.find((x) => x.i === i))]); };
  const all = (r, v) => r.length > 0 && r.every(([a, b]) => a === v && b === v), n = (k, f) => Array.from({ length: k }, (_, i) => f(i));
  { const e = el({ tagName: "DIV", isContentEditable: true, textContent: "1", a: { contenteditable: "true", "aria-label": "Verification code" } }), r = el({ tagName: "DIV" }, [e]);
    const doc = { querySelectorAll: () => [e], getElementById: () => null }, f = (fn, tail, ...a) => new Function("window", "location", "document", fn.toString() + "; return " + tail)({}, { href: "https://a.test/" }, doc, ...a);
    t("contenteditable 的格子:讀頁與截圖兩邊都認得", !!r && G.sensitiveField(f(I.describe, "describe.call(arguments[3]);", e)) && G.sensitiveField(f(I.fieldCandidates, "fieldCandidates();")[0])); }
  t("一格一碼:四格、六格、每格各包一層、中間有分隔,每一格都認得", all(both(div(...n(4, () => box()))), true) && all(both(div(...n(6, () => box()))), true) && all(both(div(...n(6, () => div(div(box()))))), true) && all(both(div(div(...n(3, () => box())), div(...n(3, () => box())))), true));
  t("…第一格放寬讓人整組貼上,也認得", all(both(div(el({ a: { maxlength: "6", inputmode: "numeric" }, value: "1" }), ...n(5, () => box()))), true));
  t("…三格以下、一般長度的格子不算;同一頁的別的欄位照填", all(both(div(...n(3, () => box()))), false) && all(both(div(...n(6, () => box({ maxlength: "10" })))), false) && (() => { const r = both(div(el({ a: { name: "email" }, value: "a" }), div(...n(6, () => box())))); return !r[0][0] && !r[0][1] && r.slice(1).every(([a, b]) => a && b); })());
  t("只叫 code 的欄位、title、aria-labelledby:讀頁與截圖兩邊都認得", all(both(div(el({ a: { name: "code", inputmode: "numeric" }, value: "1" }))), true) && all(both(div(el({ a: { name: "code", maxlength: "6" }, value: "1" }))), true) && all(both(div(el({ a: { title: "Verification code" }, value: "1" }))), true)
    && all(both(div(el({ a: { "aria-labelledby": "x y" }, value: "1" })), { y: { textContent: "驗證 認證碼" } }), true) && all(both(div(el({ a: { name: "price", inputmode: "numeric", maxlength: "6" }, value: "1" }))), false));
  const src = (f) => { const s = f.toString(), i = s.indexOf("const hint = "); return s.slice(i, s.indexOf("\n  };", i)); };
  t("量形狀的那段兩份一樣", src(I.describe).length > 200 && src(I.describe) === src(I.fieldCandidates)); }

// ── 一般表單:可預填、送出由用戶按 ──
const normal = input({ fieldName: "email", label: "Email" });
t("一般欄位可以預填(fill / type / select)", G.classify("fill", normal).ok && G.classify("type", normal).ok && G.classify("select", input({ tag: "select", isSelect: true, label: "Remind me" })).ok);
t("POST form 的 submit 鈕 → needs_user submit", is(G.classify("click", btn({ isSubmit: true, inForm: true, formMethod: "post", name: "Create alert" })), "needs_user", "submit"));
t("POST form 欄位裡按 Enter → needs_user submit", is(G.classify("press", normal, "Enter"), "needs_user", "submit"));
t("有密碼欄的 GET form 送出也不算搜尋 → needs_user", is(G.classify("click", btn({ isSubmit: true, inForm: true, formMethod: "get", formHasPassword: true, name: "Go" })), "needs_user", "submit"));
t("有檔案欄的 GET form 送出 → needs_user", is(G.classify("click", btn({ isSubmit: true, inForm: true, formMethod: "get", formHasFile: true, name: "Go" })), "needs_user", "submit"));
t("Enter 以外的鍵在表單裡照常", G.classify("press", normal, "Tab").ok && G.classify("press", normal, "ArrowDown").ok);

// ── 搜尋框:輸入並送出可以 ──
t("GET form 的送出 = 搜尋,可以", G.classify("click", btn({ isSubmit: true, inForm: true, formMethod: "get", name: "Go" })).ok);
t("role=search 地標裡的送出可以(即使是 POST form;POST 由網路層後盾接)", G.classify("click", btn({ isSubmit: true, inForm: true, formMethod: "post", withinSearchLandmark: true, name: "Go" })).ok);
t("type=search 欄位按 Enter 可以", G.classify("press", input({ type: "search", formMethod: "post" }), "Enter").ok);
t("searchbox 按 Enter 可以", G.classify("press", input({ role: "searchbox", formMethod: "post" }), "Enter").ok);
t("form 有 role=search → Enter 可以", G.classify("press", input({ formIsSearch: true }), "Enter").ok);
t("不在 form 裡的 Enter 可以(由 POST 後盾接)", G.classify("press", input({ inForm: false }), "Enter").ok);

// ── 關鍵字:列舉每一個(英文 + 繁簡)──
const enMiss = G.ACTION_WORDS_EN.filter((w) => !is(G.classify("click", btn({ name: w.replace(/\b\w/g, (c) => c.toUpperCase()) })), "needs_user", "action"));
t("英文動作關鍵字每一個都停(" + G.ACTION_WORDS_EN.length + ")" + (enMiss.length ? " 漏:" + enMiss.join(",") : ""), enMiss.length === 0);
const cjkMiss = G.ACTION_WORDS_CJK.filter((w) => !is(G.classify("click", btn({ name: "立即" + w })), "needs_user", "action"));
t("中文動作關鍵字每一個都停(" + G.ACTION_WORDS_CJK.length + ")" + (cjkMiss.length ? " 漏:" + cjkMiss.join(",") : ""), cjkMiss.length === 0);
const must = ["買進", "买进", "賣出", "卖出", "下單", "下单", "付款", "結帳", "结账", "購買", "购买", "訂閱", "订阅", "確認", "确认", "轉帳", "转账", "提領", "提领", "出金", "送出", "刪除", "删除"];
t("spec §3.2 列的繁簡字全在表上", must.every((w) => G.ACTION_WORDS_CJK.includes(w)));
{ const pos = ["Open Long", "Open Short", "Close Long", "Close Short", "Close All Positions", "Market Close", "Flash Close", "Reverse", "Long", "Short", "Close All", "Cancel All", "Cancel All Orders", "Adjust Leverage", "Open Long 10x", "→ Close All",
    "開多", "开多", "開空", "开空", "平多", "平空", "市價平倉", "市价平仓", "全部平倉", "一鍵平倉", "開倉", "开仓", "反手", "撤單", "撤单", "全部撤單", "取消委託", "做多", "做空", "開多 10x", "平倉 (50%)", "市價全平", "快捷平倉", "部分平仓", "平倉全部", "反向開倉", "Close All (3)", "Close 50%", "Long BTCUSDT", "Short ETH/USDT", "Long 10x", "Close by Market"],
    plain = ["Close", "Close menu", "Close all tabs", "Cancel", "Cancel search", "Long read", "Longer version", "Short summary", "Shorts", "How long?", "Closed caption", "Reverse list", "Leverage explained", "Close-up photo", "Margin notes",
    "Long read 5 min", "Short interest", "Long term", "Close 3 tabs", "關閉", "打開多個分頁", "展開多項", "公開空間", "開空調", "水平多元", "公平多數", "開倉庫", "和平倉庫", "反手拍教學", "開倉庫存表", "公開倉位", "平倉是什麼意思", "什麼是做多", "空頭市場", "多空比", "取消", "倉庫"];
  const miss = pos.filter((n) => !is(G.classify("click", btn({ name: n })), "needs_user", "action")), extra = plain.filter((n) => !G.classify("click", btn({ name: n })).ok);
  t("部位與委託的鈕由用戶按(" + pos.length + ")" + (miss.length ? " 漏:" + miss.join(",") : ""), !miss.length);
  t("一般網頁上長得像的字照按(" + plain.length + ")" + (extra.length ? " 誤擋:" + extra.join(",") : ""), !extra.length); }
t("關鍵字不分 form:不在 form 裡的「Place order」也停", is(G.classify("click", btn({ name: "Place order", inForm: false })), "needs_user", "action"));
t("input[type=submit] 的 value 命中關鍵字也停", is(G.classify("click", { tag: "input", type: "submit", value: "Pay now", name: "", isSubmit: true, inForm: true, formMethod: "get" }), "needs_user", "action"));
t("英文按字界比對:「Border」「Payload viewer」「Resend code」不誤判,「Send」會停", G.classify("click", btn({ name: "Border" })).ok && G.classify("click", btn({ name: "Payload viewer" })).ok && G.classify("click", btn({ name: "Resend code" })).ok && is(G.classify("click", btn({ name: "Send" })), "needs_user", "action"));

// ── 檔案上傳 ──
t("點 input[type=file] → needs_user file", is(G.classify("click", { tag: "input", type: "file", isFileInput: true }), "needs_user", "file"));
t("點包著 file input 的 label → needs_user file", is(G.classify("click", { tag: "label", labelForFile: true, name: "Choose file" }), "needs_user", "file"));
t("fill 一個 file input → needs_user file", is(G.classify("fill", { tag: "input", type: "file", isFileInput: true }), "needs_user", "file"));

// ── 必過:連結、展開、分頁、篩選、cookie 拒絕 ──
t("連結:標題含 buy 也可以點(導覽是 GET,網址另過政策)", G.classify("click", { tag: "a", role: "link", href: "https://news.example/why-investors-buy-bitcoin", name: "Why investors buy bitcoin" }).ok);
t("javascript: 連結不算導覽,照關鍵字判", is(G.classify("click", { tag: "a", role: "link", href: "javascript:void(0)", name: "Delete" }), "needs_user", "action"));
t("展開 / 分頁 / 勾選 / 下一頁 / 拒絕 cookie 可以", ["Show more", "Expand", "Tab: News", "Filter: 24h", "Next page", "Reject all", "Only necessary", "全部拒絕"].every((n) => G.classify("click", btn({ name: n })).ok));
t("沒有描述(節點讀不到)→ 保守:needs_user", is(G.classify("click", null), "needs_user", "action"));

// ── 稽核 S1:動作字樣的兩條繞法 ──
const orderBtn = btn({ name: "Place order", text: "Place order", inForm: false });
t("S1 fill / type / select 只收可編輯欄位:按鈕、連結、勾選框一律 invalid_args(fill 不能拿來移焦點)", ["fill", "type", "select"].every((a) => is(G.classify(a, orderBtn), "invalid_args"))
  && is(G.classify("fill", { tag: "a", href: "https://x.example/" }), "invalid_args") && is(G.classify("fill", input({ type: "checkbox" })), "invalid_args") && is(G.classify("fill", input({ type: "submit" })), "invalid_args"));
t("S1 可編輯的照常:textarea、contenteditable、text / email / search input", G.classify("fill", { tag: "textarea" }).ok && G.classify("fill", { tag: "div", editable: true }).ok && G.classify("fill", input({ type: "email" })).ok && G.classify("type", input({ type: "search" })).ok);
t("S1 Enter 落在按鈕上 = 點它,照點擊分級(不在 form 裡的 Place order、GET form 裡的 Delete account 都停)", is(G.classify("press", orderBtn, "Enter"), "needs_user", "action")
  && is(G.classify("press", btn({ name: "Delete account", type: "button", inForm: true, formMethod: "get" }), "Enter"), "needs_user", "action"));
t("S1 Enter 在 role=button、帶 onclick 的 div、input[type=submit] 上也照點擊判", is(G.classify("press", { tag: "div", role: "button", name: "Confirm" }, "Enter"), "needs_user", "action")
  && is(G.classify("press", { tag: "span", hasOnclick: true, text: "Withdraw" }, "Enter"), "needs_user", "action") && is(G.classify("press", { tag: "input", type: "submit", value: "Pay", inForm: true, formMethod: "get" }, "Enter"), "needs_user", "action"));
t("S1 Enter 焦點在 iframe 裡(看不到按的是什麼)→ needs_user", is(G.classify("press", { tag: "iframe" }, "Enter"), "needs_user"));
t("S1 Enter 落在一般按鈕(Show more)照樣可以", G.classify("press", btn({ name: "Show more" }), "Enter").ok);
const page = "https://site.example/orders";
t("S1 href=\"#\" / 同頁 fragment / role=button 的 <a> 不算連結,照字樣判", is(G.classify("click", { tag: "a", href: page + "#", pageUrl: page, name: "Delete" }), "needs_user", "action")
  && is(G.classify("click", { tag: "a", href: page + "#confirm", pageUrl: page + "#top", text: "Confirm" }), "needs_user", "action")
  && is(G.classify("click", { tag: "a", role: "button", href: "https://site.example/other", pageUrl: page, text: "Pay now" }), "needs_user", "action"));
t("S1 真的導到別頁的連結照樣豁免(文章標題含 buy)", G.classify("click", { tag: "a", href: "https://news.example/why-buy", pageUrl: page, name: "Why investors buy bitcoin" }).ok);
// ── 稽核 S4:OAuth 授權字樣 ──
const oauthMiss = ["Allow", "Authorize", "Authorise app", "Approve", "Grant access", "Continue", "Continue as Wei", "允許", "授權", "授权", "允许"].filter((n) => !is(G.classify("click", btn({ name: n })), "needs_user", "action"));
t("S4 授權字樣都停:Allow / Authorize / Approve / Grant / Continue(整個字)/ Continue as / 允許 / 授權" + (oauthMiss.length ? " 漏:" + oauthMiss.join(",") : ""), oauthMiss.length === 0);
t("S4 「Continue reading」這類新聞站展開鈕不擋", G.classify("click", btn({ name: "Continue reading" })).ok);
// ── 稽核 S12:比對所有名稱、NFKC、剝格式字元 ──
t("S12 aria-label 寫 Next、字寫 Confirm payment → 停", is(G.classify("click", btn({ name: "Next", ariaLabel: "Next", text: "Confirm payment" })), "needs_user", "action"));
t("S12 全形「Ｂｕｙ」、夾零寬的「B\u200Buy」、title 裡的 Delete 都停", is(G.classify("click", btn({ name: "Ｂｕｙ" })), "needs_user", "action") && is(G.classify("click", btn({ name: "B\u200Buy" })), "needs_user", "action") && is(G.classify("click", btn({ name: "⋯", title: "Delete" })), "needs_user", "action"));

// ── 稽核 R6 ──
t("R6 「Continue →」「› Continue」「Continue…」照整字停", ["Continue →", "› Continue", "Continue…", "Continue >"].every((n) => is(G.classify("click", btn({ name: n })), "needs_user", "action")) && G.classify("click", btn({ name: "Continue reading →" })).ok);
t("R6 <input type=image alt=Buy> 的 alt 也比", is(G.classify("click", { tag: "input", type: "image", alt: "Buy", inForm: true, formMethod: "get", isSubmit: true }), "needs_user", "action"));

// ── 只寫價錢的鈕 ──
const price = ["$4.99", "NT$120", "US$ 5", "€4,99", "£3", "¥1,200", "120 元", "$4.99 $2.99", "＄4.99"];
t("只寫價錢的鈕請用戶按(" + price.length + " 種)", price.every((n) => is(G.classify("click", btn({ name: n })), "needs_user", "action") && is(G.classify("click", btn({ text: n })), "needs_user", "action")));
t("…在上面按 Enter 一樣", is(G.classify("press", btn({ name: "$4.99" }), "Enter"), "needs_user", "action"));
t("…多一個符號、兩個價錢並排、折扣,照樣請用戶按", ["+$5", "-$5", "$4.99 >", "$4.99 $2.99", "$4.99 -20%", "$4.99-", "$9.99-$4.99", "NT$1,200 – NT$990", "$5 - $5", "$1.000 - $2", "> $4.99", "< $20", "≥ $50", "$10+", "NT$500 +"].every((n) => is(G.classify("click", btn({ name: n })), "needs_user", "action")));
t("…區間(後面比前面大)照平常按", ["$0 - $50", "NT$100 – NT$500", "$5~$10", "$900—1,200", "$4.99-$9.99", "€4,99 - €10"].every((n) => G.classify("click", btn({ name: n })).ok));
t("…大於小於、以上:分頁、選單項目上照平常按;沒寫角色、假連結的請用戶按", ["< $20", "≥ $50", "$10+", "NT$500 +"].every((n) => ["tab", "option", "menuitem", "menuitemradio", "treeitem"].every((role) => G.classify("click", { tag: "div", role, name: n }).ok) && [{ tag: "div", role: "" }, { tag: "a", role: "", href: "#", pageUrl: "https://a.b/" }, { tag: "div", role: "button" }].every((o) => is(G.classify("click", Object.assign({ name: n }, o)), "needs_user", "action"))));
t("…分頁、選單項目上單獨一個價錢、反過來的區間,一樣請用戶按", ["$4.99", "$9.99-$4.99", "+$5"].every((n) => ["tab", "option", "menuitem"].every((role) => is(G.classify("click", { tag: "div", role, name: n }), "needs_user", "action"))));
t("…勾選框、單選鈕上的價錢照平常按;寫著買的照樣請用戶按", [{ tag: "input", type: "checkbox", role: "" }, { tag: "input", type: "radio", role: "" }, { tag: "div", role: "radio" }].every((o) => G.classify("click", btn(Object.assign({ label: "$4.99" }, o))).ok && is(G.classify("click", btn(Object.assign({ label: "Buy $4.99" }, o))), "needs_user", "action")));
t("…有別的字、沒有貨幣符號的照平常", ["Price: $4.99", "$1.2B market cap", "25%", "4h", "120", "$", "Page 2"].every((n) => G.classify("click", btn({ name: n })).ok));

// ── 留言框、聊天框、表單裡的 Enter(d.enter = 會被按到的那顆送出鈕,cdp.js focused 帶回來)──
{ const enter = (d) => G.classify("press", d, "Enter"), held = (d) => is(enter(d), "needs_user", "submit"), free = (o) => input(Object.assign({ inForm: false, formMethod: "" }, o));
  const box = (o) => free(Object.assign({ tag: "div", role: "textbox", type: "", editable: true }, o));
  const said = ["Write a comment", "Your reply", "Message Bob", "What's happening?", "Say something in chat", "Your thoughts", "新增留言", "回覆", "傳送訊息", "發文", "在想什麼?"];
  t("不在表單裡的留言框、聊天框:Enter 請用戶按", said.every((w) => ["label", "placeholder", "ariaLabel", "ax"].every((k) => held(free({ [k]: w })) && held(free({ [k]: w, tag: "textarea", type: "" })))));
  t("…欄位名講的是留言、訊息也是", ["comment", "message", "reply"].every((fieldName) => held(free({ fieldName }))));
  t("…可編輯區一律是,旁邊的字像搜尋也一樣(頻道名是別人取的)", ["", "Message #general", "Message #ticker-talk", "Notes", "Search the thread"].every((ariaLabel) => held(box({ ariaLabel }))));
  t("…沒有名字的多行欄位也是", held(free({ tag: "textarea", type: "" })));
  const seek = [free({ type: "search", ariaLabel: "Search messages" }), free({ role: "searchbox", placeholder: "Search posts" }), box({ role: "searchbox" }), box({ withinSearchLandmark: true, ariaLabel: "Ask" }), free({ tag: "textarea", type: "", ariaLabel: "Search" }), free({ tag: "textarea", type: "", fieldName: "q" }), free({ placeholder: "輸入股號" }), free({ ariaLabel: "Post code" }), free({ ariaLabel: "Min price" })];
  t("搜尋框、一般單行欄位的 Enter 照送(" + seek.length + ")", seek.every((d) => enter(d).ok));
  t("別的鍵照平常", ["Tab", "Escape", "ArrowDown"].every((k) => G.classify("press", box({ ariaLabel: "Message Bob" }), k).ok));

  const get = (o) => input(Object.assign({ formMethod: "get" }, o)), send = (o) => btn(Object.assign({ inForm: true, isSubmit: true, formMethod: "get" }, o));
  t("表單裡有留言框:不算搜尋,Enter 與送出都請用戶按", [{ formText: true }, { formText: true, formIsSearch: true }, { formHints: "Your comment | | c" }, { formHints: " | 新增留言 | " }].every((o) => held(get(o)) && is(G.classify("click", send(Object.assign({ name: "Done" }, o))), "needs_user", "submit")));
  t("…整區標明是搜尋的照搜", enter(get({ withinSearchLandmark: true, formText: true })).ok && G.classify("click", send({ name: "Go", withinSearchLandmark: true, formText: true })).ok);
  t("…欄位講的是商品、價格的照搜", ["Search coins", "Min price", "Post code"].every((w) => enter(get({ ariaLabel: w, formHints: w })).ok));
  t("按 Enter 會按到的那顆點不得,Enter 也不行", ["Post", "Buy now", "Send", "Publish post", "發佈", "送出訂單", "Submit"].every((name) => held(get({ ariaLabel: "Amount", enter: send({ name }) }))));
  t("…那顆是圖片(名字只有快照看得到)、是普通鈕、在表單外面也一樣", held(get({ enter: send({ tag: "input", type: "image", ax: "Buy now" }) })) && held(get({ enter: btn({ name: "Post", type: "button", inForm: true }) })) && held(get({ enter: send({ name: "Publish post" }) })));
  t("…問不到是哪一顆:請用戶按", held(get({ ariaLabel: "Amount", enter: { tag: "iframe", path: [[]] } })));
  t("…帶著是哪一顆與 write 記號(index.js 再照那一頁的規矩判)", ((r) => r.write === true && r.by && r.by.name === "Post")(enter(get({ enter: send({ name: "Post" }) }))) && !enter(get({ enter: send({ name: "Buy now" }) })).write);
  t("旁邊那顆是清除、套用、搜尋:Enter 照送", ["Clear", "Apply", "Search", "搜尋", "Go"].every((name) => enter(get({ ariaLabel: "Search coins", enter: send({ name }) })).ok));
  const plain = ["Submit", "Go", "送出", "提交"];
  t("欄位的結構就是搜尋、鈕只寫 Submit:照搜", plain.every((name) => [{ type: "search" }, { role: "searchbox" }, { withinSearchLandmark: true }, { fieldName: "q" }].every((o) => enter(get(Object.assign({ enter: send({ name }) }, o))).ok)));
  t("…鈕寫 Buy now、Post 的不算", ["Buy now", "Post", "Send"].every((name) => [{ type: "search" }, { withinSearchLandmark: true }, { fieldName: "q" }].every((o) => held(get(Object.assign({ enter: send({ name }) }, o))))));
  t("POST 表單照舊:沒有留言框也請用戶按", held(input({ ariaLabel: "Amount" })) && held(input({ ariaLabel: "Amount", enter: send({ name: "Go" }) })));

  // 游標停在不是輸入欄的東西上:Enter 等於點它
  const at = (o) => Object.assign({ tag: "div", role: "", type: "", inForm: false }, o);
  t("游標停在讚、追蹤上(什麼角色都一樣):Enter 照點擊判", ["switch", "", "button", "checkbox", "menuitem"].every((role) => is(enter(at({ role, ariaLabel: "Like" })), "needs_user", "action") && is(enter(at({ role, text: "Follow @bob" })), "needs_user", "action") && is(enter(at({ role, name: "Buy" })), "needs_user", "action")));
  t("…一般的東西、頁面本身照送", enter(at({ role: "switch", ariaLabel: "Dark mode" })).ok && enter({ tag: "body", inForm: false }).ok);
  t("內嵌框架不點", is(G.classify("click", { tag: "iframe", name: "Player" }), "needs_user", "action"));
}

console.log(red ? `\n${red} FAILED` : "\nALL PASS");
process.exit(red ? 1 : 0);
