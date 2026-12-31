"""Taiwan-broker branches go through lib/venue_traits.py — no network.

1. Enumeration: every string constant equal to a TW broker id in manager/,
   lib/ and runtime/ (.py, via ast — docstrings, f-string messages and
   regexes that merely mention the name are not branches) sits in the trait
   table or in that broker's own files. A new `== "capital"` anywhere else
   fails here, so a broker's behaviour stays readable from one table.
2. runtime/venue_traits.py is byte-identical to lib/venue_traits.py (the
   runtime ships on its own channel and cannot import the workspace's copy).
3. Every hand_wired venue has a reconciler block and vice versa — a routed
   hand_wired venue without one would otherwise fall through to the crypto
   auto-wire with lot counts.
4. The derived venue sets match what the table encodes today.
5. Enumeration: every repo-shipped lib/order_<id>.py is either in SHIPPED (went
   through its real-account run before this gate existed) or its row says
   verified_modes empty — a new venue lib cannot ship unclassified. Every
   unverified venue, with keys in .env, both libs on disk AND listed in the
   bind manifest, is not wired, not read by runtime/account_reader, not
   bindable from chat, and its account lib's own gate is shut. An agent-written
   venue with no row still wires (exchange-connect rule 6).

Run: cd blave-agent && python3 tests/check_venue_traits.py
"""
import ast, os, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"))
    fails += 0 if cond else 1


TW_IDS = ("capital", "sinopac", "president", "fubon")
TABLES = {"lib/venue_traits.py", "runtime/venue_traits.py"}
OWN = {
    "capital": {"lib/order_capital.py", "lib/account_capital.py", "lib/capital_worker.py",
                "lib/capital_vault.py", "lib/capital_quote.py", "runtime/capital_connect.py", "runtime/capital_local.py"},
    "sinopac": {"lib/order_sinopac.py", "lib/account_sinopac.py", "lib/sinopac_worker.py", "lib/sinopac_quote.py",
                "runtime/sinopac_service.py", "runtime/sinopac_local.py"},
    "president": {"lib/order_president.py", "lib/account_president.py", "lib/president_worker.py",
                  "lib/president_vault.py"},
    "fubon": {"lib/order_fubon.py", "lib/account_fubon.py", "lib/fubon_worker.py", "runtime/fubon_service.py"},
}


def literals(src):
    """(lineno, value) for every str constant naming a TW broker id."""
    out = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in TW_IDS:
            out.append((node.lineno, node.value))
    return out


# the scanner itself must see the shapes it is meant to catch
probe = 'if vid == "capital":\n    pass\nx = {"sinopac", "president"}\ny = f"capital: {z}"\n"""capital"""\n'
check(sorted(v for _, v in literals(probe)) == ["capital", "capital", "president", "sinopac"],
      "scanner catches ==, set members and a bare docstring equal to the id, not f-string text",
      literals(probe))

hits = []
for top in ("manager", "lib", "runtime"):
    for dirpath, _, files in os.walk(os.path.join(ROOT, top)):
        for f in sorted(files):
            if not f.endswith(".py"):
                continue
            rel = os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, "/")
            if rel in TABLES:
                continue
            with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
                for lineno, value in literals(fh.read()):
                    if rel not in OWN[value]:
                        hits.append(f"{rel}:{lineno} {value!r}")
check(not hits, "no TW broker id literal outside lib/venue_traits.py and the broker's own files",
      hits)

with open(os.path.join(ROOT, "lib", "venue_traits.py"), "rb") as a, \
        open(os.path.join(ROOT, "runtime", "venue_traits.py"), "rb") as b:
    check(a.read() == b.read(), "runtime/venue_traits.py is a byte-identical copy of lib/venue_traits.py")

os.chdir(tempfile.mkdtemp(prefix="vtraits-"))
os.makedirs("manager", exist_ok=True)
open("manager/portfolio_config.json", "w").write("{}")

from lib import venue_traits  # noqa: E402
from lib import venue_wiring  # noqa: E402
from manager import close_symbol, reconciler  # noqa: E402

check(set(reconciler._HAND_WIRED) == set(venue_traits.venues("hand_wired")),
      "reconciler._HAND_WIRED covers exactly the hand_wired venues",
      (sorted(reconciler._HAND_WIRED), sorted(venue_traits.venues("hand_wired"))))
check(venue_wiring._NON_AUTO == {"sinopac", "president", "capital", "fubon"}, "venue_wiring._NON_AUTO",
      venue_wiring._NON_AUTO)
check(close_symbol._NOT_PERP == {"capital", "sinopac", "president", "fubon"}, "close_symbol._NOT_PERP",
      close_symbol._NOT_PERP)
