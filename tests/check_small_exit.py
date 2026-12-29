"""A position that cost less than the reconcile threshold still leaves when its signal does (Bitunix's fake, the real
chain of tests/check_order_twice.py). One BTCUSDT lot is 0.0001 = $6 there.

Run: cd blave-agent && .venv/bin/python tests/check_small_exit.py [scenario …]
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bitunix_fake as fake  # noqa: E402
import check_order_twice as chain  # noqa: E402


def one_lot(**kw):
    """Blave's long shrunk to one lot by the strategy's own amount: 18 → 6."""
    c = chain.Chain(**kw)
    c.set_target(20)
    c.settle(2)
    c.set_target(6)
    c.settle(2)
    c.check(c.book() == 0.0001, "(one lot left, it cost 6)", (c.net(), c.book()))
    return c


def flat(theirs=0.0, mode="ONE_WAY", mark=None, style=None):
    def go():
        c = one_lot(theirs=theirs, mode=mode)
        if mark:
            fake.update(c.sx, lambda st: st.update(mark=mark, bid=mark - 0.1, ask=mark + 0.1))
        c.fills(0, 100)
        open("state/ot_go", "w").close()
        c.set_target(0, style)
        c.settle()
        c.check((c.net(), c.book()) == (theirs, 0.0), f"flat: Blave's lot is sold, the user's {theirs} is not", (c.net(), c.book()))
        return c.out, c.ws
    return go


def flipped():
    c = one_lot()
    c.set_target(-600)
    c.settle()
    c.check((c.net(), c.book()) == (-0.01, -0.01), "the lot is closed and the short opened", (c.net(), c.book()))
    return c.out, c.ws


def left_after_a_fill(style):
    """The exit fills all but one lot: what is left goes with the next round."""
    def go():
        c = chain.Chain()
        c.set_target(600)
        c.settle(2)
        c.fills(594, 0)
        open("state/ot_go", "w").close()
        c.set_target(0, chain.CUSTOM)
        c.round()
        c.wait()
        c.check(c.net() == 0.0001, "(one lot left)", c.net())
        c.set_target(0, style)
        c.settle(2)
        c.check((c.net(), c.book()) == (0.0, 0.0), "gone", (c.net(), c.book()))
        return c.out, c.ws
    return go


def whose():
    """What still has the gate: a part of a position, spot, a row without a quantity, the account's own rows, and what is
    given back to the user's opposite position."""
    c = chain.Chain()
    row = {"side": "long", "size": 6.0, "qty": 0.0001, "netted": 0.0, "owed": 0.0, "held": 0.0001}

    def sent(own=True, key="BTCUSDT", target=0.0, gates=None, **kw):
        t = {key: {"side": "long" if target > 0 else "short" if target < 0 else None, "size": abs(target)}}
        return [o["signed_diff"] for o in c.pf.compute_diff(t, {key: {**row, **kw}}, c.rec._symbol_threshold, own_book=own, gates=gates)]
    gates = {}
    c.check(sent(gates=gates) == [-6.0], "the bot's own, its quantity known: sent")
    g = gates.get("BTCUSDT") or {}
    c.check(0 < g.get("usd", 0) <= 0.01 and 0 < g.get("close_usd", 0) <= 0.01, "…and the page is told it is", g)
    c.check(sent(target=3.0) == [], "part of it: not", sent(target=3.0))
    c.check(sent(own=False) == [], "the account's row (self_ledger false): not")
    c.check(sent(key="BTCUSDT@spot") == [], "spot: not")
    c.check(sent(legacy=True, qty=0.0) == [] == sent(legacy=True), "no quantity on record: not")
    c.check(sent(netted=0.0001, held=0.0) == [] == sent(netted=0.0001, held=None), "it offset the user's opposite: not here")
    c.check(sent(netted=0.0001) == [-6.0], "…but the account shows the bot's side now: sent")
    return c.out, c.ws


