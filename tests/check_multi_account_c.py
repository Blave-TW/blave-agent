"""Multi-account batch C (spec multi-account-per-host v3 §16 C), the parts outside runtime/command_listener.py:
the runtime's view of several exchange accounts. No network, no real order.

Workspace: `binance` (legacy), `binance__a2`, `okx__a3` in .env, unless a part says otherwise.
  A  an account process skips the old-row venue claim (claim_unvenued_rows): it sees its own keys only and
     would take every row for itself (B audit P3); a process for no account still claims
  B  account_reader: each added account read with its own keys under the standard names, written under
     `venues` by account id (api batch E's contract); a one-account machine's account.json is unchanged
  C  portfolio_reporter: the runtime caps (written only on a Linux cloud machine whose command layer takes
     accounts; reported only when they name this runtime and the lib declares accounts); `trade_accounts`
     (name, kind, each account's pause with `freeze`, heartbeat, equity, positions, identity_hash — never the
     uid); `funded`; the top-level `halt` stays the machine's only; the merged close-all record kept small
     (each account's summary, not its whole record)
  D  agent_turn: an account's own pause is told to the agent
  E  lib.venue.bind on a machine with several accounts: only the original account's key, nothing else written
  F  strategy_transfer carries `allocations` with the strategy
  G  hang_watch per account: each account's progress stamp, kill record and streak
  H  healthcheck: each added account's reconciler heartbeat; its own pause is paused, not lost
  I  machine events from an account process carry `venue` = the exchange and `account` = the account id
  J  state/accounts_runtime_missing ({reason, accounts}) goes out once as the accounts_runtime_missing event
  K  order_errors.json rows from an account process carry `account` (`exchange` stays the exchange)
  L  each account process ends only its own 全部平倉 in-flight rows, and counts only its own fills

Run: cd blave-agent && .venv/bin/python tests/check_multi_account_c.py
"""
import hashlib
import json
import os
import shutil
import socket
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="multi-acct-c-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "strategies"):
    os.makedirs(os.path.join(WS, d))
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS,
                   "BLAVE_AGENT_HOME": BASE, "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL", "BLAVE_TURN_PID", "BLAVE_TURN_INTERRUPT_FILE"):
    os.environ.pop(k, None)
sys.path.insert(0, WS)
sys.path.insert(1, os.path.join(ROOT, "runtime"))
sys.path.append(ROOT)
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

from lib import accounts, guard, portfolio  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        f.write(text if isinstance(text, str) else json.dumps(text))


def read(path):
    with open(path) as f:
        return json.load(f)


def rm(*paths):
    for p in paths:
        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.exists(p):
            os.remove(p)


class Acct:
    def __init__(self, acct):
        self.acct = acct

    def __enter__(self):
        if self.acct:
            os.environ["BLAVE_ACCOUNT"] = self.acct

    def __exit__(self, *e):
        os.environ.pop("BLAVE_ACCOUNT", None)


THREE = ("BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\nBINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\n"
         "OKX__A3_API_KEY=A3KEY\nOKX__A3_SECRET_KEY=A3S\nOKX__A3_PASSPHRASE=A3P\n")
write(".env", THREE)


# ── A  claim_unvenued_rows ─────────────────────────────────────────────────────────────────────────
def seed_with_old_row():
    write(portfolio._LEDGER_SEED_PATH, {"seeded_at": "", "symbols": {
        "BTCUSDT": {"size": 100.0, "qty": 0.001, "ts": "2026-12-01T00:00:00+00:00"}}})


seed_with_old_row()
with Acct("binance__a2"):
    portfolio.claim_unvenued_rows()
check(list(read(portfolio._LEDGER_SEED_PATH)["symbols"]) == ["BTCUSDT"],
      "A an account process leaves an old row without a venue alone", read(portfolio._LEDGER_SEED_PATH))
with Acct("binance"):
    portfolio.claim_unvenued_rows()
check(list(read(portfolio._LEDGER_SEED_PATH)["symbols"]) == ["BTCUSDT"],
      "A …the original account's process too")
write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n")
portfolio.claim_unvenued_rows("binance")
check(list(read(portfolio._LEDGER_SEED_PATH)["symbols"]) == ["binance|BTCUSDT"],
      "A a process for no account still claims it (one account: that venue)", read(portfolio._LEDGER_SEED_PATH))
write(".env", THREE)
rm(portfolio._LEDGER_SEED_PATH)


# ── B  account_reader ──────────────────────────────────────────────────────────────────────────────
import time as _t  # noqa: E402
import types as _types  # noqa: E402

import account_reader as ar  # noqa: E402

READS = []


def fake_account_lib(vid):
    """A stand-in lib/account_<vid>.py: records the env it is read with; one deposit per key (txid = the key)."""
    m = _types.ModuleType(f"lib.account_{vid}")

    def get_equity(env):
        READS.append({"vid": vid, "api": env.get(f"{vid.upper()}_API_KEY"),
                      "scoped_names": sorted(k for k in env if "__A" in k.upper()),
                      "demo": env.get(f"{vid.upper()}_DEMO")})
        return {"equity": 100.0, "currency": "USDT"}

    m.get_equity = get_equity
    m.get_positions = lambda env: []
    m.get_flows = lambda env, since: [{"txid": env.get(f"{vid.upper()}_API_KEY"), "ts": int(_t.time()) - 60,
                                       "direction": "in", "currency": "USDT", "amount": 1.0}]
    return m


_real_libs = {n: sys.modules.get(n) for n in ("lib.account_binance", "lib.account_okx")}
sys.modules["lib.account_binance"], sys.modules["lib.account_okx"] = fake_account_lib("binance"), fake_account_lib("okx")
ar._kick_portfolio_reporter = lambda: None
ar.ACCOUNTS_READ = True   # what the command layer's ACCOUNTS_CAPS will turn on (tests/check_account_reader_gate.py: off now)
ar.secret_imports.install = lambda ws: None
for f in ("account_binance.py", "account_okx.py"):
    check(os.path.isfile(os.path.join(WS, "lib", f)), f"B lib/{f} is there for the reader to pick")
