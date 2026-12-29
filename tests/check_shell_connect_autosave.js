// 配置頁〔連接帳戶〕之後自動儲存、再開啟動框(spec connect-autosave-2026-12-15 §2、§10-3 測試清單;Wei 12-16 裁示)。不開窗:
//   ① portfolio.js cfgAutoNext 純判斷:§10-3 每一條各一列(對帳器活著、舊 runtime、沒有草稿、焦點在金額格、第一次讀帳、頁首主鈕不是啟動、改表、離開…)
//   ② cfgAutoCheck／cfgAutoSave 的執行:開框只一次、開框走 trGoClick、記號清掉的時機、送出走 trCfOpen({ auto })
//   ③ 接線:〔連接帳戶〕只在沒連帳戶＋有草稿時取代〔儲存〕、停用條件同〔儲存〕、只有收下金鑰(cxModalClose(true))才排記號;沒有草稿的〔連接帳戶〕不排
// trCfOpen({ auto }) 的送出行為(if_idle、RECONCILER_ALIVE、被拒草稿留著)在 check_shell_portfolio.js 的假 DOM 段。
// 跑法:node tests/check_shell_connect_autosave.js
const path = require("path"), fs = require("fs"), vm = require("vm");
const R = path.join(__dirname, "..", "shell", "renderer");
const J = JSON.stringify;
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || !info ? "" : "\n      " + info)); if (!c) red++; };
const tr = fs.readFileSync(path.join(R, "trade.js"), "utf8"), po = fs.readFileSync(path.join(R, "portfolio.js"), "utf8");
const cutF = (s, n) => { const i = s.indexOf("function " + n + "("); if (i < 0) return ""; let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, k + 1); } return ""; };
const mapSrc = (po.match(/^const CFG_AUTO_FEATURE = \{[\s\S]*?\};\n/m) || [""])[0].replace(/^const /, "var ");

