"""統一期貨 worker: a fresh login before each session, no session across maintenance or after
hours, one retry on a TIMEOUT (no broker, fake clock).

2026-11-05: a session held through the 06:00–07:30 account window went stale; its 07:30
re-login was refused (UNKNOWN) and every order stopped until the user pressed 「確認登入」.
2026-11-04 03:23: the same for a TIMEOUT (統一 posted a 03:30 login outage that night).

1. Trading windows (Mon–Fri Taipei): 08:30–14:00 and 14:45–05:15; weekends none.
2. Outside a window: logged out, the last snapshot carried as `maintenance` 'closed'; a
   restart after hours carries the on-disk snapshot read after the last close, or — a machine
   connected after hours — the production 「確認登入」 reading; the newer of the two, 0 logins.
3. Each window opens with one fresh login; a whole weekday is 2 logins (+1 for the night
   window carried in from the day before), Fri→Mon is 4.
4. TIMEOUT (any: refused, read timeout, a hung login): the first in a row writes no stop and
   is retried LOGIN_RETRY_S later; the second in a row stops, P1 once. The count is shared
   with the order lib's logins and cleared by any login that passes.
5. PASSWORD / CERT_MISMATCH / UNKNOWN stop at once; UNKNOWN keeps the sanitized broker text
   locally; 統一's documented wrong-password / no-such-id codes are PASSWORD.

Run: cd blave-agent && python3 tests/check_president_login_drop.py
"""
import contextlib, io, json, os, sys, tempfile, threading, time, types
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="president-drop-")
os.chdir(TMP)
os.makedirs(os.path.join(TMP, "state"), exist_ok=True)
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = TMP

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


LOGIN_SCRIPT, READS, NOTIFIED, SNAPS, CLOCKS = [], [], [], [], []


class Resp:
    def __init__(self, ok, error=""):
        self.ok, self.error = ok, error


OK = Resp(True)


class FakeUnitrade:
    logins = 0

    def __init__(self):
        self.test_mode = True

    def login(self, url, user, pw, ca, ca_pw):
        FakeUnitrade.logins += 1
        nxt = LOGIN_SCRIPT.pop(0) if LOGIN_SCRIPT else OK
        return nxt() if callable(nxt) else nxt

    def logout(self):
        pass

    def get_accounts(self):
        return ["A1"]


_ut = types.ModuleType("unitrade")
_utu = types.ModuleType("unitrade.unitrade")
_utu.Unitrade = FakeUnitrade
sys.modules["unitrade"], sys.modules["unitrade.unitrade"] = _ut, _utu

from lib import president_vault as pv, president_worker as pw  # noqa: E402

T = lambda *a: datetime(*a, tzinfo=pw.TAIPEI)  # noqa: E731


class FakeDT(datetime):
    @classmethod
    def now(cls, tz=None):
        return CLOCKS[0].astimezone(tz)


class FakeTime:
    """The worker's and the vault's `time`: time() follows the fake clock, sleep() is free."""

    def __getattr__(self, name):
        return getattr(time, name)

    @staticmethod
    def time():
        return CLOCKS[0].timestamp()

    @staticmethod
    def sleep(s):
        pass


pw.datetime = pv.datetime = FakeDT
pw.time = pv.time = FakeTime()
PFX = os.path.join(TMP, "cert.pfx")
open(PFX, "wb").close()
pv.resolve = lambda _ignored=None: {"url": "https://test167.testpfctrade.com", "account": "A1", "password": "P",
                                    "ca_path": PFX, "ca_password": "", "live": False}
pv.STOP = os.path.join(TMP, "state", "president_login_stop.json")
pv.notify_stopped = lambda min_age=0: NOTIFIED.append(pv.stopped())
pw.SDK_LOG_DIR = os.path.join(TMP, "state", "president_logs")
pw.HEARTBEAT_PATH = os.path.join(TMP, "state", "heartbeat", "president_worker")
pw.BACKOFF_PATH = os.path.join(TMP, "state", "president_worker_backoff.json")
pw.PROBE_PATH = os.path.join(TMP, "state", "president_probe.json")
pw.OUT_PATH = os.path.join(TMP, "state", "president_account.json")
pw._quote_api = lambda api: None
_real_write_snapshot = pw._write_snapshot
pw._write_snapshot = SNAPS.append


