// 收集腳本當天自動重試,外殼那一半(紅點、「下次」、ud_sc_run):真的 shell/collect.js,假時鐘、假檔案。lib 與 runtime 那半在 check_collect_retry.py。
// 跑法:node tests/check_shell_collect_retry.js
const fs = require("fs"), os = require("os"), path = require("path"), tree = path.join(__dirname, "..");
const C = require(path.join(tree, "shell/collect.js")), U = require(path.join(tree, "shell/userdata.js"));
const T = (s) => Date.parse("2026-" + s + "+08:00"), sec = (s) => T(s) / 1000;
let bad = 0, n = 0; const ok = (name, v, got) => { n++; if (v !== true) bad++; console.log((v === true ? "ok   " : "FAIL ") + name + (v === true ? "" : "   → " + JSON.stringify(got))); };
const ws = fs.mkdtempSync(path.join(process.env.SCRATCHPAD || os.tmpdir(), "retryjs-")), ID = "ud_aaaaaaaa", dir = path.join(ws, "userdata", ID); fs.mkdirSync(dir, { recursive: true });
let NOW = T("12-29T15:10");
const col = C.createCollect({ ws, now: () => NOW, python: () => "python3", env: {} });
const job = (o) => fs.writeFileSync(path.join(dir, "job.json"), JSON.stringify({ v: 1, enabled: true, schedule: { cron: "0 15 * * 1-5", human: "x", tz: "Asia/Taipei" }, domains: ["x.example.com"], keys: {}, script_sha256: "0".repeat(64), what: "x", ...o }));
const R = (st, at, o) => ({ started_at: sec(at), finished_at: sec(at) + 4, trigger: "sched", status: st, rows: 0, added: 0, revised: 0, dropped: 0, err: "", ...o });
const put = (...rs) => fs.writeFileSync(path.join(dir, "runs.jsonl"), rs.map((r) => JSON.stringify(r) + "\n").join(""));
const st = (stale) => col.status(ID, !!stale), S = () => { const s = st(); return s.state + (s.why ? "/" + s.why : ""); };
const hm = (ms) => new Date(ms + 8 * 36e5).toISOString().slice(5, 16);
job();
const y = R("ok", "12-28T15:00"), wait = { slot: sec("12-29T15:00"), tries: 0, why: "late", next_at: sec("12-29T15:18") };
put(y, R("empty", "12-29T15:00", wait));
ok("空的、還會再試：不紅、「下次」是 15:18、那一格還不畫點", S() === "ok" && hm(st().next) === "12-29T15:18" && st().recent.join() === "ok", st());
put(y, R("ok", "12-29T15:00", wait)); ok("抓到舊的、還會再試：不紅、「下次」是 15:18", S() === "ok" && hm(st().next) === "12-29T15:18", st());
NOW = T("12-29T22:00"); put(y, R("empty", "12-29T21:00"));
ok("今天放棄、只空一格：不紅，「下次」回到明天那格", S() === "ok" && hm(st().next) === "12-30T15:00", st());
put(y, R("empty", "12-28T15:00"), R("empty", "12-29T21:00")); ok("連續兩格空的：紅", S() === "fail/empty", S());
put(y, R("empty", "12-29T15:00"), R("empty", "12-29T15:05", { trigger: "now" }), R("empty", "12-29T15:06", { trigger: "now" })); ok("自己按的抓空不算一格", S() === "ok", S());
put(R("empty", "12-28T15:00"), R("empty", "12-29T15:00"), R("empty", "12-29T15:05", { trigger: "now" })); ok("已經兩格空、再自己按又空：還是紅", S() === "fail/empty", S());
put(R("empty", "12-28T15:00"), R("empty", "12-29T15:00"), R("ok", "12-29T15:05", { trigger: "now" })); ok("自己按抓到了：紅點馬上消失", S() === "ok", S());
put(R("failed", "12-25T15:00"), R("empty", "12-28T15:00"), R("failed", "12-29T15:00")); ok("失敗與空的混著連續三格：紅（不讓兩種交錯就永遠不紅）", S() === "fail/fail", S());
put(R("ok", "12-25T15:00"), R("failed", "12-28T15:00"), R("failed", "12-29T16:05")); ok("每個交易日：連兩格失敗就紅", S() === "fail/fail" && st().once === undefined, st());
put(y, R("failed", "12-29T16:05")); ok("每個交易日：失敗一格不紅", S() === "ok", S());
put(R("failed", "12-24T15:00"), R("failed", "12-25T15:00"), R("failed", "12-28T15:00"), R("failed", "12-29T21:58", { next_at: sec("12-29T22:03") })); ok("前三格都失敗、今天還在試：還是紅", S() === "fail/fail", S());
put(R("ok", "12-25T15:00"), R("failed", "12-28T15:00"), R("failed", "12-29T21:58", { next_at: sec("12-29T22:03") })); ok("第二格失敗但今天還會再試：先不紅", S() === "ok", S());
put(y, R("blocked", "12-29T15:00", { err: "x.example.com" })); ok("連沒確認的網域：照舊一次就紅", S() === "fail/blocked", S());
NOW = T("12-29T15:10");
for (const [k, v] of [["明天", sec("12-30T03:00")], ["很久以後", 9999999999], ["過去", sec("12-29T15:05")], ["亂碼", "x"], ["負的", -5]]) { put(y, R("empty", "12-29T15:00"), R("ok", "12-29T15:01", { next_at: v })); ok(`「下次」不信檔案寫的${k}`, hm(st().next) === "12-30T15:00", st()); }
job({ enabled: false }); put(y, R("ok", "12-29T15:00", wait)); ok("暫停：不顯示下次", st().next === null && S() === "paused", st()); job();
ok("過期照舊蓋過等待", (put(y, R("ok", "12-29T15:00", wait)), st(true).state === "stale"), st(true));
/* 埋點：一格送一筆，送的是最後的結果 */
const cur = path.join(ws, "cur.json"); fs.writeFileSync(cur, JSON.stringify({ [ID]: sec("12-28T15:00") }));
put(y, R("empty", "12-29T15:00", wait)); const e1 = col.runEvents(cur); NOW = T("12-29T15:20"); put(y, R("ok", "12-29T15:18", { slot: wait.slot, tries: 1 })); const e2 = col.runEvents(cur), e3 = col.runEvents(cur);
ok("埋點：等的時候不送，抓到後送一筆 ok／retry，不重送", JSON.stringify([e1, e2, e3]) === '[[],[{"st":"ok","t":"retry"}],[]]', [e1, e2, e3]);
fs.writeFileSync(cur, JSON.stringify({ [ID]: sec("12-28T15:00") }));
const E = R("empty", "12-28T15:00"), M = R("failed", "12-29T15:12", { trigger: "now" });
NOW = T("12-29T15:18:30"); put(E, R("empty", "12-29T15:00", wait)); ok("時間到了、重試還沒寫回來：不閃紅，「下次」不寫過去的時間", S() === "ok" && hm(st().next) === "12-30T15:00" && col.runEvents(cur).length === 0, st());
NOW = T("12-29T15:23:30"); ok("過了 5 分鐘還沒寫回來：算定案，紅", S() === "fail/empty", S());
fs.writeFileSync(cur, JSON.stringify({ [ID]: sec("12-28T15:00") })); NOW = T("12-29T15:15"); put(E, R("empty", "12-29T15:00", wait), M); const f1 = col.runEvents(cur); NOW = T("12-29T15:20"); put(E, M, R("ok", "12-29T15:18", { slot: wait.slot, tries: 1 })); const f2 = col.runEvents(cur);
fs.writeFileSync(cur, JSON.stringify({ [ID]: sec("12-28T15:00") })); NOW = T("12-29T15:15"); put(E, R("ok", "12-29T15:00", wait), M); col.runEvents(cur); NOW = T("12-29T15:40"); put(E, R("ok", "12-29T15:00", { slot: wait.slot, tries: 1 }), M); const f3 = col.runEvents(cur);
ok("埋點：等的時候自己按過一次，兩筆都送、各一次", JSON.stringify([f1, f2, f3]) === '[[],[{"st":"failed","t":"now"},{"st":"ok","t":"retry"}],[{"st":"ok","t":"retry"},{"st":"failed","t":"now"}]]', [f1, f2, f3]);
/* 埋點:睡過、關過、放棄 */
const reset = () => fs.writeFileSync(cur, JSON.stringify({ [ID]: sec("12-28T15:00") }));
reset(); NOW = T("12-29T15:10"); put(y, R("empty", "12-29T15:00", wait)); const g = [col.runEvents(cur)]; NOW = T("12-29T17:30"); g.push(col.runEvents(cur)); put(y, R("ok", "12-29T17:31", { slot: wait.slot, tries: 1 })); NOW = T("12-29T17:32"); g.push(col.runEvents(cur), col.runEvents(cur));
ok("埋點：等的時候闔上筆電、兩小時後才打開，也只送一次", JSON.stringify(g) === '[[],[],[{"st":"ok","t":"retry"}],[]]', g);
reset(); NOW = T("12-29T15:10"); put(y, R("empty", "12-29T15:00", wait)); const h = [col.runEvents(cur)]; NOW = T("12-30T08:00"); h.push(col.runEvents(cur), col.runEvents(cur));
ok("埋點：關掉到隔天才開，那一格照送一次", JSON.stringify(h) === '[[],[{"st":"empty","t":"sched"}],[]]', h);
reset(); NOW = T("12-29T22:00"); put(y, R("ok", "12-29T21:45", { slot: wait.slot, tries: 7, why: "late" })); const v = col.runEvents(cur);
ok("埋點：試過還是沒有的送 giveup（抓到的是舊資料，狀態仍是 ok）", JSON.stringify(v) === '[{"st":"ok","t":"giveup"}]', v);
reset(); put(y, R("ok", "12-29T21:45", { slot: wait.slot, tries: 0 })); const w = col.runEvents(cur); ok("埋點：準時抓到的照舊送 sched", JSON.stringify(w) === '[{"st":"ok","t":"sched"}]', w);
NOW = T("12-29T15:10");
for (const [k, o, want] of [["暫停又繼續", {}, "12-30T15:00"], ["改成 16:00", { schedule: { cron: "0 16 * * 1-5", human: "x", tz: "Asia/Taipei" } }, "12-29T16:00"]]) { job({ ...o, updated_at: "2026-12-29T15:05:00+08:00" }); put(y, R("ok", "12-29T15:00", wait)); ok(`等的時候${k}：「下次」是真的會跑的時間`, hm(st().next) === want, hm(st().next)); }
job({ updated_at: "2026-12-29T15:00:02+08:00" }); put(y, R("ok", "12-29T15:00", wait)); ok("正在跑的時候重新確認：「下次」是真的會跑的時間", hm(st().next) === "12-30T15:00", hm(st().next));
job({ updated_at: "2026-12-29T14:00:00+08:00" }); ok("等之前就設定好的：「下次」照樣是 15:18", hm(st().next) === "12-29T15:18", hm(st().next));
job({ schedule: { cron: "0 15,16 * * 1-5", human: "x", tz: "Asia/Taipei" } }); put(y, R("ok", "12-29T15:00", { ...wait, next_at: sec("12-29T16:30") })); ok("「下次」晚於下一格的不信", hm(st().next) === "12-29T16:00", hm(st().next));
job(); put(y, R("ok", "12-29T16:00", wait)); ok("紀錄時間在未來的不信", hm(st().next) === "12-30T15:00", hm(st().next));
NOW = T("12-29T22:00");
for (const [k, cron, at, red] of [["每月一次的，空一次就紅", "0 15 29 * *", "12-29T15:00", true], ["每週一次的，空一次不紅", "0 15 * * 2", "12-29T15:00", false], ["排每月 25 到 29 號的，前幾天空不紅", "0 15 25-29 * *", "12-28T15:00", false], ["排每月 25 到 29 號的，最後一天還空就紅", "0 15 25-29 * *", "12-29T15:00", true]]) { job({ schedule: { cron, human: "x", tz: "Asia/Taipei" } }); put(R("ok", "11-29T15:00"), R("empty", at)); ok(k, (S() === "fail/empty") === red, S()); }
job({ schedule: { cron: "0 15 29 * *", human: "x", tz: "Asia/Taipei" } }); NOW = T("12-28T10:00"); put(R("ok", "10-29T15:00"), R("empty", "11-29T15:00")); ok("每月一次的，快到下一格時紅點不會自己消失", S() === "fail/empty", S());
job(); NOW = T("12-29T15:10"); put(R("empty", "12-28T15:00"), R("empty", "12-29T15:00", { ...wait, shut: true })); ok("休市那天抓空、還會再試：不紅、不畫點，「下次」照樣是 15:18", S() === "ok" && hm(st().next) === "12-29T15:18" && st().recent.join() === "bad", st());
NOW = T("12-29T22:00"); reset(); const sh = R("empty", "12-29T15:00", { slot: wait.slot, tries: 0, shut: true }); put(R("empty", "12-28T15:00"), sh); const u = [col.runEvents(cur)];
ok("休市那天抓空：不湊成兩格、不畫點、不送埋點", S() === "ok" && st().recent.join() === "bad" && JSON.stringify(u) === "[[]]", [st(), u]);
put(R("ok", "12-25T15:00"), R("failed", "12-28T15:00"), sh); ok("前一格失敗、休市那天空：不湊成兩格", S() === "ok", S());
put(R("failed", "12-25T15:00"), R("failed", "12-28T15:00"), R("failed", "12-29T15:00", { shut: true })); reset(); u.push(col.runEvents(cur)); ok("休市那天連不上：照算一格、照送埋點", S() === "fail/fail" && JSON.stringify(u[1]) === '[{"st":"failed","t":"sched"}]', [S(), u]);
put(R("empty", "12-28T15:00"), R("empty", "12-29T15:00", { shut: "x" })); ok("休市的記號不是 true 就不算數", S() === "fail/empty", S());
NOW = T("12-29T22:00"); put(y, R("empty", "12-29T15:00")); ok("空一次＋資料過期：顯示過期", st(true).state === "stale", st(true));
/* 失敗幾格才紅：看排定的時間隔多久 */
const at = (cron, o) => job({ schedule: { cron, human: "x", tz: "Asia/Taipei" }, ...o }), F = (t, o) => R("failed", t, o), once = () => st().once === true;
at("0 15 * * 2"); put(R("ok", "12-22T15:00"), F("12-29T15:00")); ok("每週一次：失敗一格就紅，句子是只一次的那句", S() === "fail/fail" && once(), st());
put(R("ok", "12-15T15:00"), F("12-22T15:00"), F("12-29T15:00")); ok("每週一次：連兩格失敗，句子是連續的那句", S() === "fail/fail" && !once(), st());
put(R("ok", "12-22T15:00"), F("12-29T21:58", { next_at: sec("12-29T22:03") })); ok("每週一次：失敗但今天還會再試，先不紅", S() === "ok", S());
put(R("ok", "12-22T15:00"), F("12-29T15:00"), R("ok", "12-29T21:00", { trigger: "now" })); ok("每週一次：自己按抓到了，紅點馬上消失", S() === "ok", S());
put(R("ok", "12-22T15:00"), F("12-29T21:00", { trigger: "now" })); ok("每週一次：只有自己按的失敗，不紅", S() === "ok", S());
put(R("ok", "12-15T15:00"), F("12-22T15:00"), R("empty", "12-29T15:00")); ok("每週一次：失敗後面接著空，照同一套，紅", S() === "fail/fail", S());
put(F("12-29T21:00", { trigger: "first" })); ok("每週一次：剛啟用那一次就失敗，紅", S() === "fail/fail" && once(), st());
put(R("ok", "12-22T15:00"), R("empty", "12-29T15:00")); ok("每週一次：只空一格不紅", S() === "ok", S());
job({ schedule: { cron: "0 15 * * 2", human: "x", tz: "Asia/Taipei" }, updated_at: "2026-12-30T09:00:00+08:00" }); NOW = T("12-30T10:00");
put(R("ok", "12-22T15:00"), F("12-30T08:00", { slot: sec("12-29T15:00") })); ok("每週一次：睡過午夜才補跑、失敗，暫停又繼續後還是紅", S() === "fail/fail" && once(), st()); NOW = T("12-29T22:00");
at("0 15 29 * *"); put(R("ok", "11-29T15:00"), F("12-29T15:00")); ok("每月一次：失敗一格就紅", S() === "fail/fail" && once(), st());
at("0 15 25-29 * *"); put(R("ok", "12-27T15:00"), F("12-28T15:00")); ok("排每月 25 到 29 號：中間失敗一格不紅", S() === "ok", S());
put(R("ok", "12-28T15:00"), F("12-29T15:00")); ok("排每月 25 到 29 號：最後一天失敗就紅（下一格在下個月）", S() === "fail/fail", S());
at("0 * * * *"); put(R("ok", "12-29T19:00"), F("12-29T20:00"), F("12-29T21:00")); ok("每小時：兩次不紅", S() === "ok", S());
put(R("ok", "12-29T18:00"), F("12-29T19:00"), F("12-29T20:00"), F("12-29T21:00")); ok("每小時：同一天三次就紅，句子是連續的那句", S() === "fail/fail" && !once(), st());
put(R("ok", "12-28T22:00"), F("12-28T23:00"), F("12-29T00:00")); ok("每小時：跨過午夜的兩次不算兩格", S() === "ok", S());
at("0 9,15 * * *"); put(R("ok", "12-28T09:00"), F("12-28T15:00"), F("12-29T09:00")); ok("一天兩次：照舊三次，兩次不紅", S() === "ok", S());
at("0 8,10 * * *"); put(R("ok", "12-27T10:00"), F("12-28T10:00"), F("12-29T10:00")); ok("一天兩次（8 點、10 點）：8 點都沒開機，10 點連兩天失敗，還是照三次算", S() === "ok", S());
at("0 9-17 * * 1-5"); NOW = T("12-25T22:00"); put(R("ok", "12-25T14:00"), F("12-25T15:00"), F("12-25T16:00"), F("12-25T17:00")); ok("只在上班時間每小時跑：週五最後三次失敗就紅，不等下週", S() === "fail/fail", S());
put(R("ok", "12-25T16:00"), F("12-25T17:00")); ok("只在上班時間每小時跑：週五最後一次失敗，不因為隔了週末就紅", S() === "ok", S());
job(); NOW = T("12-28T22:00"); put(R("ok", "12-24T15:00"), F("12-25T15:00")); ok("每個交易日：週五失敗一格，隔了週末還是一格，不紅", S() === "ok", S());
put(R("ok", "12-24T15:00"), F("12-25T15:00"), F("12-28T15:00")); ok("每個交易日：週五、週一連兩格就紅", S() === "fail/fail", S());
NOW = T("12-29T22:00"); put(R("ok", "12-15T15:00"), F("12-29T15:00")); ok("每個交易日：電腦兩週沒開、回來失敗一格，不紅", S() === "ok", S());
put(y, F("12-29T10:00", { trigger: "catchup" }), F("12-29T15:00")); ok("同一天的補抓和排定各失敗一次：算一格，不紅", S() === "ok", S());
put(y, F("12-29T15:00"), F("12-29T15:05", { trigger: "now" }), F("12-29T15:06", { trigger: "now" })); ok("排定失敗一次、自己再按失敗兩次：不紅", S() === "ok", S());
put(y, F("12-29T10:00", { trigger: "first" }), F("12-29T11:00", { trigger: "first" }), F("12-29T15:00")); ok("同一天三次（啟用、重新確認、排定）都失敗：還是一格，不紅", S() === "ok", S());
put(y, F("12-29T10:00", { trigger: "catchup", slot: sec("12-28T15:00") }), F("12-29T15:00", { slot: sec("12-29T15:00") })); ok("補抓的紀錄寫著是昨天那格：跟同一天的排定還是算一格，不紅", S() === "ok", S());
put(y, F("12-29T10:00", { slot: sec("12-28T15:00") }), F("12-29T15:00", { slot: sec("12-29T15:00") })); ok("闔著過夜、醒來才跑的，跟同一天的排定算一格，不紅", S() === "ok", S());
job({ schedule: { cron: "50 23 * * *", human: "x", tz: "Asia/Taipei" } }); put(R("ok", "12-27T23:50"), F("12-29T00:05", { slot: sec("12-28T23:50") }), F("12-29T23:51", { slot: sec("12-29T23:50") })); NOW = T("12-29T23:58"); ok("23:50 的拖到隔天 00:05 才跑：算前一天那格，跟隔天那次連兩格，紅", S() === "fail/fail", S());
put(R("ok", "12-28T23:50"), F("12-29T00:10", { trigger: "catchup", slot: sec("12-28T23:50") }), F("12-29T23:51", { slot: sec("12-29T23:50") })); ok("23:50 沒開著、隔天 00:10 才補抓：跟當天的排定算一格，不紅", S() === "ok", S()); job(); NOW = T("12-29T22:00");
put(F("12-28T15:00"), R("ok", "12-29T10:00", { trigger: "catchup" }), F("12-29T15:00")); ok("中間抓到過：重新起算", S() === "ok", S());
put(R("ok", "12-25T15:00"), F("12-28T15:00"), R("empty", "12-29T15:00")); ok("失敗接著空：連兩格，紅", S() === "fail/fail", S());
put(F("12-29T21:00", { trigger: "first" })); ok("每個交易日：剛啟用只有一格，不紅", S() === "ok", S());
/* 改時間那一刻：照舊時間跑的那幾次 */
const upd = { updated_at: "2026-12-29T21:30:00+08:00" };
at("0 15 * * 2", upd); put(R("ok", "12-29T20:00"), F("12-29T21:00")); ok("每小時改成每週：舊的失敗一次不會突然紅", S() === "ok", S());
put(R("ok", "12-29T18:00"), F("12-29T19:00"), F("12-29T20:00"), F("12-29T21:00")); ok("每小時改成每週：已經紅的還是紅", S() === "fail/fail", S());
put(R("ok", "12-22T15:00"), F("12-29T16:05", { slot: sec("12-29T15:00"), tries: 3 })); ok("每週一次：失敗後暫停又繼續，還是紅", S() === "fail/fail", S());
at("0 * * * *", upd); put(R("ok", "12-22T15:00"), F("12-29T15:00")); ok("每週改成每小時：照新的算，等下一小時", S() === "ok", S());
/* 台北沒有夏令時間：這台電腦在有夏令時間的地方，格子的間隔也不變 */
{ const tz = process.env.TZ; process.env.TZ = "America/New_York"; NOW = T("11-02T22:00"); at("0 13 * * *"); put(R("ok", "10-31T13:00"), F("11-01T13:00"));
  const one = S(); put(R("ok", "10-31T13:00"), F("11-01T13:00"), F("11-02T13:00")); const two = S(); at("0 13 * * 1"); put(R("ok", "10-26T13:00"), F("11-02T13:00")); ok("電腦在換夏令時間的地方：每天的兩格、每週的一格照樣", one === "ok" && two === "fail/fail" && S() === "fail/fail", [one, two, S()]);
  if (tz === undefined) delete process.env.TZ; else process.env.TZ = tz; }
job(); NOW = T("12-29T22:00");
/* 用到資料的地方：舊資料句、自動下單頁那句，都看同一個狀態 */
const L = { latest: { date: "2026-12-28" } };
put(y, R("empty", "12-29T15:00")); ok("策略用到時那句「用的是舊資料」：空一格不出、兩格才出", U.isOld({ ...L, stale: false, sc: st() }) === false && (put(R("empty", "12-28T15:00"), R("empty", "12-29T15:00")), U.isOld({ ...L, stale: false, sc: st() }) === true), S());
fs.rmSync(ws, { recursive: true, force: true }); console.log(`\n${n - bad}/${n}`); process.exit(bad ? 1 : 0);