// ── ① cfgAutoNext
const ctx = vm.createContext({});
vm.runInContext(cutF(po, "cfgAutoNext"), ctx);
const next = (w, x) => ctx.cfgAutoNext(w, x);
// 存檔那一段的預設:人在配置頁、單帳戶、第一份回報帶出這一家、有草稿、沒別的框、沒在打字、機器有 if_idle、回報新鮮、對帳器沒在跑、沒有重開沒確認、不會平掉帳上部位
const S0 = { here: true, multi: false, bound: true, draft: true, modal: false, typing: false, ifIdle: true, fresh: true, recAlive: false, unconfirmed: false, closesHeld: false, addsTypeB: false };
// 開框那一段的預設:存好、沒改表、沒失敗、沒過場、第一次讀帳回來了、回報帶回剛存的金額、狀態穩定、頁首主鈕是〔啟動下單〕
const T0 = { here: true, draft: false, failed: false, unconfirmed: false, modal: false, typing: false, pending: false, firstRead: false, applied: true, saving: false, chatting: false, settling: false, goKey: "po.goIdle" };
const SAVE = { phase: "save" }, START = { phase: "start" };
const is = (v, act, ev) => v.act === act && v.ev === (ev === undefined ? null : ev);
const row = (name, w, x, act, ev) => { const v = next(w, x); ok("① " + name, is(v, act, ev), J(v)); };
row("沒有記號:什麼都不做", null, S0, "wait");
row("送出中(saving):不重送", { phase: "saving" }, S0, "wait");
row("全部成立:存", SAVE, S0, "save");
row("第一份列出這家的回報還沒到(save_routing.bound 空):等,不設時間上限", SAVE, Object.assign({}, S0, { bound: false }), "wait");
row("對帳器活著(回報 alive / 監督者 running):不自動存,退回一般儲存", SAVE, Object.assign({}, S0, { recAlive: true }), "drop", "cfg_as_skip");
row("舊 runtime(回報沒有 amounts_if_idle):不自動存", SAVE, Object.assign({}, S0, { ifIdle: false }), "drop", "cfg_as_skip");
row("下單機狀態讀不到(不新鮮):不自動存", SAVE, Object.assign({}, S0, { fresh: false }), "drop", "cfg_as_skip");
row("重開沒確認停住:不自動存", SAVE, Object.assign({}, S0, { unconfirmed: true }), "drop", "cfg_as_skip");
row("草稿移出／歸 0 的策略帳上可能還有部位(啟動框不列那筆賣單):不自動存", SAVE, Object.assign({}, S0, { closesHeld: true }), "drop", "cfg_as_skip");
row("草稿新增 Type B(或判不出型別)的策略:不自動存(新選入會被機器背景跑一次,spec R3)", SAVE, Object.assign({}, S0, { addsTypeB: true }), "drop", "cfg_as_skip");
row("多帳戶主機:不自動存", SAVE, Object.assign({}, S0, { multi: true }), "drop", "cfg_as_skip");
row("離開配置頁:不自動存、記號清掉", SAVE, Object.assign({}, S0, { here: false }), "drop", "cfg_as_skip");
row("那一刻草稿已經不在(自己存了、還原了):不送、不記", SAVE, Object.assign({}, S0, { draft: false }), "drop", null);
row("焦點在金額格:等打完", SAVE, Object.assign({}, S0, { typing: true }), "wait");
row("有別的框開著:等", SAVE, Object.assign({}, S0, { modal: true }), "wait");
row("存好、頁首主鈕是〔啟動下單〕(dead):開框", START, T0, "open");
row("存好、頁首主鈕是〔啟動下單〕(halted,解除連接後接回 4c):開框", START, Object.assign({}, T0, { goKey: "po.goHalt" }), "open");
row("頁首主鈕不是可按的〔啟動下單〕(在跑、全部金額 0、要確認帳戶…):不開、記號清掉", START, Object.assign({}, T0, { goKey: null }), "drop", "cfg_start_nogo");
row("還沒連帳戶那一格(tr.noAccount)不算啟動:不開", START, Object.assign({}, T0, { goKey: "tr.noAccount" }), "drop", "cfg_start_nogo");
row("第一次讀帳還沒回來:等(判不出補齊要不要下單)", START, Object.assign({}, T0, { firstRead: true }), "wait");
row("回報還沒帶回剛存的金額、存檔還在等回報:等(頁首主鈕還照舊的算)", START, Object.assign({}, T0, { applied: false, saving: true }), "wait");
row("存檔已等到回報、回報卻不是剛存的那份(別處改了金額):放掉、記 cfg_start_nogo(§11-2)", START, Object.assign({}, T0, { applied: false, saving: false }), "drop", "cfg_start_nogo");
row("對話框正在組字或有沒送出的字(焦點在對話框):等(§11-7)", START, Object.assign({}, T0, { chatting: true }), "wait");
row("順序 §11-3:連接失敗排在改了表之前", START, Object.assign({}, T0, { failed: true, draft: true }), "drop", "cfg_start_stuck");
row("順序 §11-3:回報不是剛存的那份排在改了表之前", START, Object.assign({}, T0, { applied: false, draft: true }), "drop", "cfg_start_nogo");
row("順序 §11-3:改了表排在重開沒確認(主鈕)之前", START, Object.assign({}, T0, { draft: true, unconfirmed: true }), "drop", "cfg_start_edit");
row("順序 §11-3:離開排在連接失敗之前", START, Object.assign({}, T0, { here: false, failed: true }), "drop", "cfg_start_left");
row("狀態還在讀取／開通中:等", START, Object.assign({}, T0, { settling: true }), "wait");
row("剛按了啟動／暫停(過場):等", START, Object.assign({}, T0, { pending: true }), "wait");
row("焦點在金額格:不開(等)", START, Object.assign({}, T0, { typing: true }), "wait");
row("有別的框開著:不開(等)", START, Object.assign({}, T0, { modal: true }), "wait");
row("等的時候機器重開過、沒確認停住(頁首主鈕是暫停那一側):不開", START, Object.assign({}, T0, { unconfirmed: true }), "drop", "cfg_start_nogo");
row("存好之後又改了表:不開、記號清掉", START, Object.assign({}, T0, { draft: true }), "drop", "cfg_start_edit");
row("離開這頁:不開、記號清掉", START, Object.assign({}, T0, { here: false }), "drop", "cfg_start_left");
row("連接失敗(讀帳失敗、金鑰被拒):不開、記號清掉", START, Object.assign({}, T0, { failed: true }), "drop", "cfg_start_stuck");
row("離開優先於其他判斷(人不在頁上就不開,即使主鈕可按)", START, Object.assign({}, T0, { here: false, goKey: "po.goIdle" }), "drop", "cfg_start_left");
row("改表優先於等第一次讀帳", START, Object.assign({}, T0, { draft: true, firstRead: true }), "drop", "cfg_start_edit");

