"""
Strategy reporter: scans the agent's workspace/strategies/ and reports the
inventory to the Blave backend (POST /openclaw/agent/strategies), so the
workspace left pane can list this machine's strategies. Runs on a timer —
strategies change rarely, and the web reads a Redis cache, not the VM live.

VM auth = proxy-{ttyd_password} (BLAVE_PROXY_TOKEN), same trust model as the
LLM proxy and the chat transport: the token resolves to this user only.
"""
import ast
import base64
import gzip
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

import atomic_file

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
STRATEGIES_DIR = os.path.join(WORKSPACE, "strategies")
# 剛出生、還沒回測完的策略:源檔存在但 stats.json 還沒寫出來的頭幾秒。此窗內
# 先不上報,免得 sidebar 早產一個空殼、auto-open 開進沒資料的分頁(回測 stats
# →pnl 實測 7 秒 gap)。只擋『從沒回報過』的新策略——既有策略一律照收,整筆
# omit 會被 report 端當成員減少、workspace 閃一下移除。
_NEWBORN_GRACE_S = 15
# process 內「上輪掃描見過的名字」:mtime 分不出「新生」與「剛被編輯的既有無 stats
# 草稿」——後者被 agent 改一下 code 就消失 15 秒,mid-turn 推送會讓側欄閃移除再閃回。
# 所以只有從沒出現過的名字才允許走 newborn 跳過。長駐 process(web_bridge/agent_turn)
# 因此不會誤跳既有草稿;timer 的 oneshot 每次都是新 process、集合是空的,殘留一個
# 「草稿在 timer 開跑前 15 秒內剛被編輯」的小窗,接受(2 分鐘一班撞 15 秒窗)。
_seen_names = set()
STATE_DIR = os.environ.get("BLAVE_AGENT_STATE", "/opt/blave-agent/state")

# 回測 tab 的附件圖:strategies/<name>/ 內的圖檔(pnl.png、param heatmap…)。
# 上限防single檔爆量;數量取 mtime 最新的 N 張。
# IMG_EXTS / IMG_MAX_BYTES / put_image / record_image_quota 是**公開的**:
# report_uploader 的圖片 sidecar 走同一條 strategy_image 通道,共用這裡的
# 副檔名白名單、大小上限與 507 語意,免得兩支各留一份會漂開的實作。
IMG_EXTS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp", ".gif": "image/gif"}
IMG_MAX_BYTES = 2 * 1024 * 1024
_IMG_MAX_COUNT = 8
# Ceiling on the inline-base64 FALLBACK (the path taken when the S3 upload failed), per
# strategy. It exists because the report is one POST per strategy now, and TWO api-side
# ceilings stand in the way of an unbounded fallback — 8 × 2MB of images base64-expand to
# 21MB, which has no business travelling in a report body:
#   - the /one BODY ceiling (agent_strategies.ONE_RAW_MAX_BYTES = store + its own image
#     budget); this constant is the machine half of that pair, move one and move both
#   - the PER-STRATEGY STORE ceiling (ONE_STRATEGY_RAW_MAX_BYTES, mirrored below), which
#     is measured after the api has tried to upload the images itself — and when S3 is
#     down that attempt is fail-open too, so the base64 is still there when it is
#     measured. A budget that only respected the body ceiling still 413'd: 1.5MB of
#     content + 3MB of base64 is a 4.5MB body (fine) that stores at 4.5MB (not fine).
# So the budget is whichever of the two is tighter, computed per strategy, and an image
# that does not fit is simply not sent THIS round: its strategy's image signature is then
# not persisted, so the next tick re-attaches (and re-uploads) it.
_IMG_B64_FALLBACK_BUDGET = 3 * 1024 * 1024
# Mirrors api/openclaw/agent_strategies.ONE_STRATEGY_RAW_MAX_BYTES. A copy rather than a
# request-time lookup: this runs on the machine, and the machine has no way to ask.
_STRATEGY_STORE_MAX_BYTES = 4 * 1024 * 1024
_IMG_SIG_PATH = os.path.join(STATE_DIR, "strategy_images_sig.json")
# Socket timeout per image, and a wall-clock ceiling on the uploads of one call.
# The budget is the load-bearing one: uploads are sequential, so an api that hangs
# (rather than answering) costs timeout × every image. Measured on 29026 with the
# endpoint unreachable: 5 images = 150s, and blave-agent-strategies.service is
# killed at TimeoutStartSec=120, so the report that the fallback exists to save
# never got sent. The same call also runs at turn end (web_bridge.sync_strategies),
# ahead of the live chunk the open workspace is waiting for. Past the budget the
# remaining images just take the inline-base64 path — which is what they did before
# S3 existed, so nothing is lost by giving up early.
_IMG_UPLOAD_TIMEOUT = 15
_IMG_UPLOAD_BUDGET_SEC = 30
# "the api refused an image because this user's S3 storage is full" (HTTP 507 from
# api/openclaw/agent_strategy_images.py). Written here, read by agent_turn, which turns
# it into one line of the turn prompt so the agent can say it in chat — see
# record_image_quota() for why this one failure is worth persisting and
# agent_turn._image_quota_line() for when it is allowed to be mentioned.
IMG_QUOTA_PATH = os.path.join(STATE_DIR, "strategy_image_quota.json")
# 報告被永久拒收的事實:report_uploader 寫({id: {at, title, error, origin}})、本模組捎給
# 平台(manifest 的 report_failures)、agent_turn 讓 agent 下一輪講。路徑只定義在這裡,
# 理由同 IMG_QUOTA_PATH:三個 process 都已經 import 這支輕模組。
REPORT_FAILURES_PATH = os.path.join(STATE_DIR, "report_failures.json")
REPORT_FAILED_DIR = os.path.join(WORKSPACE, "reports", "failed")
REPORT_FAILURES_MAX = 20
API_URL = os.environ.get(
    "BLAVE_STRATEGIES_URL", "https://api.blave.org/openclaw/agent/strategies"
)
# The incremental report (api/openclaw/agent_strategies.py): one POST per strategy whose
# files actually changed, then one manifest that closes the round and answers what the
# api is still missing. The whole-inventory POST to API_URL is the api's v1 path — still
# served, but this runtime does not use it: 20 strategies × 2.5MB was one 52MB body every
# two minutes, and the ceiling it crossed froze the cache for a day.
ONE_URL = f"{API_URL}/one"
MANIFEST_URL = f"{API_URL}/manifest"
_REPORT_TIMEOUT = 15
# {name: marker} for the strategies the api has ACKNOWLEDGED at that marker. Same
# "only record what actually landed" rule as _IMG_SIG_PATH: written after a 2xx, never
# before. Losing it costs one round of re-sending, never correctness.
_ACKED_PATH = os.path.join(STATE_DIR, "strategy_report_acked.json")
# Image bytes go here (PUT /{sha256}), not into the report — see attach_images().
IMAGE_URL = os.environ.get(
    "BLAVE_STRATEGY_IMAGE_URL", "https://api.blave.org/openclaw/agent/strategy_image"
)
PROXY_TOKEN = os.environ.get("BLAVE_PROXY_TOKEN", "")

# Full-history chart export (lib/runner.py writes strategies/<name>/chart/) → S3 via
# /openclaw/agent/chart_data, chunk by chunk, OUTSIDE the strategies report above (that
# channel is 16MB-capped and carries stats.json tails for first paint). Progress is
# persisted per chunk so a failed tick resumes instead of re-sending; the manifest hash
# is the content hash, so an identical re-backtest uploads nothing.
CHART_URL = os.environ.get(
    "BLAVE_CHART_URL", "https://api.blave.org/openclaw/agent/chart_data"
)
_CHART_STATE_PATH = os.path.join(STATE_DIR, "strategy_chart_sync.json")
_CHART_CHUNK_GZ_MAX = 4 * 1024 * 1024  # mirrored in api/openclaw/agent_chart_data.py
# systemd TimeoutStartSec=120: budget + one in-flight request (45s) + the report POST
# (15s) must stay under it — stop early, resume next tick. A fresh chart set does read,
# sha1 and gzip every chunk, which on a 2-core box is real CPU, not just waiting on the
# api. What this budget no longer has to absorb is *repeated* work: each chunk is done
# exactly once and skipped on resume, whereas the overview ladder rebuilt itself from the
# whole chunk set every tick until it succeeded or hit its 40-tick deferral cap.
_CHART_TICK_BUDGET_SEC = 45
_CHART_REQUEST_TIMEOUT = 45
# A 409 (manifest not uploaded / chunks missing) means the api lost our staged set —
# e.g. commit hit the total-size cap and swept it — so the persisted progress is a lie:
# start that hash over. Bounded so a 409 that never clears can't loop every tick forever.
_CHART_MAX_RESETS = 3
_CHART_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")  # must match the api's chart/version gate

# Strategy versions (.claude/docs/strategy-versions.md). lib/runner.py freezes every
# BACKTEST into strategies/<name>/versions/{index.json, v<N>.json}; two channels out:
#   - the summary list rides the strategies report below (small, no code, no curve)
#   - each v<N>.json blob is PUT here once — immutable, so a version is never re-sent
# Same one-way shape as the chart upload, minus the staging dance: a version has one
# object, so there is no half-uploaded set to hide behind a commit.
VERSION_URL = os.environ.get(
    "BLAVE_VERSION_URL", "https://api.blave.org/openclaw/agent/version"
)
_VERSION_STATE_PATH = os.path.join(STATE_DIR, "strategy_version_sync.json")
# Small next to the chart's 45s: blobs are one request each and the whole tick has to fit
# inside blave-agent-strategies.service's TimeoutStartSec=120 alongside images (30) +
# charts (45) + the report POST (15). Versions go FIRST so a slow chart set can't starve
# them, and the leftovers just go out on the next tick.
_VERSION_TICK_BUDGET_SEC = 10
_VERSION_REQUEST_TIMEOUT = 15
_VERSION_GZ_MAX_BYTES = 4 * 1024 * 1024
# A 404 means the api does not serve this endpoint yet (deploy order: api ships before the
# machine side). Silent — it is not a failure — but not a forever per-tick probe either:
# back off an hour, which costs at most one delayed hour on a misordered deploy.
_VERSION_404_BACKOFF_S = 3600

# Strategy files set these near the top (see references/strategy-code.md).
# STRATEGY_NAME is the technical id; DISPLAY_NAME / DESCRIPTION are the
# human-facing name + one-line blurb driving the workspace list/detail, so a
# user isn't reading snake_case ids. MODE="live" = deployed for live trading ->
# "live"; anything else (backtest/draft) -> "draft". LOGIC = the entry/exit/stop
# rules, usually a multi-line triple-quoted string (strategy_logic()).
FIELDS = ("STRATEGY_NAME", "DISPLAY_NAME", "DESCRIPTION", "MODE", "LOGIC")
# Fallback only — see strategy_consts(). A quote inside the value ends the match
# early here ("Bob's BTC trend" -> "Bob"), which is why ast is the primary path.
_FALLBACK_RE = {
    **{field: re.compile(r'^\s*%s\s*=\s*["\']([^"\']*)["\']' % field, re.M)
       for field in FIELDS if field != "LOGIC"},
    "LOGIC": re.compile(
        r'^\s*LOGIC\s*=\s*(?:"""(.*?)"""|\'\'\'(.*?)\'\'\'|["\']([^"\'\n]*)["\'])',
        re.M | re.S),
}


def strategy_consts(src):
    """The module-level string constants above, as a dict (missing keys absent).

    Parsed with `ast`, not regex: a name or blurb containing an ASCII quote —
    `DISPLAY_NAME = "Bob's BTC trend"` — used to be silently truncated at that
    quote, which reads as a half-written name rather than an obvious failure.
    Falls back to the regexes when the file doesn't parse: a strategy with a
    syntax error still has to show up in the workspace list.
    """
    out = {}
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        for field, pattern in _FALLBACK_RE.items():
            m = pattern.search(src)
            if m:
                out[field] = m.group(m.lastindex)   # LOGIC's pattern has one group per quote style
        return out
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not isinstance(node.value, ast.Constant) or not isinstance(node.value.value, str):
            continue
        for target in node.targets:
            # first assignment wins, matching the regexes this replaced
            if isinstance(target, ast.Name) and target.id in FIELDS and target.id not in out:
                out[target.id] = node.value.value
    return out


# Strategy logic (contract: the workspace's 策略邏輯 disclosure). The desktop app parses the
# same file with shell/main.js stratLogic — both run tests/fixtures/strategy_logic.json, so
# change the two together.
LOGIC_KEYS = ("entry", "exit", "stop")
_LOGIC_RULE_MAX, _LOGIC_RULES_MAX, _LOGIC_TEXT_MAX = 300, 12, 2000
_LOGIC_PREFIX_RE = re.compile(r"^(entry|exit|stop)\s*[:：]\s*(.*)$")
# Older strategies carry the rules only as a header comment. Same 2000-char header window as
# strategy_type(); continuation lines are comments indented at least two spaces after `#`.
_LOGIC_HEADER_RE = re.compile(r"^[ \t]*#[ \t]*Logic[ \t]*[:：](.*)$", re.M)
_LOGIC_CONT_RE = re.compile(r"^[ \t]*#[ \t]{2,}(\S.*)$")
_LINE_SPLIT_RE = re.compile(r"\r\n|\r|\n")   # not str.splitlines(): JS splits on these three only


