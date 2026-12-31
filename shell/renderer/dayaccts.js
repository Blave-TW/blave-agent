/* 當日損益算哪幾個帳戶:只算真錢帳戶,只有模擬帳戶時才算模擬的(Wei 12-30)。
   選單列(主行程 traytext.js)與總覽的全部帳戶頁(trade.js)用這同一份。ids = 帳戶代號(「binance」「okx__a2」「paper」) */
function isPaperAcct(id) { return String(id).replace(/__a[0-9]{1,3}$/, "") === "paper"; }
function dayAccts(ids) { const real = ids.filter((id) => !isPaperAcct(id)); return real.length ? real : ids; }
Object.assign(this, { isPaperAcct, dayAccts });   // 主行程 require 拿得到(CommonJS 最外層的 this 就是 exports);畫面這邊 this 是 window,本來就在上面
