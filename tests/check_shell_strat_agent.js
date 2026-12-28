// agent 改側欄資料夾的電腦版外殼這一半(spec agent-strat-folders-2026-12-03 §4.3;shell/stratagent.js、cloud.js applyGroupOps、
// renderer/stratflags.js 的 begin／push、main.js 接線)。不起 Electron。套用規則跟 api 的比對在 check_strat_group_ops_parity.py。
//   ① 路由:形狀不對 400 BAD_OPS、找不到這一輪或排隊中 409 NO_TURN,自己的錯誤一律不回 404
//   ② 本機視角:begin → 讀檔套用寫入 → push;畫面拒收回 conflict(檔已寫)、begin 不回或回不行 = busy 不寫、push 不回 = 已套用;
//      沒有視窗只寫檔;對不到的策略進 unknown;滿了照碼回;讀檔壞掉不寫;埋點 ok／folders_full／map_full／conflict
//   ③ 雲端視角:快照不能用 → CLOUD_UNAVAILABLE;清單讀不全不帶 known;api 各種回應對到 lib 的碼;不送埋點
//   ④ 兩個分頁同時請:一條鏈逐一處理,誰也沒蓋掉誰;總時限 20 秒,沒開始寫的回 busy 而且之後也不寫、已經開始寫的等真的結果
//   ⑤ HTTP:token 只認 header、不帶 CORS header、body 上限 64 KB
//   ⑥ cloud.js applyGroupOps:body 只帶四個欄、回應沒 strat_groups／BAD_CURRENCY = API_TOO_OLD 而且不關手動拖、已關的不送、
//      過了 deadline 不送、成功換上快照；跟 setStratPrefs 排同一條;等 begin 時不佔那條鏈
//   ⑦ renderer:begin 先送出排著的修改、雲端 groups 沒送出回 busy、補送計時器清掉、flush 失敗回 busy;
//      push 計數變了拒收、沒變收下（本機換整包重畫、雲端拿掉覆蓋層重畫）;sfCloudFlush 回 promise
//   ⑧ 接線:main.js 路由在 /chat-image 之前、rec.view 照 viewing.env、IPC 只收自家頁面、preload 兩支、打包清單、埋點白名單
// 跑法:node tests/check_shell_strat_agent.js
const fs = require("fs"), path = require("path"), vm = require("vm"), http = require("http");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
// 有 promise 永遠沒回來時 node 會清空事件迴圈、以 0 結束:沒跑到最後一律算紅
let finished = false; process.on("exit", () => { if (!finished) { console.log("FAIL  沒跑到最後(有等待永遠沒回來)"); process.exitCode = 1; } });
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 600))); if (!c) red++; };
const J = JSON.stringify, read = (f) => fs.readFileSync(f, "utf8");
const SA = require(path.join(SHELL, "stratagent.js"));
const { createCloudHost, PREFS_ENDPOINT } = require(path.join(SHELL, "cloud.js"));
const okSessionId = (id) => typeof id === "string" && /^desktop-[a-z0-9]{4,16}$/.test(id);
const S1 = "desktop-aaaa1111", S2 = "desktop-bbbb2222", S3 = "desktop-cccc3333";
const tickN = async (n = 5) => { for (let i = 0; i < n; i++) await new Promise((r) => setImmediate(r)); };
const G0 = () => ({ v: 1, folders: [{ id: "fa0000001", name: "加密幣", emoji: "⭐" }], map: { a: "fa0000001" } });

/* 假的主行程:視窗的 send 交給 o.renderer 回(預設 begin ok、push 收下);local.write 記檔;cloud 由 o.cloud 注入 */
function rig(o = {}) {
  const st = { file: o.file || G0(), writes: 0, tracked: [], sent: [], order: [] };
  let agent;
  const wc = { send: (ch, m) => { st.sent.push(m); st.order.push(m.kind + ":" + m.env); setImmediate(() => {
    const r = o.renderer ? o.renderer(m) : (m.kind === "begin" ? { ok: true } : { applied: true });
    if (r !== undefined) Promise.resolve(r).then((x) => agent.reply(wc, m.id, x));
  }); } };
  const turns = new Map(Object.entries(o.turns || { [S1]: { phase: "running", view: "local" } }));
  agent = SA.createStratAgent({
    okSessionId, turnOf: (sid) => turns.get(sid) || null,
    win: () => (o.noWin ? null : { webContents: wc }),
    local: { keys: () => o.keys || ["a", "b", "c"], display: (k) => (k === "a" ? "A 策略" : null),
      read: () => { if (o.readThrow) throw new SyntaxError("bad json"); return JSON.parse(J(st.file)); },
      write: (g) => { st.writes++; st.order.push("write"); st.file = g; if (o.onWrite) o.onWrite(); return g; } },
    cloud: o.cloud || { refresh: async () => null, applyGroupOps: async () => null },
    track: (r) => st.tracked.push(r), now: o.now, setTimer: o.setTimer, clearTimer: o.clearTimer,
  });
  return { agent, st, wc, turns };
}
const apply = (ops, sid = S1) => ({ session_id: sid, action: "apply", ops });

