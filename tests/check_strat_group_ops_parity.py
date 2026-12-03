"""agent 改側欄資料夾的套用規則兩邊同一套(spec agent-strat-folders-2026-12-03 §8):電腦版主行程 shell/stratagent.js `applyOps`
(本機視角)與 api openclaw/agent_strategies.py `_apply_strat_group_ops`(雲端視角、機器端點)拿 tests/fixtures/strat_group_ops.json
同一組動作跑,結果要跟測資的 expect 一模一樣(新 id 用測資給的序列注入)。api 在 monorepo 旁邊(../api)或 BLAVE_API_DIR;
找不到只比電腦版那一份(同 check_handoff_dir_parity 的做法)。
跑法:python3 tests/check_strat_group_ops_parity.py
"""
import ast
import json
import os
import re
import secrets
import subprocess
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "strat_group_ops.json")
CASES = json.load(open(FIXTURE, encoding="utf-8"))["cases"]
red = 0


def t(name, ok, d=None):
    global red
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok or d is None else "  " + str(d)[:600]))
    red += 0 if ok else 1


def canon(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=True)


NODE = r"""
const { applyOps, OpsError } = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(process.argv[2], "utf8")).cases;
const out = cases.map((c) => {
  let i = 0; const mk = () => c.ids[i++];
  try { return { ok: applyOps(c.groups, c.ops, c.known, mk) }; }
  catch (e) { return e instanceof OpsError ? { error: e.code } : { crash: String(e) }; }
});
process.stdout.write(JSON.stringify(out));
"""
r = subprocess.run(["node", "-e", NODE, os.path.join(ROOT, "shell", "stratagent.js"), FIXTURE], capture_output=True, text=True)
t("node 跑得起來", r.returncode == 0, r.stderr)
shell = json.loads(r.stdout) if r.returncode == 0 else [None] * len(CASES)
t("測資有 %d 組、電腦版每組都有結果" % len(CASES), len(shell) == len(CASES) and len(CASES) >= 40)
for c, got in zip(CASES, shell):
    t("電腦版 " + c["name"], canon(got) == canon(c["expect"]), (got, c["expect"]))

api_dir = os.environ.get("BLAVE_API_DIR") or os.path.join(os.path.dirname(ROOT), "api")
api_file = os.path.join(api_dir, "openclaw", "agent_strategies.py")
if not os.path.exists(api_file):
    print("SKIP  api 不在旁邊(設 BLAVE_API_DIR 指到 api checkout),只比了電腦版那一份")
else:
    tree = ast.parse(open(api_file, encoding="utf-8").read())
    NEED_CONST = {"_SG_OPS_MAX", "_SG_KNOWN_MAX", "_SG_ID_CHARS", "_STRAT_ORDER_MAX", "_STRAT_ORDER_NAME_MAX_LEN",
                  "_STRAT_GROUP_FOLDERS_MAX", "_STRAT_GROUP_NAME_MAX_LEN"}
    body = [n for n in tree.body if (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                                      and n.targets[0].id in NEED_CONST)
            or (isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in ("_apply_strat_group_ops", "StratGroupOpsError"))]
    have = {n.targets[0].id if isinstance(n, ast.Assign) else n.name for n in body}
    t("api 切得出套用函式與它用到的常數", have == NEED_CONST | {"_apply_strat_group_ops", "StratGroupOpsError"}, sorted(have))
    ns = {"re": re, "secrets": secrets, "unicodedata": unicodedata}
    exec(compile(ast.Module(body=body, type_ignores=[]), "agent_strategies_slice", "exec"), ns)
    for c, mine in zip(CASES, shell):
        ids = iter(c["ids"])
        try:
            got = {"ok": ns["_apply_strat_group_ops"](c["groups"], c["ops"], c["known"], new_id=lambda: next(ids))}
        except ns["StratGroupOpsError"] as e:
            got = {"error": e.code}
        t("api 與電腦版相同 " + c["name"], canon(got) == canon(c["expect"]) == canon(mine), (got, mine))

print("\n%s" % ("ALL PASS" if not red else "%d FAILED" % red))
sys.exit(1 if red else 0)
