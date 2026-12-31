"""富邦期貨 (Fubon) futures account reads, off lib/fubon_worker.py's snapshot (state/fubon_account.json). Never
talks to the broker: the worker holds the machine's one login. Every read raises while lib/venue_traits'
_FUBON_READ is off.

No get_flows, as the other three TW brokers: the margin query carries only the day's totals, so the platform flags an
equity jump the way it does for them (references/fubon-broker.md › Account reads).

The broker's position read lags a fill: position reads refuse (SnapshotLag, TRANSIENT) a snapshot whose read started
less than lib/fubon_vault.ORDER_SETTLE_S after this machine's last send. A fill is booked from the order response's
fill_qty, not from here.
"""
import logging
import os
import time

try:
    from lib import president_contracts as _contracts  # the TAIFEX calendar, not a 統一 rule
    from lib import fubon_vault as _vault
    from lib import venue_traits as _traits
    from lib.winreplace import load_json
except ImportError:  # loaded with lib/ itself on sys.path
    import president_contracts as _contracts
    import fubon_vault as _vault
    import venue_traits as _traits
    from winreplace import load_json
try:
    from lib import venue_errors
except ImportError:
    venue_errors = None

_WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SNAPSHOT = os.path.join(_WS, "state", "fubon_account.json")
_ENV = os.path.join(_WS, ".env")
_STALE_S = 300  # the worker restamps read_at every 60 s whatever its read cadence; 5 misses = stale
# a snapshot carrying the worker's positions cadence (`poll_s`, in session) whose last positions read is
# older than twice that plus this: the worker stamps without reading — stale too
_QUERY_GRACE_S = 120
WORKER_DOWN = "[fubon_worker_down]"
ROOTS = _contracts.ROOTS
VERIFIED = _traits.readable("fubon")
_manual_logged = set()  # (productid, net) already logged by this process


def _read_snapshot():
    if not VERIFIED:
        raise RuntimeError("富邦期貨帳戶讀取還沒通過真帳驗證 — not read")
    # WORKER_DOWN: the desktop's account line words these two itself
    try:
        snap = load_json(_SNAPSHOT, encoding="utf-8")
    except FileNotFoundError:
        raise RuntimeError(f"{WORKER_DOWN} fubon snapshot missing — is the 富邦 futures worker "
                           "(lib/fubon_worker.py) running?")
    age = time.time() - snap.get("read_at", 0)
    if age > _STALE_S:
        raise RuntimeError(f"{WORKER_DOWN} fubon snapshot stale ({int(age)}s old) — 富邦 worker down?")
    if not snap.get("ok"):
        e = RuntimeError(f"fubon worker error: {snap.get('error')}")
        e.read_reason = snap.get("reason")   # a code (BOTH_SIDES): the account entry's error.reason
        raise e
    poll = snap.get("poll_s")
    if poll and not snap.get("maintenance"):
        q_age = time.time() - float(snap.get("query_started_at") or 0)
        if q_age > 2 * float(poll) + _QUERY_GRACE_S:
            raise RuntimeError(f"{WORKER_DOWN} fubon positions not read for {int(q_age)}s "
                               f"(due every {int(poll)}s) — 富邦 worker stuck?")
    # a rekey leaves the old account's snapshot fresh for up to _STALE_S: read under the new key it would pass
    # the account identity check
    if not snap.get("key_fp") or snap.get("key_fp") != _bound_key():
        raise RuntimeError("fubon snapshot is not from the key bound now (rebound, or a worker older "
                           "than this lib) — waiting for the worker's first read")
    return snap


def _bound_key():
    """.env's fubon_api_key sentinel (vault:<fingerprint>), None when there is none."""
    try:
        lines = _vault.read_retry(_vault._read_text, _ENV).splitlines()  # the runtime replaces .env on every bind
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise RuntimeError(f"fubon: .env unreadable ({type(e).__name__}) — not read")
    for line in lines:
        k, sep, v = line.strip().partition("=")
        if sep and k.strip().casefold() == "fubon_api_key":
            v = v.strip().strip("'\"")
            return v if v.startswith(_vault.PW_PREFIX) else None
    return None


