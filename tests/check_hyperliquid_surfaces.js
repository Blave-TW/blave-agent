// Hyperliquid 在電腦版的入口(spec hyperliquid-trading §3.8、§12):閘門同值、關著時每一層看不到、開發版測試網開得起來、連接框那條流程。
// 不起 Electron:連接框的函式從 trade.js 原文切出來跑,DOM 是假的。主行程那一側在 check_shell_hyperliquid_local.js。
// 跑法:node tests/check_hyperliquid_surfaces.js
const fs = require("fs"), path = require("path");
const ROOT = path.join(__dirname, ".."), read = (p) => fs.readFileSync(path.join(ROOT, p), "utf8");
const CC = require("../shell/cloudcmd");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const J = JSON.stringify, src = read("shell/renderer/trade.js"), main = read("shell/main.js");
const cut = (n) => { const i = src.search(new RegExp("(?:async )?function " + n + "\\(")); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error(n); };
const table = src.slice(src.indexOf("const PAPER = "), src.indexOf("\nfunction trEl("));

(async () => {
  // ── ① 閘門 ──
  const m = /const HYPERLIQUID = "hyperliquid", HYPERLIQUID_VERIFIED_MODES = (\[[^\]\n]*\]);/.exec(src);
  ok("① trade.js 與 cloudcmd.js 同值", !!m && J(JSON.parse(m[1])) === J(CC.HYPERLIQUID_VERIFIED_MODES));
  for (const f of ["lib/venue_traits.py", "runtime/venue_traits.py"]) {
    const row = /\n    "hyperliquid": \{([\s\S]*?)\n    \},/.exec(read(f)), v = row && /"verified_modes": \(([^)]*)\)/.exec(row[1]);
    if (!row) { console.log("SKIP  ① " + f + " 還沒有 hyperliquid 列(int/026-hl 還沒合):沒有跟機器端比對"); continue; }
    ok("① 跟 " + f + " 同值", !!v && J([...v[1].matchAll(/"(\w+)"/g)].map((x) => x[1])) === J(CC.HYPERLIQUID_VERIFIED_MODES), v && v[1]);
  }
  const t = (k, v) => k + (v ? J(v) : "");
  const tables = (testnet) => new Function("window", "t", table.replace(/^const /gm, "var ") + "\n" + cut("trEnvNames") + cut("trVenueLabel") + "return { local: cxVenuesFor('local'), cloud: cxVenuesFor('cloud'), names: trEnvNames('hyperliquid'), label: trVenueLabel('hyperliquid'), ccy: trVenueCcy('hyperliquid') };")(testnet === null ? undefined : { blave: { hlTestnet: testnet } }, t);
  const open = CC.HYPERLIQUID_VERIFIED_MODES.length > 0, off = tables(false), on = tables(true);
  ok("① 還沒開:兩個視角都不列;解除綁定的名字拿得到", off.local.includes("hyperliquid") === open && off.cloud.includes("hyperliquid") === open && J(off.names) === J(["hyperliquid_api_key", "hyperliquid_secret_key"]) && off.label === "Hyperliquid");
  ok("① 開發版接測試網:兩個視角都列在最後、USDC", on.local[on.local.length - 1] === "hyperliquid" && on.cloud[on.cloud.length - 1] === "hyperliquid" && on.ccy === "USDC");
  ok("① 測試網只有開發版、只看啟動的環境;常駐程式與對話回合帶同一份", /const HL_TESTNET = !app\.isPackaged && process\.env\.BLAVE_HL_TESTNET === "1";/.test(main) && /^if \(HL_TESTNET\) PY_ENV\.BLAVE_HL_TESTNET = "1";$/m.test(main));
  { const i = main.indexOf('handle("hl-connect"'), b = main.slice(i, main.indexOf("}, hlDenied);", i));
    ok("① 主行程自己也看閘門(畫面叫不動沒開放的)", i > 0 && /^\s*if \(!hlOpen\(\)\) return/m.test(b) && b.indexOf("hlOpen") < b.indexOf("hyperliquid()"));
    ok("① 沒有貼金鑰那條路", CC.connectSecrets({ venue: "hyperliquid", apiKey: "0xaaaaaaaa", secret: "0xbbbbbbbb" }, () => true, 1).error === "BAD_ARGS"); }
  ok("① 打包清單有 hyperliquid_local.js", /"hyperliquid_local\.js"/.test(read("shell/electron-builder.config.js")));

  // ── ② 連接框 ──
  const box = (o = {}) => {
    const S = { calls: [], said: [], done: [], refuse: [], ticks: [], hidden: false, replies: o.replies || [{ code: "OK", detail: {} }], state: { phase: "waiting" } };
    const env = {
      HYPERLIQUID: "hyperliquid", CXF: { env: "local", venue: "hyperliquid", acct: null, bound: false, kc: null, hl: false, res: null, ...o.cxf }, CXHL: { timer: null, had: "" }, ENV: { cur: (o.cxf && o.cxf.env) || "local" },
      TR_BAGS: { cloud: { st: { report: o.report || {} } } }, TR: { env: "local" }, t, $: (id) => (id === "cx-scrim" ? { get hidden() { return S.hidden; } } : { focus() {} }), srSay: (x) => S.said.push(x), cxModalPaint: () => {}, trackFeature: () => {},
      window: { blave: { hlConnect: async (a) => { S.calls.push(a); if (o.during) o.during(S, env); return S.replies.shift(); }, hlState: async () => S.state } },
      setInterval: (f) => { S.ticks.push(f); return 1; }, clearInterval: () => { S.stopped = true; }, envCloudKind: () => o.kind || "running", kcReady: (k) => /^\d{6}$/.test(k.code), kcFocus: () => {}, kcSay: () => "kc",
      kcNext: (_k, r) => (r.code === "KEY_CHANGE_VERIFY" ? { code: "", view: {} } : null), trAcctRefuse: (x) => (/ACCOUNT_LIMIT|SINGLE_ONLY|SAME_ACCOUNT|UPDATE_WORKSPACE/.test(String(x)) ? { code: x } : null),
      trAcctRefuseText: (r) => "acct:" + r.error, trAcctRefuseTrack: (r) => S.refuse.push(r.error), trSendError: (r, _k, env) => env + ":" + r.kind, LANG: "zh", trVenueIds: (r) => (r && r.ids) || [], trAcctVenue: (x) => String(x).replace(/__a\d+$/, ""), trAcctList: (r) => (r && r.list) || [],
      PAPER: "paper", TR_ACCT_MAX: 5, trMulti: (r) => !!(r && r.list), TR_ACCT_API: { ok: o.canAdd === undefined ? true : o.canAdd }, capIsWindows: (r, c) => (c.win === undefined ? null : c.win), trUbSay: t, trUbVenue: (v) => v,
      cxAcctDone: (_L, a, _v, r) => S.done.push(["acct", a.kind, r.account]), cxConnected: () => S.done.push(["one"]), cxModalClose: () => S.done.push(["closed"]), trPaint: () => {}, trPollSoon: () => {},
    };
    env.L = { cx: { busy: false }, sig: {}, st: env.TR_BAGS.cloud.st, api: { tradeSend: async () => ({ ok: true }) } }; env.TR_BAGS.local = env.L; env.TR_BAGS.cloud.sig = {}; env.cxBag = () => env.L;
    const names = Object.keys(env), body = [/const CX_HL_TEXT = \{[\s\S]*?\};/.exec(src)[0], /const CX_HL_REFUSED = .*;/.exec(src)[0], /const cxHlAccount = .*;/.exec(src)[0], /const cxHlHave = .*;/.exec(src)[0], /const cxHlWin = .*;/.exec(src)[0], /const cxHlReplaces = .*;/.exec(src)[0], /const cxHlHeld = .*;/.exec(src)[0], /const cxHlOtherText = .*;/.exec(src)[0], ...["trAcctCanAddCloud", "trAcctCanAddLocal", "cxHlBeside", "cxHlOther", "cxHlText", "cxConnectHl", "cxHlTick", "cxHlDone"].map(cut)].join("\n");
    Object.assign(S, env, new Function(...names, body + "\nreturn { other: cxHlOther, beside: cxHlBeside, replaces: cxHlReplaces, go: cxConnectHl, tick: cxHlTick, text: cxHlText };")(...names.map((n) => env[n])));
    return S;
  };
  { const S = box(); await S.go(); ok("② 第一次綁送 new;成功後框停在等待", J(S.calls) === J([{ env: "local", account: "new" }]) && S.CXF.hl === true && S.ticks.length === 1);
    await S.go(); ok("② 等的時候再按不會再產生一把", S.calls.length === 1);
    await S.tick(); ok("② 還在等:不動", S.CXF.hl === true && !S.done.length);
    S.state = { phase: "bound", account: "hyperliquid" }; await S.tick(); ok("② 綁好:關框、講已連接", J(S.done) === J([["one"]])); }
  { // 只能連一個帳戶、已經連著別的:按之前就講先解除哪一家
    const who = (env, ids, o = {}) => { const S = box({ cxf: { env, ...o.cxf }, report: { ids, list: o.list }, canAdd: o.local }); S.L.st = { report: { ids, list: o.list, caps: o.caps }, cloud: o.cloud }; return o.ask ? S[o.ask]() : S.other(); };
    const no = { multi_account: { can_add: false, reason: "MULTI_ACCOUNT_UNAVAILABLE" } }, yes = { multi_account: { can_add: true, reason: null } };
    ok("② 雲端:名單外已連別家就擋,帶那一家(真的優先於模擬);名單內、沒連過、到上限、還沒問到不擋", who("cloud", ["binance"], { cloud: no }) === "binance" && who("cloud", ["paper", "sinopac"], { cloud: no }) === "sinopac" && who("cloud", [], { cloud: no, list: [{ id: "okx__a2" }] }) === "okx"
      && who("cloud", ["binance"], { cloud: yes }) === null && who("cloud", [], { cloud: no }) === null && who("cloud", ["binance"], { cloud: { multi_account: { can_add: false, reason: "ACCOUNT_LIMIT" } } }) === null && who("cloud", ["binance"], {}) === null);
    ok("② Windows 雲端主機:連著任何一個(含模擬)都擋,名單內也一樣;第一次連不擋", who("cloud", ["paper"], { cloud: { ...yes, win: true } }) === "paper" && who("cloud", ["binance"], { cloud: { ...yes, win: true } }) === "binance" && who("cloud", [], { cloud: { ...yes, win: true } }) === null);
    ok("② 這台電腦照帳號名單;還沒問到不擋;只連著模擬一樣(這台電腦的下單程式不取代)。Linux 雲端只連著模擬不擋,已有多帳戶設定的照擋", who("local", ["binance"], { local: false }) === "binance" && who("local", ["binance"], { local: true }) === null && who("local", ["binance"], { local: null }) === null && who("local", ["paper"], { local: false }) === "paper" && who("local", ["paper"], { local: null }) === null && who("cloud", ["paper"], { cloud: no }) === null && who("cloud", ["paper"], { cloud: no, list: [{ id: "paper" }] }) === "paper" && who("cloud", ["paper"], { cloud: yes }) === null);
    const B = (env, o) => who(env, ["paper"], { ...o, ask: "beside" }), R = (env, o) => who(env, ["paper"], { ...o, ask: "replaces" }), caps = { accounts: 1 };
    ok("② 模擬帳戶留不留得下來:能有第二個帳戶才算;名單外、Windows、下單程式還開不了、沒問到都不算",
      B("cloud", { cloud: yes }) === true && B("local", { local: true, caps }) === true
      && [B("cloud", { cloud: no }), B("cloud", { cloud: { ...yes, win: true } }), B("cloud", {}), B("local", { local: false, caps }), B("local", { local: null, caps }), B("local", { local: true })].every((x) => x === false));
    ok("② 會取代模擬的只有 Linux 雲端單帳戶(還沒問到也講會取代);Windows、多帳戶設定、名單內、這台電腦都不講會取代",
      R("cloud", { cloud: no }) === true && R("cloud", {}) === true && [R("cloud", { cloud: { ...no, win: true } }), R("cloud", { cloud: no, list: [{ id: "paper" }] }), R("cloud", { cloud: { multi_account: { can_add: false, reason: "ACCOUNT_LIMIT" } }, list: [{ id: "paper" }] }), R("cloud", { cloud: yes }), R("local", { local: false, caps }), R("local", { local: null, caps }), R("local", { local: true })].every((x) => x === false));
    ok("② 續期不擋", who("cloud", ["hyperliquid"], { cloud: no, cxf: { bound: true } }) === null && who("local", ["hyperliquid__a2"], { local: false, cxf: { bound: true, acct: { kind: "rekey", a: { id: "hyperliquid__a2" } } } }) === null);
    const S = box({ cxf: { env: "cloud" } }); S.L.st = { report: { ids: ["okx"] } }; const L = box(); L.L.st = { report: { ids: ["okx"] } };
    ok("② 按了才被擋也是同一句", S.text({ code: "OTHER_ACCOUNT_BOUND", detail: { venue: "binance" } }) === 'cx.hl.otherCloud{"name":"binance"}' && S.text({ code: "OTHER_ACCOUNT_BOUND", detail: {} }) === 'cx.hl.otherCloud{"name":"okx"}' && L.text({ code: "SINGLE_ONLY" }) === 'cx.hl.otherLocal{"name":"okx"}');
    ok("② 被模擬帳戶擋:另一句,兩個視角各一", S.text({ code: "OTHER_ACCOUNT_BOUND", detail: { venue: "paper" } }).startsWith("cx.hl.otherCloudPaper") && L.text({ code: "OTHER_ACCOUNT_BOUND", detail: { venue: "paper" } }).startsWith("cx.hl.otherLocalPaper"));
    const P = box(); P.L.st = { report: { ids: ["paper", "okx"] } }; ok("② 去簽名時綁了別家,綁定前被拒:講那一家(真的優先於模擬)、接去哪裡撤;讀不到是哪一家照帳戶那組",
      P.text({ code: "SINGLE_ONLY", refused: true, name: "blave-1" }) === 'cx.hl.otherLocal{"name":"okx"}cx.hl.revokeAt{"name":"blave-1"}' && box().text({ code: "SINGLE_ONLY", refused: true }) === "acct:SINGLE_ONLY");
    const m = cut("cxModalPaint"), tl = cut("cxTiles"); ok("② 框:鎖主鈕、訊息槽出那一句;磚:會取代才用一般那句,不然說 Hyperliquid 除外", /\|\| behind \|\| !!other \|\|/.test(m) && m.includes('other ? cxHlOtherText(other) :') && tl.includes('t(HL_ON && !cxHlReplaces() ? "cx.replacePaperHl" : "cx.replacePaper")'));
    const paper = (o) => { const E = { hl: o.hl !== false, picked: true, kc: null, other: o.other || null, L: { st: null }, CXF: { paperBound: o.paper !== false, bound: false }, cxHlBeside: () => !!o.beside, cxHlReplaces: () => !o.beside && !o.none, envHeadState: () => o.head || "halted" }, i = m.indexOf("const paperHl = "), j = m.indexOf("const cip = ");
      return new Function(...Object.keys(E), cut("cxStopsRun") + m.slice(i, j) + "return [" + /cxHlBody\(box, L, (.*)\);/.exec(m)[1] + ", stops];")(...Object.values(E)).join(); };
    ok("② 框裡講模擬帳戶:留得下來一句;會被取代照其他交易所那句,自動下單在跑時換成主鈕上方那句", paper({ beside: true, head: "running" }) === "cx.hl.paperStays,false" && paper({}) === "cx.replacePaper,false" && paper({ head: "running" }) === ",true" && paper({ none: true, head: "running" }) === ",false"
      && paper({ other: "paper", head: "running" }) === ",false" && paper({ paper: false, head: "running" }) === ",false" && paper({ hl: false, head: "running" }) === ",true"); }
  { // 真的 cxCloudBehind:主機太舊才叫人更新;還沒對這個人開放時更新沒有用,不講太舊
    const behind = (cloud, id = "hyperliquid") => new Function("TR_BAGS", /const CX_CLOUD_CFG_GATED = .*;/.exec(src)[0] + "\n" + /const cxCloudBehind = .*;/.exec(src)[0] + "\nreturn cxCloudBehind(" + J(id) + ");")({ cloud: { st: cloud === undefined ? null : { cloud } } });
    const H = (s, o) => behind({ config_supports_hyperliquid: s, hyperliquid_open: o });
    ok("② 雲端主機太舊", H(false, true) === true && H(true, true) === false && H(false, null) === true && H(false, false) === false && behind(undefined) === true);
    ok("② …Bitget、Bitunix 照舊,別家不看", behind({ config_supports_bitget: false, hyperliquid_open: false }, "bitget") === true && behind({ config_supports_bitunix: true }, "bitunix") === false && behind({}, "okx") === false);
    const m = cut("cxModalPaint"); ok("② …框裡講先更新雲端主機、給更新鈕、鎖主鈕", /if \(behind\) \{[\s\S]{0,260}?hl \? t\("cx\.hl\.updCloud"\)[\s\S]{0,260}?upCloudUpdate\(b\)/.test(m) && /const behind = cloud && picked && !kc && cxCloudBehind\(venue\);/.test(m)); }
  { const S = box({ cxf: { bound: true } }); await S.go(); ok("② 續期送原本那個帳戶", S.calls[0].account === "hyperliquid"); }
  { const S = box({ cxf: { acct: { kind: "rekey", a: { id: "hyperliquid__a2" } }, bound: true } }); await S.go(); S.state = { phase: "bound", account: "hyperliquid__a2" }; await S.tick(); ok("② 多帳戶續期送那個 id", S.calls[0].account === "hyperliquid__a2" && J(S.done) === J([["acct", "rekey", "hyperliquid__a2"]])); }
  { const S = box(); await S.go(); S.state = { phase: "expired" }; await S.tick(); ok("② 過期:回到表單、講過期", S.CXF.hl === false && S.said.pop() === "cx.hl.expired" && S.stopped === true); }
  { const S = box(); await S.go(); S.state = { phase: "refused", code: "MODE_UNSUPPORTED" }; await S.tick(); ok("② 簽完被拒(模式):講那個帳戶的模式,不是還沒開放", S.said.pop() === "cx.hl.mode"); }
  { const S = box({ cxf: { acct: { kind: "add" } }, replies: [{ code: "ACCOUNT_LIMIT", detail: {} }] }); await S.go(); ok("② 新增被拒:帳戶那組的句子、記 macct_refused", S.said.pop() === "acct:ACCOUNT_LIMIT" && J(S.refuse) === J(["ACCOUNT_LIMIT"]) && S.CXF.hl === false); }
  { const S = box({ replies: [{ code: "KEY_CHANGE_VERIFY", detail: {} }, { code: "KEY_CHANGE_CODE_EXPIRED", detail: {} }, { code: "KEY_CHANGE_VERIFY", detail: {} }] }); await S.go(); ok("② 關卡:換到驗證碼那一步", !!S.CXF.kc);
    await S.go(); ok("② 碼沒滿不送", S.calls.length === 1); S.CXF.kc.code = "123456"; await S.go(); ok("② 碼過期:不帶碼再要一組", S.calls.length === 3 && S.calls[1].keyChangeCode === "123456" && S.calls[2].keyChangeCode === undefined && S.CXF.kc.code === ""); }
  { const S = box({ during: (x) => { x.hidden = true; } }); await S.go(); ok("② 等的時候關了框:結果不上畫面", S.CXF.hl === false && !S.ticks.length); }
  { const S = box({ cxf: { env: "cloud" }, kind: "stopped" }); await S.go(); ok("② 雲端主機沒在跑:不送", !S.calls.length); }
  { const S = box({ cxf: { env: "cloud" } }); await S.go(); await S.tick(); ok("② 雲端:回報還沒出現就等", S.CXF.hl && !S.done.length); S.L.st.report.ids = ["hyperliquid"]; await S.tick(); ok("② 雲端:回報出現就關框", J(S.done) === J([["closed"]])); }
  { const S = box(), named = ["NO_SEAL", "STORE_UNREADABLE", "SEAL_UNAVAILABLE", "NO_LOGIN", "UNAVAILABLE", "MODE_UNSUPPORTED", "DAEMON_DOWN", "UPDATE_WORKSPACE"];
    ok("② 有名字的碼都有句子,不出原碼", named.every((c) => /^(cx|sp|acct)\b/.test(S.text({ code: c })) && !S.text({ code: c }).includes(c)), named.map((c) => S.text({ code: c })));
    const odd = ["UNKNOWN", "REPLACED", "NETWORK_MISMATCH", "BAD_ARGS", "BUSY", "OFFLINE", "UNKNOWN_RESULT", "AUDIT_UNAVAILABLE", "DEPLOY_LOCKED", "BAD_RESPONSE", "SOMETHING_NEW"];
    ok("② 其他的碼(含沒見過的)也不出原碼;不知道送到沒的不說沒送到", ["local", "cloud"].every((e) => { S.CXF.env = e; return odd.every((c) => !S.text({ code: c }).includes(c)); }) && S.text({ code: "UNKNOWN_RESULT" }) === "cloud:unknown" && !/sendFail/.test(cut("cxHlText")));
    S.CXF.env = "local"; const lo = S.text({ code: "UPDATE_WORKSPACE" }), lr = S.text({ code: "X", detail: { refused: "UPDATE_WORKSPACE" } }); S.CXF.env = "cloud";
    ok("② 程式太舊:這台電腦講更新 Blave、雲端講更新雲端主機", lo === "cx.hl.updLocal" && lr === lo && S.text({ code: "UPDATE_WORKSPACE" }) === "cx.hl.updCloud"); }
  { const S = box(), R = (code, name) => S.text({ code, refused: true, name });
    ok("② 簽完被拒:原因後面接去哪裡撤;不是同一個錢包簽的要用授權的那個帳戶", R("NO_ACCOUNT", "blave-1") === 'cx.hl.noAccountcx.hl.revokeAt{"name":"blave-1"}' && R("WALLET_MISMATCH", "blave-1") === 'cx.hl.walletcx.hl.revokeFrom{"name":"blave-1"}'
      && R("NEW_CODE", "blave-1").startsWith("cx.hl.unknowncx.hl.revokeAt") && R("SAME_ACCOUNT") === "cx.hl.same", R("NO_ACCOUNT", "blave-1"));
    await S.go(); S.state = { phase: "refused", code: "WALLET_MISMATCH", name: "blave-9" }; await S.tick(); ok("② 被拒時主行程給的名字進了那一句", S.said.pop().includes("blave-9")); }
  // ── ③ 錢包狀態、停單原因、續期／重新連接 ──
  { const pure = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此")), P = new Function("t", "LANG", "trAcctVenue", pure + "\nreturn { trHlWallet, trHlRe, trHlMain, trHlBtnKey, trHlHalt, trHlTag, trHeadSimple, trHaltReasonBase, trErrToken, TR_HL_HALT, TR_REJECT_TEXT };")(t, "zh", (x) => String(x).replace(/__a\d+$/, ""));
    const D = 86400000, NOW = 1800000000000, rep = (w, x) => ({ venues: { hyperliquid: {} }, account: { venues: { hyperliquid: { ok: true, api_wallet: w } } }, ...x }), W = (c, u) => { const w = P.trHlWallet(rep({ agent_check: c, valid_until: u }), "hyperliquid", NOW); return w && [w.kind, w.days || 0].join(); };
    ok("③ 錢包:超過 31 天灰、31 天內倒數(無條件進位)、過了就是失效、沒有日期不猜", W("ok", NOW + 31 * D + 1) === "ok,32" && W("ok", NOW + 31 * D) === "soon,31" && W("unknown", NOW + 1) === "soon,1" && W("ok", NOW) === "gone,0" && W("ok", null) === "unknown,0" && W("gone", NOW + 90 * D) === "gone,0" && W("foreign", null) === "foreign,0");
    ok("③ 還沒讀過、不認得的狀態:不出那一列", P.trHlWallet({}, "hyperliquid", NOW) === null && W("whatever", NOW + D) === null);
    const re = (w, x) => P.trHlRe(rep(w, x), "hyperliquid", NOW), H = (tag, id = "hyperliquid") => ({ halt: { halted: true, source: "portfolio", reason: "Hyperliquid (" + id + "): 中文原因 [" + tag + "]" } });
    const key = (w, x) => P.trHlBtnKey(rep(w, x), "hyperliquid", NOW).slice(6);
    ok("③ 別人授權、明文叫重新連接;到期、快到期叫續期;主錢包私鑰叫換錢包", ["foreign", "plain"].every((c) => re({ agent_check: c }) === true && key({ agent_check: c }) === "reconnect") && ["gone", "ok", "unknown"].every((c) => re({ agent_check: c }) === false && key({ agent_check: c }) === "renew") && key({ agent_check: "main_key" }) === "change" && re({ agent_check: "main_key" }) === false);
    ok("③ 讀帳還沒更新、停單原因先到也算;gone 是續期;講的是別的帳戶就不算", re(null, H("hl_key_plain")) && re(null, H("hl_agent_foreign")) && !re(null, H("hl_agent_gone")) && !re(null, H("hl_key_plain", "hyperliquid__a2")) && key(null, H("hl_main_key")) === "change" && key({ agent_check: "unknown" }, H("hl_main_key")) === "change" && key(null, H("hl_main_key", "hyperliquid__a2")) === "renew");
    ok("③ 換好錢包、還沒按啟動下單:停單原因還寫著主錢包私鑰,不再叫人換", key({ agent_check: "ok", valid_until: NOW + 90 * D }, H("hl_main_key")) === "renew" && P.trHlMain({ halt: H("hl_main_key").halt }, "okx") === false);
    const ma = { trade_accounts: [{ id: "okx", halt: {} }, { id: "hyperliquid__a2", halt: H("hl_key_plain", "hyperliquid__a2").halt }] };
    ok("③ 多帳戶:看那個帳戶自己的暫停", P.trHlRe(ma, "hyperliquid__a2", NOW) === true && P.trHlHalt(ma, "okx") === null);
    for (const [tag, key] of Object.entries(P.TR_HL_HALT)) {
      const r = rep(null, { ...H(tag), config: { amounts: { a: 5 }, exchanges: { a: "hyperliquid" } } }), s = P.trHaltReasonBase(r);
      ok("③ 停單原因 " + tag + ":講那一句,不出標記與原文;拒單同一句", P.trHeadSimple(r, null) === null && s === key && P.trErrToken("[order_reject:key_permission] x [" + tag + "]") === tag && P.TR_REJECT_TEXT[tag] === key, s);
    }
    ok("③ 事件列也換成那一句", /note = trHlTag\(d\.reason\) \? t\(TR_HL_HALT\[trHlTag\(d\.reason\)\]\)/.test(src) && /if \(trHlTag\(halt\.reason\)\) body\.append/.test(src)); }
  { // 清單列:錢包壞掉時讀帳就算失敗也給續期／重新連接,不給救不回來的〔重新測試〕;沒壞、讀帳失敗照舊〔重新測試〕
    // 清單列、帳戶表列尾、選了帳戶的頁首主鈕同一支判斷(trAcctExit)、同一個字(trHlBtnKey),都走 cxHlOpen
    const rows = cut("trAcctRows"), i = rows.indexOf('if (ex === "rekey" && a.venue'), j = rows.indexOf('else if (ex === "cont"'), run = (w, halt, key, st, id = "hyperliquid") => { const log = [], a = { id, venue: id.split("__")[0], bound: true };
      const env = { a, r: {}, HYPERLIQUID: "hyperliquid", TR: { cx: {}, env: "local" }, TR_ACCT_ACT_KEY: { rekey: "cx.changeKey", retest: "cx.retest" }, TR_ACCT_ROW_TM: {}, TR_ACCT_SCOPED_RE: /__a[0-9]+$/, trReport: () => ({}), trScopeLayer: () => true, trackEvent() {}, trAcctList: () => [a], trSlot: () => null, trStartPending: () => false, trAcctActNow: () => "rekey", trPaint() {}, trVenueLabel: (v) => v,
        trHlBtnKey: () => "cx.hl." + (key || "renew"), trHlHalt: () => halt, trHlRowState: () => w, trAcctCanRekey: () => true, trAcctState: () => st, trAcctUnhalted: (x) => x, trTwFutVenue: () => false, btn: (k) => log.push(k), cxHlOpen: (o, x) => log.push("open:" + x.id), cxRetest() {}, trAcctKeyOpen: () => log.push("key"), t: (k) => k };
      new Function(...Object.keys(env), cut("trHlDead") + cut("trAcctExit") + cut("trAcctActText") + cut("trAcctAct") + "const ex = trAcctExit(r, a);" + rows.slice(i, j) + "\nbtn(trAcctActText(ex, false, a)); if (ex === 'rekey') trAcctAct(a.id, ex, {});")(...Object.values(env)); return log.join(); };
    const two = (k, id = "hyperliquid") => [k, k, "open:" + id].join();
    ok("③ 帳戶的出口:清單列與帳戶表同一個字、都開連接流程;錢包不能用了不給〔重新測試〕", run({ kind: "gone" }, null, null, "fail") === two("cx.hl.renew") && run(null, "hl_key_plain", "reconnect", "fail") === two("cx.hl.reconnect") && run({ kind: "main_key" }, null, "change", "fail") === two("cx.hl.change") && run({ kind: "ok" }, null, null, "run") === two("cx.hl.renew")
      && run({ kind: "lost" }, null, null, "fail") === two("cx.hl.renew") && run({ kind: "ok" }, null, null, "fail", "hyperliquid__a2") === two("cx.hl.renew", "hyperliquid__a2"), run({ kind: "gone" }, null, null, "fail"));
    ok("③ …錢包沒壞、原本那個帳戶讀不到帳照舊〔重新測試〕;別家照舊〔換金鑰〕", run({ kind: "ok" }, null, null, "fail") === "cx.retest,cx.retest" && run(null, null, null, "fail", "okx") === "cx.retest,cx.retest" && run(null, null, null, "fail", "okx__a2") === "cx.changeKey,key", run(null, null, null, "fail", "okx__a2")); }
  { // 停單的帳戶(= 網頁 hlKeyBad、pfHlHaltSay):錢包不能用先給換錢包／續期,查過是好的就能啟動;第二行講錢包那一句
    const pure = src.slice(src.indexOf("/* ── 純邏輯("), src.indexOf("/* ── 純邏輯到此"));
    const live = { r: null }, F = new Function("t", "LANG", "TR", "TR_BAGS", "HYPERLIQUID", "trStored", "trVenueLabel", "envCloudKind", "SINOPAC_LOCAL_ON", "CAPL_LOCAL_ON", "trReport", pure + ["trHlLost", "trHlRowState", "trHlHaltSay", "trHaltWhyShort", "trAcctWhy"].map(cut).join("\n") + "\nreturn { trAcctRowView, trAcctWhy };")((k) => k, "zh", { env: "cloud", edits: {}, ct: { edits: {}, basis: {} } }, { local: {} }, "hyperliquid", () => ({}), (v) => v, () => "running", true, true, () => live.r);
    const now = Date.now() / 1000, A = "hyperliquid__a2", say = (check, tag, until, ok1) => { const acc = { ok: ok1 !== false, equity: 5, api_wallet: { agent_check: check, valid_until: until === undefined ? Date.now() + 9e9 : until } }, h = { halted: true, source: "portfolio", at: now - 60, reason: "Hyperliquid (" + A + "): x [" + tag + "]" };
      const rep = { reported_at: now, halt: { halted: false }, can_multi_account: true, command_listener: { alive: true }, venues: { binance: { credentials: true, pair: true, order: true, account: true } }, reconciler: { alive: true, heartbeat_at: now }, config: { amounts: { s: 5 }, allocations: { s: { [A]: 5 } } }, account: { read_at: now, venues: { [A]: acc } }, trade_accounts: [{ id: "binance", bound: true, halt: {}, alive: true, heartbeat_at: now }, { id: A, bound: true, halt: h, alive: true, heartbeat_at: now, account: acc }] };
      const a = Object.assign({ venue: "hyperliquid", name: "x" }, rep.trade_accounts[1]), v = F.trAcctRowView({ alive: true, report: rep }, a); live.r = rep; return [v.word, v.act, v.headAct, F.trAcctWhy(a, v.word)].join(); };
    const got = [say("gone", "hl_agent_gone"), say("main_key", "hl_main_key"), say("unknown", "hl_key_plain"), say("ok", "hl_main_key"), say("ok", "hl_agent_gone"), say("ok", "hl_agent_gone", null), say("gone", "hl_agent_gone", undefined, false)];
    ok("③ 停單的帳戶:錢包不能用先換,查過是好的給啟動;換好錢包不再講主錢包私鑰", J(got) === J(["auto,rekey,rekey,tr.hl.haltGone", "auto,rekey,rekey,tr.hl.haltMainKey", "auto,rekey,rekey,tr.hl.haltPlain", "auto,start,start,", "auto,start,start,tr.hl.haltGone", "auto,start,start,tr.hl.haltGone", "auto,rekey,rekey,tr.hl.haltGone"]), got); }
  { // 頁首那顆鈕、直接送出:原文切出來跑
    const btn = (r, o = {}) => { const act = { kids: [], insertBefore(b) { this.kids.push(b); } }, E = { trReport: () => r, trScopeHeadAcct: () => o.sc || null, trAcctList: (x) => x.trade_accounts || [], trVenueLabel: (v) => v, HL_ON: o.on !== false, trHlHalt: (x, id) => (o.halt && o.halt[id]) || null, trHlHaltId: () => o.id || null, trHlLost: () => o.lost || [], trHlLostHere: (x) => (x.trade_accounts ? null : (o.lost || [])[0] || null),
        TR: { env: o.env || "local", pending: null, st: {} }, cxCloudBehind: () => !!o.behind, HYPERLIQUID: "hyperliquid", envCloudKind: () => o.kind || "running", $: (id) => (id === "tr-act" ? act : null), document: {}, trEl: () => ({ addEventListener() {} }), cxHlOpen() {}, trMulti: (x) => !!x.trade_accounts, trAcctActNow: () => o.act || "pause", trHlBtnKey: () => "cx.hl." + (o.key || "renew"), trHlMain: () => o.key === "change", t };
      new Function(...Object.keys(E), cut("trPaintHlBtn") + "; trPaintHlBtn(" + J(o.state === undefined ? "halted" : o.state) + ");")(...Object.values(E)); return act.kids[0] || null; };
    const one = { id: "hyperliquid", halt: { hyperliquid: "x" } }, ma = { trade_accounts: [{ id: "hyperliquid__a2" }] }, sc = { sc: { id: "hyperliquid__a2" }, halt: { hyperliquid__a2: "x" } };
    ok("③ 頁首:失效出〔續期〕、不能用〔重新連接〕、主錢包私鑰〔換錢包〕", btn({}, one).textContent === "cx.hl.renew" && btn({}, { ...one, key: "reconnect" }).textContent === "cx.hl.reconnect" && btn({}, { ...one, halt: { hyperliquid: "hl_main_key" }, key: "change" }).textContent === "cx.hl.change");
    ok("③ 頁首:換好錢包、還沒按〔啟動下單〕:原因照出、不再出〔換錢包〕", btn({}, { ...one, halt: { hyperliquid: "hl_main_key" }, key: "renew" }) === null);
    ok("③ 頁首:主鈕自己就是那一顆(讀不到帳)時不放第二顆", btn(ma, { ...sc, act: "rekey", state: "running" }) === null && btn(ma, { ...sc, act: "start", state: "running" }) !== null);
    ok("③ 頁首:選了帳戶、整機在跑也出,帶那個帳戶", (btn(ma, { ...sc, state: "running" }) || {})._acct === ma.trade_accounts[0]);
    ok("③ 頁首:這台電腦拿不到私鑰,沒暫停也出〔續期〕(跟通知同一顆)", (btn({}, { lost: ["hyperliquid"], state: "running" }) || {}).textContent === "cx.hl.renew" && btn(ma, { lost: ["hyperliquid__a2"], state: "running" }) === null && (btn(ma, { lost: ["hyperliquid__a2"], state: "running", sc: { id: "hyperliquid__a2" } }) || {}).textContent === "cx.hl.renew" && /「續期」/.test(read("shell/i18n/zh.po").split('msgid "tm.hlLostBody"')[1].split("\n")[1]) && /Press Renew /.test(read("shell/i18n/en.po").split('msgid "tm.hlLostBody"')[1].split("\n")[1]));
    { const lost = (env, l) => new Function("TR", "TR_BAGS", cut("trHlLost") + "; return trHlLost();")({ env }, { local: { st: { hlLost: l } } }); ok("③ 私鑰不見只在這台電腦的視角", lost("local", ["hyperliquid"]).length === 1 && !lost("cloud", ["hyperliquid"]).length && !lost("local", undefined).length); }
    { const w = (kind) => (kind ? { kind } : null), here = (lost, kind, o = {}) => new Function("trHlLost", "trHlWallet", "trHlRe", "trMulti", "trAcctName", "trVenueLabel", "t", "r", "id", src.slice(src.indexOf("function trHlLostHere("), src.indexOf("/* API 錢包列(兩個視角")) + "; return [trHlLostHere(r), trHlLostTitle(r, id), (trHlRowState(r, id) || {}).kind || null, trHlRe(r, id)];")(() => lost, () => w(kind), () => ["main_key", "foreign", "plain"].indexOf(kind) >= 0, (r) => !!r.multi, () => "N", (v) => v, t, o, o.id || "hyperliquid"), H = "hyperliquid", A2 = "hyperliquid__a2";
      ok("③ 私鑰不見:單帳戶講 Hyperliquid、選了的帳戶講名字、多帳戶沒選頁首不換", J(here([H], "ok")) === J([H, "tr.hl.lostTitle", "lost", false]) && J(here([A2], "ok", { __acct: A2, id: A2 })) === J([A2, 'tr.hl.lostTitleN{"name":"N"}', "lost", false]) && here([A2], "ok", { multi: 1, id: A2 })[0] === null && here([H, A2], "ok", { multi: 1 })[0] === null && here([A2], "ok", { __acct: H })[0] === null);
      ok("③ 錢包列:先講錢包本身壞掉、再講找不到私鑰,不再顯示剩幾天;鈕跟著", ["gone", "main_key", "foreign", "plain"].every((k) => here([H], k)[2] === k) && ["ok", "soon", "unknown", null].every((k) => here([H], k)[2] === "lost") && here([H], "gone")[3] === false && here([H], "plain")[3] === true && here([], "soon")[2] === "soon" && here([], "ok")[3] === false);
      const st = "const TR_ACCT_WAIT = [\"connecting\", \"retry\", \"wait\"];" + cut("trAcctStateHere"), state = (lost, s0, id = H) => new Function("trAcctState", "trHlLost", st + '; return trAcctStateHere({}, { id: "' + id + '" });')(() => s0, () => lost); ok("③ 帳戶列:連接失敗;暫停、別的帳戶照舊", state([H], "run") === "fail" && state([H], "wait") === "fail" && state([H], "paused") === "paused" && state([H], "run", "okx") === "run" && state([], "run") === "run");
      const part = src.slice(src.indexOf("  const hlLost = state ==="), src.indexOf("  if (trPresHeldRun(state, r)) return P(t(")), head = (state, id, retry) => new Function("state", "r", "trHlLostHere", "trHlLostTitle", "trVenueIds", "trVenueWait", "trWaitAt", "spHm", "P", "t", part + "; return null;")(state, {}, () => id, () => "T", () => ["president"], () => (retry ? "retry" : null), () => 1, () => "08:31", (...a) => a, t); ok("③ 頁首狀態句:在跑才換,暫停與沒啟動照自己的句子", J(head("running", H)) === J(["T", null, "tr.hl.lostHead"]) && head("halted", H) === null && head("dead", H) === null && head("running", null) === null);
      ok("③ 頁首狀態句:跟統一重試登入同時發生先講這一句,只有統一時講統一", J(head("running", H, true)) === J(["T", null, "tr.hl.lostHead"]) && J(head("running", null, true)) === J(["sp.st.retry", null, 'pres.head.retry{"time":"08:31"}']));
      const set = cut("trPaintSet"); ok("③ 單帳戶那一列:連接失敗、不給〔重新測試〕", /\|\| spLogin \|\| hlLost\), st = /.test(set) && set.indexOf("if ((failed || bnNote) && !presLogin && !spLogin && !hlLost) {") > 0); }
    ok("③ 頁首:別的原因、閘門關著、雲端主機太舊或沒在跑、收掉時都不出", [btn({}, { id: "hyperliquid" }), btn({}, { ...one, on: false }), btn({}, { ...one, env: "cloud", behind: true }), btn({}, { ...one, env: "cloud", kind: "stopped" }), btn(ma, { ...sc, state: null })].every((x) => x === null));
    const open = (cxf, behind) => { const log = []; new Function("trAcctKeyOpen", "cxModalOpen", "$", "CXF", "HYPERLIQUID", "cxCloudBehind", "cxConnect", "log", cut("cxHlOpen") + "; cxHlOpen(null, null);")(() => log.push("acct"), () => log.push("open"), () => ({ hidden: false }), cxf, "hyperliquid", () => !!behind, () => log.push("go"), log); return log.join(); };
    ok("③ 按〔續期〕開框就送;雲端主機太舊、框停在別家時不送", open({ env: "local", venue: "hyperliquid", bound: true }) === "open,go" && open({ env: "cloud", venue: "hyperliquid", bound: true }, true) === "open" && open({ env: "local", venue: "okx", bound: true }) === "open");
    ok("③ 〔換錢包〕:停在框裡,不送連接(不產生錢包)", open({ env: "local", venue: "hyperliquid", bound: true, hlChg: true }) === "open");
    const press = (o = {}) => { const log = [], E = { CXF: { env: "local", venue: "hyperliquid", bound: true, hlChg: true, acct: o.acct || null }, ENV: { cur: o.cur || "local" }, CAPITAL: "capital", HYPERLIQUID: "hyperliquid", cxOpener: "BTN", $: (id) => ({ hidden: false, getAttribute: () => (id === "cx-go" && o.off ? "true" : "false") }), cxConnectHl: () => log.push("connect"), cxModalClose: (x) => { log.push("close:" + x); E.CXF.acct = null; }, trUnbind: (b, id) => log.push("unbind:" + b + ":" + id) };
      new Function(...Object.keys(E), cut("cxHlUnbind") + "\n" + src.slice(src.indexOf("async function cxConnect() {"), src.indexOf("  if (!CXF.kc && cxKeysBlank(CXF.venue)) return;")) + "}; cxConnect();")(...Object.values(E)); return log.join(); };
    ok("③ 〔換錢包〕框的主鈕:關框、開解除框(多帳戶帶那個帳戶),不送連接;雲端主機沒在跑時不動", press() === "close:false,unbind:BTN:undefined" && press({ acct: { a: { id: "hyperliquid__a2" } } }) === "close:false,unbind:BTN:hyperliquid__a2" && press({ off: true }) === "" && press({ cur: "cloud" }) === "");
    const kind = (main, n) => new Function("PAPER", "trUbPositions", "trHlNoSign", "trTwBroker", /^const TR_HL_HALT = [^\n]*/m.exec(src)[0] + cut("trUbKind") + "; return trUbKind({ can_close_unbind: true, close_unbind_manual: [] }, 'hyperliquid');")("paper", () => ({ n }), () => (main ? "hl_main_key" : null), () => false);
    ok("③ 主錢包私鑰的帳戶解除:有部位、讀不到部位都不給〔平倉並解除〕;沒部位照一般", kind(true, 2).kind === "cant" && kind(true, 2).old === true && kind(true, null).kind === "cant" && kind(true, 0).kind === "x0" && kind(false, 2).kind === "ask");
    ok("③ …解除框講為什麼沒有平倉鈕:存的是主錢包私鑰", kind(true, 2).why === "tr.hl.haltMainKey" && kind(true, null).why === "tr.hl.haltMainKey");
    ok("③ …平倉失敗那一框也不給〔重新平倉〕", /alt: trHlNoSign\(trReport\(\) \|\| \{\}, u\.id\) \? null : \{ label: t\("tr\.ub\.retryGo"\)/.test(cut("trUbShow")));
    const mp = cut("cxModalPaint"), open0 = cut("cxModalOpen");
    ok("③ 〔換錢包〕框:標題、兩顆鈕、三步;別家開框時取消鈕換回來", mp.includes('CXF.hlChg ? "cx.hl.changeTitle"') && mp.includes('CXF.hlChg ? t("cx.hl.change")') && mp.includes('CXF.hlChg ? t("tr.unbind")') && mp.includes('$("cx-cancel").textContent = t(CXF.hlChg ? "set.close" : "del.cancel");') && mp.includes("else if (CXF.hlChg) cxHlChgBody(box);") && open0.includes("CXF.hlChg = !!hlId && trHlMain(") && open0.indexOf('$("cx-cancel").textContent = t("del.cancel");') > 0 && open0.indexOf('$("cx-cancel").textContent = t("del.cancel");') < open0.indexOf("cxModalPaint()"));
    const focus = (chg, field) => { let at = null; const el = (id) => ({ focus() { at = id; }, querySelector: () => (field ? el(field) : null) }); new Function("$", "CXF", cut("cxFocusStart") + "; cxFocusStart();")(el, { hlChg: chg }); return at; };
    ok("③ …打開時焦點落在〔關閉〕(取消那顆);別的框照舊", focus(true) === "cx-cancel" && focus(false) === "cx-close" && focus(false, "cx-api") === "cx-api");
    const body = (env) => { const kids = [], el = (tag, cls, text) => ({ tag, text, kids: [], appendChild(x) { this.kids.push(x); } }); new Function("CXF", "trEl", "t", "box", cut("cxHlChgBody") + "; cxHlChgBody(box);")({ env }, el, t, { appendChild: (x) => kids.push(x) }); return J([kids[0].text, kids[1].tag, kids[1].kids.map((x) => x.text)]); };
    ok("③ …說明分這台電腦與雲端主機,三步編號", body("local") === J(["cx.hl.changeNoteLocal", "ol", ["cx.hl.change1", "cx.hl.change2", "cx.hl.change3"]]) && body("cloud").includes("cx.hl.changeNoteCloud")); }
  { const keys = new Set([...src.matchAll(/"((?:cx|tr)\.hl\.\w+)"/g)].map((x) => x[1])); for (const l of ["zh", "en"]) { const po = read("shell/i18n/" + l + ".po"); ok("② 字串 " + l + " 都有", keys.size >= 36 && [...keys].every((k) => po.includes('msgid "' + k + '"')), [...keys].filter((k) => !po.includes('msgid "' + k + '"'))); } }
  console.log(red ? `\n${red} 紅` : "\nALL PASS"); process.exit(red ? 1 : 0);
})();
