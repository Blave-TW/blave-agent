"""Turn status line classifier (runtime/agent_turn.py _tool_kind; spec-turn-status-summary ①).

Enumerates the spec's table: every row has at least one positive example, and the loop at
the end fails if any kind in the table has none. Honesty rules get their own cases:
  - `order` only for a real order call (place_/cancel_/run_twap/close_position) — a
    get_order / get_contract_rules query is not "placing an order";
  - backtest vs live: read from the workspace's own manager/ files by explicit path,
    checked from a cwd that is NOT the workspace (the runtime's cwd is
    /opt/blave-agent/current); BLAVE_MODE=backtest overrides membership.
  - WebSink puts kind / kind_obj / kind_tab on the tool chunk.

claude_agent_sdk is stubbed. Run: cd blave-agent && python3 tests/check_tool_kind.py
"""
import json, os, sys, tempfile, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
WS = tempfile.mkdtemp(prefix="check-tool-kind-ws-")
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.setdefault("BLAVE_AGENT_DB", os.path.join(WS, "session.db"))
sys.modules["claude_agent_sdk"] = types.ModuleType("claude_agent_sdk")
import agent_turn as at  # noqa: E402

os.makedirs(os.path.join(WS, "manager"))
os.makedirs(os.path.join(WS, "tmp"))
with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
    json.dump({"amounts": {"eth_live": 500}}, f)
with open(os.path.join(WS, "tmp", "brief.py"), "w") as f:
    f.write("from lib.report_templates import publish\npublish(pack)\n")
os.makedirs(os.path.join(WS, "tmp", "research"))
with open(os.path.join(WS, "tmp", "research", "btc_funding_event_study.py"), "w") as f:
    f.write("from lib.data import fetch_funding_rate\ndf = fetch_funding_rate('BTC', '8h')\n")
with open(os.path.join(WS, "tmp", "close.py"), "w") as f:
    f.write("from lib import order_binance as o\no.close_position_partial(env, 'XRPUSDT', 1)\n")
# 包一層的回測:tmp 腳本裡 subprocess 跑 strategies/<x>/strategy.py(設計提升 B3 的兩個缺口之一)
with open(os.path.join(WS, "tmp", "bt.py"), "w") as f:
    f.write("import subprocess, sys\nr = subprocess.run([sys.executable, 'strategies/btc_rsi/strategy.py'], capture_output=True)\nprint(r.returncode)\n")
with open(os.path.join(WS, "tmp", "bt_live.py"), "w") as f:
    f.write("import subprocess\nsubprocess.run(['python3', 'strategies/eth_live/strategy.py'])\n")
with open(os.path.join(WS, "tmp", "bt_live_mode.py"), "w") as f:
    f.write("import os, subprocess\nos.environ['BLAVE_MODE'] = 'backtest'\nsubprocess.run(['python3', 'strategies/eth_live/strategy.py'])\n")
with open(os.path.join(WS, "tmp", "run_bt.sh"), "w") as f:
    f.write("#!/bin/sh\npython3 strategies/btc_rsi/strategy.py > tmp/bt.log 2>&1\n")
with open(os.path.join(WS, "tmp", "analyze.py"), "w") as f:
    f.write("import json\ns = json.load(open('strategies/btc_rsi/stats.json'))\nprint(s['Sharpe Ratio'])\n")
# the runtime never runs from the workspace root
os.chdir(tempfile.mkdtemp(prefix="check-tool-kind-cwd-"))

fails, seen = [], set()


def case(name, params, want_kind, want_obj="", want_tab="", note=""):
    kind, obj, tab = at._tool_kind(name, params, WS)
    seen.add(kind)
    ok = (kind, obj, tab) == (want_kind, want_obj, want_tab)
    label = note or f"{name} {json.dumps(params, ensure_ascii=False)[:70]}"
    print(("PASS " if ok else "FAIL ") + f"{want_kind:<15} {label}" + ("" if ok else f"  → {(kind, obj, tab)}"))
    if not ok:
        fails.append(label)


B = "mcp__blave_browser__"
# A. tool names
case("WebSearch", {"query": "ETH ETF flows"}, "search", "ETH ETF flows")
case(B + "browser_search", {"query": "BTSE news"}, "search", "BTSE news")
case("WebFetch", {"url": "https://www.investing.com/news/x"}, "web_read", "investing.com")
case(B + "browser_open", {"url": "https://theblock.co/a"}, "web_read", "theblock.co")
case(B + "browser_open_many", {"urls": ["https://a.com", "https://b.com", "https://c.com"]}, "web_read_many", "3")
for t in ("browser_read", "browser_get", "browser_snapshot", "browser_screenshot", "browser_capture", "browser_scroll"):
    case(B + t, {"tab": "t2"}, "web_read", "", "t2")
for t in ("browser_click", "browser_fill", "browser_type", "browser_press"):
    case(B + t, {"tab": "t3", "ref": "@e4"}, "web_act", "", "t3")
for t in ("browser_wait", "browser_tabs", "browser_back", "browser_close"):
    case(B + t, {"tab": "t1"}, "silent")
case("Read", {"file_path": os.path.join(WS, "references", "reports.md")}, "docs")
case("Read", {"file_path": os.path.join(WS, "AGENTS.md")}, "docs")
case("Read", {"file_path": os.path.join(WS, "lib", "data.py")}, "docs")
case("Read", {"file_path": os.path.join(WS, "examples", "rsi", "strategy.py")}, "docs")
case("Read", {"file_path": os.path.join(WS, "strategies", "eth_live", "strategy.py")}, "strategy_read", "eth_live")
case("Read", {"file_path": os.path.join(WS, "tmp", "news.json")}, "file_read", "news.json")
case("Grep", {"pattern": "fetch_", "path": os.path.join(WS, "lib")}, "docs")
case("Glob", {"pattern": "references/*.md"}, "docs")
case("Grep", {"pattern": "rsi\\(", "path": os.path.join(WS, "strategies")}, "files")
case("Write", {"file_path": os.path.join(WS, "strategies", "btc_rsi", "strategy.py")}, "strategy_write", "btc_rsi")
case("Edit", {"file_path": os.path.join(WS, "tmp", "brief.py")}, "file_write", "brief.py")
for t in ("Agent", "Task"):
    case(t, {}, "delegate")
