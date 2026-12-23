"""A rebind whose route clearing failed must not trade the previous account's amounts (spec
.claude/output/specs/stale-route-guard-2026-12-23.md, monorepo root).

`_cmd_credentials` writes the new keys first and clears the old venue's routes last, best-effort. With the
clearing lost (full disk, locked file, the process dying in between) the paper amounts used to open on the real
account at the next 啟動下單. Two layers, each tested without the other:
  1. runtime/command_listener._routing_block refuses the start (NEEDS_ROUTING) while a member's route has no
     key pair in .env;
  2. lib/venue_wiring.route_gate refuses an ENTRY on such a route and lets a close through (market, TWAP, chase).

Same sandbox as tests/check_paper_scenarios.py (its World, its canned OKX answers, network blocked); OKX's
order and position calls are a fake account in memory. Every case runs in its own process and workspace.

Run: cd blave-agent && .venv/bin/python tests/check_stale_route_guard.py [--only NAME]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_paper_scenarios as sandbox  # noqa: E402

ROOT = sandbox.ROOT
B, PX = "BTCUSDT", 50000.0
CASES = {}


def case(fn):
    CASES[fn.__name__] = fn
    return fn


# ── the fake OKX account ─────────────────────────────────────────────────────

class Okx:
    """One net position per symbol; every market order fills at the mark."""

    def __init__(self, w):
        import lib.account_okx as acct
        import lib.order_okx as order
        self.pos, self.orders = {}, []
        w.okx_answers()
        acct.get_positions = lambda env: [
            {"symbol": s, "side": "long" if q > 0 else "short", "size": abs(q), "mark_price": PX}
            for s, q in self.pos.items() if abs(q) > 1e-12]
        order.get_mark_price = lambda env, sym: PX
        order.get_position_mode = lambda env: "net_mode"
        order.get_spot_balances = lambda env: {}
        order.get_contract_rules = lambda env, sym: {
            "step": "0.01", "min_qty": 0.0001, "min_notional": 0.0, "contract_value": 0.01,
            "price_tick": "0.1", "active": True, "equity": False, "category": "COIN"}
        order.place_market_order = self.market
        w.vw._binance_class = lambda sym: "COIN"

    def market(self, env, sym, direction, qty, client_order_id=None, reduce_only=False, **kw):
        sign = (1 if direction == "long" else -1) * (-1 if reduce_only else 1)
        self.pos[sym] = round(self.pos.get(sym, 0.0) + sign * qty, 8)
        self.orders.append((direction, round(qty, 8), bool(reduce_only)))
        return {"order_id": str(len(self.orders)), "status": "filled", "avg_price": PX,
                "executed_qty": qty, "commission": 0.0, "commission_asset": "USDT",
                "client_order_id": client_order_id or ""}


def clock(w):
    """The rejection backoff's clock, moved by hand."""
    t = [time.time()]
    w.pf._backoff_clock = lambda: t[0]
    return t


def rounds(w, n=3):
    outs = [w.round() for _ in range(n)]
    w.eq([o for o in outs if o != "ok"], [], "every round ran")


def told(w):
    return [m for m in w.tg if "先不進新倉" in str(m)]


def rows(w):
    return [r for r in w.order_errors() if "先不進新倉" in str(r.get("error"))]


def says(w, wrong, sym=B, now="OKX"):
    """The refusal's sentence: the old exchange by name, or, for a route that is no text, that the setting is broken and
    is the agent's to fix (a save is refused: broken_route_ways_out)."""
    old = f"下單設定還指到 {'模擬帳戶' if wrong == 'paper' else wrong}" if isinstance(wrong, str) else "交易所設定壞了"
    fix = "到策略組合確認金額，存一次就恢復。" if isinstance(wrong, str) else "請 agent 處理。"
    want = f"{sym} 的{old}，現在連接的是 {now}。先不進新倉，出場照常。{fix}"
    got = [r["error"] for r in rows(w)][-1:]
    w.eq(got, [want], f"{wrong!r}: the sentence")


def route(name, label, **more):
    """The route on disk, both files, as a clearing that failed leaves it."""
    for path in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
        doc = json.load(open(path))
        doc["exchanges"][name] = label
        doc.update(more)
        json.dump(doc, open(path, "w"))


def start_until_on(w):
    """啟動下單; the first press after a rebind may only record the new account."""
    r = None
    for _ in range(3):
        r = w.start()
        if isinstance(r, str) and r.startswith("resumed"):
            break
    if w.cl._local_mode():
        w.sup["running"] = True   # the desktop's own daemon keeps it running, not the supervisor
    return w.check(isinstance(r, str) and r.startswith("resumed"), f"started ({r})")


def on_okx(w, position=1, strategies=(("a1", B),)):
    """OKX bound over paper the normal way, saved and started; each strategy holds `position` × 0.02."""
    names = [s[0] for s in strategies]
    w.fresh(strategies, signals=dict.fromkeys(names, 0), start=False)
    x = Okx(w)
    w.check(isinstance(w.cmd("credentials", env=sandbox.OKX_KEYS), dict), "okx bound over paper")
    r = w.amounts(**dict.fromkeys(names, 1000))
    w.check(not isinstance(r, Exception), f"amounts saved ({r})")
    start_until_on(w)
    for n in names:
        w.sig(n, position)
    rounds(w)
    return x


# ── layer 1: the start ───────────────────────────────────────────────────────

def _break(w, how):
    """What goes wrong between the new keys and the cleared routes; returns the undo."""
    cl = w.cl
    real = cl.atomic_file.replacing, cl._clear_evicted_in_ui_mirror, cl._sweep_env_temps
    bad = {"both": ("portfolio_config.json", "amounts.ui.json"), "mirror": ("amounts.ui.json",)}.get(how, ())

    def replacing(path, *a, **kw):
        if os.path.basename(str(path)) in bad:
            raise OSError(28, "No space left on device")
        return real[0](path, *a, **kw)

    def die(*a, **kw):
        raise SystemExit("killed")
    cl.atomic_file.replacing = replacing
    if how == "died":
        cl._clear_evicted_in_ui_mirror = die
    if how == "died_first":
        cl._sweep_env_temps = die

    def undo():
        cl.atomic_file.replacing, cl._clear_evicted_in_ui_mirror, cl._sweep_env_temps = real
    return undo


