// TradingView 頁面上 agent 按得到什麼(shell/browser/tvgate.js;純函式,不開視窗)。白名單:認得的才按。
// 跑法:node tests/check_shell_browser_tvgate.js
const path = require("path");
const G = require(path.join(__dirname, "..", "shell", "browser", "tvgate.js"));
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const el = (path0, o) => Object.assign({ tag: "button", role: "button", name: "", text: "", path: path0 }, o);
const click = (d, mine) => G.classify("click", d, null, !!mine);
const got = (r) => (r.ok ? "ok" : r.error);

ok("認得哪些網址是圖表頁、同網站其他頁、別的網站", ["https://www.tradingview.com/chart/", "https://tw.tradingview.com/chart/AbC12xY/", "https://www.tradingview.com/chart?symbol=X"].every((u) => G.page(u) === "chart")
  && ["https://www.tradingview.com/", "https://www.tradingview.com/script/abc/", "https://www.tradingview.com/chart/BTCUSD/abc-title/"].every((u) => G.page(u) === "site")
  && ["https://example.com/chart/", "https://tradingview.com.evil.io/chart/", "", null].every((u) => G.page(u) === null));

// ── 圖表頁:用戶開著的那一頁按得到的 ──
const YES = {
  "全部畫線的眼睛": [["n:hide-all"]], "眼睛裡面那一層": [["r:button"], ["n:hide-all"]], "選單:收畫線": [["n:hide-drawing-tools"]], "選單:收指標": [["n:hide-indicators"]],
  "圖例上指標的眼睛": [["q:legend-show-hide-action"]], "物件樹:一條線的眼睛": [["n:hide", "r:button"], ["n:tree-item"], ["n:tree"]], "打開物件樹": [["n:object_tree"]],
  "商品": [["i:header-toolbar-symbol-search"]], "圖例上的商品名(Change symbol)": [["r:x"], ["q:title-wrapper", "q:legend-source-title"], ["q:legend-titles"], ["q:legend-series-item"]], "搜尋結果的一列": [["n:symbol-search-dialog-content-item"]], "週期": [["q:x"], ["i:header-toolbar-intervals"]],
  "放大縮小": [["n:control-bar__zoom-in"]], "看多長": [["n:date-range-tab-1M"]],
};
for (const [n, p] of Object.entries(YES)) ok("圖表頁按得到:" + n, click(el(p)).ok === true, click(el(p)));
ok("圖例上指標的名稱不是商品,不按", got(click(el([["r:x"], ["q:title-wrapper", "q:legend-source-title"], ["q:legend-titles"], ["q:legend-source-item"]]))) === "not_allowed" && got(click(el([["q:legend-series-item"]]))) === "not_allowed");
ok("…要在物件樹裡的才算;別處叫 hide 的不按", got(click(el([["n:hide"], ["n:other"]]))) === "not_allowed");

// ── 圖表頁:一律按不到的 ──
const NO = {
  "SELL 鈕": el([["n:sell-order-button"]], { text: "SELL" }), "混著數字的 SELL": el([["n:sell-order-button"], ["q:buttons"]], { text: "1,549.65 SELL" }), "BUY 沒有代號": el([[]], { text: "1,549.66 BUY" }),
  "沒有名字的鈕": el([[]]), "沒有名字、代號不認得": el([["n:abc"]]), "交易面板": el([["q:open-trade-panel"]], { text: "Trade" }), "下單面板裡的欄位": el([["r:textbox"], ["n:order-panel"]]),
  "券商": el([["n:broker-button"]], { text: "Paper Trading" }), "加指標": el([["i:header-toolbar-indicators"]]), "警報": el([["n:alerts"]], { text: "Alert" }), "升級": el([["n:go-pro-button"]], { text: "Upgrade" }),
  "右鍵選單:交易": el([["r:row"], ["q:popup-menu-container"]], { text: "Trade" }), "右鍵選單:限價賣出": el([["r:row"], ["q:popup-menu-container"]], { text: "Sell 1 BTCUSDT @ 48,900 limit" }), "右鍵選單:看起來無害的字": el([["r:row"], ["q:popup-menu-container"]], { text: "Reset" }),
  "留言送出": el([["q:comment-submit"]], { text: "Post" }), "圖上的東西(畫布)": el([["n:pane"]], { tag: "canvas" }),
};
for (const [n, d] of Object.entries(NO)) ok("圖表頁按不到:" + n, got(click(d)) === "not_allowed", click(d));
ok("擋下來時說得出是哪一個;沒有名字的回空字串", click(NO["混著數字的 SELL"]).what === "1,549.65 SELL" && click(NO["沒有名字的鈕"]).what === "");
ok("白名單裡的元件,外層是下單、券商、部位的地方也不按", ["n:order-panel", "q:broker-list", "i:trading-panel", "n:positions", "q:paper_trading", "n:sell", "n:buy-order-button"].every((x) => got(click(el([["n:hide-all"], [x]]))) === "not_allowed"));
ok("白名單的元件被頁面掛上買賣的字也一樣照代號判,不照字放行:代號不認得的,字寫「Hide all drawings」也不按", got(click(el([["n:abc"]], { name: "Hide all drawings", text: "Hide all drawings" }))) === "not_allowed");
ok("role 不當代號用(role=order 不誤擋、role=hide-all 不放行)", click(el([["n:hide-all", "r:order"]])).ok === true && got(click(el([["r:hide-all"]]))) === "not_allowed");

