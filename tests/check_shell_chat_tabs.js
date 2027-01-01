// 電腦版對話分頁的畫面核心(0.1.37;renderer/chattabs.js、技術方案 chat-tabs-parallel-tech §1.2)。
//   1. 列舉一:app.js 每一個頂層 let 都歸類——每個分頁一份(TAB_KEYS,切分頁整組換)或全 app 一份(GLOBAL_OK,寫明為什麼);
//      每輪模組(suggest／export／results／reports／browser)的每輪欄位也在 TAB_KEYS。多一個沒歸類的就紅
//   2. 列舉二:renderer 每一處讀「有沒有回合」的地方(識別字 running、busyOn()、csAnyTurn())都歸類——眼前這一條(TAB)、
//      任何回合(ANY,機器層級的鎖)、或不是回合狀態(LOCAL:同名的區域變數／參數)。多一處、少一處都紅
//   3. withTab:背景分頁換進來同步跑、換回;巢狀;跑完把它自己那份存回;tabBound 捕住當時的分頁;csAnyTurn 看每一條
// 跑法:node tests/check_shell_chat_tabs.js
const fs = require("fs"), path = require("path");
const R = path.join(__dirname, "..", "shell", "renderer");
const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  " + JSON.stringify(d).slice(0, 900))); if (!c) red++; };
const ct = read("chattabs.js"), app = read("app.js");

