// 雲端 tab 側欄的旗標與拖拉排序寫回(0.1.29;spec desktop-strat-flags-2026-10 §3 行為 1、7、8)。不起 Electron。
//   ① cloud.js setStratPrefs:只送有帶的那一鍵(+ token / app_secret,不帶 base_currency);壞形狀不打 api;
//      成功把值補進 snapshot;舊 api(400 BAD_CURRENCY)→ UNSUPPORTED、這個帳號之後不再送、換人才重試;429 / 5xx 下次照送
//   ② renderer stratflags.js 的雲端覆蓋層:api 那份(stale)上疊本機剛改的;300ms trailing debounce 一包、只帶改過的鍵、整份送;
//      寫失敗 / 舊 api → 覆蓋留著(fail-soft);成功且信封追上 → 放手、之後跟 api(網頁再改也跟得上);換帳號清掉
//      寫回成功時作廢在途的狀態請求(舊信封晚到不蓋回去);一次只送一包(前一包落地才送下一包);
//      epoch 對不上 / 鑰匙圈換人但信封還沒換 → NO_LOGIN 不送
//   ③ sfCloudHold:拖拉中擋重建、只排一次補畫;拖完 waiters 跑完
//   ④ 送出前修剪(沒超過 1000 原樣送;超過才丟掉不在清單的名字,還是太多就退回、講一聲)、429 / 失敗補送一次、送出中又改過的鍵不放手;preload 只轉四個鍵
//   ⑤ 資料夾 strat_groups(spec strategy-sidebar-folders §3 舊 api):只帶 groups 回 BAD_CURRENCY → 只關資料夾寫回;帶了順序 → 200 但回應沒 strat_groups
//      → groupsOff、不標已同步(覆蓋留著,下一輪輪詢不把資料夾洗掉);關掉後順序與旗標照寫;換帳號重試;修剪只在清單完整時;刪策略清 map
// 跑法:node tests/check_shell_cloud_strat_prefs.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const SHELL = path.join(__dirname, "..", "shell"), R = path.join(SHELL, "renderer");
let red = 0; const ok = (n, c, d) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || d === undefined ? "" : "  ← " + String(d).slice(0, 600))); if (!c) red++; };
const J = JSON.stringify;
const sfSrc = fs.readFileSync(path.join(R, "stratflags.js"), "utf8");
const cut = (s, head) => { const i = s.indexOf(head); if (i < 0) throw new Error("no " + head); let d = 0; for (let k = s.indexOf("{", i); k < s.length; k++) { if (s[k] === "{") d++; else if (s[k] === "}" && --d === 0) return s.slice(i, s[k + 1] === ";" ? k + 2 : k + 1); } throw new Error("unbalanced " + head); };
const { createCloudHost, PREFS_ENDPOINT } = require(path.join(SHELL, "cloud.js"));
const env = (o) => ({ status: 200, body: Object.assign({ machine: { state: "running" }, portfolio: { config: {} }, portfolio_stale: false, strategies_summary: [], strat_order: ["a", "b"], strat_flags: { a: 1 } }, o || {}) });

