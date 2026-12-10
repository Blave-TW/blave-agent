"""部署鎖的指令分類(spec team-shared-host-mvp-2026-12-08 §6.3、稽核 M6):command_listener.HANDLERS 每個鍵都要
在 runtime/team_host.LOCK_POLICY 裡,值只能是 "lock" 或 "free";沒列的預設拿鎖。

  1. 列舉 HANDLERS(含群益、統一、永豐開通指令與電腦版本機指令),缺一個就 fail;表裡多出 HANDLERS 沒有的也 fail。
  2. spec 指名的分類逐一對:安全方向(halt、close_all、close_then_unbind、downtime_hold)、平台控制、唯讀探測、
     report_*、個人化設定是 free;存設定、金鑰、策略檔、管理回測、更新雲端主機、開通指令是 lock。
  3. 沒列的指令一律拿鎖(LOCK_DEFAULT)。

api `CLOUD_COMMANDS` 對到這張表的檢查在 api 那邊(L2)。
Run: cd blave-agent && .venv/bin/python tests/check_deploy_lock_policy.py
"""
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="lock-policy-")
os.environ.update({"BLAVE_AGENT_WORKSPACE": os.path.join(BASE, "workspace"), "BLAVE_AGENT_BASE": BASE,
                   "BLAVE_AGENT_STATE": os.path.join(BASE, "state")})
os.environ.pop("BLAVE_PROXY_TOKEN", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.modules.setdefault("claude_agent_sdk", types.ModuleType("claude_agent_sdk"))
import command_listener as cl  # noqa: E402
import team_host  # noqa: E402

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


P = team_host.LOCK_POLICY
keys = set(cl.HANDLERS)
check(len(keys) >= 50, f"列舉到 HANDLERS({len(keys)} 個;太少 = 列舉壞了)")
missing = sorted(keys - set(P))
check(not missing, f"HANDLERS 每個鍵都有分類(沒分類的:{missing})")
stale = sorted(set(P) - keys)
check(not stale, f"表裡沒有 HANDLERS 不存在的鍵(多出來的:{stale})")
bad = sorted(k for k, v in P.items() if v not in ("lock", "free"))
check(not bad, f"值只能是 lock／free({bad})")

FREE = ("halt", "close_all", "close_then_unbind", "downtime_hold", "deploy_lock_release", "team_mode",
        "retest_accounts", "restart_reconciler", "book_account_confirm", "capital_probe", "president_probe",
        "sinopac_probe", "report_pause", "report_resume", "report_run_now", "report_delete",
        "report_edit_pending", "stats_refresh", "preferences_set", "reply_lang_set", "tz_set", "telegram_reset")
LOCK = ("amounts", "execution", "credentials", "credentials_remove", "strategy_import", "strategy_export",
        "delete_strategy", "rename_strategy", "version_restore", "resume", "resume_wait", "manage_optimize",
        "manage_backtest", "manage_cancel", "workspace_update", "president_test_order", "sinopac_sim_test")
for k in FREE:
    check(P.get(k) == "free", f"{k} 不拿鎖")
for k in LOCK:
    check(P.get(k) == "lock", f"{k} 拿鎖")
connect = [n for mod in (cl.capital_connect, cl.president_connect, cl.sinopac_connect) for n in mod.COMMANDS]
check(len(connect) == 19, f"群益、統一、永豐開通指令共 19 個({len(connect)})")
check(all(P.get(n) == ("free" if n.endswith("_probe") else "lock") for n in connect),
      "開通指令除了三支 *_probe 唯讀探測,都拿鎖")
check(team_host.LOCK_DEFAULT == "lock" and P.get("allocations") is None,
      "沒列的指令(例:多帳戶的 allocations)預設拿鎖")

print(f"\n{'PASS' if not fails else f'FAILED ({fails})'}")
sys.exit(1 if fails else 0)