def bybit():
    """Bybit's minimum value is for what opens; a close has its minimum size alone."""
    c = chain.Chain()
    import importlib
    bb, posts, says = importlib.import_module("lib.order_bybit"), [], []
    bb.get_contract_rules = lambda env, s: {"step": "0.001", "min_qty": 0.001, "min_notional": 5.0, "tick": "0.1", "contract_value": 1}
    bb._position_rows = lambda env, s: [{"side": "Buy", "size": "1", "positionIdx": 0, "markPrice": "3000"}]
    bb._confirm = lambda env, s, oid, **k: {"orderId": oid, "orderStatus": "Filled", "cumExecQty": "0.001", "avgPrice": "3000"}
    bb.get_order = lambda env, s, *a, **k: {"status": "new", "order_id": "1"}

    def request(env, method, path, params=None, body=None, **k):
        posts.append(body)
        if says:
            raise bb.BybitError("bybit refused", code=says[0])
        return {"orderId": "1"}
    bb._request = request

    def sent(fn, *a, **k):
        del posts[:]
        return [fn({}, "ETHUSDT", "long", *a, **k) is not False, len(posts)]
    c.check(sent(bb.place_market_order, 0.001, reduce_only=True) == [True, 1], "a $3 close goes", posts)
    c.check(sent(bb.place_market_order, 0.001) == [False, 0], "a $3 entry does not", posts)
    c.check(sent(bb.place_limit_order, 0.001, 3000, reduce_only=True) == [True, 1], "a $3 limit close goes", posts)
    c.check(sent(bb.place_limit_order, 0.001, 3000) == [False, 0], "a $3 limit entry does not", posts)
    c.check(sent(bb.place_market_order, 0.0005, reduce_only=True) == [False, 0], "a close under the minimum size does not", posts)
    says.append(110094)
    c.check(sent(bb.place_market_order, 0.001, reduce_only=True) == [False, 1], "one refused for its value all the same: too small", posts)
    for code, qty, close in ((110094, 0.01, False), (110017, 0.001, True)):
        says[0] = code
        try:
            sent(bb.place_market_order, qty, reduce_only=close)
            c.check(False, f"{code} is an error", close)
        except bb.BybitError as e:
            c.check(e.code == code, f"{code}, a close: {close} — an error as before", e)
    return c.out, c.ws


def removed():
    c = one_lot()
    path = "manager/portfolio_config.json"
    json.dump({**json.load(open(path)), "amounts": {}, "exchanges": {}}, open(path, "w"))
    c.settle()
    c.check((c.net(), c.book()) == (0.0, 0.0), "the strategy is taken out: sold", (c.net(), c.book()))
    return c.out, c.ws


def least(order, qty):
    """The exchange's smallest order is `qty` from now on. Returns what puts it back."""
    rules = order.get_contract_rules
    order.get_contract_rules = lambda *a, **k: {**rules(*a, **k), "min_qty": qty}
    return lambda: setattr(order, "get_contract_rules", rules)


def refused(theirs=0.0, lot=False):
    """The exchange takes no order as small as the position: off the book, and the user is told once what is left."""
    def go():
        c = chain.Chain(theirs=theirs)
        c.set_target(20)
        c.settle(2)
        qty = c.book()
        c.check(qty == 0.0003, "(0.0003 long, it cost 18)", (c.net(), qty))
        import importlib
        order = importlib.import_module("lib.order_bitunix")
        place, no = order.place_market_order, lambda *a, **k: False
        if lot:   # one lot is 0.001 now
            fake.update(c.sx, lambda st: st.update(base_dp=3))
            c.off += 86400
        else:
            order.place_market_order = no
            back = least(order, 0.0005)
        record, c.pf._record_order_error = c.pf._record_order_error, lambda *a, **k: None
        c.set_target(0)
        c.settle(2)
        c.check(c.book() == qty, "the user cannot be told yet: the book keeps it", c.book())
        c.pf._record_order_error = record
        c.settle(4)
        rows = [(r.get("kind"), r.get("side"), r.get("rest"), r["error"]) for r in json.load(open("manager/order_errors.json"))]
        c.check((c.net(), c.book()) == (round(qty + theirs, 6), 0.0), "off the book, still on the account", (c.net(), c.book()))
        c.check(rows == [("exit_leftover", "long", "position", "BTCUSDT 多單，策略已出場。帳戶裡還有部位，要自己處理。")],
                "one row says so, over several rounds", rows)
        if not lot:
            order.place_market_order = place
            back()
            c.set_target(20)
            c.settle(2)
            order.place_market_order = no
            least(order, 0.0005)
            c.set_target(0)
            c.settle(3)
            c.check(c.book() == 0 and len(json.load(open("manager/order_errors.json"))) == 1,
                    "in and out again with it still there: not said twice", open("manager/order_errors.json").read())
        return c.out, c.ws
    return go


