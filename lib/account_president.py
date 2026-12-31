# Account library for President Futures (統一期貨) — domestic futures account.
#
# Never talks to the broker: lib/president_worker.py holds the machine's one
# long-lived Unitrade login and writes state/president_account.json; this
# module reads that snapshot, so the platform readers never log in (and never
# hold the trading or certificate password).
#
# No get_flows: Unitrade has no deposit/withdrawal query (API/daccount lists
# margin, positions, unliquidated, combine, net — nothing else), so the
# platform falls back to flagging equity jumps as 資金異動, as it does for 群益.
# See references/president-broker.md.
import hashlib
import json
import logging
import os
import time
try:
    if __package__ == "lib":  # never a same-named file elsewhere on sys.path
        from lib.winreplace import load_json, read_retry
    else:  # run as a script: lib/ is sys.path[0]
        from winreplace import load_json, read_retry
except ImportError:  # half-updated workspace (an older lib/winreplace.py): no read retry
    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)

    def read_retry(read):
        return read()

try:
    from lib import president_contracts as _contracts
except ImportError:  # loaded with lib/ itself on sys.path
    import president_contracts as _contracts
try:
    from lib import president_vault as _vault   # its .env parser: this module never logs in
except ImportError:
    import president_vault as _vault
try:
    from lib import venue_errors
except ImportError:
    venue_errors = None

_SNAPSHOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "state", "president_account.json")
_STALE_S = 300  # worker cadence is 60 s; 5 misses = stale
_manual_logged = set()  # (productid, net) already logged by this process
ROOTS = ("TXF", "MXF", "TMF")


class SnapshotUnavailable(RuntimeError):
    """No snapshot, or none newer than _STALE_S: the worker is down or backing off (its backoff
    reaches 5 min). classify() → TRANSIENT."""


class OtherAccount(SnapshotUnavailable):
    """The snapshot is of the account bound before this one: its worker still writes."""


class WorkerError(RuntimeError):
    """The worker's snapshot says its read failed. `error_class` is the class it wrote
    (lib/president_worker.error_class); None from a worker that predates the field."""

    def __init__(self, msg, error_class=None):
        super().__init__(msg)
        self.error_class = error_class


def _read_snapshot():
    try:
        snap = load_json(_SNAPSHOT, encoding="utf-8")
    except FileNotFoundError:
        raise SnapshotUnavailable("president snapshot missing — is the 統一期貨 worker "
                                  "(lib/president_worker.py) running?")
    age = time.time() - snap.get("read_at", 0)
    if age > _STALE_S:
        raise SnapshotUnavailable(f"president snapshot stale ({int(age)}s old) — 統一期貨 worker down?")
    if not snap.get("ok"):
        raise WorkerError(f"president worker error: {snap.get('error')}", snap.get("error_class"))
    # a snapshot without key_fp (a worker older than this lib) is read as before: only the account id waits for one
    # (get_account_id), never a close
    if snap.get("key_fp") and _bound_tag() not in (None, snap["key_fp"]):
        raise OtherAccount("president snapshot is of the account bound before — waiting for the worker's first read "
                           "of this one")
    return snap


def account_tag(account):
    """Which login a worker snapshot is of (its `key_fp`; lib/president_worker.account_tag is the same line), against
    .env's president_account: enough to tell two accounts apart, too short to get the id back from. None = no account."""
    account = str(account or "").strip().upper()
    return hashlib.sha256(f"president-login-v1\0{account}".encode()).hexdigest()[:4] if account else None


