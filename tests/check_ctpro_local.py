"""CTPro 送單 setup on the desktop (spec ctpro-desktop-2026-11-14 §4 steps 2–10, §5.7 ①, §13 E; design D1 v2 §2.1):
runtime/ctpro_local.py (the route file) and the lib side it runs (lib/ctpro_route lots_check / write_initial /
files_at_book / the CLI). No Windows, no CTPro, no broker: a fake CTPro reads the signal files and moves a fake
account to them; IS_WINDOWS is seamed, B_READY is set True here (the lib ships it True; a lib turned back off refuses the writes).

  1. dispatch: off the desktop / off Windows / wrong shape refused; only while paused; local-only, main-process-only
  2. folder: refused inside the workspace, above it, the home folder, TEMP, a sync client's folder, a network share,
     not absolute; the default folder made when missing; a new folder drops the old signal record; not while on
  3. check: book ≠ account → MISMATCH and nothing written; a failed read → READ_FAILED; a match writes each product's
     file at the book, recorded (the tamper check sees no tamper)
  4. start: verify (book = account = files) then on; an edited file → NOT_WRITTEN, stays off
  5. the §4 flow end to end: folder → check → start → the reconciler writes a new target → the fake CTPro fills →
     back refused while the account trails the book, then back → route off
  6. the CLI's JSON line through _run_lib (codes, rows, files only); local_info (route, written times, last op)
Run: cd blave-agent && .venv/bin/python tests/check_ctpro_local.py
"""
import json
import os
import re
import shutil
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.realpath(tempfile.mkdtemp(prefix="ctplocal-", dir=os.environ.get("SCRATCHPAD") or None))
WS = os.path.join(BASE, "workspace")
for d in ("state", "manager", "lib"):
    os.makedirs(os.path.join(WS, d))
FOLDER = os.path.join(BASE, "Blave-CTPro")
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["BLAVE_AGENT_LOCAL"] = "1"
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)

# the broker: one fake account the fake CTPro moves (positions as account_capital returns them)
ACCOUNT = {"TMF": 0, "MXF": 0}
fake_acct = types.ModuleType("lib.account_capital")
fake_acct._FUT_RE = re.compile(r"^(MTX|TX|TM)(\d{2})(0[1-9]|1[0-2])$")
READ_FAIL = [False]
SEEN_ENV = []
MERGED = []   # lots_check reads every month (lib/ctpro_route.read_positions)


def _positions(env=None, merge_months=False):
    SEEN_ENV.append(env)
    MERGED.append(merge_months)
    if READ_FAIL[0]:
        raise ConnectionError("broker down")
    code = {"TMF": "TM2701", "MXF": "MTX2701"}
    return [{"symbol": code[k], "side": "long" if n > 0 else "short", "size": abs(n)} for k, n in ACCOUNT.items() if n]


fake_acct.get_positions = _positions
# the worker's read began well after any write here (tests/check_ctpro_fresh.py has the reads that did not)
fake_acct._read_snapshot = lambda: {"query_started_at": time.time() + 60}
sys.modules["lib.account_capital"] = fake_acct

from lib import ctpro_route as cr  # noqa: E402
from lib import guard, portfolio  # noqa: E402
import ctpro_local as ctl  # noqa: E402
import local_daemon as ld  # noqa: E402

cr.ROUTE_PATH = os.path.join(BASE, "credentials", "ctpro_route.json")
cr.STATE_PATH = os.path.join(BASE, "credentials", "ctpro_signal.json")
cr.LOCK_DIR = os.path.join(BASE, "credentials")
cr.B_READY = True
cr.market_shut = lambda: False
cr.max_lots = lambda venue, root: 10
BOOK = {"TMF": 0, "MXF": 0}
portfolio.ledger_positions = lambda venue=None: {k: {"side": "long" if n > 0 else "short", "size": abs(n)}
                                                 for k, n in BOOK.items() if n}
cr.portfolio_roots = lambda venue: ["MXF", "TMF"]
ctl.IS_WINDOWS = True
FAKE_TEMP = os.path.join(BASE, "Temp")
ctl._temp_dirs = lambda: [FAKE_TEMP]   # this test's own folders sit under the OS temp dir
# the runtime runs `python -m lib.ctpro_route <op> <venue>`; here the same CLI in this process (section 6 runs the parse)
RAN = []


def lib_inline(op, venue, *said):
    RAN.append(op)
    return json.loads(json.dumps(cr._setup_cli([op, venue, *said])))


REAL_RUN_LIB = ctl._run_lib
ctl._run_lib = lib_inline
ABSENT = [False]
FLAT = {"lock": False, "procs": False}   # a close-all running: the lock probe / a flatten this daemon launched


def _flat_probe(k):
    if FLAT[k] == "boom":
        raise OSError("probe failed")
    return FLAT[k]


ctl._cl = lambda: types.SimpleNamespace(_workspace_python=lambda: sys.executable, _child_kw=lambda **kw: kw,
                                        reconciler_absent=lambda: ABSENT[0], _local_child_env=lambda: dict(os.environ),
                                        _flatten_already_running=lambda: _flat_probe("lock"),
                                        flatten_running=lambda: _flat_probe("procs"))
