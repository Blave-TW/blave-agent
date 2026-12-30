"""統一期貨 (President) cloud connect: the deterministic machine side.

Same shape as runtime/capital_connect.py (whose one-time key, envelope and ACL
helpers it reuses): every step is a command with a fixed outcome, the outcome is
written to state/president_connect.json, and the portfolio report carries it as
`president_connect` — the one status the web reads. Nothing goes through the
agent. Windows cloud boxes only in v1.

Steps, in the order the page walks them (certificate BEFORE the account: the
certificate is the thing a user is most likely not to have — nobody types a
password for nothing):
  president_setup    unitrade (pinned) into the worker's python; cryptography
                     into this one (the envelope and the pfx check run here).
  president_pfx_key  one-time RSA key; the ack carries the public half.
  president_pfx      {key_id, envelope}: the user's .pfx + its password, sealed
                     in the browser. Opened and checked HERE (a wrong password
                     never reaches the broker — the SDK sends the trading
                     password before it opens the certificate, so a bad pfx
                     would cost a login try), then stored as
                     credentials/president.pfx (fixed name: the user's file
                     name carries the national id), its password into the
                     vault. No login: every login is the user's press
                     (president_probe / president_host). Works before the
                     account is bound — the vault then holds only the
                     certificate password until the bind adds the rest.
  credentials        the 自動下單 page's account row (command_listener
                     ._cmd_credentials → divert_credentials here): account +
                     trading password. The password goes to the vault, .env
                     gets sentinels, the fixed certificate path and BOTH hosts
                     (president_url and president_test_url), so switching
                     environments never rewrites .env. A new account starts in
                     the TEST environment ("live": false); a rebind of the same
                     account keeps the one it was in; a president_url in the
                     bind picks one explicitly (normalize_host). The status
                     says `creds_saved` afterwards.
  president_probe    `lib/president_worker.py --once`: the user's 「確認登入」 — one real
                     login, even after a failed one stopped logins (lib STOP).
                     Logs in to whichever environment is current.
  president_host     {"env": "test"|"live"} or {"url": <as the user pasted it>}:
                     switch environments (the vault's "live"), then the probe.
                     統一 opens production API access only after the user
                     placed one order on the TEST host with the test account
                     their broker mailed (same password, same certificate) and
                     reported it; "營業員說開好了" is {"env": "live"}. Only the
                     two hosts in HOSTS are accepted. Switching to test removes
                     the worker service and the account snapshot. {"env":
                     "live"} with no accepted test order = the user skipped the
                     test section (production access already open): the status
                     says `test_skipped` and the page greys those rows out.
  president_pfx_local {key_id, envelope}: RETIRED — the platform no longer sends
                     it (憑證e總管 cannot run on the cloud box's Windows Server,
                     so nothing can put a certificate under LOCAL_CERT_DIR any
                     more; the only path is president_pfx from the user's own
                     PC). Kept so an older web build still gets an answer:
                     the envelope carries only the password, the newest file
                     in LOCAL_CERT_DIR the password opens and that has not
                     expired is COPIED to credentials/president.pfx; same
                     vault write as president_pfx, no login.
  president_test_order  test environment only: one TMF near-month market IOC buy
                     through runtime/president_test_order.py (see there for why
                     IOC); its time and order number are what the user reads to
                     the broker.
  president_finish   `lib/president_worker.py --install` (NSSM, LocalSystem);
                     only after a probe passed on the PRODUCTION host.

Any other way to get the certificate onto the machine is one more command that
ends where president_pfx ends: the `cert` section with its own `source`. Add
its name to COMMANDS and _JOBS, and to the api allow-list.

Vault (<base>/credentials/president_vault.json, = lib/president_vault.VAULT)
and president.pfx: SYSTEM + Administrators only. Unlike 群益's, both must be
readable by SYSTEM: the worker runs as LocalSystem, the reconciler as
Administrator. On a cloud box the agent's shell is SYSTEM too, so this keeps the
secrets and the production switch out of .env and out of the agent's ordinary
paths — it is not a wall against SYSTEM set on bypassing it.

Never put a secret, a pfx byte, a certificate subject (it carries the national
id) or a broker message into a return value, an exception, the status or a log.
"""
import base64
import hashlib
import hmac
import importlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

import atomic_file
import capital_connect as cc

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
IS_WINDOWS = os.name == "nt"

COMMANDS = ("president_setup", "president_pfx_key", "president_pfx", "president_pfx_local",
            "president_probe", "president_host", "president_test_order", "president_finish")
UNITRADE_PIN = "unitrade==1.0.0.7"
LIVE_URL = "https://viploginm.pfctrade.com"
# the broker's mail writes test167.pfctrade.com; its TLS certificate covers only
# *.testpfctrade.com (lib/president_vault TEST_HOST_SUFFIX), so that is the URL used
TEST_URL = "https://test167.testpfctrade.com"
ENV_URLS = {"test": TEST_URL, "live": LIVE_URL}
HOSTS = {"test167.pfctrade.com": "test", "test167.testpfctrade.com": "test",
         "viploginm.pfctrade.com": "live"}
# where 憑證e總管 saves for the account it runs under; RDP logs in as Administrator
LOCAL_CERT_DIR = r"C:\Users\Administrator\PSCCA"
# 待補(Wei 提供):統一(PSC)憑證的 issuer 與 OU 字串。補上之前,上傳只檢查檔案用那組密碼
# 打得開、裡面有私鑰、還沒過期;status 的 cert.issuer_checked 照實寫 false。
CERT_ISSUER_MARK = None
CERT_OU_MARK = None
PROBE_TIMEOUT_S = 150
SETUP_TIMEOUT_S = 900
FINISH_TIMEOUT_S = 240
TEST_ORDER_TIMEOUT_S = 150  # login 30 + reply wait 15 + a close-out login and wait if it ever fills
SWEEP_RETRY_S = 2  # after a failed step-end write: retried this often,
SWEEP_FOR_S = 300  # for this long
VAULT_PW_PREFIX = "vault:"
CA_SENTINEL = "vault:ca"
_ACCOUNT, _SECRET, _CA_PW = "president_account", "president_password", "president_ca_password"
# lib/president_worker.py's LoginError classes → the page's states
LOGIN_STATES = {"CERT_MISMATCH": "cert_mismatch", "CERT": "cert", "PASSWORD": "password",
                "MAINTENANCE": "maintenance", "TIMEOUT": "timeout", "NON_TEST_SERVER": "unknown",
                "UNKNOWN": "unknown", "BUSY": "timeout"}  # BUSY: another login held the machine's login lock

_SECTIONS = ("setup", "cert", "probe", "test_order", "worker")
# every step that logs in (or, for finish, starts what logs in): needs the bind AND the certificate
_LOGIN_CMDS = ("president_probe", "president_host", "president_test_order", "president_finish")
# desktop state, this process only (see "desktop app" below)
_LOCAL = {"key": None, "secrets": None, "pending": None, "worker": None, "on_secrets": None,
          "on_ready": None, "resume": False}   # resume: the step that just ran hands its lock to _resume_job
RESUME_STEP = "president_local:resume"  # = shell/renderer/president.js PRES_BUSY_STEP
CUT = "interrupted"         # desktop: the state of a login / test order cut off by a restart: no answer, the user's press goes on (= president.js)
PRESSED_ENV = "BLAVE_PRESIDENT_PRESSED_AT"   # = lib/president_vault.PRESSED_ENV
RESUME_WAIT_S = 300         # after a daemon start, a key change left half way waits this long for the hand-over
RESUME_REBOUND_S = 30       # … and this long after one that did not fit: the app tries the set before it next
_RESUME = {"by": None}      # epoch s: past it, that key change is ended (sweep_at_start, local_tick)
_busy = threading.Lock()
_status_lock = threading.Lock()


def _paths():
    cred = os.path.join(os.path.dirname(WORKSPACE), "credentials")
    return {
        "cred": cred,
        "vault": os.path.join(cred, "president_vault.json"),
        "pfx": os.path.join(cred, "president.pfx"),
        "key": os.path.join(cred, "president_pfx_key.json"),
        "logs": os.path.join(cred, "president_logs"),  # = lib/president_vault.SDK_LOG_DIR
        "legacy_logs": os.path.join(WORKSPACE, "state", "president_logs"),
        "status": os.path.join(WORKSPACE, "state", "president_connect.json"),
        "probe": os.path.join(WORKSPACE, "state", "president_probe.json"),
        "test_order": os.path.join(WORKSPACE, "state", "president_test_order.json"),
        "login_stop": os.path.join(WORKSPACE, "state", "president_login_stop.json"),  # = lib/president_vault.STOP
        "snapshot": os.path.join(WORKSPACE, "state", "president_account.json"),
        "worker": os.path.join(WORKSPACE, "lib", "president_worker.py"),
        "test_order_script": os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "president_test_order.py"),
    }


def _refuse(code, text=""):
    raise ValueError(f"{code}: {text}" if text else code)


# ── status (state/president_connect.json) ────────────────────────────────────

def _blank():
    return {"v": 1, "updated_at": None, "busy": None, "env": None, "creds_saved": False,
            "test_skipped": False, **{s: {"status": "idle", "at": None} for s in _SECTIONS}}


def read_status():
    """The report's `president_connect`; None = never started on this machine."""
    try:
        st = atomic_file.load_json(_paths()["status"], encoding="utf-8")
    except (OSError, ValueError):
        return None
    return st if isinstance(st, dict) else None


def _update(section=None, create=True, reset=False, **fields):
    with _status_lock:
        st = read_status()
        if st is None:
            if not create:
                return None
            st = _blank()
        now = int(time.time())
        if section:
            cur = {} if reset or not isinstance(st.get(section), dict) else st[section]
            cur.update(fields, at=now)
            st[section] = cur
        else:
            st.update(fields)
        st["updated_at"] = now
        path = _paths()["status"]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with atomic_file.replacing(path, encoding="utf-8") as f:
            json.dump(st, f)
        return st


# ── vault + certificate file ─────────────────────────────────────────────────

