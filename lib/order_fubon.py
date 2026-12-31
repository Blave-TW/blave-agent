"""
富邦期貨 (Fubon) domestic futures (TXF / MXF / TMF) order library, relayed through lib/fubon_worker.py, which holds
the machine's one login: this module never logs in and never sees a credential. Desktop only. While the fubon row of
lib/venue_traits has no "futures" mode every order is refused before anything is written.

Quantities are 口 (lots); symbols are the canonical roots, the worker picks the month contract among the months the
caller's book holds (book_months), never a month the user holds on their own, cuts a reduce to what can be closed of the
live position (CloseRefused: nothing), and refuses an entry against a month whose net on the account is the other way.

A request is taken by exactly one side: the worker renames .req → .taken before sending, this side renames
.req → .cancelled when it gives up. A request that timed out after the worker took it may have been sent —
OrderNotConfirmed, never resubmitted blind. The id starts with the digit the worker serves by: a close goes first.

Gates, in order, before a request file is written: verified, the single-order cap, the restart stop and the HALT
freeze, the account hold, an entry's guard.entry_blocked, an entry's lib/tw_clock.entry_hold. The worker checks them
again before it reads the account and right before it sends; the close passes held here travel in the request, for a reduce only.

One order holds at most max_lots() (富邦 refuses more, 8481324): the reconciler and flatten cap theirs before they
come here, and one over it is refused here — never split, so a parked send is always the whole request.

Market IOC, and for an entry a limit order that rests (LimitRun, worked by lib/execute's chase) once lib/venue_traits'
_FUBON_CHASE is on; while it is off an entry is one market order whatever the setting. No native stop yet (place_stop_order
refuses).
"""

import json
import logging
import math
import os
import re
import time
import uuid
from hashlib import sha1

from lib import fubon_vault, guard, president_contracts, reject_token, tw_clock, venue_traits
from lib.winreplace import atomic_replace, read_retry

guard.mark_money_process()  # Stop in the chat never kills this process (lib/guard)

FUTURES_VERIFIED = "futures" in venue_traits.verified_modes(venue_traits.FUBON)
CHASES = FUTURES_VERIFIED and bool(venue_traits.has("fubon", "limit_chase"))
UNVERIFIED = "unverified"
FUT_ROOTS = ("TXF", "MXF", "TMF")
# 富邦's cap on one market order: day measured (11 → 8481324); night is TAIFEX's rule, not measured at 富邦 yet
MAX_LOTS_DAY, MAX_LOTS_NIGHT = 10, 5
_WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORDERS_DIR = os.path.join(_WS, "state", "fubon_orders")
REFRESH_FLAG = os.path.join(_WS, "state", "fubon_refresh")
WORKER_HEARTBEAT = os.path.join(_WS, "state", "heartbeat", "fubon_worker")
WORKER_STALE_S = 30
_FUT_TAG_RE = re.compile(r"^[A-Za-z0-9]{1,6}$")
_REJECT_KINDS = {"8481301": reject_token.REDUCE_ONLY_REJECTED, "8481402": reject_token.SYMBOL_UNAVAILABLE,
                 "Symbol Name error": reject_token.SYMBOL_UNAVAILABLE}
# 富邦's own word that this session takes no order: the first always, the others only when our timetable agrees
_CLOSED, _NO_PREORDER = "8481001", ("8481771", "8481772")
RUN_OVER = "run_over"   # = lib/fubon_worker.RUN_OVER


class FubonError(Exception):
    """Raised when an order is refused or the worker reports an unexpected state. `refused`: 富邦's own answer to the order."""
    refused = False

    def __init__(self, msg="", code=None):
        super().__init__(msg)
        self.code = code


class OrderNotConfirmed(Exception):
    """Order was sent but its outcome never came back.
    It MAY still go through — query again before resubmitting."""


class WorkerUnavailable(FubonError):
    """lib/fubon_worker.py is not running, or did not take the request — nothing was sent."""


class WorkerBehind(WorkerUnavailable):
    """The worker running is from before an update and takes no limit request: nothing was sent, its restart is waited for."""


class SessionClosed(FubonError):
    """An entry outside the TAIFEX regular session or on a clock off past SKEW_BLOCK_S —
    nothing was sent (from_broker False). from_broker True: 富邦 refused the order because the market is shut."""
    from_broker = False


