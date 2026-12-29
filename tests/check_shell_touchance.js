/* 達錢 TOUCHANCE 的外殼這一半(spec touchance-live-tail-2026-12-03 §12 A7 的機器可測部分;畫面還沒接上資料頁)。跑法:node tests/check_shell_touchance.js
 *   1. 主行程 shell/touchance_local.js:只有 check／start／stop 三個字;非 Windows NOT_WINDOWS;送 touchance_local 一律 trusted;
 *      check 只等 4 秒,daemon 收走沒回 = SENT;錯誤只回代號
 *   2. daemon.js:touchance_local 只准主行程送、參數剛好 {op};main.js 註冊 tc-step、preload 只開 tcStep;打包清單帶這支檔
 *   3. renderer/touchance.js(獨立模組):Mac／雲端的磚停用;連接框 ① ② 過才能按,③ ok／bad／skip 三種都能按;
 *      詳情頁的「K 線比對」從狀態檔讀(關框、重開 app 都還在);休市算正常;埋點:tc_check 是分母、每次開框每個名字一次、
 *      結果類別各一、按了連接看到 ok 才 tc_connected、解除成功才 tc_disconnect
 *   4. pyzmq 是選用組 tc,不進 SDK 的相依樹(runtime/sdk-lock-*) */
const fs = require("fs"), path = require("path"), vm = require("vm");
const SHELL = path.join(__dirname, "..", "shell"), RT = path.join(__dirname, "..", "runtime");
let bad = 0;
const ok = (name, cond, detail) => { console.log((cond ? "ok    " : "FAIL  ") + name + (cond || detail === undefined ? "" : "  ← " + JSON.stringify(detail))); if (!cond) bad++; };