def _start_refused(w, how, local):
    sandbox._paper_long_on(w, local)
    n_paper = len(w.paper_fills())
    x = Okx(w)
    undo = _break(w, how)
    try:
        w.cmd("credentials", env=sandbox.OKX_KEYS)
        died = False
    except SystemExit:
        died = True
    undo()
    w.eq(died, how.startswith("died"), "the rebind ended the way this case says")
    env = w.vw.read_env()
    w.check("OKX_API_KEY" in env and "PAPER_API_KEY" not in env, "okx is bound, paper is gone")
    mirror = json.load(open("manager/amounts.ui.json"))
    w.eq(mirror["exchanges"], {"a1": "paper"}, "…and the route the reconciler reads still says paper")
    w.check(w.halted(), "the rebind's pause is on")
    if how != "died_first":
        w.eq(w.vw.detect_venue(env), "okx", "the reconciler would trade on okx")
    for i in (1, 2):
        r = w.start()
        w.check(isinstance(r, RuntimeError) and str(r).startswith("NEEDS_ROUTING") and "「a1」" in str(r),
                f"start {i} without saving: refused ({r})")
        w.check(w.halted(), f"start {i}: still paused")
        w.sup["running"] = True   # a reconciler that runs anyway
        if how == "died_first":   # the manifest is old too: no venue is read as bound
            w.eq([w.round(), w.round()], ["idle", "idle"], "the reconciler idles")
        else:
            rounds(w, 2)
        w.sup["running"] = False
    r = w.start(wait=True)
    w.check(isinstance(r, RuntimeError) and str(r).startswith("NEEDS_ROUTING"), f"start and wait: refused too ({r})")
    w.eq((x.orders, len(w.paper_fills())), ([], n_paper), "0 orders on okx, none on paper")
    if how == "died_first":
        return   # half a bind: the keys are saved again first
    w.check(not isinstance(w.amounts(a1=1000), Exception), "the user saves the same amount")
    start_until_on(w)
    rounds(w)
    w.eq(x.orders, [("long", 0.02, False)], "…and it trades")
    w.sig("a1", 0)
    rounds(w)
    w.eq((x.orders[1:], x.pos[B]), ([("long", 0.02, True)], 0.0), "…and exits")


for _how in ("both", "mirror", "died", "died_first"):
    for _local in (False, True):
        CASES[f"start_{_how}_{'desktop' if _local else 'cloud'}"] = (
            lambda w, h=_how, d=_local: _start_refused(w, h, d))


@case
def start_not_blocked(w):
    """Who must still start: layer 1 reads the .env pairs and the routes, nothing else."""
    cl = w.cl
    os.makedirs("manager", exist_ok=True)

    def asked(env, exchanges, **more):
        open(".env", "w").write("".join(f"{k}=x\n" for k in env))
        for path in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
            json.dump({"amounts": {n: 1000 for n in exchanges}, "exchanges": exchanges, **more}, open(path, "w"))
        return cl._routing_block()

    def pair(vid, secret="SECRET_KEY"):
        return [f"{vid.upper()}_API_KEY", f"{vid.upper()}_{secret}"]
    paper = pair("paper")
    w.eq(asked(paper, {"a1": "paper"}), None, "paper only")
    w.eq(asked(paper + pair("okx"), {"a1": "paper", "a2": "okx"}), None, "paper and a real venue")
    crypto = sorted(f[6:-3] for f in os.listdir("lib") if f.startswith("order_") and f != "order_TEMPLATE.py"
                    and f[6:-3] not in ("paper", "capital", "president", "sinopac"))
    w.check(len(crypto) >= 9, f"the crypto venues: {crypto}")
    for vid in crypto + ["mexc"]:
        w.eq((asked(pair(vid), {"a1": vid}), asked(pair(vid), {"a1": f" {vid.upper()} "})), (None, None),
             f"{vid}: its own label, also upper case and padded")
    for vid, secret in (("capital", "PASSWORD"), ("president", "PASSWORD"), ("sinopac", "SECRET_KEY")):
        w.eq(asked(pair(vid, secret), {"a1": vid}), None, vid)
    cell = {"allocations": {"a1": {"okx__a2": 500}}}
    w.eq(asked(pair("okx"), {"a1": "paper"}, **cell), None, "a member with a cell on an added account is routed there")
    w.eq(asked([], {"a1": "paper"}), None, "nothing bound: the start's own no-venue path")
    os.remove(".env")
    w.eq(cl._routing_block(), None, "no .env at all: the same")

    # and who must not
    r = asked(pair("okx"), {"a1": "okx", "a2": "paper", "a3": ""})
    w.check(str(r).startswith("NEEDS_ROUTING") and "「a2」" in r and "「a3」" in r and "「a1」" not in r, f"names: {r}")
    w.check(str(asked(pair("okx"), {"a1": "okx__a2"})).startswith("NEEDS_ROUTING"),
            "an account id is no route: never cut down to okx")
    w.check(str(asked(["OKX_API_KEY", *pair("bybit")], {"a1": "okx"})).startswith("NEEDS_ROUTING"),
            "half a key pair is not bound")
    for broken in (["okx"], {"id": "okx"}, 7, True):
        w.check(str(asked(pair("okx"), {"a1": broken})).startswith("BAD_ROUTE"), f"a route that is {broken!r}: BAD_ROUTE")
    r = asked(pair("okx"), {"a1": ["okx"]}, allocations={"a1": {"okx": 1000}})
    w.check(str(r).startswith("NEEDS_ROUTING"), f"several accounts: a save writes every route anew ({r})")


