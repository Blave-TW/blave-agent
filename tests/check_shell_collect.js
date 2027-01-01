// 收集腳本(接資料批 2a)外殼那一半:shell/collect.js + shell/userdata.js 的 tdays／腳本狀態／送上雲端的判準。
// spec .claude/output/specs/data-sources-scripts-2026-12-03.md 驗收 B1(外殼記住雜湊)、B6、B8(下次)、B11(要先答發布延遲)、
// B13(出事判定、tdays、認不得的 freq)、B14(送上雲端的掃描)、B17(ud_sc_run 游標)。不開 Electron、不起 python(spawn 換成假的)。
// 跑法:node tests/check_shell_collect.js
const fs = require("fs"), path = require("path"), os = require("os"), { EventEmitter } = require("events");
const C = require("../shell/collect.js"), U = require("../shell/userdata.js");
let red = 0; const ok = (n, c) => { console.log((c ? "PASS  " : "FAIL  ") + n); if (!c) red++; };
const WS = fs.mkdtempSync(path.join(os.tmpdir(), "shell-collect-"));
const TPE = (s) => Date.parse(s + "+08:00");

// ── cron(台北牆上時間)──
ok("B8 下次:週四 14:00 → 當天 15:00(0 15 * * 1-5)", C.cronNext("0 15 * * 1-5", TPE("2026-12-03T14:00:00")) === TPE("2026-12-03T15:00:00"));
ok("B8 下次:週五 16:00 → 下週一 15:00", C.cronNext("0 15 * * 1-5", TPE("2026-12-04T16:00:00")) === TPE("2026-12-07T15:00:00"));
ok("每小時 5 分:14:05 整 → 15:05", C.cronNext("5 * * * *", TPE("2026-12-03T14:05:00")) === TPE("2026-12-03T15:05:00"));
ok("B6:分鐘欄 */5 或清單 → 不認(最密每小時)", C.parseCron("*/5 * * * *") === null && C.parseCron("0,30 * * * *") === null && C.parseCron("0 15 * * 1-5; rm") === null);
ok("設定卡選項 → cron:每天／每個交易日／每小時／每週", C.presetCron({ kind: "daily", hh: 9, mm: 30 }) === "30 9 * * *" && C.presetCron({ kind: "tdays", hh: 15, mm: 0 }) === "0 15 * * 1-5"
  && C.presetCron({ kind: "hourly" }) === "0 * * * *" && C.presetCron({ kind: "weekly", hh: 8, mm: 0, dow: 1 }) === "0 8 * * 1"
  && C.presetCron({ kind: "daily", hh: 24, mm: 0 }) === null && C.presetCron({ kind: "x" }) === null);

// ── B13 出事判定 ──
const R = (...sts) => sts.map((s, i) => ({ status: s, started_at: i, err: s === "blocked" ? "evil.example.com is not a confirmed domain" : "" }));
ok("B13:三次 failed → 失敗(fail)", JSON.stringify(C.scState(R("failed", "timeout", "failed"), true, false)) === '{"state":"fail","why":"fail"}');
ok("B13:只失敗兩次 → 還是正常(前面有成功的、或總共只跑過兩次)", C.scState(R("ok", "failed", "failed"), true, false).state === "ok" && C.scState(R("failed", "timeout"), true, false).state === "ok");
ok("B13:空一次不算失敗、連續兩次 → 失敗(empty)", C.scState(R("ok", "empty"), true, false).state === "ok" && C.scState(R("ok", "empty", "empty"), true, false).why === "empty");
ok("B13:一次 blocked → 失敗(blocked),拿得到網域", (() => { const s = C.scState(R("ok", "blocked"), true, false); return s.why === "blocked" && s.host === "evil.example.com"; })());
ok("B13:changed／gate 一次就失敗", C.scState(R("ok", "changed"), true, false).why === "changed" && C.scState(R("ok", "gate"), true, false).why === "gate");
ok("B13:下一次 ok → 回正常", C.scState(R("failed", "failed", "failed", "ok"), true, false).state === "ok");
ok("順序:失敗 → 過期 → 暫停 → 正常(只空一次又過期 → 過期)", C.scState(R("empty", "empty"), false, true).state === "fail" && C.scState(R("ok", "empty"), true, true).state === "stale" && C.scState(R("ok"), false, true).state === "stale" && C.scState(R("ok"), false, false).state === "paused");
// 0.1.71 缺金鑰(lib 只差金鑰時在 runs.jsonl 記 missing_keys,只有名稱;設計 data-keys-in-data-page §4.5)
const RK = (keys, st) => [{ status: "ok", started_at: 1 }, { status: st || "failed", started_at: 2, missing_keys: keys }];
ok("0.1.71:最後一次只因缺金鑰失敗 → 一次就算失敗(nokey),帶缺的名稱", JSON.stringify(C.scState(RK(["DATA_FINMIND_KEY"]), true, false)) === '{"state":"fail","why":"nokey","missing":["DATA_FINMIND_KEY"]}');
ok("0.1.71:那把現在已經有了 → 不講缺金鑰(照一般規則:只失敗一次 = 正常)", C.scState(RK(["DATA_FINMIND_KEY"]), true, false, (n) => n === "DATA_FINMIND_KEY").state === "ok");
ok("0.1.71:缺兩把、補了一把 → 只講還缺的那把", JSON.stringify(C.scState(RK(["DATA_A_KEY", "DATA_B_KEY"]), true, false, (n) => n === "DATA_A_KEY").missing) === '["DATA_B_KEY"]');
ok("0.1.71:cleanRuns 只收 DATA_ 形狀的名稱、最多 8 個;沒有就不帶", (() => { const r = C.cleanRuns('{"status":"failed","started_at":1,"missing_keys":["DATA_X_KEY","x=1",5]}\n{"status":"ok","started_at":2}\n');
  return JSON.stringify(r[0].missing_keys) === '["DATA_X_KEY"]' && r[1].missing_keys === undefined; })());
ok("runs.jsonl 壞行跳過、狀態值不在表上的不算", C.cleanRuns('{"status":"ok","started_at":1}\nnot json\n{"status":"weird","started_at":2}\n{"status":"failed","started_at":"3"}\n').length === 1);

// ── B13 兩種過期(Wei 12-03 補充):每天照日曆日 n > 1;每個交易日照台股交易日,最新一列之後的交易日超過 3 個才過期 ──
const fr = (freq, latest, today, closed) => U.freshness({ freq }, { date: latest }, today, closed);
ok("每天:昨天沒有(n = 2)就過期,週末也算", fr("daily", "2026-12-04", "2026-12-06").stale === true && fr("daily", "2026-12-05", "2026-12-06").stale === false);
ok("每個交易日:最新是週五、下週四(交易日 一二三四 = 4)才過期,週三(3 個)還不算", fr("tdays", "2026-12-04", "2026-12-09").stale === false && fr("tdays", "2026-12-04", "2026-12-10").stale === true);
ok("每個交易日:週末不算交易日(週五 → 週一早上只算 1 個)", fr("tdays", "2026-12-04", "2026-12-07").stale === false);
{ const closed = new Set(["2026-12-08", "2026-12-09"]);
  const f = fr("tdays", "2026-12-04", "2026-12-11", closed);
  ok("每個交易日:lib 寫的休市日不算交易日(週二週三休市,到週五才 3 個 → 不過期)", f.stale === false && fr("tdays", "2026-12-04", "2026-12-11").stale === true);
  const g = fr("tdays", "2026-12-04", "2026-12-14", closed);
  ok("每個交易日:缺的日子只列交易日(跳過週末與休市日)", g.stale === true && g.missing.join() === "2026-12-07,2026-12-10,2026-12-11,2026-12-14"); }
{ const days = (y, n) => { const out = []; for (let d = Date.UTC(y, 0, 1); out.length < n; d += 86400000) { const wd = new Date(d).getUTCDay(); if (wd && wd !== 6) out.push(new Date(d).toISOString().slice(0, 10)); } return out; };
  const read = (o) => () => JSON.stringify(o);
  const a = U.twClosedFrom(read({ years: [2025, 2026], closed: ["2026-12-08", "2026-12-12", "2024-12-09", "2026-02-30", 5] }));
  ok("複審 P3:休市日只認 years 範圍內、真的存在的平日(週六、範圍外、不存在的日期、非字串都丟掉)", [...a].join() === "2026-12-08");
  ok("複審 P3:任一年超過 40 個平日休市 → 整份不用(把平日全寫成休市會讓資料永遠不過期)", U.twClosedFrom(read({ years: [2026], closed: days(2026, 41) })).size === 0
    && U.twClosedFrom(read({ years: [2026], closed: days(2026, 40) })).size === 40);
  ok("讀不到／壞掉 → 空集合(只扣週末)", U.twClosedFrom(() => { throw new Error("x"); }).size === 0 && U.twClosedFrom(read("nope")).size === 0); }
