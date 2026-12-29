"""Has Blave anything of its own to close on this exchange account, and can it?

Read by manager/flatten.py (which row a close-all writes) and by the runtime before 平倉並解除 starts a close
(command_listener, in a child under the workspace interpreter); runtime/portfolio_reporter.py answers the same first
question for the report's `close_state` from the same files, tests/check_close_state.py pins the two equal.
"""
import json
import os

NOTHING = "nothing"   # Blave holds nothing here: no close to send
BLOCKED = "blocked"   # Blave may hold something, and the account takes no order from this key
# lib/portfolio._PENDING_SENT_PATHS
PENDING_SENT = ("state/president_pending_sent.json", "state/capital_pending_sent.json", "state/sinopac_pending_sent.json",
                "state/fubon_pending_sent.json")


def _no_rows(path):
    """Nothing in a broker's park file, nor beside it: the rows it refused (president_vault.park_side) and the sends it
    could not take (unparked_files). Unreadable, no object, or a send still to be put back raises."""
    from lib import president_vault
    return not president_vault.park_rows(path)


def _no_unwritten_fill(path):
    """No symbol noted as holding a fill the order log may miss (lib/portfolio._note_unwritten_fill). Unreadable raises."""
    from lib.winreplace import load_json
    try:
        doc = load_json(path)
    except FileNotFoundError:
        return True
    return not doc.get("rows")


def nothing_open():
    """No order of this account parked, in flight or sent and not booked yet, and no fill that could not be written to
    the log. Unreadable raises."""
    from lib import portfolio, unconfirmed
    from lib.execute import _INFLIGHT_DIR
    if portfolio._load_ledger_seed()["pending"] or unconfirmed.read_held():
        return False
    if not _no_unwritten_fill(portfolio._BOOK_CHECK_PATH):
        return False
    try:
        if any(n.endswith(".json") for n in os.listdir(_INFLIGHT_DIR)):
            return False
    except FileNotFoundError:
        pass
    return all(_no_rows(path) for path in PENDING_SENT)


def never_ordered():
    """Blave never sent an order on this account (BLAVE_ACCOUNT, else the machine's one account): no line in
    orders.jsonl, no row in the book's baseline, nothing_open(). False on a machine that closes the whole account
    (`self_ledger: false`) and whenever anything does not read."""
    try:
        from lib import portfolio
        if not portfolio.own_positions_only(portfolio.load_portfolio_config()):
            return False
        try:
            with open(portfolio._ORDERS_LOG_PATH, encoding="utf-8") as f:
                for line in f:
                    if line.strip() and portfolio._this_accounts(json.loads(line)):
                        return False
        except FileNotFoundError:
            pass
        acct = os.environ.get("BLAVE_ACCOUNT")
        rows = portfolio._load_ledger_seed()["symbols"].values()
        if any(not acct or r["venue"] in (None, acct) for r in rows):
            return False
        return nothing_open()
    except Exception:
        return False


def cannot_trade(venue, exc):
    """This read failed because the account takes no order from this key: the lib's own key_permission tag (a refused
    key, an account setting the lib does not support), or a code in its _CREDENTIAL. A timeout, a busy exchange or an
    unknown error is not that."""
    from lib import reject_token
    if str(exc).startswith(f"[order_reject:{reject_token.KEY_PERMISSION}]"):
        return True
    code = getattr(exc, "code", None)
    return code is not None and str(code) in reject_token.credential_codes(venue)


def state(vid, env):
    """NOTHING, BLOCKED or None (close as usual) for `vid`, asking the exchange now. A TW broker's account read is a
    login: never made from here."""
    if never_ordered():
        return NOTHING
    try:
        import importlib
        from lib import portfolio, venue_traits
        venue = venue_traits.venue_of(vid)
        if venue_traits.has(venue_traits.venue_of(vid), "hand_wired") or not portfolio.own_positions_only(portfolio.load_portfolio_config()):
            return None
        try:
            importlib.import_module(f"lib.account_{venue_traits.venue_of(vid)}").get_equity(env)
            return None
        except Exception as e:
            if not cannot_trade(venue, e):
                return None
    except Exception:
        return None
    try:   # an empty book with nothing on its way and no unreadable line of its own in the log: nothing to close
        # either. One that does not read, or a record left out of it because nobody can say whose it is = may hold
        return NOTHING if portfolio.book_ready() and not portfolio.ledger_book(vid) and nothing_open() \
            and not portfolio.unplaced_symbols(vid) and not portfolio._counted_lines(vid, portfolio._load_ledger_seed()) else BLOCKED
    except Exception:
        return BLOCKED
