// 要真的排出來才驗得到的版面(vm 假 DOM 沒有版面):用隨包的 Electron 開真的 index.html + CSS,
// window.blave 換成假的(不起主行程、不碰 workspace、不連網),經真的函式畫,量位置。
// 聊天泡泡(addMsg):
//   ① 貼一段 120 字沒有斷點的 token(金鑰、網址、路徑)→ 泡泡不超出聊天欄、內容不溢出泡泡
//   ② 一般中文與英文不因此在奇怪的地方斷:英文只在空白處換行、短中文一行
//   ③ 對照:把泡泡的 overflow-wrap 蓋回 normal,①要壞(證明量得到那個 bug)
// 文字鈕 .btn-quiet(spec-desktop-settings-cleanup §0):
//   ④ 關於的「服務條款 · 隱私權政策」、隱私頁的「隱私權政策」:字的左緣 = 內容欄起點(關於那一行 #set-up-line 的左緣)
//   ⑤ 對照:把 UA 的左右 padding 蓋回去,④要壞
// 左下角一列(spec sidebar-conversion §4.3):⑫ zh／en × 180／236／400 放不放得下、手機讓位
// 設定 modal 方案 B(spec settings-modal-b-2026-10-24):
//   ⑥ S7/S15 分類欄:目前項底色 = --surface-muted、hover 用的 --surface-row-hover 跟它不同(亮暗都量);視覺高 34、每一顆可點高 44、相鄰相接不重疊(鈕距 10);矮視窗分類欄自己捲
//   ⑦ S8 「一般」三組:組內 8、組間 32;「關於」緊接防睡那組、隔 32(不釘底)
//   ⑧ S9 每一類第一行字到內容區頂端 16–23(資料來源空清單時以前是 40)
//   ⑨ 0.1.39 驗收熱區(☰、迴紋針、送出、托盤 ×)⑩ 聊天欄寬度縮放後還原 ⑪ ＋ 不疊空分頁、換語言分頁名跟著換
// ⑰ 錯誤回報卡熱區與 1024×680 展開後鈕列看得到 ⑱ 手機配對商店鈕熱區 ⑲ 優化 › 部位大小:〔套用金額〕各狀態熱區、補救連結、窄版右緣對齊
// 跑法:node tests/check_shell_layout.js(找不到 shell/node_modules 的 Electron 就 SKIP)
const path = require("path"), fs = require("fs");
const SHELL = path.join(__dirname, "..", "shell");
const GATE = require("./_electron_gate");

if (!process.versions.electron) {
  const bin = GATE.bin(SHELL);
  if (!bin) { process.exit(0); }
  const r = require("child_process").spawnSync(bin, [__filename], { stdio: "inherit", env: { ...process.env, ELECTRON_ENABLE_LOGGING: "" } });
  process.exit(r.status == null ? 1 : r.status);
}

const { app, BrowserWindow } = require("electron");
const os = require("os");
app.setPath("userData", fs.mkdtempSync(path.join(os.tmpdir(), "blave-bubble-")));
const STUB = `window.blave = new Proxy({}, { get: (_, k) => typeof k !== "string" ? undefined
  : k.startsWith("on") ? () => {} : k === "tradeLabels" ? () => {}
  : async () => ({ getLocale: "zh-TW", loadConnection: { kind: "claude" }, detectAgents: { claude: { installed: true, loggedIn: true }, codex: { installed: false } },
      listStrategies: [], listSessions: [], loadSession: [], loadSessionImages: [], updateState: { phase: "idle", current: "0.0.0" },
      telemetryGet: true, telemetryInstallId: "a3f9c2e1-7b04-4d6e-9e21-5c0b8d4f1a77" })[k] });`;
const TOKEN = "BINANCE_API_KEY=" + "FAKE_not_a_real_key_".repeat(6).slice(0, 104);   // 120 字、沒有任何斷點
const EN = "Please check whether the strategy still holds after the funding rate flipped negative last week and tell me what changed";
let red = 0; const ok = (n, c, why) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || !why ? "" : "  ← " + why)); if (!c) red++; };