def lib_supports_vault(workspace=None):
    """The workspace's lib must take production from the vault (ce830b7): an
    older one reads PRESIDENT_LIVE from .env and this bind would never reach
    the production host."""
    path = os.path.join(workspace or WORKSPACE, "lib", "president_vault.py")
    try:
        with open(path, encoding="utf-8") as f:
            src = f.read()
    except OSError:
        return False
    return "def live():" in src and "president_vault.json" in src


def account_fp(account):
    return hashlib.sha256(f"president-account-v1\0{account}".encode()).hexdigest()[:16]


def vault_fingerprint(account, password):
    # .env's account identity (command_listener._account_identity) hashes the
    # credential VALUES: a constant sentinel would make every rebind look alike
    return hashlib.sha256(f"president-vault-v1\0{account}\0{password}".encode()).hexdigest()[:16]


def _read_vault():
    try:
        with open(_paths()["vault"], encoding="utf-8") as f:
            v = json.load(f)
    except (OSError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def _write_private(path, data):
    """Write `data` (bytes) to `path`, readable by SYSTEM + Administrators only,
    ACL set before the rename; the plaintext tmp is removed on any failure."""
    cred = _paths()["cred"]
    cc._restrict_dir(cred)  # credentials\ first: provisioning leaves it inheriting C:\

    def _system_admins_only(tmp):  # strict, not cc.restrict_admins: a failed ACL must refuse the write
        if IS_WINDOWS:
            cc._icacls(tmp, "/inheritance:r", "/grant:r", "*S-1-5-18:F", "*S-1-5-32-544:F")

    with atomic_file.replacing(path, "wb", prepare=_system_admins_only) as f:
        f.write(data)


def normalize_host(url):
    """The environment a pasted login address names: "test" or "live", else
    HOST_NOT_ALLOWED. Takes what the user copies from the broker's mail —
    bare host or with http(s)://, a trailing slash, surrounding spaces — and
    nothing else: no path, port, query or user part."""
    from urllib.parse import urlsplit
    raw = str(url or "").strip()
    if not raw or len(raw) > 200:
        _refuse("HOST_NOT_ALLOWED", "not a 統一 login host")
    parts = urlsplit(raw if "://" in raw else "https://" + raw)
    try:
        port = parts.port
    except ValueError:
        port = -1
    host = (parts.hostname or "").lower().rstrip(".")
    if (parts.scheme.lower() not in ("http", "https") or port is not None or parts.username
            or parts.password or parts.query or parts.fragment or parts.path not in ("", "/")
            or host not in HOSTS):
        _refuse("HOST_NOT_ALLOWED", "not a 統一 login host")
    return HOSTS[host]


def current_env():
    """"live" only when the vault says so (lib/president_vault.live()'s rule).
    Desktop: the bundle the app handed over (there is no vault file)."""
    if _LOCAL["secrets"] is not None:
        return "live" if _LOCAL["secrets"]["live"] is True else "test"
    return "live" if _read_vault().get("live") is True else "test"


def _env_urls_ok():
    """.env carries both hosts (a bind before the test environment existed wrote
    only president_url; the lib would then refuse the test host)."""
    env = {}
    try:
        with open(os.path.join(WORKSPACE, ".env"), encoding="utf-8-sig") as f:
            for line in f:
                k, sep, v = line.strip().partition("=")
                if sep:
                    env[k.strip().casefold()] = v.strip().strip("'\"")
    except OSError:
        return False
    return env.get("president_url") == LIVE_URL and env.get("president_test_url") == TEST_URL


def _write_vault(d):
    try:
        _write_private(_paths()["vault"], json.dumps(d).encode("utf-8"))
    except Exception as e:
        _refuse("VAULT_FAILED", type(e).__name__)


def divert_credentials(env, local=False):
    """_cmd_credentials hook: the trading password → the vault, production
    switched on there, sentinels + the fixed certificate path and production
    host → .env. Returns the env mapping to write. Unchanged on the desktop;
    refused on a cloud box that is not Windows (v1) — written as is there, the
    trading password would sit in .env with no way to production — and for any
    統一 write without both the account and a real password: a lone password
    (or certificate password) would land in .env as plaintext, a lone account
    or sentinel would point .env at a vault written for someone else.
    Refused BUSY while a 統一 step runs in this process: president_pfx writes
    the vault too, and the two would overwrite each other. The lock is
    in-process (the chat bind runs this from another process, where the
    on-disk `busy` must not be swept either — it would mark a live step
    INTERRUPTED); run_pfx covers that side by re-reading the vault."""
    if not any(k.casefold().startswith("president_") for k in env):
        return env
    if local:
        return env
    if not IS_WINDOWS:
        _refuse("NOT_WINDOWS", "統一期貨 needs a Windows cloud machine in this version")
    vals = {k.casefold(): v for k, v in env.items()}
    account, password = vals.get(_ACCOUNT), vals.get(_SECRET)
    if not account or not password or password.startswith(VAULT_PW_PREFIX):
        _refuse("INCOMPLETE", "統一期貨 takes the account and the trading password together")
    if not lib_supports_vault():
        _refuse("LIB_OUTDATED", "update the workspace before binding 統一期貨")
    if not _busy.acquire(blocking=False):
        _refuse("BUSY", f"another 統一 step is running ({(read_status() or {}).get('busy')})")
    try:
        return _divert(env, account, password)
    finally:
        _busy.release()


def _divert(env, account, password):
    p = _paths()
    afp = account_fp(account)
    old = _read_vault()
    same = old.get("account_fp") == afp
    asked = next((v for k, v in env.items() if k.casefold() == "president_url"), None)
    if asked is not None:
        target = normalize_host(asked)
    else:
        # 統一 opens production only after a test-host order, so a new account
        # starts on the test host; the permission is the account's, so a
        # rebind of the same account stays where it was
        target = "live" if same and old.get("live") is True else "test"
    # the certificate stays when it is this account's, or nobody's yet (uploaded
    # before the first bind — the page asks for it first); another account's goes
    keep_cert = (same or old.get("account_fp") is None) and os.path.isfile(p["pfx"])
    carry = old.get(_CA_PW) if keep_cert and _CA_PW in old else None
    vault = {_SECRET: password, "live": target == "live", "account_fp": afp}
    if carry is not None:
        vault[_CA_PW] = carry
    _write_vault(vault)
    if not same:
        _drop_readings()
    if carry is None:
        # a certificate left from another account (or none): upload again
        try:
            os.remove(p["pfx"])
        except OSError:
            pass
        _update("cert", create=False, reset=True, status="idle")
    for sec in ("probe", "worker") + (() if same else ("test_order",)):
        _update(sec, create=False, reset=True, status="idle")
    if same and target == "live":
        _update(env=target, creds_saved=True)
    else:
        # a skip recorded for another account is not this one's (the desktop's rule), and
        # a skip means production: a rebind that names the test host ends it
        _update(env=target, creds_saved=True, test_skipped=False)
    if target == "test" and old.get("live") is True:
        _leave_production()
    drop = (_SECRET, _CA_PW, "president_ca_path", "president_url", "president_test_url")
    out = {k: v for k, v in env.items() if k.casefold() not in drop}
    out[_SECRET] = VAULT_PW_PREFIX + vault_fingerprint(account, password)
    out[_CA_PW] = CA_SENTINEL
    out["president_ca_path"] = p["pfx"]
    out["president_url"] = LIVE_URL
    out["president_test_url"] = TEST_URL
    return out


def drop_vault(names=None):
    """Unbind / eviction hook: the vault (and so the production switch), the
    certificate, a pending key and the status go; the worker service is asked
    to remove itself. `names` (credentials_remove) — only when they are 統一's."""
    if names is not None and not any(str(n).casefold().startswith("president_") for n in names):
        return
    local = _LOCAL["secrets"] is not None or os.environ.get("BLAVE_AGENT_LOCAL") == "1"
    if local:
        _LOCAL["worker"].stop("unbound")
        _LOCAL["secrets"] = None
    p = _paths()
    for path in (p["vault"], p["pfx"], p["key"], p["status"], p["snapshot"], p["probe"]):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as e:
            print(f"[president_connect] {os.path.basename(path)} not removed ({type(e).__name__})",
                  file=sys.stderr)
    # the SDK's logs carry the login id; the worker may still be writing while it stops
    for path in (p["logs"], p["legacy_logs"]):
        if os.path.lexists(path):
            shutil.rmtree(path, ignore_errors=True)
            if os.path.lexists(path):
                print(f"[president_connect] {os.path.basename(path)} not fully removed", file=sys.stderr)
    _uninstall_worker()


def _drop_readings():
    """Another account from here on: the old one's snapshot and 「確認登入」 reading go, or a worker started
    after hours would carry them as the new account's. Desktop: after its worker stopped (a live one
    writes the snapshot back every minute); a cloud service may still do that until the next close — the
    other account's 「確認登入」 reading wins then (lib/president_worker._carried_snapshot)."""
    p = _paths()
    for path in (p["snapshot"], p["probe"]):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as e:
            print(f"[president_connect] {os.path.basename(path)} not removed ({type(e).__name__})",
                  file=sys.stderr)


def _uninstall_worker():
    if os.environ.get("BLAVE_AGENT_LOCAL") == "1":  # desktop: the daemon's own child, no NSSM
        _LOCAL["worker"].stop("worker removed")
        return
    if not IS_WINDOWS:
        return
    p = _paths()
    py = cc._python_for_worker()
    if py and os.path.isfile(p["worker"]):
        try:  # not waited for: a stopping service can take a minute
            subprocess.Popen([py, p["worker"], "--uninstall"], **cc._kw(
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        except OSError as e:
            print(f"[president_connect] worker uninstall not started ({type(e).__name__})",
                  file=sys.stderr)


def _leave_production():
    """Nothing trades in the test environment: the worker service goes, and so
    does its account snapshot, so lib/account_president and the order lib's
    snapshot checks fail at once instead of reading a production snapshot for
    five more minutes."""
    _uninstall_worker()
    try:
        os.remove(_paths()["snapshot"])
    except FileNotFoundError:
        pass
    except OSError as e:
        print(f"[president_connect] snapshot not removed ({type(e).__name__})", file=sys.stderr)
    _update("worker", create=False, reset=True, status="idle")


# ── certificate check ────────────────────────────────────────────────────────

def inspect_pfx(pfx, password):
    """→ {not_after, not_after_ts, issuer_checked}. Opens the file the way the
    SDK will: wrong password / not a certificate / no key / expired are refused
    here, before any broker contact."""
    c = cc._crypto()
    if len(pfx) > cc.PFX_MAX_BYTES:
        _refuse("PFX_TOO_LARGE", f"over {cc.PFX_MAX_BYTES} bytes")
    loaded = None
    for pw in ([None, b""] if not password else [password.encode("utf-8")]):
        try:
            loaded = c["pkcs12"].load_key_and_certificates(pfx, pw)
            break
        except Exception:
            continue
    if loaded is None:
        if cc._looks_like_pfx(pfx):
            _refuse("PFX_PASSWORD", "the certificate password does not open this file")
        _refuse("PFX_INVALID", "not a certificate file")
    key, cert, _extra = loaded
    if key is None or cert is None:
        _refuse("PFX_INVALID", "no certificate with a private key inside")
    oid = c["x509"].NameOID
    checked = CERT_ISSUER_MARK is not None or CERT_OU_MARK is not None
    if CERT_ISSUER_MARK is not None and CERT_ISSUER_MARK not in cert.issuer.rfc4514_string():
        _refuse("PFX_NOT_PRESIDENT", "not a 統一期貨 certificate")
    if CERT_OU_MARK is not None and CERT_OU_MARK not in [
            a.value for a in cert.subject.get_attributes_for_oid(oid.ORGANIZATIONAL_UNIT_NAME)]:
        _refuse("PFX_NOT_PRESIDENT", "not a 統一期貨 certificate")
    not_after = getattr(cert, "not_valid_after_utc", None)
    if not_after is None:  # cryptography < 42
        import calendar
        exp = calendar.timegm(cert.not_valid_after.timetuple())
    else:
        exp = int(not_after.timestamp())
    if exp <= time.time():
        e = ValueError("PFX_EXPIRED: this certificate has expired — renew it first")
        e.not_after = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(exp))  # a date, nothing personal
        raise e
    return {"not_after": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(exp)), "not_after_ts": exp,
            "issuer_checked": checked}


# ── the steps ────────────────────────────────────────────────────────────────

def _python():
    if os.environ.get("BLAVE_AGENT_LOCAL") == "1":
        return sys.executable  # the desktop's venv: unitrade goes where the worker runs
    py = cc._python_for_worker()
    if not py:
        _refuse("PYTHON_MISSING", "python.exe not found")
    return py


def _pip(py, spec, timeout):
    """pip install that ignores the user's Python and pip setup: a PYTHONHOME / PYTHONPATH from a
    GIS or old installer makes the interpreter load another Python's modules, and PIP_* or pip.ini
    swaps the index (a different index is different code). capital_local's comtypes install is the
    same rule."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "PIP_"))}
    # the app's own two come back (shell/enginesetup.pyChildEnv does the same): UTF-8 stdio on Windows, and
    # the packaged build keeps __pycache__ out of the signed bundle
    env.update({k: os.environ[k] for k in ("PYTHONUTF8", "PYTHONPYCACHEPREFIX") if k in os.environ})
    return cc._run_quiet([py, "-m", "pip", "install", "--isolated", "--quiet", "--disable-pip-version-check", spec],
                         timeout, "pip", env=env)


def run_setup(push=None):
    _update("setup", status="running", error=None)
    if push:
        push()
    failed = []
    try:
        py = _python()
        r = _pip(py, UNITRADE_PIN, SETUP_TIMEOUT_S)
        if r.returncode != 0 or cc._run_quiet([py, "-c", "import unitrade.unitrade"], 120,
                                              "import").returncode != 0:
            failed.append("unitrade")
    except (RuntimeError, ValueError):
        failed.append("unitrade")
    try:
        import cryptography  # noqa: F401
    except ImportError:
        try:
            ok = _pip(sys.executable, "cryptography", 600).returncode == 0
        except RuntimeError:
            ok = False
        if not ok:
            failed.append("cryptography")
    if failed:
        _update("setup", status="failed", error="SETUP_FAILED:" + ",".join(failed))
        _refuse("SETUP_FAILED", ", ".join(failed))
    _update("setup", status="ok", error=None)
    return {"setup": "ok"}


def probe_state(obj, exit_code):
    """president_worker --once's probe file + exit → the status `probe` fields.
    Only a class leaves here — never the broker's or the SDK's text."""
    if not isinstance(obj, dict):
        return {"state": "timeout" if exit_code is None else "unknown"}
    if obj.get("ok") and exit_code == 0:
        return {"state": "ok", "equity_read": obj.get("equity") is not None,
                "test_mode": obj.get("test_mode") is True}
    err = str(obj.get("error") or "")
    for kind, state in LOGIN_STATES.items():
        if f"login failed: {kind} " in err or err.endswith(f"login failed: {kind}"):
            return {"state": state}
    if "missing from .env" in err or "vault" in err:
        return {"state": "no_credentials"}
    return {"state": "unknown"}


def _worker_run(flag, timeout, what, argv=None):
    """→ returncode: None = timed out / could not start, -1 = anything else blew up
    before or around the child. Never raises: the caller's section must leave
    "running" whatever happened — the page waits on it."""
    try:
        if _LOCAL["secrets"] is not None:  # desktop: the child logs in with the stdin line
            return _local_run(flag, timeout, what, argv=argv).returncode
        return cc._run_quiet([_python()] + (argv or [_paths()["worker"], flag]), timeout, what).returncode
    except RuntimeError:
        return None
    except Exception as e:
        print(f"[president_connect] {what} failed to run ({type(e).__name__})", file=sys.stderr)
        return -1


def run_probe(push=None):
    env = current_env()
    _update("probe", status="running", reset=True, env=env)
    if push:
        push()
    p = _paths()
    started = time.time() - 1
    rc = _worker_run("--once", PROBE_TIMEOUT_S, "probe")
    try:
        obj = atomic_file.load_json(p["probe"], encoding="utf-8")
        if not isinstance(obj, dict) or (obj.get("read_at") or 0) < started:
            obj = None  # a file left by an earlier probe says nothing about this one
    except (OSError, ValueError):
        obj = None
    st = dict(probe_state(obj, rc), env=env)
    _update("probe", status="ok" if st["state"] == "ok" else "failed", **st)
    return st


def run_pfx(args, push=None):
    return _import_cert(args, push, "upload", lambda pfx, password: (pfx, inspect_pfx(pfx, password)))


def run_pfx_local(args, push=None):
    return _import_cert(args, push, "local", _pick_local)


def _local_candidates():
    """PSCCA's .pfx files, newest first. An unreadable folder or file counts as
    absent: an OSError's text carries the path, the file name the national id."""
    try:
        names = os.listdir(LOCAL_CERT_DIR)
    except OSError:
        return []
    found = []
    for name in names:
        path = os.path.join(LOCAL_CERT_DIR, name)
        if not name.lower().endswith(".pfx") or os.path.islink(path):
            continue
        try:
            if os.path.isfile(path):
                found.append((os.path.getmtime(path), path))
        except OSError:
            continue
    return [path for _, path in sorted(found, reverse=True)]


def _pick_local(sent, password):
    """→ (bytes, meta) of the newest PSCCA file the password opens and that has
    not expired; all failing → the newest one's code."""
    if sent:
        _refuse("ENVELOPE_INVALID", "this step takes the certificate password only")
    first = None
    for path in _local_candidates():
        try:
            with open(path, "rb") as f:
                data = f.read(cc.PFX_MAX_BYTES + 1)
        except OSError:
            continue
        try:
            return data, inspect_pfx(data, password)
        except ValueError as e:
            first = first or e
    if first is None:
        _refuse("PFX_NONE_FOUND", "no certificate file in the 憑證e總管 folder")
    raise first


def _import_cert(args, push, source, pick):
    _update("cert", status="importing", error=None, source=source)
    if push:
        push()
    p = _paths()
    try:
        pfx, password = cc.open_envelope(args["key_id"], args["envelope"], key_path=p["key"])
        pfx, meta = pick(pfx, password)
        bound = _read_vault()  # may be empty or hold only a certificate password: the bind comes after
        try:
            _write_private(p["pfx"], pfx)
        except Exception as e:
            _refuse("VAULT_FAILED", type(e).__name__)
        # re-read right before the write: a bind from another process (the chat
        # bind) in between must not be rolled back by this step's older copy
        vault = _read_vault()
        try:
            if vault.get("account_fp") != bound.get("account_fp"):
                _refuse("REBOUND", "the account changed during the upload — upload the certificate again")
            _write_vault(dict(vault, **{_CA_PW: password}))
        except Exception:
            # the new certificate must not stay next to the old (or no) password:
            # a login would try it with that one and spend a broker try
            try:
                os.remove(p["pfx"])
            except OSError:
                pass
            raise
        pfx = password = None
    except Exception as e:
        _update("cert", status="failed", error=cc._code(e, "IMPORT_FAILED"))
        raise
    # no login here: a passed probe with the previous certificate says nothing about this one
    _update("probe", reset=True, status="idle")
    _update("cert", status="ok", error=None, source=source, not_after=meta["not_after"],
            issuer_checked=meta["issuer_checked"])
    return {"cert": {"not_after": meta["not_after"], "issuer_checked": meta["issuer_checked"]}}


def run_host(args, push=None):
    """Switch environments, then log in once there (the user's press: a real login)."""
    target = args["env"] if "env" in args else normalize_host(args["url"])
    if not _env_urls_ok():
        _refuse("REBIND", "bind the account again — this binding predates the test environment")
    vault = _read_vault()
    if not vault.get(_SECRET):
        _refuse("NOT_BOUND", "save the account and trading password first")
    if (vault.get("live") is True) != (target == "live"):
        _write_vault(dict(vault, live=target == "live"))
    st = read_status() or {}
    if target == "test":
        _update(env=target)
        _leave_production()
        if "env" in args and st.get("test_skipped"):
            # back from a skip (the desktop's rule): {"env": "test"} is the switch only —
            # the test-host row takes the login with the URL from the broker's mail, so no
            # probe against the default test host here. A {"url"} IS that row's press.
            _update(env=target, test_skipped=False)
            _update("probe", reset=True, status="idle")
            return {"env": target, "url": ENV_URLS[target]}
        _update(test_skipped=False)
        return {"env": target, "url": ENV_URLS[target], "probe": run_probe(push)}
    # production before an accepted test order = the user skipped the test section
    # (production access already open); the page greys those rows out, they stay doable
    _update(env=target, test_skipped=(st.get("test_order") or {}).get("status") != "ok")
    return {"env": target, "url": ENV_URLS[target], "probe": run_probe(push)}


def _taipei_iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.gmtime(ts + 8 * 3600))