ok("B13 認不得的 freq 照每天判(n = 2 過期),不會變成永遠不過期", fr("monthly", "2026-12-01", "2026-12-03").stale === true && fr(undefined, "2026-12-01", "2026-12-03").stale === true);
ok("none 照舊不過期、weekly n > 7", fr("none", "2026-01-01", "2026-12-03").stale === false && fr("weekly", "2026-11-25", "2026-12-03").stale === true);
ok("排程下拉:agent 的 cron 對到四種之一(每天／每個交易日／每小時／每週)與時間,對不到回 null",
  JSON.stringify(C.cronKind("30 15 * * 1-5")) === '{"kind":"tdays","hh":15,"mm":30,"dow":1}' && C.cronKind("0 9 * * *").kind === "daily"
  && C.cronKind("5 * * * *").kind === "hourly" && C.cronKind("0 8 * * 3").dow === 3 && C.cronKind("0 8 1 * *") === null && C.cronKind("0 8 * * 1,3") === null);

// ── 讀檔:readSet 保留原值、腳本資料帶狀態 ──
function writeSet(id, meta, rows, job, runs) {
  const d = path.join(WS, "userdata", id); fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(d, "meta.json"), JSON.stringify({ id, name: meta.name || id, fields: [{ key: "v", label: "值" }], created_at: "2026-11-01T00:00:00+08:00", tz: "Asia/Taipei", ...meta }));
  fs.writeFileSync(path.join(d, "rows.jsonl"), rows.map((r, i) => JSON.stringify({ date: r, values: { v: 1 }, known_at: r + "T16:00:00+08:00", seq: i + 1, src: "script" })).join("\n") + "\n");
  if (job) fs.writeFileSync(path.join(d, "job.json"), JSON.stringify(job));
  if (runs) fs.writeFileSync(path.join(d, "runs.jsonl"), runs.map((r) => JSON.stringify(r)).join("\n") + "\n");
}
const JOB = { v: 1, schedule: { cron: "0 15 * * 1-5", human: "每個交易日 15:00", tz: "Asia/Taipei" }, domains: ["www.taifex.com.tw"], keys: {}, enabled: true, what: "外資未平倉", script_sha256: "a".repeat(64) };
writeSet("ud_monthly1", { freq: "monthly", kind: "manual" }, ["2026-11-30"]);
writeSet("ud_script01", { freq: "tdays", kind: "script", name: "外資" }, ["2026-12-03"], JOB, [{ started_at: 1, status: "ok", trigger: "first" }, { started_at: 2, status: "blocked", err: "other.example.net is not a confirmed domain" }]);
writeSet("ud_script02", { freq: "tdays", kind: "script", name: "暫停的" }, ["2026-12-03"], { ...JOB, enabled: false }, [{ started_at: 1, status: "ok" }]);
const logs = [];
const NOW = TPE("2026-12-03T17:00:00");
const col = C.createCollect({ ws: WS, python: "/nonexistent", now: () => NOW });
const ud = U.createUserData({ ws: WS, python: "/nonexistent", collect: col, now: () => NOW, log: (m) => logs.push(m), strategies: () => [] });
const L = ud.list().sets, by = (id) => L.find((s) => s.id === id);
writeSet("ud_tdays001", { freq: "tdays", kind: "script", name: "交易日" }, ["2026-11-26"], JOB, [{ started_at: 1, status: "ok" }]);
ok("每個交易日:清單讀 lib 寫的 userdata/.tw_closed.json(11-27 起四個交易日 → 過期;把其中兩天標休市 → 不過期)", (() => {
  const a = ud.list().sets.find((s) => s.id === "ud_tdays001").stale;
  fs.writeFileSync(path.join(WS, "userdata", ".tw_closed.json"), JSON.stringify({ years: [2025, 2026], closed: ["2026-11-27", "2026-12-01"] }));
  const b = ud.list().sets.find((s) => s.id === "ud_tdays001").stale;
  fs.rmSync(path.join(WS, "userdata", "ud_tdays001"), { recursive: true }); fs.rmSync(path.join(WS, "userdata", ".tw_closed.json"));
  return a === true && b === false; })());
ok("M5:readSet 不再把認不得的 freq 換成 none(保留原值、照每天判、記一行 log)", by("ud_monthly1").freq === "monthly" && by("ud_monthly1").stale === true && logs.some((x) => x.includes("ud_monthly1")));
ok("腳本資料:list 帶 kind 與狀態(blocked 一次 → 失敗,網域拿得到)", by("ud_script01").kind === "script" && by("ud_script01").sc.state === "fail" && by("ud_script01").sc.why === "blocked" && by("ud_script01").sc.host === "other.example.net");
ok("0.1.71 scriptKeys:收集腳本 job.json 的金鑰名配資料名(資料頁金鑰區「用到它的」);沒有金鑰的不列;不是收集腳本的資料(旁邊多一份 job.json)不列", (() => {
  writeSet("ud_keyed001", { freq: "tdays", kind: "script", name: "FinMind 外資" }, ["2026-12-03"], { ...JOB, keys: { DATA_FINMIND_KEY: ["www.taifex.com.tw"] } }, [{ started_at: 1, status: "ok" }]);
  writeSet("ud_keyed003", { freq: "tdays", kind: "manual", name: "手動那份" }, ["2026-12-03"], { ...JOB, keys: { DATA_OTHER_KEY: ["www.taifex.com.tw"] } }, [{ started_at: 1, status: "ok" }]);
  const k = ud.scriptKeys(); ["ud_keyed001", "ud_keyed003"].forEach((x) => fs.rmSync(path.join(WS, "userdata", x), { recursive: true }));
  return JSON.stringify(k) === JSON.stringify([{ id: "ud_keyed001", label: "FinMind 外資", keys: ["DATA_FINMIND_KEY"] }]); })());
ok("0.1.71 status:runs.jsonl 最後一筆只差金鑰、這台還沒有 → 詳情 why nokey;keyNames 有了 → 不講", (() => {
  writeSet("ud_keyed002", { freq: "tdays", kind: "script", name: "缺金鑰" }, ["2026-12-03"], { ...JOB, keys: { DATA_FINMIND_KEY: ["www.taifex.com.tw"] } }, [{ started_at: 1, status: "ok" }, { started_at: 2, status: "failed", missing_keys: ["DATA_FINMIND_KEY"] }]);
  const a = C.createCollect({ ws: WS, python: "/x", now: () => NOW, keyNames: () => [] }).status("ud_keyed002", false);
  const b = C.createCollect({ ws: WS, python: "/x", now: () => NOW, keyNames: () => ["DATA_FINMIND_KEY"] }).status("ud_keyed002", false);
  fs.rmSync(path.join(WS, "userdata", "ud_keyed002"), { recursive: true });
  return a.why === "nokey" && a.missing.join() === "DATA_FINMIND_KEY" && a.keys[0].hosts.join() === "www.taifex.com.tw" && b.state === "ok"; })());