def waiting():
    """The worker's planned gap while its snapshot is fresh — 'login_retry' (a login that never got an
    answer, waiting to retry), 'login' / 'session' — else None, as lib/account_president.waiting: not a
    failed read, the reconciler skips the round. Reads nothing while futures are unverified."""
    if not VERIFIED:
        return None
    try:
        snap = load_json(_SNAPSHOT, encoding="utf-8")
    except (OSError, ValueError):
        return None
    if not isinstance(snap, dict) or snap.get("ok") or not snap.get("waiting"):
        return None
    if time.time() - float(snap.get("read_at") or 0) > _STALE_S:
        return None
    try:
        if snap.get("key_fp") != _bound_key():
            return None
    except RuntimeError:
        return None
    return str(snap["waiting"])


def waiting_info():
    """{waiting, retry_at} for the account entry while waiting() (runtime/account_reader), else None.
    retry_at: the epoch second of the next login try."""
    w = waiting()
    if not w:
        return None
    try:
        retry_at = float(load_json(_SNAPSHOT, encoding="utf-8").get("retry_at") or 0) or None
    except (OSError, ValueError, AttributeError):
        retry_at = None
    return {"waiting": w, "retry_at": retry_at}


def get_account_masked(env: dict) -> str:
    """The futures account as `****1234` (the worker masks it; the full number never leaves it)."""
    return str(_read_snapshot().get("account_masked") or "")


class SnapshotLag(RuntimeError):
    """The worker's last read began before this machine's last send had settled — its positions
    may not show that send yet (not a connectivity failure: skip the round)."""


def snapshot_caught_up(snap=None):
    """(ok, query_started_at, last_send): the read STARTED at least ORDER_SETTLE_S after the last
    send — the query start, not the write time (a read begun before the send and finished after
    it still shows the old position). `snap`: judge that snapshot, not a fresh read of the file."""
    q = float(snap.get("query_started_at") or 0) if snap is not None else get_query_started_at()
    last = _vault.last_order_at()
    return (not last or q >= last + _vault.ORDER_SETTLE_S), q, last


def _settled_snapshot():
    snap = _read_snapshot()
    ok, q, last = snapshot_caught_up(snap)  # the same read: the worker may replace the file meanwhile
    if not ok:
        raise SnapshotLag(f"富邦部位快取尚未跟上最近一次下單(查詢開始於 {q:.0f},下單於 {last:.0f},需晚 "
                          f"{_vault.ORDER_SETTLE_S} 秒)/ the 富邦 position read started before the last "
                          f"send settled — skipped this round")
    return snap


def get_equity(env: dict) -> dict:
    """權益 (the TWD row's today_equity); plus available / initial_margin / maintenance_margin. Not yet compared
    with 富邦's app."""
    snap = _read_snapshot()
    out = {"equity": snap["equity"], "currency": "TWD", "accounts": {"futures": snap["equity"]}}
    for k in ("available", "initial_margin", "maintenance_margin"):
        if snap.get(k) is not None:
            out[k] = snap[k]
    return out


def _held_rows(snap):
    """The snapshot's rows, `net` as the lots taken to be there where 富邦's two columns differ (portfolio.lots_between; the
    larger one is kept as `most`)."""
    rows = snap.get("positions", [])
    if not any("closable" in r for r in rows):
        return list(rows)
    try:
        from lib import portfolio
        return [dict(r, most=r["net"], net=portfolio.lots_between("fubon", r["root"], contract_month(r["productid"]), r["net"], r["closable"]))
                if "closable" in r else r for r in rows]
    except Exception as e:
        logging.warning(f"[fubon] the book does not read ({type(e).__name__}) — the larger lot count stands")
        return list(rows)


def position_rows():
    """[{'root', 'productid', 'net' (signed lots), 'avg_cost'}], one per month,
    as the worker read them; `closable` and `most` where not every lot can be closed now (_held_rows). Raises SnapshotLag
    inside a send's settle window."""
    return _held_rows(_settled_snapshot())


