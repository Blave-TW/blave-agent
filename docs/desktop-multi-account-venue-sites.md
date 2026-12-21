# 電腦版多帳戶：`trVenueId`／`trVenueIds()[0]` 逐處分類表

來源：spec `desktop-multi-account-2026-12-17.md` §2「`trVenueId()` 逐處分類」、程式稽核 `desktop-ma-f-r2` N6。

## 為什麼要分

- `trVenueIds(r)` 只收 `venues` 裡四格（credentials、pair、order、account）都在的帳戶。
- runtime `portfolio_reporter.venues()` 對加開帳戶查的是 `lib/order_<id>.py`，這支檔不存在，所以加開帳戶是 `order:false`。
- 結果：整機回報上的 `trVenueId()` 只會是原本那個帳戶。29026 這組是永豐，加密帳戶 `binance__a3`、`bingx__a4` 都不會出現。
- 帳戶視圖（`trAcctLens`，經 `trLensRun` 換掉 `TR.st.report`）裡的 `venues` 只有那一家，所以視圖裡的 `trVenueId()` 就是那個帳戶的交易所。

## 三類

- **A 看原本帳戶**：這一處講的本來就是原本那個帳戶，或者是單帳戶才走得到的路。維持 `trVenueId()`。
- **B 看範圍帳戶**：要看「現在看的那個帳戶」，有兩種情況。
  - 帳戶視圖裡：經 `trLensRun` 進來，`trVenueId()` 已經是那個帳戶，不用改。表上記「視圖」。
  - 策略組合頁：不換視圖，改看 `trPoAcct`。用 `trPoVenue`／`trPoUnit`／`trPoEquity`。
- **C 整機要逐帳戶算**：整機層（全部帳戶）要看每個帳戶，再取任一、全部或加總。寫法照 `trWholeLenses`。

判斷的鑑別條件只有一個：那一處執行時，`TR.st.report` 是不是已經是帳戶視圖（`r.__acct`）。

## 分類表

行號是 `feat/025-ma-f` 這一版的位置，函式名才是定位依據。「改」欄：`改` 是這次改的，`已改` 是 5ff66654 改的，`—` 是不動。

### trade.js

| 位置 | 用途 | 類別 | 改 | 怎麼判 |
|---|---|---|---|---|
| `trHeadSimple` :572 | 暫停時「交易所上的停損單照常有效」提示 | C（任一） | 改 | 整機看每個連著的帳戶，有一家不是模擬、不是台灣期貨券商就出。視圖裡照那一家 |
| `trRouteDirty` :651 | 路由要不要存 | 整機 C／視圖 B | 已改 | 整機多帳戶回 false（路由由 allocations 推） |
| `trTradableFunded` :664 | 能下的金額 | C（加總） | 已改 | `trWholeLenses` 逐帳戶加總 |
| `trTwdVenueLock` :1536 | 台幣標的下不了加密所 | 看呼叫端 | 改 | 改成收 `vid` 參數，預設 `trVenueId()`；呼叫端照下面各列 |
| `trTwStockSelf` :1538 | 能不能下台股 | 看呼叫端 | 改 | 同上 |
| `trSavedKinds` :1631 | 存金額框「這家下不下得了」的退路 | B（策略組合） | 改 | 退路改 `trPoVenue()` |
| `envMoney` :2416 | 真錢／模擬記號（切換器、框的錢記號、`trIsPaper`） | C（任一） | 改 | 多帳戶：有一個連著的帳戶不是模擬就是真錢 |
| `envCell` :2443 | 切換器格、視窗標題的交易所名 | A | — | 多帳戶時只寫原本那個帳戶，見「留著的」 |
| `trCtpCells` :3026 | 部位表 CTPro 欄 | A／視圖 | — | CTPro 只在台灣券商；部位分頁選了帳戶時跑在視圖上 |
| `trCtpBack` :3046 | 改回 Blave 直接送單框的券商名 | A | — | 同上 |
| `trVenueId` :3082 | 定義 | — | — | 語意不改 |
| `trIsPaper` | 模擬判斷 | C（全部） | 改 | 改走 `envMoney`：整機每個帳戶都是模擬才算 |
| `trCcy`／`trUnit` :3100 | 幣別 | A／視圖；策略組合頁 B | 改 | 自動下單頁（部位、資產、歷史、總覽）照原本帳戶或視圖；策略組合那一串改呼叫 `trPoUnit` |
| `trEquity` :3105 | 淨值 | 同上 | 改 | 策略組合的金額表改 `trPoEquity` |
| `trZRows` :3638 | Z 時候選清單的鎖 | 整機 C／視圖 B | 改 | 整機多帳戶不照原本帳戶鎖（任一帳戶下得了就不鎖） |
| `trZVars` :3672 | `noVenue` 句的交易所名 | 跟 `trZRows` | — | 整機多帳戶不會再判成 `noVenue`；視圖照那一家 |
| `trRunZText` :3676 | 下單程式在跑、沒有金額那句 | 跟 `trZRows` | — | 同上 |
| `trStateParts` :3707 | 開通中「{交易所} · 開通中」 | A／視圖 | — | 開通流程只有原本帳戶（台灣券商從〔新增帳戶〕進來是下一版） |
| `trTbHas` :3757 | 頂列出不出狀態詞 | C（任一） | 改 | 加上 `trHasAccount`：原本帳戶沒連、加開的連著也算 |
| `trPaintHeadText` :4089 | 頂列錢記號的交易所名 | A／視圖 | — | 多帳戶時錢記號由帳戶觸發器取代 |
| `trPaintHead` :4173 | CTPro 狀態句 | A | — | CTPro 只在台灣券商 |
| `trPaintHead` :4221 | 開通中〔繼續〕鈕帶哪一家 | A | — | 開通只有原本帳戶 |
| `trPaintNoAmt` :4361 | 「還沒有{venue}能下的策略金額」 | C（點名） | 改 | 整機逐帳戶看，點名有金額卻下不了的那個帳戶的交易所 |
| `trPaintQuote` :4503 | 台指期行情來源那一句 | A | — | 台灣券商目前只會是原本帳戶 |
| `trCloudBox` :4534 | 雲端框腳「雲端 · 真錢 · {venue}」 | 整機 C／視圖 B | 改 | 整機列每個會起來的帳戶的交易所；帳戶框在視圖裡照那一家 |
| `trAskStart` :4778 | 啟動框「{venue}上的部位」、券商端停損那句 | 整機 C／視圖 B | 改 | 整機框列每個會起來的帳戶；`tw` 只在每一家都是台灣期貨券商時成立 |
| `trAskSaveStart` :4915、4935 | 先存再啟動框 | A | — | 只在 `trReroute`／`trBookReset` 時走，兩支都排除多帳戶 |
| `poPaintCfg` :5390 | 策略組合重畫簽章 | B（策略組合） | 改 | `trPoVenue`／`trPoUnit`／`trPoEquity` |
| `trZoneSum` :5563 | 分區合計、淨值倍數 | 看呼叫端 | 改 | 加 `at` 參數；金額表帶 `{ vid: trPoVenue(), unit: trPoUnit() }`；啟動框、部位表底照視圖 |
| `trAmountTable` :5744、5835 等 | 金額表的淨值、分區、幣別 | B（策略組合） | 改 | 同上 |
| `trPaperTw` :6093 | 模擬交易台股鎖 | B（策略組合） | 改 | `trPoVenue()` |
| `poSigTable` :6890 等 | 策略組合訊號表 | B（策略組合） | 改 | 同上 |
| `trAcctRows` :7575 | 設定清單原本那一列的鈕 | A | — | 講的就是原本那個帳戶 |
| `trPaintSet` :7696 | 單帳戶設定卡 | A | — | 多帳戶走清單版型 |
| `trCatchHow` :7859 | 啟動框「怎麼下」 | A／視圖 | — | 帳戶框照那一家；整機框照原本帳戶，見「留著的」 |
| `trUnbind` :8011 | 解除框預設帳戶 | A | — | 多帳戶一律帶 `acctId` |
| `trUbTick` :8112 | 單帳戶解除標記接回 | A | — | 多帳戶的解除標記在 `trade_accounts[].unbind_after_close` |
| `trLoadCurve` :8309 | 總覽曲線的手機檢視閘 | A | — | 總覽照舊整台 |
| `cxRetest` :10520 | Binance 金鑰重查 | A | — | 只查原本那把（`binance_link` 認 `extra.account === "binance"`） |
| `psRow` :10565、10567 | 選擇策略框的鎖句交易所名 | B（策略組合） | 改 | `trPoVenue()` |
| `psAmountRows` :10663 | 選擇策略框的鎖 | B（策略組合） | 改 | 同上 |