// ── ② cfgAutoCheck／cfgAutoSave
{ const log = [];
  const c2 = vm.createContext({ log, ENV: { cur: "local" }, $: (id) => ({ id }), trackFeature: (n) => log.push("track:" + n), trGoClick: (b) => { log.push("go:" + (b && b.isConnected === true && typeof b.focus === "function" ? "opener" : "?")); return c2.GO; }, GO: "start", FACTS: null,
    cfgAutoFacts: () => c2.FACTS, trCfOpen: (o) => { log.push("cf:" + J({ auto: o.auto, names: o.names })); c2.CF = o; return c2.HOW; }, HOW: "sent", trNames: () => ["a"], trBase: () => ({ a: 1 }) });
  vm.runInContext(mapSrc + cutF(po, "cfgAutoNext") + cutF(po, "cfgAutoCheck") + cutF(po, "cfgAutoSave") + cutF(po, "cfgAutoOpener"), c2);
  const run = (bag, facts) => { c2.TR = bag; c2.FACTS = facts; log.length = 0; vm.runInContext("cfgAutoCheck()", c2); return log.slice(); };
  { const bag = { env: "local", cfgAuto: { phase: "start" }, bad: {} };
    const a = run(bag, T0), b = run(bag, T0);
    ok("② 開框:走 trGoClick(opener 是取消後落儲存列的那個)、記 cfg_start_open、記號先清掉;下一輪不再開(只開一次)", J(a) === J(["go:opener", "track:cfg_start_open"]) && bag.cfgAuto === null && b.length === 0, J([a, b])); }
  { const bag = { env: "local", cfgAuto: { phase: "start" }, bad: {} }; c2.GO = "acct";
    const a = run(bag, T0); c2.GO = "start";
    ok("② trGoClick 實際走的不是啟動(例如要確認帳戶):記 cfg_start_nogo", J(a) === J(["go:opener", "track:cfg_start_nogo"]) && bag.cfgAuto === null, J(a)); }
  { const bag = { env: "local", cfgAuto: { phase: "start" }, bad: {} };
    const a = run(bag, Object.assign({}, T0, { firstRead: true }));
    ok("② 等的時候不開也不清記號", a.length === 0 && bag.cfgAuto && bag.cfgAuto.phase === "start", J([a, bag.cfgAuto])); }
  { const bag = { env: "local", cfgAuto: { phase: "save" }, bad: {}, cfgSettles: [() => log.push("settle")] };
    const a = run(bag, S0);
    ok("② 存:先跑每一格的離開欄位驗證,再走 trCfOpen({ auto: true })、記號進 saving", J(a) === J(["settle", 'cf:{"auto":true,"names":["a"]}']) && bag.cfgAuto.phase === "saving", J([a, bag.cfgAuto]));
    const w = bag.cfgAuto; c2.CF.onSaved({ a: 5 });
    ok("② 存好(onSaved):記 cfg_as_ok、記號換成等開框、記下送出的金額與 ack 時刻(判存檔還在不在等回報)", log[log.length - 1] === "track:cfg_as_ok" && bag.cfgAuto && bag.cfgAuto.phase === "start" && J(bag.cfgAuto.sent) === '{"a":5}' && typeof bag.cfgAuto.ackAt === "number" && Date.now() - bag.cfgAuto.ackAt < 5000 && bag.cfgAuto !== w, J(bag.cfgAuto));
    c2.CF.onFail();
    ok("② 同一次送出的回呼只算一次(之後的 onFail 不蓋掉)", log.filter((x) => /cfg_as_/.test(x)).length === 1 && bag.cfgAuto && bag.cfgAuto.phase === "start", J(log)); }
  for (const [cb, ev] of [["onBusy", "cfg_as_busy"], ["onFail", "cfg_as_refused"], ["onSkip", "cfg_as_skip"]]) {
    const bag = { env: "local", cfgAuto: { phase: "save" }, bad: {} };
    run(bag, S0); c2.CF[cb]();
    ok("② " + cb + ":記 " + ev + "、記號清掉(不開框)", log[log.length - 1] === "track:" + ev && bag.cfgAuto === null, J([log, bag.cfgAuto])); }
  { const bag = { env: "local", cfgAuto: { phase: "save" }, bad: {} }; c2.HOW = undefined;
    const a = run(bag, S0); c2.HOW = "sent";
    ok("② trCfOpen 沒送出(守門擋下):記 cfg_as_skip、記號清掉", a[a.length - 1] === "track:cfg_as_skip" && bag.cfgAuto === null, J(a)); }
  { const bag = { env: "local", cfgAuto: { phase: "save" }, bad: { a: "x" }, cfgSettles: [] };
    const a = run(bag, S0);
    ok("② 跑完驗證還有看不懂的格:不送、記 cfg_as_skip", J(a) === J(["track:cfg_as_skip"]) && bag.cfgAuto === null, J(a)); }
  { const bag = { env: "cloud", cfgAuto: { phase: "save" }, bad: {} };
    const a = run(bag, S0);
    ok("② 雲端那一袋不做(記號直接清掉、不送)", a.length === 0 && bag.cfgAuto === null, J(a)); }
}