rm("manager/flow_state.json")
ar.main()
doc = read("manager/account.json")
check(set(doc["venues"]) == {"binance", "binance__a2", "okx__a3"} and "trade_accounts" not in doc,
      "B every account under `venues` by its id (the original one's id is its venue)", doc)
by_api = {r["api"]: r for r in READS}
a2, a3 = by_api.get("A2KEY"), by_api.get("A3KEY")
check(a2 and a2["vid"] == "binance" and a2["scoped_names"] == [] and a2["demo"] == "false",
      "B A2 is read with A2's key under the standard name, no other account's row, DEMO written out", a2)
check(a3 and a3["vid"] == "okx" and a3["scoped_names"] == [], "B okx__a3 read with its own key", a3)
check("LEGACYKEY" in by_api and len(READS) == 3, "B the original account read with its own key", READS)
ar.main()   # twice: a cursor dropped on the first write would be gone now
fs = read("manager/flow_state.json")
check(set(fs) == {"binance", "binance__a2", "okx__a3"}
      and {k: [f["txid"] for f in v["flows"]] for k, v in fs.items()}
      == {"binance": ["LEGACYKEY"], "binance__a2": ["A2KEY"], "okx__a3": ["A3KEY"]},
      "B each account's deposit cursor and window by its own id, kept across runs", fs)

# one budget for the whole run (the unit kills it unwritten at 120 s): a read with no time left is a timeout
clock, given = [0.0], []
_real_timed = ar._read_venue_timed


def slow_read(vid, env, seconds=60, flow_state=None, key=None):
    given.append(seconds)
    clock[0] += seconds   # each venue hangs to its limit
    return ar._timeout_entry(ar._VenueTimeout(f"account_{vid} exceeded {seconds}s"))


ar._read_venue_timed, ar.time = slow_read, _types.SimpleNamespace(monotonic=lambda: clock[0], time=_t.time)
_real_platform, sys.platform = sys.platform, "linux"   # the shared budget is the Linux cloud's only
try:
    ar.main()
finally:
    ar._read_venue_timed, ar.time, sys.platform = _real_timed, _t, _real_platform
doc = read("manager/account.json")
check(given == [60, 30] and set(doc["venues"]) == {"binance", "binance__a2", "okx__a3"}
      and doc["venues"]["okx__a3"]["error"]["stage"] == "timeout",
      "B three hanging accounts: 60 s, then the 30 s left, the third recorded as a timeout — and the file written",
      (given, doc["venues"].get("okx__a3")))

# lib/accounts failing (not only missing): the original account is still read and written
_real_env_accounts = accounts.env_accounts
accounts.env_accounts = lambda raw: (_ for _ in ()).throw(RuntimeError("renamed"))
READS.clear()
try:
    ar.main()
finally:
    accounts.env_accounts = _real_env_accounts
doc = read("manager/account.json")
check(set(doc["venues"]) == {"binance", "binance__a2", "okx__a3"} and len(READS) == 1
      and doc["venues"]["binance"]["ok"] is True
      and all(doc["venues"][a]["error"]["stage"] == "accounts_lib" and doc["venues"][a]["ok"] is False
              for a in ("binance__a2", "okx__a3"))
      and set(read("manager/flow_state.json")) == {"binance", "binance__a2", "okx__a3"},
      "B lib/accounts raising: the original account read, the added ones kept as not read (no false unbind), "
      "their cursors kept", doc)
import contextlib as _ctx  # noqa: E402
import io as _io  # noqa: E402

import lib as _lib_pkg  # noqa: E402

_saved_mod, _err_buf = sys.modules.get("lib.accounts"), _io.StringIO()
sys.modules["lib.accounts"] = None   # a lib from before accounts: the import fails
del _lib_pkg.accounts
try:
    with _ctx.redirect_stderr(_err_buf):
        _got = ar._scoped_accounts({"BINANCE__A2_API_KEY": "A2KEY"})
finally:
    sys.modules["lib.accounts"] = _lib_pkg.accounts = _saved_mod
check(_got == [] and "lib/accounts failed" not in _err_buf.getvalue(),
      "B no lib/accounts.py yet: no added account, and nothing logged each minute", _err_buf.getvalue())

write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n")
READS.clear()
ar.main()
doc = read("manager/account.json")
check("trade_accounts" not in doc and set(doc["venues"]) == {"binance"} and len(READS) == 1,
      "B one account: account.json as before (no trade_accounts), one read", doc)
write(".env", THREE)
ar.main()   # three accounts' reads again, for C
for _n, _m in _real_libs.items():
    if _m is None:
        sys.modules.pop(_n, None)
    else:
        sys.modules[_n] = _m

# ── C  portfolio_reporter ──────────────────────────────────────────────────────────────────────────
import portfolio_reporter as pr  # noqa: E402

