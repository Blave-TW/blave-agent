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


def heard(w, words):
    """What the user is told: the platform sends a row that is due (`since`, not `silent`; api agent_overview._error_events: an
    order_error, P1) where the machine has its events channel, else the machine does. Both at once would count twice."""
    from lib import events
    rows_due = [r["error"] for r in w.order_errors() if words in str(r.get("error")) and r.get("since") and not r.get("silent")]
    return (rows_due if events._resolve() is not None else []) + [m for m in w.tg if words in str(m)]


FIELDS = ("route_held", "route_old", "route_now", "route_symbols", "route_old_linked")


def no_channel():
    from lib import events
    events._resolve = lambda: None


def told(w):
    return heard(w, "新倉先不送")


def rows(w):
    return [r for r in w.order_errors() if "新倉先不送" in str(r.get("error"))]


def says(w, wrong, sym=B, now="OKX"):
    """The refusal's sentence: the old exchange by name, or, for a route that is no text, that the setting is broken and
    is the agent's to fix (a save is refused: broken_route_ways_out)."""
    old = f"下單設定還指到{({'paper': '模擬帳戶', 'okx': ' OKX'}).get(wrong, f' {wrong}')}" if isinstance(wrong, str) else "交易所設定壞了"
    fix = "到「策略組合」確認金額，存一次就恢復。" if isinstance(wrong, str) else "請 agent 處理。"
    want = f"{sym} 的{old}，現在連接的是{' ' if now.isascii() else ''}{now}。新倉先不送，平倉與停損照常。{fix}"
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
                    and f[6:-3] not in ("paper", "capital", "president", "sinopac", "fubon"))
    w.check(len(crypto) >= 9, f"the crypto venues: {crypto}")
    for vid in crypto + ["mexc"]:
        w.eq((asked(pair(vid), {"a1": vid}), asked(pair(vid), {"a1": f" {vid.upper()} "})), (None, None),
             f"{vid}: its own label, also upper case and padded")
    for vid, secret in (("capital", "PASSWORD"), ("president", "PASSWORD"), ("sinopac", "SECRET_KEY"), ("fubon", "CA_PASSWORD")):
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
def entry_refused_no_channel(w):
    no_channel()
    entry_refused_close_sent(w)


@case
def entry_refused_close_sent(w):
    x = on_okx(w)
    w.eq(x.orders, [("long", 0.02, False)], "0.02 held on okx")
    route("a1", "paper")
    t = clock(w)
    w.sig("a1", 2)
    for _ in range(30):   # 5 hours of rounds
        rounds(w, 1)
        t[0] += 600
    w.eq(x.orders[1:], [], "an add on a stale route: nothing sent")
    w.eq(len(told(w)), 1, "…the user is told once")
    w.check(len([r for r in rows(w) if not r.get("silent")]) == 1 and len(rows(w)) <= 2,
            f"…one notice row in order_errors ({rows(w)})")
    w.check("模擬" in told(w)[0] and "OKX" in told(w)[0], f"it names both venues ({told(w)})")
    w.eq({tuple(str(r.get(f)) for f in FIELDS) for r in rows(w)}, {("entry", "paper", "okx", "['BTCUSDT']", "False")},
         "…every row says Blave held it, new positions only, and which exchange the setting names")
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


def _shared_symbol_tw(w, venue, first="b1"):
    """The same on a Taiwan broker, through the reconciler's own order body for it; only the broker lib's send, its
    snapshot and the session clock are faked. b1's route is right; `first` is read first."""
    import importlib
    rec, pf = w.rec, w.pf
    keys = {"capital": "capital_api_key=\ncapital_password=x\n",
            "president": "president_account=x\npresident_password=y\n",
            "sinopac": "sinopac_api_key=x\nsinopac_secret_key=y\n",
            "fubon": "fubon_api_key=x\nfubon_ca_password=y\nfubon_person_id=z\nfubon_ca_path=c\n"}[venue]
    open(".env", "w").write(keys)
    json.dump({"ids": [venue]}, open("manager/credentials.ui.json", "w"))
    for name in ("sinopac", "fubon"):
        open(f"state/{name}_futures_enabled.json", "w").write("{}")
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
                 "_capital_login_stopped", "_sinopac_login_stopped", "_fubon_login_stopped", "_fubon_preopen_held"):
        setattr(rec, name, lambda *a, **kw: False)
    for name in ("_president_credentials_ready", "_capital_read_after_send"):
        setattr(rec, name, lambda *a, **kw: True)
    for name in ("_capital_nets", "_president_nets", "_sinopac_nets", "_fubon_nets", "_fubon_columns"):
        setattr(rec, name, lambda *a, **kw: {})
    rec._sinopac_acct = rec._fubon_acct = lambda: lib
    states = {}
    pf.load_states = lambda: ({n: dict(states[n]) for n in (("b1", "a1") if first == "b1" else ("a1", "b1"))}, {})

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
    for wrong in (["x"], {"id": venue}, 7, "paper", "okx") if first == "b1" else ("paper", "okx"):
        _config(w, a1=wrong)
        w.eq(pf.aggregate_portfolio()["TXF"]["exchange"], venue if first == "b1" else wrong, "whose route the row carries")
        n = len(sent)
        signal(a1=2)
        w.eq(sent[n:], [], f"{venue}, a1 {wrong!r}: a1 adds — not sent")
        signal(a1=1, b1=2)
        w.eq(sent[n:], [], f"{venue}, a1 {wrong!r}: b1 adds — not sent")
        row = (rows(w) or [{}])[-1]
        w.eq((row.get("route_held"), row.get("route_old"), row.get("route_now"), row.get("route_old_linked")),
             ("entry", *((wrong, venue, False) if isinstance(wrong, str) else (None, venue, None))),
             f"{venue}, a1 {wrong!r}: …and the reason is in order_errors, as held")
        says(w, wrong, "TXF", w.vw._label(venue))
        n = len(sent)
        signal(a1=0.5, b1=1)
        w.eq(sent[n:], [("sell", 1, "reduce")], f"{venue}, a1 {wrong!r}: a shrink is sent")
        signal(a1=0, b1=0)
        w.eq((sent[n + 1:], held["TXF"]), ([("sell", 3, "reduce")], 0), f"{venue}, a1 {wrong!r}: the exit is sent")
        _config(w, a1=venue)
        signal(a1=1, b1=1)
        w.eq(held["TXF"], 4, f"{venue}: a1 repaired, entries are back")
    if first == "a1":
        return
    _config(w, a1=["x"])
    n = len(sent)
    signal(a1=-1, b1=-1)
    w.eq((sent[n:], held["TXF"]), ([("sell", 4, "reduce")], 0), f"{venue}: a flip closes and stays flat")
    gate = w.vw.__dict__.pop("route_gate")
    signal(a1=1, b1=1)
    w.eq(held["TXF"], 4, f"{venue}: beside an older lib with no route_gate, entries go on as before")
    w.vw.route_gate = gate


for _venue in ("capital", "president", "sinopac", "fubon"):
    CASES[f"shared_symbol_{_venue}"] = lambda w, v=_venue: _shared_symbol_tw(w, v)
    CASES[f"shared_symbol_{_venue}_wrong_first"] = lambda w, v=_venue: _shared_symbol_tw(w, v, first="a1")


def _held_rows(w):
    return [r for r in w.order_errors() if "交易所設定壞了" in str(r.get("error"))]


def _held_told(w):
    return heard(w, "交易所設定壞了")