def _read(api, actno):
    nxt = READS.pop(0) if READS else True
    if isinstance(nxt, BaseException):
        raise nxt
    return {"ok": True, "equity": 1.0, "margin_error": None, "positions": [], "data_at": int(CLOCKS[0].timestamp())}


_real_read, pw.read_account = pw.read_account, _read


class _Done(Exception):
    pass


def _tick():
    CLOCKS.pop(0)
    if not CLOCKS:
        raise _Done


pw._sleep_until_refresh = _tick


def run(clocks, logins=(), reads=(), keep_count=False, disk=None, probe=None):
    """main() through `clocks` (one per loop pass) → (exit code or 'ran', logins made, stop kind)."""
    for p in (pv.STOP, pw.BACKOFF_PATH, pw.OUT_PATH, pw.PROBE_PATH) + (() if keep_count else (pv._timeouts_path(),)):
        os.path.exists(p) and os.remove(p)
    if disk:
        json.dump(disk, open(pw.OUT_PATH, "w", encoding="utf-8"))
    if probe:
        json.dump(probe, open(pw.PROBE_PATH, "w", encoding="utf-8"))
    CLOCKS[:], LOGIN_SCRIPT[:], READS[:], SNAPS[:], NOTIFIED[:] = list(clocks), list(logins), list(reads), [], []
    n = FakeUnitrade.logins
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            pw.main()
        code = "returned"
    except SystemExit as e:
        code = e.code
    except _Done:
        code = "ran"
    return code, FakeUnitrade.logins - n, pv.stopped()


def minutes(start, end, step=1):
    out, t = [], start
    while t < end:
        out.append(t)
        t += timedelta(minutes=step)
    return out


STALE = RuntimeError("get_position failed: session expired")
TIMEOUT = Resp(False, "Timeout")
STOPPED = pw.LOGIN_STOPPED_EXIT

# ── 1. windows ───────────────────────────────────────────────────────────────
W = pw.session_window
cases = [(T(2026, 11, 5, 8, 29), None), (T(2026, 11, 5, 8, 30), T(2026, 11, 5, 8, 30)),
         (T(2026, 11, 5, 13, 59), T(2026, 11, 5, 8, 30)), (T(2026, 11, 5, 14, 0), None),
         (T(2026, 11, 5, 14, 45), T(2026, 11, 5, 14, 45)), (T(2026, 11, 6, 3, 23), T(2026, 11, 5, 14, 45)),
         (T(2026, 11, 6, 5, 15), None), (T(2026, 11, 5, 7, 30), None), (T(2026, 11, 5, 5, 40), None),
         (T(2026, 11, 7, 3, 0), T(2026, 11, 6, 14, 45)), (T(2026, 11, 7, 15, 0), None),
         (T(2026, 11, 8, 20, 0), None), (T(2026, 11, 9, 3, 0), None), (T(2026, 11, 9, 8, 30), T(2026, 11, 9, 8, 30))]
bad = [(c, W(c), w) for c, w in cases if W(c) != w]
check(not bad, "trading windows 08:30–14:00 / 14:45–05:15 Mon–Fri (Friday night runs into Saturday), none on weekends", bad)
check(pw.last_close(T(2026, 11, 9, 8, 0)) == T(2026, 11, 7, 5, 0)
      and pw.last_close(T(2026, 11, 5, 14, 10)) == T(2026, 11, 5, 13, 45),
      "last close: Monday 08:00 → Saturday 05:00; Thursday 14:10 → 13:45")

_fortnight = minutes(T(2026, 11, 5, 0, 0), T(2026, 11, 19, 0, 0))
_starts = [t for t in _fortnight if W(t) == t]
bad = [(t, pv.next_window(t)) for t in _fortnight[:7 * 1440]
       if pv.next_window(t) != next(s for s in _starts if s > t)]
check(len(_starts) == 20 and not bad, "next_window: every minute of a week → the first window start after it", bad[:3])

# ── 2/3. the 11-05 replay and a day's logins ────────────────────────────────
r = run([T(2026, 11, 4, 14, 45), T(2026, 11, 5, 5, 10), T(2026, 11, 5, 5, 20), T(2026, 11, 5, 6, 30),
         T(2026, 11, 5, 7, 30, 30), T(2026, 11, 5, 8, 0), T(2026, 11, 5, 8, 30), T(2026, 11, 5, 8, 31)])