def errors():
    return [(r.get("kind"), r.get("rest")) for r in json.load(open("manager/order_errors.json"))] if os.path.exists("manager/order_errors.json") else []


def dust(theirs=0.0, stops=False):
    """One lot of $6 is left and the exchange takes no order as small. Nothing else on that side: off the book without a word,
    but for a stop of Blave's still there. With a bigger position of the user's: told."""
    def go():
        c = one_lot(theirs=theirs)
        import importlib
        importlib.import_module("lib.order_bitunix").place_market_order = lambda *a, **k: False
        c.pf._own_stops_standing = lambda *a: stops
        c.set_target(0)
        c.settle(4)
        want = [("exit_leftover", "stops")] if stops else [("exit_leftover", "position")] if theirs else []
        c.check((c.net(), c.book()) == (round(0.0001 + theirs, 6), 0.0), "off the book, still on the account", (c.net(), c.book()))
        c.check(errors() == want, f"told: {want}", errors())
        return c.out, c.ws
    return go


def unread():
    """The account does not read just then: nobody is told of a position that may not be there, the book waits."""
    c = chain.Chain()
    c.set_target(20)
    c.settle(2)
    import importlib
    order = importlib.import_module("lib.order_bitunix")
    order.place_market_order = lambda *a, **k: False
    least(order, 0.0005)
    from lib import venue_wiring as vw
    tell, held, seen = c.pf._tell_too_small, vw._held_base, []

    def blind(*a):
        vw._held_base = lambda *b: None
        try:
            seen.append(tell(*a))
        finally:
            vw._held_base = held
        return seen[-1]
    c.pf._tell_too_small = blind
    c.set_target(0)
    c.settle(2)
    c.check(set(seen) == {False} and c.book() == 0.0003 and errors() == [], "no word, and it stays on the book", (seen, c.book(), errors()))
    c.pf._tell_too_small = tell
    c.settle(3)
    c.check(c.book() == 0 and errors() == [("exit_leftover", "position")], "it reads again: told once, off the book", (c.book(), errors()))
    return c.out, c.ws


def refused_code():
    """The exchange refuses the whole position with its own code for too small: as when the order lib skips it. No other
    refusal is that, nor a part of the position, nor one while the account does not read."""
    c = chain.Chain()
    c.set_target(20)
    c.settle(2)
    import importlib
    order, asked, code = importlib.import_module("lib.order_bitunix"), [], ["10002"]

    def place(*a, **k):
        asked.append(round(float(a[3]), 6))
        raise order.BitunixError("refused", code=code[0])
    order.place_market_order = place
    least(order, 0.0005)

    def still(why):
        c.check(not any("still_booked" in r for r in json.load(open("manager/order_errors.json"))), why + ", without still_booked")
        c.check(asked and c.book() == 0.0003 and errors() and "exit_leftover" not in dict(errors()), why, (asked, c.book(), errors()))
        del asked[:]
        json.dump([], open("manager/order_errors.json", "w"))
        c.off += 7200
    c.set_target(0)
    c.settle(2)
    still("another refusal: on the book, an order that failed")
    code[0] = "30016"
    c.set_target(6)
    c.settle(2)
    still("a part of it: the same")
    from lib import venue_wiring as vw
    held, vw._held_base = vw._held_base, lambda *a: None
    c.set_target(0)
    c.settle(2)
    still("the account does not read: the same")
    vw._held_base = held
    c.settle(6)
    c.check(asked == [0.0003] and c.book() == 0.0, "all of it: asked for once, off the book", (asked, c.book()))
    c.check(errors() == [("exit_leftover", "position")], "told as what is left, not as an order that failed", errors())
    return c.out, c.ws


def said(c):
    """(the rows, what the user is told: by the platform from a row it is due on (`since`), or from this machine)."""
    rows = json.load(open("manager/order_errors.json"))
    return [(r.get("kind"), r.get("count")) for r in rows], [r["error"] for r in rows if r.get("since") and not r.get("silent")] \
        + [n for n in c.notes if "BTCUSDT" in n and ("failed" in n or "error" in n)]


