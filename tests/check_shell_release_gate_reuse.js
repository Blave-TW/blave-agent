// shell/tools/release.js:正式軌認測試軌的閘門結果(同一顆、同一套環境、同一個台北日曆日),任何一項不符就全跑。
// 環境是真的 git repo、真的 python3;main() 的閘門那一段從原始碼切出來跑,JS 與 Python 兩段換成假的,數它們被叫了幾次。不打包、不連外。
// 跑法:node tests/check_shell_release_gate_reuse.js(要有 python3;不起 Electron)
const fs = require("fs"), os = require("os"), path = require("path"), cp = require("child_process");
const R = require("../shell/tools/release.js");
let red = 0; const t = (n, ok, why) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || why === undefined ? "" : "\n      " + (typeof why === "string" ? why : JSON.stringify(why)).slice(0, 1500))); if (!ok) red++; };

const PY = cp.execFileSync("python3", ["-c", "import sys; print(sys.executable)"], { encoding: "utf8" }).trim();
const base = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "gate-reuse-")));
const git = (cwd, ...a) => cp.execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", ...a], { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();
const write = (f, s) => { fs.mkdirSync(path.dirname(f), { recursive: true }); fs.writeFileSync(f, s); };
const mkRepo = (name, files) => { const d = path.join(base, name); for (const [f, s] of Object.entries(files)) write(path.join(d, f), s); git(d, "init", "-q"); git(d, "add", "-A"); git(d, "commit", "-q", "--no-verify", "-m", "x"); return d; };
const commit = (d, f, s) => { write(path.join(d, f), s); git(d, "add", "-A"); git(d, "commit", "-q", "--no-verify", "-m", "y"); };
const back = (d, head) => git(d, "reset", "-q", "--hard", head);

const V = "0.4.0", JS = ["check_shell_a.js", "check_shell_b.js", "check_version_matrix_shell.js", "check_tests_window_guard.js"];
const SUMMARY = "PASS check_x.py  段落 SKIP:no y\n\n20 支:20 綠 / 0 紅 / 0 整支 SKIP(沒驗到,不算綠)\n綠的裡面:1 支有段落 SKIP、0 支的 Electron 段沒跑(run_all 不起 Electron)";
const src = fs.readFileSync(path.join(__dirname, "..", "shell", "tools", "release.js"), "utf8");
// main() 的閘門那一段,原樣切出來
const body = src.slice(src.indexOf('  step("閘門測試");'), src.indexOf("  step(gate.bump ?"));