red = 0


def check(ok, name, got=None):
    global red
    print(("ok   " if ok else "FAIL ") + name + ("" if ok or got is None else f"  got: {got!r}"))
    if not ok:
        red += 1


class Deferred:
    def __init__(self, fn, cleanup=None):
        self.fn, self._cleanup = fn, cleanup

    def run(self):
        try:
            return self.fn()
        finally:
            if self._cleanup:
                self._cleanup()


def send(args):
    """One command the way command_listener runs it: (result, error code)."""
    try:
        out = ctl.local_dispatch(args, Deferred)
        if isinstance(out, Deferred):
            out = out.run()
        return out, None
    except ValueError as e:
        return None, str(e).split(":")[0]


def pause(on=True):
    halt = os.path.join(WS, "state", "HALT")
    if on:
        open(halt, "w").write("{}")
    elif os.path.exists(halt):
        os.remove(halt)


def ctpro_reads():
    """The fake CTPro: each Blave_*.txt in the folder is the position it sends the account to."""
    for root in ("TXF", "MXF", "TMF"):
        p = os.path.join(FOLDER, f"Blave_{root}.txt")
        if os.path.exists(p):
            t = cr.file_target(open(p, encoding="ascii").read())
            if t is not None and root in ACCOUNT:
                ACCOUNT[root] = t


def route():
    return json.load(open(cr.ROUTE_PATH)) if os.path.exists(cr.ROUTE_PATH) else None


# ── 1. dispatch ──────────────────────────────────────────────────────────────
check("ctpro_local" in ld.LOCAL_ONLY and "ctpro_local" not in ld.ALLOWED | ld.CLOUD_ONLY,
      "1 ctpro_local is local-only, never in the api's lists")
djs = open(os.path.join(ROOT, "shell", "daemon.js"), encoding="utf-8").read()
check(re.search(r'MAIN_ONLY_COMMANDS = new Set\(\[[^\]]*"ctpro_local"', djs) is not None
      and not re.search(r'UI_COMMANDS = new Set\(\[[^\]]*"ctpro_local"', djs), "1 shell/daemon.js: main process only")
os.environ["BLAVE_AGENT_LOCAL"] = "0"
check(send({"op": "check"})[1] == "NOT_LOCAL", "1 off the desktop: NOT_LOCAL")
os.environ["BLAVE_AGENT_LOCAL"] = "1"
ctl.IS_WINDOWS = False
check(send({"op": "check"})[1] == "NOT_WINDOWS", "1 off Windows: NOT_WINDOWS")
ctl.IS_WINDOWS = True
check(send({"op": "check", "x": 1})[1] == "BAD_ARGS" and send({"op": "folder"})[1] == "BAD_ARGS"
      and send({"op": "nope"})[1] == "BAD_ARGS", "1 any other shape: BAD_ARGS")
pause(False)
check(send({"op": "folder", "venue": "capital", "folder": FOLDER})[1] == "NOT_HALTED" and route() is None,
      "1 trading not paused: NOT_HALTED, no route written")
ABSENT[0] = True
check(send({"op": "check"})[1] == "NO_ROUTE",
      "1 never started (no HALT, no reconciler): let through (the setup's own checks answer) — D2 e2 必改 5")
ABSENT[0] = False
real_cl = ctl._cl
ctl._cl = lambda: types.SimpleNamespace(reconciler_absent=lambda: (_ for _ in ()).throw(OSError("probe failed")))
pause(False)
check(send({"op": "check"})[1] == "NOT_HALTED", "1 the reconciler probe itself fails: not let through (M1)")
ctl._cl = real_cl
pause()
# lots_check: the venue it was handed picks the account lib (an account id is no TW broker CTPro sends for), and the
# broker read gets the workspace .env through the entry (venue_wiring.read_env, the account view)
cr._WS = WS
try:
    cr.lots_check("capital__a2")
    check(False, "1 lots_check('capital__a2'): refused, as before venue_of")
except ValueError:
    check(True, "1 lots_check('capital__a2'): refused, as before venue_of")
with open(os.path.join(WS, ".env"), "w") as f:
    f.write("blave_api_key=bk\nCAPITAL_ID=A123\nBINANCE_API_KEY=bn\n")
del SEEN_ENV[:], MERGED[:]
cr.lots_check("capital")
from lib.venue_wiring import read_env  # noqa: E402
check(SEEN_ENV == [read_env(os.path.join(WS, ".env"))] and SEEN_ENV[0].get("CAPITAL_ID") == "A123",
      "1 lots_check reads the account through lib.account_capital with the workspace .env (read_env)", SEEN_ENV)
