/* i18n 執行期。字串表在 strings.js(由 shell/tools/po2js.py 從 .po 產生),
   這個檔是手寫的:產生器只會覆蓋 strings.js,不會碰到這裡。 */
// 目前語言。app.js 在開場解析好之後設定;在那之前的任何呼叫都會拿到英文。
let LANG = "en";

function setLang(code) {
  LANG = STRINGS[code] ? code : "en";
  document.documentElement.lang = LANG === "zh" ? "zh-Hant" : "en";
  return LANG;
}

/* 查一個字串。`vars` 用 {name} 取代——不做複數、不做日期格式,這個 app 沒有那些。
 * 查不到的 key 直接回 key 本身:漏翻的字會在畫面上長得很醒目,而不是變成空白。 */
function t(key, vars) {
  let s = (STRINGS[LANG] && STRINGS[LANG][key]) || STRINGS.en[key] || key;
  // 「再按一次「…」」那些句子的鈕名只有一處(tr.closeAgainBtn),改名換那一個字串
  if (s.includes("{again}")) s = s.split("{again}").join(t("tr.closeAgainBtn"));
  if (vars) for (const k in vars) s = s.split("{" + k + "}").join(vars[k]);
  return s;
}

/* 系統語系 → 我們有的語系。zh-TW / zh-Hant / zh-CN 一律走 zh,其餘英文。
 * 同意頁的 <lang> 收 en/zh/cn/…,剛好是同一組代號,所以這個值可以直接送過去。 */
function pickLang(locale) {
  return /^zh\b|^zh-/i.test(locale || "") ? "zh" : "en";
}

/* 外語面幣別(canon pricing §2.2「外語面幣別」;格式同 web billing.js 的 MONEY_FMT／FX_FMT)。
 * lib.fxRate 是 1 的語系(zh)照寫 TWD:這幾支回原本的整數字與空字串,畫面逐字不變。 */
function fxRate() { const r = Number(t("lib.fxRate")); return r > 0 ? r : 1; }
function fxOn() { return fxRate() !== 1; }
// 錢包類(餘額、門檻、AI 超額、還差多少):外語面 TWD ÷ 匯率、固定 1 位小數;ceil = 還差多少(照這個數補一定夠)
function fxWallet(twd, ceil) {
  if (typeof twd !== "number" || !isFinite(twd)) return "";
  if (!fxOn()) return Math.round(twd).toLocaleString("en-US");
  const raw = twd / fxRate(), v = (ceil ? Math.ceil(raw * 10 - 1e-9) / 10 : Math.round(raw * 10) / 10) || 0;   // || 0:不印「-0.0」
  return v.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}
// 沒有手訂價的刷卡金額(驗證金、補差額、儲值、策略售價)換成外幣;zh 回 null
function fxByRate(twd) { return fxOn() && typeof twd === "number" && isFinite(twd) && twd > 0 ? twd / fxRate() : null; }
// 刷卡那一筆後面的換算括號「 (about 30 USD)」;zh 或沒有外幣數字回 ""
// 換算到 1 位小數後是 0 的(例 1 TWD)也不出:不印「about 0 USD」
function fxParen(usd) { return fxShown(usd) ? t("p3.fxParen", { x: fxUsd(usd) }) : ""; }
// 合計列底下那一行「about 30 USD」;zh 或沒有外幣數字回 ""
function fxLine(usd) { return fxShown(usd) ? t("p3.s.fx", { x: fxUsd(usd) }) : ""; }
function fxShown(usd) { return fxOn() && typeof usd === "number" && isFinite(usd) && Math.round(usd * 10) > 0; }
function fxUsd(usd) { return (Math.round(usd * 10) / 10).toLocaleString("en-US", { maximumFractionDigits: 1 }) + "\u00a0" + t("lib.currency"); }   // 不斷行空白:括號裡不從中間斷開(同 web money.js)
