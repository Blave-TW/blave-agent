// 編輯器真貼上的剪貼簿紀律(稽核 A-P1-1 / A-P2-3):
//   - 全域序列化:兩個 fill 並行不互踩(module 層 pasteChain;之前實證用戶剪貼簿最後留的是策略碼)
//   - 讀到空不 clear、不還原(readText 得空 ≠ 剪貼簿是空的);classic 版(有 readImage)完整格式存/還
// 跑法:node tests/check_shell_browser_clipboard_paste.js   純 node、記憶體裡的假剪貼簿,不碰系統剪貼簿、不起 Electron
//   BLAVE_TEST_CLIPBOARD=1 BLAVE_TEST_WINDOW=1 node …      同一組場景再對 Electron 的真剪貼簿跑一次:正在用這台電腦的人
//                                                          剪貼簿會被改掉(只有文字放得回去,圖片放不回去),所以要另外明講才跑
const path = require("path"), fs = require("fs"), os = require("os");
const SHELL = path.join(__dirname, "..", "shell");
const GATE = require("./_electron_gate");
const REAL_ENV = "BLAVE_TEST_CLIPBOARD", REAL = process.env[REAL_ENV] === "1";
const NOT_RUN = `沒跑:真的系統剪貼簿那段(會改掉正在用的剪貼簿;要跑另設 ${REAL_ENV}=1 與 ${GATE.ENV}=1)`;
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c ? "" : "  " + JSON.stringify(d))); if (!c) red++; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const src = fs.readFileSync(path.join(SHELL, "browser", "cdp.js"), "utf8");

// 抽真的 fill(editor 分支)跑:假的 send / callOn / IP,wc.paste 記下貼上當下剪貼簿是什麼。
// head(pasteChain + 存/還)是 module 狀態:建一次、所有 fill 共用才會互斥
function fillMaker(clipboard) {
  const head = src.slice(0, src.indexOf("const KEEP_ROLES"));
  const fillSrc = (src.match(/async function fill\(b, text, d, opt\) \{[\s\S]*?\n  \}/) || [""])[0];
  const req = (m) => (m === "electron" ? { clipboard } : m === "./inpage" ? require(path.join(SHELL, "browser", "inpage")) : require(m));
  return new Function("require", "process", "sleep", head + `
    return (wc) => { const send = async () => ({}), callOn = async () => true, IP = {}; return (${fillSrc}); };`)(req, process, sleep);
}
const fillWith = (fill, code) => fill(1, code, { isSelect: false }, { clear: false, perChar: false });

async function scenarios(tag, clipboard) {
  const makeFill = fillMaker(clipboard), events = [];
  const fillAs = (name) => makeFill({ paste: () => { events.push([name, clipboard.readText()]); } });
  const seen = () => Promise.all(events.map(async ([n, x]) => [n, await x]));

  // 場景 1:readText 得空(圖片 / 空剪貼簿同一路)→ 貼完不 clear、不還原
  await clipboard.writeText("");
  await fillWith(fillAs("A"), "STRATEGY-CODE-A");
  const evA = await seen();
  ok(tag + "貼上當下剪貼簿是策略碼(paste 真的貼得到字)", evA.length === 1 && evA[0][1] === "STRATEGY-CODE-A", evA);
  ok(tag + "讀到空:不 clear、不還原(剪貼簿留著貼文;API 讀不到的內容絕不被我們 clear 掉)", (await clipboard.readText()) === "STRATEGY-CODE-A");

  // 場景 2:並行兩個 fill → 序列化,最後用戶剪貼簿 = 原文字(A-P1-1)
  await clipboard.writeText("USER-CLIP");
  events.length = 0;
  const p1 = fillWith(fillAs("A"), "CODE-A");
  await sleep(30);
  await Promise.all([p1, fillWith(fillAs("B"), "CODE-B")]);
  const evB = await seen();
  ok(tag + "並行 fill:各自貼到自己的 code(序列化,不互踩)", JSON.stringify(evB) === JSON.stringify([["A", "CODE-A"], ["B", "CODE-B"]]), evB);
  ok(tag + "最後用戶剪貼簿=原內容(USER-CLIP,不是策略碼)", (await clipboard.readText()) === "USER-CLIP", await clipboard.readText());
}

