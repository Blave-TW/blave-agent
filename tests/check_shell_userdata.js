// shell/userdata.js:資料頁(手動更新＋補歷史)的主行程那一半。spec .claude/output/specs/agent-data-sources-2026-12-03.md。
// 守的東西:新鮮度口徑(每天照日曆日、n > 1 過期)、要不要問發布延遲(只在有列會套假設時)、寫入一律走 lib/userdata.py
// (python -I -c,環境拿掉 BLAVE_* → src=form)、「用它的策略」掃 id 字面值、下單中有金額的策略在用不給刪(讀不到設定也擋)、
// 補歷史的檔用系統檔名落在 tmp/inbound/、Excel 與超過 5 MB 拒收、inbound 換成 symlink 拒收、關框刪檔與 map、摘要從檔案＋對應重算。
// 一律用暫存 workspace(lib/userdata.py 複製過去),不碰 repo 根與 ~/Blave。跑法:node tests/check_shell_userdata.js
const fs = require("fs"), os = require("os"), path = require("path");
const U = require("../shell/userdata.js");
const ROOT = path.join(__dirname, "..");
// CI(.github/workflows/desktop-win.yml)給的是 BLAVE_TEST_PYTHON,跟其他 shell 測試同一個名字;以前只認 BLAVE_TEST_PY,runner 上找不到
// python,userdata.js 安靜回 NO_ENGINE,紅的卻是「新增」那幾條(run 47244244140)。找不到就當場講清楚,不往下跑
const PY = process.env.BLAVE_TEST_PY || process.env.BLAVE_TEST_PYTHON
  || [path.join(ROOT, ".venv", "bin", "python"), path.join(ROOT, "..", "..", "Desktop", "blave", "blave-agent", ".venv", "bin", "python")].find((p) => fs.existsSync(p))
  || path.join(os.homedir(), "Desktop", "blave", "blave-agent", ".venv", "bin", "python");
if (!fs.existsSync(PY)) { console.log("FAIL  找不到 python(" + PY + "):設 BLAVE_TEST_PYTHON 或 BLAVE_TEST_PY"); process.exit(1); }
let red = 0; const t = (n, ok) => { console.log((ok ? "PASS  " : "FAIL  ") + n); if (!ok) red++; };
const WS = fs.mkdtempSync(path.join(process.env.SCRATCHPAD || os.tmpdir(), "blave-ud-"));
fs.mkdirSync(path.join(WS, "lib"));
for (const f of ["userdata.py", "winreplace.py"]) fs.copyFileSync(path.join(ROOT, "lib", f), path.join(WS, "lib", f));
fs.writeFileSync(path.join(WS, "lib", "__init__.py"), "");
const SDIR = path.join(WS, "strategies");
const STRATS = [{ name: "boom", displayName: "景氣動能", dir: path.join(SDIR, "boom") }, { name: "other", displayName: "別的", dir: path.join(SDIR, "other") }];
STRATS.forEach((s) => fs.mkdirSync(s.dir, { recursive: true }));
let TRADING = { live: false, amounts: {} };
const NOW = Date.parse("2026-12-03T02:00:00Z");   // 台北 12-03 10:00
/* 時鐘兩邊都是 NOW:外殼這半用 now 注入,python 那半(建立時間、known_at、「今天」)經 spawnFn 在 userdata.js 交的 -I -c 原碼前面
   加一段,把 lib.userdata._now 換成 NOW。沒有這層,python 用真實時鐘,過了 12-03 建立日與寫入時刻就跟外殼的「今天」對不上。
   直接改參數、不包一支直譯器檔:Mac 與 Windows 一樣跑 */
const { spawn } = require("child_process");
const CLOCK = "import sys; sys.path.insert(0, sys.argv[1]); import lib.userdata as _U; from datetime import datetime as _dt\n"
  + `_U._now = lambda tz: _dt.fromtimestamp(${NOW / 1000}, _U._zone(tz)).replace(microsecond=0)\n`;
const clockSpawn = (cmd, args, o) => {
  if (args[0] !== "-I" || args[1] !== "-c") throw new Error("userdata.js 的 python 起法變了:" + args.slice(0, 2).join(" "));
  return spawn(cmd, [args[0], args[1], CLOCK + args[2], ...args.slice(3)], o);
};
// 開著的行為:跟 main.js 一樣由呼叫端交 extraEnv(USER_DATA_ENV);沒交的那份當對照(lib 回 NOT_OPEN)
const ud = U.createUserData({ ws: WS, python: PY, spawnFn: clockSpawn, extraEnv: { BLAVE_USER_DATA: "1" }, strategies: () => STRATS, trading: () => TRADING, now: () => NOW });
const udOff = U.createUserData({ ws: WS, python: PY, spawnFn: clockSpawn, strategies: () => STRATS, trading: () => TRADING, now: () => NOW });

