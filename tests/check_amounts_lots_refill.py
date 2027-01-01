"""An amount saved as money is never read as lots (command_listener._refilled_lots).

A strategy's amount can predate its lot spec: SYMBOL changed to a 台指期 contract after the money was filled in, or
could not be read then. On a TW broker that number is lots, so a save routing it there unchanged is refused, by name,
with nothing written; a new number is taken and gets the spec. Lots already on a broker save as before, spec or not.

Run: cd blave-agent && .venv/bin/python tests/check_amounts_lots_refill.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="amounts-lots-refill-")
WS = os.path.join(BASE, "workspace")
for d in ("manager", "state", "strategies/s", "strategies/other"):
    os.makedirs(os.path.join(WS, d))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
os.chdir(WS)
import command_listener as cl  # noqa: E402

cl.reconciler_absent = lambda: True   # if_idle

CONFIG, MIRROR = (os.path.join(WS, "manager", n) for n in ("portfolio_config.json", "amounts.ui.json"))
BROKERS = ("president", "capital", "sinopac", "fubon")
SPECS = cl._TXF_ASSET_SPECS
fails = 0
cl._sync_strategy_crons = lambda names: None
cl._sinopac_trades = cl._fubon_trades = lambda: True   # both connected; their connect flows are not under test
bound = set()
cl.save_routing.bound_ids = lambda ws: set(bound)
with open(os.path.join(WS, "manager", "wait_for_bar.py"), "w") as f:
    f.write("# present\n")


def check(cond, msg, detail=""):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond else f"  {detail}"))
    fails += 0 if cond else 1


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def symbol(name, sym):
    d = os.path.join(WS, "strategies", name)
    with open(os.path.join(d, "strategy.py"), "w") as f:
        f.write(f'STRATEGY_NAME = "{name}"\nSYMBOL = "{sym}"\nINTERVAL = "1h"\n')
    with open(os.path.join(d, "stats.json"), "w") as f:
        json.dump({"symbol": sym, "trades": 3}, f)


def at(venue, amounts, routes=None, specs=None):
    """The machine with `venue` bound, holding this saved config."""
    bound.clear()
    bound.add(venue)
    doc = {"amounts": amounts, "exchanges": routes if routes is not None else {n: "" for n in amounts}}
    with open(CONFIG, "w") as f:
        json.dump(dict(doc, asset_specs=specs or {}), f)
    with open(MIRROR, "w") as f:
        json.dump(doc, f)


def save(amounts, **more):
    try:
        cl._cmd_amounts(dict(more, amounts=amounts))
    except ValueError as e:
        return str(e)
    return None


symbol("other", "TXF")
for venue in BROKERS:
    for sym in SPECS:
        symbol("s", sym)
        at(venue, {"s": 10000})
        was = open(CONFIG).read(), open(MIRROR).read()
        err = save({"s": 10000})
        check(err == "LOTS_REFILL: 「s」的金額要改成口數，再存一次。" and (open(CONFIG).read(), open(MIRROR).read()) == was,
              f"{venue} {sym}: 10,000 of money is not saved as 10,000 lots, nothing written", err)
        err = save({"s": 2})
        cfg = load(CONFIG)
        check(err is None and cfg["asset_specs"]["s"] == SPECS[sym] and cfg["exchanges"]["s"] == venue and load(MIRROR)["amounts"] == {"s": 2},
              f"{venue} {sym}: filled in again it saves, with the {sym} spec", (err, cfg))
        check(save({"s": 2}) is None and save({"s": 3}) is None and load(CONFIG)["amounts"]["s"] == 3, f"{venue} {sym}: … and the saves after it are ordinary ones")

    symbol("s", "TMF")
    at(venue, {"s": 10000, "other": 500, "b": 0})
    err = save({"s": 10000, "other": 500, "b": 0})
    check(err == "LOTS_REFILL: 「other」、「s」的金額要改成口數，再存一次。", f"{venue}: every one of them at once, 0 is none of them", err)
    check(save({"s": 10000, "other": 1, "b": 0}) == "LOTS_REFILL: 「s」的金額要改成口數，再存一次。" and load(CONFIG)["amounts"]["other"] == 500,
          f"{venue}: one changed, the other named again, nothing saved")
    at(venue, {"s": 3, "other": 500})
    check(save({"s": 3, "other": 500}, lots_ok=["s"]) == "LOTS_REFILL: 「other」的金額要改成口數，再存一次。"
          and save({"s": 3, "other": 1}, lots_ok=["s"]) is None and load(CONFIG)["amounts"] == {"s": 3, "other": 1}
          and load(CONFIG)["asset_specs"] == {"s": SPECS["TMF"], "other": SPECS["TXF"]}, f"{venue}: the same number typed again is lots, only for the one named", load(CONFIG))
    at(venue, {"s": 10000})
    check(save({"s": 10000}, if_idle=True) == "LOTS_REFILL: 「s」的金額要改成口數，再存一次。", f"{venue}: the save after connecting is refused the same way")
    spec = {"s": dict(SPECS["TMF"], margin=1)}
    at(venue, {"s": 2}, specs=spec)
    check(save({"s": 2}) is None and load(CONFIG)["asset_specs"] == spec and load(CONFIG)["exchanges"]["s"] == venue, f"{venue}: lots with a spec save unchanged after a rebind, the spec as it was")
    at(venue, {"s": 2}, {"s": venue})
    check(save({"s": 2, "other": 1}) is None and "s" not in load(CONFIG)["asset_specs"], f"{venue}: lots already there without a spec save as before")
    check(save({"s": 5, "other": 1}) is None and load(CONFIG)["amounts"]["s"] == 5, f"{venue}: … and change as before")
    at(venue, {"s": 10000})
    check(save({"s": 0}) is None and load(CONFIG)["amounts"]["s"] == 0 and save({"s": 2}) is None and load(CONFIG)["asset_specs"]["s"] == SPECS["TMF"],
          f"{venue}: 0 always saves; a number after it is a new one")
    at(venue, {"s": 10000, "other": 1}, {"s": "", "other": venue}, {"other": dict(SPECS["TXF"])})
    check(save({"other": 1}) is None and "s" not in load(CONFIG)["amounts"], f"{venue}: … as does taking it out")

symbol("s", "TMF")
at("paper", {"s": 10000}, {"s": "paper"})
check(save({"s": 10000}) is None and "s" not in load(CONFIG)["asset_specs"], "paper: money stays money")
at("fubon", {"s": 10000}, specs={"s": {"type": "tw_stock"}})
check(save({"s": 10000}) is not None and save({"s": 2}) is None and load(CONFIG)["asset_specs"]["s"] == SPECS["TMF"], "a spec of another kind of thing is no lot spec")
at("fubon", {"s": 10000})
os.remove(os.path.join(WS, "strategies", "s", "stats.json"))
check(save({"s": 10000}) is None, "a symbol that cannot be read is not judged, as in the market check")

# several accounts: the original one is the one a rebind changes; a cell typed on an added one is new
fold = cl._refilled_lots
symbol("s", "TMF")
own, money = [("s", "fubon", 2)], {"s": 10000}
check(fold(own, [], money, {"s": ""}, {}, BROKERS) == {"s"} and fold(own, [("s", "paper", 10000)], money, {"s": ""}, {}, BROKERS) == set()
      and fold([], [("s", "fubon", 10000)], money, {"s": "paper"}, {}, BROKERS) == set()
      and fold([("s", "fubon", 10000)], [("s", "paper", 10000)], money, {"s": ""}, {}, BROKERS, ["s"]) == set(), "no spec while the same strategy has money on paper")
at("paper", {"s": 10000}, {"s": "paper"})
check(save({"s": 10000}, lots_ok=["s"]) is None and "s" not in load(CONFIG)["asset_specs"], "paper: … whatever lots_ok says")
for bad in ("s", {"s": 1}, [1], None):
    check("lots_ok" in str(save({"s": 10000}, lots_ok=bad)), f"lots_ok {bad!r} is refused")

print("\nALL PASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