def _logic_rules(text):
    groups = {k: [] for k in LOGIC_KEYS}
    current = None
    for raw in _LINE_SPLIT_RE.split(text):
        line = raw.strip()
        if not line:
            continue
        m = _LOGIC_PREFIX_RE.match(line)
        if m:
            current = groups[m.group(1)]
            current.append(m.group(2).strip())
        elif current is not None:
            current[-1] = (current[-1] + " " + line).strip()
    return {k: [r[:_LOGIC_RULE_MAX] for r in v if r][:_LOGIC_RULES_MAX]
            for k, v in groups.items()}


def strategy_logic(src, logic_const=None):
    """{"entry": [...], "exit": [...], "stop": [...]} | {"text": str} | None.

    `logic_const` is the file's LOGIC string (strategy_consts()["LOGIC"]); without one,
    the `# Logic:` header comment, where a `[...]` value is the template's placeholder."""
    text = (logic_const or "").strip()
    if text:
        if not any(_LOGIC_PREFIX_RE.match(l.strip()) for l in _LINE_SPLIT_RE.split(text)):
            return {"text": text[:_LOGIC_TEXT_MAX]}
        rules = _logic_rules(text)
        if any(rules.values()):
            return rules
    m = _LOGIC_HEADER_RE.search(src[:2000])
    if not m:
        return None
    parts = [m.group(1).strip()]
    for line in _LINE_SPLIT_RE.split(src[m.end():])[1:]:
        cont = _LOGIC_CONT_RE.match(line)
        if not cont:
            break
        parts.append(cont.group(1).strip())
    text = " ".join(p for p in parts if p).strip()
    if not text or text.startswith("["):
        return None
    return {"text": text[:_LOGIC_TEXT_MAX]}


# Telemetry attributes for the platform's funnel events (strategy_created / backtest_done /
# deployed). Both are read from the strategy FILE, so they exist from the first report and
# for Type B too; neither may ever block a report — unknown is None, and absent on the wire.
# Computed in scan() only: signature() runs after every tool step and must not pay a second
# ast.parse per file (strategy_consts is mirrored verbatim in api and cannot share its tree).
# Same rule as the desktop app (shell/renderer/export.js xpIsTypeB / xpIsPortfolio);
# re.ASCII so `# Type: C組合` matches as it does in JS, where \b is ASCII-only.
_TYPE_RE = re.compile(r"^#\s*Type:\s*([ABC])\b", re.M | re.ASCII)
# lib.data price fetchers → market. Only PRICE fetchers: a BTC strategy that reads a Taiwan
# flow as a feature still fetches its bars with fetch_kline.
_TW_FUTURES = "tw_futures"   # internal: resolved by SYMBOL below, never reported
_PRICE_FETCHERS = {
    "fetch_kline": "crypto", "fetch_kline_batch": "crypto", "fetch_bingx_kline": "crypto",
    "fetch_okx_kline": "crypto", "fetch_bitunix_kline": "crypto", "fetch_hyperliquid_kline": "crypto",
    "fetch_twstock_price": "tw_stock", "fetch_twstock_price_adj": "tw_stock",
    "fetch_twstock_price_batch": "tw_stock", "fetch_twstock_price_adj_batch": "tw_stock",
    "fetch_twstock_wide": "tw_stock",
    "fetch_twstock_ohlcv": "tw_stock",
    "fetch_twfutures_ohlcv": _TW_FUTURES, "fetch_twfutures_ohlcv_batch": _TW_FUTURES,
    "fetch_txf_daily_public": _TW_FUTURES,
    "fetch_stock_futures_batch_daily": "tw_stock_futures",
    "fetch_usstock_price": "us_stock",
    "fetch_forex_price": "forex",
    "fetch_db_kline": "global_futures",
}
_TW_INDEX_FUTURES = ("TXF", "MXF", "TMF")
# Telemetry-only fallback (strategy_market_hint): the lib.data price fetchers _PRICE_FETCHERS
# deliberately lacks. Never fold these into _PRICE_FETCHERS — strategy_market drives order venue
# checks, quote currency and bar timing, and a BTC strategy filtering on the TAIEX would turn mixed.
_TW_INDEX_LEG = "tw_index_leg"   # internal: resolved by SYMBOL, never reported
_HINT_FETCHERS = {
    "fetch_binance_ticker_24h": "crypto",
    "fetch_twstock_quote": "tw_stock", "fetch_twstock_quote_batch": "tw_stock",
    "fetch_twstock_quote_all": "tw_stock",
    "fetch_twse_day_all_public": "tw_stock",
    "fetch_twmarket_index": _TW_INDEX_LEG, "fetch_twmarket_index_public": _TW_INDEX_LEG,
}
_MARKETS = frozenset({"crypto", "tw_index_futures", "tw_stock_futures", "tw_stock", "us_stock",
                      "forex", "global_futures", "mixed"})
_TW_STOCK_CODE_RE = re.compile(r"\d{4,6}[A-Z]?")
_FUTURES_CODE_RE = re.compile(r"[A-Z]{2}F")
_FETCHER_NAME_RE = re.compile(r"\bfetch_[a-z0-9_]+\b")
_SYMBOL_RE = re.compile(r'''^\s*SYMBOL\s*=\s*["']([^"']*)["']''', re.M)


def strategy_type(src):
    """'A' / 'B' / 'C' from the `# Type:` header comment (first 2000 chars), else None."""
    m = _TYPE_RE.search(src[:2000])
    return m.group(1) if m else None


def _referenced_fetchers(src):
    """(names of the lib.data price fetchers the source refers to, its literal SYMBOL or
    None). `ast`, so comments and string literals never count and a name is matched whole.
    Falls back to regexes over comment-stripped lines when the file does not parse."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        code = "\n".join(line.split("#", 1)[0] for line in src.splitlines())
        m = _SYMBOL_RE.search(code)
        return ({n for n in _FETCHER_NAME_RE.findall(code) if n in _PRICE_FETCHERS},
                m.group(1) if m else None)
    found, symbol = set(), None
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.ImportFrom):   # `import fetch_kline as fk` hides the name
            found.update(a.name for a in node.names)
        if symbol is None and isinstance(node, ast.Assign) \
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str) \
                and any(isinstance(t, ast.Name) and t.id == "SYMBOL" for t in node.targets):
            symbol = node.value.value   # first assignment wins, as strategy_consts
    return found & set(_PRICE_FETCHERS), symbol


def usstock_tickers(src):
    """The tickers the source's fetch_usstock_price calls name — a string literal, or a
    module-level name bound once to one — spelled as lib.data._us_symbol does ('brk.b' →
    'BRK-B'); None when the file does not parse or any call's ticker is something else (a
    loop variable, a list), i.e. cannot be told without running the code. Empty set: no call."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return None
    consts, seen = {}, set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            n = node.targets[0].id
            ok = isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
            consts[n] = node.value.value if ok and n not in seen else None
            seen.add(n)
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if (f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None) \
                != "fetch_usstock_price":
            continue
        arg = node.args[0] if node.args else next(
            (k.value for k in node.keywords if k.arg == "symbol"), None)
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            t = arg.value
        elif isinstance(arg, ast.Name) and consts.get(arg.id):
            t = consts[arg.id]
        else:
            return None
        out.add(t.strip().upper().replace(".", "-"))
    return out


def strategy_market(src):
    """Which market the strategy's prices come from: crypto / tw_index_futures /
    tw_stock_futures / tw_stock / us_stock / forex / global_futures / mixed (two or more), or None
    (no lib.data price fetcher — the user's own data — or not decidable).

    fetch_twfutures_ohlcv[_batch] serves index and stock futures alike, so SYMBOL decides:
    TXF / MXF / TMF (R1 suffix accepted, as the fetcher does) is the index; any other
    literal SYMBOL is a stock future. No literal SYMBOL → None rather than a guess."""
    fetchers, symbol = _referenced_fetchers(src)
    kinds = {_PRICE_FETCHERS[n] for n in fetchers}
    if _TW_FUTURES in kinds:
        kinds.discard(_TW_FUTURES)
        sym = _tw_futures_root(symbol)
        # an undecidable futures leg next to another market is still two markets
        kinds.add(("tw_index_futures" if sym in _TW_INDEX_FUTURES else "tw_stock_futures")
                  if sym else None)
    if len(kinds) > 1:
        return "mixed"
    return kinds.pop() if kinds else None


def txf_daily(src):
    """"free" | "any" | None: does the strategy trade TXF / MXF / TMF on daily bars from lib.data's Taiwan futures
    fetchers (same rule as lib/runner._on_free_txf_daily, read from the source). "free" = it calls
    fetch_txf_daily_public itself, so its bars are the key-free ones with Blave data too."""
    fetchers, symbol = _referenced_fetchers(src)
    if not any(_PRICE_FETCHERS[n] == _TW_FUTURES for n in fetchers) or _tw_futures_root(symbol) not in _TW_INDEX_FUTURES \
            or re.search(r'^\s*INTERVAL\s*=\s*["\']\d+d["\']', src, re.M) is None:
        return None
    return "free" if "fetch_txf_daily_public" in fetchers else "any"


def _tw_futures_root(symbol):
    sym = re.sub(r"[^A-Z0-9]", "", symbol.upper()) if symbol else ""
    return sym[:-2] if sym.endswith("R1") and len(sym) > 2 else sym


def _hint_scan(src):
    """(every name the source refers to, its literal SYMBOL or None, its string constants or
    None when the file does not parse). One parse, one walk; same name / SYMBOL rules as
    _referenced_fetchers, which stays untouched because strategy_market depends on it."""
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        code = "\n".join(line.split("#", 1)[0] for line in src.splitlines())
        m = _SYMBOL_RE.search(code)
        return set(_FETCHER_NAME_RE.findall(code)), (m.group(1) if m else None), None
    names, symbol, strings = set(), None, []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.ImportFrom):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            strings.append(node.value)
        if symbol is None and isinstance(node, ast.Assign) \
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str) \
                and any(isinstance(t, ast.Name) and t.id == "SYMBOL" for t in node.targets):
            symbol = node.value.value
    return names, symbol, strings


def _ticker_forms(s):
    """(front, back): front = upper-cased, .TW / .TWO dropped, punctuation kept — the only form
    the Taiwan-stock shape is tested on, so '08:45' / '2024-01' never pass as a code; back =
    front with only A-Z0-9 and a trailing R1 dropped, as strategy_market reads SYMBOL."""
    front = s.strip().upper()
    for suffix in (".TWO", ".TW"):
        if front.endswith(suffix):
            front = front[:-len(suffix)]
            break
    back = re.sub(r"[^A-Z0-9]", "", front)
    if back.endswith("R1") and len(back) > 2:
        back = back[:-2]
    return front, back


def strategy_market_hint(src, market):
    """Funnel telemetry only — strategy_market's answer, else a guess from what it leaves
    undecided: the fetchers in _HINT_FETCHERS, and an index-futures fetcher whose SYMBOL is
    not a literal. Nothing that orders, prices or times bars may read this. Never raises."""
    if market is not None:
        return market
    try:
        hint = _market_hint(src)
    except Exception:
        return None
    return hint if hint in _MARKETS else None


def _market_hint(src):
    names, symbol, strings = _hint_scan(src)
    legs = []   # (is_tw_futures_leg, market or None)
    for kind in {_HINT_FETCHERS[n] for n in names & set(_HINT_FETCHERS)}:
        if kind != _TW_INDEX_LEG:
            legs.append((False, kind))
        elif symbol:
            front, back = _ticker_forms(symbol)
            if back in _TW_INDEX_FUTURES:
                legs.append((False, "tw_index_futures"))
            elif _TW_STOCK_CODE_RE.fullmatch(front):
                legs.append((False, "tw_stock"))
        # an undecided index leg is dropped: most often a filter next to the real market
    futures = {n for n in names if _PRICE_FETCHERS.get(n) == _TW_FUTURES}
    if futures:
        leg = None
        if futures == {"fetch_txf_daily_public"}:   # accepts TXF / MXF / TMF only
            leg = "tw_index_futures"
        elif strings:
            forms = [_ticker_forms(c) for c in strings]
            index = any(b in _TW_INDEX_FUTURES for _, b in forms)
            other = any((_FUTURES_CODE_RE.fullmatch(b) and b not in _TW_INDEX_FUTURES)
                        or _TW_STOCK_CODE_RE.fullmatch(f) for f, b in forms)
            if index and not other:
                leg = "tw_index_futures"
        legs.append((True, leg))
    decided = {m for _, m in legs if m}
    if any(fut and m is None for fut, m in legs) and decided:
        return "mixed"   # an undecidable futures leg next to another market, as strategy_market
    if len(decided) > 1:
        return "mixed"
    return decided.pop() if decided else None


def _type_market(s):
    """{type, market, market_hint} for one scanned strategy, unknowns left out. Telemetry only:
    a failure here never costs the strategy its report, and a failing hint never costs type /
    market."""
    try:
        src = s.get("code") or ""
        attrs = {"type": strategy_type(src) or ("C" if s.get("is_portfolio") else None),
                 "market": strategy_market(src)}
    except Exception as e:
        print(f"strategy_reporter: type/market skipped for {s.get('name')}: {e!r}", file=sys.stderr)
        return {}
    out = {k: v for k, v in attrs.items() if v}
    if attrs["market"] is None:
        try:
            hint = strategy_market_hint(src, None)
        except Exception:
            hint = None
        if hint:
            out["market_hint"] = hint
    return out