rm(pr.RUNTIME_CAPS_PATH)
real_platform = sys.platform
try:
    sys.platform = "darwin"
    check(pr.write_runtime_caps(1) is False and not os.path.exists(pr.RUNTIME_CAPS_PATH),
          "C caps: not written on a Mac")
    sys.platform = "linux"
    os.environ["BLAVE_AGENT_LOCAL"] = "1"
    check(pr.write_runtime_caps(1) is False and not os.path.exists(pr.RUNTIME_CAPS_PATH),
          "C caps: not written on the desktop app (BLAVE_AGENT_LOCAL)")
    os.environ.pop("BLAVE_AGENT_LOCAL")
    check(pr.write_runtime_caps(0) is False and not os.path.exists(pr.RUNTIME_CAPS_PATH),
          "C caps: not written while the command layer takes no account command")
    check(pr.write_runtime_caps(1) and read(pr.RUNTIME_CAPS_PATH) == {"accounts": 1, "runtime": pr.RUNTIME_VERSION},
          "C caps: Linux cloud, command layer ready → {accounts: 1, runtime: <this version>}")
    check(pr.runtime_caps() == {"accounts": 1, "start_one": 1}, "C caps reported when they name this runtime and the lib declares accounts")
    write(pr.RUNTIME_CAPS_PATH, {"accounts": 1, "runtime": "0.0.1"})
    check(pr.runtime_caps() is None, "C caps naming another runtime (rolled back) are not reported")
    pr.write_runtime_caps(1)
    real_ver = pr._ws_lib_accounts_version
    pr._ws_lib_accounts_version = lambda: 0
    check(pr.runtime_caps() is None, "C caps not reported when the workspace lib does not declare accounts")
    pr._ws_lib_accounts_version = real_ver
    check(real_ver() == accounts.ACCOUNTS_VERSION, "C the lib probe reads lib/accounts.ACCOUNTS_VERSION")
    sys.platform = "darwin"
    check(pr.runtime_caps() is None, "C caps never reported off Linux")
finally:
    sys.platform = real_platform

import ast  # noqa: E402

_wb = ast.parse(open(os.path.join(ROOT, "runtime", "web_bridge.py"), encoding="utf-8").read())
_main = next(n for n in _wb.body if isinstance(n, ast.FunctionDef) and n.name == "main")
_calls = [ast.unparse(n) for n in ast.walk(_main) if isinstance(n, ast.Call)
          and ast.unparse(n.func) == "portfolio_reporter.write_runtime_caps"]
check(_calls == ["portfolio_reporter.write_runtime_caps(getattr(command_listener, 'ACCOUNTS_CAPS', 0))"],
      "C the web bridge writes the caps at start, at the command layer's own accounts level", _calls)

UID = "123456789"
write("manager/accounts.json", {"v": 1, "next_seq": 4, "accounts": {
    "binance": {"venue": "binance", "name": "主帳", "kind": "normal", "paths": "legacy", "created_at": "x"},
    "binance__a2": {"venue": "binance", "name": "帶單 A", "kind": "lead", "paths": "scoped", "created_at": "x"}}})
write("manager/ledger_seed.json", {"seeded_at": "", "symbols": {}, "venue_account": {"binance__a2": {"id": UID}}})
write("state/accounts/binance__a2/HALT", {"ts": "t", "reason": "key rejected", "source": "reconciler"})
write("state/accounts/okx__a3/heartbeat/reconciler", "")
rows = {r["id"]: r for r in pr.trade_accounts(pr.venues()) or []}
check(set(rows) == {"binance", "binance__a2", "okx__a3"}, "C trade_accounts: every account, listed or keyed", rows)
a2 = rows.get("binance__a2", {})
check(a2.get("name") == "帶單 A" and a2.get("kind") == "lead" and a2.get("venue") == "binance"
      and a2.get("bound") is True, "C A2's name, kind, venue and bound", a2)
check(a2.get("halt", {}).get("halted") is True and a2["halt"].get("reason") == "key rejected"
      and a2["halt"].get("source") == "reconciler" and a2["halt"].get("at") == "t"
      and not rows["binance"]["halt"]["halted"] and not rows["okx__a3"]["halt"]["halted"]
      and all(isinstance(r["halt"].get("freeze"), bool) for r in rows.values()),
      "C each account's own pause (halted, at, reason, source, freeze): A2's only", {k: r["halt"] for k, r in rows.items()})
_acct_path = os.path.join("manager", "account.json")
_acct_was = open(_acct_path).read() if os.path.exists(_acct_path) else None
write("manager/account.json", {"read_at": 5, "venues": {"binance__a2": {"ok": False, "equity": None, "positions": None, "error": None,
                                                                       "waiting": "closed", "retry_at": 1794184200.0, "ever_ok": False}}})
_a = next(r for r in pr.trade_accounts(pr.venues()) if r["id"] == "binance__a2")["account"]
check((_a["waiting"], _a["retry_at"], _a["ever_ok"], _a["ok"], _a["positions"]) == ("closed", 1794184200.0, False, False, None),
      "C an account's read carries why it is not there yet (waiting, retry_at) and ever_ok; positions stay None", _a)
os.remove(_acct_path) if _acct_was is None else open(_acct_path, "w").write(_acct_was)
_rep = pr.build_report()
check(_rep["halt"]["halted"] is False and "account" not in _rep["halt"]
      and next(r for r in _rep["trade_accounts"] if r["id"] == "binance__a2")["halt"]["halted"] is True,
      "C top-level `halt` stays the machine's: A2's own pause is not mirrored into it", _rep["halt"])
check(rows["okx__a3"]["alive"] is True and rows["binance__a2"]["alive"] is False,
      "C each account's own heartbeat (state/accounts/<id>/heartbeat)")
import hmac as _hmac  # noqa: E402
import stat as _stat  # noqa: E402

_key = bytes.fromhex(open(pr.IDENTITY_KEY_PATH).read().strip())
check(a2.get("identity_hash") == _hmac.new(_key, UID.encode(), hashlib.sha256).hexdigest()[:12]
      and a2["identity_hash"] != hashlib.sha256(UID.encode()).hexdigest()[:12]
      and UID not in json.dumps(pr.trade_accounts(pr.venues()), ensure_ascii=False),
      "C identity_hash = HMAC-SHA256 prefix under this machine's key, not a bare hash; the uid never in the report",
      a2.get("identity_hash"))
