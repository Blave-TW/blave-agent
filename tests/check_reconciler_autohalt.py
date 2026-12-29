"""Minimal check for the reconciler's read-failure classification and account guard — no network.

What it protects (uid 8232, 2026-09-09): OKX answered 50001 / 50013 for ~15 min,
the old wrapper halted after ANY three failed position reads, and HALT only
clears by hand — entries were blocked for four days. Transient errors now skip
the round instead; key rejections still halt at once; anything unrecognised
fails the round and never halts (Wei 12-15) — both run the 30-minute outage clock. The old rule also guarded a real danger — an
empty read after a key swap re-buys the whole target — which the account guard
now covers explicitly.

Asserts: every account lib's REAL raise path (fake HTTP responses) classifies
per its venue table, body code before HTTP status; order-lib exceptions too;
transient failures neither count nor reset the counter; the 30-min
exchange_unreachable event fires once and exchange_recovered follows; a
credential error halts at once; unknown halts at 3; an existing HALT is never
cleared; 3a (an empty read at a trigger, trusted as the 3rd in a row, 60 s or more after the first) and 3b (account id changed) trip, hold
while HALT stands, and are confirmed by the user clearing HALT; a key change
is a trigger and the raw key never reaches the state file.

Run: cd blave-agent && python3 tests/check_reconciler_autohalt.py
"""
import json, os, sys, tempfile

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(tempfile.mkdtemp(prefix="autohalt-"))
os.makedirs("manager", exist_ok=True)
# account-read opt-out ("self_ledger": false): these checks are about
# gate arithmetic against the account read, not about ownership
open("manager/portfolio_config.json", "w").write('{"self_ledger": false}')

from lib import (account_binance, account_bingx, account_bybit, account_gateio,  # noqa: E402
                 account_okx, guard, order_binance, order_bingx, order_bybit, order_gateio,
                 order_okx, venue_errors)
from manager import reconciler as rec  # noqa: E402

T, C, U = venue_errors.TRANSIENT, venue_errors.CREDENTIAL, venue_errors.UNKNOWN
fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


# ── 1. real account-lib raise paths ─────────────────────────────────────────
_reply = {}


def _fake_http(*a, **k):
    r = requests.Response()
    r.status_code, body = _reply["r"]
    r._content = body if isinstance(body, bytes) else json.dumps(body).encode()
    r.url = "https://venue.test/x"
    return r


requests.get = requests.post = requests.request = _fake_http

# Observed live 2026-09-14 on Bybit mainnet (valid key, deliberately wrong
# secret): /v5/position/list AND /v5/user/query-api both answered HTTP 200 with
# this body. The HTTP-401-empty-body case below was never observed but stays —
# it is a valid fail-closed path. Key material stripped from retMsg.
BYBIT_BAD_SIGN = {"retCode": 10004, "retMsg": "error sign! ...", "result": {}}

ENVS = {
    account_okx: {"OKX_API_KEY": "k", "OKX_SECRET_KEY": "s", "OKX_PASSPHRASE": "p"},
    account_bybit: {"BYBIT_API_KEY": "k", "BYBIT_SECRET_KEY": "s"},
    account_bingx: {"BINGX_API_KEY": "k", "BINGX_SECRET_KEY": "s"},
    account_binance: {"BINANCE_API_KEY": "k", "BINANCE_SECRET_KEY": "s"},
    account_gateio: {"GATEIO_API_KEY": "k", "GATEIO_SECRET_KEY": "s"},
}
LIB_CASES = [
    (account_okx, 200, {"code": "50001", "msg": "busy"}, T, "OKX 50001 service unavailable"),
    (account_okx, 200, {"code": "50013", "msg": "busy"}, T, "OKX 50013 systems busy"),
    (account_okx, 401, {"code": "50119", "msg": "no key"}, C, "OKX 50119 (with HTTP 401)"),
    (account_okx, 401, {"code": "50102", "msg": "ts"}, U, "OKX 50102 clock beats HTTP 401"),
    (account_okx, 503, b"<html>down</html>", T, "OKX non-JSON 503"),
    (account_bybit, 401, b"", C, "Bybit HTTP 401 with empty body (fail-closed path)"),
    (account_bybit, 200, BYBIT_BAD_SIGN, C, "Bybit wrong secret = HTTP 200 retCode 10004 (live)"),
    (account_bybit, 403, b"", U, "Bybit HTTP 403 stays unknown"),
    (account_bybit, 200, {"retCode": 10006, "retMsg": "rate"}, T, "Bybit 10006"),
    (account_bybit, 200, {"retCode": 10003, "retMsg": "key"}, C, "Bybit 10003"),
    (account_bybit, 200, {"retCode": 10002, "retMsg": "ts"}, U, "Bybit 10002 clock"),
    (account_bingx, 200, {"code": 100410, "msg": "rate"}, T, "BingX 100410 with HTTP 200"),
    (account_bingx, 200, {"code": 100413, "msg": "key"}, C, "BingX 100413 with HTTP 200"),
    (account_bingx, 200, {"code": 100421, "msg": "ts"}, U, "BingX 100421 clock"),
    (account_bingx, 504, b"gateway", T, "BingX non-JSON 504"),
    (account_binance, 400, {"code": -2015, "msg": "key"}, C, "Binance -2015"),
    (account_binance, 429, {"code": -1003, "msg": "rate"}, T, "Binance -1003"),
    (account_binance, 418, b"banned", U, "Binance HTTP 418 IP ban stays unknown"),
    (account_gateio, 401, {"label": "INVALID_KEY", "message": "k"}, C, "Gate INVALID_KEY"),
    (account_gateio, 401, {"label": "REQUEST_EXPIRED", "message": "t"}, U,
     "Gate REQUEST_EXPIRED beats HTTP 401"),
    (account_gateio, 503, {"label": "SERVER_ERROR", "message": "x"}, T, "Gate SERVER_ERROR"),
    (account_gateio, 500, b"oops", T, "Gate bare 5xx"),
]
for lib, status, body, want, why in LIB_CASES:
    _reply["r"] = (status, body)
    try:
        lib.get_positions(ENVS[lib])
        check(False, f"{why}: get_positions did not raise")
        continue
    except Exception as e:
        got = rec._classify(lib.__name__.split("_", 1)[1], e)
    check(got == want, f"{why} → {got}")

# the same live shape on the account-id endpoint: get_account_id raises
# (never returns a bogus id), and the error is a key rejection
_reply["r"] = (200, BYBIT_BAD_SIGN)
try:
    account_bybit.get_account_id(ENVS[account_bybit])
    got = None
except Exception as e:
    got = rec._classify("bybit", e)
check(got == C, f"Bybit get_account_id on HTTP 200 retCode 10004 raises, credential → {got}")

# Gate USER_NOT_FOUND = "futures account not opened": get_positions reads it as
# flat, so the raise site is exercised through _request directly
_reply["r"] = (404, {"label": "USER_NOT_FOUND", "message": "x"})
try:
    account_gateio._request(ENVS[account_gateio], "GET", "/futures/usdt/accounts")
    got = None
except Exception as e:
    got = rec._classify("gateio", e)
check(got == U, f"Gate USER_NOT_FOUND is not a bad key → {got}")

# ── 2. order-lib exceptions + the venue-agnostic floor ──────────────────────
ORDER_CASES = [
    ("okx", order_okx.OKXError(503, "non-JSON", "p"), T, "OKXError carrying HTTP 503"),
    ("okx", order_okx.OKXError("50013", "busy", "p"), T, "OKXError 50013"),
    ("okx", order_okx.OKXError("N/A", "shape", "p"), U, "OKXError N/A"),
    ("bybit", order_bybit.BybitError("x", code=10006), T, "BybitError retCode 10006"),
    ("bybit", order_bybit.BybitError("legacy call, no code"), U, "BybitError without code"),
    ("bingx", order_bingx.BingXError(109500, "x", "p"), T, "BingXError 109500"),
    ("binance", order_binance.BinanceError(-1021, "ts", "p"), U, "BinanceError -1021"),
    ("binance", order_binance.BinanceError(503, "non-JSON", "p"), T, "BinanceError HTTP 503"),
    ("binance", order_binance.BinanceError(-2014, "key", "p"), C, "BinanceError -2014"),
    ("gateio", order_gateio.GateioError("TOO_BUSY", "x", "p"), T, "GateioError TOO_BUSY"),
    ("gateio", order_gateio.GateioError(502, "x", "p"), T, "GateioError HTTP 502"),
    ("okx", requests.exceptions.ReadTimeout(), T, "ReadTimeout"),
    ("bingx", requests.exceptions.ConnectionError(), T, "ConnectionError"),
    ("capital", rec.CapitalCacheLagError("lag"), T, "CapitalCacheLagError"),
    ("capital", RuntimeError("capital snapshot stale"), U, "capital: everything else unknown"),
    ("paper", RuntimeError("ledger"), U, "paper: unknown"),
    (None, requests.exceptions.Timeout(), T, "no venue resolved: agnostic floor"),
]
for venue, exc, want, why in ORDER_CASES:
    got = rec._classify(venue, exc)
    check(got == want, f"{why} → {got}")