# {path: (stamp, fallback_name, parsed)} — _parse_source's result while the file is unchanged.
# web_bridge's watcher calls signature() every 3 seconds and agent_turn after every tool step,
# and each call read and ast-parsed every strategy file. Rows go out as copies: _scan_sources,
# scan() and attach_images add keys to them.
_extract_cache = {}
# Served from the cache only once the file's mtime is this old (a future mtime never is): a
# write inside the filesystem's timestamp resolution, 2 s on FAT12/16/32, can keep the stamp.
_EXTRACT_SETTLE_S = 2
# Off on the desktop app (its daemon and report turns carry BLAVE_AGENT_LOCAL; agent_turn turns
# it off for a chat turn): a workspace there may sit on FAT/exFAT or a synced folder, where a
# same-length rename can keep inode, mtime and size and no ctime tells it apart, and a turn is
# one process, so the cache saves little.
_extract_cache_on = os.environ.get("BLAVE_AGENT_LOCAL") != "1"


def _source_stamp(st):
    """What tells the parsed file from a rewritten one. lib/strategy.py's rename puts the old
    mtime back, so a new name of the same byte length leaves mtime and size equal: os.replace
    gives the file a new inode, and utime moves the POSIX ctime. On Windows st_ctime is the
    creation time, so the file index carries it there."""
    stamp = (st.st_ino, st.st_mtime_ns, st.st_size)
    return stamp if os.name == "nt" else stamp + (st.st_ctime_ns,)


def _extract(path, fallback_name):
    if not _extract_cache_on:
        return _parse_source(path, fallback_name)
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    stamp = _source_stamp(st)
    settled = time.time() - st.st_mtime >= _EXTRACT_SETTLE_S
    hit = _extract_cache.get(path)
    if settled and hit and hit[0] == stamp and hit[1] == fallback_name:
        return dict(hit[2])
    s = _parse_source(path, fallback_name)
    if s is not None and settled:
        _extract_cache[path] = (stamp, fallback_name, s)
        return dict(s)
    return s


def _parse_source(path, fallback_name):
    try:
        # utf-8 explicit: Windows opens with the locale codepage and strategies
        # carry Chinese comments — a UnicodeDecodeError is not OSError and would
        # kill the whole scan. errors="replace" also keeps name resolution
        # identical to the delete path's read (command_listener).
        with open(path, encoding="utf-8", errors="replace") as f:
            src = f.read()
    except OSError:
        return None
    consts = strategy_consts(src)
    name = consts.get("STRATEGY_NAME") or fallback_name
    status = "live" if consts.get("MODE", "").lower() == "live" else "draft"
    # Ship the source too so the workspace can show it on click without a VM
    # round-trip. Files are small (a few KB); keep a sane cap so a runaway one
    # can't bloat the cache/stream. display_name falls back to the technical id
    # when the strategy predates the DISPLAY_NAME convention.
    return {
        "name": name,
        "display_name": consts.get("DISPLAY_NAME") or name,
        "description": consts.get("DESCRIPTION") or "",
        "logic": strategy_logic(src, consts.get("LOGIC")),
        "status": status,
        "code": src[:100000],
    }


def is_portfolio_stats(stats):
    """True only when this stats.json POSITIVELY identifies a Type C portfolio
    backtest. Basis (blave-agent lib/runner.py): the Type C branch writes
    the random_bh_benchmark `benchmark_*` fields and no `symbol` key at all,
    while the Type A branch always writes `symbol` and never calls
    random_bh_benchmark. Both signals must agree — an old Type A stats.json
    that predates the symbol field has no benchmark_* keys either, so it stays
    False. Anything ambiguous (no stats, unknown shape) is False: this feeds
    fund-blocking (command_listener._cmd_amounts) and the web picker's grey-out,
    where wrongly blocking a real Type A strands its config; a missed Type C
    merely keeps today's behavior. Single classification source — the
    command_listener guard imports this rather than re-deriving it."""
    if not isinstance(stats, dict):
        return False
    sym = stats.get("symbol")
    if isinstance(sym, str) and sym.strip():
        return False
    return any(isinstance(k, str) and k.startswith("benchmark_") for k in stats)


def _read_backtest(name):
    """Backtest output (lib/runner.py) always lands in strategies/<name>/stats.json
    — metrics + daily equity series + candles/panes/trades tails (≈1.7MB per 5min
    strategy), feeding the workspace's 回測數據 / 進出場紀錄 tabs. Returns the parsed
    dict, or None when the strategy has no backtest yet / it's unreadable. Carried in
    full only by report_cache (16MB endpoint); live chunks go through live_chunk()."""
    path = os.path.join(STRATEGIES_DIR, name, "stats.json")
    try:
        data = atomic_file.load_json(path)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# The library listing a strategy was installed from (references/marketplace.md install flow,
# written at the move step); the web's 策略庫 tells "on this machine" by it. Forks never get one.
SOURCE_FILE = "source.json"


def _read_source_id(name):
    """strategies/<name>/source.json's `marketplace_id` as a positive int, else None.
    Strict int: the web compares it with `===` against the listing id."""
    path = os.path.join(STRATEGIES_DIR, name, SOURCE_FILE)
    try:
        if not os.path.isfile(path):   # a FIFO would block the reporter on open
            return None
        with open(path, encoding="utf-8") as f:
            v = json.loads(f.read(4096)).get("marketplace_id")
    except Exception:   # agent-written: a bad file is no file (incl. RecursionError on deep JSON, py3.10)
        return None
    if type(v) is int and 0 < v < 10 ** 10:
        return v
    return None


def _read_scan(name):
    """Parameter-scan output (blave-agent lib/param_scan.write_scan) lands in
    strategies/<name>/scan.json — a rows×cols Sharpe grid + neighbourhood means +
    peak/plateau/current markers, feeding the workspace 穩健參數 tab. Same
    fail-soft contract as _read_backtest: None when absent / unreadable / not an
    object. Shape validation is the api's job (agent_strategies._clean_scan)."""
    path = os.path.join(STRATEGIES_DIR, name, "scan.json")
    try:
        data = atomic_file.load_json(path)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _read_wf(name):
    """Walk-forward output (blave-agent lib/walk_forward.run_walk_forward) lands
    in strategies/<name>/wf.json — the per-run picks, the stitched out-of-sample curve
    and the in/out-of-sample stats, feeding the workspace 樣本外驗證 tab. Same
    fail-soft contract as _read_scan: None when absent / unreadable / not an object.
    Shape validation is the api's job (agent_strategies._clean_wf)."""
    path = os.path.join(STRATEGIES_DIR, name, "wf.json")
    try:
        data = atomic_file.load_json(path)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# The machine's lib can restore a version in place (lib/strategy.py RESTORE_IN_PLACE, canon §9
# `inplace`). A TEXT match, never an import: this runtime updates itself while lib/ only moves
# when the user asks, and importing lib here would drag pandas into every report. The one
# definition — command_listener's version_restore handler asks the same function.
_RESTORE_IN_PLACE_RE = re.compile(rb"^RESTORE_IN_PLACE\s*=\s*1\b", re.M)
_lib_restore_cache = {}
# = command_listener._RERUN_ERRS; anything else in rerun.json / perf_refresh.json is not reported
RERUN_ERRS = ("REFUSED", "DATA", "TIMEOUT", "EXIT", "SUPERSEDED", "BUSY")


def _lib_flag(pattern):
    path = os.path.join(WORKSPACE, "lib", "strategy.py")
    try:
        st = os.stat(path)
    except OSError:
        return False
    key = (path, pattern.pattern)
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _lib_restore_cache.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        with open(path, "rb") as f:
            ok = bool(pattern.search(f.read()))
    except OSError:
        ok = False
    _lib_restore_cache[key] = (stamp, ok)
    return ok


def lib_restore_in_place():
    return _lib_flag(_RESTORE_IN_PLACE_RE)


# The machine's lib renames (lib/strategy.py STRATEGY_RENAME): its code_hash ignores the
# DISPLAY_NAME line, restore() keeps a name the user gave, rename() exists. Without it a rename
# would read as an edit (drift flag on a live strategy, a new version on the next backtest), so
# rename_strategy refuses and the report leaves `renamable` out — the page hides 〔改名〕.
_STRATEGY_RENAME_RE = re.compile(rb"^STRATEGY_RENAME\s*=\s*1\b", re.M)


def lib_renames():
    return _lib_flag(_STRATEGY_RENAME_RE)


_RENAME_NAME_RE = _CHART_NAME_RE   # = command_listener rename_strategy's name gate


# = lib/strategy.py code_hash / raw_code_hash / hash_matches (the runtime never imports lib);
# tests/fixtures/code_hash_name.json pins the three spellings (here, lib, shell/main.js).
_HASH_NAME_LINE_RE = re.compile(
    rb"(?:^|(?<=\n))DISPLAY_NAME[ \t]*=[ \t]*(?:\"[^\"\\\r\n]*\"|'[^'\\\r\n]*')[ \t]*(?:#[^\r\n]*)?(?:\r\n|\n|\r|\Z)")


def raw_code_hash(src_bytes):
    return hashlib.sha256(src_bytes).hexdigest()[:16]


def code_hash(src_bytes):
    return hashlib.sha256(_HASH_NAME_LINE_RE.sub(b"", src_bytes)).hexdigest()[:16]


def hash_matches(src_bytes, stored):
    return isinstance(stored, str) and stored in (code_hash(src_bytes), raw_code_hash(src_bytes))


def version_code_hash(name, n):
    """The hash v<n>'s code is compared by, or None. A lib that renames (lib_renames) wrote v<n>'s
    code back under the file's current DISPLAY_NAME and its runner compares name-blind: the
    name-blind hash of the stored code. An older lib wrote the bytes back as stored and compares
    exactly: the blob's own code_hash."""
    try:
        blob = atomic_file.load_json(os.path.join(STRATEGIES_DIR, name, "versions", f"v{n}.json"),
                                     encoding="utf-8")
        h, code = blob.get("code_hash"), blob.get("code")
    except (OSError, ValueError, AttributeError):
        return None
    if lib_renames() and isinstance(code, str) and code:
        return code_hash(code.encode("utf-8"))
    return h if isinstance(h, str) and h else None


def backtest_stale(name):
    """True = strategy.py is not the code of any stored version (a version is minted only by a
    successful backtest). The one judgment behind the save's STALE_BACKTEST refusal
    (command_listener._stale_backtest_refusal) and the report's stale_backtest list. Not judged
    (False): never versioned, index unreadable, no stored hash. The index's own stamps are tried
    before the current version's blob, which is read only when none of them matches."""
    try:
        with open(os.path.join(STRATEGIES_DIR, name, "strategy.py"), "rb") as f:
            src = f.read()
        idx = atomic_file.load_json(os.path.join(STRATEGIES_DIR, name, "versions", "index.json"),
                                    encoding="utf-8")
    except (OSError, ValueError):
        return False
    if not isinstance(idx, dict):
        return False
    items = idx.get("items") if isinstance(idx.get("items"), list) else []
    want = [h for h in (i.get("code_hash") for i in items if isinstance(i, dict)) if isinstance(h, str) and h]
    if any(hash_matches(src, h) for h in want):
        return False
    cur = idx.get("current")
    h = version_code_hash(name, cur) if isinstance(cur, int) and not isinstance(cur, bool) else None
    return bool(want or h) and not hash_matches(src, h)


# A pinned auto-iterate close queues its rerun (agent_turn.queue_pin_rerun); command_listener starts it within
# RERUN_QUEUE_POLL_S. Still queued after this long → shown as failed, not 重跑中 forever.
RERUN_QUEUED = "iterate_pin"   # = agent_turn.PIN_RERUN_QUEUED
RERUN_QUEUE_STALE_S = 120


def rerun_queue_stale(doc):
    """A queued rerun.json nobody started within RERUN_QUEUE_STALE_S: not a run in progress (the page offers 再跑一次,
    the automatic re-backtest and the next queue may take the strategy)."""
    at = doc.get("at") if isinstance(doc, dict) else None
    return (doc.get("status") == "running" and doc.get("queued") == RERUN_QUEUED and "pid" not in doc
            and isinstance(at, int) and not isinstance(at, bool) and time.time() - at > RERUN_QUEUE_STALE_S)


def _read_rerun(vdir):
    """versions/rerun.json (a restore's background re-run, written by command_listener) as
    {n, status, at, err?} — only the keys the web reads, each type-checked; None when absent,
    unreadable or malformed (no pending state is safer than a wrong one)."""
    try:
        doc = atomic_file.load_json(os.path.join(vdir, "rerun.json"), encoding="utf-8")
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    n, status, at = doc.get("n"), doc.get("status"), doc.get("at")
    if (isinstance(n, bool) or not isinstance(n, int) or n <= 0 or status not in ("running", "failed")
            or isinstance(at, bool) or not isinstance(at, int)):
        return None
    if rerun_queue_stale(doc):
        status, doc = "failed", {"err": "EXIT"}   # nobody picked it up (a listener older than the turn): 再跑一次 is offered
    out = {"n": n, "status": status, "at": at}
    if status == "failed":
        out["err"] = doc.get("err") if doc.get("err") in RERUN_ERRS else "EXIT"
    return out


PERF_REFRESH_FILE = "perf_refresh.json"   # = command_listener.PERF_REFRESH_FILE


