"""runtime/account_reader: which exchange account each reading is of (spec equity-account-swap). The keys of an account
id start to open another exchange account → `account_since` = the earlier one's last read + 1 s on every report after,
so its equity and the new one's are never one line. A fake venue, no network, no real key.

  1 each key is asked about once; the id stays in state/, never in account.json or the log
  2 another account: account_since, in the same round; the same account under a new key, and after an unbind: nothing
  3 the question fails or hangs: the round's read is written all the same, asked again an hour later
  4 two accounts of one venue: only the one whose keys changed
  5 deposits: none pulled while the account is not known, none from before account_since
  6 a TW broker and paper: the id read on both sides of the equity read, never the question
  7 a lib without get_account_id, the file gone, the file locked, no time left in the round

Run: cd blave-agent && .venv/bin/python tests/check_account_identity.py
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time as _time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="acct-id-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "lib"):
    os.makedirs(os.path.join(WS, d))
for name in os.listdir(os.path.join(ROOT, "lib")):
    if name.endswith(".py"):
        os.symlink(os.path.join(ROOT, "lib", name), os.path.join(WS, "lib", name))
FAKE = '''import json, time
def _doc():
    with open("fake.json") as f:
        return json.load(f)
def _acct(env):
    return _doc()[env["%(up)s_API_KEY"]]
def get_equity(env):
    a = _acct(env)
    if a.get("down"):
        raise RuntimeError("down")
    return {"equity": a["equity"], "currency": "USDT"}
def get_positions(env):
    return []
def get_flows(env, since):
    with open("flows.log", "a") as f:
        f.write(f"{int(since)}\\n")
    return _acct(env).get("flows", [])
'''
ASKS = '''def get_account_id(env):
    a = _acct(env)
    with open("asked.log", "a") as f:
        f.write(env["%(up)s_API_KEY"] + "\\n")
    if a.get("hang"):
        time.sleep(60)
    return a["id"] if a.get("id") else 1 / 0
'''
for vid, body in (("faka", FAKE + ASKS), ("fakb", FAKE), ("fakl", FAKE + ASKS)):
    with open(os.path.join(WS, "lib", f"account_{vid}.py"), "w") as f:
        f.write(body % {"up": vid.upper()})
os.environ.update({"BLAVE_AGENT_BASE": BASE, "BLAVE_AGENT_WORKSPACE": WS, "BLAVE_AGENT_LOCAL": "1"})
os.environ.pop("BLAVE_ACCOUNT", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(WS)
import account_reader as ar  # noqa: E402

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


CLOCK = [1_800_000_000]
ar.time = types.SimpleNamespace(time=lambda: CLOCK[0], monotonic=_time.monotonic)
ar._kick_portfolio_reporter = lambda: None
LOG = io.StringIO()
IDS = ("uid-aaa", "uid-bbb", "uid-ccc", "uid-lll", "uid-mmm")


def write(path, doc):
    with open(path, "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


def lines(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return f.read().split()


def run(env, after=60):
    """One round `after` seconds later → account.json's venues."""
    CLOCK[0] += after
    write(".env", "".join(f"{k}={v}\n" for k, v in env.items()))
    with contextlib.redirect_stderr(LOG):
        ar.main()
    with open(ar.OUT_PATH) as f:
        return json.load(f)["venues"]


def key(k, vid="faka", scoped=""):
    return {f"{vid.upper()}{scoped}_API_KEY": k, f"{vid.upper()}{scoped}_SECRET_KEY": k + "-s"}


def fresh():
    for p in ("asked.log", "flows.log", ar.IDENTITY_PATH, ar.FLOW_STATE_PATH, ar.OUT_PATH, "manager/accounts.json"):
        if os.path.exists(p):
            os.remove(p)


write("fake.json", {"kA": {"id": "uid-aaa", "equity": 100}, "kA2": {"id": "uid-aaa", "equity": 101},
                    "kB": {"id": "uid-bbb", "equity": 550}, "kC": {"id": "uid-ccc", "equity": 7}})

# ── 1. one question per key ──
v = run(key("kA"))
check(v["faka"]["ok"] and v["faka"]["account_since"] is None, "1 the first account seen: only noted, account_since null", v)
for _ in range(100):
    v = run(key("kA"))
check(lines("asked.log") == ["kA"], "1 101 rounds of one key: one question", lines("asked.log"))
last_a = CLOCK[0]

# ── 2. another account; the same one ──
v = run(key("kB"))
check(v["faka"]["account_since"] == last_a + 1 and v["faka"]["equity"] == 550,
      "2 another account: account_since = the earlier one's last read + 1, in the round that read it", v)
v = run(key("kB"), 7200)
check(v["faka"]["account_since"] == last_a + 1, "2 …and the same value on every report after", v)
run({})
v = run(key("kB"), 86400)
check(v["faka"]["account_since"] == last_a + 1 and lines("asked.log") == ["kA", "kB"],
      "2 unbound and bound again with the same key: the same account, not asked again", (v, lines("asked.log")))
