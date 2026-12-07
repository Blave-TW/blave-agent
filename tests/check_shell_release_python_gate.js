// shell/tools/release.js 的 Python 閘門(pythonGate → tests/_run_all.py --release-gate):一支 Python 測試紅就不准發。
// 用假的 repo(git repo:真的 _run_all.py 複本 + 假測試 + 假的 requests / pandas / numpy)跑真的 pythonGate,不碰真的 tests/。
// 閘門跑在 HEAD 的 clone 上:repo 根的 .env、沒 commit 的檔都不在;環境只留白名單、BLAVE_HOME 指到暫存。
// 跑法:node tests/check_shell_release_python_gate.js(要有 python3;不起 Electron)
const fs = require("fs"), os = require("os"), path = require("path"), cp = require("child_process");
const { pythonGate } = require("../shell/tools/release.js");
let red = 0; const t = (n, ok, why) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || !why ? "" : "\n      " + String(why).slice(0, 2000))); if (!ok) red++; };

const PY = cp.execFileSync("python3", ["-c", "import sys; print(sys.executable)"], { encoding: "utf8" }).trim();
const roots = [];
const MODS = { requests: "", pandas: "", numpy: "" };
// tests = {檔名: 內容};patch = 對 _run_all.py 複本做的字串替換(例:把上限改成 1 秒);extra = commit 之後才放、不進 git 的檔
const fakeRepo = (tests, { patch = [], extra = {} } = {}) => {
  const base = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "pygate-"))), root = path.join(base, "agent"); roots.push(base);
  fs.mkdirSync(path.join(root, "tests"), { recursive: true });
  let runner = fs.readFileSync(path.join(__dirname, "_run_all.py"), "utf8");
  for (const [a, b] of patch) { if (!runner.includes(a)) throw new Error("patch 對不到:" + a); runner = runner.replace(a, b); }
  fs.writeFileSync(path.join(root, "tests", "_run_all.py"), runner);
  for (const [n, src] of Object.entries({ ...tests, ...Object.fromEntries(Object.entries(MODS).map(([m, v]) => [m + ".py", v])) })) fs.writeFileSync(path.join(root, "tests", n), src);
  const git = (...a) => cp.execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", ...a], { cwd: root, stdio: "pipe" });
  git("init", "-q"); git("add", "-A"); git("commit", "-q", "--no-verify", "-m", "fixture");
  for (const [n, src] of Object.entries(extra)) fs.writeFileSync(path.join(root, n), src);
  return root;
};
const env = { ...process.env, PYTHON: PY };
const GREEN = 'print("PASS  x")', RED = 'import sys; print("FAIL  boom"); sys.exit(1)';

