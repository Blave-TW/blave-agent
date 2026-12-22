"""trade_accounts names a TW broker's account by its owner (measured on uid 29026, 2026-12-22): 永豐 / 群益 / 統一 keep
fixed key names in .env, so an added one (`sinopac__a5`) was reported unbound beside a phantom `sinopac`.

For each of the three:
  1  crypto first, the broker added after: two rows, both bound, the broker's own read on its row, no bare row
  2  the broker bound first (bare id), crypto added after: the bare id stays its account
  3  crypto gone, only the added broker left: still reported, under its id
  4  an unbound older row lingers: the newest is bound, the older is not
  5  a hand-written <BROKER>__A3_* pair is no account
  6  the broker alone, listed or not, is a one-account machine: no trade_accounts (and the report's `venues`,
     save_routing and close_unbind_manual keep the bare id: routes and the unbind match on it)
Every case: reporter = lib/accounts.accounts() = command_listener._account_rows(), which are bound.
  7  odd-lot-era 永豐 keys (dormant) beside two crypto accounts: no row

Run: cd blave-agent && .venv/bin/python tests/check_tw_owner_bound.py
"""
import json
import os
import shutil
import socket
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="tw-owner-bound-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "strategies"):
    os.makedirs(os.path.join(WS, d))
os.symlink(os.path.join(ROOT, "lib"), os.path.join(WS, "lib"))
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_HOME": BASE,
                   "BLAVECLAW_HOME": BASE})
for k in ("BLAVE_ACCOUNT", "BLAVE_AGENT_LOCAL"):
    os.environ.pop(k, None)
sys.path[:0] = [os.path.join(ROOT, "runtime"), WS]
os.chdir(WS)
socket.socket.connect = lambda *a, **k: (_ for _ in ()).throw(OSError("no network"))

import command_listener as cl  # noqa: E402
import portfolio_reporter as pr  # noqa: E402
import save_routing  # noqa: E402
from lib import accounts  # noqa: E402

