"""What CoinW changes in the shared execution code, through the real chain (tests/coinw_chain.py) on the offline fake:

  chase       an entry works a post-only; a reduce leg goes to market at once, without a fallback notice
  parked      a close, then an entry, of unknown outcome: never sent twice, the book right after each ending
  counts      a history row that does not say how much filled: nothing is sent again, the user's part is not touched
  lot_entry_<symbol>, lot_exit_<how>  a contract is 0.001 coin or 1000: an entry of the nearest whole one, an exit of all there are
  chase_blank … and one that a chase took back: parked, not posted again
  chase_unsaid … or not a word about it: what is left goes to market once it is borne out, else parked
  behind      a chase order filled in part right before its cancel, the filled list seconds behind: the part is in the book
  settle      the reconciler sends nothing in a settlement window, a flip is not half sent, an entry the other way stops
  settle_run  a TWAP slice that waits out a window is not sent after a stop, HALT, a restart; a chase does not wait in there, it is over
  chase_settles_<case>  its order still rests 15 s before a settlement: taken off, booked, no stop missing for long, the rest sent after it
  settle_waits_<case>  … and the rest of the entry, a close and a flip while its stop does not follow, a pause, a rejected key
  settle_unread_<where>  the account is not read in one round around a settlement: the stop follows right after it all the same
  stops       Blave's stop follows its book, not the leg, and goes when the book is flat
  fired       Blave's stop fires beside the user's position: not bought back, their part not closed by the exit after it
  fired_all   … nor by close all
  fired_then_short_*  … and the exit after it reads less than the stop left: the book is cleared only once a second read says so
  fired_not   Blave's stop is gone and nobody knows whether it fired: parked, nothing sent until that is known
  fired_unread  … nor when Blave's stops cannot be read as an exit is due: nothing sent, said
  fired_part  … close all with 2 more bought since: those are closed, the rest waits
  fired_known  … and what the pages are told once it is known, by CoinW's list or by the user
  fired_open  … and when some of Blave's is still open after it
  fired_whole … and when only the user's own is
  gone        CoinW takes Blave's stop off with a close and it is not put back: told in the next round, once in 6 hours
  unseen      a stop re-placed at a new size and not recognised: told as maybe two, sent once more after the user has looked
  unseen_resized … and that one is recognised: nothing is said to be back
  unseen_first … a position's first one: told as one that may be missing, at once again when the next is lost too
  unseen_seen … and the user says it is there: not told again, but once that a new size is theirs to set
  left_gone   … a second time not there, the user takes the old one off as asked: no notice of that, the exit goes out
  left_gone_now … with the exit due in the very next round
  left_changed  … or changes it as asked, and it fires; left_other: to another quantity
  left_fired  … or it fires before they get to it; left_fired_unlisted: and CoinW does not list that,
              left_fired_other_word: … or under another word, left_fired_after_reduce: … or right after a reduce
  left_size   … and the size changes later: told what to set, once a quantity; Blave takes it off at the exit
  left_unknown_size … unless it is at a quantity Blave never named
  left_seen   … or when the new one is the one that stands, which Blave cannot read
  left_seen_fired … and it fires at the quantity the user set: the exit asks first, and leaves the user's part
  left_seen_fired_unlisted … its close on no list; left_seen_fired_reduced … after a reduce of Blave's
  unread_fired … it fires before the user has answered for it; unread_fired_unlisted … on no list; unread_fired_both … with the
              one it was to replace: asked once each time; unread_fired_swapped … that one off by then
  change_too_large…  9620: the old stop stands until the next round
  edited_<how>  the user changed Blave's stop in the app: left there, and they are told of it once Blave is out
  change_in_place  the user holds part: Blave's stop is changed under its own id; change_lost … the answer never comes, change_refused …
              CoinW refuses, change_half … the list shows another thing, change_unread(_undone) … or cannot be read, change_fires(_old,
              _unnamed) … it fires meanwhile, change_drops … it is gone after it
  swap_lost   the old one is off for a new one that is never recognised: told, and placed when they say it is not there
  left_own_close  … it was the user's own close: asked once; own_close_3, own_close_7 … never more than is on the account; alone_close, alone_close_all … nobody else on that side, and no answer; left_answered_late … closed before they answered; left_lost_close … a lost close of Blave's: not asked twice
  left_after_exit … what closes while Blave is out is not asked about
  left_whole  an ordinary stop over all of Blave's part is gone, on no list, long before the exit: still asked about
  reduced_then_back_1 … _3, _6, _unanswered  a stop closes some of Blave's, the strategy reduces, adds again so many minutes later:
              the exit leaves the user's part
  whole_fired_unread, whole_fired_unlisted  a stop closes all of it and nothing says so: off the book in two minutes, told once;
              over_twice … twice in a row: each counted once; misread_empty, misread_unread…, misread_asked… not when the account only read empty (…_opened, …_cut: asked again at the exit; misread_unread_kept…: a stop Blave cannot read is not forgotten); misread_stop_kept  nor is a stop taken off for it; misread_stops_back…  after minutes it is, and put back
  next_stop_at_once, _later, _unlisted  Blave is out by an unread stop's doing: its next position gets a stop again;
              old_stop_kept, _late, _unlisted … not let go for what the user closed; before_this_book … what it closed before is not Blave's now
  close_all_short_read, close_all_empty_read  close all while the account reads too little: the book is not cleared
  asked_keeps_stops_*  nothing can leave until the user has answered: the stop stays on till then
  asked_unlisted_alone_*  … not beside one that was sent and never listed: both would fire
  asked_then_known_in_time_*  … CoinW says it first: off, and then the rest leaves
  close_bare_list_empties_*  … of one that has no stop
  close_one_of_two_*     … of the one Blave is in, the user's other one listed
  close_refused_paused_*  a close is refused and trading is paused: its stop stands as it was
  close_refused_fired_*  … not one that fired as it was taken off, said at once or late
  close_refused_near_*   … with the price at the stop's: once it is known that it did not fire
  close_refused_back_*   … with the price back and the lists behind: it comes off again, and what it took of the user's is said
  close_refused_polls_*  … at the reconciler's pace: half a minute, not at the next round
  close_refused_unwatched_*  … and no reconciler looks: told at once
  close_refused_bars_late  … that trade in its bar some seconds later
  close_refused_after_part_*  … part of it closed before that: for what is left
  reduce_stands_*        a close of part of it beside the user's: its stop is made smaller first and stands all along
  reduce_refused_*       … and has its size again when that close is refused; reduce_again*  … after two of them
  reduce_fired_<k>_<lag>  … and fires at any request around the close: none is placed in its stead
  reduce_two_positions   … not with a second position of the user's there: off first
  unsaid_stop_*, went_unsaid_<why>_<how>  Blave's stop went and CoinW does not say why: two minutes later a close goes when all it lists says that it did not
              fire, else the user is asked
  flat_book_stop         Blave is out, paused, and its stop still stands: off once the book has read flat twice
  close_refused_new_price_*  … one that waits for a new price: at the one it had
  close_waits_*          … and not while the close is still under way, however long that takes
  close_waits_again_*    … nor while the next close is under way, after one that was refused
  close_part_paused_*  … or fills it in part only: for the rest
  close_long_after_*  a position that is gone since a close was last looked at, just before or long ago
  close_list_empties_*    the position list goes empty in the middle of a close: not done, the book and the stop stay
  close_one_empty_read_*  … at one read only, while it is in question whether Blave's stop fired: nothing is sold
  move_after_gone_*       a stop moved right after the old one fired: never placed over the user's
  behind_list_*           the position list is behind when a close is sized by it: Blave's part is closed whole
  close_all_reduced_asked  … a reduce asked about the whole stop: close all leaves all of it, not the part that exit was to close
  close_all_then_fires  … another stop fires before they answer: it is counted once
  close_all_gone_then_known(_hand)  … no row says so until the exit asks: off the book once (what they closed themselves before: as well)
  close_all_hand_once  … what came off the book as closed by hand is not asked about at the next exit
  started_then_fires_<case>  close all closed nothing, started, and the stop fires at once: not taken for closed by hand, not bought back
  by_user_then_<case>  what follows when they changed Blave's stop in the app: told again only when it got worse
  own_fires_before_<case>  the user's own stop fires seconds before Blave's first is sent: never taken for Blave's
  close_dated_as_opened  an exit without an answer, found by the last time on its row
  later_judged, _named  two stops of Blave's fire and CoinW does not say so: the exit asks, sells nothing; it does: they are told
  close_all_ended  … and a stop nobody has read closed the position, the user has opened another: theirs stays
  force_closed_<word>_<user>  CoinW closes the position itself: off the book, not bought back, told once; the next signal enters
  isolated_<name>  … that scenario on an account in isolated margin
  took_yours, _answered, took_none, took_flat  a stop larger than Blave's part fires: the user hears once how much was theirs
  close_all_answered…  close all asks about a stop, the user closes some by hand before or right after they answer, then the strategy
              is started, or close all pressed again: only what is left of Blave's goes
  larger_than_held  a stop closes more than Blave has left: what it buys back is all closed by its exit
  shuffled_<seed>  all of it in any order: the user's contracts are never closed, none of Blave's left behind
  faulty_<seed>  … with new prices, lists that cannot be read, cancels and changes that do nothing or come late: one stop in the end
  busy_<seed>  … and changes of it CoinW has no usable answer to
  cancel_unread_<user>_<reads>, _cut…, _fired_<reads>  the list cannot be read after a cancel, or the process ends there: Blave took it off
  change_busy_<how>  no usable answer to a change (busy, a gateway's page, a timeout, offline): the old stop stands and is changed in a later round, and
              they are told after two minutes that part of it has none; …_late it was changed after all, …_then_<what> what comes of it
  reduce_busy_<…>  … when it is to be smaller, beside a part of the user's: off first, then the right one. One that cannot be taken off and fires
              costs Blave's book its own part only; reduce_bare_<how> nor can a new one be placed; alone_busy_<to> all of the position is Blave's
  press_again_<style>  a close-all while a stop is undecided, the user closes the rest, started again, bought, closed all again: Blave's goes, none of theirs;
              …_halted_round a paused round between, …_during pressed inside a TWAP; misread_after_one_over(_live)  an earlier position's end says nothing of this one
  change_read_once  the old stop is read once after a change, then nothing: not cancelled; price_unread … a price is made the next round
  stuck_short, stuck_new_price…  the old one neither follows nor goes: tried every round, told; stuck_back … and fits again
  stuck_added…, stuck_for_good, stuck_then_alone…  what is asked for meanwhile stands once it is off, what was to go is not put back
  late_cancel…  a cancel takes effect long after it was sent: another takes its place, once
  new_price_<why>…, change_refused_key  the new price is not taken: the old one again only when CoinW refused that stop
  exit_then_…  Blave's stop fires after its exit, on the user's: told, and what Blave buys next is all its own
  swap_held   trading is stopped in the middle of a swap: the old one is not taken off
  all_in_doubt  all that is left of Blave's may have closed: no stop stands for it, the user is asked
  fired_short…  it fires before its size followed: said once, never that it is back on
  gone_quiet  … not told when it is back at once, nor when what is left is the user's
  gone_unwritten, gone_unwritten_paused  … and it cannot be written down to be tried again: told by the close itself
  gone_paused … told at the end of a close run while orders are held, or 2 minutes after it when nothing runs
  flatten     close all takes only what Blave's book holds, over several rows, a copy-trade one among them, in a window
  close_one   manager/close_symbol takes the whole position, the user's part too, as it does everywhere
  close_one_beside_rest  … only Blave's part, and an order of the user's holds the contracts: nothing goes, they are told
  takeover    a machine that ran its own CoinW lib gets this one: book kept, nothing closed, the user's stop kept

No test by itself: tests/check_coinw_exec.py, _2, _3 and _4 each run every fourth one (a file may take 600 s in tests/run_all.sh).
Run: cd blave-agent && .venv/bin/python tests/check_coinw_exec.py [scenario]   (one that is named runs from any of the four)
"""
import ast
import copy
import io
import json
import os
import subprocess
import sys
import threading
import time

import requests

from coinw_chain import CLOSE, K1, OPEN, STRATEGY, SYM, Chain, fake, main


def resting(c):
    return [o for o in fake.read(c.sx)["accounts"][K1]["orders"] if o["orderStatus"] in ("unFinish", "part")]


def until(cond, seconds=15):
    end = time.perf_counter() + seconds
    while not cond() and time.perf_counter() < end:
        threading.Event().wait(0.02)
    return cond()


def chase():
    c = Chain("chase")
    c.ex._CHASE_TIMEOUT_S = 10 ** 6   # the test's clock moves with every sleep
    c.set_target(240, {"type": "chase"})
    c.round()
    c.check(until(lambda: resting(c)) and resting(c)[0]["posType"] == "PostOnly", "the entry rests as a post-only")
    fake.fill(c.sx, K1, 1)
    fake.update(c.sx, lambda st: st["marks"].update(BTC=60010.0))   # moved: cancel, re-post the rest
    c.check(until(lambda: len(c.sent(OPEN)) >= 2 and resting(c)), "the book moved: cancelled and posted again")
    fake.fill(c.sx, K1)
    c.wait()
    c.check(c.legs() == {"long": 4} and c.book() == 4 and not c.errors(), "filled over two orders, all in the book",
            (c.legs(), c.book(), c.errors(), [s["body"]["quantity"] for s in c.sent(OPEN)]))
    fake.manual(c.sx, K1, "long", 5, lev=5)
    notes = len(c.notes)
    c.set_target(0, {"type": "chase"})
    c.settle()
    c.check(c.legs() == {"long": 5} and c.book() == 0 and [s["body"]["positionType"] for s in c.sent(CLOSE)] == ["execute"],
            "the reduce leg is one market close", (c.legs(), c.sent(CLOSE)))
    c.check(not [n for n in c.notes[notes:] if "falling back" in n.lower() or "fallback" in n.lower() or "limit" in n.lower()],
            "and says nothing about a fallback", c.notes[notes:])
    c.check(c.vw.auto_limit_toolkit(SYM, reduce_only=True) is None and c.vw.auto_limit_toolkit(SYM) is not None,
            "no limit toolkit for a reduce, one for an entry")
    return c.out, c.ws


def lot_entry(sym):
    """An entry is rounded to the nearest whole contract, whatever a contract is: 0.001 coin or 1000."""
    c = Chain(f"lot-entry-{sym}", sym=sym)
    each = float(fake.LOTS[c.coin]) * fake.read(c.sx)["marks"][c.coin]
    for want, n in ((1.8, 2), (7.4, 7), (600, 600)):
        have = c.legs().get("long", 0)
        c.set_target(want * each)
        c.settle()
        c.check(c.legs() == {"long": n} and c.book() == n and sum(int(s["body"]["quantity"]) for s in c.sent(OPEN)[-1:]) == n - have,
                f"{want:g} contracts' worth: {n} held", (c.legs(), c.book(), [s["body"]["quantity"] for s in c.sent(OPEN)]))
    c.set_target(599.3 * each)
    c.settle()
    c.check(c.legs() == {"long": 599} and c.book() == 599, "0.7 of a contract less: 1 closed", (c.legs(), c.book(), c.sent(CLOSE)))
    return c.out, c.ws


def lot_exit(how):
    """What is left in the book of an entry of 1000 contracts of 1000 coins each is closed whole, not taken off the book as too little to send.
    chase: 300 of it filled, then trading was paused and started. hand: the user closed 700 in the app. all: … and close all is pressed."""
    c = Chain(f"lot-exit-{how}", sym="1000PEPEUSDT")
    c.ex._CHASE_TIMEOUT_S = 10 ** 6   # the test's clock moves with every sleep
    c.set_target(1000 * 60, {"type": "chase"} if how == "chase" else None)
    c.round()
    if how == "chase":
        c.check(until(lambda: resting(c)), "the entry rests")
        fake.fill(c.sx, K1, 300)
        c.guard.trip_halt("t", "test")   # the rest of the chase is taken off
        c.wait()
        c.guard.clear_halt("test")
    else:
        c.wait()
        passes(c, 4)
        fake.manual(c.sx, K1, "long", -700, sym=c.coin)
        passes(c, 6)
    c.check(c.legs() == {"long": 300} and c.book() == 300 and not resting(c), "300 are left, in the book too", (c.legs(), c.book(), resting(c)))
    n = len(c.sent(CLOSE))
    if how == "all":
        close_all_(c)
    else:
        c.set_target(0)
    passes(c, 3)
    c.check([int(s["body"]["closeNum"]) for s in c.sent(CLOSE)[n:]] == [300] and not c.legs() and c.book() == 0,
            "all 300 closed", (c.legs(), c.book(), c.sent(CLOSE), c.errors()))
    return c.out, c.ws


def limit_lost(filled=0, post=False):
    """A limit entry that rests at CoinW and whose answer never gave its id: parked by a caller that says nothing of a limit, the
    next round finds it by our id and takes it off; what had filled is booked once, also all 5. post: a maker-only one, which CoinW's rows name by that."""
    c = Chain(f"limit-lost-{filled}-{post}")
    fake.fault(c.sx, "POST", OPEN, "no_id")
    try:
        c.order.place_limit_order(c.env, SYM, "long", 0.005, 59000, **({"post_only": True} if post else {}))
        c.check(False, "an accepted order without an id must raise")
    except c.order.OrderNotConfirmed as e:
        c.check(c.pf.park_or_halt("BTCUSDT", "coinw", e, 300.0, False) == "parked", "parked, not HALTed", str(e))
    up = lambda: [o for o in c.order.get_open_orders(c.env, SYM)]   # noqa: E731
    c.check(len(up()) == 1, "it rests", up())
    if filled:
        fake.fill(c.sx, K1, filled)
    c.pf._settle_parked()
    for _ in range(3):
        c.off += 30
        c.pf._settle_parked()
    c.check(not up() and not c.un.load() and c.legs() == ({"long": filled} if filled else {}) and c.book() == filled and len(c.sent(OPEN)) == 1,
            "taken off by the round, sent once, nothing left to ask, booked what filled", (up(), c.un.load(), c.legs(), c.book(), c.sent(OPEN)))
    return c.out, c.ws


def limit_lost_part():
    return limit_lost(2)


def no_money(what):
    """9008, the free balance does not pay for it. entry: nothing was taken, so it is refused, not parked, and the error says why. What it says of a close or of a
    stop is not known: a close is parked, a stop is read back."""
    c = with_stop(f"no-money-{what}", 5, 5) if what != "entry" else Chain("no-money-entry")
    if what == "entry":
        fake.update(c.sx, lambda st: (st.update(margin=True), st["accounts"][K1].update(available=1)))
        c.set_target(480)
        c.settle(3)
        c.check(not c.legs() and not c.un.load() and not c.guard.halted() and c.sent(OPEN), "refused, not parked", (c.legs(), c.un.load(), c.sent(OPEN)))
        c.check(c.errors() and "[order_reject:insufficient_margin]" in c.errors()[-1]["error"], "  and the error says why", c.errors())
    elif what == "close":
        fake.fault(c.sx, "DELETE", CLOSE, [9008])
        c.set_target(0)
        c.settle(1)
        c.check(len(c.un.load()) == 1 and len(c.sent(CLOSE)) == 1, "parked: it may have closed", (c.un.load(), c.sent(CLOSE)))
    else:
        for path in (c.order.TPSL_UPDATE, c.order.TPSL_ADD):
            fake.fault(c.sx, "POST", path, [9008])
            try:
                got = c.order._send("POST", path, c.env, {"instrument": "BTC"})
            except Exception as e:
                got = type(e).__name__
            c.check(got == "_SendUnknown", f"{path}: not known", got)
    return c.out, c.ws


def behind_lists(c, seconds, stops, off=False):
    """CoinW answers positions and what closed (`stops`: the stops too) as they are now, until `seconds` after the first of them is
    read (off: after it took a stop's cancel). The number of times that was read, in a list (off: whether the last read of the positions
    before a close left was behind)."""
    then, end, real, n = copy.deepcopy(fake.read(c.sx)["accounts"][K1]), [None], fake.answer, [0]
    keys, sent = ("legs", "events", "orders", *(("stops",) if stops else ())), []

    def answer(st, method, path, q, a):
        if off and (method, path) == ("DELETE", "/v1/perpum/order"):
            end[0] = end[0] or time.time() + seconds
        sent.extend([1] if (method, path) == ("DELETE", CLOSE) else [])
        if method == "GET" and a:
            end[0] = end[0] or (None if off else time.time() + seconds)
            late = end[0] is None or time.time() < end[0]
            if not off:
                n[0] += late
            elif path.startswith("/v1/perpum/positions") and "history" not in path and not sent:
                n[0] = late
            if late:
                a = {**a, **{k: then[k] for k in keys}}
        return real(st, method, path, q, a)
    fake.answer = answer
    return n


def leave(c, act):
    """The strategy exits, or halves; or close all. The contracts sent to close since."""
    n = len(c.sent(CLOSE))
    if act == "all":
        close_all_(c)
        passes(c, 6, 10)
    else:
        c.set_target(0 if act == "exit" else 180)
        passes(c, 12, 10)
    return [int(r["body"]["closeNum"]) for r in c.sent(CLOSE)[n:]]


def close_behind(act, user, late, stops, seen, takes=False):
    """Blave's stop of 8 fires beside the user's, CoinW's lists are `late` s behind (stops: that one too), and a close is due: none of
    theirs goes. seen: the stop was listed, else it never was. takes: CoinW takes the cancel of one that has fired."""
    c = with_stop(f"close-behind-{act}-{user}-{late}-{stops}-{seen}-{takes}", user, 8) if seen else None
    if not seen:
        c = Chain(f"close-behind-{act}-{user}-{late}-{stops}-{seen}-{takes}")
        fake.manual(c.sx, K1, "long", user, lev=5)
        c.set_target(480)
        c.settle()
        behind_stops(c)
    tells(c)
    fake.update(c.sx, lambda st: st.update(fired_cancel_ok=takes))
    read = behind_lists(c, late, stops, takes)
    fire(c)
    sent = leave(c, act)
    if takes and late <= 3:
        c.check(not read[0], "the close goes by a read that is not behind any more", read)
    else:
        c.check(read[0], "read while it is behind", read)
    c.check(c.legs() == {"long": user}, f"the user's {user} stay", (c.legs(), sent, c.book(), c.un.load()))
    return c.out, c.ws


def behind_stops(c):
    """A stop goes in and CoinW lists none of it, now or later."""
    real = fake.answer
    fake.answer = lambda st, method, path, q, a: {"code": 0, "data": [], "ts": int(time.time() * 1000)} if (method, path) == (
        "GET", "/v1/perpum/TPSL") else real(st, method, path, q, a)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
        c.check(False, "one that is not listed must raise")
    except c.order.StopUnrecognised:
        pass
    return lambda: setattr(fake, "answer", real)


CLOSE_BEHIND = {f"close_behind_{a}_{u}_{l}_{'stops' if s else 'rows'}{'' if k else '_unseen'}": (a, u, l, s, k)
                for a in ("exit", "reduce", "all") for u in (3, 10) for l in (2, 20, 100) for s in (True, False) for k in (True, False)}


# Known limits, red for now and counted apart: CoinW takes the cancel of a stop that has just fired, and what it closed is listed more than 3 s later. Neither was seen
# on the account (2026-12-28: such a cancel was refused in 9 of 9, what closed was listed within 1.0 s in 48 of 48, all in a quiet market)
# moved_near_unread: the user moves Blave's stop next to the price, it closes before Blave has read that, and what it closed is listed minutes late
LIMITS = {*(f"close_behind_{a}_10_{l}_taken" for a in ("exit", "reduce", "all") for l in (5, 20, 100)), *(f"exit_fires_at_cancel_25_{m}_{a}" for m in (0, 1) for a in (0, 1)), "moved_near_unread"}


def close_first_off(case):
    """A close beside the user's 10 with a stop of 8 that stands. exit, all: off first, Blave's part goes, nobody is asked or told. reduce: it is one
    of 3 first and stays. alone: nobody else's there: not taken off first. refused: the close is refused: it stands again in the next round."""
    c = with_stop(f"close-first-off-{case}", 0 if case == "alone" else 10, 8)
    tells(c)
    passes(c, 1)
    n = len(c.sent())
    if case == "refused":
        for _ in range(3):
            fake.fault(c.sx, "DELETE", CLOSE, [9001])
    if case == "all":
        close_all_(c)
    else:
        c.set_target(180 if case == "reduce" else 0)
        pass_(c)
    how = [("cancel" if r["path"] == OPEN else "close" if r["path"] == CLOSE else r["path"].rsplit("/", 1)[1]) for r in c.sent()[n:] if r["method"] == "DELETE" or r["path"].endswith("Tpsl")]
    if case == "refused":
        c.set_target(480)
        passes(c, 2)
        c.check(c.legs() == {"long": 18} and stop_sizes(c) == [8] and not [t for t in c.told if t[0] == "missing"], "nothing closed: the stop is back", (c.legs(), stop_sizes(c), c.told, how))
        return c.out, c.ws
    left = {"reduce": {"long": 13}, "alone": {}}.get(case, {"long": 10})
    c.check(c.legs() == left and how[:1 if case == "alone" else 2] == ["updateTpsl" if case == "reduce" else "cancel", "close"][case == "alone":], "closed, nothing taken off before it" if case == "alone" else "the stop is off, or one of 3, then Blave's part closes",
            (c.legs(), how))
    c.check(stop_sizes(c) == ([3] if case == "reduce" else []), "  what stands after it", (stop_sizes(c), how))
    passes(c, 4)
    c.check(c.legs() == left and stop_sizes(c) == ([3] if case == "reduce" else []) and not c.un.load() and not c.told, "  nothing more, nobody asked or told",
            (c.legs(), stop_sizes(c), c.un.load(), c.told))
    return c.out, c.ws


def close_list_empties(act, k):
    """From the k-th time a close reads the positions on, CoinW lists none, though all are there: the close is not done, the book keeps what is
    there, and Blave's stop stands as it was. Listed again: the next one closes Blave's part, the user's 10 stay."""
    c = with_stop(f"close-list-empties-{act}-{k}", 10, 8)
    tells(c)
    passes(c, 1)
    n, real, reads, low = len(c.sent(CLOSE)), fake.answer, [0], [True]

    def answer(st, method, path, q, a):
        got = real(st, method, path, q, a)
        if low[0] and method == "GET" and path.startswith("/v1/perpum/positions") and "history" not in path:
            reads[0] += 1
            return {**got, "data": []} if reads[0] >= k else got
        return got
    fake.answer = answer
    if act == "all":
        done = close_all_(c)
    else:
        c.set_target(0)
        c.round()
        c.wait()
        done = False
    # 4 and 5: it is not known yet that nothing but the cancel took the stop off; paused, none goes on for a position that is not listed
    off = k in ((4, 5, 6) if act == "all" else (5,))
    c.check(stop_sizes(c) == ([8] if c.legs() == {"long": 18} and not off else []), "its stop is there at once, or once the position is listed", (c.legs(), stop_sizes(c)))
    low[0] = False
    if act == "all":   # paused: no round follows, only the look for what is missing
        c.off += 150
        c.vw.tell_missing_stops()
    else:
        c.vw.resize_protection()
    left = c.legs().get("long", 0) - 10
    c.check(reads[0] >= k, "it was read that often", reads)
    c.check(c.book() == left and (done is not True or not left), "the book keeps what is there", (done, c.book(), c.legs(), c.un.load()))
    c.check(left in (0, 8) and stop_sizes(c) == ([8] if left else []), "  with its stop as it was", (c.legs(), stop_sizes(c)))
    if act == "all":
        close_all_(c)
        passes(c, 2)
    passes(c, 3)
    c.check(c.legs() == {"long": 10} and c.book() == 0 and not stop_sizes(c) and not c.un.load() and not [t for t in c.told if t[0] in ("missing", "took_yours")],
            "listed again: closed, theirs stay, nobody told", (c.legs(), c.book(), stop_sizes(c), c.un.load(), c.told))
    return c.out, c.ws


def close_bare_list_empties(act, k):
    """close_list_empties of a position that never had a stop: what opened it is listed, what closed it is not. Really over, it is over at once."""
    c = Chain(f"close-bare-list-empties-{act}-{k}")
    fake.manual(c.sx, K1, "long", 10, lev=5)
    c.set_target(480)
    c.settle(1)
    passes(c, 1)
    real, reads, low = fake.answer, [0], [True]

    def answer(st, method, path, q, a):
        got = real(st, method, path, q, a)
        if low[0] and method == "GET" and path.startswith("/v1/perpum/positions") and "history" not in path:
            reads[0] += 1
            return {**got, "data": []} if reads[0] >= k else got
        return got
    fake.answer = answer
    if act == "all":
        done = close_all_(c)
    else:
        c.set_target(0)
        c.round()
        c.wait()
        done = False
    c.check(reads[0] >= k, "it was read that often", reads)
    left = c.legs().get("long", 0) - 10
    c.check(c.book() == left and (done is not True or not left), "the book keeps what is there", (done, c.book(), c.legs(), c.un.load()))
    low[0] = False
    if act == "all":
        close_all_(c)
    passes(c, 4)
    c.check(c.legs() == {"long": 10} and c.book() == 0 and not c.un.load(), "listed again: closed, theirs stay", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def close_one_of_two(act, k):
    """The user has a second long of 9 on its own; from the k-th read of the positions on, the one Blave is in is not listed. The user's own is not closed for it."""
    c = with_stop(f"close-one-of-two-{act}-{k}", 10, 8)
    other = fake.manual(c.sx, K1, "long", 9, lev=5, source_new=True)
    passes(c, 1)
    real, reads = fake.answer, [0]

    def answer(st, method, path, q, a):
        got = real(st, method, path, q, a)
        if method == "GET" and path.startswith("/v1/perpum/positions") and "history" not in path:
            reads[0] += 1
            if reads[0] >= k:
                return {**got, "data": [r for r in got["data"] or [] if str(r.get("id")) == str(other)]}
        return got
    fake.answer = answer
    if act == "all":
        close_all_(c)
    else:
        c.set_target(0)
        c.round()
        c.wait()
    c.check(reads[0] >= k, "it was read that often", reads)
    c.check(all(str(r["body"]["id"]) != str(other) for r in c.sent(CLOSE)) and c.legs().get("long", 0) >= 19, "the user's 19 stay", (c.legs(), c.sent(CLOSE), c.book()))
    return c.out, c.ws


def close_refused_paused(how):
    """CoinW refuses the close and trading is paused. exit: an exit, paused as the refusal comes. all: a close-all. busy: the first stop sent after it is
    refused as well: one more is, before they would be told. late: the list of stops is 30 s behind, the one taken off still on it. The stop stands
    again at its price, for what it was for; nothing else is sent."""
    c = with_stop(f"close-refused-paused-{how}", 10, 8)
    tells(c)
    passes(c, 1)
    was, real, adds = [s[1:] for s in stands_at(c)], fake.answer, [0]

    def answer(st, method, path, q, a):
        if (method, path) == ("DELETE", CLOSE):
            if how == "exit":
                c.guard.trip_halt("t", "test")
            return {"code": 9111, "msg": "paused"}
        if path == "/v1/perpum/addTpsl":
            adds[0] += 1
            if how == "busy" and adds[0] <= c.order.SEND_TRIES:
                return {"code": 29001, "msg": "busy"}
        if how == "late" and a and path == "/v1/perpum/TPSL" and time.time() < behind:
            a = {**a, "stops": stops}
        return real(st, method, path, q, a)
    fake.answer = answer
    behind, stops = time.time() + 30, copy.deepcopy(fake.read(c.sx)["accounts"][K1]["stops"])
    n = len(c.sent())
    if how == "exit":
        c.set_target(0)
        c.round()
        c.wait()
    else:
        close_all_(c)
    if how == "late":
        for _ in range(6):   # the reconciler's look at every poll
            c.off += 30
            c.vw.tell_missing_stops()
    c.check(c.guard.halted() and c.legs() == {"long": 18} and c.book() == 8, "paused, nothing closed", (c.guard.halted(), c.legs(), c.book()))
    c.check([s[1:] for s in stands_at(c)] == was == [(8, 50000.0, 0.0)] and not c.order.owed_stops(), "its stop stands as it was", (stands_at(c), c.order.owed_stops()))
    passes(c, 8)
    c.check([s[1:] for s in stands_at(c)] == was and stop_moves(c, n).strip("-+") == "" and len(c.sent(CLOSE)) == 1 and not [t for t in c.told if t[0] != "failed"],
            "  nothing more is sent, nobody is told", (stands_at(c), stop_moves(c, n), c.sent(CLOSE), c.told))
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=48000)
        c.check(False, "  another one is refused while paused", stands_at(c))
    except c.order.ProtectionFailed:
        c.check([s[1:] for s in stands_at(c)] == was, "  another one is refused while paused", stands_at(c))
    return c.out, c.ws


def put_back_paused(how):
    """CoinW refuses a close-all, and the stop it took off goes on again while trading is paused. lost, lost_there: CoinW's answer to that is lost and the stop is not there, or
    is: it is not sent again for as long as that is not known. unlisted: no position is listed from the refusal on: nothing goes on until it is. unknown: the end of the close is not
    known: it does not go on, they are told; unknown_part: that close was for 5 of the 8. unsent: the close never left: it goes on; unsent_unstamped: … by a process that cannot tell when it
    began, so not known to be the same one: it does not. part: 3 of the 8 were closed: it goes on for the 5 that are left; part_larger: the stop was one
    of 10, two of them the user's: for those 5 as well; _busy: also when CoinW does not take it at first. All that is sent is the cancel, the close and that one stop."""
    c = with_stop(f"put-back-paused-{how}", 10, 8)
    tells(c)
    passes(c, 1)
    if how.startswith("part_larger"):
        change(c, fake.stops(c.sx, K1)[0]["id"], closePiece=10, currentPiece=10)
        pid = c.order._names(c.order.TPSL_DIR)[0]
        doc = c.order._load(c.order.TPSL_DIR, pid)
        doc["stops"][0]["n"] = 10
        c.order._save(c.order.TPSL_DIR, pid, doc)
    real, low, n = fake.answer, [False], len(c.sent())

    def answer(st, method, path, q, a):
        got = real(st, method, path, q, a)
        return {**got, "data": []} if low[0] and method == "GET" and path.startswith("/v1/perpum/positions") and "history" not in path else got

    def refuse(st, method, path, q, a):
        if (method, path) == ("DELETE", CLOSE):
            low[0] = how == "unlisted"
            if how.startswith("part"):
                return answer(st, method, path, {**q, "closeNum": 3}, a)
            return {"code": 9111, "msg": "paused"}
        return answer(st, method, path, q, a)
    fake.answer = answer if how.startswith("unknown") else refuse
    if how == "unknown_part":
        rules = c.order.get_contract_rules
        c.order.get_contract_rules = lambda *a: {**rules(*a), "max_market": 5}
    if how.startswith("unknown"):
        fake.fault(c.sx, "DELETE", CLOSE, "lost_before")
    elif how.startswith("unsent"):
        c.order._standing = lambda *a: (_ for _ in ()).throw(c.order.CoinwError("coinw: busy", code="500"))
    else:
        for _ in range(9 if how.startswith("lost") else c.order.SEND_TRIES if how == "part_larger_busy" else 0):
            fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", {"lost": "lost_before", "lost_there": "lost"}.get(how, [29001]))
    if how == "unsent_unstamped":
        c.guard._proc_started = lambda p: None
    close_all_(c)

    def polls(times):
        for _ in range(times):
            c.off += 5
            c.vw.tell_missing_stops()
    polls(20)   # under two minutes
    if how in ("unlisted", "unknown", "unknown_part"):
        c.check(not stop_sizes(c) and stop_moves(c, n) == "-", "nothing goes on", (stop_sizes(c), stop_moves(c, n)))
        low[0] = False
        polls(40)
    if how == "lost":
        c.check(stop_moves(c, n) == "-+", "sent once, not again while that is not known", stop_moves(c, n))
        polls(400)
        c.check(stop_moves(c, n).count("+") <= c.order.SENDS_IN_DOUBT, "  nor for ever", stop_moves(c, n))
    elif how.startswith("unknown") or how == "unsent_unstamped":
        c.check(not stop_sizes(c) and stop_moves(c, n) == "-", "nor later", (stop_sizes(c), stop_moves(c, n)))
    else:
        left = 5 if how.startswith("part") else 8
        c.check([s[1:] for s in stands_at(c)] == [(left, 50000.0, 0.0)] and c.legs() == {"long": 10 + left} and stop_moves(c, n) == ("-++++" if how == "part_larger_busy" else "-+"), "it stands for what is left, at its price, sent once",
                (stands_at(c), c.legs(), stop_moves(c, n)))
    c.check(how not in ("lost", "unknown", "unknown_part") or [t for t in c.told if t[0] == "missing"], "  they are told that there is none", c.told)
    c.check({(r["method"], r["path"]) for r in c.sent()[n:]} <= {("DELETE", OPEN), ("DELETE", CLOSE), ("POST", "/v1/perpum/addTpsl")} and len(c.sent(CLOSE)) == (not how.startswith("unsent")) and c.guard.halted(),
            "  nothing else is sent", c.sent()[n:])
    return c.out, c.ws


def marks_at(c, px):
    fake.update(c.sx, lambda st: st["marks"].update(BTC=float(px)))


def close_refused_bars_late():
    """The stop fires as it is taken off, the price is back at once and that trade is in its 1-minute bar 3 s later: the close, given up within a second, does not put another one
    on over the user's."""
    c = with_stop("close-refused-bars-late", 10, 8)
    tells(c)
    passes(c, 1)
    fake.update(c.sx, lambda st: st.update(bars_late=3))
    was = fires_at_cancel(25)
    real, over = fake.answer, []

    def answer(st, method, path, q, a):
        if path == "/v1/perpum/addTpsl":
            over.append(q["closePiece"])
        return real(st, method, path, q, a)
    fake.answer = answer
    c.guard.trip_halt("t", "test")
    c.order.stopped_out(c.env, SYM, "long", 0, closing=True)
    c.check(time.time() - was["until"] + 25 < 3, "given up at once", time.time() - was["until"] + 25)
    c.order.put_back_unclosed(c.env, SYM, "long")
    for _ in range(24):
        c.off += 5
        c.vw.tell_missing_stops()
    c.check("legs" in was and c.legs() == {"long": 10} and not over and not stop_sizes(c), "it fired, none stands over the user's 10", (c.legs(), over, stop_sizes(c), c.told))
    return c.out, c.ws


def close_refused_after_part(how):
    """Blave closed 3 of its 8 a while ago; the close of the other 5 is refused: the stop goes on again for those 5, near: once it is known that it did not fire."""
    c = with_stop(f"close-refused-after-part-{how}", 10, 8)
    tells(c)
    c.set_target(300)
    c.settle(1)
    passes(c, 2)
    c.check(stop_sizes(c) == [5] and c.book() == 5 and c.legs() == {"long": 15}, "Blave 5, the user 10", (stop_sizes(c), c.book(), c.legs()))
    if how == "near":
        marks_at(c, 50100)
    real = fake.answer
    fake.answer = lambda st, m, p, q, a: {"code": 9111, "msg": "paused"} if (m, p) == ("DELETE", CLOSE) else real(st, m, p, q, a)
    n = len(c.sent())
    close_all_(c)
    for _ in range(12):
        c.off += 5
        c.vw.tell_missing_stops()
    c.check([s[1:] for s in stands_at(c)] == [(5, 50000.0, 0.0)] and stop_moves(c, n) == "-+" and not c.told, "it stands for those 5", (stands_at(c), stop_moves(c, n), c.told))
    return c.out, c.ws


def close_refused_unwatched(beat):
    """A close-all is refused with the price near the stop's: it goes on again at the reconciler's next looks. That one has not beaten for `beat` s (None: never):
    from 300 s on nobody would look, and they are told as the close ends that there is no stop-loss."""
    c = with_stop(f"close-refused-unwatched-{beat}", 10, 8)
    tells(c)
    passes(c, 1)
    marks_at(c, 50100)
    real = fake.answer
    fake.answer = lambda st, m, p, q, a: {"code": 9111, "msg": "paused"} if (m, p) == ("DELETE", CLOSE) else real(st, m, p, q, a)
    close_all_(c, beat)
    c.check(not stop_sizes(c) and c.legs() == {"long": 18} and [t[0] for t in c.told] == ([] if beat == 100 else ["missing"]), "left to the reconciler" if beat == 100 else "told at once",
            (stop_sizes(c), c.legs(), c.told))
    return c.out, c.ws


def close_waits(act, k):
    """Between a close taking Blave's stop off and its order leaving pass `k` s (many symbols, a settlement), and the reconciler, another process, looks every
    20 s all along: the stop is not put back before the close is over, and nobody is told that there is none."""
    c = with_stop(f"close-waits-{act}-{k}", 10, 8)
    tells(c)
    passes(c, 1)
    n, send, pid, over = len(c.sent()), c.order._send_close, os.getpid, []

    def close(*a):
        run, c.vw._executing = c.vw._executing, lambda s: False   # what is under way in the closing process is not known to be a close
        try:
            for _ in range(k // 20):
                c.off += 20
                os.getpid = lambda: pid() + 1
                c.vw.tell_missing_stops()
                if act == "exit":
                    c.vw.resize_protection()
                os.getpid = pid
        finally:
            os.getpid, c.vw._executing = pid, run
        over.append((stop_moves(c, n), list(c.told)))
        return send(*a)
    c.order._send_close = close
    if act == "all":
        close_all_(c)
    else:
        c.set_target(0)
        c.round()
        c.wait()
    c.check(over == [("-", [])], "nothing is put back while the close is under way, nobody told", over)
    passes(c, 4)
    c.check(c.legs() == {"long": 10} and c.book() == 0 and stop_moves(c, n) == "-" and not c.un.load() and not c.told, "Blave's 8 are closed, the user's 10 stay",
            (c.legs(), c.book(), stop_moves(c, n), c.un.load(), c.told))
    return c.out, c.ws


def close_waits_again(act, long=False):
    """A close-all is refused with the price near the stop's, which waits to go on again, and its process ends. The next one (the button again, or the
    strategy's exit once trading goes on) has not sent its close 60 s after it began, the reconciler looking every 5 s: the stop is not put back meanwhile.
    long: CoinW takes no stop for a quarter of an hour in between, and does again."""
    c = with_stop(f"close-waits-again-{act}-{long}", 10, 8)
    tells(c)
    passes(c, 1)
    n, send, pid, started, real, over, no = len(c.sent()), c.order._send_close, os.getpid, c.guard._proc_started, fake.answer, [], [True]
    marks_at(c, 50100)
    fake.answer = lambda st, m, p, q, a: {"code": 9111, "msg": "paused"} if no[0] and (m, p) == ("DELETE", CLOSE) else {"code": 29001, "msg": "busy"} if no[0] and p == "/v1/perpum/addTpsl" else real(st, m, p, q, a)
    c.guard._proc_started = lambda p: "then" if p == 999_999 else started(p)
    os.getpid = lambda: 999_999
    close_all_(c)
    os.getpid, c.guard._proc_started = pid, started
    if long:
        c.guard.clear_halt("test")
        passes(c, 30)
        kept = {k for p in c.order._names(c.order.TPSL_DIR) for k, v in c.order._load(c.order.TPSL_DIR, p).items() if v and k in ("stops", "gone", "sent", "lately", "quiet", "lost", "owed")}
        c.check(kept == {"owed"}, "all there is on record is that it is owed", kept)
    no[0], n, told = False, n if not long else len(c.sent()), len(c.told)
    c.check(not stop_sizes(c) and (long or stop_moves(c, n) == "-") and c.legs() == {"long": 18}, "refused, the stop is off", (stop_sizes(c), stop_moves(c, n), c.legs()))

    def close(*a):
        run, c.vw._executing = c.vw._executing, lambda s: False
        try:
            for _ in range(12):
                c.off += 5
                os.getpid = os.getppid   # the reconciler's
                c.vw.tell_missing_stops()
                c.order.put_back_unclosed(c.env, SYM, "long")   # … which found it free to put back just before this close began
                os.getpid = pid
        finally:
            os.getpid, c.vw._executing = pid, run
        over.append((stop_moves(c, n), stop_sizes(c), c.told[told:]))
        return send(*a)
    c.order._send_close = close
    off = "" if long else "-"
    if act == "all":
        close_all_(c)
    else:
        if not long:
            c.guard.clear_halt("test")
        c.set_target(0)
        c.round()
        c.wait()
    c.check(over == [(off, [], [])], "nothing is put back while the second is under way, nobody told", over)
    passes(c, 4)
    c.check(c.legs() == {"long": 10} and c.book() == 0 and stop_moves(c, n) == off and not c.un.load() and not c.told[told:], "Blave's 8 are closed, the user's 10 stay",
            (c.legs(), c.book(), stop_moves(c, n), c.un.load(), c.told))
    return c.out, c.ws


def close_waits_over(how):
    """Trading is paused and a stop is off for a close. own: that close is this process's, still under way. dead: the process went away before it had said how that close
    ended. another: that number is another process now. unstamped, unread: when it began could not be read then, or cannot now. hangs: it is there and does nothing.
    Nothing goes on (Wei 2026-12-28: only where it is known what was closed), and the user is told, once: after two minutes, or after 15 where another process may be at it still."""
    c = with_stop(f"close-waits-over-{how}", 10, 8)
    tells(c)
    passes(c, 1)
    pid, started, n = os.getpid, c.guard._proc_started, len(c.sent())
    if how != "own":
        closer = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
        os.getpid = lambda: closer.pid
    c.guard._proc_started = {"another": lambda p: "then", "unstamped": lambda p: None}.get(how, lambda p: "now")
    c.order.stopped_out(c.env, SYM, "long", 0, closing=True)   # … and it gets no further
    os.getpid = pid
    if how == "dead":
        closer.kill()
        closer.wait()
    c.guard._proc_started = (lambda p: None) if how in ("dead", "unread", "unstamped") else lambda p: "now"
    c.guard.trip_halt("t", "test")
    run = c.vw._executing
    c.vw._executing = lambda s: how == "own"

    def looks(k):
        for _ in range(k):
            c.off += 20
            c.vw.tell_missing_stops()
        return [s[1:] for s in stands_at(c)]
    first = looks(5), list(c.told)
    c.check(first == ([], []), "100 s on: nothing goes on, nobody told", first)
    then, at = [], None
    for k in range(6, 50):
        then = looks(1)
        at = at or (k * 20 if c.told else None)
    c.check(at == (120 if how in ("dead", "another", "own") else 900), "how long until they are told", (at, c.told))
    if how == "own":
        c.vw._executing = lambda s: False
        then = looks(1)
        c.check(stop_moves(c, n) == "-", "  nor after 16 minutes, that is said", (stop_moves(c, n), c.told))
    c.check(not then and stop_moves(c, n) == "-", "16 minutes on: nor now", (then, stop_moves(c, n)))
    c.check([t[0] for t in c.told] == ["missing"], "  they are told that there is none, once", c.told)
    c.vw._executing, c.guard._proc_started = run, started
    if how not in ("own", "dead"):
        closer.kill()
        closer.wait()
    c.check(c.legs() == {"long": 18} and c.book() == 8, "  nothing closed", (c.legs(), c.book()))
    return c.out, c.ws


def missing_plain(other=False):
    """An order lib that says no more of what it owes than it always did: they are told as before. other: also while another venue whose stops
    follow the book, not bound here, has an order lib that does not load."""
    c = with_stop(f"missing-plain{'-other' * other}", 10, 8)
    tells(c)
    passes(c, 1)
    c.order.stopped_out(c.env, SYM, "long", 0, closing=True)
    c.guard.trip_halt("t", "test")
    owed = c.order.owed_stops
    c.order.owed_stops = lambda *a, **k: [{k: v for k, v in r.items() if k not in ("closing", "looked")} for r in owed(*a, **k)]
    if other:
        from lib import venue_traits
        venue_traits.TRAITS["othervenue"] = {"stops_follow_book": True}
        open("lib/account_othervenue.py", "w").close()
        with open("lib/order_othervenue.py", "w") as f:
            f.write("raise ImportError('half of an update')\n")
    for _ in range(8):
        c.off += 20
        c.vw.tell_missing_stops()
    c.check([t[0] for t in c.told] == ["missing"], "told, once", c.told)
    return c.out, c.ws


def close_refused_fired_before(how):
    """The stop fired 12 s before the close takes it off and CoinW's lists are behind, the one of stops too; it takes that cancel and refuses the close. What closed is
    listed 20 s later, the position 80 s later: it is not put back."""
    c = with_stop(f"close-refused-fired-before-{how}", 10, 8)
    tells(c)
    passes(c, 1)
    fake.update(c.sx, lambda st: st.update(fired_cancel_ok=True))
    then = copy.deepcopy(fake.read(c.sx)["accounts"][K1])
    fire(c)
    at, real, over = time.time(), fake.answer, []
    c.off += 12

    def answer(st, method, path, q, a):
        if (method, path) == ("DELETE", CLOSE):
            return {"code": 9111, "msg": "paused"}
        if path == "/v1/perpum/addTpsl":
            over.append(q["closePiece"])
        if method == "GET" and a:
            a = {**a, **{k: then[k] for k, s in (("legs", 92), ("stops", 14), ("events", 32), ("orders", 32)) if time.time() < at + s}}
        return real(st, method, path, q, a)
    fake.answer = answer
    if how == "all":
        close_all_(c)
        for _ in range(8):
            c.off += 10
            c.vw.tell_missing_stops()
    else:
        c.set_target(0)
        c.round()
        c.wait()
        passes(c, 9, 10)
    passes(c, 8)
    c.check(c.legs() == {"long": 10} and not over and not stop_sizes(c), "none stands over the user's 10", (c.legs(), over, stop_sizes(c), c.book(), c.told))
    return c.out, c.ws


def close_refused_near(how, px):
    """The close is refused and the price is at the stop's, or was within the two minutes before (px: near it, beyond it, 0 = not to be read, 1 = one bar is
    missing, 2 = it was there 90 s before): it goes on again once 30 s say it did not fire."""
    c = with_stop(f"close-refused-near-{how}-{px}", 10, 8)
    tells(c)
    passes(c, 1)
    was, real, adds, off, limits = [s[1:] for s in stands_at(c)], fake.answer, [], [], []
    if px > 2:
        marks_at(c, px)
    if px == 2:
        fake.update(c.sx, lambda st: st.update(traded=[["BTC", (time.time() - 90) * 1000, 50100.0]]))

    def answer(st, method, path, q, a):
        if (method, path) == ("DELETE", CLOSE) and len(off) < 2:
            return {"code": 9111, "msg": "paused"}
        if (method, path) == ("DELETE", "/v1/perpum/order"):
            off.append(time.time())
        if path == "/v1/perpum/addTpsl":
            adds.append(time.time())
        if path == "/v1/perpumPublic/klines":
            limits.append(int(q["limit"]))
            if not px:
                return {"code": 500, "msg": "busy"}
        r = real(st, method, path, q, a)
        if px == 1 and path == "/v1/perpumPublic/klines":
            del r["data"][1]
        return r
    fake.answer = answer
    if how == "all":
        close_all_(c)
    else:
        c.set_target(0)
        c.round()
        c.wait()
        c.set_target(480)   # the signal is back: nothing is to be closed any more
        if how == "exit_paused":
            c.guard.trip_halt("t", "test")
    for _ in range(4):
        c.off += 20
        c.vw.tell_missing_stops()
        if how == "exit":
            pass_(c)
    c.check([s[1:] for s in stands_at(c)] == was and len(adds) == 1 and adds[0] - off[0] >= c.order.LISTED_BY_S and adds[0] - off[0] < 90, "it stands again, 30 s after at the soonest",
            (stands_at(c), [a - off[0] for a in adds], c.order.owed_stops()))
    c.check(c.legs() == {"long": 18} and c.book() == 8 and not [t for t in c.told if t[0] != "failed"], "nothing closed, nobody told", (c.legs(), c.book(), c.told))
    c.check(len(limits) <= 3 * (1 + 2 * (not px)) and set(limits) <= {3, 4}, "the bars of 3 or 4 minutes are read, not over and over", limits)
    return c.out, c.ws


def close_refused_polls(px, took=0):
    """The close is refused with the price near the stop's, trading goes on: a round every 300 s, the reconciler's look every 5 s. The stop stands again within
    40 s of its cancel, and nobody is told. px 0: the bars cannot be read. took: it fills that many: the stop is for the rest."""
    c = with_stop(f"close-refused-polls-{px}-{took}", 10, 8)
    tells(c)
    passes(c, 1)
    was, real, on, off = [(8 - took, 50000.0, 0.0)], fake.answer, [], []
    if px:
        marks_at(c, px)

    def answer(st, method, path, q, a):
        if (method, path) == ("DELETE", CLOSE):
            if not took:
                return {"code": 9111, "msg": "paused"}
            q = {**q, "closeNum": took}
        if path == "/v1/perpumPublic/klines" and not px:
            return {"code": 500, "msg": "busy"}
        (off if (method, path) == ("DELETE", "/v1/perpum/order") else on if path == "/v1/perpum/addTpsl" else []).append(time.time())
        return real(st, method, path, q, a)
    fake.answer = answer
    c.set_target(0)
    c.round()
    c.wait()
    c.set_target((8 - took) * 60)   # the signal is back
    for _ in range(2):
        c.vw.ROUND_AT = time.time()
        c.vw.resize_protection()
        for _ in range(60):
            c.off += 5
            c.vw.tell_missing_stops()
        pass_(c)
    c.check(len(off) == len(on) == 1 and c.order.LISTED_BY_S <= on[0] - off[0] <= 40 and [s[1:] for s in stands_at(c)] == was, "it stands again half a minute after",
            ([a - off[0] for a in on], len(off), stands_at(c)))
    c.check(not c.told and c.legs() == {"long": 18 - took} and c.book() == 8 - took, "  nothing more closed, nobody told", (c.told, c.legs(), c.book()))
    return c.out, c.ws


def bars_far():
    """Which side of a price the trades have to stay on, and how far off (2%), for each kind of stop. They were at 60,000."""
    c = Chain("bars-far")
    got = {(side, k, px): c.order._far_from("BTC", side, {"sl": None, "tp": None, k: float(px)}, time.time() * 1000)
           for side in ("long", "short") for k in ("sl", "tp") for px in (50000, 59500, 60500, 70000)}
    far = {("long", "sl", 50000), ("long", "tp", 70000), ("short", "sl", 70000), ("short", "tp", 50000)}
    c.check({x for x, yes in got.items() if yes} == far, "far on the one side only", got)
    c.check(not c.order._far_from("BTC", "long", {"sl": 50000.0, "tp": 60500.0}, time.time() * 1000), "one with both: near either is near")
    return c.out, c.ws


def close_refused_back(how, again):
    """A stop of Blave's fires as it is taken off, the close is refused and CoinW's position is 45 s behind: another one goes on
    for a moment. It comes off as soon as the first is known to have fired. again: it fires before that, and closes the user's: they are told, once."""
    c = with_stop(f"close-refused-back-{how}-{again}", 10, 8)
    tells(c)
    passes(c, 1)
    was = fires_at_cancel(45)
    real, adds, n = fake.answer, [], len(c.sent())

    def answer(st, method, path, q, a):
        if (method, path) == ("DELETE", CLOSE):
            return {"code": 9111, "msg": "paused"}
        r = real(st, method, path, q, a)
        if path == "/v1/perpum/addTpsl":
            adds.append(a["stops"][-1]["id"])
        return r
    fake.answer = answer
    if how == "all":
        close_all_(c)
    else:
        c.set_target(0)
        c.round()
        c.wait()
    c.check("legs" in was and not adds, "the first fired, no other is on yet", (adds, stop_sizes(c)))
    c.off += 28   # over 30 s after the cancel, under 45
    if how == "all":
        c.vw.tell_missing_stops()
    else:
        c.vw.resize_protection()
    c.check(len(adds) == 1, "another one is on", (adds, stop_sizes(c)))
    if again:
        fire(c)
    passes(c, 10)
    c.check(c.legs() == {"long": 2 if again else 10} and not stop_sizes(c) and not c.un.load(), "none stands over the user's", (c.legs(), stop_sizes(c), c.book(), c.un.load()))
    c.check([t[:4] for t in c.told if t[0] != "failed"] == ([("took_yours", None, "50,000", "0.008 BTC")] if again else []), "what it closed of theirs is said, once", c.told)
    c.off += 3600
    if how == "all":
        c.guard.clear_halt("test")
        c.set_target(0)
    passes(c, 5)
    c.check(len([t for t in c.told if t[0] == "took_yours"]) == again and c.legs() == {"long": 2 if again else 10} and c.book() == 0, "  and not again", (c.told, c.legs(), c.book()))
    return c.out, c.ws


def reduce_stands(how):
    """Blave goes from 8 to 3 beside 10 of the user's. Its stop is made one of 3 under its own id before the close leaves, so that the two together
    never take more than its 8, and one stands all along. refuses: CoinW takes no new stop at all. fires: the stop goes off as that change arrives, CoinW
    does not find it: none of theirs is closed. rounds: a third of a contract over is not closed: 4 are left, and nothing is touched for it every round."""
    c = with_stop(f"reduce-stands-{how}", 10, 8)
    tells(c)
    passes(c, 1)
    real, least = fake.answer, []

    def answer(st, method, path, q, a):
        if path == "/v1/perpum/addTpsl" and how == "refuses":
            return {"code": 29001, "msg": "busy"}
        if path == "/v1/perpum/updateTpsl" and how == "fires" and not least:
            s = a["stops"][-1]
            s["triggerStatus"] = 1
            leg = next(x for x in a["legs"] if x["id"] == s["openId"])
            fake._close_leg(st, a, leg, 8, 50000.0, "api", "stopLoss", s["id"])
            least.append(0)
            return {"code": 9012, "msg": "not found"}
        r = real(st, method, path, q, a)
        if method != "GET" and a:
            least.append((sum(s["closePiece"] for s in a["stops"] if s["triggerStatus"] == 0), a["legs"][0]["n"] - 10))
        return r
    fake.answer = answer
    n = len(c.sent())
    left = 4 if how == "rounds" else 3
    c.set_target(220 if how == "rounds" else 180)
    c.settle(1)
    if how == "fires":
        passes(c, 8)
        c.check(c.legs() == {"long": 10} and not stop_sizes(c) and not [r for r in c.sent()[n:] if (r["method"], r["path"]) == ("DELETE", CLOSE)], "the stop closed Blave's 8, the user's 10 stay",
                (c.legs(), stop_sizes(c), c.sent()[n:]))
        return c.out, c.ws
    c.check(least == [(left, 8), (left, left)] and stop_moves(c, n) == "~", f"one of {left} stands before the close leaves and after it", (least, stop_moves(c, n)))
    passes(c, 8)
    c.check([s[1:] for s in stands_at(c)] == [(left, 50000.0, 0.0)] and c.legs() == {"long": 10 + left} and c.book() == left and stop_moves(c, n) == "~" and not c.told
            and not c.order.owed_stops() and not c.order.stuck_stops(), "  and that is all", (stands_at(c), c.legs(), stop_moves(c, n), c.told, c.order.stuck_stops()))
    return c.out, c.ws


def reduce_fired(when, lag):
    """Blave goes from 8 to 3 beside 10 of the user's, and its stop, one of 3 by then, fires: at the `when`-th request after CoinW made it so, before the
    close leaves or after it, or right after the close. For `lag` seconds the position and what closed are listed without that (None: what closed is never
    listed). No other stop is placed for it, and nothing of theirs is closed. short: the stop was one of 3 before, Blave keeps 5 and has 2 in the end: a stop
    that fired is not placed again for what is left, they are told.
    None: they are asked about it at the exit, and their answer is taken."""
    c = with_stop(f"reduce-fired-{when}-{lag}", 10, 3 if when == "short" else 8)
    tells(c)
    real, on, count, was, over = fake.answer, [False], [None], {}, []

    def fires(st, a):
        s = next(s for s in a["stops"] if s["triggerStatus"] == 0)
        leg = next(x for x in a["legs"] if x["id"] == s["openId"])
        s["triggerStatus"] = 1
        was.update(until=time.time() + (lag or 0), n=s["closePiece"], leg=leg["id"])
        was["oid"] = str(fake._close_leg(st, a, leg, s["closePiece"], 50000.0, "api", "stopLoss", s["id"]))

    def behind(a):
        """The account as CoinW lists it."""
        if not was or lag is not None and time.time() >= was["until"]:
            return a
        return {**a, "events": [e for e in a["events"] if e["orderId"] != was["oid"]], "orders": [o for o in a["orders"] if str(o["id"]) != was["oid"]],
                **({"legs": [{**x, "n": x["n"] + was["n"], "closed": x["closed"] - was["n"]} if x["id"] == was["leg"] else x for x in a["legs"]]} if lag is not None else {})}

    def answer(st, method, path, q, a):
        if path == "/v1/perpum/updateTpsl" and on == ["busy"]:
            return {"code": 429, "msg": "busy"}
        if a and count[0] is not None and not was:
            if count[0] == when:
                fires(st, a)
            count[0] += 1
        r = real(st, method, path, q, behind(a) if method == "GET" and a else a)
        if on[0] is True and path == "/v1/perpum/updateTpsl" and count[0] is None:
            count[0] = 0
        if on[0] is True and (method, path) == ("DELETE", CLOSE) and when in ("closed", "short") and not was:
            fires(st, a)
        if method != "GET" and a:
            stand, blaves = sum(s["closePiece"] for s in a["stops"] if s["triggerStatus"] == 0), sum(x["n"] for x in a["legs"]) - 10
            if on[0] is True and stand > blaves:
                over.append((path, stand, blaves))
        return r
    fake.answer = answer
    if when == "short":
        on[0] = "busy"
        c.set_target(480)
        c.settle(1)
        passes(c, 1)
        c.check(stop_sizes(c) == [3] and c.legs() == {"long": 18}, "one of 3 for Blave's 8", (stop_sizes(c), c.legs()))
    else:
        passes(c, 1)
    n, on[0] = len(c.sent()), True
    c.set_target(300 if when == "short" else 180)
    c.settle(1)
    left = 2 if when == "short" else 0
    if lag is None:
        c.set_target(0)
        c.settle(3)
        c.check(c.legs() == {"long": 10} and len(asks(c)) == 1 and asks(c)[0][3] == "0.003 BTC", "the exit asks about the 3", (c.legs(), asks(c)))
        c.un.resolve(SYM, 0.003, 50000.0)
        c.settle(3)
    passes(c, 8)
    c.check(was and not over and "+" not in stop_moves(c, n), "it fired, and none was placed for what it had closed", (was, over, stop_moves(c, n)))
    c.check(c.legs() == {"long": 10 + left} and round(c.book() - (0 if lag is None else 1000 * c.order.fired_qty(SYM, "long")), 6) == left and not stop_sizes(c), "the user's 10 are there",
            (c.legs(), c.book(), c.order.fired_qty(SYM, "long"), stop_sizes(c)))
    c.check([x[:2] for x in c.told] == ([("stop_short", "fired")] if left else []), "  told of what has none, else of nothing", c.told)
    c.set_target(0)
    c.settle(3)
    passes(c, 3)
    c.check(c.legs() == {"long": 10} and c.book() == 0 and not stop_sizes(c) and not c.un.load(), "  and after Blave is out", (c.legs(), c.book(), stop_sizes(c), c.un.load()))
    return c.out, c.ws


def reduce_again(part):
    """The stop of 8 is one of 3 for a close that does not leave and one of 2 for the next one, and that one does not leave either: it is one of 8 again.
    part: 2 were closed in between, it is one of 6."""
    c = with_stop(f"reduce-again-{part}", 10, 8)
    c.order.stopped_out(c.env, SYM, "long", 0, closing=0.008, taking=0.005)
    c.check(stop_sizes(c) == [3], "one of 3", stop_sizes(c))
    if part:
        c.order._close(c.env, SYM, "long", 0.002)
    have = 0.006 if part else 0.008
    c.order.stopped_out(c.env, SYM, "long", 0, closing=have, taking=round(have - 0.002, 3))
    c.check(stop_sizes(c) == [2] and c.legs() == {"long": 16 if part else 18}, "one of 2", (stop_sizes(c), c.legs()))
    c.order.put_back_unclosed(c.env, SYM, "long")
    c.check([s[1:] for s in stands_at(c)] == [(6 if part else 8, 50000.0, 0.0)], "what it was, less what Blave closed since", stands_at(c))
    return c.out, c.ws


def at_the_close(c):
    """What stands each time a close arrives, from now on."""
    out, inner = [], fake.answer

    def answer(st, method, path, q, a):
        if (method, path) == ("DELETE", CLOSE):
            out.append(sorted((s["closePiece"], float(s["stopLossPrice"] or 0)) for s in a["stops"] if s["triggerStatus"] == 0))
        return inner(st, method, path, q, a)
    fake.answer = answer
    return out


def reduce_two_positions():
    """The user has a second position on that side: which one a close takes is not certain, so Blave's stop comes off before it and one for the rest is placed after."""
    c = with_stop("reduce-two-positions", 10, 8)
    tells(c)
    fake.manual(c.sx, K1, "long", 9, lev=5, source_new=True)
    passes(c, 1)
    n, stood = len(c.sent()), at_the_close(c)
    c.set_target(180)
    c.settle(1)
    passes(c, 4)
    c.check(stood == [[]] and stop_moves(c, n) == "-+", "off when the close leaves, one placed after it", (stood, stop_moves(c, n)))
    c.check([s[1:] for s in stands_at(c)] == [(3, 50000.0, 0.0)] and c.legs() == {"long": 22} and c.book() == 3 and not c.told, "one of 3 stands", (stands_at(c), c.legs(), c.book(), c.told))
    return c.out, c.ws


def flat_book_stop():
    """Blave is out and its stop still stands, its cancel answered but without effect; trading is paused then, so nothing resizes. The round that reads
    the book flat leaves it, the one that does 20 s later or more takes it off. The user's own and one of a fixed quantity stay."""
    c = with_stop("flat-book-stop", 10, 5)
    fake.manual_stop(c.sx, K1, fake.read(c.sx)["accounts"][K1]["legs"][0]["id"], 4, sl=45000)
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=48000, qty=0.002)
    stay(c)
    c.set_target(0)
    c.settle(1)
    c.guard.trip_halt("t", "test")
    stay(c, False)
    c.vw._book_flat_since.clear()
    c.check(c.legs() == {"long": 10} and c.book() == 0 and sorted(stop_sizes(c)) == [2, 4, 5], "out, and it stands", (c.legs(), c.book(), stop_sizes(c)))
    c.round()
    c.off += 10
    c.round()
    c.check(sorted(stop_sizes(c)) == [2, 4, 5], "10 s: still there", stop_sizes(c))
    c.off += 15
    c.round()
    c.check(sorted(stop_sizes(c)) == [2, 4], "over 20 s: off, the other two stay", stop_sizes(c))
    c.guard.clear_halt("test")
    return c.out, c.ws


def reduce_nothing():
    """The user has a second position there, and the signal comes down by a third of a contract: nothing can be closed, so the stop is not touched for it."""
    c = with_stop("reduce-nothing", 10, 8)
    fake.manual(c.sx, K1, "long", 9, lev=5, source_new=True)
    passes(c, 1)
    n = len(c.sent())
    c.set_target(460)
    passes(c, 4)
    c.check(not stop_moves(c, n) and not c.sent(CLOSE) and stop_sizes(c) == [8], "nothing is sent", (stop_moves(c, n), c.sent(CLOSE), stop_sizes(c)))
    return c.out, c.ws


def reduce_refused(how):
    """The stop is one of 3 for a close of 5 of Blave's 8, and CoinW refuses that close: it is one of 8 again at once, paused or not. busy (paused): that change is not
    taken for a while, they are told that part of it has none. part: 2 of the 5 were closed: it is one of 6. price: it waits for a new price all
    along, and still gets it. dies: the process went away between the two, paused: what it closed is not known for certain, it stays one of 3 and they are told; another: that process is there still. again: … and this one has a close of
    its own refused then: it is this one's to put back. dies_unread: it went away before it had read that CoinW made it one of 3; dies_unsent: before CoinW had
    that change at all: it is one of 8 all along, and not looked at for ever."""
    c = with_stop(f"reduce-refused-{how}", 10, 8)
    tells(c)
    real, no, changes = fake.answer, [True], [0]

    def answer(st, method, path, q, a):
        if no[0] and path in ("/v1/perpum/updateTpsl", "/v1/perpum/addTpsl") and float(q.get("stopLossPrice") or 0) == 58000:
            return {"code": 9028, "msg": "not at this price"}
        if path == "/v1/perpum/updateTpsl" and how == "busy" and no[0]:
            changes[0] += 1
            if changes[0] > 1:
                return {"code": 429, "msg": "busy"}
        if (method, path) == ("DELETE", CLOSE) and no[0]:
            if how in ("paused", "busy"):
                c.guard.trip_halt("t", "test")
            if how != "part":
                return {"code": 9111, "msg": "paused"}
            q = {**q, "closeNum": 2}
        return real(st, method, path, q, a)
    fake.answer = answer
    if how == "price":
        moved(c, sl_price=58000)
    passes(c, 1)
    n, pid, started = len(c.sent()), os.getpid, c.guard._proc_started
    dies = how.startswith("dies")
    if dies or how in ("another", "again"):
        closer = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
        os.getpid, c.guard._proc_started = lambda: closer.pid, lambda p: "then"
        ask = c.order._request

        def gone(method, path, *a, **k):
            if path == "/v1/perpum/updateTpsl" and how in ("dies_unread", "dies_unsent"):
                if how == "dies_unread":
                    ask(method, path, *a, **k)
                raise SystemExit
            return ask(method, path, *a, **k)
        c.order._request = gone
        try:
            c.order.stopped_out(c.env, SYM, "long", 0, closing=0.008, taking=0.005)
        except SystemExit:
            pass
        c.order._request, os.getpid = ask, pid
        if dies:
            closer.kill()
            closer.wait()
        if how == "another":
            c.order.put_back_unclosed(c.env, SYM, "long")
            c.check(stop_sizes(c) == [3], "left to that process", stop_sizes(c))
        if how == "again":
            c.set_target(180)
            c.round()
            c.wait()
            c.check(stop_sizes(c) == [8] and c.legs() == {"long": 18}, "refused: it is one of 8 again at once", (stop_sizes(c), c.legs(), c.order._load(c.order.TPSL_DIR, c.order._names(c.order.TPSL_DIR)[0])))
            c.guard._proc_started = started
            closer.kill()
            closer.wait()
            return c.out, c.ws
        c.guard.trip_halt("t", "test")
        c.check(stop_sizes(c) == [8 if how == "dies_unsent" else 3], "as CoinW has it", stop_sizes(c))
        for _ in range(12):
            c.off += 20
            c.vw.tell_missing_stops()
        whole = how == "dies_unsent"
        c.check(stop_sizes(c) == [8 if whole else 3] and [t[:2] for t in c.told] == ([] if whole else [("stop_short", "stuck")]), "it is one of 8" if whole else "not touched, they are told",
                (stop_sizes(c), c.told))
        c.check(not whole or not c.order.stuck_stops(), "  and that is over", c.order.stuck_stops())
        c.guard._proc_started = started
        if how == "another":
            closer.kill()
            closer.wait()
        return c.out, c.ws
    c.set_target(180)
    c.round()
    c.wait()
    if how == "part":
        c.set_target(360)
        passes(c, 2)
    size = {"part": 6, "busy": 3}.get(how, 8)
    c.check([s[1:] for s in stands_at(c)] == [(size, 50000.0, 0.0)] and c.legs() == {"long": 16 if how == "part" else 18}, "it stands for what Blave has" if how != "busy" else "it cannot be changed back yet",
            (stands_at(c), c.legs(), stop_moves(c, n)))
    c.set_target(size * 60 if how != "busy" else 480)
    no[0] = how == "busy"
    passes(c, 8)
    if how == "busy":
        for _ in range(10):   # the reconciler's look at every poll
            c.off += 20
            c.vw.tell_missing_stops()
        c.check([t[:2] for t in c.told] == [("stop_short", "stuck")] and c.guard.halted(), "they are told that part of it has none", (c.told, stands_at(c)))
        no[0] = False
        for _ in range(3):
            c.off += 30
            c.vw.tell_missing_stops()
        size = 8
    c.check([s[1:] for s in stands_at(c)] == [(size, 58000.0 if how == "price" else 50000.0, 0.0)] and "+" not in stop_moves(c, n) and "-" not in stop_moves(c, n), "the same one, never off",
            (stands_at(c), stop_moves(c, n)))
    c.check(len(c.told) == (how == "busy"), "nothing else is said", c.told)
    return c.out, c.ws


def close_refused_new_price(how, took):
    """The stop is to get a price CoinW does not take yet when a close takes it off. The close is refused, or fills `took` of 8: the stop goes on again at the price
    it had, for the rest, paused or not, and still gets the new price once CoinW takes it."""
    c = with_stop(f"close-refused-new-price-{how}-{took}", 10, 8)
    tells(c)
    real, no = fake.answer, [True]

    def answer(st, method, path, q, a):
        if no[0] and path in ("/v1/perpum/updateTpsl", "/v1/perpum/addTpsl") and float(q.get("stopLossPrice") or 0) == 58000:
            return {"code": 9028, "msg": "not at this price"}
        if (method, path) == ("DELETE", CLOSE):
            if how == "paused":
                c.guard.trip_halt("t", "test")
            if not took:
                return {"code": 9111, "msg": "paused"}
            q = {**q, "closeNum": took}
        return real(st, method, path, q, a)
    fake.answer = answer
    moved(c, sl_price=58000)
    passes(c, 1)
    c.check([s[1:] for s in stands_at(c)] == [(8, 50000.0, 0.0)] and c.order.stuck_stops(), "it waits for the new price", (stands_at(c), c.order.stuck_stops()))
    c.set_target(0)
    c.round()
    c.wait()
    c.check([s[1:] for s in stands_at(c)] == [(8 - took, 50000.0, 0.0)], "the close is over: it stands at the price it had", (stands_at(c), c.legs()))
    fake.answer = lambda st, m, p, q, a: {"code": 9111, "msg": "paused"} if (m, p) == ("DELETE", CLOSE) else answer(st, m, p, q, a)
    c.set_target((8 - took) * 60)
    no[0] = False
    if how == "paused":
        c.guard.clear_halt("test")
    passes(c, 3)
    c.check([s[1:] for s in stands_at(c)] == [(8 - took, 58000.0, 0.0)] and c.legs() == {"long": 18 - took}, "and gets the new one once it can", (stands_at(c), c.legs()))
    return c.out, c.ws


def close_refused_fired(late, rows=0, how="all", legs=0):
    """Blave's stop fires as a close takes it off, CoinW taking the cancel, and the close is refused; the position says so `late` s after, what closed it
    `rows` s after (legs: the position after that long, what closed it after `late`). It is not put back over the user's. The price is back where it was at once.
    part: the close fills 3."""
    c = with_stop(f"close-refused-fired-{late}-{rows}-{how}-{legs}", 10, 8)
    tells(c)
    passes(c, 1)
    was = fires_at_cancel(late, rows=rows, legs=legs)
    real, over, closes = fake.answer, [], [0]

    def answer(st, method, path, q, a):
        if (method, path) == ("DELETE", CLOSE):
            closes[0] += 1
            if how != "part" or closes[0] > 1:
                return {"code": 9111, "msg": "paused"}
            q = {**q, "closeNum": 3}
        if path == "/v1/perpum/addTpsl":
            over.append(q["closePiece"])
        return real(st, method, path, q, a)
    fake.answer = answer
    if how == "all":
        close_all_(c)
    else:
        c.set_target(0)
        c.round()
        c.wait()
        passes(c, 9, 10)
    passes(c, 8)
    c.check("legs" in was and (how == "part" or c.legs() == {"long": 10}) and not over and not stop_sizes(c), "it fired, none stands over the user's 10", (c.legs(), over, stop_sizes(c), c.book(), c.un.load(), c.told))
    return c.out, c.ws


def close_long_after(k):
    """A stop was looked at for a close that never left, `k` s before the user closes everything in the app and another close is due: nothing is there."""
    c = with_stop(f"close-long-after-{k}", 10, 8)
    passes(c, 1)
    c.order.stopped_out(c.env, SYM, "long", wait=True, closing=True)
    fake.manual(c.sx, K1, "long", -18)
    fake.update(c.sx, lambda st: st["accounts"][K1].update(stops=[]))
    c.off += k
    try:
        got = c.order.place_market_order(c.env, SYM, "long", 0.008, reduce_only=True)
    except c.order.CoinwError as e:
        got = str(e)
    c.check(got is False if k > 600 else "nothing closed" in str(got), "a close that began then has not seen the end of it, a later one has", got)
    return c.out, c.ws


def close_part_paused(took, busy=False):
    """Trading is paused as an exit goes out and CoinW fills `took` of its 8: the stop stands for the rest, at its price, no larger, and no other is sent.
    busy: CoinW takes none at first, one more is sent before they would be told."""
    c = with_stop(f"close-part-paused-{took}-{busy}", 10, 8)
    tells(c)
    passes(c, 1)
    real = fake.answer

    def answer(st, method, path, q, a):
        if (method, path) == ("DELETE", CLOSE):
            c.guard.trip_halt("t", "test")
            q = {**q, "closeNum": took}
        if path == "/v1/perpum/addTpsl":
            adds[0] += 1
            if busy and adds[0] <= c.order.SEND_TRIES:
                return {"code": 29001, "msg": "busy"}
        return real(st, method, path, q, a)
    fake.answer, adds = answer, [0]
    n = len(c.sent())
    c.set_target(0)
    c.round()
    c.wait()
    c.check(bool(stop_sizes(c)) is not busy, "CoinW took it, or not yet", stop_sizes(c))
    c.off += 150
    c.vw.tell_missing_stops()
    passes(c, 8)
    c.check(c.guard.halted() and c.legs() == {"long": 18 - took} and c.book() == 8 - took, "paused, part of it closed", (c.guard.halted(), c.legs(), c.book()))
    c.check([s[1:] for s in stands_at(c)] == [(8 - took, 50000.0, 0.0)] and stop_moves(c, n) == ("-++++" if busy else "-+") and not [t for t in c.told if t[0] != "failed"],
            "the rest has its stop, nobody is told", (stands_at(c), stop_moves(c, n), c.order.owed_stops(), c.told))
    return c.out, c.ws


def close_one_empty_read(act, k):
    """Blave's stop fired and CoinW lists no row of it; the close reads the positions as none, once, at its k-th read: what is in question
    still is. None of the user's 10 goes."""
    c = with_stop(f"close-one-empty-read-{act}-{k}", 10, 8)
    passes(c, 1)
    fire(c)
    late_rows(c)
    real, reads = fake.answer, [0]

    def answer(st, method, path, q, a):
        got = real(st, method, path, q, a)
        if method == "GET" and path.startswith("/v1/perpum/positions") and "history" not in path:
            reads[0] += 1
            return {**got, "data": []} if reads[0] == k else got
        return got
    fake.answer = answer
    sent = leave(c, act)
    c.check(reads[0] >= k and c.legs() == {"long": 10} and not sent, "nothing sold", (reads, c.legs(), sent))
    if act == "all":
        close_all_(c)
    c.check(len(c.un.load()) == 1 and c.book() == 8 and not c.sent(CLOSE), "  asked", (c.un.load(), c.book()))
    return c.out, c.ws


def unsaid_stop(case):
    """What the lists say nothing of, by the time Blave goes out beside 10 of the user's (Wei 2026-12-28). by_app: they took the stop off themselves two and a half
    minutes before: Blave goes at once, nobody is asked. soon, at_once: that was a minute before, half a minute: asked, and it goes by itself when two minutes are over.
    never, never_soon: none of three sent was ever listed, the last of them over two minutes before, or just now: it may stand all the same: asked, and nothing goes till they have
    answered, however long that takes. theirs_0: 0 of theirs there: not held."""
    never, soon = case.startswith("never"), case in ("soon", "at_once")
    if never or case == "theirs_0":
        c = Chain(f"unsaid-stop-{case}")
        if case != "theirs_0":
            fake.manual(c.sx, K1, "long", 10, lev=5)
        c.set_target(480)
        c.settle()
        behind_stops(c)
        fake.update(c.sx, lambda st: st["accounts"][K1].update(stops=[]))
    else:
        c = with_stop(f"unsaid-stop-{case}", 10, 8)
        by_app(c, fake.stops(c.sx, K1)[0]["id"])
    tells(c)
    passes(c, {"theirs_0": 1, "at_once": 1, "soon": 2, "never": 14}.get(case, 6))
    c.check(not c.un.load(), "no exit due: not asked", (c.un.load(), c.told))
    n = len(c.sent(CLOSE))
    c.set_target(0)
    pass_(c)
    if soon or never:
        c.check(len(c.sent(CLOSE)) == n and len(c.un.load()) == 1 and asks(c)[-1] == ("gone", "sl", "long", "0.008 BTC", "0.008 BTC"), "an exit: asked, nothing sent",
                (c.legs(), asks(c), c.un.load()))
        passes(c, 20 if never else 5)
    if never:
        c.check(len(c.sent(CLOSE)) == n and len(c.un.load()) == 1 and c.legs() == {"long": 18}, "  10 minutes on: held still", (c.legs(), c.un.load()))
        c.un.resolve(SYM, 0)
        passes(c, 3)
    c.check(c.legs() == ({} if case == "theirs_0" else {"long": 10}) and c.book() == 0 and not c.un.load() and len(asks(c)) == (soon or never),
            "out, theirs stay", (c.legs(), c.book(), c.un.load(), asks(c)))
    return c.out, c.ws


def went_unsaid(why, how):
    """Blave's stop went two and a half minutes ago and CoinW has not said why; Blave has 8, the user 10. how: Blave goes out (exit), down to 3 (reduce), or all is closed
    (all). off: the user took it off, what closed and the position say so: it goes, nobody is asked. unlisted: it fired, the position has 8 less and no row says what
    closed: asked, nothing is sent till they have answered. late: … and for a minute the position did not have it either. unread: what closed cannot be read: nothing is sent, they
    hear that the order fails, and it goes once it can."""
    c = with_stop(f"went-unsaid-{why}-{how}", 10, 8)
    tells(c)
    if why in ("unlisted", "late"):
        legs, until, inner = fake.read(c.sx)["accounts"][K1]["legs"], time.time() + 75, fake.answer
        fire(c)
        late_rows(c)
        if why == "late":
            fake.answer = lambda st, m, p, q, a: inner(st, m, p, q, {**a, "legs": legs} if m == "GET" and a and time.time() < until else a)
    else:
        by_app(c, fake.stops(c.sx, K1)[0]["id"])
    passes(c, 6)
    c.check(not c.un.load(), "not asked by itself", c.un.load())
    n, bad = len(c.sent(CLOSE)), [why == "unread"]
    unanswered_get(c, "/v1/perpum/positions/history", lambda: bad[0])

    def go():
        if how == "all":
            close_all_(c)
        else:
            c.set_target(0 if how == "exit" else 180)
            pass_(c)
    go()
    if why in ("unlisted", "late"):
        c.check(len(c.sent(CLOSE)) == n and len(c.un.load()) == 1 and asks(c)[-1][3] == "0.008 BTC" and c.legs() == {"long": 10}, "asked, nothing sent", (c.sent(CLOSE)[n:], asks(c), c.legs()))
        c.un.resolve(SYM, 0.008, 50000.0)
        passes(c, 3)
        c.check(len(c.sent(CLOSE)) == n and c.legs() == {"long": 10} and not c.un.load(), "  the user says it fired: nothing is closed", (c.sent(CLOSE)[n:], c.legs(), c.un.load()))
        return c.out, c.ws
    if why == "unread":
        c.check(len(c.sent(CLOSE)) == n and c.legs() == {"long": 18}, "not read: nothing is sent", (c.sent(CLOSE)[n:], c.legs()))
        if how != "all":
            passes(c, 3)
        c.check(len(c.sent(CLOSE)) == n and [e for e in c.errors() if ("還在就只平 Blave 的 0.008 BTC。" if how == "all" else "/v1/perpum/positions/history") in e["error"] and not e.get("silent")] and not c.un.load(),
                "  nor in the next rounds, and they hear that the order fails", (c.sent(CLOSE)[n:], c.errors(), c.un.load()))
        bad[0] = False
        go()
        passes(c, 2)
    left = 3 if how == "reduce" else 0
    c.check(c.legs() == {"long": 10 + left} and sum(s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]) == 8 - left and not c.un.load() and not asks(c), "it goes, nobody is asked, the user's 10 stay",
            (c.legs(), c.sent(CLOSE)[n:], c.un.load(), asks(c)))
    return c.out, c.ws


def asked_unprompted(case):
    """The stop fired, its row is not listed, no exit is due: asked once after 5 minutes. listed: then it is: let go by itself."""
    c = with_stop(f"asked-unprompted-{case}", 10, 8)
    tells(c)
    fire(c)
    listed = late_rows(c)
    passes(c, 8)
    c.check(not c.un.load(), "4 minutes: not asked", c.un.load())
    passes(c, 5)
    c.check(len(c.un.load()) == 1 and len(asks(c)) == 1 and asks(c)[0][:3] == ("gone", "sl", "long"), "after 5: asked", (asks(c), c.un.load()))
    passes(c, 20)
    c.check(len(asks(c)) == 1 and c.legs() == {"long": 10}, "  once", (asks(c), c.legs()))
    if case == "listed":
        listed()
    else:
        c.un.resolve(SYM, 0.008)
    passes(c, 3)
    c.set_target(0)
    passes(c, 4)
    c.check(not c.un.load() and c.legs() == {"long": 10} and c.book() == 0, "  known: nothing left to close", (c.un.load(), c.legs(), c.book()))
    return c.out, c.ws


def exit_beside_rest(case):
    """The user has an order of their own resting that closes 5 of the 12, so CoinW refuses to close Blave's 10 (9208). Nothing closed for certain: not parked,
    no pause, tried every round, told once, in the third one. Theirs is never taken off; once they cancel it Blave is out and their 2 stay. all: by close all.
    unread: the open orders cannot be read. unlisted: they are read and it is not among them: told in the second one, as any refused reduce-only is."""
    c = with_stop(f"exit-beside-rest-{case}", 2, 10)
    if case == "unread":   # whose order it is cannot be read then: not said to be theirs
        c.order._resting = lambda *a, **k: (_ for _ in ()).throw(c.order.CoinwError("coinw: busy"))
    if case == "unlisted":
        c.order._resting = lambda *a, **k: []
    told_from = 2 if case == "unlisted" else 3
    fake.update(c.sx, lambda st: st["accounts"][K1]["orders"].append({
        "id": 4243, "instrument": "BTC", "direction": "long", "totalPiece": 5, "tradePiece": 0, "avgPrice": "0", "leverage": 5, "positionModel": 1,
        "status": "close", "source": "web", "liquidateBy": "manual", "createdDate": int(time.time() * 1000), "thirdOrderId": "", "posType": "plan",
        "orderPrice": 70000.0, "orderStatus": "unFinish", "originalType": "plan"}))
    rows = lambda: [r for r in json.load(open("manager/order_errors.json")) if "[order_reject:reduce_only_rejected]" in str(r.get("error"))] if os.path.exists("manager/order_errors.json") else []   # noqa: E731
    n = len(c.sent(CLOSE))
    if case == "all":
        got = close_all_(c)
        c.check(got is not True and len(rows()) == 1 and "cancel it in the CoinW app" in rows()[0]["error"] and rows()[0]["still_booked"] == "occupied", "close all: said not to be done, and why", (got, rows()))
    else:
        c.set_target(0)
        for i in (1, 2, 3, 4):
            passes(c, 1)
            c.check(len(c.sent(CLOSE)) == n + i and len([r for r in rows() if not r.get("silent")]) == (i >= told_from), f"round {i}: tried again, {'told once' if i >= told_from else 'not told yet'}",
                    (len(c.sent(CLOSE)) - n, rows()))
        c.check([r.get("still_booked") for r in rows()] == [None if case in ("unread", "unlisted") else "occupied"] * len(rows()), "  the row says that a closing order of theirs holds the contracts, only when it was seen", rows())
        c.check(rows()[-1]["error"].startswith("[order_reject:reduce_only_rejected]") and "cancel it in the CoinW app" in rows()[-1]["error"], "  why, whole", rows())
    c.check(c.legs() == {"long": 12} and c.book() == 10 and not c.un.load() and c.guard.halted() == (case == "all"), "nothing closed, the book as it was, not parked",
            (c.legs(), c.book(), c.un.load(), c.guard.halted()))
    c.check([o["id"] for o in resting(c)] == [4243] and len(stands_at(c)) == 1, "theirs is not touched, Blave's stop stands", (resting(c), stands_at(c)))
    fake.update(c.sx, lambda st: st["accounts"][K1]["orders"][-1].update(orderStatus="cancel"))
    if case == "all":
        close_all_(c)
    passes(c, 2)
    c.check(c.legs() == {"long": 2} and c.book() == 0 and not c.un.load(), "they cancel it: Blave is out, their 2 stay", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def limit_nameless(case):
    """CoinW lists unfilled entries without our id. rests: the answer was lost and the order rests: never taken for one that did not
    arrive, never sent again, booked once it fills. answered: … and the user says none of it filled: not let go while it rests, and entered once when it is off.
    filled_all: … or that all of it did, one just like it resting: taken at their word. theirs: it did not arrive, the user has one just like it: held while that one
    rests, and that one is not touched. named: answered, CoinW lists it with our id. part: answered, 2 of it filled. unread: answered while the lists cannot be
    read. killed: the process ended before it was parked: the next one does not enter beside it. swept: its id was noted, the reconciler starts again: taken off by that id, the user's is not."""
    c = Chain(f"limit-nameless-{case}")
    fake.update(c.sx, lambda st: st.update(rests_named=False))
    up = lambda: [(str(o["id"]), o["thirdOrderId"]) for o in resting(c)]   # noqa: E731

    def by_hand():
        fake.update(c.sx, lambda st: st["accounts"][K1]["orders"].append({
            "id": 4242, "instrument": "BTC", "direction": "long", "totalPiece": 5, "tradePiece": 0, "avgPrice": "0", "leverage": 5, "positionModel": 1,
            "status": "open", "source": "web", "liquidateBy": "manual", "createdDate": int(time.time() * 1000), "thirdOrderId": "", "posType": "plan",
            "orderPrice": 59000.0, "orderStatus": "unFinish", "originalType": "plan"}))
    if case == "swept":
        c.order.place_limit_order(c.env, SYM, "long", 0.005, 59000, client_order_id=c.vw._cid())
        by_hand()
        c.order._sent.clear()   # another process
        c.check(len(up()) == 2 and c.vw.sweep_orphan_orders() == 1 and up() == [("4242", "")], "Blave's is taken off, the user's stays", up())
        return c.out, c.ws
    fake.fault(c.sx, "POST", OPEN, "lost_before" if case == "theirs" else "lost")
    try:
        c.order.place_limit_order(c.env, SYM, "long", 0.005, 59000, client_order_id=c.vw._cid())
        c.check(False, "a lost answer must raise")
    except c.order.OrderNotConfirmed as e:
        if case != "killed":
            c.check(c.pf.park_or_halt("BTCUSDT", "coinw", e, 300.0, False) == "parked", "parked, not HALTed", str(e))
    if case == "killed":
        c.off += 5
        c.order._began = time.time()
        c.set_target(300)
        c.order._sent.clear()
        real, slept = c.order.time.sleep, []
        c.order.time.sleep = lambda s: (slept.append(s), setattr(c, "off", c.off + s)) if s > 30 else real(s)
        c.settle(3)
        c.order.time.sleep = real
        c.check(slept and len(up()) == 1 and len(c.sent(OPEN)) == 1 and len(c.un.load()) == 1 and c.book() == 0, "after a restart: parked, nothing sent beside it",
                (slept, up(), len(c.sent(OPEN)), c.un.load(), c.book()))
        fake.fill(c.sx, K1, 5)
        c.settle(4)
        c.check(c.legs() == {"long": 5} and c.book() == 5 and not c.un.load() and len(c.sent(OPEN)) == 1, "  it fills: booked once, nothing bought beside it",
                (c.legs(), c.book(), c.un.load(), len(c.sent(OPEN))))
        return c.out, c.ws

    def answer(*a):
        try:
            c.un.resolve(SYM, *a)
            return "taken"
        except ValueError as e:
            return str(e)
    if case in ("named", "part", "unread"):
        if case == "part":
            fake.fill(c.sx, K1, 2)
        fake.update(c.sx, lambda st: st.update(rests_named=case == "named"))
        if case == "unread":
            real, c.order._resting = c.order._resting, lambda *a: (_ for _ in ()).throw(c.order.CoinwError("coinw: busy"))
        got = [answer(0), answer(0.002, 59000.0)]
        c.check(all(g.startswith("not released: CoinW's open orders cannot be read now" if case == "unread" else "not released: CoinW still lists an unfilled long order of 5 contracts")
                    for g in got) and len(c.un.load()) == 1 and c.book() == 0, "answered: not let go", (got, c.un.load(), c.book()))
        if case == "unread":
            c.order._resting = real
        fake.update(c.sx, lambda st: st["accounts"][K1]["orders"].clear())
        n = 2 if case == "part" else 0
        c.check(answer(n / 1000, 59000.0) == "taken" and not c.un.load() and c.book() == n, "  once it is off: taken at their word", (c.un.load(), c.book()))
        return c.out, c.ws
    if case == "theirs":
        by_hand()
    for _ in range(20):
        c.off += 30
        c.pf._settle_parked()
    c.check(len(up()) == 1 and len(c.un.load()) == 1 and len(c.sent(OPEN)) == 1 and c.book() == 0, "10 minutes on: still not known, nothing sent again, it rests",
            (up(), c.un.load(), len(c.sent(OPEN)), c.book()))
    if case in ("answered", "filled_all"):
        if case == "filled_all":
            c.check(answer(0.005, 59000.0) == "taken" and c.book() == 5 and not c.un.load(), "all of it filled, they say: booked", (c.book(), c.un.load()))
            return c.out, c.ws
        got = [answer(0), answer(0.002, 59000.0)]
        c.check(all(g.startswith("not released: CoinW still lists an unfilled long order of 5 contracts at 59000") for g in got) and len(c.un.load()) == 1 and c.book() == 0,
                "none, or part of it, filled, they say: not let go while it rests", (got, c.un.load(), c.book()))
        fake.update(c.sx, lambda st: st["accounts"][K1]["orders"].clear())
        c.check(answer(0) == "taken" and not c.un.load(), "  once it is off: let go", c.un.load())
        c.set_target(300)
        c.settle(3)
        c.check(c.legs() == {"long": 5} and c.book() == 5 and len(c.sent(OPEN)) == 2, "  and entered once", (c.legs(), c.book(), len(c.sent(OPEN))))
        return c.out, c.ws
    if case == "rests":
        fake.fill(c.sx, K1, 5)
    else:
        fake.update(c.sx, lambda st: st["accounts"][K1]["orders"].clear())
    for _ in range(4):
        c.off += 30
        c.pf._settle_parked()
    n = 5 if case == "rests" else 0
    c.check(not c.un.load() and c.book() == n and c.legs() == ({"long": 5} if n else {}), "it fills: booked once" if n else "theirs is gone: let go, nothing booked",
            (c.un.load(), c.book(), c.legs()))
    return c.out, c.ws


def cancelled_behind():
    """A chased entry beside the user's 5: 1 of it fills right before its cancel, the user closes 1 of theirs, and the list of the filled ones is
    a minute behind. As many contracts are held as before it: still not called unfilled."""
    c = Chain("cancelled-behind")
    fake.manual(c.sx, K1, "long", 5, lev=5)
    c.off += 10
    c.set_target(250, {"type": "chase"})
    real = c.order.cancel_order

    def cancel(*a, **kw):
        c.order.cancel_order = real
        fake.update(c.sx, lambda st: st.update(lag_s=60))
        fake.fill(c.sx, K1, 1)
        fake.manual(c.sx, K1, "long", -1)
        return real(*a, **kw)
    c.order.cancel_order = cancel
    c.round()
    c.check(until(lambda: resting(c)), "the entry rests")
    fake.update(c.sx, lambda st: st["marks"].update(BTC=60010.0))
    c.wait()
    c.check(c.legs() == {"long": 5} and len(c.sent(OPEN)) == 1 and len(c.un.load()) == 1, "parked, nothing more sent", (c.legs(), len(c.sent(OPEN)), c.un.load()))
    c.off += 60
    c.round()
    c.check(not c.un.load() and c.book() == 1, "  booked once it is listed", (c.un.load(), c.book()))
    fake.update(c.sx, lambda st: (st.update(lag_s=0), st["marks"].update(BTC=60000.0)))
    c.check(until(lambda: resting(c)), "  the rest is chased")
    fake.fill(c.sx, K1)
    c.wait()
    c.check(c.legs() == {"long": 8} and c.book() == 4, "  filled once, in the book", (c.legs(), c.book()))
    return c.out, c.ws


def parked():
    c = Chain("parked")
    c.set_target(300)
    c.settle()
    c.check(c.legs() == {"long": 5}, "Blave holds 5", c.legs())
    fake.manual(c.sx, K1, "long", 5, lev=5)
    fake.fault(c.sx, "DELETE", CLOSE, "lost_before")
    c.set_target(180)
    c.round()
    rows = list(c.un.load().values())
    c.check(len(rows) == 1 and rows[0]["client_order_id"].startswith("cwclose.") and rows[0]["book_cap"] == 0.002
            and not rows[0]["manual"] and not c.guard.halted(), "a close with no answer is parked, not HALTed", rows)
    c.settle()
    c.check(len(c.sent(CLOSE)) == 1 and c.book() == 5, "the next rounds do not send it again", c.sent(CLOSE))
    c.set_target(0)
    c.settle()
    c.check([s["body"]["closeNum"] for s in c.sent(CLOSE)] == [2, 3] and c.book() == 2,
            "flat target: only what is not parked goes out", (c.sent(CLOSE), c.book()))
    fake.manual(c.sx, K1, "long", -c.legs()["long"])
    c.off += 30
    c.settle(2)
    c.off += 30
    c.settle(2)
    c.check(c.book() == 0 and not c.un.load(), "the side is gone: booked, released", (c.book(), c.un.load()))

    fake.fault(c.sx, "POST", OPEN, "lost_before")
    c.set_target(180)
    c.settle()
    c.check(len(c.sent(OPEN)) == 2 and c.un.load() and c.book() == 0, "an entry with no answer: parked, not sent again",
            c.sent(OPEN))
    for _ in range(8):
        c.off += 25
        c.round()
    c.settle(2)
    c.check(not c.un.load() and c.legs() == {"long": 3} and c.book() == 3 and len(c.sent(OPEN)) == 3,
            "it never arrived: let go, then entered once", (c.un.load(), c.legs(), c.book(), len(c.sent(OPEN))))
    c.order.JUDGE_NOT_FILLED = c.order.JUDGE_FILLED = True
    for mode, booked in (("lost", True), (["424242"], False)):
        c.set_target(300)
        c.settle()
        have, n = c.book(), len(c.sent(CLOSE))
        fake.fault(c.sx, "DELETE", CLOSE, mode)
        c.set_target(180)
        c.round()
        for _ in range(8):
            c.off += 25
            c.round()
        c.settle(2)
        c.check(have == 5 and c.book() == 3 and c.legs() == {"long": 3} and not c.un.load()
                and len(c.sent(CLOSE)) == n + (1 if booked else 2),
                f"judged by reading, {mode}: the book and the position agree, " + ("sent once" if booked else "sent again after"),
                (have, c.book(), c.legs(), c.un.load(), len(c.sent(CLOSE)) - n))
    # what the user says about a parked close never takes more than was sent
    fake.fault(c.sx, "DELETE", CLOSE, "lost_before")
    c.order.JUDGE_NOT_FILLED = c.order.JUDGE_FILLED = False
    c.set_target(120)
    c.round()
    c.un.resolve(SYM, 0.003, 60000.0)
    c.round()
    c.check(c.book() == 2, "the user answers more than was sent: only the sent 1 is booked", c.book())
    return c.out, c.ws


def counts():
    c = Chain("counts")
    fake.update(c.sx, lambda st: st.update(counts="missing"))
    c.set_target(120)
    c.settle(3)
    c.check(len(c.sent(OPEN)) == 1 and c.legs() == {"long": 2} and c.un.load(), "an entry: sent once, parked",
            (len(c.sent(OPEN)), c.legs(), c.un.load()))
    fake.update(c.sx, lambda st: st.update(counts="as filled"))
    c.settle(2)
    c.check(c.book() == 2 and not c.un.load(), "  booked once the row says", (c.book(), c.un.load()))
    c.set_target(300)
    c.settle()
    fake.manual(c.sx, K1, "long", 10, lev=5)
    fake.update(c.sx, lambda st: st.update(counts=0))
    c.set_target(180)
    c.settle(5)
    c.check([s["body"]["closeNum"] for s in c.sent(CLOSE)] == [2] and c.legs() == {"long": 13},
            "a reduce beside the user's own: sent once, their part kept", (c.sent(CLOSE), c.legs()))
    fake.update(c.sx, lambda st: st.update(counts="as filled"))
    c.settle(2)
    c.check(c.book() == 3 and not c.un.load(), "  booked once the row says", (c.book(), c.un.load()))
    return c.out, c.ws


class Over(Exception):
    pass


def main_loop(c, seconds, each, wait=True):
    """The `while` of manager/reconciler's own __main__, for that long. each() after every look, before the sleep to the next.
    wait False: not for the executions under way (a TWAP sleeps real minutes)."""
    end, nap = time.time() + seconds, c.rec._poll_sleep
    alive = lambda: any(r["thread"].is_alive() for r in list(c.ex._inflight.values()))   # noqa: E731

    def look_over():
        if wait:
            until(lambda: not alive() or resting(c))
        each()
        if wait:
            c.wait(5)
        nap()
        if time.time() >= end:
            raise Over
    src = ast.parse(open(c.rec.__file__, encoding="utf-8").read())
    main_ = next(n for n in src.body if isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'")
    loop = next(n for n in main_.body if isinstance(n, ast.While))
    c.rec._poll_sleep = look_over
    try:
        exec(compile(ast.Module([loop], []), c.rec.__file__, "exec"), vars(c.rec))
    except Over:
        pass
    finally:
        c.rec._poll_sleep = nap


def loop_from_here(c):
    """What the main loop knows after a round that ended now: the next is due by a kick, a changed signal, a wake or the heartbeat."""
    c.rec.last_mtimes, c.rec.last_reconcile_at, c.rec.force_next = c.rec._active_state_mtimes(), time.time(), False


def resting_to_settlement(name):
    """4 more of a chase rest over 2 contracts with a stop and 3 of the user's, 18 s before a settlement. → the chain, the settlement's time."""
    c = with_stop(name, 3, 2)
    c.ex._CHASE_TIMEOUT_S = 10 ** 6   # only the settlement ends it
    c.settle_at(40)
    at, n = time.time() + 40, len(c.sent(OPEN))
    c.rec._entry_wake_at = None
    c.set_target(360, {"type": "chase"})
    c.round()
    loop_from_here(c)
    c.check(until(lambda: resting(c)) and [int(s["body"]["quantity"]) for s in c.sent(OPEN)[n:]] == [4], "4 more rest", c.sent(OPEN)[n:])
    c.off += at - time.time() - 18
    return c, at


def settle_unread(where):
    """The account cannot be read in one round around a settlement, and a stop has to follow what filled right before it. Nothing is left to buy, so
    nothing else asks for a round within five minutes. stops: the stops' pass of the round before it. round: that whole round. after: the round after it."""
    c, at = resting_to_settlement(f"settle-unread-{where}")
    fake.fill(c.sx, K1, 1)
    c.off += 4
    c.wait()
    c.check(c.book() == 3 and stop_sizes(c) == [2], "one more filled, the stop is not there yet", (c.book(), stop_sizes(c)))
    c.set_target(180, {"type": "chase"})   # what is held is what is wanted
    if where == "after":
        c.off += at - 2 - time.time()   # too late for the stop to follow before it
    read, follow, passing, bad, followed = c.acct.get_positions, c.rec._resize_protection, [], [], []

    def get_positions(*a, **k):
        t = time.time() - at
        if not bad and {"stops": passing and t < 0, "round": not passing and t < 0, "after": not passing and t >= 60}[where]:
            bad.append(c.rec._round_at)
        if bad == [c.rec._round_at]:
            raise requests.exceptions.ConnectionError("no answer")
        return read(*a, **k)

    def resize():
        passing.append(1)
        try:
            follow()
        finally:
            passing.clear()

    def each():
        t = time.time() - at
        fake.update(c.sx, lambda st: st.update(settling=0 <= t < 38))
        if not followed and stop_sizes(c) == [3]:
            followed.append(t)
    c.acct.get_positions, c.rec._resize_protection = get_positions, resize
    main_loop(c, at + 130 - time.time(), each)
    c.check(bad, "(the read failed there)")
    c.check(followed and 60 <= followed[0] <= (100 if where == "after" else 75), "the stop follows right after the settlement", followed)
    c.check(c.rec._settle_due is None and c.rec._entry_wake_at is None, "then no more round than usual", (c.rec._settle_due, c.rec._entry_wake_at))
    c.check(c.legs() == {"long": 6} and c.book() == 3 and stop_sizes(c) == [3] and not c.errors() and not c.guard.halted(),
            "3 of Blave's, a stop for them, the user's 3 as they were", (c.legs(), c.book(), stop_sizes(c), c.errors()))
    return c.out, c.ws


def settle_waits(case):
    """1 of 4 filled right before a settlement and the stop has not followed. never: it cannot be set for ten minutes. owed: it is taken off for the
    change and CoinW takes no other for a while. exit, flip: the signal goes flat, or short, while it cannot be set. paused: the user paused.
    refused: the key is rejected from then on."""
    c, at = resting_to_settlement(f"settle-waits-{case}")
    fake.fill(c.sx, K1, 1)
    c.off += 4
    c.wait()
    c.off += at - 2 - time.time()
    c.check(c.book() == 3 and stop_sizes(c) == [2], "one more filled, the stop is not there yet", (c.book(), stop_sizes(c)))
    now, out, rounds, closed, back, n = lambda: time.time() - at, [], [], [], [], len(c.sent())
    send, resize, begin, read, answer = c.order._request, c.order.resize_protective_orders, c.rec._next_round, c.acct.get_positions, fake.answer

    def request(method, path, *a, **k):
        if (method, path) == ("POST", OPEN):
            out.append((round(now()), stop_sizes(c), c.book()))
            sent_in.append(len(rounds))
        return send(method, path, *a, **k)

    def next_round():
        begin()
        rounds.append(now())

    def not_set(*a, **k):
        if now() < {"never": 660, "exit": 10 ** 6, "flip": 80}[case]:
            raise RuntimeError("not set")
        return resize(*a, **k)

    def rejected(*a, **k):
        if now() >= 60:
            raise c.acct.CoinwError("no", code="6000")
        return read(*a, **k)

    def none_taken(st, method, path, q, acct):
        if (method, path) == ("POST", "/v1/perpum/addTpsl") and now() < 110:
            return {"code": 29001, "msg": "x"}
        return answer(st, method, path, q, acct)

    def each():
        t = now()
        fake.update(c.sx, lambda st: st.update(settling=0 <= t < 38))
        if case in ("exit", "flip") and rounds[-1] >= 60 and not turned:
            turned.append(t)
            c.check(not out and c.legs() == {"long": 6}, "(the entry waits)", (out, c.legs()))
            c.set_target(0 if case == "exit" else -180, {"type": "chase"})
        if out or turned:
            fake.fill(c.sx, K1)
        if not closed and c.legs().get("long") == 3:
            closed.append(t)
        if not back and stop_sizes(c) == [3]:
            back.append(len(rounds))   # as many rounds had begun when it was there
    turned, sent_in = [], []
    c.order._request, c.rec._next_round = request, next_round
    if case in ("never", "exit", "flip"):
        c.order.resize_protective_orders = not_set
    if case == "owed":
        fake.answer = none_taken
        fake.update(c.sx, lambda st: st.update(no_update=True))
    if case == "refused":
        c.acct.get_positions = rejected
    if case == "paused":
        c.guard.trip_halt("t", "web")
    main_loop(c, at + {"never": 800, "owed": 180, "exit": 160, "flip": 160}.get(case, 200) - time.time(), each)
    late = [t for t in rounds if t >= 60]
    if case == "never":
        c.check(out and 360 <= out[0][0] <= 390 and len([t for t in late if t < 360]) <= 17, "the entry goes after five minutes all the same", (out, late))
    if case == "owed":
        first = next((i + 1 for i, t in enumerate(rounds) if t >= 110), None)
        c.check(back and back[0] == first and out and out[0][0] <= 145 and out[0][1:] == ([3], 3), "the first round after CoinW takes one puts it back, then the entry goes",
                (out, back, rounds))
        c.check(sent_in and back and sent_in[0] == back[0] + 1 and rounds[back[0]] - rounds[back[0] - 1] <= 12, "  in the round of the next look, seconds later", (sent_in, back, rounds))
    if case in ("exit", "flip"):
        c.check(closed and closed[0] - turned[0] <= 15, "the close goes at once", (turned, closed))
    if case == "exit":
        c.check(c.legs() == {"long": 3} and c.book() == 0 and not stop_sizes(c) and not c.errors(), "only the user's 3 are left", (c.legs(), c.book(), stop_sizes(c), c.errors()))
        return c.out, c.ws
    if case == "flip":
        c.check(c.legs() == {"long": 3, "short": 3} and c.book() == -3 and not c.errors() and not c.guard.halted(), "short after it, the user's 3 as they were",
                (c.legs(), c.book(), c.errors(), out))
        return c.out, c.ws
    if case in ("paused", "refused"):
        c.check(len(late) <= 1 + (case == "refused") and len(c.sent()) == n and c.rec._settle_due is None and c.guard.halted(), "nothing is sent, nothing is tried again (the HALT itself starts a round)",
                (late, c.sent()[n:], c.rec._settle_due))
        c.acct.get_positions = read
        c.guard.clear_halt("test")
        main_loop(c, 60, each)
        c.check(out and all(size == [have] for _, size, have in out), "started again: the stop first, then the entry", out)
    c.check(c.legs() == {"long": 9} and c.book() == 6 and stop_sizes(c) == [6] and not c.errors() and not c.guard.halted(),
            "in the end 6 of Blave's, a stop for them, the user's 3 as they were", (c.legs(), c.book(), stop_sizes(c), c.errors()))
    return c.out, c.ws


def chase_settles(case):
    """A chase whose order still rests 15 s before a funding settlement, over 2 contracts with a stop and 3 of the user's. rests: nothing filled.
    part: 1 of 4 had; part_late: and no round came in time for the stop to follow. inside: its cancel never arrives and it fills in the settlement;
    inside_part: 2 of 4 do. inside_late: they do, and it is off only a minute after it.
    unread: it is off, and what it filled is not said. moved: the price moves right before, and that cancel never arrives."""
    c, at = resting_to_settlement(f"chase-settles-{case}")
    n, sent, out, real = len(c.sent(OPEN)) - 1, [], [], c.order._request

    def request(method, path, *a, **k):
        if method != "GET":
            sent.append((round(time.time() - at, 1), method, path))
        if (method, path) == ("POST", OPEN):
            out.append((stop_sizes(c), c.book()))
        if case == "moved" and method == "DELETE":
            c.off += max(0, at - 14 - time.time())
        return real(method, path, *a, **k)
    c.order._request = request
    filled = [time.time() - at] if case.startswith("part") else []
    if filled:
        fake.fill(c.sx, K1, 1)
    if case.startswith("inside") or case == "moved":
        for _ in range(9):
            fake.fault(c.sx, "DELETE", OPEN, "lost_before")
    if case == "unread":
        fake.update(c.sx, lambda st: (st.update(cancelled_gone=False), st["blank"].update(cancel=["tradePiece", None])))
    if case == "moved":
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60010.0))
    else:
        c.off += 4
    c.wait()
    first = next((s for s, m, p in sent if (m, p) == ("DELETE", OPEN)), None)
    c.check(first is not None and (-18 if case == "moved" else -15) <= first < -5, "taken off before the settlement", sent)
    want = 3 if filled else 2
    c.check(c.book() == want and len(c.un.load()) == (case.startswith("inside") or case in ("unread", "moved")) and not c.guard.halted(),
            "what is known to have filled is in the book, what is not is parked", (c.book(), c.un.load()))
    if case == "moved":
        fake.update(c.sx, lambda st: (st.update(faults=[]), st["marks"].update(BTC=60000.0)))
    if case == "part_late":
        c.off += at - 2 - time.time()
    followed, still = [], []

    def each():
        t = time.time() - at
        fake.update(c.sx, lambda st: st.update(settling=0 <= t < 38))
        if case == "moved" and 0 <= t < 60:
            still.extend(resting(c))
        if case.startswith("inside") and t >= 10 and not filled:
            filled.append(t)
            fake.fill(c.sx, K1, *([] if case == "inside" else [2]))
        if case.startswith("inside") and filled:
            fake.update(c.sx, lambda st: st.update(faults=[["DELETE", OPEN, "lost_before"]] * 9 if case == "inside_late" and t <= 70 else []))
        if case == "unread" and t > 70:
            fake.update(c.sx, lambda st: st["blank"].update(cancel=["tradePiece", 0]))
        if t > 60 and len(out) > 0:
            fake.fill(c.sx, K1)
        if filled and not followed and stop_sizes(c) == [c.legs()["long"] - 3]:
            followed.append(t)
    main_loop(c, at + 75 - time.time(), each)
    c.check(not [x for x in sent if (-15 if x[1:] == ("POST", OPEN) else -3) < x[0] < 60 and x[1:] != ("DELETE", OPEN)],
            "no entry goes out from 15 s before to 60 s after, no change of a stop from 3 s before", sent)
    c.check(not still, "the order is off before the settlement all the same", still)
    main_loop(c, 60 if case in ("unread", "inside_late") else 20, each)
    if filled:
        c.check(followed and followed[0] - filled[0] <= {"part_late": 95, "inside_late": 100}.get(case, 85), "the stop has what filled last soon after it is known",
                (filled, followed, sent))
    c.check(all(size == [have] for size, have in out), "what is left of the entry goes out after the stop has what filled", out)
    c.check(c.legs() == {"long": 9} and c.book() == 6 and stop_sizes(c) == [6] and not resting(c) and not c.un.load(),
            "in the end 6 of Blave's, a stop for them, the user's 3 as they were", (c.legs(), c.book(), stop_sizes(c), resting(c), c.un.load()))
    c.check([int(s["body"]["quantity"]) for s in c.sent(OPEN)[n:]] == {"part": [4, 3], "part_late": [4, 3], "inside": [4], "inside_part": [4, 2], "inside_late": [4, 2]}.get(case, [4, 4]),
            "sent again only once it was known, and only what was left", c.sent(OPEN)[n:])
    c.check(not c.errors() and not c.guard.halted(), "no order error, no HALT", c.errors())
    return c.out, c.ws


def chase_blank():
    """The price moves, the resting entry is cancelled, and its row has a count that is blank."""
    c = Chain("chase-blank")
    fake.update(c.sx, lambda st: st.update(cancelled_gone=False))
    c.ex._CHASE_TIMEOUT_S = 10 ** 6
    c.set_target(250, {"type": "chase"})
    c.round()
    c.check(until(lambda: resting(c)), "the entry rests")
    fake.update(c.sx, lambda st: (st["blank"].update(cancel=["tradePiece", None]), st["marks"].update(BTC=60010.0)))
    c.wait()
    for _ in range(3):
        c.off += 130
        c.settle(1)
    c.check(len(c.sent(OPEN)) == 1 and len(c.un.load()) == 1 and c.book() == 0 and not c.guard.halted(),
            "sent once, parked, minutes later too, not HALTed", (len(c.sent(OPEN)), c.un.load(), c.book()))
    fake.update(c.sx, lambda st: st["blank"].update(cancel=["tradePiece", 0]))
    c.round()
    c.check(not c.un.load() and until(lambda: resting(c)) and len(c.sent(OPEN)) == 2, "its row says 0: let go, and sent again",
            (c.un.load(), len(c.sent(OPEN))))
    fake.fill(c.sx, K1)
    c.wait()
    c.check(c.legs() == {"long": 4} and c.book() == 4, "  filled once, in the book", (c.legs(), c.book()))
    return c.out, c.ws


def chase_unsaid():
    """… and its row has no count, as CoinW documents that list, on the 45 s every chase has: what is left goes to market
    once the position and the filled list bear out that nothing filled; not known in 25 s, it is parked."""
    c = Chain("chase-unsaid")
    c.ex._CHASE_TIMEOUT_S = 45.0

    def unknown_rows():
        try:
            return [e for e in json.load(open("manager/order_errors.json")) if e.get("kind") == "order_unconfirmed"]
        except FileNotFoundError:
            return []

    def sent_as():
        return [s["body"]["positionType"] for s in c.sent(OPEN)]
    for case, skew in (("the price moved", 0), ("45 s are over", 0), ("the price moved, this computer 10 s slow", 10)):
        fake.SKEW_S[0] = skew
        n, notes, book = len(c.sent(OPEN)), len(c.notes), c.book()
        c.set_target((book + 4) * 60 + 10, {"type": "chase"})
        c.round()
        c.check(until(lambda: resting(c)), f"{case}: the entry rests")
        at = time.time()
        if case.startswith("the price moved"):
            fake.update(c.sx, lambda st: st["marks"].update(BTC=60010.0))
        else:
            c.off += 46
        c.wait()
        took = time.time() - at
        c.check(sent_as()[n:] == ["PostOnly", "execute"] and c.legs() == {"long": book + 4} and c.book() == book + 4,
                "  cancelled, nothing filled: the rest went to market, the book and the account agree",
                (sent_as()[n:], c.legs(), c.book()))
        c.check(not c.un.load() and not unknown_rows() and not c.errors() and not c.guard.halted()
                and not c.notes[notes:], "  no order of unknown outcome, nothing told",
                (c.un.load(), unknown_rows(), c.errors(), c.notes[notes:]))
        c.check(c.order.TWO_READS_S <= took <= 46 + c.order.FILL_READ_S + 10, "  within the time a close waits for it", took)
        n = len(c.sent(OPEN))
        c.settle(2)
        c.check(len(c.sent(OPEN)) == n, "  the next rounds send nothing more", sent_as()[n:])
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
    n, book = len(c.sent(OPEN)), c.book()
    fake.SKEW_S[0] = -30   # this computer is fast: the cancel already looks half a minute old
    c.set_target((book + 4) * 60 + 10, {"type": "chase"})
    c.round()
    c.check(until(lambda: resting(c)), "one contract fills right before the cancel, the list is behind: the entry rests")
    real = c.order.cancel_order

    def cancel(*a, **kw):
        fake.update(c.sx, lambda st: st.update(lag_s=90))
        fake.fill(c.sx, K1, 1)
        c.order.cancel_order = real
        return real(*a, **kw)
    c.order.cancel_order = cancel
    fake.update(c.sx, lambda st: st["marks"].update(BTC=60010.0))
    c.wait()
    c.order._sent.clear()   # the process was restarted meanwhile
    c.round()
    c.check(sent_as()[n:] == ["PostOnly"] and len(c.un.load()) == 1 and c.book() == book and not c.guard.halted(),
            "  not known in time: parked, nothing more sent", (sent_as()[n:], c.un.load(), c.book()))
    fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
    c.off += 90
    c.round()
    c.check(not c.un.load() and c.book() == book + 1, "  booked once it is listed", (c.un.load(), c.book()))
    fake.update(c.sx, lambda st: st.update(lag_s=0))
    c.check(until(lambda: resting(c)), "  the rest is chased")
    fake.fill(c.sx, K1)
    c.wait()
    c.check(c.legs() == {"long": book + 4} and c.book() == book + 4, "  filled once, in the book", (c.legs(), c.book()))
    fake.SKEW_S[0] = 0.0
    return c.out, c.ws


def gone_entry(case, listed=False):
    """A chased entry of 4 beside the user's 5, taken off when the price moves, and then in no list of CoinW's. none: nothing had
    filled. restart: … and Blave starts again before that is known. buys, sells, leaves: the user opens 1, closes 1, closes all 5
    meanwhile. filled: 1 of it had filled, no list says so; filled_sells, filled_buys: … and the user closes or opens 1.
    lost: the cancel arrives, its answer does not. unsent: the cancel does not arrive. crossing: CoinW drops the post-only on arrival.
    soon_buys: the user's 1 comes within 3 s of the send, too close to say which was first. listed: it is in orders/deals as cancelAll."""
    if not listed:
        os.environ["COINW_GONE"] = "1"
    c = Chain(f"gone-entry-{case}")
    fake.manual(c.sx, K1, "long", 5, lev=5)
    c.off += 10
    c.set_target(250, {"type": "chase"})
    filled, theirs = int(case.startswith("filled")), {"buys": 6, "sells": 4, "leaves": 0}.get(case.split("_")[-1], 5)
    real = c.order.cancel_order

    def hide(st):
        for o in st["accounts"][K1]["orders"]:
            o["hidden"] = bool(o["thirdOrderId"])

    def cancel(*a, **kw):
        c.order.cancel_order = real
        if filled:
            fake.fill(c.sx, K1, 1)
            fake.update(c.sx, hide)
        if case in ("lost", "unsent"):
            for _ in range(2):   # as often as the chase asks
                fake.fault(c.sx, "DELETE", OPEN, "lost" if case == "lost" else "lost_before")
        got = real(*a, **kw)
        if theirs != 5:
            c.off += 0 if case == "soon_buys" else 5
            fake.manual(c.sx, K1, "long", theirs - 5, lev=5)
        return got
    c.order.cancel_order = cancel
    if case == "crossing":
        place = c.order._request

        def request(method, path, env, params=None, **kw):
            if (method, path) == ("POST", OPEN) and params["positionType"] == "PostOnly":
                fake.update(c.sx, lambda st: st["marks"].update(BTC=59990.0))
            return place(method, path, env, params, **kw)
        c.order._request = request
    if case == "restart":
        c.order.FILL_READ_S = 3
    c.round()
    at = time.time()
    if case != "crossing":
        c.check(until(lambda: resting(c)), "the entry rests")
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60010.0))
    c.wait()
    if case == "crossing":
        c.order._request = place
    if case == "restart":
        c.order._sent.clear()
    sent = lambda: [s["body"]["positionType"] for s in c.sent(OPEN)]   # noqa: E731
    direct = case in ("none", "buys", "sells") or listed and case in ("lost", "crossing")
    c.check((sent()[:1] == ["PostOnly"]) and bool(c.un.load()) != direct and len(sent()) == 1 + direct,
            "the rest goes to market in the same chase" if direct else "parked, nothing more sent", (sent(), c.un.load()))
    waited = 0
    while c.un.load() and time.time() - at < (3 * 86400 if filled else 1200):
        c.off += 6 * 3600 if filled and time.time() - at > 1200 else 20
        c.round()
        waited = time.time() - at
    if case == "soon_buys":
        c.check(len(sent()) == 1 and len(c.un.load()) == 1 and c.book() == 0 and c.legs() == {"long": 6}, "not known: nothing sent again", (sent(), c.un.load()))
        c.un.resolve(SYM, 0.0, 0.0)   # the user says it did not fill
        c.round()
        c.check(not c.un.load() and until(lambda: resting(c)), "  the user's answer lets it go", (c.un.load(), sent()))
    elif filled:
        c.check(len(sent()) == 1 and len(c.un.load()) == 1 and c.book() == 0 and c.legs() == {"long": theirs + 1},
                "three days on: nothing sent again, not called unfilled, the user's not taken for Blave's", (sent(), c.un.load(), c.book(), c.legs()))
        fake.update(c.sx, lambda st: [o.pop("hidden", None) for o in st["accounts"][K1]["orders"]])
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
        c.round()
        c.check(not c.un.load() and c.book() == 1, "  booked once it is listed", (c.un.load(), c.book()))
        c.check(until(lambda: resting(c)) and resting(c)[0]["totalPiece"] == 3, "  the rest is chased", resting(c))
    else:
        slow = not direct and case in ("lost", "crossing", "leaves")
        c.check(not c.un.load() and (direct or (120 if slow else 20) <= waited <= 330), "let go" + (", not sooner than two minutes" if slow else ""), waited)
        direct or c.check(until(lambda: resting(c)) or c.book() == 4, "  and entered again", (sent(), c.book()))
    fake.fill(c.sx, K1)
    c.wait()
    c.check(c.legs() == {"long": theirs + 4} and c.book() == 4 and not c.guard.halted() and not c.un.load(),
            "Blave holds its 4 once, the user what is theirs", (c.legs(), c.book(), c.un.load()))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == ({"long": theirs} if theirs else {}) and c.book() == 0, "  and closes only its own", (c.legs(), c.book()))
    return c.out, c.ws


def gone_listed(fn):
    """The scenario with CoinW listing no cancelled entry that filled nothing."""
    os.environ["COINW_GONE"] = "1"
    return fn()


GONE = ("none", "restart", "buys", "sells", "leaves", "filled", "filled_sells", "filled_buys", "lost", "unsent", "crossing", "soon_buys")


def behind():
    c = Chain("behind")
    c.ex._CHASE_TIMEOUT_S = 10 ** 6
    c.set_target(300, {"type": "chase"})
    c.round()
    c.check(until(lambda: resting(c)), "the entry rests")
    real, hit = c.order.cancel_order, []

    def cancel(*a, **kw):
        if not hit:
            hit.append(1)
            fake.update(c.sx, lambda st: st.update(lag_s=5))
            fake.fill(c.sx, K1, 3)
        return real(*a, **kw)
    c.order.cancel_order = cancel
    fake.update(c.sx, lambda st: st["marks"].update(BTC=60010.0))
    c.check(until(lambda: hit), "filled in part right before its cancel")
    c.wait()
    fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
    for _ in range(3):
        c.off += 10
        c.settle(1)
        fake.fill(c.sx, K1)
    c.settle(2)
    c.check(c.legs() == {"long": c.book()} == {"long": 5} and not c.un.load(), "the account and the book agree on the target",
            (c.legs(), c.book(), c.un.load(), [s["body"]["quantity"] for s in c.sent(OPEN)]))
    return c.out, c.ws


def settle():
    c = Chain("settle")
    c.set_target(120)
    c.settle()
    c.settle_at(2)
    n = len(c.sent())
    c.rec._entry_wake_at = None
    c.set_target(-120)
    c.round()
    c.check(len(c.sent()) == n and c.legs() == {"long": 2}, "a flip in the window: nothing is sent", c.sent()[n:])
    wake = c.rec._entry_wake_at
    c.check(wake and abs(wake - time.time() - 63) < 3, "the main loop is woken a second after it", wake and wake - time.time())
    c.check(not c.errors() and not c.guard.halted(), "no order error, no HALT", c.errors())
    # the close was held a moment before the window ended: the entry of the same flip must not go alone
    keep = c.ex.settle_hold_until
    answers = iter([time.time() + 0.0])
    c.ex.settle_hold_until = lambda *a: next(answers, None)
    c.round()
    c.check(len(c.sent()) == n, "the close held, the window over right after: the entry waits too", c.sent()[n:])
    c.ex.settle_hold_until = keep
    c.off += 70
    c.settle()
    c.check(c.legs() == {"short": 2} and c.book() == -2, "after it: closed, then opened", (c.legs(), c.book()))

    c.settle_at(4 * 3600)
    c.set_target(-1200, {"type": "twap", "duration_min": 60})
    stop = threading.Event()
    c.ex._inflight[SYM] = {"stop": stop, "thread": threading.current_thread(), "sign": -1, "reduce_only": False,
                           "deadline": time.time() + 9999, "style": "twap:60m", "overdue": False}
    c.settle_at(2)
    c.set_target(120, {"type": "market"})
    c.round()
    c.check(stop.is_set(), "an entry running the other way is stopped, though the flip itself waits")
    c.ex._inflight.clear()
    return c.out, c.ws


def settle_run():
    c = Chain("settle-run")
    c.set_target(120)
    c.settle()
    n = len(c.sent())
    tick = time.sleep

    def during(act):
        """act() on the third second of the wait."""
        seen = []

        def sleep(s):
            tick(s)
            seen.append(1)
            if len(seen) == 3:
                act()
        time.sleep = sleep

    def slice_(why, stop, reduce_only=False, sign=1):
        try:
            c.ex._place_or_park(SYM, 60.0 * sign, None, reduce_only, "coinw", None, stop, why)
        except RuntimeError as e:
            return e
        return None

    restart = c.guard.RESTART_STOP_PATH
    acts = {
        "stop": (lambda s: s.set(), lambda: None, None),
        "halt": (lambda s: c.guard.trip_halt("t", "test"), lambda: c.guard.clear_halt("test"), "halt"),
        "restart": (lambda s: open(restart, "w").write("{}"), lambda: __import__("os").remove(restart), "restart"),
    }
    for name, (act, undo, want) in acts.items():
        for reduce_only in (False, True):
            c.settle_at(1)
            why, stop, t0 = {}, threading.Event(), time.time()
            during(lambda: act(stop))   # noqa: B023
            e = slice_(why, stop, reduce_only, -1 if reduce_only else 1)
            time.sleep = tick
            undo()
            c.check(isinstance(e, c.ex._Stopped) and time.time() - t0 < 10 and why.get("stop") == want and stop.is_set() and len(c.sent()) == n,
                    f"{name} during the wait, {'close' if reduce_only else 'entry'}: not sent", (e, why, c.sent()[n:]))
    keep, left = c.ex.settle_hold_until, [1, 1]
    c.ex.settle_hold_until = lambda *a: left.pop() if left else c.guard.trip_halt("t", "test")
    e = slice_({}, threading.Event())
    c.ex.settle_hold_until = keep
    c.guard.clear_halt("test")
    c.check(isinstance(e, c.ex._Stopped) and len(c.sent()) == n, "paused in the wait's last second: not sent", e)
    c.settle_at(1)
    t0 = time.time()
    c.check(slice_({}, threading.Event()) is None and time.time() - t0 > 55 and len(c.sent()) == n + 1,
            "nothing happened: it goes out once the window is over", time.time() - t0)
    # a flip while the last market shot of a TWAP waits: its own stop is already set there
    c.settle_at(1)
    stop = threading.Event()
    stop.set()
    c.ex._inflight[SYM] = {"stop": stop, "thread": threading.current_thread(), "sign": 1, "reduce_only": False,
                           "deadline": time.time() + 9999, "style": "twap:5m", "overdue": False}
    during(lambda: c.ex.stop_opposite_entry(SYM, -60))
    e = slice_({"stop": "below_min"}, stop)
    time.sleep = tick
    c.ex._inflight.clear()
    c.check(isinstance(e, c.ex._Stopped) and len(c.sent()) == n + 1, "a flip during that shot's wait: not sent", e)

    # a whole chase: nothing of it waits in there. Resting as the window begins, it is taken off; begun right after the round's own look, it posts nothing
    c.settle_at(4 * 3600)
    c.set_target(0, {"type": "market"})
    c.settle()
    fake.manual(c.sx, K1, "long", -1)   # the slice above was sent past the book
    c.ex._CHASE_TIMEOUT_S = 10 ** 6
    keep = c.ex.settle_hold_until
    for case, first in (("resting as the window begins", 4 * 3600), ("begun in the window", 1)):
        n, errs = len(c.sent(OPEN)), len(c.errors())
        c.set_target(180, {"type": "chase"})
        c.settle_at(first)
        c.ex.settle_hold_until = lambda *a, **k: None if threading.current_thread() is threading.main_thread() else keep(*a, **k)
        c.round()
        c.ex.settle_hold_until = keep
        if first > 1:
            c.check(until(lambda: resting(c)), "a chase rests")
            c.settle_at(1)
        t0 = time.time()
        c.wait()
        c.check(c.legs() == {} and not resting(c) and len(c.sent(OPEN)) == n + (first > 1) and len(c.errors()) == errs and not c.un.load() and time.time() - t0 < 40,
                f"a chase {case}: over before it, nothing filled, nothing resting, nothing at market, no order error",
                (c.legs(), resting(c), c.sent(OPEN)[n:], c.errors()[errs:], c.un.load(), time.time() - t0))
    return c.out, c.ws


def stops():
    c = Chain("stops")
    fake.manual(c.sx, K1, "long", 10, lev=5)
    c.set_target(600)
    c.settle()
    c.check(c.legs() == {"long": 20} and c.book() == 10, "Blave 10, the user 10", (c.legs(), c.book()))
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    size = lambda: [s["closePiece"] for s in fake.stops(c.sx, K1)]   # noqa: E731
    c.check(size() == [10], "the stop is Blave's 10", size())

    def rounds(n=1):
        for _ in range(n):
            c.settle(2)
            c.vw.resize_protection()
    c.set_target(300)
    rounds()
    c.check(size() == [5] and c.legs() == {"long": 15}, "Blave down to 5: 5", (size(), c.legs()))
    c.set_target(180)
    fake.manual(c.sx, K1, "long", 2, lev=5)
    rounds()
    c.check(size() == [3] and c.legs() == {"long": 15}, "Blave −2, the user +2, the leg unchanged: 3", (size(), c.legs()))
    c.off += 60
    rounds(2)
    c.off += 60
    rounds()
    c.check(size() == [3], "a minute later, the book still holding 3: still there", size())
    c.set_target(300)
    c.settle(2)
    c.ex._write_inflight_marker(SYM, "twap:5m", 60)
    c.vw.resize_protection()
    c.check(size() == [3], "an execution under way: left alone")
    c.ex._remove_inflight_marker(SYM)
    rounds()
    c.check(size() == [5], "then brought to the book", size())
    keep = c.pf.ledger_book
    c.pf.ledger_book = lambda *a: (_ for _ in ()).throw(OSError("unreadable"))
    before = fake.stops(c.sx, K1)
    c.vw.resize_protection()
    c.pf.ledger_book = keep
    c.check(fake.stops(c.sx, K1) == before, "the book cannot be read: left alone")
    mine = fake.manual_stop(c.sx, K1, fake.read(c.sx)["accounts"][K1]["legs"][0]["id"], 4, sl=45000)
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=48000, qty=0.002)   # a strategy's own (not in the book)
    c.set_target(0)
    c.settle(2)
    c.check(c.book() == 0 and c.legs()["long"] > 0 and sorted(size()) == [2, 4], "the book's stop is off before the close leaves; the user's and the fixed one stay",
            (c.book(), size()))
    c.guard.trip_halt("t", "test")
    c.round()
    c.off += 30
    c.round()
    c.check(sorted(size()) == [2, 4], "  and still there under HALT",
            (size(), mine))
    c.guard.clear_halt("test")
    return c.out, c.ws


def fire(c):
    fake.update(c.sx, lambda st: st["marks"].update(BTC=49000.0))
    fake.fire(c.sx, K1)
    fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))


def with_stop(name, user, blave=10):
    c = Chain(name)
    if user:
        fake.manual(c.sx, K1, "long", user, lev=5)
    c.set_target(blave * 60)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    c.check(c.legs() == {"long": user + blave} and c.book() == blave, f"Blave {blave}, the user {user}", (c.legs(), c.book()))
    return c


def stop_sizes(c):
    return [s["closePiece"] for s in fake.stops(c.sx, K1)]


def fired():
    c = with_stop("fired", 10)
    fire(c)
    n = len(c.sent())
    for _ in range(3):
        c.off += 300
        c.settle(2)
        c.vw.resize_protection()
    c.check(c.legs() == {"long": 10} and len(c.sent()) == n and not stop_sizes(c),
            "the stop took Blave's 10: nothing bought back, no stop put over the user's", (c.legs(), c.sent()[n:], stop_sizes(c)))
    c.set_target(900)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    c.check(c.legs() == {"long": 15} and stop_sizes(c) == [5], "the strategy adds 5: bought, and its stop is 5",
            (c.legs(), stop_sizes(c)))
    c.set_target(0)
    c.settle()
    c.check(c.legs() == {"long": 10} and c.book() == 0 and [s["body"]["closeNum"] for s in c.sent(CLOSE)] == [5],
            "the exit closes those 5, the user's 10 are kept, the book flat", (c.legs(), c.book(), c.sent(CLOSE)))
    c.off += 60
    c.settle(2)
    c.set_target(300)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    c.check(c.book() == 5 and stop_sizes(c) == [5], "entered again: the old one does not count against it", (c.book(), stop_sizes(c)))
    c.set_target(0)
    c.settle()
    c.check(c.legs() == {"long": 10} and c.book() == 0, "  and its exit closes all of it", (c.legs(), c.book()))
    fake.manual(c.sx, K1, "long", -6)
    c.set_target(600)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    fire(c)
    c.set_target(0)
    c.settle()
    c.check(c.legs() == {"long": 4} and c.book() == 0, "right before the exit, the user holding 4: kept", (c.legs(), c.book()))
    return c.out, c.ws


def fired_all():
    c = with_stop("fired-all", 10)
    fire(c)
    c.set_target(720)
    c.settle()
    c.check(c.legs() == {"long": 12} and c.book() == 12, "2 more bought after it", (c.legs(), c.book()))
    from manager import flatten as fl
    import os
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    got = fl.flatten()
    c.check(got is True and c.legs() == {"long": 10} and c.book() == 0, "close all: the 2, not the user's 10",
            (got, c.legs(), c.book()))
    return c.out, c.ws


def released(c):
    """What the pages are told of the last parked stop: (released, filled, stop_fired, still_open)."""
    rows = [r for r in json.load(open("manager/order_errors.json")) if r.get("kind") == "order_unconfirmed" and "cwstop." in str(r.get("park_id"))]
    return tuple(rows[-1].get(k) for k in ("released", "filled", "stop_fired", "still_open")) if rows else None


ASK = ("stop_case", "stop_kind", "side", "qty", "held")


def asks(c):
    """What every row about a parked stop says the question is: the first, the repeats, close all's."""
    return [tuple(e.get(k) for k in ASK) for e in unconfirmed(c) if "cwstop." in str(e.get("park_id"))]


def asked(c):
    """The question in full, as this machine puts it when the platform cannot (notes: it can here, so it is not sent twice)."""
    r = [e for e in unconfirmed(c) if "cwstop." in str(e.get("park_id"))][-1]
    _, text, kw = c.pf._unconfirmed_words(r["symbol"], r["exchange"], r, r.get("strategies"))
    return text.format(**kw)


def stop_rows():
    return {r["park_id"] for r in json.load(open("manager/order_errors.json")) if "cwstop." in str(r.get("park_id"))}


def judged_fired_not():
    """The user took Blave's stop off, CoinW's lists say that nothing closed: asked once at the exit, which goes
    without an answer."""
    c = with_stop("judged-fired-not", 10, 5)
    fake.update(c.sx, lambda st: st["accounts"][K1]["stops"][-1].update(triggerStatus=2))
    c.set_target(0)
    c.settle(3)
    quiet(c, 200)
    c.check(c.legs() == {"long": 10} and c.book() == 0 and not c.un.load() and len(asks(c)) == 1, "Blave's 5 are closed, the user's 10 stay", (c.legs(), c.book(), asks(c)))
    return c.out, c.ws


def fired_not():
    c = unjudged(with_stop("fired-not", 10, 5))
    fake.update(c.sx, lambda st: st["accounts"][K1]["stops"][-1].update(triggerStatus=2))
    c.set_target(0)
    c.settle(3)
    rows = list(c.un.load().values())
    c.check(not c.sent(CLOSE) and len(rows) == 1 and rows[0]["client_order_id"].startswith("cwstop.") and c.book() == 5
            and not c.guard.halted(), "the user took it off and Blave cannot tell: parked, nothing closed", (c.sent(CLOSE), rows, c.book()))
    c.check(asks(c) == [("gone", "sl", "long", "0.005 BTC", "0.005 BTC")] and "那張 0.005 BTC 的停損不見了" in asked(c) and "下單結果不明" not in asked(c) and not c.notes,
            "  the user is asked what the stop closed, not about an order, by the platform alone", (asks(c), asked(c), c.notes))
    c.off += 4000
    c.round()
    c.check(asks(c) == [("gone", "sl", "long", "0.005 BTC", "0.005 BTC")] * 2 and unconfirmed(c)[-1].get("stuck") is True, "  asked again after an hour: the same",
            unconfirmed(c))
    c.un.resolve(SYM, 0)
    c.check(all(e.get("released") is True and "paused" not in e and e.get("stop_case") == "gone" for e in unconfirmed(c)), "  answered: the rows still say what it was",
            unconfirmed(c))
    c.settle(3)
    c.check(c.legs() == {"long": 10} and c.book() == 0 and not c.un.load(), "the user says it did not fire: Blave's 5 are closed",
            (c.legs(), c.book(), c.un.load()))
    c.check(released(c) == (True, False, None, None), "  the line says it did not fill", released(c))
    c.set_target(300)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    fire(c)
    fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))
    from manager import flatten as fl
    import os
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    n = len(c.sent(CLOSE))
    got = fl.flatten()
    rows = list(c.un.load().values())
    c.check(got is not True and len(c.sent(CLOSE)) == n and len(rows) == 1 and c.book() == 5 and c.legs() == {"long": 10},
            "close all on one that fired and is on no list: not closed, not reported done", (got, c.sent(CLOSE)[n:], rows, c.book()))
    c.check(asks(c)[-1] == ("gone", "sl", "long", "0.005 BTC", "0.005 BTC") and unconfirmed(c)[-1].get("close_all") is True, "  its row says which stop",
            unconfirmed(c))
    c.guard.clear_halt("test")
    c.set_target(0)
    c.round()
    c.un.resolve(SYM, 0.005, 50000.0)
    c.settle(3)
    c.check(c.legs() == {"long": 10} and c.book() == 0 and len(c.sent(CLOSE)) == n, "the user says it did: booked, nothing sold",
            (c.legs(), c.book(), c.sent(CLOSE)[n:]))
    c.off += 60
    c.set_target(600)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    fire(c)
    fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))
    c.set_target(300)
    c.settle(2)
    c.un.resolve(SYM, 0.010, 50000.0)
    c.check(released(c) == (True, False, True, None), "the user says it fired: said to have fired, not to be in the book", released(c))
    n = len(c.sent())
    for _ in range(3):
        c.off += 300
        c.settle(2)
    c.check(len(c.sent()) == n and c.legs() == {"long": 10}, "half of it due, the user says all 10 fired: nothing bought back",
            (c.sent()[n:], c.legs(), c.book()))
    c.set_target(0)
    c.settle(3)
    c.check(len(c.sent()) == n and c.legs() == {"long": 10} and c.book() == 0, "  the exit after it sends nothing, the book flat",
            (c.sent()[n:], c.legs(), c.book()))
    c.off += 60
    c.set_target(300)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    c.order.JUDGE_NOT_FILLED = True
    fake.update(c.sx, lambda st: st["accounts"][K1]["stops"][-1].update(triggerStatus=2))
    c.settle(1)
    c.vw.resize_protection()
    c.off += 130
    c.vw.resize_protection()
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 10} and c.book() == 0 and not c.un.load(), "judged by reading: known before the exit, two minutes after it went, which goes",
            (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def taken_off(name, user=0, refuse=True, blave=10):
    """Blave 10 with a stop; CoinW takes a stop bigger than the position off, and refuses new ones while c.refuse."""
    c = with_stop(name, user, blave)
    c.refuse, c.unread, c.told, real = refuse, False, [], fake.answer

    def answer(st, method, path, q, acct):
        if c.refuse and (method, path) == ("POST", "/v1/perpum/addTpsl"):
            return {"code": 9610, "msg": "refused"}
        if c.unread and (method, path) == ("GET", "/v1/perpum/TPSL"):
            return {"code": 500, "msg": "busy"}
        return real(st, method, path, q, acct)
    fake.answer = answer
    fake.update(c.sx, lambda st: st.update(drop_big_stops=True))
    c.left, c.typed = [], []

    def alert(vid, sym, side, reason, change, err=None, **k):
        if reason == "left_to_user":
            c.typed.append((k["stop"]["qty"], k["stop"]["contracts"]))
            return c.left.append((change, *(k["stop"][x] for x in ("price", "stop_qty", "qty")), k.get("unsure")))
        c.told.append((reason, *(x for x in ("paused", "unsure") if k.get(x))))
    c.real_alert, c.vw._protect_alert = c.vw._protect_alert, alert
    return c


def pass_(c):
    """One round as manager/reconciler runs it."""
    c.vw.ROUND_AT = time.time()
    c.round()
    c.wait()
    c.vw.resize_protection()
    c.off += 1


def gone():
    c = taken_off("gone")
    c.set_target(300)
    pass_(c)
    c.check(c.legs() == {"long": 5} and not stop_sizes(c) and not c.told, "taken off by the close of this round: not told yet",
            (c.legs(), stop_sizes(c), c.told))
    c.vw.tell_missing_stops()
    c.check(not c.told, "  nor by the poll right after it", c.told)
    c.off += 5
    pass_(c)
    c.check(c.told == [("missing",)], "the next round could not put it back either: told", c.told)
    c.off += 3 * 3600
    pass_(c)
    c.vw._follow_told.clear()      # …and another process
    c.vw._missing_checked.clear()
    c.vw.tell_missing_stops()
    c.check(c.told.count(("missing",)) == 1, "  not again within 6 hours, a restart included", c.told)
    c.off += 3 * 3600 + 60
    pass_(c)
    c.check(c.told.count(("missing",)) == 2, "  and again after them", c.told)
    c.refuse = False
    pass_(c)
    c.check(stop_sizes(c) == [5] and c.told[-1] == ("restored",), "it is back: said", (stop_sizes(c), c.told))
    n = len(c.told)
    c.refuse = True
    fake.update(c.sx, lambda st: st.update(no_update=True))   # nor is it made smaller where it stands
    c.set_target(180)
    pass_(c)
    pass_(c)
    c.check(c.told[n:] == [("missing",)], "gone once more: told, the 6 hours began anew", c.told[n:])
    c.refuse = False
    pass_(c)
    del c.told[:]
    c.refuse = True
    c.vw._follow_told[("coinw", SYM, "long", "failed")] = time.time()   # the other notice was just sent for this leg
    c.set_target(60)
    pass_(c)
    c.unread = True
    pass_(c)
    c.check(c.told == [("missing", "unsure")], "its list cannot be read: told as not known, whatever else was told of the leg", c.told)
    return c.out, c.ws


def unseen():
    """The stop is sent at its new size and no row can be told to be it, the old one stands: never sent again, told in the
    next round as maybe two; sent once more after the user has looked, not a third time."""
    c = taken_off("unseen", refuse=False)
    fake.update(c.sx, lambda st: st.update(drop_big_stops=False))
    placed = lambda: len(c.sent("/v1/perpum/addTpsl"))   # noqa: E731
    said = lambda f=c.order.stop_not_there: [r["result"] for r in f(c.env, SYM, "long")]   # noqa: E731
    n = placed()
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
    c.set_target(300)
    pass_(c)
    c.check(c.legs() == {"long": 5} and stop_sizes(c) == [10] and not c.told, "not recognised in the round it was sent: not told yet",
            (c.legs(), stop_sizes(c), c.told))
    c.off += 5
    for _ in range(3):
        pass_(c)
    c.check(c.told == [("resize_unseen",)] and placed() == n + 1, "  told in the next, once, as maybe two; not sent again",
            (c.told, placed() - n))
    c.vw._follow_told.clear(), c.vw._missing_checked.clear()   # another process
    pass_(c)
    c.off += 700
    c.vw.tell_missing_stops()
    c.check(len(c.told) == 1, "  nor told again after a restart, nor by the poll", c.told)
    c.off += c.vw.PROTECT_ALERT_EVERY_S
    c.vw.tell_missing_stops()
    c.check(c.told == [("resize_unseen",)] * 2, "  again after 6 hours", c.told)
    c.check(said() == ["cleared"] and placed() == n + 1, "the user has looked, it is not there: nothing sent by that")
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
    pass_(c)
    pass_(c)
    c.check(placed() == n + 2 and c.told == [("resize_unseen",)] * 3, "  sent once more and lost again: told at once", (placed() - n, c.told))
    c.off += c.order.UNKNOWN_MIN_AGE_S
    c.check(said() == ["kept"], "  the user says so again: kept")
    c.off += c.vw.PROTECT_ALERT_EVERY_S
    for _ in range(3):
        pass_(c)
    c.check(placed() == n + 2 and stop_sizes(c) == [10] and len(c.told) == 3, "  not a third time, and nothing more is said",
            (placed() - n, stop_sizes(c), c.told))
    return c.out, c.ws


def unseen_resized():
    """The same, sent again and recognised: brought to size, and nothing is said to be back (one stood all along)."""
    c = taken_off("unseen-resized", refuse=False)
    fake.update(c.sx, lambda st: st.update(drop_big_stops=False))
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
    c.set_target(300)
    pass_(c)
    c.off += c.order.UNKNOWN_MIN_AGE_S
    pass_(c)
    c.order.stop_not_there(c.env, SYM, "long")
    pass_(c)
    c.check(stop_sizes(c) == [5] and c.told == [("resize_unseen",)], "brought to size in the next round, not said to be back",
            (stop_sizes(c), c.told))
    return c.out, c.ws


def unseen_first():
    """The position's first stop is sent and is not in the list: it may have none."""
    c = Chain("unseen-first")
    c.told = []
    c.vw._protect_alert = lambda vid, sym, side, reason, change, err=None, **k: c.told.append(
        (reason, *(x for x in ("paused", "unsure") if k.get(x))))
    c.set_target(600)
    c.settle()
    placed = lambda: len(c.sent("/v1/perpum/addTpsl"))   # noqa: E731
    lose = lambda: fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")   # noqa: E731
    lose()
    c.guard.trip_halt("t", "test")
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    except c.order.ProtectionFailed:
        pass
    c.guard.clear_halt("test")
    if not placed():   # not while orders are held
        try:
            c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
        except c.order.ProtectionFailed:
            pass
    c.vw.tell_missing_stops()
    c.check(placed() == 1 and not c.told, "whoever placed it was told; no notice yet", (placed(), c.told))
    c.off += c.vw.MISSING_TELL_S + 1
    c.guard.trip_halt("t", "test")
    c.vw.tell_missing_stops()
    c.check(c.told == [("missing", "paused", "unsure")], "  two minutes on, orders held: the poll tells it may have none, and that it is placed after Start Trading", c.told)
    c.guard.clear_halt("test")
    c.off += 5
    pass_(c)
    c.check(len(c.told) == 1 and placed() == 1, "  once, and it is not sent again", (c.told, placed()))
    got = [r["result"] for r in c.order.stop_not_there(c.env, SYM, "long")]
    lose()
    c.off += 1
    pass_(c)
    c.off += 1
    pass_(c)
    c.check(got == ["put_back"] and placed() == 2 and c.told == [("missing", "paused", "unsure"), ("missing", "unsure")],
            "the user says there is none, it is sent and lost again: told at once, not in 6 hours", (got, placed(), c.told))
    c.off += c.order.UNKNOWN_MIN_AGE_S
    c.order.stop_not_there(c.env, SYM, "long")
    pass_(c)
    c.check(stop_sizes(c) == [10] and c.told[2:] == [("restored",)], "  said again, and it lands: told that it is back", (stop_sizes(c), c.told))
    return c.out, c.ws


def unseen_seen():
    c = Chain("unseen-seen")
    c.told = []
    c.vw._protect_alert = lambda vid, sym, side, reason, change, err=None, **k: c.told.append((reason,))
    c.set_target(600)
    c.settle()
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    except c.order.ProtectionFailed:
        pass
    c.off += 5
    pass_(c)
    got = [r["result"] for r in c.order.stop_is_there(c.env, SYM, "long")]
    c.vw._missing_checked.clear()
    for _ in range(3):
        c.off += c.vw.PROTECT_ALERT_EVERY_S
        c.vw.tell_missing_stops()
        c.set_target(300 if len(c.told) else 240)
        pass_(c)
    c.check(got == ["seen"] and c.told == [("missing",), ("left_to_user",)] and len(c.sent("/v1/perpum/addTpsl")) == 1,
            "the user says it is in the app: not told that again, nothing sent; the size changing, that it is theirs to change, once",
            (got, c.told))
    c.set_target(0)
    for _ in range(3):
        c.settle(1)
        c.off += 200
    c.check(not c.legs() and not c.order.own_stop_legs() and len(c.told) == 2, "  gone with the position", (c.legs(), c.order.own_stop_legs()))
    return c.out, c.ws


def left_to_user(name, to, user=5, blave=5, price=None):
    """Blave's part goes to `to`, its re-placed stop is not recognised and not there, twice: the first one stands, theirs to
    change from now on; then the user's come beside it. That one's id."""
    c = taken_off(name, refuse=False, blave=blave)
    fake.update(c.sx, lambda st: st.update(drop_big_stops=False))
    c.set_target(to * 60)
    for want in ("cleared", "kept"):
        fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
        pass_(c)
        c.off += c.order.UNKNOWN_MIN_AGE_S
        got = [r["result"] for r in c.order.stop_not_there(c.env, SYM, "long")]
        c.check(got == [want] and stop_sizes(c) == [blave], f"Blave {blave} to {to}: {want}", (got, stop_sizes(c)))
    fake.manual(c.sx, K1, "long", user, lev=5)
    del c.told[:]
    return c, fake.stops(c.sx, K1)[0]["id"]


def change(c, sid, **kw):
    fake.update(c.sx, lambda st: next(s for s in st["accounts"][K1]["stops"] if s["id"] == sid).update(kw))


def unconfirmed(c):
    try:
        return [e for e in json.load(open("manager/order_errors.json")) if e.get("kind") == "order_unconfirmed"]
    except FileNotFoundError:
        return []


def left_gone(wait=3):
    """The user takes the old one off, as asked: no notice that a stop-loss may be missing, and the exit goes out."""
    c, old = left_to_user(f"left-gone-{wait}", 8)
    change(c, old, triggerStatus=2)
    for _ in range(wait):
        pass_(c)
        c.off += 700
        c.vw.tell_missing_stops()
    c.check(not [t for t in c.told if t[0] == "missing"], "not told that a stop-loss may be missing", c.told)
    c.set_target(0)
    pass_(c)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load() and not unconfirmed(c) and not c.errors(),
            "the exit closes Blave's 8 in its first round, nothing parked, the user's 5 stay",
            (c.legs(), c.book(), c.un.load(), c.errors()))
    return c.out, c.ws


def left_gone_now():
    return left_gone(0)


def left_changed():
    """… or changes it to what Blave holds: no such notice; when it fires, that is off Blave's part."""
    c, old = left_to_user("left-changed", 8)
    change(c, old, closePiece=8, currentPiece=8, stopLossPrice=51000)
    for _ in range(3):
        pass_(c)
        c.off += 700
        c.vw.tell_missing_stops()
    c.check(not c.told, "nothing to say", c.told)
    fake.update(c.sx, lambda st: st["marks"].update(BTC=50500.0))
    fake.fire(c.sx, K1)
    fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and len(c.sent(CLOSE)) == n and not c.un.load(), "it fires: the exit after it sells nothing of the user's",
            (c.legs(), c.sent(CLOSE)[n:], c.un.load()))
    return c.out, c.ws


def left_other(named=True):
    """… or to a quantity Blave never named, and it fires: CoinW says it was that one. Where it does not (named), that much is
    parked, not closed on a guess."""
    c, old = left_to_user(f"left-other-{named}", 8)
    fake.update(c.sx, lambda st: st.update(no_maker=not named))
    change(c, old, closePiece=6, currentPiece=6)
    pass_(c)
    fire(c)
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]] == [2] and len(c.un.load()) == (0 if named else 1), "the 6 are its own, or parked: the other 2 go",
            (c.legs(), c.sent(CLOSE)[n:], c.un.load()))
    return c.out, c.ws


def left_other_unnamed():
    return left_other(False)


def left_fired(listed=True):
    """… or it fires before they get to it."""
    c, old = left_to_user(f"left-fired-{listed}", 8)
    pass_(c)
    fire(c)
    if not listed:
        fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    sold = [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]]
    if listed:
        c.check(c.legs() == {"long": 5} and sold == [3] and not c.un.load(), "as listed: the exit closes the 3 left of Blave's",
                (c.legs(), sold, c.un.load()))
    else:
        c.check(c.legs() == {"long": 5} and sold == [3] and len(c.un.load()) == 1, "on no list, but the position shrank: the 5 are parked, the other 3 go",
                (c.legs(), sold, c.un.load()))
    return c.out, c.ws


def left_fired_unlisted():
    return left_fired(False)


def left_fired_other_word():
    """… its close is listed under a word Blave does not know."""
    c, old = left_to_user("left-fired-other-word", 8)
    pass_(c)
    fire(c)

    def rename(st):
        for r in st["accounts"][K1]["events"] + st["accounts"][K1]["orders"]:
            if r.get("liquidateBy") == "stopLoss":
                r["liquidateBy"] = "plan"
    fake.update(c.sx, rename)
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]] == [3] and len(c.un.load()) == 1, "the 5 are parked, the other 3 go",
            (c.legs(), c.sent(CLOSE)[n:], c.un.load()))
    return c.out, c.ws


def left_fired_after_reduce():
    """… it fires right after a reduce of Blave's, and its own close is not listed yet: the reduce does not account for it."""
    c, old = left_to_user("left-fired-after-reduce", 13)
    c.set_target(480)
    pass_(c)
    c.check(c.legs() == {"long": 13}, "13 to 8, beside the user's 5", c.legs())
    fire(c)
    fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[r for r in st["accounts"][K1]["events"] if r["liquidateBy"] != "stopLoss"]))
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]] == [3] and len(c.un.load()) == 1, "the 5 are parked, the other 3 go",
            (c.legs(), c.sent(CLOSE)[n:], c.un.load()))
    return c.out, c.ws


def left_told(c, rounds=3):
    """What the rounds from here on say, 30 s apart: [(change, price, stop_qty, qty, unsure)]."""
    del c.left[:]
    for _ in range(rounds):
        c.off += 30
        pass_(c)
    return list(c.left)


def left_size():
    """The size changes later: told once for each quantity it is to have, and at the exit Blave takes off what it placed."""
    c, old = left_to_user("left-size", 8)
    c.check(not left_told(c), "the user was told in the chat what to change it to: no notice of that")
    change(c, old, closePiece=8, currentPiece=8)
    c.set_target(600)
    c.settle()
    c.vw.ROUND_AT = time.time()
    c.vw.resize_protection()
    c.check(not c.left, "8 to 10: not on one reading")
    got = left_told(c)
    c.check(got == [("up", "50,000", "0.008 BTC", "0.01 BTC", None)], "  told once", got)
    c.vw._left_checked.clear()   # another process
    c.check(not left_told(c), "  nor again after a restart", c.left)
    c.set_target(180)
    got = left_told(c)
    c.check(got == [("down", "50,000", "0.008 BTC", "0.003 BTC", None)], "10 to 3, beside the user's 5: told, with what it is now", got)
    change(c, old, closePiece=3, currentPiece=3)
    c.set_target(300)
    got = left_told(c)
    c.check(got == [("up", "50,000", "0.003 BTC", "0.005 BTC", None)], "  and for the next size again", got)
    c.check(c.typed == [("0.01 BTC", 10), ("0.003 BTC", 3), ("0.005 BTC", 5)], "  each in contracts as well, which is what CoinW's app takes", c.typed)
    fake.fault(c.sx, "DELETE", "/v1/perpum/order", [500, 500])
    c.set_target(0)
    pass_(c)
    c.check(c.legs() == {"long": 5} and stop_sizes(c) == [3], "the exit goes out whatever becomes of the stop", (c.legs(), stop_sizes(c)))
    got = left_told(c, 6)
    c.check(not stop_sizes(c) and not got and not c.errors(), "  Blave takes off the one it placed, as the user set it: nothing to ask of them",
            (stop_sizes(c), got, c.errors()))
    c.set_target(300)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    c.check(stop_sizes(c) == [5], "  and the next entry gets its stop", stop_sizes(c))
    return c.out, c.ws


def left_unknown_size():
    """… at the exit it has a quantity Blave never named: the user's own by now, for all it knows. They are asked."""
    c, old = left_to_user("left-unknown-size", 8)
    change(c, old, closePiece=6, currentPiece=6)
    c.set_target(0)
    got = left_told(c, 8)
    c.check(c.legs() == {"long": 5} and stop_sizes(c) == [6] and got == [("closed", "50,000", "0.006 BTC", "0 BTC", None)],
            "not taken off, told once", (c.legs(), stop_sizes(c), got))
    tried = []

    class Two:
        own_stop_legs = staticmethod(lambda: {("AAAUSDT", "long"): True, ("BBBUSDT", "long"): True})

        @staticmethod
        def cancel_book_stops(env, sym, side):
            tried.append(sym)
            if sym == "AAAUSDT":
                raise c.order.CoinwError("no")
    c.vw._drop_flat_book_stops("coinw", c.env, Two)
    c.off += 30
    c.vw._drop_flat_book_stops("coinw", c.env, Two)
    c.check(tried == ["AAAUSDT", "BBBUSDT"], "a stop that cannot be taken off does not keep the next one on", tried)
    return c.out, c.ws


def left_seen():
    """The user says the new one is there, and takes the old one off: only what it was placed with can be said."""
    c = taken_off("left-seen", refuse=False, blave=5)
    fake.update(c.sx, lambda st: st.update(drop_big_stops=False))
    c.set_target(480)
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
    pass_(c)
    fake.manual(c.sx, K1, "long", 5, lev=5)
    got = [r["result"] for r in c.order.stop_is_there(c.env, SYM, "long")]
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    c.check(got == ["seen"] and not left_told(c), "8, as asked for: nothing to say", (got, c.left))
    c.set_target(300)
    got = left_told(c)
    c.check(got == [("down", "50,000", "0.008 BTC", "0.005 BTC", True)], "8 to 5", got)
    c.set_target(480)
    got = left_told(c)
    c.check(got == [("up", "50,000", "0.008 BTC", "0.008 BTC", True)], "and back to 8: they may have changed it to 5", got)
    from manager import flatten as fl
    import os
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    c.guard.trip_halt("t", "test")
    fl.flatten()
    del c.left[:]
    for _ in range(6):
        c.off += 30
        c.vw.tell_missing_stops()
    c.check(c.legs() == {"long": 5} and c.left == [("closed", "50,000", "0.008 BTC", "0 BTC", True)],
            "close all, orders held: told that it may still be there, once", (c.legs(), c.left))
    return c.out, c.ws


def seen_unread(name, to, before=lambda c: None):
    """Blave 5 to `to` beside the user's 5: the new stop stands and is not in the list, the user said so and took the old
    one off. (c, the new one's id)"""
    c = taken_off(name, refuse=False, blave=5)
    old, inner = fake.stops(c.sx, K1)[0]["id"], fake.answer

    def answer(st, method, path, q, acct):
        got = inner(st, method, path, q, acct)
        if (method, path) == ("GET", "/v1/perpum/TPSL"):
            got = {**got, "data": [r for r in got["data"] if int(r["id"]) <= int(old)]}
        return got
    fake.answer = answer
    fake.update(c.sx, lambda st: st.update(drop_big_stops=False))
    c.set_target(to * 60)
    pass_(c)
    fake.manual(c.sx, K1, "long", 5, lev=5)
    before(c)
    got = [r["result"] for r in c.order.stop_is_there(c.env, SYM, "long")]
    new = next(s["id"] for s in fake.stops(c.sx, K1) if s["id"] != old)
    change(c, old, triggerStatus=2)
    c.check(got == ["seen"], "the user says it is there", got)
    return c, new


def left_seen_fired(listed=True, reduced=False):
    """The user sets the one Blave cannot read to 6, as asked, and it fires."""
    c, new = seen_unread(f"left-seen-fired-{listed}-{reduced}", 10 if reduced else 8)
    if reduced:   # by then it is settled that the old one did not fire
        c.set_target(480)
        c.settle(3)
    change(c, new, closePiece=6, currentPiece=6)
    pass_(c)
    fire(c)
    c.check(c.legs() == {"long": 7}, "Blave 8, the user 5; the stop closed 6", c.legs())
    if not listed:
        fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))
    pass_(c)
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    parks = [(r["client_order_id"].split(".")[0], r.get("book_cap")) for r in c.un.load().values()]
    sold = lambda: [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]]   # noqa: E731
    c.check(c.legs() == {"long": 5} and sold() == [2] and c.book() == 6 and parks == [("cwstop", 0.006)],
            "the 6 wait for the answer, Blave's other 2 go", (c.legs(), sold(), c.book(), parks))
    c.check(asks(c) == [("shrunk", "sl", "long", "0.006 BTC", "0.005 BTC")]
            and "多單少了 0.006 BTC，不是 Blave 平的。你回答前，先留 0.005 BTC 不平倉" in asked(c) and not c.notes, "  asked what closed them; what is held back is the 5 left on the account",
            (asks(c), asked(c), c.notes))
    c.un.resolve(SYM, 0.006)   # one number is all the user is asked for
    c.off += 60
    c.settle(3)
    c.check(c.legs() == {"long": 5} and sold() == [2] and c.book() == 0 and not c.un.load(), "it closed 6: nothing more is sold, the user's 5 stay",
            (c.legs(), sold(), c.book(), c.un.load()))
    del c.left[:]
    c.set_target(180)
    c.settle(2)
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and not c.un.load() and not c.left, "  and the next entry and exit are not asked about", (c.legs(), c.un.load(), c.left))
    return c.out, c.ws


def left_seen_fired_unlisted():
    return left_seen_fired(False)


def left_seen_fired_reduced():
    return left_seen_fired(reduced=True)


def base_of(c):
    return next(d["sent"]["base"] for i in c.order._names(c.order.TPSL_DIR) if (d := c.order._load(c.order.TPSL_DIR, i)).get("sent"))


def left_own_close():
    """It was the user who closed 2 of their own: asked once, all of Blave's goes after the answer."""
    c, _ = seen_unread("left-own-close", 9)
    c.set_target(480)
    c.settle(3)
    was = base_of(c)
    c.off += 2 * 86400
    pass_(c)
    now = base_of(c)
    c.check(now["at"] > was["at"] and now["closed"] == 1, "Blave's own reduce is accounted for: counted from here on", (was, now))
    fake.manual(c.sx, K1, "long", -2)
    c.off += 2 * 86400
    pass_(c)
    c.check(base_of(c) == now, "  not past what nobody accounts for", base_of(c))
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    parks = [r.get("book_cap") for r in c.un.load().values()]
    c.check(c.legs() == {"long": 5} and parks == [0.002], "the exit asks about the 2, the other 6 go", (c.legs(), parks))
    c.un.resolve(SYM, 0)
    c.off += 60
    c.settle(4)
    sold = [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]]
    c.check(c.legs() == {"long": 3} and sold == [6, 2] and c.book() == 0 and not c.un.load(), "no stop did: the 2 go too, not asked again",
            (c.legs(), sold, c.book(), c.un.load()))
    return c.out, c.ws


def own_close(took, sold, left):
    """Blave 8, the user 5. The user closes `took` by hand and answers 0: what Blave's exit sells, never more than is there,
    and nothing is bought back."""
    c, _ = seen_unread(f"own-close-{took}", 8)
    fake.manual(c.sx, K1, "long", -took)
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    parks = [r.get("book_cap") for r in c.un.load().values()]
    first = [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]]
    c.check(first == [8 - took] and parks == [took / 1000], f"the exit asks about the {took}, the rest goes", (first, parks))
    c.check([a[3:] for a in asks(c)] == [(f"0.00{took} BTC", f"0.00{sold - 8 + took} BTC")], "  it says how much is gone and how much waits", asks(c))
    c.un.resolve(SYM, 0)
    bought = len(c.sent(OPEN))
    for _ in range(4):
        c.off += 60
        c.settle(2)
    got = [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]]
    c.check(sum(got) == sold and c.legs() == left and c.book() == 0 and not c.un.load() and len(c.sent(OPEN)) == bought and not c.guard.halted(),
            f"answered 0: {sold} sold", (got, c.legs(), c.book(), c.un.load(), c.errors()))
    return c.out, c.ws


def own_close_3():
    return own_close(3, 8, {"long": 2})


def own_close_7():
    return own_close(7, 6, {})


def alone_close(close_all=False):
    """Blave 8 and nobody else's, a stop it cannot read, 3 closed. The 5 there are sold and the 3 asked about; nobody
    answers: two minutes after the position is over they are written down, and the user is told once."""
    c = Chain(f"alone-close-{close_all}")
    c.set_target(480)
    c.settle()
    inner = fake.answer

    def answer(st, method, path, q, acct):
        got = inner(st, method, path, q, acct)
        return {**got, "data": []} if (method, path) == ("GET", "/v1/perpum/TPSL") else got
    fake.answer = answer
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    except c.order.ProtectionFailed:
        pass
    pass_(c)
    fake.manual(c.sx, K1, "long", -3)
    n = len(c.sent(CLOSE))
    if close_all:
        from manager import flatten as fl
        import os
        os.chdir(c.ws)
        fl._inflight_wait_s = lambda: 0
        got = fl.flatten()
        c.check(got is not True, "close all: not done, one is asked about", got)
    else:
        c.set_target(0)
        c.settle(3)
    sold = lambda: [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]]   # noqa: E731
    c.check(sold() == [5] and c.legs() == {} and len(c.un.load()) == 1 and asks(c)[-1][3:] == ("0.003 BTC", "0.003 BTC"), "the 5 are sold, the 3 asked about",
            (sold(), c.legs(), asks(c)))
    c.set_target(0)
    for _ in range(6):
        c.off += 30
        c.settle(1)
    c.guard.clear_halt("test")
    c.settle(3)
    c.check(c.book() == 0 and not c.un.load() and sold() == [5], "nobody answered: the book is flat, nothing left parked", (c.book(), c.un.load(), sold()))
    c.check(took_off(c) == [("long", 0.003)], "  told once", took_off(c))
    return c.out, c.ws


def alone_close_all():
    return alone_close(True)


def close_all_(c, beat=0):
    """manager/flatten, as the button runs it. beat: the reconciler's last one was that many s ago, None = never."""
    from manager import flatten as fl
    os.chdir(c.ws)
    path = c.vw.p("state/heartbeat/reconciler")
    if beat is not None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        os.utime(path, (time.time() - beat,) * 2)
    fl._inflight_wait_s = lambda: 0
    fl._LOCK = None   # each press is a process of its own
    c.off += 5
    return fl.flatten()


def still_open(c):
    """What the user was told when they answered: is the position still there to close."""
    return [bool(e.get("still_open")) for e in json.load(open("manager/order_errors.json")) if e.get("close_all") and e.get("released")]


def paused_close(name, user, gone, whole=False):
    """Blave 8 and `user` of theirs, an unread stop, `gone` closed by nobody knows whom; close all while the stop is in question.
    whole: the stop CoinW lists is the one in question, all 8."""
    if whole:
        c = with_stop(name, user, 8)
        change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
        pass_(c)
    else:
        c, _ = seen_unread(name, 8)
        if user > 5:
            fake.manual(c.sx, K1, "long", user - 5, lev=5)
        fake.manual(c.sx, K1, "long", -gone)
    close_all_(c)
    c.check(c.legs() == {"long": user + (8 if whole else 0)} and c.book() == (8 if whole else gone) and len(c.un.load()) == 1,
            "close all: the rest goes, what is asked about stays", (c.legs(), c.book(), c.un.load()))
    return c


def started_out(c, answer=0):
    """Started with the strategy out; a question that comes up again is answered the same."""
    c.set_target(0)
    c.guard.clear_halt("test")
    for _ in range(6):
        c.off += 60
        c.settle(1)
        for pid in list(c.un.load()):
            c.un.resolve(SYM, answer / 1000, park_id=pid)


def answered_paused(name, user, gone, answer, by_hand=0, when="before", then="start", whole=False, reopened=0, judged=False):
    """close_all_answered_*: the user closes `by_hand` of what is left before or right after they answer `answer`; then the
    strategy is started and out, or close all is pressed again. What they closed is Blave's (up to all of it): only the rest
    of Blave's goes. judged: Blave may have the answer from CoinW before they give one."""
    c = paused_close(name, user, gone, whole)
    unjudged(c, judged)
    asked = c.book()
    n = len(c.sent(CLOSE))

    def by():
        if by_hand:
            fake.manual(c.sx, K1, "long", -by_hand)
        if reopened:
            quiet(c, 200)
            fake.manual(c.sx, K1, "long", reopened, lev=5)
    c.off += 60
    c.settle(1)
    if when == "before":
        by()
        c.off += 60
        c.settle(2)
    known = judged and not c.un.load()   # CoinW's rows have settled it
    if not known:
        c.un.resolve(SYM, answer / 1000)
    left = max(0, asked - answer - by_hand)
    if when == "before" and not known:
        c.check(still_open(c) == [left > 0], "  told that some is still there only when it is", (still_open(c), left))
    if when == "after":
        by()
    if then == "press":
        close_all_(c)
    elif then == "wait":
        for _ in range(3):
            c.off += 61
            c.settle(1)
        c.check(c.book() in (left, left + answer), "  paused: what they closed is off the book", (c.book(), left))
    started_out(c)
    there = user + (8 if whole else 0) - by_hand + reopened
    c.check(sum(s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]) == left and c.legs() == ({"long": there - left} if there - left else {}) and c.book() == 0
            and not c.un.load(), "  only what is left of Blave's goes", (c.legs(), c.sent(CLOSE)[n:], c.book(), c.un.load()))
    return c.out, c.ws


def close_all_ended(then):
    """One Blave could not read closes the whole position, no row says so yet; the user opens 4 and close all is pressed
    within the two minutes: their 4 stay, then too."""
    c, _ = two_stops(f"close-all-ended-{then}", 0)
    fire(c)
    late_rows(c)
    c.settle(2)
    fake.manual(c.sx, K1, "long", 4, lev=5)
    c.settle(1)
    close_all_(c)
    c.check(c.legs() == {"long": 4} and not c.un.load(), "the 4 are the user's: nothing is closed, nothing asked", (c.legs(), c.un.load()))
    if then == "wait":
        quiet(c, 300)
    c.set_target(0)
    c.guard.clear_halt("test")
    quiet(c, 300)
    c.check(c.legs() == {"long": 4} and c.book() == 0 and not c.un.load(), "  nor after the start", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def close_all_reduced_asked():
    """The strategy reduces 8 to 3, and that exit asks whether the 8 one fired: it did. Close all before they answer closes
    none of the 8: all it could close is the user's."""
    c, _ = two_stops("close-all-reduced-asked", 10)
    change(c, next(s["id"] for s in fake.stops(c.sx, K1) if s["closePiece"] == 5), triggerStatus=9)
    fire(c)
    late_rows(c)
    c.set_target(180)
    c.settle(3)
    c.check(len(c.un.load()) == 1 and c.legs() == {"long": 10}, "asked, nothing closed", (c.un.load(), c.legs()))
    close_all_(c)
    c.check(c.legs() == {"long": 10} and len(c.un.load()) == 1, "close all leaves the user's 10", (c.legs(), c.un.load()))
    for pid in list(c.un.load()):
        c.un.resolve(SYM, 0.008, park_id=pid)
    c.set_target(0)
    c.guard.clear_halt("test")
    quiet(c, 200)
    c.check(c.legs() == {"long": 10} and c.book() == 0, "  nor after they answer 8", (c.legs(), c.book()))
    return c.out, c.ws


def close_all_hand_once():
    """Paused, the question answered; the 8 one, on no list, fires: 6 of Blave's and 2 of the user's go, no row says so. The 6
    come off the book as closed by hand, Blave starts and buys 8: its exit closes those 8 and asks nothing, neither about the 6
    again nor about the 2, which went before it bought."""
    c, old = two_stops("close-all-hand-once", 13)
    fake.manual(c.sx, K1, "long", -6)
    pass_(c)
    close_all_(c)
    c.off += 60
    c.settle(1)
    c.un.resolve(SYM, 0)
    c.check(c.legs() == {"long": 13} and c.book() == 6, "Blave 6, the user 7", (c.legs(), c.book()))
    change(c, old, triggerStatus=9)
    fire(c)
    tells(c)
    listed = late_rows(c)
    c.guard.clear_halt("test")
    quiet(c, 150)
    c.check(took_off(c) == [] and c.legs() == {"long": 13} and c.book() == 8, "6 off the book, 8 bought: the user has 5", (c.legs(), c.book()))
    c.set_target(0)
    c.settle(2)
    c.check(not c.un.load() and c.legs() == {"long": 5} and c.book() == 0, "  the exit closes the 8 and leaves the user their 5", (c.legs(), c.book(), c.un.load()))
    listed()
    quiet(c, 60)
    c.check([x[0] for x in c.told] == ["took_yours"] and c.shown["qty"] == "0.002 BTC" and c.legs() == {"long": 5}, "listed at last: 2 of the 8 are said to be the user's", (c.told, c.shown))
    return c.out, c.ws


def close_all_then_fires():
    """All 8 are in question; before they answer 0, the old stop of 5 fires, and CoinW lists that. It closed Blave's, after
    the account was read: it says nothing of whose the rest is."""
    c, old = two_stops("close-all-then-fires", 13)
    fake.manual(c.sx, K1, "long", -8)
    pass_(c)
    close_all_(c)
    c.check(c.legs() == {"long": 13} and c.book() == 8 and len(c.un.load()) == 1, "asked about 8, nothing closed", (c.legs(), c.book(), c.un.load()))
    c.off += 60
    c.settle(2)
    change(c, next(s["id"] for s in fake.stops(c.sx, K1) if s["id"] != old), triggerStatus=9)
    fire(c)
    c.check(c.legs() == {"long": 8}, "the 5 one fires", c.legs())
    c.settle(2)
    for pid in list(c.un.load()):
        c.un.resolve(SYM, 0, park_id=pid)
    quiet(c, 200)
    started_out(c)
    c.check(c.legs() == {"long": 5} and c.book() == 0, "Blave's 3 are sold, the user's 5 stay", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def asked_keeps_stops(act):
    """All 8 are in question when a close is due: nothing leaves, the stop that stands is as it was and no cancel is sent, for as long as they do not
    answer. They answer 0: it comes off, Blave's 8 are sold and the user's 5 stay."""
    c, old = two_stops(f"asked-keeps-stops-{act}", 13)
    fake.manual(c.sx, K1, "long", -8)
    pass_(c)
    n, was = len(c.sent()), stands_at(c)
    if act == "all":
        close_all_(c)
        quiet(c, 200)
    else:
        c.set_target(0)
        passes(c, 8)
    c.check(len(c.un.load()) == 1 and c.book() == 8 and c.legs() == {"long": 13}, "asked, nothing closed", (c.un.load(), c.book(), c.legs()))
    c.check(stands_at(c) == was and not c.sent()[n:], "  its stop stands, nothing is sent", (stands_at(c), c.sent()[n:]))
    change(c, next(s["id"] for s in fake.stops(c.sx, K1) if s["id"] != old), triggerStatus=9)
    for pid in list(c.un.load()):
        c.un.resolve(SYM, 0, park_id=pid)
    started_out(c)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not stop_sizes(c), "answered: Blave's 8 are sold, its stop is off", (c.legs(), c.book(), stop_sizes(c), c.un.load()))
    return c.out, c.ws


def asked_unlisted_alone(act):
    """All 8 are in question because the stop sent for them was never listed: it may stand, so the 5 one beside it does not stay on: both would close
    more than Blave has. It fires: the user's 10 stay."""
    c, old = two_stops(f"asked-unlisted-alone-{act}", 10)
    if act == "all":
        close_all_(c)
        quiet(c, 200)
    else:
        c.set_target(0)
        passes(c, 8)
    c.check(len(c.un.load()) == 1 and stop_sizes(c) == [8] and c.legs() == {"long": 18}, "asked, the 5 one is off", (c.un.load(), stop_sizes(c), c.legs()))
    fire(c)
    quiet(c, 200)
    c.check(c.legs() == {"long": 10} and not c.sent(CLOSE), "it fires: theirs stay", (c.legs(), c.sent(CLOSE)))
    return c.out, c.ws


def asked_then_known_in_time(act):
    """Blave's stop-loss of 8 closed 3 and its row comes 6 s after the close is due: all 8 were in question, now 5 are due. The take-profit that was to
    stay on till they answer comes off before those 5 leave; the user's 10 stay, nobody is asked. The stop-loss is cancelled by its id first: off the list, and no row says yet why."""
    c = with_stop(f"asked-then-known-in-time-{act}", 10, 8)
    sl, pid = fake.stops(c.sx, K1)[0]["id"], c.order._names(c.order.TPSL_DIR)[0]
    c.order._request("POST", "/v1/perpum/addTpsl", c.env, {"id": int(pid), "instrument": "BTC", "priceType": 3, "stopFrom": 2, "stopType": 1, "closePiece": 8, "stopProfitPrice": 90000.0},
                     symbol=SYM)
    doc = c.order._load(c.order.TPSL_DIR, pid)   # as a workspace may have it that kept the two apart
    tp = str(next(s["id"] for s in fake.stops(c.sx, K1) if s["id"] != sl))
    doc["stops"].append({**doc["stops"][0], "id": tp, "sl": None, "tp": 90000.0})
    c.order._save(c.order.TPSL_DIR, pid, doc)
    c.check(stop_sizes(c) == [8, 8] and len(c.order._own(c.env, pid)[0]) == 2, "a stop-loss and a take-profit", stands_at(c))

    def fires(st):
        acct = st["accounts"][K1]
        next(s for s in acct["stops"] if s["id"] == sl)["triggerStatus"] = 1
        fake._close_leg(st, acct, acct["legs"][0], 3, 50000.0, "api", "stopLoss", sl)
    before = copy.deepcopy(fake.read(c.sx)["accounts"][K1])
    fake.update(c.sx, fires)
    real, end, order = fake.answer, [0], []

    def answer(st, method, path, q, a):
        if method == "GET" and a and ("history" in path or "deals" in path):
            end[0] = end[0] or time.time() + 6
            if time.time() < end[0]:
                a = {**a, "events": before["events"], "orders": before["orders"]}
        if method == "DELETE":
            order.append(str(q["id"]) if path == "/v1/perpum/order" else q["closeNum"])
            if order[-1] == str(sl):
                order.append(real(st, method, path, q, a)["code"])
                return {"code": order[-1], "msg": "none"}
        return real(st, method, path, q, a)
    fake.answer = answer
    if act == "all":
        close_all_(c)
    else:
        c.set_target(0)
        passes(c, 2)
    c.check(order == [str(sl), int(c.acct.NOT_FOUND), tp, 5] and c.legs() == {"long": 10} and not c.un.load(), "the first is not there; the other is off, then 5 go", (order, c.legs(), c.un.load(), c.book()))
    return c.out, c.ws


def close_all_gone_once():
    """3 in question, the user closes 2 of them, seen before they answer 0: the 2 come off the book once, however long it stays paused."""
    c = paused_close("close-all-gone-once", 10, 3)
    fake.manual(c.sx, K1, "long", -2)
    quiet(c, 200)
    c.check([r.get("gone") for r in json.load(open("state/hand_close.json"))["watch"].values()] == [0.002] and c.book() == 3, "seen, still on the book", c.book())
    c.un.resolve(SYM, 0)
    quiet(c, 400)
    c.check(c.book() == 1, "  off the book with the answer, once", c.book())
    started_out(c)
    c.check(c.legs() == {"long": 7} and c.book() == 0 and not c.un.load(), "  the 1 left is sold, the user's 7 stay", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def close_all_gone_then_known(by_hand=0):
    """All 8 are in question after a close-all, and 5 more are seen to go: the old stop of 5 fired, no row says so. They answer
    0 for the 8, and 5 for the old one when the exit asks: the 5 come off the book once, and Blave's 3 are sold. by_hand: the
    user closed 3 of Blave's before that and opened 3 of their own since: all 8 of Blave's are gone, nothing is sold."""
    c, old = two_stops(f"close-all-gone-then-known-{by_hand}", 13)
    fake.manual(c.sx, K1, "long", -8)
    pass_(c)
    close_all_(c)
    c.check(c.legs() == {"long": 13} and c.book() == 8 and len(c.un.load()) == 1, "asked about 8, nothing closed", (c.legs(), c.book(), c.un.load()))
    c.off += 60
    c.settle(2)

    def seen():
        return [r.get("gone") for r in json.load(open("state/hand_close.json"))["watch"].values()]
    if by_hand:
        fake.manual(c.sx, K1, "long", -by_hand)
        quiet(c, 200)
        c.check(seen() == [by_hand / 1000], f"{by_hand} are seen to be gone", seen())
        fake.manual(c.sx, K1, "long", by_hand, lev=5)
        quiet(c, 60)
    first = list(c.un.load())
    change(c, next(s["id"] for s in fake.stops(c.sx, K1) if s["id"] != old), triggerStatus=9)
    fire(c)
    late_rows(c)
    quiet(c, 200)
    c.check(c.legs() == {"long": 8} and seen() == [0.005], "the 5 one fires", (c.legs(), seen()))
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.guard.clear_halt("test")
    c.un.resolve(SYM, 0, park_id=first[0])
    asked = []
    for _ in range(6):
        c.off += 60
        c.settle(1)
        for pid in list(c.un.load()):
            asked.append(pid)
            c.un.resolve(SYM, 0 if ".send" in pid else 0.005, park_id=pid)
    sold = sum(s["body"]["closeNum"] for s in c.sent(CLOSE)[n:])
    c.check([".send" in p for p in asked] == ([False] if by_hand else [False, True]) and sold == 3 - by_hand and c.legs() == {"long": 5 + by_hand} and c.book() == 0, f"  {3 - by_hand} of Blave's are sold, the user's {5 + by_hand} stay",
            (asked, c.sent(CLOSE)[n:], c.legs(), c.book()))
    return c.out, c.ws


# (user's, gone before, answer, closed by hand, when, then, all 8 in question, opened again)
ANSWERED = {"": (5, 2, 0, 0, "before", "start"), "_fired": (5, 2, 2, 0, "before", "start"), "_again": (5, 2, 0, 0, "after", "press"),
            "_by_hand": (10, 3, 0, 3, "before", "start"), "_by_hand_paused": (10, 3, 0, 3, "before", "wait"),
            "_by_hand_again": (10, 3, 0, 3, "before", "press"), "_by_hand_part": (10, 3, 0, 2, "before", "wait"),
            "_by_hand_fired": (10, 3, 3, 3, "before", "start"), "_by_hand_some_fired": (10, 3, 1, 1, "before", "press"),
            "_by_hand_reopened": (10, 3, 0, 3, "before", "start", False, 4), "_at_once": (10, 3, 0, 3, "after", "start"),
            "_at_once_again": (10, 3, 0, 3, "after", "press"), "_whole": (10, 0, 0, 0, "before", "start", True),
            "_whole_by_hand": (10, 0, 0, 8, "before", "start", True), "_whole_by_hand_again": (10, 0, 0, 8, "before", "press", True),
            "_whole_at_once": (10, 0, 0, 8, "after", "press", True), "_whole_part": (10, 0, 0, 5, "before", "wait", True),
            "_whole_fired": (10, 0, 5, 3, "before", "start", True)}


def left_answered_late():
    """The user closed 2 before they answered, days ago: the exit still asks about them."""
    def close(c):
        fake.manual(c.sx, K1, "long", -2)
        c.off += 2 * 86400
        pass_(c)
    c, _ = seen_unread("left-answered-late", 8, close)
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    parks = [r.get("book_cap") for r in c.un.load().values()]
    c.check(c.legs() == {"long": 5} and [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]] == [6] and parks == [0.002], "asked, the rest goes",
            (c.legs(), c.sent(CLOSE)[n:], parks))
    return c.out, c.ws


def unread_fired(name="unread-fired", listed=True, old=False, user_first=True):
    """Nobody has answered for the stop Blave cannot read, and it fires, listed as something Blave does not take for a stop.
    old: it was to replace one, which fires with it unless the user's part was there first: that one is off by then."""
    c = Chain(name)
    if user_first:
        fake.manual(c.sx, K1, "long", 10, lev=5)
    c.set_target(300 if old else 480)
    c.settle()
    if old:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    known, inner = {s["id"] for s in fake.stops(c.sx, K1)}, fake.answer

    def answer(st, method, path, q, acct):
        got = inner(st, method, path, q, acct)
        if (method, path) == ("GET", "/v1/perpum/TPSL"):
            got = {**got, "data": [r for r in got["data"] if r["id"] in known]}
        return got
    fake.answer = answer
    if old:
        c.set_target(480)
    else:
        try:
            c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
        except c.order.ProtectionFailed:
            pass
    pass_(c)
    if not user_first:
        fake.manual(c.sx, K1, "long", 10, lev=5)
    old = old and not user_first
    went = 13 if old else 8
    c.check(sorted(stop_sizes(c)) == ([5, 8] if old else [8]) and c.legs() == {"long": 18}, "Blave 8, the user 10", (stop_sizes(c), c.legs()))
    fire(c)

    def rename(st):
        for r in st["accounts"][K1]["events"] + st["accounts"][K1]["orders"]:
            if r.get("liquidateBy") == "stopLoss":
                r["liquidateBy"] = "plan"
        if not listed:
            st["accounts"][K1].update(events=[])
    fake.update(c.sx, rename)
    pass_(c)
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    parks = [(r["client_order_id"].split(".")[0], r.get("book_cap")) for r in c.un.load().values()]
    c.check(c.legs() == {"long": 18 - went} and len(c.sent(CLOSE)) == n and parks == [("cwstop", went / 1000)],
            f"the exit asks once, for the {went}, nothing sent", (c.legs(), c.sent(CLOSE)[n:], parks))
    c.check(asks(c) == [("shrunk", "sl", "long", f"0.{went:03d} BTC", "0.005 BTC" if old else "0.008 BTC")], "  what closed them, and how much of the rest waits", asks(c))
    c.un.resolve(SYM, went / 1000, 50000.0)
    c.off += 60
    c.settle(3)
    c.check(c.legs() == {"long": 18 - went} and len(c.sent(CLOSE)) == n and c.book() == 0 and not c.un.load(), "it was the stop: nothing left to sell",
            (c.legs(), c.sent(CLOSE)[n:], c.book(), c.un.load()))
    return c.out, c.ws


def unread_fired_unlisted():
    return unread_fired("unread-fired-unlisted", listed=False)


def unread_fired_both():
    return unread_fired("unread-fired-both", old=True, user_first=False)


def unread_fired_swapped():
    return unread_fired("unread-fired-swapped", old=True)


def took_off(c):
    """What the user was told is off Blave's book: (side, coin)."""
    try:
        rows = json.load(open("manager/order_errors.json"))
    except FileNotFoundError:
        return []
    return [(e["side"], e["qty"]) for e in rows if e.get("kind") == "ledger_short"]


def plan_rows(c):
    """CoinW lists what closed as something Blave does not take for a stop."""
    def go(st):
        for r in st["accounts"][K1]["events"] + st["accounts"][K1]["orders"]:
            if r.get("liquidateBy") == "stopLoss":
                r["liquidateBy"] = "plan"
    fake.update(c.sx, go)


def unjudged(c, judged=False):
    """CoinW's own lists settle nothing (`judged`: they do): what a close of unknown outcome or a stop that is gone did is the user's to say."""
    if not judged:
        c.order.JUDGE_NOT_FILLED = c.order.JUDGE_FILLED = False
    return c


def quiet(c, seconds):
    for _ in range(int(seconds // 10)):
        c.off += 9
        c.settle(1)


def reduced_then_back(minutes, answer):
    """The old stop (5) closes 5 of Blave's 8 and nobody else is there; the strategy reduces to 3, adds to 10 later and the
    user opens 4. Only Blave's own is sold at the exit: what it bought back when they had answered, else the 3 it had."""
    c, old = two_stops(f"reduced-then-back-{minutes}-{answer}", 0)
    new = next(s["id"] for s in fake.stops(c.sx, K1) if s["id"] != old)
    change(c, new, triggerStatus=2)
    fire(c)
    change(c, new, triggerStatus=0)
    plan_rows(c)
    c.set_target(180)
    c.settle(3)
    c.check(c.legs() == {"long": 3} and asks(c)[-1][3] == "0.005 BTC" and len(c.un.load()) == 1, "the 5 closed, and are asked about", (c.legs(), asks(c)))
    if answer and c.un.load():
        c.un.resolve(SYM, 0.005)
    quiet(c, 60 * minutes)
    had = c.legs().get("long", 0)
    c.set_target(600)
    quiet(c, 20)
    bought = c.legs().get("long", 0) - had
    c.check(bought == (5 if answer else 0) and c.order.fired_qty(SYM, "long") == (0.005 if answer else 0), "no entry while the question stands", (had, bought))
    fake.manual(c.sx, K1, "long", 4, lev=5)
    c.set_target(0)
    c.settle(3)
    quiet(c, 200)
    if not answer and c.un.load():
        c.un.resolve(SYM, 0.005)
        c.settle(4)
    c.check(c.legs() == {"long": 4} and c.book() == 0 and not c.un.load(), "the user's 4 stay, the book is flat", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def reduced_then_back_1():
    return reduced_then_back(1, True)


def reduced_then_back_3():
    return reduced_then_back(3, True)


def reduced_then_back_6():
    return reduced_then_back(6, True)


def reduced_then_back_unanswered():
    return reduced_then_back(3, False)


def whole_fired_unread(shown=True):
    """A stop closes all of Blave's 5, listed as something else or not at all, while the signal stands: off the book in two
    minutes, told once, and a position the user opens later is theirs."""
    c = with_stop(f"whole-fired-unread-{shown}", 0, 5)
    fire(c)
    plan_rows(c) if shown else fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))
    quiet(c, 60)
    c.check(c.order.fired_qty(SYM, "long") == 0 and not took_off(c), "not on the first reads", (c.order.fired_qty(SYM, "long"), took_off(c)))
    quiet(c, 120)
    c.check(c.order.fired_qty(SYM, "long") == 0.005 and took_off(c) == [("long", 0.005)] and not c.un.load(), "known to be gone, told", (c.order.fired_qty(SYM, "long"), took_off(c)))
    c.off += 5400
    quiet(c, 60)
    c.check(took_off(c) == [("long", 0.005)] and c.legs() == {}, "  once, 90 minutes on too, and nothing is bought back", (took_off(c), c.legs()))
    fake.manual(c.sx, K1, "long", 4, lev=5)
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(4)
    c.check(len(c.sent(CLOSE)) == n and c.legs() == {"long": 4} and c.book() == 0, "the user's 4 stay", (c.sent(CLOSE)[n:], c.legs(), c.book()))
    return c.out, c.ws


def whole_fired_unlisted():
    return whole_fired_unread(False)


def over_twice():
    """Two positions of Blave's in a row end within the two minutes, a stop of each not known about: what went with the
    first is counted once."""
    c = with_stop("over-twice", 0, 5)
    fire(c)
    plan_rows(c)
    pass_(c)
    c.set_target(480)
    c.settle(2)
    c.check(c.legs() == {"long": 3} and c.book() == 8, "5 gone, 3 bought", (c.legs(), c.book()))
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    pass_(c)
    fire(c)
    plan_rows(c)
    pass_(c)
    c.set_target(600)
    c.settle(2)
    fake.manual(c.sx, K1, "long", 4, lev=5)
    quiet(c, 200)
    had = c.legs()
    c.check(had == {"long": 6} and c.order.fired_qty(SYM, "long") == 0.008 and took_off(c) == [("long", 0.005), ("long", 0.003)],
            "8 are gone, 2 bought; told of each", (had, c.order.fired_qty(SYM, "long"), took_off(c)))
    c.set_target(0)
    quiet(c, 60)
    c.check(c.legs() == {"long": 4} and c.book() == 0, "the exit sells Blave's 2", (c.legs(), c.book()))
    return c.out, c.ws


def unlisted_still(act, minutes, over=False, beside=False):
    """A close is due and the account lists no position from there on, for `minutes`, though it is all there: nothing is booked as closed, and the user is told that the
    close did not go. Listed again: Blave's 8 go, the user's 5 stay. over: it is over, the user closed all of it: the book ends as soon as before. beside: Blave holds
    another contract, which is listed: that one is closed."""
    c = with_stop(f"unlisted-still-{act}-{minutes}-{over}-{beside}", 5, 8)
    tells(c)
    if beside:
        path = "manager/portfolio_config.json"
        cfg = json.load(open(path))
        cfg["amounts"]["other"], cfg["exchanges"]["other"] = 90, "coinw"
        json.dump(cfg, open(path, "w"))
        os.makedirs("strategies/other", exist_ok=True)
        c.ex.save_state("other", {"symbol": "ETHUSDT", "position": 1, "market": "swap", "updated_at": int(time.time())})
        c.settle()
        c.check(fake.leg(c.sx, K1, "long", "ETH") == 3, "it holds 3 of the other", fake.read(c.sx)["accounts"][K1]["legs"])
    passes(c, 1)
    if over:
        fake.manual(c.sx, K1, "long", -13)
    inner, down = fake.answer, [not over]

    def answer(st, method, path, q, a):
        got = inner(st, method, path, q, a)
        if down[0] and method == "GET" and path.startswith("/v1/perpum/positions") and "history" not in path:
            got = {**got, "data": [r for r in got["data"] if r["instrument"] != "BTC"]}
        return got
    fake.answer = answer
    n, done = len(c.sent(CLOSE)), None
    if act == "all":
        done = close_all_(c)
    else:
        c.set_target(0)
    passes(c, minutes * 2)
    if over:
        c.check(not c.legs() and c.book() == 0 and not c.un.load() and done is not False, "over: the book ends", (done, c.book(), c.un.load()))
        return c.out, c.ws
    closed = c.sent(CLOSE)[n:]
    c.check(c.legs() == {"long": 13} and c.book() == 8 and done is not True and len(closed) == beside, "it is there all along: the book keeps it, not said to be done",
            (done, c.book(), c.legs(), closed))
    c.check(not beside or not fake.leg(c.sx, K1, "long", "ETH"), "  the other is closed", closed)
    if act == "all" or minutes > 1:
        c.check([e for e in c.errors() if e.get("symbol") == SYM and not e.get("silent")], "  they are told that the close did not go", c.errors())
    down[0] = False
    if act == "all":
        close_all_(c)
    passes(c, 4)
    c.check(c.legs() == {"long": 5} and c.book() == 0, "listed again: Blave's 8 are closed", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def misread_empty():
    """The account reads empty for a while, more than once: it is no position that is over."""
    c = with_stop("misread-empty", 4, 5)
    inner, down = fake.answer, [True]

    def answer(st, method, path, q, acct):
        got = inner(st, method, path, q, acct)
        return {**got, "data": []} if down[0] and path.startswith("/v1/perpum/positions") and method == "GET" and "history" not in path else got
    fake.answer = answer
    quiet(c, 60)
    down[0] = False
    quiet(c, 60)
    down[0] = True
    quiet(c, 90)
    down[0] = False
    quiet(c, 60)
    c.check(c.order.fired_qty(SYM, "long") == 0 and not took_off(c) and c.legs() == {"long": 9}, "nothing written down, nobody told",
            (c.order.fired_qty(SYM, "long"), took_off(c), c.legs()))
    c.set_target(0)
    c.settle(4)
    if c.un.load():
        c.un.resolve(SYM, 0)
        c.settle(4)
    c.check(c.legs() == {"long": 4} and c.book() == 0, "the exit sells Blave's 5", (c.legs(), c.book()))
    return c.out, c.ws


def reads_empty(c):
    """down = [bool]: the account reads without a position while it is True."""
    inner, down = fake.answer, [False]

    def answer(st, method, path, q, acct):
        got = inner(st, method, path, q, acct)
        return {**got, "data": []} if down[0] and path.startswith("/v1/perpum/positions") and method == "GET" and "history" not in path else got
    fake.answer = answer
    return down


def misread_stops_back(how, off=False):
    """The account reads empty for minutes and the position is there after all: the stops stay on all along. off: a version before this one took them off meanwhile (its
    record is there after an update): they are put back."""
    c = taken_off(f"misread-stops-back-{how}-{off}", 5, refuse=False, blave=8)
    there = c.order._may_be_there
    if off:
        c.order._may_be_there = lambda *a: False
    c.order.place_protective_orders(c.env, SYM, "long", tp_price=90000)
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=45000, qty=0.002)
    want = [(2, 45000, 0), (8, 50000, 90000)]
    had = lambda: sorted((int(float(s["closePiece"])), *(int(float(s.get(k) or 0)) for k in ("stopLossPrice", "stopProfitPrice")))   # noqa: E731
                         for s in fake.stops(c.sx, K1))
    c.check(had() == want, "one of 8 that follows the book, one of 2 that does not", had())

    def rounds(seconds):
        for _ in range(seconds // 10):
            c.off += 9
            pass_(c)
            c.vw.tell_missing_stops()   # the poll of a paused reconciler
    if how == "paused":
        c.guard.trip_halt("test", source="test")
    down, cancel = reads_empty(c), c.order._cancel_stops

    def cut(*a):
        if how == "cut":
            cancel(*a)
        raise RuntimeError("no answer")
    if how in ("stands", "cut"):   # Blave's cancel does not get there, or does and nothing says so
        c.order._cancel_stops = cut
    for _ in range(2 if how == "twice" else 1):
        down[0] = True
        if off:
            c.order._may_be_there = lambda *a: False
        rounds(150)
        c.check(had() == (want if how == "stands" or not off else []), "read empty for minutes: they are off" if off else "read empty for minutes: they stay on", had())
        if how == "cancelled":
            c.order.cancel_protective_orders(c.env, SYM)
        if how == "over":
            fake.manual(c.sx, K1, "long", -13)
        c.refuse = how == "refused"
        down[0], c.order._cancel_stops, c.order._may_be_there = False, cancel, there
        if how == "replaced":   # before a round has seen it back
            c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
            want[1] = (8, 51000, 0 if off else 90000)
        rounds(200)
    if how in ("paused", "refused") and off:
        c.check(not had() and c.told == [("missing", "paused") if how == "paused" else ("missing",)],
                "not put back yet: told that it has no stop-loss, once", (had(), c.told))
        if how == "refused":   # and it reads empty once more, not for long
            down[0] = True
            rounds(10)
            down[0] = False
        c.refuse = False
        if how == "paused":
            c.guard.clear_halt("test")
        rounds(30)
        c.check(c.told[1:] == [("restored",)], "  and when it is back", c.told)
    else:
        c.refuse = False
        c.guard.clear_halt("test")
        c.check(not c.told, "nothing to tell", c.told)
    if how in ("over", "cancelled"):
        c.check(not had(), "none is put back", had())
        return c.out, c.ws
    c.check(had() == want and c.legs() == {"long": 13} and c.book() == 8, "back at their prices, once each", (had(), c.legs(), c.book()))
    c.set_target(300)
    rounds(20)
    c.check([n for n, *_ in had()] == [2, 5], "and the first follows the book", had())
    c.set_target(0)
    rounds(60)
    c.check(c.legs() == {"long": 5} and had() == want[:1] and c.book() == 0, "the exit sells Blave's 5 and takes it off", (c.legs(), had(), c.book()))
    return c.out, c.ws


def misread_stop_fired(at):
    """The same, and one fires while the account reads empty (`cancel`, `late…`: right before Blave's cancel gets there):
    never put back, the other is."""
    c = taken_off(f"misread-stop-fired-{at}", 5, refuse=False, blave=8)
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=45000, qty=0.002)
    down, cancel, done = reads_empty(c), c.order._cancel_stops, []
    one, late_rows, rows = 2 if at in ("cancel", "late") else 8, "late" in at, []

    def go():
        done.append(1)
        other = next(s["id"] for s in fake.stops(c.sx, K1) if int(float(s["closePiece"])) != one)
        change(c, other, triggerStatus=9)
        fake.update(c.sx, lambda st: st["marks"].update(BTC=44000.0))
        fake.fire(c.sx, K1)
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
        change(c, other, triggerStatus=0)
        if late_rows:
            rows.extend(fake.read(c.sx)["accounts"][K1]["events"])
            fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))

    def late(*a):
        if not at.startswith("before") and not done:
            go()
        return cancel(*a)
    c.order._cancel_stops = late
    there = c.order._may_be_there
    if not at.startswith("before"):
        c.order._may_be_there = lambda *a: False   # they are taken off by the version before: misread_stops_back, off

    def rounds(n):
        for _ in range(n):
            c.off += 9
            pass_(c)
    down[0] = True
    rounds(1)
    if at.startswith("before"):
        go()
    rounds(3 if late_rows else 15)
    down[0], c.order._may_be_there = False, there
    rounds(5)
    c.check(one not in stop_sizes(c), "  not while what closed is not known", stop_sizes(c))
    if late_rows:   # its closing row is listed only now
        fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[*rows, *st["accounts"][K1]["events"]]))
    rounds(20)
    c.check(done and stop_sizes(c) == [10 - one] and c.legs() == {"long": 13 - one}, "the other is back, the one that fired is not",
            (stop_sizes(c), c.legs()))
    c.set_target(0)
    rounds(6)
    c.check(c.legs() == {"long": 5 if one == 8 else 3} and not c.un.load(), "Blave is out, the rest stays", (c.legs(), c.un.load()))
    return c.out, c.ws


def misread_unread(paused, seconds):
    """The same with a stop CoinW does not list: (paused) one short read, right for an hour, one more; or `seconds` on end."""
    c, _ = seen_unread(f"misread-unread-{paused}-{seconds}", 8)
    down = reads_empty(c)
    if paused:
        c.guard.trip_halt("test", source="test")
    for _ in range(1 if seconds else 2):
        down[0] = True
        quiet(c, seconds or 10)
        down[0] = False
        c.off += 3600 if not seconds else 0
        quiet(c, 60)
    c.check(c.order.fired_qty(SYM, "long") == 0 and c.legs() == {"long": 13} and c.book() == 8 and len(fake.stops(c.sx, K1)) == 1,
            "it was there all along: nothing is off the book", (c.order.fired_qty(SYM, "long"), c.legs(), c.book()))
    c.set_target(0)
    if paused:
        c.guard.clear_halt("test")
    for _ in range(4):
        c.settle(4)
        for pid in list(c.un.load()):
            c.un.resolve(SYM, 0, park_id=pid)
    c.check(c.legs() == {"long": 5} and c.book() == 0, "the exit sells Blave's 8", (c.legs(), c.book()))
    return c.out, c.ws


def misread_asked(paused, judged=False):
    """A close-all's question is open and the account reads empty for a minute and a half: nothing is off the book for it. judged: Blave
    may have the answer from CoinW meanwhile."""
    c = unjudged(with_stop(f"misread-asked-{paused}-{judged}", 0, 8), judged)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    pass_(c)
    down = reads_empty(c)
    close_all_(c)
    if not paused:
        c.guard.clear_halt("test")
    c.settle(2)
    down[0] = True
    quiet(c, 100)
    down[0] = False
    c.settle(2)
    if c.un.load() or not judged:
        c.un.resolve(SYM, 0)
    quiet(c, 200)
    c.check(c.legs() == {"long": 8} and c.book() == 8 and not took_off(c), "Blave's 8 are there and on its book, none bought again", (c.legs(), c.book()))
    if paused:
        c.guard.clear_halt("test")
    c.set_target(0)
    quiet(c, 60)
    c.check(c.legs() == {} and c.book() == 0, "the exit sells them", (c.legs(), c.book()))
    return c.out, c.ws


def misread_asked_over(started):
    """Blave 8 and the user 5, all 8 in question. The user closes 6, the account reads empty for minutes, so the question goes
    with the position; it is listed again. They close 6 more: 1 is left, theirs. The exit asks again and they say 0."""
    c = with_stop(f"misread-asked-over-{started}", 5, 8)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    pass_(c)
    down = reads_empty(c)
    close_all_(c)
    fake.manual(c.sx, K1, "long", -6)
    quiet(c, 100)
    down[0] = True
    quiet(c, 150)
    c.check(not c.un.load(), "the question went with the position", c.un.load())
    down[0] = False
    c.settle(1)
    fake.manual(c.sx, K1, "long", -6)
    n = len(c.sent(CLOSE))
    if not started:
        quiet(c, 200)
    started_out(c)
    c.check(c.legs() == {"long": 1} and len(c.sent(CLOSE)) == n and c.book() == 0, "the user's 1 stays", (c.legs(), c.sent(CLOSE)[n:], c.book()))
    return c.out, c.ws


def misread_asked_opened(by):
    """Blave's 8 are closed by a stop nobody can read, the user's 5 are left. Paused, they open 3; the account reads empty for
    minutes and the question goes with the position. It is back, they close `by`, start, and say 8: the rest is theirs."""
    c, _ = seen_unread(f"misread-asked-opened-{by}", 8)
    down = reads_empty(c)
    fire(c)
    plan_rows(c)
    pass_(c)
    close_all_(c)
    quiet(c, 200)
    fake.manual(c.sx, K1, "long", 3, lev=5)
    pass_(c)
    down[0] = True
    quiet(c, 150)
    c.check(c.un.load(), "minutes: it may be the read, the question stays", c.un.load())
    quiet(c, 600)
    c.check(c.legs() == {"long": 8} and not c.un.load(), "the question went with the position", (c.legs(), c.un.load()))
    down[0] = False
    c.settle(1)
    if by:
        fake.manual(c.sx, K1, "long", -by)
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.guard.clear_halt("test")
    quiet(c, 60)
    c.check(c.un.load(), "the exit asks again", (c.un.load(), c.sent(CLOSE)[n:]))
    started_out(c, 8)
    c.check(c.legs() == {"long": 8 - by} and len(c.sent(CLOSE)) == n and c.book() == 0, "all of theirs stays", (c.legs(), c.sent(CLOSE)[n:], c.book()))
    return c.out, c.ws


def later_judged(named=False):
    """later_question with CoinW's rows to go by. A close-all asks about the one not listed: they answer that it closed nothing; that the old one did not is known by
    itself two minutes after it went. Blave buys 8 again and has two stops of 8 it never sees listed. Both
    fire, CoinW does not say it was a stop: 8 of the user's went. The exit asks about all 16 and sells nothing; told 16, Blave tells them of theirs.
    named: CoinW does say so, and Blave does not look at its stops for three minutes: nothing to ask, they are told."""
    c, old = two_stops(f"later-judged-{named}", 5)
    tells(c)
    change(c, old, triggerStatus=2)
    pass_(c)
    close_all_(c)
    unlisted_first(c)
    quiet(c, 200)
    close_all_(c)
    quiet(c, 200)
    c.check(not c.un.load() and c.legs() == {"long": 5} and c.book() == 0, "pressed again: the old one went over two minutes before and did not fire: all 8 go, nothing to ask", (c.un.load(), c.legs(), c.book()))
    fake.manual(c.sx, K1, "long", 6, lev=5)
    pass_(c)
    c.guard.clear_halt("test")
    pass_(c)
    c.check(c.legs() == {"long": 19} and stop_sizes(c) == [8, 8], "two stops of Blave's", (c.legs(), stop_sizes(c)))
    fire(c)
    if not named:
        plan_rows(c)
        pass_(c)
    quiet(c, 200)
    n = len(c.sent(CLOSE))
    c.set_target(0)
    quiet(c, 60)
    asks = [r["ask"] for r in c.un.load().values()]
    c.check([(a["stop_case"], a["qty"]) for a in asks] == ([] if named else [("shrunk", "0.016 BTC")]), "nothing to ask" if named else "the exit asks about all 16", asks)
    c.check(named or [r for r in json.load(open("manager/order_errors.json")) if r.get("kind") == "order_unconfirmed" and "0.016 BTC" in json.dumps(r)], "  and they are told so")
    for pid in list(c.un.load()):
        c.un.resolve(SYM, 0.016, park_id=pid)
    for _ in range(4):
        quiet(c, 60)
    c.check([t for t in c.told if t[0] == "took_yours"] and c.legs() == {"long": 3} and len(c.sent(CLOSE)) == n and c.book() == 0, "told of theirs, none of the rest is sold",
            (c.told, c.legs(), c.sent(CLOSE)[n:], c.book()))
    return c.out, c.ws


def both_late(due, how):
    """Blave 8 beside the user's 10. fired: its stop closes 8, and for 260 s the position and what closed are both listed as before; the exit is due `due` seconds after. By what is
    listed it did not fire, but the price was there: asked, nothing sold, until it is listed; then nothing is left to sell. off: they took the stop off in the app, the price
    stays away: all 8 go. near: … the price is within 2% of it since; dark: … the past prices do not read: asked. early: … it was near four minutes before it was
    last listed: asked too, then all 8 go (the list itself may be that late: asked once more often rather than not; it was `all 8 go` while the list was taken at its word). long_ago: … six minutes before: all 8 go. old: … and the exit comes
    ten hours later: all 8 go, by the bars of an hour. back: fired, and the signal comes back while they are asked. changed: off, while it was being changed to a price that is near: asked."""
    c = with_stop(f"both-late-{due}-{how}", 10, 8)
    tells(c)
    passes(c, 1)
    bars, was = [], {}
    if how in ("early", "long_ago"):
        fake.update(c.sx, lambda st: st.setdefault("traded", []).append(["BTC", int(time.time() * 1000), 50100.0]))
        passes(c, 8 if how == "early" else 13)
    if how == "changed":
        doc = c.order._load(c.order.TPSL_DIR, pid := c.order._names(c.order.TPSL_DIR)[0])
        doc["stops"][0]["to"] = {**{k: doc["stops"][0][k] for k in ("kind", "n", "tp")}, "sl": "59500"}
        c.order._save(c.order.TPSL_DIR, pid, doc)
    if how in ("fired", "back"):
        a = json.loads(json.dumps(fake.read(c.sx)["accounts"][K1]))
        was.update(until=time.time() + (400 if how == "back" else 260), legs=a["legs"], events=a["events"])
        fire(c)
    else:
        fake.update(c.sx, lambda st: st["accounts"][K1].update(stops=[]))
    if how == "near":
        fake.update(c.sx, lambda st: st.setdefault("traded", []).append(["BTC", int(time.time() * 1000) + 1000, 50900.0]))
    inner, at = fake.answer, time.time()

    def answer(st, m, p, q, a):
        if p.endswith("/klines"):
            bars.append((int(q["granularity"]), int(q["limit"])))
            if how == "dark":
                return {"code": 500, "msg": "busy"}
        if m == "GET" and was and time.time() < was["until"] and p.startswith("/v1/perpum/positions"):
            a = {**a, "legs": was["legs"], "events": was["events"]}
        return inner(st, m, p, q, a)
    fake.answer = answer
    while time.time() - at < due - 35:
        passes(c, 1, each=15)
    c.off += max(0, due - (time.time() - at))
    c.check(not bars, "no past price is read before a close is due", bars)
    c.set_target(0)
    passes(c, 2, each=12)
    ask = how in ("fired", "back", "near", "dark", "changed", "early")
    c.check(len(c.sent(CLOSE)) == (not ask) and c.legs() == {"long": 10 if not ask or was else 18}, "asked, nothing sold" if ask else "all 8 of Blave's go", (c.legs(), c.sent(CLOSE), bars))
    c.check(not ask or [r["ask"]["qty"] for r in c.un.load().values()] == ["0.008 BTC"], "  about the 8", c.un.load())
    c.check(how != "old" or {g for g, _ in bars} == {3}, "  by the hour", bars)
    if how == "back":
        c.set_target(480)
        passes(c, 3)
        c.check(len(c.un.load()) == 1 and not c.told and len(c.sent(OPEN)) == 1, "the signal is back: it is still asked, not said to be taken off, nothing bought", (c.un.load(), c.told, c.sent(OPEN)))
        c.set_target(0)
        passes(c, 1)
    n = len(bars)
    c.check([x[0] for x in c.told] == (["no_stop_by_user"] if how in ("early", "long_ago", "old") else []), "  told that they took the stop off, once, where it is known; else nothing", c.told)
    passes(c, 12)
    if was:
        c.check(not c.un.load() and c.legs() == {"long": 10} and c.book() == 0 and not c.sent(CLOSE), "listed: nothing to answer any more, nothing sold", (c.un.load(), c.legs(), c.book(), c.sent(CLOSE)))
    elif ask:
        c.check(c.un.load() and c.legs() == {"long": 18} and len(bars) == n, "it stands until they answer, and no price is asked again", (c.un.load(), c.legs(), bars[n:]))
        for pid in list(c.un.load()):
            c.un.resolve(SYM, 0, park_id=pid)
        passes(c, 4)
        c.check(c.legs() == {"long": 10} and c.book() == 0 and len(c.sent(CLOSE)) == 1, "it closed nothing: all 8 go", (c.legs(), c.book(), c.sent(CLOSE)))
    return c.out, c.ws


def list_late(late, took, due, limit=False):
    """Blave 8 beside the user's 10. Its stop closes 8 and CoinW's list of stops shows it for `late` seconds more, the position and what closed as before for `took`; the exit is due `due`
    seconds after it closed. Asked, nothing sold, until it is listed. limit, a KNOWN LIMIT: the user has moved it next to the price and Blave has not read that by the time it closes:
    by the price Blave knows none came near, and that is all there is to see of it."""
    c = with_stop(f"list-late-{late}-{limit}", 10, 8)
    tells(c)
    passes(c, 10)
    if limit:
        change(c, fake.stops(c.sx, K1)[0]["id"], stopLossPrice=59500)
    a, t0 = json.loads(json.dumps(fake.read(c.sx)["accounts"][K1])), time.time()
    old, inner = {**a, "stops": [{**x, "stopLossPrice": 50000} for x in a["stops"]]}, fake.answer
    if limit:
        fake.update(c.sx, lambda st: st["marks"].update(BTC=59400.0))
        fake.fire(c.sx, K1)
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
    else:
        fire(c)

    def answer(st, m, p, q, a):
        if m == "GET" and time.time() - t0 < took and p.startswith("/v1/perpum/positions"):
            a = {**a, "legs": old["legs"], "events": old["events"]}
        if (m, p) == ("GET", "/v1/perpum/TPSL") and time.time() - t0 < late:
            a = {**a, "stops": old["stops"]}
        return inner(st, m, p, q, a)
    fake.answer = answer
    while time.time() - t0 < due - 20:
        passes(c, 1, each=15)
    c.off += max(0, due - (time.time() - t0))
    c.set_target(0)
    passes(c, 2, each=12)
    c.check(not c.sent(CLOSE) and c.legs() == {"long": 10} and [r["ask"]["qty"] for r in c.un.load().values()] == ["0.008 BTC"], "asked, nothing sold", (c.legs(), c.sent(CLOSE), c.un.load()))
    while time.time() - t0 < took + 60:
        passes(c, 1)
    passes(c, 3)
    c.check(not c.un.load() and c.legs() == {"long": 10} and c.book() == 0 and not c.sent(CLOSE), "listed: nothing to answer any more, nothing sold", (c.un.load(), c.legs(), c.book(), c.sent(CLOSE)))
    return c.out, c.ws


def list_empty_over():
    """All of Blave's position is closed, the history has no row of that, its stop is listed on, and the user opens one of their own: with that one listed the first is known to be over.
    Its stop goes (shuffled_54: else it holds every exit back)."""
    c = with_stop("list-empty-over", 0, 8)
    tells(c)
    passes(c, 2)
    old = fake.stops(c.sx, K1)[0]["id"]
    fake.manual(c.sx, K1, "long", -8)
    fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[e for e in st["accounts"][K1]["events"] if e["status"] == "open"]))
    change(c, old, triggerStatus=0)
    passes(c, 3)
    c.check([s["id"] for s in fake.stops(c.sx, K1)] == [old] and c.book() == 8, "nothing says that it is over: it stays", (fake.stops(c.sx, K1), c.book()))
    fake.manual(c.sx, K1, "long", 5, lev=5)
    passes(c, 2)
    c.check(not fake.stops(c.sx, K1), "another is listed: its stop is off", fake.stops(c.sx, K1))
    return c.out, c.ws


def list_empty(how):
    """The account lists no position though all is there, Blave 8 beside the user's 5. short, paused: for three minutes; the stops stay on. dark: for half an hour, and the history
    does not read: they stay. bare: … and the history has no row at all: they stay. long: the history says that it is not over: they stay for ten minutes, and until the book follows and they are told. unseen, unseen_paused: dark, and CoinW took
    its stop off: they are told that there may be none, once."""
    c = with_stop(f"list-empty-{how}", 5, 8)
    tells(c)
    passes(c, 2)
    if how.endswith("paused"):
        c.guard.trip_halt("test", source="test")
    down, inner = reads_empty(c), fake.answer
    dark = how == "dark" or how.startswith("unseen")

    def answer(st, m, p, q, a):
        if m == "GET" and "positions/history" in p and down[0] and (dark or how == "bare"):
            return {"code": 500, "msg": "busy"} if dark else {**inner(st, m, p, q, a), "data": {"rows": [], "total": 0}}
        return inner(st, m, p, q, a)
    fake.answer = answer
    if how.startswith("unseen"):
        change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    down[0], at, log = True, time.time(), []
    while time.time() - at < {"short": 180, "paused": 180, "bare": 180}.get(how, 1800):
        passes(c, 1)
        c.vw.tell_missing_stops()
        log.append((int(time.time() - at), stop_sizes(c), c.vw.book_stop_qty(SYM, "long", unknown=False), len(c.told), len(took_off(c))))
    if how == "long":
        c.check(all(s for at, s, *_ in log if at < 600) and log[-1][2:] == (0, 0, 1) and next(r[0] for r in log if r[4]) - max(r[0] for r in log if r[1]) < 60 and log[-1][1] == [],
                "on for ten minutes, and they are told as it goes", log)
        return c.out, c.ws
    c.check(stop_sizes(c) == ([] if how.startswith("unseen") else [8]) and c.book() == 8 and not took_off(c), "its stop stays on" if not how.startswith("unseen") else "the book stays", log)
    c.check([t[0] for t in c.told] == (["missing"] if how.startswith("unseen") else []) and (not c.told or c.told[0][-1] == "unsure"), "told that there may be none" if how.startswith("unseen") else "nothing to tell", (c.told, log))
    c.check(all(t[4] == (how.endswith("paused") or None) for t in c.told), "  and, orders held, that it is placed after Start Trading", c.told)
    down[0] = False
    passes(c, 6)
    c.guard.clear_halt("test")
    passes(c, 4)
    c.check(stop_sizes(c) == ([] if how.startswith("unseen") else [8]) and c.legs() == {"long": 13} and c.book() == 8, "it is there again", (stop_sizes(c), c.legs(), c.book(), c.told))
    c.check([t[0] for t in c.told] == {"unseen": ["missing", "no_stop_by_user"], "unseen_paused": ["missing", "no_stop_by_user"]}.get(how, []), "  told now that it is gone, once" if how.startswith("unseen") else "  and nothing more", c.told)
    if how == "unseen":   # what the notice says to do
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
        c.check(stop_sizes(c) == [8], "  and the agent can put one on", stop_sizes(c))
    c.set_target(0)
    passes(c, 3)
    c.check(c.legs() == {"long": 5} and not stop_sizes(c) and c.book() == 0, "the exit closes Blave's 8", (c.legs(), stop_sizes(c), c.book(), c.un.load()))
    return c.out, c.ws


def list_blank(act, n):
    """CoinW's list of stops answers with none for n rounds, though Blave's of 8 stands beside the user's 5, and `act` falls in the last of them (none: nothing; one more round
    is without it). The stop is known all along: what is to go goes, what is to stand stands once, and what triggers after it closes Blave's part, no more. restart: another
    process from there on. entry: the signal adds 2. app: they took it off, it is no fault of the list. halt: orders are held all along."""
    c = with_stop(f"list-blank-{act}-{n}", 5, 8)
    tells(c)
    passes(c, 2)
    inner, blank, old = fake.answer, [True], fake.stops(c.sx, K1)[0]["id"]
    fake.answer = lambda st, m, p, q, a: {**inner(st, m, p, q, a), "data": []} if blank[0] and (m, p) == ("GET", "/v1/perpum/TPSL") else inner(st, m, p, q, a)
    if act == "halt":
        c.guard.trip_halt("test", source="test")
    if act == "app":
        change(c, old, triggerStatus=2)
    log, left = [], lambda: c.legs().get("long", 0) - 5   # Blave's, on the account

    def rounds(k):
        for _ in range(k):
            passes(c, 1)
            c.vw.tell_missing_stops()
            log.append((stop_sizes(c), c.legs(), [t[:2] for t in c.told], len(c.un.load())))
            c.check(sum(stop_sizes(c)) <= max(8, left()) and (left() or not stop_sizes(c)), "no more stands than is Blave's", log)
    rounds(n - 1)
    if act == "restart":
        for x in (c.order._seen, c.order._absent, c.order._there, c.order._begun, c.order._changing):
            x.clear()
    if act in ("exit", "reduce", "entry"):
        c.set_target({"exit": 0, "reduce": 180, "entry": 600}[act])
    if act == "all":
        c.check(close_all_(c) is True, "close-all is done", c.errors())
    if act == "price":
        for _ in range(6):   # as the agent is told to: the same again in a minute
            try:
                c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
                break
            except c.order.ProtectionFailed as e:
                log.append(str(e))
                rounds(2)
    rounds(1)
    want = {"exit": 0, "all": 0, "reduce": 3, "entry": 10}.get(act, 8)
    c.check(left() == want and not c.un.load(), "the close goes at once, all of Blave's and no more; nothing is asked", (log, c.un.load(), c.sent(CLOSE)))
    rounds(1)
    blank[0] = False
    rounds(max(4, 12 - n) if act == "app" else 4)
    if act == "halt":
        c.guard.clear_halt("test")
        rounds(2)
    c.check(stop_sizes(c) == ([want] if want and act != "app" else []) and left() == want and c.book() == want, "listed again: one stands, for Blave's part", (log, fake.stops(c.sx, K1), c.book()))
    if want and act != "app":
        s = fake.stops(c.sx, K1)[0]
        c.check(float(s["stopLossPrice"]) == (51000 if act == "price" else 50000) and (s["id"] == old or act in ("price", "reduce")), "  at its price, the one that was there", s)
    c.set_target(0)
    rounds(3)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not stop_sizes(c) and not c.un.load(), "the exit: theirs stay, and no stop is left there", (log, c.un.load()))
    off, back, maybe = ("no_stop_by_user", "cancelled"), ("restored", None), ("missing", None)
    late = [] if n < 12 or act == "halt" else [off]   # five minutes without any: taken for off, as when they do it
    c.check([t[:2] for t in c.told] == ([off] if act == "app" else late + {"reduce": [maybe, back], "price": [maybe, back], "exit": [], "all": []}.get(act, [*late * (act == "entry"), *[back] * len(late)])),
            "  told when none may stand, and when it is back", (c.told, log))
    return c.out, c.ws


def started_then_fires(case):
    """CoinW refuses a close-all's close of Blave's 8, the user starts, and Blave's stop fires at once: not taken for closed by hand, nothing is
    bought back while the signal is still the same, and the exit leaves the user's 5. unswept: Blave does not look at its stops meanwhile. unread:
    CoinW's lists cannot be read for three minutes. paused: … and it fires before the start."""
    c, inner, how = with_stop(f"started-then-fires-{case}", 5, 8), fake.answer, ["refused"]

    def answer(st, m, p, q, a):
        if how[0] == "refused" and (m, p) == ("DELETE", "/v1/perpum/positions"):
            return {"code": 9111, "msg": "paused"}
        if how[0] == "unread" and m == "GET" and p in ("/v1/perpum/positions/history", "/v1/perpum/TPSL", "/v1/perpum/orders/history"):
            return {"code": 500, "msg": "busy"}
        return inner(st, m, p, q, a)
    fake.answer = answer
    close_all_(c)
    how[0] = None
    c.off += 30
    pass_(c)
    if case != "paused":
        c.guard.clear_halt("test")
    pass_(c)
    fire(c)
    n, how[0] = len(c.sent(OPEN)), "unread" if case in ("unread", "paused") else None
    for _ in range(18):
        c.off += 9
        c.settle(1) if case == "unswept" else pass_(c)
    how[0] = None
    if case == "paused":
        c.guard.clear_halt("test")
    passes(c, 18, 9)
    c.check(len(c.sent(OPEN)) == n and c.legs() == {"long": 5} and c.vw.book_stop_qty(SYM, "long") == 0, "nothing is bought back", (c.legs(), c.vw.book_stop_qty(SYM, "long")))
    c.set_target(0)
    passes(c, 6, 9)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load(), "  the exit leaves the user's 5", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def later_question(first):
    """After a close-all that left Blave's lots there, the stop nobody can read closes Blave's 8 while the user opens more of
    their own: less was closed by hand than it looks like. It is asked at the exit, and all of theirs stays. first: the
    close-all had left a question of its own; else CoinW had refused its close."""
    if first:
        c, old = two_stops(f"later-question-{first}", 5)
        unjudged(c)
        change(c, old, triggerStatus=2)
        pass_(c)
        close_all_(c)
        unlisted_first(c)   # nothing closed; pressed again:
        close_all_(c)
        # 3 of the 8 were in no question and are sold; the stop takes 3 of the user's too, and Blave buys 3 while its signal
        # is on: its exit sells those, the user's 11 stay
        gone, theirs = 5, 11
    else:
        c, _ = seen_unread(f"later-question-{first}", 8)
        inner = fake.answer
        fake.answer = lambda st, method, path, q, acct: {"code": 9111, "msg": "paused"} if (method, path) == (
            "DELETE", "/v1/perpum/positions") else inner(st, method, path, q, acct)
        close_all_(c)
        fake.answer = inner
        gone, theirs = 8, 8
    c.check(c.book() == gone, "the close-all left it", (c.book(), c.legs(), c.un.load()))
    if first:
        quiet(c, 200)
        fake.manual(c.sx, K1, "long", 6, lev=5)
        pass_(c)
        c.guard.clear_halt("test")   # its signal is still on
        pass_(c)
    fire(c)
    plan_rows(c)
    pass_(c)
    if first:
        quiet(c, 200)
    fake.manual(c.sx, K1, "long", 3, lev=5)
    pass_(c)
    n, asked = len(c.sent(CLOSE)), []

    def answers():
        for pid, r in list(c.un.load().items()):
            asked.append(r["ask"]["stop_case"])
            c.un.resolve(SYM, 0 if r["ask"]["stop_case"] == "gone" else 0.008, park_id=pid)
    answers()
    quiet(c, 200)
    c.set_target(0)
    c.guard.clear_halt("test")
    for _ in range(8):
        quiet(c, 60)
        answers()
    c.check(asked == ["gone"] * first + ["shrunk"], "the exit asks about the one that closed", asked)
    c.check(c.legs() == {"long": theirs} and sum(r["body"]["closeNum"] for r in c.sent(CLOSE)[n:]) == 3 * first and c.book() == 0, "all of theirs stays",
            (c.legs(), c.sent(CLOSE)[n:], c.book()))
    return c.out, c.ws


def rebought(over):
    """Close all left a question about Blave's 8, the user closed some of theirs, trading is on again and Blave's 8 are known to
    be gone: by the answer, or (over) with the position. What it buys next is its own, and its exit sells all of that."""
    c = unjudged(with_stop(f"rebought-{over}", 13, 8))
    if over:
        change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    else:
        fire(c)
        plan_rows(c)
    pass_(c)
    close_all_(c)
    pass_(c)
    fake.manual(c.sx, K1, "long", -7)
    pass_(c)
    c.guard.clear_halt("test")
    quiet(c, 60)
    if over:
        fake.manual(c.sx, K1, "long", -14)
        quiet(c, 250)
    else:
        for pid in list(c.un.load()):
            c.un.resolve(SYM, 0.008, park_id=pid)
    left = 0 if over else 6
    c.set_target(600)
    quiet(c, 60)
    c.check(c.legs() == {"long": left + 2}, "its signal went from 8 to 10: 2 more, the 8 are not bought back", (c.legs(), c.book(), c.un.load()))
    c.set_target(0)
    quiet(c, 120)
    c.check(c.legs() == ({"long": left} if left else {}) and c.book() == 0 and not c.un.load(), "its exit sells them all, theirs stay",
            (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def press_again(style, halted_round=False, during=False):
    """Close all left a question about Blave's 8; the user closes the whole position in the app and starts again, Blave buys, and
    close all is pressed at once, or with a TWAP or a chase half way: what it bought is Blave's and goes. halted_round: a round
    runs under the new HALT before the press reads. during: they start it first and close it while the entry waits for them."""
    c = with_stop(f"press-again-{style}-{halted_round}-{during}", 4, 8)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    pass_(c)
    close_all_(c)
    pass_(c)
    c.check(c.legs() == {"long": 12} and c.un.load(), "asked about, all of it left", (c.legs(), c.un.load()))
    if not during:
        fake.manual(c.sx, K1, "long", -12)
        quiet(c, 250)
        c.check(not c.un.load(), "the question went with the position", c.un.load())
    c.guard.clear_halt("test")
    c.ex._CHASE_TIMEOUT_S, n = 10 ** 6, len(c.sent(OPEN))   # the test's clock moves with every sleep
    c.set_target(1200, {"type": style, **({"duration_min": 60} if style == "twap" else {})})
    c.round()
    if style == "market":
        c.wait()
    else:
        during or c.check(until(lambda: resting(c) if style == "chase" else len(c.sent(OPEN)) > n), "the first order is out", c.sent(OPEN)[n:])
    if style == "chase":
        fake.fill(c.sx, K1, 3)
    if during:
        fake.manual(c.sx, K1, "long", -c.legs()["long"])
        for _ in range(during):
            c.off += 10
            c.round()
            c.vw.resize_protection()
    c.check(c.legs(), "Blave is in again", (c.legs(), c.sent(OPEN)[n:]))
    if halted_round or style != "market":   # an execution under way ends first, and what it filled is in the book: the press waits for that
        c.guard.trip_halt("close-all", source="test")
        for i in list(c.ex._inflight.values()):
            i["stop"].set()
        c.wait()
    if halted_round:
        c.off += 5
        c.round()
        c.vw.resize_protection()
    held = c.legs()
    close_all_(c)
    c.check(not c.legs(), "all of it is closed", (held, c.legs(), c.book(), [s["body"] for s in c.sent(CLOSE)]))
    quiet(c, 200)
    c.check(not c.legs() and c.book() == 0, "  and stays so", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def press_again_asked():
    """press_again, and the new position's stop ends in question as well: the second close all goes by what it noted itself. The
    user has 1 beside it (4 the first time) and closes 6 more: they keep the 1."""
    c = with_stop("press-again-asked", 4, 8)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    pass_(c)
    close_all_(c)
    pass_(c)
    fake.manual(c.sx, K1, "long", -12)
    quiet(c, 250)
    c.guard.clear_halt("test")
    c.set_target(1200)
    c.settle(1)
    fake.manual(c.sx, K1, "long", 1, lev=5)
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    c.check(c.legs() == {"long": 13} and stop_sizes(c) == [12], "in again with its stop, 1 of theirs beside it", (c.legs(), stop_sizes(c)))
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    close_all_(c)   # no round since it bought
    c.check(c.legs() == {"long": 13} and c.un.load(), "asked about again", (c.legs(), c.un.load()))
    fake.manual(c.sx, K1, "long", -6)
    c.un.resolve(SYM, 0)
    close_all_(c)
    quiet(c, 200)
    c.check(c.legs() == {"long": 1} and c.book() == 0, "theirs stays, all of Blave's goes", (c.legs(), c.book(), [s["body"] for s in c.sent(CLOSE)]))
    return c.out, c.ws


def press_again_soon(at, opens, rounds):
    """press_again, and close all is pressed once more `at` seconds after the position ended, before that is written down. The
    user has opened `opens` of their own by then: the press after Blave bought leaves them that."""
    c = with_stop(f"press-again-soon-{at}-{opens}-{rounds}", 4, 8)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    pass_(c)
    close_all_(c)
    pass_(c)
    fake.manual(c.sx, K1, "long", -12)
    pass_(c)
    c.off += at
    if opens:
        fake.manual(c.sx, K1, "long", opens, lev=5)
    if rounds:
        pass_(c)
    close_all_(c)
    c.check(c.legs() == ({"long": opens} if opens else {}), "theirs is left alone", c.legs())
    quiet(c, 250)
    c.guard.clear_halt("test")
    c.set_target(1200)
    c.settle(1)
    held = c.legs()
    close_all_(c)
    c.check(held.get("long") == opens + 12 and c.legs() == ({"long": opens} if opens else {}), "what Blave bought goes, theirs stays", (held, c.legs(), c.book()))
    return c.out, c.ws


def press_again_then_less():
    """press_again, the user has opened 5 of their own by then, and closes 3 ten seconds after Blave bought: whose went is not told
    apart, so the book stays and they are asked to look, once. The exit goes by the book."""
    c = with_stop("press-again-then-less", 4, 8)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    pass_(c)
    close_all_(c)
    pass_(c)
    fake.manual(c.sx, K1, "long", -12)
    quiet(c, 250)
    fake.manual(c.sx, K1, "long", 5, lev=5)
    c.guard.clear_halt("test")
    c.set_target(1200)
    c.settle(1)
    c.check(c.legs() == {"long": 17} and "BTCUSDT" in {r["symbol"] for r in c.pf._load_hand_close()[0].values()}, "in again beside theirs, what the close-all left is still watched", (c.legs(), c.pf._load_hand_close()))
    n = len(json.load(open("manager/order_errors.json")))
    c.off += 9
    fake.manual(c.sx, K1, "long", -3)
    quiet(c, 200)
    said = lambda: [e["kind"] for e in json.load(open("manager/order_errors.json"))[n:] if str(e.get("kind")).startswith("ledger_")]   # noqa: E731
    c.check(c.vw.book_stop_qty(SYM, "long") == 0.012 and said() == ["ledger_short_unsure"], "the book stays, they are asked to look, once", (c.vw.book_stop_qty(SYM, "long"), c.book(), said(), c.legs()))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 2} and c.book() == 0 and said() == ["ledger_short_unsure"], "  the exit goes by the book", (c.legs(), c.book(), said()))
    return c.out, c.ws


def misread_after_one_over(live=False):
    """An earlier position of the same book went with Blave's 8. In the next one Blave has 6 and the user 5, all 6 in question at a
    close-all; the account reads empty for minutes and shows it again. The user closes 3: Blave's, by what the close-all noted, so 3 are
    left to sell and the user's 5 stay. live: started before it reads empty."""
    c = with_stop(f"misread-after-one-over-{live}", 4, 8)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    pass_(c)
    fake.manual(c.sx, K1, "long", -12)
    quiet(c, 250)
    c.set_target(840)
    quiet(c, 60)
    fake.manual(c.sx, K1, "long", 5, lev=5)
    c.check(c.legs() == {"long": 11} and c.book() == 14, "6 bought beside the user's 5", (c.legs(), c.book()))
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    pass_(c)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    pass_(c)
    down = reads_empty(c)
    close_all_(c)
    pass_(c)
    c.check(c.legs() == {"long": 11} and c.un.load(), "asked about, all of it left", (c.legs(), c.un.load()))
    if live:
        c.guard.clear_halt("test")
        pass_(c)
    down[0] = True
    quiet(c, 150)
    c.check(c.un.load(), "minutes: it may be the read, the question stays", c.un.load())
    quiet(c, 600)
    c.check(not c.un.load(), "the question went with the position", c.un.load())
    down[0] = False
    pass_(c)
    fake.manual(c.sx, K1, "long", -3)
    quiet(c, 60)
    started_out(c)
    c.check(c.legs() == {"long": 5} and c.book() == 0, "Blave's 3 go, theirs stay", (c.legs(), c.book()))
    return c.out, c.ws


def misread_asked_cut(started):
    """Blave 8 and the user 5, all 8 in question. The user closes 3, the question goes with the misread position and is asked
    again at the exit: none by the stop, so 5 of Blave's are left to sell and the user's 5 stay."""
    c = with_stop(f"misread-asked-cut-{started}", 5, 8)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    pass_(c)
    down = reads_empty(c)
    close_all_(c)
    if started == "before":   # all of it live: started, closed by hand, misread
        c.guard.clear_halt("test")
        pass_(c)
        fake.manual(c.sx, K1, "long", -3)
        pass_(c)
    down[0] = True
    quiet(c, 150)
    c.check(c.un.load(), "minutes: it may be the read, the question stays", c.un.load())
    quiet(c, 600)
    c.check(not c.un.load(), "the question went with the position", c.un.load())
    down[0] = False
    c.settle(1)
    if started != "before":
        fake.manual(c.sx, K1, "long", -3)
    if not started:
        quiet(c, 200)
    started_out(c)
    c.check(c.legs() == {"long": 5} and c.book() == 0, "Blave's 5 go, theirs stay", (c.legs(), c.book()))
    return c.out, c.ws


def misread_unread_kept(seconds, listed):
    """Blave is out by close all (asked about it first, they answer that it did not fire), a stop of 8 it cannot read still stands on the user's 7. The account reads empty for so long,
    Blave is back in with 8 and that stop fires: the exit leaves the user's. listed: what closed is on a row."""
    c, _ = two_stops(f"misread-unread-kept-{seconds}-{listed}", 7)
    down = reads_empty(c)
    close_all_(c)
    unlisted_first(c)   # it did not fire; pressed again:
    close_all_(c)
    pass_(c)
    down[0] = True
    quiet(c, seconds)
    down[0] = False
    quiet(c, 60)
    c.check(c.legs() == {"long": 7} and c.book() == 0 and 8 in stop_sizes(c),
            "Blave is out, the unread stop stands", (c.legs(), c.book(), stop_sizes(c)))
    c.set_target(480)
    c.guard.clear_halt("test")
    quiet(c, 60)
    c.check(c.legs() == {"long": 15}, "Blave is in again", c.legs())
    fire(c)
    if not listed:
        late_rows(c)
    n = len(c.sent(CLOSE))
    c.check(c.legs() == {"long": 7}, "the stop closes 8", c.legs())
    quiet(c, 60)
    started_out(c, 8)
    c.check(c.legs() == {"long": 7} and len(c.sent(CLOSE)) == n and c.book() == 0, "the user's 7 stay", (c.legs(), c.sent(CLOSE)[n:], c.book()))
    return c.out, c.ws


def misread_stop_kept():
    """A stop Blave can see stays over one read without the position; it goes once the position is really over."""
    c = with_stop("misread-stop-kept", 0, 5)
    down = reads_empty(c)
    for _ in range(2):
        down[0] = True
        c.settle(1)
        down[0] = False
        quiet(c, 60)
    c.check(stop_sizes(c) == [5] and c.legs() == {"long": 5}, "read empty twice, right in between: the stop stands", stop_sizes(c))
    fake.manual(c.sx, K1, "long", -5)
    quiet(c, 60)
    c.check(not stop_sizes(c), "the position is over: the stop goes", stop_sizes(c))
    return c.out, c.ws


def larger_than_held():
    """An old stop of 5 fires while Blave holds 3 and the user 4: 3 of it come off Blave's book, 2 were the user's. What Blave buys back is
    closed by its exit, and the user's 2 stay."""
    c, old = two_stops("larger-than-held", 0)
    c.set_target(180)
    c.settle(2)
    fake.manual(c.sx, K1, "long", 4, lev=5)
    new = next(s["id"] for s in fake.stops(c.sx, K1) if s["id"] != old)
    change(c, new, triggerStatus=2)
    fire(c)
    c.settle(2)
    c.set_target(480)
    c.settle(2)
    c.check(c.legs() == {"long": 7}, "the user's 2, Blave's 5", c.legs())
    c.set_target(0)
    c.settle(3)
    if c.un.load():
        c.un.resolve(SYM, 0)
        c.settle(3)
    c.check(c.legs() == {"long": 2} and c.book() == 0, "all of Blave's 5 sold, the user's 2 there", (c.legs(), c.book()))
    return c.out, c.ws


def hears(c):
    """What the user is told a stop closed of theirs: (price, closed, theirs)."""
    c.took, tell = [], c.vw._protect_alert

    def alert(vid, sym, side, reason, change, err=None, **k):
        if reason == "took_yours":
            c.took.append((k["stop"]["price"], k["stop"]["stop_qty"], k["stop"]["qty"]))
            words = c.vw._protect_words(vid, sym, side, reason, change, stop=k["stop"])
            n, mine = k["stop"]["stop_qty"], k["stop"]["qty"]
            c.check((f"平掉的 {n} 都是你自己的部位。" if n == mine else f"平掉 {n}，其中 {mine} 是你自己的部位。") in words and words.startswith("🚨"), "  said in words", words)
        return tell(vid, sym, side, reason, change, err, **k)
    c.vw._protect_alert = alert


def took_yours(answered):
    """The old stop of 5 fires while Blave holds 3 beside the user's 4: they are told once that 2 of it were theirs, by what
    CoinW lists or by their own answer. One that closed Blave's only says nothing."""
    c, old = two_stops(f"took-yours-{answered}", 0)
    hears(c)
    c.set_target(180)
    c.settle(2)
    fake.manual(c.sx, K1, "long", 4, lev=5)
    change(c, next(s["id"] for s in fake.stops(c.sx, K1) if s["id"] != old), triggerStatus=2)
    fire(c)
    if answered:
        late_rows(c)
        c.settle(2)
        c.set_target(0)
        c.settle(3)
        c.check(len(c.un.load()) == 1 and not c.took, "asked about it", (c.un.load(), c.took))
        c.un.resolve(SYM, 0.005)
    quiet(c, 60)
    c.set_target(0)
    c.settle(3)
    quiet(c, 200)
    c.check(c.took == [("50,000", "0.005 BTC", "0.002 BTC")] and c.legs() == {"long": 2}, "told once: 5 closed, 2 of it theirs", (c.took, c.legs()))
    return c.out, c.ws


def took_none():
    c = with_stop("took-none", 4, 5)
    hears(c)
    fire(c)
    quiet(c, 60)
    c.set_target(0)
    c.settle(3)
    quiet(c, 60)
    c.check(not c.took and c.legs() == {"long": 4}, "the stop closed Blave's 5 only: nothing to say", (c.took, c.legs()))
    return c.out, c.ws


def took_flat():
    """Blave is out, and the one it never recognised closes 8 of the user's."""
    c, old = two_stops("took-flat", 10)
    hears(c)
    c.set_target(0)
    c.settle(3)
    unlisted_first(c)
    quiet(c, 200)
    c.check(stop_sizes(c) == [8] and c.legs() == {"long": 10}, "Blave is out, its own stop is off, the other stands", (stop_sizes(c), c.legs()))
    fire(c)
    for _ in range(3):
        quiet(c, 60)
    c.check(c.took == [("50,000", "0.008 BTC", "0.008 BTC")] and c.legs() == {"long": 2}, "told once: all 8 theirs", (c.took, c.legs(), c.un.load(), stop_sizes(c)))
    return c.out, c.ws


def next_stop(again, listed=True):
    """The user says the old one closed 5, all Blave had left; it was the new one (8) that fired. Blave is flat, buys 6
    `again` seconds later: that position gets its stop, CoinW having listed that close or not."""
    c, old = two_stops(f"next-stop-{again}-{listed}", 10)
    change(c, old, triggerStatus=2)
    c.set_target(0)
    c.settle(3)
    unlisted_first(c)
    fire(c)
    plan_rows(c) if listed else late_rows(c)
    c.un.resolve(SYM, 0.005)
    c.settle(2)
    c.check(c.legs() == {"long": 7} and c.book() == 0, "flat", (c.legs(), c.book()))
    quiet(c, again)
    c.set_target(360)
    c.settle(2)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
        got = "placed"
    except Exception as e:
        got = f"{type(e).__name__}: {e}"
    c.check(c.legs() == {"long": 13} and sorted(stop_sizes(c)) == [6] and "not sent again" not in got, "6 bought, a stop of 6 on them", (c.legs(), stop_sizes(c), got))
    return c.out, c.ws


def next_stop_at_once():
    return next_stop(0)


def next_stop_later():
    return next_stop(120)


def next_stop_unlisted():
    return next_stop(120, False)


def old_stop_kept(after=0):
    """Blave is out, its unread stop still stands, the user closes 8 of their own: that is no sign it fired, not even while
    CoinW does not list what closed (for `after` seconds, None = never). No second one goes beside it."""
    c, old = two_stops(f"old-stop-kept-{after}", 10)
    change(c, old, triggerStatus=2)
    c.set_target(0)
    c.settle(3)
    unlisted_first(c)
    if c.un.load():
        c.un.resolve(SYM, 0)
        c.settle(3)
    fake.manual(c.sx, K1, "long", -8)
    rows = fake.read(c.sx)["accounts"][K1]["events"]
    if after != 0:
        fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))
        quiet(c, 40 if after else 300)
        if after:
            fake.update(c.sx, lambda st: st["accounts"][K1].update(events=rows))
    quiet(c, 60)
    left = [bool(c.order._load(c.order.TPSL_DIR, i).get("sent")) for i in c.order._names(c.order.TPSL_DIR)]
    c.check(c.legs() == {"long": 2} and left == [True], "still taken to stand", (c.legs(), left))
    c.set_target(360)
    c.settle(2)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    except c.order.ProtectionFailed as e:
        c.check("not sent again" in str(e), "  the next position's is not sent: said", str(e))
    c.check(c.legs() == {"long": 8} and stop_sizes(c) == [8], "  only the old one there", (c.legs(), stop_sizes(c)))
    return c.out, c.ws


def old_stop_kept_late():
    return old_stop_kept(40)


def old_stop_kept_unlisted():
    return old_stop_kept(None)


def before_this_book():
    """The unread stop closes 8 of the user's after Blave is out; within the minute Blave buys 10 and exits: not asked about,
    all 10 are sold."""
    c, old = two_stops("before-this-book", 12)
    change(c, old, triggerStatus=2)
    c.set_target(0)
    c.settle(3)
    unlisted_first(c)
    if c.un.load():
        c.un.resolve(SYM, 0)
        c.settle(3)
    c.check(c.legs() == {"long": 12} and c.book() == 0, "Blave is out", (c.legs(), c.book()))
    fire(c)
    plan_rows(c)
    c.set_target(600)
    c.settle(2)
    c.check(c.legs() == {"long": 14}, "8 of the user's gone, 10 bought", c.legs())
    n = len(asks(c))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 4} and c.book() == 0 and len(asks(c)) == n, "10 sold, nothing asked", (c.legs(), c.book(), asks(c)[n:]))
    return c.out, c.ws


def close_all_short_read(empty=False):
    """Blave 8, the user 5, 3 closed by something: from its third read on close all reads 5 too few, or nothing at all.
    `False` or a question left: never a cleared book."""
    c, old = two_stops(f"close-all-short-read-{empty}", 5)
    fake.manual(c.sx, K1, "long", -3)
    inner, low, reads = fake.answer, [True], []

    def answer(st, method, path, q, acct):
        got = inner(st, method, path, q, acct)
        if low[0] and method == "GET" and path.startswith("/v1/perpum/positions") and "history" not in path:
            reads.append(path)
            if len(reads) >= 3:
                few = [{**r, "currentPiece": str(int(r["currentPiece"]) - 5)} for r in got["data"] if int(r["currentPiece"]) > 5]
                got = {**got, "data": [] if empty else few}
        return got
    fake.answer = answer
    from manager import flatten as fl
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    got = fl.flatten()
    low[0] = False
    closed = 10 - c.legs().get("long", 0)
    c.check(got is not True and c.book() == 8 - closed >= 3, "not said to be done, the book keeps what was not sold", (got, c.book(), c.legs(), c.un.load()))
    if empty:
        return c.out, c.ws
    c.check(c.legs() == {"long": 5} and len(c.un.load()) == 1, "5 sold, the 3 asked about", (c.legs(), c.un.load()))
    c.un.resolve(SYM, 0)
    rows = [(e.get("released"), e.get("filled")) for e in json.load(open("manager/order_errors.json")) if e.get("close_all")]
    c.check(c.book() == 3 and rows == [(True, False)], "the user says it did not fire: Blave's 3 may still be there, said", (c.book(), rows))
    return c.out, c.ws


def close_all_empty_read():
    return close_all_short_read(True)


def move_after_gone(how):
    """The user's 10 beside Blave's 8, or 13 where its stop covers 8 of them. The stop is gone and no round has looked since when the
    strategy moves it: none is ever placed over the user's, and a position whose stop was only taken off gets its new one."""
    c = with_stop(f"move-after-gone-{how}", 10, 8)
    if how == "part":
        c.set_target(780)
        c.round()
        c.wait()
        c.check(c.book() == 13 and stop_sizes(c) == [8], "bought more, the stop is not at its size yet", (c.book(), stop_sizes(c)))
    if how == "taken_off":
        change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    elif how == "between":   # it fires after Blave's part was read
        look = c.order._look_first
        c.order._look_first = lambda *a: (look(*a), fire(c))
    else:
        if how == "late":
            fake.update(c.sx, lambda st: st.update(lag_s=100))
        fire(c)
    at, said = time.time(), None
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    except c.order.ProtectionFailed as e:
        said = str(e)
    took, up = time.time() - at, stop_sizes(c)
    c.check(took < 30, "within half a minute", took)
    if how == "taken_off":
        c.check(up == [8] and said is None, "it had only been taken off: the new one stands", (up, said))
        return c.out, c.ws
    if how == "part":
        c.check(up == [5] and said is None, "8 of the 13 are gone: the new one covers the other 5", (up, said))
        return c.out, c.ws
    c.check(up == [] and said, "none is placed over the user's", (up, said))
    c.check(("not known yet" in said) == (how in ("late", "between")), "  and it says whether that is known", said)
    fake.update(c.sx, lambda st: st.update(lag_s=0))
    quiet(c, 120)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    except c.order.ProtectionFailed:
        pass
    c.check(stop_sizes(c) == [] and c.legs() == {"long": 10}, "nor later", (stop_sizes(c), c.legs()))
    return c.out, c.ws


def behind_list(how, user, px, reads):
    """Blave has just bought 2, beside `user` of theirs, and the position list CoinW gives the close is the one from before it for
    those of its `reads` (by number): Blave's 2 are closed all the same, and nothing of the user's."""
    c = Chain(f"behind-list-{how}-{user}-{px}-{reads}")
    fake.update(c.sx, lambda st: st["marks"].update(BTC=px))
    if user:
        fake.manual(c.sx, K1, "long", user, lev=5)
    quiet(c, 60)
    inner, before, n = fake.answer, json.dumps([r for r in c.acct.position_rows(c.env)]), [None]

    def answer(st, method, path, q, acct):
        got = inner(st, method, path, q, acct)
        if n[0] is not None and method == "GET" and path in ("/v1/perpum/positions", "/v1/perpum/positions/all"):
            n[0] += 1
            if n[0] in reads:
                return {**got, "data": json.loads(before)}
        return got
    fake.answer = answer
    c.set_target(2 * px / 1000 * 1.05, {"type": "market"})
    c.round()
    c.wait()
    c.check(c.legs() == {"long": user + 2} and c.book() == 2, "in", (c.legs(), c.book()))
    n[0] = 0
    if how == "exit":
        c.set_target(0)
        quiet(c, 90)   # a round's own read that was behind: the exit waits until it is not
    else:
        c.check(close_all_(c) is True, "the close-all is done")
    c.check(c.legs() == ({"long": user} if user else {}) and c.book() == 0, "Blave's 2 are closed, the user's are not", (c.legs(), c.book()))
    c.check(sum(int(r["body"]["closeNum"]) for r in c.sent(CLOSE)) == 2, "no more than that was sent", [r["body"] for r in c.sent(CLOSE)])
    return c.out, c.ws


BEHIND = {f"behind_list_{how}_{u}_{px}_{'_'.join(map(str, reads))}": (how, u, px, reads) for how in ("exit", "close_all") for u in (0, 1) for px in (60000.0, 6000.0)
          for reads in ((1,), (2,), (3,), (1, 2, 3, 4))}


def fired_then_short(n, twice, user):
    """Blave 8, its stop of 5 fires: 3 are left. The exit reads `n` of them on the account. Read once: the rest stays in the book and
    the next round, which reads right, closes it. Twice, 6 s apart: believed, the book is cleared."""
    c = with_stop(f"fired-then-short-{n}-{twice}-{user}", user, 5)
    stay(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    c.set_target(480)
    passes(c, 1) if user else c.settle()   # nobody else there: the next pass would put another stop up for all 8
    fire(c)
    c.check(c.legs() == {"long": user + 3} and c.book() == 8, "the stop took 5 of Blave's 8", (c.legs(), c.book()))
    if n == 0 and twice:   # nobody else is there, and they closed the 3 in the app: the zero is so
        fake.manual(c.sx, K1, "long", -3)
    real, reads, before = c.vw._held_base, [], len(c.sent(CLOSE))
    c.vw._zero_waits = lambda *a: False   # a symbol follow_account does not follow
    c.vw._held_base = lambda *a, **k: (reads.append(1), n / 1000)[1]
    c.set_target(0)
    for _ in range(3):   # the first may only learn what the stop closed
        reads or (c.round(), c.wait())
    if not twice:
        c.vw._held_base = real
    sent = lambda: [r["body"]["closeNum"] for r in c.sent(CLOSE)[before:]]   # noqa: E731
    first = [] if n == 0 and twice else [n or 3]
    c.check(bool(reads) and [int(x) for x in sent()] == first and c.book() == 8 - sum(first),
            "one short read: what is not closed stays in the book", (len(reads), sent(), c.book()))
    c.off += 70 if n == 0 and twice else 6   # a close that sent nothing is tried again a minute later
    c.settle(2)
    if twice:
        c.check(c.book() == 0 and [int(x) for x in sent()] == first * 2, "the second says the same: the book is cleared", (sent(), c.book()))
    else:
        c.check(c.legs() == ({"long": user} if user else {}) and c.book() == 0 and sum(map(int, sent())) == 3,
                "the next one reads right: Blave's 3 are closed, no more", (c.legs(), sent(), c.book()))
    return c.out, c.ws


FIRED_THEN_SHORT = {f"fired_then_short_{n}_{'twice' if twice else 'once'}_{u}": (n, twice, u) for n in (1, 0) for twice in (False, True)
                    for u in ((0,) if n == 0 and twice else (0, 10))}


def behind_list_gone():
    """The user closed Blave's 2 in the app: a list that goes on showing less is believed, and the close-all ends."""
    c = Chain("behind-list-gone")
    c.set_target(120)
    c.settle()
    fake.manual(c.sx, K1, "long", -2)
    at = time.time()
    c.check(close_all_(c) is True and c.book() == 0 and time.time() - at < 30, "done, off the book", (c.book(), time.time() - at))
    c.check(not c.sent(CLOSE), "nothing is sent", c.sent(CLOSE))
    return c.out, c.ws


PAUSED = (0, 1, 2, 3, 54, 60, 113, 117, 150, 554)
SEEDS = (0, 1, 2, 3, 27, 34, 35, 41, 54, 55, 56, 183)   # SHUFFLES=300 runs the first 300 instead


FAULTS = tuple(range(12))


def shuffled(seed, steps=20, pauses=False, faults=False, busy=False):
    """A strategy, its stops, the user's own trades, late and nameless rows, restarts and unanswered questions in any order.
    No close of Blave's ever takes a contract of the user's, and a flat book has none of Blave's behind it.
    pauses: close all, and starting again, among them; what the user closes after a close-all is
    Blave's while any of it is there, but for what they opened since. What they closed of their own while it ran is Blave's
    too, from the moment the book is told so (portfolio.follow_account): as much of what is left is the user's then. faults:
    new prices as well, several list reads in a row that fail, cancels that do nothing and take effect later, changes that are
    not made. busy: and changes CoinW has no usable answer to for a while. Once those are over, Blave's part has one stop of its size at the last price asked for, less what one the user
    took off may have closed."""
    import random
    rnd = random.Random(seed)
    c = Chain(f"{'busy' if busy else 'faulty' if faults else 'paused' if pauses else 'shuffled'}-{seed}")
    since = [None]   # what the user opened since the last close-all; None = none is being watched for
    inner, shown, hidden, blind = fake.answer, set(), set(), [False]
    whose, count, fired, did = {"blave": 0, "user": 0}, {"in": 0, "out": 0}, {}, []
    # closed by hand and not off the book yet: of the user's own while it ran, and of Blave's since a close-all (by_hand)
    hand, blaves, take_off = [0], [0], c.pf._take_off_book

    def ruled(n):
        n = max(0, round(n * 1000))
        known = min(n, blaves[0])   # whose count has these already
        blaves[0] -= known
        n = max(0, min(hand[0], n - known, whose["blave"]))   # no more than it has: the rest they closed was theirs
        hand[0] -= n
        whose["blave"] -= n
        whose["user"] += n

    def take(symbol, venue, b, left, **detail):
        ruled(min(b["qty"], c.vw.book_stop_qty(symbol, "long", unknown=False)) - left)   # what stops closed is counted when they fire
        return take_off(symbol, venue, b, left, **detail)
    c.pf._take_off_book = take

    # the price asked for; reads that fail; cancels to come; nothing but Blave touched the stops since the last one, and ever
    asked, unread, late, sure, calm = [None], [0], set(), [True], [True]

    def answer(st, method, path, q, acct):
        if unread[0] and (method, path) == ("GET", "/v1/perpum/TPSL"):
            unread[0] -= 1
            return {"code": 500, "msg": "busy"}
        if st["stops_stay"] and (method, path) == ("DELETE", "/v1/perpum/order"):
            late.add(str(q["id"]))
        got = inner(st, method, path, q, acct)
        if (method, path) == ("GET", "/v1/perpum/TPSL"):
            new = {r["id"] for r in got["data"]} - shown - hidden
            (hidden if blind[0] else shown).update(new)
            got = {**got, "data": [r for r in got["data"] if r["id"] in shown]}
        return got
    fake.answer, down = answer, [False]
    if busy:
        how = rnd.choice(("429", "500", "29001", "page503", "page520", "timeout", "offline"))
        unanswered(c, how, down, ("/v1/perpum/updateTpsl", *(("/v1/perpum/addTpsl",) if how in ("29001", "offline") and rnd.random() < 0.5 else ())))

    def fair():
        """Whose the contracts on the account are, by the orders since the last look."""
        came, went = c.sent(OPEN), c.sent(CLOSE)
        whose["blave"] += sum(int(r["body"]["quantity"]) for r in came[count["in"]:]) - sum(int(r["body"]["closeNum"]) for r in went[count["out"]:])
        count["in"], count["out"] = len(came), len(went)
        ok = whose["blave"] >= 0
        c.check(ok, "Blave closed its own only", (seed, did, whose, count, c.legs()))
        if ok and c.book() == 0 and not c.un.load():
            ok = whose["blave"] == 0
            c.check(ok, "a flat book has nothing of Blave's behind it", (seed, did, whose, c.legs()))
            hand[0] = blaves[0] = 0
        return ok

    def fires():
        up = fake.stops(c.sx, K1)
        for s in up if rnd.random() < 0.3 else rnd.sample(up, min(1, len(up))):
            others = [x["id"] for x in fake.stops(c.sx, K1) if x["id"] != s["id"]]
            for i in others:
                change(c, i, triggerStatus=9)
            before = c.legs().get("long", 0)
            fire(c)
            for i in others:
                change(c, i, triggerStatus=0)
            n = before - c.legs().get("long", 0)
            fired[str(s["openId"]), str(s["id"])] = n
            took = min(n, whose["blave"])
            whose["blave"] -= took
            whose["user"] -= n - took
        if rnd.random() < 0.7:
            plan_rows(c)
        if rnd.random() < 0.2:
            fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[e for e in st["accounts"][K1]["events"] if e["liquidateBy"] == "manual"]))

    def tell():
        """The user reads it off the app: what that stop closed, or how much of what is gone from the position stops did."""
        for pid, r in list(c.un.load().items()):
            _, pos, sid = pid.split(".") if "cwstop." in pid else (0, 0, 0)
            n = fired.get((pos, sid), 0)
            if sid and r["ask"]["stop_case"] == "shrunk":
                rows = c.order._load(c.order.FIRED_DIR, "BTC-long").get("rows") or []
                known = sum(x["n"] for x in rows if str(x["stop"]).split(".")[0] == pos)
                n = min(sum(n for (p, _), n in fired.items() if p == pos) - known, round(r["book_cap"] * 1000))
            c.un.resolve(SYM, max(0, n) / 1000, park_id=pid)

    def by_hand(n):
        n = min(n, whose["user"] + (0 if since[0] is None else whose["blave"]))
        if n < 1:
            return
        fake.manual(c.sx, K1, "long", -n)
        blave = 0
        if since[0] is not None:
            mine = min(n, since[0])
            since[0] -= mine
            blave = min(n - mine, whose["blave"])
        else:
            hand[0] += n
        blaves[0] += blave
        whose["blave"] -= blave
        whose["user"] -= n - blave

    def watched():
        try:
            return bool(json.load(open("state/hand_close.json"))["watch"])
        except (OSError, KeyError):
            return False

    def act(what):
        if since[0] is not None and not c.guard.halted() and not watched():
            since[0] = None
        did.append(what)
        if what in TO:
            c.set_target(TO[what])
            c.settle(rnd.choice((1, 3)))
        elif what == "stop" and c.book() and faults:
            px, n = rnd.choice((50000, 51000, 52000)), len(c.sent())
            try:
                c.order.place_protective_orders(c.env, SYM, "long", sl_price=px)
                asked[0], sure[0] = {px}, True
            except Exception as e:   # begun: it is to get there, else it is the caller's to ask again
                asked[0] = {px} if (stop_moves(c, n) or getattr(e, "behind", None)) and asked[0] else asked[0]
        elif what == "stop" and c.book():
            try:
                c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
            except Exception:   # not recognised, or not again
                pass
        elif what == "fire":
            fires()
            sure[0] = calm[0] = False
        elif what == "unread":
            unread[0] = rnd.randint(1, 9)
        elif what == "over":
            return covered()
        elif what == "stays":
            stay(c, not fake.read(c.sx)["stops_stay"])
        elif what == "busy":
            down[0] = not down[0]
        elif what == "no change":
            fake.update(c.sx, lambda st: st.update(no_update=not st["no_update"]))
        elif what == "cancels land":
            for s in fake.stops(c.sx, K1):
                if str(s["id"]) in late:
                    change(c, s["id"], triggerStatus=2)
        elif what == "takes one off" and fake.stops(c.sx, K1):
            change(c, rnd.choice(fake.stops(c.sx, K1))["id"], triggerStatus=2)
            sure[0] = calm[0] = False
        elif what == "opens":
            if since[0] is not None:
                quiet(c, 200)   # what they closed just before is seen by then: a sum of the two is all the account shows
            fake.manual(c.sx, K1, "long", 4, lev=5)
            whose["user"] += 4
            since[0] = None if since[0] is None else since[0] + 4
        elif what == "closes" and whose["user"] >= 2:
            by_hand(2)
            sure[0] = calm[0] = False   # beside a cancel it cannot be told from a stop that fired
        elif what == "closes some":
            by_hand(rnd.randint(1, 8))
        elif what == "close all":
            fair()
            row = c.pf._load_book_check()["follow"].get("BTCUSDT") or {}
            seen = row["own"] + c.book() / 1000 - c.legs().get("long", 0) / 1000 if row.get("short") else 0.0
            close_all_(c)
            if c.book() == 0:   # seen to be gone, not off the book yet: it closed the rest only
                ruled(seen)
            since[0] = 0
        elif what == "start" and c.guard.halted():
            c.guard.clear_halt("test")
        elif what == "restart":
            c.order._sent.clear()
            c.vw._book_flat_since.clear()
        elif what == "wait":
            quiet(c, rnd.choice((20, 60, 200)))
        elif what == "blind":
            blind[0] = not blind[0]
        elif what == "answer":
            tell()
        pass_(c)
        if not c.book():
            asked[0] = None
        return fair()

    def covered():
        """The faults are over and nothing but Blave touched its stops: one of Blave's part at the last price, nothing asked."""
        unread[0], down[0] = 0, False
        fake.update(c.sx, lambda st: st.update(stops_stay=False, no_update=False))
        passes(c, 4)
        fair()
        if asked[0] and sure[0] and whose["blave"]:
            up = [(s[1], int(s[2])) for s in stands_at(c)]
            doubt = round(sum(x["qty"] for x in c.order._unknown_stops("BTC", "long", c.vw._book_since(SYM, "long"))
                              if (x["pid"], x["id"]) not in fired) * 1000)   # may have fired, for all Blave knows; one that did is out of `whose`
            want = range(1, whose["blave"] + 1) if doubt >= whose["blave"] else (whose["blave"] - doubt,)   # all of it: the one it had, no larger
            c.check(len(up) == 1 and up[0][0] in want and up[0][1:] == (*asked[0],) and not (calm[0] and (doubt or c.un.load())), "Blave's part has its stop",
                    (seed, did, up, whose, doubt, asked, c.told, c.un.load()))
        return fair()
    TO = {"in": 300, "more": 480, "most": 600, "reduce": 180, "out": 0}
    moves = ["in", "more", "more", "most", "reduce", "reduce", "out", "stop", "stop", "fire", "fire", "takes one off", "opens", "closes", "restart",
             "wait", "blind", "blind", "answer"]
    if pauses:
        moves += ["close all", "close all", "close all", "start", "start", "start", "closes some", "closes some", "answer", "answer"]
    if faults:
        tells(c)
        moves = ["in", "more", "more", "most", "reduce", "reduce", "out", "stop", "stop", "stop", "stop", "stop", "stop", "fire", "opens", "closes", "restart", "wait",
                 "answer", "takes one off", "unread", "unread", "unread", "stays", "stays", "stays", "no change", "no change", "cancels land", "cancels land",
                 "over", "over", "over"]
    if busy:
        moves = [m for m in moves if m != "no change"] + ["busy"] * 4 + ["reduce", "more"]
    if not (act("in") and act("stop") and act("opens" if faults else "blind") and act("more")):
        return c.out, c.ws
    for _ in range(steps):
        if not act(rnd.choice(moves)):
            return c.out, c.ws
        after = {"fire": ("reduce", 0.4), "out": ("most", 0.4)}.get(did[-1])   # reduced right after a stop; in again within the minute
        if after and rnd.random() < after[1] and not act(after[0]):
            return c.out, c.ws
    if faults:
        covered()
    c.set_target(0)
    if c.guard.halted():
        c.guard.clear_halt("test")
    for _ in range(6):
        quiet(c, 60)
        tell()
    if fair():
        c.check(c.book() == 0 and not c.un.load(), "in the end the book is flat", (seed, did, whose, c.book(), c.legs(), c.un.load()))
        c.check(c.legs().get("long", 0) == whose["user"], "  and what is there is the user's", (seed, did, whose, c.legs()))
    return c.out, c.ws


def tells(c):
    """What the user is told of stops: (reason, change, price, what it closes, paused), its words checked to be whole."""
    c.told, c.flags, tell = [], [], c.vw._protect_alert

    def alert(vid, sym, side, reason, change, err=None, **k):
        s = c.shown = k.get("stop") or {}
        c.told.append((reason, change, s.get("price"), s.get("stop_qty"), k.get("paused"), *(["unsure"] if k.get("unsure") else [])))
        c.typed = [*getattr(c, "typed", []), (s.get("why"), s.get("contracts"), s.get("qty"))]
        c.whys = [*getattr(c, "whys", []), k.get("why") or s.get("why")]
        c.flags = [*c.flags, (reason, s.get("maybe_yours"), s.get("count"), bool(k.get("gave_up")) or None)]
        words = c.vw._protect_words(vid, sym, side, reason, change, k.get("paused"), k.get("unsure"), k.get("stop"), k.get("why"), k.get("gave_up"))
        c.check("None" not in words, "  said in words", (reason, words))
        short, leg = reason == "stop_short", "多單" if side == "long" else "空單"
        c.check(not short or words.startswith(f"🚨 CoinW 上 BTCUSDT {leg}") and "None" not in words and s["price"] in words and s["stop_qty"] in words and s["qty"] in words
                and ("啟動下單" in words) == bool(k.get("paused")) and ("Blave 不會補掛" in words) == (change == "fired")
                and (change != "fired" or f"{s['qty']}（{s['contracts']} 張）" in words) and s["contracts"] > 0, "  said in words", (words, s))
        c.check(change != "price" or "照舊的價格平倉" in words and "平完" not in words, "  said in words", words)
        c.check(reason != "stop_stuck" or words.startswith(f"{'⚠️' if change == 'price' else '🚨'} CoinW 上 BTCUSDT {leg}，") and s["price"] in words and "None" not in words
                and ("才會掛新的" in words) == bool(k.get("paused")) and ("新的不用自己掛" in words) == (change == "moved" and not k.get("paused")), "  said in words", words)
        return tell(vid, sym, side, reason, change, err, **k)
    c.vw._protect_alert = alert


def events_of(c):
    """[what goes out with each protect_not_resized], the rest of each event left out."""
    from lib import events
    out, real = [], events.emit

    def emit(kind, **k):
        if kind == "protect_not_resized":
            out.append({x: k[x] for x in ("reason", "change", "unsure", "why", "contracts", "count", "maybe_yours", "gave_up", *(["stop_kind"] if k.get("gave_up") else [])) if k.get(x) is not None})
        return real(kind, **k)
    events.emit = emit
    return out


def stay(c, on=True):
    fake.update(c.sx, lambda st: st.update(stops_stay=on))


def passes(c, n, each=30):
    for _ in range(n):
        c.off += each
        pass_(c)


def by_app(c, sid):
    """The user takes that stop off in the app."""
    change(c, sid, triggerStatus=2)


def stop_moves(c, since):
    """The stop requests sent, in order: + placed, ~ changed in place, - cancelled."""
    ids = {str(s["id"]) for s in fake.read(c.sx)["accounts"][K1]["stops"]}
    return "".join("+" if s["path"] == "/v1/perpum/addTpsl" else "~" if s["path"] == "/v1/perpum/updateTpsl" else "-" if s["method"] == "DELETE" and str(s["body"].get("id")) in ids else ""
                   for s in c.sent()[since:])


def stands_at(c):
    return [(str(s["id"]), s["closePiece"], float(s["stopLossPrice"] or 0), float(s["stopProfitPrice"] or 0)) for s in fake.stops(c.sx, K1)]


def moved(c, **px):
    """place_protective_orders, or what it raised."""
    try:
        c.order.place_protective_orders(c.env, SYM, "long", **px)
    except c.order.ProtectionFailed as e:
        return e


def on_change(c, do):
    """do(st, q, answer) says what CoinW does with updateTpsl; answer() = as it does."""
    real = fake.answer
    fake.answer = lambda st, method, path, q, acct: (do(st, q, lambda: real(st, method, path, q, acct)) if (method, path) == ("POST", "/v1/perpum/updateTpsl")
                                                    else real(st, method, path, q, acct))


def change_in_place():
    """Part of the position is the user's: Blave's stop gets another price and another size under its own id."""
    c = with_stop("change-in-place", 5, 5)
    sid, n = stands_at(c)[0][0], len(c.sent())
    c.check(moved(c, sl_price=51000) is None and stop_moves(c, n) == "~" and stands_at(c) == [(sid, 5, 51000.0, 0.0)], "another price", (stop_moves(c, n), stands_at(c)))
    n = len(c.sent())
    c.check(moved(c, tp_price=70000) is None and stop_moves(c, n) == "~" and stands_at(c) == [(sid, 5, 51000.0, 70000.0)], "a take-profit as well", (stop_moves(c, n), stands_at(c)))
    for to in (480, 180):
        n = len(c.sent())
        c.set_target(to)
        passes(c, 2)
        c.check(stop_moves(c, n) == "~" and stands_at(c) == [(sid, to // 60, 51000.0, 70000.0)] and not c.order.owed_stops(), f"Blave's part {to // 60}", (stop_moves(c, n), stands_at(c)))
    fake.update(c.sx, lambda st: st["marks"].update(BTC=50500.0))   # over the first price
    fake.fire(c.sx, K1)
    fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
    passes(c, 2)
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load(), "it closes Blave's 3, the exit leaves the user's 5", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def change_lost():
    """The answer to a change never comes: the list says which it is."""
    c = with_stop("change-lost", 5, 5)
    sid, n = stands_at(c)[0][0], len(c.sent())
    fake.fault(c.sx, "POST", "/v1/perpum/updateTpsl", "lost")
    c.check(moved(c, sl_price=51000) is None and stop_moves(c, n) == "~" and stands_at(c) == [(sid, 5, 51000.0, 0.0)], "done: nothing more is sent", (stop_moves(c, n), stands_at(c)))
    n = len(c.sent())
    fake.fault(c.sx, "POST", "/v1/perpum/updateTpsl", "lost_before")
    c.check(moved(c, sl_price=52000) and stop_moves(c, n) == "~" and stands_at(c) == [(sid, 5, 51000.0, 0.0)], "not done: the old one stands", (stop_moves(c, n), stands_at(c)))
    passes(c, 1)
    c.check(stop_moves(c, n) == "~~" and stands_at(c) == [(sid, 5, 52000.0, 0.0)] and not c.order.owed_stops(), "  and is changed the next round", (stop_moves(c, n), stands_at(c)))
    return c.out, c.ws


def change_refused():
    """CoinW refuses it: a price it does not take leaves the old stop as it is, a size is tried the other way."""
    c = with_stop("change-refused", 5, 5)
    was, n = stands_at(c), len(c.sent())
    on_change(c, lambda st, q, answer: {"code": 9610, "msg": "refused"})
    got = moved(c, sl_price=51000)
    c.check(got and "unchanged" in str(got) and stop_moves(c, n) == "~" and stands_at(c) == was and not c.order.owed_stops(), "the price: never off", (got, stop_moves(c, n), stands_at(c)))
    n = len(c.sent())
    c.set_target(180)
    passes(c, 2)
    c.check(stop_moves(c, n) == "~-+" and [s[1:] for s in stands_at(c)] == [(3, 50000.0, 0.0)] and not c.order.owed_stops(), "the size: replaced, at the price that stood",
            (stop_moves(c, n), stands_at(c)))
    return c.out, c.ws


def change_too_large(shrinks):
    """9620, more than the position has: the old stop stands and the size is tried again the next round, never off in between.
    shrinks: the user closes theirs and some of Blave's at that very moment, and the stop follows what is left."""
    c = with_stop(f"change-too-large-{shrinks}", 5, 5)
    was, hit = stands_at(c), []

    def refuse(st, q, answer):
        if hit:
            return answer()
        hit.append(1)
        if shrinks:
            st["accounts"][K1]["legs"][0]["n"] = 4
        return answer() if shrinks else {"code": 9620, "msg": "exceeds"}
    on_change(c, refuse)
    n = len(c.sent())
    c.set_target(480)
    c.settle(1)
    for want in (was, [(4 if shrinks else 8, 50000.0, 0.0)]):
        passes(c, 1)
        c.check([s[1:] for s in stands_at(c)] == [s[-3:] for s in want], "refused: the old one stands" if want is was else "the next round: as large as it should be", (stands_at(c), stop_moves(c, n)))
    c.check(stop_moves(c, n) == ("~+-" if shrinks else "~~") and not c.order.owed_stops(), "  never without one", (stop_moves(c, n), c.order.owed_stops()))
    return c.out, c.ws


def change_too_large_price():
    """… with a new price: that is made the next round too."""
    c = with_stop("change-too-large-price", 5, 5)
    was, on, n = stands_at(c), [True], len(c.sent())
    on_change(c, lambda st, q, answer: {"code": 9620, "msg": "exceeds"} if on[0] else answer())
    c.check(moved(c, sl_price=51000) and stands_at(c) == was and stop_moves(c, n) == "~", "refused: the old one stands", (stands_at(c), stop_moves(c, n)))
    on[0] = False
    passes(c, 1)
    c.check([s[1:] for s in stands_at(c)] == [(5, 51000.0, 0.0)] and stop_moves(c, n) == "~~" and not c.order.owed_stops(), "the next round: the new price", (stands_at(c), stop_moves(c, n)))
    return c.out, c.ws


def paged(c, status, when):
    """CoinW does it, and a gateway's error page comes back: no code in it."""
    send = c.acct.send

    def through(env, method, path, *a, **k):
        got = send(env, method, path, *a, **k)
        if when(method, path):
            got.status_code, got._content = status, b"<html>busy</html>"
        return got
    c.acct.send = through


def gateway_page(judged=False):
    """An entry and a close CoinW carried out, each answered by a gateway's page: unknown, sent once, booked by CoinW's rows (the close: `judged`)."""
    c, on = unjudged(Chain(f"gateway-page-{judged}"), judged), [True]
    paged(c, 504, lambda method, path: on[0] and method in ("POST", "DELETE") and path in (OPEN, CLOSE))
    c.set_target(480)
    c.round()
    c.wait()
    c.check(len(c.sent(OPEN)) == 1 and c.legs() == {"long": 8}, "the entry is sent once", (c.sent(OPEN), c.legs()))
    c.settle(3)
    c.check(len(c.sent(OPEN)) == 1 and c.book() == 8 and not c.un.load(), "  and booked", (c.book(), c.un.load()))
    c.set_target(300)
    for _ in range(4):
        c.off += 25
        c.settle(1)
    c.check(len(c.sent(CLOSE)) == 1 and c.legs() == {"long": 5} and bool(c.un.load()) != judged and c.book() == (5 if judged else 8), "the close is sent once and " + ("booked" if judged else "waits"), (c.sent(CLOSE), c.legs(), c.un.load()))
    return c.out, c.ws


def unanswered(c, how, on, paths):
    """CoinW does none of what is asked on `paths` while on[0]: its busy codes, a page of a gateway's with that status, no answer at all,
    or no connection."""
    if how.startswith("page"):
        paged(c, int(how[4:]), lambda method, path: on[0] and path in paths)
    elif how in ("timeout", "offline"):
        send = c.acct.send

        def none(env, method, path, *a, **k):
            if on[0] and path in paths:
                raise requests.exceptions.ReadTimeout("none") if how == "timeout" else requests.exceptions.ConnectTimeout("none")
            return send(env, method, path, *a, **k)
        c.acct.send = none
    inner = fake.answer
    fake.answer = lambda st, m, p, q, a: ({"code": int(how) if how.isdigit() else 429, "msg": "busy"} if on[0] and m == "POST" and p in paths else inner(st, m, p, q, a))


def change_busy(how, price=False):
    """CoinW does not make a stop larger, or change its price, for four minutes, and would not take a new one either: the old one stands
    all along. Nothing is said for two minutes; then, once, that part of it has no stop. It is changed once CoinW answers."""
    c = with_stop(f"change-busy-{how}-{price}", 5, 5)
    tells(c)
    was, on, n = stands_at(c), [True], len(c.sent())
    unanswered(c, how, on, ("/v1/perpum/updateTpsl", "/v1/perpum/addTpsl"))
    if price:
        c.check(moved(c, sl_price=51000), "it is said not to be done")
    else:
        c.set_target(480)
        c.settle(1)
    for i in range(8):
        passes(c, 1)
        c.check([s[1:] for s in stands_at(c)] == [s[1:] for s in was] and set(stop_moves(c, n)) <= {"~"}, "the old one stands", (stands_at(c), stop_moves(c, n)))
        c.check(i > 1 or not c.told, "  nothing is said yet", c.told)
    want = ("failed", None, None, None, None) if price else ("stop_short", "stuck", "50,000", "0.005 BTC", None)
    c.check([t if not price else (*t[:2], None, None, None) for t in c.told] == [want], "  they are told once", c.told)
    c.check(c.typed == [("price", None, "0.005 BTC") if price else (None, 8, "0.008 BTC")] and c.told[0][2:4] == ("50,000", "0.005 BTC"), "  only its price, or what to set it to", (c.typed, c.told))
    on[0] = False
    passes(c, 2)
    c.check([s[1:] for s in stands_at(c)] == [(5, 51000.0, 0.0) if price else (8, 50000.0, 0.0)] and set(stop_moves(c, n)) == {"~"} and not c.order.owed_stops()
            and not c.order.stuck_stops() and len(c.told) == 1, "then it is changed, never without one", (stands_at(c), stop_moves(c, n), c.order.owed_stops(), c.told))
    return c.out, c.ws


def change_busy_then(what):
    """… `told`: they do as the notice says and take the old one off: one of the right size is placed without asking. `soon`: changed within
    the two minutes, nothing is said. `back`: Blave is back at what the old one closes: nothing is said, nor later when it grows once.
    `exit`: Blave is out before that: its stop is taken off, nobody is asked to.
    `restart`: the two minutes go on in the next process. `paused`: orders are held in between, which is said."""
    c = with_stop(f"change-busy-then-{what}", 5, 5)
    tells(c)
    sid, on = fake.stops(c.sx, K1)[0]["id"], [True]
    unanswered(c, "429", on, ("/v1/perpum/updateTpsl",))
    c.set_target(480)
    c.settle(1)
    passes(c, 2)
    if what in ("soon", "back"):
        on[0] = what == "back"
        if what == "back":
            c.set_target(300)
            c.settle(1)
        passes(c, 8)
        c.check(not c.told and [s[1] for s in stands_at(c)] == [8 if what == "soon" else 5] and not c.order.stuck_stops(), "nothing is said", (c.told, stands_at(c)))
        return c.out, c.ws
    if what == "exit":
        c.set_target(0)
        c.settle(1)
        c.off += 60
        passes(c, 3)
        c.check(not c.told and not stands_at(c) and c.legs() == {"long": 5}, "it is off, nothing is said", (c.told, stands_at(c), c.legs()))
        return c.out, c.ws
    if what == "restart":
        c.vw._stuck_checked.clear()
        c.vw._follow_told.clear()
    if what == "paused":
        c.guard.trip_halt("t", "test")
    for _ in range(4):
        passes(c, 1)
        c.vw.tell_missing_stops()   # every poll, held or not
    c.check(c.told == [("stop_short", "stuck", "50,000", "0.005 BTC", True if what == "paused" else None)], "they are told once", c.told)
    if what == "told":
        by_app(c, sid)
        passes(c, 4)
        c.check([s[1:] for s in stands_at(c)] == [(8, 50000.0, 0.0)] and not c.un.load(), "taken off as they were told: one of 8 is placed", (stands_at(c), c.un.load(), c.told))
    return c.out, c.ws


def set_as_told(case):
    """Blave goes from 5 to 8 beside the user's 5, CoinW does not change its stop, and the user sets it to 8 in the app: it is Blave's still.
    busy: while CoinW is busy yet; soon: before they are told; price: and another price with it, which goes back; restart: another process
    in between; more, less, exit, close_all: Blave's part changes, or closes, after that; moved_on: Blave holds 10 by the time they set
    the 8 they were told. wrong: they set 6: theirs, it stays when Blave is out and they hear of it. other: they place one of 8 of their
    own instead: never touched. price_only: the quantity as it was, another price."""
    c = with_stop(f"set-as-told-{case}", 5, 5)
    tells(c)
    sid, on = fake.stops(c.sx, K1)[0]["id"], [True]
    unanswered(c, "offline", on, ("/v1/perpum/updateTpsl",))
    c.set_target(480)
    c.settle(1)
    passes(c, 1 if case == "soon" else 6)
    c.check(c.told == ([] if case == "soon" else [("stop_short", "stuck", "50,000", "0.005 BTC", None)]) and (case == "soon" or getattr(c, "typed", []) == [(None, 8, "0.008 BTC")]), "told what to set it to", c.told)
    mine = lambda: next((s for s in stands_at(c) if str(s[0]) == str(sid)), None)   # noqa: E731
    if case == "moved_on":
        c.set_target(600)
        c.settle(1)
        passes(c, 1)
    if case == "other":
        by = fake.manual_stop(c.sx, K1, c.order._names(c.order.TPSL_DIR)[0], 8, sl=50000)
    elif case == "price_only":
        change(c, sid, stopLossPrice=52000)
    else:
        n = 6 if case == "wrong" else 8
        change(c, sid, closePiece=n, currentPiece=n, **({"stopLossPrice": 52000} if case == "price" else {}))
    if case == "restart":
        c.vw._stuck_checked.clear()
        c.vw._follow_told.clear()
        c.order._begun.clear()
    sent = len(c.sent())
    if case == "busy":
        passes(c, 8)
        c.check(mine()[1:] == (8, 50000.0, 0.0) and stop_moves(c, sent) == "" and len(c.told) == 1 and not c.order.stuck_stops(), "it covers Blave's part: nothing to send or say", (mine(), c.told))
    passes(c, 1)
    on[0] = False
    passes(c, 3)
    want = {"wrong": 6, "moved_on": 10}.get(case, 8)
    c.check(mine()[1:] == (want, 50000.0, 0.0), "at Blave's part and price" if case != "wrong" else "left as they set it", mine())
    step = {"more": 600, "less": 180}.get(case)
    if step:
        c.set_target(step)
        c.settle(1)
        passes(c, 2)
        c.check([s[1:] for s in stands_at(c)] == [(step // 60, 50000.0, 0.0)], "it follows Blave's part", stands_at(c))
    told = len(c.told)
    if case == "close_all":
        c.check(close_all_(c), "close all: no error")
        c.settle(2)
    else:
        c.set_target(0)
        c.settle(2)
    passes(c, 5)
    left = [s[1] for s in stands_at(c)]
    c.check(c.legs() == {"long": 5} and c.book() == 0 and left == ([6] if case == "wrong" else [8] if case == "other" else []), "Blave is out: its stop is off", (c.legs(), stands_at(c)))
    c.check(case != "other" or [str(s[0]) for s in stands_at(c)] == [str(by)], "  the user's own is the one that stands", stands_at(c))
    c.check([t[:4] for t in c.told[told:]] == ([("left_to_user", "closed", "50,000", "0.006 BTC")] if case == "wrong" else []), "  said only of theirs", c.told[told:])
    c.check(all(f[1:] == (None, None, None) for f in getattr(c, "flags", [])), "  none of it is in doubt", c.flags if c.told else None)
    return c.out, c.ws


def reduce_blind(case):
    """Blave goes from 8 to 3 and the list of its stops does not read. beside: the user has 5 there: they are told after two minutes on end,
    once, with what to set it to; told again when that is another number. alone: all of it is Blave's: nothing. short: it reads again within
    the two minutes: nothing. set: they do as told, and it is Blave's once it reads. In all of these CoinW neither changes the stop nor takes it off
    when the close leaves. made: it was one of 3 already: only that the list does not read is said, there is nothing for them to set."""
    c = with_stop(f"reduce-blind-{case}", 0 if case == "alone" else 5, 8)
    tells(c)
    sid, on = fake.stops(c.sx, K1)[0]["id"], [False]
    unanswered_get(c, "/v1/perpum/TPSL", lambda: on[0])
    busy = [case != "made"]
    unanswered(c, "429", busy, ("/v1/perpum/updateTpsl",))
    stay(c, busy[0])
    c.set_target(180)
    c.round()
    c.wait()   # a close reads the list first: it stops reading after
    on[0] = True
    passes(c, 2)
    c.check(not c.told, "not said at once", c.told)
    c.check([s[1] for s in stands_at(c)] == [3 if case == "made" else 8] and c.book() == 3, "  what stands, beside Blave's 3", (stands_at(c), c.book()))
    if case == "short":
        on[0] = busy[0] = False
        stay(c, False)
    passes(c, 6)
    said = ("failed", None, "50,000", "0.008 BTC", None)
    if case == "made":
        c.check([t[0] for t in c.told] == ["failed"] and c.whys == ["list_unread"] and c.typed == [(None, None, None)] and [s[1] for s in stands_at(c)] == [3],
                "the list is all that is said, and it is one of 3", (c.told, c.whys, c.typed, stands_at(c)))
        on[0] = False
        passes(c, 2)
        c.check([s[1] for s in stands_at(c)] == [3] and len(c.told) == 1 and not c.order.owed_stops() and not c.order.stuck_stops(), "  it reads: nothing more", (stands_at(c), c.told))
        return c.out, c.ws
    c.check((c.told, getattr(c, "typed", [])) == (([], []) if case in ("alone", "short") else ([said], [("unread", 3, "0.003 BTC")])), "told after two minutes, once" if case in ("beside", "set") else "not told", (c.told, getattr(c, "typed", [])))
    if case == "beside":
        on[0] = False
        c.set_target(120)
        c.round()
        c.wait()
        on[0] = True
        passes(c, 8)
        c.check(c.told == [said] * 2 and c.typed[-1] == ("unread", 2, "0.002 BTC"), "  again for another number", (c.told, c.typed))
    if case == "set":
        change(c, sid, closePiece=3, currentPiece=3)
        passes(c, 1)
    on[0] = busy[0] = False
    stay(c, False)
    passes(c, 2)
    c.check([s[1:] for s in stands_at(c)] == [(2 if case == "beside" else 3, 50000.0, 0.0)], "it reads: of the right size", stands_at(c))
    c.set_target(0)
    c.settle(2)
    passes(c, 3)
    c.check(not stands_at(c) and c.legs() == ({} if case == "alone" else {"long": 5}) and len(c.told) == {"beside": 2, "set": 1}.get(case, 0), "Blave is out: it is off", (stands_at(c), c.told))
    return c.out, c.ws


def alone_busy(to, how="29001"):
    """The whole position is Blave's and a new stop is not taken: the old one stands. Smaller than Blave's part: they are told after two
    minutes. Larger: it does no harm, nothing is said. Not known whether it was taken (`how`): asked about, and sent again every two minutes
    once it is known not to be there."""
    c = with_stop(f"alone-busy-{to}-{how}", 0, 5)
    tells(c)
    on, n = [True], len(c.sent())
    unanswered(c, how, on, ("/v1/perpum/addTpsl",))
    unsure = how not in ("29001", "offline")
    c.set_target(to * 60)
    c.settle(1)
    passes(c, 8)
    c.check([s[1] for s in stands_at(c)] == [5] and "-" not in stop_moves(c, n), "the old one stands", (stands_at(c), stop_moves(c, n)))
    c.check(not unsure or 1 <= stop_moves(c, n).count("+") <= 3, "  sent no more than every two minutes", stop_moves(c, n))
    c.check(c.told == ([("resize_unseen", None, None, None, None)] if unsure else [("stop_short", "stuck", "50,000", "0.005 BTC", None)] if to > 5 else []),
            "  said when it closes too little", c.told)
    on[0] = False
    passes(c, 6 if unsure else 2)
    c.check([s[1] for s in stands_at(c)] == [to] and not c.order.owed_stops() and not c.order.stuck_stops(), "then it has its size", stands_at(c))
    return c.out, c.ws


def reduce_busy(then, how="429", stays=False, late=False):
    """Blave 8 and the user 5, Blave goes down to 3 and CoinW is busy when the stop of 8 is to be made one of 3: it comes off and one of
    3 is placed. stays: its cancel does nothing either, and it closes the user's 5 as well when it fires: they are told, Blave's book is
    down by its own 3 only, and what Blave buys next is closed by its exit (`then`: the strategy's, or close all). late: the
    stop's own row is listed after Blave has bought again."""
    c = with_stop(f"reduce-busy-{then}-{how}-{stays}-{late}", 5, 8)
    tells(c)
    n, on = len(c.sent()), [True]
    if stays:
        stay(c)
    unanswered(c, how, on, ("/v1/perpum/updateTpsl",))
    c.set_target(180)
    c.settle(1)
    passes(c, 1)
    if stays:
        c.check([s[1] for s in stands_at(c)] == [8] and stop_moves(c, n).startswith("~-"), "its cancel did nothing: it stands", (stop_moves(c, n), stands_at(c)))
        passes(c, 6)
        c.check([t[:4] for t in c.told] == [("stop_stuck", "moved", "50,000", "0.008 BTC")], "  they are asked to take it off, once", c.told)
    else:
        c.check([s[1:] for s in stands_at(c)] == [(3, 50000.0, 0.0)] and stop_moves(c, n).lstrip("~") == "-+" and not c.order.owed_stops() and not c.told,
                "taken off, and one of 3 stands", (stop_moves(c, n), stands_at(c), c.told))
    on[0] = False
    c.told.clear()
    fire(c)
    c.check(c.legs().get("long", 0) == (0 if stays else 5), "it fires", c.legs())
    rows = late_rows(c) if late else None
    stay(c, False)
    if not late:
        passes(c, 3)
    c.set_target(480)
    c.settle(2)
    if late:
        rows()
    passes(c, 3)
    mine = c.legs().get("long", 0) - (0 if stays else 5)
    c.check(mine > 0, "Blave buys again", (c.legs(), c.book()))
    c.check([t[:2] for t in c.told if t[0] == "took_yours"] == ([("took_yours", None)] if stays else []), "what it closed of theirs is said", c.told)
    if then == "exit":
        c.set_target(0)
        c.settle(3)
    else:
        got = close_all_(c)
        c.check(got, "close all: no error", got)
        c.settle(2)
    c.check(c.legs() == ({} if stays else {"long": 5}) and c.book() == 0 and not c.un.load(), f"all {mine} of it is closed again", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def part_before():
    """Blave's part when a stop fired: noted before a later entry only for what had fired by then, or the user says did."""
    c = with_stop("part-before", 5, 8)
    fake.SKEW_S[0] = 20   # what is noted below is by CoinW's clock
    now = time.time()
    s = {"part": 3, "part_at": now - 60, "gone_at": now - 90}
    got = [c.order._part_before("BTC", "long", {"id": i, "at": int((now - ago) * 1000), "n": 8}, s, used) for i, ago, used in (("1", 70, 0), ("1", 70, 2), ("1", 57, 0), ("1", 30, 0), ("user 1", 0, 0))]
    c.check(got == [3, 1, 3, 8, 3], "before the entry, another took 2, this clock behind CoinW's, after it, by their answer", got)
    c.check(c.order._part_before("BTC", "long", {"id": "1", "at": int(now * 1000), "n": 8}, {}, 2) == 6, "  else what the book has now")
    by_app(c, fake.stops(c.sx, K1)[0]["id"])   # gone, and nobody has read yet why
    c.order._begun["BTC", "long"] = {"first"}
    noted = lambda: [g.get("part") for pid in c.order._names(c.order.TPSL_DIR) for g in c.order._load(c.order.TPSL_DIR, pid).get("gone") or []]   # noqa: E731
    for run, want in (("first", []), ("next", [8])):
        c.vw._executions = lambda sym, run=run: [{"started_ts": run, "signed_diff": 300.0}]
        c.order._old_stops(c.env, SYM, "long")
        c.check(noted() == want, "noted before an execution's first entry, not when the book lacks what it bought", (run, noted()))
    ahead = [g["part_at"] - time.time() for pid in c.order._names(c.order.TPSL_DIR) for g in c.order._load(c.order.TPSL_DIR, pid)["gone"]]
    c.check(18 < ahead[0] < 21.5, "  when, by CoinW's clock", ahead)
    return c.out, c.ws


def own_less_taken():
    """What a close-all noted as the user's, less what Blave's stop closed of it later: not what it had closed by then, nor in
    another position, nor when the book was the one that was short."""
    c = with_stop("own-less-taken", 5, 8)
    now = time.time()
    row = lambda ago, **k: {"id": "7", "stop": "9", "kind": c.order.BOOK, "n": 8, "ours": 5, "at": int((now - ago) * 1000), **k}   # noqa: E731
    watch = lambda own: {"venue": "coinw", "symbol": SYM, "side": "long", "own": None,   # noqa: E731
                         "asked": [{"since": now - 100, "at": now - 50, "ids": ["9"], "own": own, "qty": 0.005, "fired": 0.0}]}
    got = []
    for r, own in ((row(20), 0.004), (row(20), 0.001), (row(80), 0.004), (row(200), 0.004), (row(20, past=now), 0.004), (row(20), -0.002),
                   (row(20, id="user 7"), 0.004), (row(200, id="user 7", stop="8"), 0.004)):
        c.order._save(c.order.FIRED_DIR, c.order._fired_name("BTC", "long"), {"rows": [r]})
        got.append(c.pf._own_now(watch(own)))
    c.check(got == [0.001, 0.0, 0.009, 0.004, 0.004, -0.002, 0.009, 0.004], "their part", got)
    return c.out, c.ws


def not_listed(c):
    """What of the stops CoinW has does not list: none yet. .add(id) hides one, .clear() lists all."""
    out, inner = set(), fake.answer

    def answer(st, method, path, q, acct):
        got = inner(st, method, path, q, acct)
        return {**got, "data": [r for r in got["data"] if r["id"] not in out]} if (method, path) == ("GET", "/v1/perpum/TPSL") and got.get("data") else got
    fake.answer = answer
    return out


def again(case):
    """Blave 8 and the user 5; the answer to Blave's first stop is lost, and CoinW does not list one. For two minutes nothing is sent; when CoinW
    has read clean by then (list twice, fills, position) one more is. The first one did stand:
    late_in, late_after: listed within the two minutes, or once the second stands too: one is left. late_slow: … with this computer's clock 90 s behind. late_made: made much later than it was
    sent, like one the user sets: left alone. flat: listed once Blave is out: off.
    fired, fired_late: it fires before the two minutes are over, its row late: none is sent. twice: the second is lost as well.
    more, theirs: Blave adds, 2 are closed by hand meanwhile (counted as Blave's). less: Blave reduces: the user is asked about the first one, and says it is not there. gone_unsaid: 2 close and no row says so yet.
    late_as_sent: listed in the moment the second is sent, which is lost: not taken for that one. seen: they say it is there: none is sent.
    judge_fills, judge_position: all reads work but the one that is to say whether it fired. odd_price: it is listed with another price;
    undated: … and no time either: none is sent beside it. restart: the process is another. unread, fills_unread: the list, or what closed, does not read for a while. fixed: one of a fixed size; fixed_late: … and the first is listed after the second.

    users: the user has one like it, placed later. users_fires: one of the user's own closes 2 of theirs meanwhile: it is not that one."""
    c = Chain(f"again-{case}")
    fake.manual(c.sx, K1, "long", 5, lev=5)
    c.set_target(480)
    c.settle()
    if case == "late_slow":
        fake.SKEW_S[0] = 90
    tells(c)
    hid, adds = not_listed(c), lambda: len(c.sent("/v1/perpum/addTpsl"))
    stood = case not in ("never", "twice", "more", "less", "theirs", "gone_unsaid", "restart", "unread", "fills_unread", "users", "users_fires", "halted", "judge_fills", "judge_position")
    if case == "users_fires":
        fake.manual_stop(c.sx, K1, fake.read(c.sx)["accounts"][K1]["legs"][0]["id"], 2, sl=55000)
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost" if stood else "lost_before")
    if stood:   # hidden from the moment it is taken
        send, was = c.acct.send, fake.stops(c.sx, K1)

        def hiding(env, method, path, *a, **k):
            try:
                return send(env, method, path, *a, **k)
            finally:
                if path == "/v1/perpum/addTpsl" and not hid:
                    hid.update(s["id"] for s in fake.stops(c.sx, K1) if s not in was)
        c.acct.send = hiding
    want = {"sl_price": 50000, **({"qty": 0.003} if case.startswith("fixed") else {})}
    c.check(moved(c, **want) is not None and adds() == 1, "sent once, not recognised", adds())
    if stood:
        c.acct.send = send
    first = set(map(str, hid))
    if case == "unread":
        unanswered_get(c, "/v1/perpum/TPSL", lambda: 60 < time.time() - at < 240)
    if case == "fills_unread":
        unanswered_get(c, "/v1/perpum/positions/history", lambda: time.time() - at < 240)
    if case.startswith("judge"):
        judge, name = c.order._never_came, "_stop_events" if case == "judge_fills" else "_legs"

        def judged(*a):
            real = getattr(c.order, name)

            def none(*b, **k):
                raise RuntimeError("none")
            if time.time() - at < 240:
                setattr(c.order, name, none)
            try:
                return judge(*a)
            finally:
                setattr(c.order, name, real)
        c.order._never_came = judged
    at = time.time()
    passes(c, 1)
    if case in ("odd_price", "undated"):
        change(c, next(iter(hid)), stopLossPrice=50000.5, **({"createdDate": "2026-12-26T08:00:00"} if case == "undated" else {}))
        hid.clear()
        passes(c, 10)
        c.check(adds() == 1 and [t[0] for t in c.told] == ["missing"] and c.order.stops_in_doubt(), "listed as another: it may be that one, none is sent", (adds(), c.told))
        return c.out, c.ws
    if case == "more":
        c.set_target(600)
        c.settle(1)
    if case == "less":
        c.set_target(180)
        c.settle(1)
    if case in ("theirs", "gone_unsaid"):
        fake.manual(c.sx, K1, "long", -2)
        if case == "gone_unsaid":
            rows = fake.read(c.sx)["accounts"][K1]["events"]
            fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))
    if case.startswith("fired"):
        fire(c)
    if case == "users_fires":
        fake.update(c.sx, lambda st: st["marks"].update(BTC=54000.0))
        fake.fire(c.sx, K1)
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
    if case.startswith("fired"):
        listed = late_rows(c) if case == "fired_late" else None
    if case == "late_in":
        hid.clear()
    if case == "halted":
        c.guard.trip_halt("t", "test")
    while time.time() - at < 110 - 30:
        passes(c, 1)
    c.check(adds() == 1, "  not again within two minutes", adds())
    if case == "restart":
        c.vw._missing_checked.clear()
        c.vw._follow_told.clear()
        c.order._begun.clear()
        c.order._absent.clear()
    if case == "seen":
        c.order.stop_is_there(c.env, SYM, "long")
        passes(c, 10)
        c.check(adds() == 1, "  nor later", adds())
        return c.out, c.ws
    if case == "late_as_sent":
        send = c.acct.send

        def listed_now(env, method, path, *a, **k):
            if path == "/v1/perpum/addTpsl":
                hid.clear()
            return send(env, method, path, *a, **k)
        c.acct.send = listed_now
        fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
        passes(c, 3)
        doc = c.order._load(c.order.TPSL_DIR, c.order._names(c.order.TPSL_DIR)[0])
        c.check(adds() == 2 and [s["at"] < (doc.get("sent") or {}).get("at", 0) or bool(s.get("spare")) for s in doc["stops"]] == [True] and len(stands_at(c)) == 1,
                "the first is known for what it is", (adds(), doc))
        return c.out, c.ws
    if case == "twice":
        fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
    if case == "less":   # it may stand: neither that close nor another stop goes till they have said
        passes(c, 10)
        c.check(adds() == 1 and len(c.un.load()) == 1 and c.legs() == {"long": 13} and [t[0] for t in c.told] == ["missing"], "asked, told that there may be none, nothing sent", (adds(), c.un.load(), c.legs(), c.told))
        c.un.resolve(SYM, 0)
    passes(c, 3)
    n = {"more": 10, "less": 3, "fixed": 3, "fixed_late": 3, "theirs": 6, "gone_unsaid": 6, "users_fires": 6}.get(case, 8)   # what closes there is Blave's first
    if case == "late_in":
        c.check(adds() == 1 and [s[1] for s in stands_at(c)] == [8] and not c.order.stops_in_doubt(), "it is recognised: no other", (adds(), stands_at(c)))
        return c.out, c.ws
    if case in ("fired", "fired_late", "gone_unsaid", "unread", "fills_unread", "halted", "twice", "judge_fills", "judge_position"):
        c.check(adds() == (2 if case == "twice" else 1), "  nor now", adds())
        if case.startswith("fired"):
            if listed:
                listed()
            passes(c, 8)
            c.check(adds() == 1 and not stands_at(c) and c.order.fired_qty(SYM, "long") == 0.008 and c.legs() == {"long": 5}, "it fired: written down, no other", (adds(), stands_at(c), c.order.fired_qty(SYM, "long"), c.legs()))
            c.set_target(0)
            c.settle(2)
            c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load(), "  the exit closes none of theirs", (c.legs(), c.book(), c.un.load()))
            return c.out, c.ws
        if case == "gone_unsaid":
            passes(c, 4)
            c.check(adds() == 1, "  nor later, while no row says what closed", adds())
            fake.update(c.sx, lambda st: st["accounts"][K1].update(events=rows))
        if case == "unread":
            while time.time() - at < 240:
                passes(c, 1)
            c.check(adds() == 1, "  one read is not enough", adds())
        if case == "halted":
            c.guard.clear_halt("test")
        passes(c, 6)
    c.check([s[1:] for s in stands_at(c) if s[0] not in first] == [(n, 50000.0, 0.0)] and adds() == (3 if case == "twice" else 2), "then one more is sent, and it stands",
            (stands_at(c), adds()))
    c.check([t[0] for t in c.told].count("missing") == 1 and [t[0] for t in c.told][-1] == "restored", "  told once that there may be none, then that it is back", c.told)
    if case == "users":
        by = fake.manual_stop(c.sx, K1, c.order._names(c.order.TPSL_DIR)[0], 8, sl=50000)
        passes(c, 3)
        c.check(sorted(s[1] for s in stands_at(c)) == [8, 8] and str(by) in [str(s[0]) for s in stands_at(c)], "one like it the user places later stays", stands_at(c))
        return c.out, c.ws
    if stood:
        if case == "flat":
            c.set_target(0)
            c.settle(2)
            passes(c, 3)
            c.check(c.legs() == {"long": 5} and [s[0] for s in stands_at(c)] == list(first), "Blave is out, its known one is off", (c.legs(), stands_at(c)))
        if case == "late_made":
            change(c, next(iter(hid)), createdDate=int((at + 300) * 1000))
        hid.clear()
        passes(c, 3)
        left = [s[1] for s in stands_at(c)]
        c.check(left == ([] if case == "flat" else [8, 8] if case == "late_made" else [n]), "the first is listed at last: one is left", stands_at(c))
    told = len(c.told)
    passes(c, 3)
    c.check([t[0] for t in c.told[told:]] == (["stops_alike"] if case == "late_made" else []) and adds() == (3 if case == "twice" else 2),
            "  nothing more is sent, nor said but that two of the same stand", (c.told[told:], adds()))
    if case in ("never", "late_after", "restart", "more", "twice"):   # the first one is still kept in mind
        c.set_target(0)
        c.settle(2)
        passes(c, 2)
        c.check(c.legs() == {"long": 5} and c.book() == 0 and not stands_at(c) and not c.un.load(), "the exit asks nothing", (c.legs(), c.book(), stands_at(c), c.un.load()))
        c.set_target(300)
        c.settle(2)
        c.check(c.legs() == {"long": 10} and c.book() == 5 and len(c.told) == told and not c.errors(), "  and the next entry is not held", (c.legs(), c.book(), c.told[told:], c.errors()))
    return c.out, c.ws


def resend_cap(case):
    """Every answer to a stop is lost: Blave sends it three times, then the user is to look, again after 6 hours. none: none stands;
    they say so, and it is sent again, counted from one. beside: the earlier one still stands, at another price. late: the third did stand,
    listed later. answered: the second is refused outright, which is an answer: counted from one."""
    c = with_stop(f"resend-cap-{case}", 0 if case == "beside" else 5, 8)
    tells(c)
    adds, had = lambda: len(c.sent("/v1/perpum/addTpsl")), 1   # noqa: E731
    lose = lambda how="lost_before": fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", how)   # noqa: E731
    if case != "beside":
        c.order.cancel_protective_orders(c.env, SYM)
        passes(c, 2)
        c.check(not stands_at(c), "none stands", stands_at(c))
    reason, tell = ("resize_unseen", None) if case == "beside" else ("missing", "restored")
    lose()
    c.check(moved(c, sl_price=51000) is not None and adds() == had + 1, "sent once, not recognised", adds())
    if case == "answered":
        for how in (["9610"], "lost_before", "lost_before"):
            lose(how)
        for _ in range(30):
            if not stands_at(c):
                passes(c, 1)
        c.check(adds() == had + 5 and [s[1:] for s in stands_at(c)] == [(8, 51000.0, 0.0)] and not c.order.stops_in_doubt(), "refused once, lost twice more, then it stands", (adds(), stands_at(c)))
        return c.out, c.ws
    for n in (2, 3):
        hid = not_listed(c) if case == "late" and n == 3 else None
        was = {s[0] for s in stands_at(c)}
        lose("lost" if hid is not None else "lost_before")
        if hid is not None:
            send = c.acct.send

            def hiding(env, method, path, *a, **k):
                try:
                    return send(env, method, path, *a, **k)
                finally:
                    hid.update(s["id"] for s in fake.stops(c.sx, K1) if str(s["id"]) not in was)
            c.acct.send = hiding
        for _ in range(12):
            if adds() < had + n:
                passes(c, 1)
        c.check(adds() == had + n, f"  sent again: {n}", adds())
        if hid is not None:
            c.acct.send = send
    passes(c, 20)
    c.check(adds() == had + 3 and [f[::3] for f in c.flags] == [(reason, None), (reason, True)] and c.order.stops_in_doubt(), "not a fourth time: told at first, and that it is not sent again", (adds(), c.flags))
    c.off += 6 * 3600
    passes(c, 2)
    c.check(adds() == had + 3 and [f[::3] for f in c.flags] == [(reason, None), (reason, True), (reason, True)], "  and are again after 6 hours", (adds(), c.flags))
    if case == "late":
        hid.clear()
        passes(c, 3)
        c.check([s[1:] for s in stands_at(c)] == [(8, 51000.0, 0.0)] and not c.order.stops_in_doubt() and c.told[-1][0] == tell, "the third is listed: it is the one", (stands_at(c), c.told))
        return c.out, c.ws
    if case == "none":
        lose()
    got = [r["result"] for r in c.order.stop_not_there(c.env, SYM, "long")]
    if case == "beside":
        passes(c, 3)
        c.check(got == ["cleared"] and [s[1:] for s in stands_at(c)] == [(8, 51000.0, 0.0)] and adds() == had + 4, "they say it is not: one more, and it stands alone", (got, stands_at(c), adds()))
        return c.out, c.ws
    passes(c, 1)
    c.check(got == ["put_back"] and adds() == had + 4, "they say there is none: one more, lost as well", (got, adds()))
    passes(c, 7)
    c.check(adds() == had + 5 and [s[1:] for s in stands_at(c)] == [(8, 51000.0, 0.0)] and c.told[-1][0] == tell, "  counted from one: sent again by itself, and it stands", (adds(), stands_at(c), c.told))
    return c.out, c.ws


def gave_up(case):
    """Blave's stop has to change, all of the position is Blave's, and no answer comes to the new one, three times: within minutes of the last
    they are told that Blave stopped, once, and again 6 hours later. grow: Blave adds 3 to its 5. price: another price is asked for. tp: a
    take-profit, and none stands. halted: orders are held by then. behind: like grow, and CoinW was busy at first, so the stop of 5 was
    already on record as not brought to size."""
    c, busy = with_stop(f"gave-up-{case}", 0, 5 if case in ("grow", "behind") else 8), [case == "behind"]
    tells(c)
    if case == "tp":
        c.order.cancel_protective_orders(c.env, SYM)
        passes(c, 2)
    adds, inner, out = [], fake.answer, events_of(c)

    def answer(st, m, p, q, a):
        if (m, p) != ("POST", "/v1/perpum/addTpsl"):
            return {"code": 29001, "msg": "busy"} if busy[0] and p.endswith("updateTpsl") else inner(st, m, p, q, a)
        if busy[0]:
            return {"code": 29001, "msg": "busy"}
        adds.append(time.time())
        return {"code": 500, "msg": "busy"}
    fake.answer = answer
    if case in ("grow", "behind"):
        c.set_target(480)
        c.settle(1)
        passes(c, 2 if case == "behind" else 0)
        c.check(bool(c.order.stuck_stops()) == (case == "behind"), "whether the old one is on record as too small", c.order.stuck_stops())
        busy[0] = False
    else:
        moved(c, **({"tp_price": 70000} if case == "tp" else {"sl_price": 51000}))

    def run(n):
        for _ in range(n):
            passes(c, 1)
            c.vw.tell_missing_stops()   # the reconciler's poll, orders held or not
    for _ in range(20):
        if len(adds) < 3:
            run(1)
    c.check(len(adds) == 3 and not any(f[3] for f in c.flags), "sent three times, nothing said of stopping yet", (adds, c.flags))
    c.check([t[0] for t in c.told] == ["failed" if case == "tp" else "resize_unseen"], "  that it is not known was, once", c.told)
    if case == "halted":
        c.guard.trip_halt("test", "test")
    reason, n = "failed" if case == "tp" else "resize_unseen", len(c.told)
    run(4)
    c.check([f[0::3] for f in c.flags[n:]] == [(reason, True)], "told within four minutes of the last", (c.flags, c.told))
    c.check(out[n:] == [{"reason": reason, "gave_up": True, "stop_kind": "tp" if case == "tp" else "sl"}] and out[:n] == [{"reason": reason}], "  the event says so, and the one before is as it was", out)
    run(20)
    c.check(len(c.told) == n + 1 and len(adds) == 3, "  once, and it is not sent again", (c.told, adds))
    if case in ("grow", "behind"):   # what Blave buys on top has no stop either: the same notice covers it, no other
        c.set_target(600)
        c.settle(2)
        run(12)
        c.check(c.book() == 10 and len(c.told) == n + 1, "Blave adds to it: nothing else is said of that stop", (c.book(), c.told))
    c.off += 6 * 3600
    run(2)
    c.check([f[0::3] for f in c.flags[n:]] == [(reason, True)] * 2, "  and again 6 hours later", c.flags)
    return c.out, c.ws


def gave_up_answer(case):
    """Three of Blave's stops land, CoinW answers none and lists none, and Blave has stopped sending: the user sees them in the app, settles on
    one as asked (references/lib.md) and says so. off: the earlier one stands, they cancel the three: it follows Blave's part again. on: there
    was none, they keep one: nothing more is said or sent."""
    c = with_stop(f"gave-up-says-{case}", 0, 5 if case == "off" else 8)
    tells(c)
    if case == "on":
        c.order.cancel_protective_orders(c.env, SYM)
        passes(c, 2)
    hid, real, landed = not_listed(c), fake.answer, []

    def answer(st, m, p, q, a):
        if (m, p) != ("POST", "/v1/perpum/addTpsl"):
            return real(st, m, p, q, a)
        real(st, m, p, q, a)
        landed.append(a["stops"][-1]["id"])
        hid.add(landed[-1])
        return {"code": 500, "msg": "busy"}
    fake.answer = answer
    if case == "off":
        c.set_target(480)
        c.settle(1)
    else:
        moved(c, sl_price=51000)

    def run(n):
        for _ in range(n):
            passes(c, 1)
            c.vw.tell_missing_stops()
    for _ in range(24):
        if not any(f[3] for f in getattr(c, "flags", [])):
            run(1)
    c.check(len(landed) == 3 and c.flags[-1][3], "three are there, none is known to be, and they are asked to look", (landed, c.flags))
    fake.answer = real
    gone = set(landed) if case == "off" else set(landed[:2])
    fake.update(c.sx, lambda st: st["accounts"][K1].update(stops=[s for s in st["accounts"][K1]["stops"] if s["id"] not in gone]))
    n = len(c.told)
    got = [(r["result"], len(r["standing"])) for r in (c.order.stop_not_there if case == "off" else c.order.stop_is_there)(c.env, SYM, "long")]
    c.check(got == [("cleared", 1) if case == "off" else ("seen", 0)], "what the answer comes to", got)
    run(12)
    c.off += 6 * 3600
    run(12)
    if case == "off":
        c.check([s[1:3] for s in stands_at(c)] == [(8, 50000.0)], "the earlier one is at Blave's part now, alone", stands_at(c))
    else:
        c.check([s["id"] for s in fake.read(c.sx)["accounts"][K1]["stops"] if s["triggerStatus"] == 0] == landed[2:], "the one they kept stays, no other is sent", (landed, fake.read(c.sx)["accounts"][K1]["stops"], c.told[n:]))
    c.check(c.told[n:] == [], "  and nothing more is said", c.told[n:])
    return c.out, c.ws


def stop_and_hand(hand, user, start):
    """Blave 8 with a stop of 6, trading paused: the stop fires, and the user closes `hand` more. start: wait = no more than what waits for a
    signal anyway, catch = 補齊部位. What the stop closed is never bought back; `hand` only by 補齊部位; the exit sells what is left."""
    c = with_stop(f"stop-and-hand-{hand}-{user}-{start}", user, 6)
    quiet(c, 130)
    c.set_target(480)
    c.round()
    c.wait()
    c.check(stop_sizes(c) == [6] and c.legs() == {"long": user + 8}, "the start", (stop_sizes(c), c.legs()))
    c.guard.trip_halt("t", "test")
    fire(c)
    fake.manual(c.sx, K1, "long", -hand)

    def rounds(n):
        for _ in range(n):
            c.off += 9
            pass_(c)
    rounds(40)
    row = json.load(open("state/hand_close.json"))["changes"]
    c.check([(r["from"], r["to"]) for r in row] == [(0.008, round(0.008 - hand / 1000, 3))] and c.vw.book_stop_qty(SYM, "long") == round(0.002 - hand / 1000, 3),
            "off the book by what the user closed, the start dialog says so", (row, c.book(), c.vw.book_stop_qty(SYM, "long")))
    if start == "catch":
        os.remove("state/signal_gate.json")
    c.guard.clear_halt("test")
    rounds(40)
    back = hand if start == "catch" else 0
    c.check(c.legs().get("long", 0) == user + 2 - hand + back, f"{back} bought back", c.legs())
    c.set_target(0)
    rounds(40)
    c.check(c.legs() == ({"long": user} if user else {}) and c.book() == 0 and not c.un.load(), "the exit sells the rest of Blave's, the user's stay", (c.legs(), c.book()))
    c.set_target(300)
    rounds(8)
    c.check(c.legs() == {"long": user + 5} and c.vw.book_stop_qty(SYM, "long") == 0.005, "  and the next 5 are all Blave's", (c.legs(), c.vw.book_stop_qty(SYM, "long")))
    return c.out, c.ws


def closed_whole(case):
    """Paused, all of Blave's 8 are gone with the position, its stop with them. by hand (catch; quick: started a round later; own: and the
    user's 5 as well): the start decides like after any close by hand, 補齊部位 buys them back, 等新訊號 (wait) does not. What a stop closed, or may
    have (its row late, missing, or saying something else; part of it), is not bought back before a new signal; nor is what was closed by
    hand while it ran."""
    u, stop, back = 5 if case in ("own", "stop_own") else 0, case.startswith("stop"), case in ("catch", "quick", "own", "part_blaves")
    c, inner, hide = with_stop(f"closed-whole-{case}", u, 8), fake.answer, [case in ("stop_late", "stop_missing", "stop_part", "stop_own")]
    tells(c)
    passes(c, 6)

    def answer(st, m, p, q, a):
        got = inner(st, m, p, q, a)
        if p in ("/v1/perpum/positions/history", "/v1/perpum/orders/history") and isinstance(got.get("data"), dict):
            rows = [dict(r) for r in got["data"].get("rows") or [] if not hide[0] or r.get("liquidateBy") != "stopLoss"]
            for r in rows:
                if case == "stop_unsaid" and r.get("liquidateBy") == "stopLoss":
                    r["liquidateBy"] = "liquidation"
            got["data"] = {**got["data"], "rows": rows}
        return got
    fake.answer = answer
    if case == "part_blaves":   # Blave sold 3 of 11 itself before: its own closes are in the rows as well
        c.set_target(660)
        c.settle()
        c.set_target(480)
        c.settle()
        passes(c, 4)
    if case != "running":
        c.guard.trip_halt("the user", "web")
        passes(c, 4)
    if case == "stop_part":   # the user closes 5 by hand, and the stop takes the last 3: no row says so
        fake.manual(c.sx, K1, "long", -5)
    if case == "stop_own":   # they close as many as Blave had, and the stop takes the last 5, their own among them: no row says so
        fake.manual(c.sx, K1, "long", -8)
    if stop:
        fire(c)
    else:
        fake.manual(c.sx, K1, "long", -8 - u)
    c.check(not c.legs(), "the position is gone", c.legs())
    passes(c, 1 if case == "quick" else 24)
    if case == "stop_late":
        hide[0] = False
        passes(c, 4)
    if case not in ("running", "quick"):
        c.check(c.book() == (0 if back or case == "wait" else 8), "  off the book while still paused" if back or case == "wait" else "  kept in it, as what a stop took", c.book())
    if case != "running":
        if case == "wait":
            with open("state/signal_gate.json", "w") as f:
                json.dump({STRATEGY: 1.0}, f)
        elif os.path.exists("state/signal_gate.json"):
            os.remove("state/signal_gate.json")
        c.guard.clear_halt("web")
        c.pf._book_check = c.pf._book_check_stat = None   # each start is another process
    passes(c, 40)
    n = 8 if back else 0
    c.check(c.legs() == ({"long": n} if n else {}), f"{n} bought back", (c.legs(), c.book()))
    if back:
        c.check(c.book() == 8 and c.vw.book_stop_qty(SYM, "long") == 0.008, "  and all of them are Blave's", (c.book(), c.vw.book_stop_qty(SYM, "long")))
        moved(c, sl_price=50000)
        c.check(stop_sizes(c) == [8], "  a stop for them is taken", stop_sizes(c))
    fake.manual(c.sx, K1, "long", 4, lev=5)
    passes(c, 4)
    c.set_target(0)
    passes(c, 12)
    c.check(c.legs() == {"long": 4} and c.book() == 0 and not stop_sizes(c), "the exit sells none of what the user opened since", (c.legs(), c.book(), stop_sizes(c)))
    if os.path.exists("state/signal_gate.json"):
        os.remove("state/signal_gate.json")
    c.set_target(300)
    passes(c, 4)
    c.check(c.legs() == {"long": 9} and c.vw.book_stop_qty(SYM, "long") == 0.005, "  and the next signal is taken", (c.legs(), c.vw.book_stop_qty(SYM, "long")))
    return c.out, c.ws


CLOSED_WHOLE = ("catch", "quick", "own", "part_blaves", "wait", "running", "stop", "stop_late", "stop_missing", "stop_unsaid", "stop_part", "stop_own")


def cap_first(case):
    """No answer to any of three sends of Blave's stop, and only then is the first one listed. It is Blave's, and nothing is in doubt: it
    follows its part. less, more: what Blave does then. third: the last one stands as well and is listed after it: one is left. fixed: a stop
    of a quantity a strategy gave. made_late: Blave is down to 3 before the second send, once they answered that the first closed nothing, and CoinW made the first one (8) a minute and a
    half late: it may be the user's, the last send stays in doubt, and they are told that one is too large."""
    c = Chain(f"cap-first-{case}")
    fake.manual(c.sx, K1, "long", 20, lev=5)
    c.set_target(480)
    c.settle()
    tells(c)
    hid, real, sent = not_listed(c), fake.answer, []

    def answer(st, m, p, q, a):
        if (m, p) != ("POST", "/v1/perpum/addTpsl"):
            return real(st, m, p, q, a)
        sent.append(None)
        if len(sent) == 1 or len(sent) == 3 and case == "third":
            real(st, m, p, q, a)
            hid.add(a["stops"][-1]["id"])
            sent[-1] = a["stops"][-1]["id"]
            a["stops"][-1]["createdDate"] += 90_000 if case == "made_late" else 0
        return {"code": 500, "msg": "busy"}
    fake.answer = answer
    moved(c, sl_price=50000, **({"qty": 0.008} if case == "fixed" else {}))
    if case == "made_late":
        c.set_target(180)
        c.settle(1)
        passes(c, 6)
        c.check(len(c.un.load()) == 1 and c.legs() == {"long": 28} and len(sent) == 1, "the first was sent and never listed: asked before anything is sold", (c.un.load(), c.legs(), sent))
        for pid in list(c.un.load()):
            c.un.resolve(SYM, 0, park_id=pid)
    passes(c, 24)
    c.check(len(sent) == 3 and c.order.stops_in_doubt() and [f[::3] for f in c.flags] == [("missing", None), ("missing", True)], "three sends, none known to stand: they are told", (sent, c.flags))
    hid.discard(sent[0])
    if case == "made_late":
        c.told.clear()
        passes(c, 12)
        c.check(c.order.stops_in_doubt() and c.told == [("restored", None, None, None, None), ("left_to_user", "down", "50,000", "0.008 BTC", None)] and c.shown["contracts"] == 3
                and c.shown.get("maybe_yours") and len(sent) == 3 and [s[1] for s in stands_at(c)] == [8], "one of 8 is listed that may be theirs, for 3 of Blave's: told, once", (c.told, c.shown, stands_at(c)))
        return c.out, c.ws
    passes(c, 2)
    c.check(not c.order.stops_in_doubt() and [t[0] for t in c.told] == ["missing", "missing", "restored"], "the first is listed: nothing is in doubt", (c.order.stops_in_doubt(), c.told))
    hid.clear()
    if case != "fixed":
        c.set_target(180 if case in ("less", "third") else 600)
        c.settle(2)
    passes(c, 4)
    n = 8 if case == "fixed" else 3 if case in ("less", "third") else 10
    c.check([s[1:3] for s in stands_at(c)] == [(n, 50000.0)] and len(sent) == 3, "  one stands, at Blave's part", stands_at(c))
    c.off += 6 * 3600
    passes(c, 2)
    c.check([t[0] for t in c.told] == ["missing", "missing", "restored"], "  and nothing more is said", c.told)
    if case == "less":
        fire(c)
        passes(c, 6)
        c.check(c.legs() == {"long": 20} and not c.told[3:], "it fires: none of theirs goes", (c.legs(), c.told))
    return c.out, c.ws


def lost_fires(case):
    """Blave has 8 with a stop at 50,000 whose answer was lost, beside 20 of the user's; CoinW has that stop and never lists it, and the
    one sent again stands. moved: Blave's is at 49,000 by then. out: Blave went out, and is in again with no stop. That first one
    fires: it closed what Blave has, and the next exit takes none of theirs. both: Blave's at 51,000 fires, and that first one after it,
    on 8 of theirs: they are told of that one. both_mute: … once a notice gets out again. other_first: that first one fires first, and
    Blave's at 49,000 after it; nameless: … and no row says which stop made it."""
    c = Chain(f"lost-fires-{case}")
    fake.manual(c.sx, K1, "long", 20, lev=5)
    c.set_target(480)
    c.settle()
    hid, seq = not_listed(c), fake.read(c.sx)["seq"] + 1
    hid.add(seq)
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost")
    moved(c, sl_price=50000)
    first = fake.stops(c.sx, K1)[0]["id"]
    hid.add(first)
    passes(c, 5)
    c.check(len(fake.stops(c.sx, K1)) == 2, "sent again: two are there, one is listed", fake.stops(c.sx, K1))
    if case == "out":
        c.set_target(0)
        c.settle(3)
        passes(c, 3)
        c.set_target(480)
        c.settle(2)
    else:
        moved(c, sl_price=51000 if case.startswith("both") else 49000)
    c.check(c.legs() == {"long": 28}, "Blave has 8", c.legs())
    if case in ("other_first", "nameless"):
        tells(c)
        fake.update(c.sx, lambda st: st.update(no_maker=case == "nameless"))
        for mark, left in ((49500.0, 20), (48500.0, 12)):
            fake.update(c.sx, lambda st, m=mark: st["marks"].update(BTC=m))
            fake.fire(c.sx, K1)
            c.check(c.legs() == {"long": left}, f"{mark:,.0f}: 8 more are closed", c.legs())
            passes(c, 1, 1)
        passes(c, 8)
        took = [x for x in c.told if x[0] == "took_yours"]
        c.check(len(took) == 1 and took[0][3] == "0.008 BTC" and c.shown["qty"] == "0.008 BTC", "8 of theirs: told of 8, once", c.told)
        return c.out, c.ws
    if case.startswith("both"):
        tells(c)
        fake.update(c.sx, lambda st: st["marks"].update(BTC=50500.0))
        fake.fire(c.sx, K1)
        passes(c, 1, 1)
        c.check(c.legs() == {"long": 20} and not c.told, "Blave's own fires: its 8, nothing to tell", (c.legs(), c.told))
        fake.update(c.sx, lambda st: st["marks"].update(BTC=49500.0))
        fake.fire(c.sx, K1)
        if case == "both_mute":
            from lib import events, notify
            out = events.emit, notify.send_text
            events.emit = notify.send_text = lambda *a, **k: False
            passes(c, 4)
            events.emit, notify.send_text = out
            c.told.clear()
        passes(c, 8)
        passes(c, 2, 700)
        c.check(c.legs() == {"long": 12} and [x[:4] for x in c.told] == [("took_yours", None, "50,000", "0.008 BTC")] and c.shown["qty"] == "0.008 BTC", "the first one closes 8 of theirs: told, once", (c.legs(), c.told))
        return c.out, c.ws
    fake.update(c.sx, lambda st: st["marks"].update(BTC=49500.0))
    fake.fire(c.sx, K1)
    c.check(c.legs() == {"long": 20}, "the first one fires", c.legs())
    c.set_target(180)
    c.settle(2)
    c.check(c.legs() == {"long": 20}, "Blave reduces: none of theirs goes", (c.legs(), c.book(), c.order.fired_qty(SYM, "long")))
    c.set_target(0)
    c.settle(3)
    passes(c, 3)
    c.check(c.legs() == {"long": 20} and c.order.fired_qty(SYM, "long") in (0, 0.008) and not c.un.load(), "nor when it is out", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def alike_fixed(case):
    """A strategy that trades by itself (its position is in no book) opens 8 with a stop; the answer to that is lost, and CoinW makes it
    a minute and a half late: with the one sent again there are two, both Blave's. The user has 5 more: they are asked. alone: the
    user has none. less: the strategy goes down to 5 before both fire. unlisted: both fire before the first is ever listed. rest: … and the user
    has 20, so the position stays; rest_rows, rest_first: … and CoinW lists what the second
    one closed two minutes later, or what the first one did."""
    c = Chain(f"alike-fixed-{case}")
    if case != "alone":
        fake.manual(c.sx, K1, "long", 20 if case.startswith("rest") else 5, lev=5)
    tells(c)
    hid, real, first = not_listed(c), fake.answer, []

    def answer(st, m, p, q, a):
        got = real(st, m, p, q, a)
        if (m, p) == ("POST", "/v1/perpum/addTpsl") and not first:
            first.append(a["stops"][-1]["id"])
            a["stops"][-1]["createdDate"] += 90_000
            hid.add(first[0])
            return {"code": 500, "msg": "busy"}
        return got
    fake.answer = answer
    try:
        c.order.open_position(c.env, SYM, "long", 0.008, sl_price=50000)
    except c.order.ProtectionFailed:
        pass
    for _ in range(12):
        if len(stands_at(c)) < 2:
            passes(c, 1)
    if case.startswith("rest"):
        c.told.clear()
        fire(c)
        if case != "rest":
            got, late = fake.answer, fake.read(c.sx)["accounts"][K1]["events"][case == "rest_first"]["orderId"]
            fake.answer = lambda st, m, p, q, a: got(st, m, p, q, {**a, "events": [x for x in a["events"] if x["orderId"] != late]}) if p == "/v1/perpum/positions/history" else got(st, m, p, q, a)
            passes(c, 4)
            c.check(not c.told, "one row so far: it closed what the strategy had", c.told)
            fake.answer = got
        passes(c, 6)
        passes(c, 2, 700)
        c.check(c.legs() == {"long": 12} and c.told == [("took_yours", None, "50,000", "0.008 BTC", None)] and c.shown["qty"] == "0.008 BTC", "the two closed 8 of theirs: said, once", (c.legs(), c.told, c.shown))
        return c.out, c.ws
    if case == "unlisted":
        c.told.clear()
        fire(c)
        passes(c, 6)
        c.check(not c.legs() and c.told == [("took_yours", None, "50,000", "0.008 BTC", None)] and c.shown["qty"] == "0.005 BTC", "one was sent again for the other: what the two closed of theirs is said", (c.legs(), c.told, c.shown))
        return c.out, c.ws
    hid.clear()
    c.told.clear()
    passes(c, 14)
    asked = [("stops_alike", None, "50,000", "0.008 BTC", None)]
    c.check(len(stands_at(c)) == 2 and c.told == (asked if case != "alone" else []), "asked to leave one, once" if case != "alone" else "all of it is Blave's: not asked", (stands_at(c), c.told))
    if case == "two":
        fire(c)
        passes(c, 6)
        c.check(not c.legs() and c.told == [*asked, ("took_yours", None, "50,000", "0.008 BTC", None)] and c.shown["qty"] == "0.005 BTC", "both fire: what one of them closed of theirs is said", (c.legs(), c.told))
    if case == "less":
        c.order.close_position_partial(c.env, SYM, "long", 0.003)
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000, qty=0.005)
        c.told.clear()
        fire(c)
        passes(c, 6)
        c.check(not c.legs() and [t[0] for t in c.told] == ["took_yours"] and c.shown["qty"] == "0.005 BTC", "the two are not the same any more: said as well", (c.legs(), c.told, c.shown))
    return c.out, c.ws


def alike(case):
    """A stop of Blave's was sent twice and the second stands (A); then one of the same price and quantity is listed that may be the first
    or the user's (B). Two minutes later they are asked to leave one. Whatever they do, and whatever they were told, Blave never changes or
    cancels B: with A gone it is the stop there is, and they hear of it when it does not fit Blave's part, and when Blave is out.
    a, b, both, apart (B, and A later): which they take off. stay: neither. restart: … and the process is another. again: a third one comes. price: Blave's was
    moved first. exit: Blave is to be out right after they took A off. fired: A fires while B stands. early: A goes before they
    are asked. alone: all of the position is Blave's: not asked. more: Blave adds 2, and A has them. own: they close 2 as well: off Blave's part, as whose went is not told. newer: B is off, and A goes before
    they are asked of a third. back: Blave was out in between, and A is one it placed since. found: the first one is
    listed after they were asked, made when it was sent: that one goes, and it is still theirs to choose."""
    c = Chain(f"alike-{case}")
    user = 0 if case == "alone" else 5
    if user:
        fake.manual(c.sx, K1, "long", user, lev=5)
    c.set_target(480)
    c.settle()
    tells(c)
    hid = not_listed(c)
    if case == "found":
        hid.add(fake.read(c.sx)["seq"] + 1)
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost" if hid else "lost_before")
    moved(c, sl_price=50000)
    for _ in range(12):
        if len(stands_at(c)) <= len(hid):
            passes(c, 1)
    a, pid = stands_at(c)[-1][0], c.order._names(c.order.TPSL_DIR)[0]
    another = lambda: str(fake.manual_stop(c.sx, K1, pid, 8, sl=50000))   # noqa: E731
    b, adds = another(), lambda: len(c.sent("/v1/perpum/addTpsl"))   # noqa: E731
    ids, was = lambda: [s[0] for s in stands_at(c) if int(s[0]) not in hid], adds()   # noqa: E731
    c.told.clear()
    passes(c, 3)
    c.check(not c.told and ids() == [a, b], "both stay, nothing said within two minutes", (c.told, stands_at(c)))
    asked = [("stops_alike", None, "50,000", "0.008 BTC", None)]
    out = lambda: (c.set_target(0), c.settle(3), passes(c, 4))   # noqa: E731
    if case == "early":
        by_app(c, int(a))
        passes(c, 8)
        c.check(ids() == [b] and adds() == was and not [t for t in c.told if t[0] == "stops_alike"], "one is left before they were asked: it is not taken for Blave's", (stands_at(c), adds(), c.told))
        return c.out, c.ws
    passes(c, 12)
    if case == "alone":
        c.check(not c.told and ids() == [a, b], "it takes nothing of theirs: not asked", (c.told, stands_at(c)))
        return c.out, c.ws
    c.check(c.told == asked and c.shown["contracts"] == 8 and c.shown["count"] == 2 and ids() == [a, b], "asked once, with price, quantity and how many; both stay", (c.told, c.shown, stands_at(c)))
    if hid:
        hid.clear()
        passes(c, 3)
        c.check(ids() == [a, b], "the first send is listed: it goes, two are left as they were", stands_at(c))
    if case in ("newer", "back"):
        if case == "newer":
            by_app(c, int(b))
            passes(c, 1)
            b = another()
        else:
            out()
            c.set_target(480)
            c.settle(2)
            moved(c, sl_price=50000)
            a, was = next(s[0] for s in stands_at(c) if s[0] != b), adds()
        passes(c, 1)
        c.told.clear()
        c.check(sorted(ids()) == sorted([a, b]), "two of the same again", stands_at(c))
        by_app(c, int(a))
        passes(c, 8)
        c.check(ids() == [b] and adds() == was, "the one left is not taken for Blave's: of this one they were not asked", (stands_at(c), adds()))
        out()
        c.check(c.legs()["long"] >= 5 and ids() == [b], "  it stays when Blave is out", (c.legs(), stands_at(c)))
        return c.out, c.ws
    d = case == "again" and another()
    passes(c, 10)
    c.check(c.told == asked, "  not at once when a third one comes" if d else "  once", c.told)
    c.off += 6 * 3600
    passes(c, 2)
    c.check(d or c.told == asked, "  nor again after 6 hours", c.told)
    c.told.clear() if not d else c.told.pop(0)
    if case == "again":
        passes(c, 2)
        c.check([t[0] for t in c.told] == ["stops_alike"] and c.shown["count"] == 3 and ids() == [a, b, d], "  6 hours after the last time they are asked again", (c.told, c.shown, stands_at(c)))
        by_app(c, int(a))
        passes(c, 4)
        by_app(c, int(b))
        passes(c, 4)
        c.check(ids() == [d] and adds() == was, "  they leave the last", (stands_at(c), adds()))
        b = d
        c.told.clear()
    if case == "restart":
        for x in (c.vw._missing_checked, c.vw._follow_told, c.vw._alike_checked, c.order._begun, c.order._absent):
            x.clear()
        passes(c, 8)
        c.check(not c.told and ids() == [a, b], "another process: not asked again", (c.told, stands_at(c)))
    if case == "more":
        c.set_target(600)
        c.settle(2)
        passes(c, 12)
        c.check([s[:2] for s in stands_at(c)] == [(a, 10), (b, 8)] and not c.told, "Blave's own is at its part: of the other one there is nothing to say", (stands_at(c), c.told))
        return c.out, c.ws
    if case == "own":
        down = ("left_to_user", "down", "50,000", "0.008 BTC", None)
        less = lambda: [(e["kind"], e["qty"], e["left"]) for e in json.load(open("manager/order_errors.json")) if str(e.get("kind")).startswith("ledger_")]   # noqa: E731
        fake.manual(c.sx, K1, "long", -2)
        passes(c, 3)
        c.check(c.legs() == {"long": 11} and c.book() == 6 and less() == [("ledger_short", 0.002, 0.006)], "what they closed comes off Blave's: 6, said once", (c.legs(), c.book(), less()))
        by_app(c, int(a))
        n = len(c.sent())
        passes(c, 4)
        c.check(stands_at(c) == [(b, 8, 50000.0, 0.0)] and c.told == [down] and c.shown["contracts"] == 6, "  theirs is left as it is, and they are told what to set", (stands_at(c), c.told, c.shown))
        out()
        c.check(c.legs() == {"long": 5} and c.book() == 0 and stands_at(c) == [(b, 8, 50000.0, 0.0)] and not c.un.load(), "  Blave is out: it stays as it was", (c.legs(), c.book(), stands_at(c), c.un.load()))
        c.check(c.told == [down, ("left_to_user", "closed", "50,000", "0.008 BTC", None)] and less() == [("ledger_short", 0.002, 0.006)], "  and they are told so once", (c.told, less()))
        c.check(adds() == was and stop_moves(c, n) == "", "  Blave sent nothing for any stop since", c.sent()[n:])
        return c.out, c.ws
    if case == "price":
        moved(c, sl_price=51000)
        passes(c, 1)
        c.check([s[2] for s in stands_at(c)] == [51000.0, 50000.0], "Blave's is at another price", stands_at(c))
        a = next(s[0] for s in stands_at(c) if s[2] == 51000)
    if case == "fired":
        of = lambda st: st["accounts"][K1]["stops"]   # noqa: E731
        kept = next(s for s in fake.stops(c.sx, K1) if str(s["id"]) == b)
        fake.update(c.sx, lambda st: of(st).remove(next(s for s in of(st) if str(s["id"]) == b)))
        fire(c)
        fake.update(c.sx, lambda st: of(st).append(kept))
        passes(c, 8)
        c.check(c.legs() == {"long": 5} and c.order.fired_qty(SYM, "long") == 0.008 and ids() == [b] and adds() == was, "Blave's fired: written down, the other stays", (c.legs(), c.order.fired_qty(SYM, "long"), stands_at(c), adds()))
        out()
        c.check(c.legs() == {"long": 5} and c.book() == 0 and ids() == [b] and [t[:2] for t in c.told].count(("left_to_user", "closed")) == 1, "  Blave is out, and they are told it stays", (c.legs(), c.book(), stands_at(c), c.told))
        return c.out, c.ws
    if case == "stay":
        out()
        passes(c, 10)
        c.check(c.legs() == {"long": 5} and ids() == [b] and [t[:2] for t in c.told] == [("left_to_user", "closed")], "Blave is out: its own is off, the other stays and they are told so once", (c.legs(), stands_at(c), c.told))
        return c.out, c.ws
    if case in ("b", "apart"):
        by_app(c, int(b))
        b = a
        if case == "apart":
            passes(c, 4)
            by_app(c, int(a))
    elif case != "again":
        by_app(c, int(a))
    if case in ("both", "apart"):
        if case == "both":
            by_app(c, int(b))
        passes(c, 10)
        off = [("no_stop_by_user", "cancelled", "50,000", "0.008 BTC", None)]
        c.check(not ids() and adds() == was and c.told == off, "they took both off: none is placed, and they are told, as with any they take off", (stands_at(c), adds(), c.told))
        out()
        c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load() and c.told == off, "  and the exit asks nothing", (c.legs(), c.book(), c.un.load(), c.told))
        return c.out, c.ws
    before, up = len(c.sent()), [("left_to_user", "up", "50,000", "0.008 BTC", None)]
    if case != "exit":
        passes(c, 4)
        c.check(ids() == [b] and adds() == was and not c.told and stands_at(c)[0][1:3] == (8, 50000), "one is left: none placed, nothing said", (stands_at(c), adds(), c.told))
        c.set_target(600)
        c.settle(2)
        passes(c, 3)
        if case == "b":
            c.check(ids() == [b] and stands_at(c)[0][1] == 10 and not c.told, "  Blave's own follows what Blave adds", (stands_at(c), c.told))
        else:
            c.check(ids() == [b] and stands_at(c)[0][1] == 8 and c.told == up and c.shown["contracts"] == 10, "  Blave adds: it is left as it is, and they are told what to set", (stands_at(c), c.told, c.shown))
    out()
    if case == "b":
        c.check(c.legs() == {"long": user} and c.book() == 0 and not ids() and not c.told and not c.un.load(), "  and goes with Blave", (c.legs(), c.book(), stands_at(c), c.told, c.un.load()))
        return c.out, c.ws
    c.check(c.legs() == {"long": user} and c.book() == 0 and stands_at(c) == [(b, 8, 50000.0, 0.0)] and not c.un.load(), "  Blave is out: it stays as it was", (c.legs(), c.book(), stands_at(c), c.un.load()))
    c.check(c.told == [*(up if case != "exit" else []), ("left_to_user", "closed", "50,000", "0.008 BTC", None)], "  and they are told so once", c.told)
    c.check(stop_moves(c, before) == "", "  Blave sent nothing for any stop since", c.sent()[before:])
    return c.out, c.ws


def touched(c, sid):
    """What Blave has sent for that stop: changes and cancels."""
    return [s for s in c.sent() if (s["path"] == "/v1/perpum/updateTpsl" or s["method"] == "DELETE") and str(s["body"].get("id")) == str(sid)]


def may_be_theirs(case):
    """The answer to Blave's stop (8 at 50,000, the user has 20 more) is lost and none is listed; a minute and a half later the user sets one
    just like it. It may be Blave's or theirs: it counts as the stop there is, and Blave leaves it alone.
    stay, less, more, again (asked for at the same price), moved (at another), removed (they take it off), restart, unread (the position is
    not listed for a minute), dropped (CoinW takes it off with a close of Blave's), fires.
    often: Blave's part changes three times within 6 hours. near_less: near, and Blave reduces before they are asked.
    unlisted: Blave reduces and the list does not read. out_unlisted: … or goes out.
    came: Blave's own was there all along, listed after it. near: … and theirs is made half a minute after Blave's.
    there, not_there: what they answer when asked; there_less: … as Blave is to reduce and waits for that answer: they are told the number of now, and the one after it once. mute: no notice gets out. fixed: a strategy's own, out of any book; fixed_less: … which goes
    down to 5, and it fires before they are told; fixed_out: … or closes it all; fixed_lots: … which opens another lot, and that one's stop fires;
    fixed_price, fixed_price_soon: … which goes down to 5 with a stop at 49,000, and this one fires: told before, or not yet."""
    c = Chain(f"may-be-theirs-{case}")
    fake.manual(c.sx, K1, "long", 20, lev=5)
    tells(c)
    hid, real, out = not_listed(c), fake.answer, events_of(c)
    came = case in ("came", "near", "near_less")
    if came:
        hid.add(fake.read(c.sx)["seq"] + (2 if case == "fixed" else 1))
    if case.startswith("fixed"):
        n = [0]

        def answer(st, m, p, q, a):
            n[0] += (m, p) == ("POST", "/v1/perpum/addTpsl")
            return {"code": 500, "msg": "busy"} if (m, p) == ("POST", "/v1/perpum/addTpsl") and n[0] == 1 else real(st, m, p, q, a)
        fake.answer = answer
        try:
            c.order.open_position(c.env, SYM, "long", 0.008, sl_price=50000)
        except c.order.ProtectionFailed:
            pass
    else:
        c.set_target(480)
        c.settle()
        hid.clear()
        if came:
            hid.add(fake.read(c.sx)["seq"] + 1)
        fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost" if came else "lost_before")
        moved(c, sl_price=50000)
    pid, adds = c.order._names(c.order.TPSL_DIR)[0], lambda: len(c.sent("/v1/perpum/addTpsl"))   # noqa: E731
    passes(c, 1 if case.startswith("near") else 3)
    c.off += 0 if case.startswith("near") else 5
    if case == "there_less":
        c.set_target(180)
        c.settle(1)
    b = str(fake.manual_stop(c.sx, K1, pid, 8, sl=50000))
    was, is_b = adds(), lambda: [s for s in stands_at(c) if s[0] == b] == [(b, 8, 50000.0, 0.0)]
    if case in ("there", "not_there"):
        got = [(r["result"], r.get("now"), r["standing"]) for r in (c.order.stop_is_there if case == "there" else c.order.stop_not_there)(c.env, SYM, "long")]
        c.check(got == [("seen", 0.008, [])], "one is listed that may be it: Blave leaves it to them", got)
    if case == "there_less":
        got = [(r["result"], r.get("now")) for r in c.order.stop_is_there(c.env, SYM, "long")]
        c.told.clear()
        passes(c, 12)
        c.check(got == [("seen", 0.008)] and is_b() and [x[0] for x in c.told] == ["restored", "left_to_user"] and c.shown["contracts"] == 3 and c.legs() == {"long": 23},
                "Blave has 8 still, its close waits for them: that is what it is to be; 5 go then, and they are told of the 3 once", (got, stands_at(c), c.told, c.shown, c.legs()))
        return c.out, c.ws
    if case == "mute":
        from lib import events, notify

        def no(*a, **k):
            raise RuntimeError("no way out")
        events.emit, notify.send_text = lambda *a, **k: False, no
    passes(c, 4)
    c.told.clear()
    left = lambda *k: [("left_to_user", x, "50,000", "0.008 BTC", None) for x in k]   # noqa: E731
    c.check(not c.order.stops_in_doubt() and is_b() and len(stands_at(c)) == 1 + came and adds() == was, "it is listed: nothing in doubt, none sent", (c.order.stops_in_doubt(), stands_at(c), adds()))
    want = []
    if came:
        a = next(s[0] for s in stands_at(c) if s[0] != b)
        hid.clear()
        passes(c, 1 if case == "near_less" else 8)
        if case in ("came", "near_less"):
            c.check(not c.told, "Blave's own is listed: the other one is known to be theirs", c.told)
        else:
            c.check([t[0] for t in c.told] == ["stops_alike"] and c.shown["count"] == 2, "two made about when it was sent: they are asked", (c.told, c.shown))
        c.told.clear()
        c.set_target(180)
        c.settle(2)
        passes(c, 9 if case == "near_less" else 3)
        c.check(is_b() and next(s[1] for s in stands_at(c) if s[0] == a) == (3 if case == "came" else 8), "Blave reduces: its own follows, theirs does not" if case == "came" else "Blave reduces: neither follows", stands_at(c))
        want = left("down") if case.startswith("near") else []
    if case in ("less", "more"):
        c.set_target(180 if case == "less" else 600)
        c.settle(2)
        passes(c, 4)
        want = left("down" if case == "less" else "up")
        c.check(is_b() and c.told == want and c.shown["contracts"] == (3 if case == "less" else 10) and adds() == was, "it stays as it is, they are told what to set, once", (stands_at(c), c.told, c.shown))
    if case == "often":
        for n in (180, 120, 240):
            c.set_target(n)
            c.settle(2)
            passes(c, 12)
            c.check(c.told == left("down") and c.shown["contracts"] == 3, "told of the first number, and of no other for 6 hours", (n, c.told, c.shown))
        c.off += 6 * 3600
        passes(c, 12)
        c.check(is_b() and c.told == left("down", "down") and c.shown["contracts"] == 4, "  then of what it is by now, once", (c.told, c.shown))
        want = left("down", "down")
    if case in ("unlisted", "out_unlisted"):
        on = [False]
        unanswered_get(c, "/v1/perpum/TPSL", lambda: on[0])
        c.set_target(180 if case == "unlisted" else 0)
        c.round()
        c.wait()
        on[0] = True
        passes(c, 10)
        said = [("left_to_user", "down", "50,000", "0.008 BTC", None, "unsure")] if case == "unlisted" else [("failed", None, "50,000", "0.008 BTC", None, "unsure")]
        c.check(c.told == said and c.whys[-1] is None and c.shown.get("contracts") == (3 if case == "unlisted" else None), "told once that Blave does not change it, not that it tries again"
                if case == "unlisted" else "Blave is out: told that it may stand", (c.told, c.whys, c.shown))
        on[0] = False
        passes(c, 8)
        want = said + (left("closed") if case == "out_unlisted" else [])
        c.check(out[-1] == ({"reason": "left_to_user", "change": "closed", "maybe_yours": True} if case == "out_unlisted"
                            else {"reason": "left_to_user", "change": "down", "unsure": True, "maybe_yours": True, "contracts": 3}), "  the event has whose it may be", out)
        c.check(is_b() and c.told == want, "it reads: not said again" if case == "unlisted" else "it reads: it does", (stands_at(c), c.told))
        if case == "out_unlisted":
            want = said
    if case in ("again", "moved"):
        e = moved(c, sl_price=50000 if case == "again" else 51000)
        passes(c, 3)
        c.check(e is None and is_b() and [s[2] for s in stands_at(c) if s[0] != b] == ([] if case == "again" else [51000.0]), "that price is there already: no second one" if case == "again" else "Blave's own is at the new price", (e, stands_at(c)))
    if case == "restart":
        for x in (c.vw._missing_checked, c.vw._follow_told, c.vw._alike_checked, c.vw._left_checked, c.order._begun, c.order._absent):
            x.clear()
        passes(c, 3)
    if case == "unread":
        rows = c.acct.position_rows
        c.acct.position_rows = lambda *a, **k: []
        passes(c, 3)
        c.acct.position_rows = rows
        passes(c, 6)
        c.check(is_b() and adds() == was, "the position is listed again: as before", (stands_at(c), adds()))
        c.set_target(180)
        c.settle(2)
        passes(c, 4)
        want = left("down")
        c.check(is_b() and c.told == want and adds() == was, "  Blave reduces: it is still known as one that may be theirs", (stands_at(c), c.told))
    if case == "dropped":
        inner = fake.answer

        def answer(st, m, p, q, a):
            got = inner(st, m, p, q, a)
            for s in a["stops"] if (m, p) == ("DELETE", "/v1/perpum/positions") else ():
                s["triggerStatus"] = 2
            return got
        fake.answer = answer
        c.set_target(180)
        c.settle(2)
        fake.answer = inner
        passes(c, 3)
        c.check([s[1:3] for s in stands_at(c)] == [(3, 50000.0)] and adds() == was + 1, "nobody chose to take it off: Blave's part has one of its own again", (stands_at(c), adds()))
        c.set_target(0)
        c.settle(3)
        passes(c, 4)
        c.check(c.legs() == {"long": 20} and not stands_at(c) and not c.told, "  which goes with Blave", (c.legs(), stands_at(c), c.told))
        return c.out, c.ws
    if case == "removed":
        by_app(c, int(b))
        passes(c, 9)   # the only one listed: known after three minutes of an empty list
        c.check(not stands_at(c) and adds() == was, "they take it off: none is placed", (stands_at(c), adds()))
    if case == "fixed_lots":   # another 8 with a stop of its own at 51,000, which fires: what this one is for is still open
        c.order.open_position(c.env, SYM, "long", 0.008, sl_price=51000)
        fake.update(c.sx, lambda st: st["marks"].update(BTC=50500.0))
        fake.fire(c.sx, K1)
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
        passes(c, 12)
        c.check(c.legs() == {"long": 28} and is_b() and not c.told, "another lot's stop fired: this one is still needed, nothing is said", (c.legs(), stands_at(c), c.told))
        c.order.close_position_partial(c.env, SYM, "long", 0.008)
        passes(c, 12)
        c.check(c.legs() == {"long": 20} and is_b() and c.told == left("closed"), "  and once that lot is closed as well they are told", (c.legs(), c.told))
        return c.out, c.ws
    if case.startswith("fixed_price"):
        c.order.close_position_partial(c.env, SYM, "long", 0.003)
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=49000, qty=0.005)
        want = left("down") if case == "fixed_price" else []
        passes(c, 12 if want else 0)
        c.check(is_b() and c.told == want and (not want or c.shown["contracts"] == 5), "its own is at 49,000 for 5: this one is for 5 as well", (stands_at(c), c.told, c.shown))
        fake.update(c.sx, lambda st: st["marks"].update(BTC=49500.0))
        fake.fire(c.sx, K1)
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
        passes(c, 6)
        c.check(c.legs() == {"long": 17} and c.told == [*want, ("took_yours", None, "50,000", "0.008 BTC", None)] and c.shown["qty"] == "0.003 BTC", "it closed 3 of theirs: that is said", (c.legs(), c.told, c.shown))
        return c.out, c.ws
    if case in ("fixed_less", "fixed_out"):
        k = 3 if case == "fixed_less" else 8
        c.order.close_position_partial(c.env, SYM, "long", k / 1000)
        if k == 3:
            c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000, qty=0.005)
        fire(c)
        passes(c, 6)
        c.check(c.legs() == {"long": 20 - k} and c.told == [("took_yours", None, "50,000", "0.008 BTC", None)] and c.shown["qty"] == f"0.00{k} BTC", "it closed more than it was for: that is said", (c.legs(), c.told, c.shown))
        return c.out, c.ws
    if case == "fires":
        fire(c)
        passes(c, 6)
        c.check(c.legs() == {"long": 20} and c.order.fired_qty(SYM, "long") == 0.008 and not c.told, "it closed Blave's part, whoever placed it", (c.legs(), c.order.fired_qty(SYM, "long"), c.told))
    if case == "fixed":
        c.order.close_position_partial(c.env, SYM, "long", 0.008)
        c.order.cancel_protective_orders(c.env, SYM)
        passes(c, 6)
    else:
        c.set_target(0)
        c.settle(3)
        passes(c, 4)
    gone = case in ("removed", "fires")
    c.check(c.legs() == {"long": 20} and c.book() == 0 and not c.un.load(), "Blave is out: theirs is all there", (c.legs(), c.book(), c.un.load()))
    if case.startswith("near"):
        c.check([s[:2] for s in stands_at(c)] == [(a, 8), (b, 8)] and c.told == left("down", "closed") and c.flags[-2:] == [("left_to_user", True, 2, None)] * 2 and out[-1] == {"reason": "left_to_user", "change": "closed", "maybe_yours": True, "count": 2},
                "  both stay, and they are told of the two as one", (stands_at(c), c.told, out))
    else:
        c.check(gone or is_b() and len(stands_at(c)) == 1, "  what may be theirs stays as it was", stands_at(c))
        off = [("no_stop_by_user", "cancelled", "50,000", "0.008 BTC", None)] if case == "removed" else []   # Blave's part had no other
        c.check(c.told == [*want, *off, *([] if gone or case == "came" else left("closed"))], "  and they are told so once", c.told)
    c.check(not touched(c, b), "Blave never sent anything for the one they set", touched(c, b))
    c.check(all(f[1] is True and f[3] is None for f in c.flags if f[0] in ("left_to_user", "failed")), "each notice of it says it may be theirs", c.flags)
    return c.out, c.ws


def maybe_alone(case):
    """All of the position is Blave's, and its only stop (8 at 50,000) is one that may be the user's. less: Blave reduces: it closes none of
    theirs, nothing is said. more: Blave adds: what it leaves without a stop is said as of Blave's own, every 6 hours, by one that may be
    theirs; set to what was said, it is right. tp: … and it is a take-profit. two: there are two of them, which cover all of it."""
    c = Chain(f"maybe-alone-{case}")
    tells(c)
    price = {"tp_price": 70000} if case == "tp" else {"sl_price": 50000}
    c.set_target(480)
    c.settle()
    out = events_of(c)
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
    moved(c, **price)
    pid = c.order._names(c.order.TPSL_DIR)[0]
    passes(c, 3)
    c.off += 5
    b = fake.manual_stop(c.sx, K1, pid, 8, **{k[:2]: v for k, v in price.items()})
    if case == "two":
        fake.manual_stop(c.sx, K1, pid, 8, sl=50000)
    passes(c, 6)
    c.check([s[:2] for s in stands_at(c)][:1] == [(str(b), 8)] and len(stands_at(c)) == 1 + (case == "two") and not c.order.stops_in_doubt(), "it is the stop there is", stands_at(c))
    del out[:]
    c.set_target(180 if case == "less" else 600)
    c.settle(2)
    passes(c, 2)
    c.check(not out, "nothing at once", out)
    passes(c, 12)
    said = [] if case in ("less", "two") else [{"reason": "left_to_user", "change": "up", "contracts": 10, "maybe_yours": True}]
    c.check(out == said and not touched(c, b), "it closes none of theirs: nothing" if case in ("less", "two") else "said once what it leaves out", (out, c.told))
    if case == "later":   # what is said again is what is so by then
        c.set_target(720)
        c.settle(2)
        passes(c, 12)
        c.check(c.legs() == {"long": 12} and out == said, "Blave adds again within the 6 hours: not said yet", (c.legs(), out))
        c.off += 6 * 3600
        passes(c, 12)
        c.check(out == [*said, {**said[0], "contracts": 12}] and c.shown["qty"] == "0.012 BTC", "after them, with the quantity of now", (out, c.shown))
        return c.out, c.ws
    c.off += 6 * 3600
    passes(c, 12)
    c.check(out == said * 2, "  and again after 6 hours", out)
    if case == "more":
        change(c, b, closePiece=10, currentPiece=10)
        c.off += 6 * 3600
        passes(c, 12)
        c.check(out == said * 2, "they set it: nothing more", out)
    c.set_target(0)
    c.settle(3)
    passes(c, 4)
    c.check(not c.legs() and out == said * 2 and not touched(c, b), "Blave is out, it goes with the position", (c.legs(), out))
    return c.out, c.ws


def resent(seed, side="long", fixed=False, steps=22):
    """Stops whose answer is lost, which land or not, are listed late or made late, and are sent again; the user's own ones just like them;
    any order. side: long or short. fixed: a strategy that trades by itself, in no book. No order of Blave's takes a contract of the
    user's; nothing is ever sent for a stop of theirs, whatever they were told; and what a stop of Blave's closes of theirs, or may once Blave
    is out, they are told of. Such a strategy does not trade while a stop of its own is in doubt or unlisted: what Blave makes of that is
    not settled."""
    import random
    rnd = random.Random(f"{seed}{side}{fixed}")
    c = Chain(f"resent-{side}-{'fixed' if fixed else 'book'}-{seed}")
    sign, px = (1, (50000, 51000)) if side == "long" else (-1, (70000, 69000))
    tells(c)
    fake.manual(c.sx, K1, side, 6, lev=5)
    inner, hidden, mine, likes, sends, did, mode = fake.answer, {}, set(), {}, [], [], [None]
    net, hurt, due = [6], [0], [False]   # the user's, at the least; what stops of Blave's closed of it; such a strategy's stop was refused

    def answer(st, m, p, q, a):
        if (m, p) == ("POST", "/v1/perpum/addTpsl"):
            sends.append(time.time())
            if mode[0] == "lost":
                return {"code": 500, "msg": "busy"}
            got = inner(st, m, p, q, a)
            if got["code"] == 0:
                s = a["stops"][-1]
                mine.add(s["id"])
                if mode[0]:
                    hidden[s["id"]] = time.time() + rnd.choice((40, 100, 200, 500))
                    s["createdDate"] += 90_000 if mode[0] == "made late" else 0
                    return {"code": 500, "msg": "busy"}
            return got
        got = inner(st, m, p, q, a)
        if (m, p) == ("GET", "/v1/perpum/TPSL") and got.get("data"):
            got = {**got, "data": [r for r in got["data"] if hidden.get(r["id"], 0) <= time.time()]}
        return got
    fake.answer = answer
    held = lambda: c.legs().get(side, 0)   # noqa: E731
    part = lambda: held() - net[0] if fixed else round(c.vw.book_stop_qty(SYM, side, unknown=False) * 1000) if c.book() else 0   # noqa: E731
    says = lambda *k: any(t[0] in k for t in c.told)   # noqa: E731

    def place(n):
        try:
            c.order.place_protective_orders(c.env, SYM, side, sl_price=rnd.choice((px[0], px[0], px[1])), **({"qty": n / 1000} if fixed else {}))
            due[0] = False
        except c.order.ProtectionFailed:
            due[0] = fixed

    def strategy():
        """One that trades by itself looks after its own stops, every time it runs."""
        if fixed and held() and not part():
            c.order.cancel_protective_orders(c.env, SYM)
            due[0] = False
        elif due[0]:
            place(part())

    def trade(to):
        if not fixed:
            c.set_target(to * 60 * sign)
            c.settle(rnd.choice((1, 3)))
            return
        n = to - part()
        try:
            if n > 0 and part() == 0:
                c.order.open_position(c.env, SYM, side, n / 1000, sl_price=px[0])
            elif n < 0:
                c.order.close_position_partial(c.env, SYM, side, -n / 1000)
        except c.order.ProtectionFailed:
            pass
        if n < 0 and to:
            place(to)
        elif not to:
            c.order.cancel_protective_orders(c.env, SYM)
            passes(c, 2)   # an entry right after it: what is left there is told of when it fires

    def fires():
        up = [s for s in fake.stops(c.sx, K1) if s["stopLossPrice"]]
        if not up:
            return
        top = (max if sign > 0 else min)(float(s["stopLossPrice"]) for s in up)   # the price gets to that one first: all there fire
        go = [s for s in up if float(s["stopLossPrice"]) == top]
        go = go if rnd.random() < 0.5 else rnd.sample(go, 1)
        rest = [s["id"] for s in up if s not in go]
        for i in rest:
            change(c, i, triggerStatus=9)
        n = held()
        fake.update(c.sx, lambda st: st["marks"].update(BTC=49000.0 if sign > 0 else 71000.0))
        fake.fire(c.sx, K1)
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
        for i in rest:
            change(c, i, triggerStatus=0)
        n, blaves = n - held(), n - net[0]
        for s in sorted(go, key=lambda s: s["id"] not in mine):
            k = min(n, s["closePiece"])
            n -= k
            of_theirs = max(0, k - blaves) if s["id"] in mine else k
            blaves -= min(k, blaves) if s["id"] in mine else 0
            net[0] = max(0, net[0] - of_theirs)   # the rest was Blave's
            hurt[0] += of_theirs if s["id"] in mine else 0

    def act(what):
        if fixed and what in TO and (c.order.stops_in_doubt() or any(s["id"] in hidden and hidden[s["id"]] > time.time() for s in fake.stops(c.sx, K1))):
            what = "wait"
        did.append(what)
        if what in TO:
            trade(TO[what])
        elif what == "stop" and part() > 0:
            place(part())
        elif what == "answers":
            mode[0] = rnd.choice((None, None, "lost", "lost", "late", "late", "made late"))
        elif what == "fire":
            fires()
        elif what == "opens":
            fake.manual(c.sx, K1, side, 4, lev=5)
            net[0] += 4
        elif what == "closes" and net[0] >= 2:
            fake.manual(c.sx, K1, side, -2)
            net[0] -= 2
        elif what == "like" and part() > 0:
            passes(c, 3)
            pid = next((x["id"] for x in fake.read(c.sx)["accounts"][K1]["legs"] if x["direction"] == side), None)
            if not pid or part() < 1:
                return right()
            likes[fake.manual_stop(c.sx, K1, pid, part(), sl=px[0])] = time.time()
        elif what == "takes one off":
            seen = [s["id"] for s in fake.stops(c.sx, K1) if hidden.get(s["id"], 0) <= time.time()]
            if len(seen) > 1:
                change(c, rnd.choice(seen), triggerStatus=2)
        elif what == "says" and c.order.stops_in_doubt():
            late = c.order._load(c.order.TPSL_DIR, c.order._names(c.order.TPSL_DIR)[0]).get("sent") or {}
            there = any(s["id"] in mine and str(s["id"]) not in late.get("before", []) for s in fake.stops(c.sx, K1))
            try:
                (c.order.stop_is_there if there else c.order.stop_not_there)(c.env, SYM, side)
            except c.acct.CoinwError:   # too soon
                pass
        elif what == "restart":
            for x in (c.vw._missing_checked, c.vw._follow_told, c.vw._alike_checked, c.vw._left_checked, c.order._begun, c.order._absent, c.order._sent, c.vw._book_flat_since):
                x.clear()
        elif what == "wait":
            passes(c, rnd.choice((1, 3, 6, 16)))
        strategy()
        pass_(c)
        return right()

    def right():
        ok = held() >= net[0]
        c.check(ok, "no order of Blave's takes a contract of theirs", (seed, did, net, c.legs(), c.told))
        hit = [i for i, at in likes.items() if touched(c, i) and all(abs(at - x) > 62 for x in sends)]   # made nearer to a send it is taken for that one
        c.check(not hit, "nothing is sent for a stop of theirs", (seed, did, hit, mine, likes))
        return ok and not hit
    TO = {"in": 5, "more": 8, "most": 10, "reduce": 3, "out": 0}
    moves = ["more", "most", "reduce", "reduce", "out", "stop", "stop", "answers", "answers", "answers", "fire", "opens", "closes", "like", "like", "wait", "wait", "wait",
             "restart", "takes one off", "says"]
    for what in ("answers", "in", "stop", *(rnd.choice(moves) for _ in range(steps))):
        if not act(what):
            return c.out, c.ws
        if c.un.load():   # a question about a stop the user took off, or closed beside: other scenarios
            break
    mode[0] = None

    def later(n):
        for _ in range(n):
            strategy()
            passes(c, 1)
    later(20)
    if c.order.stops_in_doubt():
        act("says")   # they were asked, and look
        later(3)
    if not right() or c.un.load():
        return c.out, c.ws
    stands = lambda: [s["closePiece"] for s in fake.stops(c.sx, K1) if s["id"] in mine]   # noqa: E731
    told_extra = ("stops_alike", "left_to_user", "stop_stuck", "took_yours")
    c.check(not hurt[0] or says(*told_extra), "what a stop of Blave's closed of theirs is said", (seed, did, hurt, c.told))
    if part() > 0:
        c.check(sum(stands()) <= part() or held() <= part() or says(*told_extra), "Blave's stops close no more than its part, or it is said", (seed, did, stands(), part(), c.told))
    trade(0)
    for _ in range(4):
        quiet(c, 60)
    later(24)
    if right() and not c.un.load():
        c.check(held() == net[0] or not fixed, "Blave is out", (seed, did, net, c.legs()))
        c.check(not stands() or not held() or says("left_to_user", "stop_stuck"), "a stop of Blave's that stays on theirs is said", (seed, did, stands(), c.told, stands_at(c)))
    return c.out, c.ws


def said_why(case):
    """What could not be brought about in a round is told with which it was. refused: CoinW does not take the new price. slots: the user
    holds every other place. unread: Blave adds and the list does not read: after two minutes on end only."""
    c = with_stop(f"said-why-{case}", 0 if case == "slots" else 5, 8)
    real = c.vw._protect_alert
    tells(c)
    if case == "unread":
        blind = [True]
        unanswered_get(c, "/v1/perpum/TPSL", lambda: blind[0])
        c.set_target(600)
        c.settle(1)
        passes(c, 3)
        c.check(not c.told, "a minute and a half: nothing", c.told)
        blind[0] = False
        passes(c, 1, 5)
        c.check(stands_at(c)[0][1] == 10, "  read in between, it is at Blave's part", stands_at(c))
        blind[0] = True
        c.set_target(660)
        c.settle(1)
        passes(c, 3)
        c.check(not c.told, "  so it begins anew", c.told)
        passes(c, 3)
    if case == "refused":
        fake.fault(c.sx, "POST", "/v1/perpum/updateTpsl", "lost_before")
        c.check(moved(c, sl_price=51000) is not None and not c.told, "no answer to the new price: they have that already", c.told)
        fake.fault(c.sx, "POST", "/v1/perpum/updateTpsl", ["9610"])
        passes(c, 2)
    if case == "slots":
        fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
        moved(c, sl_price=51000)
        passes(c, 2, 35)   # theirs are not made when it was sent
        pid = c.order._names(c.order.TPSL_DIR)[0]
        for k in range(4):
            fake.manual_stop(c.sx, K1, pid, 1, sl=40000 + k)
        passes(c, 7)
    why = {"unread": "list_unread"}.get(case, case)
    c.check([t[0] for t in c.told] == ["failed"] and c.whys == [why], "told once, and which it was", (c.told, getattr(c, "whys", None)))
    passes(c, 6)
    c.check([t[0] for t in c.told] == ["failed"], "  once", c.told)
    from lib import events
    sent, emit = [], events.emit
    events.emit = lambda kind, **p: sent.append((kind, p["reason"], p.get("why"))) or True
    real("coinw", SYM, "long", "failed", None, why=why)
    events.emit = emit
    c.check(sent == [("protect_not_resized", "failed", why)], "  the event has it", sent)
    return c.out, c.ws


def unanswered_get(c, path, when):
    inner = fake.answer
    fake.answer = lambda st, m, p, q, a: {"code": 500, "msg": "busy"} if (m, p) == ("GET", path) and when() else inner(st, m, p, q, a)


def reduce_bare(how, soon=False):
    """… and the new one is not taken either, for four minutes, soon: three and a half. Refused before it was taken (29001): they are told there is none, and it is
    placed once it goes. No usable answer: one that was sent may stand, so it is sent again only every two minutes, once it is known not to be there. Three without
    one is all Blave sends: the user is asked to look (Wei 2026-12-28), and one is placed when they say there is none."""
    c = with_stop(f"reduce-bare-{how}-{soon}", 5, 8)
    tells(c)
    on, n = [True], len(c.sent())
    unanswered(c, how, on, ("/v1/perpum/updateTpsl", "/v1/perpum/addTpsl"))
    c.set_target(180)
    c.settle(1)
    passes(c, 7 if soon else 8)
    sure = how == "29001"
    c.check(not stands_at(c) and c.told == [("missing", None, None, None, None, *(() if sure else ("unsure",)))], "none stands: they are told, once", (stands_at(c), c.told))
    c.check(sure or 1 <= stop_moves(c, n).count("+") <= 3, "  sent no more than every two minutes", stop_moves(c, n))
    on[0] = False
    passes(c, 2 if sure else 6)
    if not sure and not soon:
        c.check(not stands_at(c) and stop_moves(c, n).count("+") == 3 and [f[::3] for f in c.flags] == [("missing", None), ("missing", True)], "three sends: no more, they are asked to look",
                (stands_at(c), stop_moves(c, n), c.flags))
        c.order.stop_not_there(c.env, SYM, "long")
        passes(c, 3)
    c.check([s[1:] for s in stands_at(c)] == [(3, 50000.0, 0.0)] and not c.order.owed_stops(), "one of 3 is placed", (stands_at(c), c.order.owed_stops()))
    return c.out, c.ws


def reduce_unread():
    """… and CoinW's list cannot be read after it: nothing is cancelled blind and nothing is closed, the next round reads what stands, takes it off and closes."""
    c, n = with_stop("reduce-unread", 5, 8), [0]
    tells(c)
    unanswered(c, "429", [True], ("/v1/perpum/updateTpsl",))
    inner = fake.answer

    def answer(st, m, p, q, a):
        n[0] = 4 if (m, p) == ("POST", "/v1/perpum/updateTpsl") and n[0] is not None else n[0]
        if n[0] and (m, p) == ("GET", "/v1/perpum/TPSL"):
            n[0] = n[0] - 1 or None
            return {"code": 500, "msg": "busy"}
        return inner(st, m, p, q, a)
    fake.answer = answer
    sent = len(c.sent())
    c.set_target(180)
    c.round()
    c.wait()
    c.check([s[1] for s in stands_at(c)] == [8] and stop_moves(c, sent) == "~", "not read: it stands", (stands_at(c), stop_moves(c, sent)))
    c.check(c.legs() == {"long": 13} and c.book() == 8, "  and nothing is closed", (c.legs(), c.book()))
    passes(c, 1)
    c.check([s[1:] for s in stands_at(c)] == [(3, 50000.0, 0.0)] and stop_moves(c, sent) == "~~-+" and not c.order.owed_stops() and not c.told,
            "the next round: off, and one of 3", (stands_at(c), stop_moves(c, sent), c.told))
    c.check(c.legs() == {"long": 8} and c.book() == 3, "  and 5 closed", (c.legs(), c.book()))
    return c.out, c.ws


def change_busy_late():
    """Busy, and CoinW makes the change all the same after it was read back: taken as done, not a stop of the user's."""
    c = with_stop("change-busy-late", 5, 5)
    sid, n, inner = fake.stops(c.sx, K1)[0]["id"], len(c.sent()), fake.answer
    fake.answer = lambda st, m, p, q, a: {"code": 429, "msg": "busy"} if (m, p) == ("POST", "/v1/perpum/updateTpsl") else inner(st, m, p, q, a)
    c.check(moved(c, sl_price=51000), "it is said not to be done")
    change(c, sid, stopLossPrice=51000.0)
    passes(c, 2)
    c.check(stands_at(c) == [(str(sid), 5, 51000.0, 0.0)] and stop_moves(c, n) == "~" and not c.order.owed_stops(), "nothing more is sent", (stands_at(c), stop_moves(c, n), c.order.owed_stops()))
    c.set_target(0)
    c.settle(2)
    passes(c, 3)
    c.check(c.legs() == {"long": 5} and not fake.stops(c.sx, K1), "its exit takes it off", (c.legs(), stands_at(c)))
    return c.out, c.ws


def edited(case):
    """The user changes Blave's stop in the app: it is theirs, Blave does not take it off, and once Blave is out they are told
    that it is still there, once — when some of the position is their own."""
    user = 0 if case == "alone" else 5
    c = with_stop(f"edited-{case}", user, 5)
    tells(c)
    sid = fake.stops(c.sx, K1)[0]["id"]
    if case == "price":   # at Blave's part it is Blave's: put back at its price, and off with the exit
        change(c, sid, stopLossPrice=52000)
        passes(c, 2)
        back = [("price_put_back", None, "50,000", "0.005 BTC", None)]
        c.check([s[1:] for s in stands_at(c)] == [(5, 50000.0, 0.0)] and c.told == back, "back at the strategy's price, and they are told", (stands_at(c), c.told))
        c.set_target(0)
        c.settle(2)
        passes(c, 3)
        c.check(not stands_at(c) and c.legs() == {"long": 5} and c.told == back, "  and off with the exit", (stands_at(c), c.legs(), c.told))
        return c.out, c.ws
    else:
        change(c, sid, closePiece=5 if case == "same" else 3 if case in ("alone", "small") else 10, currentPiece=5 if case == "same" else 3 if case in ("alone", "small") else 10)
    passes(c, 3)
    if case == "back":
        change(c, sid, closePiece=5, currentPiece=5)
        passes(c, 1)
    if case.startswith("beside"):   # Blave places another since: the one they changed is on no record of its own any more
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
        passes(c, 1)
        if case == "beside_cancelled":   # … and takes that one off again: nothing of Blave's is on record for a while
            c.order.cancel_protective_orders(c.env, SYM)
            passes(c, 20)
    if case == "cancelled":
        c.order.cancel_protective_orders(c.env, SYM)
        passes(c, 1)
    if case == "gone":
        change(c, sid, triggerStatus=2)
    c.check(not c.told, "nothing while Blave holds some", c.told)
    c.set_target(0)
    c.settle(2)
    if case == "gone":
        for pid in list(c.un.load()):
            c.un.resolve(SYM, 0, park_id=pid)
    if case == "unread":
        fake.fault(c.sx, "GET", "/v1/perpum/TPSL", [500])
    if case == "beside_unread":   # the positions cannot be read: Blave's own goes all the same, and they are told once they can
        inner, on = fake.answer, [True]
        fake.answer = lambda st, m, p, q, a: {"code": 500, "msg": "busy"} if on[0] and m == "GET" and p.startswith("/v1/perpum/positions") else inner(st, m, p, q, a)
        c.order.cancel_book_stops(c.env, SYM, "long")
        c.check([s["id"] for s in fake.stops(c.sx, K1)] == [sid] and not c.told, "its own is off, nothing said yet", (stop_sizes(c), c.told))
        on[0] = False
    if case == "closed_since":   # they closed their own between the round's reads of the position; CoinW still lists the stop
        real, row = fake.answer, next(dict(s) for s in fake.stops(c.sx, K1) if s["id"] == sid)
        fake.manual(c.sx, K1, "long", -5)
        fake.answer = lambda st, m, p, q, a: {"code": 0, "data": [row], "msg": ""} if (m, p) == ("GET", "/v1/perpum/TPSL") else real(st, m, p, q, a)
        c.order.cancel_book_stops(c.env, SYM, "long")
        user = 0
    passes(c, 5)
    stays = case not in ("same", "back", "alone", "closed_since", "gone")
    want = [("left_to_user", "closed", "52,000" if case == "price" else "50,000", {"price": "0.005 BTC", "small": "0.003 BTC"}.get(case, "0.01 BTC"), None)] if stays else []
    c.check(c.legs() == ({"long": user} if user else {}) and c.book() == 0, "Blave is out", (c.legs(), c.book()))
    c.check([s["id"] for s in fake.stops(c.sx, K1)] == ([sid] if stays else []) and c.told == want, "told of the one still there" if stays else "none is there, nothing to say", (stop_sizes(c), c.told))
    if stays:
        c.set_target(300)   # in and out again
        c.settle(2)
        passes(c, 1)
        c.set_target(0)
        c.settle(2)
        passes(c, 5)
        c.check(c.told == want and [s["id"] for s in fake.stops(c.sx, K1)] == [sid] and c.legs() == {"long": 5}, "  once", (c.told, stop_sizes(c), c.legs()))
    return c.out, c.ws


def by_user(case):
    """The user changes Blave's stop (5 at 50,000) in the app; they have 5 more. What comes of it is said once.
    off, smaller: Blave's part has no stop of its own since: none is placed, two minutes later they are told. bigger: it has. held: orders are held
    by then. alone: all of the position is Blave's. covers: they set one for the whole position in its place. out: Blave is out before.
    dropped: the strategy takes its stop off as well, once it is known that theirs is off (another of the user's is listed); dropped_soon: … before (the list shows none). again: … places another, and they take that one off too.
    price: the strategy's price is back within a round or two, and that is said; price_twice: they change it again within 6 hours, and after."""
    c = with_stop(f"by-user-{case}", 0 if case == "alone" else 5, 5)
    tells(c)
    said, inner = [], c.vw._protect_alert

    def alert(vid, sym, side, reason, change=None, *a, stop=None, **k):
        said.append((reason, change, *[(stop or {}).get(x) for x in ("price", "user_price", "stop_qty", "qty", "contracts")]))
        return inner(vid, sym, side, reason, change, *a, stop=stop, **k)
    c.vw._protect_alert = alert
    sid, adds = fake.stops(c.sx, K1)[0]["id"], lambda: len(c.sent("/v1/perpum/addTpsl"))   # noqa: E731
    was = adds()
    if case.startswith("price"):
        want = [("price_put_back", None, "50,000", "52,000", "0.005 BTC", "0.005 BTC", 5)]
        change(c, sid, stopLossPrice=52000)
        passes(c, 6)
        c.check([s[1:] for s in stands_at(c)] == [(5, 50000.0, 0.0)] and said == want, "the strategy's price is back, and they are told", (stands_at(c), said))
        if case == "price_twice":
            for hours, n in ((1, 1), (6, 2)):
                c.off += hours * 3600
                change(c, fake.stops(c.sx, K1)[0]["id"], stopLossPrice=52000)
                passes(c, 6)
                c.check([s[1:] for s in stands_at(c)] == [(5, 50000.0, 0.0)] and said == want * n, "  back again; told of it every 6 hours at most", (stands_at(c), said))
        return c.out, c.ws

    def take(sid):
        n = {"bigger": 7, "smaller": 3}.get(case)
        change(c, sid, **({"closePiece": n, "currentPiece": n} if n else {"triggerStatus": 2}))
    take(sid)
    if case == "covers":
        fake.manual_stop(c.sx, K1, c.order._names(c.order.TPSL_DIR)[0], 10, sl=49000)
    if case == "dropped":
        fake.manual_stop(c.sx, K1, c.order._names(c.order.TPSL_DIR)[0], 2, sl=40000)
    passes(c, 2)
    c.check(not said, "nothing at once: they may be setting another", said)
    if case == "held":
        c.guard.trip_halt("t", "test")
    if case == "out":
        c.set_target(0)
        c.settle(2)
    if case.startswith("dropped"):
        passes(c, 1)
        c.check(case == "dropped_soon" or any(c.order._load(c.order.TPSL_DIR, i).get("bare") for i in c.order._names(c.order.TPSL_DIR)), "known to be off")
        c.order.cancel_protective_orders(c.env, SYM)
    for _ in range(12):
        passes(c, 1)
        c.vw.tell_missing_stops()
    n = {"bigger": 7, "smaller": 3}.get(case, 5)
    want = [] if case in ("covers", "out", "dropped", "dropped_soon", "bigger") else [("no_stop_by_user", "resized" if n != 5 else "cancelled", "50,000", None, f"0.00{n} BTC", "0.005 BTC", 5)]
    c.check([s for s in said if s[0] == "no_stop_by_user"] == want and adds() == was, "told once, none is placed" if want else "nothing to say, none is placed", (said, adds(), was))
    if case == "again":
        moved(c, sl_price=51000)
        passes(c, 2)
        take(fake.stops(c.sx, K1)[0]["id"])
        for _ in range(8):
            passes(c, 1)
            c.vw.tell_missing_stops()
        c.check(said == [*want, ("no_stop_by_user", "cancelled", "51,000", None, "0.005 BTC", "0.005 BTC", 5)], "another of Blave's taken off: that one is said as well", said)
    c.off += 7 * 3600
    for _ in range(6):
        passes(c, 1)
        c.vw.tell_missing_stops()
    c.check(len([s for s in said if s[0] == "no_stop_by_user"]) == len(want) + (case == "again"), "  and not again", said)
    return c.out, c.ws


LARGER_BY_USER = ("shrunk", "alone", "out", "as_told", "soon", "smaller")


def larger_by_user(case):
    """The user sets Blave's stop (8 at 50,000) to 10 in the app, and has 5 more: not told of it then. Blave's part gets smaller: told once in the life of that
    stop, Blave does not touch it. alone: all of the position is Blave's, it closes none of theirs. out: Blave's part is closed: told as that.
    as_told: they set it as told, then to more again. soon: smaller before Blave has looked. smaller: they had set it to less (5), it is not this one."""
    c = with_stop(f"larger-by-user-{case}", 0 if case == "alone" else 5, 8)
    tells(c)
    sid, sent = fake.stops(c.sx, K1)[0]["id"], lambda: len(c.sent("/v1/perpum/addTpsl")) + len(c.sent("/v1/perpum/updateTpsl"))   # noqa: E731
    was = sent()
    of = lambda: [t[:4] for t in c.told if t[0] == "larger_by_user"]   # noqa: E731

    def rounds(n):
        for _ in range(n):
            passes(c, 1)
            c.vw.tell_missing_stops()

    def takes(n):
        change(c, sid, closePiece=n, currentPiece=n)
    n = 5 if case == "smaller" else 10
    takes(n)
    if case != "soon":
        rounds(12)
        c.check(case == "smaller" or not c.told, "it covers Blave's part: nothing is said when they set it", c.told)
    c.set_target(0 if case == "out" else 180)
    rounds(12)
    if case == "out":
        c.check(not of() and [t[:2] for t in c.told] == [("left_to_user", "closed")], "Blave is out: told that it closes theirs, as ever, and not this", c.told)
        return c.out, c.ws
    want = [] if case in ("alone", "smaller") else [("larger_by_user", "down", "50,000", "0.01 BTC")]
    c.check(c.book() == 3 and of() == want, "Blave has 3 now: told once" if want else "not told", (c.book(), c.told))
    c.check([s[:2] for s in stands_at(c)] == [(str(sid), n)] and sent() == was, "  the stop is left as they set it", (stands_at(c), sent() - was))
    if want:
        c.check((c.shown["qty"], c.shown["contracts"], c.shown["kind"]) == ("0.003 BTC", 3, "sl"), "  and what to set it to is said", c.shown)
        words = c.vw._protect_words("coinw", SYM, "long", "larger_by_user", "down", stop=c.shown)
        c.check(words == "⚠️ CoinW 上 BTCUSDT 多單變小了。50,000 那張停損先前被改成 0.01 BTC，Blave 的部位只剩 0.003 BTC，觸發時可能平到你自己的部位。"
                         "Blave 不會改。只要停損 Blave 那份，就到 CoinW app 改成 0.003 BTC（3 張）。", "  in the words that were agreed", words)
    if case == "as_told":
        takes(3)
        rounds(4)
        takes(9)
        rounds(12)
    c.set_target(120)
    c.off += 7 * 3600
    rounds(12)
    c.check(c.book() == 2 and of() == want, "never again for that stop", (c.book(), c.told))
    return c.out, c.ws


def larger_paused(case):
    """Orders are held and the user closes 3 of Blave's 8 by hand, beside 5 of their own: no round brings the stop of 8 to size. Told once, 2 minutes after; then 2 more: told again.
    Nothing is read from CoinW for it before that. The start brings it to size, whichever start. alone: none of it is theirs. out: all of Blave's. set: they set it as told.
    dark: the list of stops does not read. twice: another pause, the same again. tp: a take-profit alone."""
    c, off, inner, reads = with_stop(f"larger-paused-{case}", 0 if case == "alone" else 5, 8), [False], fake.answer, []

    def answer(sx, m, path, *a, **k):
        if m == "GET":
            reads.append(path)
            if off[0] and path == "/v1/perpum/TPSL":
                return {"code": 500, "msg": "busy", "data": None}
        return inner(sx, m, path, *a, **k)
    fake.answer = answer
    if case == "tp":
        c.order.cancel_protective_orders(c.env, SYM)
        c.order.place_protective_orders(c.env, SYM, "long", tp_price=90000)
    tells(c)
    of = lambda: [t[:4] for t in c.told if t[0] == "larger_paused"]   # noqa: E731

    def rounds(n):
        for _ in range(n):
            passes(c, 1)
            c.vw.tell_missing_stops()

    def told(n, stop="0.008 BTC"):
        return ("larger_paused", "down", "90,000" if case == "tp" else "50,000", stop)
    rounds(3)
    c.guard.trip_halt("the user", "web")
    rounds(3)
    reads.clear()
    fake.manual(c.sx, K1, "long", -(8 if case == "out" else 3))
    rounds(3)
    c.check(not of(), "not at once", (c.book(), c.told))
    off[0], n = case == "dark", len(reads)   # by now what became of the 3 is known
    rounds(1)
    c.check(case == "out" or "/v1/perpum/TPSL" not in reads[n:], "  nor is the list read for it", reads[n:])
    rounds(12)
    if case in ("alone", "out"):
        c.check(c.book() == (5 if case == "alone" else 0) and not of(), "it closes none of theirs, or is told as that Blave is out", (c.book(), c.told))
        return c.out, c.ws
    c.check(c.book() == 5 and of() == [told(5)] and stop_sizes(c) == [8] and reads and ("unsure" in c.told[0]) == (case == "dark"), "told once, the stop is as it was", (c.book(), c.told, stop_sizes(c)))
    say = c.vw._protect_words("coinw", SYM, "long", "larger_paused", "down", True, case == "dark" or None, stop=c.shown)
    c.check(say == f"⚠️ CoinW 上 BTCUSDT 多單變小了。{'90,000 那張停利' if case == 'tp' else '50,000 那張停損'}{'掛的時候' if case == 'dark' else '還'}是 0.008 BTC，Blave 的部位只剩 0.005 BTC，觸發時可能平到你自己的部位。"
                   "下單暫停中，Blave 不會去改。要馬上處理，到 CoinW app 把那張改成 0.005 BTC（5 張），別撤掉、也別另外掛。", "  in words", say)
    reads.clear()
    rounds(40)
    n, tell, c.vw._tell_larger = len(reads), c.vw._tell_larger, lambda *a: None
    rounds(40)   # what 40 read without it
    c.vw._tell_larger = tell
    c.check(len(of()) == 1 and len(reads) == 2 * n, "  and once, with nothing read for it after", (c.told, n, len(reads)))
    if case == "set":
        change(c, fake.stops(c.sx, K1)[0]["id"], closePiece=5, currentPiece=5)
        rounds(25)
        c.check(len(c.told) == 1, "as told: nothing more", c.told)
    if case == "twice":
        c.guard.clear_halt("web")
        rounds(4)
        c.check(c.book() == 8 and stop_sizes(c) == [8], "bought back", (c.book(), stop_sizes(c)))
        c.guard.trip_halt("the user", "web")
        rounds(3)
        fake.manual(c.sx, K1, "long", -3)
        rounds(12)
        c.check(of() == [told(5)] * 2, "another pause: told again", c.told)
    if case == "again":
        fake.manual(c.sx, K1, "long", -2)
        rounds(12)
        c.check(c.book() == 3 and of() == [told(5), told(3)] and c.shown["contracts"] == 3, "smaller again: told with what it is now", (c.book(), c.told, c.shown))
    off[0], left = False, 3 if case == "again" else 5
    if case != "signal":
        with open("state/signal_gate.json", "w") as f:   # what runtime/command_listener._cmd_resume_wait writes before it lifts the pause
            json.dump({STRATEGY: 1.0}, f)
    c.guard.clear_halt("web")
    c.pf._book_check = c.pf._book_check_stat = None
    n = len(c.told)
    passes(c, 1)
    c.check((c.book(), stop_sizes(c)) == ((8, [8]) if case == "signal" else (left, [left])), "the first round after the start: the stop is Blave's part", (c.book(), stop_sizes(c)))
    rounds(12)
    c.check(len(c.told) == n, "  nothing more is said", c.told)
    return c.out, c.ws


BY_USER_THEN = {"grown": (20, "size=7 to=9 h=7", [("resized", 7, 9)]), "grown_alone": (0, "size=4 to=9 h=7", [("resized", 4, 5), ("resized", 4, 9)]),
                "smaller_grown": (20, "size=3 to=2 to=9 h=7", [("resized", 3, 5), ("resized", 3, 9)]), "off_after": (20, "size=7 off h=7", [("cancelled", 5, 5)]),
                "beside_own": (20, "own=5 size=7 to=9 h=7", [("resized", 7, 9)]), "off_grown": (20, "off to=9 h=7", [("cancelled", 5, 5), ("cancelled", 5, 9)]),
                "price_grown": (20, "size=7 price=48000 to=9", [("resized", 7, 9)]), "own_again": (20, "size=7 to=7 to=9 size=11 to=12", [("resized", 11, 12)]),
                "placed_again": (20, "size=7 place=51000 size=8 to=9 h=7", [("resized", 8, 9)]),
                # the stop price is taken out, its take-profit stays: no stop-loss at any quantity, and the price named is the stop's
                **{f"cleared_{n}": (5, f"tp=70000 clear={n} h=7", [("cancelled", 5, 5)]) for n in (3, 8)},
                "cleared_later_8": (5, "tp=70000 size=8 clear=8 h=7", [("cancelled", 5, 5)]),
                "cleared_later_3": (5, "tp=70000 size=3 clear=3 h=7", [("resized", 3, 5), ("cancelled", 5, 5)])}


def by_user_then(case):
    """… and what follows (Blave 5 at 50,000): the user is told each time more of Blave's part is without a stop than they heard of, or their
    change is another; not while the changed one is for all of it, and never the same again. own_again: it was Blave's part exactly, so
    Blave's again, and followed it. (change, the stop's contracts, Blave's)."""
    user, steps, want = BY_USER_THEN[case]
    c = with_stop(f"by-user-then-{case}", user, 5)
    tells(c)
    last = lambda: fake.stops(c.sx, K1)[-1]["id"]   # noqa: E731
    sid = last()
    for step in steps.split():
        how, n = (step + "=0").split("=")[:2]
        n = int(n)
        if how == "own":
            fake.manual_stop(c.sx, K1, c.order._names(c.order.TPSL_DIR)[0], n, sl=50000)
        elif how == "to":
            c.set_target(n * 60)
            c.settle(2)
        elif how == "h":
            c.off += n * 3600
        elif how == "place":
            moved(c, sl_price=n)
            sid = last()
        elif how == "tp":
            moved(c, sl_price=50000, tp_price=n)
            sid = last()
        elif how == "clear":
            change(c, sid, closePiece=n, currentPiece=n, stopLossPrice=None)
        else:
            change(c, sid, **{"size": {"closePiece": n, "currentPiece": n}, "price": {"stopLossPrice": n}, "off": {"triggerStatus": 2}}[how])
        for _ in range(9):
            passes(c, 1)
            c.vw.tell_missing_stops()
    got = [(t[1], round(float(t[3].split()[0]) * 1000), round(float(k[2].split()[0]) * 1000)) for t, k in zip(c.told, c.typed) if t[0] == "no_stop_by_user"]
    c.check(got == want, "told each time it got worse, and only then", (got, want))
    if "clear" in steps:
        c.check(all(t[2] == "50,000/70,000" for t in c.told if t[0] == "no_stop_by_user"), "  by the prices it had", c.told)
    return c.out, c.ws


def like_at_once(case):
    """The answer to Blave's stop (8 at 50,000, the user has 20 more) is lost, and a second later the user sets one of the same price and quantity
    in the app: never taken for Blave's. none: Blave's never came: it is asked about, and placed once they say so. came: it is listed as well."""
    c = Chain(f"like-at-once-{case}")
    fake.manual(c.sx, K1, "long", 20, lev=5)
    tells(c)
    c.set_target(480)
    c.settle()
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost" if case == "came" else "lost_before")
    moved(c, sl_price=50000)
    c.off += 1
    pid = c.order._names(c.order.TPSL_DIR)[0]
    theirs = str(fake.manual_stop(c.sx, K1, pid, 8, sl=50000, last=True))
    passes(c, 12)
    stands = lambda mine: [(s["closePiece"], float(s["stopLossPrice"])) for s in fake.stops(c.sx, K1) if (str(s["id"]) != theirs) == mine]   # noqa: E731
    if case == "none":
        c.check(not stands(True) and [t[0] for t in c.told] == ["missing"], "nothing is placed beside it, the user is asked to look", (stands_at(c), c.told))
        c.check([x["result"] for x in c.order.stop_not_there(c.env, SYM, "long")] == ["put_back"], "  they say Blave's is not there", c.order.stops_in_doubt())
        passes(c, 3)
    c.check(stands(True) == [(8, 50000.0)], "one of Blave's stands beside theirs", stands_at(c))
    moved(c, sl_price=51000)
    c.set_target(300)
    c.settle(2)
    passes(c, 3)
    c.check(stands(False) == [(8, 50000.0)] and stands(True) == [(5, 51000.0)], "Blave's follows the price and the part, theirs is as they set it", stands_at(c))
    c.set_target(0)
    c.settle(3)
    passes(c, 3)
    c.check(c.legs() == {"long": 20} and stop_sizes(c) == [8] and stands(False) == [(8, 50000.0)] and not [m for m in c.sent() if str(m["body"].get("id")) == theirs],
            "out: Blave's goes, theirs stays and was never touched", (c.legs(), stands_at(c)))
    c.check(not [f for f in getattr(c, "flags", []) if f[1]], "  nor called one that may be theirs", getattr(c, "flags", []))
    return c.out, c.ws


def like_at_once_edited():
    """As above, but that stop is at another price: it may be Blave's, changed in the app before Blave saw it. No second one is placed."""
    c = Chain("like-at-once-edited")
    fake.manual(c.sx, K1, "long", 20, lev=5)
    tells(c)
    c.set_target(480)
    c.settle()
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
    moved(c, sl_price=50000)
    c.off += 1
    fake.manual_stop(c.sx, K1, c.order._names(c.order.TPSL_DIR)[0], 8, sl=49000, last=True)
    n = len(c.sent("/v1/perpum/addTpsl"))
    passes(c, 12)
    c.check(len(c.sent("/v1/perpum/addTpsl")) == n and stop_sizes(c) == [8], "none is placed beside it", stands_at(c))
    c.check([t for t in c.told if t[0] == "missing"], "  and the user is told", c.told)
    return c.out, c.ws


def listed_otherwise(case):
    """CoinW lists every stop, Blave's own as well, as the app's one was listed (not measured in every margin mode).
    Blave's is taken for what it is when it is listed at once, answered or not. late: listed a round after its answer was lost: never sent
    twice, the user is asked."""
    c, real = Chain(f"listed-otherwise-{case}"), fake.answer

    def answer(st, m, p, q, a):
        got = real(st, m, p, q, a)
        if (m, p) == ("GET", "/v1/perpum/TPSL"):
            got = {**got, "data": [{**r, "priceType": 2, "stopLossPriceType": 2, "stopProfitPriceType": 2} for r in got["data"]]}
        return got
    fake.answer = answer
    tells(c)
    c.set_target(480)
    c.settle()
    if case != "answered":
        fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost")
    if case == "late":
        hid = not_listed(c)
        hid.add(fake.read(c.sx)["seq"] + 1)
    moved(c, sl_price=50000)
    if case == "late":
        hid.clear()
    passes(c, 12)
    c.check(len(c.sent("/v1/perpum/addTpsl")) == 1 and stop_sizes(c) == [8], "one is placed, once", stands_at(c))
    if case != "late":
        moved(c, sl_price=51000)
        c.set_target(0)
        c.settle(3)
        c.check(not stop_sizes(c) and not c.told, "  followed and taken off as any other", (stands_at(c), c.told))
    else:
        c.check([t[0] for t in c.told] == ["missing"], "  the user is asked to look", c.told)
    return c.out, c.ws


def stops_unread(case):
    """CoinW refuses a close-all's close of Blave's 8, the user starts, closes 3 themselves (they have 5 more), and CoinW does not list what
    closed: nothing is sent, exits included, and it is said once five minutes on, every six hours, and once when it goes again.
    short: read again before that. exit: the strategy is out meanwhile. twice: not read again a minute after it went again: another one. paused: trading is paused by
    the time it reads. restart: another process each time. flaps: read for a round every two minutes, nothing to say.
    alone: the user has none of their own."""
    u = 0 if case == "alone" else 5
    c, inner, how = with_stop(f"stops-unread-{case}", u, 8), fake.answer, ["refused"]

    def answer(st, m, p, q, a):
        if how[0] == "refused" and (m, p) == ("DELETE", "/v1/perpum/positions"):
            return {"code": 9111, "msg": "paused"}
        if how[0] == "unread" and (m, p) == ("GET", "/v1/perpum/positions/history"):
            return {"code": 500, "msg": "busy"}
        return inner(st, m, p, q, a)
    fake.answer = answer
    close_all_(c)
    how[0] = None
    c.off += 30
    pass_(c)
    c.guard.clear_halt("test")
    pass_(c)
    fake.manual(c.sx, K1, "long", -3)
    trades = lambda: [m for m in c.sent() if (m["method"], m["path"]) in (("POST", "/v1/perpum/order"), ("DELETE", "/v1/perpum/positions"))]   # noqa: E731
    n, how[0] = len(trades()), "unread"
    mine = lambda: [e for e in json.load(open("manager/order_errors.json")) if str(e.get("kind")).startswith("stop_records_")]   # noqa: E731
    kinds = lambda: [e["kind"].removeprefix("stop_records_") for e in mine()]   # noqa: E731

    def go(seconds, step=30):
        for _ in range(int(seconds / step)):
            c.off += step
            if case == "restart":
                c.pf._book_check = c.pf._book_check_stat = None
            pass_(c)
    if case == "exit":
        c.set_target(0)
    go(210)
    c.check(not mine(), "nothing said in the first minutes", mine())
    if case != "short":
        go(240)
        c.check([(e["kind"], e["symbol"], e["exchange"], e["side"], e.get("waits"), e.get("own_qty"), e.get("own_contracts")) for e in mine()]
                == [("stop_records_unread", SYM, "coinw", "long", "exit" if case == "exit" else None, f"{u and 0.005} BTC", u)],
                "said once, five minutes on, with what is held and the user's own", mine())
        rows, at = mine(), c.pf.datetime.utcnow().isoformat()
        c.check(rows[0] in c.pf._keep_order_error_rows([*rows, *({"kind": "position_left_open", "symbol": str(i), "ts": at} for i in range(20))]), "  and other rows do not push it out", rows)
        go(5 * 3600, 600)
        c.check(kinds() == ["unread"], "  not again for hours", kinds())
        go(3600, 600)
        c.check(kinds() == ["unread"] * 2 and mine()[0].get("released") and len(trades()) == n, "  again after six, nothing sent meanwhile", (kinds(), trades()[n:]))
    if case == "paused":
        c.guard.trip_halt("t", "test")
    how[0] = None
    go(300)
    said = [] if case == "short" else ["unread"] * 2 + ["read"] * (case != "paused")
    c.check(kinds() == said and not [e for e in mine() if e["kind"].endswith("unread") and not e.get("released")],
            "read again: said once if it was said before and trading runs, and no row stays open", mine())
    c.check(c.legs() == {"exit": {"long": 5}, "paused": {"long": 10}}.get(case, {"long": 8 + u}), "  and it goes on: what they closed is not closed again, and a signal that is still in buys it back", c.legs())
    if case == "paused":
        c.guard.clear_halt("test")
        c.pf._stops_unread[SYM] = ("long", {"own": 0.005})
        for _ in range(12):
            c.off += 30
            c.pf._tell_stops_unread("coinw", {SYM}, {}, False)
        c.check(kinds() == said + ["unread"], "started and held again: said anew", kinds())
    if case in ("twice", "flaps"):
        k = len(kinds())

        def held(rounds, hold=(SYM,), unread=True):   # as settle_hand_closes leaves it
            for _ in range(rounds):
                c.off += 30
                c.pf._stops_unread.clear()
                if unread:
                    c.pf._stops_unread[SYM] = ("long", {"own": 0.005})
                c.pf._tell_stops_unread("coinw", set(hold), {}, False)
        if case == "flaps":
            for _ in range(10):
                held(4)
                held(1, (), False)
            c.check(len(kinds()) == k, "each under five minutes: nothing said", kinds())
        else:
            held(8)
            c.check(len(kinds()) == k, "held again: nothing in the first minutes", kinds())
            held(4)
            c.check(kinds()[k:] == ["unread"], "  said anew five minutes on", kinds())
            held(4, unread=False)
            held(12)
            c.check(kinds()[k:] == ["unread"], "  read meanwhile, but its orders never went: the same one", kinds())
            held(2, (), False)
            c.check(kinds()[k:] == ["unread", "read"], "  and once that it goes again", kinds())
    return c.out, c.ws



def stops_unread_many(n):
    """`n` symbols held in the same round: each is told of within a few rounds, once in hours, not again after a restart, and is on the pages for as
    long as it is held; the same when they go again. More than the file takes: the rest as soon as there is room, none is taken for told."""
    c = Chain(f"stops-unread-many-{n}")
    syms, seen, path = [f"S{i}USDT" for i in range(n)], {}, "manager/order_errors.json"

    def rounds(k, held=True, step=30):
        for _ in range(k):
            c.off += step
            c.pf._stops_unread.clear()
            if held:
                c.pf._stops_unread.update({s: ("long", {"own": 0.005}) for s in syms})
            c.pf._tell_stops_unread("coinw", set(syms) if held else set(), {}, False)
            for e in json.load(open(path)) if os.path.exists(path) else []:   # what the platform gets with this round
                seen.setdefault((e.get("kind"), e["symbol"]), set()).add(e["ts"])
            rows = json.load(open(path)) if os.path.exists(path) else []
            if len(rows) > c.pf.ORDER_ERROR_MOST + 6:   # 5 of the others, and the parked order
                c.check(False, "the file has an end", len(rows))
        return rows
    told = lambda kind: sorted(len(seen.get((f"stop_records_{kind}", s), ())) for s in syms)   # noqa: E731
    rows = rounds(12 if n <= 60 else 40)
    c.check(told("unread") == [1] * n, "every one is told of, once", told("unread"))
    if n <= 60:
        c.check({e["symbol"] for e in rows if not e.get("released")} == set(syms), "  and is there for the pages", len(rows))
    c.pf._record_order_error("PUSDT", "coinw", "sent, no answer", extra={"kind": "order_unconfirmed", "park_id": "P"})
    for i in range(2):
        c.pf._record_order_error(f"F{i}USDT", "coinw", "close-all: not closed")
    c.pf.mark_park_released("Q", False)
    c.pf.mark_rows_released(lambda r: None)
    c.check({"PUSDT", "F0USDT", "F1USDT"} <= {e["symbol"] for e in json.load(open(path))}, "  the parked order's and the close-all's rows beside them stay", len(rows))
    c.pf._book_check = c.pf._book_check_stat = None
    for i in range(20):   # an order row of another kind each time
        c.pf._record_order_error(f"T{i}USDT", "coinw", "no slices filled")
        rows = rounds(3)
    c.check(told("unread") == [1] * n, "after a restart, and with other rows written: none again", told("unread"))
    if n <= 60:
        c.check({e["symbol"] for e in rows if e.get("kind") == "stop_records_unread"} == set(syms), "  still there for the pages", len(rows))
    rounds(12 if n <= 60 else 40, held=False)
    c.check(told("read") == [1] * n and told("unread") == [1] * n, "they go again: every one is told of, once", (told("read"), told("unread")))
    c.off += 600
    c.pf._record_order_error("TUSDT", "coinw", "no slices filled")
    c.check(len(json.load(open(path))) <= 11, "once read, the file is short again: 5, 5 and the parked order", len(json.load(open(path))))
    return c.out, c.ws


def stops_unread_wait(case):
    """While the symbol waits as above (from the first contract that is gone) the user pauses, closes 3 of Blave's 8 in the app (all: the 8, all_alone:
    and has none of their own) and starts with 等新訊號: nothing is bought back once CoinW reads, only on a new signal. before: they closed before they paused.
    read: CoinW reads while it is still paused. catch_up: started with 補齊部位, which does buy it back."""
    u, k = 0 if case == "all_alone" else 5, 8 if case.startswith("all") else 3
    c, inner, how = with_stop(f"stops-unread-wait-{case}", u, 8), fake.answer, ["refused"]

    def answer(st, m, p, q, a):
        if how[0] == "refused" and (m, p) == ("DELETE", "/v1/perpum/positions"):
            return {"code": 9111, "msg": "paused"}
        if how[0] == "unread" and (m, p) == ("GET", "/v1/perpum/positions/history"):
            return {"code": 500, "msg": "busy"}
        return inner(st, m, p, q, a)
    fake.answer = answer
    close_all_(c)
    how[0] = None
    c.off += 30
    pass_(c)
    c.guard.clear_halt("test")
    pass_(c)
    how[0] = "unread"
    first = k if case == "before" else 1
    held = lambda: SYM in c.pf._stops_unread   # noqa: E731
    fake.manual(c.sx, K1, "long", -first)
    passes(c, 12)
    c.check(held(), "held when they pause")
    c.guard.trip_halt("the user", "web")
    if k > first:
        fake.manual(c.sx, K1, "long", first - k)
    passes(c, 6)
    if case == "read":
        how[0] = None
        passes(c, 6)
    if case != "catch_up":
        with open("state/signal_gate.json", "w") as f:   # what runtime/command_listener._cmd_resume_wait writes before it lifts the pause
            json.dump({STRATEGY: 1.0}, f)
    c.guard.clear_halt("web")
    c.pf._book_check = c.pf._book_check_stat = None   # each start is another process
    passes(c, 12)
    was = held()
    how[0] = None
    passes(c, 30)
    c.check(not held(), "  held no more", was)
    c.out.append((True, f"(held after the start: {was})", None))
    left = 8 + u - k
    c.check(c.legs() == ({"long": 13} if case == "catch_up" else {"long": left} if left else {}), "read again: " + ("bought back" if case == "catch_up" else "not bought back"), (c.legs(), c.book()))
    c.check(c.book() == (8 if case == "catch_up" else 8 - k), "  and what they closed is off the book", c.book())
    c.set_target(0)
    c.settle(3)
    passes(c, 3)
    c.check(c.legs() == ({"long": u} if u else {}), "the signal goes out: Blave closes what is left of its own, theirs stays", c.legs())
    c.set_target(480)
    c.settle(3)
    c.check(c.legs() == {"long": 8 + u}, "  and the next one is taken", c.legs())
    return c.out, c.ws


def own_fires_before(case):
    """The user's own stop, just like Blave's, fires seconds before Blave's first one is sent. Blave's is made and is not in the list at first (_lost: nor
    is there an answer): theirs is never taken for it, whatever else they close by hand: Blave asks at the most (told 0), its exit takes Blave's 8 and its stop goes with it."""
    how = case.removesuffix("_lost")
    c = Chain(f"own-fires-before-{case}")
    tells(c)
    fake.manual(c.sx, K1, "long", 20, lev=5)
    c.set_target(480)
    c.settle()
    pid = str(fake.read(c.sx)["accounts"][K1]["legs"][0]["id"])
    fake.manual_stop(c.sx, K1, pid, 8, sl=50500)
    c.order.get_open_algo_orders(c.env, SYM)
    c.off += 100
    fire(c)
    c.off += 2
    hid, inner = not_listed(c), fake.answer

    def answer(st, m, p, q, a):
        got = inner(st, m, p, q, a)
        if (m, p) == ("POST", "/v1/perpum/addTpsl"):
            hid.add(a["stops"][-1]["id"])
        return got
    fake.answer = answer
    if how != case:
        fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost")
    moved(c, sl_price=50000)
    by_hand = {"hand": 8, "hand_part": 3, "over": 20}.get(how, 0)
    if by_hand:
        fake.manual(c.sx, K1, "long", -by_hand)
    if how == "reduce":
        c.set_target(180)
        c.settle(2)
    passes(c, 1)
    hid.clear()
    passes(c, 11)
    c.set_target(0)
    c.settle(3)
    passes(c, 6)
    for _ in range(3):
        for pid in list(c.un.load()):
            c.un.resolve(SYM, 0, park_id=pid)
        quiet(c, 60)
    left = 12 - by_hand
    c.check((c.legs() == {"long": left} if left > 0 else not c.legs()) and not stop_sizes(c) and c.book() == 0 and not c.un.load(),
            "Blave's part is out and its stop with it", (c.legs(), stop_sizes(c), c.book(), c.un.load(), c.told))
    return c.out, c.ws


def close_dated_as_opened():
    """An exit's answer is lost, it went through, and for 200 s the position and every list but the one of the filled orders read as before. A close is
    there with the time its position was opened (10 minutes ago), and its own as the last: it is not sent again, the user's 5 stay."""
    c = Chain("close-dated-as-opened")
    fake.manual(c.sx, K1, "long", 5, lev=5)
    c.set_target(240)
    c.settle()
    c.off += 600
    inner, was, late = fake.answer, {}, ("/v1/perpum/positions", "/v1/perpum/positions/all", "/v1/perpum/orders/history", "/v1/perpum/positions/history")

    def answer(st, m, p, q, a):
        if (m, p) == ("DELETE", "/v1/perpum/positions") and not was:
            was.update(at=time.time(), **{k: json.loads(json.dumps(a[k])) for k in ("legs", "orders", "events")})
        if m == "GET" and p in late and was and time.time() - was["at"] < 200:
            return inner(st, m, p, q, {**a, **was})
        return inner(st, m, p, q, a)
    fake.answer = answer
    fake.fault(c.sx, "DELETE", "/v1/perpum/positions", "lost")
    c.set_target(0)
    c.settle(2)
    for _ in range(15):
        c.off += 15
        c.settle(1)
    quiet(c, 200)
    c.check(c.legs() == {"long": 5} and len(c.sent(CLOSE)) == 1 and c.book() == 0, "sent once, theirs stays", (c.legs(), len(c.sent(CLOSE)), c.book(), c.un.load()))
    return c.out, c.ws


def words(case):
    """What the agent says and does then, as references/lib.md has it (Blave 5 at 50,000, the user 5 more; alone: Blave's only).
    off: they took Blave's stop off and want it again at its price: one goes on and follows Blave's part. off_soon: … at once, before Blave knows that it did not
    fire: refused, and placed a minute later.
    off_paused: … not while orders are held, once they are not. small: they set it to 3 and set it back to what the notice said: Blave's again, none placed. small_grown: … after
    Blave added 3, to its part of now."""
    how, alone = case.removesuffix("_alone"), case.endswith("_alone")
    c = with_stop(f"words-{case}", 0 if alone else 5, 5)
    tells(c)
    sid, adds = fake.stops(c.sx, K1)[0]["id"], lambda: len(c.sent("/v1/perpum/addTpsl"))   # noqa: E731
    was, part = adds(), 5
    if how.startswith("off"):
        by_app(c, sid)
    else:
        change(c, sid, closePiece=3, currentPiece=3)
    for _ in range(1 if how == "off_soon" else 12):
        passes(c, 1)
        c.vw.tell_missing_stops()
    if how == "off_soon":
        c.check(not c.told and adds() == was, "not told of it yet, none is placed", (c.told, adds()))
    else:
        c.check([t[0] for t in c.told] == ["no_stop_by_user"] and c.shown["price"] == "50,000" and c.shown["contracts"] == 5 and adds() == was, "told of it, none is placed", (c.told, c.shown, adds()))
    if how == "off_paused":
        c.guard.trip_halt("t", "test")
        e = moved(c, sl_price=50000)
        c.check(e is not None and not stands_at(c), "orders are held: refused, none is placed", (e, stands_at(c)))
        c.guard.clear_halt("test")
    if how == "off_soon":
        e = moved(c, sl_price=50000)
        c.check(e is not None and "never with qty" in str(e) and not stands_at(c) and adds() == was, "it may have fired for all Blave knows: refused, none is placed", (e, stands_at(c)))
        passes(c, 2)
    if how.startswith("off"):
        c.check(moved(c, sl_price=50000) is None and [s[1:] for s in stands_at(c)] == [(5, 50000.0, 0.0)] and adds() == was + 1, "they want it again: one, at Blave's part", (stands_at(c), adds()))
    else:
        if how == "small_grown":
            c.set_target(480)
            c.settle(2)
            part = 8
        n = int(c.order.format_qty(c.env, SYM, c.vw.book_stop_qty(SYM, "long")))
        c.check(n == part, "the contracts to set", n)
        change(c, sid, closePiece=n, currentPiece=n)
    passes(c, 6)
    c.check([s[1:] for s in stands_at(c)] == [(part, 50000.0, 0.0)] and len(c.order.own_stop_legs()) == 1, "one stands, Blave's", (stands_at(c), c.order.own_stop_legs()))
    c.set_target(120)
    c.settle(2)
    passes(c, 3)
    c.check([s[1:] for s in stands_at(c)] == [(2, 50000.0, 0.0)] and c.legs() == {"long": 2 + 5 * (not alone)}, "Blave reduces: it follows", (stands_at(c), c.legs()))
    c.set_target(0)
    c.settle(3)
    passes(c, 3)
    c.check(not stands_at(c) and c.legs() == ({} if alone else {"long": 5}) and len(c.told) == (how != "off_soon"), "Blave goes out: it is off, nothing else is said", (stands_at(c), c.legs(), c.told))
    return c.out, c.ws


def replaced(case):
    """Blave 5, the user 10. The user takes Blave's stop off, asks for it again, and one goes on. late: Blave reduces to 4 with nothing asked; then the row of
    the first one comes after all, it closed 5: the exit takes nothing of the user's, who is told of the 1 that was theirs. soon: the exit is due within two minutes of the first one's going: the
    user is asked. bare: the second one went as well, over two minutes before: known by then, not asked (Wei 2026-12-28)."""
    c = with_stop(f"replaced-{case}", 10, 5)
    tells(c)
    sid = fake.stops(c.sx, K1)[0]["id"]
    by_app(c, sid)
    passes(c, 2 if case == "soon" else 5)
    c.check(moved(c, sl_price=50000) is None and [s[1] for s in stands_at(c)] == [5], "one goes on again", stands_at(c))
    if case == "late":
        c.set_target(240)
        c.settle(2)
        c.check(c.legs() == {"long": 14} and c.book() == 4 and not c.un.load(), "4 left, nothing asked", (c.legs(), c.book(), c.un.load()))
        new = fake.stops(c.sx, K1)[0]["id"]
        change(c, new, triggerStatus=2)
        change(c, sid, triggerStatus=0, closePiece=5, currentPiece=5)
        fire(c)
        change(c, new, triggerStatus=0)
        c.check(c.legs() == {"long": 9}, "it closed 5", c.legs())
        n = len(c.sent(CLOSE))
        c.set_target(0)
        c.settle(3)
        passes(c, 3)
        c.check(c.legs() == {"long": 9} and len(c.sent(CLOSE)) == n and c.book() == 0, "the exit sells none of the user's", (c.legs(), c.book(), c.un.load()))
        c.check(c.told == [("took_yours", None, "50,000", "0.005 BTC", None)], "  and they are told that 1 of its 5 was theirs", c.told)
        return c.out, c.ws
    if case == "bare":
        passes(c, 2)
        by_app(c, fake.stops(c.sx, K1)[0]["id"])
        passes(c, 6)
        c.set_target(0)
        c.settle(2)
        c.check(not asks(c) and c.legs() == {"long": 10} and c.book() == 0, "Blave's 5 go, nobody is asked", (asks(c), c.legs(), c.book()))
        return c.out, c.ws
    c.set_target(0)
    c.settle(2)
    c.check(c.un.load() and c.legs() == {"long": 15}, "asked, nothing closed", (c.un.load(), c.legs()))
    return c.out, c.ws


def words_theirs(case):
    """`seen`, and the user says the stop there (8 at 50,000) is their own (references/lib.md): at that price none is added, at another one Blave's own goes on
    beside it and follows Blave's part. there: they had said it is there. unlisted: … and CoinW lists none: nothing can be placed."""
    c = Chain(f"words-theirs-{case}")
    fake.manual(c.sx, K1, "long", 20, lev=5)
    tells(c)
    c.set_target(480)
    c.settle()
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
    moved(c, sl_price=50000)
    pid, adds = c.order._names(c.order.TPSL_DIR)[0], lambda: len(c.sent("/v1/perpum/addTpsl"))   # noqa: E731
    if case == "unlisted":
        c.off += 5
        pass_(c)
        got = [r["result"] for r in c.order.stop_is_there(c.env, SYM, "long")]
        e, was = moved(c, sl_price=51000), adds()
        c.check(got == ["seen"] and isinstance(e, c.order.StopUnrecognised) and adds() == was and not stands_at(c), "another price is refused, nothing is sent", (got, e, stands_at(c)))
        return c.out, c.ws
    passes(c, 3)
    c.off += 5
    b = str(fake.manual_stop(c.sx, K1, pid, 8, sl=50000))
    got = [(r["result"], r["standing"]) for r in (c.order.stop_is_there if case == "there" else c.order.stop_not_there)(c.env, SYM, "long")]
    c.check(got == [("seen", [])], "one is there that may be theirs", got)
    was, theirs = adds(), (b, 8, 50000.0, 0.0)
    moved(c, sl_price=50000)
    passes(c, 3)
    c.check(adds() == was and stands_at(c) == [theirs], "at that price: none is added", (adds(), stands_at(c)))
    e = moved(c, sl_price=51000)
    c.check(e is None and sorted(s[1:] for s in stands_at(c)) == [(8, 50000.0, 0.0), (8, 51000.0, 0.0)] and adds() == was + 1, "at another price: Blave's own is on, beside theirs", (e, stands_at(c)))
    stood = at_the_close(c)
    c.set_target(180)
    c.settle(2)
    passes(c, 6)
    c.check(stood == [[(8, 50000.0)]], "Blave reduces: while it is not certain whose that one is, its own is off when the close leaves", stood)
    c.check(sorted(s[1:] for s in stands_at(c)) == [(3, 51000.0, 0.0), (8, 50000.0, 0.0)], "  and follows, theirs does not", stands_at(c))
    c.set_target(0)
    c.settle(3)
    passes(c, 3)
    c.check(stands_at(c) == [theirs] and c.legs() == {"long": 20}, "Blave goes out: theirs stays", (stands_at(c), c.legs()))
    return c.out, c.ws


def gave_up_over(how):
    """Blave had stopped sending a stop; that is over: the user says it is not there (known), or all was sold and Blave is in again (flat).
    A stop that then cannot follow Blave's part is told of as ever."""
    c = with_stop(f"gave-up-over-{how}", 0, 5)
    tells(c)
    inner, code = fake.answer, ["500"]
    fake.answer = lambda st, m, p, q, a: {"code": int(code[0]), "msg": "x"} if code[0] and (m, p) in (
        ("POST", "/v1/perpum/addTpsl"), ("POST", "/v1/perpum/updateTpsl")) else inner(st, m, p, q, a)

    def run(n):
        for _ in range(n):
            passes(c, 1)
            c.vw.tell_missing_stops()
    c.set_target(480)
    c.settle(1)
    run(16)
    c.check(c.flags[-1][3] and len(c.sent("/v1/perpum/addTpsl")) == 4, "it stopped, and they were told", (c.flags, len(c.sent("/v1/perpum/addTpsl"))))
    if how == "known":
        code[0] = "29001"   # refused for certain from here on
        c.order.stop_not_there(c.env, SYM, "long")
    else:
        code[0] = None
        c.set_target(0)
        c.settle(3)
        run(6)
        c.set_target(300)
        c.settle(2)
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
        run(2)
        c.check(stop_sizes(c) == [5] and c.legs() == {"long": 5}, "in again, with its stop", (stop_sizes(c), c.legs()))
        code[0] = "29001"
        c.set_target(480)
        c.settle(1)
    del c.told[:], c.flags[:]
    run(10)
    c.check([t[:4] for t in c.told] == [("stop_short", "stuck", "50,000", "0.005 BTC")] and not c.flags[0][3], "8 with a stop of 5: they are told", (c.told, c.flags, stop_sizes(c)))
    return c.out, c.ws


def unsent(case):
    """Neither the events channel nor Telegram takes a notice: it is not down as said, and goes out once when one does. off, price: by_user's.
    gave_up: Blave stopped sending a stop. left: a stop changed by the user stands after the exit. maybe: … one that may be theirs is too large. maybe_out: … and Blave is out. alike: two
    are the same. yours: one closed some of theirs."""
    got, full, on = [], [], [False]

    def go(c, n):
        for _ in range(n):
            passes(c, 1)
            c.vw.tell_missing_stops()
    user = 0 if case == "gave_up" else 5
    c = with_stop(f"unsent-{case}", user, 5 if case != "yours" else 8)
    from lib import events
    events._appender = lambda ev_type, payload=None, ts=None: on[0] and (got.append((payload or {}).get("reason")) or full.append(payload) or 1) or None
    pid, sid, inner = c.order._names(c.order.TPSL_DIR)[0], fake.stops(c.sx, K1)[0]["id"], fake.answer
    want = {"off": "no_stop_by_user", "price": "price_put_back", "gave_up": "resize_unseen", "left": "left_to_user", "maybe": "left_to_user", "maybe_out": "left_to_user", "alike": "stops_alike", "yours": "took_yours"}[case]
    if case == "off":
        by_app(c, sid)
    elif case == "price":
        change(c, sid, stopLossPrice=52000)
    elif case == "gave_up":
        fake.answer = lambda st, m, p, q, a: {"code": 500, "msg": "busy"} if (m, p) == ("POST", "/v1/perpum/addTpsl") else inner(st, m, p, q, a)
        c.set_target(480)
        c.settle(1)
    elif case == "left":
        change(c, sid, closePiece=10, currentPiece=10)
        go(c, 2)
        c.set_target(0)
        c.settle(2)
    elif case in ("alike", "maybe", "maybe_out"):
        fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
        c.order.cancel_protective_orders(c.env, SYM)
        moved(c, sl_price=49000)
        go(c, 2)
        c.off += 70
        fake.manual_stop(c.sx, K1, pid, 5, sl=49000)
        go(c, 6)
        if case == "alike":
            fake.manual_stop(c.sx, K1, pid, 5, sl=49000)
        else:
            c.set_target(180 if case == "maybe" else 0)
            c.settle(2)
    else:
        stay(c)
        c.set_target(180)
        c.settle(1)
        fire(c)
    go(c, 30)
    c.check(not got, "nobody could be told", got)
    on[0] = True
    go(c, 45)   # what is looked at every 10 minutes, tried again after 10
    c.check(got.count(want) == 1 and (case != "gave_up" or len(got) == 1), "said once it goes through, once", got)
    c.check(case != "maybe_out" or full[-1].get("maybe_yours"), "  as one that may be theirs", full)
    go(c, 30)
    c.check(got.count(want) == 1, "  and not again", got)
    return c.out, c.ws


def edited_unseen_fired():
    """The user changes the one that stood beside one Blave never recognised; that one fires right after Blave's exit and is let
    go: they are still to be told of theirs."""
    c, old = two_stops("edited-unseen-fired", 10)
    tells(c)
    change(c, old, stopLossPrice=40000, closePiece=4, currentPiece=4)
    passes(c, 1)
    c.order.cancel_protective_orders(c.env, SYM)   # none of Blave's own is on record from here on
    c.set_target(0)
    c.settle(3)
    fire(c)
    c.order.book_is_flat(c.env, SYM, "long")
    docs = [c.order._load(c.order.TPSL_DIR, i) for i in c.order._names(c.order.TPSL_DIR)]
    c.check([bool(d.get("sent")) for d in docs] in ([], [False]), "that one is let go", docs)
    passes(c, 5)
    c.check([t[2] for t in c.told if t[:2] == ("left_to_user", "closed")] == ["40,000"] and [s["id"] for s in fake.stops(c.sx, K1)] == [old],
            "told of the one still there, once", (c.told, stop_sizes(c), c.legs()))
    return c.out, c.ws


def change_half():
    """It is answered with success and the list shows another thing than was asked for: replaced."""
    c = with_stop("change-half", 5, 5)
    moved(c, tp_price=70000)

    def half(st, q, answer):
        got = answer()
        for s in st["accounts"][K1]["stops"]:
            if s["triggerStatus"] == 0:
                s.update(stopProfitPrice=None)
        return got
    on_change(c, half)
    n = len(c.sent())
    c.check(moved(c, sl_price=51000) is None and stop_moves(c, n) == "~-+" and [s[1:] for s in stands_at(c)] == [(5, 51000.0, 70000.0)], "both prices again, one stop",
            (stop_moves(c, n), stands_at(c)))
    return c.out, c.ws


def change_unread(done=True):
    """The list cannot be read after a change: nothing is cancelled blind, one stop stands, and the next round reads which."""
    c = with_stop(f"change-unread-{done}", 5, 5)
    sid, n, blind = stands_at(c)[0][0], len(c.sent()), []
    real = fake.answer

    def answer(st, method, path, q, acct):
        if (method, path) == ("POST", "/v1/perpum/updateTpsl"):
            blind.append(1)
            return real(st, method, path, q, acct) if done else {"code": 0, "msg": ""}
        if blind and (method, path) == ("GET", "/v1/perpum/TPSL"):
            return {"code": 500, "msg": "busy"}
        return real(st, method, path, q, acct)
    fake.answer = answer
    c.set_target(180)
    pass_(c)
    c.check(stop_moves(c, n).strip("~") == "" and len(stands_at(c)) == 1, "nothing but the change is sent", (stop_moves(c, n), stands_at(c)))
    fake.answer, n = real, len(c.sent())
    passes(c, 2)
    c.check(stop_moves(c, n) == ("" if done else "~") and stands_at(c) == [(sid, 3, 50000.0, 0.0)] and not c.order.owed_stops(), "read again: 3", (stop_moves(c, n), stands_at(c)))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and not c.un.load(), "  the exit leaves the user's", (c.legs(), c.un.load()))
    return c.out, c.ws


def change_unread_undone():
    return change_unread(False)


def change_read_once():
    """The first read after a change still has the old stop and the three after it fail: that one read is no ground to cancel it."""
    c = with_stop("change-read-once", 5, 5)
    sid, n, reads = stands_at(c)[0][0], len(c.sent()), []
    real = fake.answer

    def answer(st, method, path, q, acct):
        if (method, path) == ("POST", "/v1/perpum/updateTpsl"):
            reads.append(1)
            return {"code": 0, "msg": ""}
        if reads and (method, path) == ("GET", "/v1/perpum/TPSL"):
            reads.append(1)
            if 2 < len(reads) < 6:
                return {"code": 500, "msg": "busy"}
        return real(st, method, path, q, acct)
    fake.answer = answer
    c.set_target(180)
    pass_(c)
    c.check(stop_moves(c, n).strip("~") == "" and stands_at(c) == [(sid, 5, 50000.0, 0.0)], "nothing but the change is sent", (stop_moves(c, n), stands_at(c)))
    fake.answer, n = real, len(c.sent())
    passes(c, 2)
    c.check(stop_moves(c, n) == "~" and stands_at(c) == [(sid, 3, 50000.0, 0.0)], "read again: 3", (stop_moves(c, n), stands_at(c)))
    return c.out, c.ws


def change_fires(new=True, named=True):
    """It fires right while it is changed, at the new quantity or the old one: that much is off Blave's part, never the user's."""
    c = with_stop(f"change-fires-{new}-{named}", 5, 5)
    fake.update(c.sx, lambda st: st.update(no_maker=not named))
    n = len(c.sent())

    def fires(st, q, answer):
        got = answer() if new else {"code": 9012, "msg": "Position not found."}
        a = st["accounts"][K1]
        s = next(x for x in a["stops"] if x["triggerStatus"] == 0)
        lg = next(x for x in a["legs"] if x["id"] == s["openId"])
        s["triggerStatus"] = 1
        fake._close_leg(st, a, lg, s["closePiece"], 50000.0, "api", "stopLoss", s["id"] if named else None)
        return got
    on_change(c, fires)
    tells(c)
    c.set_target(480)
    passes(c, 4)
    took = 8 if new else 5
    c.check(c.legs() == {"long": 13 - took} and stop_moves(c, n) == "~" and not stop_sizes(c), f"{took} closed, no stop beside the user's", (c.legs(), stop_moves(c, n), stop_sizes(c)))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load() and not c.order.owed_stops(), "  the exit leaves the user's 5, nothing to ask",
            (c.legs(), c.book(), c.un.load(), c.order.owed_stops()))
    c.check("missing" not in [t[0] for t in c.told], "  it fired: not told that it is gone", c.told)
    return c.out, c.ws


def change_fires_old():
    return change_fires(new=False)


def change_fires_unnamed():
    return change_fires(named=False)


def change_drops(judged=False):
    """The change takes the stop off and puts nothing there: owed, its owner is told, and their answer puts it back. judged: CoinW's
    lists say that it did not fire: put back without being asked."""
    c = unjudged(with_stop(f"change-drops-{judged}", 5, 5), judged)
    tells(c)

    def drop(st, q, answer):
        for s in st["accounts"][K1]["stops"]:
            s.update(triggerStatus=2)
        return {"code": 0, "msg": ""}
    on_change(c, drop)
    c.set_target(480)
    passes(c, 6)
    if judged:
        c.check(stop_sizes(c) == [8] and [t[0] for t in c.told] == ["missing", "restored"] and not c.order.owed_stops(), "one of 8 again, told so", (stop_sizes(c), c.told))
        return c.out, c.ws
    c.check(not stop_sizes(c) and [(t[0], t[-1]) for t in c.told] == [("missing", "unsure")], "told once that there may be none", (stop_sizes(c), c.told))
    got = [r["result"] for r in c.order.stop_not_there(c.env, SYM, "long")]
    passes(c, 3)
    c.check(got == ["put_back"] and stop_sizes(c) == [8] and not c.order.owed_stops(), "  it is not there, they say: one of 8", (got, stop_sizes(c)))
    return c.out, c.ws


def swap_order():
    """What a change in place does not do: all of the position Blave's, the new stop stands before the old one goes; part of
    it the user's, the old one first."""
    c = with_stop("swap-order", 0, 5)
    n = len(c.sent())
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    c.check(stop_moves(c, n) == "+-" and stop_sizes(c) == [5], "all Blave's: placed, then cancelled", (stop_moves(c, n), stop_sizes(c)))
    fake.update(c.sx, lambda st: st.update(no_update=True))
    fake.manual(c.sx, K1, "long", 5, lev=5)
    n = len(c.sent())
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=52000)
    c.check(stop_moves(c, n) == "~-+" and stop_sizes(c) == [5], "the user's beside it: cancelled, then placed", (stop_moves(c, n), stop_sizes(c)))
    n = len(c.sent())
    c.set_target(180)
    passes(c, 2)
    c.check(stop_moves(c, n) == "~-+" and stop_sizes(c) == [3] and not c.order.owed_stops(), "  so does a new size", (stop_moves(c, n), stop_sizes(c)))
    n = len(c.sent())
    c.guard.trip_halt("t", "test")
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=53000)
        got = None
    except c.order.ProtectionFailed as e:
        got = e
    c.guard.clear_halt("test")
    c.check(got and "-" not in stop_moves(c, n) and stop_sizes(c) == [3], "orders held: the old one is not taken off", (got, stop_moves(c, n), stop_sizes(c)))
    real = fake.answer

    def refuse(st, method, path, q, acct):
        if (method, path) == ("POST", "/v1/perpum/addTpsl") and float(q["stopLossPrice"]) == 61000:
            return {"code": 9610, "msg": "refused"}
        return real(st, method, path, q, acct)
    fake.answer = refuse
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=61000)
        got = None
    except c.order.ProtectionFailed as e:
        got = e
    c.check(got and [(s["closePiece"], float(s["stopLossPrice"])) for s in fake.stops(c.sx, K1)] == [(3, 52000.0)] and not c.order.owed_stops(),
            "the new price is refused: the old one is back at once, said", (got, fake.stops(c.sx, K1)))
    return c.out, c.ws


def swap_fired():
    """The old one fires right before its cancel: nothing is placed over the user's part."""
    c = with_stop("swap-fired", 5, 5)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    real, hit = c.order._send_stop_cancel, []

    def late(*a):
        if not hit:
            hit.append(1)
            fire(c)
        return real(*a)
    c.order._send_stop_cancel = late
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    except c.order.ProtectionFailed:
        pass
    passes(c, 4)
    c.check(hit and c.legs() == {"long": 5} and not stop_sizes(c) and not c.order.owed_stops(), "the user's 5, no stop on them",
            (c.legs(), stop_sizes(c), c.order.owed_stops()))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load(), "  the exit leaves them, nothing to ask", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def swap_lost():
    """The old one is off and the new one is never recognised: its owner is told, and their answer puts it there."""
    c = with_stop("swap-lost", 5, 5)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    tells(c)
    n = len(c.sent())
    c.set_target(480)
    fake.fault(c.sx, "POST", "/v1/perpum/addTpsl", "lost_before")
    passes(c, 3)
    c.check(stop_moves(c, n) == "~-+" and not stop_sizes(c) and [t[0] for t in c.told] == ["missing"], "sent once, told once", (stop_moves(c, n), stop_sizes(c), c.told))
    c.off += c.order.UNKNOWN_MIN_AGE_S
    got = [r["result"] for r in c.order.stop_not_there(c.env, SYM, "long")]
    passes(c, 3)
    c.check(got == ["put_back"] and stop_sizes(c) == [8] and not c.order.owed_stops() and c.legs() == {"long": 13}, "it is not there, they say: one of 8",
            (got, stop_sizes(c), c.order.owed_stops(), c.legs()))
    return c.out, c.ws


class Cut(BaseException):
    """The process ends here."""


def unread_after_cancel(c, times, cut=False):
    """CoinW takes the cancel of a stop and its list cannot be read `times` times after it. cut: the process ends at the
    first of those reads."""
    real, left, was_cut = fake.answer, [0], []

    def answer(st, method, path, q, acct):
        if (method, path) == ("DELETE", "/v1/perpum/order") and not was_cut and any(str(s["id"]) == str(q["id"]) for s in acct["stops"]):
            left[0] = times
        elif (method, path) == ("GET", "/v1/perpum/TPSL") and left[0]:
            left[0] -= 1
            if cut:
                left[0] = 0
                was_cut.append(1)
                raise Cut()
            return {"code": 500, "msg": "busy"}
        return real(st, method, path, q, acct)
    fake.answer = answer


def cancel_unread(user, times, cut=False):
    """Another price, and the list cannot be read after the old stop's cancel: it was Blave that took it off, so one stop at
    the new price stands from the round that reads it on, nothing is asked and nothing said."""
    c = with_stop(f"cancel-unread-{user}-{times}-{cut}", user, 5)
    tells(c)
    if user:
        fake.update(c.sx, lambda st: st.update(no_update=True))
    unread_after_cancel(c, times, cut)
    n = len(c.sent())
    try:
        moved(c, sl_price=51000)
    except Cut:
        c.order._sent.clear()
        c.order._made_by.clear()
        c.vw._book_flat_since.clear()
    most = 0
    for _ in range(8):
        passes(c, 1)
        most = max(most, len(stop_sizes(c)))
    c.check([s[1:] for s in stands_at(c)] == [(5, 51000.0, 0.0)] and most == 1, "one stop of 5 at the new price", (stands_at(c), most, stop_moves(c, n)))
    told = [t[0] for t in c.told if t[0] != "failed" or times < 5]   # unread for a whole round: that is said
    if user and times > 4:   # … and that there may be none: there is none meanwhile, the old one goes first
        c.check(told == ["missing", "restored"], "  told while it was not known, and when it stood", c.told)
        told = []
    c.check(stop_moves(c, n).count("+") == 1 and not c.un.load() and not told, "  placed once, nothing asked, nothing said", (stop_moves(c, n), c.un.load(), c.told))
    c.check(c.vw.book_stop_qty(SYM, "long") == 0.005 and not c.order.owed_stops(), "  Blave's part is 5", (c.vw.book_stop_qty(SYM, "long"), c.order.owed_stops()))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs().get("long", 0) == user and c.book() == 0 and not c.un.load(), "  and the exit closes that", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def cancel_unread_fired(times):
    """The same, but the old one fired just before the cancel: that much is off Blave's part and nothing goes over the user's."""
    c = with_stop(f"cancel-unread-fired-{times}", 5, 5)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    unread_after_cancel(c, times)
    real, hit = c.order._send_stop_cancel, []

    def late(*a):
        if not hit:
            hit.append(1)
            fire(c)
        return real(*a)
    c.order._send_stop_cancel = late
    moved(c, sl_price=51000)
    passes(c, 6)
    c.check(hit and c.legs() == {"long": 5} and not stop_sizes(c), "the user's 5, no stop on them", (c.legs(), stop_sizes(c)))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load(), "  the exit leaves them", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def all_in_doubt(judged=False):
    """The user takes Blave's stop of 3 off and closes 3 of their own: it may have fired. Blave buys to 10 (a stop for 7: the 3
    in doubt have none), its exit closes 7 and waits with 3. The stop goes with the 7: had the first one fired, one for those 3 would close the user's own. They
    have been told that it is gone, and that 3 are held back till they answer. judged: the 3 are on a row of the user's own."""
    c = unjudged(Chain(f"all-in-doubt-{judged}"), judged)
    c.set_target(180)
    c.settle(2)
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    fake.manual(c.sx, K1, "long", 8, lev=5)
    passes(c, 2)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    fake.manual(c.sx, K1, "long", -3)
    passes(c, 2)
    c.set_target(600)
    c.settle(3)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    except Exception:
        pass
    passes(c, 2)
    c.check(c.book() == 10 and stop_sizes(c) == [10 if judged else 7], "a stop for what is surely Blave's", (c.book(), stop_sizes(c)))
    if judged:
        passes(c, 3)   # over two minutes since the first one went: `replaced` has the exit before that
    c.set_target(0)
    c.settle(2)
    passes(c, 2)
    if judged:
        c.check(c.legs() == {"long": 5} and not stop_sizes(c) and c.book() == 0 and not c.un.load(), "all 10 go, and the stop: nothing to ask", (c.legs(), stop_sizes(c), c.book(), c.un.load()))
        return c.out, c.ws
    c.check(c.un.load() and c.legs() == {"long": 8} and c.book() == 3, "7 closed, 3 wait for the user's answer", (c.legs(), c.book()))
    c.check(not stop_sizes(c) and [r["ask"]["held"] for r in c.un.load().values()] == ["0.003 BTC"] and "那張 0.003 BTC 的停損不見了" in asked(c) and "先留 0.003 BTC 不平倉" in asked(c) and not c.notes,
            "none stands for those 3, and they have been asked, by the platform alone", (stop_sizes(c), c.un.load(), asked(c), c.notes))
    for pid in list(c.un.load()):
        c.un.resolve(SYM, 0, park_id=pid)
    quiet(c, 60)
    quiet(c, 60)
    c.check(c.legs() == {"long": 5} and not stop_sizes(c) and c.book() == 0, "it did not fire: they go too, and the stop", (c.legs(), stop_sizes(c), c.book()))
    return c.out, c.ws


def one_at_a_time():
    """A cancel that is answered and does nothing: no other stop goes beside the one that stands, whatever is asked for."""
    c = with_stop("one-at-a-time", 5, 5)
    stay(c)
    tells(c)
    most = 1
    for px in (50500, 51000, 51500, 52000, 52500):
        try:
            c.order.place_protective_orders(c.env, SYM, "long", sl_price=px)
        except c.order.ProtectionFailed:
            pass
        passes(c, 1)
        most = max(most, len(stop_sizes(c)))
    c.set_target(180)
    passes(c, 4)
    most = max(most, len(stop_sizes(c)))
    c.check(most == 1 and c.legs() == {"long": 8} and c.book() == 3, "one stop all along", (most, stop_sizes(c), c.legs(), c.book()))
    c.check([t for t in c.told if t[0] == "stop_stuck"] == [("stop_stuck", ch, "50,000", "0.005 BTC", None) for ch in ("price", "moved")],
            "its owner is told that it has the old price, and once that it would close theirs", c.told)
    fire(c)
    c.check(c.legs() == {"long": 3}, "it fires: 5 closed, not all 8", c.legs())
    return c.out, c.ws


def stuck_moved():
    """Told after two minutes, the user takes it off in the app: Blave places its own, asks nothing at the exit."""
    c = with_stop("stuck-moved", 5, 5)
    tells(c)
    old = fake.stops(c.sx, K1)[0]["id"]
    stay(c)
    c.set_target(180)
    passes(c, 2)
    c.check(not c.told, "within two minutes: nothing said", c.told)
    unread, real = [True], fake.answer
    fake.answer = lambda st, m, p, q, a: {"code": 500, "msg": "busy"} if unread[0] and (m, p) == ("GET", "/v1/perpum/TPSL") else real(st, m, p, q, a)
    c.off += 120
    c.vw.tell_missing_stops()
    c.check(not c.told, "the list cannot be read: nothing said", c.told)
    unread[0] = False
    c.off += 30
    c.guard.trip_halt("t", "test")
    c.vw.tell_missing_stops()
    c.guard.clear_halt("test")
    c.check(c.told == [("stop_stuck", "moved", "50,000", "0.005 BTC", True)] and stop_sizes(c) == [5], "still there: told, orders held", (c.told, stop_sizes(c)))
    passes(c, 5)
    c.check(len(c.told) == 1, "  once", c.told)
    c.off += 6 * 3600
    passes(c, 1)
    c.check(c.told[1:] == [("stop_stuck", "moved", "50,000", "0.005 BTC", None)], "  again after 6 hours", c.told)
    by_app(c, old)
    passes(c, 2)
    c.check(stop_sizes(c) == [3] and not c.order.owed_stops(), "taken off in the app: Blave's own of 3 is placed", (stop_sizes(c), c.order.owed_stops()))
    stay(c, False)
    passes(c, 8)
    c.check(len(c.told) == 2 and stop_sizes(c) == [3], "  nothing more said", (c.told, stop_sizes(c)))
    c.set_target(0)
    c.settle(3)
    passes(c, 3)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load() and not stop_sizes(c), "the exit closes the 3 and asks nothing",
            (c.legs(), c.book(), c.un.load(), stop_sizes(c)))
    return c.out, c.ws


def stuck_late():
    """The cancel takes effect minutes later, by itself: Blave's own is placed then."""
    c = with_stop("stuck-late", 5, 5)
    tells(c)
    old = fake.stops(c.sx, K1)[0]["id"]
    stay(c)
    c.set_target(180)
    passes(c, 1)
    c.check(stop_sizes(c) == [5], "still listed: nothing beside it", stop_sizes(c))
    stay(c, False)
    by_app(c, old)
    passes(c, 2)
    c.check(stop_sizes(c) == [3] and not c.told and not c.order.owed_stops(), "gone: 3 placed, nothing said", (stop_sizes(c), c.told))
    return c.out, c.ws


def stuck_price():
    """Another price asked for, the old stop does not go; taken off in the app, the new price is placed, or the old one when
    CoinW refuses that."""
    c = with_stop("stuck-price", 5, 5)
    tells(c)
    real, refused = fake.answer, [False]
    fake.answer = lambda st, m, p, q, a: ({"code": 9610, "msg": "refused"} if (m, p) == ("POST", "/v1/perpum/addTpsl") and refused[0]
                                          and float(q["stopLossPrice"]) == 53000 else real(st, m, p, q, a))
    standing = lambda: [(s["closePiece"], float(s["stopLossPrice"])) for s in fake.stops(c.sx, K1)]   # noqa: E731
    for px, want in ((52000, 52000.0), (53000, 52000.0)):
        old = fake.stops(c.sx, K1)[0]["id"]
        stay(c)
        try:
            c.order.place_protective_orders(c.env, SYM, "long", sl_price=px)
        except c.order.ProtectionFailed:
            pass
        passes(c, 1)
        c.check(len(standing()) == 1 and standing()[0][1] != px, f"to {px}: the old one stands, nothing beside it", standing())
        by_app(c, old)
        stay(c, False)
        refused[0] = px == 53000
        passes(c, 3)
        c.check(standing() == [(5, want)] and not c.order.owed_stops(), f"  taken off: {want:.0f} is placed", (standing(), c.order.owed_stops()))
    c.check(not c.told, "nothing said: it took under two minutes", c.told)
    return c.out, c.ws


def stuck_hand_close(judged):
    """The user takes the old one off and closes 2 of their own in the same minute. Closes judged by reading: placed again.
    Not judged: nothing is placed, they are told Blave cannot tell, and it is once they say there is none."""
    c = with_stop(f"stuck-hand-close-{judged}", 5, 5)
    c.order.JUDGE_NOT_FILLED = judged
    tells(c)
    old = fake.stops(c.sx, K1)[0]["id"]
    stay(c)
    c.set_target(180)
    passes(c, 1)
    by_app(c, old)
    fake.manual(c.sx, K1, "long", -2)
    stay(c, False)
    passes(c, 7)
    if not judged:
        c.check(not stop_sizes(c) and c.told == [("missing", None, None, None, None, "unsure")], "not placed, told that it is not known", (stop_sizes(c), c.told))
        c.check([(float(s["sl"]), s["qty"]) for s in c.order.stops_in_doubt()] == [(50000.0, 0.003)] and not c.order.stop_is_there(c.env, SYM, "long"),
                "  it is what the agent asks about", c.order.stops_in_doubt())
        got = [r["result"] for r in c.order.stop_not_there(c.env, SYM, "long")]
        passes(c, 1)
        c.check(got == ["put_back"] and c.told[1:] == [("restored", None, None, None, None)], "  they say there is none: placed, told", (got, c.told))
    c.check(stop_sizes(c) == [3] and c.legs() == {"long": 6} and (c.told if judged else c.told[2:]) == [], "3 on Blave's 3", (stop_sizes(c), c.legs(), c.told))
    c.set_target(0)
    c.settle(3)
    passes(c, 3)
    c.check(c.legs() == {"long": 3} and c.book() == 0 and not c.un.load(), "the exit asks nothing", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def stuck_then_added():
    """The new one stands, the old one did not go, and then the user buys beside them: told to take it off; orders held, not
    that the new one is still to come."""
    c = with_stop("stuck-then-added", 0, 5)
    tells(c)
    stay(c)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=52000)
    except c.order.ProtectionFailed:
        pass
    fake.manual(c.sx, K1, "long", 5, lev=5)
    c.off += 150
    c.guard.trip_halt("t", "test")
    c.vw.tell_missing_stops()
    c.guard.clear_halt("test")
    c.check(len(stop_sizes(c)) == 2 and c.told == [("stop_stuck", "moved", "50,000", "0.005 BTC", None)], "told of the old one", (c.told, stop_sizes(c)))
    return c.out, c.ws


def stuck_closed():
    c = with_stop("stuck-closed", 5, 5)
    tells(c)
    old = fake.stops(c.sx, K1)[0]["id"]
    stay(c)
    c.set_target(0)
    c.settle(3)
    passes(c, 8)
    c.check(c.legs() == {"long": 5} and stop_sizes(c) == [5] and c.told == [("stop_stuck", "closed", "50,000", "0.005 BTC", None)],
            "Blave is out, its stop stands over the user's: told once", (c.legs(), stop_sizes(c), c.told))
    by_app(c, old)
    stay(c, False)
    passes(c, 3)
    c.set_target(300)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    c.set_target(0)
    c.settle(3)
    passes(c, 3)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load() and len(c.told) == 1 and not stop_sizes(c),
            "taken off in the app, in and out again: nothing asked, nothing said", (c.legs(), c.book(), c.un.load(), c.told, stop_sizes(c)))
    return c.out, c.ws


def stuck_both():
    """All of the position Blave's: the new one stands, the old one did not go. Said only when their prices differ."""
    c = with_stop("stuck-both", 0, 5)
    tells(c)
    old = fake.stops(c.sx, K1)[0]["id"]
    stay(c)
    c.set_target(180)
    passes(c, 7)
    c.check(not c.told, "the same price at two sizes: nothing for the user to decide", (c.told, stop_sizes(c)))
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=52000)
    except c.order.ProtectionFailed:
        pass
    stood = stop_sizes(c)
    c.check(len(stood) <= 2, "no third one", stood)
    by_app(c, old)
    stay(c, False)
    passes(c, 2)
    c.check([s[1:] for s in stands_at(c)] == [(3, 52000.0, 0.0)], "the old one goes: the one that stands gets the price asked for meanwhile", stands_at(c))
    old = fake.stops(c.sx, K1)[0]["id"]
    stay(c)
    for px in (53000, 54000):
        try:
            c.order.place_protective_orders(c.env, SYM, "long", sl_price=px)
        except c.order.ProtectionFailed:
            pass
    passes(c, 6)
    c.check(len(stop_sizes(c)) == 2 and c.told == [("stop_stuck", "both", "52,000", "0.003 BTC", None)], "two prices: told of the old one", (c.told, fake.stops(c.sx, K1)))
    by_app(c, old)
    stay(c, False)
    passes(c, 2)
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {} and c.book() == 0 and not c.un.load() and len(c.told) == 1, "taken off, then the exit: nothing asked", (c.legs(), c.book(), c.un.load(), c.told))
    return c.out, c.ws


def stuck_short(tp=False):
    """Blave adds beside the user's and the old stop neither changes nor goes: tried every round, and told after two minutes how
    much has no stop-loss. tp: it is a take-profit, no stop-loss is missing."""
    c = with_stop(f"stuck-short-{tp}", 5, 5)
    if tp:
        c.order.cancel_protective_orders(c.env, SYM)
        c.order.place_protective_orders(c.env, SYM, "long", tp_price=70000)
    tells(c)
    old = fake.stops(c.sx, K1)[0]["id"]
    stay(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    c.set_target(480)
    n = len(c.sent())
    passes(c, 3)
    c.check(not c.told and stop_moves(c, n) == "~-~-~-" and stop_sizes(c) == [5], "tried in every round, nothing said within two minutes", (c.told, stop_moves(c, n)))
    c.guard.trip_halt("t", "test")
    c.off += 60
    c.vw.tell_missing_stops()
    c.guard.clear_halt("test")
    said = [("failed", None, "70,000", "0.005 BTC", None)] if tp else [("stop_short", "stuck", "50,000", "0.005 BTC", True)]
    c.check(c.told == ([] if tp else said), "told what is not covered, orders held", c.told)
    passes(c, 3)
    c.check(c.told == said, "  once", c.told)
    c.off += 6 * 3600
    passes(c, 1)
    c.check(c.told[1:] == [(*said[0][:4], None)] and (not tp or c.whys == ["tp_short"] * 2), "  again after 6 hours", (c.told, c.whys))
    by_app(c, old)
    stay(c, False)
    passes(c, 1)
    c.check(stop_sizes(c) == [8] and not c.order.owed_stops(), "taken off in the app: one of 8 in the round that reads it", (stop_sizes(c), c.order.owed_stops()))
    passes(c, 5)
    c.check(len(c.told) == 2 and c.legs() == {"long": 13} and not c.un.load(), "  nothing more said or asked", (c.told, c.un.load()))
    return c.out, c.ws


def stuck_new_price(then=None):
    """Only the price changes, beside the user's, and the old stop neither changes nor goes: tried every round, told that it is
    at the old price, not while orders are held. then: 'grows' = Blave adds next, told at once. 'tp' = it was a take-profit
    that was asked for besides."""
    c = with_stop(f"stuck-new-price-{then}", 5, 5)
    tells(c)
    stay(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    n = len(c.sent())
    px = {"tp_price": 70000} if then == "tp" else {"sl_price": 51000}
    want = (50000.0, 70000.0) if then == "tp" else (51000.0, 0.0)
    c.check(moved(c, **px) and stands_at(c)[0][2:] == (50000.0, 0.0), "the old one stands", stands_at(c))
    passes(c, 3)
    c.check(stop_moves(c, n) == "~-" * 4 and not c.told, "tried again in every round", (stop_moves(c, n), c.told))
    c.off += 60
    c.guard.trip_halt("t", "test")
    c.vw.tell_missing_stops()
    c.guard.clear_halt("test")
    c.check(not c.told, "orders held: not said", c.told)
    passes(c, 2)
    said = ("failed", None, None, None, None) if then == "tp" else ("stop_stuck", "price", "50,000", "0.005 BTC", None)
    c.check(c.told == [said] and [t[:2] for t in c.typed] == [(None, None)], "told of the old price", (c.told, c.typed))
    if then == "grows":
        c.set_target(480)
        passes(c, 2)
        c.check(c.told[1:] == [("stop_short", "stuck", "50,000", "0.005 BTC", None)], "Blave adds: told at once, not 6 hours later", c.told)
    told = len(c.told)
    stay(c, False)
    passes(c, 2)
    c.check([s[1:] for s in stands_at(c)] == [(8 if then == "grows" else 5, *want)] and not c.order.owed_stops() and len(c.told) == told, "it goes at last: as asked", (stands_at(c), c.told))
    n = len(c.sent())
    passes(c, 3)
    c.check(stop_moves(c, n) == "", "  and that is all", stop_moves(c, n))
    return c.out, c.ws


def price_unread():
    """The list cannot be read after a change of price CoinW did not make: the next round makes it. A take-profit asked for
    meanwhile leaves the new stop-loss as asked."""
    c = with_stop("price-unread", 5, 5)
    tells(c)
    real, on = fake.answer, []

    def answer(st, method, path, q, acct):
        if (method, path) == ("POST", "/v1/perpum/updateTpsl"):
            on.append(1)
            return {"code": 0, "msg": ""}
        if on and (method, path) == ("GET", "/v1/perpum/TPSL"):
            return {"code": 500, "msg": "busy"}
        return real(st, method, path, q, acct)
    fake.answer = answer
    n = len(c.sent())
    c.check(moved(c, sl_price=51000) and stop_moves(c, n) == "~" and stands_at(c)[0][2] == 50000, "not cancelled", (stop_moves(c, n), stands_at(c)))
    passes(c, 5)
    c.check(not [t for t in c.told if t[0] == "missing"], "  a stop stands, whichever: not said to be missing", c.told)
    fake.answer = real
    passes(c, 1)
    c.check([s[1:] for s in stands_at(c)] == [(5, 51000.0, 0.0)] and not c.order.owed_stops(), "read again: changed", stands_at(c))
    on.clear()
    fake.answer = answer
    moved(c, sl_price=52000)
    fake.answer = real
    moved(c, tp_price=70000)
    c.check([s[1:] for s in stands_at(c)] == [(5, 52000.0, 70000.0)], "both prices", stands_at(c))
    return c.out, c.ws


def late_cancel(by_hand=0, kept=False, judged=False):
    """A cancel that did nothing, then the same stop is changed in place after all — and the cancel takes effect: Blave sent it, so
    another is placed. by_hand: the user closes that much in the same round, it cannot be told: they hear that there may be none.
    kept: it is wanted again as it was, instead of being changed. judged: CoinW's lists say that the user closed that much, not the stop:
    another is placed all the same."""
    c = unjudged(with_stop(f"late-cancel-{by_hand}-{kept}-{judged}", 5, 5), judged)
    tells(c)
    old = fake.stops(c.sx, K1)[0]["id"]
    stay(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    moved(c, sl_price=51000)
    if kept:
        c.check(moved(c, sl_price=50000) is None and c.order.stuck_stops() == [] and c.order.owed_stops() == [], "wanted as it is", (c.order.stuck_stops(), c.order.owed_stops()))

    def changed(st, q, answer):
        for s in st["accounts"][K1]["stops"]:
            if str(s["id"]) == str(q["id"]) and s["triggerStatus"] == 0:
                s.update({k: q[k] for k in ("closePiece", "stopLossPrice", "stopProfitPrice") if k in q})
        return {"code": 0, "msg": "Success"}
    on_change(c, changed)
    passes(c, 3)
    px = 50000.0 if kept else 51000.0
    c.check(stands_at(c) == [(str(old), 5, px, 0.0)] and not c.told, "it stands as asked", stands_at(c))
    fake.manual(c.sx, K1, "long", -1)   # the user closes 1 while it stands: it is taken for Blave's (portfolio.follow_account)
    passes(c, 2)
    by_app(c, old)
    if by_hand:
        fake.manual(c.sx, K1, "long", -by_hand)
    stay(c, False)
    passes(c, 1)
    if by_hand:
        passes(c, 8)
        if judged:
            c.check(stop_sizes(c) == [5] and not c.told and c.book() == 5, "it did not fire: placed again, nothing told", (stop_sizes(c), c.told, c.book()))
            return c.out, c.ws
        c.check(not stop_sizes(c) and c.told == [("missing", None, None, None, None, "unsure")], "it may have fired: not placed, told", (stop_sizes(c), c.told))
        return c.out, c.ws
    c.check([s[1:] for s in stands_at(c)] == [(4, px, 0.0)] and not c.told and not c.order.owed_stops(), "gone: another in the round that reads it", (stands_at(c), c.told))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load(), "  the exit asks nothing", (c.legs(), c.un.load()))
    return c.out, c.ws


def late_cancel_close(drop):
    """A stop whose cancel did nothing goes together with one of Blave's own closes: at the price asked for it is put back once.
    drop: it was to go for good, the other one stands."""
    c = with_stop(f"late-cancel-close-{drop}", 0 if drop else 5, 5)
    old = fake.stops(c.sx, K1)[0]["id"]
    stay(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    moved(c, sl_price=51000)
    real = fake.answer

    def answer(st, method, path, q, acct):
        if method == "DELETE" and path == CLOSE:
            for s in acct["stops"]:
                if str(s["id"]) == str(old):
                    s["triggerStatus"] = 2
        return real(st, method, path, q, acct)
    fake.answer = answer
    stay(c, False)
    c.set_target(180)
    passes(c, 4)
    c.check([s[1:] for s in stands_at(c)] == [(3, 51000.0, 0.0)] and not c.order.owed_stops() and not c.un.load(), "one of 3 at the new price", (stands_at(c), c.order.owed_stops()))
    return c.out, c.ws


def stuck_added(user):
    """A strategy that trades by itself adds while its first stop neither changes nor goes: the new stop is not lost, it stands from
    the round the old one is off. Until then its owner hears one thing, of the one that is in the way."""
    c = Chain(f"stuck-added-{user}")
    if user:
        fake.manual(c.sx, K1, "long", user, lev=5)
    c.order.open_position(c.env, SYM, "long", 0.005, sl_price=50000)
    old = fake.stops(c.sx, K1)[0]["id"]
    tells(c)
    stay(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    moved(c, sl_price=51000, qty=0.005)
    try:
        c.order.open_position(c.env, SYM, "long", 0.003, sl_price=48000)
        got = None
    except c.order.ProtectionFailed as e:
        got = e
    c.check(got and "placed by itself" in str(got) and c.legs() == {"long": user + 8} and 48000.0 not in [s[2] for s in stands_at(c)], "the entry is in, its stop is not on yet, said", (got, stands_at(c)))
    passes(c, 7)
    said = ("stop_short", "stuck", "50,000", "0.005 BTC", None) if user else ("stop_stuck", "both", "50,000", "0.005 BTC", None)
    c.check(c.told == [said], "told once, of the old one", c.told)
    by_app(c, old)
    stay(c, False)
    passes(c, 1)
    want = [(3, 48000.0, 0.0), (5, 51000.0, 0.0)]
    c.check(sorted(s[1:] for s in stands_at(c)) == want and not c.order.owed_stops(), "the old one is off: both stand", (stands_at(c), c.order.owed_stops()))
    n = len(c.sent())
    passes(c, 5)
    c.check(stop_moves(c, n) == "" and sorted(s[1:] for s in stands_at(c)) == want and len(c.told) == 1, "  and stay, nothing more said", (stop_moves(c, n), stands_at(c), c.told))
    return c.out, c.ws


def stuck_added_same():
    """The same with the price of the one that is stuck, and the first send of it is lost: still one more, not taken for it."""
    c = Chain("stuck-added-same")
    c.order.open_position(c.env, SYM, "long", 0.005, sl_price=50000)
    old = fake.stops(c.sx, K1)[0]["id"]
    stay(c)
    moved(c, sl_price=51000, qty=0.005)
    try:
        c.order.open_position(c.env, SYM, "long", 0.003, sl_price=51000)
    except c.order.ProtectionFailed:
        pass
    by_app(c, old)
    stay(c, False)
    passes(c, 2)
    c.check(sorted(s[1:] for s in stands_at(c)) == [(3, 51000.0, 0.0), (5, 51000.0, 0.0)] and not c.order.owed_stops(), "two at one price", stands_at(c))
    return c.out, c.ws


def exit_then_fires(user, flat, rounds, late=False, skew=0):
    """Blave is out and its stop still stands beside the user's position (its cancel does nothing, or is not due yet), it fires, and Blave
    enters again at once, or rounds later: the user hears of it once, and what is bought is Blave's, stop and exit and all.
    late: the list cannot be read from the exit on, and CoinW lists the close half a minute after it. Fewer of the user's than
    the stop is for (user < 8): all of theirs goes, and is said."""
    c = with_stop(f"exit-then-fires-{user}-{flat}-{rounds}-{late}-{skew}", user, 8)
    fake.SKEW_S[0] = skew
    c.off += 30 if skew else 0   # the stop has stood for longer than the clocks differ
    tells(c)
    stay(c)
    c.set_target(0)
    c.settle(1)
    passes(c, 3 if flat else 0)
    c.check(c.legs() == {"long": user} and stop_sizes(c) == [8], "out, its stop still there", (c.legs(), stop_sizes(c)))
    real, blind = fake.answer, [late]

    def answer(st, method, path, q, acct):
        if blind[0] and (method, path) == ("GET", "/v1/perpum/TPSL"):
            return {"code": 500, "msg": "busy"}
        got = real(st, method, path, q, acct)
        if blind[0] and "positions/history" in path:
            return real({**st, "accounts": {**st["accounts"]}}, method, path, q, {**acct, "events": []})
        return got
    fake.answer = answer
    fire(c)
    stay(c, False)
    passes(c, rounds, 5)
    n = len(c.sent(OPEN))
    c.set_target(480)
    c.settle(2)
    if late:
        c.check(len(c.sent(OPEN)) == n, "nothing is bought while it cannot be read", c.sent(OPEN)[n:])
        c.check(not c.errors(), "  and that is no order error", c.errors())
        blind[0] = False
        passes(c, 3, 10)
    c.check(c.legs() == {"long": max(user, 8)} and c.book() == 8 and c.vw.book_stop_qty(SYM, "long") == 0.008, "all that is bought is Blave's",
            (c.legs(), c.book(), c.vw.book_stop_qty(SYM, "long")))
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    passes(c, 2)
    c.check(stands_at(c)[0][1:3] == (8, 51000.0) and len(stop_sizes(c)) == 1, "  and has its stop", stands_at(c))
    c.check([t for t in c.told if t[0] != "failed"] == [("took_yours", None, "50,000", f"0.00{min(user, 8)} BTC", None)], "its owner hears of it, once", c.told)
    c.set_target(0)
    c.settle(2)
    quiet(c, 60)
    c.check(c.legs() == ({"long": user - 8} if user > 8 else {}) and c.book() == 0 and not stop_sizes(c) and not c.un.load(), "its exit takes all of it, and no more",
            (c.legs(), c.book(), stop_sizes(c)))
    return c.out, c.ws


def larger_fires(user, named=True, out=False):
    """Blave's 5 are down to 3 (out: to none), its stop could not be made smaller or taken off, and fires for all there is, the user's
    part with it: they hear how much of it was theirs. named: CoinW says which stop closed it."""
    c = with_stop(f"larger-fires-{user}-{named}-{out}", user, 5)
    tells(c)
    stay(c)
    fake.update(c.sx, lambda st: st.update(no_update=True, no_maker=not named))
    c.set_target(0 if out else 180)
    c.settle(2)
    passes(c, 2)
    held = 0 if out else 3
    c.check(c.legs() == {"long": user + held} and stop_sizes(c) == [5], "the stop is larger than what is there", (c.legs(), stop_sizes(c)))
    c.told.clear()
    seen, tell = [], c.vw._protect_alert

    def alert(vid, sym, side, reason, change, err=None, **k):
        seen.append((reason, (k.get("stop") or {}).get("qty")))
        return tell(vid, sym, side, reason, change, err, **k)
    c.vw._protect_alert = alert
    fire(c)
    stay(c, False)
    passes(c, 8)
    c.check(c.legs() == {} and [s for s in seen if s[0] == "took_yours"] == [("took_yours", f"0.00{user} BTC")], "it took the user's too: told once, how much", (c.legs(), seen))
    c.set_target(0)
    c.settle(2)
    quiet(c, 60)
    c.check(c.legs() == {} and c.book() == 0 and not c.un.load() and not c.errors(), "  nothing is asked or left", (c.legs(), c.book(), c.un.load(), c.errors()))
    return c.out, c.ws


def fires_in_two(size, order=False, gap=1):
    """A stop's close comes in two rows, the second `gap` passes later (order: orders/history counts no more than the first until then):
    what is written down is all of it, or the next exit closes the user's."""
    c = with_stop(f"fires-in-two-{size}-{order}-{gap}", 4, size)
    fake.update(c.sx, lambda st: st.update(split_stop=2, split_order=order))
    fire(c)
    c.check(c.legs() == {"long": 4}, "it fired", c.legs())
    passes(c, gap, 5)
    fake.rest_of_close(c.sx, K1)
    passes(c, 8)
    c.set_target(0)
    c.settle(3)
    quiet(c, 60)
    c.check(c.legs() == {"long": 4} and c.book() == 0 and not c.un.load(), "Blave is out, the user's 4 are there", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def put_back_in_doubt(user):
    """The user takes Blave's stop off in the app and has Blave place another: whether the first one fired is not known, and the
    new one stays all the same, no larger than Blave's part."""
    c = with_stop(f"put-back-in-doubt-{user}", user, 5)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    c.check(stop_sizes(c) == [5], "placed", stop_sizes(c))
    for _ in range(6):
        quiet(c, 60)
    c.check(stop_sizes(c) == [5] and c.legs() == {"long": user + 5}, "the one they asked for stands", (stop_sizes(c), c.legs()))
    c.set_target(0)
    c.settle(2)
    for pid in list(c.un.load()):
        c.un.resolve(SYM, 0, park_id=pid)
    quiet(c, 60)
    quiet(c, 60)
    c.check(c.legs() == ({"long": user} if user else {}) and not stop_sizes(c) and c.book() == 0, "it did not fire: out, and the stop gone", (c.legs(), stop_sizes(c), c.book()))
    return c.out, c.ws


def exit_then_told_late(again=False, flat=False):
    """… CoinW lists that close only 40 s after it, when the book has been flat for long: its owner hears of it all the same.
    again: only after minutes, when the entry that waited for it has gone out: it is no part of what was bought either.
    flat: only after three minutes and more, and nothing was bought."""
    c = with_stop(f"exit-then-told-late-{again}-{flat}", 12, 8)
    tells(c)
    stay(c)
    c.set_target(0)
    c.settle(1)
    real, late = fake.answer, [True]

    def answer(st, method, path, q, acct):
        got = real(st, method, path, q, acct)
        if late[0] and "positions/history" in path:
            return real(st, method, path, q, {**acct, "events": []})
        return got
    fake.answer = answer
    fire(c)
    stay(c, False)
    passes(c, 4, 10)
    if flat:
        passes(c, 10, 10)
    if again:
        c.set_target(480)
        quiet(c, 150)
        c.check(c.legs() == {"long": 12} and c.vw.book_stop_qty(SYM, "long") == 0.008, "bought after two minutes", (c.legs(), c.vw.book_stop_qty(SYM, "long")))
    c.check(not [t for t in c.told if t[0] != "failed"], "not known yet: nothing is said", c.told)
    said, alert = [], c.vw._protect_alert
    c.vw._protect_alert = lambda *a, **k: said.append((k.get("stop") or {}).get("qty")) or alert(*a, **k)
    late[0] = False
    passes(c, 3, 10)
    c.check(said == ["0.008 BTC"], "how much of it was theirs", said)
    c.check([t for t in c.told if t[0] != "failed"] == [("took_yours", None, "50,000", "0.008 BTC", None)], "then it is, once", c.told)
    c.check(c.vw.book_stop_qty(SYM, "long") == (0.008 if again else 0), "  and what Blave holds is as it was", c.vw.book_stop_qty(SYM, "long"))
    return c.out, c.ws


def fires_at_cancel(late, named=True, rows=0, legs=0):
    """From now on a stop fires the moment its cancel arrives: it is off the list, while the position and what closed on it read as
    before for `late` more seconds, what closed for `rows` when that is longer, the position for `legs`. named: orders/history says which stop it was."""
    real, was = fake.answer, {"until": 0}

    def answer(st, method, path, q, acct):
        if (method, path) == ("DELETE", "/v1/perpum/order") and acct:
            s = next((s for s in acct["stops"] if str(s["id"]) == str(q["id"]) and s["triggerStatus"] == 0), None)
            leg = s and next((x for x in acct["legs"] if x["id"] == s["openId"]), None)
            if leg and "legs" not in was:   # the first one only
                was.update(until=time.time() + late, legs=copy.deepcopy(acct["legs"]), events=copy.deepcopy(acct["events"]), orders=copy.deepcopy(acct["orders"]))
                s["triggerStatus"] = 1
                fake._close_leg(st, acct, leg, min(leg["n"], s["closePiece"]), 50000.0, "api", "stopLoss", s["id"] if named else None)
                return {"code": 0, "msg": "", "data": None}
        if method == "GET" and acct and time.time() < was["until"] + max(0, legs - late) and "legs" in was:
            acct = {**acct, "legs": was["legs"]}
        if method == "GET" and acct and time.time() < was["until"] + max(0, rows - late):
            own = [r for r in acct["events"] if r.get("liquidateBy") == "manual"]   # Blave's own closes show
            acct = {**acct, "orders": was["orders"], "events": was["events"] if time.time() < was["until"] else [*was["events"], *(r for r in own if r not in was["events"])]}
        return real(st, method, path, q, acct)
    fake.answer = answer
    return was


def exit_fires_at_cancel(late, named, again):
    """Blave's exit takes its stop off first, and it fires at that moment; what it closed is listed `late` seconds after. It closed Blave's own: the exit closes
    nothing more, the user's 12 stay, there is nothing to tell. What Blave then buys is its own."""
    c = with_stop(f"exit-fires-at-cancel-{late}-{named}-{again}", 12, 8)
    tells(c)
    fires_at_cancel(late, named)
    c.set_target(0)
    c.settle(1)
    for _ in range(40):
        if not stop_sizes(c):
            break
        passes(c, 1, 2)
    c.check(not stop_sizes(c) and c.legs()["long"] in (20, 12), "off the list", c.legs())
    if again:
        c.set_target(480)
        c.settle(2)
    passes(c, 6, 10)
    c.check(c.legs() == {"long": 20 if again else 12}, "it had fired: Blave's 8, the user's 12 stay", c.legs())
    c.check([t for t in c.told if t[0] != "failed"] == [] and c.book() == (8 if again else 0), "  nothing of the user's went: nothing is said", c.told)
    c.check(c.vw.book_stop_qty(SYM, "long") == (0.008 if again else 0), "  what Blave holds is as it was", c.vw.book_stop_qty(SYM, "long"))
    quiet(c, 400)
    c.check(not [1 for p in c.order._names(c.order.TPSL_DIR) if c.order._load(c.order.TPSL_DIR, p).get("lately")], "nothing is kept of it after some minutes")
    return c.out, c.ws


def swap_fires_at_cancel(late, named, wait):
    """Blave 8 beside the user's 5 (12 when its exit comes at once), its stop is replaced and the earlier one fires as it is being taken off, listed `late` seconds after: that
    closed Blave's 8. The new one does not stay to close the user's, and Blave's exit, `wait` seconds on, does not either."""
    user = 5 if wait else 12
    c = with_stop(f"swap-fires-at-cancel-{late}-{named}-{wait}", user, 8)
    tells(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    was = fires_at_cancel(late, named)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    except c.order.ProtectionFailed:
        pass   # known in time
    was["until"] = was["until"] if wait else time.time() + late   # the exit comes before it is listed
    if wait:
        passes(c, wait // 10, 10)
        c.check(not [x for x in c.told if x[0] == "took_yours"], "it was Blave's own", c.told)
        c.check(c.vw.book_stop_qty(SYM, "long") == 0 and not stop_sizes(c), "what fired came off the book, no stop is left to close the user's",
                (c.vw.book_stop_qty(SYM, "long"), stop_sizes(c)))
    c.set_target(0)
    c.settle(2)
    quiet(c, 60)
    c.check(c.legs() == {"long": user} and c.book() == 0 and not stop_sizes(c) and not c.un.load(), "the user's are there",
            (c.legs(), c.book(), stop_sizes(c), c.un.load()))
    return c.out, c.ws


def stays_then_fires(late):
    """The cancel does nothing, and the stop fires later on: off the list at once, the position and its rows `late` seconds after."""
    c = with_stop(f"stays-then-fires-{late}", 12, 8)
    tells(c)
    stay(c)
    c.set_target(0)
    c.settle(1)
    passes(c, 4, 10)
    c.check(stop_sizes(c) == [8], "it stays", stop_sizes(c))
    acct = copy.deepcopy(fake.read(c.sx)["accounts"][K1])
    end, real = time.time() + late, fake.answer
    fake.answer = lambda st, method, path, q, a: real(st, method, path, q, {**a, **{k: acct[k] for k in ("legs", "events", "orders")}}
                                                      if method == "GET" and a and time.time() < end else a)
    fire(c)
    c.told.clear()
    passes(c, 6, 10)
    c.check(c.legs() == {"long": 4} and [t for t in c.told if t[0] != "failed"] == [("took_yours", None, "50,000", "0.008 BTC", None)],
            "its owner hears of it, once", (c.legs(), c.told))
    return c.out, c.ws


def swap_then_other_fires():
    """The earlier stop was taken off for good, and its successor of the same size fires a minute later: that is one stop, counted once, and as the
    one it was."""
    c = with_stop("swap-then-other-fires", 5, 8)
    tells(c)
    fake.update(c.sx, lambda st: st.update(no_update=True, no_maker=True))
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    new = str(fake.stops(c.sx, K1)[0]["id"])
    passes(c, 2, 30)
    fire(c)
    passes(c, 3, 10)
    c.check(not [x for x in c.told if x[0] == "took_yours"], "it was Blave's own", c.told)
    rows = [r for n in c.order._names(c.order.FIRED_DIR) for r in c.order._load(c.order.FIRED_DIR, n)["rows"]]
    c.check([(r["n"], r["stop"].split(".")[1]) for r in rows] == [(8, new)] and c.vw.book_stop_qty(SYM, "long") == 0, "one row, the new one's", (rows, new))
    quiet(c, 400)
    c.check(not [1 for p in c.order._names(c.order.TPSL_DIR) if c.order._load(c.order.TPSL_DIR, p).get("lately")], "nothing is kept of the earlier one after some minutes")
    return c.out, c.ws


def owed_then_target():
    """The stop-loss waits to be placed, none stands, and only a take-profit is asked for: what is placed has both."""
    c = with_stop("owed-then-target", 5, 8)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    stay(c)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    except c.order.ProtectionFailed:
        pass
    fake.update(c.sx, lambda st: st["accounts"][K1]["stops"][0].update(triggerStatus=2))
    stay(c, False)
    c.order.place_protective_orders(c.env, SYM, "long", tp_price=70000)
    passes(c, 3)
    c.check([s[1:4] for s in stands_at(c)] == [(8, 51000.0, 70000.0)], "both are on", stands_at(c))
    return c.out, c.ws


def swap_not_theirs(rows, again):
    """The earlier stop fired as it was being taken off, closed Blave's 8 beside the user's 5, and its row is listed `rows` seconds later. Blave
    sold nothing after it: nobody is told a part of the user's was closed, not with the strategy out and in again either."""
    c = with_stop(f"swap-not-theirs-{rows}-{again}", 5, 8)
    tells(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    was = fires_at_cancel(3, True, rows)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    except c.order.ProtectionFailed:
        pass
    passes(c, max(6, rows // 10 - 2), 10)
    if again:
        c.set_target(0)
        c.settle(1)
        passes(c, 2, 10)
        c.set_target(480)
        c.settle(1)
    c.off += max(0, was["until"] + max(0, rows - 3) - time.time())
    passes(c, 6, 10)
    c.check(not [x for x in c.told if x[0] == "took_yours"], "nothing of theirs is said to be closed", c.told)
    return c.out, c.ws


def stop_fired_book_written_down():
    """The book was brought to nothing for what the account lacks, not by a sale, and only then is the row of the stop that closed it
    listed, before and after Blave's next entry: it was Blave's own."""
    c = with_stop("stop-fired-book-written-down", 5, 8)
    pid = c.order._names(c.order.TPSL_DIR)[0]
    stop = {**c.order._load(c.order.TPSL_DIR, pid)["stops"][0]}
    row = lambda: {"id": "1", "n": 8, "at": int((time.time() - 60) * 1000), "kind": "book"}   # noqa: E731
    c.pf.apply_ledger_writeoff(SYM, "test", venue="coinw")
    for s in (stop, {**stop, "past": time.time()}):
        r = row()
        c.order._mark_yours("BTC", "long", pid, [(r, s)])
        c.check(c.book() == 0 and "yours" not in r, "nothing of theirs", (c.book(), r))
    return c.out, c.ws


def exit_beside_fewer(user):
    """As exit_before_listed, beside `user` of the user's, fewer than Blave's 8: the exit could close no more than those."""
    c = with_stop(f"exit-beside-fewer-{user}", user, 8)
    tells(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    was = fires_at_cancel(3, True, 60)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    except c.order.ProtectionFailed:
        pass
    said, alert = [], c.vw._protect_alert
    c.vw._protect_alert = lambda *a, **k: said.append((a, (k.get("stop") or {}).get("qty"))) or alert(*a, **k)
    c.set_target(0)
    c.settle(2)
    left = c.legs().get("long", 0)
    c.off += max(0, was["until"] + 57 - time.time())
    passes(c, 4, 10)
    told = [q for a, q in said if "took_yours" in map(str, a)]
    c.check(told == ([f"0.00{user - left} BTC"] if user > left else []), "its owner hears of what is missing of theirs, no more", (user, left, said, c.told))
    return c.out, c.ws


def reduced_then_written_down():
    """Blave sells 2 of its 8, and the stop of 8 fires before it is made smaller: 2 of what it closed were the user's. The book is then
    brought to nothing for what the account lacks, and only after that the row is listed."""
    c = with_stop("reduced-then-written-down", 12, 8)
    pid = c.order._names(c.order.TPSL_DIR)[0]
    stop = {**c.order._load(c.order.TPSL_DIR, pid)["stops"][0]}
    c.order.close_position_partial(c.env, SYM, "long", 0.002)
    row = {"id": "1", "n": 8, "at": int(time.time() * 1000), "kind": "book"}
    c.off += 1
    c.pf.apply_ledger_writeoff(SYM, "test", venue="coinw")
    c.order._mark_yours("BTC", "long", pid, [(row, stop)])
    c.check((row.get("yours") or {}).get("qty") == "0.002 BTC", "those 2 are said, not 8", row)
    return c.out, c.ws


def exit_part_before_listed():
    """As exit_before_listed, and only 6 of the 8 are sold before the row is there: those 6 were the user's."""
    c = with_stop("exit-part-before-listed", 12, 8)
    tells(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    was = fires_at_cancel(3, True, 60)
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    passes(c, 1, 10)
    c.set_target(120)
    c.settle(1)
    said, alert = [], c.vw._protect_alert
    c.vw._protect_alert = lambda *a, **k: said.append((k.get("stop") or {}).get("qty")) or alert(*a, **k)
    c.off += max(0, was["until"] + 57 - time.time())
    passes(c, 4, 10)
    c.check([t[0] for t in c.told if t[0] == "took_yours"] == ["took_yours"] and "0.006 BTC" in said and "0.008 BTC" not in said,
            "its owner hears of the 6, once", (c.told, said))
    return c.out, c.ws


def exit_before_listed(again):
    """The earlier stop fired as it was being taken off, and the exit goes out before CoinW lists that: it closes 8 of the user's. They hear
    of it when the row is there, once, and what Blave has bought since (again) stays its own."""
    c = with_stop(f"exit-before-listed-{again}", 12, 8)
    tells(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    was = fires_at_cancel(3, True, 60)
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
    passes(c, 1, 10)
    c.set_target(0)
    c.settle(1)
    c.check(c.book() == 0, "out", c.book())
    if again:
        c.set_target(480)
        c.settle(1)
    c.off += max(0, was["until"] + 57 - time.time())
    passes(c, 4, 10)
    c.check([t for t in c.told if t[0] != "failed"] == [("took_yours", None, "50,000", "0.008 BTC", None)], "its owner hears of it, once", c.told)
    c.check(c.vw.book_stop_qty(SYM, "long") == (0.008 if again else 0), "  what Blave holds is as it was", c.vw.book_stop_qty(SYM, "long"))
    return c.out, c.ws


def owed_price_refused(why):
    """A new price waits for the one before it to go, and another one is asked for and fails: the one that waits is still to be placed,
    not forgotten."""
    c = with_stop(f"owed-price-refused-{why}", 5, 8)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    stay(c)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
        c.check(False, "the earlier one stays: raises")
    except c.order.ProtectionFailed:
        pass
    if why not in ("standing", "one"):
        fake.update(c.sx, lambda st: st["accounts"][K1]["stops"][0].update(triggerStatus=2))   # the user takes it off in the app
    stay(c, False)
    pid = c.order._names(c.order.TPSL_DIR)[0]
    owed = lambda: [o["sl"] for o in c.order._load(c.order.TPSL_DIR, pid).get("owed") or []]   # noqa: E731
    c.check(owed() == ["51000"], "51,000 waits", owed())
    real = fake.answer
    code = 500 if why == "lost" else 9042   # refused, or it may stand
    fake.answer = lambda st, method, path, q, acct: ({"code": code, "msg": "price not allowed"} if (method, path) == ("POST", "/v1/perpum/addTpsl") and (why != "one" or str(q.get("stopLossPrice")).startswith("52000"))
                                                     else real(st, method, path, q, acct))
    if why == "halted":
        c.guard.trip_halt("t", "test")
    if why == "in_doubt":   # another one sent before it is not recognised yet: nothing is sent
        doc = c.order._load(c.order.TPSL_DIR, pid)
        doc["sent"] = {"kind": "book", "n": 8, "sl": "51500", "tp": None, "at": 1, "closed": 0, "before": []}
        c.order._save(c.order.TPSL_DIR, pid, doc)
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=52000)
        c.check(False, "refused: raises")
    except c.order.ProtectionFailed:
        pass
    fake.answer = real
    c.guard.clear_halt("test")
    if why in ("standing", "one"):   # the cancel works this time, the new one is refused (one: only at that price)
        c.check(len(owed()) + len(stop_sizes(c)) == 1, "one waits or stands", (owed(), stop_sizes(c)))
        passes(c, 3)
        c.check(stop_sizes(c) == [8] and not owed(), "and there is one, not two", (stands_at(c), owed()))
        return c.out, c.ws
    if why == "lost":
        c.check(owed() == [] and c.order._load(c.order.TPSL_DIR, pid)["sent"]["sl"] == "52000", "the new one may stand: the one that waited would be a second", owed())
        return c.out, c.ws
    c.check(owed() == ["51000"], "it still waits", owed())
    if why == "in_doubt":
        return c.out, c.ws
    passes(c, 3)
    c.check([s[1:3] for s in stands_at(c)] == [(8, 51000.0)] and not owed(), "and is placed", (stands_at(c), owed()))
    return c.out, c.ws


def exit_then_gone(judged=False):
    """… it goes, and nothing says whether it fired: nothing is bought for two minutes, then it is, and is Blave's. judged: at once."""
    c = unjudged(with_stop(f"exit-then-gone-{judged}", 12, 8), judged)
    stay(c)
    c.set_target(0)
    c.settle(1)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    fake.manual(c.sx, K1, "long", -1)   # so that it cannot be told
    n = len(c.sent(OPEN))
    c.set_target(480)
    passes(c, 3, 10)
    if not judged:
        c.check(len(c.sent(OPEN)) == n and not c.errors(), "waits", (c.sent(OPEN)[n:], c.errors()))
        real, asked = c.order._request, []
        c.order._request = lambda *a, **k: asked.append(a[:2]) or real(*a, **k)
        held = [c.order.entry_hold_until(SYM) is not None for _ in range(20)]
        c.order._request = real
        c.check(all(held) and len(asked) <= 6, "asked every second whether it may go, it does not read every time", (held, asked))
    quiet(c, 120)
    c.check(c.legs() == {"long": 19} and c.vw.book_stop_qty(SYM, "long") == 0.008, "then it buys, and all of it is Blave's", (c.legs(), c.vw.book_stop_qty(SYM, "long")))
    c.set_target(0)
    quiet(c, 60)
    c.check(c.legs() == {"long": 11} and not c.un.load(), "  its exit too", (c.legs(), c.un.load()))
    return c.out, c.ws


def exit_then_own_stop():
    """No earlier stop at all: the one that goes in for the first fill of an execution, before it is in the book, is this book's too."""
    c = Chain("exit-then-own-stop")
    c.set_target(480)
    c.settle()
    has, c.vw.book_has = c.vw.book_has, lambda *a: False
    execs, c.vw._executions = c.vw._executions, lambda sym: [{"started_ts": "2026-01-01T00:00:00+00:00"}]
    c.check(c.order._old_stops(c.env, SYM, "long") is False, "the first order may go")
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    fire(c)
    c.order.stopped_out(c.env, SYM, "long")
    c.check(c.order._old_stops(c.env, SYM, "long") is False, "  the second too")
    c.vw.book_has, c.vw._executions = has, execs
    c.check(c.order.fired_qty(SYM, "long", 0) == 0.008 and c.vw.book_stop_qty(SYM, "long") == 0, "what its own stop closed comes off this book",
            (c.order.fired_qty(SYM, "long", 0), c.vw.book_stop_qty(SYM, "long")))
    return c.out, c.ws


def exit_then_closed(judged=False):
    """… nothing ever says whether it fired, Blave has bought again, and the user closes the whole position: Blave's part went with it,
    once, and what it buys on a new signal is all its own."""
    c = unjudged(with_stop(f"exit-then-closed-{judged}", 12, 8), judged)
    stay(c)
    c.set_target(0)
    c.settle(1)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    fake.manual(c.sx, K1, "long", -1)
    c.set_target(480)
    quiet(c, 200)
    c.check(c.legs() == {"long": 19} and c.vw.book_stop_qty(SYM, "long") == 0.008, "bought after two minutes", (c.legs(), c.vw.book_stop_qty(SYM, "long")))
    fake.manual(c.sx, K1, "long", -19)
    quiet(c, 40)
    if not judged:   # else nothing is in question, and it goes by the account's reads
        c.check(c.order.ending(SYM, "long", 0) and c.vw.book_stop_qty(SYM, "long") == 0, "all closed by hand: nothing of it is there to sell", c.vw.book_stop_qty(SYM, "long"))
    quiet(c, 360)
    c.check(not c.legs() and c.vw.book_stop_qty(SYM, "long") == 0 and not c.un.load(), "  minutes later neither, and nothing is bought", (c.legs(), c.vw.book_stop_qty(SYM, "long"), c.un.load()))
    c.set_target(0)
    c.settle(1)
    c.set_target(480)
    quiet(c, 60)
    c.check(c.legs() == {"long": 8} and c.vw.book_stop_qty(SYM, "long") == 0.008, "a new signal: all of it is Blave's", (c.legs(), c.vw.book_stop_qty(SYM, "long")))
    return c.out, c.ws


def exit_then_hand(late):
    """… it goes and the user closes what is left themselves: the position is over while nothing says whether it fired. What Blave
    buys next is its own, also `late` when the end of that position is seen only after it."""
    c = with_stop(f"exit-then-hand-{late}", 12, 8)
    stay(c)
    c.set_target(0)
    c.settle(1)
    change(c, fake.stops(c.sx, K1)[0]["id"], triggerStatus=2)
    fake.manual(c.sx, K1, "long", -1)
    if late:
        quiet(c, 40)
        fake.manual(c.sx, K1, "long", -11)
    else:
        fake.manual(c.sx, K1, "long", -11)
        quiet(c, 40)
    c.set_target(480)
    quiet(c, 200)
    c.check(c.legs() == {"long": 8} and c.vw.book_stop_qty(SYM, "long") == 0.008, "all of it is Blave's", (c.legs(), c.vw.book_stop_qty(SYM, "long")))
    quiet(c, 300)
    c.check(c.legs() == {"long": 8} and c.vw.book_stop_qty(SYM, "long") == 0.008, "  and stays so", (c.legs(), c.vw.book_stop_qty(SYM, "long")))
    c.set_target(0)
    quiet(c, 60)
    c.check(not c.legs() and not c.un.load(), "  its exit too", (c.legs(), c.un.load()))
    return c.out, c.ws


def entry_waits_long(ends):
    """The list is not readable while an entry waits for it: after half an hour the page has one row, no order error and nothing sent; it goes
    once the list reads (`ends` 'read') or nothing waits for it any more ('flat')."""
    c = with_stop(f"entry-waits-long-{ends}", 12, 8)
    tells(c)
    stay(c)
    c.set_target(0)
    c.settle(1)
    real, blind = fake.answer, [True]
    fake.answer = lambda st, method, path, q, acct: ({"code": 500, "msg": "busy"} if blind[0] and (method, path) == ("GET", "/v1/perpum/TPSL")
                                                     else real(st, method, path, q, acct))
    n, errs = len(c.sent(OPEN)), len(c.errors())
    c.set_target(480)

    def rows(live=True):
        try:
            return [r for r in json.load(open("manager/order_errors.json")) if r.get("why") == "stops_unread" and not (live and r.get("released"))]
        except FileNotFoundError:
            return []
    unread = lambda: [x for x in c.told if x[0] == "failed"]   # noqa: E731
    passes(c, 2, 45)
    c.check(not unread(), "a minute and a half: nothing said", c.told)
    passes(c, 27, 60)
    c.check(unread() == [("failed", None, "50,000", "0.008 BTC", None, "unsure")], "said once, which one to look for, while the entry waits", c.told)
    c.check(not rows(), "under half an hour: no row yet", rows())
    passes(c, 10, 60)
    c.check([(r["symbol"], r["exchange"], r["kind"], r.get("silent")) for r in rows()] == [(SYM, "coinw", "book_unclear", True)]
            and rows()[0]["error"].startswith("暫時不開新倉：Blave 讀不到先前掛的停損單。"), "one row, in words", rows())
    passes(c, 60, 60)
    c.check(len(rows(False)) == 1 and len(c.sent(OPEN)) == n and len(c.errors()) == errs and not c.guard.halted(), "still one an hour later, nothing sent, no order error",
            (rows(False), c.errors()[errs:]))
    if ends == "read":
        blind[0] = False
    else:
        c.set_target(0)
    passes(c, 12, 60)
    c.check(not rows() and len(rows(False)) == 1, "it is taken down", rows(False))
    c.check(len(c.sent(OPEN)) == n + (ends == "read"), "  and the entry went out when the list read", c.sent(OPEN)[n:])
    return c.out, c.ws


def out_and_blind(user, ends="read"):
    """Blave is out, its stop still stands and the list cannot be read, no signal waiting: with a position of the user's there they hear
    after two minutes on end which one to look for, once in 6 hours; never that a size was not brought to theirs or that trading goes on.
    ends: 'read', 'polled' = the list reads once first, 'paused' = orders are held, 'holds' = Blave still has its part, 'fixed' = one with a
    quantity of its own stands beside it, 'only-fixed' = nothing but that one, 'other' = the list reads, something else fails, 'dark' = then
    the positions cannot be read either."""
    c = with_stop(f"out-and-blind-{user}-{ends}", user, 8)
    said, sent, real, blind, alert = [], [], fake.answer, [False], c.vw._protect_alert

    def tell(vid, sym, side, reason, change, err=None, **k):
        said.append((reason, k.get("unsure"), k.get("stop"), c.vw._protect_words(vid, sym, side, reason, change, k.get("paused"), k.get("unsure"), k.get("stop"))))
        from lib import events
        emit, events.emit = events.emit, lambda kind, **p: sent.append((kind, {x: y for x, y in p.items() if y is not None})) or True
        try:
            alert(vid, sym, side, reason, change, err, **k)
        finally:
            events.emit = emit
    c.vw._protect_alert = tell
    if ends in ("fixed", "only-fixed"):
        c.order.place_protective_orders(c.env, SYM, "long", tp_price=90000, qty=0.002, _add=True)
    stay(c, ends != "only-fixed")
    if ends != "holds":
        c.set_target(0)
        c.settle(1)
    dark = [False]
    fake.answer = lambda st, method, path, q, acct: ({"code": 500, "msg": "busy"} if method == "GET" and (
        blind[0] and path == "/v1/perpum/TPSL" or dark[0] and path.startswith("/v1/perpum/positions")) else real(st, method, path, q, acct))
    if ends == "only-fixed":
        passes(c, 3, 30)
        c.check([r["closePiece"] for r in fake.stops(c.sx, K1)] == [2] and not said, "Blave's own is off, the other stands", (fake.stops(c.sx, K1), said))
    if ends == "other":
        def fails(*a, **k):
            raise RuntimeError("no contract rules")
        c.order.resize_protective_orders = fails
    blind[0] = ends != "other"
    passes(c, 3, 30)
    if ends == "only-fixed":
        c.check(not said, "a minute and a half: nothing", said)
        passes(c, 3, 30)
    if ends in ("only-fixed", "other"):
        c.check([(s[0], s[1]) for s in said] == [("failed", None)], "not that case: said as before", said)
        return c.out, c.ws
    if ends == "holds":
        c.check(not said, "Blave has its part, a minute and a half: nothing", said)
        passes(c, 3, 30)
        c.check([(s[0], s[1]) for s in said] == [("failed", None)] and sent[0][1]["why"] == "list_unread", "  two minutes: said, and why", (said, sent))
        return c.out, c.ws
    c.check(not said, "a minute and a half: nothing", said)
    if ends in ("read", "polled"):   # read once in between, by a round or by a poll: the two minutes begin anew
        blind[0] = False
        if ends == "read":
            passes(c, 1, 5)
        else:
            c.off += 25
            c.vw.tell_missing_stops()
        blind[0] = True
        passes(c, 3, 30)
        c.check(not said, "  read in between: nothing yet", said)
    if ends == "paused":
        c.guard.trip_halt("t", "test")
        for _ in range(20):
            c.off += 30
            c.vw.tell_missing_stops()
        c.check(not said, "orders held: not said", said)
        c.guard.clear_halt("test")
        passes(c, 3, 30)
        c.check(not said, "  let go: the two minutes begin anew", said)
        passes(c, 3, 30)
        c.check(len(said) == 1, "  and then it is said", said)
        return c.out, c.ws
    if ends == "dark":
        dark[0] = True
        for _ in range(12):
            c.off += 20
            c.vw.tell_missing_stops()
        c.check(not said, "nor the positions: nothing said of a stop", said)
        dark[0] = False
    for _ in range(8):   # no round is needed for it
        c.off += 20
        c.vw.tell_missing_stops()
    want = [("failed", True, {"price": "50,000", "kind": "sl", "stop_qty": "0.008 BTC"})] if user else []
    c.check([s[:3] for s in said] == want, "told which one, once", said)
    if user:
        c.check(sent == [("protect_not_resized", {"venue": "coinw", "symbol": SYM, "side": "long", "reason": "failed", "unsure": True, "stops_follow_book": True,
                                                  "price": "50,000", "stop_qty": "0.008 BTC", "stop_kind": "sl"})], "  as the platform gets it", sent)
        c.check(said[0][3] == "⚠️ CoinW 上 BTCUSDT 多單，Blave 的部位已經平完，但讀不到 50,000 那張停損還在不在。還在的話，觸發時會平到你自己的部位。"
                "請到 CoinW app 看，還在就撤掉。讀到之前，這個標的先不開新倉。", "  in words", said[0][3])
    passes(c, 60, 300)
    c.check([s[:3] for s in said] == want, "  not again within 6 hours", said)
    passes(c, 20, 300)
    c.check([s[:3] for s in said] == want * 2, "  and again after them", said)
    return c.out, c.ws


def restarted(c):
    """The reconciler starts anew: what it only remembered is gone."""
    vw, o = c.vw, c.order
    vw._entry_unread_told, vw._entry_unread_from = None, 0
    for m in (vw._follow_told, vw._unread_checked, vw._missing_checked, vw._stuck_checked, vw._left_checked, o._old_unread, o._old_held, o._begun):
        m.clear()


def blind_restarts(every, waits=False):
    """The list cannot be read and the reconciler starts anew every `every` seconds: still told once in 6 hours of that stop, from two
    minutes on; with an entry waiting, one row after half an hour that stays, and goes once the list reads."""
    c = with_stop(f"blind-restarts-{every}-{waits}", 12, 8)
    tells(c)
    stay(c)
    c.set_target(0)
    c.settle(1)
    real, blind = fake.answer, [True]
    fake.answer = lambda st, method, path, q, acct: ({"code": 500, "msg": "busy"} if blind[0] and (method, path) == ("GET", "/v1/perpum/TPSL")
                                                     else real(st, method, path, q, acct))
    if waits:
        c.set_target(480)

    def rows(live=True):
        try:
            return [r for r in json.load(open("manager/order_errors.json")) if r.get("why") == "stops_unread" and not (live and r.get("released"))]
        except FileNotFoundError:
            return []

    def run(s):
        for _ in range(int(s / 30)):
            c.off += 29
            if c.off // every != (c.off - 30) // every:
                restarted(c)
                c.vw.tell_missing_stops()   # a poll comes before its first round
            pass_(c)   # one second more
            c.vw.tell_missing_stops()
    unread = lambda: [x for x in c.told if x[0] == "failed"]   # noqa: E731
    one = ("failed", None, "50,000", "0.008 BTC", None, "unsure")
    run(90)
    c.check(not unread(), "under two minutes: nothing", c.told)
    run(90)
    c.check(unread() == [one], "then said", c.told)
    run(1500)
    c.check(not rows(), "under half an hour: no row", rows())
    run(1800)
    c.check(unread() == [one] and len(rows(False)) == len(rows()) == waits, "an hour on: once, and one row if an entry waits", (c.told, rows(False)))
    if waits:
        blind[0] = False
        n = len(c.sent(OPEN))
        stay(c, False)
        run(600)
        c.check(not rows() and len(rows(False)) == 1 and len(c.sent(OPEN)) == n + 1, "it reads: taken down, the entry goes out", rows(False))
        return c.out, c.ws
    run(6 * 3600 - 3600)
    c.check(unread() == [one], "  not again within 6 hours", c.told)
    run(900)
    c.check(unread() == [one] * 2, "  and again after them", c.told)
    # another stop within the 6 hours: Blave comes back, places one, is out again
    blind[0] = False
    stay(c, False)
    run(300)
    c.check(stop_sizes(c) == [], "it reads: Blave takes it off", stop_sizes(c))
    c.set_target(480)
    run(60)
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    stay(c)
    c.set_target(0)
    c.settle(1)
    blind[0] = True
    c.check(unread() == [one] * 2, "  nothing more so far", c.told)
    run(300)
    c.check(unread() == [one] * 3, "the new one is told of too", c.told)
    return c.out, c.ws


def exit_then_blind(style="chase"):
    """The list stops being readable between the reconciler's look and the first post of a chase: the chase ends at once, without an order
    error and without a word; read again, the entry goes out as a chase, not as one market order."""
    c = with_stop(f"exit-then-blind-{style}", 12, 8)
    tells(c)
    stay(c)
    c.set_target(0)
    c.settle(1)
    n, errs = len(c.sent(OPEN)), len(c.errors())
    real, blind = fake.answer, [True]
    fake.answer = lambda st, method, path, q, acct: ({"code": 500, "msg": "busy"} if blind[0] and (method, path) == ("GET", "/v1/perpum/TPSL")
                                                     else real(st, method, path, q, acct))
    look = c.ex.entry_hold_until
    c.ex.entry_hold_until = lambda sym: look(sym) if threading.current_thread() is not threading.main_thread() else None
    c.set_target(480, {"type": style, **({"duration_min": 5} if style == "twap" else {})})
    c.round()
    c.check(until(lambda: not c.ex.list_inflight(), 30), "it ends")
    c.ex.entry_hold_until = look
    c.round()
    c.check(len(c.sent(OPEN)) == n and len(c.errors()) == errs and not c.guard.halted() and not [t for t in c.told if t[0] != "failed"]
            and not [x for x in c.notes if "Chase done" in str(x)],
            "nothing sent, no order error, no HALT, nobody told", (c.sent(OPEN)[n:], c.errors()[errs:], c.guard.halted(), c.told, c.notes))
    blind[0] = False
    c.off += 11
    if style == "twap":
        return c.out, c.ws
    c.round()
    c.check(until(lambda: c.sent(OPEN)[n:]) and c.sent(OPEN)[n]["body"]["positionType"] == "PostOnly", "read again: it rests first", c.sent(OPEN)[n:])
    c.settle(3)
    return c.out, c.ws


def exit_then_slices():
    """The second order of one execution leaves while the first one's fill is not in the book: a stop of this book that fired between
    them is not an earlier one's. Also when another execution on the symbol, older, ends in between."""
    c = with_stop("exit-then-slices", 12, 8)
    stay(c)
    c.set_target(0)
    c.settle(1)
    c.vw._executions = lambda sym: runs
    runs = [{"started_ts": "2026-01-01T00:00:00+00:00"}, {"started_ts": "2026-01-01T00:01:00+00:00"}]
    c.check(c.order._old_stops(c.env, SYM, "long") is False, "the first order may go")
    fire(c)
    c.order.stopped_out(c.env, SYM, "long")
    for left in (runs, runs[1:]):
        runs = left
        c.check(c.order._old_stops(c.env, SYM, "long") is False, "  the second too")
    c.check(c.order.fired_qty(SYM, "long", 0) == 0.008 and not any(r.get("past") for n in c.order._names(c.order.FIRED_DIR)
            for r in c.order._load(c.order.FIRED_DIR, n)["rows"]), "what fired after the first left is this book's")
    was = time.time(), set()
    asked = c.order.fired_qty(SYM, "long", 0, by=was)
    c.off += 1
    runs = [{"started_ts": "2026-01-01T00:09:00+00:00"}]
    c.order._old_stops(c.env, SYM, "long")
    c.check(all(r.get("past") for n in c.order._names(c.order.FIRED_DIR) for r in c.order._load(c.order.FIRED_DIR, n)["rows"])
            and c.order.fired_qty(SYM, "long", 0) == 0.0 and c.order._names(c.order.FIRED_DIR), "the next execution's first order: it is an earlier one's")
    c.check(asked == 0.008 == c.order.fired_qty(SYM, "long", 0, by=was), "  what was counted before that still counts there", (asked, c.order.fired_qty(SYM, "long", 0, by=was)))
    return c.out, c.ws


def swap_held():
    """Trading is stopped between a change that was not made and the cancel that would follow: the new one could not be placed, so the
    old one is left there."""
    c = with_stop("swap-held", 5, 5)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    real = fake.answer

    def answer(st, method, path, q, acct):
        if (method, path) == ("POST", "/v1/perpum/updateTpsl"):
            with open(c.guard.RESTART_STOP_PATH, "w") as f:
                f.write('{"reason": "test"}')
        return real(st, method, path, q, acct)
    fake.answer = answer
    n = len(c.sent())
    try:
        c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
        why = None
    except Exception as e:
        why = str(e)
    c.check(why and [m for m in stop_moves(c, n)] == ["~"] and stop_sizes(c) == [5], "refused, and the old one still stands", (why, stop_moves(c, n), stop_sizes(c)))
    return c.out, c.ws


def new_price_fails(how, alone=False):
    """The old one is off and the new one is not taken: at the old price again only when CoinW refused the stop itself. Not when its
    list cannot be read, the user holds every slot, or CoinW refuses all calls: then the new price is still owed. alone: all of the
    position is Blave's, the new one goes first and the old one still stands."""
    c = with_stop(f"new-price-{how}-{alone}", 0 if alone else 5, 5)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    if how == "slots":
        pid = fake.read(c.sx)["accounts"][K1]["legs"][0]["id"]
        for k in range(4):
            fake.manual_stop(c.sx, K1, pid, 1, sl=40000 + k)
    real, on, reads = fake.answer, [True], []

    def answer(st, method, path, q, acct):
        what = (method, path)
        if on[0] and what == ("POST", "/v1/perpum/addTpsl") and (how == "key" or how == "refused" and float(q["stopLossPrice"]) == 51000):
            return {"code": 6000 if how == "key" else 9610, "msg": "refused"}
        if on[0] and reads and what == ("GET", "/v1/perpum/TPSL") and how == "unread":
            reads.append(1)
            if len(reads) > 2:   # the first one shows that the old one is off
                return {"code": 500, "msg": "busy"}
        if what == ("DELETE", "/v1/perpum/order") and not alone and not reads:
            reads.append(1)
            if how == "slots":   # the user takes the one that gets free
                acct["stops"].append({**acct["stops"][-1], "id": acct["stops"][-1]["id"] + 1000, "stopLossPrice": 39000})
        return real(st, method, path, q, acct)
    fake.answer = answer
    mine = lambda: [s[1:3] for s in stands_at(c) if s[1] == 5 or s[2] >= 45000]   # noqa: E731
    got = str(moved(c, sl_price=51000))
    if how == "refused" or alone:
        c.check(mine() == [(5, 50000.0)] and "50000" in got and "NAKED" not in got and not c.order.owed_stops(), "the one at the old price stands, said", (mine(), got))
        passes(c, 2)
        c.check(mine() == [(5, 50000.0)], "  and stays", mine())
        return c.out, c.ws
    c.check(not mine() and "51000" in got and "every round" in got, "none stands, said: the new price is tried again", (mine(), got))
    passes(c, 1)
    c.check(not mine(), "  still not", mine())
    on[0] = False
    if how == "slots":
        by_app(c, fake.stops(c.sx, K1)[0]["id"])
    passes(c, 1)
    c.check(mine() == [(5, 51000.0)] and not c.order.owed_stops(), "it can: at the new price", (mine(), c.order.owed_stops()))
    return c.out, c.ws


def price_not_now(alone=False):
    """The strategy moves its stop to where CoinW does not take one while the last trade is through it (9028): the old one stands, the new
    price is asked for every round, its owner is told once after two minutes, and the size goes on following the book. Taken as soon as it can be."""
    c = with_stop(f"price-not-now-{alone}", 0 if alone else 5, 5)
    tells(c)
    sent, words = [], c.vw._protect_words
    c.vw._protect_words = lambda *a, **k: (sent.append(words(*a, **k)), sent[-1])[1]
    fake.update(c.sx, lambda st: st.update(last=0.999))
    mine = lambda: [s[1:3] for s in stands_at(c)]   # noqa: E731
    asked = lambda: len([r for p in ("/v1/perpum/addTpsl", "/v1/perpum/updateTpsl") for r in fake.sent(c.sx, "POST", p) if float(r["body"]["stopLossPrice"]) == 59980])   # noqa: E731
    got = moved(c, sl_price=59980)
    c.check(got and mine() == [(5, 50000.0)] and not c.order.owed_stops() and not c.told, "not taken: the one at the old price stands", (mine(), got, c.told))
    n = asked()
    passes(c, 3)
    c.check(mine() == [(5, 50000.0)] and asked() == n + 3 and not c.told, "  asked for again every round, nothing said yet", (mine(), asked() - n, c.told))
    passes(c, 8)
    c.check(mine() == [(5, 50000.0)] and [t[:3] for t in c.told] == [("failed", None, "50,000")] and c.whys == ["price"], "  said once, after two minutes: at the old price, tried every round", (mine(), c.told, c.whys))
    c.check(set(sent) == {"⚠️ CoinW 上 BTCUSDT 多單，50,000 那張停損還沒改到新價格，觸發會照舊的價格平倉。Blave 每輪會再試。"}, "    in the words agreed on", set(sent))
    c.set_target(180)
    passes(c, 3)
    c.check(mine() == [(3, 50000.0)] and c.book() == 3, "  the book goes to 3: the stop does as well", (mine(), c.book()))
    c.set_target(360)
    passes(c, 3)
    c.check(mine() == [(6, 50000.0)] and c.book() == 6, "  and to 6", (mine(), c.book()))
    fake.update(c.sx, lambda st: st.update(last=1))
    passes(c, 2)
    n = asked()
    c.check(mine() == [(6, 59980.0)] and not c.order.stuck_stops() and not c.order.owed_stops() and len(c.told) == 1, "it can: at the new price", (mine(), c.told))
    passes(c, 3)
    c.check(asked() == n and mine() == [(6, 59980.0)] and len(c.told) == 1, "  and left alone", (asked() - n, mine(), c.told))
    return c.out, c.ws


def change_refused_key():
    """Every call is refused for the key: that says nothing of the price, it is made once calls go again."""
    c = with_stop("change-refused-key", 5, 5)
    on, n = [True], len(c.sent())
    on_change(c, lambda st, q, answer: {"code": 6000, "msg": "refused"} if on[0] else answer())
    got = str(moved(c, sl_price=51000))
    c.check("unchanged" in got and "50000" in got and stop_moves(c, n) == "~", "the old one stands, said", got)
    on[0] = False
    passes(c, 1)
    c.check([s[1:] for s in stands_at(c)] == [(5, 51000.0, 0.0)] and stop_moves(c, n) == "~~", "then the price is changed", (stands_at(c), stop_moves(c, n)))
    return c.out, c.ws


def stuck_then_alone(fault):
    """One that did not go, the user closes theirs, and now the cancel works while the new one is not taken: owed, not lost."""
    c = with_stop(f"stuck-then-alone-{fault}", 5, 5)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    stay(c)
    moved(c, sl_price=51000)
    fake.manual(c.sx, K1, "long", -5)
    stay(c, False)
    real, on = fake.answer, [True]
    fake.answer = lambda st, m, p, q, a: {"code": 6000, "msg": "refused"} if fault and on[0] and (m, p) == ("POST", "/v1/perpum/addTpsl") else real(st, m, p, q, a)
    passes(c, 2)
    c.check([s[1:] for s in stands_at(c)] == ([] if fault else [(5, 51000.0, 0.0)]), "none while it is not taken" if fault else "at the new price", stands_at(c))
    on[0] = False
    passes(c, 1)
    c.check([s[1:] for s in stands_at(c)] == [(5, 51000.0, 0.0)] and not c.order.owed_stops() and not c.un.load(), "one at the new price", (stands_at(c), c.order.owed_stops()))
    return c.out, c.ws


def stuck_back():
    """Blave adds, the old stop does not follow, and it reduces again to what the stop is for: that is the one wanted, it is not
    cancelled any more and nothing is said."""
    c = with_stop("stuck-back", 5, 5)
    tells(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    stay(c)
    c.set_target(480)
    passes(c, 1)
    c.set_target(300)
    passes(c, 1)
    stay(c, False)
    n = len(c.sent())
    passes(c, 7)
    c.check(stop_moves(c, n) == "" and stop_sizes(c) == [5] and not c.told and not c.order.stuck_stops() and not c.order.owed_stops(), "left as it is",
            (stop_moves(c, n), stop_sizes(c), c.told, c.order.stuck_stops(), c.order.owed_stops()))
    return c.out, c.ws


def stuck_for_good():
    """A strategy's own stop is taken off on purpose and does not go: tried every round, never put back. One asked for meanwhile is
    placed in the round the cancel works."""
    c = Chain("stuck-for-good")
    c.order.open_position(c.env, SYM, "long", 0.005, sl_price=50000)
    stay(c)
    c.order.cancel_protective_orders(c.env, SYM)
    n = len(c.sent())
    passes(c, 2)
    c.check(stop_moves(c, n) == "--", "tried again in every round", stop_moves(c, n))
    moved(c, sl_price=48000, qty=0.005)
    stay(c, False)
    passes(c, 1)
    c.check([s[1:] for s in stands_at(c)] == [(5, 48000.0, 0.0)], "off: the one asked for stands", stands_at(c))
    n = len(c.sent())
    passes(c, 3)
    c.check(stop_moves(c, n) == "" and len(stands_at(c)) == 1 and not c.order.owed_stops(), "  and that is all", (stop_moves(c, n), stands_at(c)))
    return c.out, c.ws


def fired_short(how=""):
    """Blave adds beside the user's, and the old stop triggers before its size followed: no other one is placed, and the user hears
    once how much of Blave's is left without. late: its row comes after they were told there may be none — that is not 'back on'.
    halt: orders held. tp: it was a take-profit, no stop-loss is missing. told: they had heard that it does not follow.
    exits: the strategy is out by the next round: that one sends nothing, as how much the stop closed is not known yet, and asks for another
    at once; that one tells of the 3 without a stop and closes them."""
    c = with_stop(f"fired-short-{how}", 5, 5)
    if how == "tp":
        c.order.cancel_protective_orders(c.env, SYM)
        c.order.place_protective_orders(c.env, SYM, "long", tp_price=70000)
    tells(c)
    stay(c)
    fake.update(c.sx, lambda st: st.update(no_update=True))
    c.set_target(480)
    passes(c, 6 if how == "told" else 1)
    c.check([t[1] for t in c.told] == (["stuck"] if how == "told" else []), "Blave 8, its stop 5", c.told)
    c.told.clear()
    if how == "tp":
        fake.update(c.sx, lambda st: st["marks"].update(BTC=71000.0))
        fake.fire(c.sx, K1)
        fake.update(c.sx, lambda st: st["marks"].update(BTC=60000.0))
    else:
        fire(c)
    listed = late_rows(c) if how == "late" else None
    c.check(c.legs() == {"long": 8}, "it closes 5", c.legs())
    if how == "halt":
        c.guard.trip_halt("t", "test")
        for _ in range(3):
            c.off += 30
            c.round()
            c.vw.tell_missing_stops()
        c.guard.clear_halt("test")
    elif how == "exits":
        c.set_target(0)
        closes, kicks, kick = len(c.sent(CLOSE)), [], c.ex._touch_kick
        c.ex._touch_kick = lambda: (kicks.append(1), kick())
        passes(c, 1)
        c.ex._touch_kick = kick
        c.check(len(c.sent(CLOSE)) == closes and c.legs() == {"long": 8} and c.book() == 8 and kicks and not c.told,
                "the first round sends nothing and asks for another at once", (c.sent(CLOSE)[closes:], c.legs(), c.book(), kicks, c.told))
        passes(c, 1)
        c.check([x["body"]["closeNum"] for x in c.sent(CLOSE)[closes:]] == [3] and c.legs() == {"long": 5} and c.book() == 0 and not c.un.load(),
                "  the second closes the 3 and leaves the user's", (c.sent(CLOSE)[closes:], c.legs(), c.book(), c.un.load()))
    if listed:
        passes(c, 6)
        c.check([t[0] for t in c.told] == ["missing"] and "unsure" in c.told[0], "its row is not listed: there may be none", c.told)
        c.told.clear()
        listed()
    passes(c, 6)
    said = [] if how == "tp" else [("stop_short", "fired", "50,000", "0.005 BTC", None)]
    c.check(c.told == said, "told once of the rest", c.told)
    c.check(not stop_sizes(c) and not c.order.owed_stops(), "  nothing is placed for it", (stop_sizes(c), c.order.owed_stops()))
    c.set_target(0)
    c.settle(3)
    passes(c, 2)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not c.un.load() and len(c.told) == len(said), "the exit closes the 3 and leaves the user's", (c.legs(), c.book(), c.un.load(), c.told))
    return c.out, c.ws


def stuck_unseen():
    """One that is not recognised and one that does not go, on one position: the user is told to take none off, and not to take
    one off before it is known that the first is not there."""
    c, old = two_stops("stuck-unseen", 5)
    tells(c)
    doubt, alert = [], c.vw._protect_alert

    def seen(vid, sym, side, reason, *a, **k):
        if reason == "stop_stuck":
            doubt.append(bool(c.order.stops_in_doubt()))
        return alert(vid, sym, side, reason, *a, **k)
    c.vw._protect_alert = seen
    stay(c)
    passes(c, 5)
    c.set_target(0)
    c.settle(3)
    passes(c, 8)
    c.check([t[0] for t in c.told] == ["resize_unseen", "stop_stuck"] and doubt == [False], "never both at a time", (c.told, doubt))
    return c.out, c.ws


def two_stops(name, user):
    """Blave 5 with a stop, then 8: the new stop (8) stands and is on no list Blave reads, nor does CoinW say which stop a
    close was. The user's come after. (c, the old one's id)"""
    c = Chain(name)
    fake.update(c.sx, lambda st: st.update(no_maker=True))
    c.set_target(300)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    old, inner = fake.stops(c.sx, K1)[0]["id"], fake.answer

    def answer(st, method, path, q, acct):
        got = inner(st, method, path, q, acct)
        if (method, path) == ("GET", "/v1/perpum/TPSL"):
            got = {**got, "data": [r for r in got["data"] if r["id"] == old]}
        return got
    fake.answer = answer
    c.set_target(480)
    pass_(c)
    if user:
        fake.manual(c.sx, K1, "long", user, lev=5)
    c.check(sorted(stop_sizes(c)) == [5, 8] and c.legs() == {"long": user + 8}, f"Blave 8, the user {user}", (stop_sizes(c), c.legs()))
    return c, old


def unlisted_first(c, qty=0.0):
    """The exit asks about the stop CoinW never listed before anything else, and closes nothing until then. The user answers what it closed."""
    parks = [(pid, r["ask"]["qty"]) for pid, r in c.un.load().items() if ".send" in r["client_order_id"]]
    c.check([q for _, q in parks] == ["0.008 BTC"], "asked about the one that is on no list", (parks, c.un.load()))
    for pid, _ in parks:
        c.un.resolve(SYM, qty, park_id=pid)
    c.settle(3)


def late_rows(c, liquidate_by=None):
    """What just closed is not listed yet. Call the answer to list it, as `liquidate_by` if given."""
    rows = fake.read(c.sx)["accounts"][K1]["events"]
    fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[r for r in rows if r.get("liquidateBy") == "manual"]))
    if liquidate_by:
        rows = [{**r, "liquidateBy": liquidate_by} if r.get("liquidateBy") == "stopLoss" else r for r in rows]
    return lambda: fake.update(c.sx, lambda st: st["accounts"][K1].update(events=rows))


def asked_then_fired(first):
    """The user is asked about the old one (5), and before they answer the new one (8) fires. Their answer is about the 5
    alone: the 8 is a question of its own, the user's 7 stay."""
    c, old = two_stops(f"asked-then-fired-{first}", 10)
    change(c, old, triggerStatus=2)
    n = len(c.sent(CLOSE))
    sold = lambda: [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]]   # noqa: E731
    c.set_target(0)
    c.settle(3)
    c.check(not sold(), "nothing goes before they answer", sold())
    unlisted_first(c)
    c.check(sold() == [3] and asks(c)[-1] == ("gone", "sl", "long", "0.005 BTC", "0.005 BTC"), "asked about the 5, the other 3 go", (sold(), asks(c)))
    fire(c)
    late_rows(c, "plan")()
    c.settle(2)
    c.off += 60
    c.settle(2)
    c.order.stopped_out(c.env, SYM, "long")   # whatever looks before they answer
    c.check(c.legs() == {"long": 7} and len(c.un.load()) == 1, "the 8 fires: all that is left is the user's", (c.legs(), c.un.load()))
    c.un.resolve(SYM, first / 1000)
    for _ in range(3):
        c.off += 60
        c.settle(2)
    if first:
        c.check(not c.un.load() and c.book() == 0, "answered 5: that was all of Blave's, nothing more to ask", (c.un.load(), c.book()))
    else:
        c.check(asks(c)[-1] == ("shrunk", "sl", "long", "0.008 BTC", "0.005 BTC") and len(c.un.load()) == 1, "answered 0: asked about the 8", (asks(c), c.un.load()))
        if c.un.load():
            c.un.resolve(SYM, 0.008)
        for _ in range(3):
            c.off += 60
            c.settle(2)
    c.check(sold() == [3] and c.legs() == {"long": 7} and c.book() == 0 and not c.un.load(), "the user's 7 stay, the book flat",
            (sold(), c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def asked_then_fired_0():
    return asked_then_fired(0)


def asked_then_fired_5():
    return asked_then_fired(5)


def fired_listed_late(partly=False):
    """The one Blave cannot read fires, its row is listed only after the exit asked. partly: the user closes 2 themselves too."""
    c, old = two_stops(f"fired-listed-late-{partly}", 10)
    n = len(c.sent(CLOSE))
    change(c, old, triggerStatus=2)
    fire(c)
    change(c, old, triggerStatus=0)   # that one stands on
    if partly:
        fake.manual(c.sx, K1, "long", -2)
    listed = late_rows(c)
    c.set_target(0)
    c.settle(2)
    c.off += 30
    c.check(len(c.sent(CLOSE)) == n and len(c.un.load()) == 1, "asked", (c.sent(CLOSE)[n:], asks(c)))
    listed()
    c.settle(3)
    if partly:
        c.un.resolve(SYM, 0.008) if c.un.load() else None   # what the stop closed of the 10
        c.settle(3)
    c.check(released(c)[:3] == (True, False, True), "a stop fired: that is what is said", released(c))
    left = 8 if partly else 10
    c.check(c.legs() == {"long": left} and c.book() == 0 and not c.un.load() and len(c.sent(CLOSE)) == n, "the user's stay, the book flat",
            (c.legs(), c.book(), c.un.load(), c.sent(CLOSE)[n:]))
    return c.out, c.ws


def fired_listed_late_partly():
    return fired_listed_late(True)


def counted_once(answer_first):
    """The old one is gone (it did not fire), the new one closed 8 and is listed later; the user says 8. 8 closed, not 16:
    what Blave buys afterwards it sells again."""
    c, old = two_stops(f"counted-once-{answer_first}", 10)
    change(c, old, triggerStatus=2)
    fire(c)
    listed = late_rows(c)
    c.set_target(180)
    c.settle(2)
    c.off += 30
    c.check(asks(c)[-1][:4] == ("shrunk", "sl", "long", "0.008 BTC"), "asked about the 8", asks(c))
    if not answer_first:
        listed()
        c.settle(1)
    if c.un.load():
        c.un.resolve(SYM, 0.008)
    listed()
    for _ in range(3):
        c.off += 60
        c.settle(2)
    got = c.order.fired_qty(SYM, "long")
    c.check(got == 0.008 and c.legs() == {"long": 10}, "one stop closed 8", (got, c.legs()))
    c.check(released(c)[:3] == (True, False, True), "  it is said to have fired", released(c))
    n = len(c.sent(CLOSE))
    c.set_target(600)   # the book still has the 8: 2 more
    c.settle(2)
    c.check(c.legs() == {"long": 12}, "  2 more", (c.legs(), c.book()))
    c.set_target(0)
    c.settle(3)
    if c.un.load():   # the old one of 5, on no row: it did not fire
        c.un.resolve(SYM, 0)
    for _ in range(3):
        c.off += 60
        c.settle(2)
    c.check(c.legs() == {"long": 10} and c.book() == 0 and not c.un.load(), "  and out: the 2 are sold, the user's 10 stay",
            (c.legs(), c.book(), c.un.load(), c.sent(CLOSE)[n:]))
    return c.out, c.ws


def counted_once_answered():
    return counted_once(True)


def counted_once_listed():
    return counted_once(False)


def left_lost_close(judged=False):
    """A reduce of Blave's whose answer is lost is parked as that, not asked about as a stop too. judged: … and CoinW's lists say that
    it went through: it is Blave's own close from then on, and the exit sells all the rest."""
    c = unjudged(seen_unread(f"left-lost-close-{judged}", 8)[0], judged)
    fake.fault(c.sx, "DELETE", CLOSE, "lost")
    c.set_target(300)
    c.settle(2)
    c.off += 300
    _, unknown = c.order.stopped_out(c.env, SYM, "long")
    parks = [r["client_order_id"].split(".")[0] for r in c.un.load().values()]
    if judged:
        c.check(c.legs() == {"long": 10} and not parks and not unknown and c.book() == 5 == c.vw.book_stop_qty(SYM, "long") * 1000, "known: nothing is asked, 5 are left", (parks, unknown, c.book()))
        c.set_target(0)
        quiet(c, 120)
        c.check(c.legs() == {"long": 5} and c.book() == 0, "  and the exit sells the 5", (c.legs(), c.book()))
        return c.out, c.ws
    c.check(c.legs() == {"long": 10} and parks == ["cwclose"] and not [s for s in unknown if s["apart"]], "one question, not two", (c.legs(), parks, unknown))
    return c.out, c.ws


def left_after_exit():
    """What closes on the user's own part between Blave's exit and its next entry is not asked about."""
    c, _ = seen_unread("left-after-exit", 8)
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and c.book() == 0, "Blave is out", (c.legs(), c.book()))
    fake.manual(c.sx, K1, "long", -2)
    for _ in range(4):
        c.off += 30
        pass_(c)
    c.set_target(180)
    c.settle(2)
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 3} and c.book() == 0 and not c.un.load(), "in and out again, nothing asked", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


def left_whole():
    """An ordinary stop over all of Blave's part is gone, on no list, while the signal still stands: the exit much later asks."""
    c = with_stop("left-whole", 5, 8)
    fire(c)
    fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))
    for _ in range(4):
        pass_(c)
        c.off += 120
        c.vw.tell_missing_stops()
    n = len(c.sent(CLOSE))
    c.set_target(0)
    c.settle(3)
    c.check(c.legs() == {"long": 5} and len(c.sent(CLOSE)) == n and len(c.un.load()) == 1, "parked, the user's 5 stay",
            (c.legs(), c.sent(CLOSE)[n:], c.un.load()))
    return c.out, c.ws


def gone_quiet():
    c = taken_off("gone-quiet", refuse=False)
    c.set_target(300)
    for _ in range(3):
        pass_(c)
    c.off += 200
    c.vw.tell_missing_stops()
    c.check(stop_sizes(c) == [5] and not c.told, "put back at once: nothing said", (stop_sizes(c), c.told))
    c.refuse = True
    fake.manual(c.sx, K1, "long", 3, lev=5)
    c.set_target(0)
    for _ in range(3):
        pass_(c)
    c.off += 200
    c.vw.tell_missing_stops()
    c.check(c.legs() == {"long": 3} and c.book() == 0 and not c.told, "Blave's all closed, the user's 3 left: nothing said",
            (c.legs(), c.book(), c.told))
    return c.out, c.ws


def gone_unwritten(paused):
    """A close takes the stop off, it cannot be put back, nor written down to be tried again: told there and then, orders held or not."""
    c = taken_off(f"gone-unwritten{'-paused' * paused}")
    inner, save, closes = fake.answer, c.order._save, []

    def answer(st, method, path, q, acct):
        if (method, path) == ("DELETE", CLOSE):
            closes.append(1)
        return inner(st, method, path, q, acct)

    def full(folder, pid, doc):
        if closes and folder == c.order.TPSL_DIR:
            raise OSError("disk full")
        return save(folder, pid, doc)
    fake.answer, c.order._save = answer, full
    if paused:
        c.guard.trip_halt("t", "test")
        c.guard.grant_halt_closes("test")   # the user's own close (manager/close_symbol.py)
    c.order.close_position_partial(c.env, SYM, "long", 0.006)
    c.check(c.legs() == {"long": 4} and not stop_sizes(c) and c.told == [("missing", *(["paused"] if paused else []), "unsure")],
            "told that there may be none" + ", and that it is placed after Start Trading" * paused, (c.legs(), stop_sizes(c), c.told))
    return c.out, c.ws


def gone_paused():
    c = taken_off("gone-paused")
    inner = fake.answer
    closes = []

    def six_then_no(st, method, path, q, acct):
        if (method, path) == ("DELETE", CLOSE):
            closes.append(1)
            if len(closes) > 1:
                return {"code": 9999, "msg": "refused"}
            q = {**q, "closeNum": 6}
        return inner(st, method, path, q, acct)
    fake.answer = six_then_no
    from manager import flatten as fl
    import os
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    got = fl.flatten()
    c.check(got is not True and c.legs() == {"long": 4} and c.guard.halted() and c.told == [("missing", "paused")],
            "a close-all that left 4 without their stop: told when it ends, as paused", (got, c.legs(), c.told, closes))
    c.off += 200
    c.vw.tell_missing_stops()
    c.check(len(c.told) == 1, "  once", c.told)
    fake.answer = inner
    c.guard.clear_halt("test")
    c.refuse = False
    c.set_target(240)
    pass_(c)
    c.check(stop_sizes(c) == [4] and c.told[1:] == [("restored",)], "started again: put back, said", (stop_sizes(c), c.told))
    del c.told[:]
    c.refuse = True
    fake.update(c.sx, lambda st: st.update(no_update=True))   # nor is it made smaller where it stands
    c.set_target(180)
    pass_(c)
    c.guard.trip_halt("t", "test")
    pass_(c)
    c.off += 90
    c.vw.tell_missing_stops()
    c.check(not c.told, "paused after the close: not before 2 minutes", c.told)
    c.off += 40
    c.rec._venue_bound = lambda: True
    c.rec._tell_missing_stops()
    c.check(c.told == [("missing", "paused")], "  then the reconciler's poll tells it", c.told)
    loop = open("manager/reconciler.py", encoding="utf-8").read().split("        GATED_MARKER_PATH.touch()\n", 1)[1]
    c.check(0 < loop.find("        _tell_missing_stops()\n") < loop.find("if RESTART_STOP_PATH.exists()"),
            "  every poll asks, before the restart stop is looked at")
    say = lambda **k: c.vw._protect_words("coinw", SYM, "long", "missing", None, **k)   # noqa: E731
    c.check(say() == "🚨 CoinW 上 BTCUSDT 多單目前沒有停損。停損單已經不在交易所上，Blave 還沒補掛成功。Blave 會繼續補，補上會通知你。"
            "要馬上處理，到 CoinW 平倉。"
            and "下單暫停中，按「啟動下單」之後 Blave 才會補掛。" in say(paused=True) and "會繼續補" not in say(paused=True)
            and say(unsure=True)
            == "🚨 CoinW 上 BTCUSDT 多單可能沒有停損。Blave 讀不到停損單。先到 CoinW app 看有沒有，別自己掛。"
            "沒有就跟 agent 說「app 上沒有 BTCUSDT 多單的停損」，Blave 就會補掛。要馬上處理，到 CoinW 平倉。"
            and say(unsure=True, paused=True) == say(unsure=True).replace("，Blave 就會補掛。", "。下單暫停中，按「啟動下單」之後 Blave 才會補掛。") != say(unsure=True)
            and c.vw._protect_words("coinw", SYM, "short", "resize_unseen", None)
            == "⚠️ CoinW 上 BTCUSDT 空單更改停損停利時，Blave 讀不到新掛的那張。舊的還在，現在可能有兩張。"
            "Blave 會繼續查，先別自己撤。",
            "the machine's own line", (say(), say(paused=True), say(unsure=True), say(unsure=True, paused=True)))
    stop = {"price": "62,000", "stop_qty": "0.5 BTC", "qty": "0.8 BTC", "kind": "sl"}
    left = lambda change, unsure=None, **k: c.vw._protect_words("coinw", SYM, "long", "left_to_user", change, unsure=unsure, stop={**stop, **k})   # noqa: E731
    got = [left("up"), left("up", True), left("down", qty="0.3 BTC"), left("down_all", True, qty="0.3 BTC", price="62,000/70,000", kind="both"),
           left("closed", kind="tp"), left("closed", True), left("up", True, stop_qty="0.8 BTC")]
    c.check(got == [
        "⚠️ CoinW 上 BTCUSDT 多單變大了，停損沒跟上。62,000 那張停損還是 0.5 BTC，Blave 的部位是 0.8 BTC，多出來的沒有停損。"
        "Blave 不會改這張，請到 CoinW app 把數量改成 0.8 BTC。",
        "⚠️ CoinW 上 BTCUSDT 多單變大了，停損沒跟上。62,000 那張停損掛的時候是 0.5 BTC，Blave 的部位是 0.8 BTC，多出來的沒有停損。"
        "Blave 不會改這張，請到 CoinW app 把數量改成 0.8 BTC。改過了就不用理。",
        "⚠️ CoinW 上 BTCUSDT 多單變小了，停損沒跟上。62,000 那張停損還是 0.5 BTC，Blave 的部位只剩 0.3 BTC，觸發時可能平到你自己的部位。"
        "Blave 不會改這張，請到 CoinW app 把數量改成 0.3 BTC。",
        "⚠️ CoinW 上 BTCUSDT 多單變小了，停損停利沒跟上。62,000／70,000 那張停損停利掛的時候是 0.5 BTC，部位只剩 0.3 BTC。"
        "CoinW 可能會撤掉比部位大的單，撤掉就沒有停損停利。請到 CoinW app 把數量改成 0.3 BTC，不見了就重掛一張。改過了就不用理。",
        "🚨 CoinW 上 BTCUSDT 多單，Blave 的部位已經平完，停利還在。62,000 那張停利是 0.5 BTC，觸發時會平到你自己的部位。"
        "Blave 不會撤這張，請到 CoinW app 撤掉。",
        "🚨 CoinW 上 BTCUSDT 多單，Blave 的部位已經平完，停損可能還在。62,000 那張停損掛的時候是 0.5 BTC，觸發時會平到你自己的部位。"
        "Blave 不會撤這張，請到 CoinW app 撤掉。撤過了就不用理。",
        "⚠️ CoinW 上 BTCUSDT 多單，Blave 的部位變回 0.8 BTC 了。62,000 那張停損的數量，你改過的話請到 CoinW app 改回 0.8 BTC。沒改過就不用理。"], "  … of a stop left to the user", got)
    typed = [left("up", contracts=1800), left("down", True, qty="0.3 BTC", contracts=300), left("down_all", qty="0.3 BTC", contracts=300), left("up", True, stop_qty="0.8 BTC", contracts=800),
             c.vw._protect_words("coinw", SYM, "long", "stop_short", "fired", stop={**stop, "contracts": 800})]
    c.check([w in t and t.count("張）") == 1 for t, w in zip(typed, ("改成 0.8 BTC（1,800 張）。", "改成 0.3 BTC（300 張）。改過了", "改成 0.3 BTC（300 張），不見了", "改回 0.8 BTC（800 張）。", "或把這 0.8 BTC（800 張）平掉。"))] == [True] * 5,
            "what the user has to type is in contracts as well, the rest is not", typed)
    says = lambda reason, change=None, gave_up=None, unsure=None, paused=None, why=None, **k: c.vw._protect_words(   # noqa: E731
        "coinw", SYM, "long", reason, change, paused, unsure, {"price": "50,000", "stop_qty": "0.008 BTC", "qty": "0.003 BTC", "contracts": 3, "kind": "sl", **k} if k.pop("stop", 1) else None, why, gave_up)
    grown = {"stop_qty": "0.005 BTC", "qty": "0.008 BTC", "contracts": 8}
    at, other = "🚨 CoinW 上 BTCUSDT 多單", "Blave 分不出是誰掛的，不會改。不是你掛的"
    set_it = "要馬上處理，到 CoinW app 把那張改成 {}，別撤掉、也別另外掛。".format
    old_price = "⚠️ CoinW 上 BTCUSDT 多單，50,000 那張停損還沒改到新價格，觸發會照舊的價格平倉。Blave 每輪會再試。"
    unsaid = "⚠️ CoinW 上 BTCUSDT 多單的停損停利可能還沒改好。到 CoinW app 看價格和數量，不對就跟 agent 說。"
    three = at + "，Blave 連續掛了 3 次停損，都查不到有沒有掛上，先不再掛。可能沒掛上，也可能有好幾張。到 CoinW app 看有幾張停損，跟 agent 說，先別自己撤或掛。要馬上處理，到 CoinW 平倉。"
    for got, want in [
            (says("stop_short", "stuck", **grown), at + "變大了，停損沒跟上。50,000 那張舊的只有 0.005 BTC，Blave 的部位是 0.008 BTC，多出來的沒有停損。Blave 每輪會再試。" + set_it("0.008 BTC（8 張）")),
            (says("stop_short", "stuck", paused=True, **grown), at + "變大了，停損沒跟上。50,000 那張舊的只有 0.005 BTC，Blave 的部位是 0.008 BTC，多出來的沒有停損。下單暫停中，按「啟動下單」之後 Blave 才會再試。" + set_it("0.008 BTC（8 張）")),
            (says("failed", why="price"), old_price), (says("stop_stuck", "price"), old_price),
            (says("failed", why="unread"), "⚠️ CoinW 上 BTCUSDT 多單變小了，但 Blave 讀不到停損單。50,000 那張掛的時候是 0.008 BTC，Blave 的部位只剩 0.003 BTC，觸發時可能平到你自己的部位。Blave 每輪會再試。" + set_it("0.003 BTC（3 張）")),
            (says("stops_alike", count=2), at + "，50,000 有 2 張一樣的停損，每張 0.008 BTC。Blave 認不出多的是誰掛的，先都留著。都觸發時，可能平到你自己的部位。不是你掛的，就到 CoinW app 撤到剩一張。"),
            *[(says("failed", why=w), unsaid) for w in ("list_unread", "refused", "slots", "tp_short")], (says("failed", stop=None), unsaid),
            (says("left_to_user", "closed", maybe_yours=True), at + "，Blave 的部位已經平完。50,000 那張停損還在（0.008 BTC），觸發時會平到你自己的部位。Blave 分不出是誰掛的，不會撤。不是你掛的，就到 CoinW app 撤掉。"),
            (says("left_to_user", "closed", maybe_yours=True, count=2), at + "，Blave 的部位已經平完。50,000 有 2 張停損還在（每張 0.008 BTC），觸發時會平到你自己的部位。Blave 分不出是誰掛的，不會撤。不是你掛的，就到 CoinW app 撤掉。"),
            (says("left_to_user", "down", maybe_yours=True), at + "變小了。50,000 那張停損還是 0.008 BTC，Blave 的部位只剩 0.003 BTC，觸發時可能平到你自己的部位。" + other + "，就到 CoinW app 把數量改成 0.003 BTC（3 張）。"),
            (says("left_to_user", "down", maybe_yours=True, count=2), at + "變小了。50,000 有 2 張停損，每張還是 0.008 BTC，Blave 的部位只剩 0.003 BTC，觸發時可能平到你自己的部位。" + other + "那張，到 CoinW app 把數量改成 0.003 BTC（3 張）。"),
            (says("left_to_user", "up", maybe_yours=True, **grown), at + "變大了。50,000 那張停損還是 0.005 BTC，Blave 的部位是 0.008 BTC，多出來的沒有停損。" + other + "，就到 CoinW app 把數量改成 0.008 BTC（8 張）。"),
            (says("missing", unsure=True, gave_up="sl", stop=None), three), (says("resize_unseen", gave_up="sl", stop=None), three),
            (says("failed", gave_up="tp", stop=None), three.replace("停損", "停利")),
            (says("no_stop_by_user", "cancelled"), at + "的停損被撤掉了，Blave 的部位現在沒有停損。Blave 不會補掛，要補跟 agent 說。"),
            (says("no_stop_by_user", "resized", **grown), at + "，50,000 那張停損被改成 0.005 BTC，Blave 的部位是 0.008 BTC，多出來的沒有停損。Blave 不會補掛，要補跟 agent 說。"),
            (says("price_put_back", user_price="52,000"), "⚠️ CoinW 上 BTCUSDT 多單的停損在 app 被改成 52,000，Blave 已改回策略的 50,000。要換價格，跟 agent 說。"),
            (says("price_put_back"), "⚠️ CoinW 上 BTCUSDT 多單的停損在 app 被改過，Blave 已改回策略的價格。要換價格，跟 agent 說。")]:
        c.check(got == want, "the approved words", (got, want))
    from lib import events
    sent, emit = [], events.emit
    events.emit = lambda kind, **p: sent.append((p["qty"], p.get("contracts"))) or True
    c.real_alert("coinw", SYM, "long", "left_to_user", "up", stop={**stop, "contracts": 800})
    c.real_alert("coinw", SYM, "long", "left_to_user", "closed", stop={**stop, "qty": "0 BTC", "contracts": 0})
    c.real_alert("coinw", SYM, "long", "took_yours", None, stop=stop)
    events.emit = emit
    c.check(sent == [("0.8 BTC", 800), ("0 BTC", None), ("0.8 BTC", None)], "  and the event says how many", sent)
    return c.out, c.ws


def fired_unread():
    c = with_stop("fired-unread", 10)
    fire(c)
    real, down = fake.answer, [True]

    def answer(st, method, path, q, acct):
        if down[0] and (method, path) == ("GET", "/v1/perpum/TPSL"):
            return {"code": 500, "msg": "busy"}
        return real(st, method, path, q, acct)
    fake.answer = answer
    n, errs = len(c.sent()), len(c.errors())
    c.set_target(0)
    c.settle(3)
    c.check(len(c.sent()) == n and c.legs() == {"long": 10} and c.book() == 10 and len(c.errors()) > errs and not c.guard.halted(),
            "nothing closed that may be the user's; the exit is in the order errors", (c.sent()[n:], c.legs(), c.book(), c.errors()[errs:]))
    from manager import flatten as fl
    import os
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    got = fl.flatten()
    c.check(got is not True and len(c.sent()) == n and c.legs() == {"long": 10}, "close all: not closed, not said to be done",
            (got, c.sent()[n:], c.legs()))
    c.guard.clear_halt("test")
    down[0] = False
    c.settle(3)
    c.check(c.legs() == {"long": 10} and c.book() == 0, "readable again: the exit is over", (c.legs(), c.book()))
    return c.out, c.ws


def fired_part():
    """Close all: Blave 12, of which 10 were under a stop nobody knows the end of."""
    c = with_stop("fired-part", 10)
    fire(c)
    c.set_target(720)
    c.settle()
    fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[e for e in st["accounts"][K1]["events"] if e["liquidateBy"] == "manual"]))
    from manager import flatten as fl
    import os
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    before = c.legs()
    got = fl.flatten()
    rows = list(c.un.load().values())
    c.check(before == {"long": 12} and c.legs() == {"long": 10} and got is not True and len(rows) == 1
            and rows[0]["client_order_id"].startswith("cwstop."), "the 2 are closed, the 10 wait for the user's answer",
            (before, c.legs(), got, rows))
    c.check([(e.get("close_all"), e.get("qty"), e.get("held")) for e in unconfirmed(c)][-1] == (True, "0.01 BTC", "0.01 BTC"), "  its row says how much waits", unconfirmed(c))
    c.un.resolve(SYM, 0.010)
    c.check(released(c) == (True, False, True, None) and unconfirmed(c)[-1].get("paused") is True,
            "  still paused, the user says all 10 fired: his own are not said to be Blave's", (released(c), unconfirmed(c)))
    c.guard.clear_halt("test")
    c.set_target(0)
    c.settle(8)   # after a close-all the account is read again before the book goes (settle_hand_closes)
    c.check(c.legs() == {"long": 10} and c.book() == 0, "  they had fired: the user's 10 stay, the book flat", (c.legs(), c.book()))
    return c.out, c.ws


def fired_known():
    """Nobody knows at the exit; CoinW lists it later. Once with the user's own beside it, once Blave alone."""
    for user in (10, 0):
        c = with_stop(f"fired-known-{user}", user, 5) if user else c2(c)
        before = stop_rows() if not user else set()
        fire(c)
        rows = fake.read(c.sx)["accounts"][K1]["events"]
        fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))
        c.set_target(0)
        c.settle(2)
        c.off += 30
        fake.update(c.sx, lambda st, rows=rows: st["accounts"][K1].update(events=rows))
        c.settle(3)
        if user:
            c.check(released(c) == (True, False, True, None) and c.legs() == {"long": 10} and c.book() == 0,
                    "listed later: said to have fired, the user's kept", (released(c), c.legs(), c.book()))
        else:
            c.check(c.legs() == {} and c.book() == 0 and not c.un.load(), "Blave alone on that side: the book flat, nothing left parked",
                    (c.legs(), c.book(), c.un.load()))
            c.check(stop_rows() == before, "  and no line about it: the account shows nothing left to close", stop_rows() - before)
    return c.out, c.ws


def c2(c):
    """The same machine again, the user's own closed: Blave 5 with a stop."""
    fake.manual(c.sx, K1, "long", -10)
    c.off += 60
    c.set_target(300)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    return c


def fired_open():
    """Close all, paused: the user says only part of the stop's 10 went. What is left is Blave's."""
    c = with_stop("fired-open", 0)
    fake.update(c.sx, lambda st: st["accounts"][K1]["stops"][-1].update(triggerStatus=2))
    fake.manual(c.sx, K1, "long", -6)
    from manager import flatten as fl
    import os
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    fl.flatten()
    n = len(c.un.load())
    c.un.resolve(SYM, 0.006, 50000.0)
    c.check(n == 1 and c.legs() == {"long": 4} and released(c) == (True, False, True, True),
            "still paused, 4 of Blave's left: said to have fired and to be open", (n, c.legs(), released(c)))
    return c.out, c.ws


def fired_whole():
    """Close all, paused: the stop of unknown end was over all of Blave's 10, beside the user's 10."""
    c = with_stop("fired-whole", 10)
    fire(c)
    fake.update(c.sx, lambda st: st["accounts"][K1].update(events=[]))
    from manager import flatten as fl
    import os
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    fl.flatten()
    c.un.resolve(SYM, 0.010, 50000.0)
    c.check(c.legs() == {"long": 10} and released(c) == (True, False, True, None),
            "still paused, the user says it fired: what is left is his, not said to be open", (c.legs(), released(c)))
    return c.out, c.ws


def flatten():
    c = Chain("flatten", layout=0)
    c.set_target(300)
    c.settle()
    fake.update(c.sx, lambda st: st["accounts"][K1].update(layout=1))   # the user switches to the split layout
    fake.manual(c.sx, K1, "long", 40, copy=True, lev=5)
    fake.manual(c.sx, K1, "long", 9, source_new=True, lev=5)
    fake.manual(c.sx, K1, "short", 6, source_new=True, lev=5)
    n = len(c.sent(OPEN))
    c.set_target(600)
    c.settle(2)
    c.check(len(c.sent(OPEN)) == n and any("分倉" in str(e) for e in c.errors()), "split layout: no entry", c.errors())
    c.set_target(300)
    from manager import flatten as fl
    import os
    os.chdir(c.ws)
    fl._inflight_wait_s = lambda: 0
    c.settle_at(1)
    t0 = time.time()
    got = fl.flatten()
    c.check(c.legs() == {"long": 49, "short": 6} and c.book() == 0,
            "close all: Blave's 5 in all over three rows, the user's and the copy-trade ones kept", (got, c.legs(), c.book()))
    c.check(got is True and c.guard.halted(), "it reports done, HALT stays", got)
    c.check(time.time() - t0 > 55, "it waited the settlement out", time.time() - t0)
    n = len(c.sent())
    c.settle(2)
    c.check(len(c.sent()) == n, "nothing after it", c.sent()[n:])

    def again():
        """The user presses it again: another process, so without the last one's lock."""
        fl._LOCK.close()
        return fl.flatten()
    # the answer of its close is lost
    c.guard.clear_halt("test")
    fake.update(c.sx, lambda st: st["accounts"][K1].update(layout=0))
    c.settle_at(4 * 3600)
    c.set_target(300)
    c.settle()
    have = c.legs()["long"]
    fake.fault(c.sx, "DELETE", CLOSE, "lost")
    got = again()
    rows = list(c.un.load().values())
    c.check(got is not True and len(rows) == 1 and rows[0]["client_order_id"].startswith("cwclose.") and c.legs()["long"] < have,
            "a close-all whose answer is lost: parked under its own id, not reported done", (got, rows))
    left = c.legs()["long"]
    again()
    c.check(c.legs()["long"] == left, "pressed again: the user's part is not touched", (left, c.legs()))
    return c.out, c.ws


def close_one():
    c = Chain("close-one")
    fake.manual(c.sx, K1, "long", 4, lev=5)
    c.set_target(300)
    c.settle()
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    from manager import close_symbol as cs
    import flatten  # noqa: F401  (close_symbol imports it so: chdirs to the repo root)
    import os
    os.chdir(c.ws)
    with open("manager/portfolio_config.json", "w") as f:
        json.dump({"amounts": {}, "exchanges": {}}, f)   # the strategy is off the list: the tool refuses otherwise
    c.guard.trip_halt("t", "test")
    after = []
    c.vw.tell_missing_stops = lambda **k: after.append((k, c.legs()))
    try:
        got = cs.close_symbol("coinw", SYM, "long", "COINW_API_KEY", "COINW_SECRET_KEY", share="all")
    except Exception as e:
        got = e
    c.check(got == cs.OK and c.legs() == {} and not fake.stops(c.sx, K1) and c.book() == 0,
            "the whole position is closed under HALT, its stop with it, the book flat", (got, c.legs(), c.book()))
    c.check(after == [({"close_done": True}, {})], "  stops it took off are asked about when it is over", after)
    return c.out, c.ws


def close_one_beside_rest():
    """manager/close_symbol --share blave, the user's closing order of 5 resting on the 12: CoinW refuses, and they are told to cancel it."""
    c = with_stop("close-one-beside-rest", 2, 10)
    fake.update(c.sx, lambda st: st["accounts"][K1]["orders"].append({
        "id": 4243, "instrument": "BTC", "direction": "long", "totalPiece": 5, "tradePiece": 0, "avgPrice": "0", "leverage": 5, "positionModel": 1,
        "status": "close", "source": "web", "liquidateBy": "manual", "createdDate": int(time.time() * 1000), "thirdOrderId": "", "posType": "plan",
        "orderPrice": 70000.0, "orderStatus": "unFinish", "originalType": "plan"}))
    from manager import close_symbol as cs
    import contextlib, flatten, io, os  # noqa: E401,F401  (close_symbol imports flatten so: chdirs to the repo root)
    os.chdir(c.ws)
    with open("manager/portfolio_config.json", "w") as f:
        json.dump({"amounts": {}, "exchanges": {}, "self_ledger": True}, f)   # the strategy is off the list
    c.guard.trip_halt("t", "test")
    out, was = io.StringIO(), [s[1:] for s in stands_at(c)]
    with contextlib.redirect_stdout(out):
        got = cs.close_symbol("coinw", SYM, "long", "COINW_API_KEY", "COINW_SECRET_KEY", share="blave")
    c.check(got == cs.FAILED and c.legs() == {"long": 12} and c.book() == 10 and not c.un.load() and len(c.sent(CLOSE)) == 1, "nothing closed, the book as it was", (got, c.legs(), c.book(), out.getvalue()[-900:]))
    c.check("SAY zh: 你的平倉委託占住了數量，Blave 的 0.01 沒有平。先到交易所撤掉那些委託，再跟我說一次。\n" in out.getvalue(), "  told whose order it is", out.getvalue()[-900:])
    c.check([o["id"] for o in resting(c)] == [4243] and [s[1:] for s in stands_at(c)] == was, "  theirs is not touched, Blave's stop is on again", (resting(c), stands_at(c), was))
    return c.out, c.ws


def takeover():
    c = Chain("takeover", model=0)
    c.set_target(300)
    c.settle()
    pid = fake.read(c.sx)["accounts"][K1]["legs"][0]["id"]
    whole, part = (fake.manual_stop(c.sx, K1, pid, 5, sl=45000, whole=w) for w in (True, False))
    import shutil
    for d in (c.order.TPSL_DIR, c.order.CLOSES_DIR, c.order.SENT_DIR):
        shutil.rmtree(d, ignore_errors=True)   # the machine's own lib wrote none of these
    book = json.dumps(c.pf.ledger_book("coinw"), sort_keys=True, default=str)
    n = len(c.sent())
    c.acct.VERIFIED_MODES = frozenset({"cross"})   # …and its margin mode is not one that was verified
    c.settle()
    c.off += 60
    c.settle()
    c.vw.resize_protection()
    c.check(len(c.sent()) == n and json.dumps(c.pf.ledger_book("coinw"), sort_keys=True, default=str) == book
            and not c.guard.halted(), "nothing sent, the book as it was", c.sent()[n:])
    c.set_target(600)
    c.settle()
    c.check(len(c.sent()) == n and any("逐倉" in str(e) for e in c.errors()), "no entry in it, and the reason is said",
            (c.sent()[n:], c.errors()))
    c.set_target(180)
    c.settle()
    c.check(c.legs() == {"long": 3} and c.book() == 3, "a reduce goes", (c.legs(), c.book()))
    c.check({s["id"] for s in fake.stops(c.sx, K1)} == {whole, part}, "the stops found there are the user's", fake.stops(c.sx, K1))
    c.set_target(0)
    c.settle()
    c.check(c.legs() == {} and c.book() == 0, "and the exit", (c.legs(), c.book()))
    return c.out, c.ws


def follow_stop(name, user=5):
    """Blave 8 beside the user's, its stop still the 6 it was placed for: that fires."""
    c = with_stop(name, user, 6)
    quiet(c, 130)
    c.set_target(480)
    c.round()
    c.wait()
    c.check(stop_sizes(c) == [6] and c.legs() == {"long": user + 8}, "2 more bought, the stop is still 6", (stop_sizes(c), c.legs()))
    fire(c)
    return c


def exits(c, sold, left, told, seconds=300):
    """The strategy is out: what its exit sells in all, what is left on the account, what the user was told is off the book."""
    n = len(c.sent(CLOSE))
    c.set_target(0)
    quiet(c, seconds)
    got = [s["body"]["closeNum"] for s in c.sent(CLOSE)[n:]]
    c.check(sum(got) == sold and c.legs() == left and c.book() == 0 and not c.un.load(), f"the exit sells {sold}", (got, c.legs(), c.book(), c.un.load()))
    c.check(took_off(c) == [("long", q) for q in told], "  told what is off the book, no more", took_off(c))
    return c.out, c.ws


def follow_fired(seconds):
    """What a stop closed comes off the book once: the round that follows the account leaves it to the exit."""
    c = follow_stop(f"follow-fired-{seconds}")
    quiet(c, seconds)
    return exits(c, 2, {"long": 5}, [])


def follow_hand():
    """No stop has to do with it: the user closes 3 by hand, and the round that follows the account takes them off."""
    c = Chain("follow-hand")
    fake.manual(c.sx, K1, "long", 5, lev=5)
    c.set_target(480)
    c.settle()
    quiet(c, 130)
    fake.manual(c.sx, K1, "long", -3)
    quiet(c, 200)
    c.check(c.book() == 5 and c.legs() == {"long": 10}, "off the book, not bought back", (c.book(), c.legs()))
    return exits(c, 5, {"long": 5}, [0.003])


def follow_both(seconds):
    """The stop closes 6 and the user 1: each comes off once, by its own rule, also when the exit is due at once."""
    c = follow_stop(f"follow-both-{seconds}")
    quiet(c, 60)
    fake.manual(c.sx, K1, "long", -1)
    quiet(c, seconds)
    return exits(c, 1, {"long": 5}, [0.001])


def follow_answered():
    """A stop is gone and the user has closed 2: asked, they say it closed nothing. The 2 were theirs, and stay so."""
    c = with_stop("follow-answered", 5, 8)
    quiet(c, 130)
    fake.update(c.sx, lambda st: st["accounts"][K1]["stops"][-1].update(triggerStatus=2))
    fake.manual(c.sx, K1, "long", -2)
    c.set_target(300)
    c.settle(3)
    c.check(len(c.un.load()) == 1 and c.legs() == {"long": 11}, "asked, nothing sold", (c.un.load(), c.legs()))
    c.off += 600
    c.un.resolve(SYM, 0)
    quiet(c, 300)
    c.check(c.legs() == {"long": 8} and c.book() == 5 and not took_off(c), "3 sold, nothing taken off the book", (c.legs(), c.book(), took_off(c)))
    return exits(c, 5, {"long": 3}, [])


def follow_doubt():
    """Blave 8 and the user 10. A stop of 6 is gone, whether it fired is not known, and the user closes 7 by hand: whose they were is not
    said by the account. Nothing leaves the book until they are asked; they say it closed nothing, and all 8 are Blave's still."""
    c = with_stop("follow-doubt", 10, 6)
    c.order.JUDGE_NOT_FILLED = False   # not settled by CoinW's own list
    c.set_target(480)
    c.round()
    c.wait()
    quiet(c, 130)
    fake.update(c.sx, lambda st: st["accounts"][K1]["stops"][-1].update(triggerStatus=2))
    fake.manual(c.sx, K1, "long", -7)
    quiet(c, 400)
    c.check(c.legs() == {"long": 11} and c.book() == 8 and not took_off(c), "nothing leaves the book while that is not known", (c.legs(), c.book(), took_off(c)))
    c.set_target(0)
    c.settle(3)
    c.check(len(c.un.load()) == 1, "the exit asks", c.un.load())
    c.off += 600
    for i in list(c.un.load()):
        c.un.resolve(SYM, 0, park_id=i)
    quiet(c, 300)
    c.check(c.legs() == {"long": 3} and c.book() == 0 and not c.un.load() and not took_off(c), "all 8 are sold, the user's 3 stay", (c.legs(), c.book(), c.un.load(), took_off(c)))
    return c.out, c.ws


def follow_empty():
    """Two of Blave's are left after its stop, and the account reads empty when the exit is due: they are not given up."""
    c = follow_stop("follow-empty", 0)
    quiet(c, 100)
    down = reads_empty(c)
    down[0] = True
    c.set_target(0)
    quiet(c, 100)
    c.check(c.book() == 8 and not took_off(c), "the book stands", (c.book(), took_off(c)))
    down[0] = False
    return exits(c, 2 if c.legs() else 0, {}, [])


def unlisted_long(act, why):
    """A close is due and the account lists no position from there on. lost: it is all there; blank: … and its stop is not listed either; gone: nothing is there, and no row says so. For ten minutes the book keeps it and
    they are told that the close does not go; after that it is off the book, they are told that once, and no close is tried any more. unread, blank_unread: the list does not read for
    half a minute in between, eight minutes on: the ten minutes begin anew. blind: the history does not read for the
    first twelve: they begin after that. liquidated: CoinW closed it all itself and a row says so: off the book as soon as before."""
    c = with_stop(f"unlisted-long-{act}-{why}", 5, 8)
    tells(c)
    passes(c, 1)
    if why == "gone":
        fake.update(c.sx, lambda st: st["accounts"][K1].update(legs=[], stops=[]))
    if why == "liquidated":
        fake.liquidate(c.sx, K1, "long", "BTC", "liquidation")
    down, broken, dark = reads_empty(c), [False], [why == "blind"]
    inner = fake.answer

    def answer(st, m, p, q, a):
        if m == "GET" and p.startswith("/v1/perpum/positions") and "history" not in p and broken[0]:
            return {"code": 500, "msg": "busy"}
        if m == "GET" and "positions/history" in p and dark[0]:
            return {"code": 500, "msg": "busy"}
        got = inner(st, m, p, q, a)
        return {**got, "data": []} if (m, p) == ("GET", "/v1/perpum/TPSL") and why.startswith("blank") and down[0] else got
    fake.answer = answer
    down[0] = True
    held = lambda: c.vw.book_stop_qty(SYM, "long", unknown=False) * 1000   # noqa: E731  what its stops closed, or went with the position, is off the book itself at the exit
    if act == "all":
        close_all_(c)
    else:
        c.set_target(0)
    if why == "liquidated":
        passes(c, 10)
        c.check(held() == 0 and not c.sent(CLOSE) and not c.un.load(), "five minutes: Blave has none of it", (held(), c.sent(CLOSE), c.un.load()))
        return c.out, c.ws

    def till(minutes):
        at = time.time()
        while time.time() - at < minutes * 60:
            passes(c, 1)
    if dark[0]:
        till(12)
        dark[0] = False
    till(8 if why.endswith("unread") else 9)
    if why.endswith("unread"):
        broken[0] = True
        try:
            passes(c, 1)
        except c.acct.CoinwError:   # the look at its stops reads the same list: the reconciler logs it and goes on
            pass
        broken[0] = False
        till(8)
    said = [e for e in c.errors() if e.get("symbol") == SYM and e.get("kind") != "ledger_short" and not e.get("silent")]
    c.check(held() == 8 and not took_off(c) and said and not c.sent(CLOSE), "nine minutes, or eight after a read that failed: the book keeps it, they are told that the close does not go", (held(), took_off(c), c.errors(), c.sent(CLOSE)))
    c.check(act != "all" or [e["error"] for e in said] == ["close-all: 部位可能還在，請到交易所核對。還在就先平 Blave 的 0.008 BTC，再取消 Blave 掛的停損停利單。"], "  in their words, its stop as well: left on it would close theirs", [e["error"] for e in said])
    till(6)
    c.check(held() == 0 and took_off(c) == [("long", 0.008)], "after ten: off the book, and they are told", (held(), took_off(c), c.pf._load_book_check()["follow"]))
    n = len(c.errors())
    passes(c, 10)
    c.check(len(took_off(c)) == 1 and len(c.errors()) == n and not c.sent(CLOSE) and not c.un.load(), "  once, and no close is tried any more", (took_off(c), c.errors()[n:], c.sent(CLOSE), c.un.load()))
    return c.out, c.ws


def by_the_agent(what, blank=False, dark=False):
    """CoinW lists no position (blank: and no stop; dark: and its history does not read) and the agent changes Blave's stop. price: it is not done, and is said to have left the one before as it was, as it did. off: it is taken off on
    purpose: listed again, they are not told that they did it, and none is placed."""
    c = with_stop(f"by-the-agent-{what}-{blank}-{dark}", 5, 8)
    tells(c)
    passes(c, 2)
    down, inner = reads_empty(c), fake.answer

    def answer(st, m, p, q, a):
        if dark and down[0] and "positions/history" in p:
            return {"code": 500, "msg": "busy"}
        got = inner(st, m, p, q, a)
        return {**got, "data": []} if blank and down[0] and (m, p) == ("GET", "/v1/perpum/TPSL") else got
    fake.answer = answer
    down[0], was = True, stands_at(c)
    if what == "price":
        try:
            c.order.place_protective_orders(c.env, SYM, "long", sl_price=51000)
            said = ""
        except c.order.ProtectionFailed as e:
            said = str(e)
        c.check("the earlier one was not touched and stands as far as is known" in said and "SL 50000" in said and "NAKED" not in said and stands_at(c) == was, "not done, the one before stands, said", (said, stands_at(c)))
    else:
        try:
            c.order.cancel_protective_orders(c.env, SYM)
        except c.acct.CoinwError as e:
            c.check(False, "taken off", e)
        c.check(not stop_sizes(c), "it is off", fake.stops(c.sx, K1))
    passes(c, 3)
    down[0] = False
    for _ in range(14):
        passes(c, 1)
        c.vw.tell_missing_stops()
    c.check(not c.told and stands_at(c) == (was if what == "price" else []), "listed again: nothing is said, it stays as it was made", (c.told, stands_at(c)))
    c.set_target(0)
    passes(c, 3)
    c.check(c.legs() == {"long": 5} and not stop_sizes(c) and not c.un.load(), "the exit: theirs stay", (c.legs(), stop_sizes(c), c.un.load()))
    return c.out, c.ws


def list_lacks(how, act):
    """For three minutes CoinW's list of stops goes without Blave's of 8, which stands, beside the user's 5. other: one of the user's is on it, so it does read; both: the account lists no position either; dark: the
    history does not read; both_dark: all three; then_both: the position goes from its list as well once the stop is taken for off. exit, all: Blave is to go out in the last of them; stay: not until it is listed again. The stop is known all along: it goes with Blave, by its id, and never closes theirs."""
    c = with_stop(f"list-lacks-{how}-{act}", 5, 8)
    tells(c)
    passes(c, 2)
    inner, off, old = fake.answer, [True], fake.stops(c.sx, K1)[0]["id"]
    if how == "other":
        fake.manual_stop(c.sx, K1, c.order._names(c.order.TPSL_DIR)[0], 2, sl=40000)

    def answer(st, m, p, q, a):
        if off[0] and how.endswith("dark") and "positions/history" in p:
            return {"code": 500, "msg": "busy"}
        got = inner(st, m, p, q, a)
        if off[0] and (m, p) == ("GET", "/v1/perpum/TPSL"):
            return {**got, "data": [x for x in got["data"] if str(x["id"]) != str(old)]}
        return {**got, "data": []} if off[0] and (how.startswith("both") or how == "then_both" and len(log) > 7) and m == "GET" and p.startswith("/v1/perpum/positions") and "history" not in p else got
    log = []
    fake.answer = answer

    def rounds(n):
        for _ in range(n):
            passes(c, 1)
            c.vw.tell_missing_stops()
            log.append((stop_sizes(c), c.legs(), [t[:2] for t in c.told], len(c.un.load())))
    mine = lambda: [s["id"] for s in fake.stops(c.sx, K1) if s["id"] == old or s["closePiece"] != 2]   # noqa: E731
    rounds(12 if how == "then_both" else 6)
    if act == "exit":
        c.set_target(0)
    if act == "all":
        close_all_(c)
    rounds(1)
    c.check(c.legs() == {"long": 13} or not mine(), "none of Blave's stands without Blave's part", (log, mine()))
    off[0] = False
    rounds(12)
    if act == "stay":
        c.check(len(mine()) == 1 and c.legs() == {"long": 13} and c.book() == 8, "listed again: one stands, for Blave's part", (log, fake.stops(c.sx, K1)))
        c.set_target(0)
        rounds(4)
    if act == "all" and c.legs() == {"long": 13}:   # not sent while the account listed none: they press it again
        close_all_(c)
        rounds(3)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not mine() and not c.un.load(), "Blave is out and its stop with it: theirs stay", (log, fake.stops(c.sx, K1), c.un.load()))
    n = len(c.sent(CLOSE))
    c.check(n == 1, "  by one close", c.sent(CLOSE))
    return c.out, c.ws


def list_blank_busy():
    """CoinW is too busy to change the price of Blave's stop of 8 beside the user's 5, which waits; then its list of stops shows none, though the one of the old price stands. Another in its place is owed, and goes on
    only once the first is off by its id: never two of them."""
    c = with_stop("list-blank-busy", 5, 8)
    tells(c)
    on, blank = [True], [False]
    unanswered(c, "429", on, ("/v1/perpum/updateTpsl",))
    c.check(moved(c, sl_price=51000), "it is said not to be done")
    passes(c, 1)
    inner = fake.answer
    fake.answer = lambda st, m, p, q, a: {**inner(st, m, p, q, a), "data": []} if blank[0] and (m, p) == ("GET", "/v1/perpum/TPSL") else inner(st, m, p, q, a)
    blank[0], log = True, []
    for i in range(16):
        passes(c, 1)
        log.append([s[1:] for s in stands_at(c)])
        blank[0] = blank[0] and i < 5
        on[0] = on[0] and i < 8
    c.check(all(sum(s[0] for s in x) <= 8 for x in log), "never two of them", log)
    c.check(log[-1] == [(8, 51000.0, 0.0)], "one at the new price in the end", log)
    c.set_target(0)
    passes(c, 3)
    c.check(c.legs() == {"long": 5} and not stop_sizes(c), "the exit: theirs stay", (c.legs(), stop_sizes(c)))
    return c.out, c.ws


def off_for_good(user=5):
    """The user takes Blave's only stop off and keeps the position: for an hour each round looks whether it is listed again; then no round reads anything for it (beside the user's part, its `quiet` is
    looked at as before), and the exit still cancels it by its id."""
    c = with_stop(f"off-for-good-{user}", user, 8)
    tells(c)
    passes(c, 2)
    by_app(c, fake.stops(c.sx, K1)[0]["id"])
    passes(c, 100, each=45)
    lists, inner = [], fake.answer
    fake.answer = lambda st, m, p, q, a: (lists.append(p) if p in ("/v1/perpum/TPSL", "/v1/perpum/positions/history") else None, inner(st, m, p, q, a))[1]
    passes(c, 5)
    c.vw.tell_missing_stops()
    c.check((user or len(lists) <= 1 and not c.order.own_stop_legs()) and [t[0] for t in c.told] == ["no_stop_by_user"], "over an hour: no round reads for it any more, they were told once", (lists, c.told))
    fake.update(c.sx, lambda st: [s.update(triggerStatus=0) for s in st["accounts"][K1]["stops"]])
    c.set_target(0)
    passes(c, 2)
    c.check(c.legs() == ({"long": user} if user else {}) and not stop_sizes(c), "listed again, unseen: the exit takes it off, theirs stay", (c.legs(), stop_sizes(c)))
    return c.out, c.ws


def closed_as_told(how):
    """CoinW lists no position, and close-all tells the user to close Blave's 8 (they have 5) and to take its stop off after that. They do both, and the price comes to where the stop was:
    their 5 stay. dark: the history does not read. blank: CoinW's list of stops shows none either; blank_dark: both. words_only: how each other notice says it (lib/portfolio._own_stops_standing), and that
    an exit that left nothing behind says nothing of a stop."""
    if how == "words_only":
        c = with_stop("closed-as-told-words", 0, 8)
        stands = lambda: c.pf._own_stops_standing(SYM, "long", "coinw")   # noqa: E731
        c.check(stands() and not c.pf._own_stops_standing(SYM, "short", "coinw") and not c.pf._own_stops_standing("ETHUSDT", "long", "coinw"), "it stands, there")
        c.set_target(0)
        passes(c, 6)
        c.check(not c.legs() and not stands() and not [e for e in c.errors() if e.get("rest")], "out, all of it Blave's: none stands, none is spoken of", c.errors())
        return c.out, c.ws
    c = with_stop(f"closed-as-told-{how}", 5, 8)
    tells(c)
    passes(c, 1)
    down, inner = reads_empty(c), fake.answer

    def answer(st, m, p, q, a):
        if how.endswith("dark") and m == "GET" and "positions/history" in p and down[0]:
            return {"code": 500, "msg": "busy"}
        got = inner(st, m, p, q, a)
        return {**got, "data": []} if how.startswith("blank") and (m, p) == ("GET", "/v1/perpum/TPSL") and down[0] else got
    fake.answer = answer
    down[0], old = True, fake.stops(c.sx, K1)[0]["id"]
    close_all_(c)
    said = [e["error"] for e in c.errors() if e.get("symbol") == SYM and not e.get("silent")]
    c.check(len(said) == 1 and "先平 Blave 的 0.008 BTC，再取消 Blave 掛的停損停利單" in said[0] and stop_sizes(c) == [8] and not c.sent(CLOSE), "nothing sent, told of both", (said, stop_sizes(c)))
    fake.manual(c.sx, K1, "long", -8)
    by_app(c, old)
    fire(c)
    passes(c, 3)
    down[0] = False
    passes(c, 14)
    c.check(c.legs() == {"long": 5} and not stop_sizes(c) and not c.sent(CLOSE), "theirs stay", (c.legs(), stop_sizes(c), c.sent(CLOSE)))
    return c.out, c.ws


def exit_leaves(how):
    """A strategy's exit takes Blave's stop off, closes its 8, and the user's own stay. theirs: told of their 5 alone, no stop of Blave's stands; short: … of a short. small: theirs is worth
    less than 10 USDT: nothing is said. listed: CoinW's list shows the stop still: told of both. unread: that list cannot be read once the exit is done; unanswered: it shows none and the cancel
    got no answer: whether the stop is off is not known, told of both."""
    side = "short" if how == "short" else "long"
    if how == "short":
        c = Chain("exit-leaves-short")
        fake.manual(c.sx, K1, side, 5, lev=5)
        c.set_target(-480)
        c.settle()
        c.order.place_protective_orders(c.env, SYM, side, sl_price=70000)
        c.check(c.legs() == {side: 13} and c.book() == -8 and stop_sizes(c) == [8], "Blave short 8, the user 5", (c.legs(), c.book(), stop_sizes(c)))
    else:
        c = with_stop(f"exit-leaves-{how}", 1 if how == "small" else 5, 8)
    left, sid, inner, dark = c.legs()[side] - 8, fake.stops(c.sx, K1)[0]["id"], fake.answer, []

    def answer(st, m, p, q, a):
        got = inner(st, m, p, q, a)
        return dark[0] if (m, p) == ("GET", "/v1/perpum/TPSL") and dark else got
    fake.answer = answer
    stay(c, how == "listed")
    if how == "unanswered":
        dark.append({"code": 0, "data": []})
        for _ in range(3):
            fake.fault(c.sx, "DELETE", OPEN, "lost")
    c.set_target(0)
    c.round()
    c.wait()
    if how == "unanswered":
        c.check(c.legs() == {side: 13} and c.book() == 8 and not stop_sizes(c) and not fake.read(c.sx)["faults"], "the cancel took, no answer to it: nothing is closed yet", (c.legs(), c.book(), stop_sizes(c)))
        passes(c, 14)
    c.check(c.legs() == {side: left} and c.book() == 0 and len(stop_sizes(c)) == (how == "listed"), "out, the user's stay", (c.legs(), c.book(), stop_sizes(c)))
    if how == "unread":
        dark.append({"code": 500, "msg": "busy"})
    if how in ("theirs", "short"):
        stands = lambda: c.pf._own_stops_standing(SYM, side, "coinw")   # noqa: E731
        seen, has = [stands()], c.vw.book_has

        def broken(*a):
            raise OSError("the book is not read")
        for c.vw.book_has in (broken, lambda *a: None, lambda sym, d: d == side):
            seen.append(stands())
        c.vw.book_has = has
        for status in (0, 2):
            change(c, sid, triggerStatus=status)
            seen.append(stands())
        c.check(seen == [False, True, True, True, True, False], "none stands; not said so while the book cannot be read, is not kept or holds some of that side; one that CoinW lists after all does", seen)
    if how == "small":
        fake.update(c.sx, lambda st: st["marks"].update(BTC=8000.0))
    passes(c, 6)
    with open("manager/order_errors.json") if os.path.exists("manager/order_errors.json") else io.StringIO("[]") as f:
        rows = json.load(f)
    said = [(e.get("side"), e.get("rest")) for e in (rows if isinstance(rows, list) else rows["errors"]) if e.get("kind") == c.pf.KIND_EXIT_LEFTOVER]
    c.check(said == {"theirs": [(side, "position")], "short": [(side, "position")], "small": []}.get(how, [(side, "both")]), "what is said to be left", rows)
    return c.out, c.ws


def closed_by_hand_blind(how):
    """Close-all while CoinW's list of stops shows none and the history does not read: it closes nothing. The user (5 beside Blave's 8) closes the 8 by hand before Blave has read the account once more, and the lists read again.
    Paused, Blave finds out by itself: the 8 are off its book, and no stop is left to close theirs. later: … two rounds after it. again: close-all is pressed once more after that; still: … while the lists do not read. at_once: … before Blave has read the account again.
    kept: they close nothing: the stop is found again at once, nobody is told more, and nothing is read for it after."""
    c = with_stop(f"closed-by-hand-blind-{how}", 5, 8)
    tells(c)
    passes(c, 3)
    off, inner, reads = [True], fake.answer, []

    def answer(st, m, p, q, a):
        if m == "GET":
            reads.append(p)
        if off[0] and m == "GET" and "positions/history" in p:
            return {"code": 500, "msg": "busy"}
        got = inner(st, m, p, q, a)
        return {**got, "data": []} if off[0] and (m, p) == ("GET", "/v1/perpum/TPSL") else got
    fake.answer = answer

    def rounds(n):
        for _ in range(n):
            passes(c, 1)
            c.vw.tell_missing_stops()
    close_all_(c)
    said = [e["error"] for e in c.errors()]
    c.check(not c.sent(CLOSE) and c.legs() == {"long": 13} and said == ["close-all: 部位可能還在，請到交易所核對。還在就先平 Blave 的 0.008 BTC，再取消 Blave 掛的停損停利單。"], "nothing is closed, told of the part and of its stop",
            (c.sent(CLOSE), c.legs(), said))
    rounds(2 * (how == "later"))
    if how == "kept":
        rounds(2)
        off[0], told = False, len(c.told)
        rounds(3)
        left = len(c.order.gone_stops())
        rounds(5)
        reads.clear()
        rounds(10)
        had = len(reads)
        c.order.gone_stops = lambda: []
        reads.clear()
        rounds(10)
        c.check(not left and had == len(reads) and len(c.told) == told and stop_sizes(c) == [8] and c.book() == 8, "found again, not read for any more, nothing more said", (left, had, len(reads), c.told[told:], stop_sizes(c)))
        return c.out, c.ws
    fake.manual(c.sx, K1, "long", -8)
    rounds(2 * (how != "at_once"))
    if how == "still":
        close_all_(c)
    off[0] = False
    if how == "at_once":
        close_all_(c)
    rounds(10)
    c.check(c.legs() == {"long": 5} and c.book() == 0 and not stop_sizes(c), "Blave's is off its book, and no stop of it stands", (c.legs(), c.book(), stop_sizes(c)))
    if how == "again":
        close_all_(c)
    fire(c)
    rounds(2)
    c.check(c.legs() == {"long": 5} and not c.sent(CLOSE), "theirs stay", (c.legs(), c.sent(CLOSE), c.un.load()))
    return c.out, c.ws


def close_all_reads_again(how):
    """Blave 8 beside the user's 5, 3 of the 13 closed by hand, then close-all. unsettled: the reads after the first do not settle it: nothing is closed, and the stop
    is on while they are waited for, and stands after. fires: it closes all while they are. part: a stop had closed 3 of the 8 before, and 2 of 10 are closed by hand. after: 5 of the 8 are closed, and the read after it still shows more: the rest stays on the book with a stop of its size until later reads take it off."""
    c = with_stop(f"close-all-reads-again-{how}", 5, 8)
    from manager import flatten as fl
    tells(c)
    passes(c, 3)
    if how == "part":
        change(c, fake.stops(c.sx, K1)[0]["id"], closePiece=3, currentPiece=3)
        fire(c)
        passes(c, 4)
        c.check(c.legs() == {"long": 10}, "3 of Blave's 8 closed by its stop", (c.legs(), c.book()))
        fake.manual(c.sx, K1, "long", -2)
        n = len(c.sent(CLOSE))
        close_all_(c)
        c.check(c.legs() == {"long": 5} and c.book() == 0 and not stop_sizes(c) and len(c.sent(CLOSE)) == n + 1, "the 3 that are left of it are closed",
                (c.sent(CLOSE)[n:], c.legs(), c.book(), stop_sizes(c), c.errors()))
        return c.out, c.ws
    fake.manual(c.sx, K1, "long", -3)
    there, look = [], fl._look_again
    ask, some = how.startswith("asked"), how.endswith("_fired")
    if how in ("unsettled", "fires") or ask:
        def waits(*a):
            there.extend(stop_sizes(c))
            if how == "fires":
                fire(c)
            elif ask:
                unjudged(c)
                sid = fake.stops(c.sx, K1)[0]["id"]
                if some:
                    change(c, sid, closePiece=3, currentPiece=3)
                    fire(c)
                    late_rows(c)
                else:
                    by_app(c, sid)
            if how != "unsettled":
                yield from look(*a)
        fl._look_again = waits
    else:
        real, sides = fl._still_there, fl._held_by_side

        def still(*a):
            fl._held_by_side = lambda *b: {(SYM, "long"): 0.010}
            try:
                return real(*a)
            finally:
                fl._held_by_side = sides
        fl._still_there = still
    ok = close_all_(c)
    if how != "after":
        c.check(there == [8], "its stop is on while it waits", there)
    if how == "fires":
        c.check(c.legs() == {"long": 2} and not c.sent(CLOSE) and c.book() == 0 and not stop_sizes(c), "the stop closed it: nothing sent besides", (ok, c.sent(CLOSE), c.legs(), c.book(), stop_sizes(c), c.errors()))
        return c.out, c.ws
    if ask:   # its stop went meanwhile, and CoinW's lists do not say why: the user took it off, or (_fired) it closed 3
        fl._look_again, there, left = look, 7 if some else 10, 2 if some else 5
        c.check(not ok and not c.sent(CLOSE) and c.legs() == {"long": there} and c.book() == 8 and len(c.un.load()) == 1 and not took_off(c), "asked about it, nothing closed",
                (ok, c.sent(CLOSE), c.legs(), c.book(), c.un.load(), took_off(c)))
        quiet(c, 200)
        c.check(c.book() == 8 and not took_off(c), "  the book stands until they answer", (c.book(), took_off(c)))
        c.un.resolve(SYM, *((0.003, 50000.0) if some else (0,)))
        if "press" not in how:
            quiet(c, 400)
            c.check(c.book() == left and took_off(c) == [("long", 0.003)], "  answered: the 3 closed by hand come off the book, and they are told of those", (c.book(), took_off(c)))
        close_all_(c)
        quiet(c, 100)
        c.check(c.legs() == {"long": 5} and sum(s["body"]["closeNum"] for s in c.sent(CLOSE)) == left and c.book() == 0, f"  Blave's {left} are closed, the user's 5 stay", (c.legs(), c.sent(CLOSE), c.book()))
        c.check(took_off(c) == [("long", 0.003)] and all(e.get("close_all") is True for e in c.errors() if e.get("kind") == "ledger_short"), "  told of the 3 once", (took_off(c), c.errors()))
        return c.out, c.ws
    want = ([], {"long": 10}, 8, [8]) if how == "unsettled" else (1, {"long": 5}, 3, [3])
    sent = c.sent(CLOSE)
    c.check(not ok and (sent if how == "unsettled" else len(sent), c.legs(), c.book(), stop_sizes(c)) == want, "the book and its stop stay", (ok, sent, c.legs(), c.book(), stop_sizes(c), c.errors()))
    if how == "after":
        passes(c, 10)
        c.check(c.legs() == {"long": 5} and c.book() == 0 and not stop_sizes(c), "off the book once it reads so, and its stop with it", (c.legs(), c.book(), stop_sizes(c)))
    return c.out, c.ws


def shown(how):
    """What the pages show as Blave's (last_reconcile.json) is the book less what its stops closed, or what went with the position and they were told of; the book itself stays, and
    nothing is bought back while the signal does. fired: its stop closed all 8 beside the user's 5; part: one of 3 of the 8. by_hand: the user closed the whole position;
    all: closed by nobody known, after a close-all, paused. back: … and it is listed again."""
    c = with_stop(f"shown-{how}", 5, 8)
    tells(c)
    passes(c, 1)

    def snap():
        row = json.load(open("manager/last_reconcile.json"))["ledger"].get(SYM) or {}
        return round(row.get("qty", 0) * 1000, 6), round(row.get("size", 0), 2)
    c.check(snap() == (8, 480), "all of it before", snap())
    bought, down = len(c.sent(OPEN)), reads_empty(c)
    if how == "part":
        change(c, fake.stops(c.sx, K1)[0]["id"], closePiece=3, currentPiece=3)
    if how in ("fired", "part"):
        fire(c)
    elif how == "by_hand":
        fake.manual(c.sx, K1, "long", -13)
    else:
        if how == "all":
            fake.update(c.sx, lambda st: st["accounts"][K1].update(legs=[], stops=[]))
        down[0] = True
        close_all_(c)
    kick = 0
    for _ in range(45 if how in ("all", "back") else 12):
        told = len(took_off(c))
        if os.path.exists("state/execution/kick"):
            os.remove("state/execution/kick")
        passes(c, 1)
        kick += len(took_off(c)) > told and os.path.exists("state/execution/kick")
    c.check(kick == (how in ("by_hand", "all", "back")), "another round is asked for as they are told", kick)
    left = 5 if how == "part" else 0
    c.check(snap() == (left, left * 60), "what is left of it is shown", (snap(), c.book(), c.legs()))
    c.check(how in ("fired", "part") or took_off(c) == [("long", 0.008)], "  as they were told", took_off(c))
    kept = c.book()
    if how == "back":
        down[0] = False
        passes(c, 3)
        c.check(snap() == (c.book(), c.book() * 60) and c.legs() == {"long": 13}, "listed again: shown again", (snap(), c.book(), c.legs()))
        return c.out, c.ws
    c.check(kept == 8, "the book stays", kept)
    c.guard.clear_halt("test")
    passes(c, 12)
    c.check(len(c.sent(OPEN)) == bought and c.book() == 8 and snap() == (left, left * 60), "the signal stays: nothing is bought", (len(c.sent(OPEN)) - bought, c.book(), snap()))
    n = len(c.sent(CLOSE))
    c.set_target(0)
    passes(c, 4)
    c.check(c.book() == 0 and c.legs() == ({"long": 5} if how in ("fired", "part") else {}) and len(c.sent(CLOSE)) - n == (how == "part"), "the exit closes what is left, no more", (c.book(), c.legs(), c.sent(CLOSE)[n:]))
    return c.out, c.ws


def shown_waits(how, target):
    """Its stop closed all 8 (fired) or 3 of them (part) and the signal stays: the row is marked as waiting for a new signal, on the row alone, and its `book_size` is what the target is compared with. Then the
    signal goes to `target`: what is sent is what the pages count by those two (shell/renderer/trade.js trBookStep, the same numbers in tests/check_shell_a1_save.js), and that round the row is not marked."""
    c = with_stop(f"shown-waits-{how}-{target}", 5, 8)
    tells(c)
    passes(c, 1)
    snap = lambda: json.load(open("manager/last_reconcile.json"))   # noqa: E731
    row = snap()
    c.check(not row["target"][SYM].get("gated") and "book_size" not in row["ledger"][SYM], "nothing to say before", row["target"][SYM])
    if how == "part":
        change(c, fake.stops(c.sx, K1)[0]["id"], closePiece=3, currentPiece=3)
    fire(c)
    passes(c, 12)
    left = 5 if how == "part" else 0
    doc = snap()
    row, book = doc["target"][SYM], doc["ledger"][SYM]
    c.check(row["gated"] is True and not any(x.get("gated") for x in row["contributors"]) and round(book["book_size"], 6) == 480 and round(book["size"], 6) == left * 60 and not doc["orders"], "waits for a new signal, by the row", (row, book))
    n, had = len(c.sent()), c.legs()
    d = target - book["book_size"]
    step = d if d > 0 else -min(-d, book["size"])
    c.set_target(target)
    passes(c, 1)
    doc = snap()
    c.check(c.legs() == {"long": had["long"] + round(step / 60)} and bool(doc["orders"]) == bool(d), "what goes is what the pages count", (step, had, c.legs(), c.sent()[n:]))
    c.check(bool(doc["target"][SYM].get("gated")) == (not doc["orders"]), "  not marked in a round that sends", (doc["target"][SYM], doc["orders"]))
    passes(c, 3)
    n = len(c.sent(OPEN)) + len(c.sent(CLOSE))
    passes(c, 3)
    c.check(len(c.sent(OPEN)) + len(c.sent(CLOSE)) == n, "  and nothing more after it", c.sent())
    return c.out, c.ws


def unlisted_held():
    """No close is due, no stop of Blave's stands; the account lists nothing and the history does not read, for twenty minutes: the book stands."""
    c = Chain("unlisted-held")
    tells(c)
    c.set_target(480)
    c.settle(1)
    b = c.book()
    down, inner = reads_empty(c), fake.answer
    fake.answer = lambda st, m, p, q, a: {"code": 500, "msg": "busy"} if m == "GET" and "positions/history" in p else inner(st, m, p, q, a)
    down[0] = True
    passes(c, 40)
    c.check(b == 8 and c.book() == 8 and not took_off(c), "it is not off the book", (b, c.book(), took_off(c), c.pf._load_book_check()["follow"]))
    return c.out, c.ws


def follow_close_all():
    """Close all once the account shows it again: a round had seen none of it, though it was not closed."""
    c = Chain("follow-close-all")
    c.set_target(300)
    c.settle()
    quiet(c, 130)
    down = reads_empty(c)
    down[0] = True
    c.settle(2)
    b = c.pf.ledger_positions("coinw")[SYM]
    left = c.pf.left_by_hand("coinw", SYM, b, 0.0)
    c.check(left is None, "it is all there by what CoinW lists as opened and closed: nothing is off the book", (left, c.pf._load_book_check()["follow"]))
    down[0] = False
    c.check(close_all_(c) is True and c.legs() == {} and c.book() == 0, "closed", (c.legs(), c.book()))
    return c.out, c.ws


def force_closed(word, user):
    """CoinW closes the position itself, under a word this lib does not know. Another contract's stays: in isolated margin the
    account goes on."""
    c = with_stop(f"force-closed-{word}-{user}", user)
    fake.manual(c.sx, K1, "long", 3, sym="ETH", lev=5)
    quiet(c, 60)
    bought, sold = len(c.sent(OPEN)), len(c.sent(CLOSE))
    fake.liquidate(c.sx, K1, "long", "BTC", word)
    quiet(c, 400)
    c.check(len(c.sent(OPEN)) == bought and c.legs() == {} and c.order.fired_qty(SYM, "long") == 0.01, "all of Blave's is known to be gone, nothing bought back while the signal stays",
            (len(c.sent(OPEN)) - bought, c.legs(), c.order.fired_qty(SYM, "long")))
    c.check(took_off(c) == [("long", 0.01)] and not c.un.load() and not c.guard.halted(), "told once what came off, nothing asked", (took_off(c), c.un.load()))
    c.check(fake.leg(c.sx, K1, "long", "ETH") == 3 and len(c.sent(CLOSE)) == sold, "the other contract is not touched", c.sent(CLOSE)[sold:])
    c.set_target(0)
    quiet(c, 60)
    c.set_target(300)
    quiet(c, 60)
    c.check(len(c.sent(CLOSE)) == sold and c.legs() == {"long": 5} and c.book() == 5, "off the book with the signal, and the next one enters again", (c.sent(CLOSE)[sold:], c.legs(), c.book()))
    c.order.place_protective_orders(c.env, SYM, "long", sl_price=50000)
    c.check(stop_sizes(c) == [5], "  and gets its stop", stop_sizes(c))
    return c.out, c.ws


def force_closed_part():
    """… 4 of Blave's 10, its stop standing."""
    c = with_stop("force-closed-part", 0)
    quiet(c, 60)
    bought = len(c.sent(OPEN))
    fake.liquidate(c.sx, K1, "long", "BTC", "stepMarginClose", 4)
    quiet(c, 400)
    c.vw.resize_protection()
    c.check(len(c.sent(OPEN)) == bought and c.legs() == {"long": 6} and c.book() == 6, "4 off the book, nothing bought back", (len(c.sent(OPEN)) - bought, c.legs(), c.book()))
    c.check(stop_sizes(c) == [6] and took_off(c) == [("long", 0.004)], "the stop is what is left, told once", (stop_sizes(c), took_off(c)))
    c.set_target(0)
    c.settle(2)
    c.check(c.legs() == {} and c.book() == 0 and not c.un.load(), "the exit closes the 6", (c.legs(), c.book(), c.un.load()))
    return c.out, c.ws


# run again in isolated margin: one of each kind of order, stop and ending
ISOLATED = ("chase", "limit_lost", "limit_lost_part", "press_again_twap", "parked", "counts", "settle", "stops", "fired", "larger_fires_3_0_1", "swap_order", "swap_fired",
            "change_in_place", "change_busy_429", "reduce_busy_timeout", "again_never", "again_fired", "set_as_told_less", "exit_then_own_stop", "exit_then_fires_8_0_0",
            "took_yours", "late_cancel", "gone", "flatten", "close_one", "close_all_answered", "follow_close_all", "force_closed_stepMarginClose_0", "force_closed_unlisted_4", "force_closed_part",
            *(f"{kind}_{n}" for kind in ("shuffled", "paused", "faulty", "busy") for n in (0, 1, 2)))


def isolated(fn):
    os.environ["COINW_MODEL"] = "0"
    out, ws = fn()
    models = {r["body"]["positionModel"] for r in fake.sent(os.path.join(ws, "exchange.json"), "POST", OPEN)}
    return [*out, (models == {0}, "every entry was sent as isolated", None if models == {0} else repr(models))], ws


def scenarios():
    SCENARIOS = {**{f"change_busy_{h}{'_price' * p}": lambda h=h, p=p: change_busy(h, p) for h in ("429", "1", "500", "29001", "page503", "page500", "page520", "timeout", "offline") for p in (False, True)},
                             **{f"change_busy_then_{w}": lambda w=w: change_busy_then(w) for w in ("told", "soon", "back", "exit", "restart", "paused")},
                             **{f"alone_busy_{n}{h and '_' + h}": lambda n=n, h=h: alone_busy(n, h or "29001") for n in (3, 8) for h in ("", "offline", "429", "page503")},
                             **{f"reduce_busy_{h}": lambda h=h: reduce_busy("exit", h) for h in ("1", "500", "29001", "page503", "page500", "page520", "timeout")}, **{f"reduce_busy_{t}{'_stays' * y}{'_late' * z}": lambda t=t, y=y, z=z: reduce_busy(t, stays=y, late=z) for t in ("exit", "close_all") for y, z in ((False, False), (True, False), (True, True))}, **{f"reduce_bare_{h}": lambda h=h: reduce_bare(h) for h in ("429", "29001", "page520")}, **{f"reduce_bare_{h}_soon": lambda h=h: reduce_bare(h, True) for h in ("429", "page520")}, "reduce_unread": reduce_unread, "part_before": part_before, **{f"set_as_told_{k}": lambda k=k: set_as_told(k) for k in (
                                 "busy", "soon", "price", "restart", "more", "less", "exit", "close_all", "moved_on", "wrong", "other", "price_only")},
                             **{f"reduce_blind_{k}": lambda k=k: reduce_blind(k) for k in ("beside", "alone", "short", "set", "made")}, **{f"again_{k}": lambda k=k: again(k) for k in (
                                 "never", "late_in", "late_after", "late_made", "flat", "fired", "fired_late", "twice", "more", "less", "theirs", "gone_unsaid", "restart",
                                 "unread", "fills_unread", "fixed", "users", "users_fires", "halted", "late_slow", "seen", "fixed_late", "late_as_sent", "judge_fills", "judge_position", "undated", "odd_price")}, "own_less_taken": own_less_taken, "change_busy_late": change_busy_late, "press_again_asked": press_again_asked, "press_again_then_less": press_again_then_less, "press_again_soon": lambda: press_again_soon(80, 3, 1), "press_again_soon_unseen": lambda: press_again_soon(20, 6, 0), "gateway_page": gateway_page, "paused_long_7018": lambda: shuffled(7018, steps=45, pauses=True), "misread_after_one_over": misread_after_one_over, "misread_after_one_over_live": lambda: misread_after_one_over(True), **{f"press_again_{k}{'_halted_round' * h}": lambda k=k, h=h: press_again(k, h) for k in ("market", "twap", "chase") for h in (False, True)},
                             **{f"words_{k}": lambda k=k: words(k) for k in ("off", "off_soon", "off_alone", "off_paused", "small", "small_alone", "small_grown")}, **{f"replaced_{k}": lambda k=k: replaced(k) for k in ("late", "soon", "bare")}, **{f"words_theirs_{k}": lambda k=k: words_theirs(k) for k in ("not_there", "there", "unlisted")},
                             **{f"closed_whole_{k}": lambda k=k: closed_whole(k) for k in CLOSED_WHOLE},
                             **{f"alike_{k}": lambda k=k: alike(k) for k in ("more", "a", "b", "both", "apart", "stay", "restart", "again", "price", "exit", "fired", "early", "alone", "own", "newer", "back", "found")}, **{f"said_why_{k}": lambda k=k: said_why(k) for k in ("refused", "slots", "unread")}, **{f"resent_{k}_{i}": lambda i=i, a=a: resent(i, *a) for i in range(int(os.environ.get("RESENT", 6))) for k, a in {"long": (), "short": ("short",), "fixed": ("long", True), "fixed_short": ("short", True)}.items()}, **{f"cap_first_{k}": lambda k=k: cap_first(k) for k in ("less", "more", "third", "fixed", "made_late")}, **{f"maybe_alone_{k}": lambda k=k: maybe_alone(k) for k in ("less", "more", "tp", "two")}, **{f"unsent_{k}": lambda k=k: unsent(k) for k in ("off", "price", "gave_up", "left", "maybe", "maybe_out", "alike", "yours")}, "gave_up_over_known": lambda: gave_up_over("known"), "gave_up_over_flat": lambda: gave_up_over("flat"), "maybe_alone_later": lambda: maybe_alone("later"), **{f"by_user_{k}": lambda k=k: by_user(k) for k in ("off", "bigger", "smaller", "held", "alone", "covers", "out", "dropped", "dropped_soon", "again", "price", "price_twice")}, **{f"stop_and_hand_2_{u}_{k}": lambda u=u, k=k: stop_and_hand(2, u, k) for u in (0, 5) for k in ("wait", "catch")}, "stop_and_hand_1_5_wait": lambda: stop_and_hand(1, 5, "wait"), **{f"gave_up_says_{k}": lambda k=k: gave_up_answer(k) for k in ("off", "on")}, **{f"gave_up_{k}": lambda k=k: gave_up(k) for k in ("grow", "behind", "price", "tp", "halted")}, **{f"lost_fires_{k}": lambda k=k: lost_fires(k) for k in ("moved", "out", "both", "both_mute", "other_first", "nameless")}, **{f"alike_fixed_{k}": lambda k=k: alike_fixed(k) for k in ("two", "alone", "less", "unlisted", "rest", "rest_rows", "rest_first")}, **{f"may_be_theirs_{k}": lambda k=k: may_be_theirs(k) for k in ("stay", "less", "more", "again", "moved", "removed", "restart", "unread", "dropped", "fires", "came", "near", "there", "not_there", "mute", "fixed", "fixed_less", "fixed_out", "unlisted", "out_unlisted", "often", "near_less", "fixed_lots", "fixed_price", "fixed_price_soon", "there_less")}, **{f"resend_cap_{k}": lambda k=k: resend_cap(k) for k in ("none", "beside", "late", "answered")}, **{"press_again_twap_during": lambda: press_again("twap", during=25)}, "edited_unseen_fired": edited_unseen_fired, **{f"like_at_once_{k}": lambda k=k: like_at_once(k) for k in ("none", "came")}, "like_at_once_edited": like_at_once_edited, **{f"listed_otherwise_{k}": lambda k=k: listed_otherwise(k) for k in ("answered", "lost", "late")}, **{f"stops_unread_wait_{k}": lambda k=k: stops_unread_wait(k) for k in ("part", "all", "all_alone", "before", "read", "catch_up")}, **{f"stops_unread_{k}": lambda k=k: stops_unread(k) for k in ("stay", "short", "exit", "twice", "paused", "restart", "flaps", "alone")}, **{f"edited_{k}": lambda k=k: edited(k) for k in ("size", "small", "price", "same", "back", "alone", "closed_since", "beside", "beside_cancelled", "beside_unread", "cancelled", "gone", "unread")},
                             "change_too_large": lambda: change_too_large(False), "change_too_large_shrinks": lambda: change_too_large(True),
                             "change_too_large_price": change_too_large_price, "close_all_gone_then_known_hand": lambda: close_all_gone_then_known(3), **{f"shuffled_{n}": lambda n=n: shuffled(n) for n in (range(int(os.environ["SHUFFLES"])) if "SHUFFLES" in os.environ else SEEDS)},
                             "all_in_doubt": all_in_doubt, **{f"judged_{f.__name__}": lambda f=f: f(True) for f in (gateway_page, all_in_doubt, exit_then_gone, exit_then_closed)}, "swap_held": swap_held, "exit_then_gone": exit_then_gone, "owed_price_refused": lambda: owed_price_refused("refused"), "owed_then_target": owed_then_target, "owed_price_one": lambda: owed_price_refused("one"), "owed_price_standing": lambda: owed_price_refused("standing"), "owed_price_lost": lambda: owed_price_refused("lost"), "owed_price_in_doubt": lambda: owed_price_refused("in_doubt"), "owed_price_halted": lambda: owed_price_refused("halted"),
                             **{f"exit_fires_at_cancel_{s}_{int(m)}_{int(a)}": lambda s=s, m=m, a=a: exit_fires_at_cancel(s, m, a) for s in (0, 1, 2, 3, 25) for m in (True, False) for a in (False, True)},
                             **{f"swap_fires_at_cancel_{s}_{int(m)}_{w}": lambda s=s, m=m, w=w: swap_fires_at_cancel(s, m, w) for s, w in ((0, 60), (3, 60), (25, 60), (3, 0)) for m in (True, False)},
                             "exit_then_own_stop": exit_then_own_stop, "exit_then_closed": exit_then_closed, "exit_then_told_late": exit_then_told_late, "exit_then_told_later": lambda: exit_then_told_late(True), "exit_then_told_flat": lambda: exit_then_told_late(flat=True), **{f"entry_waits_long_{e}": lambda e=e: entry_waits_long(e) for e in ("read", "flat")}, "exit_then_blind": exit_then_blind, "exit_then_blind_twap": lambda: exit_then_blind("twap"), "swap_then_other_fires": swap_then_other_fires, "exit_part_before_listed": exit_part_before_listed, "reduced_then_written_down": reduced_then_written_down,
                             **{f"exit_beside_fewer_{u}": lambda u=u: exit_beside_fewer(u) for u in (3, 5)}, **{f"swap_not_theirs_{r}_{int(a)}": lambda r=r, a=a: swap_not_theirs(r, a) for r in (0, 25, 200) for a in (False, True)},
                             "stop_fired_book_written_down": stop_fired_book_written_down, "exit_before_listed": lambda: exit_before_listed(False), "exit_before_listed_again": lambda: exit_before_listed(True),
                             **{f"stays_then_fires_{s}": lambda s=s: stays_then_fires(s) for s in (0, 3, 25)}, "exit_then_slices": exit_then_slices,
                             "exit_then_hand": lambda: exit_then_hand(False), "exit_then_hand_late": lambda: exit_then_hand(True),
                             **{f"exit_then_fires_skew_{s}_{n}": lambda s=s, n=n: exit_then_fires(12, False, n, skew=s) for s in (10, -10, 20) for n in (0, 8)},
                             **{f"exit_then_fires_{u}_{int(f)}_{n}": lambda u=u, f=f, n=n: exit_then_fires(u, f, n) for u in (8, 12) for f in (False, True) for n in (0, 1, 8)},
                             **{f"exit_then_fires_{u}_0_{n}": lambda u=u, n=n: exit_then_fires(u, False, n) for u in (2, 3, 4) for n in (0, 8)},
                             **{f"larger_fires_{u}_{int(k)}_{int(o)}": lambda u=u, k=k, o=o: larger_fires(u, k, o) for u, o in ((1, False), (3, True)) for k in (True, False)},
                             **{f"fires_in_two_{n}_{int(o)}_{g}": lambda n=n, o=o, g=g: fires_in_two(n, o, g) for n in (5, 8) for o in (False, True) for g in (1, 3)},
                             **{f"out_and_blind_{u}_{e}": lambda u=u, e=e: out_and_blind(u, e) for u, e in (
                                 (12, "read"), (12, "polled"), (12, "paused"), (12, "holds"), (12, "fixed"), (12, "only-fixed"), (12, "other"), (12, "dark"), (0, "read"))},
                             **{f"blind_restarts_{s}{'_waits' * w}": lambda s=s, w=w: blind_restarts(s, w) for s in (90, 300) for w in (False, True)},
                             **{f"put_back_in_doubt_{u}": lambda u=u: put_back_in_doubt(u) for u in (0, 4)},
                             "exit_then_fires_unread": lambda: exit_then_fires(12, False, 0, True), "exit_then_fires_unread_all": lambda: exit_then_fires(8, False, 0, True),
                             **{f"faulty_{s}": lambda s=s: shuffled(s, faults=True) for s in (range(int(os.environ["SHUFFLES"])) if "SHUFFLES" in os.environ else FAULTS)},
                             **{f"busy_{s}": lambda s=s: shuffled(s, faults=True, busy=True) for s in (range(int(os.environ["SHUFFLES"])) if "SHUFFLES" in os.environ else FAULTS)},
                             **{f"paused_{s}": lambda s=s: shuffled(s, pauses=True) for s in (range(int(os.environ["SHUFFLES"])) if "SHUFFLES" in os.environ else PAUSED)},
                             "follow_fired": lambda: follow_fired(200), "follow_fired_at_once": lambda: follow_fired(0),
                             "follow_both": lambda: follow_both(200), "follow_both_at_once": lambda: follow_both(0),
                             **{f.__name__: f for f in (follow_hand, follow_answered, follow_doubt, follow_empty, follow_close_all)},
                             "close_all_ended": lambda: close_all_ended("start"), "close_all_ended_paused": lambda: close_all_ended("wait"),
                             "misread_asked": lambda: misread_asked(False), "misread_asked_paused": lambda: misread_asked(True),
                             **{f"misread_unread_kept_{t}{'' if r else '_unlisted'}": lambda t=t, r=r: misread_unread_kept(t, r)
                                for t in (10, 30, 150, 400) for r in (True, False)},
                             "misread_asked_opened": lambda: misread_asked_opened(0), "misread_asked_opened_cut": lambda: misread_asked_opened(1),
                             "rebought": lambda: rebought(False), "rebought_over": lambda: rebought(True),
                             **{f"started_then_fires_{k}": lambda k=k: started_then_fires(k) for k in ("plain", "unswept", "unread", "paused")}, "later_judged": later_judged, **{f"both_late_{d}_{h}": lambda d=d, h=h: both_late(d, h) for d, h in ((190, "fired"), (126, "fired"), (126, "back"), (190, "changed"), (190, "off"), (190, "near"), (190, "dark"), (400, "early"), (400, "long_ago"), (36000, "old"))}, "list_late_60": lambda: list_late(60, 260, 215), "list_late_90": lambda: list_late(90, 400, 295), "list_late_150": lambda: list_late(150, 500, 344), "moved_near_unread": lambda: list_late(0, 260, 196, True), "list_empty_over": list_empty_over, **{f"list_empty_{h}": lambda h=h: list_empty(h) for h in ("short", "paused", "bare", "dark", "long", "unseen", "unseen_paused")}, "later_judged_named": lambda: later_judged(True), "misread_asked_judged": lambda: misread_asked(False, True), "misread_asked_paused_judged": lambda: misread_asked(True, True),
                             **{f"by_user_then_{k}": lambda k=k: by_user_then(k) for k in BY_USER_THEN}, "close_dated_as_opened": close_dated_as_opened, "resent_41028": lambda: resent(41028),
                             **{f"own_fires_before_{k}": lambda k=k: own_fires_before(k) for k in ("plain", "plain_lost", "hand", "hand_lost", "hand_part", "hand_part_lost", "reduce", "reduce_lost", "over", "over_lost")},
                             "later_question": lambda: later_question(True), "later_question_refused": lambda: later_question(False),
                             "misread_asked_cut": lambda: misread_asked_cut(False), "misread_asked_cut_started": lambda: misread_asked_cut(True),
                             "misread_asked_cut_live": lambda: misread_asked_cut("before"),
                             "misread_asked_over": lambda: misread_asked_over(False), "misread_asked_over_started": lambda: misread_asked_over(True),
                             **{f"misread_stops_back_{h}{'_off' if o else ''}": lambda h=h, o=o: misread_stops_back(h, o) for h in ("once", "twice", "paused", "refused", "over", "cancelled", "replaced", "stands", "cut") for o in (False, True)},
                             **{f"misread_stop_fired_{a}": lambda a=a: misread_stop_fired(a) for a in ("before", "before_late", "cancel", "late", "late_book")},
                             "change_read_once": change_read_once, **{f"fired_short{k and f'_{k}'}": lambda k=k: fired_short(k) for k in ("", "late", "halt", "tp", "told", "exits")},
                             "stuck_then_alone": lambda: stuck_then_alone(False), "stuck_then_alone_refused": lambda: stuck_then_alone(True), "stuck_back": stuck_back, "stuck_for_good": stuck_for_good,
                             "change_refused_key": change_refused_key, **{f"new_price_{k}": lambda k=k: new_price_fails(k) for k in ("refused", "key", "slots", "unread")},
                             **{f"new_price_{k}_alone": lambda k=k: new_price_fails(k, True) for k in ("refused", "key", "slots")}, "stuck_added": lambda: stuck_added(0), "stuck_added_beside": lambda: stuck_added(5), "stuck_added_same": stuck_added_same, "late_cancel": late_cancel, "late_cancel_hand": lambda: late_cancel(1), "judged_change_drops": lambda: change_drops(True), "judged_fired_not": judged_fired_not, "judged_late_cancel": lambda: late_cancel(1, judged=True), "judged_lost_close": lambda: left_lost_close(True), "late_cancel_kept": lambda: late_cancel(0, True),
                             **{f"late_cancel_close_{int(k)}": lambda k=k: late_cancel_close(k) for k in (False, True)}, "stuck_short": stuck_short, "stuck_short_tp": lambda: stuck_short(True), "price_unread": price_unread,
                             **{f"stuck_new_price{k and f'_{k}'}": lambda k=k: stuck_new_price(k) for k in ("", "grows", "tp")},
                             **{f"cancel_unread_{u}_{k}": lambda u=u, k=k: cancel_unread(u, k) for u in (0, 5) for k in (1, 3, 4, 7)},
                             "cancel_unread_cut": lambda: cancel_unread(0, 1, True), "cancel_unread_cut_beside": lambda: cancel_unread(5, 1, True),
                             **{f"cancel_unread_fired_{k}": lambda k=k: cancel_unread_fired(k) for k in (1, 7)},
                             "stuck_hand_close": lambda: stuck_hand_close(False), "stuck_hand_close_judged": lambda: stuck_hand_close(True),
                             "took_yours": lambda: took_yours(False), "took_yours_answered": lambda: took_yours(True),
                             "misread_unread": lambda: misread_unread(True, 0), "misread_unread_long": lambda: misread_unread(False, 150),
                             "misread_unread_long_paused": lambda: misread_unread(True, 150),
                             **{f"close_all_answered{k}": lambda k=k, a=a: answered_paused(f"close-all-answered{k}", *a[:6], *a[6:]) for k, a in ANSWERED.items()},
                             **{f"close_all_answered{k}_judged": lambda k=k: answered_paused(f"close-all-answered{k}-judged", *ANSWERED[k], judged=True)
                                for k in ("_whole", "_whole_by_hand", "_whole_by_hand_again", "_whole_at_once", "_whole_part")}, **{f.__name__: f for f in (swap_order, swap_fired, one_at_a_time, stuck_moved, stuck_late, stuck_price, stuck_then_added, stuck_closed, stuck_both, stuck_unseen, chase, chase_blank, chase_unsaid, parked, limit_lost, limit_lost_part, counts, behind, settle, settle_run, stops, fired, fired_all, fired_not,
                                                     fired_unread, fired_part, fired_known, fired_open, fired_whole,
                                                     gone, unseen, unseen_resized, unseen_first, unseen_seen, left_gone, left_gone_now, left_changed, left_other, left_other_unnamed, left_fired, left_fired_unlisted, left_fired_other_word, left_fired_after_reduce,
                                                     left_size, left_unknown_size, left_seen, left_seen_fired, left_seen_fired_unlisted, left_seen_fired_reduced, unread_fired, unread_fired_unlisted, unread_fired_both, unread_fired_swapped, swap_lost, change_in_place, change_lost, change_refused, change_half, change_unread, change_unread_undone,
                                                     change_fires, change_fires_old, change_fires_unnamed, change_drops, left_own_close, own_close_3, own_close_7, alone_close, alone_close_all, asked_then_fired_0, asked_then_fired_5, fired_listed_late, fired_listed_late_partly,
                                                     counted_once_answered, counted_once_listed,
                                                     reduced_then_back_1, reduced_then_back_3, reduced_then_back_6, reduced_then_back_unanswered, whole_fired_unread, whole_fired_unlisted,
                                                     over_twice, misread_empty, misread_stop_kept, close_all_reduced_asked, close_all_then_fires, close_all_gone_once, close_all_gone_then_known, close_all_hand_once, took_none, took_flat, next_stop_at_once, next_stop_later, next_stop_unlisted,
                                                     old_stop_kept, old_stop_kept_late, old_stop_kept_unlisted, before_this_book, close_all_short_read, close_all_empty_read, larger_than_held, left_answered_late, left_lost_close, left_after_exit, left_whole,
                                                     gone_quiet, gone_paused, flatten, close_one, close_one_beside_rest, takeover)}}
    SCENARIOS.update({f"force_closed_{w}_{u}": lambda w=w, u=u: force_closed(w, u) for w in ("stepMarginClose", "unlisted") for u in (0, 4)})
    SCENARIOS["force_closed_part"] = force_closed_part
    SCENARIOS.update({k: lambda a=a: behind_list(*a) for k, a in BEHIND.items()})
    SCENARIOS["behind_list_gone"] = behind_list_gone
    SCENARIOS.update({k: lambda a=a: fired_then_short(*a) for k, a in FIRED_THEN_SHORT.items()})
    SCENARIOS.update({f"stops_unread_many_{n}": lambda n=n: stops_unread_many(n) for n in (1, 6, 8, 30, 70)})
    SCENARIOS.update({f"gone_unwritten{'_paused' * p}": lambda p=p: gone_unwritten(p) for p in (False, True)})
    SCENARIOS.update({f"larger_paused_{k}": lambda k=k: larger_paused(k) for k in ("wait", "signal", "again", "twice", "set", "dark", "tp", "alone", "out")})
    SCENARIOS.update({f"larger_by_user_{k}": lambda k=k: larger_by_user(k) for k in LARGER_BY_USER})
    SCENARIOS.update({f"move_after_gone_{k}": lambda k=k: move_after_gone(k) for k in ("fired", "late", "part", "taken_off", "between")})
    return {**SCENARIOS, **{f"isolated_{n}": lambda n=n: isolated(SCENARIOS[n]) for n in ISOLATED}, **{f"gone_entry_{k}": lambda k=k: gone_entry(k) for k in GONE},
                         **{f"limit_nameless_{k}": lambda k=k: limit_nameless(k) for k in ("rests", "answered", "named", "part", "unread", "filled_all", "theirs", "killed", "swept")}, "price_not_now": price_not_now, "price_not_now_alone": lambda: price_not_now(True), "cancelled_behind": cancelled_behind,
                         **{k: lambda a=a: close_behind(*a) for k, a in CLOSE_BEHIND.items()},
                         **{f"close_behind_{a}_10_{l}_taken": lambda a=a, l=l: close_behind(a, 10, l, True, True, True) for a in ("exit", "reduce", "all") for l in (1, 2, 3, 5, 20, 100)},
                         **{f"no_money_{k}": lambda k=k: no_money(k) for k in ("entry", "close", "stop")},
                         **{f"limit_lost{'_post' * p}_{k}": lambda n=n, p=p: limit_lost(n, p) for p in (False, True) for k, n in (("whole", 5), *((("rests", 0), ("some", 2)) if p else ()))},
                         **{f"unlisted_still_{a}_{m}": lambda a=a, m=m: unlisted_still(a, m) for a in ("exit", "all") for m in (1, 8)},
                         **{f"list_blank_{a}_{n}": lambda a=a, n=n: list_blank(a, n) for a in ("none", "exit", "reduce", "price", "all", "restart", "entry", "app", "halt") for n in (1, 2, 3, 5, 12, 40)},
                         **{f"lot_entry_{k}": lambda k=k: lot_entry(k) for k in ("BTCUSDT", "1000PEPEUSDT")}, **{f"lot_exit_{k}": lambda k=k: lot_exit(k) for k in ("chase", "hand", "all")},
                         "unlisted_held": unlisted_held, **{f"closed_by_hand_blind_{h}": lambda h=h: closed_by_hand_blind(h) for h in ("wait", "later", "again", "still", "at_once", "kept")}, "list_blank_busy": list_blank_busy, **{f"close_all_reads_again_{h}": lambda h=h: close_all_reads_again(h) for h in ("unsettled", "fires", "part", "after", "asked", "asked_press", "asked_fired", "asked_press_fired")}, **{f"list_lacks_{h}_{a}": lambda h=h, a=a: list_lacks(h, a) for h in ("other", "both", "dark", "both_dark", "then_both") for a in ("stay", "exit", "all")}, **{f"shown_waits_{h}_{t}": lambda h=h, t=t: shown_waits(h, t) for h in ("fired", "part") for t in (600, 300)}, **{f"by_the_agent_{w}{'_blank' * b}": lambda w=w, b=b: by_the_agent(w, b) for w, b in (("price", False), ("off", False), ("off", True))}, "by_the_agent_off_dark": lambda: by_the_agent("off", dark=True), "off_for_good": off_for_good, "off_for_good_alone": lambda: off_for_good(0), **{f"closed_as_told_{h}": lambda h=h: closed_as_told(h) for h in ("said", "dark", "blank", "blank_dark", "words_only")}, **{f"exit_leaves_{h}": lambda h=h: exit_leaves(h) for h in ("theirs", "short", "small", "listed", "unread", "unanswered")}, **{f"shown_{h}": lambda h=h: shown(h) for h in ("fired", "part", "by_hand", "all", "back")}, **{f"unlisted_long_{a}_{w}": lambda a=a, w=w: unlisted_long(a, w) for a in ("exit", "all") for w in ("lost", "blank", "gone", "unread", "blank_unread", "blind", "liquidated")},
                         "unlisted_still_all_beside": lambda: unlisted_still("all", 1, beside=True),
                         **{f"unlisted_over_{a}": lambda a=a: unlisted_still(a, 6, over=True) for a in ("exit", "all")},
                         **{f"close_first_off_{k}": lambda k=k: close_first_off(k) for k in ("exit", "reduce", "all", "alone", "refused")},
                         **{f"unsaid_stop_{k}": lambda k=k: unsaid_stop(k) for k in ("by_app", "never", "theirs_0", "soon", "at_once", "never_soon")},
                         **{f"went_unsaid_{w}_{h}": lambda w=w, h=h: went_unsaid(w, h) for w in ("off", "unlisted", "late", "unread") for h in ("exit", "reduce", "all")},
                         **{f"asked_keeps_stops_{a}": lambda a=a: asked_keeps_stops(a) for a in ("exit", "all")},
                         **{f"asked_unlisted_alone_{a}": lambda a=a: asked_unlisted_alone(a) for a in ("exit", "all")},
                         **{f"asked_then_known_in_time_{a}": lambda a=a: asked_then_known_in_time(a) for a in ("exit", "all")},
                         **{f"close_list_empties_{a}_{k}": lambda a=a, k=k: close_list_empties(a, k) for a in ("exit", "all") for k in range(2, 9)},
                         **{f"put_back_paused_{k}": lambda k=k: put_back_paused(k) for k in ("lost", "lost_there", "unlisted", "unknown", "unknown_part", "part", "part_larger", "part_larger_busy", "unsent", "unsent_unstamped")},
                         **{f"close_refused_paused_{k}": lambda k=k: close_refused_paused(k) for k in ("exit", "all", "busy", "late")},
                         **{f"close_refused_fired_{k}": lambda k=k: close_refused_fired(k) for k in (0, 25)},
                         **{f"close_refused_fired_exit_{k}": lambda k=k: close_refused_fired(k, 0, "exit") for k in (6, 15, 25)},
                         "close_refused_fired_part": lambda: close_refused_fired(6, 0, "part", 80), **{f"close_refused_fired_{h}_legs": lambda h=h: close_refused_fired(10, 0, h, 80) for h in ("all", "exit")},
                         **{f"close_bare_list_empties_{a}_{k}": lambda a=a, k=k: close_bare_list_empties(a, k) for a in ("exit",) for k in (1, 2, 3)},
                         **{f"close_one_of_two_{a}_{k}": lambda a=a, k=k: close_one_of_two(a, k) for a in ("exit", "all") for k in (3, 4, 5, 6)},
                         **{f"close_waits_{a}_{k}": lambda a=a, k=k: close_waits(a, k) for a in ("exit", "all") for k in (40, 140, 200)},
                         **{f"close_waits_over_{h}": lambda h=h: close_waits_over(h) for h in ("own", "dead", "another", "unstamped", "unread", "hangs")}, "missing_plain": missing_plain, "bars_far": bars_far,
                         **{f"close_refused_fired_before_{h}": lambda h=h: close_refused_fired_before(h) for h in ("all", "exit")},
                         **{f"close_refused_near_{h}_{p}": lambda h=h, p=p: close_refused_near(h, p) for h in ("all", "exit", "exit_paused") for p in (50500, 49900, 0, 1, 2)},
                         **{f"close_refused_back_{h}{'_again' * a}": lambda h=h, a=a: close_refused_back(h, a) for h in ("all", "exit") for a in (False, True)},
                         "close_refused_bars_late": close_refused_bars_late, **{f"close_refused_unwatched_{b}": lambda b=b: close_refused_unwatched(b) for b in (100, 400, None)}, **{f"close_refused_after_part_{k}": lambda k=k: close_refused_after_part(k) for k in ("far", "near")},
                         **{f"close_waits_again_{k}": lambda k=k: close_waits_again(k) for k in ("all", "exit")}, **{f"close_waits_again_{k}_long": lambda k=k: close_waits_again(k, True) for k in ("all", "exit")},
                         **{f"close_refused_polls_{px}": lambda px=px: close_refused_polls(px) for px in (50100, 0)}, "close_refused_polls_part": lambda: close_refused_polls(50100, 3),
                         **{f"reduce_stands_{k}": lambda k=k: reduce_stands(k) for k in ("plain", "refuses", "fires", "rounds")},
                         "reduce_nothing": reduce_nothing,
                         **{f"reduce_refused_{k}": lambda k=k: reduce_refused(k) for k in ("round", "paused", "busy", "part", "price", "dies", "dies_unread", "dies_unsent", "another", "again")},
                         **{f"reduce_fired_{k}_{lag}": lambda k=k, lag=lag: reduce_fired(k, lag) for k in (*range(10), "closed", "short") for lag in (0, 1, 5)}, "reduce_fired_unlisted": lambda: reduce_fired("closed", None),
                         **{f"reduce_again{'_part' * p}": lambda p=p: reduce_again(p) for p in (False, True)}, "reduce_two_positions": reduce_two_positions, "flat_book_stop": flat_book_stop,
                         **{f"close_refused_new_price_{h}_{t}": lambda h=h, t=t: close_refused_new_price(h, t) for h in ("live", "paused") for t in (0, 3)},
                         **{f"close_refused_fired_{k}_60": lambda k=k: close_refused_fired(k, 60) for k in (0, 2, 5)},
                         **{f"close_part_paused_{k}": lambda k=k: close_part_paused(k) for k in (3, 7)},
                         "close_part_paused_3_busy": lambda: close_part_paused(3, busy=True),
                         **{f"close_long_after_{k}": lambda k=k: close_long_after(k) for k in (60, 700)},
                         **{f"close_one_empty_read_{a}_{k}": lambda a=a, k=k: close_one_empty_read(a, k) for a in ("exit", "all") for k in range(2, 8)},
                         **{f"asked_unprompted_{k}": lambda k=k: asked_unprompted(k) for k in ("listed", "answered")},
                         **{f"exit_beside_rest_{k}": lambda k=k: exit_beside_rest(k) for k in ("signal", "unread", "unlisted", "all")},
                         **{f"listed_entry_{k}": lambda k=k: gone_entry(k, listed=True) for k in ("none", "restart", "buys", "sells", "leaves", "lost", "crossing")},
                         **{f"chase_settles_{k}": lambda k=k: chase_settles(k) for k in ("rests", "part", "part_late", "inside", "inside_part", "inside_late", "unread", "moved")}, **{f"settle_waits_{w}": lambda w=w: settle_waits(w) for w in ("never", "owed", "exit", "flip", "paused", "refused")}, **{f"settle_unread_{w}": lambda w=w: settle_unread(w) for w in ("stops", "round", "after")}, **{f"unlisted_{n}": lambda n=n: gone_listed(SCENARIOS[n]) for n in ("chase", "chase_unsaid", "behind", "limit_lost", "limit_lost_part", "parked")}, "missing_plain_other_venue": lambda: missing_plain(True)}


PARTS = 4


def run(path, part):
    """What tests/check_coinw_exec*.py are: every PARTS-th scenario from `part` on, in the order above, so that a new one is in one of them by itself."""
    every = scenarios()
    named = [a for a in sys.argv[1:] if not a.startswith("-")]
    if unknown := [a for a in named if a not in every]:
        print(f"no such scenario: {' '.join(unknown)}")
        return 2
    return main(path, every if named else {n: every[n] for n in list(every)[part::PARTS]}, LIMITS)