def test_order_state(obj, exit_code):
    """runtime/president_test_order.py's result file + exit → the fields that
    leave: a class, the time, the contract, the order number and the broker's
    status CODE — never its text."""
    if not isinstance(obj, dict):
        return {"state": "timeout" if exit_code is None else "unknown"}
    out = {k: obj[k] for k in ("productid", "orderno", "statuscode") if isinstance(obj.get(k), str)}
    if isinstance(obj.get("sent_at"), (int, float)):
        out.update(at=_taipei_iso(obj["sent_at"]), at_ts=int(obj["sent_at"]))
    if obj.get("result") in ("accepted", "rejected", "no_reply", "not_sent", "live_refused"):
        out["state"] = obj["result"]
        out["filled"] = obj.get("filled") is True
        if out["filled"]:
            out["closed"] = obj.get("closed") is True
        return out
    err = str(obj.get("error") or "")
    for kind, state in LOGIN_STATES.items():
        if f"login failed: {kind} " in err or err.endswith(f"login failed: {kind}"):
            return dict(out, state=state)
    return dict(out, state="unknown")


def run_test_order(push=None):
    _update("test_order", status="running", reset=True)
    if push:
        push()
    p = _paths()
    started = time.time() - 1
    rc = _worker_run(None, TEST_ORDER_TIMEOUT_S, "test order", argv=[p["test_order_script"], WORKSPACE])
    try:
        obj = atomic_file.load_json(p["test_order"], encoding="utf-8")
        if not isinstance(obj, dict) or (obj.get("read_at") or 0) < started:
            obj = None
    except (OSError, ValueError):
        obj = None
    st = test_order_state(obj, rc)
    _update("test_order", status="ok" if st["state"] == "accepted" else "failed", **st)
    return st