check(r == ("ran", 2, None), "11-05: night session logged out at 05:15, nothing at 07:30, one fresh login at 08:30", r)
check(SNAPS[2].get("maintenance") == "closed" and SNAPS[3].get("maintenance") == "account" and SNAPS[3].get("ok") is True,
      "…after hours the last read is carried as 'closed', inside the broker window as 'account'", SNAPS[2:4])
r = run([T(2026, 11, 5, 13, 59), T(2026, 11, 5, 14, 45)])
check(r == ("ran", 2, None), "a session still held when the next window starts is replaced by a fresh login", r)
r = run(minutes(T(2026, 11, 5, 0, 0), T(2026, 11, 6, 0, 0)))
check(r == ("ran", 3, None), "Thursday 00:00→24:00 at a 1-min tick: Wednesday's night window + 08:30 + 14:45 = 3 logins", r)
r = run(minutes(T(2026, 11, 6, 6, 0), T(2026, 11, 9, 23, 59), step=2))
check(r == ("ran", 4, None), "Fri 06:00 → Mon 23:59: Fri 08:30, Fri 14:45, Mon 08:30, Mon 14:45 — nothing on the weekend", r)
after_close = int(T(2026, 11, 7, 5, 10).timestamp())
r = run([T(2026, 11, 8, 10, 0), T(2026, 11, 8, 20, 0)],
        disk={"ok": True, "equity": 5.0, "positions": [], "data_at": after_close})
check(r == ("ran", 0, None) and SNAPS[-1].get("ok") is True and SNAPS[-1].get("maintenance") == "closed",
      "restart on Sunday: the snapshot read after Saturday's 05:00 close is carried, no login", (r, SNAPS[-1:]))
r = run([T(2026, 11, 8, 10, 0)], disk={"ok": True, "equity": 5.0, "positions": [], "data_at": after_close - 3600})
check(r == ("ran", 0, None) and SNAPS[-1].get("ok") is False, "…a read from before that close is not carried", SNAPS[-1:])
# connected on a Sunday: no snapshot, only the 「確認登入」 reading made minutes ago
PROBE = {"ok": True, "equity": 7.0, "positions": [], "data_at": after_close + 60, "read_at": after_close + 61, "test_mode": False, "live": True}
OLD = {"ok": True, "equity": 5.0, "positions": []}
SUNDAY = [T(2026, 11, 8, 10, 0), T(2026, 11, 8, 10, 1)]


def sunday(probe, disk=None):
    """→ (outcome, the snapshots the worker wrote)."""
    return run(SUNDAY, disk=disk, probe=probe), list(SNAPS)


r, sn = sunday(PROBE)
check(r == ("ran", 0, None) and len(sn) == 2 and all(s["ok"] is True and s["equity"] == 7.0 and s["maintenance"] == "closed" for s in sn),
      "connected on Sunday: the 「確認登入」 reading is the first snapshot, no login", (r, sn))
check(all("test_mode" not in s and "live" not in s for s in sn), "…written without `test_mode` / `live`, like the worker's own", sn)
r, sn = sunday(dict(PROBE, test_mode=None))
check(all(s["ok"] is True for s in sn) and len(sn) == 2, "…whatever the broker's test_mode reads, short of a literal true: the login's own host decides", sn)
# the file run_once itself writes on the production host
_resolve, _live = pv.resolve, pv.live
pv.live = lambda: True
pv.resolve = lambda _ignored=None: dict(_resolve(), url="https://viploginm.pfctrade.com", live=True)
_init, FakeUnitrade.__init__ = FakeUnitrade.__init__, lambda self: setattr(self, "test_mode", False)
CLOCKS[:] = [T(2026, 11, 8, 9, 58)]
with contextlib.redirect_stdout(io.StringIO()):
    rc = pw.run_once()
pv.resolve, pv.live, FakeUnitrade.__init__ = _resolve, _live, _init
real_probe = json.load(open(pw.PROBE_PATH, encoding="utf-8"))
r, sn = sunday(real_probe)
check(rc == 0 and r == ("ran", 0, None) and all(s["ok"] is True and s["data_at"] == real_probe["data_at"] for s in sn),
      "…the same with the file 「確認登入」 (run_once) writes", (rc, r, sn))
# 〔重新確認登入〕 after MARKET_CLOSED: the worker started right after it carries that reading, so the last step never answers
# MARKET_CLOSED twice for one passed login — the user is not sent round to a second one
CLOSED_SNAP = {"ok": False, "waiting": "closed", "retry_at": T(2026, 11, 9, 8, 30).timestamp()}
r, sn = sunday(real_probe, disk=CLOSED_SNAP)
check(r == ("ran", 0, None) and sn and all(x["ok"] is True and not x.get("waiting") for x in sn),
      "MARKET_CLOSED → 「確認登入」 passed → the next start's first snapshot is ok, no second login", (r, sn))