def no_as_small(answer, style=None):
    """The whole of a $600 position, and the exchange (or the order lib, `skip`) says too small: it stays on the book and is
    sent again each round, told as any refusal is whichever style sends it; the next answer that takes it closes it."""
    def go():
        c = chain.Chain()
        c.set_target(600)
        c.settle(2)
        import importlib
        order, asked = importlib.import_module("lib.order_bitunix"), []
        place, limit = order.place_market_order, order.place_limit_order

        def no(*a, **k):
            asked.append(round(float(a[3]), 6))
            if answer == "code":
                raise order.BitunixError("refused", code="30016")
            return False
        order.place_market_order = order.place_limit_order = no
        c.fills(0, 600)
        open("state/ot_go", "w").close()
        c.set_target(0, style)
        c.settle(2)   # an execution's end is counted as it ends
        c.check(said(c) == ([(None, 2)], []), "twice: a row, nobody is told", said(c))
        c.settle(11 if style else 10)
        c.check((c.net(), c.book()) == (0.01, 0.01) and (len(asked) > 12 if style else asked == [0.01] * 12), "sent each round, still on the book", (c.net(), c.book(), asked))
        rows, notes = said(c)
        c.check(len(notes) == 1 and len(rows) == 2 and "exit_leftover" not in dict(rows), "one failed order told in twelve rounds", (rows, notes))
        kept = [(r.get("still_booked"), r.get("leg")) for r in json.load(open("manager/order_errors.json"))]
        c.check(kept == [("refused" if answer == "code" else "skipped", "reduce")] * 2, "every row says the position is still there, and by whose word", kept)
        order.place_market_order, order.place_limit_order = place, limit
        c.settle(2)
        c.check((c.net(), c.book()) == (0.0, 0.0), "taken: closed", (c.net(), c.book()))
        return c.out, c.ws
    return go


def part_then_whole(style):
    """A part of it refused as too small is an ordinary refusal; the whole of it, in the same words, is told all the same."""
    def go():
        c = chain.Chain()
        c.set_target(600)
        c.settle(2)
        import importlib
        order = importlib.import_module("lib.order_bitunix")

        def no(*a, **k):
            raise order.BitunixError("refused", code="30016")
        order.place_market_order = order.place_limit_order = no
        c.fills(0, 600)
        open("state/ot_go", "w").close()
        c.set_target(300, style)
        c.settle(5)
        rows = json.load(open("manager/order_errors.json"))
        c.check(len(said(c)[1]) == 1 and rows and not any("still_booked" in r for r in rows), "a part: told, and not as a position that is still there", rows)
        c.set_target(0, style)
        c.settle(3)
        rows = [r for r in json.load(open("manager/order_errors.json")) if "still_booked" in r]
        c.check(len(said(c)[1]) == 2 and [r["still_booked"] for r in rows if not r.get("silent")] == ["refused"], "the whole: told, as that", (rows, c.notes[-6:]))
        return c.out, c.ws
    return go


def part_beside_whole():
    """One refusal each, in the same words: two rows, and only the whole one's says the position is still there."""
    c = chain.Chain()
    c.set_target(600)
    c.settle(2)
    import importlib
    order = importlib.import_module("lib.order_bitunix")

    def no(*a, **k):
        raise order.BitunixError("refused", code="30016")
    order.place_market_order = no
    for usd in (300, 0):
        c.set_target(usd)
        c.settle(1)
    rows = [(r.get("still_booked"), r.get("count")) for r in json.load(open("manager/order_errors.json"))]
    c.check(rows == [(None, None), ("refused", None)], "a row each", rows)
    return c.out, c.ws


def small_limit():
    """What note_still_booked marks: the whole of it, held, and not under the minimum."""
    c = chain.Chain()
    import importlib
    from lib import venue_wiring as vw
    order = importlib.import_module("lib.order_bitunix")
    c.set_target(600)
    c.settle(2)

    def marked(cost, held=vw._held_base):
        e, vw._held_base = order.BitunixError("refused", code="30016"), held
        vw.note_still_booked("BTCUSDT", -cost, e)
        return getattr(e, "still_booked", None)
    whole = vw._book_row("BTCUSDT", float("-inf"))
    cost = whole["owned"] * whole["unit_cost"]
    c.check(marked(cost) == "refused", "the whole of $600")
    c.check(marked(cost / 2) is None, "half of it: not")
    c.check(marked(cost, lambda *a: None) is None and marked(cost, lambda *a: 0.0) is None, "the account does not read, or has none: not")
    least(order, 0.0099)
    c.check(marked(cost) is None, "under twice the minimum: not")
    return c.out, c.ws