app.whenReady().then(async () => {
  if (app.dock) app.dock.hide();
  const pre = path.join(app.getPath("userData"), "stub.js"); fs.writeFileSync(pre, STUB);
  const w = new BrowserWindow({ width: 1024, height: 760, show: false, webPreferences: { offscreen: true, preload: pre, contextIsolation: false, sandbox: false } });
  await w.loadFile(path.join(SHELL, "renderer", "index.html"));
  await new Promise((r) => setTimeout(r, 1200));
  const measure = (text) => w.webContents.executeJavaScript(`(() => {
    const el = addMsg("you", ${JSON.stringify(text)}), b = el.querySelector(".bubble"), sc = $("chat-scroll");
    const br = b.getBoundingClientRect(), sr = sc.getBoundingClientRect(), tn = b.firstChild;
    // 每一個字的列位置:換列發生在哪一個字前面
    const breaks = []; let top = null;
    for (let i = 0; i < tn.length; i++) { const rg = document.createRange(); rg.setStart(tn, i); rg.setEnd(tn, i + 1); const r = rg.getClientRects()[0]; if (!r) continue;
      if (top != null && r.top > top + 2) breaks.push(i); top = r.top; }
    const out = { right: br.right, scRight: sr.right - parseFloat(getComputedStyle(sc).paddingRight), over: b.scrollWidth - b.clientWidth, scOver: sc.scrollWidth - sc.clientWidth, lines: breaks.length + 1,
      badBreak: breaks.filter((i) => tn.data[i - 1] !== " " && tn.data[i] !== " ").length };
    el.remove(); return out;
  })()`, true);

  const tok = await measure("幫我把這組金鑰綁到真錢帳戶:" + TOKEN);
  ok(`① 120 字的 token:泡泡右緣 ${tok.right.toFixed(1)} 不超過聊天欄內緣 ${tok.scRight.toFixed(1)}、泡泡與聊天欄都沒有橫向溢出`, tok.right <= tok.scRight + 0.5 && tok.over <= 0 && tok.scOver <= 0 && tok.lines > 1);
  const url = await measure("https://blave.org/zh/agent/workspace/" + "a".repeat(100));
  ok("① 長網址同樣收在泡泡裡", url.right <= url.scRight + 0.5 && url.over <= 0);
  const en = await measure(EN);
  ok(`② 英文句只在空白處換行(${en.lines} 行、字中斷行 ${en.badBreak} 處)`, en.lines > 1 && en.badBreak === 0 && en.over <= 0);
  const zh = await measure("幫我看一下 BTC 的 Sharpe");
  ok("② 短中文一行、不被拆", zh.lines === 1);
  await w.webContents.executeJavaScript(`(() => { const s = document.createElement("style"); s.id = "bug"; s.textContent = ".msg.you .bubble { overflow-wrap: normal !important; min-width: auto !important; }"; document.head.appendChild(s); })()`, true);
  const bug = await measure("幫我把這組金鑰綁到真錢帳戶:" + TOKEN);
  ok("③ 對照:overflow-wrap 蓋回 normal 時量得到溢出(這支測試抓得到那個 bug)", bug.right > bug.scRight + 0.5 || bug.over > 0 || bug.scOver > 0);

  // ── 文字鈕:字的左緣要落在它旁邊那條文字邊上 ──
  const textL = (sel) => `(() => { const b = document.querySelector(${JSON.stringify(sel)}), tn = [...b.childNodes].find((n) => n.nodeType === 3 && n.textContent.trim());
    const rg = document.createRange(); rg.setStart(tn, 0); rg.setEnd(tn, 1); return rg.getBoundingClientRect().left; })()`;
  const legal = async () => {
    await w.webContents.executeJavaScript(`(async () => { running = false; await setOpen(); setCat("display"); })()`, true);
    await new Promise((r) => setTimeout(r, 300));
    const edge = await w.webContents.executeJavaScript(`document.querySelector("#set-up-line").getBoundingClientRect().left`, true);
    const terms = await w.webContents.executeJavaScript(textL("#set-terms"), true), priv1 = await w.webContents.executeJavaScript(textL("#set-privacy"), true);
    // 0.1.32 起隱私頁只剩一顆文字鈕(手機查看、內建瀏覽器搬走了):padding 從一般與隱私兩頁一起收
    const padsOf = `[...document.querySelectorAll("#set-modal .btn-quiet")].filter((b) => b.getClientRects().length).map((b) => getComputedStyle(b).paddingLeft + "/" + getComputedStyle(b).paddingRight)`;
    const pads0 = await w.webContents.executeJavaScript(padsOf, true);
    await w.webContents.executeJavaScript(`setCat("priv")`, true); await new Promise((r) => setTimeout(r, 400));
    const pedge = await w.webContents.executeJavaScript(`document.querySelector("#set-priv .sw-l").getBoundingClientRect().left`, true);
    const priv2 = await w.webContents.executeJavaScript(textL("#priv-legal"), true);
    const pads = pads0.concat(await w.webContents.executeJavaScript(padsOf, true));
    await w.webContents.executeJavaScript(`setClose()`, true);
    return { edge, terms, priv1, pedge, priv2, pads };
  };
  const L1 = await legal();
  ok(`④ 關於:「服務條款」的字在關於那一行的起點上(${L1.terms.toFixed(1)} vs ${L1.edge.toFixed(1)}),「隱私權政策」在它右邊`, Math.abs(L1.terms - L1.edge) < 0.5 && L1.priv1 > L1.terms);
  ok(`④ 隱私頁:「隱私權政策」的字在內容欄起點(${L1.priv2.toFixed(1)} vs ${L1.pedge.toFixed(1)})`, Math.abs(L1.priv2 - L1.pedge) < 0.5);
  ok("④ 設定裡看得到的文字鈕左右 padding 都是 0(" + L1.pads.length + " 顆)", L1.pads.length >= 2 && L1.pads.every((x) => x === "0px/0px"));
  await w.webContents.executeJavaScript(`(() => { const s = document.createElement("style"); s.textContent = ".btn-quiet { padding: 1px 6px !important; }"; document.head.appendChild(s); })()`, true);
  const L2 = await legal();
  ok("⑤ 對照:文字鈕的 UA padding 蓋回去時,字就不在那條線上(這支測試抓得到那 6px)", Math.abs(L2.terms - L2.edge) > 3 && Math.abs(L2.priv2 - L2.pedge) > 3);
  await w.webContents.executeJavaScript(`document.getElementById("bug-pad") && document.getElementById("bug-pad").remove()`, true);
  await w.webContents.executeJavaScript(`[...document.querySelectorAll("style")].filter((s) => /padding: 1px 6px/.test(s.textContent)).forEach((s) => s.remove())`, true);
  const X = (s) => w.webContents.executeJavaScript(s, true), nap = (ms) => new Promise((r) => setTimeout(r, ms));
  await X(`(async () => { await setOpen(); setCat("display"); })()`); await nap(300);
  for (const theme of ["light", "dark"]) {
    await X(`document.documentElement.setAttribute("data-theme", ${JSON.stringify(theme)})`); await nap(400);   // 等底色的 transition 跑完
    const c = await X(`(() => {
      const probe = (v) => { const d = document.createElement("div"); d.style.background = "var(" + v + ")"; document.getElementById("set-modal").appendChild(d); const c = getComputedStyle(d).backgroundColor; d.remove(); return c; };
      const cur = document.querySelector('.set-cat[aria-current="true"]'), cs = getComputedStyle(cur);
      return { cur: cs.backgroundColor, w: cs.fontWeight, muted: probe("--surface-muted"), hover: probe("--surface-row-hover"), card: probe("--surface-card"),
        rule: [...document.styleSheets].some((sh) => { try { return [...sh.cssRules].some((r) => r.media && r.media.mediaText === "(hover: hover)" && [...r.cssRules].some((x) => x.selectorText === '.set-cat:not([aria-current="true"]):hover' && /--surface-row-hover/.test(x.style.background))); } catch (_) { return false; } }) }; })()`);
    ok(`⑥ S7 ${theme}:目前項 = --surface-muted＋600(${c.cur});hover 走 --surface-row-hover(${c.hover}),跟目前項、卡面都不同`, c.cur === c.muted && c.w === "600" && c.hover !== c.muted && c.hover !== c.card && c.rule);
  }
  await X(`document.documentElement.setAttribute("data-theme", "light")`);
  // 每一顆都拿 44 量(canon › modal 內分類欄 › 熱區):沿鈕的中線每 1px 取一點,數 elementFromPoint 落在這顆上的連續高度。
  // 相鄰熱區重疊(鈕距 < 10)時前一顆會被後一顆的 ::before 吃掉、量不到 44;鈕距 > 10 則兩顆中間有點不到的縫
  const hitOf = (showAll) => X(`(() => { const conn = document.querySelector('#set-cats .set-cat[data-set-cat="connect"]'), was = conn.hidden, connHidden = was && getComputedStyle(conn).display === "none"; if (${showAll}) conn.hidden = false;
    const nav = document.getElementById("set-cats"), cats = [...nav.querySelectorAll(".set-cat")].filter((b) => !b.hidden), a = cats[0].getBoundingClientRect(), x = a.left + a.width / 2;
    const at = (y) => { const e = document.elementFromPoint(x, y); return e && e.closest(".set-cat"); };
    const zone = cats.map((c) => { const r = c.getBoundingClientRect(); let n = 0, top = null, bot = null;
      for (let y = Math.round(r.top) - 12 + 0.5; y < r.bottom + 12; y++) if (at(y) === c) { n++; if (top == null) top = y - 0.5; bot = y + 0.5; }
      return { n, solid: bot - top === n, up: r.top - top, down: bot - r.bottom }; });
    const rs = cats.map((c) => c.getBoundingClientRect()), nr = nav.getBoundingClientRect(), cs = getComputedStyle(nav);
    const out = { n: cats.length, h: rs.map((r) => Math.round(r.height)), zone: zone.map((z) => z.n), solid: zone.every((z) => z.solid), ext: zone.every((z) => Math.abs(z.up - 5) < 1 && Math.abs(z.down - 5) < 1), top: rs[0].top, up: zone.map((z) => z.up),   // 取樣格 1px,框的位置可能落在半 px 上
      pitch: rs.slice(1).map((r, i) => Math.round(r.top - rs[i].top)), inPad: rs[0].top - 5 >= nr.top && rs[rs.length - 1].bottom + 5 <= nr.bottom,
      stack: cs.isolation + "/" + getComputedStyle(cats[0], "::before").zIndex, fits: nav.scrollHeight <= nav.clientHeight,
      connHidden };
    conn.hidden = was; return out; })()`);
  const hit = await hitOf(false), hit7 = await hitOf(true);
  for (const [tag, m, n] of [["預設(「連結」沒開放)", hit, 6], ["七顆全開", hit7, 7]])
    ok(`⑥ S15 ${tag} ${m.n} 顆:視覺高 34(${m.h.join("/")}),每一顆可點高都是 44(${m.zone.join("/")})、連續、上下各補 5;節距 44(${m.pitch.join("/")})所以相鄰熱區相接不重疊;首尾外補的 5 落在分類欄內距裡;不疊放(isolation/z-index = ${m.stack});高度放得下`,
      m.n === n && m.h.every((h) => h === 34) && m.zone.every((z) => z === 44) && m.solid && m.ext && m.pitch.every((g) => g === 44) && m.inPad && m.stack === "auto/auto" && m.fits, JSON.stringify(m));
  // 視窗矮到放不下:分類欄自己捲(不縮鈕距、不被 modal 的 overflow: hidden 裁掉最後一顆)
  w.setContentSize(1024, 360); await nap(300);
  const low = await X(`(() => { const conn = document.querySelector('#set-cats .set-cat[data-set-cat="connect"]'); conn.hidden = false;
    const nav = document.getElementById("set-cats"), cats = [...nav.querySelectorAll(".set-cat")].filter((c) => !c.hidden), last = cats[cats.length - 1], body = document.querySelector(".set-body").getBoundingClientRect();
    const o = { vh: innerHeight, oy: getComputedStyle(nav).overflowY, sh: nav.scrollHeight, ch: nav.clientHeight, inBody: Math.round(nav.getBoundingClientRect().bottom) <= Math.round(body.bottom) };
    nav.scrollTop = nav.scrollHeight; const r = last.getBoundingClientRect(), e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    o.lastHit = !!e && e.closest(".set-cat") === last; o.lastIn = r.bottom <= body.bottom; o.pitch = Math.round(r.top - cats[cats.length - 2].getBoundingClientRect().top);
    nav.scrollTop = 0; conn.hidden = true; return o; })()`);
  ok(`⑥ S15 矮視窗(內容高 ${low.vh}):分類欄被設定框限高(${low.ch} < 內容 ${low.sh})、overflow-y: auto,捲到底最後一顆點得到;節距仍是 44`, low.oy === "auto" && low.sh > low.ch && low.inBody && low.lastHit && low.lastIn && low.pitch === 44, JSON.stringify(low));
  w.setContentSize(1024, 760); await nap(300);
  ok("⑥ 平台沒開放手機查看時,「連結」那顆真的不佔位(display: none)", hit.connHidden);
  const gap = await X(`(() => { const r = (id) => document.querySelector(id).getBoundingClientRect(), rows = [...document.querySelectorAll('#set-modal .set-pane[data-set-cat="display"] > .set-row')].filter((x) => !x.hidden).map((x) => x.getBoundingClientRect());
    const sc = document.querySelector(".set-content").getBoundingClientRect();
    return { inRows: rows.slice(1).map((x, i) => Math.round(x.top - rows[i].bottom)), toRn: Math.round(r(".set-rn").top - rows[rows.length - 1].bottom), rnRs: Math.round(r(".set-rs").top - r(".set-rn").bottom), rsSug: Math.round(r(".set-sug").top - r(".set-rs").bottom), sugAwake: Math.round(r(".set-awake").top - r(".set-sug").bottom),
      awakeAbout: Math.round(r("#set-up").top - r(".set-awake").bottom), aboutGap: Math.round(sc.bottom - r("#set-up").bottom) }; })()`);
  ok(`⑦ S8 一般:組內 8(${gap.inRows.join("/")}、防睡 ${gap.sugAwake});開關列撐到 44、彼此不留空(${gap.rnRs}、${gap.rsSug},設計稽核 B4);組間 32(→回覆通知 ${gap.toRn}、→關於 ${gap.awakeAbout});關於不釘底`, gap.inRows.every((g) => g === 8) && gap.rnRs === 0 && gap.rsSug === 0 && gap.sugAwake === 8 && gap.toRn === 32 && gap.awakeAbout === 32, JSON.stringify(gap));
  const tops = {};
  for (const cat of ["display", "model", "src", "plan", "priv"]) {
    await X(`setCat(${JSON.stringify(cat)})`); await nap(350);
    tops[cat] = await X(`(() => { const sc = document.querySelector(".set-content"), pane = [...sc.children].find((p) => !p.hidden), tw = document.createTreeWalker(pane, NodeFilter.SHOW_TEXT);
      let n; while ((n = tw.nextNode())) { if (!n.textContent.trim()) continue; const rg = document.createRange(); rg.selectNodeContents(n); const b = rg.getBoundingClientRect(); if (b.height) return Math.round(b.top - sc.getBoundingClientRect().top); } return null; })()`);
  }
  // 量的是第一個文字節點的行框頂(含行高的上半),比字形頂多 1–2px:一般那一類的第一列是 34 高的下拉列、字置中,量到 25
  ok(`⑧ S9 每一類第一行字到內容區頂端都在 16–25(資料來源以前多 24):${JSON.stringify(tops)}`, Object.values(tops).every((v) => v !== null && v >= 16 && v <= 25));
  await X(`setClose()`); await nap(300);
  // ⑨ 0.1.39 驗收的熱區(canon Fitts 44,視覺不變):從鈕中心往四個方向掃 elementFromPoint,量自己吃得到的範圍
  const HIT = `window.__hit = (el) => { const b = el.getBoundingClientRect(), cx = b.x + b.width / 2, cy = b.y + b.height / 2;
    const own = (x, y) => { const t = document.elementFromPoint(x, y); return !!t && (t === el || el.contains(t)); };
    let l = cx, r = cx, u = cy, d = cy; while (own(l - 1, cy) && l > 0) l--; while (own(r + 1, cy) && r < innerWidth) r++; while (own(cx, u - 1) && u > 0) u--; while (own(cx, d + 1) && d < innerHeight) d++;
    return { vw: Math.round(b.width), vh: Math.round(b.height), w: r - l + 1, h: d - u + 1 }; };`;
  const hits = await X(`(() => { ${HIT} const tr = $("sug-tray-x").parentElement, was = tr.hidden; tr.hidden = false;
    const o = {}; for (const id of ["cs-toggle", "attach-btn", "btn-send", "sug-tray-x"]) o[id] = __hit($(id));
    const ta = $("ta").getBoundingClientRect(); o.taBottom = document.elementFromPoint(ta.x + 20, ta.bottom - 1) === $("ta"); tr.hidden = was; return o; })()`);
  ok(`⑨ ☰ 熱區 44×52(不被聊天欄分隔線蓋掉):${JSON.stringify(hits["cs-toggle"])}`, hits["cs-toggle"].w >= 44 && hits["cs-toggle"].h >= 52);
  ok(`⑨ 迴紋針、送出視覺 32、熱區 ≥44×44;× 視覺 36、熱區 ≥44;輸入格最底那條線還是輸入格的:${JSON.stringify(hits)}`,
    ["attach-btn", "btn-send"].every((k) => hits[k].vw === 32 && hits[k].vh === 32 && hits[k].w >= 44 && hits[k].h >= 44) && hits["sug-tray-x"].vw === 36 && hits["sug-tray-x"].w >= 44 && hits["sug-tray-x"].h >= 44 && hits.taBottom);
  // ⑩ 聊天欄寬度:視窗縮小只夾畫出來的寬,拉回來還原成用戶拉的寬(0.1.39 Mac 實測縮到 1024 再拉回停在 364)
  w.setContentSize(1440, 760); await nap(500);
  const w0 = await X(`paneSt.chat.w`);
  w.setContentSize(1024, 760); await nap(500);
  const w1 = await X(`paneSt.chat.w`);
  w.setContentSize(1440, 760); await nap(500);
  const w2 = await X(`paneSt.chat.w`);
  ok(`⑩ 聊天欄 1440 → 1024 → 1440:${w0} → ${w1} → ${w2}(縮小時夾、拉回還原)`, w0 === 452 && w1 < 452 && w2 === 452);
  w.setContentSize(1024, 760); await nap(300);
  // ⑪ 已經有空白又閒著的分頁時按 ＋:切過去用它,不再開一個(0.1.39 Mac 實測兩個「新對話」並排);換語言時分頁名跟著換
  const tb = await X(`(() => { const first = CS.cur; csStartNew({ force: true, quiet: true }); const second = CS.cur; csTitle = "測試問題"; tabsPaint();
    const n0 = CS.tabs.size; csNewClick(); const reuse = CS.cur === first && CS.tabs.size === n0;
    applyLangChoice("en"); const en = [...$("cs-tabs").querySelectorAll(".tab-t")].map((x) => x.textContent);
    applyLangChoice("zh"); const zh = [...$("cs-tabs").querySelectorAll(".tab-t")].map((x) => x.textContent);
    return { reuse, n0, two: second !== first, en, zh }; })()`);
  // ⑫ 左下角一列(spec sidebar-conversion-2026-11-10 §4.3、§12):zh／en × 側欄 180／236／400,帳號那一格放最寬的「免費試用」／Free Trial、更新圓鈕在、
  //    手機條件都成立。180:三樣不溢出、不折行、手機讓位;236 與 400:四樣都在、靠左(齒輪左緣 = 列左緣 + 6)、右邊留白;列高 44
  w.setContentSize(1440, 760); await nap(400);
  const rows = [], UP0 = await X(`JSON.stringify(UP)`), PH0 = await X(`JSON.stringify(PH)`);
  for (const lang of ["zh", "en"]) for (const sw of [180, 236, 400]) {
    await X(`setLang(${JSON.stringify(lang)}); paneSt.side.off = false; paneSt.side.w = paneSt.side.want = ${sw}; panesRender(false); UP = { phase: "ready", version: "0.1.53", current: "0.1.52" }; upPillPaint();
      PH = { visible: true, signedIn: true, pairedEver: false }; window.__pv0 = window.__pv0 || planView; planView = () => "offer"; sideBooted = true; sideCvPaint();`); await nap(450);
    rows.push(await X(`(() => { const row = $("foot-row"), rr = row.getBoundingClientRect(), kids = [...row.children].filter((k) => !k.hidden && getComputedStyle(k).position !== "fixed"), last = kids[kids.length - 1].getBoundingClientRect();
      return { lang: ${JSON.stringify(lang)}, sw: ${sw}, phone: !$("ph-pill").hidden, n: kids.length, h: Math.round(rr.height), over: Math.round(last.right - rr.right), gearL: Math.round($("ws-conn").getBoundingClientRect().left - rr.left),
        cvH: Math.round($("side-cv").getBoundingClientRect().height), cvW: Math.round($("side-cv").getBoundingClientRect().width) }; })()`)); }
  await X(`setLang("zh"); UP = ${UP0}; upPillPaint(); PH = ${PH0}; planView = window.__pv0; sidePaint(); paneSt.side.w = paneSt.side.want = PANES.side.def; panesRender(false);`);
  w.setContentSize(1024, 760); await nap(300);
  console.log("      底列量測:" + JSON.stringify(rows));
  const at = (sw) => rows.filter((x) => x.sw === sw);
  ok(`⑫ 最窄側欄 180:zh／en 三樣不溢出、膠囊不折行(高 28)、手機讓位;列高 44`, at(180).length === 2 && at(180).every((x) => !x.phone && x.n === 3 && x.over <= 0 && x.cvH === 28 && x.h === 44), JSON.stringify(at(180)));
  ok(`⑫ 側欄 236 與 400:zh／en 四樣都在、靠左(齒輪離列左緣 6)、右邊留白`, [...at(236), ...at(400)].length === 4 && [...at(236), ...at(400)].every((x) => x.phone && x.n === 4 && x.over <= 0 && x.gearL === 6 && x.h === 44), JSON.stringify([...at(236), ...at(400)]));
  // ⑭ 設計稽核 B4 的熱區(視覺不變):側欄 ＋／資料夾鈕 44×44 不重疊、提示音開關 44×44、「開啟系統設定」80×45
  const hot = await X(`(async () => { ${HIT} const o = {}, add = $("strat-add"), sg = $("sg-add"); $("strat-head").hidden = false; sg.hidden = false; o.add = __hit(add); o.sg = __hit(sg);
    await setOpen(); setCat("display"); await new Promise((r) => setTimeout(r, 400)); o.sw = __hit($("set-rs-sw")); const os = $("set-rn-os"), was = os.hidden; os.hidden = false; await new Promise((r) => setTimeout(r, 100)); o.go = __hit($("set-rn-os-go")); o.sug = __hit(document.querySelector(".set-sug .sw") || $("set-rs-sw")); os.hidden = was; setClose(); return o; })()`);
  ok(`⑭ 側欄 ＋、資料夾鈕視覺 28、熱區 ≥44×44:${JSON.stringify([hot.add, hot.sg])}`, [hot.add, hot.sg].every((x) => x.vw === 28 && x.vh === 28 && x.w >= 44 && x.h >= 44));
  // ⑯ 兩顆隔 4(同網頁):熱區透明外擴不佔版面、貼著不重疊;預設 236 與最窄 180 都量,標題不被擠
  w.setContentSize(1440, 760); await nap(400);
  for (const sw of [236, 180]) {
    const g = await X(`(async () => { ${HIT} paneSt.side.off = false; paneSt.side.w = paneSt.side.want = ${sw}; panesRender(false); await new Promise((r) => setTimeout(r, 450));
      const a = $("sg-add"), b = $("strat-add"), ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect(), y = ra.y + ra.height / 2, l = document.querySelector("#strat-head .label"), rl = l.getBoundingClientRect();
      let dead = 0, both = 0, last = null; for (let x = Math.floor(ra.right); x < Math.ceil(rb.left); x++) { const e = document.elementFromPoint(x + 0.5, y); const own = e === a || a.contains(e) ? "a" : e === b || b.contains(e) ? "b" : null; if (!own) dead++; else if (last === "b" && own === "a") both++; last = own; }
      return { gap: rb.left - ra.right, a: __hit(a), b: __hit(b), dead, both, labelW: rl.width, labelGap: ra.left - rl.right, headOver: rb.right - $("strat-head").getBoundingClientRect().right, paneOver: (() => { const p = $("strat-head").parentElement; return { over: p.scrollWidth - p.clientWidth, ox: getComputedStyle(p).overflowX, cls: p.className }; })() }; })()`);
    ok(`⑯ 側欄 ${sw}:圖示隔 4、熱區各 ≥44×44、中間沒有死區也沒有搶點、標題有留位:${JSON.stringify(g)}`, g.gap === 4 && g.a.vw === 28 && g.b.vw === 28 && g.a.w >= 44 && g.b.w >= 44 && g.a.h >= 44 && g.b.h >= 44 && g.dead === 0 && g.both === 0 && g.labelGap >= 16 && g.headOver <= 0 && (g.paneOver.over <= 0 || g.paneOver.ox === "hidden" || g.paneOver.ox === "visible" || g.paneOver.ox === "clip"), JSON.stringify(g));
  }
  // ⑰ 側欄底列間距一律 8(spec sidebar-foot-spacing-2026-11-19,0.1.57):沿列的中線逐點 elementFromPoint,每一樣吃到的 x 範圍連續、照順序、不重疊;
  // 第一格(齒輪與帳號鈕兩種)、手機、更新圓鈕各寬 44,四樣(含帳號那一格)高 44。四種情況:四樣都在、沒有手機、沒有更新、只有第一格
  for (const sw of [236, 180]) for (const av of [false, true]) for (const [ph, up] of [[true, true], [false, true], [true, false], [false, false]]) {
    const g = await X(`(async () => { ${HIT} paneSt.side.off = false; paneSt.side.w = paneSt.side.want = ${sw}; panesRender(false); await new Promise((r) => setTimeout(r, 450));
      const ids = ["ws-conn", "ph-pill", "side-cv", "up-pill"], first = $("ws-conn"), was = ids.map((id) => $(id).hidden), cls = first.className, kv = $("side-cv").textContent;
      first.classList.toggle("av", ${av}); $("ph-pill").hidden = ${!ph}; $("up-pill").hidden = ${!up}; $("side-cv").hidden = ${!(ph || up)}; if (!$("side-cv").textContent) $("side-cv").textContent = "Upgrade";
      // 等這一列排定再量(手機那顆讓不讓位是下一格畫面才決定,慢的機器 60 毫秒不夠):每樣的位置連續四次不變,最多等 3 秒;判的條件不變
      for (let key = "", same = 0, i = 0; i < 60 && same < 4; i++) { await new Promise((r) => setTimeout(r, 50));
        const k = ids.map((id) => { const b = $(id).getBoundingClientRect(); return [$(id).hidden, b.x, b.width].join(); }).join("|"); same = k === key ? same + 1 : 0; key = k; }
      const on = ids.filter((id) => !$(id).hidden), row = $("foot-row").getBoundingClientRect(), y = row.y + row.height / 2, span = {}; let order = [], back = false;
      for (let x = Math.floor(row.left) - 24; x < Math.ceil(row.right); x++) { const e = document.elementFromPoint(x + 0.5, y), id = e && on.find((k) => $(k) === e || $(k).contains(e)); if (!id) continue;
        if (!span[id]) { span[id] = [x, x]; order.push(id); } else { if (span[id][1] !== x - 1) back = true; span[id][1] = x; } }
      const out = { on, order, back, w: {}, h: {} }; for (const id of on) { out.w[id] = span[id] ? span[id][1] - span[id][0] + 1 : 0; out.h[id] = __hit($(id)).h; }
      first.className = cls; ids.forEach((id, i) => { $(id).hidden = was[i]; }); $("side-cv").textContent = kv; return out; })()`);
    const icons = g.on.filter((id) => id !== "side-cv");
    ok(`⑰ 側欄 ${sw}、第一格${av ? "帳號鈕" : "齒輪"}、手機${ph ? "在" : "無"}、更新${up ? "在" : "無"}:每樣高 44、圖示寬 44、熱區連續照順序不重疊:${JSON.stringify(g)}`,
      JSON.stringify(g.order) === JSON.stringify(g.on) && !g.back && g.on.every((id) => Math.abs(g.h[id] - 44) <= 1) && icons.every((id) => Math.abs(g.w[id] - 44) <= 1), JSON.stringify(g));
  }
  await X(`paneSt.side.w = paneSt.side.want = PANES.side.def; panesRender(false);`); w.setContentSize(1024, 760); await nap(300);
  ok(`⑭ 提示音開關熱區 ≥44×44、下一顆也是;「開啟系統設定」熱區 ≥44 高:${JSON.stringify([hot.sw, hot.sug, hot.go])}`, hot.sw.w >= 44 && hot.sw.h >= 44 && hot.sug.h >= 44 && hot.go.h >= 44 && hot.go.w >= 80);
  // ⑬ 投資組合列的標的格寫股票名字:欄窄時只在名字之間換行,不把一個名字拆兩半,也不把表撐開
  const nm = await X(`(() => { const host = document.createElement("div"); host.style.cssText = "position:fixed;left:0;top:0;width:420px;background:#fff;z-index:99";
    const names = ["元大台灣高股息優質低波動基金", "聯電", "國泰台灣領袖五十正二基金甲"], out = [];
    for (const sep of [", ", "、"]) { host.innerHTML = '<table class="pf-tbl" style="width:100%"><tr><td class="key">策略</td><td class="sname c-sym"></td><td class="n">100,000</td></tr></table>';
      document.body.appendChild(host); const c = host.querySelector(".c-sym"); c.textContent = names.join(sep) + " 等 6 檔";
      const tn = c.firstChild, lines = []; let top = null, cur = ""; const rg = document.createRange();
      for (let i = 0; i < tn.length; i++) { rg.setStart(tn, i); rg.setEnd(tn, i + 1); const b = rg.getClientRects()[0]; if (!b) continue; if (top != null && b.top > top + 2) { lines.push(cur); cur = ""; } top = b.top; cur += tn.data[i]; } lines.push(cur);
      out.push({ lines, over: host.scrollWidth - host.clientWidth }); host.remove(); }
    return { out, names }; })()`);
  ok(`⑬ 標的格窄欄:名字不被拆成兩半、表沒有撐開:${JSON.stringify(nm.out)}`, nm.out.every((o) => o.lines.length > 1 && o.over <= 0 && nm.names.every((n) => o.lines.some((l) => l.includes(n)))));
  // ⑮ 金額格實際輸入序列(設計全流程稽核 P1-2):新列格子空的;游標落在最前面(滑鼠點中間)打 1000 就是 1,000,不是 10,000;沒打就離開還是空的,不補 0
  const seq = await X(`(async () => {
    const fake = Object.assign({}, TR.st, { alive: true, report: { venues: {}, config: { amounts: { kept: 2000 } }, states: { kept: { symbol: "BTCUSDT", position: 1 } }, reconciler: { alive: false } } });
    TR.st = fake; TR.list = [{ name: "fresh", displayName: "新策略", hasBacktest: true, symbol: "ETHUSDT", market: "swap", universe: [] }, { name: "kept", displayName: "已存", hasBacktest: true, symbol: "BTCUSDT", market: "swap", universe: [] }]; TR.listLoaded = true;
    TR.picked = new Set(["fresh", "kept"]); TR.edits = {}; TR.raw = {}; TR.bad = {}; TR.view = "po"; TR.open = true; TR.poTab = "cfg"; $("po-view") && ($("po-view").hidden = false); TR.sig.cfg = null;
    const box = $("po-cfg"), host = box.parentElement; let up = box; while (up && up !== document.body) { up.hidden = false; up = up.parentElement; } poPaintCfg();
    const cell = (n) => box.querySelector('.amt-in[data-amt="' + n + '"]'), a = cell("fresh"), out = { start: a ? a.value : null, keptStart: cell("kept") ? cell("kept").value : null };
    a.focus(); a.dispatchEvent(new FocusEvent("blur")); out.blurEmpty = a.value;
    a.focus(); a.setSelectionRange(0, 0); document.execCommand("insertText", false, "1000"); out.typed = a.value; out.edit = TR.edits.fresh; a.dispatchEvent(new FocusEvent("blur")); out.after = a.value;
    const k = cell("kept"); k.focus(); k.select(); document.execCommand("delete"); k.dispatchEvent(new FocusEvent("blur")); out.keptCleared = k.value;
    const sv = () => box.querySelector('[data-fk="save"]');
    if (document.activeElement) document.activeElement.blur(); TR.edits = {}; TR.raw = {}; TR.bad = {}; TR.picked = new Set(["fresh", "kept"]); TR.sig.cfg = null; poPaintCfg(); out.saveOffBlank = sv() ? sv().disabled : null;
    const f2 = cell("fresh"); f2.focus(); f2.setSelectionRange(0, 0); document.execCommand("insertText", false, "300"); out.saveOffTyped = sv() ? sv().disabled : null;
    TR.picked = null; TR.edits = {}; TR.raw = {}; TR.list = []; return out; })()`);
  ok(`⑮ 只有空的新列:〔儲存〕停用;打了金額立刻可按:${JSON.stringify([seq.saveOffBlank, seq.saveOffTyped])}`, seq.saveOffBlank === true && seq.saveOffTyped === false);
  ok(`⑮ 新列格子空的、游標在最前面打 1000 是 1,000、沒打就離開不補 0;已存過金額清空照舊寫 0:${JSON.stringify(seq)}`, seq.start === "" && seq.keptStart === "2,000" && seq.blurEmpty === "" && seq.typed === "1000" && seq.edit === 1000 && seq.after === "1,000" && seq.keptCleared === "0");
  ok(`⑪ 別的分頁空著又閒著:＋ 切過去、不疊空分頁;換語言分頁名跟著換:${JSON.stringify(tb)}`, tb.two && tb.reuse && tb.en.includes("New chat") && !tb.en.includes("新對話") && tb.zh.includes("新對話"));
  // ⑰ 0.1.56 錯誤回報卡(1024×680,卡在對話最底):〔看會送出的內容〕〔收起〕、en 的 See What Will Be Sent 熱區 ≥44×44,不吃掉下面〔送出〕〔不送〕的 44;
  //    展開後鈕列與勾選說明不用捲就看得到、展開鈕還在畫面上
  w.setContentSize(1024, 680); await nap(400);
  const er = await X(`(async () => { ${HIT} const nap = (ms) => new Promise((r) => setTimeout(r, ms)), o = {};
    for (let i = 0; i < 12; i++) addMsg(i % 2 ? "you" : "agent", "訊息 " + i + " 這是一段比較長的對話內容,用來把聊天欄撐滿。");
    errCard({ id: "lay1", n: 2, text: JSON.stringify(Array.from({ length: 40 }, (_, i) => ({ exc_type: "KeyError", msg: "line " + i })), null, 1) }); await nap(300);
    const sc = $("chat-scroll"), tog = document.querySelector(".err-tog"), card = tog.closest(".msg"), act = card.querySelector(".fault-act"), note = card.querySelector(".err-note");
    const acts = () => [...act.querySelectorAll("button")].filter((b) => b.getClientRects().length).map(__hit);
    o.view = __hit(tog); o.acts = acts();
    tog.click(); await nap(400);
    const s = sc.getBoundingClientRect(), a = act.getBoundingClientRect(), n = note.getBoundingClientRect(), g = tog.getBoundingClientRect();
    o.fit = { scTop: s.top, scBot: s.bottom, tog: g.top, act: a.bottom, note: n.bottom, outer: (() => { let e = sc.parentElement, v = 0; while (e) { v += e.scrollTop; e = e.parentElement; } return v; })() };
    o.hide = __hit(tog); o.actsOpen = acts();
    tog.click(); await nap(100); applyLangChoice("en"); await nap(100); tog.scrollIntoView({ block: "center" }); o.en = __hit(tog); o.enText = tog.textContent; applyLangChoice("zh");
    errLive = null; card.remove(); sc.querySelectorAll(".msg").forEach((m) => m.remove()); return o; })()`);
  const ge44 = (h) => h.w >= 44 && h.h >= 44;
  ok(`⑰ 錯誤回報卡:〔看會送出的內容〕${JSON.stringify(er.view)}、〔收起〕${JSON.stringify(er.hide)}、en「${er.enText}」${JSON.stringify(er.en)} 熱區都 ≥44×44`, ge44(er.view) && ge44(er.hide) && ge44(er.en) && er.enText === "See What Will Be Sent");
  ok(`⑰ 錯誤回報卡:〔送出〕〔不送〕熱區還是 ≥44 高,沒被展開鈕吃掉:${JSON.stringify([er.acts, er.actsOpen])}`, er.acts.length === 2 && [...er.acts, ...er.actsOpen].every((h) => h.h >= 44));
  ok(`⑰ 1024×680 展開後:鈕列與勾選說明不用捲就在聊天欄裡、展開鈕還看得到、只捲聊天欄(外層 scrollTop 0):${JSON.stringify(er.fit)}`, er.fit.note <= er.fit.scBot && er.fit.act <= er.fit.scBot && er.fit.tog >= er.fit.scTop && er.fit.outer === 0);
  w.setContentSize(1024, 760); await nap(300);
  // ⑱ 手機配對 popover 的 App Store／Google Play 文字鈕熱區 ≥44×44
  const ph = await X(`(async () => { ${HIT} slotPopPaint(); const pop = $("ph-pop"); pop.style.left = "20px"; pop.style.bottom = "20px"; pop.hidden = false; await new Promise((r) => setTimeout(r, 200));
    const o = [...pop.querySelectorAll(".ph-links .btn-quiet")].map((b) => Object.assign(__hit(b), { t: b.textContent })); pop.hidden = true; return o; })()`);
  ok(`⑱ 手機配對:App Store、Google Play 熱區 ≥44×44:${JSON.stringify(ph)}`, ph.length === 2 && ph.every(ge44));
  // ⑲ 優化 › 部位大小(工具列＋部位大小那一區,主欄 544 窄版疊放、800 寬版一列、300 時三選一自己一列):
  //    〔套用金額〕可按、停用、停用帶補救連結、沒有目標格四種都 ≥44 高;補救連結 ≥44×44、在句尾時熱區不探出右緣;旁邊的框也還是 44;窄版目標值格右緣 = 投入資金格 = 〔套用金額〕
  const sz = await X(`(async () => { ${HIT} const nap = (ms) => new Promise((r) => setTimeout(r, ms)), out = {};
    for (const W of [300, 544, 800]) for (const st of ["on", "off", "link", "noT"]) {
      const host = document.createElement("div"); host.className = "pf"; host.style.cssText = "position:fixed;left:100px;top:60px;width:" + W + "px;background:#fff;z-index:99"; document.body.appendChild(host);
      host.appendChild(mgToolbar(false)); mgBuildPage(host, false);
      const q = (s) => host.querySelector(s), f = q("#mg-fund"); f.value = "100000"; f.dispatchEvent(new Event("input"));
      if (st !== "noT") { q('.mg-size-seg button[data-m="lev"]').click(); await nap(30); const tt = q("#mg-t"); tt.value = "2"; tt.dispatchEvent(new Event("input")); }
      await nap(30);
      const ap = q(".mg-apply"), why = q(".mg-apply-why"), tw = q(".mg-t"), fd = q(".mg-szf:not(.mg-t)");
      ap.disabled = st !== "on";
      if (st === "on") why.textContent = ""; else if (st === "link") mgWhyFill(why, t("mg.why.tbMethod"), { link: "mg.why.tbMethod", go: "pick" }, "mg-why-fix"); else why.textContent = "配置分頁的策略跟這裡不同";
      const lk = why.querySelector(".busy-fix"), R = (e) => e && e.getClientRects().length ? e.getBoundingClientRect() : null;
      const edge = lk ? (() => { const m = q(".mg-sz").getBoundingClientRect(), b = lk.getBoundingClientRect(), y = b.y + b.height / 2, at = (x) => document.elementFromPoint(x, y) === lk;
        return { own: at(b.right - 1), out: at(m.right + 1) }; })() : null;
      out[W + st] = { edge, ap: __hit(ap), link: lk ? __hit(lk) : null, t: R(tw) ? __hit(tw) : null, fund: __hit(fd), right: [R(fd), R(tw), R(ap)].map((r) => r ? Math.round(r.right * 10) / 10 : null), tw: R(tw) ? Math.round(R(tw).width) : null,
        over: Math.round(Math.max(...[...q(".mg-sz").querySelectorAll("*")].map((e) => e.getBoundingClientRect().right)) - q(".mg-sz").getBoundingClientRect().right), segBot: R(q(".mg-size-seg")).bottom, tTop: R(tw) ? R(tw).top : null };
      host.remove(); }
    return out; })()`);
  // ⑲ 投入資金的單位下拉(spec display-ccy §5.2,台幣與加密混做時才有):熱區 ≥44×44 用溢出補、框外觀照舊 32 高;點單位落在下拉上,不會帶到數字格
  const unit = await X(`(() => { ${HIT} const host = document.createElement("div"); host.className = "pf"; host.style.cssText = "position:fixed;left:100px;top:60px;width:544px;background:#fff;z-index:99"; document.body.appendChild(host);
    const f = mgSzField("mg-fund", "mg-fund-x", "decimal", t("mg.fund"), "USDT"), uw = document.createElement("span"), s = document.createElement("select"); uw.className = "mg-unit";
    ["USDT", "TWD"].forEach((c) => { const o = document.createElement("option"); o.value = c; o.textContent = c; s.appendChild(o); }); s.value = "TWD"; uw.appendChild(s); f.wrap.replaceChild(uw, f.unit);
    const sz = document.createElement("div"); sz.className = "mg-sz"; sz.appendChild(f.wrap); host.appendChild(sz);
    const b = s.getBoundingClientRect(), r = { sel: __hit(s), box: Math.round(f.wrap.getBoundingClientRect().height), at: document.elementFromPoint(b.x + 2, b.y + b.height / 2) === s };
    host.remove(); return r; })()`);
  ok(`⑲ 投入資金的單位下拉:熱區 ≥44×44、框照舊 32 高、點單位落在下拉上:${JSON.stringify(unit)}`, ge44(unit.sel) && unit.box === 32 && unit.at);
  ok(`⑲ 〔套用金額〕四種狀態 × 窄／寬都 ≥44 高:${JSON.stringify(Object.fromEntries(Object.entries(sz).map(([k, v]) => [k, v.ap])))}`, Object.values(sz).every((v) => v.ap.h >= 44 && v.ap.w >= v.ap.vw));
  ok(`⑲ 停用原因的補救連結 ≥44×44:${JSON.stringify([sz["544link"].link, sz["800link"].link])}`, [sz["544link"].link, sz["800link"].link].every((h) => h && ge44(h)));
  ok(`⑲ 補救連結在句尾:熱區不探出部位大小那一區的右緣:${JSON.stringify([sz["544link"].edge, sz["800link"].edge])}`, [sz["544link"].edge, sz["800link"].edge].every((e) => e && e.own && !e.out));
  ok(`⑲ 旁邊的投入資金、目標值格熱區還是 44:${JSON.stringify(Object.fromEntries(Object.entries(sz).map(([k, v]) => [k, [v.fund.h, v.t && v.t.h]])))}`, Object.values(sz).every((v) => v.fund.h >= 44 && (v.t === null || v.t.h >= 44)));
  ok(`⑲ 窄版:目標值格右緣 = 投入資金格 = 〔套用金額〕(${JSON.stringify(sz["544on"].right)});寬版目標值格照舊 76(${sz["800on"].tw})`, sz["544on"].right[0] === sz["544on"].right[1] && sz["544on"].right[1] === sz["544on"].right[2] && sz["800on"].tw === 76);
  ok(`⑲ 主欄 300(放大顯示才到):沒有東西撐出部位大小那一區,目標值格在三選一下面另起一列:${JSON.stringify(["300on", "300noT", "544on"].map((k) => [sz[k].over, sz[k].segBot, sz[k].tTop]))}`, ["300on", "300off", "300link", "300noT"].every((k) => sz[k].over <= 0) && sz["300on"].tTop >= sz["300on"].segBot && sz["544on"].tTop < sz["544on"].segBot);
  // ⑳ 優化工具列右側常駐的〔重算權重〕(Wei 11-20):窄 544／寬 800 都在工具列裡、不探出右緣,文字鈕熱區 ≥44×44,停用時也是。
  //    帶時間那一行放不下、整組換行(380)時,問號跟〔重算權重〕同一列、靠右緣,不會自己掉到第二列左邊(designer 11-21)
  const rr = await X(`(async () => { ${HIT} const out = {};
    for (const W of [380, 544, 800]) for (const off of [false, true]) {
      const host = document.createElement("div"); host.className = "pf"; host.style.cssText = "position:fixed;left:100px;top:60px;width:" + W + "px;background:#fff;z-index:99"; document.body.appendChild(host);
      const tb = host.appendChild(mgToolbar(false)), end = tb.querySelector(".mg-tb-end"); let line = tb.querySelector(".mg-rerun"); if (!line) { line = mgRerunLine(mgBag()); end.insertBefore(line, end.firstChild); }
      if (!line.querySelector("#mg-last-run")) { const s = document.createElement("span"); s.id = "mg-last-run"; s.textContent = t("mg.lastRun", { t: "11/20 16:29" }); line.insertBefore(s, line.firstChild); }
      const b = line.querySelector(".btn-quiet"), help = end.querySelector(".mg-help"); b.disabled = off; await new Promise((r) => setTimeout(r, 30));
      const hr = tb.getBoundingClientRect(), lr = line.getBoundingClientRect(), hp = help.getBoundingClientRect(), set = tb.querySelector(".tb-set").getBoundingClientRect();
      out[W + (off ? "off" : "on")] = { hit: __hit(b), inside: lr.right <= hr.right + 0.5 && lr.left >= hr.left - 0.5, text: b.textContent, helpRight: Math.round(hr.right - end.getBoundingClientRect().right), helpLast: end.lastElementChild === help, sameRow: hp.top < lr.bottom && hp.bottom > lr.top, wrapped: lr.top >= set.bottom };
      host.remove(); }
    return out; })()`);
  ok(`⑳ 〔重算權重〕窄／寬、可按／停用:熱區 ≥44×44、整行在工具列內;問號跟它同一列、是右端那一組的最後一個、那一組貼工具列右緣(380 寬整組換行時也是):${JSON.stringify(rr)}`, Object.keys(rr).length === 6
    && Object.values(rr).every((v) => ge44(v.hit) && v.inside && v.text === "重算權重" && v.sameRow && v.helpRight <= 1 && v.helpLast) && rr["380on"].wrapped && !rr["800on"].wrapped);
  // ⑳ 手動重算在等更新績效(spec mg-opt-refresh-first-2026-12-05 §3):工具列裡自己一列、在策略／方法那組下面、離上一列 8,「先用目前數字跑」熱區 ≥44×44、不探出右緣
  const rw = await X(`(async () => { ${HIT} const out = {}, G = mgBag(), keep = G.wait.opt;
    for (const W of [380, 544, 800]) {
      const host = document.createElement("div"); host.className = "pf"; host.style.cssText = "position:fixed;left:100px;top:60px;width:" + W + "px;background:#fff;z-index:99"; document.body.appendChild(host);
      G.wait.opt = { left: ["a", "b"], now: false, wake: null };
      const tb = host.appendChild(mgToolbar(false)), line = tb.querySelector(".mg-wait"); await new Promise((r) => setTimeout(r, 30));
      const b = line && line.querySelector(".btn-quiet"), hr = tb.getBoundingClientRect(), lr = line ? line.getBoundingClientRect() : null, set = tb.querySelector(".tb-set").getBoundingClientRect(), er = tb.querySelector(".mg-tb-end").getBoundingClientRect();
      out[W] = line ? { hit: __hit(b), inside: lr.right <= hr.right + 0.5 && lr.left >= hr.left - 0.5, below: lr.top >= set.bottom, gap: Math.round(lr.top - Math.max(set.bottom, er.bottom)), fk: b.dataset.fk } : null;
      host.remove(); }
    G.wait.opt = keep; return out; })()`);
  ok(`⑳ 手動重算等更新績效那一行:在工具列內、另起一列,「先用目前數字跑」熱區 ≥44×44、離上一列 8(同網頁):${JSON.stringify(rw)}`, Object.keys(rw).length === 3 && Object.values(rw).every((v) => v && ge44(v.hit) && v.inside && v.below && v.gap === 8 && v.fk === "mg-run-now-opt"));
  console.log(red ? `\n${red} 紅` : "\nALL PASS");
  app.exit(red ? 1 : 0);
});