try {
  const repo = mkRepo("agent", { ".gitignore": "node_modules/\nvendor/\n", "shell/package.json": "{}", VERSION: "1", ...Object.fromEntries([...JS, "check_shell_paths.js", "check_other.js"].map((f) => ["tests/" + f, ""])) });
  const api = mkRepo("api", { "a.py": "1" }), web = mkRepo("web", { "w.py": "1" });
  const electron = path.join(repo, "shell", "node_modules", "electron", "dist", "version"), vendor = path.join(repo, "shell", "vendor", "python-arm64", "bin", "python3");
  write(electron, "44.0.0"); write(vendor, "py");
  // 裝套件、抓直譯器會留下的那幾個檔,時間固定(git 看不到它們)
  const mods = path.join(repo, "shell", "node_modules", ".package-lock.json"), pbs = path.join(repo, "shell", "vendor", "python-arm64", ".blave-pbs"), x64 = path.join(repo, "shell", "vendor", "python-x64");
  const put0 = (f, s, day = 1) => { write(f, s); fs.utimesSync(f, new Date(`2030-01-0${day}`), new Date(`2030-01-0${day}`)); };
  const installed = () => { put0(mods, "lock"); put0(pbs, "a 1"); put0(path.join(x64, ".blave-pbs"), "x 1"); write(vendor, "py"); write(path.join(x64, "bin", "python3"), "px"); }; installed();
  // 測試用的 Python 換成直接回版本與套件清單的假的(真的那支要 0.3 秒,下面跑六十幾次);真的問一次在最後
  const pyLink = path.join(base, "py"), pyIs = (v, ...pk) => fs.writeFileSync(pyLink, `#!/bin/sh\necho '${JSON.stringify([v, pk])}'\n`, { mode: 0o755 }), pyWas = () => pyIs("3.13", "numpy==1", "requests==2"); pyWas();
  const env = { PATH: process.env.PATH, HOME: process.env.HOME, PYTHON: pyLink, BLAVE_API_DIR: api, BLAVE_WEB_DIR: web, BLAVE_SPECS_DIR: "/specs/x", BLAVE_TEST_PYTHON: "/p1" };
  const heads = { repo: git(repo, "rev-parse", "HEAD"), api: git(api, "rev-parse", "HEAD"), web: git(web, "rev-parse", "HEAD") };
  const NOON = Date.parse("2030-03-04T12:00:00+08:00"), at = (hhmm, d = 4) => Date.parse(`2030-03-0${d}T${hhmm}:00+08:00`);
  const home = path.join(base, "home"), fileOf = (v, h) => path.join(home, `gate-${v}-${h}.json`), FILE = fileOf(V, heads.repo);

  // 跑一次閘門那一段。o: { track(測試軌?), dry, env, now, version, during(JS 那段跑到一半做什麼), jsRed, pyRed }
  const TEST = { test: true, prefix: "desktop/mac-test" }, PROD = { test: false, prefix: "desktop/mac" };
  const gate = (track, o = {}) => {
    const ran = [], out = [], died = [], clock = { now: () => o.now || NOON, parse: Date.parse };
    class Now extends Date { constructor(...a) { super(...(a.length ? a : [clock.now()])); } static now() { return clock.now(); } }
    const deps = { fs, path, REPO: repo, version: o.version || V, track, dry: !!o.dry, step: (m) => out.push("▸ " + m), console: { log: (m) => out.push(m) }, Date: Now,
      process: { env: o.env || env, execPath: process.execPath }, die: (m) => { died.push(m); throw new Error("die"); },
      run: (_c, a) => { ran.push(path.basename(a[0])); if (o.during) o.during(); if (o.jsRed === path.basename(a[0])) throw Object.assign(new Error("red"), { status: 1 }); return (o.jsOut || {})[path.basename(a[0])] || "PASS"; },
      pythonGate: () => { ran.push("python"); return o.pyRed ? { error: "紅" } : { summary: SUMMARY }; },
      screenLocked: () => (typeof o.locked === "function" ? o.locked(ran) : !!o.locked), gateFacts: R.gateFacts, gateReuse: R.gateReuse, gateDiff: R.gateDiff, gateRecordFile: fileOf, GATE_SCHEMA: 1, took: () => "" };
    let record = null; try { record = new Function(...Object.keys(deps), body + "\n return record;")(...Object.values(deps)); } catch (e) { if (e.message !== "die") throw e; }
    return { ran, out: out.join("\n"), died, record };
  };
  const ALL = [...JS].sort().join() + ",python", full = (r) => [...r.ran].slice(0, -1).sort().join() + "," + r.ran[r.ran.length - 1] === ALL && r.record === null && !r.died.length, none = (r) => r.ran.length === 0 && !r.died.length;

  // ── 測試軌:什麼時候留紀錄
  let r = gate(PROD);
  t("沒有紀錄:正式軌整套跑,講得出原因,自己不留紀錄", full(r) && /沒有這一顆的測試軌紀錄/.test(r.out), r);
  r = gate(TEST);
  const green = r.record;
  t("測試軌兩段都綠:留得出紀錄(環境、開始時間、兩段的結果)", !!green && r.ran.length === JS.length + 1 && green.js.passed === JS.length && green.python.summary === SUMMARY && green.facts.repo.head === heads.repo && green.startedAt === new Date(NOON).toISOString(), r);
  t("紀錄裡沒有環境變數的值,只有雜湊", !JSON.stringify(green).includes("/p1") && /^[0-9a-f]{16}$/.test(green.facts.env.BLAVE_TEST_PYTHON), green && green.facts.env);
  t("沒有段落跳過:紀錄寫得出是零支,log 不多印", JSON.stringify(green && green.js.skipped) === "[]" && !/沒跑到/.test(r.out), r.out);
  { const k = gate(TEST, { jsOut: { "check_shell_b.js": "PASS  x\nSKIP  沒有 openssl\n  SKIP  找不到 ../web\nPASS  這行提到 SKIP 不算\n\nALL PASS\n" } });
    t("有段落跳過:哪一支、跳過什麼,log 與紀錄都有", JSON.stringify(k.record.js.skipped) === JSON.stringify([{ test: "check_shell_b.js", skips: ["沒有 openssl", "找不到 ../web"] }]) && k.record.js.passed === JS.length
      && /沒跑到的 1 支.*\n    check_shell_b\.js:沒有 openssl;找不到 \.\.\/web(\n|$)/.test(k.out) && gate(PROD, { jsOut: { "check_shell_b.js": "SKIP  y" } }).out.includes("check_shell_b.js:y"), k); }
  t("演練不留", gate(TEST, { dry: true }).record === null);
  { const j = gate(TEST, { jsRed: "check_shell_b.js" }), p = gate(TEST, { pyRed: true });
    t("有一段紅:停下來,不留", j.died.length === 1 && !j.record && !j.ran.includes("python") && p.died.length === 1 && !p.record, [j, p]); }
  { const d = gate(TEST, { during: () => { if (git(web, "rev-parse", "HEAD") === heads.web) commit(web, "w.py", "2"); } }); back(web, heads.web);
    t("測試跑到一半對照的網頁換了:不留,講得出哪一項", d.record === null && !d.died.length && /不留給正式軌用:.*web\.head/.test(d.out), d.out); }
  { const live = src.slice(src.indexOf("const res = await publish("), src.indexOf("} catch (e) {\n    if (wentLive)"));
    t("真的發出去之後才寫;寫不成只是警告", (src.match(/writeGateRecord\(gateRecordFile\(/g) || []).length === 1 && /if \(record\) try \{ writeGateRecord\(.*\} catch \(e\) \{ res\.warnings\.push\(/.test(live)); }

  // ── 螢幕鎖著:開視窗的測試開始前就停,講白話;跑到一半才鎖的,紅的時候講
  { const k = gate(PROD, { locked: true }), mid = gate(PROD, { locked: (ran) => ran.length > 0, jsRed: "check_shell_b.js" }), late = gate(PROD, { locked: (ran) => ran.length > 0 }), open = gate(PROD, { jsRed: "check_shell_b.js" });
    t("螢幕鎖著就停在第一支之前", !k.ran.length && /螢幕鎖著.*先解鎖/.test(k.died[0]), k);
    t("跑到一半才鎖:沒紅的照跑完;紅了多講一句,照樣是紅", full(late) && mid.died.length === 1 && /check_shell_b\.js 沒過.*現在螢幕鎖著/.test(mid.died[0]) && !/螢幕/.test(open.died[0]), [late, mid, open]);
    t("認得鎖著、沒鎖、問不出來", R.screenLocked(() => '{"kCGSSessionOnConsoleKey"=Yes,"CGSSessionScreenIsLocked"=Yes}') && !R.screenLocked(() => '{"kCGSSessionOnConsoleKey"=Yes}') && !R.screenLocked(() => { throw new Error("x"); })); }

  // ── 正式軌:全部相符才不重跑
  const good = { ...green, writtenAt: new Date(at("13:00")).toISOString() }, put = (x, mode = 0o600) => { R.writeGateRecord(FILE, x); fs.chmodSync(FILE, mode); }, LATER = { now: at("20:00") };
  put(good);
  t("寫下的檔只有自己讀得到,沒有留下暫存檔", (fs.statSync(FILE).mode & 0o777) === 0o600 && fs.readdirSync(home).length === 1);
  t("真的位置在使用者的設定目錄,檔名帶版號與 commit", R.gateRecordFile(V, heads.repo) === path.join(os.homedir(), ".config", "blave", `desktop-gate-${V}-${heads.repo}.json`));
  r = gate(PROD, LATER);
  t("全部相符:兩段都不跑,紀錄整份印出來", none(r) && good.python.summary.split("\n").every((l) => r.out.includes(JSON.stringify(l).slice(1, -1))) && r.out.includes(heads.api) && r.out.includes(good.writtenAt), r);
  t("不重跑時「閘門測試」那一步照印,內容沒有「▸」開頭的行(看進度的工具靠它)", /^▸ 閘門測試\n/.test(r.out) && r.out.split("\n").filter((l) => /^▸/.test(l)).length === 1, r.out);
  t("不重跑測試時,螢幕鎖著也照樣往下打包", none(gate(PROD, { ...LATER, locked: true })));
  t("測試軌自己不認紀錄,永遠整套跑", gate(TEST, LATER).ran.length === JS.length + 1);

  // ── 一次只改一項:每一項都要整套跑,而且點名是哪一項
  const world = [
    ["版號", /version/, { version: "0.4.1" }, () => fs.copyFileSync(FILE, fileOf("0.4.1", heads.repo)), () => fs.rmSync(fileOf("0.4.1", heads.repo))],
    ["commit 只差 VERSION", /repo\.head/, {}, () => { commit(repo, "VERSION", "2"); fs.copyFileSync(FILE, fileOf(V, git(repo, "rev-parse", "HEAD"))); }, () => { fs.rmSync(fileOf(V, git(repo, "rev-parse", "HEAD"))); back(repo, heads.repo); }],
    ["換了一顆,那一顆沒有紀錄", /沒有這一顆/, {}, () => commit(repo, "VERSION", "3"), () => back(repo, heads.repo)],
    ["工作樹不乾淨", /agent 的工作樹不乾淨/, {}, () => write(path.join(repo, "x"), ""), () => fs.rmSync(path.join(repo, "x"))],
    ["對照的 api 換了一顆", /api\.head/, {}, () => commit(api, "a.py", "2"), () => back(api, heads.api)],
    ["對照的 api 樹不乾淨", /api 的工作樹不乾淨/, {}, () => write(path.join(api, "a.py"), "3"), () => back(api, heads.api)],
    ["對照的網頁換了一顆", /web\.head/, {}, () => commit(web, "w.py", "2"), () => back(web, heads.web)],
    ["對照的網頁換了路徑,內容一樣", /web\.path/, { env: { ...env, BLAVE_WEB_DIR: path.join(base, "web2") } }, () => git(base, "clone", "-q", web, "web2"), () => {}],
    ["對照的 api 不在", /環境問不齊/, { env: { ...env, BLAVE_API_DIR: path.join(base, "none") } }],
    ["對照的 api 指到 repo 裡面的資料夾", /不是一個 repo 的根目錄/, { env: { ...env, BLAVE_API_DIR: path.join(api, "sub") } }, () => fs.mkdirSync(path.join(api, "sub")), () => fs.rmdirSync(path.join(api, "sub"))],
    ["規格目錄換了路徑", /specs/, { env: { ...env, BLAVE_SPECS_DIR: "/specs/y" } }],
    ["Python 換了一支", /python\.path/, { env: { ...env, PYTHON: PY } }],
    ["Python 升了版本", /python\.version/, {}, () => pyIs("3.14", "numpy==1", "requests==2"), pyWas],
    ["Python 換了一個套件的版本", /python\.packagesHash/, {}, () => pyIs("3.13", "numpy==2", "requests==2"), pyWas],
    ["Python 問不出套件", /環境問不齊/, {}, () => pyIs("3.13"), pyWas],
    ["Python 不在", /環境問不齊/, { env: { ...env, PYTHON: path.join(base, "nopy") } }],
    ["Electron 換了版本", /electron/, {}, () => write(electron, "44.0.1"), () => write(electron, "44.0.0")],
    ["Electron 沒裝", /環境問不齊/, {}, () => fs.rmSync(electron), () => write(electron, "44.0.0")],
    ["套件換了內容", /nodeModules\.hash/, {}, () => put0(mods, "lock2"), installed],
    ["套件照同一份鎖定檔重裝過", /一樣:nodeModules\.installedAt$/m, {}, () => put0(mods, "lock", 2), installed],
    ["套件沒裝完", /環境問不齊/, {}, () => fs.rmSync(mods), installed],
    ["測試用的隨包直譯器換了一支", /vendorPython\.path/, { env: { ...env, BLAVE_VENDOR_PYTHON: pyLink } }],
    ["隨包直譯器的檔案換了", /vendorPython\.hash、vendor\.python-arm64\.hash/, {}, () => write(vendor, "py2"), installed],
    ["另一個架構的直譯器換了", /一樣:vendor\.python-x64\.hash$/m, {}, () => write(path.join(x64, "bin", "python3"), "px2"), installed],
    ["直譯器換了來源", /python-arm64\.source/, {}, () => put0(pbs, "a 2"), installed],
    ["直譯器重抓過同一份", /一樣:vendor\.python-arm64\.fetchedAt$/m, {}, () => put0(pbs, "a 1", 2), installed],
    ["少了一個架構的直譯器", /vendor\.python-x64/, {}, () => fs.rmSync(x64, { recursive: true }), installed],
    ["直譯器沒抓完", /環境問不齊/, {}, () => fs.rmSync(pbs), installed],
    ["測試開關換了值", /env\.BLAVE_TEST_PYTHON/, { env: { ...env, BLAVE_TEST_PYTHON: "/p2" } }],
    ["多了一個測試開關", /env\.BLAVE_LIVE_TV/, { env: { ...env, BLAVE_LIVE_TV: "1" } }],
    ["只跑其中幾題的開關", /env\.ONLY/, { env: { ...env, ONLY: "x" } }],
    ["少了一個測試開關", /env\.BLAVE_TEST_PYTHON/, { env: Object.fromEntries(Object.entries(env).filter(([k]) => k !== "BLAVE_TEST_PYTHON")) }],
  ];
  for (const [n, why, o, set, undo] of world) { if (set) set(); let x; try { x = gate(PROD, { ...LATER, ...o }); } finally { if (undo) undo(); } t("環境不符就全跑:" + n, full(x) && why.test(x.out), x); }
  t("兩條軌本來就不同的那兩個、憑證:不算不符", none(gate(PROD, { ...LATER, env: { ...env, BLAVE_RELEASE_PREFIX: "", BLAVE_UPDATE_URL: "https://x/y", BLAVE_MAC_IDENTITY: "z", APPLE_API_KEY: "k", AWS_PROFILE: "p" } })));

  const F = (x) => JSON.parse(JSON.stringify({ ...good, ...x })), iso = (ms) => new Date(ms).toISOString();
  const facts = (k, v) => { const x = F({}); const ks = k.split("."), last = ks.pop(); ks.reduce((o, y) => o[y], x.facts)[last] = v; return x; };
  const records = [
    ["不是 JSON", /讀不懂/, () => fs.writeFileSync(FILE, "{", { mode: 0o600 })], ["空檔", /讀不懂/, () => fs.writeFileSync(FILE, "", { mode: 0o600 })], ["null", /格式不對/, () => fs.writeFileSync(FILE, "null", { mode: 0o600 })],
    ["別人讀得到", /權限/, () => put(good, 0o644)], ["是一個連結", /權限/, () => { put(good); fs.renameSync(FILE, FILE + ".real"); fs.symlinkSync(FILE + ".real", FILE); }],
    ["格式版本不同", /格式不對/, () => put(F({ schema: 2 }))], ["不是測試軌寫的", /格式不對/, () => put(F({ track: "desktop/mac" }))], ["是別條測試軌寫的", /格式不對/, () => put(F({ track: "desktop/other" }))],
    ["沒有環境那一欄", /格式不對/, () => put(F({ facts: undefined }))], ["環境是空的", /不一樣/, () => put(F({ facts: {} }))],
    ["node 版本", /node\.version/, () => put(facts("node.version", "v1"))], ["node 路徑", /node\.path/, () => put(facts("node.path", "/n"))],
    ["Python 實際指到的檔", /python\.real/, () => put(facts("python.real", "/r"))], ["紀錄多一欄", /extra/, () => put(facts("extra", 1))],
    ["JS 少一支", /JS 那段/, () => put(F({ js: { ...good.js, passed: JS.length - 1 } }))], ["JS 沒寫有沒有段落跳過", /JS 那段/, () => put(F({ js: { passed: JS.length } }))], ["沒有 JS 的結果", /JS 那段/, () => put(F({ js: undefined }))],
    ["沒有 Python 的結果", /Python 那段/, () => put(F({ python: undefined }))], ["Python 有紅的", /Python 那段/, () => put(F({ python: { summary: "20 支:20 綠 / 1 紅 / 0 整支 SKIP" } }))],
    ["Python 有整支沒驗到", /Python 那段/, () => put(F({ python: { summary: "20 支:20 綠 / 0 紅 / 1 整支 SKIP" } }))], ["Python 沒有結果的", /Python 那段/, () => put(F({ python: { summary: "20 支:19 綠 / 0 紅 / 0 整支 SKIP" } }))],
    ["Python 一支都沒跑", /Python 那段/, () => put(F({ python: { summary: "0 支:0 綠 / 0 紅 / 0 整支 SKIP" } }))],
    ["沒有寫入時間", /不是今天/, () => put(F({ writtenAt: undefined }))], ["時間讀不懂", /不是今天/, () => put(F({ startedAt: "x" }))], ["寫入時間比現在晚", /不是今天/, () => put(F({ writtenAt: iso(at("21:00")) }))],
    ["昨天寫的", /不是今天/, () => put(F({ startedAt: iso(at("20:00", 3)), writtenAt: iso(at("21:00", 3)) }))], ["昨天開始跑、今天才寫", /不是今天/, () => put(F({ startedAt: iso(at("23:30", 3)), writtenAt: iso(at("00:40")) }))],
  ];
  for (const [n, why, set] of records) { fs.rmSync(FILE, { force: true }); set(); const x = gate(PROD, LATER); t("紀錄不對就全跑:" + n, full(x) && why.test(x.out), x); }
  fs.rmSync(FILE, { force: true });

  // 日曆日照台北,不照 UTC、不照這台電腦的時區
  const day = (w, n) => { put(F({ startedAt: iso(w), writtenAt: iso(w) })); return gate(PROD, { now: n }); };
  t("台北 23:59 寫、隔天 00:01 讀(UTC 同一天):全跑", full(day(at("23:59"), at("00:01", 5))));
  t("台北 07:59 寫、08:01 讀(UTC 跨日):不重跑", none(day(at("07:59"), at("08:01"))));

  { const p = R.gateFacts(repo, V, { ...env, PYTHON: PY }).python;
    t("真的 Python 問得出版本與套件", /^3\.\d+/.test(p.version) && p.packages > 0 && p.real === fs.realpathSync(PY), p); }

  // ── 兩條發版共用的那一支
  { const p = src.slice(src.indexOf("function pythonGate("), src.indexOf("/* 正式軌認測試軌"));
    t("runtime 發版也用的 pythonGate:收什麼、回什麼照舊,不知道有紀錄、不印東西", /^function pythonGate\(repo, env\) \{/.test(p) && !/gateReuse|gateRecord|gateFacts|console\.|stdout\.write/.test(p) && R.pythonGate.length === 2);
    t("載入時不印東西(runtime 發版把輸出當 JSON 讀)", cp.execFileSync(process.execPath, ["-e", "require(process.argv[1])", path.join(__dirname, "..", "shell", "tools", "release.js")], { encoding: "utf8" }) === ""); }
} finally { fs.rmSync(base, { recursive: true, force: true }); }
console.log(red ? `\n${red} 紅` : "\nALL PASS");
process.exit(red ? 1 : 0);
