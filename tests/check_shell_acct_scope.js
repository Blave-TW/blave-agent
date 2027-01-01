// 選的帳戶換頁、重開 App 都還在(spec multi-acct-scope-next §1):整支 trade.js 真的跑起來(_macct_world),選帳戶、輪詢都走原文。
//   自動下單看的帳戶(scope)與策略組合看的(poAcct)分開記;用戶選的兩頁一起換,Blave 代選的不算。
// 跑法:node tests/check_shell_acct_scope.js
const fs = require("fs"), path = require("path");
const { world, T0 } = require("./_macct_world.js");
let red = 0; const ok = (n, c, info) => { console.log((c ? "PASS  " : "FAIL  ") + n + (c || info === undefined ? "" : "\n      " + JSON.stringify(info))); if (!c) red++; };
const J = JSON.stringify, A2 = "okx__a2", A3 = "okx__a3", NEW = "kucoin__a4";

function page(env, disk, o) {
  const w = world({ env, po: true, report: (o || {}).report }), S = w.S, seen = [];
  disk = disk || {};
  w.run("(x) => { localStorage = x; }")({ getItem: (k) => (k in disk ? disk[k] : null), setItem: (k, v) => { disk[k] = String(v); }, removeItem: (k) => { delete disk[k]; } });
  Object.assign(w.st.cloud, { code: "OK", login_key: (o || {}).key === undefined ? "aaaaaaaaaaaa" : o.key, epoch: 1 });
  w.run("(f) => { trackEvent = f; }")((e, p) => seen.push([e, p]));
  const box = { open: false };
  w.run("(f) => { document.querySelector = f; }")((q) => (box.open && /scrim/.test(q) ? {} : null));
  w.run(`trPresWip = trCapWip = trSpWip = () => null; trFxView = () => ({ cached: null }); trCloudListOk = () => true; poPaintCfg = () => {}; $("cx-scrim").hidden = $("ps-scrim").hidden = true; ENV.cloudDirty = true;`);
  S.list = [{ name: "a", displayName: "a", symbol: "BTCUSDT" }]; S.listLoaded = true;
  const poll = async () => { w.run("ENV.cloudDirty = true; trPoll()"); await w.tick(); };
  return { w, S, disk, seen, box, poll, pick: (id, once) => w.run("trSetScope")(id, null, once), at: () => [S.scope || null, w.run("trPoAcct(trReport())")], rep: () => w.report,
    label: () => { const a = w.run("trScopeAcct(trReport())"); return a && [a.id, a.absent || ""]; },
    add: (id) => { w.run("(f) => { poOpen = f; }")(() => {}); w.run("cxAcctGo")(S, id); },   // 新增完成那一步的原文,回報還沒帶到新帳戶
    drop: (id) => { const r = w.report; r.trade_accounts = r.trade_accounts.filter((a) => a.id !== id); delete r.venues[id]; } };
}