def counted_anew(style):
    """Refused twice, then closed; the next exit's first refusal is the first one, not the third."""
    def go():
        c = chain.Chain()
        import importlib
        order = importlib.import_module("lib.order_bitunix")
        real = order.place_market_order, order.place_limit_order

        def no(*a, **k):
            raise order.BitunixError("refused", code="30016")
        for refusals in (2, 1):
            order.place_market_order, order.place_limit_order = real
            c.fills(0, 600)
            open("state/ot_go", "w").close()
            c.set_target(600)
            c.settle(2)
            c.check(c.book() == 0.01, "(in)", c.book())
            order.place_market_order = order.place_limit_order = no
            c.set_target(0, style)
            c.settle(refusals)
            order.place_market_order, order.place_limit_order = real
            c.settle(3)
            c.check(c.book() == 0.0, "(out)", c.book())
        c.check(said(c)[1] == [], "nobody is told", said(c))
        return c.out, c.ws
    return go


def read_short(answer, reads=1):
    """The read before the send shows one lot of the 0.01, and one lot is too small: what is written off waits for a second
    read that says the same."""
    def go():
        c = chain.Chain()
        c.set_target(600)
        c.settle(2)
        import importlib
        from lib import venue_wiring as vw
        order, asked, held, left = importlib.import_module("lib.order_bitunix"), [], vw._held_base, [reads]
        place = order.place_market_order

        def lot(*a, **k):
            asked.append(round(float(a[3]), 6))
            if asked[-1] > 0.0001:
                return place(*a, **k)
            if answer == "code":
                raise order.BitunixError("refused", code="30016")
            return False

        def short(*a):
            left[0] -= 1
            return held(*a) if left[0] < 0 else 0.0001
        order.place_market_order, vw._held_base = lot, short
        c.set_target(0)
        c.settle(1)
        c.check((asked, c.net(), c.book()) == ([0.0001], 0.01, 0.01), "one read: nothing comes off the book", (asked, c.net(), c.book()))
        c.check(errors() == ([(None, None)] if answer == "code" else []), "the exchange's refusal is counted, a skip is not", errors())
        c.settle(2)
        if reads == 1:
            c.check((asked, c.net(), c.book()) == ([0.0001, 0.01], 0.0, 0.0), "read right: all of it is sold", (asked, c.net(), c.book()))
            c.check("exit_leftover" not in dict(errors()), "nothing is left to tell of", errors())
        else:
            c.check((asked, c.book()) == ([0.0001, 0.0001], 0.0), "the second says the same: off the book", (asked, c.book()))
        return c.out, c.ws
    return go


def no_price():
    """Whether it is too small is not known without a price: on the book until there is one."""
    c = chain.Chain()
    c.set_target(20)
    c.settle(2)
    import importlib
    order, asked = importlib.import_module("lib.order_bitunix"), []
    order.place_market_order = lambda *a, **k: asked.append(a[3]) or False
    least(order, 0.0005)
    mark = order.get_mark_price

    def none(*a):
        raise RuntimeError("no price")
    order.get_mark_price = none
    c.set_target(0)
    c.settle(2)
    c.check(len(asked) == 2 and c.book() == 0.0003 and "exit_leftover" not in dict(errors()), "no price: it stays", (asked, c.book(), errors()))
    c.check([r.get("still_booked") for r in json.load(open("manager/order_errors.json"))] == ["skipped"], "…and its row says so")
    order.get_mark_price = mark
    c.settle(1)
    c.check(c.book() == 0.0 and ("exit_leftover", "position") in errors(), "there is one: off the book, told", (c.book(), errors()))
    return c.out, c.ws