(async () => {
  // ── ① cloud.js ──
  let creds = { token: "t", appSecret: "s", who: "u1" }, reply = null; const posts = [];
  const post = async (url, body) => {
    if (url.endsWith(PREFS_ENDPOINT)) { posts.push(body); return reply(body); }
    return env();
  };
  const h = createCloudHost({ apiBase: "https://x", getCreds: () => creds, post, now: () => Date.now(), setTimer: () => 0, clearTimer: () => {} });
  await h.refresh(true);
  const sp = (q) => h.setStratPrefs(q && typeof q === "object" && !Array.isArray(q) ? { ...q, epoch: h.snapshot().epoch } : q);
  reply = (b) => ({ status: 200, body: { status: "ok", ...(b.strat_flags ? { strat_flags: b.strat_flags } : {}), ...(b.strat_order ? { strat_order: b.strat_order } : {}) } });
  let r = await sp({ strat_flags: { b: 3 } });
  ok("① 只送 strat_flags 一鍵 + token / app_secret + 畫面以為的那台 host_owner + 讀得到幾筆(沒有 base_currency、沒有 strat_order)", r.ok === true && posts.length === 1 && J(Object.keys(posts[0]).sort()) === J(["app_secret", "host_owner", "strat_flags", "strat_prefs_max", "token"]) && posts[0].host_owner === "self" && posts[0].strat_prefs_max === 1000 && J(posts[0].strat_flags) === J({ b: 3 }), J({ r, posts }));
  ok("① 成功:snapshot 的 strat_flags 換上、strat_order 不動", J(h.snapshot().strat_flags) === J({ b: 3 }) && J(h.snapshot().strat_order) === J(["a", "b"]), J(h.snapshot()));
  r = await sp({ strat_order: ["b", "a"] });
  ok("① 只送 strat_order 一鍵", r.ok && J(Object.keys(posts[1]).sort()) === J(["app_secret", "host_owner", "strat_order", "strat_prefs_max", "token"]) && J(h.snapshot().strat_order) === J(["b", "a"]), J(posts[1]));
  const n0 = posts.length;
  const bad = [await sp({ strat_flags: { a: 9 } }), await sp({ strat_order: ["a", 3] }), await sp({ strat_flags: [1] }), await sp(null), await sp({ base_currency: "TWD" })];
  ok("① 壞形狀(旗標 9、名字非字串、flags 是陣列、null、只帶幣別)→ BAD,不打 api", bad.every((x) => x.ok === false && x.code === "BAD") && posts.length === n0, J(bad));
  reply = () => ({ status: 429, body: {} });
  r = await sp({ strat_order: ["a"] });
  reply = () => ({ status: 500 });
  const r5 = await sp({ strat_order: ["a"] });
  reply = () => ({ status: 400, body: { error_code: "BAD_STRAT_GROUPS" } });
  const r4 = await sp({ strat_order: ["a"] });
  ok("① 429 → RATE_LIMITED、500 → FAIL、其他 4xx → REJECTED(內容被拒,補送也一樣),三次都真的送了", r.code === "RATE_LIMITED" && r5.code === "FAIL" && r4.code === "REJECTED" && posts.length === n0 + 3);
  reply = () => ({ status: 400, body: { error_code: "BAD_CURRENCY", options: ["USD"] } });
  r = await sp({ strat_flags: { a: 2 } });
  const r2 = await sp({ strat_order: ["b"] });
  ok("① 舊 api(400 BAD_CURRENCY)→ UNSUPPORTED;之後同一個帳號不再送(不燒指令那一桶)", r.code === "UNSUPPORTED" && r2.code === "UNSUPPORTED" && posts.length === n0 + 4, J({ r, r2, n: posts.length - n0 }));
  ok("① 失敗不動 snapshot", J(h.snapshot().strat_order) === J(["b", "a"]) && J(h.snapshot().strat_flags) === J({ b: 3 }));
  h.reset(); creds = { token: "t2", appSecret: "s2", who: "u2" }; reply = () => ({ status: 200, body: { status: "ok" } });
  r = await sp({ strat_order: ["x"] });
  ok("① 換帳號(reset)後重新試(新部署的 api 或另一個人)", r.ok === true && posts.length === n0 + 5);
  creds = null;
  ok("① 沒登入 → NO_LOGIN,不打 api", (await sp({ strat_order: ["x"] })).code === "NO_LOGIN" && posts.length === n0 + 5);
  {
    // 寫回成功作廢在途的狀態請求 / 一次一包 / epoch 與換人
    let cr = { token: "t", appSecret: "s", who: "u1" }, serverPrefs = { strat_order: ["a", "b"], strat_flags: { a: 1 } }, stateGate = null, prefGate = null;
    const pp = [];
    const post2 = async (url, body) => {
      if (url.endsWith(PREFS_ENDPOINT)) {
        pp.push(body); if (prefGate) await prefGate;
        if (body.strat_order) serverPrefs = { ...serverPrefs, strat_order: body.strat_order };
        return { status: 200, body: { status: "ok", ...(body.strat_order ? { strat_order: body.strat_order } : {}), ...(body.strat_flags ? { strat_flags: body.strat_flags } : {}) } };
      }
      const old = serverPrefs; if (stateGate) await stateGate;   // 寫入前就送出的那一份:帶的是寫之前的偏好
      return env(old);
    };
    const g = createCloudHost({ apiBase: "https://x", getCreds: () => cr, post: post2, now: () => Date.now(), setTimer: () => 0, clearTimer: () => {} });
    await g.refresh(true);
    let open; stateGate = new Promise((res) => { open = res; });
    const inflight = g.refresh(true);
    const w = await g.setStratPrefs({ strat_order: ["b", "a"], epoch: g.snapshot().epoch });
    stateGate = null; open(); await inflight;
    ok("① 狀態請求在途時寫回成功,舊信封晚到 → snapshot 仍是新值(gen++ 作廢在途那份)", w.ok === true && J(g.snapshot().strat_order) === J(["b", "a"]), J({ w, o: g.snapshot().strat_order }));
    let rel; prefGate = new Promise((res) => { rel = res; });
    const ep = g.snapshot().epoch, A = g.setStratPrefs({ strat_order: ["a", "b"], epoch: ep }), B = g.setStratPrefs({ strat_order: ["b", "a", "c"], epoch: ep });
    await new Promise((res) => setTimeout(res, 5));
    const before = pp.length;
    prefGate = null; rel(); const ra = await A, rb = await B;
    ok("① 一次只送一包:第一包落地前第二包不送;落地順序 = 送出順序,伺服器留最後那包", before === 2 && ra.ok && rb.ok && pp.length === 3
      && J(pp[1].strat_order) === J(["a", "b"]) && J(pp[2].strat_order) === J(["b", "a", "c"]) && J(serverPrefs.strat_order) === J(["b", "a", "c"]), J({ before, n: pp.length, s: serverPrefs }));
    const n1 = pp.length;
    const e1 = await g.setStratPrefs({ strat_order: ["a"], epoch: ep + 1 }), e2 = await g.setStratPrefs({ strat_order: ["a"] });
    cr = { token: "t9", appSecret: "s9", who: "u9" };   // 鑰匙圈換人了,輪詢還沒 drop(信封仍是 u1 的)
    const e3 = await g.setStratPrefs({ strat_order: ["a"], epoch: ep });
    ok("① epoch 對不上 / 沒帶 epoch / 鑰匙圈換人但信封還是上一個人的 → NO_LOGIN,不打 api", [e1, e2, e3].every((x) => x.code === "NO_LOGIN") && pp.length === n1, J([e1, e2, e3]));
  }

  { // 同一次登入、換了主機(團隊):畫面那一份是上一台的 → 不打;api 說不是這台(HOST_CHANGED)→ 沒寫、馬上重抓信封
    let team = null, states = 0, rep = () => ({ status: 200, body: { status: "ok", strat_order: ["a"] } }); const pp = [];
    const g = createCloudHost({ apiBase: "https://x", getCreds: () => ({ token: "t", appSecret: "s", who: "u1" }), now: () => Date.now(), setTimer: () => 0, clearTimer: () => {},
      post: async (url, body) => { if (url.endsWith(PREFS_ENDPOINT)) { pp.push(body); return rep(); } states++; return env({ team_host: team }); } });
    const key = () => require(path.join(SHELL, "cloud.js")).ownerKeyOf(g.snapshot()), put = (owner) => g.setStratPrefs({ strat_order: ["a"], epoch: g.snapshot().epoch, owner });
    await g.refresh(true); const own = key(); team = { role: "member", owner_uid: 5, owner_name: "X" }; await g.refresh(true);
    const old = await put(own), n = pp.length, cur = await put(key());
    ok("① 換到團隊主機後,上一台的順序不送;這一台的照送、帶擁有者的 uid", old.code === "NO_LOGIN" && n === 0 && cur.ok && pp.length === 1 && pp[0].host_owner === 5, J([old, cur, pp]));
    rep = () => ({ status: 409, body: { error_code: "HOST_CHANGED" } }); team = null; const s0 = states, r = await put(key()); await new Promise((res) => setTimeout(res, 0));
    ok("① api 說主機換了 → 不算寫進去、不補送,信封馬上重抓", r.ok === false && r.code === "REJECTED" && states === s0 + 1 && key() === own, J([r, states - s0, key()])); }

  // ── ② renderer 覆蓋層 ──
  const timers = [], sent = [], epochs = []; let answer = { ok: true, code: "OK" };
  const ctx = {
    console, JSON, Object, Promise, Date,
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }, clearTimeout: (id) => { if (timers[id - 1]) timers[id - 1].fn = null; },
    $: (id) => (id === "sf-why" ? ctx.why : id === "up-pill-why" ? ctx.upWhy : {}), t: (k) => k, sfPopClose: () => {},
    why: { textContent: "", hover: false, matches: (q) => q === ":hover" && ctx.why.hover }, upWhy: null, ENV: { sig: { side: "x" } }, polls: 0, trPollSoon: () => { ctx.polls++; },
    window: { blave: { cloudStratPrefsSet: (p) => { const c = JSON.parse(J(p)); epochs.push(c.epoch); delete c.epoch; delete c.owner; sent.push(c); return typeof answer === "function" ? answer() : Promise.resolve(answer); } } },
  };
  vm.runInNewContext([
    "const SF = { dragActive: false, waiters: [], popStore: null };",
    /^const SF_SAVE_MS = .*$/m.exec(sfSrc)[0], /^const SF_RETRY_MS = .*$/m.exec(sfSrc)[0], /^const SF_ROWS_MAX = .*$/m.exec(sfSrc)[0],
    /^const SFC = .*$/m.exec(sfSrc)[0], /^const SFC_KEYS = .*$/m.exec(sfSrc)[0], /^const sgEditing = .*$/m.exec(sfSrc)[0],
    cut(sfSrc, "function sfApplyOrder("), cut(sfSrc, "function sfCloudPrefs("), cut(sfSrc, "function sfCloudSave("), cut(sfSrc, "function sfCloudArm("), cut(sfSrc, "function sfCloudTrim("), cut(sfSrc, "function sfCloudFlush("), /^const SF_WHY_MS = .*$/m.exec(sfSrc)[0], cut(fs.readFileSync(path.join(R, "busy.js"), "utf8"), "function busyQuiet("), cut(sfSrc, "function sfWhy("), cut(sfSrc, "function sfCloudRefused("), cut(sfSrc, "function sfCloudForget("),
    cut(sfSrc, "const SF_CLOUD = {"), cut(sfSrc, "function sfCloudHold("),
    "this.SF = SF; this.SFC = SFC; this.SF_CLOUD = SF_CLOUD; this.prefs = sfCloudPrefs; this.apply = sfApplyOrder; this.forget = sfCloudForget; this.hold = sfCloudHold;",
  ].join("\n"), ctx);
  const flush = async () => { const due = timers.splice(0); due.forEach((x) => x.fn && x.fn()); await new Promise((res) => setTimeout(res, 0)); };
  const L = (...n) => n.map((name) => ({ name })), names = (l) => l.map((x) => x.name).join();
  let snap = { epoch: 1, fetched_at: 100, strat_order: ["b", "a"], strat_flags: { a: 1 } };
  let p = ctx.prefs(snap);
  const OF = (x) => J({ order: x.order, flags: x.flags });
  { // 同一次登入、換了主機:上一台的覆蓋與還沒送的都丟掉;信封暫時不是 OK 時不丟
    ctx.trOwnerKey = (c) => (c.team_host ? c.epoch + "|u" + c.team_host.owner_uid : c.epoch); const own = { ...snap, code: "OK" }, team = { ...own, strat_order: ["t1"], strat_flags: {}, team_host: { role: "member", owner_uid: 5 } };
    ctx.prefs(own); ctx.SF_CLOUD.setFlag("b", 2); const kept = ctx.prefs({ ...own }), soft = ctx.prefs({ epoch: 1, code: "OFFLINE" }), dirty = ctx.SFC.dirty.size, now = ctx.prefs(team); await flush();
    ok("② 換了主機(同一次登入):上一台的旗標不畫到這一台、也不送出去;沒換、或信封讀不到時照留", kept.flags.b === 2 && soft.flags.b === 2 && dirty === 1 && J(now.flags) === "{}" && J(now.order) === J(["t1"]) && sent.length === 0 && ctx.SFC.owner === "1|u5", J([kept, soft, dirty, now, sent, ctx.SFC.owner]));
    delete ctx.trOwnerKey; ctx.SFC.owner = null; ctx.SFC.over = {}; timers.length = 0; p = ctx.prefs(snap); }
  // 清單讀不全、歸屬超過 1000 筆:不截斷、不送資料夾,退回存著的、講太多;其他鍵照送
  { const big = {}; for (let i = 0; i < 1005; i++) big["s" + i] = "f1"; ctx.prefs({ epoch: 1, fetched_at: 90, strat_groups: { v: 1, folders: [{ id: "f1", name: "A", emoji: null }], map: {} } });
    ctx.SFC.names = null; ctx.SF_CLOUD.setGroups({ v: 1, folders: [{ id: "f1", name: "A", emoji: null }], map: big }); ctx.SF_CLOUD.moved(["s1"]); await flush();
    ok("② 清單讀不全＋map 超過 1000:這包沒有 strat_groups,順序照送", sent.length === 1 && !("strat_groups" in sent[0]) && "strat_order" in sent[0], J(sent.map((x) => Object.keys(x))));
    ok("② …資料夾退回存著的、講太多", !ctx.SFC.dirty.has("groups") && !("groups" in ctx.SFC.over) && ctx.why.textContent === "side.prefsFull", ctx.why.textContent);
    ctx.why.textContent = ""; ctx.polls = 0; timers.length = 0; sent.length = 0; epochs.length = 0; ctx.SFC.dirty.clear(); ctx.forget(); }
  // 超過 200 支:讀進來一筆不少(少了會把它沒看到的當成刪掉),改一筆整包送得出去
  { const n = Array.from({ length: 300 }, (_, i) => "s" + i), all = (v) => Object.fromEntries(n.map((k) => [k, v]));
    const s = require("../shell/cloud.js").interpret(env({ strat_order: n, strat_flags: all(1), strat_groups: { v: 1, folders: [{ id: "fok0001", name: "A", emoji: null }], map: all("fok0001") } }));
    ok("② 300 支:順序、旗標、歸屬都讀滿", s.strat_order.length === 300 && Object.keys(s.strat_flags).length === 300 && Object.keys(s.strat_groups.map).length === 300);
    ctx.prefs({ ...s, epoch: 77, fetched_at: 95 }); ctx.SF_CLOUD.setFlag("s299", 2); await flush();
    ok("② 300 支:改一支,整包 300 筆送出", sent.length === 1 && Object.keys(sent[0].strat_flags).length === 300 && sent[0].strat_flags.s299 === 2, J(sent.map((x) => Object.keys(x))));
    sent.length = 0; epochs.length = 0; ctx.SFC.dirty.clear(); ctx.forget(); ctx.prefs(snap); }
  ok("② 沒改過 = api 那一份;套序 order 內的先、新策略 append", OF(p) === J({ order: ["b", "a"], flags: { a: 1 } }) && J(p.groups) === '{"v":1,"folders":[],"map":{}}' && names(ctx.apply(L("a", "b", "c"), p.order)) === "b,a,c", J(p));
  ctx.SF_CLOUD.moved(["c", "a", "b"]); ctx.SF_CLOUD.setFlag("b", 3); ctx.SF_CLOUD.setFlag("a", null);
  p = ctx.prefs(snap);
  ok("② 剛拖 / 剛掛:舊信封上疊本機值(重畫不跳回去)", OF(p) === J({ order: ["c", "a", "b"], flags: { b: 3 } }) && names(ctx.apply(L("a", "b", "c"), p.order)) === "c,a,b", J(p));
  ok("② debounce:300ms 之前一包都沒送", sent.length === 0 && timers.filter((x) => x.fn).length === 1 && timers.filter((x) => x.fn)[0].ms === 300);
  await flush();
  ok("② 300ms 後一包、帶兩個改過的鍵、整份送;帶信封的 epoch", sent.length === 1 && J(sent[0]) === J({ strat_order: ["c", "a", "b"], strat_flags: { b: 3 } }) && epochs[0] === 1, J({ sent, epochs }));
  ok("② 成功但信封還沒追上 → 照覆蓋畫", J(ctx.prefs(snap).flags) === J({ b: 3 }));
  snap = { ...snap, strat_order: ["c", "a", "b"], strat_flags: { b: 3 } };
  ctx.prefs(snap);
  ok("② 信封追上(值相同)→ 放手", !("order" in ctx.SFC.over) && !("flags" in ctx.SFC.over), J(ctx.SFC.over));
  snap = { ...snap, fetched_at: 200, strat_flags: { c: 2 } };
  ok("② 放手之後網頁再改 → 跟 api", J(ctx.prefs(snap).flags) === J({ c: 2 }));
  ctx.SF_CLOUD.setFlag("a", 1); await flush();
  ok("② 只改旗標 → 那一包只帶 strat_flags", J(sent[1]) === J({ strat_flags: { c: 2, a: 1 } }), J(sent[1]));
  answer = { ok: false, code: "UNSUPPORTED" };
  ctx.SF_CLOUD.moved(["a", "b", "c"]); await flush();
  snap = { ...snap, fetched_at: 99999 };
  ok("② 舊 api / 寫失敗 → 不回滾:之後的信封(再新也一樣)照畫本機值", J(ctx.prefs(snap).order) === J(["a", "b", "c"]) && J(sent[2]) === J({ strat_order: ["a", "b", "c"] }), J({ p: ctx.prefs(snap), s: sent[2] }));
  answer = { ok: true, code: "OK" };
  ctx.SF_CLOUD.setFlag("b", 2); ctx.forget("b"); await flush();
  ok("② 刪除成功清名字:order 與 flags 都拿掉、跟還沒送的旗標併成一包", sent.length === 4 && J(sent[3]) === J({ strat_flags: { c: 2, a: 1 }, strat_order: ["a", "c"] }), J(sent.slice(3)));
  ctx.SF_CLOUD.setFlag("z", 2);
  ok("② 沒有信封(還沒第一份)不算換帳號:覆蓋不清", J(ctx.prefs({}).flags) === J({ c: 2, a: 1, z: 2 }) && J(ctx.prefs(undefined).flags) === J({ c: 2, a: 1, z: 2 })
    && J(ctx.SF_CLOUD.flags()) === J({ c: 2, a: 1, z: 2 }), J({ p: ctx.prefs({}), cur: ctx.SF_CLOUD.flags() }));
  ok("② 換帳號(epoch 變了)→ 覆蓋清掉、還沒送的那包作廢", OF(ctx.prefs({ epoch: 2, strat_order: [], strat_flags: {} })) === J({ order: [], flags: {} }) && timers.every((x) => !x.fn));
  // ── ④ 修剪 / 補送 / 送出中又改 ──
  answer = { ok: true, code: "OK" }; sent.length = 0; timers.length = 0;
  snap = { epoch: 2, fetched_at: 300, strat_order: [], strat_flags: { a: 1, gone: 2 }, strategies_ok: true, strategies_partial: false, strategies: [{ name: "a" }, { name: "b" }] };
  ctx.prefs(snap); ctx.SF_CLOUD.setFlag("b", 3); await flush();
  ok("④ 清單完整、沒超過 1000:不在清單的旗標也原樣送(可能是還沒進名單的新策略)", J(sent[0]) === J({ strat_flags: { a: 1, gone: 2, b: 3 } }), J(sent[0]));
  const many = {}; for (let i = 0; i < 1250; i++) many["s" + i] = 1;
  ctx.prefs({ ...snap, epoch: 22, fetched_at: 400, strat_flags: many, strategies_partial: true }); ctx.SF_CLOUD.setFlag("a", 2); await flush();
  ok("④ 清單讀不全、旗標超過 1000:不截斷也不送,退回存著的、講太多", sent.length === 1 && !("flags" in ctx.SFC.over) && ctx.why.textContent === "side.prefsFull", J([sent.length, ctx.why.textContent]));
  ctx.why.textContent = ""; ctx.prefs({ ...snap, epoch: 23, strat_flags: many }); ctx.SF_CLOUD.setFlag("b", 3); await flush();
  ok("④ 清單完整、旗標超過 1000:只丟不在清單的,送得出去、不講(覆蓋本身不動)", sent.length === 2 && J(sent[1]) === J({ strat_flags: { b: 3 } }) && "s0" in ctx.SFC.over.flags && ctx.why.textContent === "", J(sent[1]));
  { const n = Array.from({ length: 1001 }, (_, i) => "s" + i), at = (k) => Object.fromEntries(n.slice(0, k).map((x) => [x, 1])), all = { ...snap, strategies: n.map((name) => ({ name })) };
    ctx.prefs({ ...all, epoch: 24, strat_flags: at(999) }); ctx.SF_CLOUD.setFlag("s999", 1); await flush();
    ok("④ 剛好 1000 支都在清單:整包送", sent.length === 3 && Object.keys(sent[2].strat_flags).length === 1000 && ctx.why.textContent === "");
    ctx.prefs({ ...all, epoch: 25, strat_flags: at(1000) }); ctx.SF_CLOUD.setFlag("s1000", 1); ctx.SF_CLOUD.moved(n); await flush();
    ok("④ 第 1001 支:旗標不送、退回、講太多(不默默少一支);同一包的順序照送前 1000", sent.length === 4 && J(Object.keys(sent[3])) === '["strat_order"]' && sent[3].strat_order.length === 1000 && !("flags" in ctx.SFC.over) && ctx.why.textContent === "side.prefsFull", J([sent.length, ctx.why.textContent]));
    ctx.why.textContent = ""; }
  ctx.prefs({ ...snap, epoch: 3, fetched_at: 500, strat_flags: {} }); sent.length = 0; timers.length = 0;
  answer = { ok: false, code: "RATE_LIMITED" };
  ctx.SF_CLOUD.setFlag("a", 1); await flush();
  ok("④ 429 → 排一次 5 秒後的補送", sent.length === 1 && timers.filter((x) => x.fn).length === 1 && timers.filter((x) => x.fn)[0].ms === 5000, J(timers.map((x) => [!!x.fn, x.ms])));
  answer = { ok: false, code: "FAIL" }; await flush();
  ok("④ 補送同一包;再失敗不再排(只補一次)", sent.length === 2 && J(sent[1]) === J(sent[0]) && timers.every((x) => !x.fn), J({ sent, t: timers.map((x) => [!!x.fn, x.ms]) }));
  answer = { ok: false, code: "UNSUPPORTED" }; ctx.SF_CLOUD.setFlag("b", 2); await flush();
  ok("④ 舊 api / NO_LOGIN 不補送", sent.length === 3 && timers.every((x) => !x.fn));
  answer = { ok: false, code: "REJECTED" }; ctx.SF_CLOUD.setFlag("b", 3); await flush();
  ok("④ 4xx 被拒(REJECTED)不補送(同網頁:只補 429 / 5xx / 連不上)", sent.length === 4 && timers.every((x) => !x.fn));
  let resolveA; answer = () => new Promise((res) => { resolveA = res; });
  ctx.SF_CLOUD.setFlag("a", 3); const due = timers.splice(0); due.forEach((x) => x.fn && x.fn());
  answer = { ok: true, code: "OK" };
  ctx.SF_CLOUD.setFlag("a", 2);   // 第一包還在路上又改了
  resolveA({ ok: true, code: "OK" }); await new Promise((res) => setTimeout(res, 0));
  ok("④ 送出中又改過的鍵:第一包成功也不放手(下一包還沒送)", !ctx.SFC.syncedAt.flags && J(ctx.prefs({ ...snap, epoch: 3, fetched_at: 99999, strat_flags: { a: 3 } }).flags.a) === "2", J({ s: ctx.SFC.syncedAt, f: ctx.SFC.over.flags }));
  { const preSrc = fs.readFileSync(path.join(SHELL, "preload.js"), "utf8"), calls = []; let api = null;
    vm.runInNewContext(preSrc, { require: () => ({ contextBridge: { exposeInMainWorld: (_n, o) => { api = o; } }, ipcRenderer: { invoke: (...a) => { calls.push(a); return Promise.resolve(); }, on: () => {}, send: () => {}, removeListener: () => {} } }),
      process: { platform: "darwin", argv: [] }, console });
    api.cloudStratPrefsSet({ strat_order: ["a"], strat_flags: { a: 1 }, epoch: 4, token: "x", app_secret: "y", base_currency: "TWD" });
    api.cloudStratPrefsSet({ strat_groups: { v: 1, folders: [], map: {} }, epoch: 4 });
    ok("④ preload 只轉 strat_order / strat_flags / strat_groups / epoch / owner 五個鍵到 cloud-strat-prefs", calls.length === 2 && calls[0][0] === "cloud-strat-prefs" && J(Object.keys(calls[0][1]).sort()) === J(["epoch", "owner", "strat_flags", "strat_groups", "strat_order"])
      && J(calls[1][1].strat_groups) === '{"v":1,"folders":[],"map":{}}', J(calls)); }
  // ── ⑤ 資料夾 ──
  {
    const GR = (map) => ({ v: 1, folders: [{ id: "fok0001", name: "主力", emoji: "🪙" }], map: map || { a: "fok0001" } });
    let cr = { token: "t", appSecret: "s", who: "u1" }, rep = null; const pp = [];
    const post3 = async (url, body) => (url.endsWith(PREFS_ENDPOINT) ? (pp.push(body), rep(body)) : env());
    const k = createCloudHost({ apiBase: "https://x", getCreds: () => cr, post: post3, now: () => Date.now(), setTimer: () => 0, clearTimer: () => {} });
    await k.refresh(true);
    const sg = (q) => k.setStratPrefs({ ...q, epoch: k.snapshot().epoch });
    rep = (b) => ({ status: 200, body: { status: "ok", ...(b.strat_groups ? { strat_groups: { ...b.strat_groups, map: {} } } : {}) } });
    let r = await sg({ strat_groups: GR() });
    ok("⑤ 新 api:只送 strat_groups 一鍵(不認得的 emoji 原樣送,權威在 api);snapshot 換成 api 回的清過值", r.ok === true && !r.groupsOff && J(Object.keys(pp[0]).sort()) === J(["app_secret", "host_owner", "strat_groups", "strat_prefs_max", "token"])
      && pp[0].strat_groups.folders[0].emoji === "🪙" && J(k.snapshot().strat_groups.map) === "{}", J({ r, s: k.snapshot().strat_groups }));
    const n0 = pp.length;
    const bad = [await sg({ strat_groups: { v: 1, folders: [{ id: "fok0001", name: "x", emoji: "123456789" }], map: {} } }), await sg({ strat_groups: { v: 2, folders: [], map: {} } }), await sg({ strat_groups: { folders: "x", map: {} } })];
    ok("⑤ 形狀不對(emoji 過長、v 不是 1、folders 不是陣列)→ BAD,不打 api", bad.every((x) => x.code === "BAD") && pp.length === n0, J(bad));
    // 舊 api 第一種:只帶 groups → 400 BAD_CURRENCY
    rep = (b) => (b.strat_order || b.strat_flags ? { status: 200, body: { status: "ok", ...(b.strat_order ? { strat_order: b.strat_order } : {}) } } : { status: 400, body: { error_code: "BAD_CURRENCY" } });
    r = await sg({ strat_groups: GR() });
    const r2 = await sg({ strat_groups: GR() });
    ok("⑤ 舊 api(只帶 groups → 400 BAD_CURRENCY):UNSUPPORTED,之後只帶 groups 不再送", r.code === "UNSUPPORTED" && r2.code === "UNSUPPORTED" && pp.length === n0 + 1, J({ r, r2, n: pp.length - n0 }));
    r = await sg({ strat_order: ["b", "a"], strat_groups: GR() });
    ok("⑤ 資料夾關了、順序照寫:body 拿掉 strat_groups(不設 stratPrefsOff)", r.ok === true && !("strat_groups" in pp[pp.length - 1]) && J(pp[pp.length - 1].strat_order) === J(["b", "a"]), J(pp[pp.length - 1]));
    k.reset(); cr = { token: "t2", appSecret: "s2", who: "u2" }; await k.refresh(true);
    // 舊 api 第二種:帶了順序 → 200、靜默丟掉 groups(回應沒有 strat_groups 鍵)
    const before = J(k.snapshot().strat_groups);
    r = await sg({ strat_order: ["a"], strat_groups: GR() });
    ok("⑤ 換帳號後重試;舊 api 第二種(帶順序 → 200 沒回 strat_groups):ok + groupsOff、snapshot 的資料夾不動", r.ok === true && r.groupsOff === true && "strat_groups" in pp[pp.length - 1] && J(k.snapshot().strat_groups) === before, J({ r, s: k.snapshot().strat_groups }));
    const n1 = pp.length, r3 = await sg({ strat_groups: GR() }), r4 = await sg({ strat_flags: { a: 1 }, strat_groups: GR() });
    ok("⑤ groupsOff 之後:只帶 groups → UNSUPPORTED 不送;帶旗標照送、不帶 groups", r3.code === "UNSUPPORTED" && r4.ok === true && pp.length === n1 + 1 && !("strat_groups" in pp[n1]), J({ r3, r4 }));
    // 太多、沒存:兩種回應都把 rejected 交給畫面,snapshot 是存著的那份
    k.reset(); cr = { token: "t4", appSecret: "s4", who: "u4" }; await k.refresh(true);
    rep = (b) => (b.strat_order ? { status: 200, body: { status: "ok", strat_order: b.strat_order, rejected: ["strat_groups", "x"], strat_groups: GR({ kept: "fok0001" }) } }
      : { status: 400, body: { error_code: "BAD_STRAT_GROUPS", rejected: ["strat_groups"] } });
    const r6 = await sg({ strat_order: ["a"], strat_groups: GR() }), r7 = await sg({ strat_groups: GR() });
    ok("⑤ 太多:跟順序一起 → ok 帶 rejected(只留送過的欄)、不當舊 api;只送資料夾 → REJECTED 帶 rejected;資料夾是存著的那份", r6.ok === true && J(r6.rejected) === '["strat_groups"]' && !r6.groupsOff
      && r7.code === "REJECTED" && J(r7.rejected) === '["strat_groups"]' && J(k.snapshot().strat_groups.map) === J({ kept: "fok0001" }) && J(k.snapshot().strat_order) === '["a"]', J({ r6, r7, s: k.snapshot().strat_groups }));
    // 更舊的 api:連順序都不收(BAD_CURRENCY)→ 整個關(既有行為)
    k.reset(); cr = { token: "t3", appSecret: "s3", who: "u3" }; await k.refresh(true);
    rep = () => ({ status: 400, body: { error_code: "BAD_CURRENCY" } });
    r = await sg({ strat_order: ["a"], strat_groups: GR() });
    const n2 = pp.length, r5 = await sg({ strat_order: ["b"] });
    ok("⑤ 帶了順序也 BAD_CURRENCY(連順序都不收的 api):整個關掉,之後順序也不送", r.code === "UNSUPPORTED" && r5.code === "UNSUPPORTED" && pp.length === n2);
  }
  {
    // renderer 覆蓋層:送出、修剪、groupsOff 不放手、刪策略清 map
    sent.length = 0; timers.length = 0; answer = { ok: true, code: "OK" };
    const full = { epoch: 7, fetched_at: 1000, strat_order: [], strat_flags: {}, strat_groups: { v: 1, folders: [], map: {} }, strategies_ok: true, strategies_partial: false, strategies: [{ name: "a" }, { name: "b" }] };
    ctx.prefs(full);
    const G1 = { v: 1, folders: [{ id: "fok0001", name: "主力", emoji: "⭐" }], map: { a: "fok0001", gone: "fok0001" } };
    ctx.SF_CLOUD.setGroups(G1); await flush();
    ok("⑤ setGroups → 300ms 後一包 strat_groups;清單說完整、但 agent 剛放進資料夾的那支還沒進名單 → 照送,不踢出資料夾", sent.length === 1 && J(sent[0]) === J({ strat_groups: G1 }), J(sent));
    { const big = { a: "fok0001" }; for (let i = 0; i < 1000; i++) big["old" + i] = "fok0001"; sent.length = 0; ctx.SF_CLOUD.setGroups({ ...G1, map: big }); await flush();
      ok("⑤ 歸屬超過 1000、清單完整:丟掉不在清單的再送", sent.length === 1 && J(sent[0].strat_groups.map) === J({ a: "fok0001" }), J(sent.length)); }
    ctx.prefs({ ...full, epoch: 8, strategies_partial: true }); sent.length = 0;
    ctx.SF_CLOUD.setGroups(G1); await flush();
    ok("⑤ 清單讀不全(strategies_partial):不修剪 map(不吃真的歸屬)", J(sent[0].strat_groups.map) === J({ a: "fok0001", gone: "fok0001" }), J(sent[0]));
    ctx.prefs({ ...full, epoch: 9, strategies: [] }); sent.length = 0;
    ctx.SF_CLOUD.setGroups(G1); await flush();
    ok("⑤ 主機停機 / 清單空:不修剪", J(sent[0].strat_groups.map) === J({ a: "fok0001", gone: "fok0001" }));
    answer = { ok: true, code: "OK", groupsOff: true }; sent.length = 0;
    ctx.prefs({ ...full, epoch: 10 }); ctx.SF_CLOUD.setGroups(G1); ctx.SF_CLOUD.moved(["b", "a"]); await flush();
    const later = ctx.prefs({ ...full, epoch: 10, fetched_at: 999999, strat_order: ["b", "a"] });
    ok("⑤ 回 groupsOff:順序照常放手、資料夾不標已同步——之後更新的信封(沒有資料夾)也照畫本機的資料夾", !ctx.SFC.syncedAt.groups && "groups" in ctx.SFC.over && !("order" in ctx.SFC.over) && J(later.groups.folders) === J(G1.folders), J({ s: ctx.SFC.syncedAt, g: later.groups }));
    // 太多、沒存:退回存著的、講一聲;同一包的別欄照放手;送出後又改過的不退
    const kept = { ...full, strat_groups: { v: 1, folders: G1.folders, map: { b: "fok0001" } } };
    for (const [ep, label, res] of [[20, "200 帶 rejected", { ok: true, code: "OK", rejected: ["strat_groups"] }], [21, "只送這一欄的 400", { ok: false, code: "REJECTED", rejected: ["strat_groups"] }]]) {
      answer = res; sent.length = 0; ctx.why.textContent = ""; ctx.why.hover = false; ctx.upWhy = res.ok ? { hidden: false, dataset: {} } : null;   /* 沒按過更新時那個節點不存在 */ ctx.ENV.sig.side = "x"; ctx.polls = 0; timers.length = 0;
      ctx.prefs({ ...kept, epoch: ep }); ctx.SF_CLOUD.setGroups(G1); if (res.ok) ctx.SF_CLOUD.moved(["b", "a"]); await flush();
      ok("⑤ 太多(" + label + "):退回存著的資料夾、講太多、收掉同一個位置的更新那句、側欄重畫、不補送", J(ctx.prefs({ ...kept, epoch: ep }).groups) === J(kept.strat_groups) && (!res.ok || ctx.upWhy.hidden === true)
        && ctx.why.textContent === "side.prefsFull" && ctx.ENV.sig.side === null && ctx.polls === 1 && sent.length === 1 && timers.filter((x) => x.fn).map((x) => x.ms).join() === "6000", J({ w: ctx.why.textContent, o: ctx.SFC.over, t: timers.map((x) => x.ms) }));
      if (res.ok) ok("⑤ …同一包的順序照常", "order" in ctx.SFC.syncedAt && J(ctx.SFC.cur.order) === '["b","a"]', J(ctx.SFC.syncedAt));
      ctx.why.hover = !res.ok; await flush();
      if (res.ok) ok("⑤ …6 秒後收掉", ctx.why.textContent === "");
      else { const held = ctx.why.textContent; ctx.why.onmouseleave(); ok("⑤ …滑鼠停在上面先不收,移開才收", held === "side.prefsFull" && ctx.why.textContent === ""); }
    }
    ctx.why.textContent = ""; let late; answer = () => new Promise((res) => { late = res; });
    ctx.prefs({ ...kept, epoch: 23 }); ctx.SF_CLOUD.setGroups(G1); await flush();
    const G2 = { v: 1, folders: G1.folders, map: { b: "fok0001", a: "fok0001" } }; ctx.SF_CLOUD.setGroups(G2);
    late({ ok: false, code: "REJECTED", rejected: ["strat_groups"] }); await new Promise((res) => setTimeout(res, 0));
    ok("⑤ 太多、但送出後又改過:不退、不講,由下一包決定", ctx.SFC.over.groups === G2 && ctx.why.textContent === "" && timers.some((x) => x.fn), J(ctx.SFC.over));
    answer = { ok: true, code: "OK" }; sent.length = 0; timers.length = 0;
    ctx.prefs({ ...full, epoch: 11, strat_groups: { v: 1, folders: G1.folders, map: { a: "fok0001", b: "fok0001" } } });
    ctx.forget("a"); await flush();
    ok("⑤ 刪策略成功:map 拿掉那個名字", J(sent[0].strat_groups.map) === J({ b: "fok0001" }) && !("a" in ctx.SFC.cur.groups.map), J(sent));
    ctx.SF.dragActive = false;
  }
  { const html = fs.readFileSync(path.join(R, "index.html"), "utf8"), app = fs.readFileSync(path.join(R, "app.js"), "utf8");
    ok("⑤ 那句的容器開頁就在、空的、沒有 hidden(讀屏念得到第一次),在側欄底部那一列上方", /<div class="ws-foot">\s*<p class="busy-why" id="sf-why" role="status" aria-live="polite"><\/p>\s*<div id="foot-why"/.test(html));
    ok("⑤ 按更新被擋的那句出來時,收掉這句", /sfWhy\(""\);.*\n\s*busyTell\(busySlot\("up-pill-why"/.test(cut(app, "function upPillBusy("))); }
  // ── ③ sfCloudHold ──
  let repaints = 0;
  ctx.SF.dragActive = true;
  const h1 = ctx.hold(() => repaints++), h2 = ctx.hold(() => repaints++);
  ctx.SF.dragActive = false; ctx.SF.waiters.splice(0).forEach((w) => w());
  ok("③ 拖拉中:擋重建、只排一次補畫;拖完補畫一次;不拖時不擋", h1 === true && h2 === true && repaints === 1 && ctx.hold(() => repaints++) === false && repaints === 1, J({ h1, h2, repaints }));

  console.log(red ? `\n${red} 紅` : "\n全綠");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  例外 " + (e && e.stack)); process.exit(1); });
