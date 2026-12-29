"""
President Futures (統一期貨) domestic futures orders — Unitrade API (`pip
install unitrade`). TXF / MXF / TMF market orders only. Companion reference:
references/president-broker.md (read it before any 統一 work).

Taiwan-broker shape, like lib/order_capital.py (NOT lib/order_TEMPLATE.py's
perp contract): quantities are 口 (lots), symbols are the canonical roots
TXF / MXF / TMF, the lib maps them to a month contract (TXFJ6 = TXF, J=Oct, 6=2026).

Design rules:
1. ENTRY → COMPUTED NEAR MONTH, CLOSE → THE ROW'S OWN CONTRACT. Contracts
   settle at 13:30 Taipei on the third Wednesday of their month (the backtest's
   TXFR1 series keeps the expiring month through that 13:30 close; its first
   new-month bar is the 15:00 evening session). New positions roll at the
   night session before it: from 15:00 the day before settlement entries go to
   the next month (entry_roll_at — why: see there). The computed contract must
   appear in the broker's get_domestic_contracts list, else the order is
   refused. A reduce/close goes to the productid of the position row it closes
   (lib/account_president's snapshot) with opencloseflag "1" (close only), and
   only after the snapshot confirms the side and the size: a reduce that would
   add to or reverse a position, or a snapshot whose read started less than
   ORDER_SETTLE_S after this contract's last send, is refused before the login
   (_claim: check + send marker under one machine-wide lock; the marker is
   written again right before the send, so a slow login does not eat the
   margin). An entry goes to the month already held for that root (never two
   months at once — covers the settlement window and holiday-postponed
   settlements), else the computed near month, and waits (EntryDeferred) while
   the snapshot has not caught up.
   NOT verified across a real settlement day.
2. SENT ≠ ACCEPTED ≠ FILLED. order() returning issend=True only means the
   request left this machine. Accepted = an on_reply for OUR seq with
   a success status code (0000/0001/0003/0004/0006 — live market orders
   answer 0004 directly). A fill = on_match rows for
   the orderno that reply carried (on_match has no seq). No fill seen within
   confirm_timeout returns status 'sent' with fill_qty 0 — an IOC the market
   did not take, or a fill not yet reported; the IOC-cancel report has never
   been observed (the test host never fills). Never resubmit on 'sent' — the
   reconciler parks the unfilled lots and claims them from the next caught-up
   snapshot (manager/reconciler._president_claim_pending) before any entry
   for that root goes out again.
3. NO CLIENT ORDER ID AT THE BROKER. `note` (≤10 chars) is only a label. A
   client_tag is refused locally if it was already sent today
   (state/president_order_tags.json, recorded once the broker took the send,
   under a cross-process lock held from the check to the record). A process
   killed between the send and the record leaves the tag reusable — the
   snapshot check on reduces is the backstop there.
4. HALTABLE + AUDITED + WINDOWED. guard.check_restart_stop first (it also refuses every
   order under HALT, closes outside the user's explicit close included); every
   send audits order_sent / order_error /
   order_filled. Outside the trading window (president_vault.session_window:
   Mon–Fri 08:30–14:00 / 14:45–05:15) every order is refused with SessionClosed
   before the login (order_denied_session): an entry on this machine's clock, a
   close on the clock checked against the api's (lib/tw_clock, the reconciler's
   close hold reads the same) — on this machine's clock when that is not measured.
5. ONE SESSION PER CALL, ALWAYS LOGGED OUT. Unitrade starts non-daemon
   threads at login; a process that skips logout() never exits. Concurrent
   logins with the worker's session were measured fine on the test host.
6. NO BROKER ATTRIBUTION, NO NATIVE STOP ORDERS, NO LIMIT LAYER here —
   place_stop_order / cancel_order / modify_order are stubs like
   order_capital's. The chase executor's limit functions are deliberately
   absent (not stubbed): lib.venue_wiring detects the limit layer by hasattr,
   and absence is what makes a chase request fall back to market loudly.

Credentials: president_account / president_password / president_test_url /
president_ca_path / president_ca_password (+ president_url for production,
switched on only by the binding flow's vault) — resolved by lib/president_vault.py.
"""

import json
import logging
import os
import re
import shutil
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha1

from lib import guard, president_vault
try:
    from lib.winreplace import atomic_replace
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): plain replace
    atomic_replace = os.replace
try:
    from lib.winreplace import load_json
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)
from lib.president_contracts import (MONTH_CODES, PROD_RE, ROOTS, TAIPEI,  # noqa: F401
                                     computed_near, entry_roll_at, front_month, prod_id,
                                     settlement_at)

_plain_errors = getattr(president_vault, "plain_errors", lambda fn: fn)   # not in an older vault (half-updated workspace)
guard.mark_money_process()  # Stop in the chat never kills this process (lib/guard)

_WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# lib/president_worker.py early-ticks on this (same path derivation there)
_REFRESH_FLAG = os.path.join(_WS, "state", "president_refresh")
_TAGS_PATH = os.path.join(_WS, "state", "president_order_tags.json")
# {productid: unix time of the last send} — read by the reduce check here and by
# manager/reconciler.py's Read-Your-Writes guard
LAST_ORDER_PATH = os.path.join(_WS, "state", "president_last_order_at.json")
SEND_LOCK_PATH = os.path.join(_WS, "state", "president_send.lock")
SDK_LOG_DIR = president_vault.SDK_LOG_DIR