for label, bad_probe in (("read before the last close", dict(PROBE, data_at=after_close - 3600)),
                         ("the test host's", dict(PROBE, test_mode=True)),
                         ("logged in on the test host", dict(PROBE, live=False)),
                         ("no `live` in it (an older lib's)", {k: v for k, v in PROBE.items() if k != "live"}),
                         ("a failed one", dict(PROBE, ok=False))):
    r, sn = sunday(bad_probe)
    check(r == ("ran", 0, None) and sn and all(s["ok"] is False and s["waiting"] == "closed" for s in sn),
          f"a 「確認登入」 reading not carried: {label}", (r, sn))
for label, snap_at, probe_, want in (("the 「確認登入」 reading is newer", after_close + 30, PROBE, 7.0),
                                     ("the snapshot is newer", after_close + 90, PROBE, 5.0),
                                     ("the newer reading is the test host's", after_close + 30, dict(PROBE, test_mode=True), 5.0),
                                     ("the snapshot is too old", after_close - 3600, PROBE, 7.0)):
    r, sn = sunday(probe_, disk=dict(OLD, data_at=snap_at))
    check(r == ("ran", 0, None) and sn and all(s["ok"] is True and s["equity"] == want for s in sn),
          f"both on disk, {label}: equity {want:g} carried", (r, sn))
# a change of account across a close: the old service re-read the old account until the close, after the new one's 「確認登入」
A, B = {"account_fp": "a" * 16}, {"account_fp": "b" * 16}
for label, snap_, probe_, want in (("the old account's snapshot is newer", dict(OLD, data_at=after_close + 90, **A), dict(PROBE, **B), 7.0),
                                   ("the same account, the snapshot is newer", dict(OLD, data_at=after_close + 90, **A), dict(PROBE, **A), 5.0),
                                   ("the other account's reading is the test host's", dict(OLD, data_at=after_close + 90, **A), dict(PROBE, live=False, **B), 5.0),
                                   ("no fingerprint on the snapshot", dict(OLD, data_at=after_close + 90), dict(PROBE, **B), 5.0)):
    r, sn = sunday(probe_, disk=snap_)
    check(r == ("ran", 0, None) and sn and all(s["ok"] is True and s["equity"] == want for s in sn), f"two accounts on disk, {label}: equity {want:g} carried", (r, sn))
r, sn = sunday(dict(PROBE, data_at=after_close - 3600, **B), disk=dict(OLD, data_at=after_close + 90, **A))
check(r == ("ran", 0, None) and sn and all(s["ok"] is False and s["waiting"] == "closed" for s in sn),
      "…the new account's reading is from before the close: nothing carried, never the old account's", (r, sn))
# restarted by an update after hours: the last snapshot, from a worker that did not say whose it is, is carried as it was;
# the next window's login reads and says it
_none = Resp(False, "查無資料!")
FakeUnitrade.daccount = types.SimpleNamespace(get_margin=lambda *a: _none, get_position=lambda *a: _none)
pw.read_account = _real_read
r = run([T(2026, 11, 8, 10, 0), T(2026, 11, 9, 8, 31)], disk=dict(OLD, data_at=after_close + 90, **A))
pw.read_account = _read
check(r == ("ran", 1, None) and [(s["ok"], s.get("key_fp")) for s in SNAPS] == [(True, None), (True, pw.account_tag("A1"))],
      "an older worker's snapshot is carried without a tag; the next login's read has one", (r, SNAPS))
# nothing to carry: the planned gap says when the next login is (the pages and _local_start read it)
for at, label, nxt in ((T(2026, 11, 8, 10, 0), "closed", T(2026, 11, 9, 8, 30)), (T(2026, 11, 5, 14, 10), "closed", T(2026, 11, 5, 14, 45)),
                       (T(2026, 11, 5, 5, 40), "login", T(2026, 11, 5, 8, 30)), (T(2026, 11, 5, 6, 30), "account", T(2026, 11, 5, 8, 30))):
    r = run([at])
    check(r == ("ran", 0, None) and SNAPS[-1]["waiting"] == label and SNAPS[-1].get("retry_at") == nxt.timestamp(),
          f"nothing to carry at {at:%a %H:%M} ('{label}'): retry_at = {nxt:%a %H:%M}", SNAPS[-1:])