case("TaskOutput", {"task_id": "b1"}, "unknown", note="TaskOutput: waiting on a background command, not a delegation (the sink names the command)")
case("mcp__blave__get_ssh_access", {}, "cloud")
for t in ("TodoWrite", "ToolSearch", "BashOutput", "KillShell", "KillBash", "ExitPlanMode"):
    case(t, {}, "silent")
case("mcp__other__thing", {}, "unknown")
case("NewTool", {}, "unknown")

# B. Bash path rules
case("Bash", {"command": "python3 strategies/btc_rsi/strategy.py"}, "backtest", "btc_rsi", note="strategy.py not in 下單設定 → backtest")
case("Bash", {"command": "cd ~/Blave/workspace && python3 strategies/eth_live/strategy.py"}, "live_tick", "eth_live",
     note="strategy.py in 下單設定, classified from a non-workspace cwd → live_tick")
case("Bash", {"command": "BLAVE_MODE=backtest python3 strategies/eth_live/strategy.py"}, "backtest", "eth_live",
     note="BLAVE_MODE=backtest overrides membership")
case("Bash", {"command": "python3 lib/runner.py strategies/eth_live/strategy.py"}, "live_tick", "eth_live",
     note="lib/runner.py <strategy> follows the strategy rule")
case("Bash", {"command": "python3 lib/param_scan.py strategies/btc_rsi/strategy.py --grid x"}, "scan", "btc_rsi")
case("Bash", {"command": "python3 lib/param_scan.py strategies/btc_rsi"}, "scan", "btc_rsi",
     note="strategies/<x> without the trailing slash still names the strategy")
# 設計提升 B3(0.1.20):三種跑法各歸各的——實盤 tick 是「跑策略」(live_tick),組合回測與包一層的回測是「跑回測」
case("Bash", {"command": "python3 manager/management_backtest.py --members a,b --progress manager/mgmt_progress.json"},
     "backtest", note="portfolio backtest (Type C management) → backtest, no single-strategy object")
case("Bash", {"command": "python3 tmp/bt.py"}, "backtest", "btc_rsi", note="tmp wrapper that subprocess-runs strategies/x/strategy.py → backtest")
case("Bash", {"command": "cd ~/Blave/workspace && python3 tmp/bt_live.py"}, "live_tick", "eth_live",
     note="wrapper around a strategy in the 下單設定 → live_tick (its own kind, never folded into backtest)")
case("Bash", {"command": "python3 tmp/bt_live_mode.py"}, "backtest", "eth_live",
     note="wrapper that sets BLAVE_MODE=backtest inside the script → backtest")
case("Bash", {"command": "BLAVE_MODE=backtest python3 tmp/bt_live.py"}, "backtest", "eth_live",
     note="BLAVE_MODE=backtest on the command line overrides membership for a wrapper too")
case("Bash", {"command": "sh tmp/run_bt.sh"}, "backtest", "btc_rsi", note="shell wrapper → backtest")
case("Bash", {"command": "python3 -c \"import subprocess; subprocess.run(['python3', 'strategies/btc_rsi/strategy.py'])\""},
     "backtest", "btc_rsi", note="python -c wrapper → backtest")
case("Bash", {"command": "python3 tmp/analyze.py"}, "unknown", note="NEGATIVE: reading stats.json is analysis, not a backtest")
case("Bash", {"command": "cp strategies/btc_rsi/strategy.py strategies/btc_rsi_v2/strategy.py"}, "unknown",
     note="NEGATIVE: copying a strategy file is not running it")
case("Bash", {"command": "grep -n FEE strategies/btc_rsi/strategy.py"}, "files",
     note="NEGATIVE: grepping a strategy file is not running it")
case("Bash", {"command": "python3 lib/walk_forward.py strategies/btc_rsi/strategy.py"}, "validate", "btc_rsi")
case("Bash", {"command": "python3 lib/validation.py"}, "validate")
case("Bash", {"command": "python3 lib/quality_check.py strategies/btc_rsi/strategy.py"}, "check")
case("Bash", {"command": "python3 lib/security_check.py x"}, "check")
case("Bash", {"command": "python3 lib/quality_check.py --context install tmp/library_9001.py"}, "check")
case("Bash", {"command": "python3 lib/lint_export.py x"}, "check")
case("Bash", {"command": "python3 lib/capital_worker.py --once"}, "account")
case("Bash", {"command": "python3 lib/account_binance.py"}, "account")

# C. content scan (priority order)
case("Bash", {"command": "python3 -c \"from lib import order_binance as o; o.place_market_order(env, 'BTCUSDT', 0.01)\""},
     "order", "BTCUSDT")
case("Bash", {"command": "python3 tmp/close.py"}, "order", "XRPUSDT", note="order call inside the executed workspace script")
case("Bash", {"command": "python3 -c \"from lib.order_binance import get_order; print(get_order(env, 'BTCUSDT', 1))\""},
     "account", note="NEGATIVE: get_order is a query, not an order → account (never order)")
case("Bash", {"command": "python3 -c \"from lib.order_okx import get_contract_rules; get_contract_rules(env, 'ETH')\""},
     "account", note="NEGATIVE: get_contract_rules is a query → account")