check(MERGED == [True], "1b lots_check reads every contract month (merge_months: CTPro's roll is no user month)", MERGED)
os.remove(os.path.join(WS, ".env"))
# lib's own gate (the agent can run the CLI): a reconciler beating and no HALT → NOT_HALTED before any read
hb = os.path.join(WS, "state", "heartbeat")
os.makedirs(hb, exist_ok=True)
open(os.path.join(hb, "reconciler"), "w").close()
pause(False)
check(cr._setup_cli(["check", "capital"]) == {"code": "NOT_HALTED"}, "1 lib check with a live reconciler, no HALT: NOT_HALTED")
import time as _t  # noqa: E402
old = _t.time() - 1000
os.utime(os.path.join(hb, "reconciler"), (old, old))
check(cr._setup_cli(["check", "capital"]).get("code") != "NOT_HALTED", "1 …a heartbeat older than 300 s, no stop mark: past the gate (M6)")
os.utime(os.path.join(hb, "reconciler"), None)
open(os.path.join(hb, "reconciler_progress"), "w").close()
os.utime(os.path.join(hb, "reconciler"), (old, old))
check(cr._setup_cli(["check", "capital"]) == {"code": "NOT_HALTED"},
      "1 …the heartbeat old but the progress stamp fresh (a long round): still NOT_HALTED (S1)")
os.remove(os.path.join(hb, "reconciler_progress"))
os.utime(os.path.join(hb, "reconciler"), None)
mark = os.path.join(WS, "state", "reconciler_stop_mark")
open(mark, "w").close()
os.utime(mark, (_t.time() + 5, _t.time() + 5))
check(cr._setup_cli(["check", "capital"]).get("code") != "NOT_HALTED", "1 …a fresh heartbeat older than the stop mark: past the gate (M7)")
os.remove(mark)
os.remove(os.path.join(hb, "reconciler"))
pause()
pause()
check(send({"op": "check"})[1] == "NO_ROUTE", "1 check before a folder: NO_ROUTE")

# ── 2. folder ────────────────────────────────────────────────────────────────
home = os.path.expanduser("~")
os.environ["OneDrive"] = os.path.join(BASE, "od")
cases = {os.path.join(WS, "ctpro"): "FOLDER_WS", WS: "FOLDER_WS", BASE: "FOLDER_WS", home: "FOLDER_WS",
         os.path.join(FAKE_TEMP, "x"): "FOLDER_WS",
         os.path.join(BASE, "od", "Docs"): "FOLDER_SYNC", os.path.join(BASE, "Dropbox", "c"): "FOLDER_SYNC",
         "\\\\nas\\share\\ctpro": "FOLDER_NET", "//nas/share": "FOLDER_NET", "relative\\dir": "FOLDER_BAD"}
got = {p: send({"op": "folder", "venue": "capital", "folder": p})[1] for p in cases}
check(got == cases and route() is None, "2 refused: workspace / above it / home / TEMP / OneDrive / Dropbox / network / relative", got)
check(ctl.folder_refusal(os.path.join(BASE, "Google Drive", "x")) == ("SYNC", "Google Drive"), "2 the sync app is named")
check(ctl.folder_refusal(os.path.join(BASE, "My Drive", "ctpro")) == ("SYNC", "Google Drive")
      and ctl.folder_refusal(os.path.join(BASE, "我的雲端硬碟", "ctpro")) == ("SYNC", "Google Drive"),
      "2 Google Drive for desktop's own folder names (G:\\My Drive, 我的雲端硬碟) are Google Drive too")
check(all(ctl.folder_refusal(os.path.join(BASE, n, "ctpro")) == ("SYNC", "Google Drive")
          for n in ("Shared drives", "共用雲端硬碟", ".shortcut-targets-by-id")),
      "2 …and its shared drives and shortcut targets (S3)")
real_norm = ctl._norm
ctl._norm = lambda p: "\\\\srv\\share\\sig" if p == os.path.join(BASE, "sig") else real_norm(p)
check(ctl.folder_refusal(os.path.join(BASE, "sig")) == ("NET", None),
      "2 a local path that resolves to a share (junction / symlink): NET")
ctl._norm = real_norm
check(send({"op": "folder", "venue": "okx", "folder": FOLDER})[1] == "BAD_ARGS", "2 a venue CTPro does not send for: BAD_ARGS")
_r0 = route()
check(ctl.OPEN == cr.OPEN == ctl.VENUES == ("capital", "president", "sinopac") and "NOT_OPEN" in ctl.LIB_CODES
      and send({"op": "folder", "venue": "sinopac", "folder": FOLDER})[1] == "FOLDER_WRITE" and route() == _r0,
      "2 all three open (Wei 12-22): 永豐 passes the OPEN gate to the folder check; runtime OPEN = lib OPEN; the lib's NOT_OPEN still passes through")
_open0, ctl.OPEN = ctl.OPEN, ("capital", "president")
check(send({"op": "folder", "venue": "sinopac", "folder": FOLDER})[1] == "NOT_OPEN" and route() == _r0,
      "2 a broker taken out of OPEN: NOT_OPEN before the folder check, no route file written")