def _read_perf(name):
    """The strategy's performance-freshness block for the report: {at, refresh?}, or None
    when there is no stats.json. `at` = stats.json's mtime — the last performance update
    (a backtest, a restore's re-run or a `stats_refresh`; a live tick does not write the
    file). `refresh` = strategies/<name>/perf_refresh.json, written by command_listener
    around a refresh: {status: running|failed, at, err?} with err in RERUN_ERRS (the page
    reuses the re-run's reason strings); absent when idle, and a separate key from
    versions.rerun on purpose — the two are drawn differently. Malformed → no refresh
    block, same stance as _read_rerun."""
    sdir = os.path.join(STRATEGIES_DIR, name)
    try:
        at = int(os.stat(os.path.join(sdir, "stats.json")).st_mtime)
    except (OSError, ValueError):
        return None
    out = {"at": at}
    try:
        doc = atomic_file.load_json(os.path.join(sdir, PERF_REFRESH_FILE), encoding="utf-8")
    except (OSError, ValueError):
        return out
    if not isinstance(doc, dict):
        return out
    status, rat = doc.get("status"), doc.get("at")
    if status not in ("running", "failed") or isinstance(rat, bool) or not isinstance(rat, int):
        return out
    refresh = {"status": status, "at": rat}
    if status == "failed":
        refresh["err"] = doc.get("err") if doc.get("err") in RERUN_ERRS else "EXIT"
    out["refresh"] = refresh
    return out


TRANSFER_FILE = "transfer.json"   # = command_listener.TRANSFER_FILE
TRANSFER_REFUSED = ("LOOKAHEAD", "END_PINNED", "SETTLEMENT_MASK")   # = command_listener.TRANSFER_REFUSED
TRANSFER_KEEP_S = 7 * 86400
_TRANSFER_TAIL_MAX = 300


def _read_transfer(name):
    """strategies/<name>/transfer.json (the run a desktop 送上雲端 / 拉回 started on this side,
    written by command_listener) as {kind, status, at, from?, err?, refused?, exit?, stopped_after_s?, tail?};
    None when absent, malformed, settled more than TRANSFER_KEEP_S ago, or a failed backtest that a
    later backtest has since answered (stats.json newer than the record)."""
    try:
        doc = atomic_file.load_json(os.path.join(STRATEGIES_DIR, name, TRANSFER_FILE), encoding="utf-8")
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    kind, status, at = doc.get("kind"), doc.get("status"), doc.get("at")
    if kind not in ("backtest", "trial") or status not in ("running", "failed", "done") \
            or isinstance(at, bool) or not isinstance(at, int):
        return None
    if status != "running":
        if time.time() - at > TRANSFER_KEEP_S:
            return None
        try:
            if kind == "backtest" and os.stat(os.path.join(STRATEGIES_DIR, name, "stats.json")).st_mtime > at + 1:
                return None
        except OSError:
            pass
    out = {"kind": kind, "status": status, "at": at}
    if doc.get("from") in ("desktop", "cloud"):
        out["from"] = doc["from"]
    if status == "failed":
        out["err"] = doc.get("err") if doc.get("err") in RERUN_ERRS else "EXIT"
        if out["err"] == "REFUSED" and doc.get("refused") in TRANSFER_REFUSED:
            out["refused"] = doc["refused"]   # which check (the runner's verdict file); absent = cannot tell
    if kind == "trial" and status != "running":
        ex = doc.get("exit")
        out["exit"] = ex if isinstance(ex, int) and not isinstance(ex, bool) else None
        if doc.get("stopped_after_s") is not None:
            out["stopped_after_s"] = 120
        if isinstance(doc.get("tail"), str):
            out["tail"] = doc["tail"][-_TRANSFER_TAIL_MAX:]
    return out


def _transfer_marker(name):
    try:
        st = os.stat(os.path.join(STRATEGIES_DIR, name, TRANSFER_FILE))
    except (OSError, ValueError):
        return "none"
    return f"{st.st_mtime_ns}:{st.st_size}"


def _read_versions(name):
    """The strategy's version summary for the report: {counter, current, items, drift,
    inplace?, rerun?}, or None when this strategy has never been versioned (an older config on
    the machine — the web then simply shows no version history).

    Carries the summary entries only: no code, no equity curve. 20 entries × ~200 bytes is
    the whole budget (canon §9) — the blobs go to S3 through sync_versions, and 20 copies
    of a strategy file would blow the report's size cap on their own.

    `drift` is the live-tick flag lib/runner.py writes when strategies/<name>/strategy.py
    stopped matching what the current version stored (canon §6). The web needs it to draw
    「上線中 · 檔案已改」 instead of a clean 「上線中」 — a clean badge over code nobody
    backtested is worse than no badge.

    `inplace: true` only when this machine's lib restores in place (absent = it does not —
    the workspace then asks the user to update instead of restoring). `rerun` only while a
    restore's background re-run is running or has failed (canon §5)."""
    vdir = os.path.join(STRATEGIES_DIR, name, "versions")
    try:
        idx = atomic_file.load_json(os.path.join(vdir, "index.json"), encoding="utf-8")
        items = idx["items"]
        if not isinstance(items, list):
            raise ValueError("items is not a list")
    except (OSError, ValueError, KeyError, TypeError):
        return None
    out = {
        "counter": idx.get("counter"),
        "current": idx.get("current"),
        "items": [i for i in items if isinstance(i, dict)],
        "drift": os.path.exists(os.path.join(vdir, "drift.json")),
    }
    if lib_restore_in_place():
        out["inplace"] = True
    rerun = _read_rerun(vdir)
    if rerun:
        out["rerun"] = rerun
    return out


def _scan_marker(name):
    """signature() column for strategies/<name>/scan.json: mtime+size or "none".
    No live/deployed exemption unlike _stats_marker — scan.json is only written by
    an explicit parameter scan, never by the per-bar tick, so tracking its mtime
    fires exactly when the user asked for something. Same ValueError note."""
    try:
        st = os.stat(os.path.join(STRATEGIES_DIR, name, "scan.json"))
    except (OSError, ValueError):
        return "none"
    return f"{st.st_mtime_ns}:{st.st_size}"


def _wf_marker(name):
    """signature() column for strategies/<name>/wf.json: mtime+size or "none".
    Same stance as _scan_marker — wf.json is only written by an explicit walk-forward
    validation, never by the per-bar tick, so there is no live/deployed exemption and
    its mtime moves exactly when the user asked for something."""
    try:
        st = os.stat(os.path.join(STRATEGIES_DIR, name, "wf.json"))
    except (OSError, ValueError):
        return "none"
    return f"{st.st_mtime_ns}:{st.st_size}"


def _deployed_names():
    """STRATEGY_NAMEs deployed for live trading per state/deployments.json — the
    deployment truth. A web-driven deploy runs the strategy with BLAVE_MODE=live in
    the environment and never edits the file's MODE constant, so file status alone
    ("draft") can't tell a deployed strategy from a real draft. Only `wait_for_bar`
    and `cron` entries count. Stale entries (unbound exchange leaving the checkbox
    on, Type B cron never pruned) over-exempt a non-deployed strategy — cost is an
    update delayed to turn end, accepted. Unreadable / missing / malformed registry
    → empty set (fail-open to current behavior: noisy, not mute); nothing may
    escape — this runs inside every signature() call on the live push path."""
    try:
        reg = atomic_file.load_json(os.path.join(WORKSPACE, "state", "deployments.json"))
    except (OSError, ValueError):
        return set()
    if not isinstance(reg, dict):
        return set()
    return {
        name for name, entry in reg.items()
        if isinstance(entry, dict) and entry.get("type") in ("wait_for_bar", "cron")
    }


def _stats_marker(name, status, deployed=frozenset()):
    """What signature() tracks for strategies/<name>/stats.json. A string either
    way — the whole signature is an opaque fingerprint, and same-typed elements
    keep sorted() total no matter what the other two columns hold.

    draft → mtime+size: this file belongs to the agent, and a re-run that
    overwrites it in place should reach the open workspace mid-turn.
    live (file MODE) or deployed (registry, `deployed` from _deployed_names) →
    existence only: a deployed strategy's stats.json is rewritten by the
    performance refresh (command_listener `stats_refresh` — the 更新績效 button
    and the pre-report sweep; a live tick itself writes state.json only, since
    blave-agent lib/runner.py stopped recomputing performance per bar). Older
    libs still rewrite it on every close, and tracking its mtime there would fire
    a full scan + a ≤1.5MB chunk + a workspace redraw once a bar, mid-conversation,
    for something the user never asked about — worst on exactly the users with
    real money running; the refresh pushes explicitly instead (_ON_APPLIED).
    Deployment truth is the REGISTRY, not the file: a web deploy
    sets BLAVE_MODE=live in the env and leaves MODE="backtest" in the file, which
    is exactly the strategy the status=="live" check missed (uid=32321: every 5min
    close pushed a ~0.5MB strategies chunk). Existence is the sensitivity the
    bool(backtest) fingerprint had, and the unconditional turn-end sync in
    web_bridge still carries anything the agent really changed.

    ValueError as well as OSError: `name` is the strategy file's STRATEGY_NAME
    constant, i.e. any string ast can parse — an embedded NUL or a lone surrogate
    makes os.stat raise ValueError, and letting that escape would take the whole
    turn's live push down with it. Matches _read_backtest's except clause."""
    try:
        st = os.stat(os.path.join(STRATEGIES_DIR, name, "stats.json"))
    except (OSError, ValueError):
        return "none"
    if status == "live" or name in deployed:
        return "exists"
    return f"{st.st_mtime_ns}:{st.st_size}"


def _perf_marker(name):
    """strategy_marker() column for the performance-refresh record: mtime+size or "none"
    (see point 4 of strategy_marker's docstring)."""
    try:
        st = os.stat(os.path.join(STRATEGIES_DIR, name, PERF_REFRESH_FILE))
    except (OSError, ValueError):
        return "none"
    return f"{st.st_mtime_ns}:{st.st_size}"