@case
def broken_route_ways_out(w):
    """BAD_ROUTE at the start means a save is refused too, and the entry has to go first (references/manager.md);
    one the save can repair says NEEDS_ROUTING. Each way out ends with the strategy trading."""
    cfg, ui = "manager/portfolio_config.json", "manager/amounts.ui.json"

    def put(path, label):
        doc = json.load(open(path))
        if label is None:
            doc["exchanges"].pop("a1")
        else:
            doc["exchanges"]["a1"] = label
        json.dump(doc, open(path, "w"))
    x = on_okx(w, position=0)
    for broken in (["okx"], {"id": "okx"}, 7):
        w.cmd("halt", reason="user")
        put(ui, broken)
        r = w.start()
        w.check(str(r).startswith("NEEDS_ROUTING") and w.halted(), f"{broken!r} in the mirror only: save once ({r})")
        r = w.amounts(a1=1000)
        w.eq((isinstance(r, Exception), json.load(open(ui))["exchanges"]), (False, {"a1": "okx"}), f"…and the save repairs it ({r})")
        start_until_on(w)
        w.cmd("halt", reason="user")
        put(ui, broken)
        put(cfg, broken)
        r = w.start()
        w.check(str(r).startswith("BAD_ROUTE") and "「a1」" in str(r) and w.halted(), f"{broken!r} in both: refused ({r})")
        r = w.amounts(a1=1000)
        w.check(str(r).startswith("BAD_ROUTE"), f"…and a save is refused too ({r})")
        put(cfg, None)
        r = w.start()
        w.check(str(r).startswith("NEEDS_ROUTING") and w.halted(), f"the entry deleted: still not started, save once ({r})")
        r = w.amounts(a1=1000)
        w.check(not isinstance(r, Exception), f"…the save passes ({r})")
        w.eq([json.load(open(p))["exchanges"] for p in (cfg, ui)], [{"a1": "okx"}] * 2, "…and routes it in both files")
        start_until_on(w)
    w.sig("a1", 1)
    rounds(w)
    w.eq(x.orders, [("long", 0.02, False)], "it trades")


@case
def rebind_past_a_broken_route(w):
    """A route that is a list or an object does not stop a rebind halfway: the command answers, the other
    strategies' old routes are cleared in both files, and the broken one is left for BAD_ROUTE to name."""
    files = ("manager/portfolio_config.json", "manager/amounts.ui.json")
    for broken in (["paper"], {"id": "paper"}, 7, None):
        sandbox._paper_long_on(w, False)
        Okx(w)
        for path in files:
            doc = json.load(open(path))
            doc["exchanges"] = {"a0": broken, "a1": doc["exchanges"]["a1"]}   # met before the good one
            doc["amounts"]["a0"] = 100
            json.dump(doc, open(path, "w"))
        r = w.cmd("credentials", env=sandbox.OKX_KEYS)
        w.check(isinstance(r, dict), f"{broken!r}: the rebind answers ({r})")
        w.eq([json.load(open(p))["exchanges"] for p in files], [{"a0": broken, "a1": ""}] * 2,
             f"{broken!r}: a1's old route is cleared in both files, the broken one is not touched")
        r = w.start()
        code = "NEEDS_ROUTING" if broken is None else "BAD_ROUTE"
        w.check(str(r).startswith(code) and "「a0」" in str(r) and w.halted(), f"{broken!r}: still not started ({r})")


@case
def env_unreadable(w):
    """.env that cannot be read says nothing about the routes: no start, and no 'save again'."""
    sandbox._long(w)
    w.cmd("halt", reason="user")
    cl, real = w.cl, w.cl.atomic_file.read_bytes

    def locked(path, *a, **kw):
        if os.path.basename(str(path)) == ".env":
            raise PermissionError(13, "in use")
        return real(path, *a, **kw)
    cl.atomic_file.read_bytes = locked
    r = w.start()
    cl.atomic_file.read_bytes = real
    w.check(isinstance(r, RuntimeError) and str(r).startswith("ENV_UNREADABLE: could not read .env"), f"{r}")
    w.check(w.halted(), "still paused")
    start_until_on(w)


# ── layer 2: a reconciler already running on a stale route ───────────────────

@case
def entry_refused_close_sent(w):
    x = on_okx(w)
    w.eq(x.orders, [("long", 0.02, False)], "0.02 held on okx")
    route("a1", "paper")
    t = clock(w)
    w.sig("a1", 2)
    n = len(w.tg)
    for _ in range(30):   # 5 hours of rounds
        rounds(w, 1)
        t[0] += 600
    w.eq(x.orders[1:], [], "an add on a stale route: nothing sent")
    w.eq(len(told(w)), 1, "…the user is told once")
    w.check(len([r for r in rows(w) if not r.get("silent")]) == 1 and len(rows(w)) <= 2,
            f"…one notice row in order_errors ({rows(w)})")
    w.check(len(w.tg) > n and "模擬" in told(w)[0] and "OKX" in told(w)[0], f"it names both venues ({told(w)})")
    w.sig("a1", 0.5)
    rounds(w)
    w.eq((x.orders[1:], x.pos[B]), ([("long", 0.01, True)], 0.01), "a shrink goes out")
    w.sig("a1", 0)
    rounds(w)
    w.eq((x.orders[2:], x.pos[B]), ([("long", 0.01, True)], 0.0), "so does the exit")
    w.sig("a1", 1)
    rounds(w)
    w.eq(x.orders[3:], [], "from flat: no new position")
    w.check(not isinstance(w.amounts(a1=1000), Exception), "the user saves the amounts")
    rounds(w)
    w.eq(x.orders[3:], [("long", 0.02, False)], "entries are back at the next round, no backoff left over")


def _broken_route_still_exits(w, broken):
    """A route hand-edited into a list, dict or number on a machine without amounts.ui.json (the mirror would hand the
    reconciler strings): the rounds still run, so a shrink and an exit go out, and so does the other strategy's; an
    entry waits for the save."""
    x = on_okx(w, strategies=(("a1", B), ("b1", "ETHUSDT")))
    n = len(x.orders)
    os.remove("manager/amounts.ui.json")
    doc = json.load(open("manager/portfolio_config.json"))
    doc["exchanges"]["a1"] = broken
    json.dump(doc, open("manager/portfolio_config.json", "w"))
    w.sig("a1", 2)
    rounds(w)
    w.eq(x.orders[n:], [], "an add is not sent")
    says(w, broken)
    for position in (0.5, 0):
        w.sig("a1", position)
        rounds(w)
    w.eq((x.orders[n:], x.pos[B]), ([("long", 0.01, True)] * 2, 0.0), "the shrink and the exit go out")
    w.sig("b1", 0)
    rounds(w)
    w.eq((x.orders[n + 2:], x.pos["ETHUSDT"]), ([("long", 0.02, True)], 0.0), "the strategy beside it exits too")