ctl.OPEN = _open0
check(send({"op": "folder", "venue": "capital", "folder": FOLDER})[1] == "FOLDER_WRITE", "2 a folder that is not there (not the default): FOLDER_WRITE")
os.makedirs(FOLDER)
out, err = send({"op": "folder", "venue": "sinopac", "folder": FOLDER})
check(err is None and route() == {"venue": "sinopac", "on": False, "folder": FOLDER}, "2 永豐: the route is written off", (out, err, route()))
os.remove(cr.ROUTE_PATH) if _r0 is None else json.dump(_r0, open(cr.ROUTE_PATH, "w"))
ctl.DEFAULT_FOLDER = os.path.join(BASE, "Default-CTPro")
out, err = send({"op": "folder", "venue": "capital", "folder": ctl.DEFAULT_FOLDER})
check(err is None and os.path.isdir(ctl.DEFAULT_FOLDER) and route() == {"venue": "capital", "on": False, "folder": ctl.DEFAULT_FOLDER},
      "2 the default folder is made when missing; the route is written off", (out, err, route()))
os.makedirs(os.path.dirname(cr.STATE_PATH), exist_ok=True)
json.dump({"TMF": {"folder": "x"}}, open(cr.STATE_PATH, "w"))
out, err = send({"op": "folder", "venue": "capital", "folder": FOLDER})
check(err is None and route()["folder"] == FOLDER and not os.path.exists(cr.STATE_PATH),
      "2 another folder: route moved, the old signal record dropped", (err, route()))
json.dump({"TMF": {"folder": FOLDER}}, open(cr.STATE_PATH, "w"))
send({"op": "folder", "venue": "capital", "folder": FOLDER})
check(os.path.exists(cr.STATE_PATH), "2 the same folder again: the record stays")
os.remove(cr.STATE_PATH)

# ── 3. check ─────────────────────────────────────────────────────────────────
# lots already on the account that Blave's book does not have (bought by hand before the setup)
for held in (1, -2):
    ACCOUNT.update(TMF=held)
    out, err = send({"op": "check"})
    check(err == "MISMATCH" and {"root": "TMF", "book": 0, "held": held} in ctl._LAST["check"]["rows"]
          and not os.listdir(FOLDER) and send({"op": "start"})[1] is not None and route()["on"] is False,
          f"3 {held:+d} lot on the account and none in Blave's book: MISMATCH, nothing written, 開始交給 CTPro refused",
          (err, ctl._LAST.get("check"), os.listdir(FOLDER), route()))
BOOK.update(TMF=2, MXF=-1)
ACCOUNT.update(TMF=3, MXF=-1)
out, err = send({"op": "check"})
check(err == "MISMATCH" and ctl._LAST["check"]["rows"] == [{"root": "MXF", "book": -1, "held": -1}, {"root": "TMF", "book": 2, "held": 3}]
      and not os.listdir(FOLDER), "3 book ≠ account: MISMATCH with the rows, nothing written", (err, ctl._LAST.get("check"), os.listdir(FOLDER)))
READ_FAIL[0] = True
check(send({"op": "check"})[1] == "READ_FAILED" and not os.listdir(FOLDER), "3 the account cannot be read: READ_FAILED")
READ_FAIL[0] = False
ACCOUNT["TMF"] = 2
out, err = send({"op": "check"})
check(err is None and out["files"] == ["Blave_MXF", "Blave_TMF"]
      and sorted(os.listdir(FOLDER)) == ["Blave_MXF.txt", "Blave_TMF.txt"]
      and cr.file_target(open(os.path.join(FOLDER, "Blave_TMF.txt")).read()) == 2
      and cr.file_target(open(os.path.join(FOLDER, "Blave_MXF.txt")).read()) == -1,
      "3 a match: each product's file written at the book", (out, err))
check(cr.check_tamper("capital", act=False) == [] and not guard.halted() or os.path.exists(guard.HALT_PATH),
      "3 the files are on Blave's record: the tamper check finds nothing")
check(route()["on"] is False, "3 still off after the check")

# ── 4. start ─────────────────────────────────────────────────────────────────
open(os.path.join(FOLDER, "Blave_TMF.txt"), "w").write(cr.line("TMF", 5, 10))
out, err = send({"op": "start"})
check(err == "NOT_WRITTEN" and route()["on"] is False, "4 a file edited since the check: NOT_WRITTEN, stays off", err)
open(os.path.join(FOLDER, "Blave_TXF.txt"), "w").write(cr.line("TXF", 9, 10))
open(os.path.join(FOLDER, "Blave_X1.txt"), "w").write("x")
out, err = send({"op": "check"})
moved = sorted(f.split(".quarantine-")[0] for f in os.listdir(FOLDER) if ".quarantine-" in f)
check(err is None and moved == ["Blave_TMF.txt", "Blave_TXF.txt", "Blave_X1.txt"] and sorted(out.get("moved") or []) == moved
      and cr.file_target(open(os.path.join(FOLDER, "Blave_TMF.txt")).read()) == 2,
      "4 checking again: the edited file and a stray Blave file are moved aside (kept), the book written in place",
      (err, os.listdir(FOLDER)))