_nw = pv.next_window
del pv.next_window
r = run([T(2026, 11, 8, 10, 0)])
pv.next_window = _nw
check(r == ("ran", 0, None) and SNAPS[-1]["waiting"] == "closed" and "retry_at" not in SNAPS[-1],
      "half-updated workspace (an older president_vault): the same gap without retry_at, the worker keeps running", (r, SNAPS[-1:]))

# 「確認登入」 in the account-query window: the login would pass and the read fail — never tried
def confirm(at):
    """→ (exit, logins, stop, the probe file) of one 「確認登入」."""
    for p in (pv.STOP, pw.PROBE_PATH):
        os.path.exists(p) and os.remove(p)
    CLOCKS[:], LOGIN_SCRIPT[:], READS[:] = [at], [], []
    n = FakeUnitrade.logins
    with contextlib.redirect_stdout(io.StringIO()):
        rc_ = pw.run_once()
    return rc_, FakeUnitrade.logins - n, pv.stopped(), json.load(open(pw.PROBE_PATH, encoding="utf-8"))


sys.path.insert(0, os.path.join(ROOT, "runtime"))
import president_connect as pc  # noqa: E402
for at in (T(2026, 11, 5, 6, 0), T(2026, 11, 5, 7, 29), T(2026, 11, 8, 6, 30), T(2026, 11, 5, 5, 40)):
    c = confirm(at)
    check(c[:3] == (2, 0, None) and pc.probe_state(c[3], c[0]) == {"state": "maintenance"},
          f"「確認登入」 at {at:%a %H:%M}: no login, no stop, the page's maintenance class", c)
for at in (T(2026, 11, 5, 5, 55), T(2026, 11, 5, 7, 30)):
    c = confirm(at)
    check(c[:3] == (0, 1, None) and c[3]["ok"] is True, f"「確認登入」 at {at:%H:%M}: one login, as before", c[:3])

# --install (cloud): the first snapshot decides the exit code
import shutil  # noqa: E402
_deploy, pw.DEPLOYMENTS_PATH = pw.DEPLOYMENTS_PATH, os.path.join(TMP, "state", "deployments.json")
_nssm_was, _which, _osname = pw._nssm, shutil.which, os.name


def install_exit(snap):
    CLOCKS[:] = [T(2026, 11, 8, 10, 0)]
    os.path.exists(pw.OUT_PATH) and os.remove(pw.OUT_PATH)

    def nssm(*a, **k):
        if a[0] == "start":
            json.dump(dict(snap, read_at=pw.time.time()), open(pw.OUT_PATH, "w", encoding="utf-8"))
        return 0
    pw._nssm, shutil.which = nssm, lambda n: n
    pw.os = types.SimpleNamespace(**{k: getattr(os, k) for k in dir(os) if not k.startswith("__")})
    pw.os.name = "nt"
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return pw.install()
    finally:
        pw.os, pw._nssm, shutil.which = os, _nssm_was, _which


got = [install_exit(s) for s in ({"ok": True}, {"ok": False, "waiting": "closed"}, {"ok": False, "waiting": "login"},
                                 {"ok": False, "waiting": "account"}, {"ok": False, "waiting": "login_retry"}, {"ok": False, "error": "x"})]
check(got == [0, 4, 4, 4, 2, 2] and pw.MARKET_CLOSED_EXIT == 4 == pc.MARKET_CLOSED_EXIT and pw.LOGIN_STOPPED_EXIT != 4,
      "--install: good 0, the three planned gaps 4 (= the runtime's constant), a login retry or a failed read 2", got)
pw.DEPLOYMENTS_PATH = _deploy

# the account entry the pages read (lib/account_president.waiting_info → runtime/account_reader)
import account_reader as ar  # noqa: E402
from lib import account_president as ap  # noqa: E402


def entry_of(snap):
    with open(ap._SNAPSHOT, "w", encoding="utf-8") as f:
        json.dump(dict(snap, read_at=time.time()), f)
    return ar.read_venue("president", {})