# ── 3. the state machine, driven through _get_positions_guarded ─────────────
ENV = {"OKX_API_KEY": "key-A", "OKX_SECRET_KEY": "sekret-A", "OKX_PASSPHRASE": "pp",
       "BLAVE_API_KEY": "blave"}
S = {"venue": "okx", "acct": "A", "acct_calls": 0, "next": None}
POS = {"BTCUSDT": {"side": "long", "size": 100.0}}
TARGET = {"BTCUSDT": {"side": "long", "size": 100.0, "gated": False}}
emitted, sent = [], []


def _positions():
    nxt = S["next"]
    if isinstance(nxt, Exception):
        raise nxt
    return POS if nxt is None else nxt


def _acct_id(env):
    S["acct_calls"] += 1
    if isinstance(S["acct"], Exception):
        raise S["acct"]
    return S["acct"]


rec._read_env = lambda: dict(ENV)
rec.get_positions = _positions
rec._current_venue = lambda: S["venue"]
rec.aggregate_portfolio = lambda: TARGET
rec.send_telegram = sent.append
CHANNEL = {"on": True}  # False: the event file cannot be written (or an old machine without one)


def _emit(t, **p):
    if CHANNEL["on"]:
        emitted.append((t, p))
        return len(emitted)


rec.events.emit = _emit
account_okx.get_account_id = _acct_id


def snapshot(actual):
    with open("manager/last_reconcile.json", "w") as f:
        json.dump({"actual": actual}, f)


def reset(venue="okx"):
    guard.clear_halt("test")
    if os.path.exists(guard.AUDIT_PATH):
        os.remove(guard.AUDIT_PATH)  # the last start was long ago (_just_resumed)
    if os.path.exists(rec.ACCOUNT_GUARD_PATH):
        os.remove(rec.ACCOUNT_GUARD_PATH)
    rec._account_guard = {}
    if os.path.exists("manager/ledger_seed.json"):
        os.remove("manager/ledger_seed.json")
    rec._consecutive_failures = 0
    rec._reset_outage()
    if os.path.exists(rec.OUTAGE_PATH):
        os.remove(rec.OUTAGE_PATH)
    rec._guard_due, rec._key_fp = True, None
    rec._halt_file_seen = False
    S.update(venue=venue, acct="A", acct_calls=0, next=None)
    snapshot(POS)
    del emitted[:], sent[:]


def ext_clear():
    """The web's 啟動下單 on a live daemon: clear_halt runs in ANOTHER process,
    so only the file goes; the reconciler's poll must notice."""
    rec._sync_halt_flag(os.path.getmtime(guard.HALT_PATH))
    os.remove(guard.HALT_PATH)
    guard.audit("halt_cleared", source="web")
    rec._sync_halt_flag(0)


def rnd(now, nxt=None):
    """One round. Returns 'ok' | 'skip' | the raised exception."""
    S["next"] = nxt
    try:
        rec._get_positions_guarded(now=now)
        return "ok"
    except rec.ReadSkipped:
        return "skip"
    except Exception as e:
        return e


# 3.1 transient: no count, no halt, one event at 30 min, recovered after
reset()
check(rnd(0) == "ok", "startup round passes the guard and seeds the account id")
busy = order_okx.OKXError("50001", "Service temporarily unavailable", "p")
outs = [rnd(t, busy) for t in range(60, 2400, 300)]  # 60 … 2160
check(all(o == "skip" for o in outs), "every transient round is skipped (no orders)")
check(rec._consecutive_failures == 0 and not guard.halted(), "transient never counts or halts")
ups = [p for t, p in emitted if t == "exchange_unreachable"]
check(len(ups) == 1 and ups[0] == {"venue": "okx", "minutes": 30, "code": "50001", "kind": "transient"},
      f"exchange_unreachable exactly once at 30 min: {ups}")
check(rnd(2400) == "ok", "first good read after the outage passes the guard")
downs = [p for t, p in emitted if t == "exchange_recovered"]
check(downs == [{"gated": True, "venue": "okx", "minutes": 39}], f"exchange_recovered after the event: {downs}")
del emitted[:]
rnd(2700, busy)
rnd(2760)
check(not emitted, "a short blip after recovery emits nothing (clock reset)")

# 3.2 credential: halt at once, reason names the code
reset()
rnd(0)
out = rnd(60, order_okx.OKXError("50111", "Invalid OK-ACCESS-KEY", "p"))
check(isinstance(out, order_okx.OKXError), "credential error propagates (not a skip)")
check(guard.halted() and "50111" in guard.halt_info()["reason"]
      and guard.halt_info()["source"] == "reconciler", "credential halts at once, names 50111")
check(not sent and "rejected the API key / permission (okx 50111)" in guard.halt_info()["reason"],
      f"the HALT is the notice (the platform's halt event carries this reason): no machine Telegram ({sent})")

# 3.2a the platform sends `halt` only when one report runs and the next is paused: a trip right after a resume,
# or another reason over our own HALT, may never show it that pair — the machine says those two itself
ext_clear()
rnd(120, order_okx.OKXError("50111", "Invalid OK-ACCESS-KEY", "p"))
check(guard.halted() and len(sent) == 1 and sent[0].startswith("🚨 自動下單已全部暫停，平倉與停損也不會送。")
      and sent[0].endswith("\n\n處理好後，到「自動下單」按「啟動下單」。") and "okx 50111" in sent[0].split("\n\n")[1],
      f"啟動下單 with the key still bad: halted again within seconds, the machine says so ({sent})")
rnd(420, order_okx.OKXError("50111", "Invalid OK-ACCESS-KEY", "p"))
check(len(sent) == 1, f"…once, not every round under that HALT ({sent})")
# the machine's reply language, and one account's process says only its own account stopped
_on_file = guard.halt_on_file
for _i, (_lang, _path, _want) in enumerate((
        ("en", guard.HALT_PATH, "🚨 All trading paused. Exits and stops won't go out either.\n\nReason: "),
        ("cn", guard.HALT_PATH, "🚨 自动下单已全部暂停，平仓与止损也不会送。\n\n原因："),
        ("en", "state/HALT-okx__a2", "🚨 Account paused. Exits and stops"),
        ("cn", "state/HALT-okx__a2", "🚨 这个账户已暂停下单，平仓"),
        ("zh", "state/HALT-okx__a2", "🚨 這個帳戶已暫停下單，平倉"))):
    ext_clear()
    del sent[:]
    with open("state/reply_lang", "w") as f:
        f.write(_lang)
    guard.halt_on_file = lambda: _path
    rnd(430 + _i, order_okx.OKXError("50111", "Invalid OK-ACCESS-KEY", "p"))
    guard.halt_on_file = _on_file
    check(len(sent) == 1 and sent[0].startswith(_want), f"the pause Telegram in {_lang}, {_path} ({sent})")