FB = {"fubon"} if venue_traits._FUBON_READ else set()   # with its switches open
check(venue_traits.venues("hand_wired") == {"capital", "sinopac", "president"} | FB, "hand_wired venues")
check(venue_traits.venues("native_units") == {"capital", "sinopac", "president"} | FB, "native_units venues")
check(venue_traits.venues("windows_identity") == {"capital"}, "windows_identity venues")
check(all(venue_traits.get(v, "label") for v in venue_traits.venues("auto_wire", False)),
      "every TW broker has a label for user-facing messages (flatten never says 群益 for another broker)")
check(venue_traits.get("sinopac", "label") == "永豐期貨",
      "sinopac label is 永豐期貨 (the futures firm the user opened, not 永豐金)", venue_traits.get("sinopac", "label"))
for doc in ("AGENTS.md", os.path.join("references", "sinopac-broker.md")):
    with open(os.path.join(ROOT, doc), encoding="utf-8") as fh:
        check("永豐金" not in fh.read(), f"{doc} names SinoPac 永豐期貨, not 永豐金 (the agent may quote it to the user)")
check(venue_traits.hand_wired_routed(["binance", "capital"]) == "capital"
      and venue_traits.hand_wired_routed(["binance", ""]) is None
      and venue_traits.hand_wired_routed(["Capital"]) is None,
      "hand_wired_routed: exact id match, first hit, None otherwise")
check(not venue_traits.has(None, "hand_wired") and venue_traits.get(None, "perp") is True
      and venue_traits.get(["capital"], "auto_wire") is True,
      "non-str venue ids get the crypto defaults")

try:
    reconciler._hand_wired_impl("nosuchbroker")
    check(False, "a hand_wired venue without a reconciler block raises")
except RuntimeError:
    check(True, "a hand_wired venue without a reconciler block raises")

# ── 5. unverified venue libs: enumerated, and shut on every surface ─────────
import importlib, json, subprocess  # noqa: E401,E402

SHIPPED = {"binance", "bingx", "bitget", "bitunix", "bybit", "capital", "coinw", "gateio", "hyperliquid", "kucoin", "okx", "paper",
           "president", "sinopac", "stockcoin"} | (FB if venue_traits._FUBON_MODES else set())
tracked = subprocess.run(["git", "-C", ROOT, "ls-files", "lib/order_*.py", "lib/account_*.py"], capture_output=True,
                         text=True, check=True).stdout.split()
order_ids = {os.path.basename(f)[len("order_"):-3] for f in tracked if "/order_" in f} - {"TEMPLATE"}
account_ids = {os.path.basename(f)[len("account_"):-3] for f in tracked if "/account_" in f} - {"TEMPLATE"}
unverified = set(venue_traits.unverified())
# Locked venues whose account lib ships before their order lib (Hyperliquid: C batch reads, D batch orders). Drop an
# entry with the commit that adds its lib/order_<id>.py: the second check goes red until then (as PENDING_LIB in
# tests/check_secret_code_graph.py).
READS_FIRST = set()
check(order_ids and order_ids == SHIPPED | (unverified - READS_FIRST) and not SHIPPED & unverified,
      "every shipped lib/order_<id>.py is in SHIPPED or declares no verified account type (and not both)",
      (sorted(order_ids - SHIPPED - unverified), sorted((SHIPPED | unverified - READS_FIRST) - order_ids),
       sorted(SHIPPED & unverified)))
check(READS_FIRST <= unverified and READS_FIRST <= account_ids and not READS_FIRST & order_ids,
      "READS_FIRST: locked, its account lib shipped, its order lib not yet (drop the entry when it lands)",
      (sorted(READS_FIRST - unverified), sorted(READS_FIRST - account_ids), sorted(READS_FIRST & order_ids)))
check(venue_traits.verified_modes("bitget") == ("classic", "uta") and "bitget" not in unverified,
      "bitget ships verified for classic and UTA accounts")
# futures only (the odd-lot path is gone, Wei 2026-11-17); real-account runs 2026-11-23
check(venue_traits.verified_modes("sinopac") == ("futures",) and "sinopac" not in unverified,
      "sinopac ships verified for futures only (no stock mode)", venue_traits.verified_modes("sinopac"))
# runtime/account_reader and manager/flatten pick up any lib/account_<venue>.py: the futures reader
# carries the venue's name once verified, and the pre-verification name is gone
check(os.path.exists(os.path.join(ROOT, "lib", "account_sinopac.py"))
      and not os.path.exists(os.path.join(ROOT, "lib", "sinopac_futures_account.py")),
      "lib/account_sinopac.py is the 永豐 futures reader (lib/sinopac_futures_account.py renamed)")
# a synthetic row keeps the mechanism itself under test, whatever the real rows say
sys.path.insert(0, os.path.join(ROOT, "runtime"))
rt_traits = importlib.import_module("venue_traits")
real_unverified = set(unverified)
for t in (venue_traits, rt_traits):
    t.TRAITS["zzgate"] = {"verified_modes": (), "reference": "references/exchange-connect.md", "label": "ZZ"}
from lib import venue as chat_venue  # noqa: E402
venue_wiring, chat_venue = importlib.reload(venue_wiring), importlib.reload(chat_venue)
unverified = set(venue_traits.unverified())
check(unverified == real_unverified | {"zzgate"},
      "a row with no verified type is unverified")