_near = range(int(UID) - 50000, int(UID) + 50000)   # every uid around the real one, the real one included
check(not any(hashlib.sha256(str(u).encode()).hexdigest()[:12] == a2["identity_hash"] for u in _near),
      "C the hash alone gives the uid away to no one trying uids (100 000 around the real one, real one included)")
check(_stat.S_IMODE(os.stat(pr.IDENTITY_KEY_PATH).st_mode) == 0o600 and len(_key) == 32
      and [f for f in os.listdir("state") if "identity_key" in f] == ["identity_key"],
      "C the key: 32 random bytes in state/identity_key, mode 600, no temp file left")
_h1 = pr.trade_accounts(pr.venues())[1]["identity_hash"]
_mtime = os.stat(pr.IDENTITY_KEY_PATH).st_mtime_ns
_h2 = pr.trade_accounts(pr.venues())[1]["identity_hash"]
check(_h1 == _h2 == a2["identity_hash"] and os.stat(pr.IDENTITY_KEY_PATH).st_mtime_ns == _mtime,
      "C stable across runs: the same hash, the key file untouched")
_real_rb = pr.atomic_file.read_bytes
pr.atomic_file.read_bytes = lambda path: (_ for _ in ()).throw(PermissionError("held by a scanner")) \
    if path == pr.IDENTITY_KEY_PATH else _real_rb(path)
try:
    _h3 = pr.trade_accounts(pr.venues())[1]["identity_hash"]
finally:
    pr.atomic_file.read_bytes = _real_rb
check(_h3 is None and open(pr.IDENTITY_KEY_PATH).read().strip() == _key.hex(),
      "C a key there but unreadable right now: no hash this time, the key is not replaced (no curve restart)")
_good = open(pr.IDENTITY_KEY_PATH).read()
write(pr.IDENTITY_KEY_PATH, "not hex")
_h4 = pr.trade_accounts(pr.venues())[1]["identity_hash"]
check(_h4 is None and open(pr.IDENTITY_KEY_PATH).read() == "not hex", "C a malformed key: no hash, never replaced")
write(pr.IDENTITY_KEY_PATH, _good)
os.chmod(pr.IDENTITY_KEY_PATH, 0o600)
rm(pr.IDENTITY_KEY_PATH)
_h5 = pr.trade_accounts(pr.venues())[1]["identity_hash"]
check(_h5 and _h5 != a2["identity_hash"] and os.path.exists(pr.IDENTITY_KEY_PATH),
      "C only a missing key makes a new one (and so a new hash)")
write(pr.IDENTITY_KEY_PATH, _good)
os.chmod(pr.IDENTITY_KEY_PATH, 0o600)

# making the key fails (C recheck P2-S1): no hash, nothing rebuilt — and the report still goes out
rm(pr.IDENTITY_KEY_PATH)
os.symlink(os.path.join(BASE, "nowhere", "key"), pr.IDENTITY_KEY_PATH)   # dangling
_r = pr.build_report()
_a2 = next(r for r in _r["trade_accounts"] if r["id"] == "binance__a2")
check(_a2["identity_hash"] is None and os.path.islink(pr.IDENTITY_KEY_PATH),
      "C a dangling link where the key goes: the report still builds, no hash, the link left alone (no recursion)")
try:
    _direct = pr.identity_key()
except RecursionError as e:
    _direct = e
check(_direct is None, "C …identity_key() itself reads once more after making it, then gives up (no recursion)", _direct)
os.remove(pr.IDENTITY_KEY_PATH)
_real_link = pr.os.link
pr.os.link = lambda a, b: (_ for _ in ()).throw(PermissionError("read-only state/"))
try:
    _r = pr.build_report()
finally:
    pr.os.link = _real_link
_a2 = next(r for r in _r["trade_accounts"] if r["id"] == "binance__a2")
check(_a2["identity_hash"] is None and not os.path.exists(pr.IDENTITY_KEY_PATH)
      and not [f for f in os.listdir("state") if "identity_key" in f],
      "C the key cannot be made (read-only state/, full disk, no hard links): the report still builds, no hash, "
      "no temp file left")

# two reporters making it at once (C recheck P3-A): the one that comes second keeps the first one's key
write(pr.IDENTITY_KEY_PATH, _good)
os.chmod(pr.IDENTITY_KEY_PATH, 0o600)
_calls = [0]
_real_rb2 = pr.atomic_file.read_bytes


def _first_missing(path):
    if path == pr.IDENTITY_KEY_PATH and not _calls[0]:
        _calls[0] += 1
        raise FileNotFoundError(path)   # it read before the other reporter's key landed
    return _real_rb2(path)


pr.atomic_file.read_bytes = _first_missing
try:
    _k = pr.identity_key()
finally:
    pr.atomic_file.read_bytes = _real_rb2
check(_k == bytes.fromhex(_good.strip()) and open(pr.IDENTITY_KEY_PATH).read() == _good,
      "C a key made by another reporter in between is kept, never replaced (same hashes from both)")
check(rows["okx__a3"]["name"] == "OKX" and rows["binance__a2"]["account"]["equity"] == 100.0
      and rows["binance"]["account"]["equity"] == 100.0, "C unlisted account: the exchange's name; each read joined",
      rows["okx__a3"])
write("state/accounts/binance__a2/venue_account.json", {"venue": "binance", "account_id": "x", "pending": True})
check(pr.trade_accounts(pr.venues())[1]["account_guard"]["pending"] is True
      and (pr.account_guard() or {}).get("pending") is not True,
      "C each account's guard from its own venue_account.json; the top-level one stays the original account's")
write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n")
rm("manager/accounts.json", pr.IDENTITY_KEY_PATH)
_cfg_saved = open("manager/portfolio_config.json").read() if os.path.exists("manager/portfolio_config.json") else None
rm("manager/portfolio_config.json", "manager/amounts.ui.json")
_one = pr.build_report()
check(pr.trade_accounts(pr.venues()) is None and "trade_accounts" not in _one
      and not os.path.exists(pr.IDENTITY_KEY_PATH),
      "C one account: no trade_accounts, and no identity key is made (a seed with a uid notwithstanding)")
