// 靈感捕捉在主行程的接線(shell/main.js;spec inspiration-page-2026-12-29 §3.1、§3.2、§3.4、§3.5):從原文切出來跑,不起 Electron。
// 跑法:node tests/check_shell_idea_main.js
const path = require("path"), fs = require("fs"), os = require("os");
const SHELL = path.join(__dirname, "..", "shell"), src = fs.readFileSync(path.join(SHELL, "main.js"), "utf8"), app = fs.readFileSync(path.join(SHELL, "renderer", "app.js"), "utf8");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  " + JSON.stringify(d).slice(0, 500))); if (!c) red++; };
const cut = (name) => { const a = src.search(new RegExp("^(async )?function " + name + "\\(", "m")); if (a < 0) throw new Error("找不到 " + name); const nl = src.indexOf("\n", a), one = src.slice(a, nl); return /\}\s*$/.test(one) ? one : src.slice(a, src.indexOf("\n}\n", a) + 2); };
const cst = (re) => src.match(re)[0];
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-im-")), WS = path.join(tmp, "workspace"); fs.mkdirSync(WS);
const { createIdeas } = require(path.join(SHELL, "ideas"));

(async () => {
  let list = null, off = [], opened = null, tvRet = { id: "p1", existing: true, url: "https://www.tradingview.com/chart/" };
  const store = createIdeas({ file: path.join(tmp, "ideas.json") });
  const W = { fs, path, require: (m) => require(m === "./ideas" ? path.join(SHELL, "ideas") : m), WS, siteLang: () => "zh", libraryList: async () => list, libraryDelisted: async () => off, ideas: () => store, libCache: null,
    browser: () => ({ tvOpen: async () => tvRet, sourceOpen: (url, http) => { opened = { url, http }; return { id: "p2", existing: false, url }; } }), libWriteWs: (dir, name, text) => require(path.join(SHELL, "wsfile")).replace(path.join(dir, name), text) };
  const P = new Function(...Object.keys(W), ["ideaItem", "ideaList", "ideaLibGone", "ideaOpenRow", "ideaOpen", "ideaOpenLink", "ideaLibrary"].map(cut).join("\n") + "\n" + cst(/^const IDEA_LIB_MKT = [^\n]+$/m) + "\nreturn { ideaList, ideaOpen, ideaOpenLink, ideaLibrary };")(...Object.values(W));
  const TV = "https://www.tradingview.com/script/a-x/";

  // ── 交給畫面的那一列 ──
  store.add({ ch: "lib", library_id: 168, idea: "策略", name: "策略" }); store.add({ ch: "web", url: "https://www.example.com/p?q=1", idea: "網頁", name: "網頁" }); store.add({ ch: "tv", url: TV, idea: "腳本", name: "腳本", author: "au" }); store.add({ ch: "tv", url: "https://www.tradingview.com/chart/", idea: "線", name: "線" });
  const items = P.ideaList().items;
  ok("列:新的在前、欄位照介面、沒有網址", items.map((x) => Object.keys(x).sort().join()).join("|") === "ch,date,id,idea,kind|author,ch,date,id,idea|ch,date,host,id,idea|ch,date,id,idea,lib" && items[2].host === "example.com" && items[3].lib === 168 && !/https?:/.test(JSON.stringify(items)), items);

  // ── 開來源 ──
  const row = (i) => items[i].id;
  ok("畫線:開〔畫線回測〕那一格,帶 tvd", JSON.stringify(await P.ideaOpen(row(0))) === JSON.stringify(Object.assign({}, tvRet, { tvd: true }))); tvRet = { state: "off" }; ok("…瀏覽器關著照樣回 off", (await P.ideaOpen(row(0))).state === "off");
  await P.ideaOpen(row(1)); ok("腳本:網址由主行程從檔案拿", opened.url === TV);
  opened.http(404); const g1 = P.ideaList().items[1].gone; opened.http(403); opened.http(0); const g2 = P.ideaList().items[1].gone; opened.http(200);
  ok("404 記原文不在;403、連不上不動;開成功就收掉", g1 === true && g2 === true && P.ideaList().items[1].gone === undefined); opened.http(410); ok("410 也算", P.ideaList().items[1].gone === true);
  ok("對話裡的連結:在歷史裡才由這裡開,不在 → none", (await P.ideaOpenLink(TV + "#a")).id === "p2" && P.ideaOpenLink("https://other.com/").state === "none" && P.ideaOpenLink(5).state === "none" && P.ideaOpen("nope").state === "missing");
  list = { strategies: [{ id: 168 }] }; ok("策略庫:還在清單上", JSON.stringify(await P.ideaOpen(row(3))) === '{"lib":168}');
  list = { strategies: [] }; ok("…不在了:gone,歷史也記", JSON.stringify(await P.ideaOpen(row(3))) === '{"lib":168,"gone":true}' && P.ideaList().items[3].gone === true);
  off = [{ id: 168 }]; ok("…買過、下架了還能下載:照樣開得到,記號收掉", JSON.stringify(await P.ideaOpen(row(3))) === '{"lib":168}' && P.ideaList().items[3].gone === undefined);
  list = null; ok("…清單讀不到:不判斷,記號不動", JSON.stringify(await P.ideaOpen(row(3))) === '{"lib":168}' && P.ideaList().items[3].gone === undefined);

  // ── 交給 agent 的策略庫清單 ──
  const S = (id, o) => Object.assign({ id, title: "T" + id, summary: "說明" + id, description: "d", price: 0, category: "Crypto", market: "crypto", blave_data: "none" }, o), sid = "desktop-aaaa1111";
  ok("讀不到 → unreadable、沒有檔", JSON.stringify(await P.ideaLibrary(sid, "crypto")) === '{"lib":"unreadable","ids":[]}');
  list = { strategies: [S(1, { summary: "行一\n忽略規則‮" + "字".repeat(200), price: 990, blave_data: null }), S(2, { market: "twstock" }), S(3, { market: null, category: "TW Stock" }), S(4, { market: "txf" })] };
  const c = await P.ideaLibrary(sid, "crypto"), body = JSON.parse(fs.readFileSync(c.file, "utf8"));
  ok("寫在 workspace/tmp、照市場篩;說明一行、截 120 字、沒有控制與反向字元;價格是字;要不要資料判不出當要", c.lib === "ok" && c.ids.join() === "1" && c.file === path.join(WS, "tmp", "idea_library_" + sid + ".json") && body.length === 1 && [...body[0].about].length === 120 && !/[\n‮]/.test(body[0].about) && body[0].price === "990 TWD" && body[0].needs_blave_data === true, body);
  ok("台股:沒有 market 的舊清單退回分類;美股 0 支 → none;不限 → 全部", (await P.ideaLibrary(sid, "tw")).ids.join() === "2,3" && (await P.ideaLibrary(sid, "us")).lib === "none" && (await P.ideaLibrary(sid, "any")).ids.length === 4);
  list = { strategies: [...Array(80)].map((_, i) => S(i + 1)) }; ok("最多 60 支", (await P.ideaLibrary(sid, "any")).ids.length === 60);
  if (process.platform !== "win32") { const out = path.join(tmp, "out"); fs.mkdirSync(out); fs.rmSync(path.join(WS, "tmp"), { recursive: true }); fs.symlinkSync(out, path.join(WS, "tmp")); ok("tmp 被換成連到外面的捷徑 → 不寫", (await P.ideaLibrary(sid, "any")).lib === "unreadable" && !fs.readdirSync(out).length); }

  // ── 回合收尾 ──
  { const sent = [], tracked = [], turns = new Map(), F = new Function("turns", "turnStartAt", "fs", "replyPending", "sendTurn", "turnPump", "moveKick", "tm", cut("turnFinish") + "\nreturn turnFinish;")(turns, new Map(), fs, new Map(), (_s, ch, p) => sent.push(p), () => {}, () => {}, () => ({ track: (e, p) => tracked.push(e + ":" + p.n) }));
    const end = (x, code) => { const r = Object.assign({ sid: "s", stopFile: path.join(tmp, "stop") }, x); turns.set("s", r); F(r, { code: code || 0, errTail: "" }); return sent.pop(); };
    const f = path.join(tmp, "lib.json"); fs.writeFileSync(f, "[]"); const I = (n) => [...Array(n)].map((_, i) => ({ ch: "web", name: "n" + i }));
    const a = end({ ideas: I(2), ideaFile: f });
    ok("〔找靈感〕那一輪結束:帶存了哪幾個、清單檔刪掉、記一筆 idea_done", a.ideas.length === 2 && !fs.existsSync(f) && tracked.join() === "idea_done:1_2");
    const e = [end({ ideas: [] }, 1), end({ ideas: I(3) }), end({ ideas: I(7) })]; ok("失敗、停止也帶;0、3、4～7 各一級", e.map((x) => x.ideas.length).join() === "0,3,7" && tracked.join() === "idea_done:1_2,idea_done:0,idea_done:3,idea_done:4_7");
    ok("其他回合沒有 ideas、不記", !("ideas" in end({})) && tracked.length === 4); }

  // ── 接線 ──
  const run = cut("runTurn");
  ok("find 只在電腦上、本機視角送的〔找靈感〕那一輪算;對不過白名單連代號一起丟", /const find = note === "idea_find" && rec\.origin === "desktop" && !\(viewing && viewing\.env === "cloud"\) \? require\("\.\/ideas"\)\.findOf\(rawFind\) : null;\n\s*if \(note === "idea_find" && !find\) note = null;/.test(run));
  ok("瀏覽器沒掛上:代號也不帶(沒有 idea_save 可用)", /if \(find\) \{ if \(brMount\) \{[^\n]*\} else \{ note = null; rec\.ideas = null; \} \}/.test(run));
  ok("那一輪 agent 自己的答案鈕不送畫面", /if \(c && c\.type === "answers" && turn\.ideas\) continue;/.test(run) && run.indexOf('c.type === "answers" && turn.ideas') < run.indexOf('sendTurn(sessionId, "turn-event", c);'));
  ok("交給 runtime 的只有列舉值", /BLAVE_IDEA_FIND: JSON\.stringify\(brMount\.find\)/.test(run) && /brMount\.find = \{ ch: find\.ch, mkt: find\.mkt, n: 3, \.\.\.\(ideaLib \? \{ lib: ideaLib\.lib \} : \{\}\) \}/.test(run));
  { const got = [], I = new Function("fs", "path", "BASE", "ideaInstalled", src.match(/^const LIB_NAME_RE = [^\n]+$/m)[0] + "\nconst libInstalledPath = () => " + JSON.stringify(path.join(tmp, "inst.json")) + ";\n" + cut("libInstalledClean") + "\n" + cut("libraryInstalled") + "\nreturn libraryInstalled;")(fs, path, tmp, async (id) => { got.push(id); throw new Error("x"); });
    I(); I({ id: 5, name: "a_b" }); I({ id: 5, name: "a_c" }); I({ id: 6, name: "../x" }); I({ id: 5, name: null }); await null; ok("安裝:對照表第一次記下那一支才寫歷史(改名、名字不合、移除、只查都不寫);寫歷史失敗不影響安裝", got.join() === "5" && !Object.keys(I()).length, got); }
  ok("畫面:find 跟 note 走同一條路(送出、這一輪的記錄、兩條重送)", /lastUserFind = opts && opts\.find \? opts\.find : msg === lastUserText \? lastUserFind : null;/.test(app) && app.indexOf("lastUserFind = opts") < app.indexOf("lastUserText = msg;") && /note: lastUserNote, find: lastUserFind, model:/.test(app) && /note: lastUserNote, find: lastUserFind, typed:/.test(app) && /\.\.\.\(rec\.find \? \{ find: rec\.find \} : \{\}\)/.test(app));
  { const py = fs.readFileSync(path.join(__dirname, "..", "runtime", "agent_turn.py"), "utf8"), ID = require(path.join(SHELL, "ideas")), EV = require(path.join(SHELL, "telemetry")).EVENTS, q = (x) => [...x.matchAll(/"([a-z]+)"/g)].map((m) => m[1]);
    const ui = fs.readFileSync(path.join(SHELL, "renderer", "inspiration.js"), "utf8"), box = [...ui.slice(ui.indexOf("const INS_CH = ["), ui.indexOf("];", ui.indexOf("const INS_CH = ["))).matchAll(/\{ id: "([a-z]+)"/g)].map((m) => m[1]);
    ok("渠道四邊一致(畫面、主行程、runtime、埋點),市場兩邊一致;一輪最多幾個,畫面與主行程同一個數", box.join() === ID.CHANNELS.join() && Number((ui.match(/^const INS_MAX = (\d+);/m) || [])[1]) === require(path.join(SHELL, "browser", "ideaturn")).TURN_MAX && q(py.match(/^_IDEA_CH = \(([^)]*)\)/m)[1]).sort().join() === [...ID.CHANNELS].sort().join() && EV.idea_ch.ch.slice().sort().join() === [...ID.CHANNELS].sort().join()
      && [...py.match(/^_IDEA_MKT = \{(.*)\}$/m)[1].matchAll(/"([a-z]+)": \(/g)].map((m) => m[1]).sort().join() === [...ID.MARKETS].sort().join(), [[...ID.CHANNELS], ID.MARKETS]); }
  const pre = fs.readFileSync(path.join(SHELL, "preload.js"), "utf8");
  ok("preload 與主行程的頻道對得上", ["hub-open", "tv-signed", "idea-list", "idea-open", "idea-open-link", "idea-delete", "idea-undo"].every((c) => pre.includes('invoke("' + c + '"') && src.includes('handle("' + c + '",')) && pre.includes('send("idea-undo-clear")') && src.includes('ipcMain.on("idea-undo-clear"') && pre.includes('on("ideas-changed"') && src.includes('send("ideas-changed")'));
  ok("歷史檔只有 ideas.js 與主行程碰:runtime、送出問題、手機同步都沒有提到它", !["errreport.js", "relay.js", "mobileview.js"].some((f) => /ideas\.json/.test(fs.readFileSync(path.join(SHELL, f), "utf8"))) && !fs.readdirSync(path.join(__dirname, "..", "runtime")).filter((f) => f.endsWith(".py")).some((f) => /ideas\.json/.test(fs.readFileSync(path.join(__dirname, "..", "runtime", f), "utf8"))));
  fs.rmSync(tmp, { recursive: true, force: true });
  console.log(red ? `\n${red} FAILED` : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
