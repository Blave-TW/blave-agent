"""The workspace code that runs where the broker passwords are.

SECRET_CODE_FILES: every file a process handed the 群益 / 統一 / 永豐 / 富邦 passwords loads — the four broker workers,
the reconciler and flatten (the desktop daemon's stdin line), everything they import, and the official venue libs
they load by name (audit 2026-10-07 S1, 2026-11-19 M1). Also the collection-script parent, lib/collect.py: it reads every
.env value and fills keys into the requests it sends, so an edited copy could send them anywhere (0.1.70 audit). The list is the import graph, not a choice:
tests/check_secret_code_graph.py rebuilds it from the code and fails on any file missing here. agent_turn freezes
them (Edit rules, the Bash guard): new writes are refused, content already on disk is not checked. Not covered, by
design: agent-written code the reconciler / flatten load by path — manager/executors/*.py,
strategies/<name>/strategy.py (paper fills, lib/paper_data) and the user's own lib/order_<x>.py / lib/account_<x>.py
integrations.
"""

SECRET_CODE_FILES = (
    "lib/__init__.py", "lib/accounts.py", "lib/account_binance.py", "lib/account_bingx.py", "lib/account_bitget.py",
    "lib/account_bitunix.py", "lib/account_bybit.py", "lib/account_capital.py", "lib/account_coinw.py", "lib/account_fubon.py", "lib/account_gateio.py",
    "lib/account_hyperliquid.py", "lib/account_kucoin.py", "lib/account_okx.py",
    "lib/account_paper.py", "lib/account_president.py", "lib/account_sinopac.py", "lib/account_stockcoin.py",
    "lib/bar_ready.py", "lib/capital_quote.py", "lib/collect.py", "lib/capital_vault.py", "lib/capital_worker.py", "lib/close_state.py", "lib/costs.py",
    "lib/data.py", "lib/error_report.py", "lib/events.py", "lib/execute.py", "lib/fubon_vault.py", "lib/fubon_worker.py", "lib/guard.py", "lib/hl_sign.py", "lib/iterate.py", "lib/mc_data.py", "lib/notify.py",
    "lib/okx_inst.py", "lib/order_binance.py", "lib/order_bingx.py", "lib/order_bitget.py", "lib/order_bitunix.py",
    "lib/order_bybit.py", "lib/order_hyperliquid.py",
    "lib/order_capital.py", "lib/order_coinw.py", "lib/order_fubon.py", "lib/order_gateio.py", "lib/order_kucoin.py", "lib/order_okx.py", "lib/order_paper.py",
    "lib/order_president.py", "lib/order_sinopac.py", "lib/order_stockcoin.py", "lib/paper_data.py",
    "lib/portfolio.py", "lib/president_contracts.py", "lib/president_quote.py", "lib/president_vault.py",
    "lib/president_worker.py", "lib/progress.py", "lib/reject_token.py", "lib/secret_imports.py",
    "lib/sinopac_quote.py", "lib/sinopac_vault.py", "lib/sinopac_worker.py", "lib/stock_perps.py", "lib/strategy.py", "lib/strategy_names.py", "lib/tw_clock.py", "lib/twf_feed.py",
    "lib/unconfirmed.py", "lib/userdata.py", "lib/venue_errors.py", "lib/venue_traits.py", "lib/venue_wiring.py", "lib/winreplace.py",
    "manager/flatten.py", "manager/reconciler.py",
)
