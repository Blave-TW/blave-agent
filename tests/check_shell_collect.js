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
ok("B13:一次 empty → 失敗(empty)", C.scState(R("ok", "empty"), true, false).why === "empty");
ok("B13:一次 blocked → 失敗(blocked),拿得到網域", (() => { const s = C.scState(R("ok", "blocked"), true, false); return s.why === "blocked" && s.host === "evil.example.com"; })());
ok("B13:changed／gate 一次就失敗", C.scState(R("ok", "changed"), true, false).why === "changed" && C.scState(R("ok", "gate"), true, false).why === "gate");
ok("B13:下一次 ok → 回正常", C.scState(R("failed", "failed", "failed", "ok"), true, false).state === "ok");
ok("順序:失敗 → 過期 → 暫停 → 正常", C.scState(R("empty"), false, true).state === "fail" && C.scState(R("ok"), false, true).state === "stale" && C.scState(R("ok"), false, false).state === "paused");
ok("runs.jsonl 壞行跳過、狀態值不在表上的不算", C.cleanRuns('{"status":"ok","started_at":1}\nnot json\n{"status":"weird","started_at":2}\n{"status":"failed","started_at":"3"}\n').length === 1);

// ── B13 tdays 與認不得的 freq ──
const fr = (freq, latest, today) => U.freshness({ freq }, { date: latest }, today);
ok("B13 tdays:週一早上(最新是上週五,n = 3)不過期", fr("tdays", "2026-12-04", "2026-12-07").stale === false);
ok("B13 tdays:n = 4 過期,缺的日子跳過週末", (() => { const f = fr("tdays", "2026-12-04", "2026-12-08"); return f.stale && f.missing.join() === "2026-12-07,2026-12-08"; })());
ok("B13 認不得的 freq 照每天判(n = 2 過期),不會變成永遠不過期", fr("monthly", "2026-12-01", "2026-12-03").stale === true && fr(undefined, "2026-12-01", "2026-12-03").stale === true);
ok("none 照舊不過期、weekly n > 7", fr("none", "2026-01-01", "2026-12-03").stale === false && fr("weekly", "2026-11-25", "2026-12-03").stale === true);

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
ok("M5:readSet 不再把認不得的 freq 換成 none(保留原值、照每天判、記一行 log)", by("ud_monthly1").freq === "monthly" && by("ud_monthly1").stale === true && logs.some((x) => x.includes("ud_monthly1")));
ok("腳本資料:list 帶 kind 與狀態(blocked 一次 → 失敗,網域拿得到)", by("ud_script01").kind === "script" && by("ud_script01").sc.state === "fail" && by("ud_script01").sc.why === "blocked" && by("ud_script01").sc.host === "other.example.net");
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
  ok("排程:每個交易日 15:30 → --cron '30 15 * * 1-5' --human", (() => { const a = calls[calls.length - 1].args; return a[a.indexOf("--cron") + 1] === "30 15 * * 1-5" && a[a.indexOf("--human") + 1] === "每個交易日 15:30"; })());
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
  const e0 = col.runEvents(CUR);
  ok("B17:第一次看到一支 job 從現在起算,不回送歷史", e0.length === 0 && fs.existsSync(CUR));
  rj("ud_script01", [{ started_at: nowS - 100, status: "ok", trigger: "sched" }, { started_at: nowS + 10, status: "blocked", trigger: "catchup" }]);
  const e1b = col.runEvents(CUR);
  ok("B17:新的一行 → 一則 {st, t}", JSON.stringify(e1b) === '[{"st":"blocked","t":"catchup"}]');
  const colR = C.createCollect({ ws: WS, python: "/x", now: () => NOW + 60000 });
  ok("B17:外殼重開(新實例、同一個游標檔)→ 不重送", colR.runEvents(CUR).length === 0);
  rj("ud_script01", [{ started_at: nowS - 100, status: "ok", trigger: "sched" }, { started_at: nowS + 10, status: "blocked", trigger: "catchup" }, { started_at: nowS + 70, status: "ok", trigger: "now" }]);
  ok("B17:重開之後的新一行照送(不漏)", JSON.stringify(colR.runEvents(CUR)) === '[{"st":"ok","t":"now"}]');
  const tm = require("../shell/telemetry.js");
  ok("B17:ud_sc_run 的屬性值都在白名單上", JSON.stringify(tm.EVENTS.ud_sc_run) === JSON.stringify({ st: ["ok", "empty", "failed", "timeout", "blocked", "changed", "gate"], t: ["sched", "catchup", "first", "now"] })
    && JSON.stringify(tm.EVENTS.ud_stale_shown) === JSON.stringify({ at: ["rpt", "trade"], k: ["man", "sc"] }));

  fs.rmSync(WS, { recursive: true, force: true });
  console.log(red ? `\n${red} 紅` : "\nALL PASS");
  process.exit(red ? 1 : 0);
})();