class RunOver(FubonError):
    """The worker ended this limit run (a close of the symbol, a new worker, the month or the session): nothing was sent, and
    nothing more of the run may be."""


class SnapshotNotSettled(FubonError):
    """The previous send on this machine is under ORDER_SETTLE_S old, so the worker's position
    read cannot show it yet — nothing was sent; ask again next round."""


def max_lots(now=None):
    """The most lots one order may hold now; the night's on a clock nobody has checked or one that is off."""
    skew = tw_clock.skew(now)
    if skew is None or abs(skew) > tw_clock.SKEW_BLOCK_S:
        return MAX_LOTS_NIGHT
    return MAX_LOTS_DAY if tw_clock.session_kind(now) == "day" else MAX_LOTS_NIGHT


def _worker_alive():
    try:
        age = time.time() - os.path.getmtime(WORKER_HEARTBEAT)
    except OSError:
        raise WorkerUnavailable("富邦 futures worker (lib/fubon_worker.py) is not running — nothing sent")
    if age > WORKER_STALE_S:
        raise WorkerUnavailable(f"富邦 futures worker heartbeat is {int(age)}s old — nothing sent")


def _takes_limits():
    """By its own word, in the heartbeat (lib/fubon_worker._beat)."""
    try:
        with read_retry(open, WORKER_HEARTBEAT, encoding="utf-8") as f:
            return f.read().strip() == "limits"
    except (OSError, ValueError):
        return False