def _bound_tag():
    """account_tag of .env's account; None = none bound."""
    try:
        return account_tag(read_retry(_vault.read_env).get("president_account"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise SnapshotUnavailable(f"president: .env unreadable ({type(e).__name__}) — not read")


def get_equity(env: dict) -> dict:
    """權益數 (get_margin optequity), TWD — matched the broker's app on the live
    account (10-02). Also: available (ordcexcess 可動用), initial_margin (iamt
    原始), maintenance_margin (mamt 維持), margin_updated_at (epoch seconds the
    worker parsed from update_date/time). A 查無資料 answer is an error here,
    never a 0 equity."""
    snap = _read_snapshot()
    if snap.get("equity") is None:
        raise RuntimeError(f"president: no margin data ({snap.get('margin_error') or 'empty'}) — "
                           f"equity unknown")
    out = {"equity": snap["equity"], "currency": "TWD", "accounts": {"futures": snap["equity"]}}
    for k in ("available", "initial_margin", "maintenance_margin", "margin_updated_at"):
        if snap.get(k) is not None:
            out[k] = snap[k]
    return out


def position_rows():
    """Futures rows as the worker read them, one per contract month:
    [{'root', 'productid', 'net'(signed lots), ...}] — lib/order_president
    closes by a row's own productid.

    Net = current_buy_open_position − current_sell_open_position (matched the
    broker's app on the live account, 10-02; ot_qty did not)."""
    return list(_read_snapshot().get("positions", []))


def positions_from_no_data():
    """True when the last snapshot's empty position list came from a 查無資料 answer (the worker takes
    that as flat only with no margin in use; see president_worker.read_account). manager/flatten asks:
    an empty list like that never wipes a book that still holds rows."""
    return bool(_read_snapshot().get("positions_no_data"))


def bot_position_rows(now=None, book_months=None):
    """The held rows the bot trades on (lib/president_contracts.bot_rows) —
    what the reconciler reads, what flatten reads and what the order lib
    checks a close against. Settled residue of an expired month is dropped
    (logged, never closed — it was cash-settled); a month the bot does not
    trade (the user's own, opened in the app) is left out (logged once per
    position), so it neither blocks the bot's rows nor gets closed by them.
    book_months: the bot's book months per root (see bot_rows) — without it
    the calendar decides which months are the bot's."""
    return split_position_rows(now, book_months)[0]


def split_position_rows(now=None, book_months=None):
    """(keep, residue, manual) — bot_position_rows plus what it left out."""
    snap = _read_snapshot()
    keep, residue, manual = _contracts.bot_rows(snap.get("positions", []), snap.get("listed"), now,
                                                book_months)
    for r in residue:
        logging.info(f"[president] {r['productid']} {r['net']:+d}: past its settlement and not "
                     f"listed — treated as settled, ignored")
    for r in manual:
        if (r["productid"], r["net"]) not in _manual_logged:
            _manual_logged.add((r["productid"], r["net"]))
            logging.warning(f"[president] {r['productid']} {r['net']:+d}: a month the bot does not "
                            f"trade (opened in the app) — left out, Blave never touches it")
    mark = getattr(_contracts, "with_calendar", None)   # not in an older president_contracts
    return keep, residue, mark(manual, snap.get("listed"), now) if mark else manual


def contract_month(code):
    """'YYYY-MM' of a 統一 month contract code (TXFJ6), None for anything else —
    lib.portfolio's book records the month a fill landed in with it."""
    try:
        return _contracts.ym(*_contracts.month_of(code))
    except (ValueError, TypeError):
        return None


def listed_months(root):
    """{'YYYY-MM', …} of `root`'s contracts the broker lists now, or None when
    the worker could not read the list — lib.portfolio tells a cash-settled
    month from a holiday-postponed one with it."""
    listed = (_read_snapshot().get("listed") or {}).get(str(root).upper())
    if not listed:
        return None
    return {m for m in (contract_month(c) for c in listed) if m}


def classify(exc):
    """lib.venue_errors class of a failed read: an unread contract list past a
    settlement, a missing or stale snapshot, and a worker error the worker
    classed transient are TRANSIENT (skip the round, never halt); anything
    else falls to the reconciler's floor."""
    if venue_errors is None:
        return None
    if isinstance(exc, (_contracts.ListUnknown, SnapshotUnavailable)):
        return venue_errors.TRANSIENT
    if isinstance(exc, WorkerError) and exc.error_class == venue_errors.TRANSIENT:
        return venue_errors.TRANSIENT
    return None


def get_positions(env: dict, book_months=None) -> dict:
    """{canonical: {'side', 'size', 'productid', 'entry_price', 'unrealized_pnl',
    'margin', 'leverage'}} with size in LOTS, canonical = TXF/MXF/TMF, from
    bot_position_rows(book_months=…). entry_price is the held side's average
    cost (avg_cost_buy on a long, avg_cost_sell on a short; the worker writes 0
    for none → None), None when the other side also carries a cost. unrealized_pnl stays None until floating_pnl is matched
    against the broker's app; margin is account-level only (get_equity) and TW
    futures have no leverage setting — both None. One root open in two
    contract months fails the read: summed, a long J6 and a short K6 would read
    as flat and the reconciler would trade on top of both; lib/order_president
    adds to a held month, so the bot's own orders do not get here."""
    months = {}
    for r in bot_position_rows(book_months=book_months):
        months.setdefault(r["root"], []).append(r)
    out = {}
    for root, rows in months.items():
        if len(rows) > 1:
            held = ", ".join(f"{r['productid']} {r['net']:+d}" for r in rows)
            raise RuntimeError(f"president: {root} is open in several contract months ({held}) — "
                               f"trading paused rather than add months together. It clears when the "
                               f"expiring month settles; if it does not, contact support")
        n = rows[0]["net"]
        avg = rows[0].get("avg_cost_buy" if n > 0 else "avg_cost_sell")
        other = rows[0].get("avg_cost_sell" if n > 0 else "avg_cost_buy")
        if isinstance(other, (int, float)) and other > 0:
            avg = None  # both sides open (day trade): neither cost is the net's — unverified live
        out[root] = {"side": "long" if n > 0 else "short", "size": float(abs(n)),
                     "productid": rows[0]["productid"],
                     "entry_price": avg if isinstance(avg, (int, float)) and avg > 0 else None,
                     "unrealized_pnl": None, "margin": None, "leverage": None}
    return out


def get_account_id(env: dict) -> str:
    """A fingerprint of the account the worker is logged in to (the account
    number itself is never written to the snapshot) — lets the book notice a
    rebind to another account. Raises when absent, or when the snapshot does not say it is of the
    account bound now; never a silent None."""
    try:
        snap = _read_snapshot()
    except OtherAccount as e:
        raise RuntimeError(str(e)) from e   # not TRANSIENT: the bind holds the venue at once
    fp = snap.get("account_fp")
    if not fp or not snap.get("key_fp") or snap["key_fp"] != _bound_tag():
        raise RuntimeError("president snapshot does not say it is of the account bound now — a worker older than "
                           "this lib says it from its next login on")
    return f"president:{fp}"


def get_query_started_at() -> float:
    """When the worker's last read of the broker STARTED — what a send is
    compared with (a read begun before a send cannot show it). Maintenance
    re-stamps keep the original read's value."""
    q = _read_snapshot().get("query_started_at")
    if not q:
        raise RuntimeError("president snapshot has no query time — the 統一 worker is older "
                           "than this lib; restart it")
    return float(q)


def waiting():
    """The worker's planned gap while its snapshot is fresh — 'closed' (outside a trading window
    with nothing to carry), a broker window, or 'login_retry' (a TIMEOUT waiting for its one
    retry) — else None. Not a failed read: the reconciler skips the round."""
    try:
        snap = load_json(_SNAPSHOT, encoding="utf-8")
    except (OSError, ValueError):
        return None
    if not isinstance(snap, dict) or snap.get("ok") or not snap.get("waiting"):
        return None
    if time.time() - float(snap.get("read_at") or 0) > _STALE_S:
        return None
    return str(snap["waiting"])


def waiting_info():
    """{waiting, retry_at} for the account entry while waiting() (runtime/account_reader), else None.
    retry_at: the epoch second of the next login."""
    w = waiting()
    if not w:
        return None
    try:
        retry_at = float(load_json(_SNAPSHOT, encoding="utf-8").get("retry_at") or 0) or None
    except (OSError, ValueError, AttributeError, TypeError):
        retry_at = None
    return {"waiting": w, "retry_at": retry_at}


def get_snapshot_read_at() -> float:
    """Unix seconds of the worker's last snapshot write (same freshness/ok
    checks as get_positions)."""
    return _read_snapshot()["read_at"]


def get_holdings(env: dict) -> list:
    """A futures margin account holds no coins or shares — always []."""
    _read_snapshot()
    return []