@case
def reconnect_writes_the_list(w):
    """references/manager.md › BAD_ROUTE, nothing listed or no readable list: the same account connected again writes it
    and trading goes on; keys of another exchange are removed, and that pauses."""
    x = on_okx(w)
    listed = "manager/credentials.ui.json"
    for how in ("gone", "broken", "empty"):
        os.remove(listed)
        if how != "gone":
            open(listed, "w").write("{" if how == "broken" else '{"ids": []}')
        w.check(isinstance(w.cmd("credentials", env=sandbox.OKX_KEYS), dict), f"{how}: connected again")
        w.eq((json.load(open(listed))["ids"], w.halted()), (["okx"], False), f"{how}: listed again, not paused")
    w.sig("a1", 0)
    rounds(w)
    w.eq((x.orders[1:], x.pos[B]), ([("long", 0.02, True)], 0.0), "its position is still ours to exit")
    open(".env", "a").write("BYBIT_API_KEY=x\nBYBIT_SECRET_KEY=x\n")
    os.remove(listed)
    w.check(isinstance(w.cmd("credentials", env=sandbox.OKX_KEYS), dict), "connected again beside another exchange's keys")
    w.eq((json.load(open(listed))["ids"], "BYBIT_API_KEY" in w.vw.read_env(), w.halted()), (["okx"], False, True),
         "…those are removed and trading pauses")


for _name, _broken in (("list", ["okx"]), ("dict", {"id": "okx"}), ("number", 7), ("bool", True)):
    CASES[f"broken_route_still_exits_{_name}"] = lambda w, b=_broken: _broken_route_still_exits(w, b)


def _config(w, **routes):
    """Routes edited by hand on a machine without amounts.ui.json (the mirror would hand the reconciler strings)."""
    if os.path.exists("manager/amounts.ui.json"):
        os.remove("manager/amounts.ui.json")
    path = "manager/portfolio_config.json"
    doc = json.load(open(path))
    doc["exchanges"].update(routes)
    json.dump(doc, open(path, "w"))


def _shared_symbol(w, first, later):
    """Two strategies on one symbol are one order under the route of the one read first: the other's wrong route still
    refuses the entry. `first` / `later` = their folders' order, a1's route the wrong one in every pass."""
    x = on_okx(w, strategies=(("a1", B), ("b1", B)))
    w.eq(x.pos[B], 0.04, "both hold on okx")
    real = w.pf.load_states

    def ordered():
        got, unreadable = real()
        return {n: got[n] for n in sorted(got, key=(first, later).index)}, unreadable
    w.pf.load_states = ordered
    for wrong in ("paper", ["okx"], {"id": "okx"}, 7):
        n = len(x.orders)
        _config(w, a1=wrong, b1="okx")
        w.eq(w.pf.aggregate_portfolio()[B]["exchange"], wrong if first == "a1" else "okx", "whose route the order carries")
        for mover in ("a1", "b1"):
            w.sig(mover, 2)
            rounds(w)
            w.eq(x.orders[n:], [], f"{wrong!r}: {mover} adds — not sent")
            w.sig(mover, 1)
            rounds(w)
        w.sig("a1", 0.5)
        rounds(w)
        w.eq((x.orders[n:], x.pos[B]), ([("long", 0.01, True)], 0.03), f"{wrong!r}: a shrink is sent")
        w.sig("a1", 0)
        w.sig("b1", 0)
        rounds(w)
        w.eq((x.orders[n + 1:], x.pos[B]), ([("long", 0.03, True)], 0.0), f"{wrong!r}: the exit is sent")
        w.sig("b1", 1)
        rounds(w)
        w.eq(x.orders[n + 2:], [], f"{wrong!r}: from flat, no new position")
        w.check(bool(rows(w)), f"{wrong!r}: …and the reason is in order_errors")
        says(w, wrong)
        _config(w, a1="okx")
        w.sig("a1", 1)
        rounds(w)
        w.eq(x.pos[B], 0.04, f"{wrong!r}: repaired, entries are back")
    _config(w, a1=["okx"])
    n = len(x.orders)
    w.sig("a1", -1)
    w.sig("b1", -1)
    rounds(w, 5)
    w.eq((x.orders[n:], x.pos[B]), ([("long", 0.04, True)], 0.0), "a flip closes and stays flat")


for _first, _later in (("a1", "b1"), ("b1", "a1")):
    CASES[f"shared_symbol_{_first}_first"] = lambda w, f=_first, l=_later: _shared_symbol(w, f, l)