(async () => {
  for (const env of ["local", "cloud"]) {
    { const p = page(env); await p.poll(); const first = p.at();
      p.S.view = "po"; p.S.edits = { a: 9 }; const auto = p.at()[0]; p.S.edits = {}; p.S.view = "tr"; const back = p.at();
      p.S.view = "po"; p.S.edits = { a: 9 }; p.pick("binance"); const same = [p.at(), J(p.S.edits), p.S.poAcct]; p.S.edits = {};
      p.pick(A2); const two = p.at(); p.S.view = "tr"; p.pick(null); const all = p.at();
      ok(env + ":Blave 代選的不算選過,回自動下單仍是全部帳戶;選本來就顯示的那一個算選過、草稿留著;選帳戶兩頁一起換;選全部,策略組合留在上次那個",
        J([first, auto, back]) === J([[null, "binance"], null, [null, "binance"]]) && J(same) === J([["binance", "binance"], '{"a":9}', "binance"]) && J(two) === J([A2, A2]) && J(all) === J([null, A2]), [first, back, same, two, all]); }
    { const p = page(env); await p.poll(); p.pick(A2); p.S.view = "po"; p.S.edits = { a: 9 }; p.pick(A3); const asked = p.w.boxes.length, kept = [p.at(), J(p.S.edits)]; p.w.boxes[0].onOk();
      ok(env + ":有沒存的金額先問;取消兩頁與草稿都沒變,按了才換、草稿丟掉", asked === 1 && J(kept) === J([[A2, A2], '{"a":9}']) && J([p.at(), p.S.edits]) === J([[A3, A3], {}]), [asked, kept, p.at()]); }
    { const d = {}, a = page(env, d); await a.poll(); a.pick(A2); const b = page(env, d); await b.poll(); const again = b.at(), quiet = b.seen.length;
      b.pick(null, true); const once = b.at(), c = page(env, d); await c.poll(); const back = c.at(); c.pick(null); const e = page(env, d); await e.poll();
      ok(env + ":重開還記得,讀回來不送 macct_scope;只看這一次的不蓋掉記住的;選全部也記得", J(again) === J([A2, A2]) && quiet === 0 && J(once) === J([null, A2]) && J(back) === J([A2, A2]) && J(e.at()) === J([null, A2]), [again, quiet, once, back, e.at()]); }
    { const d = {}, a = page(env, d); await a.poll(); a.pick(A2);
      const box = page(env, d); box.box.open = true; await box.poll(); box.box.open = false; await box.poll(); const mine = page(env, d); mine.pick(A3); await mine.poll(); const d2 = { ...d }; const typed = page(env, d2); typed.S.edits = { a: 9 }; await typed.poll();
      const bad = page(env, Object.fromEntries(Object.keys(d).map((k) => [k, '{"auto":"../x","po":7}']))); await bad.poll(); const junk = page(env, Object.fromEntries(Object.keys(d).map((k) => [k, "{"]))); await junk.poll();
      ok(env + ":讀回來時開著框、有沒存的改動、用戶已經自己選過都不套用;存壞的當沒有", J([box.at(), mine.at(), typed.at(), bad.at(), junk.at()]) === J([[null, "binance"], [A3, A3], [null, "binance"], [null, "binance"], [null, "binance"]]), [box.at(), mine.at(), typed.at(), bad.at(), junk.at()]); }
    { const d = {}, p = page(env, d); await p.poll(); p.pick("binance"); p.add(NEW); await p.poll(); const wait = [p.at(), p.label()], txt = p.w.run("trScopeAbsent()"), btn = p.w.run("trAcctHeadBtns")(p.rep(), p.w.run("trScopeAcct(trReport())"));
      p.w.adv(4 * 60000); await p.poll(); const four = p.at(); p.rep().trade_accounts.push({ id: NEW, name: "KuCoin", bound: true, halt: {}, alive: true, heartbeat_at: T0 / 1000, account: { ok: true } }); p.rep().reported_at = p.w.now() / 1000; await p.poll();
      const came = [p.at(), p.label(), p.w.run("trScopeAbsent()")];
      const q = page(env); await q.poll(); q.pick(A2); q.add(NEW); q.rep().reported_at = q.w.now() / 1000; await q.poll(); q.w.adv(5 * 60000 + 1000); q.rep().reported_at = q.w.now() / 1000; await q.poll();
      ok(env + ":看著別的帳戶時新增 → 兩頁都是新帳戶;回報還沒列出先留著、沒有鈕、不拿整台的句子講它;列出來就照它;5 分鐘還沒出現才回全部帳戶",
        J(wait) === J([[NEW, NEW], [NEW, "new"]]) && !!txt && txt.tail === "macct.adding" && !txt.lead && btn.act === "none" && btn.exit === null && J(four) === J([NEW, NEW]) && J(came) === J([[NEW, NEW], [NEW, ""], null]) && J(q.at()) === J([null, "binance"]), [wait, txt, btn, four, came, q.at()]); }
    { const d = {}, p = page(env, d); await p.poll(); p.pick(A2); p.S.view = "po"; await p.poll(); p.S.edits = { a: 9 }; p.drop(A2); await p.poll(); const gone = [p.at(), J(p.S.edits)], n = page(env, d); await n.poll();
      const h = page(env); await h.poll(); h.pick(A2); await h.poll(); const ta = h.rep().trade_accounts; delete h.rep().trade_accounts; h.rep().config.allocations = { a: { binance: 5 } }; await h.poll(); const hold = [h.at(), h.label()]; h.rep().trade_accounts = ta; await h.poll();
      ok(env + ":選的帳戶解除了 → 全部帳戶、策略組合第一個、草稿丟掉,重開也是;這一份回報沒帶清單不算解除,先留著、沒有鈕", J(gone) === J([[null, "binance"], "{}"]) && J(n.at()) === J([null, "binance"]) && J(hold) === J([[A2, A2], [A2, "list"]]) && J(h.at()) === J([A2, A2]), [gone, n.at(), hold, h.at()]); }
    { const p = page(env); await p.poll(); const amt = () => J(p.w.run("trStored()")); const whole = amt(); p.pick(A2); const scoped = amt(); p.S.view = "po"; const col = amt(); p.S.view = "tr"; p.pick(null);
      ok(env + ":換過範圍,整台的框與部位分頁讀到的金額不變;只有策略組合頁讀那一欄(程式稽核 P2-1)", whole === J({ a: 5 }) && scoped === whole && amt() === whole && col === J({ a: 5 }), [whole, scoped, col]);
      p.rep().config.allocations.a[A2] = 7; p.pick(A2); const s2 = amt(); p.S.view = "po"; ok(env + " …那一欄跟整台不同時也一樣", s2 === J({ a: 5 }) && amt() === J({ a: 7 }), [s2, amt()]); }
  }
  { const d = {}, a = page("cloud", d); await a.poll(); a.pick(A2); const b = page("cloud", d, { key: "bbbbbbbbbbbb" }); await b.poll(); const other = b.at();
    const t = page("cloud", d); t.w.st.cloud.team_host = { role: "member", owner_uid: 7 }; await t.poll(); const team = t.at(); const l = page("local", d); await l.poll();
    ok("雲端照登入的帳號與主機各記各的,這台電腦另一份", J([other, team, l.at()]) === J([[null, "binance"], [null, "binance"], [null, "binance"]]), [other, team, l.at()]);
    await a.poll(); a.w.st.cloud.epoch = 2; a.w.st.cloud.login_key = "bbbbbbbbbbbb"; await a.poll(); const sw = a.at(); a.w.st.cloud.epoch = 3; a.w.st.cloud.login_key = "aaaaaaaaaaaa"; await a.poll();
    ok("開著的時候換帳號:上一個人選的不沿用,換回來讀回他自己那一份", J(sw) === J([null, "binance"]) && J(a.at()) === J([A2, A2]), [sw, a.at()]);
    const n = page("cloud", d, { key: null }); await n.poll(); n.pick(A3); const before = Object.keys(d).length; n.w.st.cloud.login_key = "cccccccccccc"; await n.poll();
    ok("還認不出是誰時選的:先不寫,認出來那一輪才記", before === 1 && J(n.at()) === J([A3, A3]) && JSON.parse(d["tr_scope:cloud:cccccccccccc"]).auto === A3, [before, d]); }
  { const cloud = fs.readFileSync(path.join(__dirname, "..", "shell", "cloud.js"), "utf8"), f = new Function(/const loginKey = ([^\n]*);\n/.exec(cloud)[0] + "return loginKey;")();
    ok("login_key 只給雜湊的前 12 碼,其他東西(沒有雜湊時退回的憑證本身)一律不給畫面", f("0123456789abcdef0123456789abcdef") === "0123456789ab" && f("acct-" + "x".repeat(40)) === null && f(null) === null); }
  console.log(red ? "\n" + red + " FAIL" : "\nALL PASS"); process.exit(red ? 1 : 0);
})().catch((e) => { console.log("FAIL  " + (e && e.stack)); process.exit(1); });