(async () => {
  // ── 1. 主行程 ──
  const T = require(path.join(SHELL, "touchance_local.js"));
  const sent = [];
  let reply = { ok: true, result: { worker: "started" } };
  const host = { send: async (cmd, args, o) => { sent.push({ cmd, args, o }); return reply; } };
  const tw = T.createTouchance({ host: () => host, win: () => true });
  ok("1 三個字 = runtime touchance_local.LOCAL_OPS", JSON.stringify(T.OPS) === JSON.stringify(["check", "start", "stop"])
    && /^LOCAL_OPS = \("check", "start", "stop"\)$/m.test(fs.readFileSync(path.join(RT, "touchance_local.py"), "utf8")));
  ok("1 start:trusted 的 touchance_local {op}、照實回", JSON.stringify(await tw.step("start")) === JSON.stringify({ code: "OK", result: { worker: "started" } })
    && sent[0].cmd === "touchance_local" && JSON.stringify(sent[0].args) === '{"op":"start"}' && sent[0].o.trusted === true && sent[0].o.timeoutMs === 10000);
  reply = { ok: false, error: "UNKNOWN_RESULT" };
  ok("1 check:只等 4 秒,daemon 收走還在跑 → SENT(結果看回報)", (await tw.step("check")).code === "SENT" && sent[1].o.timeoutMs === 4000);
  reply = { ok: false, error: "ValueError: BUSY: a TOUCHANCE check is running" };
  ok("1 錯誤只回代號", JSON.stringify(await tw.step("check")) === '{"code":"BUSY"}');
  ok("1 不在三個字裡 → BAD_ARGS,不送", (await tw.step("order")).code === "BAD_ARGS" && sent.length === 3);
  ok("1 非 Windows → NOT_WINDOWS,不送", (await T.createTouchance({ host: () => host, win: () => false }).step("check")).code === "NOT_WINDOWS" && sent.length === 3);
  ok("1 daemon 沒起來 → DAEMON_DOWN", (await T.createTouchance({ host: () => null, win: () => true }).step("check")).code === "DAEMON_DOWN");

  // ── 2. 接線 ──
  const D = require(path.join(SHELL, "daemon.js"));
  ok("2 daemon.js:touchance_local 只准主行程送(MAIN_ONLY_COMMANDS),不在 UI_COMMANDS", D.MAIN_ONLY_COMMANDS.has("touchance_local") && !D.UI_COMMANDS.has("touchance_local"));
  ok("2 daemon.js:參數剛好 {op},op 是三個字之一", D.argsOk("touchance_local", { op: "check" }, true) && D.argsOk("touchance_local", { op: "stop" }, true)
    && !D.argsOk("touchance_local", { op: "order" }, true) && !D.argsOk("touchance_local", { op: "check", host: "x" }, true) && !D.argsOk("touchance_local", {}, true));
  const main = fs.readFileSync(path.join(SHELL, "main.js"), "utf8"), pre = fs.readFileSync(path.join(SHELL, "preload.js"), "utf8");
  ok("2 main.js 註冊 tc-step(經 fromOurPage 的 handle)、主行程模組拿 _tradeHost 與 WIN", /handle\("tc-step", \(_e, op\) => touchance\(\)\.step\(String\(op \|\| ""\)\), \{ code: "NOT_ALLOWED" \}\);/.test(main)
    && /require\("\.\/touchance_local"\)\.createTouchance\(\{ host: \(\) => _tradeHost, win: \(\) => WIN \}\)/.test(main));
  ok("2 preload 只開 tcStep 一支", /tcStep: \(op\) => ipcRenderer\.invoke\("tc-step", op\),/.test(pre) && (pre.match(/tc-/g) || []).length === 1);
  ok("2 打包清單帶 touchance_local.js", /"touchance_local\.js"/.test(fs.readFileSync(path.join(SHELL, "electron-builder.config.js"), "utf8")));

  // ── 3. renderer/touchance.js ──
  const tracked = [], steps = [];
  let stepReply = { code: "SENT" };
  const ctx = { trackFeature: (n) => tracked.push(n), window: { blave: { tcStep: async (op) => { steps.push(op); return stepReply; } } }, Date, Set, Math, JSON };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(SHELL, "renderer", "touchance.js"), "utf8") + "\n;this.api = { tcTile, tcModal, tcDetail, tcOpen, tcCheck, tcSeen, tcConnect, tcDisconnect, TC, tcTime, tcMatchArgs, TC_FAIL_KEY };", ctx);
  const A = ctx.api;
  ok("3 磚:Windows 本機能按;Mac 本機、雲端視角停用並給原因", JSON.stringify(A.tcTile("local", true)) === '{"enabled":true,"why":null}'
    && JSON.stringify(A.tcTile("local", false)) === '{"enabled":false,"why":"mac"}' && JSON.stringify(A.tcTile("cloud", true)) === '{"enabled":false,"why":"cloud"}');
  ok("3 磚(設計定稿 M3):先判 Windows,Mac 看雲端視角也是 mac 那句(切到這台電腦也接不到)", JSON.stringify(A.tcTile("cloud", false)) === '{"enabled":false,"why":"mac"}');
  const C = (check, extra) => ({ wanted: false, busy: null, check, worker: { status: "idle" }, ...(extra || {}) });
  const full = (match, more) => ({ at: 200, alive: "ok", quote: "ok", match, price: 22845, price_at: 1795499100, match_n: 300, match_rate: match === "bad" ? 0.41 : 1, ...(more || {}) });
  ok("3 連接框:① ② 過,③ ok／bad／skip 三種主鈕都能按", ["ok", "bad", "skip"].every((m) => { const v = A.tcModal(C(full(m)), 100); return v.canConnect && v.match === m && v.phase === "done"; }));
  ok("3 連接框:③ bad 帶相符率、筆數與價格(畫提示句用)", (() => { const v = A.tcModal(C(full("bad")), 100); return v.rate === 0.41 && v.n === 300 && v.price === 22845 && v.priceAt === 1795499100; })());
  const failOf = (why, quote) => A.tcModal(C({ at: 200, alive: quote === undefined ? "fail" : "ok", quote: quote || null, match: "skip", why }), 100);
  ok("3 連接框:① 沒過 → 主鈕不能按,原因分沒偵測到／被拒／元件沒裝好;② 沒過 → noquote",
    ["TC_NOT_RUNNING:absent", "TC_LOGIN_REFUSED:refused", "TC_NO_LIB:nolib", "TC_DOWN:absent"].every((x) => { const [w, k] = x.split(":"), v = failOf(w); return !v.canConnect && v.why === k && v.quote === "none" && v.match === "none"; })
    && (() => { const v = failOf("TC_NO_QUOTE", "fail"); return !v.canConnect && v.alive === "ok" && v.quote === "fail" && v.why === "noquote"; })());
  ok("3 連接框:busy 或狀態檔的結果比這次送出早 → 檢查中(主鈕不能按)", A.tcModal(C(full("ok"), { busy: "check" }), 100).phase === "checking"
    && A.tcModal(C(full("ok", { at: 50 })), 100).phase === "checking" && !A.tcModal(C(null), 100).canConnect && A.tcModal(C(null)).phase === "idle");
  ok("3 詳情頁:K 線比對一直讀狀態檔的 check(關框、重開 app 都還在),連上與休市都算正常,沒連上帶原因、最新一根從 worker",
    JSON.stringify(A.tcDetail(C(full("bad"), { wanted: true, worker: { status: "closed", last_at: 1795499100, last_close: 22845 } })))
      === JSON.stringify({ state: "ok", why: null, lastAt: 1795499100, lastClose: 22845, match: { kind: "bad", at: 200, n: 300, rate: 0.41 } })
    && A.tcDetail(C(full("ok"), { wanted: true, worker: { status: "error", error: "TC_NOT_RUNNING" } })).state === "down"
    && A.tcDetail(C(full("ok"), { wanted: true, worker: { status: "error", error: "TC_NOT_RUNNING" } })).why === "absent"
    && A.tcDetail(C(full("ok"), { wanted: true, worker: { status: "failed", error: "TC_NO_LIB" } })).why === "nolib"
    && A.tcDetail(C(full("ok"), { wanted: true, worker: { status: "running" } })).state === "starting"
    && A.tcDetail(C(full("ok"))).state === "off" && A.tcDetail(null).state === "off");
  // 埋點
  A.tcOpen();
  stepReply = { code: "SENT" };
  await A.tcCheck();
  const sentAt = A.TC.sentAt;
  ok("3 埋點:檢查真的送出 → tc_check(分母)", steps[0] === "check" && tracked.join() === "tc_check" && typeof sentAt === "number");
  A.tcSeen({ touchance_connect: C(null, { busy: "check" }) });
  ok("3 埋點:還在跑不送結果", tracked.join() === "tc_check");
  A.tcSeen({ touchance_connect: C(full("bad", { at: sentAt })) });
  A.tcSeen({ touchance_connect: C(full("bad", { at: sentAt })) });
  ok("3 埋點:③ bad → tc_match_bad,同一次開框只送一次", tracked.join() === "tc_check,tc_match_bad");
  await A.tcCheck();
  A.tcSeen({ touchance_connect: C({ at: sentAt + 5, alive: "fail", why: "TC_NOT_RUNNING" }) });
  ok("3 埋點:重新偵測不重送 tc_check;① 沒偵測到 → tc_fail_absent", tracked.join() === "tc_check,tc_match_bad,tc_fail_absent", tracked);
  A.tcOpen();
  stepReply = { code: "NOT_WINDOWS" };
  await A.tcCheck();
  ok("3 埋點:沒送出去(非 Windows／daemon 沒起來)不算一次檢查", tracked.length === 3);
  stepReply = { code: "SENT" };
  for (const [check, name] of [[{ alive: "fail", why: "TC_LOGIN_REFUSED" }, "tc_fail_refused"], [{ alive: "fail", why: "TC_NO_LIB" }, "tc_fail_nolib"],
    [{ alive: "ok", quote: "fail", why: "TC_NO_QUOTE" }, "tc_fail_noquote"], [full("skip"), "tc_match_skip"]]) {
    A.tcOpen(); tracked.length = 0;
    await A.tcCheck();
    A.tcSeen({ touchance_connect: C({ ...check, at: A.TC.sentAt + 1 }) });
    ok("3 埋點:" + name, tracked.join() === "tc_check," + name, tracked);
  }
  A.tcOpen(); tracked.length = 0;
  await A.tcCheck();
  A.tcSeen({ touchance_connect: C(full("ok", { at: A.TC.sentAt })) });
  ok("3 埋點:③ ok 不另外送(只有 tc_check)", tracked.join() === "tc_check");
  tracked.length = 0;
  stepReply = { code: "OK" };
  await A.tcConnect();
  A.tcSeen({ touchance_connect: C(null, { wanted: true, worker: { status: "running" } }) });
  ok("3 埋點:按了連接、worker 還沒 ok → 不送 tc_connected", tracked.length === 0 && steps[steps.length - 1] === "start");
  A.tcSeen({ touchance_connect: C(null, { wanted: true, worker: { status: "ok", ok_at: 1 } }) });
  A.tcSeen({ touchance_connect: C(null, { wanted: true, worker: { status: "ok", ok_at: 1 } }) });
  ok("3 埋點:worker 第一次 ok → tc_connected 一次", tracked.join() === "tc_connected");
  tracked.length = 0;
  A.tcSeen({ touchance_connect: C(null, { wanted: true, worker: { status: "ok", ok_at: 1 } }) });
  ok("3 埋點:沒按連接(開 app 自動起來)看到 ok 不送", tracked.length === 0);
  stepReply = { code: "BUSY" };
  await A.tcDisconnect();
  stepReply = { code: "OK" };
  await A.tcDisconnect();
  ok("3 埋點:解除成功才 tc_disconnect", tracked.join() === "tc_disconnect" && steps[steps.length - 1] === "stop");
  const tel = require(path.join(SHELL, "telemetry.js"));
  ok("3 每個送出的名字都在 feature_used 白名單", ["tc_check", "tc_connected", "tc_disconnect", "tc_fail_absent", "tc_fail_refused", "tc_fail_noquote", "tc_fail_nolib", "tc_match_bad", "tc_match_skip"]
    .every((n) => tel.EVENTS.feature_used.name.indexOf(n) >= 0) && ["tc_net", "tc_other", "tc_timeout"].every((v) => tel.EVENTS.engine_opt_fail.result.indexOf(v) >= 0));

  // ── 3b. 接上資料頁(0.1.69 renderer/userdata.js)──
  const ud = fs.readFileSync(path.join(SHELL, "renderer", "userdata.js"), "utf8"), tcs = fs.readFileSync(path.join(SHELL, "renderer", "touchance.js"), "utf8");
  const html = fs.readFileSync(path.join(SHELL, "renderer", "index.html"), "utf8");
  ok("3b 〔新增資料〕先問資料從哪來,前三格照走查 0174 A3:收集腳本、手動更新、即時行情,第四格金鑰(ud.src.*,一份);即時行情接達錢那一步、框不重開",
    /udBtn\("btn-out", t\("ud\.add"\), \(\) => udAddOpen\(add\)\)/.test(ud) && /function udAddOpen\(opener\) \{\n  UD\.m = \{ kind: "src" \};\n  udModalShow\(opener\); scSrcPaint\(\);/.test(ud)
    && /\[\["script", scDescPaint\], \["manual", udAddManual\], \["rt", tcRtOpen\], \["key", srcKeyNew\]\]/.test(ud)
    && /function tcRtOpen\(\) \{\n  UD\.m = \{ kind: "tc", step: "rt" \}; tcPaintModal\(\);/.test(tcs) && !/tcAddOpen|tcOpt\(/.test(ud + tcs)
    && /udModalHead\(t\("ud\.src\.rt"\), \(\) => \{ UD\.m = \{ kind: "src" \}; scSrcPaint\(\); \}\)/.test(tcs));
  ok("3b 清單多一列達錢(連過才有);詳情 TC_ID 走 tcPaintDetail、不打 udDetail",
    /const tc = tcListRow\(\); if \(tc\) tb\.appendChild\(tc\);/.test(ud) && /if \(UD\.id === TC_ID\) return tcPaintDetail\(root\);/.test(ud)
    && /if \(UD\.id === TC_ID\) \{ UD\.loading = false;/.test(ud) && /if \(!c \|\| !c\.wanted\) return null;/.test(tcs));
  ok("3b 即時行情那一步:Mac／雲端的磚 disabled、底下一句原因;連接框的主鈕只看 canConnect(③ 不擋)",
    /b\.disabled = !tile\.enabled;/.test(tcs) && /t\(tile\.why === "cloud" \? "tc\.off\.cloud" : "tc\.off\.mac"\)/.test(tcs)
    && /if \(!v\.canConnect \|\| pend \|\| \(TC\.act === "check" && waitShown\("tc"\)\)\) go\.setAttribute\("aria-disabled", "true"\);/.test(tcs));   // 另加的只有檢查在途那兩段(spec loader-2026-12-11 T1)
  ok("3b 關框、返回都停掉重讀回報的計時器", /if \(UD\.m && UD\.m\.kind === "tc" && typeof tcPoll === "function"\) tcPoll\(false\);/.test(ud) && (tcs.match(/tcPoll\(false\)/g) || []).length >= 4);
  ok("3b index.html 載 touchance.js 一次,在 stratrename.js 之後、errreport.js 之前", (html.match(/touchance\.js/g) || []).length === 1
    && /<script src="stratrename\.js"><\/script>\s*<script src="touchance\.js"><\/script>\s*<script src="errreport\.js"><\/script>/.test(html));
  const STR = new Function(fs.readFileSync(path.join(SHELL, "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")();
  const keys = [...new Set([...tcs.matchAll(/"(tc\.[a-zA-Z.]+)"/g)].map((m) => m[1]))];
  ok("3b touchance.js 用到的每個 tc.* 字兩語都有", keys.length > 20 && keys.every((k) => STR.zh[k] && STR.en[k]), keys.filter((k) => !(STR.zh[k] && STR.en[k])));

  // ── 3c. 設計定稿 touchance-copy-2026-12-03 ──
  const po = (lang) => fs.readFileSync(path.join(SHELL, "i18n", lang + ".po"), "utf8");
  const PO = { zh: po("zh"), en: po("en") }, msg = (lang, k) => { const m = new RegExp('^msgid "' + k.replace(/\./g, "\\.") + '"\\nmsgstr "(.*)"$', "m").exec(PO[lang]); return m ? m[1] : null; };
  const FINAL = {
    "ud.src.rt": ["即時行情", "Live Quotes"], "ud.src.rtD": ["接你電腦上的行情軟體，給實盤用。", "Connect quote software on this computer for live trading."],
    "tc.off.mac": ["達錢只有 Windows 版。在裝了達錢的電腦上開 Blave 就能連。", "TOUCHANCE is Windows-only. Open Blave on the computer with TOUCHANCE installed to connect."],
    "tc.off.cloud": ["切到「這台電腦」才能連達錢。", "Switch to \\\"This computer\\\" to connect TOUCHANCE."],
    "tc.ck.alive": ["達錢開著，已登入", "TOUCHANCE Open and Signed In"], "tc.ck.quote": ["最新一根", "Latest Bar"], "tc.ck.match": ["K 線比對", "Bar Check"],
    "tc.ck.price": ["台指期 {price}（{time}）", "TAIEX futures {price} ({time})"],
    "tc.fail.absent": ["沒偵測到達錢，先開啟並登入。", "TOUCHANCE wasn't found. Open it and sign in."],
    "tc.fail.refused": ["達錢沒有接受 Blave 的連線。", "TOUCHANCE refused the connection."],
    "tc.fail.nolib": ["連達錢的元件還沒裝好，重開 Blave 再試。", "The part that connects to TOUCHANCE isn't installed. Restart Blave and try again."],
    "tc.fail.down": ["跟達錢的連線斷了，正在重連。", "The connection to TOUCHANCE dropped. Reconnecting."],
    "tc.fail.start": ["達錢沒連上，再按一次「連接」。", "TOUCHANCE didn't connect. Press Connect again."],
    "tc.match.ok": ["跟 Blave 一樣（{n} 根）", "Same as Blave ({n} bars)"], "tc.match.bad": ["跟 Blave 只有 {x}% 一樣", "Only {x}% same as Blave"],
    "tc.match.badTip": ["實盤對不上時，會自動改用券商或 Blave 的行情。", "When they don't match in live trading, Blave switches to your broker's or its own quotes."],
    "tc.match.skip": ["沒有 Blave 資料可比", "No Blave data to compare"], "tc.recheck": ["重新檢查", "Check Again"],
    "tc.st.down": ["沒連上", "Not Connected"], "tc.st.starting": ["連接中", "Connecting"], "tc.d.last": ["最新一根", "Latest Bar"],
    "tc.d.use": ["用在", "Used For"], "tc.d.useVal": ["實盤 K 線、籌碼", "Live bars, positioning data"], "tc.d.users": ["用它的策略", "Strategies Using It"],
  };
  const off = Object.keys(FINAL).filter((k) => msg("zh", k) !== FINAL[k][0] || msg("en", k) !== FINAL[k][1]);
  ok("3c §1 定稿字兩語逐字(含 M4 用在、M6 bad 拆 tooltip、M8 連接中…、P2-3 tc.fail.down)", off.length === 0, off.map((k) => [k, msg("zh", k), msg("en", k)]));
  const GONE = ["tc.src.q", "tc.src.rt", "tc.src.rtSub", "tc.src.man", "tc.src.manSub", "tc.redetect", "tc.d.match"];
  const rsrc = fs.readdirSync(path.join(SHELL, "renderer")).filter((f) => f.endsWith(".js") && f !== "strings.js").map((f) => fs.readFileSync(path.join(SHELL, "renderer", f), "utf8")).join("\n");
  ok("3c M2／M5:tc.src.*、tc.redetect、tc.d.match 三處都拿掉(po 兩語、strings.js、renderer)", GONE.every((k) => msg("zh", k) === null && msg("en", k) === null && !STR.zh[k] && !STR.en[k] && rsrc.indexOf('"' + k + '"') < 0),
    GONE.filter((k) => msg("zh", k) !== null || STR.zh[k] || rsrc.indexOf('"' + k + '"') >= 0));
  ok("3c M5:連接框與詳情頁共用 tc.ck.match、tc.recheck;0.1.74 詳情頁最新一根改成「台指期 {price}」＋第二段時間(tc.d.lastV;collect-detail-redesign §5),tc.ck.price 只剩連接框", (tcs.match(/t\("tc\.ck\.match"\)/g) || []).length === 2 && (tcs.match(/t\("tc\.recheck"\)/g) || []).length === 2
    && (tcs.match(/t\("tc\.ck\.price", /g) || []).length === 1 && (tcs.match(/t\("tc\.d\.lastV", /g) || []).length === 1);
  { const css = fs.readFileSync(path.join(SHELL, "renderer", "trade.css"), "utf8");
    ok("3c 停用的達錢磚(Mac、雲端)加 is-off:有框沒有底、字 ink-disabled;共用的 .cx-tile:disabled 不動",
      /b\.disabled = !tile\.enabled; if \(!tile\.enabled\) b\.classList\.add\("is-off"\);/.test(tcs)
      && /^\.cx-tile\.is-off \{ background: transparent; border-color: var\(--border-hairline\); \}$/m.test(css) && /^\.cx-tile\.is-off \.n \{ color: var\(--ink-disabled\); \}$/m.test(css)
      && /^\.cx-tile:disabled \{ cursor: not-allowed; \}$/m.test(css)); }
  const at = Date.UTC(2026, 11, 3, 5, 45) / 1000, at2 = Date.UTC(2026, 0, 9, 16, 5) / 1000;
  ok("3c M1:tcTime 是月/日 時:分(台北),跟資料頁清單同一個順序", A.tcTime(at) === "12/03 13:45" && A.tcTime(at2) === "01/10 00:05" && A.tcTime(null) === "", [A.tcTime(at), A.tcTime(at2)]);
  ok("3c M7:相符率用 Math.floor(97.6% 印 97,不印成門檻的 98);P2-1 根數加千分位",
    JSON.stringify(A.tcMatchArgs("bad", 300, 0.976)) === '["tc.match.bad",{"x":"97"}]' && JSON.stringify(A.tcMatchArgs("ok", 12345, 1)) === '["tc.match.ok",{"n":"12,345"}]'
    && JSON.stringify(A.tcMatchArgs("skip")) === '["tc.match.skip",{}]' && !/Math\.round/.test(tcs));
  ok("3c M6:bad 那句是可聚焦的 has-tip,title 與 sr-only 說明都是 tc.match.badTip(連接框與詳情頁同一支)",
    /function tcMatchEl\(/.test(tcs) && /tip\.tabIndex = 0; tip\.title = t\("tc\.match\.badTip"\); tip\.setAttribute\("aria-describedby", why\.id\);/.test(tcs)
    && (tcs.match(/tcMatchEl\(/g) || []).length === 3);
  ok("3c P2-2:停用的磚 aria-describedby 指到磚下那句原因", /note\.id = "tcm-why"; b\.setAttribute\("aria-describedby", note\.id\);/.test(tcs));
  ok("3c P2-3:詳情頁的 TC_DOWN(連線斷了、自己重連)用 tc.fail.down;連接框 ① 照舊算沒偵測到",
    A.tcDetail({ wanted: true, worker: { status: "error", error: "TC_DOWN" } }).why === "down" && A.TC_FAIL_KEY.down === "tc.fail.down"
    && A.tcDetail({ wanted: true, worker: { status: "error", error: "TC_NOT_RUNNING" } }).why === "absent" && failOf("TC_DOWN").why === "absent");

  // ── 4. pyzmq 的落點 ──
  const lit = (re) => { const m = re.exec(main); return m ? m[1] : null; };
  const DEPS = vm.runInNewContext(lit(/const WORKSPACE_DEPS = (\[[\s\S]*?\]);/)), OPT = vm.runInNewContext(lit(/const OPTIONAL_DEPS = (\[[\s\S]*?\]);\n/));
  const locks = fs.readdirSync(RT).filter((f) => /^sdk-lock/.test(f));
  ok("4 pyzmq==27.3.0 排在美股那組後面(後面只有 0.2.9 的 pyppmd)、是選用組 tc(裝不起來不擋引擎)", DEPS.slice(-2).join() === "pyzmq==27.3.0,pyppmd==1.3.3" && OPT.some((g) => g.id === "tc" && g.names.join() === "pyzmq"));
  const LOCK = vm.runInNewContext(lit(/const WORKSPACE_LOCK = (\[[\s\S]*?\]);/));
  ok("4 鎖檔只為 pyzmq 換 key、內容不動(稽核 12-03 S3):沒有 pyzmq、python-dateutil 仍是 3.x、soupsieve 仍是 3.x、six 還在(要升請另開一顆 commit 跑全套 lib 測試)",
    !LOCK.some((l) => /^pyzmq==/.test(l)) && LOCK.includes("python-dateutil==3.0.0") && LOCK.includes("soupsieve==3.0.4") && LOCK.includes("six==1.17.0"), LOCK.filter((l) => /dateutil|soupsieve|six/.test(l)));
  ok("4 runtime/sdk-lock-* 不含 pyzmq(SDK 的相依樹不放它)", locks.length > 0 && locks.every((f) => !/pyzmq/i.test(fs.readFileSync(path.join(RT, f), "utf8"))), locks);
  ok("4 import zmq 只在 lib/touchance_quote.py(Mac 上不會執行到)", !/import zmq/.test(fs.readdirSync(path.join(__dirname, "..", "lib")).filter((f) => f.endsWith(".py") && f !== "touchance_quote.py")
    .map((f) => fs.readFileSync(path.join(__dirname, "..", "lib", f), "utf8")).join("\n")));

  console.log(bad ? `\n${bad} 紅` : "\nALL PASS");
  process.exit(bad ? 1 : 0);
})();