def run_finish(push=None):
    st = read_status() or {}
    if current_env() != "live":
        _refuse("TEST_ENV", "switch to the production host first — the worker never runs on the test host")
    probe = st.get("probe") or {}
    if probe.get("state") != "ok" or probe.get("env") != "live":
        # a probe that passed on the test host says nothing about production access
        _refuse("PROBE_NOT_OK", "login has not passed on the production host yet")
    _update("worker", status="running", error=None, retry_at=None)
    if push:
        push()
    try:
        r = cc._run_quiet([_python(), _paths()["worker"], "--install"], FINISH_TIMEOUT_S, "install")
        if r.returncode == MARKET_CLOSED_EXIT:
            _refuse("MARKET_CLOSED", "the market is closed and there is no reading of the account to start from")
        if r.returncode != 0:
            _refuse("WORKER_FAILED", "the 統一 worker did not start with a good snapshot")
    except Exception as e:
        code, closed_until = cc._code(e, "WORKER_FAILED"), None
        if code == "MARKET_CLOSED":
            try:
                closed_until = _closed_until(atomic_file.load_json(
                    os.path.join(WORKSPACE, "state", "president_account.json"), encoding="utf-8"))
            except (OSError, ValueError):
                pass
        _update("worker", status="failed", error=code, retry_at=closed_until)
        raise
    _update("worker", status="ok", error=None, ok_at=int(time.time()))
    return {"worker": "ok"}


# ── dispatch ─────────────────────────────────────────────────────────────────

def _sweep_interrupted(drop_pfx=True, retry=True):
    """A runtime publish restarts the bridge and kills a Deferred mid-step: the
    status keeps `busy` and a section stuck at running/importing. An upload killed
    between the pfx write and the vault write leaves a new certificate next to the
    old (or no) password — a login would spend a broker try with it, so it goes.
    Raises OSError when the status cannot be read or written; a file that is not JSON
    holds no `busy` to clear (the next _update starts it over)."""
    if not _busy.acquire(blocking=False):
        return
    try:
        _end_step(drop_pfx=drop_pfx, retry=retry, only_if_busy=True)
    except ValueError:
        pass
    finally:
        _busy.release()


def _end_step(drop_pfx=False, retry=True, only_if_busy=False):
    """A step's end (or its remains): `busy` off, a section it left at running/importing
    failed INTERRUPTED — in one write. Caller holds _busy. No status file = nothing to
    end; any other read or write failure raises (a silent return would leave `busy`).
    drop_pfx: only for a step that was killed — a step that ran to its end cleaned up
    after itself, and a cert stuck at importing there (its failure write failed too)
    may sit next to the certificate still in use. retry=False: one replace attempt, so
    the background sweep holds _busy for milliseconds, not the replace backoff."""
    path = _paths()["status"]
    with _status_lock:
        try:
            st = atomic_file.load_json(path, encoding="utf-8")
        except FileNotFoundError:
            return
        if not isinstance(st, dict) or (only_if_busy and not st.get("busy")):
            return
        now = int(time.time())
        stuck = [sec for sec in _SECTIONS
                 if isinstance(st.get(sec), dict) and st[sec].get("status") in ("running", "importing")]
        if not stuck and not st.get("busy"):
            return
        if drop_pfx and "cert" in stuck:
            try:
                os.remove(_paths()["pfx"])
            except OSError:
                pass
        for sec in stuck:
            cut = _cut_login(st[sec].get("at")) if sec in ("probe", "test_order") and _is_local() else {}
            st[sec].update({"status": "failed", "error": "INTERRUPTED", **cut}, at=now)
        st["busy"] = None
        st["updated_at"] = now
        with atomic_file.replacing(path, encoding="utf-8",
                                   replace=None if retry else os.replace) as f:
            json.dump(st, f)


def _is_local():
    return os.environ.get("BLAVE_AGENT_LOCAL") == "1"


def _login_answer(since):
    """The state of the failed login lib/president_vault recorded at `since` or later (whole seconds), else None."""
    try:
        stop = atomic_file.load_json(_paths()["login_stop"], encoding="utf-8")
    except (OSError, ValueError):
        return None
    at = stop.get("at") if isinstance(stop, dict) else None
    if not all(isinstance(x, (int, float)) for x in (at, since)) or at < since:
        return None
    return LOGIN_STATES.get(str(stop.get("kind")), "unknown")


def _cut_login(at):
    """What a section left at running since `at` says. Its login may have had 統一's answer all the same
    (its process outlives this one and records the answer itself): then that, else no answer."""
    state = _login_answer(at)
    return {"error": None, "state": state} if state else {"state": CUT, "cut_at": at}


def _answered(section):
    """A login step, before it logs in: a login a restart cut off had 統一's answer after the sweep looked. That
    answer is shown first (→ the section's fields, no login); None = nothing to show, log in. An answer no newer
    than a login the user has already seen the end of is that login's own."""
    st = read_status() or {}
    probe = st.get("probe") if isinstance(st.get("probe"), dict) else {}
    seen = 0 if probe.get("state") == CUT else (probe.get("at") or 0) + 1
    cut = {s: _login_answer(max(st[s].get("cut_at") or 0, seen)) for s in ("probe", "test_order")
           if isinstance(st.get(s), dict) and st[s].get("state") == CUT}
    state = next((v for v in cut.values() if v), None)
    if not state:
        return None
    out = {"state": state, "env": current_env()} if section == "probe" else {"state": state}
    for s in {section} | {k for k, v in cut.items() if v}:
        _update(s, status="failed", error=None, **(out if s == section else {"state": state}))
    return out


_SWEEPER = {"thread": None}
_SWEEPER_LOCK = threading.Lock()


def _sweep_later():
    with _SWEEPER_LOCK:
        t = _SWEEPER["thread"]
        if t is None or not t.is_alive():
            t = threading.Thread(target=_sweep_until_written, daemon=True, name="president-sweep")
            _SWEEPER["thread"] = t
            t.start()


def sweep_at_start():
    """local_daemon, before its first report and command. The certificate stays: on a connected machine it may
    be the one in use, and one its password does not open is refused at the hand-over (_pfx_opens_with). A key
    change left half way is not ended yet: the hand-over goes on with it (_take_up_resume)."""
    if ((read_status() or {}).get("worker") or {}).get("resume"):
        _RESUME["by"] = time.time() + RESUME_WAIT_S
        return
    try:
        _sweep_interrupted(drop_pfx=False)
    except OSError as e:
        print(f"[president_connect] interrupted step not swept ({type(e).__name__}); retrying", file=sys.stderr)
        _sweep_later()


def _release_step():
    """Deferred cleanup (after the ack). A key change's certificate step hands the lock on instead."""
    hand_on, _LOCAL["resume"] = _LOCAL["resume"], False
    if not (hand_on and _start_resume()):
        _end_and_release()


def _end_and_release():
    """If even the retried status write fails, a `busy` left on disk
    holds the page on 「確認中…」 and hides the retry that would reach _sweep_interrupted —
    so the sweep is retried from here until it lands or a newer step owns the lock."""
    try:
        _end_step()
    except (OSError, ValueError) as e:
        print(f"[president_connect] status unusable at step end ({type(e).__name__}); retrying",
              file=sys.stderr)
        _sweep_later()
    finally:
        _busy.release()


def _sweep_until_written():
    deadline = time.monotonic() + SWEEP_FOR_S
    while time.monotonic() < deadline:
        time.sleep(SWEEP_RETRY_S)
        try:
            _sweep_interrupted(drop_pfx=False, retry=False)
        except OSError:
            continue
        st = read_status()  # None = unreadable right now (the same contention), not "cleared"
        if _busy.locked() or (isinstance(st, dict) and not st.get("busy")):
            return
    print("[president_connect] gave up clearing busy in the status file", file=sys.stderr)


_JOBS = {
    "president_setup": lambda args, push: run_setup(push),
    "president_pfx": lambda args, push: run_pfx(args, push),
    "president_pfx_local": lambda args, push: run_pfx_local(args, push),
    "president_probe": lambda args, push: run_probe(push),
    "president_host": lambda args, push: run_host(args, push),
    "president_test_order": lambda args, push: run_test_order(push),
    "president_finish": lambda args, push: run_finish(push),
}