### portfolio.js、app.js

| 位置 | 用途 | 類別 | 改 | 怎麼判 |
|---|---|---|---|---|
| `spOffNote` :204–208 | 策略頁「加不進策略組合」的原因 | B（策略組合） | 改 | 多帳戶時策略頁帶去策略組合的那個帳戶 |
| `spView` :224 | 策略頁候選列 | B（策略組合） | 改 | 同上 |
| `spGo` :298 | 〔繼續開通〕帶哪一家 | A | — | 開通只有原本帳戶 |
| `poAdd` :541 | 加進策略組合的鎖 | B（策略組合） | 改 | 同上 |
| `mgTableCcys` :1174 | 優化表幣別 | B（策略組合） | 改 | 同上 |
| `mgFundDefault` :1182 | 優化預設資金幣別 | B（策略組合） | 改 | 同上 |
| `mgSuggestTable` :1415 | 優化建議表分區 | B（策略組合） | 改 | 同上 |
| `app.js` `upCloudWhere` :1541 | 更新雲端主機框的交易所名 | A | — | 雲端更新講的是整台主機 |

`planv3.js` `p3Capital` 用的是 `trVenueIds(...).indexOf("capital")`，不是取第一個，不在這張表。

## 留著的（不在這次範圍）

- `envCell` 的視窗標題、切換器格：多帳戶時只寫原本那個帳戶的交易所名。要不要改成帳戶數或帳戶名，交設計師定。
- `trCatchHow` 的整機框：台灣期貨券商一律市價，其他照設定。整機框混了永豐和加密帳戶時，只照原本帳戶寫一種下法。交設計師定字。
- `trVenueIds(r)` 整張表在整機層的用法也只看得到原本帳戶。例如 `trFailedIds`、`trPosUnread`、`trFirstReadPending`、`trSetupOnly`。這些不是取第一個，不在這張表，但整機層的讀帳失敗、還沒讀到都只看原本帳戶。要另開一輪逐處看。

## 測試

`tests/check_shell_multi_account.js` 的「N6 ①②③」三段用 29026 的帳戶形狀跑：

- 永豐是原本帳戶，`binance__a3`、`bingx__a4` 是加開帳戶。
- 加開帳戶在 `venues` 裡是 `order:false`。
- 只有 `binance__a3` 有金額。

三段分別驗全部帳戶、選 `binance__a3` 的帳戶視圖、策略組合看 `binance__a3`。`tests/check_shell_start_box.js` 另驗整機框的「{venue}上的部位」。