(async () => {
  // ---- 純邏輯 ----
  t("dayIn:資料時區(台北)的今天,不是 UTC", U.dayIn("Asia/Taipei", Date.parse("2026-12-02T17:00:00Z")) === "2026-12-03");
  const lv = (date) => ({ date });
  t("新鮮度:12/03 時最新 12/01 → n=2 過期,缺 12/02、12/03", (() => { const f = U.freshness({ freq: "daily" }, lv("2026-12-01"), "2026-12-03"); return f.n === 2 && f.stale && f.missing.join() === "2026-12-02,2026-12-03"; })());
  t("新鮮度:最新 12/02 → n=1 不算過期", !U.freshness({ freq: "daily" }, lv("2026-12-02"), "2026-12-03").stale);
  t("新鮮度:每天照日曆日(週末沒填也算過期)、每週 n > 7、不固定永遠不過期、沒有列不算",
    U.freshness({ freq: "daily" }, lv("2026-11-28"), "2026-11-30").stale && !U.freshness({ freq: "weekly" }, lv("2026-11-26"), "2026-12-03").stale
    && U.freshness({ freq: "weekly" }, lv("2026-11-25"), "2026-12-03").stale && !U.freshness({ freq: "none" }, lv("2020-01-01"), "2026-12-03").stale
    && !U.freshness({ freq: "daily" }, null, "2026-12-03").stale);
  t("發布延遲:新開一筆、第一筆填今天 → 不問", !U.needsPublish({ freq: "daily" }, [], ["2026-12-03"], "2026-12-03"));
  t("發布延遲:第一筆是過去日期 → 問", U.needsPublish({ freq: "daily" }, [], ["2026-11-01"], "2026-12-03"));
  t("發布延遲:建立之後的日期(B1)→ 不問;每天、≥3 個日期的補登 → 不問",
    !U.needsPublish({ freq: "daily" }, ["2026-11-01"], ["2026-11-20", "2026-12-01"], "2026-11-01")
    && !U.needsPublish({ freq: "daily" }, ["2026-11-10", "2026-11-11", "2026-11-12"], ["2026-11-09"], "2026-12-03"));
  t("發布延遲 B1:照時間順序補舊資料(比最新一列新、但早於建立那天)→ 問", U.needsPublish({ freq: "none" }, ["2020-01-31"], ["2020-02-29"], "2026-12-03"));
  t("發布延遲:貼上月資料、每週的補登 → 問", U.needsPublish({ freq: "none" }, [], ["2026-08-01", "2026-09-01", "2026-10-01"], "2026-12-03")
    && U.needsPublish({ freq: "weekly" }, ["2026-12-03", "2026-11-26", "2026-11-19"], ["2026-11-12"], "2026-12-03"));
  t("bornDay:建立日照資料時區;寫在未來或讀不到當成今天", U.bornDay({ tz: "Asia/Taipei", created_at: "2026-11-20T09:00:00+08:00" }, NOW) === "2026-11-20"
    && U.bornDay({ tz: "Asia/Taipei", created_at: "2030-01-01T00:00:00+08:00" }, NOW) === "2026-12-03" && U.bornDay({ tz: "Asia/Taipei" }, NOW) === "2026-12-03");
  t("貼上 TSV:表頭略過、斜線日期補零、千分位拿掉、壞列計數", (() => { const p = U.parsePaste("日期\t分數\n2026/1/5\t1,234\n2026-01-06\t7\nxx\t1\n"); return p.rows.length === 2 && p.rows[0].date === "2026-01-05" && p.rows[0].values[0] === "1234" && p.bad === 1; })());
  t("標記順序:補登 > 晚填 > 對話寫入 > 改過", U.rowTag({ assumed: true, src: "chat", date: "2026-11-01", known_at: "2026-11-02T00:00:00+08:00" }, 3, 480) === "assumed"
    && U.rowTag({ assumed: false, src: "chat", date: "2026-11-01", known_at: "2026-11-05T10:00:00+08:00" }, 3, 480) === "late"
    && U.rowTag({ assumed: false, src: "chat", date: "2026-11-01", known_at: "2026-11-01T20:00:00+08:00" }, 3, 480) === "chat"
    && U.rowTag({ assumed: false, src: "form", date: "2026-11-01", known_at: "2026-11-01T20:00:00+08:00" }, 2, 480) === "revised");

  // ---- 總開關:只認呼叫端交的 extraEnv,主行程自己環境裡的 BLAVE_USER_DATA 照樣被拿掉 ----
  process.env.BLAVE_USER_DATA = "1";
  const off = await udOff.create({ name: "沒開", freq: "daily", fields: ["分數"] });
  delete process.env.BLAVE_USER_DATA;
  t("沒交 extraEnv:新增回 NOT_OPEN、沒建 userdata/(主行程環境的 BLAVE_USER_DATA 帶不進去)", !off.ok && off.error === "NOT_OPEN" && !fs.existsSync(path.join(WS, "userdata")));
  // ---- 新增(走 python;環境沒有 BLAVE_TURN_ID → src=form)----
  process.env.BLAVE_TURN_ID = "turn-should-not-leak";
  const c = await ud.create({ name: "我的景氣分數", freq: "daily", fields: ["分數"], rows: [{ date: "2026-12-01", values: ["10"] }], publish: 0 });
  t("新增:建好、第一筆寫進去(src=form,沒帶到 BLAVE_TURN_ID)", c.ok && U.ID_RE.test(c.id) && fs.readFileSync(path.join(WS, "userdata", c.id, "rows.jsonl"), "utf8").includes('"src":"form"')
    && !fs.readFileSync(path.join(WS, "userdata", c.id, "rows.jsonl"), "utf8").includes("turn-should-not-leak"));
  delete process.env.BLAVE_TURN_ID;
  const dup = await ud.create({ name: "我的景氣分數", freq: "daily", fields: ["分數"] });
  t("新增:名稱重複 → NAME_DUP", !dup.ok && dup.error === "NAME_DUP");
  const n0 = fs.readdirSync(path.join(WS, "userdata")).length;
  const np = await ud.create({ name: "月營收", freq: "none", fields: ["營收"], rows: [{ date: "2026-08-01", values: ["1"] }, { date: "2026-09-01", values: ["2"] }, { date: "2026-10-01", values: ["3"] }] });
  t("新增:月資料沒答發布延遲 → NEED_PUBLISH,剛建的那筆刪掉(不留半套)", !np.ok && np.error === "NEED_PUBLISH" && fs.readdirSync(path.join(WS, "userdata")).length === n0);
  const empty = await ud.create({ name: "只填名稱", freq: "weekly", fields: ["數值"] });
  t("新增:只填名稱就能存(第一筆不必填)", empty.ok);
  t("新增:數值不是數字 → BAD_ROWS,不呼叫 python", (await ud.create({ name: "壞", freq: "daily", fields: ["v"], rows: [{ date: "2026-12-03", values: ["abc"] }] })).error === "BAD_ROWS");

  // ---- 清單、詳情 ----
  let L = ud.list();
  const me = L.sets.find((s) => s.id === c.id);
  t("清單:最新一筆 12/01、今天 12/03 → 過期 n=2", me && me.latest.date === "2026-12-01" && me.stale && me.n === 2);
  const a0 = await ud.add({ id: c.id, rows: [{ date: "2026-12-02", values: { f1: "12" } }] });
  t("加一筆 B1:早於建立那天、不到 3 個日期 → NEED_PUBLISH(要問,不預選)", !a0.ok && a0.error === "NEED_PUBLISH" && ud.needsPublish({ id: c.id, dates: ["2026-12-02"] }));
  const a = await ud.add({ id: c.id, rows: [{ date: "2026-12-02", values: { f1: "12" } }], publish: 0 });
  t("加一筆:答了延遲就寫進去", a.ok);
  const a2 = await ud.add({ id: c.id, rows: [{ date: "2026-12-01", values: { f1: "11" } }] });
  t("改一筆:新增一個版本", a2.ok);
  const D = ud.detail(c.id);
  t("詳情 M9:回傳建立那天(補歷史框「什麼時候知道」併 B1 例外要用)", D.born === "2026-12-03");
  t("詳情:最新在上、12/01 標改過、修改紀錄一列 10 → 11", D.ok && D.rows[0].date === "2026-12-02" && D.rows[1].tag === "revised" && D.revisions.length === 1
    && D.revisions[0].from.f1 === 10 && D.revisions[0].to.f1 === 11 && !D.stale);

  // ---- 用它的策略、刪除 ----
  fs.writeFileSync(path.join(STRATS[0].dir, "strategy.py"), `from lib.data import fetch_userdata\nF = fetch_userdata('${c.id}')\n`);
  fs.writeFileSync(path.join(STRATS[1].dir, "strategy.py"), "# ud_ only a prefix\n");
  L = ud.list();
  t("用它的策略:掃 id 字面值,只有寫了它的那支", L.sets.find((s) => s.id === c.id).usedBy.map((u) => u.label).join() === "景氣動能");
  t("送上雲端前的判準 strategyUses:同 usage(資料夾裡的 .py 出現這台電腦上某筆資料的 id),只有寫了它的那支;沒這支策略回空",
    ud.strategyUses("boom").join() === c.id && ud.strategyUses("other").length === 0 && ud.strategyUses("nope").length === 0
    && ud.strategyUses("boom").every((id) => L.sets.find((s) => s.id === id).usedBy.some((u) => u.name === "boom")));
  fs.writeFileSync(path.join(STRATS[1].dir, "helper.py"), `X = "${c.id}"\n`);
  t("strategyUses:同一個資料夾的別支 .py 寫到也算(同 usage 掃整個資料夾)", ud.strategyUses("other").join() === c.id);
  fs.rmSync(path.join(STRATS[1].dir, "helper.py"));
  t("刪除檢查:沒在下單 → used(確認框點名)", ud.blockers(c.id).state === "used");
  TRADING = { live: true, amounts: { boom: 1000 } };
  t("刪除檢查:下單中、有金額 → live,點名那支", ud.blockers(c.id).state === "live" && ud.blockers(c.id).live.join() === "景氣動能");
  const rm = await ud.remove(c.id);
  t("刪除:下單中有金額 → IN_USE,資料還在", !rm.ok && rm.error === "IN_USE" && fs.existsSync(path.join(WS, "userdata", c.id)));
  TRADING = { live: true, cfgNull: true };
  t("刪除:讀不到下單設定 → CONFIG_UNREADABLE", (await ud.remove(c.id)).error === "CONFIG_UNREADABLE");
  TRADING = { live: true, amounts: { boom: 1000 } };
  { const old = await ud.create({ name: "過期測試", freq: "daily", fields: ["v"], rows: [{ date: "2026-11-25", values: ["1"] }], publish: 0 });
    const st = ud.stale(null).find((x) => x.id === old.id);
    t("警示句:過期資料帶最新一筆的日期字串(句子裡的 {日期}),不是物件", old.ok && st && st.latest === "2026-11-25" && st.n === 8); }
  t("自動下單頁:下單中策略用到的過期資料才算", (() => { const ts = U.tradeStale([{ stale: true, usedBy: [{ name: "boom" }] }, { stale: true, usedBy: [{ name: "x" }] }, { stale: false, usedBy: [{ name: "boom" }] }], { boom: 5 }); return ts.length === 1; })());

  // ---- 補歷史 ----
  const ex = ud.inbound({ ext: "csv", data: Buffer.from("PK\u0003\u0004junk").toString("base64") });
  t("補歷史:Excel(zip 魔數,就算副檔名是 csv)→ EXCEL", !ex.ok && ex.error === "EXCEL");
  t("補歷史:xlsx 副檔名 → EXCEL;其他副檔名 → BAD_TYPE", ud.inbound({ ext: "xlsx", data: "" }).error === "EXCEL" && ud.inbound({ ext: "json", data: "e30=" }).error === "BAD_TYPE");
  t("補歷史:超過 5 MB → TOO_BIG", ud.inbound({ ext: "csv", data: Buffer.alloc(U.MAX_BYTES + 1, 65).toString("base64") }).error === "TOO_BIG");
  const ib = ud.inbound({ ext: "csv", data: Buffer.from("日期,分數\n2026-11-28,1\n2026-11-29,2\n2026-11-30,3\n2026-12-01,99\n").toString("base64") });
  t("補歷史:系統檔名 ud_<12 碼>.csv 落在 tmp/inbound/", ib.ok && U.INBOUND_RE.test(ib.file) && fs.existsSync(path.join(WS, "tmp", "inbound", ib.file)));
  fs.writeFileSync(path.join(WS, "tmp", "inbound", ib.file.replace(".csv", ".map.json")), JSON.stringify({ date_col: "日期", fields: { 分數: "f1" }, known_at: { rule: "next_day" } }));
  fs.writeFileSync(path.join(WS, "tmp", "inbound", ib.file.replace(".csv", ".summary.json")), JSON.stringify({ status: "ok", add: { count: 999 } }));
  t("補歷史:agent 的 map 寫好了 → hasMap", ud.hasMap(ib.file));
  const pl = await ud.plan(c.id, ib.file);
  t("補歷史:摘要由 python 重算(3 筆要補、重疊 1 筆不同 → mismatch;假摘要檔沒用)", pl.ok && pl.status === "mismatch" && pl.add.count === 3 && pl.differ_count === 1);
  t("補歷史:apply 沒帶 plan 給的 hash → BAD_ARGS(不准跳過比對)", (await ud.apply(c.id, ib.file, { forced: true })).error === "BAD_ARGS");
  const ap = await ud.apply(c.id, ib.file, { forced: true, expect: pl.hash });
  t("補歷史:照樣補進去 → 3 筆、forced,檔案與 map 刪掉", ap.ok && ap.added === 3 && ap.forced && !ud.hasFile(ib.file) && !ud.hasMap(ib.file));
  const D2 = ud.detail(c.id);
  t("詳情:照補的段落 11/28–11/30;12/01 留原本的 11", D2.spans.length === 1 && D2.spans[0].join() === "2026-11-28,2026-11-30" && D2.rows.find((r) => r.date === "2026-12-01").values.f1 === 11);
  const mc = await ud.create({ name: "月營收框", freq: "none", fields: ["營收"] });
  const ib3 = ud.inbound({ ext: "csv", data: Buffer.from("月,營收\n2026-01-01,1\n2026-02-01,2\n2026-03-01,3\n").toString("base64") });
  fs.writeFileSync(path.join(WS, "tmp", "inbound", ib3.file.replace(".csv", ".map.json")), JSON.stringify({ date_col: "月", fields: { 營收: "f1" }, known_at: { rule: "next_day" } }));
  const ask = await ud.plan(mc.id, ib3.file);
  const ans = await ud.plan(mc.id, ib3.file, { publish: 30 });
  t("M1:月資料沒答 → ask;框答的延遲經 --publish 帶進去,map 原樣不動", ask.status === "ask" && ans.status === "ok" && ans.known_rule.lag_days === 30
    && JSON.parse(fs.readFileSync(path.join(WS, "tmp", "inbound", ib3.file.replace(".csv", ".map.json")), "utf8")).known_at.rule === "next_day");
  t("M1:不在選項裡的延遲 → BAD_ARGS", (await ud.plan(mc.id, ib3.file, { publish: 3 })).error === "BAD_ARGS");
  const ap3 = await ud.apply(mc.id, ib3.file, { expect: ans.hash, publish: 30 });
  t("M1:照答案寫進去(2026-01 在 2026-03-03 才知道)", ap3.ok && ap3.added === 3 && ud.detail(mc.id).rows.find((r) => r.date === "2026-01-01").known_at.startsWith("2026-03-03"));
  const ib4 = ud.inbound({ ext: "csv", data: Buffer.from("d,v\n2026-11-01,1\n").toString("base64") });
  fs.writeFileSync(path.join(WS, "tmp", "inbound", ib4.file.replace(".csv", ".map.json")), JSON.stringify({ date_col: "d", fields: { v: "f1" }, known_at: { rule: "next_day" } }));
  fs.writeFileSync(path.join(WS, "tmp", "inbound", ib4.file), "d,v\n2026-11-01,999\n");
  const ch = await ud.plan(c.id, ib4.file);
  t("P3:上傳之後資料檔被改寫(sha256 跟外殼寫入時不同)→ CHANGED,當下刪檔", !ch.ok && ch.error === "CHANGED" && !ud.hasFile(ib4.file));
  fs.writeFileSync(path.join(WS, "tmp", "inbound", "ud_aaaaaaaaaaaa.csv"), "d,v\n2026-11-01,1\n");
  t("P3:不是這個行程寫進去的檔 → CHANGED", (await ud.plan(c.id, "ud_aaaaaaaaaaaa.csv")).error === "CHANGED");
  const ib2 = ud.inbound({ ext: "csv", data: Buffer.from("d,v\n2026-11-01,1\n").toString("base64") });
  fs.writeFileSync(path.join(WS, "tmp", "inbound", ib2.file.replace(".csv", ".map.json")), "{}");
  t("關框:檔案與 map 當下刪掉", ud.discard(ib2.file) && !ud.hasFile(ib2.file) && !ud.hasMap(ib2.file));
  t("路徑:不是系統檔名的拒絕(../、別的名字)", !ud.discard("../rows.jsonl") && (await ud.plan(c.id, "evil.csv")).error === "BAD_ARGS");
  fs.renameSync(path.join(WS, "tmp", "inbound"), path.join(WS, "tmp", "inbound_real"));
  fs.symlinkSync(path.join(WS, "tmp", "inbound_real"), path.join(WS, "tmp", "inbound"));
  t("路徑:tmp/inbound 換成 symlink → 不寫檔(SAVE_FAILED)", ud.inbound({ ext: "csv", data: Buffer.from("d,v\n").toString("base64") }).error === "SAVE_FAILED");
  fs.unlinkSync(path.join(WS, "tmp", "inbound")); fs.renameSync(path.join(WS, "tmp", "inbound_real"), path.join(WS, "tmp", "inbound"));

  // ---- 對話寫入的結果卡 ----
  const rows = path.join(WS, "userdata", c.id, "rows.jsonl");
  const snap = ud.snap();
  t("結果卡:回合開始時沒有新列 → 沒有卡", ud.turnRows(snap, "sid-a").length === 0);
  await ud.add({ id: c.id, rows: [{ date: "2026-12-03", values: { f1: "5" } }] });
  t("結果卡:表單寫的列(沒有 turn、沒有 sid)不出卡", ud.turnRows(snap, "sid-a").length === 0);
  const snap2 = ud.snap();
  fs.appendFileSync(rows, JSON.stringify({ date: "2026-12-03", values: { f1: 123 }, known_at: "2026-12-03T23:59:00+08:00", seq: 99, src: "chat", assumed: false, forced: false, turn: "turn-9", sid: "sid-a" }) + "\n");
  const tr = ud.turnRows(snap2, "sid-a");
  t("結果卡:這條對話 agent 寫的那列,前一筆是 12/02 的 12", tr.length === 1 && tr[0].kind === "write" && tr[0].values.f1 === 123 && tr[0].prev.date === "2026-12-02" && tr[0].prev.values.f1 === 12);
  t("結果卡 G1:並行的別條對話(含補歷史開的那條)結束時看不到這條寫的列", ud.turnRows(snap2, "sid-b").length === 0 && ud.turnRows(snap2, null).length === 0);
  t("結果卡:快照之後沒有新列 → 沒有卡", ud.turnRows(ud.snap(), "sid-a").length === 0);
  t("詳情:對話寫入的那列標「對話寫入」", ud.detail(c.id).rows[0].tag === "chat");

  // ---- IPC 接線(main.js / preload.js)----
  const main = fs.readFileSync(path.join(ROOT, "shell", "main.js"), "utf8"), pre = fs.readFileSync(path.join(ROOT, "shell", "preload.js"), "utf8");
  const chans = ["ud-list", "ud-detail", "ud-create", "ud-add", "ud-needs-publish", "ud-blockers", "ud-remove", "ud-inbound", "ud-plan", "ud-apply", "ud-discard", "ud-has-map", "ud-snap", "ud-turn-rows", "ud-stale", "ud-trade-stale"];
  t("IPC:每一支都走 udHandle → handle()(只收自家頁面;udHandle 是 0.1.69 總開關那一層)、preload 有對應", chans.every((ch) => new RegExp(`udHandle\\("${ch}"`).test(main) && pre.includes(`"${ch}"`))
    && /const udHandle = \(channel, fn, denied\) => handle\(channel, \(\.\.\.a\) => \(USER_DATA_ON \? fn\(\.\.\.a\) : udOffReply\(denied\)\), denied\);/.test(main));
  t("IPC:沒有任何一支 ipcMain.handle 直接收 ud-*(繞過 fromOurPage)", !/ipcMain\.handle\("ud-/.test(main));
  t("IPC:答案不再寫回 map(ud-answer 拿掉);ud_fill_reject 只記白名單裡的拒收代號", !/ud-answer|udAnswer/.test(main + pre)
    && /const UD_REJECT = \["UNREADABLE", "EXCEL", "TOO_BIG", "TOO_MANY_ROWS", "TOO_MANY_COLS", "NO_DATE_VALUE", "DUP_DATE", "BAD_KNOWN"\];/.test(main) && /if \(!r\.ok && UD_REJECT\.includes\(r\.error\)\)/.test(main));

  fs.rmSync(WS, { recursive: true, force: true });
  console.log(red ? `\n${red} FAILED` : "\nall ok");
  process.exit(red ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