# …and names it, in the platform's words; the whole machine's pause does not name one account
from lib import accounts as _accounts  # noqa: E402
_real_accounts = _accounts.accounts
os.environ["BLAVE_ACCOUNT"] = "okx__a2"
for _lang, _name, _want in (
        ("zh", "帶單 A", "🚨 「帶單 A」（OKX）已自動暫停，不下任何單，平倉與停損也不會執行。其他帳戶照常下單。\n\n原因：x\n\n處理好後，到「自動下單」按「帶單 A」（OKX）那一列的「啟動下單」。"),
        ("zh", "OKX 2", "🚨 OKX 2 已自動暫停，不下任何單，平倉與停損也不會執行。其他帳戶照常下單。\n\n原因：x\n\n處理好後，到「自動下單」按 OKX 2 那一列的「啟動下單」。"),
        ("cn", "帶單 A", "🚨 「帶單 A」（OKX）已自动暂停，不下任何单，平仓与止损也不会执行。其他账户照常下单。\n\n原因：x\n\n处理好后，到「自动下单」按「帶單 A」（OKX）那一列的「启动下单」。"),
        ("en", "Lead A", "🚨 Lead A (OKX) is auto-paused. It sends no orders, including exits and stops. Your other accounts keep trading.\n\n"
                         "Reason: x\n\nOnce it's fixed, press Start Trading on the Lead A (OKX) row on the Auto trading page.")):
    with open("state/reply_lang", "w") as f:
        f.write(_lang)
    _accounts.accounts = lambda _name=_name: {"okx__a2": {"name": _name}}
    guard.halt_on_file = lambda: "state/accounts/okx__a2/HALT"
    _t = rec._paused_telegram("x")
    check(_t == _want, f"an account's pause: what stopped, why, the way out, {_lang} {_name} ({_t})")
    # a reason that already says to press the button is not followed by the same words again, whatever language it is in
    for _why in ("到統一 app 核對後，再按「啟動下單」。", "核对后，再按「启动下单」。", "Check President, then press Start Trading."):
        _t = rec._paused_telegram(_why)
        check(_t == _want.split("x\n\n")[0] + _why, f"…the reason has the way out, {_lang} {_name} ({_t})")
    guard.halt_on_file = _on_file
_accounts.accounts = lambda: 1 / 0
guard.halt_on_file = lambda: "state/accounts/okx__a2/HALT"
check(rec._paused_telegram("x").startswith("🚨 OKX is auto-paused. "), "its name cannot be read: the exchange's name")
guard.halt_on_file = lambda: guard.HALT_PATH
for _lang, _want in (("zh", "🚨 自動下單已全部暫停，平倉與停損也不會送。\n\n原因：x\n\n處理好後，到「自動下單」按「啟動下單」。"), ("cn", "🚨 自动下单已全部暂停，平仓与止损也不会送。\n\n原因：x\n\n处理好后，到「自动下单」按「启动下单」。"),
                     ("en", "🚨 All trading paused. Exits and stops won't go out either.\n\nReason: x\n\nOnce it's fixed, press Start Trading on the Auto trading page.")):
    with open("state/reply_lang", "w") as f:
        f.write(_lang)
    check(rec._paused_telegram("x") == _want, f"the machine's HALT: no account and no exchange named, {_lang}")
    for _why in ("核對後，再按「啟動下單」。", "核对后，再按「启动下单」。", "Check it, then press Start Trading."):
        check(rec._paused_telegram(_why) == _want.split("x\n\n")[0] + _why, f"…the reason has the way out: said once, {_lang}")
guard.halt_on_file = _on_file
os.environ.pop("BLAVE_ACCOUNT")
_accounts.accounts = _real_accounts
os.remove("state/reply_lang")
ext_clear()
with open(guard.AUDIT_PATH) as f:
    _rows = [json.loads(line) for line in f]
_rows[-1]["ts"] = "2026-01-01T00:00:00+00:00"
with open(guard.AUDIT_PATH, "w") as f:
    f.writelines(json.dumps(r) + "\n" for r in _rows)
guard.audit("halt_cleared", source="user", scope="some_strategy")
guard.audit("halt_cleared", source="web", account="bybit__a2")
del sent[:]
rnd(720, order_okx.OKXError("50111", "Invalid OK-ACCESS-KEY", "p"))
check(guard.halted() and not sent,
      f"control: resumed long ago (a strategy's or another account's resume does not count): the platform's event only ({sent})")

# 3.2b the hourly 「這一輪沒跑完」 (main loop) stays silent only when this round's own read failure is on the
# outage clock (exchange_unreachable tells the user); anything else has no other notice
reset()
rnd(0)
rnd(60, busy)
check(rec._outage_has_it(60) and not rec._outage_has_it(61),
      "a read that failed this round is the outage's; a clock left open by an earlier round is not this round's")
rnd(120)
check(not rec._outage_has_it(0), "a good read closes the clock: a later error (a broken file) is told")
_src = open(rec.__file__, encoding="utf-8").read()
check(_src.index("round_at = time.time()") < _src.index("orders = reconcile(\n")
      and "if not _outage_has_it(round_at) and _round_error_due():" in _src,
      "the main loop starts the round's clock before the read and asks it before sending")

# 3.3 unknown: never HALTs (Wei 12-15, spec desktop-halt-silent §4-1). The round fails, the reads go on,
# the outage clock runs for unknown and transient alike, the next good read passes the account guard first
reset()
rnd(0)
weird = RuntimeError("something new")
out = rnd(60, weird)
check(out is weird and rec._guard_due, "an unknown read error fails the round (nothing trades) and re-arms the guard")
rnd(360, busy)
rnd(660, weird)
check(rec._consecutive_failures == 2 and not guard.halted(),
      "unknown, transient, unknown → counter 2, not halted")
outs = [rnd(t, weird) for t in range(960, 1860, 300)]  # 960 … 1560: up to 25 min into the outage
check(all(o is weird for o in outs) and not guard.halted() and rec._consecutive_failures == 5,
      "third, fourth, fifth unknown: still no HALT")
check(not [p for t, p in emitted if t == "exchange_unreachable"] and not sent,
      "under 30 min: no exchange_unreachable, no Telegram")
check(rec._outage["since"] == 60 and rec._outage["kind"] == "unknown",
      "one outage clock from the first failure, its kind the latest failure's")
rnd(60 + 1799, weird)
check(not [p for t, p in emitted if t == "exchange_unreachable"], "29:59 into the outage: nothing yet")
rnd(60 + 1800, weird)
ups = [p for t, p in emitted if t == "exchange_unreachable"]
check(ups == [{"venue": "okx", "minutes": 30, "code": None, "kind": "unknown"}] and not guard.halted(),
      f"30 min of unknown read errors: exchange_unreachable once, still no HALT: {ups}")
saved = json.load(open(rec.OUTAGE_PATH))
check(saved["since"] == 60 and saved["kind"] == "unknown" and saved["announced"] is True,
      f"the outage (since, kind, announced) is on disk for the report and a restart: {saved}")
rec._outage.update(rec._load_outage(now=60 + 1900))
check(rec._outage["since"] == 60 and rec._outage["kind"] == "unknown" and rec._outage["announced"],
      "a restarted reconciler keeps the outage's start and kind")
S["acct"] = "B"
check(rnd(60 + 2100) == "skip" and guard.halted() and "another okx account" in guard.halt_info()["reason"],
      "the first good read after it still goes through the account guard (here: another account → HALT)")
check(not os.path.exists(rec.OUTAGE_PATH) and rec._outage["since"] is None and rec._consecutive_failures == 0,
      "a good read ends the outage: file gone, counter 0")
check(not [p for t, p in emitted if t == "exchange_recovered"],
      "…the guard tripped: no exchange_recovered — the HALT is the notice, never 'trading resumed' first (Wei 12-15)")
S["acct"] = "A"

# 3.3a the event did not land: nobody else says it, so the machine does, and it is not taken as announced
reset()
rnd(0)
CHANNEL["on"] = False
for t in range(60, 60 + 1800, 300):
    rnd(t, busy)
check(not sent, f"no event channel, under 30 min: nothing yet ({sent})")
rnd(60 + 1800, busy)
check(len(sent) == 1 and "30 分鐘讀不到 OKX 帳戶" in sent[0] and "停損也不執行" in sent[0]
      and "直接到 OKX 下單" in sent[0] and "\n\n原因：" in sent[0] and not rec._outage["announced"],
      f"30 min, the event not written: the machine's Telegram, not marked announced ({sent}, {rec._outage})")
rnd(60 + 2100, weird)
rec._outage.update(rec._load_outage(now=60 + 2200))
rnd(60 + 2400, busy)
check(len(sent) == 1, f"…not every round, nor after a restart ({len(sent)})")
CHANNEL["on"] = True
rnd(60 + 2700, busy)
check(len(sent) == 1 and [p["minutes"] for t, p in emitted if t == "exchange_unreachable"] == [45]
      and rec._outage["announced"], f"the channel is back: the event goes out on the next round ({emitted})")