check(cr.check_tamper("capital", act=False) == [], "4 …and the tamper check is quiet on what the setup wrote")
open(os.path.join(FOLDER, "Blave_X2.txt"), "w").write("x")
real_q = cr._quarantine
cr._quarantine = lambda venue, folder, name, move=True: {"kind": "quarantine", "name": name, "tag": name, "state": "stuck"}
out, err = send({"op": "check"})
cr._quarantine = real_q
check(err == "FILE_STUCK" and ctl._LAST["check"].get("stuck") == ["Blave_X2.txt"] and os.path.exists(os.path.join(FOLDER, "Blave_X2.txt")),
      "4 a file Blave did not write that cannot be moved (held open): FILE_STUCK with its name, never reported moved (R5)",
      (err, ctl._LAST.get("check")))
os.remove(os.path.join(FOLDER, "Blave_X2.txt"))
real_inline = ctl._run_lib
moved_route = dict(route(), folder=os.path.join(BASE, "Other"))
ctl._run_lib = lambda op, venue: (json.dump(moved_route, open(cr.ROUTE_PATH, "w")), {"code": "OK", "rows": [], "files": []})[1]
real_route = route()
out, err = send({"op": "start"})
check(err == "NO_ROUTE" and route()["on"] is False, "4 the route moved to another folder while the start checked the old one: NO_ROUTE, stays off", err)
json.dump(real_route, open(cr.ROUTE_PATH, "w"))
ctl._run_lib = lambda op, venue: (pause(False), real_inline(op, venue))[1]
out, err = send({"op": "start"})
ctl._run_lib = real_inline
check(err == "NOT_HALTED" and route()["on"] is False, "4 trading resumed while the start was checking: NOT_HALTED, stays off", err)
pause()
# R10: a close-all running → start refused too (switching to CTPro mid-close splits that close between Blave and CTPro)
for k in ("lock", "procs"):
    FLAT[k] = True
    n0 = len(RAN)
    ctl._LAST.pop("start", None)
    out, err = send({"op": "start"})
    check(err == "FLATTEN_BUSY" and route()["on"] is False and len(RAN) == n0 and ctl._LAST.get("start", {}).get("code") == "FLATTEN_BUSY",
          f"4 start while a close-all runs ({k}): FLATTEN_BUSY at once (no lib run), stays off", (err, RAN[n0:]))
    FLAT[k] = False
ctl._run_lib = lambda op, venue, *said: (FLAT.__setitem__("procs", True), real_inline(op, venue))[1]
out, err = send({"op": "start"})
check(err == "FLATTEN_BUSY" and route()["on"] is False and ctl._LAST["start"]["code"] == "FLATTEN_BUSY",
      "4 a close started during start's verify: FLATTEN_BUSY before the route write, stays off", (err, ctl._LAST.get("start")))
ctl._run_lib, FLAT["procs"] = real_inline, False
real_run, ctl.subprocess.run = ctl.subprocess.run, lambda *a, **k: types.SimpleNamespace(
    stdout='{"code": "PRODUCT", "rows": [], "prods": ["TMF", "<b>", 3]}', stderr="", returncode=0)
ctl._run_lib = REAL_RUN_LIB
out, err = send({"op": "start"})
ctl.subprocess.run, ctl._run_lib = real_run, real_inline
check(err == "PRODUCT" and route()["on"] is False and ctl._LAST["start"]["prods"] == ["TMF"],
      "4 CTPro has no group of a product handed over: PRODUCT with the product, stays off", (err, ctl._LAST.get("start")))
out, err = send({"op": "start"})
check(err is None and route()["on"] is True and RAN[-1] == "verify", "4 verified: the route is on", (err, route()))
check(send({"op": "folder", "venue": "capital", "folder": FOLDER})[1] == "ROUTE_ON", "4 the folder cannot move while on")
check(send({"op": "start"}) == ({"code": "OK", "on": True}, None), "4 start again: already on, nothing run")
ctl._busy.acquire()
check(send({"op": "folder", "venue": "capital", "folder": FOLDER})[1] == "BUSY", "4 a folder change while a step runs: BUSY")
ctl._busy.release()

# ── 5. the flow on: a signal moves, CTPro fills, back ────────────────────────
check(cr.routed("capital"), "5 the order libs see the route (they refuse to send)")
pause(False)
res = cr.write_target("capital", "TMF", 3, base=2, source="reconciler")
check(res["written"] and cr.file_target(open(os.path.join(FOLDER, "Blave_TMF.txt")).read()) == 3,
      "5 the reconciler writes the new target", res)