_TAG_RE = re.compile(r"^[A-Za-z0-9]{1,10}$")
# Reply status codes, from unitrade 1.0.0.7 trade/dlogic (DLogic.*_CODE):
# 0000 委託成功, 0001 減量成功, 0002 刪單成功, 0003 部份成交, 0004 完全成交,
# 0006 改價成功; 9999 = an error reply (parse_error), ERR1/2/3/5 = 委託傳送失敗 /
# 尚未開盤 / 驗章失敗 / 已收盤. The official dtrade page shows a server reply
# 9902 "TTO0002:尚未開始接收委託或者不接受此種委託" — 99xx are rejections. The live account's first reply to a market IOC was
# already 0004 (10-02); the test host answers 0000 and never fills.
_ACCEPTED = {"0000", "0001", "0003", "0004", "0006"}
_CANCELED = {"0002"}  # 0001 (a reduction) is not terminal
# Live, 11-04 (QL229): 9868 "FUF0092 無足夠口數留倉平倉" — a close beyond the lots held (minus
# queued closes). Read as 'unknown' it was parked and the close sent again every round. The
# rest of 98xx stays 'unknown': what those codes mean is not documented.
_REDUCE_REJECTED = {"9868"}
# Live, 11-10 (TMFK6, 13:51): 9876 "FUT0083:該商品交易時間已結束" — a close after the day close.
# Read as 'unknown' it was parked; it is a plain refusal (not the over-close above: the lots are
# still open). Only safe together with the close hold (lib/tw_clock.close_hold) and the window
# gate below: a refused close is sent again at the next round, each send its own login.
# 9901 is the same refusal outside the session. Both raise SessionClosed with from_broker set (Wei
# 11-14): the broker itself said the market is shut — a holiday or a typhoon the clock cannot know —
# so close-all reports the close as failed (manager/flatten._refuse_tw_futures) and the reconciler
# waits for the next session instead of logging in every minute. 9902 and the other 99xx stay plain refusals.
_SESSION_REJECTED = {"9876", "9901"}
_SESSION_NOT_OPEN_RE = re.compile(r"statuscode=9902\b")   # 尚未開始接收委託: placed nothing either
# 9876 names one product (該商品交易時間已結束 — e.g. the expiring month after 13:30 on a settlement day,
# the other months still trading): only that contract waits, in this process, for the next session —
# _claim refuses it before its send marker and the login. 9901 (交易時間已結束) is the whole venue:
# the reconciler holds it (manager/reconciler._broker_shut_until).
_CONTRACT_REJECTED = "9876"
_contract_shut = {}   # productid -> machine epoch of the next session open

_tags_lock = threading.Lock()


try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt


@contextmanager
def _os_lock(path, timeout, what):
    """An exclusive OS lock on `path` (flock / msvcrt byte lock). The OS drops
    it when the holder exits or is killed, so there is no stale-file reclaim —
    and no reclaim race between two waiters (audit round 3 P2-1)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.time() + timeout
    try:
        while True:
            try:
                if fcntl:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.time() > deadline:
                    raise PresidentError(f"another 統一 order holds the {what} — retry")
                time.sleep(0.05)
        try:
            yield
        finally:
            try:
                if fcntl:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                else:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
    finally:
        os.close(fd)


def _reject_tag(kind, msg):
    try:
        from lib import reject_token
    except ImportError:  # half-updated workspace: the message goes out untagged
        return msg
    return reject_token.tag(kind, msg)


class PresidentError(Exception):
    """The broker refused or could not take an order; message carries its code/text. `refused`: the broker's own answer to the order."""
    refused = False


class EntryDeferred(PresidentError):
    """An entry in the settlement window that waits for a fresh snapshot to pick
    its month — a scheduled wait, not a failure; nothing was sent."""


class DuplicateOrder(PresidentError):
    """This client_tag was already sent today — refused before reaching the broker."""


class SessionClosed(PresidentError):
    """Outside this machine's 統一 trading window (president_vault.session_window; _check_window
    says which clock): refused before the login, nothing sent, nothing marked. The broker takes no order
    then, and a login it refuses would stop every later one (president_vault STOP).
    `from_broker` True: the broker answered the market is shut (_SESSION_REJECTED) — `code` its status;
    `contract` / `until` set when that one product waits (9876), not the venue."""
    from_broker = False
    code = None
    contract = None
    until = None


def _next_session_at():
    """Machine epoch of the next TAIFEX session open (lib/tw_clock, corrected clock); an hour from
    now on a workspace without it."""
    try:
        from lib import tw_clock
        s = tw_clock.skew() or 0
        return tw_clock.next_open(time.time() - s) + s
    except (ImportError, AttributeError):
        return time.time() + 3600


# ── near month (rule 1) ──────────────────────────────────────────────────────

def _require_listed(want, listed):
    listed = [str(x).upper() for x in (listed or [])]
    if want not in listed:
        raise PresidentError(f"contract {want} is not in the broker's contract list {listed} — "
                             f"not trading on a guess")
    return want