reset()
rnd(0)
CHANNEL["on"] = False
rnd(60, busy)
rnd(60 + 1800, busy)
rnd(60 + 1800 + rec.UNREACHABLE_REPEAT_S - 1, busy)
check(len(sent) == 1, "still down: silent until the event's own repeat interval")
rnd(60 + 1800 + rec.UNREACHABLE_REPEAT_S, busy)
check(len(sent) == 2, f"…then told again ({len(sent)})")
CHANNEL["on"] = True

for _lang, _real, _paper in (("zh", ("讀不到永豐帳戶。", "要處理部位就直接到永豐下單。"), "⚠️ 已經 30 分鐘讀不到模擬帳戶。這段時間不會下單。讀到就自動接回。\n\n原因：x"),
                             ("cn", ("读不到永丰账户。", "要处理部位就直接到永丰下单。"), "⚠️ 已经 30 分钟读不到模拟账户。这段时间不会下单。读到就自动接回。\n\n原因：x"),
                             ("en", ("🚨 SinoPac account unreadable", "To manage positions, trade at SinoPac directly."), "⚠️ Paper account unreadable for 30 min. "
                              "No orders go out meanwhile. Trading resumes once it reads again.\n\nReason: x")):
    with open("state/reply_lang", "w") as f:
        f.write(_lang)
    _t = rec._unreachable_words("sinopac", 30, "x")
    check(all(s in _t for s in _real) and rec._unreachable_words("paper", 30, "x") == _paper,
          f"the outage Telegram in {_lang}: which exchange, where to trade meanwhile; a paper account: neither stops nor that ({_t})")
os.remove("state/reply_lang")
check(rec._unreachable_words("binance", 30, "x") == "🚨 已經 30 分鐘讀不到 Binance 帳戶。這段時間不會下單，平倉與停損也不執行。讀到就自動接回。"
      "要處理部位就直接到 Binance 下單。\n\n原因：x", "spaces around a Latin name, as the platform's")
_t = rec._unreachable_words(None, 30, "x")
check("分鐘讀不到帳戶。" in _t and "直接到交易所或券商下單。" in _t, f"the exchange is not known: no name, no gap ({_t})")
_t = rec._unreachable_words("capital", 30, "x")
check("讀不到群益帳戶。" in _t and "讀到就自動接回。請檢查群益連線。\n\n原因：x" in _t and "直接到" not in _t, f"Capital: check its connection ({_t})")
os.environ["BLAVE_ACCOUNT"] = "binance__a2"
_accounts.accounts = lambda: {"binance__a2": {"name": "帶單 A"}}
_t = rec._unreachable_words("binance", 30, "x")
check("讀不到「帶單 A」（Binance）帳戶。" in _t and "直接到 Binance 下單。" in _t, f"several accounts: which one ({_t})")
os.environ["BLAVE_ACCOUNT"] = "sinopac"
_accounts.accounts = lambda: {"sinopac": {"name": "永豐期貨"}}
_t = rec._unreachable_words("sinopac", 30, "x")
check("讀不到永豐期貨帳戶。" in _t and "直接到永豐下單。" in _t, f"a broker's default account name, its short name at the way out ({_t})")
os.environ.pop("BLAVE_ACCOUNT")
_accounts.accounts = _real_accounts

# 3.3c the same outage, the guard passes: exchange_recovered once, only after the guard
reset()
rnd(0)
for t in range(60, 60 + 1860, 300):
    rnd(t, weird)
check([p["minutes"] for t, p in emitted if t == "exchange_unreachable"] == [30], "announced at 30 min")
_order = []
_real_decide = rec.account_guard_decide
rec.account_guard_decide = lambda *a, **k: (_order.append("guard"), _real_decide(*a, **k))[1]
_real_emit = rec.events.emit
rec.events.emit = lambda t, **p: (_order.append(t), emitted.append((t, p)))
check(rnd(60 + 2100) == "ok" and not guard.halted(), "read back, same account: the round goes on")
rec.account_guard_decide, rec.events.emit = _real_decide, _real_emit
check([p for t, p in emitted if t == "exchange_recovered"] == [{"gated": True, "venue": "okx", "minutes": 35}]
      and _order == ["guard", "exchange_recovered"],
      f"…exchange_recovered once, after the account guard passed: {_order}")
check(rnd(60 + 2400) == "ok" and len([1 for t, p in emitted if t == "exchange_recovered"]) == 1,
      "…and not again on the next good read")
# R4: the user paused after the outage notice, then the account reads again: no 'trading resumed' —
# nothing trades under the pause (the same rule as exchange_unreachable under a HALT)
reset()
rnd(0)
for t in range(60, 60 + 1860, 300):
    rnd(t, weird)
guard.trip_halt("user request", "web")
check(rnd(60 + 2100) == "ok" and guard.halted(), "paused by the user, then read back: the round reads, HALT stands")
check(not [p for t, p in emitted if t == "exchange_recovered"] and rec._recovered_pending is None,
      "…no exchange_recovered under the user's HALT, and it is dropped, not sent later")
ext_clear()
rnd(60 + 2400)
check(not [p for t, p in emitted if t == "exchange_recovered"], "…not after the user resumes either")
# S7: the guard trips while someone else's HALT stands (_halt keeps that HALT, returns False): no recovered
reset()
rnd(0)
for t in range(60, 60 + 1860, 300):
    rnd(t, weird)
guard.trip_halt("user request", "web")
S["acct"] = "B"
ENV["OKX_API_KEY"] = "key-S7"
check(rnd(60 + 2100) == "skip" and guard.halt_info()["source"] == "web",
      "another account read back under the user's HALT: the guard holds, the user's HALT keeps its source")
check(not [p for t, p in emitted if t == "exchange_recovered"] and rec._recovered_pending is None,
      "…no exchange_recovered")
S["acct"] = "A"
ENV["OKX_API_KEY"] = "key-A"
guard.clear_halt("test")
# 永豐 worker 宣告過的斷線(Wei 12-16):這裡的輪是 waiting 跳過、沒有自己的斷線;worker 讀到後留一張單,
# 對帳器下一次讀成功、帳戶守門通過才發 gated 的 exchange_recovered,一段只發一次;HALT 掛著丟掉,守門不過不發
if rec._SINOPAC_ID:
    _real_rid = rec._read_account_id
    rec._read_account_id = lambda venue, env: (None, None, False)

    def _note(minutes=55):
        with open(rec.SINOPAC_RECOVERED_PATH, "w") as f:
            json.dump({"venue": "sinopac", "minutes": minutes, "at": 1}, f)

    reset(venue=rec._SINOPAC_ID)
    rnd(0)
    rec._guard_due = False
    _note()
    _order = []
    _real_decide = rec.account_guard_decide
    rec.account_guard_decide = lambda *a, **k: (_order.append("guard"), _real_decide(*a, **k))[1]
    _real_emit = rec.events.emit
    rec.events.emit = lambda t, **p: (_order.append(t), emitted.append((t, p)))
    check(rnd(600) == "ok", "永豐: the first good read after the worker's announced outage goes on")
    rec.account_guard_decide, rec.events.emit = _real_decide, _real_emit
    check([p for t, p in emitted if t == "exchange_recovered"] == [{"gated": True, "venue": rec._SINOPAC_ID, "minutes": 55}]
          and _order == ["guard", "exchange_recovered"] and not os.path.exists(rec.SINOPAC_RECOVERED_PATH),
          f"…exchange_recovered (gated, the worker's minutes) after the account guard, the note used up: {_order}")
    rnd(900)
    check(len([1 for t, p in emitted if t == "exchange_recovered"]) == 1, "…once: the next good read sends none")
    # under a HALT: dropped, and the note is gone (not sent after the resume either)
    reset(venue=rec._SINOPAC_ID)
    rnd(0)
    _note()
    guard.trip_halt("user request", "web")
    rnd(600)
    ext_clear()
    rnd(900)
    check(not [p for t, p in emitted if t == "exchange_recovered"] and not os.path.exists(rec.SINOPAC_RECOVERED_PATH),
          "永豐 under the user's HALT: no exchange_recovered, not after the resume either")
    # the guard trips (another account): no exchange_recovered, only the HALT
    reset(venue=rec._SINOPAC_ID)
    rnd(0)
    _note()
    _real_check = rec.account_guard_decide
    rec.account_guard_decide = lambda st, *a, **k: (dict(st, pending={"venue": rec._SINOPAC_ID, "reason": "x"}), "x", True)
    check(rnd(600) == "skip" and guard.halted(), "永豐: the guard trips on the read back")
    rec.account_guard_decide = _real_check
    check(not [p for t, p in emitted if t == "exchange_recovered"], "…no exchange_recovered, the HALT is the notice")
    # another venue's process leaves the note for the 永豐 one
    reset()
    rnd(0)
    _note()
    rnd(600)
    check(os.path.exists(rec.SINOPAC_RECOVERED_PATH) and not [p for t, p in emitted if t == "exchange_recovered"],
          "a non-永豐 reconciler leaves the note alone")
    os.remove(rec.SINOPAC_RECOVERED_PATH)
    rec._read_account_id = _real_rid
    guard.clear_halt("test")
    reset()