def no_rule(price, small):
    """The venue's rules give a quantity ($0.6 at most) and no minimum value, and it refuses the 0.0003 all the same."""
    def go():
        c = chain.Chain()
        c.set_target(20)
        c.settle(2)
        import importlib
        order, asked = importlib.import_module("lib.order_bitunix"), []

        def no(*a, **k):
            asked.append(round(float(a[3]), 6))
            raise order.BitunixError("refused", code="30016")
        order.place_market_order, order.get_mark_price = no, lambda *a: price
        rules = order.get_contract_rules
        order.get_contract_rules = lambda *a, **k: {**rules(*a, **k), "min_qty": 0.00001, "min_notional": 0.0}
        c.set_target(0)
        c.settle(4)
        want = ([0.0003], 0.0) if small else ([0.0003] * 4, 0.0003)
        c.check((asked, c.book()) == want, f"${price * 0.0003:g}: " + ("off the book at once" if small else "sent each round"), (asked, c.book()))
        return c.out, c.ws
    return go


def spot():
    """The same for a spot sale the order lib skips."""
    c = chain.Chain()
    import importlib
    from lib import venue_wiring as vw
    order, wallet, sold = importlib.import_module("lib.order_bitunix"), {"BTC": 0.01}, []
    order.get_spot_price = lambda env, s: 60000.0
    order.get_spot_rules = lambda env, s: {"step": "0.00001", "min_qty": 0.00001, "min_amt": 5.0}
    order.get_spot_balances = lambda env: dict(wallet)
    order.place_spot_market_order = lambda env, s, side, base_qty=None, **k: sold.append(base_qty) or False
    vw._book_row = lambda key, usd: {"owned": c.owned, "unit_cost": 60000.0, "full": True, "legacy": False}

    def sell(owned, held):
        c.owned, wallet["BTC"] = owned, held
        c.off += 6
        try:
            got = vw.auto_place_order("BTCUSDT@spot", -owned * 60000, reduce_only=True)
        except RuntimeError as e:
            return "error" if "not sent" in str(e) else e
        return got and got.get("writeoff")
    c.check(sell(0.01, 0.01) == "error", "all $600 of it: an error", sold)
    c.check(sell(0.01, 0.0001) is False, "the wallet reads short of the book: not yet")
    c.check(sell(0.01, 0.0001) == "below the venue minimum", "…twice: written off")
    c.check(sell(0.0001, 0.0001) == "below the venue minimum", "all $6 of it, the minimum is $5: written off")
    order.get_spot_rules = lambda env, s: 1 / 0
    c.check(sell(0.0001, 0.0001) == "error", "the rule does not read: an error")
    return c.out, c.ws


chain.SCENARIOS = {**{f"{n}_{a}": f for a in ("code", "skip") for n, f in
                      (("no_as_small", no_as_small(a)), ("read_short", read_short(a)), ("read_short_twice", read_short(a, 9)))},
                   **{f"no_as_small_{n}_{a}": no_as_small(a, x) for a in ("code", "skip") for n, x in
                      (("chase", chain.CHASE), ("twap", chain.TWAP), ("custom", chain.CUSTOM))},
                   "counted_anew_chase": counted_anew(chain.CHASE), "counted_anew_custom": counted_anew(chain.CUSTOM),
                   **{f"part_then_whole_{n}": part_then_whole(x) for n, x in
                      (("market", None), ("chase", chain.CHASE), ("twap", chain.TWAP), ("custom", chain.CUSTOM))},
                   "small_limit": small_limit, "part_beside_whole": part_beside_whole, "no_price": no_price, "spot": spot, "no_rule_6": no_rule(20000.0, True), "no_rule_12": no_rule(40000.0, False),
                   "dust": dust(), "dust_theirs": dust(0.02), "dust_stops": dust(stops=True), "unread": unread, "refused_code": refused_code,
                   "refused": refused(), "refused_theirs": refused(0.02), "refused_lot": refused(lot=True),
                   "flat": flat(), "flat_theirs": flat(0.02), "flat_theirs_hedge": flat(0.02, "HEDGE"),
                   "flat_risen": flat(mark=600000.0), "removed": removed, "flipped": flipped, "whose": whose, "bybit": bybit,
                   "flat_against": flat(-0.02), "flat_against_hedge": flat(-0.02, "HEDGE"),
                   **{f"flat_{n}": flat(style=x) for n, x in (("chase", chain.CHASE), ("twap", chain.TWAP), ("custom", chain.CUSTOM))},
                   "left_chase": left_after_a_fill(chain.CHASE), "left_twap": left_after_a_fill(chain.TWAP)}
if __name__ == "__main__":
    sys.exit(chain.main())