for w, at in (("closed", 1794184200.0), ("login", 1794184200.0), ("account", 1794184200.0), ("login_retry", 1794184200.0), ("closed", None)):
    e = entry_of(dict({"ok": False, "error": "x", "waiting": w}, **({"retry_at": at} if at else {})))
    check(e["ok"] is False and e["positions"] is None and e["equity"] is None and e.get("waiting") == w and e.get("retry_at") == at,
          f"account entry while '{w}'{'' if at else ' (no retry_at)'}: not read, positions None (never an empty book), waiting and retry_at on it", e)
e = entry_of({"ok": False, "error": "president worker error"})
check(e["ok"] is False and "waiting" not in e and ap.waiting_info() is None, "a failed read carries no `waiting`", e)
os.remove(ap._SNAPSHOT)

r = run([T(2026, 11, 8, 10, 0), T(2026, 11, 9, 8, 30)], probe=PROBE)
check(r == ("ran", 1, None) and SNAPS[-1].get("equity") == 1.0 and SNAPS[-1].get("maintenance") is None,
      "…at Monday's 08:30 the worker logs in once and its own read replaces the carried one", (r, SNAPS[-1:]))
r = run([T(2026, 11, 5, 10, 0)], probe=dict(PROBE, data_at=int(T(2026, 11, 5, 9, 58).timestamp())))
check(r == ("ran", 1, None) and SNAPS[0].get("equity") == 1.0,
      "connected inside a window: one login and a real read, as before", (r, SNAPS))

# ── 4. TIMEOUT: one retry, the second in a row stops ────────────────────────
r = run([T(2026, 11, 5, 8, 30), T(2026, 11, 5, 8, 32), T(2026, 11, 5, 8, 35, 1), T(2026, 11, 5, 8, 36)],
        logins=[TIMEOUT, OK])
check(r == ("ran", 2, None) and not NOTIFIED and not os.path.exists(pv._timeouts_path()),
      "08:30 TIMEOUT: no stop, no login at 08:32, retried at 08:35 and passes (count cleared)", r)
for label, first in (("Timeout", TIMEOUT), ("read timed out", Resp(False, "Read timed out. (read timeout=30)")),
                     ("connection refused", Resp(False, "Max retries exceeded (Caused by NewConnectionError("
                                                        "'Failed to establish a new connection'))"))):
    r = run([T(2026, 11, 5, 8, 30), T(2026, 11, 5, 8, 35, 1)], logins=[first, TIMEOUT])
    check(r == (STOPPED, 2, "TIMEOUT") and NOTIFIED == ["TIMEOUT"] and SNAPS[-1].get("login_stopped"),
          f"{label}, then Timeout: the second in a row stops, P1 once — 2 logins", (r, NOTIFIED))
real_lt = pv.LOGIN_TIMEOUT_S
pv.LOGIN_TIMEOUT_S = 0.05
hang = threading.Event()
r = run([T(2026, 11, 5, 8, 30)], logins=[lambda: hang.wait(0.3) or OK])
pv.LOGIN_TIMEOUT_S = real_lt
check(r == ("ran", 1, None) and not NOTIFIED, "a login hanging past LOGIN_TIMEOUT_S is a TIMEOUT: the first does not stop", r)
r = run([T(2026, 11, 4, 3, 22), T(2026, 11, 4, 3, 23, 51), T(2026, 11, 4, 3, 28, 52)],
        logins=[OK, TIMEOUT, OK], reads=[True, STALE])
check(r == ("ran", 3, None) and not NOTIFIED, "11-04 03:23: a dropped night session's re-login times out, 5 min later it passes", r)
r = run([T(2026, 11, 4, 3, 22), T(2026, 11, 4, 3, 23, 51), T(2026, 11, 4, 3, 28, 52)],
        logins=[OK, TIMEOUT, TIMEOUT], reads=[True, STALE])
check(r == (STOPPED, 3, "TIMEOUT") and NOTIFIED == ["TIMEOUT"], "…and when that one times out too, it stops", r)
for p in (pv.STOP, pv._timeouts_path()):
    os.path.exists(p) and os.remove(p)
CLOCKS[:] = [T(2026, 11, 5, 10, 0)]
LOGIN_SCRIPT[:] = [TIMEOUT]
e = None
try:
    pv.login(pv.resolve(), pw.SDK_LOG_DIR)
except pv.LoginError as x:
    e = x