def near_month(root, listed, now=None):
    """The contract an entry goes to at `now` (tz-aware; default: now in
    Taipei). Raises if the computed contract is not in `listed` — the broker's
    own list is the check, never the fallback."""
    return _require_listed(computed_near(root, now), listed)


def entry_contract(root, rows, now=None):
    """The contract an entry for `root` goes to: the month already held for that
    root, if there is one; otherwise computed_near(). Adding where the position
    already is means the account never holds two months of a root (a read the
    reconciler refuses):
    - in the settlement window, a held expiring month is added to and settles
      with the rest at 13:30, instead of opening the next month beside it;
    - when a holiday postpones the settlement past the third Wednesday, the
      expiring month is still held and still listed after the computed roll —
      the calendar alone would open the next month beside it and pause trading
      for a day. The broker's contract list is the check (_require_listed): a
      held month the broker no longer lists is refused, never guessed around.
    A held month is only trusted from a snapshot read after the last send."""
    root = str(root).upper()
    # `rows` are the bot's rows (account_president.bot_position_rows): settled
    # residue and the user's own months are already left out
    held = sorted({r["productid"] for r in rows if r["root"] == root and r["net"]})
    if len(held) == 1:
        return held[0]
    if held:
        raise PresidentError(f"{root} is held in several months {held} — no entry until one settles")
    return computed_near(root, now)


def _book(root, book_months):
    """bot_rows' book_months for one root: None (calendar) or {root: months}."""
    return None if book_months is None else {str(root).upper(): set(book_months)}


def _entry_contract_checked(root, book_months=None):
    """entry_contract() on the worker snapshot, which must have been read after
    the last send settled — else a just-opened or just-closed month would be
    misread (EntryDeferred: the entry waits a round, nothing is sent)."""
    from lib.account_president import bot_position_rows
    ok, _q, _last = snapshot_caught_up()
    if not ok:
        raise EntryDeferred("the 統一 snapshot has not caught up with the last order — the entry "
                            "waits for it to pick its contract month")
    return entry_contract(root, bot_position_rows(book_months=_book(root, book_months)))


def _listed(api, root):
    resp = api.get_domestic_contracts(root, "F")
    if not resp or not resp.ok:
        err = president_vault.sanitize(getattr(resp, "error", "") or "no answer")
        raise PresidentError(f"get_domestic_contracts({root}) failed: {err}")
    return [c.prod_id for c in resp.data or []]


# = lib/capital_vault.MARKER_UNREADABLE_MAX_S: past this a still-unreadable marker raises.
MARKER_UNREADABLE_MAX_S = president_vault.ORDER_SETTLE_S * 15
_marker_unreadable_since = None


def _last_orders():
    return _read_last_orders()[0]


def _read_last_orders():
    """({productid: send time}, floor): `floor` is a send time to assume for EVERY contract when
    the file cannot be read — now while it is locked (nothing counts as caught up), its mtime
    when it does not parse (expires one settle window later). Locked past
    MARKER_UNREADABLE_MAX_S → PresidentError, so the reconciler's failed-read path reports it."""
    global _marker_unreadable_since
    try:
        d = load_json(LAST_ORDER_PATH, encoding="utf-8")
    except FileNotFoundError:
        d = {}
    except ValueError:
        d = None
    except OSError as e:
        now = time.time()
        if _marker_unreadable_since is None:
            _marker_unreadable_since = now
        if now - _marker_unreadable_since > MARKER_UNREADABLE_MAX_S:
            raise PresidentError(
                f"統一下單紀錄 {LAST_ORDER_PATH} 已 {int(now - _marker_unreadable_since)} 秒讀不到"
                f"({type(e).__name__}),無法確認部位是否已更新,本輪不下統一單 / the 統一 send "
                f"marker has been unreadable for {int(now - _marker_unreadable_since)} s; 統一 is "
                f"not traded until it can be read") from e
        return {}, now
    _marker_unreadable_since = None
    if isinstance(d, dict):
        return d, 0.0
    try:
        return {}, os.path.getmtime(LAST_ORDER_PATH)
    except OSError:
        return {}, time.time()


def last_order_at(productid=None):
    """Unix time of the last send (for `productid`, or any), 0.0 if none."""
    d, floor = _read_last_orders()
    vals = [d.get(productid)] if productid else list(d.values())
    return max([float(v) for v in vals if isinstance(v, (int, float))] + [floor])


def snapshot_caught_up(productid=None):
    """(ok, query_started_at, last_send): the worker's last read STARTED at
    least ORDER_SETTLE_S after the last send (to `productid`, or to anything).
    The query start, not the write time: a read that began before the send and
    finished after it still shows the old position."""
    from lib.account_president import get_query_started_at
    q = get_query_started_at()
    last = last_order_at(productid)
    return (not last or q >= last + president_vault.ORDER_SETTLE_S), q, last


def _send_lock():
    """One machine-wide lock around "check the snapshot → write the send
    marker": two processes (the reconciler and a flatten, an agent script…)
    must not both pass the same snapshot check. Held for milliseconds — the
    marker is written before the login, so the second holder sees it and is
    refused by snapshot_caught_up until the worker has read past the send."""
    return _os_lock(SEND_LOCK_PATH, 30, "send lock")