ctpro_reads()
check(ACCOUNT == {"TMF": 3, "MXF": -1}, "5 the fake CTPro fills it", ACCOUNT)
check(ctl._written().get("TMF", {}).get("target") == 3, "5 local_info shows the written target and time", ctl._written())
pause()
# 5c 〔關閉部位〕 (review-e3 必改 1): the paused close of one product through close_symbol — gates first, then the run
CLOSES = []
_rc0 = ctl._run_close
ctl._run_close = lambda venue, root: (CLOSES.append((venue, root)), {"code": "OK"})[1]
check(send({"op": "close", "root": "BTC"})[1] == "BAD_ARGS" and send({"op": "close"})[1] == "BAD_ARGS"
      and send({"op": "close", "root": "TMF", "venue": "capital"})[1] == "BAD_ARGS" and not CLOSES,
      "5c close: a product that is not TXF / MXF / TMF, or any other shape: BAD_ARGS, nothing run")
pause(False)
ABSENT[0] = True   # no reconciler: _halted lets setup through, but the close needs a real HALT (close_symbol refuses without one)
check(send({"op": "close", "root": "TMF"})[1] == "NOT_HALTED" and not CLOSES, "5c close without a HALT file: NOT_HALTED, nothing run")
ABSENT[0] = False
pause()
FLAT["procs"] = True
ctl._LAST.pop("close", None)
check(send({"op": "close", "root": "TMF"})[1] == "FLATTEN_BUSY" and not CLOSES and ctl._LAST.get("close", {}).get("code") == "FLATTEN_BUSY",
      "5c close while a close-all runs: FLATTEN_BUSY (in the status too), nothing run")
FLAT["procs"] = False
ctl._busy.acquire()
ctl._LAST.pop("close", None)
check(send({"op": "close", "root": "TMF"})[1] == "BUSY" and not CLOSES and ctl._LAST.get("close", {}).get("code") == "BUSY",
      "5c close while another CTPro step runs: BUSY, in the status too (audit S27, as S22)")
ctl._busy.release()
out, err = send({"op": "close", "root": "TMF"})
check(err is None and CLOSES == [("capital", "TMF")] and ctl._LAST["close"]["code"] == "OK" and ctl._LAST["close"]["root"] == "TMF"
      and route()["on"] is True and not ctl._busy.locked(),
      "5c close: close_symbol run for that one product on the route's broker, result in the status, route untouched, lock released",
      (err, CLOSES, ctl._LAST.get("close")))
ctl._run_close = lambda venue, root: {"code": "QUEUED"}
out, err = send({"op": "close", "root": "MXF"})
check(err == "QUEUED" and ctl._LAST["close"]["code"] == "QUEUED",
      "5c close back within the app's ask timeout while the market is shut: QUEUED to the app at once and in the status (R14)", (err, ctl._LAST.get("close")))
ctl._run_close = lambda venue, root: {"code": "FAILED"}
out, err = send({"op": "close", "root": "MXF"})
check(err == "FAILED" and ctl._LAST["close"] == {"code": "FAILED", "root": "MXF", "at": ctl._LAST["close"]["at"]},
      "5c close that did not get flat: FAILED to the app and in the status", (err, ctl._LAST.get("close")))
# _run_close itself: the exact command (paused flag, one product) and close_symbol's exit codes as words
RUNS = []
import subprocess as _sp
_spr = ctl.subprocess.run
for rc, word in ((0, "OK"), (1, "FAILED"), (2, "REFUSED"), (4, "NO_POSITION"), (5, "RESUMED"), (9, "FAILED")):
    ctl.subprocess.run = lambda cmd, **kw: (RUNS.append(cmd), types.SimpleNamespace(returncode=rc))[1]
    check(_rc0("capital", "TMF") == {"code": word}, f"5c close_symbol exit {rc} → {word}")
ctl.subprocess.run = lambda cmd, **kw: types.SimpleNamespace(returncode=7)
check(_rc0("capital", "TMF") == {"code": "NOT_WRITTEN"}, "5c close_symbol exit 7 (the 0 not written) → NOT_WRITTEN, not FAILED (audit R17)")
ctl.subprocess.run = lambda cmd, **kw: types.SimpleNamespace(returncode=6)
check(_rc0("capital", "TMF") == {"code": "QUEUED"}, "5c close_symbol exit 6 (shut market) → its own code QUEUED, not FAILED (audit R14)")
check(RUNS[0][1:] == [os.path.join("manager", "close_symbol.py"), "--venue", "capital", "--symbol", "TMF", "--side", "long",
                      "--ctpro-paused-close"], f"5c the paused close's command line ({RUNS[0][1:]})")
def _late(cmd, **kw):
    raise _sp.TimeoutExpired(cmd, 1)
ctl.subprocess.run = _late
check(_rc0("capital", "TMF") == {"code": "UNCONFIRMED"}, "5c close_symbol past its timeout: UNCONFIRMED (it may have written the 0), never FAILED")
ctl.subprocess.run, ctl._run_close = _spr, _rc0
out, err = send({"op": "back"})
check(err == "MISMATCH" and route()["on"] is True, "5 back while the book trails the account: MISMATCH, still on", err)
BOOK["TMF"] = 3
# R10: a close-all running → back refused, the route stays on (a switch mid-close would make Blave and CTPro both close)
for k in ("lock", "procs"):
    FLAT[k] = True
    n0 = len(RAN)
    ctl._LAST.pop("back", None)
    out, err = send({"op": "back"})
    check(err == "FLATTEN_BUSY" and route()["on"] is True and len(RAN) == n0 and ctl._LAST.get("back", {}).get("code") == "FLATTEN_BUSY",
          f"5 back while a close-all runs ({k}): FLATTEN_BUSY at once (no lib run), still on, and the status says so (S22)",
          (err, RAN[n0:], ctl._LAST.get("back")))
    FLAT[k] = False