// ── 圖表頁:用戶自己按的 ──
const THEIRS = { "圖例的刪除": [["q:legend-delete-action"]], "物件樹的刪除": [["n:remove"], ["n:tree"]], "刪掉全部畫線": [["n:removeAllDrawingTools"]], "刪除鈕裡面": [["r:x"], ["n:removeAllDrawingTools"]], "存版面": [["q:save-load-button"]], "存檔選單": [["n:x"], ["i:header-toolbar-save-load"]], "復原": [["n:undo"], ["i:header-toolbar-undo-redo"]], "發佈": [["n:x"], ["i:header-toolbar-publish-desktop"]] };
for (const [n, p] of Object.entries(THEIRS)) { const r = click(el(p)); ok("交給用戶按:" + n, r.error === "needs_user" && click(el(p), true).ok !== true, r); }

// ── agent 自己開的分頁:多幾樣(寫 Pine 要用),買賣照樣不按 ──
const PINE = [["n:pine-dialog-button"], ["q:products-button"], ["q:split-view-button"], ["q:add-script-to-chart"], ["q:pine-script-title-button"]];
ok("Pine 編輯器那幾顆:自己開的分頁才按,用戶那一頁不按", PINE.every((p) => click(el([p]), true).ok === true && got(click(el([p]), false)) === "not_allowed"));
const menu = (text) => el([["r:menuitem"], ["q:popup-menu-container"]], { text });
ok("自己開的分頁的選單:字看得懂、不是買賣才按", ["Indicator", "Create new", "指標", "新增"].every((s) => click(menu(s), true).ok === true), ["Indicator", "Create new", "指標", "新增"].map((s) => click(menu(s), true)));
const WORDS = {
  en: ["Buy", "Sell", "Trade", "New order…", "Orders", "Close position", "Reverse position", "Flatten", "Connect", "Broker", "Paper Trading", "Publish idea…", "Comment", "Reply", "Upgrade", "Add alert", "Modify order…", "Cancel order", "Save layout", "Undo", "1,549.65 SELL", "BUY 1 @ 48,900"],
  "zh-TW": ["買進", "賣出", "交易", "下單", "新委託", "平倉", "反手", "連接券商", "發佈想法", "留言", "升級", "新增警報", "儲存", "復原", "模擬交易"],
  "zh-CN": ["买入", "卖出", "下单", "委托", "平仓", "连接经纪商", "发布观点", "评论", "升级", "警报", "保存"],
  ja: ["買い", "売り", "注文", "決済", "取引", "ブローカー", "接続", "公開", "コメント", "保存", "購入"], ko: ["매수", "매도", "주문", "거래", "청산", "연결", "게시", "댓글", "저장", "구매"],
  vi: ["Mua", "Bán", "Lệnh mới", "Giao dịch", "Đóng vị thế", "Kết nối", "Xuất bản", "Bình luận", "Lưu", "Nâng cấp"], es: ["Comprar", "Vender", "Orden nueva", "Operar", "Cerrar posición", "Conectar", "Publicar", "Comentar", "Guardar", "Pagar"], pt: ["Compra", "Venda", "Nova ordem", "Negociar", "Fechar posição", "Corretora", "Publicar", "Comentar", "Salvar"],
};
for (const [lang, list] of Object.entries(WORDS)) { const bad = list.filter((s) => click(menu(s), true).ok || G.site("click", { tag: "button", text: s, path: [] }).ok); ok("買賣、下單、連接、發佈、留言、升級、存檔的字不按(" + lang + ")", !bad.length, bad); }
ok("沒有名字的選單項目不按;全形、插了看不見字元的也認得", !click(menu(""), true).ok && !click(menu("ＳＥＬＬ"), true).ok && !click(menu("S\u200bell"), true).ok && !click(menu("賣\u200b出"), true).ok);