def dispatch(cmd, args, deferred_cls, push=None, local=False):
    """command_listener's HANDLERS entry for every name in COMMANDS."""
    if local:
        _refuse("LOCAL_MODE", "the desktop connects 統一期貨 on this computer, not through these commands")
    if not IS_WINDOWS:
        _refuse("NOT_WINDOWS", "統一期貨 needs a Windows host in this version")
    _sweep_interrupted()
    if cmd == "president_pfx_key":  # before the bind too: the certificate row comes first
        return cc.cmd_pfx_key(args, key_path=_paths()["key"])
    if cmd not in _JOBS:
        _refuse("BAD_ARGS", "unknown 統一 command")
    if cmd in ("president_pfx", "president_pfx_local"):
        cc.check_pfx_args(args)
    elif cmd == "president_probe":
        if args:
            _refuse("BAD_ARGS", "president_probe takes no arguments")
    elif cmd == "president_host":
        if not (isinstance(args, dict) and len(args) == 1 and (
                args.get("env") in ("test", "live") or isinstance(args.get("url"), str))):
            _refuse("BAD_ARGS", "president_host takes {\"env\": \"test\"|\"live\"} or {\"url\": \"...\"}")
        if "url" in args:
            normalize_host(args["url"])  # refused here, before the lock and the status
    elif args:
        _refuse("BAD_ARGS", f"{cmd} takes no arguments")
    if cmd in _LOGIN_CMDS and not _read_vault().get(_SECRET):
        _refuse("NOT_BOUND", "save the account and trading password first")
    if cmd == "president_test_order":
        # the runtime's gate; the script re-checks the vault and the host, and
        # the lib refuses a server that is not a test server
        if current_env() != "test":
            _refuse("LIVE_ENV", "test orders run only on the test host")
        probe = (read_status() or {}).get("probe") or {}
        if probe.get("state") != "ok" or probe.get("env") != "test":
            _refuse("PROBE_NOT_OK", "log in on the test host first")
    if cmd in _LOGIN_CMDS and (not os.path.isfile(_paths()["pfx"]) or _CA_PW not in _read_vault()):
        # an unreadable certificate is a CERT block in the lib, and one without its
        # password in the vault logs in with "" — never log in without both. Key
        # presence, not truthiness: a pfx with no password stores "".
        _refuse("CERT_MISSING", "upload the certificate first")
    if not _busy.acquire(blocking=False):
        _refuse("BUSY", f"another 統一 step is running ({(read_status() or {}).get('busy')})")
    try:
        _update(busy=cmd)
    except Exception:
        _busy.release()
        raise

    return deferred_cls(lambda: _JOBS[cmd](args, push), cleanup=_release_step)


# ── desktop app (BLAVE_AGENT_LOCAL=1, Windows) ───────────────────────────────
# The commands above refuse in local mode. The app drives its own flow through
# ONE daemon command only its main process can send, `president_local`
# {op, sealed?, env? | url?} (runtime/local_daemon.LOCAL_ONLY):
#   setup    unitrade into the desktop's venv (the worker's interpreter)
#   cert     {sealed: account, password, ca_password, live, src}: the file the
#            user chose (their PSCCA folder, or one they picked) is opened and
#            checked HERE (wrong password / not a certificate / expired never
#            reach the broker), COPIED to credentials/president.pfx (the
#            original stays for next year's renewal), .env written through the
#            normal bind (_cmd_credentials: eviction, manifest) with sentinels.
#            {resume: true} inside the seal: on a machine that had finished
#            connecting, the login and the worker's start follow here by
#            themselves (_resume_job); the result says `resume: true`. A bind
#            that fails puts the certificate in use back
#   secrets  {sealed: account, password, ca_password, live}: the app re-sends
#            the bundle after every daemon start; refused unless it is the
#            account and password .env was bound with
#   probe    `president_worker.py --once` (the user's 「確認登入」)
#   host     {env: test|live} or {url}: the cloud's president_host — switch
#            environments ("live" in the bundle; a new account starts on the
#            test host, the same rule as the cloud), then the probe
#   test_order  the cloud's president_test_order (test environment only)
#   start    the worker as this daemon's child, until its first good snapshot
#            (production only, after a probe passed there — like president_finish)
#   stop     the worker stops (and is not restarted)
# Secrets live in this process's memory and travel to a child as one stdin line
# (lib/president_vault.STDIN_FLAG) — never a file, never the environment. The
# sealed payload is AES-GCM under a key derived from the daemon's HMAC secret,
# which exists only in the app's and this process's memory, so the command file
# on disk holds no plaintext. There is no ACL to set: the agent runs as the same
# user, and lib/president_vault.resolve gives it nothing to log in with.

LOCAL_OPS = ("setup", "cert", "secrets", "probe", "host", "test_order", "start", "stop")
_SEAL_INFO = b"president-local-seal-v1"
_SEAL_AAD = b"president-local-v1"
SEALED_MAX_CHARS = 8192
LOCAL_RESPAWN_S = 10
_CHILD_FLAGS = {"BLAVE_PRESIDENT_LOCAL": "1", "BLAVE_PRESIDENT_STDIN": "1"}
_ACCOUNT_RE = re.compile(r"^[0-9]{11}$")


def _cl():
    import command_listener
    return command_listener


def set_seal_key(daemon_secret):
    """local_daemon at start: the key the app seals president_local payloads with."""
    _LOCAL["key"] = (hmac.new(daemon_secret.encode(), _SEAL_INFO, hashlib.sha256).digest()
                     if daemon_secret else None)


def open_sealed(blob):
    """base64(nonce 12 ‖ ciphertext ‖ tag 16) → dict. Any failure is one code:
    which part failed tells nobody anything useful."""
    if not _LOCAL["key"]:
        _refuse("NO_SEAL", "this daemon was started without a secret")
    if not isinstance(blob, str) or not 0 < len(blob) <= SEALED_MAX_CHARS:
        _refuse("SEAL_INVALID")
    try:
        raw = base64.b64decode(blob, validate=True)
        d = json.loads(cc._crypto()["AESGCM"](_LOCAL["key"]).decrypt(raw[:12], raw[12:], _SEAL_AAD))
    except ValueError as e:
        if str(e).startswith("CRYPTO_MISSING"):
            raise
        _refuse("SEAL_INVALID")
    except Exception:
        _refuse("SEAL_INVALID")
    if not isinstance(d, dict):
        _refuse("SEAL_INVALID")
    return d


def _bundle(d, need_src=False):
    """The sealed payload's shape, checked; → {account, password, ca_password, live[, src]}."""
    acct, pw, ca, live = d.get("account"), d.get("password"), d.get("ca_password"), d.get("live")
    if not (isinstance(acct, str) and _ACCOUNT_RE.fullmatch(acct)):
        _refuse("BAD_ARGS", "the account is 11 digits")
    if not (isinstance(pw, str) and 0 < len(pw) <= 128 and not re.search(r"[\r\n\0]", pw)):
        _refuse("BAD_ARGS", "trading password")
    if not (isinstance(ca, str) and len(ca) <= 128 and not re.search(r"[\r\n\0]", ca)):
        _refuse("BAD_ARGS", "certificate password")
    if not isinstance(live, bool):
        _refuse("BAD_ARGS", "live must be true or false")
    out = {"account": acct, "password": pw, "ca_password": ca, "live": live}
    if need_src:
        src = d.get("src")
        if not (isinstance(src, str) and os.path.isabs(src) and src.lower().endswith(".pfx")
                and "\0" not in src and len(src) <= 1024):
            _refuse("BAD_ARGS", "certificate file")
        out["src"] = src
        if d.get("resume") is True:   # an app that leaves the login and the worker's start to us (_resume_job)
            out["resume"] = True
    return out


def _bound_env(b):
    p = _paths()
    return {_ACCOUNT: b["account"], _SECRET: VAULT_PW_PREFIX + vault_fingerprint(b["account"], b["password"]),
            _CA_PW: CA_SENTINEL, "president_ca_path": p["pfx"], "president_url": LIVE_URL,
            "president_test_url": TEST_URL}


def local_bind_gate(env):
    """command_listener._cmd_credentials, desktop, venue PRESIDENT: written only
    by the cert step below, for exactly the bundle it just checked — the
    certificate copied in place and opened with that password. A chat bind
    never gets here (its process keeps LOCAL_OPEN_VENUES paper-only)."""
    b = _LOCAL["pending"]
    want = _bound_env(b) if b else None
    got = {k.casefold(): v for k, v in env.items()}
    if not want or any(got.get(k) != v for k, v in want.items()) or set(got) != set(want) \
            or not os.path.isfile(_paths()["pfx"]):
        _refuse("NOT_CHECKED", "統一期貨 is bound from the app's connect flow on this computer")


def secret_line():
    """The one line a child that logs in reads off its stdin; "" = nothing to hand over."""
    s = _LOCAL["secrets"]
    if not s:
        return ""
    return json.dumps({_SECRET: s["password"], _CA_PW: s["ca_password"], "live": s["live"]})


def child_flags():
    return dict(_CHILD_FLAGS) if _LOCAL["secrets"] else {}


LOCAL_DRAIN_S = 5


def _kill_tree(pid):
    """Windows: sys.executable inside a venv is venvlauncher.exe, the interpreter
    running the code is its child — kill()/terminate() reach only the launcher
    and the child lives on, holding our pipes (and the credentials line).
    POSIX children of _local_run start in their own session for the same reason.
    → whether the kill went out (a failure is logged by type / taskkill rc only: the
    tree holds the credentials line, so the caller falls back to killing what it can)."""
    try:
        if os.name == "nt":
            rc = subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=30,
                                **_cl()._child_kw()).returncode
            if rc != 0:
                print(f"[president_connect] kill tree failed (taskkill rc={rc})", file=sys.stderr)
            return rc == 0
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            os.kill(pid, signal.SIGKILL)
        return True
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[president_connect] kill tree failed ({type(e).__name__})", file=sys.stderr)
        return False


