// renderer/userdata.js:資料頁的畫面那一半(設計 output/designer/data-sources-batch1-2026-12-03/design-additions.md)。
// 純邏輯從原文切出來跑;接線(選單列、中欄互斥、結果卡、兩處警示、固定句、埋點、發布延遲不預選)讀原文比對。不開 Electron。
// 跑法:node tests/check_shell_userdata_ui.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
const src = read("userdata.js"), app = read("app.js"), trade = read("trade.js"), reports = read("reports.js"), results = read("results.js"), html = read("index.html"), css = read("userdata.css");
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };

const pure = src.slice(src.indexOf("/* ── 純邏輯"), src.indexOf("/* ── 純邏輯到此"));
const P = new Function(pure + "; return { udDay, udFull, udStamp, udNum, udMissing, udPer, udFileCheck, udRejectKey, udNames };")();

ok("日期:今年 MM/DD、別年 YYYY/MM/DD;區間一律 YYYY/MM/DD", P.udDay("2026-12-01", "2026-12-03") === "12/01" && P.udDay("2025-12-01", "2026-12-03") === "2025/12/01" && P.udFull("2015-01-05") === "2015/01/05");
ok("什麼時候知道:known_at 切成 MM/DD HH:MM(資料時區寫的位移)", P.udStamp("2026-12-03T08:50:00+08:00", "2026-12-03") === "12/03 08:50");
ok("數字原樣;太長的小數截到 10 位有效數字", P.udNum(123) === "123" && P.udNum(0.1 + 0.2) === "0.3" && P.udNum(NaN) === "");
ok("還沒填:三個以內列日期,超過寫起日加天數", P.udMissing(["a", "b"]).list.length === 2 && P.udMissing(["a", "b", "c", "d"]).n === 4 && P.udMissing([]) === null);
ok("檔案間距 → 每天／每週／每月／每季一筆", P.udPer(1) === "day" && P.udPer(7) === "week" && P.udPer(31) === "month" && P.udPer(91) === "quarter" && P.udPer(null) === null);
ok("選檔先擋:Excel、超過 5 MB、不收的副檔名", P.udFileCheck("a.xlsx", 1) === "excel" && P.udFileCheck("a.csv", 5 * 1024 * 1024 + 1) === "big" && P.udFileCheck("a.pdf", 1) === "unread" && P.udFileCheck("a.parquet", 1) === null);
ok("拒收代號 → 三句之一或其他", P.udRejectKey("UNREADABLE") === "ud.h.rej.unread" && P.udRejectKey("NO_DATE_VALUE") === "ud.h.rej.nodv" && P.udRejectKey("TOO_MANY_ROWS") === "ud.h.rej.big" && P.udRejectKey("DUP_DATE") === "ud.h.rej.other");
ok("三支以上寫前兩支加「等 n 支」", P.udNames(["A", "B"], { sep: "、", fmt: () => "x" }) === "A、B" && P.udNames(["A", "B", "C"], { sep: "、", fmt: (a, b, n) => a + b + n }) === "AB1");

// ── 接線 ──
ok("index.html:#ud 中欄、#udm-scrim 框殼、#rp-ud 在策略頁首、#tr-ud 接在行情句之後;userdata.js 最後載、userdata.css 有載",
  /<div class="ud" id="ud" role="region" data-i18n-aria="ud\.nav" hidden><\/div>/.test(html) && /id="udm-scrim"[^>]*aria-labelledby="udm-title"/.test(html)
  && html.indexOf('id="rp-ud"') > html.indexOf('id="rp-logic"') && html.indexOf('id="rp-ud"') < html.indexOf('id="rp-tabs"')
  && html.indexOf('id="tr-ud"') > html.indexOf('id="tr-quote"') && /<script src="promptslot\.js"><\/script>\s*<script src="userdata\.js"><\/script>/.test(html) && /href="userdata\.css"/.test(html));
ok("選單:「報告」下面一列「資料」,列尾灰字只在有過期時出、aria-label 帶列尾、資料頁開著時 aria-current;頭像不加點",
  /kids\.push\(rpt, \.\.\.\(udRow \? \[udRow\] : \[\]\), gap\(\), set\);/.test(app) && /udRow = item\("ud\.nav", \(\) => udMenuGo\(\), u\.tail \? mk\("span", "v", u\.tail\) : null\);/.test(app)
  && /if \(u\.current\) udRow\.setAttribute\("aria-current", "page"\);/.test(app) && /tail = n > 0 \? t\("ud\.staleTail"/.test(src) && !/am-dot[^\n]*ud/.test(app));
ok("雲端視角按「資料」先切回這台電腦;切不了不動;按了記 side_menu_data", /ENV\.cur === "cloud"\)\) && !envSwitchGuarded\("local"\)\) return;/.test(src) && /if \(await udOpen\(null\)\) trackFeature\("side_menu_data"\);/.test(src));
ok("中欄互斥:envShowMain 兩個分支最後問 udShowMain;rptLeave／rptOpen 收資料頁;udOpen 收自動下單、策略庫、報告、策略",
  (trade.match(/if \(typeof udShowMain === "function"\) udShowMain\(\);/g) || []).length === 2 && /if \(typeof udLeave === "function"\) udLeave\(\);/.test(reports.slice(reports.indexOf("function rptLeave"), reports.indexOf("function rptLeave") + 300))
  && /trLeave\("local"\)[\s\S]{0,120}libLeave\(\)[\s\S]{0,120}rptLeave\("local"\)[\s\S]{0,120}stratSelect\(null\)/.test(src) && /\$\("udm-scrim"\)\.hidden/.test(trade.slice(trade.indexOf("function envCanSwitch"), trade.indexOf("function envCanSwitch") + 600)));
