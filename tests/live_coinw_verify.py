"""Live CoinW verification — a REAL account, run by hand by its owner. Not part of tests/_run_all.py.

Everything lib/order_coinw.py and lib/account_coinw.py say about an account comes from CoinW's docs. This runs C1–C12 of
the venue spec in order, prints before each step what it will send and what you do in the CoinW app, and waits for your
key: a bare Enter = do it, q = stop here (positions are still closed), anything else = skip it. Within a step the orders
go out by themselves, each printed first. C13 is a checklist to go through in the app.

    .venv/bin/python tests/live_coinw_verify.py --env ~/coinw.env                                  C1–C3, reads only
    .venv/bin/python tests/live_coinw_verify.py --env ~/coinw.env --trade --confirm 2027-01-05     + C4–C12, real orders
      [--only C4,C5]  [--symbol SOLUSDT|ETHUSDT]  [--readonly-env <a key without futures trading>]  [--log <file>]
      [--margin cross|isolated]  [--c5-log <the log of an earlier run>, more than once if need be: its closes by the API and in
      the app are not done again; with one by a stop as well C5 is not run at all, its verdict is taken from them]

Before you start: a futures account of its own with 50 to 100 USDT, nothing open in it, merged position layout, cross
margin. Then once more with isolated margin: --only C2,C4,C5,C7,C9,C15. The env file holds COINW_API_KEY / COINW_SECRET_KEY
(read + futures trading, NO withdrawal), mode 0600.

SAFETY. Only api.coinw.com, only the writes in WRITES; without --trade nothing but reads. Every entry order carries this
script's thirdOrderId prefix and is at most MAX_ORDER_USDT. SENDS says of each step how many entries it sends, how large, how
much it holds and has resting at once, and for how long: printed before it, and an entry past that is refused. A step over
its time is stopped like Ctrl-C. No step begins that could still run at the next funding settlement (but C8). The gate
(verified modes) is opened in this process only. Works in a scratch folder. Your key never reaches the screen or the log.
However it ends — q, Ctrl-C, out of time, a crash — it closes what it opened, no more than that, takes the stops off that are
still listed then (one that stays is named: take it off in the app), and reads the account back, and Ctrl-C
does nothing until that is done; one pressed while an order is on its way waits for the answer. Exit 0 = nothing left on
the account, 5 = something of this script's may be left (the END line says what: close it in the app), 4 = a position or
an order it did not make is there: left that alone, 6 = a crash, but nothing of this script's left (the END line names
anything else there). 3 = it stopped by itself, on purpose (the STOP line says why; not a crash). Look at the app at the end, whatever it says.
Killed outright, or the Mac asleep or offline, it closes nothing and there is no stop: run it under `caffeinate -i`, with
the CoinW app open on your phone. C6 and later do not run until C5 was conclusive. C14 (taking a stop off) comes before C5:
when nothing takes one off, the run ends there. C15 (a stop larger than the position) comes after C11.
"""
import argparse
import hashlib
import json
import os
import re
import signal
import stat
import sys
import tempfile
import time
import uuid
from collections import namedtuple
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HOST = "api.coinw.com"
PREFIX = "cwv"
CANDIDATES = ("SOLUSDT", "ETHUSDT")   # one BTC contract is ~47 USDT
MAX_ORDER_USDT, MAX_HELD = 15.0, 5
LIB_OFF = 0.002                    # a tick or two; the prices C9 asks for are 1% apart
NEAR = 0.9997                      # a stop that is to fire: this much of the mark
POOR_USDT = 5.0                    # C12: with no more than this free, one contract at 1x cannot be paid for
CLEANUP_S, BLIND_S = 180, 90       # closing at the end; reads failing for BLIND_S = close by the last ids seen
BEFORE_SETTLE_S = 120              # everything is closed that long before a funding settlement
WATCH_S = 25                       # C15: looked at for this long after the mark was first under the stop
UNSURE_S = 30                      # what was sent shows on the account by then, or is taken not to have happened
ORDER, POSITIONS, BATCH = "/v1/perpum/order", "/v1/perpum/positions", "/v1/perpum/batchOrders"
ADD_TPSL, UPDATE_TPSL = "/v1/perpum/addTpsl", "/v1/perpum/updateTpsl"
WRITES = {("POST", ORDER), ("DELETE", ORDER), ("DELETE", POSITIONS), ("DELETE", BATCH), ("POST", ADD_TPSL),
          ("POST", UPDATE_TPSL)}
SIGNALS = (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", None), getattr(signal, "SIGALRM", None))   # the last: Run.clock
SPOT_READS = {"returnCompleteBalances", "returnDepositsWithdrawals"}
READS, TRADES = ("C1", "C2", "C3"), ("C4", "C14", "C5", "C9", "C6", "C7", "C8", "C10", "C11", "C15", "C12")
AFTER_C5 = TRADES[3:]
# what a step sends by itself, at most: entries; contracts in the largest; contracts held at once; orders resting at once,
# stops and what it asks you to place included; minutes; the entries and the rest in words
Step = namedtuple("Step", "entries most held rests minutes buys then")
SENDS = {
    "C4": Step(2, 1, 2, 0, 5, "市價買 1 張，送兩次；第二次用同一個編號，看會不會重複成交", "做完市價平掉"),
    "C14": Step(1, 2, 2, 1, 8, "市價買 2 張", "掛一張低 10% 的停損，用幾種寫法試著撤掉它、改它，每次都看清單；最後市價平掉。都撤不掉時會請你在 App 撤那一張，撤得掉就不用你做事"),
    "C5": Step(3, 2, 5, 1, 14, "市價買 5 張，分三張單", "市價平 2 張；掛 1 張的停損等它觸發，沒觸發就每分鐘重掛，最多掛 6 次；最後市價平掉剩下的。中間要你在 App 平 1 張"),
    "C9": Step(6, 2, 3, 3, 20, "市價買 3 張、分兩張單；平光後買 2 張、再買 1 張；最後兩輪，各買 2 張",
               "掛停損停利、改價格和張數、撤掉，讓停損真的觸發三次，掛一張高 3% 的限價平倉；每輪結束市價平掉、撤掉剩下的。中間要你在 App 加一張停損、改一張停損"),
    "C6": Step(6, 2, 4, 0, 10, "市價買 3、4、3 張，做三輪，每輪分兩張單", "每輪市價平 2 張，有一輪故意不送出；每輪結束市價平掉剩下的。後兩輪要你在 App 平 1 張、2 張"),
    "C7": Step(6, 1, 4, 1, 6, "市價買 1 張、市價賣 1 張（做空）、換槓桿買 1 張、換保證金模式買 1 張、低 4% 掛一張 1 張的觸發買單；全部平掉後再市價買 1 張",
               "撤掉觸發單，市價平掉全部"),
    "C8": Step(25, 2, 7, 5, 36, "市價買 3 張、分兩張單，低 3% 掛兩張各 1 張的限價買單；結算前 5 秒到後 90 秒，每 5 秒市價買 1 張",
               "掛停損；每 5 秒市價平 1 張、掛 1 張停損；撤掉限價單，最後市價平掉全部。這一步按了 Enter 就不再問"),
    "C10": Step(6, 1, 2, 1, 9, "限價買 1 張（低 3% 與高 0.2%，只掛不吃單），市價買 1 張兩次，低 3% 限價買 1 張兩次；有兩張故意不送出，兩張丟掉回應", "撤掉限價單，市價平掉成交的"),
    "C11": Step(4, 2, 3, 1, 6, "市價買 2 張；你切成分倉後，再市價買 1 張，送兩次；另有一張 1 張的，Blave 應該自己擋下", "市價平掉全部。中間要你在 App 掛一張限價平倉、之後撤掉，再切換倉位模式"),
    "C15": Step(4, 2, 3, 1, 9, "市價買 3 張、分兩張單；停損沒等到價格就平光重來，最多兩輪",
                "掛一張 3 張的停損，再市價平 1 張，看停損比部位大時觸發會怎樣；每輪結束市價平掉、撤掉剩下的。不用你在 App 做事"),
    "C12": Step(4, 1, 1, 1, 6, "先確認可用餘額在 5 USDT 以下，再用 1 倍市價買 1 張；0 張一次；1 張的限價買單，價格高 20%、低 20% 各一次", "撤掉限價單，有成交就市價平掉"),
}

MOST = max(s.most for s in SENDS.values())


# ways to take a stop off, the one that did first (2026-12-26): (method, path, body of its id)
WAYS_OFF = (("DELETE order", "DELETE", ORDER, lambda i: {"id": i}),
            ("the docs' (batchOrders, posType stopProfitLoss)", "DELETE", BATCH, lambda i: {"posType": "stopProfitLoss", "sourceIds": [i]}),
            ("batchOrders without posType", "DELETE", BATCH, lambda i: {"sourceIds": [i]}))


class Quit(Exception):
    pass


class NotAlone(Quit):
    """Something on the account that this script did not put there."""


def refusal(method, url, body, usdt_of, trade=True):
    """Why this request may not leave, or None. usdt_of(instrument, contracts); trade = run with --trade."""
    u = urlsplit(url)
    if u.hostname != HOST:
        return f"host {u.hostname}"
    if u.path == "/api/v1/private":
        return None if parse_qs(u.query).get("command", [""])[0] in SPOT_READS else "a spot command this script does not send"
    if method == "GET":
        return None
    if not trade:
        return f"{method} {u.path} without --trade"
    if (method, u.path) not in WRITES:
        return f"{method} {u.path} is not one this script sends"
    if (method, u.path) != ("POST", ORDER):
        return None
    if not str(body.get("thirdOrderId") or "").startswith(PREFIX):
        return "an entry without this script's id"
    if f"{body.get('instrument')}USDT" not in CANDIDATES or body.get("quantityUnit") != 1:
        return "an entry on another contract, or not in contracts"
    try:
        usdt = usdt_of(body["instrument"], int(body["quantity"]))
    except Exception as e:
        return f"its size cannot be read ({e})"
    return None if usdt <= MAX_ORDER_USDT else f"{usdt:.2f} USDT is over {MAX_ORDER_USDT}"


def moved(before, after, pid, n):
    """closedPiece and currentPiece both moved by n between two raw position lists. None = the position is gone."""
    a, b = (next((r for r in rows if str(r.get("id")) == str(pid)), None) for rows in (before, after))
    if a is None or b is None:
        return None
    return (int(float(b["closedPiece"])) - int(float(a["closedPiece"])) == n
            and int(float(a["currentPiece"])) - int(float(b["currentPiece"])) == n)


def c5_verdict(closes):
    """closes = [{'how','id' (ours only),'moved','events','orders'}]. (not_filled, filled, reasons): which of
    lib/order_coinw's JUDGE_NOT_FILLED / JUDGE_FILLED these closes support."""
    why = []
    for c in closes:
        if c["moved"] is None:
            why.append(f"{c['how']}: the whole position went with it, so its closedPiece could not be seen — measure it again with some left")
        elif c["moved"] is not True:
            why.append(f"{c['how']}: closedPiece did not move with it ({c['moved']})")
    not_filled = bool(closes) and not why and {c["how"] for c in closes} >= {"api", "app", "stop"}
    if not not_filled and not why:
        why.append("not all three kinds of close were seen (api, app, stop)")
    filled, api = not_filled, [c for c in closes if c["how"] == "api"]
    for c in closes:
        ids = {str(r.get("orderId")) for r in c["events"]}, {str(r.get("id")) for r in c["orders"]}
        if ids[0] == ids[1] and len(ids[0]) > 1:
            filled = False
            why.append(f"{c['how']}: {len(ids[0])} orders closed something where one was meant to {sorted(ids[0])}")
        elif len(ids[0]) != 1 or ids[0] != ids[1]:
            filled = False
            why.append(f"{c['how']}: positions/history and orders/history do not name one and the same order {ids}")
    for c in api:
        if {str(c["id"])} != {str(r.get("orderId")) for r in c["events"]}:
            filled = False
            why.append(f"the id a close is answered with ({c['id']}) is not the one listed")
        if {str(r.get("source")).lower() for r in c["orders"]} != {"api"}:
            filled = False
            why.append("our close is not listed as source api")
    for c in closes:
        if c["how"] == "app" and "api" in {str(r.get("source")).lower() for r in c["orders"]}:
            filled = False
            why.append("a close made in the app is listed as source api too")
        if c["how"] == "stop" and "manual" in {str(r.get("liquidateBy")).lower() for r in c["orders"] + c["events"]}:
            filled = False
            why.append("a stop's close is listed as manual")
    return not_filled, filled, why


# C5 with --c5-log
C5_STOP_ONLY = Step(1, 2, 2, 1, 9, "市價買 2 張", "掛 1 張的停損等它觸發，沒觸發就每分鐘重掛，最多掛 6 次；最後市價平掉剩下的。不用你在 App 做事")


def standing(stops):
    """Of the raw rows of TPSL, those that can still fire: triggerStatus 1 = triggered, 2 = cancelled."""
    return [s for s in stops if str(s.get("triggerStatus")) not in ("1", "2")]


def earlier_closes(paths):
    """C5's closes out of earlier runs' logs, each seen on the position: ({"api" | "app" | "stop": the close}, the last one of a
    kind; why these logs cannot be used, or None). A kind that is missing = not there. One close that closedPiece did not move
    with is enough against all the others."""
    out, bad = {}, None
    for path in paths:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"\d\d:\d\d:\d\d \[C5 (api|app|stop)\] (\{.*)$", line.strip())
                if not m:
                    continue
                try:
                    c = json.loads(m[2])
                    whole = isinstance(c["events"], list) and isinstance(c["orders"], list) and "moved" in c
                except (ValueError, KeyError, TypeError):
                    whole = False
                if not whole:
                    bad = bad or f"{os.path.basename(path)} 裡 C5 {m[1]} 那一行不完整，不能用"
                elif c["moved"] is False:
                    bad = f"{os.path.basename(path)} 裡 C5 {m[1]} 那次平倉，部位的已平張數沒有跟著變，後面的判斷不成立"
                elif c["moved"] is True and c["events"] and c["orders"]:
                    out[m[1]] = c
    return out, bad


