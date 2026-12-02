"""A baseline write never drops the account the book belongs to — OKX, Binance, Bitunix. No network.

The seed's `venue_account` (lib.portfolio.book_account_check) is how a key of ANOTHER exchange account
is told apart: that venue's book resets and the reconciler HALTs. Two writers rewrote the seed from
scratch and dropped it, so the next key for another account read as "no record" — no reset, no HALT,
and the old book traded on the new account (offline Bitunix run 2026-12-02: it sold the new account's
own 0.0002):
  ① lib.portfolio._auto_baseline, the first round of a machine whose account id was read before the
     baseline existed (a fresh reconciler: the id is read once, at start);
  ② runtime command_listener._write_fresh_ledger_seed, the first amounts save after a bind recorded
     the id.
An earlier unbind's `venue_reset` is kept by both as well (a parked order sent before it is never booked),
and by ③ lib seed_ledger (a hand re-seed). A seed the runtime cannot read (locked) fails the save.
Each venue: the id is recorded, the baseline is written, the bot fills 0.0002, a key of another account
arrives → 'reset', the book is empty, and the reconciler's guard HALTs.

Same case end to end on the Bitunix fake exchange: tests/check_bitunix_position_source.py ④ account_fresh
(branch test/bitunix-exec-live) — take it off KNOWN_BUG there once this lands.

Run: cd blave-agent && .venv/bin/python tests/check_baseline_keeps_venue_account.py
"""
import json
import os
import shutil
import socket
import sys
import tempfile
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="baseline-acct-")
WS = os.path.join(BASE, "workspace")
os.makedirs(WS)
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
os.chdir(WS)


def _no_network(*a, **k):
    raise OSError("no network in this test")


socket.socket.connect = _no_network

import command_listener as cl  # noqa: E402
from lib import account_binance, account_bitunix, account_okx, guard  # noqa: E402
from lib import portfolio as pf  # noqa: E402
from manager import reconciler as rec  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


VENUES = {
    "okx": (account_okx, {"OKX_PASSPHRASE": "p"}),
    "binance": (account_binance, {}),
    "bitunix": (account_bitunix, {}),
}
UIDS = {"key-1": "111", "key-2": "222"}


def env_for(venue, key):
    return {f"{venue.upper()}_API_KEY": key, f"{venue.upper()}_SECRET_KEY": "s-" + key,
            **VENUES[venue][1]}


def bind_env(venue, key):
    env = env_for(venue, key)
    with open(".env", "w") as f:
        f.write("".join(f"{k}={v}\n" for k, v in env.items()))
    return env


def fresh():
    for d in ("manager", "state"):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    pf._baseline_seen = None


def seed():
    return json.load(open(pf._LEDGER_SEED_PATH))


EARLIER_RESET = {"gateio": "2026-01-01T00:00:00"}


def unbound_earlier():
    """Another venue was unbound before the baseline: its venue_reset must stay too."""
    s = seed()
    s["venue_reset"] = dict(EARLIER_RESET)
    json.dump(s, open(pf._LEDGER_SEED_PATH, "w"))


def bot_fill(venue, qty):
    with open(pf._ORDERS_LOG_PATH, "a") as f:
        f.write(json.dumps({"ts": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(), "symbol": "BTCUSDT", "exchange": venue,
                            "legs": [{"signed_diff": 20.0, "signed_qty": qty}]}) + "\n")


def book(venue):
    return float((pf.ledger_positions(venue).get("BTCUSDT") or {}).get("qty") or 0)