def _claim(symbol, action, lots, intent, book_months=None):
    """Pick the contract and write its send marker under the machine-wide lock
    — every order path (reconciler, flatten, agent scripts) comes through here
    before logging in. Returns the productid."""
    with _send_lock():
        pid = (_checked_close(symbol, action, lots, book_months) if intent == "reduce"
               else _entry_contract_checked(symbol, book_months))
        until = _contract_shut.get(pid)
        if until is not None and time.time() < until:
            e = SessionClosed(f"統一 answered {pid} is not trading (9876) — not sent before the next session")
            e.from_broker, e.code, e.contract, e.until = True, _CONTRACT_REJECTED, pid, until
            raise e
        _marked.pop(pid, None)   # a new order: its first mark records what was there before
        _mark_order_sent(pid)
    _request_snapshot_refresh()  # the worker re-reads once the send has settled
    return pid


def _mark_order_sent(productid):
    """Raises when the marker cannot be written: an order the guards cannot see
    is an order that may be sent twice, so nothing is sent without it. The same when the
    markers cannot be read: writing this one alone would drop the other months' markers."""
    d, floor = _read_last_orders()
    if floor:
        if time.time() - floor < president_vault.ORDER_SETTLE_S:
            raise PresidentError("統一下單紀錄讀不到,這張單沒有送出,下一輪會再試 / the 統一 send "
                                 "markers could not be read — not sending; retried next round")
        d = {}  # not JSON, and every send it could have held has settled: start over
    # the marker before this order: its first mark (_claim) keeps it, the re-mark right before the send
    # (_send) only moves the time
    _marked[productid] = (_marked[productid][0] if productid in _marked else d.get(productid), time.time())
    d[productid] = _marked[productid][1]
    try:
        president_vault.replace_json(LAST_ORDER_PATH, d)
    except OSError as e:
        raise PresidentError(f"the send marker could not be written ({type(e).__name__}) — "
                             f"not sending")


_marked = {}   # productid -> (the marker before this process's current order, the last one it wrote)


def _unmark_order_sent(productid):
    """Put back the marker this process's send replaced — only for an order 統一 certainly never
    placed (the login refused, or a 9876 / 9901 / 9902 rejection). Off hours the worker reads
    nothing, so a marker left behind would hold every later close as not caught up. Best effort:
    left in place it only waits; a later send's marker is never touched."""
    prev, mine = _marked.pop(productid, (None, None))
    if mine is None:
        return
    try:
        with _send_lock():
            d, floor = _read_last_orders()
            if floor or d.get(productid) != mine:
                return
            if prev is None:
                d.pop(productid, None)
            else:
                d[productid] = prev
            president_vault.replace_json(LAST_ORDER_PATH, d)
    except (OSError, PresidentError) as e:
        logging.warning(f"president: send marker of {productid} not restored ({type(e).__name__}: {e})")


def _checked_close(symbol, action, lots, book_months=None):
    """The productid a close of `lots` by `action` goes to — only when the
    snapshot shows a position on the other side, at least that large, read
    after this contract's last order settled. Anything else is refused (never
    sent). Call under _send_lock()."""
    from lib.account_president import bot_position_rows
    sym = str(symbol).upper()
    if not PROD_RE.match(sym) and sym not in ROOTS:
        raise ValueError(f"{symbol!r} is not TXF/MXF/TMF or a month contract code")
    # the bot's rows only: a settled month (cash-settled) or the user's own month is
    # never closed, and its presence does not block closing the bot's
    rows = bot_position_rows(book_months=_book(sym[:3], book_months))
    hits = [r for r in rows if (r["productid"] == sym if PROD_RE.match(sym) else r["root"] == sym)]
    if not hits:
        raise PresidentError(f"no open {sym} position in the 統一 snapshot — nothing to close")
    if len(hits) > 1:
        raise PresidentError(f"{sym} is open in several months {sorted(r['productid'] for r in hits)} "
                             f"— close each by its contract code, not the root")
    row = hits[0]
    ok, _q, _last = snapshot_caught_up(row["productid"])
    if not ok:
        raise PresidentError(f"the 統一 snapshot was read before the last {row['productid']} order "
                             f"settled — not closing on positions that may already have changed; "
                             f"retry shortly")
    net = int(row["net"])
    side = "long" if net > 0 else "short"
    if action != ("sell" if net > 0 else "buy"):
        raise PresidentError(f"{row['productid']} is {side} {abs(net)} — a {action} would add to it, "
                             f"not close it; refused")
    if lots > abs(net):
        raise PresidentError(f"closing {lots} lots of {row['productid']} but only {abs(net)} held "
                             f"({side}) — refused rather than open the other side")
    return row["productid"]


# ── local duplicate guard (rule 3) ───────────────────────────────────────────

_TAGS_BUSY = ("統一期貨的防重複下單紀錄暫時讀不到(被其他程式占用),這張單沒有送出,下一輪會自動再試 / "
              "the 統一 duplicate-order record is busy (another program holds it): this order was not "
              "sent and is retried next round")
