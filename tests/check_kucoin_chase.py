"""A chase on KuCoin whose post-only limit would cross: KuCoin takes the order and then takes it off itself, nothing filled (measured). It is quoted again,
and what the window leaves goes market: the whole amount once, booked once, nothing parked. What leaves × how long the order still reads open."""
import sys
import threading

import check_kucoin_settling as settling
import kucoin_fake as fake
from kucoin_chain import K, ORDERS, Chain, main

WAS = {"entry": 0, "close": 20, "part": 20}
WANT = {"entry": 20, "close": 0, "part": 12}


class Waits(settling.Waits):
    """Its clock; what rests is filled once no more orders cross."""
    def wait(self, timeout=None):
        if timeout and not fake.read(self.chain.sx)["crossing"]:
            fake.fill(self.chain.sx, K)
        return super().wait(timeout)


def limits(c):
    return [o for o in fake.read(c.sx)["accounts"][K]["orders"] if o["type"] == "limit"]


def run(what, reads_open, always):
    c = Chain(f"chase-{what}-{reads_open}-{always}")
    was, want = WAS[what], WANT[what]
    if was:
        c.set_target(was)
        c.settle(3)
        c.order.place_protective_orders(c.env, c.sym, "long", sl_price=fake.MARKS[c.v] * 0.96)
        c.settle(1)
    c.check((c.held(), c.book(), c.stops()) == (was, was, [was] * bool(was)), f"(holds {was})", (c.held(), c.book(), c.stops()))
    c.notes.clear()
    c.state(crossing=999 if always else 2, post_only_s=reads_open)
    settling.Waits.chain, threading.Event = c, Waits
    n = len(fake.sent(c.sx, "POST", ORDERS))
    c.set_target(want, style={"type": "chase"})
    c.settle(1)
    sent, rested = fake.sent(c.sx, "POST", ORDERS)[n:], limits(c)
    market = [r["body"]["size"] for r in sent if r["body"]["type"] == "market" and not r["body"].get("stop")]
    c.check((c.held(), c.book()) == (want, want), "the whole amount, in the account and the book", (c.held(), c.book(), c.errors()))
    c.check(len([o for o in rested if o["status"] == "open"]) == 0 and (market == [abs(want - was)] if always else market == [] and len(rested) == 3),
            "quoted again after each one taken off; the window over, the rest goes market once", (market, [(o["status"], o["size"], o["filledSize"]) for o in rested]))
    c.check(not always or 5 <= len(rested) <= 20, "  the window is not spent on one that is gone, and no more quotes than the chase allows", len(rested))
    c.settle(2)
    c.check(c.held() == c.book() == want and c.stops() == [want] * bool(was and want), "the rounds after change nothing, the stop is for what is left", (c.held(), c.book(), c.stops()))
    c.check(not c.un.load() and not c.guard.halted() and not c.errors() and not c.notes, "nothing parked, no pause, nobody told", (c.un.load(), c.guard.halted(), c.errors(), c.notes))
    return c.out, c.ws


SCENARIOS = {f"{w}_{s}s_{'always' if a else 'twice'}": (lambda w=w, s=s, a=a: run(w, s, a)) for w in WAS for s in (0, 0.3, 4) for a in (False, True)}

if __name__ == "__main__":
    sys.exit(main(__file__, SCENARIOS))