case("Bash", {"command": "python3 - <<'EOF'\nfrom lib.execute import run_twap\nrun_twap('ETHUSDT', 2)\nEOF"}, "order", "ETHUSDT")
case("Bash", {"command": "python3 tmp/brief.py"}, "report", note="publish() inside the executed script (report flow)")
case("Bash", {"command": "python3 -c 'from lib import report_bricks'"}, "unknown",
     note="NEGATIVE: importing report_bricks without a publish/brief call is not building a report")
case("Bash", {"command": "python3 -c 'from lib.report import write_report; write_report(x)'"}, "report")
case("Bash", {"command": "cp tmp/research/out.md reports/btc.md"}, "report", note="writing into reports/ is a report")
case("Bash", {"command": "cat tmp/out.md > reports/btc.md"}, "report", note="redirect into reports/: not a pure read")
case("Bash", {"command": "python3 -c 'from lib.param_scan import scan_grid; scan_grid(x)'"}, "scan")
case("Bash", {"command": "python3 -c 'from lib.validation import mcpt; mcpt(x)'"}, "validate")
# spec canary-1196 §3-C: the iterate close is validate; the version guide is strategy_write (existing kinds only)
case("Bash", {"command": "python3 -m lib.iterate finish txf_ma_cross_1d"}, "validate", "txf_ma_cross_1d")
case("Bash", {"command": "cd /opt/blave-agent/workspace && python3 -c \"from lib.iterate import finish; finish('txf_ma')\" 2>&1 | tail -5"},
     "validate", "txf_ma", note="inline finish (the call, from lib.iterate)")
case("Bash", {"command": "python3 -c \"import lib.iterate; lib.iterate.finish('txf_ma')\""}, "validate", "txf_ma", note="lib.iterate.finish(")
case("Bash", {"command": "python3 -c \"from lib import iterate; iterate.finish('txf_ma')\""}, "validate", "txf_ma", note="iterate.finish(")
case("Bash", {"command": "python3 -m lib.iterate pin txf_ma"}, "unknown", note="pin is not the close")
case("Bash", {"command": "python3 -m lib.iterate plan txf_ma"}, "unknown", note="plan is not the close")
case("Bash", {"command": "python3 -c \"from lib.iterate import finish; help(finish)\""}, "docs", note="reading finish's help is docs")
case("Bash", {"command": "python3 -c \"from tmp.mine import finish; finish('x')\""}, "unknown", note="a finish( not from lib.iterate")
case("Bash", {"command": "python3 -c \"from lib.strategy import version_changes; print(version_changes('txf_ma'))\""},
     "strategy_write", "txf_ma", note="version_changes → strategy_write")
case("Bash", {"command": "python3 - <<'EOF'\nfrom lib.strategy import write_guide\nwrite_guide(\"sol_st\", [{\"title\": \"a\"}])\nEOF"},
     "strategy_write", "sol_st", note="write_guide heredoc → strategy_write")
case("Bash", {"command": "python3 -c \"import inspect; from lib.strategy import write_guide; print(inspect.signature(write_guide))\""},
     "docs", note="inspecting write_guide is docs")
case("Bash", {"command": "python3 -c \"from tmp.g import write_guide; write_guide('x', [])\""}, "unknown",
     note="a write_guide not from lib.strategy")
case("Bash", {"command": "python3 strategies/btc_rsi/strategy.py && python3 -c \"from lib.strategy import version_changes; version_changes('btc_rsi')\""},
     "backtest", "btc_rsi", note="a backtest in the same command wins")
case("Bash", {"command": "python3 - <<'EOF'\nimport subprocess, sys\nsubprocess.run([sys.executable, 'strategies/btc_rsi/strategy.py'])\n"
                        "from lib.iterate import finish\nfinish('btc_rsi')\nEOF"},
     "backtest", "btc_rsi", note="heredoc: backtest then finish stays a backtest (audit runtime-1198 P3-4)")
case("Bash", {"command": "python3 - <<'EOF'\nfrom lib import iterate\niterate.finish('btc_rsi')\nEOF"},
     "validate", "btc_rsi", note="heredoc finish alone: validate with its strategy")
case("Bash", {"command": "crontab -l"}, "schedule")
case("Bash", {"command": "python3 -c \"from lib.data import fetch_kline; fetch_kline('ETHUSDT', '1h')\""}, "data", "ETHUSDT")
case("Bash", {"command": "python3 -c 'import lib.account_okx as a; a.balances()'"}, "account")
case("Bash", {"command": "pip install pandas-ta"}, "install")
case("Bash", {"command": "uv pip install ta"}, "install")
case("Bash", {"command": "ps aux | grep reconciler"}, "status")
case("Bash", {"command": "tail -n 50 manager/reconciler.log"}, "status")
case("Bash", {"command": "cat state/execution/kick.json"}, "status")
case("Bash", {"command": "curl -s https://api.binance.com/api/v3/time"}, "data")
case("Bash", {"command": "cat references/reports.md"}, "docs")
case("Bash", {"command": "head -n 40 AGENTS.md"}, "docs")
case("Bash", {"command": "ls strategies/"}, "files")
case("Bash", {"command": "grep -rn rsi strategies/"}, "files")
case("Bash", {"command": "ssh blaveagent@1.2.3.4"}, "cloud", note="only ssh, nothing to classify inside")
case("Bash", {"command": "ssh -i k blaveagent@1.2.3.4 'python3 lib/param_scan.py strategies/a/strategy.py'"}, "scan", "a",
     note="ssh unwrapped, inner command classified")
case("Bash", {"command": "ssh h 'python3 strategies/eth_live/strategy.py'"}, "backtest", "eth_live",
     note="remote strategy run: the local 下單設定 says nothing about the cloud machine → backtest")
