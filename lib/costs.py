"""Default per-side trading cost by market — the one table the backtest and paper read.

Each rate is ONE side (the engine charges |Δw| × FEE on every position change) and already
includes commission, tax and slippage: a conservative default, not a venue quote
(references/trading-costs.md). A strategy's own `FEE` overrides it everywhere: fee_of() for
the backtest, scans, walk-forward and MCPT; lib/paper_data.strategy_fee for paper fills.
"""
import logging
import re

from lib.paper_data import _FX_PAIR_RE as _FX_PAIR, _TW_STOCK_RE, _norm, _txf_family

DEFAULT_FEES = {
    # TWSE / TPEx shares, day trades included — and warrants (TWSE 030001–089999 and
    # 03001P/U/T/F/Q/C/B/X/Y–08999…, TWSE warrant FAQ; TPEx 70…–73… six characters, TPEx
    # warrant quotes 2026-10-22): their spread is wider than a stock's, so this is conservative
    "tw_stock": 0.005,
    "tw_etf": 0.003,               # ETF / ETN / REIT codes (is_tw_etf), bond ETFs included
    "crypto_perp": 0.001,          # USDT / USDC perps, stock perps included
    "crypto_spot": 0.0015,
    "tw_index_futures": 0.0001,    # TXF / MXF / TMF
    "us_stock": 0.001,             # a ticker fetch_usstock_price prices: traded live as a venue's stock perp
    "forex": 0.0001,               # a pair fetch_forex_price prices (backtest only): major pairs' spread + slippage
}
# a market the table does not cover and a strategy without FEE: the engine's old default
UNCOVERED_FEE = 0.0005


_US_TICKER = re.compile(r"^[A-Z]{1,5}(?:\.[A-Z]{1,2})?$")  # AAPL, SPY, BRK.B (BRK-B normalizes to BRKB)


def us_members(scan, members):
    """The codes in `members` (SYMBOL / UNIVERSE) that a strategy prices as US stocks, from
    its lib.data._price_fetcher_scan: the ticker a fetch_usstock_price call names, or — when a
    call's ticker cannot be read (a loop over UNIVERSE) and that is the strategy's only price
    fetcher — every member, the universe runner._pick_benchmark gives SPY. The symbol alone
    cannot tell (TMF is a TAIFEX root and a US ETF); a TXF strategy that reads SPY as a
    signal is not a US strategy."""
    from lib.data import _PRICE_FETCHERS
    names, tickers = scan
    if "fetch_usstock_price" not in names:
        return set()
    key = lambda c: _code(c).replace(".", "")  # noqa: E731 — BRK.B, BRK-B, brk.b alike
    ms = {key(m) for m in members if m}
    hit = ms & {key(t) for t in tickers if t}
    if (None in tickers or not tickers) and {_PRICE_FETCHERS[n] for n in names} == {"us"}:
        return ms
    return hit


def fx_members(scan, members):
    """The codes in `members` a strategy prices as forex pairs, as us_members does for US
    tickers, from lib.data._price_fetcher_scan(src, "fetch_forex_price"): the pair a
    fetch_forex_price call names (EURUSD and EURUSD=X alike), or — when a call's pair cannot be
    read and forex is the strategy's only price market — every pair-shaped member. A USDJPY=X
    filter on an ETHBTC strategy leaves ETHBTC off the forex rate."""
    from lib.data import _PRICE_FETCHERS
    names, pairs = scan
    if "fetch_forex_price" not in names:
        return set()
    key = lambda c: _code(c).split("=")[0]  # noqa: E731 — EURUSD=X, EURUSD alike
    ms = {_code(m) for m in members if m and _FX_PAIR.match(_code(m))}
    if (None in pairs or not pairs) and {_PRICE_FETCHERS[n] for n in names} == {"forex"}:
        return ms
    hit = {key(p) for p in pairs if p}
    return {m for m in ms if key(m) in hit}


