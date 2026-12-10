"""團隊主機的部署鎖(spec team-shared-host-mvp-2026-12-08 §6)。lib/deploy_lock.py 與 runtime/deploy_lock.py
逐字相同(runtime 自己的更新通道,可能配著較舊的 workspace;tests/check_deploy_lock.py 比對)。

整台一把:寫入類動作先拿,拿不到回 DEPLOY_LOCKED。閒置 IDLE_S 自動放開、每次寫入續期;單次持有到
MAX_HOLD_S 強制放開,同一人要重拿。鎖是協調用的,不是安全邊界:鎖檔在 state/,這台的使用者寫得到。

持有者以 uid 認;uid None = 建立者(指令沒帶 actor)。state_dir 預設是目前目錄下的 state/(跟 lib/guard 一樣),
runtime 傳絕對路徑。

SSH 用法(在 workspace 根目錄):
  python3 -m lib.deploy_lock acquire --uid <uid> --name-hex <名字的 UTF-8 hex>   拿到(或續期)印 ok;被別人拿著印拒收句、
                                                        結束碼 3。名字走 hex:使用者自填的字不進 shell 也不進腳本內文
  python3 -m lib.deploy_lock release --uid <uid>
  python3 -m lib.deploy_lock status
  python3 -m lib.deploy_lock backtest <策略檔.py> [參數…]   拿回測槽位(同時最多 BACKTEST_SLOTS 支),在這個行程裡跑那支檔
                                                        (跟 BLAVE_MODE=backtest python3 <策略檔.py> 一樣),跑完放開;沒槽位結束碼 3
不起子行程:runtime 的 agent_turn 會 import 這支(經 team_host),它的匯入圖裡不准有起行程的 code(tests/check_turn_stop.py)。
"""
import contextlib
import json
import math
import os
import runpy
import sys
import tempfile
import time
import unicodedata

try:
    import fcntl
except ImportError:  # Windows:團隊主機只在 Linux,這裡不做跨行程互斥
    fcntl = None

STATE_DIR = "state"
LOCK_NAME = "deploy_lock.json"
IDLE_S = 5 * 60
MAX_HOLD_S = 30 * 60
BACKTEST_SLOTS = 2
EXIT_REFUSED = 3
OWNER_LABEL = "建立者"
NAME_MAX = 20

_clock = time.time


class Locked(Exception):
    def __init__(self, holder, minutes):
        super().__init__(refusal(holder, minutes))
        self.holder = holder
        self.minutes = minutes


class SlotsBusy(Exception):
    pass


def clean_name(raw):
    """只留可見字元:空白類(Z*)當一個空格,控制、格式(含雙向覆寫、零寬字元)、孤立代理字元等 C* 丟掉;截 NAME_MAX 字。空的回 None。"""
    if not isinstance(raw, str):
        return None
    kept = "".join(" " if unicodedata.category(ch)[0] == "Z" else ch
                   for ch in raw if unicodedata.category(ch)[0] != "C")
    return " ".join(kept.split())[:NAME_MAX] or None


def label(uid, name):
    """拒收句裡的持有者:名字包成 JSON 字串(當資料);沒有名字時建立者寫「建立者」、成員寫 uid。"""
    if name:
        return json.dumps(name, ensure_ascii=False)
    return OWNER_LABEL if uid is None else f"uid {uid}"


def refusal(holder, minutes):
    return (f"DEPLOY_LOCKED: {label(holder.get('uid'), holder.get('name'))} 正在操作，請稍後再試"
            f"（約 {minutes} 分鐘後自動放開）")


def release_at(lock):
    return min(lock["renewed"] + IDLE_S, lock["since"] + MAX_HOLD_S)


def _path(state_dir):
    return os.path.join(state_dir or STATE_DIR, LOCK_NAME)


@contextlib.contextmanager
def _mutex(state_dir):
    os.makedirs(state_dir or STATE_DIR, exist_ok=True)
    if fcntl is None:
        yield
        return
    fd = os.open(_path(state_dir) + ".mutex", os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o666)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _read(state_dir):
    """沒有鎖檔或內容壞掉 = 沒人拿著;其他讀不到(權限等)照丟,拿鎖那邊就失敗、指令被拒。"""
    try:
        with open(_path(state_dir), encoding="utf-8") as f:
            lock = json.load(f)
    except (FileNotFoundError, ValueError):
        return None
    if not isinstance(lock, dict) or not all(isinstance(lock.get(k), (int, float)) for k in ("since", "renewed")):
        return None
    return lock