def _content_marker(s):
    """The parts of a reported strategy that no mtime marker watches: the source itself
    and the version ledger. Hashed rather than embedded — a 20-entry `versions` summary
    is ~4KB, and the manifest carries one marker per strategy."""
    parts = [s.get("code"), s.get("display_name"), s.get("description"), s.get("versions")]
    if s.get("source_marketplace_id") is not None:
        # only when present: a strategy without source.json keeps the marker it had, so the
        # update does not resend every strategy of the fleet once
        parts.append(s["source_marketplace_id"])
    blob = json.dumps(parts, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


def strategy_marker(s, image_sig=None):
    """The fingerprint ONE strategy is reported under — what the api stores and compares
    against on the next round (api/openclaw/agent_strategies.py `markers`).

    Two ways it differs from the columns signature() builds, both load-bearing:

    1. The image set is part of it. Images travel out of band (attach_images uploads
       them and writes only references into the report), so a strategy whose only change
       is a new pnl.png has identical stats/scan/wf markers — and with an unchanged
       marker this reporter would never send it, and the picture would never reach the
       workspace.
    2. stats.json is tracked by mtime+size even when the strategy is live/deployed.
       _stats_marker's "exists" exemption belongs to signature() and must stay there: it
       stops a per-bar stats.json rewrite from triggering a full scan + a live chunk +
       a workspace redraw mid-conversation once a bar. It must NOT be merged into this
       one. Until now the timer re-sent the whole inventory unconditionally every two
       minutes, so a deployed strategy's fresh numbers reached the cache anyway; under
       incremental reporting an "exists" marker never changes, and the cache would
       freeze permanently for exactly the users with real money running.
    3. The strategy's own CONTENT is in it (_content_marker). The three file markers
       above only watch the backtest OUTPUTS; the strategy file itself is not one of
       them. An agent that edits the code without re-running the backtest, and every
       Type B strategy (which never backtests at all), would otherwise be frozen in the
       platform's copy from the first report onwards — the workspace would show code
       nobody has run since.

    4. The performance-refresh record (perf_refresh.json) is in it. A refresh that FAILS
       leaves stats.json untouched, so every other column is unchanged — and the
       strategy would never be re-sent: the api would hold `running` forever and the
       page's 更新績效 would never settle. The file is written a few times a day at
       most, so one more stat per strategy costs nothing.

    Still nothing here parses a file: signature()'s cheapness is what lets agent_turn
    call it after every tool step, and _scan_sources has already read the sources this
    marker hashes."""
    name = s["name"]
    cols = [s["status"], _stats_marker(name, None), _scan_marker(name), _wf_marker(name),
            image_sig, _content_marker(s), _perf_marker(name)]
    # 5. A transfer run's record (transfer.json), for the same reason as point 4. Appended only when
    # the file exists, so the strategies that never had one keep the marker they had (no fleet resend).
    tm = _transfer_marker(name)
    if tm != "none":
        cols.append(tm)
    columns = json.dumps(cols, sort_keys=True)
    # Hashed, not the columns verbatim: `image_sig` carries the image FILENAMES, which the
    # agent writes and which are routinely descriptive. Five default filenames already make
    # a 256-char marker and eight agent-named ones measured 522 — past the api's field
    # limit, which answered 400, which this reporter reads as permanent, which meant that
    # strategy never reported again. A marker is only ever compared to another marker, so
    # hashing it loses nothing and the limit can never be reached.
    return hashlib.sha1(columns.encode("utf-8")).hexdigest()[:16]


def signature(include_newborn=False):
    """Cheap "has the inventory changed" fingerprint: name + status + the stats,
    scan and walk-forward markers above, with no stats.json / scan.json / wf.json parsed. agent_turn
    calls this after every tool step and only pays for scan() when it differs — a 5min strategy's
    stats.json is ~4.7MB, and parsing three of them on every step (0.30s vs
    0.004s, measured on uid=32321) lagged every chunk behind for nothing.

    Not free, though: _scan_sources() reads and ast-parses every strategy file that
    changed since the last call (_extract_cache), and all of them on the first call in a
    process — about 0.5 s of CPU for 174 files on a cloud machine. The deployment
    registry is read once per call here, not once per strategy."""
    deployed = _deployed_names()
    return json.dumps(sorted(
        [s["name"], s["status"], _stats_marker(s["name"], s["status"], deployed),
         _scan_marker(s["name"]), _wf_marker(s["name"]), s.get("source_marketplace_id")]
        for s in _scan_sources(include_newborn)
    ))


def _is_newborn(name, source_path):
    """True 只在「這檔還沒回測過(無 stats.json)、且源檔剛建立(<15 秒)」。

    兩個條件缺一不可:有 stats.json 就不是新生(已回測、早該顯示);源檔夠老
    也不是新生(存在很久只是沒回測,那是使用者的草稿,得照顯示)。所以既有
    策略——不管有沒有 stats.json——都不會被這個 guard 擋掉。源檔 mtime 取
    single-file 的 <name>.py 或 dir layout 的 strategy.py(呼叫端傳進來的 full)。
    stat 失敗一律回 False:寧可上報也不要誤刪一筆。呼叫端(_scan_sources)另疊
    _seen_names:上輪見過的名字連這個函式都不會進——mtime 分不出新生與剛被編輯的
    既有草稿,只有全新名字才允許走跳過。"""
    stats_path = os.path.join(STRATEGIES_DIR, name, "stats.json")
    if os.path.exists(stats_path):
        return False
    try:
        age = time.time() - os.stat(source_path).st_mtime
    except OSError:
        return False
    # 下界擋未來 mtime / 時鐘回撥:age 為負代表 mtime 不可信,寧可顯示不要藏
    return 0 <= age < _NEWBORN_GRACE_S


def _scan_sources(include_newborn=False):
    """Enumeration + source parse, WITHOUT reading stats.json. Shared by scan()
    and signature() so the layout rules live in exactly one place.

    Handles both layouts: strategies/<name>.py (single file) and
    strategies/<name>/strategy.py (Type C portfolio subdir). Skips the
    TEMPLATE_* scaffolding files (not the user's strategies) and dedupes by
    name (a name existing as both a .py and a dir shows once, live winning).

    include_newborn=True turns the newborn grace off. Only for agent_turn's pre-done push:
    the turn is over, so no tool is still writing the file, and a file the agent kept
    editing until the end would otherwise stay hidden past done."""
    by_name = {}
    if not os.path.isdir(STRATEGIES_DIR):
        return []
    read = set()
    for entry in sorted(os.listdir(STRATEGIES_DIR)):
        if entry.startswith(".") or entry == "__pycache__" or entry.startswith("TEMPLATE"):
            continue
        full = os.path.join(STRATEGIES_DIR, entry)
        if os.path.isfile(full) and entry.endswith(".py"):
            src_path = full
            read.add(full)
            s = _extract(full, entry[:-3])
        elif os.path.isdir(full):
            sp = os.path.join(full, "strategy.py")
            # A dir with no strategy.py is the backtest OUTPUT folder (stats.json /
            # pnl.png that run.py writes to strategies/<name>/), not a strategy. Skip
            # it — otherwise this empty shell dedupe-clobbers the real <name>.py source
            # (both 'draft', dir sorts first), wiping its code + DISPLAY_NAME.
            if not os.path.isfile(sp):
                continue
            src_path = sp
            read.add(sp)
            s = _extract(sp, entry)
        else:
            continue
        if not s:
            continue
        src_id = _read_source_id(s["name"])
        if src_id is not None:
            s["source_marketplace_id"] = src_id
        if not include_newborn and s["name"] not in _seen_names \
                and _is_newborn(s["name"], src_path):
            continue
        prev = by_name.get(s["name"])
        # keep the live one if a name shows up twice
        if prev is None or (prev["status"] != "live" and s["status"] == "live"):
            by_name[s["name"]] = s
    _seen_names.update(by_name)
    for path in list(_extract_cache):
        if path not in read:
            _extract_cache.pop(path, None)  # deleted strategy; pop: concurrent scans
    return list(by_name.values())


def scan(include_newborn=False, outputs=True):
    """The full inventory: sources plus each strategy's parsed backtest, parameter
    scan and walk-forward validation (all optional, all absent rather than null when
    missing).

    outputs=False (the timer, main()) leaves the three parsed files and what is judged from
    them to _read_outputs, which report_cache runs only for the strategies it sends:
    strategy_marker needs none of them, and parsing every stats.json each round was the
    timer's whole cost on a machine with many strategies."""
    strategies = _scan_sources(include_newborn)
    renamable = lib_renames()
    for s in strategies:
        # Same character limit as the blob upload (canon §9b): the summary list has no
        # limit of its own, but a name the upload path refuses would put 20 entries in
        # front of the user whose blob GET / compare 404 forever — a permanent 「還在
        # 同步」. One consistent "no version history" beats an inconsistent one.
        if _CHART_NAME_RE.fullmatch(s.get("name") or ""):
            vs = _read_versions(s["name"])
            if vs is not None:
                s["versions"] = vs
        pf = _read_perf(s["name"])
        if pf is not None:
            s["perf"] = pf
        tr = _read_transfer(s["name"])
        if tr is not None:
            s["transfer"] = tr
        if renamable and _RENAME_NAME_RE.fullmatch(s.get("name") or ""):
            s["renamable"] = True
        if outputs:
            _read_outputs(s)
    return strategies


def _read_outputs(s):
    """One scanned strategy's backtest, parameter scan and walk-forward, and what is judged
    from them; a strategy that already has them (is_portfolio is always set here) is left
    as it is."""
    if "is_portfolio" in s:
        return s
    bt = _read_backtest(s["name"])
    if bt is not None:
        s["backtest"] = bt
    sc = _read_scan(s["name"])
    if sc is not None:
        s["scan"] = sc
    wf = _read_wf(s["name"])
    if wf is not None:
        s["wf"] = wf
    # Web-side hint so the 下單設定 picker can grey the checkbox out; the
    # authoritative block is _cmd_amounts' save-time guard (a stale cache
    # here must not be the only defense). False when unknown — fail open,
    # see is_portfolio_stats.
    s["is_portfolio"] = is_portfolio_stats(bt)
    s.update(_type_market(s))   # the header wins; no header but a Type C backtest → C
    return s


# Live `strategies` chunks ride the webchat /report channel, capped at REPORT_BODY_MAX
# (2MB, api/openclaw/webchat.py) — unlike report_cache's 16MB endpoint. This is tiers 1-2's
# early budget, not the api's 413 line; that line and the wrapper/session_id headroom are
# _LIVE_CHUNK_SEND_MAX below.
_LIVE_CHUNK_BUDGET = int(1.5 * 1024 * 1024)
# Stripped tier by tier until the chunk fits. The web redraws the open strategy from
# every live chunk: tier 1 loses the 進出場紀錄 K 線/trades (back after the turn-end
# cache refetch), tier 2 also the equity curve — the list/status/metrics always arrive.
# A (key, subkey) pair drops only the subkey: benchmark_bh's ret_pct is a metric row.
_LIVE_STRIP_TIERS = (("candles", "panes", "trades"),
                     ("daily_dates", "daily_returns", "benchmark_band",
                      ("benchmark_bh", "series")))  # band / bh series ride on daily_dates
# The tiers above only cost the open strategy's charts until the turn-end refetch, so they
# start early at the 1.5MB budget. Summary rows cost a lot more (no code, no backtest on the
# rows the page has not opened), so they only start where the api would 413 the body:
# REPORT_BODY_MAX (2 * 1024 * 1024, api openclaw/webchat.py:913 at 044e62d8, rejected when
# `>`). The sent body is json.dumps(chunk) (ASCII-escaped, chars == bytes) plus WebSink's
# `"session_id": "..."`, ≤ 82 bytes since the api caps session ids at 64 chars; 4KB covers
# that with room for another wrapper field. Pinned in tests/check_live_chunk_summary_tier.py.
_LIVE_CHUNK_SEND_MAX = 2 * 1024 * 1024 - 4096
# Past both tiers the weight is outside `backtest` (code up to 100k chars, scan, wf,
# versions…), so rows shrink to the web list's summary row: the keys below that the row
# has (absent ones omitted), `symbol` lifted from the backtest. A subset of api
# agent_strategies._summary_fields (no has_scan / sig / updated_at). The web list already
# takes rows without `code` on every page load: filled from the detail the page fetched
# earlier, or the open panel is left alone.
_LIVE_SUMMARY_KEYS = ("name", "display_name", "status", "is_portfolio", "renamable", "type",
                      "market", "market_hint", "source_marketplace_id", "symbol",
                      "has_backtest", "has_trades")


def _summary_row(s):
    row = {k: s[k] for k in _LIVE_SUMMARY_KEYS if k in s}
    bt = s.get("backtest")
    if "symbol" not in row and isinstance(bt, dict) and bt.get("symbol"):
        row["symbol"] = bt["symbol"]   # the web sizes 台指期 rows in lots by it
    return row


def live_chunk(strategies, touched=None):
    """The `strategies` chunk for the chat stream (agent_turn mid-turn, web_bridge at
    turn end / after a command). Never images; the heavy backtest arrays only while the
    whole chunk stays under the /report cap — 7 strategies × 20k-candle tails = 413 and
    the workspace stopped updating (29026, 2026-08-21). Does not mutate `strategies`.

    Still over _LIVE_CHUNK_SEND_MAX (what the api's /report takes) after both backtest
    tiers: the strategies this turn did not touch become summary rows, then all of them.
    Returns None when even that does not fit — the caller sends nothing rather than a body
    the api answers with 413.

    `touched` (agent_turn only): names this turn's tools touched, so the web attributes a new
    strategy to the conversation that made it rather than to whichever sid carried it first.
    Added before the budget loop so it counts toward the cap.

    `has_backtest` / `has_trades` are set before any stripping: the web derives them from
    the arrays when the booleans are absent, so a stripped chunk read as "no strategy has
    a backtest". Same definition as api `agent_strategies._summary_fields` (non-empty list)."""
    out = [{k: v for k, v in s.items() if k != "images"} for s in strategies]
    for s in out:
        bt = s.get("backtest")
        if not isinstance(bt, dict):
            bt = {}
        daily_returns = bt.get("daily_returns")
        trades = bt.get("trades")
        s["has_backtest"] = isinstance(daily_returns, list) and bool(daily_returns)
        s["has_trades"] = isinstance(trades, list) and bool(trades)
    chunk = {"type": "strategies", "strategies": out}
    if touched is not None:
        chunk["touched"] = sorted(touched)
    for tier in _LIVE_STRIP_TIERS:
        if len(json.dumps(chunk)) <= _LIVE_CHUNK_BUDGET:
            break
        for s in out:
            bt = s.get("backtest")
            if isinstance(bt, dict):
                bt = {k: v for k, v in bt.items() if k not in tier}
                for key, sub in (t for t in tier if isinstance(t, tuple)):
                    if isinstance(bt.get(key), dict):
                        bt[key] = {k: v for k, v in bt[key].items() if k != sub}
                s["backtest"] = bt
    for keep in (touched or (), ()):
        if len(json.dumps(chunk)) <= _LIVE_CHUNK_SEND_MAX:
            return chunk
        chunk["strategies"] = [s if s.get("name") in keep else _summary_row(s)
                               for s in chunk["strategies"]]
    return chunk if len(json.dumps(chunk)) <= _LIVE_CHUNK_SEND_MAX else None


def _list_images(name):
    """(mtime, file, path, mime) for the newest ≤N image files under
    strategies/<name>/, oldest→newest so the tab reads left→right in time order."""
    d = os.path.join(STRATEGIES_DIR, name)
    out = []
    try:
        entries = os.listdir(d)
    except OSError:
        return out
    for f in entries:
        ext = os.path.splitext(f)[1].lower()
        mime = IMG_EXTS.get(ext)
        if not mime:
            continue
        p = os.path.join(d, f)
        try:
            st = os.stat(p)
        except OSError:
            continue
        if not os.path.isfile(p) or st.st_size > IMG_MAX_BYTES:
            continue
        out.append((st.st_mtime, f, p, mime))
    out.sort()
    return out[-_IMG_MAX_COUNT:]


def put_image(data, mime, token):
    """Upload one image to S3 via the api. Returns (its {hash} reference, or None so the
    caller falls back to inline base64; whether the api refused on the storage quota).
    Content-addressed: re-sending identical bytes overwrites the same key, so a retry
    after a failed report costs one PUT.

    507 is the only failure separated out, because it is the only one that does not
    clear by itself: every other failure (S3 down, rate limited, socket timeout) means
    the next tick re-sends the same bytes and the picture still arrives, while over
    quota the api drops the image outright — the inline-base64 fallback is refused for
    the same reason on arrival.

    Also the report pipeline's image channel (report_uploader._resolve_images), which
    has no base64 fallback and turns the same two outcomes into "defer the report" vs
    "ship it without that figure" — hence the neutral log prefix."""
    h = hashlib.sha256(data).hexdigest()
    req = urllib.request.Request(
        f"{IMAGE_URL}/{h}", data=data, method="PUT",
        headers={"Content-Type": mime, "x-api-key": f"proxy-{token}"},
    )
    try:
        urllib.request.urlopen(req, timeout=_IMG_UPLOAD_TIMEOUT).read()
    except urllib.error.HTTPError as e:  # subclass of the below; must be caught first
        print(f"[strategy_image] upload failed: {e}", file=sys.stderr)
        return None, e.code == 507
    except Exception as e:
        print(f"[strategy_image] upload failed: {e}", file=sys.stderr)
        return None, False
    return h, False


def record_image_quota(refused, uploaded, complete=True):
    """Persist — or clear — "the api is refusing this machine's images because the
    user's storage is full", for agent_turn to raise in chat.

    Nothing else can tell them. A report whose picture was dropped looks exactly like a
    report that never had one, so the workspace has nothing to render and no way to
    explain the gap; chat is the channel that reaches the user either way, and the agent
    is the only thing that can turn the fact into something they can act on.

    Set ONLY by a real 507 off the wire, never inferred from a missing picture — the
    sentence the agent ends up saying has to be a machine fact, not a deduction.

    Cleared by an upload that succeeded in the same pass: that is the only evidence this
    machine can have that the ceiling is no longer being hit. A pass that uploaded
    nothing at all — the common case, since unchanged signatures skip the upload
    entirely — is evidence of neither and leaves the file exactly as it was.

    Nor does a pass that ran out of its upload budget (`complete=False`): the image it
    never reached could be exactly the one being refused, so the ones that did fit are
    not the evidence this is asking for. Same rule as the paragraph above, applied to
    the images that were never attempted rather than the passes that attempt none.

    A file of its own rather than a field agent_turn edits: that process writes its
    "already mentioned this" marker beside this one, so a per-turn spawn and this timer
    never read-modify-write the same file."""
    if not (refused or (uploaded and complete)):
        return
    try:
        if refused:
            os.makedirs(STATE_DIR, exist_ok=True)
            with open(IMG_QUOTA_PATH, "w") as f:
                json.dump({"at": int(time.time())}, f)
        elif os.path.exists(IMG_QUOTA_PATH):
            os.remove(IMG_QUOTA_PATH)
    except OSError:
        pass


def attach_images(strategies, token=None, force=False):
    """TIMER-PATH ONLY: attach the strategy dirs' chart images to the report.
    Deliberately NOT part of scan() — the mid-turn live push rides the 2MB-capped
    webchat /report and images would blow it; the api carries images over when a
    report omits them, so the web still shows them. A signature file skips
    re-sending unchanged sets every 2 minutes. Returns the new signature dict
    for the caller to persist AFTER a successful POST.

    The bytes go to S3 (PUT /openclaw/agent/strategy_image/{hash}) and the report
    carries only {file, mime, hash} — the strategies cache is one 16MB-capped Redis
    key for the user's whole inventory, and base64 images were what filled it. An
    upload that fails falls back to inline base64: the api converts it on arrival,
    so the picture still reaches the workspace either way."""
    token = token or PROXY_TOKEN
    deadline = time.monotonic() + _IMG_UPLOAD_BUDGET_SEC
    old_sigs = {}
    # force: the api told us it no longer holds these strategies (report_cache's
    # `missing` answer), so "unchanged since we last sent it" is the wrong question —
    # re-attach everything. Uploads are content-addressed, so a re-send of bytes S3
    # already has costs one PUT and stores nothing new.
    if not force:
        try:
            with open(_IMG_SIG_PATH) as f:
                old_sigs = json.load(f)
        except (OSError, ValueError):
            pass
    new_sigs = {}
    refused = uploaded = skipped = False
    for s in strategies:
        b64_left = None  # 只有真的要退回 b64 時才算(見下面),那是例外路徑
        imgs = _list_images(s["name"])
        sig = [[f, int(m)] for (m, f, _p, _mime) in imgs]
        new_sigs.setdefault(s["name"], sig)
        if old_sigs.get(s["name"]) == sig:
            continue  # unchanged → omit key; the api keeps the previous set
        payload = []
        for (_m, f, p, mime) in imgs:
            try:
                with open(p, "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            if time.monotonic() < deadline:
                h, over_quota = put_image(data, mime, token)
            else:
                # Budget spent: not attempted, so it says nothing either way — and it
                # makes the whole pass silent about whether the ceiling cleared, since
                # this could be the image that would have been refused.
                h, over_quota = None, False
                skipped = True
            refused = refused or over_quota
            uploaded = uploaded or bool(h)
            entry = {"file": f, "mime": mime}
            if h:
                entry["hash"] = h
            else:
                if b64_left is None:
                    _read_outputs(s)   # the timer's scan has no backtest yet; it counts here
                    # 這支不含圖片時的序列化長度:api 存得下的量減掉它,才是這一支真正
                    # 還能塞多少 base64。整份一起量而不是用固定值,因為 2.68MB 的策略
                    # 加 3MB 的圖必定超過存檔上限,而 0.1MB 的策略綽綽有餘。
                    bare = len(json.dumps({k: v for k, v in s.items() if k != "images"}))
                    b64_left = max(0, min(_IMG_B64_FALLBACK_BUDGET,
                                          _STRATEGY_STORE_MAX_BYTES - bare))
                b64 = base64.b64encode(data).decode()
                if len(b64) > b64_left:
                    # Over the fallback budget: leave it out rather than build a body the
                    # api must refuse. new_sigs[name] = None below keeps the round honest
                    # — nothing is recorded as delivered, so the next tick tries again.
                    skipped = True
                    new_sigs[s["name"]] = None
                    continue
                b64_left -= len(b64)
                entry["b64"] = b64
            payload.append(entry)
        s["images"] = payload  # [] = 圖被清掉,明確清空
    record_image_quota(refused, uploaded, complete=not skipped)
    return new_sigs


class _ChartHTTPError(Exception):
    """HTTP 4xx/5xx from the chart api, with the status and a body excerpt for logs."""

    def __init__(self, code, body):
        super().__init__(f"HTTP {code}: {body}")
        self.code = code
        self.body = body or ""

    @property
    def permanent(self):
        """Retrying the same bytes can't fix it (except 429 = rate limited, and 409 =
        staged set gone, which the caller handles by starting over)."""
        return 400 <= self.code < 500 and self.code not in (409, 429)


def _chart_request(method, url, body, token, content_encoding=None,
                   timeout=_CHART_REQUEST_TIMEOUT):
    """One authenticated upload request, raising _ChartHTTPError on 4xx/5xx. Also the
    version blobs' transport (sync_versions) — same auth, same gzip body, same
    permanent-vs-retry judgement."""
    headers = {"x-api-key": f"proxy-{token}", "Content-Type": "application/json"}
    if content_encoding:
        headers["Content-Encoding"] = content_encoding
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        try:
            excerpt = e.read(200).decode("utf-8", "replace").strip()
        except Exception:
            excerpt = ""
        raise _ChartHTTPError(e.code, excerpt) from None


def _load_state_file(path):
    """An upload-progress file as a dict; {} when absent / unreadable / not an object —
    progress is a cache, and losing it costs a re-upload, never correctness."""
    try:
        state = atomic_file.load_json(path)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state_file(path, state):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with atomic_file.replacing(path) as f:
            json.dump(state, f)
    except OSError:
        pass


def _load_chart_state():
    return _load_state_file(_CHART_STATE_PATH)


def _save_chart_state(state):
    _save_state_file(_CHART_STATE_PATH, state)


def _save_chart_state_entry(name, entry):
    state = _load_chart_state()
    state[name] = entry
    _save_chart_state(state)


def _read_chart_manifest(name):
    path = os.path.join(STRATEGIES_DIR, name, "chart", "manifest.json")
    try:
        m = atomic_file.load_json(path)
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict) or not isinstance(m.get("hash"), str):
        return None
    if not isinstance(m.get("chunks"), list):
        return None
    return m


def _read_chunk(name, c):
    """Raw bytes of strategies/<name>/chart/chunk-<id>.json, or None when its sha1 no
    longer matches the manifest — the runner swapped a new set in under us."""
    path = os.path.join(STRATEGIES_DIR, name, "chart", f"chunk-{c.get('id')}.json")
    raw = atomic_file.read_bytes(path)
    return raw if hashlib.sha1(raw).hexdigest() == c.get("sha1") else None


def _upload_chart(name, manifest, entry, token, deadline):
    """Push one strategy's chart set; mutates `entry` and persists it after every
    chunk. Returns when done, out of time budget, or on the first failure — the next
    tick resumes from `entry`. A chunk whose sha1 no longer matches the manifest means
    the runner swapped a new set in mid-upload: stop, the next tick sees the new hash
    and starts over."""
    base = f"{CHART_URL}/{name}/{manifest['hash']}"
    if not entry.get("manifest_sent"):
        _chart_request("PUT", f"{base}/manifest", json.dumps(manifest).encode(), token)
        entry["manifest_sent"] = True
        _save_chart_state_entry(name, entry)
    uploaded = set(entry.get("uploaded") or [])
    for c in manifest["chunks"]:
        cid = c.get("id")
        if cid in uploaded:
            continue
        if time.monotonic() > deadline:
            return False
        raw = _read_chunk(name, c)
        if raw is None:
            print(f"[strategy_reporter] chart {name} chunk {cid} changed under us; retry next tick",
                  file=sys.stderr)
            return False
        gz = gzip.compress(raw, compresslevel=6)
        if len(gz) > _CHART_CHUNK_GZ_MAX:
            print(f"[strategy_reporter] chart {name} chunk {cid} too large ({len(gz)}B); giving up",
                  file=sys.stderr)
            entry["failed"] = True
            return False
        _chart_request("PUT", f"{base}/chunk/{cid}", gz, token, content_encoding="gzip")
        uploaded.add(cid)
        entry["uploaded"] = sorted(uploaded)
        _save_chart_state_entry(name, entry)
    _chart_request("POST", f"{base}/commit", b"{}", token)
    entry["done"] = True
    return True


def _fresh_entry(h, resets=0):
    return {"hash": h, "manifest_sent": False, "uploaded": [], "resets": resets}


def sync_charts(strategies, token=None):
    """TIMER-PATH ONLY (not the mid-turn web_bridge push — uploads can take a while).
    For each reported strategy: a chart/manifest.json whose hash differs from what we
    last finished → upload it; a strategy that vanished from the workspace → ask the
    api to drop its stored chart. Failures are logged and retried next tick."""
    token = token or PROXY_TOKEN
    state = _load_chart_state()
    names = [s["name"] for s in strategies if _CHART_NAME_RE.fullmatch(s.get("name") or "")]
    deadline = time.monotonic() + _CHART_TICK_BUDGET_SEC
    for gone in [n for n in state if n not in names]:
        if time.monotonic() > deadline:
            return
        try:
            _chart_request("DELETE", f"{CHART_URL}/{gone}", None, token)
        except _ChartHTTPError as e:
            print(f"[strategy_reporter] chart delete {gone} failed: {e}", file=sys.stderr)
            if not e.permanent:
                continue  # 429/5xx: retry next tick; a permanent 4xx just drops the entry
        except Exception as e:
            print(f"[strategy_reporter] chart delete {gone} failed: {e}", file=sys.stderr)
            continue
        state.pop(gone, None)
        _save_chart_state(state)
    for name in names:
        manifest = _read_chart_manifest(name)
        if manifest is None:
            continue
        entry = state.get(name) or {}
        # Entries written by ≤1.1.42 also carry overview_* keys. Nothing reads them any
        # more (only hash / manifest_sent / uploaded / resets / done / failed are), and the
        # next backtest replaces the entry wholesale — no migration needed.
        if entry.get("hash") != manifest["hash"]:
            entry = _fresh_entry(manifest["hash"])  # new set: a `failed` older hash unlocks here
            _save_chart_state_entry(name, entry)
        if entry.get("done") or entry.get("failed"):
            continue
        if time.monotonic() > deadline:
            break
        try:
            _upload_chart(name, manifest, entry, token, deadline)
        except _ChartHTTPError as e:
            resets = int(entry.get("resets") or 0)
            if e.code == 409 and resets < _CHART_MAX_RESETS:
                print(f"[strategy_reporter] chart upload {name}: {e}; restarting hash "
                      f"({resets + 1}/{_CHART_MAX_RESETS})", file=sys.stderr)
                entry = _fresh_entry(manifest["hash"], resets + 1)
            elif e.code == 409 or e.permanent:
                # Re-sending the same bytes can't fix a 400/413/…: stop hammering the api
                # every 2 minutes; only a new hash (re-backtest) clears `failed`.
                print(f"[strategy_reporter] chart upload {name} rejected, giving up until the "
                      f"chart changes: {e}", file=sys.stderr)
                entry["failed"] = True
            else:
                print(f"[strategy_reporter] chart upload {name} failed: {e}; retry next tick",
                      file=sys.stderr)
        except Exception as e:
            print(f"[strategy_reporter] chart upload {name} failed: {e}", file=sys.stderr)
        _save_chart_state_entry(name, entry)


def sync_versions(strategies, token=None):
    """TIMER-PATH ONLY. PUT every strategy version blob this machine has not sent yet to
    /openclaw/agent/version/<strategy>/<n> (.claude/docs/strategy-versions.md §9).

    A version is immutable, so this is one PUT per version, ever: the state file records
    what landed and nothing is re-sent. Its counterpart, the summary list, rides the report
    (_read_versions) and gets there first — the web is expected to show "still syncing"
    for the few seconds a blob lags its entry.

    Deletion is split (canon §8). Versions the runner pruned past 20 are NOT chased —
    chasing them means a second ledger of pending deletes for something the api sweeps at
    PUT time anyway. A deleted *strategy* is: DELETE /<strategy> for every name that left
    the ledger, because nothing else can tell the api (it cannot infer a deletion from a
    report, and the chart DELETE only covers strategies that got a chart uploaded).

    Failures are logged and retried next tick, with two exceptions that would otherwise
    repeat forever: a 404 (endpoint not deployed yet) backs the whole sweep off an hour
    silently, and a blob the api can only ever refuse — too large, or a permanent 4xx —
    is marked sent so it stops being offered."""
    token = token or PROXY_TOKEN
    state = _load_state_file(_VERSION_STATE_PATH)
    if float(state.get("defer_until") or 0) > time.time():
        return
    by_name = state.get("strategies")
    if not isinstance(by_name, dict):
        by_name = {}
    deadline = time.monotonic() + _VERSION_TICK_BUDGET_SEC
    names = [s["name"] for s in strategies if _CHART_NAME_RE.fullmatch(s.get("name") or "")]
    # Strategy deleted → ask the api to drop its stored versions, then drop its ledger
    # (canon §8). This is the only signal the api gets: it cannot infer a deletion from a
    # report, and the chart DELETE only covers strategies that got a chart uploaded.
    # The ledger entry stays until the api accepted, so a 5xx just retries next tick.
    for gone in sorted(set(by_name) - set(names)):
        if time.monotonic() > deadline:
            break
        try:
            _chart_request("DELETE", f"{VERSION_URL}/{gone}", None, token,
                           timeout=_VERSION_REQUEST_TIMEOUT)
        except _ChartHTTPError as e:
            if e.code == 404:  # endpoint not deployed yet — same silent hour as below
                _save_state_file(_VERSION_STATE_PATH,
                                 {"strategies": by_name,
                                  "defer_until": time.time() + _VERSION_404_BACKOFF_S})
                return
            print(f"[strategy_reporter] version delete {gone} failed: {e}", file=sys.stderr)
            if not e.permanent:
                continue  # 429/5xx: keep the entry and retry next tick
        except Exception as e:
            print(f"[strategy_reporter] version delete {gone} failed: {e}", file=sys.stderr)
            continue
        by_name.pop(gone, None)
    for name in names:
        versions = _read_versions(name)
        if not versions:
            continue
        local = [i.get("n") for i in versions["items"] if isinstance(i.get("n"), int)]
        # Pruned versions leave the machine for good; keeping their numbers would grow the
        # ledger without bound and re-uploading them is impossible anyway.
        sent = sorted(set(by_name.get(name) or []) & set(local))
        for n in local:
            if n in sent:
                continue
            if time.monotonic() > deadline:
                break
            path = os.path.join(STRATEGIES_DIR, name, "versions", f"v{n}.json")
            try:
                with open(path, "rb") as f:
                    gz = gzip.compress(f.read(), compresslevel=6)
            except OSError as e:  # pruned between index read and now — next tick re-reads
                print(f"[strategy_reporter] version {name} v{n} unreadable: {e}", file=sys.stderr)
                continue
            if len(gz) > _VERSION_GZ_MAX_BYTES:
                print(f"[strategy_reporter] version {name} v{n} too large ({len(gz)}B); skipped",
                      file=sys.stderr)
                sent.append(n)
                continue
            try:
                _chart_request("PUT", f"{VERSION_URL}/{name}/{n}", gz, token,
                               content_encoding="gzip", timeout=_VERSION_REQUEST_TIMEOUT)
            except _ChartHTTPError as e:
                if e.code == 404:
                    by_name[name] = sorted(sent)
                    _save_state_file(_VERSION_STATE_PATH,
                                     {"strategies": by_name,
                                      "defer_until": time.time() + _VERSION_404_BACKOFF_S})
                    return
                if e.code == 409:  # already stored — immutable, so that is success
                    sent.append(n)
                    continue
                print(f"[strategy_reporter] version {name} v{n} upload failed: {e}",
                      file=sys.stderr)
                if e.permanent:
                    sent.append(n)  # re-sending the same bytes cannot fix a 400/413
                    continue
                break  # 429 / 5xx — leave the rest for the next tick
            except Exception as e:
                print(f"[strategy_reporter] version {name} v{n} upload failed: {e}",
                      file=sys.stderr)
                break
            sent.append(n)
        by_name[name] = sorted(sent)
    _save_state_file(_VERSION_STATE_PATH, {"strategies": by_name})


def _config_version():
    """workspace 根的 VERSION(config 更新流程會 copy 進來)。讀不到 = None,
    fail-soft:舊機沒這個檔是常態,不值得噪音。"""
    return atomic_file.read_version(os.path.join(WORKSPACE, "VERSION"))


def _can_report():
    """Is this runtime able to produce agent reports?

    Probes the RUNTIME's own uploader module, not workspace/lib/: lib is a
    convenience layer the user's own agent may have edited, deleted or never
    updated, so its state says nothing about what this machine can actually do.
    The runtime directory is what publish.py ships as one unit.

    Existence, not import: a future uploader may do real work at import time, and
    "shipped with this release" is exactly the question the web's update prompt
    asks. Reads False fleet-wide until the uploader itself ships."""
    return os.path.exists(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "report_uploader.py")
    )