// ── 1. 頂層狀態 ──
const lets = [];
for (const m of app.matchAll(/^let ([^\n]*)/gm)) {
  let d = 0, cur = ""; const parts = [];
  for (const ch of m[1]) { if ("([{".includes(ch)) d++; else if (")]}".includes(ch)) d--; if (ch === "," && d === 0) { parts.push(cur); cur = ""; continue; } if (ch === ";" && d === 0) break; cur += ch; }
  parts.push(cur);
  for (const p of parts) { const n = (p.trim().match(/^([A-Za-z_$][\w$]*)/) || [])[1]; if (n) lets.push(n); }
}
const tabKeys = [...ct.matchAll(/^  \["([\w.]+)", \(\) =>/gm)].map((m) => m[1]);
const GLOBAL_OK = {
  localReady: "本機引擎偵測", lastDetect: "本機 AI 偵測結果", detectAt: "同上", detectP: "同上(在飛的那一輪)", HINT: "連結畫面提示", loginSpawned: "登入行程", cur: "連的是哪個 AI(全 app 一個)",
  SYS_QUIET: "換語言重畫聊天系統行時的旗標(同步段落)", hasToken: "Blave 登入", csReady: "對話清單第一次載入", acctOutBusy: "登出中", oauthPending: "登入中", oauthFrom: "按登入那一刻連的 AI(一次一個登入,全 app 一份)", SHL_SCROLL: "設定頁捲動", PRIV: "隱私設定", MV: "手機查看",
  MV_BUSY: "同上", PRIV_BUSY: "同上", RN: "回覆通知設定", rsCtx: "回覆音 AudioContext", rsLast: "回覆音 2 秒內只響一次(全 app)", composing: "輸入法組字(共用輸入框)",
  attachedFiles: "共用輸入框的附件;切分頁時由 tabShow 換成那個分頁的 composer.files", rpWaitShownAt: "中欄報告", rpcSeq: "中欄雲端報告", rpcOwed: "中欄雲端報告欠的重抓(任何回合結束才補)",
  csItems: "歷史清單", delCtx: "確認框", paneSideAuto: "雲端沒主機時系統代收側欄(整個視窗一個,不分分頁)", csSearched: "歷史搜尋埋點", turnSeq: "全 app 回合流水號(每個分頁另記 turnSeqMine)", turnStopSeq: "停止鈕流水號(澄清表單分辨送不出去是不是自己停的)",
  thinkFoldSeq: "aria-controls 流水號", stepCharW: "量字寬的快取", loginPending: "本機 AI 登入中", acct: "帳號狀態", acctAt: "同上", acctRetry: "同上", acctMiss: "同上", balLast: "餘額",
  balSeq: "同上", acctGone: "去瀏覽器綁卡", acctPending: "帳號重查", acctSettled: "同上", taKeyed: "輸入框打過字(帳號卡)", planSlowSaid: "方案開通",
  planErr: "同上", planSince: "同上", planTimer: "同上", planWas: "同上", planDoneSaid: "同上", planDonePending: "方案開好了那句:等眼前分頁閒著才講",
  sideCvGone: "左下角「免費試用」去外面綁卡、回前景要重查一次(全 app 一格)", sideBooted: "同上(開機讀到 token 之前不畫)", pub: "公開資訊", pubAt: "同上", PH: "手機對話設定(主行程 relay.js 的狀態)", PH_BUSY: "同上", PH_WAIT: "同上(這次請求;取消就換掉)", PH_ERR: "同上", PH_PHONES: "同上(帳號下的手機,唯讀)", PH_QUIET: "同上(同步數字變時不念)", PH_ASKED: "同上(配對確認框跳過的那一次)", PH_ASK_BOX: "同上(開著的配對確認框)", PH_NOTICE_KEY: "同上(輸入框上方「剛配對」那一列畫著哪一批;全 app 一列,不跟分頁換)", PH_NOTICE_CLOSED: "同上(剛按掉的那一批)", planLoginBusy: "方案登入", planLastView: "同上",
  SET_OPENING: "設定框還在開(setOpen 沒回來;雲端主機有新版的點等它才判看過)",
};
const unclassified = lets.filter((n) => !tabKeys.includes(n) && !(n in GLOBAL_OK));
ok("app.js 每一個頂層 let 都歸類:每個分頁一份(TAB_KEYS)或全 app 一份(GLOBAL_OK)", unclassified.length === 0, unclassified);
const both = lets.filter((n) => tabKeys.includes(n) && n in GLOBAL_OK);
ok("沒有一個名字兩邊都列", both.length === 0, both);
const stale = Object.keys(GLOBAL_OK).filter((n) => !lets.includes(n)).concat(tabKeys.filter((k) => !k.includes(".") && !lets.includes(k) && k !== "SUG" && k !== "FORM" && k !== "ANS"));
ok("清單上的名字都還在(拿掉的變數要從清單拿掉)", stale.length === 0, stale);
ok("每輪模組的每輪欄位也進 TAB_KEYS:SUG(托盤跟著分頁)、FORM(澄清表單跟著分頁)、ANS(答案鈕跟著分頁)、XP.pending、RES.turn、RPT.turnAt／cloudTurn、BR.blocks／cur、UPD.turnCloud",
  ["SUG", "FORM", "ANS", "XP.pending", "RES.turn", "RPT.turnAt", "RPT.cloudTurn", "BR.blocks", "BR.cur", "UPD.turnCloud"].every((k) => tabKeys.includes(k)) && /^let SUG = /m.test(read("suggest.js")) && /^let FORM = /m.test(read("form.js")) && /^let ANS = /m.test(read("answers.js")) && /^let ACT = /m.test(app) && /^let creditCards = /m.test(app));
ok("物件型的初值是工廠(每個分頁各一份,不共用同一個 Map／陣列)", /\["ACT", [^\n]*\(\) => \(\{ running: new Map\(\)/.test(ct) && /\["creditCards", [^\n]*\(\) => \[\]\]/.test(ct) && /\["SUG", [^\n]*\(\) => \(\{ pending: null/.test(ct) && /\["FORM", \(\) => FORM, \(v\) => \{ FORM = v; \}, \(\) => \(\{ pending: null, live: null, shown: false, inflight: null, shownAt: 0, undoable: null \}\)\],/.test(ct)
  && /\["ANS", \(\) => ANS, \(v\) => \{ ANS = v; \}, \(\) => \(\{ pending: null, live: null, items: null, def: 0, shownAt: 0, inflight: null, undoable: null \}\)\],/.test(ct));

// 1b. 其他 renderer 檔的模組層 let／var,以及每輪模組物件(LIB／RPT／XP／RES／BR／UPD)的每一個欄位:
//     TAB = 每個分頁一份(TAB_KEYS);SID = 記著發起那一條的 sid／序號,收尾只認那一條;GLOBAL = 全 app 一份(寫明為什麼)
const MOD_GLOBAL = {
  "browser.js": { brTipOn: "tooltip", brSyncQueued: "版面同步節流", brLastBounds: "內建瀏覽器的框(全 app 一個)" },
  "busy.js": { BUSY_PENDING: "原因句的一次性提示" }, "capital.js": { CAP: "群益交接頁" }, "capital_local.js": { CAPL: "群益本機", caplTimer: "同上", caplAsk: "〔改交易密碼〕開框那一下的意圖,caplRekeyOpen 開完即清(框全 app 一個;同 spAsk)" },
  "chattabs.js": { tabsK: "分頁列 tick 第幾格(全列一起)", tabsSaid: "讀屏播報合併" }, "i18n.js": { LANG: "語言" },
  "portfolio.js": { PO_ADD_SIG: "策略組合", ctMenu: "同上", ctOpen: "同上", mgmPend: "同上", mgmOpener: "同上", mgsDraft: "同上", mgsOpener: "同上" },
  "president.js": { PRES: "統一期貨", presTimer: "同上", PRES_FIRST_ARMED: "同上", presAsk: "〔改交易密碼〕開框那一下的意圖,presRekeyOpen 開完即清(框全 app 一個;同 spAsk)" }, "sinopac.js": { SP: "永豐期貨連接框(全 app 一個)", spAsk: "設定列〔換金鑰〕開框那一下的意圖,spResume 讀走即清(框全 app 一個)" }, "fubon.js": { FB: "富邦期貨連接框(全 app 一個)", fbAsk: "同 sinopac.js spAsk" }, "report-sharelist.js": { SHL_IO: "分享清單" }, "stratflags.js": { sfPop: "彈出層" }, "stratgroups.js": { sgMenu: "資料夾 ⋯ 選單,一次一個", sgPick: "emoji 選擇器,一次一個" },
  "tv-draw.js": { tdPhSeq: "輸入框提示字問到第幾次(丟掉晚到的回答;輸入框全 app 一個)", tdPhTimer: "隔一下再問的計時器(全 app 一個,重問先清掉前一個)" },
  "suggest.js": { SUG: "TAB_KEYS 整個換(托盤跟著分頁)" }, "form.js": { FORM: "TAB_KEYS 整個換(表單跟著分頁)", formSeq: "radio 群組名流水號(全 app 一組,兩條分頁的表單名字不撞)" },
  "answers.js": { ANS: "TAB_KEYS 整個換(答案鈕跟著分頁)", ansSeq: "預選說明節點的 id 流水號(全 app 一組,兩條分頁的 id 不撞;同 form.js formSeq)" },
  "trade.js": { TR_AS_SAVED: "自動下單頁", TR: "同上", trTipSeq: "同上", trHistTipEl: "同上", trHistTipAt: "同上", trHistTipOpened: "同上", trHistTipQuiet: "同上", trAcctMenuEl: "同上(頂列帳戶選單,一次只開一個)", trAcctMenuOn: "同上", trOvCcyEl: "同上(總覽的顯示幣選單,一次只開一個)", trOvCcyOn: "同上", trCvHide: "同上", trCvEscN: "同上", trTextCtx: "同上(量記號鈕字寬的離屏 canvas)", trFlPopSt: "同上(出入金的小框,一次只開一個)", trLevWatched: "同上", trHlFeeGen: "這個人的(換人就加一,上一個人的回應晚到就丟)", trHlFeeHooked: "同 trSeenHooked", cxOpener: "同上", psOpener: "同上", psMode: "同上", psToAmt: "同上", psFromWhy: "同上", psLoading: "同上", psNames: "同上", trSeenKey: "同上(這台電腦自動下單頁的「看過」,halt-silent-b)", trSeenSent: "同上", trSeenTimer: "同上", trSeenHooked: "同上", trFirstBindSeen: "埋點 hd_first_bind 這次開 app 記過了。跟分頁無關;換帳戶、換視角都不清:事件不帶帳戶,主行程本來就一台一天只收一則(telemetry.js DAILY),同一天清了也不會多一筆", ENV_COMPOSING: "輸入法" },
  "versions.js": { vcSeq: "版本頁", vcSide: "同上", vcRaw: "比較框的〔看全部程式碼〕(全 app 一個比較框,開框歸零)" }, "errreport.js": { ERR_MODE: "設定 › 隱私的錯誤回報(全 app 一個)", errAsking: "錯誤回報詢問一次一個", errLive: "還沒按的詢問卡(全 app 一張,一天最多一張)" }, "promptslot.js": { SLOT_SHOW_DAY: "左下角手機圖示(全 app 一顆)", SLOT_POP_KEY: "同上(pop 內容照開關與語言建)", SLOT_WHO_HOST: "同上(已登入那步的字,email 晚到原地補)", SLOT_WHO: "同上" },
};
const FIELDS = {
  LIB: { pending: "SID", seq: "GLOBAL 清單請求流水號(丟掉晚到的舊回應)", noNew: "GLOBAL 灰字掛在那一支卡上", cloudWait: "GLOBAL 一次只等一支(換一支就放掉)",
    bbWait: "GLOBAL 綁卡即購買的付款頁(api 每帳號一次一張),跟對話分頁無關" },
  RPT: { pending: "SID", seq: "GLOBAL 清單請求流水號", readSeq: "GLOBAL 閱讀頁請求流水號", turnAt: "TAB", cloudTurn: "TAB", cloudRes: "GLOBAL 每筆帶 rt(那一輪)", noNew: "GLOBAL 灰字掛在框上", noNewSid: "GLOBAL 跟 noNew 一組:框送出的是哪一條(〔查看〕切回去)", poll: "GLOBAL 一次一個輪詢" },
  XP: { pending: "TAB" }, RES: { turn: "TAB", cw: "GLOBAL 一次等一輪,帶 rt" }, BR: { blocks: "TAB", cur: "TAB" },
  UPD: { cloudSid: "SID", turnCloud: "TAB", session: "GLOBAL 更新期間,只由 cloudSid 那一條的結束收", lagCv: "GLOBAL", done: "GLOBAL" },
};
const OBJ_FILE = { LIB: "library.js", RPT: "reports.js", XP: "export.js", RES: "results.js", BR: "browser.js", UPD: "app.js" };
const topNames = (src) => { const out = []; for (const m of src.matchAll(/^(?:let|var) ([^\n]*)/gm)) { let d = 0, cur = ""; const parts = [];
  for (const ch of m[1]) { if ("([{".includes(ch)) d++; else if (")]}".includes(ch)) d--; if (ch === "," && d === 0) { parts.push(cur); cur = ""; continue; } if (ch === ";" && d === 0) break; cur += ch; }
  parts.push(cur); for (const q of parts) { const n = (q.trim().match(/^([A-Za-z_$][\w$]*)/) || [])[1]; if (n) out.push(n); } } return out; };
{ const miss = [];
  for (const f of fs.readdirSync(R).filter((n) => n.endsWith(".js") && !["strings.js", "app.js"].includes(n)).sort())
    for (const n of topNames(read(f))) if (!(MOD_GLOBAL[f] && n in MOD_GLOBAL[f])) miss.push(f + ":" + n);
  ok("其他 renderer 檔的模組層 let／var 都歸類(沒有每輪狀態藏在全 app 一份裡)", miss.length === 0, miss);
  const appVars = topNames(app).filter((n) => /^var /m.test(app) && new RegExp("^var " + n + "\\b", "m").test(app));
  // AS_ST(0.1.70):設定 › 一般的開機自動開啟,系統登入項目的實際狀態,整台電腦一份、不分分頁(同 AWAKE 用 var:setCat 可能先叫到)
  ok("app.js 的 var 也在清單(GLOBAL_OK 或 UPD 欄位表)", appVars.every((n) => n in GLOBAL_OK || n === "UPD" || /^UP|^CS_BOOTED$|^INSTALL_ID|^AWAKE$|^AS_ST$|^THEME$/.test(n)), appVars);
  const fbad = [];
  for (const [O, f] of Object.entries(OBJ_FILE)) {
    const src = read(f), m = src.match(new RegExp("^(?:const|let|var) " + O + " = \\{", "m"));
    if (!m) { fbad.push(O + " 找不到"); continue; }
    let i = m.index + m[0].length - 1, d = 0, j = i; for (; j < src.length; j++) { const c = src[j]; if (c === "{") d++; else if (c === "}") { d--; if (!d) break; } }
    let dd = 0, cur = ""; const keys = [];
    for (const c of src.slice(i + 1, j).replace(/\/\/[^\n]*/g, "")) { if ("([{".includes(c)) dd++; else if (")]}".includes(c)) dd--; if (c === "," && dd === 0) { keys.push(cur); cur = ""; continue; } cur += c; }
    keys.push(cur);
    for (const k of keys.map((x) => (x.trim().match(/^([A-Za-z_$][\w$]*)/) || [])[1]).filter(Boolean)) {
      const cls = FIELDS[O][k];
      if (cls === "TAB" && !tabKeys.includes(O + "." + k)) fbad.push(O + "." + k + " 標 TAB 卻不在 TAB_KEYS");
      if (cls === undefined && /pending|turn|Turn|sid|Sid|seq|wait|Wait/.test(k)) fbad.push(O + "." + k + " 看起來是每輪狀態、沒有歸類");
    }
  }
  ok("每輪模組物件裡看起來是「這一輪」的欄位(pending／turn／sid／seq／wait)都歸類;標 TAB 的真的在 TAB_KEYS", fbad.length === 0, fbad);
  ok("SID 類的收尾只認發起那一條:策略庫〔使用〕、新增報告、更新雲端主機、方案開好那句、掃描／樣本外的「已送出」序號",
    /\(!p\.sid \|\| p\.sid === sessionId\)/.test(read("library.js")) && /libPendingSet\(s\.id, \{ id: s\.id, env, before, sid: at\.sid \}\)/.test(read("library.js")) && /if \(LIB\.pending\.has\(s\.id\)\) LIB\.pending\.get\(s\.id\)\.sid = at\.sid;/.test(read("library.js"))
    && /const mine = \(q\) => !!q && \(!q\.sid \|\| q\.sid === sessionId\);/.test(read("reports.js")) && /RPT\.pending\[env\] = \{ env, before, sid: at && at\.sid \}/.test(read("reports.js"))
    && /if \(UPD\.cloudSid && UPD\.cloudSid !== sessionId\) return;/.test(app) && /UPD\.cloudSid = sid;/.test(app)
    && /planDonePending = sessionId;/.test(app) && /if \(planDonePending && planDonePending === sessionId\) planSayDone\(\);/.test(app)
    && (app.match(/resolve\(ok \? at : false\)/g) || []).length === 2 && !/resolve\(ok \? turnSeq : false\)/.test(app)
    && /CS\.away = \{ sid: T \? T\.sid : sessionId, seq: turnSeqMine \};/.test(ct));
}

// ── 2. 「有沒有回合」的每一處 ──
const strip = (s) => s.replace(/\/\*[\s\S]*?\*\//g, (m) => m.replace(/[^\n]/g, " ")).replace(/(^|[^:"'`\\])\/\/[^\n]*/g, "$1");
const TAB = [   // 眼前這一條(分頁自己的 running;切分頁時整組換)
  ["firstrun.js", /booted: typeof CS_BOOTED !== "undefined" && CS_BOOTED && !!CS\.cur && !csTitle && !running,/, "首開卡畫進眼前那條空著又閒著的對話"],
  ["firstrun.js", /if \(running\) \{ busySendTell\(\); return false; \}/, "首開沒點子的兩顆:切到那一條之後看它自己在不在跑"],
  ["firstrun.js", /^      if \(running\) \{ busySendTell\(\); return; \}$/, "首開第二段的改法鈕:這條在跑就不送"],
  ["app.js", /addEventListener\("click", \(\) => \(running \? stopTurn\(\) : sendDraft\("input"\)\)\)/, "送出鈕＝停止鈕"],
  ["app.js", /if \(running && \$\("ta"\)\.value\.trim\(\)\) \{ busySendTell\(\); return; \}/, "Enter:這條回覆完才能送出"],
  ["app.js", /if \(C && !csTitle && !running && !\(o && o\.force\)\)/, "眼前那條空著又閒著就用它"],
  ["app.js", /const live = running \? \[\.\.\.chatEl\(\)\.childNodes\] : \[\];/, "背景開的那條已在跑:即時那段接在歷史後面"],
  ["app.js", /const gated = !!\$\("ta"\)\.disabled, stop = running && !gated;/, "送出鈕＝停止鈕(雲端沒開好時不出本機回合的停止鈕,QA 0159 #7);is-stop／排隊／aria 都讀 stop"], ["app.js", /if \(!running\) taWaitShow\(false\);/, "輸入框上方那行"],
  ["app.js", /if \(!running \|\| turnStopping\) return;/, "stopTurn"], ["app.js", /if \(!ok && !engineWait && running\)/, "stopTurn 沒送到"],
  ["app.js", /if \(\(!msg && !attachments\.length\) \|\| running\) return;/, "sendDraft"], ["app.js", /if \(\(!msg && !attachments\.length\) \|\| running\) return false;/, "submitMessage"],
  ["app.js", /running = true; turnSeqMine = turnSeq;/, "開跑"], ["app.js", /sugUnsend\(\); running = false;/, "沒送出去"], ["app.js", /^\s*running = false; turnStopping = false; turnUiSync\(\);/, "回合結束"],
  ["app.js", /if \(running === true\) \{ swHeld = \{ from, to \}; return; \}/, "切視角的系統行等這一輪結束"],
  ["app.js", /function canResend\(\) \{ return !running/, "重送"], ["app.js", /if \(running\) \{ busySendTell\(\); return; \}   \/\/ 卡上的鈕回合中照畫/, "錯誤卡的重送"],
  ["app.js", /st\.on = async \(\) => \{ if \(running\) \{ busySendTell\(\); return; \}/, "資料卡的重送"],
  ["app.js", /if \(running\) \{ busySendTell\(\); return Promise\.resolve\(false\); \}/, "綁卡的重送(resendRec):這條在跑就不送"], ["app.js", /^    if \(running\) \{ busySendTell\(\); return; \}$/, "回合失敗卡的鈕(kfShow)"],
  ["app.js", /if \(running\) planDonePending = sessionId; else planSayDone\(\);/, "方案開好了那句不插進眼前這條的串流,記是哪一條"],
  ["app.js", /if \(ph\) withTab\(T, \(\) => \{ running = true; turnSeq\+\+; turnSeqMine = turnSeq;/, "開成分頁時主行程那邊已在跑(手機來的):記成回合中"],
  ["app.js", /const keep = running \? \{ busy, liveBubble,/, "畫歷史時那一條在跑:狀態列與串流泡泡留著"],
  ["chattabs.js", /withTab\(T, \(\) => \{ if \(!running\) \{ running = true; turnSeq\+\+; turnSeqMine = turnSeq; turnFresh\(null\); lastUserTyped = false; lastUserText = ""; lastUserAttachments = \[\]; turnViewCloud = true; \} busyStart\(\); \}\);/, "started:不是這個畫面送出的那一輪也記成回合中(每輪狀態歸零)"],
  ["app.js", /^let running = false;/, "宣告"],
  ["chattabs.js", /\["running", \(\) => running, \(v\) => \{ running = v; \}/, "TAB_KEYS"],
  ["chattabs.js", /function csAway\(\) \{ if \(csTitle \|\| running\)/, "從別處送一句話:眼前這條在跑就另開"],
  ["chattabs.js", /^  if \(running\) return;$/, "查看(csShowRunning):眼前這條在跑就看它"],
  ["chattabs.js", /const lone = order\.length === 1 && [^\n]*!running;/, "只有一條空的:列上不畫分頁"],
  ["chattabs.js", /const lone = CS\.order\.length <= 1 && !csTitle && !running;/, "⌘W 最後一個分頁"],
  ["chattabs.js", /\(T === CS\.loaded \? running : T\.st\.running\)/, "載入中那條讀全域、其他讀它自己那份(csAnyTurn／csTurnCount／csTabRunning／tabRun)"],
  ["chattabs.js", /const was = running;/, "withTab:這一條 running 翻面才重畫共用畫面"], ["chattabs.js", /const flipped = running !== was;/, "同上"],
  ["engine.js", /h\.sessionId === sessionId && running\)/, "安裝失敗留著的那句:那條在跑就只重裝"],
  ["suggest.js", /^\s*if \(running\) return;   \/\/ 停一拍之間又送出了一句/, "托盤:這條又送了一句"],
  ["form.js", /^  if \(running\) \{ formSlot\(el, "form\.busy"\); return; \}/, "澄清表單主鈕:這條對話還在跑就不送,鈕旁邊講一句"], ["suggest.js", /!SUG\.gone && !running && !taComposing\(\)/, "托盤在不在場(眼前這條)"],
];
const ANY = [   // 任何回合(機器層級的鎖;busyOn() = csAnyTurn())
  ["firstrun.js", /libInstalledOf\(s, "local"\) \|\| \(typeof csAnyTurn === "function" && csAnyTurn\(\)\)\)/, "首開付款接續:任何一條在跑就不自動裝(spec §5.3)"],
  ["apikey.js", /const cut = cur === "apikey" && busyOn\(\);/, "移除自帶金鑰會中斷回合"],
  ["app.js", /if \(busyOn\(\)\) \{ busyCut\(null, \(\) => connectNow\(kind, info\)\); return; \}/, "換 AI"], ["app.js", /const stop = \(busyOn\(\) \? \[t\("acct\.out\.busy"\)\]/, "登出"],
  ["app.js", /if \(busyOn\(\)\) \{ busyCut\(b, \(\) => blaveGoNow\(b\)\); return; \}/, "換成 Blave AI"],
  ["app.js", /return cur !== oauthFrom \|\| !!MDL\.connecting \|\| .*\|\| busyOn\(\);/, "blaveMoved:登入回來時任何回合在跑都不換 AI"],
  ["app.js", /mdlAct\(o, rd\); if \(typeof busyOn === "function" && busyOn\(\)\) mdlPaint\(\);/, "模型接入 radio:回合中切換先跳確認框,radio 當場畫回 cur"],
  ["app.js", /function upLocalTurn\(\) \{ try \{ return typeof csAnyTurn === "function" \? csAnyTurn\(\) : running === true;/, "更新會重開 app"],
  ["app.js", /busyLock\(d, csAnyTurn\(\)\)\); \}\); \}/, "刪策略"], ["app.js", /busyLock\(del, csAnyTurn\(\)\); del\.onBusy = \(\) => busyHit\("del"\);/, "刪策略"],
  ["app.js", /if \(csAnyTurn\(\)\) \{ rpcOwed = true; return; \}/, "雲端報告重抓等所有回合結束"],
  ["busy.js", /function busyOn\(\) \{ return typeof csAnyTurn === "function" \? csAnyTurn\(\) : typeof running !== "undefined" && running === true; \}/, "鎖本身"],
  ["busy.js", /if \(!busyOn\(\)\) \{ fn\(\); return; \}/, "停了再做"], ["busy.js", /if \(!busyOn\(\)\) \{ go\(\); return; \}/, "busyCut"], ["busy.js", /const on = busyOn\(\);/, "busySync"],
  ["chattabs.js", /if \(!csAnyTurn\(\)\) return;/, "回覆中的時長每秒進一格"], ["chattabs.js", /function csAnyTurn\(\) \{/, "定義"],
  ["intro.js", /running: \(typeof csAnyTurn === "function" \? csAnyTurn\(\) : typeof running !== "undefined" && running === true\)/, "第一次對話 modal 不在任何回合中彈"],
  ["browser.js", /if \(busyOn\(\)\) \{ clrSay\("br\.set\.busy"\); return; \}/, "清除瀏覽資料:會關掉所有分頁,任何回合都不清(主行程 browser-clear 也是任何回合都拒)"],
  ["market.js", /\(typeof csTitle !== "undefined" && csTitle\) \|\| \(typeof busyOn === "function" && busyOn\(\)\)\) return;/, "首開 B2 替用戶送第一句:任何回合在跑都不送(不開第二輪)"],
  ["reports.js", /if \(!csAnyTurn\(\)\) RPT\.busyTold = false;/, "原因句"], ["trade.js", /busyLock\(d, busyOn\(\)\); d\.onBusy = \(\) => busyHit\("del"\);/, "雲端刪策略"],
  ["errreport.js", /if \(!sid && typeof csAnyTurn === "function" && csAnyTurn\(\)\) return;   \/\/ 剛開 app:不打斷進行中的回合/, "錯誤回報詢問卡(剛開 app 那次):任何回合在跑都不出;回合結束那次只看那一條(tabRun)"],
  ["stratrename.js", /if \(typeof busyOn === "function" && busyOn\(\)\) return "strat\.renameLockTurn";/, "〔改名〕停用:同刪策略,任何回合(機器 rename_strategy 也是任何回合都拒);停用時講原因"],
  ["library.js", /\|\| \(typeof csAnyTurn === "function" && csAnyTurn\(\)\) \|\| LIB\.pending\.size > 0 \|\| !!LIB\.bbWait/, "登入後自動開到買了沒裝那支(spec guest-paid §3.1):任何回合在跑都讓位,不搶畫面"],
];
const LOCAL = [   // 同名但不是回合狀態
  ["app.js", /function phasesPaint\(ol, rows, now, running\)|\[running, rows\.map|tm && running && r\.start|running && i === rows\.length - 1/, "phasesPaint 的參數"],
  ["portfolio.js", /running/, "跑回測的工作狀態(區域變數)"],
  ["trade.js", /function trCtErrKey\(err, running\)|return running \? "ct\.errUpdate"|running = hs === "running"|acts && running \?|trLiveOrderErrs\([^\n]*running, orders|trBookRow\(le, running\)|function trCloseTag\(old, now, running, held\)|return running && old > 0/, "下單程式在跑(參數／區域變數)"],
];
const hits = [];
for (const f of fs.readdirSync(R).filter((n) => n.endsWith(".js") && n !== "strings.js").sort()) {
  strip(read(f)).split("\n").forEach((l, i) => {
    const s = l.replace(/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/g, '""');
    if (/(?<![.\w$])running\b(?!:)/.test(s) || /\bbusyOn\(|\bcsAnyTurn\(\)/.test(s)) hits.push({ f, n: i + 1, l: read(f).split("\n")[i] });
  });
}
const all = TAB.concat(ANY, LOCAL), used = new Set();
const miss = hits.filter((h) => { const e = all.find(([f, re]) => f === h.f && re.test(h.l)); if (e) used.add(e); return !e; });
ok("renderer 每一處讀「有沒有回合」都歸類(眼前這一條 / 任何回合 / 不是回合狀態)— 共 " + hits.length + " 處", miss.length === 0, miss.map((h) => h.f + ":" + h.n + "  " + h.l.trim().slice(0, 140)));
const unusedE = all.filter((e) => !used.has(e)).map(([f, , why]) => f + " " + why);
ok("清單上每一條都還對得到原文", unusedE.length === 0, unusedE);
ok("切換對話、開新對話、從別處送一句話不再上鎖:busy.js 沒有 switch／new／sendAway;sendAway 的入口全走 csSendAway",
  !/\b(switch|new|sendAway):/.test(read("busy.js").slice(read("busy.js").indexOf("const BUSY = {"), read("busy.js").indexOf("};"))) && !/if \(csTitle\) csStartNew\(\);/.test(fs.readdirSync(R).filter((n) => n.endsWith(".js")).map(read).join("\n"))
  && ["intro.js", "capital.js", "export.js", "library.js", "pine-install.js", "newstrategy.js", "reports.js", "versions.js"].every((f) => /csSendAway\(/.test(read(f)) && !/\bsubmitMessage\(/.test(strip(read(f))))
  // handoff.js 0.1.47 起不送話給 agent(app 直接搬),兩條入口都不該出現
  && !/csSendAway\(|\bsubmitMessage\(/.test(strip(read("handoff.js"))));

// ── 3. withTab 的換進換出 ──
{ const core = ct.slice(ct.indexOf("const CS = {"), ct.indexOf("/* ── 機器層級"));
  const sandbox = `let running = false, sessionId = null, csTitle = "", liveBubble = null, chatStick = true, chatTop = 0, busy = null, ACT = null, swLine = null, swHeld = null,
    turnStopping = false, turnStopped = false, engineWait = false, engineAbort = null, engineSeq = 0, lastUserTyped = false, lastUserNote = null, lastUserFind = null, lastUserText = "", lastUserAttachments = [],
    faultShown = false, acctCard = null, creditCards = [], dataCard = null, draft = "", turnFail = null, turnFailSrc = null, turnModel = null, turnGotReply = false, turnErrored = false,
    turnFaulted = false, turnLimit = false, turnChanged = false, turnCap = false, turnBubble = null, turnHadTool = false, turnCards = [], pendingErr = [], turnAiBubbles = [], turnFaultEl = null, turnSeqMine = 0,
    turnDone = false, turnRaw = "", turnAsk = false, turnOwn = null, turnEnv = "local", turnRec = null, turnFromKf = null, tabKf = null,
    SUG = {}, FORM = { live: null }; const recNew = () => ({ mine: false }); const UPD = {}, XP = {}, RES = {}, RPT = {}, BR = { blocks: [], cur: null }, synced = [];
    const document = { createElement: () => ({ hidden: false, className: "" }) }, $ = () => ({ appendChild() {} });
    function turnUiSync() { if (CS.bg) { CS.dirtyUi = true; return; } synced.push(sessionId); }
    ${core}
    ${ct.slice(ct.indexOf("function csAnyTurn() {"), ct.indexOf("function csTurnCount()"))}
    return { CS, withTab, tabBound, tabMake, tabLoad, tabSave, csAnyTurn, synced, get: () => ({ running, sessionId, liveBubble, FORM }), set: (o) => { if ("running" in o) running = o.running; if ("liveBubble" in o) liveBubble = o.liveBubble; if ("FORM" in o) FORM = o.FORM; } };`;
  const X = new Function(sandbox)();
  const A = X.tabMake("desktop-aaaa1111"), B = X.tabMake("desktop-bbbb2222");
  X.CS.cur = A; X.tabLoad(A); X.CS.order = [A.sid, B.sid];
  X.set({ liveBubble: "A-bubble" });
  const inB = X.withTab(B, () => { const s = X.get(); X.set({ running: true, liveBubble: "B-bubble" }); return s; });
  ok("withTab:背景那條換進來時全域是它那份(sid、bubble 沒有沾到眼前那條)", inB.sessionId === B.sid && inB.liveBubble === null && X.CS.bg === false);
  ok("…換回後眼前那條原封不動,背景那條改的存回它自己那份", X.get().sessionId === A.sid && X.get().liveBubble === "A-bubble" && B.st.liveBubble === "B-bubble" && B.st.running === true);
  ok("…背景那條 running 翻面:共用畫面照眼前那條重畫一次", X.synced.length === 1 && X.synced[0] === A.sid);
  X.synced.length = 0; X.withTab(B, () => { X.set({ liveBubble: "B2" }); });
  ok("…沒翻面(背景每秒的計時器):不重畫共用畫面", X.synced.length === 0);
  ok("csAnyTurn:看每一條(背景在跑也算),載入中那條讀全域", X.csAnyTurn() === true && (X.set({ running: false }), X.csAnyTurn()) === true && X.withTab(B, () => X.csAnyTurn()) === true);
  const nested = X.withTab(B, () => X.withTab(A, () => X.get().sessionId) + "|" + X.get().sessionId);
  ok("巢狀:B 裡面再換 A 再換回 B", nested === A.sid + "|" + B.sid && X.get().sessionId === A.sid);
  let fired = null; const cb = X.withTab(B, () => X.tabBound(() => { fired = X.get().sessionId; }));
  cb();
  ok("tabBound:延後才跑的 callback 換回當時那條(B),不是跑的那一刻眼前那條(A)", fired === B.sid && X.get().sessionId === A.sid);
  B.dead = true; fired = null; cb();
  ok("…那條已關掉收掉:不跑", fired === null);
  X.withTab(B, () => X.set({ FORM: Object.assign(X.get().FORM, { live: "B-form" }) }));
  ok("FORM 跟著分頁:背景那條畫的表單存回它自己那份,眼前那條的 FORM 是它自己的空狀態;每個分頁的初值各一份", !!B.st.FORM && B.st.FORM.live === "B-form" && !!A.st.FORM && X.get().FORM === A.st.FORM && X.get().FORM.live === null && A.st.FORM !== B.st.FORM);
}
// ── 3b. 等別的對話用完瀏覽器(tabs.brWait):真的 tabsOnEvent → withTab → actApply,兩條分頁、假時鐘 ──
{ const core = ct.slice(ct.indexOf("const CS = {"), ct.indexOf("/* ── 機器層級")), upTo = (s, a, b) => s.slice(s.indexOf(a), s.indexOf(b, s.indexOf(a)));
  const env = { now: 0, timers: [] }, keys = [...core.matchAll(/^  \["([A-Za-z]\w*)", \(\) =>/gm)].map((m) => m[1]).filter((k) => !["ACT"].includes(k));
  const X = new Function("env", `let ${keys.join(", ")}; const UPD = {}, XP = {}, RES = {}, RPT = {}, BR = { blocks: [], cur: null, tabs: new Map() };
    const Date = { now: () => env.now }, setTimeout = (f, ms) => { env.timers.push({ at: env.now + ms, f }); return env.timers.length; }, clearTimeout = () => {};
    const document = { createElement: () => ({ hidden: false, className: "" }) }, $ = () => ({ appendChild() {} }), STRINGS = { en: { "act.web_read": 1, "act.thinking": 1, "act.need_user_submit": 1, "act.data": 1 } }, t = (k) => k;
    const recNew = () => ({}), turnUiSync = () => {}, tabsQueued = () => {}, busyPin = () => {}, scrollChat = () => {}, brNeedsUser = () => env.need === sessionId, brNeedWhat = () => "submit", brHost = (x) => x, brReg = (x) => x;
    const turnEventIn = (c) => { if (c.type === "tool") actToolStart(c); else if (c.type === "tool_done") actToolDone(c); else if (c.type === "tool_prep") actToolPrep(c); };
    ${core}
    ${upTo(app, "const ACT_HOLD_MS", "/* ── 階段清單(canon")}
    ${upTo(app, "function busySet(", "function busyStart(")}
    ${upTo(ct, "function tabsOf(", "/* 做完不標未讀")}
    const start = (T) => withTab(T, () => { running = true; busy = { el: {}, verb: { textContent: "" }, obj: { textContent: "", classList: { toggle() {} } } }; actReset(); actApply(true); });
    const line = (T) => { const b = T === CS.loaded ? busy : T.st.busy; return b ? b.verb.textContent + (b.obj.textContent ? " " + b.obj.textContent : "") : null; };
    return { CS, tabMake, tabLoad, tabShow: (T) => { tabSave(CS.cur); CS.cur = T; tabLoad(T); }, start, line, on: tabsOnEvent, end: (T) => withTab(T, () => { busy = null; running = false; }), sec: () => { for (const T of CS.tabs.values()) withTab(T, () => actApply()); } };`)(env);
  const pass = (ms) => { for (let left = ms; left > 0; left -= 100) { env.now += 100; const due = env.timers.filter((x) => x.at <= env.now); env.timers = env.timers.filter((x) => x.at > env.now); due.forEach((x) => x.f()); if (env.now % 1000 === 0) X.sec(); } };
  const A = X.tabMake("desktop-aaaa1111"), B = X.tabMake("desktop-bbbb2222"); X.tabLoad(A); X.CS.cur = A; X.start(A); X.start(B);
  const tool = (T, id, kind, obj) => X.on({ sid: T.sid, type: "tool", id, kind, kind_obj: obj }), done = (T, id) => X.on({ sid: T.sid, type: "tool_done", id }), wait = (T, on) => X.on({ sid: T.sid, type: "browser_wait", on }), WAIT = "tabs.brWait", READ = "act.web_read forum.example", g = {};
  env.need = A.sid; pass(2000);
  wait(B, true); g.first = X.line(B); tool(B, "b1", "web_read", "forum.example"); pass(3000); g.tool = X.line(B); X.on({ sid: B.sid, type: "tool_prep", tool: "Bash" }); tool(B, "b2", "data", "BTC"); pass(3000); done(B, "b2"); pass(2000); g.more = X.line(B); g.other = X.line(A);
  ok("等別的對話用完瀏覽器:同一輪再來的工具通知、每秒的重畫都蓋不掉它;別條分頁照自己的", g.first === WAIT && g.tool === WAIT && g.more === WAIT && g.other === "act.need_user_submit", g);
  X.tabShow(B); pass(2000); g.b = X.line(B); X.tabShow(A); pass(2000); g.a = X.line(A); X.tabShow(B); pass(1000); g.back = X.line(B);
  ok("…切到別的對話再切回來:還是這句,別條的字沒有沾到", g.b === WAIT && g.a === "act.need_user_submit" && g.back === WAIT, g);
  wait(B, false); g.got = X.line(B); pass(3000); g.still = X.line(B);
  ok("…輪到了:當下換回正在讀,之後不再出現", g.got === READ && g.still === READ, g);
  done(B, "b1"); pass(2000); wait(B, true); tool(B, "b3", "web_read", "forum.example"); pass(2000); g.w2 = X.line(B); done(B, "b3"); X.on({ sid: B.sid, type: "tool_prep", tool: "Bash" }); wait(B, false); pass(3000); g.late = X.line(B);
  ok("…等到逾時(或拿著的那條被停掉):句子收掉,舊版 tool_prep(維持前一個字)也不會把它帶回來", g.w2 === WAIT && g.late !== WAIT && !!g.late, g);
  X.start(B); wait(B, true); pass(2000); g.w3 = X.line(B); X.end(B); pass(2000); X.start(B); g.fresh = X.line(B); wait(B, false); tool(B, "b4", "web_read", "forum.example"); pass(2000); g.next = X.line(B);
  ok("…等的那一輪自己被停掉:下一輪從頭開始,不留這句", g.w3 === WAIT && g.fresh === "act.thinking" && g.next === READ, g);
}
ok("事件照 sid 找分頁:turn-event／turn-end／瀏覽器事件都經 withTab;沒開著的只記清單狀態", /function tabsOnEvent\(c\) \{[\s\S]*?withTab\(T, \(\) => turnEventIn\(c\)\);/.test(ct) && /window\.blave\.onTurnEvent\(tabsOnEvent\);/.test(ct)
  && /const pre = withTab\(T, \(\) => turnEndPre\(r\)\);[\s\S]*?await window\.blave\.detectAgents\(\)[\s\S]*?withTab\(T, \(\) => turnEndPost\(r, pre, d\)\)/.test(ct)
  && /onBrowserEvent\(\(ev\) => \{ const T = [^\n]*CS\.tabs\.get\(ev\.session_id\)[^\n]*withTab\(T, \(\) => brOnEvent\(ev\)\)/.test(read("browser.js")));
ok("submitMessage:進門抓住分頁,每一個 await 之後都換回它再動(ensureEngine／engineState／附件兩層／sendMessage;多一個 await 就紅,要補 inT)",
  /const T = CS\.loaded, inT = \(fn\) => withTab\(T, fn\);/.test(app) && (strip(app.slice(app.indexOf("async function submitMessage("), app.indexOf("/* ── A′ 的標示"))).match(/\bawait /g) || []).length === 5
  && /const step1 = inT\(/.test(app) && /return inT\(\(\) => \{\n\s*if \(es && typeof engOnState/.test(app) && /const r = await window\.blave\.sendMessage\(payload\);\n\s*return inT\(/.test(app));
ok("延後才跑的回合計時器都捕住分頁:狀態列每秒、動詞停留、當下動作、托盤停一拍",
  /busy\.timer = setInterval\(tabBound\(/.test(app) && /ACT\.timer = setTimeout\(tabBound\(/.test(app) && /b\.subTimer = setTimeout\(tabBound\(subApply\)/.test(app) && /SUG\.timer = setTimeout\(tabBound\(/.test(read("suggest.js"))
  && /stratRefresh\(true\)\.catch\(\(\) => \{\}\)\.then\(tabBound\(/.test(app));
ok("共用畫面背景期間不畫:捲動、讀屏、送出鈕、托盤;輸入框的字放回那個分頁自己的草稿", /if \(typeof tabBg === "function" && tabBg\(\)\) return;   \/\/ 背景分頁的事件:捲動容器/.test(app) && /function srSay\(text\) \{ if \(tabBg\(\)\) return;/.test(app)
  && /if \(tabBg\(\)\) \{ CS\.dirtyUi = true; return; \}   \/\/ 送出鈕/.test(app) && /function sugPaint\(\) \{\n  if \(typeof tabBg === "function" && tabBg\(\)\) return;/.test(read("suggest.js")) && /if \(tabBg\(\)\) \{   \/\/ 背景分頁:輸入框是眼前那條的/.test(app));
// 設計稽核(v037-tabs-design-audit)P2 的落點
{ const css = read("app.css");
  ok("tick 建元素就帶目前那一格(重畫不閃);減少動態固定第 3 格亮;排隊是 8×2 短劃不是 tick", /const tabsTickK = \(\) => \(reducedMotion\(\) \? "2" : String\(tabsK\)\);/.test(ct) && /k\.className = "tab-ticks"; k\.dataset\.k = tabsTickK\(\);/.test(ct)
    && /d\.className = "tab-dash";/.test(ct) && !/is-queued/.test(ct + css) && css.includes(".tab-dash { display: block; width: 8px; height: 2px; background: var(--ink-3); }"));
  ok("tick 間距 4、亮格 ink、暗格 .2", css.includes(".tab-ticks { display: flex; gap: var(--space-4); align-items: center; }") && /\.tab-ticks i \{[^}]*background: var\(--ink\); opacity: \.2; \}/.test(css));
  ok("+N:有一條真的在跑才放 tick,全是排隊放短劃", /sts\.includes\("run"\) \? tabsLead\("run"\) : run \? tabsLead\("queued"\) : null/.test(ct));
  ok("歷史搜尋格的焦點是灰階框(不吃系統強調色)", css.includes(".cs-search:focus { outline: none; border-color: var(--ink); }"));
  ok("歷史列:等你回覆／沒做完／做完還沒看接「· 時間」(mono)", /if \(st\.kind !== "run" && st\.kind !== "queued"\) \{ item\.classList\.add\("is-attn"\); const at = document\.createElement\("span"\); at\.className = "mono"; at\.textContent = csTime\(m\.last\); meta\.append\(" · ", at\); \}/.test(app));
  ok("分頁名稱(讀屏)不帶會凍住的時長;tooltip 每秒跟著跳、Esc 隨時收得掉;tooltip 在分頁本體下方 6、+N 選單在灰底下方 8", /const word = st === "run" \? t\("tabs\.st\.running"\) : tabsStateWord\(T, st\);/.test(ct) && /tabsTipTick\(\);\n\}, 1000\);/.test(ct)
    && /window\.addEventListener\("keydown", \(e\) => \{\n  if \(e\.key !== "Escape" \|\| e\.isComposing \|\| e\.keyCode === 229\) return;\n  const tip = \$\("tabs-tip"\); if \(!tip \|\| tip\.hidden\) return;\n  tip\.hidden = true; tip\.dataset\.off = "1"; e\.preventDefault\(\); e\.stopPropagation\(\);\n\}, true\);/.test(ct) && css.includes(".tabs-tip { top: 46px;") && css.includes(".cs-menu { position: absolute; z-index: 9; top: 48px;"));
}
// 程式稽核 s2 P3
ok("+N 選單開著:每秒只換時長字,不重建(焦點不掉);整列重建時照 sid 把焦點還回分頁或選單列", /if \(!\$\("cs-menu"\)\.hidden\) tabsMenuTick\(\);/.test(ct) && /function tabsMenuTick\(\) \{/.test(ct)
  && /it\.dataset\.sid = sid;/.test(ct) && /function tabsPaint\(\) \{[\s\S]{0,900}try \{ tabsPaintIn\(bar\); \}\n  finally \{\n    if \(fSid\)/.test(ct));
ok("結果卡:那一輪的分頁還開著就到它的容器裡找落點(背景分頁沒有回覆文字的那一輪也出卡)", /const T = typeof CS !== "undefined" && rt\.sid \? CS\.tabs\.get\(rt\.sid\) : null;\n  if \(T && T\.el\) return withTab\(T, \(\) => resHostIn\(rt\)\);/.test(read("results.js")));
ok("送出第一句就存分頁記憶,並重畫分頁(分頁上的標題是建元素時寫的,不重畫就停在「新對話」)", /csRemember\(\); if \(CS\.loaded\) CS\.loaded\.title = csTitle; tabsSave\(\); tabsPaint\(\); \}/.test(app));
// 分頁上的標題是建元素時寫進去的:每一處改標題(csTitle／T.title)的函式都要自己重畫分頁,或只是存取同步。列舉,多一處沒歸類就紅
{ const SITES = { csPaintHistory: "畫回舊對話:同函式尾 tabsPaint()", submitMessage: "第一句:同一行 tabsPaint()", tabSave: "存回分頁自己那份,不改畫面", tabMake: "建新分頁的初值", tabsPhoneTitle: "手機那句是第一句:同函式尾 tabsPaint()", "(top)": "TAB_KEYS 的寫入器(切分頁整組換,隨後 tabShow 重畫)" };
  const fnOf = (src, idx) => { const m = [...src.slice(0, idx).matchAll(/^(?:async )?function (\w+)\(/gm)].pop(); return m ? m[1] : "(top)"; };
  const hits = []; for (const [f, src] of [["app.js", app], ["chattabs.js", ct]]) { const ss = strip(src); for (const m of ss.matchAll(/(?:^|[^\w.])(?<!let )(csTitle|T\.title|CS\.loaded\.title|T\.st\.csTitle) = (?!=)/gm)) hits.push(f + ":" + fnOf(ss, m.index)); }
  const bad = hits.filter((h) => !(h.split(":")[1] in SITES)), unused = Object.keys(SITES).filter((k) => !hits.some((h) => h.endsWith(":" + k)));
  ok("改標題的每一處(" + hits.length + ")都歸類;畫回舊對話那支尾端重畫", hits.length >= 4 && !bad.length && !unused.length && /T\.title = csTitle; csRenderHead\(\); scrollChat\(true\);\n  if \(typeof tabsPaint === "function"\) tabsPaint\(\);/.test(app), { hits, bad, unused }); }
ok("queue_cancel 只由主行程記一次;排隊中按停止畫面不記", /if \(!\(T && T\.queued\)\) trackFeature\("chat_stop"\);/.test(app) && !/trackFeature\("queue_cancel"\)/.test(fs.readdirSync(R).filter((n) => n.endsWith(".js")).map(read).join("\n")));
// 整合稽核 P3:分頁 tooltip 開著按 Esc 只收 tooltip,不讓 app.js escTop(document 冒泡)再關一層;沒開不攔。
// 把 chattabs.js 那一支監聽原樣拿出來,掛到假的 window／document,照真的順序派送(window capture → document → window 冒泡,stopPropagation 就停)
{ const m = ct.match(/\/\/ Esc 收 tooltip[^\n]*\n([\s\S]*?)\n\$\("cs-more"\)/);
  const run = (shown) => {
    const L = [], reg = (node) => (type, fn, cap) => L.push({ node, type, fn, cap: cap === true || !!(cap && cap.capture) });
    const tip = { hidden: !shown, dataset: {} }; let escTop = 0;
    L.push({ node: "document", type: "keydown", cap: false, fn: (e) => { if (e.key === "Escape") { escTop++; e.preventDefault(); } } });
    new Function("window", "document", "$", m ? m[1] : "")({ addEventListener: reg("window") }, { addEventListener: reg("document") }, (id) => (id === "tabs-tip" ? tip : null));
    let stop = false; const e = { key: "Escape", keyCode: 27, isComposing: false, preventDefault() {}, stopPropagation() { stop = true; } };
    for (const [node, cap] of [["window", true], ["document", true], ["document", false], ["window", false]]) {
      for (const x of L) if (!stop && x.node === node && x.cap === cap && x.type === "keydown") x.fn(e);
      if (stop) break;
    }
    return { tipHidden: tip.hidden, escTop };
  };
  const a = m && run(true), b = m && run(false);
  ok("分頁 tooltip 開著:Esc 只收 tooltip、escTop 收不到這一下;沒開時 Esc 照給 escTop", !!m && a.tipHidden && a.escTop === 0 && b.escTop === 1, { a, b });
}
// ── 分頁列蓋在 52px 拖曳條(.ws-bar,drag)底下:只有 button/textarea/input/a 有全域 no-drag,其他可點的元素自己要帶,
//    否則打包版點下去變成拖視窗(開發版看不出來;開窗段測不到 drag region,只能靜態查)。
//    列舉:#cs-head 裡的靜態元素 + chattabs.js 每個函式裡 createElement 出來、掛了 click／auxclick／mousedown 的元素
{ const css = read("app.css"), html = read("index.html"), js = ["chattabs.js", "app.js"].map(read).join("\n");
  const NATIVE = new Set(["button", "textarea", "input", "a"]);
  const noDrag = [];
  for (const m of css.matchAll(/([^{}]+)\{[^}]*-webkit-app-region: no-drag/g)) for (const sel of m[1].replace(/\/\*[\s\S]*?\*\//g, "").split(",")) noDrag.push(sel.trim().split(/\s+/).pop());
  const covered = (cls) => noDrag.includes("." + cls);
  const clickable = [];
  const head = html.slice(html.indexOf('<div class="chat-head" id="cs-head">'), html.indexOf('id="tabs-tip"'));
  for (const m of head.matchAll(/<(\w+) class="([^"]+)"(?: id="([\w-]+)")?/g)) {
    const [, tag, cls, id] = m;
    if (id && new RegExp('\\$\\("' + id + '"\\)\\.addEventListener\\("(click|auxclick|mousedown)"').test(js)) clickable.push({ where: "index.html#" + id, tag, cls: cls.split(" ")[0] });
  }
  for (const fn of ct.split(/\nfunction /)) {
    const made = {};
    for (const m of fn.matchAll(/(?:const|let) (\w+) = document\.createElement\("(\w+)"\); \1\.className = "([\w-]+)/g)) made[m[1]] = { tag: m[2], cls: m[3] };
    for (const m of fn.matchAll(/\b(\w+)\.addEventListener\("(click|auxclick|mousedown)"/g)) if (made[m[1]]) clickable.push({ where: "chattabs.js " + fn.slice(0, fn.indexOf("(")), ...made[m[1]] });
  }
  const bad = clickable.filter((c) => !NATIVE.has(c.tag) && !covered(c.cls));
  ok("列舉到分頁列的可點元素(分頁、×、☰ 提示、+N、新對話都在)", ["tab", "tab-x", "cs-hint", "cs-more", "cs-btn"].every((c) => clickable.some((x) => x.cls === c)), clickable);
  ok("分頁列裡不是 button/textarea/input/a 的可點元素都帶 no-drag(不然打包版點不動)", bad.length === 0, bad);
  ok("分頁與 × 的熱區(× 往上伸進透明上框的 ::after)帶 no-drag;+N 選單整塊也是", covered("tab") && covered("tab-x") && noDrag.includes(".tab-x::after") && covered("cs-menu"));
}
// ── 分頁列版面(spec §13 v5b-height;幾何本身在 check_shell_tabs_strip.js 開窗量)──
{ const css = read("app.css"), trcss = read("trade.css");
  // 13.6 收進 +N:把 chattabs.js 的 tabsLayout 原文切出來跑。標題都長時(自然寬 180)avail = 欄寬 − 左框 1 − ☰ 44 − ＋ 44
  const m = ct.match(/\nconst TABS_MIN = [^\n]*\n(function tabsLayout\([\s\S]*?\n\})/), c = ct.match(/\nconst TABS_MIN = [^\n]*/);
  const lay = m && new Function(c[0] + "\n" + m[1] + "\nreturn { tabsLayout, TABS_MIN, TABS_MIN_SEL };")();
  const run = (cw, nats, sel) => { const order = nats.map((_, i) => "s" + i); const mins = nats.map((n, i) => (i === sel ? lay.TABS_MIN_SEL : Math.min(n, lay.TABS_MIN)));
    const L = lay.tabsLayout(cw - 1 - 88, order, "s" + sel, mins, 44); return { shown: L.shown.map((s) => +s.slice(1)), hidden: L.hidden.length }; };
  const long = (n) => Array(n).fill(180);
  const cap = lay && [[720, 9, 8], [452, 5, 4], [336, 3, 2]].map(([cw, all, more]) => [cw, run(cw, long(all), 0), run(cw, long(all + 1), 0), all, more]);
  ok("13.6 容量(長標題):720 放 9／10 個時 8＋N;452 放 5／4＋N;336 放 3／2＋N", !!lay && cap.every(([, a, b, all, more]) => a.shown.length === all && !a.hidden && b.shown.length === more && b.hidden === all + 1 - more), cap);
  ok("13.6 短標題放更多:452 六個自然寬 40 全放;選中最窄是 112 不是 60(六個長標題 452 放不下;選中那格自然寬 40 也算 112,七個就放不下)", !!lay && run(452, Array(6).fill(40), 0).shown.length === 6 && run(452, long(6), 0).hidden > 0 && run(452, Array(7).fill(40), 0).hidden > 0);
  ok("13.6 分頁之間的 2 也算進去:最窄加總剛好等於 avail 時(沒算間距)放不下", !!lay && lay.tabsLayout(112 + 60 * 4, ["a", "b", "c", "d", "e"], "a", [112, 60, 60, 60, 60], 44).hidden.length > 0
    && lay.tabsLayout(112 + 60 * 4 + 8, ["a", "b", "c", "d", "e"], "a", [112, 60, 60, 60, 60], 44).hidden.length === 0);
  const back = lay && run(452, long(8), 7);
  ok("13.6 選中的落在後面:列上前 3 個＋它,它在列尾", !!lay && back.shown.join() === "0,1,2,7", back);
  ok("13.6 量自然寬:選中一律最窄 112(標題短也一樣);其他 min(自然寬, 有手機記號 82(mchat-phone-surfaces §1 V1)／其他 60),寫在 min-width;+N 比 44 寬就照實寬重算", /const mins = nat\.map\(\(n, i\) => \(order\[i\] === curSid \? TABS_MIN_SEL : Math\.min\(n, tabsPhone\(CS\.tabs\.get\(order\[i\]\)\) \? TABS_MIN_PHONE : TABS_MIN\)\)\);/.test(ct)
    && /el\.style\.minWidth = mins\[i\] \+ "px";/.test(ct) && /const mw = \$\("cs-more"\)\.offsetWidth; if \(mw > 44\) L = tabsLayout\(avail, order, curSid, mins, mw\);/.test(ct) && !/128|\/ 90\)/.test(ct.slice(ct.indexOf("function tabsLayout"), ct.indexOf("function tabsPaint("))));
  ok("13.4 沒選中、寬不到 88 就不出 ×(本來就短的也一樣);被縮過的另加 narrow(淡出)", /if \(w < TABS_NARROW\) \{ el\.classList\.add\("nox"\); if \(w < Number\(el\.dataset\.nat\) - 1\) el\.classList\.add\("narrow"\); \}/.test(ct) && css.includes(".cs-tabs .tab.nox .tab-x { display: none; }") && !css.includes(".tab.narrow .tab-x"));
  ok("13.6 凍寬只走滑鼠(× 與中鍵);鍵盤 Delete／⌘W 不凍;離開分頁列、拉寬欄、開新分頁放掉", (ct.match(/tabsFreeze\(\); tabsClose\(T\);/g) || []).length === 2 && !/tabsFreeze\(\)[^\n]*Delete|Delete[^\n]*tabsFreeze/.test(ct)
    && /\$\("cs-tabs"\)\.addEventListener\("mouseleave", \(\) => \{ if \(CS\.freeze\) \{ CS\.freeze = null; tabsPaint\(\); \} \}\);/.test(ct) && /CS\.barW = w; CS\.freeze = null; tabsPaint\(\);/.test(ct) && /function tabsAdd\(T\) \{ CS\.freeze = null;/.test(ct));
  // 高度只看三個變數(設計師還可能再調):列 52 = 拖曳 + 透明上框 + 本體;其他高度全由它們推,分頁區塊裡不准再寫死
  const blk = css.slice(css.indexOf("/* ── 對話分頁列"), css.indexOf(".tabs-tip { top:"));
  ok("高度兩變數:本體 --tabs-body 28、熱區補 --tabs-reach 8(上下透明框);分頁置中在列裡;分隔線 16 置中;☰／＋／+N 置中", /--tabs-body: 28px; --tabs-reach: 8px;/.test(blk)
    && /\.cs-tabs \{[^}]*align-items: center; gap: var\(--space-2\);/.test(blk) && /height: calc\(var\(--tabs-body\) \+ 2 \* var\(--tabs-reach\)\); padding: 0 var\(--space-12\);\s*border: solid transparent; border-width: var\(--tabs-reach\) 0; background-clip: padding-box;/.test(blk)
    && /top: calc\(\(100% - 16px\) \/ 2\); height: 16px;/.test(blk) && /top: calc\(50% - 14px\); height: 28px;/.test(blk)
    && !/tabs-top|tabs-pad-b|tabs-drag|padding-top: calc/.test(blk) && !/(?<![-\w])height: (46|44|36)px|\btop: (6|13|16)px|inset: -12px/.test(blk)
    && /const TABS_MIN = 60, TABS_MIN_SEL = 112, TABS_MIN_PHONE = 82, TABS_NARROW = 88, TABS_GAP = 2;/.test(ct));
  ok("× 不佔位、不墊底色:絕對定位在本體尾端(z 1,焦點環 z 2 在它上面);滑過或焦點時標題尾端淡出到 × 左緣;最窄的分頁不畫「…」改淡出 8;熱區 ::after 上下伸進透明框(32×44)", /\.tab-x \{ position: absolute; z-index: 1; right: 0; top: 0; bottom: 0; width: 32px;[^}]*visibility: hidden; \}/.test(blk) && !/\.tab-x \{[^}]*background/.test(blk) && !/tabs-bg/.test(css + trcss)
    && /\.cs-tabs \.tab:not\(\.nox\):is\(:hover, :focus-visible\) \.tab-t \{ text-overflow: clip;[^\n]*\n  -webkit-mask-image: linear-gradient\(90deg, #000 calc\(100% - 32px\), transparent calc\(100% - 20px\)\);/.test(blk)
    && blk.includes(".cs-tabs .tab.narrow .tab-t { text-overflow: clip;\n  -webkit-mask-image: linear-gradient(90deg, #000 calc(100% - 8px), transparent);") && /\.cs-tabs \.tab:focus-visible::before \{ content: ""; position: absolute; z-index: 2;/.test(blk)
    && !/padding-right: 32px|el\.style\.width = ws\[i\]/.test(blk + ct) && blk.includes(".tab-x::after { content: \"\"; position: absolute; left: 0; right: 0; top: calc(0px - var(--tabs-reach)); bottom: calc(0px - var(--tabs-reach)); }")
    && blk.includes(".cs-tabs .tab:hover .tab-x, .cs-tabs .tab:focus-visible .tab-x { visibility: visible; }") && !/\.tab-x \{[^}]*flex: none/.test(blk));
  // 列舉:分頁列區塊與切換鈕(共用 segment 配方)裡每個往外伸的 ::before／::after(top／bottom／inset 為負、calc(0px - …)、min(0px, …)),
  //       自己都要在 no-drag 清單裡(偽元素不繼承 app-region;伸出元素外的那段蓋在拖曳條上就點不動)。加一個往外伸卻沒帶的就紅
  { const strip = (x) => x.replace(/\/\*[\s\S]*?\*\//g, "");
    const seg = (css.match(/:is\(\.cn-lang[^{]*\) > button::before \{[^}]*\}/) || [""])[0];
    const nd = new Set(); for (const m of strip(css + trcss).matchAll(/([^{}]+)\{[^}]*-webkit-app-region: no-drag/g)) for (const x of m[1].split(",")) nd.add(x.trim());
    const last = (x) => x.trim().split(/\s+/).pop(), ndLast = new Set([...nd].map(last));
    const out = []; for (const m of strip(blk).matchAll(/([^{}]+)\{([^}]*)\}/g)) {
      if (!/(?:^|;)\s*(?:top|bottom|inset): (?:-|calc\(0px - |min\(0px)/.test(m[2])) continue;
      for (const x of m[1].split(",").map((y) => y.trim())) if (/::(before|after)$/.test(x)) out.push(x);
    }
    if (/(?:top|bottom): min\(0px/.test(seg)) out.push("segment > button::before");
    const bare = out.filter((x) => x === "segment > button::before" ? !/-webkit-app-region: no-drag/.test(seg) : !ndLast.has(last(x)));
    ok("往外伸的熱區偽元素(" + out.length + " 個)都帶 no-drag", out.length >= 2 && bare.length === 0, { out, bare }); }
  ok("焦點環 ::before:2px --focus-ring 畫在本體內、四角 --radius-sm,只在 focus-visible", /\.cs-tabs \.tab:focus-visible::before \{ content: ""; position: absolute; z-index: 2; inset: 0; box-shadow: inset 0 0 0 2px var\(--focus-ring\); border-radius: var\(--radius-sm\); pointer-events: none; \}/.test(blk)
    && /\.cs-tabs \.tab:focus-visible \{ outline: none; \}/.test(blk) && !/\.tab:hover::before/.test(blk));
  ok("選中:本體填對話底色、四角正圓 --radius-sm(外緣垂直半徑多 reach)、600;不往下接對話;沒有捲動浮線", blk.includes('.cs-tabs .tab[aria-selected="true"] { background-color: var(--surface-card); color: var(--ink); font-weight: 600;\n  border-radius: var(--radius-sm) / calc(var(--radius-sm) + var(--tabs-reach)); }')
    && !/is-scrolled|box-shadow: 0 1px 0/.test(css.slice(css.indexOf(".chat-head {"), css.indexOf(".tabs-tip { top:"))) && !/chatEdge|is-scrolled/.test(app));
  ok("+N 不畫 ▾(aria-haspopup／expanded 給讀屏)", !/cv7/.test(ct.slice(ct.indexOf("function tabsMorePaint"), ct.indexOf("function tabsMenuPaint"))) && /aria-haspopup="menu"/.test(read("index.html")));
  ok("雲端:分隔線改墊 bg-body", trcss.includes('html[data-env="cloud"] .cs-tabs .tab:not([aria-selected="true"]):has(+ .tab:not([aria-selected="true"]))::after { background: var(--bg-body); }'));
  ok("切換鈕:格 36×24(軌 28,跟分頁同高)、圖示 14、記號 3／5、出事短劃 5;熱區溢出段在共用配方帶 no-drag", /\.envsw button \{[^}]*width: 36px; height: 24px;/.test(trcss) && /\.envsw-ic \{ flex: none; width: 14px; height: 14px;/.test(trcss)
    && /\.envsw \.run-dot, \.envsw \.dot \{ position: absolute; top: 3px; right: 5px;/.test(trcss) && trcss.includes(".envsw .dot.bad { top: 5px; }")
    && /> button::before \{\s*content: ""; position: absolute; left: 0; right: 0;\s*top: min\(0px, calc\(\(100% - 44px\) \/ 2\)\); bottom: min\(0px, calc\(\(100% - 44px\) \/ 2\)\);\s*-webkit-app-region: no-drag;/.test(css));
  ok("減少動態:☰／＋／提示／+N 搬到 ::before 的底色過渡也關掉(全域 * 管不到偽元素)", /@media \(prefers-reduced-motion: reduce\) \{[^}]*\}\n  \.chat-head:has\(#cs-tabs\) \.cs-btn::before, \.cs-hint::before, \.cs-more::before \{ transition: none; \}/.test(css));
  ok("列底同中欄頂帶:本機 bg-body、雲端 surface-muted;雲端滑過墊 bg-body;本機收合邊條也畫 52 頂段", /\.chat-head \{[^}]*background: var\(--bg-body\);/.test(css) && trcss.includes('html[data-env="cloud"] .chat-head { background: var(--surface-muted); }')
    && /html\[data-env="cloud"\] \.cs-more:hover::before, html\[data-env="cloud"\] \.cs-more\.on::before,/.test(trcss) && trcss.includes("html.ws-cc .chat-strip { background: linear-gradient(var(--bg-body) 52px, var(--surface-card) 52px); }"));
}
// ── 主行程直接送 turn-event 的(不經 sendTurn 補 sid)都要自己帶 sid:不帶會落到眼前那條(tabsOf(undefined) = CS.cur),背景分頁的圖當下不出 ──
{ const main = fs.readFileSync(path.join(R, "..", "main.js"), "utf8");
  const direct = [...main.matchAll(/\.send\("turn-event", \{([^\n]*)/g)].map((m) => m[1]);
  ok("main.js 直接送的 turn-event(" + direct.length + " 處)都帶 sid", direct.length >= 1 && direct.every((l) => /\bsid: /.test(l)), direct);
  ok("…聊天圖那一則 sid 就是它的 session_id", /type: "image", session_id: j\.session_id, sid: j\.session_id,/.test(main)); }
console.log(red ? `\n${red} 紅` : "\nALL PASS");
process.exit(red ? 1 : 0);