def earlier_positions(paths):
    """The ids of the positions earlier runs' C5 had."""
    out = set()
    for path in paths:
        with open(path, encoding="utf-8") as f:
            out |= {i for line in f if "[C5 " in line for i in re.findall(r'"openId": "?(\d+)', line)}
    return sorted(out)


def load_env(path):
    if os.name == "posix" and os.stat(path).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        sys.exit(f"{path} is readable by others — chmod 600 it first")
    env = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            k, sep, v = line.strip().partition("=")
            if sep and k in ("COINW_API_KEY", "COINW_SECRET_KEY"):
                env[k] = v.strip().strip("'\"")
    if len(env) != 2 or not all(env.values()):
        sys.exit("COINW_API_KEY / COINW_SECRET_KEY missing from the env file")
    return env


class Run:
    def __init__(self, a):
        self.env, self.trade = load_env(os.path.abspath(a.env)), a.trade
        self.other = load_env(os.path.abspath(a.readonly_env)) if a.readonly_env else None
        self.secrets = [*self.env.values(), *(self.other or {}).values()]
        path = os.path.abspath(a.log or os.path.expanduser(f"~/coinw-verify-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.log"))
        self.log = os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8")
        print(f"log: {path}", flush=True)
        os.chdir(tempfile.mkdtemp(prefix="coinw-live-"))
        import requests
        from lib import account_coinw, order_coinw
        self.requests, self.acct, self.order = requests, account_coinw, order_coinw
        account_coinw.VERIFIED_MODES = frozenset({account_coinw.CROSS, account_coinw.ISOLATED})   # this process only
        self.drop, self.facts, self.status, self.at_risk, self.seen = None, {}, 0, False, set()
        self.last, self.settle_at, self.want = [], a.settle_at, a.margin
        (self.had, self.bad_log), self.old_pids = earlier_closes(a.c5_log), earlier_positions(a.c5_log)
        self.step, self.bought, self.bare = None, 0, set()   # the step under way, its entries so far; positions gone with no stop listed
        self.off_by, self.ends = WAYS_OFF[0], None   # what takes a stop off (C14 finds out); why the run ends after this step
        self.stop_pids, self.stop_ids = set(), set()   # positions a stop was sent for; ids seen in the lists of stops
        # stops it sent and their ids: a listed one of the same position, size and prices is its own, and any it changed by id
        self.stops_sent, self.own_stops = set(), set()
        # whose is what: contracts this script opened, by position; sent and not seen yet, by side; its resting orders
        self.ours, self.coming, self.resting, self.lost, self.watching = {}, {"long": 0, "short": 0}, {}, [], False
        # closes it sent, by position: taken by CoinW, and [contracts, when] of those whose answer is not known
        self.closed, self.unsure, self.read_at = {}, {}, 0.0
        # its entries' own ids, and orders listed with one; one that may still show up is waited for until `due`
        self.cids, self.known, self.absent, self.due = set(), set(), set(), 0.0
        self.on_wire, self.stopped, self.one, self.timed_out = False, None, None, False
        self.allowed, self.let = 0, None   # contracts looked at and not sent yet (room), and the last entry's id
        self.wrap()
        self.sym = None

    # ── transport, screen, log ──
    def wrap(self):
        real = self.requests.adapters.HTTPAdapter.send

        def send(adapter, req, **kw):
            path, body = urlsplit(req.url).path, json.loads(req.body or b"{}") if req.method != "GET" else {}
            why = refusal(req.method, req.url, body, self.usdt, self.trade)
            if why:
                raise RuntimeError(f"refused before sending: {why}")
            if (req.method, path) not in WRITES:
                return real(adapter, req, **kw)
            if (req.method, path) == ("POST", ORDER) and self.step and (self.bought >= self.step.entries or int(body["quantity"]) > self.step.most):
                raise RuntimeError(f"refused before sending: more, or larger, than this step said ({self.bought} sent of {self.step.entries}, "
                                   f"{body['quantity']} contracts, at most {self.step.most})")
            if (req.method, path) == ("POST", ORDER) and self.step:
                n, cid = int(body["quantity"]), str(body.get("thirdOrderId"))
                if n > self.allowed and cid != self.let:   # the same one again: the lib's own second try
                    raise RuntimeError(f"refused before sending: whether {n} more fit was not looked at first")
                if n <= self.allowed:
                    self.allowed, self.let = self.allowed - n, cid
            drop = self.drop[1] if self.drop and self.drop[0] == (req.method, path) else None
            if drop:
                self.drop = None
            self.tell(req.method, path, body, drop)
            if drop != "before":
                if (req.method, path) == ("POST", ORDER):
                    self.at_risk = True
                self.on_wire, got = True, None
                try:
                    got = real(adapter, req, **kw)
                finally:   # Ctrl-C too: it may have reached CoinW
                    self.sent(req.method, path, body, None if drop else got)
                    self.on_wire = False
                    if self.stopped:   # in place of a timeout too: that one would only end this order
                        raise KeyboardInterrupt(f"signal {self.stopped}")
            if drop:
                raise self.requests.exceptions.ReadTimeout("the answer was thrown away by this script")
            return got
        self.requests.adapters.HTTPAdapter.send = send

    def tell(self, method, path, b, drop):
        """The line on the screen before anything that changes the account. Never stops a send."""
        try:
            side = {"long": "多單", "short": "空單"}
            size = lambda n: f"{n} 張 {b.get('instrument') or self.v}" + (f"（約 {int(n) * self.one:.0f} USDT）" if self.one else "")   # noqa: E731
            if (method, path) == ("POST", ORDER):
                how = {"execute": "市價", "planTrigger": f"觸發價 {b.get('triggerPrice')} "}.get(b["positionType"], f"限價 {b.get('openPrice')} ")
                line = f"{how}開{side[b['direction']]} {size(b['quantity'])}，{b.get('leverage')} 倍"
            elif (method, path) == ("DELETE", POSITIONS):
                p = next((p for p in self.last if str(p["id"]) == str(b.get("id"))), {})
                line = (f"掛限價 {b.get('orderPrice')} " if b.get("positionType") != "execute" else "市價") + f"平{side.get(str(p.get('direction')).lower(), '倉')} {size(b.get('closeNum'))}"
            elif path in (ADD_TPSL, UPDATE_TPSL):
                what = "、".join(f"{k} {b[v]}" for k, v in (("停損", "stopLossPrice"), ("停利", "stopProfitPrice")) if b.get(v))
                line = f"{'掛' if path == ADD_TPSL else '改'}{what}，{b.get('closePiece')} 張"
            else:
                line = f"撤掉{'掛單' if path == ORDER and str(b.get('id')) not in self.stop_ids else '停損停利'} {b.get('id') or b.get('sourceIds')}"
            self.say("故意不送出" if drop == "before" else "送出", line + ("（回應會故意丟掉）" if drop == "after" else ""))
        except Exception:
            self.say("送出", f"{method} {path}")

    def sent(self, method, path, body, answer):
        """Noted as this script's own, unless CoinW said no. answer = None: not known, so it may be there."""
        if path == ADD_TPSL:
            self.stops_sent.add(self.stop_like(body.get("id"), body))
        if path == UPDATE_TPSL:
            self.own_stops.add(str(body.get("id")))
        if path == ADD_TPSL:
            self.stop_pids.add(str(body.get("id")))
            self.bare.discard(str(body.get("id")))
        if (method, path) == ("DELETE", BATCH) or path in (ADD_TPSL, UPDATE_TPSL):   # the lib's too
            try:
                self.say("CoinW 回", "沒有收到回應" if answer is None else f"HTTP {answer.status_code} {answer.text[:300]}")
            except Exception:
                pass
        try:
            got = answer.json() if answer is not None and answer.status_code < 500 else {"code": 500}
            code, data = str(got.get("code")), got.get("data")
        except Exception:
            code, data = "500", None
        oid = data.get("value") if isinstance(data, dict) else data
        if (method, path) == ("DELETE", ORDER) and code == "0":
            self.resting.pop(str(body.get("id")), None)
        if code not in ("0", "1", "429", "500"):
            return
        if (method, path) == ("POST", ORDER):
            self.bought += code != "429"
            side, n = body["direction"], int(body["quantity"])
            self.cids.add(str(body.get("thirdOrderId")))
            self.due = time.time() + UNSURE_S
            if body["positionType"] == "execute":
                self.coming[side] += n
            elif code == "0" and oid:
                self.resting[str(oid)] = (side, n, float(body["openPrice"]))
            else:
                self.lost.append((side, n, float(body["openPrice"])))
        elif (method, path) == ("DELETE", POSITIONS) and body.get("positionType") == "execute":
            pid, n = str(body["id"]), int(body["closeNum"])
            if code == "0":
                self.closed[pid] = self.closed.get(pid, 0) + n
            else:
                self.unsure.setdefault(pid, []).append((n, time.time()))
        elif (method, path) == ("DELETE", POSITIONS) and code == "0" and oid:
            self.resting[str(oid)] = (None, int(body["closeNum"]), float(body["orderPrice"]))   # a resting close opens nothing

    @staticmethod
    def stop_like(pid, s):
        return (str(pid), int(float(s.get("closePiece") or 0)), float(s.get("stopLossPrice") or 0), float(s.get("stopProfitPrice") or 0))

    def open_orders(self):
        """Raw resting orders, or None when one list was not read: on every contract (these carry thirdOrderId), then all
        kinds on this one."""
        out, here = {}, {}
        for path, kind in ((ORDER, "plan"), (ORDER, "execute"), *(("/v1/perpum/orders/open", k) for k in ("plan", "planTrigger", "execute"))):
            got = self.raw("GET", path, {"positionType": kind} if path == ORDER else {"instrument": self.v, "positionType": kind, "page": 1, "pageSize": 50})
            data = got["body"].get("data")
            rows = data if path == ORDER else data.get("rows") if isinstance(data, dict) else None
            if str(got["code"]) != "0" or not isinstance(rows, list):
                return None   # code 0 without data is how CoinW answers a parameter it does not know: not "none"
            out.update({str(o.get("id")): o for o in rows})
            self.known |= {str(o.get("id")) for o in rows if str(o.get("thirdOrderId") or "") in self.cids}
            if path != ORDER:
                here.update({str(o.get("id")): o for o in rows})
        # one whose answer was lost, or that is listed under another id than it was answered with: by what was sent
        for own in [(None, w) for w in self.lost] + [(k, w) for k, w in self.resting.items() if k not in out]:
            for oid, o in here.items():
                if oid not in self.resting and self.same(o, own[1]):
                    self.resting[oid] = own[1]
                    if own[0] is None:
                        self.lost.remove(own[1])
                    else:
                        del self.resting[own[0]]
                        self.facts["a resting order is listed under the id it was answered with"] = False
                    break
        return list(out.values())

    @staticmethod
    def same(o, sent):
        side, n, price = sent
        return (int(float(o.get("totalPiece") or 0)), float(o.get("orderPrice") or 0)) == (n, price) and side in (None, str(o.get("direction")).lower())

    def mine(self, o):
        return str(o.get("id")) in self.resting or str(o.get("id")) in self.known

    def awaited(self, orders):
        """What was sent and may still show up as a position, in one line each; [] once `due` has passed."""
        up = {str(o.get("id")) for o in orders or ()}
        gone = {k for k, (side, n, _) in self.resting.items() if side and n and k not in up} if orders is not None else set()
        if gone - self.absent:   # filled, or taken off by CoinW: a fill shows later
            self.absent |= gone
            self.due = max(self.due, time.time() + UNSURE_S)
        if time.time() >= self.due:
            return []
        return self.unseen() + [f"order {k}" for k in gone]

    def unseen(self):
        return [f"{side} {n}" for side, n in self.coming.items() if n] + [f"{side} {n} at {price}" for side, n, price in self.lost]

    def claim(self, rows):
        """Counts what of these positions this script opened. By everything a position ever had (what is there and what
        has closed): it only grows by an entry, and one this script did not send is not its own."""
        for p in rows:
            pid, side = str(p["id"]), str(p["direction"]).lower()
            more = self.ever(p) - self.ours.get(pid, 0)
            took = min(more, self.coming[side])
            if took > 0:
                self.coming[side] -= took
                more -= took
            if more > 0 and self.resting:
                listed = self.open_orders()
                up = None if listed is None else {str(o.get("id")) for o in listed}
                for oid, (s, n, _) in list(self.resting.items()):   # one that is not resting any more has filled
                    if s == side and n and more > 0 and (up is None or oid not in up):
                        del self.resting[oid]
                        more -= min(n, more)
            for own in [w for w in self.lost if w[0] == side]:
                if more > 0:
                    self.lost.remove(own)
                    more -= min(own[1], more)
            self.ours[pid] = max(self.ours.get(pid, 0), self.ever(p) - max(0, more))

    @staticmethod
    def ever(p):
        return int(float(p["currentPiece"])) + int(float(p.get("closedPiece") or 0))

    def left(self, p):
        """Contracts of this position that are this script's and still there, as CoinW lists it."""
        return max(0, min(int(float(p["currentPiece"])), self.ours.get(str(p["id"]), 0) - int(float(p.get("closedPiece") or 0))))

    def own(self, p):
        """… and still to close. A close it sent counts at once: on a list
        that is old, or not read any more, it would be sent again, for contracts of the user's."""
        pid = str(p["id"])
        gone = self.closed.get(pid, 0) + sum(n for n, at in self.unsure.get(pid, ()) if self.read_at < at + UNSURE_S)
        return max(0, min(self.left(p), self.ours.get(pid, 0) - gone))

    def theirs(self, rows, orders=()):
        """What is there and is not this script's, in one line each."""
        return [f"{p.get('instrument')} {p.get('direction')} {min(int(float(p['currentPiece'])), self.ever(p) - self.ours.get(str(p['id']), 0))} contract(s)" for p in rows
                if self.ever(p) > self.ours.get(str(p["id"]), 0)] + [
            f"{o.get('instrument')} order {o.get('id')}: {o.get('direction')} {o.get('totalPiece')} at {o.get('orderPrice')}" for o in orders or () if not self.mine(o)]

    def alone(self):
        """Before each step: nothing on the account but this script's. A list that cannot be read stops nothing here."""
        orders = self.open_orders()
        found = self.theirs(self.rows(), orders)
        if found:
            raise NotAlone("; ".join(found))

    def say(self, tag, x):
        if isinstance(x, dict):
            x = {" ".join(k) if isinstance(k, tuple) else k: v for k, v in x.items()}
        s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
        for v in self.secrets:
            s = s.replace(v, "***")
        self.log.write(f"{datetime.now(timezone.utc):%H:%M:%S} [{tag}] {s}\n")
        self.log.flush()
        try:
            print(f"[{tag}] {s}", flush=True)
        except OSError:
            pass   # a dead terminal must not stop the clean-up
        return x

    def ask(self, tag, text):
        """Your answer, logged. q raises Quit. `tag` names the question (tests/check_coinw_live_script.py answers by it)."""
        out = input(f"\n>>> ({tag}) {text}\n    ").strip()
        self.say(f"you, {tag}", out or "(Enter)")
        if out.lower() == "q":
            raise Quit(tag)
        return out

    def done(self, tag, text):
        """Something for you to do in the app. Orders follow, so only a bare Enter goes on."""
        if self.ask(tag, text + "（做好按 Enter；打別的字，這一步就停）"):
            raise RuntimeError("沒有按空白的 Enter，這一步停在這裡")

    def attempt(self, tag, fn):
        try:
            return self.say(tag, fn())
        except Quit:
            raise
        except Exception as e:
            self.say(tag, {"error": f"{type(e).__name__}: {e}", "code": getattr(e, "code", None), "class": self.acct.classify(e)})
            return None

    def raw(self, method, path, params=None, env=None):
        """{'http','code','body'} exactly as CoinW answered; nothing of the lib's reading in between."""
        try:
            r = self.acct.send(env or self.env, method, path, params or {}, timeout=15)
            try:
                b = r.json()
            except ValueError:
                b = {"not json": r.text[:300]}
            return {"http": r.status_code, "code": b.get("code"), "body": b}
        except Exception as e:
            return {"error": f"{type(e).__name__}: {e}", "code": None, "body": {}}

    # ── what is on the account ──
    def usdt(self, vsym, n):
        return n * float(self.acct.lot(vsym)) * self.order.get_mark_price(self.env, f"{vsym}USDT")

    def rows(self, sym=None):
        """Raw position rows. An answer that is not a list raises: it does not prove the account is flat."""
        r = self.raw("GET", "/v1/perpum/positions/all")
        data = r["body"].get("data")
        if str(r["code"]) != "0" or not (isinstance(data, list) or data is None):
            raise RuntimeError(f"positions unreadable: {str(r)[:200]}")
        self.read_at = time.time()
        if data is None:
            self.facts["positions/all when empty"] = "data: null (the lib refuses to read that as flat)"
        out = [p for p in data or [] if int(float(p.get("currentPiece") or 0))
               and (sym is None or str(p.get("instrument")).upper() == sym)]
        if sym is None or sym == self.v:
            self.claim([p for p in out if str(p.get("instrument")).upper() == self.v])
            self.last = [p for p in out if str(p.get("instrument")).upper() == self.v]
            if self.watching and (found := self.theirs(out)):
                raise NotAlone("; ".join(found))
        return out

    def held(self):
        return {(str(p["direction"]).lower(), str(p["id"])): int(float(p["currentPiece"])) for p in self.rows(self.v)}

    def cid(self):
        return PREFIX + uuid.uuid4().hex[:20]

    def body(self, direction, n, kind="execute", price=None, **over):
        _, model, _ = self.terms
        b = {"instrument": self.v, "direction": direction, "leverage": self.terms[0], "quantityUnit": 1, "quantity": str(n),
             "positionModel": model, "positionType": kind, "thirdOrderId": self.cid()}
        if price is not None:
            b["openPrice"] = price
        return {**b, **over}

    def fits(self, n):
        """n more contracts are within what the step said it holds, by the account as it is now."""
        return sum(self.held().values()) + sum(self.coming.values()) + n <= min(MAX_HELD, self.step.held)

    def room(self, n):
        """Asked before every entry, the lib's too: without it none leaves (wrap)."""
        self.allowed = 0
        if not self.fits(n):
            raise RuntimeError(f"more than {min(MAX_HELD, self.step.held)} contracts would be open")
        self.allowed = n

    def entry(self, tag, body):
        """One raw entry, within what the step said it holds. What CoinW answered, logged."""
        self.room(int(body["quantity"]))
        return self.say(tag, self.raw("POST", ORDER, body))

    def resting_entry(self, tag, body):
        """One that is to rest far away: counted with the orders the step said would, not with what it holds."""
        self.allowed = int(body["quantity"])
        return self.say(tag, self.raw("POST", ORDER, body))

    def enter(self, n, direction="long"):
        """n contracts through the lib, within what the step said it holds."""
        self.room(n)
        out, most = None, self.step.most
        while n > 0:
            out = self.order.place_market_order(self.env, self.sym, direction, min(n, most) * self.lot, client_order_id=self.cid())
            n -= most
        return out

    def lib_close(self, n, direction="long"):
        return self.order.close_position_partial(self.env, self.sym, direction, n * self.lot)

    def px(self, x):
        return self.order.format_price(self.env, self.sym, x) if x else x

    def mark(self):
        return self.order.get_mark_price(self.env, self.sym)

    def stop_rows(self, pid):
        """The stops of a position that can still fire."""
        return standing(self.stop_list(pid))

    def stop_list(self, pid):
        """All the raw rows CoinW lists for it, ended ones too; asked up to three times. null is taken for "none", so the run
        goes on, and written down. The lib still refuses a null."""
        for wait in (2, 5, 0):
            got = self.raw("GET", "/v1/perpum/TPSL", {"stopFrom": 2, "openId": pid})
            data = got["body"].get("data", "no data")
            if str(got["code"]) == "0" and (data is None or isinstance(data, list)):
                break
            time.sleep(wait)
        else:
            self.facts["TPSL answered without a list"] = str(got)[:200]
            raise RuntimeError(f"the stops cannot be read: {str(got)[:200]}")
        if not data:
            self.facts["TPSL when empty"] = "data: null (the lib refuses to read that as none)" if data is None else "[]"
        self.stop_ids |= {str(s.get("id")) for s in data or []}
        self.own_stops |= {str(s.get("id")) for s in data or [] if self.stop_like(pid, s) in self.stops_sent}
        return data or []

    def take_off(self, tag, pid, sid, way=None):
        """One stop off, by `way`: what CoinW answered and the list after it, both logged as they came. True = it is not listed any more, or as ended."""
        name, method, path, body = way or self.off_by
        self.say(f"{tag}: take {sid} off by {name}", self.raw(method, path, body(sid)))
        t = time.time()
        for wait in (1, 2, 4, 8, 15, 30):   # long enough that a slow way is not taken for the next one's doing
            time.sleep(wait)
            listed = self.stop_list(pid)
            off = sid not in {str(s["id"]) for s in standing(listed)}
            if off:
                self.off_as = next((f"listed as triggerStatus {s.get('triggerStatus')}" for s in listed if str(s["id"]) == sid), "gone from the list")
                break
        self.say(f"{tag}: the list after it, {time.time() - t:.0f} s (triggerStatus 0 stands, 1 fired, 2 cancelled)", listed)
        return off

    def put_stop(self, tag, pid, n, price):
        """One stop-loss of n contracts, raw. The id it is listed under; None = not listed, or not told apart."""
        before = {str(s["id"]) for s in self.stop_list(pid)}
        self.stop_code = str(self.say(f"{tag} stop of {n} at {price}", self.raw("POST", ADD_TPSL, {
            "id": int(pid), "instrument": self.v, "priceType": 3, "stopFrom": 2, "stopType": 1, "closePiece": n, "stopLossPrice": price}))["code"])
        for wait in (1, 2, 4):
            time.sleep(wait)
            new = [str(s["id"]) for s in self.stop_list(pid) if str(s["id"]) not in before]
            if new:
                break
        if len(new) == 1:
            return new[0]
        self.say(f"{tag}: the stop just placed is not listed as one new row", new)
        return None   # it may stand all the same: whoever asked places no other

    def history(self, pid, since_ms):
        """The raw closing rows of this position since then that no earlier call returned, from the three lists, waited
        for up to 20 s."""
        out = {}
        for _ in range(10):
            for name, path in (("events", "/v1/perpum/positions/history"), ("orders", "/v1/perpum/orders/history"),
                               ("deals", "/v1/perpum/orders/deals")):
                got = self.raw("GET", path, {"instrument": self.v, "page": 1, "pageSize": 50})["body"].get("data") or {}
                out[name] = [r for r in got.get("rows") or [] if str(r.get("openId")) == str(pid)
                             and int(float(r.get("createdDate") or r.get("tradeStartDate") or 0)) >= since_ms
                             and str(r.get("status")).lower() == "close" and (name, self.row_id(name, r)) not in self.seen]
                out[name + " total"] = got.get("total")
            if out["events"] and out["orders"]:
                break
            time.sleep(2)
        self.seen |= {(name, self.row_id(name, r)) for name in ("events", "orders", "deals") for r in out[name]}
        return out

    @staticmethod
    def row_id(name, r):
        return str(r.get("orderId") if name == "events" else r.get("id"))

    def flat(self, label):
        """Cancel this script's resting orders and close what it opened; what is left of that ("positions", "orders") and what
        is not its own ("yours": left alone). Goes on past a read that fails, for longer than a settlement. Reads failing for
        BLIND_S: the last positions seen are closed by their ids, as many contracts as were this script's then."""
        watched, self.watching = self.watching, False
        end, blind, told = time.time() + CLEANUP_S, None, False
        while self.v:
            orders = self.cancel_resting(label)
            try:
                left, blind = self.rows(self.v), None
            except Exception as e:
                blind = blind or time.time()
                self.say(f"{label}: positions not read, trying again", str(e)[:200])
                left = self.last if time.time() - blind >= BLIND_S else []
            left = [p for p in left if self.left(p)]
            for p in left:
                if n := self.own(p):
                    self.say(f"{label}: close {n} of {p['id']}", self.raw("DELETE", POSITIONS, {"id": str(p["id"]), "positionType": "execute", "closeNum": n}))
            wait = self.awaited(orders)
            if (not left and blind is None and orders is not None and not any(map(self.mine, orders)) and not wait) or time.time() >= end:
                break
            if wait and not left and not told:
                told = True
                self.say(f"{label}: 有單子送出了還沒看到，最多再等 {UNSURE_S} 秒", wait)
            time.sleep(5)
        time.sleep(2)
        rows, orders = self.rows(), self.open_orders()
        out = {"positions": [p for p in rows if self.left(p)],
               "orders": None if orders is None else [o for o in orders if self.mine(o)],
               "yours": self.theirs(rows, orders), "never seen": self.unseen()}
        out["stops"] = [] if out["positions"] else self.clear_stops(label, {str(p["id"]) for p in rows})   # with one left its stop stays: it protects it
        if not out["positions"] and out["orders"] == []:
            self.resting = {}   # settled; what was never seen stays noted: if it shows up after all, it is this script's
        self.watching = watched
        return out

    def clear_stops(self, label, open_):
        """This script's part is closed: what is still listed as standing there goes too, yours on it as well when the position is
        over; with contracts of yours still there (`open_`: positions), only its own. The ids that stay; None = not known."""
        left, unread = [], False
        for pid in sorted(self.stop_pids - self.bare):
            try:
                rows = [s for s in self.stop_rows(pid) if pid not in open_ or str(s["id"]) in self.own_stops]
                left += (stay := [str(s["id"]) for s in rows if not self.take_off(label, pid, str(s["id"]))])
                if not stay and pid not in open_:
                    self.bare.add(pid)
            except RuntimeError as e:
                unread = True
                self.say(f"{label}: stops of {pid}", f"not read: {e}")
        return None if unread else left

    def fresh(self, label):
        """flat(), for a step that goes on after it: anything left, or not known, ends the run."""
        left = self.flat(label)
        if any(left[k] or left[k] is None for k in ("positions", "orders", "stops", "never seen")):
            self.halt("中途平倉或撤單沒有清乾淨。", f"not flat in the middle of {label}: {left}")

    def halt(self, why, detail):
        """Ends the run after this step, whose rest is not run."""
        self.ends = why + "後面不跑，把紀錄檔貼給我們。"
        raise RuntimeError(detail)

    def cancel_resting(self, label):
        """What open_orders() read, after asking CoinW to take this script's off."""
        orders = self.open_orders()
        for o in filter(self.mine, orders or ()):
            self.say(f"{label}: cancel {o.get('id')}", self.raw("DELETE", ORDER, {"id": str(o.get("id"))}))
        return orders

    # ── C1–C3: reads ──
    def c1(self):
        """Signature, clock and what an error looks like."""
        e = self.env
        self.say("C1 signed GET", self.raw("GET", "/v1/perpum/positions/type"))
        self.say("C1 is there a one-way / hedge field? (raw account)", self.raw("GET", "/v1/perpum/account/getUserAssets", {"quote": "usdt"}))
        self.say("C1 wrong secret", self.raw("GET", "/v1/perpum/positions/type", env={**e, "COINW_SECRET_KEY": "0" * len(e["COINW_SECRET_KEY"])}))
        if self.other:
            self.say("C1 a key without futures trading: read", self.raw("GET", "/v1/perpum/positions/type", env=self.other))
            if self.trade:
                self.say("C1 …cancel of order 1", self.raw("DELETE", ORDER, {"id": "1"}, env=self.other))
        self.say("C1 a wrong parameter (positionType=nope)", self.raw("GET", ORDER, {"positionType": "nope"}))
        self.say("C1 a contract that does not exist", self.raw("GET", POSITIONS, {"instrument": "NOSUCHCOIN"}))
        real = time.time
        for off in (-30, 30, -5):
            time.time = lambda off=off: real() + off
            try:
                self.say(f"C1 clock {off:+d} s", self.raw("GET", "/v1/perpum/positions/type"))
            finally:
                time.time = real
        lib = self.attempt("C1 spot, signed the docs' way (HMAC-SHA256)", lambda: self.acct.spot_request(e, "returnCompleteBalances") is not None)
        if not lib:
            self.say("C1 spot, signed the SDK's way (MD5 + secret_key)", self.md5_spot("returnCompleteBalances"))
        self.facts["spot signature"] = "docs' HMAC works" if lib else "docs' HMAC refused — see the MD5 line"
        for path, q in ((ORDER, {"positionType": "plan"}), (ORDER, {"positionType": "execute"}),
                        ("/v1/perpum/orders/open", {"instrument": "SOL", "positionType": "plan", "page": 1, "pageSize": 5}),
                        ("/v1/perpum/orders/history", {"instrument": "SOL", "page": 1, "pageSize": 5}),
                        ("/v1/perpum/orders/deals", {"instrument": "SOL", "page": 1, "pageSize": 5}),
                        ("/v1/perpum/positions/history", {"instrument": "SOL"})):
            self.say(f"C1 shape of {path} {q}", self.raw("GET", path, q))
        if self.trade:
            self.say("C1 signed DELETE (cancel of order 1, which does not exist)", self.raw("DELETE", ORDER, {"id": "1"}))

    def md5_spot(self, command):
        q = {"api_key": self.env["COINW_API_KEY"]}
        text = "&".join(f"{k}={v}" for k, v in sorted(q.items())) + f"&secret_key={self.env['COINW_SECRET_KEY']}"
        q["sign"] = hashlib.md5(text.encode()).hexdigest().upper()
        try:
            r = self.requests.post(f"https://{HOST}/api/v1/private?command={command}&" + "&".join(f"{k}={v}" for k, v in q.items()), timeout=15)
            return {"http": r.status_code, "code": r.json().get("code"), "msg": r.json().get("msg")}
        except Exception as e:
            return {"error": type(e).__name__}

    def c2(self):
        """Equity against the app. Run it again (--only C2) after each change you make in the app."""
        self.equity("C2")
        self.attempt("C2 holdings", lambda: self.acct.get_holdings(self.env))
        self.attempt("C2 account id is read", lambda: bool(self.acct.get_account_id(self.env)))
        self.say("C2 positions, raw", self.raw("GET", "/v1/perpum/positions/all"))
        self.say("C2 positions, the lib", self.attempt("C2 get_positions", lambda: self.acct.get_positions(self.env)))
        if self.ask("c2-move", "In the app, move 1 USDT futures → spot, then type m. (Enter = skip)"):
            self.equity("C2 after futures → spot")
            self.ask("c2-fund", "Now move that 1 USDT spot → funding, then Enter.")
            self.equity("C2 after spot → funding (that 1 USDT is expected to vanish: no endpoint shows the funding wallet)")

    def equity(self, tag):
        self.say(f"{tag}: raw assets", self.raw("GET", "/v1/perpum/account/getUserAssets", {"quote": "usdt"}))
        got = self.attempt(f"{tag}: get_equity", lambda: self.acct.get_equity(self.env))
        app = self.ask("equity", "App 上合約帳戶的總權益現在是多少？打數字；不知道就直接按 Enter")
        self.say(f"{tag}: lib vs app", {"lib": (got or {}).get("equity"), "app": app})

    def c3(self):
        """Deposits and withdrawals: needs one on-chain and one internal transfer in the account's past."""
        try:
            rows = self.acct.spot_request(self.env, "returnDepositsWithdrawals", {"symbol": self.acct.FLOW_COINS})
        except Exception as e:
            self.say("C3", {"error": str(e), "code": getattr(e, "code", None)})
            return
        keep = ("side", "status", "dest", "time", "amount", "currency", "confirmations")
        self.say("C3 rows", [{k: r.get(k) for k in keep if k in r} for r in rows or []][:20])
        self.say("C3 fields a row has", sorted({k for r in rows or [] for k in r}))
        self.ask("c3", "Compare with the app: which status numbers are the finished ones, for a deposit and for a withdrawal? "
                       "Is `time` right in UTC? (type it; it fills FLOW_DONE)")

    # ── C4–C12: orders ──
    def c4(self):
        """Open one contract. Is the answered id the one in the lists, how soon is the fill in the position and in the filled
        list, how far apart are the clocks, and does the same id of ours fill twice?"""
        b = self.body("long", 1)
        t0 = time.time()
        r = self.entry("C4 entry of 1 contract, raw", b)
        t1 = time.time()
        oid = str((r["body"].get("data") or {}).get("value") if isinstance(r["body"].get("data"), dict) else r["body"].get("data"))
        seen = {}
        while time.time() - t0 < 60 and len(seen) < 3:
            if "positions/all" not in seen and self.held():
                seen["positions/all"] = {"after_s": round(time.time() - t0, 1)}
            for name, path in (("orders/history", "/v1/perpum/orders/history"), ("orders/deals", "/v1/perpum/orders/deals")):
                data = self.raw("GET", path, {"instrument": self.v, "page": 1, "pageSize": 20})["body"].get("data") or {}
                row = next((x for x in data.get("rows") or [] if x.get("thirdOrderId") == b["thirdOrderId"]), None)
                if row and name not in seen:
                    seen[name] = {"after_s": round(time.time() - t0, 1), "id==answer": str(row.get("id")) == oid,
                                  "orderId==answer": str(row.get("orderId")) == oid, "row": row}
            time.sleep(1)
        self.say("C4 how it is listed", seen or "NOT LISTED in 60 s")
        self.facts["C4 orders/history id is the answered id"] = (seen.get("orders/history") or {}).get("id==answer")
        after = {k: v["after_s"] for k, v in seen.items()}
        self.facts["C4 listed after (s)"] = after
        fill = [after.get("positions/all"), after.get("orders/history")]
        self.facts["C4 a fill is in the position / in the filled list, s after the send"] = [x if x is not None else "not in 60 s" for x in fill]
        # a cancelled entry counts as unfilled once neither shows a fill TWO_READS_S on: later in both, it would be bought twice
        self.facts["C4 TWO_READS_S is long enough"] = any(x is not None and x < self.order.TWO_READS_S / 2 for x in fill)
        made = next((seen[k]["row"].get("createdDate") for k in ("orders/history", "orders/deals") if k in seen), None)
        self.facts["C4 this computer's clock minus CoinW's (s, give or take)"] = made and [
            round((t0 + t1) / 2 - float(made) / 1000, 1), round((t1 - t0) / 2, 1)]
        if made and abs((t0 + t1) / 2 - float(made) / 1000) > 3:   # the lib allows 5 s where it tells one close from another
            self.say("C4 CLOCK", "this computer's clock is off: press q, set it right (automatic time) and start again. C5 and C6 "
                                 "compare its time with CoinW's and would come out as not known")
        self.facts["C4 contracts on the filled row"] = {
            name: {k: (seen[name]["row"]).get(k) for k in ("totalPiece", "tradePiece", "currentPiece", "cancelPiece", "orderStatus")}
            for name in ("orders/history", "orders/deals") if name in seen}
        self.equity("C2 with a position")
        self.done("c4-go", "記下了。接下來把同一張單用同一個編號再送一次，看會不會多買 1 張")
        before = sum(self.held().values())
        self.entry("C4 the same thirdOrderId again", b)
        time.sleep(3)
        after = sum(self.held().values())
        self.facts["C4 a repeated thirdOrderId fills again"] = after > before
        self.say("C4 contracts before / after the repeat", [before, after])
        got = {(p["side"], round(p["size"] / self.lot)) for p in self.acct.get_positions(self.env) if p["symbol"] == self.sym}
        self.say("C4 get_positions agrees with the raw rows", got == {(d, n) for (d, _), n in self.held().items()})

    def c14(self):
        """A stop far away: what takes it off, and can updateTpsl change it in place? Without a way off, one placed anew comes
        on top of the old one and both fire (seen on 2026-12-25), so then the run ends here; also when it breaks off half-way."""
        self.ends = "停損撤不撤得掉，這次沒有量出來。部位已經平掉，後面不跑，把紀錄檔貼給我們。"
        self.enter(2)
        pid = next(iter(self.held()))[1]
        far = float(self.px(self.mark() * 0.9))
        sid = self.put_stop("C14", pid, 1, far)
        if not sid:
            self.ends = "停損掛了，清單上認不出來。部位已經平掉，後面不跑，把紀錄檔貼給我們。"
            raise RuntimeError("the stop is not recognised")
        works = None
        for way in WAYS_OFF:
            if self.take_off("C14", pid, sid, way):
                works = way
                break
        self.facts["C14 what takes a stop off"] = f"{works[0]}; then it is {self.off_as}" if works else "NOTHING of " + "; ".join(w[0] for w in WAYS_OFF)
        if works:
            self.off_by = works
            sid = self.put_stop("C14 again", pid, 1, far)
            if not sid:
                raise RuntimeError("the second stop is not recognised")
        changed = None
        for name, i in (("the stop's id", sid), ("the position's id", pid)):
            was = self.stop_list(pid)
            self.say(f"C14 updateTpsl by {name}: to 2 contracts, 8% away", self.raw("POST", UPDATE_TPSL, {
                "id": int(i), "instrument": self.v, "priceType": 3, "stopFrom": 2, "stopType": 1, "closePiece": 2,
                "stopLossPrice": float(self.px(self.mark() * 0.92))}))
            time.sleep(3)
            now = self.stop_list(pid)
            self.say(f"C14 updateTpsl by {name}: the list before / after", [was, now])
            was, now = standing(was), standing(now)
            if {str(s["id"]) for s in was} == {str(s["id"]) for s in now} and [int(float(s["closePiece"])) for s in now] == [2]:
                changed = name
                break
        self.facts["C14 updateTpsl changes it in place, by"] = changed or "NO: see the lists"
        if works:
            for s in self.stop_rows(pid):
                if works and not self.take_off("C14 end", pid, str(s["id"])):
                    self.facts["C14 what takes a stop off"] = f"NOT SURE: {works[0]} took the first one off, not {s['id']}"
                    works = None
        if not works:
            self.by_app(pid)
        self.attempt("C14 close", lambda: self.lib_close(sum(self.held().values())))
        time.sleep(3)
        try:
            self.facts["C14 stops listed once the position is closed"] = [(s.get("id"), s.get("triggerStatus")) for s in self.stop_list(pid)]
        except RuntimeError as e:   # the end asks again and says so
            self.facts["C14 stops listed once the position is closed"] = str(e)
        self.ends = None if works else "CoinW 撤不掉停損。這就是這次要量的，不是當機。部位已經平掉，後面不跑，把紀錄檔貼給我們。"

    def by_app(self, pid):
        """What the API does not take off: does the app? Any answer goes on to the list, which is what counts."""
        left = self.stop_rows(pid)
        if not left:
            return
        what = "、".join(f"觸發價 {s.get('stopLossPrice')}、{int(float(s['closePiece'])) * self.lot:g} {self.v}" for s in left)
        got = self.ask("c14-app", f"API 撤不掉停損。到 CoinW App 的 {self.v} 多單上，撤掉這張停損：{what}。不要平倉。"
                                  f"（撤好按 Enter；App 也撤不掉就打 n 再按 Enter）")
        for wait in (0, 2, 4, 8, 15):
            time.sleep(wait)
            now = self.stop_rows(pid)
            if not now:
                break
        self.say("C14 app: the answer, the list before / after", [got, left, self.stop_list(pid)])
        self.facts["C14 the app takes it off"] = not now if self.held() else "NOT KNOWN: the position is gone"

    def one_close(self, how, do, n, tag="C5"):
        """Watch one close of n contracts of the only position from every list."""
        (_, pid), _ = next(iter(self.held().items()))
        before, t0 = self.rows(self.v), int(time.time() * 1000)
        oid = do(pid)
        got = self.history(pid, t0 - 5000)
        out = {"how": how, "id": oid, "moved": moved(before, self.rows(self.v), pid, n), **got}
        self.say(f"{tag} {how}: position before / after", [before, self.rows(self.v)])
        self.say(f"{tag} {how}", out)
        return out

    def c5(self):
        """Closes seen from every list: one of ours, one in the app, one by a stop. Decides whether a close whose answer
        is lost can be told by reading. About 5 contracts opened and closed; 2 when an earlier log has the first two kinds."""
        stop_only = {"api", "app"} <= set(self.had)
        closes, n = [self.had[k] for k in ("api", "app")] if stop_only else [], 2 if stop_only else 5
        self.attempt(f"C5 open {n}", lambda: self.enter(n))
        if sum(self.held().values()) != n:
            raise RuntimeError(f"C5 needs exactly {n} contracts open")
        if n == 2:
            self.say("C5", "our close and the app's are taken from the earlier log: only the stop's is left to see")
        else:
            closes = [self.one_close("api", lambda pid: (self.attempt("C5 our close of 2", lambda: self.lib_close(2)) or {}).get("order_id"), 2)]
            closes.append(self.one_close("app", lambda pid: self.done("c5-app", f"到 App 把這個多單市價平掉剛好 {self.lot:g} {self.v}"), 1))
        closes.append(self.one_close("stop", lambda pid: self.near_stop("C5", pid, 1), 1))
        self.facts["C5 the stop's close names the stop (fromOrderId)"] = [str(r.get("fromOrderId")) for r in closes[-1]["orders"]] == [closes[-1]["id"]]
        self.facts["C5 a stop's close, as listed"] = {
            name: [{k: r.get(k) for k in ("openId", "orderId", "id", "liquidateBy", "source", "totalPiece", "tradePiece", "orderStatus")}
                   for r in closes[-1][name]] for name in ("events", "orders")}
        a, b, why = c5_verdict(closes)
        self.facts["C5 JUDGE_NOT_FILLED"], self.facts["C5 JUDGE_FILLED (C6 must agree)"] = a, b
        self.order.JUDGE_NOT_FILLED, self.order.JUDGE_FILLED = a, b
        self.c5_ok = a
        self.say("C5 VERDICT", {"JUDGE_NOT_FILLED": a, "JUDGE_FILLED": b, "why not": why})
        self.attempt("C5 close the rest", lambda: self.lib_close(sum(self.held().values())))

    def near_stop(self, tag, pid, n, tries=6, each=60):
        """A stop of n contracts just under the mark, moved up while it does not fire: never a second one while the first is
        listed. The id of the one that fired, None = none did."""
        had, sid = sum(self.held().values()), None
        for _ in range(tries):
            if sum(self.held().values()) != had:
                return sid
            if sid and not self.take_off(tag, pid, sid):
                raise RuntimeError(f"the stop {sid} is still listed after it was taken off: no other one is placed")
            if sum(self.held().values()) != had:   # it fired before it was off
                return sid
            sid = self.put_stop(tag, pid, n, float(self.px(self.mark() * NEAR)))
            if not sid and sum(self.held().values()) == had:
                raise RuntimeError("the stop just placed is not recognised in the list: no other one is placed")
            end = time.time() + each
            while time.time() < end:
                time.sleep(3)
                if sum(self.held().values()) != had:
                    self.say(f"{tag} stop", "fired")
                    return sid
        self.say(f"{tag} stop", f"did not fire in {tries} x {each} s")
        return None

    def watch_unknown(self, tag, e, seconds=180):
        """What the lib says of a parked close, round by round: the resolved answer, or None after `seconds`."""
        end = time.time() + seconds
        while time.time() < end:
            got = self.order.resolve_unknown_order(self.env, self.sym, e.order_id, e.client_order_id)
            if got is not None:
                return self.say(f"{tag}: released", got)
            time.sleep(10)
        self.say(f"{tag}: still parked after {seconds} s", "None")
        return None

    def c6(self):
        """A close whose answer is thrown away. Once it must resolve itself; twice, with you closing in the app, it must not."""
        self.order.JUDGE_FILLED = True   # what C6 is here to prove
        cases = (("the answer lost", 3, "after", None, True), ("the answer lost, then a part closed in the app", 4, "after", 1, False),
                 ("NOT sent, the same size closed in the app", 3, "before", 2, False))
        ok = []
        for i, (name, n, when, app, released) in enumerate(cases):   # 1 contract is left each time: its counters are what is read
            self.fresh("C6")
            self.enter(n)
            self.drop = (("DELETE", POSITIONS), when)
            try:
                self.lib_close(2)
                self.say(f"C6 {name}", "NO ERROR RAISED — wrong")
                ok.append(False)
                continue
            except self.order.OrderNotConfirmed as e:
                err = e
            self.say(f"C6 {name}", str(err))
            if app:
                self.done(f"c6-app-{i}", f"到 App 把這個多單市價平掉剛好 {app * self.lot:g} {self.v}")
            got = self.watch_unknown(f"C6 {name}", err)
            ok.append((got is not None and abs(got[0] - 2 * self.lot) < self.lot / 2) if released else got is None)
            if released and not ok[-1]:
                break   # the verdict is no already: the other two take 3 minutes each
        self.facts["C6 JUDGE_FILLED"] = all(ok) and self.facts.get("C5 JUDGE_FILLED (C6 must agree)")
        self.order.JUDGE_FILLED = bool(self.facts["C6 JUDGE_FILLED"])
        self.say("C6 VERDICT (resolves itself, stays, stays)", ok)

    def c7(self):
        """An opposite entry, another leverage, another margin mode, and the layout switch, with a position open."""
        self.enter(1)
        self.enter(1, "short")
        self.say("C7 a long and a short side by side", self.held())
        other = 0 if self.terms[1] else 1
        self.entry("C7 another leverage", self.body("long", 1, leverage=self.terms[0] + 1))
        self.entry("C7 the other margin mode", self.body("long", 1, positionModel=other))
        self.say("C7 positions after", self.rows(self.v))
        far = float(self.px(self.mark() * 0.96))
        self.resting_entry("C7 a trigger order far away", self.body("long", 1, "planTrigger", far, triggerPrice=far, triggerType=0))
        self.say("C7 assets while it rests (is alFreeze inside availableUsdt?)", self.raw("GET", "/v1/perpum/account/getUserAssets", {"quote": "usdt"}))
        self.say("C7 its row (leverage?)", self.raw("GET", "/v1/perpum/orders/open", {"instrument": self.v, "positionType": "planTrigger", "page": 1, "pageSize": 10}))
        self.flat("C7")
        self.enter(1)
        if self.ask("c7-switch", "這個部位開著的時候，到 App 試兩件事：1) 切換全倉／逐倉 2) 合併改成分倉。打出 App 各說了什麼，"
                                 "然後兩個都改回原來的樣子") == "":
            self.say("C7", "nothing typed")
        self.say("C7 mode and layout now", self.raw("GET", "/v1/perpum/positions/type"))
        for _ in range(3):
            if not (why := self.mode_changed()):
                return
            self.ask("c7-back", f"{why[0]}。{why[1]}，好了按 Enter")

    def c8(self):
        """Across one funding settlement: from T-5 s to T+90 s an entry, a close and a stop of one contract every 5 s.
        T = the contract's next one, or --settle-at."""
        row = self.acct.instrument(self.v)
        at = self.order._last_settlement(self.v, time.time()) + float(row["settledPeriod"]) * 3600
        if self.settle_at:
            day = datetime.now(timezone.utc).replace(hour=int(self.settle_at[:2]), minute=int(self.settle_at[3:]), second=0, microsecond=0)
            at = day.timestamp() + (86400 if day.timestamp() <= time.time() else 0)
        self.say("C8 next settlement", {"utc": f"{datetime.fromtimestamp(at, timezone.utc):%H:%M:%S}", "in_min": round((at - time.time()) / 60, 1),
                                        "every_h": row["settledPeriod"]})
        if at - time.time() > 1800 or at - time.time() < 60:
            self.say("C8", "not within 1–30 minutes: come back with --only C5,C8 then. Do it once at 04:00 UTC too, with --settle-at 04:00: "
                           "is a contract that settles every 8 h held as well?")
            return
        self.enter(3)
        pid = next(iter(self.held()))[1]
        far = float(self.px(self.mark() * 0.97))
        rests = [self.resting_entry("C8 a resting limit", self.body("long", 1, "PostOnly", far)) for _ in range(2)]
        self.say("C8 assets with two limits resting (is alFreeze inside availableUsdt?)", self.raw("GET", "/v1/perpum/account/getUserAssets", {"quote": "usdt"}))
        self.attempt("C8 a stop", lambda: self.order.place_protective_orders(self.env, self.sym, "long", sl_price=self.mark() * 0.9, qty=3 * self.lot))
        while time.time() < at - 5:
            time.sleep(min(1.0, max(0.05, at - 5 - time.time())))
        codes, blocked = {}, []
        while time.time() < at + 90:
            t = round(time.time() - at)
            entry = {"code": "skipped"}
            if self.fits(1):
                self.allowed = 1
                entry = self.raw("POST", ORDER, self.body("long", 1))
            close = self.raw("DELETE", POSITIONS, {"id": pid, "positionType": "execute", "closeNum": 1}) if sum(self.held().values()) > 1 else {"code": "skipped"}
            stop = self.raw("POST", ADD_TPSL, {"id": int(pid), "instrument": self.v, "priceType": 3, "stopFrom": 2, "stopType": 1,
                                               "closePiece": 1, "stopLossPrice": float(self.px(self.mark() * 0.91))}) if len(self.stop_rows(pid)) < 3 else {"code": "skipped"}
            if t >= 10 and rests:   # cancels are not held back by the lib
                oid = next((k for k, (side, _, _) in self.resting.items() if side), (rests[-1]["body"].get("data") or {}).get("value"))
                rests.clear()
                self.say(f"C8 T{t:+d}s cancel one of the two resting limits", self.raw("DELETE", ORDER, {"id": str(oid)}))
            info = self.requests.get(f"https://{HOST}/v1/perpum/instruments", params={"name": self.v}, timeout=10).json().get("data") or [{}]
            self.say(f"C8 T{t:+d}s", {"entry": entry, "close": close, "stop": stop, "status": info[0].get("status")})
            for r in (entry, close):
                if str(r["code"]) not in ("0", "skipped"):
                    codes[str(r["code"])] = codes.get(str(r["code"]), 0) + 1
                    blocked.append(t)
            time.sleep(max(0.1, 5 - (time.time() - at - t)))
        self.facts["C8 SETTLING_CODES"], self.facts["C8 refused from / to (s from T)"] = codes, [min(blocked), max(blocked)] if blocked else None
        self.say("C8 the other resting limit and the stops after it", [self.attempt("C8 open orders", lambda: self.order.get_open_orders(self.env, self.sym)), self.stop_rows(pid)])

    # C9 stops at the first list it cannot read and the first stop that is not what it was changed to
    def must(self, tag, fn):
        """attempt(), but what it raises ends the run."""
        try:
            return self.say(tag, fn())
        except Exception as e:
            self.say(tag, {"error": f"{type(e).__name__}: {e}", "code": getattr(e, "code", None)})
            self.halt("Blave 改停損沒有成功。", f"{tag}: {e}")

    def the_stop(self, pid, sid):
        """The raw row of the only stop that stands there. Another number of them, or another id, ends the run."""
        rows = self.stop_rows(pid)
        if [str(s["id"]) for s in rows] != [sid]:
            self.halt("停損清單上不是原本那一張。", f"one stop {sid} was expected: {rows}")
        return rows[0]

    def change(self, tag, pid, sid, n, sl, tp=None):
        """updateTpsl, raw. The code CoinW answered."""
        return str(self.say(tag, self.raw("POST", UPDATE_TPSL, {
            "id": int(sid), "instrument": self.v, "priceType": 3, "stopFrom": 2, "stopType": 1, "closePiece": n, "stopLossPrice": sl,
            **({"stopProfitPrice": tp} if tp else {})}))["code"])

    @staticmethod
    def reads(row, n, sl, tp, off=0.0):
        """That row covers n contracts at these prices, `off` of them apart at most (LIB_OFF where the lib rounds by itself)."""
        near = lambda a, b: abs(float(a or 0) - b) <= b * off + 1e-9   # noqa: E731
        return int(float(row["closePiece"])) == n and near(row.get("stopLossPrice"), sl) and near(row.get("stopProfitPrice"), tp)

    def c9(self):
        """Stops of a fixed quantity: Blave's changed in place while part of the position is not its own, one of those fired,
        beside the app's, and three more real triggers."""
        self.ends = "停損沒有量完：中途出錯、清單讀不到，或你打了別的字。後面不跑，把紀錄檔貼給我們。"
        self.c9_changed()
        self.c9_app()
        self.c9_triggers()
        self.ends = None

    def c9_changed(self):
        self.enter(3)
        pid, m = next(iter(self.held()))[1], self.mark()
        at = lambda f: float(self.px(m * f))   # noqa: E731
        lib = lambda n, lo, hi: self.order.place_protective_orders(self.env, self.sym, "long", sl_price=m * lo, tp_price=m * hi, qty=n * self.lot)   # noqa: E731
        self.must("C9 the lib: a stop-loss and a take-profit for 1 of the 3", lambda: lib(1, 0.9, 1.1))
        rows = self.stop_rows(pid)
        if len(rows) != 1 or not self.reads(rows[0], 1, at(0.9), at(1.1), LIB_OFF):
            self.halt("掛上的停損停利和要求的不一樣。", f"asked for 1 at {at(0.9)} / {at(1.1)}: {rows}")
        sid = str(rows[0]["id"])
        for tag, n, lo, hi in (("another price", 1, 0.91, 1.09), ("1 to 2 contracts", 2, 0.91, 1.09), ("2 to 1", 1, 0.91, 1.09)):
            self.must(f"C9 the lib: {tag}", lambda n=n, lo=lo, hi=hi: lib(n, lo, hi))
            row = self.say(f"C9 the lib: {tag}, as listed", self.the_stop(pid, sid))
            if not self.reads(row, n, at(lo), at(hi), LIB_OFF):
                self.halt("改完停損，清單上不是改成的樣子。", f"{tag}: asked for {n} at {at(lo)} / {at(hi)}: {row}")
        self.facts["C9 the lib changes price, up and down in place (same id)"] = True
        code = self.change("C9 only the stop-loss sent", pid, sid, 1, at(0.92))
        time.sleep(3)
        row = self.say("C9 only the stop-loss sent, as listed", self.the_stop(pid, sid))
        self.facts["C9 only the stop-loss sent: code, stop-loss changed, take-profit after it"] = [
            code, self.reads({**row, "stopProfitPrice": 0}, 1, at(0.92), 0), row.get("stopProfitPrice") or "gone"]
        code = self.change("C9 a stop of 4 for the 3", pid, sid, 4, at(0.92), at(1.09))
        time.sleep(3)
        row = self.say("C9 a stop of 4 for the 3, as listed", self.the_stop(pid, sid))
        self.facts["C9 a stop changed to 4 on a position of 3: code, closePiece, currentPiece"] = [code, row.get("closePiece"), row.get("currentPiece")]
        got = self.one_close("changed stop", lambda pid: self.near_change("C9 changed", pid, sid, 2), 2, "C9")
        if got["id"] is None:
            self.facts["C9 a changed stop fires at its new size"] = "NOT KNOWN: it did not fire"
        else:
            names = [str(r.get("fromOrderId")) for r in got["orders"]] == [sid]
            closed = sum(int(float(r.get("tradePiece") or 0)) for r in got["events"])
            self.facts["C9 a changed stop fires at its new size"] = {"asked for": 2, "closed": closed, "the position moved by 2": got["moved"], "fromOrderId is the stop's": names}
            if got["moved"] is not True:
                self.halt("改過的停損觸發了，平掉的張數不是改成的張數。", f"asked for 2, {closed} closed")
        self.fresh("C9")

    def near_change(self, tag, pid, sid, n, tries=4, each=40):
        """The stop `sid` is changed to n contracts just under the mark, and again while it does not fire. Its id once it
        fired, None = it did not."""
        had = sum(self.held().values())
        for _ in range(tries):
            sl, tp = float(self.px(self.mark() * NEAR)), float(self.px(self.mark() * 1.09))
            code = self.change(f"{tag}: {n} contracts at {sl}", pid, sid, n, sl, tp)
            for wait in (1, 2, 4):
                time.sleep(wait)
                rows = self.stop_rows(pid)
                if sum(self.held().values()) != had:
                    self.say(f"{tag} stop", "fired")
                    return sid
                if [str(s["id"]) for s in rows] == [sid] and self.reads(rows[0], n, sl, tp):
                    break
            else:
                if code != "0" and [str(s["id"]) for s in rows] == [sid]:
                    continue   # the price ran past it: refused, asked again at the next one
                self.halt("改完停損，清單上不是改成的樣子。", f"asked for {n} at {sl} / {tp}: {rows}")
            end = time.time() + each
            while time.time() < end:
                time.sleep(3)
                if sum(self.held().values()) != had:
                    self.say(f"{tag} stop", "fired")
                    return sid
        self.say(f"{tag} stop", f"did not fire in {tries} x {each} s")
        return None

    def new_rest(self, tag, before):
        """An order is listed that was not (`before`: ids), under whatever id. As it is listed, logged: not measured yet."""
        for wait in (1, 2, 4):
            time.sleep(wait)
            if new := [o for o in self.open_orders() or () if str(o.get("id")) not in before]:
                self.say(f"{tag}: the limit close as it is listed", new)
                return True
        return False

    def sizes(self, pid):
        return [(s.get("id"), s.get("closePiece"), s.get("currentPiece"), s.get("stopLossPrice"), s.get("stopType")) for s in self.stop_rows(pid)]

    def c9_app(self):
        self.enter(2)
        pid = next(iter(self.held()))[1]
        self.must("C9 SL + TP 10% away for all of it, through the lib", lambda: self.order.place_protective_orders(
            self.env, self.sym, "long", sl_price=self.mark() * 0.9, tp_price=self.mark() * 1.1, qty=2 * self.lot))
        self.ask("c9-app", f"到 App 的 {self.v} 多單：1) 看不看得到 Blave 掛的停損停利 2) 自己再加一張停損，選整個倉位，價格低 15%。不要平倉。打出你看到什麼")
        self.done("c9-app-go", "記下了。接下來會再市價買 1 張")
        self.say("C9 the app's stop as the API lists it, beside Blave's", self.stop_rows(pid))
        self.must("C9 Blave's again at another price, beside yours", lambda: self.order.place_protective_orders(
            self.env, self.sym, "long", sl_price=self.mark() * 0.93, qty=sum(self.held().values()) * self.lot))
        self.say("C9 …is yours still there?", self.sizes(pid))
        self.enter(1)
        was, held = self.sizes(pid), sum(self.held().values())
        self.say("C9 after adding 1 (does closePiece follow?)", was)
        self.facts["C9 the app: unit of a stop's quantity, and can it be changed in place"] = self.ask(
            "c9-edit", f"到 App 把 Blave 那張停損（離現價最近的）數量改成全部 {held * self.lot:g} {self.v}，不要撤掉重掛。"
            f"打出：那一格的單位是幣、張還是 USDT，能不能直接改（不能就不要動）")
        self.done("c9-edit-go", "記下了。接下來先平掉這些，再市價買兩輪，各 2 張")
        self.facts["C9 that stop before / after, as listed (same id?)"] = [was, self.sizes(pid)]
        self.say("C9 the stops after your change, as listed", self.stop_rows(pid))
        self.attempt("C9 Blave closes 1", lambda: self.lib_close(1))
        self.facts["C9 a close leaves it larger than the position: is it still listed?"] = self.sizes(pid)
        self.attempt("C9 cancel Blave's (yours must stay)", lambda: self.order.cancel_protective_orders(self.env, self.sym))
        self.say("C9 left", self.sizes(pid))
        self.fresh("C9")

    def c9_triggers(self):
        self.enter(2)
        pid = next(iter(self.held()))[1]
        far = [self.put_stop(f"C9 position of 2, a far stop of {n}", pid, n, float(self.px(self.mark() * factor))) for n, factor in ((2, 0.9), (1, 0.92))]
        self.facts["C9 stops of 2 and 1 on a position of 2: both are listed"] = None not in far
        for sid in (str(s["id"]) for s in self.stop_rows(pid)):
            if not self.take_off("C9", pid, sid):
                self.halt("停損撤不掉。", f"the stop {sid} is still listed")
        for tag, lock in (("C9 equal to the position", 0), ("C9 one locked by a limit close", 1)):
            if lock:
                self.enter(2)
                pid = next(iter(self.held()))[1]
                before = {str(o.get("id")) for o in self.open_orders() or ()}
                got = self.say(f"{tag}: limit close of 1 far away", self.raw("DELETE", POSITIONS, {
                    "id": pid, "positionType": "plan", "closeNum": lock, "orderPrice": self.px(self.mark() * 1.03)}))
                if str(got["code"]) != "0":
                    self.facts[f"{tag}: contracts left of 2 after its stop of 2"] = f"NOT KNOWN: the limit close was not placed (code {got['code']})"
                    self.fresh(tag)
                    continue
                lock = self.new_rest(tag, before)
            fired = self.near_stop(tag, pid, 2, 4, 40)
            left = sum(self.held().values()) if fired else "NOT KNOWN: nothing closed"
            self.facts[f"{tag}: contracts left of 2 after its stop of 2"] = f"NOT KNOWN: the limit close was not seen listed; left {left}" if lock is False else left
            self.say(f"{tag}: positions and stops after", [self.rows(self.v), self.stop_rows(pid)])
            self.fresh(tag)

    def c15(self):
        """A stop of 3, then one contract is closed: what the stop does to the 2 left when the mark gets to it."""
        tag, fact = "C15 larger than the position", "C15 a stop of 3 on the 2 left"
        rows = lambda got: {k: got[k] for k in ("events", "orders")}   # noqa: E731
        for _ in range(2):   # the mark may not get there: once more from the start
            self.enter(3)
            pid, sl, t0 = next(iter(self.held()))[1], float(self.px(self.mark() * NEAR)), int(time.time() * 1000)
            sid = self.put_stop(tag, pid, 3, sl)
            if sum(self.held().values()) != 3 or not sid and self.stop_code != "0" and not self.stop_rows(pid):
                self.facts[fact] = "NOT KNOWN: it fired before the close" if self.stop_code == "0" else f"NOT KNOWN: CoinW did not take the stop (code {self.stop_code})"
                self.fresh("C15")
                continue
            if not sid:
                self.halt("停損掛了，清單上認不出來。", "the stop of 3 is not recognised")
            got = self.say(f"{tag}: close 1", self.raw("DELETE", POSITIONS, {"id": pid, "positionType": "execute", "closeNum": 1}))
            left = 3
            for _ in range(15):   # a position read right after a close may still be the one before it (2026-12-26)
                if (left := sum(self.held().values())) != 3:
                    break
                time.sleep(1)
            if left != 2:
                self.facts[fact] = f"NOT KNOWN: {left} left after the close of 1 (code {got['code']})"
                self.fresh("C15")
                continue
            self.say(f"{tag}: the stops after it, and that close as listed", [self.stop_rows(pid), rows(self.history(pid, t0 - 5000))])
            marks, end, under = [self.mark()], time.time() + 120, None
            while True:
                if (now := sum(self.held().values())) < 2:   # 3 = the position before the close once more
                    left = now
                    break
                if under is None and marks[-1] < sl:
                    under = time.time()
                if time.time() >= (end if under is None else under + WATCH_S):
                    break
                time.sleep(3)
                marks.append(self.mark())
            low, watched = min(marks), under and round(time.time() - under)
            stops, closes = self.stop_list(pid), rows(self.history(pid, t0 - 5000))
            self.say(f"{tag}: its stops, whatever their state, and what closed since", [stops, closes])
            self.facts[fact] = {
                "left": left, "its price": sl, "lowest mark seen": low, "s watched since": watched, "marks under it": f"{sum(m < sl for m in marks)} of {len(marks)}, one every 3 s",
                "its triggerStatus": next((r.get("triggerStatus") for r in stops if str(r["id"]) == str(sid)), "not listed"),
                "closes": [[r.get(k) for k in ("liquidateBy", "totalPiece", "tradePiece", "orderStatus")] for r in closes["events"]]}
            self.fresh("C15")
            if left < 2 or under is not None:
                return
            self.facts[fact] = f"NOT KNOWN: the mark did not get under {sl}, the lowest seen is {low}"

    def c10(self):
        """The limit layer: a post-only far away and one that would cross, cancels, a lost entry of each kind."""
        o, e, s = self.order, self.env, self.sym
        for tag, factor in (("far", 0.97), ("crossing", 1.002)):
            self.room(1)
            r = self.attempt(f"C10 post-only {tag}", lambda factor=factor: o.place_limit_order(e, s, "long", self.lot, self.mark() * factor, client_order_id=self.cid(), post_only=True))
            oid = (r or {}).get("order_id")
            if oid:
                time.sleep(2)
                self.attempt(f"C10 {tag}: get_order", lambda oid=oid: o.get_order(e, s, oid))
                at = time.time()
                self.attempt(f"C10 {tag}: cancel", lambda oid=oid: o.cancel_order(e, s, oid))
                time.sleep(2)
                self.attempt(f"C10 {tag}: get_order after", lambda oid=oid: o.get_order(e, s, oid))
                for name in ("history", "deals"):   # documented for history only: no count in deals costs a chase 20 s and its next post, a blank one parks it
                    rows = (self.raw("GET", f"/v1/perpum/orders/{name}", {"instrument": self.v, "page": 1, "pageSize": 20})["body"].get("data") or {}).get("rows") or []
                    row = next((x for x in rows if x.get("thirdOrderId") == r.get("client_order_id")), None)
                    self.facts[f"C10 {tag}, cancelled: its count in orders/{name}"] = row and {k: row.get(k, "no such field") for k in ("tradePiece", "totalPiece", "orderStatus", "status", "liquidateBy", "createdDate", "updatedDate")}
                    if row and row.get("updatedDate"):
                        self.facts[f"C10 {tag}, cancelled: this computer's time of the cancel minus its updatedDate in orders/{name} (s)"] = round(at - float(row["updatedDate"]) / 1000, 1)
                self.say(f"C10 {tag}: cancel again", self.raw("DELETE", ORDER, {"id": oid}))
        self.say("C10 cancel an order that never was", self.raw("DELETE", ORDER, {"id": "1"}))
        for tag, go in (("market", lambda c: o.place_market_order(e, s, "long", self.lot, client_order_id=c)),
                        ("post-only", lambda c: o.place_limit_order(e, s, "long", self.lot, self.mark() * 0.97, client_order_id=c, post_only=True))):
            for when in ("after", "before"):
                self.room(1)
                c, self.drop = self.cid(), (("POST", ORDER), when)
                try:
                    self.say(f"C10 {tag}, the answer lost ({when} it reached CoinW)", go(c))
                except o.OrderNotConfirmed as err:
                    self.say(f"C10 {tag}, the answer lost ({when} it reached CoinW)", f"parked: {err}")
                    self.watch_unknown(f"C10 {tag} {when}", err)
                self.say("C10 held", self.held())
                self.flat("C10")

    def c11(self):
        """The split layout (you switch it), and your own limit close beside Blave's close."""
        self.enter(2)
        self.say("C11 held", self.held())
        self.done("c11-limit", f"到 App 掛一張限價平倉，{self.lot:g} {self.v}，價格掛高一點不要成交")
        look = lambda: self.raw("GET", "/v1/perpum/orders/open", {"instrument": self.v, "positionType": "plan", "page": 1, "pageSize": 10})   # noqa: E731
        self.say("C11 your limit close, listed", look())
        self.attempt("C11 Blave closes 2", lambda: self.lib_close(2))
        self.say("C11 your limit close after it", look())
        self.done("c11-cancel", "到 App 撤掉剛才那張限價平倉（已經不在就直接按 Enter）。接下來會平掉剩下的")
        self.fresh("C11")
        self.done("c11-split", "到 App 把倉位模式改成「分倉」。接下來會再市價買 1 張，送兩次")
        self.attempt("C11 the lib must refuse to enter", lambda: self.enter(1))
        for _ in range(2):
            self.entry("C11 raw entry of 1", self.body("long", 1))
        time.sleep(3)
        self.say("C11 two position ids?", self.held())
        for _ in range(2):
            self.attempt("C11 the lib closes", lambda: self.lib_close(1))
        self.say("C11 left", self.held())
        self.fresh("C11")
        self.ask("c11-merge", "到 App 把倉位模式改回「合併」，好了按 Enter")
        self.say("C11 mode and layout", self.raw("GET", "/v1/perpum/positions/type"))

    def c12(self):
        """The refusal codes: no money, zero, a price too far. The largest order is one contract. One that fills is closed at
        once and the step ends. Not asked here: which size is over the cap (MARKET_CAP_UNIT stays unset)."""
        def send(tag, body):
            r = self.entry(f"C12 {tag}", body)
            time.sleep(3)
            left = self.flat("C12")
            if left["positions"] or left["orders"] or left["orders"] is None:
                raise RuntimeError(f"{tag}: something is left, the rest of C12 is not sent")
            return str(r["code"])

        one = self.usdt(self.v, 1)
        self.done("c12-move", f"到 App 把合約帳戶的錢劃走，只留 {POOR_USDT:g} USDT 以下")
        free = float(self.raw("GET", "/v1/perpum/account/getUserAssets", {"quote": "usdt"})["body"]["data"]["availableUsdt"])
        if 0 < free <= POOR_USDT and one > free * 1.1:
            self.facts["C12 no money"] = send(f"no money: 1 contract at 1x, {one:.2f} USDT with {free:g} free", self.body("long", 1, leverage=1))
        else:
            self.say("C12 no money", f"NOT sent: {free:g} USDT free, one contract is {one:.2f}")
        self.ask("c12", "把錢劃回合約帳戶，好了按 Enter")
        self.facts["C12 zero contracts"] = send("zero contracts", self.body("long", 0))
        self.facts["C12 20% above"] = send("a price 20% above", self.body("long", 1, "PostOnly", float(self.px(self.mark() * 1.2))))
        self.facts["C12 20% below"] = send("a price 20% below", self.body("long", 1, "PostOnly", float(self.px(self.mark() * 0.8))))

    # ── the run ──
    def prepare(self, symbol):
        """The bare account, the contract and what an entry is sent with. Returns why the run cannot start, or None."""
        busy = self.rows()
        if busy:
            return f"the account holds positions: {busy}"
        for s in [symbol] if symbol else CANDIDATES:
            self.sym, self.v = s, self.order.venue_symbol(s)
            resting = self.order.get_open_orders(self.env, s)
            if resting:
                return f"open orders on {s}: {resting}"
            if self.usdt(self.v, MOST) <= MAX_ORDER_USDT * 0.95:
                break
        else:
            return f"{MOST} contracts of {symbol or 'any of ' + ', '.join(CANDIDATES)} are over {MAX_ORDER_USDT} USDT"
        for pid in self.old_pids:   # read only, and nothing waits on it
            try:
                rows = self.stop_list(pid)
                self.say(f"stops of the earlier run's position {pid}: id, triggerStatus", [(s.get("id"), s.get("triggerStatus")) for s in rows])
                self.say("the same, as listed", rows)
            except Exception as e:
                self.say(f"stops of the earlier run's position {pid}", f"not read: {e}")
        self.lot, self.one = float(self.acct.lot(self.v)), self.usdt(self.v, 1)
        self.terms = self.order._entry_terms(self.env, self.v, self.order.get_contract_rules(self.env, self.sym))
        mode = "cross" if self.terms[1] else "isolated"
        if self.want and mode != self.want:
            names = {"cross": "全倉", "isolated": "逐倉"}
            return f"CoinW 現在是{names[mode]}，這一段要用{names[self.want]}：到 CoinW App 改保證金模式再重跑，沒有下任何單 (margin mode is {mode}, this run wants {self.want})"
        free = float(self.raw("GET", "/v1/perpum/account/getUserAssets", {"quote": "usdt"})["body"]["data"]["availableUsdt"])
        need = self.usdt(self.v, MAX_HELD) / self.terms[0] * 3
        self.say("PLAN", {"contract": self.sym, "one contract, USDT": round(self.usdt(self.v, 1), 2), "leverage": self.terms[0],
                          "margin mode": "cross" if self.terms[1] else "isolated", "free USDT": free, "at most open at once": f"{self.peak} contracts",
                          "worst case": "cross margin: a liquidation can take the whole futures wallet"})
        return None if free >= need else f"needs {need:.0f} USDT free, has {free:g}"

    def mode_changed(self):
        """Why the account's mode is not the one this run began in, and what to do in the app; or None. Not readable = said so too."""
        was = self.acct.CROSS if self.terms[1] else self.acct.ISOLATED
        names = {self.acct.CROSS: "全倉", self.acct.ISOLATED: "逐倉"}
        for _ in range(3):
            try:
                model, split = self.acct.account_mode(self.env)
                break
            except Exception as e:
                why = f"讀不到 CoinW 的保證金模式與倉位模式（{type(e).__name__}）"
                time.sleep(2)
        else:
            return why, f"到 CoinW App 看是不是{names[was]}、合併，不是就改回來"
        if model == was and not split:
            return None
        return f"CoinW 現在是{names.get(model, model)}、{'分倉' if split else '合併'}，這一段要用{names[was]}、合併", "到 CoinW App 改回來"

    def clock(self, seconds=0):
        """The step under way is stopped then (main's stop). 0 = off."""
        if hasattr(signal, "setitimer"):
            signal.setitimer(signal.ITIMER_REAL, seconds)

    def too_late(self, minutes):
        """Why `minutes` of orders cannot begin now, or None: a funding settlement would fall into them."""
        now = time.time()
        at = self.order._last_settlement(self.v, now) + float(self.acct.instrument(self.v).get("settledPeriod") or 1) * 3600
        if at - now >= minutes * 60 + BEFORE_SETTLE_S:
            return None
        t = lambda x: f"{datetime.fromtimestamp(x):%H:%M}"   # noqa: E731
        return (f"{t(at)} 有資金費結算（這台電腦的時間），這裡最多要 {minutes} 分鐘，會撞到。{t(at + 120)} 以後再跑")

    def from_logs(self):
        """C5's verdict out of the earlier runs' logs, when they have all three kinds of close."""
        a, b, why = c5_verdict(list(self.had.values()))
        self.facts["C5 JUDGE_NOT_FILLED"], self.facts["C5 JUDGE_FILLED (C6 must agree)"] = a, b
        self.order.JUDGE_NOT_FILLED, self.order.JUDGE_FILLED = a, b
        self.c5_ok = a
        self.say("C5 VERDICT, from the earlier logs", {"JUDGE_NOT_FILLED": a, "JUDGE_FILLED": b, "why not": why})

    def go(self, only, symbol):
        self.v, self.c5_ok = None, False
        if self.bad_log:
            self.say("STOP", f"給的舊紀錄有問題：{self.bad_log}。沒有下任何單，把這行貼給我們")
            self.status = 3
            return
        steps = [s for s in READS + (TRADES if self.trade else ()) if not only or s in only]
        if len(self.had) == 3:
            self.from_logs()
            steps = [s for s in steps if s != "C5" or not self.c5_ok]
        trades = [s for s in steps if s in TRADES]
        if self.had and not self.c5_ok and "C5" not in steps and set(steps) & set(AFTER_C5):
            self.say("STOP", f"給的舊紀錄不夠判斷 C5（有的：{', '.join(self.had)}），沒有下任何單。把這行貼給我們")
            self.status = 3
            return
        for name in steps:
            if name in TRADES and self.sym is None:
                self.peak = max(SENDS[s].held for s in trades)
                why = self.prepare(symbol)
                total = sum(SENDS[s].minutes for s in trades)
                why = why or ("C8" not in trades and self.too_late(total)) or None
                if why:
                    self.say("STOP", why)
                    self.status = 3
                    return
                self.say("這一輪", f"{'、'.join(trades)}，下單的時間最多 {total} 分鐘")
                if self.ask("orders", "接下來會送真的單。打 y 再按 Enter 才會繼續").lower() != "y":
                    return
                self.watching = True
            if name in AFTER_C5 and not self.c5_ok:
                self.say(name, "not run: C5 must be conclusive in this same run first (--only C5," + name + ")")
                continue
            fn = getattr(self, name.lower())
            print(f"\n{'─' * 78}\n{name}  {' '.join((fn.__doc__ or '').split())}", flush=True)
            if name in TRADES:
                if why := self.mode_changed():
                    self.say("STOP", f"{why[0]}。停在這裡，沒有再送單。{why[1]}，再重跑這一段")
                    self.status = 3
                    return
                step = C5_STOP_ONLY if name == "C5" and {"api", "app"} <= set(self.had) else SENDS[name]
                usdt = lambda n: f"{n} 張（約 {n * self.one:.0f} USDT）"   # noqa: E731
                self.say(f"{name} 會自己送的單", f"進場：{step.buys}。最多 {step.entries} 張進場單，單筆最大 {usdt(step.most)}；同時最多持有 {usdt(step.held)}、"
                                               f"掛著 {step.rests} 張單（停損停利也算）。之後自己做：{step.then}。最多 {step.minutes} 分鐘，時間到或中途停下來，也會自己平掉、撤掉這些")
            typed = self.ask(name, "按 Enter 開始這一步；打 q 結束；打別的字就跳過這一步，不送單")
            if typed:
                self.say(name, "跳過，沒有送單")
                continue
            try:
                if name in TRADES:
                    if name != "C8" and (why := self.too_late(step.minutes)):
                        self.say("STOP", why)
                        self.status = 3
                        return
                    self.alone()
                    self.step, self.bought = step, 0
                    self.clock(step.minutes * 60)
                fn()
            except (Quit, KeyboardInterrupt):
                raise
            except Exception as e:
                self.say(f"{name} DID NOT FINISH", f"{type(e).__name__}: {e}")
                self.status = self.status or 6
            finally:
                self.clock()
            self.drop = self.step = None
            if name in TRADES:
                left = self.flat(name)
                if left["never seen"]:
                    self.say(name, f"有單子送出後 {UNSURE_S} 秒都沒看到，不能確定有沒有成交，停在這裡")
                if any(left[k] or left[k] is None for k in ("positions", "orders", "stops", "never seen")):
                    self.say("STOP", f"not flat after {name}: {left}")
                    self.status = 5
                    return
                if self.ends:   # end() says why
                    self.status = 3
                    return
        if self.trade and not only:
            print(C13, flush=True)

    def stops_left(self, open_):
        """(what is left of the stops this run sent, for the screen, "" = none; how many, None = not known). open_ = positions
        that are still there: another stop on one of those is yours, not counted."""
        n, unread = 0, False
        for pid in sorted(self.stop_pids):
            try:
                rows = self.stop_list(pid)
                self.say(f"stops of {pid} at the end", rows)
                n += len([s for s in standing(rows) if pid not in open_ or str(s["id"]) in self.own_stops])
            except Exception as e:
                unread = True
                self.say(f"stops of {pid} at the end", f"not read: {e}")
        if n:
            return f"停損還留著 {n} 張，腳本撤不掉，請到 CoinW App 的止盈止損撤掉" + ("。還有查不到的，看到的都撤掉" if unread else ""), n
        return ("停損查不到，不能確定有沒有留著。到 App 的止盈止損看，有就撤掉", None) if unread else ("", 0)

    def end(self):
        self.clock()
        for sig in SIGNALS:
            if sig is not None:
                signal.signal(sig, signal.SIG_IGN)   # a second Ctrl-C must not leave the position open
        if not self.sym:
            return
        self.drop, self.stopped, self.watching, self.step = None, None, False, None
        try:
            left = self.flat("END") if self.at_risk else {}
            time.sleep(2)
            rows, orders = self.rows(), self.open_orders()
            left.update({"positions": [p for p in rows if self.left(p)], "orders": None if orders is None else [o for o in orders if self.mine(o)]})
            yours = self.theirs(rows, orders)
        except Exception as e:
            left, yours, rows = {"unreadable": str(e)}, None, []
        if self.at_risk and (why := self.mode_changed()):   # C7 and C11 have you switch it: cut in between, it stays switched
            self.say("你現在要做", f"{why[0]}。{why[1]}")
        left.pop("yours", None)
        left.pop("stops", None)   # read once more
        stops, left["stops"] = self.stops_left({str(p["id"]) for p in rows})
        bad = {k: v for k, v in left.items() if v or v is None}
        if yours:
            self.say("NOT THIS SCRIPT'S, left alone", yours)
        if self.ends and not set(bad) - {"stops"}:
            self.say("STOP", self.ends)
        if not bad and not yours:
            self.say("END", "flat, nothing resting｜讀到的帳戶是空的：沒有部位、沒有掛單、沒有停損。還是請到 CoinW App 看一眼")
            return
        self.say("END", {**bad, **({"not this script's": yours} if yours else {})})
        if stops:
            self.say("停損", stops)
        if set(bad) == {"stops"} and not yours:
            self.status = 5
            return
        self.say("你現在要做", f"帳戶裡還有東西，或讀不到、不能確定。到 CoinW App 的合約：1) {self.v} 的多單和空單都平掉；2) 所有掛單都撤掉；"
                             "3) 再看一次都是空的。如果有你自己另外開的，那些你自己決定。清乾淨之前不要重跑")
        self.status = 5 if bad else self.status or 4