def report_schedules():
    """The `report_schedules` list (.claude/docs/report-schedules.md §5): one entry per
    workspace/report_jobs/<id>/ — the registration plus the last runs.jsonl line and
    the next fire time — or `{id, error}` for a job this runtime will not install.
    Not sorted; the web orders it."""
    import importlib
    # Sibling in the same runtime dir. Bare name on the machine (one flat dir),
    # package-qualified when the api tests load this module as blave_agent.runtime.*
    report_runner = importlib.import_module(
        (__package__ + "." if __package__ else "") + "report_runner")

    now = int(time.time())
    out = []
    for job_id, job, err in report_runner.list_jobs():
        if job is None:
            out.append({"id": job_id, "error": err})
            continue
        cron = job["schedule"]["cron"]
        pending = job.get("pending")
        last = report_runner.last_run(job_id)
        entry = {
            "id": job_id,
            "title": job["title"],
            "prompt": job["prompt"],
            "schedule_human": job["schedule"]["human"],
            "enabled": job["enabled"],
            "created_at": job["created_at"],
            "updated_at": job["updated_at"],
            "pending": None,
            "last_run": None,
            # In the job's own zone (contract §2/§3) — the payload stays plain unix
            # seconds, so nothing downstream of here changes.
            "next_run_at": (report_runner.cron_next(cron, now, job["schedule"].get("tz"))
                            if job["enabled"] else None),
        }
        if pending:
            entry["pending"] = {"since": pending["since"],
                                "stale": now - pending["since"] > report_runner.PENDING_STALE_S}
        if last:
            entry["last_run"] = {"at": last.get("started_at"), "status": last.get("status"),
                                 "report_ids": last.get("report_ids") or []}
            if last.get("status") == "failed":
                entry["last_run"]["error"] = last.get("error") or ""
        out.append(entry)
    return out