ok("暫停的:狀態 paused、下次 null", by("ud_script02").sc.state === "paused" && by("ud_script02").sc.next === null);
ok("B8 詳情「下次」由外殼用 cron 算(週四 17:00 → 週五 15:00)", (() => { const st = col.status("ud_script01", false); return st.next === TPE("2026-12-04T15:00:00") && st.recent.join() === "ok,bad"; })());
ok("§10.4:腳本抓不到也出舊資料句(failed 標記),手動資料照舊", (() => { const s = ud.stale(null); const a = s.find((x) => x.id === "ud_script01"); return a && a.kind === "script" && a.failed === true; })());
(async () => {
  ok("add 遇到腳本資料 → SCRIPT_DATA", (await ud.add({ id: "ud_script01", rows: [{ date: "2026-12-03", values: { v: "1" } }] })).error === "SCRIPT_DATA");

  // ── B14 送上雲端的判準 ──
  const SD = path.join(WS, "strategies"); fs.mkdirSync(SD, { recursive: true });
  const strat = (name, code) => { const d = path.join(SD, name); fs.mkdirSync(d, { recursive: true }); fs.writeFileSync(path.join(d, "strategy.py"), code); return { name, displayName: name, dir: d }; };
  const ss = [strat("a", "from lib.data import fetch_userdata\n"), strat("b", "x = lib.data.align_userdata\n"), strat("c", "import lib.userdata\n"), strat("d", "import lib.collect\n"),
    strat("e", "from lib import data, userdata\n"), strat("f", "ID = 'ud_zzzzzzzz'\n"), strat("g", "from lib.data import fetch_kline\n# userdata in a comment\n")];
  const ud2 = U.createUserData({ ws: WS, python: "/nonexistent", strategies: () => ss });
  ok("B14:fetch_userdata、align_userdata、lib.userdata、lib.collect、from lib import userdata、任何 ud_ id → 命中", ["a", "b", "c", "d", "e", "f"].every((n) => ud2.usesLocalData(n)));
  const mc = [strat("m1", "from lib.data import fetch_mc_bars\n"), strat("m2", "from lib import mc_data\n"), strat("m3", "x = 'mcdata/1.parquet'\n")], ud3 = U.createUserData({ ws: WS, python: "/nonexistent", strategies: () => mc });
  ok("0.2.9 MultiCharts 的歷史資料同樣搬不走:fetch_mc_bars、lib.mc_data、mcdata → 命中", mc.every((x) => ud3.usesLocalData(x.name)));
  ok("B14:一般策略不命中;找不到的策略不命中", !ud2.usesLocalData("g") && !ud2.usesLocalData("nope"));

  // ── B1:外殼記住自己那次試跑的雜湊與金鑰對應,畫面送不進 ──
  const calls = [];
  const fake = (respond) => (py, args, o) => {
    const ch = new EventEmitter(); ch.stdout = new EventEmitter(); ch.pid = 4242; ch.exitCode = null;
    calls.push({ args: args.slice(4), env: o.env, detached: o.detached });
    setImmediate(() => { const r = respond(args.slice(4)); if (r === "hang") return; ch.stdout.emit("data", JSON.stringify(r) + "\n"); ch.exitCode = 0; ch.emit("close", r && r.__code || 0); });
    return ch;
  };
  const PY = process.execPath;   // 只要存在就好(spawn 是假的)
  fs.mkdirSync(path.join(WS, "tmp", "collect", "cd_aaaaaaaaaaaa"), { recursive: true });
  let tryOut = { ok: true, status: "ok", script_sha256: "1".repeat(64), draft_sha256: "2".repeat(64), keys: { DATA_FOO_KEY: ["api.example.com"] }, needs_publish: false, missing_keys: [] };
  const show = { ok: true, script_sha256: "1".repeat(64), draft_sha256: "2".repeat(64), replace: null, expired: false };
  const col2 = C.createCollect({ ws: WS, python: PY, spawnFn: fake((a) => (a[0] === "show-draft" ? show : a[0] === "try" ? tryOut : a[0] === "enable" ? { ok: true, id: "ud_newnew01" } : { ok: true })) });
  ok("B1:沒試跑過就按啟用 → NEED_TRY(不呼叫 lib)", (await col2.enable("cd_aaaaaaaaaaaa", {})).error === "NEED_TRY" && !calls.length);
  process.env.BLAVE_TURN_ID = "turn_x"; process.env.DATA_FOO_KEY = "leak"; process.env.BLAVE_SCHEDULED_RUN = "1";
  const t1 = await col2.tryDraft("cd_aaaaaaaaaaaa");
  delete process.env.BLAVE_TURN_ID; delete process.env.DATA_FOO_KEY; delete process.env.BLAVE_SCHEDULED_RUN;
  ok("B1:外殼自己跑 show-draft + try,環境沒有 BLAVE_*、DATA_*(外殼自己的環境裡有也不帶)", t1.ok && calls.map((c) => c.args[0]).join() === "show-draft,try" && calls.length === 2 && calls.every((c) => !Object.keys(c.env).some((k) => (k.startsWith("BLAVE_") && k !== "BLAVE_AGENT_LOCAL") || k.startsWith("DATA_"))));
  calls.length = 0;
  const e1 = await col2.enable("cd_aaaaaaaaaaaa", { name: "外資", sha: "f".repeat(64), keys: { DATA_X_Y: ["evil.example.com"] } });
  const ea = calls[0] && calls[0].args;
  ok("B1:enable 帶的雜湊與金鑰對應是外殼記住的那份(畫面送來的 sha／keys 不理)", e1.ok && ea[0] === "enable" && ea[ea.indexOf("--expect-sha") + 1] === "1".repeat(64)
    && ea[ea.indexOf("--expect-draft-sha") + 1] === "2".repeat(64) && JSON.parse(ea[ea.indexOf("--keys") + 1]).DATA_FOO_KEY[0] === "api.example.com" && !ea.includes("evil.example.com"));
  ok("B1:用過一次就忘(同一份草稿再按 → NEED_TRY)", (await col2.enable("cd_aaaaaaaaaaaa", { name: "x" })).error === "NEED_TRY");
  // ── 併成一個框之後:失敗留在同一個框裡再按(spec data-collect-sentiment-2026-12-29 §2;設計 setup-box-copy-final §4)──
  { const SHA = "1".repeat(64), D = "cd_aaaaaaaaaaaa", id = "ud_landed01", dir = path.join(WS, "userdata", id);
    const land = (draft) => { fs.mkdirSync(dir, { recursive: true }); fs.writeFileSync(path.join(dir, "job.json"), JSON.stringify({ v: 1, enabled: true, schedule: { cron: "0 15 * * *", human: "每天 15:00" }, domains: ["api.example.com", "old.example.com"], keys: { DATA_FOO_KEY: ["api.example.com"] }, draft }));
      fs.writeFileSync(path.join(dir, "meta.json"), JSON.stringify({ id, name: "用戶取的名字", kind: "script" })); };
    const gone = () => fs.rmSync(dir, { recursive: true, force: true });
    const mk = (out, sh) => { const seq = []; return { seq, c: C.createCollect({ ws: WS, python: PY, spawnFn: fake((a) => { if (a[0] === "show-draft") return sh || show; if (a[0] === "try") return tryOut; seq.push(a); const r = out.shift(); return typeof r === "function" ? r() : r; }) }) }; };
    { const { c, seq } = mk([{ ok: false, error: "TOO_MANY" }, { ok: true, id: "ud_newnew01" }]); await c.tryDraft(D);
      const r1 = await c.enable(D, { name: "x" }), r2 = await c.enable(D, { name: "x" }), h = (a) => a[a.indexOf("--expect-sha") + 1];
      ok("第一次啟用失敗、第二次成功:不用重新試跑,兩次帶的都是外殼那次試跑的雜湊", r1.error === "TOO_MANY" && r2.ok && r2.id === "ud_newnew01" && seq.length === 2 && seq.every((a) => a[0] === "enable" && h(a) === SHA)); }
    { const { c, seq } = mk([{ ok: false, error: "DRAFT_CHANGED" }]); await c.tryDraft(D);
      const r1 = await c.enable(D, { name: "x" }), r2 = await c.enable(D, { name: "x" });
      ok("腳本又被改過(DRAFT_CHANGED):試跑紀錄忘掉,再按要重新試跑,不會拿舊的雜湊再送", r1.error === "DRAFT_CHANGED" && r2.error === "NEED_TRY" && seq.length === 1); }
    { const { c } = mk([() => { land(D); return { ok: false, error: "TIMEOUT" }; }]); await c.tryDraft(D);
      const r = await c.enable(D, { name: "x" }); gone();
      ok("沒收到成功但 job.json 記的就是這份草稿 → 當成成功,回那筆資料的 id", r.ok === true && r.id === id); }
    { const { c, seq } = mk([{ ok: false, error: "TIMEOUT" }]); await c.tryDraft(D);
      const r1 = await c.enable(D, { name: "x" }); land(D); const r2 = await c.enable(D, { name: "x" }); gone();
      ok("逾時之後才寫好:再按一次認得出已經啟用,不送第二次", r1.error === "TIMEOUT" && r2.ok && r2.id === id && seq.length === 1); }
    { const { c, seq } = mk([{ ok: false, error: "TIMEOUT" }]); await c.tryDraft(D);
      await c.enable(D, { name: "x" }); land(D); const r = await c.discard(D); gone();
      ok("逾時但其實已經啟用時按〔刪除〕:不說刪掉了,回那筆的 id", r.ok === false && r.error === "ENABLED" && r.id === id && r.again === false && seq.length === 1); }
    { const { c, seq } = mk([{ ok: false, error: "TIMEOUT" }, () => { land(D); return { ok: true, removed: true }; }]); await c.tryDraft(D);
      await c.enable(D, { name: "x" }); const r = await c.discard(D); gone();
      ok("逾時的那支在刪草稿的同時才寫好(Windows):不說刪掉了,回那筆的 id", r.ok === false && r.error === "ENABLED" && r.id === id && seq.map((a) => a[0]).join() === "enable,discard"); }
    { const { c } = mk([{ ok: false, error: "TIMEOUT" }, { ok: true, removed: true }]); await c.tryDraft(D);
      await c.enable(D, { name: "x" }); const r = await c.discard(D);
      ok("逾時而且真的沒啟用:刪除照樣成功", r.ok === true && r.removed === true); }
    { const { c } = mk([{ ok: false, error: "TIMEOUT" }], { ...show, replace: id }); land("cd_bbbbbbbbbbbb"); await c.tryDraft(D);
      const r1 = await c.reconfirm(id, D, {}); land(D); const r = await c.discard(D); gone();
      ok("重新確認逾時、按〔刪除〕才發現已經換好:標明是重新確認", r1.error === "TIMEOUT" && r.error === "ENABLED" && r.id === id && r.again === true); }
    // 逾時的那支慢一點才真的結束(子行程 exit):30 秒的逾時縮成 5 毫秒、等它結束的 5 秒縮成 60 毫秒
    { const realST = global.setTimeout, waits = [];
      global.setTimeout = (fn, ms) => { if (ms === 5000) waits.push(ms); return realST(fn, ms === 30000 ? 5 : ms === 5000 ? 60 : ms); };
      const slow = async (kind, onEnd, press) => { let child = null; const seq = [], killed = [], base = fake((a) => { if (a[0] === "show-draft") return kind === "reconfirm" ? { ...show, replace: id } : show; if (a[0] === "try") return tryOut; seq.push(a[0]); return a[0] === kind ? "hang" : { ok: true, removed: true }; });
        const c = C.createCollect({ ws: WS, python: PY, kill: (x) => killed.push(x), spawnFn: (...a) => { const ch = base(...a); if (a[1].includes(kind)) child = ch; return ch; } });
        await c.tryDraft(D); const r1 = kind === "reconfirm" ? await c.reconfirm(id, D, {}) : await c.enable(D, { name: "x" });
        const end = () => { child.exitCode = 1; child.emit("exit", 1); child.emit("close", 1); };
        const p = press ? press(c) : c.discard(D); await new Promise((r) => realST(r, 15)); const early = seq.includes("discard"), n = seq.length;
        if (onEnd) { onEnd(); end(); }
        return { c, r1, r: await p, early, n, seq, end, killed }; };
      const a = await slow("enable", () => land(D)); gone();
      ok("逾時的那支慢一點才結束、結束前寫好了:等它結束才判斷,回 ENABLED,草稿沒有送刪", a.r1.error === "TIMEOUT" && a.r.error === "ENABLED" && a.r.id === id && !a.seq.includes("discard"));
      const b = await slow("enable", () => {});
      ok("逾時的那支慢一點才結束、沒有寫:結束之前不刪,等到了才刪掉", b.early === false && b.r.ok === true && b.r.removed === true && b.seq.join() === "enable,discard");
      land("cd_bbbbbbbbbbbb"); const d = await slow("reconfirm", () => land(D)); gone();
      ok("重新確認的那支也一樣等", d.r.error === "ENABLED" && d.r.again === true && !d.seq.includes("discard"));
      const e = await slow("enable", null);
      ok("逾時的那支一直不結束:算刪除失敗,不說刪掉了,草稿沒有送刪;逾時當下、下結論前、按刪除時各收它一次", e.r.ok === false && e.r.error === "TIMEOUT" && !e.seq.includes("discard") && e.killed.length === 3);
      land(D); e.end(); const again = await e.c.discard(D); gone();
      ok("之後它寫好了,再按一次〔刪除〕照實回 ENABLED", again.error === "ENABLED" && again.id === id);
      const on = (c) => c.enable(D, { name: "x" }), f = await slow("enable", () => land(D), on); gone();
      ok("逾時後再按〔啟用〕,前一支慢一點才寫好:等它結束,照成功辦,不送第二次", f.r1.error === "TIMEOUT" && f.r.ok === true && f.r.id === id && f.seq.join() === "enable");
      const g = await slow("enable", null, on);
      ok("前一支一直不結束:算啟用失敗,不送第二次", g.r.ok === false && g.r.error === "TIMEOUT" && g.seq.join() === "enable");
      const h = await slow("enable", () => {}, on);
      ok("前一支結束了、沒有寫:結束之前不送,等到了才送第二次", h.n === 1 && h.seq.join() === "enable,enable");
      land("cd_bbbbbbbbbbbb"); const k = await slow("reconfirm", () => land(D), (c) => c.reconfirm(id, D, {})); gone();
      ok("〔重新確認〕也一樣:等前一支,照成功辦,不送第二次", k.r1.error === "TIMEOUT" && k.r.ok === true && k.r.id === id && k.seq.join() === "reconfirm");
      const late = async (kind, write) => { let child = null; const base = fake((a) => (a[0] === "show-draft" ? (kind === "reconfirm" ? { ...show, replace: id } : show) : a[0] === "try" ? tryOut : "hang"));
        const c = C.createCollect({ ws: WS, python: PY, kill: () => {}, spawnFn: (...a) => { const ch = base(...a); if (a[1].includes(kind)) { child = ch; realST(() => { if (write) land(D); child.exitCode = 1; child.emit("exit", 1); }, 30); } return ch; } });
        await c.tryDraft(D); return kind === "reconfirm" ? c.reconfirm(id, D, {}) : c.enable(D, { name: "x" }); };
      const l1 = await late("enable", true); gone(); const l2 = await late("enable", false); land("cd_bbbbbbbbbbbb"); const l3 = await late("reconfirm", true); gone();
      ok("逾時之後、那支結束之前才寫好:當場就回啟用成功,不先說沒有啟用;沒寫才是失敗", l1.ok === true && l1.id === id && l2.ok === false && l2.error === "TIMEOUT" && l3.ok === true && l3.id === id, JSON.stringify([l1, l2, l3]));
      waits.length = 0; const { c, seq } = mk([{ ok: false, error: "TOO_MANY" }, { ok: true, removed: true }]); await c.tryDraft(D); await c.enable(D, { name: "x" });
      ok("沒有逾時過的草稿:直接刪,不多等", (await c.discard(D)).ok === true && seq.length === 2 && waits.length === 0);
      global.setTimeout = realST; }
    { const M = fs.readFileSync(path.join(__dirname, "..", "shell", "main.js"), "utf8"), a = M.indexOf("  const scDenied ="), b = M.indexOf('  udHandle("ud-sc-run"');
      const press = async (ch, res, ...args) => { const H = {}, log = [];
        new Function("udHandle", "collect", "tmSafe", "tm", M.slice(a, b))((n, f) => { H[n] = f; }, { enable: async () => res, reconfirm: async () => res, discard: async () => res, run: async (i, how) => { log.push("run:" + i + ":" + how); } }, (f) => f(), () => ({ track: (_e, p) => log.push(p.name) }));
        await H[ch](null, ...args); return log.join(); };
      ok("main.js:按〔刪除〕才發現已經啟用 → 照啟用成功辦(記一次啟用、馬上跑第一次);重新確認記重新確認", await press("ud-sc-discard", { ok: false, error: "ENABLED", id, again: false }, D) === "ud_add_script,run:" + id + ":first"
        && await press("ud-sc-discard", { ok: false, error: "ENABLED", id, again: true }, D) === "ud_sc_reconfirm,run:" + id + ":first");
      ok("main.js:真的刪掉只記刪除,失敗什麼都不做;啟用與重新確認成功照舊", await press("ud-sc-discard", { ok: true, removed: true }, D) === "ud_sc_discard" && await press("ud-sc-discard", { ok: false, error: "TIMEOUT" }, D) === ""
        && await press("ud-sc-enable", { ok: true, id }, D, {}) === "ud_add_script,run:" + id + ":first" && await press("ud-sc-reconfirm", { ok: true, id }, id, D, {}) === "ud_sc_reconfirm,run:" + id + ":first" && await press("ud-sc-enable", { ok: false, error: "TIMEOUT" }, D, {}) === ""); }
    { const { c, seq } = mk([{ ok: true, removed: true }]); land(D); const r = await c.discard(D); gone();
      ok("沒送過啟用的草稿:刪除照舊送 discard", r.ok === true && seq[0][0] === "discard"); }
    const showRe = { ...show, replace: id };
    { land("cd_bbbbbbbbbbbb"); const { c, seq } = mk([{ ok: false, error: "FIELDS_CHANGED" }, { ok: true, id }], showRe), r = await c.tryDraft(D);
      ok("重新確認:試跑一起回上次確認過的網站、金鑰與資料現在的名稱(讀 job.json、meta.json,不是草稿)", r.ok && JSON.stringify(r.old) === JSON.stringify({ name: "用戶取的名字", domains: ["api.example.com", "old.example.com"], keys: [{ name: "DATA_FOO_KEY", hosts: ["api.example.com"] }] }));
      const r1 = await c.reconfirm(id, D, {}), r2 = await c.reconfirm(id, D, {});
      ok("重新確認失敗後同樣能再按;別份草稿的 job.json 不會被當成已經成功", r1.error === "FIELDS_CHANGED" && r2.ok && r2.id === id && seq.length === 2); }
    { const { c } = mk([], showRe); land(D); await c.tryDraft(D); fs.writeFileSync(path.join(dir, "job.json"), "{"); calls.length = 0;
      const r = await c.tryDraft(D), ran = calls.map((x) => x.args[0]).join(), e = await c.reconfirm(id, D, {}); gone();
      ok("重新確認讀不到舊清單:當成試跑失敗、不跑試跑,上一次的試跑紀錄也不能拿來按", r.ok === false && r.error === "OLD_UNREAD" && ran === "show-draft" && e.error === "NEED_TRY"); }
    { const { c } = mk([]); const r = await c.tryDraft(D); ok("新的一筆沒有舊清單(old 是 null)", r.ok && r.old === null); }
    calls.length = 0; }
  tryOut = { ...tryOut, needs_publish: true };
  await col2.tryDraft("cd_aaaaaaaaaaaa");
  ok("B11:要先答發布延遲而沒答 → NEED_PUBLISH(不呼叫 lib)", (await col2.enable("cd_aaaaaaaaaaaa", { name: "x" })).error === "NEED_PUBLISH");
  ok("B11:答了(14)→ 帶 --publish 14", (await col2.enable("cd_aaaaaaaaaaaa", { name: "x", publish: 14 })).ok && calls[calls.length - 1].args.join(" ").includes("--publish 14"));
  tryOut = { ...tryOut, needs_publish: false, missing_keys: ["DATA_FOO_KEY"] };
  await col2.tryDraft("cd_aaaaaaaaaaaa");
  ok("缺金鑰 → NEED_KEYS(主鈕停用的那一道,主行程也擋)", (await col2.enable("cd_aaaaaaaaaaaa", { name: "x" })).error === "NEED_KEYS");
  tryOut = { ...tryOut, missing_keys: [] };
  await col2.tryDraft("cd_aaaaaaaaaaaa");
  ok("排程:選項交主行程產 cron;壞的選項 → BAD_SCHEDULE", (await col2.enable("cd_aaaaaaaaaaaa", { name: "x", schedule: { kind: "daily", hh: 99, mm: 0 }, human: "x" })).error === "BAD_SCHEDULE");
  await col2.tryDraft("cd_aaaaaaaaaaaa");
  await col2.enable("cd_aaaaaaaaaaaa", { name: "x", schedule: { kind: "tdays", hh: 15, mm: 30 }, human: "每個交易日 15:30" });
  ok("排程:每個交易日 15:30 → --cron '30 15 * * 1-5' --human … --tw-days(休市日由 lib 跳過)", (() => { const a = calls[calls.length - 1].args; return a[a.indexOf("--cron") + 1] === "30 15 * * 1-5" && a[a.indexOf("--human") + 1] === "每個交易日 15:30" && a.includes("--tw-days"); })());
  await col2.tryDraft("cd_aaaaaaaaaaaa");
  await col2.enable("cd_aaaaaaaaaaaa", { name: "x", schedule: { kind: "daily", hh: 15, mm: 30 }, human: "每天 15:30" });
  ok("排程:每天 → 每天跑(cron * 星期欄),不帶 --tw-days(週末也要抓的資料)", (() => { const a = calls[calls.length - 1].args; return a[a.indexOf("--cron") + 1] === "30 15 * * *" && !a.includes("--tw-days"); })());
  const showChanged = { ...show, script_sha256: "9".repeat(64) };
  const col3 = C.createCollect({ ws: WS, python: PY, spawnFn: fake((a) => (a[0] === "show-draft" ? showChanged : tryOut)) });
  ok("B1:show-draft 與 try 的雜湊對不上 → DRAFT_CHANGED", (await col3.tryDraft("cd_aaaaaaaaaaaa")).error === "DRAFT_CHANGED");
  const col4 = C.createCollect({ ws: WS, python: PY, spawnFn: fake((a) => (a[0] === "show-draft" ? { ...show, expired: true } : tryOut)) });
  ok("草稿過期 → EXPIRED", (await col4.tryDraft("cd_aaaaaaaaaaaa")).error === "EXPIRED");
  ok("草稿 id 不合格 → 不呼叫", (await col2.tryDraft("../../x")).error === "NO_DRAFT");

  // ── 現在跑一次:BLAVE_COLLECT_JOB、自己一個行程群組;90 秒收整棵樹 ──
  calls.length = 0;
  await col2.run("ud_script01", "now");
  ok("§8.4 現在跑一次:run <id> --trigger now、帶 BLAVE_COLLECT_JOB、detached(POSIX)", calls[0].args.join(" ") === "run ud_script01 --trigger now" && calls[0].env.BLAVE_COLLECT_JOB === "ud_script01"
    && (process.platform === "win32" || calls[0].detached === true) && !("BLAVE_TURN_ID" in calls[0].env));
  { const killed = []; const realST = global.setTimeout; let ms = null;
    global.setTimeout = (fn, t) => { if (t >= 60000) { ms = t; return realST(fn, 5); } return realST(fn, t); };
    const col5 = C.createCollect({ ws: WS, python: PY, kill: (c) => killed.push(c.pid), spawnFn: fake(() => "hang") });
    const r = await col5.run("ud_script01", "now");
    global.setTimeout = realST;
    ok("§8.4:跑超過 90 秒 → 收整棵樹、回 TIMEOUT", r.error === "TIMEOUT" && ms === 90000 && killed.join() === "4242"); }
  ok("trigger 只收 now／first", (await col2.run("ud_script01", "sched")).error === "BAD_ARGS");

  // ── 結果卡:只認這條對話、試跑過的草稿 ──
  const dd = (cd, sid, tried) => { const d = path.join(WS, "tmp", "collect", cd); fs.mkdirSync(d, { recursive: true });
    fs.writeFileSync(path.join(d, "draft.json"), JSON.stringify({ v: 1, name: "外資", sid, fields: [{ key: "v", label: "淨未平倉" }], schedule: { human: "每天 15:00" } }));
    if (tried) fs.writeFileSync(path.join(d, "try.json"), JSON.stringify({ status: "ok" })); };
  dd("cd_bbbbbbbbbbbb", "sid_1", true); dd("cd_cccccccccccc", "sid_2", true); dd("cd_dddddddddddd", "sid_1", false);
  const cards = col.draftCards("sid_1");
  ok("結果卡:只出這條對話(sid)、試跑過的草稿", cards.length === 1 && cards[0].draft === "cd_bbbbbbbbbbbb" && cards[0].fields[0] === "淨未平倉");
  ok("結果卡:sid 不合格 → 不出", col.draftCards("../x").length === 0 && col.draftCards(null).length === 0);

  // ── M7:啟用過的草稿 → 那筆資料 ──
  writeSet("ud_target01", { freq: "daily", kind: "script" }, [], { ...JOB, draft: "cd_ffffffffffff" }, null);
  ok("M7:job.json 記著從哪份草稿啟用的 → draftTarget 找得到那筆;沒啟用過的回 null", col.draftTarget("cd_ffffffffffff") === "ud_target01"
    && col.draftTarget("cd_gggggggggggg") === null && col.draftTarget("../x") === null);
  fs.rmSync(path.join(WS, "userdata", "ud_target01"), { recursive: true });
  // ── 草稿七天清掉 ──
  const old = path.join(WS, "tmp", "collect", "cd_eeeeeeeeeeee"); fs.mkdirSync(old, { recursive: true });
  const t8 = new Date(NOW - 8 * 86400000); fs.utimesSync(old, t8, t8);
  const colP = C.createCollect({ ws: WS, python: "/x", now: () => NOW });
  ok("草稿放超過 7 天被清,新的留著", colP.prune() === 1 && !fs.existsSync(old) && fs.existsSync(path.join(WS, "tmp", "collect", "cd_bbbbbbbbbbbb")));

  // ── B17 ud_sc_run 游標 ──
  const CUR = path.join(WS, "shellstate", "ud_sc_cursor.json");
  const rj = (id, runs) => fs.writeFileSync(path.join(WS, "userdata", id, "runs.jsonl"), runs.map((r) => JSON.stringify(r)).join("\n") + "\n");
  const nowS = Math.floor(NOW / 1000);
  rj("ud_script01", [{ started_at: nowS - 100, status: "ok", trigger: "sched" }]);
  writeSet("ud_fresh001", { freq: "daily", kind: "script" }, [], JOB, null);
  const e0 = col.runEvents(CUR);
  ok("B17:第一次看到一支 job 從現在起算,不回送歷史", e0.length === 0 && fs.existsSync(CUR));
  fs.writeFileSync(path.join(WS, "userdata", "ud_fresh001", "runs.jsonl"), JSON.stringify({ started_at: nowS + 5, status: "ok", trigger: "first" }) + "\n");
  ok("稽核 P2-2:剛啟用、還沒跑過的那一支也設游標,第一次執行(first)照送", JSON.stringify(col.runEvents(CUR)) === '[{"st":"ok","t":"first"}]');
  fs.rmSync(path.join(WS, "userdata", "ud_fresh001"), { recursive: true });
  rj("ud_script01", [{ started_at: nowS - 100, status: "ok", trigger: "sched" }, { started_at: nowS + 10, status: "blocked", trigger: "catchup" }]);
  const e1b = col.runEvents(CUR);
  ok("B17:新的一行 → 一則 {st, t}", JSON.stringify(e1b) === '[{"st":"blocked","t":"catchup"}]');
  const colR = C.createCollect({ ws: WS, python: "/x", now: () => NOW + 60000 });
  ok("B17:外殼重開(新實例、同一個游標檔)→ 不重送", colR.runEvents(CUR).length === 0);
  rj("ud_script01", [{ started_at: nowS - 100, status: "ok", trigger: "sched" }, { started_at: nowS + 10, status: "blocked", trigger: "catchup" }, { started_at: nowS + 70, status: "ok", trigger: "now" }]);
  ok("B17:重開之後的新一行照送(不漏)", JSON.stringify(colR.runEvents(CUR)) === '[{"st":"ok","t":"now"}]');
  const tm = require("../shell/telemetry.js");
  ok("B17:ud_sc_run 的屬性值都在白名單上", JSON.stringify(tm.EVENTS.ud_sc_run) === JSON.stringify({ st: ["ok", "empty", "failed", "timeout", "blocked", "changed", "gate"], t: ["sched", "catchup", "first", "now", "retry", "giveup"] })
    && JSON.stringify(tm.EVENTS.ud_stale_shown) === JSON.stringify({ at: ["rpt", "trade"], k: ["man", "sc"] }));

  // ── 畫面(renderer/userdata.js;設計定稿 M1–M7,從原文切出函式真的跑)──
  const R = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "userdata.js"), "utf8");
  const RES = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "results.js"), "utf8");
  const cut = (name) => { let i = R.indexOf("async function " + name + "("); if (i < 0) i = R.indexOf("function " + name + "("); let d = 0, j = R.indexOf("{", i);
    for (; j < R.length; j++) { if (R[j] === "{") d++; else if (R[j] === "}" && --d === 0) break; } return R.slice(i, j + 1); };
  { const el = (tag, cls, text) => ({ tag, className: cls || "", textContent: text, kids: [], appendChild(n) { this.kids.push(n); return n; }, append(...n) { this.kids.push(...n); }, setAttribute() {} });
    const cell = new Function("udEl", "t", cut("udStatusCell") + "; return udStatusCell;")(el, (k) => k);
    const cls = (st) => cell(false, st).kids[0].className;
    ok("M1:暫停、失敗、過期同一個樣式(old),只有正常不是", cls("paused").includes("old") && cls("fail").includes("old") && cls("stale").includes("old") && !cls("ok").includes("old")); }
  { const key = new Function(cut("scBadKey") + "; return scBadKey;")();
    ok("M5:gate 用自己那一句,不套 changed;blocked 有沒有網域分兩句", key({ why: "gate" }) === "sc.bad.gate" && key({ why: "changed" }) === "sc.bad.changed" && key({ why: "fail" }) === "sc.bad.fail" && key({ why: "fail", once: true }) === "sc.bad.failOnce"
      && key({ why: "blocked", host: "a.b" }) === "sc.bad.blocked" && key({ why: "blocked" }) === "sc.bad.blockedNo"); }
  { const kind = new Function(cut("scCronKind") + "; return scCronKind;")();
    ok("排程下拉:畫面的 scCronKind 跟主行程 cronKind 每一條都一樣", ["30 15 * * 1-5", "0 9 * * *", "5 * * * *", "0 8 * * 3", "0 8 1 * *", "0 8 * * 1,3", "*/5 * * * *", "0 24 * * *"]
      .every((c) => JSON.stringify(kind(c)) === JSON.stringify(C.cronKind(c)))); }
  ok("M6:第一步照走查 0174 A3 的順序:收集腳本、手動更新、即時行情,金鑰放最後(key-in-add-data §2);標題那句只當 sr-only legend", /\[\["script", scDescPaint\], \["manual", udAddManual\], \["rt", tcRtOpen\], \["key", srcKeyNew\]\]/.test(R) && /udEl\("legend", "sr-only", t\("ud\.src\.q"\)\)/.test(R));
  { const body = cut("scPaintDetail");
    ok("M2→0.1.74 詳情骨架(collect-detail-redesign §3):補歷史只有一顆、在動作列(現在跑一次｜暫停｜補歷史……刪除),動作列在資料表之前",
      (body.match(/udFillBtn\(\)/g) || []).length === 1 && !/udFillOpen|ud-fill/.test(body) && /btns\.push\(udBtn\("btn-out", t\(S\.enabled \? "sc\.pause" : "sc\.resume"\), \(\) => scToggle\(D, S\.enabled\)\), udFillBtn\(\)\);/.test(body)
      && body.indexOf("udActs(btns, true)") > -1 && body.indexOf("udActs(btns, true)") < body.indexOf("udTable(D, today, true)") && !/t\("ud\.del"\)/.test(body)); }
  ok("M3:啟用框不畫網址列與 DATA_ 名;金鑰列與缺金鑰用資料來源的名字(scSrc)", !/k\[1\] \+ "="/.test(R) && !/sc\.cf\./.test(R) && /const src = scSrc\(k\), g = by\.get\(src\)/.test(cut("scRows")) && /\["key", src, g\.isNew, g\.hosts\]/.test(cut("scRows"))
    && /of\("key"\)\.map\(\(r\) => ln\(t\("sc\.f\.keyTo", \{ src: r\[1\],/.test(R) && /\(R\.missing_keys \|\| \[\]\)\.map\(scSrc\)\)\]\.forEach\(\(src\) => \{/.test(R) && /t\("sc\.f\.needKey", \{ src \}\)/.test(R));
  ok("M7:卡按下去先問主行程這份草稿啟用過沒(啟用過開詳情),啟用成功後同一份的卡換成「看資料」", /if \(it\.kind === "collect"\) \{ if \(typeof scCardGo === "function"\) scCardGo\(it, card\.querySelector\("button"\)\); return; \}/.test(RES)
    && /if \(id\) \{ scCardDone\(it\.ref\); await udOpenDetail\(id\); return; \}/.test(R) && /scCardDone\(m\.cd\); udDirty\(\);\n  await udOpenDetail\(id\);/.test(cut("scOpenNew")) && /await scOpenNew\(m, id\);/.test(cut("scEnabled")));
  { const log = [];
    const give = new Function("$", "udModalClose", "csStartNew", "submitMessage", "t", cut("scGive") + "; return scGive;")(() => null, () => log.push("close"), (o) => log.push("new:" + JSON.stringify(o || null)), (m) => log.push("send:" + m), (k) => k);
    give(" 抓外資 ");
    ok("交給 agent:不帶 force(目前那條空的就用它,不然開新的),原話接在固定開頭後面", log.join("|") === "close|new:null|send:sc.msgWrite抓外資"); }
  for (const sent of [true, false]) {
    const tracked = [];
    const fix = new Function("csStartNew", "submitMessage", "trackFeature", "t", "return " + cut("scFix") + ";")(() => {}, async () => sent, (n) => tracked.push(n), (k, o) => k + ":" + (o && o.id));
    await fix({ name: "外資", id: "ud_abcdefgh" }, "gate");
    ok(`ud_sc_fix 在觸發句送出之後才記(送出 ${sent} → ${sent ? "記" : "不記"})`, tracked.length === (sent ? 1 : 0));
  }

  // ── 只差金鑰(設計 data-keys-in-data-page-2026-12-04 §3、§4;Wei 裁提前進 0.1.70)──
  ok("只差金鑰:缺的金鑰照來源分組,帶 lib 回的 host(舊版 lib 沒有 missing_hosts 也讀得懂)", JSON.stringify(C.keyGroups(["DATA_FINMIND_KEY", "DATA_ALPACA_KEY", "DATA_ALPACA_SECRET", "nope"], { DATA_FINMIND_KEY: ["api.finmindtrade.com"], DATA_ALPACA_KEY: ["x y"] }))
    === '[{"src":"FINMIND","fields":["KEY"],"hosts":["api.finmindtrade.com"]},{"src":"ALPACA","fields":["KEY","SECRET"],"hosts":[]}]' && C.keyGroups(["DATA_A_KEY"], undefined)[0].hosts.length === 0);
  { const dk = (cd, tr) => { const d = path.join(WS, "tmp", "collect", cd); fs.mkdirSync(d, { recursive: true });
      fs.writeFileSync(path.join(d, "draft.json"), JSON.stringify({ v: 1, name: "法人", sid: "sid_k", fields: [{ key: "v", label: "淨額" }], schedule: { human: "每天 15:00" } }));
      fs.writeFileSync(path.join(d, "try.json"), JSON.stringify(tr)); };
    dk("cd_kkkkkkkkkkk1", { status: "failed", key_only: true, missing_keys: ["DATA_FINMIND_KEY"] });
    dk("cd_kkkkkkkkkkk2", { status: "failed", key_only: false, missing_keys: ["DATA_FINMIND_KEY"] });
    dk("cd_kkkkkkkkkkk3", { status: "failed", key_only: true, missing_keys: [] });
    const cards = col.draftCards("sid_k");
    ok("只差金鑰:試跑只差金鑰照樣出卡,卡帶還缺的來源名;別的原因失敗、或沒列出缺哪把的不出", cards.length === 1 && cards[0].draft === "cd_kkkkkkkkkkk1" && cards[0].missing.join() === "FINMIND"); }
  { const show2 = { ok: true, script_sha256: "1".repeat(64), draft_sha256: "2".repeat(64), replace: null, expired: false };
    const t2 = { ok: true, status: "failed", key_only: true, script_sha256: "1".repeat(64), draft_sha256: "2".repeat(64), keys: {}, missing_keys: ["DATA_FINMIND_KEY"], missing_hosts: { DATA_FINMIND_KEY: ["api.finmindtrade.com"] } };
    const colK = C.createCollect({ ws: WS, python: PY, spawnFn: fake((a) => (a[0] === "show-draft" ? show2 : t2)) });
    const r = await colK.tryDraft("cd_aaaaaaaaaaaa");
    ok("只差金鑰:外殼自己那次試跑回 keyOnly 與要加的金鑰、去向", r.ok && r.keyOnly === true && JSON.stringify(r.need) === '[{"src":"FINMIND","fields":["KEY"],"hosts":["api.finmindtrade.com"]}]');
    ok("只差金鑰:還沒加金鑰就按啟用 → 主行程擋(TRY_FAILED),不呼叫 lib", (await colK.enable("cd_aaaaaaaaaaaa", { name: "x" })).error === "TRY_FAILED"); }
  { const RR = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "results.js"), "utf8");
    const facts = new Function("t", "LANG", "udLocalDay", "udFull", "udDay", "udGroup", "udNum", cut("udResFacts") + "; return udResFacts;")((k, o) => k + JSON.stringify(o || {}), "zh", () => "", (x) => x, (x) => x, (x) => x, (x) => x);
    ok("只差金鑰:卡的事實列「還缺 {src} 金鑰。」,兩把以上用另一句", facts({ kind: "collect", facts: { missing: ["FINMIND"] } }) === 'sc.card.needKey{"src":"FINMIND"}'
      && facts({ kind: "collect", facts: { missing: ["A", "B", "C"] } }) === 'sc.card.needKeys{"a":"A、B","b":"C"}' && facts({ kind: "collect", facts: { fields: ["淨額"], human: "每天" } }).startsWith("sc.card.facts"));
    const bk = new Function(RR.match(/function resBtnKey\(item\) \{[\s\S]*?\n\}/)[0] + "; return resBtnKey;")();
    ok("只差金鑰:卡的鈕是〔加金鑰〕(sc.f.addKey),其他照舊", bk({ kind: "collect", facts: { missing: ["A"] } }) === "sc.f.addKey" && bk({ kind: "collect", facts: { missing: [] }, sub: "enable" }) === "sc.enable"); }
  // 加金鑰框(腳本模式;框本身在 renderer/datasrc.js,0.1.71):每個來源一筆 merge、同一次存;存好才記 ud_key_saved from=script、不關框、交給 scTryLoad 再試跑
  const DS = fs.readFileSync(path.join(__dirname, "..", "shell", "renderer", "datasrc.js"), "utf8");
  for (const okSave of [true, false]) {
    const many = [], ev = [], retried = []; let closed = 0;
    const errP = { textContent: "", title: "", parts: [], append(...xs) { xs.forEach((x) => { this.textContent += x.textContent || ""; }); }, removeAttribute() {} };
    const inputs = [{ _r: { src: "ALPACA", name: "SECRET" }, value: " sec-1234567890 " }, { _r: { src: "FINMIND", name: "KEY" }, value: "fm-abcdefghijk" }];
    const box = { querySelectorAll: (q) => (q === ".src-value" ? inputs : []), querySelector: (q) => (q === "#udm-errs" ? errP : null) };
    const btn = { attrs: {}, getAttribute(k) { return this.attrs[k] || null; }, setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; }, textContent: "", isConnected: true };
    const ctx = { $: () => null, t: (k, v) => k + (v && v.field ? ":" + v.field : ""), LANG: "zh", document: { createElement: () => ({ set textContent(v) { this._t = v; }, get textContent() { return this._t || ""; } }) },
      srSay: () => {}, trackEvent: (e, p) => ev.push(e + ":" + p.from), UD: { opener: null, m: { kind: "sc", K: null } }, udModalClose: () => { closed++; },
      window: { blave: { dataSrcSaveMany: async (x) => { many.push(JSON.parse(JSON.stringify(x))); return okSave ? { ok: true } : { ok: false, error: "BUSY" }; }, dataSrcSave: async () => { throw new Error("單把不該走這裡"); } } } };
    const { keyBoxSave } = new Function(...Object.keys(ctx), DS + "\nreturn { keyBoxSave };")(...Object.values(ctx));
    const K = { mode: "fill", from: "script", groups: [{ src: "ALPACA", fields: ["SECRET"] }, { src: "FINMIND", fields: ["KEY"] }], hosts: [], saveKey: "src.saveTry", box, onSaved: () => retried.push(1) };
    ctx.UD.m.K = K;   // 設定卡那一步把框的狀態掛在 UD.m.K(userdata.js scSetupPaint),keyBoxSave 回來時靠它認出還是同一個框
    await keyBoxSave(K, btn);
    if (okSave) {
      ok("加金鑰框(腳本):兩個來源同一次存(saveMany,主行程在拿鎖的同一步合併;稽核 P3-g),只帶這次要加的欄位;值去掉頭尾空白",
        JSON.stringify(many) === JSON.stringify([[{ name: "ALPACA", merge: true, fields: [{ name: "SECRET", value: "sec-1234567890" }] }, { name: "FINMIND", merge: true, fields: [{ name: "KEY", value: "fm-abcdefghijk" }] }]]));
      ok("加金鑰框(腳本):存好才記 ud_key_saved(from=script)、畫面上的值清掉、不關框、交給再試跑", ev.join() === "ud_key_saved:script" && inputs.every((x) => x.value === "") && closed === 0 && retried.length === 1 && K.busy === false);
    } else ok("加金鑰框(腳本):存失敗(金鑰檔正被寫入)→ 不記、不試跑、錯誤句講原因,鈕回到「儲存並試跑」可再按", ev.length === 0 && retried.length === 0 && errP.textContent === "src.errBusy" && btn.textContent === "src.saveTry" && K.busy === false);
  }
  ok("設定卡的加金鑰框掛在 UD.m.K(keyBoxSave 回來比對 UD.m.K === K 才接手;上面兩條照這個接線)", /if \(!m\.K\) m\.K = keyBoxInit\(/.test(R) && /keyBoxPaint\(box, m\.K\);/.test(R) && /if \(!\(UD\.m && UD\.m\.K === K\)\)/.test(DS));
  { const tries = [], UD = { m: { kind: "sc", cd: "cd_aaaaaaaaaaaa", step: "needkey", name: "我改的", pub: "7", choice: { kind: "daily" }, K: {} } };
    const retry = new Function("UD", "window", "scSetupPaint", "scErrKey", "scCronKind", "scFocus", "return " + cut("scTryLoad") + ";")(UD, { blave: { scTry: async (cd) => { tries.push(cd); return { ok: true, show: { schedule: { cron: "0 15 * * *" } }, result: { status: "ok" }, need: [], keyOnly: false }; } } }, () => {}, (c) => c, () => null, () => {});
    await retry(UD.m);
    ok("存好之後外殼再試跑一次,接回設定卡;框的狀態(K)丟掉,下次缺金鑰重新建", tries.join() === "cd_aaaaaaaaaaaa" && UD.m.step === "ready" && UD.m.K === null);
    ok("再試跑完,名稱、公布時間、時間都留著", UD.m.name === "我改的" && UD.m.pub === "7" && UD.m.choice.kind === "daily"); }
  ok("設定卡缺金鑰那列的〔加金鑰〕就地切到加金鑰這一步,不再跳設定", /udBtn\("btn-quiet", t\("sc\.f\.addKey"\), \(\) => \{ m\.K = null; m\.step = "needkey"; scSetupPaint\(\); \}\)/.test(R) && !/rpGoDataSrc/.test(cut("scSetupPaint")));
  ok("腳本模式的框:from=script、主鈕「儲存並試跑」、host 只來自外殼那次試跑(m.need)", /keyBoxInit\(\{ mode: "fill", from: "script", groups, hosts: \[\.\.\.new Set\(\(m\.need \|\| \[\]\)\.flatMap\(\(g\) => g\.hosts\)\)\], saveKey: "src\.saveTry", onSaved: \(\) => scTryLoad\(m\),\n/.test(cut("scKeyPaint")));
  // 詳情(0.1.71):缺金鑰那句換〔加金鑰〕(不給〔請 agent 修〕);kv「金鑰」列每個名字後面〔修改〕,缺金鑰時只寫名字
  const PD = cut("scPaintDetail");
  ok("詳情缺金鑰:〔加金鑰〕取代〔請 agent 修〕,開 fill(from=script、host 來自 job.json 的 keys)", /if \(S\.state === "fail" && miss\.length\) \{/.test(PD) && /keyBoxOpen\(\{ mode: "fill", from: "script", groups: scKeyGroups\(miss\), hosts: scKeyHosts\(S, miss\)/.test(PD) && /\} else if \(S\.state === "fail"\) p\.appendChild\(udBtn\("btn-quiet", t\("sc\.fix"\)/.test(PD));
  ok("詳情 kv「金鑰」放在「多久跑一次」之後,只在 job.keys 非空時出;缺金鑰時不放〔修改〕", PD.indexOf('[t("sc.kv.freq")') > -1 && PD.indexOf('[t("sc.kv.freq")') < PD.indexOf('[t("sc.kv.keys"), keys]') && /if \(srcs\.length\) \{/.test(PD) && /if \(!nokey\) \{/.test(PD) && /srcEditOpen\(g\.src, g\.fields, scKeyHosts\(S, names\)/.test(PD));
  { const defs = R.match(/^const scSrc = [^\n]*$/m)[0] + "\n" + R.match(/^const scField = [^\n]*$/m)[0] + "\n";
    const g = new Function(defs + cut("scKeyGroups") + "; return scKeyGroups;")();
    ok("scKeyGroups:DATA_ 名照來源分組(介面只出來源名與欄名)", JSON.stringify(g(["DATA_ALPACA_KEY", "DATA_ALPACA_SECRET", "DATA_FINMIND_KEY"])) === '[{"src":"ALPACA","fields":["KEY","SECRET"]},{"src":"FINMIND","fields":["KEY"]}]'); }
  ok("外殼試跑只差金鑰 → 設定框直接進加金鑰那一步", /m\.step = r\.result\.status === "ok" \? "ready" : r\.keyOnly && m\.need\.length \? "needkey" : "fail";/.test(cut("scTryLoad")) && /await scTryLoad\(m\);/.test(cut("scSetupOpen")));

  fs.rmSync(WS, { recursive: true, force: true });
  console.log(red ? `\n${red} 紅` : "\nALL PASS");
  process.exit(red ? 1 : 0);
})();