case("Bash", {"command": "ssh -o ControlMaster=auto h 'mkdir -p x'"}, "cloud",
     note="ssh whose inner command is unclassifiable → cloud (not unknown)")
case("Bash", {"command": "grep -n 'def publish' lib/report_templates.py | head -50"}, "files",
     note="NEGATIVE: grepping a file that mentions publish( is not building a report")
case("Bash", {"command": "echo hi"}, "unknown")

# 下單不能漏報(稽核 P1-3):開倉、改槓桿、派單、對帳、平倉腳本、ssh heredoc 裡的下單
case("Bash", {"command": "python3 -c \"from lib.order_binance import open_position; open_position(env, 'BTCUSDT', 'long', 0.01)\""},
     "order", "BTCUSDT", note="open_position is an order")
case("Bash", {"command": "python3 -c 'from lib.order_okx import set_leverage; set_leverage(env, x, 3)'"}, "order", note="set_leverage is an order")
case("Bash", {"command": "python3 -c 'from lib.execute import dispatch_order; dispatch_order(x)'"}, "order", note="dispatch_order is an order")
case("Bash", {"command": "python3 -c 'import lib.portfolio as p; p.reconcile(get_pos, place)'"}, "order", note="reconcile places orders")
case("Bash", {"command": "python3 manager/stop_strategy.py rsi --flatten --venue bingx --symbol XRPUSDT --side long"}, "order",
     note="stop_strategy --flatten closes the position → order")
case("Bash", {"command": "python3 manager/stop_strategy.py rsi"}, "schedule",
     note="NEGATIVE: stop_strategy without --flatten only stops the schedule → never order")
case("Bash", {"command": "python3 manager/close_symbol.py XRPUSDT"}, "order")
case("Bash", {"command": "ssh -i k h \"cd /opt/w && python3 -\" <<'PY'\nfrom lib.order_okx import place_market_order\nplace_market_order(e, 'ETHUSDT', 1)\nPY"},
     "order", "ETHUSDT", note="ssh + heredoc: the heredoc body is classified too")
# Windows 路徑(稽核 P2-8)
case("Bash", {"command": "python strategies\\btc_rsi\\strategy.py"}, "backtest", "btc_rsi", note="Windows backslash path")
case("Read", {"file_path": "strategies\\btc_rsi\\strategy.py"}, "strategy_read", "btc_rsi", note="Windows backslash path (Read)")
# 可註冊網域(稽核 S2,同瀏覽卡 brReg)
case("WebFetch", {"url": "https://markets.businessinsider.com/news/x"}, "web_read", "businessinsider.com")
case("WebFetch", {"url": "https://news.example.co.uk/a"}, "web_read", "example.co.uk")

# 29026 2026-10-09 實際回合的指令:讀說明/grep 不是「組報告」,抓資料的 -c／-m 有受詞(designer turn-phases spec 舊帳節)
def bash_case(cmd, want_kind, want_obj, want_summary, note):
    kind, obj, _tab = at._tool_kind("Bash", {"command": cmd}, WS)
    seen.add(kind)
    summary = at._tool_summary("Bash", {"command": cmd}, WS)
    ok = (kind, obj, summary) == (want_kind, want_obj, want_summary)
    print(("PASS " if ok else "FAIL ") + f"{want_kind:<15} {note}" + ("" if ok else f"  → {(kind, obj, summary)}"))
    if not ok:
        fails.append(note)


bash_case("sed -n '4230,4345p' lib/data.py", "docs", "", "lib/data.py", "sed -n on lib source → docs (sed was unclassified)")
bash_case("sed -n '1,120p' lib/report_templates.py", "docs", "", "lib/report_templates.py",
          "NEGATIVE: sed on report_templates.py is reading, not report")
bash_case("sed -n '40,80p' references/twfutures.md", "docs", "", "sed references/twfutures.md", "sed on references/ → docs")
bash_case("sed -n '1,20p' tmp/research/out.csv", "files", "", "sed tmp/research/out.csv", "sed on a non-doc file → files")
bash_case('grep -n "def write_report" lib/report.py', "files", "", "lib/report.py",
          "NEGATIVE: grep for write_report is not report")
bash_case('python3 -c "from lib.report_templates import quickstart; quickstart()"', "docs", "", "quickstart",
          "NEGATIVE: quickstart() prints help → docs, not report")
bash_case('python3 -c "import inspect, lib.report_templates as r; print(inspect.signature(r.research_pack))"', "docs", "",
          "lib/report_templates.py", "NEGATIVE: inspect.signature of research_pack → docs, not report")
bash_case("cat > tmp/research/x.py << 'EOF'\nfrom lib.data import fetch_funding_rate\nfrom lib.report_templates import publish\n"
          "df = fetch_funding_rate('BTC', '8h')\npublish(pack)\nEOF", "file_write", "x.py", "tmp/research/x.py",
          "heredoc writing a script → file_write (its body's fetch_/publish( are not run)")
bash_case("cat > strategies/btc_rsi/strategy.py <<'EOF'\nx = 1\nEOF", "strategy_write", "btc_rsi",
          "strategies/btc_rsi/strategy.py", "heredoc into a strategy folder → strategy_write")
bash_case("cat > tmp/research/y.py <<'EOF'\nfrom lib.data import fetch_kline\ndf = fetch_kline('ETHUSDT', '1h')\nEOF\n"
          "python3 tmp/research/y.py", "data", "ETHUSDT", "tmp/research/y.py",
          "heredoc write then run in the same command → classified as the run")
bash_case("python3 -m tmp.research.btc_funding_event_study", "data", "BTC", "tmp/research/btc_funding_event_study.py",
          "python3 -m research script that fetches → data, module path as summary")