try {
  let r = pythonGate(fakeRepo({ "check_a.py": GREEN, "check_b.py": GREEN }), env);
  t("全綠 → 放行,帶總結", !r.error && /2 支:2 綠 \/ 0 紅/.test(r.summary || ""), JSON.stringify(r));

  r = pythonGate(fakeRepo({ "check_a.py": GREEN, "check_b_red.py": RED, "check_c.py": GREEN }), env);
  t("一支紅 → 不放行,錯誤裡點名紅的那支、不點名綠的", !!r.error && /紅的是:check_b_red\.py\s*\n/.test(r.error) && !/紅的是:[^\n]*check_a\.py/.test(r.error), r.error || JSON.stringify(r));
  t("紅的那支的輸出也帶出來", /FAIL check_b_red\.py/.test(r.error || "") && /boom/.test(r.error || ""), r.error);

  r = pythonGate(fakeRepo({ "check_a.py": GREEN, "check_z_red.py": RED }), env);
  t("最後一支才紅也擋", !!r.error && /check_z_red\.py/.test(r.error), JSON.stringify(r));

  r = pythonGate(fakeRepo({ "check_a.py": GREEN, "check_codex_mcp_live.py": RED, "live_x_verify.py": RED, "redteam_x.py": RED,
    "live_testnet_scenarios.py": RED, "check_x.js": "process.exit(1)" }), env);
  t("排除清單裡的、live_* / redteam* / 測試網腳本、.js 都不在這一組", !r.error && /1 支:1 綠/.test(r.summary || ""), JSON.stringify(r));

  r = pythonGate(fakeRepo({ "check_a.py": GREEN, "check_s.py": 'print("SKIP  api 不在旁邊")' }), env);
  t("整支 SKIP = 沒驗到 → 不放行", !!r.error && /整支 SKIP/.test(r.error), JSON.stringify(r));

  r = pythonGate(fakeRepo({ "check_a.py": GREEN }, { patch: [['RELEASE_DEPS = ("requests",', 'RELEASE_DEPS = ("blave_no_such_module_q",']] }), env);
  t("直譯器 import 不到依賴 → 不放行,也不退回別的 python(檢查在 _run_all.py,run_all.sh --release-gate 一樣擋)", !!r.error && /缺 blave_no_such_module_q/.test(r.error), JSON.stringify(r));

  r = pythonGate(fakeRepo({ "check_a.py": GREEN, "check_hang.py": "import time; time.sleep(30)" }, { patch: [["RELEASE_TIMEOUT = 600", "RELEASE_TIMEOUT = 1"]] }), env);
  t("逾時 → 不放行,點名那支", !!r.error && /check_hang\.py/.test(r.error) && /逾時 1 秒/.test(r.error), JSON.stringify(r));

  // repo 根有 .env(主目錄就有一份):clone 上沒有,測試讀不到
  const ENV_PROBE = 'import os, sys\nroot = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n'
    + 'sys.exit("FAIL .env 讀得到" if os.path.exists(os.path.join(root, ".env")) else 0)';
  { const repo = fakeRepo({ "check_env.py": ENV_PROBE, "../.gitignore": ".env\n" }, { extra: { ".env": "blave_api_key=CANARY\n" } });
    const clones = () => new Set(fs.readdirSync(os.tmpdir()).filter((n) => n.startsWith("blave-gate-")));
    const before = clones();
    r = pythonGate(repo, env);
    t("repo 根的 .env 不會被測試看到(閘門跑在 HEAD 的 clone 上)", !r.error, JSON.stringify(r));
    t("跑完 clone 收掉,repo 的 .env 原封不動", fs.readFileSync(path.join(repo, ".env"), "utf8") === "blave_api_key=CANARY\n" && [...clones()].every((n) => before.has(n))); }

  const ENV_LEAK = 'import os, sys\nbad = [k for k in os.environ if k in ("AWS_ACCESS_KEY_ID", "CSC_LINK", "GH_TOKEN", "BLAVE_S3_SECRET", "ANTHROPIC_API_KEY", "SOME_SECRET")]\n'
    + 'home = os.environ.get("BLAVE_HOME", "")\n'
    + 'sys.exit(f"FAIL 帶進來了 {bad} home={home} api={os.environ.get(\'BLAVE_API_DIR\')}" if bad or home == "/tmp/real-home" or not os.environ.get("BLAVE_API_DIR", "").endswith("api") else 0)';
  r = pythonGate(fakeRepo({ "check_leak.py": ENV_LEAK }), { ...env, AWS_ACCESS_KEY_ID: "x", CSC_LINK: "x", GH_TOKEN: "x", BLAVE_S3_SECRET: "x", ANTHROPIC_API_KEY: "x", SOME_SECRET: "x", BLAVE_HOME: "/tmp/real-home" });
  t("環境只留白名單:憑證、token 不帶;BLAVE_HOME 一律換成暫存;BLAVE_API_DIR 沒設就指 repo 旁邊的 api", !r.error, JSON.stringify(r));

  { const repo = fakeRepo({ "check_dirty.py": "" });
    fs.writeFileSync(path.join(repo, "tests", "check_dirty.py"), `open(${JSON.stringify(path.join(repo, "tests", "check_dirty.py"))}, "a").write("# x\\n")`);
    cp.execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--no-verify", "-am", "dirty"], { cwd: repo });
    r = pythonGate(repo, env);
    t("跑完 repo 的工作樹不乾淨(要打包的檔被改了)→ 不放行", !!r.error && /工作樹/.test(r.error), JSON.stringify(r)); }

  r = pythonGate(fakeRepo({ "check_long.py": 'import sys\nprint("FAIL  TC-40: matrix says paper")\nfor i in range(300): print("  pass", i)\nsys.exit(1)' }), env);
  t("紅的那支:尾巴之前的 FAIL 行也帶出來", !!r.error && /FAIL  TC-40/.test(r.error), (r.error || "").slice(0, 300));
  r = pythonGate(fakeRepo({ "check_part.py": 'print("PASS  x"); print("SKIP  no python3.10")' }), env);
  t("綠的但有段落 SKIP:放行,點名那支與原因", !r.error && /check_part\.py  段落 SKIP:no python3\.10/.test(r.summary || ""), JSON.stringify(r));
  r = pythonGate(fakeRepo({ "check_a.py": GREEN }), { ...env, PYTHON: path.join(os.tmpdir(), "no-such-python-" + process.pid) });
  t("PYTHON 指到不存在的檔 → 不放行", !!r.error && /不存在/.test(r.error), JSON.stringify(r));
  { const root = fakeRepo({ "check_a.py": GREEN }), e = { ...env }; delete e.PYTHON;
    r = pythonGate(root, e);
    t("沒設 PYTHON → 用 repo 的 .venv;沒有 .venv 就停", !!r.error && r.error.includes(path.join(root, ".venv", "bin", "python")), JSON.stringify(r)); }

  // 隨包直譯器(shell/vendor,gitignore)在 --shared clone 裡沒有:閘門從 repo(或 worktree 的主目錄)找到就帶 BLAVE_VENDOR_PYTHON 進去,
  // _run_all 的白名單放行;測試照舊用 tests/_vendor_python.find()(check_collect、check_collect_gate)。找不到就照樣紅,不放寬
  { const VENDOR_PROBE = 'import os, sys\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\nimport _vendor_python\n'
      + 'p = _vendor_python.find()\nsys.exit(0 if p and os.path.isfile(p) else "FAIL no bundled interpreter")';
    const vendorSrc = fs.readFileSync(path.join(__dirname, "_vendor_python.py"), "utf8");
    const withVendor = (root) => { const d = path.join(root, "shell", "vendor", "python-x64", "bin"); fs.mkdirSync(d, { recursive: true }); fs.symlinkSync(PY, path.join(d, "python3")); };
    const tests = { "check_vendor.py": VENDOR_PROBE, "_vendor_python.py": vendorSrc, "../.gitignore": "shell/vendor/\n" };
    const e = { ...env }; delete e.BLAVE_VENDOR_PYTHON;
    let root = fakeRepo(tests); withVendor(root);
    r = pythonGate(root, e);
    t("隨包直譯器在 repo 的 shell/vendor(沒進 git):--shared clone 上 --release-gate 照樣找得到", !r.error, JSON.stringify(r).slice(0, 600));
    root = fakeRepo(tests); withVendor(root);
    const wt = path.join(path.dirname(root), "wt");
    cp.execFileSync("git", ["worktree", "add", "-q", "--detach", wt], { cwd: root, stdio: "pipe" });
    r = pythonGate(wt, e);
    t("從 worktree 發:隨包直譯器在主目錄(git-common-dir 那一層)也找得到", !r.error, JSON.stringify(r).slice(0, 600));
    r = pythonGate(fakeRepo(tests), e);
    t("哪裡都沒有隨包直譯器:照樣紅(不放寬)", !!r.error && /check_vendor\.py/.test(r.error), JSON.stringify(r).slice(0, 300)); }

  // 真的排除清單:每一筆都對得到一支檔、每一筆都有理由;live_* / redteam* / 測試網腳本不在計畫裡
  const real = JSON.parse(cp.execFileSync(PY, ["-c", "import json, sys; sys.path.insert(0, sys.argv[1]); import _run_all as R; "
    + "print(json.dumps({'plan': R.plan([], True), 'ex': R.RELEASE_EXCLUDE, 'timeout': R.RELEASE_TIMEOUT}))", __dirname], { encoding: "utf8" }));
  t("真的清單:排除的每一支都存在、都寫了理由", Object.entries(real.ex).every(([n, why]) => fs.existsSync(path.join(__dirname, n)) && why.length > 10), JSON.stringify(real.ex));
  t("真的清單:只有 check_*.py,沒有 live_* / redteam* / 測試網腳本,排除的不在裡面", real.plan.length > 300 && real.plan.every((n) => /^check_.*\.py$/.test(n))
    && !real.plan.some((n) => n in real.ex), real.plan.length);
  t("每支逾時上限比最慢那支(check_first_signal_fuzz 單跑 275 秒)高", real.timeout >= 275 * 2, real.timeout);

  const src = fs.readFileSync(path.join(__dirname, "..", "shell", "tools", "release.js"), "utf8"), body = src.slice(src.indexOf("async function main()"));
  const at = (s) => body.indexOf(s);
  t("接線:閘門步驟裡跑 pythonGate,錯就 die;在打包之前", at("const py = pythonGate(REPO, process.env);") > at('step("閘門測試")') && at("if (py.error) die(py.error);") > at("const py = pythonGate(")
    && at("if (py.error) die(py.error);") < at('npm", ["run", "release"]'));
  t("接線:release.js 不自己組測試環境,交給 pythonGate 的白名單", /const py = pythonGate\(REPO, process\.env\);/.test(body));
} finally {
  for (const r of roots) fs.rmSync(r, { recursive: true, force: true });
}
console.log(red ? `\n${red} 紅` : "\nALL PASS");
process.exit(red ? 1 : 0);