FLAT["lock"] = "boom"
out, err = send({"op": "back"})
check(err == "FLATTEN_BUSY" and route()["on"] is True, "5 back when the flatten probe fails: treated as running, still on", err)
FLAT["lock"] = False
# a close starting while the lib checked: the second look right before the write
_lib0 = ctl._run_lib
ctl._run_lib = lambda op, venue, *said: (FLAT.__setitem__("procs", True), _lib0(op, venue, *said))[1]
out, err = send({"op": "back", "ctpro_off": True})
check(err == "FLATTEN_BUSY" and route()["on"] is True and ctl._LAST["back"]["code"] == "FLATTEN_BUSY",
      "5 a close started during back's lib check: FLATTEN_BUSY before the route write", (err, ctl._LAST.get("back")))
ctl._run_lib, FLAT["procs"] = _lib0, False
# an exit CTPro has not made (the file at 0, the account still at 3): the user says CTPro is off first
_file3 = open(os.path.join(FOLDER, "Blave_TMF.txt")).read()
_state3 = json.load(open(cr.STATE_PATH))
guard.grant_halt_closes("close_symbol")
cr.write_target("capital", "TMF", 0, base=3, source="close_symbol", lots_cap=10)
guard._halt_closes_granted = False
out, err = send({"op": "back"})
check(err == "CONFIRM_OFF" and route()["on"] is True and "off_at" not in route() and ctl._LAST["back"]["exits"] == ["TMF"],
      "5 back, CTPro has not made an exit: CONFIRM_OFF with the product, still on", (err, route(), ctl._LAST["back"]))
check([send({"op": "back", "ctpro_off": x})[1] for x in (False, 1, "true", None)] == ["BAD_ARGS"] * 4
      and send({"op": "start", "ctpro_off": True})[1] == "BAD_ARGS" and route()["on"] is True,
      "5 …the tick is `true` and back's only: any other shape is refused")
t0 = time.time()
out, err = send({"op": "back", "ctpro_off": True})
check(err is None and route()["on"] is False and t0 <= route()["off_at"]["capital"] <= time.time(),
      "5 …ticked: the route off, and when it was switched is on file", (err, route()))
check(not cr.settled_since_back("capital", t0 - 1) and cr.settled_since_back("capital", time.time() + 25),
      "5 …the lib reads that time: a read from before it sizes no direct close")
json.dump({**route(), "on": True, "off_at": {"president": 5.0}}, open(cr.ROUTE_PATH, "w"))   # on again, as before the exit
json.dump(_state3, open(cr.STATE_PATH, "w"))
open(os.path.join(FOLDER, "Blave_TMF.txt"), "w").write(_file3)
out, err = send({"op": "back"})
check(err == "CONFIRM_OFF" and route()["on"] is True and ctl._LAST["back"]["exits"] == [],
      "5 back while only holding: CONFIRM_OFF too, no exit named, still on", (err, ctl._LAST["back"]))
out, err = send({"op": "back", "ctpro_off": True})
check(err is None and route()["on"] is False and not cr.routed("capital"), "5 back: the route off, Blave sends again", (err, route()))
check(set(route()["off_at"]) == {"capital", "president"}, "5 …another broker's switch time stays", route())
check(send({"op": "back"}) == ({"code": "OK", "on": False}, None) and ctl._LAST["back"]["code"] == "OK",
      "5 back again: already off (and the status says so: the app reads its result there)")
check(send({"op": "close", "root": "TMF"})[1] == "NO_ROUTE", "5c close with the route off: NO_ROUTE (the product goes to the broker directly)")
BOOK["TMF"] = 1
ACCOUNT["TMF"] = 1
send({"op": "folder", "venue": "capital", "folder": FOLDER})
out, err = send({"op": "check"})
check(err is None and cr.file_target(open(os.path.join(FOLDER, "Blave_TMF.txt")).read()) == 1
      and cr.check_tamper("capital", act=False) == [],
      "5 set up again on the same folder after the book moved: the old file set aside, the book written (not judged as an entry)",
      (err, ctl._LAST.get("check")))

# ── 6. the CLI line and the status doc ───────────────────────────────────────
ws2 = os.path.join(BASE, "ws2")
os.makedirs(os.path.join(ws2, "lib"))
open(os.path.join(ws2, "lib", "__init__.py"), "w").close()
real_ws, real_run = ctl.WORKSPACE, ctl.__dict__.get("_run_lib")
ctl.WORKSPACE = ws2
import importlib  # noqa: E402
importlib.reload(ctl)   # the real _run_lib
ctl.WORKSPACE = ws2
ENVS = []
ctl._cl = lambda: types.SimpleNamespace(_workspace_python=lambda: sys.executable, _child_kw=lambda **kw: kw,
                                        _local_child_env=lambda: ENVS.append(1) or dict(os.environ, BLAVE_CLEAN="1"))