# a read that fails again before the guard passes drops it (a new outage, nothing resumed)
reset()
rnd(0)
for t in range(60, 60 + 1860, 300):
    rnd(t, weird)
rec._on_read_success(60 + 2000)
rnd(60 + 2010, weird)
check(rec._recovered_pending is None and not [p for t, p in emitted if t == "exchange_recovered"],
      "a failure right after the good read and before the guard: no exchange_recovered")

# 3.3b in-memory HALT release — the path uid 8232 takes once the fix ships. The
# web resume runs clear_halt in the command listener, so only the FILE goes;
# this process's own flag must follow it, except for a HALT that never landed.
_real_send = order_okx._send


def entry_allowed():
    """A real order_okx entry request (network send stubbed): True when the
    transport-level HALT gate lets it through."""
    order_okx._send = lambda *a, **k: [{"ordId": "1", "sCode": "0"}]
    try:
        order_okx._request("POST", "/api/v5/trade/order", ENV, body={
            "instId": "BTC-USDT-SWAP", "tdMode": "cross", "side": "buy",
            "ordType": "market", "sz": "1"})
        return True
    except guard.Halted:
        return False
    finally:
        order_okx._send = _real_send


# (1) restart: HALT left on disk by the previous process
reset()
os.makedirs(os.path.dirname(guard.HALT_PATH), exist_ok=True)
with open(guard.HALT_PATH, "w") as f:
    json.dump({"reason": "left by the previous process", "source": "reconciler"}, f)
rec._sync_halt_flag(os.path.getmtime(guard.HALT_PATH))  # first poll after start
guard.trip_halt("lib-level trip in this process", "portfolio")  # sets the flag, not via _halt
os.remove(guard.HALT_PATH)  # web resume, another process
check(guard.halted() and not entry_allowed(), "restart case: flag still set until the poll")
rec._sync_halt_flag(0)
check(not guard.halted() and entry_allowed(),
      "restart case: poll sees the file gone → flag released, entries allowed")

# (2) the reconciler trips its own HALT, then the web resume removes the file
reset()
rnd(0)
rnd(60, order_okx.OKXError("50111", "Invalid OK-ACCESS-KEY", "p"))
check(os.path.exists(guard.HALT_PATH) and rec._halt_file_seen, "own trip wrote the file, marked seen")
os.remove(guard.HALT_PATH)  # removed before any poll saw it — _halt marked it itself
check(guard.halted() and not entry_allowed(), "own trip: flag still set until the poll")
rec._sync_halt_flag(0)
check(not guard.halted() and entry_allowed(), "own trip: released, entries allowed")

# (3) trip_halt sets the flag but the file write fails (full disk)
reset()
rnd(0)
_real_replace = os.replace


def _enospc(*a, **k):
    raise OSError(28, "No space left on device")


os.replace = _enospc
try:
    out = rnd(60, order_okx.OKXError("50111", "Invalid OK-ACCESS-KEY", "p"))
finally:
    os.replace = _real_replace
check(isinstance(out, OSError) and not os.path.exists(guard.HALT_PATH)
      and not rec._halt_file_seen, "full disk: write failed, file never seen")
for _ in range(3):
    rec._sync_halt_flag(0)
check(guard.halted() and not entry_allowed(), "full disk: never released, entries still refused")
if os.path.exists(guard.HALT_PATH + ".tmp"):
    os.remove(guard.HALT_PATH + ".tmp")
guard.clear_halt("test")

# 3.4 an existing HALT is never cleared by recovery
reset()
rnd(0)
guard.trip_halt("user request", "user")
rnd(60, busy)
rnd(360)
check(guard.halted() and guard.halt_info()["source"] == "user", "recovery leaves a user HALT alone")

# 3.5 3a: empty read at a trigger (venue without an account id → only 3a). Trusted only as the 3rd empty
# read in a row, 60 s or more after the first; each earlier one skips the round and wakes the loop 30 s later
spot_flat = {"ETHUSDT@spot": {"side": None, "size": 0.0}}


def empties(*ats):
    """One round per time, each reading an empty account; what the guard counts after the last."""
    out = [rnd(t, spot_flat) for t in ats]
    check(set(out) == {"skip"}, f"empty reads at {ats}: every round skipped")
    return rec._account_guard.get("empty_seen")


reset(venue="binance")
rec._entry_wake_at = None
seen = empties(1000)
check(seen == {"venue": "binance", "since": 1000, "last": 1000, "reads": 1} and not guard.halted() and not sent
      and json.load(open(rec.ACCOUNT_GUARD_PATH))["empty_seen"] == seen and rec._entry_wake_at == 1030,
      f"1st empty read: no HALT, nothing said, counted on disk, read again in 30 s ({seen}, {rec._entry_wake_at})")
rec._entry_wake_at = None
check(empties(1030)["reads"] == 2 and not guard.halted() and rec._entry_wake_at == 1060, "2nd: the same")
check(empties(1050)["reads"] == 3 and not guard.halted(), "3rd, 50 s after the first: not trusted yet")
check(empties(1061) is None and guard.halted() and "read back empty" in guard.halt_info()["reason"]
      and rec._account_guard["pending"]["reason"] == guard.halt_info()["reason"],
      "still empty 61 s after the first: HALT, the same reason as ever")
check(rnd(1120, spot_flat) == "skip" and not sent, f"held while HALT stands, no machine Telegram ({sent})")
ext_clear()
check(rnd(1180, spot_flat) == "ok" and not rec._account_guard.get("pending"),
      "user clearing HALT confirms — the stale snapshot does not re-trip")
reset(venue="binance")
empties(0, 70)
check(not guard.halted(), "two empty reads 70 s apart: only two")
# read at the heartbeat alone (the 30 s wake lost to a busy loop): counted all the same
reset(venue="binance")
empties(0, 301, 602)
check(guard.halted(), "empty at 0, 301 and 602 s: in a row at the 5-minute heartbeat too → HALT")
reset(venue="binance")
empties(0, 700, 1400)
check(guard.halted(), "…and at 700 s apart: judged from the last empty read, not from the first")
reset(venue="binance")
check(empties(0, 30, 3630)["reads"] == 1 and not guard.halted(),
      "an empty read an hour after the last one (idle, stopped): the count starts over")
check(rec.EMPTY_GAP_S >= 2 * rec.RECONCILE_EVERY_S, "two heartbeats fit inside the gap that still counts")
from lib.execute import _EMPTY_SEEN_MAX_S  # noqa: E402

check(_EMPTY_SEEN_MAX_S == rec.EMPTY_GAP_S, "a running entry stops waiting when the count itself is over")
reset(venue="binance")
empties(0, 30)
check(rnd(60) == "ok" and not guard.halted() and "empty_seen" not in rec._account_guard
      and "empty_seen" not in json.load(open(rec.ACCOUNT_GUARD_PATH)), "the positions are back: trades on, count gone")