def _local_run(flag, timeout, what, argv=None):
    """Popen, not run(): run(input=…) next to the stdin=DEVNULL _child_kw() adds
    raised ValueError before any process started (0.1.18: the probe's status
    never left "running"). And on a timeout run() kills the child and then waits
    for the pipes to close — never, while a grandchild (the venv launcher's
    interpreter) holds them. Kill the whole tree, then drain."""
    cl = _cl()
    try:
        p = subprocess.Popen([sys.executable] + (argv or [_paths()["worker"], flag]), cwd=WORKSPACE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=os.name != "nt",
                             env=cl._local_child_env(**_CHILD_FLAGS, **{PRESSED_ENV: str(int(time.time()))}),
                             **cl._child_kw(stdin=subprocess.PIPE))
    except OSError as e:
        raise RuntimeError(f"{what} could not start ({type(e).__name__})")
    try:
        out, err = p.communicate((secret_line() + "\n").encode("utf-8"), timeout=timeout)
    except BaseException as e:
        # a timeout or anything else (a pipe OSError, an interrupt): the child has the
        # credentials line — nothing leaves here with it still running
        _kill_tree(p.pid)
        try:
            p.kill()  # the launcher at least, when the tree kill did not go out
        except OSError:
            pass
        try:
            p.communicate(timeout=LOCAL_DRAIN_S)
        except (subprocess.SubprocessError, OSError, ValueError):
            pass
        if isinstance(e, subprocess.TimeoutExpired):
            raise RuntimeError(f"{what} timed out")
        raise
    return subprocess.CompletedProcess(p.args, p.returncode, out, err)


_vault_import_logged = False


def _vault():
    """lib/president_vault from the WORKSPACE — through command_listener._in_workspace
    (its sys.path, its cwd), never a bare `from lib import`: outside that, `lib` is
    whatever sys.path finds first (0.1.18 Windows: pywin32's win32/lib), and the
    first such import binds the name for the whole daemon. None when the workspace
    has no vault, with the cause logged once — a silent None here read as
    「UNKNOWN」 on the page and as "not bound" in _env_bound_to."""
    global _vault_import_logged
    try:
        return _cl()._in_workspace(importlib.import_module, "lib.president_vault")
    except ImportError as e:
        if not _vault_import_logged:
            _vault_import_logged = True
            print(f"[president_connect] lib.president_vault not importable: {type(e).__name__}: {e}",
                  file=sys.stderr)
        return None


def _env_bound_to(b):
    """.env holds this account, bound with this password (the sentinel's fingerprint)."""
    pv = _vault()
    if pv is None:
        return False
    try:
        env = pv.read_env(os.path.join(WORKSPACE, ".env"))
    except OSError:
        return False
    return (env.get(_ACCOUNT) == b["account"]
            and env.get(_SECRET) == VAULT_PW_PREFIX + vault_fingerprint(b["account"], b["password"]))


def login_pending():
    """The credentials handed over are not confirmed yet: a step is running, or a key change's login is still to
    come. local_daemon holds the reconciler's rounds and its respawn meanwhile: one wrong password, one login."""
    if _LOCAL["secrets"] is None:
        return False
    step = ((read_status() or {}).get("worker") or {}).get("resume")
    return step != "start" if step else _busy.locked()   # start: the login passed, only the worker is still coming up


def _set_secrets(b):
    _LOCAL["secrets"] = {k: b[k] for k in ("account", "password", "ca_password", "live")}
    cb = _LOCAL["on_secrets"]
    if cb:
        try:  # the reconciler got its line at spawn: a new bundle needs a new reconciler
            cb()
        except Exception as e:
            print(f"[president_connect] reconciler respawn failed ({type(e).__name__})", file=sys.stderr)