def _two_exchanges(w, other, listed, own_only, broken, channel=True):
    """The only strategy's route cannot be read and it could mean either exchange: nothing is sent on either one, the
    user is told once, trading is not paused, and the save that repairs the route goes on where it was."""
    if not channel:
        no_channel()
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
    w.eq({(r.get("route_held"), str(r.get("route_strategies"))) for r in _held_rows(w)}, {("all", "['a1']")}, "…every row says Blave holds all orders")
    w.eq(len(_held_told(w)), 1, f"…and one notice ({w.tg[-3:]})")
    w.check(bool(loud) and loud[0]["error"].startswith("什麼單都先不送，平倉與停損也不送。「a1」") and loud[0].get("since")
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
    CASES[f"two_exchanges_{_other}_no_channel"] = lambda w, o=_other: _two_exchanges(w, o, True, True, ["okx"], channel=False)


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
    w.check(_held_told(w)[0].startswith("有策略的單先不送，平倉與停損也不送。「a1」的"), f"…about a1 only ({_held_told(w)})")
    rounds(w)
    w.eq({(r.get("route_held"), str(r.get("route_strategies")), str(r.get("route_symbols"))) for r in _held_rows(w)},
         {("part", "['a1']", "['BTCUSDT']")}, "…and the row says so")
    w.eq((x.orders[n:], x.pos), ([("long", 0.02, True)], {B: 0.02, "ETHUSDT": 0.0}), "b1 exits, a1's symbol is held")
    w.eq(len([r for r in _held_rows(w) if not r.get("silent")]), 1, "…and the user is told")


def _elsewhere_rows(w):
    return [r for r in w.order_errors() if r.get("route_held") == "elsewhere"]


def _elsewhere_told(w):
    return heard(w, "refusing to trade it on the wrong venue") + heard(w, "ask your agent to walk you through it")


def _bind_binance(w):
    """Binance's keys beside OKX's. → what would be sent to it."""
    sent = []
    import lib.order_binance as order
    for name in ("place_market_order", "close_position", "place_limit_order"):
        if hasattr(order, name):
            setattr(order, name, lambda *a, _n=name, **kw: sent.append(_n) or {"status": "filled"})
    open(".env", "a").write("BINANCE_API_KEY=x\nBINANCE_SECRET_KEY=y\n")
    json.dump({"ids": ["binance", "okx"]}, open("manager/credentials.ui.json", "w"))
    return sent


def _elsewhere(w, style, channel=True, own_only=True):
    """Two strategies' settings still name another exchange whose keys are here too. What they hold is on the one traded on:
    exits and shrinks go there, no entry, no add, and of a flip only the close; one notice for both at the first round, then
    every 24 h. An account traded whole (`own_only` false): exits held too."""
    if not channel:
        no_channel()
    x = on_okx(w, strategies=(("a1", B), ("b1", "ETHUSDT"), ("c1", "SOLUSDT")))
    t, sent = clock(w), _bind_binance(w)
    for path in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
        doc = json.load(open(path))
        for n in ("a1", "b1"):
            doc["exchanges"][n] = "binance"
        doc["exchanges"].update(c1="okx", d1="okx", e1="okx")   # most name okx: that is where this machine trades
        if style:
            spec = {"type": style, **({"duration_min": 1} if style == "twap" else {})}
            doc["execution_default"] = spec
            doc["execution"] = {n: spec for n in ("a1", "b1")}
        if not own_only:
            doc["self_ledger"] = False
        json.dump(doc, open(path, "w"))
    w.eq(w.vw.detect_venue(w.vw.read_env()), "okx", "it trades on okx")
    launched = []
    if style == "chase":
        import lib.execute as execute
        w.vw.auto_limit_toolkit = lambda symbol, *a, **kw: {"venue": "okx"}
        execute._launch = lambda key, _style, _fn, args, diff, reduce_only, **kw: launched.append(
            (key, round(diff), reduce_only, args[4])) or False
    told_of = _elsewhere_told if not own_only else told
    kind, others = ("entry", "elsewhere") if own_only else ("elsewhere", "entry")
    n, start, t0 = len(x.orders), dict(x.pos), t[0]
    w.round()
    w.eq(len(told_of(w)), 1, f"told at the first round, no order due ({w.order_errors()})")
    flat = {**start, B: 0.0, "ETHUSDT": 0.0}
    # a flip's second leg, a1 at -1, is held for good. This fake account fills no chase, nor is one sent when exits are held
    for a, b, out, after in ((2, 2, [], start), (0.5, 1, [0.01], {**start, B: 0.01}), (-1, 1, [0.01], {**start, B: 0.0}),
                             (-1, 0, [0.02], flat), (1, 1, [], flat), (-1, -1, [], flat), (0, 0, [], flat)):
        w.sig("a1", a)
        w.sig("b1", b)
        m = len(x.orders)
        for _ in range(3):
            w.round()
            t[0] += 300
        if style == "chase" or not own_only:
            out, after = [], start
        w.eq((x.orders[m:], x.pos), ([("long", q, True) for q in out], after), f"signals {a}, {b}: only what reduces, on okx")
    w.eq(sent, [], "nothing on binance")
    w.eq(set(launched), {(B, -500, True, "okx"), (B, -1000, True, "okx"), ("ETHUSDT", -1000, True, "okx")} if style == "chase" and own_only else set(),
         "a chase is started for the exits and the shrink only, on okx")
    w.eq([[r.get(f) for f in FIELDS + ("route_strategies", "exchange", "silent")] for r in w.order_errors() if r.get("route_held") == kind],
         [[kind, "binance", "okx", [B, "ETHUSDT"], True, ["a1", "b1"], "okx", None]], "one row for both, on the exchange the positions are on")
    w.eq([(r["route_old_held"], r["own_only"]) for r in w.order_errors() if r.get("route_held") == kind], [([], own_only)],
         "…nothing of Blave's left on the other, and whether the whole account is traded")
    w.eq([r for r in w.order_errors() if r.get("route_held") != kind], [], f"…and no other row, none that says {others}")
    w.eq(len(told_of(w)), 1, "…told once")
    if own_only:
        w.eq(told_of(w)[0].rsplit("⚠️ Order failed BTCUSDT,ETHUSDT: ")[-1],
             f"BTCUSDT、ETHUSDT 的下單設定還指到 {w.vw._label('binance')}，現在用的是 OKX，兩家都連著。新倉先不送，平倉與停損照常。"
             "先別解除連接，請 agent 帶你處理。", "…that exits go on, that a save does not lift it and who does")
    if style != "chase":   # this fake account has no limit orders
        m = len(x.orders)
        w.sig("c1", 0)
        rounds(w, 1)
        w.eq((len(x.orders[m:]), x.pos["SOLUSDT"]), (1, 0.0), "the strategy beside them exits")
    for hours, n_told in ((23, 1), (25, 2), (47, 2), (50, 3)):
        t[0] = t0 + hours * 3600
        w.round()
        w.eq(len(told_of(w)), n_told, f"{hours} h on: told {n_told} times")
    w.boot()
    w.round()
    w.eq(len(told_of(w)), 3, "a restarted reconciler does not tell it again")
    if style or not own_only:
        return
    _config(w, a1="okx")
    w.sig("a1", 1)
    w.sig("b1", 1)
    rounds(w)
    w.eq(len(told_of(w)), 4, "one of the two repaired: the group is another one, told")
    w.eq((x.pos[B], x.pos["ETHUSDT"]), (0.02, 0.0), "…its entries are back, the other's still wait")
    _config(w, b1="okx")
    rounds(w)
    w.eq(x.pos["ETHUSDT"], 0.02, "both repaired")
    w.eq(len(told_of(w)), 4, "…nothing more to tell")
    _config(w, b1="binance")
    w.round()
    w.eq(len(told_of(w)), 5, "wrong again: news again, at once")


for _style in (None, "chase", "twap"):
    CASES[f"elsewhere_{_style or 'market'}"] = lambda w, s=_style: _elsewhere(w, s)
    CASES[f"elsewhere_{_style or 'market'}_account"] = lambda w, s=_style: _elsewhere(w, s, own_only=False)
CASES["elsewhere_no_channel"] = lambda w: _elsewhere(w, None, channel=False)


def _elsewhere_shared(w, first, later, own_only):
    """One symbol, a1's setting names the other exchange and b1's the one traded on. Whichever is read first: no entry, no
    add, told at the first round, and the exits go. By the first one's route alone it was all held or all sent."""
    x = on_okx(w, strategies=(("a1", B), ("b1", B)))
    t, sent, real = clock(w), _bind_binance(w), w.pf.load_states

    def ordered():
        got, unreadable = real()
        return {n: got[n] for n in sorted(got, key=(first, later).index)}, unreadable
    w.pf.load_states = ordered
    _config(w, a1="binance", b1="okx", c1="okx", d1="okx")
    if not own_only:
        doc = json.load(open("manager/portfolio_config.json"))
        doc["self_ledger"] = False
        json.dump(doc, open("manager/portfolio_config.json", "w"))
    w.eq(w.pf.aggregate_portfolio()[B]["exchange"], "binance" if first == "a1" else "okx", "whose route the row carries")
    w.eq(x.pos[B], 0.04, "both hold on okx")
    w.round()
    w.eq(len(told(w)), 1, f"told at the first round ({w.order_errors()})")

    def moved(a, b, orders, pos, what):
        n = len(x.orders)
        w.sig("a1", a)
        w.sig("b1", b)
        for _ in range(3):
            w.round()
            t[0] += 300
        w.eq((x.orders[n:], x.pos[B], sent), ([("long", q, True) for q in orders], pos, []), what)
    moved(2, 1, [], 0.04, "a1 adds: not sent")
    moved(1, 2, [], 0.04, "b1 adds: not sent")
    moved(0.5, 1, [0.01], 0.03, "a1 shrinks")
    moved(0.5, 0, [0.02], 0.01, "b1 exits")
    moved(-1, 0, [0.01], 0.0, "a1 flips: the close alone")
    moved(0, 1, [], 0.0, "b1 enters from flat: not sent")
    w.eq([[r.get(f) for f in FIELDS + ("route_strategies", "exchange", "silent")] for r in w.order_errors()],
         [["entry", "binance", "okx", [B], True, ["a1"], "okx", None]], "one row, it names a1")
    w.eq(len(told(w)), 1, "…told once")
    _config(w, a1="okx")
    rounds(w)
    w.eq(x.pos[B], 0.02, "repaired: b1's entry goes")


for _first, _later in (("a1", "b1"), ("b1", "a1")):
    for _own in (True, False):
        CASES[f"elsewhere_shared_{_first}_first_{'own' if _own else 'account'}"] = (
            lambda w, f=_first, l=_later, o=_own: _elsewhere_shared(w, f, l, o))


@case
def elsewhere_save_keeps_it(w):
    """Both exchanges connected: a save of the amounts keeps the route, so the notice does not say one lifts it; the row says
    the old one is connected. Disconnected, the row and the words change and the save lifts it."""
    x = on_okx(w)
    _bind_binance(w)
    env = open(".env").read()
    for path in ("manager/portfolio_config.json", "manager/amounts.ui.json"):
        doc = json.load(open(path))
        doc["exchanges"].update(a1="binance")
        json.dump(doc, open(path, "w"))
    w.vw.detect_venue = lambda env: "okx"   # one strategy, so its route would say where this machine trades
    linked = lambda *routes: [w.vw.route_linked(r) for r in routes]
    w.eq(linked("okx", "binance", " Binance ", "paper", "capital", "myvenue"), [True, True, True, False, False, False], "what is connected")
    saved = lambda: json.load(open("manager/portfolio_config.json"))["exchanges"]["a1"]
    w.sig("a1", 2)
    rounds(w)
    w.check(not isinstance(w.amounts(a1=1000), Exception) and saved() == "binance", f"a save keeps it ({saved()})")
    rounds(w)
    last = w.order_errors()[-1]
    w.eq((last["route_held"], last["route_old_linked"], "存一次就恢復" in last["error"], x.pos[B]), ("entry", True, False, 0.02), "not lifted, nor said to be")
    json.dump({"ids": ["okx"]}, open("manager/credentials.ui.json", "w"))
    w.eq(linked("binance"), [False], "keys in .env that the page did not connect: a save does not route there")
    json.dump({"ids": ["binance", "okx"]}, open("manager/credentials.ui.json", "w"))
    open(".env", "w").write(env.replace("BINANCE_SECRET_KEY=y\n", ""))
    w.eq(linked("binance"), [False], "half a pair is not connected")
    open(".env", "w").write(env.replace("BINANCE_API_KEY=x\nBINANCE_SECRET_KEY=y\n", ""))
    json.dump({"ids": ["okx"]}, open("manager/credentials.ui.json", "w"))
    rounds(w)
    last = w.order_errors()[-1]
    w.eq((last["route_held"], last["route_old_linked"], "存一次就恢復" in last["error"], x.pos[B]), ("entry", False, True, 0.02), "disconnected: one save lifts it")
    w.check(not isinstance(w.amounts(a1=1000), Exception) and saved() == "okx", f"…and does ({saved()})")
    if w.halted():
        start_until_on(w)
    rounds(w)
    w.eq(x.pos[B], 0.04, "entries are back")
    from lib import accounts
    accounts.env_unreadable = lambda *a: True
    w.eq(linked("okx"), [None], ".env not read: not known")


@case
def venue_tie(w):
    """Two exchanges bound and as many strategies on each: every process trades on the same one, the one Blave holds a position on."""
    on_okx(w)
    _bind_binance(w)
    seed = json.load(open("manager/ledger_seed.json"))
    rows = {"okx": {f"okx|{B}": {"size": 1000, "qty": 0.02}}, "binance": {f"binance|{B}": {"size": -1000, "qty": -0.02}}}
    at = {"ts": "2099-01-01T00:00:00"}
    code = "import sys; sys.path.insert(0, '.'); import lib.venue_wiring as v; print('on', v.detect_venue(v.read_env()))"
    even, more = {"a1": "okx", "b1": "binance"}, {"a1": "okx", "b1": "binance", "c1": "okx"}
    for routes, holds, want in ((even, ("okx",), "okx"), (even, ("binance",), "binance"), (even, (), "binance"),
                                (even, ("okx", "binance"), "binance"), (more, (), "okx"), (more, ("binance",), "okx")):
        json.dump({"exchanges": routes}, open("manager/portfolio_config.json", "w"))
        flat = {f"{v}|{B}": {"size": 0, "qty": 0} for v in rows}
        json.dump({**seed, "symbols": {k: {**r, **at, "venue": k.split("|")[0]} for k, r in
                                       {**flat, **{k: r for v in holds for k, r in rows[v].items()}}.items()}},
                  open("manager/ledger_seed.json", "w"))
        if os.path.exists("manager/amounts.ui.json"):
            os.remove("manager/amounts.ui.json")
        got = [subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": str(seed)}).stdout.strip() for seed in range(12)]
        w.eq(got, ["on " + want] * 12, f"{sorted(routes.values())}, held on {holds}, twelve processes")


BINANCE_KEYS = {"BINANCE_API_KEY": "bnkey-1234", "BINANCE_SECRET_KEY": "bnsecret-5678"}  # gitleaks:allow


class Binance:
    """The other exchange: one net position per symbol, market orders fill at the mark, and the stops of Blave's that rest there."""

    def __init__(self, w):
        import lib.account_binance as acct
        import lib.order_binance as order
        self.pos, self.orders, self.stops, self.asked = {}, [], [], []
        w.cl._binance_bind_check = lambda env: {"checked": True, "code": "OK"}
        acct.get_account_id = lambda env: "bn-1"
        acct.get_equity = lambda env: {"equity": 1000.0, "currency": "USDT"}
        acct.get_holdings = lambda env: []
        acct.get_positions = lambda env: [{"symbol": s, "side": "long" if q > 0 else "short", "size": abs(q), "mark_price": PX}
                                          for s, q in self.pos.items() if abs(q) > 1e-12]
        order.get_mark_price = lambda env, sym: PX
        order.get_position_mode = lambda env: "oneway"
        order.get_spot_balances = lambda env: {}
        order.get_contract_rules = lambda env, sym: {"step": "0.001", "min_qty": 0.001, "min_notional": 0.0, "contract_value": 1.0,
                                                     "price_tick": "0.1", "active": True}
        order.place_market_order = self.market
        order._request = self.request

    def market(self, env, sym, direction, qty, client_order_id=None, reduce_only=False, **kw):
        sign = (1 if direction == "long" else -1) * (-1 if reduce_only else 1)
        self.pos[sym] = round(self.pos.get(sym, 0.0) + sign * qty, 8)
        self.orders.append((sym, direction, round(qty, 8), bool(reduce_only)))
        return {"order_id": str(len(self.orders)), "status": "filled", "avg_price": PX, "executed_qty": qty, "commission": 0.0,
                "commission_asset": "USDT", "client_order_id": client_order_id or ""}

    def request(self, method, path, env, params=None, **kw):
        self.asked.append((method, path))
        if path.endswith("openAlgoOrders"):
            return list(self.stops)
        if method == "POST" and path.endswith("algoOrder"):
            self.stops.append({"algoId": len(self.stops) + 1, **params})
            return {"algoId": len(self.stops)}
        raise RuntimeError(f"not faked: {method} {path}")


def _later(w, n=4):
    """`n` rounds 70 s apart: the account guard asks about an account that reads empty at the third."""
    off = [0.0]

    class Clock:
        time = staticmethod(lambda: time.time() + off[0])
        __getattr__ = lambda self, name: getattr(time, name)
    w.rec.time = Clock()
    outs = []
    for _ in range(n):
        outs.append(w.round())
        off[0] += 70
    return outs


def _tied(w, own=True, moved=True):
    """a1 (BTC) and b1 (ETH) opened on OKX; then Binance beside it, the user's own XRP there, and b1's setting on it: one
    strategy each. `moved` False: b1 holds nothing when its setting changes."""
    x = on_okx(w, strategies=(("a1", B), ("b1", "ETHUSDT")))
    if not moved:
        w.sig("b1", 0)
        rounds(w)
    b = Binance(w)
    b.pos["XRPUSDT"] = 1.0
    open(".env", "a").write("".join(f"{k}={v}\n" for k, v in BINANCE_KEYS.items()))
    json.dump({"ids": ["binance", "okx"]}, open("manager/credentials.ui.json", "w"))
    route("b1", "binance", **({} if own else {"self_ledger": False}))
    w.boot()
    return x, b


on = lambda w: w.vw.detect_venue(w.vw.read_env())


def _venue_tie_exits(w, own, moved):
    """The tie's exchange is the one that holds what Blave opened, the later by name here: its exits go there, nothing opens or
    closes on the other, and the exit that empties the book does not move this process to the other."""
    x, b = _tied(w, own, moved)
    n = len(x.orders)
    for step, signal in ((), ("b1", 1)), (("a1 exits",), ("a1", 0)), (("b1 exits",), ("b1", 0)), (("b1 long again",), ("b1", 1)):
        w.eq(_later(w), ["ok"] * 4, f"{step}: every round ran")
        w.eq((on(w), b.orders, b.pos, w.halted()), ("okx", [], {"XRPUSDT": 1.0}, False), f"{step}: on okx, Binance not touched, no question")
        w.sig(*signal)
    w.eq(_later(w), ["ok"] * 4, "every round ran")
    w.eq((on(w), b.orders, b.pos, w.halted()), ("okx", [], {"XRPUSDT": 1.0}, False), "empty now, still on okx")
    # b1's own exit: its setting names Binance, so a machine trading the whole account does not send it (_routes_elsewhere)
    exits = 1 + (own and moved)
    w.eq((x.orders[n:], x.pos["ETHUSDT"]), ([("long", 0.02, True)] * exits, 0.02 if moved and not own else 0.0), "what okx got: the exits only")
    w.boot()   # the book is empty: by name, except where Binance's XRP would then be closed as Blave's
    w.eq(_later(w), ["ok"] * 4, "restarted: every round ran")
    w.eq((on(w), b.pos["XRPUSDT"]), ("binance" if own else "okx", 1.0), "restarted: the user's own on Binance stays")


for _own in (True, False):
    for _moved in (True, False):
        CASES[f"venue_tie_exits_{'own' if _own else 'account'}_{'held' if _moved else 'flat'}"] = lambda w, o=_own, m=_moved: _venue_tie_exits(w, o, m)


def _venue_tie_unread(w, own, what):
    """The file that settles the tie does not read at a start: no order on either, told, and it goes on where it was once it does.
    A process that settled it before stays where it is."""
    x, b = _tied(w, own, True)
    w.eq((_later(w), on(w)), (["ok"] * 4, "okx"), "settled")
    path = {"seed": "manager/ledger_seed.json", "orders": "manager/orders.jsonl"}[what]
    kept, n = open(path).read(), len(x.orders)
    w.sig("a1", 0)

    def lost():
        os.remove(path)
        open(path, "w").write("{") if what == "seed" else os.mkdir(path)
    lost()
    w.eq(on(w), "okx", "settled before: not read again")
    w.vw._tie.update(of=(), on="okx", known=False)   # the tie is new to this process
    w.eq((on(w), w.vw._tie["known"]), ("okx", False), "not read: the one it was on")
    w.boot()
    said, held = lambda: heard(w, "讀不到帳本"), lambda: [r for r in w.order_errors() if r.get("route_held") == "all"]
    for i in (1, 2, 3, 4):
        w.eq(w.round(), "ok", "a round")
        w.eq((x.orders[n:], b.orders, w.halted()), ([], [], False), f"round {i}: nothing sent, not paused")
        w.eq((len(said()), len(held()) >= 1), (int(i >= 3), True), f"round {i}: on the page from the first, told at the third, once")
    w.eq([(r["route_held_why"], r["route_strategies"], r["own_only"]) for r in held()][-1:], [("book_unreadable", ["a1", "b1"], own)], "the row")
    w.eq(_held_rows(w), [], "no setting is said to be broken")
    os.rmdir(path) if what == "orders" else os.remove(path)
    open(path, "w").write(kept)
    rounds(w)
    w.eq((on(w), x.orders[n:], b.orders), ("okx", [("long", 0.02, True)], []), "read again: the exit goes out on okx")
    lost()
    w.boot()
    w.round()
    w.round()
    w.eq(len(said()), 1, "unread anew: counted from the first round again")
    held_now = lambda: w.vw.venue_guessed(w.pf.load_portfolio_config())
    w.eq((held_now(), w.vw.tie_unread()), (["a1", "b1"], True), "every order held")
    json.dump({"ids": ["okx"]}, open("manager/credentials.ui.json", "w"))
    w.eq((held_now(), w.vw.tie_unread(), on(w)), ([], False, "okx"), "one of them disconnected: held no more, in the same process")


@case
def traded_last(w):
    """The whole account traded: the exchange of the last fill, and a line that does not read after it is not passed over."""
    _tied(w, False, False)
    ok, bn, bad = '{"symbol": "A", "exchange": "okx"}\n', '{"symbol": "A", "exchange": "binance"}\n', '{"symbol": "A", "exch\n'

    def last(*lines):
        open("manager/orders.jsonl", "w").write("".join(lines))
        try:
            return w.vw._traded_last(("binance", "okx"))
        except ValueError:
            return "not read"
    w.eq([last(ok, bn), last(bn, ok, "\n"), last(bn, ok, '{"symbol": "A", "exchange": "paper"}\n'), last()], ["binance", "okx", "okx", None], "the last one's")
    w.eq([last(bad, ok), last(ok, bad), last(bad), last(ok, "[1]\n")], ["okx"] + ["not read"] * 3, "a broken line before it, after it, nothing else, no row")
    w.sig("a1", 0)
    w.vw.blave_holds = lambda venue: []
    open("manager/orders.jsonl", "w").write(ok + bad)
    w.boot()
    w.eq((w.round(), w.vw.tie_unread()), ("ok", True), "every order held, none on the first by name")


for _own in (True, False):
    for _what in ("seed", "orders"):
        CASES[f"venue_tie_unread_{_what}_{'own' if _own else 'account'}"] = lambda w, o=_own, f=_what: _venue_tie_unread(w, o, f)


@case
def venue_tie_asks_files_only(w):
    """Settling the tie asks no exchange for a position, and not which exchange this machine is on (that is the question)."""
    x, b = _tied(w)
    import lib.account_okx as okx, lib.account_binance as binance

    def no(*a, **kw):
        raise AssertionError("asked")
    real = w.pf.book_venue, okx.get_positions, binance.get_positions
    w.pf.book_venue = okx.get_positions = binance.get_positions = no
    try:
        w.eq((on(w), w.vw._tie["known"]), ("okx", True), "settled from the files")
    finally:
        w.pf.book_venue, okx.get_positions, binance.get_positions = real
    w.vw._tie.update(of=(), on=None, known=False)
    w.eq((w.pf.book_venue(), w.vw._tie["known"]), ("okx", True), "asked by the book itself first: the same")
    route("b1", "okx")
    w.eq(on(w), "okx", "no longer a tie")
    route("a1", "binance")
    route("b1", "binance")
    w.eq(on(w), "binance", "…the most strategies, whatever the book holds")
    doc = json.load(open("manager/ledger_seed.json"))
    doc["symbols"]["binance|SOLUSDT"] = {"size": 1000, "qty": 10, "ts": "2099-01-01T00:00:00", "venue": "binance"}
    json.dump(doc, open("manager/ledger_seed.json", "w"))
    route("a1", "okx")
    w.eq(on(w), "binance", "a tie anew is settled anew: both hold, the first by name")


def _left_on_old(w):
    """a1 (BTC) opened on Binance, its stop there. Then OKX beside it and in use, by the other two strategies; b1 (ETH) is held there."""
    w.fresh((("a1", B), ("b1", "ETHUSDT"), ("c1", "SOLUSDT")), signals=dict.fromkeys(("a1", "b1", "c1"), 0), start=False)
    x, b = Okx(w), Binance(w)
    w.check(isinstance(w.cmd("credentials", env=BINANCE_KEYS), dict), "binance bound")
    w.amounts(a1=1000, b1=1000, c1=1000)
    start_until_on(w)
    w.sig("a1", 1)
    rounds(w)
    import lib.order_binance as order
    order.place_protective_orders(w.vw.read_env(), B, "long", sl_price=45000)
    w.eq((b.pos, len(b.stops)), ({B: 0.02}, 1), "a1 on binance, its stop there")
    open(".env", "a").write("".join(f"{k}={v}\n" for k, v in sandbox.OKX_KEYS.items()))
    json.dump({"ids": ["binance", "okx"]}, open("manager/credentials.ui.json", "w"))
    route("b1", "okx")
    route("c1", "okx")
    os.remove("manager/last_reconcile.json")   # else the empty OKX is asked about first
    w.boot()
    w.sig("b1", 1)
    rounds(w)
    w.eq((on(w), x.pos), ("okx", {"ETHUSDT": 0.02}), "okx in use, b1 there")
    return x, b


_books = lambda w: (w.book(venue="okx"), w.book(venue="binance"))
_BTC, _ETH = {B: (0.02, 1000.0)}, {"ETHUSDT": (0.02, 1000.0)}


def _go_on(w, wait=False):
    """The amounts saved once, then 啟動下單."""
    w.check(not isinstance(w.amounts(a1=1000, b1=1000, c1=1000), Exception), "saved")
    for _ in range(3):
        r = w.start(wait=wait)
        if isinstance(r, str) and r.startswith("resumed"):
            break
    w.check(isinstance(r, str) and r.startswith("resumed"), f"started ({r})")
    w.boot()
    rounds(w, 5)


def _left_on_the_old_exchange(w, wait):
    """Both connected: nothing closes a1 on Binance, and the notice does not say its exit goes. The exchange in use connected
    again: Binance is disconnected, its position, its stop and Blave's record of them stay, and a1 opens again on OKX unless
    the user waits for a new signal."""
    x, b = _left_on_old(w)
    w.sig("a1", 0)
    rounds(w)
    w.eq((b.pos, len(b.stops), len(b.orders)), ({B: 0.02}, 1, 1), "a1's exit is sent nowhere")
    row = [r for r in w.order_errors() if r.get("route_held") == "entry"][-1]
    w.eq((row["route_old"], row["route_old_held"], row["route_old_linked"]), ("binance", [B], True), "the row says what is left there")
    w.eq(row["error"], "BTCUSDT 的下單設定還指到 Binance，現在用的是 OKX，兩家都連著。新倉先不送，Blave 也不會平 Binance 的部位。"
                       "先別解除連接，請 agent 帶你處理。", "the sentence")
    w.sig("a1", 1)
    asked = len(b.asked)
    w.check(isinstance(w.cmd("credentials", env=sandbox.OKX_KEYS), dict), "OKX connected again")
    w.eq((b.pos, len(b.stops), _books(w), w.halted()), ({B: 0.02}, 1, (_ETH, _BTC), True), "all of it stays, trading paused")
    _go_on(w, wait)
    w.eq((x.pos.get(B, 0.0), x.pos["ETHUSDT"]), (0.0 if wait else 0.02, 0.02), "a1 on OKX too, unless it waits; b1 not twice")
    w.sig("a1", 0)
    rounds(w)
    w.eq((x.pos.get(B, 0.0), b.pos, len(b.stops), len(b.orders), b.asked[asked:]), (0.0, {B: 0.02}, 1, 1, []), "its exit: OKX's only")


CASES["left_on_the_old_exchange"] = lambda w: _left_on_the_old_exchange(w, False)
CASES["left_on_the_old_exchange_wait"] = lambda w: _left_on_the_old_exchange(w, True)


@case
def disconnect_only_the_old_one(w):
    """解除連接 of Binance alone: Blave's record of it is emptied, OKX's kept."""
    x, b = _left_on_old(w)
    w.cmd("credentials_remove", env=list(BINANCE_KEYS), clear_book=True)
    w.eq((b.pos, len(b.stops), _books(w), w.halted()), ({B: 0.02}, 1, (_ETH, {}), True), "the position and its stop stay, as the user's")
    _go_on(w)
    w.eq((x.pos, b.pos), ({"ETHUSDT": 0.02, B: 0.02}, {B: 0.02}), "a1 on both, b1 once")


@case
def disconnect_every_exchange(w):
    """解除連接 of every one, then OKX again: both records are emptied, so what is still held on OKX is bought on top of."""
    x, b = _left_on_old(w)
    w.cmd("credentials_remove", env=list(BINANCE_KEYS) + list(sandbox.OKX_KEYS), clear_book=True)
    w.check(isinstance(w.cmd("credentials", env=sandbox.OKX_KEYS), dict), "OKX connected again")
    w.eq((x.pos, _books(w)), ({"ETHUSDT": 0.02}, ({}, {})), "both positions are the user's now")
    _go_on(w)
    w.eq((x.pos, b.pos), ({"ETHUSDT": 0.04, B: 0.02}, {B: 0.02}), "b1 on top, a1 on both")


@case
def gone_exchange_still_holds(w):
    """The setting names an exchange no longer connected and Blave's record still holds a position there: the entry is refused
    without saying its exits go."""
    x, b = _left_on_old(w)
    env = open(".env").read()
    open(".env", "w").write(env.replace("BINANCE_API_KEY=bnkey-1234\nBINANCE_SECRET_KEY=bnsecret-5678\n", ""))  # gitleaks:allow
    json.dump({"ids": ["okx"]}, open("manager/credentials.ui.json", "w"))
    w.sig("a1", 2)
    rounds(w)
    row = [r for r in w.order_errors() if r.get("route_held") == "entry"][-1]
    w.eq((row["route_old_held"], row["route_old_linked"], x.pos.get(B, 0.0)), ([B], False, 0.0), "the row")
    w.eq(row["error"], "BTCUSDT 的下單設定還指到 Binance，現在連接的是 OKX。新倉先不送。Blave 在 Binance 開的 BTCUSDT 如果還在，"
                       "先到 Binance app 只平掉 Blave 那一份。再到「策略組合」確認金額，存一次就恢復。", "the sentence")
    log = open("manager/orders.jsonl").read()
    held = lambda text: open("manager/orders.jsonl", "w").write(text) and [w.vw.left_behind(v) for v in ("binance", "okx", "paper")]
    w.eq(held("".join(line[:-20] + "\n" if '"exchange": "binance"' in line else line for line in log.splitlines(True))),
         [None, ["ETHUSDT"], []], "its fills do not read: not known, the other's are")
    w.eq(held(log), [[B], ["ETHUSDT"], []], "they do")
    walk = w.pf._ledger_walk
    w.pf._ledger_walk = lambda v=None: 1 / 0 if v == "binance" else walk(v) if v else walk()
    w.eq(w.vw.left_behind("binance"), None, "the book not read: not known")
    try:
        w.vw.route_gate(B, "binance")
    except RuntimeError as e:
        w.pf._book_rejection(w.pf._RejectBackoff(False), B, "binance", e, 100, False, [])
    row = w.order_errors()[-1]
    w.check("route_old_held" not in row and row["own_only"] is True and "平倉與停損照常" not in row["error"], f"…the row does not say it is empty ({row})")


@case
def linked_as_a_save_counts(w):
    """route_linked counts a pair as a save of the amounts does (runtime/save_routing._venue_cred_ids)."""
    ids = w.cl.save_routing._venue_cred_ids
    if os.path.exists("manager/credentials.ui.json"):
        os.remove("manager/credentials.ui.json")
    pairs = (("okx", "OKX_API_KEY=a\nOKX_SECRET_KEY=b\nOKX_PASSPHRASE=c\n", True), ("okx", "OKX_API_KEY=a\n", False),
             ("okx", "OKX_SECRET_KEY=b\nOKX_PASSPHRASE=c\n", False), ("okx", "okx_api_key=a\nokx_password=b\n", True),
             ("president", "president_account=a\npresident_url=b\n", False), ("president", "president_account=a\npresident_password=b\n", True),
             ("sinopac", "sinopac_api_key=a\nsinopac_ca_path=b\n", False), ("fubon", "fubon_api_key=a\nfubon_ca_password=b\n", True),
             ("capital", "capital_api_key=\ncapital_password=b\n", True), ("data_x", "DATA_X_API_KEY=a\nDATA_X_SECRET_KEY=b\n", False),
             ("admin", "admin_api_key=a\nadmin_password=b\n", False), ("blave", "BLAVE_API_KEY=a\nBLAVE_SECRET_KEY=b\n", False))
    for venue, env, want in pairs:
        open(".env", "w").write(env)
        w.eq((w.vw.route_linked(venue), venue.upper() in {i.upper() for i in ids(env.splitlines())}), (want, want),
             f"{venue}: {[line.split('=')[0] for line in env.split()]}")


@case
def held_symbols_words(w):
    """entry_held_words with more than one symbol."""
    words = lambda n, **kw: w.vw.entry_held_words([f"S{i}USDT" for i in range(n)], "paper", "okx", **{"linked": False, **kw})
    tail = "下單設定還指到模擬帳戶，現在連接的是 OKX。新倉先不送，平倉與停損照常。到「策略組合」確認金額，存一次就恢復。"
    w.eq([words(n) for n in (1, 3, 5)], ["S0USDT 的" + tail, "S0USDT、S1USDT、S2USDT 的" + tail, "S0USDT、S1USDT、S2USDT 等 5 個標的，" + tail], "1, 3, 5")
    held = lambda **kw: w.vw.entry_held_words(["S0USDT"], "binance", "okx", **kw)
    gone, both = "S0USDT 的下單設定還指到 Binance，現在連接的是 OKX。", "S0USDT 的下單設定還指到 Binance，現在用的是 OKX"
    ask, not_closed = "先別解除連接，請 agent 帶你處理。", "，Blave 也不會平 Binance 的部位。"
    w.eq([held(linked=k, left=left) for k in (True, None) for left in ([], ["S0USDT"], None)],
         [both + b + "新倉先不送" + e + ask for b in ("，兩家都連著。", "。") for e in ("，平倉與停損照常。", not_closed, "。")],
         "connected, or not known to be: nothing held there, something, not known")
    w.eq(held(linked=False, left=None), gone + "新倉先不送。到「策略組合」確認金額，存一次就恢復。", "gone, what it holds not known: nothing said of the exits")
    w.eq([held(linked=False, left=[f"S{i}USDT" for i in range(n)]).split("開的 ")[1].split("先到")[0] for n in (1, 3, 5)],
         ["S0USDT 如果還在，", "S0USDT、S1USDT、S2USDT 如果還在，", "S0USDT、S1USDT、S2USDT 等 5 個標的如果還在，"], "what is left there")
    w.eq([w.vw.entry_held_words(["TXF"], "capital", now, linked=linked, left=["TXF"]) for now, linked in (("president", True), ("okx", False))],
         ["TXF 的下單設定還指到群益，現在用的是統一期貨，兩家都連著。新倉先不送，Blave 也不會平群益的部位。先別解除連接，請 agent 帶你處理。",
          "TXF 的下單設定還指到群益，現在連接的是 OKX。新倉先不送。Blave 在群益開的 TXF 如果還在，先到群益 app 只平掉 Blave 那一份。"
          "再到「策略組合」確認金額，存一次就恢復。"], "a Chinese name takes no spaces")
    w.eq(w.vw.elsewhere_words("binance", "okx", True, [f"S{i}USDT" for i in range(5)]),
         "Order settings for S0USDT, S1USDT, S2USDT and 2 more point to Binance, but OKX is in use and both are connected. "
         "Don’t disconnect yet, ask your agent to walk you through it.", "exits held too")
    w.eq([w.vw.entry_held_words(["S0USDT"], "binance", "paper", linked=k, left=[]).split("現在")[1].split("。")[0] for k in (False, True)]
         + [w.vw.entry_held_words(["S0USDT"], "", "paper", broken=True).split("，")[1].split("。")[0]],
         ["連接的是模擬帳戶", "用的是模擬帳戶，兩家都連著", "現在連接的是模擬帳戶"], "the paper account by its name, in use now")
    w.check(" point to Binance, but paper trading is in use and" in w.vw.elsewhere_words("binance", "paper", True, ["S0USDT"]), "… in English")
    for long in ([f"1000000BABYDOGE{i}USDT" for i in range(9)], [f"1000SHIB{i}USDT" for i in range(3)]):
        for linked in (True, False, None):
            for text in (w.vw.entry_held_words(long, "hyperliquid", "stockcoin", linked=linked, left=long),
                         w.vw.elsewhere_words("hyperliquid", "stockcoin", linked, long)):
                w.check(len(text) <= 200, f"fits a row: {len(text)} {text}")
    w.eq(w.vw.entry_held_words([B, B + "@spot"], "paper", "okx", linked=False), B + " 的" + tail, "one coin on two markets is one")


@case
def elsewhere_judged(w):
    """lib.venue_wiring.route_elsewhere, and a call of auto_place_order that is not reconcile's."""
    x, vw = on_okx(w), w.vw
    listed = lambda *ids: json.dump({"ids": list(ids)}, open("manager/credentials.ui.json", "w"))
    asked = lambda *routes: [vw.route_elsewhere(r) for r in routes]
    w.eq(asked("okx", "paper", "binance", "myvenue", "", None, ["okx"], "capital"), [None] * 8, "one exchange bound: every close goes out on it")
    open(".env", "a").write("BINANCE_API_KEY=x\nBINANCE_SECRET_KEY=y\n")
    listed("binance", "okx")
    w.eq(asked("okx", "binance", " Binance ", "paper"), [None, "okx", "okx", None], "two: the one it does not trade on")
    n, real = len(x.orders), vw.time.time
    try:
        for at, loud in ((0, 1), (60, 1), (90000, 2)):
            vw.time.time = lambda a=at: real() + a
            w.eq(vw.auto_place_order(B, -100.0, reduce_only=True, exchange="binance"), False, "refused")
            w.eq(sum(1 for r in _elsewhere_rows(w) if not r.get("silent")), loud, f"{at} s on: {loud} told rows")
    finally:
        vw.time.time = real
    w.eq(len(x.orders), n, "…and nothing sent")
    for venue, keys in (("capital", "capital_api_key=\ncapital_password=x\n"), ("president", "president_account=x\npresident_password=y\n")):
        open(".env", "w").write(keys)
        listed(venue)
        other = "president" if venue == "capital" else "capital"
        w.eq(asked(venue, "okx", "paper", other, "myvenue"), [None, venue, venue, venue, None], f"{venue} alone: what names anything else")
        rows_of = lambda *names: {"TXF": {"exchange": names[0], "contributors": [{"strategy": f"s{i}"} for i in range(len(names))]}}
        goes = lambda *names: w.pf._routes_elsewhere(rows_of(*names), {"exchanges": {f"s{i}": r for i, r in enumerate(names)}}, True)
        w.eq((goes("okx"), goes("okx", venue), goes(venue, "okx")),
             ({"TXF": {"old": ["okx"], "now": venue, "exits": False}},) + ({"TXF": {"old": ["okx"], "now": venue, "exits": True}},) * 2,
             f"{venue}, by its own book too: exits held, unless another strategy names it, in either order")
        # that broker and one crypto account on one machine: neither one's strategies are the other's, in one process or in each account's
        open(".env", "a").write("".join(f"{k}={v}\n" for k, v in sandbox.OKX_KEYS.items()))
        json.dump({"amounts": {"a1": 1000, "f1": 2}, "exchanges": {"a1": "okx", "f1": venue}}, open("manager/portfolio_config.json", "w"))
        if os.path.exists("manager/amounts.ui.json"):
            os.remove("manager/amounts.ui.json")
        for ids in ([venue, "okx"], None):
            listed(*ids) if ids else os.remove("manager/credentials.ui.json")
            for account, mine in ((None, {"okx", venue}), ("okx", {"okx"}), (venue, {venue})):
                if account:
                    os.environ["BLAVE_ACCOUNT"] = account
                try:
                    config = w.pf.load_portfolio_config()
                    held = {n: {"exchange": r, "contributors": [{"strategy": n}]} for n, r in config["exchanges"].items()}
                    w.eq((set(config["exchanges"].values()), w.pf._routes_elsewhere(held, config, True)), (mine, {}),
                         f"okx beside {venue}, bound ids {ids}, {account or 'one'} process: none is elsewhere")
                finally:
                    os.environ.pop("BLAVE_ACCOUNT", None)


def _elsewhere_tw(w, old):
    """A TW broker trades here and the setting still names the exchange before it: entries and closes held, told as above."""
    pf, rec, sent = w.pf, w.rec, []
    w.fresh((), start=False)
    open(".env", "w").write("capital_api_key=\ncapital_password=x\n")
    json.dump({"ids": ["capital"]}, open("manager/credentials.ui.json", "w"))
    json.dump({"amounts": {"a1": 2}, "exchanges": {"a1": old}, "self_ledger": False,
               "asset_specs": {"a1": {"type": "futures_contracts"}}}, open("manager/portfolio_config.json", "w"))
    if os.path.exists("manager/amounts.ui.json"):
        os.remove("manager/amounts.ui.json")
    t = clock(w)
    real = rec.place_order
    rec.place_order = lambda *a, **kw: sent.append(a) or real(*a, **kw)
    for position, held in ((1, 0), (0, 2), (1, 4), (0, 2)):
        pf.load_states = lambda p=position: ({"a1": {"symbol": "TXF", "position": p, "size": 1}}, {})
        for _ in range(3):
            pf.reconcile(get_positions_fn=lambda: {"TXF": {"side": "long", "size": held, "exchange": "capital"}} if held else {},
                         place_order_fn=lambda *a, **kw: rec.place_order(*a, **kw), threshold=rec._symbol_threshold, send_telegram_fn=w.tg.append)
            t[0] += 300
    w.eq(sent, [], "an entry, exits, a shrink: nothing sent")
    w.eq([[r.get(f) for f in FIELDS + ("exchange", "silent")] for r in w.order_errors()], [["elsewhere", old, "capital", ["TXF"], False, "capital", None]], "one row")
    w.eq(len(_elsewhere_told(w)), 1, "told once")


for _old in ("okx", "paper", "president"):
    CASES[f"elsewhere_tw_{_old}"] = lambda w, o=_old: _elsewhere_tw(w, o)


@case
def held_words(w):
    """The row in each language: display names, 200 characters at most with the end kept, printed as is."""
    import re
    pf = w.pf
    ends = {"zh": "請 agent 處理。要平倉，到開倉的交易所或券商 app 看過委託，只平掉 Blave 那一份。",
            "cn": "请 agent 处理。要平仓，到开仓的交易所或券商 app 看过委托，只平掉 Blave 那一份。",
            "en": "Ask your agent. To close: check orders in your exchange or broker app, then close only Blave’s part."}
    for lang, end in ends.items():
        pf._machine_lang = lambda la=lang: la
        for named in ("趨勢", "策" * 40, "W" * 40):
            for i in range(5):
                os.makedirs(f"strategies/s{i}", exist_ok=True)
                open(f"strategies/s{i}/strategy.py", "w", encoding="utf-8").write(f'DISPLAY_NAME = "{named[:-1]}{i}"\n')
            for k in (1, 2, 5):
                for everything in (False, True):
                    text = pf._route_held_words([f"s{i}" for i in range(k)], everything)
                    w.check(len(text) <= 200 and text.endswith(end) and "{" not in text
                            and (named[:1] in text or lang == "en" and k > 1 and not everything and len(named) > 30 and text.startswith("Some strategies’ orders"))
                            and not re.match(r"\[order_reject:|close-all|[A-Z][A-Z0-9_]+:", text)
                            and not re.search("BAD_ROUTE|references/|route", text), f"{lang} {k} {everything}: {len(text)} {text}")
        unread = pf._BOOK_UNREAD[lang]
        w.check(len(unread) <= 200 and unread.endswith(end.split("處理。")[-1].split("处理。")[-1].split("agent. ")[-1]) and "{" not in unread, f"{lang}, the book that does not read: {len(unread)} {unread}")
    pf._machine_lang = lambda: "en"
    w.check(pf._route_held_words(["x1", "x2", "x3"], True).startswith("No orders are going out, stops included: exchange "
            "settings for “x1” and 2 more are broken."), "English names one")
    w.check(pf._route_held_words(["x1", "x2"], False).startswith("No orders for “x1” and “x2” or same-symbol strategies, stops included: "), "… and both of two")
    pf._machine_lang = lambda: "zh"
    w.check("平倉與停損也不送。「x1」、「x2」等 3 支的交易所設定壞了" in pf._route_held_words(["x1", "x2", "x3"], False), "no display name: the code")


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


def _flip_async(w, spec, old="paper"):
    """long → short on a stale route, executed in a background thread: the close runs to the end, and the round
    after it (flat, short still wanted) opens nothing. `old` binance: connected too, the orders still go to okx."""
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
    if spec["type"] == "custom":
        os.makedirs(w.ex._EXECUTORS_DIR, exist_ok=True)
        open(os.path.join(w.ex._EXECUTORS_DIR, spec["module"] + ".py"), "w").write(
            "def execute(symbol, side, total, ctx):\n    for _ in range(2):\n        ctx.place_slice(total / 2)\n")
        for path in ("manager/portfolio_config.json", "manager/amounts.ui.json"):   # the agent sets this one, no command does
            doc = json.load(open(path))
            doc["execution_default"] = spec
            json.dump(doc, open(path, "w"))
    else:
        r = w.cmd("execution", execution={"a1": spec})
        w.check(not isinstance(r, Exception), f"style saved ({r})")
    sent = _bind_binance(w) if old == "binance" else []
    route("a1", old)
    for name in ("c1", "d1") if old == "binance" else ():
        route(name, "okx")   # most name okx: that is where this machine trades

    def settled(n):
        for _ in range(n):
            rounds(w, 1)
            for run in list(w.ex._inflight.values()):
                run["thread"].join(60)
    if old == "binance":
        w.sig("a1", 2)
        settled(2)
        w.eq((styles, x.pos[B]), ([], 0.02), "an add: no thread, nothing sent")
    w.sig("a1", -1)
    settled(5)
    w.eq(sent, [], "nothing on the other exchange")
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


for _spec in ({"type": "twap", "duration_min": 5}, {"type": "chase"}, {"type": "custom", "module": "halves"}):
    CASES[f"elsewhere_flip_{_spec['type']}"] = lambda w, s=_spec: _flip_async(w, s, old="binance")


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
    w.rec.EMPTY_SPAN_S = 0   # an empty account is believed on the third read in a row
    said = [w.round() for _ in range(3)]
    w.check(all("account guard" in x for x in said) and w.halted(), f"the empty account trips the account guard first ({said})")
    w.guard.clear_halt("test")
    rounds(w, 5)
    w.check(bool(rows(w)), "past it too, the entry is refused for its route")
    w.eq(x.orders, [], "0 orders on okx")


def _reported(w):
    return w.pr.build_report()["last_reconcile"]


def _asks_first(w, x, n, msg):
    """The reads come back empty: nothing sent, a pause on the third one in a row, told once."""
    w.rec.EMPTY_SPAN_S = 0
    said = [w.round() for _ in range(3)]
    w.check(all("account guard" in o for o in said) and w.halted(), f"{msg}: asks first ({said})")
    w.eq(x.orders[n:], [], f"{msg}: nothing sent before that")


@case
def swap_then_start(w):
    """Another exchange in the place of the one the last round was on, started before any round ran on it (the
    reconciler was down, or the user was quick), a save as it should be: an empty account asks before the first order.
    The pages do not get the left exchange's snapshot meanwhile."""
    sandbox._paper_long_on(w, False)
    x = Okx(w)
    w.check(bool(_reported(w)["ledger"]), "a snapshot with paper's book is reported")
    w.check(isinstance(w.cmd("credentials", env=sandbox.OKX_KEYS), dict), "okx bound over paper")
    w.eq(_reported(w), None, "the report has none once okx is in its place")
    w.check(not isinstance(w.amounts(a1=1000), Exception), "amount saved")
    start_until_on(w)
    _asks_first(w, x, 0, "okx is empty")
    start_until_on(w)
    rounds(w)
    w.eq(x.orders, [("long", 0.02, False)], "started again: it trades")
    w.check(bool((_reported(w) or {}).get("ledger")), "…and the round's own snapshot is reported")


@case
def swap_and_back(w):
    """okx → paper → okx, the book there kept (a bind empties none): okx answers no positions for a while after the
    start. The strategy's reduce waits for the user; without the guard it goes by an account that was not read right."""
    import lib.account_okx as acct
    x = on_okx(w)
    n, real = len(x.orders), acct.get_positions
    w.eq(x.pos, {B: 0.02}, "a position on okx")
    w.bind_paper()
    w.check(isinstance(w.cmd("credentials", env=sandbox.OKX_KEYS), dict), "back on okx")
    w.eq((w.book(venue="okx"), _reported(w)), ({B: (0.02, 1000.0)}, None), "its book is kept, no old snapshot in the report")
    w.sup["running"] = False
    w.check(not isinstance(w.amounts(a1=1000), Exception), "amount saved")
    w.sig("a1", 0.5)
    start_until_on(w)
    acct.get_positions = lambda env: []
    _asks_first(w, x, n, "okx answers empty")
    acct.get_positions = real
    start_until_on(w)
    rounds(w)
    w.eq((x.orders[n:], x.pos), ([("long", 0.01, True)], {B: 0.01}), "read right and started again: the reduce goes out")


@case
def swap_with_a_paused_round(w):
    """The usual swap: the reconciler has read the new account under the pause, so the start is not held up."""
    sandbox._paper_long_on(w, False)
    x = Okx(w)
    w.cmd("credentials", env=sandbox.OKX_KEYS)
    rounds(w, 1)
    w.check(_reported(w) is not None and not (_reported(w)["actual"] or {}).get(B), "okx's own snapshot is reported")
    w.amounts(a1=1000)
    start_until_on(w)
    rounds(w)
    w.eq((x.orders, w.halted()), ([("long", 0.02, False)], False), "started once, it trades")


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
        w.check(err is not None and "新倉先不送" in err and not launched, f"{spec['type']} entry refused ({err})")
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
    w.check({"president", "sinopac", "capital", "fubon"} <= set(names), f"the TW brokers are here: {sorted(names)}")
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
