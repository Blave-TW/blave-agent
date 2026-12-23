"""One-time: write the self-ledger's baseline (manager/ledger_seed.json).
The reconciler writes the baseline itself on its first round
(lib/portfolio._auto_baseline: min(|account|, |target|) per symbol, same side
only). Run this only when the user says that split is wrong. Full recipe:
references/manager.md § self_ledger.

Two modes:

  python3 manager/seed_ledger.py
      Fresh start (DEFAULT — the right mode for a user who holds manual
      positions): everything currently on the account is the USER's; the bot
      starts from a zero book and only manages what it buys from now on.
      REQUIREMENT: the bot's own positions must be flat first — any live bot
      position becomes the user's, and the bot would re-buy its full target
      on top of it (doubled exposure).

  python3 manager/seed_ledger.py --absorb
      The account's current position is 100% BOT-owned as of now. Only for an
      account with NO manual positions mixed in (migrating a bot-only machine
      without closing anything). On a mixed account this adopts the user's
      manual positions into the bot's book and the bot will later trade them
      away — when unsure, do not use this mode.

  --account <id>
      Which exchange account's book, on a machine with several (required
      there). Only that account's book is replaced.

Re-running (either mode) REPLACES the account's baseline and forgets every
fill of it recorded before now — never run this routinely or on a schedule.
"""
import argparse
import importlib.util
import os
import re
import sys
from pathlib import Path

# set before any lib module computes its per-account paths (manager/close_symbol.py)
_acct_args = ([i for i, a in enumerate(sys.argv) if i and (a == "--account" or a.startswith("--account="))]
              if __name__ == "__main__" else [])
if _acct_args:
    _i = _acct_args[0]
    _acct = (sys.argv[_i].split("=", 1)[1] if "=" in sys.argv[_i]
             else sys.argv[_i + 1] if _i + 1 < len(sys.argv) else "")
    if len(_acct_args) > 1 or not re.match(r"^[a-z0-9]{2,20}(__a[0-9]{1,3})?$", _acct):
        sys.stderr.write(f"seed_ledger: --account needs one account id, got {_acct!r}\n")
        sys.exit(2)
    os.environ["BLAVE_ACCOUNT"] = _acct

sys.path.insert(0, str(Path(__file__).parent.parent))

from lib.portfolio import seed_ledger


def _account_refusal():
    """Why this run must not go on, or None: a machine with several accounts must be told which one."""
    from lib import accounts
    bound = sorted(a for a, r in accounts.accounts().items() if r["bound"])
    asked = os.environ.get("BLAVE_ACCOUNT")
    if asked and asked not in bound:
        return f"{asked} is not bound here (bound: {', '.join(bound) or 'none'})"
    if not asked and accounts.multi_account():
        return (f"this machine has several exchange accounts — name the one to reseed: "
                f"--account <id> ({', '.join(bound) or 'none bound'})")
    return None


def _load_reconciler():
    """Loaded by file path (not `import manager.reconciler`) so this script
    works whether or not manager/ is an importable package — same technique
    lib/execute.py uses to load a custom executor module. Lazy: loaded only
    AFTER the in-flight refusal check below, so a refused run never pays (or
    trips over) the reconciler module's imports and import-time side effects."""
    _spec = importlib.util.spec_from_file_location(
        "reconciler", str(Path(__file__).parent / "reconciler.py"))
    _reconciler = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_reconciler)
    return _reconciler

if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--absorb', action='store_true',
                    help="adopt the account's CURRENT positions as bot-owned "
                         "(bot-only accounts ONLY — see module docstring)")
    ap.add_argument('--account', help="the exchange account to reseed, on a machine with several")
    args = ap.parse_args()
    if args.account and args.account != os.environ.get("BLAVE_ACCOUNT"):   # an abbreviation (--acc)
        ap.error("--account must be written out in full")

    refusal = _account_refusal()
    if refusal:
        print(f"REFUSED: {refusal}. Nothing was changed.")
        sys.exit(1)

    # Seeding while a TWAP/chase/custom execution is in flight double-counts
    # its fills (the snapshot absorbs partial fills that _finish() later logs
    # again after the seed's cutoff — audit P1 #3). Refuse instead of racing.
    from lib.execute import list_inflight
    inflight = list_inflight()
    if inflight:
        labels = ', '.join(f"{m.get('key')}({m.get('style')})" for m in inflight)
        print(f"REFUSED: async execution(s) in flight: {labels}\n"
              f"Wait for them to finish (or stop the reconciler and let them "
              f"drain), then run this again.")
        sys.exit(1)

    # a seed that cannot be read is never written over
    from lib.portfolio import _load_ledger_seed
    try:
        _load_ledger_seed()
    except (OSError, ValueError) as e:
        print(f"REFUSED: {e}. Nothing was changed. The reconciler replaces a broken file with a new "
              f"baseline in its next rounds — run this again after that.")
        sys.exit(1)

    _reconciler = _load_reconciler()

    if args.absorb:
        print("Reading current account position (absorb mode)...")
        # the book needs the QUANTITY adopted, not only its value today; a
        # lot-based (hand-wired TW broker) account's size already is its quantity
        # a user-kept older reconciler.py only has the pre-extraction name
        routed = (getattr(_reconciler, "_hand_wired_routed", None)
                  or getattr(_reconciler, "_is_capital_routed"))
        if routed():
            def _qty():
                return {k: (v['size'] if v.get('side') == 'long' else -v['size'])
                        for k, v in (_reconciler.get_positions() or {}).items()}
        else:
            from lib.venue_wiring import auto_position_qty as _qty
        seeded = seed_ledger(_reconciler.get_positions, absorb=True, get_qty_fn=_qty)
        from lib.portfolio import ledger_positions
        no_qty = sorted(k for k, v in ledger_positions().items() if v.get('legacy'))
        if no_qty:
            print(f"⚠️  No base quantity could be read for {no_qty} — these are "
                  f"LEGACY rows: closes convert USD at the current mark (can "
                  f"strand or oversell) until the position is next flat. See "
                  f"references/manager.md § self_ledger.")
        if not seeded:
            print("Account is flat — baseline seeded empty (same as fresh start).")
        else:
            print(f"⚠️  Adopted {len(seeded)} position(s) as BOT-OWNED:")
            for symbol, size in seeded.items():
                print(f"  {symbol}: {size:+.4f}")
            print("If ANY of these are the user's own manual positions, this "
                  "baseline is WRONG — re-run without --absorb after flattening "
                  "the bot's own positions.")
    else:
        # fresh start does not need the account read at all — but read it
        # anyway to warn about live positions the user must be aware of
        try:
            live = _reconciler.get_positions() or {}
        except Exception as e:
            print(f"note: could not read account positions ({e}) — seeding anyway")
            live = {}
        seeded = seed_ledger(_reconciler.get_positions, absorb=False)
        print("Fresh-start baseline seeded: the bot's book is ZERO; everything "
              "currently on the account is treated as the user's.")
        if live:
            print(f"⚠️  The account currently holds {len(live)} open position(s):")
            for symbol, pos in live.items():
                print(f"  {symbol}: {pos.get('side')} {pos.get('size')}")
            print("These are now ALL treated as the user's. If any belong to the "
                  "bot's strategies, the bot will re-buy its full target ON TOP "
                  "of them (doubled exposure) — flatten the bot's positions "
                  "first, or use --absorb only if NOTHING here is manual.")

    print("\nThe reconciler picks the baseline up on its next poll.")