// 這版 Electron 的形狀(cdp.js 檔頭量過的):readText / writeText 回 Promise、沒有 readImage / readHTML / readRTF、write 會吊死
function asyncClipboard() {
  const c = { calls: [], text: "",
    readText: () => { const x = c.text; return sleep(2).then(() => x); },
    writeText: (s) => { c.calls.push("writeText"); return sleep(2).then(() => { c.text = s; }); },
    clear: () => { c.calls.push("clear"); c.text = ""; return sleep(2); },
    write: () => { c.calls.push("write"); return new Promise(() => {}); } };
  return c;
}
// classic 形狀:同步、有圖片與格式;writeText 會把圖片蓋掉
function classicClipboard(image) {
  const none = { isEmpty: () => true };
  const c = { text: "", image, html: "", rtf: "", readText: () => c.text, readHTML: () => c.html, readRTF: () => c.rtf, readImage: () => c.image || none,
    writeText: (s) => { c.text = s; c.image = null; c.html = c.rtf = ""; }, clear: () => { c.text = ""; c.image = null; c.html = c.rtf = ""; },
    write: (d) => { c.text = d.text || ""; c.html = d.html || ""; c.rtf = d.rtf || ""; c.image = d.image || null; } };
  return c;
}

async function nodePart() {
  ok("module 層 pasteChain 串起整段「存 → 寫 → paste → 還原」(一個失敗不卡死後面)",
    /let pasteChain = Promise\.resolve\(\);/.test(src)
    && /const job = pasteChain\.then\(async \(\) => \{/.test(src)
    && /pasteChain = job\.catch\(\(\) => \{\}\);/.test(src));
  ok("async-aware 存/還(這條 runtime 的 clipboard 回 Promise);classic 版仍完整格式;讀到空 → 不 clear、不還原(A 案)",
    /const saved = await clipboardSnapshot\(clipboard\);/.test(src)
    && /await clipboard\.writeText\(String\(text\)\);/.test(src)
    && /finally \{ await clipboardRestore\(clipboard, saved\); \}/.test(src)
    && /if \(clipboard\.readImage\)/.test(src)
    && !/clipboard\.clear\(\)/.test((src.match(/async function clipboardRestore[\s\S]*?\n\}/) || ["X clipboard.clear()"])[0]));

  const a = asyncClipboard();
  await scenarios("[這版的形狀] ", a);
  ok("[這版的形狀] 整段沒叫過 clear / write", a.calls.length > 0 && a.calls.every((x) => x === "writeText"), a.calls);
  await scenarios("[classic] ", classicClipboard(null));

  { const image = { isEmpty: () => false }, c = classicClipboard(image), seen = [];
    await fillWith(fillMaker(c)({ paste: () => seen.push(c.text) }), "CODE-A");
    ok("[classic] 用戶剪貼簿是圖片:貼完圖片還在,策略碼沒留下", seen.join() === "CODE-A" && c.image === image && c.text === "", { seen, text: c.text, image: !!c.image }); }

  { const c = asyncClipboard(), make = fillMaker(c), seen = []; await c.writeText("USER-CLIP");
    const bad = await fillWith(make({ paste: () => { throw new Error("gone"); } }), "CODE-A").then(() => "", (e) => e.message);
    const back = c.text;
    await fillWith(make({ paste: () => seen.push(c.text) }), "CODE-B");
    ok("貼上失敗:剪貼簿照樣放回去,後面那一個照跑", bad === "gone" && back === "USER-CLIP" && seen.join() === "CODE-B" && c.text === "USER-CLIP", { bad, back, seen, text: c.text }); }
}

if (!process.versions.electron) {
  let done = false;   // 有一步吊死時 node 會安靜地以 0 結束:沒走到最後就算紅
  process.on("exit", () => { if (!done) { console.log("FAIL  沒跑完(有一步沒有回來)"); process.exitCode = 1; } });
  nodePart().then(() => {
    done = true;
    if (!REAL) console.log(NOT_RUN);
    const bin = REAL ? GATE.bin(SHELL, "真的系統剪貼簿") : null;
    const r = bin ? require("child_process").spawnSync(bin, [__filename], { stdio: "inherit" }) : { status: 0 };
    console.log(red ? `\n${red} FAILED` : "\nALL PASS");
    process.exit(red || r.status !== 0 ? 1 : 0);   // 被訊號結束時 status 是 null,也算紅
  }, (e) => { done = true; console.log("FAIL  " + (e && e.stack || e)); process.exit(1); });
} else if (!REAL) {
  console.log(NOT_RUN); process.exit(0);
} else {
  const { app, clipboard } = require("electron");
  app.setPath("userData", fs.mkdtempSync(path.join(os.tmpdir(), "blave-clip-")));
  process.on("unhandledRejection", (e) => { console.log("UNHANDLED:", String(e).slice(0, 200)); app.exit(3); });
  app.whenReady().then(async () => {
    console.log("這版 clipboard 有 image API:", typeof clipboard.readImage === "function");
    const mine = await clipboard.readText();
    try { await scenarios("[真的] ", clipboard); }
    finally { await clipboard.writeText(mine || ""); }
    app.exit(red ? 1 : 0);
  });
}