def report_failures():
    """The `report_failures` list: reports refused for good that are still sitting in
    reports/failed/, newest first. An entry whose file is gone (the agent re-sent the id
    and the uploader cleared it, or someone deleted it by hand) is no longer a failure
    the user needs to see, so the folder — not the fact file — decides membership."""
    try:
        facts = atomic_file.load_json(REPORT_FAILURES_PATH, encoding="utf-8")
    except FileNotFoundError:
        return []
    if not isinstance(facts, dict):
        return []
    out = []
    for rid, fact in facts.items():
        if not isinstance(fact, dict):
            continue
        if not os.path.isfile(os.path.join(REPORT_FAILED_DIR, f"{rid}.json")):
            continue
        out.append({"id": rid, "at": fact.get("at"), "title": fact.get("title"),
                    "error": fact.get("error"), "origin": fact.get("origin")})
    out.sort(key=lambda e: e["at"] if isinstance(e["at"], int) else 0, reverse=True)
    return out[:REPORT_FAILURES_MAX]


# 用戶常駐規則(web「Agent 常駐規則」面板的讀側)。同一個檔
# agent_turn.preferences_rule() 每輪整份注進 system prompt,agent 自己在對話裡也會
# 改它;這裡只負責把原文捎給平台,讓 web 顯示得出來(解析成規則陣列在 api 端做)。
# 路徑與上限跟 agent_turn 那兩個常數同值卻各寫一份:那支模組的 module-level 相依很重,
# timer oneshot 不該為了兩個常數把它拉進來(同 _TXF_ASSET_SPECS 的「複製不 import」)。
PREFERENCES_PATH = os.path.join(WORKSPACE, "state", "preferences.md")
PREFS_READ_MAX_CHARS = 16000  # = agent_turn.PREFS_HARD_CAP_CHARS


def _preferences():
    """state/preferences.md 的原文;沒有這個檔 = ""(還沒記過任何規則)。

    讀不動(權限/IO/編碼)回 None,呼叫端就整個欄位省略——api 把欄位缺席讀成
    「舊 runtime,維持現狀」(同 report_schedules 的 omitted-not-empty)。回 "" 會讓
    web 顯示成 0 條規則,使用者一存就把還有內容的檔案蓋掉。"""
    try:
        # encoding 明寫 + 有界讀取,兩件事都同 agent_turn.preferences_rule():
        # Windows 機的 locale 預設(cp950)會 UnicodeDecodeError,而失控寫爆的檔
        # 不該整份吞進 4GB 機的記憶體。
        with open(PREFERENCES_PATH, encoding="utf-8") as f:
            return f.read(PREFS_READ_MAX_CHARS)
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as e:
        print(f"[strategy_reporter] preferences unreadable: {type(e).__name__}: {e}",
              file=sys.stderr)
        return None


# 回覆語言設定(單行)。機器上唯一的一份定義:agent_turn 讀、command_listener
# 寫、web_bridge 驗 ui_lang 都從這裡拿——這支模組輕,三邊本來就 import 它。
# 三態:檔案不存在/空 = 自動;七碼之一(= web 的 <lang> 集合,web/app/__init__.py
# supported_langs);`custom:<text>` = 使用者自填的語言名稱(七種以外)。
REPLY_LANGS = ("zh", "cn", "en", "es", "pt", "vi", "ja")
# 用戶所在時區(report-schedules.md §2b)。平台從瀏覽器帶值、runtime 的 tz_set 落檔;
# 讀的人有兩個 process:agent 子行程的 TZ(agent_turn)與機器上的 lib.report。
# 路徑與讀法只有這一份,寫入在 command_listener._cmd_tz_set。
TIMEZONE_PATH = os.path.join(WORKSPACE, "state", "timezone")
TZ_MAX = 64


def read_timezone():
    """機器上記錄的 IANA 時區,或 ""(沒設過、讀不動、或那個值現在解不開)。
    解不開等於沒設定:寧可退回機器時間,也不要拿一個沒人認得的名字當時區。"""
    try:
        with open(TIMEZONE_PATH, encoding="utf-8-sig") as f:
            tz = f.readline(TZ_MAX + 1).strip()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as e:
        print(f"[strategy_reporter] timezone unreadable: {type(e).__name__}: {e}",
              file=sys.stderr)
        return ""
    if not tz or len(tz) > TZ_MAX:
        return ""
    try:
        ZoneInfo(tz)
    except (KeyError, ValueError):
        return ""
    return tz


REPLY_LANG_PATH = os.path.join(WORKSPACE, "state", "reply_lang")
REPLY_LANG_CUSTOM_PREFIX = "custom:"
REPLY_LANG_CUSTOM_MAX = 40
# 讀檔視窗:夠裝一行帶大量空白的手寫值,清洗後再判上限;第一行超過這個長度 = 當沒設定,
# 不截斷(截一半會得到錯但有效的語言名稱)
_REPLY_LANG_READ_MAX = 512
_reply_lang_warned = False


def parse_reply_lang_custom(text):
    """自訂語言文字的唯一清洗,回 (語系代碼, 自訂文字),無效一律 ("", "")。這段會原樣進
    每輪 prompt 尾端的方括號錨、也會回流到 web,只能當資料:
    - 任何空白(含換行、U+2028/2029/0085/\\x0b/\\x0c 這類行分隔、NBSP、全形空白、tab)換成
      一般空白並壓縮——不切行:切行會把「Ko<U+2028>rean」存成錯但有效的「Ko」;其餘不可印
      字元(控制字元、零寬 ZWSP/ZWNJ/ZWJ、雙向控制 RLO 等)刪除
    - `]` / `"` 換全形,免得提早關掉錨的方括號或引號;含 `<` `>` 整條無效(語言名稱用不到,
      也擋掉 HTML 回流與 `<<<` 鷹架)
    - 清洗後超過 REPLY_LANG_CUSTOM_MAX、或以鷹架標記開頭 → 無效
    - 清洗後(不分大小寫)剛好是七碼之一 → 正規化成該碼"""
    if not isinstance(text, str):
        return "", ""
    text = "".join(" " if ch.isspace() else ch for ch in text
                   if ch.isspace() or ch.isprintable())
    text = " ".join(text.split()).replace("]", "］").replace('"', "＂")
    if not text or len(text) > REPLY_LANG_CUSTOM_MAX or "<" in text or ">" in text:
        return "", ""
    if text.lower() in REPLY_LANGS:
        return text.lower(), ""
    try:
        # session_store 是同目錄的手足;延後 import 並接住例外:壞掉的手足不該讓 reporter
        # 或 listener 的 reply_lang_set 整個失敗,少掉的只是鷹架這一道(不在行首,偽造不出
        # 鷹架行;真正的防線是上面的換行 / `]` / `"`)
        import importlib
        scaffold_re = importlib.import_module(
            (__package__ + "." if __package__ else "") + "session_store").SCAFFOLD_RE
    except Exception as e:
        print(f"[strategy_reporter] session_store unavailable: {type(e).__name__}: {e}",
              file=sys.stderr)
        return "", text
    return ("", "") if scaffold_re.match(text) else ("", text)