def fake_cli(body):
    open(os.path.join(ws2, "lib", "ctpro_route.py"), "w").write(body)


fake_cli('import json, sys\nprint(json.dumps({"code": "OK" if sys.argv[1:] == ["back", "capital", "ctpro-off"] else "FAILED"}))\n')
check(ctl._run_lib("back", "capital", "ctpro-off")["code"] == "OK" and ctl._run_lib("back", "capital")["code"] == "FAILED",
      "6 the user's tick reaches the CLI as its third word, and only then")
fake_cli('import json\nprint("noise")\nprint(json.dumps({"code": "OK", "rows": [{"root": "TMF", "book": 1, "held": 1, '
         '"folder": "C:/x"}, {"root": "ETH", "book": 1, "held": 1}], "files": ["Blave_TMF", "../evil"], "exits": ["TMF", "C:/x"], "prods": ["MXF", "C:/x"], "error": "C:/Users/me"}))\n')
got = ctl._run_lib("check", "capital")
check(got == {"code": "OK", "rows": [{"root": "TMF", "book": 1, "held": 1}], "files": ["Blave_TMF"], "moved": [], "stuck": [],
              "exits": ["TMF"], "prods": ["MXF"]},
      "6 the CLI's last line: codes, known roots and file names only (no path, no error text)", got)
check(ENVS, "6 the lib child runs with the daemon's clean child env (command_listener._local_child_env)")
fake_cli('import json, os\nprint(json.dumps({"code": "OK" if os.environ.get("BLAVE_CLEAN") == "1" else "FAILED", '
         '"moved": ["Blave_XYZ.txt", "../../etc/passwd", "Blave_TMF.txt", "Blave_TXF - \u8907\u88fd.txt", "Blave_TXF (1).txt", '
         '"Blave_a/b.txt", "Blave_\\u0007.txt", "Blave_\\u202eTXF.txt", "Blave_\\u2066x.txt"]}))\n')
got = ctl._run_lib("check", "capital")
check(got["code"] == "OK" and got["moved"] == ["Blave_XYZ.txt", "Blave_TMF.txt", "Blave_TXF - 複製.txt", "Blave_TXF (1).txt"],
      "6 …the env reaches the child; set-aside names: Blave_*.txt incl. Explorer's copies, no path, control or direction characters (R5, S17)", got)
fake_cli('print("{\\"code\\": \\"WHATEVER\\"}")\n')
check(ctl._run_lib("check", "capital")["code"] == "FAILED", "6 an unknown code: FAILED")
os.remove(os.path.join(ws2, "lib", "ctpro_route.py"))
check(ctl._run_lib("check", "capital")["code"] == "LIB_OUTDATED", "6 a workspace without the CLI: LIB_OUTDATED")
ctl.WORKSPACE = real_ws
ctl.IS_WINDOWS = False
ctl._cl = lambda: types.SimpleNamespace(reconciler_absent=lambda: True)
check(ctl.local_info()["can_route"] is False, "6 can_route off Windows: false, the supervisor not asked (S15)")
ctl.IS_WINDOWS = True
info = ctl.local_info()
check(info["route"] == {"venue": "capital", "on": False, "folder": FOLDER} and "TMF" in info["written"] and info["can_route"] is True,
      "6 local_info: the route, Blave's written targets, and can_route = this daemon's own gate (the app reads it, R2)", info)
ctl._cl = lambda: types.SimpleNamespace(reconciler_absent=lambda: False)
halt_file = os.path.join(ctl.WORKSPACE, "state", "HALT")
had_halt = os.path.exists(halt_file)
if had_halt:
    os.remove(halt_file)
check(ctl.read_route() and ctl.local_info()["can_route"] is False,
      "6 a route, no HALT, a reconciler not certainly absent: can_route false (P1)")
open(halt_file, "w").write("{}")
check(ctl.local_info()["can_route"] is True, "6 …with HALT: true")
if not had_halt:
    os.remove(halt_file)
ctl.IS_WINDOWS = False
lds = open(os.path.join(ROOT, "runtime", "local_daemon.py"), encoding="utf-8").read()
check('doc["ctpro_local"] = self.ctpl.local_info()' in lds, "6 the status doc carries ctpro_local")
src = open(os.path.join(ROOT, "runtime", "ctpro_local.py"), encoding="utf-8").read()
check(not re.search(r"^\s*(from lib|import lib)", src, re.M), "6 runtime/ctpro_local imports nothing from lib/")

shutil.rmtree(BASE, ignore_errors=True)
print(f"\ncheck_ctpro_local: {red} FAILED" if red else "\ncheck_ctpro_local: all ok")
sys.exit(1 if red else 0)