class _LocalWorker:
    """lib/president_worker.py as this daemon's child (an NSSM LocalSystem
    service on a user's own computer would hand SYSTEM to whatever writes the
    workspace — the agent). Restarted after it exits, except while its login
    stopped on a failed login (exit LOGIN_STOPPED_EXIT); stopped with the daemon. Read-only:
    it never sends an order."""

    def __init__(self):
        self.proc = None
        self.wanted = False
        self.respawn_at = None
        self.started_at = None  # where the app's 「連接中…」 grace starts (epoch s): the spawn; kept across a run of silent crashes
        self.kick_from = None   # this spawn, until its first good snapshot kicked the account read
        self.lock = threading.Lock()

    def _pid_path(self):
        return os.path.join(WORKSPACE, "state", "president_worker.pid")

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        with self.lock:
            self.wanted, self.respawn_at = True, None
            if not self.running():
                self.kick_from = None  # asked for (not tick's respawn): a fresh grace
                self._spawn()

    def _spawn(self):
        line = secret_line()
        if not line:
            _refuse("NO_SECRETS", "the app has not handed over the 統一 credentials")
        cl = _cl()
        log = os.path.join(WORKSPACE, "state", "president_worker.log")
        os.makedirs(os.path.dirname(log), exist_ok=True)
        try:
            if os.path.getsize(log) > 5 * 1024 * 1024:
                os.replace(log, log + ".1")
        except OSError:
            pass
        with atomic_file.open_append(log) as logf:
            self.proc = subprocess.Popen([sys.executable, _paths()["worker"]], cwd=WORKSPACE,
                                         env=cl._local_child_env(**_CHILD_FLAGS), stdout=logf, stderr=logf,
                                         **cl._child_kw(stdin=subprocess.PIPE))
        now = time.time()
        if self.kick_from is None:  # a respawn with no good snapshot since keeps the grace's start
            self.started_at = now
        self.kick_from = now
        try:  # the pipe stays open: closing it is how stop() asks first
            self.proc.stdin.write((line + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except OSError:
            pass
        try:
            with atomic_file.replacing(self._pid_path()) as f:
                f.write(str(self.proc.pid))
        except OSError:
            pass

    def stop(self, why=""):
        with self.lock:
            self.wanted, self.respawn_at, self.kick_from = False, None, None
            p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            try:
                p.stdin.close()
            except (OSError, AttributeError):
                pass
            if os.name == "nt":
                _kill_tree(p.pid)  # terminate() would stop the venv launcher and leave the worker logged in
            else:
                p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
        try:
            os.remove(self._pid_path())
        except OSError:
            pass

    def tick(self):
        with self.lock:
            if not self.wanted or self.proc is None or self.proc.poll() is None \
                    or self.proc.poll() == LOGIN_STOPPED_EXIT:
                return
            if self.respawn_at is None:
                self.respawn_at = time.time() + LOCAL_RESPAWN_S
                return
            if time.time() < self.respawn_at:
                return
            self.respawn_at = None
            try:
                self._spawn()
            except Exception as e:
                print(f"[president_connect] worker restart failed ({type(e).__name__})", file=sys.stderr)
                self.respawn_at = time.time() + LOCAL_RESPAWN_S

    def reap_orphan(self, pid_cmdline):
        """A worker left by a daemon that died: it holds credentials nobody manages any more."""
        try:
            with open(self._pid_path()) as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            return
        try:
            cmd = pid_cmdline(pid) if pid > 0 else ""
        except Exception:
            cmd = ""
        if "president_worker.py" in cmd and os.path.abspath(_paths()["worker"]) in cmd:
            if os.name == "nt":
                _kill_tree(pid)  # the pid on file is the venv launcher's
            else:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
        try:
            os.remove(self._pid_path())
        except OSError:
            pass


_LOCAL["worker"] = _LocalWorker()


LOGIN_STOPPED_EXIT = 3  # = lib/president_worker.LOGIN_STOPPED_EXIT


def _login_stop():
    """The class of the failed login that stopped logins (lib/president_vault STOP), or None."""
    pv = _vault()
    return pv.stopped() if pv is not None else None


def local_tick():
    """local_daemon's supervise loop, once a second: a worker that stopped on a failed
    login is not restarted; the page shows the class and a 「確認登入」."""
    w = _LOCAL["worker"]
    p = w.proc
    stopped = p is not None and p.poll() == LOGIN_STOPPED_EXIT
    if stopped and w.wanted:
        w.wanted = False
        _update("worker", status="failed", error=f"LOGIN_FAILED:{_login_stop() or 'UNKNOWN'}", wanted=False)
    w.tick()
    _kick_on_first_snapshot(w)
    _drop_late_resume(time.time())


def _kick_on_first_snapshot(w):
    """A worker started outside _local_start (the app re-sending the credentials after a restart, a
    respawn): its first good snapshot kicks the account read once, like _local_start does, instead
    of waiting up to local_daemon.ACCOUNT_EVERY_S."""
    since = getattr(w, "kick_from", None)
    if not isinstance(since, (int, float)):
        return
    try:
        s = atomic_file.load_json(os.path.join(WORKSPACE, "state", "president_account.json"), encoding="utf-8")
    except (OSError, ValueError):
        return
    if not isinstance(s, dict) or s.get("ok") is not True:
        return
    read_at = s.get("read_at")
    if isinstance(read_at, (int, float)) and read_at >= since:
        w.kick_from = None
        _ready()


def local_info():
    """The status file's `president_local` (the app reads whether it must re-send).
    `worker_started_at`: the running worker's start (epoch s; a respawn after a silent crash keeps the
    first one's), None when none runs."""
    w = _LOCAL["worker"]
    running = w.running()
    return {"secrets": _LOCAL["secrets"] is not None, "worker_running": running,
            "worker_started_at": getattr(w, "started_at", None) if running else None}


def local_shutdown():
    _LOCAL["worker"].stop("daemon stopping")
    _LOCAL["secrets"] = None


def _account_step_check(account):
    """The bind's refusals — the add's ("new"), ACCOUNT_MISMATCH (an id), UPDATE_APP (none on several accounts) —
    before 統一's certificate file is replaced: its pfx is written before the bind decides (audit desktop-ma-r2 P2-2,
    P3-2)."""
    if account == "new":
        _cl().broker_add_precheck(_cl().venue_traits.PRESIDENT)
    else:
        _cl().broker_store_args(_cl().venue_traits.PRESIDENT, {}, account)


def _local_cert(b, push, account=None):
    """`account`: "new" from 〔新增帳戶〕 (統一 added beside the accounts here: nothing evicted, no machine HALT),
    or 統一's own id; None = the bind as before (spec desktop-multi-account §4.3)."""
    _account_step_check(account)   # again in the job: the machine may have changed since the dispatch
    p = _paths()
    # the file is checked before the section is touched: a wrong file / password while a
    # certificate is in use must not wipe its status and expiry (the worker keeps logging in
    # with it, the page keeps the date) — only the error goes on record, like the cloud import
    st0 = read_status() or {}
    old_cert = st0.get("cert") if isinstance(st0.get("cert"), dict) else {}
    in_use = old_cert.get("status") == "ok"
    try:
        try:
            with open(b["src"], "rb") as f:
                data = f.read(cc.PFX_MAX_BYTES + 1)
        except OSError:
            _refuse("READ_FAILED", "the certificate file could not be read")
        meta = inspect_pfx(data, b["ca_password"])
    except Exception as e:
        code = cc._code(e, "IMPORT_FAILED")
        if in_use:
            _update("cert", last_error=code, last_error_not_after=getattr(e, "not_after", None))
        else:
            _update("cert", status="failed", error=code, source="local", reset=True,
                    not_after=getattr(e, "not_after", None))
        raise
    _update("cert", status="importing", error=None, source="local", reset=True)
    if push:
        push()
    old_pfx = _read_bytes(p["pfx"])
    was_bound = _env_bound_to(b)
    try:
        # 統一 opens production only after a test-host order: a new account starts on
        # the test host; a rebind of the same account keeps what the app says it was in
        same = _env_account() == b["account"]
        b = dict(b, live=b["live"] if same else False)
        os.makedirs(p["cred"], exist_ok=True)
        with atomic_file.replacing(p["pfx"], "wb", perm=0o600) as f:
            f.write(data)
        data = None
        _LOCAL["pending"] = b
        try:
            bound = _cl().broker_bind(_cl().venue_traits.PRESIDENT, _bound_env(b), account)
        except Exception as e:
            # refused = nothing written. One that broke after .env took the new pair is bound: going back
            # here would leave the app with the old password and .env with the new one
            if was_bound or not _env_bound_to(b):
                raise
            print(f"[president_connect] bind finished with {type(e).__name__}", file=sys.stderr)
            bound = None
        finally:
            _LOCAL["pending"] = None
    except Exception as e:
        code = cc._code(e, "IMPORT_FAILED")
        if in_use and old_pfx is not None:
            # the certificate in use goes back beside the password it opens with, and its row with it
            with atomic_file.replacing(p["pfx"], "wb", perm=0o600) as f:
                f.write(old_pfx)
            _update("cert", reset=True, **dict(old_cert, last_error=code, last_error_not_after=None))
        else:
            _update("cert", status="failed", error=code, not_after=getattr(e, "not_after", None))
        raise
    ok_at = _finished_at(b, same)
    for sec in ("probe", "worker") + (() if same else ("test_order",)):
        _update(sec, reset=True, status="idle", **({"ok_at": ok_at, "resume": "login"} if ok_at and sec == "worker" else {}))
    if same:
        _update(env="live" if b["live"] else "test")
    else:
        # a skip recorded for the old account is not this one's: left behind, the first
        # test-host login after the rebind would be taken for "back from a skip" and only
        # switch the env instead of probing
        _update(env="test", test_skipped=False)
    _update("cert", status="ok", error=None, source="local", not_after=meta["not_after"],
            issuer_checked=meta["issuer_checked"])
    _LOCAL["worker"].stop("certificate replaced")
    if not same:
        _drop_readings()
    _set_secrets(b)
    out = {"cert": {"not_after": meta["not_after"], "issuer_checked": meta["issuer_checked"]},
           "env": "live" if b["live"] else "test"}
    if account is not None and isinstance(bound, dict) and bound.get("account"):
        out["account"] = bound["account"]   # the id the bind gave it ("new": the added 統一's)
    if ok_at:
        out["resume"] = _LOCAL["resume"] = True   # the app sends no login of its own; _release_step starts it
    return out


def _pfx_opens_with(password):
    """REBOUND when the certificate here opens with another password (a renewal the app never heard back
    about). Anything else wrong with the file is the login's to say."""
    data = _read_bytes(_paths()["pfx"])
    try:
        if data is not None:
            inspect_pfx(data, password)
    except Exception as e:
        if cc._code(e, "") == "PFX_PASSWORD":
            _refuse("REBOUND", "the certificate here opens with another password")


def _read_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


# ── a key change on a machine that had finished connecting ───────────────────
# Its login and the worker's start run here, not from the app's box: closed or not, the machine carries on. The
# app quitting takes this daemon with it; worker.resume says how far it got and the next hand-over (`secrets`)
# goes on from there. worker.ok_at is kept across the change, so a login that fails is 「登入已停止」 with its
# way back, never 「開通中」. It touches no HALT and starts no reconciler: a paused machine stays paused.
#   worker.resume: login = not asked yet · asked = one login went out · start = it passed, the worker is next

def _finished_at(b, same):
    """worker.ok_at when this change goes on by itself: the app asked for it, the same account, on
    production, connected before and not switched off since. None = the app's box walks the steps."""
    w = (read_status() or {}).get("worker") or {}
    off = w.get("status") == "ok" and not w.get("wanted")
    return w.get("ok_at") if b.get("resume") and same and b["live"] and not off else None


def _start_resume():
    """_busy is held and goes to the thread as it is (no moment for another step's login). False = not started."""
    try:
        _update(busy=RESUME_STEP)
    except (OSError, ValueError) as e:
        print(f"[president_connect] resume step not named ({type(e).__name__})", file=sys.stderr)
    try:
        threading.Thread(target=_resume_job, daemon=True, name="president-resume").start()
        return True
    except RuntimeError:
        _resume_failed("LOGIN_FAILED:UNKNOWN")
        return False


def _resume_job():
    try:
        _resume()
    except Exception as e:
        print(f"[president_connect] resume after the key change stopped ({type(e).__name__})", file=sys.stderr)
        _resume_failed(cc._code(e, "WORKER_FAILED"))
    finally:
        _end_and_release()


def _resume():
    """One login (統一 locks an account after three wrong ones): any failure waits for the user's 「確認登入」."""
    w = (read_status() or {}).get("worker") or {}
    if w.get("resume") == "login":
        _update("worker", resume="asked")
        state = run_probe().get("state")
        if _LOCAL["secrets"] is None:   # unbound meanwhile
            return
        if state == "maintenance":      # 統一 takes no login now, none went out
            return _resume_by_worker()
        if state != "ok":
            return _resume_failed("LOGIN_FAILED:" + str(state or "unknown").upper())
        _update("worker", resume="start")
    try:
        _local_start(None)
    except Exception as e:
        if cc._code(e, "") != "MARKET_CLOSED":
            raise
        return _resume_by_worker()
    _update("worker", resume=None)


def _resume_by_worker():
    """The worker waits for the next window and logs in by itself, as every day; a login that fails there
    stops it (local_tick)."""
    _LOCAL["worker"].start()
    _update("worker", status="ok", error=None, wanted=True, retry_at=None, resume=None)
    _ready()


def _resume_failed(code):
    if _LOCAL["secrets"] is None:
        return
    try:
        _update("worker", status="failed", error=code, wanted=False, resume=None)
    except (OSError, ValueError) as e:
        print(f"[president_connect] resume failure not written ({type(e).__name__})", file=sys.stderr)
    _ready()


def _take_up_resume():
    """The hand-over after a restart: a key change the last daemon left half way. True = taken care of here."""
    step = ((read_status() or {}).get("worker") or {}).get("resume")
    if not step:
        return False
    _RESUME["by"] = None
    try:
        _sweep_interrupted()
    except OSError as e:
        print(f"[president_connect] interrupted step not swept ({type(e).__name__})", file=sys.stderr)
    if step == "asked":   # its answer is lost and the next one might be 統一's third: the user's press
        _resume_failed("LOGIN_FAILED:UNKNOWN")
    elif _busy.acquire(blocking=False) and not _start_resume():
        _end_and_release()
    return True


def _drop_late_resume(now):
    """local_tick: a key change left half way whose credentials never came back ends like any other cut
    step (= capital_local._drop_late_resume)."""
    if _RESUME["by"] is None or now < _RESUME["by"]:
        return
    if not _busy.acquire(blocking=False):
        return
    try:
        _RESUME["by"] = None
        with _status_lock:
            st = read_status()
            w = (st or {}).get("worker")
            if not isinstance(w, dict) or not w.get("resume"):
                return
            step, probe, t = w.pop("resume"), st.get("probe") if isinstance(st.get("probe"), dict) else {}, int(now)
            if step != "start":
                probe.update({"status": "failed", "error": "INTERRUPTED", **_cut_login(w.get("at"))}, at=t)   # its own login, not one from before the change
            st["probe"] = probe
            w.update(status="failed", error="INTERRUPTED" if step == "start" else "LOGIN_FAILED:UNKNOWN", wanted=False)
            st.update(busy=None, updated_at=t)
            with atomic_file.replacing(_paths()["status"], encoding="utf-8") as f:
                json.dump(st, f)
    except (OSError, ValueError) as e:
        _RESUME["by"] = now + RESUME_REBOUND_S
        print(f"[president_connect] key change left half way not ended ({type(e).__name__})", file=sys.stderr)
        return
    finally:
        _busy.release()
    _ready()


def _hand_over_check(b):
    """`secrets`: refused REBOUND unless this set is the one bound here. The app may hold an older one and
    tries it next, so a key change left half way waits RESUME_REBOUND_S more."""
    held = _LOCAL["secrets"]
    try:
        if not _env_bound_to(b):
            _refuse("REBOUND", "this computer's .env is bound to other 統一 credentials")
        if not held or held.get("ca_password") != b["ca_password"]:
            _pfx_opens_with(b["ca_password"])   # .env's fingerprint does not cover this one
    except ValueError:
        if _RESUME["by"] is not None:
            _RESUME["by"] = min(_RESUME["by"], time.time() + RESUME_REBOUND_S)
        raise


def _env_account():
    pv = _vault()
    if pv is None:
        return None
    try:
        return pv.read_env(os.path.join(WORKSPACE, ".env")).get(_ACCOUNT)
    except OSError:
        return None


def _local_host(target, push, by_env=True):
    """president_host on the desktop: the same switch, kept in the bundle (the
    app saves the env it asked for; a daemon restart gets it back with the
    secrets), the reconciler re-handed its line, then the probe there.
    `by_env`: the press was {env: …} (False = {url: …}, the test-host row)."""
    s = _LOCAL["secrets"]
    if (s["live"] is True) != (target == "live"):
        _set_secrets(dict(s, live=target == "live"))
    st = read_status() or {}
    if target == "test":
        _update(env=target)
        _leave_production()
        if by_env and st.get("test_skipped"):
            # back from a skip: {env: test} is the switch only — the test-host row takes the
            # login (its URL comes from the broker's mail), so no probe against the default
            # test host here. A {url} IS that row's press and logs in.
            _update(env=target, test_skipped=False)
            _update("probe", reset=True, status="idle")
            return {"env": target, "url": ENV_URLS[target]}
        _update(test_skipped=False)
        return {"env": target, "url": ENV_URLS[target], "probe": _answered("probe") or run_probe(push)}
    # production before a test order = the user skipped the test section (production access already
    # open: a reinstall, a second computer); the pages grey those rows out, they stay doable
    _update(env=target, test_skipped=(st.get("test_order") or {}).get("status") != "ok")
    return {"env": target, "url": ENV_URLS[target], "probe": _answered("probe") or run_probe(push)}


def _ready():
    """= capital_local._ready: the modal reads this status file, the main screen reads
    account.json, and the daemon's account read last ran when `start` was dispatched
    (no snapshot yet). account_president only reads the snapshot file — no 統一 login."""
    cb = _LOCAL["on_ready"]
    if cb:
        try:
            cb()
        except Exception as e:
            print(f"[president_connect] account read kick failed ({type(e).__name__})", file=sys.stderr)


MARKET_CLOSED_EXIT = 4       # = lib/president_worker.MARKET_CLOSED_EXIT
START_LOGIN_S = 90           # kept for the login when the next window opens before _local_start gives up


def _closed_until(snap):
    """When the worker logs in next (epoch s), for the snapshot of a planned gap outside the trading windows
    (lib/president_worker._planned_gap). None for any other snapshot: a login_retry carries the same
    `retry_at`, and an older lib writes none."""
    if not isinstance(snap, dict) or snap.get("ok") is True or snap.get("waiting") not in ("closed", "login", "account"):
        return None
    at = snap.get("retry_at")
    return float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else None


def _local_start(push):
    st = read_status() or {}
    if current_env() != "live":
        _refuse("TEST_ENV", "switch to the production host first — the worker never runs on the test host")
    probe = st.get("probe") or {}
    if probe.get("state") != "ok" or probe.get("env") != "live":
        _refuse("PROBE_NOT_OK", "login has not passed on the production host yet")
    _update("worker", status="running", error=None, wanted=True, retry_at=None)
    if push:
        push()
    out = os.path.join(WORKSPACE, "state", "president_account.json")
    t0 = time.time()
    closed_until = None
    try:
        _LOCAL["worker"].start()
        _LOCAL["worker"].kick_from = None  # the loop below kicks on the first good snapshot itself
        deadline = t0 + FINISH_TIMEOUT_S
        while time.time() < deadline:
            try:
                if os.path.getmtime(out) >= t0:
                    snap = atomic_file.load_json(out, encoding="utf-8") or {}
                    if snap.get("ok") is True:
                        # ok_at outlives every later failure (_update merges; only a certificate
                        # step without a resume resets it): the pages tell "never finished
                        # onboarding" from "onboarded, then the login failed" by it
                        _update("worker", status="ok", error=None, wanted=True, ok_at=int(time.time()))
                        _ready()
                        return {"worker": "ok"}
                    closed_until = _closed_until(snap)
            except (OSError, ValueError, AttributeError):
                pass
            if closed_until and closed_until > deadline - START_LOGIN_S:
                _refuse("MARKET_CLOSED", "the market is closed and there is no reading of the account to start from")
            p = _LOCAL["worker"].proc
            if p is not None and p.poll() == LOGIN_STOPPED_EXIT:
                _refuse("LOGIN_FAILED", "the 統一 worker's login failed")
            time.sleep(2)
        _refuse("WORKER_FAILED", "the 統一 worker wrote no good snapshot in time")
    except Exception as e:
        _LOCAL["worker"].stop("start failed")
        code = cc._code(e, "WORKER_FAILED")
        _update("worker", status="failed", error=code, wanted=False,
                retry_at=closed_until if code == "MARKET_CLOSED" else None)
        raise


# the steps that make this daemon log in to 統一 with the credentials it holds: host switches the
# environment and then probes there (_local_host → run_probe). Not cert (it stops the worker, no login),
# not secrets (its worker restart runs on the pair just handed over), not setup / stop.
_LOGIN_OPS = ("probe", "test_order", "start", "host")


def _held_matches(blob):
    """The app seals the account and trading password it last saved; a login step runs only when this
    daemon holds the same pair. The app cannot know that by itself: a certificate step it saw as SENT
    may still fail here (the old account stays), and a changed trading password whose rebind failed
    leaves the old one — a login with either costs one of 統一's three tries on the wrong pair."""
    s = _LOCAL["secrets"]
    if s is None:
        _refuse("NO_SECRETS", "the app has not handed over the 統一 credentials")
    want = _bundle(open_sealed(blob))
    same = (hmac.compare_digest(want["account"].encode(), s["account"].encode())
            and hmac.compare_digest(want["password"].encode(), s["password"].encode()))
    if not same:
        _refuse("SECRETS_STALE", "this computer still holds other 統一 credentials — choose the certificate again")


def _local_jobs(op, args):
    if op == "setup":
        return lambda push: run_setup(push)
    if op == "cert":
        b = _bundle(open_sealed(args.get("sealed")), need_src=True)
        if not lib_supports_vault():
            _refuse("LIB_OUTDATED", "update the workspace before binding 統一期貨")
        return lambda push: _local_cert(b, push, args.get("account"))
    if op == "probe":
        if _LOCAL["secrets"] is None:
            _refuse("NO_SECRETS", "the app has not handed over the 統一 credentials")
        if not os.path.isfile(_paths()["pfx"]):
            _refuse("CERT_MISSING", "choose the certificate first")
        return lambda push: _answered("probe") or run_probe(push)
    if op in ("host", "test_order"):
        if _LOCAL["secrets"] is None:
            _refuse("NO_SECRETS", "the app has not handed over the 統一 credentials")
        if not os.path.isfile(_paths()["pfx"]):
            _refuse("CERT_MISSING", "choose the certificate first")
        if op == "host":
            target = args["env"] if "env" in args else normalize_host(args["url"])
            return lambda push: _local_host(target, push, "env" in args)
        if current_env() != "test":
            _refuse("LIVE_ENV", "test orders run only on the test host")
        probe = (read_status() or {}).get("probe") or {}
        if probe.get("state") != "ok" or probe.get("env") != "test":
            _refuse("PROBE_NOT_OK", "log in on the test host first")
        return lambda push: _answered("test_order") or run_test_order(push)
    if op == "start":
        if _LOCAL["secrets"] is None:
            _refuse("NO_SECRETS", "the app has not handed over the 統一 credentials")
        return lambda push: _local_start(push)
    return None


def local_dispatch(args, deferred_cls, push=None):
    """command_listener's handler for `president_local` (desktop only)."""
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        _refuse("NOT_LOCAL", "president_local runs on the desktop app only")
    op = args.get("op") if isinstance(args, dict) else None
    allowed = {"op", "sealed", "account"} if op == "cert" else {"op", "sealed"} if op == "secrets" else \
        {"op", "env", "url", "expect"} if op == "host" else {"op", "expect"} if op in _LOGIN_OPS else {"op"}
    if op not in LOCAL_OPS or set(args) - allowed or (op in _LOGIN_OPS and "expect" not in args):
        _refuse("BAD_ARGS", "unknown president_local shape")
    if "account" in args and not _cl().broker_account_ok(args["account"]):
        _refuse("BAD_ARGS", "account is \"new\" or 統一's account id")
    if op == "cert" and IS_WINDOWS:
        _account_step_check(args.get("account"))   # before the certificate is replaced
    if op == "host" and not (("env" in args) != ("url" in args) and (args.get("env") in ("test", "live")
                                                                     or isinstance(args.get("url"), str))):
        _refuse("BAD_ARGS", "host takes {env: test|live} or {url}")
    if not IS_WINDOWS:
        _refuse("NOT_WINDOWS", "統一期貨 needs Windows")
    if op == "stop":
        _LOCAL["worker"].stop("asked")
        _update("worker", create=False, wanted=False)
        return {"worker": "stopped"}
    if op == "secrets":
        b = _bundle(open_sealed(args.get("sealed")))
        if _busy.locked() and (read_status() or {}).get("busy") in ("president_local:cert", RESUME_STEP):
            _refuse("BUSY", "a key change is running")   # which pair .env ends up with is not settled yet
        _hand_over_check(b)
        if _LOCAL["secrets"] != {k: b[k] for k in ("account", "password", "ca_password", "live")}:
            _set_secrets(b)
        if _take_up_resume():
            return {"secrets": "ok"}
        w = (read_status() or {}).get("worker") or {}
        if w.get("wanted") and w.get("status") == "ok" and current_env() == "live":
            try:
                _LOCAL["worker"].start()
            except Exception as e:
                _update("worker", status="failed", error=cc._code(e, "WORKER_FAILED"))
        return {"secrets": "ok"}
    if op in _LOGIN_OPS:
        if _busy.locked() and (read_status() or {}).get("busy") in ("president_local:cert", RESUME_STEP):
            _refuse("BUSY", "a key change is running")   # before the pair is compared: it is being replaced
        _held_matches(args["expect"])
    _sweep_interrupted()
    if op != "cert" and ((read_status() or {}).get("worker") or {}).get("resume") and not _busy.locked():
        _resume_failed("LOGIN_FAILED:UNKNOWN")   # left half way and not taken up: the user is driving now
    job = _local_jobs(op, args)
    if not _busy.acquire(blocking=False):
        _refuse("BUSY", f"another 統一 step is running ({(read_status() or {}).get('busy')})")
    try:
        _update(busy="president_local:" + op)
    except Exception:
        _busy.release()
        raise

    return deferred_cls(lambda: job(push), cleanup=_release_step)