C13 = """
C13 is not run by this script: it is the full chain, gone through in the app on a machine whose gate is open.
  1  connect with a WRONG key: read the message on the connect box. Then the right one; then one in the split layout.
  2  a chase entry, then the exit (goes at market); one TWAP; an amount under one contract.
  3  kill the reconciler in the middle of a chase; start it again: the orphan order is cancelled.
  4  close all; close one symbol. Both once inside a funding settlement.
  5  position sources: a manual trade beside Blave's, close Blave's part by hand, flip by hand, close all by hand, change the key.
  6  a stop-loss fires beside a position of your own (yours at least as large): your part stays, the strategy's next
     exit sells none of it, nothing is bought back while its signal stays on. Then the same with close all.
  7  a second CoinW account on the same machine (coinw__a2): both trade, close all takes both.
"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True)
    ap.add_argument("--readonly-env", default="")
    ap.add_argument("--trade", action="store_true")
    ap.add_argument("--confirm", default="")
    ap.add_argument("--only", default="")
    ap.add_argument("--symbol", default="", choices=("",) + CANDIDATES)
    ap.add_argument("--log", default="")
    ap.add_argument("--margin", default="", choices=("", "cross", "isolated"), help="stop unless the account is in this margin mode")
    ap.add_argument("--c5-log", action="append", default=[], help="an earlier run's log with [C5 api], [C5 app] or [C5 stop] in it; can be given more than once")
    ap.add_argument("--settle-at", default="", help="C8: HH:MM UTC instead of the contract's next settlement")
    a = ap.parse_args(argv)
    if a.settle_at and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", a.settle_at):
        ap.error("--settle-at takes HH:MM")
    today = f"{datetime.now(timezone.utc):%Y-%m-%d}"
    if a.trade and a.confirm != today:
        sys.exit(f"--trade needs --confirm {today} (today, UTC)")
    run = Run(a)

    def stop(signum, _frame):
        run.timed_out = signum == getattr(signal, "SIGALRM", None)
        for sig in SIGNALS:
            if sig is not None:
                signal.signal(sig, signal.SIG_IGN)   # one is enough: the next would cut the closing short
        if run.on_wire:
            run.stopped = signum   # its answer first: what is on its way has to be known to be closed
        else:
            raise KeyboardInterrupt(f"signal {signum}")
    for sig in SIGNALS:
        if sig is not None:
            signal.signal(sig, stop)
    try:
        run.go({s.strip().upper() for s in a.only.split(",") if s.strip()}, a.symbol)
    except NotAlone as e:
        run.status = 4
        run.say("STOP", f"帳戶裡有不是這支腳本開的部位或掛單，停下來了：{e}。腳本只平自己開的，這些不會動。你處理完再重跑這一段。"
                        " (something on the account is not this script's: left alone)")
    except Quit as e:
        run.say("STOP", f"you stopped at {e}")
    except KeyboardInterrupt as e:
        if run.timed_out:
            run.say("STOP", "這一步超過說好的時間，停下來了，現在平掉、撤掉剩下的。不是當機，把紀錄檔貼給我們")
        else:
            run.say("CRASH", f"{type(e).__name__}: {e}")
        run.status = 3 if run.timed_out else 6
    except BaseException as e:  # noqa: B036 — Ctrl-C or a signal too: written down, then the account is closed
        run.say("CRASH", f"{type(e).__name__}: {e}")
        run.status = 6
    finally:
        run.end()
        run.say("FACTS", run.facts)
        run.say("EXIT", run.status)
    return run.status


if __name__ == "__main__":
    sys.exit(main())