// ── ③ 接線
{ const bar = (tr.match(/const paintBar = \(\) => \{[\s\S]*?\n  \};\n/) || [""])[0];
  ok("③ 〔連接帳戶〕取代〔儲存〕:有草稿、沒在失敗、trCfgCxDraft(這台電腦、單帳戶、noaccount、一家都沒連);只剩〔還原〕＋〔連接帳戶〕",
    /const cxDraft = dirty && TR\.save !== "failed" && trCfgCxDraft\(\);/.test(bar) && /if \(cxDraft\) \{[\s\S]*?bar\.append\(rv, cb\); return;\n    \}/.test(bar)
    && /function trCfgCxDraft\(\) \{\n  const r = trReport\(\);\n  return TR\.env === "local" && !!r && r\.amounts_if_idle === true && !trMulti\(r\) && envHeadState\(TR\.st, Date\.now\(\)\) === "noaccount" && trNoVenueYet\(r\);/.test(tr));
  ok("③ 〔連接帳戶〕停用條件同〔儲存〕(saveOff:壞格、設定讀不到、只有留空新列、正在解除),按下先跑驗證、還是不行就不開框",
    /cb\.disabled = saveOff\(\); svBtn = cb;/.test(bar) && /cb\.addEventListener\("click", \(\) => \{ settles\.forEach\(\(f\) => f\(\)\); if \(anyBad\(\) \|\| saveOff\(\)\) return; trackFeature\("cfg_cx_draft"\); cxModalOpen\(cb, undefined, \(\) => cfgAutoArm\(TR_BAGS\.local, CXF\.venue\)\); \}\);/.test(bar)
    && /const saveOff = \(\) => anyBad\(\) \|\| stale \|\| cfgBad \|\| onlyBlank\(\) \|\| ubOn\(\);/.test(tr));
  ok("③ 沒有草稿的〔連接帳戶〕(tr.noAccount 那一格)不帶 onConnected:連完不自動存(裁示 4)", /if \(goKey === "tr\.noAccount"\) \{[\s\S]*?cb\.addEventListener\("click", \(\) => cxModalOpen\(cb\)\);/.test(bar));
  ok("③ 記號只在收下金鑰時排:cxModalClose 只有 connected === true 才叫 onConnected(逾時、取消、handoff 都不叫)",
    /if \(connected === true && cb\) cb\(\);/.test(cutF(tr, "cxModalClose")) && (po.match(/cfgAutoArm\(/g) || []).length === 1 && (tr.match(/cfgAutoArm\(/g) || []).length === 1);
  ok("③ 每一輪輪詢只在本機那一袋跑 cfgAutoCheck", /if \(typeof cfgAutoCheck === "function"\) trWith\(L, cfgAutoCheck\);/.test(cutF(tr, "trPoll")));
  ok("③ 儲存列「去啟動」與開框共用同一道守門(trCfgGoKey)", /const goKey = !dirty && !routeDirty \? trCfgGoKey\(cfgBad\) : null;/.test(bar) && /goKey: trCfgGoKey\(trCfgUnread\(r\)\)/.test(cutF(po, "cfgAutoFacts")));
  const facts = cutF(po, "cfgAutoFacts");
  ok("③ 第二道:對帳器判斷看 trRecRunning＋回報 alive＋監督者 running 三者任一;回報新鮮要下單機活著;能力旗標 amounts_if_idle",
    /recAlive: trRecRunning\(st\) \|\| !!\(r\.reconciler && r\.reconciler\.alive\) \|\| !!\(sup && sup\.running === true\)/.test(facts) && /fresh: !!\(st && st\.alive && st\.report\)/.test(facts) && /ifIdle: r\.amounts_if_idle === true/.test(facts));
  ok("③ 會平掉部位的草稿:換合約草稿一律算;已存 >0、送出不是 >0、帳上不是確定沒有(trStratHeld !== false)", /closesHeld: trCtDirty\(trNames\(\)\) \|\| Object\.keys\(stored\)\.some\(\(n\) => Number\(stored\[n\]\) > 0 && !\(Number\(cur\[n\]\) > 0\) && trStratHeld\(n\) !== false\)/.test(facts));
  ok("③ 在配置頁 = 這台電腦視角、本機那一袋、策略組合 › 配置", /here: ENV\.cur === "local" && S === TR_BAGS\.local && S\.open && S\.view === "po" && S\.poTab === "cfg"/.test(facts));
  ok("③ 埋點名字都在外殼白名單上", (() => { const F = require(path.join(__dirname, "..", "shell", "telemetry.js")).EVENTS.feature_used.name;
    return ["cfg_cx_draft", "cfg_as_ok", "cfg_as_refused", "cfg_as_busy", "cfg_as_skip", "cfg_start_open", "cfg_start_left", "cfg_start_edit", "cfg_start_stuck", "cfg_start_nogo"].every((n) => F.indexOf(n) >= 0); })());
}
// ── ⑥ 取消啟動框後的焦點(spec §11-6):儲存列的〔到自動下單啟動〕;「已儲存」那幾秒先收掉重畫;沒有那顆回頁標題
{ const run = (save, hasGo, goOff) => { const log = [], S = { save, sig: { cfg: 1 } };
    const cls = new Set(), ls = [];
    const go = { disabled: !!goOff, classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c) }, addEventListener: (ev, f, o) => ls.push({ ev, f, once: !!(o && o.once) }),
      focus: (o) => log.push("focus:go-start" + (cls.has("is-auto-focus") ? "+ring" : "") + (o && o.focusVisible === true ? "+visible" : "")) }, h = { focus: (o) => log.push("focus:po-h" + (o ? "+opt" : "")) };
    const c7 = vm.createContext({ TR: S, poPaintCfg: () => log.push("repaint"), $: (id) => (id === "po-cfg" ? { querySelector: (q) => (hasGo && q === '[data-fk="go-start"]' ? go : null) } : id === "po-h" ? h : null) });
    vm.runInContext(cutF(po, "cfgAutoOpener"), c7); const o = vm.runInContext("cfgAutoOpener(TR)", c7); o.focus(); return { log, save: S.save, connected: o.isConnected, cls, ls }; };
  const a = run(null, true), b = run("saved", true), c = run(null, false), d = run(null, true, true);
  ok("⑥ 取消後焦點落〔到自動下單啟動〕;「已儲存」時先收掉重畫;沒有那顆或停用回頁標題",
    J(a.log) === J(["focus:go-start+ring+visible"]) && a.connected === true && J(b.log) === J(["repaint", "focus:go-start+ring+visible"]) && b.save === null && J(c.log) === J(["focus:po-h"]) && J(d.log) === J(["focus:po-h"]), J({ a, b, c, d }));
  // 焦點環(設計師 12-16,canon interaction.md;同 library.js libOwnedTry):focus 前掛 is-auto-focus、帶 focusVisible;失焦拿掉(只綁一次)
  const bl = a.ls.filter((x) => x.ev === "blur"); if (bl.length) bl[0].f();
  ok("⑥ 帶到〔到自動下單啟動〕的焦點畫圈:focus 前掛 is-auto-focus、帶 focusVisible;blur 只綁一次、失焦拿掉記號;回頁標題那條不掛",
    bl.length === 1 && bl[0].once === true && a.cls.size === 0 && c.cls.size === 0 && d.cls.size === 0, J({ ls: a.ls.map((x) => [x.ev, x.once]), cls: [...a.cls] }));
  const css = fs.readFileSync(path.join(R, "trade.css"), "utf8");
  ok("⑥ is-auto-focus 的圈同全域 :focus-visible(2px --focus-ring、offset 2),只在 :focus 時畫、只限儲存列", /^\.pf-savebar \.is-auto-focus:focus \{ outline: 2px solid var\(--focus-ring\); outline-offset: 2px; \}/m.test(css));
  // 啟動框開出來時焦點在〔取消〕:三個框(啟動、先存再啟動、統一第一次真錢)都沒傳 focus／single,confirmBox 預設落 del-cancel,不掛圈
  const app = fs.readFileSync(path.join(R, "app.js"), "utf8"), pres = fs.readFileSync(path.join(R, "president.js"), "utf8");
  const boxArgs = (src, fn) => { const f = cutF(src, fn); return [...f.matchAll(/confirmBox\(/g)].length > 0 && !/\bfocus: |\bsingle: /.test(f) && !/is-auto-focus/.test(f); };
  ok("⑥ 啟動框起始焦點是〔取消〕:trAskStart／trAskSaveStart／presFirstGate 不傳 focus、single,confirmBox 沒指定時落 del-cancel;不畫自動焦點圈",
    boxArgs(tr, "trAskStart") && boxArgs(tr, "trAskSaveStart") && boxArgs(pres, "presFirstGate") && /else if \(single\) \$\("del-ok"\)\.focus\(\); else \$\("del-cancel"\)\.focus\(\);/.test(app.slice(app.indexOf("function confirmBox("), app.indexOf("\nfunction ", app.indexOf("function confirmBox(") + 1)))); }

// ── ⑦ 連接框收下金鑰、從配置頁草稿連的:焦點落配置頁儲存列,不跳側欄「自動下單」(開發版截圖 b5)
{ const run = (armed, ok, bar, pre) => { const log = [];
    const el = (id) => ({ id, hidden: id !== "cx-scrim", inert: false, textContent: "", offsetParent: null, disabled: false,
      classList: { remove() {}, add() {} }, focus: () => log.push("focus:" + id),
      querySelector: (q) => (id === "po-cfg" && bar && /\.pf-savebar \[data-fk="save"\]/.test(q) ? { disabled: bar === "off", focus: () => log.push("focus:save") } : null) });
    const els = {}, L = { open: true, view: "po", poTab: "cfg", cfgAuto: pre ? { phase: "save" } : null, sig: {} };
    const c8 = vm.createContext({ ENV: { cur: "local" }, TR_BAGS: { local: L }, CXF: { env: "local" }, cxOpener: null, CXW: { cb: armed ? () => { L.cfgAuto = { phase: "save" }; } : null },
      $: (id) => els[id] || (els[id] = el(id)), cxForget() {}, cxBag: () => L, hoPaint() {} });
    vm.runInContext("var cxOpener = this.cxOpener, CXW = this.CXW;\n" + cutF(tr, "cxModalClose") + cutF(po, "cfgAutoStay") + cutF(po, "cfgAutoFocusBar"), c8);
    vm.runInContext(`cxModalClose(${J(ok)})`, c8); return log; };
  const a = run(true, true, "on"), b = run(true, true, "off"), c = run(true, true, null), d = run(false, true, "on"), e = run(true, false, "on"), f = run(false, false, "on", true), g = run(false, "handoff", "on", true);
  ok("⑦ 收下金鑰＋配置頁草稿連的:焦點落儲存列〔儲存〕;那顆停用或不在 → 頁標題;沒排記號、沒接上(含之前已排記號、這次取消或交給 agent)→ 照舊",
    J(a) === J(["focus:save"]) && J(b) === J(["focus:po-h"]) && J(c) === J(["focus:po-h"]) && J(d) === J(["focus:tr-nav"]) && J(e) === J(["focus:tr-nav"])
    && J(f) === J(["focus:tr-nav"]) && J(g) === J(["focus:tr-nav"]), J({ a, b, c, d, e, f, g })); }

// ── ⑤ 券商(群益本機、統一、永豐)開通完成:從配置頁草稿連的留在配置頁(cfgAutoStay),其他照舊帶到自動下單頁(Wei 12-16)
{ const read = (f) => fs.readFileSync(path.join(R, f), "utf8");
  const run = (file, fn, setup, armed, onPage) => {
    const log = [], L = { open: true, view: onPage === false ? "trade" : "po", poTab: "cfg", cfgAuto: null };
    const c5 = vm.createContext({ log, ENV: { cur: "local" }, TR_BAGS: { local: L }, TR: L,
      $: () => ({ getAttribute: () => "false" }), trOpen: () => log.push("trOpen"), caplTrack: () => {}, presTrack: () => {},
      cxModalClose: (ok) => { log.push("close:" + ok); if (ok === true && armed) L.cfgAuto = { phase: "save" }; } });
    vm.runInContext(setup + "\n" + cutF(po, "cfgAutoStay") + cutF(read(file), fn), c5);
    vm.runInContext(fn + "()", c5); return log; };
  const cases = [["sinopac.js", "spPrimary", "var SP = { view: 'done', kc: null };"], ["fubon.js", "fbPrimary", "var FB = { view: 'done' };"],
    ["capital_local.js", "caplPrimary", "var CAPL = { view: 'x' }; function caplFootSpec() { return { go: 'cap.finish' }; }"],
    ["president.js", "presPrimary", "var PRES = { view: 'd-done' };"]];
  for (const [f, fn, setup] of cases) {
    const stay = run(f, fn, setup, true), plain = run(f, fn, setup, false), away = run(f, fn, setup, true, false);
    ok("⑤ " + fn + " 開通完成:配置頁草稿連的 → 關框、留在配置頁(不 trOpen);沒排記號 → 照舊到自動下單頁;人不在配置頁 → 照舊",
      J(stay) === J(["close:true"]) && J(plain) === J(["close:true", "trOpen"]) && J(away) === J(["close:true", "trOpen"]), J({ stay, plain, away })); }
  { const c6 = vm.createContext({ ENV: { cur: "cloud" }, TR_BAGS: { local: { open: true, view: "po", poTab: "cfg", cfgAuto: { phase: "save" } } } });
    vm.runInContext(cutF(po, "cfgAutoStay"), c6);
    const cloud = vm.runInContext("cfgAutoStay()", c6); c6.ENV.cur = "local"; c6.TR_BAGS.local.cfgAuto.phase = "start"; const later = vm.runInContext("cfgAutoStay()", c6);
    ok("⑤ cfgAutoStay:看雲端視角、或記號已經過了存檔那段 → 不留", cloud === false && later === false, J([cloud, later])); }
}
// ── ④ 主行程的參數檢查(daemon.argsOk;本機 daemon.send 與雲端 cloud-send 都先過這道):if_idle 只收 true
{ const { argsOk } = require(path.join(__dirname, "..", "shell", "daemon.js"));
  const m = { a: 500, b: 0 };
  ok("④ argsOk amounts:帶 if_idle: true 放行(含換合約那一步);不帶照舊放行",
    argsOk("amounts", { amounts: m, if_idle: true }) === true && argsOk("amounts", { amounts: m }) === true && argsOk("amounts", { amounts: { TXF1: 1 }, contracts: { TXF1: "MXF" }, if_idle: true }) === true);
  ok("④ argsOk amounts:if_idle 不是 true(false、字串、1、null)一律拒收;其他多出來的鍵照舊拒收",
    [false, "true", 1, null].every((v) => argsOk("amounts", { amounts: m, if_idle: v }) === false) && argsOk("amounts", { amounts: m, if_idle: true, x: 1 }) === false); }
console.log(red ? `\n${red} 項沒過` : "\nALL PASS");
process.exit(red ? 1 : 0);