if _cfg_saved is not None:
    write("manager/portfolio_config.json", _cfg_saved)
write(".env", THREE)

write("manager/portfolio_config.json", {"amounts": {"btc": 300, "eth": 0, "sol": 0},
                                        "exchanges": {"btc": "binance", "eth": "binance", "sol": "binance"},
                                        "allocations": {"btc": {"binance": 300}, "eth": {"binance__a2": 800}}})
check(pr.funded(read("manager/portfolio_config.json")) == ["btc", "eth"],
      "C funded: a strategy only A2 funds counts (amounts says 0 for it); one funded nowhere does not")
write("manager/amounts.ui.json", {"amounts": {"btc": 0, "eth": 0}, "exchanges": {"btc": "binance", "eth": "binance"},
                                  "allocations": {"eth": {"okx__a3": 50}}})
check(pr.funded(read("manager/portfolio_config.json")) == ["eth"], "C funded: the UI mirror wins over the config")
write("manager/amounts.ui.json", {"amounts": {"btc": 0}, "allocations": {"btc": {"okx__a3": 50}}})
check(pr.funded(read("manager/portfolio_config.json")) == ["btc", "eth"],
      "C funded: a mirror the lib would not take (no exchanges) is not used either")
rm("manager/amounts.ui.json")
check(pr.funded({"amounts": {"btc": 300}}) is None, "C funded: absent without allocations (amounts > 0 says it)")

# the merged close-all record stays small: each account's summary, not its whole record (C brief item 4)
sys.path.insert(0, os.path.join(WS, "manager"))
os.symlink(os.path.join(ROOT, "manager", "flatten.py"), os.path.join(WS, "manager", "flatten.py"))
import flatten  # noqa: E402

big = {"ok": False, "done_at": 2e9, "venues": ["binance"], "closed": ["BTCUSDT"], "unconfirmed": [],
       "unclosed": [{"key": f"K{i}USDT", "venue": "x", "why": "error", "msg": "m" * 300, "reply": "r" * 300}
                    for i in range(60)]}
for a in ("binance", "binance__a2", "okx__a3"):
    write(flatten._account_last_path(a), big)
rec = flatten._merged_outcome(["binance", "binance__a2", "okx__a3"], {}, 1e9, True)
summ = rec["accounts"]["binance__a2"]
check(summ == {"ok": False, "done_at": 2e9, "closed": ["BTCUSDT"], "unclosed": [f"K{i}USDT" for i in range(60)],
               "unconfirmed": []}, "C merged close-all: each account's summary by key (what it closed and left)", summ)
check(len(json.dumps(rec["accounts"])) < 8 * 1024,
      "C …so the accounts part no longer grows with each account's messages", len(json.dumps(rec["accounts"])))
kept = {"key": "BTCUSDT", "venue": "binance__a2", "side": "long", "qty": 1.0}
write(flatten._account_last_path("binance__a2"), {**big, "left": [kept]})
rec = flatten._merged_outcome(["binance", "binance__a2"], {}, 1e9, True)
check(rec.get("left") == [kept] and rec["accounts"]["binance__a2"].get("left") == [kept] and "left" not in rec["accounts"]["binance"],
      "C …what an account still holds after its close is in both", rec.get("left"))
five = ["binance", "binance__a2", "okx__a3", "binance__a4", "okx__a5"]
for a in five:
    write(flatten._account_last_path(a), big)
rec = flatten._merged_outcome(five, {}, 1e9, True)
check(len(json.dumps(rec, ensure_ascii=False).encode()) < 64 * 1024 and rec.get("unclosed_more") == 300 - 150
      and all(len(u["msg"]) <= 100 and len(u["reply"]) <= 100 for u in rec["unclosed"]),
      "C the whole merged record stays under the reporter's 64 KB: rows and texts capped, the rest counted",
      (len(json.dumps(rec)), rec.get("unclosed_more")))
# the cap is on bytes as written (utf-8): Chinese broker replies are 3 bytes a character (C recheck P3-C)
cjk = dict(big, unclosed=[{"key": f"K{i}", "venue": "x", "why": "error", "msg": "委託失敗" * 75,
                           "reply": "保證金不足" * 60} for i in range(60)])
for a in five:
    write(flatten._account_last_path(a), cjk)
rec = flatten._merged_outcome(five, {}, 1e9, True)
check(len(json.dumps(rec, ensure_ascii=False).encode()) < 64 * 1024
      and all(len(u["msg"].encode()) <= 100 for u in rec["unclosed"]),
      "C …with Chinese messages too: capped by bytes, the whole record under 64 KB",
      len(json.dumps(rec, ensure_ascii=False).encode()))
# an account that did not finish is never the row the cap drops (C recheck P3-C2)
for a in five[:4]:
    write(flatten._account_last_path(a), big)
rm(flatten._account_last_path(five[4]))
rec = flatten._merged_outcome(five, {five[4]: (1, "exit 1")}, 1e9, True)
check(rec["unclosed"][0]["why"] == "not_run" and rec["unclosed"][0]["venue"] == five[4] and rec["unclosed_more"] > 0,
      "C …the not_run row of an account that did not finish comes first, kept when rows are cut", rec["unclosed"][:1])
_real_cc = pr._capital_closable
pr._capital_closable = lambda: False
check(os.path.isfile("manager/flatten.py") and pr.can_flatten({"capital__a2": {"account": True, "order": True}}) is False,
      "C can_flatten looks a venue trait up by the account's venue (venue_of), not by its id")
pr._capital_closable = _real_cc