def read_reply_lang_setting():
    """(語系代碼, 自訂文字);沒設、白名單外、讀不動一律 ("", "")。兩者互斥,至多一個
    非空。每輪都讀,壞檔不能讓整輪死。"""
    global _reply_lang_warned
    try:
        # Windows 機上 agent 用 PowerShell 寫的檔:5.1 的 `>` 重導是 UTF-16(帶 BOM),
        # Set-Content / Out-File -Encoding utf8 是帶 BOM 的 UTF-8。BOM 沒認出來就會靜默當沒設定
        with open(REPLY_LANG_PATH, "rb") as f:
            bom = f.read(2)
        encoding = "utf-16" if bom in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
        with open(REPLY_LANG_PATH, encoding=encoding) as f:
            # 文字模式的 readline 上限算的是解碼後的字元數,UTF-16 不會因為 2 byte/字提早超限;
            # 只在 \n / \r 切行,其餘行分隔字元交給 parse_reply_lang_custom 換成空白
            line = f.readline(_REPLY_LANG_READ_MAX + 1)
    except FileNotFoundError:
        return "", ""
    except (OSError, UnicodeDecodeError) as e:
        # 壞檔每輪都會再讀一次;同一個 process 只講一次,免得 log 被洗版
        if not _reply_lang_warned:
            _reply_lang_warned = True
            print(f"[strategy_reporter] reply_lang unreadable: {type(e).__name__}: {e}",
                  file=sys.stderr)
        return "", ""
    if len(line) > _REPLY_LANG_READ_MAX:
        return "", ""
    value = line.strip()
    if value.lower() in REPLY_LANGS:  # 手寫的 ZH 跟 custom:ZH 一樣正規化
        return value.lower(), ""
    if value.startswith(REPLY_LANG_CUSTOM_PREFIX):
        return parse_reply_lang_custom(value[len(REPLY_LANG_CUSTOM_PREFIX):])
    return "", ""


def _save_image_sig(name, sig):
    """Persist ONE strategy's image signature. Written immediately BEFORE the acked
    marker that covers it, never after: if the process dies between the two, the next
    round re-sends that strategy (its marker is not acked) and re-attaches its images
    (its saved sig matches, so attach_images omits them — and the api carries its
    references forward). The other order loses the pictures instead."""
    sigs = _load_state_file(_IMG_SIG_PATH)
    if sig is None:
        sigs.pop(name, None)
    else:
        sigs[name] = sig
    _save_state_file(_IMG_SIG_PATH, sigs)


def _post_json(url, payload, token):
    """One gzipped, authenticated report POST → the parsed JSON answer ({} when the api
    answered something that isn't an object). Raises _ChartHTTPError on 4xx/5xx —
    report_cache's callers already treat any exception as "failed, retry next round"."""
    body = _chart_request(
        "POST", url, gzip.compress(json.dumps(payload).encode(), 6), token,
        content_encoding="gzip", timeout=_REPORT_TIMEOUT,
    )
    try:
        answer = json.loads(body)
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def _send_one(s, round_id, token, marker, image_sig, acked, record=True):
    """POST one strategy and, only once the api has taken it, record what we sent.

    `record=False` (web_bridge's turn-end sync): send, but write neither ledger. Two
    processes report on this machine — the systemd timer's oneshot and the long-lived
    web_bridge — and they share these two files with no lock between them, so a
    concurrent read-modify-write silently drops one side's entries. Rather than add a
    cross-process lock for a file whose ONLY job is "skip what has not changed", the
    short-lived writer simply does not write: the cost is the timer re-sending those
    strategies once, within two minutes, and the api storing an identical object. The
    lock would have had to cover the image-signature file too, and getting that wrong
    loses pictures for good.

    `images` goes last whichever path added it first: the api's `sig` is a sha1 of the
    object as sent, and the timer (outputs read after attach_images) and web_bridge (before
    it) must send the same object as the same bytes, or the re-send reads as a change."""
    if "images" in s:
        s["images"] = s.pop("images")
    answer = _post_json(ONE_URL, {"strategy": s, "round": round_id, "marker": marker},
                        token)
    acked[s["name"]] = marker
    if record:
        # `dropped_images` = the api took the strategy but could not keep N of the images
        # we inlined (S3 was down for it too, and the object would not fit). Recording the
        # signature would tell this machine those pictures are delivered, and it would
        # never offer them again. None = "no idea what you have", so the next tick
        # re-attaches and re-uploads them.
        dropped = answer.get("dropped_images") if isinstance(answer, dict) else 0
        _save_image_sig(s["name"], None if dropped else image_sig)
        _save_state_file(_ACKED_PATH, acked)


def _send_manifest(payload, token, acked_before, record=True):
    """POST the manifest. One failure is handled here rather than by the caller: the api
    refusing the whole inventory on its count ceiling.

    That refusal says nothing about any individual strategy, and the /one POSTs that
    already landed this round have written acked markers — keeping them would mean the
    next round sends only the manifest, gets refused again, and never tells anyone
    anything. So the round's bookkeeping is rolled back to where it started (the api
    still holds those objects; they will simply be re-offered) and the failure is raised
    with the two numbers the user actually needs: how many strategies they have, and how
    many this api will hold."""
    try:
        return _post_json(MANIFEST_URL, payload, token)
    except _ChartHTTPError as e:
        if e.code != 413 or "too many strategies" not in e.body:
            raise
        try:
            detail = json.loads(e.body)
        except ValueError:
            detail = {}
        if record:
            # record=False(web_bridge)這個 process 從頭到尾就沒寫過這個檔,寫回去
            # 等於拿一份過時的快照蓋掉 timer 的條目——正是 record=False 要避免的事
            _save_state_file(_ACKED_PATH, acked_before)
        print(f"[strategy_reporter] the api will not cache this many strategies: "
              f"{detail.get('count', len(payload.get('names') or []))} on this machine, "
              f"limit {detail.get('limit', '?')} — delete some and the list will report "
              f"again", file=sys.stderr)
        raise


def report_cache(strategies, token=None, image_sigs=None, record=True):
    """Report the inventory to the backend cache (GET /strategies reads this on page
    load / reload). Reused by the timer AND by web_bridge after each turn.

    Incremental, one object per strategy: a strategy whose files have not changed since
    the api acknowledged it is not sent at all. What makes that safe is the manifest's
    answer rather than any policy of periodically re-sending everything — the api says
    which strategies it does not hold at the marker we just quoted (`missing`), and this
    resends exactly those, with their images forced, and closes the round again. One
    loop covers first boot, an expired cache, an evicted object, and a POST that never
    landed.

    The manifest carries the piggyback fields: config_version so the web can flag an
    outdated workspace config, can_report so it can gate reports on
    this machine, the scheduled-report registry for the 管理定期報告 modal, and the raw
    常駐規則 file (preferences) for the 「Agent 常駐規則」 settings pane.

    `image_sigs` is attach_images' return value. Persisting it is this function's job,
    per strategy and only after that strategy landed — a single save by the caller would
    tell the machine "the api has these images" for strategies whose POST failed, and
    those pictures would never be sent again. `record=False` sends without writing either
    ledger; see _send_one for why web_bridge uses it."""
    token = token or PROXY_TOKEN
    image_sigs = image_sigs or {}
    # One round = one scan(). /one and the manifest that closes it carry the same value,
    # so the api can tell a late manifest from an earlier round apart from a current one
    # and refuse to let it prune a strategy a newer round just added. Milliseconds: the
    # timer and web_bridge's turn-end sync can start inside the same second, and the api
    # only prunes entries strictly older than the manifest's round.
    round_id = int(time.time() * 1000)
    acked = _load_state_file(_ACKED_PATH)
    acked_before = dict(acked)
    by_name = {s["name"]: s for s in strategies}
    names = list(by_name)
    markers = {n: strategy_marker(by_name[n], image_sigs.get(n)) for n in names}

    # A strategy the api can only ever refuse (a nan in its stats, say — lib/runner.py
    # writes 'Total Fees Paid [%]' through a bare round(), so an honest machine can
    # produce one) must not take the round down with it. Without this the loop stops at
    # the first bad strategy, the manifest never goes out, and every OTHER strategy loses
    # its TTL refresh — the whole inventory expires in a day off one bad file. It stays
    # in the manifest's names because that is the truth (the machine has it, the api does
    # not), and it is simply not retried again inside this round.
    refused = set()
    throttled = False
    for name in names:
        if acked.get(name) == markers[name]:
            continue
        _read_outputs(by_name[name])
        try:
            _send_one(by_name[name], round_id, token, markers[name],
                      image_sigs.get(name), acked, record)
        except _ChartHTTPError as e:
            if e.code == 429:
                # Rate limited. Stop offering strategies, but DO go on to the manifest:
                # that is what refreshes every object's TTL, and skipping it because of a
                # throttle would expire the whole inventory in a day — the exact failure
                # this design exists to remove. The rest go out next round.
                print(f"[strategy_reporter] rate limited after {len(acked)} strategies; "
                      f"the rest go out next round", file=sys.stderr)
                throttled = True
                break
            if not e.permanent:
                raise
            print(f"[strategy_reporter] api refused {name}: {e}", file=sys.stderr)
            refused.add(name)

    # can_exec_test: command_listener._stats_refresh_args takes `exec_test` (ships in the same
    # runtime, so a literal); the page sends it only when this is True (spec lag-test-tab §5-2)
    payload = {"names": names, "markers": markers, "round": round_id,
               "can_report": _can_report(), "can_exec_test": True}
    version = _config_version()
    if version:
        payload["config_version"] = version
    try:
        payload["report_schedules"] = report_schedules()
    except Exception as e:
        # Omitted, not []: the api reads an absent field as "old runtime, keep what
        # you have" — an empty list would wipe the user's schedule list on a hiccup.
        print(f"[strategy_reporter] report_schedules failed: {type(e).__name__}: {e}",
              file=sys.stderr)
    try:
        payload["report_failures"] = report_failures()
    except Exception as e:
        # Omitted, not [], for the same reason: [] would clear the list in the web.
        print(f"[strategy_reporter] report_failures failed: {type(e).__name__}: {e}",
              file=sys.stderr)
    # 常駐規則的原文。這個 key 在不在,就是 api 端「這台機器支不支援在 web 管理規則」
    # 的旗標——所以 None(讀不動)必須整個省略,不能塞 "" 冒充「沒有規則」。
    prefs = _preferences()
    if prefs is not None:
        payload["preferences"] = prefs
    # 同樣是欄位在不在 = 能力旗標:reply_lang(這台收得了 reply_lang_set)、
    # reply_lang_custom(收得了 custom 文字);"" = 沒設定
    payload["reply_lang"], payload["reply_lang_custom"] = read_reply_lang_setting()

    answer = _send_manifest(payload, token, acked_before, record)
    missing = [] if throttled else [n for n in (answer.get("missing") or [])
                                    if n in by_name and n not in refused]
    if missing:
        print(f"[strategy_reporter] api is missing {len(missing)} strategy(ies); resending",
              file=sys.stderr)
        resend = [_read_outputs(by_name[n]) for n in missing]
        # force: the api lost these, so send everything about them — including images it
        # may no longer have references for. Without this the workspace's 回測 tab keeps
        # its pictures only by the api refusing to reconcile S3 forever.
        forced = attach_images(resend, token, force=True)
        for s in resend:
            markers[s["name"]] = strategy_marker(s, forced.get(s["name"]))
            try:
                _send_one(s, round_id, token, markers[s["name"]], forced.get(s["name"]),
                          acked, record)
            except _ChartHTTPError as e:
                if not e.permanent:
                    raise
                print(f"[strategy_reporter] api refused {s['name']}: {e}", file=sys.stderr)
        payload["markers"] = markers
        answer = _send_manifest(payload, token, acked_before, record)

    # Strategies that no longer exist here: drop their bookkeeping so neither file grows
    # without bound. Only after a successful manifest — a round that failed halfway says
    # nothing about what the machine still has.
    if record and any(n not in by_name for n in acked):
        _save_state_file(_ACKED_PATH, {n: m for n, m in acked.items() if n in by_name})
    sigs = _load_state_file(_IMG_SIG_PATH) if record else {}
    if record and any(n not in by_name for n in sigs):
        _save_state_file(_IMG_SIG_PATH, {n: v for n, v in sigs.items() if n in by_name})
    return json.dumps(answer)


def main():
    """Timer entry point (fallback path): scan + update the cache. The live
    path is web_bridge pushing a strategies chunk on the chat stream after
    each turn — this timer only covers idle / out-of-band changes."""
    if not PROXY_TOKEN:
        print("[strategy_reporter] BLAVE_PROXY_TOKEN not set; exiting", file=sys.stderr)
        sys.exit(1)
    strategies = scan(outputs=False)   # report_cache reads the outputs of what it sends
    sigs = attach_images(strategies)
    # A failed report used to exit(1) right here, which also skipped the two syncs below
    # — that is how uid=32321 ended up missing three chart chunks while its cache was
    # frozen. They are independent channels (S3, not the strategies cache) and a machine
    # that cannot report can still finish uploading versions and charts. The exit code
    # still reports the failure, it just does so last.
    ok = True
    try:
        resp = report_cache(strategies, image_sigs=sigs)
        print(f"[strategy_reporter] reported {len(strategies)} strategies: {resp}",
              file=sys.stderr)
    except Exception as e:
        ok = False
        print(f"[strategy_reporter] report failed: {e}", file=sys.stderr)
    sync_versions(strategies)  # before the charts: version blobs are small and the chart
    sync_charts(strategies)    # sweep can spend the whole remaining service timeout
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