_TAGS_BROKEN_TODAY = ("這張統一期貨進場單沒有送出:防重複下單紀錄今天(台北時間)損壞了,今天帶編號的進場單都不送,"
                      "午夜後自動恢復 / this 統一 entry was not sent: the duplicate-order record broke today "
                      "(Taipei time), so tagged entries are refused until midnight Taipei, when it clears by itself")


def _write_tags(book):
    tmp = _TAGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(book, f)
    atomic_replace(tmp, _TAGS_PATH)


def _tags_today():
    """(today, today's sent tags, sealed). Locked → PresidentError (clears next round). Not a
    book, last written before today (mtime, Taipei) → it cannot hold a tag of today's: set aside
    as .corrupt, empty. Written today → set aside too, and a fresh book is sealed for the day:
    today's earlier entry tags are lost, so no entry goes out until tomorrow, while closes are
    still checked against and recorded in the sealed book. The broken file is copied aside and
    then replaced, never moved first: at every moment the path holds the broken book or its
    replacement, so a failed or interrupted write still finds the broken one next time (an
    absent book would read as "no tags", unsealed). Call under the book's lock."""
    today = datetime.now(TAIPEI).strftime("%Y-%m-%d")
    try:
        book = load_json(_TAGS_PATH, encoding="utf-8")
    except FileNotFoundError:
        book = {}
    except ValueError:
        book = None
    except OSError as e:
        raise PresidentError(f"{_TAGS_BUSY} ({type(e).__name__})") from e
    if not isinstance(book, dict):
        try:
            written = datetime.fromtimestamp(os.path.getmtime(_TAGS_PATH), TAIPEI).strftime("%Y-%m-%d")
        except OSError:
            written = today
        sealed = written == today
        fresh = {"date": today, "tags": [], **({"sealed": True} if sealed else {})}
        try:
            shutil.copyfile(_TAGS_PATH, _TAGS_PATH + ".corrupt")
            _write_tags(fresh)
        except OSError as e:
            raise PresidentError(f"{_TAGS_BUSY} ({type(e).__name__})") from e
        return today, [], sealed
    if book.get("date") != today:
        return today, [], False
    tags = book.get("tags", [])
    return today, (tags if isinstance(tags, list) else []), book.get("sealed") is True


@contextmanager
def _tag_guard(tag, intent="entry"):
    """Check `tag` against today's sends, hold a cross-process lock until the
    caller records it (only once the broker took the order) or gives up.
    A sealed book (broken earlier today) refuses entries until tomorrow."""
    if tag is None:
        yield lambda: None
        return
    with _os_lock(_TAGS_PATH + ".lock", 30, "client_tag book"):
        today, tags, sealed = _tags_today()
        if sealed and intent != "reduce":
            raise PresidentError(_TAGS_BROKEN_TODAY)
        if tag in tags:
            raise DuplicateOrder(f"client_tag {tag!r} was already sent today — refused (the broker "
                                 f"has no client order id to deduplicate on)")

        def record():
            # the broker already took the order: a book unreadable now still gets this tag,
            # merged with the ones read at the check, never written down to this tag alone
            # Nothing raises out of here: the order is already out, and an exception would skip
            # the caller's wait for the fill report.
            try:
                day, now_tags, now_sealed = _tags_today()
            except (PresidentError, OSError):
                day, now_tags, now_sealed = today, [], sealed
            same_day = day == today
            have = (now_tags if same_day else []) + tags
            book = {"date": today, "tags": list(dict.fromkeys(have + [tag]))}
            if sealed or (same_day and now_sealed):
                book["sealed"] = True
            try:
                _write_tags(book)
            except OSError as e:
                logging.error(f"president: client_tag {tag!r} sent but not recorded in {_TAGS_PATH} "
                              f"({type(e).__name__}: {e}) — a retry with this tag today is not caught")
        yield record


def _tag_for(client_order_id):
    """A ≤10-char note from a caller's id: itself if it fits, else a digest."""
    cid = str(client_order_id)
    return cid if _TAG_RE.match(cid) else "c" + sha1(cid.encode()).hexdigest()[:9]


# ── session + send + confirm ─────────────────────────────────────────────────

def _logout(api):
    """Never raises: what the order came to is known by now, and an error here would take its place."""
    try:
        api.logout()
    except Exception as e:
        logging.warning(f"president: logout failed ({type(e).__name__}: {president_vault.sanitize(e)})")


@contextmanager
def _session(env):
    # credentials and the host come from the workspace .env and vault, never from `env`
    api = president_vault.login(president_vault.resolve(), SDK_LOG_DIR)
    try:
        yield api
    finally:
        _logout(api)


@contextmanager
def _off_hours_session(env, fields):
    """_session for the user's close outside the window: a login the broker refuses because it
    is shut (president_vault.OFF_HOURS_KINDS), or maintenance, is SessionClosed — the close
    failed on a shut market, no login stop and no venue_login_blocked."""
    try:
        api = president_vault.login(president_vault.resolve(), SDK_LOG_DIR, off_hours=True)
    except president_vault.LoginError as e:
        if e.kind not in president_vault.OFF_HOURS_KINDS + ("MAINTENANCE",):
            raise
        guard.audit("order_error", error=f"login refused off hours ({e.kind})", **fields)
        raise SessionClosed(f"統一 refused the login outside the trading window ({e.kind}) — "
                            f"{fields['intent']} {fields['symbol']} not sent") from None
    try:
        yield api
    finally:
        _logout(api)


