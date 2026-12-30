// 統一開通:收盤時段走到最後一步(runtime worker.error = MARKET_CLOSED)那一態,president.js 原文接假的 runtime 跑。
//   1. 休市句 → 〔重新確認登入〕→ 過了:自動送一次最後一步;沒過:畫那一類登入失敗(密碼錯看得到),不停在休市那句
//   2. 連按不會多登入:在途、已送出等回報、機器在跑時鈕鎖住,送出去的 probe 只有一次
//   3. 週末不出這顆鈕(PRES_WEEKEND_CONFIRM 一個常數);過了 worker.retry_at 退回一般失敗句,不自動送
//   4. 句子裡的時間 = lib/president_vault 的兩個時段常數與兩段維護時間
// 跑法:node tests/check_shell_president_closed.js
const fs = require("fs"), path = require("path"), vm = require("vm");
const ROOT = path.join(__dirname, "..");
const src = fs.readFileSync(path.join(ROOT, "shell", "renderer", "president.js"), "utf8");
let red = 0; const ok = (n, c, got) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) { red++; if (got !== undefined) console.log("      got: " + JSON.stringify(got)); } };
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to, a + 1); if (a < 0 || b < 0) throw new Error("找不到 " + from); return src.slice(a, b); };
const fn = (name) => cut(name, "\n}\n") + "\n}\n";
const app = fs.readFileSync(path.join(ROOT, "shell", "renderer", "app.js"), "utf8");
const TPE = (s) => Date.parse(s + "+08:00");
const WED = TPE("2026-12-23T14:10:00"), SUN = TPE("2026-12-27T10:00:00");
let now = WED;
class FakeDate extends Date { constructor(...a) { a.length ? super(...a) : super(now); } static now() { return now; } }

function make(weekend) {
  const sent = [];      // 真的送到主行程的步驟
  const ctx = { setTimeout, clearTimeout, Date: FakeDate, Math, console, reply: () => ({ code: "SENT" }), window: { blave: { presidentStep: async (n) => { sent.push(n); return ctx.reply(n); } } } };
  vm.createContext(ctx);
  let head = cut("const PRESIDENT = ", "let PRES = presBlank();");
  if (weekend) head = head.replace("const PRES_WEEKEND_CONFIRM = false;", "const PRES_WEEKEND_CONFIRM = true;");
  vm.runInContext([head, "let PRES = presBlank(), presTimer = null;", cut("/* ── 純邏輯", "/* ── 純邏輯到此 ── */"),
    app.slice(app.indexOf("const RP_WAIT_DELAY_MS"), app.indexOf("/* ── 鈕內等待到此 ── */")),
    `let PC = null, DOWN = false; const presPC = () => PC, presDown = () => DOWN, presShown = () => waitShown("pres"), presPend = () => (presShown() && PRES.pendStep ? { step: PRES.pendStep } : null);
     function presPaint() {} function presTrack() {} function presBurst() {}
     const t = (k) => k, capBtn = (cls, text, on, id, off) => ({ cls, text, id, on, off: !!off }), capErr = (x, calm) => ({ err: x, calm: !!calm }), capActs = (...b) => ({ acts: b.filter(Boolean) }), capFrag = (...x) => x.filter(Boolean);`,
    cut("const presErr = ", "\n"), cut("const presRowErr = ", "\n"), fn("function presBegin("), fn("async function presSettle("), fn("async function presStep("), fn("async function presStepSend("), fn("function presAdvance("), fn("function presClosedBody("),
    `this.S = () => PRES; this.setPC = (x) => { PC = x; }; this.setDown = (x) => { DOWN = x; };
     this.view = () => presView(PC, Object.assign({}, PRES, { pend: presPend() }), { win: true, now: Date.now() });
     this.poll = () => { let v = this.view(); presAdvance(v, PC); return this.view(); };
     this.body = () => presClosedBody(presShown() || presDown() || !!(PC && PC.busy));
     PRES.phase = "flow";`].join("\n"), ctx);
  ctx.sent = sent; ctx.btn = (id) => ctx.body().find((x) => x.acts).acts.find((b) => b.id === id);
  return ctx;
}
const sec = () => now / 1000;
const base = (o) => Object.assign({ v: 1, updated_at: sec(), busy: null, env: "live", setup: { status: "ok" }, cert: { status: "ok" },
  probe: { status: "ok", state: "ok", env: "live", at: sec() - 400000 }, worker: { status: "failed", error: "MARKET_CLOSED", at: sec() - 5, retry_at: TPE("2026-12-23T14:45:00") / 1000 } }, o || {});
const tick = (ms) => new Promise((r) => setTimeout(r, ms || 0));