def split_position_rows(now=None, book_months=None):
    """(keep, residue, manual), as lib/account_president: the rows the bot counts, the settled
    residue of an expired month (ignored, never closed), the months the bot does not trade
    (the user's own, left out). book_months: the bot's book months per root
    (president_contracts.bot_rows); None = the calendar decides. Raises SnapshotLag inside a
    send's settle window."""
    snap = _settled_snapshot()
    keep, residue, manual = _contracts.bot_rows(_held_rows(snap), snap.get("listed"), now,
                                                book_months, broker="富邦")
    for r in residue:
        logging.info(f"[fubon] {r['productid']} {r['net']:+d}: past its settlement and not "
                     f"listed — treated as settled, ignored")
    for r in manual:
        if (r["productid"], r["net"]) not in _manual_logged:
            _manual_logged.add((r["productid"], r["net"]))
            logging.warning(f"[fubon] {r['productid']} {r['net']:+d}: a month the bot does not "
                            f"trade (opened in the app) — left out, Blave never touches it")
    mark = getattr(_contracts, "with_calendar", None)   # not in an older president_contracts
    return keep, residue, mark(manual, snap.get("listed"), now) if mark else manual


def bot_position_rows(now=None, book_months=None):
    return split_position_rows(now, book_months)[0]


def get_positions(env: dict, book_months=None) -> dict:
    """{TXF|MXF|TMF: {'side', 'size' (LOTS), 'productid', 'entry_price',
    'unrealized_pnl', 'margin', 'leverage'}} from bot_position_rows(book_months=…).
    A root open in two months fails the read — summed, a long and a short
    month would read as flat."""
    by_root = {}
    rows = bot_position_rows(book_months=book_months)
    if not rows and book_months is None:   # shown to the user, no book: what may all rest in their own closes is there
        rows = _contracts.bot_rows([dict(r, net=r.get("most", r["net"])) for r in position_rows()], _settled_snapshot().get("listed"),
                                   None, None, broker="富邦")[0]
    for r in rows:
        by_root.setdefault(r["root"], []).append(r)
    out = {}
    for root, rows in by_root.items():
        if len(rows) > 1:
            held = ", ".join(f"{r['productid']} {r['net']:+d}" for r in rows)
            raise RuntimeError(f"fubon: {root} is open in several contract months ({held}) — "
                               f"trading paused rather than add months together")
        n = rows[0]["net"]
        avg = rows[0].get("avg_cost")
        out[root] = {"side": "long" if n > 0 else "short", "size": float(abs(n)),
                     "productid": rows[0]["productid"],
                     "entry_price": avg if isinstance(avg, (int, float)) and avg > 0 else None,
                     "unrealized_pnl": None, "margin": None, "leverage": None}
    return out


def listed_months(root):
    """{'YYYY-MM', …} of `root`'s contracts the broker lists now, or None when the worker could
    not read the list — lib.portfolio tells a cash-settled month from a postponed one with it."""
    listed = (_read_snapshot().get("listed") or {}).get(str(root).upper())
    if not listed:
        return None
    return {m for m in (contract_month(c) for c in listed) if m}


def classify(exc):
    """An unread contract list past a settlement, or a snapshot inside a send's settle window, is
    TRANSIENT (skip the round, never halt); anything else falls to the reconciler's floor."""
    if venue_errors is not None and isinstance(exc, (_contracts.ListUnknown, SnapshotLag)):
        return venue_errors.TRANSIENT
    return None


def contract_month(code):
    """'YYYY-MM' of a month contract code (TXFK6), None for anything else."""
    try:
        return _contracts.ym(*_contracts.month_of(code))
    except (ValueError, TypeError):
        return None


def get_account_id(env: dict) -> str:
    fp = _read_snapshot().get("account_fp")
    if not fp:
        raise RuntimeError("fubon snapshot has no account fingerprint — worker too old?")
    return f"fubon:{fp}"


def get_query_started_at() -> float:
    """When the worker's last read of the broker STARTED — what a send is compared with (a read
    begun before a send cannot show it)."""
    q = _read_snapshot().get("query_started_at")
    if not q:
        raise RuntimeError("fubon snapshot has no query time — the 富邦 worker is older than "
                           "this lib; restart it")
    return float(q)


def get_snapshot_read_at() -> float:
    return _read_snapshot()["read_at"]


def get_holdings(env: dict) -> list:
    """A futures margin account holds no coins or shares — always []."""
    _read_snapshot()
    return []