def _request_snapshot_refresh():
    try:
        with open(_REFRESH_FLAG, "w"):
            pass
    except OSError:
        pass  # the worker's 60 s poll still covers it


class _Reports:
    """on_reply / on_match collector. The SDK hands on_reply the SAME mutable
    object on every update, so fields are copied at callback time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.replies = {}   # seq -> [dict]
        self.matches = {}   # orderno -> {matchseq: (qty, price)}

    def on_reply(self, r):
        row = {k: getattr(r, k, None) for k in
               ("seq", "orderno", "statuscode", "orderstatus", "matchqty", "nomatchqty", "productid")}
        with self.lock:
            self.replies.setdefault(str(row["seq"] or "").strip(), []).append(row)

    def on_match(self, m):
        with self.lock:
            self.matches.setdefault(str(m.orderno), {})[str(m.matchseq)] = (
                int(m.matchqty or 0), float(m.matchprice or 0))

    def latest(self, seq):
        with self.lock:
            rows = self.replies.get(seq) or []
            return dict(rows[-1]) if rows else None

    def fills(self, orderno):
        with self.lock:
            return list((self.matches.get(str(orderno)) or {}).values())


def _in_trading_window():
    window = getattr(president_vault, "session_window", None)
    return window is None or window() is not None  # an older vault: no gate, as before


def _close_window_open():
    """A close reads the window on the clock the reconciler's close hold reads (lib/tw_clock):
    on the machine's own clock a fast or slow one refused closes the hold had let through,
    silently. Not measured: the machine's own clock, as the hold."""
    window = getattr(president_vault, "session_window", None)
    if window is None:
        return True
    try:
        from lib import tw_clock
        s = tw_clock.skew()
    except (ImportError, AttributeError):  # half-updated workspace: sent, as before
        return True
    if s is None:
        return window() is not None
    return window(datetime.fromtimestamp(time.time() - s, president_vault.TAIPEI)) is not None


def _check_window(fields):
    close = fields["intent"] == "reduce"
    if not (_close_window_open() if close else _in_trading_window()):
        clock = "the corrected clock" if close else "this machine's clock"
        guard.audit("order_denied_session", **fields)
        raise SessionClosed(
            f"統一期貨 takes no order now: outside the trading window (Mon–Fri "
            f"{president_vault.DAY_WINDOW[0]:%H:%M}–{president_vault.DAY_WINDOW[1]:%H:%M}, "
            f"{president_vault.NIGHT_WINDOW[0]:%H:%M}–{president_vault.NIGHT_WINDOW[1]:%H:%M} Taipei, "
            f"{clock}) — "
            f"{fields['intent']} {fields['symbol']} not sent, no login")


def _check_halt(fields):
    if fields["intent"] == "entry" and guard.halted():
        guard.audit("order_denied_halt", **fields)
        raise guard.Halted(
            f"state/HALT is set ({guard.halt_info()}) — entry order for {fields['symbol']} refused "
            f"before reaching 統一. Trading is paused. Only the user resumes trading "
            f"(啟動下單 on the 自動下單 page); never clear the halt for them. "
            f"The one exception is the user's own program: python3 -m lib.halt_release (AGENTS.md › Kill Switch).")


def _send(api, obj, reports, fields):
    """The one path an order leaves this machine through. Returns its seq, None when the send raised: the order may be out."""
    api.dtrade.on_reply = reports.on_reply
    api.dtrade.on_match = reports.on_match
    # again, right before the send: the marker taken before the login holds the
    # place against a concurrent close, but a slow login (up to LOGIN_TIMEOUT_S)
    # would eat the settle margin if the guard counted from it
    with _send_lock():
        # inside the lock: the wait for it is time in which the user can stop trading
        guard.check_restart_stop(fields["intent"], fields)
        guard.check_hand_wired_account("president", fields["intent"], fields)
        guard.audit("order_attempt", **fields)   # before the marker is renewed below: a stop raised here does not move it
        _mark_order_sent(obj.productid)
    try:
        resp = api.dtrade.order(obj)
    except Exception as e:
        # raised, it would read as not sent and go again
        err = f"{type(e).__name__}: {president_vault.sanitize(e)}"
        guard.audit("order_unknown_status", seq=None, error=err, **fields)
        logging.error(f"president {fields['action']} {fields['symbol']} {fields['qty']}: {err} at the send — not resent")
        _request_snapshot_refresh()
        return None
    if not resp.issend:
        _request_snapshot_refresh()  # nothing went out: let the worker clear the marker's hold
        # a signing failure's text carries the national id — never pass it on raw
        err = president_vault.sanitize(resp.errormsg)
        guard.audit("order_error", code=resp.errorcode, error=err, **fields)
        raise PresidentError(f"order not sent: {resp.errorcode} {err}")
    seq = str(resp.seq).strip()
    guard.audit("order_sent", seq=seq, **fields)
    _request_snapshot_refresh()
    return seq