bash_case('python3 -c "import pandas as pd; from lib.data import fetch_funding_rate; df = fetch_funding_rate(\'BTC\', \'8h\'); '
          'print(df.tail())"', "data", "BTC", "fetch_funding_rate", "python3 -c fetching → data, summary = the lib function")
bash_case('python3 -c "from lib import data; print(data.join_tw_flow(df, \'inst\', \'1d\', s, e, h))"', "data", "", "data",
          "from lib import data + a non-fetch_ call → data (was unknown)")
bash_case('python3 -c "import inspect; from lib.data import fetch_kline; print(inspect.signature(fetch_kline))"', "docs", "",
          "fetch_kline", "NEGATIVE: signature of a fetch function is not fetching")
bash_case("mkdir -p tmp/research\ncat > tmp/research/x.py <<'EOF'\nfrom lib.data import fetch_kline\ndf = fetch_kline('BTCUSDT', '1h')\nEOF",
          "file_write", "x.py", "tmp/research/x.py", "heredoc write after a prep line → still file_write, not data")
bash_case("sed -i 's/publish(/x(/' strategies/btc_rsi/strategy.py", "strategy_write", "btc_rsi",
          "strategies/btc_rsi/strategy.py", "NEGATIVE: sed -i whose expression says publish( is an edit, not report")
bash_case('python3 -c "from lib.data import join_tw_flow; df = join_tw_flow(d, \'inst\', \'1d\', s, e, h)"', "data", "",
          "join_tw_flow", "from lib.data import of a non-fetch_ function → data (audit B1)")
bash_case('python3 -c "from lib.data import fetch_kline as fk; df = fk(\'ETHUSDT\', \'1h\')"', "data", "", "fetch_kline",
          "aliased fetch import → data (audit B1)")
bash_case("python3 tmp/close.py && sed -i 's/a/b/' strategies/btc_rsi/strategy.py", "order", "XRPUSDT", "strategies/btc_rsi/strategy.py",
          "script that places an order + sed -i → order, never hidden as an edit (audit B2)")
bash_case("sed -i 's/a/b/' strategies/btc_rsi/strategy.py 2>/dev/null", "strategy_write", "btc_rsi",
          "strategies/btc_rsi/strategy.py", "sed -i with a trailing redirect: the edited file, not 'null' (audit B3)")
bash_case("sed --in-place=.bak 's/a/b/' tmp/x.py", "file_write", "x.py", "sed 's/a/b/'", "sed --in-place=SUFFIX is an edit (audit B3)")
bash_case("cat > strategies\\btc_rsi\\strategy.py <<'EOF'\nx = 1\nEOF", "strategy_write", "btc_rsi",
          "strategies/btc_rsi/strategy.py", "Windows backslash heredoc target: summary keeps the separators (audit B4)")
bash_case("python3 -m pip install pandas-ta", "unknown", "", "python3 -m pip", "-m of a package is not a workspace path (audit S1)")
bash_case("sed -i 's/a/b/' strategies/btc_rsi/strategy.py", "strategy_write", "btc_rsi", "strategies/btc_rsi/strategy.py",
          "NEGATIVE: sed -i is an edit, not a read")

# every kind of the table has a positive example
TABLE = {"search", "web_read", "web_read_many", "web_act", "silent", "docs", "strategy_read", "file_read",
         "files", "strategy_write", "file_write", "delegate", "cloud", "unknown", "backtest", "live_tick",
         "scan", "validate", "check", "account", "order", "report", "schedule", "data", "install",
         "status"}
missing = TABLE - seen
print(("PASS " if not missing else "FAIL ") + f"every kind in the table has an example (missing: {sorted(missing)})")
if missing:
    fails.append("table coverage")

# kind_obj cap
k, o, _ = at._tool_kind("WebSearch", {"query": "x" * 100}, WS)
print(("PASS " if len(o) == 60 and o.endswith("…") else "FAIL ") + "kind_obj capped at 60 with …")
if not (len(o) == 60 and o.endswith("…")):
    fails.append("obj cap")


# WebSink puts the fields on the chunk
class Sink(at.WebSink):
    def __init__(self):
        super().__init__("http://x/report", "t", "s")
        self.sent = []

    def _send(self, chunk):
        self.sent.append(chunk)


s = Sink()
s.on_tool(types.SimpleNamespace(id="u1", name=B + "browser_read", input={"tab": "t2"}))
c = s.sent[-1]
ok = c["kind"] == "web_read" and c["kind_tab"] == "t2" and "kind_obj" not in c
s.on_tool(types.SimpleNamespace(id="u2", name="Bash", input={"command": "python3 strategies/eth_live/strategy.py"}))
c2 = s.sent[-1]
ok = ok and c2["kind"] == "live_tick" and c2["kind_obj"] == "eth_live"
print(("PASS " if ok else "FAIL ") + "WebSink tool chunk carries kind / kind_obj / kind_tab (下單設定 read by explicit path)")
if not ok:
    fails.append("sink wiring")

# e2e 0.1.8 #134:等背景回測的輸出時,狀態列講「正在跑回測」(上一個 Bash 指令的分類),不是「正在委派研究」
s3 = Sink()
s3.on_tool(types.SimpleNamespace(id="w0", name="TaskOutput", input={"task_id": "b0"}))
first = s3.sent[-1]
s3.on_tool(types.SimpleNamespace(id="w1", name="Bash", input={"command": "python3 strategies/tw5/strategy.py"}))
ran = s3.sent[-1]
s3.on_tool(types.SimpleNamespace(id="w2", name="Read", input={"file_path": os.path.join(WS, "tmp", "x.log")}))
s3.on_tool(types.SimpleNamespace(id="w3", name="TaskOutput", input={"task_id": "b1"}))
wait = s3.sent[-1]
ok = (first["kind"] == "unknown" and "kind_obj" not in first and ran["kind"] == "backtest" and ran["kind_obj"] == "tw5"
      and wait["tool"] == "TaskOutput" and wait["kind"] == "backtest" and wait["kind_obj"] == "tw5"
      and not any(c.get("kind") == "delegate" for c in s3.sent))
