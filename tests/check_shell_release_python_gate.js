// shell/tools/release.js 的 Python 閘門(pythonGate → tests/_run_all.py --release-gate):一支 Python 測試紅就不准發。
// 用假的 repo(真的 _run_all.py 複本 + 假測試 + 假的 requests / pandas / numpy)跑真的 pythonGate,不碰真的 tests/。
// 跑法:node tests/check_shell_release_python_gate.js(要有 python3;不起 Electron)
const fs = require("fs"), os = require("os"), path = require("path"), cp = require("child_process");
const { pythonGate } = require("../shell/tools/release.js");
let red = 0; const t = (n, ok, why) => { console.log((ok ? "PASS  " : "FAIL  ") + n + (ok || !why ? "" : "\n      " + String(why).slice(0, 2000))); if (!ok) red++; };

const PY = cp.execFileSync("python3", ["-c", "import sys; print(sys.executable)"], { encoding: "utf8" }).trim();
const roots = [];
const fakeRepo = (tests, mods = { requests: "", pandas: "", numpy: "" }) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "pygate-")); roots.push(root);
  fs.mkdirSync(path.join(root, "tests"));
  fs.copyFileSync(path.join(__dirname, "_run_all.py"), path.join(root, "tests", "_run_all.py"));
  for (const [n, src] of Object.entries(tests)) fs.writeFileSync(path.join(root, "tests", n), src);
  for (const [m, src] of Object.entries(mods)) fs.writeFileSync(path.join(root, m + ".py"), src);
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

  r = pythonGate(fakeRepo({ "check_a.py": GREEN }, { requests: 'raise ImportError("no requests here")', pandas: "", numpy: "" }), env);
  t("直譯器 import 不到 requests → 不放行,也不退回別的 python", !!r.error && /缺 requests/.test(r.error), JSON.stringify(r));
  r = pythonGate(fakeRepo({ "check_a.py": GREEN }), { ...env, PYTHON: path.join(os.tmpdir(), "no-such-python-" + process.pid) });
  t("PYTHON 指到不存在的檔 → 不放行", !!r.error && /不存在/.test(r.error), JSON.stringify(r));
  { const root = fakeRepo({ "check_a.py": GREEN }), e = { ...env }; delete e.PYTHON;
    r = pythonGate(root, e);
    t("沒設 PYTHON → 用 repo 的 .venv;沒有 .venv 就停", !!r.error && r.error.includes(path.join(root, ".venv", "bin", "python")), JSON.stringify(r)); }

  // 真的排除清單:每一筆都對得到一支檔、每一筆都有理由;live_* / redteam* / 測試網腳本不在計畫裡
  const real = JSON.parse(cp.execFileSync(PY, ["-c", "import json, sys; sys.path.insert(0, sys.argv[1]); import _run_all as R; "
    + "print(json.dumps({'plan': R.plan([], True), 'ex': R.RELEASE_EXCLUDE, 'timeout': R.RELEASE_TIMEOUT}))", __dirname], { encoding: "utf8" }));
  t("真的清單:排除的每一支都存在、都寫了理由", Object.entries(real.ex).every(([n, why]) => fs.existsSync(path.join(__dirname, n)) && why.length > 10), JSON.stringify(real.ex));
  t("真的清單:只有 check_*.py,沒有 live_* / redteam* / 測試網腳本,排除的不在裡面", real.plan.length > 300 && real.plan.every((n) => /^check_.*\.py$/.test(n))
    && !real.plan.some((n) => n in real.ex), real.plan.length);
  t("每支逾時上限比最慢那支(182 秒)高", real.timeout >= 182 * 1.5, real.timeout);

  const src = fs.readFileSync(path.join(__dirname, "..", "shell", "tools", "release.js"), "utf8"), body = src.slice(src.indexOf("async function main()"));
  const at = (s) => body.indexOf(s);
  t("接線:閘門步驟裡跑 pythonGate,錯就 die;在打包之前", at("const py = pythonGate(REPO, pyEnv);") > at('step("閘門測試")') && at("if (py.error) die(py.error);") > at("const py = pythonGate(")
    && at("if (py.error) die(py.error);") < at('npm", ["run", "release"]'));
  t("接線:給測試的環境拿掉 AWS / Apple 簽章 / BLAVE_MAC_ 憑證", /if \(\/\^AWS_\|\^APPLE_\|\^BLAVE_MAC_\/\.test\(k\)\) delete pyEnv\[k\]/.test(body));
} finally {
  for (const r of roots) fs.rmSync(r, { recursive: true, force: true });
}
console.log(red ? `\n${red} 紅` : "\nALL PASS");
process.exit(red ? 1 : 0);