def _await(reports, seq, lots, timeout, fields):
    deadline = time.time() + timeout
    ack = None
    while time.time() < deadline:
        ack = reports.latest(seq)
        if ack and ack["statuscode"] not in (None, "", "STAR"):
            break
        time.sleep(0.05)
    code = (ack or {}).get("statuscode")
    unknown = False
    if ack and code not in _ACCEPTED and code not in _CANCELED:
        err = president_vault.sanitize(ack.get("orderstatus"))
        if code in _REDUCE_REJECTED:
            guard.audit("order_error", seq=seq, code=code, error=err, **fields)
            e = PresidentError(_reject_tag("reduce_only_rejected", f"統一 rejected the close: statuscode={code} {err}"))
            e.refused = True
            raise e
        if code in _SESSION_REJECTED:
            guard.audit("order_error", seq=seq, code=code, error=err, **fields)
            e = SessionClosed(f"統一 rejected the order: statuscode={code} {err}")
            e.from_broker, e.code = True, code
            if code == _CONTRACT_REJECTED:
                e.contract = fields["symbol"]
                _contract_shut[e.contract] = e.until = _next_session_at()
            raise e
        if str(code).startswith(("99", "ERR")):
            guard.audit("order_error", seq=seq, code=code, error=err, **fields)
            e = PresidentError(f"統一 rejected the order: statuscode={code} {err}")
            e.refused = True
            raise e
        # a code the SDK does not define: not a success, not a rejection — fills
        # still count if match rows arrive; otherwise 'unknown', never resent
        unknown = True
        guard.audit("order_unknown_status", seq=seq, code=code, error=err, **fields)
    orderno = (ack or {}).get("orderno")
    settled_at = None
    while orderno and time.time() < deadline:
        filled = sum(q for q, _ in reports.fills(orderno))
        if filled >= lots:
            break
        if filled or (reports.latest(seq) or {}).get("statuscode") in _CANCELED:
            # a partial fill or the IOC remainder's cancel: 1 s for trailing match rows
            settled_at = settled_at or time.time()
            if time.time() - settled_at >= 1.0:
                break
        time.sleep(0.05)
    rows = reports.fills(orderno) if orderno else []
    qty = sum(q for q, _ in rows)
    avg = sum(q * p for q, p in rows) / qty if qty else 0.0
    last = reports.latest(seq) or {}
    # the reply's own matchqty floors the fill: a match row that never arrived must
    # not turn a filled order into 'sent' (that reads as unfilled and invites re-entry)
    replied = int(last.get("matchqty") or 0)
    if replied > qty:
        qty, avg = replied, (avg if rows else 0.0)
    return {"seq": seq, "orderno": orderno,
            "status": "filled" if qty else ("unknown" if unknown else "sent"),
            "symbol": fields["symbol"], "fill_qty": float(qty), "avg_fill_price": avg,
            "ack": code, "statuscode": last.get("statuscode")}


def _place(env, sym, action, lots, intent, client_tag, confirm_timeout, book_months, fields, reports, off_hours):
    """Claim, log in, send, await: (result, seq). fields["symbol"] is the claimed contract."""
    from unitrade.unitrade import DOrderObject

    with _tag_guard(client_tag, intent) as record_tag:
        fields["symbol"] = _claim(sym, action, lots, intent, book_months)
        with (_off_hours_session(env, fields) if off_hours else _session(env)) as api:
            if intent == "entry":
                _require_listed(fields["symbol"], _listed(api, sym))
            accounts = api.get_accounts() or []
            if not accounts:
                raise PresidentError("統一 login returned no futures account")
            o = DOrderObject()
            o.actno = accounts[0]
            o.subactno = ""
            o.productid = fields["symbol"]
            o.bs = "B" if action == "buy" else "S"
            o.ordertype = "M"
            o.price = 0
            o.orderqty = lots
            o.ordercondition = "I"
            o.opencloseflag = "1" if intent == "reduce" else ""
            o.dtrade = "N"
            o.note = client_tag or "blave"
            seq = _send(api, o, reports, fields)
            record_tag()
            result = _await(reports, seq, lots, confirm_timeout, fields) if seq is not None else {
                "seq": None, "orderno": None, "status": "unknown", "symbol": fields["symbol"], "fill_qty": 0.0,
                "avg_fill_price": 0.0, "ack": None, "statuscode": None}
    return result, seq


