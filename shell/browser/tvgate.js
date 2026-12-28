// TradingView 圖表頁上 agent 按得到哪些元件(純函式;tests/check_shell_browser_tvgate.js)。
// 圖上有買賣鈕,所以這裡是**白名單**:認得的才按,認不得的一律不按。TradingView 改版時只改這一份的表。
// 認的是元件自己的代號,不是上面的字(字有很多語言,代號只有一種;12-24 對著真頁面量的):
//   n: = data-name、q: = data-qa-id、i: = id、r: = role(inpage.js describe 的 path:[自己, 上一層, …],各自是代號陣列)
"use strict";
const gate = require("./gate");

const HOST = /(^|\.)tradingview\.com$/i;
/* "chart" = 圖表工作頁(/chart/、/chart/<版面>/);"site" = 其他頁(腳本、文章;/chart/<商品>/<文章>/ 也是文章);null = 不是這個網站 */
function page(url) {
  let u; try { u = new URL(String(url || "")); } catch (_) { return null; }
  if (!HOST.test(u.hostname)) return null;
  return /^\/chart(\/[A-Za-z0-9]{1,32})?\/?$/.test(u.pathname) ? "chart" : "site";
}

/* 按得到的。self = 元件自己的代號(尾端 * = 開頭相符),within = 它或它外面的某一層(給陣列 = 每一樣都要有)。mine: true = 只在 agent 自己開的分頁 */
const CLICK = [
  { within: "n:hide-all" },                                             // 左側工具列的眼睛(全部畫線)與它旁邊的箭頭
  { self: "n:hide-drawing-tools" }, { self: "n:hide-indicators" },      // 箭頭打開的選單:只收畫線、指標這兩項(部位與委託那一項不收)
  { self: "q:legend-show-hide-action" },                                // 圖例上指標的眼睛
  { self: "n:hide", within: "n:tree" },                                 // 物件樹裡一條線、一個指標的眼睛
  { self: "n:object_tree" }, { self: "i:union-object-tree-widget-switcher" }, { self: "i:object-tree" },
  { self: "i:header-toolbar-symbol-search" }, { within: ["q:legend-source-title", "q:legend-series-item"] },   // 頂列左邊的商品、圖例上的商品名(「Change symbol」;指標的名稱不算)
  { self: "n:symbol-search-dialog-content-item" },
  { within: "i:header-toolbar-intervals" }, { within: "q:interval-picker" }, { self: "q:interval-chip" },
  { self: "n:control-bar*" }, { self: "q:control-bar*" }, { self: "n:date-range-tab-*" },   // 放大、左右移、回到最新、看多長
  { self: "n:pine-dialog-button", mine: true }, { self: "q:products-button", mine: true },
  { self: "q:split-view-button", mine: true }, { self: "q:add-script-to-chart", mine: true }, { self: "q:pine-script-title-button", mine: true },
  { within: "q:popup-menu-container", mine: true, words: true },        // 選單裡的項目(開 Pine 編輯器、新腳本):字也要過
];
const TYPE = [{ self: "q:symbol-search-input" }, { within: "i:pine-editor-dialog", mine: true }];
const ENTER = [{ self: "q:symbol-search-input" }];
/* 用戶自己按的:刪掉、存檔、復原、發佈。這幾樣 agent 請他做,其餘認不得的只說按不到 */
const THEIRS = [
  { self: "q:legend-delete-action" }, { self: "n:remove" }, { self: "n:removeAllDrawingTools" }, { within: "n:removeAllDrawingTools" },
  { self: "q:save-load-button" }, { within: "i:header-toolbar-save-load" }, { within: "i:header-toolbar-undo-redo" }, { self: "q:pine-script-save-button" },
  { self: "q:publish-script" }, { within: "i:header-toolbar-publish-desktop" },
];
/* 代號裡有這些段的一律不按,連白名單裡的也不例外 */
const MONEY = /(^|[-_:])(trade|trading|broker|order|orders|buy|sell|position|positions|paper|payment|checkout|upgrade|gopro)([-_]|$)/i;
/* 字:選單項目與圖表以外的頁用。七語,補 gate.js 沒有的(複數、日韓越西葡、簡體,連接、平倉、反手、發佈、留言、升級) */
const WORDS = new RegExp([
  "\\b(trades?|orders?|long|short|brokers?|connect|modify|cancel|close|reverse|flatten|publish|comments?|reply|post|share|upgrade|plans?|pricing|alerts?|paper trading|save|rename|undo|follow|boost|like)\\b",
  "交易|下單|下单|委託|委托|平倉|平仓|反手|券商|經紀|经纪|連接|连接|連結|發佈|发布|發布|留言|評論|评论|回覆|回复|分享|升級|升级|警報|警报|模擬|模拟|儲存|保存|復原|撤销|買|买|賣|卖|追蹤|关注",
  "買い|売り|注文|決済|取引|ブローカー|接続|公開|投稿|コメント|返信|保存|アラート|アップグレード|削除|購入|共有",
  "매수|매도|주문|거래|청산|브로커|연결|게시|댓글|답글|저장|얼러트|업그레이드|삭제|구매|공유",
  "(?<![\\p{L}])(mua|bán|lệnh|giao dịch|đóng|môi giới|kết nối|đăng|xuất bản|bình luận|trả lời|lưu|cảnh báo|nâng cấp|xóa|xoá|chia sẻ|thanh toán)(?![\\p{L}])",
  "(?<![\\p{L}])(comprar|compra|vender|venta|venda|orden|órdenes|ordem|ordens|operar|negociar|cerrar|fechar|corretora|conectar|publicar|comentar|comentario|comentário|responder|guardar|salvar|alerta|mejorar|eliminar|excluir|remover|borrar|compartir|compartilhar|pagar)(?![\\p{L}])",
].join("|"), "iu");