def _write(state_dir, lock):
    d = state_dir or STATE_DIR
    fd, tmp = tempfile.mkstemp(prefix=".deploy_lock.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(lock, f, ensure_ascii=False)
        os.replace(tmp, _path(state_dir))
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def _drop(state_dir):
    with contextlib.suppress(FileNotFoundError):
        os.remove(_path(state_dir))


def _live(lock, now):
    return lock is not None and now < release_at(lock)


def status(state_dir=None):
    """持有中的鎖 {uid, name, since, renewed, release_at};沒人拿著(或已過期)回 None。"""
    lock = _read(state_dir)
    if not _live(lock, _clock()):
        return None
    return {"uid": lock.get("uid"), "name": lock.get("name"), "since": lock["since"],
            "renewed": lock["renewed"], "release_at": release_at(lock)}


def acquire(state_dir, uid, name):
    """拿鎖或續期,回鎖的內容。別人拿著丟 Locked。持有滿 MAX_HOLD_S 的鎖不續期:同一人重拿,since 重算。"""
    now = _clock()
    name = clean_name(name)
    with _mutex(state_dir):
        lock = _read(state_dir)
        if _live(lock, now):
            if lock.get("uid") != uid:
                raise Locked(lock, max(1, math.ceil((release_at(lock) - now) / 60)))
            lock = dict(lock, name=name, renewed=now)
        else:
            lock = {"uid": uid, "name": name, "since": now, "renewed": now}
        _write(state_dir, lock)
        return lock


def release(state_dir=None, uid=None, force=False):
    """放開。force = 不管是誰拿著(建立者的〔強制放開〕、關團隊模式);否則只放自己的。回有沒有放掉一把持有中的鎖。"""
    with _mutex(state_dir):
        lock = _read(state_dir)
        if lock is None:
            _drop(state_dir)
            return False
        if not force and lock.get("uid") != uid:
            return False
        _drop(state_dir)
        return _live(lock, _clock())


@contextlib.contextmanager
def backtest_slot(state_dir=None):
    """同時最多 BACKTEST_SLOTS 支 SSH 回測。flock 跟著行程走:跑回測的行程結束(含被殺)槽位就回來。"""
    d = os.path.join(state_dir or STATE_DIR, "backtest_slots")
    os.makedirs(d, exist_ok=True)
    if fcntl is None:
        yield None
        return
    for i in range(BACKTEST_SLOTS):
        fd = os.open(os.path.join(d, f"slot-{i}"), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o666)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            continue
        try:
            yield i
        finally:
            os.close(fd)
        return
    raise SlotsBusy(f"BACKTEST_BUSY: 主機上已有 {BACKTEST_SLOTS} 支回測在跑，請稍後")


def main(argv):
    import argparse
    p = argparse.ArgumentParser(prog="python3 -m lib.deploy_lock")
    sub = p.add_subparsers(dest="op", required=True)
    a = sub.add_parser("acquire")
    a.add_argument("--uid", type=int, required=True)
    a.add_argument("--name-hex", default="")
    r = sub.add_parser("release")
    r.add_argument("--uid", type=int, required=True)
    sub.add_parser("status")
    b = sub.add_parser("backtest")
    b.add_argument("script")
    b.add_argument("script_args", nargs=argparse.REMAINDER)
    args = p.parse_args(argv)
    if args.op == "acquire":
        try:
            try:
                name = bytes.fromhex(args.name_hex).decode("utf-8", "replace")
            except ValueError:
                p.error("--name-hex must be hex")
            acquire(None, args.uid, name)
        except Locked as e:
            print(e)
            return EXIT_REFUSED
        print("ok")
        return 0
    if args.op == "release":
        release(None, args.uid)
        print("ok")
        return 0
    if args.op == "status":
        print(json.dumps(status(None), ensure_ascii=False))
        return 0
    try:
        with backtest_slot(None):
            # 沒設 BLAVE_MODE 時,lib/runner 把下單設定裡的策略當實盤 tick 跑(寫 state.json、對帳器照它下單)
            if not os.environ.get("BLAVE_MODE"):
                os.environ["BLAVE_MODE"] = "backtest"
            sys.argv = [args.script] + args.script_args
            sys.path[0] = os.path.dirname(os.path.abspath(args.script))
            runpy.run_path(args.script, run_name="__main__")
            return 0
    except SlotsBusy as e:
        print(e)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