# ── D  agent_turn: each account's pause told to the agent ──────────────────────────────────────────
import types  # noqa: E402
sys.modules.setdefault("claude_agent_sdk", types.ModuleType("claude_agent_sdk"))
import agent_turn  # noqa: E402

for d in ("state/accounts", "state/heartbeat", "manager/accounts.json", "state/HALT"):
    rm(d)
write("state/heartbeat/reconciler", "")
single = agent_turn._order_state(WS, ["btc"])
check(single == "執行中", "D one account, running: as before", single)
write("manager/accounts.json", {"v": 1, "next_seq": 4, "accounts": {
    "binance": {"venue": "binance", "name": "主帳", "kind": "normal", "paths": "legacy", "created_at": "x"},
    "binance__a2": {"venue": "binance", "name": "帶單 A", "kind": "lead", "paths": "scoped", "created_at": "x"}}})
write("state/accounts/binance__a2/HALT", {"reason": "key rejected"})
line = agent_turn._order_state(WS, ["btc"])
check(line.startswith("執行中") and "帶單 A(binance__a2)" in line and "主帳" not in line,
      "D A2 paused, the original account running: 執行中 plus A2 named as paused", line)
write("state/accounts/binance/HALT", {"reason": "user"})
line = agent_turn._order_state(WS, ["btc"])
check(line.startswith("每個交易所帳戶都已暫停") and "主帳(binance)" in line
      and line.endswith("要恢復由用戶按「啟動下單」或帳戶表那一列的「啟動下單」)"),
      "D every account paused: told as paused, not 執行中", line)
rm("state/accounts/binance/HALT", "state/heartbeat/reconciler")
write("state/accounts/binance__a2/heartbeat/reconciler", "")
rm("state/accounts/binance__a2/HALT")
line = agent_turn._order_state(WS, ["btc"])
check(line == "執行中;這幾個帳戶的自動下單沒在跑:主帳(binance)",
      "D an added account beating counts as running, and the original one not beating (not paused) is named", line)
write("state/heartbeat/reconciler", "")
line = agent_turn._order_state(WS, ["btc"])
check(line == "執行中", "D …both beating: 執行中, nothing named", line)
rm("state/heartbeat")
write("manager/accounts.json", {"v": 1, "next_seq": 3, "accounts": {
    "binance__a2": {"venue": "binance", "name": "A」;下單狀態:x", "kind": "lead", "paths": "scoped", "created_at": "x"}}})
write("state/accounts/binance__a2/HALT", {})
line = agent_turn._order_state(WS, ["btc"])
check("下單狀態:x" not in line and "binance__a2" in line, "D a name that would forge a fact falls back to the id", line)
for d in ("state/accounts", "state/heartbeat", "manager/accounts.json"):
    rm(d)


# ── E  lib.venue.bind on a machine with several accounts ───────────────────────────────────────────
from lib import venue  # noqa: E402

CALLS = []


class FakeListener:
    WORKSPACE = WS

    def __init__(self, caps):
        if caps:
            self.ACCOUNTS_CAPS = caps

    @staticmethod
    def _in_workspace(fn, args):
        return fn(args)

    @staticmethod
    def _cmd_credentials(args):
        CALLS.append(args)

    @staticmethod
    def _venue_cred_ids(lines):
        return {l.split("=", 1)[0].rsplit("_API_KEY", 1)[0] for l in lines if "_API_KEY=" in l}


BIN = {"BINANCE_API_KEY": "NEWKEY", "BINANCE_SECRET_KEY": "NEWSECRET"}
OKX = {"OKX_API_KEY": "K", "OKX_SECRET_KEY": "S", "OKX_PASSPHRASE": "P"}


def try_bind(vid, env, caps):
    venue._runtime_listener = lambda: FakeListener(caps)
    CALLS.clear()
    try:
        venue.bind(vid, env)
        return None
    except ValueError as e:
        return str(e)


write(".env", THREE)
before = open(".env").read()
err = try_bind("okx", OKX, 1)
check(err == venue.MANY_ACCOUNTS_REFUSAL and not CALLS and open(".env").read() == before,
      "E another exchange from chat on a machine with several accounts: refused, nothing written", err)
err = try_bind("binance", BIN, 0)
check(err == venue.OLD_RUNTIME_REFUSAL and not CALLS,
      "E the original account's key while the runtime takes no account: refused (its bind evicts the others)", err)
err = try_bind("binance", BIN, 1)
check(err is None and CALLS == [{"env": BIN, "account": "binance"}],
      "E the original account's key with a runtime that takes accounts: sent with account=<its id>", (err, CALLS))
write(".env", "BINANCE__A2_API_KEY=A2KEY\nBINANCE__A2_SECRET_KEY=A2S\nOKX__A3_API_KEY=A3KEY\nOKX__A3_SECRET_KEY=A3S\n"
      "OKX__A3_PASSPHRASE=A3P\n")
err = try_bind("binance", BIN, 1)
check(err == venue.MANY_ACCOUNTS_REFUSAL and not CALLS,
      "E no original account left (deleted): every chat bind refused", err)
rm("manager/portfolio_config.json")   # `allocations` alone makes a machine one with several accounts
write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n")
err = try_bind("okx", OKX, 0)
check(err is None and CALLS == [{"env": OKX}], "E one account: as before, no account sent", (err, CALLS))
write(".env", THREE)


# ── F  strategy_transfer: a name only `allocations` keys is taken ─────────────────────────────────
import strategy_transfer  # noqa: E402

strategy_transfer._crontab_lines = lambda: []
write("manager/portfolio_config.json", {"amounts": {}, "exchanges": {}, "allocations": {"eth_mr": {"binance__a2": 800}}})
taken = strategy_transfer.taken_check(WS)
check(taken("eth_mr") and not taken("free_name"),
      "F an import never takes a name `allocations` still keys (its money on another account)")