(async () => {
  // 1 + 2:密碼錯
  let c = make(); c.setPC(base());
  ok("MARKET_CLOSED → 休市那一態,平靜句、〔重新確認登入〕是實心主鈕在前、〔再試一次〕描邊在後", c.view() === "d-finish-closed" && c.body()[0].err === "pres.s.closed" && c.body()[0].calm === true
    && c.body().find((x) => x.acts).acts.map((b) => b.id + ":" + b.cls).join() === "pres-reconfirm:btn-fill,pres-retry:btn-out", c.body());
  c.S().startSent = true;   // 這次開框已經自動送過最後一步(所以才會在這裡)
  ok("輪詢不會自己再送什麼(不自動登入、不自動重啟)", c.poll() === "d-finish-closed" && c.poll() === "d-finish-closed" && c.sent.length === 0, c.sent);
  const press = c.btn("pres-reconfirm").on;
  press(); press(); press();
  await tick(20);
  ok("連點三下:只送出一次 probe", c.sent.join() === "probe", c.sent);
  ok("送出去、回報還沒動:畫面已經離開休市句(登入中)", c.view() === "d-probe", c.view());
  now += 2000; c.setPC(base({ busy: "president_local:probe", updated_at: sec(), worker: { status: "failed", error: "MARKET_CLOSED", at: sec() - 60, retry_at: TPE("2026-12-23T14:45:00") / 1000 }, probe: { status: "running", env: "live", at: sec() } }));
  ok("機器登入中:登入中那一列,休市態的兩顆鈕都鎖住", c.poll() === "d-probe" && c.btn("pres-reconfirm").off && c.btn("pres-retry").off);
  const doneAt = sec() + 5; now += 6000;
  for (const [st, v] of Object.entries({ password: "d-PASSWORD", unknown: "d-UNKNOWN", cert: "d-CERT", cert_mismatch: "d-CERT_MISMATCH", timeout: "d-TIMEOUT", maintenance: "d-MAINTENANCE", no_credentials: "d-NOCREDS" })) {
    c.setPC(base({ worker: { status: "failed", error: "MARKET_CLOSED", at: doneAt - 60, retry_at: TPE("2026-12-23T14:45:00") / 1000 }, probe: { status: "failed", state: st, env: "live", at: doneAt } }));
    ok(`確認登入沒過(${st})→ ${v},不是休市那句`, c.poll() === v, c.view());
  }
  ok("沒過之後不自動再登入、也不送最後一步", c.sent.join() === "probe", c.sent);
  // 改好密碼再確認 → 過了
  c.setPC(base({ worker: { status: "failed", error: "MARKET_CLOSED", at: doneAt - 60, retry_at: TPE("2026-12-23T14:45:00") / 1000 }, probe: { status: "ok", state: "ok", env: "live", at: doneAt + 60 } }));
  now += 90000; c.poll(); await tick(20);
  ok("確認登入過了 → 自動送一次最後一步(先前自動送過的那次不算),畫面在最後一步", c.sent.join() === "probe,start" && c.view() === "d-finish", [c.sent, c.view()]);
  c.poll(); c.poll(); await tick(20);
  ok("…只送一次", c.sent.join() === "probe,start", c.sent);
  now += 5000; c.setPC(base({ worker: { status: "failed", error: "MARKET_CLOSED", at: sec(), retry_at: TPE("2026-12-24T08:30:00") / 1000 }, probe: { status: "ok", state: "ok", env: "live", at: doneAt + 60 } }));
  c.poll(); c.poll(); await tick(20);
  // 走不太到:過了的確認登入就是下一次啟動的第一份讀數(tests/check_president_login_drop.py「MARKET_CLOSED → 「確認登入」 passed」);除非登入之後又跨過一次收盤才按
  ok("最後一步又回休市 → 回到休市那句,不會自己繞圈重送", c.view() === "d-finish-closed" && c.sent.join() === "probe,start", c.sent);

  // 沒送出去、常駐程式不在
  c = make(); now = WED; c.setPC(base()); c.reply = () => ({ code: "FAILED" });
  c.btn("pres-reconfirm").on(); await tick(20);
  ok("沒送出去:休市那句還在、同一列講沒有開始", c.view() === "d-finish-closed" && c.body().some((x) => x.err === "pres.err.generic"), c.body());
  c.reply = () => ({ code: "BUSY" }); c.btn("pres-reconfirm").on(); await tick(20);
  ok("runtime 回 BUSY:不當成登入失敗", c.view() === "d-finish-closed" && c.S().msg && c.S().msg.code === "BUSY");
  c.setDown(true); const n0 = c.sent.length; c.btn("pres-reconfirm").on(); await tick(5);
  ok("常駐程式不在:鈕鎖住、按了不送", c.btn("pres-reconfirm").off && c.sent.length === n0);
  c = make(); c.setPC(base({ probe: { status: "failed", error: "INTERRUPTED", env: "live", at: sec() } }));
  ok("確認登入中斷(沒有結果)→ 留在休市那句,還能再按", c.view() === "d-finish-closed" && !c.btn("pres-reconfirm").off, c.view());

  c = make(); c.setPC(base({ probe: { status: "failed", error: "INTERRUPTED", state: "interrupted", cut_at: sec() - 9, env: "live", at: sec() } }));
  ok("確認登入時 Blave 被關掉、重開 → 一樣留在休市那句", c.view() === "d-finish-closed" && !c.btn("pres-reconfirm").off, c.view());

  // 3 週末與到點
  for (const [s, want] of [["2026-12-25T14:10:00", true], ["2026-12-26T05:20:00", false], ["2026-12-26T12:00:00", false], ["2026-12-27T23:59:00", false], ["2026-12-28T00:30:00", false], ["2026-12-28T08:29:00", false], ["2026-12-28T14:10:00", true]]) {
    now = TPE(s); const w = make(); w.setPC(base({ worker: { status: "failed", error: "MARKET_CLOSED", at: sec() - 5, retry_at: sec() + 3600 } }));
    ok(`${s.slice(5, 16)} ${want ? "出" : "不出"}〔重新確認登入〕`, !!w.btn("pres-reconfirm") === want && w.body()[0].err === (want ? "pres.s.closed" : "pres.s.closedNoLogin") && !!w.btn("pres-retry"), w.body());
  }
  now = SUN; c = make(true); c.setPC(base({ worker: { status: "failed", error: "MARKET_CLOSED", at: sec() - 5, retry_at: sec() + 3600 } }));
  ok("常數打開之後週末也出這顆鈕(只改一個地方)", !!c.btn("pres-reconfirm") && c.body()[0].err === "pres.s.closed");
  now = WED; c = make(); c.S().startSent = true; c.setPC(base());
  now = TPE("2026-12-23T14:45:00");
  ok("過了 worker.retry_at → 一般失敗句(不再寫休市),不自動送最後一步", c.poll() === "d-finish-fail" && c.sent.length === 0, [c.view(), c.sent]);
  c.setPC(base({ worker: { status: "failed", error: "MARKET_CLOSED", at: sec() - 5, retry_at: null } }));
  ok("沒有 retry_at(舊 runtime)→ 照舊休市那句", c.view() === "d-finish-closed");
  ok("到點重畫:休市態用 worker.retry_at 排一次,關框收掉", /const due = view === "d-finish-closed" \? \(presSec\(pc, "worker"\)\.retry_at \|\| 0\) \* 1000 - Date\.now\(\) : 0;\n\s*PRES\.wake = due > 0 \? setTimeout\(presPaint, /.test(src)
    && /function presForget\(\) \{\n\s*clearTimeout\(PRES\.wake\);/.test(src));

  // 4 字裡的時間從 lib 的常數來
  const S = vm.runInNewContext(fs.readFileSync(path.join(ROOT, "shell", "renderer", "strings.js"), "utf8") + "\nSTRINGS");
  const vault = fs.readFileSync(path.join(ROOT, "lib", "president_vault.py"), "utf8"), worker = fs.readFileSync(path.join(ROOT, "lib", "president_worker.py"), "utf8");
  const hm = (h, m) => h.padStart(2, "0") + ":" + m.padStart(2, "0");
  const opens = ["DAY_WINDOW", "NIGHT_WINDOW"].map((k) => { const m = new RegExp("^" + k + " = \\(dtime\\((\\d+), (\\d+)\\)", "m").exec(vault); return hm(m[1], m[2]); });
  const maint = [...worker.slice(worker.indexOf("MAINTENANCE = ("), worker.indexOf("CLOSES = ")).matchAll(/dtime\((\d+), (\d+)\), dtime\((\d+), (\d+)\)/g)].map((m) => hm(m[1], m[2]) + "–" + hm(m[3], m[4]));
  for (const l of ["zh", "en"]) {
    ok(`${l} 休市兩句都有兩個開盤前登入時間(${opens.join("、")})`, opens.length === 2 && ["pres.s.closed", "pres.s.closedNoLogin"].every((k) => opens.every((x) => S[l][k].includes(x))), S[l]["pres.s.closed"]);
    ok(`${l} 維護句有兩段時間(${maint.join("、")})`, maint.length === 2 && maint.every((x) => S[l]["pres.err.maint"].includes(x)), S[l]["pres.err.maint"]);
    ok(`${l} 句中引用的鈕名 = 鈕上的字`, S[l]["pres.s.closed"].includes(S[l]["pres.reconfirm"]) && S[l]["pres.s.closed"].includes(S[l]["pres.retry"]) && S[l]["pres.s.closedNoLogin"].includes(S[l]["pres.retry"])
      && !S[l]["pres.s.closedNoLogin"].includes(S[l]["pres.reconfirm"]) && S[l]["pres.err.maint"].includes(S[l]["pres.err.confirm"]));
  }
  console.log(red ? `\nFAILED ${red}` : "\nall ok"); process.exit(red ? 1 : 0);
})();