write("fake.json", {**json.load(open("fake.json")), "kB2": {"id": "uid-bbb", "equity": 551}})
v = run(key("kB2"))
check(v["faka"]["account_since"] == last_a + 1 and lines("asked.log")[-1] == "kB2",
      "2 a new key of the same account: asked, nothing changes", v)
v = run({**key("kB2"), "FAKA_BOUND_TS": "1800000000"})
check(lines("asked.log").count("kB2") == 1, "2 a new *_BOUND_TS alone is not a new key", lines("asked.log"))
last_b = CLOCK[0]
run({})
v = run(key("kA"), 3600)
check(v["faka"]["account_since"] == last_b + 1, "2 back to the first account after an unbind: a new start", v)

# ── 3. the question fails, hangs ──
fresh()
run(key("kA"))
last_a = CLOCK[0]
write("fake.json", {**json.load(open("fake.json")), "kB": {"equity": 550}})
v = run(key("kB"))
check(v["faka"]["ok"] and v["faka"]["equity"] == 550 and v["faka"]["account_since"] is None,
      "3 the question fails: the read is written, account_since stays the last value", v)
for _ in range(50):
    run(key("kB"))
check(lines("asked.log") == ["kA", "kB"], "3 …not asked again within the hour", lines("asked.log"))
write("fake.json", {**json.load(open("fake.json")), "kB": {"id": "uid-bbb", "equity": 550}})
v = run(key("kB"), 3600)
check(v["faka"]["account_since"] == last_a + 1, "3 …asked an hour later: still from the first account's last read", v)
fresh()
run(key("kA"))
write("fake.json", {**json.load(open("fake.json")), "kB": {"equity": 550, "hang": True}})
ar.ID_ASK_SECONDS = 2
t0 = _time.monotonic()
v = run(key("kB"))
check(v["faka"]["equity"] == 550 and _time.monotonic() - t0 < 10, "3 the question hangs: given up on, the read is written", v)
run(key("kB"))
check(lines("asked.log").count("kB") == 1, "3 …and not asked again in the next round", lines("asked.log"))
ar.ID_ASK_SECONDS = 10
write("fake.json", {**json.load(open("fake.json")), "kB": {"id": "uid-bbb", "equity": 550, "down": True}})
fresh()
run(key("kA"))
last_a = CLOCK[0]
v = run(key("kB"))
check(not v["faka"]["ok"] and "account_since" in v["faka"] and lines("asked.log") == ["kA"],
      "3 a read that failed carries account_since too, and its key is not asked about", v)

# ── 4. two accounts of one venue ──
fresh()
write("fake.json", {"kA": {"id": "uid-aaa", "equity": 100}, "kB": {"id": "uid-bbb", "equity": 550}, "kC": {"id": "uid-ccc", "equity": 7}})
run(key("kA"))
run({**key("kA"), **key("kB", scoped="__A2")})
check(lines("asked.log") == ["kA", "kB"], "4 a second account beside it: the first one's key is not asked again", lines("asked.log"))
last = CLOCK[0]
v = run({**key("kA"), **key("kC", scoped="__A2")})
check(v["faka"]["account_since"] is None and v["faka__a2"]["account_since"] == last + 1,
      "4 only the account whose keys changed", v)
# two runs at once: the timer's, slow, still on the first account's key; a bind's, started later, done before it
fresh()
both = {**key("kA"), **key("kC", scoped="__A2")}
run(both)
last = CLOCK[0]
real_read = ar._read_budgeted


def overtaken(vid, env, deadline, flow_state, key=None):
    entry = real_read(vid, env, deadline, flow_state, key) if key else real_read(vid, env, deadline, flow_state)
    if not key:
        doc = json.load(open(ar.IDENTITY_PATH))
        doc["faka"] = {"id": "uid-bbb", "fp": "later", "read_at": CLOCK[0] + 20, "since": last + 1}
        write(ar.IDENTITY_PATH, doc)
    return entry


ar._read_budgeted = overtaken
v = run(both)
ar._read_budgeted = real_read
check(v["faka"]["equity"] == 100 and "account_since" not in v["faka"] and v["faka__a2"].get("account_since", 0) is None,
      "4 overtaken by a later run: its reading goes out without that run's account_since, the other account as usual", v)
check(json.load(open(ar.IDENTITY_PATH))["faka"]["id"] == "uid-bbb", "4 …and what the later run noted stays")

# ── 5. deposits ──
fresh()
NOW = CLOCK[0]
flow = lambda ts, tx: {"ts": ts, "direction": "in", "currency": "USDT", "amount": 1000, "txid": tx}  # noqa: E731
write("fake.json", {"kA": {"id": "uid-aaa", "equity": 100, "flows": [flow(NOW - 90000, "a1")]},
                    "kB": {"equity": 550, "flows": [flow(NOW - 80000, "b-before"), flow(NOW + 9000, "b-after")]}})
