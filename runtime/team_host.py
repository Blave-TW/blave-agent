"""團隊主機的機器端(spec team-shared-host-mvp-2026-12-08 §3.6):指令的操作者。

api 對團隊主機排進佇列的每一個指令都填 `team: true` 與 `actor: {uid, name}`(覆蓋客戶端送的)。
這裡在分派器外面包一層:團隊指令先在 state/audit.jsonl 記一行 `team_command`(誰送了哪個指令),
分派期間這條執行緒落的事件帶 `actor_name`。單人主機的指令(沒帶 `team: true`)原樣交給分派器,
audit、事件逐位元組照舊。

操作者名字是使用者自己填的字:只留可見字元、截 20 字;進 agent 脈絡或拒收句一律用 deploy_lock.label() 包成
JSON 字串,當資料、不當指令。

部署鎖(§6):api 開團隊主機時送 `team_mode {on: true, owner?: {uid, name}}`,機器寫 state/team_mode.json。
團隊模式開著,每個指令都過這層,不管有沒有帶 actor(web、TG、App 舊路徑沒帶 = 建立者)。LOCK_POLICY 是
"lock" 的指令先拿鎖(runtime/deploy_lock.py),拿不到回 DEPLOY_LOCKED;`amounts`、`execution`、`allocations`
另要帶 `team_config_version`,等於目前設定的內容雜湊(manager/portfolio_config.json＋amounts.ui.json)才存,
ack 帶回存完的雜湊。用內容雜湊,任何寫設定的路徑(回合的 manager.py --apply、換綁、刪策略、SSH 改檔)都算到。
這些檢查只在這層:command_listener 自己呼叫的內部存檔(第一次綁定)不經分派器。
"""
import hashlib
import json
import os
import re
import time

import atomic_file
import deploy_lock
import events

TEAM_MODE_FILE = "team_mode.json"
LAST_SAVE_FILE = "team_last_save.json"
CONFIG_FILES = ("portfolio_config.json", "amounts.ui.json")  # workspace/manager/ 底下
VERSIONED = ("amounts", "execution", "allocations")

# 團隊主機上每個指令拿不拿部署鎖。沒列的一律拿(LOCK_DEFAULT);tests/check_deploy_lock_policy.py 要求
# command_listener.HANDLERS 每個鍵都列在這裡。"free" 的理由:
#   安全方向(暫停、平倉、繼續暫停)不能被別人的鎖卡住;平台自己的控制指令;唯讀探測;
#   報告排程與統計(不影響下單與策略組合);個人化設定。
LOCK_DEFAULT = "lock"
LOCK_POLICY = {
    "halt": "free", "close_all": "free", "close_then_unbind": "free", "downtime_hold": "free",
    "team_mode": "free", "deploy_lock_release": "free",
    "retest_accounts": "free", "restart_reconciler": "free", "book_account_confirm": "free",
    "capital_probe": "free", "president_probe": "free", "sinopac_probe": "free",
    "report_pause": "free", "report_resume": "free", "report_run_now": "free", "report_delete": "free",
    "report_edit_pending": "free", "stats_refresh": "free", "signal_preview": "free",
    "preferences_set": "free", "reply_lang_set": "free", "tz_set": "free", "telegram_reset": "free",
    "resume": "lock", "resume_wait": "lock", "amounts": "lock", "execution": "lock",
    "credentials": "lock", "credentials_remove": "lock", "account_rename": "lock",
    "delete_strategy": "lock", "rename_strategy": "lock", "version_restore": "lock",
    "strategy_import": "lock", "strategy_export": "lock",
    "manage_optimize": "lock", "manage_backtest": "lock", "manage_cancel": "lock",
    "workspace_update": "lock",
    "capital_setup": "lock", "capital_pfx_key": "lock", "capital_pfx": "lock", "capital_finish": "lock",
    "president_setup": "lock", "president_pfx_key": "lock", "president_pfx": "lock",
    "president_pfx_local": "lock", "president_host": "lock", "president_test_order": "lock",
    "president_finish": "lock",
    "sinopac_setup": "lock", "sinopac_pfx_key": "lock", "sinopac_pfx": "lock", "sinopac_sim_test": "lock",
    "sinopac_finish": "lock",
    "president_local": "lock", "capital_local": "lock", "touchance_local": "lock", "sinopac_local": "lock",
    "fubon_local": "lock",
    # Hyperliquid connect: keygen writes the credential store; confirm_now only wakes the confirm thread
    "hyperliquid_keygen": "lock", "hyperliquid_confirm_now": "free", "hyperliquid_local": "lock",
}

_ack_extra = {}


clean_name = deploy_lock.clean_name