def _shared_symbol_tw(w, venue):
    """The same on a Taiwan broker, through the reconciler's own order body for it; only the broker lib's send, its
    snapshot and the session clock are faked. b1's route is right and is read first."""
    import importlib
    rec, pf = w.rec, w.pf
    keys = {"capital": "capital_api_key=\ncapital_password=x\n",
            "president": "president_account=x\npresident_password=y\n",
            "sinopac": "sinopac_api_key=x\nsinopac_secret_key=y\n"}[venue]
    open(".env", "w").write(keys)
    json.dump({"ids": [venue]}, open("manager/credentials.ui.json", "w"))
    open("state/sinopac_futures_enabled.json", "w").write("{}")
    json.dump({"amounts": {"b1": 2, "a1": 2}, "exchanges": {"b1": venue, "a1": venue}, "self_ledger": False,
               "asset_specs": {n: {"type": "futures_contracts"} for n in ("a1", "b1")}},
              open("manager/portfolio_config.json", "w"))
    if os.path.exists("manager/amounts.ui.json"):
        os.remove("manager/amounts.ui.json")
    held, sent = {"TXF": 0.0}, []
    lib = importlib.import_module(f"lib.order_{venue}")

    def place(env, sym, action, lots, intent, **kw):
        held["TXF"] += lots if action == "buy" else -lots
        sent.append((action, lots, intent))
        return {"status": "filled", "fill_qty": lots, "avg_fill_price": 20000.0, "symbol": "TXFA7", "seq_no": "1"}
    lib.place_futures_market_order = place
    lib.snapshot_caught_up = lambda *a, **kw: (True, 0, 0)
    for name in ("_tw_close_held", "_tw_halt_close_held", "_tw_entry_held", "_president_login_stopped",
                 "_capital_login_stopped", "_sinopac_login_stopped"):
        setattr(rec, name, lambda *a, **kw: False)
    for name in ("_president_credentials_ready", "_capital_read_after_send"):
        setattr(rec, name, lambda *a, **kw: True)
    for name in ("_capital_nets", "_president_nets", "_sinopac_nets"):
        setattr(rec, name, lambda *a, **kw: {})
    rec._sinopac_acct = lambda: lib
    states = {}
    pf.load_states = lambda: ({n: dict(states[n]) for n in ("b1", "a1")}, {})   # b1 is read first

    def signal(**positions):
        for n, position in positions.items():
            states[n] = {"symbol": "TXF", "position": position, "size": 1}
        for _ in range(3):
            pf.reconcile(get_positions_fn=lambda: {"TXF": {
                "side": "long" if held["TXF"] > 0 else "short" if held["TXF"] < 0 else None,
                "size": abs(held["TXF"]), "exchange": venue}} if held["TXF"] else {},
                place_order_fn=rec.place_order, threshold=rec._symbol_threshold, send_telegram_fn=w.tg.append)
    signal(a1=1, b1=1)
    w.eq((sent, held["TXF"]), ([("buy", 4, "entry")], 4), f"{venue}: both good, 4 lots bought")
    for wrong in (["x"], {"id": venue}, 7, "paper"):
        _config(w, a1=wrong)
        w.eq(pf.aggregate_portfolio()["TXF"]["exchange"], venue, "the order carries b1's route")
        n = len(sent)
        signal(a1=2)
        w.eq(sent[n:], [], f"{venue}, a1 {wrong!r}: a1 adds — not sent")
        signal(a1=1, b1=2)
        w.eq(sent[n:], [], f"{venue}, a1 {wrong!r}: b1 adds — not sent")
        w.check(bool(rows(w)), f"{venue}, a1 {wrong!r}: …and the reason is in order_errors")
        says(w, wrong, "TXF", w.vw._label(venue))
        n = len(sent)
        signal(a1=0.5, b1=1)
        w.eq(sent[n:], [("sell", 1, "reduce")], f"{venue}, a1 {wrong!r}: a shrink is sent")
        signal(a1=0, b1=0)
        w.eq((sent[n + 1:], held["TXF"]), ([("sell", 3, "reduce")], 0), f"{venue}, a1 {wrong!r}: the exit is sent")
        _config(w, a1=venue)
        signal(a1=1, b1=1)
        w.eq(held["TXF"], 4, f"{venue}: a1 repaired, entries are back")
    _config(w, a1=["x"])
    n = len(sent)
    signal(a1=-1, b1=-1)
    w.eq((sent[n:], held["TXF"]), ([("sell", 4, "reduce")], 0), f"{venue}: a flip closes and stays flat")
    gate = w.vw.__dict__.pop("route_gate")
    signal(a1=1, b1=1)
    w.eq(held["TXF"], 4, f"{venue}: beside an older lib with no route_gate, entries go on as before")
    w.vw.route_gate = gate


for _venue in ("capital", "president", "sinopac"):
    CASES[f"shared_symbol_{_venue}"] = lambda w, v=_venue: _shared_symbol_tw(w, v)


def _held_rows(w):
    return [r for r in w.order_errors() if "交易所設定壞了" in str(r.get("error"))]


def _held_told(w):
    return [m for m in w.tg if "交易所設定壞了" in str(m)]


def _two_exchanges(w, other, listed, own_only, broken):
    """The only strategy's route cannot be read and it could mean either exchange: nothing is sent on either one, the
    user is told once, trading is not paused, and the save that repairs the route goes on where it was."""
    x = on_okx(w)
    t = clock(w)
    sent, books = [], {"binance": {B: 0.5, "ETHUSDT": 1.0}}
    if other == "binance":
        import lib.account_binance as acct
        import lib.order_binance as order
        acct.get_positions = lambda env: [{"symbol": s, "side": "long", "size": q, "mark_price": PX}
                                          for s, q in books["binance"].items()]
        order.get_mark_price = lambda env, sym: PX
        for name in ("place_market_order", "close_position"):
            setattr(order, name, lambda *a, _n=name, **kw: sent.append((_n, a[1:])) or {"status": "filled"})
        keys = "BINANCE_API_KEY=x\nBINANCE_SECRET_KEY=y\n"
        routed = "okx"
    else:   # 群益: the strategy is routed there, okx is the one the program must not turn to
        keys = "capital_api_key=\ncapital_password=x\n"
        routed = "capital"
        x.pos["ETHUSDT"] = 1.0
    env = open(".env").read()
    open(".env", "w").write(keys + env)   # met before okx
    if listed:
        json.dump({"ids": [other, "okx"]}, open("manager/credentials.ui.json", "w"))
    else:
        os.remove("manager/credentials.ui.json")
    _config(w, a1=broken)
    if not own_only:
        doc = json.load(open("manager/portfolio_config.json"))
        doc["self_ledger"] = False
        json.dump(doc, open("manager/portfolio_config.json", "w"))
    n, before, t_told = len(x.orders), dict(x.pos), t[0]
    for i in (1, 2, 3):   # exits are held too: told at the first round, not the third
        w.round()
        t[0] += 300
        w.eq(([bool(r.get("silent")) for r in _held_rows(w)], len(_held_told(w))), ([False], 1), f"round {i}: told once")
    for position in (2, 0.5, 0, 1):
        w.sig("a1", position)
        for _ in range(3):
            w.round()
            t[0] += 300
    w.eq((x.orders[n:], x.pos, sent), ([], before, []), f"{routed}'s route is {broken!r}: 0 orders on okx, 0 on {other}")
    loud = [r for r in _held_rows(w) if not r.get("silent")]
    w.eq(len(loud), 1, f"one row for the user ({_held_rows(w)})")
    w.check(bool(loud) and "a1" in loud[0]["error"], "…it names the strategy")
    w.eq(len(_held_told(w)), 1, f"…and one message ({w.tg[-3:]})")
    w.check(bool(loud) and loud[0]["error"].startswith("什麼單都先不送，平倉與停損也不送：「a1」") and loud[0].get("since")
            and "reminder" not in loud[0], f"…saying nothing is sent, due by the machine's own word ({loud})")
    for hours, n_told in ((23, 1), (25, 2), (47, 2), (50, 3), (75, 4)):
        t[0] = t_told + hours * 3600
        w.round()
        w.eq(len(_held_told(w)), n_told, f"{hours} h on: told {n_told} times")
    w.boot()
    w.round()
    w.eq(len(_held_told(w)), 4, "a restarted reconciler does not tell it again")
    w.eq((x.orders[n:], x.pos, sent), ([], before, []), "still 0 orders")
    w.check(not w.halted(), "not paused")
    w.eq([e for e in w.tg if "這一輪沒跑完" in str(e)], [], "no failed round")
    if other == "binance" and own_only:
        _config(w, a1="okx")
        w.sig("a1", 0)
        rounds(w)
        w.eq((x.orders[n:], sent), ([("long", 0.02, True)], []), "the route repaired: the exit goes out on okx only")
        _config(w, a1=broken)
        w.round()
        w.eq(len(_held_told(w)), 5, "broken again: news again, at once")