def _code(symbol):
    return _norm(str(symbol or "").split("@")[0])


def is_tw_etf(symbol):
    """ETF 00…, REIT 01…T and ETN 02… codes (0050, 00679B, 01001T, 020000)."""
    return _code(symbol).split(".")[0].startswith(("00", "01", "02"))


def market_of(symbol, market=None, us=False, fx=False):
    """DEFAULT_FEES key for `symbol` (market = the strategy's MARKET, "spot" | "swap";
    only crypto tells the two apart; us = the strategy reads fetch_usstock_price, fx = it reads
    fetch_forex_price), or None for a market the table does not cover. A Yahoo pair
    (EURUSD=X) is forex whatever the flags say."""
    s = _code(symbol)
    if _FX_PAIR.match(s) and (fx or s.endswith("=X")):
        return "forex"
    if us and _US_TICKER.match(s):
        return "us_stock"
    if _txf_family(s):
        return "tw_index_futures"
    if _TW_STOCK_RE.match(s):
        return "tw_etf" if is_tw_etf(s) else "tw_stock"
    if s.endswith(("USDT", "USDC")) and len(s) > 4:
        return "crypto_spot" if str(market or "").lower() == "spot" else "crypto_perp"
    return None


def default_fee(symbol=None, market=None, universe=None, us=False, fx=False):
    """Default per-side FEE for one symbol, or for a Type C `universe` (the highest member
    rate, so a mixed stock / ETF universe pays the stock rate). None when no symbol is in a
    covered market."""
    rates = [DEFAULT_FEES[k] for k in (market_of(s, market, us, fx) for s in (universe or [symbol])) if k]
    return max(rates) if rates else None


def market_fee_of(strategy):
    """default_fee for a strategy (module or run()'s config dict) whatever its own FEE says,
    or None when no market default covers it — what the backtest output compares FEE with."""
    get = strategy.get if isinstance(strategy, dict) else (lambda k: getattr(strategy, k, None))
    return _market_fee(get)[0]


def _market_fee(get):
    sym, universe = get("SYMBOL"), get("UNIVERSE")
    path, unread = get("__file__"), None
    us = fx = False
    if not path:
        unread = "no __file__ (run(locals()) called inside a function?)"
    else:
        from lib.data import _price_fetcher_scan
        members = [sym, *(universe if isinstance(universe, (list, tuple)) else [])]
        try:
            with open(path, encoding="utf-8") as f:
                src = f.read()
            us = bool(us_members(_price_fetcher_scan(src), members))
            fx = bool(fx_members(_price_fetcher_scan(src, "fetch_forex_price"), members))
        except (OSError, ValueError, SyntaxError) as e:
            unread = f"{path}: {type(e).__name__}"
    return default_fee(sym, get("MARKET"), universe, us, fx), unread


def fee_of(strategy):
    """The per-side FEE a strategy (its module, or run()'s config dict) is backtested with:
    its own FEE, else default_fee for its SYMBOL / MARKET / UNIVERSE, else UNCOVERED_FEE
    with a warning. Pass it to scan_grid / run_walk_forward / mcpt: fee=fee_of(s)."""
    get = strategy.get if isinstance(strategy, dict) else (lambda k: getattr(strategy, k, None))
    if get("FEE") is not None:
        return get("FEE")
    fee, unread = _market_fee(get)
    if fee is None:
        sym, universe = get("SYMBOL"), get("UNIVERSE")
        why = "no SYMBOL or UNIVERSE to tell the market" if not (sym or universe) \
            else f"{sym or 'its UNIVERSE'} is not in lib.costs.DEFAULT_FEES"
        if unread:
            why += f"; strategy source unread ({unread}), so a US stock could not be told"
        logging.warning(f"[costs] no FEE and no market default ({why}) — using "
                        f"{UNCOVERED_FEE}; set FEE in the strategy (references/trading-costs.md)")
        return UNCOVERED_FEE
    return fee