def _write_request(req, ext=".req.json"):
    os.makedirs(ORDERS_DIR, exist_ok=True)
    path = os.path.join(ORDERS_DIR, req["id"] + ext)
    tmp = os.path.join(ORDERS_DIR, f".{req['id']}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(req, f)
    atomic_replace(tmp, path)  # the worker only lists whole names: never sees a half-written file


def _request_snapshot_refresh():
    """Ask the worker for an early re-read; it starts no sooner than ORDER_SETTLE_S after the last
    send (manager/flatten calls this while it waits for the snapshot to catch up)."""
    try:
        with open(REFRESH_FLAG, "w"):
            pass
    except OSError:
        pass


def _await_response(req_id, timeout, sent_ext=".req.json"):
    base = os.path.join(ORDERS_DIR, req_id)
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with open(base + ".resp.json", encoding="utf-8") as f:
                resp = json.load(f)
        except (OSError, ValueError):
            time.sleep(0.2)
            continue
        for ext in (".resp.json", ".taken"):  # answered: nothing reads them again
            try:
                os.remove(base + ext)
            except OSError:
                pass
        return resp
    try:
        os.rename(base + sent_ext, base + ".cancelled")
        return None  # never taken: nothing was sent
    except OSError:
        pass
    e = OrderNotConfirmed(f"富邦 worker took request {req_id} but did not answer within "
                          f"{timeout:.0f}s — it MAY have been sent; check positions before resending")
    e.contract = None  # the worker picks the month: not known here
    raise e


def _market_shut():
    """The weekly session table (corrected clock; holidays not known) says the market is shut, the pre-open
    included. An unreadable clock is not shut: the refusal stays a plain failure."""
    try:
        return tw_clock.queued_until() is not None
    except Exception:  # noqa: BLE001
        return False


# the worker's own refusals of a close (= lib/fubon_worker.CloseRefused): nothing was sent
NOT_HELD, TURNED, NOT_CLOSABLE = "not_held", "turned", "not_closable"
_CLOSE_WORDS = {
    NOT_HELD: {"zh": "{p}已經沒有 Blave 的部位，這次沒有平倉。", "cn": "{p}已经没有 Blave 的仓位，这次没有平仓。",
               "en": "Blave has no {p} position left, so nothing was closed."},
    TURNED: {"zh": "{p}的部位方向已經相反，平倉會變加碼，沒有送出。", "cn": "{p}的仓位方向已经相反，平仓会变加仓，没有送出。",
             "en": "The {p} position is now on the opposite side. Closing would add to it, so nothing was sent."},
    NOT_CLOSABLE: {"zh": "{p}的停損、平倉送不出去。請到富邦 app 看看，有掛著的平倉單就撤掉。",
                   "cn": "{p}的止损、平仓送不出去。请到富邦 app 看看，有挂着的平仓单就撤掉。",
                   "en": "Stops and closes of {p} can’t go out. Check the Fubon app and cancel any closing order left there."}}


# = lib/fubon_worker.LotsDiffer.code: the read right before the send makes no lot count
LOTS_DIFFER = "lots_differ"
_LOTS_DIFFER_WORDS = {"zh": "富邦的{p}口數對不上，先不送，對上再照訊號送。", "cn": "富邦的{p}口数对不上，先不送，对上再照信号送。",
                      "en": "Fubon’s {p} lot counts don’t match. Orders wait until they do."}


class CloseRefused(FubonError):
    """A close Blave did not send: `code` is one of _CLOSE_WORDS, its words are the user's."""


def refused_close(code, symbol):
    from lib.portfolio import _machine_lang
    lang = _machine_lang()
    e = CloseRefused(_CLOSE_WORDS[code][lang].format(p=fubon_vault.product(symbol, lang)), code=code)
    if code == NOT_CLOSABLE:
        e.wont_clear = "reduce"   # lib/portfolio._wont_clear: told the second time in a row, a minute later
    return e


def _refused(resp, fields):
    """The exception for a 'rejected' answer."""
    msg, code = str(resp.get("error") or "rejected"), resp.get("code")
    if code in _CLOSE_WORDS and not resp.get("from_broker"):
        return refused_close(code, fields["symbol"])
    if code == LOTS_DIFFER:
        from lib.portfolio import _machine_lang
        lang = _machine_lang()
        return FubonError(_LOTS_DIFFER_WORDS[lang].format(p=fubon_vault.product(fields["symbol"], lang)))
    if code == RUN_OVER:
        return RunOver(msg, code=code)
    if not resp.get("from_broker"):   # the worker's own check (nothing held, request expired, tag already sent…)
        return FubonError(f"Blave 沒送出這筆單：{msg}")
    if code == _CLOSED or (code in _NO_PREORDER and _market_shut()):
        e = SessionClosed(msg, code=code)   # 富邦's own words: manager/flatten shows them as its reply
        e.from_broker = True
        return e
    if code in _NO_PREORDER:   # in session: the order named the wrong one. A stop must not wait for the next session
        guard.audit("order_wrong_session", code=code, **fields)
    if code == "8481324":      # over the cap: max_lots is wrong about this session
        guard.audit("order_over_cap", code=code, **fields)
    e = FubonError(reject_token.tag(reject_token.from_code(code, _REJECT_KINDS), f"富邦 refused the order: {msg}"), code=code)
    e.refused = True
    return e


def _submit_futures(fields, client_tag, timeout, book_months=None, run_id=None):
    """The one path a futures order leaves this process through."""
    if not FUTURES_VERIFIED:
        guard.audit("order_denied_unverified", **fields)
        raise FubonError(f"富邦期貨下單程式還沒通過真帳驗證，{fields['symbol']} 的單沒有送出"
                         f"（{fields['intent']}）", code=UNVERIFIED)
    cap = max_lots()
    if fields["qty"] > cap:
        raise ValueError(f"富邦 takes at most {cap} lots in one market order now, got {fields['qty']} — send it in parts")
    guard.check_restart_stop(fields["intent"], fields)
    guard.check_hand_wired_account(venue_traits.FUBON, fields["intent"], fields)
    if fields["intent"] == "entry" and guard.entry_blocked():
        guard.audit("order_denied_halt", **fields)
        raise guard.Halted(
            f"state/HALT is set ({guard.halt_info()}) — entry order for {fields['symbol']} refused "
            f"before reaching 富邦. Only the user resumes trading "
            f"(啟動下單 on the 自動下單 page); never clear the halt for them. "
            f"The one exception is the user's own program: python3 -m lib.halt_release (AGENTS.md › Kill Switch).")
    if fields["intent"] == "entry":
        hold = tw_clock.entry_hold()
        if hold is not None:
            guard.audit("order_denied_session", why=hold["why"], **fields)
            why = (f"this machine's clock is {hold['skew']:+.0f} s off the api's" if hold["why"] == "clock"
                   else "outside the TAIFEX regular session")
            raise SessionClosed(f"富邦 entry {fields['symbol']} not sent: {why}", code=hold["why"])
    _worker_alive()
    try:   # the worker first waits out the send before this one: that must not come off the time to read and to fill
        timeout += max(0.0, fubon_vault.settled_at() - time.time())
    except fubon_vault.MarkerUnreadable:
        pass   # the worker defers it
    req = dict(fields, id=f"{0 if fields['intent'] == 'reduce' else 2}-{uuid.uuid4().hex}", client_tag=client_tag,
               halt_close_pass=fields["intent"] == "reduce" and guard.halt_closes_allowed(),
               close_all_pass=fields["intent"] == "reduce" and guard.close_all_granted(),
               book_months=None if book_months is None else sorted({str(m) for m in book_months}),
               created_at=time.time(), expires_at=time.time() + timeout, **({} if run_id is None else {"run_id": run_id}))
    guard.audit("order_attempt", **fields)
    _write_request(req)
    # past the worker's own deadline: a call of its may run CALL_TIMEOUT_S over it before it answers
    try:
        resp = _await_response(req["id"], timeout + 45)
    except OrderNotConfirmed as e:
        e.req = req["id"]
        raise
    if resp is None:
        guard.audit("order_error", error="worker did not take the request", **fields)
        raise WorkerUnavailable(f"富邦 worker did not take the {fields['symbol']} order within "
                                f"{timeout:.0f}s — nothing sent")
    if resp.get("status") == "deferred":
        raise SnapshotNotSettled(f"富邦 {fields['symbol']} not sent: {resp.get('error')}")
    if resp.get("status") == "rejected":
        raise _refused(resp, fields)
    if resp.get("status") == "unknown" and resp.get("ordno"):   # an order number: 富邦 took it, only its end is not known
        return dict(resp, status="sent", fill_qty=0.0)
    if resp.get("status") == "unknown":
        e = OrderNotConfirmed(f"富邦 did not say how the order ended ({resp.get('error')}) — it MAY "
                              f"have been sent; check positions before resending")
        e.contract, e.req, e.lots = resp.get("symbol"), req["id"], resp.get("lots")
        raise e
    return resp


def place_futures_market_order(env, symbol, action, lots, intent, client_tag=None,
                               confirm_timeout=30, book_months=None, run_id=None):
    """One market IOC order for TXF / MXF / TMF, relayed to the worker.

    action 'buy'|'sell'; lots int, 1 … max_lots(); intent 'entry'|'reduce' (required — 'reduce' is close-only and
    cut to what can be closed when it goes, CloseRefused when that is nothing); client_tag ≤6 alphanumeric chars, refused by the worker when
    already sent today. book_months: the contract months ('2026-12') the caller's book holds for this root — the
    worker trades only those, and an empty set means none. None (no book): the TAIFEX calendar decides, as
    lib/president_contracts.bot_rows. run_id: the LimitRun this entry is the rest of (RunOver when the worker has ended it).

    Returns {'status': 'filled'|'sent', 'symbol' (month contract), 'lots' (what went out: a close is cut to what can be closed
    right before it goes), 'fill_qty', 'avg_fill_price', 'broker_status', 'seqno', 'ordno', 'req' (the worker's record of it)}. 'sent' = taken with no fill (broker_status 'Cancelled': over, the market did not take it;
    a number, 'unknown': 富邦 had not said how it ended) — never resubmit on it. 'filled' with broker_status 'unknown' or a number:
    fill_qty lots are in and the rest may still be: treat the rest as unknown, never as not filled. avg_fill_price None on
    a fill: 富邦 gave no price. Raises FubonError on refusal,
    SnapshotNotSettled inside the previous send's settle window, guard.Halted on a gate, OrderNotConfirmed when the
    outcome is unknown."""
    if action not in ("buy", "sell"):
        raise ValueError(f"action must be 'buy' or 'sell', got {action!r}")
    if intent not in ("entry", "reduce"):
        raise ValueError(f"intent must be 'entry' or 'reduce', got {intent!r}")
    lots = int(lots)
    if lots < 1:
        raise ValueError(f"lots must be >= 1, got {lots}")
    sym = str(symbol).upper()
    if sym not in FUT_ROOTS:
        raise ValueError(f"symbol must be TXF/MXF/TMF (the worker picks the month), got {symbol!r}")
    if client_tag is not None and not _FUT_TAG_RE.match(str(client_tag)):
        raise ValueError(f"client_tag must be 1-6 alphanumeric chars, got {client_tag!r}")
    fields = {"venue": "fubon", "market": "futures", "symbol": sym, "action": action,
              "qty": lots, "unit": "lots", "intent": intent}
    result = _submit_futures(fields, client_tag, confirm_timeout, book_months, run_id)
    logging.info(f"fubon {action} {result.get('symbol')} {lots} lots → {result.get('status')} "
                 f"filled={result.get('fill_qty')}")
    return result


class LimitRun:
    """One entry of `lots` worked as limit orders through the worker. Raises RunOver when it may not go on, FubonError when
    nothing was sent, OrderNotConfirmed when an order may be out."""

    def __init__(self, symbol, action, lots, book_months=None):
        self.id, self.began, self.no = uuid.uuid4().hex, time.time(), 0
        self.contract, self.ended, self.orders, self._quote = None, {}, {}, None
        self.fields = {"venue": "fubon", "market": "futures", "symbol": symbol, "action": action, "qty": int(lots),
                       "unit": "lots", "intent": "entry"}
        self.months = None if book_months is None else sorted({str(m) for m in book_months})

    def _ask(self, kind, timeout, first="2-", **more):
        """The worker's answer. WorkerUnavailable: it never took the request; OrderNotConfirmed: it did, and did not answer."""
        _worker_alive()
        if not _takes_limits():
            raise WorkerBehind("富邦 futures worker is from before the update — nothing sent")
        req = {"id": first + uuid.uuid4().hex, "kind": kind, "run_id": self.id, "created_at": time.time(),
               "expires_at": time.time() + timeout, **more}
        _write_request(req, ".ask.json")
        resp = _await_response(req["id"], timeout + 45, ".ask.json")
        if resp is None:
            raise WorkerUnavailable(f"富邦 worker did not take {kind} within {timeout + 45:.0f}s — nothing sent")
        return resp

    def _sent(self, kind, lots, **more):
        fields = dict(self.fields, qty=int(lots))
        guard.check_restart_stop("entry", fields)
        guard.check_hand_wired_account(venue_traits.FUBON, "entry", fields)
        resp = self._ask(kind, 30, book_months=self.months, began=self.began, **fields, **more)
        status = resp.get("status")
        if status in (RUN_OVER, "closing"):
            raise RunOver(f"富邦 {self.fields['symbol']}: this limit run is over ({status})", code=status)
        if status == "deferred":
            raise SnapshotNotSettled(f"富邦 {self.fields['symbol']} not sent: {resp.get('error')}")
        if status == "rejected":
            raise _refused(resp, fields)
        return resp

    def open(self):
        """The month it works. After it the worker reads the best bid and ask."""
        if not CHASES:
            raise FubonError("富邦限價追價還沒開放，這筆單沒有送出", code=UNVERIFIED)
        try:
            self.contract = self._sent("limit_open", self.fields["qty"])["symbol"]
        except OrderNotConfirmed as e:   # it sends no order: a later round asks again
            raise SnapshotNotSettled(f"富邦 {self.fields['symbol']} not sent: the worker did not answer limit_open") from e
        return self.contract

    def place(self, lots, price, held=None):
        """The id of the order now out. `held`: what the account holds without it, by month — kept in the worker's record of it."""
        self.no += 1
        rid = f"{self.id}-{self.no}"
        self.orders[rid] = {"lots": int(lots), "at": time.time(), "ends": president_contracts.closes_at(self.contract)}
        try:
            resp = self._sent("limit_place", lots, rid=rid, price=int(price), held=held, held_at=self.began)
        except OrderNotConfirmed as e:
            e.rid = rid
            raise
        except Exception:   # nothing was sent
            del self.orders[rid]
            raise
        self.orders[rid].update({k: resp.get(k) for k in ("ordno", "seqno", "ends") if resp.get(k)})
        self._note(rid, resp)
        if resp.get("status") not in ("resting", "done"):
            e = OrderNotConfirmed(f"富邦 did not say whether a limit order of {lots} {self.contract} is out — do not resubmit")
            e.rid = rid
            raise e
        return rid

    def _note(self, rid, resp):
        if resp.get("status") == "done":
            self.ended[rid] = {"filled": int(resp.get("filled") or 0), "avg": float(resp.get("avg") or 0)}
        return self.ended.get(rid)

    def cancel(self, rid):
        """{filled, avg} by an order list read after the cancel, None: not known how it ended."""
        if rid in self.ended:
            return self.ended[rid]
        return self._note(rid, self._ask("limit_cancel", 20, first="1-", rid=rid))

    def look(self, rid=None):
        """What the worker knows by itself: {status, ended, over, bid, ask}. RunOver once the run may not go on."""
        resp = self._ask("limit_status", 5, rid=rid)
        self._quote = (time.monotonic(), (resp["bid"], resp["ask"]) if resp.get("bid") and resp.get("ask") else None)
        if resp.get("over"):
            raise RunOver(f"富邦 {self.fields['symbol']}: this limit run is over", code=RUN_OVER)
        return resp

    def bbo(self):
        """(best bid, best ask), None when there is no live quote: a trial match, one side empty, the stream down."""
        if self._quote is None or time.monotonic() - self._quote[0] > 0.5:
            self.look()
        return self._quote[1]

    def end(self):
        """Before the symbol is let go of: what filled counts as a send, here too when the worker does not answer."""
        try:
            if self._ask("limit_end", 20, first="1-").get("status") == "ended":
                return
        except (FubonError, OrderNotConfirmed) as e:
            logging.warning(f"fubon limit run of {self.fields['symbol']} not ended by the worker ({e})")
        if self.orders:
            fubon_vault.mark_order_sent()


def _below_one_lot(qty):
    # the token is what flatten and close_symbol count as dust
    return ValueError(reject_token.tag(reject_token.BELOW_MIN_SIZE, f"fubon: {qty} lots is below the 1-lot minimum"))


def format_qty(env: dict, symbol: str, qty: float, price: float = None) -> str:
    """Lots are whole numbers; below 1 lot raises ValueError (flatten's dust-skip signal)."""
    if float(qty) < 1:
        raise _below_one_lot(qty)
    return str(math.floor(float(qty) + 0.5))


def close_position_partial(env: dict, symbol: str, direction: str, qty: float,
                           client_order_id: str = None, book_months=None):
    """Close-only exit of `qty` lots (at most max_lots()) of the futures position held in `symbol`;
    `direction` is the position being closed; book_months as in place_futures_market_order. status 'unknown':
    the worker took it and its outcome never came back — it may have filled."""
    lots = math.floor(float(qty) + 0.5)  # round-half-up, as the reconciler; NOT round()
    if lots < 1:
        raise _below_one_lot(qty)
    tag = None
    if client_order_id:
        cid = str(client_order_id)
        tag = cid if _FUT_TAG_RE.match(cid) else "c" + sha1(cid.encode()).hexdigest()[:5]
    try:
        result = place_futures_market_order(env, symbol, "sell" if direction == "long" else "buy",
                                            lots, intent="reduce", client_tag=tag,
                                            book_months=book_months)
    except OrderNotConfirmed as e:
        logging.error(f"fubon close {symbol} {lots} lots: outcome unknown — {e}")
        result = {"status": "unknown", "fill_qty": 0.0, "symbol": getattr(e, "contract", None),
                  "error": str(e), "req": getattr(e, "req", None), "lots": getattr(e, "lots", None)}
    return {"avg_price": result.get("avg_fill_price") or 0.0,
            "executed_qty": result.get("fill_qty") or 0.0,
            "exchange": "fubon",
            "resolved_symbol": result.get("symbol"),
            "status": result.get("status"),
            "broker_status": result.get("broker_status"),
            "seqno": result.get("seqno"),
            "ordno": result.get("ordno"),
            "req": result.get("req"),
            "sent_qty": int(result.get("lots") or lots)}   # under `qty` where fewer could be closed


# ── not verified — deliberately unimplemented ────────────────────────────────

_NOT_VERIFIED = ("not verified on 富邦 — only market IOC entries and close-only exits are "
                 "written; implement from a user-approved live run, not from the docs alone.")


def cancel_order(*_args, **_kwargs):
    raise NotImplementedError(f"cancel_order is {_NOT_VERIFIED}")


def modify_order(*_args, **_kwargs):
    raise NotImplementedError(f"modify_order is {_NOT_VERIFIED}")


def place_stop_order(*_args, **_kwargs):
    """停損 — 富邦 has broker-side conditional orders; Blave does not place them yet."""
    raise NotImplementedError("Blave places no broker-side stop at 富邦 yet — references/fubon-broker.md")