def actor_of(command):
    """None = 單人主機的指令。團隊指令回 {"uid", "name"};沒帶 actor(或形狀不對)= 建立者,uid 為 None。"""
    if command.get("team") is not True:
        return None
    a = command.get("actor")
    if isinstance(a, dict):
        uid = a.get("uid")
        if isinstance(uid, int) and not isinstance(uid, bool) and uid > 0:
            return {"uid": uid, "name": clean_name(a.get("name"))}
    return {"uid": None, "name": None}


def _audit(state_dir, event, **fields):
    """同 lib/guard.audit 的形狀(ts 是 UTC ISO 字串)。寫不進去只記 log,不擋指令。"""
    try:
        line = json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
                           "event": event, **fields})
        os.makedirs(state_dir, exist_ok=True)
        atomic_file.append_line(os.path.join(state_dir, "audit.jsonl"), line + "\n")
    except OSError as e:
        print(f"[team_host] audit {event} not written: {type(e).__name__}", flush=True)


def _read(path):
    try:
        doc = atomic_file.load_json(path, encoding="utf-8")
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def team_mode(state_dir):
    """團隊模式開著回 state/team_mode.json 的內容(含 owner_uid、owner_name),關著回 None。"""
    doc = _read(os.path.join(state_dir, TEAM_MODE_FILE))
    return doc if doc and doc.get("on") is True else None