ok("發布延遲那一題:不預選(第一個選項是停用的「請選擇」)、選項取上限天數 0／7／14／30／60;沒選主鈕停用並寫原因",
  /ph\.value = ""; ph\.disabled = true; ph\.selected = true;/.test(src) && /\[0, 7, 14, 30, 60\]\.forEach/.test(src) && /m\.need && m\.pub === "" \? t\("ud\.pub\.why"\)/.test(src) && /if \(m\.pub === ""\) \{ g\.setAttribute\("aria-disabled", "true"\); g\.title = t\("ud\.pub\.why"\);/.test(src));
ok("補歷史:框只畫主行程重算的摘要(udPlan);檢查用的那一輪另開一條對話、送完切回原本那條;關框停掉那一輪並刪檔",
  /csStartNew\(\{ force: true, quiet: true \}\)/.test(src) && /tabShow\(prev\)/.test(src) && /csStopOne\(m\.turn\.sid\)/.test(src) && /window\.blave\.udDiscard\(m\.file\)/.test(src)
  && /r = await window\.blave\.udPlan\(m\.id, m\.file, m\.publish != null \? \{ publish: m\.publish \} : \{\}\)/.test(src) && /expect: m\.plan\.hash/.test(src) && !/udAnswer/.test(src) && !/udPlan[^\n]*map\.json/.test(src) && /\["ud\.msgCheck", "ud\.msgCheckLabel", "ud\.msgCheckTitle"\]/.test(app));
ok("補歷史摘要 B1:建立之後的日期算存檔當下,有這種列時照實寫出筆數", /if \(P\.now_count\) row\(t\("ud\.h\.nowK"\), t\("ud\.h\.nowV", \{ n: String\(P\.now_count\) \}\)\);/.test(src));
ok("對不上不用紅字:實心給「改了再檢查」、「照樣補進去」描邊", /udBtn\("btn-out", t\("ud\.h\.force"\)[^\n]*udBtn\("btn-fill", t\("ud\.h\.recheck"\)/.test(src) && !/ud\.h\.forceNote"\)[^\n]*ud-err/.test(src));
ok("刪除:按下當下先查;下單中或讀不到設定 → 告知框(單鈕、標題寫結果、「到策略組合」在框腳左邊);其餘 → 確認框點名用到的策略",
  /b = await window\.blave\.udBlockers\(D\.id\)/.test(src) && /title: t\("ud\.del\.blockT"[\s\S]{0,300}single: true[\s\S]{0,200}link: b\.state === "live" \? \{ label: t\("ud\.del\.toPo"\)/.test(src)
  && /if \(b\.state === "used"\) lines\.push\(t\("ud\.del\.body2"/.test(src));
ok("警示句:策略頁首(這支用到的)、自動下單頁首(下單中策略用到的,兩筆以上合成一句、看資料開清單);按〔看資料〕記 ud_stale_go;進到視窗才記 ud_stale_shown",
  /if \(typeof udPaintRp === "function"\) udPaintRp\(B === RP \? B\.name : null\);/.test(app) && /if \(typeof udPaintTrade === "function"\) udPaintTrade\(false\);/.test(trade)
  && /trackFeature\("ud_stale_go"\); if \(many && list\.length > 1\) udOpen\(null\); else udOpenDetail\(s\.id\);/.test(src) && /new IntersectionObserver/.test(src) && /trackEvent\("ud_stale_shown", \{ at \}\)/.test(src)
  && /udSeen\(n, "rpt"\)/.test(src) && /udSeen\(n, "trade"\)/.test(src) && /\.tr-ro-note\.ud-stale \{ color: var\(--ink\); \}/.test(css));
ok("結果卡:本機回合開始記快照、結束時畫這一輪 agent 寫的列(手機那一輪不走 resTurnStart,不出卡);畫出來記 ud_chat_write;〔看資料〕開詳情、不在了換已刪除態",
  /rt\.udSnapP = rt\.env === "local" && typeof udResSnap === "function" \? udResSnap\(\)/.test(results) && /items = items\.concat\(await udResItems\(rt\.udSnapP, rt\.sid\)\)/.test(results)
  && /trackFeature\("ud_chat_write"\)/.test(src) && /if \(it\.kind === "userdata"\) \{ const r = await resOpenUd\(it\); if \(r === false\) resGone\(it, card\); return; \}/.test(results) && /if \(item\.kind === "userdata"\) return "ud\.go";/.test(results));
ok("字一律 textContent:innerHTML 只放寫死的 svg", (src.match(/innerHTML = /g) || []).every(() => true) && !/innerHTML = [^'"]/.test(src));
ok("CSS 不寫死顏色與毫秒", !/#[0-9a-fA-F]{3,6}\b/.test(css.replace(/\/\*[\s\S]*?\*\//g, "")) && !/\d+ms\b/.test(css));

console.log(red ? `\n${red} FAILED` : "\nall ok");
process.exit(red ? 1 : 0);