check(rnd(90, spot_flat) == "ok", "…and that read passed the guard: a later round is no trigger")
reset(venue="binance")
empties(0, 30)
rec._account_guard, rec._guard_due = rec._load_account_guard(), True
empties(61)
check(guard.halted(), "a reconciler restarted in between keeps the count")
reset(venue="binance")
empties(0, 30)
guard.trip_halt("user request", "user")
rnd(45, spot_flat)
check("empty_seen" not in rec._account_guard and guard.halt_info()["source"] == "user", "someone else's HALT drops the count")
reset(venue="binance")
rec._save_account_guard({"empty_seen": {"venue": "okx", "since": 0, "last": 50, "reads": 2}})
check(empties(100)["reads"] == 1 and not guard.halted(), "another venue's count does not carry over")
reset(venue="binance")
rec._save_account_guard({"empty_seen": {"venue": "binance", "since": "x"}})
check(empties(100)["reads"] == 1 and not guard.halted(), "a count that does not read starts over")
reset(venue="binance")
ENV["BINANCE_API_KEY"] = "bin-1"
empties(0, 30)
ENV["BINANCE_API_KEY"] = "bin-2"
check(empties(61)["reads"] == 1 and not guard.halted(), "a key change drops the count: the old key's reads say nothing")
# …and a bind that found another account while the count stands (runtime `bind_reset`, on disk only) is not lost
# with it: the key change must end in that account's own trip
reset(venue="binance")
empties(0, 30)
json.dump({**json.load(open(rec.ACCOUNT_GUARD_PATH)), "bind_reset": {"venue": "binance", "at": 1}},
          open(rec.ACCOUNT_GUARD_PATH, "w"))
ENV["BINANCE_API_KEY"] = "bin-3"
rnd(45, RuntimeError("no answer"))
kept_ = json.load(open(rec.ACCOUNT_GUARD_PATH))
rnd(61)
check(kept_.get("bind_reset") == {"venue": "binance", "at": 1} and "empty_seen" not in kept_
      and "another binance account" in rec._account_guard.get("pending", {}).get("reason", "")
      and "bind_reset" not in json.load(open(rec.ACCOUNT_GUARD_PATH)),
      f"a bind to another account in the middle of the count: its mark stays for the next good read, "
      f"which trips on it ({kept_}, {rec._account_guard})")
del ENV["BINANCE_API_KEY"]
# a mark the round did not take (another venue's) outlives the guard's save
reset(venue="binance")
json.dump({"bind_reset": {"venue": "okx", "at": 1}}, open(rec.ACCOUNT_GUARD_PATH, "w"))
empties(0)
kept_ = json.load(open(rec.ACCOUNT_GUARD_PATH))
check(kept_.get("bind_reset") == {"venue": "okx", "at": 1} and kept_["empty_seen"]["reads"] == 1,
      f"another venue's bind mark is not dropped by a round that never read it ({kept_})")
state_, why_, fresh_ = rec.account_guard_decide({"empty_seen": {"venue": "okx", "since": 0, "last": 90, "reads": 2}}, "okx", "B",
                                                POS, TARGET, {}, False, reset_reason="another okx account", now=100)
check(fresh_ and state_["pending"]["reason"] == "another okx account" and "empty_seen" not in state_,
      "an account change over a count: its own trip, the count dropped")
# after an outage: an empty read not trusted yet neither says trading resumed nor swallows it
reset(venue="binance")
rnd(0)
for t in range(60, 60 + 1860, 300):
    rnd(t, busy)
check([p for t, p in emitted if t == "exchange_unreachable"], "(outage announced)")
empties(2000)
check(rec._recovered_pending and not [p for t, p in emitted if t == "exchange_recovered"], "empty right after an outage: not resumed yet")
check(rnd(2030) == "ok" and len([p for t, p in emitted if t == "exchange_recovered"]) == 1, "…the next good read says it once")
reset(venue="binance")
snapshot({})
check(rnd(0, {}) == "ok" and not guard.halted(), "empty snapshot + empty read → no trip")
reset(venue="binance")
rnd(0)
rnd(60, {})
check(not guard.halted(), "empty read on a NON-trigger round is not checked")

# 3.6 3b: account id changes at a key-change trigger
reset()
rnd(0)
check(rec._account_guard == {"venue": "okx", "account_id": "A"}, "account id seeded")
calls = S["acct_calls"]
S["acct"] = "B"
rnd(60)
check(S["acct_calls"] == calls and not guard.halted(),
      "no trigger → account id not read, nothing trips")
ENV["OKX_API_KEY"], ENV["OKX_SECRET_KEY"] = "key-B", "sekret-B"
check(rnd(120) == "skip" and guard.halted()
      and "another okx account is bound" in guard.halt_info()["reason"],
      "key change + new account → HALT")
_seed = json.load(open("manager/ledger_seed.json"))
check("okx" in _seed.get("venue_reset", {}) and _seed["venue_account"]["okx"]["id"] == "B",
      "…and the okx book is reset at detection, account B recorded — before any resume")
raw = open(rec.ACCOUNT_GUARD_PATH).read() + open("manager/ledger_seed.json").read()
check("key-B" not in raw and "sekret-B" not in raw, "raw keys never reach the state files")
check("another okx account" in rec._load_account_guard().get("pending", {}).get("reason", ""),
      "pending survives a restart")
check(rnd(420) == "skip", "held while HALT stands")
ext_clear()
check(rnd(480) == "ok" and rec._account_guard == {"venue": "okx", "account_id": "B"},
      "user clearing HALT resumes on account B")
check(json.load(open("manager/ledger_seed.json"))["venue_reset"] == _seed["venue_reset"],
      "the resume confirms nothing about the book: no second reset, no old book back")
ENV["OKX_API_KEY"], ENV["OKX_SECRET_KEY"] = "key-B2", "sekret-B2"
check(rnd(500) == "ok" and not guard.halted()
      and json.load(open("manager/ledger_seed.json"))["venue_reset"] == _seed["venue_reset"],
      "key rotation on the same account (id B) keeps the book, no HALT")
ENV["BLAVE_API_KEY"] = "blave-rotated"
calls = S["acct_calls"]
rnd(540)
check(S["acct_calls"] == calls, "a BLAVE_* key change is not a venue key change")

# 3.7 the account-id read is fail-soft: never a strike, a halt or a hold
reset()
S["acct"] = order_okx.OKXError("50120", "API key has no permission", "p")
check(rnd(0) == "ok" and not guard.halted() and not rec._guard_due
      and rec._consecutive_failures == 0,
      "account-id unreadable with an EMPTY book → round proceeds, no halt, trigger cleared")
S["acct"] = order_okx.OKXError("50013", "busy", "p")
ENV["OKX_API_KEY"] = "key-C"
check(rnd(60) == "ok" and not rec._guard_due, "account-id read transient → round proceeds")
S["acct"] = None
ENV["OKX_API_KEY"] = "key-D"
check(rnd(120) == "ok" and not guard.halted(), "no id returned → 3b skipped, round proceeds")
S["acct"] = order_okx.OKXError("50120", "perm", "p")
ENV["OKX_API_KEY"] = "key-E"
rnd(180, {})
rnd(210, {})
check(rnd(241, {}) == "skip" and "read back empty" in guard.halt_info()["reason"],
      "3a still runs when the account-id read fails")

# 3.7b an unreadable id after a key change, with the bot's book open on the venue:
# nobody can tell whose account this is — HALT once, hold every round, never guess
def seed_open_book():
    os.makedirs("manager", exist_ok=True)
    with open("manager/ledger_seed.json", "w") as f:
        json.dump({"seeded_at": "2026-01-01T00:00:00", "own_only_basis": 1, "symbols": {
            "okx|BTCUSDT": {"size": 100.0, "qty": 0.001, "ts": "2026-01-01T00:00:00",
                            "venue": "okx"}}}, f)


reset()
seed_open_book()
check(rnd(0) == "ok" and json.load(open("manager/ledger_seed.json"))["venue_account"]["okx"]["id"]
      == "A", "open book, first id read → recorded as the book's account")
S["acct"] = order_okx.OKXError("50120", "API key has no permission", "p")
ENV["OKX_API_KEY"] = "key-H"
check(rnd(60) == "skip" and guard.halted()
      and "could not be read" in guard.halt_info()["reason"]
      and rec._account_guard.get("book_hold", {}).get("venue") == "okx",
      "key change + id unreadable + open book → HALT with the reason, round held")
check(rnd(120) == "skip", "held on the next round too")
ext_clear()
check(rnd(180) == "skip" and guard.halted() and "could not be read" in guard.halt_info()["reason"],
      "clearing HALT does not release the hold: the next round re-HALTs with the hold's reason")
check(rnd(200) == "skip" and len(sent) == 1 and "could not be read" in sent[0],
      f"…told once by the machine: the platform may see paused before and after ({sent})")