def another_account(venue, how):
    """Key 2 (account 222) arrives; returns the verdict and what the reconciler guard does."""
    bot_fill(venue, 0.0002)
    ok_book = book(venue)
    env = bind_env(venue, "key-2")
    verdict, _ = pf.book_account_check(env, venue)
    reason = pf.account_changed_reason(venue) if verdict == "reset" else None
    _, halt, _ = rec.account_guard_decide({}, venue, "222", {}, {}, {}, False, reset_reason=reason)
    check(ok_book == 0.0002, f"{venue} {how}: the bot holds 0.0002 on account 111", ok_book)
    check(verdict == "reset", f"{venue} {how}: a key of another account resets the book", verdict)
    check(book(venue) == 0, f"{venue} {how}: the old 0.0002 is not on the new account's book", book(venue))
    check(halt and "another" in halt, f"{venue} {how}: the reconciler HALTs", halt)


for venue, (mod, _) in VENUES.items():
    mod.get_account_id = lambda env, v=venue: UIDS[env[f"{v.upper()}_API_KEY"]]

    # ① the reconciler reads the id, then its first round writes the baseline
    fresh()
    open("manager/portfolio_config.json", "w").write("{}")
    env = bind_env(venue, "key-1")
    check(pf.book_account_check(env, venue)[0] == "ok"
          and seed()["venue_account"][venue]["id"] == "111", f"{venue} ①: account 111 recorded")
    unbound_earlier()
    first = pf._auto_baseline({}, {}, {})
    written = pf._auto_baseline({}, {}, {})
    check(first and first["reason"] == "confirming" and written is None and pf.book_ready({}),
          f"{venue} ①: the baseline is written on the second matching read", (first, written))
    check((seed().get("venue_account") or {}).get(venue, {}).get("id") == "111",
          f"{venue} ①: the baseline keeps account 111", seed().get("venue_account"))
    check(seed().get("venue_reset") == EARLIER_RESET, f"{venue} ①: …and the earlier unbind's reset",
          seed().get("venue_reset"))
    another_account(venue, "①")

    # ② the bind records the id, then the first amounts save writes a fresh seed
    fresh()
    env = bind_env(venue, "key-1")
    pf.book_account_check(env, venue)
    unbound_earlier()
    check(not cl._ledger_seeded() and not cl._traded_on_a_real_venue(),
          f"{venue} ②: a just-bound machine gets the runtime's fresh baseline")
    cfg = cl._fresh_portfolio_config()
    open("manager/portfolio_config.json", "w").write(json.dumps(cfg))
    check(cfg.get("self_ledger") is True and seed().get("seeded_at")
          and (seed().get("venue_account") or {}).get(venue, {}).get("id") == "111",
          f"{venue} ②: the fresh baseline keeps account 111", seed())
    check(seed().get("venue_reset") == EARLIER_RESET, f"{venue} ②: …and the earlier unbind's reset",
          seed().get("venue_reset"))
    another_account(venue, "②")

    # ③ a hand re-seed (lib seed_ledger) keeps both too
    fresh()
    env = bind_env(venue, "key-1")
    pf.book_account_check(env, venue)
    unbound_earlier()
    pf.seed_ledger(lambda: {}, venue=venue)
    check((seed().get("venue_account") or {}).get(venue, {}).get("id") == "111"
          and seed().get("venue_reset") == EARLIER_RESET,
          f"{venue} ③: seed_ledger keeps account 111 and the earlier reset", seed())

# ② with the seed locked (Windows): the save fails, the bind's record is never written over
fresh()
env = bind_env("okx", "key-1")
pf.book_account_check(env, "okx")
before = open(pf._LEDGER_SEED_PATH).read()
_real_load = cl.atomic_file.load_json


def _locked(path, **kw):
    if path.endswith("ledger_seed.json"):
        raise PermissionError(13, "locked")
    return _real_load(path, **kw)


cl.atomic_file.load_json = _locked
try:
    cl._fresh_portfolio_config()
    err = None
except RuntimeError as e:
    err = str(e)
finally:
    cl.atomic_file.load_json = _real_load
check(err and err.startswith("SAVE_FAILED") and open(pf._LEDGER_SEED_PATH).read() == before,
      "② seed locked: SAVE_FAILED, the seed untouched", err)

check(not guard.halted(), "nothing here trips a real HALT")
shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{'ALL OK' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
