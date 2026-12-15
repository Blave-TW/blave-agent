"""統一期貨 read failures never HALT (spec desktop-halt-silent-2026-12-15 batch A, Wei 12-15 §4-1).

2026-12-11: 統一 answered get_position with a gateway's 503 page three times in two minutes. The worker
wrote it into the snapshot as a bare string, the reconciler could only call it UNKNOWN, and the third one
tripped a HALT that stood for four days after 統一 was back.

1. The worker classes a read that fails again right after a fresh login by WHERE it failed (A1): a refused
   query or a failed link → transient; a row the lib cannot read → unknown. Never by the broker's text.
2. Replay: the 503 page through the real worker main() and the real snapshot file → the reconciler skips
   the round, no HALT; when 統一 is back the first read goes through the account guard before any order.
3. A snapshot that is missing or stale is TRANSIENT (A2); a worker that predates error_class is UNKNOWN.
4. UNKNOWN for 29 minutes: no HALT, the report's read_outage is not long; 30 minutes: still no HALT,
   outage.long (the pages stop saying 執行中). A good read clears it.

Run: cd blave-agent && python3 tests/check_president_read_outage.py
"""
import contextlib, io, json, os, sys, tempfile, time, types
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="president-read-outage-")
os.makedirs(os.path.join(TMP, "state"), exist_ok=True)
os.makedirs(os.path.join(TMP, "manager"), exist_ok=True)
os.chdir(TMP)
os.environ["BLAVE_AGENT_HOME"] = os.environ["BLAVECLAW_HOME"] = TMP
os.environ["BLAVE_AGENT_WORKSPACE"] = TMP
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "runtime"))

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


class Resp:
    def __init__(self, ok, error=""):
        self.ok, self.error = ok, error


class FakeUnitrade:
    logins = 0

    def __init__(self):
        self.test_mode = True

    def login(self, *a):
        FakeUnitrade.logins += 1
        return Resp(True)

    def logout(self):
        pass

    def get_accounts(self):
        return ["A1"]


_ut, _utu = types.ModuleType("unitrade"), types.ModuleType("unitrade.unitrade")
_utu.Unitrade = FakeUnitrade
sys.modules["unitrade"], sys.modules["unitrade.unitrade"] = _ut, _utu

from lib import president_vault as pv, president_worker as pw, venue_errors  # noqa: E402

CLOCK = [datetime(2026, 12, 11, 11, 51, tzinfo=pw.TAIPEI).timestamp()]