print(("PASS " if ok else "FAIL ") + f"TaskOutput takes the kind of the turn's last Bash command; none yet -> unknown; never delegate ({first.get('kind')}, {wait.get('kind')} {wait.get('kind_obj')})")
if not ok:
    fails.append("bg wait")

s.on_tool_prep("Write")
ok = s.sent[-1] == {"type": "tool_prep", "tool": "Write"}
src = open(at.__file__, encoding="utf-8").read()
ok = ok and 'if event.get("type") == "content_block_start":' in src and 'block.get("type") == "tool_use"' in src
print(("PASS " if ok else "FAIL ") + "tool_prep: content_block_start of a tool_use sends only the tool name")
if not ok:
    fails.append("tool_prep")

# 參數邊串流邊分類(稽核 A3):heredoc 串到一半、剛出現 publish( 就是 report;之前是 code_prep;只升不退
s.sent.clear()
at.ToolPrep.STEP_CHARS, at.ToolPrep.STEP_S = 1, 0
tp = at.ToolPrep("Bash", s)
for part in ['{"command": "python3 - <<\'EOF\'\\nimport json\\n', 'from lib.report_templates import crypto_market_brief, pub', 'lish\\npack = crypto_market_brief()\\npub', 'lish(pack)\\n', 'print(1)\\nEOF"}']:
    tp.feed(part)
kinds = [c.get("kind") for c in s.sent if c["type"] == "tool_prep"]
ok = kinds == ["code_prep", "report"]
print(("PASS " if ok else "FAIL ") + f"heredoc streaming: code_prep → report when publish( appears, never back ({kinds})")
if not ok:
    fails.append("prep report")
# 先抓資料、後下單:最後要升到 order(具體度 order 最高),不能停在第一次命中的 data
s.sent.clear()
tp = at.ToolPrep("Bash", s)
for part in ['{"command": "python3 - <<\'PY\'\\nfrom lib.data import fetch_kline\\ndf = fetch_kline(\'ETHUSDT\', \'1h\')\\n',
             'from lib.order_binance import place_market_order\\n', 'place_market_order(env, \'ETHUSDT\', 0.1)\\nPY"}']:
    tp.feed(part)
kinds = [c.get("kind") for c in s.sent if c["type"] == "tool_prep"]
ok = kinds == ["code_prep", "data", "order"]
print(("PASS " if ok else "FAIL ") + f"heredoc: data first, order later → upgrades to order ({kinds})")
if not ok:
    fails.append("prep upgrade")
# 回合第一個工具就是實盤策略:prep 時就要讀到下單設定(不先說成回測)
s2 = Sink()
s2._trading = None
at.ToolPrep("Bash", s2).feed('{"command": "python3 strategies/eth_live/strategy.py"}')
got = [(c.get("kind"), c.get("kind_obj")) for c in s2.sent]
ok = got[-1] == ("live_tick", "eth_live") and ("backtest", "eth_live") not in got
print(("PASS " if ok else "FAIL ") + f"first tool of the turn is a live strategy: prep already says live_tick ({got})")
if not ok:
    fails.append("prep trading")
s.sent.clear()
tp = at.ToolPrep("Write", s)
for part in ['{"file_path": "/ws/strat', 'egies/eth_rsi/strategy.py", "content": "import']:
    tp.feed(part)
got = [(c.get("kind"), c.get("kind_obj")) for c in s.sent]
ok = got == [("code_prep", None), ("strategy_write", "eth_rsi")]
print(("PASS " if ok else "FAIL ") + f"Write streaming: strategies/<name>/ in the path → strategy_write ({got})")
if not ok:
    fails.append("prep write")
s.sent.clear()
at.ToolPrep(at.B if hasattr(at, "B") else "WebSearch", s)
ok = s.sent == [{"type": "tool_prep", "tool": "WebSearch"}]
print(("PASS " if ok else "FAIL ") + "other tools: tool_prep with just the name")
if not ok:
    fails.append("prep other")

# _touched_strategies(web 結果卡認哪一條改的):只讀的 shell 指令不算——別條同時改了那支,讀過的這一條不出卡(0.1.67 並行分頁)
for cmd, want in (
    ("cat strategies/crypto_mom/strategy.py", set()),
    ("sed -n 1,80p strategies/crypto_mom/strategy.py", set()),
    ("grep -n DISPLAY_NAME strategies/crypto_mom/strategy.py", set()),
    ("ls strategies/crypto_mom/", set()),
    ("python3 strategies/crypto_mom/strategy.py", {"crypto_mom"}),
    ("sed -i 's/30/20/' strategies/crypto_mom/strategy.py", {"crypto_mom"}),
    ("cat > strategies/crypto_mom/strategy.py <<'EOF'\nx = 1\nEOF", {"crypto_mom"}),
    ("cp -r strategies/crypto_mom strategies/crypto_mom2", {"crypto_mom", "crypto_mom2"}),
    ("python3 lib/param_scan.py strategies/crypto_mom", {"crypto_mom"}),
):
    got = at._touched_strategies("Bash", {"command": cmd})
    ok = got == want
    print(("PASS " if ok else "FAIL ") + f"_touched_strategies {cmd.splitlines()[0]!r} → {sorted(want)}" + ("" if ok else f" (got {sorted(got)})"))
    if not ok:
        fails.append("touched " + cmd.splitlines()[0])