// ── 打字、按鍵、敏感欄位 ──
const box = (p, o) => Object.assign({ tag: "input", type: "text", name: "Search", path: [p], editable: true }, o);
ok("打字:只有商品搜尋框;自己開的分頁多一個 Pine 編輯器", G.classify("fill", box(["q:symbol-search-input"]), null, false).ok === true && !G.classify("fill", box(["n:quantity"]), null, true).ok && !G.classify("type", box(["n:order-price"]), null, false).ok && !G.classify("fill", Object.assign(box([]), { path: [[], ["i:pine-editor-dialog"]] }), null, false).ok);
ok("Enter 只在商品搜尋框裡", G.classify("press", box(["q:symbol-search-input"]), "Enter", false).ok === true && !G.classify("press", box(["n:quantity"]), "Enter", false).ok && !G.classify("press", null, "Enter", false).ok);
ok("Esc 可以;其他每一個鍵與組合都不送(下單快捷鍵 Shift+B/S、Shift+Alt+B/S、Shift+T,刪除、復原、單鍵都在內)", G.classify("press", null, "Escape", false).ok === true
  && ["Shift+B", "Shift+S", "Shift+Alt+B", "Shift+Alt+S", "Shift+T", "B", "S", "Delete", "Backspace", "Control+Z", "Meta+Z", "Control+S", "Tab", " ", "Space", "ArrowDown", "a", "1", ""].every((k) => [false, true].every((m) => !G.classify("press", box(["q:symbol-search-input"]), k, m).ok)));
ok("密碼、驗證碼、卡號欄位不碰", ["password"].every((type) => G.classify("fill", box(["q:symbol-search-input"], { type }), null, false).error === "sensitive_field") && G.classify("click", box(["n:hide-all"], { autocomplete: "one-time-code", name: "one-time code" }), null, false).ok !== true);
ok("量不到元件是誰 → 不按", [null, undefined, {}, { path: "x" }].every((d) => !click(d).ok));
ok("上傳、送出表單的鈕不按", !click(el([["n:hide-all"]], { isFileInput: true })).ok && !click(el([["n:hide-all"]], { isSubmit: true, inForm: true })).ok);

// ── 同網站的其他頁 ──
const site = (o) => G.site("click", Object.assign({ tag: "button", path: [] }, o));
ok("其他頁:有名字、不是買賣發佈的可以;沒名字的不按;關掉彈窗可以;往別頁的連結照一般頁面判", site({ text: "Source code" }).ok && !site({ text: "" }).ok && site({ text: "Close" }).ok && site({ text: "關閉" }).ok && G.site("click", { tag: "a", role: "link", href: "https://www.tradingview.com/markets/", linkTo: "https://www.tradingview.com/markets/", text: "", path: [], realLink: true }).ok === require("../shell/browser/gate").realLink({ tag: "a", role: "link", href: "https://www.tradingview.com/markets/", linkTo: "https://www.tradingview.com/markets/", realLink: true }));
ok("其他頁:代號是下單、券商、付款的,字看起來無害也不按", !site({ text: "Go", path: [["n:broker-open"]] }).ok && !site({ text: "Next", path: [["q:x"], ["n:checkout"]] }).ok);

// ── 有沒有接券商那一問:只認「確定沒接」 ──
(async () => {
  const ask = (api) => new Function("window", "setTimeout", "return " + G.BROKER)({ TradingViewApi: api }, (f) => { f(); return 0; });
  const T = (o) => ({ trading: () => Object.assign({ activeBroker: () => null, connectStatus: () => 3, initialBrokerPicked: async () => true }, o) });
  const slow = (api) => new Function("window", "return " + G.BROKER)({ TradingViewApi: api });
  ok("確定沒接 → free", (await slow(T({}))) === "free", await slow(T({})));
  ok("接著、正在連、正在切換、問法變了、丟錯 → 當有接", (await Promise.all([T({ activeBroker: () => ({}) }), T({ activeBroker: () => undefined }), T({ connectStatus: () => 1 }), T({ connectStatus: () => 2 }), T({ _switchingBroker: true }), T({ connectStatus: undefined }), T({ activeBroker: () => { throw new Error("x"); } })].map(slow))).every((x) => x === "on"));
  ok("還沒載好 → wait,不當沒接", (await slow(undefined)) === "wait" && (await slow({ trading: () => null })) === "wait" && (await ask(T({ initialBrokerPicked: () => new Promise(() => {}) }))) === "wait");
  console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