def cmd_team_mode(state_dir, args):
    on = args.get("on")
    if not isinstance(on, bool):
        raise ValueError("team_mode needs on: true|false")
    path = os.path.join(state_dir, TEAM_MODE_FILE)
    if not on:
        if os.path.exists(path):
            os.remove(path)
        deploy_lock.release(state_dir, force=True)
        return "team_mode off"
    owner = args.get("owner") if isinstance(args.get("owner"), dict) else {}
    uid = owner.get("uid")
    doc = {"on": True, "owner_uid": uid if isinstance(uid, int) and not isinstance(uid, bool) and uid > 0 else None,
           "owner_name": clean_name(owner.get("name")), "at": int(time.time())}
    os.makedirs(state_dir, exist_ok=True)
    with atomic_file.replacing(path, encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    return "team_mode on"


def cmd_deploy_lock_release(state_dir, args):
    """建立者的〔強制放開〕(`team/lock/release`):不管誰拿著都放。"""
    return "released" if deploy_lock.release(state_dir, force=True) else "not held"


def handlers(state_dir):
    return {"team_mode": lambda args: cmd_team_mode(state_dir, args),
            "deploy_lock_release": lambda args: cmd_deploy_lock_release(state_dir, args)}


def config_hash(state_dir):
    """設定的內容雜湊:workspace/manager/ 的 CONFIG_FILES,沒有的檔算一個固定記號。讀不到(權限等)照丟。"""
    h = hashlib.sha256()
    manager = os.path.join(os.path.dirname(state_dir), "manager")
    for name in CONFIG_FILES:
        try:
            data = atomic_file.read_bytes(os.path.join(manager, name))
        except FileNotFoundError:
            data = None
        h.update(name.encode() + (b"\0-" if data is None else b"\0+" + hashlib.sha256(data).digest()))
    return h.hexdigest()[:16]


def _client_version(args):
    cv = args.get("team_config_version")
    if isinstance(cv, str) and 0 < len(cv) <= 64 and all(c in "0123456789abcdef" for c in cv):
        return cv
    return None


def _check_version(state_dir, args, actor):
    cv = _client_version(args)
    if cv is None:
        raise RuntimeError("UPDATE_APP: 這台是團隊主機，存設定要先更新電腦版")
    cur = config_hash(state_dir)
    if cv == cur:
        return cur
    last = _read(os.path.join(state_dir, LAST_SAVE_FILE)) or {}
    if last.get("after") == cur and last.get("before") == cv and last.get("by_uid") == actor["uid"]:
        return cur  # 自己上一次存檔的 ack 還沒回到畫面(連點兩下):不算被別人改過
    if last.get("after") == cur:
        raise RuntimeError(f"CONFIG_CHANGED: 設定已被 {deploy_lock.label(last.get('by_uid'), last.get('by_name'))}"
                           f" 改過，請重新載入")
    raise RuntimeError("CONFIG_CHANGED: 設定已被改過，請重新載入")


def _gate(state_dir, cmd, args, actor):
    """回 (新拿到鎖了沒, 存檔前的設定雜湊或 None)。"""
    if LOCK_POLICY.get(cmd, LOCK_DEFAULT) != "lock":
        return False, None
    before = _check_version(state_dir, args, actor) if cmd in VERSIONED else None
    held = deploy_lock.status(state_dir)
    try:
        deploy_lock.acquire(state_dir, actor["uid"], actor["name"])
    except deploy_lock.Locked as e:
        raise RuntimeError(str(e))
    return held is None or held.get("uid") != actor["uid"], before


def _record_save(state_dir, actor, before):
    after = config_hash(state_dir)
    with atomic_file.replacing(os.path.join(state_dir, LAST_SAVE_FILE), encoding="utf-8") as f:
        json.dump({"by_uid": actor["uid"], "by_name": actor["name"], "before": before, "after": after,
                   "at": int(time.time())}, f, ensure_ascii=False)
    return after


def _resolve(actor, mode):
    """沒帶 actor 的(或團隊模式下沒帶 team 的舊路徑)= 建立者;團隊模式記得建立者是誰就用他的 uid 與名字。"""
    if actor is None or actor["uid"] is None:
        if mode:
            return {"uid": mode.get("owner_uid"), "name": mode.get("owner_name")}
        return {"uid": None, "name": None}
    return actor


def dispatch(command, plain, state_dir):
    """command_listener.dispatch 的外層。plain = 原本的分派器。"""
    mode = team_mode(state_dir)
    actor = actor_of(command)
    if actor is None and mode is None:
        return plain(command)
    actor = _resolve(actor, mode)
    cmd = command.get("cmd")
    args = command.get("args") if isinstance(command.get("args"), dict) else {}
    fields = {"cmd": cmd, "id": command.get("id"), "actor_uid": actor["uid"], "actor_name": actor["name"]}
    try:
        fresh, before = _gate(state_dir, cmd, args, actor)
    except RuntimeError as e:
        _audit(state_dir, "team_command", **fields, refused=str(e).split(":", 1)[0])
        raise
    _audit(state_dir, "team_command", **fields)
    events.set_actor(actor["name"])
    try:
        result = plain(command)
    except Exception:
        if fresh:  # 這個指令才拿到的鎖,指令自己失敗(參數不對等)就還回去,別人不必白等 5 分鐘
            deploy_lock.release(state_dir, uid=actor["uid"])
        raise
    finally:
        events.set_actor(None)
    if before is not None:
        try:
            after = _record_save(state_dir, actor, before)
        except OSError as e:
            print(f"[team_host] last save not recorded: {type(e).__name__}", flush=True)
        else:
            if command.get("id") not in (None, "?"):
                _ack_extra[command["id"]] = {"team_config_version": after}
    return result


def ack_extra(cmd_id):
    """這個指令的 ack 要多帶的欄位(存檔後的 team_config_version);單人主機一律 {}。"""
    return _ack_extra.pop(cmd_id, {})


def report_fields(state_dir):
    """portfolio 回報多帶的欄位;團隊模式關著回 {}(單人主機的回報不變)。"""
    if team_mode(state_dir) is None:
        return {}
    try:  # 回報不能因為讀不到檔而失敗;拿鎖、存檔那邊照樣會拒
        lock, version = deploy_lock.status(state_dir), config_hash(state_dir)
    except OSError as e:
        print(f"[team_host] deploy lock / config unreadable: {type(e).__name__}", flush=True)
        lock, version = None, None
    return {"team_host": True, "deploy_lock": lock, "team_config_version": version}


_TURN_EDIT_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
_APPLY_RE = re.compile(r"manager\.py\b[^\n]*--apply\b")


def turn_lock_denial(state_dir, workspace, tool_name, tool_input, cmd):
    """雲端回合(只有建立者開)的 PreToolUse:寫 strategies/、manager/,或跑 manager.py --apply 前以建立者拿鎖。
    回 None = 放行(含團隊模式關著、不是寫入);被成員拿著回拒絕理由(給模型看,英文,持有者名字是資料)。"""
    mode = team_mode(state_dir)
    if mode is None:
        return None
    writes = False
    if tool_name in _TURN_EDIT_TOOLS:
        path = (tool_input or {}).get("file_path") or (tool_input or {}).get("notebook_path")
        if isinstance(path, str) and path:
            full = os.path.realpath(os.path.join(workspace, path))
            for sub in ("strategies", "manager"):
                root = os.path.realpath(os.path.join(workspace, sub))
                if full == root or full.startswith(root + os.sep):
                    writes = True
    elif isinstance(cmd, str) and _APPLY_RE.search(cmd):
        writes = True
    if not writes:
        return None
    owner = _resolve(None, mode)
    try:
        deploy_lock.acquire(state_dir, owner["uid"], owner["name"])
    except OSError as e:
        return (f"Refused by the Blave runtime — this is a team machine and its deploy lock could not be read "
                f"({type(e).__name__}), so changing strategies/ or manager/ is not safe right now. Tell the user "
                f"plainly; do not look for another way to make the change.")
    except deploy_lock.Locked as e:
        who = deploy_lock.label(e.holder.get("uid"), e.holder.get("name"))
        return (f"Refused by the Blave runtime — this is a team machine and the team member {who} holds its "
                f"deploy lock (it frees itself in about {e.minutes} min). Changing strategies/ or manager/ or "
                f"applying the manager now would overwrite their work. Tell the user who holds it and to try "
                f"again later; do not look for another way to make the change.")
    return None