# 指令頭是讀、後面才寫(稽核 strategy-card-cross-tab B1):重導、複合指令、管線、xargs、find -exec／-delete、awk -i
# 不准判成 files／docs／status,也不准從 touched 消失。(指令, 要的 kind, 要的 obj)
S = "strategies/m/strategy.py"
WRITE_AFTER_READ = (
    (f"cat {S}.bak > {S}", "strategy_write", "m"),
    (f"cat /tmp/add.py >> {S}", "strategy_write", "m"),
    (f"cat {S}; mv strategies/m/new.py {S}", "strategy_write", "m"),
    (f"ls strategies/m && cp x.py {S}", "strategy_write", "m"),
    (f"grep -l FAST {S} | xargs sed -i 's/10/20/'", "file_write", ""),
    (f"find strategies/m -name '*.py' -exec sed -i 's/a/b/' {{}} +", "strategy_write", "m"),
    ("find strategies/m -name '*.pyc' -delete", "strategy_write", "m"),
    (f"awk '{{print}}' {S} > /tmp/x && mv /tmp/x {S}", "file_write", "x"),
    (f"awk -i inplace '{{print}}' {S}", "strategy_write", "m"),
    (f"cat {S} && git checkout -- {S}", "strategy_write", "m"),
    (f"head -5 {S} | tee strategies/m/head.txt", "strategy_write", "m"),
    # 少見寫法(0.1.68 整合稽核 P3):重導沒空格、&>、迴圈與子殼裡的寫入、sh -c 包起來的寫入
    (f"cat a>{S}", "strategy_write", "m"),
    (f"cat a 2>/dev/null >{S}", "strategy_write", "m"),
    (f"cat a &> {S}", "strategy_write", "m"),
    (f"cat a &>> {S}", "strategy_write", "m"),
    (f"cat a | sponge {S}", "strategy_write", "m"),
    (f"ls strategies/m | while read f; do sed -i 's/a/b/' {S}; done", "strategy_write", "m"),
    (f"ls strategies/m; (cp a {S})", "strategy_write", "m"),
    (f"ls strategies/m; {{ mv a {S}; }}", "strategy_write", "m"),
    ("grep -l FAST strategies/m/*.py | xargs sh -c 'sed -i s/a/b/ $0'", "file_write", ""),
    (f"find strategies/m -name '*.py' -exec bash -c 'sed -i s/a/b/ $0' {{}} \\;", "strategy_write", "m"),
    (f"find strategies/m -name '*.a' -exec cat {{}} \\; -exec rm {{}} \\;", "strategy_write", "m"),
    (f"cat {S} && git -C . checkout -- {S}", "strategy_write", "m"),
    (f"cat {S} && git stash", "file_write", ""),
    # 引號認對了,引號外面的重導與寫入照樣算
    (f"grep -n '>' a > {S}", "strategy_write", "m"),
    (f"grep -nE 'a|b' a; cp \"x|y\" {S}", "strategy_write", "m"),
    (f"cat {S} # don't touch\nmv a {S}", "strategy_write", "m"),
    # 引號沒收完(串流到一半、PowerShell 的反斜線引號):不認引號、照舊切段,不准藏掉後面的寫入
    (f"cat {S} 'x; mv a {S}", "strategy_write", "m"),
)
# 讀完沒寫的照舊是唯讀(反例):導到 /dev/null、2>&1、find 不帶 -exec、xargs 只是 grep、git log
STILL_READ = (
    f"cat {S} 2>/dev/null",
    f"grep -n FAST {S} 2>&1 | head -20",
    "find strategies/m -name '*.py'",
    "ls strategies/m | xargs grep -n FAST",
    f"cat {S} && git log -3 -- {S}",
    # 引號裡的 | ; > 是字,不是切段或重導;註解不是指令;git stash list／show 只讀(0.1.68 整合稽核 P2-2)
    f"grep -nE 'install|patch|touch' {S}",
    f"grep -nE 'a|rm b|c' {S}",
    f'grep -nE "x;mv a b|cp" {S}',
    f"grep -nE 'cat|python3' {S}",
    f"grep -nE a\\|rm {S}",
    f'grep -n ">" {S}',
    f"grep -n '> 0' {S}",
    f"grep -n '>=' {S}",
    f"grep -n \\> {S}",
    f"awk '$3 > 5' {S}",
    f"cat {S}; git stash list",
    f"cat {S}; git stash show -p",
    f"grep -n FAST {S} # touch; rm it",
    f"cat {S} &> /dev/null",
    f"ls strategies/m | while read f; do cat strategies/m/$f; done",
    "ls strategies/m && bash -c 'sed -n 1,20p strategies/m/notes.md'",
    # 讀完接一段只整理輸出的 inline 程式:照舊唯讀
    "cat strategies/m/stats.json | python3 -m json.tool",
    "cat strategies/m/stats.json | python3 -c \"import json, sys; d = json.load(sys.stdin); print(d['a'] > 1, str(d).replace('a', 'b'))\"",
    "ls strategies/m; python3 - <<'PY'\nimport json\nprint(json.load(open('strategies/m/stats.json')))\nPY",
    "ls strategies/m; python3 - << 'PY'\nprint(open('strategies/m/a.md').read())\nPY",
    "ls strategies/m && python3 --version",
)
# 指令頭是讀、後面跑程式(0.1.68 整合稽核 P2-1):跑了什麼看不到(或看得到在寫),不准判成唯讀、不准從 touched 消失
READ_THEN_RUN = (
    "cd strategies/m && ls && python3 strategy.py",
    "cat strategies/m/notes.md && python3 tmp/edit.py m",
    "ls strategies/m; bash tmp/x.sh m",
    "ls strategies/m; ./tmp/edit.py m",
    "ls strategies/m; node tmp/x.js m",
    "cat strategies/m/a.md; uv run tmp/edit.py m",
    "cat strategies/m/a.md | python3",
    "ls strategies/m | xargs python3 tmp/edit.py",
    "find strategies/m -name '*.py' -exec python3 tmp/edit.py {} +",
    "ls strategies/m && bash -c 'cd tmp && python3 edit.py m'",
    "tail -5 strategies/m/run.log; python3 tmp/edit.py m",
    "ps aux; ls strategies/m; python3 tmp/edit.py m",
    "cat references/a.md strategies/m/a.md; python3 tmp/edit.py m",
    "cat > tmp/e.py <<'EOF'\np = 'strategies/m'\nEOF\npython3 tmp/e.py",
    "cat strategies/m/a.md\npython3 - <<'PY'\nfrom pathlib import Path\n(Path('strategies')/'m'/'strategy.py').write_text('x')\nPY",
    "ls strategies/m; python3 -c \"open('strategies/m/a.txt', 'w').close()\"",
    "ls strategies/m; python3 -c \"import subprocess; subprocess.run(['sh', 'tmp/x.sh'])\"",
    "ls strategies/m; python3 -c \"import os; os.remove('strategies/m/a')\"",
    "ls strategies/m; python3 -c \"from tmp.edit import main; main('m')\"",
)