rm("manager/portfolio_config.json")


# ── G  hang_watch per account ──────────────────────────────────────────────────────────────────────
import hang_watch  # noqa: E402

rm("state/heartbeat", "state/accounts", "state/execution")
with Acct("binance__a2"):
    a2_progress = guard.p("state/heartbeat/reconciler_progress")
    a2_record = guard.p("state/execution/hang_kill.json")
    write(guard.p("state/execution/inflight/BTCUSDT.json"), {})
write(a2_progress, {"pid": 4242, "ppid": 1})
write("state/heartbeat/reconciler_progress", {"pid": 1111, "ppid": 1})
check(hang_watch.stamp(WS, "binance__a2")[0] == 4242 and hang_watch.stamp(WS)[0] == 1111
      and hang_watch.stamp(WS, "binance")[0] == 1111,
      "G each account's progress stamp where its reconciler writes it (lib p()); the original account's as before")
t = [1000.0]
w = hang_watch.Watch(WS, clock=lambda: t[0], account="binance__a2")
w.stall(4242)
t[0] += hang_watch.HANG_STALL_S + 1
check(w.stall(4242) is not None and w.stall(1111) is None, "G a watch for A2 follows A2's reconciler only")
killed, halts = [], []
for i in range(hang_watch.HALT_AT):
    out = hang_watch.act(WS, 4242, killed.append, lambda: halts.append(1) or True, lambda m: None,
                         now=2000.0 + i, account="binance__a2")
rec = read(a2_record)
check(out == "halt" and len(halts) == 1 and rec["pid"] == 4242 and rec["inflight"] == ["BTCUSDT"]
      and not os.path.exists("state/execution/hang_kill.json") and hang_watch.recent_kills(WS, 2003.0) == [],
      "G A2's kills, record and 3rd-kill pause are A2's: the original account's streak and record untouched",
      (out, rec))
rm("state/heartbeat", "state/accounts", "state/execution")


# ── H  healthcheck: each added account's reconciler ────────────────────────────────────────────────
import time as _time  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "manager"))
import healthcheck  # noqa: E402

healthcheck._read_crontab = lambda: ""
rm("state/heartbeat", "state/accounts", "state/deployments.json")
write("state/deployments.json", {"reconciler": {"type": "daemon", "expect_every_minutes": 1,
                                                "registered_at": "2026-01-01T00:00:00"}})
write("state/heartbeat/reconciler", "")
write("state/accounts/binance__a2/heartbeat/reconciler", "")
old = _time.time() - 3600
os.utime("state/accounts/binance__a2/heartbeat/reconciler", (old, old))
_, problems = healthcheck.health_report()
check(set(problems) == {"reconciler[binance__a2]", "reconciler[okx__a3]"},
      "H an added account's stale (A2) or missing (okx__a3) reconciler heartbeat is a problem; the original's fine",
      problems)
write("state/accounts/okx__a3/HALT", {})
os.utime("state/accounts/binance__a2/heartbeat/reconciler", None)
_, problems = healthcheck.health_report()
check(problems == {}, "H …A2 beating again: fine; okx__a3 under its own pause: paused, not a problem", problems)
write(".env", "BINANCE_API_KEY=LEGACYKEY\nBINANCE_SECRET_KEY=LS\n")
lines, problems = healthcheck.health_report()
check(problems == {} and not any("reconciler[" in l for l in lines), "H one account: as before", lines)
write(".env", THREE)
rm("state/heartbeat", "state/accounts", "state/deployments.json")


# ── I  machine events carry the account ───────────────────────────────────────────────────────────
from lib import events as lib_events  # noqa: E402

SENT_EVENTS = []
lib_events._appender = lambda t, payload: SENT_EVENTS.append((t, payload)) or 1
lib_events.emit("exchange_unreachable", venue="binance", minutes=30)
with Acct("binance__a2"):
    lib_events.emit("exchange_unreachable", venue="binance", minutes=30)
    lib_events.emit("venue_unbound", venue="binance__a2")
lib_events.emit("venue_unbound", venue="okx__a3")
check(SENT_EVENTS == [("exchange_unreachable", {"venue": "binance", "minutes": 30}),
                      ("exchange_unreachable", {"venue": "binance", "minutes": 30, "account": "binance__a2"}),
                      ("venue_unbound", {"venue": "binance", "account": "binance__a2"}),
                      ("venue_unbound", {"venue": "okx", "account": "okx__a3"})],
      "I a process for no account: as before; an account process stamps its id; an account id as `venue` is "
      "split into the exchange and the account", SENT_EVENTS)
lib_events._appender = None

# ── J  accounts_runtime_missing ────────────────────────────────────────────────────────────────────
APPENDED = []
_real_append = pr.events.append
pr.events.append = lambda t, payload=None, ts=None: APPENDED.append((t, payload)) or 1
rm(pr.ACCOUNTS_MISSING_PATH, pr.ACCOUNTS_MISSING_SENT)
write(pr.ACCOUNTS_MISSING_PATH, {"reason": "runtime", "accounts": ["okx__a3", "binance__a2", "../x"]})
sent = [pr.accounts_runtime_missing() for _ in range(3)]
check(sent == [True, False, False] and APPENDED == [("accounts_runtime_missing",
                                                      {"reason": "runtime", "accounts": ["binance__a2", "okx__a3"]})],
      "J the marker goes out once as accounts_runtime_missing {reason, accounts} (bad ids dropped)", APPENDED)