for _other in ("binance", "capital"):
    for _listed in (False, True):
        for _own in (False, True):
            for _name, _broken in (("list", ["okx"]), ("dict", {"id": "okx"})):
                CASES[f"two_exchanges_{_other}_{'listed' if _listed else 'no_list'}_{'own' if _own else 'account'}_{_name}"] = (
                    lambda w, o=_other, l=_listed, m=_own, b=_broken: _two_exchanges(w, o, l, m, b))


@case
def two_exchanges_neighbour_goes_on(w):
    """Own positions only (the default): a strategy beside the broken one, whose route names the exchange, trades on."""
    x = on_okx(w, strategies=(("a1", B), ("b1", "ETHUSDT")))
    open(".env", "a").write("BINANCE_API_KEY=x\nBINANCE_SECRET_KEY=y\n")
    os.remove("manager/credentials.ui.json")
    _config(w, a1=["okx"])
    n = len(x.orders)
    w.sig("a1", 0)
    w.sig("b1", 0)
    rounds(w, 1)
    w.eq(len(_held_told(w)), 1, "told at the first round")
    w.check(_held_told(w)[0].startswith("🚨 「a1」的單都先不送，平倉與停損也不送："), f"…about a1 only ({_held_told(w)})")
    rounds(w)
    w.eq((x.orders[n:], x.pos), ([("long", 0.02, True)], {B: 0.02, "ETHUSDT": 0.0}), "b1 exits, a1's symbol is held")
    w.eq(len([r for r in _held_rows(w) if not r.get("silent")]), 1, "…and the user is told")


@case
def held_words(w):
    """The row in each language: display names, 200 characters at most with the end kept, printed as is."""
    import re
    pf = w.pf
    ends = {"zh": "再請 agent 處理。", "cn": "再请 agent 处理。", "en": "Then ask your agent."}
    for lang, end in ends.items():
        pf._machine_lang = lambda la=lang: la
        for named in ("趨勢", "策" * 40, "W" * 40):
            for i in range(5):
                os.makedirs(f"strategies/s{i}", exist_ok=True)
                open(f"strategies/s{i}/strategy.py", "w", encoding="utf-8").write(f'DISPLAY_NAME = "{named[:-1]}{i}"\n')
            for k in (1, 2, 5):
                for everything in (False, True):
                    text = pf._route_held_words([f"s{i}" for i in range(k)], everything)
                    w.check(len(text) <= 200 and text.endswith(end) and "{" not in text and named[:1] in text
                            and not re.match(r"\[order_reject:|close-all|[A-Z][A-Z0-9_]+:", text)
                            and not re.search("BAD_ROUTE|references/|route", text), f"{lang} {k} {everything}: {len(text)} {text}")
    pf._machine_lang = lambda: "en"
    w.check(pf._route_held_words(["x1", "x2", "x3"], True).startswith("No orders are going out, stops included: the exchange "
            "settings for “x1” and 2 more are broken."), "English names one")
    pf._machine_lang = lambda: "zh"
    w.check(pf._route_held_words(["x1", "x2", "x3"], False).startswith("「x1」、「x2」等 3 支的單"), "no display name: the code")


@case
def older_wiring_still_exits(w):
    """A half-updated workspace, lib/venue_wiring.py without the route checks here: the rounds go on, exits too."""
    x = on_okx(w)
    _config(w, a1=["okx"])
    del w.vw.unknown_routes, w.vw.venue_guessed
    w.sig("a1", 0)
    rounds(w)
    w.eq((x.orders[1:], x.pos[B]), ([("long", 0.02, True)], 0.0), "the exit goes out")


@case
def one_exchange_no_list_still_exits(w):
    """No list, one exchange with keys (永豐's keys from before its bind do not count): nothing to guess, exits go out."""
    x = on_okx(w)
    open(".env", "a").write("sinopac_api_key=x\nsinopac_secret_key=y\n")
    os.remove("manager/credentials.ui.json")
    _config(w, a1=["okx"])
    w.sig("a1", 0)
    rounds(w)
    w.eq((x.orders[1:], x.pos[B]), ([("long", 0.02, True)], 0.0), "the exit goes out")


