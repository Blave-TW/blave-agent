// 送出一句話,從按鈕到主行程整條走一遍:真的 index.html + 真的 preload.js,只有主行程那一端是替身(ipcMain 照 preload 的通道回最小的值)。
// 每一條會送出的路各走一次,看主行程收到什麼、畫面有沒有出失敗卡。check_shell_engine_card.js 是切函式出來配替身跑,
// 畫面腳本裡用到不存在的名字在那裡看不出來;這支看得出來。
// 跑法:BLAVE_TEST_WINDOW=1 node tests/check_shell_send_path.js(沒設就 SKIP;視窗離屏、不顯示)
const fs = require("fs"), path = require("path"), os = require("os");
const SHELL = path.join(__dirname, "..", "shell");
const GATE = require("./_electron_gate");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + JSON.stringify(d))); if (!c) red++; };

if (!process.versions.electron) {
  const bin = GATE.bin(SHELL, "送出");
  if (!bin) { console.log("\nALL PASS"); process.exit(0); }
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "blave-send-"));
  const r = require("child_process").spawnSync(bin, [__filename, "--use-mock-keychain"], { stdio: "inherit", env: { ...process.env, BLAVE_TEST_USERDATA: tmp } });
  fs.rmSync(tmp, { recursive: true, force: true });
  process.exit(r.status === 0 ? 0 : 1);
} else {
const { app, BrowserWindow, ipcMain } = require("electron");
app.setPath("userData", process.env.BLAVE_TEST_USERDATA);
const nap = (ms) => new Promise((r) => setTimeout(r, ms));
app.on("window-all-closed", () => {});   // 一條路一個視窗,中間關掉的時候不結束
setTimeout(() => { console.log("FAIL  逾時(120 秒)"); app.exit(1); }, 120000).unref();

app.whenReady().then(async () => {
  const M = { sent: [], reply: { started: true }, engine: null, snap: { phase: "ready", show: false, steps: [] } };
  const real = {
    "get-locale": () => "zh-TW", "has-blave-token": () => false, "load-connection": () => ({ kind: "claude" }),
    "detect-agents": () => ({ claude: { installed: true, loggedIn: true }, codex: { installed: false } }),
    "list-sessions": () => [], "load-session": () => [], "load-session-images": () => [], "list-strategies": () => [], "tabs-prefs": () => null,
    "update-state": () => ({ phase: "idle", current: "0.0.0" }), "engine-state": () => M.snap,
    "ensure-engine": () => { if (M.engine) throw new Error(M.engine); return {}; },
    "send-message": (p) => { M.sent.push(p); return M.reply; },
  };
  const chans = new Set([...fs.readFileSync(path.join(SHELL, "preload.js"), "utf8").matchAll(/ipcRenderer\.invoke\("([^"]+)"/g)].map((m) => m[1]));
  ok("替身蓋到的通道 preload 都還有(改名就紅)", Object.keys(real).every((k) => chans.has(k)), Object.keys(real).filter((k) => !chans.has(k)));
  for (const c of chans) ipcMain.handle(c, (_e, ...a) => (real[c] ? real[c](...a) : undefined));

  const open = async () => {
    Object.assign(M, { sent: [], reply: { started: true }, engine: null, snap: { phase: "ready", show: false, steps: [] } });
    const w = new BrowserWindow({ width: 1024, height: 760, show: false, webPreferences: { offscreen: true, preload: path.join(SHELL, "preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: true } });
    await w.loadFile(path.join(SHELL, "renderer", "index.html"));
    const js = (s) => w.webContents.executeJavaScript(s, true);
    const until = async (s) => { for (let i = 0; i < 100; i++) { if (await js(s)) return true; await nap(100); } return false; };
    if (!(await until("typeof CS !== 'undefined' && CS_BOOTED && !!CS.loaded"))) { ok("工作頁接回來", false); }
    return { w, js, until, errs: () => js(`[...document.querySelectorAll("#chat-scroll .msg.fault, #chat-scroll .msg.sys")].map((e) => e.textContent.trim()).filter(Boolean)`),
      you: () => js(`[...document.querySelectorAll("#chat-scroll .msg.you")].map((e) => e.textContent.trim())`),
      end: async () => { const sid = M.sent[M.sent.length - 1].sessionId; for (const e of [{ type: "text", text: "好" }, { type: "done" }]) w.webContents.send("turn-event", { sid, ...e }); w.webContents.send("turn-end", { sid, code: 0 }); return until("!running"); } };
  };
  const got = async (n, want) => { for (let i = 0; i < 60 && M.sent.length < n; i++) await nap(100); return M.sent.length === n && M.sent[n - 1].message === want; };
  const type = (s) => `(() => { const ta = document.getElementById("ta"); ta.value = ${JSON.stringify(s)}; ta.dispatchEvent(new Event("input", { bubbles: true })); })()`;

  { const p = await open();
    await p.js(type("這線支撐做多會賺錢嗎")); await p.js(`document.getElementById("btn-send").click()`);
    const a = await got(1, "這線支撐做多會賺錢嗎");
    ok("打字、按送出鈕:主行程收到那句,畫面沒有失敗卡、輸入框清空、回合在跑", a && !(await p.errs()).length && (await p.js(`document.getElementById("ta").value === "" && running`)), { sent: M.sent, errs: await p.errs() });
    ok("…交出去的只有這幾格,帶這條對話的代號", a && (await p.js("sessionId")) === M.sent[0].sessionId && Object.keys(M.sent[0]).filter((k) => M.sent[0][k] !== undefined).every((k) => ["sessionId", "suggestMode", "message", "note", "find", "model", "effort", "viewing"].includes(k)), M.sent[0]);
    ok("…不是從〔找靈感〕送的:note、find 都是 null", M.sent[0].note === null && M.sent[0].find === null, M.sent[0]);
    await p.end(); await p.js(type("第二句")); await p.js(`document.getElementById("ta").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", keyCode: 13, bubbles: true, cancelable: true }))`);
    ok("上一輪結束後按 Enter 送第二句", (await got(2, "第二句")) && !(await p.errs()).length, { sent: M.sent.length, errs: await p.errs() });
    await p.end(); await p.js("resendLast()"); ok("自動重送上一句(resendLast)", await got(3, "第二句"), M.sent.length);
    await p.end(); await p.js(`resendRec(Object.assign(recNew(), { mine: true, text: "卡上那句", attachments: [], typed: true, viewing: { env: "local" } }))`); ok("失敗卡〔再送一次〕(resendRec)", await got(4, "卡上那句"), M.sent.length);
    await p.end(); await p.js(`csSendAway("別頁按下去的那句", { src: "button" })`); ok("別的頁按下去送出(策略庫、報告、版本…都走 csSendAway)", await got(5, "別頁按下去的那句"), M.sent.length);
    ok("…五次都沒有失敗卡", !(await p.errs()).length, await p.errs());
    await p.end(); await p.js(`csSendAway("找幾個點子", { src: "form", note: "idea_find", find: { ch: ["lib"], mkt: "crypto" } })`); const idea = (await got(6, "找幾個點子")) && M.sent[5];
    await p.end(); await p.js(type("換一句")); await p.js(`document.getElementById("btn-send").click()`); const next = (await got(7, "換一句")) && M.sent[6];
    ok("〔找靈感〕那句帶 note 與 find;下一句換了內容就都不帶", idea && idea.note === "idea_find" && !!idea.find && idea.find.mkt === "crypto" && next && next.note === null && next.find === null, [idea, next]);
    p.w.destroy(); }
  { const p = await open();
    await p.js(`setAttachments([{ file: new File(["a,b"], "a.csv", { type: "text/csv" }), name: "a.csv", from: "file" }])`); await p.js(type("看這個檔")); await p.js(`document.getElementById("btn-send").click()`);
    const a = await got(1, "看這個檔"), at = a && M.sent[0].attachments;
    ok("帶附件送出:檔到主行程,附件列清掉", a && at.length === 1 && at[0].name === "a.csv" && !(await p.errs()).length && (await p.until("!attachedFiles.length && document.getElementById('attach-chips').hidden")), { sent: M.sent, errs: await p.errs() });
    p.w.destroy(); }
  { const p = await open();
    M.engine = "pip"; M.snap = { phase: "fail", show: true, steps: [{ k: "engine", st: "fail" }], err: { kind: "other", step: "engine", msg: "pip" } };
    await p.js(type("裝好再送")); await p.js(`document.getElementById("btn-send").click()`);
    const held = await p.until("!!(typeof ENG !== 'undefined' && ENG.held)"), none = M.sent.length === 0;
    M.engine = null; M.snap = { phase: "ready", show: false, steps: [] }; await p.js("engRetry()");
    ok("引擎沒裝好:那句留著;按重試裝好後送出同一句、泡泡只有一則", held && none && (await got(1, "裝好再送")) && (await p.you()).length === 1 && !(await p.errs()).some((x) => /not defined|undefined/.test(x)), { held, sent: M.sent, you: await p.you(), errs: await p.errs() });
    p.w.destroy(); }
  { const p = await open();
    M.reply = { queued: true }; await p.js(type("排隊那句")); await p.js(`document.getElementById("btn-send").click()`);
    ok("名額滿了排隊:送到、沒有失敗卡", (await got(1, "排隊那句")) && !(await p.errs()).length, { sent: M.sent.length, errs: await p.errs() });
    p.w.destroy(); }
  { const p = await open();
    M.reply = {}; await p.js(type("忙線那句")); await p.js(`document.getElementById("btn-send").click()`);
    ok("主行程說這條還在跑:句子放回輸入框", (await got(1, "忙線那句")) && (await p.until(`document.getElementById("ta").value === "忙線那句" && !running`)), await p.errs());
    p.w.destroy(); }

  console.log(red ? `\n${red} 紅` : "\nALL PASS");
  app.exit(red ? 1 : 0);
}).catch((e) => { console.log("FAIL  " + (e && e.stack || e)); app.exit(1); });
}