class FakeDT(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromtimestamp(CLOCK[0], tz)


class FakeTime:
    def __getattr__(self, name):
        return getattr(time, name)

    @staticmethod
    def time():
        return CLOCK[0]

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
pv.notify_stopped = lambda min_age=0: None
pw.SDK_LOG_DIR = os.path.join(TMP, "state", "president_logs")
pw.HEARTBEAT_PATH = os.path.join(TMP, "state", "heartbeat", "president_worker")
pw.BACKOFF_PATH = os.path.join(TMP, "state", "president_worker_backoff.json")
pw.OUT_PATH = os.path.join(TMP, "state", "president_account.json")
pw._quote_api = lambda api: None

HTML_503 = ('<!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML 2.0//EN"><html><head><title>503 Service Unavailable</title>'
            '</head><body><h1>Service Unavailable</h1></body></html>')
READS = []
ROW = {"root": "TXF", "productid": "TXFL6", "month": "202612", "net": -1, "debug_ot_net": -1, "avg_cost_buy": 0.0,
       "avg_cost_sell": 23000.0, "floating_pnl": 0.0, "point_value": 200}


def _read(api, actno):
    """read_account's broker side: a scripted answer per call, the refusal through the real _check."""
    nxt = READS.pop(0) if READS else "ok"
    if nxt == "503":
        pw._check(Resp(False, HTML_503), "get_position")
    if isinstance(nxt, BaseException):
        raise nxt
    return {"ok": True, "equity": 100000.0, "margin_error": None, "positions": [dict(ROW)], "positions_no_data": False,
            "listed": {"TXF": ["TXFL6", "TXFA7"]}, "data_at": int(CLOCK[0]), "query_started_at": CLOCK[0]}


pw.read_account = _read


class _Done(Exception):
    pass


def _stop_after_one():
    raise _Done


pw._sleep_until_refresh = _stop_after_one


def worker_pass(reads):
    """One pass of the real worker main() (inside the night window) → its exit code and the snapshot it wrote."""
    for f in (pw.BACKOFF_PATH, pv.STOP):
        os.path.exists(f) and os.remove(f)
    READS[:] = list(reads)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            pw.main()
        code = "returned"
    except SystemExit as e:
        code = e.code
    except _Done:
        code = "ran"
    with open(pw.OUT_PATH, encoding="utf-8") as f:
        return code, json.load(f)


# ── 1. the worker's class of a failed read ───────────────────────────────────
refused = None
try:
    pw._check(Resp(False, HTML_503), "get_position")
except Exception as e:  # noqa: BLE001
    refused = e
check(isinstance(refused, pw.BrokerRefused) and str(refused).startswith("get_position failed:"),
      "a not-ok answer is a BrokerRefused; the message is unchanged", refused)
for exc, want, why in ((refused, "transient", "the broker refused the query (its 503 page)"),
                       (TimeoutError("read timed out"), "transient", "a timed-out link"),
                       (ConnectionResetError(54, "reset"), "transient", "a reset link"),
                       (pw.RateLimited("get_margin: 超過每分鐘限制"), "transient", "the per-minute cap"),
                       (RuntimeError("get_position: TXF row with unreadable contract code 'TXFZ9'"), "unknown",
                        "a row the lib cannot read"),
                       (KeyError("optequity"), "unknown", "a lib error")):
    check(pw.error_class(exc) == want, f"error_class: {why} → {want}", pw.error_class(exc))
check(pw.ERROR_TRANSIENT == venue_errors.TRANSIENT and pw.ERROR_UNKNOWN == venue_errors.UNKNOWN,
      "the worker's classes are lib.venue_errors' values")
# the same broker text, raised from somewhere else, is not classed by its text
check(pw.error_class(RuntimeError(f"get_position failed: {HTML_503}")) == "unknown",
      "the class comes from where it failed, not from the text: the 503 page in a plain RuntimeError stays unknown")

code, snap = worker_pass(["503", "503"])
check(code == 1 and snap.get("ok") is False and snap.get("error_class") == "transient"
      and "Service Unavailable" in snap.get("error", "") and FakeUnitrade.logins == 2,
      "worker: the 503 page on the held session and again after one fresh login → backoff exit, "
      "snapshot ok:false with error_class transient", (code, snap, FakeUnitrade.logins))
code, snap = worker_pass([RuntimeError("get_position: TXF row with unreadable contract code 'TXFZ9'")] * 2)
check(code == 1 and snap.get("error_class") == "unknown", "worker: an unreadable row twice → error_class unknown",
      (code, snap))
code, snap = worker_pass(["ok"])
check(code == "ran" and snap.get("ok") is True and "error_class" not in snap, "worker: a good read writes no class", snap)

# ── 2. the reconciler on those snapshots ─────────────────────────────────────
import manager.reconciler as rec  # noqa: E402
from lib import account_president as ap  # noqa: E402
import portfolio_reporter as reporter  # noqa: E402

ap._SNAPSHOT, ap.time = pw.OUT_PATH, FakeTime()
rec._current_venue = lambda: "president"
rec.get_positions = lambda: ap.get_positions({})
rec._read_env = lambda: {}
HALTS, EMITTED, GUARDED = [], [], []
rec._halt = lambda reason, message=None, **k: HALTS.append(reason)
rec.events.emit = lambda t, **p: EMITTED.append((t, p))
rec.send_telegram = lambda m: None
rec._president_no_data_held = lambda venue=None: None
rec._read_account_id = lambda venue, env: (None, None, False)
rec.aggregate_portfolio = lambda: {"TXF": {"side": "short", "size": 1.0, "gated": False}}
_real_decide = rec.account_guard_decide


def _decide(*a, **k):
    GUARDED.append(CLOCK[0])
    return _real_decide(*a, **k)


rec.account_guard_decide = _decide


def write_snap(doc, age=0):
    with open(pw.OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(dict(doc, read_at=CLOCK[0] - age), f)


def rnd(t):
    """One reconciler read at CLOCK = t → 'ok' | 'skip' | the exception."""
    CLOCK[0] = t
    rec._next_round()
    try:
        rec._get_positions_guarded(now=t)
        return "ok"
    except rec.ReadSkipped:
        return "skip"
    except Exception as e:  # noqa: BLE001
        return e


def fresh():
    rec._consecutive_failures = 0
    rec._reset_outage()
    rec._guard_due, rec._key_fp = False, rec._key_fingerprint({})
    rec._account_guard = {}
    HALTS[:], EMITTED[:], GUARDED[:] = [], [], []


T0 = datetime(2026, 12, 11, 11, 51, tzinfo=pw.TAIPEI).timestamp()
fresh()
CLOCK[0] = T0
_, snap503 = worker_pass(["503", "503"])
outs = []
for i in range(3):  # 11:51, 11:52, 11:53 — the three rounds that tripped the HALT on 12-11
    write_snap(snap503)
    outs.append(rnd(T0 + 60 * i))
check(outs == ["skip"] * 3 and not HALTS, "12-11 replay: three 503 rounds are skipped as transient, no HALT", (outs, HALTS))
check(rec._guard_due and rec._outage["since"] == T0 and rec._outage["kind"] == "transient",
      "…the outage clock runs from the first one and the account guard is due", rec._outage)
check(not GUARDED, "…and nothing reached the account guard while the reads failed")
CLOCK[0] = T0 + 7 * 60
_, good = worker_pass(["ok"])
write_snap(good)
check(rnd(T0 + 7 * 60) == "ok" and GUARDED == [T0 + 7 * 60] and not rec._guard_due and not HALTS,
      "11:58 統一 back: the first good read goes through the account guard before anything trades", (GUARDED, HALTS))
check(rec._outage["since"] is None and not os.path.exists(rec.OUTAGE_PATH), "…and the outage is over")

# ── 3. missing, stale, a worker without the field ────────────────────────────
fresh()
os.remove(pw.OUT_PATH)
e = None
try:
    ap.get_positions({})
except Exception as x:  # noqa: BLE001
    e = x
check(isinstance(e, ap.SnapshotUnavailable) and "president snapshot missing" in str(e),
      "missing snapshot: SnapshotUnavailable, same message", e)
check(rnd(T0) == "skip" and not HALTS and ap.classify(e) == venue_errors.TRANSIENT,
      "missing snapshot → TRANSIENT: round skipped, no HALT")
write_snap(good, age=ap._STALE_S + 1)
try:
    ap.get_positions({})
except Exception as x:  # noqa: BLE001
    e = x
check(isinstance(e, ap.SnapshotUnavailable) and "president snapshot stale" in str(e),
      "stale snapshot: SnapshotUnavailable, same message", e)
check(rnd(T0 + 300) == "skip" and not HALTS, "stale snapshot → TRANSIENT: round skipped, no HALT")
old_worker = {k: v for k, v in snap503.items() if k != "error_class"}
write_snap(old_worker)
out = rnd(T0 + 600)
check(isinstance(out, ap.WorkerError) and out.error_class is None and not HALTS and rec._consecutive_failures == 1,
      "a worker without error_class → UNKNOWN (counted, the round fails), still no HALT", out)
write_snap(dict(snap503, error_class="credential"))
try:
    ap.get_positions({})
except Exception as x:  # noqa: BLE001
    e = x
check(ap.classify(e) is None, "an error_class other than transient is not taken as TRANSIENT (falls to the floor)")

# ── 4. UNKNOWN for 29 and 30 minutes ─────────────────────────────────────────
fresh()
unknown = {k: v for k, v in snap503.items() if k != "error_class"}
for m in range(0, 30):
    write_snap(unknown)
    rnd(T0 + 60 * m)
ro = reporter.read_outage(os.path.join(TMP, "state"), now=T0 + 29 * 60)
check(not HALTS and ro and ro["long"] is False and ro["minutes"] == 29 and ro["kind"] == "unknown"
      and ro["venue"] == "president" and ro["since"] == int(T0),
      "UNKNOWN for 29 min: no HALT, read_outage present but not long", (HALTS, ro))
check(not [p for t, p in EMITTED if t == "exchange_unreachable"], "…no exchange_unreachable yet")
write_snap(unknown)
rnd(T0 + 30 * 60)
ro = reporter.read_outage(os.path.join(TMP, "state"), now=T0 + 30 * 60)
check(not HALTS and ro and ro["long"] is True and ro["minutes"] == 30,
      "UNKNOWN for 30 min: still no HALT, outage.long — the pages must not say 執行中", (HALTS, ro))
check([p for t, p in EMITTED if t == "exchange_unreachable"] == [{"venue": "president", "minutes": 30, "code": None, "kind": "unknown"}],
      "…one exchange_unreachable at 30 min", EMITTED)
check(reporter.read_outage(os.path.join(TMP, "state"), now=T0 + 30 * 60 + reporter.READ_OUTAGE_STALE_S + 1) is None,
      "a record older than the reconciler keeps (its process gone) is not reported")
write_snap(good)
check(rnd(T0 + 31 * 60) == "ok" and reporter.read_outage(os.path.join(TMP, "state"), now=T0 + 31 * 60) is None
      and [p for t, p in EMITTED if t == "exchange_recovered"] == [{"gated": True, "venue": "president", "minutes": 31}],
      "a good read: read_outage gone, exchange_recovered", EMITTED)
check(reporter.READ_OUTAGE_LONG_S == rec.UNREACHABLE_EVENT_AFTER_S and reporter.READ_OUTAGE_STALE_S == rec.OUTAGE_STALE_S,
      "the report's thresholds are the reconciler's")
# the report carries it top-level (original account) and per added account
os.makedirs(os.path.join(TMP, "state", "accounts", "binance__a2"), exist_ok=True)
with open(os.path.join(TMP, "state", "accounts", "binance__a2", "reconciler_outage.json"), "w") as f:
    json.dump({"since": T0, "last": T0 + 1900, "venue": "binance", "announced": True, "kind": "transient"}, f)
ro = reporter.read_outage(reporter._account_state("binance__a2"), now=T0 + 1900)
check(ro and ro["long"] is True and ro["kind"] == "transient", "an added account's own outage file is read", ro)
src = open(os.path.join(ROOT, "runtime", "portfolio_reporter.py"), encoding="utf-8").read()
check('"outage": read_outage(),' in src and '"outage": read_outage(st),' in src,
      "build_report puts it under reconciler and under each trade_accounts row")

# ── 4b. the clock does not restart under a pause, a resume or a restart (designer spec halt-silent-b §2) ──
from lib import guard  # noqa: E402
fresh()
for m in range(0, 10):
    write_snap(unknown)
    rnd(T0 + 60 * m)
guard.trip_halt("user pressed pause", "web")
for m in range(10, 20):
    write_snap(unknown)
    rnd(T0 + 60 * m)
check(rec._outage["since"] == T0 and not [p for t, p in EMITTED if t == "exchange_unreachable"],
      "paused: failed reads keep the clock from the first failure (and send no 'resumes by itself')", rec._outage)
guard.clear_halt("test")
rec._outage = rec._load_outage(now=T0 + 20 * 60)  # 啟動下單 restarts the reconciler
write_snap(unknown)
rnd(T0 + 21 * 60)
ro = reporter.read_outage(os.path.join(TMP, "state"), now=T0 + 31 * 60)
check(rec._outage["since"] == T0 and ro and ro["since"] == int(T0) and ro["long"] is True,
      "resumed and restarted, still unreadable: the same clock, long at 31 min — straight to 重試中, no 執行中 in between", ro)
write_snap(good)
rnd(T0 + 32 * 60)

# ── 4c. a read HALT from before this change, still standing: the report says so in fields ──
with open(os.path.join(TMP, "state", "HALT"), "w") as f:
    json.dump({"reason": "3 consecutive position-read errors the bot could not classify (last: president None: "
                         "president worker error: RuntimeError: get_position failed: <html>503</html>)",
               "source": "reconciler", "ts": "2026-12-11T11:53:00+08:00"}, f)
h = reporter.halt_state()
check(h["halted"] and h.get("kind") == "read" and h.get("venue") == "president", "legacy read HALT → kind read, venue president", h)
with open(os.path.join(TMP, "state", "HALT"), "w") as f:
    json.dump({"reason": "3 consecutive position-read errors the bot could not classify (last: ? RuntimeError: x)",
               "source": "reconciler"}, f)
h = reporter.halt_state()
check(h.get("kind") == "read" and h.get("venue") is None, "…venue unknown → kind read, venue None", h)
with open(os.path.join(TMP, "state", "HALT"), "w") as f:
    json.dump({"reason": "the exchange rejected the API key / permission (okx 50111)", "source": "reconciler"}, f)
h = reporter.halt_state()
check("kind" not in h and "venue" not in h, "any other HALT carries neither", h)
os.remove(os.path.join(TMP, "state", "HALT"))

# ── 4d. the hourly 「這一輪沒跑完」 Telegram carries a short one-line reason, not a venue's whole page ──
short = rec._short_error(RuntimeError(f"president worker error: {HTML_503 * 3}\n  second line"))
check(len(short) == rec.ERROR_NOTIFY_MAX_CHARS and short.endswith("…") and "\n" not in short
      and rec._short_error(RuntimeError("busy")) == "busy", "hourly notice: one line, cut at ERROR_NOTIFY_MAX_CHARS", short)
check('原因：{_short_error(e)}' in open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read(),
      "…and the main loop's notice uses it")

# ── 5. the desktop's twHeld inputs (spec D3／D4) ─────────────────────────────
import account_reader  # noqa: E402
import lib.portfolio as _pf  # noqa: E402

BOOK = {}
_pf.ledger_positions = lambda venue=None: dict(BOOK)
CLOCK[0] = T0 + 40 * 60
write_snap(dict(good, positions=[], positions_no_data=True))
lr = os.path.join(TMP, "manager", "last_reconcile.json")
os.path.exists(lr) and os.remove(lr)
e1 = account_reader.read_venue("president", {})
check(e1["ok"] and e1["positions"] == {} and e1.get("positions_no_data") is True and "positions_untrusted" not in e1,
      "account_reader: 查無資料 with no book and no last good read → an empty read it trusts, flagged positions_no_data", e1)
BOOK["TXF"] = {"side": "short", "size": 1.0}
e2 = account_reader.read_venue("president", {})
check(e2["ok"] and e2.get("positions_untrusted") is True, "…the bot's book holds TXF → positions_untrusted (the desktop reads unknown)", e2)
BOOK.clear()
with open(lr, "w") as f:
    json.dump({"actual": {"TXF": {"side": "short", "size": 1.0, "exchange": "president"}}}, f)
check("positions_untrusted" not in account_reader.read_venue("president", {}),
      "…the reader does not read the per-account last_reconcile.json (book half only: the last good read would stay stuck after the bot closes)")
_pf.ledger_positions = lambda venue=None: (_ for _ in ()).throw(OSError("locked"))
check(account_reader.read_venue("president", {}).get("positions_untrusted") is True,
      "…a book that cannot be read counts as held (same as the reconciler)")
write_snap(good)
e4 = account_reader.read_venue("president", {})
check(e4["ok"] and e4["positions"] and "positions_no_data" not in e4 and "positions_untrusted" not in e4,
      "a normal read carries neither flag", e4)

envp = os.path.join(TMP, ".env")
os.path.exists(envp) and os.remove(envp)
check(reporter.venues() == {} and reporter._venues_unread is False, "reporter: no .env = nothing bound, not 'unread'")
with open(envp, "w") as f:
    f.write("OKX_API_KEY=k\nOKX_SECRET_KEY=s\n")
_real_read = reporter._read_lines
reporter._read_lines = lambda path: (_ for _ in ()).throw(PermissionError(13, "locked"))
reporter.atomic_file.REPLACE_RETRY_DELAYS = ()
check(reporter.venues() == {} and reporter._venues_unread is True,
      "reporter: .env there but unreadable → {} as before, and _venues_unread set")
reporter._read_lines = _real_read
check("okx" in reporter.venues() and reporter._venues_unread is False, "…readable again → venues back, flag cleared")
check('**({"venues_unread": True} if vens_unread else {}),' in src and "vens_unread = _venues_unread" in src,
      "build_report reports it next to venues, captured right after its own venues() call")

print("\ncheck_president_read_outage: " + ("PASS" if not fails else f"FAILED ({fails})"))
sys.exit(1 if fails else 0)