/* 關掉彈窗:圖表以外的頁可以按。圖表頁不看這張(那裡的「關閉」可能是平倉) */
const DISMISS = /^(close|cancel|dismiss|關閉|关闭|取消|閉じる|キャンセル|닫기|취소|đóng|hủy|cerrar|cancelar|fechar)$/i;

const names = (d) => [d.name, d.text, d.label, d.ariaLabel, d.value, d.title, d.alt].filter(Boolean).map((s) => String(s).normalize("NFKC").replace(/\p{Cf}/gu, ""));
const said = (d) => String((d && (d.ariaLabel || d.title || d.name || d.text || d.label)) || "").replace(/\s+/g, " ").trim().slice(0, 80);
const wordy = (d) => names(d).some((s) => WORDS.test(s) || gate.actionWord(s));
const has = (ids, want) => (want.endsWith("*") ? ids.some((x) => x.startsWith(want.slice(0, -1))) : ids.includes(want));
function hit(rules, path, mine) {
  const own = path[0] || [];
  return rules.find((r) => (!r.mine || mine) && (!r.self || has(own, r.self)) && (!r.within || [].concat(r.within).every((w) => path.some((ids) => has(ids, w))))) || null;
}

/** 圖表頁的分級(gate.js classify 的更嚴版;where = "chart")。mine = agent 自己開的分頁。
    回 { ok: true } | { ok: false, error: "needs_user", kind } | { ok: false, error: "not_allowed", what } | { ok: false, error: "sensitive_field" } */
function classify(action, d, key, mine) {
  const no = { ok: false, error: "not_allowed", what: action === "press" ? String(key || "") : said(d) };
  if (action === "press") {
    if (key === "Escape") return { ok: true };
    return key === "Enter" && d && d.path && hit(ENTER, d.path, mine) ? { ok: true } : no;
  }
  if (!d || !Array.isArray(d.path)) return no;
  if (gate.sensitiveField(d)) return { ok: false, error: "sensitive_field" };
  if (d.path.some((ids) => ids.some((x) => !/^r:/.test(x) && MONEY.test(x)))) return no;
  if (action !== "click") return hit(TYPE, d.path, mine) && gate.editableField(d) ? { ok: true } : no;
  if (hit(THEIRS, d.path, mine)) return { ok: false, error: "needs_user", kind: "action" };
  if (d.isFileInput || d.labelForFile || d.isSubmit && d.inForm) return no;
  const r = hit(CLICK, d.path, mine);
  if (!r || r.words && (!said(d) || wordy(d))) return no;
  return { ok: true };
}
/** 這個網站的其他頁:gate.js 過了之後再過這一關。連結(真的導到別頁的)不看字 */
function site(action, d) {
  if (action !== "click" || !d || gate.realLink(d)) return { ok: true };
  if (DISMISS.test(said(d))) return { ok: true };
  if (!said(d) || wordy(d) || (d.path || []).some((ids) => ids.some((x) => !/^r:/.test(x) && MONEY.test(x)))) return { ok: false, error: "not_allowed", what: said(d) };
  return { ok: true };
}

/* 有沒有接著券商(在頁面自己的世界裡問;只問狀態,不碰帳戶)。回 "free" 才算沒接;"wait" = 還沒載好;其他一律當有接 */
const BROKER = "(async () => { try {"
  + " const a = window.TradingViewApi; if (!a || typeof a.trading !== 'function') return 'wait';"
  + " const t = a.trading(); if (!t) return 'wait';"
  + " if (typeof t.activeBroker !== 'function' || typeof t.connectStatus !== 'function' || typeof t.initialBrokerPicked !== 'function') return 'on';"
  + " const done = await Promise.race([Promise.resolve(t.initialBrokerPicked()).then(() => true), new Promise((r) => setTimeout(() => r(false), 1500))]);"
  + " if (!done) return 'wait';"
  + " return t.activeBroker() === null && t.connectStatus() === 3 && !t._switchingBroker ? 'free' : 'on';"
  + " } catch (e) { return 'on'; } })()";

module.exports = { page, classify, site, said, BROKER, CLICK, TYPE, ENTER, THEIRS };
