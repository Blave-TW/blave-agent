"""The account model in lib/accounts.py (spec multi-account-per-host v3 §3.1, §3.3, §4.3; batch A). No network.

  1 ids: the legacy account keeps its venue id; added ones get <venue>__a<n> from one sequence for
    the whole machine, starting at 2, never handed out twice — also after accounts.json is deleted
    (the highest n .env, orders.jsonl or ledger_seed.json carries) and for an id no file shows any more
  2 accounts.json: written 0600, the legacy account listed with it the first time, `paths` legacy / scoped
  3 names: 1–20 characters, trimmed, no control character or line break, unique ignoring case;
    `Binance`, then `Binance 2`; rename writes only the name
  4 the list against .env: a keyed account it does not list is one (default name), a listed one
    without keys is unbound
  5 p(): today's path for the legacy account and a process for none, state/accounts/<id>/… and
    manager/accounts/<id>/… for a scoped one, from BLAVE_ACCOUNT when no account is given
  6 a machine with one account: reading the model writes nothing, and it is not multi-account
  7 accounts.json there but unreadable: check_listed raises (the desktop daemon keeps its last plan), the other readers
    answer as for a missing one; missing is fine

Run: cd blave-agent && .venv/bin/python tests/check_accounts_model.py
"""
import json
import os
import shutil
import stat
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
BASE = tempfile.mkdtemp(prefix="accounts-model-")
os.makedirs(os.path.join(BASE, "manager"))
os.chdir(BASE)
os.environ.pop("BLAVE_ACCOUNT", None)
from lib import accounts as A  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def refused(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValueError:
        return True
    return False


def files():
    return sorted(os.path.relpath(os.path.join(d, f), BASE) for d, _, fs in os.walk(BASE) for f in fs)


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


# ── 6. one account: nothing written, not multi ──
write(".env", "BINANCE_API_KEY=k\nBINANCE_SECRET_KEY=s\nblave_api_key=b\n")
before = files()
rows = A.accounts()
check(rows == {"binance": {"venue": "binance", "name": "Binance", "kind": "normal", "paths": "legacy", "bound": True}},
      "6 one account: the legacy account, from .env", rows)
check(A.next_seq() == 2 and not A.multi_account() and A.p("state/protect_legs.json") == "state/protect_legs.json",
      "6 one account: next id would be 2, not multi-account, today's paths")
check(files() == before, "6 reading the model writes nothing", files())

# ── 1/2. ids and the file ──
a2 = A.add_account("binance", "帶單 A", "lead")
check(a2 == "binance__a2", "1 the first added account: binance__a2", a2)
doc = json.load(open(A.ACCOUNTS_PATH, encoding="utf-8"))
check(stat.S_IMODE(os.stat(A.ACCOUNTS_PATH).st_mode) == 0o600, "2 accounts.json is 0600")
check(doc["v"] == 1 and doc["next_seq"] == 3 and set(doc["accounts"]) == {"binance", "binance__a2"}
      and doc["accounts"]["binance"]["paths"] == "legacy" and doc["accounts"]["binance__a2"]["paths"] == "scoped"
      and doc["accounts"]["binance__a2"]["kind"] == "lead" and doc["accounts"]["binance__a2"]["name"] == "帶單 A",
      "2 the legacy account listed with it; paths, kind, name, next_seq", doc)
check(A.multi_account(), "2 two listed accounts: multi-account")
a3 = A.add_account("okx")
a4 = A.add_account("binance")
check((a3, a4) == ("okx__a3", "binance__a4"), "1 one sequence for every venue: okx__a3, binance__a4", (a3, a4))
check(A.accounts()["okx__a3"]["name"] == "OKX" and A.accounts()["binance__a4"]["name"] == "Binance 2",
      "3 default names: OKX; the third Binance account takes the lowest free number (the second has its own name)", A.accounts())
check(not A.ACCOUNT_RE.match("binance__a1000") and A.ACCOUNT_RE.match("abcdefghijklmnopqrst__a999")
      and A.venue_of("okx__a3") == "okx" and A.venue_of("okx") == "okx" and A.is_scoped("okx__a3")
      and not A.is_scoped("okx"), "1 the id rule and venue_of")
check(refused(A.add_account, "Binance") and refused(A.add_account, "bin/../x") and refused(A.add_account, "okx", kind="x"),
      "1 a bad venue id or kind is refused")

# a deleted id is not handed out again, with or without accounts.json
doc = json.load(open(A.ACCOUNTS_PATH, encoding="utf-8"))
del doc["accounts"]["binance__a4"]
write(A.ACCOUNTS_PATH, json.dumps(doc))
check(A.add_account("bybit") == "bybit__a5", "1 after deleting binance__a4 from the list: bybit__a5, not a4")
os.remove(A.ACCOUNTS_PATH)
write(".env", "BINANCE_API_KEY=k\nBINANCE_SECRET_KEY=s\nBINANCE__A2_API_KEY=k2\nBINANCE__A2_SECRET_KEY=s2\n")
write("manager/orders.jsonl", json.dumps({"exchange": "okx", "account": "okx__a3"}) + "\n")
write("manager/ledger_seed.json", json.dumps({"venue_account": {"bybit__a5": "uid"}}))
check(A.add_account("binance") == "binance__a6", "1 accounts.json deleted: above every n .env, orders, seed carry")
os.remove(A.ACCOUNTS_PATH)
write("manager/ledger_seed.json", "{}")
write("manager/orders.jsonl", "")
nxt = A.add_account("binance")
check(nxt == "binance__a3", "1 nothing else left: from the highest n .env still carries", nxt)

# ── 3. names ──
rows = A.accounts()
for bad, what in (("", "empty"), ("   ", "blank"), ("x" * 21, "21 characters"), ("a\nb", "a line break"),
                  ("a\x07b", "a control character"), ("a‮b", "a bidi override"), ("binance", "Binance taken (case)")):
    check(refused(A.clean_name, bad, rows), f"3 refused: {what}")
check(A.clean_name("  帶單帳戶一號帶單帳戶一號帶單帳戶一號帶單  ", rows) == "帶單帳戶一號帶單帳戶一號帶單帳戶一號帶單",
      "3 20 CJK characters, trimmed")
A.rename_account("binance__a2", "Lead A")
check(A.accounts()["binance__a2"]["name"] == "Lead A" and refused(A.rename_account, "binance__a3", "lead a"),
      "3 rename; another account's name (case ignored) refused")
check(A.rename_account("binance__a2", "LEAD A") is None, "3 an account may change its own name's case")

# ── 4. the list against .env ──
write(".env", "BINANCE_API_KEY=k\nBINANCE_SECRET_KEY=s\nOKX__A9_API_KEY=k9\nOKX__A9_SECRET_KEY=s9\n")
rows = A.accounts()
check(rows.get("okx__a9", {}).get("bound") and rows["okx__a9"]["name"] == "OKX",
      "4 a keyed account the list does not have is an account (default name)", rows.get("okx__a9"))
check(rows["binance__a2"]["bound"] is False and rows["binance"]["bound"] is True,
      "4 a listed account without keys is unbound")
check(A.next_seq() == 10, "1 the next id is above the keyed okx__a9", A.next_seq())

# two processes adding at once: one id each, both listed (accounts.json's lock)
import subprocess  # noqa: E402
import sys as _sys  # noqa: E402
job = ("import sys; sys.path.insert(0, %r); from lib import accounts as A\n"
       "print(' '.join(A.add_account('bybit') for _ in range(25)))" % ROOT)
procs = [subprocess.Popen([_sys.executable, "-c", job], cwd=BASE, stdout=subprocess.PIPE, text=True)
         for _ in range(2)]
got = [x for pr in procs for x in pr.communicate(timeout=120)[0].split()]
listed = set(json.load(open(A.ACCOUNTS_PATH, encoding="utf-8"))["accounts"])
check(len(got) == 50 and len(set(got)) == 50 and set(got) <= listed,
      "1 two processes adding 25 each: 50 different ids, all listed", (got, sorted(listed)))

# ── 5. p() ──
check(A.p("state/protect_legs.json", "binance") == "state/protect_legs.json"
      and A.p("manager/last_reconcile.json", None) == "manager/last_reconcile.json",
      "5 legacy / no account: today's path")
check(A.p("state/protect_legs.json", "binance__a2") == "state/accounts/binance__a2/protect_legs.json"
      and A.p("manager/twap/", "okx__a3") == "manager/accounts/okx__a3/twap/"
      and A.p("state/execution/inflight", "okx__a3") == "state/accounts/okx__a3/execution/inflight",
      "5 scoped: state/accounts/<id>/…, manager/accounts/<id>/…")
os.environ["BLAVE_ACCOUNT"] = "okx__a3"
check(A.p("state/stale_share.json") == "state/accounts/okx__a3/stale_share.json", "5 from BLAVE_ACCOUNT")
os.environ.pop("BLAVE_ACCOUNT")
check(refused(A.p, "/etc/x", "okx__a3") and refused(A.p, "strategies/x", "okx__a3") and refused(A.p, "state", "okx__a3"),
      "5 anything but a state/ or manager/ file path is refused for a scoped account")

# ── 7. accounts.json there but unreadable ──
def unreadable():
    try:
        A.check_listed()
    except A.AccountsUnreadable:
        return True
    return False


check(A.check_listed() is True, "7 a good accounts.json: check_listed passes")
for text, what in (("{not json", "not JSON"), ("[]", "not an object"), ('{"accounts": []}', "`accounts` not an object")):
    write(A.ACCOUNTS_PATH, text)
    check(unreadable() and A._listed() == {} and A.owner_of("capital") == "capital",
          f"7 accounts.json {what}: check_listed raises AccountsUnreadable; _listed {{}}, owner_of the bare id",
          (unreadable(), A._listed()))
for text, what in (('{"accounts": ', "cut off"), ("[]", "not an object")):
    write(A.ACCOUNTS_PATH, text)
    for fn, name in ((lambda: A.rename_account("binance__a2", "Other"), "a rename"), (lambda: A.add_account("okx"), "an add")):
        try:
            got = fn()
        except A.AccountsUnreadable as e:
            got = "refused"
        with open(A.ACCOUNTS_PATH) as f:
            check(got == "refused" and f.read() == text, f"7 accounts.json {what}: {name} is refused, the file as it was", got)
real_json = A.load_json
A.load_json = lambda *a, **k: (_ for _ in ()).throw(PermissionError("held by another program"))
check(unreadable() and A._listed() == {}, "7 …one that cannot be opened: the same")
A.load_json = real_json
os.remove(A.ACCOUNTS_PATH)
check(A.check_listed() is True and A._listed() == {}, "7 accounts.json missing: fine")

os.chdir(ROOT)
shutil.rmtree(BASE, ignore_errors=True)
print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