check(venue_traits.verified_modes("nosuchvenue") == () and "nosuchvenue" not in venue_traits.unverified(),
      "verified_modes(): a venue without the cell gets () (its own lib stays shut); unverified() leaves agent libs alone")

ws = tempfile.mkdtemp(prefix="vtraits-unverified-")
os.makedirs(os.path.join(ws, "lib"))
os.makedirs(os.path.join(ws, "manager"))
for vid in sorted(unverified) + ["acme"]:
    for kind in ("account", "order"):
        open(os.path.join(ws, "lib", f"{kind}_{vid}.py"), "w").close()
env = {}
for vid in sorted(unverified) + ["acme"]:
    env.update({f"{vid.upper()}_API_KEY": "k", f"{vid.upper()}_SECRET_KEY": "s"})
here = os.getcwd()
os.chdir(ws)
venue_wiring.read_env = lambda path=".env": env
check(venue_wiring.official_venues(env) == ["acme"], "official_venues without a manifest: only the agent-written venue",
      venue_wiring.official_venues(env))
with open("manager/credentials.ui.json", "w") as f:
    json.dump({"ids": sorted(unverified) + ["acme"]}, f)
check(venue_wiring.official_venues(env) == ["acme"],
      "official_venues with the manifest listing them: still only the agent-written venue",
      venue_wiring.official_venues(env))
os.chdir(here)
account_reader = importlib.import_module("account_reader")
account_reader.WORKSPACE = ws
check(account_reader._venues(env) == ["acme"], "runtime/account_reader reads no unverified venue",
      account_reader._venues(env))
from manager import flatten  # noqa: E402
check(flatten._venues({"BINANCE_API_KEY": "k", "BINANCE_SECRET_KEY": "s", **env}) == ["acme", "binance"],
      "manager/flatten lists no unverified venue (binance + acme + the unverified ones bound)",
      flatten._venues({"BINANCE_API_KEY": "k", "BINANCE_SECRET_KEY": "s", **env}))
check(flatten._venues({"BINANCE_API_KEY": "k", "BINANCE_SECRET_KEY": "s", "BITGET_API_KEY": "k",
                       "BITGET_SECRET_KEY": "s", "BITGET_PASSPHRASE": "p"}) == ["binance", "bitget"],
      "manager/flatten: .env with binance and bitget → both (bitget verified)")
for vid in sorted(unverified):
    check(vid not in chat_venue.VENUES and vid in chat_venue._ELSEWHERE, f"{vid}: not bindable from chat")
check("bitget" in chat_venue.VENUES and "bitget" not in chat_venue._ELSEWHERE, "bitget: bindable from chat")
for t in (venue_traits, rt_traits):
    t.TRAITS.pop("zzgate")

# Hyperliquid opening tripwires (spec hyperliquid-trading v13 §16 V, audit hyperliquid-v12 V-2): while verified_modes is
# empty neither path below can be reached; the day it is filled, each of these must already hold or this goes red.
#  1. the machine refuses pasted HYPERLIQUID_* on both public bind paths (USE_CONNECT_FLOW), not bind_check's plain pair
#  2. the desktop daemon's secret line carries the "hyperliquid" slot, or a local flatten cannot sign its closes
if venue_traits.TRAITS["hyperliquid"]["verified_modes"]:
    def _fn_strings(path, name):
        """String constants in the body of top-level def `name` (docstring excluded); None if no such def."""
        fn = next((f for f in ast.parse(open(path, encoding="utf-8").read()).body
                   if isinstance(f, ast.FunctionDef) and f.name == name), None)
        if fn is None:
            return None
        body = fn.body[1:] if ast.get_docstring(fn) is not None else fn.body
        return {n.value for b in body for n in ast.walk(b) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    _cl_path = os.path.join(ROOT, "runtime", "command_listener.py")
    _ld = ast.parse(open(os.path.join(ROOT, "runtime", "local_daemon.py"), encoding="utf-8").read())
    _sla = next((f for f in _ld.body if isinstance(f, ast.FunctionDef) and f.name == "secret_line_all"), None)
    for _fn in ("_cmd_credentials", "_cmd_account_credentials"):
        _strs = _fn_strings(_cl_path, _fn)
        check(_strs is not None and any("USE_CONNECT_FLOW" in v for v in _strs),
              f"Hyperliquid open: {_fn} refuses HYPERLIQUID_* with USE_CONNECT_FLOW (in its body, not a comment)")
    check(_sla is not None and "hyperliquid" in ast.dump(_sla),
          "Hyperliquid open: local_daemon.secret_line_all carries the hyperliquid slot")
else:
    check(True, "Hyperliquid locked (verified_modes empty): the two opening tripwires wait for it")

print(f"\n{'FAILED: ' + str(fails) if fails else 'all passed'}")
sys.exit(1 if fails else 0)