write(pr.ACCOUNTS_MISSING_PATH, {"reason": "runtime", "accounts": ["binance__a2"]})
pr.accounts_runtime_missing()
rm(pr.ACCOUNTS_MISSING_PATH)
pr.accounts_runtime_missing()
write(pr.ACCOUNTS_MISSING_PATH, "")
pr.accounts_runtime_missing()
write(pr.ACCOUNTS_MISSING_PATH, {"at": 1})
pr.accounts_runtime_missing()
check([p for _, p in APPENDED[1:]] == [{"reason": "runtime", "accounts": ["binance__a2"]},
                                       {"reason": "runtime", "accounts": []}, {"reason": "unset", "accounts": []}],
      "J …again when it names other accounts, or clears and comes back; an older watchdog's empty marker is "
      "`runtime`, an older reconciler's {at} is `unset`", APPENDED)
rm(pr.ACCOUNTS_MISSING_PATH)
pr.accounts_runtime_missing()
write(pr.ACCOUNTS_MISSING_PATH, {"at": 1})
pr.accounts_runtime_missing()
check(len(APPENDED) == 5 and APPENDED[-1][1] == {"reason": "unset", "accounts": []},
      "J …the same marker after it cleared is a new episode: sent again", APPENDED[3:])
write(pr.ACCOUNTS_MISSING_PATH, "{")   # caught mid-write, or garbled, after something was sent
check(pr.accounts_runtime_missing() is False and len(APPENDED) == 5,
      "J an unreadable marker once something was sent: unchanged, nothing sent", APPENDED[5:])
write(pr.ACCOUNTS_MISSING_SENT + ".lock", "")
write(pr.ACCOUNTS_MISSING_PATH, {"reason": "unset", "accounts": ["okx__a3"]})
check(pr.accounts_runtime_missing() is False and len(APPENDED) == 5,
      "J another reporter holding the send: this one sends nothing")
rm(pr.ACCOUNTS_MISSING_SENT + ".lock", pr.ACCOUNTS_MISSING_PATH, pr.ACCOUNTS_MISSING_SENT)
pr.events.append = _real_append


# ── K  order_errors.json: which account ────────────────────────────────────────────────────────────
rm("manager/order_errors.json")
portfolio._record_order_error("BTCUSDT", "binance", "code -2019 margin is insufficient")
with Acct("binance__a2"):
    portfolio._record_order_error("BTCUSDT", "binance", "code -2019 margin is insufficient")
    portfolio._record_order_error("ETHUSDT", "binance__a2", "code -2019 margin is insufficient")
rows = read("manager/order_errors.json")
check([(r["symbol"], r["exchange"], r.get("account", "-")) for r in rows]
      == [("BTCUSDT", "binance", "-"), ("BTCUSDT", "binance", "binance__a2"), ("ETHUSDT", "binance", "binance__a2")]
      and set(rows[0]) == {"ts", "symbol", "exchange", "error"},
      "K an account process stamps `account`; `exchange` stays the exchange (an account id handed in is split); "
      "a process for no account writes the row as before", rows)
portfolio._record_order_error("BTCUSDT", "binance", "code -2019 margin is insufficient")   # the newest match
with Acct("binance__a2"):
    portfolio._record_order_error("BTCUSDT", "binance", "code -2019 margin is insufficient", repeat=True)
rows = read("manager/order_errors.json")
check(rows[1].get("count") == 2 and not any("count" in r for r in rows[:1] + rows[2:]),
      "K a throttled repeat counts on its own account's row, not the other Binance account's newer one", rows)
rm("manager/order_errors.json")


# ── L  in-flight rows: each account its own ───────────────────────────────────────────────────────
import subprocess as _sp  # noqa: E402


def close_round(acct):
    env = {k: v for k, v in os.environ.items() if k != "BLAVE_ACCOUNT"}
    if acct:
        env["BLAVE_ACCOUNT"] = acct
    r = _sp.run([sys.executable, "-c", "import sys; sys.path.insert(0, '.'); from lib import portfolio; "
                 "portfolio._close_inflight_rows()"], cwd=WS, env=env, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stderr[-300:]


TS = "2026-12-09T00:00:00"
rm("manager/order_errors.json", "manager/orders.jsonl", "state/execution", "state/accounts")
write("manager/order_errors.json", [
    {"ts": TS, "symbol": "BTCUSDT", "exchange": "binance", "error": "e", "inflight_id": "BTCUSDT_market",
     "account": "binance"},
    {"ts": TS, "symbol": "BTCUSDT", "exchange": "binance", "error": "e", "inflight_id": "BTCUSDT_market",
     "account": "binance__a2"},
    {"ts": TS, "symbol": "ETHUSDT", "exchange": "binance", "error": "e", "inflight_id": "ETHUSDT_market"}])
write("state/execution/inflight/BTCUSDT_market.json", {})   # the original account's close still out
write("manager/orders.jsonl", json.dumps({"ts": "2026-12-09T00:01:00", "symbol": "BTCUSDT", "exchange": "binance",
                                          "account": "binance__a2", "legs": [{"executed_qty": 0.01}]}) + "\n")
rc = close_round("binance__a2")
rows = read("manager/order_errors.json")
check(rc[0] == 0 and rows[1].get("released") is True and rows[1].get("filled") is True
      and not rows[0].get("released") and not rows[2].get("released"),
      "L A2's round ends A2's row (its marker gone, its own fill) — not the original account's, not a row from "
      "before accounts", (rc, rows))
rc = close_round("binance")
rows = read("manager/order_errors.json")
check(rc[0] == 0 and not rows[0].get("released") and rows[2].get("released") is True,
      "L the original account's round ends a row from before accounts; its own close still out stays", (rc, rows))
rm("state/execution/inflight/BTCUSDT_market.json")
rc = close_round("binance")
rows = read("manager/order_errors.json")
check(rc[0] == 0 and rows[0].get("released") is True and rows[0].get("filled") is False,
      "L …and once its marker is gone it ends with filled false: A2's fill of the same coin is not its", (rc, rows))
rm("manager/order_errors.json", "manager/orders.jsonl", "state/execution")


shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