@_plain_errors
def place_futures_market_order(env, symbol, action, lots, intent, client_tag=None,
                               confirm_timeout=15, book_months=None, user_close=False):
    """One market IOC order.

    symbol: TXF / MXF / TMF — an entry goes to the computed near month with
    opencloseflag "" (broker decides); a reduce goes to the held row's
    productid with opencloseflag "1" (close only), after _checked_close (a
    month code like TXFJ6 is also accepted for a reduce). action:
    'buy'|'sell'. lots: int ≥ 1. intent: 'entry'|'reduce', REQUIRED ('entry'
    is HALT-blocked). client_tag: ≤10 alphanumeric chars, refused if already
    sent today. book_months: the contract months ('2026-10') the caller's book
    holds for this root — only those rows are the bot's (a close goes to one of
    them, an entry adds to one or goes to the computed near month); None = no
    book, the calendar decides (lib/president_contracts).

    Returns {'status': 'filled'|'sent'|'unknown' (a code the SDK does not define, or
    the send raised: the order may be out), 'symbol' (the month contract),
    'fill_qty', 'avg_fill_price', 'seq', 'orderno', 'ack'}; raises
    PresidentError on refusal — SessionClosed, before any login, outside the
    trading window (president_vault.session_window). `user_close` (a reduce from the user's
    close-all, manager/flatten): no window — it goes to 統一 whatever the hour (Wei 11-16) and a
    shut market's refusal, the login's included, is SessionClosed."""
    if action not in ("buy", "sell"):
        raise ValueError(f"action must be 'buy' or 'sell', got {action!r}")
    if intent not in ("entry", "reduce"):
        raise ValueError(f"intent must be 'entry' or 'reduce', got {intent!r}")
    lots = int(lots)
    if lots < 1:
        raise ValueError(f"lots must be >= 1, got {lots}")
    sym = str(symbol).upper()
    if intent == "entry" and sym not in ROOTS:
        raise ValueError(f"an entry takes TXF/MXF/TMF (the lib picks the month), got {symbol!r}")
    if client_tag is not None and not _TAG_RE.match(str(client_tag)):
        raise ValueError(f"client_tag must be 1-10 alphanumeric chars, got {client_tag!r}")

    fields = {"venue": "president", "market": "futures", "symbol": sym, "action": action,
              "qty": lots, "unit": "lots", "intent": intent}
    guard.check_restart_stop(intent, fields)  # before the login
    guard.check_hand_wired_account("president", intent, fields)
    _check_halt(fields)
    off_hours = False
    if user_close and intent == "reduce":
        off_hours = not _close_window_open()
    else:
        _check_window(fields)  # before _claim: a refusal stamps no send marker and spends no tag
    if client_tag is not None:
        fields["client_tag"] = client_tag

    reports = _Reports()
    try:
        result, seq = _place(env, sym, action, lots, intent, client_tag, confirm_timeout, book_months,
                             fields, reports, off_hours)
    except PresidentError as e:
        if off_hours and (isinstance(e, SessionClosed) or _SESSION_NOT_OPEN_RE.search(str(e))):
            _unmark_order_sent(fields["symbol"])
        raise
    if result["status"] == "filled":
        guard.audit("order_filled", seq=seq, fill_qty=result["fill_qty"],
                    avg_fill_price=result["avg_fill_price"], **fields)
        _request_snapshot_refresh()
    logging.info(f"president {action} {fields['symbol']} {lots} lots → {result['status']} "
                 f"filled={result['fill_qty']} avg={result['avg_fill_price']:.2f} ack={result['ack']}")
    return result


# ── generic close-all support (manager/flatten.py) ───────────────────────────

def format_qty(env: dict, symbol: str, qty: float, price: float = None) -> str:
    """Lots are whole numbers; below 1 lot raises ValueError (flatten's dust-skip signal)."""
    lots = float(qty)
    if lots < 1:
        raise ValueError(_reject_tag("below_min_size", f"president: {qty} lots is below the 1-lot minimum"))
    return str(int(round(lots)))


def close_position_partial(env: dict, symbol: str, direction: str, qty: float,
                           client_order_id: str = None, book_months=None, user_close=False):
    """Reduce-only close of `qty` lots of the position held in `symbol` (TXF /
    MXF / TMF, or its month code). `direction` is the position being closed;
    book_months as in place_futures_market_order."""
    lots = int(round(float(qty)))
    if lots < 1:
        raise ValueError(f"president: {qty} lots is below the 1-lot minimum")
    action = "sell" if direction == "long" else "buy"
    result = place_futures_market_order(
        env, symbol, action, lots, intent="reduce",
        client_tag=_tag_for(client_order_id) if client_order_id else None,
        book_months=book_months, user_close=user_close)
    # the broker's own codes travel with the close as with an entry (the 10-02
    # live close came back without them: this mapping dropped them)
    return {
        "avg_price": result.get("avg_fill_price") or 0.0,
        "executed_qty": result.get("fill_qty") or 0.0,
        "exchange": "president",
        "resolved_symbol": result.get("symbol"),
        "status": result.get("status"),
        "ack": result.get("ack"),
        "statuscode": result.get("statuscode"),
        "seq": result.get("seq"),
        "orderno": result.get("orderno"),
    }


# ── not verified — deliberately unimplemented ────────────────────────────────

_NOT_VERIFIED = ("not verified on 統一期貨 — the live account has only ever placed market IOC entries "
                 "and close-only exits (close_position_partial); implement from a user-approved live "
                 "test, not from the docs alone.")


def cancel_order(*_args, **_kwargs):
    """刪單 (replace_order with replacetype 4)."""
    raise NotImplementedError(f"cancel_order is {_NOT_VERIFIED}")


def modify_order(*_args, **_kwargs):
    """改價/改量 (replace_order with replacetype m / 5)."""
    raise NotImplementedError(f"modify_order is {_NOT_VERIFIED}")


def place_stop_order(*_args, **_kwargs):
    """停損 — Unitrade has no stop / touch order type (L/M/P only)."""
    raise NotImplementedError("統一期貨 has no native stop order (order types L/M/P only) — "
                              "references/president-broker.md")