S["acct"] = "A"
check(rnd(240) == "ok" and not rec._account_guard.get("book_hold")
      and "okx" not in json.load(open("manager/ledger_seed.json")).get("venue_reset", {}),
      "id readable again and the same → hold released, book kept")
ext_clear()  # the user's 啟動下單, once the question is gone
S["acct"] = order_okx.OKXError("50120", "perm", "p")
rec._guard_due = True  # a restart, same key
check(rnd(300) == "ok" and not guard.halted(),
      "restart with the same key: an unreadable id holds nothing (one key = one account)")
S["acct"] = order_okx.OKXError("50013", "busy", "p")
ENV["OKX_API_KEY"] = "key-I"
check(rnd(360) == "skip" and not guard.halted(),
      "key change + TRANSIENT id error + open book → round held, no HALT")
S["acct"] = "B"
check(rnd(420) == "skip" and "another okx account" in guard.halt_info()["reason"]
      and "okx" in json.load(open("manager/ledger_seed.json")).get("venue_reset", {}),
      "…and when it reads another account, that book is reset and HALT says so")

# 3.7c the first check after this lib lands, on a key that cannot read the id, with the
# bot's book open: taken as this key's (as a readable id would be) — no upgrade HALT;
# the strict hold starts at the next key change
reset()
seed_open_book()
S["acct"] = order_okx.OKXError("50120", "API key has no permission", "p")
check(rnd(0) == "ok" and not guard.halted()
      and json.load(open("manager/ledger_seed.json"))["venue_account"]["okx"]["id"] is None,
      "upgrade, id unreadable, open book: recorded against this key, trading goes on")
ENV["OKX_API_KEY"] = "key-J"
check(rnd(60) == "skip" and guard.halted() and "could not be read" in guard.halt_info()["reason"],
      "…and a later key change with the id still unreadable holds")
S["acct"] = "A"
hold = rec._account_guard.get("book_hold", {})
check(rnd(120) == "skip" and "recorded under a key whose account id could not be read"
      in rec._account_guard.get("book_hold", {}).get("reason", "")
      and hold.get("ask") and rec._account_guard["book_hold"]["since"] == hold.get("since"),
      "…an id that reads now cannot be matched to a book built without one: still held, "
      "the question keeps its `since`")
from lib import portfolio as _pf  # noqa: E402
check(_pf.book_account_confirm("okx", True, env=dict(ENV)) == "kept"
      and rnd(180) == "ok" and not rec._account_guard.get("book_hold"),
      "the user answers 'same': the next round trades on with the book, the hold is gone")
check(json.load(open("manager/ledger_seed.json"))["venue_account"]["okx"]["id"] == "A",
      "…and the id that now reads is the book's, so the next key change decides itself")
ext_clear()

# 3.7d a network-class id-read failure after a key change, over an open book, holds
# silently only ~10 minutes: then it asks and HALTs like an unreadable one (D6 #5)
reset()
seed_open_book()
rnd(0)
S["acct"] = order_okx.OKXError("50013", "busy", "p")
ENV["OKX_API_KEY"] = "key-T"
check(rnd(60) == "skip" and not guard.halted() and rnd(360) == "skip" and not guard.halted()
      and not rec._account_guard["book_hold"]["ask"],
      "transient id errors: held, no HALT, nothing asked — for now")
check(rnd(660) == "skip" and guard.halted() and rec._account_guard["book_hold"]["ask"]
      and "failed for 10 minutes" in guard.halt_info()["reason"],
      "…10 minutes / 3 rounds of them: HALT and the report asks — never 執行中 over a dead venue")
check(rnd(700) == "skip" and rec._account_guard["book_hold"]["ask"], "…and it keeps asking")

# 3.7e a bind that found another account (runtime marker `bind_reset`) goes through the
# same account-changed path: pending trip, HALT re-sent with the notice (D6 #3)
from lib import portfolio as _pf2  # noqa: E402
reset()
rnd(0)
guard.trip_halt(_pf2.account_changed_reason("okx"), "reconciler")
rec._sync_halt_flag(os.path.getmtime(guard.HALT_PATH))
json.dump({**rec._account_guard, "bind_reset": {"venue": "okx", "at": 1}}, open(rec.ACCOUNT_GUARD_PATH, "w"))
rec._guard_due = True
del sent[:]
check(rnd(60) == "skip" and guard.halted()
      and "no longer manages the positions it opened" in guard.halt_info()["reason"]
      and "another okx account" in rec._account_guard.get("pending", {}).get("reason", "")
      and not sent
      and "bind_reset" not in json.load(open(rec.ACCOUNT_GUARD_PATH)),
      f"bind marker: pending trip, the HALT (source reconciler, this reason) IS the notice — "
      f"the platform's halt event carries it; no machine Telegram beside it ({sent})")
check(rnd(120) == "skip", "…held until the user's 啟動下單")
ext_clear()
check(rnd(180) == "ok", "…which resumes on the new account")
reset()
rnd(0)
json.dump({**rec._account_guard, "bind_reset": {"venue": "okx", "at": 1, "acked": True}},
          open(rec.ACCOUNT_GUARD_PATH, "w"))
rec._guard_due = True
del sent[:]
check(rnd(60) == "ok" and not guard.halted() and not sent
      and "bind_reset" not in json.load(open(rec.ACCOUNT_GUARD_PATH)),
      "…a marker the user already started over: the bind's HALT was the notice — no second "
      "HALT, no second notice, trading goes on")
reset()
rnd(0)
S["acct"] = "B"
ENV["OKX_API_KEY"] = "key-R"
check(rnd(60) == "skip" and guard.halted() and not sent
      and "no longer manages" in guard.halt_info()["reason"],
      "the reconciler finding the change itself: same — HALT with the reason, no machine Telegram")

# 3.8 3a stays quiet under a HALT the user already set (全部平倉: the account
# empties under a flatten HALT while last_reconcile.json is pre-flatten)
reset(venue="binance")
guard.trip_halt("close all positions", "flatten")
rec._sync_halt_flag(os.path.getmtime(guard.HALT_PATH))
check(rnd(0, {}) == "ok" and guard.halt_info()["source"] == "flatten"
      and not rec._account_guard.get("pending") and not sent,
      "flatten HALT + stale snapshot + empty read → no 3a, the user's HALT untouched")

# 3.9 a retrip never overwrites someone else's HALT; it may rewrite our own
reset()
rnd(0)  # seeds A
guard.trip_halt("user request", "web")
S["acct"] = "Z"
ENV["OKX_API_KEY"] = "key-F"
check(rnd(60) == "skip" and guard.halt_info()["source"] == "web"
      and guard.halt_info()["reason"] == "user request"
      and "another okx account" in rec._account_guard.get("pending", {}).get("reason", ""),
      "account change under the user's HALT → held; that HALT keeps source web")
check(sent and "resuming confirms this account" in sent[-1], "…and the user is told why")
ext_clear()
check(rnd(120) == "ok" and rec._account_guard.get("account_id") == "Z", "resume confirms Z")
reset()
rnd(0)
rnd(60, order_okx.OKXError("50111", "Invalid OK-ACCESS-KEY", "p"))  # our own HALT
S["acct"] = "Y"
ENV["OKX_API_KEY"] = "key-G"
check(rnd(120) == "skip" and guard.halt_info()["source"] == "reconciler"
      and "another okx account" in guard.halt_info()["reason"],
      "the reconciler's own HALT is re-tripped with the account reason")
check(len(sent) == 1 and "another okx account" in sent[0],
      f"…and the machine says the new reason: the platform sends nothing from paused to paused ({sent})")
reset()
seed_open_book()
rnd(0)
rnd(60, order_okx.OKXError("50111", "Invalid OK-ACCESS-KEY", "p"))  # our own HALT
S["acct"] = order_okx.OKXError("50120", "perm", "p")
ENV["OKX_API_KEY"] = "key-J"
check(rnd(120) == "skip" and "could not be read" in guard.halt_info()["reason"]
      and len(sent) == 1 and "could not be read" in sent[0],
      f"the same for an account id that cannot be read over our own HALT ({sent})")
rnd(180)
check(len(sent) == 1, f"…once ({sent})")