check(e is not None and e.retry and pv.stopped() is None, "an order's login that times out: no stop, a retry is allowed")
r = run([T(2026, 11, 5, 14, 45)], logins=[TIMEOUT], keep_count=True)
check(r == (STOPPED, 1, "TIMEOUT"), "…the worker's next TIMEOUT is the second in a row on this machine: stops", r)
open(pv._timeouts_path(), "w").write("{not json")
r = run([T(2026, 11, 5, 8, 30)], logins=[TIMEOUT], keep_count=True)
check(r == (STOPPED, 1, "TIMEOUT"), "an unreadable count stops (it must not buy another try)", r)

# ── 5. other classes stop at once ────────────────────────────────────────────
for label, resp, kind in (("統一's wrong-password reply", Resp(False, "服務中台發生錯誤-994-[SP000101][001]輸入資料錯誤，請洽客服中心"), "PASSWORD"),
                          ("統一's no-such-id reply", Resp(False, "服務中台發生錯誤-994-[AG000005][001][007]查無資料"), "PASSWORD"),
                          ("certificate of another id", Resp(False, ":!! A123456789 {subject}"), "CERT_MISMATCH"),
                          ("an unclassified refusal", Resp(False, "<html>503 Service Unavailable</html>"), "UNKNOWN")):
    r = run([T(2026, 11, 5, 8, 30)], logins=[resp])
    stop = json.load(open(pv.STOP, encoding="utf-8"))
    check(r == (STOPPED, 1, kind) and NOTIFIED == [kind], f"{label}: {kind}, stops at the first login", (r, NOTIFIED))
    if kind == "UNKNOWN":
        check(stop.get("detail") == "<html>503 Service Unavailable</html>", "UNKNOWN keeps the broker's text in the local stop file", stop)
    else:
        check("detail" not in stop and "A123456789" not in json.dumps(stop), f"{kind} keeps the class only", stop)

# 「確認登入」: a pass clears the TIMEOUT count; a TIMEOUT under the user's press stops at once
for p in (pv.STOP, pv._timeouts_path()):
    os.path.exists(p) and os.remove(p)
json.dump({"count": 1, "at": 0}, open(pv._timeouts_path(), "w"))
CLOCKS[:] = [T(2026, 11, 5, 10, 0)]
LOGIN_SCRIPT[:] = [OK]
with contextlib.redirect_stdout(io.StringIO()):
    rc = pw.run_once()
check(rc == 0 and not os.path.exists(pv._timeouts_path()), "a 「確認登入」 that passes clears the TIMEOUT count")
LOGIN_SCRIPT[:] = [TIMEOUT]
with contextlib.redirect_stdout(io.StringIO()):
    rc = pw.run_once()
check(rc == 2 and pv.stopped() == "TIMEOUT", "a 「確認登入」 that times out stops at once (the user sees the answer)")

# ── 6. one login at a time on the machine (worker, orders, 「確認登入」) ───────
for p in (pv.STOP, pv._timeouts_path()):
    os.path.exists(p) and os.remove(p)
json.dump({"count": 1, "at": 0}, open(pv._timeouts_path(), "w"))   # one TIMEOUT already spent
CLOCKS[:] = [T(2026, 11, 5, 10, 0)]
gate = threading.Event()
LOGIN_SCRIPT[:] = [lambda: gate.wait(5) and TIMEOUT]
got = {}


def _try(name):
    try:
        pv.login(pv.resolve(), pw.SDK_LOG_DIR)
        got[name] = "OK"
    except pv.LoginError as x:
        got[name] = x.kind


n = FakeUnitrade.logins
a = threading.Thread(target=_try, args=("first",))
a.start()
while FakeUnitrade.logins == n:   # the first login is now at the broker, holding the lock
    time.sleep(0.01)
b = threading.Thread(target=_try, args=("second",))
b.start()
time.sleep(0.3)
second_waited = b.is_alive()
gate.set()
a.join(10)
b.join(10)
check(second_waited and got == {"first": "TIMEOUT", "second": "STOPPED"} and FakeUnitrade.logins == n + 1,
      "two logins at once with one TIMEOUT spent: the second waits, then reads the stop the first wrote — "
      "never a third try", (second_waited, got, FakeUnitrade.logins - n))

