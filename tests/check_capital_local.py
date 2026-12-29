"""群益 on the desktop app (runtime/capital_local.py + lib/capital_vault's in-memory path + the
local_daemon / command_listener wiring) — no network, no broker, no Windows, no COM.

  1. seal: a bundle sealed by shell/capital_local.js (node) opens here; 統一's key does not open it,
     a flipped byte / garbage → SEAL_INVALID
  2. shape: the ID is 身分證 / 居留證 format, the password 1–64 chars without a line break
  3. bind: .env gets exactly the two sentinels (empty id, vault:<fingerprint>), the real values stay
     in memory only (no vault file); a 群益 write that did not come from this step is refused
  4. the lib: a child with the line resolves id + password from it; a line from another binding
     (fingerprint mismatch) or none at all never logs in; the cloud vault path is unchanged
  5. the reconciler's one line carries both venues' keys; each vault picks only its own; a 全部平倉
     child gets one such line per vault that has secrets, whichever vault reads first
  6. probe: the worker's --once result → the status' probe section; 300 blocks these credentials,
     the next probe is refused (PW_RECHECK_NEEDED) until a new password is bound; 307 + after_unlock
     grants the one retry
  7. worker: never restarted after a refused login (exit 3), restarted otherwise; local_tick marks it
     LOGIN_FAILED:<state>; capital_worker exits 3 only on the desktop
  8. unbind: worker stopped, secrets dropped, probe / worker sections back to idle
  9. dispatch: refused off the desktop and off Windows; capital_local is a local-only daemon command
 10. setup: only the 11 pinned SKCOM files are installed, each hash-checked (old and re-packed zip both
     accepted; a changed / missing / doubled file → skcom:changed, a download failure → skcom:net); a zip
     member that climbs out of the extraction dir is refused

Run: cd blave-agent && /usr/bin/python3 tests/check_capital_local.py  (needs `cryptography` and node)
     Use /usr/bin/python3: blave-agent/.venv has no `cryptography`, so there the whole file SKIPs and exits 0
     (nothing checked).
"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest.mock as um
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="capllocal-")
WS = os.path.join(BASE, "workspace")
for d in ("lib", "state", "manager"):
    os.makedirs(os.path.join(WS, d))
with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
    f.write("{}")
for name in ("capital_vault.py", "capital_worker.py", "order_capital.py", "president_vault.py", "guard.py",
             "winreplace.py", "__init__.py"):
    src = os.path.join(ROOT, "lib", name)
    if os.path.exists(src):
        shutil.copy(src, os.path.join(WS, "lib"))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["BLAVE_AGENT_LOCAL"] = "1"
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, WS)
os.chdir(WS)
import capital_connect as cc  # noqa: E402
import capital_local as capl  # noqa: E402
import command_listener as cl  # noqa: E402
import local_daemon as ld  # noqa: E402
import president_connect as pc  # noqa: E402

cl._sync_strategy_crons = lambda names: None
fails = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {detail}"))
    if not cond:
        fails.append(name)


def code_of(fn):
    try:
        fn()
    except Exception as e:
        return str(e).split(":", 1)[0]
    return None


try:
    cc._crypto()
except ValueError:
    print("SKIP  cryptography not installed in this python (run with /usr/bin/python3)")
    sys.exit(0)

SECRET = "e" * 64
capl.set_seal_key(SECRET)
pc.set_seal_key(SECRET)
NODE = shutil.which("node")
ID, PW = "A123456789", "trade-pw"


def node_seal(obj, module="capital_local"):
    js = (f"const L=require({json.dumps(os.path.join(ROOT, 'shell', module + '.js'))});"
          f"process.stdout.write(L.sealFor({json.dumps(SECRET)}, {json.dumps(obj)}))")
    return subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=60).stdout


# 1. seal
if NODE:
    blob = node_seal({"id": ID, "pw": PW})
    check("1 node 封的那包這裡打得開", capl.open_sealed(blob) == {"id": ID, "pw": PW})
    check("1 統一的金鑰打不開群益的包、群益的打不開統一的", code_of(lambda: pc.open_sealed(blob)) == "SEAL_INVALID"
          and code_of(lambda: capl.open_sealed(node_seal({"a": 1}, "president_local"))) == "SEAL_INVALID")
    raw = bytearray(base64.b64decode(blob))
    raw[20] ^= 1
    check("1 改一個 byte / 亂碼 → SEAL_INVALID", code_of(lambda: capl.open_sealed(base64.b64encode(bytes(raw)).decode())) == "SEAL_INVALID"
          and code_of(lambda: capl.open_sealed("!!")) == "SEAL_INVALID")
else:
    print("SKIP  1 (node not found)")


def seal_py(obj):
    import secrets as _s
    iv = _s.token_bytes(12)
    ct = cc._crypto()["AESGCM"](capl._LOCAL["key"]).encrypt(iv, json.dumps(obj).encode(), capl._SEAL_AAD)
    return base64.b64encode(iv + ct).decode()


# 2. shape
check("2 身分證 / 居留證格式", capl._bundle({"id": ID, "pw": PW}) == {"id": ID, "pw": PW}
      and capl._bundle({"id": "AC12345678", "pw": PW})["id"] == "AC12345678")
check("2 壞的身分證 / 密碼 → BAD_ID / BAD_PW", code_of(lambda: capl._bundle({"id": "a123456789", "pw": PW})) == "BAD_ID"
      and code_of(lambda: capl._bundle({"id": ID, "pw": "a\nb"})) == "BAD_PW" and code_of(lambda: capl._bundle({"id": ID, "pw": "x" * 65})) == "BAD_PW")

# 3. bind
envp = os.path.join(WS, ".env")
cl.LOCAL_OPEN_VENUES = frozenset(cl.LOCAL_OPEN_VENUES | {"CAPITAL"})   # = local_daemon at start
check("3 不是 bind 那一步寫的群益(聊天綁定、別的寫法)→ NOT_CHECKED,.env 沒動",
      code_of(lambda: cl._cmd_credentials({"env": {"capital_api_key": "", "capital_password": "vault:0123456789abcdef"}})) == "NOT_CHECKED"
      and not os.path.exists(envp))
cl.LOCAL_OPEN_VENUES = frozenset(cl.LOCAL_OPEN_VENUES | {"CAPITAL"})
capl.IS_WINDOWS = True
capl._LOCAL["pending"] = {"id": ID, "pw": PW}
good = capl._bound_env({"id": ID, "pw": PW})
check("3 bind 閘:多一行、密碼指紋不同、身分證不是空的 → 都 NOT_CHECKED;剛好那兩行才放行",
      code_of(lambda: capl.local_bind_gate(dict(good, capital_id=""))) == "NOT_CHECKED"
      and code_of(lambda: capl.local_bind_gate(dict(good, capital_password="vault:" + cc.vault_fingerprint(ID, "x")))) == "NOT_CHECKED"
      and code_of(lambda: capl.local_bind_gate(dict(good, capital_api_key=ID))) == "NOT_CHECKED"
      and code_of(lambda: capl.local_bind_gate({k.upper(): v for k, v in good.items()})) is None)
capl._LOCAL["pending"] = None
pushes, respawned = [], []
capl._LOCAL["on_secrets"] = lambda: respawned.append(1)
capl._bind({"id": ID, "pw": PW}, lambda: pushes.append(1))
check("3 bind 之後重起對帳器(它的那一行是起來時給的)", respawned == [1])
capl._LOCAL["on_secrets"] = None
env_txt = open(envp).read()
fp = cc.vault_fingerprint(ID, PW)
check("3 .env 只有兩行 sentinel(身分證空、密碼是指紋),沒有明文", f"capital_password=vault:{fp}" in env_txt and ID not in env_txt and PW not in env_txt
      and any(l.split("=", 1)[0].casefold() == "capital_api_key" and l.split("=", 1)[1] == "" for l in env_txt.splitlines()), env_txt)
check("3 .env 這兩行(身分證是空值)照樣認得是綁了群益(帳戶列、補交、解綁都靠它)", "CAPITAL" in cl._venue_cred_ids(env_txt.splitlines()), cl._venue_cred_ids(env_txt.splitlines()))
check("3 沒有 vault 檔;秘密只在記憶體", not os.path.exists(os.path.join(BASE, "credentials", "capital_vault.json")) and capl.secrets() == {"capital_api_key": ID, "capital_password": PW})
check("3 status 沒有身分證 / 密碼", ID not in json.dumps(capl.read_status()) and PW not in json.dumps(capl.read_status()))
check("3 secrets:別組帳密 → REBOUND", code_of(lambda: capl.local_dispatch({"op": "secrets", "sealed": seal_py({"id": ID, "pw": "other"})}, None)) == "REBOUND")
check("3 secrets:同一組 → 收", capl.local_dispatch({"op": "secrets", "sealed": seal_py({"id": ID, "pw": PW})}, None) == {"secrets": "ok"})

# 3b. while 群益 is bound only the password may change: another login is refused with everything as it was
other = {"op": "bind", "sealed": seal_py({"id": "B223456789", "pw": PW})}
passed = lambda job, cleanup=None: (cleanup(), "taken")[1]  # noqa: E731  (the step is not run, only let through)
with um.patch.object(cc, "lib_supports_vault", lambda: True):
    was = (open(envp).read(), dict(capl.secrets()), json.dumps(capl.read_status()))
    check("3b 綁著的時候換另一個身分證 → ID_CHANGED,.env、秘密、狀態都沒動",
          code_of(lambda: capl.local_dispatch(other, passed)) == "ID_CHANGED"
          and was == (open(envp).read(), dict(capl.secrets()), json.dumps(capl.read_status())))
    check("3b 同一個身分證、新密碼 → 收", capl.local_dispatch({"op": "bind", "sealed": seal_py({"id": ID, "pw": "n"})}, passed) == "taken")
    # what the daemon was never handed (or cannot read) tells no ID number: only the very pair .env holds is taken
    kept_secrets, capl._LOCAL["secrets"] = capl._LOCAL["secrets"], None
    was = open(envp).read()
    for who, login in (("別的身分證", "B223456789"), ("同一個身分證、新密碼", ID)):
        check(f"3b 讀不到存著的帳密,{who} → ID_UNREADABLE,.env 沒動", code_of(lambda login=login: capl.local_dispatch(
            {"op": "bind", "sealed": seal_py({"id": login, "pw": "n"})}, passed)) == "ID_UNREADABLE" and open(envp).read() == was)
    check("3b 讀不到存著的帳密,跟 .env 綁的是同一組 → 收", capl.local_dispatch({"op": "bind", "sealed": seal_py({"id": ID, "pw": PW})}, passed) == "taken")
    capl._LOCAL["secrets"] = {"id": "B223456789", "pw": "older"}
    check("3b daemon 手上的不是 .env 綁的那組 → 一樣 ID_UNREADABLE", code_of(lambda: capl.local_dispatch(other, passed)) == "ID_UNREADABLE")
    capl._LOCAL["secrets"] = None
    capl.local_dispatch({"op": "secrets", "sealed": seal_py({"id": ID, "pw": PW})}, None)
    check("3b app 把存著的那組交來之後:同一個身分證的新密碼照收、別的身分證 ID_CHANGED",
          capl.local_dispatch({"op": "bind", "sealed": seal_py({"id": ID, "pw": "n"})}, passed) == "taken"
          and code_of(lambda: capl.local_dispatch(other, passed)) == "ID_CHANGED")
    capl._LOCAL["secrets"] = None

    def locked(*_a, **_k):
        raise PermissionError("held")

    with um.patch.object(cc.atomic_file, "read_bytes", locked):
        check("3b .env 讀不到不當成沒連接:不收", code_of(lambda: capl.local_dispatch(other, passed)) is not None)
    capl._LOCAL["secrets"] = kept_secrets
    os.replace(envp, envp + ".kept")
    check("3b .env 已經沒有群益 → 別的身分證照收", capl.local_dispatch(other, passed) == "taken")
    os.replace(envp + ".kept", envp)

# 4. the lib
sys.path.insert(0, os.path.join(WS, "lib"))
import capital_vault as cv  # noqa: E402
cv._LOCAL = None
env = {"capital_api_key": "", "capital_password": "vault:" + fp}
check("4 沒拿到那一行的行程(agent)登不進去", code_of(lambda: cv.resolve(env)) is not None)
cv.use_local_secrets({"capital_api_key": ID, "capital_password": PW, "president_password": "x"})
check("4 拿到那一行 → 身分證與密碼;只挑群益的兩個 key", cv.resolve(env) == (ID, PW) and set(cv._LOCAL) == {"capital_api_key", "capital_password"})
cv.use_local_secrets({"capital_api_key": ID, "capital_password": "old-pw"})
def _msg(fn):
    try:
        fn()
    except RuntimeError as e:
        return str(e)
    return ""


check("4 別次綁定留下的那一行(指紋對不上)→ 不登入", "do not match" in _msg(lambda: cv.resolve(env)))
r, w = os.pipe()
os.write(w, (json.dumps({"capital_api_key": ID, "capital_password": PW}) + "\n").encode())
os.close(w)
cv._LOCAL = None
os.environ[cv.STDIN_FLAG] = "1"
saved0 = os.dup(0)
os.dup2(r, 0)
try:
    got = cv.resolve(env)
finally:
    os.dup2(saved0, 0)
check("4 子行程從 stdin 讀一次那一行、旗標用完就拿掉", got == (ID, PW) and cv.STDIN_FLAG not in os.environ)
cv._LOCAL = None
os.environ.pop("BLAVE_AGENT_LOCAL")
vault = os.path.join(BASE, "credentials", "capital_vault.json")
os.makedirs(os.path.dirname(vault), exist_ok=True)
with open(vault, "w") as f:
    json.dump({"capital_api_key": "Z199999999", "capital_password": "cloud"}, f)
check("4 雲端(沒有本機旗標)照舊讀 vault 檔", cv.resolve(env) == ("Z199999999", "cloud"))
os.remove(vault)
os.environ["BLAVE_AGENT_LOCAL"] = "1"
check("4 明文 .env(舊的綁法)不受影響", cv.resolve({"capital_api_key": ID, "capital_password": "plain"}) == (ID, "plain"))

# 5. the reconciler's line
pc._LOCAL["secrets"] = {"account": "70000011234", "password": "ppw", "ca_password": "", "live": True}
line = json.loads(ld.secret_line_all())
check("5 一行帶兩家的 key", line.get("capital_password") == PW and line.get("president_password") == "ppw")
import importlib  # noqa: E402
pv = importlib.import_module("lib.president_vault")
pv.use_local_secrets(line)
check("5 統一的 vault 只挑自己的", "capital_password" not in (pv._LOCAL or {}))
pc._LOCAL["secrets"] = None
capl_secrets = capl._LOCAL["secrets"]
capl._LOCAL["secrets"] = None
check("5 兩家都沒有 → 空字串(不帶 stdin 行)", ld.secret_line_all() == "")
capl._LOCAL["secrets"] = capl_secrets


# 5b. 全部平倉 on this computer: the flatten child gets 群益's line too, and each vault reads its own
class _FlatProc:
    def __init__(self, argv, **kw):
        self.argv, self.kw, self.written, self.pid = argv, kw, b"", 4242
        self.stdin = self
        _flat.append(self)

    def poll(self):
        return None

    def write(self, b):
        self.written += b

    def close(self):
        pass


def _flatten_child():
    _flat.clear()
    real, kick = cl.subprocess.Popen, cl._kick_when_flatten_exits
    cl.subprocess.Popen, cl._kick_when_flatten_exits = _FlatProc, lambda proc, account=None: None
    try:
        out = cl._launch_flatten("")
    finally:
        cl.subprocess.Popen, cl._kick_when_flatten_exits = real, kick
    return out, _flat[-1]


def _child_reads(written, readers):
    """Feed what the child got on stdin to fd 0 and let the vaults read it in this order."""
    r, w = os.pipe()
    os.write(w, written)
    os.close(w)
    saved = os.dup(0)
    os.dup2(r, 0)
    try:
        return [fn() for fn in readers]
    finally:
        os.dup2(saved, 0)
        os.close(r)


_flat = []
out, fp_ = _flatten_child()
fenv = fp_.kw["env"]
check("5b 只綁群益:平倉子行程帶群益那一行(stdin)、旗標 BLAVE_CAPITAL_STDIN,環境裡沒有密碼",
      out == "started" and fp_.kw.get("stdin") == subprocess.PIPE and fenv.get("BLAVE_CAPITAL_STDIN") == "1"
      and "BLAVE_PRESIDENT_STDIN" not in fenv and fenv.get("BLAVE_AGENT_LOCAL") == "1"
      and PW not in json.dumps(fenv) and fp_.written.count(b"\n") == 1, sorted(fenv))
cv._LOCAL = None
os.environ[cv.STDIN_FLAG] = "1"
got = _child_reads(fp_.written, [lambda: cv.resolve(env)])
check("5b …子行程的群益 vault 讀得到、登得進去(指紋對得上)", got == [(ID, PW)])
pc._LOCAL["secrets"] = {"account": "70000011234", "password": "ppw", "ca_password": "", "live": True}
out, fp_ = _flatten_child()
fenv = fp_.kw["env"]
check("5b 兩家都綁:兩個旗標、兩行", fenv.get("BLAVE_CAPITAL_STDIN") == "1" and fenv.get("BLAVE_PRESIDENT_STDIN") == "1"
      and fp_.written.count(b"\n") == 2)
for order in ("pv_first", "cv_first"):
    cv._LOCAL, pv._LOCAL = None, None
    os.environ[cv.STDIN_FLAG] = os.environ[pv.STDIN_FLAG] = "1"
    rd = [lambda: _msg(lambda: cv.resolve(env)) or cv.resolve(env), lambda: pv._local_secrets().get("president_password")]
    got = _child_reads(fp_.written, rd if order == "cv_first" else rd[::-1])
    got = got if order == "cv_first" else got[::-1]
    check(f"5b …哪家先讀都各拿到自己的({order})", got == [(ID, PW), "ppw"], got)
pc._LOCAL["secrets"] = None
capl._LOCAL["secrets"] = None
out, fp_ = _flatten_child()
check("5b 兩家都沒交 → stdin 是 devnull、不帶旗標", fp_.kw.get("stdin") == subprocess.DEVNULL and not fp_.written and "BLAVE_CAPITAL_STDIN" not in fp_.kw["env"]
      and "BLAVE_PRESIDENT_STDIN" not in fp_.kw["env"])
capl._LOCAL["secrets"] = capl_secrets
cv._LOCAL = None
check("5 local_daemon:capital_local 只在本機、不在 api 清單", "capital_local" in ld.LOCAL_ONLY and "capital_local" not in ld.ALLOWED)
src_ld = open(os.path.join(ROOT, "runtime", "local_daemon.py"), encoding="utf-8").read()
check("5 local_daemon 六處接線(封裝金鑰、補交後重起對帳器、孤兒回收、每秒 tick、狀態、關機停)",
      all(x in src_ld for x in ("self.capl.set_seal_key(self.secret)", 'self.capl._LOCAL["on_secrets"]', 'self.capl._LOCAL["worker"].reap_orphan(',
                                "self.capl.local_tick()", 'doc["capital_local"] = self.capl.local_info()', "self.capl.local_shutdown()"))
      and "capital_vault.use_local_secrets(" in src_ld.split("def _take_president_line", 1)[1].split("def run_reconciler", 1)[0])

# 6. probe
state_probe = os.path.join(WS, "state", "capital_probe.json")


def fake_probe(obj, rc):
    def run(argv, timeout, what):
        if obj is not None:
            with open(state_probe, "w") as f:
                json.dump(obj, f)
        return subprocess.CompletedProcess(argv, rc, b"", b"")
    return run


capl._local_run = fake_probe({"ok": True, "accounts": {"futures": "F1", "securities": None}, "read_at": 1}, 0)
st = capl.probe_once()
check("6 probe ok → status probe ok、期貨有、證券沒有,沒有帳號原文", st["state"] == "ok" and capl.read_status()["probe"]["futures"] is True
      and capl.read_status()["probe"]["securities"] is False and "F1" not in json.dumps(capl.read_status()))
capl._local_run = fake_probe({"ok": False, "stage": "login", "code": 300}, 2)
capl.probe_once()
check("6 300 → pw_wrong,這組帳密被擋", capl.read_status()["probe"]["state"] == "pw_wrong" and cc.pw_blocked() == 300)
check("6 被擋時再按確認 → PW_RECHECK_NEEDED(不登入)", code_of(lambda: capl.local_dispatch({"op": "probe"}, None)) == "PW_RECHECK_NEEDED"
      and code_of(lambda: capl.local_dispatch({"op": "start"}, None)) == "PW_RECHECK_NEEDED")
capl._update("worker", status="failed", error="LOGIN_FAILED:unknown")
code_of(lambda: capl.local_dispatch({"op": "probe"}, None))
named = capl.read_status()["worker"]
capl._update("worker", status="failed", error="SNAPSHOT_TIMEOUT")
code_of(lambda: capl.local_dispatch({"op": "probe"}, None))
check("6 停的原因記成不明、其實是群益拒絕:再按確認時把原因寫進狀態檔;別的失敗不改", named["status"] == "failed" and named["error"] == "LOGIN_FAILED:pw_wrong"
      and capl.read_status()["worker"]["error"] == "SNAPSHOT_TIMEOUT")
block_file, asked = os.path.join(WS, "state", "capital_login_block.json"), []
with open(block_file, encoding="utf-8") as f:
    block_kept = f.read()
kept_run = capl._local_run
capl._local_run = lambda *a, **k: asked.append(a) or kept_run(*a, **k)
for label, text in (("壞掉", "{"), ("是空的", "")):
    capl._update("worker", status="failed", error="LOGIN_FAILED:unknown")
    with open(block_file, "w", encoding="utf-8") as f:
        f.write(text)
    taken = {}
    said = capl.local_dispatch({"op": "probe"}, lambda job, cleanup: taken.update(job=job, cleanup=cleanup) or "deferred")
    taken["job"]()
    taken["cleanup"]()
    capl._name_stop()
    check(f"6 停止紀錄{label}時按確認:停的原因仍是不明,不寫成密碼不對;沒有登入、紀錄沒動", said == "deferred" and not asked
          and capl.read_status()["worker"]["error"] == "LOGIN_FAILED:unknown" and capl.read_status()["probe"]["state"] != "pw_wrong"
          and open(block_file, encoding="utf-8").read() == text)
os.remove(block_file)
capl._name_stop()
check("6 停止紀錄剛好不見了:停的原因仍是不明", capl.read_status()["worker"]["error"] == "LOGIN_FAILED:unknown")
with open(block_file, "w", encoding="utf-8") as f:
    f.write(block_kept)
capl._local_run = kept_run
capl._update("worker", status="running", error="LOGIN_FAILED:unknown")
capl._name_stop()
check("6 只補已經停住的那一段,正在跑的不寫", capl.read_status()["worker"]["error"] == "LOGIN_FAILED:unknown")
check("6 300 不給「我已解鎖」那一次", code_of(lambda: capl.local_dispatch({"op": "probe", "after_unlock": True}, lambda job, cleanup: (job, cleanup))) == "PW_RECHECK_NEEDED")
capl._release_step() if capl._busy.locked() else None
capl._bind({"id": ID, "pw": "new-pw"}, None)
check("6 重填密碼(新指紋)→ 不再被擋、probe / worker 歸 idle", cc.pw_blocked() is None and capl.read_status()["probe"]["status"] == "idle")
capl._local_run = fake_probe({"ok": False, "stage": "login", "code": 307}, 2)
capl.probe_once()
taken = {}
d = capl.local_dispatch({"op": "probe", "after_unlock": True}, lambda job, cleanup: taken.update(job=job, cleanup=cleanup) or "deferred")
capl._update("worker", status="failed", error="LOGIN_FAILED:unknown")
capl._name_stop()
check("6 停的原因記成不明、其實是被鎖 → pw_locked", capl.read_status()["worker"]["error"] == "LOGIN_FAILED:pw_locked")
blk = json.load(open(os.path.join(WS, "state", "capital_login_block.json")))
check("6 307 → 「我已解鎖」放行一次(allow_once)、busy 記成 capital_local:probe", d == "deferred" and blk.get("allow_once") is True
      and capl.read_status()["busy"] == "capital_local:probe")
taken["cleanup"]()
check("6 步驟收尾清 busy", capl.read_status()["busy"] is None and not capl._busy.locked())
check("6 解鎖那一次用掉了 → 再要一次 PW_RECHECK_NEEDED", code_of(lambda: capl.local_dispatch({"op": "probe", "after_unlock": True}, lambda j, cleanup: cleanup())) == "PW_RECHECK_NEEDED")
for code, state in ((321, "verify_needed"), (600, "cert_old"), (602, "cert_unusable"), (604, "cert_expired")):
    capl._bind({"id": ID, "pw": f"pw{code}"}, None)
    capl._local_run = fake_probe({"ok": False, "stage": "login", "code": code}, 2)
    capl.probe_once()
    check(f"6 {code} → {state},不擋帳密", capl.read_status()["probe"]["state"] == state and cc.pw_blocked() is None)
capl._local_run = fake_probe(None, 3)
capl._local_run = lambda argv, timeout, what: (_ for _ in ()).throw(RuntimeError("probe timed out"))
check("6 逾時 → timeout", capl.probe_once()["state"] == "timeout")

# 6b. the login-stop record is broken, or does not read: 群益 did not answer, and nothing logs in
BLK, real_json, runs = cc._paths()["block"], cc.atomic_file.load_json, []


def unread(path, *a, **k):
    if path == BLK:
        raise PermissionError("locked")
    return real_json(path, *a, **k)


capl._local_run = lambda *a: runs.append(1)
for state in ("no_credentials", "unknown"):
    open(BLK, "w").write("{" if state == "no_credentials" else json.dumps({"fp": "older", "code": 300}))
    cc.atomic_file.load_json = real_json if state == "no_credentials" else unread
    was = open(BLK, "rb").read()
    for args in ({"op": "probe"}, {"op": "probe", "after_unlock": True}):
        got = capl.local_dispatch(args, lambda job, cleanup: (job(), cleanup())[0])
        p = capl.read_status()["probe"]
        check(f"6b {state}: {args} answers it, without a login or a block written", got["state"] == p["state"] == state
              and p["code"] is None and p["status"] == "failed" and not runs and open(BLK, "rb").read() == was, (got, runs))
    capl._update("worker", status="ok", resume="login")
    capl._resume()
    check(f"6b {state}: a key change taken up says the same", capl.read_status()["worker"]["error"] == "LOGIN_FAILED:" + state and not runs
          and open(BLK, "rb").read() == was, capl.read_status()["worker"])
    w = capl._LOCAL["worker"]
    kept, w.wanted, w.proc = (w.wanted, w.proc, w.tick), True, um.Mock(poll=lambda: capl.LOGIN_STOPPED_EXIT)
    w.tick = lambda: None
    capl.local_tick()
    check(f"6b {state}: so does a worker that stopped at it", capl.read_status()["worker"]["error"] == "LOGIN_FAILED:" + state)
    w.wanted, w.proc = kept[:2]
    del w.tick
cc.atomic_file.load_json = real_json
os.remove(BLK)
capl._bind({"id": ID, "pw": "pw-after"}, None)

# 7. worker
class FakeProc:
    def __init__(self, rc):
        self.rc, self.pid, self.stdin = rc, 999999, io.BytesIO()

    def poll(self):
        return self.rc

    def wait(self, t=None):
        return self.rc


w = capl._LOCAL["worker"]
spawned = []
w._spawn = lambda: spawned.append(1)
w.wanted, w.proc = True, FakeProc(3)
cc.block_login(300)
capl.local_tick()
check("7 登入被拒停下來(exit 3)→ 不重起、worker 記 LOGIN_FAILED:pw_wrong", spawned == [] and w.wanted is False
      and capl.read_status()["worker"]["error"] == "LOGIN_FAILED:pw_wrong")
w.wanted, w.proc, w.respawn_at = True, FakeProc(3), 0
w.tick(); w.tick()
check("7 supervisor 自己也不重起 exit 3 的 worker(就算還 wanted)", spawned == [])
cc.clear_block()
w.wanted, w.proc, w.respawn_at = True, FakeProc(1), None
capl.local_tick()
w.respawn_at = 0
capl.local_tick()
check("7 其他的結束 → 等一下再起", spawned == [1])
wsrc = open(os.path.join(ROOT, "lib", "capital_worker.py"), encoding="utf-8").read()
check("7 capital_worker:exit 3 只在本機(BLAVE_AGENT_LOCAL=1)、雲端照舊 backoff", 'if os.environ.get("BLAVE_AGENT_LOCAL") == "1" and e.code in capital_vault.BLOCK_CODES:' in wsrc
      and "sys.exit(LOGIN_STOPPED_EXIT)" in wsrc and wsrc.count("_fail_and_exit({\"ok\": False, \"error\": str(e), \"code\": e.answer})") == 1
      and capl.LOGIN_STOPPED_EXIT == 3 and "LOGIN_STOPPED_EXIT = 3" in wsrc)

# 8. unbind
w.proc = None
LAD = os.path.join(BASE, "LocalAppData")
os.environ["LOCALAPPDATA"] = LAD
logd = os.path.join(LAD, "Blave", "capital", "log")
os.makedirs(logd)
with open(os.path.join(logd, "CapitalLog_x.txt"), "w") as f:
    f.write("A123456789")
leftovers = [os.path.join(WS, "state", n) for n in ("capital_probe.json", "capital_account.json", "capital_worker.log", "capital_worker.log.1")]
for f in leftovers:
    open(f, "w").write("{}")
cc.block_login(300)
blockf = os.path.join(WS, "state", "capital_login_block.json")
respawned = []
capl._LOCAL["on_secrets"] = lambda: respawned.append("unbind")
cl._cmd_credentials_remove({"env": ["capital_api_key", "capital_password"]})
capl._LOCAL["on_secrets"] = None
check("8 解除綁定 → 秘密丟掉、worker 停、probe 歸 idle、.env 兩行拿掉", capl._LOCAL["secrets"] is None and w.wanted is False
      and capl.read_status()["probe"]["status"] == "idle" and "capital_password" not in open(envp).read())
check("8 …對帳器重起(它記憶體裡那一行要丟)、群益 log(含身分證)與 probe／快照／worker log 刪掉", respawned == ["unbind"]
      and not os.path.exists(logd) and not any(os.path.exists(f) for f in leftovers))
check("8 …錯密碼的封鎖留著(同一組錯密碼重綁不能多換一次機會)", os.path.exists(blockf))
os.remove(blockf)
# 對帳器還握著 SKCOM 時 log 刪不掉(Windows 檔案鎖):記下來,local_tick 之後再刪;DLL 旁的 CapitalLog* 也算;C:\skcom 不碰
skx = os.path.join(LAD, "Blave", "capital", "skcom", "x64")
os.makedirs(skx, exist_ok=True)
for n in ("CapitalLog_20261020.txt", "SKCOM.dll"):
    open(os.path.join(skx, n), "w").write("x")
os.makedirs(logd, exist_ok=True)
open(os.path.join(logd, "CapitalLog_y.txt"), "w").write("A123456789")
locked = {os.path.join(skx, "CapitalLog_20261020.txt")}
real_remove = os.remove


def remove_locked(path, *a, **k):
    if path in locked:
        raise PermissionError(13, "in use")
    return real_remove(path, *a, **k)


flagf = os.path.join(WS, "state", "capital_log_purge")
with um.patch.object(capl.os, "remove", remove_locked):
    capl.drop_local(["capital_password"])
check("8 刪不掉(對帳器還開著)→ 記下來;刪得掉的照刪;DLL 不動", os.path.exists(flagf) and not os.path.exists(logd)
      and os.path.exists(os.path.join(skx, "CapitalLog_20261020.txt")) and os.path.exists(os.path.join(skx, "SKCOM.dll")))
capl._PURGE["next"] = 0
with um.patch.object(capl.os, "remove", remove_locked):
    capl.local_tick()
check("8 …還鎖著:下一輪照樣留著記號、30 秒後再試", os.path.exists(flagf) and capl._PURGE["next"] > time.time() + 20)
locked.clear()
capl._PURGE["next"] = 0
capl.local_tick()
check("8 …對帳器退出之後:local_tick 刪掉、記號拿掉", not os.path.exists(os.path.join(skx, "CapitalLog_20261020.txt")) and not os.path.exists(flagf)
      and os.path.exists(os.path.join(skx, "SKCOM.dll")))
os.makedirs(logd, exist_ok=True)
open(os.path.join(logd, "CapitalLog_z.txt"), "w").write("A123456789")
capl.startup_sweep()
check("8 daemon 啟動時沒綁群益 → 補掃一次", not os.path.exists(logd))
os.makedirs(logd, exist_ok=True)
with open(envp, "a") as f:
    f.write("capital_password=vault:0123456789abcdef\n")
capl.startup_sweep()
check("8 …綁著群益時不掃(那份 log 在用)", os.path.exists(logd))
lines = [l for l in open(envp).read().splitlines() if not l.startswith("capital_password=")]
open(envp, "w").write("\n".join(lines) + "\n")
shutil.rmtree(logd)
check("8 local_daemon 啟動時叫 startup_sweep", "self.capl.startup_sweep()" in open(os.path.join(ROOT, "runtime", "local_daemon.py"), encoding="utf-8").read())

# 9. dispatch
os.environ.pop("BLAVE_AGENT_LOCAL")
check("9 不在電腦版 → NOT_LOCAL", code_of(lambda: capl.local_dispatch({"op": "setup"}, None)) == "NOT_LOCAL")
os.environ["BLAVE_AGENT_LOCAL"] = "1"
check("9 形狀:亂的 op / 多的欄位 / after_unlock:false → BAD_ARGS", code_of(lambda: capl.local_dispatch({"op": "rm"}, None)) == "BAD_ARGS"
      and code_of(lambda: capl.local_dispatch({"op": "setup", "x": 1}, None)) == "BAD_ARGS"
      and code_of(lambda: capl.local_dispatch({"op": "probe", "after_unlock": False}, None)) == "BAD_ARGS")
check("9 沒有秘密就 probe / start → NO_SECRETS", code_of(lambda: capl.local_dispatch({"op": "probe"}, None)) == "NO_SECRETS"
      and code_of(lambda: capl.local_dispatch({"op": "start"}, None)) == "NO_SECRETS")
capl.IS_WINDOWS = False
check("9 不是 Windows → NOT_WINDOWS", code_of(lambda: capl.local_dispatch({"op": "setup"}, None)) == "NOT_WINDOWS")
capl.IS_WINDOWS = True
check("9 command_listener 有 capital_local handler、本機群益綁定走 bind gate", "capital_local" in cl.HANDLERS
      and 'elif vid == "CAPITAL":\n            # same reason as 統一' in open(os.path.join(ROOT, "runtime", "command_listener.py"), encoding="utf-8").read()
      and "    if _local_mode():\n        _local_key_gates(writing, env)\n" in open(os.path.join(ROOT, "runtime", "command_listener.py"), encoding="utf-8").read())

# 10. setup: SKCOM per-user, only the pinned files, every one compared with its pin
import hashlib  # noqa: E402
X = "CapitalAPI_2.13.59/\u5143\u4ef6/x64/"
REAL_PINS = dict(capl.CAP_X64_SHA256)
check("10 白名單就是那 11 個元件檔、每個都是完整 sha256;群益新包多的 SKCOM_x64.exe / vcredist_x64.exe 不在裡面",
      sorted(REAL_PINS) == sorted(["CTSecuritiesATL.dll", "install.bat", "Interop.SKCOMLib.dll", "libsolclient_64.dll", "SecuCompx64.dll", "SKCOM.dll",
                                   "SKCOMTester.exe", "SKProxyLIB.dll", "SKTradeLib.dll", "SKWebCALib.dll", "Uninstall.bat"])
      and all(re.fullmatch(r"[0-9a-f]{64}", h) for h in REAL_PINS.values()) and len(set(REAL_PINS.values())) == 11
      and not hasattr(capl, "CAP_ZIP_SHA256"))
# 測試用的假元件:白名單名字照真的,內容與 pin 換成這裡的
PIN_DATA = {n: ("v1:" + n).encode() for n in REAL_PINS}
capl.CAP_X64_SHA256 = {n: hashlib.sha256(d).hexdigest() for n, d in PIN_DATA.items()}
OLD_PACK = {X + n: d for n, d in PIN_DATA.items()}
OLD_PACK.update({"CapitalAPI_2.13.59/x86/SKCOM.dll": b"x86", "readme.txt": b"r"})
# 10-27 群益重包同名 zip:元件不變,x64 多兩個 exe、根目錄 docx 換了
NEW_PACK = dict(OLD_PACK, **{X + "SKCOM_x64.exe": b"new-exe", X + "vcredist_x64.exe": b"redist", "doc.docx": b"d2"})


def mkzip(path, members):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def serve(path):
    capl._download = lambda url, dest, max_bytes: (downloads.append((url, max_bytes)), shutil.copy(path, dest))


downloads, restricted, regs = [], [], []
serve(mkzip(os.path.join(BASE, "new.zip"), NEW_PACK))
capl._restrict_dir = lambda p: (restricted.append(p), os.makedirs(p, exist_ok=True))
real_run = subprocess.run
fake_run = lambda argv, **kw: (regs.append(argv), subprocess.CompletedProcess(argv, 0, b"", b""))[1]
skdir = os.path.join(LAD, "Blave", "capital", "skcom", "x64")
cached = os.path.join(LAD, "Blave", "capital", "dl", "CapitalAPI_2.13.59.zip")
with um.patch.object(capl.subprocess, "run", fake_run):
    capl._ensure_skcom(tempfile.mkdtemp(dir=BASE))
check("10 新包:白名單全符 → 裝在 %LOCALAPPDATA%\\Blave\\capital(權限收窄)、只裝白名單那 11 個(多的 exe、x86、根目錄都不裝)、per-user 註冊指到那裡",
      sorted(os.listdir(skdir)) == sorted(PIN_DATA) and all(open(os.path.join(skdir, n), "rb").read() == d for n, d in PIN_DATA.items())
      and restricted == [os.path.join(LAD, "Blave", "capital")]
      and regs[-1] == ["C:\\Windows\\System32\\regsvr32.exe", "/s", "/n", "/i:user", os.path.join(skdir, "SKCOM.dll")]
      and downloads == [(capl.CAP_ZIP_URL, capl.CAP_ZIP_MAX)], [sorted(os.listdir(skdir)), downloads])
check("10 下載仍走群益官方 https 網址、有大小上限", capl.CAP_ZIP_URL.startswith("https://www.capital.com.tw/") and 0 < capl.CAP_ZIP_MAX <= 200 * 1024 * 1024)
with open(os.path.join(skdir, "SKCOM.dll"), "wb") as f:
    f.write(b"planted")
os.remove(os.path.join(skdir, "SKProxyLIB.dll"))
with um.patch.object(capl.subprocess, "run", fake_run):
    capl._ensure_skcom(tempfile.mkdtemp(dir=BASE))
check("10 下一次 setup:被換掉的 DLL 照 pin 重寫、少的補回,快取的 zip 白名單全符就不再下載",
      open(os.path.join(skdir, "SKCOM.dll"), "rb").read() == PIN_DATA["SKCOM.dll"] and open(os.path.join(skdir, "SKProxyLIB.dll"), "rb").read() == PIN_DATA["SKProxyLIB.dll"]
      and len(downloads) == 1)
mkzip(cached, OLD_PACK)
with um.patch.object(capl.subprocess, "run", fake_run):
    capl._ensure_skcom(tempfile.mkdtemp(dir=BASE))
check("10 快取裡是舊包(10-21 那份)→ 白名單全符照樣沿用、不重新下載", len(downloads) == 1 and sorted(os.listdir(skdir)) == sorted(PIN_DATA))
with open(cached, "ab") as f:
    f.write(b"tamper")
with um.patch.object(capl.subprocess, "run", fake_run):
    capl._ensure_skcom(tempfile.mkdtemp(dir=BASE))
check("10 快取的 zip 尾巴被加料(元件沒變)→ 照樣沿用", len(downloads) == 1)
mkzip(cached, dict(NEW_PACK, **{X + "SKTradeLib.dll": b"swapped"}))
with um.patch.object(capl.subprocess, "run", fake_run):
    capl._ensure_skcom(tempfile.mkdtemp(dir=BASE))
check("10 快取的 zip 裡有元件被換過 → 重新下載、照官方那份裝", len(downloads) == 2 and open(os.path.join(skdir, "SKTradeLib.dll"), "rb").read() == PIN_DATA["SKTradeLib.dll"])
with open(cached, "wb") as f:
    f.write(b"not a zip")
with um.patch.object(capl.subprocess, "run", fake_run):
    capl._ensure_skcom(tempfile.mkdtemp(dir=BASE))
check("10 快取的 zip 壞掉 → 重新下載", len(downloads) == 3)
zc = os.path.join(BASE, "deflate.zip")
with zipfile.ZipFile(zc, "w", zipfile.ZIP_DEFLATED) as zf:
    for name, data in NEW_PACK.items():
        zf.writestr(name, data)
with zipfile.ZipFile(zc) as zf:
    info = zf.getinfo(X + "SKCOM.dll")
raw = bytearray(open(zc, "rb").read())
off = info.header_offset + 30 + len(info.filename.encode("utf-8" if info.flag_bits & 0x800 else "cp437")) + len(info.extra)
raw[off:off + 2] = b"\xff\xff"   # deflate stream garbage: zf.read raises zlib.error, not BadZipFile
mkzip(cached, {})
open(cached, "wb").write(bytes(raw))
probe_err = None
try:
    with zipfile.ZipFile(cached) as zf:
        zf.read(X + "SKCOM.dll")
except Exception as e:
    probe_err = type(e).__name__
with um.patch.object(capl.subprocess, "run", fake_run):
    capl._ensure_skcom(tempfile.mkdtemp(dir=BASE))
check("10 快取成員壓縮資料損壞(zlib.error,不是 BadZipFile)→ 重新下載、照官方那份裝", probe_err == "error" and len(downloads) == 4
      and open(os.path.join(skdir, "SKCOM.dll"), "rb").read() == PIN_DATA["SKCOM.dll"], [probe_err, len(downloads)])
with open(cached, "rb") as f:
    cache_ok = zipfile.ZipFile(f).testzip() is None
check("10 重新下載後快取換成新那份(經 atomic_file 寫、沒留 .tmp)", cache_ok
      and not [n for n in os.listdir(os.path.dirname(cached)) if n.endswith(".tmp")])
check("10 每個元件檔上限 32 MB(真包最大的 SKCOM.dll 約 10 MB)、整包 200 MB", capl.CAP_FILE_MAX == 32 * 1024 * 1024 and capl.CAP_ZIP_MAX == 200 * 1024 * 1024)

# setup ok 之後元件被刪／換(win-test-6 11-25:skcom 改名,狀態檔仍寫 setup ok):worker 起之前、probe 之前驗一次,
# 不符就把 setup 改回 idle(畫面照 idle 自動重跑 setup),這一步回 SETUP_NEEDED、不起 worker、不登入
capl._update("setup", status="ok", error=None)
capl._skcom_gate()
check("10 元件完好:setup ok 照留、不擋", capl.read_status()["setup"]["status"] == "ok")
gone = skdir + ".renamed"
os.rename(skdir, gone)
probe_before = dict(capl.read_status()["probe"])
check("10 元件資料夾不見 → probe 回 SETUP_NEEDED、setup 改回 idle、probe 沒被改成 running(沒登入)",
      code_of(capl.probe_once) == "SETUP_NEEDED" and capl.read_status()["setup"]["status"] == "idle"
      and capl.read_status()["probe"] == probe_before)
check("10 setup 不是 ok 時不另外擋(本來就會重跑 setup)", code_of(capl._skcom_gate) is None)
os.rename(gone, skdir)
capl._update("setup", status="ok", error=None)
with open(os.path.join(skdir, "SKTradeLib.dll"), "wb") as f:
    f.write(b"swapped")
spawn_w = capl._LocalWorker()
check("10 元件被換(hash 不符)→ worker 不起(SETUP_NEEDED,沒開行程)、setup 改回 idle",
      code_of(spawn_w._spawn) == "SETUP_NEEDED" and spawn_w.proc is None and capl.read_status()["setup"]["status"] == "idle")
capl._update("setup", status="ok", error=None)
os.remove(os.path.join(skdir, "SKCOM.dll"))
capl._update("probe", status="ok", state="ok")
w_keep, capl._LOCAL["worker"] = capl._LOCAL["worker"], capl._LocalWorker()
start_code = code_of(lambda: capl._start(None))
capl._LOCAL["worker"] = w_keep
check("10 少一個元件檔 → start 失敗記 worker failed SETUP_NEEDED、setup 改回 idle",
      start_code == "SETUP_NEEDED" and capl.read_status()["worker"]["status"] == "failed"
      and capl.read_status()["worker"]["error"] == "SETUP_NEEDED" and capl.read_status()["setup"]["status"] == "idle")
capl._update("setup", status="ok", error=None)
capl._update("worker", status="ok", error=None, wanted=True)
rw = capl._LocalWorker()
rw.wanted, rw.proc, rw.respawn_at = True, FakeProc(1), 0
rw.tick()
after = dict(capl.read_status()["worker"])
rw.respawn_at = 0
rw.tick(); rw.tick()
check("10 自動重起時元件不見 → 不再迴圈(wanted False、沒排下一次)、worker 記 failed SETUP_NEEDED 給畫面看、setup 改回 idle",
      rw.wanted is False and rw.respawn_at == 0 and isinstance(rw.proc, FakeProc) and after["status"] == "failed" and after["error"] == "SETUP_NEEDED"
      and after["wanted"] is False and capl.read_status()["setup"]["status"] == "idle" and capl.read_status()["worker"] == after, after)
with um.patch.object(capl.subprocess, "run", fake_run):
    capl._ensure_skcom(tempfile.mkdtemp(dir=BASE))
check("10 重跑 setup 把元件補回 → 驗得過", capl._skcom_intact())
s_keep, capl._LOCAL["secrets"] = capl._LOCAL["secrets"], None
capl._update("setup", status="ok", error=None)
capl._update("worker", status="ok", error=None, wanted=True)
nw = capl._LocalWorker()
nw.wanted, nw.proc, nw.respawn_at = True, FakeProc(1), 0
t_before = time.time()
nw.tick()
capl._LOCAL["secrets"] = s_keep
check("10 自動重起時沒有秘密(NO_SECRETS)→ 照舊排 10 秒後再試、wanted 仍 True、worker 狀態不動(只有 SETUP_NEEDED 會停)",
      nw.wanted is True and isinstance(nw.respawn_at, float) and nw.respawn_at >= t_before + capl.LOCAL_RESPAWN_S
      and capl.read_status()["worker"]["status"] == "ok" and capl.read_status()["setup"]["status"] == "ok", [nw.wanted, nw.respawn_at])


def setup_with(members, what, want):
    serve(mkzip(os.path.join(BASE, "bad.zip"), members))
    shutil.rmtree(os.path.join(LAD, "Blave", "capital", "dl"), ignore_errors=True)
    shutil.rmtree(skdir, ignore_errors=True)
    regs.clear()
    with um.patch.object(capl.subprocess, "run", fake_run):
        got = code_of(lambda: capl._ensure_skcom(tempfile.mkdtemp(dir=BASE)))
    check("10 " + what + " → " + str(want) + "、什麼都沒裝、沒註冊、沒進快取",
          got == want and not os.path.exists(skdir) and regs == [] and not os.path.exists(cached), got)


setup_with(dict(NEW_PACK, **{X + "SKCOM.dll": b"skcom-v2"}), "成員 hash 不符(SKCOM.dll 換了)", "changed")
setup_with(dict(NEW_PACK, **{X + "install.bat": b"del *"}), "成員 hash 不符(install.bat 換了)", "changed")
setup_with({k: v for k, v in NEW_PACK.items() if k != X + "SKWebCALib.dll"}, "缺一個白名單成員", "changed")
setup_with({k: v for k, v in NEW_PACK.items() if not k.startswith(X)}, "x64 資料夾整個不見", "changed")
setup_with({("CapitalAPI_2.13.60/x64/" + k[len(X):] if k.startswith(X) else k): v for k, v in NEW_PACK.items()} | {X + "SKCOM.dll": PIN_DATA["SKCOM.dll"]},
           "兩個 x64 資料夾都有 SKCOM.dll", "changed")
setup_with({k: v for k, v in NEW_PACK.items() if k != X + "SKProxyLIB.dll"} | {X + "sub/SKProxyLIB.dll": PIN_DATA["SKProxyLIB.dll"]},
           "白名單成員不在 SKCOM.dll 那一層(在子資料夾)", "changed")
with um.patch.object(capl, "CAP_FILE_MAX", 4):
    setup_with(NEW_PACK, "元件檔超過每檔上限", "changed")
html = os.path.join(BASE, "page.html")
open(html, "wb").write(b"<html>maintenance</html>")
serve(html)
shutil.rmtree(os.path.join(LAD, "Blave", "capital", "dl"), ignore_errors=True)
with um.patch.object(capl.subprocess, "run", fake_run):
    check("10 下載到的不是 zip(HTML 頁)→ net、沒進快取", code_of(lambda: capl._ensure_skcom(tempfile.mkdtemp(dir=BASE))) == "net" and not os.path.exists(cached))
for bad_members, what in ((dict(NEW_PACK, **{X + "..": b"x"}), "成員名是 .."), (dict(NEW_PACK, **{X + "a\\b.dll": b"x"}), "成員名帶反斜線")):
    setup_with(bad_members, "zip 不像樣(" + what + ")", "unsafe zip member")
dup = os.path.join(BASE, "dup.zip")
mkzip(dup, NEW_PACK)
with zipfile.ZipFile(dup, "a") as zf, um.patch("warnings.warn"):
    zf.writestr(X + "SKCOM.dll", b"second")
serve(dup)
shutil.rmtree(os.path.join(LAD, "Blave", "capital", "dl"), ignore_errors=True)
with um.patch.object(capl.subprocess, "run", fake_run):
    check("10 同名成員出現兩次 → changed", code_of(lambda: capl._ensure_skcom(tempfile.mkdtemp(dir=BASE))) == "changed")


def dl_fail(exc):
    def boom(url, dest, max_bytes):
        raise exc
    capl._download = boom
    shutil.rmtree(os.path.join(LAD, "Blave", "capital", "dl"), ignore_errors=True)
    with um.patch.object(capl.subprocess, "run", fake_run):
        return code_of(lambda: capl._ensure_skcom(tempfile.mkdtemp(dir=BASE)))


import http.client  # noqa: E402
import socket  # noqa: E402
import urllib.error  # noqa: E402
hx = lambda c: urllib.error.HTTPError(capl.CAP_ZIP_URL, c, "x", {}, None)
check("10 下載失敗分得出來:連不上 / 逾時 / 5xx / 傳到一半斷 → net;官方網址 404 / 410(那一版下架)→ changed;超過上限 → 原本那句",
      [dl_fail(e) for e in (urllib.error.URLError("dns"), socket.timeout("t"), ConnectionResetError(), hx(503), http.client.IncompleteRead(b""), hx(404), hx(410),
                            RuntimeError("too large"))]
      == ["net", "net", "net", "net", "net", "changed", "changed", "too large"])


def setup_err(exc):
    with um.patch.object(capl, "_ensure_vc", lambda tmp: None), um.patch.object(capl, "_ensure_comtypes", lambda: None), \
            um.patch.object(capl, "_ensure_skcom", lambda tmp: (_ for _ in ()).throw(exc)), um.patch.object(capl, "_check_com", lambda: None):
        try:
            capl.run_setup()
        except ValueError:
            pass
    return capl.read_status()["setup"].get("error")


check("10 setup.error 帶 skcom 的原因(電腦版照它講)", setup_err(capl._StepFailed("changed")) == "SETUP_FAILED:skcom:changed"
      and setup_err(capl._StepFailed("net")) == "SETUP_FAILED:skcom:net" and setup_err(RuntimeError("regsvr32 exit 5")) == "SETUP_FAILED:skcom",
      [setup_err(capl._StepFailed("changed"))])
capl.CAP_X64_SHA256 = REAL_PINS
check("10 setup 只在缺 VC++ 2010 時才下載微軟的安裝程式、先驗簽章是 Microsoft", "if _vc_present():\n        return" in open(os.path.join(ROOT, "runtime", "capital_local.py"), encoding="utf-8").read()
      and "-ne 'Microsoft Corporation'" in capl._PS_VC)
# 10c. VC++ 2010 安裝程式的結束碼 → setup.error 的原因。等 MSI 空閒與 1618 重試都在提權的那一個行程裡(PowerShell),
#      Python 這層只跑一次、只跳一次 UAC。這台是 Mac 沒有 PowerShell:提權腳本的流程只能照原文驗,真的跑要 Windows。
def vc_run(rc, present_after=False, raises=None):
    """跑一次 run_setup,_PS_VC 回 rc。回 (setup.error, _PS_VC 跑了幾次, Python 這層 sleep 了哪些秒數, 那次的 env)。"""
    runs, sleeps, state = [], [], {"done": False}

    def fake(argv, **kw):
        if argv[-1] != capl._PS_VC:
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        if raises:
            raise raises
        runs.append(kw.get("env") or {})
        state["done"] = rc == 0 or (rc in (3010, 1641) and present_after)
        return subprocess.CompletedProcess(argv, rc, b"", b"")
    with um.patch.object(capl.subprocess, "run", fake), um.patch.object(capl.time, "sleep", sleeps.append), \
            um.patch.object(capl, "_vc_present", lambda: state["done"]), um.patch.object(capl, "_download", lambda *a, **k: None), \
            um.patch.object(capl, "_ensure_comtypes", lambda: None), um.patch.object(capl, "_ensure_skcom", lambda tmp: None), \
            um.patch.object(capl, "_check_com", lambda: None):
        try:
            capl.run_setup()
        except ValueError:
            pass
    return capl.read_status()["setup"].get("error"), len(runs), sleeps, (runs or [{}])[0]


for rc, kw, want_err, what in (
        (0, {}, None, "0 → 成功"),
        (4, {}, "SETUP_FAILED:vcredist:sig", "4(簽章不對)→ vcredist:sig"),
        (1618, {}, "SETUP_FAILED:vcredist:1618", "1618(提權行程裡再試 3 次仍是)→ vcredist:1618"),
        (3010, {"present_after": True}, None, "3010 但 DLL 已在 → 成功"),
        (1641, {"present_after": True}, None, "1641 但 DLL 已在 → 成功"),
        (3010, {}, "SETUP_FAILED:vcredist:reboot", "3010 而 DLL 不在 → vcredist:reboot"),
        (1603, {}, "SETUP_FAILED:vcredist:1603", "1603 → 代碼帶出去"),
        (1223, {}, "SETUP_FAILED:vcredist:denied", "1223(Start-Process 拋的是 Win32 1223 = UAC 按了否)→ vcredist:denied"),
        (1224, {}, "SETUP_FAILED:vcredist:1224", "1224(Start-Process 拋了別的例外:powershell.exe 不在、被 AppLocker 擋…)→ 代碼帶出去,不講按「是」")):
    err, n, sl, env = vc_run(rc, **kw)
    check("10c vcredist " + what + ";_PS_VC 只跑一次、Python 不 sleep", err == want_err and n == 1 and sl == []
          and env.get("CAPL_VC", "").endswith("vcredist_x64_2010.exe") and env.get("CAPL_VC_ELEVATED") == capl._PS_VC_ELEVATED, [err, n, sl])
err, n, sl, _ = vc_run(0, raises=subprocess.TimeoutExpired("powershell", 900))
check("10c powershell 本身跑不起來 / 逾時 → 照舊 vcredist(畫面講原本那句)", err == "SETUP_FAILED:vcredist" and sl == [], [err, sl])
outer, inner = capl._PS_VC, capl._PS_VC_ELEVATED
check("10c 只跳一次 UAC:RunAs 只在外層、只一次(起提權的 powershell);提權腳本裡沒有 RunAs", outer.count("-Verb RunAs") == 1 and "RunAs" not in inner
      and "($PSHOME + '\\powershell.exe')" in outer and "'-Command', $i -Verb RunAs" in outer)
m_catch = re.search(r"-ErrorAction Stop \} catch \{ (.*?) \}; exit \$p\.ExitCode$", outer)
cbody = m_catch.group(1) if m_catch else ""
check("10c 外層:先驗簽章(壞檔不跳 UAC)、交回提權行程的結束碼;只有 Win32Exception 1223(本身或 InnerException)才回 1223,其他例外回 1224",
      outer.index("exit 4") < outer.index("Start-Process") and bool(m_catch)
      and cbody == "if (($_.Exception -is [ComponentModel.Win32Exception] -and $_.Exception.NativeErrorCode -eq 1223) -or "
                   "($_.Exception.InnerException -is [ComponentModel.Win32Exception] -and $_.Exception.InnerException.NativeErrorCode -eq 1223)) "
                   "{ exit 1223 }; exit 1224", cbody)
# PowerShell 把 U+2018–U+201B 也當單引號(CodeGeneration.EscapeSingleQuotedStringContent 五個都重複一次);用戶名帶 ’ 的 %TEMP% 不能提早結束字面值
m_esc = re.search(r"\(\$f -replace '((?:[^']|'')*)', '\$0\$0'\)", outer)
PSQ = "'\u2018\u2019\u201a\u201b"


def ps_literal_end(lit):
    """PowerShell 單引號字面值從 lit[0] 開頭,回傳收尾那個引號的位置(兩個引號字元連著 = 一個字元)。"""
    i = 1
    while i < len(lit):
        if lit[i] in PSQ:
            if i + 1 < len(lit) and lit[i + 1] in PSQ:
                i += 2
                continue
            return i
        i += 1
    return -1


nasty = "C:\\Users\\O\u2019Brien\u2018x\u201a\u201by'z\\AppData\\Local\\Temp\\blave-capital-1\\vcredist_x64_2010.exe"
esc = re.sub(m_esc.group(1).replace("''", "'"), lambda m: m.group(0) * 2, nasty) if m_esc else ""
lit = "'" + esc + "'"
check("10c 路徑進提權腳本是單引號字面值:' 與 U+2018–U+201B 都重複一次、整段只用 ASCII;提權腳本沒有雙引號(-Command 原樣傳過去)",
      bool(m_esc) and outer.isascii() and '"' not in inner and all(esc.count(q) == 2 * nasty.count(q) for q in PSQ)
      and ps_literal_end(lit) == len(lit) - 1, [m_esc and m_esc.group(0), lit])
m_idle = re.search(r"function Test-MsiIdle \{.*?'Global\\_MSIExecute'.*?WaitOne\(0\)\) \{ \$m\.ReleaseMutex\(\); return \$true \}", inner)
m_wait = re.search(r"\$w = 0; while \(-not \(Test-MsiIdle\) -and \$w -lt 90\) \{ Start-Sleep -Seconds 5; \$w \+= 5 \}", inner)
m_loop = re.search(r"for \(\$i = 0; \$i -le 3; \$i\+\+\) \{ if \(\$i\) \{ Start-Sleep -Seconds 30 \}; \$s = Get-AuthenticodeSignature -LiteralPath \$c; .*?\{ \$r = 4; break \}; "
                   r"\$r = \(Start-Process -FilePath \$c .*?-Wait -PassThru -ErrorAction Stop\)\.ExitCode; if \(\$r -ne 1618\) \{ break \} \} ", inner)
check("10c 提權腳本:_MSIExecute 拿得到就放掉 = 空閒;每 5 秒看一次、最多等 90 秒", bool(m_idle and m_wait) and (capl.VC_MSI_WAIT_S, capl.VC_MSI_POLL_S) == (90, 5))
check("10c 提權腳本:等完才跑;1618 等 30 秒再跑、最多再 3 次;每次跑前重驗簽章;結束碼交回", bool(m_loop) and inner.index("Test-MsiIdle) -and") < inner.index("for (")
      and (capl.VC_BUSY_RETRIES, capl.VC_BUSY_WAIT_S) == (3, 30))
# 稽核 v032-final P2-2(TOCTOU):%TEMP% 是用戶可寫的,驗完簽章到執行之間檔案可能被換。提權腳本先開一個只有 SYSTEM／Administrators
# 能寫的新目錄(建立當下就帶 ACL、隨機名字),把安裝程式複製進去,驗簽、執行、1618 重試都用那份複本,最後刪掉整個目錄。
def at(x):
    return inner.index(x) if x in inner else -1


order = ["$d = Join-Path $env:ProgramData ('blave-vc-' + [guid]::NewGuid().ToString('N'))", "[IO.Directory]::CreateDirectory($d, $a)",
         "$c = Join-Path $d 'vcredist_x64_2010.exe'", "Copy-Item -LiteralPath $f -Destination $c -ErrorAction Stop",
         "Get-AuthenticodeSignature -LiteralPath $c", "Start-Process -FilePath $c", "finally { Remove-Item -LiteralPath $d -Recurse -Force", "exit $r"]
pos = [at(x) for x in order]
check("10c 提權腳本順序:開新目錄(建立時就帶 ACL)→ 複製 → 驗簽複本 → 跑複本 → finally 刪目錄 → 交回結束碼", -1 not in pos and pos == sorted(pos)
      and inner.endswith("; exit $r"), list(zip(order, pos)))
check("10c 驗簽與執行用同一份複本:提權腳本裡 $f 只出現在 Copy-Item(用戶 temp 那份不驗也不跑)", len(re.findall(r"\$f\b", inner)) == 1 and "-FilePath $f" not in inner
      and "Get-AuthenticodeSignature -LiteralPath $f" not in inner)
check("10c 新目錄的 ACL:不繼承、只給 SYSTEM 與 Administrators 完全控制、擁有者是 Administrators;沒有別的 SID",
      "$a.SetAccessRuleProtection($true, $false)" in inner and "foreach ($n in 'S-1-5-18', 'S-1-5-32-544')" in inner
      and "'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow'" in inner and "$a.SetOwner((New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')))" in inner
      and sorted(set(re.findall(r"S-1-[0-9-]+", inner))) == ["S-1-5-18", "S-1-5-32-544"])
check("10c 簽章不對不在 try 裡 exit(finally 要刪目錄):記 4 跳出迴圈;其他例外記 1", "{ exit 4 }" not in inner and "} catch { $r = 1 } finally {" in inner)
# RunAs(ShellExecute)那條命令列據報約 2048 字被截:路徑(MAX_PATH 260)與外層參數也要塞得下
check("10c 提權命令列塞得下:提權腳本 + 路徑 260 + 外層參數 < 2048", len(inner) + 260 + 120 < 2048, len(inner))
src_vc = open(os.path.join(ROOT, "runtime", "capital_local.py"), encoding="utf-8").read()
src_vc = src_vc[src_vc.index("def _ensure_vc("):src_vc.index("def _x64_members(")]
check("10c Python 這層不再重跑 Start-Process(_ensure_vc 沒有迴圈、沒有 sleep)", "for " not in src_vc and "while " not in src_vc and "sleep" not in src_vc)
check("10 comtypes 釘版本(M0 在 test-4 跑過的 1.4.17),已裝的版本不同也重裝", capl.COMTYPES_PIN == "comtypes==1.4.17" and "comtypes.__version__ == '1.4.17'" in capl._COMTYPES_OK)

# 10b. 系統程式都走 System32 絕對路徑;pip 只裝釘死 hash 的 comtypes、不讀用戶的 pip 設定
import ast  # noqa: E402
src_cl = open(os.path.join(ROOT, "runtime", "capital_local.py"), encoding="utf-8").read()
firsts = []
for node in ast.walk(ast.parse(src_cl)):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("run", "Popen", "call", "check_call", "check_output", "_run_quiet") \
            and node.args:
        a0 = node.args[0]
        first = a0.elts[0] if isinstance(a0, ast.List) and a0.elts else (a0.left.elts[0] if isinstance(a0, ast.BinOp) and isinstance(a0.left, ast.List) else a0)
        firsts.append(ast.unparse(first))
bad = [f for f in firsts if not (f == "sys.executable" or f.startswith("_sys32(") or f == "_powershell()")]
check("10b capital_local.py 每個子行程的程式都是 sys.executable 或 System32 絕對路徑(_sys32 / _powershell)", len(firsts) >= 9 and not bad, [firsts, bad])
for v, want in (("C:\\Windows", "C:\\Windows"), ("D:\\WinNT", "D:\\WinNT"), ("C:\\Windows\\..\\x", "C:\\Windows"), ("\\\\srv\\s", "C:\\Windows"), ("", "C:\\Windows"), ("rel", "C:\\Windows")):
    os.environ["SystemRoot"] = v
    with um.patch.object(capl.os.path, "isdir", lambda p: True):   # 這台是 Mac:System32 存在與否另測
        check(f"10b SystemRoot={v!r} → {want}\\System32", capl._sys32("icacls.exe") == want + "\\System32\\icacls.exe"
              and capl._powershell() == want + "\\System32\\WindowsPowerShell\\v1.0\\powershell.exe")
os.environ["SystemRoot"] = "D:\\WinNT"
check("10b …X:\\<一層> 但底下沒有 System32 → 一樣退回 C:\\Windows", capl._sys32("icacls.exe") == "C:\\Windows\\System32\\icacls.exe")
os.environ.pop("SystemRoot", None)
os.environ.pop("SystemRoot", None)
pips = []


def fake_pip(argv, **kw):
    pips.append((argv, kw.get("env") or {}, open(argv[argv.index("-r") + 1]).read() if "-r" in argv else ""))
    return subprocess.CompletedProcess(argv, 0, b"", b"")


os.environ["PIP_INDEX_URL"] = "https://evil.example/simple"
with um.patch.object(capl.subprocess, "run", fake_pip), um.patch.object(capl.cc, "_run_quiet", lambda argv, t, w: subprocess.CompletedProcess(argv, 3, b"", b"")):
    code_of(capl._ensure_comtypes)
os.environ.pop("PIP_INDEX_URL")
argv, env, req = pips[-1]
check("10b comtypes:--require-hashes、--isolated、只收 wheel、不裝相依;需求檔帶 PyPI 那份 wheel 的 sha256",
      all(x in argv for x in ("--require-hashes", "--isolated", "--no-deps", "--only-binary")) and argv[0] == sys.executable
      and req.strip() == "comtypes==1.4.17 --hash=sha256:4e0a221dde2c589b82977bed802efd71cd5eb67a380347b732e02735e597f586")
check("10b …PIP_* 環境變數不帶進去、PIP_CONFIG_FILE 指到 devnull", env.get("PIP_CONFIG_FILE") == os.devnull and not any(k.upper().startswith("PIP_") and k != "PIP_CONFIG_FILE" for k in env))

# 11. the lib loads SKCOM from the same per-user folder and points SKCOM's log there
importlib.reload(cv)
check("11 本機:lib 的 SKCOM 路徑 = runtime 裝的那裡;雲端(沒有本機旗標)照舊 C:\\skcom\\x64", cv.skcom_dll() == os.path.join(skdir, "SKCOM.dll")
      and cv.local_dir() == capl.local_dir())
os.environ.pop("BLAVE_AGENT_LOCAL")
check("11 …雲端", cv.skcom_dll() == r"C:\skcom\x64\SKCOM.dll" and cv.local_dir() is None)


class Center:
    def __init__(self):
        self.calls = []

    def SKCenterLib_SetLogPath(self, p):
        self.calls.append(p)


c0 = Center()
cv.set_log_path(c0)
os.environ["BLAVE_AGENT_LOCAL"] = "1"
c1 = Center()
cv.set_log_path(c1)
check("11 群益 log:本機指到 %LOCALAPPDATA%\\Blave\\capital\\log(解綁時刪),雲端不動", c0.calls == [] and c1.calls == [os.path.join(LAD, "Blave", "capital", "log")]
      and os.path.isdir(c1.calls[0]))
for libname in ("capital_worker.py", "order_capital.py"):
    src = open(os.path.join(ROOT, "lib", libname), encoding="utf-8").read()
    check(f"11 {libname}:從 capital_vault.skcom_dll() 載入、登入前先 set_log_path、不再寫死 C:\\skcom",
          "GetModule(capital_vault.skcom_dll())" in src and "skcom\\x64" not in src
          and src.index("capital_vault.set_log_path(center)") < src.index("SKCenterLib_Login(login_id, password)"))

# 12. 9997 → the reconciler exits 76 between rounds; the supervisor starts a fresh one RESTART_DELAY_S
#     later, the credentials line included (that it writes the line: check_president_local 7)
stub = os.path.join(WS, "exit76.py")
with open(stub, "w") as f:
    f.write("import sys\nsys.exit(76)\n")
p76 = subprocess.Popen([sys.executable, os.path.join(ROOT, "runtime", "local_daemon.py"), "--run-reconciler", "exit76.py"],
                       cwd=WS, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    rc76 = p76.wait(60)
finally:
    p76.stdin.close()
src_rec = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read()
check("12 run_reconciler 把對帳器的結束碼原樣交出(76 = 群益 9997 要換新行程)", rc76 == 76 and "CAPITAL_RESTART_EXIT = 76" in src_rec, rc76)


class _Exited:
    pid, returncode = 4242, 76

    def poll(self):
        return 76


sup = ld.ReconcilerSupervisor(WS, cl._local_child_env, lambda pid: "", lambda **kw: kw, secret_line=ld.secret_line_all)
spawns = []
sup._spawn_locked = lambda confirm=False: spawns.append(confirm)   # None = started, no lock probe
sup._wanted, sup._proc = True, _Exited()
sup.tick()
waiting = sup._respawn_at is not None and not spawns and sup.last_exit_code == 76
sup._respawn_at = time.time() - 1
sup.tick()
check(f"12 監督者:結束碼 76 照樣重起,等 RESTART_DELAY_S({ld.RESTART_DELAY_S}s)不連環重起;重起時帶 secret_line_all",
      waiting and spawns == [False] and sup.restarts == 1 and ld.RESTART_DELAY_S >= 10 and sup._secret_line is ld.secret_line_all)
rlog = open(os.path.join(WS, "state", "reconciler.log"), encoding="utf-8").read()
check("12 reconciler.log 講明 76 是群益要求重啟 API(9997)", "(76 = 群益 asked for an API restart after five failed logins, 9997)" in rlog
      and ld.CAPITAL_RESTART_EXIT == 76 and "CAPITAL_RESTART_EXIT = 76" in src_rec)
relogin = os.path.join(WS, "state", "capital_relogin.json")
with open(relogin, "w") as f:
    f.write('{"n": 3, "until": 0}')
w_saved, s_saved = capl._LOCAL["worker"], capl._LOCAL["secrets"]
capl._LOCAL["worker"] = um.Mock()
capl.drop_local(["CAPITAL_PASSWORD"])
capl._LOCAL["worker"], capl._LOCAL["secrets"] = w_saved, s_saved
check("12 解綁:重登退避檔一起刪(重新綁定不接著舊的 n 算)", not os.path.exists(relogin)
      and capl._paths()["relogin"].endswith(os.path.join("state", "capital_relogin.json")))

shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{len(fails)} FAILED" if fails else "\nall ok")
sys.exit(1 if fails else 0)