KEYS = {
    "sinopac": "sinopac_api_key=x\nsinopac_secret_key=x\n",
    "capital": "capital_api_key=\ncapital_password=x\n",
    "president": "president_account=x\npresident_password=x\n",
}
BIN, BIN2 = "BINANCE_API_KEY=k\nBINANCE_SECRET_KEY=s\n", "BINANCE__A2_API_KEY=k2\nBINANCE__A2_SECRET_KEY=s2\n"
MARKER = os.path.join(WS, "state", "sinopac_futures_enabled.json")
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def write(rel, doc):
    with open(os.path.join(WS, rel), "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def case(label, env, listed, want, awake=True, reads=()):
    """Write the machine, check {id: bound} (None = one account) and that lib and the listener agree."""
    write(".env", env)
    write("manager/accounts.json", {"v": 1, "next_seq": 9, "accounts": {
        a: {"venue": a.split("__")[0], "name": a} for a in listed}})
    write("manager/account.json", {"read_at": 1, "venues": {a: {"ok": True, "equity": 7} for a in reads}})
    if awake:
        write("state/sinopac_futures_enabled.json", {})
    elif os.path.exists(MARKER):
        os.remove(MARKER)
    vens = pr.venues()
    rows = pr.trade_accounts(vens)
    got = None if rows is None else {r["id"]: r["bound"] for r in rows}
    check(got == want, label, got)
    bound = {a for a, b in (want or {}).items() if b}
    if want is not None:
        mine = {a for a, r in cl._account_rows().items() if r["bound"]}
        check(mine == bound and cl._multi_account(), f"{label} — the listener agrees", mine)
        lib = {a for a, r in accounts.accounts().items() if r["bound"] and not accounts.asleep(a)}
        check(lib == bound and accounts.multi_account(), f"{label} — lib/accounts agrees", lib)
    else:
        check(not cl._multi_account() and not accounts.multi_account(), f"{label} — one account to all three")
    return vens, {r["id"]: r for r in rows or []}


for v, keys in KEYS.items():
    a5, a4 = f"{v}__a5", f"{v}__a4"
    _, rows = case(f"{v} 1 added after crypto: bound under its own id, no phantom", BIN + keys, ["binance", a5],
                   {"binance": True, a5: True}, reads=("binance", a5))
    check((rows.get(a5, {}).get("account") or {}).get("ok") is True, f"{v} 1 its row carries its own read", rows.get(a5))
    case(f"{v} 2 bound first, crypto added after: the bare id stays", keys + BIN2, [v, "binance__a2"],
         {v: True, "binance__a2": True})
    case(f"{v} 2 …not listed yet: the bare id", keys + BIN2, ["binance__a2"], {v: True, "binance__a2": True})
    # with money on it, as a save leaves it: without `allocations` lib's multi_account() is still False for 群益 /
    # 統一 here (_key_index skips an empty capital_api_key and has no president_account), the listener's True
    write("manager/portfolio_config.json", {"amounts": {"t": 0}, "exchanges": {"t": ""}, "allocations": {"t": {a5: 9}}})
    case(f"{v} 3 only the added broker left", keys, [a5], {a5: True})
    os.remove(os.path.join(WS, "manager", "portfolio_config.json"))
    case(f"{v} 4 an older unbound row lingers: the newest owns the keys", BIN + keys, ["binance", a4, a5],
         {"binance": True, a4: False, a5: True})
    hand = f"{v.upper()}__A3_API_KEY=x\n{v.upper()}__A3_SECRET_KEY=y\n"
    case(f"{v} 5 a hand-written {v}__a3 pair is no account", BIN + BIN2 + hand, ["binance", "binance__a2"], {"binance": True, "binance__a2": True})
    for listed in ([], [v]):
        vens, _ = case(f"{v} 6 alone, listed {listed}: no trade_accounts", keys, listed, None)
        check(set(vens) == {v} and save_routing.bound_ids(WS) == {v}
              and pr.manual_close_venues(vens) == ([v] if v == "capital" else []),
              f"{v} 6 …venues, save_routing and close_unbind_manual keep the bare id", vens)
case("7 dormant 永豐 keys beside two accounts: no row", BIN + BIN2 + KEYS["sinopac"], ["binance", "binance__a2"],
     {"binance": True, "binance__a2": True}, awake=False)

# 8. names: unnamed accounts on one exchange never report the same one (design ma-manage-design-review §3.7), lib the same
def names_case(label, listed, keyed, want):
    write(".env", "".join(f"{a.upper()}_API_KEY=k\n{a.upper()}_SECRET_KEY=s\n" for a in keyed))
    write("manager/accounts.json", {"v": 1, "next_seq": 99, "accounts": {a: {"venue": a.split("__")[0], "name": n} for a, n in listed.items()}})
    got = {r["id"]: r["name"] for r in pr.trade_accounts(pr.venues()) or []}
    lib = {a: r["name"] for a, r in accounts.accounts().items()}
    check(got == lib == want, f"8 {label}", (got, lib))


names_case("none listed: by age, a10 after a2", {}, ["okx", "okx__a2", "okx__a10"], {"okx": "OKX", "okx__a2": "OKX 2", "okx__a10": "OKX 3"})
names_case("a name someone has is skipped (case ignored)", {"okx": "", "binance__a3": "okx 2"}, ["okx", "okx__a2", "binance__a3"],
           {"okx": "OKX", "okx__a2": "OKX 3", "binance__a3": "okx 2"})
names_case("the first one named by the user: the next takes the exchange's name", {"okx": "主帳"}, ["okx", "okx__a2"], {"okx": "主帳", "okx__a2": "OKX"})
names_case("the first one gone: a stored name does not move", {"okx__a2": "OKX 2"}, ["okx__a2", "okx__a3"], {"okx__a2": "OKX 2", "okx__a3": "OKX"})
_tw = {"capital": "群益期貨", "president": "統一期貨", "sinopac": "永豐期貨"}   # = the pages' cap.venue / pres.venue / sp.venue
got = pr.account_names(["okx", *_tw], {})
check({a: got[a] for a in _tw} == {a: accounts.default_name(a, {}) for a in _tw} == _tw, "8 台灣券商: the name the pages write, runtime and lib", got)

shutil.rmtree(BASE, ignore_errors=True)
print("FAILED" if fails else "all ok", fails or "")
sys.exit(1 if fails else 0)