def write_after_read_fails():
    out = []
    for cmd, kind, obj in WRITE_AFTER_READ:
        got = at._tool_kind("Bash", {"command": cmd}, WS)[:2]
        if got != (kind, obj) or "m" not in at._touched_strategies("Bash", {"command": cmd}):
            out.append((cmd, got))
    for cmd in STILL_READ:
        got = at._tool_kind("Bash", {"command": cmd}, WS)[0]
        if got not in at._READ_ONLY_KINDS or at._touched_strategies("Bash", {"command": cmd}):
            out.append((cmd, got))
    for cmd in READ_THEN_RUN:
        got = at._tool_kind("Bash", {"command": cmd}, WS)[0]
        if got in at._READ_ONLY_KINDS or "m" not in at._touched_strategies("Bash", {"command": cmd}):
            out.append((cmd, got))
    return out


bad = write_after_read_fails()
print(("PASS " if not bad else "FAIL ") + f"讀後寫 {len(WRITE_AFTER_READ)} 條判成寫、讀完沒寫 {len(STILL_READ)} 條照舊唯讀、讀後跑程式 {len(READ_THEN_RUN)} 條不算唯讀" + ("" if not bad else f"  → {bad}"))
if bad:
    fails.append("write after read")
# 變異:拿掉任一塊判斷,上面那組要紅(確認測試真的釘住每一塊,不是碰巧綠)
MUTANTS = {
    "不看後面幾段(_shell_write 恆回 None)": ("_shell_write", lambda segs, ws: None),
    "不看重導(_redirect_dest 恆回 None)": ("_redirect_dest", lambda args: None),
    "不看寫入類指令頭(_seg_write_args 恆回 None)": ("_seg_write_args", lambda head, args: None),
    "寫入類一律當寫(_seg_write_args 恆回參數)": ("_seg_write_args", lambda head, args: args),
    "不認引號(_mask_quoted 原樣還回)": ("_mask_quoted", lambda text: text),
    "跑程式不算(_runs_unseen 恆回 False)": ("_runs_unseen", lambda h, args, body: False),
    "跑程式一律算(_runs_unseen 恆回 True)": ("_runs_unseen", lambda h, args, body: True),
    "inline 程式一律當唯讀(_py_only_reads 恆回 True)": ("_py_only_reads", lambda code: True),
    "inline 程式一律當會寫(_py_only_reads 恆回 False)": ("_py_only_reads", lambda code: False),
    "sh -c 不拆(_shell_c 恆回 None)": ("_shell_c", lambda head, args: None),
    "git 子指令不看(_git_writes 恆回 False)": ("_git_writes", lambda args: False),
    "git 一律當寫(_git_writes 恆回 True)": ("_git_writes", lambda args: True),
}
for label, (fn, fake) in MUTANTS.items():
    real = getattr(at, fn)
    setattr(at, fn, fake)
    try:
        red = bool(write_after_read_fails())
    finally:
        setattr(at, fn, real)
    print(("PASS " if red else "FAIL ") + f"變異「{label}」→ 測試會紅")
    if not red:
        fails.append("mutant " + label)
ok = at._touched_strategies("Edit", {"file_path": "strategies/crypto_mom/strategy.py"}) == {"crypto_mom"}
print(("PASS " if ok else "FAIL ") + "_touched_strategies: Edit still counts")
if not ok:
    fails.append("touched edit")

# _lang_hooks 合併既有的 PostToolUse,不覆蓋(稽核 P2-12)
at._HOOK_MATCHER = lambda matcher=None, hooks=None: ("m", matcher, tuple(hooks or ()))
import dataclasses


@dataclasses.dataclass
class _Opts:
    hooks: object = None


opts = _Opts(hooks={"PostToolUse": ["existing"], "PreToolUse": ["pre"]})
at._lang_hooks(opts, "reminder")
ok = opts.hooks["PostToolUse"][0] == "existing" and len(opts.hooks["PostToolUse"]) == 2 and opts.hooks["PreToolUse"] == ["pre"]
print(("PASS " if ok else "FAIL ") + "_lang_hooks appends to existing PostToolUse hooks instead of replacing them")
if not ok:
    fails.append("hooks merge")

print("\n" + ("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}"))
sys.exit(1 if fails else 0)