@case
def flip_closes_and_stays_flat(w):
    x = on_okx(w)
    route("a1", "paper")
    w.sig("a1", -1)
    rounds(w, 5)
    w.eq((x.orders[1:], x.pos[B]), ([("long", 0.02, True)], 0.0), "long → short: closed, the short never opened")
    w.check(bool(rows(w)), "…and the reason is in order_errors")


def _flip_async(w, spec):
    """long → short on a stale route, executed in a background thread: the close runs to the end, and the round
    after it (flat, short still wanted) opens nothing."""
    x = on_okx(w)
    real, styles = w.ex._launch, []

    def launch(key, style, target, args, diff, reduce_only, deadline_s):
        styles.append((style, reduce_only))
        return real(key, style, target, args, diff, reduce_only, deadline_s)
    w.ex._launch = launch
    resting = {}

    def place(usd, px, cid, buy, sold=0.0):
        qty = round(abs(usd) / px, 8)
        x.market({}, B, "short" if buy else "long", qty, cid, reduce_only=True)
        resting["o"] = {"status": "filled", "orig_qty": qty, "executed_qty": qty, "avg_price": px}
        return {"order_id": "9", "status": "open"}
    w.vw.auto_limit_toolkit = lambda sym, reduce_only=False: {
        "venue": "okx", "bbo": lambda: (PX, PX), "unit_cost": lambda buy: PX, "netted_room": lambda buy: 0.0,
        "place": place, "status": lambda oid: resting["o"], "cancel": lambda oid: {"status": "gone"}}
    r = w.cmd("execution", execution={"a1": spec})
    w.check(not isinstance(r, Exception), f"style saved ({r})")
    route("a1", "paper")
    w.sig("a1", -1)
    rounds(w, 5)
    w.check(bool(styles) and all(ro for _, ro in styles) and str(styles[0][0]).startswith(spec["type"]),
            f"only the close was launched, as {spec['type']} ({styles})")
    w.eq((x.pos[B], {o[2] for o in x.orders[1:]}, round(sum(o[1] for o in x.orders[1:]), 8)), (0.0, {True}, 0.02),
         "closed in full, no opening order")
    w.eq(w.book(venue="okx"), {}, "the book is flat too")
    n = len(x.orders)
    rounds(w, 3)
    w.check(len(x.orders) == n and bool(rows(w)), "…and it stays flat, the reason in order_errors")


@case
def flip_twap(w):
    _flip_async(w, {"type": "twap", "duration_min": 5})


@case
def flip_chase(w):
    _flip_async(w, {"type": "chase"})


@case
def paper_amounts_never_open(w):
    """The incident itself with layer 1 gone: the pause lifted some other way."""
    sandbox._long(w)
    x = Okx(w)
    undo = _break(w, "both")
    w.cmd("credentials", env=sandbox.OKX_KEYS)
    undo()
    w.cl._ack_bind_reset()
    w.guard.clear_halt("test")
    w.boot()
    w.check("account guard" in w.round() and w.halted(), "the empty account trips the account guard first")
    w.guard.clear_halt("test")
    rounds(w, 5)
    w.check(bool(rows(w)), "past it too, the entry is refused for its route")
    w.eq(x.orders, [], "0 orders on okx")


@case
def every_style(w):
    """TWAP and chase are refused before a thread starts; a close still gets one."""
    on_okx(w)
    launched = []
    w.ex._launch = lambda key, style, target, args, diff, reduce_only, deadline_s: launched.append((style, reduce_only)) or False
    w.vw.auto_limit_toolkit = lambda sym, reduce_only=False: {"venue": "okx"}
    for spec in ({"type": "twap", "duration_min": 5}, {"type": "chase"}):
        w.ex.resolve_execution = lambda c, s=spec: s
        launched.clear()
        try:
            w.ex.dispatch_order(B, 1000.0, exchange="paper")
            err = None
        except RuntimeError as e:
            err = str(e)
        w.check(err is not None and "先不進新倉" in err and not launched, f"{spec['type']} entry refused ({err})")
        w.ex.dispatch_order(B, -1000.0, reduce_only=True, exchange="paper")
        w.eq([r for _, r in launched], [True], f"{spec['type']} close launched")
        launched.clear()
        w.ex.dispatch_order(B, 1000.0, exchange="OKX")
        w.eq([r for _, r in launched], [False], f"{spec['type']} entry on the bound venue launched")


@case
def labels(w):
    """route_gate on its own: which labels pass an entry."""
    def entry(env, label, **kw):
        open(".env", "w").write("".join(f"{k}=x\n" for k in env))
        try:
            w.vw.route_gate(B, label, **kw)
            return "sent"
        except RuntimeError:
            return "refused"
    okx, bybit = ["OKX_API_KEY", "OKX_SECRET_KEY", "OKX_PASSPHRASE"], ["BYBIT_API_KEY", "BYBIT_SECRET_KEY"]
    for label in (None, "", "okx", "OKX", " okx "):
        w.eq(entry(okx, label), "sent", f"okx bound, label {label!r}")
    for label in ("paper", "bybit", "okx__a2", "mexc"):
        w.eq((entry(okx, label), entry(okx, label, reduce_only=True)), ("refused", "sent"),
             f"okx bound, label {label!r}: entry refused, close sent")
    for broken in (["okx"], {"id": "okx"}, 7, True):
        w.eq((entry(okx, broken), entry(okx, broken, reduce_only=True)), ("refused", "sent"), f"okx bound, route {broken!r}")
        try:
            w.vw.auto_place_order(B, 1000.0, exchange=broken)
            err = None
        except RuntimeError as e:
            err = str(e)
        w.check(str(err).startswith("BTCUSDT 的交易所設定壞了，現在連接的是 OKX。"), f"…the market path says so too ({err})")
    w.eq(entry(okx + bybit, "bybit"), "sent", "two bound: left to auto_place_order's own refusal")


