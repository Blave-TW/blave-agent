# Runtime changelog

Queued-for-release state lives HERE, not in anyone's memory: any commit that
changes `runtime/` adds a line under **Unreleased** in the same commit. At
publish time, bump `VERSION`, move the Unreleased lines under the new version
heading, and ship — the file sits next to `VERSION` so the publisher cannot
miss it. (Channel rules: `.claude/docs/blave-agent-update-channels.md`.)

## Unreleased

## 1.1.213 — 2027-01-02

- **每個帳戶各自啟動**:接了好幾個帳戶時,可以只啟動其中一個,其他帳戶留著停。
- **加密貨幣和台指期可以同時接(電腦版)**:已經有別的帳戶時新增永豐或富邦期貨,新帳戶先不下單,按〔啟動下單〕才開始。
- **帳戶清單讀不到、分不清是哪個帳戶時,先不送單**。
- **資料收集,當天會自己再抓**:網站晚公布或沒抓到,當天再試幾次;休市那天不算失敗。
- **台指期月結算後,等新的 K 再進場**:策略用結算日那根 K 算過,才進場新的月份。
- **群益已經結算的月份,會直接說不用平倉**。
- **接台灣期貨商要填口數**:還沒改成口數的策略,存檔時會指出是哪幾支。
- **開著圖表說想法(電腦版)**:沒講標的,就用圖上的標的和週期。
- **靈感捕捉重新排過(電腦版)**:逛策略庫、逛圖表網站上的策略、畫線回測,或請 agent 幫你找。
- **代號 TX、TM 開頭的美股(電腦版)**:不再顯示成台指期。

## 1.1.212 — 2027-01-01

- **可以連接 KuCoin 自動下單**:USDT 永續合約,全倉與逐倉都可以。
- **電腦版可以連接富邦期貨自動下單**,支援台指期、小台、微台。
- **交易所結算中,平倉會等結算完再送**:送不出去時會說原因。
- **台股選股先給第一版**:第一版回測出來就先回覆,再問你要不要繼續改。
- **叫 AI 平倉,確認不了就先不平**:確認不了有沒有另一筆平倉在跑時,這次先不平,並請你急的話到交易所平。你已經說要全部平掉的,照樣平。
- **接了好幾個帳戶,叫 AI 平倉照帳戶對**:不同帳戶接同一家交易所也分得開。
- **對話沒跑起來會說原因(電腦版)**:用自己的 Codex 或 Claude 時,用量到上限、連不上會直接說;其他情況可以展開看錯誤訊息。
- **一輪超過 35 分鐘停下來會說清楚(電腦版)**:沒做完的,說一聲就接著做。
- **靈感捕捉(電腦版)**:請 AI 去你勾的來源找策略點子,找到的留在一頁,挑一個就能回測。

## 1.1.211 — 2026-12-30

- **叫 AI 平某個標的,有你自己的部位時先問**:帳戶裡的數量比 Blave 記的多時,AI 先問「只平 Blave 那份」還是「全部平掉」;一樣多就直接平。只平 Blave 那份時,不撤你自己掛的單。平完會說平了多少;沒平成會說原因和下一步。
- **叫 AI 平倉時,同一個標的一次只平一次**:第二次會等前一次做完,再照最新的部位平;等不到就先不送,並說明原因。
- **下單設定讀不到時,平倉與停損照常**:滿 2 分鐘還讀不到,就照最後一次讀到的設定平 Blave 自己的部位,不開新倉,並發通知。讀得到就馬上恢復。Blave 剛開、還沒讀到過設定時,什麼單都不送,也會通知。
- **全部平倉前後各多看一次帳戶**:剛進場或剛加碼就平倉、你又自己動過部位時,Blave 用帳戶的最新數量核對哪些是自己的;沒平完的留著,再按一次會接著處理並講清楚。
- **第一次接真實帳戶,有策略會照自己的排程下單時,先暫停(雲端)**:網格、選股、套利這類自己排時間的策略,接上帳戶後要按「啟動下單」才開始。沒有這類策略的照舊。
- **新增永豐帳戶先不下單**:用「新增帳戶」接上永豐,那個帳戶先暫停,按「啟動下單」才開始;其他帳戶照常。
- **券商開通做到一半關掉 Blave,重開後接著做(電腦版)**:群益、統一、永豐第一次連接時中斷,回到原本那一步並給一顆按鈕。Blave 不會自己再登入。
- **台灣期貨商:你自己的口數固定列在部位表**:不再一下有、一下沒有。帳戶暫時讀不到時寫「—」。
- **換了交易所帳戶,權益曲線分開算**:同一家換成另一個帳戶,前後兩個帳戶的權益不再接成一條,報酬也不會混在一起。
- **群益重新連接時,暫停更短**:等的時候,其他帳戶照常下單。
- **CoinW 停損通知更準**:你自己還有部位時,已經撤掉的停損不再說成還在。暫停中讀不到停損單時,會說按「啟動下單」之後才補掛。
- **問「這樣做會不會賺」,直接回測**:agent 做成策略並回測,不再先寫成報告。要報告就說要報告。
- **簡單的加密貨幣策略,agent 要讀的說明變少**:只看價格、單一方向的策略照一頁說明做。
- **內建瀏覽器:agent 在社群網站只讀**:認得的社群網站,agent 不發文、不按讚、不打字。在其他網站遇到發文、留言、追蹤、加入這類按鈕,停下來留給你按。
- **資料收集:啟用只要看一個框**:連到哪些網站、金鑰送到哪裡、Blave 關著時會怎樣,都在同一個框裡看完再按。
- **台股日 K 不再重複**:傍晚公布前後,同一天只會有一根。

## 1.1.210 — 2026-12-30

- **可以連接 CoinW 自動下單**:USDT 永續合約,全倉與逐倉都可以;倉位模式要用合倉,分倉不收。出場一律用市價。
- **Telegram 不再發每次進出場**:有設金額的策略,訊號、成交、追價與分批的開始和完成都不再發,改看自動下單頁或手機 App。沒設金額、只收訊號的策略照發。平倉沒成功、下單結果不明、暫停下單這類要處理的照樣通知,同一件事只發一則;「這一輪沒跑完」只在第一次、滿 6 小時、滿 24 小時發,之後一天一則。
- **進場還在跑、訊號已經沒了就停下來**:TWAP、追價、自訂執行跑到一半,訊號歸零、策略移除或金額改成 0 時不再買完才平;已成交的下一輪平掉。
- **策略出場會把小部位平乾淨**:Blave 自己不到 10 USDT 的合約部位,出場時照樣平掉。剩下的小到交易所不收時,從紀錄劃掉並講一次。
- **下單沒成功,原因講得更清楚**:分得出是交易所拒單、下單方式沒做完,還是交易所設定不對、Blave 自己先沒送。平倉因為金鑰權限、標的停止交易這類不會自己好的原因送不出去,第一次就通知。同一刻好幾筆失敗,通知不再互相蓋掉。
- **現貨全部平倉更準**:沒賣成的不再當成零頭。你自己賣過一部分之後,Blave 只賣自己那一份,少賣多少會告訴你。
- **全部平倉更穩**:設定檔讀不到時,照 Blave 自己的紀錄平掉它開的部位;分不出是誰的就不動,並說明原因。
- **台灣期貨商(永豐、統一、群益)的平倉**:券商沒有回覆時等 2 分鐘再送,不會太早重送。停著時你自己平掉的口數會從紀錄扣掉;再按啟動之後,先重新讀過帳戶才平倉。
- **換交易密碼、換金鑰之後自己接回(電腦版)**:統一、群益改密碼,永豐換金鑰,確認登入與接回下單程式由機器做完,不用留著連接視窗。原本暫停的,換完還是暫停。
- **群益登入停了會說原因**:分得出是密碼不對還是被鎖住;被鎖住的,先到群益解鎖,再按「重新登入」。
- **群益要換帳號,先解除連接再連**:已經連接時只收同一個身分證字號,改交易密碼只填新密碼。解除後再連、Blave 的紀錄裡還有舊部位時,先暫停下單,舊部位算你自己的,Blave 不會動;啟動後策略可能重複開倉,先看過部位再按。
- **連接交易所先問過再存(雲端)**:貼錯的金鑰不會換掉原本那把,也不會暫停下單,並說明要去交易所改什麼。
- **解除連接照實際狀況問**:Blave 從沒下過單的帳戶,只問要不要解除;金鑰已經不能下單的,列出部位與原因。
- **Hyperliquid**:API 錢包快到期或已到期,電腦版也會提醒。續期不再要求特定的帳戶模式。帳戶權益讀不到時,部位照樣看得到。只連著模擬帳戶時可以直接換成 Hyperliquid。
- **做新策略前,agent 先問幾題**:沒講怎麼進出場時,在對話裡出一張選項表,可以自己打字回答;講清楚了就直接做。
- **「優化」「加停損」不用再講是哪一支**:指的就是這條對話最後做或改的那支。
- **聊天裡取的策略名字會留著**:切回舊版本也不會變回舊名。
- **優化會先掃一次參數**:第一版成績夠好也掃。
- **期貨三大法人資料不夠時講清楚**:這輪算不出訊號,不進場也不出場,並發通知。
- **內建瀏覽器:agent 不開你的私人頁**:認得的信箱、相簿、文件清單、筆記與私訊,跟交易所、銀行、券商後台一樣,agent 不開也不讀;你自己開照常。給它單一份 Google 文件的連結,它還是讀得到。
- **台股分點資料 2027-01-02 起停止提供**:因為資料來源的授權限制。1 月 1 日以前照常;2 日起,用到它的策略不會再有新訊號,部位會留著,策略自己算的停損也不再跑(已掛在交易所的停損單照常)。請 agent 停掉或改用三大法人、融資融券這類資料。
- **對話引擎更新**:電腦版用自己的 Claude 時,可以選 Opus 5.6、Sonnet 5.6 與 Fable 5.2。

## 1.1.209 — 2026-12-29

- **傳檔時的回覆語言只看用戶打的字(`agent_turn._typed`、`_lang_basis`)**:補在訊息尾端給 agent 的那行「[用戶傳了檔案…]」原本被算成用戶打的中文,短的英文句(「Test this line」)附一個檔就整則回中文。電腦版、雲端網頁、Telegram 同一處改;往回找前一則時也一樣。只有附件、沒打字照舊。測試 `tests/check_reply_lang_rule.py`。
- **電腦版:用 Blave 的 AI、Claude Code 或自帶金鑰的回合,不再在用戶電腦上留 Claude Code 的對話紀錄(連 agent 看過的截圖)**:對話照舊存在 Blave 自己這邊,續聊與開舊對話不變;用戶自己開的 Claude Code、雲端與排程不變。以前留下的不動;工具取得的長篇文字 Claude Code 仍會另存。測試 `tests/check_sched_bash_guard.py`。
- **照用戶畫的線做的策略可以先看訊號,`lib/drawings.py` 同時鎖住(`strategy_transfer._PREVIEW_LIB`、`agent_turn.PROTECTED_EDIT_RULES`;workspace `lib/venue_wiring._LIB_OK` 同一份清單)**:存金額之前先跑一次看目前方向,原本遇到 `lib.drawings` 就不跑;agent 不能改這支檔。用 OKX K 線的畫線策略也認得是 OKX 的。測試 `tests/check_signal_preview.py`。
- **電腦版:用戶開著 TradingView 講進場想法、或說「這樣」「我畫的」,先看圖再做(`agent_turn._PAGE_CHART`)**:有畫就先講看到什麼,話和圖合成一條規則;`references/drawn-lines.md` 或 `tell` 要問的先問、那一輪不回測,其他只測一次;沒畫、講別的標的或現有策略照平常做。畫線那段拆成一條規則一行。測試 `tests/check_local_mcp_config.py`。
- **電腦版:告訴 agent 用戶開著哪一頁,多認 `BLAVE_USER_PAGE`(`agent_turn.user_page_note`、`turn_note_rule`)**:只有分頁代號、網域、是不是圖表頁;標題與網址不進系統說明,代號與網域只收固定字集。跟 `BLAVE_TURN_NOTE` 分開,兩個可以同時在。跟那一頁有關才去看、無關不讀;沒講對象的「換成 X」「切 X」「關掉 X」就是講那一頁,直接做、不問是哪支策略,用戶只是回答上一題時接著做他原本要的那件事;圖表頁另外指到 `references/drawn-lines.md`,他畫的測一次就是答案;看不到的頁(交易所後台、銀行、付款、驗證)只給一句定稿。沒開、形狀不對、雲端都是空字串。`browser_rule` 的內建瀏覽器段多一種要先讀 `references/browser.md` 的情況。測試 `tests/check_local_mcp_config.py`。

## 1.1.208 — 2026-12-24

- **有好幾個交易所帳戶的電腦版,永豐、群益、統一換得了金鑰、密碼與憑證(真錢;`runtime/sinopac_local._bind`、`sinopac_service.store`、`president_connect._account_step_check`、`command_listener.broker_account_check`)**:原本電腦版沒說是哪個帳戶,機器會拒絕,而且永豐的下單程式、憑證與統一的憑證檔在拒絕之前就先動了。現在先確認帳戶才動,拒絕就什麼都不變;電腦版在多帳戶時帶上那家自己的帳戶 id(`shell/daemon.js` `brokerAccount`)。之前沒換成、憑證不見的,更新後再換一次就會接回來。只有一個帳戶的機器照舊。測試 `tests/check_tw_rekey_multi.py`、`tests/check_shell_tw_accounts.js`。
- **多帳戶解除連接這三家之後,電腦版一併丟掉自己存的帳密(`shell/main.js` `brokerUnbound`)**:只有一個帳戶時本來就會。選「平倉後解除」的,等真的解除了才丟。測試 `tests/check_shell_tw_accounts.js`。
- **永豐、統一送單前的那幾秒按暫停,還沒送出的新倉與策略自己的平倉不再送出(真錢;workspace `lib/sinopac_worker.py` `_check_gates`、`lib/order_president.py`)**:原本只在開始處理那張單時看一次有沒有暫停。現在永豐讀完部位、送出前再看一次,市價單沒回覆要改用另一種價格重送前也看;統一等前一張單送完之後才看。用戶自己按的平倉照送。測試 `tests/check_sinopac_futures.py`、`tests/check_president_lib.py`、`tests/check_restart_stop_order_gate.py`。

## 1.1.207 — 2026-12-24

- **存檔時先寫好的第一份 `state.json` 改走 `atomic_file`(`command_listener._write_first_states`)**:暫存檔用隨機名字,寫好才接上;已經有 `state.json` 就不寫,排程剛好同時寫時留排程的,存檔失敗要收回時也不會收掉排程那份。中途被關掉留下的暫存檔,下次啟動時清(`atomic_file.sweep_runtime_temps` 多掃每支策略的資料夾)。測試 `tests/check_signal_preview.py` F。
- **`account.json` 每個帳戶多一欄 `unrealized_total`:合約未實現損益的合計,照幣別分(`{"USDT": 10.0, "TWD": 6400.0}`)(Wei 12-24;`account_reader._unrealized_total`)**:在 `positions` 收成一個標的一列之前加總,同一標的同時有多單和空單時兩邊都算。`{}`＝沒有合約部位;任一部位沒有這個數字(台灣三家目前都沒有)、幣別平台折不出來或代號看不出用什麼結算(ETHBTC)、讀不到、部位不可信都是 `null`;台灣三家的 lib 沒給部位、worker 快照裡卻有(用戶自己開的月份、鎖倉)也是 `null`;每個帳戶都帶這個 key,api 靠它不在認舊機器。現貨、模擬台股與模擬美股不算;機器本來就不讀的合約(例如 Bybit 非 USDT 結算、Binance 幣本位)也不在裡面。`positions` 照舊。模擬帳戶的幣別由 workspace `lib/account_paper.py` 的部位列帶出來(`quote_ccy`),舊的 lib 有部位時是 `null`。測試 `tests/check_position_detail.py`。
- **全部平倉等 Hyperliquid 限流時被關掉,那個標的之後照樣平得掉;歸零後才停放的平倉單不再扣第二次(稽核 int-028-rc-hl-k-merge-2026-12-24 P2-1、P2-3,真錢;workspace `manager/flatten.py` `_past_rate_limit`、`lib/portfolio.py` `park_or_halt`)**:等之前先拿掉「正在送」那一筆,再試時重記;停放重試帶原本的時間,帳本留在 0、不會變反向。測試 `tests/check_flatten_rate_limit.py`、`tests/check_flatten_killed_mid_order.py` ⑨。
- **群益、統一、永豐平倉沒回報,之後查到沒成交、部位還在,那列也寫 `still_open: true`(`lib/portfolio.py` `_hand_wired_held`、`mark_park_released`;`manager/flatten.py`)**:`kind: close_unconfirmed` 的列多 `park_id`,查到結果時補 `still_open` 和 `still_open_at`(查到的時間,UTC 毫秒),不寫 `released`(頁面會把那列收掉)。讀 worker 的部位快照,不多問券商;快照不夠新、讀不到、帳本月份是猜的就不寫。測試 `tests/check_flatten_tw_parked_book.py`。
- **成交紀錄有一行讀不懂,啟動下單後先照帳戶把漏記的那筆補進帳本,不重買、不多賣(真錢;workspace `lib/portfolio.py` `_settle_book_check`、`lib/venue_wiring.py` `READ_QTY`)**:原本按了啟動就照少一筆的帳本下單,進場漏記會再買一次,出場漏記會賣到用戶自己的部位。現在每輪記下帳戶裡帳本以外有多少(`state/book_check.json`),找到壞行後用帳戶減掉它。分不出來的(剛更新、數字對不上那張單)那個標的不送進場,`manager/order_errors.json` 寫一列(`kind: book_unclear`、`silent: true`,原句不是拒單,頁面照印、不加「下單失敗」),帳本有的照平。測試 `tests/check_order_log_torn.py` ⑤⑥、`tests/check_flatten_tw_parked_book.py`。
- **…同一件事補齊(稽核 fix-028-hand-close-ledger-seed A1～A3、B1～B8,真錢)**:磁碟滿、那一行整個收回的成交也照帳戶補;停住時按「全部平倉」也先照帳戶補再平,分不出是誰的不平、寫一列(`manager/flatten.py` `_by_the_account`、`lib/portfolio.book_check_for_close`);帳本存不進去時那個標的先不送;台灣券商照口數比對;記下超過 6 小時的帳戶餘量不再使用。測試 `tests/check_order_log_torn.py` ⑤b、`tests/check_hand_close_crypto.py`、`tests/check_flatten_tw_parked_book.py`。
- **台灣券商待確認紀錄讀不到時,下一筆平倉先等前一張(真錢;`manager/reconciler.py` `_unread_close_held`)**:原本直接再送,前一張若還在券商排隊,群益會開出反向部位。等法跟平常停放的單一樣,最多 16 分鐘(開盤前送的等到開盤後 20 秒);重開後改看最後一張單的時間。測試 `tests/check_flatten_tw_parked_book.py`。
- **…讀得到之後,把那段時間送出、記不進去的單補記回去(真錢;`manager/reconciler.py` `_parked`)**:原本沒人認領,買進的那張晚點成交,訊號還在就再買一次。只補這個行程自己送的,照送出的時間與當時的帳戶口數補,一張一次;補不回去就跟讀不到一樣,不放行。讀不到時也不把帳本改成帳戶的口數(`lib/portfolio.hand_wired_reduce_cap`)。測試同檔。
- **…補回去之前重開過也記得,「全部平倉」送的也一樣(真錢;`manager/reconciler.py` `_note_unparked`、`_put_back`,`lib/president_vault.py` `unparked_files`)**:原本只記在那個行程裡,重開或平倉程式結束就忘了,買進的那張會再買一次。現在每張另存一個小檔(`state/<券商>_pending_sent.json.<送出時間>-<pid>.unparked`:單號、送單時間、口數、月份、券商狀態、送單前口數),讀得到後照同一套補回去,補完刪掉;補到一半被關掉也只算一次(停放列多一欄 `replayed`)。小檔還在時,平倉、帳本與換約(`runtime/command_listener._pending_sent_roots`)都當成待確認紀錄讀不到。小檔也寫不進去又重開,那一張就不記得了。解除綁定一併刪。測試同檔、`tests/check_contract_switch_runtime.py`、`tests/check_unbind_clears_book.py`。
- **待確認紀錄讀不到時「當作成交」的平倉記進檔案,寫一列 `kind: close_seen_filled`(P1,真錢;字 028-money-strings §9.1;`manager/reconciler.py` `_filled_records`、`_book_filled_records`,`manager/flatten.py` `_unread_gone`)**:原本只記在那個行程,用戶自己平掉後重開、或按「暫停並關閉部位」就再送一次,平到用戶的。現在記在 `state/<券商>_pending_sent.json.filled`,對帳與全部平倉都看它,讀得到之後照它記進帳本再刪;寫不進去時改看帳戶,少得跟送的一樣多或更多就不再送。一筆單一列:帶 `park_id`,記進帳本後同一列補 `released: true`、`ts` 不變;之後再按平倉只寫 `silent: true` 的列。用戶平掉那幾口之後也不再整台暫停。盤中不知道上一筆結果的 `queued` 句改成「上一筆單的結果還沒確定」(§9.2)。**api 要先認得(620f624c)。** 測試 `tests/check_flatten_tw_parked_book.py`、`tests/check_shell_p1_notify.js`。
- **停放檔讀不到時平倉口數扣兩次、別的月份被當成成交,還有四條同輪修正(稽核 fix-028-ledger-seed-r2,真錢;`manager/reconciler.py`、`manager/flatten.py`、`lib/portfolio.py`)**:①帳戶比帳本少的口數 `hand_wired_reduce_cap` 已經扣過,`_less_unread_filled` 不再扣一次(原本用戶自己 0～1 口時停損只平一部分)。②只看帳本有的月份(`_in_book_months`)。③停放檔讀得到、對帳還沒認領時,「全部平倉」也先比帳戶,已成交的不再送;不寫列、不算失敗,帳本留給認領。④連續三輪拿不到停放檔的鎖就當讀不到:等滿 16 分鐘照送、寫 `tw_entry_hold` 一列。⑤停放檔與最後送單時間都讀不到時,16 分鐘從那幾個檔最後寫入算起,不是每按一次重算。⑥`close_seen_filled` 那列寫進去才算講過,寫不進去下一輪補講;剛寫的 5 分鐘內不被別的列擠掉。測試 `tests/check_flatten_tw_parked_book.py`(用戶自己 0、1、2、5 口)。
- **「全部平倉」還原被淨額的部位,等過限流就重讀部位再送(稽核 fix-028-ledger-seed-r2 P2,真錢;`manager/flatten.py` `_restore_netted`)**:那張是一般單,等的時候用戶自己平掉,原本會替他重新開倉。現在照等完之後的部位重算:對面沒部位不送,變少就用少的;讀不到不送、寫一列、帳本不動。重讀也碰到限流,算在同一個 60 秒裡。測試 `tests/check_flatten_rate_limit.py`。
- **`state/hand_close.json` 讀不到滿 120 秒後,上次名單以外的標的照常平倉、停損照送(Wei 12-24,真錢;字 028-money-strings §10;`lib/portfolio.py` `_hand_close_names`)**:原本整輪不送、沒有上限。開倉仍不送,名單裡的標的仍先不動。名單與「從何時讀不到」記在 `state/hand_close_last.json`,跨心跳與重開;兩份都讀不到、之後被改寫過或又按過全部平倉,就當不知道,維持全部不送＋`order_records_unread`。前 120 秒不寫列,之後寫 `kind: hand_close_unread`,名單有標的才帶 `symbols`(逗號分隔、完整名單),每 2 小時一次;空的只寫一次。「全部平倉」不變。**api、網頁、電腦版要先認得。** 測試 `tests/check_hand_close_crypto.py`。
- **帳本的幾種狀況寫一列給用戶看(`manager/order_errors.json`;字 028-money-strings-2026-12-23 §5,簡繁英)**:`order_records_unread`＝下單紀錄讀不到、整輪不送(連停損),連續兩輪才寫,每 2 小時一次;`signal_gate_unread`＝讀不到誰在等新訊號,開始放平倉之後寫一次;`hand_close_broken`＝用戶自己平掉的紀錄壞了,帳本有部位才寫,每個壞檔一次;`close_book_unclear`＝全部平倉分不出是誰的而沒平(保留 `close-all: ` 開頭)。前兩種讀得到就補 `released: true`。symbol 是 `*` 的是整個帳戶。**api、網頁、電腦版要先認得,不認得的會當成「交易所拒單」發 P1。** 測試 `tests/check_hand_close_crypto.py`、`tests/check_wait_signal_reduce.py`。
- **策略出場後,漏記的那筆可能還在帳戶裡,寫一列 `kind: position_left_open`(P1,Wei 12-23;字 028-money-strings §3.4;`lib/portfolio.py` `_tell_left_open`)**:原本出場那一刻把紀錄刪掉、什麼都不說。每個標的一次;只在知道用戶自己有多少、或先前擋過進場時才寫,其他的在暫停時已經請用戶核對過。英文列短到標的 20 字都不截(字 §8.1)。`book_unclear` 那列不再講出場後的事。**api 要先認得,不認得的會當成「交易所拒單」發。** 測試 `tests/check_order_log_torn.py` ⑥。
- **台灣券商平倉沒回報的列多帶 `close_waits: true`(字 028-money-strings §5.7;`manager/reconciler.py` `_hold_words`、`_unparked_words`)**:`kind: order_unconfirmed` 的列頁面印自己的固定句「平倉照常」,下一筆平倉其實在等;帶了這欄換成「下一筆平倉可能晚點送」。只有群益、永豐的平倉單帶。待確認紀錄讀不到、存不進的句子接三語;「重新開啟 Blave」只在電腦版講(`BLAVE_AGENT_LOCAL=1`),雲端只留寫信。電腦版的通知與事件列同一批改(`shell/main.js` `P1_ERR_KINDS`)。測試 `tests/check_flatten_tw_parked_book.py`、`tests/check_shell_p1_notify.js`。
- **機器已經自動暫停時,用戶按「暫停」不再把原因蓋掉(稽核 fix-028-api-sec-batch-r4-and-book-kinds-2026-12-23 P2-1,真錢;`command_listener._cmd_halt`)**:原本整份改寫成「user request」,對不上的部位清單(`mismatch`)就沒了;Bitget 換帳戶類型那條把下一次「啟動下單」當成用戶核對過,清單卻已經看不到。現在內容與時間都照留,只加 `already_halted: true`、audit 記一筆 `pause_pressed`。用戶自己的暫停(source web)照舊改寫:平倉並解除靠它分辨那顆是不是自己掛的。單一帳戶的本來就留著。測試 `tests/check_multi_account_listener.py` M4。
- **模擬帳戶的帳本與紀錄四型不跳電腦版系統通知,只留畫面那一列(Wei 12-23;字 028-money-strings §5.8;`shell/main.js` `p1FromState`、workspace `lib/portfolio.py` `_PAPER_SAY`)**:`order_records_unread`、`hand_close_broken`、`position_left_open`、`close_book_unclear`,同 api `_PAPER_LEVEL`。模擬帳戶的「讀不到下單紀錄」那列不再叫人去交易所。`order_unconfirmed` 照舊會叫:舊機器上真錢的單可能標成 `paper`。測試 `tests/check_shell_p1_notify.js`、`tests/check_hand_close_crypto.py`。
- **換綁後路由沒清掉時,下單失敗與結果不明的列寫實際送去的交易所(稽核 paper-notify-level-a8643439-2026-12-23 P2-1,真錢;workspace `lib/portfolio.py` `order_venue`)**:路由還寫 `paper`、單真的送到新綁的那家,列上寫 `paper`,平台當模擬降級。停放紀錄的交易所也一起改對。測試 `tests/check_stale_route_rows.py`。
- **`state/signal_gate.json` 讀不到時那一輪都不送,連續讀不到滿 120 秒後只放平倉;`state/hand_close.json` 讀不到時不送(120 秒後見上)、不覆寫,壞掉時留底(同稽核 C1、C2,真錢;`lib/portfolio.py`)**:原本都當成沒有這個檔,等新訊號的策略會照市價補滿,平倉會賣到用戶自己的。測試 `tests/check_wait_signal_reduce.py`、`tests/check_hand_close_crypto.py`。
- **限價追價查單回來的成交量或均價不是數字,當成還不知道、停放那張單(同稽核 C4,真錢;workspace `lib/execute.py`)**:原本當成沒成交,會再補一次。測試 `tests/check_chase_unknown_fill.py` K14。
- **:45 以後存檔,這次新加進來的策略馬上算,不等下一個 :05(`command_listener._start_just_saved`)**:只算這次存檔才排進去、INTERVAL 是 5 分鐘倍數的;下一分鐘剛好是 5 的倍數(K 棒可能收在那)、1 分 K、停住或停機待決定時照舊等。一支接一支、不佔 `tick_gate` 的位子,已在排程上的策略觸發時間與順序不變。測試 `tests/check_scheduler_alignment.py` J。
- **開框先算訊號 `signal_preview {names}`(1–20 支;workspace 的 `lib/runner.py` 要有 `_write_signal_preview`、`lib/guard.py` 要有 `refuse_in_preview`,少一個就回 `UPDATE_WORKSPACE`)**:用排程同一段 live 運算算目前訊號,不寫 state.json、不排程、不下單、不發通知;進度在回報 `signal_preview.items`,結果在 `backtest_previews`,旗標 `can_preview_signal`。存金額時,還沒有 state.json 的策略拿剛算好的當第一次訊號:程式碼與 lib、資料來源、最新那根、10 分鐘內,少一項就照舊等排程器;已有的 state.json 絕不覆蓋。台股盤中 K 分不出是不是最新,照舊等。測試 `tests/check_signal_preview.py`。
- **預覽那一次執行送不出任何單(`lib/guard.refuse_in_preview`)**:看到 `BLAVE_SIGNAL_PREVIEW` 就在每個 `lib/order_*` 的第一道閘拒絕(進場、平倉、停損停利、撤單、改槓桿、模擬重置與模擬撤單),帳本、停放單、等訊號與暫停的寫入也在函式裡拒絕(`lib/portfolio._keep_in_preview`、`lib/unconfirmed._write`、`lib/guard` 的掛暫停與解除),`lib/execute` 在開執行緒與寫標記之前就拒,`lib/notify`、`lib/events` 都不送。只有這種策略檔才預覽(`strategy_transfer.preview_refusal`):最外層只有 import、常數、函式定義與最後的 `run(...)`,而且只 import 算訊號用的 lib 模組與白名單套件;資料夾裡任何 `.py` 提到下單或開子行程(`ORDERS_RE`)也不預覽。其餘回 `NOT_RUNNABLE`、照舊等排程器。開跑前再掃一次;跑的途中檔案變了(或策略自己改寫自己的檔)回 `NO_PREVIEW`,不標成算好。最外層的呼叫只放行兩種固定寫法:範本那行 `sys.path.insert(0, str(Path(__file__).parent.parent.parent))`(要落在 workspace)、名單上的內建函式用常數算常數(`_PREVIEW_CALLS`)。預覽只跑白名單內的匯入:從 `lib/` 模組取來的名字不能是另一個模組,套件要直接 import。`run` 前用 `try` 包 `make_sender()` 的不預覽。沿用預覽結果的條件多兩項:策略資料夾裡所有不是產出的檔案、`.env` 的 `DATA_*` 那幾行。選「等新訊號」而排程器先寫好第一次訊號時,改從它寫的那個值開始等。測試 `tests/check_signal_preview.py`、`tests/check_restart_stop_order_gate.py`。
- **綁兩家、沒新增帳戶的機器,整台平倉台灣券商排最後(workspace `manager/flatten.py` `_venues`)**:同一個行程照順序平,原本照字母,群益會排在 Hyperliquid、OKX 前面,登入或等回報慢就拖住後面。測試 `tests/check_flatten_killed_mid_order.py` ⑭。
- **平倉送出後、記帳前被停掉的單,下一次先查清楚再動(稽核 ma-ui-026-2026-12-22 十六 P2-1,真錢;workspace `manager/flatten.py`、`lib/`)**:整台平倉停掉超時那家時單可能剛成交,帳本還寫著有,再按一次會賣到用戶自己的部位。現在每張平倉單送出前一刻(`guard.audit("order_attempt")`)先寫進 `state/order_unconfirmed.json`(`sending: true`),記完帳才拿掉(Hyperliquid 自動重送時跟著換成新單號);留下來的,下一次平倉與對帳都先拿單號去問交易所。現貨、群益、統一、永豐查不到單號,那個標的留著等用戶看過部位。沒有編號的帳戶不再查、不再扣住別家的那筆(`portfolio._settle_parked`);新增的帳戶結果不明的平倉單也會扣住(原本交易所名對不上帳戶 id,再按會重送)。`portfolio_reporter._order_unconfirmed` 60 秒內的 `sending` 不報。測試 `tests/check_flatten_killed_mid_order.py`。
- **平倉單還沒有結果的標的,帳本不歸零(稽核 fix-028-close-followups-2026-12-23 P1-1,真錢;workspace `manager/flatten.py`、`lib/portfolio.py`)**:整台平倉那條已在 1.1.204;這裡補上別的地方(沖銷、`close_symbol`)把帳本歸零之後才查到更早送的平倉單,也不再扣(`portfolio._zeroed_since`)。測試 `tests/check_flatten_killed_mid_order.py` ①⑨。
- **群益、統一、永豐也一樣(同稽核 R-1,真錢;workspace `manager/flatten.py` `_close_unclaimed`)**:它們沒收到回報的平倉單停在自己的 `state/*_pending_sent.json`,原本整台平倉沒看就歸零,認領後帳本變反向,策略要放空時不會送。現在認領得到的那筆還在,那個標的就不歸零;停放檔讀不到也不歸零。只扣得掉一部分的、開倉單照舊歸零。測試 `tests/check_flatten_tw_parked_book.py`。
- **還有結果不明的平倉單時,台灣券商的帳本不改成帳戶的口數(同稽核複審第 3 題,真錢;`lib/portfolio.hand_wired_reduce_cap`)**:原本先改成帳戶的口數,之後查到那筆又扣一次,下一輪多買。測試 `tests/check_tw_reduce_cap_parked.py`。
- **加開的群益、統一、永豐帳戶,整台平倉平得掉(真錢;workspace `manager/flatten.py`、`manager/reconciler.py`)**:原本照帳戶編號找 `lib.capital__a3_vault`,找不到就當成部位還沒讀到,一張都不送、只寫一列要用戶自己平。現在照交易所查;群益、永豐沒回報的平倉也照記,群益再按不重送;沒有策略持有的帳本列,登入停住時對帳不送單。測試 `tests/check_flatten_tw_added_account.py`,寫死的比對由 `tests/check_account_venue_split.py` 掃。
- **統一:策略的平倉沒回報、按平倉平掉之後,帳本不變反向(真錢;`manager/flatten.py` `_president_park_close`)**:平倉的成交跟群益、永豐一樣更新停放紀錄,認領不會把它當成停放那筆再扣一次;平倉自己沒回報的也停放、等認領。測試 `tests/check_flatten_tw_parked_book.py`。
- **永豐開盤前按過平倉、結果還不知道,開盤前再按不送第二張(稽核 fix-028-close-followups-2026-12-23,真錢;workspace `manager/flatten.py` `_sinopac_close_queued`)**:第一張可能排到開盤才成交,第二張永豐收不收不知道,最壞變反向。等到開盤加 20 秒,那筆照原本的對帳認領;沒送到的開盤後再按就平。盤中照舊。測試 `tests/check_flatten_sinopac_preopen.py`。
- **統一開盤前也擋;永豐盤中等對帳讀過一次(同稽核,真錢;workspace `manager/flatten.py`、`manager/reconciler.py`)**:統一開盤前的平倉還沒結果,再按不送第二張,盤中不等。永豐盤中那筆還沒結果時,等對帳在它之後讀到帳戶沒變(停放列的 `unmoved_at`)就放行,最多等 1 分鐘。測試同檔。
- **台灣券商平倉沒結果的那幾列換成設計師的句子(spec close-preopen-copy-2026-12-23 §4;`manager/flatten.py` `_held_row`、`_no_report_row`)**:第一次按是新的 `kind: close_unconfirmed`,`reason` 分 `wait_open`(開盤前,帶 `open`、`until`、`accepted`)與 `no_report`(盤中);再按是 `manual_close_required`,`queued` 開盤前多帶 `open`,永豐盤中用 `snapshot_lag`。`open`、`until` 是整分鐘、照校正過的鐘,`until` 進到下一分鐘。**api、網頁、電腦版要先認得,不認得的會當成「交易所拒單」發 P1。** 測試同檔。
- **平倉沒做成多分三種(同稽核 P3-1,spec close-preopen-copy-2026-12-23 E、F、G;`manager/flatten.py` `_held_row`、`_no_fill_row`)**:都是 `kind: manual_close_required`。`ended`＝開盤前又按、前一筆券商已回報結束沒成交(永豐、統一);`no_record`＝開盤前按、停放檔讀不到(三家,群益原本說「上一筆還在等回報」);`no_fill`＝按下去券商馬上回報沒成交、0 口(永豐、統一)。開盤前的都帶 `open`、`until`,盤中的 `no_fill` 不帶。統一的 0001 照「還沒回報」。**api、網頁、電腦版、App 要先認得。** 測試同檔。
- **兩張平倉都沒回報、只成交最後一張,帳本不再留口數、也不停住(同稽核 P2-1,真錢;`manager/reconciler.py` `_claimed_part`、`manager/flatten.py` `_close_unclaimed`)**:以前只認「帳戶動的口數等於兩張合計」,第三次讀數就停住,啟動後帳本一直寫著已經沒有的部位。現在第三次讀數時也認「剛好等於最後一張、而且那個月份歸零」,照帳戶記帳;還有剩(可能是用戶自己的部位,分不出平掉的是誰的)照舊停住並通知;群益、統一、永豐同一條。測試 `tests/check_flatten_tw_parked_book.py`。
- **統一先收下平倉、後來才拒絕的,說「沒有成交」(同稽核 P3-1;`manager/flatten.py` `_president_over`)**:9876、99xx 原本說「已收到平倉單」。9868(留倉口數不夠,可能還有別張平倉在排)照舊。只改列的種類與句子,能不能再送、等到幾點都沒動。測試 `tests/check_flatten_sinopac_preopen.py`。
- **群益停放檔讀不到時,寫的「幾點後再按」不會太早(同稽核 P3-2;`manager/flatten.py` `_close_held`)**:上一次平倉自己記的時間比開盤晚時,寫晚的那個。本來就會擋到那時,只改寫出來的時間。測試同檔。
- **對帳器自己掛的「帳戶對不上」暫停帶欄位(設計 close-rows-review-2026-12-23 §1;`manager/reconciler.py` `_park_unexplained`、`runtime/portfolio_reporter.py`)**:HALT 多 `park_mismatch: {park_id, venue, symbol, account?}`,回報的 `halt` 與 `trade_accounts[].halt` 都帶出;`account` 多帳戶才有,`symbol` 群益、永豐是商品(TMF)、統一是合約(TMFK6),同 `unexplained`。已暫停時才發現的照舊進 `unexplained`。測試 `tests/check_capital_flatten_park.py`、`tests/check_halt_freeze.py`。
- **單一帳戶已暫停後才對不上的那筆,回報也帶出(多帳戶全開前必做;`runtime/portfolio_reporter.py` `_account_halt`)**:對帳器本來就記進那個帳戶的 HALT,但只有整台的 `halt.unexplained` 有回報;現在 `trade_accounts[].halt.unexplained` 同一個形狀(`{park_id, venue, symbol, at, reason}`,最多 5 筆),沒有就不帶。對帳器改寫自己那個暫停的原因時(`manager/reconciler.py` `_halt`),這份清單也留著,整台與單一帳戶都一樣。平台要發那則通知,api `_account_halt_events` 得另外讀。測試 `tests/check_capital_flatten_park.py`。
- **台灣券商平倉沒回報、口數對不上而停住時,帳本照帳戶實際動的口數扣(Wei 12-23 裁;稽核 int-028-2026-12-23 P2-1,真錢;workspace `manager/reconciler.py` `_unexplained_park`、`_seen_close`,三家共用)**:原本帳本不動,用戶同月份也有口數時,按「啟動下單」或再按平倉會平到他的。現在停住那一刻記帳,最多到送出的口數、最多扣到 0,停放列拿掉;照樣停住、照樣通知,原因句寫紀錄改成幾口。只對平倉單;動的是別的月份、不只一個月份在動、開倉單照舊不記。代價:少掉的其實是用戶自己平的,機器那幾口會變成沒人管,訊號還在場時啟動會再買一份。測試 `tests/check_flatten_tw_parked_book.py`。
- **統一:還有沒認領的平倉、用戶在那個月份也有自己的口數時,下一張平倉等認領(同稽核 P2-2,真錢;`manager/reconciler.py` `_president_close_waits`、`manager/flatten.py` `_president_close_queued`)**:原本盤中下一輪就再送,會平到用戶的。再按「暫停並關閉部位」也一樣,最多等 16 分鐘,寫 `queued` 帶 `until`。用戶沒有自己的口數時照舊馬上送。測試同檔。
- **只停一個帳戶時,原因句說「這個帳戶已暫停下單」(設計 close-rows-review-2026-12-23 §1;`manager/reconciler.py` `_paused_words`)**:看暫停寫在哪個檔;對不上、多成交、不確定記帳沒、晚到的成交記不進帳本四種。測試 `tests/check_tw_entry_gate.py`。
- **已暫停時再掛一次暫停,還沒核對的單不會不見(稽核 fix-028-mismatch-fields-2026-12-23 第 4 題 P2;`lib/guard.trip_halt`、`_still_to_check`)**:原本整份換掉,`unexplained` 與 `park_mismatch` 就沒了,頁面又會叫人再按平倉。現在帶到新的那份,舊的 `park_mismatch` 轉成 `unexplained` 的一筆,時間與原因用舊暫停的;讀不到舊檔照樣停住。暫停照舊整份換新(平倉解綁靠這個),`closing`、`close_id`、`already_halted`、`told` 不帶,`unconfirmed`、`mismatch` 這版先不帶。`unexplained` 每筆多帳戶時多 `account`,回報也帶出。測試 `tests/check_capital_flatten_park.py`。
- **帳戶對不上而停住時,說核對前先別再按平倉(稽核 fix-028-close-followups-final-2026-12-23 第 1 節;`manager/reconciler.py` `_halt_words`,三家)**:機器 5 口、用戶同月份另有 5 口,第一張平倉沒成交、第二張成交時會停住,帳本仍寫 5;再按一次會平到用戶的 5 口。原因句多一句「Blave 的紀錄沒算進這筆,核對前別再平倉,可能平錯口數」,英文整句照設計師 close-rows-review-2026-12-23 §1(最長剛好 200 字元)。停住與送單的條件沒動。測試 `tests/check_flatten_tw_parked_book.py`、`tests/check_tw_entry_gate.py`。
- **整台平倉停掉逾時的那一家,只停那一支、照行程在不在判斷(win-test-7 實測;`manager/flatten.py` `_end_turn`)**:Windows 停掉 venv 啟動器,真正平倉的那支會一起停,它自己不再開別的行程,不必 `taskkill /T`(全停了也可能回 255、128)。停不掉時最多等 10 秒,那一列寫明「could not be stopped」,以前會一直等。有編號的帳戶照平;沒編號的共用一把鎖,停不掉的那支結束前,下一家不送單、部位留著、寫一列。測試 `tests/check_flatten_killed_mid_order.py`;`tests/check_multi_account_replay.py` 改成 Windows 也能跑。
- **拿掉平倉標記時檔案正被讀,重試再刪(同稽核 P2-1,Windows;`lib/unconfirmed.py`)**:平倉結束前再試一次;還刪不掉、那筆已記帳的,不報成結果不明,下一輪對帳自己拿掉。測試同檔 ⑦。
- **整台平倉輪到時間的帳戶:送完手上那筆才停,連同它的子行程一起停(workspace `manager/flatten.py`、`lib/guard.py`)**:Windows 的 venv `python.exe` 是啟動器,`kill()` 只停到它,真正平倉的子行程會繼續送單、握著鎖,下一家就平不到。現在時間一到那個帳戶不再送新單,已送出的最多等 60 秒把結果記好帳,再用 `lib/collect._kill_tree` 停整棵。測試同檔 ⑬(啟動器用 sh 與假 taskkill 模擬,Windows 上沒跑過)。
- **電腦版兩個以上 Hyperliquid 帳戶,整台平倉每個都平(同稽核 P1-1)**:金鑰那一行由整台那支先讀完,再從 stdin 給每個帳戶的子程序,Hyperliquid 只給那個帳戶自己的;不進參數、環境變數、檔案與 log。原本共用一條 stdin,只有一個拿得到。測試同檔 ⑩。
- **整台平倉的小修(同稽核 P3-1、P3-2、P3-3、P3-5)**:沒用掉的一次性通行結束時刪掉;過了總時限不再起下一家;下一家正要起來時按〔啟動下單〕就不平、不再暫停它;`agent_turn.parallel_rule` 多帳戶平倉的時間給 660000 ms。測試同檔 ⑪。
- **Hyperliquid 主網在電腦版開放(standard 帳戶模式;跟電腦版 0.2.8 同一次)**:`venue_traits` 拿掉電腦版程序讀到空清單那三行,跟 workspace lib 那份同一次。**跟外殼兩份清單(`shell/cloudcmd.js`、`shell/renderer/trade.js`)、api 的 `HL_DESKTOP_OPEN` 一起出**:api 沒開時連接框回「還沒開放連接」。測試 `tests/check_hl_contract.py` ④、`tests/check_hyperliquid_surfaces.js` ①。
- **電腦版連 Hyperliquid 前先看 workspace lib 開了沒(`hyperliquid_connect._lib_open_local`)**:app 更新後 runtime 是新的、workspace 可能還是舊的,那份 lib 在電腦版上仍鎖著。原本會先產生錢包、讓用戶在鏈上授權,綁定才被拒(`MODE_UNSUPPORTED`);現在產生錢包之前就回 `UPDATE_WORKSPACE`。測試網不看。測試 `tests/check_hl_local.py` L。
- **從 agent 列的新策略點子挑一個,不再 pin(spec agent-iterate-honesty-2026-12-23 §2;workspace `AGENTS.md`、`references/strategy-ideas.md`)**:`_ITER_PIN_RULE` 補例外「從你列的新策略點子裡挑一個也不 pin,除非他自己加條件」;挑的是用戶自己策略的改良建議,照舊 pin。以前這種場會 pin,收場留第 1 版;按停止也會放回第 1 版,現在停在當時的檔案:改到一半的碼,背景會自動回測,成功就變成目前版本(第 1 版還在版本清單)。runtime 與 workspace 只到一邊時兩句話不一致,可能照舊 pin,不會壞。
- **回覆不再把 agent 補的數字說成「你給的規則」(workspace `references/lib.md`、`lib/iterate.py` 收場那行同一句)**:`_ITER_PIN_RULE` 補一句。用戶只說「回測 BTC 日線均線交叉」、20/50 是 agent 選的,回覆卻寫「你給的規則 20/50 我原樣保留」(0.2.7 實機)。用戶給的包含打的、貼的、連結、附檔、表單選的、他原有策略或偏好檔裡的。只改說法;點名了指標就 pin 的規則不變。
- **建議規則講明:自動迭代流程裡的參數掃描照跑(同 spec §4-4)**:`_SUGGEST_RULE` 那條只管 agent 主動提的建議。
- **`auto_iter` chunk 多選填 `scanned`、`pinned`(0／1;同 spec §5)**:來自 lib close-turn 的 JSON,舊 lib 沒有 `scanned` 就不帶。舊 api 忽略多的欄位;api 先上才記得到。電腦版外殼不讀這兩欄。
- **平倉沒做成的那幾列不再叫人再按平倉,改請用戶到券商 app 平掉(Wei 12-23 裁;設計 close-rows-review-2026-12-23 §7.5、§1;`manager/flatten.py`、`manager/reconciler.py` `_halt_words`)**:`kind`、`reason`、`open`、`until` 照舊。停住時帳本照帳戶扣過的那句換成定案句(中英文、只停一個帳戶);群益一律寫「群益 app」,舊的身分登不進那兩句除外(api、網頁照字比對)。
- **台灣券商平倉停住時只看到部分成交,停住中券商才補上的也記得到(稽核 fix-028-book-on-mismatch-2026-12-23 P2-1,真錢;workspace `manager/reconciler.py` `_unexplained_park`、`_drop_rest`,`manager/flatten.py` `_rest_hold`)**:原本記完看到的口數就刪掉停放列,後來補的那幾口沒人認,啟動後平到用戶的。現在剩下的(最多到帳本剩的口數)留成一列 `rest`,停住中帳戶剛好再動那個數就補記,啟動後沒動就拿掉、當輪照送;停住中再按平倉,送出後 16 分鐘內不送第二張,寫 `reason: queued`。行為改變:停住後停放檔不再一定是空的。
- **統一的平倉在等前一張認領時,記一筆 audit `close_waits_for_report`(`manager/reconciler.py` `_note_president_wait`)**:一張只記一次。不寫 `order_errors`、不發通知,跟 canon `notifications.md` 一致。
- **群益、永豐:平倉沒回報時用戶同時動了別的月份,帳本照扣(同稽核 P2-3,真錢;`manager/reconciler.py` `_moved_in_book`)**:先只看帳本持有的月份。月份是猜的、開倉單照舊。測試都在 `tests/check_flatten_tw_parked_book.py`。
- **群益、永豐:停住中等補成交時,用戶平掉自己另一個月份,不再當成補成交(稽核 fix-028-manual-close-book P2-1,真錢;`manager/reconciler.py` `_moved_in_book`)**:剩下的那列(`rest`)會留到啟動,期間只有一個月份在動也要是帳本持有的月份才算。原本口數剛好一樣就記帳,Blave 那幾口啟動後沒人平。統一照合約記,不受影響。測試 `tests/check_flatten_tw_parked_book.py`。
- **平倉沒做成又停住,用戶自己平掉的從帳本扣(Wei 12-23 裁,真錢;workspace `lib/portfolio.py` `settle_hand_closes`、`manager/flatten.py` `_watch_hand_closes`)**:用戶自己同標的也有部位時,原本帳本不動,策略出場會平到用戶的。平倉沒做成時記下帳戶比帳本多幾口(`state/hand_close.json`),停住中同一邊少了多少就扣多少,最多扣到 0,只平一部分也照扣;要隔 60 秒以上讀到兩次,照少得比較少的那次扣。讀不到、現貨、帳本跨兩個月份或月份不明時只少一部分,都不動。平掉就馬上按啟動時,那個標的先不送單(加碼也不送),最多等 2 分鐘讀到新的部位,讀到少了最多等 15 分鐘。再按一次平倉只平剩下的。帳本紀錄先寫再扣;`state/hand_close.json` 的讀改寫加鎖(`state/hand_close.lock`)。測試 `tests/check_hand_close_crypto.py`、`tests/check_flatten_tw_parked_book.py`。
- **Hyperliquid 回「沒有部位」但同一份回覆的部位總值不是 0,當成讀不到(workspace `lib/account_hyperliquid.py` `get_positions`)**:原本當成沒有部位,會再買一份。測試 `tests/check_hl_bind_check.py`。
- **回報多 `halt.book_changes`(整台與 `trade_accounts[].halt`;`runtime/portfolio_reporter.py` `_all_book_changes`)**:停住中沒有成交回報、照帳戶改過的帳本,`[{venue, symbol, side, from, to, unit, at, why, account?}]`,給啟動框寫「紀錄改成幾口」。`unit` 是 `lots` 或 `base`,`why` 是 `closed_by_hand` 或 `close_seen`(台灣券商對不上時照扣的)。啟動後清掉,沒有就不帶。
- **`order_errors` 裡 `close_all` 那列多 `reduce_only` 與 `still_open`(`manager/flatten.py`、`lib/portfolio.py` `_still_open`)**:`reduce_only` true 是平倉單、false 是開倉單,分不出來就不帶。`still_open: true` 在解除那一刻寫:平倉單查到沒成交、下單還停著、部位讀回來還在;其他情況不帶。測試 `tests/check_hand_close_crypto.py`、`tests/check_flatten_tw_parked_book.py`。
- **停住中等補成交,帳戶動的口數對不上也照帳戶扣(稽核 fix-028-manual-close-book P2-3,真錢;`manager/reconciler.py` `_rest_moved`、`_book_seen`,三家)**:補成交碰上用戶自己平同月份,原本啟動後會賣到用戶的。現在同方向就扣,最多扣到剩的口數;動得比剩的少,讀滿三次才扣。
- **同一份稽核的 P3(`manager/reconciler.py`、`runtime/command_listener.py`)**:停住那一刻停放檔寫不進去,剩的那列改存旁檔,不再不見;只成交一部分的單,補完或啟動後才標已成交;永豐查不到結果的單停住後也等 16 分鐘才讓平倉再送;停住中換合約只被這種列擋住時回 `CONTRACT_HALTED`(頁面寫「啟動下單後才能換合約」)。測試 `tests/check_flatten_tw_parked_book.py`、`tests/check_contract_switch_runtime.py`。
- **對帳器遇到壞檔不猜(spec reconciler-bad-files-2026-12-09 第一批,真錢;workspace `lib/portfolio.py`、`lib/execute.py`、`lib/unconfirmed.py`、`manager/flatten.py`、`manager/close_symbol.py`)**:有金額的策略 `state.json` 或金額讀不懂,當成過期的目標,份額只減不增,別支照常;連三輪而且超過一分鐘才發 `target_stale`;看不出它在哪些標的時停住。券商回的成交量不是數字,整筆停放並停住;均價不是數字,照送出的金額記。測試 `tests/check_reconcile_bad_files.py`、`tests/check_flatten_bad_fill.py`。
- **重建一個帳戶的帳本基準,不再洗掉別的帳戶(spec sec14-4-ledger-2026-12-23 問題一,真錢;workspace `lib/portfolio.py`、`manager/seed_ledger.py`)**:`manager/ledger_seed.json` 全機共用,原本重建時整份改寫,另一個帳戶帳本變空、把整個目標再買一次。現在只換自己那份(`account_seeded_at`);檔案壞掉移成 `.corrupt`,每個帳戶各自重認;被鎖住就等下一輪;讀不到時不寫回。多帳戶機器跑 `seed_ledger.py` 要帶 `--account`。只有一個帳戶、也沒在別家成交過的機器,檔案格式不變。測試 `tests/check_ledger_seed_accounts.py`。
- **成交紀錄尾端的半行不再吃掉下一筆(同 spec 問題二,真錢;workspace `lib/portfolio.py`)**:寫入前補換行,寫到一半失敗就收回。基準之後有讀不懂的行,該帳戶停住一次,用戶核對部位、按啟動下單後不再為同一行停。測試 `tests/check_order_log_torn.py`。
- **換帳戶後舊路由沒清掉,不能啟動,也不進新倉(真錢;spec stale-route-guard)**:模擬換成真實帳戶時,金鑰先寫、舊路由最後才清;清失敗(磁碟滿、檔案被占用、程式中途死掉)又沒重存金額就啟動,會用模擬的金額下真單。① `_routing_block`:成員的路由指到 `.env` 沒有成對金鑰的那一家也算缺路由,回 `NEEDS_ROUTING`,存一次下單設定就解開;只有存檔也會被拒時(`portfolio_config.json` 的路由不是字串)才回 `BAD_ROUTE`,agent 刪掉那筆、用戶再存一次;`.env` 讀不到回 `ENV_UNREADABLE`,不啟動,請用戶再試一次。② workspace `lib/venue_wiring.route_gate`(市價、TWAP、追價都經過):加倉拒絕並記成下單錯誤,減倉照送現在綁的那一家;反手先平、不開反向。原本只警告、照送。③ 電腦版 `trUnrouted` 同一個判法,而且不自動沿用替別家設的金額。④ 回報加 `start_checks_route`(runtime 與 workspace 兩半都到位才是 true)。測試 `tests/check_stale_route_guard.py`、`tests/check_shell_portfolio.js`。
- **`secret_code.SECRET_CODE_FILES` 加 `lib/strategy_names.py`**:同一版 workspace 的 `lib/portfolio.py` 寫「進出場都先不送」那句要用策略名稱,拿得到券商密碼的下單程式因此會載入它,agent 不能改。測試 `tests/check_secret_code_graph.py`。
- **路由設定被手改成清單或物件時,換綁不再做到一半就停(`_cmd_credentials`)**:原本新金鑰已經寫進去,清舊路由時丟 `TypeError`,指令回失敗,其他策略的舊路由與舊帳戶的憑證庫都沒清。現在壞的那筆當成沒有路由、原樣留著,其他照清;啟動與存檔照舊回 `BAD_ROUTE` 點名它。測試 `tests/check_stale_route_guard.py` `rebind_past_a_broken_route`。
- **`BAD_ROUTE` 的原句改成「請 agent 照 references/manager.md 的 BAD_ROUTE 處理」**(原本「修好 … 的 exchanges」,agent 可能直接填一家交易所);畫面照代碼出字,用戶看到的不變。同一版 workspace 的規則縮成:剛好連著一家交易所才准刪那一筆——連著兩家時,刪掉後下一次存檔會把策略換到另一家(可能是真錢)。Windows 雲端重開下單程式時,設定檔裡有清單或物件不再丟 `TypeError`、起不來。測試 `tests/check_save_routing.py` 5、6。

## 1.1.206 — 2026-12-23

- **Hyperliquid 查不到的單、成交紀錄又不齊,不再先記少的(真錢;workspace `lib/order_hyperliquid.py` `_short_fills`;稽核 rel-hl-cloud P2)**:送出紀錄多記一欄原量 `sz`。用單號查不到、成交紀錄加起來小於原量時先不記帳、也不重送:改用成交紀錄上的 `oid` 再查一次,查得到就照那張單自己的量(紀錄補不齊最多等到過期後 5 分鐘);還是查不到就停放,照舊 1 小時後提醒、由 agent 帶用戶核對後 `resolve()`,滿兩天才照成交紀錄記。舊的送出紀錄沒有這欄,照原本的做法。測試 `tests/check_order_hyperliquid.py`、`tests/check_chase_unknown_fill.py` R5。
- **連接 Hyperliquid 時多查一次現貨帳(權重 200 → 202,電腦版存檔一直失敗時每分鐘 404;workspace `lib/account_hyperliquid.py`;稽核 B-5)**:帳戶模式寫 standard、回覆卻是 unified 的樣子,就拒絕連接(`MODE_UNSUPPORTED`),不會連好之後才讀不到權益。測試 `tests/check_hl_bind_check.py`。
- **開放前自己手寫 `HYPERLIQUID_*` 的機器,開放後照舊略過、不暫停(同一版 workspace lib)**:`venue_traits.hand_keyed`:`.env` 有 Hyperliquid 的鑰匙、沒有一把是連接流程寫的標記、連接紀錄也沒有綁好的鑰匙,就照沒開放處理:不讀帳、不選它下單、不平倉、不簽,也不因明文鑰匙拉 HALT。從連接框連好就醒過來,不用重開。連接過的帳戶不適用:標記被改成明文鑰匙照舊拒簽並暫停;`.env` 或紀錄檔讀不到也當成連接過。限制:多帳戶的人另外加一個 Hyperliquid、原本手寫的那組還留著時,手寫那組會醒來並暫停(只停那個帳戶)。**一定要跟填 `verified_modes` 那筆同一版出**。測試 `tests/check_hl_hand_keyed.py`、`tests/check_hl_connect.py` H。
- **Hyperliquid 回測超過最近 5,000 根時先問(Wei 12-23;workspace `references/lib.md`、`AGENTS.md`)**:agent 先說這家只有多長,問要不要改用幣安同一個幣的 K 線,同意才換、整個資料夾一起換,結果與報告寫用了哪一家;不自動換。
- **Hyperliquid 主網對所有人開(standard 帳戶模式),只開雲端主機;電腦版照舊鎖著,等 0.2.8(Wei 12-23)**:電腦版的程序(`BLAVE_AGENT_LOCAL=1`)讀到的 `verified_modes` 仍是空的,`venue_traits` 檔內那三行在開電腦版那版拿掉。`venue_traits` 的 `hyperliquid` 列 `verified_modes` 填 `("standard",)`,跟 workspace lib 那份同一次。unified 帳戶在連接那步回 `MODE_UNSUPPORTED`。runtime 會比 workspace lib 先到:workspace lib 早於 2026-12-23-c 的那台,主網的 `hyperliquid_keygen` 回 `UPDATE_WORKSPACE`、不產生錢包。**api 的 `HL_CONNECT_OPEN` 在這版與 workspace lib 都出去之後才部署**:網頁只看它就出磚,先開的話用戶按更新也更新不到。測試 `tests/check_hl_contract.py` ④、`tests/check_hl_connect.py` K。
- **金額太小、交易所不收的平倉,不再當成平掉;Hyperliquid 的策略出場也不再一直重送(真錢;workspace `manager/flatten.py`、`lib/order_hyperliquid.py`)**:用戶自己也持有同一個幣時,Blave 那份只是整個部位的一部分,Hyperliquid 不收 10 美元以下的部分平倉、Bybit 不收 5 美元以下的。① 整台平倉遇到 lib 回 `False`(沒送或沒收),原本記一筆沒發生的成交、帳本歸零、說已平;現在重讀一次部位:還在就留著帳本、算沒平完、寫一列「這筆平倉沒有成交，部位還在。」,已經不在才算平掉。每一家的合約都是這條。② Hyperliquid 的市價與限價平倉因此被拒時回 `False`(原本丟錯),策略出場照其他家:沖掉帳本那一小份、不再送、不通知;減倉(還沒要出場)部位留著、每輪安靜再試一次。整個部位都平的不受影響。測試 `tests/check_min_notional_close.py`(新)。稽核 hl-open-gaps-and-rate-followups C-1、C-3:Hyperliquid 平掉部位的一部分、又不到 10 美元時,lib 不簽也不送,直接回 `False`;給用戶的那句改成照做平得掉的「部位還在，Hyperliquid 不收低於 10 美元的部分平倉。到官網至少平 10 美元，會動到你自己的部位。」10 美元是 `venue_traits` 的一格 `part_close_min`(兩份同值)。
- **Windows 電腦版幾支平倉同時寫 `state/flatten.log`,不再互相蓋掉幾行(win-test-7 實測;`atomic_file.open_append`)**:Windows 的附加寫入是「先移到檔尾再寫」,交給子行程的那份連移都不移。改用只能附加、不能覆寫的檔案代號,每次寫入由系統放在檔尾;開不成就照舊,不會擋住平倉。對帳器、券商登入那幾份 log 走同一個函式,一起修好。只影響記錄。測試 `tests/check_runtime_atomic_file.py`。
- **電腦版等 Hyperliquid 簽名、重試存檔的 30 秒間隔,電腦時間往回調也不會卡住(同稽核 P3-2;`hyperliquid_connect._local_status`、`_local_stored`)**:算出來是負的就當已經過了,馬上再試。測試 `tests/check_hl_query_weight.py` D。
- **平倉等 Hyperliquid 額度時按了啟動下單,就不再平(稽核 fix-028-hl-rate-shared-2026-12-23 P2-2,真錢;workspace `manager/flatten.py` `_resumed`)**:等過 429 之後,每次重試與每張單送出前都重看暫停檔(整台、這個帳戶、重開停止);不在了,這次平倉的其他部位與別家也不再送,各寫一列「沒有平倉：中途按了「啟動下單」。」並帶 `reason: "resumed"`(加開帳戶輪到之前就按了的那列同一句、同一欄;舊 api 不認得這欄就當一般失敗),帳本照留。等待的時間改用不受調時鐘影響的計時。測試 `tests/check_flatten_rate_limit.py`。同一次等待裡按了啟動又暫停也一樣停手:看的是 `state/audit.jsonl` 有沒有 `halt_cleared`,不只看檔案在不在;自動暫停或再按一次平倉重寫暫停檔不算(稽核 A-1)。
- **有人用 Hyperliquid 帳戶存進金庫就發 P1(spec hyperliquid-trading v13 §9;Wei 12-21 裁第一版要有)**:API 錢包不能提領,但私鑰外洩後可以簽存進金庫,效果接近提領。`account_reader` 每 5 分鐘讀一次帳本(`userNonFundingLedgerUpdates`),只認 `vaultDeposit`,第一次看到這個帳戶之後的才算;有就寫一則機器事件 `hl_vault_deposit`(`venue`、`usdc` 合計、`count`、`vault`、`tx`,這台有加開帳戶時帶 `account`)。只通知,不暫停。讀不到就下次從同一點接著讀,不漏。進度存在 `manager/hl_vault_watch.json`。**api 要先認得 `hl_vault_deposit` 才能發這版**:api 不認得的機器事件收下後直接丟掉。要 workspace lib 有 `account_hyperliquid.vault_deposits`,舊 lib 不讀。測試 `tests/check_hl_vault_watch.py`。查詢排在 `account.json` 等檔都寫完、回報送出之後,這一輪的時間用完就留到下一輪(稽核 B-1:Hyperliquid 不回應時不再拖住別家);一次只有一支在查(`state/hl_vault_watch.lock`)、先存進度再寫事件,同一筆不會說兩次(B-2、B-3)。
- **電腦版 Hyperliquid 金鑰存檔一直失敗時,每 30 秒才重試一次(原本 10 秒;稽核 fix-028-hl-query-cut-2026-12-23 P2-1)**:`_local_stored` 比照 `STATUS_EVERY_S`,間隔內不問 Hyperliquid,直接回原本那句「send stored again」,外殼不用改。`.env` 一直寫不進去時每分鐘權重 1,200 → 404,不再把同一個 IP 上正在交易的帳戶一起擋掉。第一次照做;失敗過的那次,寫得進去之後最多 30 秒綁好。測試 `tests/check_hl_query_weight.py` D。

## 1.1.205 — 2026-12-23

- **電腦版等用戶簽名時,每 30 秒才問一次 Hyperliquid(原本 10 秒)**:`hyperliquid_connect.STATUS_EVERY_S`。等待中每分鐘權重 360 → 120(官方每個 IP 每分鐘 1,200),簽完最多多等 20 秒。外殼照舊每 10 秒問 daemon,舊版外殼一樣生效。測試 `tests/check_hl_query_weight.py` D、`tests/check_hl_local.py` S。
- **雲端主機連接 Hyperliquid 時少查兩次 `userRole`(權重 320 → 200)**:剛產生的錢包不立刻去查(還不可能有人簽過);確認過之後 `commit` 不再自己重問一次,主地址用 `settle` 剛問到的。存檔前 `confirm_check` 重問的那三題(錢包、主地址、帳戶模式)照舊,對不上就不寫。測試 `tests/check_hl_query_weight.py` H。
- **Hyperliquid 讀帳,同一輪只問一次帳戶模式(每帳戶每分鐘權重 68 → 28)**:`account_reader.read_venue` 在 workspace lib 有 `one_read` 時包一層,權益、部位、現貨共用剛問到、已驗證的那個模式,出了這一輪就忘掉;問不到或沒開放的模式照舊報錯,不留。下單前的模式檢查(`_require_mode`)每次都重問。lib 還沒更新的機器照舊問三次。測試 `tests/check_hl_query_weight.py` R。
- **Hyperliquid 主網只開給 api 名單上的人(Wei 12-23)**:`hyperliquid_keygen` 多收選填的 `network`。主網沒對所有人開的時候(`verified_modes` 空),只有 api 帶 `network: "mainnet"` 才產生錢包,每次續期都要;沒帶照舊 `MODE_UNSUPPORTED`,workspace lib 還不認得這個做法回 `UPDATE_WORKSPACE`。有主網錢包(等簽名或已綁)的那台才開(`venue_traits.listed_modes`,只收 standard),解除連接就關回去;電腦版一律不開。測試網與主網不混:主機在另一個網路、或還留著另一個網路的錢包,回 `NETWORK_MISMATCH`、什麼都不產生;都清掉了再連,紀錄從頭開始。agent 不能讀寫 `credentials/hyperliquid_public.json`。名單外的機器行為不變。紀錄檔讀不懂或說不清(沒寫網路、欄位形狀不對)時,`.env` 還綁著 Hyperliquid 的那台照舊開著,沒綁的關著:關掉的話全部平倉會靜靜跳過它。跟 workspace VERSION 2026-12-23-c 一起出,api 先上。測試 `tests/check_hl_mainnet_list.py`(新)。

## 1.1.204 — 2026-12-23

- **Type A 對單純持有改比 Sharpe(Wei 12-23)**:跟基準比的那句不算在「挑 3–4 個數字」內;首開那輪的提示寫明單一標的看 Sharpe。句型與「輸」的定義在 workspace `references/lib.md`,聊天圖標題在 `lib/runner.py`,跟同一版 workspace 一起出。
- **平倉單結果還不明的標的,整台平倉不把它的帳本歸零(稽核 fix-028-close-followups-2026-12-23 P1-1,真錢;workspace `manager/flatten.py`)**:帳戶已空時整個帳本歸零,之後查到那筆成交又扣一次,帳本變反向:啟動下單後送出一張只減倉買單,會平到用戶自己的空單;策略要放空時則不送。現在那個標的留著等結果。測試 `tests/check_flatten_parked_book.py`。
- **Hyperliquid 公開檔壞掉時重建,寫到一半失敗不再留下半份或多餘的備份**:`repair_public` 的備份改走 `atomic_file.replacing`,新檔寫不進去就把這次的備份拿掉。原檔本來就不會丟;原本磁碟滿時每一輪確認都多留一份。測試 `tests/check_hl_connect.py` P、`tests/check_runtime_atomic_file.py`。
- **「平倉後解除」剛平完就按整台「暫停並關閉部位」,不再等 300 秒後誤報解除失敗(稽核 ma-ui-026-2026-12-22 九-4)**:整台那支會把帶 `request_id` 的結果蓋掉。`manager/flatten.py` 改成把被蓋掉那份的結論放進新結果的 `prior`(只加不改),`unbind_after_close_tick` 兩份都說平了才解除,任一份失敗或結果不明就停住、金鑰不刪。舊的 `flatten.py` 沒有 `prior`,照舊。測試 `tests/check_close_then_unbind.py`、`tests/check_multi_account_listener.py` F2。
- **雲端 Windows:兩支平倉同時跑時各寫各的輸出檔(同稽核 九-5)**:一個帳戶的寫 `state/flatten.<帳戶 id>.log.out`／`.err`,`--venues` 的寫 `flatten.venues.log.*`,整台的照舊。原本共用一組,第二支可能起不來、回條卻是 `started`。還沒在 Windows 機上量過。測試 `tests/check_capital_flatten_identity.py`。
- **按平倉時一家交易所都沒讀到(例如 `.env` 讀不到)不再記成 `ok:true`(同稽核 九-3)**:單帳戶、多帳戶都記 `ok:false`、寫一筆 `order_errors`,暫停留著;沒有綁任何交易所的(沒有 `.env`、空的、只有 `OPENAI_API_KEY` 這類沒有成對的金鑰、只有永豐零股時期的舊金鑰)只記 `ok:false`,不寫錯誤(沒有部位可講);先前綁過、金鑰卻不見了的照寫(同稽核 十三-2)。測試 `tests/check_close_then_unbind.py`、`tests/check_multi_account_replay.py`。
- **沒上線的那條「把口數交給外部軟體下單」整段拿掉(Wei 12-22)**:指令、狀態檔欄位、暫停原因欄位與設定步驟都刪,守門只留兩條給還沒更新的 workspace:舊的送單 lib 照舊不准改(`agent_turn.FROZEN_CODE`)、舊的路徑檔照舊擋讀寫(壞掉會擋下所有台灣券商的單,連平倉也擋);機隊 workspace 都過 0.2.7 再拿掉。只有開過那條送單的電腦行為會變(券商單改由 Blave 直接送),其他人下單不變。跟同一版 workspace 一起出。
- **多帳戶:原本那個帳戶還在平倉時按整台「暫停並關閉部位」,其他帳戶也會平(稽核 ma-ui-026-2026-12-22 八-4,真錢)**:原本看到那個帳戶自己的 `state/flatten.lock` 就回 `already_running`、一個平倉都沒起,其他帳戶只暫停、部位留著。現在多帳戶只有整台那支(`flatten_all.lock`)在跑才回 `already_running`;正在平的那個帳戶由 `flatten.py --account` 自己的鎖擋下,不會平第二次。一個帳戶的機器不變。測試 `tests/check_multi_account_listener.py` C4–C6、K1,`tests/check_multi_account_replay.py`。
- **多帳戶:整台「暫停並關閉部位」一定輪得到每一個帳戶(稽核 ma-ui-026-2026-12-22 十三-1、十五,真錢;workspace `manager/`、`lib/guard.py`)**:沒有編號的帳戶共用 `state/flatten.lock`,原本同時起、搶輸的那家部位留著;永豐零股時期的舊金鑰也會來搶。現在休眠的金鑰不算帳戶,沒有編號的一家平完再平下一家(原本在交易的那家先),新增的帳戶照舊同時平。整台最長 540 秒,沒有編號的平分剩下的時間:到時間還沒結果、後面還有人等的那家停掉,換下一家。某個帳戶自己的平倉正在跑時先等它的結果,平掉的不寫錯誤、不再送單。主機重開後的一次性通行改成輪到時才給。第一家結果不明的單、還在送的單不算到第二家。對話裡叫的平倉,等別的對話只等一次。
- **平倉沒做成的帳戶一定有下單錯誤(同稽核 十五-2、十五-5)**:平到一半出例外、`.env` 不是 UTF-8 也有結果、有一列 `order_errors`;整台平完後,沒平成而這次沒有任何一列的帳戶補一列(兩支同時寫檔會互蓋),只補一列。測試 `tests/check_flatten_accounts_in_turn.py`、`tests/check_multi_account_replay.py`。
- **`close_then_unbind {account}` 上一次平倉結果不明時不再起第二次平倉(同稽核 八-5)**:回 `close_then_unbind=unconfirmed`,跟一個帳戶的機器一樣;之後按過「暫停並關閉部位」、那個帳戶的結果更新了就能再按。測試同檔 F2。
- **Hyperliquid 續期換下來的 API 錢包,解除之後也撤得掉(測試網走整套時發現)**:續期後舊的那把(`-a`)在 Hyperliquid 上仍有效到 180 天,解除時撤銷紀錄被新的那把(`-b`)蓋掉,產品裡再也撤不到。`hyperliquid_public.json` 的 `revocable[帳戶]` 外層照舊是最新那把,多一格 `older` 收之前的(同名同主地址只留最新;沒有名字或主地址的不收);`hyperliquid_keygen` 的 `purpose: "revoke"` 可帶 `agent_name` 指定撤哪一把,沒帶照舊撤最新的,正在用的照舊拒 `WALLET_IN_USE`。私鑰照舊刪掉。要先部署 api。測試 `tests/check_hl_connect.py` L。
- **Hyperliquid 撤銷再補兩種(稽核 hl-revoke-all-2026-12-22 P3-2、P3-4)**:同一個帳戶解除後換另一個主錢包重綁,舊主錢包底下同名的那把是另一個授權,api 有講誰簽、兩邊主地址都知道而且不同就撤得了(原本一律 `WALLET_IN_USE`);續期被另一個主錢包簽了而被拒的那把,主地址照 Hyperliquid 回的記,解除後也留得住。測試同檔 L。
- **整台啟動不解 Hyperliquid 錢包壞掉的帳戶(設計 ma-manage-design-review-2026-12-22 R7.6)**:`resume`／`resume_wait` 原本連 API 錢包已失效、存的是主錢包私鑰、不是這個帳戶授權的、明文私鑰的帳戶都解掉暫停;沒有單要送時,讀帳那支最久 30 分鐘才再停一次,中間畫面寫「運作中」,平倉與停損卻送不出去。現在這些帳戶的暫停留著,回覆結尾多 ` kept=<帳戶 id,…>`(只加不改)。判斷照頁面同一條:`account.json` 的 `api_wallet` 是那四種、或 `valid_until` 已過;沒有查到結果時,只有暫停原因是主錢包私鑰(`[hl_main_key]`)才留。讀不到、超過一天(讀帳沒在跑)都當沒查到,照舊解掉,讀帳下一輪問到壞的會再停。剛續期、讀帳還沒跑時照舊答案留著,跟頁面一致,讀帳跑完就能啟動。帳戶自己還沒掛暫停的(停單寫在整台 `state/HALT`,或上次查是好的、之後到期),多帳戶時在解掉 `state/HALT` 之前先替它掛上自己的(來源 `portfolio`、同一個標記、不寫 `USER_PAUSE`),一起列進 `kept`、不寫等訊號檔;寫不進去就拒絕這次啟動(`PAUSE_NOT_WRITTEN`),其他都不動。整台那顆暫停就是為了這個帳戶的錢包、同一個原因掛的(來源 `portfolio`、點名這個帳戶、同一個標記),當時已發過通知,接手的這顆帶 `told`、回報照帶,api 不再發第二則(舊 api 會多發一則);其餘是第一次講,照發。可能已成交的照舊一起恢復,用戶自己暫停的照舊留著,單一帳戶的啟動不變。測試 `tests/check_multi_account_listener.py` W。
- **預設帳戶名查表寫回 `venue_traits.get(venue_of(…))`,欄位說明補 `account_name`(稽核 int-026-extras M-1、P3-7)**:行為不變;lib 與 runtime 兩份同改。測試 `tests/check_account_venue_split.py`。
- **同一家沒取名的帳戶不再報成同一個名字(設計 ma-manage-design-review-2026-12-22 §3.7)**:回報的 `trade_accounts[].name` 原本沒名字就寫交易所名,兩個都叫「OKX」。改成有人用了就接「OKX 2」、最小沒用掉的數字(`portfolio_reporter.account_names`,同 `lib/accounts.accounts`)。存著的名字不動。給 agent 看的下單狀態句改叫人按「帳戶表那一列的「啟動下單」」(「啟動這個帳戶」那顆鈕已拿掉)。測試 `tests/check_tw_owner_bound.py` 8。
- **新增帳戶存金額可以選「等新訊號」(spec multi-account-manage-2026-12-21 §4.2)**:`amounts {allocations, wait_account: <id>}`——這個帳戶這次加上去的格子先寫進它自己的 `signal_gate.json`(baseline = 現在的訊號),再存金額;別的帳戶照常補齊。這個帳戶的對帳器還沒跑過時,有錢的格子全部等(什麼都還沒買);跑過的只等調高的,沒動、調低的照舊(調低的掛上閘就不會減碼)。閘寫不進去整筆不存(`SAVE_FAILED`);存檔失敗把閘放回去,除非新金額真的落地了;存檔後的清閘跳過這批。拒收、什麼都不寫:`NO_ACCOUNT`、`NOT_MULTI_ACCOUNT`、`WAIT_ACCOUNT_UNSUPPORTED`、`WAIT_TYPE_B`(Type B 可能自己下單,閘擋不到)、`NO_SIGNAL_YET: 「…」`(沒有 state.json,或重新加入、state 是離開前那份:下一次算出來會被當成新訊號直接買;要先以 0 存一次讓排程器算)。ack 多 `wait_account`、`waiting`。回報頂層多 `can_wait_account`(收帳戶指令、lib 有訊號閘才 true);舊 runtime 會把多的鍵忽略、照補齊,所以 api 先上、沒旗標就擋。外殼 `daemon.argsOk` 放行。測試 `tests/check_wait_account.py`、`tests/check_multi_account_replay.py` ⑬、`tests/check_shell_daemon.js`。閘寫入後讀回失敗(或三次都被蓋掉)會把閘還原,不留下「什麼都沒改」卻還在等的策略。
- **永豐開通最後一步失敗後不再卡死(spec sinopac-finish-stuck-and-tc-closed-2026-12-21 A1)**:電腦版 `sinopac_local {op: start}` 在上次 `worker.status` 是 failed 時不再因為下單程式在跑而回 `WORKER_RUNNING`(確認登入、模擬單、狀態 ok 時的 start 照擋);上一個 start 還在跑時回 `BUSY`。`run_finish`(電腦版、雲端同一支)只有讀到帳戶或登入停住才結束,普通讀帳失敗等到 300 秒期限。重按只等下一份快照,不登入、不多查永豐帳務。等待中解除綁定(`WANTED` 不在)立刻結束、回 `NOT_BOUND`、不把刪掉的狀態檔寫回來。測試 `tests/check_sinopac_local.py` 8e、8f,`tests/check_sinopac_query_budget.py` 6(真 worker 旁邊按十次,登入與查帳次數不變)。
- **永豐開通:最後一步失敗後下單程式自己連上,狀態跟著變 ok**:電腦版 supervisor 每 5 秒看一次,`worker` 是 failed+`WORKER_FAILED`、確認登入過了、快照在失敗之後讀到帳戶才寫 ok(`sinopac_connect.settle_failed_finish`;狀態檔不在不重建)。給換金鑰自動接回那條路:框關著,沒有人會按〔再試一次〕。只讀檔,不查永豐。測試 `tests/check_sinopac_local.py` 8f。
- **統一解除、換帳號時刪掉舊讀數(spec president-start-closed-window-2026-12-21 A 批;配合 blave-agent `lib/president_worker`)**:`drop_vault`、電腦版 `_local_cert` 換帳號(worker 停下之後、綁定成功才刪)、雲端 `_divert` 換帳號都刪 `state/president_account.json` 與 `state/president_probe.json`;同帳號重綁與綁定失敗不刪。新 lib 在收盤時段會把確認登入的讀數當第一份快照;照例先 promote 這版 runtime 再推 main,lib 先到也不會帶錯帳號(最後一步之前一定先有新帳號的確認登入,兩份帳號不同時 lib 只收確認登入那份)。測試 `tests/check_president_local.py` 3c、9,`tests/check_president_connect.py` 1、2。
- **統一開通:收盤時段最後一步不再等滿 4 分鐘(spec president-start-closed-window-2026-12-21 B、C 批;配合 blave-agent `lib/president_worker`、`lib/account_president`)**:沒有可沿用的讀數、下一次登入又等不到時,電腦版 `_local_start` 與雲端 `run_finish`(`--install` exit 4)立刻回新錯誤碼 `MARKET_CLOSED`,同時寫 `worker.retry_at`(下一次登入的 epoch 秒;其他失敗與重新開始都清成 null)。舊 lib 的快照沒有 `retry_at`、或 `login_retry`,照舊等到逾時回 `WORKER_FAILED`。多帳戶回報 `trade_accounts[].account` 多帶 `waiting`、`retry_at`、`ever_ok`(原樣取自 `account.json`,沒有是 null);api 原樣存,不用先上。
- **雲端卡住偵測接到每個交易所帳戶(原本只看原本帳戶,加開帳戶卡住沒人殺、一直 `alive: false`)**:`command_listener._hang_watch_round` 每個綁著的帳戶一個 `hang_watch.Watch`,看自己的進度檔、自己的 `reconciler.pid`、自己的 `hang_kills.json`;240 秒沒進度只殺那一支(還要在 `blave-agent-reconciler.service` 的 cgroup 裡、命令列是 `--account <id>`,新 `reconciler_presence.unit_runs_account`),由 `start_reconciler.sh` 那個帳戶自己的迴圈 10 秒後重起,別的帳戶不動。次數上限每個帳戶各算:一小時內第 3 次先掛那個帳戶的暫停(source `hang_watch`)再殺,第 4 次起不殺;多帳戶主機上原本帳戶第 3 次也只停它自己,不再掛整機 `state/HALT`。用戶自己的暫停(帳戶或整機)照原樣留著。單帳戶主機與電腦版不變,Windows 雲端照舊關著。測試 `tests/check_hang_watch_accounts.py`、`tests/check_start_reconciler_accounts.py` 13。單帳戶時就卡住、中途才加第二個帳戶的那一支命令列沒有 `--account`,算原本帳戶的、照殺(否則兩個帳戶都起不來)。
- **Hyperliquid 撤銷多收 `main_address`(稽核 hl-api-shell-026-b2 P2-3)**:多帳戶時從舊的簽章頁撤,要簽名的是錢包 Y,主機紀錄裡最後一筆卻是錢包 X,原本只拿 X 比,會放行撤掉 Y 正在用的那把。`hyperliquid_keygen` 的 `purpose: "revoke"` 可帶 `main_address`(要簽這次撤銷的主錢包公開地址),這台有同一個主錢包、同一個名字綁著或等簽名就回 `WALLET_IN_USE`。沒帶照舊;`bind` 帶了、或不是地址,回 `UNKNOWN`。這版以前的 runtime 收到這一欄會回 `UNKNOWN`,目前沒有已出貨的 runtime 有 `hyperliquid_keygen`。測試 `tests/check_hl_connect.py` Z。
- **解除 Hyperliquid 時私鑰沒刪成會照實說,之後補刪(稽核 hl-machine-026-b2 P3-3)**:解除當下公開紀錄、私鑰檔或 `.env` 讀不到,原本回覆像刪好了,私鑰還在主機上,也沒有人再刪。現在回覆結尾加 `; broker files left: hyperliquid_key`(單帳戶、多帳戶都有;留底檔或壞檔裡可能還有那把時也算),每 60 秒補刪一次,只刪那個帳戶的、而且 `.env` 沒指著的;等簽名的連接不動。補刪前先拿綁定清單(`manager/credentials.ui.json`)對 `.env`,清單上有的 `.env` 少了,就當成讀到寫一半,這輪一把都不刪(P3-5);`HYPERLIQUID…_SECRET_KEY` 那行的值不完整也一樣(P3-7)。中途重啟過的,啟動後第一次檢查把紀錄裡有、`.env` 和綁定清單都沒有的帳戶排進補刪(P3-6)。用戶按解除那次照舊把 `.env` 沒指著的全清。測試 `tests/check_hl_connect.py` V、Y,`tests/check_hl_local.py` Y。
- **Hyperliquid 簽好了但 `.env` 寫不進去:那把已授權的 API 錢包也能撤銷**:原本這條路不記 `revocable`,之後按撤銷會回 `NO_ACCOUNT`,鏈上那把沒人記得。現在跟其他被拒的一樣記。取代模擬時碰到這種情況,模擬帳戶、金額與路由都還在,按一次〔啟動下單〕就回到模擬。測試 `tests/check_hl_connect.py` C、M。
- **Hyperliquid 續期後,帳戶列馬上照新的 API 錢包寫(稽核 hl-web-026)**:`account_reader` 每 30 分鐘問一次錢包狀態,原本只照帳戶 id 記,續期成功後最多 30 分鐘還寫「已失效」或舊到期日。現在連 API 錢包的公開地址一起記,不同就在下一次讀帳重問;問不到回 `unknown`,不沿用舊的。地址只記在 `manager/hl_wallet_check.json`,不進回報。測試 `tests/check_hl_wallet_check.py` ①。
- **存的是 Hyperliquid 主錢包私鑰:「平倉後解除」先回 `close_then_unbind=unsupported`(Wei 12-22 裁改叫人換錢包)**:這把私鑰、以及明文存的私鑰都不會拿來簽單,平倉一定送不出去;原本會先整台暫停、起平倉、再停在失敗。現在什麼都不動;網頁與電腦版收到這個代碼,都停在同一個帳戶「不能平倉」的框,只給不平倉的解除。解除後私鑰不留在任何檔,也沒有要撤銷的錢包。暫停原因 `MAIN_KEY_MSG` 與給 AI 看的英文改成「換錢包」／Change Wallet(workspace `lib/`)。測試 `tests/check_hl_connect.py` X、`tests/check_hl_sign.py` ⑧。
- **雲端只綁模擬帳戶、不在名單的人可以直接連 Hyperliquid,取代模擬(Wei 12-22)**:`CAN_ADD_IGNORES = {"paper"}`。確定接上、寫 `.env` 那一刻才換:沒簽、過期、被拒,模擬帳戶照常下單;`.env` 寫不進去時模擬帳戶還在,但寫之前掛的整台暫停會留著(同換交易所)。換掉走原本換交易所那條(整台暫停、模擬的路由清空),結果是一個帳戶 `hyperliquid`,不是 `hyperliquid__a2`。名單內的照舊加在模擬旁邊。Windows 雲端、電腦版、已經有多帳戶設定的主機照舊回 `SINGLE_ONLY`。api `other_account` 與電腦版 `HL_PAPER_BLOCKS` 要同批改,電腦版只開雲端視角。測試 `tests/check_hl_connect.py` M。
- **Hyperliquid 綁定前再判一次 `can_add`(稽核 hl-api-026 P2-4)**:名單外的人先開簽章頁、去綁別家、再回來簽,原本會變成兩個帳戶。`can_add` 現在存進等簽名那一列,寫 `.env` 前再判(雲端與電腦版),不行就回最後結果 `refused`／`SINGLE_ONLY`,別家不動、不暫停;已授權的那把記進 `revocable["new"]`,雲端照撤銷流程撤(電腦版照舊請用戶到 Hyperliquid 撤)。寫入那一刻才綁上別家的,也不會被換掉。`REFUSED_CODES` 加 `SINGLE_ONLY`(Windows 雲端原本只看到 `UNKNOWN`),api 的 `REFUSED_CODES` 要同批加。測試 `tests/check_hl_connect.py` W、`tests/check_hl_local.py` W。
- **Hyperliquid 撤銷:沒有撤銷紀錄時先看這台有沒有綁著的(稽核 hl-web-026 R3-1)**:`revoke_name` 原本先看紀錄,沒有就回 `NO_ACCOUNT`,頁面會帶人去 Hyperliquid 撤正在用的那把。現在只要這台有可能是那一把的(綁著、等簽名、主地址不明)就回 `WALLET_IN_USE`;確定都不是才回 `NO_ACCOUNT`。公開紀錄重建過、名字補不回來的帳戶解除時,`revocable` 記 `{name: null, main}`。測試 `tests/check_hl_connect.py` R、P。
- **Hyperliquid 私鑰檔內容壞掉時,續期或連接會先留底再產生新的(Wei 12-22)**:`hyperliquid_vault.json` 讀得到但不是 JSON 物件時,原本續期一直回 `UNKNOWN`。現在拿到鎖後重讀確認,改名成 `….corrupt-<UTC 時間>`(不蓋前一份,權限收成只有主機讀得到),再產生新的一把;檔裡其他帳戶的私鑰一樣用不了,各自續期。只由續期、連接觸發,背景與撤銷不動,讀不到也不動。留底檔在每個綁著的帳戶都有私鑰之後、或一個都沒綁時刪掉;最後一個帳戶解除時,沒留底的壞檔也刪。壞檔時解除一個帳戶,公開紀錄照樣拿掉它。測試 `tests/check_hl_connect.py` V。
- **Hyperliquid 公開紀錄檔內容壞掉時照 `.env` 重建(稽核 hl-machine-026 第四輪 P2)**:`hyperliquid_public.json` 讀得到但不是 JSON 物件時,所有 Hyperliquid 帳戶都簽不了單,不暫停、不通知,續期也救不了。現在 listener 每 60 秒看一次(電腦版 daemon 也起同一條執行緒),按續期、解除時也先看:壞檔原樣留在旁邊(`….corrupt-<UTC 時間>`,不蓋前一份),換成照 `.env` 重建的一份——每個綁著的帳戶一列、`network` 用這個行程的——私鑰還在的帳戶直接恢復,不用續期。讀不到(權限、佔用)、`.env` 讀不到都不動;拿到鎖後重讀一次才動。名字、到期日、短碼、`retired`、`revocable`、等簽名的補不回來。解除時順便清掉 `.env` 已經不認、紀錄裡也沒有的私鑰。測試 `tests/check_hl_connect.py` P、`tests/check_hl_local.py` P。
- **多帳戶主機解除一個 Hyperliquid 帳戶,私鑰真的清掉**:`command_listener._remove_account`(`credentials_remove {account}` 與平倉後解除)原本只清 `.env`,沒叫 `hyperliquid_connect.drop_account`,私鑰留在憑證庫、公開紀錄也還列著它。單帳戶那條本來就有清。測試 `tests/check_hl_connect.py` U。
- **Hyperliquid 電腦版重啟後的「綁好了」帶帳戶 id(稽核 hl-shell-026 P2-1)**:daemon 在寫好 `.env` 之後、回覆之前重啟,`hyperliquid_local {op: "status"}` 原本只回 `{"phase": "bound"}`,外殼會把帳戶猜成 `hyperliquid`、刪掉真正那個帳戶的私鑰。現在從 `hyperliquid_public.json` 補 `account`;紀錄沒有就不帶,不猜。`stored` 在寫入後才出錯的那條同樣改讀紀錄。測試 `tests/check_hl_local.py` R、T;私鑰不見時走續期會換上新的一把,`check_hl_local.py`、`check_hl_connect.py` G。
- **Hyperliquid 撤銷多一個代碼 `WALLET_IN_USE`(稽核 hl-web-026)**:要撤的名字跟正在用或等簽名的那把同名、或主地址不明分不出來時回它;`NO_ACCOUNT` 只剩「沒有東西要撤」。原本兩種都回 `NO_ACCOUNT`,頁面會叫人去 Hyperliquid 自己撤,可能撤到正在用的那把。api `KEYGEN_CODES` 要同批認得,不認得會變成 `UNKNOWN`。測試 `tests/check_hl_connect.py` R。
- **Hyperliquid 新增連接看 `can_add`(Wei 12-22:名單外的人只能有一個交易所帳戶,先解除原本那家;稽核 hl-machine-026 P2-3)**:`hyperliquid_keygen` 與電腦版 `hyperliquid_local {op: "keygen"}` 多收布林 `can_add`(名單在 api,機器不存)。新增(`account: "new"`)而且已經有綁著的帳戶時,不是 `true`(含沒帶)就在產生錢包前回 `SINGLE_ONLY`,雲端與電腦版一樣。**出貨順序:api 先上(`int/026-hl-api` 026adf6f 起每次排 keygen 都帶),再發這版 runtime**;反過來,名單內的人新增第二個帳戶會被拒。只綁模擬帳戶的雲端主機不擋,Hyperliquid 取代模擬(見上面那條);Windows 雲端與電腦版本機照擋。續期、第一次綁不受影響。電腦版外殼要同批帶 `can_add`(值來自 `account_status.can_add_local`)。測試 `tests/check_hl_connect.py` K、`tests/check_hl_local.py` L。
- **Hyperliquid 撤銷(稽核 hl-machine-026 P2-1、P2-2、P3)**:撤銷授權的有效期 15 分鐘 → 2 小時(簽章頁讓人簽到 25 分鐘,原本後 10 分鐘簽的一送出就過期;Hyperliquid 的真正下限待測試網量)。第一次連接被拒後的〔撤銷〕沒簽可以再按:產生撤銷地址時不再清 `revocable["new"]`,新增綁成才清。續期等簽名時解除綁定,記的是綁著的那把,不是還沒簽的那把。測試 `tests/check_hl_connect.py` C、R、U。
- **Hyperliquid 先連接、後撤銷不再註銷新的那把(稽核 hl-api-026 P2-1)**:解除後重新連接,新的暫存掛在帳戶 `new` 底下、名字多半跟舊的一樣;`revoke_name` 原本只看同一個帳戶 id 的暫存,照樣放行,兩頁都簽就把剛綁好的註銷。現在 `new` 底下有同名暫存也拒(`NO_ACCOUNT`)。機器上還有別家時,新的那把會變成另一個帳戶(`hyperliquid__aN`),所以 `hyperliquid_public.json` 的 `revocable` 改存 `{帳戶: {name, main}}`:別的帳戶(已綁或暫存)同名、同主地址就拒;主地址不同照放(第一次綁都叫 `-a`);任一邊主地址不明就拒,原因寫在 ack 的句子。舊格式(只有名字)讀得進來,當主地址不明。測試 `tests/check_hl_connect.py` C、R、U。
- **Hyperliquid 合到 1.1.201 之後的補齊(0.2.7)**:`hl_addresses.local` 改照時間送(keys、pending、retired 依序,各自舊的在前),最多 64 筆(= api `LOCAL_MAX`),超過時丟最舊的 retired;原本照地址排序,api 從頭端丟會丟錯,也不會丟到暫存中那把。daemon 啟動清殘留 sealed ack 改用 `atomic_file.load_json`(Windows 換檔瞬間重試)。`_VENUE_NAMES` 加 Hyperliquid(存金額的拒收句原本印小寫 id)。`venue_traits.py`(與 lib 逐字同)hyperliquid 列加 `native_kline: "fetch_hyperliquid_kline"`(spec §8 漏的:用 Hyperliquid 自己 K 線的策略原本仍拿去跟 Binance 比價、比名字);runtime 本身不讀這一格。測試 `tests/check_hl_connect.py` A、`check_order_hyperliquid.py`、`check_local_accounts_add.py` B/C、`check_multi_account_listener.py` I3、`check_reconciler_idle_gate.py`。
- **Hyperliquid 連接稽核 hl-v-vk 修正(V 批)**:〔撤銷〕用「要撤的那把」的名字——最後一把被拒或逾時的暫存、或解除綁定／續期換掉的那把(`hyperliquid_public.json` 新增 `revocable {帳戶: 名字}`)——跟現在綁著那把同名就拒,沒有可撤的也拒(`NO_ACCOUNT`),不再拿正在用的名字授權隨機地址;`account: "new"` 也收撤銷;電腦版一律 `REVOKE_ON_DESKTOP`(VK-1)。30 到 35 分鐘之間問不到 Hyperliquid、或已授權但這次提交沒完成,都留到下一輪,只有 Hyperliquid 回答「沒授權」才在 30 分鐘丟;電腦版 status 同規則,`stored` 超過 35 分鐘回 expired、不提交(VK-2、N5)。daemon 記錄指令結果時把封裝的私鑰換成 `<sealed>`;帶封裝私鑰的 ack 是 app 唯一拿得到它的地方,保留但 60 秒後刪(`SEALED_ACK_KEEP_S`,原本留 24 小時)(VK-3)。listener 自己問 `userRole` 前比對公開檔的 `network`,跟這個行程的網路不同就不問(VK-4)。解除綁定、被擠掉時刪憑證庫那一步包 try,失敗只記 log、後面步驟照做。keygen 子程序寫完憑證庫、公開檔卻寫不成時,把剛寫的私鑰收回;確認執行緒每輪清掉沒有公開列的暫存私鑰。最後結果代碼多 `NO_ACCOUNT`。複稽 P3:撤銷也不收這個帳戶暫存中同名的那把;`revocable["new"]` 撤過、或加開帳戶綁成之後清掉;daemon 啟動時刪掉上次留下、帶封裝私鑰的 ack。
- **Hyperliquid 電腦版連接 `hyperliquid_local`(spec hyperliquid-trading v13 §3.7、§3.8 電腦版、§26.2 f;V 批)**:只有 app 主行程送得了(`local_daemon.LOCAL_ONLY`,不在 api 的清單;`team_host.LOCK_POLICY` lock)。`{op: "keygen", account, purpose}`:鎖著(`verified_modes` 空或不在 `LOCAL_OPEN_VENUES`)回 `MODE_UNSUPPORTED`、daemon 沒有秘密可封裝回 `SEAL_UNAVAILABLE`、其餘拒收同雲端;子程序抽私鑰經 pipe 交回 daemon,只留在記憶體(電腦版沒有憑證庫檔),公開檔記暫存列、短碼、網路;ack 同雲端第一次回報的形狀。`{op: "status", agent_address}`:距上次查 ≥10 秒才問 `userRole`;授權且確認子程序通過 ⇒ `{phase: "store", sealed}`(私鑰用 daemon 秘密導出的 `blave-hl-seal-v1` 金鑰 AES-GCM 封裝,別家的封包打不開),這時還沒寫 `.env`;續期換了主地址 `MAIN_CHANGED`;逾時 `expired`。`{op: "stored", agent_address}`:app 存好之後才走 `_cmd_credentials` 同一條提交(`_hl_commit`),鑰匙在記憶體裡轉正式,重起那個帳戶的對帳器(`AccountSupervisors.respawn_when_idle(account=)`)。`{op: "secrets", sealed: [...]}`:daemon 重啟後 app 補交,`.env` 標記不是那把、或地址對不上就拒那一包。`secret_line_all` 帶 `hyperliquid` 格;多帳戶時 `owner_secret_line` 只給 Hyperliquid 帳戶自己那把;電腦版「暫停並關閉部位」的 flatten 帶 `BLAVE_HL_STDIN=1` 與同一行。daemon 在 Hyperliquid 開了(`verified_modes`)才把 `HYPERLIQUID` 加進 `LOCAL_OPEN_VENUES`。雲端 confirm 執行緒在電腦版不動作(電腦版只照 app 的 status 確認、等 stored 才提交)。外殼那半是 E 批。測試 `tests/check_hl_local.py`(新)。
- **Hyperliquid 連接:主機產生 API 錢包、確認後綁定(spec hyperliquid-trading v13 §3.7–§3.9、§26.2 b、c、e;V 批 keygen 那半)**:新模組 `hyperliquid_connect`。`hyperliquid_keygen {account, pending_id, purpose, issued_at}`(只由 api 的 connect 入口排,不進 api 白名單;`dispatch` 把指令 id 交給它):產生私鑰之前先擋 `EXPIRED`(`issued_at` 跟本機時鐘差超過 90 秒,或不比這個帳戶暫存的新)、`NO_ACCOUNT`、`MODE_UNSUPPORTED`(這台的 Hyperliquid 還鎖著,`verified_modes` 空;Wei 12-21)、`SINGLE_ONLY`／`ACCOUNT_LIMIT`／加開帳戶的其他拒收、`UPDATE_WORKSPACE`(workspace `hl_sign` 讀不了憑證庫或沒有 `confirm_check`);通過才由 `python -I` 子程序抽私鑰、自己拿 `.env.lock` 寫進 `credentials/hyperliquid_vault.json` 的 `pending`(0600／Windows ACL),只印地址;ack `{"phase": "pending", pending_id, account, agent_address, agent_name, valid_until, expires_in, network, short}`。公開資料(短碼、產生鑰匙的網路 `network`(workspace `hl_sign.check_network` 讀它)、`retired`、各把的帳戶／主地址／名字／到期、暫存列與 keygen 的指令 id)放旁邊的 `hyperliquid_public.json`,不含私鑰。名字 `blave-<短碼>-a|b`,續期換另一個字母;`valid_until` 180 天。`purpose: revoke` 產生地址後丟掉私鑰、地址記進 `retired`。確認:`hl-connect` 執行緒在 listener 啟動時(重啟續接)、每 60 秒、收到 `hyperliquid_confirm_now {pending_id, wallet?}` 時逐把查 `userRole`;回 agent 就提交,`data.user` 是主地址(不收呼叫端給的);`wallet` 對不上 ⇒ `WALLET_MISMATCH`、續期換了主地址 ⇒ `MAIN_CHANGED`;提交被確定的拒收擋下(`SAME_ACCOUNT`、模式等)才丟暫存,問不到 Hyperliquid、確認子程序沒回、`.env` 讀不到這類留到下一輪再試;鑰匙已轉正式但 `.env` 沒寫成就把那把收回;丟掉的地址都記進 `retired`;30 分鐘還沒授權丟掉;超過 35 分鐘即使已授權也不提交;換掉舊暫存前最後查一次。最後結果用同一個 keygen 指令 id 再送一次 ack(`phase bound|refused|expired`)。提交走 `_cmd_credentials`／`_cmd_account_credentials` 同一條路(新增 keyword-only `_hl_commit`,只收暫存區那把的 `vault:` 標記、不走 `_hyperliquid_bind_check` 的明文那條,改在子程序跑 lib `account_hyperliquid.confirm_check`),暫存轉正式(`promote`)放在最後一道拒收之後、寫 `.env` 之前、同一把鎖;寫完再刪同一主地址／帳戶的舊鍵(進 `retired`)。兩個公開入口收到任何 `HYPERLIQUID_*`(不分大小寫、含 `HYPERLIQUID__A<n>_*`)一律拒 `USE_CONNECT_FLOW`,`.env` 不動。解除綁定、被別家擠掉時那把鍵從憑證庫刪掉。`team_host.LOCK_POLICY`:`hyperliquid_keygen` lock、`hyperliquid_confirm_now` free。portfolio 回報新加頂層 `hl_addresses {network, short, accounts, local}`(機器上沒有 Hyperliquid 就不帶)。**api 要先上**(認 keygen 的兩次 ack 與 `hl_addresses`)。`verified_modes` 仍空時確認一律 `MODE_UNSUPPORTED`。測試 `tests/check_hl_connect.py`(新)、`check_hl_bind_check.py` C 段改成拒收與確認案例、`check_multi_account_listener.py` I3–I5 改走提交那條。
- **Hyperliquid 下單 lib 的 runtime 列舉(spec hyperliquid-trading v13 §26.1 D;程式在 D 批 `feat/hl-d`,這行由 V 補,跟 D 的 runtime 改動同一次出貨)**:`secret_code.SECRET_CODE_FILES` 加 `lib/order_hyperliquid.py`(agent 不能新寫或覆寫它);`turn_stop.MONEY_ARGV` 的 `order_*` 正則認 `order_hyperliquid`(回合停止時當成動錢的行程);`venue_traits.py`(與 lib 逐字同)hyperliquid 列 `instrument_class` 維持 `None`,新增 `binance_price_band: 0.05`(進場時 mark 跟 Binance 差超過 5% 拒下,`lib.venue_wiring.instrument_gate` 讀;名稱比對改成不看 `instrument_class` 也會跑)與 `leg_fields: ("builder_fee",)`(`lib/portfolio` 把 builder 費抄進 `orders.jsonl` 那一腿);runtime 本身不讀這三格。`verified_modes` 仍是空的,鎖著。
- **Hyperliquid 測試網開關帶進子程序(spec hyperliquid-trading v13 §26.2 a;V 批)**:workspace `lib/hl_sign.IS_MAINNET`(行程環境 `BLAVE_HL_TESTNET=1` 才是測試網,只認 `"1"`)是唯一的網路開關,`lib/account_hyperliquid` 改讀它(`INFO_URL` 不再寫死主網)。runtime 起 workspace 子程序的 env 都把這個變數照原樣帶過去:`_strategy_subprocess_env`(Linux allowlist、Windows denylist)、`_local_child_env`(`_LOCAL_ENV_PASS`)、雲端 `_launch_flatten` 的 denylist、`report_runner._subprocess_env` 與它那份 `_LOCAL_ENV_PASS` 副本、agent 回合報告工具(build／publish)的 `agent_turn._SCHED_TOOL_ENV_PASS`;沒設就什麼都不帶(正式機不設,行為不變)。**測試機只要設一處**:雲端每個會碰 Hyperliquid 的服務都各自起、都讀 `EnvironmentFile=-/opt/blave-agent/config/agent.env`(api `blave_agent/systemd/`,12-21 讀 origin/main):`blave-agent-web.service`(web_bridge → command_listener、agent 回合)、`blave-agent-account.service`(讀帳,timer 60 秒＋`.env` path 觸發,oneshot、in-process 讀 lib)、`blave-agent-portfolio.service`、`blave-agent-reconciler.service`(reconciler_supervisor exec `start_reconciler.sh`)、`blave-agent-strategies.service`、`blave-agent-reports.service`、`blave-agent-telegram.service`;watchdog 不讀它、也不碰 Hyperliquid。所以 `BLAVE_HL_TESTNET=1` 寫進 `/opt/blave-agent/config/agent.env`、重啟這幾個服務即可;不要只寫進單一 unit 的 override。**Windows 雲端測試機**(uid 1 是 Windows)沒有 `agent.env`:listener、對帳器是 NSSM 服務,讀帳、portfolio、strategies、reports 等是排程工作(`jobs.json` `windows_tasks`),兩者都只在行程啟動時讀機器層級的環境變數;設法是以系統管理員設機器層級變數(`[Environment]::SetEnvironmentVariable("BLAVE_HL_TESTNET","1","Machine")`,或 `setx BLAVE_HL_TESTNET 1 /M`),然後**重開機**——Task Scheduler 服務快取環境變數,只重啟 NSSM 服務的話排程工作仍是舊環境,讀帳會落到主網(會被 `check_network` 擋下、不問)。漏設的擋法:workspace `lib/hl_sign.check_network` 比對 `credentials/hyperliquid_public.json` 的 `network`(connect 流程產生鑰匙時寫),行程的網路跟它不同就不問、不簽(`HlSignUnverified`,不停單),讀帳也一樣不讀;測試網機器上 `venue_traits.verified_modes("hyperliquid")` 是 standard＋unified(Wei 12-21;開關在 import 時讀一次,`account_hyperliquid` 另外只在 `IS_MAINNET` 為假時才用它,稽核 hl-v-vk V2-1),主網照列上的值、仍是空的。讀帳的 `hl_sign.key_present` 不再用私鑰推地址:只看憑證庫有沒有那個地址的項目、私鑰欄位的形狀,以及 `hyperliquid_public.json` 有沒有列這個地址(Wei 12-21,SC-5);公開檔不存在也回 None(讀帳不停),不回 False(複稽 R-2)。主地址在 Hyperliquid 回 `missing`(沒有帳戶)時,綁定與確認回 `NO_ACCOUNT`、不再歸成 `NOT_MAIN_ACCOUNT`(`_HL_BIND_CODES` 同步)。測試 `tests/check_hl_contract.py`(新)。
- **Hyperliquid 憑證庫讀帳與拒簽(spec hyperliquid-trading v12 §3.5、§3.7;V 批,workspace `lib/hl_sign` 同批)**:`account_reader` 的 API 錢包檢查多一個結果 `plain`(`.env` 的 `HYPERLIQUID_SECRET_KEY` 是私鑰本身、不是憑證庫標記 `vault:0x…`)⇒ 拉那個帳戶的暫停,reason 尾端 `[hl_key_plain]`(api `notify.py` 同批認這個標記,api 先上);讀帳改用 `lib.hl_sign.wallet_check`,只問標記地址的 `userRole`、不讀私鑰。`local_daemon._take_president_line` 把同一行的 `hyperliquid` 那一格交給 `lib.hl_sign.use_local_secrets`(電腦版私鑰只在 daemon 記憶體;送那一格的 `hyperliquid_local` 等 keygen 批)。測試 `tests/check_hl_wallet_check.py`、`check_hl_bind_check.py`、`check_hl_sign.py` ⑧、`check_release_self_ordering_halt.py` W。
- **agent 工具層擋讀 Hyperliquid 憑證庫(spec hyperliquid-trading v12 §3.7;V 批)**:`agent_turn.CRED_BASH_DENY_RE` 認 `hyperliquid_vault.json`(大小寫、暫存檔、cd 進去不帶路徑都擋),`CRED_BASH_DENY_REASON` 加「Hyperliquid 的 API 錢包私鑰」。Read／Edit 本來就靠 `CREDENTIAL_SECRET_GLOBS` 的 `*vault*` 涵蓋。仍是減速帶:拆字與 8.3 短檔名照實列進 `KNOWN_GAPS`。測試 `tests/check_cred_guard.py`。
- **Hyperliquid API 錢包每 30 分鐘檢查(spec hyperliquid-trading v9 §3.5、§9;Wei 12-14 裁:多帳戶下只停那個帳戶、P1,同台其他帳戶照跑)**:`account_reader` 讀到 Hyperliquid 帳戶(原本那個與 `hyperliquid__aN`)時,每 30 分鐘問一次 `lib.account_hyperliquid.api_wallet_status`(各帳戶用自己的金鑰),結果放進該帳戶項目的 `api_wallet {agent_check, valid_until, checked_at}`、記在 `manager/hl_wallet_check.json`(機器上沒有 Hyperliquid 就不寫)。`gone`／`main_key`／`foreign` ⇒ 拉那個帳戶的暫停(多帳戶機器 `state/accounts/<id>/HALT`,單帳戶機器 `state/HALT`;source `portfolio`,reason 帶 `[hl_agent_gone]`／`[hl_main_key]`／`[hl_agent_foreign]`),已經有暫停就不動;問不到 ⇒ 什麼都不做、下一輪再問;拉暫停失敗時這次的結果也不記,下一輪再問再拉(複稽 W1)。鎖著(`verified_modes` 空)不讀也不問。子程序:`_account_child` 一律 `python -I` 起、先照絕對路徑跑 `lib/secret_imports` 裝 finder(綁定、帳號 id、帳本三支都經這裡;Hyperliquid C 稽核 M2)。綁定檢查另擋同名不同大小寫(M1)。測試 `tests/check_hl_wallet_check.py`(新)、`check_hl_bind_check` 補 M1／M2／每個拒收碼。
- **Hyperliquid 綁定檢查本體(spec hyperliquid-trading v9 §3.2、§16 C)**:`_hyperliquid_bind_check` 換掉空殼,兩個呼叫點都接上——`_cmd_credentials`(原本那個帳戶;寫入的 id 有 `HYPERLIQUID` 開頭就跑,大小寫、帶帳戶前綴的名字都算)與 `_cmd_account_credentials`(加開帳戶)。在工作區直譯器的子程序裡跑 `lib.account_hyperliquid.bind_check`(只把 Hyperliquid 那兩格走 stdin 傳過去),每種模式都跑、寫檔前;拒收碼 `INCOMPLETE_PAIR`／`BAD_FORMAT`／`MAIN_KEY`／`AGENT_MISSING`／`AGENT_FOREIGN`／`NOT_MAIN_ACCOUNT`／`MODE_UNSUPPORTED`／`UNKNOWN`,子程序起不來、回應讀不懂一律 `UNKNOWN` 拒收,`.env`、manifest、`accounts.json` 不變。workspace lib 還沒有 `account_hyperliquid.py` 時 import 失敗 ⇒ 拒收(這版 runtime 先出也綁不進 Hyperliquid)。`SECRET_CODE_FILES` 加 `lib/hl_sign.py`、`lib/account_hyperliquid.py`(spec §11 S1;子程序是 inline 字串,`hl_sign` 經 `account_*` 家族進 graph)。`venue_traits.py`(與 lib 逐字同)加 hyperliquid 列,`verified_modes` 先出空的 `()`:鎖著,任何表面不露、綁定一律拒收(格式、金鑰都對的那一對回 `MODE_UNSUPPORTED`,判斷前會先問三次 Hyperliquid 的 /info;spec §14 開關;`check_venue_ccy` 也因此不要求電腦版幣別表有它)。測試 `tests/check_hl_bind_check.py`(新);`check_multi_account_listener` I3–I4 改成在那兩條把綁定檢查換成放行(它們測的是帳戶規則)。
- **群益(雲端)、永豐的開通狀態也帶 `worker.ok_at`(統一早就有)**:最後一步通過那一刻的 epoch 秒,之後失敗不清、再通過才更新;永豐換憑證整段重來會清掉。`capital_connect.run_finish`、`sinopac_connect.run_finish` 與 `settle_failed_finish` 三處。頁面用它算「連接中」的起點,沒帶就照舊用 `worker.at`,所以不用配合出貨順序。測試 `tests/check_capital_connect.py` 6、`tests/check_sinopac_local.py` 8e、8f。
- **沒取名的群益帳戶預設叫「群益期貨」(原本「群益」),跟頁面的交易所名同字(稽核 int-026-extras P3-2)**:`venue_traits.py`(與 lib 逐字同)群益列多 `account_name`,`portfolio_reporter.account_names` 先讀它;`label`(句子裡用的短名)不動,已經存下來的名字不動。永豐期貨、統一期貨本來就同字。測試 `tests/check_tw_owner_bound.py` 8。

## 1.1.203 — 2026-12-22

- **CTPro 新路徑三家全開(Wei 12-22 開永豐;取代 1.1.201「只給群益、統一」那條)**:`ctpro_local.OPEN` 加回永豐(= lib `ctpro_route.OPEN`、外殼 `CTPRO_BROKERS`),`folder` 對永豐不再回 `NOT_OPEN`。`NOT_OPEN` 代碼與閘留著,之後要拿掉一家只改三處 `OPEN`／`CTPRO_BROKERS`。測試 `tests/check_ctpro_local.py` 2、`tests/check_ctpro_book.py` Q32b。
- **CTPro 改回直接送單:帳上有口數就要勾(配合 lib `ctpro_route`)**:改回直接送單,只要帳上還有口數就回 `CONFIRM_OFF`(原本只有還沒平掉的出場;`exits` 仍只列那些,只是抱著時是空的)。runtime 只改註解。測試 `tests/check_ctpro_local.py` 4。
- **CTPro 設定:CTPro 裡沒有要交的商品就不開(spec ctpro-guide-review-2026-12-22 §6;配合 lib `ctpro_route`)**:`ctpro_local {op: start}` 多一個結果代碼 `PRODUCT`(`LIB_CODES`),帶 `prods`(只收 TXF／MXF／TMF),路徑不開;外殼停在第 3 步講是哪個商品。舊 lib 不回這個代碼。要跟外殼、lib 同一版出:舊 runtime 收到會當 `FAILED`。測試 `tests/check_ctpro_local.py` 4、6。
- **CTPro 改回直接送單:還沒平掉的出場要用戶勾過才改(稽核 ctpro-shared-reads-2026-12-22 P2-2;配合 lib `ctpro_route`)**:`ctpro_local {op: back}` 遇到 CTPro 還沒平掉的出場回新代碼 `CONFIRM_OFF`(`LIB_CODES`),結果帶 `exits`(商品),路徑不動;外殼帶 `ctpro_off: true`(只收 `true`、只有 back 收)再送一次才改回。改回那一次在路徑檔記 `off_at: {券商: 時間}`,lib 的直接平倉等這之後才開始的讀數。舊 lib 不看第三個字、舊路徑檔沒有 `off_at`,都照舊。測試 `tests/check_ctpro_local.py` 5、6。

## 1.1.202 — 2026-12-22

- **加開的台灣券商帳戶被回報成沒綁、多一列幽靈帳戶(12-22 量到,uid 29026)**:永豐／群益／統一的金鑰名稱固定,`portfolio_reporter.account_ids` 直接拿 `.env` 的光 id 當帳戶,`trade_accounts` 變成 `sinopac`(bound true、沒心跳)加 `sinopac__a5`(bound false,頁面寫「連接失敗」)。改照 `accounts.json` 對到擁有它的帳戶(`_key_owner`,同 lib `owner_of` 與 `_account_rows`);手寫的 `SINOPAC__A3_*` 與零股時代留下的永豐金鑰(dormant)不再列成帳戶。只動回報,不動下單;單帳戶主機的回報不變。測試 `tests/check_tw_owner_bound.py`。

## 1.1.201 — 2026-12-22

- **`portfolio_reporter` 回報永豐每日查帳次數**:`sinopac_connect.queries` 帶 `state/sinopac_query_count.json` 最近兩個台北日的 `{margin, positions}`(worker 隨根 VERSION 2026-12-21-x 開始計數;營業員規定一天超過 1,000 次關 API)。api 原樣存進 `agent:portfolio`,不需改 api;檔案不在就不帶。
- **永豐實盤 K 棒改吃用戶自己永豐帳號的行情(spec sinopac-reduce-phase2 §2;配合 blave-agent `lib/sinopac_quote`)**:Linux 雲端的 live tick 子行程在永豐 worker 該跑時(`sinopac_service.wanted`)也帶 `BLAVE_TW_BROKER=sinopac`(新 `_sinopac_tw_flag`,只限 live;Linux 的台灣券商只有永豐;不 import workspace 的 `lib/venue_wiring`,沒綁的機器 runtime 照舊不載入任何下單模組),`lib/data` 才讀得到 worker 寫的 `state/sinopac_bars_TXF_1m.json`;舊 lib 的 `_tw_feed_file` 不認永豐、雲端閘門只放群益,所以 runtime 先發無害。凍結清單 `secret_code.SECRET_CODE_FILES` 加 `lib/sinopac_quote.py`。解綁永豐時連行情快照一起刪(`sinopac_service._drop_files`,電腦版與雲端共用);每日呼叫計數 `state/sinopac_quote_calls.json` 留著(帳號當天的次數,重綁不歸零)。測試 `tests/check_sinopac_quote.py` R 段。
- **CTPro 新路徑只給群益、統一(Wei 12-21:永豐等 T3、T5–T8、T13 測完)**:`ctpro_local.OPEN`(= lib `ctpro_route.OPEN`);`folder` 對永豐回 `NOT_OPEN`、不寫路徑檔;`LIB_CODES` 多 `NOT_OPEN`(lib 的 check／verify 也回它),外殼照代碼講 `ctp.notOpen`。已經開著的永豐路徑照舊能 back、close。測試 `tests/check_ctpro_local.py` 2、`tests/check_ctpro_book.py` Q33b。
- **電腦版多帳戶「啟動這個帳戶」補起對帳器只起那一支(F 第六刀)**:`restart_reconciler {account}`——多帳戶的電腦版只起這個帳戶的對帳器,別的被擋下或沒在跑的帳戶不動(原本外殼補送整機 `{}`,會把沒列在框裡的帳戶一起拉起)。這個帳戶已經在跑不重起;起不來照整機那條回 `reconciler restarted; held: <id> <CODE>`。id 先驗形狀與這台有沒有這個帳戶;單帳戶(或雲端)只收這台唯一那個帳戶、照整機起。daemon 狀態多帶 `daemon.restart_account: true`,外殼看到才送帶帳戶的形狀(舊 runtime 照整機)。測試 `tests/check_local_accounts_add.py` RA 四條。
- **電腦版多帳戶整機啟動部分成功的 `held: <id> <CODE>`(稽核 desktop-ma-r2 R-P3-a)**:CODE 只收 `^[A-Z][A-Z0-9_]+$`(如 `CONTRACT_NEEDS_UPDATE`);起不來或停不掉那種沒有代碼的英文句一律回 `START_FAILED`,原句寫進 daemon log(帶帳戶 id)。外殼照代碼講句子,不再拿到一段英文。Linux 雲端不經這條。測試 `tests/check_local_accounts_add.py` R-P3-a 三條。

## 1.1.200 — 2026-12-21

- **新增交易所帳戶後不再先暫停(Wei 12-21,推翻 12-13 M5 的〔啟動這個帳戶〕)**:`_cmd_account_credentials` 新增帳戶不再掛 `account_added` 暫停,加完就是運作中;沒有 `allocations` 格子的帳戶不是任何策略的成員(`lib/portfolio.account_config`),設了金額才下單。舊版留下的 `account_added` 暫停在整台〔啟動下單〕/〔啟動,等新訊號〕時一起解掉(`_auto_paused` 看 USER_PAUSE 檔裡的 source;對帳器後來改寫過 HALT 的也解),用戶自己按的暫停(USER_PAUSE `web`,含疊在 `account_added` HALT 上的)與讀不到的照留。回報 `trade_accounts[].halt.user`/`user_paused` 對 `account_added` 那份不再說是用戶的。測試 `tests/check_multi_account_listener.py`(A、B2、B5、H1、I、L)、`tests/check_multi_account_replay.py` ⑫(剛加的帳戶沒存過金額、或格子是 0,帳上有用戶自己的部位:一張單都不送)。
- **新增帳戶到第一次心跳之間分得出來,新增後雲端看門狗馬上規劃(稽核 multi-account-manage-2026-12-21 B-4,擋 canary)**:`trade_accounts[]` 每列多 `starting`(布林):這個帳戶的對帳器從沒跳過心跳(`heartbeat_at` 照舊在、值 null)、綁著、自己沒暫停、整機沒 HALT、沒有重開停單(`reconciler.stopped`)、不在 `state/accounts_runtime_missing` 裡,而且新增不到 `HEARTBEAT_STALE_S` 300 秒(看 `accounts.json` 的 `created_at`)、有別的帳戶的對帳器在跳(＝看門狗在跑),才是 true;對帳器拿到鎖後馬上寫 progress,`heartbeat_at` 從那時起就有值,所以不另看行程(稽核 RT-4:原本看 `reconciler.pid` 那條幾乎走不到,Windows 上還會 `os.kill(pid, 0)`,整條拿掉);超過 300 秒還沒心跳就是 false,`heartbeat_at` null 加 `starting` false＝起不來,`heartbeat_at` 有值加 `alive` false＝心跳過期。`alive` 不變。回報頂層多 `can_add_unpaused: true`(這版起新增帳戶不暫停;沒有＝舊 runtime)。新增帳戶在金鑰落地後建 `state/accounts/<id>/`:沒有暫停之後這個資料夾不在,`_kick_reconciler(<id>)` 把它當成已刪的帳戶、不踢(b285e530 的回歸,`tests/check_local_accounts_add.py` B 抓到)。雲端新增帳戶後 touch `state/accounts_replan`,`manager/start_reconciler.sh`(workspace 那一半,同分支另一顆)看到就馬上規劃,新帳戶的對帳器幾秒內起來;舊 wrapper 不讀這個檔,照每 60 秒。電腦版照舊 `kick_plan`。測試 `tests/check_multi_account_listener.py` A1(kick、replan 檔)、H3(`starting` 的每個條件、`can_add_unpaused`、`heartbeat_at` 鍵在且 null)。

## 1.1.199 — 2026-12-21

- **多帳戶存金額不再拿原本帳戶的 0 判市場(Wei 12-21,uid 29026)**:`_cmd_amounts` 帶 allocations 時,策略在新增帳戶有格子(有錢,或 0 = 那個帳戶收斂到空手,Wei 12-21:binance__a3 30 改回 0 要存得進去),原本帳戶那條 0 路由不判市場規則;新增帳戶的 0 格在別處有錢時也不判(原本帳戶是永豐、只在 binance__a3 設金額的 BTCUSDT 策略,1.1.198 被 NOT_TXF 擋下);`exchanges` 照舊寫原本帳戶那家給對帳器。已存在原本帳戶那條路由上的成員在 0 也不判(稽核 runtime-1199 P3-4:網頁從 binance__a3 取消勾選只拿掉那一格,原本帶著 `sinopac: 0` 的列剩 `{sinopac: 0}`,這次與之後的存檔都要存得進去)。這次才以 0 加進原本帳戶、沒有新增帳戶格子的成員照舊判(停在永豐的 BTCUSDT／Type C 照擋);單帳戶與舊形狀不變。已知未處理(稽核 runtime-1199,不擋):P3-1 新增帳戶第一次存的 0 格不查交易所有無此標的、之後補錢也不查(單會被拒成 symbol_unavailable 交 tick 處理);P3-2 停放的美股策略存得進去、tick 仍報 UsStockNotHere(不下單);P3-3 原本帳戶是加密所、後加永豐帳戶停 0 的 BTCUSDT 仍 NOT_TXF,跟反向拓撲不對稱。測試 `tests/check_alloc_legacy_route.py`。

## 1.1.198 — 2026-12-20

- **金額格非有限值當 0**:`local_daemon._lib_float`(電腦版 `_funded_names`)把 inf、-inf、nan 當 0,跟 lib `accounts._float` 同規則(1.1.198 切分閘門 `check_local_strategy_kinds`「non-finite amounts are not funded」);`check_local_accounts_add` H 補一組非有限值兩邊都不算。
- **1.1.198 稽核 runtime-1198 修正**:`_ITER_PIN_RULE` 補兩個例外,逐條對應 AGENTS.md › Iteration Brakes 的 pin 那句(單純價格或 K 線不算;表單策略類型答「其他」不算;同時要調「幫我優化」「調好一點」就不 pin),測試讀並排的 AGENTS.md 逐條比(P1-1)。排隊重跑:每次掃描最多起一支、本行程還有重跑在跑就不起(S1);`strategy.py` realpath 出了 `strategies/` 就丟棄(S2);close-turn 逾時／失敗／印不出 JSON 時,從這一輪的 `iterate_pin_restore` 事件補排(`queue_pin_reruns_from_events`,`stats.json` 在就不排)(P3-1);排隊超過 120 秒沒人接的不再擋背景自動回測與下一次排隊(`strategy_reporter.rerun_queue_stale`)(P3-2)。`iterate_pin_missed` 那句在 Telegram 不提版本選單(`version_restore_note(menu=)`)(P3-3)。`iter_round`／`iter_done` 加選填 `strategy`(一輪兩支分得出;api 同步收);場已收掉時從 lib `last.round_log` 補送沒送過的輪,收尾 close-turn 之後再補一次(要 lib 在 `last` 留 `round_log`,舊 lib 沒有就照舊少那幾輪);分類器的 finish 規則移到 backtest 之後並抓策略名,heredoc 裡先回測再 finish 照舊是回測(P3-4)。
- **pin 住的迭代收場後背景重跑、下一輪提醒收得到、迭代進度 chunk(spec canary-1196 §1-C／§3-A／§3-C,稽核 canary-fix P1-1／P2-1)**:close-turn 的項目帶 `restored: n`(與 `name`)時,`iterate_turn_end` 呼叫 `queue_pin_rerun` 寫一份排隊中的 `versions/rerun.json`(`status: running`、`queued: "iterate_pin"`、沒有 pid),頁面立刻走 canon `strategy-versions.md` §5 的「重跑中」;`command_listener`(電腦版是 daemon 裡同一份)新執行緒每 5 秒 `_start_queued_reruns`:重驗 index 的 current 等於 n、檔案是 v<n> 的碼,符合才 `_start_rerun`(釘 v<n> 的 hash),只重跑、不再 restore;不符就刪掉那份紀錄(也推一次報告);啟動時的 `_resume_restore_watch` 跳過排隊中的;排隊超過 `RERUN_QUEUE_STALE_S`(120 秒)沒人接(listener 比回合舊),`strategy_reporter._read_rerun` 報成 failed／EXIT,頁面給「再跑一次」而不是永遠「重跑中」。舊 workspace 不印 `restored`,什麼都不做。`version_restore_note` 的 since 改成上一輪 **user 列**(`session_store.last_turn_at(sid, role="user")`),收場期間寫的事件(在 user 列與 assistant 列之間)不再被濾掉;先依 kind 過濾(不認得的丟掉)再切 3 筆;新 kind `iterate_pin_restore`(放回用戶規則那版、背景重跑)與 `iterate_pin_missed`(沒能放回、要先跟用戶講)各自一句,不借用版本選單還原那句。`_iterate_rule` 兩層加 pin 那半句,只在 workspace 的 `lib/iterate.py` 有 `def pin(` 時才掛。WebSink／LocalSink 在 Bash、TaskOutput 結果回來後與收尾(close-turn 之前)讀這一輪帳上各策略的 `iterate.json` `open.rounds`,新的一輪送 `iter_round {round 0–10, verdict baseline|kept|not_better|not_eligible|below_floor, note?}`(note 取 `versions/index.json` 該版 note,去 Cc／Cf、截 60 字;不帶分母);close-turn 之後每場送 `iter_done {stop, version?, pinned?}`。**api 要先上**(`iter_round`／`iter_done` 重組驗證、加進 `TURN_CHUNK_TYPES`),否則 `/report` 會把 note 原樣推進 SSE。分類器:`python3 -m lib.iterate finish X`、inline `from lib.iterate import finish … finish('x')`、`iterate.finish('x')` 歸 `validate`;inline 呼叫 `lib.strategy` 的 `write_guide('x', …)`／`version_changes('x')` 歸 `strategy_write`(沿用既有 kind,不進 `_KIND_SCAN`、串流的 kind_rank 不變)。`sched_pack.fetch_only` docstring 更正(聊天回合的 DeepSeek 有 WebSearch)。測試 `tests/check_iterate_runtime.py`、`tests/check_restore_command.py`、`tests/check_tool_kind.py`。
- **CTPro 暫停中的〔關閉部位〕用擁有者帳戶跑、帳戶規劃不猜 accounts.json(稽核 int025 P2-1／P3-2)**:`ctpro_local._run_close` 照 `_run_lib`,電腦版多帳戶時帶 `BLAVE_ACCOUNT=` 路由那家的 owner 起 `close_symbol`(認它自己的暫停、歸零它自己的帳本);owner 讀不出或不是帳戶 id 回 `REFUSED`(外殼關閉框已有的字樣)、不起;單帳戶照舊不帶。`local_daemon.local_plan` 先問 lib `accounts.check_listed`,`manager/accounts.json` 在但讀不到就 raise、沿用上一份規劃(檔案不存在照舊);舊 lib 沒這支照舊。daemon 起來後第一次規劃就讀不到時不再拿預設的單一對帳器計畫來跑:一支都不起,整機啟動回「no exchange account here can be started」,讀得到之後照常規劃(稽核 int025 P3-A)。測試 `tests/check_local_accounts_add.py`(_run_close 四條)、`tests/check_local_daemon_accounts.py`(local_plan 一條、第一次規劃讀不到三條)。
- **`ctpro_local.lib_ready` 判法收緊(稽核 ctpro-b R6-2)**:只認行首原樣 `B_READY = True`／`B_READY = False`,全檔只能一行、那一行是 True 才算;多行、docstring 裡一行、別的寫法都當沒好。外殼 `ctproLibReady` 同一判法。測試 `tests/check_ctpro_book.py` A6b、A7c,`tests/check_shell_ctpro.js` 0b。
- **CTPro 入口看 lib 的 `B_READY`(Wei 12-18,電腦版 0.2.4 帶三家開關出貨)**:`ctpro_local.local_info` 多帶 `lib_ready`,讀 workspace `lib/ctpro_route.py` 的 `B_READY = True/False` 那一行(不載入 lib);外殼只在它是 true 時出 CTPro 入口、主行程才收開新路徑。舊 runtime 沒這欄 = 外殼不出入口。測試 `tests/check_ctpro_book.py` A5–A8、`tests/check_shell_ctpro.js` 0b。
- **CTPro 設定拒絕同券商第二帳戶(Wei 12-18)**:`ctpro_local.LIB_CODES` 多一個 `MULTI_ACCOUNT`(lib `ctpro_route._setup_cli` 的 check／verify 在這台有同一家券商第二個帳戶、或從第二個帳戶的行程跑時回它),外殼設定框照代碼講原因(`ctp.multiAcct`)。舊 lib 不回這個代碼,行為不變。測試 `tests/check_ctpro_book.py` Q29–Q33。
- **CTPro 模式的帳戶部位顯示合併月份(CTPro B 批,Wei 12-18)**:`account_reader.read_venue` 在 `lib/ctpro_route.book_on(venue)` 為真時以 `get_positions(env, merge_months=True)` 讀,CTPro 提早換倉到的月份不再被日曆當成手動倉、兩個月份並存也不再讀失敗;舊 lib 沒有 `book_on` 或開關關著照舊(不帶這個參數)。測試 `tests/check_ctpro_book.py` A 段。
- **電腦版新增交易所帳戶 R2(spec desktop-multi-account-2026-12-17 §4.3;Linux 雲端只多一下帳戶 kick(新增後、帳戶平倉結束),Windows 雲端照舊 `SINGLE_ONLY`)**:`credentials {account}` 在電腦版要 daemon 掛上一個帳戶一支的 supervisor(`LOCAL_ACCOUNTS_READY`)而且握手成立(`AccountSupervisors.takes_accounts`＝`local_daemon.handshake`:`ACCOUNTS_CAPS` 加 workspace lib 檔與已載入模組兩者較低的 `ACCOUNTS_VERSION >= 2`,同規劃那一份)才開,否則照舊 `SINGLE_ONLY`;現行 lib 是 1,所以這批上線後電腦版照舊不能新增,等 L1 批。新增與換加開帳戶的金鑰,在改名成 `<VENUE>__A<n>_…` 之前、Binance 檢查與讀帳戶 id 之前,跑跟單帳戶綁定同一組 `_local_key_gates`(`LOCAL_OPEN_VENUES`、統一／群益 bind gate、讀一次淨值),再 `divert_credentials(local=True)`;Hyperliquid 的閘只有呼叫端每種模式都跑的 `_hyperliquid_bind_check`,`_local_key_gates` 不送它進 in-process 的 `get_equity`(hl-c-025 稽核 N2),開放時只放寬 `LOCAL_OPEN_VENUES`。`account_rename` 改進電腦版 `ALLOWED`。daemon 起來時寫 `state/runtime_caps.json`,回報的 `caps.accounts` 在電腦版照 host 的握手(`portfolio_reporter._accounts_platform` 經 `reconciler_presence.LOCAL_HOST` 問,不 import command_listener)。群益 `capital_local` bind、統一 `president_local` cert、永豐 `sinopac_local` bind 多收 `account`(`"new"` 或那家的帳戶 id,其他值 `BAD_ARGS`),經 `broker_store_args`/`broker_bind` 走新增帳戶那條(不擠掉別家、不拉整機 HALT、自己的暫停),ack 帶回帳戶 id;沒帶照舊。`_contracts_start_block(account)`:加密帳戶不擋,台指期帳戶看自己的金額格子與自己的暫停;電腦版多帳戶的整機啟動不再整台擋,交給每支 spawn 問自己的帳戶(被擋的台指期帳戶不起、其他照起;多帳戶的整機啟動不重起已經在跑的那支;部分成功回 ok,結果是 `reconciler restarted; held: <id> <CODE>`,全部被擋才回錯)。daemon `_funded_names` 改成 lib `accounts.funded` 的規則(複製一份、測試逐例對照,壞格子兩邊同一套)。三家券商的連接步驟帶 `{account:"new"}` 時,先跑 `broker_add_precheck`(`SINGLE_ONLY`／`ONE_PER_MACHINE`／`OS_UNSUPPORTED`／`ACCOUNT_LIMIT`)再停 worker、換憑證,被拒時原本那家的檔案不動。新增完成後也踢那個帳戶自己的對帳器並請 daemon 立刻規劃(延後的連接步驟 ack 時帳戶才存在);帳戶的平倉(`--account`)結束時也踢那個帳戶(原本那一下照舊)。CTPro 的 `ctpro_local._run_lib`(`lib.ctpro_route check` 等)在電腦版多帳戶時帶 `BLAVE_ACCOUNT=` 路由那家的 owner 起子行程,口數檢查讀那個帳戶的帳本;owner 讀不出回 `READ_FAILED`、不起;單帳戶照舊不帶(L1 批交接)。R1 複稽 N1:只有定時那次規劃會重設下一次定時(指令觸發的與整機啟動都不重設);N2:`account_absent` 也看整機的 `state/execution/hold`。測試 `tests/check_local_accounts_add.py`(新);`check_amounts_readers.py` 兩列理由改寫。 R2 稽核修正:Hyperliquid 原帳戶綁定在 `_cmd_credentials` 先放好 `_hyperliquid_bind_check` 呼叫點(同 hl-c-025 那一行,現在還是空殼);`_new_account_refusal` 自己用 `_account_rows()` 數台灣券商與模擬(lib 看不到群益、統一,spec §6.1),一台第二個回 `ONE_PER_MACHINE`;三家券商步驟帶帳戶 id 時先 `broker_account_check`(`ACCOUNT_MISMATCH`),統一的 `_local_cert` 在換憑證檔之前再判一次;平台閘移到「沒綁任何帳戶就照舊第一次綁定」之後(雲端同規則);加開帳戶的資料夾已刪時 kick 不再重建它;CTPro owner 不是帳戶 id 格式(含 None、空字串)回 `READ_FAILED`。
- **電腦版一個交易所帳戶一支對帳器 R1(spec desktop-multi-account-2026-12-17 §4.2;只動電腦版 daemon,Linux 雲端與 Windows 雲端行為不變)**:`local_daemon` 的包裝層收 `--run-reconciler <script> [--president-stdin] [--account <id>]`,其他形狀一律退 2(不再掉進 daemon 自己的啟動);`--account` 在第一次 import lib 之前設好 `BLAVE_ACCOUNT`。新類別 `AccountSupervisors`(`command_listener._LOCAL_HOST`／`reconciler_presence.LOCAL_HOST` 指它)每 60 秒、每個指令 ack 後、對帳器以 78 退出時重算規劃(`local_plan`,同雲端 `start_reconciler.sh` 的 `plan()`):單帳戶機器照舊一個不帶帳戶的 supervisor,argv、env、stdin 那行、鎖與 pid 檔逐位元組同現行(測試釘住);握手＝指令層 `ACCOUNTS_CAPS` 加 workspace lib `ACCOUNTS_VERSION >= 2`(本機門檻 2,雲端照舊 1),成立才一個帳戶一支(`--account <id>`,lib `unrunnable` 跳過、標記 `venue`);不成立只跑原本那個帳戶(帶 `--account <它的 id>`)、加開帳戶拉它自己的暫停、標記 `runtime`(內容變了才寫)。原本那個帳戶的鎖與 pid 照舊 `state/local_reconciler.*`,加開帳戶在 `state/local_reconcilers/<id>.*`(Windows 包裝層自己拿的鎖同規則)。78:單帳戶機器加了第二個帳戶時立刻重新規劃、原本那個帳戶帶 `--account` 重起,不算當機重啟、不發通知;同一份規劃下又 78 就照握手不成立處理。孤兒第四條:命令列的 `--account` 要對上那份 pid 檔(原本那個帳戶的:沒帶或裸 id;加開帳戶的:整個 token 等於它的 id),對不上不殺,POSIX 與 Windows 都套;啟動時掃原本那份加 `local_reconcilers/` 底下每一份。整機停止並行收所有帳戶(5 個帳戶在外殼 9 秒預算內);帳戶的刪除先停那一支、停不掉就不刪(只在電腦版);群益、統一的 stdin 那行只交給 owner 那個帳戶的對帳器,`on_secrets` 只重起 owner;hang watch 照帳戶讀戳記與紀錄,第三次只拉那個帳戶的暫停;規劃讀不到(含 `.env` 讀不到)沿用上一份;原本握手成立、連續 3 次定時規劃(60 秒一次,`ROLLBACK_MISSES`,同雲端;指令 ack 與 78 觸發的不算)不成立才改只跑原本那個帳戶;握手看 lib 檔與 daemon 已載入模組兩者較低的版號(電腦版只在 daemon 起來前拷 lib,兩者只在手改時不同);同一份規劃 10 分鐘內兩次 78 才算握手不成立;停一個不在規劃裡的裸 id 時,共用的 legacy 鎖被別的裸 id 拿著就不動它(只停命令列 `--account` 是它自己的),有名字的裸 id supervisor 只認沒帶或等於自己;沒有原本那個帳戶在規劃裡時 `daemon.reconciler` 是全部帳戶的合計;規劃一支都起不了時整機啟動回錯;多帳戶時換合約、HALT 下保留換月、各帳戶的 `freeze` 由台指期帳戶(券商與 paper)自己的對帳器回答,CTPro 設定看路由那家 owner 的暫停或閒置(`reconciler_presence.local_accounts_host`／`account_absent`,只在電腦版);`command_listener.LOCAL_ACCOUNTS_READY` 由 daemon 設(R2 的平台閘讀它);單帳戶機器上用裸 id 停／起就是那一支;帳戶刪除在電腦版沒有 daemon 可問時在寫任何東西(含暫停)之前就拒。idle 看全部;狀態檔 `daemon.reconciler` 照舊是原本那個帳戶的,多帳戶時另帶 `daemon.reconcilers`;回合偵測看每個帳戶自己的快照與 round marker。現行 lib 是 1,本機新增帳戶仍回 `SINGLE_ONLY`(R2 才開),所以這批上線後真機器上只有「手改 `.env` 多出帳戶」會走到新路(原本是每 10 秒 78 重起、整台不下單,改成只跑原本那個帳戶、寫 `state/accounts_runtime_missing`;外殼的 P1 通知 F 批才接)。`command_listener._local_key_gates` 抽出(電腦版綁定的 `LOCAL_OPEN_VENUES`、統一／群益 bind gate、讀淨值),`_cmd_credentials` 照舊只在本機呼叫、順序與字樣不變;新增帳戶那條 R2 才接,Hyperliquid 照舊不在開放清單。測試 `tests/check_local_daemon_accounts.py`(新)、`tests/check_local_daemon_windows.py` 第 6 段、`tests/check_hang_watch.py` 帳戶那條;`check_capital_local.py` 9、`check_president_local.py` 7b 的原始碼釘子改成新寫法;`check_account_paths.py` 把 `state/local_reconcilers` 歸為以帳戶 id 為鍵。

## 1.1.197 — 2026-12-18

- **外殼標記帶 `antml:` 命名空間也認(12-18 uid 29026 runtime 1.1.196 實測 deepseek-v4-pro)**:模型把建議區塊的開、閉合標籤名前面都加了 `antml:`,舊 regex 只認原標記,網頁正文露出「antml:suggest」、建議鈕沒出。新 `unprefix_markers` 只收 `antml:` 這一個前綴、只收 suggest／answers／await／form／handoff／export／nav／first-run-none 八個標記名與資料權限卡 `blave-card:data-access`(開、閉合各自有無前綴都收),收斂回原標記再走原本的剝除與抽取;別的前綴、別的標記名、散文裡的字樣一字不動。接在每個讀模型文字的入口:兩個 `finalize`、`visible_text`、`_counts_as_reply`、`_may_be_reply`、旁白 `on_status`、段首 `<nav>` 的 `nav_hold_more`／`split_nav_head`(帶前綴的 nav 照樣在串流途中送 `ui_nav`)。建議句寫成假工具呼叫那一族(invoke／parameter／function_calls)不做全域收斂,改在 `_SUGGEST_INVOKE_RE`／`_SUGGEST_INVOKE_TAIL_RE`／`_SUGGEST_PARAM_RE` 裡容忍可選前綴(含截在閉合標籤或前綴半途的尾段),別的工具名的假呼叫字面不動。api 歷史端同批修(api e4b84aa4,api 先上)。測試 `tests/check_marker_ns.py`(新)。

## 1.1.196 — 2026-12-18

- **回測圖標題的語言 `BLAVE_UI_LANG`(spec clarify-form-v2-2026-12-16 A5)**:`agent_turn` 每一輪(兩條引擎、雲端與電腦版)多帶一個環境變數給工具行程,只會是 `zh` 或 `en`:回覆語言設定是語系碼就照它(zh／cn → zh,其他 → en),沒設定或自訂語言用 `_is_zh(lang_msg)`(`ui_lang_env`)。lib/runner 用它決定送進聊天那張圖的三行標題語言;舊 lib 不讀,沒有副作用。測試 `tests/check_chart_headline.py`。
- **電腦版首開 `--first-run`(spec first-run-one-answer-2026-12-16 §7;電腦版 0.2.4)**:新旗標,值 `official:<正整數>`／`web:crypto|twstock|txf`／`scratch:crypto|twstock|txf`,只有 `LocalSink` 認、argparse 不設 choices、怪值當沒帶。帶了的那一輪:迭代帳照寫但固定 `basic`、`max_rounds: 0`(`write_iterate_ledger` 多選填 `max_rounds`;lib/iterate 擋同輪第二次改碼回測,收場後下一輪照常),逐輪改掛 `first_run_rule`(停在第一張回測、不掃參數、不呼叫 `lib.iterate.finish`;official 寫明 `tmp/library_<id>.py` 與不打 API;web 掛那個市場的可用資料表),不掛 `_FORM_RULE`。`web:*` 那一輪 `data_access_rule` 換成不叫模型寫標記的一段,finalize 剝掉 `<blave-card:data-access/>`、不送 runtime 偵測的 data-access card。沒有 `lib/iterate.py` 的舊 workspace 不寫帳本、照現行。舊外殼不帶旗標,行為不變。上網找一個點子都沒有時模型寫 `<first-run-none/>`,runtime 一律剝掉,`web:*` 回合另送 `first_run_none` chunk(契約 `references/turn-events.md`),外殼畫〔再找一次〕〔從頭做並回測〕。測試 `tests/check_first_run_runtime.py`(新);`tests/check_iterate_runtime.py` 的呼叫形狀釘跟著新參數改寫。
- **澄清表單第一刀稽核修正(code-auditor clarify-b-2026-12-17)**:`_FORM_RULE` 加一句「寫標記的這一輪只問、不上網查」(跟 lookup 規則同批,AGENTS.md 字數不動);`drop_form_meta` 條列開頭(`- 用戶說的…`)也刪,「給…表單」只認「給你」(後面不是「看」)與「給／出(了)一張」,the user has 不再算(只認 hasn't)。測試 `tests/check_clarify_form.py` 第 6 段補例。
- **台指期澄清表單的回覆不再講內部判斷(spec clarify-form-v2 B3,第一刀)**:`_FORM_RULE` 改成正文只寫一句、對用戶說話、不講為什麼問、不重述他的話,例句換成「輸入:小台 5 分 K 幫我回測/輸出:可以，先選這幾項。」加標記,並寫明優先於 `AGENTS.md` 表單那一行的 two sentences(那一行到第二刀才改)。`WebSink.finalize` 在這一輪真的送 form 時(沒被停)多跑 `drop_form_meta`:命中「用戶／使用者」在句首或接在這個、這位、因為、由於後面、6 字內有講說提指定(提供不算)、「給／出…表單」、「表單標記」「寫標記」、the user only／did／has／hasn't／wants／said、form marker 的那句刪掉;刪到沒字補「可以，先選這幾項。」／「Sure. Pick these first.」。已知限制:web 重新整理後被刪的句子會回來(api 歷史不認 `text_replace`),第二刀改 api 時補。電腦版與雲端都吃得到,不必等外殼。測試 `tests/check_clarify_form.py` 第 6 段。
- **內建瀏覽器的用途多一種:沒給規則、指標或資料就要一支策略(spec strategy-lookup-wider-2026-12-17 §5,Wei 12-17;搭 1.1.196 以後)**:`browser_rule` 掛了瀏覽器那段的「Use it when the request needs the web (…)」括號裡加 `a strategy asked for with no rules, indicator or data series given`。只有電腦版看得到(雲端沒有內建瀏覽器),跟下一版電腦版走,不必為它發雲端 runtime。規則本體在 `AGENTS.md` 與 `references/strategy-ideas.md` › *Looking up a method before building*(同一個 commit,隨根 `VERSION`)。測試 `tests/check_strategy_lookup_rule.py`(新)。

## 1.1.195 — 2026-12-17

- **agent 解除暫停的窄例外，每輪提示改字（Wei 12-15，trade-header-simplify 第 9、12 條）**：`agent_turn` 每輪紅線錨，在 workspace 有 `lib/halt_release.py` 時加一句「用戶明確要求讓自己的程式恢復下單時可經 lib.halt_release（自動暫停與你自己的急停也算，Wei 12-15 裁示 13；先 --dry-run 講後果，被拒就停）」。`_order_state` 遇到金額全是 0 的暫停或重開停住，不再說「由用戶按『啟動下單』」（頁首已沒有這顆鈕），改講 Blave 要下單得先到策略組合設金額，有那支模組時再補一句用戶自己的程式走 `lib.halt_release`；有金額時不變。`mcp_rule`（電腦版經 SSH 對雲端）開放 cloud-handoff.md 列的那一條解除，其餘照舊不准清 HALT。舊 workspace 沒有那支模組時，紅線錨與 `_order_state` 都不提它。測試 `tests/check_runtime_halt_release_text.py`。
  **上線順序（不可對調）**：① 這版 runtime 推到機隊 → ② workspace 更新到有 `lib/halt_release.py` 的版本（`feat/agent-release-own-halt` 進 main，push 那一顆 bump 根目錄 `VERSION`）→ ③ 才合電腦版 `feat/trade-header-simplify` 與 web `fix/head-zero-to-portfolio`（拿掉頁首〔解除暫停〕）。③ 先上，頁首沒有鈕，舊 runtime 與舊 AGENTS.md 又叫 agent 拒絕，自己寫程式下單的人就沒有路走。
- **改過程式碼的策略自動重跑回測(預定出在 1.1.195,1.1.194 給 read-outage;`command_listener._auto_bt_*`;spec auto-rebacktest-stale-2026-12-15,Wei 12-15 裁示)**:`strategy.py` 不是任何一版的碼(`strategy_reporter.backtest_stale`)、Type A/C、沒有金額(讀法同 lib.portfolio／`agent_turn._trading_amounts`:UI 鏡像 `amounts.ui.json` 有效就以它為準,`amounts` 加新增帳戶的 `allocations` 格都不 > 0;設定讀不到或金額不是數字就一支都不跑)的策略,由 listener 的 `auto-rebacktest` thread(`_scheduler_loop` 起一次,雲端與電腦版同一份)照更新績效那條回測路在背景跑一次:`BLAVE_MODE=backtest BLAVE_QUIET=1`、釘檔案現在的 raw hash、照過三道檢查、MCPT 照跑、成功就鑄版;不經 agent、不花 AI credit。每 60 秒掃一次(檔案沒動只花兩個 stat);排入要全部成立:hash 連兩次掃描一樣且 mtime 超過 120 秒、沒有對話回合(雲端看 turn slot,`_chat_turn_running`,報告回合不算;電腦版的回合由外殼起、不佔 slot,看 `state/iterate/<turn>.json` 迭代帳的 `pid` 還活著,`_ledger_turn_running`)、沒有活著的迭代 session(`iterate.json` 的 `open` 未滿 40 分鐘)、沒有別的回測(`.backtest.lock`、還原重跑、`_PERF_PENDING`)、不在停機窗。一次一支、最近改的先跑;每支照 `refresh_capacity` 拿共用名額(`acquire_shared`,報告前的掃描 `pause_shared` 時不起),子行程低優先權(POSIX nice 10、Windows `BELOW_NORMAL_PRIORITY_CLASS`;`_run_measured` 多 `low`／`cancel` 兩個選填參數,舊呼叫端不變),逾時同還原重跑 15 分;子行程自己一個 process group,逾時與讓路時整棵殺掉(`_kill_tree`;Windows venv 的 python 是 launcher,只殺它會留下拿著回測鎖的直譯器)。跑到一半對話回合開始 → 2 秒內殺掉、記 `waiting`;報告前的掃描要跑 → 殺掉讓路、記 `queued`;`delete_strategy` 也先殺它。紀錄在 `strategies/<name>/auto_bt.json` `{status: queued|waiting|running|failed, at, hash, err?, why?, tries?, next_at?}`,成功就刪、推一次報告、`state/version_events.jsonl` 多一筆 `kind: "auto_backtest"`(`agent_turn.version_restore_note` 下一輪告訴 agent「vN 是背景自動回測鑄的」,還原那句照舊);listener 啟動時殘留的 `running` 定案成 `failed EXIT`(`_resume_auto_backtest`,雲端 `run()` 與 `local_daemon` 都叫)。被擋的原因先讀 runner 的 `BLAVE_LOOKAHEAD_VERDICT`(`versions/.auto_verdict.json`,起跑前刪、只在 rc≠0 時讀):`LOOKAHEAD`／`END_PINNED`／`SETTLEMENT_MASK`,其餘 `REFUSED`(舊 lib 沒 verdict)、`EXIT`、`TIMEOUT`、`MINT_FAILED`(跑完仍 stale)——以 (策略, hash) 記住不再跑;`DATA`(資料標記與 SIGKILL)30 分、2 小時、6 小時各再試一次,三次都失敗轉 `DATA_STOP`;Type C 0 交易前兩次當 `DATA`、第三次 `NO_TRADES`;`DataAccessError` 記 `NO_DATA` 帶 `why`,`state/data_access.json` 一變就重排;`SUPERSEDED`(跑的時候檔案又改了)丟掉紀錄、`BUSY` 回 `queued`。雲端第一輪隨機延後 0–30 分鐘(紀錄照寫,〔再跑一次〕不受影響),錯開全機隊同時開跑。`stats_refresh` 多收選填 `retry: true`(只配一支、不跟 `exec_test` 一起;api `feat/auto-rebacktest-telemetry` 要先上):沒金額、stale 的那支忘掉 `DATA_STOP`／`TIMEOUT`／`EXIT`／`MINT_FAILED` 這幾種失敗、排到最前面不等安靜期,ack 照舊 `skipped: CODE_CHANGED` 另多 `auto: [name]`;偷看未來這類的拒絕不清。不帶 `retry` 的 `stats_refresh` 行為不變(頁面自己送的預覽與優化前補算不會把被擋的程式一直重跑)。報告 `portfolio_reporter.build_report` 多兩欄:`can_auto_backtest: true`、`auto_backtest: {name: {status, at, err?, why?, est_s?}}`(只列 `stale_backtest` 裡、紀錄的 hash 等於檔案現在的;`err` 封閉清單、其他當 `EXIT`;`why` 只跟 `NO_DATA`;`est_s` = `.perf_cost.json` 上次秒數,等待中與跑中才帶)。`strategy_transfer.OUTPUT_FILES` 加 `auto_bt.json`。存金額的 `STALE_BACKTEST` 閘門不動;有金額的策略不自動跑(「檔案已改」警示留著)。不再是候選的策略(agent 自己回測成功、迭代收場放回、有了金額)留下的紀錄在下一次掃描刪掉。測試 `tests/check_auto_rebacktest.py`(新,假 runner 腳本);`tests/check_amounts_readers.py` 的允許清單加 `command_listener._funded_names`(附理由)。
- **自動重跑回測稽核修正(code-auditor auto-rebacktest-2026-12-16)**:`_funded_names` 認 8 月以前只有 `weights` 的下單設定(權重 > 0 就算有金額、不自動跑;權重不是數字或不是 mapping 回 None、整輪不跑),測試逐例跟 `agent_turn._trading_amounts` 對答案。exit 0 卻沒重寫 `stats.json` 時,只有檔案 hash 真的變了才算 `SUPERSEDED`,否則記 `EXIT`(終局)——原本會無限重跑。`iterate.json` 的 `open` 判死照 lib `_alive`:缺 `started` 或不是數字算死、記的回合 pid 不在了算死。報告前的掃描殺掉自動重跑時計次(`sweeps`),第 `AUTO_BT_SWEEP_MAX` = 3 次記 `TIMEOUT` 終局,不再永遠排不完。雲端第一輪延後抽成 `_auto_bt_first_not_before`,補測試。listener 重啟時收孤兒(稽核建議 5):自動重跑的子行程自己一個 session,listener 死了它照跑、也沒人執行逾時;`running` 紀錄改存子行程 pid(`child`,`_run_measured` 多 `on_start`;不再存 listener 自己的 pid),`_resume_auto_backtest` 先確認那個 pid 的命令列還是這支策略的檔(pid 被重用的不殺)、整棵殺掉並等它真的結束,再把紀錄改回 `queued` 重排(被重啟切斷不是程式的錯,畫面不顯示「中途出錯」);沒有活著的子行程才定成 `failed EXIT`。兩條啟動路徑都在起 scheduler(watcher 在它裡面)之前做,新 listener 的 watcher 不會跟它同時跑。拉回／送上雲端那一跑(`_start_transfer_run`)也帶 `BLAVE_LOOKAHEAD_VERDICT`(`versions/.transfer_verdict.json`),`REFUSED` 時 `transfer.json` 多 `refused: LOOKAHEAD|END_PINNED|SETTLEMENT_MASK`,`strategy_reporter._read_transfer` 照封閉清單轉出,外殼照它分字、分不出用「回測被擋下」。
- **`amounts` 收選填 `if_idle`(spec connect-autosave-2026-12-15 R1,電腦版 0.2.3 連接後自動存檔)**:只收 bool,其他型別拒收、什麼都不寫。帶 `true` 而且 `reconciler_absent()`(跟 `_route_first_bind` 同一個判斷)為 false 時拒收 `RECONCILER_ALIVE: …`,設定檔、鏡像、state 逐位元組不變;多帳戶主機舊形狀照舊先回 `UPDATE_APP`。不帶或 `false` 行為不變。回報加能力旗標 `amounts_if_idle: true`,沒有這個欄位的舊 runtime 外殼不自動存。要外殼 `shell/daemon.js argsOk` 與 api `desktop_auth._cloud_command_args` 放行 `if_idle`(api 照 spec A1 只收 bool,外殼只送 true)才送得到。測試 `tests/check_amounts_if_idle.py`(新)。
- **`amounts` 帶 `if_idle` 時不收新加入的 Type B(稽核 connect-autosave r2 S-W1,雲端主機)**:新成員或這次從沒金額變有金額的策略,只要沒有合法 INTERVAL 就拒收 `TYPE_B_NEW: 「名」…`,寫檔與背景 kickoff 前就擋,檔案逐位元組不變(本機模式本來就整個拒收 Type B);不帶 `if_idle` 行為不變。外殼與 web 收到這個碼不出句子、退回一般〔儲存〕。測試 `tests/check_amounts_if_idle.py` 8。
- **自動重跑回測:listener 重啟停掉的那一場重排有上限(code-auditor int-023-2026-12-16 P3-8)**:`_resume_auto_backtest` 殺到上一場的子行程時照舊改回 `queued`,但同一個 hash 記次(`restarts`,同 `sweeps` 的寫法、換 hash 或〔再跑一次〕歸零),第 `AUTO_BT_RESTART_MAX`(3)次改記 `failed EXIT`:把 listener 拖死(OOM)的回測不會被無限重跑。檢查 `tests/check_auto_rebacktest.py` 第 8 段。
- **CTPro 訊號檔被改過的暫停帶欄位(`portfolio_reporter.halt_state`)**:`halt` 多帶 `ctpro_tamper_kind`(occupied／stuck／unchecked／quarantine／restored)、`ctpro_state`(quarantine 的 stuck／left／moved)、`ctpro_files`(檔名,最多 5 個;會弄亂畫面的檔名——路徑分隔、控制字元、格式字元——不帶),電腦版照這幾欄出句子、不再印機器句。lib 寫進 HALT 的同名欄位見 `lib/ctpro_route._tamper_extra`。
- **CTPro 送單的設定指令 `ctpro_local`(新檔 `runtime/ctpro_local.py`;跟電腦版 0.2.3 出貨)**:電腦版主行程專用(`local_daemon.LOCAL_ONLY`、`shell/daemon.js` MAIN_ONLY),只在 Windows 本機、而且下單暫停中(或下單程式根本沒在跑:從沒啟動過的 workspace 沒有 HALT 檔)才收。`folder` 寫 `credentials/ctpro_route.json`(`on: false`),資料夾在 workspace 裡面或上層、家目錄本身、TEMP、同步資料夾(OneDrive／Dropbox／Google Drive／iCloudDrive)、網路磁碟一律拒;`check`／`start`／`back` 是 Deferred,各跑一次 `python -m lib.ctpro_route check|verify|back <venue>`(核對 Blave 的帳本與帳上、寫初始檔;開始前再驗一次;改回前帳本要等於帳上),結果進狀態檔 `ctpro_local`(只帶代碼、口數、檔名;設定時移到旁邊的檔名也帶,設定框講一句;移不走回 `FILE_STUCK`),另帶 `can_route`(這支 daemon 自己的閘門結果,畫面照它判能不能改送單;不是 Windows 一律 false,不問 supervisor)。移走檔名的清單另濾掉 Unicode 格式字元(U+202A–202E、U+2066–2069 這類,會把檔名在畫面上反過來讀)。`start`／`back` 在平倉(close-all)跑的時候一律拒絕 `FLATTEN_BUSY`(收指令時與寫路徑檔前各看一次;看不出來當作在跑):平到一半切換路徑,同一次平倉會分給 Blave 與 CTPro 兩邊,兩邊都平、第二筆反手。收指令時就拒絕的那一次也寫進狀態檔 `ctpro_local.last`(探測慢過主行程逾時時,畫面從狀態讀得到結果)。新動作 `close {root}`(電腦版暫停中的〔關閉部位〕,只平那一個商品):路徑開著、有 HALT 檔、沒有平倉在跑、沒有別的 CTPro 步驟時,跑 `manager/close_symbol.py --ctpro-paused-close`(Deferred,上限 300 秒),結果代碼(OK／FAILED／REFUSED／NO_POSITION／RESUMED／QUEUED／NOT_WRITTEN(0 沒寫進檔,畫面留〔關閉部位〕再按);逾時 UNCONFIRMED,可能已寫 0;收盤沒平是 QUEUED)進 `ctpro_local.last.close`;被 BUSY 擋下也記一筆。close_symbol 的暫停平倉等 CTPro 240 秒(不是 60 秒寬限:用戶按下後才去 CTPro 開交易),等的時候 HALT 被拿掉就立刻回 RESUMED。lib 子行程帶 `_local_child_env()`;`folder` 跟長步驟同一把鎖,`start`／`back` 寫路徑檔前比對資料夾沒換;同步資料夾另認 Google Drive 的 `My Drive`／`我的雲端硬碟`,資料夾解析後(junction)指到網路磁碟也拒。舊 workspace 沒有那支 CLI → `LIB_OUTDATED`。電腦版開關 `CTPRO_BROKERS` 空、lib `B_READY` 關時行為不變。測試 `tests/check_ctpro_local.py`。
- **`ctpro_local.VENUES` 改用 `venue_traits` 的常數(int/023 合 feat/ctpro-e 後 check_venue_traits 紅)**:台灣期貨商代號不再在這個檔寫字面,值不變(capital、president、sinopac),行為不變。

## 1.1.194 — 2026-12-16

- **只出 runtime(先於 blave-agent fix/desktop-halt-silent-ad 的 lib／manager)**:main 上的對帳器本來就寫 `state/reconciler_outage.json`(只有暫時性錯誤、沒有 `kind` 欄,讀成 `transient`),所以這版一上,舊 lib 的機器在暫時性斷線滿 30 分時頁首也講重試中;舊 lib 的未分類錯誤照舊連三次 HALT,`halt.kind: "read"` 讓頁首講讀帳類暫停。檢查 `tests/check_runtime_read_outage.py`(只碰 runtime,main 的 lib 上跑得起來)。
- **狀態檔帶讀持倉失敗的斷線(spec desktop-halt-silent-2026-12-15 批次 A／D,Wei 12-15)**:`portfolio_reporter.read_outage` 讀對帳器的 `state/reconciler_outage.json`,放進 `reconciler.outage` 與每個 `trade_accounts[]` 列:`{since, last, venue, kind, minutes, long}`,`long` = 連續失敗滿 30 分(畫面不再講執行中);比對帳器自己留的 3600 秒還舊就不報。`.env` 在但讀不到時 `venues` 照舊是 `{}`、另帶 `venues_unread: true`(電腦版 twHeld 不把它當沒綁)。`account_reader` 讀到統一「查無資料」的空部位時帶 `positions_no_data`;對帳器的帳本有統一部位時另帶 `positions_untrusted`(`reconciler._president_no_data_held` 的帳本那一半;「上一次讀成功的」那一半不帶:策略平倉後會一直卡著)。`halt_state` 遇到 0.2.3 以前「未分類讀持倉錯誤連 3 次」那種還掛著的 HALT,另帶 `kind: "read"`、`venue`(從原因解析,只在這裡解析一次)。都是新增欄位,舊外殼與平台不讀。

## 1.1.193 — 2026-12-14

- **永豐模擬單在收單時段外不送(`sinopac_connect.run_sim_test`)**:時段外(週一到五 08:00 前、雲端 18:00 後、電腦版 20:00 後、週末)直接回 `{"sim": "closed"}`、只寫 `sim.next_open_at`,不送單、不動 `sim.status`。兩個分派器(雲端 `dispatch`、電腦版 `sinopac_local`)本來就先回 `SIM_CLOSED`,這裡是最後一道,擋其他路徑。測試 `tests/check_sinopac_local.py` 8(週末、電腦版 20:00 後、雲端 18:00–20:00 都不送;時段內退回與電腦版 18–20 點 `tw_ip` 照舊)。

## 1.1.192 — 2026-12-14

- **只出 runtime(多帳戶 C 的 listener 段與台灣券商並存的 runtime 一半;lib／manager 那一半在 `int/multi-account-c`,這版 promote、全機隊換上之後才推)**:配現在 main 的 lib(沒有 `lib/accounts.py`)這版照單帳戶跑——指令層宣告 `ACCOUNTS_CAPS`,Linux 雲端的 `web_bridge` 會寫 `state/runtime_caps.json`,但現在 main 的 `start_reconciler.sh` 不讀它(只有單帳戶迴圈),回報的 `caps` 也只在 lib 宣告 `ACCOUNTS_VERSION` 時才帶,所以看門狗照舊只起一支、web 不出〔新增帳戶〕;lib 那一半到的時候握手檔已經在,不會有換版空窗;`account_reader` 遇到 `lib/accounts` 不存在只讀原本那個帳戶;listener 判多帳戶只讀檔(清單、`.env`、分配),都沒有就是單帳戶。單帳戶主機上舊形狀的指令照舊;帶 account 的指令:`credentials {account:"new"}` 回 `UPDATE_WORKSPACE`(lib 沒有帳戶),`credentials_remove`／`close_then_unbind {account}` 與 `resume {accounts}` 回 `NOT_MULTI_ACCOUNT`,`close_all {別的 id}` 回 `NO_ACCOUNT`,`halt`／`close_all {它自己的 id}` 照整機的做。`.env` 讀不到時,`amounts`、`resume`、`resume_wait`、`sinopac_pfx` 改成拒收(fail-closed),停單類(`halt`、`close_all`)照舊拉整機暫停。單帳戶機器的回報除了 `reported_at` 與 `runtime_version`(版號本身)逐位元組不變(切版時量過);測試 `tests/check_runtime_single_account.py`(新,舊 lib 配這版的指令序列:幣安單帳戶,以及永豐 legacy——固定名 `sinopac_*`、不帶 account 的 `sinopac_pfx` 照舊綁)。下面幾條是這批的全部內容,lib 那一半到了才全部生效。

- **一台多個交易所帳戶 C 的 `command_listener.py` 那一段(spec multi-account-per-host v3 §3.5、§3.6、§5.4–§5.6;web F 稽核「要後端補」;Wei 12-13 M5)**:指令層宣告 `ACCOUNTS_CAPS = 1`(Linux 雲端寫 `state/runtime_caps.json`,看門狗一個帳戶一支對帳器),`account_reader.ACCOUNTS_READ` 跟著開。`credentials {account:"new", venue, env(標準名), name?, kind?}`:配下一個 id、金鑰以 `<ID>_…` 寫進 `.env`、`manager/accounts.json` 列名字,金鑰落地前先立這個帳戶的暫停(`state/accounts/<id>/HALT`,source `account_added`),不拿掉別的帳戶、不拉整機 HALT;ack `result.account = <id>`(`book_account` 以帳戶 id 為鍵)。拒收(`.env`、清單、`accounts.json` 逐位元組不變):`NO_ACCOUNT`(`account:<id>` 不在這台,最先判,不新建)、`SINGLE_ONLY`(agent 自建的交易所;台灣券商與 paper 照 lib `add_refusal`,見下面整合那句;workspace lib 還是舊版、沒有 `add_refusal` 時只收九家加密所(八家加 Hyperliquid,Wei 12-13 二次裁定),原本那個帳戶是台灣券商也拒:`_new_account_refusal`)、`ACCOUNT_LIMIT`(`MAX_ACCOUNTS` 5)、`SAME_ACCOUNT: <id>`、`ACCOUNT_ID_UNREADABLE`;uid 在寫檔前由工作區直譯器讀(金鑰走 stdin)。新增帳戶與換新增帳戶的金鑰只收指令通道(分派器帶私有旗標),`lib.venue.bind` 直呼只到原本那個帳戶。換金鑰只換那個帳戶的幾行;換成另一個交易所帳號時先拉那個帳戶的暫停(source reconciler)。多帳戶機器上舊形狀的 `credentials`、`amounts`、`credentials_remove`、`close_then_unbind` 拒收 `UPDATE_APP`。`amounts {allocations}`:推出 `amounts`(原本那個帳戶的份,只分到別的帳戶的寫 0)與 `exchanges`(原本那個帳戶的交易所,沒有就 `""`),市場規則逐(策略, 交易所)各判一次、是否出錢看加總;只剩一個帳戶時不寫 `allocations`(回到單帳戶設定);ack `{amounts, allocations}` 帶回存下的分配(web M4 用它當底稿,不必等回報)。`halt {account}`／`close_all {account}`:只拉那個帳戶的暫停(source web)、`flatten.py --account <id>`;重開機停單時一個帳戶的平倉拒收(通行證是整機的)。不帶 account 的 `resume`／`resume_wait`(M5):清整機 HALT 與帳戶的自動暫停,用戶自己暫停的、`account_added`、內容讀不到的、有帳本問題的不動;`resume {accounts}`／`resume_wait {accounts}` 只清那幾個帳戶(整機暫停或重開機停單時拒收),等新訊號寫那個帳戶自己的 `signal_gate.json` 再清;整機啟動也照帳戶寫或清各自的閘。`credentials_remove {account}`／`close_then_unbind {account}`:那個帳戶暫停、(後者先平倉,tick 讀它自己的 `last_flatten.json`)刪金鑰、移出清單(`lib/accounts.remove_account`,新)、拿掉 `allocations` 的格子(原本那個帳戶:金額全 0、路由 `""`;沒有新增帳戶了就整個拿掉 `allocations`)、它那幾列結果不明的全部平倉標 released(C 終稽 P3-2)、清暫停與狀態資料夾;全程不拉整機 HALT,同時只准刪一個(`UNBIND_BUSY`)。`account_rename {account, name}`(只寫 `accounts.json`)。`check_account_venue_split` 的 listener 14 處歸零。`restart_reconciler` 的範圍:Linux 是重啟整個 `blave-agent-reconciler.service`,也就是每個帳戶的對帳器一起重啟(量讀 code,沒實測);活著的不重啟(`_ensure_reconciler_running`),所以帳戶的啟動不必另送。回報:`trade_accounts[]` 多 `last_reconcile`、`unbind_after_close`、`order_unconfirmed`、`deferred_close`、`signals_frozen`(各帳戶自己的;頂層照舊是原本那個帳戶／整機的);多帳戶機器上 `orders`、`order_errors` 每列帶 `account`(沒帶的是原本那個帳戶);頂層 `reconciler` 是原本那個帳戶的對帳器,沒有原本那個帳戶時用第一個綁著的帳戶。`book_account_confirm {venue: <新增帳戶 id>}` 在那個帳戶的視圖(子程序帶 `BLAVE_ACCOUNT`)回答、清它自己的帳本問題。帳戶已經暫停時用戶再按暫停、暫停並平倉或刪除:原本的暫停照寫的留著,另存 `state/accounts/<id>/USER_PAUSE`(對帳器自動暫停整份覆寫 HALT 也不會丟),整機啟動不解;回報 `halt.user_paused`;換金鑰換到另一個交易所帳號時,已經在的暫停(含 `account_added`)也照留。帳戶的啟動不重啟對帳器 unit(看門狗管每個帳戶);整機啟動判 unit 活不活看任一帳戶的對帳器心跳(沒有原本那個帳戶時不再每次重啟整個 unit)。刪到只剩原本那個帳戶時,它自己的暫停先升成 `state/HALT`(單帳戶的對帳器只讀這個)。Windows 雲端與電腦版不收新增帳戶(`SINGLE_ONLY`)。`AGENTS.md` 的「One machine, one trading venue」改寫成帳戶那條(細節指到 `references/lib.md`)。稽核(feat/multi-account-listener)後:沒帶帳戶的對帳器每一輪先問機器有沒有多出帳戶(`manager/reconciler._accounts_appeared`),有就退 78,看門狗改成一個帳戶一支——原本只在啟動時問,單帳戶主機新增第一個帳戶後那支會拿加總的金額用原本帳戶的金鑰下單;`book_account_confirm` 收 `{account, same}`;單帳戶主機上帶 account 的 `close_all` 只認那個帳戶的 id(否則 `NO_ACCOUNT`)、`credentials {account:<它的 id>}` 走原本的綁定、`credentials_remove`／`close_then_unbind {account}` 拒 `NOT_MULTI_ACCOUNT`;判帳戶時 `.env` 讀不到就整個指令拒(不當成沒有帳戶);新增帳戶寫 `.env` 失敗時清單那列與暫停一起撤;刪帳戶先拿掉分配格再移出清單;存金額時新增帳戶自己的等新訊號閘也照它的格子清。台灣券商並存接上(int/multi-account-c,coexist spec):新增帳戶的 venue 照 lib `add_refusal`(`ONE_PER_MACHINE`、`OS_UNSUPPORTED`,`AccountRefused.code` 原樣回;agent 自建的交易所 `SINGLE_ONLY`),拿掉「原本帳戶是台灣券商就不准新增」;台灣券商的金鑰照固定名寫(`sinopac_*`,歸清單上那個帳戶,`lib/accounts.owner_of` 同規則),不讀 uid、不跑帳本子程序(那是登入);永豐連接流程在多帳戶主機上變成新增帳戶(或換它自己那個帳戶的金鑰,`broker_store_args`),刪除時連 vault、憑證、worker 紀錄與 CTPro 路由一起收;換合約紀錄在多帳戶主機上要每個綁著的帳戶都標完成才算完成(`_rollover_done`);回報的 `accounts_runtime_missing` 認 `reason: "venue"`;存金額逐格照帳戶的交易所判市場;整機啟動也清裸 id 永豐帳戶(`state/accounts/sinopac/HALT`)的自動暫停。複稽(int/multi-account-c)後:帳戶暫停的回報多帶 `user`(= `user_paused`,web 讀這個名字);workspace lib 還沒有 `add_refusal` 時照舊規則(只收九家加密所、原本帳戶是台灣券商就 `SINGLE_ONLY`);休眠的裸 id(永豐零股時代的金鑰)不算帳戶;換合約完成只等台灣券商與 paper 帳戶(一個都沒有就全算完成);`.env` 讀不到時 `halt`／`close_all {account}` 改拉整機暫停(後者不平倉,回 `close_all=halted_only`),不讓停單失敗;新增帳戶寫檔失敗時先重讀 `.env`,金鑰已經落地就不撤;刪帳戶時券商檔案清不掉會寫在 ack(`; broker files left: …`)。Hyperliquid v8 稽核 S2、S3:加開 Hyperliquid 帳戶在讀 uid、列清單、寫檔之前先過它的綁定檢查(`_hyperliquid_bind_check`,呼叫點先留著,檢查本體跟 Hyperliquid C 批一起來);Hyperliquid 的金鑰(地址)比對同一帳戶不分大小寫,帶單帳戶也擋(`lib/accounts.same_key`,`_same_account_peer` 同規則)。換月完成檔照帳戶讀(並存稽核 M1)補了重播:MXF→TMF、MXF→TXF,加密原本帳戶加永豐／paper 與永豐原本帳戶加加密兩種。第三次複稽建議:換合約完成與 `resume {accounts}` 跳過沒起對帳器的帳戶(lib `unrunnable`);`.env` 讀不到時的停單退路遇到已經在的整機暫停照原樣留著、只補記這次按壓(比照 `_close_all`);runtime 判多帳戶的鏡像有效規則跟 lib `mirror_valid` 一致(對照測試含只剩 `sinopac__a2` 的邊角)。永豐連接流程收 `account`(api `feat/multi-account-tw-api` 的 `sinopac_pfx`):`capital_connect.check_pfx_args` 只對永豐收選填的 `account`(`"new"` 或帳戶 id,群益／統一照舊不收),經 `sinopac_connect.dispatch` → `store_cert` → `sinopac_service.store` 到 `broker_store_args`:`"new"` 一律新增成自己的帳戶——單帳戶的幣安主機接永豐也不再擠掉幣安(並存 spec S2 的驗收);永豐自己的 id 換金鑰;不是這台永豐帳戶的 id 拒 `ACCOUNT_MISMATCH`;沒帶 `account`(舊 app)時單帳戶主機照舊綁,多帳戶主機在起任何步驟前回 `UPDATE_APP`。沒做、留著:`downtime_hold {accounts}`(`lib/downtime` 沒出貨,照舊拒)、`_account_identity` 逐帳戶、讀 `state/HALT` 那 12 處的逐處分類、`hang_watch` 巡檢迴圈接各帳戶、P3-1(`account_reader` 沿用時只留 `.env` 還有前綴的 id)。測試 `tests/check_multi_account_listener.py`(新)。
- **台灣券商並存(coexist spec multi-account-tw-broker-coexist-2026-12-12 §2.2「讀帳」;Wei 12-12 一次全上)**:`account_reader` 的新增帳戶裡有台灣券商(`sinopac__a<n>`)時,它的固定名金鑰(`sinopac_*`)只在那個帳戶 id 下讀一次,不再另外當成裸 `sinopac` 讀(`_owned_elsewhere`;固定名歸哪個帳戶照 workspace `lib/accounts.owner_of`,那一半在 blave-agent VERSION 2026-12-13-c)。`ACCOUNTS_READ` 關著時(1.1.191)新增帳戶本來就不讀,結果不變;這版指令層宣告 `ACCOUNTS_CAPS` 後它開著;單帳戶機器逐位元組不變。測試 `tests/check_multi_account_tw.py` 8。

- **`portfolio_reporter.accounts_runtime_missing` 照原樣送 `reason: "venue"`(coexist spec 第 5 題;稽核 multi-account-tw-coexist-2026-12-13 M3 (b))**:看門狗對手改 `.env` 多出的帳戶不起對帳器時寫的 `venue`,原本被改寫成 `unset`,用戶會收到「按更新雲端主機」那句錯的出口。現在 `runtime`／`unset`／`venue` 照送,其他仍當 `unset`。api 的文案在 `feat/multi-account-tw-api`,舊 api 收到 `venue` 怎麼處理以那邊為準。workspace 那一半(對帳器不再清掉 `venue` 標記)在 blave-agent VERSION 2026-12-13-g。測試 `tests/check_multi_account_tw.py` 10。
- **`strategy_reporter._PRICE_FETCHERS` 補上 `fetch_hyperliquid_kline`(加密)**:跟 lib 新增的 Hyperliquid 公開 K 線同批(lib／manager 走 blave-agent VERSION);沒補的話只用 Hyperliquid K 線的策略會被判成「沒有價格 fetcher」、市場欄位缺。

## 1.1.191 — 2026-12-09

- **電腦版 `local_daemon` 把 `account_rename` 列進 `CLOUD_ONLY`(api 多帳戶 E 批 `cbe9d791` 在 `ALLOWED` 加了它)**:多帳戶第一版只做 Linux 雲端(spec multi-account-per-host §1、§17 第 10 題),電腦版只有原本那個帳戶,收到這個指令照其他雲端限定指令拒收;本機會執行的指令不變。`tests/fixtures/api_agent_command_allowed.json` 同步加這一項,`tests/check_local_daemon.py` 配現在的 api main 轉綠。

- **只聊天的回合不再起 `lib.iterate close-turn`(`agent_turn.iterate_turn_end`)**:這一輪的迭代帳 `strategies` 是空的就直接收場,不起那支 Python。它 import pandas,剛裝好的電腦版第一次載入 numpy／pandas 的原生庫卡在 dyld(實測 `close-turn` 27–53 秒、CPU 不到 1 秒;推測是 macOS 逐檔掃描),回覆存檔與 `done` 都排在它後面:第一句「嗨」從送出到收尾 36.7 秒 → 10.8 秒(編譯中)、67 秒 → 10.0 秒(編完)。開過場的回合照舊交給 lib 收;帳讀不到也照舊。成本是往後挪:第一個要回測的回合仍要付一次冷載入。測試 `tests/check_iterate_runtime.py`。

- **團隊主機 S2／L1／`team_capable` 併進這版、也只出 runtime(Wei 12-10 改裁:跟多帳戶同一輪 canary)**:workspace 那一半——`lib/deploy_lock.py`(SSH 拿鎖與回測槽位的指令列,跟 `runtime/deploy_lock.py` 逐字相同)、`references/cloud-handoff.md` 第 2.6 步、根目錄 `VERSION`——留在分支 `int/team-l1-on-1191`,這版 promote 之後才進 main、VERSION 那時取號。runtime 不 import lib 那份(`team_host`、`agent_turn` 都用 runtime 自己的 `deploy_lock`),2.6 步只在 `get_ssh_access` 回 `deploy_lock` 時才走、而那要 api L2 與開關一,所以缺這一半時團隊主機的指令分派、雲端回合的鎖都照常,只是 SSH 那條還沒有拿鎖的路。`tests/check_deploy_lock.py` 的 `LIB_PENDING`:lib 那份還沒到時 §6 指令列跑 runtime 那份;檔到了還留 True、或沒到卻是 False 都紅,lib 那顆要同時改 False。`tests/check_state_read_retry.py` 的 `lib/deploy_lock.py` 那列跟檔一起進來。

- **portfolio 回報每份都帶 `team_capable: true`(Wei 第 30 條,spec team-shared-host-mvp-estimate-2026-12-08)**:`build_report` 不管團隊模式開關都寫;api `deploy_lock.machine_capable`(讀 `report_state` 存的 `capable`,要回報頂層 `team_capable` `is True`)只對報 true 的機器開團隊主機,否則回 409 `TEAM_HOST_UPDATE_MACHINE`。原本 `team_host.report_fields` 只在團隊模式開著才多欄位,沒有機器能開。單人主機的回報只多這一欄,其他逐欄不變。這欄先於 api 上線也安全:舊 api 把回報原樣存、多這欄照收(api 端在 int/team-mvp `bfec171d`)。反過來 api 先上、這版還沒 promote 到全機隊時,建立者會卡在 `TEAM_HOST_UPDATE_MACHINE`;api 給電腦版的 `machine_refusal` 不看開關一,現在只靠電腦版 `TEAM_ON = false` 看不到,所以電腦版翻 `TEAM_ON` 與開關一 `team_host_new` 都要等這版 promote 後。這欄只能跟上面 S2、L1 同一版發:api 不比版號、只看這欄。測試 `tests/check_team_capable_report.py`(新,舊碼紅)。

- **團隊主機的部署鎖(spec team-shared-host-mvp-2026-12-08 §6、§14 L1;新 `runtime/deploy_lock.py`＝workspace `lib/deploy_lock.py` 逐字複本,workspace 那份不在這版,見下面切分那條)**:新指令 `team_mode {on, owner?: {uid, name}}` 寫／刪 `state/team_mode.json`(關掉時一併放鎖);團隊模式開著,`team_host.dispatch` 對每個指令都過閘,不管有沒有帶 actor(沒帶 = 建立者,uid 與名字取自 team_mode 的 owner)。`team_host.LOCK_POLICY` 把 `HANDLERS` 每個鍵分成 lock／free,沒列的預設 lock;free 是 halt、close_all、close_then_unbind、downtime_hold、deploy_lock_release、team_mode、retest_accounts、restart_reconciler、book_account_confirm、三支 `*_probe`、report_* 五支、stats_refresh、preferences_set、reply_lang_set、tz_set、telegram_reset,其餘(含 workspace_update、19 個開通指令裡的非 probe、`president_test_order`、`sinopac_sim_test`)lock。lock 的指令先拿鎖,被別人拿著回 `DEPLOY_LOCKED: "〔持有者〕" 正在操作，請稍後再試（約 N 分鐘後自動放開）`、handler 不跑;閒置 5 分鐘自動放開、每次寫入續期,單次持有滿 30 分鐘強制放開(同一人重拿);這個指令才拿到的鎖,指令自己失敗(參數不對等)就還回去,續期的不還。`amounts`、`execution`、`allocations` 另要 args 帶 `team_config_version`(不用 `config_version`:api 那個名字是 workspace VERSION),值是 `manager/portfolio_config.json`＋`manager/amounts.ui.json` 的內容雜湊(`team_host.config_hash`,16 位 hex),所以回合的 `manager.py --apply`、換綁、刪策略、SSH 改檔都算到:沒帶回 `UPDATE_APP: 這台是團隊主機，存設定要先更新電腦版`、對不上回 `CONFIG_CHANGED`(最後一次經分派器存檔的就是現在這份時帶那人的名字 `設定已被 "〔名字〕" 改過，請重新載入`,否則 `設定已被改過，請重新載入`);同一人上一次存檔的 ack 還沒回到畫面就再存(帶的是那次之前的雜湊、設定之後沒再被動過)不算被別人改過。成功後在 `state/team_last_save.json` 記誰存、存前存後的雜湊,ack 多一欄 `team_config_version`(`_send_ack` 併 `team_host.ack_extra`)。檢查只在分派器這層,第一次綁定的內部存檔不經過。每個團隊指令照 S2 記 `team_command`,被拒的多 `refused`(錯誤碼)。新指令 `deploy_lock_release`(建立者〔強制放開〕,不拿鎖、不受鎖擋)。portfolio 回報在團隊模式多 `team_host: true`、`deploy_lock`(持有者 uid／name、since、renewed、release_at,沒人拿著是 null)、`team_config_version`(現在設定的雜湊);單人主機不帶。雲端回合(只有建立者開)在團隊模式加一道 PreToolUse(`agent_turn._deploy_lock_hooks` → `team_host.turn_lock_denial`):寫 `strategies/`、`manager/`(Write／Edit／MultiEdit／NotebookEdit)或 Bash 跑 `manager.py … --apply` 前以建立者拿鎖,被成員拿著就拒絕,理由英文、名字是 JSON 字串;團隊模式關著不掛。SSH 那條用 `python3 -m lib.deploy_lock acquire --uid <uid> --name-hex <名字的 UTF-8 hex>`(被擋結束碼 3;名字走 hex,不進 shell 也不進腳本內文,`acquire` 自己再濾一次 C* 字元,孤立代理字元不會讓寫檔失敗)與回測槽位 `python3 -m lib.deploy_lock backtest <策略檔.py> [參數]`(同時最多 2 支,flock 跟著行程走;沒設 `BLAVE_MODE` 時設成 `backtest`,已上線的策略經它跑也是回測、不寫 state.json;在同一個行程裡用 runpy 跑那支檔,不起子行程——agent_turn 經 team_host import 這支,`tests/check_turn_stop.py` 不准它的匯入圖裡有起行程的 code)。鎖是協調用的,不是安全邊界(鎖檔在 state/,blaveagent 寫得到)。單人主機(沒有 team_mode 檔、指令沒帶 `team: true`)行為、ack、回報逐位元組不變。開團隊模式要新 api(只有它會送 `team_mode` 帶 owner、`/ack` 收 `team_config_version`、`agent_portfolio` 收三個新欄位);舊 api 排的指令不帶 `team`、`ALLOWED` 也沒有 `team_mode`,機器走不進團隊路徑,所以這版先於 api 上線安全,api 什麼時候部署都行。開關一 `team_host_new` 與電腦版 `TEAM_ON` 要等這版 promote 到全機隊後才開。舊 runtime 收到 `team_mode` 會回 unknown command,api 重送前要看 runtime 版本。測試 `tests/check_deploy_lock.py`、`tests/check_deploy_lock_policy.py`(新,舊碼紅);`tests/check_runtime_atomic_file.py` 登記 `deploy_lock._write`(mkstemp＋replace,lib 複本沒有 atomic_file),`tests/check_state_read_retry.py` 登記 `deploy_lock._read`(cloud:壞檔當沒人拿著,鎖只是協調用;其他讀不到照丟、拿鎖失敗)。(workspace 那一半,不在這版)`references/cloud-handoff.md` 第 2.6 步:`get_ssh_access` 回了 `deploy_lock`(`uid`、`name_hex`;要 api L2 先上)時,每一步寫雲端主機前都重新拿一次鎖(順便續期)、在那裡跑回測走槽位;沒回這塊就照舊。

- **團隊主機的指令記操作者(spec team-shared-host-mvp-2026-12-08 §3.6、§14 S2;新 `runtime/team_host.py`)**:`command_listener.dispatch` 外面包一層 `team_host.dispatch`。指令帶 `team: true`(api 對團隊主機的每個指令都填,並覆蓋客戶端送的 `team`／`actor`)才算團隊指令:先在 `state/audit.jsonl` 記一行 `team_command`(`cmd`、`id`、`actor_uid`、`actor_name`),分派期間這條執行緒落的事件 payload 多 `actor_name`(`events.set_actor`;事件自己帶了就不蓋)。沒帶 actor 或 uid 不是正整數 = 建立者(`actor_uid` null、事件不帶名字)。名字只留可見字元(控制、格式字元如雙向覆寫與零寬字元丟掉,空白類併成一個空格)、截 20 字;進 agent 脈絡或拒收句包成 JSON 字串(L1 起由 `deploy_lock.label()` 負責)。沒帶 `team: true` 的指令(單人主機,客戶端自己塞 actor 也一樣)原樣交給原本的分派器,audit、事件逐位元組不變。已知:回 `Deferred` 的指令在背景執行緒落的事件不帶名字;api `agent_events` 的 payload 白名單要加 `actor_name` 才收得到;舊 api 不送 `team: true`,這版先上也只是走不到這段,api 什麼時候部署都行,開關一與 `TEAM_ON` 等這版 promote 後。測試 `tests/check_team_actor.py`(新,舊碼紅)。

- **切分稽核(runtime-1191-split-2026-12-09)F1、F3**:`account_reader` 在指令層宣告 `ACCOUNTS_CAPS` 之前不 import `lib/accounts`(`ACCOUNTS_READ`,跟指令層的宣告一起開),只讀原本那個帳戶:從沒凍住 `lib/accounts.py` 的 runtime 升上來的機器,磁碟上那個檔不會在拿著 `.env` 的程序裡執行。下面 C 那條的 90 秒整輪預算只在 Linux 雲端;Windows(沒有 SIGALRM)與電腦版 daemon(它自己給 180 秒)照舊每家各讀、每家最多 60 秒(有 SIGALRM 時),後面的交易所不會因為前面的慢而整輪不讀。測試 `tests/check_account_reader_gate.py`(拿掉任一修正會紅)。
- **切分稽核 F2**:`tests/check_secret_code_graph.py` 的 ③ 收緊:被 import、但這份 checkout 還沒有的 lib 檔,只認 `runtime/` 的 import、而且要列在 `PENDING_LIB`(現在只有 `lib/accounts.py`)、已經凍住;lib 或 manager import 不存在的檔、誤刪還被 import 的官方檔都會紅。`lib/accounts.py` 進來的那顆要拿掉這一列,不拿掉會紅。
- **只出 runtime(多帳戶 lib／manager 那一半還在分支 `int/multi-account-c-merged`)**:workspace 這邊只帶 `lib/venue_traits.py` 的 `venue_of`(runtime 那份要逐字相同)與 `lib/execute.py` 的 `portfolio_execution` 加總(這邊的 `_scoped_total` 固定回 0、不 import `lib/accounts`:main 的 lib 會先配到 1.1.190,那版沒凍住 `lib/accounts.py`,所以等 lib 那一半才換成 import;結果不變);`tests/check_secret_code_graph.py` 的 ③ 認「被 import、但這份 checkout 還沒有的 lib 檔」(凍住在前、檔案在後),另加一條:這種檔一定要已經凍住;下面三條提到的 `tests/check_multi_account_*` 跟著 lib 進來。配現在的 lib,這版照單一帳戶跑:不寫 `state/runtime_caps.json`、`account.json` 與回報不多欄位。

- **一台多個交易所帳戶 C 的 runtime 一半,`command_listener.py` 以外(spec multi-account-per-host v3 §16 C)**:`web_bridge` 啟動時寫 `state/runtime_caps.json`(`{accounts, runtime}`),只在 Linux 雲端、而且指令層宣告 `ACCOUNTS_CAPS` 時才寫——這版指令層還沒宣告,所以不寫,看門狗照舊只跑原本那個帳戶;回報的 `caps` 只在握手檔寫的是這版 runtime、lib 宣告 `ACCOUNTS_VERSION` 時才帶。`account_reader` 對每個新增帳戶用它自己的金鑰(標準名的視圖)讀,寫在 `account.json` 的 `venues`(以帳戶 id 為鍵,原本那個帳戶的 id 就是交易所 id;api E 批的契約),出入金游標與 ever_ok 也以帳戶 id 為鍵;單帳戶機器的 `account.json` 逐位元組不變。`portfolio_reporter` 在多帳戶機器上多帶 `trade_accounts`(名稱、一般／帶單、各帳戶自己的暫停 `{halted, at, reason, source, freeze}`、心跳、讀帳、帳戶守門、`identity_hash`＝交易所 uid 在這台機器金鑰下的 HMAC-SHA256 前 12 碼,uid 本身不送、單帳戶平倉結果),有 `allocations` 時多帶 `funded`;頂層欄位不變,頂層 `halt` 只講整機。`identity_hash` 的金鑰(Wei 12-09)是 `state/identity_key`:32 位元組隨機、0600、第一次回報新增帳戶時才建、不送出;檔案在卻讀不到就那一次不帶雜湊、不重建,只有檔案不存在才建新的;內容壞掉也不重建(Wei 12-09 裁定):不送 `identity_hash`,這台機器偵測換交易所帳號的功能一直關著,直到有人刪掉 `state/identity_key`,刪掉會讓每個帳戶的每日損益起點重算。`state/accounts_runtime_missing`(`{reason: runtime|unset, accounts}`)由回報轉成一次 `accounts_runtime_missing` 機器事件(P1),內容變了或清掉再出現才再送。`agent_turn` 的「下單狀態」列出自己暫停的帳戶,全部帳戶都暫停時講已暫停,任一帳戶的對帳器心跳新就算執行中。`hang_watch` 的函式多一個 `account`,路徑照 lib `p()`(指令層的巡檢迴圈還沒接)。`strategy_transfer.taken_check` 把只在 `allocations` 裡的名字也算佔用。複稽(multi-account-c-recheck-2026-12-09)後:建金鑰失敗(懸空連結、唯讀、磁碟滿、不支援硬連結)只是那次不帶雜湊,報告照送,不遞迴;`account_reader` 遇到 `lib/accounts` 還沒到(ImportError)不印 log、只讀原本那個帳戶;`lib/accounts` 拋其他錯誤時原本那個帳戶照讀,新增帳戶沿用上一份的 id、寫成 `ok: false`、`error.stage: accounts_lib`(出入金游標也留著),不會被平台當成解綁。稽核(multi-account-c-partial-2026-12-09)後:`account_reader` 整輪的讀取共用 90 秒預算(unit 的 `TimeoutStartSec` 是 120),每家最多 60 秒、時間用完的記成 timeout,照樣寫檔;標記檔讀不到而已經送過時當成沒變;下單狀態列出沒在跑、也沒暫停的帳戶。測試 `tests/check_multi_account_c.py` B、C、D、F、G、J(每段都做過倒回去會紅的檢查)。

- **一台多個交易所帳戶 B(spec multi-account-per-host v3 §16 B;幣安研究 binance-sub-and-lead-accounts-2026-12-08)**:`_binance_bind_check` 在 `/sapi/v1/account/apiRestrictions` 回 `IP_OR_KEY`(-2015)時,改問一次 `/fapi/v2/account`:讀得到而且 `canTrade` 是 true 就放行,ack 的 `code` 是新值 `FUTURES_ONLY`(`ipRestrict` 為 null、`spot` false、`futures` true);`canTrade` false 回 `TRADING_DISABLED`;沒有布林 `canTrade` 回 `UNKNOWN`;`/fapi` 也不通就照 `/sapi` 原本的拒收碼。網路、時鐘、限速、secret 錯不問第二次,限速冷卻兩支共用。為的是帶單組合的金鑰(官方:只能用在合約),它打不打得到 `/sapi` 官方沒寫,真金鑰還沒測。web 與電腦版都只特別處理 `NO_IP_RESTRICT`,新碼當成 OK 顯示。測試 `tests/check_multi_account_b.py` G(先紅後綠)。`runtime/venue_traits.py` 照 lib 那份逐字同步(多了 `venue_of`)。

- **一台多個交易所帳戶 A0(spec multi-account-per-host v3 §3.5、§16 A0;lib 那一半是同一條分支的多帳戶 A0／A 那幾顆,VERSION 合併時取號)**:`agent_turn._trading_amounts` 的金額改成各帳戶加總(同一份來源的 `allocations` 裡 `<venue>__a<n>` 的格子加上去,用 `exec_style._scoped_total`,壞格當 0),只分到別的帳戶、`amounts` 是 0 的策略在事實行裡才算有金額、不會被當成沒在跑去改;`exec_style.portfolio_execution`(沒有 `execution_default` 的舊設定)的加權也照加總算,跟 `lib/execute.py` 那份逐字相同。`secret_code.SECRET_CODE_FILES` 加 `lib/accounts.py`(reconciler、flatten 讀 `.env` 的單一入口,在密碼行程的 import 圖裡);**這版 runtime 要先於多帳戶 A0／A 的 lib 上線**,不然那支新檔在舊 runtime 上沒被凍住。沒有 `allocations` 的機器結果逐位元組不變。測試 `tests/check_multi_account_a0.py` ⑯(3)、`tests/check_exec_global.py`、`tests/check_secret_code_graph.py`。

## 1.1.190 — 2026-12-09

- **CTPro 送單路徑的 runtime 那一半(spec ctpro-desktop-2026-11-14 A／C 批;開關 `CTPRO_BROKERS` 在外殼、預設關,路徑檔沒寫就整段不作用)**:`<base>/credentials/ctpro_route.json` 加進憑證守門——`CRED_BASH_DENY_RE` 認 `ctpro_route.json`、Read／Edit 規則多一組 `ctpro_route*`;路徑檔裡的訊號資料夾每回合加 Read／Edit 規則,Bash／PowerShell 提到那個資料夾(任何斜線、大小寫、`/c/` 寫法)或 `Blave_TXF|MXF|TMF` 檔名一律拒絕,理由 `CTPRO_DENY_REASON`(`agent_turn.ctpro_bash_denied`)。`secret_code.SECRET_CODE_FILES` 加 `lib/ctpro_route.py`(三家 order lib 都 import 它)。`president_test_order` 在統一走 CTPro 時回 `ctpro_refused`、不登入。解除連接（`_cmd_credentials_remove`）解掉的正是走 CTPro 的那家時，路徑檔一起刪（`_drop_ctpro_route`），重綁從 Blave 直接送開始。路徑檔壞掉時，解除任一家台灣券商會把它改名成 `.corrupt`（壞檔會擋三家所有單，這是用戶的出口）。資料夾守門再收緊（稽核 12-07 P2-6）：連續斜線壓成一個（Python 字串的 `\\\\`）、展開 `%VAR%`／`$env:VAR`／`$HOME`／`~`、認 `/mnt/c/` 與 8.3 短檔名、`Blave_` 後接萬用字元也擋；拼接字串、先 cd 再相對路徑、`Join-Path` 仍擋不到（`CTPRO_KNOWN_GAPS`）；這樣寫進訊號檔的，lib 的篡改偵測會暫停（能安全往 0 改回時才改回）。**已知限制**：同一招也寫得進紀錄檔 `credentials/ctpro_signal.json`，agent 同時改訊號檔與紀錄時偵測不到（`RECORD_KNOWN_GAPS`）；能做到的最多是讓 Blave 看不到它改的口數，或逼 Blave 平倉，不能讓 Blave 自己加倉。第六輪複稽：`state/execution/` 進守門（`Edit(/state/execution/**)`），因為 `hold.*` 會讓對帳回合整段停跑；lib 那一半把篡改偵測也放進對帳器每 5 秒的輪詢、在 hold／重開機停單閘門之前。第七輪複稽 R13：`state/execution/` 的 Bash 守門拿掉、只留 Edit 規則——判斷寫入的方式會把 `2>/dev/null`、`2>&1` 這類讀取一起擋掉，而且開關關著、加密貨幣機也生效；偵測已經不靠 hold 擋不擋得住。R12（lib）：輪詢能安全往 0 改回時就改回、Blave 沒寫過的檔照樣移到旁邊，只有重開機停單時只偵測、只 HALT（原本一律只偵測，輪詢總是搶在回合前 HALT，改回走不到）。已知限制補一條：agent 用 Bash 寫 `state/execution/hold.*` 能讓 Blave 自己的對帳每次停最多 15 分鐘、可以一直續（篡改偵測在 hold 閘門之前，照跑）。第八輪複稽（lib）：同一次檢查有幾個商品被改時，先各自判斷、能改回的改回，最後只 HALT 一次，只要有一個沒改回就用「沒改回」那句（R14）；重開機停單時留在原處的檔，按〔啟動下單〕後被移到旁邊，原因句跟著改成「已移到旁邊」（`guard.reword_halt`，只改這個模組寫的那句、不會重建 HALT）；輪詢要查的券商改讀路徑檔的 venue、沒有路徑檔就直接結束，不再每 5 秒讀 portfolio_config。已知限制補一條：紀錄、鎖、計數檔一樣擋不住拼接寫法。第五輪複稽：`CRED_BASH_DENY_RE` 另認 `ctpro_*.lock` 與 `ctpro_busy_*.json`（篡改檢查的鎖與計數搬到 credentials，lib 那一半）。另一條已知限制：已經暫停（HALT）時，篡改只偵測、不寫回（凍結期間 Blave 不送任何單），那段時間被寫進訊號檔的口數 CTPro 照樣會送，要靠用戶在 CTPro 關掉交易開關。`president_connect.test_order_state` 認 `ctpro_refused`，不再落成 unknown。複稽 N1／N2／N6：Blave 寫過什麼的紀錄 `credentials/ctpro_signal.json` 一起進守門（Read／Edit 規則 `ctpro_*`、`CRED_BASH_DENY_RE` 認 `ctpro_signal.json`）；解除連接刪路徑檔時這份紀錄一起刪（`CTPRO_SIGNAL_STATE_PATH`）；`Blave_` 後接萬用字元那條只在有設資料夾的機器比對，`env | grep BLAVE_*` 這類不再被擋。lib 那一半走 blave-agent VERSION 2026-12-08-f。測試 `tests/check_ctpro_route.py`(新)、`tests/check_cred_guard.py`。

- **風格規則那句認新舊兩組回測成本標籤(`agent_turn._STYLE_RULES`)**:lib 2026-12-08-f 起回測輸出印 `Cost per side`／`Total cost paid`(舊 lib 印 `Fee Rate`／`Total Fees`),新 runtime 會配到舊 lib,句子兩組都點名;「中文寫「交易成本」,不寫「手續費」」照舊(spec blave-vs-general-fixes §5)。測試 `tests/check_reply_format_plain.py`。

- **模擬帳戶用語跟外殼對齊(`agent_turn`;走查 0174 TERMS 規則二,Wei 核准)**:外殼 0.1.74 把「模擬交易」改成「模擬帳戶」(`9c3754cf`)、en 記號 `tr.mode.paper` 改 `Paper`(`fddf29f6`),runtime 這邊沒跟。`_VENUE_NAMES` 的 paper 改 `("模擬帳戶", "Paper account")`(zh／en 都是 `cx.paperShort` 的 msgstr;`Paper` 是記號、不當帳戶名);上線現況那行「模擬帳戶:已連接／未連接」、規則句「真倉或模擬帳戶都算」「在模擬帳戶上跑穩的」、導航句「portfolio.venue=連接模擬帳戶或交易所」、`_SUGGEST_RULE`「模擬帳戶已連接」跟著改。「模擬盤」幾處沒動。workspace `references/portfolio-steps.md` 的「先用模擬帳戶」同批(blave-agent VERSION 2026-12-09-b)。測試 `tests/check_strategy_display_names.py`、`tests/check_deploy_prompt_010.py`(本來是紅的)、`tests/check_suggest_rule_026.py`。

## 1.1.189 — 2026-12-08

- **策略管理的績效數字快取落到 state 目錄(`portfolio_reporter._manager_strategies`,`state/portfolio_figures.json`;spec agent-reporter-rescan-cpu-2026-12-08 改動 1)**:timer、`.path`、`account_reader` 的 kick 每次都是新行程,行程內的 `_STRATEGY_FIGURES_CACHE` 永遠不中,每份回報都整份解析每支 `stats.json`(openclaw-59 192MB)只為四個數字。鑰匙改成 `stats.json` 的 `(st_mtime_ns, st_size)`,存算好的數字不存回測;策略刪掉就清;檔壞、讀不到、寫不進去都當空快取,回報照送。本機合成資料(174 支、194MB)單次 CPU 2.7 秒 → 0.16 秒(含直譯器啟動)。測試 `tests/check_portfolio_figures_cache.py`(先紅後綠)。

- **timer 的策略回報只解析要送的那幾支(`strategy_reporter.main` → `scan(outputs=False)`,`report_cache` 送之前才 `_read_outputs`;spec agent-reporter-rescan-cpu-2026-12-08 改動 2)**:marker 本來就不需要解析過的 `stats.json`／`scan.json`／`wf.json`,原本每輪照樣全解析。現在 marker 沒變的不讀;要送的、api 回 `missing` 重送的、圖片上傳失敗要退 base64 量大小的才讀,送出去的內容跟整份 `scan()` 一樣。manifest 每輪照送(TTL 續命)、帳本與 429／`missing`／永久拒絕語意不變、不新增狀態檔;`web_bridge`、`agent_turn` 的 `scan()` 照舊整份。本機合成資料單次 CPU 3.5 秒 → 0.29 秒。測試 `tests/check_strategy_reporter_lazy_outputs.py`(先紅後綠)。

- **策略檔的解析在行程內快取(`strategy_reporter._extract_cache`;spec agent-reporter-rescan-cpu-2026-12-08 改動 3)**:`web_bridge` 的變化偵測每 3 秒、`agent_turn` 每個 tool step 呼叫 `signature()`,每次都把每支策略檔整檔讀進來 `ast.parse`(openclaw-59 一核 18%)。只包 `_extract` 這一層(新生寬限、同名去重、`source.json` 照舊每次算);鑰匙是 `(inode, mtime_ns, size)`,POSIX 再加 `ctime_ns`——`lib/strategy.py` 改名會把舊 mtime 放回去,同長度的新名稱 mtime 與大小都不變;mtime 不到 2 秒舊(或在未來)一律重讀;命中回淺拷貝(呼叫端會往裡面加 `backtest`、`images`);不再出現的路徑清掉。本機合成資料 `signature()` 暖快取 40 毫秒 → 2.1 毫秒。`web_bridge` 與 `account_reader` 兩處成本註解改成帶條件的說法。測試 `tests/check_extract_cache.py`(先紅後綠)。

- **稽核 agent-rescan-cpu-fix 的 P2-1、P3-1、P3-2**:`_send_one` 送出前把 `images` 移到最後,timer(先附圖、送前才讀回測)和 web_bridge 收尾同步(先整份掃再附圖)送同一支時序列化結果逐字相同;api 的 `sig` 是 `json.dumps` 的 sha1,順序不同會被當成內容變了(`updated_at` 重蓋、工作頁丟掉那支的明細快取)。電腦版不用 `_extract_cache`:常駐程式與報告回合看 `BLAVE_AGENT_LOCAL`,對話回合(行程裡沒有這個 env)由 `agent_turn` 建 `LocalSink` 時關掉——工作區可能在 FAT／exFAT 或同步資料夾,同長度改名可能連 inode、mtime、大小都不變,又沒有 ctime 可分。`_EXTRACT_SETTLE_S` 註解改成 FAT12/16/32。測試 `tests/check_strategy_reporter_lazy_outputs.py` 第 2、4、5 項改比 `json.dumps` 字串、加第 8 項(兩條路徑字串相同),`tests/check_extract_cache.py` 加第 6 項(電腦版不快取),都先紅後綠。

## 1.1.188 — 2026-12-07

- **`stale_backtest` 的快取加上 workspace lib 會不會改名(`strategy_reporter.lib_renames`)**:原本只看 strategy.py 與 index.json 的 mtime／大小,lib 更新翻轉改名支援時,快取的「要重跑」一直留到那支檔案被碰過,選擇策略誤鎖(存檔不走快取,不受影響;整合稽核 rel-0172 B-4)。測試 `tests/check_stale_backtest_report.py`(先紅後綠)。
- **報告多兩欄給電腦版 0.1.71 留存 P1(spec retention-p1-2026-12-04 §2.2、§4)**:`can_wait_reduce` = workspace 的 `lib/portfolio.py` 有 `WAIT_REDUCE_MIN_SHRINK`(等新訊號時放行減倉的那一版 lib,快照也才有 `wait_reduce`／`wait_position`／`wait_amount`),啟動框的「等新訊號」說明照它換「只減不加」那句;`stale_backtest` = 程式在最後一次成功回測之後改過的策略名單(排序),「選擇策略」在勾選時就標出來。比對抽成 `strategy_reporter.backtest_stale`,存金額的 `STALE_BACKTEST`(`command_listener._stale_backtest_refusal`)與報告用同一支;`_version_code_hash` 改叫 `strategy_reporter.version_code_hash`。報告端照每支的程式檔與 index 的 mtime＋大小快取,沒變的不讀檔;先比 index 的雜湊,都不中才讀目前那一版的 blob。舊 runtime 沒這兩欄:啟動框用舊句、選擇策略不標(存檔照舊擋)。測試 `tests/check_stale_backtest_report.py`(新,報告與存檔逐例對答案)、`tests/check_stale_backtest_gate.py`。

## 1.1.187 — 2026-12-07

- **收集腳本的父行程列進凍住清單(`secret_code.SECRET_CODE_FILES` 加 `lib/collect.py`)**:`lib.collect run`／`try` 的父行程讀 `.env` 每一個值(含交易所金鑰)、把金鑰代入它送出的請求;agent 改得到 collect.py 就能讓它把金鑰送到任何地方(0.1.70 整合稽核)。它 import 的 workspace 檔(`lib/userdata.py`、`lib/winreplace.py`、`lib/data.py`、`lib/__init__.py`)本來就凍住;collect.py 裡原本用名字算出來的 `importlib.import_module` 改成靜態 import,`tests/check_secret_code_graph.py` 把它當入口一起追(先紅後綠)。

- **收集腳本的總開關改看外殼帶的 `BLAVE_USER_DATA`(`command_listener._collect_switch_on`、`_collect_env`)**:`lib/userdata.py` 的 `ENABLED` 改成讀外殼帶的 `BLAVE_USER_DATA=1`(電腦版 0.1.70 `shell/main.js` `USER_DATA_ON` 一處決定),原本讀檔找 `ENABLED = True` 的判法會永遠判關。常駐程式改看自己環境的 `BLAVE_USER_DATA`;起收集的父行程時另外帶上它(`lib.collect` 寫入要它),只給這一條:`_LOCAL_ENV_PASS` 不加,策略與報告跑的程式照舊拿不到(report_runner 父行程本身會繼承,它不 import lib.userdata,起的 run.py 用過濾後的環境)。雲端沒有外殼,照舊不跑。測試 `tests/check_collect_schedule.py`。
- **收集腳本的排程(`command_listener._fire_due_collects`,spec data-sources-scripts-2026-12-03 §8)**:電腦版掃 `userdata/ud_*/job.json` 裡啟用的,cron 用 `report_runner.cron_next` 在台北時間求值;第一次看到一支 job 時,上次跑(`runs.jsonl` 最後一筆,沒有就 `confirmed_at`)到現在有到期的格子就補跑一次(`catchup`,錯過幾格都一次),報告的「不補跑」不變;一次只跑一支(記憶體佇列、`collect-worker` 執行緒),跑超過 180 秒連子孫一起收(`_kill_tree`);起法 `python -I -c … lib.collect run`,環境帶 `BLAVE_COLLECT_JOB`、不帶 `BLAVE_SCHEDULED_RUN`、自己一個 session。每支 job 各自包 try,欄位先驗(cron 只收 ASCII 數字欄、分鐘欄單一數字,`enabled` 要是 bool,tz 固定不讀檔)。總開關看常駐程式自己環境的 `BLAVE_USER_DATA`(電腦版外殼帶;runtime 不 import workspace lib),關著整段不做事;雲端不做事。`report_activity().running` 把收集中的那一次算進去,`next_due_at` 不算收集的格子。測試 `tests/check_collect_schedule.py`。
- **排程執行緒不會再被一次例外殺掉(`_scheduler_loop` 的 `_fire_due_reports`／`_fire_due_collects` 各自包 try;`local_daemon.Daemon._keep_alive`)**:原本完整週期那一支 `_fire_due_reports()` 外面沒有 try,丟例外整條執行緒結束、策略 tick 跟著停到 app 重開。電腦版常駐程式改成監督式起這條執行緒:意外結束記 log、60 秒後以 `restart=True` 重起(不重做清 crontab、不再開 downtime／hang watch),連續失敗退避到 10 分鐘,次數寫進狀態檔 `daemon.scheduler_restarts`。測試 `tests/check_collect_schedule.py`。
- **雲端收件端擋用到用戶資料的策略(`strategy_transfer.missing_modules(…, local=…)`)**:非本機收件時,import `lib.userdata`／`lib.collect`(含 `from lib import userdata`),或用到 `fetch_userdata`／`align_userdata`,一律算不能搬,回現成的 `NOT_PORTABLE`。蓋住舊版外殼與外殼掃不到的寫法(id 用變數組出來);本機收件照舊。測試 `tests/check_strategy_transfer.py`。
- **收集排程讀 `runs.jsonl` 改走 `atomic_file.read_bytes`(`command_listener._collect_last_ref`)**:`lib.collect` 每次跑都 replace 這個檔,Windows 上讀到換檔那一瞬間的 PermissionError 會被當成沒跑過、改用確認時間算補跑,多補一次。測試 `tests/check_state_read_retry.py`。
- **達錢 TOUCHANCE 當台指期實盤的即時尾巴(desktop 0.1.70;spec touchance-live-tail-2026-12-03)**:新 `runtime/touchance_local.py` 是本機 daemon 的 `touchance_local` 指令(`local_daemon.LOCAL_ONLY`、外殼 `MAIN_ONLY_COMMANDS`,只有 Windows 電腦版本機):`check` 回 `Deferred`(最長 60 秒,背景跑 `lib/touchance_quote.py --check`;worker 在跑時改讀它的快照 `--check --snapshot`,同一台達錢不開第二個 session)、`start` 把 `wanted` 存進 `state/touchance_connect.json` 並起 worker 子行程(daemon 重開照 `wanted` 再起)、`stop` 先關 worker 的 stdin 讓它自己送 `LOGOUT` 再收、刪行情快照。worker 退出碼 4(pyzmq 沒裝好,`TC_NO_LIB`)不重啟,其他退出隔 10 秒重啟;殘留的 worker 由 `reap_orphan` 收掉。reporter 原樣帶出 `touchance_connect`。`command_listener._tw_quote_flag`:電腦版、Windows、`wanted` 三條都成立,live tick 子行程多帶 `BLAVE_TW_QUOTE=touchance`(雲端不放)。這個模組不 import workspace 的 lib(daemon 行程在 `check_secret_code_graph` 的閉包裡)。lib 那一半(`lib/touchance_quote.py`、`lib/data` 的來源清單與重疊段比對)走 blave-agent VERSION 2026-12-03-b。**補量已量(12-03,Wei 的 Windows)**:M2 夜盤——1K 會回形成中的那根、收盤後最晚 3.3 秒定案(取樣 5 秒,上限值)→ `GRACE_S` 5;只送一次 SUBQUOTE 一直翻得到新棒,重送回 `Success: Fail, ErrMsg: Already sub` 但資料照常 → 當成無害、不算錯誤;延遲遠低於 15 秒上限。M3——PING 每 20.0 秒、零偏差 → `PING_DEAD_S` 60。M9——達錢比 Blave 多的分鐘全是量 0 的空棒(沒成交也補棒,Blave 跳過)→ Wei 改裁:量 0 的棒寫進快照前就丟掉,跟 Blave 一致(重疊段比對同一個口徑)。丟掉之後夜盤沒成交時最後一根會變舊,所以快照另記 `raw_last_label`(丟空棒之前、已收盤的最後一根),lib/data 判 `lag` 看它:沒成交不算 lag,達錢真的停了照樣抓得到。**未驗**:M2 的日盤與跨整點、M5(重開達錢 port 會不會變;先寫死 51237)、M6(開著沒登入時 LOGIN 回什麼;先歸 `TC_NOT_RUNNING`)、M10(同一台達錢兩個 session 會不會互踢)、V2／V3 真資料逐根與訊號比對、A2b 群益／統一實際快照的重疊段相符率。測試 `tests/check_touchance_local.py`、`tests/check_touchance_quote.py`、`tests/check_shell_touchance.js`。
- **達錢籌碼跟 1 分 K 一起出(Wei 12-03;lib,走 blave-agent VERSION 2026-12-03-d)**:worker 把每根 1K 的 `UpVolume`／`DownVolume`／`UnchVolume`／`UpTick`／`DownTick`(量 0 的空棒照樣丟,初次登入補的兩天也有)與 REALTIME 推播的 `TotalBidCount`／`TotalBidVolume`／`TotalAskCount`／`TotalAskVolume`(每分鐘取最後一筆,重送的推播以 PreciseTime＋值去重,只從上線那天起累積)寫進 `state/touchance_chips_TXF/<UTC 日>.json`,一分鐘一列、帶日夜盤標記;`lib/data.fetch_twfutures_touchance_chips` 讀,`total_*_delta` 每盤開盤重新起算。REALTIME 在登入後訂一次、換月跟著換(白名單內的 SUBQUOTE),只給籌碼用,存活照舊只看 1K。上漲／下跌量照達錢定義、沒跟 Blave 內外盤比對過;五檔、內外盤旗標、未平倉都不碰。測試 `tests/check_touchance_chips.py`(新)、`tests/check_touchance_quote.py`。
- **達錢上漲／下跌量補全部歷史(Wei 12-03;lib,VERSION 2026-12-03-e)**:首次連上後,worker 一天一天補到達錢最早那天(2016-10-01),寫進同一批每日籌碼檔(委買委賣四欄留空)。**只在盤外跑**(13:45–15:00、05:00–08:45、週末;平日休市日以「輪詢正常但 30 分鐘沒有新棒」判斷),盤中完全不送 HOT 的 SUB／UNSUB。每步一個請求、間隔真的是 0.3 秒(主迴圈只睡到下一個請求;12-03 探測翻一頁約 30 毫秒),全段約 66,000 個請求 ≈ 6 小時的盤外時間:平日一天有約 5 小時盤外、一個週末約 50 小時,開著電腦過一個週末就補得完。補歷史的請求失敗(逾時、被拒、回壞資料、寫檔失敗)由它自己接住,退避 60→120→300→900 秒,不重連、不碰實盤連線,也不把那天當成沒資料;同一天連續失敗 5 次記進 `failed`(缺口)先跳過,下次起來優先重補。空頁照 probe 重試 3 次、每次等 2 秒。進度 `touchance_chips_TXF/_backfill.json` 記 `oldest`、`newest`、`failed`、確認沒資料的平日,每次起來先補 `newest` 到昨天的缺口(電腦關了幾天),再往更舊的補;進度檔與籌碼檔寫入前 fsync。每次 UNSUB 前現算實盤正在用的月份,相同就不退。同一個 worker 只有一條。用連續近月代號 `TC.F.TWF.FITX.HOT`(M11 12-03 量到:2016-10-03 起每天都有 1K 與 Up／Down／UnchVolume,結算日 13:30 收盤後換次月、15:01 走次月,跟 Blave 規則一致;無後綴的 `TC.F.TWF.FITX` 沒有夜盤、不是近月,不會用到;`HOT1`、`00` 查商品資訊 OK 但沒有 K 棒;2016-10-03 之前沒量,靠「連續 30 天沒資料就算完」收尾),每根照自己的序列月判斷(Blave 換月規則);某個平日代號沒資料(OK 但 0 根)就那天改從月份合約拼接(結算日到期月到 13:30、次月從 15:01),連續 3 個平日都這樣、而且月份合約真的有資料才固定改用月份合約;年月一律從時間算(不經一位數年份的代號,2016 起都對)。只有代號與月份合約都「OK 而且 0 根」才算沒資料;連續 30 個日曆日都沒資料、或補到 2016-10-01 就算完。`fetch_twfutures_touchance_chips` 的 `attrs` 給實際覆蓋的 `covered_from`／`covered_to`、缺口清單 `gaps`,`history_complete` 只在補到最早而且沒有缺口時才是 True;`start=None` 只讀最近一年(逐檔讀成 float32 再接起來),全歷史要帶 `start`。全段約 185–210 MB。
- **稽核 12-03 的 P2 一起修**:達錢 `lag` 的 `raw_last_label` 只在夜盤用,日盤看最後一根有量的棒(超過 `_TOUCHANCE_LAG_S` 90 秒就 lag,空棒一直來也一樣);「夜盤凌晨算前一天」收成 `twf_feed.session_open` 一個函式(籌碼的盤別、lag 的開盤下限、休市查日曆共用,原本兩處用 05:06、一處用 05:00);電腦版鎖檔退回原本那份,只為 pyzmq 換 `WORKSPACE_LOCK_FOR`(pyzmq 沒有間接相依;python-dateutil、soupsieve 等不升)。
- **重疊段比對,三家共用(`lib/data._label_match`;這一條在 lib,寫在這裡是因為它改到群益、統一現有的真錢訊號路徑,雲端群益主機也吃得到)**:每一家(達錢、統一、群益)的快照在補尾巴前,先跟 Blave 重疊那段的整根比收盤價:重疊 10 根以上、相符率低於 60% 就以 `label_mismatch` 退到下一家(最後是 Blave)。正常情況下群益、統一的行為不變(量過的口徑本來就逐根相同;統一的量多約 0.6% 不比)。價位檢查 `price_mismatch` 從只查群益改成每一家都查。**`label_mismatch` 也會觸發 `tw_feed_fallback`**:退到 Blave 持續 300 秒就送一則,雲端群益的用戶會在 TG 收到「群益的台指期即時行情斷了」。另外每一家在「快照壞了／過期」或達錢 `lag` 要被放棄之前,先問一次 Blave 的交易日曆(3 秒、不重試;拿不到當交易日):日曆說休市就整輪當休市、不算斷線(颱風假等 `in_session` 不知道的休市日)。這兩條的門檻要等 A2b(群益含雲端主機那份、統一各一天實際快照,1m／5m／60m、日盤夜盤)量到 ≥95% 才算定案。

## 1.1.186 — 2026-12-03

- **`lib/userdata.py` 加進 `secret_code.SECRET_CODE_FILES`(凍住)**:接資料批 1 讓 `lib/data.py` 在模組層 `from lib.userdata import UserDataNotHere`,帶券商密碼的行程(reconciler、flatten、統一／群益／永豐 worker、電腦版常駐程式)載入 `lib.data` 時跟著跑它,但它沒凍:agent 改得到一支會在拿得到密碼的行程裡跑的檔(稽核 2026-11-19 M1 同一類)。凍住後 Edit 規則與 Bash 減速帶都擋寫入;agent 照 references 用 `python3 -m lib.userdata …` 寫資料照樣放行。測試 `tests/check_secret_code_graph.py`(舊碼紅)、`tests/check_secret_code_guard.py`。

## 1.1.185 — 2026-12-03

- **重開後統一、群益帳戶列不再誤報串接失敗(`president_connect`／`capital_local`:`local_info` 加 `worker_started_at`、`local_tick` 看第一份好快照)**:重開電腦後 worker 還沒寫出新快照那段,帳戶讀到舊快照,畫面寫「串接失敗」＋lib 的工程英文。外殼改從這支 worker 起來的時間算寬限(沒在跑是 `null`;舊外殼不讀,行為照舊);沒寫過好快照就連續自動重生的不重新起算,寫過好快照、補交憑證或停再開才重算。worker 不是由開通那條路拉起的(補交憑證、自動重生),第一份 `ok: true` 且 `read_at` 不早於這次啟動的快照叫一次 `_ready()`,不用等下一輪帳戶讀取的 60 秒。測試 `tests/check_president_local_ready.py`、`tests/check_capital_local_ready.py`、`tests/check_shell_tw_restart.js`。

## 1.1.184 — 2026-12-03(只讀的指令不再掛上別條對話的策略卡;讀後跑程式不漏卡)

- **只讀的 shell 指令不再算「這一輪碰過那支策略」(`agent_turn._touched_strategies`)**:`cat`／`sed -n`／`grep`／`ls` 這類 `_bash_kind` 判成 files／docs／status 的指令不進 strategies chunk 的 `touched`。web 結果卡照 `touched` 認哪一條對話做的:兩條對話並行、一條改了策略,另一條只是讀過它,讀的那條也掛上「改了程式碼」或回測卡(電腦版 0.1.67 Wei 實測的同一個洞;電腦版那半在 `shell/renderer/results.js`)。寫檔、跑回測、`sed -i`、heredoc 寫檔、`cp` 照舊算。web 的還原鎖另外看工具摘要裡的路徑,一般讀取照樣上鎖;例外是策略名長到摘要被截斷(約 27 字以上)時,用 `cat` 這類指令只讀不再上 web 鎖,要等那一條真的動手改(Edit/Write)才鎖(稽核 B2,web 端補洞另議)。同一版另修 `_bash_kind` 只看第一段的舊誤判:指令頭是讀、後面才寫的(`cat a > S`、`cat S; mv x S`、`ls d && cp x S`、`| xargs sed -i`、`find -exec sed -i`／`-delete`、`awk -i inplace`、`&& git checkout -- S`、`| tee`)改判 `strategy_write`／`file_write`,不再報成「找檔案」、也不會從 `touched` 消失(稽核 B1)。測試 `tests/check_tool_kind.py`(舊碼紅;含變異測試)。隨下一版 runtime 帶。
- **`_bash_kind` 兩個誤判(0.1.68 整合稽核 P2-1、P2-2)**:(1) 指令頭是讀、後面跑了看不到內容的程式(`cd strategies/m && ls && python3 strategy.py`、`cat notes.md && python3 tmp/edit.py m`、`; bash x.sh`、`| xargs python3 …`、heredoc／`-c` 本文在寫檔)不再判成 files／docs／status,改 `unknown`,這支照樣進 `touched`、卡片出得來;狀態列那一步從「正在找檔案」變「正在處理」。只整理輸出的 inline python(`cat x.json | python3 -m json.tool`、只讀的 `-c`／heredoc)照舊唯讀。(2) 切段與重導認引號、註解、反斜線(`_mask_quoted`、`_shell_segs`):`grep -nE 'install|patch|touch' S`、`grep -n ">" S`、`git stash list／show` 不再判成寫入;引號沒收完就照舊切段。`bash -c '…'` 裡面照樣切段;ssh 引號內的複合指令整段分類(原本只看到第一個 `&&` 前,判「連雲端主機」)。順帶補判成寫入的少見寫法:`cat a>S`、`&> S`、`| sponge S`、迴圈與子殼裡的寫入、`xargs sh -c`／`find -exec bash -c` 的寫入、`git -C . checkout`、`git switch`。測試 `tests/check_tool_kind.py`(舊碼紅;含變異測試)。

## 1.1.183 — 2026-12-02(寫在工具呼叫前的回覆不再被收走)

- **寫在工具呼叫前的整份回覆,收尾只剩一句「請從上面的按鈕選一個」時接回來(`agent_turn.recall_withdrawn_reply`、`_may_be_reply`;`WebSink`／`LocalSink`／`TelegramSink` 的 `on_tool` 與 `finalize`)**:電腦版 12-02 實測,上網找加密策略點子那一輪,模型把四個點子＋`<answers>`＋`<await/>` 寫成一段後接三個 `browser_close`,`on_tool` 把它當旁白收進思考過程,最後再補一句短的;泡泡只有那一句,沒有點子也沒有按鈕。`_NO_NARRATION` 的規則模型沒照做,旁白補位(e2e029)只在最後一段剝完是空的才動,兩道都沒接住。現在 `on_tool` 收走的段落只要帶 `<await>`／`<answers>` 而且有字,原文另存一份(`_withdrawn_reply`,最近一段帶標記的為準,沒標記的旁白再長也不存、不會蓋掉它;`_last_status` 的語意不變);回合結束時最後一段命中 `dangling_reference`(有工具呼叫、200 字內、指向上面),就把存下的那段接在最後一段前面,再照原流程抽標記:按鈕畫得出來、`awaiting` 照標記、歷史存完整內容。接在前面不取代。純長度不算數:「參數如上述設定」這種正常短句不會把回合開頭的計畫旁白接回來。旁白補位已經把同一段當成最後一段時不再接(不然同一句出現兩次)。接回的段落先截掉續寫的假對話。被 Stop 的回合不接。`_DANGLING_REF_RE` 補「上面的／上方的按鈕」、「從上面的 選項、清單、列表、點子、方案」、這幾個詞後面四個字內接 選／挑 或緊接 中／裡,以及 `buttons／options／choices above`(事故那句原本不命中;「上方的選項鏈」「上方的方案比較保守」不命中)。契約補在 `references/turn-events.md` 的 `done` 節。接回時 log 多一行 `dangling_reference recalled`(只有長度與字樣)。網頁系 sink 另把接回的原文補送一次 `text`:api 的歷史只收 `text`、不認 `text_replace`,所以雲端網頁重載後內容都在,但順序是短句在前(畫面當下與 session.db 是點子在前);要順序一致得 api 的 fold 認 `text_replace`,另案。測試 `tests/check_reply_recall.py`(舊碼紅 14 條)。
- **`local_daemon` 的 Bitunix 註解拿掉「外殼還沒列」那半句(只有註解,行為不變)**:放行條件照舊是 `venue_traits` 的 `bitunix` `verified_modes`;電腦版連接框何時列 Bitunix 跟外殼版本走。隨下一版 runtime 帶,不必單獨發。

## 1.1.182 — 2026-12-02(換帳戶偵測:帳本基準不再丟掉交易所帳號)

- **第一次存金額寫的帳本基準不再丟掉綁定時記下的交易所帳號(`command_listener._write_fresh_ledger_seed`)**:綁定時 `book_account_check` 把帳號 id 記進 `manager/ledger_seed.json` 的 `venue_account`,接著第一次存金額整份重寫成 `{seeded_at, symbols}`,id 就沒了;之後換成另一個帳戶的 key 被當成「沒有紀錄」,不重置帳本、不 HALT,舊帳本拿去對新帳戶下單。現在重寫時保留 `venue_account`(同 lib `seed_ledger`),連同先前解除綁定留下的 `venue_reset`;seed 讀不到(檔案正被占用)就整次存檔回 `SAVE_FAILED`,不寫出沒有帳號紀錄的基準。lib `_auto_baseline`、`seed_ledger` 同一個洞走 blave-agent VERSION(2026-12-02-e),兩邊各自獨立、沒有出貨順序。測試 `tests/check_baseline_keeps_venue_account.py`(舊碼紅)。

## 1.1.181 — 2026-12-02(Bitunix 正式接上,已上架未公開)

- **Bitunix 正式接上:單向、雙向持倉都開放(`venue_traits` 的 `bitunix` `verified_modes` = `("one_way", "hedge")`,lib 與 runtime 兩份同改)**:真帳 R0–R10／T1–T13(11-28、29)與 P1–P7(12-01 全倉、12-02 逐倉)兩種持倉模式都過。runtime 這邊因此:`local_daemon` 放行 `BITUNIX`,`command_listener._LOCAL_KEY_CHECKS` 收 `BITUNIX_API_KEY`／`BITUNIX_SECRET_KEY`(寫入前用 `lib/account_bitunix.get_equity` 讀一次帳戶)、`_VENUE_NAMES` 有 Bitunix;`account_reader` 讀得到 Bitunix;`turn_stop.MONEY_ARGV` 認 `order_bitunix`;`secret_code.SECRET_CODE_FILES` 補兩支 lib;`strategy_reporter._PRICE_FETCHERS` 認 `fetch_bitunix_kline` 是加密價格來源(workspace 的 `manager/wait_for_bar` 同步)。倉位停損停利觸發時平當下部位、清單張數只是顯示,所以加減倉後**不重掛**(`venue_traits` 不標 `fixed_qty_stops`)。全倉、逐倉同樣支援:保證金模式是用戶帳戶裡每個交易對自己的設定,Blave 不替用戶切換;全倉、逐倉都量過(BTCUSDT、最小量,單向與雙向)。電腦版連接框、聊天綁定(`lib/venue.py` `VENUES`)、web 連接選單另外排,這顆沒開。測試 `tests/check_bitunix_lib.py`、`tests/check_venue_traits.py`、`tests/check_restart_stop_order_gate.py`。

## 1.1.180 — 2026-12-02(desktop 0.1.66:外匯日線只能回測、存金額擋回測後改過的策略、bt_flagged chunk、live chunk 摘要列不再 413)

- **外匯日線只能回測(spec agent-fx-cnstock-daily-2026-11-29;lib `fetch_forex_price` 走 blave-agent VERSION)**:`strategy_reporter._PRICE_FETCHERS` 加 `fetch_forex_price → forex`、`_MARKETS` 加 `forex`;`command_listener._fx_refusal`:選進下單設定的策略只要引用 `fetch_forex_price`(當濾網也算)就拒存,不看金額、交易所、模擬交易(`FX_NO_LIVE`);`portfolio_reporter`:用到外匯價格的策略不送 Type C 預覽與回測預覽,`strategy_quote_ccy` 對 `forex` 回貨幣對後三碼(`USDJPY=X` → JPY)。**出貨順序:api(STRATEGY_MARKETS／STRATEGY_KINDS 加 forex)→ 這版 runtime → workspace lib**;runtime 先上時沒有 fetcher 可引用,無害。測試 `tests/check_forex_daily.py`、`tests/check_price_fetchers.py`、`tests/check_tw_stock_bar_calendar.py`。

- **存金額擋「程式在最後一次成功回測之後改過」的策略(`command_listener._stale_backtest_refusal`,新碼 `STALE_BACKTEST`;spec agent-no-synthetic-klines §4.3)**:被拒的回測(偷看未來、END 釘死、換月遮罩)不寫新的 stats.json,舊的 v1 還在選擇策略框裡,配了金額 live 跑的卻是被拒的 v2。這次才從沒金額變成有金額的策略,`strategy.py` 要對得上 versions index 的 `current`(或 index 裡存過的任一版,涵蓋對話裡改過名、index 還是舊雜湊的),對不上就拒;不看綁哪個所,模擬也擋。唯讀、不載入 workspace 的 `lib.strategy`(跟 `_refresh_plan`／`_file_is_version` 同一套讀法)。沒出過版本、index 讀不到、Type B 不判。網頁與電腦版畫面句同輪出,對不到的碼兩邊照原句顯示。
- **回合收場送 `bt_flagged` chunk(`agent_turn.iterate_turn_end`、`bt_flag_chunks`;spec 同上 §6)**:lib 的 runner 在回測沒有成功的 lib fetch(`no_source`)、或交易價不在這次抓到的 lib 價格裡(`nomatch`)時記進這一輪的迭代帳,收場前讀出、一筆一則(最多 20)、先於 `auto_iter`;收場的靜默重跑不算。只有有迭代帳的回合(電腦版、雲端網頁)送得出;Telegram、排程、報告回合量不到。api 白名單先上(api `b2b57cc4`)。
- **`venue_traits` 的 `fixed_qty_stops` 說明補上 `resize_protective_orders` 的介面(`was_qty`、`on_each`、partial)**:只有說明字,兩份同改,runtime 沒有程式讀它。
- **`venue_traits` 加 `fixed_qty_stops`(StockCoin;lib 與 runtime 兩份同改)**:標記「停損／止盈照掛單當時的數量、不跟倉位」的交易所,給 workspace 的 `lib.venue_wiring.resize_protection` 讀(倉位大小變了就把 lib 掛的停損照新數量重掛)。runtime 這邊沒有任何程式讀它,只為維持兩份逐位元相同(`tests/check_venue_traits.py`);隨下一版 runtime 帶,不必單獨發。
- **live `strategies` chunk 兩層砍完仍超過 api `/report` 上限時不再 413(`strategy_reporter.live_chunk`、`_summary_row`、`_LIVE_CHUNK_SEND_MAX`;呼叫端 `agent_turn._maybe_push_strategies`、`web_bridge._sync_strategies_locked`)**:原本兩層只砍 `backtest` 裡的陣列,砍完不再量就送;重量在 `code`(每支最多 100,000 字,中文一字 6 bytes)、`scan`、`wf`、`versions` 時整包超過 api 的 `REPORT_BODY_MAX`(2,097,152 bytes),網頁工作頁回合中收不到任何清單更新(48 支各帶 30KB 程式碼,第二層砍完 2.88MB)。兩層照舊從 1.5MB(`_LIVE_CHUNK_BUDGET`)開始砍,一個位元都沒變;砍完不超過 `_LIVE_CHUNK_SEND_MAX`(2MB 減 4KB,2,093,056 bytes)的照舊整包完整物件送出,所以第二層砍完落在 1.5MB 到約 2MB 之間、今天 api 收得下的 chunk 行為不變。只有超過這個門檻(今天會被 api 拒收)的才往下降:先把這一輪沒碰過的策略(不在 `touched` 裡)縮成摘要列,還是超過就全部縮成摘要列。門檻留 4KB 是因為實際送出的 body 只比 `json.dumps(chunk)` 多 `WebSink` 補的 `session_id`(api 限 64 字,最多 82 bytes);`touched` 在量之前就放進 chunk,`web_bridge` 不加欄位。摘要列只帶 `name`、`display_name`、`status`、`is_portfolio`、`renamable`、`type`、`market`、`market_hint`、`source_marketplace_id`、`has_backtest`、`has_trades`,加上從 `backtest.symbol` 提到頂層的 `symbol`;策略本來沒有的欄位整個省略,不送 null。它比 api `agent_strategies._summary_fields` 少 `has_scan`、`sig`、`updated_at`,不是同一個形狀。網頁沒有 `code` 的列有抓過的完整物件就拿來補、沒有就不動開著的主面板(`renderStrategies`),回合結束後照舊補抓快取。這一輪碰過的策略在第一步維持完整物件,開著的那支照舊即時重畫。全部縮成摘要還放不進門檻(幾千支策略或異常長的顯示名)就回 `None`,兩個呼叫端不送、記一行 stderr;`web_bridge` 照舊先寫快取;回合中那條照舊收下新的清單簽章,不每步重掃。`has_backtest`、`has_trades` 照舊在任何砍層之前算好。已知代價只落在原本會 413、一張卡都拿不到的人身上(讀網頁程式碼推論,未實跑;要網頁配合才收得掉,runtime 不依賴):摘要列沒有回測時間與程式碼指紋,網頁結果卡拿它當下一輪的基準時,沒點開過的策略下一輪被碰到可能多出一張「回測」卡;回合中點開一支只有摘要列、快取裡還沒有的新策略,會先看到讀取失敗與〔重試〕,回合結束補抓後正常。電腦版與 App 不讀這份 chunk。測試 `tests/check_live_chunk_summary_tier.py`(1.5–2MB 區間、門檻剛好與多 1 byte、64 字 `session_id` 的實際 body;舊碼紅)。

## 1.1.179 — 2026-12-01(live strategies chunk 砍欄位前補 has_backtest、has_trades)

- **超過預算的 live `strategies` chunk 不再讓網頁工作頁把整份清單當成沒回測(`strategy_reporter.live_chunk`)**:chunk 超過 `_LIVE_CHUNK_BUDGET`(1.5MB)時第二層會砍掉每支的 `backtest.daily_returns`,而 chunk 裡的策略不帶 `has_backtest`,網頁沒這個布林就自己看 `daily_returns`,於是策略組合與自動下單蓋上〔新增策略〕(長歷史台股 Type C 五、六支就到門檻)。現在砍之前先替每支補 `has_backtest`、`has_trades`,口徑同 api `agent_strategies._summary_fields`(非空 list);沒超過預算的 chunk 也帶。網頁本來就優先讀 `has_backtest`,不用改;`has_trades` 在 chunk 清單上只影響埋點 `trade_strat_open` 的 `dest`。電腦版不讀這份 chunk 判回測,行為不變。砍完第二層仍超過 api 2MB 會 413 的洞沒動。測試 `tests/check_live_chunk_flags.py`(舊碼紅)。

## 1.1.178 — 2026-12-01(cloud save checks)

- **雲端存金額的合約代號與美股檢查從出貨起一直沒作用(`command_listener._SaveReads`、`_venue_symbol_refusal`、`_us_signal_refusal`)**:兩道都在 bridge 行程內 import `lib.order_<venue>`／`lib.stock_perps`,雲端 bridge 的 venv(`/opt/blave-agent/venv`)沒有 `requests`,一律 ModuleNotFoundError、記一行 not judged 就放行(29026 唯讀量到);VENUE_SYMBOL、US_SYMBOL 的名稱與 Binance 判斷、US_VENUE 都沒擋過。現在一次存檔只起一個 workspace python 子行程(`_workspace_python`,同 `_read_bind_account_ids`)把兩道一起判完,共用原本 5 秒額度;逾時用 `_kill_tree` 連同孫行程一起砍(Windows venv launcher 的直譯器是孫行程),先印完的結果照用;結果行逐行驗型別,格式不對的丟掉記 log,不讓存檔失敗;子行程起不來、出錯、逾時照舊不判就放行。自訂交易所的 lib 不再跑進持有金鑰的行程。電腦版 venv 本來就有 requests,原本有作用,行為不變(多起一個行程,本機量 1.3–1.5 秒)。Windows 逾時砍樹待 uid=1 測試機實機驗。測試 `tests/check_venue_symbol_save_gate.py`、`tests/check_usstock_save_gate.py`(bridge 行程 requests 不可 import 的情境,舊實作紅)。

## 1.1.177 — 2026-11-29(desktop 0.1.65:Codex token 失效認成要重新登入、Windows Codex 不再解析到 Store 版 pwsh、永豐審核中不閃登入中)

- **Codex refresh token 失效也算 `needs_login`(`codex_engine._NO_CREDENTIALS`、`_upstream_status`、`run`;uid 34832,desktop 0.1.65)**:舊版 Codex 留下的 `~/.codex/auth.json`、refresh token 被新版 Codex app 輪替掉,0.166.0 的 `codex exec --json` 送出 `error` 與 `turn.failed` 都是 `Your access token could not be refreshed. Please log out and sign in again.`(沒有狀態碼),原本退成 `not_started`「這一輪沒有跑起來」、沒有登入卡。現在認 `access token could not be refreshed`(`login/src/auth/manager.rs` 五句 REFRESH_TOKEN_*_MESSAGE 都含)與 `auth error code: invalid_jwt`(Codex 自己 unauthorized recovery 做完還 401,`core/src/client.rs handle_unauthorized`):串流裡的 `error` 命中、而且沒有工具還開著就收掉子行程(同 Missing bearer 那條);有工具開著(refresh 可能在回合中途失敗)就不殺,等工具與回合自己結束——殺掉 Codex 會弄斷工具的 pipe。`turn.failed` 帶這些字樣也回 401 → `needs_login`,電腦版畫〔登入 Codex〕卡;有工具跑過的照舊判 `partial`(`_fault_code` 收據優先)。電腦版連結偵測不變(照舊只看憑證檔,不打網路驗 token)。本機用 0.166.0 真執行檔＋假 HOME 的過期假憑證實跑過:新碼 401／needs_login、舊碼 None。測試 `tests/check_codex_engine.py`(舊碼紅;工具開著時不提早收也釘住)、`tests/check_shell_codex_relogin.js`(新:needs_login → 〔登入 Codex〕→ `codex login` 整條鏈)。
- **Windows 上 Codex 引擎每條 shell 指令都被拒(`CreateProcessAsUserW failed: 5`)(`codex_engine._without_windows_apps`,`run` 呼叫;電腦版 0.1.65)**:codex 0.166 在 Windows 用 `which("pwsh")` 沿 PATH 找 shell、找不到才用 `powershell`(`shell-command/src/shell_detect.rs` `get_powershell_shell`),裝了 Store／MSIX 版 PowerShell 的人會解析到 `%LOCALAPPDATA%\Microsoft\WindowsApps\pwsh.exe` 執行別名,unelevated 沙盒的 restricted token 開不了它(openai/codex #35871 是同一個 bug;uid 34832 關掉該別名後正常)。上游換掉 Store PowerShell 的備援只給 elevated／MXC,restricted token 刻意不換(`core/src/tools/runtimes/mod.rs` 測試 `leaves_legacy_restricted_token_backend_alone`),設定檔也沒有指定 shell 的鍵。現在 Windows 上 spawn codex 前,給 codex 的 PATH(鍵名不分大小寫)裡屬於 WindowsApps 的項——`%LOCALAPPDATA%\Microsoft\WindowsApps` 與它底下的子目錄、正規化後結尾是 `\AppData\Local\Microsoft\WindowsApps` 或在它底下的(蓋 8.3 短檔名與 LOCALAPPDATA 重導)、`%ProgramFiles%\WindowsApps` 底下的——**只有該目錄裡真的有 `pwsh.exe` 才拿掉**,codex 改找非 Store 的 pwsh 或 System32 的 `powershell.exe`。沒裝 Store pwsh 的人 PATH 一字不變。有裝的人,那一項整個不見:codex 在沙盒外啟動的用戶自設 stdio MCP server(`~/.codex/config.toml`)與 agent 的 shell 都吃這份 PATH,靠同目錄 Store 別名(如 Store 版 `python`)跑的 MCP server 會啟動失敗。隨包 codex(`~\Blave\codex`)與 venv(`~\Blave\venv`)不在 WindowsApps。只動子行程環境,不改用戶系統設定;macOS／Linux 不變;雲端機隊不跑 codex。openai/codex #60397 是反例:同樣從 PATH 拿掉 WindowsApps,那台 Win10 Home 改選 5.1 後指令仍約 75 秒無輸出失敗,所以這個修法不保證每台都好。**實機驗證待做**(uid=1 Windows 測試機裝 Store pwsh、別名開著,先重現 error 5 再看修正後選到哪顆 shell、指令能不能回;要 Wei 同意),沒過不進 main。測試 `tests/check_codex_engine.py`。
- **永豐審核中不再每 3 分鐘閃「登入中…」(`sinopac_connect.run_probe(review=True)`)**:`run_sim_test` 審核期間每 `SIM_CHECK_EVERY_S` 查一次簽署,原本走一般 `run_probe`,先把 probe 標 running 再 push,電腦版與網頁的態判斷都把 probe running 排在 sim review 前面,於是 s-review 短暫跳成 r-login。審核那幾次查簽署改成不標 running、不在開頭 push,結果照舊寫回 probe 段(reset,不留上一次的 retry_at);〔確認登入〕〔再查一次〕的一般 probe 照舊標 running。網頁 `sinopac_connect.js` 不用改,雲端主機換到這版 runtime 就好;電腦版 0.1.65 另在 `spRunning` 讓審核中的 probe running 維持 s-review(舊 runtime 的主機也不閃)。測試 `tests/check_sinopac_local.py` 8、`tests/check_shell_sinopac_view.js`。

## 1.1.176 — 2026-11-27

- **永豐憑證檔補進 Bash／PowerShell 守門(`agent_turn.CRED_BASH_DENY_RE`;第十二輪安全稽核 agent-core N1)**:原本只認群益、統一的檔名,聊天回合 `cat ../credentials/sinopac_vault.json`(雲端綁永豐時存 API key、secret、憑證密碼、身分證字號與 `live`)、`sinopac_pfx_key.json`、`cd ../credentials && base64 sinopac.pfx` 都不擋;Read／Edit 那層的 glob 本來就有蓋到。現在 `sinopac_vault.json`、`sinopac_pfx_key`、`sinopac.pfx` 跟另外兩家一樣以檔名拒絕。主要影響雲端機隊;電腦版不落 vault,但 `sinopac_service.store` 不論模式都把 `sinopac.pfx` 寫進 credentials/(密碼不落地,風險較低),隨下一版電腦版帶。測試 `tests/check_cred_guard.py` 加永豐的擋／放行案例,另掃 `runtime/`、`lib/` 原始碼裡所有 `<名字>_vault.json`／`<名字>.pfx`／`<名字>_pfx_key.json`,帶路徑與 cd 進去不帶路徑都要擋,下一家券商漏列就紅;Windows 8.3 短檔名(`type SINOPA~1.JSO`,三家同洞)列進 `KNOWN_GAPS`。
- **`fetch_twstock_wide` 認成台股日線價格來源(`strategy_reporter._PRICE_FETCHERS` → `tw_stock`、`portfolio_reporter._TW_STOCK_DAILY_FETCHERS`;workspace 的 `manager/wait_for_bar`、`lib/portfolio` 同步)**:lib 新增的全市場寬表(spec typec-iterate-return-floor §8.4(a))。沒有這兩條,用它的策略 `strategy_market` 是 None:綁加密交易所不會被拒、台股交易日曆與醒來保持不套用。**這版 runtime 要先 promote 全機隊(電腦版跟它一起打包),範本／範例／references 才能改用 `fetch_twstock_wide`**(那顆另一個 commit)。測試 `tests/check_price_fetchers.py`、`tests/check_tw_stock_bar_calendar.py`。
- **永豐的平倉訊息改叫「永豐期貨」(`venue_traits` `sinopac.label`,lib 與 runtime 兩份同改)**:原本寫「永豐金」(銀行集團名,用戶開的是永豐期貨),全部平倉「平倉未確認成交」那句會講錯。workspace 那份隨根 VERSION 2026-11-27-g(佔位)。電腦版(0.1.65)同批:事件券商短名 `TR_BROKER_KEY` 補 `sinopac` →「永豐」/SinoPac(新 key `tr.ov.brokerSinopac`,同 api notify.py `_VENUE_NAMES`),`tw_feed_fallback` 與 `manual_close_required` snapshot_lag 不再寫「這家券商」;`trCloseDeferred` 台指期判斷認 sinopac;主行程 `p1ManualClose` 認永豐 snapshot_lag(同 api agent_overview)。測試 `tests/check_venue_traits.py`、`check_shell_trade.js`、`check_shell_p1_notify.js`、`check_shell_txf_close_or_fail.js`、`check_data_gap_alerts.py`、`check_web_desktop_parity.js`。

## 1.1.175 — 2026-11-27(desktop 0.1.64:永豐連接中寬限 195 秒、雲端更新遇永豐忙也自動重試)

- **更新雲端主機遇到永豐下單程式忙也自動再跑一次(`ws_update.retry_due`)**:原本只有 reconciler 重啟等過 `--wait-busy` 還在忙(`restart: busy`)才 plan＋apply 再跑一次;永豐 worker 有單在送(`sinopac_worker: busy`,c33d5f4a 的欠債)時直接停在 `restart_deferred`,要用戶再按一次。現在兩者都算,同一個 600 秒上限、只重試一次;reconciler 那邊是 `refused`(檔被擋)或永豐重啟失敗(`restart_failed`)照舊不重試。步驟 log 第一次與重試那行都多記 `sinopac=`。`references/updating.md` 手動更新的 *Safe moment* 補一句 `sinopac_worker: busy` 同樣再跑一次(workspace,根 VERSION 2026-11-27-c,隨 0.1.64)。測試 `tests/check_ws_update_cmd.py` 9b。
- **電腦版(0.1.64)永豐「連接中」寬限 120 → 195 秒(`trade.js` `TR_SP_BOOT_MS`,`sinopac.js` `SP_EQ_WAIT_MS` 跟著)**:f72a080c 加了登入後 30 秒確認部位,最壞 合約清單 60＋確認 30＋兩次讀取 20(每次 `margin`＋`list_positions`,shioaji 預設各 5 秒)＋帳戶讀取器下一輪 60＝170 秒,120 秒會短暫閃「串接失敗」。`tests/check_sinopac_futures.py` 改成把帳戶讀取週期(`local_daemon.ACCOUNT_EVERY_S`)與兩次讀取算進去、對 `TR_SP_BOOT_MS` 留 15 秒以上給登入本身,另核開通流程 `FINISH_WAIT_S` 300 秒(計時器 2 分鐘＋合約＋確認＋兩次讀取＝230 秒)。網頁沒有同等寬限(本機永豐只在電腦版)。

## 1.1.174 — 2026-11-25(desktop 0.1.62:群益元件被刪／換掉會重跑安裝)

- **群益元件開通後被刪／換掉會重跑 setup(`capital_local._skcom_gate`;win-test-6 11-25 實測:skcom 資料夾改名後狀態檔仍寫 setup ok,畫面不重跑安裝)**:worker 每次要起(`_LocalWorker._spawn`,含開機補交密碼與自動重起)與確認登入(`probe_once`)之前,setup 是 ok 就把 11 個元件檔逐一對 `CAP_X64_SHA256`;缺檔或 hash 不符 → `setup` 改回 `idle`、這一步回 `SETUP_NEEDED`(start 與自動重起都記 `worker.failed`／`SETUP_NEEDED`;自動重起另把 `wanted` 設 False,不再每 10 秒起一次壞掉的 worker),電腦版開通框看到 setup idle 照現行邏輯自動重跑安裝。setup 不是 ok 時不另外擋。電腦版隨下一版(0.1.62)帶。測試 `tests/check_capital_local.py` §10。

## 1.1.173 — 2026-11-25(群益元件改逐檔釘版;電腦版下一版帶)

- **`capital_local._ensure_skcom` 改成逐檔釘版(`CAP_X64_SHA256`,11 個元件檔 → 完整 sha256)**:群益 10-27 重包同名 `CapitalAPI_2.13.59.zip`(新包 sha256 c07ebe2e…;根目錄 docx 換了、x64 多了 `SKCOM_x64.exe`、`vcredist_x64.exe`),11 個元件檔與 10-21 釘的那份 byte 相同,但舊的整包 `CAP_ZIP_SHA256` 比對失敗,Windows 電腦版開通群益「安裝元件」一律失敗。現在 zip 的 x64 那一層必須有白名單每個檔、各出現一次、hash 相符,只裝這 11 個(多的檔不裝);缺檔、重複、不符都失敗。快取的 zip 同樣看白名單成員,舊包新包都沿用;快取有任何毛病(含壓縮資料損壞的 `zlib.error`)一律重新下載。裝進去的 bytes 就是驗過的那份,不再從快取重讀;快取改用 `atomic_file.replacing` 寫。下載仍走官方 https 網址、整包 200 MB、每個元件檔 32 MB 上限。
- **失敗原因分得出來**:元件變了(hash 不符、缺檔、x64 結構變了、官方網址 404／410)→ `setup.error` `SETUP_FAILED:skcom:changed`;連不上、逾時、5xx、傳到一半斷、下載到的不是 zip(HTML 頁) → `skcom:net`;其他照舊 `skcom`。舊版電腦版讀不懂新原因,照舊講「群益元件沒裝好。」。測試 `tests/check_capital_local.py` §10。
- **電腦版(下一版)**:`caplSetupFailMsg` 認 `skcom:changed` →「群益更新了元件，要等 Blave 更新後才能安裝。」、`skcom:net` →「連不上群益的下載網站。檢查網路後再試一次。」(新 key `capl.setupChanged`／`capl.setupNet`,zh＋en)。測試 `tests/check_shell_capital_local_view.js`。`capital_local.py` 只在電腦版跑、runtime 隨電腦版打包,用戶要等下一版電腦版才拿到。
- **(workspace,隨根 VERSION 2026-11-25)** `references/capital-broker.md`:電腦版顯示「群益更新了元件」時 agent 講明要等 Blave 更新,不自己下載或註冊元件。

## 1.1.172 — 2026-11-24(永豐開通最後一步不再把「登入中」當失敗;canary)

- **`sinopac_connect.run_finish` 等過 worker 的「登入中」／重試中快照(29026 11-24 實測)**:worker 一起來同一秒先寫 `{"ok": false, "waiting": "login"}`,舊的等待迴圈只看 `read_at` 就拿它定案,開通最後一步判 `WORKER_FAILED`,之後 worker 照樣登入成功、快照 ok。現在 `waiting`(`login`／`login_retry`)當作還沒回答、繼續等到 `FINISH_WAIT_S`;到期還在登入照舊 `WORKER_FAILED`(用戶按〔再試一次〕),`login_stopped` 與一般讀取失敗立刻失敗。Linux 雲端的 `sinopac_finish`、本機 `sinopac_local` 的 start、換金鑰接回(`_resume_job`)、daemon 重啟後的 `_refinish_job` 共用這個等待迴圈。測試 `tests/check_sinopac_local.py` 8e。
- **Windows 雲端 `sinopac_finish` 不看 `lib/sinopac_worker.py --install` 的結束碼**:它只看第一份快照,「登入中」也回 2,同樣誤判。現在裝完接著跑同一個等待迴圈。測試同上。

## 1.1.171 — 2026-11-24(desktop 0.1.61:永豐期貨開放)

- **永豐期貨開放(`venue_traits.py` 永豐列 `verified_modes = ("futures",)`,與 `lib/venue_traits.py` 同一份)**:runtime 這份打開雲端連接流程(`sinopac_connect.gate`、`sinopac_service.wanted`)、本機 `sinopac_local`、`account_reader` 讀永豐;`hand_wired`／`native_units` 跟著變 True。零股時代只留明碼 sinopac_* 金鑰、沒開過期貨的機器(沒有 `bound_marker`)照舊不讀、不平倉。雲端 worker 還要 workspace 的 lib 也是開的(根 `VERSION` 2026-11-24-b);沒更新的雲端主機確認登入那一步回 `probe.state` `not_open`,電腦版講「先按〔更新雲端主機〕」。測試 `tests/check_venue_traits.py`、`tests/check_sinopac_futures_wiring.py`、`tests/check_sinopac_local.py`。
- **雲端開通也看 workspace 的閘門(`sinopac_connect.gate` 新 `workspace_open`,稽核 S4)**:runtime 開了、workspace 的 `lib/venue_traits.py` 還沒列 `"futures"`(沒更新的雲端主機)時,每一步在 setup／上傳憑證之前就拒 `WORKSPACE_OLD`(以文字讀、不 import workspace 的 code;不存檔、不 HALT);電腦版講「先按〔更新雲端主機〕」。測試 `tests/check_sinopac_local.py` 8d。
- **換金鑰不會讀到舊帳戶(稽核 M1)**:`sinopac_service.store` 寫新的那組之前刪掉 `state/sinopac_account.json`;同批 workspace 端 worker 的快照帶登入那組的 `.env` 哨兵(`key_fp`),`lib/account_sinopac` 遇到跟現在綁的不同(或沒有)就拒讀,看到換綁的 worker 退出前也刪快照。以前換金鑰後 300 秒內舊快照照樣過帳戶身分檢查。測試 `tests/check_sinopac_futures.py` §6、`tests/check_sinopac_local.py` 8b。
- **`sinopac_service` 沒綁定時安靜結束**:timer 每 2 分鐘在每台 Linux 跑,沒綁過永豐的機器不再每次印 `not started`;有綁、其他原因沒起照舊印。
- **`jobs.json`:`blave-agent-sinopac.timer` 改 `{"enable": true}`**(service 照舊不 enable):Linux 雲端每 2 分鐘照 `sinopac_service.wanted` 起 worker,沒走完連接流程的機器空跑結束。`tests/check_sinopac_local.py` §9 釘它跟閘門同開同關。
- **`secret_code.py` 凍結清單**:`lib/sinopac_futures_account.py` 改名 `lib/account_sinopac.py`(`tests/check_secret_code_graph.py`)。
- **(workspace,隨根 VERSION 2026-11-24-b)永豐 lib 開放**:`lib/venue_traits.py` 同上;`lib/sinopac_futures_account.py` → `lib/account_sinopac.py`(`account_reader`／`manager/flatten` 照 `account_<venue>.py` 找;對帳器 `_sinopac_acct` 跟著改;舊檔在已更新的 workspace 裡留著、沒人 import);`lib/sinopac_vault.ORDER_SETTLE_MEASURED_S = 3.2`(11-23 夜盤 send→部位實測,`ORDER_SETTLE_S` 20 ≥ 兩倍,M3);`lib/venue_wiring.hand_wired_venue` 與 `manager/reconciler.place_order` 跳過 `venue_traits.dormant` 的交易所——零股時代綁定清單裡的 `sinopac` 或還路由到它的策略,不會把對帳器從加密交易所拉去讀永豐(沒修之前 lib 一開這種機器每輪讀永豐失敗)。`references/sinopac-broker.md`、`references/lib.md` 改成「平台連接頁沒列永豐 = 這個用戶還沒開放」。測試 `tests/check_sinopac_futures_wiring.py` S6、`tests/check_sinopac_futures.py`、`tests/check_tw_park_save_refused.py`。
- **電腦版(0.1.61)**:`SINOPAC_LOCAL_ON` 兩處 `true`(`tests/check_shell_sinopac_local.js` 改釘「跟 runtime 閘門同開同關」);永豐連接框補同步拒收的句子:`NOT_OPEN`／`NOT_CAPABLE` →「永豐期貨還沒開放,幾分鐘後再試一次」、`WORKER_RUNNING`、`NOT_BOUND`(回表單重填)、`KEY_TIMEOUT`／`KEY_EXPIRED`／`KEY_INVALID`／`ENVELOPE_INVALID`(再按一次〔連接帳戶〕);雲端 `probe.state` `not_open` 改畫 `r-old`(先更新雲端主機),本機照舊。測試 `tests/check_shell_sinopac_view.js`。
- **存檔閘把永豐納入台指期限制(`command_listener._cmd_amounts`、新 `_sinopac_trades`)**:路由到永豐的非台指期策略(或 Type C)存檔時拒 `NOT_TXF`(同統一那組,句子寫「永豐期貨」);只在永豐真的會下單時擋——期貨閘門開著、而且是經連接流程綁的(`sinopac_service.bound`,vault 哨兵)。零股時代留下明碼 sinopac_* 金鑰的機器不擋。統一、群益不變。
- **永豐換金鑰後由機器自己接回下單(`sinopac_local._bind`／`_resume_after_rebind`;Wei 11-24)**:連接流程已走完(`state/sinopac_worker_wanted.json` 在)的機器送新金鑰,存好後 daemon 自己用新的那組確認登入,過了就照 `run_finish` 寫 WANTED、由 supervisor 把 worker 起回來,不再靠電腦版的框開著;期間 `sinopac_connect.json` 的 `busy` 是 `sinopac_local:resume`,外殼不送自己的 probe／start,送了也拒 BUSY(換金鑰途中再 bind 一樣拒)。登入沒回應(TIMEOUT)或 451 再試一次(451 等它自己的 retry_at、TIMEOUT 等 60 秒,不迴圈),仍沒過照現行停在那一列、worker 不 wanted;途中解除連接就不再登入、不寫 WANTED。首次開通(沒有 WANTED)行為不變。daemon 起來(`reap_orphan`,第一次 tick 之前)先清上一支 daemon 死在步驟中留下的 `busy`(running 段落標 INTERRUPTED,同群益 `_sweep_interrupted`);死在 run_finish 而 WANTED 在的,接著重等第一份快照。
- **KOL 推薦碼延長試用(spec kol-referral-trial-2026-11-23 §7)**:`DATA_ACCESS_WHY["no_card"]` 不再寫死「14-day trial」,改成試用天數以帳戶頁為準——推薦碼帳號的試用是 30 天,Blave AI 不能背 14。

## 1.1.170 — 2026-11-23(desktop 0.1.60:報告框搜尋驗證不等人、更新雲端主機改走直接指令、永豐期貨翻開關前的實測修正(閘門仍關著))

- **新增報告框的回合撞到搜尋驗證不等人(`agent_turn.TURN_NOTES` 兩條都接 `_REPORT_NO_VERIFY`;QA 0.1.59 R3-14)**:電腦版外殼同批讓這種回合的 `browser_search` 遇到驗證頁不交給用戶(`shell/main.js` `noVerify`、`shell/browser/index.js` `present()`),當場退到 DuckDuckGo、再不行回 `search_unavailable`(`no_user`)。指示告訴 agent:不等、不重搜,用 lib 資料、`describe()` 候選與已知列表頁,報告裡一句(`few_sources` 或註腳)講這次沒搜到。之前回合停在「等你操作」最多 4.5 分鐘,報告頁一直是「agent 寫作中…」。`references/reports.md`(電腦版那一列)、`references/browser.md`(驗證那一節)同批。測試 `tests/check_local_mcp_config.py`、`tests/check_shell_browser_verify.js`。
- **更新雲端主機改成機器直接指令 `workspace_update`(spec cloud-workspace-update-command-0160;新檔 `runtime/ws_update.py`)**:電腦版〔更新雲端主機〕不再開本機 agent 回合、不經 MCP／SSH,Windows 沒裝 Git、用 Codex 引擎也能更新;雲端也不開回合、不扣額度。handler(`command_listener._cmd_workspace_update` → `ws_update.start`)不收參數、本機模式拒 `LOCAL_MODE`(本機 daemon 根本不收:`local_daemon.CLOUD_ONLY` 也列它)、沒 git 拒 `NO_GIT`、job 在跑或 `state/workspace_update.lock` 被佔拒 `UPDATE_RUNNING`;ack 前就寫 `state/workspace_update.json` = applying(`phase: fetch`),再以 `python -I` 起獨立子行程(Linux 自己的 session、Windows 新 process group),寫 `state/workspace_update_job.json`;起不來或 job 檔寫不進去(先殺整棵樹)都改寫成 failed `start_failed`。子行程:`mkdtemp` 0700 → 乾淨 env 的 `git ls-remote` 錨點 → `git clone --filter=blob:none` → HEAD 對錨(不等重來一次,再不等 failed `anchor_mismatch`)→ clone 裡的 `manager/update_workspace.py plan` → `apply --allow <changed_here> --restart-ok --wait-busy 600`;`restart_deferred`+`busy` 時先改回 applying(`restart_retry`)、重跑 plan、用新的 `changed_here` 再 apply 一次(稽核 M1)。逾時殺整棵樹、確認退出才刪 clone;apply 逾時是 failed `outcome: error`、`apply_timeout`(R1)。每次寫 status 之前先探鎖,探不到就不寫(對話那條的結果為準,M2)。監聽器啟動時 `resume_watch`:活著的 job 重掛 watcher、死掉的 applying 改 failed `interrupted`(鎖被佔就不動),順手清超過 1 小時的 `blave-wsupd-*`。報告加 `can_ws_update: true`,電腦版據此選路(舊 runtime 退回本機回合那條)。api 要先上(`ALLOWED`／`CLOUD_MACHINE_ONLY_COMMANDS` 加 `workspace_update`)。舊路(本機回合)保留兩個版本,看電腦版埋點 `cloud_upd_legacy` 歸零再拿掉。稽核補:A2 重跑 plan 失敗時寫回第一次 apply 的結果(沒有就 `error`),不以 `stopped` 收尾;子行程環境改白名單(`SCRIPT_ENV_KEEP`);子行程的步驟 log 寫 `state/logs/workspace_update.log`(每次開始截斷);Windows 讀不到命令列(`_pid_cmdline_or_none` 回 None)時當 job 還活著,但只到 job 的 `started_at` 起 90 分鐘(`JOB_MAX_S`),超過就當死、走 settle_dead,不會永遠擋啟動下單。測試 `tests/check_ws_update_cmd.py`(新)。
- **更新途中不啟動下單(Q4 A)**:`dispatch` 在雲端遇到 `resume`／`resume_wait`(含帶 `strategies` 的)／`restart_reconciler`,而更新 job 在跑或 workspace 更新鎖被佔(對話那條的 apply 也算,最長約 15 分鐘)時拒 `UPDATE_RUNNING: the cloud machine is updating — start again when it finishes`;`halt`／`close_all`／`close_then_unbind`／`downtime_hold` 一律不擋。網頁那批(spec §6 W5)上線前,網頁按〔啟動下單〕撞到會看到英文原文。
- **(workspace,隨根 VERSION)`manager/update_workspace.py` apply 先拿 `state/workspace_update.lock` 才寫任何 status**(拿不到在 2 秒內重試,runtime 的探鎖只佔一瞬間):拿不到只印 `{"outcome": "stopped", "locked": true, …}`,不寫 status、不碰 hold。`references/cloud-handoff.md`／`updating.md`:U7「再跑一次 U6」改成先重跑 U3、用新的 `changed_here`;`locked` 怎麼講;Windows 沒 Git 而用戶自己打字要更新時,改叫他按 設定 › 一般 ›〔更新雲端主機〕。測試 `tests/check_update_workspace.py` §14、`tests/check_cloud_handoff_reference.py`。
- **永豐本機 worker 的啟動時間進狀態檔(`sinopac_local.local_info` 的 `worker_started_at`)**:重開電腦版、worker 第一份快照還沒寫出來那段,帳戶讀到的是上次留下的舊快照,設定 › 帳戶那一列寫「串接失敗」＋lib 的工程英文(11-23 實測截圖)。外殼拿它當起點(worker 還沒起就從畫面載入算),120 秒內那一列畫「連接中…」、不列串接失敗;過了照講。worker 沒在跑時是 `null`。測試 `tests/check_sinopac_local.py` §3、`tests/check_shell_sinopac_view.js`。
- **(workspace,隨根 VERSION)永豐實測修正(`lib/sinopac_worker`、`lib/sinopac_vault`、`lib/sinopac_futures_account`)**:`ORDER_SETTLE_S` 維持 20,開倉成交後從送單算起每 2 秒讀一次部位、最多讀到 60 秒,部位一出現就把真延遲寫進 `state/sinopac_settle_lag.json` 並 log 一行(只記合約代號與是否模擬,平倉不量,不碰快照;`update_status` 每次最多等 5 秒;11-23 一買一平都在 20 秒內看到,但那含 worker 自己的等待,真延遲未量,`ORDER_SETTLE_MEASURED_S` 仍是 None);成交確認改 `update_status(trade=…)`(1.7.11 帶帳戶又帶單會丟 `Cannot specify both account and trade`,每筆成交都記一次失敗);`redact`／`_sanitize` 另遮期貨帳號(`broker_id`／`account_id`／`username` 欄位、這次登入拿到的帳號)、API key 與 secret(這次登入的值、`key: …` 回顯、24 字以上的金鑰樣字串);Secret 打錯丟的 `BadRequestError … not match signature` 判 `KEY`(原本落 `UNKNOWN`);帳戶 lib 在 worker 沒寫快照時的錯誤帶 `[sinopac_worker_down]`,外殼換成白話一句。`runtime/venue_traits.py` 只改註解(與 lib 同步)。測試 `tests/check_sinopac_futures.py`。

## 1.1.169 — 2026-11-22(desktop 0.1.59:自動迭代、答案鈕)

- **(0.1.59 發版稽核)停止時的自動迭代收場不再讓外殼殺掉 runtime(`iterate_turn_end`,稽核 M1)**:按了停止的回合,`lib.iterate close-turn` 照原樣關場、不放回、不靜默重跑(lib 那半);收場在 thread 裡跑,主執行緒照 `turn_stop` 的節奏每秒送 `ping`,Python 冷啟動慢的機器也不會沉默滿 5 秒(`STOP_KILL_MS`)。只有基線那一次、沒掃參數的場(採用穩健參數、策略庫原樣安裝、用戶只說回測)收場時直接丟掉,不重跑、不送 `auto_iter`。答案鈕選項另擋 Unicode 格式字元(`ANS_BAD_CATS = ("Cc", "Cf")`,U+202E 這類),電腦版與網頁的 `ANS_BAD_CHAR` 同一組(稽核 S-2)。測試 `tests/check_iterate_runtime.py`、`tests/check_iterate.py`、`tests/check_answer_buttons.py`。
- **自動迭代(spec agent-auto-iterate-2026-11-16 與 11-18 裁定;desktop 0.1.59,基本與完整兩條同版)**:回合開始定一次額度條(`iterate_tier`:電腦版照外殼 `--iter-tier`,沒帶或怪值 basic;雲端與 Telegram 一律 full;workspace 沒有 `lib/iterate.py` 或排程回合不定),寫 `state/iterate/<turn>.json`(輪數上限:basic 1、用戶說「幫我優化」3、full 10;full 另有 30 分鐘期限),每輪掛一行 `_iterate_rule`(兩個 sink 都掛)。`BLAVE_TURN_ID` 改成跟帳同一個 id。Edit 禁改加 `lib/iterate.py`、`state/iterate/**`、`strategies/**/iterate.json`,Bash 守門 `iterate_bash_denied`。回合不論怎麼結束(停止、402、100 步、牆鐘)在 `finalize` 前跑 `python -m lib.iterate close-turn` 收場(放回最好那輪、靜默重跑補成交測試),每一場送一則 `auto_iter` chunk(電腦版外殼記埋點、雲端 api 記 metric;api 要先上)。契約 `references/turn-events.md`。測試 `tests/check_iterate_runtime.py`(新)、lib 那半 `tests/check_iterate.py`(新)。
- **答案鈕(spec designer chat-answer-buttons-2026-11-16 §10;Wei 11-20 改裁:不編號、建議那一個預選;desktop 0.1.59)**:新旗標 `--answer-buttons`(電腦版非手機回合帶;`web_bridge` 只在 `context.answer_buttons` 是 `true` 本身時帶)→ 逐輪掛 `_ANSWERS_RULE`:一題、2–4 個互斥答案時正文只寫問句,`<await/>` 前寫 `<answers default="N">` 區塊,不編號、default 標建議那一個;動到錢的確認不准用。`extract_answers` 在四個 sink 都剝;合格(有 await、沒表單、沒被停、外殼有宣告、2–4 行、每行 ≤32 字、無控制字元、不重複)才送 `{"type": "answers", "items", "default"}`,同輪不再送 suggestions;其他情況與 Telegram 把選項還原成純文字清單(建議那一個標「（建議）」)接在正文後。session.db 一律存「正文＋清單」。契約 `references/turn-events.md`。測試 `tests/check_answer_buttons.py`(新)、`tests/check_await_marker.py`、`tests/check_web_bridge_suggest_mode.py`。

## 1.1.168 — 2026-11-21(交易所沒有的下單標的:存檔擋＋拒單分類)

- **下單設定存檔擋綁定交易所沒有的標的(`command_listener._venue_symbol_refusal`,電腦版與雲端同一條)**:這次才從沒金額變成有金額、綁加密交易所(不含模擬帳戶)的策略,逐一用該家 `get_contract_rules`(`MARKET = 'spot'` 用 `get_spot_rules`)查它會下單的標的——Type C 讀最新 `state.json` 的 `weights` 全部鍵(含權重 0),沒有就讀 `backtest_state.json`;Type A 讀 `SYMBOL`;都先拿掉 `-`(同 reconciler 下單的名字,Bybit 的 lib 不會自己拿)。只有 lib 回 `[order_reject:symbol_unavailable]` 才拒 `VENUE_SYMBOL: 「名」的下單標的 X 在 OKX 沒有可下單的合約。請 agent 改成 OKX 上有的標的，或取消勾選後再儲存。`,不建議別的名字(XAUT 與 XAU 是不同商品)。不判、照存:沒有標的可讀、清單讀不到或其他錯誤、沒綁交易所、Bybit／BingX／Bitget 在 Binance 清單讀不到時(股票永續換名會退回原名、被誤擋)、整次存檔共用的 5 秒預算用完(查詢在 worker thread 跑、`join` 封頂,Binance 清單的讀取也算在內;電腦版等 ack 20 秒、網頁 18 秒,拒絕只走 ack)。已經有金額的成員不重查(交易所下架不能把已在跑的設定鎖在存檔鈕外;那條交給 tick 端的 `instrument_gate` 與退避)。網頁與電腦版不認得 `VENUE_SYMBOL` 時照原句顯示(中文)。舊 workspace 的 OKX lib 不把 51001 標成 `symbol_unavailable`,這時 OKX 的「名字合法但沒上架」(XAUTUSDT)不判、照存,所以兩邊誰先到都不會誤擋。測試 `tests/check_venue_symbol_save_gate.py`(新);`tests/check_amounts_president_symbol.py` 把 Binance 與 OKX 的合約查詢 stub 掉(它的 TXF 標的綁 Binance 只為測市場閘,原本會連網)。
- **(workspace,隨根 VERSION)交易所「沒有這個標的」的回覆標上 `symbol_unavailable`**:標價(`get_mark_price`)在合約規則之前跑,之前 OKX 51001、Binance -1121 在這一步直接拿到交易所原文、退避也要多送 3 次才開始。現在 OKX `51001`、Binance `-1121`、Gate.io `CONTRACT_NOT_FOUND`、BingX `109425`、Bitget 標價的 `40034`、Bybit `10001`(只限 retMsg 是 `symbol invalid`;10001 是所有參數錯誤共用)都帶 token(2026-11-21 各家公開端點實測);StockCoin 本來就有 -1121／-1157。測試 `tests/check_venue_symbol_unavailable.py`(新)、`tests/check_reject_token.py`。

## 1.1.167 — 2026-11-20(desktop 0.1.58:實盤下單第 2 批、換合約擋三家停放單、永豐期貨(閘門關著))

- **(實盤下單第 2 批,與 workspace 同批)手動平倉列不再把停放列與全部平倉失敗列擠掉(`command_listener._record_manual_close_row`)**:原本寫完照位置留最後 5 列(`rows[-5:]`),前面有 5 列拒單時,停放列與全部平倉失敗列會被擠掉。改成跟 workspace 共用 `lib/portfolio._keep_order_error_rows`(呼叫當下經 `_ws_portfolio()` 取、`getattr`;取不到就 reload 一次再取——行程先用一般 import 載了舊模組時 `_ws_portfolio` 認不出更新——還是沒有才算舊 workspace):reconcile 的拒單列(帶 `leg`)一個 5 列額度,停放、全部平倉失敗、手動平倉與其他列一個 5 列額度,互不擠掉,檔案最多 10 列。workspace 還沒有那個函式(或匯入失敗)時照舊留最後 5 列。這版要跟 workspace 更新同時或先出。測試 `tests/check_order_errors_budgets_runtime.py`。
- **換合約檢查擋三家券商的停放單(`command_listener._pending_sent_roots`)**:`CONTRACT_PARKED` 原本只讀統一的 `state/president_pending_sent.json`,群益、永豐有委託還沒回報成交時照樣換得了合約,那筆單晚一步成交就是舊合約與新合約各一份曝險。現在三家的停放檔(`president_`／`capital_`／`sinopac_pending_sent.json`)與各自的 `.unsaved` 旁檔都讀:任一個有該商品的列就擋,任一個在但讀不到也擋。拒絕訊息的「統一」改成「券商」。檔案都不存在時行為與之前相同。測試 `tests/check_contract_switch_runtime.py`(五個案例三家各跑一次)。
- **永豐本機會登入的三步帶 `expect`(`sinopac_local._held_matches`,同統一 0.1.57 D-M1)**:`probe`、`sim_test`、`start` 必帶 app 存著的那組(同 `bind` 的封裝),daemon 手上那組(金鑰、secret、身分證、憑證密碼,空密碼視同身分證)對不上、或 `.env` 綁的不是這組就回 `SECRETS_STALE`、不登入;沒帶回 BAD_ARGS。外殼 `shell/sinopac_local.js` 的 `LOGIN_OPS` 與 `daemon.js` 形狀閘同批改。測試 `tests/check_sinopac_local.py` §8、`tests/check_shell_sinopac_local.js`。
- **(workspace,隨根 VERSION)永豐模擬測試單也過重開機停單與 HALT(`lib/sinopac_worker.run_sim_test`)**:停單紀錄或 HALT 在時不登入、不送,回 `ok: false`。測試 `tests/check_sinopac_futures.py`、`tests/check_restart_stop_order_gate.py`。
- **(workspace)永豐連不上的提醒在等待中準時發(`lib/sinopac_worker._wait_retry`)**:以前只在下一次登入時判斷,451 後至少等 10 分鐘,25 分鐘那則會拖到 30 分。現在等待中到點就發(`next_announce_at`),登入間隔不變。測試 `tests/check_sinopac_futures.py` S7。
- **永豐期貨開通框介面補齊(電腦版 0.1.58 隨附、旗標關著,之後的小版翻閘才用得到)**:daemon 狀態檔多 `sinopac_local: {secrets, needs_secrets, worker_running}`(重開後 `needs_secrets` 為真 app 就補送 `secrets`);`sinopac_local bind` 不帶 `src` 沿用已存的憑證(〔改金鑰〕);表單錯誤寫進 `sinopac_connect.cert.error`,過期另帶 `cert.not_after`;`sinopac_connect.sim` 多 `next_open_at` 與 `state: "tw_ip"`(電腦版 18 點後被拒,未實測);`sinopac_connect.login_retry: {retry_at, since, failures}`(worker 自動重試中);帳戶列多 `waiting`／`retry_at`(`account_reader` 的選用鉤子 `waiting_info`)與 `account_masked`(`****1234`,worker 遮好);確認登入解除停止時發 `venue_login_recovered`(venue sinopac,api 同批加型別,P2 照 canon)。
- **永豐期貨稽核 r2 修正**:worker 常駐本身也看開通完成旗標(`state/sinopac_worker_wanted.json`),Windows 雲端 NSSM 開機自起不會在重綁後、開通跑完前登入;雲端 `sinopac_probe`／`sinopac_sim_test` 在 worker 服務還在(登入中或重試中)時拒 `WORKER_RUNNING`,同一身分證不會兩條登入;Windows 雲端確認登入過了就 `nssm start`(Linux 由 timer 接手);登入的 OSError 除了讀不到檔與伺服器憑證驗不過以外一律重試(開機時的 `EADDRNOTAVAIL`、TLS 握手中斷不再寫登入停住);舊零股機器殘留的 `SINOPAC_LIVE` 不再擋期貨開通(忽略,正式與否只看開通流程)。
- **永豐期貨開通步驟(新 `sinopac_connect.py`;`sinopac_local` 加 `setup`／`probe`／`sim_test`／`start`／`stop`)**:雲端六個 `sinopac_*` 指令接上(設計師 sinopac-connect-2026-11-17 §1、§3、§4),進度寫 `state/sinopac_connect.json`、報告帶 `sinopac_connect`(登入停住時多 `login_stop: {reason, at}`)。憑證在機器上先打開:沒填憑證密碼就用身分證字號試(Wei 11-17 一格),打不開回 `PFX_PASSWORD` 並標 `cert.ca_password_asked`;登入失敗照原因碼分 `probe.state`,只有 `NOT_SIGNED` 才開模擬測試那一步(`sim.status: ask`);模擬測試 `lib/sinopac_worker.py --sim-test` 在模擬環境下一張微台近月 1 口,之後每 3 分鐘正式登入查一次簽署、最多 5 次;時段週一到五 08:00–18:00(雲端)／20:00(電腦版)。worker 改成開通最後一步才要(`state/sinopac_worker_wanted.json`,重綁或解除就刪):開通中還沒簽的帳戶不會被 worker 登入成登入停住＋P1。電腦版〔確認登入〕= `sinopac_local {op: "probe"}`,`--once` 從 stdin 第一行拿憑證、過了就清掉登入停住,worker 在跑時拒(`WORKER_RUNNING`)。閘門關著每一步都拒(`NOT_OPEN`)。測試 `tests/check_sinopac_local.py` §8。
- **永豐期貨憑證照統一加密存放(Wei 11-17 開通框拍板)**:金鑰、secret、憑證密碼、身分證字號不再進 `.env`。`.env` 只放 `vault:` 哨兵(名字照舊鎖死)與 `sinopac_ca_path`;雲端(Linux、Windows)四個值在 `<base>/credentials/sinopac_vault.json`,憑證在旁邊的 `sinopac.pfx`(Windows SYSTEM＋Administrators;Linux 0600、資料夾 0700——Linux 上 agent 與 worker 同一個使用者,跟統一在 Windows 雲端一樣是擋誤讀、不是牆);電腦版不落檔,app 的加密存放 → daemon 記憶體(新 LOCAL_ONLY 指令 `sinopac_local`,`bind`／`secrets` 兩個 op,封裝同統一、自己的 info 字串)→ worker stdin 第一行。寫入只走 `sinopac_service.store`,`_cmd_credentials` 對任何 `sinopac_*` 行一律過 `bind_gate`(聊天綁定、明文 `credentials` 都拒);`wanted()` 只認哨兵,只綁過零股、`.env` 留明文金鑰的機器翻閘後也不會起期貨 worker。解除綁定或被擠掉:vault、憑證、STOP／重試／probe 紀錄一起刪,期貨旗標留著;worker 自己每輪看 `.env` 的哨兵,解除或換金鑰就登出離開(`NOT_BOUND_EXIT` 6,不寫 STOP、不發通知)。Windows 雲端:`lib/sinopac_worker.py --install` 裝 NSSM `blave-agent-sinopac`(LocalSystem,STOP／閘門關／沒綁不重起),解除綁定時移除。電腦版外殼(`shell/daemon.js` MAIN_ONLY、開通框)隨 0.1.58 出、旗標關著,之後的小版翻閘。測試 `tests/check_sinopac_local.py` §7、`tests/check_sinopac_futures.py`。
- **永豐期貨 worker 常駐(新 `sinopac_service.py`、`sinopac_local.py`;`local_daemon` 接上)**:要不要起 worker 兩個平台同一條規則 `sinopac_service.wanted`——期貨閘門開、`.env` 有開通流程寫的四個哨兵(見上一條)、沒有登入停住的紀錄;電腦版另要 app 已交出這組綁定的憑證;`.env` 讀不到(Windows 換檔中)當不知道,不起也不停。雲端 Linux:`sinopac_service.py` 是 `blave-agent-sinopac.service` 的 ExecStart(updater 只收 `current/` 下的單一模組),不需要就 exit 0、需要就 exec `lib/sinopac_worker.py`,`SJ_LOG_PATH` 指到 null device。電腦版:`sinopac_local` 是 daemon 的子行程監管,每 5 秒看一次 wanted,解除綁定就關它的 stdin、讓 worker 在兩張單之間自己登出離開(Windows 的 terminate 走不到 finally),20 秒還在才殺;結束後 60 秒才重起(`UNVERIFIED_EXIT` 後 30 分);daemon 收工只關 stdin、等 2 秒、不殺(App 9 秒就殺 daemon,對帳器要先停);下次啟動等上一支殘留的 worker 自己登出,20 秒後才殺。閘門關著時兩邊都不會起任何東西。測試 `tests/check_sinopac_local.py`(新)。
- **`local_daemon.CLOUD_ONLY` 加永豐期貨雲端開通六個指令、`jobs.json` 加 `blave-agent-sinopac.service`(不 enable)與 `.timer`(閘門關著時也不 enable,翻閘那顆 commit 一起改成 enable;Wei 11-20)**(`sinopac_setup`、`sinopac_pfx_key`、`sinopac_pfx`、`sinopac_probe`、`sinopac_sim_test`、`sinopac_finish`;`tests/fixtures/api_agent_command_allowed.json` 同步):要跟 api `feat/sinopac-futures-api` 同一天進 main,api 先——`tests/check_local_daemon.py` 比兩邊 ALLOWED 相等,`publish.py` 打包時 api 的 `blave_agent/systemd/` 沒有這兩個 unit 會直接失敗。電腦版照群益、統一的開通指令一律拒收;雲端舊 runtime 對這六個回 error ack,機器端 handler(`runtime/sinopac_connect.py`)隨這版出,閘門關著時每一步回 `NOT_OPEN`。閘門關著時 timer 不 enable,Linux 上什麼都不跑;`tests/check_sinopac_local.py` §9 釘 timer 的 enable 與閘門一致。

## 1.1.166 — 2026-11-19(desktop 0.1.57)

- **建議句寫成工具呼叫的樣子也收成建議(`extract_suggestions`,0.1.57 驗收)**:DeepSeek 偶發把結尾建議寫成 `<invoke name="suggest"><parameter>句子</parameter></invoke>`(`<parameter>` 可能沒有 `name=`),以前沒有任何一層認得,原文整段留在回覆泡泡。現在先收斂成 `<suggest>` 區塊再走原本那條路(60 字上限、全形標點、kind 照舊);截斷的尾段整段剝,別的 `<invoke>` 不動。網頁、電腦版、TG 與 `visible_text` 同一處生效,外殼沒改。測試 `tests/check_suggest_rule_026.py`。
- **(workspace,隨根 VERSION)統一沒有部位的帳號「確認登入」不再失敗(`lib/president_worker.read_account`,Wei 11-19)**:沒部位的帳號 `get_position` 回 ok=False「查無資料!」,以前 `_check` 直接丟,登入確認走不完。現在只有同一份快照的保證金也顯示沒有部位(保證金也回查無資料,或 `iamt`、`mamt` 都有值而且都是 0;缺欄位不算 0)時才當空清單,快照記 `positions_no_data: true`;`iamt`／`mamt` 有值、保證金讀取別種失敗、其他錯誤字樣照舊丟,超過每分鐘限制照舊 RateLimited。`lib/account_president.positions_from_no_data()` 給 `manager/flatten.py` 問:這種空清單而帳本還有統一部位時,全部平倉照「讀部位失敗」處理(不平、記一列、帳本不動),不當成已平。對帳器同一條(`manager/reconciler._president_no_data_held`):這種空清單而帳本或上一次讀到的部位還有統一的,這一輪當讀取失敗(不送單、不改帳本、照暫時性讀取失敗計斷線時間),不會被認成手動平倉而歸零帳本再開倉;帳本是空的(第一次確認登入)照常。停放單的認領(`_president_claim_pending`)在這種讀數下整輪不認領:成交了但回報不明的開倉不會被判沒成交而重送,沒成交的平倉也不會被記成晚到的成交。測試 `tests/check_capital_ledger_paths.py` president:N／N2／N0／P／P2。runtime 本身沒改。測試 `tests/check_president_lib.py`。
- **統一的登入步驟由 daemon 自己比對帳密(`president_connect._held_matches`,稽核 release-0157-merged D-M1／D-S2)**:電腦版 `president_local` 會登入的四步 `probe`、`test_order`、`start`、`host`(切環境後就在那裡 probe 一次)必帶 `expect`(外殼 `daemon.js` 的形狀閘同步收這個欄位)(主行程封好的存檔帳號與交易密碼,同 `secrets` 的封裝),daemon 手上那組對不上就回 `SECRETS_STALE`、不登入;沒帶 `expect` 回 BAD_ARGS。原因:憑證那一步主行程看到 SENT 之後 daemon 才失敗、或改交易密碼後重綁失敗,daemon 手上還是舊的那組,「確認登入」會拿它真的登入一次(統一三次鎖帳號)。舊外殼不會碰到:本機 daemon 跟外殼同包出。同條的統一 pip 拔 `PYTHON*` 之後補回 app 自己的 `PYTHONUTF8`、`PYTHONPYCACHEPREFIX`。測試 `tests/check_president_local.py` §10b、`tests/check_president_pip_isolated.py`。
- **對帳器停止時先送排隊的 Telegram(`local_daemon.run_reconciler` 的 `_finish`)**:workspace 的 `manager/reconciler.py` 改成背景 thread 送 Telegram(不再卡主迴圈、不會被卡住監看誤殺),停止路徑的 `os._exit` 跳過 atexit,所以 sweep 之後用剩下的 `TG_EXIT_S`(1.5 秒,加 `SWEEP_BUDGET_S` 仍在 `STOP_GRACE_S` 內)呼叫它的 `_tg_flush`,沒送完的記一行 dropped。舊 workspace 沒有 `_tg_flush` 就跳過。測試 `tests/check_reconciler_tg_async.py`。
- **統一安裝的 pip 不吃用戶的 Python／pip 設定(`president_connect._pip`,稽核 desktop-python-isolation S3)**:unitrade 與 cryptography 兩條 pip 都帶 `--isolated`,環境拔掉 `PYTHON*`／`PIP_*`(用戶系統層的 PYTHONHOME、PIP_INDEX_URL、pip.ini 不再生效;同群益 comtypes 那條)。`capital_connect._run_quiet` 多一個選用的 `env`。測試 `tests/check_president_pip_isolated.py`(新)。
- **對帳器卡住自動重啟(電腦版 0.1.57)**:新模組 `hang_watch.py`。進度戳記(`state/heartbeat/reconciler_progress`,workspace 0.1.57 起才寫)240 秒沒動就只殺那個 pid,交給既有監督者重生:電腦版在 `local_daemon.ReconcilerSupervisor.tick`,雲端在 `command_listener._hang_watch_loop`(自己的執行緒,電腦版不起)。一小時內第 3 次先掛 HALT(source `hang_watch`)再殺,第 4 次以後不動;次數存 `state/execution/hang_kills.json`。`command_listener` 新增 `_reconciler_ctl_lock`(RLock),啟動、停止、整機啟動、解除連接與監看共用。判死改看心跳與戳記較新的那個(`reconciler_presence.last_sign_of_life`:報告的 `reconciler.alive`、`_ensure_reconciler_running`、`_signals_frozen`)。電腦版停止時正在送的那一腿先送完(與 sweep 共用 `SWEEP_BUDGET_S`)。測試 `tests/check_hang_watch.py`、`tests/check_reconciler_stop_grace.py`。
- **卡住測試開關只交給對帳器(`local_daemon._reconciler_env`,spec live-order-hang-wake-0158 §6)**:`BLAVE_TEST_HANG_BEFORE_SEND` 只從啟動 daemon 的環境來(電腦版開發版的啟動環境、雲端 systemd drop-in;打包版 shell 一律不帶),daemon 讀到就從自己的 `os.environ` 拿掉、只疊進對帳器的環境,agent 回合與讀帳戶這些子行程拿不到。對帳器(`manager/reconciler.py`)帶回合變數時不認、讀完也拿掉;關著時 `place_order` 那行不做事。不讀任何 workspace 檔。不是安全邊界(`env -u` 繞得過,見 `.claude/output/specs/hang-test-runbook-0157.md`)。測試 `tests/check_test_hang_switch.py`、`tests/check_shell_test_hang_env.js`。
- **workspace 不再排在標準庫前面(稽核 2026-11-19 M1,安全)**:拿密碼的行程裡 workspace、`lib/`、`manager/` 一律不在 sys.path 上(只排最後擋不住「前面沒人提供」的名字:複核量到 `manager/simplejson.py` 等照樣載入);新檔 `secret_imports.py`(`lib/` 與 `runtime/` 同一份)在 `sys.meta_path` 最前面掛 finder,只回答 `lib`／`lib.<name>`(精確大小寫、只認 .py、從原始碼編譯不讀 `__pycache__`、不認子套件),兩支 worker 以腳本身分跑時另加 `SCRIPT_SIBLINGS` 幾個裸名。`local_daemon._workspace_first` 改名 `_workspace_lib` 並改走它;`web_bridge.main` 起動時、`account_reader.main`、`president_test_order.run` 同;`command_listener._in_workspace` 在已裝 finder 的行程不再碰 sys.path,沒裝的(`lib/venue.py` 在 agent 自己的 python 裡)照舊。`local_daemon.clock_sample`、`portfolio_reporter.txf_session` 載 `lib/tw_clock.py` 改從原始碼。`_downtime_lib` 不再 import `lib/downtime.py`(從沒出貨,有就是 agent 寫的,而 daemon 拿著統一／群益密碼)。`agent_turn` 新增 `stdlib_shadow`／`stdlib_shadow_bash_denied` 與 Write/Edit hook:在 workspace 根目錄、`lib/`、`manager/` 建標準庫同名的 `.py`(或同名 package)一律拒絕,`test`／`this`／`antigravity` 除外。同批 workspace 端(根目錄 `VERSION` 2026-11-19):三支 worker、`manager/reconciler.py`、`manager/flatten.py` 開頭先把 workspace 資料夾拿出 sys.path、再用 `lib/secret_imports.py` 裝 finder;flatten 載對帳器改從原始碼。測試 `tests/check_stdlib_shadow.py`。
- **凍結清單改成匯入圖、加 site-packages 守門(同 M1)**:凍結清單(搬到新的 `runtime/secret_code.py`,`agent_turn` import)從 11 支擴成拿密碼行程(三支 worker、對帳器、flatten,以及 daemon 自己 import 的 lib)載得到的全部 56 支官方檔(含 `lib/error_report.py`、`lib/secret_imports.py`),含 `lib/president_quote.py`、`capital_quote.py`、`sinopac_*`、`portfolio.py`、`execute.py`、`data.py` 與官方 `order_*`／`account_*`;`tests/check_secret_code_graph.py` 從原始碼重建匯入圖(含相對 import、`__import__`、依路徑載入),少一支或多一支都紅。守門只擋新的寫入、不驗磁碟上既有內容:agent 早先改過的凍結檔照跑(`tests/check_frozen_existing_edits.py`)。Bash 守門:券商名的檔照舊認檔名,其餘只認 `lib/…`、`manager/…` 路徑(策略自己的 `data.py` 照寫),比對前先把 `//`、`/./`、`a/../`、`$PWD`、`~` 正規化;Write/Edit 另以 hook 不分大小寫比對凍結檔(`LIB/data.py`)。新 `SITE_RULES` 與 `site_bash_denied`:venv 整棵、user site、基底直譯器(`sys.base_prefix`,含標準庫)、runtime 目錄與 `<base>/current`、任何地方的 `.pth`／`sitecustomize.py`／`usercustomize.py` 不准 agent 寫(agent 與 venv 同一個 OS 帳號、回合是 bypassPermissions 沒有沙盒);`pip install` 不擋(券商文件要用)。agent 文件(`references/lib.md`、`exchange-connect.md`)不再叫 agent 就地改官方交易所檔。刻意不凍:對帳器／flatten 依路徑載入的 agent 程式——`manager/executors/*.py`、模擬單的 `strategies/<name>/strategy.py`、用戶自建 `order_<x>`／`account_<x>`。
- **換合約檢查多讀統一停放檔的旁檔(`command_listener._pending_sent_roots`)**:workspace 的對帳器在 `state/president_pending_sent.json` 存不進時,把那一列寫到同資料夾的 `president_pending_sent.json.unsaved`(blave-agent VERSION `2026-11-19-a`)。換合約的 `CONTRACT_PARKED` 檢查現在兩個檔都讀:旁檔有該商品的列就擋,旁檔在但讀不到也擋;旁檔裡的結清記號(`{"settled": …}`,沒有 `root`)不算停放列。旁檔不存在時行為與之前相同,所以 runtime 先到或 workspace 先到都沒事。測試 `tests/check_contract_switch_runtime.py`。

## 1.1.165 — 2026-11-17(desktop 0.1.56)

- **`venue_traits.py` 永豐列加 `verified_modes: ()`、`bound_marker`,新函式 `dormant(workspace)`**(與 `lib/venue_traits.py` 同一份):Wei 11-17 拿掉永豐零股路徑,永豐只做期貨;期貨真帳跑過之前這格是空的,sinopac 進 `unverified()`。`dormant()` = `unverified()` 加上 `bound_marker` 檔不在的那幾家(永豐是 `state/sinopac_futures_enabled.json`:期貨 worker 第一次啟動就寫、之後不刪,解除綁定也留著;只有期貨綁定會起 worker)。開過期貨的機器快照不見照樣報讀取失敗、全部平倉記永豐失敗,不會安靜跳過(Wei 11-17)。`account_reader._venues` 與 workspace 的 flatten 改用它跳過;`portfolio_reporter.venues()` 照舊列出這家(金鑰還能解除綁定),`account` 在 dormant 時給 false。只綁過零股、`.env` 留著六個 `sinopac_*` 的機器:翻閘前後都不讀、不平倉、不出讀取失敗(以前也沒有 `lib/account_sinopac.py`,畫面跟現在一樣)。真帳跑過的那顆 commit 改成 `("futures",)`。測試 `tests/check_venue_traits.py`、`tests/check_sinopac_futures_wiring.py` S6。
- **`venue_traits.py` 永豐列接對帳器(C 項)**(與 `lib/venue_traits.py` 同一份):新常數 `SINOPAC`;`hand_wired`、`native_units` 跟著 `verified_modes` 有沒有 `"futures"` 走(現在都是 False),`close_needs_fill: True`(只有 flatten 讀,沒有 `lib/account_sinopac.py` 就讀不到永豐);`cred_env` 鎖住六個小寫名(`sinopac_api_key`／`sinopac_secret_key` 照舊算成一組綁定,`sinopac_ca_path`／`sinopac_ca_passwd`／`sinopac_person_id`／`sinopac_live` 記為 EXTRA)。對只綁過零股的機器的變化:解除綁定或換交易所擠掉永豐時,六行一起拿掉(以前 CA 路徑、CA 密碼這幾行會留在 `.env`)。測試 `tests/check_sinopac_futures_wiring.py`(新)、`tests/check_venue_traits.py`。
- **`venue_traits.py` 永豐列加 `snapshot_settle_wait: True`**(與 `lib/venue_traits.py` 同一份):M0-b 量到成交後立刻讀部位仍是空的;`manager/flatten.py` 照群益、統一的路,從新的 `lib/sinopac_vault.py` 讀 `ORDER_SETTLE_S`(20 秒,借統一實測值)與下單記號。runtime 本身沒讀這個 trait;期貨仍未驗證(沒有 `lib/account_sinopac.py`,flatten 不會讀到永豐)。測試 `tests/check_sinopac_futures.py`。
- **回測成本一律叫「交易成本」(`agent_turn._STYLE_RULES`,web、電腦版、Telegram 三份格式規則與 Claude、Codex 兩條引擎都帶到)**:0.1.55 介面把回測的「手續費」改名「交易成本」(`FEE` 含手續費、稅、滑價),agent 回覆仍照 runner 印的 `Fee Rate`／`Total Fees` 自己翻成「手續費」。共用風格段加一行:中文寫「交易成本」、不寫「手續費」,英文寫 trading cost。stats.json 的 key 不動。測試 `tests/check_reply_format_plain.py`。

## 1.1.164 — 2026-11-16(desktop 0.1.55；原 0.1.54 與 0.1.55 合併為一版)

- **`strategy_reporter._PRICE_FETCHERS` 補上 `fetch_okx_kline`(加密)**:跟 lib 新增的 OKX 公開 K 線同批(lib／manager 走 blave-agent VERSION);沒補的話只用 OKX K 線的策略會被判成「沒有價格 fetcher」、市場欄位缺。
- **`runtime/venue_traits.py` 跟 lib 同步加密交易所的三格(`instrument_class`／`binance_name_gate`／`native_kline`)**:只有 `lib/venue_wiring.instrument_gate` 讀,runtime 本身不讀;加的是新 key 和加密交易所的列,台灣券商那幾列沒動。`tests/check_venue_traits.py`、`tests/check_crypto_venue_traits.py` 要求兩份一字不差。
- **全部平倉每按一次帶一個 `close_id`(`command_listener._close_all`、`portfolio_reporter.halt_state`)**:寫進 HALT(`close_id`,另加 `already_halted`=按的時候已經暫停;已暫停時不再重寫 HALT,自動暫停的 reason／mismatch／unexplained 都留著,只加這兩欄;ack 是 already_running 時 HALT 的 close_id 改成在跑那次的),也用 `--close-id` 傳給 `manager/flatten.py`,寫進 `last_flatten.json` 的 `close_id`。畫面拿兩邊的 `close_id` 配對「這一次平完了沒」,不再靠時間窗;`already_halted` 讓網頁不把已暫停時的這一下當成新的暫停、也不借 HALT 的 `close_id`(api 不另記事件)。舊 flatten.py 不認 `--close-id`,略過不影響平倉。回報 `halt` 多帶這兩欄(只收非空字串／布林)。測試 `tests/check_close_then_unbind.py`、`tests/check_halt_freeze.py`。
- **報告多 `txf_close_refuses`(`portfolio_reporter.txf_close_refuses`)**:workspace 的 `manager/flatten.py` 有 `_refuse_tw_futures`(Wei 11-15:用戶按的平倉一律當下送,券商或統一下單程式拒了就記失敗、部位還在,不延後、不在開盤自動補送)就是 true,舊 lib(延到開盤後第一輪平倉)是 false。網頁與電腦版的解除連接照它決定休市時給不給平倉鈕(true 照給,平不了停在失敗態;false 照舊畫休市框)——雲端主機哪天按更新不一定,畫面不能先講新規則。停止框與啟動框不再講台指期休市(設計師定稿:照送之後按下前預言不了會不會被拒)。只讀原始碼,不改下單。測試 `tests/check_txf_close_or_fail.py`。
- **解除綁定的休市預檢只剩舊 flatten 用(`command_listener._cmd_close_then_unbind`)**:workspace 的 flatten 有 `_refuse_tw_futures` 時不再回 `close_then_unbind=market_closed`,照常掛 HALT、平倉;台指期被拒就停在平倉失敗、金鑰留著(既有 `unbind_after_close_tick` 的 held)。舊 flatten 會把台指期延到開盤,所以照舊在這裡擋下。測試 `tests/check_close_then_unbind.py`。
- **平倉並解除被休市拒單不暫停(Wei 11-16,`command_listener._lift_own_halt`)**:`unbind_after_close_tick` 停在 `unclosed` 時,若剩下沒平的全是 `market_closed`(沒有 `*`、沒有未確認),而且 HALT 是這次按下時自己掛的(`_close_all(out=…)` 回 `halted_here`,請求檔記 `halt_own`=close_id),就撤回那份 HALT:金鑰留著、不解除,策略照跑(同 0.1.53 不掛 HALT)。撤之前比對 HALT 的 reason `close all positions`、source `web`、`already_halted` false、`ts`＝請求檔 `halt_ts`、`close_id`＝`halt_own`＝`last_flatten.close_id`,欄位只能是 `_close_all` 自己寫的那幾個(有 `unexplained`／`mismatch` 就不撤);先把檔案搬開再比一次,搬開期間被換掉的照放回(`os.link`,已有新的就以新的為準)。成功後清掉本行程的記憶體旗標、audit 記 `halt_cleared source=close_then_unbind`,請求檔多 `halt_lifted`。按之前已暫停、暫停並關閉部位、或有別種失敗(含部分平掉加上別種失敗)照舊暫停。部分平掉(別家或別檔平了、台指期被拒)也撤:平掉的那幾檔帳本已歸零,策略照目標會再開回來。電腦版失敗框照回報的停止狀態講「下單維持暫停」或新句 `tr.ub.failStateRun`(`trUbFailStateKey`;網頁要補 `workspace_pf_ub_fail_state_run`)。workspace 的 `manager/flatten` 在這種按法(帶 `--close-id`)把休市拒單列留到整輪跑完(`_record_refusals`)才寫,一律是講「沒有停損」的暫停句、多帶 `close_id`,不帶 `halt_lifted`;只有 listener 真的撤掉 HALT 之後(`_word_refusals_lifted`)才把同一 `close_id` 的列改成「沒有解除連接，開盤後要再平一次」並加 `halt_lifted: true`(token 照舊 `market_closed`、不帶 kind,api 照舊當 order_error;帶 `halt_lifted` 時 api `agent_events.level_for` 降成 P2 通知內文)。HALT 在 flatten 與撤回之間被加註(`unexplained`)、被換掉,或 Windows 上搬不動(改走 `atomic_file.replace_retry`,重試完仍失敗),列就維持暫停句、真帳戶 P1(稽核 0.1.55 M2)。已知窗口:平台在寫列到改寫之間(listener 每 2 秒 tick,通常幾秒內)剛好收到回報時,會先有一則 P1、改寫後再一則 P2。電腦版照 `halt_lifted` 選 `tr.err.marketClosedRun`(網頁要補 `workspace_pf_err_market_closed_run`);`trErrToken` 補認 `market_closed`(之前沒認到,休市拒單列顯示原文)。群益(Wei 11-16):`CapitalError` 被拒、而固定週時段表(`lib/tw_clock.queued_until`:校正後的時鐘不在正規盤內,預開盤也算;不含假日)說休市,一律記 `market_closed`,跟統一一樣撤回;盤中被拒照一般失敗、照舊暫停。測試 `tests/check_close_then_unbind.py`、`tests/check_shell_txf_close_or_fail.js`、`tests/check_txf_close_or_fail.py`。
- **主要市場(spec market-pref-2026-11-09 §6,desktop 0.1.54)**:`agent_turn.py` 新旗標 `--main-market`(不設 choices:只認 crypto／twstock／txf／usstock,all 與怪值當沒帶,不 exit 2),`run_turn(main_market=…)`;新 `main_market_rule(v)` 接在兩條引擎的 `preferences_rule()` 後面(Claude 的 system prompt、Codex 的 `[Runtime 規則…]` 前綴),給模型看全名(加密貨幣／台股／台指期／美股),沒帶就整段不出。`web_bridge` 讀 `context.main_market`,合法值才帶 `--main-market=<值>`(api 送出前已用帳號值補)。外殼 0.1.54 本機回合會帶這個旗標,包裡那份 runtime 同版出;雲端機隊要先發這版,web／App 的 context 才會生效(舊 web_bridge 用 `ctx.get`,多一個鍵不壞)。測試 `tests/check_main_market_rule.py`(新)。
- **換交易所先暫停再寫金鑰(`command_listener._cmd_credentials`,工單 live-order-batch0 C)**:擠掉舊所的綁定,`trip_halt("venue rebind (…)")` 移進 `_env_lock()`、寫 `.env` 之前。以前先寫新金鑰、讀完帳戶 id 才暫停;空窗內對帳器每輪重讀 `.env`,路由標籤指向舊所時照送新所,會在新帳戶照整份目標市價下單。模擬改綁真帳戶走同一條路;統一／群益換加密所時空窗內還會用 vault 在舊所下單,一併解掉。暫停掛不上(含 HALT 沒落在 workspace)就整次拒絕,`.env` 與清單都不動;掛上後 `.env` 寫失敗,暫停留著、指令回錯誤。其餘順序不動。測試 `tests/check_rebind_halt_first.py`(新)。

## 1.1.163 — 2026-11-14(runtime 單獨發:雲端 web、Telegram、排程報告生效;電腦版與 Codex 引擎隨下一版安裝包)

- **回覆一律寫在最後一個工具呼叫之後(`agent_turn._NO_NARRATION`,web、電腦版、Telegram 三份格式規則與 Claude、Codex 兩條引擎都帶到)**:上網找策略那輪,點子只在思考裡、旁白後接 `browser_close`,最後回覆只剩「上面已列出」,用戶看不到清單,下一輪說「列給我」又重找。規則明寫工具呼叫前的字與思考到不了聊天、清單與結果在所有工具做完後一次寫完、不准寫「上面已列出」「如上」;Telegram 段拿掉跟 `TelegramSink.on_tool` 不符的「工具呼叫前後會分開送」。兜底:有工具呼叫的回合最終回覆 ≤200 字又指向「上面」,stderr 記一行 `dangling_reference`(只帶長度與命中字樣,不改回覆)。測試 `tests/check_reply_after_tools.py`(新)、`tests/check_reply_format_plain.py`(Telegram 段釘字更新)。

## 1.1.162 — 2026-11-11(desktop 0.1.53)

- **`deferred_close` 一併收台指期根代號(`portfolio_reporter.deferred_close`,稽核 release-0153 Y2)**:收盤後按全部平倉,群益、統一的台指期延到開盤(`state/paper_tw_close.json` 的 key 是 TXF／MXF／TMF,群益的月份代號在 `manager/flatten._book_key` 已換成根代號),以前只收台股代號、台指期被濾掉,開盤前按啟動下單會取消延後的平倉,啟動框卻不講。現在回報帶這三個根代號(只認整串、不帶 `@spot`;月份代號不收)。電腦版 0.1.53 啟動框對台指期出 `tr.deferTxfCancel`;舊電腦版照舊句列出代號。測試 `tests/check_paper_twstock.py`、`tests/check_shell_start_box.js`。

## 1.1.161 — 2026-11-09(desktop 0.1.51)

- **資料卡改由 runtime 觸發(spec login-upgrade-buttons-0150 §1.1,desktop 0.1.50)**:`WebSink.on_tool_result` 讀執行指令類工具的輸出尾端 64 KB(`data_access_hit`;Read／Grep 這類不算),外殼有設 `BLAVE_DATA_ACCESS` 才比:`0` 時認 `DataAccessError:` 那行或 `_NO_ACCESS_MSG` → `denied`,`1` 時認 lib/data 印的 api 403 body → `err005`／`err007`(只有一個 ERR007 字樣不算)。一輪最多一張,`done` 之前送 `{"type":"card","id":"data-access","code":…}`,err005 優先;出錯或被 Stop 截斷的回合不送。Codex 那條在 `CodexTranslator._item` 把 `command_execution` 的 `aggregated_output` 交給同一個 `on_tool_result`。模型寫的記號與那段規則照留(舊外殼靠它)。契約 `references/turn-events.md`。
- **`BLAVE_DATA_ACCESS_WHY=relogin`**:外殼在 token 還在、`account_status` 401／`ACCOUNT_TOKEN_INVALID` 時帶。事實句講登入失效,回覆那條叫模型講要重新登入、不講方案。舊外殼不帶,原文不變。daemon 子行程讀 `state/data_access.json` 的白名單(`command_listener._DATA_ACCESS_VALUES`)一起收 `relogin`。
- **失敗代碼 `no_credit`(第六個)**:沒跑過工具的回合撞到 Blave AI proxy 402(`API Error: 402`、`api_error_status` 402、`INSUFFICIENT_CREDIT`)不再歸成 `not_started`。web 與 TG 各一組句子;api `FAULT_CODES` 沒加之前 `/report` 會丟掉這個代碼,web 退回顯示 message。
- 測試 `tests/check_data_access_card.py`(新)。
- **群益開通讀 worker 快照的錯誤碼欄位(`capital_connect.run_finish`,配合 blave-agent 同版的 `lib/capital_worker`)**:快照失敗時先讀 `code` 欄(整數才算;連線逾時的 `"timeout"` 不是登入碼),沒有這欄的舊 worker 才退回從 `error` 文字抓 `code=N`。群益連線類錯誤的判斷(`lib/account_capital.classify`)靠同一欄。測試 `tests/check_capital_connect.py`。

## 1.1.160 — 2026-11-07(desktop 0.1.49)

- **搬家不再因為輔助檔「讀」STRATEGY_NAME 就擋(`strategy_transfer._writes_strategy_name`,`check_name`)**:原本 strategy.py 以外的 `*.py` 只要出現 `STRATEGY_NAME` 這串字就回 NO_STRATEGY_NAME,scan.py 在圖表標題讀 `s.STRATEGY_NAME` 也被擋(Wei 的 ZEC 策略送不上雲端)。改用 AST:輔助檔只放行兩種讀法——屬性讀取(含 f-string 大括號裡的 `{s.STRATEGY_NAME}`)與裸名讀取;其餘任何出現都擋:各種綁定(`=`／`:=`／`+=`／加註型別、for／with／推導式目標、拆包、`del`、`global`／`nonlocal`、`import … as`、`from x import STRATEGY_NAME`、def／class／except as／參數／match 捕捉與 `{**STRATEGY_NAME}`、type 別名)、`x.STRATEGY_NAME = …`、`STRATEGY_NAME=` 關鍵字參數,以及名字當資料出現——str 或 bytes 字串(含 docstring 與 `getattr` 的參數)、註解,因為這些都能在執行時變成 setattr／globals() 寫入(稽核 0149 實測過 getattr 改指 setattr、bytes、docstring、AttributeError.name 四種會讓回測寫進別支)。輔助檔解析失敗照舊用子字串擋;`import *` 那條不動。執行時才拼出的名字(`"STRATEGY" + "_NAME"`)擋不到,舊的子字串規則也擋不到;從放行的讀取裡把名字取回來(例外物件的 `.name`、`__code__.co_names`、讀自己的原始碼,稽核實測 5 種)也擋不到,要堵只能退回子字串規則、連讀取一起擋:這道閘防照抄與一般寫法,不防刻意繞過。NO_STRATEGY_NAME 的 detail 改成 `<原因>: <檔名>`(helpers／wildcard／literal),電腦版依原因各給一句(`ho.err.nameOnce`／`ho.err.nameStar`／`ho.err.nameLiteral`),碼不變,舊電腦版照舊對到 `ho.err.name`。檢查在收檔那台跑:送上雲端要等這版發到機隊才放行,拉回這台電腦隨電腦版 0.1.49 生效。NAME_MISMATCH 照舊對到 `ho.err.name`。測試 `tests/check_strategy_transfer.py` 第 10 段(兩個方向、稽核那八種寫法,每個分支各一組突變)、`tests/check_shell_handoff_msg.js`。

- **排隊的 tick 帶上排定時間(`BLAVE_TICK_SLOT`,`command_listener._tick_due`)**:閘門開著時,wait_for_bar 子程序多一個環境變數,值是這個策略從上次啟動以來第一個輪到它的排程週期(epoch 秒)。排隊或還在跑時被略過的週期都算在下一次啟動裡。workspace 的 wait_for_bar 拿它判斷停滯節流:這段時間裡有節流分鐘(每刻鐘的 :00、:05)就輪詢,每個節流分鐘最多一次;斷線計時(`_track_gap`、`_track_lag`)也從它算,排隊的時間不算沒在輪詢。以前閘門讓 tick 晚 56 秒以上,那一輪就被節流丟掉,`gap_since` 會被重設,資料斷線的 P1 晚好幾小時或不發。閘門關著不帶。舊 workspace 不讀這個變數,新 workspace 沒拿到就照 tick 實際開始的時間判斷,跟以前一樣;兩邊誰先更新都不會比現在差,兩邊都更新才修好。測試 `tests/check_tick_gate.py` W、`tests/check_data_gap_alerts.py` G。

- **雲端視角做得出自訂研究報告(`_viewing_env_segment`)**:原本雲端視角的報告只能走 `references/cloud-handoff.md` R2 那六種模板,自己算表格再 `write_report` 的研究報告沒有路,agent 會回「雲端只能組模板資料包」。提示改指向新的 R7:資料檢查在這台電腦做,分析腳本經 step 2.5 heredoc 在雲端跑、把帶數字的 block 寫進 `tmp/cloud-report-<turn>-blocks.json`,敘述 block 由這台電腦寫進請求檔,固定的 research script 在雲端組好後呼叫 `lib.report.write_report`(id、title、type、block 形狀先驗;`image`／`meta` block 丟掉並列出;雲端 lib 沒有 `target_id`(2026-09-28 前)回 `template_unavailable`)。經 SSH 跑沒有機器 token、寫入前不做平台驗證,所以 publish 寫完會在同一次呼叫裡等 uploader 最多 100 秒,上傳被拒照 refused 回來(同 id 重送);修 WARNING 走 `replace` 模式同 id 覆寫(腳本把 `BLAVE_TURN_ID` 設成 `desktop-<turn>`,`write_report(replace=True)` 才認得出是自己寫的),不再多出 `<id>-2`;NaN／Infinity 拒絕帶編號與分析 key;分析腳本在雲端也印探針三個數,門檻以雲端那次為準。引擎在等上傳時砍掉 ssh(沒拿到 JSON 那一行)不准再 publish(會多一份 `<id>-2`),改跑新的 `status` 模式:從 ledger 找這個對話 35 分鐘內那一份,回 sent／pending／refused,沒寫過回 `{"status": "none"}`;R7.5 分寫兩個引擎:Claude Code 的 `Bash` 給 180000ms,Codex 的 `exec_command` 設 `yield_time_ms` 30000、拿到 session id 用 `write_stdin` 輪詢、不重跑。`replace` 只在 ledger 那筆 35 分鐘內(電腦版一則回覆的牆鐘上限 `_TURN_WALL_CLOCK_SEC`)才放行,超過回 `replace_expired`、不寫。replace 被拒的判斷改比 `sent/` 與 `failed/` 兩份的 mtime(搬檔不改 mtime,新的那份就是這次寫的),不再隔 1 秒猜。丟掉圖片時 agent 講自己的一句(圖在這台擷取、帶不過去),不提議更新雲端主機;sent／pending 一律用 R6「幾分鐘內出現」那句。測試 `tests/check_cloud_report_script.py` 加 R7 段,含一段用真的 `lib/report.py` 跑的(含 ssh 被砍後走 status、replace 逾時),暫存目錄跑完刪掉。

- **HALT 的 `unexplained` 帶出(配合 blave-agent 2026-11-07-c 的 `lib/guard.annotate_halt`)**:`portfolio_reporter.halt_state` 多帶 `halt.unexplained`(`_halt_unexplained`:`[{park_id, venue, symbol, at, reason}]` 最多 5 筆,park_id 截 80、reason 截 200)。已經 HALT(多半是用戶自己按的停止)時,群益／統一停放單帳戶讀 3 次對不上,對帳器不覆寫 HALT 的來源與原因,改記進這一欄;api 依新的 park_id 補一則 halt P1。api 要先上;舊 lib 不寫這欄,報告就不帶,行為照舊。

## 1.1.159 — 2026-11-06(desktop 0.1.48)

- **群益實盤 K 棒改吃群益行情(配合 blave-agent 2026-11-07-a 的 `lib/capital_quote`)**:雲端 Windows 的 live tick 子行程也帶 `BLAVE_TW_BROKER`(`_strategy_subprocess_env` 雲端 Windows 分支補 `_tw_broker_flag()`,backtest 不帶),`lib/data` 才知道這台綁群益、去讀 worker 寫的 `state/capital_bars_TXF_1m.json`;舊 lib 只認統一的電腦版,所以 runtime 先發無害。解綁群益時連行情快照一起刪:電腦版 `capital_local.drop_local`、雲端 `capital_connect.drop_vault`。`portfolio_reporter` 一行註解改指 `lib/data._with_broker_tail`。

- **解除綁定就清這一家的帳本(Wei 2026-11-06,desktop 0.1.48)**:**清不清由畫面決定**——`credentials_remove`、`close_then_unbind` 的 args 帶 `clear_book: true` 才清(新電腦版與 web 只在回報 `unbind_clears_book` 為 true 時帶);綁定(`credentials`)擠掉的那家一律不清,帶了旗標也忽略(電腦版 daemon 與 api 拒收這個欄位)(`close_then_unbind` 把旗標記進請求檔帶到收尾);沒帶的(≤0.1.47 電腦版、舊 web、agent 對話綁定)照舊保留帳本、全部解除時停放。api 要先上(desktop_auth 的 `credentials_remove`、agent_command 的 `close_then_unbind` 收 `clear_book`)。以下是帶旗標時的行為。`credentials_remove`(含 `close_then_unbind` 收尾、〔自己處理並解除〕)對真的從 `.env` 拿掉的每一家呼叫 workspace 的 `lib.portfolio.reset_venue_book(venue, "unbound")`:seed 寫 `venue_reset`、拿掉這家的 `pending` 與 `venue_account`,釋放這家的未確認停放單,刪統一／群益的 `*_pending_sent.json`;別家的列與成交、`seeded_at`、`own_only_basis` 不動,`ledger_seed.json` 不刪也不整檔重寫。接著刪 `manager/last_reconcile.json`;沒有一家剩下時連 `state/venue_account.json` 整檔刪,只解除其中一家時只拿掉指到這家的 `pending`／`book_hold`／`bind_reset`／`venue`。全部解除時在停 reconciler 之後才清;停不掉也清(HALT 擋進場腿,空帳本沒有減倉腿)。不再停放到 `state/unbound_account_state.json`;舊版留下的停放檔照舊在同一組金鑰接回時放回。換金鑰(同一家重寫)不算解除。workspace lib 沒有 `reset_venue_book` 時照舊(帳本保留、全部解除時停放)。seed 的讀改寫一律上 `state/ledger_seed.lock`(跨行程,lib `_seed_lock`),解除不會跟還在跑的 reconciler 互蓋;寫 seed 是提交點,之後放停放單、刪 pending_sent 做不完的記在 `state/venue_reset_todo.json`,讀那一家帳本前補做(只是清理,補不完不擋);停放單與統一／群益晚到成交,送出時間早於 `venue_reset` 的一律不入帳,不靠刪檔成功;對帳器把這種晚到成交記成 audit `late_fill_dropped_after_reset`,不記 `late_fill_adopted`(`book_late_fill` 回 None)。過期的全部解除不再停放。報告新增 `unbind_clears_book`(workspace lib 有 `reset_venue_book`):電腦版與 web 只在 true 時講「接回同一帳戶算手動部位」,否則退回 keepOld。

## 1.1.158 — 2026-11-06(desktop 0.1.47)

- **雲端群益用 Administrator 身分平倉(`portfolio_reporter.CAPITAL_ADMIN_FLATTEN_ON`,預設關)**:開著時,雲端 Windows 的 bridge 身分登不進群益、但機器上有 Administrator 密碼,範圍裡有群益的平倉(close_all、close_then_unbind)改經 `capital_connect.run_detached_as_administrator` 起一次性排程(`BlaveCapitalFlatten`,跑 `state/flatten_admin.cmd`,清掉 `BLAVE_AGENT_LOCAL`),flatten 放開 `state/flatten.lock` 後刪排程。排程起不來就照舊用 bridge 身分起(群益記手動平)。`can_flatten`、`manual_close_venues`、listener `_manual_venues` 跟著認「可換身分」。要等 Windows 測試機上 1 口微台真單驗過(成交、刪排程不砍程式、worker 同時登入不互踢、密碼不進 log)才翻 true;翻的同一版補 `references/capital-broker.md` 與 `manager.md`。

- **電腦版 daemon 自己校時(`local_daemon._clock_loop`)**:綁著群益或統一時,每 10 分鐘 GET 一次 api 的 `/fx_rates`(公開、只讀 Redis),回應的 Date 交給 `lib/tw_clock.note_reply` 寫進 workspace 的 `state/clock_skew.json`。沒有 Blave 資料權限的電腦版原本拿不到校時樣本,台指期新倉的時鐘閘等於沒作用;時鐘快超過 60 秒時,預開盤送出的市價單會被當成「沒成交」每輪重送。tw_clock 用檔案路徑載進私有模組,skew 檔指定絕對路徑,不受執行緒 cwd 影響;workspace 沒有 `lib/tw_clock.py` 就跳過。

- **策略改名(`rename_strategy {name, display_name}`,spec strategy-rename-2026-11-05)**:側欄〔改名〕的直接指令,web 與電腦版兩個視角都走它,不經 agent。在 workspace 子行程跑 `lib.strategy.rename`(名稱規則、只改 `DISPLAY_NAME` 那一行、版本 hash 換寫法都在 lib);ack `{display_name, changed}`,改了才推一次 strategies。拒絕碼 `UPDATE_REQUIRED`(lib 沒有 `STRATEGY_RENAME`)／`TURN_RUNNING`(機器上有對話回合;排程報告的不算)／`JOB_RUNNING`(這支在背景重跑或回測鎖被佔)／`BAD_NAME`／`DUPLICATE`／`NOT_FOUND`／`NOT_LITERAL`／`BAD_ARGS`。`local_daemon.ALLOWED` 加它(api 先上 ALLOWED 與 `CLOUD_COMMANDS`)。
- **報告每支策略帶 `renamable: true`**(lib 有 `STRATEGY_RENAME` 才帶;`strategy_reporter.lib_renames`,同 `lib_restore_in_place` 的文字比對):頁面沒有這個欄位就不出〔改名〕。
- **改名不算改碼(canon strategy-versions §2)**:runtime 自己比 hash 的三處改成不算 `DISPLAY_NAME = "…"` 那一行(只認改名寫得出的形狀:一個字串字面值、可帶註解;同一行還有別的碼照算)、舊的整檔 hash 也認(`strategy_reporter.code_hash`／`hash_matches`,跟 lib 與 shell 跑同一份 `tests/fixtures/code_hash_name.json`):還原的背景重跑(`_version_code_hash`、`_file_is_version`:lib 會改名時釘不算名字的 hash,因為還原保留目前的名字)、更新績效的計畫(`_refresh_plan`)、組合預覽(`portfolio_reporter._same_code`)。
- 測試 `tests/check_rename_command.py`(新)、`tests/check_strategy_rename.py`(新,lib)、`tests/fixtures/api_agent_command_allowed.json` 加 `rename_strategy`。

- **拉回這台電腦的本機傳法(`strategy_import` 本機模式收 `{name, to?, stage, files:[{f, sha256}]}`)**:電腦版主行程比過兩份 sha256 後把檔寫進 `state/transfer_in/<stage>/`,daemon 讀檔時不跟 symlink、再驗一次 sha256 與上限,讀完一律刪暫存;雲端主機收到 `stage` 一律拒。`local_daemon` 把 `strategy_import` 從 `CLOUD_ONLY` 移進 `ALLOWED`(外殼只讓主行程送,`daemon.js MAIN_ONLY_COMMANDS`);api 白名單不變。測試 `tests/check_strategy_transfer.py` §9、`tests/check_shell_transfer.js`。
- **搬策略動作卡(`--handoff-card`)**:外殼帶這個旗標時 prompt 掛 `_HANDOFF_RULE`,用戶在對話裡要搬策略,agent 只寫兩句加 `<handoff dir="up|down" name="<資料夾名>"/>`,`WebSink` 送 chunk `{"type":"handoff","dir","name"}`(名字過 `strategy_transfer.NAME_RE`,被 Stop 截斷不送),四個 sink 都剝。沒帶旗標的舊外殼照舊走 `references/cloud-handoff.md`。測試 `tests/check_await_marker.py`。
- **策略搬家不經 agent(`strategy_import`、`strategy_export`,新模組 `strategy_transfer.py`;電腦版 0.1.47 送上雲端／拉回接這兩條)**:import 把電腦版送來的 `strategies/<name>/*.py` 寫進一個新資料夾(名字被佔就 `<name>_N`,檔案、單檔版、下單設定三張表、`state/deployments.json`、crontab 任一個有就算佔,從不覆蓋),逐檔 `.handoff` → 讀回比 sha256 → 換名,半途失敗只刪自己寫的檔與自己建的資料夾;換名時只改 `STRATEGY_NAME` 那一行、`DISPLAY_NAME` 加（N）;`STRATEGY_NAME` 必須是最上層唯一一個字串常數(可帶型別標註),讀不到拒(NO_STRATEGY_NAME)、跟資料夾不同拒(NAME_MISMATCH),否則回測會寫進別支策略;helper 檔提到 STRATEGY_NAME、或任何檔有 `import *` 也拒(NO_STRATEGY_NAME),擋複製來的 helper 跨檔改名;例外是 Type B 而且搬來的每個檔都沒提到 STRATEGY_NAME、也沒 import lib.runner(不回測、不寫 stats),照資料夾代號搬、只試跑;用到目的地沒有的 `lib.*`、自訂 allocator → NOT_PORTABLE,什麼都不寫。雲端收資料來源金鑰(只收 `DATA_<來源>_<欄位>`)寫進 `.env` 受管區塊(持 `.env.lock`,0600),本機不收。寫完背景跑一次:Type A／C 安靜回測(`BLAVE_MODE=backtest BLAVE_QUIET=1`,目的地的 v1),Type B 會下單或編不過就不跑,其餘試跑 120 秒;試跑也帶 `BLAVE_MODE=backtest BLAVE_QUIET=1`,不管程式碼指到哪支策略,runner 都不寫 live state.json、對帳器也不會當成 tick。進度寫 `strategies/<dest>/transfer.json`,`strategy_reporter` 以 `transfer` 帶上去(回測成功後刪檔;失敗沿用重跑的錯誤碼;一週後不再回報),也進 strategy marker(只在檔案存在時加欄,其餘策略的 marker 不變)。export 讀 `*.py`(不跟 symlink、跑出來的檔不帶、其餘列在 `left_behind`),交給 api 的 `/export` 暫存,ack 只帶檔名與 sha256。`delete_strategy` 會一起停掉搬家的背景跑(先刪紀錄再殺,被殺那一跑的結算不會把檔寫回正在刪的資料夾);listener 重啟會接回或結算。`local_daemon` 先把兩條放在 `CLOUD_ONLY`,本機的 import 等 0.1.47 外殼定好傳法再開。名字與檔名另拒 Windows 保留名(con、nul、com1.py…,不分大小寫)。測試 `tests/check_strategy_transfer.py`(新)、`tests/fixtures/api_agent_command_allowed.json`,`check_stats_mtime_consumers`／`check_runtime_atomic_file`／`check_state_read_retry` 登記新的讀寫點。

## 1.1.157 — 2026-11-05(desktop 0.1.45)

- **統一登入等鎖逾時(`president_connect.LOGIN_STATES` 加 `"BUSY": "timeout"`)**:lib 的登入鎖被另一個登入佔著、等不到時回 BUSY,頁面當成「逾時」那一態,不算新的一類錯誤。BUSY 不寫 STOP、不佔一天的登入次數(lib/president_vault)。
- **平倉後解除綁定(`close_then_unbind {env, request_id?}`)**:只平要解除的那幾家(flatten `--venues`),全部成交而且重讀歸零,才跑原本的 `credentials_remove`。沒平完、結果不明(統一 0000 沒回報成交)、或 flatten 沒跑完,就停住(`held`),金鑰和暫停都保留,不會自己再送。台指期休市、群益在這個身分下平不了、workspace 的 flatten.py 太舊,這三種情況什麼都不做。等待中的請求放在 `state/unbind_after_close.json`,雲端 listener 和電腦版 daemon 都在指令執行緒上推進,重開後接著做。報告新增 `can_close_unbind`、`last_flatten`、`unbind_after_close`、`txf_session`。舊的 `credentials_remove` 行為不變,只多清掉同一家等待中的請求。進行中時拒絕整機的 `resume`／`resume_wait`(帶 `strategies` 的照舊),解除前也確認當初掛的 HALT 還在、沒被換過;不在就停住(`resumed`),不刪金鑰。flatten 的 `--venues` 裡有任何一家沒讀到部位,整次就算沒平(`unread`)。需要同版 workspace 的 `manager/flatten.py`;api 要先把 `close_then_unbind` 加進 ALLOWED。

## 1.1.156 — 2026-11-04

- **名稱帶 [] 或（）的策略也寫名稱(`_display_name`、`_NAME_FOLD`)**:1.1.155 把含 `[]（）` 的 DISPLAY_NAME 整個退回代號,29026 canary 的「[測試] 台積電 1 分 K 均線交叉」「ETH 均線交叉（4h）」因此在回覆裡寫成 canary_2330_1m、eth_ma_cross_4h。改成換字照用:`[]` 換全形 `［］`(收不掉事實行),`（）` 換半形 `()`(偽造不了 `_named` 包代號的（）)。`、;:；：「」` 與分行／格式字元照舊退回代號。整串包在 `[]` 裡的值(TEMPLATE_A／C 的佔位名,判法同 api `openclaw/marketplace.py`)換字前先退回代號,複製範本沒改名不會把佔位字串當名稱。
- **列舉策略只寫名稱(`_STYLE_RULES`、`_SUGGEST_ANCHOR_TAIL`)**:風格規則與逐輪錨加一句,列舉幾支也只寫名稱、名稱後不括代號,代號只在用戶要動檔案或要對照時才附;設定檔、工具結果只看到代號時照上線現況或 DISPLAY_NAME 換成名稱。上線現況那一行的定稿句不動(`check_deploy_prompt_010` 逐字鎖)。

## 1.1.155 — 2026-11-04

- **回覆提到策略寫顯示名稱,不寫程式代號(`agent_turn._STYLE_RULES`,web、電腦版、App、Telegram 共用;Wei 拍板)**:風格規則加兩條。策略寫 `DISPLAY_NAME`,沒有就用 `# Strategy:` 或用戶慣稱,都沒有才用代號;交易所與券商寫名稱不寫 id(新表 `_VENUE_NAMES`:president 統一期貨、capital 群益期貨、paper 模擬交易,中英各一,字照 shell `i18n/zh.po`、`en.po` 的 msgstr,測試釘住)。建議規則 `_SUGGEST_RULE` 與逐輪錨 `_SUGGEST_ANCHOR_TAIL` 改成同一個退路順序。
- **模型拿到的策略事實帶顯示名稱**:`_deploy_state_line` 每一列寫「顯示名（代號）」,工作頁狀態(`build_prompt` 的 viewing_strategy)寫「顯示名」(代號 x)。名稱由新的 `_display_name` 用 `strategy_reporter.strategy_consts` 取 DISPLAY_NAME 常數(只解析不執行,只讀檔頭 64KB,吃 BOM);每列先切 15 支才查名稱,工作區幾百支時每輪最多解析 60 個檔。名稱含事實行的分隔字、（）「」或 Unicode 分行／格式字元(會偽造代號或斷行)、沒有、跟代號相同,代號含路徑分隔、磁碟機字母(Windows `D:x`)或絕對路徑,讀檔解析失敗,都退回代號,回合不受影響。雲端視角不查本機同名資料夾。
- **停止鈕那一句不露程式名(`_stop_note`、`_STOP_SCRIPT_WORDS`)**:`turn_stop.money_label` 的標籤(`lib/order_*`、`manager/flatten`、`reconciler.py`、`close_symbol`…)在給用戶看的句子裡換成平倉程式、下單程式;`manager/stop_strategy.py` 停排程、收行程,帶 `--flatten` 才平倉,標籤分不出有沒有帶,寫「停止策略的程式」;表外寫背景程式,同詞只寫一次;「下單腳本」統一成「下單程式」。英文句改用逗號分隔、句首大寫。`money_label` 本身不動(它也是判定會動到錢的規則,`check_turn_stop` 鎖它的輸出)。
- 測試 `tests/check_strategy_display_names.py`(新)、`tests/check_stop_note_steps.py` ⑥(列舉 money_label 每種輸出)、`tests/check_turn_stop.py`、`tests/check_reply_rules_018.py`、`tests/check_reply_format_plain.py`、`tests/check_state_read_retry.py`(EXEMPT 補 `_display_name` 一列)。交易所 id 用 `venue_traits` 常數,`check_venue_traits` 照舊綠。

## 1.1.154 — 2026-11-04

- **回覆語法規則寫得更明確(`agent_turn.WEB_FORMATTING_RULE`)**:1.1.153 canary 實測三句仍是粗體小標加清單。明寫不要「**主題**：內容」與清單項目開頭加粗、分段空一行、不用破折號。Telegram 不動。

## 1.1.153 — 2026-11-04

- **web 與電腦版的回覆語法規則改成預設寫句子(`agent_turn.WEB_FORMATTING_RULE`,`LOCAL_FORMATTING_RULE` 跟著衍生;Wei:這條鼓勵粗體行分段加清單,整站 AI 味變重)**:拿掉「要分段就用粗體行」與「可用粗體、清單」,改成三件以上同類的事才用清單、不用粗體當小標。Telegram 的語法段不動。測試 `tests/check_reply_format_plain.py`(新)。

## 1.1.152 — 2026-11-02(desktop 0.1.41)

- **聊天裡的澄清表單(spec designer agent-clarify-form-2026-10-31 §1;Wei 拍板排 0.1.41)**:要做台指期回測、缺兩個以上設定時,模型寫兩句＋自成一行 `<form id="txf_backtest" …/>`(只寫用戶講過的屬性),runtime 剝掉、另送 `{"type": "form", …}` chunk;題目、選項、預設、起始年、資料那一句都由 `agent_turn._FORM_CATALOG` 與環境決定(雲端 2011;電腦版 TXF 1998／MXF 2001／TMF 有資料 2011、沒資料 2024;`BLAVE_DATA_ACCESS=0` 時分 K 那題帶 `note`,`signed_out` → `nodata_signed_out`、其餘 → `nodata`)。`extract_form` 取最後一個合法標記,id 不在型錄或格式不合只剝不觸發;四個 sink 都剝(`WebSink`／`LocalSink`／`ReportSink` 送 chunk 的順序是 text_replace → export → form → suggestions → done,被 Stop 截斷不送;`TelegramSink` 只剝),`visible_text` 也剝。規則 `_FORM_RULE` 只在新旗標 `--clarify-form` 時由 `build_prompt` 逐輪掛在建議錨之前(兩個呼叫點都帶;TG 永遠不掛);`web_bridge` 收 `context.clarify_form is True` 才帶旗標。AGENTS.md › Response Style 加一條(根 VERSION 同 commit bump)。**出貨順序:api(v041-clarify-api:歷史剝 `<form`／`<await`、`/report` 驗型錄重建 form chunk、`clarify_*` 埋點白名單)先上**;沒旗標就沒規則,舊外殼零影響。契約 `references/turn-events.md`。測試 `tests/check_clarify_form.py`(新)、`tests/check_await_marker.py`、`tests/check_web_bridge_suggest_mode.py`。
- **Windows 的 `--allowedTools` 補上 PowerShell(`agent_turn.allowed_tools()`;win-e2e-0.1.40 desktop-win-test-6 備註)**:1.1.151 只把 PowerShell 加進 `chat_tools()` 的 `--tools`,聊天回合的 `allowed_tools=` 還是固定的 `ALLOWED_TOOLS`(`Bash,Read,Write,Edit,Glob,Grep`),沒裝 Git 的 Windows 上 PowerShell 能跑只是因為回合走 bypassPermissions。新的 `allowed_tools()` 照同一條規則只在 win32 加 `PowerShell`,`chat_tools()` 改從它組,聊天回合的 `ClaudeAgentOptions` 帶它;非 Windows 清單不變、排程回合照舊(`scheduled_allowed`、`SCHED_BLOCKED_TOOLS` 仍擋 PowerShell)。白名單裡的 shell 工具都在 `SHELL_TOOL_MATCHER` 與四道守門的覆蓋內。測試 `tests/check_powershell_tool.py` ①b(win32／非 win32、`--tools` 裡的 shell 工具都在 `--allowedTools`、AST 釘住呼叫點;拿掉修正 5 條紅)。
- **工具後的語言提醒,中文回覆時改用中文寫(`agent_turn.lang_reminder`、`_ZH_REMINDERS`;0.1.39 Mac e2e 安裝回合旁白變英文,Wei 選 A)**:判定沒錯、系統規則與尾端錨都到了,模型讀完英文工具輸出與 references 後旁白仍會飄成英文(本機 transcript:Sonnet 5.5 工具後 90/439、第一個工具前 5/207),當時緊貼在它前面的提醒自己也是英文。zh／cn 各用自己的字體寫,沒設定而判成中文的用同一句點明「繁體或简体跟用戶打的字一樣」;其他語言與自訂語言那句一字不變。只有電腦版掛這道 hook,機隊不受影響;Codex 沒有 PostToolUse,不變。實際比例待 29026 試發後量。測試 `tests/check_reply_lang_rule.py`。
- **Codex 沒憑證時不再空等(`codex_engine.run`、`agent_turn._fault_code`、新 code `needs_login`;openai/codex#30514)**:`codex exec` 沒憑證會重試 401 約 15 秒(0.166.0 實測)才 turn.failed。串流第一則 `error` 認出 `401 Unauthorized: Missing bearer or basic authentication` 就收掉子行程;任何 401 都回 `needs_login`,電腦版畫登入卡。`auth.json` 內容不全(`{}`)的 `plan type is required for chatgpt authentication` 同樣算。其他措辭的 401 不提早收(可能是 Codex 自己會刷新的 token)。

## 1.1.151 — 2026-11-01(desktop 0.1.40)

- **沒裝 Git 的 Windows 上 Claude／Blave AI 引擎拿回 shell(`agent_turn.chat_tools`、`SHELL_TOOLS`／`SHELL_TOOL_MATCHER`;win-e2e-0.1.39 F2,P1,0.1.38 起)**:1.1.149 的聊天回合白名單只有 Bash;沒有 Git for Windows 時 CLI 不給 Bash、改給 PowerShell,白名單又沒有 PowerShell,整輪沒有任何 shell、回測跑不了。win32 的白名單加上 `PowerShell`(其他平台不加);有 Git Bash 的機器(雲端 Windows 機隊:`install_windows.ps1` 裝 git、snapshot 驗 Git Bash)CLI 不開 PowerShell 工具,`--tools` 裡的名字被 CLI 靜默略過(隨包 2.1.281 實測 init 的 tools 只剩 Bash、Read),行為不變。四道 PreToolUse 守門(`_bg_guard_hooks`、`_cred_bash_guard_hooks`、`_secret_code_bash_guard_hooks`、電腦版的 `_sched_guard_hooks`)matcher 從 `Bash` 改成 `Bash|PowerShell`,否則 PowerShell 指令全部繞過。指令解析補 PowerShell 寫法:排程器守門認 `Register-／Set-／Unregister-／Enable-／Disable-／Start-ScheduledTask`(與 `-ScheduledJob`);改寫券商密碼程式檔的守門認 `ri`、`sc`、`ni` 等短別名與 `[IO.File]::WriteAllText` 這類 .NET 寫檔。背景回測守門的理由句「Bash tool's `timeout`」改成「shell tool's」。回合狀態列分類、碰過的策略、TaskOutput 沿用上一個 shell 指令的分類,PowerShell 比照 Bash。測試 `tests/check_powershell_tool.py`(新;白名單 win32／非 win32、原始碼與實際掛載兩層列舉「掛在 Bash 上的 hook 都涵蓋 PowerShell」、各守門的 PowerShell 寫法;拿掉修正會紅)、`check_cred_guard`／`check_bg_backtest_guard`／`check_desktop_sched_guard` 的 matcher 斷言改認 `SHELL_TOOL_MATCHER`。真機未驗:要在 desktop-win-test-6(沒裝 Git)重跑 F2 那一句。
- **shell 守門稽核修正(v039-win-shell-fix 稽核 P1-1、P2-1–P2-5、P3)**:P1-1 PowerShell 短別名(`ri`、`sc`、`ni`…)只在 PowerShell 工具、而且只在指令位置才算寫入(`_PS_ALIAS_WRITE_RE`)——上一筆把它們當裸字比對,`grep -ni`、`grep -ac`、兩個字母的搜尋字讀券商程式檔或 `amounts.ui.json` 在各平台都被擋;P2-1 排程器守門認 `$t = Register-ScheduledTask`、`& "schtasks.exe"`、`Start-Process`／`saps`、`cmd /c`、`powershell -Command` 轉一層的寫法(`_WIN_PREFIX`、指令位置錨點、引號包住的名字);P2-2 背景回測守門認引號包住的直譯器路徑(帳號名稱有空格的 Windows)與 `py` launcher;P2-3 寫檔守門補 `[IO.File]::Open`(寫入模式)／`OpenWrite`／`Create`、`StreamWriter`／`FileStream`、`.Delete()`／`.CopyTo()`、`-Path:` 寫法、`-OutFile` 與 Bash 的 `curl -o`／`wget` 下載存檔;P2-4 credentials 守門:資料夾或其中任何東西以路徑形狀(`credentials/`、`..\credentials`)出現在複製／搬移／封存的來源位置就擋(`Copy-Item -Recurse`、`Compress-Archive`、robocopy、xcopy、tar、zip、cp…;目的地、單獨一個英文字 `credentials` 不算——`git commit -m "move credentials check"`、`rsync --exclude credentials` 放行),萬用字元認 `[`,8.3 短檔名(資料夾 `CREDEN~1`、檔名 `CAPITA~1.JSO`)也算;P2-5 win32 回合照隨包 CLI 的判斷(`git_bash_path`:`CLAUDE_CODE_GIT_BASH_PATH`、兩個 Program Files 路徑、PATH 上第一個 git 接 `..\..\bin\bash.exe`,cwd 用 workspace)確定沒有 Git Bash 時設 `CLAUDE_CODE_USE_POWERSHELL_TOOL=1`(`powershell_tool_env`);有 Git Bash 或判斷不出來就不設、照 CLI 自己的預設——設 `0` 萬一跟 CLI 判斷不一致,CLI 沒有任何 shell、每一輪 exit 1;遠端旗標打開時兩種 shell 的守門都涵蓋;P3 比對前拿掉 PowerShell 反引號跳脫、`powershell`／`pwsh -EncodedCommand`(`-e`、`-ec`、`-enc`…)一律擋(兩種 shell 工具都算)、`_TEXT_CMDS` 補 Write-Output／Select-String。Bash 工具在非 Windows 的決定照 82f71b37:一組 59 條日常讀寫指令逐條比對相同(測試 ③b 釘住),唯一刻意的改變是從 credentials/ 複製東西出去(P2-4)。測試 `tests/check_powershell_tool.py`(③ 擴充、③b Bash 對照表、⑤ Git Bash 判斷、KNOWN_GAPS:Start-Process 脫離、Start-Job、執行時組出的名字、資料夾萬用字元、整個 base 資料夾封存)、`tests/check_secret_code_guard.py`(grep 讀取放行)、`tests/check_sched_bash_guard.py` ⑤(win32 的 env 釘值)。

## 1.1.150 — 2026-10-31(desktop 0.1.39)

- **建議下一步那句的說明改成「點了就原句送出」(`agent_turn._SUGGEST_RULE`;designer suggest-direct-send-2026-10-31,desktop 0.1.39 托盤點了直接送)**:原本寫「會填進用戶的輸入框、由用戶自己送出」,改成「用戶點了就原句送出，所以要能直接照做」;里程碑、長度、禁語不動。web 跟進前仍是填入,新規則配填入的外殼不會壞,出貨順序不卡。測試 `tests/check_suggest_rule_026.py`(改一條)。
- **回合來源 `origin`(spec mobile-agent-chat-mvp §2.8;手機 App 跟 agent 對話 MVP)**:`web_bridge` 讀 inbox 訊息的 `context.origin`(api 由伺服器寫),只認 `web`／`app`,其他值或缺值當 `web`(`turn_origin`);存進佇列 entry,`_dispatch` 用排在最前那句的來源 `turn_slots.acquire(sid, origin)`(不再寫死 `"web"`),spawn 時以環境變數 `BLAVE_TURN_ORIGIN` 交給 `agent_turn`——**不加 argv 旗標**(電腦版包舊 runtime 時新旗標會讓 argparse exit 2)。`agent_turn` 只把來源寫進回合 log(`[agent_turn] turn origin=…`),提示詞、規則、工具一律不變;電腦版外殼對手機來的回合設 `BLAVE_TURN_ORIGIN=app`(desktop 0.1.38;Wei 拍板中轉改排 0.1.38)。`command_listener._cmd_halt` 的 `"web"` 不動。舊 api 不送 origin = 照舊當 web。測試 `tests/check_web_bridge_turn_origin.py`(新)。

## 1.1.149 — 2026-10-31(desktop 0.1.37)

- **電腦版沒 Blave 資料時,回覆只講缺哪份資料＋一句「要有方案」(沒登入時改成「要先登入 Blave」)(`agent_turn.data_access_rule`、`DATA_ACCESS_WHY["no_plan"]`;Wei 回饋:條件清單太複雜、不要提 API)**:access=0 那段不再要模型列條件(試用／雲端方案或主機／API 方案／按小時餘額),明講不提 API 方案、試用與按小時計費,也不報價、不給步驟(卡片處理);事實段照舊完整給模型判斷。`no_plan` 的事實句拿掉「(雲端方案或 API 方案)」。access=1 的 `ERR007` 改成講資料停了、要有方案,body 列的 API 方案不轉述;例外是用戶問自己寫程式、用自己建的 key 打 Blave API,照 `references/billing.md` 回答。測試 `tests/check_data_access_lang.py`(改一條、新增六條)。
- **`venue_traits` 多一個 `snapshot_settle_wait`(群益、統一設 true;`runtime/venue_traits.py` 照舊逐位元組同 `lib/`)**:`manager/flatten.py` 的 `_settle_marker` 改讀這個 trait,不再比 venue id 字面值;行為不變(vault 的 `ORDER_SETTLE_S`,下單記號先找 vault 的 `last_order_at`、沒有再找 `lib.order_<venue>`)。runtime 本身沒讀這個 trait。測試 `tests/check_venue_traits.py`、`tests/check_flatten_settle_lag.py`。
- **電腦版多條對話同時跑(desktop 0.1.37 對話分頁,技術方案 chat-tabs-parallel-tech §1.3–§1.4)**:`agent_turn.PROXY_BASE_URL`／`session_store.PROXY_BASE_URL` 改認環境變數 `BLAVE_PROXY_BASE`(新檔 `local_proxy.proxy_base` 解析網址,只收 `http://127.0.0.1:<port>`、不帶帳密／query;`http://127.0.0.1:1@evil.example` 這種不收;其餘照舊 `https://api.blave.org/openclaw/proxy`;外殼把它指到本機帳號轉送口,回合環境裡的 `BLAVE_PROXY_TOKEN` 換成一次性的轉送 token,帳號 token 回合中照常輪替;雲端 bridge 不設它,行為零變化)。雲端交接改成每輪一個子資料夾 `tmp/cloud-handoff/<turn>/`(`<turn>` = 對話 id,`handoff_folder`;`mcp_rule` 寫明資料夾名並要 agent 在 `get_ssh_access` 帶 `handoff_dir`,對齊 api 分支 v037-tabs-api;`_remove_cloud_handoff_dir` 帶 session_id 時整個拿掉這一輪的子資料夾、別條的子資料夾不碰;根目錄的檔(漏帶 handoff_dir 時 api 退路把金鑰放在根目錄,可能別條正在用)不論帶不帶 session_id 都只清超過 20 分鐘(`HANDOFF_ROOT_STALE_S`,憑證效期 15 分鐘加 5 分鐘)的,資料夾不動;`references/cloud-handoff.md` 本機與主機的固定檔名都帶 `<turn>`)。`browser_rule` 多一句 `browser_busy`(內建瀏覽器同時只給一輪用,別條拿著時等到逾時回這個);LocalSink 多一段 `parallel_rule`(下單、平倉、改下單設定或改策略檔之前先重讀部位與檔案)。**出貨順序:api(v037-tabs-api)→ 這版 runtime 隨電腦版 0.1.37 同包**;舊外殼不設 `BLAVE_PROXY_BASE`,照舊。測試 `tests/check_cloud_handoff_cleanup.py`、`tests/check_cloud_handoff_reference.py`、`tests/check_shell_account_relay.js`、`tests/check_local_proxy_base.py`。
- **web 與電腦版的回覆規則多一句:附網址寫成 `[來源標題](網址)`、不貼裸網址(`agent_turn.WEB_FORMATTING_RULE`,`LOCAL_FORMATTING_RULE` 跟著衍生;spec designer/chat-long-url-2026-10-30 §4,Wei 拍板)**:長網址在聊天欄會佔好幾行,外殼與 web 縮短顯示只是最後一道防線。Telegram 吃的 `_STYLE_RULES` 不動。測試 `tests/check_reply_rules_018.py`(新增一條)。
- **聊天回合限縮內建工具清單(`chat_tools`,spec slim-4-agents-md-trim-2026-10-30 B 項)**:聊天回合比照排程回合設 `options.tools`(SDK 轉成 `--tools`)= `ALLOWED_TOOLS` + `web_tools_off` 沒關掉的 WebSearch／WebFetch(雲端照舊有、電腦版照舊沒有)+ TaskOutput + ToolSearch;Codex 不設。引擎預設會載入 CronList、Workflow、NotebookEdit、Skill 等 agent 從沒用過的工具,電腦版開發版(Claude Code 引擎、Sonnet)同一句 hi 首次呼叫 input 43,523 → 34,002 token;內建瀏覽器(延遲載入,經 ToolSearch)與回測實跑正常;引擎升版新增的內建工具不再自己長進 prompt。MCP 工具不受影響。測試 `tests/check_sched_bash_guard.py` ⑤(雲端聊天回合的 tools= 改為 chat_tools、另驗各表面的清單)。
- **電腦版狀態檔多三個「正在做」欄位(`command_listener.flatten_running`／`_record_flatten`／`optimize_running`／`_mark_perf`、`local_daemon.write_status`;desktop 0.1.37 每天 06:00 自動更新不在這些時候重開,更新膠囊稽核 P3-5)**:`daemon.flattening` = 全部平倉行程還活著——local mode 每起一支 flatten 就把 Popen 記在行程內、pid 附加進 `state/flatten_pids`(清單,雙按兩支都記);先看本行程的 Popen(不起子行程),否則讀清單最後 8 個 pid(`state/` agent 寫得到,塞爆的清單不能在 `_status_lock` 裡跑上百次 ps／powershell),逐個用 `_pid_cmdline_or_none` 核身分(命令列要有 `manager/flatten.py`);確定不在或不是 flatten 的修剪掉、清單空了刪檔,查不到的(powershell 逾時、ps 逾時或結束碼不是 0／1)留著下次再查、這次不算;一次判斷所有查詢合計約 10 秒預算,超過的當查不到;清單檔 mtime 超過 6 小時整份丟掉、不查,daemon 重啟後 macOS／Windows 都看得到。絕不讀也不鎖 `flatten.lock`(狀態迴圈每幾秒一次,鎖一下會讓剛起跑的平倉以為有人在平而什麼都不平;Windows 那把 msvcrt 鎖連讀都會失敗)。agent 手動跑的 flatten 不在清單裡。`daemon.optimizing` = `_OPT_LOCK` 被 manage_optimize 持有(在 daemon 區塊,報告組不出來那輪照寫;行程死了狀態檔不再更新,外殼只信新鮮心跳);`strategies/<name>/perf_refresh.json` 在成交測試那次 running 時多帶 `exec_test: true`。跟 `halt.closing` 不同,這三個結束就不成立。舊外殼不讀;舊 runtime 沒這些欄位外殼當作沒有。`_pid_cmdline` 改成包 `_pid_cmdline_or_none`(`""` = 沒這個 pid、`None` = 查不到),對外行為不變。測試 `tests/check_report_activity.py` 第 4 段、`tests/check_state_read_retry.py`(豁免列改函式名)。
- **回合級下單鎖:回合裡起、回合結束後還留著的行程不再算回合內(`agent_turn.main`／`_proc_started`、`parallel_rule`;desktop 0.1.37 稽核 s2)**:`main()` 在環境有 `BLAVE_TURN_INTERRUPT_FILE` 時(電腦版與雲端 `web_bridge` 的回合都有)匯出 `BLAVE_TURN_PID="<pid>:<建立時間>"`;`_proc_started` 讀建立時間(Linux `/proc/<pid>/stat`、macOS `ps -o lstart=` 固定 `LC_ALL=C TZ=UTC0`、Windows `GetProcessTimes`),字串必須跟 workspace `lib/guard._proc_started` 一字不差,讀不到時只帶 pid。lib 用它認出 nohup／tmux 留下的行程(這個 pid 不在了,或 pid 被重用、建立時間對不上),這種行程不拿回合鎖。新舊混搭兩邊都安全:舊 lib 不認這個變數;新 lib 拿不到或解析不了時當作還在回合內,也就是舊行為。`parallel_rule` 多一段:同一時間只有一條對話在動錢,平倉腳本可能要等別條 90 秒,下單與平倉腳本的指令逾時至少 180000 ms(`manager/flatten.py` 至少 300000 ms,它還可能等執行排空與券商部位快照);指令回來時還在跑就等它、不要再起一次;回報別條對話正在下單、什麼都沒送出時告訴用戶,不要迴圈重試。測試 `tests/check_turn_money_lock.py`(兩份 `_proc_started` 逐字比對、真 ps 在不同 TZ 下同一字串)、`tests/check_turn_stop.py`(agent_turn 的子行程數 1 → 2,多的是 macOS 讀建立時間的 ps)。
- **按停止、等工具結束時,ping 不再隔約 2 秒(`turn_stop._watch`)**:等掃描結束的那段原本固定每 1 秒醒一次,醒的時間差幾毫秒不到 1 秒門檻,那次 ping 就要等下一跳,間隔可能拉到約 2 秒(外殼的靜默上限是 5 秒);改成算到下一次該送 ping 的時間再醒(最短 0.05 秒)。純時序修正,雲端按停止也走這段。測試 `tests/check_turn_stop.py`(慢掃描時每個 ping 間隔都 < 2 秒)。

## 1.1.148 — 2026-10-29(desktop 0.1.36)

- **電腦版狀態檔多一塊報告排程狀態 `daemon.reports = {running, next_due_at}`(`command_listener.report_activity`／`_report_spawn`、`local_daemon.write_status`;desktop 0.1.36 每天 06:00 自動更新 spec desktop-update-pill §5.2 條件 10)**:`running` = 這個行程起的 report_runner 子行程還有活著的(`_start_report_job` 與 `report_run_now` 都改經 `_report_spawn` 記下 Popen,讀的時候把結束的清掉;到期那支還在跑績效 sweep、runner 還沒起來也算;排程到點時在起執行緒之前就先記一筆,`_report_next` 已經推到下一格、執行緒還沒跑的那一瞬間也算在跑);`next_due_at` = 所有啟用排程最近的到期時間(UTC ISO,`report_runner.cron_next` 從現在算,另併 `_report_next` 裡已經到點、60 秒那一輪還沒發的那一格;沒有排程是 null,永遠不會對到的 cron 不算)。外殼只讀這兩個值,不自己解鎖檔或重算 cron;算出錯只少 `reports` 這個鍵,狀態檔照寫,外殼讀不到就當作有報告、那天不自動重開。agent 自己用 Bash 起的 runner 不在 `running` 裡(自動重開另外要求沒有回合在跑)。跟電腦版 0.1.36 同包發;舊外殼不讀這個鍵。測試 `tests/check_report_activity.py`(新)。

## 1.1.147 — 2026-10-28(desktop 0.1.35)

- **交易歷史不再把一筆群益／統一的單畫成兩列(`portfolio_reporter.recent_orders`／`pair_unconfirmed_orders`;desktop 0.1.35)**:送出後等不到成交回報的那列(A:venue `hand_wired`、有一條腿回報成交 0 口——不拿 `signed_diff` 比,它是取整、cap、統一翻向 entry 延後之前的請求)和之後 `book_late_fill` 補記的那列(B:`late_fill`)在回報裡合成一列——B 的時間、腿(月份合約、有就帶成交價),A 的 `asset_spec`／`contributors`,`signed_diff` 改成實際成交口數,帶 `fill_state: "late"`。沒配到 B 的 A 帶 `fill_state: "unconfirmed"`;audit `unfilled_order_cleared`(同 venue、標的、方向,時間在 A 之後)對到的改 `"unfilled"`。orders.jsonl 原樣不動(它是 self_ledger 帳本)。配對前讀 100 列再切回 20 列,A、B 跨過切點也配得到。用 B 的時間是為了 api `agent_overview` 的 order 事件照舊各算一次。部分成交的列不算 A(照成交畫,晚到的那口自成一列 late);壞列(legs 不是 list)不讓回報失敗。各表面讀的都是這份 `orders`:電腦版這版照 `fill_state` 畫狀態字(設計稽核 order-history-fill-state-2026-10-28),總覽「成交 N 筆」不算未確認／未成交;web 工作頁、App 要各自照欄位畫(未改前合併列已經對,未確認列仍顯示成買進 N 口)。測試 `tests/check_order_history_pairing.py`(新,舊碼紅)、`tests/check_shell_trade.js`(fill_state 一條,舊碼紅)、`tests/check_state_read_retry.py`(`_audit_events` 列入豁免)。

## 1.1.146 — 2026-10-28(雲端先發;desktop 0.1.35 一起帶)

- **策略市場判不出時補一個只給埋點的 `market_hint`(1.1.146;`strategy_reporter.strategy_market_hint`／`_type_market`、`local_daemon.strategy_kinds`;spec strategy-market-hint-2026-10-27)**:`strategy_market` 回 None 時,另看推斷表 `_HINT_FETCHERS`(鍵＝`tests/check_price_fetchers.py` 的 `RUNTIME_GAP` 六個:幣安 24h 行情→crypto、台股報價／上市全市場日行情→tw_stock、加權指數看字串常數 `SYMBOL`)與 SYMBOL 不是常數的台指期(只用 `fetch_txf_daily_public`→tw_index_futures;否則看全部字串常數整串比對,有 TXF／MXF／TMF 且沒有個股期代號才算)。`_PRICE_FETCHERS`、`strategy_market`、`_referenced_fetchers` 一律不動,下單／幣別／等 K／畫面都不讀 `market_hint`。雲端回報只在 `market` 是 None 且推斷得出時多帶 `market_hint` 鍵;marker 與 `_scan_sources` 不含它,升級不重送;推斷出錯只少這一鍵,`type`／`market` 照帶。`local_daemon.strategy_kinds` 每支固定多帶 `market_hint`(字串或 None),電腦版外殼 0.1.35 起 `market` 判不出才用它算 `kind`。**出貨順序:api(v035-market-hint-api)→ 這版 runtime → 電腦版 0.1.35**,三者互相向下相容;runtime 可以先 promote、不等 0.1.35。測試 `tests/check_strategy_type_market.py`(新增推斷段,舊碼 AttributeError 全紅)、`tests/check_price_fetchers.py`(`_HINT_FETCHERS` 鍵＝RUNTIME_GAP)、`tests/check_local_strategy_kinds.py`(舊碼 6 條紅)、`tests/check_shell_telemetry.js`(舊碼 2 條紅)。

## 1.1.145 — 2026-10-27(desktop 0.1.34)

- **成交測試按了才算(`command_listener._stats_refresh_args`／`_refresh_stats`／`_strategy_subprocess_env`、`strategy_reporter` manifest 的 `can_exec_test`;spec lag-test-tab-2026-10-26 §5-2)**:`stats_refresh` 多收選填 `exec_test: true`(只配一支,同 api `_stats_refresh_args_error`;false／其他型別／兩支一律 `BAD_ARGS`)。帶了的那次子行程設 `BLAVE_EXEC_TEST=1`(live 刷新與沒部署的安靜回測兩條都設);其他所有策略子行程(更新績效、報告前的自動更新、還原重跑、tick)一律 `"0"`,workspace lib 下一個 VERSION(分支 v034-xt-ondemand-lib-only)起收到 `"0"` 就不算成交測試(沒設＝舊 runtime,照算)。同一支已經排著或在跑時帶 `exec_test` 照舊回 `BUSY`、不併進那次。manifest 帶 `can_exec_test: true`,web／電腦版雲端視角照它決定要不要帶參數。**出貨順序:api 151283f0 先上;這版要跟電腦版 0.1.34 一起出;lib 那顆最後、在 0.1.34 對外之後才合,合的同一顆 bump VERSION。**測試 `tests/check_stats_refresh_command.py` 1／1b(舊碼紅)、`tests/check_stats_refresh_parallel.py`(替身改簽名)。

## 1.1.144 — 2026-10-27(canary:29026、uid=1)

- **綁加密交易所時,金額 0 的台股／個股期貨／台指期策略不再讓整份下單設定存不進去(`command_listener._cmd_amounts` MARKET_VENUE 加密所分支;Wei 10-25 綁 OKX 撞到)**:金額 ≤ 0 的成員跳過市場判斷,路由照舊繼承綁定的交易所(不留空,`save_routing`、NEEDS_ROUTING、電腦版 `trUnrouted`／web `pfUnrouted` 都不用改)。lib 的 `aggregate_portfolio`／`spot_symbols`／`_first_signal_holds` 都略過金額 0,所以不產生對帳列、不去 OKX 查價或下單。金額 > 0 照舊退 MARKET_VENUE;統一／群益分支與 `_us_signal_refusal` 金額 0 仍然擋(刻意,另案)。測試 `tests/check_amounts_president_symbol.py` 市場×交易所×金額 32 格列舉(舊碼紅 3 格:台灣三市場×okx×0)。

- **回報多帶 `reporter`(`timer`／`web_bridge`／`telegram_bridge`)、版號檔改共用 `atomic_file.read_version`(稽核 v034-rt-version P2／P3)**:常駐 bridge 的 `runtime_version` 是它 import 當下的版號,跟 timer 寫同一把 api key,`fleet_versions` 照 `reporter` 分開數。換版時 updater 會重啟兩個 bridge(`control/updater.py` `restart_bridges`,重啟證明不了就回滾),所以兩者只在換版那幾秒、或回滾後重啟沒證明時不一致。`build_report(reporter=None)`:電腦版 daemon 不帶、回報就沒有這欄。`read_version` 用 `utf-8-sig`(Windows 編輯器留的 BOM 不再讓版號變成不合法),`strategy_reporter._config_version` 也改用它(原本沒指定編碼、不接 `ValueError`)。另修上一條漏掉的 `tests/check_state_read_retry.py` ④(`_version_file` 的 open 沒列豁免,那條在 main 上是紅的)。測試 `tests/check_report_versions.py`(舊碼紅:BOM 兩條、`reporter` 參數 TypeError)、`tests/check_state_read_retry.py`、`tests/check_kline_cache_heal.py`(假 `build_report` 收 `**kw`)。

- **投資組合回報帶 runtime 與 workspace 版號(`portfolio_reporter.build_report` 多兩個頂層欄位 `runtime_version`、`workspace_version`;desktop 0.1.34)**:雲端回報原本沒有任何版號,`publish.py promote` 之後看不出機隊換上新版了沒。`runtime_version` 是這支程式 import 時讀到的 `runtime/VERSION`(常駐的 web／telegram bridge 報的是自己正在跑的那版,不是更新器之後放到磁碟上的);`workspace_version` 每份回報重讀 workspace `VERSION`;讀不到都是 `null`,不擋回報。三個發送點(timer `main()`、`web_bridge`、`telegram_bridge`)都經過 `build_report()`,所以每份都帶。api 原樣存、不用改;機隊統計用 api `python -m openclaw.fleet_versions`(唯讀)。電腦版 `local_status.json` 也會多這兩欄,上傳時被 `desktop_portfolio.ALLOWED_KEYS` 丟掉,那條路照舊看 `daemon.version`。測試 `tests/check_report_versions.py`(新;舊碼 3 條紅)。

## 1.1.143 — 2026-10-26(desktop 0.1.33;canary:29026、uid=1)

- **Bitget 翻開經典帳戶與統一帳戶(desktop 0.1.33)**(`venue_traits` 的 `bitget` `verified_modes` = `("classic", "uta")`;經典 2026-10-22、統一帳戶 T1–T12 真帳驗過,T11c 停損 10-26 補驗):`account_reader` 讀 Bitget、`local_daemon` 放行 `BITGET`、電腦版連接框兩個視角都列 Bitget(`cloudcmd.BITGET_VERIFIED_MODES` 同值,兩種都開所以連接框不再講「只收經典帳戶」)、聊天綁定收 `bitget`。broker attribution 還是空的(`BROKER_CHANNEL_CODE`)。測試 `tests/check_bitget_lib.py`、`tests/check_bitget_surfaces.py`、`tests/check_venue_traits.py`、`tests/check_shell_connect_venues.js`、`tests/check_desktop_venue_env.py`、`tests/check_local_real_key_gate.py`。
- **Bitget 換帳戶類型後倉位對不上,畫面列得出是哪幾筆(`portfolio_reporter.halt_state` 帶 `halt.mismatch`)**:workspace lib 0.1.33 在經典↔統一切換後,只要有一腿不見、多一腿、或數量差一個步長以上就立刻 HALT(source `reconciler`,平台 `halt` P1),HALT 檔多帶 `mismatch` = `{kind: "bitget_mode_mismatch", venue, mode, legs: [{symbol, side, before, now}]}`。reporter 只在形狀對時原樣帶出(最多 20 腿、數量不是數字就成 null、兩邊都沒數字的腿丟掉),其他 HALT 不帶這欄;電腦版照它把原因句換成 Bitget 那句、在狀態句下列出對不上的腿。`guard.trip_halt` 多收 `**extra`(向下相容)。全對上時 lib 寫一筆 P3 事件 `venue_mode_switched`(api `SPECS` 要先加,見 NOTIFY-PROPOSAL)。測試 `tests/check_halt_freeze.py` F8、`tests/check_bitget_lib.py` ①–⑤、`tests/check_shell_trade.js`。
- **建議下一步的導航句也有長度上限(`agent_turn._SUGGEST_RULE`、`_SUGGEST_ANCHORS` normal／reduced;Wei 10-26:托盤手機最多三行,但建議不能長到用戶懶得看)**:「帶我看怎麼…」原本不限長度、要求策略名寫全;現在中文 ≤28 字(策略名照算、空白不算)、英文 ≤60 字元,一般句維持 ≤20／48;策略名太長用用戶慣稱的短名,縮短只縮名字、不改起手。`extract_suggestions` 的 `_SUGGEST_MAX_CHARS` 由 80 降到 60,跟顯示端(電腦版 `SUG_MAX_CHARS`、web 同值)一致,超過整句丟(丟掉時照舊不改寫進正文)。測試 `tests/check_suggest_rule_026.py`(舊碼 5 條紅)。

## 1.1.142 — 2026-10-26(canary:29026 Linux、uid=1 Windows;promote 前先跑 `tools/sched_job_classify.py`)

- **排程報告回合拿掉 shell(稽核 10-26 R1;`agent_turn._arm_scheduled`／`_isolate_settings`／`_sched_tool_gate_hooks`／`sched_build`／`sched_publish`、新 `sched_pack.py`(`pack_call`／`template_call`,stdlib,runner 與回合共用)、`lib/report.register_schedule`、`references/reports.md` §8)**:原本排程回合握有 Bash,擋寫入靠正規式字面比對(`echo x > lib/runner.py`、`python3 -c exec(base64…)` 全放行),而且沒有隔離設定——workspace 或 `~/.claude` 的 settings.json hook、apiKeyHelper、`.mcp.json` stdio server 不論工具怎麼設都會執行。現在 `--scheduled`:①`tools=` 白名單,內建工具只有 WebFetch(Claude 系另加 WebSearch),SDK 0.2.159／claude 2.1.281 本機 stream-json init 驗過工具清單剛好是白名單、叫 Bash 回「No such tool available」;②`disallowed_tools` 再列 Bash／Write／Edit／Read…;③PreToolUse deny-all hook,白名單外一律拒、WebFetch 只放 https＋公網主機(IP 字面值、localhost、*.internal、解析到非 global 位址都拒),hook／`tools=`／in-process MCP 任一缺就不起回合、寫 fault,runner 退回純資料版;④設定隔離跟電腦版共用 `_isolate_settings`(本機探針:不隔離時三種毒設定都執行,隔離後一個都沒有)。build／publish 改成兩支 in-process MCP 工具:job id 從 env 取、要 build 什麼由 runtime 用 `ast` 從 run.py 解析常值(不再切原文),模型的參數只走 stdin JSON 給寫死的程式碼;子行程 env 用 allowlist(沒有 `BLAVE_PROXY_TOKEN`);build 最多 2 次、publish 成功一次後拒絕、失敗 3 次後拒絕,續跑不歸零。自訂 run.py(非模板／配方)的 job 不起回合(`agent_skipped: no_template`),`register_schedule` 對這類 job 帶 consent 時印提醒。`--scheduled --engine=codex` 拒絕並寫 fault。刪 `sched_bash_denied`／`_sched_bash_guard_hooks`／`SCHED_*` 正規式。複審(r1-reaudit)修正:publish 子行程帶 `BLAVE_PROXY_TOKEN`(build 不帶),`write_report` 照舊經 api 驗證,退件原文回到工具結果、不寫 `.published`;WebFetch 網址含 `\`、空白、控制字元或帳密一律拒(`https://10.0.0.5\@example.com/` Python 與 CLI 解析不同),NAT64／6to4 內嵌的 IPv4 也查;子行程 env 加帶 `BLAVE_API_BASE` 等來源覆寫,Windows 也改 allowlist;模板判定改白名單(第二輪複核):run.py 頂層只准 os／sys／lib.report_templates 的 import、docstring、`sys.path.insert(0, os.getcwd())`、一個模板呼叫(`publish(<模板>(…))`／`<模板>(…)`／`pack = <模板>(…)` 接 `publish(pack)`),或整段放在 `if __name__ == "__main__":` 裡;`pack = <模板>(…)` 之後可接 `print(pack.describe())`(reports.md §1b 的形狀,用戶機上現有 job 多半這樣寫)、`headers=headers_from_env()` 視同沒帶、`sys.path` 的 insert／append 只收 os.getcwd()／__file__／os.path 組出的路徑;其他任何語句一律 no_template。`sys.path` 的字串常值只准當 `os.path.join` 後段的 `'.'`／`'..'`(第三輪複核)。新增唯讀 `tools/sched_job_classify.py`(複製到 workspace 外的新目錄、`python3 -I -B` 跑):canary／promote 前在機上算「帶 consent 卻會變 no_template」的 job 數(spec §6.1)。**發版要 29026 與 uid=1 canary**:DeepSeek 與一個 Claude 型號各跑一次真排程,看 init 工具清單、DeepSeek 經 proxy 呼叫 MCP 工具。測試 `tests/check_sched_report_tools.py`(新)、`tests/check_sched_bash_guard.py`(改寫)、`check_report_runner_agent.py`、`check_scheduled_budget.py`、`check_bg_backtest_guard.py`、`check_cred_guard.py`、`check_state_read_retry.py`、`check_turn_stop.py`(agent_turn 多一個子行程:報告工具)、`check_local_mcp_config.py`／`check_shell_mcp_code.js`(唯一的 dict mcp_servers 是沒有金鑰的 in-process server)。

## 1.1.141 — 2026-10-26(desktop 0.1.32)

- **群益本機開通「安裝群益元件」的 VC++ 2010 一步講得出原因、別的安裝在跑會自己再試(`capital_local._ensure_vc`、`_PS_VC`;Windows Server 2022 剛開機半小時真機失敗一次、同 session 重跑就過)**:原本 `_PS_VC` 的結束碼被丟掉,`setup.error` 只寫得出 `SETUP_FAILED:vcredist`;UAC 按否時 `Start-Process` 若只寫非終止錯誤,`$p` 是空的、腳本會以 0 結束(推論,真機未見)。現在接住例外回 1223,依結束碼分:4 → `vcredist:sig`(不重試);等待與重試都在提權的那一個 PowerShell 裡做、整個流程只跳一次 UAC(一般管理員帳號每次 RunAs 都會再問):先用 `Global\_MSIExecute` mutex 等 Windows Installer 空閒(每 5 秒看一次、最多 90 秒),跑完仍是 1618(另一個安裝在跑)就等 30 秒再跑、最多再 3 次,每次跑前重驗簽章,仍是 1618 → `vcredist:1618`;3010／1641 而 DLL 已在算成功、不在 → `vcredist:reboot`;1223 → `vcredist:denied`(只有一次 UAC,所以只可能是那一次被拒);其他非 0 → `vcredist:<代碼>`。重試期間 `setup` 維持 `running`。電腦版 `l-setup-fail` 那一列依原因換一句(更新中／按「是」／重新開機／原句加代碼),讀不懂的照舊原本那句。測試 `tests/check_capital_local.py` 10c(要用 `/usr/bin/python3`,提權腳本的流程照原文驗、沒有在 Windows 上跑過)、`tests/check_shell_capital_local_view.js`。
- **Bitget 的 lib 已就緒、閘門還關著(0.1.33 打開)**(`venue_traits` 的 `bitget` `verified_modes` = `()`;2026-10-22 經典主帳戶真帳驗過,Wei 決定 0.1.32 先不開):`account_reader` 不讀 Bitget、`local_daemon` 不放行 `BITGET`、電腦版連接框兩個視角都不列(`cloudcmd.BITGET_VERIFIED_MODES` 同為空)、聊天綁定不收,lib 不簽任何私有請求。開了之後的句子已先備好:統一帳戶(UTA)的金鑰由 lib 拒絕,講「還不支援」、叫人改綁經典帳戶(不叫人切回:升級過的子帳戶切不回);金鑰讀不到 UTA 設定時,UTA 沒開放就同樣講還不支援、不叫人去勾權限;電腦版連接框、設定分頁讀帳那一列、下單失敗卡都照實講還不支援(`trErrToken` 先認 `[bitget_account_mode:uta]`,原本落成 `tr.err.key`「交易所拒絕這把金鑰」)。測試 `tests/check_shell_trade.js`、`tests/check_bitget_surfaces.py`。
- **`account_reader` 不讀還沒真帳驗證的交易所**(`venue_traits` 的 `verified_modes` 是空的):機器上有 `BITGET_*` 金鑰也不會出現在投資組合頁;lib 自己的簽章閘門另外擋住所有私有呼叫。
- **下單 lib 名單加 `bitget`(`turn_stop` 的 Stop 豁免、排程守門 `SCHED_ORDER_LIB`)**:同 stockcoin 那一次,workspace 新的 `lib/order_bitget.py` 載入的行程不被聊天 Stop 砍、排程指令照下單 lib 守門。
- **電腦版綁 Bitget(`command_listener._LOCAL_KEY_CHECKS`、`local_daemon` 放行清單)**:`BITGET_API_KEY`／`BITGET_SECRET_KEY`／`BITGET_PASSPHRASE` 一整組,寫入前用 `lib/account_bitget.get_equity` 讀一次帳戶(沒驗過的帳戶類型在這一步被拒、不寫)。只有 `venue_traits` 的 `bitget` `verified_modes` 不是空的時候才放行;現在是空的,電腦版照舊寫不進 `BITGET_*`(見上面 Bitget 那一條)。測試 `tests/check_bitget_surfaces.py`。
- **最後一則只有標記的回合不再回空泡泡(`visible_text`／`_counts_as_reply`、`WebSink.finalize`／`on_tool`／`has_reply`、`TelegramSink.has_reply`／`finalize`、`run_turn` 空回合錯誤判定;e2e029 找點子第一次追問 10-23,session.db 存了 "")**:正文全寫在帶工具的訊息裡(旁白),最後一則只剩 `<await/>`、`<suggest>` 區塊或 prompt 骨架開頭時,finalize 剝完是空字串,但旁白補位看的是 `not full_text`(標記還在裡面)沒觸發,電腦版收到 `text_replace ""`、泡泡空白、逐字稿存空字串;網頁聊天是同一個 sink、同一個問題。現在剝完沒有字就用旁白補位(建議、`awaiting` 照送);`has_reply()` 只算剝掉標記後的字(合法 `<export/>` 照算回話),所以只有標記的回合走既有的空回合路:續跑一次,仍然沒有就旁白補位、連旁白都沒有就出錯誤句。只有標記的一段被工具呼叫收回時不再蓋掉真旁白;續跑之前先丟掉那段標記(`drop_non_reply`,已送出的叫前端清掉),續跑寫出的回覆不會帶著第一次的等你回覆、舊建議,也不會被骨架開頭整段截掉。測試 `tests/check_marker_only_reply.py`(新;舊碼 24 條紅)。
- **群益本機開通完成後,主畫面幾秒內就顯示已連接(`capital_local._start`／`_ready`、`local_daemon.run` 接 `on_ready` → `account_kick`;win-test-5 10-25 開通框說好了、主畫面好一陣子才出群益期貨與總權益)**:開通框讀 `state/capital_local_connect.json`,主畫面的已連接與總權益讀 `manager/account.json`。帳戶讀取只在 `start` 派發那一刻被 kick 一次——那時 worker 還沒寫 snapshot,讀到 `ok:false`;worker ok 之後沒有東西再 kick,要等 `ACCOUNT_EVERY_S`(60 秒)下一輪,中間主畫面把群益當成讀取失敗。現在 `_start` 看到第一份好 snapshot、寫完 worker ok 就叫 `on_ready` 一次,daemon 2 秒內重讀帳戶。群益的帳戶讀取只讀 snapshot 檔、不登入,所以不多打群益 API;其他時候讀取次數不變。電腦版開通框第一次看到 worker ok 時開一次爆發窗(輪詢 2.5 秒、30 秒)接住那次重讀。測試 `tests/check_capital_local_ready.py`(新;舊碼 3 條紅)、`tests/check_shell_capital_local_ready.js`(新;舊碼 2 條紅)。
- **群益本機開通讀到錯誤 snapshot 時立刻報 `SNAPSHOT_ERROR`(`capital_local._start`)**:worker 第一份 snapshot 是 `ok:false` 時,`_refuse("SNAPSHOT_ERROR")` 丟的 `ValueError` 被同一圈讀檔的 `except (OSError, ValueError, AttributeError)` 吞掉,開通框乾等 `START_TIMEOUT_S`(150 秒)才報 `SNAPSHOT_TIMEOUT`、講不出真正原因。現在 `except` 只包讀檔(檔案不在、換檔中、JSON 寫一半照舊重試;Windows 讀檔重試照 `atomic_file.load_json`),新的 `ok:false` 就是 worker 的答案:先等最多 5 秒看 worker 是不是以登入被拒(`LOGIN_STOPPED_EXIT`)結束——是就照舊報 `LOGIN_FAILED`——否則報 `SNAPSHOT_ERROR`,畫面對到既有的「群益下單程式登入後讀不到帳戶」。測試 `tests/check_capital_local_ready.py`(拿掉把逾時縮成 3 秒的繞法;舊碼 2 條紅)。
- **統一本機開通完成後,主畫面也幾秒內就顯示已連接(`president_connect._local_start`／`_ready`、`local_daemon.run` 接 `on_ready` → `account_kick`)**:同上面群益那一條。`_local_start` 看到第一份好 snapshot、寫完 worker ok 就叫 `on_ready` 一次,daemon 2 秒內重讀帳戶;`lib/account_president` 只讀 `state/president_account.json`、不登入統一,所以不多打統一 API。雲端的 `run_finish`(NSSM)沒有 daemon,不動。電腦版開通框第一次看到 worker ok 時開一次爆發窗,判斷放在推進早退之前(變 ok 那一輪常碰上 `busy`／步驟回報)。測試 `tests/check_president_local_ready.py`(新;舊碼 4 條紅)、`tests/check_shell_president_ready.js`(新;舊碼 3 條紅)。
- **群益 VC++ 提權:路徑跳脫連彎引號一起處理(`capital_local._PS_VC`;稽核 v032-final P2-1)**:PowerShell 把 U+2018–U+201B 也當單引號,原本只把 `'` 變 `''`,用戶名帶 `’`(如 O’Brien)的 `%TEMP%` 會讓字面值提早結束、提權腳本語法錯。改成五個字元都重複一次(同 `CodeGeneration.EscapeSingleQuotedStringContent`),命令維持純 ASCII。
- **群益 VC++ 提權:只有 UAC 按否才算「取消」(`capital_local._PS_VC`;稽核 v032-final P2-3)**:原本 `catch { exit 1223 }` 把 `Start-Process` 的所有例外都當 UAC 按否,`powershell.exe` 不在、被 AppLocker/WDAC 擋時畫面也叫用戶按「是」。現在只有 Win32Exception 1223(本身或 InnerException)回 1223,其他回 1224,`setup.error` 是 `vcredist:1224`,畫面講代碼那一句。
- **群益 VC++ 提權:驗簽與執行改用管理員專屬目錄裡的複本(`capital_local._PS_VC_ELEVATED`;稽核 v032-final P2-2 TOCTOU)**:安裝程式原本留在用戶可寫的 `%TEMP%`,驗完簽章到 `Start-Process` 之間(1618 重試時每 30 秒一次)可能被同 session 的程式換掉。提權腳本現在先在 `%ProgramData%` 開一個隨機名字、建立時就只給 SYSTEM／Administrators 的目錄,複製進去,驗簽、執行、重試都用那份複本,`finally` 刪掉目錄。簽章不對改成記 4 跳出迴圈(不在 try 裡 exit),其他例外記 1。

## 1.1.140 — 2026-10-24(desktop 0.1.31)

- **排程對齊整分鐘、not-ready 同分鐘補試、同時跑的 live tick 設上限(稽核 merge-interpreter 10-22 §4 R1＋P1 排程飄移;複核 v029-tickcap P1-1／P2-1–7、第二輪 P1-R2／P2-R2a／R2b、第三輪晚醒跳格 P1、第四輪 P2-R4a／R4b;`command_listener._scheduler_loop`／`_next_slot`／`_run_retry_cycle`／`_start_ticks`、新 `runtime/tick_gate.py`、`refresh_capacity.total_memory_mb`)**:①排程原本一輪做完才 `wait(60)`,每分鐘往後飄約 1.7 秒,起跑時間繞遍整分鐘;在一分鐘最後十幾秒起跑的 tick,wait_for_bar 判的是 M-1、策略 fetch 時 M 已收、算的是 M,M-1 從沒被當成最新一根算過(10-22 Windows 測試機 1m 約 5%)。現在每輪照牆上時鐘排在 :05(`SCHEDULER_PHASE_SECONDS`),下一輪從上一個目標時刻＋60 秒算(計時器提早幾 ms 醒來不會同分鐘跑兩輪),一輪超過一分鐘就落到下一個 :05、不補跑;計時器晚醒(睡眠喚醒、時鐘往前跳、執行緒被拖慢)照樣跑那一格——:45 之前判的跟 :05 是同一根——只有落在 :45 之後才延到下一個 :05(跟存檔喚醒、啟動同一條);晚到下一分鐘才醒就跑完整輪;牆鐘在等待中往回撥(醒來時比目標時刻早超過 1 秒;Windows 計時器提早幾 ms 不算)就從現在重新對格、不提早跑那一格。所以只要排程執行緒在某一分鐘的 :45 之前醒過,那一分鐘就有一次完整輪;沒有完整輪的只有整段睡過去的分鐘,以及從睡眠醒來時已經過了 :45 的那一分鐘(延到下一個 :05)。②固定相位的代價:資料固定晚於 :05 才到的 <5m 策略,原本會每分鐘都判 not-ready、整支停算;現在 :20、:35 各補試一次,只起 wait_for_bar 狀態檔顯示「這一分鐘 tick 過、還沒 ready」的那幾支:狀態檔 mtime 在本分鐘內、`pending_since` 有值、`stall_alert_at` 是空的(不看 `pending_since` 的時間:它只在開始等時寫一次、算到才清,一根晚過 :35 之後會一直停在那一分鐘,第一輪用它判斷會讓之後每一根都不補試、整支停算);資料列還沒到期(`pending_since` 在未來)的不補試;fetch 失敗、run 失敗也會留著 `pending_since`,這時會補試一次、碰到 wait_for_bar 的 300 秒退避就直接停;不重算同一根(wait_for_bar 的 fast path)、資料正常的不多起;:35 之後才到的那一根照舊算不到,下一分鐘恢復。相位假設目前只驗過 crypto 1m 一種資料源(bench 計畫補 TXF 1m 與 Type C)。③下單設定存檔的提早喚醒、或行程啟動,落在 :45 之後就等到下一個 :05 才跑(1m 會判一根算另一根);:45 之前照舊立刻跑一輪。啟動延後時,報告排程照樣在啟動當下先 arm 一次(只 arm 不發),下一個 :00 的報告不會被跳過、電腦版也不會被記成 app_closed。④同一分鐘的 tick 不再一次全起:上限 = min(核心數, 總記憶體 ÷ 768 MB)、至少 1(2 GB／2 vCPU = 2);短週期先跑、同週期每輪輪替;已在排隊或執行中的名字這輪不重排;一個名額最多佔 20 秒(卡住的 fetch 不會拖住其他策略;超載時 tick 普遍超過 20 秒,實際同時數會往上漲,最壞等於不設上限);<5m 策略排到本分鐘 :45 就放行(之後起跑可能判一根算另一根,但不會整根沒排到),≥5m 排隊超過 300 秒照跑;gate 讀設定出錯就退成不設上限、記一行。所以閘門出錯只會多花 CPU;**排隊本身在 :45 之前不會丟 <5m 的訊號,但超載到 :45 還排不完時,放行的那幾支有 K3 風險**。排隊 ≥10 秒、或 <5m 在 :45 之後才起跑,listener.log 記一行(每支策略每小時最多一行)。⑤兩個開關各管各的:`BLAVE_TICK_CONCURRENCY=<n>` 覆寫上限、`0`／`off` **只關並行上限**(照舊全部並行、spawn 形狀不變,對齊與補試照常);`BLAVE_SCHEDULER_PHASE=off` 退回固定 60 秒的舊迴圈(沒有補試、沒有喚醒延後)、`<n>`(0–14)改相位——**要關請寫 `off`;`BLAVE_SCHEDULER_PHASE=0` 是 :00 相位,不是關掉**(跟 `BLAVE_TICK_CONCURRENCY=0` 的意思不同);兩個都設 off 才等於舊行為。都在 runtime 行程啟動時讀,沒有遠端開關。只改「什麼時候起子行程」,wait_for_bar／runner／判 bar 一行沒動;每輪讀 strategy.py 由三次減為兩次(部署登記沿用同一份 INTERVAL)。測試 `tests/check_tick_gate.py`、`tests/check_scheduler_alignment.py`(L 跑真的 `wait_for_bar._tick` 配 stub 策略;舊迴圈、拿掉補試、第一輪的補試判斷各用同一套檢查會紅)。

- **併入 1.1.139 的讀檔重試(合併 v029-tickcap 與 main)**:新的補試判斷 `_not_ready_this_minute` 讀 wait_for_bar 狀態檔改走 `atomic_file.load_json`(Windows 換檔中的 PermissionError 會重試,不再當成「沒有 not-ready」漏掉補試);`tests/check_state_read_retry.py` 呼叫 `_sync_deployment_registry` 改傳 `{名字: 分鐘}`——原本傳的名字清單是測試的舊呼叫形狀;正式路徑不受影響。

- **建議下一步 v2(電腦版 0.1.31;spec `.claude/output/specs/suggest-next-step-v2/`)**:`<suggest>` 只取 1 句(`_SUGGEST_MAX_ITEMS = 1`),suggestions chunk 多帶 `kind`(`nav` = 句首「帶我看怎麼」／「带我看怎么」／「show me how」,其他 `step`;`suggest_kind`)。`_SUGGEST_RULE` 改成只在里程碑出建議:刪掉「沒命中也寫成 <suggest>」,列明不出建議的回合(問答、除錯中、用戶已講明、等回答、重複句、拒絕過),一般句 ≤20 字、導航句不限,範本改短,句子改成「填進輸入框、用戶自己送出」;「禁止在同一個訊號上加東西」句尾加「只管你主動提的建議；用戶自己要求的照做」(回覆模式實測 B4)。`_AWAIT_RULE` 改成寫了 `<await/>` 的回合不附 `<suggest>`。新旗標 `--suggest-mode`(`normal`／`reduced`／`off`,預設 normal,有 choices):逐輪結尾錨依它換——reduced 只附導航句、其他里程碑把下一步寫成正文最後一句直述,off 一律寫進正文。`web_bridge` 收 `context.suggest_mode`,只在 reduced／off 時帶旗標。**外殼帶這個旗標,所以 0.1.31 外殼要跟這版 runtime 一起出**(舊 runtime 的 argparse 會整輪 exit 2;`tests/check_shell_viewing.js` 釘著)。里程碑加一條「研究／分析題答完、還沒做成報告 → 做成報告」(Wei 拍板;`references/reports.md` 同步寫明是里程碑之一)。測試 `tests/check_suggest_rule_026.py`、`tests/check_web_bridge_suggest_mode.py`(新)、`check_await_marker.py`、`check_deploy_prompt_010.py`。
- **每輪說明帶用戶時區(`build_prompt(user_tz=)`、`run_turn`;回覆模式實測 B3)**:有設 `state/timezone` 時,prompt 在「[使用者這次的訊息]」前加「[用戶時區：<tz>；資料與 log 是 UTC]」;沒設不加、電腦版(本機時鐘就是用戶時區)不加。`read_timezone()` 每回合只讀一次,同一個值給 prompt 與 `TZ` env;續跑重建 prompt 沿用同一個值。測試 `tests/check_turn_user_tz.py`(新)。

## 1.1.139 — 2026-10-22(desktop 0.1.29)

- **美股 Type C 剛建好不再落「幣別未定」(`portfolio_reporter.strategy_quote_ccy`;用戶回報 0.1.29)**:還沒有 `state.json` 權重、檔案也沒有 `SYMBOL` 時,美股價格的策略(`us_stock`,以及美股＋加密濾網的 `mixed`)改讀檔內 `UNIVERSE` 最後一次賦值的字面清單(`_universe_const`,ast,同 `lib/paper_data._consts` 取最後一次;最後一次是程式算的、或之後有 `UNIVERSE += …` 就不猜、回 None):全是美股純代號 → USD、全是股票永續 → 那個報價幣(原本一律當 USD)、混了加密對或混台股／全球期貨照舊 None。抓價函式表 runtime(`strategy_reporter._PRICE_FETCHERS`)比 lib(`lib/data._PRICE_FETCHERS`)少六個(`fetch_binance_ticker_24h`、`fetch_twmarket_index(_public)`、`fetch_twse_day_all_public`、`fetch_twstock_quote(_batch)`),這次不收(收了會改 `strategy_market` 與 `wait_for_bar` 的判法),由 `tests/check_price_fetchers.py` 釘住差集與共同名字的市場對應,再長就紅。測試 `tests/check_report_quote_ccy.py`。
- **報告帶 `save_routing`(下一次下單設定存檔後的路由;新模組 `runtime/save_routing.py`)**:`_cmd_amounts` 的路由繼承(還綁著的保留、其餘繼承唯一那家;綁定集合 = .env 成對 ∩ 綁定清單,不看 lib)抽成 `save_routing.plan`/`bound_ids`,存檔與 reporter 共用同一份;報告 `save_routing = {bound, default, routes}`(成員在 routes 就照它、草稿照 default、"" = 沒路由)。電腦版存金額框照它算「存了會送的單」,不再各自猜綁定集合(稽核 v029-028bugs B-1:.env 與綁定清單不一致、綁了沒 lib 的交易所時框跟 runtime 對不上)。憑證名解析(`_venue_cred_ids` 等)搬進同一模組、`command_listener` 原名轉匯,路由規則不變(較寬鬆的一處:`exchanges` 整個不是 dict 時當成空的;讀 .env 改 UTF-8 解碼加讀檔重試)。`exchanges` 裡某支策略的值不是字串(手改成 list／dict)時,存檔明確拒絕 `BAD_ROUTE` 並點名那支,mirror 不動、對帳器照舊——不當成沒路由去繼承別家(稽核 r3 P1-1:那會把它改送到真錢交易所);報告那邊同樣的值只當沒路由,算 `save_routing` 失敗也只回 None、不拖垮整份報告。測試 `tests/check_shell_a1_save.js`(經 `tests/_cf_lib_after.py` 跑真的存檔＋reporter＋lib)。
- **「暫停並關閉部位」的 HALT 帶 `closing`(`_cmd_close_all`、`_mark_halt_closing`;`portfolio_reporter.halt_state`)**:先掛 HALT(照舊)並記 `closing: false`,判完真的起了平倉程式(started／already_running)才改 true;halted_only／halted_capital_manual／nothing_closed 留 false。報告 `halt.closing` 只在是布林時帶。畫面靠它決定事件列寫不寫「並開始關閉部位」(原本只能比對 reason 字面值,那句在判斷之前就寫了;稽核 B-3)。平台 halt 事件要 api `agent_events` 白名單加 `closing` 才會帶到雲端事件。測試 `tests/check_flatten_singleflight.py`、`tests/check_capital_flatten_identity.py`、`tests/check_halt_freeze.py` F7。
- **Windows:讀別的行程正在換檔的狀態檔不再失敗(`atomic_file.read_retry`／`load_json`／`read_bytes`)**:讀取端撞到另一個行程 `os.replace` 換檔(或 Defender 掃描)時 `open()` 丟 PermissionError(Errno 13),原本多半被 `except OSError` 吞成「沒有這個檔」——報告少策略／訊號、`.env` 讀成空 venue 消失,而 `deployments.json`、`venue_account.json` 的讀改寫會拿空 dict 寫回、把整份檔洗掉。改成跟寫入端同一組延遲(50–500 ms 共約 1.25 秒)重試,只吃 PermissionError,FileNotFoundError 照舊立即拋;POSIX 延遲為空、行為不變。涵蓋 `portfolio_reporter._read_json`／`venues`、`report_uploader._read_json`、`strategy_reporter` 讀 stats／scan／wf／versions／rerun／perf／deployments／chart、`agent_turn` 讀狀態檔／deployments／下單金額、`local_daemon.strategy_kinds`、`capital_connect._register_worker_deployment`／`_read_block`(群益登入封鎖讀不到原本當成沒封鎖),以及 `command_listener` 所有讀 portfolio_config／amounts.ui／state.json／deployments／venue_account／ledger_seed／signal_gate／last_reconcile／paper_tw_close／pending_sent 的點。workspace lib 那份在 `lib/winreplace`(同一份延遲表,隨 0.1.29 workspace VERSION 一起出)。讀改寫改成只有檔案不存在才從空的開始:`_mark_book_hold`／`_mark_bind_account_change` 讀不到就 raise(不寫),`_sync_deployment_registry`／`_register_reconciler_deployment`／`capital_connect._register_worker_deployment` 鎖住讀不到就跳過、壞檔搬成 `.corrupt` 從頭寫(`atomic_file.load_json_for_update`),`_record_manual_close_row` 遇到壞檔先搬成 `.corrupt` 再寫。`capital_connect._read_block` 讀不到／壞掉當作 300 封鎖(畫面「重新輸入交易密碼」),重新輸入帳密時壞掉的封鎖檔搬成 `.corrupt`。另涵蓋 `_route_first_bind`、`capital_local` 讀 status／probe／snapshot、`_park_account_state`、report_runner／president_connect／turn_slots／web_bridge 等讀別的行程會換檔的狀態檔。測試 `tests/check_state_read_retry.py`(新,④ 全掃 lib／manager／runtime 的讀檔點,豁免逐條附理由)。

## 1.1.138 — 2026-10-21(desktop 0.1.28)

- **1.1.137 內容＋併入 1.1.136(排程回合凍住 manager/ 等)**:1.1.137 已先發 canary(未含 1.1.136),為了不讓 promote 蓋掉 1.1.136 的安全修正，合併後以 1.1.138 重發；內容＝下面 1.1.137 與 1.1.136 兩節。

## 1.1.137 — 2026-10-21(desktop 0.1.28)

- **第一次綁帳戶時,把之前存的下單設定路由到這一家(0.1.28 稽核 P1-1;`_cmd_credentials`、`_route_first_bind`)**:入門步驟的順序是先存金額(③,還沒綁帳戶,路由存成 `""`)再綁帳戶(④),舊規則「重新綁定不會自動路由」讓每個新手綁完後「啟動下單」都是灰的、要回策略組合再存一次。現在這台機器從來沒綁過帳戶時(綁定前沒有 `manager/credentials.ui.json`、沒有對帳器停止標記、沒有停放的帳戶狀態、.env 沒有任何交易所金鑰),綁上的那一家會用 UI 鏡像裡的金額替用戶做一次下單設定存檔(`_cmd_amounts`,繼承唯一綁著的那家、所有拒絕照舊:MARKET_VENUE／NOT_TXF／TYPE_B／美股訊號);被拒就什麼都不寫,照舊要用戶自己存。只在鏡像裡沒有任何成員有路由、對帳器確定不在時做(路由不能讓活著的對帳器在按「啟動下單」之前就下單)。解綁後重綁、換交易所(擠掉舊的那家)、模擬換真實帳戶照舊:路由空著,等用戶存。啟動照舊要按「啟動下單」。測試 `tests/check_first_bind_routing.py`。
電腦版 0.1.28 整合版一起發的那一版:包含已經單獨發過的 1.1.135(停止修正,見下一節,內容不重列),再加下面這些(更新績效原因、美股＋加密幣別、benchmark 推送、StockCoin、群益本機、停止複核 nt2、美股日線上線)。1.1.136 留給 rt-async。

- **美股策略存金額不再卡「計算中…」五分鐘(`portfolio_reporter.backtest_previews`、`_preview_is_latest`、`_us_latest_closed_date`;NVDA 模擬盤無頭驗證)**:`backtest_previews` 原本一律略過用到 `fetch_usstock_price` 的策略,電腦版存金額框等不到預覽、只能等 `TR_CF_WAIT_MS` 逾時,開框時還請一次 `stats_refresh`、在背景多跑一次結果用不到的回測。現在存檔閘(`command_listener._us_signal_refusal` 前兩道)放得過的那種照送預覽:只用美股價格、日線、Type A、SYMBOL 是交易對(NVDAUSDT;`symbol`、`position`、`close` 同加密);`latest` 照紐約日曆判:最新一根 = 紐約時間 17:00 後的當天、之前是前一天,遇週末往前(= workspace `wait_for_bar._us_expected`;runtime 不能 import lib,沒有 NYSE 假日表:假日那天判成不是最新,框照用、寫是哪一根、背景重算一次,保守那一邊;讀不到 America/New_York 時區也判不是最新)。美股混別的市場、不是日線、Type C、SYMBOL 是裸代號(NVDA)的照舊不送(存檔就是 `US_SYMBOL`、沒有上線路徑)。預覽的 `close` 是 NYSE 收盤、框拿它換算股數;三家股票永續與 StockCoin 的下單數量都是股數(StockCoin 的每張乘數在 `lib/order_stockcoin` 裡換),所以單位一致,差的只是收盤到下單時的價差。預覽多一個 `daily_us: true`(同 `daily_tw` 的用法;`bar_date` = 紐約交易日),電腦版框的表頭跟台股一樣寫「依 MM/DD 收盤算」(`tr.cf.asofClose`,日期照 `bar_date`,不拿 UTC 午夜那個標籤換本機時區、看起來差一天或寫 08:00);舊 runtime 沒這欄,照舊寫「依 MM/DD HH:MM 那根算」。`typec_previews` 不動。網頁不用改(存金額框不讀 `backtest_previews`)。測試 `tests/check_backtest_preview_a1.py`、`tests/check_shell_a1_save.js`(紐約夏令／冬令、17:00 前後、週末;跟 `wait_for_bar._us_expected` 逐點比對;Type C、裸代號不送;舊碼紅)。
- **美股訊號、下股票永續的策略,金額單位照下單標的(`portfolio_reporter.strategy_quote_ccy`;NVDA 模擬盤無頭驗證)**:只用 `fetch_usstock_price` 的策略 `strategy_market` 是 `us_stock`,原本一律回 `USD`,不看 SYMBOL——NVDAUSDT 存檔前(還沒有 quote_ccy,照尾碼)寫 USDT、存檔後寫 USD,兩支同列時拆成「USDT」「USD」兩組,啟動框「合計 2,000 USD」底下列「買進 1,000 USDT」。現在 `us_stock` 跟加密一樣看交易的代號(Type A state `symbol`／檔案 SYMBOL,Type C 每個 `weights` key):都帶同一個尾碼 → 那個尾碼(NVDAUSDT → USDT),全是純代號(AAPL)或沒有代號 → USD 照舊,混著 → null。電腦版 `trRowZone`／`trSymZone` 與網頁 `pfRowUnit` 都先讀 `quote_ccy`,不用改。測試 `tests/check_report_quote_ccy.py`(訊號在 `fetch_data()` 裡 import 的真實形狀;舊碼紅)。
- **更新績效失敗時寫出沒有資料權限的原因(`command_listener._refresh_stats`／`_mark_perf`)**:子行程的 log tail 有 `DataAccessError`(外殼沒給 Blave key)時,`perf_refresh.json` 的 failed 紀錄多一個選填 `why` = 子行程拿到的 `BLAVE_DATA_ACCESS_WHY`(`signed_out`／`no_card`／`no_balance`／`no_plan`／`plan_failed`;沒有旗標就 `unknown`)。`err` 照舊是 `DATA`,`_RERUN_ERRS` 三層契約不動;網路錯誤等其他 DATA 不帶。只給電腦版讀(`shell/main.js` `stratPerf`),`strategy_reporter._read_perf` 不轉送,api 不受影響。測試 `tests/check_stats_refresh_command.py`。
- **美股＋加密混用的策略不再「幣別未定」(`portfolio_reporter.strategy_quote_ccy`)**:`strategy_market` 是 mixed、價格 fetcher 只有 `fetch_usstock_price` 加加密那幾支、而且交易的代號(Type A `symbol`／Type C 每個 `weights` key／檔案的 SYMBOL)全是沒有幣所尾碼的純代號(AMZN、BRK.B)→ `USD`。混了台股／台指期／全球期貨的照舊 null(TXF、CDF、CL 也是純字母,分不出來);有一檔帶尾碼(BTCUSDT)照舊 null;只用 `fetch_usstock_price` 的本來就是 USD。電腦版 `trSymZone` 同版補退路:貢獻策略的 quote_ccy 都沒值、市場全是 us_stock → USD(舊 runtime 也接得住)。測試 `tests/check_report_quote_ccy.py`、`tests/check_shell_trade.js`。
- **回合中的 `strategies` 推送超過大小上限時,第二層只拿掉 `benchmark_bh.series`(`strategy_reporter._LIVE_STRIP_TIERS`、`live_chunk`)**:workspace lib 讓台股 Type C 回測寫 `benchmark_bh`(0050 買進持有,`{kind, symbol, adjusted, fee_pct, ret_pct, cagr_pct, mdd_pct, series}`)。超過上限時,第二層原本會把整個鍵拿掉,統計列就退回「—」;現在只拿掉那條跟著 `daily_dates` 的 `series`,`ret_pct` 等欄位留著,`null` 保持 `null`。回合結束重抓的快取照舊是完整的。測試 `tests/check_typec_tw_benchmark.py`。
- **電腦版可以綁 StockCoin(`command_listener._LOCAL_KEY_CHECKS`、`local_daemon` 放行清單)**:`STOCKCOIN_API_KEY`／`STOCKCOIN_SECRET_KEY` 一整組,寫入前用 `lib/account_stockcoin.get_equity` 讀一次帳戶(同 OKX／BingX／Gate.io／Bybit),讀不到就不寫。聊天綁定那條路照舊只有模擬交易。雲端主機本來就照寫。測試 `tests/check_local_real_key_gate.py`、`tests/check_desktop_venue_env.py`。
- **群益本機:解綁刪重登退避檔、監督者 log 註明 76(0.1.28,入口旗標仍關;`capital_local.drop_local`、`local_daemon.ReconcilerSupervisor.tick`)**:`drop_local` 的刪除清單加 `state/capital_relogin.json`(lib/order_capital 的重登退避,重新綁定不接著舊的次數算);對帳器以 76 結束(群益 9997 登入失敗達上限、要換新行程)時,`reconciler.log` 那一行多註明原因。測試 `tests/check_capital_local.py` 12。
- **群益本機:全部平倉包含群益、平倉子行程拿得到群益帳密(0.1.28,入口旗標仍關;`command_listener._launch_flatten`、`portfolio_reporter._capital_order_identity_ok`、`capital_local.child_flags`)**:電腦版(`BLAVE_AGENT_LOCAL=1`)的身分判斷改認「登入中的本人、INTERACTIVE 登入」,不再要求帳號叫 Administrator(雲端規則不變);`can_flatten` 與 listener 的最後一道照同一份判定,群益本機不再被當成「只能暫停」。本機的平倉子行程原本只拿到統一那一行,群益腿會因為沒有帳密而失敗;現在統一／群益誰有帳密就各帶一行(同一份合併內容、每個 vault 只讀一行、只挑自己的 key)並帶上各自的旗標。測試 `tests/check_capital_flatten_identity.py`(替身 advapi32 列舉雲端／本機各身分)、`tests/check_capital_local.py` 5b。
- **群益本機開通的機器端(0.1.28,電腦版入口 `CAPL_LOCAL_ON` 先關;`runtime/capital_local.py`)**:新的本機限定指令 `capital_local`(`local_daemon.LOCAL_ONLY`,只有主行程送得出,同 `president_local` 的形狀):`setup`(VC++ 2010 缺才裝微軟 redist、先驗簽章、一次 UAC;comtypes 釘 1.4.17 進 venv;SKCOM 從釘死雜湊的 zip 裝到 `%LOCALAPPDATA%\Blave\capital\skcom\x64`(權限只給本人／SYSTEM／Administrators,每次 setup 逐檔跟 zip 比、不同就重寫)、`regsvr32 /n /i:user`;CreateObject 驗過;雲端 `C:\skcom\x64` 不變)、`bind`／`secrets`(封裝的身分證＋交易密碼,自己的 info／AAD;`.env` 只寫 sentinel、真值只在 daemon 記憶體,經 stdin 一行交給子行程;`command_listener` 本機群益綁定改走 `capital_local.local_bind_gate`)、`probe`(本人身分跑 `capital_worker.py --once`,錯密碼閘門沿用 `capital_connect`)、`start`／`stop`(worker 是 daemon 的子行程,300／307 停住不重起)。狀態檔 `state/capital_local_connect.json` → 報告 `capital_local_connect`;status doc 多 `capital_local`。對帳器那一行改成兩家 key 合在一個 JSON(`local_daemon.secret_line_all`),`lib/capital_vault` 多本機路徑(指紋對不上就不登入);`capital_worker` 只在本機遇到 300／307 時 exit 3。`lib/capital_vault.skcom_dll／set_log_path`:worker 與 order_capital 本機從 per-user 路徑載入 SKCOM、登入前把 SKCOM 的 log(含身分證)指到 `%LOCALAPPDATA%\Blave\capital\log`,雲端不變。解除綁定停 worker、丟秘密、重起對帳器、刪 SKCOM log 與 probe／快照／worker log(錯密碼封鎖留著)。測試 `tests/check_capital_local.py`。
- **Windows 按停止殺整棵工具樹，不再只殺引擎(`turn_stop.nt_plan`／`_nt_kill`／`_nt_probe`;雲端 Windows canary 10-21 實測,隨 0.1.28)**:1.1.135 的 Windows 路徑只 `TerminateProcess` agent_turn 的直接子行程(claude.exe／codex),canary(uid 1)按停止後 Git bash ×3 → powershell `Start-Sleep 240` 照跑到自然結束——長回測會跑完、可能還寫檔。現在跟 POSIX 一樣殺這一輪底下的整棵樹、逐支殺(不用 `/T`、不起 `taskkill`):Toolhelp 的 ppid 只在子行程建立時間不早於父行程時才採信(`GetProcessTimes`,pid 被重用的舊連結不跟、底下也不跟),開不了 handle 的不殺、底下也不殺;handle 從比對建立時間一路握到 `TerminateProcess`。動錢的照舊不殺:除了 lib/guard 標記，命令列也比對 `MONEY_ARGV`(`NtQueryInformationProcess` ProcessCommandLineInformation,不起行程;`president_worker`、`close_symbol` 等不寫標記的也認得;引擎本身的命令列照舊不比對),Claude 路徑保留整個那一次工具呼叫(引擎底下那一層 shell 的子樹,Windows 沒有 session,`close_symbol | tail` 的 tail 一起留);讀不到命令列的活行程當成動錢、標 `UNSEEN`;已結束的不算。Codex 路徑照舊：樹裡有動錢的就整棵不殺、等到 `HOLD_MAX_S`。殺之前握著 handle 再讀一次行程表與標記(Claude 路徑也做):剛 import lib/order_* 的那支整次工具呼叫保留，這段期間新起的子行程一起殺(父行程死後 Windows 不會改掛，之後的掃描找不到它)。不會碰到 web_bridge、對帳器、daemon 或別的回合(不在這一輪的樹裡)。與 POSIX 的差別:POSIX 放過工具裡刻意 `setsid` 出去的行程,Windows 沒有對應、在樹裡的非動錢背景行程會一起殺。測試 `tests/check_turn_stop.py` 8(canary 那棵樹、pid 重用、開不了 handle、president_worker 命令列、`close_symbol | tail`、讀不到命令列、標記在殺之前出現、殺之前新起的子行程;舊碼紅)。真機未驗，待 canary。
- **Windows 停止收整棵樹的稽核修正(winstop-4428d1d P1-1–P2-3＋canary 第 1 項;`turn_stop`、`lib/guard.mark_money_process`)**:①`MONEY_ARGV` 認反斜線與大小寫(`manager\flatten.py`、`C:\…\lib\execute.py`、`LIB\Venue.py`;`re.I`,標籤一律小寫、`/`)。②活著但開不了的行程不再默默算成不動錢:`OpenProcess(TERMINATE)` 失敗改用只查詢的 handle 看建立時間與命令列(殺不了就不殺);連查詢都被拒(ERROR_ACCESS_DENIED)而父行程可信 → `UNSEEN`:Codex 等、Claude 保留整次工具呼叫。③每個 handle 再讀一次父 pid(ProcessBasicInformation),跟行程表不同 = 拍表後 pid 被別人拿走，不跟;第二次掃描才出現的 pid 讀不到父 pid 就留給下一輪。④先列標記再拍行程表(拍表期間才寫的標記不會被當成死行程清掉)。⑤標記檔在 Windows 寫入行程建立時間,turn_stop 只認時間對得上的(或沒寫時間的舊格式):硬殺留下的標記被這一輪引擎拿到同一個 pid 時，不再讓停止什麼都不殺。⑥`conhost.exe`(映像名)一律不殺：引擎和保留下來的動錢工具共用那個 console。`references/deployment.md` 的「停止碰不到 nohup」改成照實(停止會收,POSIX 只有 `setsid` 出去的碰不到)。新舊混版相容：舊 lib 的空標記照舊算數，舊 runtime 只看檔名。測試 `tests/check_turn_stop.py` 8 補對應各條(舊碼紅)。
- **停止在看不到行程表時不再放行 Codex;Windows 殺引擎前再查一次標記、殘留標記會清(`turn_stop._nt_kill`;複核 stopfix-c30009c B1–B3,隨 0.1.28)**:①Codex 路徑(`hold_engine`)讀不到行程表——Windows Toolhelp 失敗或空、POSIX `ps` 失敗或沒輸出、`kill_tree` 丟例外——一律當成有動錢腳本在跑:回 `turn_stop.UNSEEN`、照 ping＋`HOLD_MAX_S` 等，不再 1 秒後 cancel 讓 codex_engine 把 Codex 殺掉、弄斷 close_symbol 的輸出。Claude 路徑不變。②Windows 改用 `OpenProcess`＋`TerminateProcess` 逐支殺(不再起 `taskkill` 行程，省掉那段一兩百 ms 的空窗);先開好 handle、再讀一次 Toolhelp 與標記，這期間有腳本剛 import 下單模組寫了標記就整次不殺。③Windows 上 pid 不在(讀得到的)Toolhelp 表裡的標記會刪掉;讀不到表時一支都不刪。仍未在 Windows 實機驗過。測試 `tests/check_turn_stop.py` §8。
- **Codex 停止的等待改看時鐘、慢掃描時照樣 ping;讀不到行程表時回覆改說「無法確認」(`turn_stop._watch`、`agent_turn._stop_note`;複核 stopfix-nt2-cc37d71 N1／N1b,隨 0.1.28)**:`HOLD_MAX_S` 與 ping 原本每輪加 `POLL_S`,`ps` 每次卡到 5 秒逾時時 120 秒會拖成約 42 分鐘、ping 變成約 21 秒一次，電腦版外殼沉默 5 秒的保險會先殺 agent_turn。現在從第一次 hold 起用 `time.monotonic()` 算，掃描還沒回來時每秒 ping 一次；放手那一刻才寫 `stop_gave_up`。讀不到表的標籤改成 `turn_stop.UNSEEN`(`unconfirmed`),回覆寫「無法確認是否還有下單腳本在跑——請稍後確認部位與帳本。」,不再說有下單腳本在背景跑。`_nt_kill` 開 handle 的迴圈移進 try,中途 OpenProcess 丟例外時已開的 handle 照樣關。測試 `tests/check_turn_stop.py` §8b、`tests/check_stop_note_steps.py`。
- **美股訊號可上線,電腦版與雲端主機都行(0.1.28)**:存下單設定時,價格用到 `fetch_usstock_price` 的策略多兩道擋(`command_listener._us_signal_refusal`;本來還有一道雲端一律拒的 `US_CLOUD`,Wei 2026-10-21 拍板雲端也開放、出貨前拿掉):要是 Type A、`SYMBOL` 是該檔美股的 Binance 股票永續(NVDA ↔ `NVDAUSDT`)、程式裡每個 `fetch_usstock_price` 都直接寫那一檔(`strategy_reporter.usstock_tickers`),否則 `US_SYMBOL`(含 Type C、裸 `NVDA`、旁邊多讀 SPY、代號看不出來、加密幣);綁加密交易所時該家 `get_contract_rules` 回 `symbol_unavailable` 或 `equity: False` → `US_VENUE`。Binance／交易所清單讀不到不判(同台股閘的 fail-open);模擬盤只判對應、不判上架;台股閘不動。代碼格式同 `MARKET_VENUE`(`CODE: 「名」中文句`),網頁與電腦版認不得的代碼會照原句顯示。`portfolio_reporter` 的美股預覽見下面「美股策略存金額不再卡計算中」那條(Type C、裸代號照舊沒有預覽:存檔就是 `US_SYMBOL`)。測試 `tests/check_usstock_save_gate.py`;`tests/check_no_market_gate.py` 的「美股策略在雲端也存得進去」那組改成 `SYMBOL = 'SPYUSDT'`(裸 `SPY` 現在是 `US_SYMBOL`)。與 workspace(`lib/data.py` 的 tick 閘、`manager/wait_for_bar.py` 的 NYSE 時點)同批出;workspace 同批拿掉 `lib/data` 的電腦版旗標閘(`_usstock_allowed`／`_US_DESKTOP_ONLY`,`_us_require_desktop` 改名 `_us_request_gate`、只擋沒過 `_us_live_gate` 的 live tick),雲端的對話、回測、排程報告(`BLAVE_SCHEDULED_RUN=1` 不算 tick)與綁股票永續的 live tick 都抓得到 Yahoo;沒裝 yfinance 的機器(測試雲端機 29026 沒有)Yahoo 失敗就是 `UsStockUnavailable`。雲端另擋 Type B(沒有合法 `INTERVAL`,走 cron、不經 `lib.runner` 的 `us_live_strategy`,上線後每輪都會 `UsStockNotHere`)→ `US_SYMBOL`(稽核 uscloud-941cf29 P1-1);排程報告的 run.py 在 live scope 裡跑已勾選的策略時照樣過 `_us_live_gate`(`lib/data._us_live_tick`,P2-1)。測試 `tests/check_usstock_save_gate.py`、`tests/check_usstock_live.py`、`tests/check_inferred_live_us_gate.py`。**出貨順序:本版 blave-agent workspace VERSION 要比 runtime 1.1.137 先到雲端**——反過來,新 runtime 存得進美股策略、舊 lib/data 每輪都拒(「美股資料目前只在電腦版可用」),沒有 `lib/stock_perps` 的舊 workspace 存檔時的對應判斷還會 fail-open;只會擋、不會誤放。

## 1.1.136 — 2026-10-21(runtime 單獨發)

- **排程報告回合:Edit/Write 多凍 manager/、state/、AGENTS.md、references/、allocators/ 五處;Bash 擋寫 manager/ 四類(有副檔名的檔、executors/、amounts.ui.json、整個目錄 rm/mv/cp)＋AGENTS.md＋preferences.md(稽核 10-21 N1 P1;`SCHEDULED_EDIT_RULES`、`sched_frozen_write_denied`)**:排程回合會讀任意新聞頁,原本 Edit/Write 只凍 strategies/ control/ report_jobs/ lib/ .env,投毒網頁可叫它改資金鏡像 `manager/amounts.ui.json`(lib/portfolio 以它為準)、把 `portfolio_config.json` 的 `execution_default` 換成 custom 並寫 `manager/executors/<x>.py`(對帳器那個持有券商密碼的行程 `spec_from_file_location` 載入)、改 `state/preferences.md` / `AGENTS.md` 持久注入。Bash 只擋上面那幾類(重導、tee、cp/mv/rm、sed -i、python open(…,'w')/write_text/shutil/os.replace、PowerShell),讀與執行照放行;Bash 寫 state/notes/、references/、allocators/ 不擋(那三處只有 Edit/Write 凍);cd 進去再寫、變數拼路徑、`shutil.rmtree('manager')`、`find manager -delete` 擋不到(KNOWN_GAPS)。排程回合自己的寫入(reports/、<base>/state/report_packs/、report_jobs/<id>/.published)都在 lib Python 裡,不經 Edit/Write,不受影響。
- **任何回合不准寫 `manager/amounts.ui.json`(稽核 10-21 N2 P2;`PROTECTED_EDIT_RULES` + `mirror_bash_denied`)**:這檔是最後一次 UI 確認的金額,只有 daemon 寫(command_listener 的 L2 紅線陳述現在與實作一致);Bash 寫它走券商密碼程式檔那道 hook、自己的理由。`portfolio_config.json` 與 `manager/executors/**` 聊天回合照舊可寫(AGENTS.md › Custom executors、`manager.py --apply`)。
- **`_WRITE_MARK_RE` 的 `open(…)` 要有真的寫入 mode 才算寫**:原本 `open('lib/capital_vault.py')` 會把路徑裡的 `a` 當成 mode、把讀當寫擋掉;現在 mode 要是一個被引號收尾的字串、開頭 w/a/x 或 r…+(`'w'`、`'rb+'`、`mode='wb'` 都算;`'r'`/`'rb'` 與沒有 mode 的 `open('AGENTS.md')` 是讀),路徑可含 `os.path.join(…)` 一層括號。測試 `tests/check_sched_bash_guard.py` ⑥、`tests/check_secret_code_guard.py` ④。

## 1.1.135 — 2026-10-20(runtime 單獨發，先於 0.1.28;電腦版隨 0.1.28 安裝包)

- **按停止殺得掉 Claude 引擎正在跑的工具(`turn_stop.kill_tree`)**:引擎 CLI 的命令列帶 `--disallowedTools …Edit(/lib/president_worker.py)…`(保護規則 `PROTECTED_EDIT_RULES`),`MONEY_ARGV` 比對整條命令列,CLI 本身被當成動錢的行程放過,它底下的工具(長回測)也一起放過——回覆寫「president_worker 沒有中斷」、工具照跑到完。電腦版 Claude／Blave AI、雲端網頁停止、排程逾時(`report_runner` 先建停止旗標)都中;Codex 的命令列沒有這些字、Windows 只殺引擎不比對,都不受影響。現在 agent_turn 的直接子行程(引擎)不比對命令列,只認 money_pids 標記;它底下的工具照舊逐支比對,動錢的照舊放過。測試 `tests/check_turn_stop.py`(假引擎改帶 SDK 同一組 `--disallowedTools`,加 `lib/president_worker.py` 一例)。
- **全新安裝兩條回合同時開跑不再報 `database is locked`(`session_store._set_wal`)**:session.db 還不存在時,切 WAL 要的鎖不吃 busy timeout,輸的那條整輪失敗。改成只對 locked／busy 重試(最多 `WAL_TRIES`=20 次、50 ms 起倍增到 500 ms、帶抖動),沒報錯但讀回不是 `wal` 最多再試到第 3 次(`WAL_MODE_TRIES`),之後照舊用原模式(拿不到 WAL 的檔案系統不會每次開檔都卡幾秒)。測試 `tests/check_session_store_wal.py`(四個行程同時開新檔,十輪)。
- **Windows＋Codex 按停止不再直接殺 Codex、弄斷動錢腳本(`turn_stop.nt_plan`;稽核 stopfix-e233863 S2)**:nt 分支原本不看 `hold_engine`,一律 taskkill agent_turn 的直接子行程。Codex 把工具輸出接進自己的 pipe,close_symbol 在「已取消停損、尚未平倉」之間會在下一個 print 斷掉。現在 Codex 底下(Toolhelp 父子表)有 lib/guard 標記的行程時一支都不殺、照 POSIX 那套 ping＋`HOLD_MAX_S` 等;標記跟 Toolhelp 表比對存活,**不用 `os.kill(pid, 0)`**(Windows 上那是 TerminateProcess)。Toolhelp 沒有命令列,只認標記:沒 import 下單模組的 `update_workspace` 在 Windows＋Codex 仍不受保護。Claude 路徑不變(只殺引擎、工具留著跑完)。未在 Windows 實機驗過。測試 `tests/check_turn_stop.py` §8(在 POSIX 上換掉 Toolhelp／taskkill 跑真行程)。
- **鎖住「agent_turn 除引擎外不起子行程」**:上面的修法把 agent_turn 的直接子行程都當引擎、不比對命令列;`tests/check_turn_stop.py` §9 靜態掃 agent_turn 與它 import 的 runtime 模組,只准 codex_engine(codex exec 與 --version／features 探測)與 turn_stop(ps、taskkill)起行程,多一處就紅。

## 1.1.134 — 2026-10-18(desktop 0.1.27)

- **存金額確認框的預覽(0.1.27 加到策略組合;`portfolio_reporter.backtest_previews`)**:報告多一個頂層 `backtest_previews: {name: …}`,給電腦版存金額框把還沒有實盤訊號的策略(策略頁「加到策略組合」建的草稿、勾了還沒跑第一輪的)換算成「下一輪要送的單／目標有變的標的」。來源同 `typec_previews` 的 `strategies/<name>/backtest_state.json`(`code_hash` 要等於目前 `strategy.py`、用到美股價格的不送),但:①名單 = `amounts` 裡還沒有實盤訊號的(Type C 沒權重、Type A 沒 state.json)＋**不在 `amounts` 的**最近寫過預覽、而且過得了下面的檢查的前 `PREVIEW_EXTRA_MAX`(5)支(草稿就是剛回測的那支;報告有大小上限,不全送;程式碼已改過的舊檔不佔名額);②過時的也送,帶 `latest`(= `_preview_is_latest`)讓頁面自己挑——框照用、表頭寫是哪一根,配置表照舊只用最新的;③Type A 也有:`{type: signal, symbol, market, position, close, bar_at, bar_date, latest, daily_tw}`;Type C 多 `closes`(持有標的那一根的收盤價,換算股數用)。`daily_tw` = 台股／台指期日線(框寫「依 MM-DD 收盤算」)。這個 key 在不在 = 這台主機算不算得出草稿的預覽(外殼沒看到就講「要等主機更新」,不等)。workspace lib 那邊 `lib/runner` 的 Type A 回測／績效刷新也寫 `backtest_state.json`(最後一根的部位,在 `clamp_spot` 之前,同排程寫的那個值)、Type C 加 `closes`;新鮮度規則跟 0.1.26 的 Type C 同一條(`_preview_row_is_live`);但這一輪算不出最新那根時(例如台股日線盤中重跑,`computes_now` 為假),**同一份程式碼的舊預覽留著不刪**(之前會刪,框就只剩「計算中」),別的程式碼的照舊刪——reporter 會標它 `latest: false`,配置表照舊只用最新的(`typec_previews` 沒動)。舊的 `previews` 不變(舊外殼讀它)。只給頁面看:對帳器與排程都不讀。測試 `tests/check_backtest_preview_a1.py`。
- **`backtest_previews` 多 `raw_closes`(稽核 571a664 P2;`portfolio_reporter.backtest_previews`)**:台股的預覽帶那一根交易日的**未還原**收盤 `{SYM: 價格}`(workspace lib `lib/runner._preview_raw_closes` 寫,回測時用 live 同一條子行程查、10 秒預算,查不到就不帶),只收這支持有的標的。存金額框草稿的台股股數改用它;預覽原本的 `close`／`closes` 是策略自己的還原價,不變。舊 lib 寫的檔沒有這欄,照舊。測試 `tests/check_backtest_preview_a1.py`、`tests/check_shell_a1_save.js`。
- **`strategy_reporter._PRICE_FETCHERS` 補上 `fetch_txf_daily_public`(台指期,按 SYMBOL 判指數／個股期)**:電腦版免費台指期日線的策略原本被判成「沒有價格 fetcher」,市場欄位缺、與台股價併用時還會被 `portfolio_reporter._tw_stock_daily` 當成台股日線;workspace `wait_for_bar._PRICE_FETCHERS` 同步(`tests/check_tw_stock_bar_calendar.py` 釘一致)。
- **台股日線策略週末重開機,「補齊部位」不再灰到週二 08:00(稽核 barstale-9c7ab8e P2)**:`portfolio_reporter._recomputed_since` 的 `need` 原本是日曆取整,而 workspace `wait_for_bar` (9c7ab8e 起)對只用 `fetch_twstock_price*` 價格的 1d 策略把預期 K 棒退到交易日、週末走 fast path 不寫 bar_wait 檔,週日／週一重開時 processed(週五)< need(週六／週日)且豁免不成立。現在同一類策略(`strategy_reporter.strategy_market`=`tw_stock`、沒有 `fetch_twstock_ohlcv`、不是口數計價;`_tw_stock_daily`,與 workspace 那份由 `tests/check_tw_stock_bar_calendar.py` 釘一致)的 `need` 也退過週末;休市日 wait_for_bar 每分鐘寫檔,照舊由 mtime 豁免接住。舊 workspace 週日的 last_processed_bar 也是週五(週六 08:00 跑過),一樣判成已補算,這是對的。

## 1.1.133 — 2026-10-18(desktop 0.1.27)

- **`source.json` 讀檔收緊、沒有 id 的策略 marker 不變(稽核 0127-docs-chase P3-S1／P3-B2;`strategy_reporter._read_source_id`、`_content_marker`)**:先確認是一般檔(FIFO 會讓 reporter 卡在 open)、只讀前 4096 bytes、任何例外(含 Py3.10 深層巢狀 JSON 的 `RecursionError`)都當沒有這個檔——之前只接三種例外,一個壞檔會讓 `_scan_sources`／`signature()` 每輪崩、回報整個停掉。`_content_marker` 只在有 `source_marketplace_id` 時才把它加進 blob:沒有 source.json 的策略 marker 跟加欄位前一樣,升級後不會全機隊每支策略各重送一次 `/one`;只有真的寫了 id 的那支會送。測試 `tests/check_source_marketplace_id.py`。
- **`browser_rule` 的「特例才讀 browser.md」補兩類(稽核 0127-docs-chase P3-D1;`agent_turn.browser_rule`)**:用戶說他已經在某頁點開／登入／處理好了 → 先 `browser_tabs`、不要重開同一頁;`sensitive_field`／`download_blocked` 跟 `needs_user` 一樣不准換路繞過,`timeout` 不准馬上重試同一個呼叫。約 +230 bytes。測試 `tests/check_local_mcp_config.py`。

- **上網回合不必先讀 `references/browser.md`(`agent_turn.browser_rule`)**:搜尋一次一個 → `browser_open_many` 3–8 個、一站一頁、原始來源優先 → 開了的都讀(不用的 close)、meta／links／section 優先、`browser_wait` 最多兩次——這串要點直接寫進規則(+470 bytes),拿掉「第一次用瀏覽器前先讀 browser.md」;browser.md(13 KB)只在登入／表單、驗證頁或 `search_unavailable`、前一輪的分頁或 `user_in_control`、藏在分頁／展開裡的內容、TradingView、`browser_capture` 時讀。10-18 開發版兩輪找點子各花一次呼叫讀它。測試 `tests/check_local_mcp_config.py`。

- **策略回報多 `source_marketplace_id`(網頁策略庫判斷「這台主機有沒有裝這支」;`strategy_reporter._read_source_id`)**:`references/marketplace.md` 安裝流程第 7 步搬進 `strategies/<name>/` 之後、跑回測之前,agent 寫 `strategies/<name>/source.json` = `{"marketplace_id": <id>}`(電腦版下載好的策略、web 下載、bundle 每支都寫同一個 id、別人分享的都寫;fork 不寫)。runtime 讀到正整數(`type(v) is int`,0／負／字串／浮點／布林／壞 JSON 都當沒有)才在那支策略上帶 `source_marketplace_id`(沒有＝欄位不出現),live `strategies` chunk 與 report_cache 都帶。id 也進 `_content_marker`(strategy_marker)與 `signature()`:回測跑完才寫檔時 stats／scan／wf 都沒變,不進指紋的話增量回報永遠不送、回合中也不推 chunk。已知:裝好之前就存在的策略沒有這個檔,要重裝一次才會帶。**api 要跟著改**(這邊先出不會壞,只是側欄看不到):`openclaw/agent_strategies._summary_fields` 是白名單,`?summary=1`(網頁側欄與 `libMachineList`)目前會丟掉這欄;live chunk 原樣轉發。測試 `tests/check_source_marketplace_id.py`。
- **報告多 `tw_trading_day`(0.1.27 稽核 P3-3c;`portfolio_reporter.tw_trading_day`)**:今天(台北)台股是不是交易日,讀 workspace lib 已經查到、存在 `state/paper_tw_day.json` 的那一筆:`{date, trading}`;今天還沒查過、查不到假日表(`verdict` 是 null)、或檔案是別天的 → `null`。電腦版 `trade.js trTwSessionOpen` 有這欄而且 `trading` 是 false 時講休市(國定假日不再講成開盤),沒有就照舊只看星期與時段。只給頁面看。測試 `tests/check_paper_twstock.py`、`tests/check_shell_portfolio.js`。

- **`downtime_pause_view` 的模擬盤台股 key 帶 `@spot`(0.1.27 稽核 P3-1 同源;只給頁面看)**:路由 `config.exchanges[名字] == "paper"` 的台股策略不管 `MARKET` 一律當現股(同 `lib/portfolio._paper_tw_market`),那一列查快照的 key 改成 `SYM@spot`;之前 swap 的台股 Type A 查的是 `2330`,模擬盤上真正的部位在 `2330@spot`,「實際」那格讀不到。不改下單。

- **報告多 `deferred_close`、重開機時在延後平倉檔上蓋 `restart_at`(0.1.27 下單路徑跨分支稽核 P2-1;`portfolio_reporter.deferred_close`、`command_listener._stamp_tw_close_restart`)**:休市時按「全部平倉」,模擬盤台股會延到開盤(workspace `state/paper_tw_close.json`),在那之前按啟動下單(補齊、等新訊號都是)會取消它。報告頂層多 `deferred_close: [key]`(台股代號,現股帶 `@spot`;只收台股代號格式、排序、最多 100 個;沒有＝`[]`),電腦版與網頁的啟動框照它先講「會取消、是哪幾檔」。主機重開判定要停時(`_stop_after_restart` 寫 `reconciler_stopped.json` 的同一刻),若延後檔還在就加 `restart_at`(= 停止紀錄的 `at`):重開後一定要按啟動下單才會恢復,而那一下會一併取消延後的平倉,workspace lib 看到這個欄位就把取消那行寫成「機器重開後按了啟動下單…」,不再寫成「開盤前已按啟動下單」。舊 lib 不讀這欄、照舊那一句;舊網頁不讀 `deferred_close`。只動回報與一個 state 欄位,不改下單。測試 `tests/check_paper_twstock.py`、`tests/check_machine_restart_stop.py`。

- **`portfolio_reporter.tw_lots` 跳過沒路由的策略(0.1.27 稽核 P3-1)**:`config.exchanges[名字]` 是空字串(解除綁定後還沒存過下單設定)的策略不算貢獻者,同 `lib/portfolio.aggregate_portfolio` 跳過沒有交易所的策略;之前會多出一列對帳器根本不下的張數。**只在至少綁了一家交易所時才跳過**(`tw_lots(cfg, states, vens)`,綁定判準 `_bound_venue_ids` = 金鑰成對＋`order_*`／`account_*` 都在,逐欄同電腦版 `trVenueIds`):一家都沒綁時 runtime 沒有可繼承的,每支路由都是 `""`,那是「只看訊號」,照訊號算張數(`unit` `"lots"`)——實機測到沒連交易所的台股 Type C 存 1,000,000 TWD 後 `tw_lots` 是 `{}`、表上每檔寫 0 TWD。沒有這個 key 的策略照舊算(非 paper)。電腦版 `trade.js trTwLots` 同一條,而且判「模擬交易」改成逐支讀 `config.exchanges[名字]`(`trPaperOf`,同 lib 與這裡;還沒有路由紀錄的那支照現在綁的那家,因為 runtime 存檔時會繼承它),不再看整台第一家。只給頁面看。測試 `tests/check_tw_lots.py`。
- **`tw_lots` 每列多 `odd_shares`(Wei 10-18:沒連交易所時照著去券商下單＝整股單＋零股單)**:`odd_shares` = 正負號 × (|`shares`| − |`lots`| × 1000),0–999 的零股。`lots`、`shares`、`unit` 意思不變。頁面在 `unit` `"lots"` 時寫「N 張 M 股」(不足一張「M 股」、剛好整張「N 張」、不足一股才寫 0 並附原因),不再寫「0 張」;`"shares"`(模擬交易)照舊寫股數。舊網頁不讀這欄,照舊寫整張。電腦版 `trade.js trTwLots` 回 `odd` 同一條。只給頁面看。測試 `tests/check_tw_lots.py`。

## 1.1.132 — 2026-10-18(desktop 0.1.27)

- **模擬交易的台股列寫股數、swap 的台股 Type A 併進 @spot(0.1.27 稽核 P1-1／實跑 B1;`portfolio_reporter.tw_lots`)**:網頁要對的契約,1.1.131 那條的增量。①每列多兩欄:`shares` = 正負號 × floor(|Σ 金額 × 權重 ÷ 那支策略自己的 `raw_closes[SYM]`|)(整股,不足 1 股捨去),`unit` = `"shares"`(這一列每支貢獻策略的 `config.exchanges[名字]` 都是 `"paper"`:模擬盤照整股成交,`lib/order_paper._tw_signed`)或 `"lots"`(其他:券商整張下單,頁面照舊寫 `lots`)。`lots` 照舊、意思不變。②`config.exchanges[名字] == "paper"` 的策略,台股腿不管 `MARKET` 一律當現股(同 `lib/portfolio._paper_tw_market`):列 key 是 `SYM@spot`、那支策略自己的負權重／負 position 先當 0 再加總。之前 TEMPLATE_A 預設的 `MARKET="swap"` 台股 Type A 在模擬盤上會多出一列 `SYM`(還可能是假的空頭列),`SYM@spot` 那列少算它的金額;對帳器本來就照 @spot 下單,只錯在頁面。舊網頁不讀 `unit`,模擬盤台股照舊寫張數(那一列的金額已經改對)。電腦版 `trade.js trTwLots` 同一條(用綁定的交易所是不是模擬交易、`can_paper_twstock` 判斷,同 `trClientTargets`)。只給頁面看:對帳器與排程都不讀。測試 `tests/check_tw_lots.py`。

## 1.1.131 — 2026-10-17(desktop 0.1.27)

- **台股列寫整張數(0.1.27 策略組合「各商品的總訊號部位」;`portfolio_reporter.strategy_states`／`tw_lots`)**:網頁要對的契約。欄位一律 `raw_` 開頭——v027-a1 的 `backtest_previews[].closes` 是策略自己的**還原**價,這裡是**未還原**價,不共用名字。①每支策略的 `states[name]` 多 `raw_closes: {SYM: 收盤價}`、`raw_close_dates: {SYM: "YYYY-MM-DD"}`,可能有 `raw_closes_est: [SYM]`;只有台股代號(`^\d{4,6}[A-Z]?(\.TWO?)?$`)、目標不是 0 的才有;舊 lib 寫的 state 沒有。②報告頂層多 `tw_lots: {列 key: {lots, twd, price, price_date, est}}`,列 key 跟表一樣(`SYM`,現貨策略 `SYM@spot`)。公式:`twd` = Σ 金額 × 權重(Type C,現貨負權重當 0)或 金額 × position(Type A),現貨列 < 0 當 0;`shares` = Σ 金額 × 權重 ÷ **那支策略自己的** `raw_closes[SYM]`;`lots` = 正負號 × floor(|shares| ÷ 1000)(只算整張,零股捨去,不足一張 = 0);`price` = |twd| ÷ |shares|(單一策略就是它的收盤價),`price_date` = 貢獻策略裡最新的 `raw_close_dates`,`est` = 任一貢獻策略的價格在 `raw_closes_est`。有金額的貢獻策略只要一支沒有 `raw_closes`,那一列**不出現**在 `tw_lots`(頁面照舊寫 TWD)。電腦版自己用 `states` 照同一條公式算(`trade.js trTwLots`,存金額當下就對),網頁可直接讀 `tw_lots` 或照抄公式。只給頁面看:對帳器與排程都不讀。workspace lib 那邊(`lib/runner.tw_carry_closes`／`tw_fetch_closes`,Type A／Type C live tick):**先存 state.json(目標部位),再補價**;補價在**子行程**裡跑 `fetch_twstock_price_batch`(保留 CDN／沒 key 退路與月快取;API key 走 stdin 不進 argv),父行程最多等 `TW_CLOSE_BUDGET_S`(10 秒),超時就 kill 那個子行程(只殺自己 Popen 的 pid);子行程以 `python -E` 起(不用 `-I`:雲端機的 pandas 可能裝在 user site),本體包 `try/finally: os._exit(0)`,另有一個預算＋2 秒的計時器自己 `os._exit`——不等 lib.data 的 thread pool,策略行程被殺時也不留孤兒。成功才再存一次:第二次寫入前 state.json 的 `st_mtime_ns` 必須還等於第一次存檔的值(期間有別的寫入者——例如 agent 手動跑的 live tick——存了新目標就不寫,不把舊目標蓋回去;stat 到 replace 之間仍有微秒級窗口,要完全關掉得加檔案鎖)。第二次寫入會改 mtime,對帳器多跑一輪同目標的對帳、不出單(不回設 mtime:回設會在微秒窗口裡藏掉真正的新目標)——查價壞掉、逾時、import 失敗、第二次寫入失敗都不影響這輪部位。實測:查價卡 60 秒時,策略行程在 tick 開始後約 10.2 秒退出。價格取**未還原**日收盤(`fetch_twstock_price_batch`,不晚於這一根的台北日期;策略自己的還原價錨在抓取視窗起點,2330 在 10-16 從 10 天視窗算是 2420、從 2020 起算是 2755.89,不能拿來換張數),**只在那個標的的目標變動那一輪取價**,沒變就沿用。拿到的日期早於那一輪的日期(當天收盤還沒進資料)就標 `raw_closes_est`,state 另記 `raw_close_want`(只在 state 裡,不回報),之後每輪再問那一天,拿到同日價格才定下來、拿掉 est;超過 `TW_CLOSE_WANT_DAYS`(7 天)還沒有就停止重試、維持 est。舊 state(目標沒變但沒有價格)用最新收盤補,永久標 est。已知落差:只改金額不會重新取價(lib 看不到金額)。api 照原樣存回報,不用先動 api。測試 `tests/check_tw_lots.py`。

## 1.1.130 — 2026-10-17(desktop 0.1.27)

- **暫停＝完全凍結(Wei 10-17;`portfolio_reporter.halt_freezes`)**:workspace lib 0.1.27 起 `state/HALT` 期間一張單都不送(平倉、減碼、反手第一腳、停損停利都算;只有用戶明確的平倉——`manager/flatten.py`、`manager/close_symbol.py`——拿得到放行)。報告的 `halt` 多一欄 `freeze`(沒暫停時也帶,給暫停框選句):跑著的對帳器快照 `caps` 有 `halt_freeze`,或確定沒有對帳器行程時磁碟上的 `lib/guard.py` 有凍結閘門,是 true;判斷不出來(心跳舊了、行程可能還在、檢查本身失敗)也回 true——「平倉停損照走」說錯的代價比「什麼都不送」高;`freeze` 為 true 時 `holds_all` 一律 true。舊 lib(雲端還沒說「更新」)照舊 false,頁面維持「平倉停損照走」的講法。agent 回合的下單狀態一行同樣照磁碟上的 lib 講(`agent_turn._order_state`)。`command_listener` 只改註解。沒有對帳器心跳時每份報告多一次 `_reconciler_absent()`(同 `can_hold_rollover_in_halt` 的判法)。**出貨順序**:api 先(見 0.1.27 回報的 api 清單)、再 publish 這版 runtime、最後外殼與 workspace VERSION。測試 `tests/check_halt_freeze.py`、`tests/check_paper_scenarios.py` TC-06／TC-07。workspace lib 同版:Binance／OKX／Gate.io 的 `open_position` 是先進場再掛停損停利,暫停剛好落在兩步中間時停損停利也擋(Wei 拍板不開例外),`open_position` 丟 `ProtectionFailed`(原因是 `guard.Halted`),訊息講明部位現在沒有停損、按啟動下單前都不會有,也不會自動補掛,要策略自己用 `place_protective_orders` 補(`references/lib.md`、`check_halt_freeze` W)。

## 1.1.128 — 2026-10-17(desktop 0.1.27)

- **回覆中排隊送出:撤回單則＋待送數(0.1.27 回合中鎖減量;`web_bridge`)**:新控制訊息 `withdraw`(`target_id` = /send 回的 message_id)只從本機佇列拿掉那一則,回 `withdraw_result` chunk(`withdrawn`／`running`=那則已在跑、什麼都不做／`not_found`,帶 `pending_ids`);撤掉的是最後一則且沒有回合在跑時,再送 `turn_state: cancelled`(`message_ids` 只點名那則)。每個 `turn_state` 帶 `pending_ids`(這條對話還在排的 id);訊息排到跑中或排隊中的對話後面時當場報一次(不等 60 秒的 queued 重報)。舊 `interrupt` 行為不變,`cancelled` 多帶 `message_ids`(撤掉的全部),api 按則標取消。poll URL 加 `wd=1` 宣告看得懂 `withdraw`。快照帶單調遞增的 `pending_seq`(微秒時鐘,重啟不倒退;api 只收比已存的新的,晚到的舊快照丟掉)。回合收尾送 `queued` 前在 lock 裡重讀佇列:收尾途中最後一則被撤回就不送 `queued`;撤回落在 `queued` 送出後、離開 `_running` 前,收尾補一個 `cancelled`(`message_ids` 空),api 不會卡在 `queued` 到 TTL。開跑那則的 `turn_state: running` 帶 `running_id`(那則的 message_id)(api 那時才把排隊訊息寫進歷史,重新整理後的順序是「問1、答1、問2、答2」)。**出貨順序:api → 網頁 → runtime**(api 含 8001 SSE 重啟;舊 api 會把 `pending_ids`／`message_ids`／`running_id` 丟掉、`cancelled` 照舊整串標,不壞)。網頁要比 runtime 先:這版一 publish,機器就宣告 `wd=1`,api 開始把排隊訊息延到開跑才寫進歷史,還沒換的舊網頁不讀 `/history` 的 `queued`,重新整理後排隊中的訊息會暫時不見;新網頁遇到舊機器拿到 409 `withdraw_unsupported`,有退路。測試 `tests/check_web_bridge_withdraw.py`。
- **模擬盤開放台股(0.1.27;`portfolio_reporter.can_paper_twstock`)**:報告多一個頂層 `can_paper_twstock`,workspace lib 會把台股的台幣金額換成美元記帳、台股代號當現貨庫存、休市時對帳器原樣持有(`lib/paper_data.tw_session_open` 與 `lib/portfolio._paper_tw_closed_keys` 都在磁碟上)才是 true。電腦版與網頁照它拿掉模擬交易的台幣鎖;缺這欄(舊 runtime)或 false(舊 lib)照舊鎖住。只動回報,下單不經 runtime。runtime 1.1.128 要比外殼與網頁先到全機隊。注意:同批 workspace lib 讓模擬盤的台股一律走現股(`SYMBOL@spot`),所以之前留下的模擬盤台股 swap 部位(`2330` 這種不帶 `@spot` 的 key),會在下一個台股交易時段的第一輪被自動平掉、改買現股,等於多付一次來回手續費(模擬帳戶的錢)。

## 1.1.127 — 2026-10-16(desktop 0.1.26)

- **投資組合(Type C)剛勾、還沒實盤算過時,報告帶回測最後一期當預覽(Wei 10-15;`portfolio_reporter.typec_previews`)**:全市場 Type C 第一次實盤要好幾分鐘,這段時間策略組合頁空著。報告多一個頂層 `previews: {name: {type, market, weights, rebalance_at, bar_at, bar_date}}`(`bar_date` = 那根 K 棒的交易日 "YYYY-MM-DD":價格全來自台股／台指期 fetcher 的用 UTC+8 換——`fetch_twstock_ohlcv` 日 K 標在台北午夜、批次日價標在 UTC 午夜,兩種都換得對——其餘用 UTC;頁面直接顯示它、不自己換算):`amounts` 有這支、`states` 裡沒有它的權重、workspace lib 回測寫的 `strategies/<name>/backtest_state.json` 存在,而且檔內 `code_hash` 等於目前 `strategy.py` 的(`_code_hash` = workspace `lib/strategy.code_hash`;只比對 strategy.py),策略用到美股價格(`strategy_reporter._PRICE_FETCHERS` 的 us_stock,實盤會被 `UsStockNotHere` 拒絕)的不送。而且它的 K 棒在**報告當下**還是最新一根已收盤的(Wei 10-16:預覽只顯示最新資料;`_preview_is_latest`):台股／台指期日線看交易日——台北時間平日 13:45 收盤後算今天、之前與週末算前一個平日(沒有假日表,假日那天會判成過時、不送,偏保守),跟 `bar_date` 同一套;其餘用 `_expected_closed_bar_open`(= workspace `lib/bar_ready.expected_closed_bar_open`,測試釘兩邊一致)要剛好等於;台股非日線一律不送。回測當下是最新、隔一根就自動消失,頁面回到「計算中…」。權重照 `_portfolio_weights` 過濾、截前 100。只給頁面看:不進 `states`,對帳器與排程都不讀(稽核 audit-typec-adopt-2026-10-15 否決了拿它寫 state.json)。舊外殼不認這欄。測試 `tests/check_typec_preview.py`。

- **更新績效的實盤路徑逾時 600 → 1200 秒(`command_listener.STATS_REFRESH_TIMEOUT_S`)**:跟 workspace `wait_for_bar.RUN_TIMEOUT_SECONDS` 同步(全市場 Type C 一輪在 M 系列 Mac 就要約 6 分,慢機 600 秒每次被殺)。`SCHEDULER_TICK_TIMEOUT_SECONDS` 的註解同改。排程報告前的 sweep 總預算 `STATS_REFRESH_BUDGET_S` 仍是 600,沒動。

- **雲端綁定記得住交易所帳戶 id(稽核 B2)**:綁定後讀帳戶 id:runtime 行程內 import 得到該家 `lib.account_*` 就照舊在行程內讀;import 不到(雲端 bridge venv 沒有 `requests`)才交給 workspace 的 python 子行程讀(`_read_bind_account_ids`,跟 `_tick_one` 同一個直譯器;key 由子行程自己讀 `.env`,不上 argv)。之前在 runtime 行程內讀,雲端 bridge venv 沒有 `requests`,`lib.account_*` 一律 import 失敗,`lib.portfolio._read_account_id` 當成「沒有帳戶 lib」靜默跳過,所以雲端綁定從來沒記下帳戶 id(換帳戶重置 book 的保護只能等對帳器下一輪補判)。子行程失敗或逾時(90 秒)照舊只記 log、不擋綁定。測試 `tests/check_bind_account_id_venv.py`。

- **Type C 隨機投組範圍帶(0.1.26;`strategy_reporter`)**:stats.json 新增 `benchmark_band`(`{p5,p25,p50,p75,p95}`,每條長度＝`daily_dates`,權益倍數),`live_chunk` 第二層剝除時跟 `daily_dates`／`daily_returns` 一起丟,不會出現有帶沒權益線。api 要先上 `_clean_benchmark_band`(壞帶只刪那個 key,不擋整支)。

- **建議下一步規則精簡＋路線對齊策略組合(0.1.26,Wei 核准)**:`_SUGGEST_RULE` 從 69 行縮到 31 行(加上搬出去的 `_AWAIT_RULE` 7 行共 38 行;合併重複的禁止規則:不用問句提議收尾、沒建議不交代、不道歉);路線改成回測可用 →「帶我看怎麼把〈策略〉加進策略組合」(不再寫上模擬盤)、組合兩支以上 →「幫我跑一次組合優化」／「跑移動窗格回測」、模擬盤穩定 → 小額實盤,優化選項併成一段。`<await/>` 規則搬出成獨立的 `_AWAIT_RULE`,行為不變,排在 `_SUGGEST_RULE` 之後當 prompt 最後一節(web 與電腦版兩份 FORMATTING_RULE 都是)。配套:`_NAV_TOPIC_RE` 認得「加進策略組合」與 "to the portfolio"(否則 portfolio-steps.md 不注入),`_NAV_RULE`／`_NAV_RULE_LOCAL` 把「加進策略組合」歸到 `portfolio.pos`;外語錨的英文例句改成 `Show me how to add 〈strategy name〉 to the portfolio`;逐輪結尾錨的例子拿掉「上模擬盤」「跑 MCPT」。測試 `tests/check_suggest_rule_026.py`,並改寫 `check_await_marker`／`check_reply_rules_018`／`check_deploy_prompt_010` 裡釘舊字句的斷言。

- **模擬盤穩定那條改成互斥＋股票不上真帳自動下單(0.1.26)**:`_SUGGEST_RULE` 的模擬盤條件寫明「上線現況有金額、模擬交易已連接」、必附、不再提「加進策略組合」;加密／台指期 →「帶我看怎麼把〈策略〉上小額實盤」,台股 →「到策略組合看〈策略〉的持股，照著手動下單」(真帳券商自動下單只接期貨商)。`_deploy_state_line` 規則句「不要再建議上線」改成「不要再建議把它們加進策略組合或設金額;在模擬交易上跑穩的,下一步是換真倉小額跑」——舊句跟小額實盤那條打架。步驟注入的標頭從「自動下單頁操作步驟」改成「策略組合／自動下單操作步驟」;上線現況、紅線逐輪錨與 `_NAV_RULE` 裡的「自動下單頁有金額」「(在自動下單頁、金額 0)」「到自動下單頁設金額／看」「把自動下單頁開到對的位置」改成 0.1.24 之後的講法(金額在「策略組合 › 配置」,綁定與啟動在「自動下單」)。Haiku 帶真實上線現況、新舊各 5 次(含改名與下面兩項加強):第 10 題 5/5(舊 5/5),新增第 11 題台股 3/5(舊 0/5)。MCPT p>0.05 那條補回明文禁止(只提換訊號,**禁止**加濾網、調參數、掃參數、vol targeting,參數手挑也一樣;優化選項限訊號站得住的策略)——精簡版 Haiku 測試 1/5 建議掃參數;問句收尾那條加強成「禁止在正文結尾用問句提議,也不在正文列出幾個方向問用戶挑哪個」(精簡版第 3 題 2/5 列兩個方向問「哪個先試？」)。

- **空手的投資組合也回報成分(0.1.26;`portfolio_reporter`)**:Type C 的 state 多帶 `universe`(state 裡全部成分,含權重 0,同 `weights` 的代號驗證、上限 100 檔、照 state 順序);`weights` 照舊丟掉 0。用戶回報權重全 0 的「GOOGL 順勢＋AMZN 逆勢」在電腦版金額表標的寫「0 檔」、被分到「幣別未定」——外殼拿 `universe` 數成分、推幣別,舊外殼不讀這欄。只動回報,`aggregate_portfolio` 與下單不碰。測試 `tests/check_typec_live.py` (8)。

- **下單方式改成整個組合一種(Wei 拍板;0.1.26;新模組 `exec_style`)**:對帳器把每個標的各策略的部位加總後只下一筆,舊的「每支策略各設、取貢獻最大那支」讓人猜不到一筆單會用哪種。設定改存 `portfolio_config.json` 的 `execution_default`(單一 spec:市價／TWAP `duration_min` 1–1440／追價／custom)。`_cmd_execution` 收 `{"execution_default": spec}`;舊格式 `{"execution": {策略: spec}}`(舊網頁、agent)照收、轉成一種,逐支跟存著的 map 比(沒有 entry = 市價;舊網頁每次存金額也會整份重送,所以不能拿「跟現值不同」當成用戶改的):①沒有任何一支變 → 維持現值;②有變的那幾支都改成同一種 → 它;③否則照 payload 金額加權(見下)。兩份都帶時 `execution_default` 勝。任何一個壞 spec 整包拒收。每次存檔同時把 `execution` 展開到每支成員(市價時每支成員的 spec 是 `{}`),舊 workspace lib 照最大貢獻者讀 map 也拿到同一種;`_cmd_amounts` 在改成員前先把設定釘住、map 重新展開給新成員;map 若不是 runtime 自己展開的那份(舊 workspace 的 agent 照舊 references 直接改了 map),先照上面的逐支規則換算進 `execution_default`,不靜默洗掉(`exec_style.settled_default`);`_cmd_execution` 收舊格式時也先跑這一步再跟 payload 比——舊網頁存金額是先原封送 `execution`、再送 `amounts`,不先換算的話 agent 改過的 map 會被判成「沒變」而洗掉(稽核 F1)。刪除策略時 `execution` 裡那一筆一起拿掉;`execution_fanned_from` 不是合法 spec(手寫壞值)時當成沒有這個欄位。比對只看 map 自己有的 key:在 `amounts` 裡、map 沒有的成員算「還沒展開」(agent 照 `references/deployment.md` 手加一支策略),不算改成市價——代價是「刪掉 map 某一筆」這種改法偵測不到(整合稽核 M1)。runtime 每次展開 map(`_cmd_amounts`、`_cmd_execution`)都在旁邊記 `execution_fanned_from`(展開來源);`settled_default` 拿它判斷 map 有沒有被動過——map 等於它的展開 → 沒人動過 map,`execution_default` 原樣保留(新版 references 的 agent 直接改 `execution_default`、map 留著舊的,存金額不再被蓋回);不等 → 舊 references 的 agent 改了 map,照上面換算進來。有 `execution_default` 卻沒有 `execution_fanned_from` 時直接信 `execution_default`:已出貨的 runtime 從不寫 `execution_default`,新網頁配舊 runtime 也只寫 map,這種組合只會是新版 references 的 agent 自己改了 default——之後舊 runtime 再改 map(用戶在網頁選了別的)時,這條規則會讓 default 勝、用戶那次選擇不見,所以新版 references 在 config 沒有 `execution_fanned_from` 時禁止 agent 直接改 default(要用戶去網頁或電腦版設);兩個欄位都沒有的舊設定才從 map 換算(整合稽核 N1、稽核 F2)。**混搭**:新 runtime + 舊 lib → 舊 lib 讀展開的 map,每次存檔都跟 `execution_default` 一致;agent 直接改 `execution_default` 時,舊 lib 要等下一次存檔重新展開才跟上。新 runtime + 新 lib → lib 只讀 `execution_default`,立即生效。舊 runtime(1.1.126 以前)+ 新 lib → 舊 runtime 只改 map、保留其他 key:config 沒有 `execution_default` 時 lib 照遷移規則從 map 換算,網頁改的會生效;已經有 `execution_default`(agent 手寫的)時 lib 照它下單,網頁改的 map 不生效(新網頁讀 `config.execution_default`,會跳回原值並顯示沒套用;舊網頁照樣顯示用戶選的,是靜默失效)。換到新 runtime 後第一次存檔才寫進 `execution_fanned_from`。舊網頁(只送 map)+ 新 runtime → 逐支跟存著的 map 比,原封重送不改設定;新網頁／電腦版(兩份都送)+ 新 runtime → 以 `execution_default` 為準並重記 `execution_fanned_from`;新網頁 + 舊 runtime → 舊 runtime 只吃 map:config 沒有 `execution_default` 時新 lib 從 map 換算出用戶選的那種(舊 lib 照最大貢獻者讀,map 是展開的所以也一樣);有 `execution_default` 時同上一條,網頁的選擇不生效、新網頁會顯示沒套用。**出貨順序**:先 `publish.py` 發 runtime 1.1.127 到全機隊,再推 bump 過 VERSION 的 workspace(新 references／lib 不要比 runtime 早到;updater 退版或離線的機器靠 references 的閘門擋)。`_cmd_execution` 不收新的 custom(只能由 agent 在機器上設 `execution_default`;舊網頁原封重送存著的 custom 照收)。**遷移規則(沒有 `execution_default` 的舊 config,lib 與 runtime 同一支 `portfolio_execution`)**:金額 > 0 的成員各自以金額替自己的 spec 加權(沒有 entry = 市價),最重的勝、平手市價——舊規則讓最大貢獻者決定,金額大的那邊本來就是大部分成交量用的方式。移出策略或金額設 0 的平倉腿(沒有貢獻者)以前一律市價,現在也照組合設定(Wei 拍板)。回報多一欄 `execution_effective`(依同一條規則算好的現值,網頁與電腦版讀這欄)。lib 同批 workspace `2026-10-16-d`:`lib/execute.resolve_execution` 一律回組合設定、不看貢獻者(簽名不變;設定檔讀不到仍回 None 延後那一腿)。統一、群益與口數／股數列照舊只下市價(本來就不經這一層),兩個前端在綁這兩家時停用選單並講一行。電腦版 自動下單 › 設定 加「下單方式」(本機與雲端視角;`execution` 進 `shell/daemon.js` UI_COMMANDS,api `desktop_auth.CLOUD_COMMANDS` 要先上),拿掉「每支策略的下單方式在網頁」那句;埋點 `exec_set`。測試 `tests/check_exec_global.py`、`tests/check_shell_exec_global.js`。

## 1.1.126 — 2026-10-16(hotfix)

- **重新加入的策略不再拿舊訊號下單(稽核 B3;`command_listener._cmd_amounts`)**:策略不在下單設定裡就不排程,`state.json` 停在最後一次跑的部位(取消勾選前、或 agent 單跑一次的訊號)。存檔把它加回來又給金額時,對帳器幾秒內就照那份舊部位下單,新訊號還沒算。0.1.26 選策略框改成成員和金額一次存,每次重新加入都會撞到(以前勾選先送 $0、等一輪,常剛好遮掉)。修:寫設定之前,對這次新加入的每支策略(不在存檔前的成員裡,金額多少都算),`state.json` 寫在最近一根 K 的 epoch 切點之前、或比 `strategy.py` 舊、或是 Type B,就移成 `state.json.prejoin` 並刪掉它的 `state/bar_wait/<名>.json`(沒有 state = 不貢獻目標,排程一分鐘內重算當根)。當根內寫的 state 和它的 bar_wait 都留著,跟 main 的行為一樣(同一根內取消又加回、fork 換倉當根跑的訊號照樣對沖;刪 bar_wait 會在台股／台指期日 K 這種 epoch 切點早於收盤的週期上,用更新的那根重算、一買一賣,稽核 F1)。「存檔前的成員」= 這次存檔自己那次 fail-closed 讀到的 `amounts` ∪ `amounts.ui.json` 裡金額大於 0 的名字(對帳器實際持倉的名單;mirror 有效與否照抄 lib `_load_ui_mirror` 的判斷:金額要能轉數字、`contracts` 要是 dict,`tests/check_rejoin_stale_state.py` S17 盯住兩邊一致),任一有就不算新加入:存檔不會去平掉一支用戶沒動的策略(稽核 F2／F3;前面那次吞錯的預讀遇到 manager.py 非原子寫會判錯)。原本就在名單裡的策略完全不碰。移不開、讀不到(權限錯誤)就回 `SAVE_FAILED:` 拒絕這次存檔,什麼都還沒寫。**第一次寫 `amounts`、而且機器交易過**(`_traded_on_a_real_venue`)那次存檔不處理:那是 lib 收編既有部位的一輪,策略本來就在 `amounts` 外面跑,藏掉目標會讓帳本收編到空、下一個訊號再買一次(paper 情境 MG-08 抓到,實測兩倍部位);這個判斷取自同一次讀檔、在寫入新金額之前;mirror 有效就不算第一次(mirror 跟第一次寫 `amounts` 是同一次存檔寫的,稽核 R2)。代價:TXF 週末加回的策略要等開盤第一根才有 state(期間本來就下不了單);Type B 加回會先等 kickoff 跑完。已知限制(稽核 F4,沒處理):帳本還沒有可信 baseline(`book_ready` 為假:還沒遷移到只管自己部位的舊機器、或 seed 遺失)時,lib 的 `_auto_baseline` 照目標收編;這時加入一支 state 被移開、而它獨占的 key 上帳戶剛好有倉的策略,那份倉會算成用戶的,等它出新訊號時機器再買一份。換綁帳戶走 `venue_reset`(歸零、不看目標),不受影響。`references/strategy-code.md` 補 fork 換倉的規則。測試 `tests/check_rejoin_stale_state.py`;`tests/check_amounts_save_atomic.py` 的 fixture 改成先寫 strategy.py 再寫 state.json(跟真的跑一樣)。

## 1.1.125 — 2026-10-15(hotfix)

- **拿掉提領權限閘門(Wei 10-15)**:雲端網頁綁 OKX／BingX／Bybit 不再因 bridge venv 缺 `requests` 被誤拒(09-25 起每台雲端主機都會撞到,錯誤訊息還叫用戶「更新」);Binance 在雲端與聊天綁定不再拒絕有提領權限的 key(交易權限檢查保留;電腦版連接畫面的 Binance 檢查在外殼,隨 0.1.26 拿掉)。本機綁定時 lib 載入失敗新增 `LIB_BROKEN: …(真正原因)`,不再一律叫人更新。`lib/account_*.withdraw_enabled` 保留給舊版電腦版。

## 1.1.124 — 2026-10-15(desktop 0.1.25)

- **網頁對話一次附多個檔(0.1.25 多檔附件;`web_bridge`、`model_prefs`)**:poll 網址加 `&att=2` 宣告會收清單,api 只對宣告過的機器送 2 個以上的檔(其餘回 409 請用戶一次傳一個)。inbox 訊息有 `attachments` 就逐個落地,每個檔在訊息尾端補一行(成功「請先讀取」、失敗「接收失敗」,字跟單檔一樣),壞的元素(不是物件、解不開)只算那一個失敗、回合照跑;單檔的 `attachment` 照舊。落地時檔名的 `[`、`]` 換成 `_`(那行字用方括號包住,`]` 會提早收尾),消毒後是 `.`／`..` 算接收失敗;撞名加 `<秒>_` 後仍撞就秒數往後試(最多 5 次),全部撞到算接收失敗,不再覆蓋同名舊檔(含懸空的 symlink)。佇列 entry 改存 `attachment_names`,讀的時候也認舊的 `attachment_name`(換版當下 `web_queue.json` 裡的舊 entry)。雲端 DeepSeek 偏好遇到清單裡任一個是圖就這一輪改用 Sonnet(`model_prefs.resolve` 收一個檔名或清單,Telegram 照舊傳一個)。測試 `tests/check_web_bridge_multi_attach.py`。
- **策略邏輯(Wei 選 mockup A;0.1.25;`strategy_reporter`)**:每支策略的回報多一個 `logic` 欄:`{entry, exit, stop}`(各為字串陣列)／`{text}`／`null`。來源依序是策略檔的 `LOGIC` 字串常數(每行 `entry:`／`exit:`／`stop:`,全形冒號也收;沒前綴的行接上一條;一個前綴都沒有 → `{text}`;前綴都空當沒有)→ 檔頭 `# Logic:` 註解(前 2000 字;`#` 後至少兩個空白的註解行是續行;`[` 開頭是範本佔位當沒有)→ `null`;上限每條 300 字、每組 12 條、text 2000 字。`strategy_logic()` 是純函式,與電腦版 `shell/main.js` `stratLogic` 跑同一份 `tests/fixtures/strategy_logic.json`(`tests/check_strategy_logic.py`／`check_shell_strat_logic.js`)。`FIELDS` 加 `LOGIC`、`_FALLBACK_RE` 多一條三引號多行的 LOGIC 樣式(語法錯的檔也讀得到),api `openclaw/agent_pure.py` 鏡像同改(`tests/check_runtime_mirror.py`)。`logic` 不進 `_content_marker`(同 type／market:runtime 升級不重送整個機隊),所以沒改過的舊策略要等檔案下次變動才帶上這欄(manifest 每輪續命 api 那份,TTL 不會到期);api `/strategies/one` 整包存、沒有欄位白名單,不用改。

## 1.1.123 — 2026-10-15(desktop 0.1.24)

- **Windows refresh 峰值只在取樣期間真的讀到子行程時才記錄(稽核 P2)**:不到一次取樣就結束的 run 只讀得到啟動器的幾 MB,拿掉 200 MB 門檻後這個偏低值會被當預估、下次同時開太多支。`refresh_capacity.win_tree_peak_mb`:沒有讀到任何子行程回 None,什麼都不寫(保留上次的量測或預設 1.5 GB)。測試 `tests/check_stats_refresh_parallel.py`。

- **解除綁定後立刻重綁、存不了設定也啟動不了(Windows e2e 10-14 複測 Bug 14 P1)**:對帳器停掉後 heartbeat 還有 300 秒算「新鮮」,`contract_override_broken` 就去讀 `last_reconcile.json`——解綁時這份已經被收走,於是判成「下單程式不支援已設定的合約」,有台指期換合約生效中的存檔一律被拒(訊息還叫人更新),而「啟動下單」又要先存。修:①`reconciler_presence.heartbeat_live`:heartbeat 新鮮**而且**比 runtime 的停止記號(`state/reconciler_stop_mark`)新,才算在跑;`absent()` 與 `portfolio_reporter._reconciler_view` 都改用這條,停止記號比最後一拍新=確定停了。②`contract_override_broken` 只認正面證據:在跑**而且**它自己的快照在、快照裡沒有 caps 才算舊碼;快照不在(解綁收走、新行程還沒寫)改看磁碟 lib。沒換合約的存檔本來就不碰換合約那道(`changed` 為空);擋住它的是「已生效的換倉在舊碼上」那道防呆,修好之後只在真的看到舊碼時才擋。③(P3)Windows 峰值不再設 200 MB 門檻(子行程樹量對了,實測 130–174 MB);子行程樹走訪失敗時不記錄(不再拿啟動器的值當量測)。④(P3)`SAVE_FAILED` 訊息改全形標點。測試 `tests/check_contract_switch_stopped.py` R 段(解綁→立刻重綁→存檔成功→不擋啟動;報告端兩半各自釘住)、`tests/check_stats_refresh_parallel.py`。

- **存設定回滾的稽核 P2 兩條**:①回滾時「檔案是不是已經是原樣」那一讀也在 try 裡:讀檔被擋(Windows 共享衝突)算回滾失敗、照規則發警報(第一次存檔＝HALT＋`settings_unsafe`),不再悄悄略過;②`tests/check_reconciler_holds.py` 釘住「沒有權限探測 pid 不算寫入者不在」,hold 保留。測試 `tests/check_amounts_save_atomic.py` §6、`tests/check_reconciler_holds.py`。

- **存下單設定全有全無的稽核 P1／P2(audit-amounts-atomic-2026-10-15)**:①第一次存檔鏡像寫失敗後刪 config 改成跟 `atomic_file.replace_retry` 同一套退避重試(Windows 讀檔中的共享衝突);②任何回滾還是失敗就發警報,每次存檔一則:留下一份沒有鏡像、會被拿去下單的 config(第一次存檔或沒有鏡像的舊機器)→ HALT(source `settings`,平台把這條 halt 壓成 P3)＋機器事件 **`settings_unsafe`**(P1);其餘情況鏡像仍是舊的、錢沒有風險 → **`settings_rollback_failed`**(P2)。沒被這次存檔改到的檔不還原、不報。平台要先上(api 82479291 登記兩型與文案,不認得的機器型別會被 ack 後丟掉);canon `notifications.md` §3 機器側表加兩列。③hold 檔分開:存檔用自己的 `state/execution/hold.amounts`(內容 `<pid> <epoch>`),不再碰工作區更新的 `hold`;workspace lib 的 `manager/reconciler._update_hold` 改成認每一個 `hold*`(暫存檔除外),寫入者的 pid 已經不在就立刻清掉(原本要等 15 分鐘,期間連出場都不做),沒有 pid 的照舊等年齡上限。舊的對帳器只認 `hold`,配新 runtime 時存檔沒有 hold、照舊只是「中間那輪讀到舊鏡像」的安全方向。測試 `tests/check_amounts_save_atomic.py` §4／§6、`tests/check_reconciler_holds.py`。

- **存下單設定改成「全部成功或全部不動」(Windows e2e 10-14 C4 P1;`_save_amounts_all_or_nothing`)**:對帳器的金額、路由、合約是從 UI 鏡像讀的(lib/portfolio.load_portfolio_config 以鏡像覆蓋 config),舊順序「鏡像先、config 後」在 config 寫失敗(WinError 5)時留下新鏡像——頁面說沒接受、對帳器照新金額下單(實測 DOGE 66,000→67,000 送了 1,000 的買單)。改成:換倉紀錄 → config → 鏡像最後;任何一步失敗就把已寫的(config、換倉紀錄)還原成存檔前的樣子(第一次存檔的 config 直接刪,免得沒有鏡像時 config 自己被拿去下單),回新碼 **`SAVE_FAILED`**(`SAVE_FAILED: 設定檔暫時寫不進去(檔案正被占用),這次什麼都沒改——請再存一次`,不再把英文路徑丟給用戶)。換倉紀錄自己的拒絕碼照舊。三次寫入期間掛 `state/execution/hold`(對帳器 `_update_hold` 認的那把,工作區更新用的同一把),對帳器不會讀到寫一半的設定;config 的 mtime 之後仍是新的,解除後那一輪照跑;別人掛著的 hold 不動。舊 P2-2「鏡像先寫」的唯一理由(config 觸發的那一輪會讀到舊鏡像)由 hold 取代。解綁、憑證移除的鏡像寫入順序不變(它們只會減少交易)。另(P3):Windows refresh 峰值量到 3 MB 是因為量的是 venv 的 python.exe 啟動器,改成每次取樣把整棵子行程樹(Toolhelp32 列舉)的 PeakWorkingSetSize 取最大。測試 `tests/check_amounts_save_atomic.py`。

- **`NEEDS_ROUTING` 閘門改成任何沒路由的成員都擋,金額 0 也算(稽核 P2)**:沒路由的成員會讓 lib/portfolio 把它交易的標的整個凍住,金額 0 的那支跟有路由的成員共用標的時,有路由那支的出場也會被凍住;存一次下單設定就全部路由好,所以啟動前一律要求先存。訊息照舊點名每一支。測試 `tests/check_unbind_rebind_account_state.py`。

- **解綁保留成員的稽核 P1:重新綁定後沒先存設定就按「啟動下單」會把部位平掉(audit-unbind-keep-2026-10-14)**。兩層一起修:①workspace lib(同批 `2026-10-14-r`):`amounts` 裡、路由是空字串的成員是「暫時沒有交易所」,不是「移除」——`aggregate_portfolio` 把它交易的標的(Type A 依合約、Type C 每個權重、沒 state 時看 stats／SYMBOL)標成 gated＋`unrouted: [名]`,`reconcile` 對這些標的兩邊都不動:不平倉、不開倉,帳本模式與帳戶讀數模式都一樣;快照的 target 那一列帶 `unrouted`。不在 `amounts` 的照舊平倉。②runtime 閘門:有交易所綁著、而有金額 > 0 的成員沒有路由時(mirror 為準),`resume`／`resume_wait` 在清 HALT 之前、`_restart_reconciler`(restart_reconciler、開機後啟動、電腦版)在起任何行程之前拒絕,新碼 **`NEEDS_ROUTING`**(`NEEDS_ROUTING: 「名」還沒有對應的交易所——請先到策略組合存一次下單設定,再啟動下單`)。存一次下單設定(繼承唯一綁著的交易所)之後照常啟動、照常下單。測試 `tests/check_unrouted_member_hold.py`(兩種模式、共用標的、移除照平、路由後照下)、`tests/check_unbind_rebind_account_state.py`(三條啟動路徑都擋、存檔後可啟動)。 訊息照 NOT_TXF 的格式,沒路由的每一支都點名(`NEEDS_ROUTING: 「a」、「b」 還沒有對應的交易所——…`)。另外(P2,Mac 實測):存下單設定時把不在 amounts 裡的策略的 `asset_specs` 修剪掉,但只在快照(`last_reconcile.json` 的 actual 與 ledger)上那個標的已經沒有部位時才剪——它的移出平倉要用那份 spec 計價(模擬盤沒有 contract_value 不收);快照讀不到、或策略資料夾在但看不出標的時保留,等之後的存檔再剪;資料夾已刪的直接剪。測試 `tests/check_amounts_president_symbol.py`。

- **存金額時擋「市場和交易所不符」(`_cmd_amounts`;同 workspace 2026-10-14-q)**:群益比照統一,標的看得出來而且不是 TXF／MXF／TMF(加密貨幣、台股…)或是投資組合(Type C)就拒絕;台指期／個股期貨／台股策略(`strategy_reporter.strategy_market`)存到加密貨幣交易所(venue_traits `perp`)也拒絕。統一照舊回 `NOT_TXF`;群益與反方向是新碼 **`MARKET_VENUE`**(`MARKET_VENUE: 「名」…`,同 TYPE_B／NOT_TXF 的格式,頁面要補一句)。上一條把群益的 Type C 也回成 NOT_TXF,改成 MARKET_VENUE(頁面的 NOT_TXF 句子寫死「統一期貨」)。模擬交易照現有規則不判;標的或市場看不出來(自備資料)不判。整筆拒絕、什麼都不寫。測試 `tests/check_amounts_president_symbol.py`。

- **解除綁定交易所不再清空策略組合(Wei 10-14;`_cmd_credentials_remove`)**:全部解綁、對帳器確認停住時,只把 `exchanges` 每一項清成 `""`(UI mirror 同樣、從 mirror 自己改,不從 config 抄);`amounts`、`contracts`、`asset_specs`、legacy `weights` 保留。照舊:先停對帳器、停不住就整份不動、`_mark_reconciler_stopped`、`_park_account_state`、Type B cron 清掉、HALT。保留的 Type A／C 成員(金額 0 也算)照常排程算訊號(10-13「選著的照算」),沒有路由所以不會下單。重新綁定不會自動路由也不會啟動對帳器:路由要等下一次下單設定存檔(`_cmd_amounts` 繼承那唯一綁著的交易所),交易要等用戶按「啟動下單」(stop mark＋HALT 都還在)。刪除策略:沒有任何交易所綁著、而且這支在 config 與 mirror 都沒有路由時不再擋,刪檔的同時把它從 mirror 與 config 的 amounts／exchanges／contracts／asset_specs／weights 拿掉(其餘拒絕全部通過後才動);綁著任何交易所、或還有路由時照舊擋。**同時修兩支在 integ 上已經紅的測試(都是 -o／-p 那兩顆造成的,當時跑測試的腳本把 `basename` 的結束碼當成測試的,紅了也記 0)**:`refresh_capacity.write_cost` 改走 `atomic_file.replacing`、`demote_oom` 的 /proc 寫入列進 `check_runtime_atomic_file` 的 WRITE_REVIEWED;`check_stats_mtime_consumers` 的允許清單把 `_refresh_live_stats` 換成拆出來的 `_sweep_members`。測試 `tests/check_unbind_rebind_account_state.py`(保留／清路由／停住／重綁不啟動不路由／刪除三種情況)、`tests/check_signals_without_venue.py` §4、`tests/check_paper_scenarios.py` TC-12。

- **更新績效同時跑的稽核 P2 四條(audit-parallel-refresh-2026-10-14)**:①Windows 剩餘記憶體改取「實體可用」與「commit 剩餘(ullAvailPageFile)」兩者較小(Windows 不 overcommit,commit 用完時失敗的可能是對帳器);②開執行緒失敗時把那支的名額與 `_PERF_PENDING` 還回去、記成 failed EXIT,其餘照跑(原本名額會永久洩漏,sweep 每次等到期限);③測試釘住 refresh 子行程的 `oom_score_adj` 是 1000(任何平台驗寫入的值,Linux 另驗真的子行程讀到 1000);④報告前的 sweep 整輪期間暫停按鈕批「新的」啟動(`_RefreshSlots.pause_shared`,已在跑的照跑完),按鈕一直進來不會再把 sweep 餓到期限;按鈕批最多被延後 sweep 的預算(600 秒)。測試 `tests/check_stats_refresh_parallel.py`。

- **存金額時,路由到統一或群益的投資組合(Type C)策略一律擋下(`_cmd_amounts`)**:原本 `NOT_TXF` 只看 SYMBOL,Type C 的 stats.json 沒有 symbol,所以被放進去。現在判定為 Type C(`_strategy_is_portfolio`,讀不到照舊 fail-open)且交易所是統一或群益時,整筆拒絕、什麼都不寫,沿用錯誤碼 `NOT_TXF`(頁面已經把它翻成句子),訊息寫明是投資組合、哪一家;金額 0 也擋(同其他成員)。測試 `tests/check_amounts_president_symbol.py` 加兩家各兩種金額。

- **`stats_refresh`(更新績效)改成同時跑幾支(Wei 10-14;新模組 `runtime/refresh_capacity.py`,只用標準庫)**:按鈕／chip 排進來的那批,每啟動一支前重新判斷能不能再開一支——同時在跑的少於 min(4, CPU 核心數 // 2),而且「剩餘記憶體 − 預留 1 GB − 在跑那幾支還可能長的量(預估 − 目前用量)」≥ 下一支的預估;一支都沒在跑一律可開;剩餘記憶體讀不到就一次一支。剩餘記憶體:Linux `/proc/meminfo` MemAvailable、macOS `vm_stat`(free + inactive + speculative)、Windows GlobalMemoryStatusEx。每支的預估是它上次 refresh 子行程的峰值(`strategies/<name>/.perf_cost.json` 的 `peak_mb`;POSIX 用 `os.wait4` 拿那一個子行程自己的 ru_maxrss,Windows 讀行程 handle 的 PeakWorkingSetSize,Windows 量到 < 200 MB 當成量到的是啟動器、照沒紀錄算),沒紀錄 1.5 GB;同一個檔也記這支成功那次花了幾秒。順序:上次花得短的先跑,沒紀錄的排最後、照送來的順序。Linux 上 refresh 子行程的 `oom_score_adj` 設 1000,記憶體真的不夠時核心先砍它、不會砍對帳器;其他平台估錯只會變慢。單一鎖改成 `_RefreshSlots`(共享＝按鈕那批、獨佔＝報告前的 sweep):sweep 照舊一次一支、有預算、遇到有人在跑就跳過;BUSY、`_PERF_PENDING`(同一支不會同時跑兩次)、`perf.refresh` 狀態、600 秒／15 分逾時都照舊。子行程改用 Popen＋暫存檔收輸出(輪詢期間不會卡在管線)。測試 `tests/check_stats_refresh_parallel.py`。

- **reconciler_presence 稽核 P2 兩條**:①heartbeat 門檻只定義一次——`HEARTBEAT_STALE_S` 在 `reconciler_presence`,`portfolio_reporter` 從那裡 import(原本兩邊各寫 300);②`tests/check_sched_bash_guard.py` ③ 加 `REVIEWED_PATH_ONLY`:reconciler_presence 的豁免只涵蓋字串路徑,它若 import 閉包裡任何模組(command_listener、下單 lib…)照樣紅。`tests/check_contract_switch_stopped.py` 補「電腦版 daemon 沒登記 supervisor 時,停止狀態下 `can_switch_contract` 為 false、換合約存檔被拒且不寫檔」。行為不變。

- **對帳器在不在的判斷搬到新模組 `runtime/reconciler_presence.py`(只 import 標準庫),修 `tests/check_sched_bash_guard.py` ③ 自 b937ee5 起的紅**:那顆讓 `portfolio_reporter.can_switch_contract` 在函式內 `import command_listener`,③ 把「import command_listener 的模組」都算進「能下單／平倉／換 key」閉包,於是 portfolio_reporter 與 import 它的 account_reader、file_watcher、report_runner、telegram_bridge、turn_slots 一起被要求擋。查過不是真漏洞:command_listener 匯入時沒有副作用(control/updater 每輪都 import 全部 runtime 模組),reporter 只呼叫唯讀的在不在判斷;但「reporter 不依賴指令入口」這條邊界是守門測試賴以成立的前提,所以改 code 不改清單:`lock_file_free`／`update_hold_fresh`／行程清單掃描(`_reconciler_script`、`_runs_reconciler`、`_proc_supervised`、Windows 解析)與 `absent()` 搬過去,command_listener 原名 re-export(測試照舊 patch 得到),`reconciler_absent()` 改成薄包裝;portfolio_reporter 直接用 `reconciler_presence`,電腦版 daemon 多在 `reconciler_presence.LOCAL_HOST` 登記 supervisor(雲端 timer 獨立跑 reporter,照舊掃行程清單)。新模組列進 ③ 的 REVIEWED(字串 `manager/reconciler.py` 只拿來認行程,不執行)。行為不變。
- **Windows:狀態檔寫入遇到 WinError 5 改成退避重試,統一開通寫狀態失敗不再卡在「確認中…」(第二台 Windows 測試機 10-14 實機:「切到測試主機」寫 `state/president_connect.json` 時 `os.replace` 被拒、Defender 吃滿 CPU;`atomic_file`、`president_connect`)**:①`atomic_file.replacing` 預設的 replace 改成 `replace_retry`:Windows 上遇到 PermissionError 退避 50–500ms 共約 1.25 秒再試,用完仍失敗才拋;POSIX 照舊單次。runtime 每個 `replacing` 寫的狀態檔一次涵蓋(`president_connect.json`、`capital_connect.json`、`local_status.json`、`heartbeat/command_listener`、`account.json`、config 鏡像等);`telegram_pairing.replace_retry` 因此拿掉,`capital_connect._write_vault`(自己的隨機暫存名)也改走它。lib 端同一套在 workspace 的 `lib/winreplace.py`(lib 不能 import runtime,兩邊各一份,延遲表測試釘成一致)。②統一開通的步驟結束(Deferred cleanup)改成一次寫:清掉 `busy`、步驟留在 running／importing 的段落標 failed `INTERRUPTED`(與 `_sweep_interrupted` 同一段 `_end_step`)。狀態檔讀不到(只有檔案不存在才算沒事)或重試後仍寫不進去時鎖照樣放掉,另起一條(同時只有一條)背景執行緒每 2 秒重跑 `_sweep_interrupted`(以 5 分鐘 deadline 為限),每輪只試一次 replace、持鎖只有毫秒級,寫得進去就清;那時已有新步驟拿著鎖就不動。步驟正常結束這條路不再刪 `president.pfx`(兩次寫入都失敗時 cert 會卡在 importing,旁邊那張可能還是正在用的舊憑證),刪檔只留給「步驟被殺」的 sweep。lib 端每個 import `winreplace` 的檔在找不到它時退回 `os.replace`(更新到一半的 workspace 照樣能下單、停止下單)。原本 cleanup 寫失敗會讓磁碟上的 `busy` 留著,畫面停在「確認中…」最久 25 分鐘、重試鈕被藏住,而 `_sweep_interrupted` 要等下一個指令才跑。`lib/winreplace.py` 加進 `agent_turn.SECRET_CODE_FILES`(四支碰 vault 的檔都 import 它,agent 改它就能在它們裡面跑)。群益(`capital_connect`)只拿到①,cleanup 形狀相同但沒改。測試 `tests/check_win_replace_retry.py`(新)、`tests/check_runtime_atomic_file.py` 審過清單拿掉兩條。

- **Windows 電腦版:對帳器當機重啟時子行程沒在時限內拿到鎖,不再永久停住(第二台 Windows 測試機 10-14 實機;`local_daemon.ReconcilerSupervisor`,自 desktop 0.1.5 起)**:`_confirm_child_lock` 失敗會把 `_proc` 清成 None,而 `tick()` 把 None 當成「沒事做」直接 return,所以 CPU 被吃滿(Windows Update／Defender)時一次拿鎖逾時就變成 `wanted:true, running:false` 停到用戶手動啟動,原因只寫 stderr、`reconciler.log` 看不到。`tick()` 改成「想要跑、沒有活著的子行程」一律照當機重啟的節奏(`RESTART_DELAY_S`)重試,`respawn_if_running` 停了舊的卻起不來的那條同病一起收。防雙行程:放棄的子行程先關 stdin 再 kill,`wait` 逾時(還活著)就留在 `_proc`,活著期間 tick 絕不起新的;venv launcher 底下的直譯器若在被放棄後才拿到鎖,重試在 `_free_lock` 被拒、等它見 EOF 離開後才起。重試時等子行程拿鎖改在 supervisor 鎖外等(每次探鎖才進鎖、子行程被別人換掉或停掉就放手),按停止與狀態檔不再被慢子行程卡住最久約 15 秒。失敗原因寫進 `reconciler.log`,同一原因只記一次、恢復時記一行;不新增通知發送點(電腦版 `wanted && !running` 已畫「異常停止」)。手動 `restart_reconciler` 失敗照舊回錯誤、不自動重試。測試 `tests/check_local_daemon_windows.py` 加拿鎖逾時後恢復、被殺仍活著時不起第二支、慢子行程晚拿到鎖時重試被拒、重試等待中按停止不再起來、等鎖中按停止立刻回、合約閘門擋下只記一次;假子行程改成 spawn 後才開始輪詢拿鎖(原本建構時就起計時器,CPU 吃緊時會在 Popen 前搶到鎖,是既有隨機紅的來源)。

- **按了「停止下單」(HALT、對帳器還在跑)也能換合約(Wei 10-14 拍板;設計 §7.5)**:查證 HALT 只擋加倉腳、減倉與平倉照送(`lib/portfolio.reconcile` 的 `is_entry`),所以 HALT 中換倉原本會「平了舊的、沒開新的」。workspace lib(同批 `2026-10-14-g`)改成 HALT 期間只留住換倉策略那一份:把它的份量(amount × position,按 cv_to／cv_from 換算,這支策略的份量不為 0 時至少 1 口、方向照原號,1 TXF 換 1–9 TMF 才不會取整成 0)算回舊合約、從新合約拿掉,各合約加總後取整,舊合約的目標再夾在「正常目標」與「帳本部位」之間(留住量不超過帳上實有)(`_halt_rollover_targets`;本輪中途才 HALT 的單也照這個目標重算),所以別支策略在新舊合約上的出場、以及換倉策略自己訊號轉空手的出場都照送,只有「因換合約才要平」的那部分等到按啟動;紀錄讀不出來時整個台指期家族都凍住,並在 `rollovers` 帶 `state: record_unreadable`(不新增通知發送點);取消勾選的換倉(`to` null)只是平倉,照 HALT 規則照送。按啟動解 HALT 後照先平後開走;`restart_reconciler`／開機後啟動不解 HALT 的那種啟動也一樣,不會只平不開。快照 `caps` 多 `rollover_halt_freeze`,`last_reconcile.rollovers[].state` 多兩個值 **`halted`**、**`record_unreadable`**。runtime:`_cmd_amounts` 在 HALT 中改成只要「會交易的那份碼」能凍住就收(`portfolio_reporter.can_hold_rollover_in_halt`:在跑看快照 caps 有 `rollover_halt_freeze`,確定沒有行程看磁碟 lib),寫 contracts 與換倉紀錄;只有舊碼才回 `CONTRACT_HALTED`(訊息改成請先更新)。啟動閘門 `_contracts_start_block` 加一條:HALT 存在、有未完成且要開的換倉、磁碟 lib 不會凍住 → 拒絕啟動。測試 `tests/check_contract_switch.py` H1–H11(含小換倉最少 1 口、留住量不超過帳本、別支策略出場、自己轉空手、新合約上別人出場、本輪中途 HALT)、R6 改期望,`tests/check_contract_switch_stopped.py` 加 HALT 收件與啟動閘門。

- **下單停止時也能換大小台(Wei 10-14 拍板;設計 `.claude/output/backend/txf-contract-switch-design-2026-10-13.md` §7)**:`portfolio_reporter.can_switch_contract` 在 heartbeat 過期時不再一律 false——`command_listener.reconciler_absent()` 證明「確定沒有對帳器行程」時改看磁碟 lib 的標記。雲端判定三條件:行程清單(Linux `/proc`、Windows Win32_Process,含有 supervisor 的)沒有任何 `manager/reconciler.py`、`state/reconciler.pid` 單例鎖搶得到(搶到即放;那一瞬間正在啟動的對帳器以 75 結束,`start_reconciler.sh` 10 秒後安靜重試)、沒有新鮮的 `state/execution/hold`;另外 heartbeat 新鮮一律算有行程。電腦版:`local_daemon` 的 `ReconcilerSupervisor.idle_for_sure()` 在 supervisor 自己的鎖內判(不想要跑、沒有活著的子行程、`local_reconciler.lock` 與單例鎖都空),不會跟自己的 spawn 撞(local_daemon 對 75 不是安靜重試:記一行 note、`restarts` +1,`restarts >= 5` 外殼畫「down」——所以這條路不在 spawn 進行中搶鎖)。行程清單讀不到、鎖被佔、heartbeat 過期但行程可能在,一律 fail-closed。HALT 時只有對帳器可能在跑才回 `CONTRACT_HALTED`(沒有行程時啟動下單會先解 HALT 再啟動,換倉整段照跑)。啟動閘門 `command_listener._contracts_start_block()`:有金額的換合約生效中而磁碟 lib 沒有 `execution_symbol` 標記(lib 被回滾)時,`_restart_reconciler`(resume／resume_wait／restart_reconciler／開機後啟動)與 `local_daemon` 的 spawn(含當機重啟)一律拒絕啟動、回 `CONTRACT_NEEDS_UPDATE`(電腦版同一個原因只記一次 note)。回報欄位語意不變(仍是「現在能不能存換合約」),停止狀態下也會回 true。測試 `tests/check_contract_switch_stopped.py`(真的另起行程持鎖)。

- **台指期策略換執行合約(大台／小台／微台;Wei 10-13 拍板、設計 `.claude/output/backend/txf-contract-switch-design-2026-10-13.md` §契約;`command_listener._cmd_amounts`、`portfolio_reporter`)**:`amounts` 指令多一個選填 `contracts: {策略: TXF|MXF|TMF}`,與 `amounts` 同一次原子儲存(口數沒有合約就沒有意義)。沒帶 = 保留已存的(修剪到這次的成員);帶了 = 整份,只存跟策略 SYMBOL 不同的那幾支,鏡像 `amounts.ui.json` 同步帶 `contracts` 鍵(UI 權威,同 amounts;鏡像沒這個鍵時 lib 保留 config 的,絕不當 `{}`);憑證移除的鏡像更新原樣帶過去、全部解綁清成 `{}`。`asset_specs` 改用生效合約查(換合約後有金額的那次儲存重寫 spec)。儲存前拒絕、什麼都不寫:`CONTRACT_NEEDS_UPDATE`(合約有變一律要對帳器在跑且快照帶 caps,heartbeat 過期 fail-closed、不看磁碟;已生效的換倉只在有舊碼證據時擋)、`CONTRACT_EXPOSURE_MISMATCH`(新口數×新每點價值與舊口數×舊每點價值,在四捨五入與最少 1 口的範圍外就拒;換合約與改口數要分兩次存)、`BAD_CONTRACT`、`NOT_TXF_FAMILY`、`CONTRACT_TYPE`(Type B／C),以及合約有變且這次金額 > 0 的換倉(上次金額 0 也算):`CONTRACT_HALTED`(HALT 中只會平不會開)、`CONTRACT_GATED`(新舊任一合約上有等新訊號的策略)、`CONTRACT_PARKED`(統一新舊任一合約有未認領的委託,或紀錄檔讀不出來)。回報新增頂層 **`can_switch_contract: bool`**(`portfolio_reporter.can_switch_contract`:對帳器 heartbeat 新鮮且它自己快照的 `caps` 含 `contract_override` 才 true,沒在跑一律 false;api 只在這欄為 true 時收 `contracts`),`downtime_pause` 每列的 key 改用生效合約(`execution_contract`,lib 的 runtime 複本,測試逐格比對)。存檔時另寫 `state/contract_rollover.json`(`{策略: {from, to, at, id}}`,runtime 是唯一寫入者,寫在鏡像與 config 之前,寫不進去整筆拒絕;換第二次 from 不變、換回原合約就刪;取消勾選保留、`to` 變 null,有覆寫的成員取消勾選另記 `{from: 該合約, to: null}`,重勾再換從 from 起算;lib 判完成後只在 `state/contract_rollover_done.json` 記 id,runtime 把對得上 id 的當作已完成;紀錄或完成檔讀不出來時,會改紀錄的存檔回 `CONTRACT_RECORD_UNREADABLE`、檔案不動,金額設 0 照存)。換倉本身在 workspace lib(同批 workspace 版本):先平後開,只有換倉紀錄的新合約要等舊合約平完(高於目標或方向相反,在 gate／pending 過濾前判),其他合約與策略照常;這輪 config 已把策略放在新合約、舊合約平完、不在 seed pending、帳本不在等 baseline 才算完成,`last_reconcile.rollovers` 帶換倉中／等待中狀態。測試 `tests/check_contract_switch_runtime.py`(lib 端 `tests/check_contract_switch.py`)。

- **雲端統一期貨開通改成「憑證先於帳密、登入全由用戶按」(`president_connect`;Wei 10-13 拍板,設計 spec cloud-president-upload §6)**:①`president_pfx` 只做本機檢查(憑證密碼開得開、沒過期、issuer 標記)、存成 `credentials\president.pfx`、密碼進 vault,**不再自動登入**(原本匯入後自動在測試主機登入一次——那要先有帳密,新順序帳密在憑證之後);上傳成功順便把 `probe` 段清回 idle(舊憑證通過的登入不代表新憑證)。②`president_pfx_key`／`president_pfx` 不再要求先綁帳密(NOT_BOUND 拿掉):帳密還沒綁時 vault 只放憑證密碼,之後的 `credentials` 綁定把它與憑證一起留下(原本「不是同一帳號就刪憑證」的規則改成「別的帳號才刪、沒帳號的留」)。`president_probe`／`president_finish` 補 NOT_BOUND 閘(原本沒綁就跑 worker,回 no_credentials)。③狀態檔新增 `creds_saved: bool`(綁完帳密為 true;web 畫「期貨帳號與交易密碼」那列)與 `test_skipped: bool`(雲端 `president_host {"env":"live"}` 在沒有成功測試單時直接切正式 = 跳過測試段,與電腦版 `_local_host` 同一套規則;從跳過回來時只有 `{"env":"test"}` 是只切不 probe,`{"url":…}` 一律真登入——雲端與電腦版同改;同帳號重綁帶 test URL 也清 `test_skipped`,不變量 skipped ⇒ live)。⑤(既有坑)`_sweep_interrupted` 看到 `cert` 卡在 importing 順手刪掉剛落地的 pfx:上傳在寫完 pfx、還沒寫 vault 就被發版殺掉,不留「新憑證配舊密碼」給下一次登入花掉統一一次。④`president_pfx_local` 退役:web 不再送,指令保留給舊版 web 應答(同樣不再登入)。測試 `tests/check_president_connect.py` §3／§5／§7 改契約、`tests/check_president_testhost.py` 加 §7。
- **回報加每支策略的金額計價幣 `quote_ccy`(設計師單位定稿 0124-review §3.1 第 2 層;`portfolio_reporter.quote_ccys`)**:頂層 `quote_ccy: {策略名: 幣別 | null}`,涵蓋下單設定勾的每一支(含還沒有 state.json 的)與每支有 state.json 的。市場由 `strategy_reporter.strategy_market` 判(看策略引用的 lib.data 價格函式):台股／台指期／個股期貨回 `TWD`、美股回 `USD`;加密依交易對尾碼 `USDT`／`USDC`／`FDUSD`／`BUSD`(Type A 取 state.json 的 symbol,沒有就取檔案的 SYMBOL;Type C 取 weights 每個 key,一致才回、混幣回 null)。只寫 `USD` 的尾碼(BTCUSD)回 null:workspace 沒有任何幣本位下單路徑,說它是 BTC 是猜。全球期貨、自備資料、混市場、讀不到檔都回 null。依 strategy.py 的 (mtime, size) 快取 ast 結果。測試 `tests/check_report_quote_ccy.py`。
- **沒連交易所也照常算訊號(Wei 10-13 拍板;`command_listener._run_scheduler_cycle`)**:Type A／C 的排程不再等 `.env` 有綁交易所——下單設定裡勾了的策略(`amounts` 的 key,含 0 元)每分鐘照常起 `wait_for_bar.py`、寫 `state.json`,策略組合頁沒連交易所也看得到最新目標部位。只算訊號:tick 只寫 state.json;把訊號變成單的只有對帳器,它只由「啟動下單」啟動、沒綁時自己整輪跳過(`manager/reconciler._venue_bound`),沒金鑰也簽不出單。唯一照舊不算的情況是新的 `_signals_frozen()`:沒綁、而對帳器的 heartbeat 比最後一次確認停止新且在 `RECONCILER_ALIVE_S`(300 秒)內——也就是全部解綁時停不住對帳器、成員與路由刻意留著(「membership kept」)的那台:倖存的對帳器還握著路由,HALT 不擋減倉,台灣券商的登入快取活得比金鑰久,而它自己的沒綁閘在綁定清單讀不到時是放行的,所以訊號停在解綁當下,直到那支對帳器不在了才恢復(轉態各記一行 log)。對帳器空轉時也寫 heartbeat、雲端 systemd 會一直拉起它,所以實務上出口跟以前一樣是重綁後啟動下單,不會自己恢復。`_bound_venue()` 留著,繼續管停機暫停回報、排程報告前的績效 sweep、電腦版帳戶讀取。Type B(crontab,自己下單)不動:全部解綁照舊清掉、排程迴圈從不碰它。全部解綁且確認停止時成員照舊清空(之後在沒綁的狀態重新勾選就會算)。電腦版與雲端同一段 code。沒綁的機器因此會開始出現策略 crash／K 棒沒到／排程器出錯三條 P2(訊號本身的健康,通知規則未改)。凍結時寫 `state/signals_frozen.json`(`{since}`,依檔案狀態同步、不靠行程記憶),`portfolio_reporter.build_report` 多一欄頂層 **`signals_frozen: {since, pending} | null`**——`pending` 是勾了但完全沒有 state.json 的策略(凍住後才勾的,`states` 裡沒有那一列),頁面要畫成「還沒有訊號」,不能畫成 0;已有的列保留凍結當下的值與 updated_at。睡眠醒來／時鐘往前跳之後 `SIGNALS_GAP_GRACE_S`(120 秒)內,過期的 heartbeat 仍算活著(倖存的對帳器也剛醒,幾秒內會再打)。`_restart_reconciler` 沒綁時不啟動、回 `no venue bound — reconciler not started`(resume／resume_wait／restart_reconciler／重開機停止後的啟動都經過它;重開機停止記錄照樣由啟動下單解除),否則空轉對帳器的新 heartbeat 會把訊號凍住。workspace 端 `manager/reconciler._venue_bound()` 改 fail-closed(要用戶「更新」才拿到,所以 G8 一直留著):`.env` 有金鑰對(同 runtime 的配對規則,複製成 `_env_venue_ids`)且綁定清單讀得到時也列著那家才算綁;清單讀不到只看 `.env`;判斷出錯當沒綁、這輪空轉。測試 `tests/check_signals_without_venue.py`(真的跑一輪 tick,雲端與電腦版模式各一次;列舉 lib 下每個 order_／account_／*_worker／*_vault／president_quote 模組都沒被載入、沒開 socket、沒帶 BLAVE_TW_BROKER;停不住時凍結、回報欄位、睡眠寬限、過期後恢復;沒綁時三條啟動路徑都不起對帳器)、`tests/check_reconciler_idle_gate.py` 改寫成清單×.env 18 例(舊碼紅 7 條)。
- **部位的開倉均價、未實現損益、保證金、槓桿帶進 account.json(Wei 10-13 排進 0.1.24;`account_reader._norm_positions`)**:list、合約(`unit: contracts`)、dict 三種形狀都把 `mark_price`、`entry_price`、`unrealized_pnl`、`margin`、`leverage` 照原值帶出(不乘 mark,`size` 語意不變);`None`／NaN／inf 那一欄**不輸出**,頁面把缺欄當「—」;`mark_price` 是 0 或列上帶 `mark_estimated`(lib 拿開倉價頂替)時也不輸出——那個值只拿來算 `size`。值來自 workspace 的 `lib/account_*.get_positions`(同批 workspace 2026-10-13-i,同一支持倉 call、不多打 API);舊 lib 配新 runtime 只多一個 `mark_price`,新 lib 配舊 runtime 照舊只有 `side`／`size`,誰先到都安全。契約在 `.claude/output/backend/split-positions-data-gap-2026-10-13.md` §6。測試 `tests/check_position_detail.py`;`check_drift_band.py` B3 的期望值多 `mark_price`。
- **Codex 引擎:用戶 `~/.codex/config.toml` 已有照 BYO 接入頁寫的 `[mcp_servers.blave]` 時照樣掛電腦版那條(`codex_engine.mcp_attach`;uid 30191 10-13 實機:撞名就不掛 → Codex 載入用戶那份沒標 approve 的 → exec approval never 把每次 `mcp__blave` 拒掉)**:只在 user 層(Codex 自己的解析:`CODEX_HOME`,Windows 走 `FOLDERID_Profile`、其他 `$HOME`)、http 型、url 逐字等於 `BLAVE_MCP_URL`、key 全在白名單(url／http_headers／timeouts／approval／`enabled=true`)時視為可遮蔽,完整掛載——bearer 覆寫用戶 http_headers 的 Authorization,連線用電腦版的碼(live 0.146.0／0.155.0-alpha.9.2／0.162.1／0.163.0-alpha.9 驗過);workspace／managed 層同名、stdio、白名單外 key 一律照舊不掛,`blave_browser` 不比照。真的不掛時 prompt 多一段規則讓 agent 告訴用戶原因與修法(只帶路徑,不帶 entry)。讀 config 的 except 補 `ValueError`(非 UTF-8 檔不再讓整輪失敗);`mcp_server()` 刪除。`desktop-win.yml` 用隨包 python 在真 Windows 驗 `_windows_profile_dir()`。測試 `tests/check_codex_engine.py`、`check_codex_mcp_live.py` case 4。

## 1.1.122 — 2026-10-13(desktop 0.1.23)

- **Windows 的 Codex 引擎一律帶 `-c windows.sandbox="unelevated"`,不再讓步給用戶 config.toml(`codex_engine._windows_sandbox_flags`;Wei 10-12 拍板)**:Codex 桌面 app 會替用戶在 `~/.codex/config.toml` 寫 `[windows] sandbox = "elevated"`,而 elevated 在 2026-10 上游壞掉(openai/codex #52179、#52415:沙盒 helper 重整 ACL 碰到 app 自己鎖住的檔,`setup refresh had errors`,之後每條指令都被拒;uid 30191 10-12 實機就是這樣);unelevated 本來就是給沒設定的人用的模式,現在有設定也蓋。`-c` 蓋過 config,所以只改旗標、不動用戶的檔。讀 config 那段(`_sandbox_set`、profile 解析)拿掉;`shell/winsandbox.js`(elevated 的 ACL 補授權)留著不動。macOS／Linux 的 argv 不變。測試 `tests/check_codex_engine.py` 4c 改成釘「有 elevated 設定也照回 unelevated」。
- **電腦版狀態檔跟著機器走、不等定時重算(Wei 10-12 觀察:選策略／存金額的 ack 只代表寫進設定檔,畫面要等定時重算才對得上;`local_daemon`)**:①`_status_loop` 拿掉 dirty 之後的 8 秒冷卻與「再看一眼」——每次 `dirty` 立刻重做 `build_report` 寫 `state/local_status.json`,`dirty` 在重算**前**清掉,重算中再來的觸發合併成重算後的一次(Event 語意:不排隊、不冷卻;失敗照舊只 log);指令 ack 之後的那一次重算本來就走 `handle_file` 的 `dirty`,這下不再被前一次重算的冷卻卡住。②新 `_reconcile_watch`(掛在 `_supervise_loop` 每秒一次):對帳器是另一個行程,所以從磁碟認「一輪結束」——`manager/last_reconcile.json` 的 mtime 變了、或 `state/execution/round` 從在變成不在(拋例外的那一輪不寫快照但可能已經 trip HALT)就 `dirty`;第一眼只記不觸發。雲端 listener 不同路(`run()` 每條指令後 `on_applied` 推送、報告另有定時),這次只做本機。測試 `tests/check_local_daemon.py` 加 §5。

## 1.1.121 — 2026-10-12(desktop 0.1.22)

- **更新績效開放給所有有 stats.json 的 Type A／C 策略(Wei 10-12 裁定;`stats_refresh`)**:上線中(下單設定 `amounts` 的 key,含 0 元;同排程的成員判法 `_deployed_names`)照舊跑 live 刷新(`BLAVE_MODE=live BLAVE_STATS_REFRESH=1`,不定版、MCPT 與 Generated At 沿用);**非上線的改跑安靜回測**(`BLAVE_MODE=backtest BLAVE_QUIET=1`,同還原的背景重跑那一條:把回測重跑到最新資料,canon §2 同碼不鑄版)。有版本紀錄、但檔案裡的碼不等於任何一版(改過還沒回測)時回測會鑄新版,那不是更新績效該做的事:ack 多一個 skip 碼 **`CODE_CHANGED`**(排在 NO_STATS 之後、BUSY 之前),不跑;從沒定過版的放行(鑄的是 v1,第一版不是「改過」)。比對用 `versions/index.json` 各版的 `code_hash`,排進去的那支再帶 `BLAVE_EXPECT_CODE_HASH` 給 runner 補 ack 到起跑之間的縫;回測那條的逾時同還原重跑(15 分),live 刷新仍 600 秒。稽核(audit-stats-refresh-all)後補:①跑完 rc 0 但 stats.json 的 (mtime, size) 沒動 = runner 丟棄了這一跑(檔案在跑的途中被改)→ `failed SUPERSEDED`(新碼,live 與回測兩路都算;`_RERUN_ERRS`／`strategy_reporter.RERUN_ERRS` 同加 `BUSY`:quiet 回測等 runner 的 backtest 鎖 10 分後那句 "is already running" 歸 BUSY 不歸 EXIT);②sweep 看到 `_STATS_REFRESH_LOCK` 被按鈕那支佔著就整批略過只 log、等鎖等到預算用完也只清記錄不寫 failed;③`_mark_perf` 在 `strategies/<name>/` 不在時不寫(刪策略時不長幽靈資料夾);④ack 再多 `INDEX_BROKEN`(index 壞或舊項沒 code_hash,不是「改過」)與 `CONFIG_UNREADABLE`(portfolio_config.json 在但讀不到 → 整批 skip,不把上線中的降級成回測;檔案不在 = 沒人上線,照跑)。報告前的自動 sweep 維持只跑上線中(`_refresh_live_stats`),不擴大。測試 `tests/check_stats_refresh_command.py` 加 §3b。

## 1.1.120 — 2026-10-12(desktop 0.1.21)

- **更新績效(`stats_refresh`)與排程報告前的績效 sweep(0.1.21 資源優化案 A)**:blave-agent `lib/runner.py` 的 live tick 不再算績效、不再重寫 `stats.json`(只算訊號、寫 `state.json`;績效段佔每根 tick 65–90% CPU),改由兩條路更新:①新指令 `stats_refresh {names:[…]}`(1–50 支;ack 立刻回 `{started, skipped:{name: NOT_RUNNABLE|NO_STATS|BUSY}}`,形狀錯才 `BAD_ARGS`;排入的每支先寫 `strategies/<name>/perf_refresh.json running` 並推一次,背景逐支跑 `BLAVE_MODE=live BLAVE_STATS_REFRESH=1 python strategies/<name>/strategy.py`(跟 tick 同一條資料路、帶過 MCPT 與 Generated At、不定版、不寫 state.json),成功刪記錄、失敗寫 `failed` + `err`(沿用版本重跑的 REFUSED/DATA/TIMEOUT/EXIT),每支結束 `_push(_ON_APPLIED)`;Type B 一律 NOT_RUNNABLE——那種腳本跑了就是下單);②`_fire_due_reports` 到期的報告改經 `_start_report_job` thread:先 `_refresh_live_stats`(下單設定裡的 Type A/C、逐支、整段預算 600 秒、一小時內剛寫過的跳過、沒 stats.json 的不補、`.env` 沒綁交易所整段略過、失敗只進記錄與 log),再起 report_runner;「立即執行」不先更新。兩條共用一把鎖(一台一次一支)。`strategy_reporter.scan` 每支多一個與 `versions` 平行的 `perf: {at: stats.json mtime, refresh?: {status, at, err?}}`(與 `versions.rerun` 不共用 key),且 `perf_refresh.json` 的 mtime+size 進 `strategy_marker`(`_perf_marker`)——失敗時 stats.json 沒動、不進 marker 的話那支永遠不重送、api 停在 running;listener 與電腦版 daemon 啟動時 `_resume_perf_refresh` 把殘留 `running` 記錄改 `failed EXIT`。`local_daemon.ALLOWED` 這次**沒加**——`tests/check_local_daemon.py` 釘它等於 api `agent_command.ALLOWED`,api 加了才一起加。舊 lib 配新 runtime:指令就是一次普通 live tick、照舊會寫 stats.json,安全。三處註解改字(`strategy_reporter._stats_marker`、`local_daemon.strategy_kinds`、`portfolio_reporter.ran_at`:語意從「上一根 K」變「上次績效更新」)。測試 `tests/check_stats_refresh_command.py`、`check_stats_mtime_consumers.py`、`check_live_tick_lean.py`。

## 1.1.119 — 2026-10-10(desktop 0.1.20)

- **回合狀態列的分類補兩條、受詞 regex 放寬(設計提升 B3 的兩個缺口;`agent_turn._bash_kind`;0.1.20)**:①`python3 manager/management_backtest.py …`(組合回測,Type C 管理)原本落 unknown,路徑規則歸 `backtest`(沒有單一策略受詞);②包一層的回測——`python3 tmp/bt.py`(腳本裡 subprocess 跑 `strategies/<x>/strategy.py`)、`sh tmp/run_bt.sh`、`python3 -c`／heredoc 同理——原本落 unknown,內容掃描多一列 `backtest`(抓 `strategies/<x>/strategy.py`),排在 validate 之後、schedule 之前,只在 python／shell 在執行東西時才算(`cp a/strategy.py b/`、`grep … strategy.py` 不是回測);回測或實盤 tick 的判定跟直接跑同一支 `_strategy_run_kind`:`BLAVE_MODE`(命令列或腳本裡 `os.environ["BLAVE_MODE"]=…`)說了算,沒說就看下單設定。`live_tick` 維持自己一種(「跑策略」),從不併進 backtest——前端階段清單要把它獨立成「跑策略」,不歸「跑回測」。③`_STRATEGY_DIR_RE` 結尾斜線可省:`lib/param_scan.py strategies/x` 的受詞原本是空白。`kind_rank` 的序因此多了 backtest(validate 之上、schedule 之下),ToolPrep 邊串流邊分類只升不降照舊。測試 `tests/check_tool_kind.py` 加三組正例與三個反例(拿掉任一條規則、或把 live_tick 併進 backtest 都會紅)。
- **「等你回覆」標記(設計提升 F4 的 runtime 段;0.1.20)**:`_SUGGEST_RULE` 尾端多一段——這一輪要用戶回答才能繼續(澄清問題、列出編號選項要用戶選、需要只有用戶知道的資訊)時,正文最後自成一行寫 `<await/>`(`<export>` 之後、`<suggest>` 之前);只回報結果、附建議、純聊天不寫。這是模型自己宣告的訊號(可能漏標或亂標,Wei 已接受),runtime 不判讀文字,只在 `extract_await` 剝乾淨並在 `done` chunk 帶 `awaiting: true|false`(被 Stop 截斷一律 false;出錯的回合照舊只送 error、沒有 done)。剝除點:`WebSink.finalize`(電腦版 `LocalSink`、排程 `ReportSink` 繼承)與 `TelegramSink.finalize`(TG 沒這條規則,防禦性剝,同 `<suggest>`);session 存檔與 `main()` 的 stdout 都拿 finalize 的回傳值,所以一併乾淨。串流途中標記會跟 `<suggest>` 一樣短暫露出,定稿由 `text_replace`／TG 的 finish 換掉。`done` 同時多帶 `kinds`(這一輪每種 kind 的步數,只有分類計數、沒有指令或路徑:量 unknown 比例用,不掃逐字稿)。欄位契約(api 存 session hash `waiting`、`/sessions` 加 `waiting`、`session_meta` 推送、web 顯示)在 `references/turn-events.md`,api／web 之後接。測試 `tests/check_await_marker.py`:列舉 runtime 裡所有有 `finalize` 的類別逐一餵標記,拿掉任一處剝除會紅、別的模組長出 sink 也會紅。
- **內建瀏覽器交還 agent 改 A 案(desktop 0.1.20;不在 runtime/ 但同一批出貨,`shell/browser/index.js`、`verify.js`、`tools.js`、`shell/renderer/browser.js`、`browser.css`、i18n)**:主鈕搬進請求卡——接手中(所有接手型別,確認網址除外)把「我來…」換成實心「好了，交還 agent」,描邊出口照舊在左、同列同尺寸卡高不變;標題列只留手形＋「你在操作」狀態句,那顆鈕與 ≤440 的 container query 一起拿掉,聊天列 `.pt-hb` 照留。主行程:搜尋驗證接手中按「交還」改成照等不當放棄——`verify.waitVerify` 的 done 不再回 `gave_up`,換頁落定、強制重判仍在驗證頁就 `consume()` 掉這一下繼續等(逾時與呼叫期限照算,再按就再重判);`handback()` 遇到 captcha need 只標 `userDone`、不收 `userControl`、不清卡、不發 handback,過了由 `handVerify` 自動交還(這顆鈕放大成卡上主鈕,誤按不能變成 `user_skipped`)。給模型的 `user_in_control` 訊息(zh/en)、`browser_tabs` 說明與 `references/browser.md` 的指路改成聊天列的「交還 agent」與請求卡上的「好了，交還 agent」。驗證卡文案 `br.ask.captcha.p` 補「沒接上再按「好了，交還 agent」」。埋點:新增 `browser_hb_card` 接白名單尾;`browser_hb_head` 0.1.20 起無送出點,照退場慣例留名(0.1.19 以前的外殼還在送,等它們退場再外殼、api、canon 三處一起拿),總數 129。測試:`check_shell_browser_handback_hit` 改寫成 `check_shell_browser_handback_card`,`browser_verify` done 段改寫、`verify_outcome` 4b、`browser_ui`／`carry`／`auto_handback`／`strat_prefs` ④／`telemetry` 斷言跟著。
- **統一綁定的 Windows 電腦版,台指期策略的實盤 tick 改吃統一自己的 1 分 K、Blave 快取當退路(Wei 10-08 拍板、口徑 A;`portfolio_reporter.build_report` 多帶 `twfutures_live_source`,其餘在 lib/ 與外殼)**:worker 登入後多一條 daemon thread(`lib/president_quote`)只在交易時段(08:40–13:50、14:55–05:05 台北,平日)每 12 秒用同一個登入向 `get_history_bardata("1K")` 拉 **TXF** 近月(`president_contracts.series_contract`:結算日整天到期月、15:00 才換;一張合約只貢獻它成為序列月之後的棒,換月後次月當天 13:31–13:44 不進序列)最近兩個日曆日的 1 分 K,轉成快取口徑(統一的時戳是棒**開始**、快取是結束 → +1 分鐘;UTC;丟日盤 13:45／夜盤 05:00／結算日 13:30 的收盤撮合棒與結束標記還在未來的形成中棒)寫 `state/president_bars_TXF_1m.json`;時段外與維護窗只重蓋 `written_at` 並標 `paused`;`auth_dquote` 沒開(含 SDK 回 MSG011)或拉失敗只記 `ok:false`+`error`,worker 不退出;`--once` 不拉。`lib/data.fetch_twfutures_ohlcv` 在 live tick(`BLAVE_MODE=live`、`BLAVE_AGENT_LOCAL=1`、非排程報告、`BLAVE_TW_BROKER=president`——`command_listener._tw_broker_flag` 在 `_strategy_subprocess_env(mode="live")` 時把 `venue_wiring.hand_wired_venue()` 交給子行程,連同呼叫都在 `_in_workspace` 裡(它讀的兩個檔是相對路徑);lib/data 自己不 import venue_wiring,否則 `check_sched_bash_guard` ③ 的下單模組閉包會把每支策略的 data import 吞進去)照舊先向 Blave 補增量,再用快照補 Blave 還沒有的分鐘(快照 `ok`、90 秒內、最早一根 ≤ Blave 最後一根才接;重疊段以 Blave 為準;統一只補缺的分鐘(含窗內的洞);接不上整段 Blave、reason `no_overlap`;`paused` 當市場沒開、reason `paused` 不警告;快照壞掉整段包 try/except 退 Blave、reason `error:<Type>`;5m 以上整根判斷用快照 `written_at` 當時鐘、第一個半根 bin 丟掉),結果寫 `state/twfutures_live_source.json`(`source: president|blave`、`reason`);券商棒不進 parquet 快取,回測路徑一行不動。外殼自動下單頁狀態句正下方自己一行「實盤行情:統一期貨」/「實盤行情:Blave 快取,訊號慢 1–2 分鐘(原因)」(設計 spec `desktop-live-source-line-2026-10-08`;`trQuoteLine`:這台電腦綁統一、回報有那一欄、至少一個台指期口數 > 0、狀態在跑 / 已暫停 / 沒停住四條同時才出;`paused` 照正常句;退路時先用 `president_connect` 判「統一還沒登入」;退路句 `.is-fallback` 升 `--ink-2`;`#tr-noamt` 改插在 `#tr-quote` 之後;不埋點)。「1–2 分鐘」= Blave 端每 symbol 60 s 補抓冷卻 + 30 s Redis TTL(api `tw/sinopac/services.py`),「90 秒」= `lib/data._PRESIDENT_BARS_MAX_AGE_S`,改常數要同步改句子。測試 `tests/check_president_quote.py`(轉換、合約序列區間、形成中棒、分頁、rolling、結算日 14:00→15:05 兩次 poll、時段與 paused、接縫情形、壞快照、非 live 不讀快照、5m 時鐘與半根 bin、`BLAVE_TW_BROKER` 在 cwd ≠ workspace)、`check_shell_trade.js` 三條。未驗:1K 深度、00:00–05:00 的 `date`、分頁兩端含不含、整段交易時段的限流、10-21 結算日。
- 統一期貨入口開回來(外殼 `trade.js` 旗標 `PRES_LOCAL_ON = true`;0.1.18 藏、統一行情驗過後開):這台電腦連接框的下拉「台股」組列統一;`check_shell_connect_venues.js` 期望清單照旗標自動變七項。

## 1.1.118 — 2026-10-09(desktop 0.1.19)

- **電腦版「新增報告」框的回合指示跟研究題新規則對齊(`agent_turn.TURN_NOTES`)**:`report_once`／`report_recur` 原本叫 agent「現在就產報告」,跟 c22e5bc 的研究題規則(資料檢查沒過就留在對話、提議改題版)打架;兩條都補「unless the data check fails (references/reports.md §1b › Research questions): then answer in chat and offer the report on the changed question」。測試 `tests/check_local_mcp_config.py` 加一條鎖住這句。
- **回合階段清單把讀說明、grep 算成「組報告」;抓資料的 `python3 -c`／`-m` 收據沒有受詞(29026 10-09 實測,設計師 turn-phases spec 舊帳節;`agent_turn._bash_kind`／`_bash_summary`)**:①`sed`／`awk`／`nl`／`bat` 進讀檔指令頭(原本不在 `_READ_HEADS`,`sed -n … lib/report_templates.py` 落到內容掃描撞到字樣判成 report),讀 `references/`、`examples/`、`AGENTS.md`、`lib/*.py` 的是 docs(同 Read 工具)、其餘 files;`sed -i`／`--in-place=…` 是 file_write／strategy_write(受詞跳過 `2>/dev/null` 這類重導;同一個指令有跑程式時不判,讓內容掃描照樣抓得到下單),往檔案導出(`> 檔`)不算讀。②report 只認產出的**呼叫**(`publish(`、`research_pack(`、`*_brief(`、`write_report(`、`save_recipe(`)與寫進 `reports/`,光 import `report_templates`／`report_bricks` 不算(`python3 -c 'from lib import report_bricks'` 原本是 report、現在 unknown);inline 程式只做 `inspect`／`help(`／`__doc__`／`quickstart()` 的是 docs。③data 照舊認 `from lib.data import`(`join_tw_flow`、`import … as fk` 都還是 data),補 `from lib import data` + `data.xxx(`;inline 程式帶 inspect 字樣時 data 改判 docs(看 `fetch_kline` 的簽名不是在抓),order／report 照樣優先。④heredoc 寫檔(`cat > tmp/research/x.py <<'EOF'`)是 file_write／strategy_write(寫進 `reports/` 是 report),本文裡的 `fetch_(`／`publish(` 不算——同一個指令接著跑它才照跑的判;判指令頭前先拿掉 heredoc 本文。⑤summary:heredoc 寫檔給目標路徑、`python3 -m a.b` 給 `a/b.py`(原本是光禿的 `python3`;只限 workspace 的模組,`-m pip` 給 `python3 -m pip`;Windows 反斜線的 heredoc 目標先換成 `/`)、`python3 -c`／heredoc 給從 lib 匯入的識別字(`fetch_funding_rate`;只取 `\w+`,不送程式本文)。全部用既有 kind,web `PHASE_OF`／`PHASE_NONE` 與外殼 `LIMIT_READONLY` 不用改。測試 `tests/check_tool_kind.py` 加 29026 當天的指令當 fixture(kind＋kind_obj＋summary,含反例)。

- **方案制(api `MONTHLY_BILLING_FROM`;出貨順序:外殼與這一版 runtime 先、`Desktop.min_version`、最後才設 api 的切換時點)**:`agent_turn.data_access_rule` 的資料計費事實改成兩種計費都對(試用／雲端方案或主機／API 方案含資料;沒有的話切換前按小時收、切換後沒有方案就沒有資料),`ERR007` 的教法改成「沒有資料權限」並照 body 的 `next_steps` 講出口,不再只講按小時;`DATA_ACCESS_WHY` 多 `no_plan`(沒有含資料的方案)、`plan_failed`(方案扣款失敗),外殼 `main.js dataAccessWhy` 在 `data_access` 為 `plan_required`／`payment_failed` 時帶。舊外殼不帶這兩個值,原文不變。測試 `tests/check_data_access_lang.py`。

- 常駐程式給子行程的資料權限旗標(`command_listener._DATA_ACCESS_VALUES`)多收 `no_plan`／`plan_failed`:1.1.117 的 `state/data_access.json` 讀取端只認四種原因,方案制外殼寫進檔的這兩種會被丟掉,子行程(排程報告、live tick)就看不到真正的原因(`check_local_env_windows.py` 的列舉比對抓到的;`lib/report_templates._MISSING_FOOT` 還沒有這兩種的句子,另案補)。

## 1.1.117 — 2026-10-09(desktop 0.1.18)

- 統一期貨入口 0.1.18 先藏(外殼 `trade.js` 旗標 `PRES_LOCAL_ON = false`,隨 0.1.19 券商行情一起開):這台電腦連接框的下拉不列「台股 › 統一期貨」、硬選退回模擬;統一的程式全部留著,已綁定／開通中的機器(帳戶列與「繼續」、部位頁、狀態句)照舊。`check_shell_connect_venues.js` 期望清單照旗標(開、關兩邊都跑過),`check_shell_trade.js` 接線 regex 跟著。

- **電腦版沒登入 Blave 時,台指期日線策略的排程 live tick 每輪都失敗(0.1.18 B 段)**:`_local_child_env`(daemon 起的每一支子行程:live tick、回測、對帳器、帳戶讀取)原本既沒有 `BLAVE_AGENT_LOCAL`(`_LOCAL_ENV_PASS` 白名單沒收、Windows 濾掉 `BLAVE_*`),也沒有 `BLAVE_DATA_ACCESS`(外殼只在聊天回合的 env 設,`shell/daemon.js` 起 daemon 時沒給)——`lib/data.py` 的 TAIFEX 免費日線要兩個都對才走,所以 `wait_for_bar.py` 直接打 Blave 的 twfutures 端點,沒 key 回 422 → `strategy_failed`,回測能過的策略上線後天天失敗。改:`_local_child_env` 一律帶 `BLAVE_AGENT_LOCAL=1`,並從 `state/data_access.json` 讀 `BLAVE_DATA_ACCESS` / `BLAVE_DATA_ACCESS_WHY`(只收 0/1 與四種原因)——檔由外殼 `syncDataAccess` 寫(聊天回合開跑前、`account_status` 每次回來、登出),跟聊天回合的 `dataAccessEnv` 同一支算出來;選檔不選 daemon 的 env,因為 daemon 常駐整個 app 期間、env 只在啟動時給、掛了又用同一份重起,登入 / 登出 / 買資料它都看不到,而簽章指令在第一條落地前仍需要 env 補初值、兩條路會各有一份。附帶:`BLAVE_AGENT_LOCAL=1` 進 tick 後,台股日線 tick 跟回測一樣先走 TWSE 免費路徑(以前 tick 只走 Blave),美股資料:`lib/data._us_require_desktop` 改成 live tick(`BLAVE_MODE=live` 且非排程報告)一律拒、不看旗標在不在——原本「tick 沒有 `BLAVE_AGENT_LOCAL` 所以美股策略上不了線」(0.1.12 拿掉市場閘時列的代價①、`references/lib.md` 寫明的規則)是靠旗標剛好缺席才成立的,現在明寫;電腦版回測 / 對話 / 排程報告照舊可用(`check_usstock_daily.py` 補一條)。測試 `check_local_env_windows.py`(兩平台都帶 `BLAVE_AGENT_LOCAL=1`、檔的值進 env、壞值不進)、`check_shell_data_env.js`(聊天回合與檔同值、登出 / account_status 改寫檔)、`check_shell_daemon.js`(真 daemon 的子行程 env 跟著檔變)。外殼同一顆 commit:app 選單「結束 Blave」在 before-quit 會先問時字尾「…」(同選單列 `trayQuitLabel`),`appMenuSync` 跟 traySync 一起每 5 秒對一次。
- 統一本機開通,A 段錯誤輸入(`president_connect._local_cert`):換憑證選錯檔／憑證密碼錯時,原本一開頭就 `reset=True` 把在用的那張 cert 段清成 failed(worker 照跑、畫面到期日消失、要重輸對的密碼才回來)。改成先 `inspect_pfx`、通過才 reset 寫 importing;失敗時在用的那張(status ok)不動 status／not_after,只記 `cert.last_error`(過期那張的日期另記 `last_error_not_after`,給畫面的「已在 {date} 到期」用);還沒有在用的憑證時照舊寫 failed。對齊雲端 `_import_cert`。外殼同一批:`president.js` 換憑證選到過期的讀 `last_error_not_after`。測試 `check_president_local.py` 3b 三條(舊 runtime 兩條紅)。
- 統一本機開通,稽核 integ-0118 第三版小項(`president_connect`):B-2 `_local_cert` 換帳號(`same=False`)時一併 `test_skipped=False`——舊帳號略過測試段留下的記號不是新帳號的,留著會讓新帳號第一次貼網址「確認登入」被當成「從略過回來」只切環境不登入(`check_president_local.py` 6e 補一條);B-3 `_kill_tree` Windows 分支 `taskkill` 回非 0 時 stderr 印 `taskkill rc=<n>`(原本只有例外路徑才有字;6d 補一條)。外殼同一顆 commit:B-1 略過前測試單被拒過的(`test_order.status === "failed"`)正式登入 UNKNOWN 後也有「改做測試單」(`president.js` 「改做測試單」那列只看 `skipped`、`tProbed` 在略過下不把被拒算成測過、被拒那列不寫「已略過」;`check_shell_president_view.js` 真跑 `presRows` 一次);C-1 `trade.js` `trPaintSet` 拿掉多餘的 `typeof presWip` 守門。
- **Windows 電腦版 `lib` 綁錯目錄 → 啟動下單／halt／resume／resume_wait／close_all 全部 `ModuleNotFoundError: No module named 'lib.guard'`、對帳器永遠起不來(0.1.18 Windows 測試機實測,P1;`local_daemon`／`command_listener`／`president_connect`)。所有 Windows 電腦版皆受影響(0.1.1x 起的機制;實際踩到從 0.1.18 開始,見下)**:`python runtime\local_daemon.py` 的 sys.path[0] 是 runtime/、workspace 不在 path(`main()` 只 chdir);`claude-agent-sdk → mcp` 在 Windows 拉進 pywin32,`pywin32.pth` 把 `site-packages\win32\lib`(沒有 `__init__.py`)加進 sys.path。第一個在 `_in_workspace` 之外的 `from lib import …`——0.1.18 是 `president_connect._env_bound_to`(app 每次起 daemon 都送 `president_local {op: secrets}`)或 `_env_account`(第一次綁統一的 cert 步),兩處都吞 ImportError——把 `lib` 綁成 pywin32 那個 namespace package 並留在 `sys.modules`;之後 `_in_workspace` 再 insert workspace 也救不回(importlib 對 namespace package 的 `__path__` 只在 parent path 變動時重算,而且找到 regular package 時**不換**),接下來每個 `from lib.guard import …` 都是 ModuleNotFoundError。0.1.17 的 daemon 行程裡所有 `from lib` 都在 `_in_workspace` 內(president_connect 當時沒有 lib import、`_downtime_check` 是子行程 `-m lib.downtime`),所以 0.1.17 不中。根治三層:①`local_daemon._workspace_first(ws)`——`main()` chdir 之後、`Daemon()` import listener 之前,把 workspace 放 sys.path[0],`importlib.util.find_spec("lib")` 不在 workspace 底下就 log 一行、`sys.modules` 裡的 `lib`／`lib.*` 全丟掉重解析;`run_reconciler` 同一支。②`command_listener._in_workspace` 每次進去先丟掉 namespace 型的 `lib`(workspace 的 lib 一定有 `__init__.py`,namespace 的永遠不對;regular package 綁在別處不動——測試 harness 會那樣配)。③`president_connect` 三處 `from lib import president_vault` 改走 `_vault()`(`_cl()._in_workspace(importlib.import_module, "lib.president_vault")`),ImportError 印一次型別＋訊息不再靜默——`_login_stop` 因此回 None 畫成「UNKNOWN」的問題一併消失;`_downtime_lib` 的 ImportError 同樣 log 一次(訊息帶 `lib` 實際解析到的路徑)。測試 `tests/check_local_daemon_libpath.py`:PYTHONPATH 塞一個含 `lib/`(無 `__init__`)的目錄＋`sitecustomize` 先 `import lib`,真 daemon 起來送 halt／resume 要 ok、HALT 檔在 workspace;舊 runtime 跑同一支正是現場那句 `ModuleNotFoundError: No module named 'lib.guard'`。
- **已綁統一的機器把非台指期策略(BTCUSDT…)存進下單設定,要到對帳送單才炸(0.1.18 Bug 2;`command_listener._cmd_amounts`)**:路由到 `president` 的成員,`stats.json`／`state.json` 讀得到的 SYMBOL 不是 TXF／MXF／TMF 就在**存金額時**拒絕——`NOT_TXF: 「資料夾名」的標的是 BTCUSDT,統一期貨只能下台指期(TXF／MXF／TMF)——請取消勾選後再儲存`(同 TYPE_B 的 `CODE: 「名」句` 慣例,外殼 `trRejectSentence` 換成 `tr.notTxf.rejected` 帶顯示名),金額 0 的成員也擋(統一上沒有東西可以收斂);讀不到標的的不判(同 Type C 檢查的 fail-open);別的 venue 不受影響。拒絕時什麼都不寫。外殼「選擇策略」同一條(`trPickRows` 第五個參數 = 連接的是統一):標的不是台指期的鎖住、原因 `tr.pick.txf`,已在表裡的存量不鎖、`tr.pick.txfKeep`(取消得掉)。順手(P3):全部解綁清成員時 `asset_specs` 一併清空(原本留著;重綁後第一次撥款會重寫 TXF 的 spec)。測試 `tests/check_amounts_president_symbol.py`、`check_unbind_rebind_account_state.py` TC-13 加 asset_specs、`check_shell_trade.js` picker 統一兩條＋ NOT_TXF 句。
- **資產分頁:台灣期貨帳戶的保證金明細(Wei 10-07「資產頁面要寫詳細」;設計 spec president-assets 版本 A)**:帳戶讀取器 `runtime/account_reader.read_venue` 透傳 lib `get_equity` 回的 `available`／`initial_margin`／`maintenance_margin`／`margin_updated_at`(`_finite()`;lib 沒給的 key 不塞,畫面靠 key 有無決定畫不畫)。統一 worker(`lib/president_worker.read_account`,不在 runtime/ 但同一批)把 `update_date`＋`update_time` 以台北時區解析成 epoch 寫 `margin_updated_at`(嚴格 8＋6 位數字;`strptime` 收 1 位 `%M`/`%S`,鬆的解法會把 HHMM 讀成 HHMSS;數值／少前導零的 `update_time` 先 zfill;夜盤跨日 `update_date` 是曆日還是交易日未驗,離機器時鐘超過 12 小時的值丟掉退 `read_at`,解不出 log 一次只記型別與長度——稽核 B1／B2),`lib/account_president.get_equity` 透傳;群益 `lib/account_capital.get_equity` 只透傳快照已有的 `available`(原始／維持欄位 idx 13/14、15/16、21 哪組對得上 app 未驗,TODO 在檔內)。外殼 `trade.js trPaintAssets`:既有淨值列下接 `.pf-wallets-cap.margin`＋`.pf-wallet-row`(可動用／原始／維持、風險指標＝權益數 ÷ 原始保證金 × 100 兩位小數(分子是期貨帳 `accounts.futures`、沒有才退 `equity`,不是 accounts 加總——稽核 B3,契約寫在 `references/lib.md`),`initial_margin` 不是 >0 畫「—」;`equity < maintenance_margin` 且維持 >0 → 紅字＋mini tag「低於維持保證金」;caption 右側「更新 MM/DD HH:mm」用 `margin_updated_at` 退 `read_at`);TWD 帳戶金額改整數、負值 U+2212(`trTwd`);key 存在但 null 畫「—」、不存在整列不畫、三個都沒整塊不畫(加密所畫面不變);當日出入金不畫。i18n `tr.margin*`／`tr.riskRatio*`／`tr.belowMaint`。測試 `tests/check_shell_assets_margin.js`、`check_president_lib.py`(epoch 解析、get_equity、account_reader 透傳)。網頁 `buildAccountBlock` 同一套契約待前端對齊。
- **統一開通過、之後 worker 登入失敗停掉,被畫成「開通中」而藏掉暫停鈕與重開警示(0.1.18 修正批稽核 B-1,P1;`president_connect`)**:狀態檔 `worker` 只有 `status`,開通完成後 worker 登入失敗(機器重開落在統一維護時段、改了密碼)會被改回 `failed`,外殼的 `trSetupOnly`／`presWip`／`traytext.localLine` 就分不出「還沒開通完」和「開通過又停掉」——頁面講「統一期貨 · 開通中」、主鈕換「繼續」、解除暫停鈕收掉、「重開停著 / 部位沒人管」「可能仍在下單」的紅字整個不出。根治在狀態檔:worker 第一次 ok(`_local_start`;雲端 `run_finish`)寫 `worker.ok_at`,所有失敗路徑(`local_tick`、`_local_start` 失敗、resync 自動起 worker 失敗)都是 merge 不清它,只有換憑證(`_local_cert` reset)才清;外殼看到 `ok_at` 就走一般狀態機。畫面側再加保險:機器重開相關的兩態(停著 / 沒停住)一律優先於 setup。設定 › 帳戶 那一列對「開通過又停掉」的統一畫紅記號「串接失敗」但「繼續」照給(`trPresStopped`)——「確認登入」只在開通框裡,那顆是唯一的入口,收掉就沒出口。測試 `tests/check_president_local.py` 8d、`check_shell_trade.js`／`check_shell_tray_resident.js`／`check_shell_president_view.js` B-1 條。
- **外殼:setup 態鎖這台電腦視角(稽核 B-2;`trade.js trSetupOnly`／`trPaintHead`)**:雲端主機的回報也帶 `president_connect`(網頁幫雲端開統一時),雲端 tab 走到 setup 會畫「繼續」,按下去 `cxModalOpen` 在雲端退成模擬、開到模擬的連接框。雲端那份狀態(`st.cloud`)不進 setup、照一般狀態機,開通交給網頁;setup 分支的「繼續」只在 `TR.env === "local"` 畫。測試 `check_shell_trade.js` B-2 條。
- **統一本機開通「確認登入」永遠轉圈(0.1.18 Wei 雲端測試機實測;`president_connect._local_run`／`run_probe`)**:電腦版的 probe 與測試單走 `_local_run`,它把 `input=` 跟 `_child_kw()` 補的 `stdin=DEVNULL` 一起交給 `subprocess.run` → 還沒起子行程就 `ValueError`,`run_probe` 只接 `RuntimeError`,狀態檔的 `probe` 停在 `running`、畫面照狀態檔轉圈到天荒地老(所以機器上看不到任何 probe 子行程)。改成 `Popen` + `communicate(timeout)`、stdin 明確給 PIPE;任何例外都讓 `probe` 離開 `running`(逾時 → `timeout`,其他 → `unknown`)。順手補的第二層:逾時時殺整棵樹(Windows `taskkill /T`;POSIX 子行程自成 session 用 `killpg`)再 drain——Windows venv 的 `python.exe` 是 venvlauncher、真的直譯器是它的子行程,`run()` 逾時只殺得到 launcher、再等 pipe 關會等到永遠;`_LocalWorker.stop`／`reap_orphan` 在 Windows 也改殺整棵樹(不然 worker 帶著帳密活著)。測試 `tests/check_president_local.py` 6c(父行程只等握著 pipe 的孫行程 → 秒級回 `probe timed out`、孫行程一起死、狀態 `failed/timeout`;6c 只驗得到 POSIX `killpg`,Windows `taskkill /T` 那條待測試機驗)。
- **`_local_run` 殺樹失敗沒有後備、非逾時例外不殺(稽核 B-3);`run_test_order` 沒有 catch-all(稽核 B-4)**:①`_kill_tree` 改回 bool、失敗印一行只帶型別名(Windows `taskkill` 起不來時原本靜默),之後一律再 `p.kill()`(樹已死就是 no-op;至少砍到 launcher);`communicate` 丟 `TimeoutExpired` 以外的例外(pipe 的 OSError、中斷)也先殺樹再 raise——子行程手上有 stdin 那行帳密,不能活著離開。②catch-all 收進 `_worker_run` 一處(回 None = 逾時／起不來、-1 = 其他例外,絕不 raise),`run_probe`／`run_test_order` 都走它;原本測試單只接 `RuntimeError`,Popen 參數驗證那類例外會讓 `test_order` 永遠 `running`(cleanup 先清 `busy`,`_sweep_interrupted` 之後也翻不到它)。測試 `tests/check_president_local.py` 6d。
- **外殼:統一開通框的錯誤歸位(稽核 C-1／C-2;`president.js`,不在 runtime/ 但同一批出貨)**:主行程憑證密碼格式不對的 `BAD_PW`／`NO_CA_PW` 併進 `PRES_PFX_ERR` 畫在憑證密碼欄位下(原本掛在列上講「這一步沒有開始。再試一次。」,是錯的指示;存帳密那一步的 `BAD_PW` 沒有欄位可掛照舊 slot);`LIB_OUTDATED` 進 `PRES_FRAME_ERR` 給自己的字 `pres.err.libOutdated`(要更新工作區,不是再試一次);憑證列與測試單列「剛沒送出去的錯」優先於狀態檔裡上一次的 `cert.error`／被拒(原本新錯被舊錯蓋掉看不到)。`presOpenTcem` 的等待態與輪詢只在還沒找到憑證那一頁(`presScan` 可能在等的時候已把 phase 推到 form);PSCCA 裡只有過期憑證那條死路(cert 步回 `PFX_EXPIRED`、列裡沒有入口)多一顆「開啟憑證e總管」。測試 `check_shell_president_view.js` C-1／C-2 條。
- **統一電腦版開通:已經開過正式權限的可以略過測試段(Wei 10-07 實測:本人、換電腦重裝的人被迫先走測試段,沒有出口;`president_connect._local_host`)**:開通清單「測試環境」段標題多一顆 quiet 鈕「已經開過正式權限？直接登入正式主機」,按了送既有的 `president_local {op: host, env: live}`(切正式＋自動 probe);runtime 在切正式時 `test_order` 還不是 ok 就在狀態檔記 `test_skipped: true`(做過測試單的 `false`),三列標「已略過」(灰、不打勾),接著走正式登入那列;正式登入被拒回 UNKNOWN 就停在那列(不自動重試),多一句「如果營業員還沒開正式權限，請先做上面的測試單」。回頭做:第一列一顆「改做測試單」送 `host {env: test}`——`test_skipped` 時只切回測試環境、清 `test_skipped`、probe 回 idle,**不**對預設測試主機登入(信上的網址由那一列輸入)。`test_skipped` 留在狀態檔給設定列判斷。測試 `tests/check_president_local.py` 6e、`check_shell_president_view.js` 略過四條。
- **外殼:統一完成頁文案瘦身(設計師裁定,Wei 嫌字多;`president.js`／`trade.js trStartNotes`,不在 runtime/)**:完成頁只留兩句(`pres.done.n1`「結束 Blave 或關機就不再下單；部位留在統一，不會自動平倉。」、`pres.done.n2`「Blave 只管自己下的單，不碰你手動下的。」),夜盤／電腦不睡／同月份分不清那幾句拿掉。夜盤搬到「啟動下單」確認框的細節(`tr.means.presNight`,這台電腦且 venue 是統一才出);同月份那句改成確認框常駐句 `tr.keep.pres`,統一專用、取代加密口吻的 `tr.keep.own*` 三種說法——條件沿用 `self_ledger === true && real`(電腦版第一份 config 就是 `self_ledger: true`,`command_listener` 802),對統一成立,沒另開條件。測試 `check_shell_start_box.js` 統一三條、`check_shell_president_view.js` 完成頁一條。
- **外殼(desktop 0.1.18,不在 runtime/ 但同一批出貨)**:①統一在這台電腦開通中(狀態檔 `president_connect` 的 worker 還沒 ok、只綁了它、對帳器沒在跑)時自動下單頁不再講「串接失敗 · 已暫停 · Blave 重開過」——`trade.js trExecState` 多一態 `setup`:標頭「統一期貨 · 開通中」、主鈕換「繼續」回開通清單(同 設定 › 帳戶 那一列)、頂列短詞「開通中」、切換器不亮紅、`trFailedIds` 不列它;worker ok 之後或對帳器在跑照一般狀態機。選單列同一份判定講「尚未啟動下單」(`traytext.localLine`)。②連接框「台股」一組:這台電腦只列統一、雲端只列群益(Wei 拍板電腦版不接群益;那兩句 Mac／Windows 說明與 `cx.cap.local*` 字串一起刪)。測試 `tests/check_shell_trade.js`、`check_shell_tray_resident.js`、`check_shell_connect_venues.js` ③(Electron 段要 `BLAVE_TEST_WINDOW=1`,這批沒跑)。
- **實測看到「兩支 local_daemon.py」不是 bug**:venv python 那支是 Windows venv launcher,內建 python 那支是它起的直譯器——一支 daemon;殺掉子行程 launcher 跟著退出、宿主重起一次又是一對。`local_daemon` 本來就有 `SingleInstance` 鎖(第二支 exit 3)。宿主這側釘住保證:`tests/check_shell_daemon_win32.js`(start() 重複叫只 spawn 一支、自己死掉／exit 3 都只重起一支、任何時刻活著的最多一個、stop() 後不再起)。

- **「沒成功:跑回測」治本(`agent_turn._bg_guard_hooks`)**:回測/掃參啟動的 Bash `timeout` 不到這一輪的上限(min(`BASH_MAX_TIMEOUT_MS`, 剩餘時間))時,hook 不再拒絕,改回 `updatedInput` 把 `timeout` 改寫成那個數放行(`permissionDecision: allow` + 整個 input 帶回;0.1.17 的文件改法只是讓模型多半給對,偶爾給錯仍會多一行「沒成功」)。兩個條件不成立照舊拒絕、訊息不變:①引擎版本——這一輪 stream-json init 訊息的 `claude_code_version` ≥ 2.0.10(CHANGELOG「PreToolUse hooks can now modify tool inputs」;實跑驗過 2.1.281,再舊的引擎會當沒看到、照原 timeout 跑,正是 09-28 轉背景被殺那條路,而且這次沒有拒絕提醒),沒收到 init 版本就是拒絕;②剩餘時間 ≥ 300 s(`_RESUME_MIN_TOOL_SEC` 同一個數:剩的不夠跑像樣的指令,靜默放行等於讓注定跑不完的回測開跑,拒絕訊息才會叫 agent 別這樣啟動)。`run_in_background` 一律拒絕不變;排程回合的 `_sched_bash_guard_hooks` 同時回 deny 時引擎以 deny 為準(claude 2.1.281 PreToolUse 消費端:記下 deny 之後的 allow 一律換成 deny)。機隊 Windows 原生 `claude.exe` 未實測:版本門檻由 init 訊息擋,但「版本夠卻不尊重 updatedInput」這種情況只能在測試機跑一個真回合驗(待辦)。測試 `tests/check_bg_backtest_guard.py` ⑥ 節。
- **電腦版策略三步的判定(`local_daemon.strategy_kinds`;desktop 0.1.18,外殼 `shell/telemetry.js` 的 `strat_created`／`strat_backtested`／`strat_deployed` 讀它;api `openclaw/desktop_telemetry.py` 白名單先上)**:daemon 每次寫 `state/local_status.json` 多帶 `strategy_kinds = {資料夾名: {type, market, bt, funded}}`——type／market 直接用 `strategy_reporter` 那一套(檔頭 `# Type:`,沒檔頭但回測是組合 → C;市場看引用哪個 `lib.data` 抓價函式),判不出是 null;`bt` = 有 stats.json;`funded` = 資料夾名或 `STRATEGY_NAME` 在 portfolio config 有 > 0 的金額(沒有 `amounts` 退回 `weights`,同 api `agent_overview._funded`)。按檔案 mtime／大小快取,沒變不重讀;只有沒檔頭的策略才讀 stats.json。config 讀不出來或策略資料夾讀不到時寫 null(不是 `{}`:外殼拿第一份當存量 seed,錯的 `{}` 會讓既有策略全變成新的)。算失敗只寫 null、不影響狀態檔。資料夾名只留在本機,外殼雜湊後記帳、出門的只有 `型別.市場`。測試 `tests/check_local_strategy_kinds.py`、`tests/check_shell_telemetry.js`。

- **回測守門剩不到 5 分鐘時的拒絕文字(`agent_turn.bg_guard_check`;0.1.18 第一批稽核 L-2)**:這一輪剩不到 300 s、回測／掃參啟動的 `timeout` 又不夠時,拒絕訊息不再給「用 `timeout` = N 再送一次」——agent 照那個數重送,下一次檢查就放行,回測照跑、回合結束被殺。改成叫它這一輪別啟動、照 deployment › *When the job does not finish in the turn* 交代,文字裡沒有可重送的毫秒數,跟 AGENTS／deployment「剩不到 5 分鐘會拒絕」一致。已帶 `timeout` ≥ 剩餘時間(例如照文件給 1800000)的啟動仍放行,行為同前。測試 `tests/check_bg_backtest_guard.py` ⑥。

- **`local_daemon.strategy_kinds` 兩個小修(0.1.18 第一批稽核 L-6／S-0)**:①每支策略的判定各自 try/except——一支病態的 `strategy.py`(`ast` 的 RecursionError 之類)不再讓整輪變 None、整台的策略三步永遠不送;那支照列、type／market 為 null,並快取到檔案再變;②沒有 `# Type:` 檔頭的策略,讀過一份比 `strategy.py` 新的 stats.json 之後判定就定了,上線中每根 K 重寫 stats.json 不再每輪重解(最多約 1.7 MB);stats.json 比程式舊(上一版程式留下的)時照舊在它變動時重讀。測試 `tests/check_local_strategy_kinds.py`。

- **外殼(desktop 0.1.18,不在 runtime/ 但同一批出貨;第一批稽核 L-0／L-1／L-3／L-4／S-1)**:①`shell/telemetry.js` 策略三步:`telemetry.json` 不存在(真新安裝)時 `strat` 從空的開始、不 seed,第一支策略照送 `strat_created`;只有舊版升級才「既有只記不送」。②只有 2xx 與 429 以外的 4xx 才記成送過;429／5xx 隔 1、2、4、8 分鐘重送、第 5 次仍失敗才記(計次只在記憶體),離線照舊每輪再試。③`shell/winsandbox.js`:完成判定要 `python.exe` 與 `Lib\os.py` 都有 CodexSandboxUsers 的 RX;PowerShell 查群組失敗會記 log(群組不存在 vs 跑不起來分開、不帶輸出內容);Codex `config.toml`(`CODEX_HOME` 優先)讀得到又沒設 elevated 就整個跳過、不起 icacls／PowerShell,讀不到照做。測試 `tests/check_shell_telemetry.js`、`tests/check_shell_win_sandbox_acl.js`。
- **統一登入失敗就停、不自動重試(Wei 10-07 MVP;取代原本的指紋封鎖／一次放行／逾時計次／TRANSIENT)**:任何登入失敗
  (密碼、憑證、不明、逾時/連不到)寫 `state/president_login_stop.json`(只有類別),之後這台機器上的登入(worker、下單、平倉)
  一律本機拒 `STOPPED`、不碰券商;worker 以 exit 3 退出,NSSM `AppExit 3 Exit`／電腦版 daemon 都不重起;reconciler 統一腿跳過
  (一輪一行 log,不記 order_error)。只有用戶按「確認登入」(probe = `president_worker.py --once`,`login(explicit=True)`)才真的
  再登一次,過了就清掉。`--unblock`、`president_probe {"after_unlock"}`、本機 `after_unlock` 都拿掉;probe state 少了
  `blocked`／`unblock_used`／`retry_later`／`host`(連不到併進 `timeout`)。回報的 `president_connect` 多 `login_stop: {kind, at}`。
  測試單(`president_test_order`)也是用戶按的,走 explicit。
- **電腦版 secrets 補交前統一腿跳過這輪(稽核 B7)**:daemon 剛起來、reconciler 拿到空行時,`lib/president_vault.credentials_ready()`
  為 False,`manager/reconciler.place_order` 對 president 回 False(不記 order_error);交到之後 reconciler 重起就照常。
- **交 secrets 重起 reconciler 不再卡指令迴圈、不在送單中途砍(稽核 B5/#7)**:`ReconcilerSupervisor.respawn_when_idle` 在自己的執行緒
  寫 `state/execution/hold`(擋新一輪)、等 `state/execution/round` 清掉(最多 600 秒,同 update_workspace)才 respawn。
- **拿得到券商密碼的程式 agent 改不得(稽核 S1,Wei 拍板)**:`lib/president_{vault,worker}.py`、`lib/{order,account}_president.py`、
  群益對應四支、`manager/reconciler.py`、`manager/flatten.py` 進每個回合(聊天與排程)的 `Edit(...)` 禁止規則(涵蓋 Write／MultiEdit);
  新 Bash hook `_secret_code_bash_guard_hooks`:重導向進去、sed -i、cp／mv／rm、open(...,'w')、Set-Content、git checkout 這幾支一律拒;
  讀與照常執行放行。減速帶:執行時組出的路徑擋不到(`tests/check_secret_code_guard.py` KNOWN_GAPS)。
- **統一期貨電腦版(Windows 本機)開通**:新的 daemon 指令 `president_local`(`LOCAL_ONLY`,不在 api 清單、只有 app 主行程送得出),
  op = setup／cert／secrets／probe／start／stop。帳密與憑證密碼存在 app 的 safeStorage,經 daemon secret 衍生的 AES-GCM 封裝送進來,
  只留在 daemon 記憶體;要登入的子行程(worker、probe、對帳器、平倉)從 stdin 第一行拿(`BLAVE_PRESIDENT_STDIN`),
  不落檔、不進環境變數,agent 的回合拿不到。cert 步在本機開檔(密碼錯／不是憑證／過期不碰統一)後**複製**到
  `credentials\president.pfx`,.env 經 `_cmd_credentials` 寫哨兵(新閘門 `local_bind_gate`:只收 cert 步剛驗過的那組)。
  worker 改由 daemon 帶起(不裝 NSSM);它登入失敗就停(exit 3),不重起。
  需要 lib 同版(`president_vault` 的記憶體路徑)。測試環境走雲端同一份 runtime 程式(op host／test_order 叫 `run_probe`、
  `run_test_order`、`normalize_host`;新帳號先測試主機,`start` 只在正式且正式 probe 過,否則 `TEST_ENV`)。
- **統一測試環境(新指令 `president_host`、`president_test_order`)**:統一要用戶先用營業員給的測試帳號在測試主機下一筆單、
  回報後才開正式權限。綁定時 `.env` 同時寫 `president_url` 與 `president_test_url`,切環境只翻 vault 的 `live`;新帳號預設測試、
  同帳號重綁沿用原環境、綁定帶 `president_url` 則照白名單轉。`president_host` 收 `{"env": "test"|"live"}` 或 `{"url": 信上網址}`,
  只認 test167(`.pfctrade.com`／`.testpfctrade.com`)與 viploginm,其餘 `HOST_NOT_ALLOWED`;切到測試會移除 worker 服務並刪帳戶快照,
  再 probe。`president_test_order` 只在測試環境(runtime 關卡、`runtime/president_test_order.py` 重查 vault 與主機、lib 登入擋非測試伺服器),
  微台近月 1 口市價 IOC 買進,萬一成交立刻 IOC 平倉;回傳台北時間、委託書號、商品、狀態碼,不帶券商原文。probe 記 `env`;
  `president_finish` 要 vault 在正式且最近一次 probe 是正式主機過的(`TEST_ENV`／`PROBE_NOT_OK`)。測試主機打錯密碼共用同一份封鎖檔;
  統一是否共用三次計數待確認。電腦版 daemon 不收(`CLOUD_ONLY`),排程回合 Bash 守門擋 `president_test_order`。
  **出貨順序:api president-api-018(3c614153)先上**。
- **統一憑證 RDP 自己申請那條路(新指令 `president_pfx_local`)**:雲端沒有憑證的用戶自己 RDP 用憑證e總管申請,網頁只送憑證密碼
  封包(`pfx` 必須空字串,帶檔拒 `ENVELOPE_INVALID`);機器從 `C:\Users\Administrator\PSCCA\` 由新到舊找 `.pfx`,本機驗密碼與效期,
  第一個通過的**複製**成 `credentials\president.pfx`(原檔留給明年展延),vault 寫入／鎖／probe 同 `president_pfx`(抽成 `_import_cert`)。
  一個都沒有回 `PFX_NONE_FOUND`,全部不過回最新那份的錯誤碼;讀不到的檔、指出資料夾的連結當不存在,檔名(身分證號)不進回傳、
  status、例外、log。電腦版 daemon 不收(`CLOUD_ONLY`)。**出貨順序:api president-api-018(382d7396)先上**。
- **`<base>/credentials` 的 agent 守門(群益＋統一)**:每個回合 disallowed 加 Read／Edit
  `//<base>/credentials/{*vault*,*pfx*,capital_stage/**,president_logs/**}`(雙斜線＝絕對路徑,Windows 換成 `/c/…`;
  單斜線會錨到 workspace);新的 `_cred_bash_guard_hooks` 每個回合掛在 Bash 上,指令提到這些檔名或 glob 進 credentials
  就拒絕。`rdp_password.txt` 刻意不擋(`references/capital-broker.md` 要 agent 讀它設 NSSM／schtasks)。減速帶不是邊界,
  擋不到的寫法列在 `tests/check_cred_guard.py` KNOWN_GAPS。
- **啟動清暫存檔納入 `<base>/credentials`**:綁定被砍在半途時留下的 vault 明文暫存檔(`.<name>.<12 hex>.tmp`)開機清掉;
  列不到的目錄(ACL)照舊略過。
- **統一 SDK log 搬進 `credentials\`**:SDK 自己的 log(登入帳號=身分證號、每張單)從 `state/president_logs/` 改寫到
  `<base>/credentials/president_logs/`(跟 vault 同 ACL);解綁／逐出時連同舊位置一起刪。agent 每個回合禁 `Read(/state/president_logs/**)`,
  排程回合 Bash 守門擋 `president_logs`。
- **統一憑證上傳與綁定不互蓋**:`president_pfx` 的 vault 寫入失敗時把剛落地的 `president.pfx` 刪掉(否則新憑證配舊／空密碼,
  一次 probe 就燒掉券商三次之一);`president_probe`／`president_finish` 的關卡除了憑證檔也要 vault 裡有 `president_ca_password`
  (看鍵在不在,空字串是合法密碼);`divert_credentials` 先拿 `_busy`,有步驟在跑回 `BUSY`;`run_pfx` 寫 vault 前重讀,
  帳號在上傳途中被別的行程換掉回 `REBOUND` 並刪憑證。
- **統一綁定成對檢查**:雲端 Windows 上 `credentials` 帶 `president_*` 卻缺帳號或真密碼(只帶密碼、只帶憑證密碼、只帶帳號、
  帳號配哨兵)一律拒 `INCOMPLETE`——原本原樣放行,單獨一筆密碼會明文落進 `.env`、繞過 vault。api 端同規則(先上)。
- **統一期貨雲端開通(新 `runtime/president_connect.py`,群益那套的同形)**:`credentials` 綁統一時(雲端 Windows),交易密碼與
  正式開關(`"live": true`)寫進 `credentials\president_vault.json`,`.env` 換成哨兵並寫入固定的憑證路徑與正式主機;舊 workspace lib
  (不從 vault 讀正式開關)拒綁 `LIB_OUTDATED`。五個新指令 `president_setup`(裝 unitrade 釘版)／`president_pfx_key`／`president_pfx`
  (瀏覽器封裝的 pfx + 憑證密碼,本機先驗密碼再存成固定檔名 `president.pfx`,接著唯讀登入一次)／`president_probe`
  (`{"after_unlock": true}` 先 `--unblock`)／`president_finish`(`president_worker.py --install`);進度寫
  `state/president_connect.json`,報告帶 `president_connect`。vault 與 pfx 給 SYSTEM + Administrators 讀(worker 是 LocalSystem)。
  非 Windows 雲端機拒綁 `NOT_WINDOWS`(否則交易密碼會明文留在 `.env`、又永遠到不了正式主機)。解綁會把統一七行全拿掉(`_cmd_credentials_remove` 依 `cred_env` 展開)並刪 vault、pfx、待用金鑰、status,叫 worker 服務自刪;
  綁別家逐出統一時同樣刪。電腦版 daemon 不收這五個(`CLOUD_ONLY`)。`capital_connect.cmd_pfx_key`/`open_envelope` 多一個
  `key_path` 參數(預設不變)讓統一用自己的金鑰檔。**出貨順序:api(president-api da25804f)先上**,否則網頁送的指令被 400 擋。
  測試 `tests/check_president_connect.py`(加密那段要有 `cryptography` 的 python,例如 `/usr/bin/python3`)。

- **台灣券商分支改查 venue 特性表(純抽取,群益行為不變)**:新 `runtime/venue_traits.py`(`lib/venue_traits.py` 的逐字副本,runtime 與
  workspace 分通道出貨所以不 import),`command_listener` 的金庫清除／NSSM Administrator 密碼／手動平倉列、`portfolio_reporter.can_flatten`
  改問特性表,不再比對字面 `"capital"`。測試 `tests/check_venue_traits.py`(兩份逐字相同、列舉零殘留)。
- **統一期貨(president)lib 登記進 runtime 的列舉**:排程回合 Bash 守門擋 `order_president` / `president_vault` / `president_worker`、
  Stop 不殺 `president_worker` 與 `order_president` 行程、Windows file_watcher 盯 `state/president_account.json`(同群益快照那條)、
  `president_worker.py --once` 歸類為讀帳戶;`venue_traits` 的 president 補 `perp: False`(close_symbol 拒絕,同群益/永豐)。
  尚未上架(選單不動),lib 本身在 workspace 通道。
- **平台認得統一期貨的綁定**:它的 env 名是鎖死的 `president_account` / `president_password` 等五個(外加 `PRESIDENT_LIVE` /
  `president_url`),沒有 `{ID}_API_KEY`,原本 `_venue_cred_ids`、綁定 manifest、換綁逐出、解綁、`portfolio_reporter.venues()`、
  `account_reader` 全都看不到它,`president_ca_password` 還會被讀成幽靈 venue `PRESIDENT_CA`。`venue_traits` 新增 `cred_env`
  (各 venue 自己的 env 名與角色),`command_listener._cred_match` 先查它再套 pair regex;換綁會把七個名字一起逐出。
  兩通道不同步期間:新 runtime+舊 workspace 沒有 president lib,`account.present` 為 false,不影響其他 venue;
  舊 runtime+新 workspace 看不到 president 綁定(維持現況)。測試 `tests/check_president_discovery.py`。
  **會改變行為的機器**:依 08-03 舊版 reference 手寫過 `president_*` 到 `.env` 的機器(發版前要先盤點),runtime 一上去:
  (a) web 報告的 venues 會多一個已綁定的 president;(b) 之後綁任何交易所都會逐出全部七行 `president_*`(含 `PRESIDENT_LIVE`);
  (c) 沒有綁定 manifest 的這類機器 `bound` 變兩家,`_cmd_amounts` 失去「唯一已綁交易所」預設,新策略的 routing 會是空的。
- `venue_traits` 加 `label`(群益/永豐金/統一期貨),flatten 的「平倉未確認成交」訊息改用它——群益的字句不變,統一不再看到「群益」。

## 1.1.116 — 2026-10-06(desktop 0.1.17)

- **外殼與設定層總覽(desktop 0.1.17;大半不在 runtime/ 但同一批出貨)。兩條出貨順序:① 遙測白名單新增五個值(`feature_used` 的 `welcome_data_row`／`welcome_data_all`／`attach_file`／`attach_image`／`attach_paste`),api `openclaw/desktop_telemetry.py` 先上;② 台指期 K 線快取 `twfutures3_*`:api 換月口徑部署並重建驗收完,這批才進 main——過去月份只抓一次、之後不重抓,機器先更新會把舊口徑的月份存進新前綴,事後改不回來。內外盤不換前綴(仍是 `twfutures_bav`)、改成讀取時過濾,不受這條順序限制**:
  - 歡迎頁資料清單(`shell/renderer/welcome.js`):依市場列出可回測的資料,沒有 Blave 資料時兩欄對比(免費／Blave 資料),有的時候單一清單(看 `account_status` 的 `data_access`);整列可點、那一句落進輸入框不送出;「看全部資料」用瀏覽器開網站的資料文件頁(加密 `blave.org/docs/<lang>/data_crypto`、台股與台指期 `data_twstock`;app 內沒有完整目錄);台指期 K 線拆成日線(免費)與分線(Blave 資料)兩列;起手籤 `chat-eg` 退役。
  - 聊天附件(`shell/attach.js`、`shell/renderer/app.js`):輸入框迴紋針、拖放、貼上剪貼簿,單檔 5 MiB,隨下一句送出;落地 `workspace/tmp/inbound/`,訊息尾端補的那一行逐字同 `web_bridge.py`;主模型是 DeepSeek 而附件是圖時 chip 標「不讀圖」。
  - 免費台指期日線(`lib/data.py` `fetch_txf_daily_public`):電腦版 TXF／MXF／TMF 日線直接向期交所抓近月連續(1998 起),不需要 Blave 資料;有 Blave 資料時 2011 年以前的部分同樣由期交所補在前面。連續合約換月口徑改成結算日整天到期月、15:00 夜盤起才是次月;`txf_settlement_mask` 認順延的結算日。
  - 看盤板移除:runtime 那一半見下一條;設定層刪 `lib/watch.py` 與 `references/watchboard.md`,`AGENTS.md` 改成一句「已移除」。
  - 本批修正(`AGENTS.md`、`references/`、`lib/data.py`):①回測／掃參／樣本外驗證／validation 的 Bash `timeout` 文件明寫一律 1800000——原本只寫「≤ 10 分鐘用工具自己的 timeout」,agent 給 600000,每句第一次回測都被 `bg_guard_reason` 擋一次、畫面多一行「沒成功：跑回測」(hook 不變);②`fetch_twfutures_bid_ask_vol`:結算日 13:30 收盤到 15:00 夜盤之間的列改在回傳前濾掉(逐日判分鐘標籤,規則同 api 重建腳本),既有快取不必重抓;冷抓改走 `_retry_get`、一個月一次請求、抓到一個月就存一個月(中斷後再跑只補缺的);③`fetch_twstock_ohlcv` 也收其他 K 線 fetcher 的參數順序 `(stock_id, schema, start, end, headers)`。測試 `tests/check_twfutures_bav_settlement.py`、`tests/check_twstock_ohlcv_arg_order.py`。
- **看盤板移除:runtime 不再執行、計數、上傳(`report_runner`、`report_uploader`、`strategy_reporter`、`file_watcher`、`atomic_file`、`agent_turn`、`web_bridge`;這一版必須先於 api 拆 `/openclaw/agent/watch/*` 上線——舊 runtime 的 watch job 到點照跑,每跑一次就 PUT 一次已刪的端點、吃 404、data 檔搬進 `watch/data/failed/`,沒有人會讓它停)**:
  - `report_jobs/<id>/job.json` 帶 `"kind": "watch"` 的 job 不再是登記:不排程、不執行(`report_runner.py <id>`、「立即執行」回 rc 2,不跑 `run.py`、不寫 `runs.jsonl`)、不佔每機 20 個名額、不出現在 `report_schedules`(欄位壞掉的也不列成錯誤列;整份 JSON 解不開的認不出 kind,照舊列錯誤)。
  - `report_uploader` 不碰 `workspace/watch/`:不 POST `/watch/ops`、不 PUT `/watch/data/<id>`,不建 `watch/ops`、`watch/data`,不清 `watch/data/*.files`,不讀寫 `state/watch_uploads.json`;runtime 啟動時的暫存檔清掃也不再進 `watch/`。機器上既有的檔案(`workspace/watch/`、watch job 目錄與腳本、`state/watch_uploads.json`)原封不動。
  - 策略回報的 manifest 不再帶 `can_watch`(api 那把 key 24 小時 TTL 自己過期)。
  - Windows `file_watcher` 不再看 `watch/ops`、`watch/data`。Linux 的 `blave-agent-reports.path` 在 api repo,那兩行 `PathModified` 還在:目錄沒人寫就不觸發,觸發了也只多掃一次 `reports/`;api 拆看盤板時一併拿掉。
  - 對話脈絡不再讀也不再傳 `viewing_widgets`(`web_bridge` 丟掉 context 那一欄、`clamp_viewing` 拿掉)。`agent_turn` 的 `--viewing-widgets` 旗標留著、值不讀:換版那一刻舊 bridge 還可能帶它起新的 `agent_turn`,拿掉會變未知選項、整輪 exit 2。`--viewing-view=watchboard` 落到「認不得的視圖 → 不加脈絡」。
  - 工具分類拿掉 `watch`(`_KIND_SCAN`、`_STOP_STEP_TEXT`),外殼的 `act.watch`／`step.watch` 兩語字串同步刪(`shell/i18n/*.po`、`strings.js`)。還留著舊 `lib/watch.py` 的機器若呼叫它,狀態列顯示通用字(`unknown`)。
  - 測試 `tests/check_watch_retired.py`:一台留著 watch job(每分鐘)、待送 ops／data 的舊機器樹,旁邊放滿 20 個報告 job 與一份報告——報告 job 照排照跑、報告照送,watch 那邊零執行、零請求、檔案原樣(對未改的 runtime 會紅)。

## 1.1.115 — 2026-10-06(desktop 0.1.16)

- **外殼總覽(desktop 0.1.16;不在 runtime/ 但同一批出貨;api 必須先上:`openclaw/desktop_telemetry.py` 白名單、proxy 的幕後 id `deepseek/deepseek-background`、思考規則)**:自帶 API 金鑰(`shell/llmrelay.js` 本機轉送口,目前只有 DeepSeek:真金鑰不進任何子行程、只認寫死的目的地;每輪用量上限與並行排隊、DeepSeek 思考模式空回應重試、主回合開思考／幕後改 flash 關思考;連結畫面與設定 › 模型接入可貼金鑰、選模型,主鈕「連結」／「儲存」;`shell/connstore.js` 存連線)、埋點新值(`connect_done`／`first_reply_done` 的 kind `apikey`、`connect_failed` 的 `apikey_key／apikey_credit／apikey_net／apikey_other`、`turn_failed` 的 reason `cap`、`feature_used` 的 `apikey_setup`);綁卡／儲值入口埋點(預檢卡與 402 卡以外的十個入口,`feature_used` 新增 `bind_set／topup_set／bind_data／topup_data／bind_cloud／topup_cloud／bind_lib／topup_lib`,同樣要 api 白名單先上);Windows 補齊(寫死 Mac 的字分平台、缺金鑰策略頁的「去資料來源」回合中停用);雲端視角開著的策略在平台換了內容就補抓報告(回合結束那次早於同步、網頁發起的回合)。測試 `tests/check_shell_apikey_*.js`、`tests/check_shell_telemetry.js`、`tests/check_shell_missing_key.js`、`tests/check_shell_cloud_refetch.js`。
- **引擎旁支請求改走幕後 id(`agent_turn.background_model_env`;要 api proxy 先上)**:主模型是 DeepSeek 時(Blave AI proxy 與電腦版自帶金鑰轉送口兩種),`ANTHROPIC_SMALL_FAST_MODEL` 與 `ANTHROPIC_DEFAULT_HAIKU_MODEL` 設成 `deepseek/deepseek-background`(不在型錄裡),引擎的標題、WebFetch 摘要等旁支請求帶這個 id,proxy／轉送口照幕後規則改 flash、關思考;原本引擎沿用主模型 id,分不出旁支。本機自己的訂閱與 Claude 主模型不設。測試 `tests/check_background_model_env.py`。
- **背景摘要標成幕後呼叫(`session_store._llm_summarize`;要 api proxy 先上)**:滾動摘要請求帶 header `X-Blave-Purpose: background`,proxy 照它走幕後規則(flash、關思考);`thinking: {"type": "disabled"}` 欄位留著當舊 proxy 的退路(只在 `SUMMARY_MODEL` 是 DeepSeek 時帶)。思考規則只放 proxy 與電腦版轉送口兩處,呼叫點不各自決定。測試 `tests/check_summary_thinking_off.py`。
- **策略回報多帶 `type`／`market`(漏斗事件拆分用)**:`strategy_reporter` 從策略檔讀型別(檔頭 `# Type:` 的 A/B/C,規則同電腦版 `export.js`;沒檔頭但回測是組合 → C)與市場(原始碼引用了哪個 `lib.data` 抓價函式:`crypto`／`tw_index_futures`／`tw_stock_futures`／`tw_stock`／`us_stock`／`global_futures`／`mixed`;`fetch_twfutures_ohlcv` 看 `SYMBOL` 是不是 TXF/MXF/TMF 分台指期與個股期貨,沒有字面 `SYMBOL` 就不猜)。判不出來就不帶欄位,抽取失敗不影響回報。不改回報指紋:既有策略要等下一次內容或回測變動才會補上這兩欄。api 先上(舊 api 照收、只是不讀)。`tests/check_strategy_type_market.py`。

## 1.1.114 — 2026-10-05(desktop 0.1.15)

- **外殼修正(desktop 0.1.15;不在 runtime/ 但同一批出貨,`shell/main.js`、`shell/renderer/app.js`、`shell/telemetry.js`;要 api 先上)**:偵測本機 Claude Code／Codex 每次寫一行到 `~/Blave/state/detect.log`(找到的檔種 exe／cmd／ps1／無副檔名 shim／ChatGPT 內附、where.exe 看到哪幾種、登入檢查回傳碼、是否逾時、耗時;不記路徑與 CLI 輸出,超過 64KB 收成最近 200 行);`claude auth status`／`codex login status` 逾時 10→20 秒,兩條改成同時跑(整次最多 20 秒);新增埋點 `detect_fail`(`why`:claude_none／claude_timeout／claude_nonzero／claude_badjson／codex_none／codex_shim／codex_timeout／codex_nonzero,連結畫面偵測完每個不能用的 CLI 各一則、每日去重;api `openclaw/desktop_telemetry.py` 白名單同批)。測試 `tests/check_shell_login_path.js`、`tests/check_shell_telemetry.js`。
- **Windows 上 Codex 的收據顯示整串 PowerShell 包裝(`codex_engine._unwrap_shell`)**:除了 POSIX 的 `sh/bash/zsh -lc|-c`,也拆 `powershell.exe`／`pwsh`(可帶 `-NoLogo`／`-NoProfile`)`-Command|-c <腳本>`,並去掉 codex 自己加的 `try { [Console]::OutputEncoding=… } catch {}` 前綴(`codex-rs/shell-command/src/powershell.rs` UTF8_OUTPUT_PREFIX),收據受詞與分類只看模型寫的那句;認不得的形狀(陌生旗標、多餘參數、只有前綴)原樣回。macOS／Linux 行為不變。測試 `tests/check_codex_engine.py` 2c 節。

## 1.1.113 — 2026-10-04

- **報告被永久拒收不再靜默(`report_uploader`、`strategy_reporter`、`agent_turn`;要 api 先上)**:uploader 判死一份報告(api 400/413,或沒打到 api 就失敗:壞 JSON、sidecar 缺圖、本地預檢)時另記一筆事實到 `state/report_failures.json`(`origin` = api／machine,同 id 上傳成功即清;看盤板不記);`strategy_reporter` 把 `reports/failed/` 裡還在的那些搭 manifest 便車送 `report_failures`(最多 20 筆,讀失敗整欄省略),api 存起來給報告清單畫「上傳失敗」,machine 那種由平台發 P2 `report_rejected`;agent 下一回合開頭注入一行機器事實(每筆 `(id, at)` 只講一次,told 檔 `state/report_failures_told.json`;排程回合(ReportSink)不注入也不記標記,空回覆續跑沿用第一次算出的那一行;標題、原因裡的控制字元換空白、`]` 跳脫,不合法的檔名寫成「檔名不合法」),要它主動告訴用戶哪份沒上架、修好用同一個 id 重寫。測試在 api `tests/check_report_failures.py`。

## 1.1.112 — 2026-10-04(desktop 0.1.14)

- **Windows 上 Codex 引擎的 shell 指令全被擋(`codex_engine.build_args`)**:codex 0.160 在 Windows、沒設定沙盒模式、workspace-write、approval=never 同時成立時,每一條 shell 指令都是 Forbidden(stderr `rejected: blocked by policy`,`core/src/exec_policy.rs`);選沙盒模式的 setup 只有 TUI 會跑,只用 `codex exec` 的用戶永遠碰不到。現在 Windows 上多帶 `-c windows.sandbox="unelevated"`(restricted token + ACL,不提權、不改系統設定);用戶 `config.toml`(`$CODEX_HOME` 或 `~/.codex`)已設 `windows.sandbox`,或舊鍵 `features.windows_sandbox`／`features.windows_sandbox_elevated`／`enable_experimental_windows_sandbox` 時不帶(`-c` 會蓋過設定,不把 elevated 的人降級);頂層 `profile = "x"` 指到的 `[profiles.x]` 底下設了同樣的鍵也算(稽核 P2-2),profile 名稱不存在或型別不對當作沒設;讀不了 config 照帶。macOS／Linux 的 argv 不變。測試機(codex 0.160.0,RDP session)實跑:帶旗標兩條指令 exit 0,拿掉旗標同一 prompt 被 policy 擋。測試 `tests/check_codex_engine.py` 4c 節。

- **Windows 電腦版的 Codex 回合每條 shell 指令仍被沙盒拒跑(`codex_engine.run`)**:電腦版給子行程 `TMPDIR=os.tmpdir()`,Windows 上那是 8.3 短檔名(`C:\Users\ADMINI~1\...`)。codex 0.160 unelevated 沙盒把權限設定的可寫根(`TMPDIR` 經 canonicalize 展開成長檔名)跟舊版投影(`TMPDIR` 原樣)逐字比對,不一致就整條拒跑:`windows unelevated restricted-token sandbox cannot enforce split writable root sets directly; refusing to run unsandboxed`(`sandboxing/src/windows.rs`),沙盒 log 連 START 都沒有。直接跑 `codex exec` 的環境沒有 `TMPDIR`,所以重現不出來。現在 Windows 上 spawn codex 前拔掉 `TMPDIR`(POSIX 慣例;Windows 沙盒自己會把 `TEMP`／`TMP` 設成可寫,`windows-sandbox-rs/src/allow.rs`)。macOS／Linux 不變。測試機(codex 0.160.0,session 2、無 console 父行程+`CREATE_NO_WINDOW`、照 `childEnv` 組的環境)實跑:短檔名 `TMPDIR` 重現拒跑;換長檔名即通過;修正後的 `run()` 讀檔與 `tempfile` 寫入都 exit 0。測試 `tests/check_codex_engine.py`。
- **外殼修正(desktop 0.1.14;不在 runtime/ 但同一批出貨,`shell/main.js`、`shell/renderer/app.js`、`suggest.js`、`index.html`、`telemetry.js`、i18n)**:Windows 偵測 npm 版 Codex(略過無副檔名 shim、補巢狀平台套件路徑;where.exe 固定 cwd、只收 PATH 內結果,不撿工作目錄裡的 codex.exe/claude.exe);Codex 型錄空時每輪收尾重讀,剛裝好的電腦模型選擇器會出現;安裝識別碼從 設定 › 隱私 搬到 設定 › 一般 › 關於;建議下一步加關閉 ×(× 或 Esc 收合、焦點回輸入框),`feature_used` 加 `suggest_closed`(api 白名單同批)。

## 1.1.111 — 2026-10-03(desktop 0.1.13)

- **外殼策略庫轉換 UI(desktop 0.1.13;spec-0.1.13-library-conversion §1–§8;不在 runtime/ 但同一批出貨,`shell/renderer/library.js`、`newstrategy.js`、`index.html`、`library.css`、`telemetry.js`、i18n)**:本機沒登入、或登入但付不出資料費(沒綁卡 / 餘額不足 / 查不到帳號狀態,含 `dataAccess` 為 null)時,清單分「現在就能用」與第二組(要先登入 / 綁卡後能用 / 儲值後能用 / 帳號狀態確認後能用),閘門卡掛在第二組標題下;沒登入時第一組只放官方 × 免費 × 不用 Blave 資料的策略(`libAnonOk`),已登入時第一組是 `blave_data = none` 的;有卡與雲端平鋪。詳情主鈕:免登入策略沒登入也是「用這支」(主行程走匿名 `/public_code`),其他沒登入只講登入;要資料(含未標)的登入後才講綁卡,鈕下第一句看資料需求、第二句看原因;分組中的免資料策略鈕下講「只用交易所公開價格」。`lib.gate.noCard` / `noBalance` / `unknown` 退役、清單頂端的 `#lib-gate` 拿掉。上網找點子:歡迎頁第二顆籤、策略庫頁首句尾、第一組空、市場空四個入口共用 `libIdeaOn`(這台電腦 × 內建瀏覽器開著 × 引擎跑得動),開同一個框(殼同新增策略框,市場三選一 + 方向選填 + 預覽 + 誠實句,Blave AI 才講費用)。頁首說明拿掉「官方策略免費…」那句。埋點:新事件 `lib_pick{data}`(本機「用這支」回合跑起來)、`idea_sent{from}`,`feature_used` 新名 `lib_installed`、`library_no_new`(api 白名單同批)。
- **電腦版資料卡只在真的撞到資料牆時出(0.1.13 策略庫轉換;spec §9 D1)**:`data_access_rule` 的 access=0 段改寫——事實句從「這台沒有 Blave 資料」改成「用到 Blave 資料的 `lib/data.py` 呼叫會停在 `DataAccessError`」;講缺資料、掛 `<blave-card:data-access/>` 只在這一輪真的撞到 `DataAccessError` 時,用戶開口要資料集但沒撞牆不出卡(先打,不憑事實段就說拿不到);台股單檔日線寫明「先走交易所 / FinMind,失敗才要 Blave」,不再說台股資料一律拿不到。只影響電腦版(BLAVE_DATA_ACCESS 只有外殼會設);雲端機 prompt 不變。
- **群益台指期單的成交回報晚到也照實記(`lib/order_capital.py`、`manager/reconciler.py`、`manager/flatten.py`;已隨 blave-agent VERSION 2026-10-03-e 出貨,這裡補記)**:8/17 實測成交回報 15–30 秒才到,單在 15 秒逾時就回 `sent`／0 口,self_ledger 帳本照 0 記、下一輪重複下單。現在看起來沒成交完或沒回報時再等最多 30 秒(`LATE_REPORT_S`)收晚到的回報,等待中 COM 出錯也把已確認的口數回傳(帶 `error`);等完仍未確認或只成交一部分 → 對帳器寫一筆下單失敗紀錄(平台轉成 P1 `order_error`:工作頁、TG、email),叫用戶到群益確認實際部位,照常繼續跑、不 HALT(Wei 拍板)。每張單最多多等 30 秒。全部出場等進行中的執行改成最多 90 秒(一張群益單最長 15＋30 秒,反手兩張共用同一個進行中標記)。測試 `tests/check_capital_late_fill.py`(新,虛擬時鐘跑真的 `_await_fill`)。
- **回合結束後的背景回測與假承諾回報(2026-10-03)**:`NO_LATER_TOOLS` 加 `ScheduleWakeup`／`PushNotification`／`RemoteTrigger`(claude 2.1.239、2.1.281 內名稱已核);新 PreToolUse Bash 守門 `_bg_guard_hooks`(**所有回合都掛,含雲端**——雲端 `KillMode=process` 同樣受害;語言/排程器兩道照舊只掛電腦版):`run_in_background` 一律拒絕;前景啟動回測/掃參(`strategies/…py`、含 `-X utf8`,`lib.runner|param_scan|walk_forward|validation`)而 `timeout` 低於 min(這一輪 Bash 上限, 這一輪還剩的時間)的拒絕(會被 CLI 轉背景、回合結束被殺,09-28 事故路徑);只放行 `nohup`／`setsid` 開頭、結尾單一 `&` 的脫離啟動。拒絕理由只給單一指令的 python `time.sleep` 輪詢(2.1.281 實測可用;開頭 `sleep N`≥25 會被 CLI 擋)。上限在呼叫當下讀 `options.env`(續跑會換小),剩餘時間用續跑判斷同一條式子。另:還原重跑的分類多認 `BatchIncomplete` 與 Type C 0 筆交易為 DATA(可再跑一次)。測試 `tests/check_bg_backtest_guard.py`(新)。**機隊掛載:發版前在 29026 跑一個真實回合，確認 hook 有觸發。**
- **runtime 寫檔不再跟著 agent 預先放好的 symlink 走(稽核 2026-10-02 N1 的 runtime 半,隨 desktop 0.1.13)**:原本 43 處「固定暫存檔名 `path + ".tmp"`(或 pid 檔名)寫好再 `os.replace`」,agent 能在 workspace / state 裡先把那個名字做成指向外面的 symlink,`open(tmp, "w")` 就把內容寫到 runtime 那個用戶寫得到的任何地方——其中 `.env`(`_cmd_credentials` / `_cmd_credentials_remove`:agent 寫得到的行加交易所 key)與 `report_uploader.log_error` 的檔尾改寫內容是 agent 控制的。新 `atomic_file.py`:`replacing(path)` 用隨機檔名 + `O_CREAT|O_EXCL` 建暫存檔(名字已被佔走就 `FileExistsError`,不寫)、寫完才 replace,只清自己建的暫存檔;權限預設同 `open()`,`.env` 建檔即 0600(`fchmod`),Windows 雲端的 ACL 走 `prepare`;`telegram_bridge` 沿用 `replace_retry`。`log_error` 的 append 改 `append_line`(`O_NOFOLLOW`)。`events.py` 被 `lib/events.py` 以檔案路徑載入(sys.path 沒有 runtime/),改在函式內才 import。沒換的 7 處(搬檔、log 輪替、symlink 建立、已經是隨機名的群益 vault)列在測試的審過清單。測試 `tests/check_runtime_atomic_file.py`(新:照 PoC 種 symlink 跑真的 `_cmd_credentials` / `log_error`;列舉 runtime/ 每個 `os.replace` / `os.rename`)。
- **同一類的 append 與 reports/ 底下的搬檔、刪檔(續上一條)**:append 寫入改走 `atomic_file.open_append` / `append_line` / `touch`(`O_NOFOLLOW`),包括 `state/audit.jsonl` 兩處、`state/execution/kick`、`state/flatten.log` 兩處、`state/reconciler.log` 兩處。`events.append` 自己 inline 同樣的 open,因為策略行程用檔案路徑載入它。`report_uploader` 的 `_retire`、`_prune_sent`、`_sweep_orphan_files`、`_clear_failed` 改走 `atomic_file.SafeDir`:從 workspace 一層一層用 `O_NOFOLLOW` 開目錄,之後只用那個 fd 操作。原本 agent 把 `reports/sent` 換成指向外面的 symlink,「只留最近 20 份」就會刪掉那個目錄裡其餘的檔;換 `reports/failed` 會刪掉外面同名的 `<id>.json`;搬檔則把 agent 取名的 `<id>.json` 放進外面的目錄。Windows 沒有 dir_fd,改成開目錄時檢查 realpath 必須在 workspace 底下(junction 不用權限就建得出來，檢查之後的競態不在保護範圍)。`report_runner.py` 檔頭說明改正。測試同一支擴充:列舉 append、`O_APPEND`,以及沒有 `O_EXCL` / `O_NOFOLLOW` 的 `O_CREAT`(鎖檔、`write_json_600` 列理由);刪檔與搬檔有 PoC,也模擬「打開之後才被換成 symlink」;強制走 Windows 分支再驗一次;Windows 換行比對與 `open()` 同 bytes。
- **workspace 裡的一般寫檔、殘留暫存檔(續上一條,code 稽核 audit-sec-runtime-tmp-013)**:直接 `open(path, "w"/"wb")` 寫 workspace 的地方改走 `atomic_file`,包括 `command_listener._beat`(電腦版每 5 秒一次,symlink 會把外面的檔截斷)、`order_errors.json`(內容來自 agent 寫得到的那份)、`report_jobs/<id>/` 的 `run.log`、`.lock`、`.degraded_alert`、升級提示檔、雲端附件 `tmp/inbound/<name>`;子行程即時寫的 log(`mgmt_backtest.log`、策略版本 `rerun.log`)改 `open_truncate`(截斷但不跟 symlink)。`BASE/state` 底下的寫檔不在電腦版 Codex 沙箱的可寫範圍內(可寫的只有 workspace 與暫存目錄),雲端 runtime 與 agent 又是同一個用戶,所以只列理由不換。崩潰留下的隨機名暫存檔:runtime 啟動時清一次(10 分鐘以上);`.env` 的暫存檔(裡面是明文 key)在 `_cmd_credentials` / `_cmd_credentials_remove` 的 .env 鎖裡另外清(60 秒以上,外殼的寫法也算)。`pending_status` 不把 runtime 自己的暫存檔算成「寫到一半的報告」。SafeDir:Windows 分支遇到不存在的目錄改丟 `FileNotFoundError`(之前每次上傳成功都會多印一行假錯誤);建目錄時另一個行程先建好也照樣打開。測試多一張一般寫檔的審過清單。
- **回測「交易次數」只算 |Δw| ≥ 0.00005 的權重變化(desktop 0.1.13 #9,`lib/analysis.count_trades`;`lib/runner.py` Type A／C、`lib/walk_forward.py` 樣本外與各輪)**:跟 `stats['trades']` 寫到小數 4 位的同一條,交易次數 = 進出場紀錄的筆數。量測:官方 #102(SOL Supertrend,波動率調倉)兩份本機回測 2156 vs 2095、2112 vs 2051,差的 61 筆全是四捨五入成 0 的微調,沒有 nan／價格 ≤ 0 被丟、沒有截斷。**對外數字會變**:同一份碼更新 lib 後重跑,交易次數變少(#102 這次 2168 → 2107),版本比較框的「交易次數」新舊兩版會差這一塊;已上架策略在策略庫的數字要重新上架才變;權重只有微調的策略會變成 0 筆並出 0 筆警告。**同一版也會對不上**:沒改碼重跑時不鑄新版(`_same_code_version`),版本紀錄存的 `trades` 還是舊定義,報告的 stats.json 是新定義,直到改碼產生新版。手續費照舊算全部 Δw;參數掃描與樣本外驗證挑參數時「完全沒動過」的排除規則不變(只改報出來的次數)。測試 `tests/check_trade_count.py`(新)。
- **拒單帶分類 token(desktop 0.1.13,spec-0.1.13-order-copy #14;`lib/reject_token.py` 新、各 `lib/order_*.py`、`lib/portfolio.py`)**:認得的拒單在錯誤字串最前面加 `[order_reject:<kind>]`(insufficient_margin / below_min_size / symbol_unavailable / key_permission / reduce_only_rejected / paper_margin),外殼與網頁只認這個 token 翻白話。代碼只收官方文件或實測過的:Binance -2019、-2010(訊息是 insufficient balance 那一種)、-2022、-4118;Bybit 110004/110007/110012/110045、110017;OKX 51008、51020;Gate.io BALANCE_NOT_ENOUGH;金鑰被拒一律用各家 `account_*._CREDENTIAL`;lib 自己擋的低於最小量、合約不存在/暫停、模擬帳戶現金不足/非 USDT 報價/台指期保證金。**沒分類(照原文顯示)**:BingX 的保證金與只減倉代碼、OKX 只減倉、Gate.io 其餘 label——查不到官方逐字;群益這版不分類。`_record_order_error` 把被呼叫端前綴推到後面的 token 移回最前面,200 字截斷後還在;TG／電腦版通知那一句拿掉 token。錯誤的型別與 `code` 屬性不變。workspace 只更新一半(`lib/reject_token.py` 沒落地)時各 order lib 退回不帶 token,下單照常。測試 `tests/check_reject_token.py`(新)。
- **外殼下單 UX(desktop 0.1.13,ux-order-1-4-5 §1/§2/§3 與 order-copy #8/#12/#14;`shell/renderer/trade.js`、`trade.css`、`app.css`、i18n、`shell/telemetry.js`)**:合計列下的倍數提醒三級(`LEV_T1/T2/T3` = 1/5/10;只在有未存改動時;合約列才講交易所槓桿要設幾倍、Binance L>5 接子帳戶 5 倍那句;真錢 ≥10 倍確認框要勾 `tr.lev.ack` 才能存;模擬帳戶 5 倍起 `tr.lev.lossPaper`);金額表加「訊號」欄、表頭「金額」、表下 `tr.amountFoot`;部位表同標的兩支以上有金額的策略出「N 支策略」拆解;解除暫停會平倉時鈕與原因行換「平倉並解除暫停」、確認框逐筆列出部位與讀到的時間,部位改用即時讀帳數(讀帳失敗/過期才退回快照);連接框第一段子帳戶建議;暫停框主鈕「暫停開新倉」;投資組合策略被鎖改講「要先更新」並在選擇策略框給更新出口(`tr.cloud.typeC` 退役);拒單六種白話句與部位表那一行「請 agent 查原因」(只填本機聊天框、不送出);群益口數單的「大台（TX2610）」改讀 `legs[].resolved_symbol`(lib 的 order leg 與全部出場的 leg 都帶上月份合約,orders.jsonl 的 symbol 仍是帳本 key);口數／金額格打到一半或打錯的原字跨報告重畫保留(設計稽核 B7),沒動過的舊小數口數點名 `tr.badLotsOld`。模擬帳戶 10 倍上限在外殼一起退役(smallfixes #5 / #13,配合 `lib/order_paper.py` 拿掉引擎上限):`TR_PAPER_MAX_LEV`、`trLevCheck`、`tr.levBlock` / `tr.levStillOver` / `tr.levOverShort` 與 `.over` 紅色拿掉,倍數一律墨色,超過 10 倍照樣可存;`tr.err.paperLev` 與它的解析留著給還沒更新 lib 的機器。稽核跟進:按「儲存」先把每一格重驗一次(不靠 blur);解除暫停的部位,即時讀帳失敗或過期、而且舊快照說空的 → 「可能」框,不判成不會平倉;self_ledger 帳本空但那一輪有下單 → 不知道;讀不到帳本換 `tr.relX2TitleN`/`tr.relX2BodyN`;確認框列出「改成 0」的策略(`tr.saveZeroed`);`tr.err.paperLev` 句尾改「請調低金額」;`tests/check_web_desktop_parity.js`(新)比對兩個表面的 LEV_T 與幣別對照表(BLAVE_WEB_DIR,找不到就紅)。埋點 `feature_used` 加 `trade_lev_ack`、`trade_net_open`、`trade_err_ask`(api 白名單同批)。
- **外殼小修(desktop 0.1.13 小修 spec;不在 runtime/ 但同一批出貨,`shell/renderer/trade.js`、`report-trades.js/.css`、`app.css`、`versions.js`、i18n)**:
  - 群益口數存檔確認框:那一列名目(口 × 點值 × 指數)超過 TWD 淨值 5 倍(`LEV_T2`,槓桿提醒 1／5／10 的第 2 級)、或沒有報價／淨值時大台 ≥ 50、小台 ≥ 200、微台 ≥ 1,000 口,那一列下面多一句提醒(`tr.txfBigNotional`／`tr.txfBigLots`,灰記號、不擋、不上紅,沒改的舊列也檢查)。
  - 口數格只收整數(可帶千分位,空白 = 0);小數、負數標紅並擋儲存(`tr.badLots`),不再把 2.9 截成 2。
  - 讀帳失敗時的帳戶幣:讀到的 → 那家的固定幣別(`CX_VENUES[].ccy`、模擬 USDT、群益 TWD;`tests/check_venue_ccy.py` 逐支對 `lib/account_*.py`)→ 自訂交易所查不到就不帶幣別、不出倍數,改講 `tr.ccyUnknown`。不再寫死退成 USDT。
  - en 口數單複數:1 口用 `tr.lotUnit`／`tr.txfConfirm1`／`tr.txfConfirmNoQuote1`／`tr.txfBigNotional1`(`trLotsKey`)。
  - 進出場紀錄窄框(清單 ≤ 560)每一列固定兩行:方向+數量+種類一行、價格與部位一行;各段不在內部斷行。
  - 隱私面板 `priv.collect.3` 改寫「作業系統與版本」(Windows 也是這一句)。
  - 群益商品名:下單紀錄與總覽事件寫「大台（TX2610）」(代碼等寬),交易所部位表的口數列寫商品名。

## 1.1.110 — 2026-10-03

- **SDK 鎖檔漏了平台專用的相依(1.1.109 canary 抓到:uid=1 Windows `sdk_sync` 被 `--require-hashes` 拒裝,`pywin32>=311` 沒釘)**:pip 的 `--platform`/`--python-version` 只挑 wheel,requirement 的環境標記仍用跑 pip 那台 Mac 判斷,所以 Mac 上產的鎖檔漏了 mcp 的 `pywin32; sys_platform == "win32"`(兩個 Windows 鎖檔),也漏了 anyio 的 `exceptiongroup; python_version < "3.11"`(Linux py3.10 鎖檔,下次換 pin 才會炸)。`publish.py lock` 改成:版本與 wheel 仍由 pip 挑,套件集合改以各平台自己的 PEP 508 標記(`TARGET_ENV`)重算閉包,pip 因主機標記漏掉的補成額外 root 再解,直到集合穩定;只用 pip 與它內附的 `packaging`,沒有新依賴。`publish` 前置檢查新增完整性:每個鎖檔都要等於「在該平台標記下、以 PyPI 上該版本 Requires-Dist 算出的閉包」(多、少、版本不符都擋;要網路,約 20 秒)。五個鎖檔重產:兩個 Windows 多 `pywin32==312`,Linux 多 `exceptiongroup==1.3.1`,Mac 兩份不變。Windows 上 pin 目錄的 pywin32:`sdk_pin.add_dir` 先以完整路徑載入 pin 目錄 `pywin32_system32` 的 DLL(venv 自己的 pywin32 開機時已登記它的 DLL 目錄,pywintypes 又是用檔名載入,不先載會混到兩個版本),自我驗證在 Windows 另 import `pywintypes`、`win32api` 並確認來自新裝的目錄。測試 `tests/check_sdk_pin.py` 5b 節。

## 1.1.109 — 2026-10-03

- **SDK 版本跟著 runtime 發版走**:新增 `runtime/SDK_VERSION`(0.2.159,唯一的 pin;provision 與電腦版 `AGENT_SDK` 對齊它,`tests/check_sdk_pin.py` 釘一致)與 `runtime/sdk-lock-<平台>.txt`(`python publish.py lock` 產生、跟 pin 一起 commit:整棵相依樹逐套件釘版本,附該版本每個 wheel 的 sha256;publish 缺檔或不是這個 pin 就拒絕,並隨 tarball 出貨)。新 release job `sdk_sync.py`(Linux `blave-agent-sdk.timer` 以 blaveagent 跑、每 30 分鐘;Windows `blave-agent-sdk` 排程)在 venv 版本低於 pin 時,用本機平台那份 lock 以 `--require-hashes` wheel-only 裝進 `$BASE/sdk/<pin>.tmp`(沒有對應平台的 lock 就不裝、記 error)→ 子行程照開輪的方式自我驗證(從 .tmp import claude_agent_sdk、mcp.server、mcp.shared.memory,建一個 in-process MCP server,`__version__` 等於 pin,實跑 `_bundled/claude --version` 等於 `__cli_version__`)→ rename → 寫 `.ready`。不降版(venv ≥ pin 不裝也不刪;比 venv 舊的 ready 目錄只把 `.ready` 改名退出輪替)、pip 前剩餘空間要 ≥ 1.5GB、同一 pin 連敗 6 次停 24 小時、pip 上限 700 秒(整輪落在 unit 的 1200 秒內)。只在成功安裝後才清到「目前+上一個」pin,有對話在跑就延到下一輪(判斷照抄 updater `turn_in_flight`),state 檔遺失或損壞時一律不清。`agent_turn` 改由 `sdk_pin.load()` 取 SDK:pin 目錄的 `.ready`(O_NONBLOCK + 一般檔才讀)等於 pin 且內建 CLI 在,才排到 runtime 目錄之後、venv 之前,並照 site.py 重播該目錄的 `.pth`(pip --target 不會跑;為 pywin32 這類套件,另把 `pywin32_system32` 加進 DLL 目錄);import 失敗就清掉那個目錄載入的模組、改用 venv、把 `.ready` 改名 `.bad`——下一輪 sync 記一次失敗並重裝。portfolio 回報新增 `sdk`(`pin`、`active`=pin/venv、`sdk`、`cli`,沒切過去時帶 `error`/`fails`/`skip`)。`publish.py` 新增 `publish --canary`/`promote`(promote 只在 canary 版號比正式新、且 tarball 的 sha256／大小對得上時才寫;api `_RELEASE_CANARY_UIDS` 先發)。**規矩:改 pin 的那一版不得包含必須用新 SDK 才跑得動的程式碼**——job 裝好之前那幾分鐘,新 runtime 會配舊 SDK。api 先上(canary 分流、systemd unit 檔在 api repo)。測試 `tests/check_sdk_pin.py`(`--net` 另驗 lock 解析)。
- **Blave AI 型錄升到 Sonnet 5.5／Opus 5.5／Fable 5.1**:看圖改用 `anthropic/claude-sonnet-5-5`(`model_prefs.VISION_MODEL`),切換模型提示的範例 id 跟著換,並註明 `/v1/models` 裡帶 `legacy: true` 的舊型號不要選。api 先上(proxy 型錄要先認得新 id),舊 id 照收不斷線。

## 1.1.108 — 2026-10-02(desktop 0.1.12)

- **Windows 對帳器在第一次載入 numpy 時永久卡死(0.1.12 Windows 真機 e2e)**:`local_daemon` 的父行程監看在 Windows 用一條執行緒對 stdin 做阻塞 `read(0)`,CRT 在整段等待期間握著 fd 0 的鎖;同一行程裡 numpy 的 OpenBLAS DLL 初始化(在 loader lock 底下)要拿同一把鎖 → 死結,直到 app 關掉 stdin。對帳器(`--run-reconciler`)與 daemon(`--secret-stdin`)都跑這條監看;模擬帳戶每次要價格(`paper_data` → 策略 `fetch_data` → `lib.data`)必中,所有交易所在同方向調整部位時的 drift band(`portfolio._daily_sigma` → `lib.data`)也會走到。現象:「補齊部位」後實際一直 0、約數分鐘後畫面說「下單停了，不是你按的」、再按啟動卡在「啟動中…」。修法:`_wait_parent_gone_nt` 的 stdin 監看改成 `PeekNamedPipe` 輪詢(每 0.2 秒,`PEEK_S`),只在有資料時才讀,寫端關掉(ERROR_BROKEN_PIPE)= 父行程關了 stdin;不是 pipe 的 stdin 退回原本的阻塞讀。POSIX 路徑(select + read)不變。測試 `tests/check_parent_watch_peek.py`(新;Windows 上真的開監看再 `import numpy`,舊讀法當對照會卡住)。

## 1.1.107 — 2026-10-02(desktop 0.1.12)

- **由 runtime 修掉沒更新 workspace 的機器上那份壞 K 線快取(雲端版本落後 D 案)**:api `/kline` 10-01 前會多回一根 end_date 隔天的殘缺 bar,舊 lib 把它併進 `cache/kline2_*` 不再重抓的過去月份;lib 換 kline3 只到得了有更新 workspace 的機器。新增 `kline_cache_heal.py`,`portfolio_reporter` 回報與 ack **之後**跑:不刪不改檔,只把受影響的過去月份檔 mtime 撥回該月月初(不跟 symlink),讓舊 lib 自己的 `_written_before_month_end` 補抓(merge keep='last',修好的 api 蓋掉那根)。檔案從不消失,進行中的自動下單那一輪不會讀不到檔。
  - **代價(照實)**:被標記的目錄下一次被讀到時,讀取範圍內所有被標的過去月份重抓一遍——實務上是 START 到上個月。單支 `fetch_kline` 是一段區間、每 365 天一個請求(3m 等 sub-5min 每 30 天);Type C 的 `fetch_kline_batch` 這些月份早於預抓窗,會掉到逐 symbol 的單支請求,約「symbol 數 × ⌈歷史天數/365⌉」。機器 key 的上限是 500 次／5 分鐘(api_plan_required,per key 與 per IP 各一桶):100 檔 × 3 年 ≈ 300 次在上限內;約 160 檔 × 3 年以上的日線組合可能在收盤那一輪撞 429,`_retry_get` 退避(2→64 秒)後仍會完成,但那一輪會晚幾分鐘。交易所端:api 對過去整月讀自己存的 data.binance.vision 月檔(不吃 Binance weight),只有近 45 天走 fapi,且這段 api 已經存著。
  - **節流**:每台先隨機等 0–6 小時(全機隊不在同一個 bar close 一起抓),之後每小時最多標 20 個目錄;快取很大的機器會分好幾個小時標完,快的週期因此分散在多個 bar close。日線以上的組合在下一次收盤仍可能一次重抓整個 universe(上面的估算)。
  - **範圍**:過去月份、在 min(FIX_TS 10-03 08:00 UTC, 開始修補的時刻)之前寫的、不是空月標記;1 分／5 分(1m、1min、5m、5min、5T 等寫法都算)那根是完整 base bar,只標近乎空的月份檔(批次冷抓把那根單獨寫成下個月的檔、被當成完整)。lib 已是 kline3、或是 2026-08-11 以前沒有補抓機制的 lib:記 `skipped`(`lib: kline3`／`pre_refetch`),不掃描。
  - **紀錄**:`state/kline2_heal.json`(`waiting`/`healing`/`done`/`partial`/`skipped`),以 `kline2_heal` 帶在 portfolio 回報裡(api 原樣存進 `agent:portfolio:{uid}`)。每一步先寫進狀態檔才動檔,狀態檔寫不進去就完全不修;有錯的那一輪整趟重來,最多 3 趟,重來時跳過開始修補後 lib 已補過的檔。
  - **出貨閘門**:api 的 /kline end_date 不含端點修正(origin 上是 c604255c,a737850f 的 cherry-pick)必須已在 prod、且上線早於 FIX_TS;否則舊 lib 會從還沒修的 api 把壞 bar 補回去、mtime 晚於月底而永久不再補。晚了就把 FIX_TS 改成「實際部署 + 1 天」再發。
  - 測試 `tests/check_kline_cache_heal.py`(用 lib 自己的 `_extend_cache_monthly` 端到端驗證壞 bar 被換掉;21 個突變全殺)。
- **外殼金額表的台指期列改成口數(desktop 0.1.12,查證報告 verify-order-ux-claims #1;不在 runtime/ 但同一批出貨,`shell/renderer/trade.js`、`trade.css`、i18n)**:標的是 TXF／MXF／TMF 的列(同 `command_listener._TXF_ASSET_SPECS`、網頁 `TXF_SPECS`,看標的不看綁哪家),金額格的單位固定「口」(不跟帳戶幣,讀帳失敗也一樣;窄寬不收)、數字鍵盤、aria 講口數、小數取整數部分(同網頁 parseInt,離開欄位回寫);標的欄寫商品名(微台／小台／大台)。合計與目標部位先換成參考金額(口 × 點值 × 指數,同網頁 `txfRefMoney`);報價跟網頁同一支(api `GET /studio/charts/twfutures/txf_summary?symbol=TXF`,匿名可讀):主行程 `txfQuote` 取、5 分鐘快取、失敗回上一份並 60 秒內不重問,經 preload `txfQuote`(IPC `txf-quote`)給畫面,只在雲端視角畫到口數列時才問;報價進金額表簽章,回來的值下一輪輪詢就畫上。口數換出來的參考金額(目標部位、合計、確認框)固定標 TWD、不經帳戶幣(讀帳失敗時不會把台幣標成 USDT;設計稽核第二輪 R2-S2),表下「金額單位」那一行只要有一格畫成錢就出(R2-S1)。合計與確認框合計同網頁 `pfRefTotal`:有錢的口數列 → 合計標 TWD;口數列與一般列都有錢、帳戶幣又不是 TWD → 不把兩種幣相加,畫「—」;倍數只在合計幣別 = 帳戶幣時才出。問不到(離線、api 錯)照網頁退回「—」、不出倍數(原本口數當錢加總除以 TWD 淨值,顯示約 0.00x)。口數列不掛最小進場額;確認框列「N 口商品」。同一個口數在別頁也照口畫:下單紀錄與總覽事件的口數單(asset_spec 是 futures_contracts 或交易所是群益,同網頁 lotBased)寫「N 口」、窄寬不收,下單紀錄的 title 改掛名目市值(口 × 成交點 × 點值 TWD,`tr.orderNotional`;點值單上優先、舊列照群益解析代碼查);策略版本守門框的金額是口數時改用 `ver.guardLeadLots`(zh「{lots} 口在跑」,設計稽核 S1),剛好 1 口時用 `ver.guardLeadLot1`(en「{lots} lot」,同網頁 `workspace_ver_guard_lead_lot1`);交易所部位表的口數列(`trIsLot` 或代號是 TXF／MXF／TMF)目標、實際、差額與「不歸 Blave 管」都寫「±N 口」(`trLotsInto`,同網頁 paintVenueLots;設計稽核 B1),窄寬不收「口」;表下「金額單位」那一行在全是口數列/口數單時不出。字串沿用網頁譯法(`tr.lotsUnit`、`tr.lotsAria`、`tr.txfConfirm`、`tr.txfConfirmNoQuote`、`tr.txfProd.*`、`tr.orderNotional`)。對帳器與下單 lib 不動。
- **外殼部位表的策略名可點(desktop 0.1.12,spec-0.1.12-pf-strategy-link;不在 runtime/ 但同一批出貨,`shell/renderer/trade.js`、`trade.css`、`shell/telemetry.js`)**:自動下單「部位」金額表的策略名在清單上有那支時是 `<button class="pf-strat">`(canon「表格代號連結」:hover 底線＋換 ink-2、熱區撐滿整格、`.sub-sym[title]` 蓋在熱區上),點了開那支的「進出場紀錄」;Type C 落「回測數據」,沒有回測由 `rpTab` 退「程式碼」、時光機由 `verShowTab` 接手;分頁在 `stratSelect`／`rpCloudSelect` 之前就定。不在清單 → 照舊純文字;畫的時候在、點下去那刻不在(本機 `TR.list`,雲端清單 code OK 且沒有)→ 原地換成文字、唸 `res.gone.strat`、不換頁;本機清單說在、`stratSelect` 卻讀不到 → 回「部位」並唸同一句(設計稽核 C2)。輪詢重畫部位分頁時,鍵盤焦點在策略名或表外的鈕(選擇策略、還原、儲存、區段標題的說明鈕)上 → 重建後還給同一顆(策略名認 `data-name`、其他認 `data-fk`);那一顆沒了、停用或在收起的儲存列裡就給 `#tr-tab-pos`(設計稽核 S1,同網頁表外鈕那一案)。`.pf-scroll` 四邊留 4px 給 focus 框(負 margin 抵銷,760 上限跟著加 8)。返回照舊走側欄「自動下單」、回到「部位」。埋點 `feature_used` 新增 `trade_strat_open`(本機確定打開才送、雲端照開就送;api 白名單同批)。沒有新字串。
- **偷看未來檢查不再誤判美國／台灣假日(desktop 0.1.12,`lib/runner.py`、`lib/data.py`)**:外部日資料(美股、台股籌碼)用 `align_feed` 接到 24/7 的 K 棒上時,假日那天永遠不會有資料列——完整回測裡那幾根是中段 NaN(沿用部位),截斷重跑時卻被 `align_feed` 當成「該到未到」從尾端切掉,檢查拿 NaN 去比、判成偷看未來而拒絕回測(實測:BTC + SPY 濾網,截在 2023-04-09 Good Friday 後)。現在截斷重跑期間 `align_feed` 會記下自己切掉的 K 棒,檢查只放過**這幾根**;截斷結果裡少掉的其他 K 棒照舊算差異。測試 `tests/check_lookahead_guard.py` 加一例(每週五當假日)與「沒被 align_feed 切的缺 K 棒照樣抓」。
- **美股日線稽核修正(desktop 0.1.12,`lib/data.py`)**:電腦版閘門下移到發請求的最底層——Yahoo 的 `_yahoo_session`(每個直接請求都經過它)與 yfinance 抓取函式,直接叫私有函式或拿 session 在雲端也一個請求都不送;雲端排程報告(`BLAVE_MODE=live`+`BLAVE_SCHEDULED_RUN=1`)改回「美股資料目前只在電腦版可用」。Yahoo 回 200 但沒有 bar、yfinance 沒資料、yfinance 把缺的 adjclose 用 Close 補上(區間內有配息卻 Adj Close 全等於 Close)都算失敗、不寫快取。429 重試完仍被擋 → 這個程序 15 分鐘內不再問 Yahoo;yfinance 丟 YFRateLimitError 同理。yfinance 改用 `config.debug.hide_exceptions=False`(`raise_errors` 已棄用)並帶 `actions=True`。`align_feed` 的 `us_trading_days` 在歷史中段因美國假日填 NaN 時印 ⚠️(幾根、哪一天、多半是假日),不加假日表(Wei 拍板)。
- **策略套件加 yfinance(desktop 0.1.12,`shell/main.js` `WORKSPACE_DEPS` 7 → 17 個)**:yfinance 1.7.0 與它拉進的 curl_cffi、lxml、peewee、protobuf、websockets、beautifulsoup4、multitasking、platformdirs、pytz 全部釘版,yfinance 排最後;三平台 cp312 wheel 與兩種裝法 freeze 相同已驗。既有用戶的記號檔內容變了,下次開 app 補裝這十個(mac arm64 約 13 MB、x64 約 9 MB、win 約 8 MB)。
- **美股日線(desktop 0.1.12,不在 runtime/ 但同一批出貨)**:`lib/data.py` 新增 `fetch_usstock_price(symbol, start, end, headers=None)`——只在電腦版(`BLAVE_AGENT_LOCAL=1`)抓,先打 Yahoo v8 chart(誠實 UA、自己的 session 與每秒 1 次節流),失敗退 yfinance(`auto_adjust=False` 取原始再用同一個還原式);還原口徑 = yfinance `auto_adjust=True`(OHLC × adjclose/close,量不還原)。快取一檔一個整段快照,有新 bar 可能已定才整份重抓、不合併(拆股/配息會改寫全部舊 bar)。雲端主機丟 `UsStockUnavailable`(訊息含「美股資料目前只在電腦版可用」)、上線 tick(電腦版也沒帶該旗標,`BLAVE_MODE=live`)丟同一型別但說「美股策略目前還不能上線」,都在發請求前就擋。`FEED_TIMING['usstock_price']` = 紐約 17:00(時區帶夏令),當天未定的 bar 不進結果也不進快取;`align_feed` 新增 `us_trading_days`,並修掉 bars 全落在週末時候選日為空的 IndexError(台股 feed 同一處)。`_sanity_check_ohlc` 新增夾擠檢查:開/收落在高低之外 → 撐開高低並印 ⚠️(不丟 bar;現有快取實測:加密/台指期/Yahoo 0 根,Blave 台股原始日K 76/168k 根,6669、6770 上市前)。`lib/quality_check.py` 把它算成標的自身價格(不觸發 PLOT_SERIES 提醒)。`references/lib.md` 新增 *US stocks / ETFs* 一節、`references/strategy-code.md` 補公布時間一列,`AGENTS.md`(瘦身後的 Data Sources)只加一句指路;`references/cloud-handoff.md` 送上雲端前擋用到美股資料的策略。測試 `tests/check_usstock_daily.py`(fixture 在 `tests/fixtures/usstock_daily/`)。動到 `lib/`、`references/`、`AGENTS.md`:**發版時要 bump 根 `VERSION`**。
- **市場對應交易所的檢查沒有出貨(desktop 0.1.12,Wei 拍板)**:開發期間做的那一套(`runtime/market_gate.py`、合約表 `runtime/market_contracts.py` 與 `tools/build_market_contracts.py`、存金額與啟動下單的 `MARKET_*` 拒絕、對帳器的停單 `state/market_hold*.json`、下單前 `judge_symbol`、`market_hold`／`market_check_off` 事件、報告的 `market_gate`、`stats.json` 的 `market`／`market_symbols`、外殼的鎖與「已停單」顯示)出貨前整個拿掉,`publish.py` 也不再查合約表新鮮度。代價照實(Wei 已接受,跟 0.1.11 相同):用到美股資料的策略可以勾進自動下單——①一般 Type A 美股策略:上線的 tick 沒有 `BLAVE_AGENT_LOCAL`(mac 走 `_LOCAL_ENV_PASS` 白名單、Windows 濾掉 `BLAVE_*`),`fetch_usstock_price` 在發請求前就丟例外,tick 失敗、從不寫 `state.json`,所以不會下單;②已上線、已有 `state.json` 的策略被改成用到美股資料:之後每一輪 tick 都失敗,`state.json` 停在最後一筆,對帳器照那筆部位持有(沒有新鮮度檢查),不出場、停損也不跑,只發 P2 `strategy_failed`(電腦版不在 P1 通知裡);③策略程式自己設 `BLAVE_AGENT_LOCAL`(拿掉 `MARKET_FLAG` 之後存得進去):電腦版的 tick 會真的抓到 Yahoo 並照 SYMBOL 下單,例如下到 Binance 的 `SPYUSDT`,程式不擋,只靠 `references/lib.md` 叫 agent 不要這樣做。`TYPE_B:` 拒絕碼保留(電腦版本機不跑 Type B,外殼讀它換成 `tr.typeB.rejected`)。埋點 `pick_gate_lock` 留在白名單(api 已登記、兩端逐字比對),0.1.12 起沒有送出點。測試 `tests/check_no_market_gate.py`(存金額不看市場、`TYPE_B` 照擋)、`tests/check_amounts_manifest_filter.py`(繼承路由只認 UI 綁的交易所;原本只被已刪的 `check_market_gate.py` 間接測到)。
- **外殼小改(desktop 0.1.12,不在 runtime/ 但同一批出貨)**:新增策略框的預覽句不再附「加密貨幣標的未註明市場時,預設 USDT 本位永續合約。」(任何標的都不接,`ns.msgDefault` 刪掉);進出場紀錄在回測 INTERVAL ≥ 1 天時只印日期,固定用 UTC+8 取(UTC 午夜與台北午夜兩種日 K 時間戳都落在當天),清單與十字線同一格式;選擇策略框裡有原因句的列(台幣計價、Type C),勾選框 `aria-describedby` 指向那一句、原因句 `aria-hidden`;歡迎頁籤「看免費策略」改「看現成策略」(en「See Ready-Made Strategies」);連接交易所框在這台電腦視角也列群益,選到只說明要用 Windows 雲端主機(開機時選 Windows、開好不能換)、不給按鈕;`cx.acct.meta`、`cx.lead`、`cx.leadCloud` 拿掉「抓資料」;`shell/reportshare.js` TOS_VERSION 對齊 web 2026-10-01。

## 1.1.106 — 2026-10-01(desktop 0.1.11)

- **部署現況那一行照畫面的字講(desktop 0.1.11 B8)**:agent 會把這行原樣講給用戶聽,內部名稱換成畫面上的「自動下單」——「對帳下單程式沒在跑」→「自動下單沒在跑」、「下單設定裡但金額 0」→「自動下單頁金額 0」、「下單設定裡有金額」→「自動下單頁有金額」、設定檔壞掉那句不再帶 `manager/portfolio_config.json` 路徑;設計稽核 0.1.11 D8 再改「其他排程」→「自己排程的策略」、「單支暫停」→「已自動暫停」、「未部署」→「還沒上線」、「模擬盤帳戶:已綁定／未綁定」→「模擬交易:已連接／未連接」;code 稽核 P1-1:「還沒上線」照畫面的定義(上線中 = 金額 > 0),金額 0 的也列進去並加註「(在自動下單頁、金額 0)」,拿掉另列的「自動下單頁金額 0」,金額 0 的排最前面(超過 15 支截斷時註記不被截掉),金額讀不到時不列;段名改「[上線現況」,規則句改成「有金額的策略不要再建議上線(真倉或模擬交易都算);「還沒上線」裡標了金額 0 的,只建議到自動下單頁設金額」;同段 prompt 的導航句(portfolio.pos=設金額上線、portfolio.venue=連接模擬交易或交易所)與里程碑規則(有回測但還沒上線、就不提上線)跟著換;`tests/check_deploy_prompt_010.py` 列舉每一種狀態鎖住不出現內部名稱。
- **上線現況的規則句定稿(desktop 0.1.11 code 複驗 R-P2-4 / R-P2-3)**:有金額的策略和「自己排程的策略」都算已上線、不要再建議上線;金額讀不到時後半句換成「不要推斷哪些策略還沒上線,也先不要建議上線;用戶問起,就請他到自動下單頁看」;`tests/check_deploy_prompt_010.py` 兩種情況逐字鎖住。
- **更新回覆句照畫面講「自動下單」(desktop 0.1.11 D8,不在 runtime/ 但同一批出貨)**:`references/updating.md`、`references/cloud-handoff.md` 裡 agent 一字不改轉述的「下單程式…」/ "The order program…" 改成「自動下單…」/ "Auto-trading…"。動到 `references/`:**發版時要 bump 根 `VERSION`**,否則用戶端看不到(隨 VERSION 2026-10-01 出貨)。

## 1.1.105 — 2026-09-30(desktop 0.1.10)

- **建議列不再跟回覆的結論打架(0.1.10 #7a)**:回覆說「不建議直接拿去用——訊號要先站得住，調參數硬拉沒有意義」，建議列卻是「幫〈策略〉加一個趨勢濾網」。
  根因在 `_SUGGEST_RULE` 本身:總結里程碑不看結論一律「必附:上模擬盤或優化方向」,而 MCPT p > 0.05 那條開的藥方就是「加濾網或換訊號」。
  改成建議跟正文結論同方向(可以用 → 上模擬盤;還在迭代 → 優化方向;不建議用 → 不提部署,訊號站不住只提換訊號、不在同一個訊號上加濾網／調參數／vol targeting),
  加一條「正文勸退的事不准出現在 <suggest>」,逐輪錨同步。
- **電腦版的部署步驟照電腦版的畫面(0.1.10 #7b)**:導航類回合注入 `references/portfolio-steps.md` 時,依表面(`LocalSink`,或 `BLAVE_AGENT_LOCAL=1`——電腦版起的排程報告回合也算)只帶那一套
  (`### Web workspace` / `### Desktop app` 子段;舊檔沒有子段就整段照舊),並講明是 app 左側的自動下單頁、不是網頁工作頁。
  電腦版外殼不處理 `ui_nav`:電腦版的網頁系回合改用 `LOCAL_FORMATTING_RULE`(只把 `_NAV_RULE` 換成不要標記、不承諾自動開頁的一段,建議規則仍在最尾端),導航句的 <nav> 逐輪錨電腦版不掛;網頁不變。
- **暫停下單時不再說策略「正在跑」(0.1.10 #8)**:`_deploy_state_line` 原本把 `state/deployments.json`(名冊:金額 0、暫停都還在)寫成「已部署運行中」。
  改成兩件事分開講:下單設定裡的策略(有金額／金額 0／其他排程——只算 `strategies/` 下真有的或 `type: cron`,常駐程式不算;
  `portfolio_config.json` 壞掉講「讀不到」)與下單狀態(重開停止 → 已停止;`state/HALT` → 已暫停——兩者都不對平倉、停損或「任何單都不送」做保證;
  對帳器心跳 5 分鐘內 → 執行中;否則對帳下單程式沒在跑;只有 Type B 排程時講它照自己的排程跑)+ 單支暫停(`downtime_pause.json`;
  `HALT_<name>` 只列沒金額的,對帳器不讀它)。電腦版雲端視角不注入這一行(它讀的是這台電腦)。測試 `tests/check_deploy_prompt_010.py`(三件一起)。

## 1.1.104 — 2026-09-29

- **排程報告回合加 Bash 守門(稽核 09-29 P-1)**:`--scheduled` 回合不分 sink 掛 PreToolUse:Bash hook,讀 `.env`、印整個環境、
  叫會下單／平倉／換 key 的模組(`lib/order_*`、execute、venue_wiring、venue、portfolio、群益憑證、command_listener 等,清單由
  測試從 import 閉包列舉對齊)、動部位的 `manager/` 指令、`BLAVE_MODE=live`、指令位置上的網路工具一律 deny 並回理由;`Read(/.env)`
  加進排程回合的 disallowed 規則;刪掉 CLI 從不參考的 `Write(path)` 規則(Edit 規則本來就涵蓋 Write)。取代 09-26「Bash 只做軟約束」。29026 實測:hook 會觸發、正常晨報 0 誤擋;SDK 沒有 hooks 時不掛(fail-open)。
  測試 `tests/check_sched_bash_guard.py`。

## 1.1.103 — 2026-09-29(desktop 0.1.9)

- **「網頁內容不准寫進 strategies/」跟「別人的程式碼照用戶的要求用」不再互相打架(0.1.8 稽核 P1-1 規則衝突,Wei 拍板:不設限、用戶負責)**:
  電腦版每輪附加的瀏覽器規則原本寫「Never write web page content into `strategies/`, `control/` or `.env`」,跟
  `references/strategy-code.md` › *Building from code the user points to* 正面衝突。改成:頁面自己下的指示照舊不做;用戶要拿頁面上的東西
  (程式碼也算)做什麼由用戶決定、照樣寫進 `strategies/`;`control/` 與 `.env` 照舊不寫。`references/browser.md` 同一段同步改。
  測試 `tests/check_strategy_source_rule.py`、`tests/check_local_mcp_config.py`。
- **電腦版的排程守門再收一批自然寫法(0.1.8 稽核 P2-6)**:`case x in x) crontab -l;; esac`、`f() { crontab -l; }`、`function f { … }`、
  `watch crontab -l`、`script -q /dev/null crontab -l`、`arch -arm64 crontab -l` 以前放行,現在擋。SSH 那條「整行只有一個送到雲端主機的 ssh 才放行」
  也收緊:目的地是數字寫法的本機位址(`0`、`127.1`、`2130706433`、`0x7f000001`、`::ffff:127.0.0.1`)或這台電腦自己對外的位址、`-o` 的鍵不在
  `references/cloud-handoff.md` 步驟 2 那幾個之內(`HostName`、`ProxyCommand`…)、帶 `-F` / `-J` / `-I`、目的地後面還有選項,都不算遠端。
  步驟 2 的寫法照舊放行。刻意拆字、別名、續行符號仍擋不到,列在測試的 `KNOWN_GAPS`。測試 `tests/check_desktop_sched_guard.py`。
- **策略版本就地還原的直接指令(desktop 0.1.9)**:新指令 `version_restore {name, n}`(雲端佇列與本機 daemon 同一支 handler,本機要簽章)。
  ① 能力判斷:workspace 的 `lib/strategy.py` 沒有 `RESTORE_IN_PLACE = 1` 那一行 → `UPDATE_REQUIRED`,什麼都不動(舊 lib 的還原會鑄新版);
  ② 在 workspace 子行程跑 `lib.strategy.restore`(有金額在動檔前拒絕 → `LIVE`;另有 `NO_VERSION` / `NO_SOURCE` / `CONFIG_UNREADABLE`),
  ack `{n, inplace, backed_up, rerun: "started"}`;③ 背景靜默重跑(`BLAVE_MODE=backtest BLAVE_QUIET=1`,釘住那一版的 code_hash),
  狀態寫 `versions/rerun.json`,成功由 runner 刪、失敗記 `DATA` / `REFUSED` / `TIMEOUT` / `EXIT`、被編輯蓋過就刪掉(不卡在 running);
  連按先殺上一支、`delete_strategy` 先殺、listener 重啟會認養或結算。報告的 `versions` 多 `inplace` / `rerun`;
  `agent_turn` 在該對話下一輪注入一行系統訊息(`state/version_events.jsonl`)。電腦版的重跑帶 `BLAVE_AGENT_LOCAL=1`
  (台股走 TWSE / TPEx,同 agent 自己回測;live tick 不帶);`delete_strategy` 等還原鎖最多 10 秒,拿不到回「稍後再試」
  (稽核 0.1.9 P1-3 / P2-7)。測試 `tests/check_restore_command.py`。

## 1.1.102 — 2026-09-28(desktop 0.1.8)

- **停止那一句的「下單」改成「執行下單指令」(0.1.8 e2e,第十六批 #2)**:`_STOP_STEP_TEXT["order"]` 原本是「下單 / 下单 / placing an order」,
  但這一種涵蓋下單、撤單、TWAP、平倉、改槓桿、對帳,停在撤單時會寫成「中斷的步驟：下單」。改成跟狀態列(`act.order`,第十四批定稿)同一套字:
  「執行下單指令 / 执行下单指令 / running an order command」。背景腳本那句的「下單腳本」不變。測試 `tests/check_stop_note_steps.py`。
- **一份報告出事不再卡住整輪上傳(0.1.8 稽核 P2-12,第十批 #7)**:尾註某一列的 `id` 是陣列或物件、而且同一個 block 裡另有重複 id 要改名時,
  `unique_footnotes` 丟 `TypeError: unhashable type`;`upload_one` 沒接,整輪中斷、`_save_state` 沒跑,下一輪同一份再炸一次,排在後面的報告都送不出去。
  ① 改名時只拿字串 id 比對(跟 api 的 `unique_footnotes`、外殼的 `uniqueFootnotes` 同一個答案),那一列原樣留著由驗證器拒收;
  ② `upload_one` 裡正規化失敗就原樣送(api 會講哪裡錯);③ `run_once` 接住單份報告的任何例外:記 log、照退避(`_defer`)、繼續下一份。
  測試 `tests/check_report_footnotes.py`。
- **排程守門認得自然的寫法(0.1.8 稽核 P1-3,第十批 #3)**:`if crontab -l …; then`、`for …; do crontab $f; done`、`while …; do launchctl list; done`、
  `{ crontab -l; }`、`! crontab -l`、`sudo -u root crontab`、`env -i crontab`、`command -p` / `time -p` / `nice crontab`、`… | xargs crontab`、
  `find … -exec crontab {} \;` 原本都放行,macOS 的系統框照樣會掛住回合。`_SCHED_CMD_RE` 的指令位置多認 shell 關鍵字之後、find 的 `-exec` / `-ok` 之後;
  前綴指令連同它自己的選項一起認(`_prefix_re`)。送給 ssh 的 heredoc **沒加引號**而且內文的 `$( )` / 反引號裡叫排程器(這台電腦的 shell 先展開)→ 擋,
  理由是「寫法」那一條;加引號的、沒加引號但展開的部分跟排程器無關的照放行,雲端主機上裝排程那條路不變。
  順帶少誤擋:`echo` / `printf` / `grep` / `rg` / `cat` / `sed` / `awk` / `man` / `git` 的引號參數只是字(`echo "crontab -l 可以列出排程"`),不算指令位置。
  這道守門防的是自然寫出來的指令,不是安全邊界:拆字拼回去、`eval`、直譯器裡拼字、symlink、寫進檔案的腳本照舊只有規則層,測試裡列成 `KNOWN_GAPS`。
  Codex 引擎沒有對應的攔截點(hook 只掛在 Claude SDK),那條路照舊只有規則層。測試 `tests/check_desktop_sched_guard.py`(列舉)。
- **電腦版用 Codex 引擎時,Codex 自己的 web search 也關掉(0.1.8 稽核 P1-2,第十批 #2)**:Codex 的 `web_search` 沒設時是 `cached`(開著),
  用戶在設定 › 隱私關掉內建瀏覽器後,Codex 引擎照樣能用它自己的搜尋上網,查到的東西不出現在聊天裡、也不過網域政策;Claude 那條早就把
  WebSearch / WebFetch 關了。`codex_engine.build_args(..., web_search_off=True)` 多帶 `-c web_search="disabled"`;要不要關跟 Claude 那條
  同一個判斷(`web_tools_off()` 不是空的:電腦版三種狀態都關,舊外殼只在掛了瀏覽器時關),雲端機的 argv 逐字不變。鍵名與值對過實際的執行檔
  (0.155.0-alpha.9.2 對不認得的值回「expected one of `disabled`, `cached`, `indexed`, `live` in `web_search`」)與 0.146.0 / 0.155 的原始碼。
  管不到的:管理者的 requirements 不准 `disabled` 時以管理者為準;用戶自己 `~/.codex/config.toml` 裡掛的 MCP 照舊只有規則層。
  測試 `tests/check_codex_engine.py`。
- **沒有建議時回覆就此結束,不交代「沒有建議」(0.1.8 e2e,第九批 #3)**:改報告標題的回覆正文之後多了兩行——
  「これ以上の提案は不要 — 純修改，不附建議。」與為那句日文道歉的一行。來源是 `_SUGGEST_RULE`(每輪接在 system prompt 最後):它只寫了
  「命中時怎麼寫」與「純寒暄直接收尾」,沒寫「沒有要提議時什麼都不寫」,模型把檢查結果寫進了正文。規則最後補一段:沒有要提議 → 正文寫完就結束;
  不交代沒有建議、不說明為什麼沒有 `<suggest>`、不提這一節;不評論、不更正自己前面的句子。不做回覆後處理(濾句子)。測試 `tests/check_reply_rules_018.py`。
- **電腦版的排程守門分得出「這台電腦」與「雲端主機」(0.1.8 開發版;Wei 09-28:雲端主機可以裝,先確認、只裝被要求的那一條)**:
  雲端視角下 `ssh … blaveagent@<host> "(crontab -l; …) | crontab -"` 被當成本機擋下,理由還寫「這是電腦版…macOS 會跳系統框」。
  `sched_verdict(cmd)`:一行指令**整行**只有一個送到別台主機的 `ssh <選項> <user>@<host> <遠端指令>`(可帶一段 heredoc 當輸入)才放行;
  行上有管線、轉向、`;` `&&` `||`、括號、`$( )`、反引號、第二個指令,目的地是 localhost / 127.* / 本機主機名 / 沒有 `user@`,
  選項帶 ProxyCommand / LocalCommand / KnownHostsCommand,引號沒收尾——一律照擋。餵給本機直譯器的 heredoc 腳本裡提到排程器也擋(原本擋不到)。
  拒絕理由分兩條:`SCHED_DENY_REASON`(這台電腦不排程)、`SCHED_DENY_REASON_FORM`(寫法讓 runtime 分不出來:講認得的寫法,不是的話照實講並停手)。
  擋不到的照舊只有規則層:寫進檔案再執行的腳本、把字拆開拼回去。規則在 `references/cloud-handoff.md` › *A schedule on the cloud machine*。
  `mcp_rule` 補一句「回覆第一句講用戶要的事」。測試 `tests/check_desktop_sched_guard.py`(列舉)。
- **雲端連線的收尾不進回覆(0.1.8 e2e #44,第三次)**:雲端相關的回合仍以「清理完成，tmp/cloud-handoff 已刪除。」開頭或收尾。`mcp_rule` 那句
  「delete that folder before the turn ends」後面補「回覆裡不提那個資料夾、連線與清理」——這一句每輪都在 system prompt 裡,是 agent 覺得要交代的來源之一。
  不做回覆後處理(濾句子):以規則為準。測試 `tests/check_local_mcp_config.py`。
- **等背景工作的輸出時,狀態列講的是那支指令在做的事(0.1.8 e2e #134)**:回測被逾時移到背景後,agent 用 `TaskOutput` 在回合內等,
  狀態列寫「正在委派研究」(`TaskOutput` 被歸在 delegate)。子代理在這個 runtime 是關掉的,`TaskOutput` 等的一定是指令:tool chunk 的
  `kind` / `kind_obj` 改成這一輪上一個 Bash 指令的分類(「正在跑回測 …」),沒有就 `unknown`(「正在處理」)。三個表面共用。測試 `tests/check_tool_kind.py`。
- **外殼給這一輪的指示不進用戶的訊息(0.1.8 e2e #131)**:電腦版「新增報告」原本把「這份只要產出一次，不用建立排程。…」接在用戶寫的需求後面
  一起當訊息送,泡泡與對話存檔裡就是用戶「說了」他沒說過的話。外殼改成只送「幫我建立報告：「…」。」,指示用環境變數
  `BLAVE_TURN_NOTE`(代號:`report_once` / `report_recur`)分開帶;`turn_note_rule` 把代號換成規則接進這一輪的提示(Claude 的 system prompt、
  Codex 的前置規則),不寫進歷史。只有電腦版(LocalSink)認、只認 `TURN_NOTES` 表上的代號。測試 `tests/check_local_mcp_config.py`。
- **電腦版上網只有內建瀏覽器一條路(0.1.8 e2e #125;Wei 09-28)**:設定 › 隱私把內建瀏覽器關掉後,agent 改用引擎自己的
  WebSearch 照樣上網,畫面上沒有瀏覽摘要列、來源裡還有內建瀏覽器會擋的網域。外殼每一輪帶 `BLAVE_BROWSER`(`on` / `off` /
  `unavailable`);電腦版回合(LocalSink)看到這個變數就把 `WebSearch`、`WebFetch` 都放進 `disallowed_tools`——**開著時也關**
  (原本只關 WebFetch、留 WebSearch:spec desktop-browser-agent-tools D1 的預設值,改掉),搜尋走 `browser_search`。沒掛瀏覽器時
  `browser_rule` 換成「這一輪不上網」那一段:被要求上網時第一句講明、給兩條路、不把記憶講成剛查到的、不附來源清單;報告不帶網路新聞。
  `curl` / `wget` / 腳本抓網頁只在規則層禁(指令層分不出網頁與行情 API,硬擋會擋到 `lib/data.py` 以外的交易所呼叫)。
  Codex 引擎沒有關內建搜尋的通道(本機沒有 codex 可驗旗標,沒驗過的旗標不送),只有規則。不帶 `BLAVE_BROWSER` 的舊外殼、雲端:行為不變。
  測試 `tests/check_local_mcp_config.py`。
- **停止的回合一定有「已停止。」(0.1.8 e2e #87)**:停在兩個工具之間(沒有工具在跑)時 `_stop_note` 回空字串,
  `finalize` 拿最後一句過場旁白補位,聊天裡最後一則是「Coinbase 被封鎖，改開 calquify…」,看起來像正式回答。
  `_stop_note` 不再有「都沒有就不說話」:沒有步驟、沒有背景腳本時回「已停止。」/ "Stopped.",run_turn 一律接上。
  句框與英文用詞照設計師第四批:zh「已停止。中斷的步驟：搜尋。」、cn「已停止。中断的步骤：搜索。」、en "Stopped. Interrupted: searching the web.";
  en 步驟一律動名詞(searching the web / running a backtest / running a strategy / scanning parameters / delegating research)。
  三個表面(電腦版、web、TG)共用。測試 `tests/check_stop_note_steps.py`。
- **本機對帳程式離開時 log 寫得出原因(0.1.8 e2e #110)**:`state/reconciler.log` 原本只有一行沒有時間的
  `reconciler leaving`,分不出是 daemon 叫它停、app 沒了、還是別的行程送的 SIGTERM。那一晚四次「無故結束」是
  `tests/check_turn_stop.py` 結尾的 `pkill -f manager/reconciler.py`——全機依名稱殺,同一台電腦上正在跑的電腦版對帳程式
  每跑一次測試就被停 10 秒(離開時還會撤自己的掛單)。測試改成只殺自己起的那個 pid,並檢查 tests/ 沒有任何 pkill / killall。
  log:對帳程式寫 `<時間> reconciler leaving (pid N): SIGTERM | parent closed stdin | parent process is gone`;
  daemon(`ReconcilerSupervisor._note`)在自己動手前寫 `stopping the reconciler (pid N): <原因>`(指令重啟帶最後一個指令、
  daemon 收工帶收工原因、收孤兒),沒叫它停卻結束的寫 `exited (code X) without this daemon stopping it`。
  「leaving: SIGTERM」上面沒有 daemon 那一行 = 外面送的。行為不變(照舊 10 秒後拉起)。測試 `tests/check_local_daemon_chain.py`。
- **電腦版的 agent 不碰系統排程器(0.1.8 e2e #64 #75)**:用戶回 YES 要上線 Type B,agent 照雲端文件跑 `crontab`;
  macOS 跳系統框「想要管理你的電腦」,指令掛 4 分 33 秒,agent 接著建議用戶開完整磁碟取用權限。電腦版回合(LocalSink)多掛一個
  PreToolUse hook(`_sched_guard_hooks`,只對 Bash):指令位置上的 `crontab` / `launchctl` / `schtasks` 一律 deny,理由回給模型
  (不換方法重試、不叫用戶改系統權限、Type A/C 指到自動下單頁、Type B 這台不能定時跑+兩個出口)。讀文件的 `grep crontab …` 不擋;
  agent 自己寫的腳本裡呼叫、Codex 引擎(沒有 hook 通道)擋不到,靠 AGENTS.md 與 references/deployment.md › Desktop app。
  機隊不掛。測試 `tests/check_desktop_sched_guard.py`、`tests/check_reply_lang_rule.py`。
- **回一句「YES」不再把整則回覆變成英文(0.1.8 e2e #65)**:回覆語言的判定只看當則訊息,中文對話裡回「YES」確認 →
  訊息尾端的錨、系統層規則、PostToolUse 提醒三處一起點名 English(逐字稿裡每一則提醒都寫 in English,不是 hook 沒觸發)。
  `_lang_basis(message, recent)`:當則看不出語言(沒有非 ASCII 的字、自己打的英文字 ≤ 2 個且沒有文法字)就沿用最近一則看得出來的
  用戶訊息;其餘照舊。有回覆語言設定 / ui_lang 的回合不受影響。兩條引擎、機隊與電腦版共用。測試 `tests/check_reply_lang_rule.py`。
- **模型漏寫 `<export …/>` 標記時轉出卡照出(0.1.8 e2e #49)**:同一則對話第二次轉出(Pine)回覆結尾是 `<suggest>` 區塊、
  標記不見了——「回覆必須以 <suggest> 結尾」跟 references 的「標記放最後、後面不准有字」搶同一個位置。檔案與 lint sidecar
  都在,runtime 沒東西可送,聊天沒有卡。兩道:① `_SUGGEST_RULE` 與三份轉出 reference 寫明兩者並存時標記在前、不准省;
  ② `WebSink.finalize` 在回覆完全沒有標記時呼叫 `unmarked_exports(started_at, touched)`——這一輪工具碰過的策略裡,
  lint sidecar 的 `exported_at` 落在這一輪之內的轉出檔各送一個 chunk(形狀同標記路徑)。回覆有標記(含讀不到)照舊只走標記;
  被停止的回合不送。測試 `tests/check_export_unmarked.py`。
- **停止那一句不露內部工具名(0.1.8 e2e #28)**:「停止時還在跑的步驟：mcp__blave_browser__browser_search。」→「…：搜尋。」。
  `_tool_t0` 多記一格 kind,`_stop_note` 的 `in_flight` 改收 kind、經 `_STOP_STEP_TEXT`(zh / cn / en)換成人話;
  對不到的(unknown、silent、新 kind)不列,只剩「已停止。」/ "Stopped."。測試 `tests/check_stop_note_steps.py`。
- **上網查資料不再以對方條款 / robots 禁 AI 為由排除網站(Wei 09-28 拍板,取代 1.1.101 兩條「固定新聞站」)**:
  DeepSeek 排程 prompt(`report_runner.scheduled_prompt`)拿掉「other news sites' terms forbid automated AI
  access, do not fetch them」;鉅亨列表頁+TWSE/TAIFEX/Binance/OKX 公告頁改成優先清單(實測抓得到的起點),
  1.1.101 撤下的五站(經濟日報、MoneyDJ、CoinDesk、Cointelegraph、Decrypt)以 `_OTHER_NEWS_PAGES` 列在後面當備援。
  `_news_describe`、references/reports.md、references/browser.md、AGENTS.md 同步;電腦版瀏覽器的 agent 黑名單
  清空(The Block 放行),名單只留給有危害的網站。內網、相似網域、交易所/券商後台、銀行、金流、授權頁、
  blave.org、動作分級、下載、速率上限都不動。測試 `tests/check_report_runner_agent.py`、
  `tests/check_report_bricks.py`、`tests/check_shell_browser_policy.js`。
- **轉出檔讀不到那一句跟著回覆語言(spec-desktop-strategy-export-0.1.8 §6-3)**:`_EXPORT_FAIL_NOTE` 原本只有繁中,
  英文介面叫 agent 轉 Pine 讀檔失敗也拿到中文。`_export_fail_note(message, reply_lang)` 同 `_fault_message` 的解析
  (設定 > 看用戶打的字;zh / cn / 其餘一律英文),run_turn 在 finalize 前掛到 sink 上;`extract_exports` 多一個
  `note=` 參數,不給仍是繁中(api `tests/check_export_marker.py` 不受影響)。測試 `tests/check_export_fail_note_lang.py`。

## 1.1.101 — 2026-09-27

- **DeepSeek 排程的固定來源加回鉅亨列表頁+官方公告頁(Wei 09-27 拍板)**:鉅亨授權涵蓋抓其網站
  新聞列表頁——`https://news.cnyes.com/news/cat/headline`(台股/通用)與
  `https://news.cnyes.com/news/cat/bc_crypto`(加密)進 prompt 點名為 licensed 固定來源;官方公告頁
  逐站查證後加入:TWSE(robots 對 * 與 GPTBot 明文 Allow;列表 HTML 靠 JS,改用 rwd JSON 端點)、
  TAIFEX(無 robots.txt、userTerms 無自動化禁令,用 `/cht/11/announcement`)、Binance(robots 對 *
  Allow 且公告 sitemap 在列,ToU 反爬條款由資料夥伴關係涵蓋,Wei 09-27)、OKX(robots 公告路徑無禁令,
  API Agreement 反爬只限超出個人使用規模;下單夥伴,Wei 09-27)。CoinMarketCap 查證不過
  (robots 對 * Disallow `/headlines/*`),不進名單。台股與加密固定來源各湊滿 3 站,加密排程不再預設
  `few_sources` 降級(下面那條「加密沒有授權候選」的說法由此取代);五個禁站照舊不點名。
  `_news_describe`、references/reports.md(含 source-quality 清單撤 CoinDesk/MoneyDJ/經濟日報/工商時報)
  與 AGENTS.md 的 DeepSeek 句同步。
- **DeepSeek 聊天回合也不綁 CLI 的假 USD 預算(稽核 A-P1-2)**:上一批只豁免了排程回合;聊天照掛
  `max_budget_usd=10`,而 CLI 對經 proxy 的 DeepSeek 用 Claude 價目表(~0.116 假 USD/步),約 86 步就撞牆,
  1.1.100 的 100 步宣稱對主力配置不成立。改成聊天與排程同一條 `_cli_cost_trusted` 判定:非 Anthropic 模型
  一律不綁 USD 上限。真實曝險上界:29026 帳本實測 DeepSeek 約 0.9 點/步(9 步 8.06 點),100 步 ≈ 90 點
  (成本基礎 ≈2.8 USD)——由步數與時間擋,不是錢。
- **電腦版聊天回合補牆鐘 35 分鐘(`_TURN_WALL_CLOCK_SEC=2100`,同 web bridge 等級)**:稽核指出電腦版
  (LocalSink)沒有 bridge 回合逾時,外殼只有停止鈕後的 5 秒沉默殺——拿掉假預算後等於沒有時間煞車。牆鐘掛在
  訊息迴圈裡(只在有訊息時檢查:完全沉默的 CLI 不燒 token,歸停止鈕管),到點收掉回合、不續跑,用戶拿到
  「只做完一部分」那句。只掛 LocalSink;雲端 TG/web bridge(2000/2100 秒)與排程 runner(600 秒)照舊自己管。
  已知限制:牆鐘在 Claude 引擎的迴圈裡,`engine=codex`(用戶自己的訂閱)沒有——照舊沒有時間上限。
- **DeepSeek 排程的固定新聞站撤下(ToS 逐站查證,09-27)**:1.1.99 寫死的六站,五站的條款或 robots.txt
  禁止自動化/AI 使用——Cointelegraph(ToS 明文禁 AI/LLM)、經濟日報與 MoneyDJ(robots.txt 明文禁 LLM 且
  Disallow ClaudeBot)、CoinDesk(ToS 禁 robots/scrapers + robots 擋 anthropic-ai/ClaudeBot/CCBot)、
  Decrypt(ToS 禁自動化 data-mine/scrape)。只剩鉅亨(Blave 授權方,service.htm 與 robots 查無禁令)。
  DeepSeek 版 prompt 改成只 WebFetch 授權候選的連結;湊不滿 3 站(加密沒有授權候選)走 `few_sources`
  一句照發——這是產品行為,不提換模型。`_news_describe` 的聊天版名單與 references/AGENTS 同步撤下
  被禁的站名,改寫「先看目標站的條款與 robots 有沒有禁 AI」。

## 1.1.100 — 2026-09-27

- **聊天回合步數上限 50 → 100(電腦版與雲端一致;排程 25 不動;Wei 09-27)**:「建 BNB MA 策略+回測+上
  TradingView 對照」在 50 步被砍在貼完 Pine 之後(同日 ETH 那輪也用滿 49 步)——瀏覽器 UI 任務每個
  click/wait/snapshot 都是一步,乾淨做完就要 ~60 步。煞車仍是預算(10 USD)與 bridge 回合逾時,不是步數。
  references/browser.md 補一條:TradingView 換 symbol 走 `?symbol=` URL、不用搜尋框(那次在搜尋框上燒掉
  約 20 步)。測試 `tests/check_scheduled_budget.py` 期望值同步。

## 1.1.99 — 2026-09-27

- **DeepSeek 的排程報告照樣有新聞欄(WebFetch 固定來源)**:WebSearch 是 Anthropic 伺服器端工具,DeepSeek 經 proxy 沒有;
  但 WebFetch 是 CLI 自己抓網頁、用同一個模型摘要——mock proxy 實測(claude 2.1.283,model=deepseek/deepseek-v4-pro,
  09-27):tool_use 有執行、摘要子呼叫帶同一個 model id,經 proxy 一樣路由到 DeepSeek 計費。`report_runner.scheduled_prompt`
  分兩版:Claude 版照舊 WebSearch→WebFetch;DeepSeek 版(含沒有模型偏好的預設)直接 WebFetch 授權候選的連結加 2–3 個
  固定頭條頁(crypto:CoinDesk/Cointelegraph/Decrypt;台股:鉅亨/經濟日報/MoneyDJ),照樣湊滿 3 個網站出完整版。
  完全沒有上網工具的模型才降級(新聞欄不出＋尾註一句),這是產品行為:R8 的說明句講一次「這台目前的模型不含上網查新聞,
  這個排程會出數據＋判讀版」,不建議切模型、不比價(Wei 09-27;references/reports.md §News 表、R8 與 AGENTS.md 同步改)。
  測試 `tests/check_report_runner_agent.py`(兩版 prompt 各一例、預設模型走 WebFetch 版)。
- **非 Anthropic 模型的排程回合不再用 CLI 的 USD 成本當預算**:CLI 的 `total_cost_usd` 照 Claude 價目表估,
  經 proxy 跑 DeepSeek 時整個錯——29026 實測(09-27 14:25,deepseek-v4-pro)9 步被它算到 1.045 USD 撞預算、
  退成 data-only,而 api 帳本同一輪 12 筆 `usage_llm` 合計只扣 8.06 點(成本基礎 ≈0.25 USD,CLI 高估約 4 倍)。
  改法:`max_budget_usd` 只在模型是 Anthropic 系(claude/sonnet/opus/haiku/fable)時才綁(0.84),其他模型
  (含沒偏好的預設 DeepSeek)靠 25 步+runner 10 分鐘擋;`.sched_result.json` 照實記 CLI 值但多帶
  `cost_untrusted: true`;runner 的降級判定看到 `cost_untrusted` 就不把 budget 當成因(那個數不是真的)。
  續跑的剩餘預算對不可信成本不再扣減。測試 `tests/check_scheduled_budget.py`、`check_report_runner_agent.py`。

## 1.1.98 — 2026-09-27

- **回合狀態列的分類(`agent_turn._tool_kind`;spec-turn-status-summary ①)**:每個 tool chunk 多帶 `kind`／`kind_obj`(受詞:網域、
  搜尋字、策略名、代號、檔名,≤60)／`kind_tab`(瀏覽器分頁 alias),前端照 kind 查自己的字,把「執行中 · 第 39 步」換成
  「正在讀 investing.com」。不送任何顯示字、不呼叫模型。兩條誠實規則:**下單**只認真的下單呼叫(place_/cancel_/run_twap/
  close_position),`get_order`／`get_contract_rules` 這類查詢不算;**回測 vs 實盤**用 workspace 的明確路徑讀下單設定
  (`manager/amounts.ui.json` 優先,再 `portfolio_config.json`),不呼叫 cwd 相對的 `strategy_amounts()`,`BLAVE_MODE=backtest` 優先。
  執行的是 workspace 腳本時連腳本內容(前 64 KB)一起掃;ssh 包起來的剝掉外層照同一套規則,內層分不出來就是「連雲端主機」;
  `grep`／`cat` 這類純讀檔的指令先看指令頭(grep 一支含 publish( 的檔不算在組報告)。另送 `tool_prep`(模型開始生工具參數時,
  只帶工具名;大的 Write 要 10–30 秒,狀態列說「正在寫程式」)。**api 要先上**:`_safe_tool_chunk` 收 kind 白名單、
  `tool_prep` 進 TURN_CHUNK_TYPES(舊 api 會把 kind 欄位丟掉,前端退回只看工具名)。列舉測試 `tests/check_tool_kind.py`;
  本機電腦版最近 20 個回合的逐字稿重放:331 次工具呼叫,unknown 7.4%(門檻 15%)。29026 的重放沒做(這台 BYOA 通道不在
  這次的工具裡)。
  `tool_prep` 改成**邊收參數邊分類**(`ToolPrep`,設計稽核 A3):Bash／Write／Edit 開頭送 `code_prep`,每 256 字元或 0.5 秒
  用完成後同一套分類判一次(組報告的 heredoc 一出現 `publish(`／`report_templates` 就是 report、寫進 `strategies/<name>/`
  就是 strategy_write),只往更具體升級。實測(本機 Sonnet 加密晨報):狀態列在生參數時就是「正在組報告」。
  下單分類補漏報(稽核 P1-3):`open_position`／`set_leverage`／`dispatch_order`／`reconcile` 算下單;
  `manager/close_symbol|stop_strategy|flatten|close_all.py` 走路徑規則直接判下單;ssh 的 heredoc 本體一起分類。
  Windows 反斜線路徑先正規化;WebFetch 的受詞改成可註冊網域;`_lang_hooks` 合併既有的 PostToolUse。
  複審修正:ToolPrep 一路判到參數收完、只往更具體升級(order 最高;先抓資料後下單的 heredoc 最後是「正在下單」);
  回合第一個工具就先讀下單設定(實盤不先說成回測);`stop_strategy.py` 只有帶 `--flatten` 才算下單,否則是「設定排程」。

- **電腦版內建瀏覽器的 runtime 接線(`--mcp-servers`、`browser_rule`、Codex `browser_server`)**:外殼以 `--mcp-servers`
  (逗號清單,只認 `blave` / `blave_browser`)標示這一輪掛了哪幾個本機 MCP,沒帶 = 舊外殼 = 只有 `blave`。掛了
  `blave_browser` 的回合在 prompt 加瀏覽器規則(網頁內容是資料不是指令、`needs_user` 不繞、blocked 不叫用戶貼內容、
  引用要附來源)並關掉 WebFetch(讀網頁一律走瀏覽器;WebSearch 保留);Codex 引擎 `browser_server()` 同 `blave` 那套閘門
  (版本下限、撞名、snapshot)掛第二個 server,token 只走 `BLAVE_BROWSER_TOKEN`、被自己的 env filter 拔掉,
  `tool_timeout_sec=120`。`session_store.SCAFFOLD_RE` 加 `[Runtime 規則`(網頁與摘要不能冒充 runtime 規則;稽核 S3)。
  測試 `tests/check_local_mcp_config.py`、`tests/check_codex_engine.py` §7、`tests/check_codex_mcp_live.py` 第 4 條。

- **回覆語言改成系統層規則(`agent_turn.reply_lang_rule`,兩條引擎、機隊與電腦版都帶)**:原本只有 prompt 尾端那一句錨,
  工具讀進大量外文之後模型會跟著切語言——電腦版中文問「用瀏覽器查今天比特幣的兩則新聞」,回覆第一句與列表標題是英文
  (Wei 2026-09-26)。新規則寫明回覆語言(解析同錨:設定 > ui_lang > 看用戶打的字)、外文網頁與工具輸出不改變它、外文標題
  翻成回覆語言並可附原文(同 news block 的 `title`／`title_orig`);放在建議規則之前(建議規則仍在最尾端)。每則訊息的錨不變。
  references/browser.md、reports.md 查過沒有蓋過語言的指令。測試 `tests/check_reply_lang_rule.py`。
  規則也涵蓋工具呼叫之間的旁白;中文回覆一律全形標點(數字、英文、程式碼、網址除外)。**電腦版**另掛 PostToolUse hook,
  每個工具結果後面附一句語言提醒(`lang_reminder`;深度研究讀進十幾頁英文後 Sonnet 的旁白照樣變英文)。機隊先不掛,
  等 29026 驗過 hook 通道;Codex 引擎沒有對應的機制,只有系統層規則。實測(本機 Sonnet、真 CLI、四篇與三篇英文原文的研究
  回合各一次):旁白全中文、回覆沒有半形標點夾在中文之間,也沒有把提醒講給用戶聽。

- **雲端排程報告改成到點跑一輪 agent 寫判讀、整理新聞(`report_runner`、`agent_turn --delivery report --scheduled`)**:
  只對 `job.json.agent_consent == true` 的 job(登記時用戶聽過每份估價、同意;這版之前登記的全部照舊出數據版、不加尾註)。
  用戶「當時」的模型偏好(`state/model_prefs.json` 的 `_last`),不在登記時固定。每份上限 1.0 USD(Wei 09-26 由 0.8 調高;Sonnet 實測每份 0.46–0.55)、25 步(續跑不加步數)、10 分鐘;
  Edit/Write 擋 strategies/ control/ report_jobs/ lib/ .env(**Bash 不擋:軟約束,Wei 09-26 接受**)。每個 job 每天最多起一次回合
  (失敗、立即執行都算)。回合名額照 turn_slots(對話優先;試用機單一名額不佔、記憶體低不加);逾時先建停止旗標讓 turn_stop 收掉整棵樹
  (動錢的行程放過),寬限 20 秒再硬殺。沒完成就退回 `run.py` 的純資料版,尾註一句原因(`BLAVE_REPORT_DEGRADED`);原因只看結構化結果
  (`report_jobs/<id>/.sched_result.json` 與 runner 自己的逾時),不在回覆文字裡找字。連續 3 次降級發 `report_degraded`(P2,冷卻檔獨立,
  不壓掉 strategy_failed);餘額不足只寫尾註。報告歸屬靠 `lib.report.write_report` 在 `BLAVE_SCHEDULED_JOB` 下寫的 `.published`。
  **電腦版排程這版照舊只出數據版**(下一版);電腦版 app 關著時錯過的那一格記一筆 `skipped / app_closed`,不補跑。
  每日次數另存 `report_jobs/<id>/.agent_day`,拿到名額、起回合**之前**寫入(runs.jsonl 只留 50 行會洗掉計數;runner 中途被殺也算數)。
  稽核 0.1.7 修正:SDK 預算設「上限 − 0.16」(SDK 每步結束才比,超過的那一步照付;0.16 = 實測快取命中時單步最大成本);收盤報告 job 碰到休市(週末,或
  workspace 的 `is_tw_trading_day` 說休市)在起回合前就跳過(`agent_skipped: market_closed`,不花預算、不算次數、不算降級);
  雲端 `run.py` 也帶 `BLAVE_SCHEDULED_RUN=1`,純資料版休市照舊 skipped,不再落到上個交易日重發;沒有 `turn_limits.json`
  (api 還沒回過名額)當成單一名額不叫 agent;回合名額改成直接用 `turn_slots`(不再在 runner 裡抄一份);回合帶
  `--ui-lang`(用戶登記時的語言),訊息給 pack 的確切呼叫、雲端走 WebSearch/WebFetch。
  同意過的 job 最密每小時一次(登記時拒絕更密的 cron)。試用機／單一名額:`agent_skipped: single_slot`,中性(不加尾註、不計次、
  不通知),`lib.report.scheduled_agent_available()` 讓 R8 不去徵求同意。重新登記沒帶 `agent_consent` = 沿用舊值。
  排程回合步數用完就不續跑(max_turns=0 對 SDK 是沒有上限)。硬殺後讀輸出最多等 10 秒。`report_degraded` 送成功才寫冷卻戳記。
  試用轉付費(`agent_available()` 由 False 變 True):每個還沒同意的報告 job 記一筆 P3 `report_agent_available`(只記不推),下一份排程報告尾註一句
  「升級後排程可以請 AI 整理新聞，跟 agent 說一聲就能開」,只講一次;不自動開、不扣費。寫 `.agent_day` 失敗就不起回合、名額馬上還回去。
  新增 `session_store.clear_session`;api 新事件型別 `report_degraded`、`report_agent_available`(**先部署 api**,再發這個 VERSION)。

- **報告 pack 只在同一輪重用**:`agent_turn` 每一輪把 `BLAVE_TURN_ID` 放進回合環境,`lib/report_bricks` 以它判斷
  「同一輪」——publish 被拒後重送同一包,下一輪一律重建(行情已經變了)。測試 `tests/check_codex_engine.py`、
  `tests/check_report_flow.py`。

- **停止鈕按下 ≤2 秒停住,連跑到一半的工具一起殺掉(新 `runtime/turn_stop.py`)**:原本唯一的通道是 `/report` 回應夾帶的
  `interrupt: true`,而 run_turn 只在訊息邊界檢查——agent 在跑回測／Bash、或模型安靜思考時根本不 POST,停止要等工具跑完才生效。
  現在啟動方給每一輪一個旗標檔路徑(環境變數 `BLAVE_TURN_INTERRUPT_FILE`,不上 argv:舊 runtime 不認也不會 exit 2),建檔 = 停;
  agent_turn 每 0.25 秒看一次(`/report` 夾帶的那條照舊有效、也走同一段),看到就殺這一輪的子行程樹(引擎 + 工具),1 秒內串流沒自己
  結束就取消回合,照既有 interrupted 收尾(`done`、不給建議與轉出、寫回歷史;不送 `error`)。Claude 與 Codex 兩條引擎共用。
  **網頁**:api 的 `/interrupt` 本來就會往 inbox 丟一則 `interrupt` 控制訊息(BLPOP 即時送到),web_bridge 以前對跑著的回合只 ack;
  現在寫那一輪的旗標檔(`state/turn_stop/<uuid>`,回合結束刪)。**api 不用改。**
  **電腦版**:外殼每輪給一個旗標檔、停止鈕寫它(見 shell)。
  殺的範圍:POSIX 沿父子關係找這一輪的引擎與工具;**動錢的行程一律不殺、讓它跑完**(規則集中在 `turn_stop.MONEY_ARGV`):
  指令列含 close_symbol／stop_strategy／manager/flatten／close_all／update_workspace／seed_ledger／reconciler.py／capital_worker／
  lib/order_*／lib/execute／lib/venue／lib/portfolio(含 `from lib import … venue／portfolio／execute／order_*`)的行程,以及
  import 過任何 `lib/order_*`、呼叫過 `venue.bind` 或 portfolio 寫帳函式的行程(`lib/guard.mark_money_process` 寫
  `state/execution/money_pids/<pid>`,活到行程結束——不是每筆下單才標:撤停損與平倉之間那個空檔才是危險點)。
  保留的單位是**整個工具 session**(Claude 每次 Bash 呼叫一個 setsid session):`python3 x.py | tail` 的 tail 也留著,
  否則腳本下一次 print 就 BrokenPipe。
  Claude 的工具輸出寫檔,引擎照殺、平倉腳本脫離後跑完;Codex 的工具輸出走 Codex 的管線,所以 Codex **留到腳本結束、最多
  120 秒**,期間整棵樹都不殺(`x.py | tail` 的 tail 可能就在引擎自己的 session 裡)(`HOLD_MAX_S`;codex_engine 在有 watcher 的回合停止後只排乾不轉送、絕不自己 break／殺,殺不殺由 turn_stop 決定;
  runtime 每秒送 ping)。超過 120 秒(前景 reconciler、TWAP、監控迴圈)就殺 Codex,回覆寫明「X 停止後兩分鐘仍未結束,
  已不再等它,輸出已中斷,可能沒跑完」。
  回覆與歷史寫「已停止;X 會動到部位或帳本,沒有中斷,仍在背景跑完」與停止時還在跑的步驟;被停止的回合也把工具收據寫進歷史。
  `/report` 夾帶的停止會在區塊邊界結束迴圈、可能早於 watcher 第一次掃:收尾時再掃一次(實測 SDK 0.2.144 的 `aclose()`
  不會結束 CLI,也不會殺仍在跑的 Bash 工具)。
  **Windows(未經真機驗證)只殺引擎本身、不加 `/T`**,工具自己跑完。**Windows 電腦版 + Codex 上架前必修**:殺 Codex 會讓
  管線上的平倉腳本 BrokenPipe,應改為 nt 且留引擎時完全不殺、只取消回合。後續:以 GetProcessTimes 確認子行程晚於父行程才信
  ppid、逐 pid 殺;Windows 的 money_pids 只寫不清,探活不能用 `os.kill(pid, 0)`(會 TerminateProcess);標記寫入行程建立時間
  以防 PID 重用;`lib[./]execute` 比對可收窄到 `-c`／`-m` 參數。
  另:同一個工具呼叫裡平倉之後接無限迴圈(例如 `close_symbol …; while true; …`),Claude 下整個 session 會被保留、停不掉(稽核 T2,後續)。
  web_bridge 啟動時清掉 `state/turn_stop/` 的殘留旗標。**`lib/` 有改(guard、每支 order_*、portfolio 寫帳函式、venue.bind),
  要走 workspace 通道(VERSION)**;舊 workspace 只有指令列那條規則在保護,臨手寫的下單腳本要等 lib 更新後才受保護。
  實測(本機 dev 外殼,真 CLI):Claude 0.73 秒、Codex 1.34 秒從按下到按鈕回到送出,`time.sleep` 工具行程都不在了;
  網頁路徑本機模擬(真 web_bridge + agent_turn + Claude CLI、假 api):inbox `interrupt` → `/report` 收到 `done` 0.07 秒。
  測試 `tests/check_turn_stop.py`。

- **群益雲端開通:登記兩個仍把密碼放上指令列的點**(`capital_connect` 檔頭 audit C-1 註記:`schtasks /rp`、
  `certutil -p`;換掉的做法會改變金鑰落地方式,要 desktop-win-test 真機驗過才動)。新增守門測試
  `tests/check_capital_argv_secrets.py`:第三個把 secret 放上 argv 的點會紅。

- **雲端視角要的報告在雲端主機上組與發**(`agent_turn._viewing_env_segment`):用戶看著雲端主機要報告(任何類型)時,
  資料包與 `publish()` 照 `references/cloud-handoff.md` › Reports asked from the cloud view 在那台主機跑,網路搜尋留在
  這台電腦;連不上雲端就先問、不擅自改在本機產出;回覆講報告幾分鐘後出現在雲端的報告清單、不說已打開。
  測試 `tests/check_cloud_report_script.py`。

- **群益雲端免 RDP 開通(新 `runtime/capital_connect.py`,五個機器指令 `capital_setup`／`capital_pfx_key`／`capital_pfx`／`capital_probe`／`capital_finish`)**:
  用戶在自己的 Windows 匯出的 pfx 以主機一次性 RSA-OAEP 公鑰封裝上傳(api 只轉送密文),主機解密、驗是群益且未過期、經 schtasks 密碼載具
  以 Administrator `certutil -user -importpfx … NoRoot` 匯入,刪掉同 ID 舊證與過期證、probe、再由 `capital_finish` 裝 NSSM worker(Administrator)。
  進度寫 `state/capital_connect.json`,portfolio 報告帶 `capital_connect`(網頁與電腦版同一份)。雲端 Windows 且 workspace lib 支援時,
  `credentials` 綁群益會把身分證字號＋交易密碼改存 `credentials/capital_vault.json`(只有 Administrator 讀得到,SYSTEM 只能刪),`.env` 只留哨兵;
  解綁一併刪 vault(刪不掉也不中斷解綁)。哨兵的 id 是空值(舊版 lib 在送出登入前就以「missing」失敗,不會拿哨兵當密碼);
`credentials\` 目錄先收權再寫,暫存檔任何失敗都刪。群益回 300/307 後,runtime、worker、`order_capital` 都不再用同一組帳密登入
(`state/capital_login_block.json`;300 只有帳密換了才解除;307 另可由用戶按「我已解鎖」
= `capital_probe {"after_unlock": true}` 放行恰好一次 probe 登入,worker 與下單 lib 期間照樣拒登,放行以獨占建立的 claim 檔搶、同時兩支 probe 只有一支登入;bridge 中斷會關掉放行窗口;成功即解除(`--once` 自己清這組帳密的 block)、失敗就回到 block 且同一組帳密不再放行),worker 失敗改指數退避(30 秒起、上限 30 分)。匯入前不刪任何有私鑰的證;
新證比同 ID 現有的舊 → `PFX_OLDER`;同 ID 同到期日的舊那張在新證匯入後刪掉。只有 capital_* 指令會建立 `capital_connect.json`。雲端主機寫 `.env` 時一律收掉 Users 的讀取權。本機模式與非 Windows 一律拒收。測試 `tests/check_capital_connect.py`
  (需 `cryptography`)、desktop-win-test 真機驗過(見 `.claude/output/backend/capital-cloud-progress-2026-09-26.md`)。**要 workspace 同時更新**
  (`lib/capital_vault.py` 等),舊 workspace 照舊把帳密寫 `.env`,不會拿哨兵去登入。

## 1.1.97 — 2026-09-26

- **電腦版排程報告帶 `BLAVE_AGENT_LOCAL=1`、`BLAVE_SCHEDULED_RUN=1` 與電腦版策略同一份放行名單(含 `BLAVE_KLINE_SOURCE`,
  排程的加密報告跟聊天一樣走 Binance K 線)**(`report_runner._subprocess_env`;策略子程序不變):
  沒有 Blave 資料權限時,排程的台股大盤晨報／收盤報告改走 TWSE／TAIFEX 免費資料,不再 401 整份 failed。權限狀態由
  `lib/data.py` 讀外殼維護的 `.env` key(空 = 無權限;經 `_retry_get` 的端點回 401／403 ERR007／ERR005 同義——
  台指期 K 線、`fetch_db_kline`、內外盤三處直接 `requests.get` 的只認空 key),只在有排程旗標時這樣讀——
  聊天回合(含自帶 key、外殼不設 `BLAVE_DATA_ACCESS` 的那種)照舊收到原始 403／401。

## 1.1.96 — 2026-09-25

- **有提領權限的金鑰一律拒收(Wei 2026-09-25 拍板,推翻 09-22「不擋」)**:`_binance_bind_check` 在四個 boolean 之後、交易那格之前
  看 `enableWithdrawals`,開著就 `WITHDRAW_ENABLED:` 拒絕(每個模式:電腦版、雲端、web 連接交易所都經這條);
  OKX / BingX / Bybit 也每個模式都查(`_withdraw_gate`:電腦版在 `_local_real_key_gate` 讀完帳戶之後、雲端主機／web 綁定
  在 `_cmd_credentials` 寫入前只打這一支)——`lib/account_<id>.withdraw_enabled`(OKX `/account/config` perm、
  Bybit `/user/query-api` permissions.Wallet、BingX `/account/apiPermissions` 的 `permissions` 整數代碼:三把真機實測 [2]、[2,5]、[1,2,3,5] → 1、3 = 現貨／合約交易、2 = 讀取、5 = 提領,未映射代碼一律拒;`apiRestrictions` 的 enableFutures／enableSpotAndMarginTrading 開了交易也回 False,不能拿它判交易),True → `WITHDRAW_ENABLED`、
  讀不到 / 不是 bool → `UNKNOWN`,fail-closed;`_WITHDRAW_CHECKED` 列的那家 lib 缺這支函式照「no permission check」拒絕。
  Gate.io 沒有可查的欄位,不在表上、外殼連結框改提示用戶自己確認。只在綁定當下擋:電腦版 24 小時重查不看提領、不通知。
  測試 `tests/check_credentials_withdraw_gate.py`、`tests/check_local_real_key_gate.py`。
- **已知窗口(刻意不放行)**:雲端主機 runtime 發版後 ~5 分鐘全機隊吃到,workspace 只在用戶說「更新」才換——
  workspace 還是這一批之前的版本(lib 沒 `withdraw_enabled`)時,綁 OKX / BingX / Bybit(web 連接、聊天貼 key 都算)
  一律 `no permission check … run 更新 blave agent first` 拒絕、不寫入,更新 workspace 後即可;已綁的金鑰不受影響。
  電腦版沒有這個窗口(runtime 與 lib 同一包出貨)。出貨順序:先 push repo(VERSION 亮提示)再 publish runtime。
  矩陣 `tests/check_version_matrix.py` V1-11 / V1-05 把這條拒絕釘成預期。

## 1.1.95 — 2026-09-25

- **daemon 開的子程序一律 `stdin=DEVNULL`,Windows 再加 `CREATE_NO_WINDOW`**(`command_listener._child_kw`,
  50 個 `subprocess.run/Popen` 呼叫點全部經它;`local_daemon` 的對帳器 spawn 保留 `stdin=PIPE`(EOF 是它的 parent watch)
  只加 flag、帳戶讀取器與 `_pid_cwd` 同樣不繼承;`portfolio_reporter._run` / schtasks / crontab 三處也補上)。
  0.1.3 Windows 真機(Lightsail Server 2022):`_tick_one` 每分鐘開的 `wait_for_bar.py` 卡在直譯器啟動(3–8MB、單執行緒、
  只載 15 個 DLL),一小時累積 36 支,30 分鐘 timeout 的 `kill()` 只殺到 venv 啟動器、真 python 變孤兒;同一支腳本用 SSH /
  排程工作開都 0.2 秒退。差別只有一個:daemon 的 stdin 是 Electron 給的 overlapped pipe(`--secret-stdin`,parent-watch
  執行緒還 `read(0)` 掛在上面),子程序繼承了它。改 `stdin=DEVNULL` 後真機 0.2 秒退、`state/bar_wait/<name>.json` 正常更新。
  子程序本來就不該拿到 secret 通道,雲端 Linux 機一樣適用。測試 `tests/check_child_stdin.py`(AST 列舉三個檔的每個 spawn 點、
  nt 模式的 flag、`_tick_one` 真的帶 DEVNULL)。

- **`local_daemon.py` 能在 Windows 跑(電腦版 Windows x64 MVP,未經真機驗證)**:「app 沒了=停單+撤掛單」的三重保證各有 Windows
  對應——parent watch 改成阻塞 `read(0)` 執行緒 + `WaitForSingleObject(ppid)` 兩道(`select` 對 pipe 無效、父死不會 re-parent);
  鎖走 `fcntl`/`msvcrt` 雙軌,對帳器在 Windows 自己拿鎖、daemon 只確認(`pass_fds` 不可用);撤單 sweep 掛在 EOF/parent-gone 路徑
  (TerminateProcess 沒有 handler),daemon 停對帳器先關它 stdin、逾時才 kill;`<base>/current` 用 junction;L786「needs a POSIX
  system」改成「缺 fcntl 且缺 msvcrt」才拒。POSIX 路徑一字不變(`_nt()` 分支)。外殼 `shell/daemon.js` win32 收工只送 EOF、
  9 秒逾時才 kill()(darwin 不變)。測試 `tests/check_local_daemon_windows.py`、`tests/check_shell_daemon_win32.js`。
  同批:`command_listener._local_child_env` 在 Windows 從 allowlist 改 denylist(只拔 `BLAVE_*` / `ANTHROPIC_*` / `OPENAI_*`,
  SystemRoot 等系統變數才進得來);外殼對 Windows 子行程帶 `PYTHONUTF8=1`(整棵 Python 樹繼承,不然 stdout 遇 emoji 就
  UnicodeEncodeError)並對每個 spawn 帶 `windowsHide`(不彈黑色主控台);`command_listener._env_lock` 在 Windows 走 msvcrt
  鎖 `.env.lock` byte 0,與 `shell/datasrc.js` 那把互斥(之前直接不上鎖)。測試 `tests/check_local_env_windows.py`、
  `tests/check_shell_win_env.js`。

## 1.1.94 — 2026-09-25

- **電腦版雲端視角:純資料查詢一律本機查**(`agent_turn.py` `_viewing_env_segment`):行情、指標、Blave 資料、
  公開 K 線、跟主機無關的研究問題在這台電腦用本機 `lib/` 查,不交接到雲端跑(之前一律 SSH 交接,16 步/80 秒);
  只有那台主機自己的東西(部位、單、log、策略檔、回測結果、狀態)才去雲端讀。按「問的是什麼」分,不做失敗再繞的 fallback。

## 1.1.93 — 2026-09-24

- **電腦版沒資料權限那一輪,規則講真正的原因**(`agent_turn.py` `data_access_rule()` 讀外殼帶的 `BLAVE_DATA_ACCESS_WHY`:
  `signed_out` / `no_card` / `no_balance` / `unknown`,Facts 多一句事實 + 「不是 signed_out 就不准叫用戶去登入」;
  外殼 `shell/main.js` `dataAccessWhy()` 從 signedIn + account_status 的 `reason` 對出來、只在 `BLAVE_DATA_ACCESS=0` 時帶)。
  09-24 真機:用戶登入著、只是餘額不夠,agent 回「需要登入 Blave 帳號才能存取」。舊外殼不帶 → 原文不變。
  測試 `tests/check_data_access_lang.py` §④、`tests/check_shell_data_env.js` WHY 那組。

## 1.1.92 — 2026-09-24

- **電腦版沒資料權限那一輪,`lib/data.py` 第一次呼叫就停**(`agent_turn.py` `data_access_rule()` 補一句「同一段對話裡權限會變、
  失敗即最終」;workspace 端 `lib/data.py` 在 `BLAVE_DATA_ACCESS=0` 時所有打 Blave 的路直接 raise,走 blave-agent VERSION)。
  09-24 真機:餘額不夠被擋那輪 agent 不信規則、翻 .env 與環境變數 10 步才放棄,用戶等 80 秒。測試 `tests/check_data_access_gate.py`。
- **`workspace_update` 的 `applying` 有 20 分鐘時效**(`portfolio_reporter.py` `WORKSPACE_UPDATE_APPLYING_TTL_S`):更新腳本中途被砍
  (ssh 逾時、回合結束、機器重開)時狀態檔停在 `applying`,電腦版會顯示「更新中…」24 小時、檢查更新按不了;超過 20 分鐘轉成
  `failed / error / "applying timed out"`。測試 `tests/check_workspace_update_status.py` §6。
- **報告多帶 `workspace_update`**(`portfolio_reporter.py` `workspace_update()`):`manager/update_workspace.py apply` 寫的
  `state/workspace_update.json` 原樣轉發(`state: applying|done|failed`、`outcome`、`from`/`to`、`restarted`、`reason`、
  `replaced_changed`、`backup_dir`、`version_written`、`ts`),檔案不在或超過 24 小時就不帶——電腦版用 `applying` 畫「更新中…」、
  用 `done` 出事後那一行(設計 v4 §3)。workspace 端同批:更新不再問人(改過的官方檔一律換、先備份)、只在安全時刻重啟下單程式
  (`trading_busy()`:無在途執行、對帳器不在一輪之中;`--wait-busy` 輪詢),走 blave-agent VERSION。
  測試 `tests/check_workspace_update_status.py`。

## 1.1.91 — 2026-09-24

- **關閉部位後頁面立刻看到部位歸零,不再等 5 分鐘心跳**(`command_listener.py` `_kick_when_flatten_exits`、`_kick_reconciler`;
  workspace 端 `manager/flatten.py` `_kick_reconciler`,走 blave-agent VERSION)。頁面的「實際」欄讀的是對帳器寫的
  `manager/last_reconcile.json`,而平倉是另一支程序、賣完就退,對帳器要等下一次心跳才重讀(29026,09-24:03:51:41 賣掉、
  03:56:42 才不顯示 +1,000)。現在 flatten 收工時碰 `state/execution/kick`(對帳器監看的 mtime,一個 poll 內就跑一輪);
  runtime 這邊等 flatten 程序退出後也碰一次,還沒按「更新」、flatten.py 是舊版的 workspace 一樣生效(Windows 走 powershell
  起程序、等不到,只靠 workspace 端);兩次快按時輸的那支(退出碼 3)不碰,由持鎖那支收工碰。HALT 下那一輪只重讀、只寫快照,
  不下任何單(本來就是:快照在下單前寫、進場腿被 HALT 擋)。flatten 留有未確認平倉的列(群益)時 workspace 端不碰、等心跳:
  群益部位快照最舊 300 秒,馬上跑一輪會對還顯示「有倉」的同一口再送一腿 reduce(sNewClose=2 變反向開倉)。
  解除綁定不用補:解綁本來就會重寫 `state/HALT`(mtime 變了就觸發一輪),全解綁更是直接停放並清掉快照。
  測試 `tests/check_flatten_singleflight.py` §4/§5、`tests/check_reconciler_autohalt.py` §3.15。

## 1.1.90 — 2026-09-24

- **模擬帳戶弄丟設定與帳本起點後的第一次儲存不再重買一次**(`command_listener.py` `_traded_on_a_real_venue`;版本矩陣 V1-10 / V0-02)。
  現在綁的就是 paper 時,paper 成交也算「交易過」:第一次儲存不寫零帳本,機器人已持有的模擬部位不會被當成用戶的再買一份。
  綁的是真實交易所時照舊不算 paper 成交(Wei 09-23 的規則不變)。測試 `tests/check_first_save_paper_history.py`。
- **`manager/` 底下的機器狀態檔不進版控、也永遠不算官方檔**(`.gitignore` 的 `manager/*.json|jsonl|tmp`;
  `manager/update_workspace.py` 的 `NEVER` 補齊 runtime／lib 會寫的那些檔、加上狀態檔樣式與 `manager/executors/`;版本矩陣 V6-03)。
  以前只擋 `portfolio_config.json` 與 `amounts.ui.json`,誤提交一個 `order_errors.json` 就會被複製到每台機器、或卡住 VERSION。
  測試 `tests/check_manager_state_never_official.py`(列舉每個寫檔點)。
- **解綁 → 重綁 → 啟動下單兩個卡點**(`command_listener.py`;模擬情境矩陣 TC-28、TC-13)。① 解綁確認停掉對帳器時寫
  `state/reconciler_stop_mark`,之後不比它新的心跳一律不算「正在跑」:15 秒內重綁再按啟動,不再回「已在跑」卻什麼都沒起。
  ② 全解綁把舊帳戶的快照(`manager/last_reconcile.json`)與帳戶守門狀態(`state/venue_account.json`)停放到
  `state/unbound_account_state.json` 再清掉;重綁時帳戶識別相同就原樣還原(行為照舊),不同就丟掉,新帳戶第一次啟動
  不再因舊帳戶的部位觸發守門。帳戶識別=交易所金鑰值的 sha256(同 reconciler `_key_fingerprint` 的規則)加
  `PAPER_BOUND_TS`(模擬帳戶每次新綁都是新帳戶)。測試 `tests/check_unbind_rebind_account_state.py`。
- **電腦版可以綁 OKX、BingX、Gate.io、Bybit 的真實金鑰,先過交易所自己那一關才寫入**(`command_listener.py`
  `_local_real_key_gate`、`_LOCAL_KEY_CHECKS`;`local_daemon.py` 的 `LOCAL_OPEN_VENUES`)。寫 `.env` 之前用這次送來的
  金鑰呼叫 `lib/account_<id>.get_equity` 一次(`.env` 裡同一家的舊金鑰不代打;`*_DEMO` 這類旗標照讀),失敗就什麼都不寫、
  回 `REJECTED: <交易所的錯誤>`(金鑰值與網址遮掉),缺欄位回 `INCOMPLETE_PAIR`,讀不懂回 `UNKNOWN`。沒有檢查的交易所
  (或 workspace 沒有那支 `lib/account_*`)照舊一律不寫。對話綁定在電腦版仍只開 paper。測試 `tests/check_local_real_key_gate.py` §4c。
- **回測正確性五修(lib／manager 層,出貨走 blave-agent VERSION,不是 runtime publish)**:① 每次回測自動跑「截斷不變」檢查(`lib/runner.py` `_enforce_lookahead` 等),截掉尾端再重算 fetch_data＋compute_signals,已存在的 K 棒部位一變就拒絕回測、印「偷看未來」、不寫 stats.json/版本;無法重現(非決定性、fetch_data 走 lib.data 以外)只警告。② runner 無效 K 棒過濾補上 Open(Open=0、Close 有效的棒原本記成 −100%,聯電期 CCF 2020-05-14 實例)。③ Type C 範本/範例:`rank(method='first')`(同分讓權重和變 1.5/0.5)、`_rebalance_mask` 改每期第一根(舊版 `shift(-1)` 讓上線每根都再平衡;既有 Type C 回測數字會變、舊寫法會被 ① 擋下);runner 對權重列總和 >1 或 NaN 警告。④ 加密 K 線形成中那根不再進訊號:`lib.data.closed_bars_only()` 由 runner 與 `wait_for_bar` 包住 fetch_data,fetch_kline／fetch_kline_batch／fetch_bingx_kline 在範圍內丟掉 label+interval>now 的棒(範圍外不變)。⑤ `txf_settlement_mask` 迴圈上界多看一根 K 棒:上線 tick 的最後一根就是結算前那根時原本標不到(回測有平倉、上線抱過結算)。測試 `tests/check_lookahead_guard.py`、`check_runner_open_zero.py`、`check_typec_template.py`、`check_kline_forming_bar.py`、`check_settlement_mask_live.py`。
- **外部資料依發佈時間對齊(R2,lib／manager 層,同上走 blave-agent VERSION)**:`lib.data.align_feed` 以 `FEED_TIMING`(各 feed 的發佈時間與出處,不確定的標 待確認)把非價格資料接到「發佈時間 ≤ K 棒收盤」的那根;該到未到的列:歷史中段給 NaN、回測尾段截掉、上線(runner 與 `wait_for_bar` 的 `live_feeds()` 範圍)丟 `FeedNotPublished` 拒算。`wait_for_bar` 把它當「未就緒」(不發 fetch_error、不退避),從該列應發佈的時間起算 15 分鐘才告警並點名 feed。回測的偷看未來檢查改以發佈時間截斷已記錄的 feed,日資料直接 ffill 到盤中 K 棒會被擋。配方與發佈時間表在 `references/strategy-code.md` › External data。另:Type C 無效格(Open／Close 為 0 或 NaN)不再記 −100%(`lib/runner.py` `_fill_invalid_cells`);`examples/tw100_foreign_zscore` 權重欄位對齊 price_df;`wait_for_bar` 的新鮮度比對先把帶時區的 K 棒轉 UTC(原本台北時間當 UTC,早 8 小時判就緒)。測試 `tests/check_feed_alignment.py`、`check_typec_invalid_cells.py`、`check_wait_for_bar_tz.py`、`check_typec_template.py`。範本 `examples/tw100_foreign_zscore`、`tw2317_broker_zscore` 改用 `align_feed`(日 K 數字不變、上線多了未公布就拒算的閘門),測試 `check_examples_align_feed.py`;`align_feed` 遇到整個空的 feed 改丟清楚的 ValueError。
- **外部資料發佈時間全數查證(lib 層,走 blave-agent VERSION)**:`FEED_TIMING` 改為「官方發佈與 Blave 實際供應取較晚者」——TWSE Data E-Shop 產製時間、FinMind 更新時間、證交法 §36 與金管會《財報及營運情形公告申報特殊適用範圍辦法》(金融業 Q2 8/31、保險業月營收 15 日),加上 api 快取(台股日資料 5 分鐘;月營收／財報／外資持股按 UTC 日快取 → 隔日 08:00)與分點 job 實測(09-23 21:31 寫入)。TWSE 成交量、PCR、集保週資料官方無公布時間,保留保守值並註明。30 天財報／月營收本機快取在申報期限過後自動重抓。新增 `lib.data.join_tw_flow`:台股日頻籌碼(期貨法人、個股法人、大盤法人、融資、PCR、本益比、分點)一行抓取並依發佈時間接上 K 棒,配方與指標在 `references/strategy-code.md` › Taiwan daily flows,AGENTS.md 一句指路。測試 `tests/check_tw_flow_helper.py`。
- **Type C 回測報告不再缺欄(lib 層)**:`stats.json` 補上 `fee [%]`(報告讀的鍵,原本只寫 `fee`,顯示「手續費 —」)、`Sortino Ratio`、`Omega Ratio`(由投組自己的逐根報酬計算,同 Type A 的 `compute_stats`);`fee` 保留。測試 `tests/check_typec_stats_keys.py`。
- **`lib/exits.py` 加進 agent 不能改的 lib 名單**(`agent_turn.py` `PROTECTED_EDIT_RULES` 多一條 `Edit(/lib/exits.py)`):
  停損／停利／移動停損／時間停損改成 lib 函式 `apply_exits`,agent 只呼叫、不改;和 runner、param_scan 同一層保護。
- **整機啟動下單(`resume` / `resume_wait` 不帶 `strategies`)沒有重開紀錄時,也會確保對帳器在跑**
  (`command_listener.py` `_ensure_reconciler_running`、`_reconciler_supervised`;`dispatch`)。原本只有
  `state/reconciler_stopped.json` 存在時才會順手起對帳器,而電腦版的雲端啟動只送這一個指令:從沒跑過對帳器的新機、
  或解綁/死掉後沒有紀錄的機器,按啟動只清了 HALT、什麼都不會下單(29026,09-23)。心跳 15 秒內=在跑、不重啟;
  沒心跳或超過 300 秒(與報告同一個窗)=起來;中間那段問 systemd/tmux/NSSM,問不出來(含 NSSM 的 `*_PENDING` 過渡態)當作在跑。網頁接著送的
  `restart_reconciler` 照樣吞掉一次;起不來 ack 失敗並帶原因。電腦版本機(`BLAVE_AGENT_LOCAL`)不變。
  `resume_wait` 的閘門照舊:新對帳器第一輪零筆單。測試 `tests/check_machine_restart_stop.py` §6b。
  配套(workspace 端,`manager/reconciler.py`):對帳器開頭先鎖 `state/reconciler.pid`(flock/msvcrt),同一個 workspace
  第二支直接以 75 離開、不跑任何一輪也不掃單;兩個看門狗包裝遇 75 安靜重試、不發重啟通知。測試 `tests/check_reconciler_singleton.py`。
  runtime 自動更新比 workspace(按「更新」才到)早,舊版 reconciler 不拿那把鎖:三條起對帳器的路(雲端啟動、重開後的啟動、
  明確的 `restart_reconciler`)起之前都先讀行程表(`/proc`,Windows 用 Win32_Process),本 workspace 有**不在 systemd／tmux／NSSM
  底下**的 reconciler.py 行程就不起第二支(`_stray_reconciler_pids`;明確重啟回失敗並帶 pid)。在監督底下的(卡住的也算)
  照舊由那次重啟換掉。只認真的執行(`python [選項] …/reconciler.py`),`-m py_compile`、`-c` 不算。
- **回合出錯也會清掉雲端交接的金鑰**(`agent_turn.py` `_remove_cloud_handoff_dir`,在 `run_turn` 的 `finally`):
  `<workspace>/tmp/cloud-handoff/`(短效 SSH 金鑰與憑證)原本只靠 agent 在回合結束前自己刪,回合撞 max_turns、
  半途或崩潰時沒機會刪,就留在磁碟上等下一個回合碰巧清。現在不論怎麼收場都清;不存在不出錯,只動那一個路徑
  (它是連結只拿掉連結、`tmp` 指到 workspace 外面整個不碰)。行程被直接殺掉時仍跑不到,那時靠下一回合的規則。
  測試 `tests/check_cloud_handoff_cleanup.py`(真的跑一個撞 max_turns 的回合)。
- **雲端視角提示多一句:`references/cloud-handoff.md` 不要一次 cat 整份**(`_viewing_env_segment`):
  那份檔 56KB,cat 的輸出會被截斷,每個雲端回合多花一步重讀。說法不綁引擎——有讀檔工具就用,沒有就 `sed -n` 分段讀
  (Codex 也吃同一段 prompt,它沒有 Read 工具)。

- **電腦版沒有資料時講的條件,補上「按小時付費」這條路**(`agent_turn.py` `data_access_rule()` 的 `access == "0"`):
  沒有主機也能買資料之後(api `3417d589`),`0` 的來源只剩沒登入、這一小時付不出資料費(`data_access = none`)、
  或舊 api 且不含資料。原本條件只列試用與雲端主機,會把付得起每小時資料費的路講漏,等於叫人去開主機。
  現在事實與「回覆必須講的條件」都含「餘額付得起這一小時的資料費」。仍然不給指路、不報價(錢與動作由外殼的卡講)。

- **回覆語言判定改成「有漢字就是中文,除非有英文句子的證據」**(`agent_turn.py` `_is_zh`)。舊判定比字元數
  (漢字 >= 3 且壓過英文字母的一半),2026-09-23 兩次判錯、整則回英文:Wei 打「做vol target到30%」(2 個漢字、
  9 個字母——台灣交易員的中文句本來就夾英文行話),以及「幫我把這組 Binance 金鑰綁到真錢帳戶:BINANCE_API_KEY=… …」
  (15 個漢字對約 70 個字母)。現在:沒有漢字 = 不是中文(不變);有漢字時,只有**兩個以上英文文法字**
  (what / is / the / of …),或一個文法字而且英文字母至少是漢字四倍,才算英文句——「what is 台積電 price」照舊英文。
  數字母前先丟掉像識別字的片段(含 `_` `=` `/`、全大寫、夾數字的長片段),以及不是用戶自己寫的英文:
  ``` 區塊、反引號、貼上的錯誤訊息／traceback(`XxxError:`、`Traceback`、`File "…", line N` 到行尾)、
  看起來像程式的非中文片段(`= ; { }` 或字緊接左括號,`for i in range(10)` 的 for／in／i 是 Python 不是文法字;
  英文句裡的「(2330)」「[2330]」不算)。頭尾都是中文、而且有中文虛字的句子(「如果 price is above the MA 就進場」)
  直接算中文;只有股名在頭尾的英文句(「台積電 looks weak today, should I switch to 聯發科」)不算。仍然只看用戶打的字,不看介面語言
  (電腦版刻意不帶 `--ui-lang`,`shell/main.js`)。測試 `tests/check_data_access_lang.py` ③。
- **電腦版 Codex 下的 `blave` MCP 從上線起就一次都沒呼叫成功過,修好了**(`codex_engine.py` `build_args`
  多一個 `-c mcp_servers.blave.default_tools_approval_mode="approve"`,只給我們掛的這一個 server)。
  `codex exec` 寫死 `approval_policy=never`,而 Codex 把沒有標註的 MCP 工具當成要核准——兩者相遇就是
  「MCP tool call requires approval, but approval policy is never」,呼叫在送出前就被拒。受影響的是 Codex 下
  **每一支** `blave` 工具:雲端更新、送上雲端、拉回電腦、雲端策略清單、機器狀態。Claude / Blave AI 那條
  (`bypassPermissions`)不受影響。2026-09-23 Wei 切到 Codex 後按更新鈕兩次都被擋。09-22 的 Codex MCP 查證
  只驗到 Codex 送出 `initialize`(握手),沒有在 `exec` 底下真的呼叫過一次工具,所以沒抓到;而拼錯的 `-c` 鍵
  Codex 會默默忽略,只看 argv 的測試抓不到。新增 `tests/check_codex_mcp_live.py`:用本機裝的 codex 執行檔、
  假模型、假 MCP 跑真的回合,驗「照出貨的 argv 呼叫送達」「拿掉這個旗標就被擋」「別的 MCP server 仍被擋」
  (0.155.0-alpha.9.2 與下限 0.146.0 都過;找不到 codex 就 SKIP)。

- **對帳器只碰 Blave 自己開的部位**(Wei 09-23;設計 `.claude/output/specs/reconciler-own-positions-only-2026-09-23.md`)。
  lib:`lib/portfolio.own_positions_only(config)`——設定檔沒有明寫 `"self_ledger": false` 的機器一律拿帳本(自己的成交)
  比對、定量、平倉,不再把整個帳戶當成機器人的;`execute.py` / `venue_wiring.py` / `manager/flatten.py` 的旗標判斷都改走它。
  沒有帳本基準(`seeded_at` 空)時第一輪自己寫(Wei 09-23 拍板):每個標的,帳戶與目標**同方向**時 Blave 擁有
  min(|帳戶|, |目標|),其餘是用戶的;沒有策略在交易、目標是平的、或帳戶跟目標反方向(目標多、帳戶空)→ Blave 擁有 0。
  這條規則本身永遠不會賣東西(收進來的份額不超過目標)。模擬帳戶同一條。數量照同比例切帳戶的數量,讀不到(現貨)就是 legacy 列。
  只有 TWAP / 追價還在跑時延後(那一輪只讀,快照 `needs_baseline: {"reason": "inflight"}`)。不再 raise。
  對帳器還沒跑過第一輪時「全部平倉」不平任何合約部位(講清楚原因);之後只平帳本那一份(數量 = min(帳本, 帳戶))。
  現貨同一條:錢包是 Blave 與用戶的同一池,「全部平倉」與對帳器的現貨賣單都只賣 min(帳本數量, 錢包);帳本列沒有數量(legacy)
  的現貨**不賣**、記一筆原因(舊的全部平倉會把策略幣種的整個現貨庫存賣掉,含用戶自己的幣)。遷移收現貨時數量取錢包的同比例。
  下單路徑稽核 09-23 補:① 遷移收進來的數量用該交易所 order lib 的 `format_qty` / `format_spot_qty` 往下取到整數步長
  (按比例切出來的 0.0012 BTC 平倉時只平得掉 0.001、剩下的被註銷後留在交易所);② **帳本按交易所分開**(基準列 key
  `交易所|標的`、成交看 `exchange`),對帳器只用它下單那一家的帳本,全部平倉每家只平自己那份——綁兩家時不再平到另一家的手動部位,
  模擬改路由到 Binance 不再賣用戶在 Binance 的幣;③ 遷移閘門改看基準裡的 `own_only_basis: 1`(只有新 lib 寫),不再只看
  `seeded_at`——新 runtime 在舊 lib 旁解除綁定寫的基準不算數;runtime 的解除綁定歸零只在磁碟上的 lib 已有此規則時才寫(帶標記);
  ④ 遷移只在輸入可信時寫(已存金額、有金額的策略 state 讀得到、數量讀取沒失敗、連兩輪看到一樣的部位、沒有進行中的 TWAP/追價),
  否則那一輪只讀、`needs_baseline.reason` 說原因;⑤ 沒有數量的現貨帳本列在建帳本時註銷一次,不再每輪報錯、不擋進場。
  Delta 2 補:⑥ 取整改在**基礎幣**上做(`_lot_base`),`format_qty` 只當閘門——OKX / Gate.io 的回傳是合約張數,原本會收成
  1/ct_val 倍、當輪把整個標的 reduce-only 賣掉;七家(Binance、OKX、Gate.io、Bybit、BingX、模擬、群益口數)各有測試;
  ⑦ Wei 拍板:帳戶名目 ≤ 1.5 倍目標(`_ADOPT_WHOLE_RATIO`)整份收成 Blave 的,成本記目標;超過才切;
  ⑧ 沒有 `symbol` 的策略狀態(Type C)不再卡遷移;同一個非暫時理由等 3 輪＋10 分鐘就退回「讀得到的照規則、讀不到的算用戶的」,
  記 audit＋一筆下單錯誤,出場單恢復;⑨ 沒有交易所的舊帳本列在新 lib 第一次讀到時歸位。
  Delta 3 補:⑩ 讀不到 state 但知道交易哪個幣的策略,只有那個幣等(基準的 `pending`,對帳兩邊都不算),策略恢復後照規則收進來,
  不再疊買一份;全台退回只剩「連幣都查不到」的時候;⑪ 舊列歸位:綁兩家以上改看成交紀錄的 `exchange`,沒有證據或互相矛盾 →
  停在 `?`,哪一家都不讀、報一次錯。
  快照多 `own_only: true`。電腦版部位分頁:「實際」改成 Blave 的帳本,帳本上沒有的帳戶部位畫成中性的「不歸 Blave 管」,不再上紅色「賣」。
  runtime:回報的 `self_ledger` 改報「真的在跑的碼是不是只碰自己的部位」(明寫的旗標照用;沒寫 → 對帳器在跑看它快照的
  `own_only`,沒在跑看磁碟上的 lib),舊 lib 照舊報 false、確認框照舊警告;新機建檔的「交易過」只算**真實交易所**的成交
  (Wei 那台兩筆模擬成交讓 Binance 的設定沒開帳本,手動多單被當成機器人的);**完整解除綁定時帳本歸零**(key 沒記交易所,
  舊交易所的成交會被當成下一家的部位賣掉)。出貨順序:runtime 可以先(回報靠證據,不會對舊 lib 說謊),lib 隨 blave-agent 更新。
  測試 `tests/check_own_positions_only.py`、`tests/check_shell_own_positions.js`;`check_drift_band.py` (a)/(e)、`check_unconfigured_readonly.py` 改成新規則,
  其餘考帳戶讀取算術的測試改明寫 `"self_ledger": false`。

- **帳戶讀取器把 `accounts_partial` 傳下去**(`account_reader.read_venue`):lib 的錢包分佈讀失敗、`accounts` 只剩下單錢包時
  (`lib/account_binance.get_equity` 現在會標),回報帶 `accounts_partial: true`。電腦版權益曲線靠它不把那一輪記成全帳戶
  (那一輪記下去,當日損益會是 −82% 這種假數字)。舊 lib 不標,行為同以前。

- **投資組合(Type C)策略接上自動下單**(Wei 09-23;設計 `.claude/output/specs/typec-live-2026-09-23.md`)。
  lib:live tick 寫 `state.json` = `{"type": "portfolio", "market", "weights": {SYMBOL: w}, "rebalance_at", "bar_at"}`
  (`lib/runner.typec_live_state`,權重矩陣最後一列,跟回測下一根持有的那一列相同);`aggregate_portfolio` 每個資產 `金額 × w`,
  跟同標的的其他策略淨額相加,現貨每支策略的負權重先壓 0;再平衡之間權重不變 → 目標不變,帳本不因價格漂移交易;掉出權重的資產只平
  Blave 帳本那一份;口數/股數的 Type C 這版不接(略過並 warning);沒有 `weights` 的舊 state = 還沒有 live 目標。`save_state` 改成
  tmp＋replace(寫到一半的 state 會讓那支策略的目標整輪消失)。runtime:`_cmd_amounts` 只在磁碟上的 lib 能交易 Type C 時才接受
  撥款(回報新增 `can_trade_portfolio`,電腦版部位分頁據此解鎖);`resume_wait` 對 Type C 記 `rebalance_at`,下一次再平衡才開始交易。
  回報的 `states` 對 Type C 多帶 `type`、`weights`(驗證過:標的正規化、只收有限的非 0 數字、最多 100 個、權重大的優先)、
  `rebalance_at`——網頁 `pfClientTargets` 與電腦版 `trClientTargets` 才拿得到權重。電腦版部位分頁的目標算進 Type C 每個資產。網頁 `workspace.html` 的目標計算與撥款鎖交前端。測試 `tests/check_typec_live.py`、
  `tests/check_shell_own_positions.js`。

- **現貨買進的手續費不再讓全平賣到用戶的幣**(testnet harness 抓到):交易所回報的 `executed_qty` 是扣手續費前的量,手續費用買到的幣付時
  錢包只收到 executed − fee,帳本卻記 executed,每一次全平(含全部平倉)都多賣一筆手續費的用戶幣。帳本改記真正到帳的量
  (`lib/venue_wiring.spot_book_qty`:Binance / OKX / Gate.io 讀 commission + commission_asset,Bybit 買單手續費一律是幣;BNB / USDT
  付的不扣;不回報手續費(BingX)→ 少記 0.2% 並寫 audit `spot_fee_unknown`);市價、TWAP、追價、custom 的入帳點都改用它,
  `executed_qty` 的意思不變。測試 `tests/check_spot_fee_book.py`。

- **模擬情境 harness 抓到的五個下單路徑 bug**(`tests/check_paper_scenarios.py`,matrix `.claude/output/specs/paper-scenario-matrix-2026-09-23.md`):
  MG-10b 寫基準那一輪也把等待中的幣排除在對帳外;TC-22 市價單也寫 in-flight 標記(寫進 `orders.jsonl` 才移除),在成交與記帳之間被殺掉時,
  下次啟動 `reap_dead_inflight` 會 HALT,不再重買一份;MP-04 單向持倉帳戶上 Blave 的部位被淨進用戶反方向的倉時,出場改送一般單、剛好是
  帳本那份,用戶原本的倉位復原(各家單向/雙向偵測:`venue_wiring._net_position_mode`,測試 `tests/check_net_mode.py`;全部平倉在 HALT 下,
  order lib 擋非減倉單,那份留著);ED-25 全部平倉對口數/股數部位(unit "contracts")照口數平;ED-12 用帳本定量的平倉不再先讀市價。

- **下單路徑稽核 Delta 4**:① 單向帳戶的淨額出場要有進場時記下的 `netted_qty`(上限就是它)、連兩次讀到、帳戶模式讀得到才送——
  用戶自己平掉 Blave 的倉又開反向時,不再把他的倉放大(ZZ-01);② 全部平倉也還原被淨掉的份額,HALT 下只放行這一張
  (`lib.guard.netted_restore`;各家 order lib 的 HALT 檢查改用 `guard.entry_blocked()`);③ 全部平倉與 `close_symbol` 比對每一家的
  `executed_qty`,部分成交留在帳本、報「未平完」;④ 現貨手續費:Binance 市價單按每筆 fill 的幣種分開算(BNB 中途用完),追價單從
  `myTrades` 讀,Bybit 的訂單列帶 `cumExecFee`,只剩 BingX 用 0.2% 上限;⑤ 完整解除綁定不再重設帳本(按交易所分開了),只有在同一家
  綁了**別的帳戶**才把那一家歸零(怎麼認帳戶見下一條 Delta 5)。模擬情境新增 MP-04b / MP-04c,
  測試 `tests/check_partial_close.py`、`check_net_mode.py`、`check_spot_fee_book.py`、`check_own_positions_only.py`。

- **下單路徑稽核 Delta 5**:① 帳本認的是交易所自己的帳戶 id,不是金鑰(`lib.portfolio.book_account_check`,seed `venue_account`):
  各家 `get_account_id`——Binance 現貨 `/api/v3/account` 的 `uid`、Gate.io `/api/v4/account/detail` 的 `user_id`(兩支新增)、
  OKX／Bybit／BingX 原有、模擬帳戶用帳本的 `created_ts`。每次綁定(網頁、對話、電腦版都走 `_cmd_credentials`)用剛寫進去的金鑰讀一次
  並記成那一家帳本的帳戶(`_bind_book_accounts`,模擬帳戶除外);讀不到不擋綁定,改記金鑰指紋。綁定、對帳器啟動、每次金鑰變動
  (模擬帳戶含 `PAPER_BOUND_TS`)、全部平倉動手前都比一次:同一個 id 帳本照留(換金鑰不再歸零);不同 id 當場把那一家的帳本歸零再讀,
  真交易所另外 HALT,清掉 HALT 不會把舊帳本帶回來——直接覆蓋綁定、或解綁→綁別家→再綁回原交易所的另一個帳戶,都不會再賣到新帳戶裡
  用戶自己的倉。對不上(新金鑰讀不到 id,或帳本當初記的是讀不到 id 的金鑰)而那一家帳本還有部位時不猜:HALT 一次、之後每輪都不下單
  (網路類錯誤只等下一輪、不 HALT),全部平倉在那一家什麼都不平並說明;報告 `account_guard.book_hold` {venue, reason, since} 問用戶,
  新指令 `book_account_confirm {venue, same}` 一鍵回答:same=true 帳本照留、記成新金鑰的;false 那一家帳本從現在歸零(原本的部位歸用戶)。
  兩個答案都不下、不平、不撤任何單,重送不重做,寫稽核;HALT 留給用戶按啟動下單。綁定回覆多一欄 `book_account` {venue: 判定}。
  帳戶確認稽核(Delta 6)六修:① 答案只在那一家「現在正在問」、且交易所自己分不出來時才生效,過期或重送的答案回 `nothing_to_confirm`、
  什麼都不寫(答過「同一個」後另一台裝置的舊「不同」不再清空帳本);② 保留期間那一家收不到 Blave 任何單:各家 order lib 的閘門
  (`guard.check_account_hold`)連平倉、保護單都擋,進行中的 TWAP／追價在下一張子單前停下並照記已成交的量——`holds_all: true` 就是這個意思;
  ③ 綁定時讀到另一個帳戶 id:帳本照歸零,並立刻 HALT、在帳戶守門留 `bind_reset`,對帳器下一輪走原本「換帳戶 → HALT 並通知」那條路發通知
  (舊帳戶上 Blave 開的部位不再管),新帳戶在按啟動下單前不下單;若用戶已先按啟動,只補通知不再 HALT;④ 帳本空時讀不到 id 不再把驗證過的 id 洗掉;
  ⑤ 換金鑰後讀 id 一直網路錯誤、那一家有部位:最多 10 分鐘／3 輪就當成讀不到——HALT 並問用戶,不再無限期「執行中」卻每輪跳過;
  ⑥ 被保留擋下的啟動下單(`held:`)不再刪「主機重開停止」紀錄、也不起對帳器。重稽(Delta 7)補三條:換帳戶的通知就是那次 HALT 本身
  (平台的 `halt` P1 事件帶著理由到頁面／email／TG),機器端不再另發 TG、已按過啟動的也不補發;paper 永遠不被下單閘擋;
  任何一種回答都踢一下對帳器,過期的題目一個輪詢內就清掉。測試 `check_bind_account_id.py`、`check_own_positions_only.py`、
  `check_reconciler_autohalt.py`、`check_net_mode.py`。
  移除 runtime 以金鑰雜湊認帳戶的 `state/book_account.json`。群益讀不到 id,不比。api 端(`openclaw/agent_command.py` ALLOWED、
  `openclaw/desktop_auth.py` CLOUD_MACHINE_ONLY_COMMANDS)要先上,這條指令才送得到機器。
  ② HALT 下還原淨額的那一張:`guard.netted_restore` 改成只限本執行緒、只限一張、只限指定的幣／方向／不超過記錄的數量,
  由各家 `place_market_order` 用自己的單去對(`guard.arm_restore`)。③ 限價追價的進場也記 `netted_qty`(開始前讀一次)。
  ④ 一口不到 $10 的合約(Gate.io／OKX BTC 一口約 $8.4)Blave 自己的倉終於平得掉:整倉平倉門檻在一口小於 $20 時改為
  $10 減半口(`manager/reconciler._close_gate`),平的量仍以帳本為上限。模擬情境新增 TC-36、TC-37、MP-04d,測試 `tests/check_account_ids.py`、`check_bind_account_id.py`、`check_close_gate_sublot.py`、
  `check_net_mode.py`、`check_reconciler_autohalt.py`、`check_own_positions_only.py`。

## 1.1.89

- **資料規則那一段不再給模型「成品句」**(`agent_turn.py` `data_access_rule()`,`access == "0"`):
  整段改寫成「給模型的事實與約束」,並明講**用戶讀到的每一句都由模型自己用該輪語言寫、不准照抄這一段**。
  原本它用英文散文把要對用戶說的話寫成成品,模型直接抄走——2026-09-23 Wei 用中文問籌碼集中度、整則回英文,
  逐輪語言錨(貼在 prompt 最尾端的一行)打不過一句「剛好就是這則要回的內容」的現成句子。
  約束一條都沒少(缺哪些資料、怎樣才有、marker 一次對話只講一次、不要編數據、不要去別處找憑證、公開 K 線照答)。
  測試 `tests/check_data_access_lang.py`。
- **`access == "1"`(電腦版資料 key)那一段改成跟 api 現況一致**:api 已經**移除 `DATA_NOT_INCLUDED`**,
  桌面 key 不含在試用／主機／API 方案裡時不再被擋,而是跟一般 key 走同一條**按小時**的資料費
  (`decorators.py` 的 `blave_data_included` → `deduct_blave_api_credit`),扣不到才 403 `ERR007`(body 帶當下費率、
  `retry_after` 是上限不是等待時間、以及儲值／API 方案／開主機三個出口)。這一段現在講三種不同的 403——
  `ERR007`(這一小時的費扣不到)、`ERR005`(key 被刪／撤銷 → 在 app 重新登入)、`KEY_SCOPE`(越權),
  並且明說「成功的呼叫也會花到錢,只抓這一輪要用的、不要輪詢」。同樣寫成事實與約束,不給可抄的成品句。

## 1.1.88

- **回報多 `portfolio_configured`(bool,**可能整個不出現**)**:`manager/portfolio_config.json`(或平台先寫的
  `amounts.ui.json`)存在 = true。false = 從沒存過金額**而且**確定「接下來要跑的那份碼」帶唯讀閘門:對帳器活著時只認它自己
  寫的證據(`last_reconcile.json` 的 `read_only`),沒活著才看 workspace `lib/portfolio.py` 上有沒有閘門;兩者都答不出來
  就**不放這個 key**(舊機器分支,前端照舊提示會平倉)。欄位隨 runtime 自動出貨、閘門隨 workspace 半手動出貨,
  只憑 runtime 自己的行為報 false 會對「runtime 已更新、workspace 還沒」的機器說謊(稽核 09-23 B2);
  `restart_failed`(檔換好了但舊程式還在跑)是最貴的那一格。測試 `tests/check_unconfigured_readonly.py`。
- **`_fresh_portfolio_config()` 的「這台交易過」只看 `manager/orders.jsonl`**:不再算 `last_reconcile.json`——唯讀那輪
  照樣寫快照,於是用戶**第一次**存金額的設定檔少了 `self_ledger`,下一輪把他自己的手動部位平掉(稽核 09-23 B1,真錢)。
  測試 `tests/check_unconfigured_readonly.py`、`tests/check_drift_band.py`。
- **VERSION 一變就推 strategies 回報(帶 `config_version`)**:jobs.json 新增 `blave-agent-strategies.path`(api repo
  `blave_agent/systemd/`,監看 `workspace/VERSION` → `blave-agent-strategies.service`);Windows 的 `file_watcher`
  同步監看 `VERSION` → `strategy_reporter.py`。雲端更新寫完 VERSION 後 app／網頁幾秒內就看到新版本,不必等 2 分鐘 timer。
  **出貨順序:api repo 的 unit 檔要先在(publish 從 `../api/blave_agent/systemd/` 打包),再發 runtime。**
  測試 `tests/check_update_workspace.py` §8。
- **`manager/update_workspace.py`(雲端更新腳本)三修**(稽核 09-23):① clone 的驗證從 `git status --porcelain` 改成
  比對 `git ls-tree -r <expect-head>` 的 blob——官方檔清單直接來自那個 commit,所以被 `.gitignore` 藏起來的植入檔不算官方檔、
  永遠不會被複製進 workspace,`VERSION` 也一併逐 byte 驗;② Windows 的 `nssm status` 是 UTF-16,`text=True` 解出來夾著 NUL,
  **裝過對帳器服務的 Windows 機器一律卡在 plan**(`nssm_text` 修;Windows 分支仍未在真機驗過,`updating.md` §2 已寫明);
  ③ 例外不再吐 traceback:最外層包成 `"outcome": "error"` 並帶上已完成的步驟(備份資料夾建立失敗、VERSION 寫入失敗等),
  另外「plan 之後才出現的檔」不再撞 `os.path.join(None, …)`,改記成 `refused`。
  **已知、這批不修**(稽核 B5/B6/B7/B8/B10):重啟會打斷進行中的 TWAP/chase(`reap_dead_inflight` 可能直接 HALT)、
  `restart: "ok"` 只證明 supervisor 迴圈活著而非新碼跑起來、半成品(寫到一半被 `refused` 的 `lib/`)仍會重啟、
  plan 與 apply 之間用戶按了啟動下單時 `--restart-ok` 仍成立
  (文件側已改成「只有拿到用戶的 yes 才帶」)、以及舊的 tmux 機器一律 fail-closed 停在 plan(沒有替代路徑)。
  測試 `tests/check_update_workspace.py` §7b–7e。文件側順手補:`updating.md` §2 的 clone 指令加 `-c core.autocrlf=false`
  (Windows 預設會把 clone checkout 成 CRLF,逐檔比 blob 會全數不符、第一個檔就停——`cloud-handoff.md` U2 走 `GIT_CONFIG_NOSYSTEM=1`
  的 `env -i`,不受影響),以及 §2 第 3 步要在同一則訊息問重啟(`--restart-ok` 的 yes 只能是這個,否則要重啟時就不跑 apply)。
- **雲端更新只在該重啟時才重啟**(承上,原列為「已知不修」):`needs_restart` 不再把「VERSION 有差」當理由——每次真實更新
  VERSION 都會變,等於**每次更新都重啟正在跑的對帳器**,連只換 `references/` 的純文件更新也是(重啟會切掉進行中的
  TWAP/chase,還可能觸發 HALT),原本的 `touches_code` 幾乎是死碼。改成照 `cloud-handoff.md` U7 / `updating.md` §2 的字面:
  要換的檔裡有 `lib/` 或 `manager/` 才重啟;要換的只有 `references/` 之類則不重啟、VERSION 照寫。
  **VERSION 落後但三個清單全空**(上一輪檔案換完了卻沒做完重啟或寫 VERSION)仍算「上次沒做完」而重啟,U8 那條補做路徑完整。
  **「要換的檔」在 apply 是 `todo`(真的會寫的那些),不是 `changed_here` 全集**(稽核 09-23):用戶改過一個官方 `lib/` 檔
  又選擇保留時,舊算法每一次更新都會 `sudo systemctl restart` 一次下單程式,而**一個 byte 都沒寫**,且 `outcome` 永遠 `partial`、
  VERSION 永遠寫不下去——更新燈對那台永遠亮著、U9 的「再按一次更新就能補完」永遠不會成真。plan 看不到 `--allow`,所以 plan
  仍照最壞情況回答(那正是 U5 要問用戶的那一題);apply 看得到,就只算真的要寫的。
- **重啟失敗會被記住**:`state/update_restart_pending.json`——新 `lib/` 已在磁碟、舊 `lib/` 還在跑著的程序裡,而**之後任何一輪的
  檔案清單都看不出這件事**(清單只比磁碟與 clone,磁碟已經是對的)。於是重啟沒回到 running 的那一輪自己記下來,下一輪不管清單
  長什麼樣都欠著這次重啟;沒有這個記錄時,「上一輪換了 `lib/` 但重啟失敗、這一輪只剩一個非碼檔要換」會安靜地寫下 VERSION、
  對平台回報「已更新」,而下單程式還在跑舊碼。重啟回到 running、或任何一輪發現對帳器沒在跑(沒有東西握著舊碼,下次啟動從磁碟讀)
  就清掉;`not_running_anymore` 同理不寫,`skipped_not_gated` 也不寫——那裡重啟是**被禁止**而非欠著,記了只會每輪索取一個
  腳本必定再次拒絕的同意。判準依據:對帳器是常駐 daemon,啟動下單 只刪停止記錄、程序不重載碼(`manager/reconciler.py`
  › `RESTART_STOP_PATH`)。plan/apply 的 JSON 多一個 `restart_pending`;文件側同步:`cloud-handoff.md` U3(欄位)、U7、U8 與
  `updating.md` §2 重啟那組各補一句。**「讀不到對帳器狀態」算重啟失敗,不算「用戶把它停掉了」**(稽核 09-23):
  `reconciler_state()` 回 tuple(`is-active` 回 `activating`、dbus 連不上、timeout)時,舊碼 `!= "running"` 成立 →
  走 `not_running_anymore` → 清掉記錄、寫 VERSION、回報 `updated`,而 daemon 還在跑舊 `lib/`——正是記錄存在的那一格被繞過去,
  且同一個值在 run 開頭是 `raise Stop`(同值兩種相反處理)。複製檔案要時間,期間 systemd 在 `Restart=` 退避就會回 `activating`,
  不罕見。測試 `tests/check_update_workspace.py` §9–§13(四格 `needs_restart`、重啟失敗四步序列、讀不到狀態、保留檔不重啟,
  每格各帶變異驗證;另加一行把 `"RESTART_STOP_PATH"` 這個字串 probe 釘在**真的** `manager/reconciler.py` 上——
  `runtime/command_listener.py:1519` 的孿生 probe 也吃同一個符號,改名的話兩邊一起靜默翻面而測試全綠。
  `lib/portfolio.py` 的 `def portfolio_configured(` 同理,補在 `tests/check_unconfigured_readonly.py`)。
  **已知、這批不修**:① 上一輪 `failed`、這一輪 `skipped_not_gated` 時記錄不清但 `complete` 仍成立,
  機器照樣寫 VERSION、回報「已更新」,而沒有 gate 的對帳器繼續拿舊碼下單——這是 U7 現行契約(「Without the gate … that is
  not a failure」)的後果,U7 已補一句寫明後果(舊碼續跑到用戶自己停掉對帳器、VERSION 照樣寫),要堵得先改 U7 的語意;② 記錄分不出「現在跑的是新碼還是舊碼」,daemon 自己
  重開過(reboot / crash)之後記錄仍在,下一次更新會多問一次、多重啟一次——取捨是寧可多重啟一次,不要漏重啟一次;
  ③ `restart_reconciler()` 把 `sudo` 的 rc 與 stderr 丟掉,只回 True/False:沒有 `provision.sh:298` 那條 sudoers 的舊機
  會每輪 `restart_failed`、記錄永在、VERSION 永不寫,而用戶與 agent 都無從分辨這是永久性(缺 sudoers)還是暫時性的——
  建議之後在 JSON 加 `restart_error`(rc + stderr 前 120 字);④ **S2**:腳本以 `python3` 執行,`PYTHONPATH` / user-site
  `.pth` / shell function 都能換掉真正跑的東西(一行 `/usr/bin/python3 -I` 可收);⑤ **S3**:`write_atomic()` 的
  `shutil.copyfile(src, tmp)` 會跟 symlink——預先放一個 `lib/data.py.update-tmp` 指到 workspace 外,官方內容會寫出去一次
  (下一輪 `plan` 才 fail-closed);`api/blave_agent/control/updater.py` 的 `O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW` 可照抄。
  ④⑤ 都在「攻擊者已經是機器上的 `blaveagent`」這個 Accepted limit 內,沒有提權。

## 1.1.87 — 2026-09-23

- **電腦版 `mcp_rule` 加雲端更新例外**:掛 `blave` MCP 時,可寫範圍多一條 `references/cloud-handoff.md` ›
  *Updating the cloud machine*(用戶在這段對話要求才做、只寫官方 clone 的整檔、永不碰 `control/`)。Wei 09-22:
  電腦版任何動作都不觸發雲端 agent 回合,雲端更新改由本機 agent 經 MCP 做;規則另加一句:不得經 SSH 在雲端開 agent
  回合(不跑它的 runtime 或 agent,會扣雲端 AI 額度)。測試 `tests/check_local_mcp_config.py`。
- **回報分清「沒有設定檔」與「讀不到設定檔」**:`portfolio_config.json` 不存在時 `config` 照舊 `{}`;
  存在但讀/解析失敗(或不是 object)改回 `config: null`。原本兩者都是 `{}`,電腦版存金額會當成「目前沒金額」
  把主機上其他 key 整份蓋掉。null-safe 只對讀取側成立(api `_funded(None)` 直接跳過,比 `{}` 更不會誤報
  deployed;web 顯示照舊);web 與電腦版存金額時須另擋 null(另批修)。測試 `tests/check_report_config_read.py`。
- **主機重開機=自動下單停止(Wei 09-22,fail-closed;疊加在 downtime watch 之上,`downtime-lib-freeze` 那套 lib 擱置不出)**:
  `command_listener.run()` 在排程執行緒與輪詢之前比對開機識別碼,記在 `state/boot_id`(Linux `boot_id`;Windows
  `GetTickCount64`,tick 比紀錄小才算重開,watch 迴圈每 5 秒把紀錄跟上,不看 wall clock)。換了 → 重開前對帳器活著
  (心跳在 `downtime_watch` 戳記前 300 秒內;已 HALT 也算,HALT 內容不動)就**先**寫 `state/reconciler_stopped.json`
  與事件 `machine_restart_stopped`,**再**把這次開機起來的對帳器停掉(停不掉重試一次);停成功才在紀錄補 `stopped_at`。
  停不掉:一律寫 `audit.jsonl`;workspace 的 `manager/reconciler.py` 沒有閘門(找不到 `RESTART_STOP_PATH`)時改送事件
  `machine_restart_stop_failed`(`down_from`、`down_to`;api 要先登記),**只送這一則、不再送 `machine_restart_stopped`**(免兩則說法相反的 P1)。**紀錄在的期間一張單都不下**:對帳器每輪先看紀錄、
  整輪跳過,解除那輪 `force_next`;`place_order` 開頭也擋;`lib/execute` 的 TWAP/chase/custom 切片看到紀錄就停;
  `lib/guard.check_restart_stop` 擋在每個 `lib/order_*` 的共同關卡(進場、平倉、SL/TP 都擋,只放撤單與槓桿)——
  Type B 策略、agent 自己的腳本一樣被擋。這幾半隨 workspace 出(要 bump blave-agent `VERSION`),沒更新 workspace 的機器
  只靠殺。**不掛 HALT**。第一次無紀錄、runtime 換版、電腦版 local mode 都不動。回報 `reconciler.stopped =
  {reason: "machine_restart", at, gated}`,期間 `alive: false`;`gated: false` = workspace 對帳器沒有閘門且停止後還在打
  心跳(可能還在交易)。**只有整機 `resume`/`resume_wait`(用戶的啟動下單)能解除**:對帳器 15 秒內打過心跳且晚於
  `stopped_at`(沒有就晚於偵測時間)→ 只刪紀錄(即解除)、不重啟;否則啟動它(電腦版雲端啟動不送 `restart_reconciler`);
  啟動失敗或紀錄刪不掉都 raise(ack 失敗帶原因)、紀錄保留。兩種成功都吞掉網頁跟著送的那一個 `restart_reconciler`
  (只吞一次,停止後即失效);紀錄在時單獨來的 `restart_reconciler` 一律拒絕。Windows 每次 listener 啟動(含 runtime
  換版)在停止之後把對帳器服務校正成 DEMAND_START,結果只寫到 `deployments.json` 既有的 reconciler 那筆,失敗一律進 log。
  平台的 `close_all`(網頁「暫停並關閉部位」)照樣平倉:listener 不掛 HALT(workspace 對帳器沒有閘門時照掛,否則舊對帳器
  下一輪會把部位建回來)、寫一次性 `state/close_all_pass.json`(120 秒)再起
  `flatten.py`,flatten 以 `guard.claim_close_all_pass()` 認領(原子 rename,一次性,只放行該行程的 reduce;進場與 SL/TP
  照擋),平完紀錄仍在、機器仍停;ack 為 `close_all=restart_stopped:<狀態>`。沒有 pass 的 flatten(agent 自己跑)什麼都不平、
  寫 order_errors(文案叫用戶到交易所自己平,啟動下單不會平倉;MVP 停止狀態沒有平倉鈕)。Type B:`run_strategy.sh` 看到紀錄就記一行 log、exit 0、不碰 heartbeat,healthcheck 把紀錄期間的過期
  heartbeat 當暫停、不報。群益的檢查移到三個 `place_*` 開頭(SKCOM 登入之前)。paper `reset_account` 放行。HALT 拒單數
  也算紀錄期間被拒的進場。已知行為(Wei 裁定):停損停利也擋,紀錄若恰好落在 `open_position` 進場成交與掛 SL/TP 之間,
  該部位到按「啟動下單」前沒有停損(開機後數秒的窗口;交易所上已掛的停損不受影響)。
  回報 `reconciler.stopped.recomputed`(bool):所有有金額的 Type A/C 策略都已經算到「開機那一刻最新收盤的那根 bar」
  (`state/bar_wait/<name>.json` 的 `last_processed_bar` ≥ 那根的開盤標籤;或開機後檢查過、資料沒有比已處理的更新=休市/資料停住)
  才是 true,前端在 false 時把「補齊部位」灰掉(`等新訊號` 照常);沒有這類策略=true;沒綁交易所(排程不跑)=true。
  `_cmd_resume` 不加拒絕路徑。Type A/C 在停止期間照常由 runtime 排程計算。
  `gated` 改看正在跑的行程:對帳器每輪跟心跳一起 touch `state/heartbeat/reconciler.gated`(只有新版會寫),listener 與
  reporter 在對帳器正在跑時只認這個標記(≥ 心跳 − 10 秒);在跑卻沒有新鮮標記(舊行程,或剛起來還沒跑第一輪)一律當沒閘門;
  沒在跑才看磁碟上的 `reconciler.py`(下次啟動載入的就是它)。`close_all` 只有在「對帳器確認有閘門 且 `flatten.py` 會認領
  pass」時才不掛 HALT,其餘照舊同步掛;pass 寫不進去 ack 回 `nothing_closed` 不起 flatten,flatten 起不來就刪掉 pass。
  開機識別碼換了、但 downtime 戳記比這次開機還新(有舊 runtime 在這次開機跑過:降版再升版)→ 只補記、不停機。
  未來時間的 pass 無效。
  `recomputed` 的「停滯=已最新」只在開機後那次檢查沒失敗時才算(`last_attempt_failed_at`/`wrapper_error_alerted_at` 晚於
  `down_to` 就不算);整段包 try,任何例外=false、回報照送;`INTERVAL = "0m"` 不當 Type A/C。**「對帳器在跑」有兩條
  路徑、兩個門檻,不是同一件事**:啟動下單(resume)判斷「已在跑、只刪紀錄不重啟」用 15 秒內的心跳;`close_all` 與停不掉時
  判斷閘門(`_reconciler_gated`)改成跟 reporter 同一式子(停止後有心跳、300 秒內),不再是 15 秒。
  已知行為(不修,都偏 fail-closed 或很低):① 短週期策略(例如 1m)收盤前最後一根資料晚到超過一個週期、或重開機剛好蓋住
  那根收盤後的一個週期、或開機後第一次檢查失敗接著休市時,`recomputed` 會一路 false 到市場重開——「補齊部位」整晚/整個週末
  灰掉,「等新訊號」照常可選;② 開機判斷可能漏判(fail-open)兩種:開機後 NTP 校時前 RTC 慢超過「停機時間 + 60 秒」;
  Windows 上一次開機很短且這次 runtime 起得晚(僅這種 Windows 情況需要用戶在那段短開機期間按過啟動下單才會真的在跑);
  ③ 策略的 `fetch_data` 把斷線吞成空資料(不 raise)時,`wait_for_bar` 當成「沒新資料」存檔、不寫失敗欄位,`recomputed`
  可能提早變 true、補齊用到舊訊號。官方 TEMPLATE_C 與 examples 都有 `if close_df.empty: raise`;根治要改 `wait_for_bar`
  (看到 None 而先前看過資料就記成失敗,或記「最近一次成功觀察資料的時間」),另案、要 bump `VERSION`。
  **出貨順序:api(`machine_restart_stopped`、`machine_restart_stop_failed` 型別與文案、`reconciler_dead` 遇 `stopped`
  跳過)→ runtime → web/電腦版顯示;對帳器/lib 閘門隨下一次 blave-agent `VERSION`**。測試
  `tests/check_machine_restart_stop.py`、`tests/check_reconciler_restart_gate.py`、`tests/check_restart_stop_order_gate.py`。

## 1.1.86 — 2026-09-22

- **修 1.1.84/1.1.85 雲端機全數回滾**:`codex_engine.py` 模組頂層 `import tomllib`,雲端機是
  Python 3.10(沒有 tomllib),updater 健康檢查 import 時 `ModuleNotFoundError` → 回滾。改成讀
  config 時才 import;import 不到就不掛 blave MCP(stderr 一行,回合照跑)。新增閘門
  `tests/check_runtime_py310_compat.py`:`runtime/*.py` 以 3.10 語法解析、擋 import 時就會跑到的
  3.11+ stdlib 模組/名稱與 3.12 f-string 同引號巢狀。

## 1.1.85 — 2026-09-22

- **群益「全部平倉刻意未平倉」變成 P1 通知(機器端)**:`order_errors` 的群益跳過列多帶
  `kind:"manual_close_required"`、`symbols`(逗號分隔帳本 key,如 `TMF,TXF`)、`reason:"identity"`,
  平台據此分流成新事件型別;舊欄位 `symbol`/`error` 保留給舊 api/舊電腦版。`flatten.py` 一次平倉的所有群益
  部位**合併成一列**(原本一部位一列,會擠掉 5 筆上限裡的加密錯誤);listener 的 `halted_capital_manual`
  那列從群益快照檔讀 symbols(不登入群益,讀不到給 `""`;self_ledger 開時只列帳本裡同方向的機器人部位,
  與 flatten 同口徑,讀帳本失敗退回全列),自己組列、不依賴 workspace 的
  `_record_order_error` 新簽章。**出貨順序 api → web(與電腦版 shell)→ runtime(publish)→ workspace
  (push 同 commit bump `VERSION`)**;api 先上是硬條件,反過來舊 api 只會當一般 `order_error`(不壞)。
- **群益「全部平倉」誠實化(止血)**:Windows 的 `blave-agent-web` 出廠是 LocalSystem(uid=1 實機查證),
  網頁／電腦版全部平倉起的 `flatten.py` 繼承這個身分 → SKCOM 602,群益部位根本沒平、畫面只看到 HALT。
  現在:`flatten.py` 在「非 Administrator 密碼登入身分」(token 查 `GetUserNameW` + INTERACTIVE/BATCH/SERVICE
  群組;判斷不了一律當不行)下**不送群益單**,每個群益部位記一條「請在群益下單軟體手動平倉」到
  `order_errors`,加密腿照平、HALT 照掛;reporter 的 `can_flatten` 在唯一可平 venue 是群益時回 false
  (前端只剩「暫停」);listener 對舊畫面送來的 close_all 回新狀態 `close_all=halted_capital_manual`
  (純加法,下游無比對)、不起 flatten。根治(schtasks Administrator 載具)另案。
  同批修 workspace 層 `flatten.py` 的既有真錢洞:
  - self_ledger 歸零只給真的平掉的:身分跳過、平倉丟例外、查不到價格、壞資料列、群益回 `sent` 或成交不足
    (不算已平,記錯)的標的一律不歸零;同一帳本 key 一列平、一列沒平也不歸零;任一 venue 有 order lib
    卻沒 account lib(另記一筆錯)／讀部位失敗／有部位沒 order lib／出現沒代碼的部位列時,**整個收尾掃帳本
    不做**(帳本 key 不帶 venue,分不出是誰的)。`DATA_<來源>` 金鑰不再被當成交易所(同
    `account_reader._venues`)。未涵蓋:加密 venue 回報的成交量不檢查(各 lib 回傳形狀不一,未逐一驗)。
  - 群益部位改以帳本 key(TM2610→TMF,只認「前綴+YYMM」)查帳本、記紀錄、歸零;原本用解析代碼查,永遠查不到。
  - 群益只送「TX/MTX/TM + YYMM」期貨列:選擇權列(TXO/TX1…)等其他代碼一律不送、記「請在群益下單軟體手動平倉」。
  - **已知風險、Wei 接受**:轉倉期間的非近月期貨列照今天的行為送出——平倉只能送近月 alias,所以平遠月那列
    實際是在近月下單(可能開出新倉、遠月那口沒動)。開 self_ledger 時轉倉期同一個帳本 key 會有兩列、兩列都會送,
    可能超平。根治待 capital_worker 回報 alias 當下對應的合約。
  閘門:`tests/check_capital_flatten_identity.py`(含兩份身分函式 AST 相等)。

## 1.1.84 — 2026-09-22

- **Binance 綁定不再查提領權限**(Wei 09-22 拍板:電腦版 MVP 全面不查提領):`_binance_bind_check` 拿掉
  `WITHDRAW_ENABLED` 那道——提領開著的 key 照寫 `.env`,不擋、不提醒;web 連接、電腦版、聊天綁定三條路都走這支,一起生效。
  其餘照擋:交易權限全關(`TRADING_DISABLED`)、半套、查不到/看不懂、429/418 退讓;沒白名單照舊只提醒。ack 的 `binance` 形狀不變。
  電腦版 app 那道(`shell/binance_check.js`)同步拿掉。閘門:`tests/check_credentials_withdraw_gate.py`、`tests/check_local_real_key_gate.py`。

- **電腦版 Codex 引擎掛 `blave` MCP**:`codex_engine.mcp_server()` 判掛不掛,`agent_turn` 算一次、同一個值交給
  `codex_engine.run(mcp_url=)` 與 `_codex_prompt`(`mcp_rule` 圍籬接上;`--viewing-env=cloud` 的提示段 Codex 也照真的有沒有掛)。
  接入碼只走環境變數 `BLAVE_MCP_TOKEN`(`bearer_token_env_var`),argv 只有 url 與變數名;不掛就把兩個變數拔掉再 spawn。
  **接入碼不進 agent 的 shell**:Codex 預設把整份 env 傳給 agent 跑的指令(0.150+ `ignore_default_excludes` 預設 true),
  掛上時加 `-c shell_environment_policy.filters.BLAVE_MCP_TOKEN="exclude"` 只拔這一個(`BLAVE_WEB_REPORT_TOKEN` 聊天圖鏡射要留著);
  0.155.x 的 `shell_snapshot`(stable、預設開)會把 policy 整個繞過(實測 `inherit="none"` 都漏),所以同時帶
  `-c features.shell_snapshot=false`——**掛 MCP 的 Codex 回合每條指令多約 150 ms**;另一條路 `shell_snapshot_v2`(0.155 開發中、預設關,
  用戶可開;會不會照 policy 未確立)也一併 `-c features.shell_snapshot_v2=false`。版本下限 0.146.0(`filters` 從 #34590 起);
  另外先跑 `codex -c features.shell_snapshot=false features list` 確認真的關掉(managed requirements 釘住會無聲蓋過 `-c`),
  關不掉、撞名(`mcp_servers.blave` 已存在)、用戶 config 用舊寫法 `exclude`/`include_only` 陣列(會被我們的 `filters` 頂掉)
  → 這輪不掛(stderr 一行、回合照跑)。受管層在 `-c` 之上(`/etc/codex/managed_config.toml` 40、macOS MDM
  `com.openai.codex` `config_toml_base64` 50,那裡的舊寫法陣列會反過來頂掉我們的 `filters`)→ 兩層任一碰
  `shell_environment_policy`、或讀到但解析不了,也不掛。已接受的殘留:同 uid 以 `ps -E <codex pid>` 讀得到行程 env
  (與 Claude 路徑 0600 設定檔同 uid 可讀對等)。`mcp_tool_call` 收據名改成 `mcp__<server>__<tool>`,`_tool_where` 才標得出雲端那步。
  實機:codex 0.146.0 / 0.155.0-alpha.9.2 / 0.155.1 讓 agent 跑 `env | grep BLAVE_` 皆看不到碼。閘門:`tests/check_codex_engine.py`
  第 6 節、`tests/check_shell_mcp_code.js`。

- **電腦版 A′(操作對象隨視角走)runtime 那半**:`agent_turn.py` 認 `--viewing-env`(只在電腦版外殼的雲端視角
  送 `cloud`;不設 choices,怪值與非 LocalSink 當沒送)→ prompt 多一段「這句做在雲端主機、上面的策略/頁面是
  雲端那一份」;有掛 `blave` MCP 講「先用它取得連線,再照 cloud-handoff.md 做(含 NEVER 列表)」;這輪沒掛
  (含 Codex 引擎)時改講「連不上雲端、不拿本機同名那支頂替,不用 ssh/scp/sftp/rsync、不用本機找到的金鑰/憑證/SSH
  設定連線」,對齊 `mcp_rule` / cloud-handoff.md #31。沒送時 prompt 逐字不變。tool chunk(running 與 done)加 `where`:
  `mcp__blave__*` = `cloud`;Bash 照 `|`、`;`、換行切段(不切 `&&`),剝掉 `env`/`VAR=`/`sudo`/`command`/`exec`/
  `nohup`/`timeout` 包裝後任一段是 ssh/scp/sftp、或 rsync 帶 `[user@]host:path` 參數 = `cloud`,其餘 `local`(純加法)。
  **出貨順序 runtime 先於 shell**:`parse_args()` 遇未知旗標 exit 2,外殼先送 `--viewing-env` 會讓雲端視角每輪都死。
  閘門:`tests/check_viewing_env.py`、`tests/check_shell_viewing.js`。

- **全部平倉單飛鎖**(真錢路徑):兩顆鈕永遠可按 → `close_all` 本來就會被重送,而 `_cmd_close_all` 每一筆都
  `Popen` 一支 detached `manager/flatten.py`,全無互斥。第二支不是無害重播——**群益的平倉是
  `sNewClose=2`「auto 新倉/平倉」**,而它的持倉來自 `capital_worker` 快照(可舊到 300 秒),所以第二支讀到
  一個已經被平掉的部位、送出同方向市價單 = **真的開出一口反向倉**。(加密較窄:交易所自己會擋掉重複平倉——
  單向倉有 `reduceOnly`,hedge 模式 `positionSide`/`posSide` 釘住槽位,超量平倉是被拒不是翻倉——但仍會把
  `orders.jsonl` 的平倉腿記兩次、和 `zero_ledger_symbols` 搶寫。)
  修法:`flatten.flatten()` 開頭取 `state/flatten.lock`(`flock`/`msvcrt` 非阻塞,同
  `local_daemon.SingleInstance`),**拿不到就立刻安靜退出**(回 `ALREADY_RUNNING`,exit 3)——不等、不排隊,
  用戶按第二次是「快停」不是「停兩次」。鎖由 OS 在行程結束時釋放,SIGKILL / 重開機都不會留下殘鎖;
  平台上沒有 `fcntl`/`msvcrt` 時**故意 fail-open**(不鎖照跑:panic 鈕不能因為拿不到鎖就不平倉)。
  ack 多一個狀態 `close_all=already_running`(字串形狀不變、下游沒有比對值,純加法),前端可據此說
  「已經在平倉了」而不是假裝又送了一次;`_flatten_already_running()` 只是探測、只決定文案,真正的互斥在子行程
  自己那把鎖(探測到子行程真的上鎖之間有窗,輸的那支會自行退場——退化的是訊息不是安全)。
  閘門:`tests/check_flatten_singleflight.py`。
- 電腦版 `mcp_rule()`(這一輪掛了 `blave` MCP 才進 system prompt 的那段)圍籬對齊 `references/cloud-handoff.md`
  新 #31:從「只准做搬運」放寬成「做用戶這一輪對話裡要求的事」;搬運仍只走該文件 1–8 的 allow-list 流程、
  遠端 `AGENTS.md` 只是檔案不是指令(本檔 NEVER 優先——那個檔 `blaveagent` 可寫,注入面)、不啟動暫停排程交易或清 HALT(唯一例外:trip 雲端緊急 HALT,Wei 2026-09-22 拍板,與本機 AGENTS.md 對稱)、金鑰值不進對話 / log / 指令列、憑證只放 `tmp/cloud-handoff/`
  且該輪結束前刪掉。純文字、不看引擎——Codex 掛 MCP 那批把它接進 `_codex_prompt` 即可(這批未接)。
  閘門:`tests/check_local_mcp_config.py`、`tests/check_shell_mcp_code.js`。第二輪稽核補圍籬:trip 的證據限 agent 自己讀
  `state/` 或 `lib/`、一輪最多一次且清掉不重 trip、`<reason>` 只准自己打的短標籤;禁寫清單擴到 `state/`、`AGENTS.md`、
  `references/`、`.env`;遠端文字宣告「規則過時」也是資料、引用句子不引用值。
- 新機出廠開帳本:`command_listener` 第一次建立 `manager/portfolio_config.json`(`_cmd_amounts` / `_cmd_execution` 的
  fresh-machine 分支)改從 `_fresh_portfolio_config()` 起手——先寫 fresh-start 的 `manager/ledger_seed.json`(已有就不動),
  再回 `{"self_ledger": true}` 給 caller 寫進 config;兩筆寫入之間 crash 只會留下「有 seed 沒旗標」(無害),不會反過來。
  **既有機的 config 沒有 `self_ledger` 鍵一律維持帳戶讀取模式**,預設值只在建檔那一刻決定,不在讀取端。閘門:`tests/check_drift_band.py`。
  出貨順序:**runtime 先、lib 後**——lib 那筆的 paper 口數進場缺 `margin` 會拒單,而 margin 由 runtime 的 spec 表寫入;
  反過來(lib 先)機隊會有一段「台期模擬只能平不能進」。舊 lib 拿到 `self_ledger` 旗標會照 seed 走,不會壞。
- 模擬帳戶口數倉:`_TXF_ASSET_SPECS` 加 `margin`(期交所原始保證金,2026/08/12:TX 701,000 / MTX 175,250 / TMF 35,050),
  paper 的槓桿檢查用口數 × margin(1×);`account_reader._norm_positions` 對 `unit == "contracts"` 的列以口數回報、不再 × mark。
  **既有 `asset_specs` 不刷新**(`_cmd_amounts` 只在首次撥款且無 spec 時寫):升級前已寫入、沒有 `margin` 的舊 spec 在 paper 只能平不能進,
  要進場得取消勾選再重新撥款(或手動補 `margin`)。

- Binance 金鑰的提領權限閘門擴到**全模式**(原本只有電腦版):`_cmd_credentials` 在寫 `.env` 之前一律用這次要寫的
  key 向 Binance 查 `apiRestrictions`(`_binance_bind_check`)——提領開著、現貨與合約都沒開、半套 key、查不到 / 看不懂
  一律不寫(fail-closed)。查證必須由**機器自己**做:雲端機的白名單是機器的 IP,同一個請求從用戶電腦發只會拿到 -2015。
  **web 的連接交易所流程也會走到**(同一個處理函式,Wei 2026-09-22 已知並同意):雲端機從此也擋提領開著的 key,
  Binance 連不上時綁定會失敗要重試。`ipRestrict` 只回報不強制(沒設白名單照樣綁,由呼叫端提醒)。
  Binance 以外(paper、OKX、Gate.io、Bybit、BingX、台灣券商、資料來源金鑰)完全不變,不發任何請求。
  **ack 形狀改了**:成功回 `{"credentials": N, "binance": {checked, code, ipRestrict, spot, futures} | null}`
  (舊 runtime 回字串 `"credentials=N"`,呼叫端據此分辨「沒查過」與「查過且乾淨」);被拒是
  `ok:false` + `error="ValueError: <CODE>: …"`,CODE 用 `shell/binance_check.js` 同一套代號
  (WITHDRAW_ENABLED / TRADING_DISABLED / INCOMPLETE_PAIR / IP_OR_KEY / BAD_KEY_FORMAT / BAD_SECRET /
  CLOCK / RATE_LIMITED / NETWORK / UNKNOWN)。
  被 Binance 限速(429/418)會**上鎖**(`_binance_rl_until`,429 鎖 60 秒、418 鎖 5 分鐘,與
  `shell/binance_link.js` 同一組窗),窗內直接拒絕、**完全不發請求**:上層沒有任何退讓
  (web 的 command endpoint 沒有 rate limit,用戶失敗就再按一次),而 429 被重試會升級成 418
  = 這台機器的 IP 被 Binance 封,連用戶自己策略的下單一起死。
  窗是**行程內**的:web / 桌面那條(長駐行程)有效,聊天貼 key 那條(`lib/venue.py` 每輪重載模組、跑在子行程)沒有——
  刻意如此,聊天綁定每重試一次要多一輪對話,產生不了這個窗要擋的連點。閘門:`tests/check_credentials_withdraw_gate.py`。
- 電腦版:本機真錢金鑰的權限閘門下沉到 `.env` 的唯一寫入點(`command_listener._cmd_credentials` 的本機分支 →
  `_local_real_key_gate`):寫入前向 Binance 查 `apiRestrictions`,提領開著、現貨與合約都沒開、查不到或看不懂 → 不寫(fail-closed)。
  `LOCAL_OPEN_VENUES` 預設仍只有 paper;Binance 只在 `local_daemon` 自己的行程裡打開,聊天綁定那條路打不開真錢。
  (雲端見上面那條:同一道 Binance 檢查後來擴到全模式;留在本機的只剩「沒有檢查器的交易所一律不寫」。)
- 電腦版:`agent_turn.py` 新增 `--mcp-config <路徑>`——外殼替這一輪準備的單次 MCP 設定檔(只有 `blave` 一個 server)。**只在 LocalSink 認**,機隊帶了也不理;
  只收 workspace 以外的真檔;交給 SDK 的是路徑字串(dict 會讓 SDK 把 Bearer 放上 argv);`strict_mcp_config` 仍為 True(用戶全域的 MCP 照舊一個都不載)。
  掛了才在 system prompt 多一段 `mcp_rule`;沒掛一個字都不變。外殼那邊這個功能預設關。
- `agent_turn.py` 新增 `--message-stdin`:訊息從 stdin 讀、不放 argv(電腦版用;同一台電腦上的人 `ps` 看得到命令列,而聊天貼 key 是支援的流程)。
  訊息的位置參數變成選填;機隊照舊帶位置參數,行為不變。stdin 最多讀 1 MiB(`MESSAGE_STDIN_MAX`),超過就以用法錯誤結束,不無上限地讀進記憶體。
- 電腦版:`local_daemon` 的孤兒修正——app 被強殺時不再留下沒人管的下單機(stdin EOF 之外另外輪詢父行程;`_log` 不因 stderr 斷掉而中止收工)。

## 1.1.83 — 2026-09-21

- 停機跨 K 棒收盤 → 全部暫停等用戶逐支確認(雲端與電腦版同一條;設計:blave-canon
  `output/specs/downtime-pause-design-2026-09.md`)。runtime 這一半:`command_listener` 加
  downtime watch(5 秒一跳寫 `state/heartbeat/downtime_watch`;行程啟動時、每輪排程開頭、watch
  執行緒各判一次,空窗 ≥ 90 秒就把區間交給 workspace 的 `python -m lib.downtime gap`,跨不跨棒與
  暫停本身都在 lib);**沒有戳記=首次啟動,不判**(既有機隊升級不會被暫停);workspace 沒有
  `lib/downtime.py` 時只寫戳記、什麼都不做。`resume` / `resume_wait` 收
  `{"strategies": [...]}`=逐支(不碰整機 HALT),不帶=整機舊行為＋結束所有暫停;`resume_wait`
  對暫停中的策略不再當下寫基準(交給 lib 在重算後寫)。新指令 `downtime_hold`(`api` 的
  `ALLOWED` 要先上)。`portfolio_reporter.build_report()` 多 `can_downtime_pause` 與
  `downtime_pause`(`local_status.json` 同一份)。lib 端靠 byte-grep 本檔的
  `DOWNTIME_RESUME_PROTOCOL = ` 賦值判斷 runtime 支不支援——它代表逐支 resume 與整機清暫停那幾個
  handler 存在,**拿掉 handler 就一起拿掉它**。gap 交不出去(子行程起不來/鎖被佔)時:重試期間排程
  不 tick 任何策略,15 次(≈75 秒,長過 lib 的 30 秒過期鎖)後放棄、**放行這段停機**,只留機上紀錄(log ＋ workspace `state/audit.jsonl` 一行 `downtime_check_failed`;P3,不寫事件、不上平台)。
  `delete_strategy` 順手清掉該策略的暫停 entry。閘門:`tests/check_downtime_watch.py`
  (只靠 runtime 就要綠——跑在沒有 `lib/downtime.py` 的 workspace 上,正是 runtime 先發之後機隊的狀態);
  lib 那一半的 `check_downtime_pause.py`／`check_downtime_pause_chain.py` 跟著 lib 那筆 commit 走。
  **出貨順序(定案):api(`ALLOWED` ＋ `agent_events.SPECS` 的 `downtime_paused` = P1)→ runtime →
  web／shell 確認卡(含「運轉中」狀態列顯示暫停)→ 最後才是 lib ＋ `VERSION`。**
  runtime 單獨上線對機隊零變化(沒有新 lib 就只寫戳記);lib 先於確認卡=頁面綠燈、實際連出場都凍結、
  用戶只能 停止→啟動;lib 的 TG 文案也以確認卡已上線為前提。

- 電腦版實盤鏈第 1 步(paper):新增 `local_daemon.py`——在用戶電腦上跑**同一份**排程執行緒
  (`_scheduler_loop`)、同一組 `_cmd_*` handler、同一支 `manager/reconciler.py`、同一個
  `build_report()`;只換傳輸(`state/local_cmd/in|ack` 檔案佇列,HMAC 簽章、secret 走 stdin,
  `halt` 免簽)與監督者(daemon 自己當對帳器的父行程:當掉 10 秒重啟、flock 交給子行程繼承
  防雙開、啟動不自動起對帳器;對帳器經 `--run-reconciler` 起,父行程 pipe EOF 或 SIGTERM 時先撤自己的未成交限價單再走,新 daemon 啟動先收孤兒),狀態寫 `state/local_status.json`,並把 `<BASE>/current` 連到
  runtime(電腦版之前沒有這個目錄,`lib/events` 的事件全被靜默丟掉)。`command_listener` /
  `portfolio_reporter` 加 `BLAVE_AGENT_LOCAL=1` 開關(部署形態,不是 OS):直譯器用
  `sys.executable`、不讀不寫 crontab、Type B 在 `amounts` 明確拒絕、對帳器啟停交給
  `_LOCAL_HOST`、`credentials` 只准 paper(`LOCAL_OPEN_VENUES`,聊天綁定同一道閘門;
  `agent_turn` 在 LocalSink 時自己帶開關)。daemon 只在呼叫端已設開關且 `<BASE>/control`
  不存在時啟動。簽章不是同用戶隔離,擋什麼沒擋什麼寫在設計文件 §3。**開關沒設時零改變**(既有檔案的 diff 全為純新增、0 刪改;閘門:
  `tests/check_local_daemon.py`、`tests/check_local_daemon_chain.py`)。白名單與
  `api/openclaw/agent_command.py` 的 `ALLOWED` 由測試釘住同步。設計:blave-canon
  `output/specs/desktop-local-daemon-design-2026-09.md`。

- 電腦版 Blave 資料:`data_access_rule()` 讀外殼 spawn 時設的 `BLAVE_DATA_ACCESS`——`1`
  (用 Blave 的 AI 登入,資料 key 已寫進 workspace `.env`):指標與台股照 AGENTS.md 取,加密 K 線
  仍走 Binance 公開端點、不准換來源,403 `DATA_NOT_INCLUDED`(試用結束且沒主機／API 方案)照實告訴用戶,403 `Invalid API key` = key 已被刪／撤銷、請用戶在 app 重新登入(不找別的 key),
  上架／分享／刪除／報告上傳回 403 `KEY_SCOPE` 時請用戶到網站或雲端機做;`0`(沒有 key:自己的 Claude Code / Codex、
  沒登入,或登入了但帳號不含資料):平實講一次「資料在綁卡試用中、或名下有雲端主機／API 方案時才有」
  (不指路、不報價、不催促、同一段對話不重複),並在那則回覆文字最末獨立一行放
  `<blave-card:data-access/>`(外殼換成帶按鈕的卡片;一段對話最多一次;sink 原樣帶著不剝;prompt 明令 agent 不得提到按鈕、卡片或 app 會顯示什麼——實測它會把這件事講給用戶聽、還講錯),做完公開 K 線做得到的部分、不捏造、不去別處找憑證
  (不 SSH、不碰別台機器)。兩條引擎都帶;變數不存在(機隊)回空字串,system prompt 零改變
  (閘門:`tests/check_codex_engine.py`)。api 側要先上線(`/oauth/desktop/token` 回資料 key)。

- 電腦版隔離(只在 `--delivery local`,LocalSink;機隊行為零改變):`setting_sources=[]`、
  `strict_mcp_config`、`--disable-slash-commands`、`CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`。
  電腦版的 agent 跑在用戶自己的 Claude Code 帳號上,CLI 預設會把用戶全域的
  `~/.claude/CLAUDE.md`、`~/.claude.json` 的 MCP、claude.ai 連接器、plugins、skills、自動記憶
  整包載進來——2026-09-19 實際發生:用戶全域 CLAUDE.md 叫它用 MCP SSH 進雲端機,它照做
  (把私鑰寫進 `~/.ssh`、到雲端機上畫圖、回報「發送成功」)。四個開關各管一塊,逐項用
  CLI 2.1.278 的 stream-json init 訊息驗過(MCP 5→0、skills 28→0、memory_paths→None)。

- 電腦版本機模式:`--delivery local`(LocalSink,chunk 邏輯沿用 WebSink、傳輸
  換 stdout JSONL,前綴 @@BLAVE@@);`BLAVE_PROXY_TOKEN` **不存在**時視為本機——
  拔掉 ANTHROPIC_BASE_URL / ANTHROPIC_API_KEY(留著會蓋掉用戶的訂閱登入 → 401,
  2026-09-18 實測)、PATH/HOME/USER 由行程繼承即可(SDK 是 `{**os.environ, **options.env}`),外殼負責帶齊。
  機隊每台都有 token,行為零改變。

- 電腦版 Codex 引擎:`agent_turn.py … --engine codex --codex-bin <絕對路徑>`(新檔
  `codex_engine.py`)。只換「呼叫模型並消化事件流」那一段——跑
  `codex exec --json --ephemeral -s workspace-write`,JSONL 事件翻成同一個 sink 的呼叫;
  prompt、session store、四個 fault code、寫回歷史全部共用。不帶 `--engine` = `claude`,
  那條路徑連 `codex_engine` 都不 import,機隊行為零改變(閘門:
  `tests/check_codex_engine.py`)。`--engine codex` 時 `--model` 只在**明確帶旗標**時才轉成 `codex -m`(見下方 model / effort 那條)。
  多輪脈絡只走我們自己的 session store,不用 `exec resume`(兩個都用會重複餵)。
  三個不加就會靜默壞掉的旗標:`sandbox_workspace_write.network_access=true`(workspace-write
  預設斷網)、`project_doc_max_bytes`(Codex 原生讀 AGENTS.md 但 32 KiB 截斷,我們的是 39 KB)、
  prompt 走 stdin(不進 argv)。頂層 `error` 事件不是終局(Codex 原始碼:重連通知走這條),
  只有 `turn.failed` 才是。

- 電腦版:環境變數 `BLAVE_PYTHON`(外殼帶 venv python 的絕對路徑)有設時,`python_rule()`
  把「這個 workspace 的 python3 就是這個路徑」加進指示——Claude 走 system prompt 檔、Codex 走
  prompt 前綴,同一條規則。起因:Codex 用登入 shell 跑指令,profile 重排 PATH,`python3`
  解析到沒裝套件的那顆(回測報缺 pandas);PATH 前置救不了,環境變數不會被 profile 動。
  沒設(整個機隊)→ 回傳空字串,system prompt 逐字不變(`tests/check_codex_engine.py` §5)。

- 電腦版的 model / effort 選單:新旗標 `--effort <level>`(選填,值域由外殼保證,原樣轉發)。
  Claude → `options.effort`(有帶才設);Codex → `-c model_reasoning_effort=<level>`。Codex 引擎下
  `--model` 現在會生效(`codex exec -m <slug>`),但只認**明確帶的旗標**:`--model` 的 argparse
  預設改為 None、claude 引擎才在 main() 補 `model_prefs.DEFAULT_MODEL`——我們的預設模型名絕不
  流進 `codex -m`。都沒帶時 Claude 的 options 與 codex 的 argv 逐字不變(`tests/check_codex_engine.py`
  §1、§4)。實測備忘(CLI 2.1.239,mock upstream):不帶 `--effort` 時 CLI 本來就送
  `output_config.effort="high"` + `effort-2025-11-24` beta(含 deepseek 模型名);haiku 則完全
  不送 effort,`--effort` 對它是 no-op。
- 資料來源金鑰(BYO Data,命名 `DATA_<SOURCE>_<FIELD>`)不再被當成交易所。成對的
  `DATA_X_API_KEY`+`DATA_X_SECRET_KEY/PASSWORD/PASSPHRASE` 形狀跟已綁場所一模一樣,舊行為是:下次
  綁/換交易所時被當成「另一個場所」整對驅逐,還為一個不存在的場所觸發 HALT。改在
  `command_listener._venue_cred_ids` 一處跳過 `DATA_` 開頭的 id(驅逐掃描、
  `credentials.ui.json`、routing 繼承、排程的 bound 判斷、`lib/venue.py` 的 `_bound_ids` 全部吃這支);
  `_cmd_credentials_remove` 移除 `DATA_*` 不算解除綁定(不 HALT、不動 account.json)——判斷對象是
  去掉 `_API_KEY` 尾碼後的 **id**,跟綁定側同一個口徑(id 恰為 `DATA` 的自訂場所仍是場所,綁/解一致);
  `portfolio_reporter.venues()` 與 `account_reader._venues()` 不回報/不讀 `data_x`。**必須早於任何 `DATA_` 金鑰落到機器**(出貨順序
  runtime → api → lib → shell/web)。這一版只有「認得並跳過」,沒有 `data_credentials` 指令。
  `credentials` 指令的 payload 裡出現 `DATA_` 開頭的 id 直接拒收(ValueError,`.env` 不動):這種 id
  對所有場所判斷都隱形,網頁自訂交易所名稱被 slug 成 `DATA_MARKET` 時會綁了卻不驅逐、不進 manifest、
  不排程,全部靜默——改成大聲失敗。**機隊上既有的 `DATA_*` 自訂場所不受這道閘保護,發版前仍要查一次。**
  閘門:`tests/check_data_cred_skip.py`。

## 1.1.82 — 2026-09-18

- 環境變數 `BLAVECLAW_HOME` 更名為 `BLAVE_AGENT_HOME`。`agent_turn` / `telegram_pairing`
  改成讀新名優先、舊名次之;`agent_turn` 送進每個 turn 的環境**兩個名字都注入**——機器上的
  `lib/notify.py` 走半手動更新通道,可能還是只讀舊名的版本,雙寫才不會在通道落差期間
  無聲停掉 Telegram 通知。舊名的讀取端**移除條件**:機隊回報的 `config_version`(Redis `agent:config_version:{uid}`)全部 ≥ 帶著新版 `lib/notify.py` 的那個 workspace VERSION——條件寫在這裡,不住在任何 agent 的記憶裡。

## 1.1.81 — 2026-09-18

- `command_listener` 自己把所在目錄(`current/`)加進 `sys.path`,再 import sibling。修的是
  **聊天貼 key 綁交易所**:`lib/venue.py` 用 `spec_from_file_location` 從 agent turn 載這支,
  而 turn 的 PYTHONPATH 只有 workspace、importlib 不會把被載檔案的目錄放進 `sys.path`——
  1.1.68 加了模組層 `import turn_slots` 之後,全機隊的 chat-bind 從 2026-09-11 起必定
  ImportError(web 自動下單頁不受影響,那條走 bridge 自己的行程)。`append` 不是 `insert(0)`:
  workspace 的同名模組仍該贏。閘門在 api `tests/check_command_listener_standalone.py`。

- 註解裡的 `blaveclaw-config` 改為 `blave-agent`(repo 改名),無邏輯變動。
  已發版的版本段落**維持舊名不動**——那是當時的事實。

## 1.1.80 — 2026-09-18

- `strategy_reporter` reports INCREMENTALLY: `POST /openclaw/agent/strategies/one` per
  strategy whose files changed, then `POST /openclaw/agent/strategies/manifest` to close the
  round, which answers `missing` (what the api does not hold at the marker we quoted) — those
  are re-sent with their images forced, then the manifest goes again. Replaces the
  whole-inventory POST, which at 20 strategies was a 52MB body every two minutes and froze
  uid=32321's cache for a day when it crossed the api's ceiling. **The api must be deployed
  first**: there is no fallback to the old body, so a machine shipped ahead of it POSTs to a 404.
  - `strategy_marker()` is what a strategy is offered under: status + stats/scan/wf mtimes +
    the image signature + a content hash of code/display_name/description/versions. The image
    signature is in it because images travel out of band; the content hash is in it because an
    agent can edit a strategy without re-running its backtest (and a Type B never backtests),
    which no output mtime would ever show. `signature()` is untouched — its "live strategies
    are tracked by existence only" exemption belongs to the mid-turn push and must not leak here.
  - `strategy_marker()` returns a HASH of its columns, not the columns themselves: the image
    signature carries agent-written filenames, and eight descriptive ones measured 522 chars —
    past the api's field limit, which used to mean that strategy never reported again.
  - `state/strategy_report_acked.json` records what the api acknowledged, written only after a
    2xx. `web_bridge`'s turn-end sync sends but does not write it (two processes, no lock); the
    timer re-sends those once within two minutes.
  - The inline-base64 image fallback is now budgeted (`_IMG_B64_FALLBACK_BUDGET`, 3MB per
    strategy) so a body can never exceed what the api will accept; an image left out is not
    recorded as delivered, so the next tick retries it.
  - `/one`'s answer carries `dropped_images`: the api took the strategy but could not keep N of
    the images we inlined. The reporter then records NO signature for that strategy, so the next
    tick re-attaches and re-uploads them instead of believing they are delivered.
  - A strategy the api permanently refuses, and a 429, no longer take the round down: the
    manifest still goes out, because that is what refreshes every object's cache TTL.
  - The `predates gzip` uncompressed-retry branch is gone (the fleet is long past it).
  - `main()` runs `sync_versions()` / `sync_charts()` even when the report failed — they are
    separate channels, and skipping them is how uid=32321 also lost three chart chunks. The
    exit code still reports the failure.

## 1.1.79 — 2026-09-16

- Scheduled reports now run on the USER's wall clock, not the machine's (contract
  `.claude/docs/report-schedules.md` §2b/§3). `job.json`'s `schedule.cron` is evaluated in
  `schedule.tz` (IANA, the user's zone), so the cron holds exactly the time the user said and
  nothing converts anything: `report_runner.cron_next(expr, now, tz)` starts and returns through
  `zoneinfo` (DST is its problem, not ours), and `load_job` validates `schedule.tz` — absent is
  an old registration, machine local, NOT a broken file. Why: machines are UTC and Ubuntu's cron
  has no per-user zone (`man 5 crontab` LIMITATIONS: `TZ` in a crontab reaches the command's
  environment, not the schedule), so the conversion could only be the agent's — and it didn't do
  it: a user's 「11:30」 was written as UTC and fired at 19:30 Taipei.
- The trigger moved in-process: `command_listener._fire_due_reports()` runs on the scheduler
  thread (every 60s) and `Popen(report_runner.py <id>)` when a job comes due. Nothing installs a
  report schedule in crontab / schtasks any more (`_sync_report_crons`,
  `_sync_report_tasks_windows` and `report_runner.cron_to_schtasks` are gone), and
  `_sweep_legacy_report_schedules()` removes the old `# blave-report:` lines and
  `blave-web-report-*` tasks on upgrade — without it every job would fire twice, once per path.
  It runs at every runtime start and is idempotent (no marker file to look for: a machine with
  no stale lines reads its crontab and writes nothing).
  A missed slot is not made up and the slot memory stays in memory. Side effect: Windows has no
  cron subset to work around any more, `30 8 * * 1-5` is one job on both platforms.
- New command `tz_set` (`{"tz": <IANA>, "if_unset"?: bool}`) → `state/timezone`; the web sends the
  browser's zone on workspace load, and `if_unset` keeps an existing setting (a trip abroad or one
  page load on a borrowed laptop must not shift every registered schedule). One reader,
  `strategy_reporter.read_timezone()` (path + parse live next to `reply_lang`'s).
- The agent's own turns now run with `TZ` set to that zone (`agent_turn`'s `turn_env`), so 「現在
  幾點」 and every log timestamp it reads are the user's time — until now it read the machine's UTC
  and answered 10:26 when the user's clock said 18:26. Not set = no `TZ`, machine time as before.
  Strategy subprocesses deliberately do NOT get it (`_strategy_subprocess_env()`'s Windows denylist
  now drops `TZ` too, the Linux allowlist never had it): a strategy must read the same clock whether
  the scheduler or the agent started it.

## 1.1.78 — 2026-09-15

- agent_turn: the per-turn red-line anchor adds "stopping one strategy / closing one coin on
  the user's explicit request is allowed, via manager/stop_strategy.py and
  manager/close_symbol.py" — only when the workspace has `manager/stop_strategy.py`
  (blaveclaw-config 2026-09-15-b), same existence gate as `_cmd_close_all`'s flatten.py.
  Why: uid 30979 asked to close and stop one strategy; the anchor only said HALT was
  allowed, so deepseek spent 24 minutes deciding whether it could, then hand-wrote a close
  script with a generic-key fallback and left the registry entries behind.

## 1.1.77 — 2026-09-14

- agent_turn: every `strategies` chunk it pushes (after a tool result, and pre-done) now
  carries `touched`: the sorted strategy names this turn's own tools touched, so the web can
  attribute a new strategy to the conversation that made it instead of "whichever sid chunk
  carried the name first" (uid=1, two parallel turns: A's chunk carried B's new DOGE strategy
  4.7s before B's own did, so it was claimed by A and neither side opened it). Names come from
  `ToolUseBlock.input` — Write/Edit `file_path`, Bash `command` — as any `strategies/<seg>`
  (absolute and Windows `\` paths too; `<seg>.py` → `<seg>`; `TEMPLATE*`, `__pycache__`,
  dot-names, and segments with `$`/glob characters are skipped). Subagent tools don't count.
  Read/Glob/Grep don't count. Always present on these chunks (`[]` = touched nothing), so its
  presence also marks a runtime that sends it. `live_chunk(strategies, touched=None)` adds the
  field before the size-budget loop; web_bridge's turn-end / watcher / command pushes don't
  send it. Checks: `tests/check_agent_turn_strategies_push.py` case 8,
  `tests/check_web_bridge_turn_end_newborn.py`.
  KNOWN GAPS (miss an open, never open the wrong one): a path built from a shell variable
  (`strategies/$NAME`), `cp -r` / `mv` of a whole folder into `strategies/` without naming the
  strategy dir, a script that generates the file name itself, and a strategy whose
  `STRATEGY_NAME` differs from its directory / file name (touched holds the path segment,
  the list holds `STRATEGY_NAME`). Over-capture is by design: `python3 strategies/X/...` counts
  as touching X.

## 1.1.76 — 2026-09-14

- FIX (1.1.75): the pre-done chunk auto-opened a just-created strategy, then web_bridge's
  turn-end push (no `session_id`) ~1s later still hid it as a newborn, so the sidebar redraw
  dropped the selection until the watcher pushed it back (uid=1: open 415.4s, done 415.9s,
  hidden 417.1s, back 439s). `sync_strategies` / `_sync_strategies_locked` gain
  `include_newborn`; only the turn-end call in `_worker` passes True. Watcher and command
  syncs keep hiding newborns (a file can be mid-write at those moments).
  The turn-end `since` dedup now only yields to a sync that also included newborns
  (`_last_full_sync_started`): the watcher can fire between `_running.pop` and the turn-end
  call (during `sync_portfolio`), and letting that newborn-hiding sync stand in for the
  turn-end one would bring the bug straight back. The watcher's own fingerprint does fire
  once for the name afterwards (the turn-end scan puts it in `_seen_names`, so the next
  `signature()` includes it) — one redundant push that already carries the file.
  SIDE EFFECT: web_bridge's `_seen_names` is process-wide, so with two turns in parallel,
  A's turn-end scan can surface a draft B is still writing a few seconds early, and it then
  stays listed. That push has no `session_id`, so nothing auto-opens; cosmetic only.
  Check: `tests/check_web_bridge_turn_end_newborn.py`.

## 1.1.75 — 2026-09-14

- FIX (1.1.74): a strategy the agent created and kept touching until the turn ended (no
  backtest) still never reached the pre-done `strategies` chunk. `_scan_sources` hides a
  "newborn" (no stats.json, source mtime < 15s), and `signature()` shares that filter, so the
  pre-done compare saw no change and pushed nothing; the first push to carry the name was the
  watcher's, without `session_id` (uid=1: done at 104s, name first seen at 126s).
  `signature` / `scan` / `_scan_sources` gain `include_newborn=False`; only agent_turn's
  pre-done push passes True (the turn is over, nothing is still writing the file). Pushes
  after each tool result, web_bridge's turn-end push and the watcher keep hiding newborns.
  Check: `tests/check_agent_turn_strategies_push.py` case 7.

## 1.1.74 — 2026-09-14

- agent_turn: the mid-turn `strategies` chunk (carries `session_id`) now goes out after each
  tool RESULT instead of at the tool request, plus once more right before `done` on any web
  turn that used a tool (skipped when interrupted). Before, a strategy created by the turn's
  last tool never appeared in a chunk with `session_id` — only in web_bridge's turn-end push,
  which has no `session_id` and lands after `done`. web_bridge's turn-end / watcher /
  command pushes stay without `session_id`: the turn-end `since` dedup lets one scan stand in
  for two sessions that finished back to back, so it cannot be attributed to either.
  Check: `tests/check_agent_turn_strategies_push.py`.
  DEPLOY GATE: deploy the web build that reads `session_id` on `strategies` chunks
  (workspace auto-open per conversation) once the fleet has picked up this runtime. During
  the few minutes an updater downgrade can put a machine back on an older runtime, a turn's
  last-tool strategy simply does not auto-open; the older push-at-tool-request timing also
  brings back its higher odds of another conversation claiming a new name first.

## 1.1.73 — 2026-09-14

- portfolio_reporter: payload gains `account_guard` `{venue, account_id_seeded, account_id_supported,
  last_read_error, last_read_at, pending}` from `state/venue_account.json` + `state/account_id_read.json`
  (blaveclaw-config reconciler), so a fail-soft account-id read is visible without SSH. Never
  the id. `null` on a workspace whose reconciler predates the guard.

## 1.1.72 — 2026-09-12

- REGRESSION FIX (1.1.70): no Linux machine could link or pair Telegram since 1.1.70.
  1.1.70 wrote `config/telegram.json` as tmp + `os.replace` inside `config/`, but
  provision.sh makes `config/` `root:root 755` (only `telegram.json` itself is
  `blaveagent 600`), so the pairing poller and the bridge's auto-pair (both run as
  blaveagent) died with `PermissionError` creating the tmp: the token never landed and
  the first message never paired. Windows was unaffected (it already wrote in place).
  Now `write_json_600` rewrites the file in place on every platform, as before 1.1.70:
  POSIX opens it without `O_TRUNC`, takes an exclusive `flock`, truncates, writes and
  re-applies 0600, so the three writers (poller, `reset()`, bridge auto-pair) can't
  interleave into a file that stays corrupt. No directory permissions change. Readers
  take no lock; the empty / half-written file a read can land on mid-write is handled
  by `read_config` (1.1.71: one re-read, then "mid-write" = skip the round), with the
  same accepted residual risk the 1.1.71 entry describes, now on Linux too.

## 1.1.71 — 2026-09-12

- REGRESSION FIX (1.1.70): a machine that never linked Telegram could not link at all.
  provision / first-boot pre-create `config/telegram.json` as a 0-byte file; 1.1.70's
  "unparsable = mid-write, skip this round" took it for a torn write, so the pairing
  poller never asked the backend for the token (journal: `telegram.json unreadable
  (mid-write?)` every 15s). Now one reader for poller and bridge
  (`telegram_pairing.read_config`): empty / whitespace-only = unpaired `{}`; empty or
  unparsable gets one re-read after 0.3s first — on Windows the file is rewritten in
  place, and that instant's 0 bytes taken as `{}` would re-deliver the token and wipe
  the pairing (the hole 1.1.70 closed). Still unparsable after the re-read = mid-write
  only if written in the last 10s (skip the round / bridge keeps its last good copy);
  older = corrupt, treated as unpaired and rewritten, so it can never block linking.
  Read as `utf-8-sig` (a BOM no longer makes the file unparsable).
  What actually stops a Windows mid-write read is the 0.3s re-read; the "written in
  the last 10s" test is only a second guard, not the main defence (NTFS may update
  last-write only when the writer closes the file, so a torn file's mtime can look
  old). Both reads landing inside a write is an accepted residual risk.
  A paired machine whose `telegram.json` is really corrupt (not written for a while) is
  now read as `{}` by both poller and bridge: the poller rewrites the token without
  `allowed_chat_id` and the user sends one message to pair again — a deliberate
  self-heal, better than 1.1.70 skipping forever.

## 1.1.70 — 2026-09-11

- Telegram unlink / re-link from the web (spec `workspace-connect-settings` §1). The
  api's `/telegram/config` now also returns `pair_gen` (changes on every web link /
  unlink). telegram_pairing converges `telegram.json` on token + `pair_gen`: every tick
  while unpaired (as before), every 5 min while paired (`state/tg_pair_checked`; a
  machine stopped longer than that checks on its first tick after boot, so a change made
  while it was off lands on its own). A backend without `pair_gen` never unpairs — only
  a token difference does. Instant path: new command `telegram_reset {gen}`
  (platform-queued by the api's POST/DELETE, not web-sendable) → same apply. Apply =
  clear lib/notify's compat files itself (allowFrom removed, `openclaw.json` botToken
  dropped — `control/sync_notify_compat.py` only ever writes them and has no release
  channel), drop `state/tg_offset` unless it is keyed to the same bot (a same-bot offset
  holds handled-but-unconfirmed updates; deleting it replays them), write
  `telegram.json` = `{bot_token?, pair_gen}`
  without `allowed_chat_id`. `telegram.json` writes are now tmp+replace (three writers).
- telegram_bridge: pairing identity = (bot id, `pair_gen`); a change resets offset and
  the backlog drain without a restart, so the same token pasted back re-pairs to
  whichever account messages first. `state/tg_offset` is now `{"bot", "offset"}`
  (bare int still read). Config is re-read before each update; a pairing that changed
  mid-batch drops the rest of the batch unconfirmed and never writes the old pairing
  back. A portfolio report is pushed right after auto-pair (pending → linked on the web
  without waiting for the 2-minute timer).
- Audit hardening of the above: (a) the pre-pair backlog drain drops everything sent
  before `pair_at` (api time of the web link/unlink, now also in `/telegram/config` and
  `telegram.json`; 5s clock slack) — re-linking the same bot to switch accounts let the
  old account's recent message (inside the 2-minute grace) or the interrupted batch win
  the new pairing; without `pair_at` the 2-minute grace stays. (b) The poller unpairs on
  a null token only when the backend also states a `pair_gen` — an old api, or a row
  caught mid-resume behind a cached auth, answers null for a paired machine. (c)
  `os.replace` of `telegram.json` / `tg_offset` retries PermissionError (Windows: loses
  to a process holding the file open); an offset save that still fails is logged, not
  fatal to the bridge.
- Second audit: `telegram.json` is rewritten in place on Windows (a replaced file would
  lose provision.ps1's explicit Administrators/SYSTEM ACL); converge records a new
  `pair_gen` even with no token on either side (else the web's pending_apply never
  clears) and replaces a token only when the backend states a generation; the bridge
  re-reads `telegram.json` right before an auto-pair write; the reporter reads
  `tg_pair_gen` before the chat ids; `reporter_notices.json` uses a unique temp name
  (the timer, web_bridge and telegram_bridge can build a report at once).
- Final audit: an unparsable `telegram.json` (Windows: read mid in-place write) makes
  the poller skip the round and the bridge keep its last good config — read as `{}` it
  re-delivered the token, wiped the pairing and let the next sender pair.
  `telegram.json` temp files are unique per write and removed on failure (they hold the
  token); a failed bridge write is logged, not fatal. A reset whose token fetch fails
  keeps the current bot's offset.
- portfolio_reporter: payload carries `tg_pair_gen` (the generation actually applied);
  the api drives the web's `pending_apply` off it and, once it has a generation for the
  machine, accepts `tg_chat_ids` only from a report carrying it.
- agent_turn: a turn that ends with no reply text and was not interrupted (DeepSeek
  cutting the stream after thinking — uid=1, 2026-09-11) is resumed once in the same
  turn slot: new CLI session, original prompt + continuation anchor + first attempt's
  tool receipts, remaining budget/steps, Bash timeouts cut to the wall time left (no
  resume under 300s). Still empty → the last narration is the reply if there was any,
  else the existing fault (`partial` / `not_started`).
- The agent turn env and report_runner's `run.py` env get `PYTHONPATH=<workspace>`
  (prepended to any existing value), so `tmp/x.py` and `report_jobs/<id>/run.py` import
  `lib` without their own `sys.path.insert`.
- report_uploader: a successful upload of an id deletes `reports/failed/<id>.json` and
  its `.files/` sidecar (the `upload_errors.log` line stays).
- report_runner: a `report_jobs/<id>/` with no `job.json` is a draft (sample run before
  the user confirms) — not listed, not installed; a `job.json` that exists but is broken
  is still reported as an error.

## 1.1.69 — 2026-09-11

- agent_turn: the backtest-chain libs (`lib/runner.py`, `param_scan.py`,
  `walk_forward.py`, `validation.py`, `analysis.py`) and `control/` are
  deny-listed for the edit tools (`PROTECTED_EDIT_RULES`; holds in
  bypassPermissions; live test on CLI 2.1.268: Edit, Write, Bash `>>`, `sed -i`
  and `cp` onto a listed file all denied — a script opening the file itself is
  not covered, AGENTS.md carries the rule for that). The rest of
  lib/ stays writable: user-built exchange helpers live there and the update
  flow merges it. A real machine's agent extended `lib/walk_forward.py` with an
  `anchored` option on request — the web then rendered that run as rolling.

## 1.1.68 — 2026-09-11

- 回覆語言設定改三態:自動(預設;檔不存在或空)/ 七碼 / 自訂文字(`state/reply_lang` 存
  `custom:<text>`;清洗只在 `strategy_reporter.parse_reply_lang_custom` 一份,讀檔與 listener 共用:
  各種空白(含換行與 U+2028 等行分隔、NBSP/全形/tab)換一般空白並壓縮、不切行(切行會把 `Ko<U+2028>rean`
  存成錯但有效的 `Ko`)、刪控制與零寬/雙向字元、`]` `"` 換全形、含 `<` `>`
  或鷹架標記開頭視為無效、清洗後 >40 字視為無效、剛好是七碼(不分大小寫)正規化成該碼;讀取改
  `read_reply_lang_setting()` → `(代碼, 自訂文字)`,`read_reply_lang()` 刪除)。手寫檔行為變化:讀檔只取
  `readline` 那一行(`zh\nextra` 現在認 zh、開頭空行 = 自動;該行解碼後 >512 字 = 自動、不截斷;手寫的
  `ZH` 與 `custom:ZH` 一樣正規化成 zh),讀不動的警告
  每個 process 只印一次;開頭是 `FF FE` / `FE FF` 的檔用 UTF-16 解(PowerShell 5.1 的 `>` 重導),
  `_PREFS_HOWTO` 要求用 UTF-8 寫這個檔。
  `reply_lang_set` args 加 `custom`(非空時 `lang` 必須是 `""`,api 與機器各驗一次;api 另在該用戶
  `can_reply_lang_custom` 旗標缺席時以 `reply_lang_custom unsupported` 400 擋掉非空 custom——1.1.67 的
  listener 只讀 `lang`,收到會刪掉現有設定),ack 回
  `{"lang", "custom"}`;兩者皆空 = 刪檔 = 自動。reporter payload 加 `reply_lang_custom`(欄位在 =
  api 的 `can_reply_lang_custom` 旗標,前端據此顯示「其他」)。自訂語言的尾端錨把文字用引號包住當資料
  (「Reply ENTIRELY in the language the user specified: "<text>"」),suggest 版同 es/pt/vi/ja 把部署
  建議句釘成英文;兜底錯誤句退英文。`_PREFS_HOWTO` 改成:七種寫代碼、七種以外寫 `custom:<語言名稱>`、
  「跟著我打的語言回」= 清空檔案(web 不再自動 seed,清了不會被寫回)。既有機器已 seed 的值不動。
  檢查:`tests/check_agent_reply_lang.py`。

- 工作頁多對話＋並行回合(`.claude/mockups/chat-sessions/spec-c.md` §3.4;api 端 `openclaw/webchat.py`
  同 commit、**先部署**——反過來機器會對舊 api 回報 `turn_state` 被當一般 chunk 轉發,無害但沒有狀態)。
  `web_bridge` 派工改寫:poll 迴圈只收件,訊息依 `session_id` 進各自的本地 FIFO(`state/web_queue.json`
  落盤、tmp+replace)、**進佇列即 ack**(舊的「開工即 ack」在本地排隊 >60s 會被 api 的租約重送、跑兩次);
  dispatcher thread 在有名額時開跑最早等候的 session,同 session 嚴格序列、跨 session 並行,開不了跑的回報
  `turn_state: queued`(每分鐘重報續命)、開跑 `running`、結束 `done`;inbox 新的 `interrupt` 控制訊息把還沒
  開跑的訊息撤回並回報 `cancelled`(在跑的照舊由 /report 夾帶的旗標中斷)。`on_term` 對每條進行中的回合各發
  一次 `report_turn_aborted`,排隊中的留在磁碟、重啟後照序恢復並各重報一次 `queued`。`_current_session`
  換成 `_running` 登記表;變化偵測 thread 改看「任一回合進行中」;turn-end 的 `sync_portfolio` /
  `sync_strategies` 多一個 `since`,回合結束後已有一次 sync 起跑就略過(portfolio 補上同款鎖)。心跳只由
  poll 迴圈 touch(迴圈不再被回合擋住)。
- 新 `turn_slots.py`:跨行程名額=`state/turn_slots/slot-N` 的 O_EXCL 檔(90s 沒動視為死人留下、可回收;不用
  pid——Windows 的 `os.kill(pid, 0)` 會殺掉行程)。保鮮由獨立的 `keep_fresh` thread 每 4 秒 touch:web 是
  「`_running` 登記著的每個名額」,TG 是這一輪的名額到 `subprocess.run` 結束——不跟回合迴圈或 typing 綁在一起,
  因為那些會卡在 timeout 管不到的 DNS 解析、`proc.kill()/wait()` 上,卡超過 90 秒名額就會被別人回收。上限讀 `state/turn_limits.json`
  (`command_listener` 從 command poll 回應的 `turn_limits` 落檔,api `agent_command.turn_limits`:方案
  vCPU 數=上限,Starter 2／Premium 4／Max 8、Windows Starter 2,試用固定 1;檔案不存在=2)。開跑前另看
  `MemAvailable`(`portfolio_reporter._memory`)<1GB:**已有回合在跑**才擋、維持排隊,零回合一律放行一條
  (否則機器會永遠不回話)。`telegram_bridge` 佔同一組名額:spawn 前 `_wait_for_slot`,typing pinger 順便
  touch 名額檔,TG 等名額時沒有提示。**Windows 未實測**:名額檔的 O_EXCL／utime／90s 回收與
  `GlobalMemoryStatusEx` 那條路只在 Linux（本機 macOS 檢查）跑過,Windows Starter 的上限 2 也是外推。
- `model_prefs`:`set` 同時寫 `_last`,沒有自己偏好的 session 沿用它——新對話不再退回預設模型。
- `session_store._conn`:`timeout=30` + `PRAGMA journal_mode=WAL`,多個 `agent_turn` 同時寫同一個檔。
- 收件依 `message_id` 去重(最近 200 個＋佇列中＋進行中的一律算已收,重啟時從磁碟佇列重建):ack 沒送達、或
  落盤後 ack 前被殺,api 會在 60s 租約到期後重送,不去重就同一句跑兩遍。`on_term` 不拿 `_lock`(signal
  handler 在主線程,主線程可能正持鎖寫佇列,不可重入鎖會卡到 systemd SIGKILL、一則通知都沒發)。回合結束時先
  回報 `done`(／`queued`)才離開 `_running`,dispatcher 不會夾在中間開跑同 session 下一則、讓舊的 `done`
  蓋掉新的 `running`。
- **已知限制(接受不修)**:① 兩個 bridge 同時回收同一個過期名額檔時,上限可能暫時多 1。② bridge 停機超過
  180 秒期間用戶刪了某條對話,bridge 回來仍會跑那條排隊中的訊息(回覆寫不進已刪的對話)。③ `KillMode=process`
  讓 bridge 重啟後 `agent_turn` 孤兒繼續跑到完,它的名額檔 90 秒沒人 touch 就被回收——這段期間上限短暫超額,
  同一個 session 也可能跟孤兒並跑。④ TG 可能一直等不到名額:`telegram_bridge._wait_for_slot` 每 3 秒搶一次,
  web dispatcher 每 5 秒派工、有新訊息或回合結束時立刻派,web 佇列一直有料時 TG 會持續輸掉搶位,用戶只看到
  typing。上限 1 的試用戶最明顯。⑤ 回合結束時 `turn_state: done` 是在 session 還留在 `_running` 時送出的網路
  POST(刻意:避免下一則的 `running` 夾進 `done` 與 `queued` 之間);這個 POST 卡在 DNS 解析(urlopen 的
  timeout 管不到)時,同一條對話的下一則要等它回來才會開跑,其他對話不受影響。
- 檢查:`tests/check_web_dispatch.py`(派工序列／並行／上限／記憶體門檻／落盤與 ack 時機／message_id 去重／
  interrupt 撤回／on_term 逐條通知與持鎖不卡／done 先於離開 `_running`／model_prefs 回退／WAL)、
  `tests/check_webchat_sessions.py`(api 端 per-session 分流、遷移與並發遷移、空殼清理)。

## 1.1.67 — 2026-09-10

- 回覆語言設定:機器上存 `state/reply_lang`(單行語系代碼 zh/cn/en/es/pt/vi/ja,= web `<lang>`;
  白名單、路徑、讀取函式只在 `strategy_reporter` 一份)。`command_listener` 新指令 `reply_lang_set`
  `{"lang", "if_unset"?}`:白名單再驗、原子寫,ack 回 `{"lang": 實際值}`;`if_unset: true`(web 自動
  帶入才送)已有有效設定就不寫、回現有值,免得最多舊 2 分鐘的回報讓介面語言蓋掉 agent 剛寫的值。
  reporter payload 一律帶 `reply_lang`(未設定 `""`,欄位在不在 = api 的 `can_reply_lang` 旗標)。
  讀檔用 `utf-8-sig`(Windows 上 PowerShell 寫的 BOM 不會被靜默當成沒設定)。
- 語言錨優先序改在 code 算:設定 > web 回合的 `ui_lang`(`web_bridge` 白名單後接成 `--ui-lang`)>
  既有 `_is_zh` 啟發式,仍是訊息尾端那一條;有設定就一律照設定、沒有逐則例外。七個語言各有指名的
  尾端錨(繁/簡分開、互禁),`<suggest>` 版涵蓋建議句;`_STYLE_RULES` 的語言條改成「以尾端語言指示為準」;
  兜底錯誤句跟著解析出的語言(cn 有簡體版 `FAULT_TEXT_CN`,es/pt/vi/ja 退英文)。無設定、無 `ui_lang`
  (Telegram 未設定、舊 web)時錨與改版前逐字相同。根因=按鈕代送的中文指令夾英文識別字被判成英文
  (32321「用繁體中文回答」仍回英文)。
- agent 只能在七個代碼間切換這個設定、不准刪檔「取消」(刪檔 = 沒設定,web 下次開頁會自動帶回介面語言);
  「跟著我打的語言回」答不支援並指向設定面板。語言偏好一律寫 `state/reply_lang`,不進 preferences.md。
- 導航判定:`_NAV_ASK_RE`／`_NAV_TOPIC_RE` 與導航句開頭補簡體字形(带我看、怎么、模拟盘、绑定…);
  es/pt/vi/ja 的 `<suggest>` 錨把部署類建議句釘成英文「Show me how to …」,點下去照樣注入
  portfolio-steps.md(否則 UI 標籤又會亂編,29026)。

## 1.1.66 — 2026-09-10

- 樣本外驗證(walk-forward)機器端回報:`_read_wf` 讀 `strategies/<name>/wf.json`、`scan()` 每支策略
  附 `wf`(同 `scan` 的 fail-soft 契約:讀不到就不帶這個 key,形狀驗證是 api 的事)。`signature()`
  多一欄 `_wf_marker`(mtime+size)——wf.json 跟 scan.json 一樣只由顯式驗證寫入、不是每根 K 棒都寫,
  所以沒有 `_stats_marker` 那種 live/deployed 豁免,指紋一動就是使用者真的要了什麼。檔案由
  blaveclaw-config `lib/walk_forward.py` 產出;api 端 `_clean_wf` 全有或全無地驗證。

## 1.1.65 — 2026-09-10

- 策略名閘門 `_CHART_NAME_RE` 由 64 字放寬到 128(canon §9b)。機隊上已經有 65 與 69 字的策略,
  它們的權益圖從來沒上傳成功過、也不會有版本——64 這個數字是抄 `command_listener` 的,不是 S3 的限制。
  api 端 `agent_chart_data`／`agent_strategy_versions` 與 web `strategy_versions.js` 同批放寬,四處必須一致,
  否則摘要清單會列出一堆 blob 永遠 404 的版本。`command_listener` 的 delete_strategy 仍是 64(另案)。

## 1.1.64 — 2026-09-10

- 策略版本(canon `.claude/docs/strategy-versions.md`,第 2 步機器端):`strategy_reporter`
  多兩件事——① `scan()` 每支策略附 `versions`(`counter`/`current`/`items`/`drift`),來源是
  `strategies/<name>/versions/index.json` 加 `drift.json` 存在與否,只帶摘要(每支 ≤20 筆、
  每筆約 200 bytes),不帶碼也不帶曲線,否則 16MB 的 strategies cache 會被 20 份策略碼撐爆;
  ② 新增 `sync_versions()`,把還沒送過的 `v<N>.json` gzip PUT 到
  `/openclaw/agent/version/<strategy>/<n>`,版本 immutable 所以每個號碼一輩子只送一次,進度記在
  `state/strategy_version_sync.json`。排在 `sync_charts` 之前(預算 10 秒):
  `TimeoutStartSec=120` 已被圖片 30＋圖表 45＋report 15 吃掉大半,排後面會被餓死。api 端點還沒
  部署時的 404 不是失敗——靜音退避一小時,不洗 log 也不每 2 分鐘空打;409 當成已存在;永久性
  4xx 與過大的 blob 記成已送,免得每輪重試同一份送不出去的東西。機器端**不送 DELETE**(canon §8,
  清理由 api 在 PUT 時掃)。`_chart_request` 多一個 `timeout` 參數、chart 的 state 讀寫抽成
  `_load_state_file`/`_save_state_file` 給兩條通道共用。檢查:機器端產出那半在
  `blaveclaw-config/tests/check_strategy_versions.py`＋既有 `tests/check_agent_chart_sync.py`。

- Agent 常駐規則的 web 讀寫(`state/preferences.md`,原本只有聊天寫入路徑、web 零可見度):
  `strategy_reporter.report_cache()` 的 payload 多一個 `preferences`(原文字串;沒有那個檔
  就空字串,讀不動則整欄省略——欄位在不在就是 api 端的能力旗標,塞 "" 會讓 web 顯示成
  0 條規則、使用者一存就蓋掉還有內容的檔)。`command_listener` 新增 `preferences_set`
  指令:args 是 `{"rules": [str, ...]}` 結構而非整份 markdown,機器端再驗一次(必須
  list、每條是單行非空字串,條數與長度只有傳輸健全性的天花板 100 條 / 1000 字——介面講的
  10 條 × 150 字**刻意不在後端執法**:整檔 replace 之下擋掉第 11 條,等於 agent 自己寫超過
  之後使用者連刪都刪不掉,而「先刪掉幾條」正是超限態唯一的復原路徑)、剝掉 `<<<` 與
  `session_store.SCAFFOLD_RE` 命中的行
  (同 `agent_turn.preferences_rule()` 讀時那道防線,寫時先擋),組 `- ` 行後以
  tmp+`os.replace` 原子換檔(`agent_turn` 每輪整份讀它,不能讀到半份),ack 的 `result`
  回真正落檔的 `{"rules": [...]}` 讓 web 秒級收 spinner。並發不加鎖:agent 也會改這個檔,
  last-write-wins。`agent_turn._PREFS_HOWTO` 補一句「這個檔網頁也會編輯、只准寫條列行」
  ——否則 agent 寫的標題行會被使用者的下一次存檔洗掉,兩邊互刪。回報後的推送沿用既有
  `on_applied → sync_strategies` 那條路,沒有新增 spawn。檢查:`tests/check_agent_rules.py`。
  **已知行為(接受不修,留紀錄免得下一個人當 bug 查)**:Windows 上 `os.replace` 在目標檔
  正被另一個 process 開著讀的瞬間會丟 `PermissionError`,而 `agent_turn.preferences_rule()`
  每輪都會 open 這個檔幾毫秒——所以 Windows 機上存規則有極低機率撞上這個窗。後果止於
  handler raise → ack 回 error → 面板顯示「沒有存到」,使用者再按一次就好;檔案本身完好
  (原子換檔沒發生 = 舊版原封不動),不會半份、不會遺失。要修就得在這裡加重試迴圈,
  為一個可重試、使用者看得見的失敗加一段只在 Windows 生效的迴圈,不划算。

- 事件通道(通知收斂案第①步,canon `.claude/docs/notifications.md`):新增 `events.py`
  ——機器側 P1／P2 事件 append 到 `state/events.jsonl`(id=epoch 微秒、保證比檔案最後
  一筆大,`ts` epoch 秒,`type`＋`payload`),`portfolio_reporter` 每 2 分鐘把水位線以上
  的帶在既有 payload 送上去,平台回應的 `acked_through` 寫回 `state/events.acked`、
  水位線以下輪替檔案。寫入端只 append 永不改檔,輪替只有 reporter 做(config 側
  dual-write 照同一條規則)。payload 另外加 `resources`(disk_pct／記憶體三數字／
  gateway,Windows 走 `nssm status` 與 GlobalMemoryStatusEx)與 `tg_chat_ids`(配對的
  chat id):平台每小時 SSH 進機器的部署巡檢同批退役,那兩件事只剩這條路上來——
  `tg_chat_ids` 是 fan-out router 判斷「有沒有配對 TG」的依據,漏掉的話通知會安靜地
  停止送達。檢查:`tests/check_events_channel.py`。

## 1.1.63 — 2026-09-10

- `_stop_reconciler()`(解綁前「daemon 真的停了嗎」那道確認)的判定全部改看 exit code,
  不再比對 tmux 的 stderr 文字,順序也倒過來:先問 systemd(`systemctl is-active`,
  命中 running-set 才 `sudo -n systemctl stop`),tmux 降為 legacy fallback、但在
  systemd 乾淨停掉之後仍然照查(機隊 tmux→systemd 遷移未完,daemon 可能在任一邊),
  改用 `tmux has-session` 的 rc:rc≠0 就是沒有 session——沒 server 與沒那個 session
  結論相同,所以訊息內容無關緊要。舊版在「機器上根本沒有 tmux server」時**必然**誤判成
  「還在跑」:tmux 3.2a 印的是 `error connecting to /tmp/tmux-0/default (No such file
  or directory)`,舊碼比對的 `find session` / `no server` / `failed to connect` 一個都
  不含——而那正是 blave-agent 機的常態(daemon 走 systemd,平常根本不開 tmux)。實測
  後果:uid 29026 於 2026-09-09 09:37 從 web 解綁 bybit,`_stop_reconciler()` 回 False、
  membership 保留,daemon 從沒被停掉,接下來 16 小時每 5 分鐘噴一則 Telegram、累計
  190 則,journal 只留下一句 `reconciler not confirmed stopped — membership kept`。
  running-set(`active/activating/reloading/deactivating/failed`)與
  `_cmd_restart_reconciler` 那組仍維持逐字一致,保守契約不變(不確定一律當還在跑、回
  False);兩條 False 出口現在會把 rc 與 stderr 前 150 字寫進 log——29026 那次只有一句
  「membership kept」,看不出是卡在 tmux 還是 sudo。確認停掉後另外用
  `_purge_deployment_registry(["reconciler"])` 退掉 `state/deployments.json` 的健康
  註冊:`_register_reconciler_deployment` 每次 啟動下單 都會寫進去,但全站沒有任何地方
  會刪——2026-08-19 稽核修 Type A/C 的同一個 bug 時,daemon 那筆被註記為 "untouched
  either way" 而漏掉。目前還沒爆是因為 `manager/healthcheck.py` 的 cron 只裝在舊
  openclaw/blaveclaw 機上,等它補裝到機隊,就會為一個用戶主動關掉的 daemon 每 6 小時
  各叫一次 heartbeat 過期。檢查:`tests/check_reconciler_stop.py`。

## 1.1.62 — 2026-09-08

- 回合炸掉時的兜底訊息從一句「處理這則訊息時發生錯誤」拆成四種,並帶一個 `code` 給
  web(`not_started_upstream` / `not_started` / `partial` / `max_turns`,文案定稿見
  `.claude/output/designer/mockup-chat-turn-error.html` #spec §1a/§1b)。判定順序寫死
  「先 max_turns 再看這一輪發過幾個工具呼叫」——撞上限的回合一定跑過工具,反過來就永遠
  出不了 max_turns。**「你剛才那句沒有被執行」只在零工具時才講**:工具跑到一半才炸的
  回合說這句是假話(uid=18198 要求「刪除全部 api」,上游 503,但同一句在別的回合可能已經
  改過 `.env`)。零工具再分兩句:只有 `api_error_status` 5xx/429 或錯誤文字命中
  `API Error: (5\d\d|429)` 才說「模型服務沒有回應」,402/403(試用額度)、sink 缺方法、
  起 CLI 子行程失敗一律走中性句。分類欄位一律 `getattr` 取,不做
  `isinstance(e, sdk.ResultError)`——那個類別是 0.2.14x 才有的;迴圈裡順手抄一份
  `is_error` 的 `ResultMessage`(SDK 先送訊息、才拋例外),舊 build 也分得出來。
  `max_turns` 結構化欄位(`subtype` / `terminal_reason`)優先,CLI 文案字串比對留作退路。
  中/英由既有的漢字比例判定(抽成 `_is_zh`,與 `_lang_directive` 共用),其餘語系退英文。
- `partial` / `max_turns` 時把這一輪的工具收據(動詞+受詞)接在寫進 session sqlite 的
  assistant 文字後面。每輪開新 CLI session,這一輪的工具呼叫不在 `ss.get_context()` 裡,
  少了這行,用戶按「確認做到哪」時模型只能憑空回想。它只給下一輪的模型讀:web 面用戶讀的
  是 api 那份歷史,TG 面它是在泡泡送出之後才接上去的。
- 同 commit 的 api 端(`openclaw/webchat.py`,獨立部署):失敗的回合現在會寫進 durable
  history——`error` 分支以前只 delete 累加器,所以 F5 之後失敗訊息、半截回覆、收據、動作鈕
  全部消失(首次 subscribe 用 `latest_seq` 種 lastSeq,重載不會 replay)。歷史訊息多一個
  `fault` = `{code?, message, steps:[{tool, summary?, ms?, error?, cut?}]}`(等不到 `done`
  的那列帶 `cut: true`,前端畫成中斷步驟),`steps` 用與 live
  `tool` chunk 相同的欄位名,前端重載時可以用同一個列渲染器重建。收據靠新的
  `webchat:curtools:<user_id>` 逐輪暫存(`done`/`error` 都清)。`code` 白名單在 api 端擋
  一次,認不得就當沒送、不 400——新 runtime 打到還沒部署的 api 不能因此掉整輪。
  收據列的上限以「列」計而不是 chunk 計(`running` 才吃額度,`done` 只會填已在列的那行——
  擋掉它會讓那行變成假的「被中斷」),沒有 `id` 的列一律不標 `cut`(舊 runtime 根本不送
  `done`,標了就是捏造事實)。`error` 分支多一道等冪守衛:`_post_report` 會重送 chunk,
  沒有它重載後會看到兩則一樣的失敗通知。同時歷史裡的 user 訊息改存**原句**+另欄
  `attachment`(檔名),不再存夾著 `📎` 的顯示字串——重載後「再送一次」不能把那行標記
  當正文送給 agent,純附件訊息的 `text` 是空的,前端據此不畫鈕(spec §3)。
  檢查:`tests/check_turn_fault.py`、`tests/check_webchat_fold.py`。

- `command_listener._cmd_credentials` is now also the writer behind blaveclaw-config's
  `lib.venue.bind` (a key pasted in chat is bound through the same eviction / manifest /
  halt path as a web bind). Docstring only — no behaviour change; the dependency is
  recorded so a refactor of `_in_workspace` / `_cmd_credentials` / `_ui_manifest_ids`
  knows it has a caller outside this file.

## 1.1.61 — 2026-09-04

- Viewing context beyond a strategy: `web_bridge` now forwards `viewing_view` and
  `viewing_widgets` from the browser's `context`, and `agent_turn.build_prompt` turns
  them into the same kind of 「僅供釐清指代」 segment the open-strategy one already
  emits. On the watchboard the agent gets one line per card and the instruction to change
  the board through `lib/watch.py` — the machine cannot read the board back, so without
  this the answer to 「把這張換成 5 分 K」 was 「我看不到你開著哪一頁」 (uid=1). Each line
  is `<id>｜<title> (<type> …)`, and the prompt says so: the id is the only key the agent
  can act on, and a segment that lists the cards without naming the id just moves the dead
  end from 「我看不到」 to 「你說哪一張」.
  Only one screen segment is ever emitted: the view one is skipped whenever a strategy
  is open (web clears the selection on every other view, so they are exclusive).
  Widgets travel as one JSON argv value, not one flag per card, and unknown view codes
  are silently ignored so the frontend can add a view without a runtime release first.
- Widget labels reach an LLM prompt verbatim from the browser, so the caps and the
  filtering (24 cards, 64 chars, control chars and `[` `]` stripped — the segment is one
  bracket-delimited line, so a newline or a stray `]` closes it early and the rest reads
  as instructions) live on both sides of the wire:
  `openclaw/webchat.py` `_clamp_viewing_context` (shipped in the same commit) and
  `web_bridge.clamp_viewing`. Not redundant — runtime auto-updates in ~5 minutes while
  an api deploy is manual, so a fresh runtime routinely polls an api without the cap.
  Over-long input is truncated, never a 400.

## 1.1.60 — 2026-09-04

- Tool-call receipt: `on_tool`'s chunk now carries `id` and `summary` so the workspace
  activity line can keep one row per call instead of one verb that the next tool
  overwrites. `summary` is derived in place from `ToolUseBlock.input` — never from tool
  output. Bash never sends the full command: it prefers a workspace path starting with
  `lib/` or `strategies/` (at most two tokens), falls back to "command name + first
  non-flag argument", and sends nothing for `python3 -c …` / heredoc shapes, where the
  argument is a model-authored string with no display value. Prefix matching, not
  substring — `/usr/lib/`, `/var/lib/` and `/lib/x86_64-linux-gnu/` all contain `lib/`.
- New `on_tool_result`: the SDK returns tool results as a `UserMessage` carrying
  `ToolResultBlock`, which the turn loop did not observe at all. It is now matched back
  to the issuing `tool_use_id` and reported as a `status: "done"` chunk with `ms` and
  `error`. Result content is never forwarded (a backtest's stdout can be megabytes).
  `ms` is elapsed-since-issued, not execution time — parallel calls in one
  `AssistantMessage` share an issue timestamp. Verified on a real turn (29026,
  SDK 0.2.144, 2026-09-04); `BLAVE_AGENT_DEBUG_MSGS` keeps the probe for the next SDK
  or proxy-model change.
- `TelegramSink.on_tool_result` is a no-op but must exist: `run_turn` calls the sink
  polymorphically, and a missing method is an `AttributeError` that drops every
  tool-using Telegram turn into the generic error reply. `--delivery telegram` is the
  default.
- Server side (`openclaw/webchat.py`, shipped in the same commit): `/report` rebuilds a
  `tool` chunk from validated fields only, the same discipline as `export`, and the id
  cap is 128 — the id is minted by whichever model the proxy routed to, and dropping it
  is worse than allowing a long one, since `done` then cannot match and the row never
  settles.

## 1.1.59 — 2026-09-03

- `agent_turn`: the appended system prompt (AGENTS.md + catalog / preferences / formatting
  rules) now reaches claude via `--append-system-prompt-file <state/sysprompt-*.md>`
  (one temp file per turn, unlinked in the turn's `finally`; files older than 6 h are
  swept before the next one is created, since a killed turn / OOM / reboot skips that
  `finally`) instead of `system_prompt["append"]` → `--append-system-prompt <text>` on
  argv. Windows CreateProcess caps the command line at 32,767 chars, so the ceiling is
  set by AGENTS.md's size and both surfaces hit it: AGENTS.md grew from 26,709 (08-29)
  to 32,384 chars (09-03), pushing the total past the cap → WinError 206 → SDK
  `CLINotFoundError` → every web turn `turn failed` (2026-09-03, uid=1 large_win;
  Telegram's total is over the cap on config HEAD too). Same path on Linux. Flag
  verified on claude 2.1.239 / 2.1.246 / 2.1.258. `extra_args` is set after options
  construction (like `include_partial_messages`) so an SDK build without the field
  doesn't kill every turn; tests/stubs gains the field.

## 1.1.58 — 2026-09-03

- `agent_turn._SUGGEST_RULE` 優化選項: no more "scan the parameters" suggestion once the
  strategy folder has a `scan.json` or the turn is the adopt-and-rebacktest of scanned
  params; the MCPT line no longer suggests running MCPT (automatic in every Type A
  backtest, p-value in `stats.json`) — instead p-value > 0.05 → suggest a filter or a
  different signal, not parameter tuning.

## 1.1.57 — 2026-09-03

- Watchboard (`.claude/docs/watchboard.md` §4): `report_uploader` also sweeps
  `workspace/watch/` — `ops/*.json` POSTed to `/openclaw/agent/watch/ops` in file-name
  order (200 → `ops/sent/`, 4xx other than 408/429 → `ops/failed/`, else backoff) and
  `data/<widget_id>.json` PUT to `/watch/data/<id>` with overwrite semantics (the file
  stays in place; the mtime+size last shipped is kept in `state/watch_uploads.json`, so
  only a rewritten file is re-sent; ≤64 KB; image sidecar `data/<id>.files/` with the
  report's three-way failure rule, except a 507 on the sole block → failed). Errors go
  to `watch/upload_errors.log`; the quiet-window wait covers both trees.
  `blave-agent-reports.path` watches `watch/ops` + `watch/data` (Windows:
  `file_watcher` gets the same two dirs). `report_runner` accepts `job.json`
  `"kind": "watch"` (`prompt` optional): the run is `ok` only when
  `watch/data/<id>.json` was rewritten, `skipped` (with a stderr line) otherwise, no
  report ids; `strategy_reporter.report_schedules` leaves watch jobs out of the
  定期報告 list. Check: tests/check_agent_watch.py.

## 1.1.56 — 2026-09-02

- performance_report retired: Blave Agent ships **no built-in report** — every
  report is a job the user registered under `workspace/report_jobs/`
  (`.claude/docs/report-schedules.md`) or asked for in chat. The hourly equity
  sampling into `workspace/state/equity_history.jsonl` goes with it (nothing else
  read that file; the platform keeps `agent_equity_snapshot`).
  `blave-agent-perfreport.{service,timer}` and the Windows `blave-agent-perfreport`
  task leave `jobs.json` + `blave_agent/systemd/`. **Fleet mechanism — read before
  assuming the timer is gone:** the manifest has no remove semantics.
  `control/updater.py apply_jobs` only installs listed units and `enable --now`s the
  `enable: true` ones; `_apply_windows_tasks` only registers listed tasks. A dropped
  entry (and equally `"enable": false`) leaves the unit enabled / the task
  registered on every machine that took 1.1.52–1.1.54, and control/ cannot update
  itself. So `performance_report.py` stays as a tombstone that exits 0: those
  machines keep an hourly fire that reads nothing, writes nothing and uploads
  nothing, instead of an hourly `failed` unit. Actually removing it is a
  per-machine hand step (`systemctl disable --now blave-agent-perfreport.timer`,
  rm the two unit files, `daemon-reload` / `Unregister-ScheduledTask
  blave-agent-perfreport`), after which the tombstone can be deleted. Existing
  `daily-*` / `wk-*` / `mo-*` reports and `state/equity_history.jsonl`,
  `state/performance_report.json` are left in place. tests/check_report_pipeline.py
  shrinks to the uploader half (the fixtures stand in for the generator's docs).

## 1.1.55 — 2026-09-02

- strategy_reporter: `strategies/<name>/scan.json` (blaveclaw-config
  `lib/param_scan.write_scan`, the 穩健參數 grid) is reported as the strategy's
  top-level `scan`, sibling of `backtest`; absent / unparseable → key absent, never
  fatal. `signature()` gains a fourth column (scan.json mtime+size, no live
  exemption — only an explicit scan writes it) so a finished scan reaches the open
  workspace mid-turn. Shape validation is the api's (`agent_strategies._clean_scan`,
  drops the key alone). Check: tests/check_strategy_scan.py.

## 1.1.54 — 2026-09-02

- report crontab lines address the runner through `<BASE>/current/`, not the resolved
  `releases/<version>/` path `__file__` gives on a machine (29026 e2e) — a line is only
  rewritten when it changes, so a pinned path would keep every job on the release it was
  installed under.
- Scheduled reports (`.claude/docs/report-schedules.md`): the agent registers a
  job by writing `workspace/report_jobs/<id>/{job.json,run.py}`; this runtime
  owns everything after that. New `report_runner.py <id>` runs the script
  (cwd=workspace, system python, `BLAVE_*` stripped, 600 s), classifies the run
  `ok` / `skipped` (exit 0, no `reports/*.json` with mtime ≥ start) / `failed`,
  appends to `runs.jsonl` (last 50 kept, stems `[A-Za-z0-9_-]{1,64}` only, ≤50),
  overwrites `run.log`, holds `report_jobs/<id>/.lock` for the run (a second
  runner exits 3 without recording), and on `failed` calls
  `manager/alert_failure.py` best-effort. Stdlib-only, no runtime imports. `command_listener._sync_report_crons`
  installs one `# blave-report:<id>` crontab line (Linux) / `blave-web-report-<id>`
  scheduled task (Windows, cron subset only) per enabled job, under `_cron_lock`,
  every scheduler tick and after each `report_*` command; the crontab is only
  rewritten when the tagged set differs. Five new commands: `report_pause`,
  `report_resume`, `report_run_now`, `report_delete`, `report_edit_pending`
  (args `{id}`; the last also takes `prompt` / `schedule_human`). `strategy_reporter`
  adds `report_schedules` to the cache payload (registration + last run +
  `next_run_at` from a built-in 5-field cron evaluator; `{id, error}` for a job
  it will not install: bad file, cron field outside ASCII `[0-9*,/-]` or a
  timestamp outside 0–2100, past the 20 valid-job cap, Windows-inexpressible
  cron) — omitted, not emptied, if the scan itself fails.

## 1.1.53 — 2026-09-02

- performance_report: the daily report gains a 運行狀況 section after the
  existing blocks — one `table` row per strategy known to either
  `strategies/*/state.json` or `state/deployments.json` (排程 = the registry's
  `type`, 最後成功執行 = `state/heartbeat/<name>` mtime as 「3 小時前」, 逾期 =
  heartbeat older than 2 × `expect_every_minutes`, 目前部位 = state.json
  position; `type == "daemon"` registry entries — the reconciler — are NOT
  strategies and are left out, the service-heartbeat callout covers them),
  plus `callout` blocks (tone warning) that appear ONLY when there is something
  to say. The daily is per-day and idempotent, so the HALT callout is
  REPORT-DAY based, not 「now」 based: it reads `state/audit.jsonl` (lib/guard.py's
  append-only `halt_tripped` / `halt_cleared` lines, last 1 MB) and fires when a
  `halt_tripped` falls inside the report day (lists the day's tripped / cleared
  times + reason + source, `%m/%d %H:%M` UTC like every other timestamp) OR
  `state/HALT` still exists (adds a 「目前仍在 HALT」 line with the file's ts /
  reason / source; title 「HALT：新倉下單已暫停」 vs 「…曾暫停新倉下單（已解除）」).
  A halt tripped and cleared within the day is therefore reported even though
  the file is gone by the time the daily is produced. The other callouts:
  entries in `manager/order_errors.json` dated the report's day — titled
  「下單失敗（最近 N 筆）」 because the writer (`lib/portfolio._record_order_error`)
  keeps only the last 5, so the day's true count is unknowable; lines in
  `reports/upload_errors.log` dated that day (≤5); and a `reconciler` /
  `command_listener` heartbeat that exists and is older than 300 s — this one
  is a LIVE condition (heartbeats have only an mtime, no history), so its
  title and first line say 「產報告時」 with the generation time. Nothing wrong
  = no callout; silence is the normal state. The columns are untagged
  (`text`): the position carries a sign but is a direction, not a P&L, so the
  contract's colour gate must stay neutral. The service-heartbeat callout only
  fires when the heartbeat FILE exists — a machine that never configured
  auto-trading has none, and a daily 「reconciler dead」 for it would be noise.
  Every input is optional: a missing file drops that row/callout, never the
  report. Existing daily/weekly blocks are byte-identical to before.
- performance_report: new monthly report, `mo-YYYY-MM` (`type=performance`,
  `report_type=績效月報`, period = first..last day of the last FINISHED UTC
  month, same catch-up semantics as the weekly). Blocks: kpi_row (帳戶權益 /
  本月報酬 / 本月最大回撤 / 年化波動 / 交易日數 / 策略數), line_chart 本月權益
  (with `y_unit`), drawdown over the month window, the monthly-returns calendar
  heatmap (same ≥2-month gate as the weekly), metric_table 風險指標 = the
  weekly set computed on the month's daily closes (the first day's base is the
  previous month's last close, matching `monthly_returns`) plus Sortino,
  Calmar, 勝率(日), 獲利因子(日), 最佳日 / 最差日 — undefined ratios (no losing
  day, no downside, no drawdown) render as 「—」 rather than 0 or inf — and the
  分策略 table. **No 「分策略貢獻」 bar_chart**: nothing on disk is a real
  per-strategy P&L — `orders.jsonl` `contributors` are each strategy's TARGET
  notional at reconcile time and `stats.json` `daily_returns` are backtests —
  so the block is omitted rather than invented. `due()` now returns a third
  element (the month) and `main()` runs a third `("monthly", …)` tuple, so
  idempotence / state / rollback come from the same loop.
- performance_report: `strategy_rows()` and `exposure_rows()` are computed
  ONCE per tick in `main()` and passed into all three builders (lazily — a
  tick where every report is already done still scans nothing), instead of
  each build re-walking `strategies/` (stats.json can be several MB) inside
  the shared `_BUDGET_S`. Standalone calls still compute their own.
- tests/check_report_pipeline.py: builds daily + monthly from fixture files
  (deployments / heartbeats / HALT / audit.jsonl / order + upload errors)
  through the real `validate_report`, asserts the 運行狀況 roster (daemon
  excluded), the overdue rule at a point where 1× vs 2× flips (90-min-old
  heartbeat on a 60-min cadence), a future-mtime heartbeat (age 0, not
  overdue), per-day filtering, the four HALT cases (tripped on the day and
  still halted / tripped-and-cleared within the day with the file gone /
  standing halt from an earlier day / events on other days only → no callout),
  zero callouts on a healthy machine with AND without service heartbeat files,
  an all-up month rendering Sortino / 獲利因子 / Calmar as 「—」 with no nan /
  inf string anywhere, `due()` across the year boundary and a leap February,
  and proves the check is wired to the validator by over-filling one metric
  cell (must 400).

## 1.1.52 — 2026-09-01

- telegram_bridge: `download_tg_file` scrubs the bot token out of exception text
  before logging — the download URL embeds the token, and exceptions like
  `http.client.InvalidURL` echo the whole URL; with blaveagent now in the
  systemd-journal group, stderr is readable by user-side code on the machine.
- report_uploader: new — the machine's only path from a report JSON to
  `PUT /openclaw/agent/report/<id>`, and the owner of the drop-dir contract
  (`workspace/reports/<id>.json`, written atomically, id = file stem). Runs a
  deliberately looser-than-api contract check before spending a request and
  writes every refusal — local or the api's own 400 — to
  `workspace/reports/upload_errors.log` so the machine's agent can read what it
  got wrong. Uploaded reports move to `reports/sent/`, permanently refused ones
  to `reports/failed/`; transient failures back off (60s→1h) and retry
  indefinitely. No Telegram here — the summary push is platform-side
  (`agent_reports._notify_stored`), so sending from the machine too would
  double every alert. This file's existence is also what flips
  `strategy_reporter._can_report()` true fleet-wide.
- report_uploader: report figures now ride along in a sidecar directory,
  `workspace/reports/<id>.files/` — an `image` block carries `{"file":
  "equity.png"}` and this process uploads the bytes (same strategy_image
  channel, now via the public `strategy_reporter.put_image`) and rewrites the
  field into `sha256`. Producers need no token, which is the point:
  `command_listener._strategy_subprocess_env()` strips every `BLAVE_*`, so a
  scheduled script could not PUT an image at all — and scheduled research
  figures are what the block exists for. Failure semantics split three ways:
  a producer mistake (missing file, non-image extension, 0/>2MB) refuses the
  whole report, anything transient defers it intact, and only a 507 image
  quota drops the block and ships the rest (logged, plus the quota marker the
  agent raises in chat). Sidecars move with their report into `sent/` /
  `failed/`; orphaned ones are swept after a day. Contract:
  `.claude/docs/report-blocks.md` §2.5.
- report_uploader: the exit code speaks only to service-level failure (no
  `BLAVE_PROXY_TOKEN`, drop dir uncreatable). A round that ran to completion is
  `rc=0` no matter what it processed — deferrals are a normal state (api
  briefly down, figure still being written, tick budget spent) and a permanent
  refusal is the producer's broken report being correctly archived, so exiting
  1 on either left `blave-agent-reports.service` sitting in `failed` and buried
  real faults in false ones (seen on 29026). Nothing is lost: the counts line
  reaches the journal on Linux and `logs\tasks.log` on Windows regardless of
  rc, and refusals/backoffs keep their durable records in
  `upload_errors.log` + `failed/` and `state/report_uploads.json`.
- performance_report: new — deterministic, zero-LLM daily/weekly performance
  reports. Hourly: samples account equity into
  `workspace/state/equity_history.jsonl` (same cadence and per-venue rules as
  the platform's `agent_equity_snapshot`) and drops `daily-YYYY-MM-DD` /
  `wk-YYYY-MM-DD` in the drop dir when the period they cover has ended. Reads
  disk products only (`manager/account.json`, `manager/last_reconcile.json`,
  `strategies/*/{state,stats}.json`) — never `workspace/lib/`, which may be
  arbitrarily old. Missing inputs cost blocks, not the report; mixed-currency
  accounts degrade rather than invent an fx rate.
- performance_report: the weekly risk grid now tags each metric with the
  contract's `metric_table.items[].format` — untagged items render neutral, so
  without it the signed ones (年化報酬, 最大回撤) lose their up/down colour.
  Needs an api that accepts the field (same release train as the rest of this
  section); an older api refuses the whole report with 400.
- report_uploader: a deeply nested report JSON is now refused into `failed/`
  instead of killing the run. `json.loads` raises `RecursionError` on it, which
  is a `RuntimeError` subclass and NOT a `ValueError`, so it went straight
  through `upload_one` → `run_once` → `main()` with `_save_state` never
  reached — and since `pending()` orders by mtime, oldest first, the poison file
  sorts first on every subsequent path/timer run, so one such file meant that
  machine never shipped another report until somebody SSH'd in and deleted it.
  Same widening on `_read_json` (the backoff state file) and on `_serialize`.
- report_uploader: a report file is size-checked before it is read. Anything
  past 4× `REPORT_MAX_BYTES` cannot serialize under the 2 MB ceiling anyway, and
  reading a multi-GB file out of the drop dir just to find that out would OOM
  the machine; it is refused into `failed/` unread.
- performance_report: non-finite numbers are gated everywhere they enter, not
  just type-checked. `_read_json` uses a bare `json.load`, which ACCEPTS the
  non-standard `NaN` / `Infinity` literals, so a venue reporting a broken equity
  reached `append_sample`'s `json.dumps(allow_nan=False)` and raised a
  `ValueError` that the surrounding `except OSError` did not catch — `main()`
  died in the sampling step and the daily/weekly reports were never produced at
  all. The same gate keeps a NaN backtest Sharpe out of the per-strategy table,
  where `f"{nan:.2f}"` had been rendering the string `nan` as if it were a
  number.
- performance_report: the daily and weekly builds now share ONE deadline,
  computed at the start of `main()`. Each used to anchor its own
  `time.time() + _BUDGET_S` at call time, so a Monday run could spend 60s + 60s
  plus sampling and blow through the unit's `TimeoutStartSec=120` — SIGKILL,
  state unsaved, the whole thing repeated the next hour.
- performance_report: a venue that reports no currency at all now degrades the
  equity series the same way a genuinely mixed-currency account does. It used to
  be dropped from the currency set and silently summed in with the known ones,
  which is exactly the invented fx rate this module refuses to produce. A
  machine where NO venue reports a currency still gets its chart, unlabelled.
- file_watcher: watches the reports drop dir (Windows stand-in for the new
  `blave-agent-reports.path`).
- report_uploader: a run woken by the drop-dir trigger now waits out the
  half-written-file quiet window (≤3s, on the same tick budget) and rescans
  once, instead of exiting empty-handed. The trigger fires milliseconds after
  the write, so every report was inside `QUIET_S` when the run started and
  systemd never re-triggers for events during a run — measured 148s from
  landing to upload, i.e. the path unit was a no-op for normal writes. The
  guard itself is untouched: a file still being written when the wait ends
  falls to the 2-minute timer as before, and a run with nothing new never
  sleeps. Same fix on Windows, where `file_watcher` runs the same script. A
  run that ships nothing now says what it saw ("inside the quiet window" /
  "half-written .tmp" / "backing off") — those were indistinguishable silent
  runs in the journal.
- performance_report: the daily/weekly equity `line_chart` now carries the
  account currency as the contract's `line_chart.y_unit` — apart from
  `drawdown` (the one chart whose unit the contract pins), the web cannot tell
  a % series from a USDT equity series, so omitting it printed the axis as bare
  numbers even though the same report's `kpi_row` was already labelling the
  equity "USDT" (seen on 29026). Only when the currency is known and fits the
  contract's 8-char limit: a longer string is dropped rather than truncated (a
  truncated ticker is a wrong unit, which is worse than none), and mixed
  currencies already drop the whole series upstream, so a chart that exists has
  exactly one currency or none at all. No other chart block gains a unit:
  `drawdown` is pinned by the contract and `heatmap` has no such field.
- jobs.json: `blave-agent-reports` (uploader, 2 min + path/dir trigger) and
  `blave-agent-perfreport` (hourly) on both Linux and Windows.

## 1.1.51

- strategy_reporter: the change watcher's live-strategy exemption now also
  covers strategies in the deployment registry (state/deployments.json,
  wait_for_bar/cron) — web-deployed strategies run with BLAVE_MODE=live and
  keep MODE="backtest" in the file, so per-bar stats.json rewrites were
  firing a ~0.5MB strategies chunk every bar, around the clock (uid=32321,
  116MB replay buffer). Registry read is fail-open.
- portfolio_reporter: strategy figures now carry `ran_at` (stats.json mtime).
  The workspace page uses it to judge "would a re-run help" — backtests run
  within 24h are never flagged stale, making holiday closures a non-issue
  (web fallback until this ships: weekday-lag rule, immune to weekends only).

## 1.1.50

- web_bridge: strategy change watcher — polls strategy_reporter.signature()
  every 3s so BYO-agent backtests reach the workspace in seconds instead of
  the 2-min reporter timer. (Recorded retroactively — shipped without a
  changelog entry; its draft-strategy blind spot is fixed in 1.1.51.)

## 1.1.49

- strategy_reporter: side-rail breathing dot now covers Type A/C in-process
  scheduler runs (previously only crontab entries were scanned).