v = run(key("kA"))
check([f["txid"] for f in v["faka"]["flows"]] == ["a1"], "5 the first account: two days back, as before", v)
last_a = CLOCK[0]
run({})   # an unbind drops the cursor
pulls = len(lines("flows.log"))
v = run(key("kB"), 60)
check(v["faka"]["flows"] == [] and len(lines("flows.log")) == pulls, "5 not known whose key it is: nothing pulled", v)
write("fake.json", {**json.load(open("fake.json")), "kB": {"id": "uid-bbb", "equity": 550, "flows": [
    flow(NOW - 80000, "b-before"), flow(NOW + 9000, "b-after")]}})
run(key("kB"), 14400)   # this round learns it
v = run(key("kB"))
check([f["txid"] for f in v["faka"]["flows"]] == ["b-after"] and int(lines("flows.log")[-1]) == last_a + 1,
      "5 known: asked from account_since on, and a deposit from before it is left out", (v, lines("flows.log")))

# ── 6. TW brokers and paper ──
fresh()
real_has = ar.venue_traits.has
ar.venue_traits.has = lambda v, trait: True if (v, trait) == ("fakl", "hand_wired") else real_has(v, trait)
ar._ask_identities, real_ask = lambda views: (_ for _ in ()).throw(AssertionError(views)), ar._ask_identities
write("fake.json", {"kL": {"id": "uid-lll", "equity": 1}})
v = run(key("kL", "fakl"))
last_l = CLOCK[0]
write("fake.json", {"kL": {"id": "uid-mmm", "equity": 2}})
v = run(key("kL", "fakl"))
check(v["fakl"]["account_since"] == last_l + 1, "6 the same key, another account in the snapshot: seen at once", v)
mod = sys.modules["lib.account_fakl"]
ids = iter(["uid-lll", "uid-mmm"])
mod.get_account_id, real_id = lambda env: next(ids), mod.get_account_id
v = run(key("kL", "fakl"))
check(v["fakl"]["account_since"] == last_l + 1, "6 another id on each side of the read: not known, nothing changes", v)
mod.get_account_id = real_id
ar.venue_traits.has, ar._ask_identities = real_has, real_ask
# 富邦 is not read at all while its switch is off, and hand_wired follows the switch: looked at here as if it were on
ar.venue_traits.TRAITS["fubon"]["hand_wired"], real_fubon = True, ar.venue_traits.TRAITS["fubon"]["hand_wired"]
check(ar._who({}, "paper", {})["local"] and all(ar._who({}, v, {})["local"] for v in ("sinopac", "president", "fubon")),
      "6 永豐, 統一, 富邦 (once it is read) and paper take this way, never the question")
ar.venue_traits.TRAITS["fubon"]["hand_wired"] = real_fubon

# ── 7. the edges ──
fresh()
write("fake.json", {"kA": {"id": "uid-aaa", "equity": 100}, "kB": {"id": "uid-bbb", "equity": 550}})
v = run(key("kA", "fakb"))
v = run(key("kB", "fakb"))
check(v["fakb"]["account_since"] is None and lines("asked.log") == [], "7 a lib without get_account_id: as before", v)
run(key("kA"))
v = run(key("kB"))
check(v["faka"]["account_since"] is not None, "7 (a change to start from)")
os.remove(ar.IDENTITY_PATH)
v = run(key("kB"))
check(v["faka"]["account_since"] is None, "7 the file gone: null, the platform and the desktop keep the last value", v)
real_load = ar.atomic_file.load_json
ar.atomic_file.load_json = lambda p, **k: (_ for _ in ()).throw(PermissionError()) if p == ar.IDENTITY_PATH else real_load(p, **k)
before = open(ar.IDENTITY_PATH).read()
v = run(key("kA"))
ar.atomic_file.load_json = real_load
check("account_since" not in v["faka"] and v["faka"]["ok"] and open(ar.IDENTITY_PATH).read() == before,
      "7 the file locked: the field is left out and nothing is written over it", v)
whole = json.load(open(ar.IDENTITY_PATH))
write(ar.IDENTITY_PATH, {"faka": {"id": "uid-bbb", "read_at": "x", "since": None, "asked_at": "x"}})
v = run(key("kA"))
check(v["faka"]["ok"] and v["faka"]["equity"] == 100, "7 a file with values it cannot use: the read is written all the same", v)
write(ar.IDENTITY_PATH, whole)
asked = len(lines("asked.log"))
ar._run_budget, ar.RUN_BUDGET_S, real_budget = lambda: True, 5, (ar._run_budget, ar.RUN_BUDGET_S)
v = run(key("kA"))
ar._run_budget, ar.RUN_BUDGET_S = real_budget
check(v["faka"]["ok"] and len(lines("asked.log")) == asked, "7 no time left in the round: asked in a later one", v)
run(key("kA"))
check(len(lines("asked.log")) == asked + 1, "7 …the next, not an hour later", lines("asked.log"))

everything = LOG.getvalue() + "".join(open(p).read() for p in (ar.OUT_PATH, ar.FLOW_STATE_PATH, ar.EVER_OK_PATH))
check(not any(i in everything for i in IDS) and "kA-s" not in everything, "1 no id and no key in the log or in the files that are sent")

shutil.rmtree(BASE, ignore_errors=True)
print("PASS" if not fails else f"FAIL {fails}")
sys.exit(1 if fails else 0)