(async () => {
  // ── ① 路由 ──
  { const { agent } = rig({ turns: { [S1]: { phase: "running", view: "local" }, [S2]: { phase: "queued", view: "local" } } });
    const bad = [null, [], { session_id: "x", action: "show" }, { session_id: S1, action: "drop" }, apply([]), apply(Array(51).fill({ op: "unassign", strategies: ["a"] })), apply([["create", "x"]]), apply("x")];
    const rs = []; for (const b of bad) rs.push(await agent.handle(b));
    ok("① 形狀不對(不是物件、session id 不合格、action 不認得、ops 空／51 個／不是物件)→ 400 BAD_OPS", rs.every((r) => r.status === 400 && r.body.ok === false && r.body.code === "BAD_OPS"), J(rs));
    const nt = [await agent.handle(apply([{ op: "create", name: "x" }], S3)), await agent.handle(apply([{ op: "create", name: "x" }], S2))];
    ok("① 沒有這一輪、排隊中 → 409 NO_TURN(lib 歸 WRITE_FAILED)", nt.every((r) => r.status === 409 && r.body.code === "NO_TURN"), J(nt));
    ok("① 這幾種錯誤都不是 404(404 只留給舊外殼)", rs.concat(nt).every((r) => r.status !== 404)); }

  // ── ② 本機視角 ──
  { const { agent, st } = rig();
    const r = await agent.handle({ session_id: S1, action: "show" });
    ok("② show:檔案現值＋這台電腦的策略鍵與顯示名(沒有顯示名用鍵)、不寫、不問畫面", r.status === 200 && r.body.view === "local" && J(r.body.strat_groups) === J(G0())
      && J(r.body.strategies) === J([{ key: "a", display_name: "A 策略" }, { key: "b", display_name: "b" }, { key: "c", display_name: "c" }]) && st.writes === 0 && st.sent.length === 0, J(r)); }
  { const { agent, st } = rig();
    const r = await agent.handle(apply([{ op: "create", name: "台股" }, { op: "assign", folder: "台股", strategies: ["b", "zzz"] }]));
    const nf = st.file.folders[1];
    ok("② apply:順序 begin → 寫檔 → push,回 200 view=local、寫入後的整包與 unknown", r.status === 200 && r.body.ok === true && r.body.view === "local" && J(st.order) === J(["begin:local", "write", "push:local"])
      && nf && nf.name === "台股" && /^f[0-9a-z]{8}$/.test(nf.id) && st.file.map.b === nf.id && st.file.map.a === "fa0000001" && J(r.body.unknown) === J(["zzz"]) && J(r.body.strat_groups) === J(st.file), J({ r, order: st.order }));
    ok("② push 帶的是寫入後的整包;埋點 ok 一則", J(st.sent[1].groups) === J(st.file) && J(st.tracked) === J(["ok"]), J(st.tracked)); }
  { const { agent, st } = rig({ renderer: (m) => (m.kind === "begin" ? { ok: true } : { applied: false }) });
    const r = await agent.handle(apply([{ op: "create", name: "台股" }]));
    ok("② 畫面拒收 push(用戶同時動了資料夾)→ 409 WRITE_FAILED conflict(lib 重送一次);埋點 conflict", r.status === 409 && r.body.code === "WRITE_FAILED" && r.body.reason === "conflict" && st.writes === 1 && J(st.tracked) === J(["conflict"]), J(r)); }
  { const { agent, st } = rig({ renderer: (m) => (m.kind === "begin" ? { ok: false } : { applied: true }) });
    const r = await agent.handle(apply([{ op: "create", name: "台股" }]));
    ok("② begin 回不行 → busy、不寫、不推、不送埋點", r.status === 409 && r.body.reason === "busy" && st.writes === 0 && J(st.order) === J(["begin:local"]) && st.tracked.length === 0, J(r)); }
  { const { agent, st } = rig({ renderer: () => undefined });
    const t0 = Date.now(), r = await agent.handle(apply([{ op: "create", name: "台股" }])), dt = Date.now() - t0;
    ok("② begin 1.5 秒沒回 → busy、不寫", r.body.reason === "busy" && st.writes === 0 && dt >= 1400 && dt < 4000, J({ r, dt })); }
  { const { agent, st } = rig({ renderer: (m) => (m.kind === "begin" ? { ok: true } : undefined) });
    const r = await agent.handle(apply([{ op: "create", name: "台股" }]));
    ok("② push 沒回 → 當作已套用(檔已寫):200", r.status === 200 && st.writes === 1 && J(st.tracked) === J(["ok"]), J(r)); }
  { const { agent, st } = rig({ noWin: true });
    const r = await agent.handle(apply([{ op: "assign", folder: "加密幣", strategies: ["c"] }]));
    ok("② 沒有視窗(或頁面還在載入):只寫檔、不問畫面", r.status === 200 && st.sent.length === 0 && st.writes === 1 && st.file.map.c === "fa0000001", J(r)); }
  { const { agent, st } = rig();
    const r = await agent.handle(apply([{ op: "assign", folder: "加密幣", strategies: ["nope1", "nope2"] }]));
    ok("② 策略全對不到:不寫、不問畫面,回現值與 unknown", r.status === 200 && st.writes === 0 && st.sent.length === 0 && J(r.body.unknown) === J(["nope1", "nope2"]) && J(r.body.strat_groups) === J(G0()), J(r)); }
  { const twenty = { v: 1, folders: Array.from({ length: 20 }, (_, i) => ({ id: "f" + String(i).padStart(8, "0"), name: "n" + i, emoji: null })), map: {} };
    const { agent, st } = rig({ file: twenty });
    const r = await agent.handle(apply([{ op: "create", name: "多一個" }]));
    ok("② 資料夾滿了 → 400 FOLDERS_FULL、不寫;埋點 folders_full", r.status === 400 && r.body.code === "FOLDERS_FULL" && st.writes === 0 && J(st.tracked) === J(["folders_full"]), J({ r, t: st.tracked }));
    const keys = Array.from({ length: 1001 }, (_, i) => "s" + i), m = {}; keys.slice(0, 1000).forEach((k) => { m[k] = "fa0000001"; });
    const b = rig({ file: { v: 1, folders: G0().folders, map: m }, keys });
    const r2 = await b.agent.handle(apply([{ op: "assign", folder: "加密幣", strategies: ["s1000"] }]));
    ok("② 歸類滿了(known = 這台電腦的策略,全在)→ 400 MAP_FULL;埋點 map_full", r2.status === 400 && r2.body.code === "MAP_FULL" && b.st.writes === 0 && J(b.st.tracked) === J(["map_full"]), J(r2)); }
  { const { agent, st } = rig({ readThrow: true });
    const r = await agent.handle(apply([{ op: "create", name: "台股" }]));
    ok("② 檔案讀不懂 → WRITE_FAILED、不寫(不拿空結構套用)", r.status !== 200 && r.status !== 404 && r.body.code === "WRITE_FAILED" && st.writes === 0, J(r)); }
  { const { agent, st } = rig();
    const r = await agent.handle(apply([{ op: "create", name: "a\u202eb" }]));
    ok("② 名稱帶雙向覆寫 → 400 BAD_NAME、不寫", r.status === 400 && r.body.code === "BAD_NAME" && st.writes === 0, J(r)); }

  // ── ③ 雲端視角 ──
  const SNAP = (o) => ({ code: "OK", machine: { state: "running" }, strategies_ok: true, strategies_partial: false,
    strategies: [{ name: "c1", display_name: "雲一" }, { name: "c2" }], strat_groups: { v: 1, folders: [], map: {} }, ...(o || {}) });
  const cloudRig = (snap, res, extra) => { const calls = []; const r = rig({ turns: { [S1]: { phase: "running", view: "cloud" } }, ...(extra || {}),
    cloud: { refresh: async () => (typeof snap === "function" ? snap() : snap), applyGroupOps: async (ops, known, deadline) => { calls.push({ ops, known, deadline }); r.st.order.push("post"); return typeof res === "function" ? res() : res; } } }); r.calls = calls; return r; };
  { const bads = [null, { code: "NO_LOGIN" }, SNAP({ transient: "OFFLINE" }), SNAP({ strategies_ok: false }), SNAP({ machine: { state: "none" } })];
    const rs = []; for (const s of bads) { const c = cloudRig(s, { ok: true }); rs.push([await c.agent.handle(apply([{ op: "create", name: "x" }])), c.calls.length]); }
    ok("③ 沒登入／讀不到／上一份(transient)／清單沒帶／沒有主機 → CLOUD_UNAVAILABLE,不送", rs.every(([r, n]) => r.body.code === "CLOUD_UNAVAILABLE" && r.status !== 404 && n === 0), J(rs)); }
  { const c = cloudRig(SNAP({ strategies_partial: true }), { ok: true });
    const r = await c.agent.handle({ session_id: S1, action: "show" });
    ok("③ show:快照的資料夾＋策略鍵與顯示名;清單讀不全時標 strategies_partial", r.status === 200 && r.body.view === "cloud" && J(r.body.strategies) === J([{ key: "c1", display_name: "雲一" }, { key: "c2", display_name: "c2" }]) && r.body.strategies_partial === true && c.calls.length === 0, J(r)); }
  { const W = { v: 1, folders: [{ id: "fz0000001", name: "台股", emoji: null }], map: { c1: "fz0000001" } };
    const c = cloudRig(SNAP(), { ok: true, strat_groups: W });
    const r = await c.agent.handle(apply([{ op: "create", name: "台股" }, { op: "assign", folder: "台股", strategies: ["c1", "local_only"] }]));
    ok("③ apply:begin → 送動作(對不到的拿掉、known = 快照的名字、帶 deadline)→ push,回 api 寫入後的整包", r.status === 200 && r.body.view === "cloud" && J(r.body.strat_groups) === J(W) && J(r.body.unknown) === J(["local_only"])
      && J(c.st.order) === J(["begin:cloud", "post", "push:cloud"]) && J(c.calls[0].ops[1].strategies) === J(["c1"]) && J(c.calls[0].known) === J(["c1", "c2"]) && typeof c.calls[0].deadline === "number", J({ r, order: c.st.order, calls: c.calls }));
    ok("③ 雲端分頁不送電腦版埋點(api 那筆 via=desktop 已涵蓋)、不寫本機檔", c.st.tracked.length === 0 && c.st.writes === 0); }
  { const c = cloudRig(SNAP({ strategies_partial: true }), { ok: true, strat_groups: { v: 1, folders: [], map: {} } });
    await c.agent.handle(apply([{ op: "unassign", strategies: ["c1"] }]));
    ok("③ 清單讀不全(strategies_partial)→ 不帶 known(超過 1000 由 api 回 MAP_FULL,不刪只缺摘要的歸屬)", c.calls.length === 1 && c.calls[0].known === null, J(c.calls)); }
  { const map = [[{ ok: false, code: "API_TOO_OLD" }, "API_TOO_OLD"], [{ ok: false, code: "NO_LOGIN" }, "CLOUD_UNAVAILABLE"], [{ ok: false, status: 400, error_code: "FOLDERS_FULL" }, "FOLDERS_FULL"],
      [{ ok: false, status: 400, error_code: "AMBIGUOUS_FOLDER" }, "AMBIGUOUS_FOLDER"], [{ ok: false, status: 409, error_code: "BUSY" }, "WRITE_FAILED:busy"], [{ ok: false, code: "TIMEOUT" }, "WRITE_FAILED:busy"],
      [{ ok: false, status: 503, error_code: "READ_FAILED" }, "WRITE_FAILED:read_failed"], [{ ok: false, status: 429, error_code: null }, "WRITE_FAILED:http 429"], [{ ok: false, code: "FAIL" }, "WRITE_FAILED:fail"],
      [{ ok: false, status: 400, error_code: "BAD_STRAT_GROUPS" }, "WRITE_FAILED:bad_strat_groups"]];
    const got = [];
    for (const [res] of map) { const c = cloudRig(SNAP(), res); const r = await c.agent.handle(apply([{ op: "create", name: "x" }])); got.push(r.body.code + (r.body.code === "WRITE_FAILED" ? ":" + r.body.reason : "")); if (r.status === 404 || r.status === 200) got.push("BAD_STATUS"); }
    ok("③ api 回應對到 lib 的碼:舊 api → API_TOO_OLD、沒登入 → CLOUD_UNAVAILABLE、400 的五種照碼、BUSY／過時限 → busy(lib 重送)、其餘 WRITE_FAILED", J(got) === J(map.map((x) => x[1])), J(got)); }
  { const c = cloudRig(SNAP(), { ok: true, strat_groups: { v: 1, folders: [], map: {} } }, { renderer: (m) => (m.kind === "begin" ? { ok: true } : { applied: false }) });
    const r = await c.agent.handle(apply([{ op: "create", name: "x" }]));
    ok("③ 雲端 push 被拒(計數變了)→ conflict", r.status === 409 && r.body.reason === "conflict", J(r));
    const d = cloudRig(SNAP(), { ok: true }, { renderer: (m) => (m.kind === "begin" ? { ok: false } : { applied: true }) });
    const r2 = await d.agent.handle(apply([{ op: "create", name: "x" }]));
    ok("③ 雲端 begin 回不行(groups 還沒送出、flush 失敗)→ busy、不送", r2.body.reason === "busy" && d.calls.length === 0, J(r2)); }
  { const c = rig({ turns: { [S1]: { phase: "running" } } });
    await c.agent.handle(apply([{ op: "create", name: "x" }]));
    ok("③ rec 沒有 view(手機來的回合)→ 本機", c.st.writes === 1); }

  // ── ④ 鏈與總時限 ──
  { const { agent, st, turns } = rig({ renderer: (m) => new Promise((res) => setTimeout(() => res(m.kind === "begin" ? { ok: true } : { applied: true }), 20)) });
    turns.set(S2, { phase: "running", view: "local" });
    const [r1, r2] = await Promise.all([agent.handle(apply([{ op: "create", name: "甲" }, { op: "assign", folder: "甲", strategies: ["b"] }], S1)),
      agent.handle(apply([{ op: "create", name: "乙" }, { op: "assign", folder: "乙", strategies: ["c"] }], S2))]);
    const names = st.file.folders.map((f) => f.name);
    ok("④ 兩個分頁同時請:一條鏈逐一處理(第二個的 begin 在第一個 push 之後)、兩邊都寫進去", r1.status === 200 && r2.status === 200 && J(st.order) === J(["begin:local", "write", "push:local", "begin:local", "write", "push:local"])
      && J(names) === J(["加密幣", "甲", "乙"]) && st.file.map.b && st.file.map.c && st.file.map.b !== st.file.map.c, J({ order: st.order, file: st.file })); }
  { // 假時鐘:now 與 setTimer 都由測試推進
    let T = 0; const timers = [];
    const setTimer = (fn, ms) => { const x = { at: T + ms, fn }; timers.push(x); return x; }, clearTimer = (x) => { const i = timers.indexOf(x); if (i >= 0) timers.splice(i, 1); };
    const advance = async (ms) => { T += ms; for (;;) { const due = timers.filter((x) => x.at <= T).sort((a, b) => a.at - b.at); if (!due.length) break; due.forEach((x) => clearTimer(x)); due.forEach((x) => x.fn()); await tickN(); } };
    let releaseRefresh; const hung = new Promise((res) => { releaseRefresh = res; });
    const posts = [];
    const { agent, turns } = rig({ turns: { [S1]: { phase: "running", view: "cloud" }, [S2]: { phase: "running", view: "cloud" } }, noWin: true, now: () => T, setTimer, clearTimer,
      cloud: { refresh: () => hung, applyGroupOps: async (ops) => { posts.push(ops); return { ok: true, strat_groups: { v: 1, folders: [], map: {} } }; } } });
    void turns;
    const p1 = agent.handle(apply([{ op: "unassign", strategies: ["c1"] }], S1));
    await tickN(); await advance(5000);
    const p2 = agent.handle(apply([{ op: "unassign", strategies: ["c1"] }], S2));
    await tickN(); await advance(15000);
    const r1 = await p1;
    ok("④ 卡在 refresh 超過 20 秒 → busy(沒開始寫)", r1.status === 409 && r1.body.reason === "busy", J(r1));
    await advance(5000);
    const r2 = await p2;
    ok("④ 排在後面、自己的 20 秒也到了 → busy", r2.status === 409 && r2.body.reason === "busy", J(r2));
    releaseRefresh({ code: "OK", machine: { state: "running" }, strategies_ok: true, strategies: [{ name: "c1" }], strat_groups: { v: 1, folders: [], map: {} } });
    await tickN(20);
    ok("④ 逾時回了 busy 的那兩個,之後 refresh 回來也不寫(不在 lib 講沒寫成之後才寫進去)", posts.length === 0, J(posts)); }
  { // 前一個已經在寫(卡在 POST)、後一個在鏈上排到自己的 20 秒:後一個回 busy,前一個寫完後也不輪到它跑
    let T = 0; const timers = [];
    const setTimer = (fn, ms) => { const x = { at: T + ms, fn }; timers.push(x); return x; }, clearTimer = (x) => { const i = timers.indexOf(x); if (i >= 0) timers.splice(i, 1); };
    const advance = async (ms) => { T += ms; const due = timers.filter((x) => x.at <= T); due.forEach((x) => clearTimer(x)); due.forEach((x) => x.fn()); await tickN(); };
    let releasePost, refreshes = 0, sends = 0;
    const { agent } = rig({ turns: { [S1]: { phase: "running", view: "cloud" }, [S2]: { phase: "running", view: "cloud" } }, noWin: true, now: () => T, setTimer, clearTimer,
      cloud: { refresh: async () => { refreshes++; return { code: "OK", machine: { state: "running" }, strategies_ok: true, strategies: [{ name: "c1" }], strat_groups: { v: 1, folders: [], map: {} } }; },
        applyGroupOps: () => { sends++; return new Promise((res) => { releasePost = res; }); } } });
    const p1 = agent.handle(apply([{ op: "unassign", strategies: ["c1"] }], S1));
    await tickN();
    const p2 = agent.handle(apply([{ op: "unassign", strategies: ["c1"] }], S2));
    await tickN(); await advance(20500);
    const r2 = await p2;
    releasePost({ ok: true, strat_groups: { v: 1, folders: [], map: {} } }); const r1 = await p1; await tickN(10);
    ok("④ 排在鏈上就過了 20 秒 → busy;前一個寫完後不再輪到它(沒有多一次 refresh、多一次送出)", r2.body.reason === "busy" && r1.status === 200 && refreshes === 1 && sends === 1, J({ r1, r2, refreshes, sends })); }
  { let T = 0; const timers = [];
    const setTimer = (fn, ms) => { const x = { at: T + ms, fn }; timers.push(x); return x; }, clearTimer = (x) => { const i = timers.indexOf(x); if (i >= 0) timers.splice(i, 1); };
    const advance = async (ms) => { T += ms; const due = timers.filter((x) => x.at <= T); due.forEach((x) => clearTimer(x)); due.forEach((x) => x.fn()); await tickN(); };
    let releasePost;
    const { agent } = rig({ turns: { [S1]: { phase: "running", view: "cloud" } }, noWin: true, now: () => T, setTimer, clearTimer,
      cloud: { refresh: async () => ({ code: "OK", machine: { state: "running" }, strategies_ok: true, strategies: [{ name: "c1" }], strat_groups: { v: 1, folders: [], map: {} } }),
        applyGroupOps: () => new Promise((res) => { releasePost = res; }) } });
    let done = null; const p = agent.handle(apply([{ op: "unassign", strategies: ["c1"] }])).then((r) => { done = r; });
    await tickN(); await advance(21000); await tickN();
    ok("④ 已經送出(開始寫)才過 20 秒:不先回 busy,等真的結果", done === null);
    releasePost({ ok: true, strat_groups: { v: 1, folders: [], map: {} } }); await p;
    ok("④ …結果回來照實回 200", done && done.status === 200, J(done)); }

  for (const env of ["local", "cloud"]) { // 稽核 P3-1:已經開始寫才逼近 20 秒,push 照樣等滿 1.5 秒;畫面 1 秒後才拒收也要回 conflict,不能先當成已套用
    let T = 0; const timers = [];
    const setTimer = (fn, ms) => { const x = { at: T + ms, fn }; timers.push(x); return x; }, clearTimer = (x) => { const i = timers.indexOf(x); if (i >= 0) timers.splice(i, 1); };
    const advance = async (ms) => { const end = T + ms; for (;;) { const due = timers.filter((x) => x.at <= end).sort((a, b) => a.at - b.at)[0]; if (!due) break; T = due.at; clearTimer(due); due.fn(); await tickN(); } T = end; await tickN(); };
    const renderer = (m) => (m.kind === "begin" ? { ok: true } : new Promise((res) => setTimer(() => res({ applied: false }), 1000)));
    const c = env === "local"
      ? rig({ renderer, now: () => T, setTimer, clearTimer, onWrite: () => { T += 19900; } })
      : cloudRig(SNAP(), () => { T += 19900; return { ok: true, strat_groups: { v: 1, folders: [], map: {} } }; }, { renderer, now: () => T, setTimer, clearTimer });
    let done = null;
    const p = c.agent.handle(apply([{ op: "create", name: "x" }])).then((r) => { done = r; });
    await tickN(10); await advance(1200); await advance(1000); await p;
    ok("④ " + env + ":已經開始寫才逼近 20 秒,push 照樣等滿 1.5 秒;畫面晚 1 秒拒收 → conflict", done && done.status === 409 && done.body.reason === "conflict", J(done));
  }

  // ── ⑤ HTTP ──
  { const { agent } = rig();
    const TOKEN = "proxy-secret";
    const srv = http.createServer((req, res) => { if (req.method === "POST" && req.url === "/strat-groups") return agent.serve(req, res, (h) => h === TOKEN); res.writeHead(404); res.end(); });
    await new Promise((r) => srv.listen(0, "127.0.0.1", r));
    const port = srv.address().port;
    const call = (opt, body) => new Promise((resolve) => { const req = http.request({ host: "127.0.0.1", port, path: "/strat-groups", method: "POST", ...opt }, (res) => { const b = []; res.on("data", (c) => b.push(c)); res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(b).toString() })); }); req.on("error", (e) => resolve({ status: 0, err: String(e) })); req.end(body); });
    const body = J({ session_id: S1, action: "show" });
    const a = await call({ headers: { "x-api-key": TOKEN } }, body);
    ok("⑤ header 帶 token → 200 JSON", a.status === 200 && JSON.parse(a.body).view === "local", J(a));
    ok("⑤ 不帶任何 CORS header", !Object.keys(a.headers).some((h) => /^access-control-/i.test(h)), J(a.headers));
    const b = await call({}, J({ session_id: S1, action: "show", token: TOKEN, "x-api-key": TOKEN }));
    const q = await call({ path: "/strat-groups?x-api-key=" + TOKEN }, body);
    ok("⑤ token 放 body → 403;放 query → 路徑對不上 404(lib 不會這樣送)", b.status === 403 && q.status === 404, J([b.status, q.status]));
    const o = await call({ method: "OPTIONS", headers: { "x-api-key": TOKEN } }, "");
    ok("⑤ OPTIONS(瀏覽器 preflight)→ 404,preflight 失敗", o.status === 404 && !o.headers["access-control-allow-origin"]);
    const big = await call({ headers: { "x-api-key": TOKEN } }, "x".repeat(64 * 1024 + 10));
    const nj = await call({ headers: { "x-api-key": TOKEN } }, "{not json");
    ok("⑤ body 超過 64 KB → 413、不是 JSON → 400 BAD_OPS", (big.status === 413 || big.status === 0) && nj.status === 400 && JSON.parse(nj.body).code === "BAD_OPS", J([big.status, nj]));
    srv.close(); }

  // ── ⑥ cloud.js applyGroupOps ──
  { let creds = { token: "t", appSecret: "s", who: "u1" }, reply = null, emits = 0; const posts = [];
    const env = (o) => ({ status: 200, body: Object.assign({ machine: { state: "running" }, portfolio: { config: {} }, portfolio_stale: false, strategies_summary: [], strat_groups: { v: 1, folders: [], map: {} } }, o || {}) });
    let gate = null;
    const post = async (url, body, x) => { if (url.endsWith(PREFS_ENDPOINT)) { posts.push({ body, x }); if (gate) await gate; return reply(body); } return env(); };
    let T = 1000;
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => creds, post, now: () => T, setTimer: () => 0, clearTimer: () => {}, onChange: () => { emits++; } });
    await h.refresh(true);
    const W = { v: 1, folders: [{ id: "fz0000001", name: "台股", emoji: null }], map: { c1: "fz0000001" } };
    reply = () => ({ status: 200, body: { status: "ok", strat_groups: W } });
    const e0 = emits, r = await h.applyGroupOps([{ op: "create", name: "台股" }], ["c1"], T + 5000);
    ok("⑥ body 只帶 token、app_secret、strat_groups_ops、strat_groups_known、host_owner(舊 api 不認得、不影響);逾時 = deadline 剩下的", J(Object.keys(posts[0].body).sort()) === J(["app_secret", "host_owner", "strat_groups_known", "strat_groups_ops", "token"]) && posts[0].x && posts[0].x.timeout === 5000, J(posts[0]));
    ok("⑥ 成功:回清過的整包、快照換上、推一次", r.ok === true && J(r.strat_groups) === J(W) && J(h.snapshot().strat_groups) === J(W) && emits === e0 + 1, J(r));
    await h.applyGroupOps([{ op: "create", name: "x" }], null, T + 5000);
    ok("⑥ known 是 null → 不帶 strat_groups_known", !("strat_groups_known" in posts[1].body));
    reply = () => ({ status: 200, body: { status: "ok" } });
    const old1 = await h.applyGroupOps([{ op: "create", name: "x" }], null, T + 5000);
    reply = () => ({ status: 400, body: { error_code: "BAD_CURRENCY" } });
    const old2 = await h.applyGroupOps([{ op: "create", name: "x" }], null, T + 5000);
    ok("⑥ 回應沒有 strat_groups、400 BAD_CURRENCY → API_TOO_OLD", old1.code === "API_TOO_OLD" && old2.code === "API_TOO_OLD", J([old1, old2]));
    reply = (b) => ({ status: 200, body: { status: "ok", strat_groups: b.strat_groups } });
    const n = posts.length, man = await h.setStratPrefs({ strat_groups: W, epoch: h.snapshot().epoch });
    ok("⑥ 不沿用 groupsPrefsOff 的副作用:之後用戶手動拖資料夾照送", man.ok === true && posts.length === n + 1 && "strat_groups" in posts[n].body, J(man));
    reply = () => ({ status: 400, body: { error_code: "BAD_CURRENCY" } });
    await h.setStratPrefs({ strat_groups: W, epoch: h.snapshot().epoch });   // 手動拖那條收到 BAD_CURRENCY:這個帳號的資料夾寫回關掉
    const m2 = posts.length, off = await h.applyGroupOps([{ op: "create", name: "x" }], null, T + 5000);
    ok("⑥ 已經 groupsPrefsOff 的帳號:直接 API_TOO_OLD、不送", off.code === "API_TOO_OLD" && posts.length === m2, J(off));
    h.reset(); creds = { token: "t2", appSecret: "s2", who: "u2" }; await h.refresh(true);
    const m3 = posts.length, late = await h.applyGroupOps([{ op: "create", name: "x" }], null, T - 1);
    ok("⑥ 過了 deadline → TIMEOUT、不送", late.code === "TIMEOUT" && posts.length === m3, J(late));
    reply = () => ({ status: 409, body: { error_code: "BUSY" } });
    const busy = await h.applyGroupOps([{ op: "create", name: "x" }], null, T + 5000);
    ok("⑥ 其餘狀態原樣交回(status＋error_code)", busy.ok === false && busy.status === 409 && busy.error_code === "BUSY", J(busy));
    creds = null;
    ok("⑥ 沒登入 → NO_LOGIN、不送", (await h.applyGroupOps([{ op: "create", name: "x" }], null, T + 5000)).code === "NO_LOGIN");
    creds = { token: "t2", appSecret: "s2", who: "u2" };
    // 同一條鏈:畫面那包在路上時,動作排在它後面
    let open; gate = new Promise((res) => { open = res; });
    reply = (b) => ({ status: 200, body: { status: "ok", ...(b.strat_order ? { strat_order: b.strat_order } : {}), ...(b.strat_groups_ops ? { strat_groups: W } : {}) } });
    const k = posts.length, A = h.setStratPrefs({ strat_order: ["c1"], epoch: h.snapshot().epoch }), B = h.applyGroupOps([{ op: "create", name: "x" }], null, T + 5000);
    await tickN();
    ok("⑥ applyGroupOps 跟 setStratPrefs 排同一條:前一包落地前不送", posts.length === k + 1, posts.length - k);
    gate = null; open(); await Promise.all([A, B]);
    ok("⑥ …前一包落地後才送動作", posts.length === k + 2 && "strat_order" in posts[k].body && "strat_groups_ops" in posts[k + 1].body); }
  { // 主行程等 begin 時不佔 prefsChain:畫面 begin 的 flush 經 setStratPrefs 進同一條鏈,要能在 1.5 秒內回來
    const posts = [];
    const env = { status: 200, body: { machine: { state: "running" }, portfolio: { config: {} }, portfolio_stale: false, strategies_summary: [{ name: "c1" }], strat_groups: { v: 1, folders: [], map: {} } } };
    const post = async (url, body) => { if (url.endsWith(PREFS_ENDPOINT)) { posts.push(Object.keys(body).filter((x) => x !== "token" && x !== "app_secret" && x !== "host_owner").join()); return { status: 200, body: { status: "ok", ...(body.strat_groups_ops ? { strat_groups: { v: 1, folders: [], map: {} } } : {}), ...(body.strat_order ? { strat_order: body.strat_order } : {}) } }; } return env; };
    const h = createCloudHost({ apiBase: "https://x", getCreds: () => ({ token: "t", appSecret: "s", who: "u" }), post, setTimer: () => 0, clearTimer: () => {} });
    await h.refresh(true);
    const { agent } = rig({ turns: { [S1]: { phase: "running", view: "cloud" } }, cloud: { refresh: () => h.refresh(true), applyGroupOps: (o, k, d) => h.applyGroupOps(o, k, d) },
      renderer: (m) => (m.kind === "begin" ? h.setStratPrefs({ strat_order: ["c1"], epoch: h.snapshot().epoch }).then((r) => ({ ok: r.ok === true })) : { applied: true }) });
    const t0 = Date.now(), r = await agent.handle(apply([{ op: "unassign", strategies: ["c1"] }]));
    ok("⑥ 畫面 begin 時 flush 經同一條鏈也回得來(不卡到逾時):先送畫面那包、再送動作", r.status === 200 && J(posts) === J(["strat_order,strat_prefs_max", "strat_groups_ops,strat_groups_known"]) && Date.now() - t0 < 1400, J({ r, posts })); }

  // ── ⑦ renderer ──
  { const sfSrc = read(path.join(R, "stratflags.js"));
    const cut = (s, head) => { const i = s.indexOf(head); if (i < 0) throw new Error("no " + head); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, s[k + 1] === ";" ? k + 2 : k + 1); } throw new Error("unbalanced " + head); };
    const timers = [], prefsSet = [], cloudSet = [], refreshed = [], polls = [];
    let cloudReply = { ok: true };
    const ctx = { console, JSON, Object, Array, Set, Map, Promise, Date,
      setTimeout: (fn, ms) => { const x = { fn, ms }; timers.push(x); return x; }, clearTimeout: (x) => { const i = timers.indexOf(x); if (i >= 0) timers.splice(i, 1); },
      window: { blave: { stratPrefsSet: (w) => { prefsSet.push(w); return Promise.resolve({}); }, cloudStratPrefsSet: (p) => { cloudSet.push(p); return Promise.resolve(cloudReply); } } },
      $: () => ({ querySelector: () => ({}) }), stratRefresh: (x) => { refreshed.push(x); return Promise.resolve(); }, sgEditing: () => false, ENV: { sig: { side: "x" }, cloudDirty: false }, trPollSoon: (ms) => { polls.push(ms); }, RP: { list: [] }, t: (k) => k };
    vm.runInNewContext([/^const SF = \{[\s\S]*?\};.*$/m.exec(sfSrc)[0], /^const SF_SAVE_MS = .*$/m.exec(sfSrc)[0], /^const SF_RETRY_MS = .*$/m.exec(sfSrc)[0], /^const SF_ROWS_MAX = .*$/m.exec(sfSrc)[0],
      /^const SFC = .*$/m.exec(sfSrc)[0], /^const SFC_KEYS = .*$/m.exec(sfSrc)[0], /^const SG_AGENT = .*$/m.exec(sfSrc)[0],
      cut(sfSrc, "function sfSave("), cut(sfSrc, "function sfFlush("), cut(sfSrc, "function sfForget("), cut(sfSrc, "const SF_LOCAL = {"),
      cut(sfSrc, "function sfCloudPrefs("), cut(sfSrc, "function sfCloudSave("), cut(sfSrc, "function sfCloudArm("), cut(sfSrc, "function sfCloudTrim("), cut(sfSrc, "function sfCloudFlush("), cut(sfSrc, "function sfCloudForget("), cut(sfSrc, "const SF_CLOUD = {"),
      cut(sfSrc, "async function sgAgentBegin("), cut(sfSrc, "function sgAgentPush("),
      "this.SF = SF; this.SFC = SFC; this.L = SF_LOCAL; this.C = SF_CLOUD; this.begin = sgAgentBegin; this.push = sgAgentPush; this.flush = sfCloudFlush; this.prefs = sfCloudPrefs; this.forget = sfForget;"].join("\n"), ctx);
    const g1 = { v: 1, folders: [{ id: "fa0000001", name: "A", emoji: null }], map: {} };
    ctx.L.setGroups(g1);
    ok("⑦ 本機改資料夾:修改計數 +1、排一包 300ms", ctx.SF.groupsRev === 1 && timers.length === 1 && timers[0].ms === 300);
    let b = await ctx.begin("local");
    ok("⑦ 本機 begin:清掉計時器、立刻送出排著的那包、回 ok", b.ok === true && timers.length === 0 && prefsSet.length === 1 && J(prefsSet[0].stratGroups) === J(g1) && ctx.SF.dirty.size === 0, J({ b, prefsSet }));
    const NEW = { v: 1, folders: [{ id: "fa0000001", name: "A", emoji: null }, { id: "fb0000001", name: "B", emoji: null }], map: { x: "fb0000001" } };
    let p = ctx.push("local", NEW);
    ok("⑦ 本機 push、計數沒變 → 收下整包、重畫", p.applied === true && J(ctx.SF.groups) === J(NEW) && refreshed.length === 1, J(p));
    await ctx.begin("local"); ctx.L.setGroups(g1);
    p = ctx.push("local", NEW);
    ok("⑦ 本機 push、begin 之後用戶又動了 → 拒收、不換整包(排著的那包 300ms 後蓋回檔案)", p.applied === false && J(ctx.SF.groups) === J(g1) && timers.length === 1, J(p));
    timers.length = 0; ctx.SF.dirty.clear();
    ctx.SF.groups = NEW; await ctx.begin("local"); ctx.forget("x");
    await Promise.all(timers.splice(0).map((x) => x.fn()));   // 那包已經送出(dirty 清空):只剩修改計數擋得住
    ok("⑦ 刪策略清掉歸屬也算動了資料夾 → 拒收(已送出也一樣)", ctx.SF.dirty.size === 0 && ctx.push("local", NEW).applied === false && !("x" in ctx.SF.groups.map));
    timers.length = 0; ctx.SF.dirty.clear();
    ok("⑦ 沒 begin 過的 push → 拒收", (() => { ctx.SF.groupsRev++; return ctx.push("local", NEW).applied === false; })());
    // 雲端
    ctx.prefs({ epoch: 1, fetched_at: 1, strategies_ok: true, strategies: [{ name: "c1" }], strat_groups: { v: 1, folders: [], map: {} } });
    ctx.C.setGroups(g1);
    const tCount = timers.length;
    b = await ctx.begin("cloud");
    ok("⑦ 雲端 begin:groups 還沒送出 → 回不行;排著的那包不動(用戶的修改照送)", b.ok === false && timers.length === tCount && ctx.SFC.dirty.has("groups"), J(b));
    timers.length = 0; await ctx.flush(false);
    ok("⑦ sfCloudFlush 回 promise、resolve 成主行程的回覆", cloudSet.length === 1 && "strat_groups" in cloudSet[0]);
    ctx.C.moved(["c1"]);
    cloudReply = { ok: false, code: "RATE_LIMITED" };
    b = await ctx.begin("cloud");
    ok("⑦ 雲端 begin:排著順序 → 立刻送出;送出失敗(429)→ 回不行", b.ok === false && cloudSet.length === 2 && "strat_order" in cloudSet[1], J({ b, n: cloudSet.length }));
    ok("⑦ …失敗那包照舊排 5 秒補送(這次 begin 沒成)", timers.length === 1 && timers[0].ms === 5000, J(timers.map((x) => x.ms)));
    cloudReply = { ok: true };
    b = await ctx.begin("cloud");
    ok("⑦ 雲端 begin:先清掉 5 秒補送的計時器、立刻送出、成功才回 ok", b.ok === true && timers.length === 0 && cloudSet.length === 3, J({ b, timers: timers.length }));
    ctx.SFC.over.groups = g1; ctx.SFC.syncedAt.groups = 5; ctx.ENV.sig.side = "x";
    p = ctx.push("cloud");
    ok("⑦ 雲端 push、計數沒變 → 拿掉資料夾覆蓋層、重畫(清 sig、標 cloudDirty、馬上輪詢一次)", p.applied === true && !("groups" in ctx.SFC.over) && !("groups" in ctx.SFC.syncedAt) && ctx.ENV.sig.side === null && ctx.ENV.cloudDirty === true && J(polls) === J([0]), J(p));
    await ctx.begin("cloud"); ctx.C.setGroups(g1);
    ok("⑦ 雲端 push、begin 之後用戶又動了(還沒送出)→ 拒收、覆蓋層留著", ctx.push("cloud").applied === false && J(ctx.SFC.over.groups) === J(g1));
    timers.length = 0; await ctx.flush(false);
    await ctx.begin("cloud"); ctx.C.setGroups(g1); timers.length = 0; await ctx.flush(false);
    ok("⑦ 雲端 push、begin 之後用戶又動了而且已經送出 → 照樣拒收(看修改計數)", ctx.SFC.dirty.size === 0 && ctx.push("cloud").applied === false); }

  // ── ⑧ 接線 ──
  { const main = read(path.join(SHELL, "main.js")), pre = read(path.join(SHELL, "preload.js")), sf = read(path.join(R, "stratflags.js"));
    const i = main.indexOf('if (req.method === "POST" && req.url === "/strat-groups") return sgAgent().serve(req, res, imgAuthOk);'), j = main.indexOf('if (req.method !== "POST" || req.url !== "/chat-image") return end(404);');
    ok("⑧ main.js:/strat-groups 掛在傳圖接收端、在 /chat-image 的 404 之前、同一個 imgAuthOk", i > 0 && j > i && j - i < 300);
    const line = /^  rec\.view = (.*);$/m.exec(main);
    const viewOf = line && new Function("payload", "return " + line[1] + ";");
    ok("⑧ startTurn 記 rec.view:viewing.env=cloud → cloud;本機、手機(沒有 viewing)、交接回合(handoff 但 viewing 是本機)→ local", !!viewOf && viewOf({ viewing: { env: "cloud" } }) === "cloud" && viewOf({ viewing: { env: "local" } }) === "local" && viewOf({}) === "local" && viewOf({ viewing: { env: "local" }, handoff: "up" }) === "local" && viewOf({ viewing: "cloud" }) === "local");
    ok("⑧ rec.view 緊接在進表之後、任何 await 之前定,跟 rec.cloud 分開", /turnCountsCloud\(payload\)\);\n  turns\.set\(sid, rec\);\n(?:  \/\/[^\n]*\n)*  rec\.view = [^\n]*\n/.test(main) && main.indexOf("  rec.view = ") < main.indexOf("await", main.indexOf("async function startTurn(")));
    ok("⑧ sgAgent 接線:本機鍵過 LIB_NAME_RE、讀檔嚴格(只有沒檔才當空的)、埋點 sfolder_agent、雲端走 cloudHost().applyGroupOps", /keys: \(\) => stratNames\(\)\.filter\(\(n\) => LIB_NAME_RE\.test\(n\)\)/.test(main) && /if \(e && e\.code === "ENOENT"\) return stratGroupsClean\(null\); throw e;/.test(main)
      && /tm\(\)\.track\("sfolder_agent", \{ r \}\)/.test(main) && /cloudHost\(\)\.applyGroupOps\(ops, known, deadline\)/.test(main) && /win: \(\) => \{ const w = turnWin\(\); return w && !w\.webContents\.isLoading\(\) \? w : null; \}/.test(main));
    ok("⑧ 回覆走 handle(只收自家頁面)、交給 reply 比對 sender", /handle\("sg-agent-reply", \(e, id, r\) => sgAgent\(\)\.reply\(e\.sender, id, r\), false\);/.test(main));
    ok("⑧ cloudHost 的 post 轉交第三個參數(逾時)", /post: \(u, b, x\) => postJSON\(u, b, x \|\| \(/.test(main));
    ok("⑧ preload:onSgAgent 只轉四個欄、sgAgentReply 只回 ok／applied 兩個布林", /onSgAgent: \(fn\) => ipcRenderer\.on\("sg-agent", \(_e, m\) => fn\(m && typeof m === "object" \? \{ id: m\.id, kind: m\.kind, env: m\.env, groups: m\.groups \} : \{\}\)\)/.test(pre)
      && /sgAgentReply: \(id, r\) => ipcRenderer\.invoke\("sg-agent-reply", id, \{ ok: !!\(r && r\.ok === true\), applied: !\(r && r\.applied === false\) \}\)/.test(pre));
    ok("⑧ renderer 收 sg-agent、begin／push 出錯一律回不行", /window\.blave\.onSgAgent\(async \(m\) => \{/.test(sf) && /catch \(_\) \{ r = \{ ok: false, applied: false \}; \}/.test(sf));
    ok("⑧ 打包清單有 stratagent.js", /"stratagent\.js"/.test(read(path.join(SHELL, "electron-builder.config.js"))));
    const tmMod = require(path.join(SHELL, "telemetry.js"));
    ok("⑧ 埋點白名單:sfolder_agent 的 r 四個值、主行程送(不在 FROM_RENDERER)、每日去重", J(tmMod.EVENTS.sfolder_agent) === J({ r: ["ok", "folders_full", "map_full", "conflict"] })
      && /\nconst DAILY = \[[^\]]*"sfolder_agent"[^\]]*\];/.test(read(path.join(SHELL, "telemetry.js"))) && !/const FROM_RENDERER = \[[^\]]*"sfolder_agent"/.test(read(path.join(SHELL, "telemetry.js")))); }

  finished = true;
  console.log(red ? "\n" + red + " FAILED" : "\nALL PASS");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