@case
def added_account(w):
    """An added account's own process: its route is its venue, whatever the saved `exchanges` says
    (lib/portfolio.account_config), so the gate never stops it."""
    open(".env", "w").write("BINANCE_API_KEY=x\nBINANCE_SECRET_KEY=y\n"
                            "OKX__A2_API_KEY=x\nOKX__A2_SECRET_KEY=y\nOKX__A2_PASSPHRASE=z\n")
    doc = {"amounts": {"a1": 0}, "exchanges": {"a1": "binance"}, "allocations": {"a1": {"okx__a2": 500}}}
    for path in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
        json.dump(doc, open(path, "w"))
    w.eq(w.cl._routing_block(), None, "the start is not held")
    code = ("from lib import portfolio, venue_wiring as vw\n"
            "label = portfolio.load_portfolio_config()['exchanges']['a1']\n"
            "vw.route_gate('BTCUSDT', label)\n"
            "try:\n    vw.route_gate('BTCUSDT', 'paper')\n    stale = 'sent'\n"
            "except RuntimeError:\n    stale = 'refused'\n"
            "print(label, vw.detect_venue(vw.read_env()), stale)\n")
    for account, want in (("okx__a2", "okx okx refused"), ("binance", "binance binance refused")):
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "BLAVE_ACCOUNT": account, "PYTHONPATH": w.ws + os.pathsep + os.environ["PYTHONPATH"]})
        w.eq(r.stdout.strip(), want, f"{account}: its own entry passes ({r.stderr[-300:]})")


@case
def real_bind_names(w):
    """The label a save writes and the pair the start reads are the same id, under each venue's real key names."""
    from lib import venue_traits
    names = {"hyperliquid": ["HYPERLIQUID_API_KEY", "HYPERLIQUID_SECRET_KEY"], "okx": list(sandbox.OKX_KEYS),
             "paper": sandbox.PAPER_KEYS}
    for vid, row in venue_traits.TRAITS.items():
        if row.get("cred_env"):
            names[vid] = list(row["cred_env"])
    names.setdefault("capital", ["CAPITAL_API_KEY", "CAPITAL_PASSWORD"])
    w.check({"president", "sinopac", "capital"} <= set(names), f"the TW brokers are here: {sorted(names)}")
    import save_routing
    for vid, keys in sorted(names.items()):
        open(".env", "w").write("".join(f"{k}=x\n" for k in keys))
        kept, default = save_routing.plan({"a1": ""}, save_routing.bound_ids(w.ws))
        w.eq(default, vid, f"{vid}: what a save routes to")
        for path in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
            json.dump({"amounts": {"a1": 100}, "exchanges": {"a1": default}}, open(path, "w"))
        w.eq(w.cl._routing_block(), None, f"{vid}: …and the start takes it")


@case
def reboot_keeps_the_rebind_pause(w):
    """A reboot's own reconnect never asks _routing_block: the rebind's pause must still be there."""
    sandbox._long(w)
    x = Okx(w)
    undo = _break(w, "both")
    w.cmd("credentials", env=sandbox.OKX_KEYS)
    undo()
    cl = w.cl
    with open(cl.BOOT_RECORD, "w") as f:
        f.write("boot-1")
    cl._boot_marker = lambda: "boot-2"
    cl._downtime_write_stamp(time.time() - 5)
    cl._machine_restart_check()
    w.check("rebind" in str((w.halt_info() or {}).get("reason")), f"still the rebind's pause ({w.halt_info()})")
    w.boot()
    for _ in range(3):
        w.round()
    w.eq(x.orders, [], "0 orders on okx")


@case
def halt_release_no_way_round(w):
    """lib/halt_release keeps refusing while Blave has an amount or a position (it never reads the routes)."""
    from lib import halt_release
    x = on_okx(w)
    route("a1", "paper")
    w.cmd("halt", reason="user")

    def refused():
        try:
            halt_release.release_self_ordering_halt()
        except halt_release.HaltReleaseRefused as e:
            return str(e)
        return None
    w.check(bool(refused()) and w.halted(), "an amount and a position: refused, still paused")
    for path in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
        doc = json.load(open(path))
        doc["amounts"]["a1"] = 0
        json.dump(doc, open(path, "w"))
    w.check(x.pos[B] == 0.02 and bool(refused()) and w.halted(), "amount 0, the position still in the book: refused")


@case
def report_flag(w):
    w.eq(w.pr._workspace_has_route_gate(), True, "both halves here")
    src = open("lib/venue_wiring.py", encoding="utf-8").read()
    open("lib/venue_wiring.py", "w", encoding="utf-8").write(src.replace("def route_gate(", "def _old("))
    w.eq(w.pr._workspace_has_route_gate(), False, "an older workspace lib: false")
    os.remove("lib/venue_wiring.py")
    w.eq(w.pr._workspace_has_route_gate(), False, "no lib: false")


# ── runner ───────────────────────────────────────────────────────────────────

def child(name, ws):
    import traceback
    w = sandbox.World(ws, ROOT)
    try:
        CASES[name](w)
    except Exception:
        traceback.print_exc()
        print(f"FAIL {name} raised")
        return 1
    return 1 if w.fails else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--child")
    ap.add_argument("--ws")
    ap.add_argument("--only")
    a = ap.parse_args()
    if a.child:
        return child(a.child, a.ws)
    names = [a.only] if a.only else list(CASES)
    base, red = tempfile.mkdtemp(prefix="stale-route-"), []
    with open(os.path.join(base, "sitecustomize.py"), "w") as f:
        f.write(sandbox.SITECUSTOMIZE)
    try:
        for name in names:
            ws = sandbox.make_ws(ROOT, base)
            env = sandbox._child_env(base, ROOT)
            for k in ("BLAVE_AGENT_WORKSPACE", "BLAVE_AGENT_HOME", "BLAVECLAW_HOME", "BLAVE_AGENT_BASE"):
                env[k] = ws
            print(f"== {name}", flush=True)
            r = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", name, "--ws", ws],
                               cwd=ws, env=env, capture_output=True, text=True, timeout=sandbox.CHILD_TIMEOUT_S)
            print(r.stdout + (r.stderr if r.returncode else ""), flush=True)
            if r.returncode or "ok   " not in r.stdout:
                red.append(name)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print(f"{len(red)} FAILED: {red}" if red else "ALL OK")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