# 3.10 a transient or an unknown error is an outage, a credential error is not; no "resumes by itself"
# while halted (Wei 12-15: unknown joined the outage clock when it stopped halting)
reset()
rnd(0)
rnd(60, order_okx.OKXError("50111", "Invalid OK-ACCESS-KEY", "p"))
check(rec._outage["since"] is None and not os.path.exists(rec.OUTAGE_PATH),
      "credential error does not start the outage clock")
rnd(120, weird)
check(rec._outage["since"] == 120 and rec._outage["kind"] == "unknown",
      "unknown error starts it (it no longer halts, so it is what the page reports)")
for t in range(180, 2400, 300):
    rnd(t, busy)
check(rec._outage["since"] == 120 and rec._outage["kind"] == "transient"
      and not [e for e in emitted if e[0] == "exchange_unreachable"],
      "outage under a HALT: clock runs on, kind follows the latest failure, no exchange_unreachable")

# 3.11 restart mid-outage: the clock and the announcement survive
reset()
rnd(0)
for t in (60, 360, 660, 960):
    rnd(t, busy)
rec._outage = rec._load_outage(now=1000)  # watchdog restart
check(rec._outage["since"] == 60 and not rec._outage["announced"],
      "restart before 30 min keeps the outage start")
for t in (1260, 1560, 1860):
    rnd(t, busy)
rec._outage = rec._load_outage(now=1900)  # restart again, after the event
check(rec._outage["announced"], "the announcement is persisted")
rnd(2160, busy)
ups = [p for t, p in emitted if t == "exchange_unreachable"]
check(ups == [{"venue": "okx", "minutes": 30, "code": "50001", "kind": "transient"}],
      f"exchange_unreachable once across restarts: {ups}")
rnd(2400)
downs = [p for t, p in emitted if t == "exchange_recovered"]
check(downs == [{"gated": True, "venue": "okx", "minutes": 39}] and not os.path.exists(rec.OUTAGE_PATH),
      f"exchange_recovered after a restart, state file removed: {downs}")
reset()
rnd(0)
rnd(60, busy)
check(rec._load_outage(now=60 + rec.OUTAGE_STALE_S + 1)["since"] is None,
      "a saved outage older than OUTAGE_STALE_S is dropped at load")

# 3.12 an account lib whose update skipped lib/venue_errors.py still works
import importlib.util  # noqa: E402
import lib as _libpkg  # noqa: E402

_hidden = sys.modules.pop("lib.venue_errors")
delattr(_libpkg, "venue_errors")
sys.modules["lib.venue_errors"] = None  # import now raises ImportError
try:
    _spec = importlib.util.spec_from_file_location(
        "account_okx_no_verr", os.path.join(ROOT, "lib", "account_okx.py"))
    _bare = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_bare)
finally:
    sys.modules["lib.venue_errors"] = _hidden
    _libpkg.venue_errors = _hidden
_reply["r"] = (200, {"code": "50001", "msg": "busy"})
try:
    _bare.get_positions(ENVS[account_okx])
    err = None
except Exception as e:
    err = e
check(_bare.venue_errors is None and str(err).startswith("OKX error 50001")
      and _bare.classify(err) is None and rec._classify(None, err) == U,
      "no venue_errors: the lib imports, raises its usual message, classify → None → unknown")

# 3.13 reconcile level: a skipped round never reaches place_order_fn
from lib import portfolio  # noqa: E402

portfolio.aggregate_portfolio = lambda: {
    "BTCUSDT": {"side": "long", "size": 100.0, "exchange": "okx", "asset_spec": None,
                "market": "swap", "contributors": [], "gated": False}}
placed = []


def spy(symbol, signed_diff, asset_spec=None, reduce_only=False, exchange=None,
        contributors=None):
    placed.append((symbol, round(signed_diff, 2), reduce_only))
    return False


def recon(now, nxt=None):
    S["next"] = nxt
    del placed[:]
    try:
        portfolio.reconcile(get_positions_fn=lambda: rec._get_positions_guarded(now=now),
                            place_order_fn=spy, threshold=10)
        return "ok"
    except rec.ReadSkipped:
        return "skip"


reset()
rnd(0)
check(recon(60, {}) == "ok" and placed == [("BTCUSDT", 100.0, False)],
      f"control: a good round places the entry {placed}")
check(recon(360, busy) == "skip" and placed == [], "transient round: place_order_fn never called")
ETH = {"ETHUSDT": {"side": "long", "size": 50.0}}
guard.trip_halt("user request", "web")
rec._sync_halt_flag(os.path.getmtime(guard.HALT_PATH))
check(recon(660, ETH) == "ok" and placed == [],
      f"under a plain HALT (a full freeze) not even the reduce leg goes out {placed}")
rec._save_account_guard({"venue": "okx", "account_id": "A", "pending": {
    "reason": "exchange account changed", "venue": "okx", "account_id": "B"}})
check(recon(960, ETH) == "skip" and placed == [],
      "pending account-guard trip: not even the reduce leg reaches place_order_fn")

# the empty reads not trusted yet, through a whole round: nothing placed, and the snapshot they are compared
# with is not overwritten — or the 3rd would find an empty one and never trip
reset()
rec._guard_due = True
snap_before = open("manager/last_reconcile.json", "rb").read()
outs = []
for t in (1000, 1030):
    outs.append((recon(t, {}), list(placed)))
check(outs == [("skip", []), ("skip", [])] and not guard.halted()
      and open("manager/last_reconcile.json", "rb").read() == snap_before,
      f"empty reads 1 and 2: nothing placed, last_reconcile.json untouched ({outs})")
check(recon(1061, {}) == "skip" and placed == [] and guard.halted() and "read back empty" in guard.halt_info()["reason"],
      "…the 3rd still sees what was held, and trips")
guard.clear_halt("test")

# 3.15 close-all's kick: the file the flatten touches is a watched mtime, and the
# round it triggers under the flatten's HALT re-reads the actuals into the
# snapshot and places nothing (29026 2026-09-24: the positions sold at 03:51:41
# read as held until the 03:56:42 heartbeat)
from lib.execute import _touch_kick  # noqa: E402

reset()
rnd(0)
snapshot(POS)
before = rec._active_state_mtimes()
_touch_kick()
after = rec._active_state_mtimes()
check(after["__execution__"] != before["__execution__"],
      "state/execution/kick is a watched mtime: the round follows within one poll")
guard.trip_halt("close all positions", "flatten")
rec._sync_halt_flag(os.path.getmtime(guard.HALT_PATH))
check(recon(60, {}) == "ok" and placed == [],
      f"that round under the flatten HALT places nothing ({placed})")
_snap = json.load(open("manager/last_reconcile.json"))
check(_snap["actual"] == {} and _snap.get("target", {}).get("BTCUSDT", {}).get("size") == 100.0,
      f"…and rewrites the snapshot with the empty actuals, target untouched ({_snap['actual']})")
guard.clear_halt("test")

# 3.16 a HALT tripped INSIDE the read (lib/account_bitget: a Bitget account switch whose
# legs do not match trips it and returns the rows, no error): that same round sends nothing
reset()
rnd(0)
_tg = []
_real_tg = rec.send_telegram
rec.send_telegram = _tg.append


def _read_trips(now):
    def fn():
        S["next"] = {}
        guard.trip_halt("[bitget_account_mode_mismatch] x", "reconciler", mismatch={"kind": "bitget_mode_mismatch"})
        return rec._get_positions_guarded(now=now)
    return fn


del placed[:]
portfolio.reconcile(get_positions_fn=_read_trips(60), place_order_fn=spy, threshold=10)
rec.send_telegram = _real_tg
check(placed == [] and not _tg and json.load(open(guard.HALT_PATH))["mismatch"] == {"kind": "bitget_mode_mismatch"},
      f"HALT tripped inside the read: that round places nothing, no machine Telegram, HALT keeps its fields ({placed}, {_tg})")
guard.clear_halt("test")

# 3.14 the main loop releases a cleared HALT BEFORE it reconciles
_src = open(os.path.join(ROOT, "manager", "reconciler.py"), encoding="utf-8").read()
_main = _src[_src.index("if __name__ == '__main__':"):]
check(0 <= _main.find("_sync_halt_flag(current_mtimes") < _main.find("orders = reconcile("),
      "main loop: _sync_halt_flag runs before reconcile() on every poll")

print(f"\ncheck_reconciler_autohalt: {'PASS' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