import subprocess  # noqa: E402
os.path.exists(pv.STOP) and os.remove(pv.STOP)
lock = os.path.join(os.path.dirname(pv.STOP), "president_login.lock")
holder = subprocess.Popen([sys.executable, "-c", "import fcntl,os,sys,time\n"
                           f"fd=os.open({lock!r}, os.O_CREAT|os.O_RDWR); fcntl.flock(fd, fcntl.LOCK_EX)\n"
                           "print('HELD', flush=True); sys.stdin.readline()"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) if pv.fcntl else None
if holder:
    holder.stdout.readline()
    pv.time, real_wait = time, pv.LOGIN_LOCK_WAIT_S
    pv.LOGIN_LOCK_WAIT_S = 0.5
    n = FakeUnitrade.logins
    try:
        pv.login(pv.resolve(), pw.SDK_LOG_DIR)
        busy = None
    except pv.LoginError as x:
        busy = x.kind
    pv.time, pv.LOGIN_LOCK_WAIT_S = FakeTime(), real_wait
    holder.stdin.write("\n")
    holder.stdin.flush()
    holder.wait(10)
    check(busy == "BUSY" and FakeUnitrade.logins == n and pv.stopped() is None,
          "another process holds the login lock past the wait: BUSY, no broker contact, no stop", busy)
    r = run([T(2026, 11, 5, 8, 30), T(2026, 11, 5, 8, 31)])
    check(r == ("ran", 1, None), "…and the lock is free again once that process is gone", r)

# ── 7. the reconciler across a planned gap: 07:45 start → 08:30 login → the open, never a HALT ──
import manager.reconciler as rec  # noqa: E402
from lib import account_president as ap  # noqa: E402
ap._SNAPSHOT, ap.time = pw.OUT_PATH, FakeTime()
rec._current_venue = lambda: "president"
rec.get_positions = lambda: ap.get_positions({})
rec._read_env = lambda: {}
rec._key_fp, rec._guard_due = rec._key_fingerprint({}), False
HALTS, ROUNDS = [], []
rec._halt = lambda reason, message=None, **k: HALTS.append(reason)


def _round_then_tick():
    rec._next_round()
    try:
        rec._get_positions_guarded(now=CLOCKS[0].timestamp())
        ROUNDS.append((f"{CLOCKS[0]:%H:%M}", "read"))
    except rec.ReadSkipped:
        ROUNDS.append((f"{CLOCKS[0]:%H:%M}", "skipped"))
    except Exception as x:  # noqa: BLE001 — a counted failure is what this guards against
        ROUNDS.append((f"{CLOCKS[0]:%H:%M}", f"failed {type(x).__name__}"))
    _tick()


pw._write_snapshot, pw._sleep_until_refresh = _real_write_snapshot, _round_then_tick
stale = {"ok": True, "equity": 5.0, "positions": [], "data_at": int(T(2026, 11, 4, 22, 0).timestamp())}
r = run(minutes(T(2026, 11, 5, 7, 45), T(2026, 11, 5, 9, 0)), disk=stale)
check(r == ("ran", 1, None) and not HALTS and all(v == "skipped" for k, v in ROUNDS if k < "08:30")
      and all(v == "read" for k, v in ROUNDS if k >= "08:30"),
      "07:45 start with a snapshot older than 05:00: every round skipped until 08:30, read from 08:30 on, no HALT",
      (r, HALTS, sorted(set(v for _, v in ROUNDS))))
HALTS[:], ROUNDS[:] = [], []
r = run(minutes(T(2026, 11, 5, 8, 30), T(2026, 11, 5, 8, 50)), logins=[TIMEOUT, OK])
check(r == ("ran", 2, None) and not HALTS and all(v == "skipped" for k, v in ROUNDS if k < "08:35")
      and all(v == "read" for k, v in ROUNDS if k >= "08:35"),
      "08:30 TIMEOUT: rounds skipped while the retry waits, the 08:35 retry reads, no HALT", (r, HALTS, ROUNDS[:7]))
HALTS[:], ROUNDS[:] = [], []
os.remove(pw.OUT_PATH)
CLOCKS[:] = [T(2026, 11, 5, 10, 0)]
_real_write_snapshot({"ok": False, "error": "president worker error: something"})
for _ in range(4):
    rec._next_round()
    try:
        rec._get_positions_guarded(now=CLOCKS[0].timestamp())
    except Exception:  # noqa: BLE001
        pass
check(not HALTS and rec._consecutive_failures == 4 and rec._outage["since"] is not None,
      "a real failed read (no `waiting`) still counts and runs the outage clock, and never HALTs (Wei 12-15) — only the "
      "planned gap is skipped", (HALTS, rec._consecutive_failures))

print("\ncheck_president_login_drop: " + ("PASS" if not fails else f"FAILED ({fails})"))
sys.exit(1 if fails else 0)
