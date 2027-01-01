"""Command listener: deterministic web → machine operations, no LLM turn.

Runs as its own thread inside web_bridge so that nothing it does waits on
anything else. That isolation is the whole point, not an optimisation: the
bridge's main loop runs an agent turn synchronously, and a turn can take
minutes — the exact window in which a user is most likely to hit 停止交易.
A stop that queues behind a turn is not a kill switch.

Every command here is a data write with no judgment in it, which is why it does
not go through the agent (see AGENTS.md "No LLM in the execution loop" — the
same reasoning, applied to the web side). Anything needing judgment (write me a
strategy, why did this die) stays in the chat.

`amounts` (per-strategy sizing) IS here: the web confirms the exact numbers
with the user before sending, and the reconciler—not this command—decides if
any order actually fires. Sending orders directly stays out.

Secrets: `credentials` carries an exchange key to the workspace .env. It is
never printed, never echoed, and never included in an error message.
"""
import base64
import json
import contextlib
import functools
import hashlib
import math
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from zoneinfo import ZoneInfo

# Two load paths: web_bridge imports us from `current/` (script dir, siblings
# resolve for free), and `lib/venue.py` loads this file BY PATH from an agent
# turn whose sys.path holds only the workspace — importlib does not put the
# loaded file's directory on sys.path, so the sibling imports below are an
# ImportError there unless we do it ourselves. Append, not insert: the
# workspace's own modules keep winning name collisions. Guarded because
# exec_module re-runs this body on every venue.bind() in the same process.
_RUNTIME_DIR = os.path.dirname(os.path.abspath(__file__))
if _RUNTIME_DIR not in sys.path:
    sys.path.append(_RUNTIME_DIR)

import atomic_file
import capital_connect
import exec_style
import president_connect
import capital_local
import touchance_local
import hang_watch
import hyperliquid_connect
import fubon_local
import fubon_service
import sinopac_connect
import sinopac_local
import sinopac_service
import telegram_pairing
import refresh_capacity
import save_routing
import tick_gate
import turn_slots
import venue_traits
import strategy_transfer
import team_host
import ws_update

try:
    import fcntl
except ImportError:  # Windows — _env_lock goes through msvcrt instead
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
WORKSPACE_STATE = os.path.join(WORKSPACE, "state")
# Linux reconciler supervision unit (see systemd/blave-agent-reconciler.service).
# Ships to the whole fleet via the release channel's jobs.json (installed —
# the unit has no [Install] section at all, so `enable` is structurally
# impossible). _cmd_restart_reconciler only ever start/restart/stops it —
# NEVER enable, on purpose (Wei 2026-08-20): trading is opt-in, a reboot
# must force it off, the user presses 啟動下單 again to resume. `Restart=`
# inside the unit still covers a mid-session kill (patch restarting
# "gateway" etc.) — that's active-state crash recovery, unrelated to
# boot-time startup.
RECONCILER_UNIT = "blave-agent-reconciler.service"
RECONCILER_UNIT_PATH = f"/etc/systemd/system/{RECONCILER_UNIT}"
API_BASE = os.environ.get(
    "BLAVE_COMMAND_URL", "https://api.blave.org/openclaw/agent/command"
)
PROXY_TOKEN = os.environ.get("BLAVE_PROXY_TOKEN", "")

POLL_TIMEOUT = 40  # server holds ~25s; leave room before the socket gives up
BACKOFF_S = 5      # after a transport error, before re-polling
HEARTBEAT = os.path.join(WORKSPACE_STATE, "heartbeat", "command_listener")


def _log(msg):
    """Never takes a payload — a command body may hold an exchange key."""
    print(f"[command_listener] {msg}", file=sys.stderr)


def _beat():
    """So the portfolio report can say whether the stop button will work at all.
    A listener that died silently leaves a button that looks fine and does
    nothing, which is worse than a button that is visibly disabled."""
    try:
        os.makedirs(os.path.dirname(HEARTBEAT), exist_ok=True)
        with atomic_file.replacing(HEARTBEAT) as f:
            f.write(str(int(time.time())))
    except OSError:
        pass


# ── local (desktop) mode ─────────────────────────────────────────────────────
# Same framework, second place to run it: runtime/local_daemon.py hosts this
# module's scheduler thread and HANDLERS on the user's own computer. The switch
# is a deployment mode, not an OS — a cloud box never sets it, so every branch
# below it is dead code there; and the dev Macs that run the Linux-branch checks
# keep landing in the Linux branch. What changes under it: no crontab, no
# systemd/NSSM/tmux (the daemon supervises the reconciler itself), and the
# interpreter is always the one running us (the app's venv has the strategy
# deps — the opposite of /opt/blave-agent/venv, see _tick_one).
_LOCAL_HOST = None  # local_daemon registers its reconciler supervisor here
# local_daemon sets it: its supervisor runs one reconciler per exchange account (AccountSupervisors, spec
# desktop-multi-account-2026-12-17 §4.3) — the desktop's add-account gate opens only on a daemon that does
LOCAL_ACCOUNTS_READY = False

# Hyperliquid's network switch (lib/hl_sign.IS_MAINNET, spec hyperliquid v13 §26.2 a): set only in a test machine's
# service settings and carried to every workspace child, or a child there would read and sign for mainnet
HL_TESTNET_ENV = "BLAVE_HL_TESTNET"
_LOCAL_ENV_PASS = ("PATH", "HOME", "LANG", "USER", "SHELL", "TMPDIR",
                   "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE", "BLAVE_AGENT_HOME",
                   "BLAVE_AGENT_STATE", "BLAVE_KLINE_SOURCE", "PYTHONPYCACHEPREFIX", "BLAVE_HL_TESTNET")
# Windows only (see _local_child_env): prefixes stripped from the pass-through
# environment; the _LOCAL_ENV_PASS names survive even when they match.
_LOCAL_ENV_DROP = ("BLAVE_", "ANTHROPIC_", "OPENAI_")


# Venues a local-mode machine may bind. Paper only for now — widen it HERE, the
# one gate both bind paths (the signed `credentials` command and the chat bind,
# lib/venue.bind → _cmd_credentials) run through. Binance's permission check
# (_binance_bind_check) is no longer what this is waiting for: it runs in every
# mode now, cloud included.
LOCAL_OPEN_VENUES = frozenset({"PAPER"})


def _env_acl(path):
    """Cloud Windows: .env readable by Administrators only (POSIX gets 0600 from the write)."""
    if not _local_mode():
        capital_connect.restrict_admins(path)


def _sweep_env_temps():
    """Under the .env lock: a .env temp left by a killed writer is a plaintext copy of the
    keys, and "remove the key" must not leave one behind. 60 s spares the desktop shell's
    lock-free write of its own block (it lives for milliseconds)."""
    atomic_file.sweep_stale(WORKSPACE, older_than_s=60, only=".env")


def _local_mode():
    return os.environ.get("BLAVE_AGENT_LOCAL") == "1"


class _BinanceCheckFailed(Exception):
    """An apiRestrictions call that produced no verdict, tagged with the code
    token shell/binance_check.js uses for the same situation (NETWORK,
    RATE_LIMITED, IP_OR_KEY, BAD_KEY_FORMAT, BAD_SECRET, CLOCK, UNKNOWN) so the
    app can map a machine-side refusal with the table it already has."""

    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


# Every field must come back a boolean or there is no verdict. Withdrawal
# permission is no longer gated (Wei 2026-10-15: keys that can withdraw are
# accepted; the connect dialog only advises read + trade).
_BINANCE_PERMISSION_FIELDS = ("enableSpotAndMarginTrading", "enableFutures", "ipRestrict")
# Cooldown after Binance rate-limits us, monotonic deadline (audit S-2). The
# caller has no back-off of its own: the web command endpoint has no rate limit
# and a user whose connect attempt failed presses the button again — a 429
# retried becomes a 418, which bans THIS MACHINE's IP from Binance and takes
# the user's own strategy orders down with it. So the refusal has to cost
# nothing on the wire. Same windows as the desktop app's own lock
# (shell/binance_link.js:19 BACKOFF_MS). Plain module state, no lock: commands
# are dispatched ONE AT A TIME (the poll loop's BLPOP, local_daemon's file
# sweep) — whoever makes dispatch concurrent has to revisit this, or two
# parallel binds both read a stale deadline and both go out.
# SCOPE: this process. It covers the button (web command listener and the
# desktop daemon are both long-lived), NOT the chat bind — lib/venue.py
# exec_module()s a fresh copy of this file inside a per-turn child process, so
# that path always starts at 0.0 while sharing the same outbound IP. Left that
# way on purpose: a chat bind costs the user a whole turn to repeat, so it
# cannot produce the rapid retries this window exists for, and persisting the
# deadline to disk would need wall clock plus clamping for clock jumps — a
# stale file or a bad clock would then lock someone out of binding entirely,
# which is fail-closed in the wrong direction for a path nobody can spam.
_BINANCE_RL_BACKOFF_S = {429: 60, 418: 300}
_binance_rl_until = 0.0


def _binance_restrictions(api_key, secret):
    """GET /sapi/v1/account/apiRestrictions → the permission dict. Raises
    _BinanceCheckFailed on anything else. Mainnet only, hard-coded: the host
    decides which keys this verdict is about, so it is never a caller's choice.
    -2015 (IP_OR_KEY) is told apart from the rest on purpose — on a cloud
    machine the user's whitelist is the machine's IP, so "your whitelist does
    not match this machine" is the single most likely refusal. A RATE_LIMITED
    answer also arms a module-level cooldown (_binance_rl_until) that every
    later call refuses inside, without a request."""
    if time.monotonic() < _binance_rl_until:
        # inside the cooldown: refuse without touching the network. No seconds
        # in the message on purpose — this string is shown to the user as is,
        # and "try again in N seconds" is a promise the exact N would have to
        # earn; the UI says "in a few minutes" instead (audit M-1).
        raise _BinanceCheckFailed("RATE_LIMITED", "backing off from Binance's rate limit")
    return _binance_signed_get("https://api.binance.com/sapi/v1/account/apiRestrictions", api_key, secret)


def _binance_futures_account(api_key, secret):
    """GET /fapi/v2/account → the USDⓈ-M futures account (its `canTrade`). The second question
    _binance_bind_check asks a key /sapi refuses: a lead trading portfolio's key "can only be utilized
    for Futures trading" (Binance's copy-trading key FAQ), so its permissions are read here instead.
    Same errors, codes and cooldown as _binance_restrictions."""
    if time.monotonic() < _binance_rl_until:
        raise _BinanceCheckFailed("RATE_LIMITED", "backing off from Binance's rate limit")
    return _binance_signed_get("https://fapi.binance.com/fapi/v2/account", api_key, secret)


def _binance_signed_get(url, api_key, secret):
    import hashlib
    import hmac
    global _binance_rl_until
    q = f"timestamp={int(time.time() * 1000)}&recvWindow=10000"
    sig = hmac.new(secret.encode(), q.encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(f"{url}?{q}&signature={sig}", headers={"X-MBX-APIKEY": api_key})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # 429/418 = rate limited / IP banned: the caller must back off, not
        # retry — a 429 retried turns into a 418 that also blocks the user's
        # order flow from this machine (binance_check.js:32)
        if e.code in (429, 418):
            _binance_rl_until = time.monotonic() + _BINANCE_RL_BACKOFF_S[e.code]
            raise _BinanceCheckFailed("RATE_LIMITED", f"HTTPError {e.code}")
        try:
            code = int((json.loads(e.read().decode("utf-8")) or {}).get("code"))
        except Exception:  # noqa: BLE001 — an HTML error page has no code
            code = None
        raise _BinanceCheckFailed(
            {-2015: "IP_OR_KEY", -2014: "BAD_KEY_FORMAT",
             -1022: "BAD_SECRET", -1021: "CLOCK"}.get(code, "UNKNOWN"),
            f"HTTPError {e.code}" + (f" binance {code}" if code is not None else ""))
    except OSError as e:
        # URLError's parent: a read timeout after connect raises socket.timeout
        # (an OSError) rather than URLError, and "check your connection" is a
        # better thing to tell the user than "unknown"
        raise _BinanceCheckFailed("NETWORK", f"{type(e).__name__}")


def _binance_bind_check(env):
    """The ONE gate a Binance key passes before it reaches .env: the exchange
    itself must say the key can trade (withdrawal permission is no longer
    refused — Wei 2026-10-15 reversed the 09-25 refusal). Runs in
    every deployment mode —
    desktop, cloud, and therefore the web 連接交易所 flow too, since that lands
    on _cmd_credentials like everything else (Wei 2026-09-22). The check has to
    happen HERE rather than on the connecting device because a cloud machine's
    key is whitelisted to the MACHINE's IP: the same request from the user's
    computer comes back -2015 and could never decide anything.

    Returns the verdict dict on a pass (see _cmd_credentials for the shape);
    raises ValueError on a refusal, with the message starting `<CODE>: ` —
    TRADING_DISABLED, INCOMPLETE_PAIR, or a
    _BinanceCheckFailed code. Fail-closed all the way: no answer, or an answer
    that is not the permission object, is a refusal, never a silent write.
    There is deliberately no parameter that skips any of this (binance_check.js
    audit S3: a flag the caller can pass IS the off switch for the check).
    Messages never carry a key value."""
    got = {k.upper(): v for k, v in env.items()}
    key, secret = got.get("BINANCE_API_KEY"), got.get("BINANCE_SECRET_KEY")
    if not key or not secret:
        # half a pair cannot be verified, and the sibling already in .env is
        # not a stand-in: it is exactly what a two-step write would slip past
        raise ValueError("INCOMPLETE_PAIR: 綁定 Binance 要 API key 與 secret 一起給,沒有儲存 "
                         "(a Binance bind needs the API key and the secret together "
                         "— not saved)")
    try:
        r = _binance_restrictions(key, secret)
    except _BinanceCheckFailed as e:
        if e.code in _BINANCE_FUTURES_ONLY_CODES:
            return _binance_futures_only_check(key, secret, e)
        raise ValueError(f"{e.code}: could not verify the key's permissions with "
                         f"Binance ({e}) — not saved")
    except Exception as e:  # urllib raises half a dozen types; none may pass
        raise ValueError(f"UNKNOWN: could not verify the key's permissions with "
                         f"Binance ({type(e).__name__}) — not saved")
    if not isinstance(r, dict) or any(
            not isinstance(r.get(f), bool) for f in _BINANCE_PERMISSION_FIELDS):
        raise ValueError("UNKNOWN: Binance's permission answer could not be read "
                         "— not saved")
    # spot OR futures: lib/order_binance places both (MARKET="spot" strategies),
    # and reading the account needs neither — same rule as the app's screen
    if not (r["enableSpotAndMarginTrading"] or r["enableFutures"]):
        raise ValueError("TRADING_DISABLED: 這把金鑰沒有開交易權限(現貨與合約都沒開),沒有儲存 "
                         "(neither spot nor futures trading is enabled on this key — not saved)")
    # no whitelist = advise, don't block (Wei): the caller reports it, the bind
    # goes through — same verdict split as binance_check.js:63
    return {"checked": True, "code": "OK" if r["ipRestrict"] else "NO_IP_RESTRICT",
            "ipRestrict": r["ipRestrict"], "spot": r["enableSpotAndMarginTrading"],
            "futures": r["enableFutures"]}


# /sapi refusing the key (-2015: a lead trading portfolio's key is futures-only): the futures account
# is asked instead. Anything else — a 5xx, an HTML page, network, clock, rate limit, bad secret — is
# about the request, not the key, and stays the refusal it was.
_BINANCE_FUTURES_ONLY_CODES = ("IP_OR_KEY",)


def _binance_futures_only_check(key, secret, sapi_error):
    """A key /sapi refuses passes only when the futures account itself reads and says it can trade —
    the same fail-closed bar: no answer, or no boolean `canTrade`, is the /sapi refusal as it was."""
    try:
        acct = _binance_futures_account(key, secret)
    except Exception:  # noqa: BLE001 — /fapi not answering either: the key fails as /sapi said
        raise ValueError(f"{sapi_error.code}: could not verify the key's permissions with "
                         f"Binance ({sapi_error}) — not saved")
    if not isinstance(acct, dict) or not isinstance(acct.get("canTrade"), bool):
        raise ValueError("UNKNOWN: Binance's futures account answer could not be read — not saved")
    if not acct["canTrade"]:
        raise ValueError("TRADING_DISABLED: 這把金鑰沒有開交易權限(現貨與合約都沒開),沒有儲存 "
                         "(neither spot nor futures trading is enabled on this key — not saved)")
    # its whitelist cannot be read from here: neither OK nor NO_IP_RESTRICT is known to be true
    return {"checked": True, "code": "FUTURES_ONLY", "ipRestrict": None, "spot": False, "futures": True}


# The desktop's check for each venue it may bind besides Binance (which has its
# own, every mode: _binance_bind_check): the fields the payload itself must
# carry. The check is one signed read — lib/account_<id>.get_equity — with
# those fields; the sibling already in .env is no stand-in, same rule as Binance.
_LOCAL_KEY_CHECKS = {
    "OKX": ("OKX_API_KEY", "OKX_SECRET_KEY", "OKX_PASSPHRASE"),
    "BINGX": ("BINGX_API_KEY", "BINGX_SECRET_KEY"),
    "GATEIO": ("GATEIO_API_KEY", "GATEIO_SECRET_KEY"),
    "BYBIT": ("BYBIT_API_KEY", "BYBIT_SECRET_KEY"),
    "STOCKCOIN": ("STOCKCOIN_API_KEY", "STOCKCOIN_SECRET_KEY"),
    # reachable only once local_daemon opens BITGET (venue_traits verified_modes non-empty)
    "BITGET": ("BITGET_API_KEY", "BITGET_SECRET_KEY", "BITGET_PASSPHRASE"),
    # reachable only once local_daemon opens BITUNIX (venue_traits verified_modes non-empty)
    "BITUNIX": ("BITUNIX_API_KEY", "BITUNIX_SECRET_KEY"),
    # reachable only once local_daemon opens COINW (venue_traits verified_modes non-empty)
    "COINW": ("COINW_API_KEY", "COINW_SECRET_KEY"),
    # reachable only once local_daemon opens KUCOIN (venue_traits verified_modes non-empty)
    "KUCOIN": ("KUCOIN_API_KEY", "KUCOIN_SECRET_KEY", "KUCOIN_PASSPHRASE"),
}


def _scrub(e, secrets):
    """An exception's text with the payload's key values and URLs blanked, for
    a refusal message that reaches the user's screen."""
    return _scrub_text(f"{type(e).__name__}: {e}", secrets)


def _scrub_text(msg, secrets):
    for v in secrets:
        if len(v) >= 4:
            msg = msg.replace(v, "•••")
    return re.sub(r"https?://\S+", "<url>", msg)[:200]


def _env_flags():
    """.env's non-credential lines (BYBIT_DEMO, GATEIO_DEMO … pick the host)."""
    try:
        with open(os.path.join(WORKSPACE, ".env")) as f:
            lines = f.read().splitlines()
    except OSError:
        return {}
    out = {}
    for line in lines:
        k, sep, v = line.partition("=")
        k = k.strip()
        if sep and k and not k.startswith("#") and not _cred_match(k):
            out[k.upper()] = v.strip()
    return out


def _key_known(venue_id, account):
    """This write replaces the key of an account already connected here. account = its id, "new", or None: the machine's
    own bind, known when .env has a pair of that exchange. A file that does not read is not a yes."""
    if account is not None:
        return account != "new"
    try:
        with open(os.path.join(WORKSPACE, ".env")) as f:
            return venue_id in _venue_cred_ids(f.read().splitlines())
    except OSError:
        return False


def _local_real_key_gate(venue_id, env, account=None):
    """Desktop only: a real venue's keys reach .env only after that venue
    accepted them — the check runs before anything is read for the write or
    mutated, so a refusal leaves the machine as it was. A venue with no entry
    in _LOCAL_KEY_CHECKS (or no lib/account_<id> on this workspace) is never
    written on the user's own computer, however LOCAL_OPEN_VENUES is widened.
    Binance is not routed here — _binance_bind_check gates it in every mode.

    A lib with a check_bind (CoinW: the position layout, the margin mode; KuCoin: the kind of key, the account type) is
    asked that too, unless the key of an account already connected is replaced (_key_known): Blave needs the new one to
    close what it holds there.

    Raises ValueError `<CODE>: <text>`: INCOMPLETE_PAIR, REJECTED (the venue's
    own error, key values and URLs scrubbed), CLOCK (this computer's clock is off
    the venue's: a lib that names that code as BAD_TIMESTAMP), UNKNOWN (an answer that is not an
    equity), LIB_BROKEN (lib/account_<id> exists but would not load — this
    computer's problem, not the venue's). Fail-closed: no answer is a refusal."""
    venue = venue_id.lower()
    need = _LOCAL_KEY_CHECKS.get(venue_id)
    if need is None:
        raise ValueError(f"no permission check exists for {venue} — not saved")
    got = {k.upper(): v for k, v in env.items()}
    if not all(got.get(k) for k in need):
        raise ValueError(f"INCOMPLETE_PAIR: {venue} needs {' + '.join(need)} together — not saved")
    mod_name = f"lib.account_{venue_traits.venue_of(venue)}"
    try:
        mod = __import__(f"lib.account_{venue_traits.venue_of(venue)}", fromlist=["get_equity"])
    except ModuleNotFoundError as e:
        if e.name not in ("lib", mod_name):
            raise ValueError(f"LIB_BROKEN: lib/account_{venue_traits.venue_of(venue)}.py could not load "
                             f"({_scrub(e, got.values())}) — not saved") from None
        mod = None
    except Exception as e:  # the lib is there but will not load: updating cannot fix that
        raise ValueError(f"LIB_BROKEN: lib/account_{venue_traits.venue_of(venue)}.py could not load "
                         f"({_scrub(e, got.values())}) — not saved") from None
    getter = getattr(mod, "get_equity", None)
    if getter is None:
        raise ValueError(f"no permission check exists for {venue} on this workspace "
                         "(run 更新 blave agent first) — not saved")
    full = {**_env_flags(), **got}
    try:
        r = getter(full)
        if hasattr(mod, "check_bind") and not _key_known(venue_id, account):
            mod.check_bind(full)
    except Exception as e:  # requests / venue errors: any of them is a refusal
        clock = getattr(mod, "BAD_TIMESTAMP", None)
        if clock is not None and str(getattr(e, "code", None)) == str(clock):
            raise ValueError(f"CLOCK: this computer's clock is too far off {venue}'s — not saved") from None
        raise ValueError(f"REJECTED: {venue} did not accept this key ({_scrub(e, got.values())}) "
                         "— not saved") from None
    if not isinstance(r, dict) or isinstance(r.get("equity"), bool) \
            or not isinstance(r.get("equity"), (int, float)):
        raise ValueError(f"UNKNOWN: {venue}'s account answer could not be read — not saved")


# The same read on a cloud machine, in a child under the workspace interpreter: this process runs in the bridge's
# venv, which has no `requests` (_read_bind_account_ids). The keys come on stdin. What a failure is comes from the
# lib's own code table, never from the key_permission tag: an account setting the lib does not support carries that
# tag too, on a key that is fine.
_CHILD_READ_TIMEOUT_S = 10   # the page waits 18 s for the ack
_CLOUD_KEY_CHECK_PY = (
    "import importlib, json, sys\n"
    "req = json.loads(sys.stdin.readline())\n"
    "def told(kind, e):\n"
    "    return {'kind': kind, 'type': type(e).__name__, 'text': str(e)}\n"
    "def look():\n"
    "    try:\n"
    "        mod = importlib.import_module('lib.account_' + req['venue'])\n"
    "    except Exception as e:\n"
    "        return told('broken', e)\n"
    "    if not hasattr(mod, 'get_equity'):\n"
    "        return {'kind': 'no_check'}\n"
    "    try:\n"
    "        eq = mod.get_equity(req['env'])\n"
    "        if req['first'] and hasattr(mod, 'check_bind'):\n"
    "            mod.check_bind(req['env'])\n"
    "    except Exception as e:\n"
    "        if str(getattr(e, 'code', None)) in {str(c) for c in getattr(mod, '_CREDENTIAL', ())}:\n"
    "            return told('key', e)\n"
    "        try:\n"
    "            busy = mod.classify(e) == 'transient'\n"
    "        except Exception:\n"
    "            busy = False\n"
    "        return told('network' if busy else 'rejected', e)\n"
    "    v = eq.get('equity') if isinstance(eq, dict) else None\n"
    "    return {'kind': 'ok' if isinstance(v, (int, float)) and not isinstance(v, bool) else 'unknown'}\n"
    "out = look()\n"
)


def _cloud_key_check(venue_id, env, account=None):
    """Cloud machine: a key its exchange refuses never reaches .env — asked before anything is read for the write or
    changed, so a refusal leaves the machine as it was (the exchange bound now included). Raises ValueError
    `<CODE>: <text>`: IP_OR_KEY (the exchange refused the key), NETWORK (no answer in time, or it is busy: try
    again), REJECTED (the lib's own sentence: an account setting to change), UNKNOWN, INCOMPLETE_PAIR, LIB_BROKEN.
    Passed as before: an exchange not in _LOCAL_KEY_CHECKS, a payload with only half a pair, a workspace whose lib
    has no such read yet (the runtime ships first). The lib's check_bind is asked as in _local_real_key_gate."""
    need = _LOCAL_KEY_CHECKS.get(venue_id)
    got = {k.upper(): v for k, v in env.items()}
    if need is None or not all(got.get(k) for k in need[:2]):
        return
    venue = venue_id.lower()
    if not all(got.get(k) for k in need):
        raise ValueError(f"INCOMPLETE_PAIR: {venue} needs {' + '.join(need)} together — not saved")
    if not all(os.path.isfile(os.path.join(WORKSPACE, "lib", f)) for f in (f"account_{venue}.py", "secret_imports.py")):
        return
    try:
        r = _account_child(_CLOUD_KEY_CHECK_PY + _CHILD_SAYS,
                           {"venue": venue, "env": {**_env_flags(), **got}, "first": not _key_known(venue_id, account)},
                           timeout=_CHILD_READ_TIMEOUT_S)
        kind = r["kind"]
    except subprocess.TimeoutExpired:
        raise ValueError(f"NETWORK: {venue} did not answer in {_CHILD_READ_TIMEOUT_S} s — not saved") from None
    except Exception as e:   # the child itself: this machine's, not the exchange's
        raise ValueError(f"LIB_BROKEN: the check of this {venue} key did not finish "
                         f"({_scrub(e, got.values())}) — not saved") from None
    if kind in ("ok", "no_check"):
        return
    text = str(r.get("text") or "")
    why = _scrub_text(f"{r.get('type')}: {text}", got.values())
    if kind == "key" and f"[{venue}_" not in text:   # a kind of key the lib names itself keeps its own tag: REJECTED
        raise ValueError(f"IP_OR_KEY: {venue} refused this key ({why}) — not saved")
    if kind == "network":
        raise ValueError(f"NETWORK: {venue} could not be asked ({why}) — not saved")
    if kind == "broken":
        raise ValueError(f"LIB_BROKEN: lib/account_{venue_traits.venue_of(venue)}.py could not load ({why}) — not saved")
    if kind == "unknown":
        raise ValueError(f"UNKNOWN: {venue}'s account answer could not be read — not saved")
    raise ValueError(f"REJECTED: {_scrub_text(text, got.values())}")


# Desktop data-access flags for every child (BLAVE_DATA_ACCESS / BLAVE_DATA_ACCESS_WHY —
# the same two the shell gives a chat turn, so lib.data's key-free fallbacks take the same
# branch under a live tick as under the backtest that approved the strategy). Read from
# state/data_access.json at every spawn, not from our own environment: this process lives
# for the whole app session while the account signs in / out / buys data, and a crash
# restart reuses the environment we were first started with. The shell writes the file
# before it starts us and on every account_status (shell/main.js syncDataAccess). Absent,
# unreadable or off-shape → no flag, which is what a child got before.
_DATA_ACCESS_FILE = os.path.join("state", "data_access.json")
_DATA_ACCESS_VALUES = {"BLAVE_DATA_ACCESS": ("0", "1"),
                       "BLAVE_DATA_ACCESS_WHY": ("signed_out", "no_card", "no_balance", "no_plan", "plan_failed", "unknown", "relogin")}


def _data_access_flags():
    try:
        doc = atomic_file.load_json(os.path.join(WORKSPACE, _DATA_ACCESS_FILE), encoding="utf-8")
    except (OSError, ValueError):
        return {}
    if not isinstance(doc, dict):
        return {}
    return {k: v for k, v in doc.items() if k in _DATA_ACCESS_VALUES and v in _DATA_ACCESS_VALUES[k]}


def _local_child_env(**extra):
    """Env for every workspace subprocess in local mode. Allowlist like the
    Linux one, plus the path variables that have no /opt/blave-agent default to
    fall back on here, BLAVE_AGENT_LOCAL=1 (a child of the desktop daemon IS on
    the user's own computer — lib.data's key-free TAIFEX / TWSE paths
    open on that flag, and a live tick must see the same data its backtest did)
    and the data-access flags (_data_access_flags). Any other BLAVE_* stays out
    of strategy code.

    Windows: the allowlist starves python (no SystemRoot → it will not even
    start; USERPROFILE / APPDATA / TEMP / PATHEXT / COMSPEC likewise), so there
    it is a denylist — pass the environment through and strip the secrets,
    the same shape _launch_flatten uses. Env names are case-insensitive on
    Windows, hence the upper()."""
    if os.name == "nt":
        env = {k: v for k, v in os.environ.items()
               if k in _LOCAL_ENV_PASS or not k.upper().startswith(_LOCAL_ENV_DROP)}
    else:
        env = {k: v for k, v in os.environ.items() if k in _LOCAL_ENV_PASS}
    env["BLAVE_AGENT_WORKSPACE"] = WORKSPACE
    env["BLAVE_AGENT_LOCAL"] = "1"
    env.update(_data_access_flags())
    env.update(extra)
    return env


def _child_kw(**kw):
    """Keyword arguments every subprocess this process starts must carry, on
    top of the call's own. stdin is /dev/null unless the caller chose one: a
    child inherits our stdin otherwise, and in the desktop app that is the
    overlapped pipe Electron hands local_daemon for `--secret-stdin`, with the
    parent watch on it. A python that inherits it
    hangs at interpreter start on Windows (0.1.3 Lightsail, 2026-09-25: every
    wait_for_bar tick stuck at 3–8 MB, 36 orphaned interpreters an hour, and
    the 30-minute kill() only reached the venv launcher) — and no child has
    any business holding the secret channel anyway. Windows children also get
    CREATE_NO_WINDOW: a console child of a GUI app would flash a console per
    tick. Same shape on the cloud boxes; there it is merely hygiene."""
    if "input" not in kw:  # run() refuses stdin= next to input=
        kw.setdefault("stdin", subprocess.DEVNULL)
    if os.name == "nt":
        kw["creationflags"] = kw.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
    return kw


def _drop_namespace_lib():
    """A `lib` imported before the workspace was on sys.path is whatever came
    first there — on Windows pywin32's site-packages/win32/lib, a directory with
    no __init__.py, so a namespace package. That binding never re-points to the
    workspace's real package once it is on sys.path (importlib leaves a
    namespace path alone when a regular package turns up), and every
    `from lib…` below is ModuleNotFoundError for the rest of the process
    (0.1.18 Windows: halt / resume / close_all dead). The workspace's lib always
    has an __init__.py, so a namespace `lib` is never the right one: drop it and
    the import below resolves again: a regular package beats a namespace
    portion wherever it sits on sys.path, so the workspace can stay last."""
    m = sys.modules.get("lib")
    if m is None or getattr(m, "__file__", None):
        return
    _log("lib is bound to a namespace package (imported before the workspace was on sys.path) — dropped")
    for name in [n for n in sys.modules if n == "lib" or n.startswith("lib.")]:
        del sys.modules[name]


def _in_workspace(fn, *a, **kw):
    """lib/guard.py resolves state/HALT relative to the cwd, and this thread has
    no business changing the process-wide cwd out from under the bridge — so
    `lib` is made importable and the call is made with cwd swapped only for the
    duration, then restored.

    The daemon and the web bridge (which hold the user's keys and broker
    passwords) installed secret_imports' finder at startup: `lib` comes only
    through it and the workspace stays off sys.path (audit 2026-11-19 M1;
    local_daemon._workspace_lib, web_bridge.main). Anywhere else (lib/venue.py
    in an agent's own python) the workspace goes on sys.path as before."""
    cwd = os.getcwd()
    try:
        os.chdir(WORKSPACE)
        if not any(type(f).__name__ == "WorkspaceLibFinder" for f in sys.meta_path):
            if WORKSPACE not in sys.path:
                sys.path.append(WORKSPACE)
            _drop_namespace_lib()
        return fn(*a, **kw)
    finally:
        try:
            os.chdir(cwd)
        except OSError:
            pass


# ── several exchange accounts on one machine (spec multi-account-per-host v3 §3.6, §5.4–§5.6) ──────────
# Declared: this runtime takes the account commands below. web_bridge then writes state/runtime_caps.json
# (Linux cloud only, portfolio_reporter.write_runtime_caps), manager/start_reconciler.sh starts one
# reconciler per account, and account_reader reads every account (its ACCOUNTS_READ is this, as a bool).
ACCOUNTS_CAPS = 1
MAX_ACCOUNTS = 5   # = api openclaw/accounts.MAX_ACCOUNTS: the fuse until spec §4.5 is measured
# touched after an account is added: manager/start_reconciler.sh plans at once and removes it (_request_replan)
ACCOUNTS_REPLAN_PATH = os.path.join(WORKSPACE_STATE, "accounts_replan")
# the pause an account has from being added until its first start: 永豐 (Wei 12-29) and 富邦 added beside others
# (pause_added), and any account added before 1.1.200 (Wei 12-21: no other is paused). Not the user's: the
# whole-machine start lifts it, as an automatic pause
ACCOUNT_ADDED = "account_added"
# An account's pause the whole-machine start leaves on (Wei 12-13, M5): the user's own. Every other source
# is an automatic pause, and goes with the machine's HALT.
_ACCOUNT_PAUSE_KEPT = frozenset(("web",))
_ACCOUNT_ARG_RE = re.compile(r"[a-z0-9]{2,20}(?:__a[0-9]{1,3})?")
_SCOPED_ARG_RE = re.compile(r"([a-z0-9]{2,20})__a[0-9]{1,3}")
# the crypto exchanges an account can be added on (spec §1; Hyperliquid too, Wei 12-13 second ruling). A TW
# broker and paper take one each where the workspace lib rules it (lib/accounts.add_refusal, coexist spec);
# an agent-built exchange never does (_new_account_refusal)
_ACCOUNT_VENUES = frozenset(("binance", "bingx", "okx", "gateio", "bybit", "stockcoin", "bitget", "bitunix", "coinw", "kucoin",
                             "hyperliquid"))
UPDATE_APP_REFUSAL = ("UPDATE_APP: 這台主機有好幾個交易所帳戶,這個版本的畫面存不了;請更新 app,或改用網頁的自動下單頁 "
                      "(this machine has several exchange accounts — update the app or use the web page)")


def _accounts_lib():
    """The workspace's lib/accounts, or None (a lib from before accounts: every machine is one account)."""
    def imp():
        from lib import accounts
        return accounts
    try:
        return _in_workspace(imp)
    except ImportError:
        return None


def _multi_account():
    """lib/accounts.multi_account's rule, read as files only (no workspace code runs on the save path):
    an added account's key pair in .env, two accounts listed in manager/accounts.json, or `allocations`
    saved (the valid UI mirror's, else the config's)."""
    rows = _account_rows()
    if any(_SCOPED_ARG_RE.fullmatch(a) and r.get("bound") for a, r in rows.items()) \
            or sum(1 for r in rows.values() if r.get("listed")) >= 2:
        return True
    try:
        ui = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "amounts.ui.json"))
    except (OSError, ValueError):
        ui = None
    if isinstance(ui, dict) and _mirror_valid(ui):   # = lib/accounts._config_allocations
        return isinstance(ui.get("allocations"), dict) and bool(ui["allocations"])
    try:
        cfg = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "portfolio_config.json"))
    except (OSError, ValueError):
        return False
    return isinstance(cfg, dict) and bool(cfg.get("allocations"))


def _known_account_venues():
    """= lib/accounts._known_venues: venue_traits' rows, every lib/account_<id>.py / order_<id>.py here, HL."""
    known = set(venue_traits.TRAITS) | {HL, "paper"}
    try:
        for f in os.listdir(os.path.join(WORKSPACE, "lib")):
            m = re.match(r"^(?:account|order)_([a-z0-9]+)\.py$", f)
            if m and m.group(1) != "TEMPLATE":
                known.add(m.group(1))
    except OSError:
        pass
    return known


def _mirror_valid(raw):
    """= lib/accounts.mirror_valid: the UI mirror lib.portfolio takes (numeric amounts, well-formed keys)."""
    try:
        if not isinstance(raw.get("amounts"), dict) or not isinstance(raw.get("exchanges"), dict):
            return False
        [float(v) for v in raw["amounts"].values()]
        if "contracts" in raw and not isinstance(raw.get("contracts"), dict):
            return False
        if "allocations" in raw:
            rows = raw.get("allocations")
            if not isinstance(rows, dict) or not all(isinstance(r, dict) for r in rows.values()):
                return False
            [float(v) for r in rows.values() for v in r.values()]
        return True
    except (AttributeError, TypeError, ValueError):
        return False


def _unrunnable(ids):
    """The ids no reconciler is started for (lib/accounts.unrunnable: a hand-edited second account of a
    one-per-machine venue, a broker this OS cannot run, a second bare id); none with an older lib."""
    acc = _accounts_lib()
    if acc is None or not hasattr(acc, "unrunnable"):
        return set()
    try:
        return set(_in_workspace(acc.unrunnable, sorted(ids)))
    except Exception as e:
        _log(f"unrunnable accounts not read ({type(e).__name__})")
        return set()


def _account_rows(strict=False):
    """{id: {venue, name, kind, bound, listed}}: manager/accounts.json's rows plus every key pair in .env
    (lib/accounts.accounts as files: an added account's id is <venue>__a<n> of an exchange it may be on).
    strict: an accounts.json that is there but does not read raises (= lib/accounts.check_listed)
    instead of reading as no list."""
    try:
        doc = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "accounts.json"))
        if strict and not (isinstance(doc, dict) and isinstance(doc.get("accounts", {}), dict)):
            raise ValueError("not an object")
    except (OSError, ValueError) as e:
        if strict and not isinstance(e, FileNotFoundError):
            raise RuntimeError(f"ACCOUNTS_UNREADABLE: could not read manager/accounts.json ({type(e).__name__}) — "
                               f"nothing changed; try again") from None
        doc = None
    listed = doc.get("accounts") if isinstance(doc, dict) and isinstance(doc.get("accounts"), dict) else {}
    try:
        with open(os.path.join(WORKSPACE, ".env")) as f:
            bound = {i.lower() for i in _venue_cred_ids(f.read().splitlines())}
    except FileNotFoundError:
        bound = set()   # a fresh machine: nothing bound
    except OSError as e:
        # fail-closed: read as "no account", an old-shape bind would evict every account here
        raise RuntimeError(f".env unreadable ({type(e).__name__}) — nothing changed; try again") from None
    known = _known_account_venues()
    # a dormant venue's bare keys (永豐's odd-lot era, no futures bind here) are nobody's account:
    # nothing reads, routes or flattens them (lib/accounts.asleep)
    bound = {a for a in bound if _ACCOUNT_ARG_RE.fullmatch(a) and venue_traits.venue_of(a) in known}

    def owner(a):
        """A TW broker's fixed-name keys belong to the account listed for it (lib/accounts.owner_of):
        the newest one, else the bare id."""
        if _SCOPED_ARG_RE.fullmatch(a) or not _fixed_names(a):
            return a
        ids = [x for x in listed if venue_traits.venue_of(x) == a and _ACCOUNT_ARG_RE.fullmatch(str(x))]
        return max(ids, key=lambda x: int(x.rsplit("__a", 1)[1]) if "__a" in x else 1) if ids else a
    bound = {owner(a) for a in bound if _SCOPED_ARG_RE.fullmatch(a) is None or not _fixed_names(a)}
    # still bare after that (no account listed for it) and dormant: not an account (lib/accounts.asleep)
    asleep = venue_traits.dormant(WORKSPACE) - _setting_up(listed)
    bound = {a for a in bound if _SCOPED_ARG_RE.fullmatch(a) or a not in asleep}
    out = {}
    for a in sorted(set(listed) | bound):
        if not _ACCOUNT_ARG_RE.fullmatch(str(a)):
            continue
        r = listed.get(a) if isinstance(listed.get(a), dict) else {}
        out[a] = {"venue": venue_traits.venue_of(a), "name": str(r.get("name") or ""),
                  "kind": r.get("kind") if r.get("kind") in ("normal", "lead") else "normal",
                  "bound": a in bound, "listed": a in listed}
    return out


def _setting_up(listed):
    """The TW brokers among `listed` whose keys the desktop's connect flow wrote: accounts before their first login
    too, once another account is beside them (= portfolio_reporter.account_ids)."""
    return {v for v, svc in _ADD_PAUSED.items() if _local_mode() and v in listed and svc.bound(WORKSPACE) is True}


def _half_connected(rows, venue):
    """The desktop's only account, a TW broker whose connect flow has not finished once, when one on `venue` is
    added beside it; else None."""
    others = {a for a, r in rows.items() if r.get("bound")}
    for v, svc in _ADD_PAUSED.items() if _local_mode() else ():
        if v == venue or not others <= {v} or svc.bound(WORKSPACE) is not True:
            continue
        st = _read_state_json(f"{v}_connect.json")
        if st is None or (not st and os.path.exists(os.path.join(WORKSPACE, svc.WANTED))):
            # unreadable, or gone while its worker is wanted: a guess could pause one that has traded for long
            raise RuntimeError(f"{v}_connect.json {'unreadable' if st is None else 'missing'} — nothing changed; try again")
        worker = st.get("worker") if isinstance(st.get("worker"), dict) else {}
        if not (st.get("finished") or worker.get("ok_at") or worker.get("status") == "ok"):
            return v
    return None


def _rows_to_write():
    """_account_rows() for what writes the list (an add, a rename): one that does not read is refused, never written
    anew. Said as _half_connected says its own: the code is the start's, and its sentence too."""
    try:
        return _account_rows(strict=True)
    except RuntimeError as e:
        raise RuntimeError(str(e).replace("ACCOUNTS_UNREADABLE: ", "", 1)) from None


def _rows_to_join(venue):
    """(_account_rows(), the half-connected broker already here or None): an account added on `venue` goes beside
    that broker, never in its place."""
    rows = _rows_to_write()
    half = _half_connected(rows, venue)
    if half:
        rows[half] = {"venue": half, "name": "", "kind": "normal", "listed": False, **rows.get(half, {}), "bound": True}
    return rows, half


def _hold_half_connected(half, then=None):
    """_write_account_env's `before` for an account added beside `half`: from here on it waits for its own 啟動下單, as
    an added broker does. Its last step begun already = paused now."""
    svc = _ADD_PAUSED[half]
    svc.mark_added(WORKSPACE, half)
    if os.path.exists(os.path.join(WORKSPACE, svc.WANTED)):
        pause_added(svc)
    if then is not None:
        then()


def _multi_account_or_none():
    """_multi_account, or None when .env cannot be read (a stop then stops the whole machine)."""
    try:
        return _multi_account()
    except RuntimeError:
        return None


def _account_arg(value):
    if not isinstance(value, str) or not _ACCOUNT_ARG_RE.fullmatch(value):
        raise ValueError("bad account")
    return value


def _known_account(acct, bound=True):
    """The account's row; ValueError NO_ACCOUNT when this machine has no such account (bound=True: with
    its keys in .env)."""
    row = _account_rows().get(acct)
    if row is None or (bound and not row.get("bound")):
        raise ValueError(f"NO_ACCOUNT: {acct} is not an account on this machine")
    return row


def _accounts_list_arg(args):
    """`accounts` of resume / resume_wait: None (the whole machine) or the validated ids."""
    ids = args.get("accounts")
    if ids is None:
        return None
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 32 or len(set(ids)) != len(ids)
            or not all(isinstance(a, str) and _ACCOUNT_ARG_RE.fullmatch(a) for a in ids)):
        raise ValueError("bad accounts")
    return ids


def _alone_arg(args):
    """`alone`: start this one account even while the whole machine is stopped, every other one stays paused. Asked first:
    one that does not fit must not fall through to a whole-machine start."""
    if "alone" not in args:
        return False
    if args["alone"] is not True or args.get("strategies") is not None or len(_accounts_list_arg(args) or ()) != 1:
        raise ValueError("bad alone")
    return True


def _only_account(acct):
    """On a machine with one account, a command naming one acts as the machine's only for its id."""
    bound = [a for a, r in _account_rows().items() if r.get("bound")]
    if bound != [acct]:
        raise ValueError(f"NO_ACCOUNT: {acct} is not an account on this machine")


def _account_halt_path(acct):
    """state/accounts/<id>/HALT — the legacy account's too (lib/guard.account_halt_path); never p()."""
    return os.path.join(WORKSPACE_STATE, "accounts", acct, "HALT")


def _account_halt_info(acct):
    """None = not paused; {} = paused, content unreadable (it counts, as lib/guard reads it)."""
    path = _account_halt_path(acct)
    if not os.path.exists(path):
        return None
    try:
        info = atomic_file.load_json(path)
    except (OSError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def _guard_audit(event, **kw):
    try:
        _in_workspace(_hang_audit, event, **kw)
    except Exception as e:
        _log(f"audit {event} not written ({type(e).__name__})")


def _user_pause_path(acct):
    """state/accounts/<id>/USER_PAUSE: the user paused this account (source account_added: not started since
    it was added, not the user's). Its own file, not a field of the HALT: the account's reconciler rewrites that
    HALT whole (lib/guard.trip_halt) on an automatic pause and would drop it — then a whole-machine start
    would lift the user's (M5)."""
    return os.path.join(WORKSPACE_STATE, "accounts", acct, "USER_PAUSE")


def _trip_account_halt(acct, reason, source, keep=False, **extra):
    """One account's pause (lib/guard's shape: ts, reason, source). The user's own (source web) and an added
    account's also write USER_PAUSE first. keep=True: a pause already on stays as written (False
    returned). Raises when a file cannot be written — nothing was paused then."""
    path = _account_halt_path(acct)
    if source in _ACCOUNT_PAUSE_KEPT or source == ACCOUNT_ADDED:
        _write_atomic(_user_pause_path(acct), json.dumps({"source": source, "at": int(_clock())}))
    if keep and os.path.exists(path):
        return False
    from datetime import datetime, timezone
    _write_atomic(path, json.dumps({**extra, "ts": datetime.now(timezone.utc).isoformat(),
                                    "reason": reason, "source": source}))
    _guard_audit("halt_tripped", reason=reason, source=source, account=acct)
    return True


def _clear_account_halt(acct, source):
    try:
        os.remove(_user_pause_path(acct))
    except FileNotFoundError:
        pass
    try:
        os.remove(_account_halt_path(acct))
    except FileNotFoundError:
        return False
    _guard_audit("halt_cleared", source=source, account=acct)
    return True


def _account_book_hold(acct):
    """The account's own unanswered book question (its state/…/venue_account.json `book_hold`)."""
    path = os.path.join(WORKSPACE, hang_watch.p("state/venue_account.json", acct))
    try:
        hold = (atomic_file.load_json(path) or {}).get("book_hold")
    except (OSError, ValueError, AttributeError):
        return None
    return hold if isinstance(hold, dict) and hold.get("ask") and hold.get("venue") else None


def _account_halt_dirs():
    try:
        return sorted(a for a in os.listdir(os.path.join(WORKSPACE_STATE, "accounts"))
                      if _ACCOUNT_ARG_RE.fullmatch(a))
    except OSError:
        return []


def _whole_start_pauses():
    """The whole-machine start (Wei 12-13, M5): every account's automatic pause goes with state/HALT.
    Kept: the user's own pause of an account (_ACCOUNT_PAUSE_KEPT, USER_PAUSE), one whose content cannot be
    read (whose it is cannot be told), one asking its book question, and a Hyperliquid account whose API wallet is
    known not to sign (_hl_wallet_dead). An account_added pause goes. → (the ids it lifts, the ids kept only for
    their wallet), decided once per start: the reader may write an answer in between."""
    auto = {a: _hl_wallet_dead(a) for a in _account_halt_dirs() if _auto_paused(a)}
    return [a for a in auto if not auto[a]], [a for a in auto if auto[a]]


def _lift_pauses(ids, kept):
    """Lift them → the tail of the start's answer: ` accounts=` the ids lifted, ` kept=` the ones left for their wallet."""
    lifted = [a for a in ids if _clear_account_halt(a, "web")]
    return (f" accounts={','.join(lifted)}" if lifted else "") + (f" kept={','.join(kept)}" if kept else "")


def _pause_dead_wallets():
    """Several accounts: before a whole-machine start lifts state/HALT, a bound account with a wallet known not to sign
    and no pause of its own gets one (the stop was the machine's, or the wallet expired since it was last asked) — else
    that start would set it trading; _whole_start_pauses then keeps it. `told`: the machine's pause was this wallet's
    own for the same reason (account_reader's, on a machine that had one account), so its notice went out then and the
    platform sends no second one; any other goes out as the reader's would, the first word of it. First thing the start
    does: one that cannot be written refuses the start with the machine still stopped and nothing else changed."""
    if not _multi_account():
        return
    machine = _machine_halt()
    for acct, row in sorted(_account_rows().items()):
        kind = row.get("bound") and _account_halt_info(acct) is None and _hl_wallet_dead(acct)
        if not kind:
            continue
        told = machine.get("source") == "portfolio" and _hl_tag_of(acct, machine) == _HL_WALLET_DEAD[kind]
        try:
            _trip_account_halt(acct, f"Hyperliquid ({acct}): API 錢包不能用，新單與平倉都送不出去。到設定處理。 "
                                     f"{_HL_WALLET_DEAD[kind]}", "portfolio", keep=True, **({"told": True} if told else {}))
        except OSError as e:
            raise RuntimeError(f"PAUSE_NOT_WRITTEN: {acct} cannot be kept paused ({type(e).__name__}) — not resuming; "
                               f"press start again in a few seconds") from e


# runtime/account_reader._HL_REFUSED → the tag its pause ends with (lib/hl_sign *_TAG, pinned by the test: the listener
# imports none of the signing code)
_HL_WALLET_DEAD = {"gone": "[hl_agent_gone]", "main_key": "[hl_main_key]", "foreign": "[hl_agent_foreign]",
                   "plain": "[hl_key_plain]"}
_HL_ANSWER_MAX_AGE_S = 86400


def _machine_halt():
    """state/HALT's content; {} when there is none or it does not read."""
    try:
        info = atomic_file.load_json(os.path.join(WORKSPACE_STATE, "HALT"))
    except (OSError, ValueError):
        return {}
    return info if isinstance(info, dict) else {}


def _hl_tag_of(acct, halt):
    """The wallet tag of the machine's pause when it names this account (account_reader's words), else None."""
    reason = str(halt.get("reason"))
    return next((t for t in _HL_WALLET_DEAD.values() if t in reason), None) \
        if reason.startswith(f"Hyperliquid ({acct}):") else None


def _hl_halt_tag(acct):
    """The wallet tag of what stops this account: its own pause's, else the machine's when that one names it."""
    own = str((_account_halt_info(acct) or {}).get("reason"))
    return next((t for t in _HL_WALLET_DEAD.values() if t in own), None) or _hl_tag_of(acct, _machine_halt())


def _hl_wallet_dead(acct):
    """How this Hyperliquid account's API wallet is known not to sign (a key of _HL_WALLET_DEAD), else None: a start
    would only show it trading while no exit or stop can go out, until the reader asks again (up to 30 minutes; design
    ma-manage-design-review-2026-12-22 R7.6). The page's rule, on the same `api_wallet` of account.json — the start box lists no order for an account it
    says stays paused, so this must not start one: refused, or past its valid_until; with no answer (never asked, not
    reached, unreadable), only a pause that names the main wallet's own key (_hl_halt_tag). Just renewed, the old wallet's answer
    counts until the reader's next run, as on the page. An answer a day old is none: no reader has run since (it asks
    every 30 minutes), and an account that is good by now must not be held by it for good."""
    if venue_traits.venue_of(acct) != "hyperliquid":
        return None
    try:
        w = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "account.json"))["venues"][acct]["api_wallet"]
        check, until = w.get("agent_check"), w.get("valid_until")
        if not 0 <= _clock() - w["checked_at"] < _HL_ANSWER_MAX_AGE_S:
            check = until = None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        check = until = None
    if isinstance(check, str) and check in _HL_WALLET_DEAD:
        return check
    if type(until) is int and 0 < until <= _clock() * 1000:
        return "gone"
    return "main_key" if check != "ok" and _hl_halt_tag(acct) == _HL_WALLET_DEAD["main_key"] else None


def _auto_paused(acct):
    """The account's pause is an automatic one, which a whole-machine start lifts (_whole_start_pauses)."""
    info = _account_halt_info(acct)
    m = _read_unbind_marker()
    return (bool(info) and info.get("source") not in _ACCOUNT_PAUSE_KEPT and not _user_paused(acct)
            and not _account_book_hold(acct) and not (m and m.get("account") == acct))


def _user_paused(acct):
    """USER_PAUSE is on and is the user's: not the account_added one an account got when it was added
    (its HALT may since be the reconciler's: the source stays in USER_PAUSE). Unreadable = the user's."""
    path = _user_pause_path(acct)
    if not os.path.exists(path):
        return False
    try:
        doc = atomic_file.load_json(path)
    except (OSError, ValueError):
        return True
    return not (isinstance(doc, dict) and doc.get("source") == ACCOUNT_ADDED)


def _gate_path(acct):
    """An account's signal gate (state/signal_gate.json for the legacy account, as lib/accounts.p)."""
    return os.path.join(WORKSPACE, hang_watch.p("state/signal_gate.json", acct))


def _scoped_trading():
    """The added accounts bound here with no pause of their own: what a whole-machine start sets trading."""
    return sorted(a for a, r in _account_rows().items()
                  if r.get("bound") and _SCOPED_ARG_RE.fullmatch(a) and _account_halt_info(a) is None)


def _resume_accounts(ids, wait):
    """One account's 啟動下單 (its row): `resume {accounts}` / `resume_wait {accounts}` — only these accounts' pauses go,
    whatever their source. The machine's own stop is the whole-machine start's: refused while state/HALT
    or the restart record is on. An account asking its book question is held as the machine is."""
    if not _multi_account():
        raise ValueError("NOT_MULTI_ACCOUNT: this machine has one exchange account — use the machine's 啟動下單")
    if os.path.exists(os.path.join(WORKSPACE_STATE, "HALT")):
        raise RuntimeError("MACHINE_HALTED: the whole machine is paused — start it with 啟動下單 first")
    if os.path.exists(RESTART_STOP_PATH):
        raise RuntimeError("RESTART_STOPPED: the machine restarted — start it with 啟動下單 first")
    for acct in ids:
        _known_account(acct)
    off = _unrunnable([a for a, r in _account_rows().items() if r.get("bound")]) & set(ids)
    if off:   # no reconciler runs for them (a hand edit of .env): starting them would start nothing
        _log(f"resume: {','.join(sorted(off))} skipped — no reconciler runs for them")
        ids = [a for a in ids if a not in off]
        if not ids:
            return f"resumed accounts= (skipped {','.join(sorted(off))}: no reconciler)"
    m = _read_unbind_marker()
    if m and not m.get("held") and m.get("account") in ids:
        raise RuntimeError(f"close_then_unbind is closing {m['account']} — resume once it finishes or stops")
    held = [a for a in ids if _account_book_hold(a)]
    if held:
        return f"held: {','.join(held)} await book_account_confirm"
    # the original account's strategies, as the machine's own start asks: before its pause goes
    block = _routing_block() if any(not _SCOPED_ARG_RE.fullmatch(a) for a in ids) else None
    if block:
        raise RuntimeError(block)
    # gate first, then the pause: a round landing between the two must see the gate (as _cmd_resume_wait)
    gate = _signal_gate_baseline() if wait else None
    for acct in ids:
        path = _gate_path(acct)
        if wait:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with atomic_file.replacing(path) as f:
                json.dump(gate, f, indent=2)
        else:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
    done = [a for a in ids if _clear_account_halt(a, "web")]
    for a in ids:
        _kick_reconciler(a)
    return f"{'resumed_wait' if wait else 'resumed'} accounts={','.join(ids)}" + ("" if done else " (none paused)")


# ── one account's start while the whole machine is stopped (spec multi-acct-start-one-2027-01-01) ──────────
CLOSE_MAX_S = 540     # = manager/flatten.FLATTEN_ALL_MAX_S
CHECKS_MAX = 5        # = lib/guard.UNEXPLAINED_MAX
CLOSE_LAUNCH_S = 60   # a close's press until its flatten writes last_flatten.json
_close_launched = None   # the close_id _launch_flatten last started: after a machine restart no HALT carries it


def _accounts_run():
    """This machine runs a reconciler per account now (= the report's caps: the page offers the start only then)."""
    import portfolio_reporter
    return bool(portfolio_reporter.runtime_caps())


def _pending_add():
    """The 永豐 / 富邦 accounts added beside others whose flow has not finished (pause_added has yet to pause them).
    A mark that does not read: every account of that broker."""
    out = set()
    for venue, svc in _ADD_PAUSED.items():
        path = os.path.join(WORKSPACE, svc.ADDED)
        if not os.path.exists(path):
            continue
        try:
            out.add(str(atomic_file.load_json(path)["account"]))
        except (OSError, ValueError, KeyError, TypeError):
            out.update(a for a in _account_rows() if venue_traits.venue_of(a) == venue)
    return out


def _closing_now():
    """A flatten is running, or was launched and has not written its record. By the records, never a flatten lock
    (_flatten_already_running: a probe can make one that starts just then close nothing); flatten_running() knows only
    what a desktop launched. started_at is flatten.py's time.time()."""
    import portfolio_reporter
    now = time.time()
    dirs = [WORKSPACE_STATE] + [os.path.join(WORKSPACE_STATE, "accounts", a) for a in _account_halt_dirs()]
    seen = set()
    for d in dirs:
        rec = portfolio_reporter._read_json(os.path.join(d, "last_flatten.json"))
        if not isinstance(rec, dict):
            continue
        seen.add(rec.get("close_id"))
        at = rec.get("started_at")
        if rec.get("done_at") is None and isinstance(at, (int, float)) and -60 < now - at < CLOSE_MAX_S:
            return True
    pressed = [_close_launched]
    for d in dirs:
        halt = portfolio_reporter._read_json(os.path.join(d, "HALT"))
        if isinstance(halt, dict) and halt.get("closing") is not False:   # False = that press closes nothing
            pressed.append(halt.get("close_id"))
    for cid in pressed:
        m = re.fullmatch(r"ca([0-9]{10,16})", cid) if isinstance(cid, str) and cid not in seen else None
        if m and -60 < now - int(m.group(1)) / 1000 < CLOSE_LAUNCH_S:
            return True
    return flatten_running()


def _started_path(acct):
    """state/accounts/<id>/STARTED, touched by a start of this account before its program runs: a program just started has
    no heartbeat yet, and the next account's start must neither pause this one nor start the program again."""
    return os.path.join(WORKSPACE_STATE, "accounts", acct, "STARTED")


def _mark_started(ids):
    for acct in ids:
        _write_atomic(_started_path(acct), str(int(_clock())))


def _mark_all_started():
    """After a whole-machine start: the accounts it set trading. Best effort — trading is on already."""
    try:
        if _multi_account():
            _mark_started(a for a, r in _account_rows().items() if r.get("bound") and _account_halt_info(a) is None)
    except Exception as e:
        _log(f"the accounts just started are not noted ({type(e).__name__})")


def _just_started(acct):
    at, stopped = _mtime_or_none(_started_path(acct)), _mtime_or_none(RECONCILER_STOP_MARK)
    return at is not None and 0 <= _clock() - at < RECONCILER_ALIVE_S and (stopped is None or at > stopped)


def _in_force(acct, whole):
    """With no pause of its own, does this account trade now? `whole`: the machine is paused or restart-stopped."""
    if whole:
        return False
    if _local_mode():
        return _LOCAL_HOST.trading(acct)
    return _reconciler_alive() or _just_started(acct)


def _machine_halt_for(acct, machine, whole, ids):
    """(the HALT this account keeps when another one alone is started, is that the user's): the machine's own, carried
    over as the reverse of _promote_account_halt. Not its close_id / closing (that close's), and of what is still to be
    checked only what is this account's (_checks_of)."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    source, reason = machine.get("source"), machine.get("reason")
    if isinstance(source, str) and isinstance(reason, str) and isinstance(machine.get("ts"), str) \
            and not any(f"({a})" in reason for a in ids if a != acct):
        doc = {k: v for k, v in machine.items()
               if k not in ("closing", "close_id", "already_halted", "unexplained", "mismatch", "park_mismatch")}
        return ({**doc, "told": True}, False) if source != "web" else (doc, True)
    if whole == "restart":
        try:
            at = atomic_file.load_json(RESTART_STOP_PATH)["stopped_at"]
            now = datetime.fromtimestamp(at, timezone.utc).isoformat()
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            pass
    why = {"halt": "the machine was paused", "restart": "not started since the machine restarted"}.get(
        whole, "not started since the program stopped")
    return {"ts": now, "reason": why, "source": "web"}, True


def _checks_of(acct, machine, legacy):
    """What the machine's pause says is still to be checked, for this account alone: the `unexplained` rows that name it;
    those that name none, `mismatch` and `park_mismatch` are the original account's."""
    rows = machine.get("unexplained")
    out = {"unexplained": [r for r in rows if isinstance(r, dict) and (r.get("account") or legacy) == acct]} \
        if isinstance(rows, list) else {}
    for k in ("mismatch", "park_mismatch"):
        if isinstance(machine.get(k), dict) and (machine[k].get("account") or legacy) == acct:
            out[k] = machine[k]
    return {k: v for k, v in out.items() if v}


def _add_checks(acct, checks):
    """Add them to the pause this account has; its reason, time, source and USER_PAUSE stay as written. One whose content
    is broken is written anew around them: they are nowhere else once the machine's pause goes."""
    if not checks or _account_halt_info(acct) is None:
        return
    try:
        info = atomic_file.load_json(_account_halt_path(acct))   # an OSError = not read now: the start is refused
    except ValueError:
        info = None
    if not (isinstance(info, dict) and info):
        from datetime import datetime, timezone
        info = {"ts": datetime.now(timezone.utc).isoformat(), "reason": f"{acct}: paused (its record did not read)", "source": "reconciler"}
    new = {**{k: v for k, v in checks.items() if k not in info}, **info}
    rows = info.get("unexplained") if isinstance(info.get("unexplained"), list) else []
    ids = {r.get("park_id") for r in rows if isinstance(r, dict)}
    rows = rows + [r for r in checks.get("unexplained") or [] if r.get("park_id") not in ids]
    if rows:
        new["unexplained"] = rows[-CHECKS_MAX:]
    if new != info:
        _write_atomic(_account_halt_path(acct), json.dumps(new))


def _bound_ids_or_refuse(acct):
    """Every bound account, `acct` among them. Raises when one of the two files they are counted from does not read, or
    no longer has `acct`: one left out would be set trading."""
    try:
        atomic_file.read_bytes(os.path.join(WORKSPACE, ".env"))
    except OSError as e:
        raise RuntimeError(f"ENV_UNREADABLE: could not read .env ({type(e).__name__}) — trading not started; try again") from None
    ids = sorted(a for a, r in _account_rows(strict=True).items() if r.get("bound"))
    if acct not in ids:
        raise ValueError(f"NO_ACCOUNT: {acct} is not an account on this machine")
    return ids


def _keep_others_paused(acct, machine, whole):
    """Every other bound account that does not trade now gets a pause of its own, read back. → [(account, its HALT as
    written)] to take back if the start is refused after all. Raises PAUSE_NOT_WRITTEN: nothing was started.
    An account whose 永豐 / 富邦 flow is still running takes pause_added's pause, which is never taken back: its last step
    may already have seen it and dropped its mark. That mark is read before the pause — the last step does them in the
    other order, so at least one of the two is seen."""
    ids = _bound_ids_or_refuse(acct)
    legacy = next((a for a in ids if not _SCOPED_ARG_RE.fullmatch(a)), None)
    written = []
    try:
        for other in ids:
            if other == acct:
                continue
            adding = other in _pending_add()
            if _account_halt_info(other) is None and not _in_force(other, whole):
                if adding:
                    _trip_account_halt(other, "added — not started yet", ACCOUNT_ADDED)
                else:
                    doc, users = _machine_halt_for(other, machine, whole, ids)
                    if users:
                        _write_atomic(_user_pause_path(other), json.dumps({"source": "web", "at": int(_clock())}))
                    raw = json.dumps(doc)
                    written.append((other, raw))
                    _write_atomic(_account_halt_path(other), raw)
                    _guard_audit("halt_tripped", reason=doc["reason"], source=doc["source"], account=other, carried=True)
            _add_checks(other, _checks_of(other, machine, legacy))
            if _account_halt_info(other) is None and not _in_force(other, whole):
                raise OSError("not there when read back")
    except (OSError, RuntimeError) as e:   # RuntimeError: .env stopped reading in between (_pending_add)
        _take_back(written)
        raise RuntimeError(f"PAUSE_NOT_WRITTEN: {other} cannot be kept paused ({type(e).__name__}) — not resuming; "
                           f"press start again in a few seconds") from e
    return written


def _take_back(written):
    """Undo _keep_others_paused: only a pause still as it wrote it (with or without rows to check), or the USER_PAUSE
    written before one that did not land — left there, the next automatic pause would count as the user's."""
    for acct, raw in written:
        try:
            now, was = _account_halt_info(acct), json.loads(raw)
            if now is None or now.get("ts") == was["ts"] and now.get("reason") == was["reason"]:
                _clear_account_halt(acct, "start_refused")
        except OSError as e:
            _log(f"{acct}: its pause stays on ({type(e).__name__})")   # the safe side: one more start to press


def _lift_machine_halt(raw):
    """Take state/HALT off when it is still byte for byte `raw` (None = there was none). Bytes, not its content: an empty or
    broken file must come off too. False = paused again meanwhile, or changed: as it was."""
    path = os.path.join(WORKSPACE_STATE, "HALT")
    if raw is None:
        return not os.path.exists(path)
    aside = f"{path}.lift.{os.getpid()}"
    try:
        atomic_file.replace_retry(path, aside)
    except FileNotFoundError:
        return True   # lifted by another hand: every other account has its own pause by now
    try:
        now = atomic_file.read_bytes(aside)
    except OSError:
        now = None
    if now != raw:
        _restore_halt(path, aside, now)
        return False
    try:
        os.remove(aside)
    except OSError:
        pass
    return True


def _refuse_one(acct):
    """Why this account cannot be started now: raises, nothing written."""
    bare = not _SCOPED_ARG_RE.fullmatch(acct)
    if not _accounts_run():
        raise RuntimeError("ACCOUNTS_NOT_RUN: this machine does not run one program per account now — try again shortly")
    if _unrunnable(_bound_ids_or_refuse(acct)) & {acct}:
        raise RuntimeError(f"NO_RECONCILER: no program runs for {acct} on this machine")
    if acct in _pending_add():
        raise RuntimeError(f"ACCOUNT_SETUP: {acct} has not finished connecting")
    m = _read_unbind_marker()
    if m and not m.get("held") and m.get("account") in (None, acct):
        raise RuntimeError("CLOSING: close_then_unbind is closing positions — start again once it finishes or stops")
    if _closing_now():
        raise RuntimeError("CLOSING: positions are being closed — start again once that is done")
    if _hl_wallet_dead(acct):
        raise RuntimeError(f"WALLET_DEAD: the API wallet of {acct} cannot sign — renew it first")
    # only what concerns this account: another one's unrouted strategy must not keep this one from starting
    block = (_routing_block() if bare else None) or _contracts_start_block(acct, paused=False)
    if block:
        raise RuntimeError(block)


def _resume_one(acct, wait):
    """resume / resume_wait {accounts: [acct], alone: true}: 啟動下單 on one account while the whole machine is stopped
    (paused, restart-stopped, or its programs not running). Every other account is paused on its own first and read back,
    and only then does the machine's pause go: cut anywhere, no other account trades. → the ack so far; dispatch then
    starts the program (_start_program). `held:` = nothing changed."""
    _bound_ids_or_refuse(acct)
    if not _multi_account():
        raise ValueError("NOT_MULTI_ACCOUNT: this machine has one exchange account — use the machine's 啟動下單")
    _refuse_one(acct)
    if _account_book_hold(acct):
        return f"held: {acct} await book_account_confirm"
    try:
        raw = atomic_file.read_bytes(os.path.join(WORKSPACE_STATE, "HALT"))
    except FileNotFoundError:
        raw = None
    try:
        machine = json.loads(raw) if raw else {}
    except ValueError:
        machine = {}
    machine = machine if isinstance(machine, dict) else {}
    whole = "halt" if raw is not None else "restart" if os.path.exists(RESTART_STOP_PATH) else None
    gate, gate_path = json.dumps(_signal_gate_baseline(), indent=2) if wait else None, _gate_path(acct)
    try:
        old_gate = atomic_file.read_bytes(gate_path).decode("utf-8", "replace")
    except FileNotFoundError:
        old_gate = None

    def put_gate(text):
        if text is not None:
            _write_atomic(gate_path, text)
        elif os.path.exists(gate_path):
            os.remove(gate_path)

    def undo():
        if raw is None or os.path.exists(os.path.join(WORKSPACE_STATE, "HALT")):   # else they are all that stops the others
            _take_back(written)
        put_gate(old_gate)
        _unmark_started(acct)
    written = _keep_others_paused(acct, machine, whole)
    try:
        _mark_started([acct])
        put_gate(gate)   # before any pause goes: a round landing in between must see it
        lifted = _lift_machine_halt(raw)
    except OSError:
        undo()
        raise
    if not lifted:
        undo()
        raise RuntimeError("MACHINE_HALTED: the machine was paused again meanwhile — nothing was started")
    try:
        if raw is not None:
            from lib.guard import release_memory_halt
            release_memory_halt()   # a halt this process tripped itself; the file is gone now
            # with the account: a close still running and the other accounts' programs read one without it as their own start
            _guard_audit("halt_cleared", source="web", account=acct)
        if not _SCOPED_ARG_RE.fullmatch(acct):
            _ack_bind_reset()
        _clear_account_halt(acct, "web")
    except Exception:
        _unmark_started(acct)   # its program is not started below
        raise
    if venue_traits.venue_of(acct) == venue_traits.CAPITAL:
        capital_connect.book_restarted(started=True)
    _kick_reconciler(acct)
    return f"{'resumed_wait' if wait else 'resumed'} accounts={acct}"


def _unmark_started(acct):
    try:
        os.remove(_started_path(acct))
    except OSError:
        pass


def _start_program(acct):
    """The program behind _resume_one: this account's reconciler (desktop), or the machine's (cloud — the other accounts
    have their own pause). One already running is left alone. What could refuse it was asked before (_refuse_one)."""
    try:
        if _local_mode():
            return _restart_reconciler({"account": acct})
        if os.path.exists(RESTART_STOP_PATH):
            return _start_after_restart_stop(acct)
        return _ensure_reconciler_running(acct)
    except Exception:
        _unmark_started(acct)   # not started: the next press must start it, not take it for running
        raise


def _cmd_account_halt(acct, reason):
    """暫停這個帳戶: its own pause, source web (the user's — the whole-machine start leaves it on)."""
    _known_account(acct, bound=False)
    _trip_account_halt(acct, reason, "web", keep=True)
    return f"halted account={acct}"


def _cmd_account_rename(args):
    """{account, name}: accounts.json only — no order, no key, no pause (spec §3.6)."""
    acct = _account_arg(args.get("account"))
    acc = _accounts_lib()
    if acc is None:
        raise ValueError("UPDATE_WORKSPACE: this workspace lib keeps no account list — update blave agent first")
    if acct not in _rows_to_write():
        raise ValueError(f"NO_ACCOUNT: {acct} is not an account on this machine")
    try:
        _in_workspace(acc.rename_account, acct, args.get("name"))
    except ValueError as e:
        raise ValueError(f"BAD_NAME: {e}") from None
    return {"account": acct, "name": _account_rows().get(acct, {}).get("name")}


# ── handlers ─────────────────────────────────────────────────────────────────

def _cmd_halt(args):
    """args.account: that account's pause only (multi-account machine). On a machine with one account
    its pause is the machine's: state/HALT, as without it. An automatic pause already on stays as written — its
    reason, ts and what the user has to check (`mismatch`, park_mismatch, unexplained; as _close_all) — with this
    press added; one the user's own press wrote is replaced: a close-and-unbind lifts the HALT it wrote itself,
    and this pause must outlive that (_lift_own_halt)."""
    from lib.guard import trip_halt

    if "account" in args:
        acct = _account_arg(args.get("account"))
        multi = _multi_account_or_none()
        if multi:
            return _cmd_account_halt(acct, args.get("reason") or "user request")
        if multi is None:   # cannot tell whose it is: a stop never fails — the whole machine stops
            _log(f"halt {acct}: .env unreadable — the whole machine is paused instead")
    if _machine_halt().get("source") not in (None, "web") and _mark_halt_press(already_halted=True):
        _guard_audit("pause_pressed", source="web", reason=args.get("reason") or "user request")
        return "halted"
    # not paused, unreadable, or started again in between: the stop still lands
    trip_halt(args.get("reason") or "user request", "web")
    return "halted"


# ── downtime pause (lib/downtime.py; rule: references/manager.md) ────────────
# A stop that crossed a live strategy's bar close freezes every live strategy.
# The exit the pages offer is the whole-machine start: `resume` / `resume_wait`
# without args, which also end every pause. The per-strategy form
# ({"strategies": [names]}) is still accepted but no page sends it.

def _strategy_names_arg(args):
    """None when the command is whole-machine, else the validated name list."""
    names = args.get("strategies")
    if names is None:
        return None
    if (not isinstance(names, list) or not 1 <= len(names) <= 200
            or not all(isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", n)
                       for n in names)):
        raise ValueError("bad strategies")
    return names


_downtime_import_logged = False


def _downtime_lib(optional=False):
    """lib/downtime.py has never shipped: on every machine a file by that name
    was written by the agent, and this runs inside the daemon that holds the
    broker passwords (audit 2026-11-19 M-3) — so it is never imported.
    optional=True → None (nothing ever wrote a pause, nothing to honour);
    otherwise the RuntimeError a workspace without it always gave. Shipping it:
    add it to agent_turn.SECRET_CODE_FILES first, then import it here. Logged
    once."""
    global _downtime_import_logged
    if not _downtime_import_logged:
        _downtime_import_logged = True
        _log("lib.downtime is not shipped — not imported")
    if optional:
        return None
    raise RuntimeError("this workspace has no lib/downtime.py — run 更新 blave agent first")


def _book_hold_asking():
    """The report's account_guard.book_hold, or None: a key change the machine
    could not match to the account Blave's positions are on, awaiting the
    user's book_account_confirm."""
    try:
        hold = (atomic_file.load_json(_ACCOUNT_GUARD_PATH) or {}).get("book_hold")
    except (OSError, ValueError, AttributeError):
        return None
    return hold if isinstance(hold, dict) and hold.get("ask") and hold.get("venue") else None


def _held_for_book(hold):
    """啟動下單 while a book hold is unanswered: the HALT stays, carrying the
    hold's reason — the page must not read 執行中 while that venue trades
    nothing. Only book_account_confirm resolves it; then 啟動下單 again."""
    from lib.guard import trip_halt

    trip_halt(hold.get("reason") or f"{hold['venue']}: account unconfirmed", "reconciler")
    return f"held: {hold['venue']} awaits book_account_confirm"


def _ack_bind_reset():
    """The user's 啟動下單 after a bind found another account: that start is the
    confirmation. The reconciler still owes the notice (it sends it when it
    next takes the marker); the marker no longer holds anything."""
    try:
        state = atomic_file.load_json(_ACCOUNT_GUARD_PATH)
    except (OSError, ValueError):
        return
    mark = state.get("bind_reset") if isinstance(state, dict) else None
    if isinstance(mark, dict) and not mark.get("acked"):
        mark["acked"] = True
        _write_atomic(_ACCOUNT_GUARD_PATH, json.dumps(state))


def _routing_block():
    """Why 啟動下單 must wait, or None: a venue is bound and a member (any amount, 0 too)
    has no exchange routed — the state an unbind leaves (Wei 10-14: the portfolio is kept,
    only the routing goes) until the next 下單設定 save routes it — or is still routed to a venue
    with no key pair here: a rebind whose route clearing failed. Starting then would trade
    nothing for those members, or the previous account's (paper) amounts on this one; the user
    must save first. The UI mirror's routing is what the reconciler uses when it exists.
    "Bound" is the .env pair alone, compared whole: save_routing.bound_ids also asks the bind
    manifest, which a Hyperliquid connect writes last. An unreadable .env refuses: not a reason
    to save again. BAD_ROUTE only where that save would be refused too (_cmd_amounts: a route in
    portfolio_config.json that is no string): the agent takes the entry out, then the user saves."""
    try:
        text = atomic_file.read_bytes(os.path.join(WORKSPACE, ".env")).decode("utf-8", "replace")
    except FileNotFoundError:
        return None
    except OSError as e:
        return f"ENV_UNREADABLE: could not read .env ({type(e).__name__}) — trading not started; try again"
    bound = {i.lower() for i in _venue_cred_ids(text.splitlines())}
    if not bound:
        return None
    try:
        cfg = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "portfolio_config.json"))
    except (OSError, ValueError):
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    try:
        mirror = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "amounts.ui.json"))
    except (OSError, ValueError):
        mirror = None
    src = mirror if isinstance(mirror, dict) and isinstance(mirror.get("amounts"), dict) else cfg
    amounts = src.get("amounts") if isinstance(src.get("amounts"), dict) else {}
    exchanges = src.get("exchanges") if isinstance(src.get("exchanges"), dict) else {}
    # several accounts: a member with a cell on an added account is routed there (the cell is its route)
    alloc = src.get("allocations") if isinstance(src.get("allocations"), dict) else {}
    # every unrouted member, amount 0 included: lib/portfolio holds an unrouted member's key
    # whole, so a 0-amount one sharing a key with a routed one would freeze that one's exit too
    # — and one 下單設定 save routes them all
    own = [name for name in sorted(amounts)
           if not any(_SCOPED_ARG_RE.fullmatch(str(a)) for a in (alloc.get(name) or {}))]
    missing = [name for name in own if not isinstance(exchanges.get(name), str)
               or exchanges[name].strip().lower() not in bound]
    if not missing:
        return None
    routes = cfg.get("exchanges") if isinstance(cfg.get("exchanges"), dict) and not alloc else {}
    bad = sorted(str(n) for n, v in routes.items() if v is not None and not isinstance(v, str))
    if bad:
        return ("BAD_ROUTE: " + "、".join(f"「{n}」" for n in bad)
                + " 的交易所設定壞了(不是交易所代號),沒有啟動;請 agent 照 references/manager.md 的 BAD_ROUTE 處理")
    # the NOT_TXF shape (`CODE: 「name」…`, every name listed) — the pages match the first
    return ("NEEDS_ROUTING: " + "、".join(f"「{n}」" for n in missing)
            + " 還沒有對應的交易所——請先到策略組合存一次下單設定,再啟動下單")


def _cmd_resume(args):
    from lib.guard import clear_halt

    if _alone_arg(args):
        return _resume_one(args["accounts"][0], wait=False)
    names = _strategy_names_arg(args)
    if names is not None:
        # one strategy's decision never touches the machine-wide HALT
        done = _downtime_lib().decide(names, "sync")
        return f"resumed strategies={len(done)}"
    ids = _accounts_list_arg(args)
    if ids is not None:
        return _resume_accounts(ids, wait=False)
    hold = _book_hold_asking()
    if hold:
        return _held_for_book(hold)
    block = _routing_block()   # before clearing HALT: a refused start leaves the machine stopped
    if block:
        raise RuntimeError(block)
    _pause_dead_wallets()
    # 「啟動並補齊部位」must honor the choice: a signal gate left over from an
    # earlier resume_wait would silently keep excluding those strategies from
    # reconciling — remove it BEFORE clearing HALT (mirror of resume_wait's
    # write-then-clear order). A failed removal propagates: HALT stays, the
    # command errors loudly, the user retries — fail-closed, never a resume
    # that half-honors a stale gate.
    gate_path = os.path.join("state", "signal_gate.json")
    try:
        os.remove(gate_path)
    except FileNotFoundError:
        pass
    downtime = _downtime_lib(optional=True)
    if downtime is not None:
        downtime.clear_all()
    _ack_bind_reset()
    # several accounts: the automatic pauses go with the machine's (M5), and the accounts left trading
    # start without a gate of their own too — each account's reconciler reads its own (spec §5.5)
    tail = _lift_pauses(*_whole_start_pauses())
    for acct in _scoped_trading():
        try:
            os.remove(_gate_path(acct))
        except FileNotFoundError:
            pass
    clear_halt("web")
    capital_connect.book_restarted(started=True)
    return "resumed" + tail


def _cmd_downtime_hold(args):
    """繼續暫停: the user has seen the pause and keeps these strategies frozen.
    Unlike a signal gate it never lifts by itself."""
    names = _strategy_names_arg(args)
    if names is None:
        raise ValueError("bad strategies")
    done = _downtime_lib().decide(names, "hold")
    return f"held strategies={len(done)}"


def _cmd_resume_wait(args):
    """啟動,等新訊號才進場 (Wei 2026-08-20): resume WITHOUT catch-up orders.
    Records every funded strategy's current signal value into
    state/signal_gate.json BEFORE clearing HALT — lib.portfolio's reconcile
    path excludes a gated strategy's symbol from diffing until its signal
    CHANGES from the recorded value (then the gate lifts permanently and it
    trades normally). Write order matters: gate first, then clear_halt — the
    reconciler fires within seconds of the HALT mtime change, and a round
    landing between the two must see the gate already in place.
    An old workspace without gate support ignores the file entirely, which
    degrades to plain resume (catch-up) — the web only offers this option
    when the reporter says the workspace supports it (can_wait_start).
    Several accounts: each account's reconciler reads its own gate (spec §5.5) — the same baseline is
    written for every account this start sets trading; `accounts` starts only those (_resume_accounts)."""
    from lib.guard import clear_halt

    if _alone_arg(args):
        return _resume_one(args["accounts"][0], wait=True)
    names = _strategy_names_arg(args)
    if names is not None:
        done = _downtime_lib().decide(names, "wait")
        return f"resumed_wait strategies={len(done)}"
    ids = _accounts_list_arg(args)
    if ids is not None:
        return _resume_accounts(ids, wait=True)
    hold = _book_hold_asking()
    if hold:
        return _held_for_book(hold)
    block = _routing_block()
    if block:
        raise RuntimeError(block)
    downtime = _downtime_lib(optional=True)
    if downtime is not None:
        # A strategy paused by a stop still has its PRE-stop state.json: a
        # baseline taken now lifts on the first recompute and chases the stale
        # signal. lib/downtime marks those 'wait' and writes their baseline
        # after they recompute; everything else gets its baseline here, as ever.
        from lib.portfolio import load_portfolio_config, strategy_amounts
        cfg = load_portfolio_config()
        amounts, exchanges = strategy_amounts(cfg), cfg.get("exchanges", {})
        funded = [n for n, amt in amounts.items()
                  if exchanges.get(n) and float(amt) != 0]
        try:
            gated, waiting = downtime.wait_all(funded)
        except (ValueError, TypeError, OSError) as e:
            raise RuntimeError(
                f"resume_wait: could not read a strategy state ({e}) — not resuming; "
                f"press start again in a few seconds") from e
        _ack_bind_reset()
        clear_halt("web")
        capital_connect.book_restarted(started=True)
        return f"resumed_wait gated={gated} waiting={waiting}"
    gate = _signal_gate_baseline()
    _pause_dead_wallets()
    # the automatic account pauses lifted only after every gate is down (M5); a failed write leaves
    # them and the machine's HALT on, as a failed state.json read does
    lift, kept = _whole_start_pauses()
    trading = [a for a, r in _account_rows().items() if r.get("bound") and _SCOPED_ARG_RE.fullmatch(a)
               and (_account_halt_info(a) is None or a in lift)]
    for path in [os.path.join("state", "signal_gate.json")] + [_gate_path(a) for a in sorted(trading)]:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with atomic_file.replacing(path) as f:
            json.dump(gate, f, indent=2)
    _ack_bind_reset()
    tail = _lift_pauses(lift, kept)
    clear_halt("web")
    capital_connect.book_restarted(started=True)
    return f"resumed_wait gated={len(gate)}" + tail


def _signal_gate_baseline():
    """{strategy: the value its signal must change from} for every strategy with money on any account
    and a state.json (a Type C's rebalance_at, else its position). A state.json that cannot be read
    raises: the start is refused, its HALT stays, the user presses start again — a strategy silently
    left ungated would catch up at market against the user's choice. Run inside the workspace."""
    from lib.portfolio import load_portfolio_config, strategy_amounts

    cfg = load_portfolio_config()
    amounts = strategy_amounts(cfg)   # no BLAVE_ACCOUNT here: every account's dollars summed
    exchanges = cfg.get("exchanges", {})
    allocations = cfg.get("allocations") if isinstance(cfg.get("allocations"), dict) else {}
    gate = {}
    for name, amt in amounts.items():
        # routed = the legacy account's route, or a cell on an added account (its route is the cell)
        row = allocations.get(name) if isinstance(allocations.get(name), dict) else {}
        if not (exchanges.get(name) or any(_SCOPED_ARG_RE.fullmatch(str(a)) for a in row)) or float(amt) == 0:
            continue
        state_path = os.path.join("strategies", name, "state.json")
        if not os.path.exists(state_path):
            continue  # no state yet = nothing to gate; it trades on first signal
        try:
            st = atomic_file.load_json(state_path)
            # a portfolio (Type C, lib/runner.typec_live_state) has no single position:
            # its "new signal" is the next rebalance, so the baseline is the bar it
            # last rebalanced on (lib/portfolio.aggregate_portfolio compares it)
            gate[name] = float(st.get("rebalance_at") or 0) if isinstance(st.get("weights"), dict) \
                else float(st.get("position", 0))
        except (ValueError, TypeError, OSError) as e:
            raise RuntimeError(
                f"resume_wait: could not read {state_path} ({e}) — not resuming; "
                f"press start again in a few seconds") from e
    return gate


# credential-name parsing is shared with the reporter (save_routing; it must not import us)
from save_routing import (  # noqa: E402
    _CRED_ENV_RE, _CRED_KEEP_IDS, _DATA_CRED_PREFIX, _cred_match, _is_data_cred_id, _venue_cred_ids,
)


@contextlib.contextmanager
def _env_lock():
    """Serialize every .env read-modify-write against first-boot.sh, which
    flocks the same .env.lock around its secret injection. Without this the
    injector's write can land inside our read→replace window (or vice versa)
    and either side's lines get eaten — 29026 2026-08-07 lost blave_api_key
    exactly this way. Lock file, not .env itself: our writes os.replace the
    .env inode, and a lock on a replaced inode guards nothing.

    Windows (desktop app): the other writer is the shell's data-source form
    (shell/datasrc.js LOCK_PY), which holds msvcrt LK_LOCK on byte 0 of the
    same .env.lock — _env_lock_nt takes exactly that byte, so the two exclude
    each other. Only that file and that byte count, so keep them in sync."""
    if fcntl is None:
        if msvcrt is None:
            yield
            return
        with _env_lock_nt():
            yield
        return
    fd = os.open(os.path.join(WORKSPACE, ".env.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # closing the fd releases the flock


@contextlib.contextmanager
def _env_lock_nt():
    """msvcrt twin of _env_lock (same shape as lib/order_paper.py): LK_LOCK
    gives up with OSError after ~10s, so loop until it lands — flock(LOCK_EX)
    waits forever too. Unlock needs the position the lock was taken at (0),
    and the OS drops the lock with the process either way."""
    fd = os.open(os.path.join(WORKSPACE, ".env.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                break
            except OSError:
                pass
        yield
    finally:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        os.close(fd)


def _write_ui_amounts_mirror(amounts, exchanges, only_if_present=False, contracts=None, strict=False,
                             allocations=None):
    """manager/amounts.ui.json — the LAST UI-confirmed amounts/exchanges
    (deployment redline L2, spec §3.1). lib/portfolio's load_portfolio_config
    prefers this file over portfolio_config.json when it exists, so an agent
    hand-editing the config can no longer change funding/routing. Called by
    every writer this listener has for those two keys (_cmd_amounts, the
    credential-evict routing clear via _clear_evicted_in_ui_mirror, the
    full-unbind membership clear — the only three writers, audited
    2026-08-24), and always BEFORE the corresponding portfolio_config write
    (audit P2-2; _cmd_amounts no longer — it writes config first, mirror last, all or
    nothing, see _save_amounts_all_or_nothing): the reconciler mtime-watches the CONFIG, so mirror-first
    means the round the config write triggers already sees the new
    authoritative values — the reverse order left a window that traded old
    values and burned the mismatch alert's 24h cooldown on a false positive.
    only_if_present: the two credential-side writers only UPDATE an existing
    mirror — they must never be the FIRST writer, or a legacy weights-only
    machine would get its amounts frozen to {} before the user ever saved
    下單設定 (the guard is fail-open until that first save). Best-effort but
    loud: a failed mirror leaves the guard reading stale values.
    contracts: {strategy: TXF|MXF|TMF} (_cmd_amounts); None leaves the key out,
    which lib/portfolio reads as "keep the config's" — never as {}.
    allocations: {strategy: {account id: dollars}} on a machine with several accounts; None leaves the
    key out — a one-account mirror, byte for byte as before (lib/accounts.mirror_valid: none here = none)."""
    path = os.path.join(WORKSPACE, "manager", "amounts.ui.json")
    if only_if_present and not os.path.isfile(path):
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        doc = {"amounts": amounts if isinstance(amounts, dict) else {},
               "exchanges": exchanges if isinstance(exchanges, dict) else {},
               "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())}
        if isinstance(contracts, dict):
            doc["contracts"] = contracts
        if isinstance(allocations, dict):
            doc["allocations"] = allocations
        with atomic_file.replacing(path) as f:  # atomic, same convention as portfolio_config
            json.dump(doc, f, indent=2)
    except OSError as e:
        _log(f"ui amounts mirror write failed: {type(e).__name__}: {e}")
        if strict:   # _cmd_amounts: the save as a whole fails and is rolled back
            raise


def _fresh_portfolio_config():
    """The dict a machine's FIRST portfolio_config.json starts from: self_ledger
    on — the bot diffs against its own quantity book, so a held position
    never trades on a mark move — with the book's baseline written here,
    BEFORE the caller writes the config. The reconciler refuses to trade on
    the flag without a baseline (lib/portfolio.reconcile), so a crash between
    the two writes must leave seed-without-flag (inert), never the reverse.
    Fresh-start shape mirrors lib/portfolio.seed_ledger — duplicated, not
    imported: this runtime never imports the workspace lib. An account that
    already holds something is the user's by this baseline, which is the one
    safe reading with no reconciler history on the machine. An EXISTING config
    is not touched here: a missing key is decided by the workspace lib
    (lib/portfolio.own_positions_only — the book, since 2026-09-23; account-read
    on an older lib). Nor is a machine that has TRADED on a real venue but lost
    or never kept its config: its account may hold bot positions a zero book
    would re-buy on top of — the lib's first round sorts that out. Traded = a
    non-paper fill in manager/orders.jsonl, or any fill while paper is bound;
    paper fills say nothing about a real account.
    NOT last_reconcile.json: the never-configured read-only reconciler
    (lib/portfolio.reconcile) writes that snapshot every round without placing
    anything, and counting it made the user's FIRST save come out without
    self_ledger — the next round then read their manual positions as the bot's
    and closed them (audit 2026-09-23 B1, measured)."""
    if _traded_on_a_real_venue():
        return {}
    if not _ledger_seeded():
        _write_fresh_ledger_seed()  # a hand-run seed_ledger.py baseline stands
    return {"self_ledger": True}


def _traded_on_a_real_venue():
    """manager/orders.jsonl has a fill on anything but the paper account — or on
    paper too, when paper is the venue bound now: those fills ARE this account's
    bot position, and a zero book would buy it again (version matrix V1-10).
    Paper fills say nothing about a real account (2026-09-23: two paper fills
    kept Wei's Binance config off the book, and his manual longs read as the
    bot's). Unreadable counts as traded — the conservative answer."""
    paper_bound = False
    try:
        with open(os.path.join(WORKSPACE, ".env")) as f:
            paper_bound = "PAPER" in _venue_cred_ids(f.read().splitlines())
    except OSError:
        pass
    path = os.path.join(WORKSPACE, "manager", "orders.jsonl")
    try:
        with open(path) as f:
            for line in f:
                try:
                    if paper_bound or json.loads(line).get("exchange") != "paper":
                        return True
                except (ValueError, AttributeError):
                    return True
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


def _ledger_seeded():
    """ledger_seed.json carries a whole-account cutoff. A file with per-symbol
    rows only (lib zero_ledger_symbols after a flatten) is no baseline."""
    try:
        seed = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "ledger_seed.json"))
        return bool((seed or {}).get("seeded_at"))
    except (OSError, ValueError, AttributeError):
        return False


def _write_fresh_ledger_seed():
    """The bot's book starts at zero from now: everything on the account is the
    user's. Same shape as lib/portfolio.seed_ledger(absorb=False) — duplicated,
    this runtime never imports the workspace lib."""
    from datetime import datetime
    seed_path = os.path.join(WORKSPACE, "manager", "ledger_seed.json")
    os.makedirs(os.path.dirname(seed_path), exist_ok=True)
    doc = {"seeded_at": datetime.utcnow().isoformat(), "symbols": {}}
    try:
        old = atomic_file.load_json_for_update(seed_path)
    except OSError as e:
        # written without it, the bind's account record is gone (lib book_account_check)
        raise RuntimeError("SAVE_FAILED: 設定檔暫時讀不到（檔案正被占用），這次什麼都沒改——"
                           "請再存一次") from e
    # the bind's account record and an unbind's reset (lib book_account_check, reset_venue_book) stay
    for k in ("venue_account", "venue_reset"):
        if isinstance(old.get(k), dict) and old[k]:
            doc[k] = old[k]
    with atomic_file.replacing(seed_path) as f:
        json.dump(doc, f, indent=2)


def _ws_lib_resets_by_account():
    """The workspace lib/portfolio.py keeps each venue's book per exchange
    account (seed `venue_account`, reset through `venue_reset`)."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "portfolio.py"), encoding="utf-8",
                  errors="replace") as f:
            return "def book_account_check" in f.read()
    except OSError:
        return False


_ws_portfolio_mtime = {}


def _ws_portfolio():
    """The workspace lib/portfolio.py — re-read when the file changed since it
    was imported (更新 can replace it under this long-lived process). Called
    only inside _in_workspace (cwd + sys.path)."""
    import importlib
    mod = importlib.import_module("lib.portfolio")
    try:
        mtime = os.path.getmtime(mod.__file__)
    except (OSError, TypeError):
        return mod
    seen = _ws_portfolio_mtime.setdefault(mod.__file__, mtime)
    if mtime != seen:
        mod = importlib.reload(mod)
        _ws_portfolio_mtime[mod.__file__] = mtime
    return mod


def _read_account_guard_for_update():
    """state/venue_account.json for a read-modify-write: {} only when it does not exist yet."""
    try:
        state = atomic_file.load_json(_ACCOUNT_GUARD_PATH)
    except FileNotFoundError:
        return {}
    if not isinstance(state, dict):
        raise ValueError(f"{_ACCOUNT_GUARD_PATH} is not a JSON object")
    return state


def _mark_book_hold(venue, reason):
    """state/venue_account.json `book_hold`, so the report asks the user at once
    even while no reconciler runs; a running one re-derives the same hold on
    its next round (the key changed) and HALTs once. Raises (writes nothing) when the file is
    there but unreadable: writing a fresh dict back would drop every venue's pending /
    bind_reset / account_id."""
    state = _read_account_guard_for_update()
    held = state.get("book_hold") if isinstance(state.get("book_hold"), dict) else {}
    since = held.get("since") if held.get("venue") == venue else None
    state["book_hold"] = {"venue": venue, "reason": str(reason or "")[:300],
                          "since": since or int(_clock()), "ask": True,
                          "halted": bool(held.get("halted")) if held.get("venue") == venue else False}
    _write_atomic(_ACCOUNT_GUARD_PATH, json.dumps(state))


def _mark_bind_account_change(venue, reason):
    """A bind found another exchange account on `venue`. HALT now (source
    reconciler, its own account-changed reason) and leave `bind_reset` in the
    account-guard state: the reconciler's next check takes it exactly like an
    account change it found itself — pending trip, HALT re-sent with the
    notice (manager/reconciler._get_positions_guarded). Raises if the HALT did
    not land: the caller then leaves the book for the reconciler to reset."""
    from lib.guard import trip_halt

    trip_halt(reason, "reconciler")
    state = _read_account_guard_for_update()
    state["bind_reset"] = {"venue": venue, "at": int(_clock())}
    _write_atomic(_ACCOUNT_GUARD_PATH, json.dumps(state))


_ACCOUNT_ID_MARK = "@@BLAVE_ACCOUNT_IDS@@ "
_CHILD_SAYS = f"print({_ACCOUNT_ID_MARK!r} + json.dumps(out))\n"   # the last line of an _account_child that leaves its answer in `out`
_ACCOUNT_ID_PY = (
    "import json, sys\n"
    "from lib.portfolio import _read_account_id\n"
    "from lib.venue_wiring import read_env\n"
    "env = read_env('.env')\n"
    "out = {}\n"
    "for v in sys.argv[1:]:\n"
    "    try:\n"
    "        out[v] = list(_read_account_id(v, env))\n"
    "    except Exception as e:\n"
    "        out[v] = type(e).__name__\n"
    f"print({_ACCOUNT_ID_MARK!r} + json.dumps(out))\n"
)
_ACCOUNT_ID_TIMEOUT_S = 90


def _read_bind_account_ids(venues):
    """{venue: [id, error, transient] | exception class name}, read by the workspace interpreter
    (as _tick_one runs wait_for_bar), for the venues whose account lib this process cannot
    import. The libs need `requests`, which the cloud bridge's own venv lacks: read in-process,
    _read_account_id took the ImportError for "no account lib" and no bind on a cloud box ever
    recorded the account id. The keys stay in .env — the child reads them there, never argv."""
    r = subprocess.run([_workspace_python(), "-c", _ACCOUNT_ID_PY, *venues], cwd=WORKSPACE,
                       env=_strategy_subprocess_env(), capture_output=True, encoding="utf-8",
                       errors="replace", timeout=_ACCOUNT_ID_TIMEOUT_S, **_child_kw())
    line = next((x for x in reversed((r.stdout or "").splitlines())
                 if x.startswith(_ACCOUNT_ID_MARK)), None)
    out = json.loads(line[len(_ACCOUNT_ID_MARK):]) if line else None
    if not isinstance(out, dict):
        raise RuntimeError(f"account id read exited {r.returncode}")
    return out


def _bind_book_accounts(venue_ids):
    """After a bind: read each newly bound venue's exchange account id with the
    keys just written and record it as that venue's book account
    (lib.portfolio.book_account_check) — later key changes are then decided
    without asking. An unreadable id never refuses the bind: the key's
    fingerprint is recorded instead, or — when the key changed under an open
    book — the report asks the user (book_hold). Paper is exempt (the
    reconciler reads its ledger stamp); a venue without get_account_id
    (a custom exchange; 群益, see _restart_capital_book) records nothing. Best-effort: the keys are
    already written. Returns {venue: verdict}."""
    out = {}
    ids = sorted(v.lower() for v in venue_ids if v.upper() != "PAPER")
    if not ids or not _ws_lib_resets_by_account():
        return out
    try:
        pf = _ws_portfolio()
        from lib.venue_wiring import read_env
        env = read_env(os.path.join(WORKSPACE, ".env"))
        import importlib
        need_child = []
        for v in ids:
            try:
                importlib.import_module(f"lib.account_{venue_traits.venue_of(v)}")
            except ImportError:
                need_child.append(v)
            except Exception:
                pass  # the in-process read below reports it per venue, as before
    except Exception as e:
        _log(f"book account not recorded ({type(e).__name__})")
        return out
    read = {}
    if need_child:
        try:
            read = _read_bind_account_ids(need_child)
        except Exception as e:
            _log(f"book account not read for {'/'.join(need_child)} ({type(e).__name__}: {str(e)[:120]})")
    for v in ids:
        try:
            if v in need_child:
                acct = read.get(v)
                if not (isinstance(acct, list) and len(acct) == 3):
                    raise RuntimeError(f"account id read: {str(acct)[:80]}")
                acct = tuple(acct)
            else:
                acct = pf._read_account_id(v, env)
            if acct[0] is None and acct[1] is None:
                continue
            rec_id = ((pf._load_ledger_seed().get("venue_account") or {}).get(v) or {}).get("id")
            if acct[0] is not None and rec_id and str(rec_id) != acct[0]:
                # another account: HALT first — nothing may trade the new account on
                # the reset book before the user's 啟動下單 — then reset
                _mark_bind_account_change(v, pf.account_changed_reason(v))
            verdict, detail = pf.book_account_check(env, v, account=acct)
        except Exception as e:
            _log(f"book account not recorded for {v} ({type(e).__name__})")
            continue
        out[v] = verdict
        if verdict == "reset":
            _leave_snapshot(v)
        if verdict == "unreadable":
            try:
                _mark_book_hold(v, detail)
            except (OSError, ValueError) as e:
                _log(f"book hold not recorded for {v} ({type(e).__name__})")
    return out


def _cmd_book_account_confirm(args):
    """The user's one-tap answer to a book hold (report `account_guard.book_hold`):
    is the key now bound on `venue` the same exchange account Blave's positions
    there were opened on? {"venue": "<id>", "same": true|false}. true keeps the
    bot's book; false starts it empty (what the bot held becomes the user's).
    Never places or cancels an order; idempotent; audited
    (lib.portfolio.book_account_confirm). Clears the hold and kicks a running
    reconciler so it re-checks now; a HALT stays for the user's 啟動下單."""
    # the account pages send {account, same} (spec §5.4 S1); the original account's id is its venue
    venue = str(args.get("account", args.get("venue")) or "").strip().lower()
    if _SCOPED_ARG_RE.fullmatch(venue):
        return _account_book_confirm(venue, args.get("same"))
    if not re.fullmatch(r"[a-z0-9]{2,20}", venue):
        raise ValueError("bad venue")
    same = args.get("same")
    if not isinstance(same, bool):
        raise ValueError("same must be true or false")
    if not _ws_lib_resets_by_account():
        raise ValueError("this workspace lib keeps no per-account book — update the workspace")
    from lib.venue_wiring import read_env
    outcome = _ws_portfolio().book_account_confirm(
        venue, same, env=read_env(os.path.join(WORKSPACE, ".env")))
    if outcome == "reset":
        _leave_snapshot()
    if outcome in ("kept", "reset"):
        try:
            state = atomic_file.load_json(_ACCOUNT_GUARD_PATH)
            hold = state.get("book_hold") if isinstance(state, dict) else None
            if isinstance(hold, dict) and hold.get("venue") == venue:
                state.pop("book_hold")
                _write_atomic(_ACCOUNT_GUARD_PATH, json.dumps(state))
        except (OSError, ValueError):
            pass
    # kicked on every outcome: a stale question the answer could not act on is
    # re-derived by the reconciler within a poll, not at the 5-minute heartbeat
    _kick_reconciler()
    _log(f"book account on {venue}: {'same' if same else 'different'} → {outcome}")
    return {"venue": venue, "same": same, "outcome": outcome}


def _kick_reconciler(account=None):
    """Touch state/execution/kick (a mtime the reconciler watches): a round
    follows within one poll instead of at the 5-minute heartbeat. Best-effort.
    `account`: that account's reconciler's (an added one's under state/accounts/<id>/)."""
    if account and _SCOPED_ARG_RE.fullmatch(account) and not os.path.isdir(os.path.join(WORKSPACE_STATE, "accounts", account)):
        return   # an added account already removed (its folder gone): never made again for a kick
    try:
        kick = os.path.join(WORKSPACE, hang_watch.p("state/execution/kick", account))
        os.makedirs(os.path.dirname(kick), exist_ok=True)
        atomic_file.touch(kick)
    except OSError:
        pass


def _write_ui_cred_manifest(lines):
    """manager/credentials.ui.json — venue ids ({"ids": [...]}) whose
    credential PAIRS this writer just put into .env — a web bind, or the chat
    bind through blave-agent's lib.venue.bind (deployment redline L2,
    spec §3.2; paper included via the same pair rule). lib/venue_wiring only
    routes ids in this manifest when it exists, so keys an agent hand-writes
    into .env never become a live venue. Best-effort but loud: on failure a
    stale manifest keeps the just-bound venue OUT of routing (fail-closed
    direction — no money moves on an unconfirmed bind)."""
    try:
        ids = sorted(i.lower() for i in _venue_cred_ids(lines))
        path = os.path.join(WORKSPACE, "manager", "credentials.ui.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with atomic_file.replacing(path) as f:
            json.dump({"ids": ids,
                       "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())},
                      f, indent=2)
    except OSError as e:
        _log(f"credentials manifest write failed: {type(e).__name__}: {e}")


def _ui_manifest_ids():
    return save_routing.manifest_ids(WORKSPACE)


def _without_routes_to(venue_ids, exchanges):
    """`exchanges` with every route to `venue_ids` emptied. A hand-edited value that is not a venue id
    (list / dict) routes nowhere: kept as it is, not blanked — the save and the start name it (BAD_ROUTE),
    a blank one would inherit the new account's venue."""
    return {k: ("" if isinstance(v, str) and v in venue_ids else v) for k, v in exchanges.items()}


def _clear_evicted_in_ui_mirror(evicted_ids):
    """Evict-side mirror update (audit P1-3): NEVER sources amounts from
    portfolio_config — that is exactly the file an agent may have tampered
    with, and copying it here would launder the tampered values into the
    authoritative mirror. Reads the EXISTING mirror, keeps its amounts, and
    only blanks exchanges values pointing at the evicted venues. No mirror =
    no first write (guard stays fail-open until the user's first 下單設定
    save); unreadable mirror = leave it alone, loudly."""
    path = os.path.join(WORKSPACE, "manager", "amounts.ui.json")
    try:
        mirror = atomic_file.load_json(path)
    except FileNotFoundError:
        return
    except (OSError, ValueError) as e:
        _log(f"ui mirror evict update failed: {type(e).__name__}: {e}")
        return
    if not isinstance(mirror, dict) or not isinstance(mirror.get("exchanges"), dict):
        return
    cleared = _without_routes_to(evicted_ids, mirror["exchanges"])
    if cleared != mirror["exchanges"]:
        _write_ui_amounts_mirror(mirror.get("amounts"), cleared,
                                 contracts=mirror.get("contracts"))


def _local_key_gates(writing, env, account=None):
    """The desktop's gates before an exchange key is written (spec desktop-multi-account-2026-12-17
    §4.3): one set for binding the machine's account and for adding one, so a venue not yet verified
    on the desktop cannot come in by either. `writing` = the venue ids (upper case, standard key names
    — an added account's keys are checked before they are renamed to <VENUE>__A<n>_…). Raises = nothing
    written. Binance's own check (_binance_bind_check), 永豐's (sinopac_service.bind_gate) and
    divert_credentials run in every mode and stay with the callers. Hyperliquid is in
    LOCAL_OPEN_VENUES only once a mode is verified (local_daemon): refused here before that. Once in, its gate is
    the callers' every-mode _hyperliquid_bind_check alone, never _local_real_key_gate: a main-wallet key must
    not reach an in-process account read before that check refuses it (hl-c-025 audit N2).
    Withdrawal permission is not gated (Wei 2026-10-15)."""
    if writing - LOCAL_OPEN_VENUES:
        raise ValueError("這一版電腦版只開放模擬交易(paper),真實交易所的綁定尚未開放")
    for vid in sorted(writing - {"PAPER", "BINANCE", HL.upper()}):
        if vid == "PRESIDENT":
            # no account read to gate on: for 統一 that read IS a login (three
            # wrong ones lock the account) — the certificate opening locally is
            president_connect.local_bind_gate(env)
        elif vid == "CAPITAL":
            # same reason as 統一: an account read is a login; only the app's bind step writes it
            capital_local.local_bind_gate(env)
        elif vid == "SINOPAC":
            pass  # sinopac_service.bind_gate: an account read is a login there too
        elif vid == "FUBON":
            pass  # fubon_service.bind_gate, likewise
        else:
            _local_real_key_gate(vid, env, account)  # raises = nothing written


def _cmd_credentials(args, _channel=False, *, _hl_commit=None):
    """Write exchange keys into the workspace .env.

    Merge for everything EXCEPT other venues' credentials: .env also holds
    the Blave data-API keys injected at first boot (clobbering those would
    take the machine's market data down with it), but a single bound trading
    venue per machine is the designed case — TW brokers included. Binding
    venue X evicts every other venue's credentials in the same write, or a
    Binance→BingX switch leaves BINANCE_* behind and puts the machine on
    venue_wiring.detect_venue's multiple-venues warning path. Evicted =
    complete credential PAIRS only ({ID}_API_KEY with an {ID}_SECRET_KEY /
    {ID}_PASSWORD / {ID}_PASSPHRASE sibling) — that shape IS the previously
    bound venue(s); singleton service keys (OPENAI_API_KEY — no secret sibling),
    venue support keys (SINOPAC_CA_PATH), user-added lines and comments all
    survive, deliberately. DATA_<SOURCE>_* lines (data-source keys) also
    survive every bind — and are refused as a payload: that prefix is never a
    venue, so writing one here would be a bind nothing can see.

    Also the chat-bind path: blave-agent's lib/venue.py loads this module
    from <base>/current and calls _in_workspace(_cmd_credentials, {"env": …})
    and reads _venue_cred_ids over .env — keep those names and shapes stable.

    A Binance payload is checked against the exchange first
    (_binance_bind_check) — in EVERY mode, so the web 連接交易所 flow and the
    desktop connect screen both go through it, since all of them end here
    (Wei 2026-09-22). Two consequences for the web path, which previously
    wrote whatever it was handed: a key with no trading permission is now
    refused, and a bind fails when Binance cannot be reached from the machine
    (fail-closed — the user retries). Everything that is not Binance (paper,
    OKX, Gate.io, Bybit, BingX, StockCoin, the TW brokers, data-source keys) is
    untouched: no call, same behaviour as before — except the desktop, where OKX,
    BingX, Bybit, Gate.io and StockCoin first pass _local_real_key_gate (an
    account read).
    Withdrawal permission is not gated anywhere (Wei 2026-10-15).

    Ack shape (`_send_ack`). Success: `result` = {"credentials": N, "binance":
    {"checked": true, "code": "OK"|"NO_IP_RESTRICT"|"FUTURES_ONLY", "ipRestrict", "spot",
    "futures"} | null (FUTURES_ONLY: /sapi refused the key and the futures account
    says it can trade — a lead portfolio's key; ipRestrict null = not readable), "book_account"?: {venue: "ok"|"reset"|"unreadable"|
    "transient"}} — `book_account` = what the bind-time account-id read decided
    for each venue's book (_bind_book_accounts; absent when nothing was read);
    `first_bind_paused`: true and `first_bind_strategies`: [names] = this machine's first real account came
    while strategies that order by themselves are scheduled, so trading was paused first (_pause_first_bind;
    both absent otherwise; an empty list = the schedule could not be read);
    `binance` is null when the payload was not a Binance
    bind, and a runtime that predates this returns the STRING "credentials=N"
    instead, which is how a caller tells "not checked here" from "checked and
    clean" (the app labels an unchecked bind honestly rather than claiming a
    verdict it never got). `ipRestrict` is reported, never enforced: a key with
    no whitelist binds, the caller only warns. Refusal: `ok:false` and `error`
    = "ValueError: <CODE>: <text>", CODE being
    TRADING_DISABLED, INCOMPLETE_PAIR, or one of binance_check.js's
    inconclusive codes (NETWORK, RATE_LIMITED, IP_OR_KEY, BAD_KEY_FORMAT,
    BAD_SECRET, CLOCK, UNKNOWN) — nothing was written in any of those cases.
    """
    env = args.get("env")
    if not isinstance(env, dict) or not env:
        raise ValueError("credentials needs an env mapping")
    for k, v in env.items():
        # ASCII-only on purpose: a Unicode-alnum key passes isalnum() but never
        # matches _CRED_ENV_RE — keys the eviction sweep can't see
        if not isinstance(k, str) or not re.fullmatch(r"[A-Za-z0-9_]+", k):
            raise ValueError("bad env key")
        # a newline in a value would smuggle extra .env lines past every check
        # here (e.g. a fresh BLAVE_API_KEY= line)
        if not isinstance(v, str) or "\n" in v or "\r" in v:
            raise ValueError("bad env value")
    # Hyperliquid binds only through its connect flow (spec hyperliquid v13 §3.8, §3.9 B): a pasted HYPERLIQUID_*
    # pair is refused here, any case, any account prefix; only hyperliquid_connect.commit's keyword-only flag passes,
    # with exactly the marker of a key pending in the store
    if _hl_commit is None and any(k.upper().startswith("HYPERLIQUID") for k in env):
        raise ValueError("USE_CONNECT_FLOW: Hyperliquid 只能從連接框的〔用錢包連接〕綁定,沒有儲存 "
                         "(Hyperliquid binds through its connect flow only — not saved)")
    if _hl_commit is not None:
        hyperliquid_connect.check_commit_env(env, _hl_commit)
    # several accounts (spec §3.6): a command naming one goes its own way; the old shape on a machine
    # with several would evict every other account and pause the whole machine — refused
    if "account" in args:
        return _cmd_account_credentials(args, env, _channel, _hl_commit=_hl_commit)
    if _multi_account():
        raise ValueError(UPDATE_APP_REFUSAL)
    writing = {m[0] for k in env if (m := _cred_match(k))}
    # the remove side refuses to drop BLAVE_*; the write side must refuse to
    # overwrite it too, or a custom exchange named "Blave" clobbers the
    # platform keys
    if writing & _CRED_KEEP_IDS:
        raise ValueError("platform credentials are not writable here")
    # 永豐: its values never travel in this command — only the connect flow's store (sinopac_service.store)
    # writes its sentinels, in every mode; any other sinopac_* line (chat bind, web plain values) is refused
    if any(k.casefold().startswith("sinopac_") for k in env):
        sinopac_service.bind_gate(env)
    # 富邦 the same, open or not (_cmd_account_credentials asks it too)
    if fubon_service.names_ours(env):
        fubon_service.bind_gate(env)
    # DATA_* ids are invisible to every venue check (_venue_cred_ids), so a
    # custom exchange the web slugs to DATA_MARKET would bind without eviction,
    # never reach the manifest, never schedule — all silently. Refuse loudly;
    # data-source keys have no business on this command either.
    if any(_is_data_cred_id(i) for i in writing):
        raise ValueError(
            "交易所名稱不能以「DATA_」開頭——這個前綴保留給資料來源金鑰,請換一個名稱再綁定 "
            "(exchange names starting with DATA_ are reserved for data-source keys — "
            "use a different name)")
    # withdrawal permission is not gated (Wei 2026-10-15)
    if _local_mode():
        _local_key_gates(writing, env)
    else:
        for vid in sorted(writing):
            _cloud_key_check(vid, env)
    # Binance permission gate, every mode. Last thing before the write and
    # nothing has been read or mutated yet, so a refusal leaves the machine
    # exactly as it was — no half-written .env, no eviction of the venue the
    # user is currently trading on, no manifest, no rebind halt.
    binance = _binance_bind_check(env) if "BINANCE" in writing else None
    if any(i.startswith(HL.upper()) for i in writing):
        _hyperliquid_bind_check(env)   # every mode, before the write: the marker's confirmation (§3.9 B N4)
    # 群益 connected already: only its own ID number, another one starts with an unbind (the desktop
    # compares in capital_local). Not connected: an earlier connection's account worker is stopped and
    # its files cleared first. After every other gate, before the first write below
    if not _local_mode():
        capital_connect.refuse_other_login(env)
    capital_restarted = "CAPITAL" in writing and _restart_capital_book()
    # 群益 on a cloud Windows box: real values → a separate Administrator-only
    # file for the 群益 order code, sentinels → .env (spec §6-B)
    env = capital_connect.divert_credentials(env, local=_local_mode())
    # 統一期貨 on a cloud Windows box: the trading password and the production
    # switch → the vault, sentinels + certificate path + production host → .env
    env = president_connect.divert_credentials(env, local=_local_mode())

    # what orders by itself here, asked before the lock (reading the schedule can take its whole timeout)
    self_ordering = (set(), False)
    if not _local_mode() and writing - {"PAPER", venue_traits.SINOPAC.upper()}:
        self_ordering = _self_ordering_strategies()
    first_paused = False

    path = os.path.join(WORKSPACE, ".env")
    with _env_lock():
        lines = []
        try:
            with open(path) as f:
                lines = f.read().splitlines()
        except FileNotFoundError:
            pass  # first bind on a fresh workspace
        except OSError as e:
            # fail-closed like _cmd_amounts: rebuilding from just this payload
            # would silently drop the BLAVE data-API keys. A retry costs nothing.
            raise RuntimeError(f".env unreadable ({type(e).__name__}) — try again")
        # nothing was ever bound here: every UI bind / unbind writes the manifest, and only an
        # unbind leaves a stop mark or a parked account — a blank routing then is the 下單設定
        # saved before any account existed (onboarding ③ before ④), never an unbind's
        first_bind = not (os.path.exists(os.path.join(WORKSPACE, "manager", "credentials.ui.json"))
                          or os.path.exists(RECONCILER_STOP_MARK)
                          or os.path.exists(PARKED_ACCOUNT_STATE) or _venue_cred_ids(lines))
        # casefold: an agent-hand-written lowercase twin of the same key must be
        # replaced, not left to coexist with the new line
        keys_cf = {k.casefold() for k in env}
        kept = [l for l in lines if l.split("=", 1)[0].strip().casefold() not in keys_cf]
        evicted_ids = set()
        # Bind = the FINAL state pairs up an id this payload touches — judged
        # on kept+payload, not the payload alone, or a two-step single-key
        # write (API_KEY now, SECRET_KEY later) completes a pair without ever
        # tripping eviction (audit B1). A pure service-key write (no pair
        # formed with its own id) still evicts nothing.
        binding = _venue_cred_ids(kept + [k + "=" for k in env]) & writing
        if binding:  # this write binds a trading venue
            evict = _venue_cred_ids(kept, skip_ids=writing)
            if evict and _hl_commit is not None:   # one bound since the commit looked: not replaced on the way
                hyperliquid_connect.admit_commit(_hl_commit, {i.lower() for i in evict} & {
                    a for a, r in _account_rows().items() if r.get("bound")}, evicting=True)
            if evict:

                def _stale_cred(line):
                    m = _cred_match(line.split("=", 1)[0].strip())
                    return bool(m) and m[0] in evict

                kept = [l for l in kept if not _stale_cred(l)]
                evicted_ids = {i.lower() for i in evict}
                # eviction == unbind for the old venue: HALT before the new keys land. The
                # reconciler re-reads .env every round, so a round between write and HALT would act on
                # the new account with the old one's routes (entries refused, closes still sent:
                # lib/venue_wiring.route_gate; an older lib trades the whole target). No HALT on disk
                # = no bind; a failed write below keeps the HALT.
                try:
                    from lib.guard import trip_halt
                    trip_halt(f"venue rebind ({'/'.join(sorted(evicted_ids))} evicted)", "web")
                    if not os.path.exists(os.path.join(WORKSPACE_STATE, "HALT")):
                        raise OSError("HALT not in the workspace")  # a cwd outside it
                except Exception as e:
                    raise RuntimeError(f"rebind halt not set ({type(e).__name__}) — "
                                       f".env unchanged, the current account stays bound") from e
        if binding - {"PAPER"} and not _local_mode():
            had = _venue_cred_ids(lines)
            if binding == {venue_traits.SINOPAC.upper()}:
                # its signing review sends a simulation order, which a pause refuses: run_finish pauses instead,
                # by this mark (a certificate or key changed meanwhile leaves it as it is)
                if venue_traits.SINOPAC.upper() not in had:
                    sinopac_service.mark_first_bind(WORKSPACE, not had)
            else:
                try:   # left by a 永豐 bind whose .env write failed: this account is the first one now
                    sinopac_service.mark_first_bind(WORKSPACE, False)
                except OSError as e:
                    _log(f"first-bind mark not removed ({type(e).__name__})")
                if not had and any(self_ordering):
                    first_paused = _pause_first_bind("/".join(sorted(i.lower() for i in binding)))
        kept += [f"{k}={env[k]}" for k in env]
        if _hl_commit is not None:   # every refusal is behind us: the pending key becomes the bound one (§3.7 ①)
            hyperliquid_connect.promote(_hl_commit, HL, env["HYPERLIQUID_API_KEY"])
        # atomic — a torn .env would strand the machine keyless. 0600 is POSIX only; Windows gets its ACL in prepare
        with atomic_file.replacing(path, perm=0o600, prepare=_env_acl) as f:
            f.write("\n".join(kept) + "\n")
        _sweep_env_temps()
    if evicted_ids:
        _leave_snapshot()
    if _hl_commit is not None:
        hyperliquid_connect.retire_old(_hl_commit, HL, env["HYPERLIQUID_API_KEY"])   # §3.7 ③
    _write_ui_cred_manifest(kept)  # final lines = the UI-confirmed bound set
    book_account = {}
    if binding:
        if capital_restarted and not evicted_ids:
            _drop_account_state({venue_traits.CAPITAL}, whole=True)   # nothing else was bound: it was that connection's
        _unpark_account_state(None if capital_restarted else _account_identity(kept))
        book_account = _bind_book_accounts(binding)
    if evicted_ids:
        # the HALT went on under the .env lock above; the evicted venue must
        # not linger as a routing target either (audit B2): empty those
        # exchanges values, same as _cmd_amounts does for unbound venues.
        # Best-effort — the keys are already
        # swapped, failing the whole command here helps nobody. Mirror FIRST,
        # then config (P2-2 write order — see _write_ui_amounts_mirror), and
        # the mirror update sources from the mirror itself, never the config
        # (P1-3 — see _clear_evicted_in_ui_mirror).
        _clear_evicted_in_ui_mirror(evicted_ids)
        if venue_traits.CAPITAL in evicted_ids:  # its sentinels are gone from .env; the vault goes too
            try:
                capital_connect.drop_vault(["capital_password"])
            except Exception as e:
                _log(f"capital vault drop failed: {type(e).__name__}")
        if venue_traits.PRESIDENT in evicted_ids:  # the vault holds its production switch
            try:
                president_connect.drop_vault()
            except Exception as e:
                _log(f"president vault drop failed: {type(e).__name__}")
        if venue_traits.SINOPAC in evicted_ids:  # its sentinels are gone: the vault and certificate go too
            try:
                sinopac_local.drop_local(None)
                sinopac_service.drop(workspace=WORKSPACE)
            except Exception as e:
                _log(f"sinopac vault drop failed: {type(e).__name__}")
        if venue_traits.FUBON in evicted_ids:
            try:
                fubon_local.drop_local(None)
                fubon_service.drop(workspace=WORKSPACE)
            except Exception as e:
                _log(f"fubon files drop failed: {type(e).__name__}")
        if HL in evicted_ids:  # its marker is gone: its key (and any pending one) leaves the store
            try:
                hyperliquid_connect.drop_account(HL)
            except Exception as e:
                _log(f"hyperliquid key drop failed: {type(e).__name__}")
        cpath = os.path.join(WORKSPACE, "manager", "portfolio_config.json")
        try:
            cfg = atomic_file.load_json(cpath)
            if isinstance(cfg, dict) and isinstance(cfg.get("exchanges"), dict):
                cleared = _without_routes_to(evicted_ids, cfg["exchanges"])
                if cleared != cfg["exchanges"]:
                    cfg["exchanges"] = cleared
                    with atomic_file.replacing(cpath) as f:  # atomic, reconciler-watched
                        json.dump(cfg, f, indent=2)
        except (OSError, ValueError) as e:
            _log(f"evicted-venue routing clear failed: {type(e).__name__}: {e}")
        # its book is never emptied here (Wei 2026-11-06, canon unbind-positions: a rebind does not
        # clear): no page says so on a bind, so a `clear_book` sent with one is ignored. 群益's is once it is
        # connected again (_restart_capital_book)
    # rebind restores the signal schedules the unbind cleared (audit: without
    # this, 解除→重綁→啟動下單 trades real money on signals frozen at unbind
    # time — the exact quiet failure scheduled_strategies() exists to surface).
    # Gated on a venue actually being bound now (pair rule): a service-key
    # write on an unbound machine must not wake the schedules back up.
    try:
        amounts = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "portfolio_config.json"),
                                        encoding="utf-8").get("amounts") or {}
        if amounts and _venue_cred_ids(kept):
            _sync_strategy_crons(set(amounts))
    except (OSError, ValueError, AttributeError):
        pass
    if first_bind and len(binding) == 1 and not evicted_ids:
        _route_first_bind()
    if venue_traits.CAPITAL in evicted_ids:   # last: it can take a minute
        capital_connect.stop_worker(["capital_password"])
    # count only — never the keys or values
    out = {"credentials": len(env), "binance": binance}
    if book_account:
        out["book_account"] = book_account
    if first_paused:
        out.update(first_bind_paused=True, first_bind_strategies=sorted(self_ordering[0]))
    return out


def _pause_first_bind(venue):
    """The first real account while strategies here order by themselves (_self_ordering_strategies): paused before
    the keys land, or the next scheduled run sends real orders before the user started anything. True = paused by
    this; False = a pause was on already (its reason stays). Raises when it did not take: the caller connects nothing."""
    halt = os.path.join(WORKSPACE_STATE, "HALT")
    if os.path.exists(halt):
        return False

    def trip():
        from lib.guard import trip_halt
        trip_halt(f"{FIRST_BIND_REASON} ({venue})", "web")
    try:
        _in_workspace(trip)   # a connect step's thread is not in the workspace, and the HALT path is relative
        if not os.path.exists(halt):
            raise OSError("HALT not in the workspace")
    except Exception as e:
        raise RuntimeError(f"first-bind pause not set ({type(e).__name__}) — nothing was connected") from e
    return True


def pause_added(svc):
    """sinopac_connect / fubon_connect.run_finish, that broker (`svc` = its service module) added beside other accounts
    (永豐 on the cloud and the desktop, 富邦 on the desktop): its worker is about to be wanted. That account alone waits
    for its own 啟動下單, whatever is scheduled (Wei 12-29). A pause it already has stays as written; the mark goes only
    once the pause is on. Raises when it did not take. The original account, alone here again: not paused."""
    try:
        acct = atomic_file.load_json(os.path.join(WORKSPACE, svc.ADDED))["account"]
    except FileNotFoundError:   # _hold_half_connected paused it between the caller's look and this one
        return
    if not _SCOPED_ARG_RE.fullmatch(acct) and not _multi_account():
        svc.mark_added(WORKSPACE, None)
        return
    try:
        if not os.path.exists(_account_halt_path(acct)):
            _trip_account_halt(acct, "added — not started yet", ACCOUNT_ADDED)
    except OSError as e:
        raise RuntimeError(f"added-account pause not set ({type(e).__name__}) — not started") from e
    svc.mark_added(WORKSPACE, None)


_ADD_PAUSED = {venue_traits.SINOPAC: sinopac_service, venue_traits.FUBON: fubon_service}   # pause_added's brokers


def pause_first_sinopac():
    """sinopac_connect.run_finish on a cloud machine, its mark there: the first real account is 永豐 and its worker
    is about to be wanted. Same rule as _cmd_credentials; the mark goes only once the pause is on. → fields for the
    step's result."""
    names, unreadable = _self_ordering_strategies()
    paused = bool(names or unreadable) and _pause_first_bind(venue_traits.SINOPAC)
    sinopac_service.mark_first_bind(WORKSPACE, False)
    return {"first_bind_paused": True, "first_bind_strategies": sorted(names)} if paused else {}


def _route_first_bind():
    """The first bind routes what the user saved before it, by making the 下單設定 save they
    would otherwise be sent back to make: same amounts (from the mirror, never the config —
    P1-3), same inheritance of the one bound venue, every refusal of that save (MARKET_VENUE,
    NOT_TXF, TYPE_B…). A refused save writes nothing and leaves the page asking for it. Rebinds
    never get here (see first_bind): an unbind's blank routing waits for the user's save.
    Not with a reconciler alive — routing would let it trade before 啟動下單."""
    try:
        mirror = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "amounts.ui.json"),
                                       encoding="utf-8")
        amounts, exchanges = mirror.get("amounts"), mirror.get("exchanges")
    except (OSError, ValueError, AttributeError):
        return
    if not isinstance(amounts, dict) or not amounts or not isinstance(exchanges, dict):
        return
    if any(exchanges.get(n) for n in amounts) or not reconciler_absent():
        return
    try:
        _cmd_amounts({"amounts": amounts})
    except Exception as e:
        # a refusal writes nothing; a raise after the save (crons, kickoff) leaves it written
        _log(f"first-bind save raised: {type(e).__name__}: {str(e)[:200]}")


# A key's exchange account id, read by the workspace interpreter from keys that are not in .env yet (the
# bind refuses SAME_ACCOUNT / ACCOUNT_ID_UNREADABLE before anything is written). The keys come on stdin,
# never argv. Then the same child shape records the book's account id under the account's own key (as its
# reconciler would: BLAVE_ACCOUNT set, lib.portfolio keys the seed by the account).
_ACCOUNT_KEY_ID_PY = (
    "import json, sys\n"
    "from lib.portfolio import _read_account_id\n"
    "req = json.loads(sys.stdin.readline())\n"
    "try:\n"
    "    out = list(_read_account_id(req['venue'], req['env']))\n"
    "except Exception as e:\n"
    "    out = type(e).__name__\n"
    f"print({_ACCOUNT_ID_MARK!r} + json.dumps(out))\n"
)
_ACCOUNT_BOOK_PY = (
    "import json, sys\n"
    "from lib.portfolio import book_account_check\n"
    "from lib.venue_wiring import read_env\n"
    "req = json.loads(sys.stdin.readline())\n"
    "try:\n"
    "    out = list(book_account_check(read_env('.env'), req['venue'], account=tuple(req['read'])))\n"
    "except Exception as e:\n"
    "    out = type(e).__name__\n"
    f"print({_ACCOUNT_ID_MARK!r} + json.dumps(out))\n"
)


def _child_bootstrap():
    """The first lines of every _account_child: the child is started with -I (no cwd, no PYTHON* variables, no user
    site on sys.path), then lib/secret_imports is run by its absolute path and its finder answers `lib` from
    <workspace>/lib only — a json.py or a lib-shadowing package in the workspace root never loads where a key is
    on stdin (Hyperliquid C audit M2; workers and the reconciler start the same way)."""
    return (f"import runpy\n_si = runpy.run_path({os.path.join(WORKSPACE, 'lib', 'secret_imports.py')!r})\n"
            f"_si['install']({WORKSPACE!r})\ndel runpy, _si\n")


def _account_child(code, stdin_doc, account=None, timeout=None):
    """Run `code` under the workspace interpreter (cwd = workspace, `python -I`, lib through secret_imports' finder)
    with `stdin_doc` as one JSON line; its marked result, or RuntimeError. `account` = BLAVE_ACCOUNT for it (that
    account's .env view)."""
    env = _strategy_subprocess_env()
    if account:
        env["BLAVE_ACCOUNT"] = account
    r = subprocess.run([_workspace_python(), "-I", "-c", _child_bootstrap() + code], cwd=WORKSPACE, env=env,
                       capture_output=True,
                       encoding="utf-8", errors="replace", timeout=timeout or _ACCOUNT_ID_TIMEOUT_S,
                       **_child_kw(input=json.dumps(stdin_doc) + "\n"))
    line = next((x for x in reversed((r.stdout or "").splitlines()) if x.startswith(_ACCOUNT_ID_MARK)), None)
    if line is None:
        raise RuntimeError(f"account child exited {r.returncode}")
    return json.loads(line[len(_ACCOUNT_ID_MARK):])


def _fixed_names(venue):
    """A TW broker: its keys keep their fixed names (`sinopac_api_key`) whichever account owns them
    (lib/accounts._fixed_names) — its worker, vault and connect flow resolve them by that name."""
    return venue_traits.has(venue_traits.venue_of(venue), "hand_wired")


def _one_per_machine(venue):
    """= lib/accounts.one_per_machine: a TW broker or paper."""
    return venue == "paper" or _fixed_names(venue)


def broker_store_args(venue, env, account=None):
    """The credentials args a TW broker's connect flow binds with (runtime/sinopac_service.store).
    `account` = the command's (api feat/multi-account-tw-api): "new" adds the broker as an account of its own
    beside whatever is bound, one account or several (coexist spec S2: Binance stays as it is); its own id
    replaces its key, and an id that is not the broker's account here is refused (ACCOUNT_MISMATCH). None
    (an app from before accounts): the bind as before on a machine with one account, UPDATE_APP on several."""
    bound = [a for a, r in _account_rows().items() if r.get("bound") and venue_traits.venue_of(a) == venue]
    if account is None:
        if _multi_account():
            raise ValueError(UPDATE_APP_REFUSAL)
        return {"env": env}
    if account == "new":
        return {"env": env, "venue": venue, "account": "new"}
    broker_account_check(venue, account, bound)
    return {"env": env, "venue": venue, "account": account}


def broker_account_check(venue, account, bound=None):
    """ACCOUNT_MISMATCH unless `account` is this machine's `venue` account — run by the desktop's connect steps
    before they stop a worker or replace a certificate (audit desktop-ma-r2 P3-2), and by broker_store_args."""
    if bound is None:
        bound = [a for a, r in _account_rows().items() if r.get("bound") and venue_traits.venue_of(a) == venue]
    if bound != [account]:
        raise ValueError(f"ACCOUNT_MISMATCH: {account} is not this machine's {venue} account"
                         f" ({bound[0] if bound else 'none bound'})")
    if _multi_account():   # = _cmd_account_credentials' own refusals, which come after the certificate is replaced
        if _accounts_lib() is None:
            raise ValueError("UPDATE_WORKSPACE: this workspace lib keeps no exchange accounts — update blave agent first")
        if not _accounts_platform_open():
            raise ValueError("SINGLE_ONLY: this machine keeps one exchange account in this version")


def broker_account_ok(value):
    """A TW broker connect step's `account` (desktop: capital_local bind, president_local cert, sinopac_local bind):
    "new" from 〔新增帳戶〕, or the broker's own account id when its keys are replaced."""
    return value == "new" or (isinstance(value, str) and bool(_ACCOUNT_ARG_RE.fullmatch(value)))


def broker_bind(venue, env, account=None):
    """Where the desktop's 群益 and 統一 connect steps bind (= sinopac_service.store's own):
    broker_store_args, then — when it names an account — the account path, as the command channel would
    (the step itself is the app's: only its main process sends it). The credentials ack's result."""
    args = broker_store_args(venue, env, account)
    if "account" in args:
        return _in_workspace(_cmd_credentials, args, _channel=True)
    return _cmd_credentials(args)


def broker_add_precheck(venue):
    """A TW broker's desktop connect step with {account:"new"}: the add's own refusals (SINGLE_ONLY, ONE_PER_MACHINE,
    OS_UNSUPPORTED, ACCOUNT_LIMIT) before the step stops a worker or replaces a certificate — refused at the bind
    instead, a second 永豐 would cost the one already here its files. Nothing bound here: the first bind, no check."""
    rows, _ = _rows_to_join(venue)
    if not any(r.get("bound") for r in rows.values()):
        return
    if _local_mode() and not _local_accounts_open():
        raise ValueError("SINGLE_ONLY: this machine keeps one exchange account in this version")
    why = _new_account_refusal(venue, rows)
    if why:
        raise ValueError(why)
    if sum(1 for r in rows.values() if r.get("bound")) >= MAX_ACCOUNTS:
        raise ValueError(f"ACCOUNT_LIMIT: {MAX_ACCOUNTS} accounts is this machine's limit")


def _new_account_refusal(venue, rows):
    """Why an account cannot be added on `venue` here, or None. SINGLE_ONLY: an exchange no account is
    added on (an agent-built one, a venue not shipped); then the workspace lib's own rule
    (lib/accounts.add_refusal: ONE_PER_MACHINE — a TW broker or paper already here; OS_UNSUPPORTED — a
    broker this OS cannot run). add_account asks it again under its lock."""
    tw = {venue_traits.CAPITAL, venue_traits.PRESIDENT, venue_traits.SINOPAC, venue_traits.FUBON}
    acc = _accounts_lib()
    if acc is None or not hasattr(acc, "add_refusal"):
        # a workspace lib from before TW brokers and paper may sit beside others (this runtime ships first):
        # crypto only, and never beside a TW broker — that lib's reconcilers would read the broker for all
        legacy = [r.get("venue") for a, r in rows.items() if r.get("bound") and not _SCOPED_ARG_RE.fullmatch(a)]
        if venue not in _ACCOUNT_VENUES or any(_fixed_names(v) for v in legacy):
            return f"SINGLE_ONLY: {venue} cannot be added here until blave agent is updated"
        return None
    if venue not in _ACCOUNT_VENUES | tw | {"paper"}:
        return f"SINGLE_ONLY: {venue} stays the only account on its machine in this version"
    code = _in_workspace(acc.add_refusal, venue)
    if not code and _one_per_machine(venue) and any(
            r.get("bound") and venue_traits.venue_of(a) == venue for a, r in rows.items()):
        # the runtime's own count: lib's accounts() does not see 群益's empty-key sentinel nor 統一's
        # president_account (spec §6.1) — a second one would overwrite the first one's fixed-name keys
        code = "ONE_PER_MACHINE"
    return f"{code}: {venue}" if code else None


HL = "hyperliquid"


# The Hyperliquid confirmation, run by the workspace interpreter: lib/account_hyperliquid.confirm_check needs lib/hl_sign
# (userRole) and lib/venue_traits (verified modes). Only the address and the marker go, on stdin, never argv.
_HL_BIND_PY = (
    "import json, sys\n"
    "req = json.loads(sys.stdin.readline())\n"
    "try:\n"
    "    from lib.account_hyperliquid import confirm_check\n"
    "    out = confirm_check(req['env'])\n"
    "except Exception as e:\n"
    "    out = 'UNKNOWN: the Hyperliquid bind check could not run (' + type(e).__name__ + ') — not saved'\n"
    f"print({_ACCOUNT_ID_MARK!r} + json.dumps(out))\n"
)
_HL_BIND_CODES = frozenset(("INCOMPLETE_PAIR", "BAD_FORMAT", "MAIN_KEY", "AGENT_MISSING", "AGENT_FOREIGN",
                            "NOT_MAIN_ACCOUNT", "NO_ACCOUNT", "MODE_UNSUPPORTED", "UNKNOWN"))


def _hyperliquid_bind_check(env):
    """Hyperliquid's bind gate, every mode, before anything is read or written — reached only on the connect flow's
    flagged commit (the public paths refuse HYPERLIQUID_* first, USE_CONNECT_FLOW). Two call points: _cmd_credentials
    (the original account) and _cmd_account_credentials (an added one). The child answers None (bind) or
    "<CODE>: <text>" (lib/account_hyperliquid.confirm_check, spec v13 §3.9 B N4: the marker's address is an API
    wallet of this main address, the main address is a main account in a verified mode). No answer, or one we cannot
    read, refuses. Raises ValueError to refuse.
    A renewal passes in any account mode, the mode being the child's last check: without a new key the account's closes
    stop with the old one. Entries still ask the mode. Hyperliquid locked here (verified_modes empty) refuses all."""
    pair = {k: v for k, v in env.items() if isinstance(k, str) and k.upper().startswith("HYPERLIQUID")}
    if len(pair) != 2 or len({k.upper() for k in pair}) != 2:
        # the same name in two cases: the child would check one value and both lines would be written (audit M1)
        raise ValueError("INCOMPLETE_PAIR: 綁定 Hyperliquid 只收主錢包地址與 API 錢包私鑰各一格,沒有儲存 "
                         "(a Hyperliquid bind takes the address and the API wallet key once each — not saved)")
    try:
        out = _account_child(_HL_BIND_PY, {"env": pair})
    except Exception as e:
        raise ValueError(f"UNKNOWN: the Hyperliquid bind check did not answer ({type(e).__name__}) — not saved") from None
    if out is None:
        return None
    if isinstance(out, str) and out.startswith("MODE_UNSUPPORTED: ") and venue_traits.verified_modes(HL):
        named = {k.upper(): v for k, v in pair.items()}
        if hyperliquid_connect.renews(named.get("HYPERLIQUID_SECRET_KEY"), named.get("HYPERLIQUID_API_KEY")):
            return None
    if isinstance(out, str) and out.split(":", 1)[0] in _HL_BIND_CODES and ": " in out:
        raise ValueError(out[:400])
    raise ValueError("UNKNOWN: the Hyperliquid bind check's answer could not be read — not saved")


def _same_account_peer(venue, kind, uid, key, others, self_id):
    """The account the refused key or uid is already bound as (lib/accounts.bind_refusal's rule)."""
    for a, o in sorted(others.items()):
        if a == self_id or venue_traits.venue_of(a) != venue:
            continue
        if key and o.get("key") and (str(o["key"]).lower() == str(key).lower() if venue == HL
                                     else str(o["key"]) == str(key)):   # = lib/accounts.same_key
            return a
    for a, o in sorted(others.items()):
        if a == self_id or venue_traits.venue_of(a) != venue or kind == "lead":
            continue
        if (o.get("kind") or "normal") == "normal" and o.get("uid") is not None and str(o["uid"]) == str(uid):
            return a
    return None


def _keys_landed(lines_in):
    """Any of these names in .env now (read again: a failure after the replace leaves them there, and then
    the account stays listed and paused, as written). Unreadable counts as landed — nothing is undone."""
    try:
        with open(os.path.join(WORKSPACE, ".env")) as f:
            have = {l.split("=", 1)[0].strip().casefold() for l in f.read().splitlines() if "=" in l}
    except OSError:
        return True
    return any(k.casefold() in have for k in lines_in)


def _write_account_env(lines_in, before=None):
    """These lines replace their names in .env (nothing else moves); the new lines returned. Raises with
    .env as it was. `before()` runs under the lock right before the write (Hyperliquid's promote, 永豐's mark)."""
    path = os.path.join(WORKSPACE, ".env")
    with _env_lock():
        try:
            with open(path) as f:
                lines = f.read().splitlines()
        except OSError as e:
            raise RuntimeError(f".env unreadable ({type(e).__name__}) — try again")
        keys_cf = {k.casefold() for k in lines_in}
        kept = [l for l in lines if l.split("=", 1)[0].strip().casefold() not in keys_cf]
        kept += [f"{k}={v}" for k, v in lines_in.items()]
        if before is not None:
            before()
        with atomic_file.replacing(path, perm=0o600, prepare=_env_acl) as f:
            f.write("\n".join(kept) + "\n")
        _sweep_env_temps()
    return kept


def _accounts_platform_open():
    """One reconciler per account here: the Linux cloud, and the desktop whose daemon runs one per account with the
    handshake holding (spec desktop-multi-account §4.3); a Windows cloud machine keeps one (NSSM, §1)."""
    if _local_mode():
        return _local_accounts_open()
    return platform.system() != "Windows"


def _local_accounts_open():
    """The desktop may add an account: its daemon runs one reconciler per account (LOCAL_ACCOUNTS_READY) and the
    handshake holds now (the host's takes_accounts: ACCOUNTS_CAPS and a workspace lib at the desktop's level) —
    one added without it would only sit paused under the legacy plan (spec §5.2)."""
    takes = getattr(_LOCAL_HOST, "takes_accounts", None)
    return bool(LOCAL_ACCOUNTS_READY and callable(takes) and takes())


def _cmd_account_credentials(args, env, channel, *, _hl_commit=None):
    """credentials {venue, env (standard names), account: "new" | <id>, name?, kind?} (spec §3.6, §3.7).

    "new": the next id (lib/accounts.add_account) on this venue, its keys under that id in .env; no pause
    (Wei 12-21; 永豐 and 富邦 get one at their flow's last step, pause_added): it trades once the
    user gives it an amount (no `allocations` cell = no member there, lib/portfolio.account_config); no other
    account is touched, no machine HALT. A machine with no account at all binds as before (the original account). <id>: only that account's keys are replaced, nothing evicted.
    Refused, with .env, the manifest and accounts.json untouched: SINGLE_ONLY (_new_account_refusal; a Windows
    cloud machine; the desktop without _local_accounts_open),
    ACCOUNT_LIMIT, SAME_ACCOUNT: <id> (its key, or a normal account's uid, is that account's),
    ACCOUNT_ID_UNREADABLE (a normal account whose uid did not read), NO_ACCOUNT (no such id here — an id
    is never made from this command), and the bind's own (Binance's permission check; on the desktop
    _local_key_gates, the same as its own bind — a venue not open there, a key the venue refused). An added account
    and an added one's keys come only through the command channel (dispatch); lib.venue.bind reaches
    the original account only.
    Ack: {"credentials": n, "binance", "account": <id>, "book_account"?: {<id>: verdict}}.
    Hyperliquid: only hyperliquid_connect.commit's keyword-only `_hl_commit` (= _cmd_credentials')."""
    if _hl_commit is None and any(k.upper().startswith("HYPERLIQUID") for k in env):
        raise ValueError("USE_CONNECT_FLOW: Hyperliquid 只能從連接框的〔用錢包連接〕綁定,沒有儲存 "
                         "(Hyperliquid binds through its connect flow only — not saved)")
    if _hl_commit is not None:
        hyperliquid_connect.check_commit_env(env, _hl_commit)
    if fubon_service.names_ours(env):   # before the venue is known to be a broker here: its gate shut, `fixed` is False
        fubon_service.bind_gate(env)
    account = args.get("account")
    if account != "new":
        _account_arg(account)
        # an id is never made here: one this machine does not have is refused before anything else
        if account not in _account_rows() or not _account_rows()[account].get("bound"):
            raise ValueError(f"NO_ACCOUNT: {account} is not an account on this machine — add it as a new one")
    if account != "new" and not _multi_account():
        # one account here: replacing its key is the bind as before (its own venue's names only)
        if any((m := _cred_match(k)) is None or m[0] != venue_traits.venue_of(account).upper() for k in env):
            raise ValueError("bad venue")
        out = _cmd_credentials({"env": env}, _hl_commit=_hl_commit)
        return {**out, "account": account} if isinstance(out, dict) else out
    if (account == "new" or _SCOPED_ARG_RE.fullmatch(account)) and not channel:
        raise ValueError("an exchange account is added (or an added one's keys replaced) only on the "
                         "自動下單 page — not from chat or a script")
    acc = _accounts_lib()
    if acc is None:
        raise ValueError("UPDATE_WORKSPACE: this workspace lib keeps no exchange accounts — update blave agent first")
    venue = str(args.get("venue") or (venue_traits.venue_of(account) if account != "new" else "")).lower()
    if not re.fullmatch(r"[a-z0-9]{2,20}", venue) or (account != "new" and venue_traits.venue_of(account) != venue):
        raise ValueError("bad venue")
    up = venue.upper()
    fixed = _fixed_names(venue)
    if fixed:   # its values come only from its own connect flow (sinopac_service.store), every mode
        if any(not k.casefold().startswith(venue + "_") for k in env):
            raise ValueError(f"credentials for {venue} take its own key names only")
        if venue == venue_traits.SINOPAC:
            sinopac_service.bind_gate(env)
    elif any((m := _cred_match(k)) is None or m[0] != up for k in env):
        raise ValueError(f"credentials for {venue} take its own key names only ({up}_API_KEY …)")
    kind = args.get("kind") or "normal"
    if kind not in ("normal", "lead"):
        raise ValueError("bad kind")
    rows, half = _rows_to_join(venue) if account == "new" else (_account_rows(), None)
    if account == "new" and not any(r.get("bound") for r in rows.values()):
        # nothing bound here: the first bind is the original account, as before (spec §3.1), every platform
        out = _cmd_credentials({"env": env}, _hl_commit=_hl_commit)
        return {**out, "account": venue} if isinstance(out, dict) else out
    if account == "new" and _hl_commit is not None and hyperliquid_connect.admit_commit(
            _hl_commit, {a for a, r in rows.items() if r.get("bound")}):
        # it takes the paper account's place: the bind that evicts, as any other change of exchange
        out = _cmd_credentials({"env": env}, _hl_commit=_hl_commit)
        return {**out, "account": venue} if isinstance(out, dict) else out
    if not _accounts_platform_open():
        raise ValueError("SINGLE_ONLY: this machine keeps one exchange account in this version")
    if account == "new":
        why = _new_account_refusal(venue, rows)
        if why:
            raise ValueError(why)
        if sum(1 for r in rows.values() if r.get("bound")) >= MAX_ACCOUNTS:
            raise ValueError(f"ACCOUNT_LIMIT: {MAX_ACCOUNTS} accounts is this machine's limit")
        if "name" in args:
            try:
                _in_workspace(acc.clean_name, args.get("name"), rows)
            except ValueError as e:
                raise ValueError(f"BAD_NAME: {e}") from None
    else:
        kind = rows[account].get("kind") or "normal"
    if not _venue_cred_ids([k + "=" for k in env]) & {up}:
        raise ValueError(f"INCOMPLETE_PAIR: {venue} needs its key and secret together — not saved")
    if _local_mode():
        # the desktop's bind gates, on the standard names before they become <VENUE>__A<n>_… (spec §4.3): a new
        # account and an added one's new key pass the same ones as the machine's own bind
        _local_key_gates({up}, env, account)
    else:
        _cloud_key_check(up, env, account)
    binance = _binance_bind_check(env) if venue == "binance" else None
    if venue == HL:
        _hyperliquid_bind_check(env)   # before any read or write: an added account refuses a main-wallet key too
    others, code = {}, None
    if _one_per_machine(venue):
        # one per machine (ONE_PER_MACHINE above): no other account of it to tell apart — and a TW
        # broker's account read is a login, never made from here
        read = [None, None, False]
    else:
        read = _account_child(_ACCOUNT_KEY_ID_PY, {"venue": venue, "env": env})
        if not (isinstance(read, list) and len(read) == 3):
            read = [None, f"account id read: {str(read)[:80]}", False]
        others = _in_workspace(acc.bind_others)
        probe = account if account != "new" else f"{venue}__a0"   # no account is ever a0: next_seq starts at 2
        code = _in_workspace(acc.bind_refusal, probe, kind, read[0], env.get(f"{up}_API_KEY"), others)
    if code == "SAME_ACCOUNT":
        peer = _same_account_peer(venue, kind, read[0], env.get(f"{up}_API_KEY"), others, probe)
        raise ValueError(f"SAME_ACCOUNT: {peer} — this exchange account is bound here already" if peer
                         else "SAME_ACCOUNT: this exchange account is bound here already")
    if code:
        raise ValueError(f"{code}: the exchange account id did not read ({read[1] or 'no id'}) — not saved")
    if _local_mode():   # = _cmd_credentials: on the desktop both hand the env back as it is (no vault there)
        env = capital_connect.divert_credentials(env, local=True)
        env = president_connect.divert_credentials(env, local=True)
    new = account == "new"
    if new:
        if venue == venue_traits.CAPITAL:
            _restart_capital_book(beside=True)
        try:
            account = _in_workspace(acc.add_account, venue, args.get("name"), kind)
        except getattr(acc, "AccountRefused", ()) as e:   # its rule under the list's lock
            raise ValueError(f"{e.code}: {venue}") from None
        except ValueError as e:
            raise ValueError(f"BAD_NAME: {e}") from None
    else:
        rec = (others.get(account) or {}).get("uid")
        if read[0] is not None and rec not in (None, "") and str(rec) != str(read[0]):
            # another exchange account under this id: paused before the key lands, its book restarts
            # below (book_account_check 'reset') — nothing trades the new account on it before 啟動
            _trip_account_halt(account, f"{account}: the new key opens another exchange account — its "
                                        "positions start empty; start it again to trade", "reconciler", keep=True)
    prefix = account.upper() if _SCOPED_ARG_RE.fullmatch(account) else up
    lines_in = dict(env) if fixed else {f"{prefix}{k[len(up):]}": v for k, v in env.items()}
    before = None
    if _hl_commit is not None:   # every refusal is behind us: the pending key becomes the bound one (§3.7 ①)
        before = functools.partial(hyperliquid_connect.promote, _hl_commit, account, env["HYPERLIQUID_API_KEY"])
    elif new and venue in _ADD_PAUSED:
        # paused at the last step, not here: 永豐's signing review sends a simulation order
        before = functools.partial(_ADD_PAUSED[venue].mark_added, WORKSPACE, account)
    if half:
        before = functools.partial(_hold_half_connected, half, before)
    try:
        kept = _write_account_env(lines_in, before)
    except BaseException:
        if new and not _keys_landed(lines_in):
            # no keys landed: the listed row goes too — a retry starts clean (same name)
            _in_workspace(getattr(acc, "remove_account", lambda a: None), account)
            if venue in _ADD_PAUSED:
                _ADD_PAUSED[venue].mark_added(WORKSPACE, None)
            if half:
                _ADD_PAUSED[half].mark_added(WORKSPACE, None)
                _clear_account_halt(half, "web")
        raise
    added = new
    if added:
        try:   # its state folder: _kick_reconciler skips an account without one (taken for a removed account)
            os.makedirs(os.path.join(WORKSPACE_STATE, "accounts", account), exist_ok=True)
        except OSError as e:
            _log(f"state folder not made for {account} ({type(e).__name__})")
    if _hl_commit is not None:
        hyperliquid_connect.retire_old(_hl_commit, account, env["HYPERLIQUID_API_KEY"])   # §3.7 ③
    _write_ui_cred_manifest(kept)
    out = {"credentials": len(env), "binance": binance, "account": account}
    try:   # as its reconciler would (BLAVE_ACCOUNT): its own book and seed record, the legacy one's too
        # (not a TW broker's: its account read is a login — its reconciler records it)
        verdict = None if fixed else _account_child(_ACCOUNT_BOOK_PY, {"venue": venue, "read": read}, account=account)
        verdict = verdict[0] if isinstance(verdict, list) and verdict else None
        if verdict:
            out["book_account"] = {account: verdict}
        if verdict == "reset":
            _leave_snapshot(account)
    except Exception as e:
        _log(f"book account not recorded for {account} ({type(e).__name__})")
    _kick_reconciler()
    if account != venue:
        _kick_reconciler(account)   # its own reconciler watches its own kick file
    plan = getattr(_LOCAL_HOST, "kick_plan", None) if _local_mode() else None
    if callable(plan):
        plan()   # a deferred connect step's add: the daemon planned at its dispatch, before the account existed
    elif added and not _local_mode():   # the desktop daemon plans on kick_plan alone
        _request_replan()
    return out


def _request_replan():
    """The Linux cloud's watchdog (manager/start_reconciler.sh) plans at once when this file is there, not at its
    next minute: an added account's reconciler starts within seconds. Best-effort: the minute's plan still comes."""
    try:
        atomic_file.touch(ACCOUNTS_REPLAN_PATH)
    except OSError as e:
        _log(f"replan not requested ({type(e).__name__})")


# ── strategy signal-refresh scheduling(選到就跑,2026-08-03 拍板)────────────
# Picked into the 下單設定 table = its signal must stay fresh (the 目標部位
# column is live data), funded or not. Signal runs are read-only — orders are
# the reconciler's alone — so scheduling early is free.
#
# Type A/C (has INTERVAL/fetch_data — see references/deployment.md) are
# scheduled by the in-process wait_for_bar loop below (_scheduler_loop), not
# crontab/schtasks: this thread is already a long-lived daemon, so there is
# no reason to have it shell out to the OS scheduler to remind itself to wake
# up once a minute — see blave-agent/manager/wait_for_bar.py's own
# docstring for why a fixed "run N minutes after the hour" cron guesses
# wrong. Type B strategies have no INTERVAL/fetch_data contract to poll a bar
# against (references/deployment.md), so they keep the plain fixed-cadence
# crontab/schtasks path unchanged below.

_CRON_TAG = "# blave-web"  # marks the lines this handler owns
# Guards every crontab read-modify-write below (_sync_strategy_crons,
# _purge_strategy_schedules, _migrate_legacy_ac_crons) — `crontab -l` then
# `crontab -` is a classic read/replace race, and with the scheduler thread
# now able to run the migration sweep independently of the dispatch thread's
# own syncs, two writers hitting this in the same window is a real
# possibility (not hypothetical — see _run_scheduler_cycle's transition
# handling), where the second write silently clobbers the first's.
_cron_lock = threading.Lock()
_INTERVAL_RE = re.compile(r'^\s*INTERVAL\s*=\s*["\']([^"\']+)["\']', re.M)
# Value-format validator — byte-for-byte the SAME pattern as
# wait_for_bar.py:185 (`_INTERVAL_RE = re.compile(r"^(\d+)(min|m|h|d|w)$")`)
# and healthcheck.py:105, matched with fullmatch and NO .strip()/.lower()
# relaxation (wait_for_bar.py's own _interval_to_timedelta doesn't relax
# either — it matches the raw INTERVAL attribute as-is). This is deliberately
# stricter than "just non-empty": _strategy_has_interval below used to accept
# any non-empty quoted value as Type A/C, so a strategy with a malformed
# INTERVAL (e.g. "hourly", "5Min", trailing whitespace) got migrated off its
# working Type B crontab and handed to wait_for_bar.py, whose own
# _interval_to_timedelta then raises ValueError on that exact value — caught
# by its top-level except → _alert_wrapper_error (6h cooldown) — and the
# strategy never runs again, with the reconciler silently holding any funded
# position (code-auditor finding, 2026-08-19). An unparseable value is
# therefore never Type A/C — Type B (old crontab) at least still runs.
_INTERVAL_VALUE_RE = re.compile(r"^(\d+)(min|m|h|d|w)$")
# Unit spellings must match blave-agent/manager/wait_for_bar.py's
# _INTERVAL_RE/_UNIT_TO_KW and manager/healthcheck.py's _UNIT_TO_MINUTES —
# three copies now (see those files' own comments on this); change all three
# together or they silently disagree on cadence.
_UNIT_TO_MINUTES = {"min": 1, "m": 1, "h": 60, "d": 1440, "w": 10080}


def _strategy_source(name):
    """strategies/<name>/strategy.py's text, or None — the single file read
    every INTERVAL-sniffing helper below shares (cadence, type split,
    healthcheck registration)."""
    try:
        with open(os.path.join(WORKSPACE, "strategies", name, "strategy.py"),
                  encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _wait_for_bar_available():
    """True once this workspace has pulled blave-agent's manager/wait_for_bar.py
    (a2ced19+) — NOT every machine has, at any given moment: workspaces update
    independently of this runtime, on their own cadence. Gates the whole A/C
    split below: without this, a runtime update landing before a given
    workspace's own update would classify a strategy as Type A/C, migrate away
    its working Type B crontab line, then every scheduler tick fails with
    FileNotFoundError — silently freezing that strategy's signal fleet-wide
    until the workspace catches up. Until the file exists, EVERY strategy is
    treated as Type B (old crontab/schtasks behavior, unchanged) — never
    partially-migrated."""
    return os.path.isfile(os.path.join(WORKSPACE, "manager", "wait_for_bar.py"))


def _strategy_has_interval(name):
    """True = Type A/C (wait_for_bar-scheduled in-process), False = Type B
    (no INTERVAL/fetch_data contract — stays on crontab/schtasks). Always
    False if this workspace doesn't have wait_for_bar.py yet — see
    _wait_for_bar_available. Also False if INTERVAL is present but its VALUE
    doesn't pass _INTERVAL_VALUE_RE — see that constant's comment for why
    "present" alone is not enough."""
    if not _wait_for_bar_available():
        return False
    src = _strategy_source(name)
    if not src:
        return False
    m = _INTERVAL_RE.search(src)
    return bool(m and _INTERVAL_VALUE_RE.fullmatch(m.group(1)))


def _strategy_interval_minutes(name):
    """Declared INTERVAL in minutes, for state/deployments.json's
    expect_every_minutes (manager/healthcheck.py's staleness threshold).
    1440 (guess long, like healthcheck.py's own fallback) if unparseable —
    a late alert beats a false one. Only ever called for names
    _strategy_has_interval already accepted, so the fullmatch here always
    succeeds in practice — kept as an explicit check anyway rather than
    trusting that invariant silently."""
    src = _strategy_source(name)
    m = _INTERVAL_RE.search(src) if src else None
    if not m:
        return 1440
    mu = _INTERVAL_VALUE_RE.fullmatch(m.group(1))
    if not mu:
        return 1440
    return max(int(mu.group(1)) * _UNIT_TO_MINUTES[mu.group(2)], 1)


def _split_by_type(names):
    """{name} → (type_ac, type_b) — the only place this classification
    happens; every cron/scheduler sync below calls this instead of
    re-deriving it, so the split can't drift between call sites."""
    names = set(names)
    ac = {n for n in names if _strategy_has_interval(n)}
    return ac, names - ac


FIRST_BIND_REASON = "first bind with self-ordering schedules"   # the pages and lib know this pause by "first bind"


def _strategy_cron_res(name):
    """The crontab forms that run a strategy's file itself (`name` = a pattern): run_strategy.sh <name>, and the
    direct strategies/<name>/strategy.py form deployment.md forbids but agents have written anyway."""
    return (re.compile(r"""run_strategy\.sh["']?\s+["']?(%s)(?=["'\s;&|]|$)""" % name),
            re.compile(r"strategies[/\\](%s)[/\\]strategy\.py" % name))


def _self_ordering_strategies():
    """→ (names, unreadable): the strategies that run on a schedule of their own, outside wait_for_bar.py, and may
    order by themselves without 啟動下單 — anyone's schedule lines, tagged or not, and the Type B ones in the
    portfolio at any amount (an unbind drops their lines and the next bind writes them back). unreadable = the
    schedule or the portfolio did not read: there may be more. The desktop schedules no Type B and its crontab is
    the user's own: never read there. Also lib/halt_release's list — keep the name and shape."""
    names, unreadable = set(), False
    for doc in ("portfolio_config.json", "amounts.ui.json"):   # the first bind routes the second (_route_first_bind)
        try:
            names |= _split_by_type(atomic_file.load_json(os.path.join(WORKSPACE, "manager", doc),
                                                          encoding="utf-8").get("amounts") or {})[1]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError, TypeError):
            unreadable = True
    if _local_mode():
        return names, unreadable
    try:
        if platform.system() == "Windows":
            out = subprocess.run(["schtasks", "/query", "/fo", "csv", "/nh"], capture_output=True, text=True,
                                 errors="replace", timeout=30, **_child_kw())
            tasks = [l.split('","')[0].strip('"').rsplit("\\", 1)[-1] for l in (out.stdout or "").splitlines()]
            names |= {t[len(p):] for t in tasks for p in ("blaveclaw-strategy-", _WIN_TASK_PREFIX) if t.startswith(p)}
            return names, unreadable or out.returncode != 0
        out = subprocess.run(["crontab", "-l"], capture_output=True, text=True, errors="replace", timeout=10,
                             **_child_kw())
    except (OSError, subprocess.SubprocessError) as e:
        _log(f"schedule not read ({type(e).__name__})")
        return names, True
    if out.returncode != 0:
        return names, unreadable or "no crontab" not in (out.stderr or "").lower()
    for line in out.stdout.splitlines():
        if not line.lstrip().startswith("#"):
            names |= {m for r in _strategy_cron_res(r"""[^\s"'/\\;&|]+""") for m in r.findall(line)}
    return names, unreadable


def _strategy_cadence(name):
    """Cron cadence from the strategy's declared INTERVAL (default 1h).
    Sub-hour intervals poll at their own pace (capped at 30m); ≥1h all poll
    hourly at :05 — re-running an unchanged signal is idempotent and cheap.
    Only ever called for Type B names now — see _split_by_type, the single
    gate that keeps Type A/C off this path entirely."""
    try:
        # utf-8 explicit: Windows opens with the locale codepage and agent
        # strategies carry Chinese comments — a UnicodeDecodeError here is not
        # OSError and would poison the whole sync (audit)
        with open(os.path.join(WORKSPACE, "strategies", name, "strategy.py"),
                  encoding="utf-8", errors="replace") as f:
            m = _INTERVAL_RE.search(f.read())
        iv = (m.group(1) if m else "1h").lower()
    except OSError:
        iv = "1h"
    mm = re.match(r"(\d+)\s*m", iv)
    if mm:
        return f"*/{max(1, min(30, int(mm.group(1))))} * * * *"
    return "5 * * * *"


_WIN_TASK_PREFIX = "blave-web-strategy-"
_NAME_OK_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _win_cadence(name):
    """schtasks schedule flags from the strategy's INTERVAL — mirrors
    _strategy_cadence (sub-hour at its own pace capped 30m; ≥1h hourly)."""
    try:
        with open(os.path.join(WORKSPACE, "strategies", name, "strategy.py"),
                  encoding="utf-8", errors="replace") as f:
            m = _INTERVAL_RE.search(f.read())
        iv = (m.group(1) if m else "1h").lower()
    except OSError:
        iv = "1h"
    mm = re.match(r"(\d+)\s*m", iv)
    if mm:
        return ["/sc", "minute", "/mo", str(max(1, min(30, int(mm.group(1)))))]
    return ["/sc", "hourly", "/mo", "1", "/st", "00:05"]


def _sync_strategy_tasks_windows(names):
    """schtasks twin of the tagged cron lines — the task-name prefix is the
    ownership marker (only our own tasks are created/deleted; agent-made
    blaveclaw-strategy-* tasks are none of our business). Runs as SYSTEM like
    every provision task; output appends to the strategy's own log so a crash
    is at least findable (Windows has no run_strategy.sh alert wrapper yet).
    _cron_lock-guarded like the crontab twin — _migrate_legacy_ac_crons's own
    Windows branch touches the same _WIN_TASK_PREFIX namespace from the
    scheduler thread, and a query-then-act sequence here is exactly the kind
    of read-modify-write that lock exists to serialize."""
    try:
        with _cron_lock:
            out = subprocess.run(["schtasks", "/query", "/fo", "csv", "/nh"],
                                 capture_output=True, text=True, errors="replace",
                                 timeout=30, **_child_kw())
            existing = set()
            for line in (out.stdout or "").splitlines():
                tn = line.split('","')[0].strip('"').lstrip("\\")
                if tn.startswith(_WIN_TASK_PREFIX):
                    existing.add(tn[len(_WIN_TASK_PREFIX):])
            wanted = {n for n in names if _NAME_OK_RE.fullmatch(n)}
            for n in sorted(set(names) - wanted):
                _log(f"task sync: skipping unsafe strategy name {n!r}")
            for n in sorted(existing - wanted):
                r = subprocess.run(["schtasks", "/delete", "/tn", _WIN_TASK_PREFIX + n, "/f"],
                                   capture_output=True, text=True, errors="replace",
                                   timeout=30, **_child_kw())
                if r.returncode != 0:  # a survivor keeps refreshing signals unseen
                    _log(f"task sync: delete {n} failed: "
                         f"{(r.stderr or r.stdout or '').strip()[:120]}")
            for n in sorted(wanted):
                tr = (f'cmd /c cd /d "{WORKSPACE}" && set BLAVE_MODE=live&& '
                      f"python strategies\\{n}\\strategy.py >> strategies\\{n}\\strategy.log 2>&1")
                cadence = _win_cadence(n)
                r = subprocess.run(["schtasks", "/create", "/tn", _WIN_TASK_PREFIX + n,
                                    "/tr", tr, "/ru", "SYSTEM", "/f"] + cadence,
                                   capture_output=True, text=True, errors="replace",
                                   timeout=30, **_child_kw())
                if r.returncode != 0:
                    _log(f"task sync: create {n} failed: "
                         f"{(r.stderr or r.stdout or '').strip()[:120]}")
                elif n not in existing and cadence[1] == "hourly":
                    # first run NOW — hourly tasks (/st 00:05) otherwise wait up to
                    # an hour for their first signal while the web's optimistic
                    # light gives up after 5 min. Minute-cadence tasks fire on
                    # their own within ≤30m AND may fire immediately on create —
                    # kicking those too can race two writers into state.json,
                    # which lib/execute writes non-atomically (audit B1)
                    subprocess.run(["schtasks", "/run", "/tn", _WIN_TASK_PREFIX + n],
                                   capture_output=True, timeout=30, **_child_kw())
            _log(f"task sync: {len(wanted)} strategy task(s)")
    except Exception as e:
        _log(f"task sync failed: {type(e).__name__}: {e}")


def _sync_strategy_crons(names):
    """One tagged cron line per picked Type B strategy; drop tagged lines for
    strategies no longer picked. Only lines carrying _CRON_TAG are touched —
    agent-/user-made entries are none of our business. BLAVE_MODE=live makes
    the runner refresh signals even while the file's MODE says backtest.
    Best-effort: a cron failure must not fail the amounts write. Windows uses
    the schtasks twin (audit L6 — before it, web-picked strategies simply
    never ran on Windows machines).

    Type A/C strategies get NO crontab/schtasks entry at all — the
    in-process scheduler (_scheduler_loop) picks them up by re-reading
    portfolio_config.json's `amounts` itself on its own cadence; this
    function only wakes it early so a freshly-picked one doesn't wait for
    the next cycle (mirrors the Type B kickoff Popen in _cmd_amounts)."""
    ac, b = _split_by_type(names)
    if ac:
        _scheduler_wake.set()
    if _local_mode():
        if b:  # _cmd_amounts refuses these up front; this is the other callers
            _log(f"local mode: {len(b)} type B name(s) left unscheduled")
        return
    if platform.system() == "Windows":
        _sync_strategy_tasks_windows(b)
        return
    try:
        with _cron_lock:
            out = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10,
                                 **_child_kw())
            lines = out.stdout.splitlines() if out.returncode == 0 else []
            kept = [l for l in lines if _CRON_TAG not in l]
            for n in sorted(b):
                kept.append(
                    f"{_strategy_cadence(n)} cd {WORKSPACE} && "
                    f"BLAVE_MODE=live bash manager/run_strategy.sh {n} {_CRON_TAG}"
                )
            subprocess.run(["crontab", "-"], input="\n".join(kept) + "\n",
                           text=True, timeout=10, check=True)
        _log(f"cron sync: {len(b)} type B line(s) (+{len(ac)} type A/C via in-process scheduler)")
    except Exception as e:
        _log(f"cron sync failed: {type(e).__name__}: {e}")


# ── Type A/C in-process scheduler ───────────────────────────────────────────
# Replaces "N * * * * wait_for_bar.py <name>" crontab entries with a plain
# while-loop on this thread: command_listener is already a long-lived daemon
# thread (see module docstring), so there is no reason for it to write itself
# a system-cron reminder instead of just looping — the scheduling/timing logic
# lives here, in-process, exactly per the 定案方案.
#
# What does NOT live here: wait_for_bar.py's own freshness-check code
# (_tick/_check_freshness). Each tick below shells out to the unmodified CLI
# entrypoint (`python3 manager/wait_for_bar.py <name>`, PATH-resolved
# interpreter) instead of importing it — confirmed on a real machine while
# building this: /opt/blave-agent/venv (this runtime's own environment, ships
# via this repo's publish.py) carries only the Claude Agent SDK's own
# dependencies, not pandas/pyarrow/numpy/etc — those live in the system
# python strategies already run under (same one run_strategy.sh/cron always
# used). Importing wait_for_bar.py in-process would mean _check_freshness's
# `fetch_data()` call executing INSIDE this runtime's process with none of a
# strategy's actual dependencies available — every real strategy would
# ModuleNotFoundError immediately. This isn't a workaround for that gap: it's
# the same boundary _execution_engine_ready() elsewhere in this file already
# documents for a different command ("String probe, never an import —
# importing runs workspace code inside the listener"), applied consistently
# here too. Subprocess dispatch still gets everything the 定案方案 asked
# for — no crontab writes, no guessed cadence, in-process timing + wake +
# migration, per-strategy parallelism — plus process isolation the in-process
# design would not have had (a broken strategy.py can't take this process
# down with it).

SCHEDULER_INTERVAL_SECONDS = 60  # matches wait_for_bar.py's own cron cadence
# Cycles fire at :05 of every minute by the wall clock. A fixed 60 s wait after the cycle's own
# work drifted ~1.7 s a minute, so the start walked through the whole minute; started in its
# last ~15 s, wait_for_bar judged bar M-1 while the strategy fetched after M closed and computed
# M — M-1 was never computed as the latest bar (5% of 1m bars on the 10-22 Windows run). Not at
# :00: a fetch in the first seconds can find bar M-1 not served yet (fewer ticks ran at :01–:02
# than at :03+ on that run). BLAVE_SCHEDULER_PHASE=off restores the fixed 60 s wait; <n> (0–14)
# moves the phase.
SCHEDULER_PHASE_SECONDS = 5
PHASE_ENV = "BLAVE_SCHEDULER_PHASE"
# A fixed phase turns a feed that is always later than it into a strategy that never computes:
# a <5m tick not-ready at :05 is judged again next minute against the NEXT bar. So those
# strategies get another look at :20 and :35 (phase + these) — only the ones whose wait_for_bar
# state went not-ready this minute; the rest are not started at all.
SCHEDULER_RETRY_OFFSETS = (15, 30)
# Generous: fetch_data() can legitimately take minutes (wait_for_bar.py's own
# cost-note docstring) on top of the strategy run's own 1200s budget inside
# it (wait_for_bar.py trims that budget to what the probe left of this one,
# its TICK_BUDGET_SECONDS). Matches wait_for_bar.py's LOCK_STALE_SECONDS, so
# by the time this would actually fire, that file's own stale-lock recovery
# is already the active safety net, not this timeout.
SCHEDULER_TICK_TIMEOUT_SECONDS = 1800

_scheduler_wake = threading.Event()  # lets a fresh 下單設定 save skip the wait
_tick_gate = None
_tick_gate_read = False
_retry_minutes = {}       # <5m Type A/C name -> INTERVAL minutes, from the last full cycle
_queued_logged = {}       # name -> when its last "queued" line was written
# A gated tick's wait_for_bar gets BLAVE_TICK_SLOT = the earliest cycle its name was due in since
# its last launch. The gate holds a tick up to MAX_WAIT_SECONDS and skips the cycles that come
# while it waits or runs, so a tick due at :14 that launches at :18 also stands for :15–:18;
# wait_for_bar's stall throttle polls when one of its minutes falls in that span, and times its
# poll gaps from it. Gate off: nothing is held back, no slot. Thread-local so _tick_one keeps its
# one-argument shape (tests and the gate-off spawn use it as the thread target).
TICK_SLOT_ENV = "BLAVE_TICK_SLOT"
_tick_due = {}            # name -> wall time of the earliest cycle it was due in, not yet launched
_tick_ctx = threading.local()
LATE_LAUNCH_SECOND = 45   # a <5m tick launched past this in its minute may compute the next bar
_just_saved = (0, ())      # (minute of the save, Type A/C names it put on the schedule) — _start_just_saved
EARLY_TIMER_TOLERANCE = 1  # a timer may fire this early (Windows: a few ms) and still be its slot


def _scheduler_delay(now, phase=SCHEDULER_PHASE_SECONDS):
    """Seconds from wall-clock `now` to the next :`phase`, in (0, 60]."""
    return SCHEDULER_INTERVAL_SECONDS - (now - phase) % SCHEDULER_INTERVAL_SECONDS


def _next_slot(t, phase=SCHEDULER_PHASE_SECONDS):
    """(time, is_full_cycle) of the first slot after `t`: :phase runs the cycle, :phase+15 and
    :phase+30 only the not-ready retries."""
    base = t - t % SCHEDULER_INTERVAL_SECONDS
    for m in (base - SCHEDULER_INTERVAL_SECONDS, base, base + SCHEDULER_INTERVAL_SECONDS):
        for off in (0,) + SCHEDULER_RETRY_OFFSETS:
            if m + phase + off > t:
                return m + phase + off, off == 0
    return t + _scheduler_delay(t, phase), True


def _scheduler_phase():
    """Seconds past the minute the cycle fires at; None = off (the fixed 60 s wait)."""
    v = (os.environ.get(PHASE_ENV) or "").strip().lower()
    if v == "off":
        return None
    if v:
        try:
            n = int(v)
        except ValueError:
            n = -1
        if 0 <= n <= 14:   # the last retry (+30) must stay before LATE_LAUNCH_SECOND
            return n
        _log(f"scheduler: {PHASE_ENV}={v!r} not understood — using :{SCHEDULER_PHASE_SECONDS:02d}")
    return SCHEDULER_PHASE_SECONDS


def _get_tick_gate():
    global _tick_gate, _tick_gate_read
    if not _tick_gate_read:
        try:
            limit, note = tick_gate.configured_limit(os.environ.get(tick_gate.ENV))
            if note:
                _log(f"scheduler: {note}")
            _tick_gate = tick_gate.TickGate(limit) if limit else None
        except Exception as e:   # the gate only saves CPU: failing it must not stop the ticks
            _log(f"scheduler: tick gate unavailable ({type(e).__name__}: {e}) — gate off")
            limit, _tick_gate = None, None
        _tick_gate_read = True
        _log(f"scheduler: live ticks {'at most %d at once' % limit if limit else 'all at once (gate off)'}")
    return _tick_gate


def _gated_tick(gate, name, interval_min):
    launched = []

    def body():
        launched.append(time.time())
        _tick_ctx.slot = _tick_due.pop(name, None)
        _tick_one(name)

    release = None
    if interval_min < 5:
        now = time.time()
        release = now - now % SCHEDULER_INTERVAL_SECONDS + LATE_LAUNCH_SECOND
    waited = gate.run(name, body, release_at=release)
    second = launched[0] % SCHEDULER_INTERVAL_SECONDS
    if waited >= 10 or (waited >= 1 and interval_min < 5 and second >= LATE_LAUNCH_SECOND):
        if launched[0] - _queued_logged.get(name, 0) >= 3600:
            _queued_logged[name] = launched[0]
            _log(f"scheduler tick {name}: queued {waited:.1f}s for a slot (limit {gate.limit}), "
                 f"launched at :{int(second):02d} (at most one such line an hour per strategy)")


def _start_just_saved():
    """A save at :45 or later: the strategies it put on the schedule are computed now instead of at the
    next :05. Every other strategy keeps its own launch: the grid does not move, and these run one after
    another outside the gate (no slot taken, its rotation untouched). Left to the :05 cycle: <5m bars
    (a tick this late may judge one bar and compute the next), and any save whose next minute can close
    a bar — every bar of 5m or longer closes on a multiple of 5 minutes, the TW session's too."""
    global _just_saved
    (minute, names), _just_saved = _just_saved, (0, ())
    if (not names or minute != time.time() // SCHEDULER_INTERVAL_SECONDS or (minute + 1) % 5 == 0
            or not _ac_migration_done or _signals_frozen() or _downtime_pending()):
        return
    due = [n for n in sorted(names) if _strategy_interval_minutes(n) % 5 == 0]

    def body():
        for n in due:
            if time.time() // SCHEDULER_INTERVAL_SECONDS != minute:
                return   # the :05 cycle has it
            _tick_one(n)

    if due:
        threading.Thread(target=body, daemon=True, name="strategy-tick-just-saved").start()


def _start_ticks(minutes):
    """One tick thread per name in `minutes` ({name: INTERVAL minutes})."""
    gate = _get_tick_gate()
    if gate is None:
        for name in sorted(minutes):
            threading.Thread(target=_tick_one, args=(name,),
                             daemon=True, name=f"strategy-tick-{name}").start()
        return
    now = time.time()
    for name in minutes:   # the waiting / running ones too: their next launch stands for this cycle
        _tick_due.setdefault(name, now)
    queued = gate.enqueue(list(minutes.items()))
    for i, name in enumerate(queued):
        try:
            threading.Thread(target=_gated_tick, args=(gate, name, minutes[name]),
                             daemon=True, name=f"strategy-tick-{name}").start()
        except Exception:
            for n in queued[i:]:
                gate.cancel(n)   # a queued name with no thread would block everyone behind it
            raise


def _not_ready_this_minute(name, now):
    """This minute's tick found the bar not ready, read off wait_for_bar's state file: written
    this minute with pending_since set and no stall alerted. A computed bar clears pending_since;
    fast path, throttle and a busy lock do not write. A fetch_error, a failed run or a wrapper
    error also save and keep pending_since: those get one retry, which wait_for_bar's own
    RETRY_BACKOFF_SECONDS turns away at once — at most two cheap extra starts a minute while
    the backoff lasts. pending_since is NOT compared with this minute: it is written once when a
    wait begins and kept until a bar computes, so after one bar landing past :35 it stays in
    that minute while every later minute still needs its retry. A row due later than now
    (an align_feed wait) is not retried — nothing can land before it is due."""
    from datetime import datetime, timezone
    path = os.path.join(WORKSPACE, "state", "bar_wait", f"{name}.json")
    try:
        if os.path.getmtime(path) < now - now % SCHEDULER_INTERVAL_SECONDS:
            return False
        st = atomic_file.load_json(path, encoding="utf-8")
        if not isinstance(st, dict):
            return False
    except (OSError, ValueError):
        return False
    since = st.get("pending_since")
    if since is None or st.get("stall_alert_at") is not None:
        return False
    try:
        if datetime.fromisoformat(since).replace(tzinfo=timezone.utc).timestamp() > now:
            return False
    except (TypeError, ValueError):
        pass   # not an ISO string: the mtime and the two fields above already decided
    return True


def _run_retry_cycle():
    if not _retry_minutes or _signals_frozen() or _downtime_pending():
        return
    now = time.time()
    due = {n: m for n, m in _retry_minutes.items() if _not_ready_this_minute(n, now)}
    if due:
        _start_ticks(due)


_ac_migration_done = False  # see _run_scheduler_cycle's transition handling


def _tw_broker_flag():
    """BLAVE_TW_BROKER=<venue id> for a desktop / Windows cloud live tick on a machine bound to a TW
    broker (lib/venue_wiring.hand_wired_venue): lib/data's broker quote-feed branch reads
    the flag instead of asking venue_wiring itself — importing that module from lib/data
    would pull every strategy's data import into the scheduled-run bash guard's closure
    of money modules (tests/check_sched_bash_guard.py ③). Nothing bound → no flag."""
    import importlib
    try:
        # the call too, not only the import: hand_wired_venue reads two files by relative path
        v = _in_workspace(lambda: importlib.import_module("lib.venue_wiring").hand_wired_venue())
    except Exception:
        return {}
    return {"BLAVE_TW_BROKER": v} if isinstance(v, str) and v else {}


def _sinopac_tw_flag():
    """BLAVE_TW_BROKER=sinopac for a Linux cloud live tick while the 永豐 worker is wanted here
    (sinopac_service.wanted; 永豐 is the only TW broker a Linux machine binds). Asked of the runtime's
    own modules, never lib/venue_wiring: an unbound machine's runtime loads no workspace venue code
    (tests/check_signals_without_venue.py 5)."""
    try:
        ok, _ = sinopac_service.wanted(WORKSPACE)
    except Exception:
        return {}
    return {"BLAVE_TW_BROKER": sinopac_service.VENUE} if ok else {}


def _tw_quote_flag():
    """BLAVE_TW_QUOTE=touchance for a Windows desktop live tick once the user connected 達錢 there
    (state/touchance_connect.json `wanted`, runtime/touchance_local.py): lib/data then reads that snapshot first,
    before the bound broker's. lib/data never reads the connect file itself, for the same reason as
    _tw_broker_flag. Cloud machines never get it."""
    try:
        on = _local_mode() and touchance_local.IS_WINDOWS and touchance_local.wanted()
    except Exception:
        return {}
    return {"BLAVE_TW_QUOTE": "touchance"} if on else {}


def _strategy_subprocess_env(mode="live", **extra):
    """Minimal env for a strategy/wait_for_bar.py subprocess — the bridge's
    BLAVE_PROXY_TOKEN etc. have no business inside agent/user strategy code.
    Linux: same allowlist the Type B kickoff Popen already uses (see
    _cmd_amounts) — a plain allowlist is fine there because it's Linux-only.
    Windows: _tick_one runs on BOTH platforms (unlike that Linux-only
    kickoff), and an allowlist is wrong here — _cmd_close_all's own comment
    already covers why: "Windows 的 python 少了 SystemRoot 等系統變數會直接
    起不來;要擋的只有 bridge 的 BLAVE_* 秘密". Same denylist pattern as
    that function, so a Windows tick doesn't die at interpreter boot. TZ is dropped on
    both (the Linux allowlist never had it): a strategy must read the same clock
    whichever way it was started, and this process may carry the user's own zone
    (state/timezone, contract §2b) while the scheduler does not.
    `mode` / `extra`: a restore's background re-run is a quiet BACKTEST (BLAVE_MODE=backtest,
    BLAVE_QUIET=1) under the same allowlist — passed explicitly, since the Windows local
    denylist strips every inherited BLAVE_*.
    BLAVE_EXEC_TEST is always set, "0" unless the caller says "1" (the 成交測試 button's
    stats_refresh): lib/runner computes exec_test when it is unset, which only an old runtime does."""
    extra = {EXEC_TEST_ENV: "0", **extra}
    if _local_mode():
        if mode == "live":
            extra = {**_tw_broker_flag(), **_tw_quote_flag(), **extra}
        return _local_child_env(BLAVE_MODE=mode, **extra)
    if platform.system() == "Windows":
        if mode == "live":  # a cloud 群益 machine's tick reads the worker's quote feed too (lib/data)
            extra = {**_tw_broker_flag(), **extra}
        env = {k: v for k, v in os.environ.items()
               if (not k.startswith("BLAVE_") or k == HL_TESTNET_ENV) and k != "TZ"}
        env["BLAVE_MODE"] = mode
        env.update(extra)
        return env
    if mode == "live":  # a Linux cloud 永豐 machine's tick reads the worker's quote feed (lib/data)
        extra = {**_sinopac_tw_flag(), **extra}
    return {k: v for k, v in os.environ.items()
            if k in ("PATH", "HOME", "LANG", "USER", "SHELL", HL_TESTNET_ENV)} | {"BLAVE_MODE": mode} | extra


# ── downtime watch ───────────────────────────────────────────────────────────
# This process is the one that is up whenever the machine (cloud) or the app
# (desktop) is — so "when was I last alive" is the stop detector. A thread with
# nothing else to do stamps state/heartbeat/downtime_watch every few seconds; a
# stamp older than the workspace's own floor means the machine, the app or the
# process was away for that long (sleep, VM stop, app closed, crash). Whether
# that crossed a bar close — and the pause itself — is lib/downtime's call,
# reached through a subprocess like every other piece of workspace code.
# No stamp at all = this feature has never run here = NOT a stop: the first
# start after the runtime update must not pause a fleet that was never down.
# lib/downtime.runtime_supports() byte-greps THIS file for the assignment
# below before it ever pauses anything — a runtime without the per-strategy
# resume handlers and the whole-machine clear above could not get a machine
# back out. It stands for those handlers: remove them, remove it.
DOWNTIME_RESUME_PROTOCOL = 1
DOWNTIME_WATCH = os.path.join(WORKSPACE_STATE, "heartbeat", "downtime_watch")
DOWNTIME_TICK_S = 5
DOWNTIME_MIN_GAP_S = 90  # only saves a subprocess per tick: lib/downtime.MIN_GAP_S
                         # is the rule, and wins if the two ever differ
# While a gap cannot be handed over, NO strategy is ticked (a recompute ahead
# of the pause is the stale-signal chase itself). That cannot last forever — a
# workspace whose lib cannot even start would silently stop every strategy —
# so after this many tries the gap is dropped and let through, leaving a log
# line + a state/audit.jsonl record (P3: on the machine only). 15 tries
# at the 5 s watch cadence outlasts the lib's own 30 s stale-lock window, so a
# lock left by a killed process is not what makes it give up.
DOWNTIME_REPORT_TRIES = 15
_downtime_lock = threading.Lock()
_downtime_last = None  # wall clock at the previous check, this process
_downtime_failures = 0
_downtime_gap_seen = None  # time.monotonic() of the last gap noticed, bound or not (_signals_frozen)


def _downtime_read_stamp():
    try:
        with open(DOWNTIME_WATCH) as f:
            return float(f.read().strip())
    except (OSError, ValueError):
        return None


def _downtime_write_stamp(now):
    try:
        os.makedirs(os.path.dirname(DOWNTIME_WATCH), exist_ok=True)
        with atomic_file.replacing(DOWNTIME_WATCH) as f:  # a torn stamp would read as "no history"
            f.write(repr(now))
    except OSError:
        pass


def _downtime_report(down_from, down_to):
    """Hand the gap to the workspace. False = could not be delivered (the
    caller keeps its baseline and tries again); an old workspace without
    lib/downtime.py is a delivered no-op."""
    if not os.path.isfile(os.path.join(WORKSPACE, "lib", "downtime.py")):
        return True
    interp = sys.executable if _local_mode() else (
        "python" if platform.system() == "Windows" else "python3")
    try:
        r = subprocess.run(
            [interp, "-m", "lib.downtime", "gap", repr(down_from), repr(down_to), "runtime"],
            cwd=WORKSPACE, env=_strategy_subprocess_env(),
            capture_output=True, text=True, timeout=60, **_child_kw())
    except (OSError, subprocess.SubprocessError) as e:
        _log(f"downtime check failed to run: {type(e).__name__}")
        return False
    if r.returncode != 0:
        _log(f"downtime check exited {r.returncode}: {(r.stderr or '').strip()[-200:]}")
        return False
    _log(f"offline {int(down_to - down_from)}s — downtime check: {(r.stdout or '').strip()[-200:]}")
    return True


def _downtime_check(now=None):
    """Called by the watch thread AND at the top of every scheduler cycle, so
    whichever wakes first after a sleep settles it before a strategy is ticked.
    Returns the gap it reported, or None."""
    global _downtime_last, _downtime_failures, _downtime_gap_seen
    with _downtime_lock:
        now = time.time() if now is None else now
        prev = _downtime_last if _downtime_last is not None else _downtime_read_stamp()
        gap = None
        if prev is not None and now - prev >= DOWNTIME_MIN_GAP_S:
            gap = (prev, now)
            _downtime_gap_seen = time.monotonic()
            if _bound_venue() and not _downtime_report(prev, now):
                _downtime_failures += 1
                if _downtime_failures < DOWNTIME_REPORT_TRIES:
                    return gap  # baseline kept: the next check reports it again
                _log("downtime check undeliverable — giving up on this gap; "
                     "this stop is NOT protected by the pause")
                _downtime_unprotected(prev, now)
        _downtime_failures = 0
        # first ever run, a short tick, or a clock set backwards: just re-base
        _downtime_last = now
        _downtime_write_stamp(now)
        return gap


def _downtime_pending():
    """A gap is waiting to be handed to the workspace: the scheduler must not
    tick a strategy until it is (or until it is given up on)."""
    return _downtime_failures > 0


def _downtime_unprotected(down_from, down_to):
    """The check could not run and the gap is let through: P3 (canon
    notifications.md) — a record on the machine, never an event. One line in
    the workspace's state/audit.jsonl (same shape as lib/guard.audit) beside
    the log line; the platform is not told."""
    try:
        line = json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
                           "event": "downtime_check_failed",
                           "offline_s": int(down_to - down_from),
                           "down_from": int(down_from), "down_to": int(down_to)})
        os.makedirs(WORKSPACE_STATE, exist_ok=True)
        atomic_file.append_line(os.path.join(WORKSPACE_STATE, "audit.jsonl"), line + "\n")
    except OSError as e:
        _log(f"downtime_check_failed audit line not written: {type(e).__name__}")


def _downtime_watch_loop():
    while True:
        try:
            _downtime_check()
        except Exception as e:
            _log(f"downtime watch failed: {type(e).__name__}: {e}")
        try:  # its own try: a failing downtime check must not freeze the boot tick
            _refresh_boot_record()
        except Exception as e:
            _log(f"boot record refresh failed: {type(e).__name__}: {e}")
        time.sleep(DOWNTIME_TICK_S)


# ── machine restart = trading stopped (Wei 2026-09-22) ───────────────────────
# After an OS boot (reboot, VM stop/start, maintenance) the reconciler stays
# down — not HALT, which on a lib before the 0.1.27 freeze still lets closes out — until the user presses
# 啟動下單. A runtime release restarts this process but not the OS, so the boot
# id is unchanged and nothing happens; a dropped connection is not a boot at
# all. The cloud reconciler already has no boot persistence (no [Install] /
# DEMAND_START); what this adds is the stop for boxes that still autostart it,
# the reason the pages show instead of "dead", and the event. Runs once, from
# run(), before the scheduler thread exists: that thread's first _downtime_check
# overwrites the stamp read here as "when was this machine last up".
BOOT_RECORD = os.path.join(WORKSPACE_STATE, "boot_id")
RESTART_STOP_PATH = os.path.join(WORKSPACE_STATE, "reconciler_stopped.json")
RECONCILER_HEARTBEAT = os.path.join(WORKSPACE_STATE, "heartbeat", "reconciler")
RECONCILER_ALIVE_S = 300  # portfolio_reporter.HEARTBEAT_STALE_S
# "Running right now": the reconciler touches its heartbeat every POLL_INTERVAL
# (5 s) at the top of each round, gated or not — three beats. The 300 s window
# above would call a reconciler that died two minutes ago alive.
RECONCILER_RUNNING_S = 15
# The web sends restart_reconciler right after resume whenever its (up to two
# minutes old) report says the daemon is down; resume has just started it, and
# a second restart would kill it mid-round. Swallows that one follow-up only.
RESUME_START_DEDUPE_S = 60
STRAY_RESULT = "reconciler running outside the supervisor — not started again"
# Touched when an unbind confirmed the reconciler stopped: a heartbeat not newer
# than this is the stopped one's, however fresh (TC-28: unbind → rebind → start
# inside RECONCILER_RUNNING_S read the dead daemon as running).
RECONCILER_STOP_MARK = os.path.join(WORKSPACE_STATE, "reconciler_stop_mark")
# Held by everything here that stops, starts or kills the reconciler — start, stop, the
# whole-machine start, the unbind (its stop through the membership clear) and the hang watch's
# check-and-kill — so the watch never kills in a stop's or an unbind's window, nor a stop lands
# between its check and its kill. Reentrant: _ensure_reconciler_running calls _restart_reconciler.
# This process only: a chat bind runs its own copy of this file (the watch only ever kills).
_reconciler_ctl_lock = threading.RLock()


def _ctl_locked(fn):
    @functools.wraps(fn)
    def run(*a, **kw):
        with _reconciler_ctl_lock:
            return fn(*a, **kw)
    return run


def _reconciler_life():
    """reconciler_presence.last_sign_of_life on this file's paths: heartbeat or progress stamp."""
    hb_dirs = [os.path.dirname(RECONCILER_HEARTBEAT)] + [
        os.path.join(WORKSPACE_STATE, "accounts", a, "heartbeat") for a in _account_halt_dirs()]
    # several accounts: the unit is alive while any account's reconciler is — restarting it for the original
    # account alone (deleted, or not running) would cut every other account's orders in flight
    t = [x for d in hb_dirs for x in (_mtime_or_none(os.path.join(d, os.path.basename(RECONCILER_HEARTBEAT))),
                                      _mtime_or_none(os.path.join(d, "reconciler_progress")))
         if x is not None]
    return max(t) if t else None
# A full unbind on a workspace lib without reset_venue_book parks the old
# account's snapshot and guard state here (and runtimes before this change always
# did); the rebind restores them only for the same account (TC-13).
PARKED_ACCOUNT_STATE = os.path.join(WORKSPACE_STATE, "unbound_account_state.json")
_SNAPSHOT_PATH = os.path.join(WORKSPACE, "manager", "last_reconcile.json")
_ACCOUNT_GUARD_PATH = os.path.join(WORKSPACE_STATE, "venue_account.json")
_resume_started_at = None
_clock = time.time


def _boot_marker():
    """This boot's identity, or None when it cannot be read. Windows has no
    boot id: its marker is the uptime tick, which restarts from 0 on every boot
    and never moves with the wall clock — a smaller tick than the recorded one
    means a new boot (the record is refreshed while the machine runs)."""
    if platform.system() == "Windows":
        try:
            import ctypes
            tick = ctypes.windll.kernel32.GetTickCount64
            tick.restype = ctypes.c_ulonglong
            return f"win:{int(tick())}"
        except (AttributeError, OSError):
            return None
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip() or None
    except OSError:
        return None


def _same_boot(prev, cur):
    if prev == cur:
        return True
    if prev.startswith("win:") and cur.startswith("win:"):
        try:
            return int(cur[4:]) >= int(prev[4:])
        except ValueError:
            return False
    return False


def _read_boot_record():
    try:
        with open(BOOT_RECORD) as f:
            return f.read().strip() or None
    except OSError:
        return None


def _write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with atomic_file.replacing(path) as f:
        f.write(text)


def _refresh_boot_record():
    """Windows only (the watch loop, every few seconds): keep the recorded tick
    close to now, or a reboot whose new uptime has already passed the tick
    recorded at the last runtime start would read as the same boot."""
    if _local_mode() or platform.system() != "Windows":
        return
    cur, prev = _boot_marker(), _read_boot_record()
    if cur and prev and prev != cur and _same_boot(prev, cur):
        try:
            _write_atomic(BOOT_RECORD, cur)
        except OSError:
            pass


def _machine_restart_check():
    """Returns the stop record it wrote, or None. The boot is recorded whatever
    happens after detection: an unrecorded boot would be re-judged on the next
    runtime restart and stop a reconciler the user has since started."""
    if _local_mode():
        return None  # the desktop app is stopped on every launch already
    try:
        return _judge_boot()
    finally:
        # EVERY listener start on Windows (a runtime update restarting the
        # bridges included), reboot or not, so the service is DEMAND_START before
        # the first reboot ever happens. After the stop: it is two more nssm
        # calls. Never raises (run() also guards the whole check).
        if platform.system() == "Windows":
            _ensure_demand_start()


def _judge_boot():
    # record before tick: a concurrent refresh between the two reads could
    # otherwise leave the record ahead of cur and read as a new boot
    prev = _read_boot_record()
    cur = _boot_marker()
    if not cur:
        _log("boot id unreadable — machine-restart stop skipped")
        return None
    if prev is not None and _same_boot(prev, cur):
        if prev != cur:
            try:
                _write_atomic(BOOT_RECORD, cur)
            except OSError:
                pass
        return None
    try:
        if prev is None:
            return None
        if _runtime_already_ran_this_boot():
            # A runtime without this check (a downgrade, then back) already ran
            # on this boot and kept the machine trading: this is an upgrade, not
            # the boot. Only record it.
            _log("boot id changed but a runtime already ran on this boot — "
                 "recorded, nothing stopped")
            return None
        return _stop_after_restart()
    finally:
        try:
            _write_atomic(BOOT_RECORD, cur)
        except OSError as e:
            _log(f"boot id not recorded: {type(e).__name__}")


BOOT_SLACK_S = 60


def _uptime_s():
    """Seconds since this OS booted, or None."""
    if platform.system() == "Windows":
        try:
            import ctypes
            tick = ctypes.windll.kernel32.GetTickCount64
            tick.restype = ctypes.c_ulonglong
            return tick() / 1000.0
        except (AttributeError, OSError):
            return None
    try:
        with open("/proc/uptime") as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _runtime_already_ran_this_boot():
    """The downtime stamp (written every 5 s by any runtime with the downtime
    watch) is newer than this boot: some runtime was alive after the boot
    already. On a real boot the check runs before this process's own watch
    starts, so the stamp is still the pre-boot one."""
    up, stamp = _uptime_s(), _downtime_read_stamp()
    if up is None or stamp is None:
        return False
    return stamp > _clock() - up + BOOT_SLACK_S


def _stop_after_restart():
    """Fail-closed (Wei 2026-09-22): the record goes down FIRST — the reconciler
    gates every round on it (manager/reconciler.py RESTART_STOP_PATH), so an
    autostarted one that survives the kill still sends nothing, closes
    included. Then whatever came up on this boot is stopped. The record is for
    a machine whose reconciler was alive when it went down — halted included
    (HALT left as it is): halted on a pre-0.1.27 lib, it was still running closes
    and stops, which this boot no longer does, and the pages must not keep saying it does. A
    reconciler already dead stays dead, without a record."""
    last_up = _downtime_read_stamp()
    try:
        hb = os.path.getmtime(RECONCILER_HEARTBEAT)
    except OSError:
        hb = None
    trading = (hb is not None and last_up is not None
               and hb >= last_up - RECONCILER_ALIVE_S)
    info = None
    if trading:
        info = {"reason": "machine_restart", "at": int(hb),
                "down_from": int(last_up), "down_to": int(_clock())}
        try:
            _write_atomic(RESTART_STOP_PATH, json.dumps(info))
        except OSError as e:
            _log(f"!!! restart stop record NOT written ({type(e).__name__}: {e}) — "
                 "the reconciler is not gated; relying on the kill alone")
    if info is not None:
        _stamp_tw_close_restart(info["at"])
    failed_sent = False
    if not (_stop_reconciler() or _stop_reconciler()):
        failed_sent = _restart_stop_failed(last_up)
    elif info is not None:
        # a heartbeat after this is a reconciler started since, not the one killed
        info["stopped_at"] = int(_clock())
        try:
            _write_atomic(RESTART_STOP_PATH, json.dumps(info))
        except OSError:
            pass
    if info is None:
        return None
    if failed_sent:
        # one P1, not two that contradict each other ("stopped" vs "may be trading")
        return info
    import events
    events.append("machine_restart_stopped", {
        "at": info["at"], "down_from": info["down_from"], "down_to": info["down_to"],
        "offline_s": max(0, info["down_to"] - info["down_from"])})
    _log(f"machine restarted after {info['down_to'] - info['down_from']}s — "
         "reconciler kept stopped until 啟動下單")
    return info


# lib/portfolio._PAPER_TW_CLOSE_PATH: paper TW closes flatten deferred to the open
PAPER_TW_CLOSE_PATH = os.path.join(WORKSPACE_STATE, "paper_tw_close.json")


def _stamp_tw_close_restart(at):
    """A deferred paper TW close outlives this restart only until 啟動下單 —
    the press that lifts the stop also cancels it (lib/portfolio
    _paper_tw_deferred). Stamped here, while the restart is still known: by
    the reconciler's next round the record is gone, and its cancel line would
    read as if the user had resumed early on purpose."""
    try:
        rec = atomic_file.load_json(PAPER_TW_CLOSE_PATH, encoding="utf-8")
        if not isinstance(rec, dict) or not rec.get("keys"):
            return
        _write_atomic(PAPER_TW_CLOSE_PATH, json.dumps({**rec, "restart_at": int(at)}))
    except (OSError, ValueError):
        pass


RECONCILER_GATED_MARKER = os.path.join(WORKSPACE_STATE, "heartbeat", "reconciler.gated")
GATED_MARKER_SLACK_S = 10  # marker and heartbeat are touched together each round


def _mtime_or_none(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def _reconciler_gated():
    """Does the reconciler honour the restart record?

    "Running" is the same test as portfolio_reporter.restart_stop's `gated`: a
    heartbeat after the stop (stopped_at, else down_to) and within
    RECONCILER_ALIVE_S. Not 15 s: a long reconcile round only touches the
    heartbeat at its start. A running reconciler must prove it is gated: the
    gated version touches
    state/heartbeat/reconciler.gated with its heartbeat every round, an old
    process never does — so a new reconciler.py copied onto disk under an old
    process still reads False. A running one with no fresh marker (e.g. right
    after it started, before its first round) is taken as NOT gated. Nothing
    running: the next start loads the file on disk, so the file decides."""
    hb = _mtime_or_none(RECONCILER_HEARTBEAT)
    try:
        rec = atomic_file.load_json(RESTART_STOP_PATH)
        since = rec.get("stopped_at", rec.get("down_to")) if isinstance(rec, dict) else None
    except (OSError, ValueError):
        since = None
    running = (hb is not None and _clock() - hb < RECONCILER_ALIVE_S
               and (not isinstance(since, (int, float)) or int(hb) > since))
    if running:
        marker = _mtime_or_none(RECONCILER_GATED_MARKER)
        return marker is not None and marker >= hb - GATED_MARKER_SLACK_S
    try:
        with open(os.path.join(WORKSPACE, "manager", "reconciler.py"), encoding="utf-8") as f:
            return "RESTART_STOP_PATH" in f.read()
    except OSError:
        return False


def _restart_stop_failed(last_up):
    """The kill could not be confirmed. Always one audit.jsonl line. On a
    workspace whose reconciler gates on the record that is all (P3: it sends
    nothing anyway); on an older workspace the survivor may be trading, so it
    also goes to the platform as an event — and then that event is the only one
    (returns True: the caller does not also send machine_restart_stopped)."""
    gated = _reconciler_gated()
    _log("machine restarted but the reconciler could not be confirmed stopped — "
         + ("it stays gated by the restart record" if gated
            else "this workspace's reconciler has no restart gate: it may keep trading"))
    payload = {"down_from": int(last_up) if last_up is not None else None,
               "down_to": int(_clock())}
    try:
        os.makedirs(WORKSPACE_STATE, exist_ok=True)
        atomic_file.append_line(os.path.join(WORKSPACE_STATE, "audit.jsonl"), json.dumps({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
            "event": "machine_restart_stop_failed", "gated": gated, **payload}) + "\n")
    except OSError:
        pass
    if not gated:
        import events
        events.append("machine_restart_stop_failed",
                      {k: v for k, v in payload.items() if v is not None})
        return True
    return False


def _ensure_demand_start():
    """Windows boxes installed before 2026-08-20 have an AUTO_START reconciler
    that only gets corrected on a 啟動下單 press. Correct it on every runtime
    start, so the next boot never brings it up at all. The outcome goes where
    _cmd_restart_reconciler records its own (deployments.json), but only onto
    an existing entry — a failure always reaches the log."""
    try:
        st = subprocess.run(["nssm", "status", "blaveclaw-reconciler"],
                            capture_output=True, timeout=15, **_child_kw())
        if st.returncode != 0:
            return  # not installed
        _nssm_run(["set", "blaveclaw-reconciler", "Start", "SERVICE_DEMAND_START"])
        ok = True
    except (OSError, subprocess.SubprocessError, RuntimeError) as e:
        _log(f"start-type correction failed: {type(e).__name__}: {e}")
        ok = False
    try:
        known = "reconciler" in atomic_file.load_json(os.path.join(WORKSPACE, "state", "deployments.json"))
    except (OSError, ValueError, TypeError):
        known = False
    if known:  # never register a stopped daemon (healthcheck would call it dead)
        _register_reconciler_deployment(start_type_ok=ok)


def _clear_restart_stop():
    """True once the record is gone. False = it is still there: the reconciler
    stays gated, so the caller must not report the start as done."""
    try:
        os.remove(RESTART_STOP_PATH)
    except FileNotFoundError:
        pass
    except OSError as e:
        _log(f"restart stop record not cleared: {type(e).__name__}: {e}")
        return False
    return True


def _clear_or_fail():
    if not _clear_restart_stop():
        raise RuntimeError(f"resumed, but {RESTART_STOP_PATH} could not be removed — "
                           "the reconciler stays gated; press 啟動下單 again")


def _start_after_restart_stop(acct=None):
    """A whole-machine resume / resume_wait is the user's 啟動下單 — only the
    web and desktop start buttons queue it — and the ONLY thing that lifts a
    restart stop. It starts the reconciler here too, because the desktop app's
    cloud start sends no restart_reconciler (without a record:
    _ensure_reconciler_running). A failed start raises (the ack says so) and
    keeps the record, so the page keeps saying why trading is off.
    `acct`: one account's start (_resume_one), the others paused on their own."""
    global _resume_started_at
    # Alive (a fresh heartbeat after the boot's stop — or after detection when
    # the kill never confirmed): a gated reconciler that survived the kill, or
    # one started outside the button. Deleting the record is what un-gates it;
    # restarting it would cut its first round, so the web's follow-up
    # restart_reconciler is swallowed as for a start.
    try:
        rec = atomic_file.load_json(RESTART_STOP_PATH)
        since = rec.get("stopped_at", rec.get("down_to"))
        hb = os.path.getmtime(RECONCILER_HEARTBEAT)
        # int(hb): the record holds whole seconds, and a heartbeat in that same
        # second belongs to the stop itself, not to a new start
        running = (isinstance(since, (int, float)) and int(hb) > since
                   and _clock() - hb < RECONCILER_RUNNING_S)
    except (OSError, ValueError, AttributeError):
        running = False
    if running:
        _clear_or_fail()
        _resume_started_at = time.monotonic()
        return "reconciler already running"
    if _stray_reconciler_pids():
        # it outlived the boot's supervisor kill; lifting the record is the start
        _clear_or_fail()
        _resume_started_at = time.monotonic()
        return STRAY_RESULT
    try:
        result = _restart_reconciler({}, checked=True) if acct else _restart_reconciler({})
    except Exception as e:
        _log(f"reconciler start after restart stop failed: {type(e).__name__}: {e}")
        raise RuntimeError(f"resumed, but the reconciler did not start: "
                           f"{type(e).__name__}: {str(e)[:200]}") from None
    _clear_or_fail()
    _resume_started_at = time.monotonic()
    return result


def _reconciler_supervised():
    """Does the service manager say the reconciler process is up? None = it
    cannot tell. Read-only (is-active / has-session / nssm status need no root)."""
    try:
        if platform.system() == "Windows":
            st = subprocess.run(["nssm", "status", "blaveclaw-reconciler"],
                                capture_output=True, timeout=30, **_child_kw())
            if st.returncode != 0:
                return False  # service never installed
            out = (st.stdout or b"").replace(b"\x00", b"").decode("ascii", "ignore")
            if "SERVICE_STOPPED" in out:
                return False
            # *_PENDING (start / stop / pause / continue) is a transition: can't tell
            return True if "SERVICE_RUNNING" in out else None
        if os.path.isfile(RECONCILER_UNIT_PATH):
            state = subprocess.run(["systemctl", "is-active", RECONCILER_UNIT],
                                   capture_output=True, text=True, timeout=15,
                                   **_child_kw()).stdout.strip()
            if state in ("active", "activating", "reloading"):
                return True
            # deactivating / failed read as NOT running here, on purpose, unlike
            # _stop_reconciler's set: that one promises "nothing is watching";
            # this one only decides whether `systemctl restart` may run, which
            # waits a stop out and replaces a failed unit — safe on both.
            if state not in ("inactive", "failed", "deactivating"):
                return None
        try:
            has = subprocess.run(["tmux", "has-session", "-t", "reconciler"],
                                 capture_output=True, timeout=20, **_child_kw())
        except FileNotFoundError:
            return False
        return has.returncode == 0
    except Exception as e:  # TimeoutExpired, OSError, …
        _log(f"reconciler status unreadable: {type(e).__name__}")
        return None


# Reconciler presence lives in reconciler_presence (stdlib only): the portfolio
# reporter's can_switch_contract needs it, and the reporter must not import this
# file (tests/check_sched_bash_guard.py ③: whatever imports command_listener is
# in the "can place orders / change keys" closure). Re-exported for this file's
# callers and the tests that patch the scan here.
from reconciler_presence import (  # noqa: E402
    RECONCILER_SINGLETON, UPDATE_HOLD_STALE_S, _parse_windows_unsupervised, _proc_supervised,
    _reconciler_script, _runs_reconciler, _windows_unsupervised_pids, lock_file_free,
    update_hold_fresh,
)
import reconciler_presence  # noqa: E402


def _unsupervised_reconciler_pids(proc="/proc", all_=False):
    return reconciler_presence.unsupervised_reconciler_pids(proc, all_, WORKSPACE)


def reconciler_absent():
    """reconciler_presence.absent with this process's local host and the scan
    above (patchable here)."""
    return reconciler_presence.absent(
        local=_local_mode(), host=_LOCAL_HOST,
        pids=lambda: _unsupervised_reconciler_pids(all_=True), workspace=WORKSPACE)


def _contracts_start_block(account=None, paused=None):
    """Why a reconciler must not start, or None: a contract switch with lots on
    it is in force and the lib on disk would ignore it (a rolled-back lib/):
    that reconciler would trade 20 TMF as 20 TXF. Runs before every start the
    runtime makes (resume / restart / boot, the desktop daemon's spawn and
    crash respawn). `account`: one account's reconciler on a desktop with several
    (spec desktop-multi-account §4.3) — only one trading 台指期 (a TW broker or
    paper) is held, on its own amounts and its own pause; None = the machine's. `paused`: whether it will be (a start
    about to lift the pauses); None = as the files say now."""
    if account is not None and venue_traits.venue_of(account) not in (
            venue_traits.CAPITAL, venue_traits.PRESIDENT, venue_traits.SINOPAC, venue_traits.FUBON, "paper"):
        return None
    path = os.path.join(WORKSPACE, "manager", "portfolio_config.json")
    try:
        cfg = atomic_file.load_json(path)
    except (OSError, ValueError):
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    if paused is not False and (os.path.exists(os.path.join(WORKSPACE_STATE, "HALT")) or (
            account is not None and os.path.exists(_account_halt_path(account)))):
        # a start that keeps HALT (restart_reconciler, boot) with a rollover open:
        # code without the freeze would close the old contract and open nothing
        recs = _read_state_json(ROLLOVER_PATH_NAME)
        done = _rollover_done() or {}
        rolling = recs is None or any(
            isinstance(r, dict) and r.get("to") and done.get(n) != r.get("id", r.get("at"))
            for n, r in recs.items())
        import portfolio_reporter  # same runtime dir
        if rolling and not portfolio_reporter._ws_lib_rollover_halt_freeze():
            return ("CONTRACT_NEEDS_UPDATE: 停止中有換倉在等,這台機器的下單程式不支援停止中暫緩換倉——"
                    "請先更新 blave agent 再啟動下單")
    contracts = _saved_contracts(cfg)
    if not contracts:
        return None
    try:
        mirror = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "amounts.ui.json"))
        amounts = mirror.get("amounts")
    except (OSError, ValueError, AttributeError):
        mirror = amounts = None
    src = mirror
    if not isinstance(amounts, dict):
        src = cfg
        amounts = cfg.get("amounts") if isinstance(cfg.get("amounts"), dict) else {}
    if account is not None and _SCOPED_ARG_RE.fullmatch(account):
        # an added account's dollars are its `allocations` cells (the legacy account's are `amounts`)
        rows = src.get("allocations") if isinstance(src.get("allocations"), dict) else {}
        amounts = {n: (rows[n].get(account, 0) if isinstance(rows.get(n), dict) else 0) for n in contracts}
    funded = []
    for n in contracts:
        try:
            if float(amounts.get(n, 0)) > 0:
                funded.append(n)
        except (TypeError, ValueError):
            continue
    if not funded:
        return None
    import portfolio_reporter  # same runtime dir
    if portfolio_reporter._ws_lib_contract_override():
        return None
    return (f"CONTRACT_NEEDS_UPDATE: 「{funded[0]}」設定了換合約,但這台機器的下單程式不支援——"
            "請先更新 blave agent 再啟動下單")


def _stray_reconciler_pids():
    """Reconciler processes a supervisor restart would not replace: starting
    another beside them doubles every order (a reconciler.py from before the
    singleton lock never takes it, and the runtime updates on its own while the
    workspace updates only on 更新). A new one would exit on the lock instead,
    so refusing loses nothing. [] when none or unreadable (logged)."""
    pids = _unsupervised_reconciler_pids()
    if pids is None:
        _log("process list unreadable — reconciler duplicate check skipped")
        return []
    return pids


def _reconciler_alive(besides=None):
    """_ensure_reconciler_running's judgement. `besides`: an account whose own STARTED does not count (its start is under
    way); any other one's is a program started moments ago, before its first heartbeat."""
    hb = _reconciler_life()  # a long round's legs keep it fresh between loop tops
    stopped = _mtime_or_none(RECONCILER_STOP_MARK)
    if hb is not None and stopped is not None and hb <= stopped:
        hb = None  # the beat of the daemon an unbind stopped, not of a live one
    age = None if hb is None else _clock() - hb
    if age is not None and age < RECONCILER_RUNNING_S:
        return True
    if age is not None and age < RECONCILER_ALIVE_S or any(_just_started(a) for a in _account_halt_dirs() if a != besides):
        return _reconciler_supervised() is not False
    return False


@_ctl_locked
def _ensure_reconciler_running(acct=None):
    """The whole-machine start with no restart record: a machine whose
    reconciler never ran (a fresh box) or was stopped without a record (an
    unbind, a death) must not come out of 啟動下單 with HALT cleared and nothing
    trading — the desktop's cloud start sends only this command.

    Alive is never restarted: a restart mid-round kills an order in flight and
    the next start's reap trips HALT. A heartbeat inside RECONCILER_RUNNING_S is
    alive; missing or older than the report's RECONCILER_ALIVE_S is dead (what
    the web's own follow-up restart goes by). In between a round may just be
    long, so the service manager decides, and "cannot tell" counts as alive.
    Either way the web's follow-up restart_reconciler is swallowed once. A
    reconciler process outside every supervisor is never started beside
    (_stray_reconciler_pids). A failed start raises: HALT is already
    cleared, but with nothing running nothing trades, and the ack is what
    tells the page.
    `acct`: one account's start (_resume_one), the others paused on their own."""
    global _resume_started_at
    if _reconciler_alive(acct):
        _resume_started_at = time.monotonic()
        return "reconciler already running"
    strays = _stray_reconciler_pids()
    if strays:
        # a supervised one (systemd / tmux / NSSM) is replaced by the restart below;
        # one outside them would run beside it. The web's follow-up is swallowed too
        _log(f"reconciler running outside the supervisor (pid {strays[0]}) — not starting another")
        _resume_started_at = time.monotonic()
        return STRAY_RESULT
    try:
        result = _restart_reconciler({}, checked=True) if acct else _restart_reconciler({})
    except Exception as e:
        _log(f"reconciler start on resume failed: {type(e).__name__}: {e}")
        raise RuntimeError(f"resumed, but the reconciler did not start: "
                           f"{type(e).__name__}: {str(e)[:200]}") from None
    _resume_started_at = time.monotonic()
    return result


def _mark_reconciler_stopped():
    try:
        _write_atomic(RECONCILER_STOP_MARK, str(int(_clock())))
    except OSError as e:
        _log(f"reconciler stop mark not written: {type(e).__name__}")


def _account_identity(lines):
    """Which exchange account these .env lines trade: a digest of the venue
    credential values (the reconciler's _key_fingerprint rule) plus
    PAPER_BOUND_TS — a newer paper bind re-seeds the paper account, so it is a
    different account under the same fixed keys. None = no credential at all."""
    import hashlib
    h, any_cred = hashlib.sha256(), False
    for line in sorted(lines):
        k, sep, v = line.partition("=")
        ku = k.strip().upper()
        if not sep or ku.startswith(("BLAVE_", _DATA_CRED_PREFIX)):
            continue
        if ku.endswith(("_API_KEY", "_SECRET_KEY", "_API_SECRET", "_PASSPHRASE", "_PASSWORD")) \
                or ku == "PAPER_BOUND_TS":
            h.update(f"{ku}={v.strip()}\n".encode())
            any_cred = True
    return h.hexdigest() if any_cred else None


def _read_text(path):
    with open(path) as f:
        return f.read()


def _reset_unbound_books(venues):
    """An unbind (or a bind that evicted these venues) empties their books
    (Wei 2026-11-06): lib.portfolio.reset_venue_book. A reset that returns has
    committed (cleanup it could not finish is owed and retried by the lib before
    that book is read again); one that raises wrote nothing. False = the workspace
    lib predates it, or a reset raised — the caller keeps the old behaviour (park
    on a full unbind) so the snapshot never goes without its book."""
    if not venues:
        return False
    try:
        pf = _in_workspace(_ws_portfolio)
    except Exception as e:
        _log(f"unbound books not reset ({type(e).__name__})")
        return False
    if not hasattr(pf, "reset_venue_book"):
        _log("workspace lib has no reset_venue_book — unbound books kept")
        return False
    done = True
    for vid in sorted(venues):
        try:
            _in_workspace(pf.reset_venue_book, vid, "unbound")
        except Exception as e:
            done = False
            _log(f"{vid} book not reset ({type(e).__name__}: {str(e)[:120]})")
    return done


def _ws_lib_or_none(name, load):
    """load() = the workspace's module `name`; None when it is older than that file, which then wrote nothing either.
    The caller writes the import out: tests/check_secret_code_graph.py follows names it can read."""
    try:
        return load()
    except ModuleNotFoundError as e:
        if e.name != name:
            raise
        return None


def _capital_left(pf):
    """Does Blave's book still hold anything of an earlier 群益 connection: a position, a symbol waiting to be taken
    over, an order whose outcome is still looked for?"""
    from importlib import import_module
    vid, sent = venue_traits.CAPITAL, "state/capital_pending_sent.json"
    unconfirmed = _ws_lib_or_none("lib.unconfirmed", lambda: import_module("lib.unconfirmed"))
    vault = _ws_lib_or_none("lib.president_vault", lambda: import_module("lib.president_vault"))
    unparked = getattr(vault, "unparked_files", None)
    try:
        sends = bool(atomic_file.load_json(sent))
    except FileNotFoundError:
        sends = False
    except ValueError:
        sends = True   # not known to be empty
    return (pf._venue_book_open(vid)
            or any(str(k).startswith(f"{vid}|") for k in pf._load_ledger_seed()["pending"])
            or any(isinstance(e, dict) and e.get("venue") == vid
                   for e in (unconfirmed.load() if unconfirmed else {}).values())
            or sends or any(map(os.path.exists, (sent + ".unsaved", sent + ".filled")))
            or bool(unparked and unparked(sent)))


class _LibOutdated(Exception):
    pass


def _restart_capital_book(beside=False):
    """群益 is about to be connected where it was not, and an earlier connection left a book (an unbind that kept it,
    another exchange in its place): the book restarts empty before the keys land (Wei 2026-12-29). Its account lib
    gives no account id (book_account_check: 'unsupported'), so nothing tells whether this is the account the book was
    built on: what is on it is the user's, and Blave never touches it. A new password while connected never gets here.
    Orders are paused before the keys land, as for another account: only 啟動下單 trades the empty book.
    `beside` = added as an account beside others: its own id has no book, but an earlier connection's sent orders
    share its files, so all of those must be gone; nothing is paused (the user gives a new account its amount).
    Raises BOOK_NOT_RESET, nothing bound, when any of it cannot be done (LIB_OUTDATED on this computer, where the
    page has a sentence for it: the workspace is too old to empty a book). True = an earlier book was emptied."""
    try:
        if capital_connect.connected() or not any(os.path.exists(os.path.join(WORKSPACE, *f)) for f in (
                ("manager", "ledger_seed.json"), ("manager", "orders.jsonl"), ("state", "order_unconfirmed.json"),
                ("state", "capital_pending_sent.json"))):
            return False
        return _in_workspace(_empty_capital_book, beside)
    except Exception as e:
        if isinstance(e, _LibOutdated) and _local_mode():
            raise ValueError("LIB_OUTDATED: update the workspace before binding 群益") from None
        capital_connect.refuse_book(f"{type(e).__name__}: {str(e)[:120]}")


def _halt_set_since(h, reason, since):
    """Is this HALT (its content) the plain one this step set at or after `since`? Judged by what it says, not by reading
    it back right after it was set. One anybody added to, or set for another reason, is not."""
    from datetime import datetime
    try:
        return (set(h) == {"ts", "reason", "source"} and h["reason"] == reason and h["source"] == "web"
                and datetime.fromisoformat(h["ts"]) >= since)
    except (TypeError, KeyError, ValueError):
        return False


def _empty_capital_book(beside):
    """_restart_capital_book's own part, in the workspace. False = there was no earlier connection's book. One already
    emptied (an unbind, a bind that failed after this) still counts: its keys never land without the pause. The pause
    first, then the book: every read that can refuse comes before both, and so does the wait for the book's lock — the
    pause stops another exchange's orders here too. (The lock is let go before the reset: its cleanup takes the parked
    orders' lock first, then this one.) A book that is not emptied takes the pause this set (never one that was on, or
    another put there since) off again, and wakes the reconciler for what the pause held back."""
    from datetime import datetime, timezone
    from lib.guard import audit, release_memory_halt, trip_halt
    pf = _ws_portfolio()
    left = _capital_left(pf)
    if left and not hasattr(pf, "reset_venue_book"):
        raise _LibOutdated
    restarted_at = lambda: pf._load_ledger_seed()["venue_reset"].get(venue_traits.CAPITAL)   # noqa: E731
    before = restarted_at()
    if not left and (beside or before is None):
        return False
    since = None

    def pause():   # looked at right before it is set: one that came on during the wait for the lock is kept
        nonlocal since
        if not beside and not os.path.exists(os.path.join(WORKSPACE_STATE, "HALT")):
            since = datetime.now(timezone.utc)
            trip_halt(f"exchange unbound ({venue_traits.CAPITAL})", "web")

    if not left:
        pause()
    else:
        try:
            with pf._seed_lock():
                pause()
            done = pf.reset_venue_book(venue_traits.CAPITAL, "connected_again")
        except Exception:
            # nothing changed, so nothing stays paused: another exchange here trades on
            if since and _take_halt_off(lambda h: _halt_set_since(h, f"exchange unbound ({venue_traits.CAPITAL})", since)):
                release_memory_halt()
                audit("halt_cleared", source="capital_restart", why="book_not_reset")
                _kick_reconciler()
            try:   # unless the book was emptied and what comes after that failed: the pages still say so once connected
                if not beside and restarted_at() != before:
                    capital_connect.note_book_restarted()
            except Exception as e:
                _log(f"capital book restart not checked ({type(e).__name__})")
            raise
        if beside and done["left"]:
            raise RuntimeError("its sent orders are not cleared")
        if not beside:
            capital_connect.note_book_restarted()
    return True


def _leave_snapshot(account=None):
    """The last reconcile snapshot is of the exchange or account just left: another one in its place, or the user said
    another account. It names no venue, so the pages would count its book as the new account's: the report leaves it out
    (portfolio_reporter.last_reconcile) by the `ts` written here, until a round writes the next one. The file itself
    stays: the reconciler's empty-read guard compares the first read after this with it, before any order.
    `account`: an added account's own."""
    path = os.path.join("manager", "last_reconcile.json")
    if account and _SCOPED_ARG_RE.fullmatch(account):
        path = os.path.join("manager", "accounts", account, "last_reconcile.json")
    try:
        ts = atomic_file.load_json(os.path.join(WORKSPACE, path)).get("ts")
        _write_atomic(os.path.join(WORKSPACE, hang_watch.p("state/last_reconcile_left.json", account)), json.dumps({"ts": ts}))
    except FileNotFoundError:
        pass
    except (OSError, ValueError, AttributeError) as e:
        _log(f"last snapshot not marked as left ({type(e).__name__}): {path}")


def _drop_account_state(venues, whole):
    """After the books of `venues` were emptied: the snapshot goes (it names no
    venue, and its positions would trip the empty-read guard on a rebind), and
    the account-guard state goes with it — whole when no venue is left, else only
    what names these venues. A running reconciler rewrites both from memory; it
    rereads the seed every round, so the book reset holds either way."""
    for path in (_SNAPSHOT_PATH,) + ((_ACCOUNT_GUARD_PATH,) if whole else ()):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as e:
            _log(f"account state not cleared ({type(e).__name__}): {os.path.basename(path)}")
    if whole:
        return
    try:
        state = _read_account_guard_for_update()
    except (OSError, ValueError) as e:
        _log(f"account guard not pruned ({type(e).__name__})")
        return
    changed = False
    for key in ("pending", "book_hold", "bind_reset"):
        if isinstance(state.get(key), dict) and state[key].get("venue") in venues:
            state.pop(key)
            changed = True
    if state.get("venue") in venues:
        state.pop("venue")
        state.pop("account_id", None)
        changed = True
    if changed:
        try:
            _write_atomic(_ACCOUNT_GUARD_PATH, json.dumps(state))
        except OSError as e:
            _log(f"account guard not pruned ({type(e).__name__})")


def _park_account_state(identity):
    """Full unbind on a workspace lib without reset_venue_book: the old
    account's last snapshot and account-guard state go aside, so a rebind to
    another account starts fresh instead of tripping the guard on the old
    account's positions (TC-13). Parked first, removed second: a failed park
    leaves both in place."""
    parked = {"identity": identity, "files": {}}
    for path in (_SNAPSHOT_PATH, _ACCOUNT_GUARD_PATH):
        try:
            parked["files"][path] = atomic_file.read_retry(_read_text, path)
        except FileNotFoundError:
            pass
    if not parked["files"]:
        return
    try:
        _write_atomic(PARKED_ACCOUNT_STATE, json.dumps(parked))
    except OSError as e:
        _log(f"account state not parked ({type(e).__name__}) — left in place")
        return
    for path in parked["files"]:
        try:
            os.remove(path)
        except OSError as e:
            _log(f"account state not cleared ({type(e).__name__}): {os.path.basename(path)}")


def _unpark_account_state(identity):
    """Rebind: the same account gets its parked state back (the guard judges it
    as before the unbind); any other account drops it. Parked files left by an
    older unbind are restored as they were, never emptied for the user: that
    unbind never told them their positions would stop being the bot's."""
    try:
        parked = atomic_file.load_json(PARKED_ACCOUNT_STATE)
    except FileNotFoundError:
        return
    except (OSError, ValueError):
        parked = {}
    if isinstance(parked, dict) and identity and parked.get("identity") == identity:
        for path, text in (parked.get("files") or {}).items():
            if path in (_SNAPSHOT_PATH, _ACCOUNT_GUARD_PATH) and not os.path.exists(path):
                try:
                    _write_atomic(path, text)
                except OSError as e:
                    _log(f"parked account state not restored ({type(e).__name__})")
                    return  # parked copy kept: the next bind tries again
    try:
        os.remove(PARKED_ACCOUNT_STATE)
    except OSError:
        pass


def _bound_venue():
    """True if ANY exchange is bound on this machine right now (.env pair rule,
    _venue_cred_ids). Gates what needs a venue — the downtime pause, the
    pre-report performance sweep, the desktop account read. It does NOT gate
    the Type A/C scheduler (Wei 2026-10-13): the 策略組合 page shows the latest
    target positions with no venue bound, so signals are computed either way
    and an unbound machine simply has nothing that turns them into orders —
    see _signals_frozen for the one unbound case that still must not tick."""
    try:
        with open(os.path.join(WORKSPACE, ".env")) as f:
            return bool(_venue_cred_ids(f.read().splitlines()))
    except OSError:
        return False


SIGNALS_FROZEN_PATH = os.path.join(WORKSPACE_STATE, "signals_frozen.json")  # portfolio_reporter reads it
# After a sleep or a forward clock jump every heartbeat looks stale at once, the
# survivor's included — it was asleep too and beats again within seconds. For
# this long after a gap a heartbeat of any age still counts as alive.
SIGNALS_GAP_GRACE_S = 2 * SCHEDULER_INTERVAL_SECONDS


def _signals_frozen():
    """No venue bound AND a reconciler may still be alive: its heartbeat is
    newer than the last confirmed stop and younger than RECONCILER_ALIVE_S.
    That is the full unbind whose stop could not be confirmed
    (_cmd_credentials_remove, "membership kept"): the survivor still holds the
    routing, HALT on a pre-0.1.27 lib lets its reduce legs through, and a TW broker's cached login
    outlives the wiped keys — a target that moved would be traded. Its own idle
    gate (manager/reconciler._venue_bound) fails closed, but a daemon still
    running code from before that workspace update fails OPEN on an unreadable
    bind manifest, so the signals stay where the unbind left them until the
    daemon is gone. It beats while idling and systemd keeps it up, so in practice the
    way out is what it always was — rebind and 啟動下單; the heartbeat only
    goes stale when the process really died. A machine that never started a
    reconciler has no heartbeat and is never frozen.

    The verdict is mirrored to SIGNALS_FROZEN_PATH ({"since": epoch} while
    frozen, absent otherwise) so the report can tell "frozen" from "the
    signal really is 0". Synced against the file, not process memory: a
    restart neither leaves a stale marker nor rewrites `since`."""
    frozen = False
    if not _bound_venue():
        hb = _reconciler_life()
        stopped = _mtime_or_none(RECONCILER_STOP_MARK)
        gap = _downtime_gap_seen
        just_woke = gap is not None and time.monotonic() - gap < SIGNALS_GAP_GRACE_S
        frozen = (hb is not None and not (stopped is not None and hb <= stopped)
                  and (_clock() - hb < RECONCILER_ALIVE_S or just_woke))
    marked = os.path.exists(SIGNALS_FROZEN_PATH)
    if frozen and not marked:
        try:
            _write_atomic(SIGNALS_FROZEN_PATH, json.dumps({"since": int(_clock())}))
        except OSError as e:
            _log(f"signals_frozen marker not written: {type(e).__name__}")
        _log("scheduler: no venue bound but a reconciler may still be running — "
             "signals not recomputed until it is gone")
    elif marked and not frozen:
        try:
            os.remove(SIGNALS_FROZEN_PATH)
        except FileNotFoundError:
            pass
        except OSError as e:
            _log(f"signals_frozen marker not removed: {type(e).__name__}")
        _log("scheduler: signals recomputing again")
    return frozen


_AC_DEPLOY_TYPE = "wait_for_bar"


def _sync_deployment_registry(minutes):
    """`minutes`: {Type A/C name: INTERVAL minutes} (_strategy_interval_minutes, read once per
    cycle by the caller). Upsert state/deployments.json entries for Type A/C names so
    manager/healthcheck.py keeps monitoring them even though they now have no
    crontab line — that file's own auto-registration only fires from a LIVE
    crontab scan (see its _autoregister), so a Type A/C strategy that's never
    had one would otherwise get zero healthcheck coverage, silently. The
    `type` value is deliberately NOT "cron": _check_entry only applies the
    crontab-presence check to entries typed "cron" — anything else (like the
    existing "daemon" type used for the reconciler) falls straight through to
    the heartbeat-freshness check, which still applies unchanged
    (wait_for_bar.py's own _run_strategy_protected touches
    state/heartbeat/<name> on every success, exactly as before — nothing
    about that changed). Best-effort, skip-on-no-change: called every cycle,
    must not become the bottleneck or race the reconciler's own writes to
    this same file more than the pre-existing multi-writer risk already
    accepted for portfolio_config.json elsewhere in this file."""
    path = os.path.join(WORKSPACE, "state", "deployments.json")
    try:
        deps = atomic_file.load_json_for_update(path)
    except OSError as e:  # still locked: never write a fresh dict over entries we could not read
        _log(f"deployment registry sync skipped: {type(e).__name__}: {e}")
        return
    changed = False
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
    for n, expect in minutes.items():
        cur = deps.get(n)
        if not (isinstance(cur, dict) and cur.get("type") == _AC_DEPLOY_TYPE
                and cur.get("expect_every_minutes") == expect):
            deps[n] = {
                "type": _AC_DEPLOY_TYPE,
                "expect_every_minutes": expect,
                "registered_at": (cur or {}).get("registered_at") or now_iso,
            }
            changed = True
    if not changed:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with atomic_file.replacing(path) as f:
            json.dump(deps, f, indent=2)
    except OSError as e:
        _log(f"deployment registry sync failed: {type(e).__name__}: {e}")


def _prune_deployment_registry(ac_names):
    """Drop state/deployments.json entries typed _AC_DEPLOY_TYPE
    ("wait_for_bar") whose name is no longer in `ac_names` — the unpick case,
    distinct from _purge_deployment_registry (deletion, which already knows
    the exact names to drop and doesn't care about type). Without this, a
    strategy unchecked (not deleted) in 下單設定 keeps its registry entry
    forever: heartbeat goes stale, healthcheck.py raises a false "no
    successful run" alert for something the user deliberately turned off
    (code-auditor finding, 2026-08-19). Only ever touches _AC_DEPLOY_TYPE
    entries — Type B's `type: "cron"` (auto-registered by healthcheck.py
    itself, confirmed by the auditor to never be anything else) and the
    reconciler's `type: "daemon"` are untouched either way."""
    path = os.path.join(WORKSPACE, "state", "deployments.json")
    try:
        deps = atomic_file.load_json(path)
    except (OSError, ValueError):
        return
    if not isinstance(deps, dict):
        return
    stale = [n for n, e in deps.items()
             if isinstance(e, dict) and e.get("type") == _AC_DEPLOY_TYPE and n not in ac_names]
    if not stale:
        return
    for n in stale:
        deps.pop(n, None)
    try:
        with atomic_file.replacing(path) as f:
            json.dump(deps, f, indent=2)
    except OSError as e:
        _log(f"deployment registry prune failed: {type(e).__name__}: {e}")


def _workspace_python():
    """The interpreter workspace code runs under: PATH's python3 on a cloud box (the one cron and
    the schtasks entries use — sys.executable here is this runtime's own venv), this process's
    own in local mode (the app's venv carries the strategy deps)."""
    if _local_mode():
        return sys.executable
    return "python" if platform.system() == "Windows" else "python3"


def _tick_one(name):
    """One strategy's wait_for_bar tick — runs the UNMODIFIED CLI entrypoint
    (`python3 manager/wait_for_bar.py <name>`) as a subprocess, on its own
    daemon thread (see _run_scheduler_cycle for why parallel, not a
    for-loop). See the "Type A/C in-process scheduler" comment above for why
    this is a subprocess and not an in-process call. PATH-resolved
    interpreter name (not sys.executable, which here would resolve to THIS
    runtime's own /opt/blave-agent/venv) — matches run_strategy.sh and the
    Windows schtasks `tr` exactly, so it lands on the same python those
    already use. wait_for_bar.py's own main()/_tick already carries the
    top-level try/except + Telegram wrapper-error alert (unchanged, since
    this is the unmodified CLI) — main() catches everything and exits 0, so
    a NONZERO exit here means the interpreter itself never got that far
    (missing/broken wait_for_bar.py, or — the exact bug this comment exists
    to prevent recurring — a wrong subprocess env the interpreter can't even
    boot under). That failure mode is otherwise silent, so it's logged here,
    not swallowed as a bare last-resort net for "failed to start"."""
    slot = getattr(_tick_ctx, "slot", None)
    try:
        r = subprocess.run(
            [_workspace_python(), os.path.join("manager", "wait_for_bar.py"), name],
            cwd=WORKSPACE, env=_strategy_subprocess_env(**({TICK_SLOT_ENV: f"{slot:.3f}"} if slot else {})),
            capture_output=True, text=True,
            timeout=SCHEDULER_TICK_TIMEOUT_SECONDS, **_child_kw()
        )
        if r.returncode != 0:
            _log(f"scheduler tick {name}: wait_for_bar.py exited {r.returncode} "
                 f"(interpreter-level failure, not a strategy crash — that's "
                 f"alerted separately): {(r.stderr or r.stdout or '').strip()[:200]}")
    except subprocess.TimeoutExpired:
        _log(f"scheduler tick {name} exceeded {SCHEDULER_TICK_TIMEOUT_SECONDS}s "
             f"— likely a hung fetch_data(); next cycle retries")
    except OSError as e:
        _log(f"scheduler tick {name} failed to start: {type(e).__name__}: {e}")


def _run_scheduler_cycle():
    """Read portfolio_config.json's `amounts` fresh — the SAME source of
    truth _cmd_amounts writes and _sync_strategy_crons reads, not a
    separately maintained tracked list that could drift from it — and fire
    one tick per Type A/C name in parallel.

    Parallel, not a for-loop: the fleet has already hit this exact starvation
    bug once (uid 21894 — a slow 2-minute job routinely starved a 1-minute
    alert job sharing its tick). fetch_data() can legitimately take minutes
    (wait_for_bar.py's own cost-note docstring), and a strategy stuck there
    must not delay every OTHER strategy's freshness check for the same
    minute — the N-separate-crontab-entries design this replaces never had
    that coupling, and this must not reintroduce it. Threads, not a
    ThreadPoolExecutor: pool workers are non-daemon (joined at interpreter
    exit) and N is small (a user's whole portfolio, not a fleet) — one spawn
    per name per minute is cheap, and per-strategy overlap is already
    prevented by wait_for_bar.py's own file lock (state/bar_wait/<name>.lock),
    not by anything in this loop. How many of those threads run their tick at
    once: runtime/tick_gate.py (BLAVE_TICK_CONCURRENCY=off spawns as before)."""
    if _signals_frozen():
        return
    global _ac_migration_done, _retry_minutes
    if _wait_for_bar_available() and not _ac_migration_done:
        # Runs once per process, but not necessarily on the FIRST cycle: a
        # workspace can update (git pull bringing in wait_for_bar.py for the
        # first time) any time after this runtime already started — see
        # _wait_for_bar_available. Doing this here, right before that cycle's
        # ticks, is what keeps the transition itself glitch-free: without it,
        # a stale Type-A/C crontab line (bash → strategy.py directly,
        # bypassing wait_for_bar.py's own lock) could fire in the SAME window
        # this scheduler starts ticking the same name.
        _migrate_legacy_ac_crons()
        _ac_migration_done = True
    try:
        amounts = atomic_file.load_json(
            os.path.join(WORKSPACE, "manager", "portfolio_config.json")).get("amounts") or {}
    except (OSError, ValueError):
        return  # no portfolio yet, or manager.py mid-write — next cycle retries
    if not isinstance(amounts, dict):
        return
    # Same name validation _cmd_amounts already applies at write time
    # (re.fullmatch(r"[A-Za-z0-9_-]{1,64}", k)) — this file's own writer is
    # trusted, but a name feeds straight into a strategies/<name>/ path and a
    # subprocess argv below, so re-validating on the READ side doesn't
    # implicitly trust portfolio_config.json's content just because nothing
    # else currently writes an invalid key into it (code-auditor finding,
    # 2026-08-19 — defense in depth, not a known exploit path today).
    names = set()
    for k in amounts:
        if isinstance(k, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", k):
            names.add(k)
        else:
            _log(f"scheduler: skipping invalid strategy name in amounts: {k!r}")
    ac_names, _b = _split_by_type(names)
    # Pruning runs even when ac_names is empty — unpicking the LAST Type A/C
    # strategy must still drop its now-stale registry entry, not just every
    # OTHER one (code-auditor finding, 2026-08-19); that's why this sits
    # before the ac_names-empty early return, not after it.
    _prune_deployment_registry(ac_names)
    if not ac_names:
        _retry_minutes = {}
        return
    minutes = {n: _strategy_interval_minutes(n) for n in ac_names}
    _sync_deployment_registry(minutes)
    _retry_minutes = {n: m for n, m in minutes.items() if m < 5}
    _start_ticks(minutes)


def _migrate_legacy_ac_crons():
    """One-time upgrade sweep, run once before the scheduler's first cycle:
    drop any existing `# blave-web` crontab line (Linux) / blave-web-strategy-*
    task (Windows) for a strategy that's Type A/C. Without this, a machine
    upgrading from the old crontab-per-strategy runtime keeps the stale entry
    firing `run_strategy.sh <name>` forever alongside this loop's own tick()
    — both would run the SAME strategy on their own schedules, and unlike two
    wait_for_bar.py callers (which share state/bar_wait's lock + state file
    and dedupe for free), the old entry runs bash → strategy.py directly,
    bypassing that lock entirely. Best-effort, like every other cron sync
    here — a failed sweep logs and the loop still starts."""
    if _local_mode():
        return  # never installed anything there, and that crontab is the user's
    if platform.system() == "Windows":
        try:
            with _cron_lock:
                out = subprocess.run(["schtasks", "/query", "/fo", "csv", "/nh"],
                                     capture_output=True, text=True, errors="replace",
                                     timeout=30, **_child_kw())
                existing = set()
                for line in (out.stdout or "").splitlines():
                    tn = line.split('","')[0].strip('"').lstrip("\\")
                    if tn.startswith(_WIN_TASK_PREFIX):
                        existing.add(tn[len(_WIN_TASK_PREFIX):])
                stale = {n for n in existing if _strategy_has_interval(n)}
                for n in sorted(stale):
                    r = subprocess.run(["schtasks", "/delete", "/tn", _WIN_TASK_PREFIX + n, "/f"],
                                       capture_output=True, text=True, errors="replace", timeout=30,
                                       **_child_kw())
                    if r.returncode != 0:
                        _log(f"cron migration: delete task {n} failed: "
                             f"{(r.stderr or r.stdout or '').strip()[:120]}")
            if stale:
                _log(f"cron migration: removed {len(stale)} type A/C scheduled task(s)")
        except Exception as e:
            _log(f"cron migration (windows) failed: {type(e).__name__}: {e}")
        return
    try:
        with _cron_lock:
            out = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10,
                                 **_child_kw())
            if out.returncode != 0:
                return  # no crontab at all — nothing to migrate
            kept, dropped = [], 0
            for l in out.stdout.splitlines():
                if _CRON_TAG in l:
                    m = re.search(r"run_strategy\.sh\s+(\S+)", l)
                    if m and _strategy_has_interval(m.group(1)):
                        dropped += 1
                        continue
                kept.append(l)
            if dropped:
                subprocess.run(["crontab", "-"], input="\n".join(kept) + "\n",
                               text=True, timeout=10, check=True)
        if dropped:
            _log(f"cron migration: removed {dropped} type A/C crontab line(s)")
    except Exception as e:
        _log(f"cron migration failed: {type(e).__name__}: {e}")


# ── Hang watch (cloud; desktop 0.1.58 spec §2.3) ──────────────────────────────────────────────
# Its own thread, not the downtime loop: nssm / systemctl calls here can take a minute. Kills only
# the pid the service runs (SIGKILL / TerminateProcess) and leaves the respawn to the wrapper loop
# under systemd / NSSM — never _restart_reconciler, which would start a stopped service. On a machine with
# several exchange accounts each has its own watch, stamp, kill count and pause: one hung reconciler is killed
# and only its own loop (start_reconciler.sh run_account) starts it again.
HANG_WATCH_TICK_S = 5


def _hang_watch_loop():
    watches = {}
    while True:
        _hang_watch_round(watches)
        time.sleep(HANG_WATCH_TICK_S)


def _hang_watch_round(watches):
    """One check of every reconciler here. `watches` {account id, None on a one-account machine: its Watch} is
    brought to the accounts bound now; .env unreadable = the same ones as last time."""
    try:
        ids = {a for a, r in _account_rows().items() if r.get("bound")} if _multi_account() else {None}
        for a in set(watches) - ids:
            del watches[a]
        for a in ids - set(watches):
            watches[a] = hang_watch.Watch(WORKSPACE, account=a)
    except Exception as e:
        _log(f"hang watch: accounts not read ({type(e).__name__}) — watching the same ones")
    for a in sorted(watches, key=str):
        try:
            _hang_watch_tick(watches[a])
        except Exception as e:
            _log(f"hang watch failed{f' for {a}' if a else ''}: {type(e).__name__}: {e}")


def _reconciler_service_active():
    """The service runs the reconciler right now (strict: a transition or an unreadable answer is no)."""
    if platform.system() == "Windows":
        st = subprocess.run(["nssm", "status", "blaveclaw-reconciler"],
                            capture_output=True, timeout=30, **_child_kw())
        return st.returncode == 0 and b"SERVICE_RUNNING" in (st.stdout or b"").replace(b"\x00", b"")
    if not os.path.isfile(RECONCILER_UNIT_PATH):
        return False  # tmux-supervised (pre-systemd) machine: not watched, as before
    st = subprocess.run(["systemctl", "is-active", RECONCILER_UNIT],
                        capture_output=True, text=True, timeout=15, **_child_kw())
    return st.stdout.strip() == "active"


def _hang_target_ok(pid, stamp_mtime, account=None):
    """Everything that must hold before `pid` may be killed (called under the ctl lock). `account`: it must
    also be the service's process for that account, by that account's own lock file and its command line."""
    if os.path.exists(RESTART_STOP_PATH) or update_hold_fresh(WORKSPACE_STATE):
        return False
    if account and update_hold_fresh(os.path.join(WORKSPACE, hang_watch.p("state", account))):
        return False
    mark = _mtime_or_none(RECONCILER_STOP_MARK)
    if mark is not None and mark >= stamp_mtime:
        return False
    if not _reconciler_service_active():
        return False
    try:
        lock = os.path.join(WORKSPACE, hang_watch.p(RECONCILER_SINGLETON, account))
        if atomic_file.read_bytes(lock).decode("ascii", "replace").strip() != str(pid):
            return False
    except OSError:
        # Windows: reconciler.py keeps byte 0 of its singleton file locked, so it cannot be read
        # here — the process list below (a reconciler.py with that pid) is the identity there
        if platform.system() != "Windows":
            return False
    pids = _unsupervised_reconciler_pids(all_=True)
    return bool(pids) and pid in pids and (account is None or reconciler_presence.unit_runs_account(pid, account))


def _kill_hung(pid):
    # SIGKILL: a Python handler would not run inside the C call it is stuck in. Windows: TerminateProcess
    os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))


def _trip_hang_halt(account=None):
    from lib import guard
    if os.path.exists(guard.HALT_PATH):  # a pause already on (the user's) keeps its source and reason
        return False
    if account:   # that account's own pause: the others trade on
        return _trip_account_halt(account, hang_watch.HALT_REASON, hang_watch.HALT_SOURCE, keep=True)
    guard.trip_halt(hang_watch.HALT_REASON, hang_watch.HALT_SOURCE)
    return True


def _hang_audit(event, **kw):
    from lib import guard
    guard.audit(event, **kw)


def _hang_watch_tick(w):
    st = hang_watch.stamp(WORKSPACE, w.account)
    if st is None:
        return  # no reconciler, or one from before the stamp: never watched
    if w.left_alone(st[0]):
        return
    stall = w.stall(st[0])
    if stall is None or stall < hang_watch.HANG_STALL_S:
        return
    with _reconciler_ctl_lock:
        st = hang_watch.stamp(WORKSPACE, w.account)  # a stop or start may have run while we waited
        stall = w.stall(st[0]) if st else None
        if stall is None or stall < hang_watch.HANG_STALL_S or not _hang_target_ok(st[0], st[1], w.account):
            return
        if w.left_alone(st[0]):
            return
        done = hang_watch.act(WORKSPACE, st[0], _kill_hung, lambda: _in_workspace(_trip_hang_halt, w.account),
                              lambda m: _log(f"[{w.account}] {m}" if w.account else m), now=w.clock(),
                              audit=lambda e, **kw: _in_workspace(_hang_audit, e, **kw), account=w.account)
        w.handled(st[0], done)


def _scheduler_loop(restart=False):
    """The Type A/C migration sweep is NOT called here unconditionally — it runs
    from inside _run_scheduler_cycle, gated on wait_for_bar.py actually being
    present in THIS workspace (see _wait_for_bar_available), because that can
    become true at any point after this runtime already started, not only at
    process startup. The report sweep below has no such gate: the stale crontab
    lines it removes exist whatever the workspace looks like, and every one of
    them would double-fire a job from this release onwards.

    restart=True: the desktop daemon's supervisor bringing the loop back after it died —
    the one-time startup work (sweep, downtime and hang watch threads) is not repeated."""
    if not restart:
        _sweep_legacy_report_schedules()
        # Before the first tick, synchronously: a strategy recomputed ahead of the
        # pause is exactly the stale-signal chase the pause exists to stop.
        try:
            _downtime_check()
        except Exception as e:
            _log(f"downtime startup check failed: {type(e).__name__}: {e}")
        threading.Thread(target=_downtime_watch_loop, daemon=True, name="downtime-watch").start()
        threading.Thread(target=_auto_bt_loop, daemon=True, name="auto-rebacktest").start()
        threading.Thread(target=_queued_rerun_loop, daemon=True, name="queued-rerun").start()
        # The desktop's watch is its daemon's supervisor tick: never two. Cloud Windows stays off until
        # the uid=1 canary shows LocalSystem can terminate the NSSM reconciler (spec §2.3, audit 0.1.57)
        if not _local_mode() and platform.system() != "Windows":
            threading.Thread(target=_hang_watch_loop, daemon=True, name="hang-watch").start()
    phase = _scheduler_phase()
    # Started late in a minute (the same K3 window as a late wake): the first cycle waits for :phase.
    full = phase is None or time.time() % SCHEDULER_INTERVAL_SECONDS < LATE_LAUNCH_SECOND
    if not full:
        # Arms the report jobs now (a first sight only arms, never fires): armed at :05 instead,
        # a job due at the coming :00 would be skipped — on desktop logged as missed, app closed.
        try:
            _fire_due_reports()
        except Exception as e:
            _log(f"report trigger at startup failed: {type(e).__name__}: {e}")
        try:
            _fire_due_collects()
        except Exception as e:
            _log(f"collect trigger at startup failed: {type(e).__name__}: {e}")
    target = None
    while True:
        if full:
            try:
                _downtime_check()
                if _downtime_pending():
                    _log("scheduler cycle skipped — a downtime gap is not settled yet")
                else:
                    _run_scheduler_cycle()
            except Exception as e:
                _log(f"scheduler cycle failed: {type(e).__name__}: {e}")
            # independent of venue binding — reports and collection scripts run unbound too. Each in its
            # own try: a job.json the agent can write must never end this thread (audit M6)
            try:
                _fire_due_reports()
            except Exception as e:
                _log(f"report trigger failed: {type(e).__name__}: {e}")
            try:
                _fire_due_collects()
            except Exception as e:
                _log(f"collect trigger failed: {type(e).__name__}: {e}")
        else:
            try:
                _run_retry_cycle()
            except Exception as e:
                _log(f"scheduler retry failed: {type(e).__name__}: {e}")
        if phase is None:
            _scheduler_wake.wait(timeout=SCHEDULER_INTERVAL_SECONDS)
            _scheduler_wake.clear()
            continue
        while True:
            now = time.time()
            # Overran the slot, or the clock moved: back onto the grid from now. Otherwise the
            # next slot follows the last one, so a timer firing a few ms early (Windows) cannot
            # make two cycles in one minute.
            if target is None or target <= now or target - now > SCHEDULER_INTERVAL_SECONDS:
                target, is_full = _next_slot(now, phase)
            woke = _scheduler_wake.wait(timeout=target - now)
            _scheduler_wake.clear()
            if not woke:
                # A late timer (sleep, a clock jump, a starved thread) still runs: until :45 a 1m
                # tick judges the same bar the :phase one would. Past :45 it waits for the next
                # :phase, like a late save or start. Landing in a later minute than its slot, that
                # minute has had no full cycle yet, so this is one.
                late = time.time()
                if late < target - EARLY_TIMER_TOLERANCE:   # the clock went back: re-align from now
                    target = None
                    continue
                if late % SCHEDULER_INTERVAL_SECONDS >= LATE_LAUNCH_SECOND:
                    target = None
                    continue
                full = is_full or late // SCHEDULER_INTERVAL_SECONDS != target // SCHEDULER_INTERVAL_SECONDS
                target, is_full = _next_slot(target, phase)
                break
            # A 下單設定 save. Late in the minute a 1m tick would judge one bar and fetch the
            # next, so that save waits for the :phase cycle instead (_start_just_saved: except
            # what it put on the schedule).
            if time.time() % SCHEDULER_INTERVAL_SECONDS < LATE_LAUNCH_SECOND:
                full = True
                break
            try:
                _start_just_saved()
            except Exception as e:
                _log(f"just-saved tick failed: {type(e).__name__}: {e}")


# ── 定期報告排程(.claude/docs/report-schedules.md §3、§6)────────────────────
# The agent registers a job by writing report_jobs/<id>/{job.json,run.py}; this
# runtime owns the trigger and fires it from the scheduler thread below. Nothing
# is installed in crontab / schtasks: a cron line always fires on the machine's
# clock (UTC on every machine we run), and Ubuntu's cron has no per-user time
# zone at all (`man 5 crontab` LIMITATIONS: `TZ` in a crontab only reaches the
# command's environment, not the schedule), so a job the user asked for at 台北
# 08:30 could not be expressed there. Evaluating the cron ourselves on the job's
# own `schedule.tz` is the only way the wall-clock time the user said is the
# wall-clock time it runs.

_REPORT_CRON_TAG = "# blave-report:"
_WIN_REPORT_PREFIX = "blave-web-report-"


def _report_runner_mod():
    """report_runner, a sibling in this flat runtime dir: bare name on the machine,
    package-qualified when the api tests load this module as blave_agent.runtime.*
    (same two-liner as strategy_reporter.report_schedules)."""
    import importlib
    return importlib.import_module((__package__ + "." if __package__ else "") + "report_runner")


def _report_runner_cmd(job_id):
    """argv for one run of report_runner.py — this runtime's own interpreter and
    directory (the runner is stdlib-only; run.py itself gets the system python)."""
    # Through the `current` link, never the resolved releases/<version>/ path
    # (`__file__` on a machine IS resolved — 29026 e2e wrote releases/1.1.53/), so a
    # job started now runs the runner of whatever release is current. Same `current`
    # convention as _cmd_retest_accounts; the sibling-dir fallback is for the checks,
    # which run from a temp tree.
    current = os.path.join(os.path.dirname(WORKSPACE), "current", "report_runner.py")
    if not os.path.isfile(current):
        current = os.path.join(os.path.dirname(os.path.abspath(__file__)), "report_runner.py")
    return [sys.executable, current, job_id]


def _report_jobs_wanted():
    """{id: (cron, tz)} for every enabled, valid registration — tz None on a job
    registered before the field existed (contract §2: machine local, not a bad file)."""
    return {job_id: (job["schedule"]["cron"], job["schedule"].get("tz"))
            for job_id, job, _err in _report_runner_mod().list_jobs() if job and job["enabled"]}


# {id: (cron, tz, next fire as unix seconds)} — the per-job slot memory contract §3
# asks for, deliberately in memory only: a slot missed while this process was down is
# not made up (cron semantics), and after a restart every job is re-armed from now.
_report_next = {}
_report_fire_lock = threading.Lock()  # scheduler thread + dispatch thread both call
# Runs this process started and has not seen end: the desktop app's 06:00 update must not restart
# the machine under one (spawned runners die with the app). A start thread still in its
# performance sweep counts too — its runner is seconds or minutes away. Runs started by anyone
# else (a turn's own Bash) are not tracked; the desktop update also waits for no turn.
_report_children = []
_report_starting = 0
_report_children_lock = threading.Lock()


def _report_spawn(job_id):
    proc = subprocess.Popen(_report_runner_cmd(job_id), cwd=WORKSPACE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_child_kw())
    with _report_children_lock:
        _report_children.append(proc)
    return proc


def report_activity():
    """{running, next_due_at} for the desktop status file's daemon block. next_due_at = the
    earliest coming slot across enabled jobs as UTC ISO, None when nothing is scheduled. An armed
    slot already past (the 60 s tick has not fired it yet) counts: it is about to start.
    A collection run counts as running (the update waits it out, at most 180 s); collection slots do
    not count toward next_due_at — an hourly script would leave the update no gap, and a collection
    cut short is caught up on the next app start (spec data-sources-scripts §8.2)."""
    with _report_children_lock:
        _report_children[:] = [p for p in _report_children if p.poll() is None]
        running = bool(_report_children) or _report_starting > 0
    running = running or collect_running()
    now = int(time.time())
    report_runner = _report_runner_mod()
    wanted = _report_jobs_wanted()
    slots = [report_runner.cron_next(cron, now, tz) for cron, tz in wanted.values()]
    with _report_fire_lock:
        slots += [v[2] for k, v in _report_next.items() if k in wanted]
    slots = [x for x in slots if x is not None]
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(min(slots))) if slots else None
    return {"running": running, "next_due_at": iso}


def _fire_due_reports():
    """Start every job whose cron has come due, and re-arm it. Called each scheduler
    tick (60s) and after the commands that change what should fire (pause / resume /
    delete).

    A job is armed the first time it is seen and whenever its cron or tz changes —
    arming never fires, so a freshly registered or resumed job waits for its next real
    slot. A tick that runs late fires the due slot once, late, rather than dropping it;
    re-arming from `now` afterwards is what keeps a stalled runtime from replaying a
    backlog. Best-effort, like every scheduling path here: one unreadable job must not
    cost the others their run."""
    report_runner = _report_runner_mod()
    now = int(time.time())
    try:
        wanted = _report_jobs_wanted()
    except Exception as e:
        _log(f"report trigger: listing jobs failed: {type(e).__name__}: {e}")
        return
    with _report_fire_lock:
        for job_id in set(_report_next) - set(wanted):
            del _report_next[job_id]  # deleted or paused — forget where it was
        for job_id, (cron, tz) in sorted(wanted.items()):
            armed = _report_next.get(job_id)
            if armed is not None and armed[:2] == (cron, tz) and armed[2] > now:
                continue
            due = armed is not None and armed[:2] == (cron, tz)
            if armed is None and _local_mode():
                # 電腦版:app 關著時到期的那一格不補跑,記一筆 skipped / app_closed(Wei 09-26)
                try:
                    if report_runner.record_missed(job_id, 0, now):
                        _log(f"report trigger: {job_id} missed a slot while the app was closed")
                except Exception as e:
                    _log(f"report trigger: {job_id} missed-slot check failed: {type(e).__name__}: {e}")
            nxt = report_runner.cron_next(cron, now, tz)
            if nxt is None:  # never matches / unknown zone — the reporter says why
                _report_next.pop(job_id, None)
                continue
            _report_next[job_id] = (cron, tz, nxt)
            if not due:
                continue
            # off this thread: the performance sweep in front of the job can take minutes. Counted
            # before start(): _report_next already points at the next slot, so a status write in
            # between would otherwise read "nothing running, nothing due" for one round.
            _report_count_start(1)
            try:
                threading.Thread(target=_start_report_job, args=(job_id, True), daemon=True,
                                 name=f"report-start-{job_id}").start()
            except Exception:
                _report_count_start(-1)
                raise


# ── collection scripts (desktop; spec data-sources-scripts-2026-12-03 §8) ──────────────────
# userdata/<id>/job.json, written by lib.collect enable / reconfirm / pause / resume (the agent can write
# that folder too, so every field is checked here before use and every job is read in its own try).
# Same thread, tick and cron_next as the reports; tz is always Asia/Taipei. One run at a time: due jobs
# queue in memory, the next starts when the last one ends or is killed at 180 s. Unlike reports, a slot
# missed while the app was closed is caught up once on first sight (Wei 12-03).
_COLLECT_ID_RE = re.compile(r"^ud_[a-z0-9]{8}$")
_COLLECT_CRON_RE = re.compile(r"^[0-9*,/ -]+$")
_COLLECT_TZ = "Asia/Taipei"
COLLECT_RUN_MAX_S = 180
_COLLECT_PY = ("import sys; sys.path.insert(0, sys.argv[1]); from lib.collect import main; "
               "sys.exit(main(['run', sys.argv[2], '--trigger', sys.argv[3]]))")
_collect_next = {}          # {id: (cron, next fire)}
_collect_seen = set()       # ids this process has decided the catch-up for
_collect_queue = []         # [(id, trigger)]
_collect_child = None       # the running Popen
_collect_lock = threading.Lock()
_collect_worker_on = False
# Same-day retry of the day's last slot. lib.collect says in runs.jsonl whether and when (next_at); the agent can write
# that file, so what is counted, how far apart and until when is kept here, in memory. A restart allows one more try.
COLLECT_RETRY_MAX = 7
COLLECT_RETRY_GAP_S = 240
_collect_slot = {}          # {id: (slot, try number | None, cron)} of the queued or running run
_collect_retry = {}         # {id: {"cron", "version", "slot", "n", "at"}}


def _collect_switch_on():
    """The user-data switch: BLAVE_USER_DATA=1 in this daemon's own environment, set by the desktop app
    (shell/main.js USER_DATA_ON), the same variable lib/userdata.py reads. Unset (cloud, an older app) = off."""
    return os.environ.get("BLAVE_USER_DATA") == "1"


def _collect_cron_ok(cron):
    if not isinstance(cron, str) or not cron.isascii() or not _COLLECT_CRON_RE.match(cron):
        return False
    parts = cron.split()
    return len(parts) == 5 and re.fullmatch(r"\d{1,2}", parts[0]) is not None and int(parts[0]) <= 59


def _collect_read(path):
    """Text of a plain file under 1 MB, for the scheduler thread (strategies tick on it): opened without waiting and
    checked before the read. Every read of job.json and runs.jsonl on that thread goes through here."""
    with open(path, "rb", opener=lambda p, flags: os.open(p, flags | getattr(os, "O_NONBLOCK", 0))) as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > 1024 * 1024:
            raise ValueError("not a plain file, or over 1 MB")
        return f.read().decode("utf-8")


def _collect_jobs():
    """{id: (cron, job)} for every enabled job whose fields check out; one bad file costs only itself."""
    base = os.path.join(WORKSPACE, "userdata")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return {}
    out = {}
    for n in names:
        if not _COLLECT_ID_RE.match(n):
            continue
        try:
            doc = json.loads(atomic_file.read_retry(_collect_read, os.path.join(base, n, "job.json")))
            if not isinstance(doc, dict) or not isinstance(doc.get("enabled"), bool) or not doc["enabled"]:
                continue
            sched = doc.get("schedule")
            cron = sched.get("cron") if isinstance(sched, dict) else None
            if _collect_cron_ok(cron):
                out[n] = (cron, doc)
        except Exception:
            continue
    return out


def _collect_now(data_id):
    """(cron, updated_at) in job.json right now, None when it cannot be read. updated_at moves with every confirm,
    pause, resume and change of time."""
    try:
        doc = json.loads(atomic_file.read_retry(_collect_read, os.path.join(WORKSPACE, "userdata", data_id, "job.json")))
        return doc["schedule"]["cron"], doc.get("updated_at")
    except Exception:
        return None


def _collect_last_ref(data_id, doc):
    """When this job last started (runs.jsonl), else when it was confirmed — the catch-up's starting point."""
    try:   # lib.collect replaces runs.jsonl on every run: read through the retry
        raw = atomic_file.read_retry(_collect_read, os.path.join(WORKSPACE, "userdata", data_id, "runs.jsonl"))
        lines = [l for l in raw.splitlines() if l.strip()]
        if lines:
            t = json.loads(lines[-1]).get("started_at")
            if isinstance(t, int) and not isinstance(t, bool) and t > 0:
                return t
    except (OSError, ValueError, AttributeError):
        pass
    c = doc.get("confirmed_at")
    from datetime import datetime
    try:
        return int(datetime.fromisoformat(c).timestamp()) if isinstance(c, str) else None
    except ValueError:
        return None


def _collect_day(ts):
    return int((ts + 8 * 3600) // 86400)   # Taipei has no DST


def _collect_last_slot(cron_next, cron, first, now):
    """The latest slot at or before now, `first` being one already due. Looked for in the last 8 days only (at most one
    an hour): `first` comes from a file the agent can write, and this runs on the scheduler thread."""
    slot, nxt = first, cron_next(cron, max(first, now - 8 * 86400) - 60, _COLLECT_TZ)
    while nxt is not None and nxt <= now:
        slot, nxt = nxt, cron_next(cron, nxt, _COLLECT_TZ)
    return slot


def _collect_answer(data_id, slot, n=None, since=None):
    """next_at of this slot's record (after try n; None = whatever try it says), or None. since = the job's updated_at:
    a run that began before it was for the schedule as it stood then, and its wait is over."""
    from datetime import datetime
    try:
        raw = atomic_file.read_retry(_collect_read, os.path.join(WORKSPACE, "userdata", data_id, "runs.jsonl"))
        for line in reversed(raw.splitlines()):
            r = json.loads(line) if line.strip() else None
            if isinstance(r, dict) and r.get("slot") == slot:
                if since and r["started_at"] < datetime.fromisoformat(since).timestamp():
                    return None
                at = r.get("next_at")
                return at if type(at) is int and (n is None or r.get("tries") == n) else None
    except Exception:   # whatever is in there costs the retry, never the worker
        pass
    return None


def _collect_plan(data_id, cron, version, slot, n, at):
    """Arm try n of this slot. at None = lib.collect asked for none."""
    if at is not None and n <= COLLECT_RETRY_MAX:
        _collect_retry[data_id] = {"cron": cron, "version": version, "slot": slot, "n": n, "at": at}


def collect_running():
    with _collect_lock:
        return _collect_child is not None and _collect_child.poll() is None


def _collect_env(data_id):
    """The collection parent writes through lib.userdata, so it alone gets the switch; strategy and report
    children never do (_LOCAL_ENV_PASS leaves it out)."""
    slot, n, _cron = _collect_slot.get(data_id, (None, None, None))
    extra = {} if slot is None else {"BLAVE_COLLECT_SLOT": str(slot), **({} if n is None else {"BLAVE_COLLECT_TRY": str(n)})}
    return _local_child_env(BLAVE_COLLECT_JOB=data_id, **extra, **({"BLAVE_USER_DATA": "1"} if _collect_switch_on() else {}))


def _collect_spawn(data_id, trigger):
    kw = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return subprocess.Popen([_workspace_python(), "-I", "-c", _COLLECT_PY, WORKSPACE, data_id, trigger],
                            cwd=WORKSPACE, env=_collect_env(data_id),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_child_kw(**kw))


def _collect_worker():
    """Runs the queue one job at a time; a run past COLLECT_RUN_MAX_S is killed with its whole tree."""
    global _collect_child, _collect_worker_on
    while True:
        with _collect_lock:
            if not _collect_queue:
                _collect_worker_on = False
                return
            data_id, trigger = _collect_queue.pop(0)
            slot, n, cron = _collect_slot.get(data_id, (None, None, None))
        version = _collect_now(data_id)     # what this run goes by; changed after this = its wait is over (next tick)
        if n is not None and (version is None or version[0] != cron):
            n = None                        # another time was set while it stood in line: no retry
            _collect_slot[data_id] = (slot, n, cron)
        try:
            proc = _collect_spawn(data_id, trigger)
        except Exception as e:
            _log(f"collect: {data_id} failed to start: {type(e).__name__}: {e}")
            continue
        with _collect_lock:
            _collect_child = proc
        code = None
        try:
            code = proc.wait(timeout=COLLECT_RUN_MAX_S)
        except subprocess.TimeoutExpired:
            _log(f"collect: {data_id} ran over {COLLECT_RUN_MAX_S} s — killed")
            _kill_tree(proc.pid)
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
        except Exception as e:
            _log(f"collect: {data_id} wait failed: {type(e).__name__}: {e}")
        at = None
        if n is not None:       # read before taking the lock: the scheduler thread waits on it
            try:
                soonest = int(time.time()) + COLLECT_RETRY_GAP_S
                # exit 3 = the user's own run held the lock: nothing recorded, look again
                at = soonest if code == 3 else _collect_answer(data_id, slot, n)
                at = at and max(at, soonest)
            except Exception as e:      # a dead worker would end every collection
                at = None
                _log(f"collect retry: {data_id} not armed: {type(e).__name__}: {e}")
        with _collect_lock:
            _collect_child = None
            armed = _collect_next.get(data_id)
            if at is not None and armed is not None and data_id not in {j for j, _t in _collect_queue}:
                _collect_plan(data_id, *version, slot, n + 1, at)


def _fire_due_collects():
    """Queue every collection job whose slot came due, and re-arm it. Desktop only; nothing at all while
    the user-data switch is off. First sight of a job: caught up once if a slot came due since it last
    ran (however many were missed), then armed. Each job in its own try."""
    global _collect_worker_on
    if not _local_mode() or not _collect_switch_on():
        return
    report_runner = _report_runner_mod()
    now = int(time.time())
    jobs = _collect_jobs()
    with _collect_lock:
        for gone in set(_collect_next) - set(jobs):
            del _collect_next[gone]
        queued = {j for j, _t in _collect_queue}
        again = []
        for data_id, (cron, doc) in jobs.items():
            try:
                armed = _collect_next.get(data_id)
                version = doc.get("updated_at")
                if armed is not None and armed[0] == cron and armed[1] > now:
                    r = _collect_retry.get(data_id)
                    if r and (r["cron"], r["version"]) != (cron, version) or r and _collect_day(r["at"]) != _collect_day(now):
                        del _collect_retry[data_id]     # another schedule or script; tomorrow, or slept past midnight
                    elif r and r["at"] <= now:
                        del _collect_retry[data_id]     # used up here, whatever the run leaves in the file
                        again.append((data_id, r["slot"], r["n"], cron))
                    continue
                _collect_retry.pop(data_id, None)       # a new slot takes over
                trigger = "sched" if armed is not None and armed[0] == cron else None
                due = armed[1] if trigger else None
                nxt = report_runner.cron_next(cron, now, _COLLECT_TZ)
                last_today = nxt is None or _collect_day(nxt) != _collect_day(now)
                if armed is None and data_id not in _collect_seen:
                    _collect_seen.add(data_id)
                    ref = _collect_last_ref(data_id, doc)
                    slot = report_runner.cron_next(cron, ref, _COLLECT_TZ) if ref else None
                    if slot is not None and slot <= now:
                        trigger, due = "catchup", slot
                    elif last_today:                    # restarted while waiting: one more try, the last one
                        start0 = _collect_day(now) * 86400 - 8 * 3600
                        slot = report_runner.cron_next(cron, start0 - 60, _COLLECT_TZ)
                        if slot is not None and slot <= now:
                            slot = _collect_last_slot(report_runner.cron_next, cron, slot, now)
                            _collect_plan(data_id, cron, version, slot, COLLECT_RETRY_MAX,
                                          _collect_answer(data_id, slot, since=version))
                if nxt is None:
                    _collect_next.pop(data_id, None)
                else:
                    _collect_next[data_id] = (cron, nxt)
                if trigger and data_id not in queued:
                    slot = _collect_last_slot(report_runner.cron_next, cron, due, now)
                    _collect_slot[data_id] = (slot, 0 if last_today and _collect_day(slot) == _collect_day(now) else None, cron)
                    _collect_queue.append((data_id, trigger))
                    queued.add(data_id)
            except Exception as e:
                _log(f"collect trigger: {data_id} skipped: {type(e).__name__}: {e}")
        for data_id, slot, n, cron in again:            # behind the slots that are due now
            if data_id not in queued:
                _collect_slot[data_id] = (slot, n, cron)
                _collect_queue.append((data_id, "sched"))
        start = bool(_collect_queue) and not _collect_worker_on
        if start:
            _collect_worker_on = True
    if start:
        threading.Thread(target=_collect_worker, daemon=True, name="collect-worker").start()


def _report_count_start(n):
    global _report_starting
    with _report_children_lock:
        _report_starting += n


def _start_report_job(job_id, counted=False):
    """A scheduled report's fire: refresh every live strategy's performance first (a live
    tick no longer writes stats.json — the figures the report and the manager read would
    otherwise stop at deploy time), then start the job. Best-effort: a failed sweep never
    costs the report its run. Not for report_run_now — the user pressed that; a fresh
    performance is the 更新績效 button."""
    if not counted:
        _report_count_start(1)
    try:
        try:
            _refresh_live_stats(f"report {job_id}")
        except Exception as e:
            _log(f"report trigger: {job_id}: performance sweep skipped: {type(e).__name__}: {e}")
        try:
            _report_spawn(job_id)
            _log(f"report trigger: started {job_id}")
        except Exception as e:
            _log(f"report trigger: {job_id} failed to start: {type(e).__name__}: {e}")
    finally:
        _report_count_start(-1)


def _sweep_legacy_report_schedules():
    """One-time upgrade sweep: drop the crontab lines / scheduled tasks the previous
    runtime installed for report jobs. Without it a machine upgrading into the
    in-process trigger runs every job twice — once from the stale OS entry (on the
    machine's own clock, which is the bug this change exists to fix) and once from
    _fire_due_reports. Best-effort, same as the Type A/C migration above."""
    if _local_mode():
        return
    if platform.system() == "Windows":
        try:
            with _cron_lock:
                out = subprocess.run(["schtasks", "/query", "/fo", "csv", "/nh"],
                                     capture_output=True, text=True, errors="replace",
                                     timeout=30, **_child_kw())
                stale = set()
                for line in (out.stdout or "").splitlines():
                    tn = line.split('","')[0].strip('"').lstrip("\\")
                    if tn.startswith(_WIN_REPORT_PREFIX):
                        stale.add(tn)
                for tn in sorted(stale):
                    r = subprocess.run(["schtasks", "/delete", "/tn", tn, "/f"],
                                       capture_output=True, text=True, errors="replace",
                                       timeout=30, **_child_kw())
                    if r.returncode != 0:
                        _log(f"report sweep: delete task {tn} failed: "
                             f"{(r.stderr or r.stdout or '').strip()[:120]}")
            if stale:
                _log(f"report sweep: removed {len(stale)} scheduled task(s)")
        except Exception as e:
            _log(f"report sweep (windows) failed: {type(e).__name__}: {e}")
        return
    try:
        with _cron_lock:
            out = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10,
                                 **_child_kw())
            if out.returncode != 0:
                return  # no crontab at all — nothing to sweep
            lines = out.stdout.splitlines()
            kept = [l for l in lines if _REPORT_CRON_TAG not in l]
            if len(kept) != len(lines):
                subprocess.run(["crontab", "-"], input="\n".join(kept) + "\n",
                               text=True, timeout=10, check=True)
                _log(f"report sweep: removed {len(lines) - len(kept)} crontab line(s)")
    except Exception as e:
        _log(f"report sweep failed: {type(e).__name__}: {e}")


def _report_job(args):
    """(id, directory) for a report_* command's args, or raise: a bad id never
    becomes a path, and a missing directory is the contract's `no such job`."""
    job_id = args.get("id")
    if not isinstance(job_id, str) or not _report_runner_mod().ID_RE.fullmatch(job_id):
        raise ValueError("bad job id")
    d = os.path.join(WORKSPACE, "report_jobs", job_id)
    if not os.path.isdir(d):
        raise RuntimeError("no such job")
    return job_id, d


def _rewrite_report_job(d, mutate):
    """Read-modify-write job.json in place (atomic). Unknown fields survive; only
    the registration's own validity is not re-checked here — a pause on a broken
    file still flips its flag, and the reporter keeps saying why it is broken."""
    path = os.path.join(d, "job.json")
    try:
        doc = atomic_file.load_json(path, encoding="utf-8")
    except (OSError, ValueError) as e:
        raise RuntimeError(f"bad job.json ({type(e).__name__})")
    if not isinstance(doc, dict):
        raise RuntimeError("bad job.json (not an object)")
    mutate(doc)
    _write_json_atomic(path, doc)


def _set_report_enabled(args, enabled):
    _job_id, d = _report_job(args)

    def mutate(doc):
        doc["enabled"] = enabled
        doc["updated_at"] = int(time.time())

    _rewrite_report_job(d, mutate)
    _fire_due_reports()
    return {"enabled": enabled}


def _cmd_report_pause(args):
    return _set_report_enabled(args, False)


def _cmd_report_resume(args):
    return _set_report_enabled(args, True)


def _cmd_report_run_now(args):
    """Kick one run in the background; the ack says "started", the next report
    carries the outcome from runs.jsonl. A paused job may be run this way."""
    job_id, _d = _report_job(args)
    _report_spawn(job_id)
    return {"started": True}


def _cmd_report_delete(args):
    """Drops the registration and its script. Produced reports stay — those belong
    to reports/, and the sidebar's own delete handles them."""
    _job_id, d = _report_job(args)
    shutil.rmtree(d)
    _fire_due_reports()
    return {"deleted": True}


def _cmd_report_edit_pending(args):
    """Mark the job as awaiting the agent's rewrite (the web then sends the agent
    the actual edit request in chat). enabled and the schedule are untouched;
    register_schedule() on the agent side clears the mark."""
    report_runner = _report_runner_mod()
    _job_id, d = _report_job(args)
    pending = {"since": int(time.time())}
    for key, cap in (("prompt", report_runner.PROMPT_MAX),
                     ("schedule_human", report_runner.HUMAN_MAX)):
        if key not in args:
            continue
        v = args[key]
        if not isinstance(v, str) or not 1 <= len(v) <= cap:
            raise ValueError(f"bad {key}")
        pending[key] = v

    def mutate(doc):
        doc["pending"] = pending

    _rewrite_report_job(d, mutate)
    return {"pending": True}


# TW index futures (Capital/群益) asset_specs, keyed by the strategy's SYMBOL
# constant (TXF/MXF/TMF). Mirrors blave-agent/manager/reconciler.py's
# _CAPITAL_FUTURES_SPEC table and the shape documented in
# references/capital-broker.md Step 8 — duplicated, not imported: this file is
# the platform-controlled runtime layer (ships via this repo's publish.py) and
# must not depend on the user/agent-editable workspace layer (account_reader.py,
# same layer, already keeps the same boundary). A static SYMBOL->spec lookup,
# no AI judgment involved — TW stock strategies (asset_specs "tw_stock" shape)
# are intentionally NOT covered here.
# `margin` = TAIFEX initial margin per lot in TWD (臺灣期貨交易所 保證金一覽表
# 股價指數類, 更新日期 2026/08/12: TX 701,000 / MTX 175,250 / TMF 35,050). The
# paper venue's leverage check counts lots × margin (lib/order_paper); the
# exchange revises these with volatility, so refresh the three numbers and
# this date together. Real brokers ignore the field.
_TXF_ASSET_SPECS = {
    "TXF": {"type": "futures_contracts", "contract_value": 200, "currency": "TWD", "lot_size": 1,
            "margin": 701000},
    "MXF": {"type": "futures_contracts", "contract_value": 50, "currency": "TWD", "lot_size": 1,
            "margin": 175250},
    "TMF": {"type": "futures_contracts", "contract_value": 10, "currency": "TWD", "lot_size": 1,
            "margin": 35050},
}


def _strategy_futures_symbol(name):
    """The SYMBOL a strategy trades, read straight off disk (no workspace
    import — this runtime never executes strategy/workspace code). Tries
    stats.json first: lib/runner.py writes it on EVERY backtest run (both the
    'backtest' and 'live' branches reach that json.dump before diverging), so
    it exists for any strategy the user could plausibly allocate to — even one
    that has never gone live. Falls back to state.json (written only once a
    strategy has run live at least once — see portfolio_reporter.strategy_states)
    for the rare case stats.json is missing or corrupt but the strategy has
    already traded live."""
    for fname in ("stats.json", "state.json"):
        path = os.path.join(WORKSPACE, "strategies", name, fname)
        try:
            data = atomic_file.load_json(path, encoding="utf-8")
        except (OSError, ValueError):
            continue
        sym = data.get("symbol") if isinstance(data, dict) else None
        if isinstance(sym, str) and sym.strip():
            return sym.strip().upper()
    return None


def _portfolio_trading_supported():
    """portfolio_reporter.can_trade_portfolio — the workspace lib trades Type C."""
    import portfolio_reporter  # same runtime dir
    return portfolio_reporter.can_trade_portfolio()


def _strategy_is_portfolio(name):
    """True only when strategies/<name>/stats.json positively identifies a
    Type C portfolio strategy — read straight off disk like
    _strategy_futures_symbol (this runtime never executes workspace code).
    Classification contract lives in strategy_reporter.is_portfolio_stats
    (symbol absent AND benchmark_* present, per lib/runner.py's two stats.json
    shapes). Fail-open on missing/corrupt stats: blocking a fundable Type A on
    a stale file would strand a real config, while a missed Type C only keeps
    the pre-guard behavior."""
    import strategy_reporter  # same runtime dir; single classification source

    path = os.path.join(WORKSPACE, "strategies", name, "stats.json")
    try:
        data = atomic_file.load_json(path, encoding="utf-8")
    except (OSError, ValueError):
        return False
    return strategy_reporter.is_portfolio_stats(data)


def _txf_root(sym):
    s = sym or ""
    if s.endswith("R1") and len(s) > 2:
        s = s[:-2]
    return s if s in _TXF_ASSET_SPECS else None


def _refilled_lots(own, cells, old_amounts, old_routes, specs, brokers, retyped=()):
    """A TW broker reads an amount as lots. One saved before the strategy was on a TW broker, with no lot spec, was
    money (SYMBOL changed since, or could not be read then): unchanged it refuses the save (LOTS_REFILL, every such
    strategy at once), unless the user typed that same number again after that answer (`retyped`). → the strategies
    whose number is a new one, which this save then writes the spec for. One saved on a TW broker is lots already, spec or
    not. A strategy with money on paper as well gets no spec: that cell would turn into lots."""
    specs, out, same = specs if isinstance(specs, dict) else {}, set(), []
    for k, venue, amt in own:
        have = specs.get(k)
        if (venue not in brokers or amt <= 0 or _strategy_futures_symbol(k) not in _TXF_ASSET_SPECS
                or (isinstance(have, dict) and have.get("type") == "futures_contracts")
                or (isinstance(old_routes.get(k), str) and old_routes[k] in brokers)):
            continue
        try:
            was = float(old_amounts.get(k, 0))
        except (TypeError, ValueError):
            was = 0.0
        if was <= 0:
            continue
        if round(was, 2) == amt and k not in retyped:
            same.append(k)
        elif not any(n == k and v == "paper" for n, v, _amt in cells):
            out.add(k)
    if same:
        raise ValueError("LOTS_REFILL: " + "、".join(f"「{k}」" for k in sorted(same)) + "的金額要改成口數，再存一次。")
    return out


def _saved_contracts(cfg):
    """The contracts in force: the UI mirror's when it carries the key (what
    lib/portfolio.load_portfolio_config applies), else the config's."""
    try:
        mirror = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "amounts.ui.json"))
    except (OSError, ValueError):
        mirror = None
    src = mirror if isinstance(mirror, dict) and "contracts" in mirror else cfg
    got = src.get("contracts") if isinstance(src, dict) else None
    return {k: v for k, v in got.items() if v in _TXF_ASSET_SPECS} if isinstance(got, dict) else {}


# = manager/reconciler PENDING_SENT_PATH / CAPITAL_PENDING_PATH / SINOPAC_PENDING_PATH / FUBON_PENDING_PATH
_PARK_FILES = ("president_pending_sent.json", "capital_pending_sent.json", "sinopac_pending_sent.json",
               "fubon_pending_sent.json")


def _pending_sent_roots():
    """Roots with 統一 / 群益 / 永豐 / 富邦 lots parked unclaimed (each broker's park file and its side
    file, the rows a refused save left out of it — lib/president_vault.park_side), each with whether
    only 啟動下單 ends it (`rest`: what a close booked in part lacks, manager/reconciler._book_seen);
    None = any of the files is there but unreadable, or a send is still to be put back into one
    (lib/president_vault.unparked_files)."""
    roots = {}
    try:
        if any(n.endswith(".unparked") for n in os.listdir(WORKSPACE_STATE)):
            return None
    except FileNotFoundError:
        return roots
    except OSError:
        return None
    for name in [f + side for f in _PARK_FILES for side in ("", ".unsaved")]:
        try:
            rows = atomic_file.load_json(os.path.join(WORKSPACE_STATE, name), encoding="utf-8")
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return None
        if not isinstance(rows, dict):
            return None
        # a side-file entry with no root is a settled mark, not a parked row
        for r in rows.values():
            if isinstance(r, dict) and r.get("root"):
                roots[r["root"]] = roots.get(r["root"], True) and r.get("rest") is True
    return roots


_CONTRACT_CV = {"TXF": 200, "MXF": 50, "TMF": 10}


def _lots_basis(lots, cv):
    """[lo, hi) of the exposure (index points × TWD) a lot count can stand for
    under the page's conversion: half-up to the nearest lot, at least 1."""
    lo = 0.0 if lots == 1 else (lots - 0.5) * cv
    return lo, (lots + 0.5) * cv


def _check_contract_exposure(name, old_lots, old_root, new_lots, new_root, symbol_root):
    """A switch keeps the exposure (design §契約 1): the new lots must be what
    some exposure behind the old lots converts to — the page converts from the
    last TYPED lots, so any basis that rounds to the stored count is valid.
    Unconverted lots (20 TMF sent back as 20 TXF) are refused. Skipped when
    either side is 0: nothing held or nothing to buy."""
    try:
        old_lots, new_lots = float(old_lots or 0), float(new_lots or 0)
    except (TypeError, ValueError):
        return
    if old_lots <= 0 or new_lots <= 0:
        return
    old_root, new_root = old_root or symbol_root, new_root or symbol_root
    if old_root not in _CONTRACT_CV or new_root not in _CONTRACT_CV:
        return
    a_lo, a_hi = _lots_basis(old_lots, _CONTRACT_CV[old_root])
    b_lo, b_hi = _lots_basis(new_lots, _CONTRACT_CV[new_root])
    if max(a_lo, b_lo) < min(a_hi, b_hi) and new_lots == int(new_lots):
        return
    raise ValueError(
        f"CONTRACT_EXPOSURE_MISMATCH: 「{name}」從 {old_lots:g} 口 {old_root} 換成 {new_lots:g} 口 "
        f"{new_root},曝險對不上(換合約不換曝險)——換合約和改口數請分兩次儲存")


ROLLOVER_PATH_NAME = "contract_rollover.json"  # = lib/portfolio._ROLLOVER_PATH


ROLLOVER_DONE_NAME = "contract_rollover_done.json"  # = lib/portfolio._ROLLOVER_DONE_PATH (lib writes it)


def _read_state_json(name):
    path = os.path.join(WORKSPACE_STATE, name)
    try:
        raw = atomic_file.load_json(path)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def _rollover_done():
    """{strategy: record id} of the switches finished — the lib's done-marks. One account: state/'s file.
    Several (coexist spec §6 Q3): each account's process marks its own (state/accounts/<id>/, the
    original account's too — an account that holds nothing of a strategy marks it at once), and a record
    is finished when every bound account that can hold a TW futures family (a TW broker, paper) marks it;
    with none such, every record is. None = a mark file unreadable."""
    if not _multi_account():
        return _read_state_json(ROLLOVER_DONE_NAME)
    marks = []
    # only the accounts that can hold a TW futures family (a TW broker, paper): a crypto account never
    # trades one, and one not running would never mark it
    rows = _account_rows()
    # no reconciler marks for these: not run here, or a broker before its first login (lib/accounts.asleep)
    off = set(_unrunnable([a for a, r in rows.items() if r.get("bound")])) | venue_traits.dormant(WORKSPACE)
    for acct in sorted(a for a, r in rows.items() if r.get("bound") and a not in off
                       and _one_per_machine(venue_traits.venue_of(a))):
        m = _read_state_json(os.path.join("accounts", acct, ROLLOVER_DONE_NAME))
        if m is None:
            return None
        marks.append(m)
    if not marks:   # no account here can hold one: every open record has nothing left to roll
        recs = _read_state_json(ROLLOVER_PATH_NAME) or {}
        return {n: r.get("id", r.get("at")) for n, r in recs.items() if isinstance(r, dict)}
    return {n: v for n, v in marks[0].items() if all(m.get(n) == v for m in marks[1:])}


def _record_rollovers(prev, new, clean, prev_amounts):
    """state/contract_rollover.json = {strategy: {from, to, at}}: the switches
    whose old contract may still hold the strategy's lots. This runtime is its
    only writer; lib/portfolio marks a record finished in its own file
    (contract_rollover_done.json, {strategy: record id}) once the round's config trades
    the strategy where `to` says and the old contract has nothing left to close —
    a finished record is treated as absent here and dropped. Rules:
      - a switch with no open record: {from: old contract, to: new, at: now}
      - a switch with one open: `from` stays (the middle contract's entry was
        held, nothing reached it), `to` and `at` follow; back to `from` drops it
      - unpicked: an open record keeps its `from` with `to` null (nothing to
        open, the old contract still closing); a member that traded an override
        gets {from: that contract, to: null} — so re-picking and switching
        starts from where its lots are, not from its SYMBOL
      - a save that changes nothing leaves it (`at` too)
    Unreadable record or done file: refused, the files left as they are (the lib
    holds every family entry meanwhile)."""
    recs, done = _read_state_json(ROLLOVER_PATH_NAME), _rollover_done()
    if recs is None or done is None:
        touches = any((prev.get(n) or "") != (new.get(n) or "") for n in clean) or any(
            n not in clean and prev.get(n) for n in prev_amounts)
        if not touches:
            return  # nothing for the record to say (an amount 0 to flatten always saves)
        raise RuntimeError("CONTRACT_RECORD_UNREADABLE: 換倉紀錄讀不出來,這次換合約不儲存——請稍後再試")
    open_recs = {n: r for n, r in recs.items() if isinstance(r, dict)
                 and not (done.get(n) is not None and done.get(n) == r.get("id", r.get("at")))}
    out = {n: dict(r) for n, r in open_recs.items()}
    now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())

    def stamp(rec):  # `id` is what a done-mark matches; `at` is for people
        return dict(rec, at=now, id=uuid.uuid4().hex)
    for name in set(clean) | set(prev_amounts) | set(out):
        root = _txf_root(_strategy_futures_symbol(name))
        rec = out.get(name)
        if name not in clean:
            if rec is not None:
                if rec.get("to") is not None:
                    out[name] = stamp(dict(rec, to=None))
            elif name in prev_amounts and root and prev.get(name) not in (None, root):
                out[name] = stamp({"from": prev[name], "to": None})
            continue
        if root is None:
            continue
        cur = new.get(name) or root
        if rec is not None:
            if rec["from"] == cur:
                out.pop(name)
            elif rec.get("to") != cur:
                out[name] = stamp(dict(rec, to=cur))
            continue
        old = prev.get(name) or root
        if old != cur:
            out[name] = stamp({"from": old, "to": cur})
    if out == recs:
        return
    try:
        os.makedirs(WORKSPACE_STATE, exist_ok=True)
        with atomic_file.replacing(os.path.join(WORKSPACE_STATE, ROLLOVER_PATH_NAME)) as f:
            json.dump(out, f, indent=2)
    except OSError as e:
        raise RuntimeError(f"contract rollover record not written ({type(e).__name__}) — try again")


def _contracts_for_save(args, clean, prev_amounts, cfg):
    """{strategy: TXF|MXF|TMF} to store with this amounts save — only entries
    that differ from the strategy's SYMBOL. Raises ValueError("CODE: …") before
    anything is written (amounts and contracts are one atomic save: a lot count
    means nothing without its contract).

    `contracts` absent (a client that predates it) keeps what is saved, pruned to
    this save's members. Present = the whole map, validated per name. A change
    reaches the account through the reconciler's rollover (lib/portfolio:
    the old root's close first, the new root's entry the round after it
    filled); the refusals below are the cases where that would not happen
    cleanly."""
    prev = _saved_contracts(cfg)
    if "contracts" not in args:
        out = {k: v for k, v in prev.items() if k in clean
               and _txf_root(_strategy_futures_symbol(k)) not in (None, v)}
    else:
        raw = args.get("contracts")
        if not isinstance(raw, dict) or len(raw) > 200:
            raise ValueError("BAD_CONTRACT: contracts needs a {strategy: TXF|MXF|TMF} mapping")
        out = {}
        for k, v in raw.items():
            if v not in _TXF_ASSET_SPECS:
                raise ValueError(f"BAD_CONTRACT: 「{k}」的合約只能是 TXF／MXF／TMF")
            if k not in clean:
                raise ValueError(f"BAD_CONTRACT: 「{k}」不在這次儲存的策略裡")
            root = _txf_root(_strategy_futures_symbol(k))
            if root is None:
                raise ValueError(f"NOT_TXF_FAMILY: 「{k}」不是台指期策略,不能換合約")
            if root == v:
                continue
            if not _strategy_has_interval(k) or _strategy_is_portfolio(k):
                raise ValueError(f"CONTRACT_TYPE: 「{k}」不是單一標的的訊號策略(Type A),不能換合約")
            out[k] = v
    changed = {k for k in set(out) | set(prev)
               if k in clean and out.get(k) != prev.get(k)}
    funded = {k for k in out if clean.get(k, 0) > 0}
    if not changed and not funded:
        return out
    import portfolio_reporter  # same runtime dir
    if changed and not portfolio_reporter.can_switch_contract():
        raise ValueError("CONTRACT_NEEDS_UPDATE: 下單沒在跑,或這台機器的下單程式還不支援換合約——"
                         "請先更新 blave agent 並啟動下單,再換合約")
    if funded and portfolio_reporter.contract_override_broken():
        raise ValueError("CONTRACT_NEEDS_UPDATE: 這台機器的下單程式不支援已設定的合約——"
                         "請先更新 blave agent;更新完成、下單重新啟動後再儲存")
    for k in sorted(changed):
        _check_contract_exposure(k, prev_amounts.get(k), prev.get(k), clean.get(k),
                                 out.get(k), _txf_root(_strategy_futures_symbol(k)))
    # an entry on the new contract is due: it may still hold the old one (a
    # previous amount 0 whose close has not filled counts too)
    rolling = {k for k in changed if clean.get(k, 0) > 0}
    if not rolling:
        return out
    # HALT (Wei 10-14): accepted when the code that trades freezes a rollover
    # whole while halted — neither contract trades until 啟動下單 lifts HALT,
    # then close first, open next. Older code would close the old one and deny
    # the new one: refused there.
    if (os.path.exists(os.path.join(WORKSPACE_STATE, "HALT"))
            and not portfolio_reporter.can_hold_rollover_in_halt()):
        raise ValueError("CONTRACT_HALTED: 下單已停止,這台機器的下單程式還不能在停止中暫緩換倉——"
                         "請先更新 blave agent,或先啟動下單再換")
    try:
        gate = atomic_file.load_json(os.path.join(WORKSPACE_STATE, "signal_gate.json"))
    except (OSError, ValueError):
        gate = {}
    def keys_of(name):
        root = _txf_root(_strategy_futures_symbol(name))
        return {prev.get(name) or root, out.get(name) or root} - {None}

    # a waiting strategy holds its whole key as is (lib/portfolio signal gate):
    # the rollover would open the new contract without closing the old one
    waiting = sorted(n for n in (gate if isinstance(gate, dict) else {}) if n in clean)
    for k in sorted(rolling):
        hit = next((n for n in waiting if keys_of(n) & keys_of(k)), None)
        if hit:
            raise ValueError(f"CONTRACT_GATED: 「{hit}」在等新訊號才進場,同一個合約這時換不了——"
                             "請等它進場後再換")
    parked = _pending_sent_roots()
    for k in sorted(rolling):
        hit = None if parked is None else [parked[r] for r in keys_of(k) if r in parked]
        if hit and all(hit):
            raise ValueError(f"CONTRACT_HALTED: 「{k}」的合約有平倉只成交一部分，下單已停止。先啟動下單再換")
        if hit is None or hit:
            raise ValueError(f"CONTRACT_PARKED: 「{k}」的合約還有券商未回報成交的委託,"
                             "請等對帳確認後再換")
    return out


_TW_MARKETS = {"tw_index_futures": "台指期", "tw_stock_futures": "個股期貨", "tw_stock": "台股"}
_VENUE_NAMES = {"binance": "Binance", "bingx": "BingX", "okx": "OKX", "bybit": "Bybit",
                "gateio": "Gate.io", "stockcoin": "StockCoin", "bitget": "Bitget",
                "bitunix": "Bitunix", "coinw": "CoinW", "kucoin": "KuCoin", "hyperliquid": "Hyperliquid"}


def _strategy_source(name):
    for path in (os.path.join(WORKSPACE, "strategies", name, "strategy.py"),
                 os.path.join(WORKSPACE, "strategies", name + ".py")):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            continue
    return None


def _us_job(name, venue):
    """(the US refusal decided from the source alone, or None; the US read the save's child
    makes for it, or None) — see _us_signal_refusal."""
    import strategy_reporter  # same runtime dir; reads the file, never runs it
    src = _strategy_source(name)
    if src is None:
        return None, None
    fetchers, symbol = strategy_reporter._referenced_fetchers(src)
    if "fetch_usstock_price" not in fetchers:
        return None, None
    if _strategy_is_portfolio(name) or strategy_reporter.strategy_type(src) == "C":
        return (f"US_SYMBOL: 「{name}」是投資組合(Type C)策略,美股訊號目前只能用單一標的策略下單"
                "——請取消勾選後再儲存"), None
    if not _strategy_has_interval(name):
        # Type B runs from cron without lib.runner's us_live_strategy scope: every tick would be
        # UsStockNotHere while the page shows it live
        return (f"US_SYMBOL: 「{name}」是 Type B 策略,美股訊號只能用 Type A 單一標的策略下單"
                "——請取消勾選後再儲存"), None
    crypto = venue if venue and venue != "paper" and venue_traits.get(venue_traits.venue_of(venue), "perp") else None
    return None, {"kind": "us", "key": name, "symbol": symbol, "venue": crypto,
                  "tickers": sorted(strategy_reporter.usstock_tickers(src) or ())}


def _us_signal_refusal(name, venue, reads):
    """The save's half of the US-stock rule (lib.data._us_live_gate is the tick's): a strategy
    whose prices include fetch_usstock_price trades (desktop or cloud) only as a Type A whose SYMBOL
    is the ticker's Binance stock perp (lib.stock_perps.us_signal_refusal), and — routed to a
    crypto exchange — only where that exchange lists the perp. The refusal sentence, or None.
    Binance's list or the exchange's contract list unreadable, or the save's budget spent
    (`reads`, _SaveReads) → that part is not judged (the order is refused later as
    symbol_unavailable), like the TW checks' fail-open."""
    why, job = _us_job(name, venue)
    if why or job is None:
        return why
    r = reads.get(job) or {}
    if isinstance(r.get("why"), str) and r["why"]:
        return f"US_SYMBOL: 「{name}」{r['why']}——請改好後再儲存,或取消勾選"
    sym = str(job["symbol"]).strip().upper()
    label = _VENUE_NAMES.get(venue, venue)
    if r.get("venue") == "unavailable":
        return (f"US_VENUE: 「{name}」的下單標的 {sym} 在 {label} 沒有對應的股票永續——"
                "請改綁有這檔的交易所,或取消勾選後再儲存")
    if r.get("venue") == "crypto":
        return (f"US_VENUE: 「{name}」的下單標的 {sym} 在 {label} 是加密幣、不是股票永續——"
                "請改綁有這檔股票永續的交易所,或取消勾選後再儲存")
    return None


def _fx_refusal(name):
    """Forex is backtest-only (lib.data.fetch_forex_price refuses every live tick): a picked
    strategy whose prices include it — as a filter on another market too — is refused on any
    venue, paper included, at any amount. The refusal sentence, or None."""
    import strategy_reporter  # same runtime dir; reads the file, never runs it
    src = _strategy_source(name)
    if src is None:
        return None
    fetchers, _ = strategy_reporter._referenced_fetchers(src)
    if "fetch_forex_price" not in fetchers:
        return None
    return f"FX_NO_LIVE: 「{name}」用到外匯日線,外匯目前只能回測、沒有下單管道——請取消勾選後再儲存"


def _mc_data_refusal(name):
    """The user's MultiCharts history does not update itself (lib.data.fetch_mc_bars refuses every live tick): a
    picked strategy that reads it, in strategy.py or any helper file beside it, is refused on any venue, paper
    included, at any amount. The refusal sentence, or None."""
    texts, base = [_strategy_source(name) or ""], os.path.join(WORKSPACE, "strategies", name)
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in ("versions", "__pycache__")]
        for f in files:
            if f.endswith(".py"):
                try:
                    texts.append(atomic_file.read_bytes(os.path.join(root, f)).decode("utf-8", "replace"))
                except OSError:
                    continue
    if not strategy_transfer.uses_mc_data(texts):
        return None
    return f"MC_DATA: 「{name}」用到 MultiCharts 的歷史資料，只能回測。到「選擇策略」取消勾選後再儲存。"


# lib/portfolio._MARKET_RE / strategy_market: the reconciler's spot-or-swap, off the source
_MARKET_CONST_RE = re.compile(r'^\s*MARKET\s*=\s*["\']([a-z]+)["\']', re.M)
# lib/stock_perps renames Binance stock perps on these; with Binance unreadable their lib falls
# back to the plain name, which they do not list — a refusal there would be a false one
_STOCK_RENAMING_VENUES = ("bybit", "bingx", "bitget")
# one budget for the whole save's exchange reads (_SaveReads), US and listing together: the desktop
# waits 20 s and the web 18 s for the ack, and the refusal reaches the user only through it
_VENUE_SYMBOL_BUDGET_S = 5
_VENUE_SYMBOL_SHOWN = 5


def _venue_symbols(name):
    """(symbols, 'swap' | 'spot') the strategy orders, read off disk: a Type C's latest weight
    keys (state.json, else backtest_state.json), every key — a 0 weight today is a later entry
    — or a Type A's SYMBOL. Dashless upper, as the reconciler orders them (lib/portfolio).
    ((), None) = nothing to judge."""
    src = _strategy_source(name)
    if src is None:
        return (), None
    m = _MARKET_CONST_RE.search(src)
    market = m.group(1) if m else "swap"
    if not _strategy_is_portfolio(name):
        sym = (_strategy_futures_symbol(name) or "").replace("-", "")
        return ((sym,), market) if sym else ((), None)
    for fname in ("state.json", "backtest_state.json"):
        try:
            doc = atomic_file.load_json(os.path.join(WORKSPACE, "strategies", name, fname), encoding="utf-8")
        except (OSError, ValueError):
            continue
        w = doc.get("weights") if isinstance(doc, dict) else None
        if isinstance(w, dict) and w:
            keys = {str(s).strip().replace("-", "").upper() for s in w}
            return sorted(keys - {""}), market
    return (), None


_SAVE_READS_MARK = "@@BLAVE_SAVE_READS@@ "
_SAVE_READS_PY = (
    "import importlib, json, sys\n"
    "def fail(e):\n"
    "    return f'{type(e).__name__}: {str(e)[:120]}'\n"
    "def env():\n"
    "    return importlib.import_module('lib.venue_wiring').read_env('.env')\n"
    "def rules_of(venue, market):\n"
    "    lib = importlib.import_module('lib.order_' + venue)\n"
    "    return getattr(lib, 'get_contract_rules' if market == 'swap' else 'get_spot_rules', None)\n"
    "def us(j, out):\n"
    "    try:\n"
    "        out['why'] = importlib.import_module('lib.stock_perps').us_signal_refusal(\n"
    "            j['symbol'], j['tickers'])\n"
    "    except Exception as e:\n"
    "        out['notes'].append(['US mapping of ' + j['key'], fail(e)])\n"
    "    if out['why'] or not j['venue']:\n"
    "        return\n"
    "    sym = str(j['symbol']).strip().upper()\n"
    "    try:\n"
    "        r = rules_of(j['venue'], 'swap')(env(), sym)\n"
    "    except Exception as e:\n"
    "        if '[order_reject:symbol_unavailable]' in str(e):\n"
    "            out['venue'] = 'unavailable'\n"
    "        else:\n"
    "            out['notes'].append([sym + ' on ' + j['venue'], fail(e)])\n"
    "        return\n"
    "    if isinstance(r, dict) and r.get('equity') is False:\n"
    "        out['venue'] = 'crypto'\n"
    "def listing(j, out):\n"
    "    rules, e = rules_of(j['venue'], j['market']), env()\n"
    "    if rules is None:\n"
    "        return\n"
    "    if j['renaming'] and importlib.import_module('lib.stock_perps').binance_rows() is None:\n"
    "        out['notes'].append([j['key'] + ' on ' + j['venue'], 'Binance list unreadable'])\n"
    "        return\n"
    "    for sym in j['symbols']:\n"
    "        try:\n"
    "            rules(e, sym)\n"
    "        except Exception as x:\n"
    "            if '[order_reject:symbol_unavailable]' in str(x):\n"
    "                out['bad'].append(sym)\n"
    "            else:\n"
    "                out['notes'].append([sym + ' on ' + j['venue'], fail(x)])\n"
    "for j in json.load(sys.stdin):\n"
    "    out = {'kind': j['kind'], 'key': j['key'], 'why': None, 'venue': None, 'bad': [], 'notes': []}\n"
    "    try:\n"
    "        (us if j['kind'] == 'us' else listing)(j, out)\n"
    "    except Exception as e:\n"
    "        out['bad'] = []\n"
    "        out['notes'].append([j['key'] + ' on ' + str(j.get('venue')), fail(e)])\n"
    f"    print({_SAVE_READS_MARK!r} + json.dumps(out), flush=True)\n"
)


class _SaveReads:
    """Every exchange read one 下單設定 save makes — the US mapping and venue
    (_us_signal_refusal), the listings (_venue_symbol_refusal) — done by ONE child of the
    workspace interpreter on the first ask, killed at the save's budget. Workspace interpreter,
    as _read_bind_account_ids: the cloud bridge's venv has no `requests` (in-process, every cloud
    save went unjudged), and a custom exchange's lib is agent code that must not run in the
    process holding the keys. A read the child did not finish → None (not judged, logged)."""

    def __init__(self, jobs, budget_s):
        self._jobs = jobs  # callable → [job], built on the first ask
        self._deadline = time.monotonic() + budget_s
        self._got = None

    def get(self, job):
        if self._got is None:
            self._got = self._read(self._jobs())
        return self._got.get((job["kind"], job["key"]))

    def _read(self, jobs):
        if not jobs:
            return {}
        text, why = self._run(jobs)
        got = {}
        for line in text.splitlines():
            if not line.startswith(_SAVE_READS_MARK):
                continue
            try:
                d = _save_read_line(line[len(_SAVE_READS_MARK):])
            except (TypeError, ValueError, AttributeError) as e:
                _log(f"amounts: a save-read line dropped ({type(e).__name__}: {str(e)[:120]})")
                continue
            got[(d["kind"], d["key"])] = d
            for subject, note in d["notes"]:
                _log(f"amounts: {subject} not judged ({note[:160]})")
        for j in jobs:
            if (j["kind"], j["key"]) not in got:
                _log(f"amounts: {j['key']} ({j['kind']}) not judged ({why or 'no answer'})")
        return got

    def _run(self, jobs):
        """(the child's stdout so far, why it fell short or None). Killed with its whole tree at
        the deadline (_kill_tree: on Windows the venv launcher's interpreter is a grandchild), and
        what it printed by then is still read, one bounded second at most."""
        try:
            proc = subprocess.Popen(
                [_workspace_python(), "-c", _SAVE_READS_PY], cwd=WORKSPACE,
                env=_strategy_subprocess_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                encoding="utf-8", errors="replace", start_new_session=os.name != "nt",
                **_child_kw(stdin=subprocess.PIPE))
        except Exception as e:
            return "", f"{type(e).__name__}: {str(e)[:120]}"
        try:
            out, err = proc.communicate(json.dumps(jobs),
                                        timeout=max(0.1, self._deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            _kill_tree(proc.pid)
            try:
                out, _ = proc.communicate(timeout=1)
            except subprocess.TimeoutExpired as e:
                proc.kill()
                out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
            return out or "", "time budget"
        except Exception as e:
            proc.kill()
            return "", f"{type(e).__name__}: {str(e)[:120]}"
        if proc.returncode:
            tail = ((err or "").strip().splitlines() or [""])[-1]
            return out or "", f"child exited {proc.returncode}: {tail[:120]}"
        return out or "", None


def _save_read_line(raw):
    """One result line of _SAVE_READS_PY, shape-checked: workspace code shares the child's
    stdout, and a bad line must drop that read (not judged), never fail the save."""
    d = json.loads(raw)
    if not isinstance(d, dict) or d.get("kind") not in ("us", "listing") or not isinstance(d.get("key"), str):
        raise ValueError("not a result")
    why, venue, bad, notes = d.get("why"), d.get("venue"), d.get("bad", []), d.get("notes", [])
    if not (why is None or isinstance(why, str)) or not (venue is None or isinstance(venue, str)):
        raise TypeError("why / venue")
    if not isinstance(bad, list) or not all(isinstance(x, str) for x in bad):
        raise TypeError("bad")
    if not isinstance(notes, list) or not all(
            isinstance(n, list) and len(n) == 2 and all(isinstance(x, str) for x in n) for n in notes):
        raise TypeError("notes")
    return {"kind": d["kind"], "key": d["key"], "why": why, "venue": venue, "bad": bad, "notes": notes}


def _listing_job(name, venue):
    """The listing read _venue_symbol_refusal needs for a newly funded strategy, or None (paper,
    no route, no symbols yet: nothing to judge)."""
    if not venue or venue == "paper" or not venue_traits.get(venue_traits.venue_of(venue), "perp"):
        return None
    syms, market = _venue_symbols(name)
    if not syms or market not in ("swap", "spot"):
        return None
    return {"kind": "listing", "key": name, "venue": venue, "market": market, "symbols": list(syms),
            "renaming": market == "swap" and venue in _STOCK_RENAMING_VENUES}


def _save_read_jobs(pairs, newly_funded):
    """_SaveReads' job list for one save, `pairs` = [(strategy, venue)] (one per strategy unless it is
    split across accounts): the US reads first (asked first), then the listings; each job once."""
    us = [_us_job(k, v)[1] for k, v in pairs]
    listing = [_listing_job(k, v) for k, v in sorted(pairs, key=lambda p: (p[0], str(p[1]))) if k in newly_funded]
    out, seen = [], set()
    for j in us + listing:
        if j and (j["kind"], j["key"]) not in seen:
            seen.add((j["kind"], j["key"]))
            out.append(j)
    return out


def _venue_symbol_refusal(name, venue, reads):
    """A newly funded strategy whose symbols the bound crypto exchange does not list — the
    refusal sentence, or None. Only the lib's own [order_reject:symbol_unavailable] refuses;
    paper, no route, no symbols yet, a list that cannot be read, Binance unreadable on a
    renaming venue, or the save's budget (`reads`, _SaveReads) running out are not judged (the
    tick's instrument checks and backoff still stand). No other name is suggested: XAUT and XAU
    are different instruments."""
    job = _listing_job(name, venue)
    r = (reads.get(job) if job else None) or {}
    bad = [s for s in r.get("bad") or () if isinstance(s, str)]
    if not bad:
        return None
    market = job["market"]
    label = _VENUE_NAMES.get(venue, venue)
    shown = "、".join(bad[:_VENUE_SYMBOL_SHOWN]) + (f" 等 {len(bad)} 檔" if len(bad) > _VENUE_SYMBOL_SHOWN else "")
    what = "現貨" if market == "spot" else "合約"
    return (f"VENUE_SYMBOL: 「{name}」的下單標的 {shown} 在 {label} 沒有可下單的{what}。"
            f"請 agent 改成 {label} 上有的標的，或取消勾選後再儲存。")


def _strategy_market_of(name):
    """strategy_reporter.strategy_market of the strategy's file (folder or single-file layout),
    None when unreadable or not decidable."""
    import strategy_reporter  # same runtime dir; reads the file, never runs it
    for path in (os.path.join(WORKSPACE, "strategies", name, "strategy.py"),
                 os.path.join(WORKSPACE, "strategies", name + ".py")):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                return strategy_reporter.strategy_market(f.read())
        except OSError:
            continue
        except Exception:
            return None
    return None


def _held_keys():
    """Keys with a non-zero row in the last reconcile snapshot (`actual` and the bot's
    `ledger`), or None when the snapshot cannot be read."""
    try:
        snap = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "last_reconcile.json"))
    except FileNotFoundError:
        return set()
    except (OSError, ValueError):
        return None
    held = set()
    for part in ("actual", "ledger"):
        rows = snap.get(part) if isinstance(snap, dict) else None
        for k, row in (rows or {}).items() if isinstance(rows, dict) else ():
            try:
                if isinstance(row, dict) and float(row.get("size") or 0):
                    held.add(str(k))
            except (TypeError, ValueError):
                held.add(str(k))
    return held


def _prune_removed_specs(specs, members, contracts):
    """Drop asset_specs of strategies no longer in the 下單設定 — but only once nothing is
    held on the key they traded: the close-on-removal of a lot position is valued with the
    removed strategy's spec (lib/portfolio.removed_asset_specs; paper refuses a lot fill
    without contract_value), so while the snapshot still shows a position there, or cannot be
    read, or the key cannot be told, the spec stays and a later save prunes it."""
    held = _held_keys()
    for name in [n for n in specs if n not in members]:
        if held is None:
            return
        sym = None
        for fname in ("state.json", "stats.json"):
            try:
                doc = atomic_file.load_json(os.path.join(WORKSPACE, "strategies", name, fname),
                                            encoding="utf-8")
                sym = (doc or {}).get("symbol")
            except (OSError, ValueError, AttributeError):
                continue
            if sym:
                break
        if not isinstance(sym, str) or not sym.strip():
            if os.path.isdir(os.path.join(WORKSPACE, "strategies", name)):
                continue   # a strategy whose key cannot be told: keep its spec
            specs.pop(name, None)   # strategy deleted: nothing can trade under that name again
            continue
        sym = sym.replace("-", "").upper()
        keys = {sym, sym + "@spot", (contracts or {}).get(name) or sym}
        if not keys & held:
            specs.pop(name, None)


def _file_snapshot(path):
    try:
        return atomic_file.read_bytes(path)
    except FileNotFoundError:
        return None


def _file_restore(path, data):
    """Put `path` back as _file_snapshot saw it (None = it did not exist). The removal retries
    like atomic_file.replace_retry (Windows: a reader holding the file is a transient
    sharing violation); raises if it still cannot."""
    if data is None:
        for delay in atomic_file.REPLACE_RETRY_DELAYS:
            try:
                os.remove(path)
                return
            except FileNotFoundError:
                return
            except PermissionError:
                time.sleep(delay)
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    with atomic_file.replacing(path, "wb") as f:
        f.write(data)


AMOUNTS_HOLD_NAME = "hold.amounts"   # state/execution/: manager/reconciler._update_hold reads hold*


def _settings_alarm(unsafe, what, err):
    """A failed save could not be rolled back. `unsafe` = the files now trade what the page
    says was NOT saved (a first save's config left with no mirror): HALT (source settings —
    the platform keeps that halt at P3, the event is the one P1) and a P1 event. Otherwise the
    mirror, which is what trades, is still the old one: a P2 event — the config and mirror
    disagree until the next save. Classes in .claude/docs/notifications.md."""
    import events
    if unsafe:
        try:
            from lib.guard import trip_halt
            _in_workspace(trip_halt, f"settings save failed and could not be undone ({what})", "settings")
        except Exception as e:
            _log(f"settings-unsafe halt failed: {type(e).__name__}: {e}")
    try:
        events.append("settings_unsafe" if unsafe else "settings_rollback_failed",
                      {"what": what, "error": f"{type(err).__name__}"})
    except Exception as e:
        _log(f"settings event not written: {type(e).__name__}: {e}")


def _save_amounts_all_or_nothing(path, cfg, write_rollovers, write_mirror):
    """A 下單設定 save lands whole or not at all (Windows e2e 10-14 C4: the config write hit
    WinError 5 after the mirror had landed — the page said 沒有接受, the reconciler, which takes
    amounts from the mirror, bought the new amounts anyway).

    lib/portfolio.load_portfolio_config takes amounts / routing / contracts from the UI mirror
    when it exists, so the MIRROR is what trades: it is written LAST — config first, then the
    mirror (this replaces the old P2-2 order, mirror first, whose only reason was that a round
    triggered by the config write would otherwise read the old mirror; the hold below covers
    that). The rollover record goes first (a round that sees the new contract must find it).
    Any failure restores what was already written (the record, then the config; a removal
    retries like a replace) and raises SAVE_FAILED. A restore that still fails is an alarm:
    a first save's config left without a mirror would trade on its own — HALT + P1; anything
    else leaves the old mirror in charge — P2 (_settings_alarm).
    While the writes run, state/execution/hold.amounts ("<pid> <epoch>") keeps the reconciler
    from starting a round (manager/reconciler._update_hold reads every hold*; it removes one
    whose pid is gone, so a listener killed mid-save does not stop trading for 15 minutes).
    This file is ours alone — the workspace update's hold is another file. Best-effort (a
    round in between would read the old mirror: old amounts)."""
    rpath = os.path.join(WORKSPACE_STATE, ROLLOVER_PATH_NAME)
    hold = os.path.join(WORKSPACE_STATE, "execution", AMOUNTS_HOLD_NAME)
    made_hold = False
    try:
        os.makedirs(os.path.dirname(hold), exist_ok=True)
        with open(hold, "w") as f:
            f.write(f"{os.getpid()} {int(time.time())}")
        made_hold = True
    except OSError as e:
        _log(f"amounts save: reconciler hold not written ({type(e).__name__}) — saving without it")
    try:
        r_before, c_before = _file_snapshot(rpath), _file_snapshot(path)
        mirror_existed = os.path.exists(os.path.join(WORKSPACE, "manager", "amounts.ui.json"))
        write_rollovers()   # one atomic write or none; its own refusals (CONTRACT_…) go out as they are
        done = ["rollover"]
        try:
            with atomic_file.replacing(path) as f:  # atomic: the reconciler mtime-watches + json-loads this
                json.dump(cfg, f, indent=2)
            done.append("config")
            write_mirror()
        except Exception as e:
            stuck, last = [], None
            for what, p, before in (("config", path, c_before), ("rollover", rpath, r_before)):
                if what not in done:
                    continue
                try:
                    if _file_snapshot(p) == before:
                        continue   # written back unchanged
                    _file_restore(p, before)
                except OSError as e2:
                    _log(f"amounts save: {what} not rolled back ({type(e2).__name__}: {e2})")
                    stuck.append(what)
                    last = e2
            if stuck:   # one alarm per save; only a config with no mirror beside it trades on its own
                _settings_alarm("config" in stuck and not mirror_existed, "+".join(stuck), last)
            _log(f"amounts save failed: {type(e).__name__}: {e}")
            raise RuntimeError("SAVE_FAILED: 設定檔暫時寫不進去（檔案正被占用），這次什麼都沒改——"
                               "請再存一次") from None
    finally:
        if made_hold:
            try:
                os.remove(hold)
            except OSError:
                pass


def _prejoin_state_current(name, mtime, now):
    """A Type A/C state.json written after its latest bar boundary (the bar wait_for_bar
    expects, epoch-floored the same way) by the strategy.py on disk now: nothing newer to
    compute. A Type B, an unreadable INTERVAL or strategy.py, or an older file: not current."""
    import portfolio_reporter  # same runtime dir
    td = portfolio_reporter._ac_interval(name)
    if td is None:
        return False
    step = td.total_seconds()
    try:
        code = os.path.getmtime(os.path.join(WORKSPACE, "strategies", name, "strategy.py"))
    except OSError:
        return False
    return mtime >= (now // step) * step and mtime >= code


def _mirror_members():
    """(valid, funded names) of the UI mirror, judged the way lib/portfolio._load_ui_mirror
    judges it (runtime never imports the workspace lib): valid = the reconciler takes its
    `amounts` over the config's; funded = names it trades there (amount > 0 — a $0 name holds
    nothing, and setting its state aside closes nothing). Absent, corrupt or the wrong shape
    is (False, set()) there and here; a file that cannot be opened refuses the save."""
    try:
        raw = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "amounts.ui.json"), encoding="utf-8")
    except FileNotFoundError:
        return False, set()
    except PermissionError as e:
        raise RuntimeError("SAVE_FAILED: 設定檔暫時讀不到（檔案正被占用），這次什麼都沒改——"
                           "請再存一次") from e
    except (OSError, ValueError):
        return False, set()
    try:
        amounts, exchanges = raw.get("amounts"), raw.get("exchanges")
        if not isinstance(amounts, dict) or not isinstance(exchanges, dict):
            return False, set()
        amounts = {str(k): float(v) for k, v in amounts.items()}
        if "contracts" in raw and not isinstance(raw.get("contracts"), dict):
            return False, set()
    except (AttributeError, TypeError, ValueError):
        return False, set()
    return True, {k for k, v in amounts.items() if v > 0}


def _retire_prejoin_signals(joining):
    """Outside `amounts` a strategy is not scheduled, so its state.json is whatever its last
    run wrote — days old after an unpick, or an agent's one-off signal run. The save that adds
    it back used to trade that position within one reconciler round, before any new signal
    (audit B3: the 0.1.26 picker saves membership and amount together, so every re-add hit it).
    Before the config write, a joining strategy whose state.json is not current moves it to
    state.json.prejoin (no state = no target, lib/portfolio) and loses its wait_for_bar record,
    so the scheduler computes the current bar within a minute. A current state keeps both: its
    record either says this bar is done (the state is that run's) or lets the next tick run
    anyway, and deleting it would recompute on data a member is not yet trading — on a TW daily
    bar that closes after the epoch cut, an entry and its reversal minutes apart.
    A state.json that cannot be read or moved refuses the save; nothing has been written yet."""
    now = time.time()
    for name in sorted(joining):
        src = os.path.join(WORKSPACE, "strategies", name, "state.json")
        try:
            if _prejoin_state_current(name, os.path.getmtime(src), now):
                continue
            atomic_file.replace_retry(src, src + ".prejoin")
        except FileNotFoundError:
            continue
        except OSError as e:
            raise RuntimeError(
                f"SAVE_FAILED: 「{name}」上一次的訊號檔暫時讀不到或移不開（檔案正被占用），"
                "這次什麼都沒改——請再存一次") from e
        try:
            os.remove(os.path.join(WORKSPACE_STATE, "bar_wait", f"{name}.json"))
        except FileNotFoundError:
            pass
        except OSError as e:
            _log(f"prejoin: bar_wait record of {name} not removed ({type(e).__name__})")


def _sinopac_trades():
    """永豐 is a real TW futures route here: its futures gate open and bound through the connect
    flow (sinopac_service.bound: the vault sentinels; the rule its worker starts by). The odd-lot
    era left plain sinopac_* keys on some machines: they route but never trade (dormant), and their
    saves must not be refused. Not venue_traits.dormant: its marker is written by the worker's first
    start, after the connect flow's first save."""
    if "futures" not in venue_traits.verified_modes(venue_traits.SINOPAC):
        return False
    try:
        return sinopac_service.bound(WORKSPACE) is True
    except Exception:
        return False


def _fubon_trades():
    """_sinopac_trades for 富邦."""
    return ("futures" in venue_traits.verified_modes(venue_traits.FUBON)
            and fubon_service.bound(WORKSPACE) is True)


def _stale_backtest_refusal(name):
    """STALE_BACKTEST: the strategy file is not the code of its last successful backtest. A refused backtest
    (look-ahead, pinned END, settlement mask) leaves the previous stats.json in the picker; funding it would trade
    the refused code. Compared against the versions index (a version is minted only by a successful backtest;
    stats.json is rewritten by any 更新績效 of an unfunded member), read-only and without importing workspace
    code (same reads as _refresh_plan / _file_is_version). Every venue, paper included. Not judged (fail-open):
    never versioned, index unreadable, no stored hash to compare, Type B (no run(), no index). The comparison is
    strategy_reporter.backtest_stale, the same one the report's stale_backtest list (the picker's mark) uses."""
    import strategy_reporter
    if not _strategy_has_interval(name) or not strategy_reporter.backtest_stale(name):
        return None
    return (f"STALE_BACKTEST: 「{name}」的程式在最後一次回測之後改過,要先回測成功才能自動下單"
            "——到「選擇策略」取消勾選後再儲存,或請 agent 重跑回測")


def _scoped_sum(allocations, name):
    """The dollars `name` has on added accounts (`allocations` cells of a `<venue>__aN` id; bad = 0)."""
    row = (allocations or {}).get(name) if isinstance(allocations, dict) else None
    total = 0.0
    for a, v in (row.items() if isinstance(row, dict) else ()):
        if _SCOPED_ARG_RE.fullmatch(str(a)):
            try:
                f = float(v)
            except (TypeError, ValueError):
                continue
            total += f if f > 0 else 0.0
    return total


def _allocations_save(raw):
    """`amounts {allocations}` → (amounts, exchanges, allocations | None) (spec §3.5). Every account named
    must be bound here (NO_ACCOUNT otherwise). `amounts` = the original account's share (0 for a strategy
    only other accounts trade, so it stays a member); `exchanges` = its venue, "" with no original
    account. `allocations` is written only while an added account is bound: with one account left the
    save is a one-account config, as before (the shape the pages send then too)."""
    if not isinstance(raw, dict) or len(raw) > 200:
        raise ValueError("allocations needs a {strategy: {account: dollars}} mapping")
    rows = _account_rows()
    bound = {a for a, r in rows.items() if r.get("bound")}
    legacy = sorted(a for a in bound if not _SCOPED_ARG_RE.fullmatch(a))
    if len(legacy) > 1:
        raise ValueError("BAD_ROUTE: two exchanges are bound here as the original account "
                         f"({', '.join(legacy)}) — remove one on the 自動下單 page first")
    legacy = legacy[0] if legacy else None
    amounts, exchanges, cells = {}, {}, {}
    for name, row in raw.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
            raise ValueError("bad strategy name")
        if not isinstance(row, dict) or len(row) > 32:
            raise ValueError("allocations needs a {strategy: {account: dollars}} mapping")
        clean_row = {}
        for acct, v in row.items():
            if acct not in bound:
                raise ValueError(f"NO_ACCOUNT: {acct} is not an account on this machine")
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise ValueError("amounts must be numbers")
            if isinstance(v, bool) or not (0 <= f < 1e12):
                raise ValueError("amounts must be finite and >= 0")
            clean_row[acct] = round(f, 2)
        cells[name] = clean_row
        amounts[name] = clean_row.get(legacy, 0.0) if legacy else 0.0
        exchanges[name] = venue_traits.venue_of(legacy) if legacy else ""
    keep = any(_SCOPED_ARG_RE.fullmatch(a) for a in bound)
    return amounts, exchanges, (cells if keep else None)


def _wait_account_arg(args):
    """`amounts {allocations, wait_account}`: the account id, or a refusal with nothing written."""
    acct = _account_arg(args["wait_account"])
    if "allocations" not in args or "amounts" in args or args.get("if_idle"):
        raise ValueError("wait_account goes with allocations only")
    if not _multi_account():
        raise ValueError("NOT_MULTI_ACCOUNT: this machine has one exchange account")
    _known_account(acct)
    import portfolio_reporter  # same runtime dir
    if not portfolio_reporter.can_wait_account():
        raise ValueError("WAIT_ACCOUNT_UNSUPPORTED: 這台機器的程式還不能等新訊號,這次什麼都沒改——請先更新")
    rows = args["allocations"]
    if not isinstance(rows, dict) or not any(isinstance(r, dict) and acct in r for r in rows.values()):
        raise ValueError("bad wait_account: the account has no cell in allocations")
    return acct


def _account_cells(doc, acct):
    """{strategy: dollars} of one account in a config-shaped dict: an added account's `allocations` cells,
    the original account's `amounts`. A cell that is not a number is 0."""
    if _SCOPED_ARG_RE.fullmatch(acct):
        rows = doc.get("allocations") if isinstance(doc.get("allocations"), dict) else {}
        cells = {n: r.get(acct, 0) for n, r in rows.items() if isinstance(r, dict)}
    else:
        cells = doc.get("amounts") if isinstance(doc.get("amounts"), dict) else {}
    out = {}
    for n, v in cells.items():
        try:
            f = float(v)
        except (TypeError, ValueError):
            f = 0.0
        out[n] = f if math.isfinite(f) else 0.0
    return out


def _traded_config(cfg):
    """What the reconcilers size from: the UI mirror when it is valid, else `cfg` (lib/portfolio.
    load_portfolio_config). A mirror that cannot be opened refuses the save."""
    try:
        ui = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "amounts.ui.json"), encoding="utf-8")
    except (FileNotFoundError, ValueError):
        return cfg
    except OSError as e:
        raise RuntimeError("SAVE_FAILED: 設定檔暫時讀不到（檔案正被占用），這次什麼都沒改——"
                           "請再存一次") from e
    return ui if isinstance(ui, dict) and _mirror_valid(ui) else cfg


def _signal_value(st):
    """What the wait gate compares of a state.json: a portfolio's rebalance time, else the position."""
    return float(st.get("rebalance_at") or 0) if isinstance(st.get("weights"), dict) else float(st.get("position", 0))


def _wait_landed_first(acct, waiting, fresh, made):
    """A strategy waits from its preview's signal, but the scheduler's own first state.json landed before this
    save's (_write_first_states never replaces one): it waits from the one that is there. The preview's value
    would read as a changed signal and buy at once. None there (the write failed) = the preview's stays: the
    scheduler's first tick on a newer bar IS the new signal it waits for."""
    late = {}
    for n in sorted(set(waiting) & set(fresh)):
        src = os.path.join(WORKSPACE, "strategies", n, "state.json")
        if src in made:
            continue
        try:
            late[n] = _signal_value(atomic_file.load_json(src))
            if not math.isfinite(late[n]):
                raise ValueError("not finite")
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError, AttributeError) as e:
            raise RuntimeError(f"SAVE_FAILED: 「{n}」的訊號檔暫時讀不到，這次什麼都沒改——請再存一次") from e
    if any(waiting[n] != v for n, v in late.items()):
        _write_wait_gate(acct, late)


def _wait_baseline(acct, want, before, joining, fresh=None):
    """{strategy: the value its signal must change from} for what `wait_account` holds back: every cell of
    the account this save raises. An account whose reconciler has not run yet has bought nothing, so there
    every cell with money waits. A cell unchanged or lowered on a running account is left as it is: gated,
    a lowered one would never reduce (its start would be the new amount), and a resent save would hold what
    has entered since. Refused, nothing written: a Type B (it may order by itself, never through the
    gate) and a strategy with no signal to wait from. For a joining strategy that includes a state.json from
    before it left (_retire_prejoin_signals moves it): its next run would read as a new signal and buy.
    `fresh`: the first states this save is about to write (_first_states), as good as a state.json."""
    never_ran = reconciler_presence.last_sign_of_life(os.path.join(WORKSPACE, hang_watch.p("state", acct))) is None
    names = sorted(n for n, v in want.items() if v > 0 and (never_ran or v > before.get(n, 0.0)))
    typeb = [n for n in names if not _strategy_has_interval(n)]
    if typeb:
        raise ValueError(f"WAIT_TYPE_B: 「{typeb[0]}」沒有合法的 INTERVAL(Type B),不能等新訊號——"
                         "這次什麼都沒改")
    gate, missing, now = {}, [], time.time()
    for n in names:
        src = os.path.join(WORKSPACE, "strategies", n, "state.json")
        try:
            mtime = now if n in (fresh or {}) else os.path.getmtime(src)
            st = fresh[n] if n in (fresh or {}) else atomic_file.load_json(src)
            value = _signal_value(st)
        except FileNotFoundError:
            missing.append(n)
            continue
        except (OSError, ValueError, TypeError, AttributeError) as e:
            raise RuntimeError(f"SAVE_FAILED: 「{n}」的訊號檔暫時讀不到，這次什麼都沒改——請再存一次") from e
        # not finite: json would carry it, but the gate compares signs and NaN never keeps one
        if not math.isfinite(value) or (n in joining and n not in (fresh or {})
                                        and not _prejoin_state_current(n, mtime, now)):
            missing.append(n)
            continue
        gate[n] = value
    if missing:
        raise ValueError("NO_SIGNAL_YET: " + "、".join(f"「{n}」" for n in missing)
                         + " 還沒有訊號可以等,這次什麼都沒改——先把金額設 0 存一次讓它開始計算,算好再存金額")
    return gate


def _write_wait_gate(acct, gate):
    """Merge `gate` into the account's signal gate; returns the file as it was (_file_snapshot). Any failure
    refuses the save: amounts without the gate would buy at once. The reconciler rewrites the file when it
    lifts an entry (lib/portfolio, a read then a write), and one landing on ours would drop it — so where
    entries were already waiting, ours are read back after that write has had time to land. A refusal here
    puts the file back: ours left in it would hold a strategy already trading there."""
    path, wrote = _gate_path(acct), False
    try:
        before = _file_snapshot(path)
        for _ in range(3):
            try:
                have = atomic_file.load_json(path, encoding="utf-8")
            except (FileNotFoundError, ValueError):
                have = {}   # broken = the lib reads it as no gate
            # the lib drops the whole file over one bad value: carry none along
            have = {n: v for n, v in have.items() if isinstance(v, (int, float)) and not isinstance(v, bool)} \
                if isinstance(have, dict) else {}
            if all(have.get(n) == v for n, v in gate.items()):
                return before
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with atomic_file.replacing(path) as f:
                json.dump({**have, **gate}, f, indent=2)
            wrote = True
            if not have:
                return before
            time.sleep(WAIT_GATE_SETTLE_S)
        have = atomic_file.load_json(path, encoding="utf-8")
        if all(have.get(n) == v for n, v in gate.items()):
            return before
    except (OSError, ValueError, AttributeError) as e:
        _log(f"wait gate of {acct} not written ({type(e).__name__}) — amounts not saved")
    if wrote:
        try:
            _file_restore(path, before)
        except Exception as e:
            _log(f"wait gate of {acct} not put back ({type(e).__name__})")
    raise RuntimeError("SAVE_FAILED: 等新訊號的紀錄寫不進去，這次什麼都沒改——請再存一次")


WAIT_GATE_SETTLE_S = 0.2


def _undo_wait_gate(acct, before, had, want, config_path):
    """The save failed after its gate was written: the gate goes back, or a strategy already trading there
    would wait for nothing. Kept when the new cells did land (a config that could not be rolled back) or
    that cannot be told: waiting sends no order."""
    try:
        try:
            cfg = atomic_file.load_json(config_path)
        except FileNotFoundError:
            cfg = {}
        now = _account_cells(_traded_config(cfg if isinstance(cfg, dict) else {}), acct)
        if any(now.get(n, 0.0) == v != had.get(n, 0.0) for n, v in want.items()):
            _log(f"wait gate of {acct} kept: the failed save's amounts are on disk")
            return
        _file_restore(_gate_path(acct), before)
    except Exception as e:
        _log(f"wait gate of {acct} not put back ({type(e).__name__})")


def _cmd_amounts(args):
    """策略下單金額 — the 下單設定 page's save button.

    `amounts` is canonical: {strategy: dollars at position=1}; the reconciler
    sizes targets as amount × position (lib/portfolio.strategy_amounts) —
    what the user typed is what trades, and it never drifts with equity.
    Doubles as membership: a strategy KEY present in `amounts` (any value,
    including 0 — 0 means "paused, converge to flat") puts it in the
    portfolio and routes it. Flattening mechanics differ by market: futures
    read `actual` from a live exchange position query every round, so amount=0
    closes it out directly; spot has no such blanket query and instead relies
    on `lib/portfolio.spot_scope`'s persisted-scope sell-down (the same
    exit-on-removal path a dropped strategy takes) — it converges to flat over
    one or more rounds, down to dust below the reconcile threshold, provided
    the venue lib ships a spot layer (`order.get_spot_balances`). The venue is
    inherited from existing members
    (one portfolio, one account — membership never silently splits across
    venues). Only a key's ABSENCE (unpicked in the picker) drops routing —
    amount=0 must NOT drop it, or the reconciler (and its hand-wired
    _hand_wired_routed venue-detection, which reads `exchanges` alone) loses
    the venue to even query/flatten the position it's supposed to zero out
    (bug hit 2026-08-14: pausing a strategy at amount=0 wiped `exchanges` and
    stranded the reconciler with no venue to reconcile against).

    Several accounts (spec §3.5): `{"allocations": {strategy: {account: dollars}}}` instead — `amounts`
    and `exchanges` are derived (_allocations_save: the original account's share and route, 0 / "" for
    a strategy on other accounts only), every market rule runs once per (strategy, venue it trades on),
    and funding is judged on the sum. The old `{"amounts"}` shape is refused there (UPDATE_APP).

    `wait_account: <id>` (with `allocations` only; spec multi-account-manage-2026-12-21 §4.2): what this save
    gives that account waits for each strategy's next signal instead of catching up. Its signal gate is
    written before the config, and a gate that cannot be written refuses the save (_wait_baseline,
    _write_wait_gate). The other accounts trade the save as ever.

    `if_idle: true` (desktop auto-save after connecting, spec connect-autosave-2026-12-15 R1): with a
    reconciler alive (_route_first_bind's test) the save is refused RECONCILER_ALIVE and writes nothing.

    `lots_ok: [strategy, …]` (with `amounts` only; desktop, this computer): the user typed the same number again after LOTS_REFILL
    (_refilled_lots), so it is lots.
    """
    if_idle = args.get("if_idle", False)
    if not isinstance(if_idle, bool):
        raise ValueError("if_idle must be true or false")
    retyped = args.get("lots_ok", [])
    if not isinstance(retyped, list) or not all(isinstance(k, str) for k in retyped):
        raise ValueError("lots_ok must be a list of strategy names")
    wait_acct = _wait_account_arg(args) if "wait_account" in args else None
    alloc_in = args.get("allocations") if "allocations" in args else None
    alloc_routes = allocations = None
    if "allocations" in args:
        amounts, alloc_routes, allocations = _allocations_save(alloc_in)
    elif _multi_account():
        raise ValueError(UPDATE_APP_REFUSAL)
    else:
        amounts = args.get("amounts")
    if if_idle and not reconciler_absent():
        raise ValueError("RECONCILER_ALIVE: 下單程式在跑,這次沒有自動儲存,什麼都沒改")
    # empty dict is legal: "the portfolio is empty" (every strategy unpicked)
    if not isinstance(amounts, dict):
        raise ValueError("amounts needs a {strategy: dollars} mapping")
    prev_amounts, prev_alloc = {}, {}
    try:
        _prev = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "portfolio_config.json"))
        a = _prev.get("amounts")
        prev_amounts = a if isinstance(a, dict) else {}
        prev_alloc = _prev.get("allocations") if isinstance(_prev.get("allocations"), dict) else {}
    except (OSError, ValueError, AttributeError):
        pass  # kickoff/guard detection only — the main read below fail-closes properly
    prev = set(prev_amounts)
    clean = {}
    for k, v in amounts.items():
        # Names are interpolated into crontab lines and workspace paths —
        # anything outside this set is not a strategy dir name, it is an
        # injection attempt (the enqueue API passes args through unvalidated).
        if not isinstance(k, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", k):
            raise ValueError("bad strategy name")
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise ValueError("amounts must be numbers")
        if not (0 <= f < 1e12):  # rejects NaN, negatives, inf
            raise ValueError("amounts must be finite and >= 0")
        clean[k] = round(f, 2)

    if _local_mode():
        # Type B runs off crontab/schtasks, which local mode never touches —
        # saving one would look deployed and never run. Refuse, don't go quiet.
        for k in clean:
            if not _strategy_has_interval(k):
                raise ValueError(
                    f"TYPE_B: 「{k}」沒有合法的 INTERVAL(Type B)——電腦版目前只支援 "
                    f"Type A/C 策略的自動執行,請取消勾選後再儲存")

    # Type C (portfolio) strategies have no live path: lib/runner.py's Type C
    # branch never writes state.json, so the reconciler's aggregate never sees
    # them — funding one schedules signal runs that can never place an order,
    # with zero alerts, while the user believes it's trading (audit,
    # 2026-08-24). Refuse the save up front. Checked = every UNFUNDED→FUNDED
    # transition: amount >0 now while the stored config has it absent or ≤0.
    # Membership alone was a bypass (pick at 0, save, then raise the amount —
    # the key is "existing" by then); amount ≤0 itself never trades, so picking
    # a Type C at 0 stays legal. Already-funded (>0) keys keep saving back
    # regardless — never lock a stock config out of its own save button — and
    # _strategy_is_portfolio fail-opens on anything ambiguous.
    newly_funded = set()  # unfunded→funded this save — the gate cleanup below reuses it
    # funded = money on any account: the original one's `amounts` plus the added accounts' cells
    totals = {k: v + _scoped_sum(allocations, k) for k, v in clean.items()}
    for k, amt in totals.items():
        if amt <= 0:
            continue
        try:
            was_funded = float(prev_amounts.get(k, 0)) + _scoped_sum(prev_alloc, k) > 0
        except (TypeError, ValueError):
            was_funded = False  # a garbage stored value is not a funded config
        if was_funded:
            continue
        if _strategy_is_portfolio(k) and not _portfolio_trading_supported():
            raise ValueError(
                f"「{k}」是投資組合(Type C)策略,這台機器的程式還不能讓它自動下單——"
                f"請先更新 blave agent,或取消勾選這支策略後再儲存"
            )
        newly_funded.add(k)
    # if_idle = the desktop/web auto-save after connecting (spec connect-autosave §2-4, audit S-W1): no
    # confirm box. A strategy entering the portfolio here gets kicked off right away (the Popen below)
    # and put on cron; a Type B places its own orders through lib/order_*, which never asks whether a
    # reconciler is running. So an auto-save must not be the thing that starts one: refuse before any
    # write, the app falls back to its ordinary save (with the box). Local mode already refused every
    # Type B above (TYPE_B); this is the cloud host's guard.
    if if_idle:
        joining_b = sorted(k for k in (newly_funded | (set(clean) - prev)) if not _strategy_has_interval(k))
        if joining_b:
            raise ValueError(
                f"TYPE_B_NEW: 「{joining_b[0]}」沒有合法的 INTERVAL(Type B),自動儲存不新增它——"
                f"請按儲存,確認後再存")

    path = os.path.join(WORKSPACE, "manager", "portfolio_config.json")
    try:
        cfg = atomic_file.load_json(path)
    except FileNotFoundError:
        cfg = _fresh_portfolio_config()  # fresh machine — first write creates the file
    except PermissionError as e:
        raise RuntimeError("SAVE_FAILED: 設定檔暫時讀不到（檔案正被占用），這次什麼都沒改——"
                           "請再存一次") from e
    except (OSError, ValueError) as e:
        # fail-closed like _cmd_execution: unreadable can mean manager.py
        # mid-write — rebuilding from {} here would wipe keys this command
        # doesn't own (execution, asset_specs). A retry costs nothing.
        raise RuntimeError(
            f"portfolio config unreadable ({type(e).__name__}) — try again"
        )
    if not isinstance(cfg, dict):
        raise RuntimeError("portfolio config unreadable (not a dict) — try again")
    on_disk = dict(cfg)   # before this save replaces its keys (_traded_config)
    old_amounts = cfg.get("amounts") if isinstance(cfg.get("amounts"), dict) else {}
    old_routes = cfg.get("exchanges") if isinstance(cfg.get("exchanges"), dict) else {}
    # 下單方式 is pinned off the membership BEFORE it changes (a config from
    # before the global setting derives it from amounts), and the legacy map an
    # older workspace lib reads is re-fanned so a new member trades the same style
    cfg["execution_default"] = exec_style.settled_default(cfg)
    cfg["execution"] = exec_style.fan_out(cfg["execution_default"], clean)
    cfg["execution_fanned_from"] = exec_style.fanned_from(cfg["execution_default"])
    # both from this fail-closed read, before `amounts` is replaced (after it, every save
    # would read as configured and the MG-08 adoption save would hide its targets)
    configured = isinstance(cfg.get("amounts"), dict)
    # a member in either copy is not joining: the mirror is what the reconciler trades, the
    # config what the scheduler runs — a save must not close what the user did not touch
    joining = set(clean) - set(old_amounts)
    if joining:
        mirror_valid, mirror_funded = _mirror_members()
        joining -= mirror_funded
        # a valid mirror means a UI save has written `amounts` before: never the adoption save
        configured = configured or mirror_valid
    cfg["amounts"] = clean
    # routing inheritance (still-bound routes kept, the rest inherit one default) lives in
    # save_routing so the report can show the pages the exact routes this save will write
    # a hand-edited route that is not a venue id (list / dict): refuse, naming the strategy. Never let
    # plan() read it as "no route" here — the strategy would inherit the default, a real-money venue
    # the user never picked (稽核 v029-028bugs r3 P1-1); the mirror stays, the reconciler trades as before
    bad = [k for k, v in (cfg.get("exchanges") or {}).items() if v is not None and not isinstance(v, str)] \
        if isinstance(cfg.get("exchanges"), dict) and alloc_routes is None else []
    if bad:
        raise ValueError("BAD_ROUTE: " + "、".join(f"「{k}」" for k in sorted(map(str, bad)))
                         + " 的交易所設定壞了(不是交易所代號),沒有儲存;請 agent 照 references/manager.md 的 BAD_ROUTE 處理")
    if alloc_routes is not None:
        cfg["exchanges"] = alloc_routes
        if allocations is not None:
            cfg["allocations"] = allocations
        else:   # one account left: a one-account config again (lib/accounts.multi_account reads the key)
            cfg.pop("allocations", None)
    else:
        bound = save_routing.bound_ids(WORKSPACE)
        old, default_venue = save_routing.plan(cfg.get("exchanges") or {}, bound)
        cfg["exchanges"] = {
            n: (old.get(n) or default_venue) for n in clean
        }
    # (strategy, venue, dollars there): what every market rule below judges — one route per strategy on
    # a machine with one account; on several, the original route and each added account's cell. On
    # several, the original route at 0 of a strategy with a cell on an added account is not judged (money
    # there, or 0 = that account converging to flat, Wei 12-21), nor of a member already saved on that route
    # (unchecked off its added account it is left there at 0: the next save must not lock it out), nor an
    # added account's 0 cell of one with money elsewhere; the original route stays in `exchanges` for the
    # reconciler. A member joining the original account at 0 alone (no added-account cell) is still refused
    own = [(k, cfg["exchanges"].get(k), clean[k]) for k in clean]
    cells = [(k, venue_traits.venue_of(a), v) for k in clean for a, v in sorted((allocations or {}).get(k, {}).items())
             if _SCOPED_ARG_RE.fullmatch(a)]
    if allocations is not None:
        celled = {k for k, _v, _amt in cells}
        kept = {k for k in old_amounts if k in clean and old_routes.get(k) == cfg["exchanges"].get(k)}
        own = [r for r in own if r[2] > 0 or (r[0] not in celled and r[0] not in kept)]
        cells = [r for r in cells if r[2] > 0 or totals[r[0]] <= 0]
    routes = own + cells
    # 統一 / 群益 / 永豐 / 富邦 trade TW index futures only (TXF / MXF / TMF): a member routed there whose
    # SYMBOL is anything else (BTCUSDT…), or a portfolio (Type C, no symbol to judge), is
    # refused at save time, by name, instead of blowing up in the reconciler's first round.
    # 統一, 永豐 and 富邦 say NOT_TXF (the pages already say it in a sentence); 群益 and the
    # reverse direction — a TW futures / stock strategy routed to a crypto venue — are
    # MARKET_VENUE. Paper takes any market (its own rules). Symbol / market unreadable = not
    # judged (same fail-open as the Type C check); the picker locks these too.
    tw_brokers = {venue_traits.PRESIDENT: "統一期貨", venue_traits.CAPITAL: "群益期貨"}
    if _sinopac_trades():
        tw_brokers[venue_traits.SINOPAC] = "永豐期貨"
    if _fubon_trades():
        tw_brokers[venue_traits.FUBON] = "富邦期貨"
    only_read = venue_traits.readable(venue_traits.FUBON) and not _fubon_trades()
    for k, venue, amt in routes:
        if not venue or venue == "paper":
            continue
        if only_read and venue == venue_traits.FUBON and amt > 0:
            raise ValueError(f"READ_ONLY_VENUE: 「{k}」不能用富邦期貨下單,富邦期貨現在只能看帳戶——請取消勾選後再儲存")
        if venue in tw_brokers:
            code = "MARKET_VENUE" if venue == venue_traits.CAPITAL else "NOT_TXF"
            label = tw_brokers[venue]
            if _strategy_is_portfolio(k):
                raise ValueError(
                    f"{code}: 「{k}」是投資組合(Type C)策略,{label}只能下台指期(TXF／MXF／TMF)單一合約"
                    "——請取消勾選後再儲存")
            sym = _strategy_futures_symbol(k)
            if sym and sym not in _TXF_ASSET_SPECS:
                raise ValueError(
                    f"{code}: 「{k}」的標的是 {sym},{label}只能下台指期(TXF／MXF／TMF)"
                    "——請取消勾選後再儲存")
        elif venue_traits.get(venue_traits.venue_of(venue), "perp"):   # a crypto exchange
            # amount 0 makes no reconcile row (lib skips it), so a parked TW member keeps its
            # inherited route instead of failing the whole save; the TW broker branch above still refuses
            if amt <= 0:
                continue
            market = _strategy_market_of(k)
            if market in _TW_MARKETS:
                raise ValueError(
                    f"MARKET_VENUE: 「{k}」是{_TW_MARKETS[market]}策略,{venue} 是加密貨幣交易所、下不了"
                    "——請改綁台灣期貨商,或取消勾選後再儲存")
    refilled = _refilled_lots(own, cells, old_amounts, old_routes, cfg.get("asset_specs"), tw_brokers,
                             retyped if allocations is None else ())
    pairs = list(dict.fromkeys((k, v) for k, v, _amt in routes))
    reads = _SaveReads(lambda: _save_read_jobs(pairs, newly_funded), _VENUE_SYMBOL_BUDGET_S)
    for k, venue in pairs:
        why = _fx_refusal(k) or _mc_data_refusal(k) or _us_signal_refusal(k, venue, reads)
        if why:
            raise ValueError(why)
    for k in sorted(newly_funded):
        why = _stale_backtest_refusal(k)
        if why:
            raise ValueError(why)
    # only on unfunded→funded: a venue delisting a running member must not lock its config out of
    # the save button (the tick's instrument_gate and backoff handle that one)
    for k, venue in sorted((p for p in pairs if p[0] in newly_funded), key=lambda p: (p[0], str(p[1]))):
        why = _venue_symbol_refusal(k, venue, reads)
        if why:
            raise ValueError(why)
    prev_contracts = _saved_contracts(cfg)
    contracts = _contracts_for_save(args, clean, prev_amounts, cfg)
    if not isinstance(cfg.get("asset_specs"), dict):
        cfg["asset_specs"] = {}
    _prune_removed_specs(cfg["asset_specs"], clean, prev_contracts)
    # First-allocation TXF/MXF/TMF spec write (mirrors the frontend's own
    # handoff condition in workspace.html's save handler): previous amount
    # was 0/absent, this save makes it positive, and no spec is already
    # recorded (never clobber one already written — by this code, the agent,
    # or a manual edit). contract_value/lot_size are a static, deterministic
    # lookup keyed off the strategy's SYMBOL — no AI turn needed.
    # One exception to "never clobber": a futures spec of ANOTHER contract.
    # The strategy's SYMBOL changed after the spec was written (MXF -> TMF)
    # and every order and margin check would be sized for the old one — any
    # funded save rewrites it (a manual margin edit on the right contract is
    # kept: only contract_value is compared).
    for k, amt in totals.items():
        if amt <= 0:
            continue
        sym = contracts.get(k) or _strategy_futures_symbol(k)  # the contract it trades
        spec = _TXF_ASSET_SPECS.get(sym) if sym else None
        if not spec:
            continue
        have = cfg["asset_specs"].get(k)
        if have and k not in refilled:
            if (isinstance(have, dict) and have.get("type") == "futures_contracts"
                    and have.get("contract_value") != spec["contract_value"]):
                cfg["asset_specs"][k] = dict(spec)
            continue
        try:
            prev_amt = float(old_amounts.get(k, 0))
        except (TypeError, ValueError):
            prev_amt = 0.0
        if prev_amt <= 0 or k in refilled:
            cfg["asset_specs"][k] = dict(spec)
    # what 開框先算訊號 left, in place of saving 0 first and waiting for the scheduler's first tick
    fresh, made = _first_states(clean), {}
    waiting, gate_before = {}, None
    if wait_acct:   # the last refusals: read before anything below moves a state.json
        want = _account_cells({"amounts": clean, "allocations": allocations}, wait_acct)
        had = _account_cells(_traded_config(on_disk), wait_acct)
        waiting = _wait_baseline(wait_acct, want, had, joining, fresh)
    if waiting:
        gate_before = _write_wait_gate(wait_acct, waiting)
    try:
        if configured or not _traded_on_a_real_venue():
            # the save that first writes `amounts` on a machine that has traded is the lib's
            # adoption round: its strategies were running outside `amounts`, and hiding their
            # targets then left the book empty and bought the held position again (MG-08)
            _retire_prejoin_signals(joining)
        made = _write_first_states(fresh)   # before the config: the reconciler never sees the amount alone
        if waiting:
            _wait_landed_first(wait_acct, waiting, fresh, made)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        cfg["contracts"] = contracts
        _save_amounts_all_or_nothing(
            path, cfg, lambda: _record_rollovers(prev_contracts, contracts, clean, prev_amounts),
            lambda: _write_ui_amounts_mirror(clean, cfg["exchanges"], contracts=contracts, strict=True,
                                             allocations=allocations))
    except Exception:
        _undo_first_states(made)
        if waiting:
            _undo_wait_gate(wait_acct, gate_before, had, want, path)
        raise
    # signal_gate 殘留清理:resume_wait 寫下的 baseline 只有在「訊號變動」時由
    # lib/portfolio 的 lift 路徑清掉,但金額歸 0 / 取消勾選的策略在 aggregate
    # 提前 continue,永遠走不到那條路——之後重新 fund 會拿作廢的 baseline 誤
    # gate(audit,2026-08-24)。所以儲存成功後把「不在新 amounts 或金額 ≤0」
    # 的 entry 剔掉;newly_funded(這次 unfunded→funded)也一律剔——它之前
    # 金額 ≤0/不存在,baseline 定義上必然作廢,不論歸零是不是經過 amounts
    # 儲存(agent 直接改 config 的那條殘留路也被這關掉),也堵住 reconciler
    # merge-on-save 毫秒窗口把被剔 entry 寫回、下次 re-fund 又被留下的競態
    # (audit P2-1)。Delete-only + write only when something was dropped(same
    # lost-update reasoning as lib/portfolio's merge-on-save, audit #7 there:
    # the reconciler may lift an entry concurrently, so never write back a
    # copy that didn't change)。Best-effort:gate 是輔助狀態,清理失敗絕不能
    # 反過來讓 amounts 儲存 fail。
    # each account's reconciler reads its own gate (spec §5.5): an added account's is cleaned on its cells
    gates = [(os.path.join(WORKSPACE_STATE, "signal_gate.json"), clean)] + [
        (_gate_path(a), {n: float(((allocations or {}).get(n) or {}).get(a) or 0) for n in clean})
        for a in _account_halt_dirs() if _SCOPED_ARG_RE.fullmatch(a)]
    wait_path = os.path.normpath(_gate_path(wait_acct)) if waiting else None
    for gate_path, share in gates:
        # what this save just made wait stays, newly funded or not
        kept_waiting = waiting if os.path.normpath(gate_path) == wait_path else ()
        try:
            gate = atomic_file.load_json(gate_path, encoding="utf-8")
            if isinstance(gate, dict):
                kept = {n: v for n, v in gate.items()
                        if share.get(n, 0) > 0 and (n not in newly_funded or n in kept_waiting)}
                if kept != gate:
                    with atomic_file.replacing(gate_path) as f:  # atomic, same convention as _cmd_resume_wait
                        json.dump(kept, f, indent=2)
        except FileNotFoundError:
            pass  # no gate = nothing to clean
        except (OSError, ValueError, TypeError) as e:
            _log(f"signal_gate cleanup failed: {type(e).__name__}")
    global _just_saved
    _just_saved = (time.time() // SCHEDULER_INTERVAL_SECONDS,
                   tuple(n for n in joining if n not in fresh and _strategy_has_interval(n)))
    _sync_strategy_crons(set(clean))  # 選到就跑:picked = scheduled,不看金額
    # 勾好=在跑:新選入的立刻背景跑一次,不等下一個 cron 整點——訊號一分鐘
    # 內就新鮮,sidebar 的點跟著亮。detached + DEVNULL:跑多久、成敗都不能
    # 拖住指令迴圈,結果由 state.json/回報說話。Type A/C 不在這裡跑——
    # _sync_strategy_crons 剛剛已經 _scheduler_wake.set() 過,交給常駐迴圈用
    # tick() 跑(有 wait_for_bar.py 自己的 lock/state,這裡再跑一次只會撞鎖）。
    if platform.system() != "Windows":
        for n in sorted(set(clean) - prev):
            if _strategy_has_interval(n):
                continue
            try:
                subprocess.Popen(
                    ["bash", "manager/run_strategy.sh", n],
                    cwd=WORKSPACE,
                    # minimal env — the bridge's BLAVE_PROXY_TOKEN etc. have no
                    # business inside agent/user strategy code (cron runs give
                    # strategies a bare env too, so this also matches prod)
                    env=_strategy_subprocess_env(),
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True, **_child_kw()
                )
            except OSError as e:
                _log(f"kickoff run failed for {n}: {type(e).__name__}")
    if allocations is not None:
        return {"amounts": len(clean), "allocations": allocations,
                **({"wait_account": wait_acct, "waiting": sorted(waiting)} if wait_acct else {})}
    return f"amounts={len(clean)}"


_EXEC_MODULE_RE = re.compile(r"^[a-z0-9_]{1,64}$")


def _execution_engine_ready():
    """True when the workspace's lib/execute.py carries the execution-style
    dispatch layer. String probe, never an import — importing runs workspace
    code inside the listener."""
    try:
        with open(os.path.join(WORKSPACE, "lib", "execute.py"), encoding="utf-8") as f:
            return "def dispatch_order" in f.read()
    except OSError:
        return False


def _exec_spec_strict(spec):
    """One execution spec off the wire, canonical — ValueError when it is not one."""
    if not isinstance(spec, dict):
        raise ValueError("execution spec must be an object")
    typ = spec.get("type")
    if typ in ("market", "chase"):
        return {"type": typ}
    if typ == "twap":
        dur = spec.get("duration_min")
        # Mirror the machine-side consumer (lib/execute.py: int() + clamp to
        # 1..1440) — an agent-hand-written config with 2000 or "30" must
        # survive a client's re-save, not get silently dropped by a stricter
        # gate here. bool is an int subclass — True would int() to 1.
        if isinstance(dur, bool):
            raise ValueError("twap duration_min must be a number")
        try:
            dur = int(dur)
        except (TypeError, ValueError, OverflowError):  # Overflow: json Infinity
            raise ValueError("twap duration_min must be a number")
        return {"type": "twap", "duration_min": min(max(dur, 1), 1440)}
    if typ == "custom":
        module = spec.get("module")
        if not isinstance(module, str) or not _EXEC_MODULE_RE.fullmatch(module):
            raise ValueError("bad custom executor module name")
        return {"type": "custom", "module": module}
    raise ValueError("execution type must be market/twap/custom/chase")


def _cmd_execution(args):
    """下單方式 — one style for the whole portfolio.

    `{"execution_default": spec}` is the setting. The older per-strategy
    `{"execution": {strategy: spec}}` (web pages and agents from before the
    global setting) is still accepted and turned into one spec by
    exec_style.from_legacy_map; when both are sent (a current client talking
    to either runtime) execution_default wins and the map is only validated.
    Validation is all-or-nothing: one bad spec rejects the whole payload.
    Writes `execution_default` plus the legacy map fanned out to every member
    (exec_style.fan_out), so a workspace lib that still resolves per strategy
    trades every order with the same style. Whether a custom module actually
    exists (manager/executors/<module>.py) is the executor's problem at run
    time, not this write's.
    """
    has_default = "execution_default" in args
    execution = args.get("execution")
    if not has_default and not isinstance(execution, dict):
        raise ValueError("execution needs an execution_default spec")
    legacy = None
    if execution is not None:
        if not isinstance(execution, dict):
            raise ValueError("execution needs a {strategy: spec} mapping")
        if len(execution) > 200:
            raise ValueError("too many execution entries")
        legacy = {}
        for k, spec in execution.items():
            # Same name rule as _cmd_amounts — these are strategy dir names, and
            # the enqueue API passes args through unvalidated.
            if not isinstance(k, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", k):
                raise ValueError("bad strategy name")
            legacy[k] = _exec_spec_strict(spec)
    default = _exec_spec_strict(args["execution_default"]) if has_default else None

    path = os.path.join(WORKSPACE, "manager", "portfolio_config.json")
    try:
        cfg = atomic_file.load_json(path)
    except FileNotFoundError:
        cfg = _fresh_portfolio_config()  # fresh machine — first write creates the file
    except (OSError, ValueError) as e:
        # fail-closed like _cmd_delete_strategy: manager.py writes this file
        # non-atomically, so unreadable can mean mid-write — falling back to {}
        # here would clobber amounts/exchanges, and this command owns only the
        # execution keys. A retry costs nothing.
        raise RuntimeError(
            f"portfolio config unreadable ({type(e).__name__}) — try again"
        )
    if not isinstance(cfg, dict):
        raise RuntimeError("portfolio config unreadable (not a dict) — try again")
    # custom is set by the agent on the machine (references/lib.md), never from a
    # page: a new one is refused; an older page re-sending the stored map as-is passes
    stored = cfg.get("execution") if isinstance(cfg.get("execution"), dict) else {}
    if (default or {}).get("type") == "custom" or any(
            s["type"] == "custom" and s != exec_style._exec_spec_clean(stored.get(k))
            for k, s in (legacy or {}).items()):
        raise ValueError("custom execution styles are set by the agent, not from this command")
    if default is None:
        # fold a map edited outside the runtime in first (exec_style.settled_default),
        # or an older page's as-is re-send would read it back as "unchanged" and wipe it
        default = exec_style.from_legacy_map(
            legacy, dict(cfg, execution_default=exec_style.settled_default(cfg)))
    amounts = cfg.get("amounts") if isinstance(cfg.get("amounts"), dict) else {}
    cfg["execution_default"] = default
    cfg["execution"] = exec_style.fan_out(default, amounts)
    cfg["execution_fanned_from"] = exec_style.fanned_from(default)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with atomic_file.replacing(path) as f:  # atomic: the reconciler mtime-watches + json-loads this
        json.dump(cfg, f, indent=2)
    # Old workspaces predate the execution-style dispatch layer: the reconciler
    # there ignores this config key entirely, so a non-market setting would
    # look saved yet trade as market, silently. The setting is still WRITTEN
    # (it activates the moment the workspace updates) — but the user gets told.
    if default.get("type") != "market" and not _execution_engine_ready():
        def _notice():
            from lib.notify import send_text
            send_text("此機器的執行引擎尚未更新,下單方式設定暫不會生效"
                      "——請跟 agent 說『更新 workspace』")
        try:
            _in_workspace(_notice)  # lib.notify resolves config relative to cwd
        except Exception as e:
            _log(f"engine-outdated notice failed: {type(e).__name__}")
        return f"execution={default.get('type')} engine_outdated"
    return f"execution={default.get('type')}"


@_ctl_locked
def _stop_reconciler():
    """True only when no reconciler daemon can still be watching the workspace
    (confirmed stopped, or provably never running). The full-unbind path gates
    the membership clear on this — see the WHY there. Anything uncertain is
    False on purpose: a survivor turns that membership clear into a
    market-flatten of every open position.

    Linux checks BOTH supervisors, not just one: the fleet is mid-migration
    from tmux to systemd (see _cmd_restart_reconciler), so a live daemon could
    be under either depending on when this machine last pressed 啟動下單.
    systemd is asked FIRST (it is what actually supervises the daemon on this
    fleet); tmux is the pre-2026-08 legacy path and is still checked after a
    clean systemd stop, never instead of it.

    Every verdict here comes from an exit code, never from matching a message.
    The stderr-parsing version of this shipped a fleet-wide false "still
    running": with no server at all, tmux 3.2a prints `error connecting to
    /tmp/tmux-0/default (No such file or directory)`, which none of the
    matched phrases covered — and that is the NORMAL state of these machines
    (systemd-supervised, tmux never opened). uid 29026, 2026-09-09: unbind
    kept the membership, the daemon was never even asked to stop, 190 alerts
    over 16 hours."""
    def _confirm_stopped():
        if _local_mode():
            # no host = we are not the daemon (an agent turn's chat bind):
            # cannot confirm, so the caller keeps the membership
            return _LOCAL_HOST is not None and _LOCAL_HOST.stop_reconciler()
        if platform.system() == "Windows":
            st = subprocess.run(["nssm", "status", "blaveclaw-reconciler"],
                                capture_output=True, timeout=30, **_child_kw())
            if st.returncode != 0:
                return True  # service never installed — nothing watching
            r = subprocess.run(["nssm", "stop", "blaveclaw-reconciler"],
                               capture_output=True, timeout=60, **_child_kw())
            return r.returncode == 0

        # unit file absent = never installed here, nothing systemd can be
        # running; the legacy supervisor below still has to be cleared before
        # this may promise that nothing is watching.
        if os.path.isfile(RECONCILER_UNIT_PATH):
            state = subprocess.run(["systemctl", "is-active", RECONCILER_UNIT],
                                   capture_output=True, text=True, timeout=15, **_child_kw())
            # deactivating counts as RUNNING: stop is in flight but the process
            # can live up to TimeoutStopSec more — treating it as stopped would
            # let the full-unbind path clear membership while the daemon gets
            # one last reconcile round in (the flatten-live-positions incident
            # class). `systemctl stop` on a deactivating unit blocks until it's
            # actually gone, which is exactly the semantics this needs.
            # failed counts as "uncertain, treat as running" too: Restart=always +
            # StartLimitIntervalSec=0 make this state rare (systemd's own
            # documented crash-loop transient), but a unit caught mid-transition
            # can still show failed while a child process from the old attempt
            # hasn't finished exiting yet — the same double-daemon risk
            # `deactivating` guards against, so it's classified the same way.
            if state.stdout.strip() in ("active", "activating", "reloading",
                                        "deactivating", "failed"):
                # is-active needs no root; stop does — `sudo -n` against the
                # narrow NOPASSWD rule provision.sh writes. A machine that
                # never got that rollout fails fast here, and honestly:
                # _cmd_restart_reconciler hits the same wall from the other side.
                stop = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "stop",
                                       RECONCILER_UNIT],
                                      capture_output=True, text=True, timeout=30, **_child_kw())
                if stop.returncode != 0:
                    _log("reconciler stop failed: sudo systemctl stop rc="
                         f"{stop.returncode} {(stop.stderr or '').strip()[:150]}")
                    return False

        try:
            has = subprocess.run(["tmux", "has-session", "-t", "reconciler"],
                                 capture_output=True, timeout=20, **_child_kw())
        except FileNotFoundError:
            return True  # no tmux binary on this machine = no session possible
        if has.returncode != 0:
            # rc != 0 means "no such session" whatever the cause (no session,
            # no server, no socket) — one conclusion, so the message is
            # irrelevant. This is the ONE call whose rc must be read: unlike
            # _cmd_restart_reconciler's kill-session (deliberately ignored
            # there — it only clears the way for the start that immediately
            # follows, so its contract "a daemon is running afterwards" holds
            # either way), this function's contract is "nothing is watching",
            # and the caller zeroes membership on True. So "no session" and
            # "kill failed" must stay distinguishable here.
            return True
        kill = subprocess.run(["tmux", "kill-session", "-t", "reconciler"],
                              capture_output=True, text=True, timeout=20, **_child_kw())
        if kill.returncode != 0:
            _log(f"reconciler stop failed: tmux kill-session rc={kill.returncode} "
                 f"{(kill.stderr or '').strip()[:150]}")
        return kill.returncode == 0

    try:
        ok = _confirm_stopped()
    except Exception as e:  # TimeoutExpired, …
        _log(f"reconciler stop failed: {type(e).__name__}: {e}")
        return False
    if ok:
        # Retire the daemon's health registration (written by
        # _register_reconciler_deployment on every 啟動下單) — nothing else in
        # the fleet ever deletes it, so manager/healthcheck.py would keep
        # raising a false "no successful run" for a daemon the user
        # deliberately stopped. Exactly the bug the 2026-08-19 audit fixed for
        # Type A/C (_sync_deployment_registry), whose comment left this entry
        # "untouched either way". A later 啟動下單 registers it again.
        _purge_deployment_registry(["reconciler"])
        global _resume_started_at
        _resume_started_at = None  # the next start is a real one, not a follow-up
    return ok


def _unbind_targets(args, cmd):
    """(env names, casefolded names to drop, venue ids lowercased) of an unbind's `env` list —
    credentials_remove and close_then_unbind read it the same way."""
    names = args.get("env")
    if (
        not isinstance(names, list)
        or not names
        or not all(isinstance(n, str) and n.replace("_", "").isalnum() for n in names)
    ):
        raise ValueError(f"{cmd} needs a list of env names")
    # casefold like the write side: a MixedCase line (agent-hand-written
    # Gateio_Api_Key) must still match its unbind name
    drop = {n.casefold() for n in names if not n.upper().startswith("BLAVE_")}
    # a venue with its own name set (venue_traits cred_env — 統一's seven) goes whole:
    # its extra lines would otherwise outlive the unbind
    for _t in venue_traits.TRAITS.values():
        _own = set(_t.get("cred_env") or {})
        if _own & drop:
            drop |= _own
    # DATA_* excluded: removing a data-source key is not an unbind — no venue
    # to prune, and it must not halt trading. Judged on the ID (suffix off),
    # the same thing _venue_cred_ids judges: the env NAME of a venue called
    # "DATA" (DATA_API_KEY) starts with the prefix, its id does not.
    dropped_ids = {
        m[0].lower() for n in drop
        if (m := _cred_match(n)) and m[1] == "API_KEY" and not _is_data_cred_id(m[0])
    }
    return names, drop, dropped_ids


@_ctl_locked  # its stop through the membership clear: no hang kill and no start in between
def _cmd_credentials_remove(args):
    """Unbind: drop exchange keys from the workspace .env.

    The platform's own blave_* data-API credentials are never removed, no
    matter what the caller lists — losing those takes the machine's market
    data down with it.
    args: {"env": [names], "clear_book"?: true} — the venue's book is emptied only
    with clear_book (the page told the user; desktop ≥0.1.48 and the web send it).
    """
    if "account" in args:
        if not _multi_account():
            raise ValueError("NOT_MULTI_ACCOUNT: this machine has one exchange account — unbind it as before")
        return _cmd_account_unbind(_account_arg(args.get("account")), args)
    if _multi_account():
        raise ValueError(UPDATE_APP_REFUSAL)
    names, drop, dropped_ids = _unbind_targets(args, "credentials_remove")
    marker = _read_unbind_marker()
    if (marker and not marker.get("held") and not marker.get("unbinding")
            and dropped_ids & set(marker.get("venues") or ())):
        # a close_then_unbind is closing this venue: its flatten already holds the keys and keeps
        # sending; pulling them now leaves exactly the half state that command exists to prevent.
        # It unbinds on its own when flat, or stops (held) and this goes through then
        raise RuntimeError("close_then_unbind is closing this venue's positions — unbind once it finishes")

    path = os.path.join(WORKSPACE, ".env")
    with _env_lock():
        try:
            with open(path) as f:
                lines = f.read().splitlines()
        except OSError:
            return "credentials_remove=0"
        kept = [l for l in lines if l.split("=", 1)[0].strip().casefold() not in drop]
        removed = len(lines) - len(kept)
        # only a venue whose keys were really here is unbound — a stale or repeated unbind empties no book.
        # And only when the page asked (`clear_book: true`, Wei 2026-11-06): a page from before 0.1.48
        # never told the user the positions stop being the bot's, so its unbind keeps the book
        really = dropped_ids & {i.lower() for i in _venue_cred_ids(lines)}
        unbound = really if args.get("clear_book") is True else set()
        # atomic — a torn .env would strand the machine keyless
        with atomic_file.replacing(path, perm=0o600, prepare=_env_acl) as f:
            f.write("\n".join(kept) + "\n")
        _sweep_env_temps()
    try:  # the keys are already gone: nothing here may skip the manifest shrink / halt below
        capital_connect.drop_vault(names)
    except Exception as e:
        _log(f"capital vault drop failed: {type(e).__name__}")
    try:
        president_connect.drop_vault(names)
    except Exception as e:
        _log(f"president vault drop failed: {type(e).__name__}")
    try:
        capital_local.drop_local(names)
    except Exception as e:
        _log(f"capital local drop failed: {type(e).__name__}")
    try:
        sinopac_local.drop_local(names)
        sinopac_service.drop(names, workspace=WORKSPACE)
    except Exception as e:
        _log(f"sinopac vault drop failed: {type(e).__name__}")
    try:
        fubon_local.drop_local(names)
        fubon_service.drop(names, workspace=WORKSPACE)
    except Exception as e:
        _log(f"fubon files drop failed: {type(e).__name__}")
    key_left = False
    for hl_id in sorted(i for i in dropped_ids if venue_traits.venue_of(i) == HL):
        try:   # its key leaves the store (spec hyperliquid §3.7); nothing here may skip the steps below
            key_left |= not hyperliquid_connect.drop_account(hl_id)
        except Exception as e:
            key_left = True
            _log(f"hyperliquid key drop failed: {type(e).__name__}")
    # P1-2: unbind must shrink the bind manifest too, or an agent hand-writing
    # the SAME venue's keys back into .env after the unbind would still be in
    # the allowed list and route again without any UI bind.
    _write_ui_cred_manifest(kept)

    # Prune the unbound venues from account.json right away — the account
    # reader only rewrites it every 2 min, and until then the web would keep
    # showing a live-looking equity for an account that no longer has a key.
    if dropped_ids:
        apath = os.path.join(WORKSPACE, "manager", "account.json")
        try:
            with open(apath) as f:
                acct = json.load(f)
            for vid in dropped_ids:
                (acct.get("venues") or {}).pop(vid, None)
            with atomic_file.replacing(apath) as f:  # atomic: a path unit watches this
                json.dump(acct, f)
        except (OSError, ValueError):
            pass  # no account.json yet, or unreadable — the reader will converge it

    # Unbinding PAUSES trading immediately (Wei 2026-08-05): the reconciler's
    # wiring points at the venue whose keys just vanished — without this it
    # fails reads for up to 15 min before auto-halt trips, and any strategy
    # still routed here looks "running" the whole time. Conservative on
    # multi-venue machines (halts everything); resuming is the user's explicit
    # 啟動下單 press, same as every other halt.
    if dropped_ids:
        try:
            from lib.guard import trip_halt
            trip_halt(f"exchange unbound ({'/'.join(sorted(dropped_ids))})", "web")
        except Exception as e:
            # guard genuinely unavailable (pre-guard workspace) — auto-halt
            # still covers it, but say so instead of hiding it (audit H2)
            print(f"[credentials_remove] unbind-halt failed: {e}", file=sys.stderr)
        # NO venue left → drop the Type B crontab lines too: a Type B script
        # places its own orders, and one firing on a machine that can no longer
        # trade only fails. A rebind (_cmd_credentials) or the next amounts
        # save re-syncs them; partial unbind on a multi-venue machine keeps
        # them. "Venue left" is the pair rule — a lingering service key
        # (OPENAI_API_KEY) must not read as still-bound. Type A/C are not
        # stopped here (Wei 2026-10-13, see _bound_venue): they only write
        # state.json, and whatever stays picked keeps computing — unless the
        # stop below cannot be confirmed (_signals_frozen).
        if not _venue_cred_ids(kept):
            _sync_strategy_crons(set())
            # …and unroute the 下單設定 (Wei 2026-10-14; it used to be emptied, 08-06):
            # members, amounts, contracts and specs stay — a rebind keeps the user's
            # portfolio, and members with no venue keep computing signals (選著的照算,
            # 10-13) — only `exchanges` goes blank, so nothing is routed anywhere. A
            # rebind does not route them either: the next 下單設定 save does
            # (_cmd_amounts inherits the one bound venue), and trading resumes only on
            # the user's 啟動下單 press (the stop below + _mark_reconciler_stopped).
            # STOP THE DAEMON FIRST, THEN UNROUTE — the halt above is NOT a defense
            # here. On a lib before the 0.1.27 freeze state/HALT only blocks is_entry
            # legs (lib/portfolio.py), never reduce legs; an unrouted member drops out of the targets, so a live
            # daemon's next mtime-triggered reconcile (≤5s) would market-flatten
            # every actual position as "reduce". Nor does deleting the keys save
            # capital/sinopac: their workers hold a logged-in session (群益 SKCOM,
            # lib/sinopac_worker.py) that keeps reading
            # positions after .env is wiped. If the stop cannot be confirmed, keep
            # the routing — a stale-but-consistent config is the safe direction —
            # and still let the unbind succeed. Partial unbind on a multi-venue
            # machine keeps daemon and portfolio as-is.
            if _stop_reconciler():
                _mark_reconciler_stopped()
                # the books go after the stop: a last round's fill can no longer land on the emptied book
                if _reset_unbound_books(unbound):
                    _drop_account_state(unbound, whole=True)
                elif really:  # a stale unbind (keys already gone) has nothing to park
                    _park_account_state(_account_identity(lines))
                # mirror first, config second (P2-2 write order); the mirror is
                # sourced from itself, never from the config (P1-3)
                mpath = os.path.join(WORKSPACE, "manager", "amounts.ui.json")
                try:
                    mirror = atomic_file.load_json(mpath)
                except FileNotFoundError:
                    mirror = None
                except (OSError, ValueError) as e:
                    mirror = None
                    _log(f"ui mirror unroute skipped: {type(e).__name__}: {e}")
                if isinstance(mirror, dict) and isinstance(mirror.get("exchanges"), dict):
                    _write_ui_amounts_mirror(mirror.get("amounts"),
                                             {k: "" for k in mirror["exchanges"]},
                                             contracts=mirror.get("contracts"))
                cpath = os.path.join(WORKSPACE, "manager", "portfolio_config.json")
                try:
                    cfg = atomic_file.load_json(cpath)
                    if isinstance(cfg, dict) and isinstance(cfg.get("exchanges"), dict):
                        cfg["exchanges"] = {k: "" for k in cfg["exchanges"]}
                        # atomic: the reconciler mtime-watches + json-loads this
                        with atomic_file.replacing(cpath) as f:
                            json.dump(cfg, f, indent=2)
                except FileNotFoundError:
                    pass  # no portfolio was ever written — nothing to unroute
                except (OSError, ValueError) as e:
                    _log(f"membership unroute failed: {type(e).__name__}: {e}")
            else:
                _log("reconciler not confirmed stopped — membership kept")
                # emptied all the same: HALT blocks every entry leg on any lib, and an
                # empty book has no reduce leg — the old book is the one that could sell
                if _reset_unbound_books(unbound):
                    _drop_account_state(unbound, whole=True)
        # An unbound venue's book is emptied (Wei 2026-11-06): what stays on the
        # account is the user's, also when the same account is bound back. A lib
        # without reset_venue_book keeps it (and a full unbind parks the snapshot).
        elif _reset_unbound_books(unbound):
            _drop_account_state(unbound, whole=False)

    # 「自己處理並解除」 after a held close_then_unbind (or the unbind that request was waiting
    # for): nothing is left to wait on for these venues
    if marker and dropped_ids & set(marker.get("venues") or ()):
        _drop_unbind_marker()

    # last: it can take a minute, and the stop, the books and the routes above must not wait for it
    capital_connect.stop_worker(names)
    # count only — never the names' values
    return f"credentials_remove={removed}" + ("; broker files left: hyperliquid_key" if key_left else "")


def _purge_deployment_registry(entries):
    """Drop state/deployments.json entries for just-deleted strategies —
    otherwise manager/healthcheck.py keeps alerting "no successful run" for a
    name whose files (and heartbeat) are gone for good. Covers both Type A/C
    (registered by _sync_deployment_registry) and Type B (auto-registered by
    healthcheck.py itself from its old crontab line) — the field is a plain
    name→entry map either way, which is why _stop_reconciler reuses this for
    the "reconciler" daemon entry too (same alert, same fix)."""
    path = os.path.join(WORKSPACE, "state", "deployments.json")
    try:
        deps = atomic_file.load_json(path)
    except (OSError, ValueError):
        return
    if not isinstance(deps, dict):
        return
    changed = any(deps.pop(e, None) is not None for e in entries)
    if not changed:
        return
    try:
        with atomic_file.replacing(path) as f:
            json.dump(deps, f, indent=2)
    except OSError as e:
        _log(f"deployment registry purge failed: {type(e).__name__}: {e}")


def _purge_strategy_schedules(entries):
    """Drop the schedules that ran the just-deleted entries. Without this, an
    agent-deployed cron (untagged `bash manager/run_strategy.sh <entry>` or
    `manager/wait_for_bar.py <entry>`, see references/deployment.md) keeps
    firing forever: run_strategy.sh mkdir -p's the ghost dir back and
    Telegrams a failure alert every tick (wait_for_bar.py's own
    _alert_wrapper_error does the same for a missing strategy.py). Tag or no
    tag doesn't matter here — the tag guards LIVE schedules from the web's
    sync, but with the strategy files gone every line running this entry is
    only alarm garbage. Keyed by the filesystem ENTRY name, not the reported
    STRATEGY_NAME — the schedule references the path, and the two can differ.
    Best-effort like _sync_strategy_crons: a purge failure must not fail the
    delete that already happened."""
    if not entries:
        return
    _purge_deployment_registry(entries)
    if _local_mode():
        return
    try:
        with _cron_lock:
            if platform.system() == "Windows":
                out = subprocess.run(["schtasks", "/query", "/fo", "csv", "/nh"],
                                     capture_output=True, text=True, errors="replace",
                                     timeout=30, **_child_kw())
                existing = set()
                for line in (out.stdout or "").splitlines():
                    existing.add(line.split('","')[0].strip('"').lstrip("\\"))
                for e in sorted(entries):
                    # both owners: the agent's blaveclaw-strategy-* and our own
                    for tn in (f"blaveclaw-strategy-{e}", _WIN_TASK_PREFIX + e):
                        if tn not in existing:
                            continue
                        r = subprocess.run(["schtasks", "/delete", "/tn", tn, "/f"],
                                           capture_output=True, text=True,
                                           errors="replace", timeout=30, **_child_kw())
                        if r.returncode != 0:  # a survivor keeps alerting unseen
                            _log(f"schedule purge: delete {tn} failed: "
                                 f"{(r.stderr or r.stdout or '').strip()[:120]}")
                return
            out = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10,
                                 **_child_kw())
            if out.returncode != 0:
                return  # no crontab at all — nothing scheduled
            pats = []
            for e in entries:
                # run_strategy.sh <entry> and the direct form (Type B, agent + web lines),
                # wait_for_bar.py <entry> (Type A/C, agent-deployed per
                # references/deployment.md — this web runtime never writes one
                # itself, but an agent-deployed line for a since-deleted strategy
                # is exactly the ghost this function exists to clean up)
                pats.extend(_strategy_cron_res(re.escape(e)))
                pats.append(re.compile(r"wait_for_bar\.py\s+%s(\s|$)" % re.escape(e)))
            lines = out.stdout.splitlines()
            kept = [l for l in lines if not any(p.search(l) for p in pats)]
            if len(kept) != len(lines):
                subprocess.run(["crontab", "-"], input="\n".join(kept) + "\n",
                               text=True, timeout=10, check=True)
                _log(f"schedule purge: dropped {len(lines) - len(kept)} cron line(s)")
    except Exception as e:
        _log(f"schedule purge failed: {type(e).__name__}: {e}")


def _prune_unrouted_member(name):
    """Drop `name` from the 下單設定 (mirror, then config): amounts, exchanges, contracts,
    asset_specs, legacy weights, the execution map. Only for a member routed nowhere on an unbound machine
    (_cmd_delete_strategy). Raises on a write failure — the files are not deleted then."""
    mpath = os.path.join(WORKSPACE, "manager", "amounts.ui.json")
    try:
        mirror = atomic_file.load_json(mpath)
    except FileNotFoundError:
        mirror = None
    except (OSError, ValueError) as e:
        raise RuntimeError(f"ui mirror unreadable ({type(e).__name__}) — try again")
    if isinstance(mirror, dict):
        def _drop(d):
            return {k: v for k, v in d.items() if k != name} if isinstance(d, dict) else d
        _write_ui_amounts_mirror(_drop(mirror.get("amounts")), _drop(mirror.get("exchanges")),
                                 contracts=_drop(mirror.get("contracts")) if "contracts" in mirror else None)
    cpath = os.path.join(WORKSPACE, "manager", "portfolio_config.json")
    cfg = atomic_file.load_json(cpath)
    for key in ("amounts", "exchanges", "contracts", "asset_specs", "weights", "execution"):
        if isinstance(cfg.get(key), dict):
            cfg[key].pop(name, None)
    with atomic_file.replacing(cpath) as f:
        json.dump(cfg, f, indent=2)


def _cmd_delete_strategy(args):
    """Remove a strategy's files from the workspace — the strategy list's 刪除
    button. Pure file removal, no judgment, hence a command and not a chat turn.

    The web sends the reported STRATEGY_NAME, which is a constant inside the
    file and need not match the dir/file name — so matching walks the same two
    layouts strategy_reporter.scan() reports from and compares by consts, or a
    rename inside the file would make the button delete nothing (or worse, the
    wrong entry).

    A strategy still in the portfolio is refused outright: the reconciler
    routes live money by that name, and deleting the files under it would leave
    a portfolio member whose target can never refresh — the exact frozen-signal
    failure the cron sync exists to prevent. Membership is 選到就跑: keyed at
    all counts, the amount is irrelevant.
    """
    name = args.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        raise ValueError("bad strategy name")
    try:
        cfg = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "portfolio_config.json"))
    except FileNotFoundError:
        cfg = {}  # fresh machine — no portfolio was ever written, nothing to guard
    except (OSError, ValueError) as e:
        # fail-closed: manager.py writes this file non-atomically, so unreadable
        # can mean mid-write — treating that as "empty portfolio" would wave
        # through deleting a strategy that IS routing real money. A delete can
        # wait; a flattened live position can't be undone.
        raise RuntimeError(
            f"portfolio config unreadable ({type(e).__name__}) — try again"
        )
    if not isinstance(cfg, dict):
        raise RuntimeError("portfolio config unreadable (not a dict) — try again")
    # Membership is the key union the reconciler itself reads (lib/portfolio.py):
    # `amounts` is canonical, but pre-2026-08-03 configs have none — they still
    # trade off `weights` + `exchanges` (strategy_amounts' fallback keeps them
    # "trading identically"). Checking `amounts` alone waves those members
    # through, and the reconciler flattens the live position the moment its
    # target vanishes.
    members = set()
    for key in ("amounts", "weights", "exchanges"):
        val = cfg.get(key)
        if isinstance(val, dict):
            members |= set(val)
    if name in members:
        # Unbound machine (no venue in .env) and this member routed nowhere: no money
        # rides on the name — an unbind keeps the portfolio (Wei 10-14), and refusing
        # here would leave the user unable to delete anything until they rebind. The
        # member is pruned with the files (mirror first, config second).
        try:
            with open(os.path.join(WORKSPACE, ".env")) as f:
                bound = _venue_cred_ids(f.read().splitlines())
        except FileNotFoundError:
            bound = set()
        except OSError:
            bound = {"?"}   # unreadable: cannot tell, keep refusing
        routed = (cfg.get("exchanges") or {}).get(name) if isinstance(cfg.get("exchanges"), dict) else None
        try:  # the UI mirror is what the reconciler routes by when it exists
            mex = atomic_file.load_json(
                os.path.join(WORKSPACE, "manager", "amounts.ui.json")).get("exchanges")
            routed = routed or (mex.get(name) if isinstance(mex, dict) else None)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            routed = routed or "?"
        if bound or routed:
            raise RuntimeError(
                "strategy is in the 下單設定 portfolio — remove it there first"
            )
        prune_member = True
    else:
        prune_member = False

    import strategy_reporter  # same runtime dir; resolves consts the way scan() does

    sdir = os.path.join(WORKSPACE, "strategies")
    doomed = []
    if os.path.isdir(sdir):
        for entry in sorted(os.listdir(sdir)):
            if entry.startswith(".") or entry == "__pycache__" or entry.startswith("TEMPLATE"):
                continue
            full = os.path.join(sdir, entry)
            if os.path.isfile(full) and entry.endswith(".py"):
                path, fallback = full, entry[:-3]
            elif os.path.isdir(full) and os.path.isfile(os.path.join(full, "strategy.py")):
                path, fallback = os.path.join(full, "strategy.py"), entry
            else:
                continue
            try:
                # utf-8 explicit for the same Windows-codepage reason as
                # _strategy_cadence — a decode error must not abort the delete
                with open(path, encoding="utf-8", errors="replace") as f:
                    src = f.read()
            except OSError:
                continue
            consts = strategy_reporter.strategy_consts(src)
            if (consts.get("STRATEGY_NAME") or fallback) == name:
                doomed.append(full)
    # Single-file layout writes its backtest output to strategies/<name>/
    # (stats.json / pnl.png, no strategy.py) — take it too, or the deleted
    # strategy's stats and charts linger as a ghost the next scan re-reports.
    out_dir = os.path.join(sdir, name)
    if os.path.isdir(out_dir) and not os.path.isfile(os.path.join(out_dir, "strategy.py")):
        doomed.append(out_dir)

    if not doomed:
        # idempotent: a retry after a half-seen success is a no-op, not an error
        return "delete_strategy=absent"
    # a restore's background re-run still writing into this folder would recreate it
    # (stats.json, versions/) as a strategy with no code. Bounded wait: this runs on the poll
    # loop, and halt / close_all queue behind it (a restore holds the lock for 1–3 s normally,
    # up to _RESTORE_TIMEOUT_S when its subprocess hangs)
    if not _RESTORE_LOCK.acquire(timeout=10):
        raise RuntimeError("a version restore of this machine is in progress — try again")
    try:
        _kill_rerun(name)
        _kill_transfer(name)
    finally:
        _RESTORE_LOCK.release()
    # same for an automatic re-backtest of it (killed within one poll; it never restarts while gone)
    with _AUTO_BT_MU:
        _AUTO_BT_GONE[name] = time.monotonic()
        _AUTO_BT_FRONT[:] = [n for n in _AUTO_BT_FRONT if n != name]
    _auto_bt_wait_stopped(AUTO_BT_SWEEP_WAIT_S, name)
    if prune_member:   # last refusal passed: the membership goes with the files
        _prune_unrouted_member(name)
    entries = set()
    for p in doomed:
        base = os.path.basename(p)
        if os.path.isdir(p):
            shutil.rmtree(p)
            entries.add(base)
        else:
            os.remove(p)
            entries.add(base[:-3] if base.endswith(".py") else base)
    _purge_strategy_schedules(entries)
    # a deleted strategy must not stay in the downtime pause, freezing its
    # symbol after the strategy is gone. Best-effort: the files are gone already.
    try:
        downtime = _in_workspace(_downtime_lib, True)
        for n in entries | {name}:
            if downtime is not None:
                _in_workspace(downtime.forget, n)
    except Exception as e:
        _log(f"downtime pause cleanup failed: {type(e).__name__}")
    return f"delete_strategy={len(doomed)}"


def _cmd_retest_accounts(args):
    """Run the account reader NOW with the stored keys (Wei 2026-08-05: the
    connect-failed page's button must actively re-test on press, not wait for
    the 60s timer). Detached — the reader can take up to its per-venue alarm,
    and blocking here would delay a queued halt. Its account.json write fires
    the path unit / file_watcher, which pushes the fresh report the web is
    burst-polling for."""
    base = os.path.dirname(WORKSPACE)
    reader = os.path.join(base, "current", "account_reader.py")
    sys_py = "python" if platform.system() == "Windows" else "/usr/bin/python3"
    if _local_mode():
        subprocess.Popen([sys.executable, reader], cwd=WORKSPACE, env=_local_child_env(),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_child_kw())
        return "retesting"
    subprocess.Popen([sys_py, reader], cwd=WORKSPACE,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_child_kw())
    return "retesting"


def _capital_admin_password():
    """Administrator RDP password, needed so blaveclaw-reconciler can run as
    Administrator (not LocalSystem) — Capital's SKCOM.dll binds its cert to
    the Administrator identity, and a LocalSystem service fails login with
    error 602 (references/manager.md broker exception). Newest machines keep
    it in credentials/rdp_password.txt, sibling to WORKSPACE (same path
    convention _cmd_retest_accounts uses to reach "current"); oldest
    machines predate that file and keep it in .env as admin_password instead
    (capital-broker.md) — _CRED_KEEP_IDS already special-cases ADMIN because
    that key is real on this fleet. Never put the returned value in a log or
    exception message."""
    pw_path = os.path.join(os.path.dirname(WORKSPACE), "credentials",
                           "rdp_password.txt")
    try:
        with open(pw_path, encoding="utf-8") as f:
            pw = f.read().strip()
        if pw:
            return pw
    except (OSError, ValueError):
        pass
    env_path = os.path.join(WORKSPACE, ".env")
    try:
        with open(env_path, encoding="utf-8") as f:
            for line in f.read().splitlines():
                k, _, v = line.partition("=")
                if k.strip().casefold() == "admin_password" and v.strip():
                    return v.strip()
    except (OSError, ValueError):
        pass
    raise RuntimeError(
        "capital reconciler needs the Administrator RDP password, but "
        f"neither {pw_path} nor .env's admin_password is available")


def _nssm_run(step, timeout=15):
    """Run one `nssm <step>` call with the error handling every caller in
    this function needs. TimeoutExpired's own str() embeds the full argv it
    was given — for the ObjectName step that's the plaintext Administrator
    password — so it must never propagate uncaught up to the command
    dispatch loop's generic `except Exception as e: _log(...)`."""
    try:
        out = subprocess.run(["nssm"] + step, capture_output=True,
                             text=True, timeout=timeout, **_child_kw())
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"nssm {' '.join(step[:3])} timed out")
    if out.returncode != 0:
        raise RuntimeError((out.stderr or out.stdout or "").strip()[:200])


def _register_reconciler_deployment(start_type_ok=None):
    """Upsert the reconciler's state/deployments.json entry (references/manager.md
    health monitoring) — a bootstrap machine has no agent-written entry yet, so
    the freshly (re)started daemon would otherwise die unseen. setdefault, not
    overwrite: an existing entry (already-registered machine) keeps its
    original registered_at.

    start_type_ok: Windows-only outcome of this press's SERVICE_DEMAND_START
    correction (_cmd_restart_reconciler) — True once confirmed applied, False
    if the nssm set call itself failed. Recorded so a machine stuck on
    AUTO_START (against the reboot-must-force-off policy, Wei 2026-08-20)
    leaves a trace in the one place healthcheck/ops already look, instead of
    only ever reaching a stderr log nobody's watching. None (Linux, or a
    Windows call this function makes for other reasons) leaves any existing
    value alone rather than erasing a real prior result with "unknown"."""
    dep_path = os.path.join(WORKSPACE, "state", "deployments.json")
    try:
        deps = atomic_file.load_json_for_update(dep_path)
        entry = deps.setdefault("reconciler", {
            "type": "daemon", "expect_every_minutes": 5,
            "registered_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()),
        })
        if start_type_ok is not None:
            entry["start_type_corrected"] = start_type_ok
            entry["start_type_checked_at"] = time.strftime(
                "%Y-%m-%dT%H:%M:%S", time.gmtime())
        os.makedirs(os.path.dirname(dep_path), exist_ok=True)
        # atomic: a truncate-write killed mid-way leaves a broken JSON, which
        # the next read turns into deps={} — silently wiping every OTHER
        # strategy's health registration with it
        with atomic_file.replacing(dep_path) as f:
            json.dump(deps, f, indent=2)
    except OSError as e:  # still locked: left as it is, not replaced by this entry alone
        _log(f"deployments.json registration failed: {e}")


def _cmd_restart_reconciler(args):
    global _resume_started_at
    if (_resume_started_at is not None
            and time.monotonic() - _resume_started_at < RESUME_START_DEDUPE_S):
        _resume_started_at = None
        return "reconciler already started by resume"
    # Only the user's start (resume / resume_wait) lifts a restart stop; this
    # command can come from other paths (settings 重啟, a turn) and must not.
    if os.path.exists(RESTART_STOP_PATH):
        raise RuntimeError("machine restarted — trading stays stopped until "
                           "the user presses 啟動下單")
    if not _local_mode():  # the desktop daemon's own lock guards its reconciler
        strays = _stray_reconciler_pids()
        if strays:
            raise RuntimeError(f"a reconciler not run by this machine's supervisor is running "
                               f"(pid {strays[0]}) — starting another would double every "
                               f"order; stop that process first")
    return _restart_reconciler(args)


@_ctl_locked
def _restart_reconciler(args, checked=False):
    """Start the order daemon through its watchdog wrapper, never directly —
    the wrapper restarts on crash and alerts on each exit (references/manager.md).
    Not with no venue bound: there is nothing to reconcile against, and an idle
    daemon's fresh heartbeat would freeze the signals (_signals_frozen).
    An unreadable .env raises: on resume HALT is already lifted, and a success
    ack with nothing running would leave the page claiming trading is on.
    args.account: that account's reconciler only (a desktop with several); `held: <id> <CODE>` when it does not start.
    checked: _resume_one asked what could refuse this start, for the one account it starts."""
    acct = _account_arg(args["account"]) if isinstance(args, dict) and "account" in args else None
    if not _bound_venue():
        try:
            open(os.path.join(WORKSPACE, ".env")).close()
        except FileNotFoundError:
            pass
        except OSError as e:
            raise RuntimeError(f"could not read .env ({type(e).__name__}) — reconciler "
                               f"not started; try again") from None
        _log("reconciler start skipped — no venue bound")
        return "no venue bound — reconciler not started"
    multi_host = _local_mode() and callable(getattr(_LOCAL_HOST, "multi", None)) and _LOCAL_HOST.multi()
    # a desktop running several accounts: each account's spawn asks for its own (local_daemon), so a 台指期
    # problem holds that account's reconciler and not the others'
    # an added account has no route of its own to be missing (its cell is the route): the original's holds only that one
    routed = multi_host and acct is not None and _SCOPED_ARG_RE.fullmatch(acct)
    block = None if checked else (None if multi_host else _contracts_start_block()) or (None if routed else _routing_block())
    if block:
        raise RuntimeError(block)
    if acct is not None:
        if not multi_host:   # one account (or the cloud): the machine's only, as `halt {account}` (_only_account)
            _only_account(acct)
        else:
            # an account's 啟動下單 whose reconciler is not running: that one only — the other accounts held or not running stay
            # as they are (a whole-machine start here would bring them up too)
            _known_account(acct)
            held = _LOCAL_HOST.restart_reconciler(account=acct) or []
            _register_reconciler_deployment()
            return "reconciler restarted" + "".join(f"; held: {a} {code}" for a, code in held)
    if _local_mode():
        if _LOCAL_HOST is None:
            raise RuntimeError("the local daemon is not running")
        held = _LOCAL_HOST.restart_reconciler()
        _register_reconciler_deployment()
        if held:
            # several accounts, some started and some held (a 台指期 switch the lib ignores): accepted, and which
            # account did not start and why — `held: <id> <CODE>` (audit desktop-ma-r2 P2-1)
            return "reconciler restarted; " + "; ".join(f"held: {a} {code}" for a, code in held)
        return "reconciler restarted"
    if platform.system() == "Windows":
        try:
            cfg = atomic_file.load_json(os.path.join(WORKSPACE, "manager", "portfolio_config.json"))
            routed = {v for v in (cfg.get("exchanges") or {}).values() if isinstance(v, str)}
        except (OSError, ValueError):
            routed = set()
        # Resolved once, up front, so the Administrator-identity fix applies
        # whichever branch below runs — including the ALREADY-INSTALLED case
        # (service set up for some other venue before Capital was routed
        # through this machine), which is plausibly the more common path and
        # was silently skipped by an earlier version of this function.
        admin_pw = (_capital_admin_password()
                    if any(venue_traits.has(venue_traits.venue_of(v), "windows_identity") for v in routed) else None)

        # Self-bootstrap: a machine where the agent never set up auto-trading
        # has no service yet — install it here (references/manager.md
        # sequence) instead of failing the button. (Linux's equivalent gap —
        # unit file not on the machine yet — can't self-bootstrap the same
        # way: installing a unit needs root, which blaveagent doesn't have.
        # It's covered by the release channel instead, see below.)
        st = subprocess.run(["nssm", "status", "blaveclaw-reconciler"],
                            capture_output=True, timeout=30, **_child_kw())
        if st.returncode != 0:
            ps1 = os.path.join(WORKSPACE, "manager",
                               "start_reconciler_windows.ps1")
            # nssm install doesn't validate the target — installing against a
            # missing ps1 yields a service that flaps silently forever
            if not os.path.isfile(ps1):
                raise RuntimeError("start_reconciler_windows.ps1 missing — "
                                   "workspace too old, run 更新 blave agent first")
            # DEMAND_START, never AUTO_START (Wei 2026-08-20, same policy as
            # the Linux unit's missing [Install]): trading is opt-in and a
            # reboot must force it OFF — the user presses 啟動下單 again to
            # resume. Crash recovery while the service IS running is
            # untouched: that's nssm's AppExit action (default Restart),
            # which respawns the wrapped app independently of the SCM start
            # type — Start only controls boot behavior.
            steps = [
                ["install", "blaveclaw-reconciler", "powershell.exe",
                 "-ExecutionPolicy", "Bypass", "-File", ps1],
                ["set", "blaveclaw-reconciler", "AppDirectory", WORKSPACE],
                ["set", "blaveclaw-reconciler", "Start", "SERVICE_DEMAND_START"],
            ]
            if admin_pw is not None:
                # after AppDirectory, before Start — matches capital-broker.md
                # Step 8's order for the worker service
                steps.insert(2, ["set", "blaveclaw-reconciler", "ObjectName",
                                 ".\\Administrator", admin_pw])
            for step in steps:
                _nssm_run(step)
            # reaching here means every step above, including the
            # Start=SERVICE_DEMAND_START one, returned success
            _register_reconciler_deployment(start_type_ok=True)
        else:
            # stop is best-effort: nssm returns 0 on an already-stopped
            # service, but a HUNG one can outlast the timeout — that must not
            # kill the restart (start is what decides)
            try:
                subprocess.run(["nssm", "stop", "blaveclaw-reconciler"],
                               capture_output=True, timeout=60, **_child_kw())
            except subprocess.TimeoutExpired:
                pass
            if admin_pw is not None:
                # service already existed, possibly still LocalSystem from
                # before Capital was routed here — correct it before start
                _nssm_run(["set", "blaveclaw-reconciler", "ObjectName",
                          ".\\Administrator", admin_pw])
            # Existing machines were installed AUTO_START (pre-2026-08-20
            # policy) — lazily correct the start type on every press, same
            # pattern as the ObjectName fix above. Best-effort: a failed
            # correction must not block trading start (the next press
            # retries) — but the outcome goes into deployments.json either
            # way (not just a log line), so a machine stuck on AUTO_START has
            # a durable, queryable trace instead of depending on someone
            # having watched stderr at the exact moment it failed.
            try:
                _nssm_run(["set", "blaveclaw-reconciler", "Start",
                           "SERVICE_DEMAND_START"])
                _register_reconciler_deployment(start_type_ok=True)
            except RuntimeError as e:
                _log(f"start-type correction to DEMAND_START failed: {e} — "
                     "this machine still auto-resumes trading on reboot")
                _register_reconciler_deployment(start_type_ok=False)
        cmd = ["nssm", "start", "blaveclaw-reconciler"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, **_child_kw())
        if out.returncode != 0:
            raise RuntimeError((out.stderr or out.stdout or "").strip()[:200])
        return "reconciler restarted"

    # Linux. Two ways this machine isn't ready for the systemd path yet:
    # the unit file hasn't landed (release channel hasn't ticked / is stuck —
    # this fleet has broken-updater history) or the sudoers rollout hasn't
    # reached it. In both cases the button falls back to tmux rather than
    # error — this box may have a tmux-supervised daemon running right now,
    # and a skew-triggered RuntimeError here would be a strict regression
    # (works today via tmux -> breaks on this exact machine once this code
    # ships). ONE deliberate exception, below: if the systemd unit is
    # provably RUNNING but sudo can't control it, the button fails honestly
    # instead — starting tmux on top of a live daemon doubles every order.
    #
    # NEVER `systemctl enable` here (Wei 2026-08-20): trading is opt-in and a
    # reboot must force it off, not resume it unattended — see the unit
    # file's own comment (it has no [Install] section, so enable would fail
    # anyway). `restart` alone both starts a stopped unit and restarts a
    # running one, and is all this button is for.
    def _tmux_fallback(reason):
        _log(f"{reason} — falling back to tmux supervision (loses "
             "Restart=always crash recovery — e.g. a platform patch "
             "restarting \"gateway\" — until this machine gets the systemd "
             "unit + sudoers rollout; reboot behavior is unaffected either "
             "way, neither path auto-resumes trading after one)")
        # kill any existing session first: a crash-looping one would
        # otherwise keep its name and this would silently no-op
        subprocess.run(["tmux", "kill-session", "-t", "reconciler"],
                       capture_output=True, timeout=20, **_child_kw())
        cmd = ["tmux", "new-session", "-d", "-s", "reconciler",
               f"cd {WORKSPACE} && bash manager/start_reconciler.sh"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, **_child_kw())
        if out.returncode != 0:
            raise RuntimeError((out.stderr or out.stdout or "").strip()[:200])
        _register_reconciler_deployment()
        return "reconciler restarted (tmux fallback)"

    if not os.path.isfile(RECONCILER_UNIT_PATH):
        return _tmux_fallback(f"{RECONCILER_UNIT} not installed on this "
                              "machine yet")

    # kill any existing tmux session first, unconditionally: the fleet is
    # mid-migration from tmux to blave-agent-reconciler.service (2026-08), so
    # a machine that pressed 啟動下單 before this shipped can still have a
    # live tmux-supervised daemon — leaving it running alongside a freshly
    # started systemd one would double-place every order. The rc is ignored
    # here on purpose, and ONLY here: this function's contract is "a daemon is
    # running when it returns", so a session that refused to die is bounded by
    # the restart/new-session right below. _stop_reconciler cannot do the same
    # — it promises "nothing is watching" and its caller zeroes the 下單設定 on
    # True, so it reads has-session's rc and then kill's rc. Same reason "no
    # session" is success here, including tmux not being installed at all
    # (FileNotFoundError: no binary = no session possible; the systemd path
    # must not require it).
    try:
        subprocess.run(["tmux", "kill-session", "-t", "reconciler"],
                       capture_output=True, timeout=20, **_child_kw())
    except FileNotFoundError:
        pass

    # systemctl restart on a system unit needs root; blaveagent has none by
    # default (Linux runs the runtime unprivileged, unlike Windows where
    # everything is already Administrator — see control/updater.py's runuser
    # comment). `sudo -n` needs the narrow NOPASSWD rule provision.sh writes
    # on new/rebuilt machines (restart + stop only — no enable, see above);
    # on an existing machine that hasn't had the one-time sudoers rollout yet
    # this fails fast (no password prompt).
    restart = subprocess.run(
        ["sudo", "-n", "/usr/bin/systemctl", "restart", RECONCILER_UNIT],
        capture_output=True, text=True, timeout=30, **_child_kw())
    if restart.returncode != 0:
        # sudo failing does NOT mean the unit isn't running: the sudoers rule
        # may have been removed/broken AFTER an earlier successful start.
        # Blindly starting a tmux daemon on top of a live systemd one would
        # double-place every order — check first (is-active needs no root).
        # Wei 2026-08-20: when the unit IS running but uncontrollable, the
        # button must fail honestly, not silently double the daemons.
        state = subprocess.run(["systemctl", "is-active", RECONCILER_UNIT],
                               capture_output=True, text=True, timeout=15, **_child_kw())
        # Kept identical to _stop_reconciler's running-set on purpose — three
        # audit rounds in a row caught a gap in exactly one of these two sets
        # not matching the other, so: deactivating raises too (the dying
        # process can reconcile for up to TimeoutStopSec more; by the user's
        # retry it's inactive and the fallback below fires cleanly), and
        # failed/reloading are both "uncertain, not confirmed stopped" for
        # the same reason — see _stop_reconciler's failed comment.
        if state.stdout.strip() in ("active", "activating", "deactivating",
                                    "failed", "reloading"):
            raise RuntimeError(
                f"{RECONCILER_UNIT} is running but cannot be controlled — "
                f"sudo systemctl restart failed "
                f"({(restart.stderr or '').strip()[:150]}); fix the sudoers "
                "rule (/etc/sudoers.d/blave-agent-reconciler)")
        return _tmux_fallback(
            f"sudo systemctl restart {RECONCILER_UNIT} failed "
            f"({(restart.stderr or '').strip()[:200]}) and the unit is not "
            "running")
    _register_reconciler_deployment()
    return "reconciler restarted"


def _write_close_all_pass():
    """lib/guard.CLOSE_ALL_PASS_PATH, stamped now: the flatten about to launch
    claims it within CLOSE_ALL_PASS_TTL_S. The only writer (a test enumerates).
    False = not written: the caller must not report a close as started."""
    try:
        _write_atomic(os.path.join(WORKSPACE_STATE, "close_all_pass.json"),
                      json.dumps({"ts": time.time()}))
        return True
    except OSError as e:
        _log(f"close-all pass not written ({type(e).__name__}) — nothing launched")
        return False


def _flatten_already_running():
    """Is a manager/flatten.py holding state/flatten.lock right now?

    ADVISORY — it only shapes the ack. The real single-flight guard is
    flatten.py's own lock (manager/flatten.py › SINGLE-FLIGHT): between this
    probe and the child actually taking the lock there is a window, so two
    presses can both be told "started" and the loser will exit on its own.
    That degrades the message, never the safety — and the first flatten IS
    running either way, which is what the user asked for.

    Unreadable / no lock primitive → False: never let this probe be the reason
    a panic close isn't launched.

    The probe takes the lock for an instant (flock here; on Windows msvcrt.locking): a flatten starting in that
    same instant sees it held, exits as already-running and closes nothing — why flatten_running() never probes."""
    return _lock_held(os.path.join(WORKSPACE, "state", "flatten.lock")) \
        or _lock_held(os.path.join(WORKSPACE_STATE, "flatten_all.lock"))


def _others_left_to_close():
    """The flatten running is one account's own, on a machine with several: the whole machine's close must still start,
    or the other accounts keep their positions (audit ma-ui-026 八-4). The account already closing is not closed twice:
    flatten.py --account finds its lock held and exits. How many accounts there are cannot be told → True, by the same
    lock."""
    if _lock_held(os.path.join(WORKSPACE_STATE, "flatten_all.lock")):
        return False
    try:
        return _multi_account_or_none() is not False
    except Exception:
        return True


def _lock_held(path):
    """Another process holds this flatten lock file now (False when it does not exist or cannot be told)."""
    if not os.path.isfile(path):
        return False
    try:
        fh = open(path, "a+")
    except OSError:
        return False
    try:
        if platform.system() == "Windows":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            # a fresh open() = a separate open-file-description, so flock here
            # contends with the child's exactly like another process would
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    except ImportError:
        return False
    finally:
        fh.close()


# Every local-mode flatten launched, for flatten_running: this process's Popens, and their pids
# appended to state/flatten_pids (one per line) so a restarted daemon still sees them. A list, not
# one slot: a double press can start two before either takes flatten.lock (the loser exits at once).
_FLATTEN_PROCS = []
_FLATTEN_LOCK = threading.Lock()
_FLATTEN_PIDS_MAX = 8   # flatten_running reads only the newest this many
_FLATTEN_CHECK_BUDGET_S = 10   # all lookups of one flatten_running, inside _status_lock
_FLATTEN_PIDS_STALE_S = 6 * 3600   # list untouched this long → dropped whole


def _flatten_pids_path():
    return os.path.join(WORKSPACE_STATE, "flatten_pids")


def _record_flatten(proc):
    with _FLATTEN_LOCK:
        _FLATTEN_PROCS.append(proc)
        try:
            atomic_file.append_line(_flatten_pids_path(), f"{proc.pid}\n")
        except OSError as e:   # only a restarted daemon loses sight of it; the flatten itself runs
            _log(f"close_all: flatten pid not recorded: {type(e).__name__}")


def flatten_running():
    """Is a close-all flatten running right now? For the desktop status file (daemon.flattening:
    the 06:00 scheduled update waits it out). Never touches state/flatten.lock — taking it, even
    for a moment every few seconds, would make a flatten starting in that instant exit as
    already-running and close nothing; on Windows flatten.py's msvcrt lock also fails a plain read.
    This process's Popens first (poll, no subprocess); then the recorded pids, identity-checked on
    the command line like _mgmt_pid_alive (a reused pid is not a flatten). Dead pids are pruned,
    so the list empties once every flatten is gone. A flatten not launched by a daemon (an agent
    running manager/flatten.py by hand) is not seen."""
    with _FLATTEN_LOCK:
        _FLATTEN_PROCS[:] = [p for p in _FLATTEN_PROCS if p.poll() is None]
        if _FLATTEN_PROCS:
            return True
    path = _flatten_pids_path()
    try:
        if time.time() - os.path.getmtime(path) > _FLATTEN_PIDS_STALE_S:
            # no flatten runs this long: whatever is listed is long gone, and checking it costs a
            # ps / powershell per pid every status write
            with _FLATTEN_LOCK:
                if time.time() - os.path.getmtime(path) > _FLATTEN_PIDS_STALE_S:
                    os.remove(path)
            return False
        raw = atomic_file.read_bytes(path).decode("ascii", errors="replace")
    except OSError:
        return False
    # only the newest few: state/ is agent-writable, and each check below is a ps / powershell
    # inside _status_lock — a padded list must not stall the heartbeat
    tail = raw.split()[-_FLATTEN_PIDS_MAX:]
    pids = {int(x) for x in tail if x.isdigit() and int(x) > 1}
    # outside the lock: on Windows each check is a powershell, and _record_flatten (the close_all
    # ack path) must not wait behind it. A lookup that failed (None) is neither: kept for next time,
    # not counted — pruning it would lose a live flatten for good
    deadline = time.monotonic() + _FLATTEN_CHECK_BUDGET_S
    cmds = {}
    for pid in sorted(pids):   # past the budget the rest count as not looked up: kept, not counted
        cmds[pid] = _pid_cmdline_or_none(pid) if time.monotonic() < deadline else None
    alive = {pid for pid, c in cmds.items() if c is not None and "manager/flatten.py" in c.replace("\\", "/")}
    dead = {pid for pid, c in cmds.items() if c is not None and pid not in alive}
    if dead or len(tail) < len(raw.split()) or not raw.endswith("\n"):
        with _FLATTEN_LOCK:   # re-read: a pid appended meanwhile is kept
            try:
                cur = atomic_file.read_bytes(path).decode("ascii", errors="replace").split()
                keep = [x for x in cur[-_FLATTEN_PIDS_MAX:] if x.isdigit() and int(x) > 1 and int(x) not in dead]
                if keep:
                    with atomic_file.replacing(path) as f:
                        f.write("".join(f"{x}\n" for x in keep))
                else:
                    os.remove(path)
            except OSError:
                pass   # pruned next time
    return bool(alive)


def optimize_running():
    """manage_optimize holds _OPT_LOCK from validation until its Deferred cleanup — the status
    file's daemon.optimizing. Dies with this process; the shell only trusts a fresh heartbeat."""
    return _OPT_LOCK.locked()


def _capital_only_unflattenable():
    """Same verdict the report sends as can_flatten=false (flatten.py already
    known present here). Unreadable → False: never let this be why a panic
    close isn't launched — flatten.py skips the 群益 leg on its own."""
    try:
        import portfolio_reporter
        return not portfolio_reporter.can_flatten(portfolio_reporter.venues())
    except Exception:
        return False


# same mapping as manager/flatten.py _book_key (tests hold them equal) — copied,
# not imported: this runtime may sit on an older workspace
_CAPITAL_BOOK_KEY = {"TX": "TXF", "MTX": "MXF", "TM": "TMF"}
_CAPITAL_FUT_RE = re.compile(r"^(MTX|TX|TM)(\d{2})(0[1-9]|1[0-2])$")


def _capital_open_book_keys():
    """"TMF,TXF" from the 群益 worker's snapshot file (never logs in to SKCOM);
    "" when it can't be read — the platform then words it without symbols.
    self_ledger on → only the bot's own positions, same scope as flatten.py,
    so the user isn't told to close positions they deliberately hold."""
    try:
        from lib.account_capital import get_positions
        positions = dict(get_positions({}))
    except Exception:
        return ""
    ledger = None
    try:
        import lib.portfolio as _pf
        cfg = _pf.load_portfolio_config()
        own = getattr(_pf, "own_positions_only", None)
        # no baseline = no trustworthy book (flatten.py closes nothing then) → list them all
        ready = _pf.book_ready(cfg) if hasattr(_pf, "book_ready") else bool(_pf._load_ledger_seed()["seeded_at"])
        if (own(cfg) if own else cfg.get("self_ledger")) and ready:
            ledger = (_pf.ledger_positions(venue_traits.CAPITAL) if hasattr(_pf, "book_ready")
                      else _pf.ledger_positions())
    except Exception:
        ledger = None  # unreadable (or pre-ledger workspace) → list them all
    try:
        keys = set()
        for sym, p in positions.items():
            sym = str(sym).upper()
            m = _CAPITAL_FUT_RE.match(sym)
            key = _CAPITAL_BOOK_KEY[m.group(1)] if m else sym
            if ledger is not None:
                led = ledger.get(key)
                if not led or led.get("side") != (p.get("side") if isinstance(p, dict) else None):
                    continue
            keys.add(key)
        return ",".join(sorted(keys))
    except Exception:
        return ""  # a bad row must not cost the row itself


@contextlib.contextmanager
def _order_errors_lock():
    """lib/portfolio._order_errors_lock, the same file: what is read, changed and written back under it loses no row another
    process writes. Past its 2 s, or on a workspace without it, the file is written all the same."""
    with contextlib.ExitStack() as held:
        try:
            lock = _in_workspace(lambda: _ws_portfolio()._file_lock)
            held.enter_context(lock(os.path.join(WORKSPACE, "state", "order_errors.lock"), 2))
        except Exception as e:
            _log(f"order_errors.json is written without its lock ({type(e).__name__})")
        yield


@_order_errors_lock()
def _record_manual_close_row(symbols):
    """Built here rather than via lib.portfolio._record_order_error(extra=...):
    an older workspace's version doesn't take the extra fields."""
    from datetime import datetime
    path = os.path.join(WORKSPACE, "manager", "order_errors.json")
    try:
        rows = atomic_file.load_json(path)
    except FileNotFoundError:
        rows = []
    except ValueError:
        rows = None
    # = lib/portfolio._order_errors_for_update: an OSError (still locked) raises to the caller;
    # not JSON / not a list is set aside as .corrupt, not written over
    if not isinstance(rows, list):
        atomic_file.replace_retry(path, path + ".corrupt")
        rows = []
    row = {"kind": "manual_close_required", "symbols": symbols, "reason": "identity",
           "ts": datetime.utcnow().isoformat(), "symbol": "*", "exchange": venue_traits.CAPITAL,
           "error": "close-all: 群益部位未平倉(此身分無法登入群益 API),請在群益下單軟體手動平倉"}
    rows.append(row)
    # the workspace's budgets, so rejection rows never cost a parked or close-all row its place.
    # Looked up on the module as it is on disk now (_ws_portfolio re-reads a lib/portfolio.py an
    # update replaced under this process), at call time.
    def _keep_fn():
        import importlib
        mod = _ws_portfolio()
        fn = getattr(mod, "_keep_order_error_rows", None)
        if fn is None:   # imported before an update without _ws_portfolio seeing it: read the file once more
            fn = getattr(importlib.reload(mod), "_keep_order_error_rows", None)
        return fn

    try:
        keep = _in_workspace(_keep_fn)
    except Exception:
        keep = None
    try:
        rows = keep(rows, row) if keep else rows[-5:]   # a workspace from before them keeps its newest 5
    except Exception:
        rows = rows[-5:]
    with atomic_file.replacing(path) as f:  # rows came from a file the agent can write
        json.dump(rows, f, indent=2)


def _cmd_close_all(args):
    """Panic: trip HALT synchronously, then flatten every venue position in a
    detached process (fills can take a while — the command loop must not wait;
    results surface through orders.jsonl → the report, like everything else).

    Ack vocabulary (opaque `close_all=<state>` string, same shape throughout —
    nothing downstream matches on the value, so new states are additive):
      started        — HALT tripped, a flatten was launched
      already_running — HALT tripped, but one flatten is already working (on a machine
                       with several accounts: a machine-wide one, _others_left_to_close); this
                       press launched nothing. The 暫停/全部平倉 buttons stay
                       pressable on purpose (Wei), so a second press is normal
                       and means "stop faster" — the UI should say 已經在平倉了
                       rather than pretend it sent another one, because a
                       second flatten on 群益 would open a reversed position
                       (manager/flatten.py › SINGLE-FLIGHT)
      halted_only    — this workspace has no manager/flatten.py
      halted_capital_manual — HALT tripped, nothing launched: 群益 is the only
                       closable venue and this identity can't log in to SKCOM
                       (portfolio_reporter.can_flatten); recorded in
                       order_errors for the user to close by hand
    After a machine restart (state/reconciler_stopped.json, Wei 2026-09-22) the
    press still closes but does NOT halt (unless this workspace's reconciler
    has no restart gate — then it halts as before), and the machine stays stopped: the
    flatten gets a one-time close-only pass (lib/guard.claim_close_all_pass) and
    every state above carries a `restart_stopped:` prefix instead of the halt —
    e.g. `close_all=restart_stopped:started`."""
    if "account" in args:
        acct = _account_arg(args.get("account"))
        multi = _multi_account_or_none()
        if multi is None:
            # cannot tell whose it is: never a failed stop, never a close of the wrong account — paused whole
            if os.path.exists(os.path.join(WORKSPACE_STATE, "HALT")):
                _mark_halt_press(already_halted=True)   # paused already: kept as written (as _close_all)
            else:
                from lib.guard import trip_halt
                trip_halt(f"close {acct}: .env unreadable — the whole machine is paused, nothing closed", "web")
            return "close_all=halted_only"
        if multi:
            return _close_account(acct, "close_all")
        _only_account(acct)   # one account here: it is the machine's close — only for that account's id
    return _close_all("close_all")


def _close_all(label, argv=(), out=None):
    """_cmd_close_all's body; close_then_unbind runs the same path with its own ack label and
    flatten.py arguments (--venues / --request-id). `out` gets this press's close_id and whether
    it wrote the HALT itself (halted_here) — the only proof the unbind may lift it later."""
    from lib.guard import trip_halt

    restart = os.path.exists(RESTART_STOP_PATH)
    prefix = f"{label}=restart_stopped:" if restart else f"{label}="
    flatten_path = os.path.join(WORKSPACE, "manager", "flatten.py")
    try:
        with open(flatten_path, encoding="utf-8") as f:
            claims_pass = "claim_close_all_pass" in f.read()
    except OSError:
        claims_pass = False
    # No HALT only when the record really holds everything back: the reconciler
    # is proven gated (_reconciler_gated) AND this flatten claims the pass.
    # Anything else — an old reconciler that only honours HALT, an old flatten —
    # trips it synchronously as before, or the old reconciler re-opens what the
    # flatten closes.
    halted_here = False
    # this press's id: on the HALT it rewrites and in the flatten's last_flatten.json, so a page
    # pairs the two without a time window; already_halted = pressed while already paused, so a
    # page does not read this press as a new pause nor pair the HALT's close_id with it
    close_id = f"ca{int(time.time() * 1000)}"
    already_halted = os.path.exists(os.path.join(WORKSPACE_STATE, "HALT"))
    if out is not None:
        out.update(close_id=close_id, halted_here=False)
    if not (restart and claims_pass and _reconciler_gated()):
        if already_halted:
            # paused already (an automatic pause included): the HALT is kept as written — its
            # reason, source, ts, mismatch / unexplained stay on the page — only this press is added
            _mark_halt_press(close_id=close_id, already_halted=True)
        else:
            trip_halt("close all positions", "web")
            halted_here = True
            if out is not None:
                out["halted_here"] = True
            # closing flipped once a flatten is known to be running
            _mark_halt_closing(False, close_id=close_id, already_halted=False)
    result = None
    try:
        result = _close_all_launch(prefix, restart, claims_pass, flatten_path,
                                   tuple(argv) + ("--close-id", close_id))
        return result
    finally:
        if (halted_here or already_halted) and _CLOSE_ALL_CLOSING_RE.search(result or ""):
            # a pause another close-all wrote ("close all positions") now closes; any other pause's
            # HALT is left as it is (_mark_halt_closing touches only that reason)
            _mark_halt_closing(True)
        if (result or "").endswith("already_running"):
            # this press launched nothing: the HALT names the flatten that is running, so the page's
            # close_id pairing waits for that one (its last_flatten.json is written at its start)
            running = (_read_last_flatten() or {}).get("close_id")
            if isinstance(running, str) and running:
                _mark_halt_press(close_id=running)


def _mark_halt_press(**fields):
    """Add this press's fields (close_id / already_halted) to the HALT on, nothing else
    rewritten. Never creates a HALT; best effort, as _mark_halt_closing. True when a HALT carries them."""
    path = os.path.join(WORKSPACE_STATE, "HALT")
    try:
        info = atomic_file.load_json(path)
        if not isinstance(info, dict):
            return False
        if all(info.get(k) == v for k, v in fields.items()):
            return True
        info.update(fields)
        if os.path.exists(path):  # a resume in between removed it: never re-create the HALT
            with atomic_file.replacing(path) as f:
                json.dump(info, f)
            return True
    except (OSError, ValueError) as e:
        _log(f"HALT press mark failed: {type(e).__name__}: {e}")
    return False


# close_all acks that mean a flatten is working (the shell's daemon.closeAllStarted reads the same)
_CLOSE_ALL_CLOSING_RE = re.compile(r"=(?:restart_stopped:)?(?:started|already_running)$")


def _mark_halt_closing(closing, **extra):
    """Record on the close-all HALT whether positions are actually being closed —
    the pages word the pause row from it ("closing positions" vs only paused); the
    reason alone is written before the listener knows (halted_only / capital_manual
    never close). `extra`: the press's close_id / already_halted. Best effort: the HALT
    itself is what stops trading, never risked here."""
    path = os.path.join(WORKSPACE_STATE, "HALT")
    try:
        info = atomic_file.load_json(path)
        if not isinstance(info, dict) or info.get("reason") != "close all positions" or (
                info.get("closing") == closing and all(info.get(k) == v for k, v in extra.items())):
            return
        info["closing"] = closing
        info.update(extra)
        if os.path.exists(path):  # a resume in between removed it: never re-create the HALT
            with atomic_file.replacing(path) as f:
                json.dump(info, f)
    except (OSError, ValueError) as e:
        _log(f"close_all: HALT closing mark failed: {type(e).__name__}: {e}")


def _close_all_launch(prefix, restart, claims_pass, flatten_path, argv=()):
    if not os.path.isfile(flatten_path):
        # workspace 還沒更新到有平倉層——誠實回報只掛了 halt(reporter 的
        # can_flatten 同一判準,前端本來就不會給這顆選項;這裡是最後防線)
        return prefix + ("nothing_closed" if restart else "halted_only")
    if _flatten_already_running() and not _others_left_to_close():
        return prefix + "already_running"
    if _capital_only_unflattenable():
        # 前端照 can_flatten 不會給這顆;舊畫面/舊報告還是可能送來。不起 flatten:
        # 還沒更新的 flatten.py 會在這個身分下硬登 SKCOM(602)
        try:
            _record_manual_close_row(_capital_open_book_keys())
        except Exception:
            pass
        return prefix + ("capital_manual" if restart else "halted_capital_manual")
    pass_written = False
    if restart and claims_pass:
        if not _write_close_all_pass():
            return prefix + "nothing_closed"  # the flatten could close nothing without it
        pass_written = True
    try:
        return _launch_flatten(prefix, argv)
    except BaseException:
        if pass_written:  # never leave a claimable pass behind a flatten that did not start
            try:
                os.remove(os.path.join(WORKSPACE_STATE, "close_all_pass.json"))
            except OSError:
                pass
        raise


# manager/flatten.py EXIT_ALREADY_RUNNING (the runtime does not import the workspace module)
FLATTEN_EXIT_ALREADY_RUNNING = 3


def _kick_when_flatten_exits(proc, account=None):
    """The positions the page shows are the reconciler's snapshot, and a
    flatten sells without a round: the closes stayed invisible until the
    heartbeat (29026, 2026-09-24: five minutes). manager/flatten.py kicks on
    its own now; this covers a workspace whose flatten.py predates that (the
    runtime updates first). Under the HALT that round only re-reads. Windows
    launches through powershell and has no process to wait on."""
    if not hasattr(proc, "wait"):
        return

    def _run():
        try:
            proc.wait()
        finally:
            # the loser of a double press exits within a second having sold
            # nothing: kicking then makes the reconciler read the half-closed
            # account while the holder is still selling. The holder's exit kicks.
            if proc.returncode != FLATTEN_EXIT_ALREADY_RUNNING:
                _kick_reconciler()
                if account:
                    _kick_reconciler(account)   # an account's flatten (--account): its own reconciler's kick too

    threading.Thread(target=_run, daemon=True).start()


def _flatten_account(argv):
    """The scoped account a flatten argv names (`--account <id>`), or None."""
    argv = list(argv)
    i = argv.index("--account") + 1 if "--account" in argv else 0
    acct = argv[i] if 0 < i < len(argv) else None
    return acct if isinstance(acct, str) and _SCOPED_ARG_RE.fullmatch(acct) else None


def _launch_flatten(prefix, argv=()):
    global _close_launched
    _close_launched = argv[argv.index("--close-id") + 1] if "--close-id" in argv else None
    # log 進檔案不進 DEVNULL:detached 程序的失敗路徑(沒 order lib、平倉炸)
    # 除了 order_errors.json 外,還要有完整紀錄可查
    log_path = os.path.join(WORKSPACE, "state", "flatten.log")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    # 環境走 denylist 不走 allowlist:Windows 的 python 少了 SystemRoot 等
    # 系統變數會直接起不來;要擋的只有 bridge 的 BLAVE_* 秘密
    child_env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_") or k == HL_TESTNET_ENV}
    child_env["BLAVE_AGENT_WORKSPACE"] = WORKSPACE
    if _local_mode():
        # own session: the flatten must outlive a daemon that is shutting down
        # 統一's and 群益's closes log in. Each flagged vault reads exactly one line off stdin and
        # keeps only its own keys: the merged line once per vault that has secrets
        held = [json.loads(x) for x in (president_connect.secret_line(), capital_local.secret_line(),
                                        hyperliquid_connect.secret_line()) if x]
        line = "".join(json.dumps({k: v for d in held for k, v in d.items()}) + "\n" for _ in held)
        flags = {**president_connect.child_flags(), **capital_local.child_flags(), **hyperliquid_connect.child_flags()}
        with atomic_file.open_append(log_path) as logf:
            proc = subprocess.Popen([sys.executable, "manager/flatten.py", *argv], cwd=WORKSPACE,
                                    env=_local_child_env(**flags),
                                    stdout=logf, stderr=logf, start_new_session=True,
                                    **_child_kw(**({"stdin": subprocess.PIPE} if line else {})))
        _record_flatten(proc)
        if line:
            try:
                proc.stdin.write(line.encode("utf-8"))
                proc.stdin.close()
            except OSError:
                pass
        _kick_when_flatten_exits(proc, _flatten_account(argv))
        return prefix + "started"
    if platform.system() == "Windows":
        # Start-Process opens the output files itself, and one account's flatten may still be writing its own when the
        # whole machine's starts: a name each, or the second might not start (audit ma-ui-026 九-5). Not
        # _flatten_account: it does not name the original account.
        argv = list(argv)
        own = argv[argv.index("--account") + 1] if "--account" in argv else "venues" if "--venues" in argv else None
        log_path = os.path.join(WORKSPACE, "state", f"flatten.{own}.log") if own else log_path
    if platform.system() == "Windows" and _capital_admin_scope(argv):
        try:
            _launch_flatten_as_admin(argv, log_path, child_env)
            return prefix + "started"
        except Exception as e:
            # the old launch below: the others close, 群益 is skipped and recorded as manual
            _log(f"flatten: Administrator launch failed ({type(e).__name__}) — started as this identity")
    if platform.system() == "Windows":
        _launch_flatten_windows(argv, log_path, child_env)
        return prefix + "started"
    # Linux:bridge unit 是 KillMode=process(見 systemd/blave-agent-web.service)
    # ——重啟只殺 bridge 本體,flatten 活到收工
    with atomic_file.open_append(log_path) as logf:
        proc = subprocess.Popen(
            ["python3", "manager/flatten.py", *argv],
            cwd=WORKSPACE, env=child_env,
            stdout=logf, stderr=logf, start_new_session=True, **_child_kw()
        )
    _kick_when_flatten_exits(proc, _flatten_account(argv))
    return prefix + "started"


def _launch_flatten_windows(argv, log_path, child_env):
    # 脫離 NSSM 的 process tree:bridge 重啟時 NSSM 會殺整棵樹,平倉做一半
    # 被砍=HALT 掛著、倉平一半。經由一個立刻退場的 powershell 中轉
    # (Start-Process 的子程序在 powershell 死後變孤兒,樹掃描摸不到)。
    ps_cmd = (
        f"Start-Process -WindowStyle Hidden -FilePath python "
        f"-ArgumentList {','.join(repr(a) for a in ('manager/flatten.py', *argv))} "
        f"-WorkingDirectory '{WORKSPACE}' "
        f"-RedirectStandardOutput '{log_path}.out' "
        f"-RedirectStandardError '{log_path}.err'"
    )
    subprocess.Popen(["powershell", "-NoProfile", "-Command", ps_cmd],
                     cwd=WORKSPACE, env=child_env,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_child_kw())


CAPITAL_FLATTEN_TASK = "BlaveCapitalFlatten"
_ADMIN_FLATTEN_ARG_RE = re.compile(r"^[A-Za-z0-9_,.-]{1,200}$")
_ADMIN_FLATTEN_CMD_S = 20       # the task's .cmd reports python found within this, or the ack falls back
_ADMIN_FLATTEN_POLL_S = 5
_ADMIN_FLATTEN_MAX_S = 2 * 3600  # a flatten that never wrote done_at: the task is dropped anyway
ADMIN_FLATTEN_STATUS = os.path.join(WORKSPACE_STATE, "flatten_admin.status")


def _capital_admin_scope(argv):
    """Cloud Windows, a 群益 position in this flatten's scope (--venues, else every bound venue),
    and portfolio_reporter.capital_admin_switch: start it as Administrator, or it skips 群益."""
    try:
        import portfolio_reporter
        if not portfolio_reporter.capital_admin_switch():
            return False
        args = list(argv)
        scope = (set(args[args.index("--venues") + 1].split(",")) if "--venues" in args
                 else set(portfolio_reporter.venues()))
        return any(venue_traits.has(venue_traits.venue_of(v), "windows_identity") for v in scope)
    except Exception:
        return False


def _admin_status():
    try:
        with open(ADMIN_FLATTEN_STATUS, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def _flatten_started_since(t):
    """manager/flatten.py writes last_flatten.json (done_at None) once it holds its lock: a record
    started at or after `t` is this launch's. Read, never the lock — probing flatten.lock can make
    a flatten starting that instant exit already_running."""
    last = _read_last_flatten() or {}
    try:
        return float(last.get("started_at") or 0) >= t - 1, last.get("done_at") is not None
    except (TypeError, ValueError):
        return False, False


def _launch_flatten_as_admin(argv, log_path, child_env):
    """manager/flatten.py through a one-shot Administrator task (capital_connect's vehicle). The
    task runs a .cmd: schtasks /tr is capped at 261 characters and sets no working directory or
    environment. Never BLAVE_AGENT_LOCAL — flatten.py would judge the identity by the desktop's
    rule. The .cmd writes ADMIN_FLATTEN_STATUS: `nopython`, `running`, then `exit <code>`.
    Raises (the caller then starts it as this identity) unless `running` shows within
    _ADMIN_FLATTEN_CMD_S; after that a watcher starts it as this identity if python exited
    without the flatten ever starting, and drops the task once it is done."""
    bad = '"%&^|<> '
    if any(c in WORKSPACE + log_path for c in bad) or not all(_ADMIN_FLATTEN_ARG_RE.match(a) for a in argv):
        raise RuntimeError("path or argument not usable in a .cmd")
    status = ADMIN_FLATTEN_STATUS
    script = os.path.join(WORKSPACE_STATE, "flatten_admin.cmd")
    _write_atomic(script, "\n".join([
        "@echo off",
        f'cd /d "{WORKSPACE}"',
        f'set "BLAVE_AGENT_WORKSPACE={WORKSPACE}"',
        'set "BLAVE_AGENT_LOCAL="',
        f'where python >nul 2>nul || (echo nopython> "{status}" & exit /b 9009)',
        f'echo running> "{status}"',
        f'python manager\\flatten.py {" ".join(argv)} >> "{log_path}.out" 2>> "{log_path}.err"',
        # redirect first: "...%ERRORLEVEL%> f" reads a lone digit before > as a stream handle (2> etc.)
        f'>"{status}" echo exit %ERRORLEVEL%', ""]))
    try:
        os.remove(status)
    except OSError:
        pass
    launched = time.time()
    capital_connect.run_detached_as_administrator(f'cmd /c "{script}"', _capital_admin_password(),
                                                  CAPITAL_FLATTEN_TASK)
    deadline = launched + _ADMIN_FLATTEN_CMD_S
    while not _admin_status() and time.time() < deadline:
        time.sleep(0.5)
    if _admin_status() in ("", "nopython"):
        _drop_admin_task()
        raise RuntimeError(f"Administrator task did not start python ({_admin_status() or 'no status'})")

    def _watch():
        while time.time() - launched < _ADMIN_FLATTEN_MAX_S:
            started, done = _flatten_started_since(launched)
            st = _admin_status()
            if done or (started and st.startswith("exit")):
                break
            if st.startswith("exit") and st != f"exit {FLATTEN_EXIT_ALREADY_RUNNING}":
                # python ran and left without the flatten ever starting (import error, crash):
                # nothing was closed on ANY venue — start it as this identity (群益 recorded manual)
                _log(f"flatten: the Administrator run ended before starting ({st}) — started as this identity")
                try:
                    _launch_flatten_windows(argv, log_path, child_env)
                except Exception as e:
                    _log(f"flatten: fallback launch failed ({type(e).__name__})")
                break
            if st.startswith("exit"):
                break   # another flatten held the lock: that one closes
            time.sleep(_ADMIN_FLATTEN_POLL_S)
        _drop_admin_task()

    threading.Thread(target=_watch, daemon=True).start()


def _drop_admin_task():
    try:
        capital_connect.drop_task(CAPITAL_FLATTEN_TASK)
    except Exception as e:
        _log(f"flatten: Administrator task not dropped ({type(e).__name__})")


# ── 平倉後解除綁定(close_then_unbind;spec unbind-positions §5) ─────────────────────
# One command owns the whole order — close, confirm flat, only then drop the keys — so a page
# reloaded or an app closed halfway never leaves keys gone with positions open, or a close sent
# with the keys already gone. The request waits in UNBIND_AFTER_CLOSE_PATH; manager/flatten.py
# writes its result to LAST_FLATTEN_PATH; unbind_after_close_tick (on the command thread of both
# the cloud listener and the desktop daemon, so it survives a restart) decides once that result
# is in: everything closed and re-read flat → credentials_remove; anything else → held, keys kept,
# nothing sent again on its own. The HALT stays, except the one this press wrote itself when the
# only thing left open is a close the market refused (Wei 11-16, _lift_own_halt).

UNBIND_AFTER_CLOSE_PATH = os.path.join(WORKSPACE_STATE, "unbind_after_close.json")
LAST_FLATTEN_PATH = os.path.join(WORKSPACE_STATE, "last_flatten.json")
_UNBIND_RID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_UNBIND_START_GRACE_S = 300   # > guard.TURN_MONEY_WAIT_S (90): a flatten waiting on a turn has not written yet
_UNBIND_PROBE_EVERY_S = 60    # a crashed flatten (no pid to watch) is found by its released lock
_UNBIND_TICK_EVERY_S = 2
_UNBIND_TICK = {"next": 0.0, "probed": 0.0}


def _flatten_supports_unbind():
    """The workspace's flatten.py takes --venues / --request-id and writes last_flatten.json —
    the runtime ships first, and an older flatten would close every venue and report nothing.
    Same artifact test as the report's can_close_unbind."""
    try:
        with open(os.path.join(WORKSPACE, "manager", "flatten.py"), encoding="utf-8") as f:
            src = f.read()
    except OSError:
        return False
    return "last_flatten.json" in src and '"--request-id"' in src and '"--venues"' in src


def _read_unbind_marker():
    try:
        m = atomic_file.load_json(UNBIND_AFTER_CLOSE_PATH)
    except (OSError, ValueError):
        return None
    return m if isinstance(m, dict) and isinstance(m.get("env"), list) else None


def _drop_unbind_marker():
    try:
        os.remove(UNBIND_AFTER_CLOSE_PATH)
    except FileNotFoundError:
        pass


def _write_unbind_marker(m):
    _write_atomic(UNBIND_AFTER_CLOSE_PATH, json.dumps(m))


def _read_last_flatten():
    try:
        r = atomic_file.load_json(LAST_FLATTEN_PATH)
    except (OSError, ValueError):
        return None
    return r if isinstance(r, dict) else None


def _tw_positions_held(vid):
    """Does the bot hold anything on this TW futures venue? Snapshot file and book only — never
    a broker login. Unreadable → True: the safe answer when the market is shut is not to send."""
    import importlib
    try:
        import lib.portfolio as _pf
        cfg = _pf.load_portfolio_config()
        own = _pf.own_positions_only(cfg) if hasattr(_pf, "own_positions_only") else cfg.get("self_ledger")
        if own and _pf.book_ready(cfg):
            book = _pf.ledger_positions(vid)
            return any(float(r.get("size") or 0) > 0 or float(r.get("qty") or 0) > 0 for r in book.values())
        rows = importlib.import_module(f"lib.account_{venue_traits.venue_of(vid)}").get_positions({})
        rows = rows.values() if isinstance(rows, dict) else rows
        return any(float((r or {}).get("size") or 0) > 0 for r in rows)
    except Exception as e:
        _log(f"close_then_unbind: {vid} positions unread ({type(e).__name__}) — taken as held")
        return True


def _txf_closed_for(scope):
    """A TW futures venue in `scope` holds positions and the TAIFEX session is shut: a market
    IOC now is refused (9902) or, in the pre-open, queued to the open. Holidays are not known
    (lib/tw_clock) — the broker's refusal comes back as a held result then."""
    import importlib
    tw = sorted(v for v in scope if venue_traits.has(venue_traits.venue_of(v), "hand_wired"))
    if not tw:
        return False
    try:
        tc = importlib.import_module("lib.tw_clock")
        if tc.in_session(tc.corrected()):
            return False
    except Exception:
        return True
    return any(_tw_positions_held(v) for v in tw)


def _flatten_refuses_txf():
    try:
        import portfolio_reporter
        return portfolio_reporter.txf_close_refuses()
    except Exception:
        return False


def _manual_venues(scope):
    """The venues in `scope` this machine can't close: opened for reading alone (venue_traits.only_read), or
    only a password-logon Administrator can trade them (群益) and this identity isn't one — the same identity test close_all's
    flatten skips them by (portfolio_reporter.manual_close_venues, the report's side)."""
    looks = {v for v in scope if venue_traits.only_read(venue_traits.venue_of(v))}
    gated = {v for v in scope if venue_traits.has(venue_traits.venue_of(v), "windows_identity")}
    if not gated:
        return looks
    try:
        import portfolio_reporter
        return looks if portfolio_reporter._capital_closable() else looks | gated
    except Exception:
        return looks | gated


# ── one account's close and unbind (spec multi-account-per-host v3 §3.6 M4, §5.6) ───────────────────
# Never the machine's HALT: that account's own pause, then `flatten.py --account <id>` (the workspace's
# flatten closes that account only, with its own lock and result file). One account unbinding at a time
# (UNBIND_BUSY): its close-then-unbind uses the machine's one marker, with `account` in it.

def _flatten_takes_account():
    try:
        with open(os.path.join(WORKSPACE, "manager", "flatten.py"), encoding="utf-8") as f:
            return '"--account"' in f.read()
    except OSError:
        return False


def _account_last_flatten_path(acct):
    """flatten.py --account's result file on a machine with several accounts (the legacy one's too)."""
    return os.path.join(WORKSPACE_STATE, "accounts", acct, "last_flatten.json")


def _account_flatten_busy(acct):
    """Its own flatten holds its lock, or the machine-wide close-all is running."""
    own = os.path.join(WORKSPACE, hang_watch.p("state/flatten.lock", acct))
    return _lock_held(own) or _lock_held(os.path.join(WORKSPACE_STATE, "flatten_all.lock"))


def _close_account(acct, label, argv=()):
    """`close_all {account}` (暫停並平倉這個帳戶) and the close of `close_then_unbind {account}`: its own
    pause (an existing one stays as written), then its flatten. After a machine restart nothing closes
    here — the one-time pass is the whole machine's (the 全部平倉 button), refused by name."""
    _known_account(acct)
    p = f"{label}="
    if os.path.exists(RESTART_STOP_PATH):
        raise RuntimeError("RESTART_STOPPED: the machine restarted — one account cannot be closed now; "
                           "use 全部平倉 for the whole machine")
    close_id = f"ca{int(time.time() * 1000)}"
    own = _trip_account_halt(acct, "close all positions", "web", keep=True, close_id=close_id)
    if not _flatten_takes_account():
        return p + "halted_only"
    if _account_flatten_busy(acct):
        return p + "already_running"
    result = _launch_flatten(p, tuple(argv) + ("--account", acct, "--close-id", close_id))
    if own and result.endswith("started"):
        info = _account_halt_info(acct)
        if info and info.get("close_id") == close_id:
            try:
                _write_atomic(_account_halt_path(acct), json.dumps({**info, "closing": True}))
            except OSError as e:
                _log(f"close_all {acct}: HALT closing mark failed ({type(e).__name__})")
    return result


def _account_env_names(acct, lines):
    """The .env names of one account's rows: an added account's `<ID>_…`; the legacy account's its
    venue's own (standard names, Gate.io's GATE_ too, venue_traits cred_env), never an added one's."""
    up, vid = acct.upper(), venue_traits.venue_of(acct)
    if _fixed_names(vid):   # its fixed names, whichever id owns them (lib/accounts.owner_of)
        return [l.split("=", 1)[0].strip() for l in lines if "=" in l and (
            l.split("=", 1)[0].strip().casefold().startswith(vid + "_")
            or (venue_traits.cred_env(l.split("=", 1)[0].strip()) or (None,))[0] == vid.upper())]
    heads = (up + "_",) if _SCOPED_ARG_RE.fullmatch(acct) else tuple(
        p + "_" for p in (vid.upper(),) + (("GATE",) if vid == "gateio" else ()))
    out = []
    for line in lines:
        k = line.split("=", 1)[0].strip()
        ku = k.upper()
        if "=" not in line or ku.startswith("BLAVE_"):
            continue
        if ku.startswith(heads) and (_SCOPED_ARG_RE.fullmatch(acct) or not re.match(r"[A-Z0-9]+__A[0-9]", ku)):
            out.append(k)
        elif not _SCOPED_ARG_RE.fullmatch(acct) and (venue_traits.cred_env(k) or (None,))[0] == up:
            out.append(k)
    return out


def _drop_account_allocations(acct):
    """The account's cells out of `allocations` (mirror first, then config — the P2-2 order). The legacy
    account: its share is `amounts` — every value 0, every route "" (spec §3.1: no original account
    left). No added account left: `allocations` goes, and the config is a one-account config again."""
    legacy = not _SCOPED_ARG_RE.fullmatch(acct)

    def prune(doc):
        rows = doc.get("allocations") if isinstance(doc.get("allocations"), dict) else {}
        rows = {n: {a: v for a, v in r.items() if a != acct} if isinstance(r, dict) else r
                for n, r in rows.items()}
        if legacy and isinstance(doc.get("amounts"), dict):
            doc["amounts"] = {n: 0 for n in doc["amounts"]}
            if isinstance(doc.get("exchanges"), dict):
                doc["exchanges"] = {n: "" for n in doc["exchanges"]}
        if any(_SCOPED_ARG_RE.fullmatch(str(a)) for r in rows.values() if isinstance(r, dict) for a in r):
            doc["allocations"] = rows
        else:
            doc.pop("allocations", None)
        return doc

    mpath = os.path.join(WORKSPACE, "manager", "amounts.ui.json")
    try:
        mirror = atomic_file.load_json(mpath)
    except FileNotFoundError:
        mirror = None
    if isinstance(mirror, dict):
        m = prune(mirror)
        _write_ui_amounts_mirror(m.get("amounts"), m.get("exchanges"), contracts=m.get("contracts"),
                                 allocations=m.get("allocations"), strict=True)
    cpath = os.path.join(WORKSPACE, "manager", "portfolio_config.json")
    try:
        cfg = atomic_file.load_json(cpath)
    except FileNotFoundError:
        return
    if isinstance(cfg, dict):
        with atomic_file.replacing(cpath) as f:
            json.dump(prune(cfg), f, indent=2)


@_order_errors_lock()
def _release_account_close_rows(acct):
    """Its 全部平倉 rows of unknown outcome (order_errors.json, `account` = it, an inflight marker) and its
    book_unplaced and settings_unread* rows end with it: only its own reconciler releases them, and it is gone.
    Such a row with no `account` is the original account's of that exchange."""
    path = os.path.join(WORKSPACE, "manager", "order_errors.json")
    try:
        rows = atomic_file.load_json(path)
    except FileNotFoundError:
        return 0
    except (OSError, ValueError) as e:
        _log(f"account {acct}: close rows not released ({type(e).__name__})")
        return 0
    hit = [r for r in rows if isinstance(r, dict) and not r.get("released")
           and (r.get("account") == acct and r.get("inflight_id")
                or r.get("kind") in ("book_unplaced", "settings_unread", "settings_unread_all") and (r.get("account") or r.get("exchange")) == acct)] if isinstance(rows, list) else []
    if hit:
        now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        for r in hit:
            r.update(released=True, released_at=now, account_removed=True)
        with atomic_file.replacing(path) as f:
            json.dump(rows, f, indent=2)
    return len(hit)


def _remove_account(acct, clear_book):
    """Delete one account (spec §3.6 M4): its pause on, its keys out of .env (its reconciler is stopped by
    the watchdog, which runs bound accounts only), off the list, its allocation cells gone, its unknown
    close rows released, its pause and state folder gone. The others trade on throughout; no machine
    HALT. The legacy account's book is emptied only with clear_book (as credentials_remove); an added
    account's id is never reused, so its book is never read again."""
    _known_account(acct, bound=False)
    acc = _accounts_lib()
    if acc is None or not hasattr(acc, "remove_account"):
        raise ValueError("UPDATE_WORKSPACE: this workspace lib cannot delete an exchange account — update blave agent first")
    # the desktop daemon runs one reconciler per account: stopped before its keys and folder go (spec
    # desktop-multi-account §4.2). Not the daemon's process (no host to ask): refused before anything is written
    if _local_mode() and _LOCAL_HOST is None:
        raise RuntimeError(f"{acct}: its reconciler could not be stopped (not the app's daemon) — nothing deleted")
    _trip_account_halt(acct, "account removed", "web", keep=True)
    if _local_mode() and not _LOCAL_HOST.stop_reconciler(account=acct):
        # one that would not stop keeps everything, paused
        raise RuntimeError(f"{acct}: its reconciler could not be stopped — nothing deleted; try again")
    rest = [a for a, r in _account_rows().items() if r.get("bound") and a != acct]
    if not any(_SCOPED_ARG_RE.fullmatch(a) for a in rest):
        # back to one account: its reconciler runs for no account and reads state/HALT only — its own
        # pause becomes the machine's first, or it would start trading by itself
        for a in rest:
            _promote_account_halt(a)
    path = os.path.join(WORKSPACE, ".env")
    with _env_lock():
        try:
            with open(path) as f:
                lines = f.read().splitlines()
        except OSError as e:
            raise RuntimeError(f".env unreadable ({type(e).__name__}) — try again")
        drop = {n.casefold() for n in _account_env_names(acct, lines)}
        kept = [l for l in lines if l.split("=", 1)[0].strip().casefold() not in drop]
        if len(kept) != len(lines):
            with atomic_file.replacing(path, perm=0o600, prepare=_env_acl) as f:
                f.write("\n".join(kept) + "\n")
            _sweep_env_temps()
    _write_ui_cred_manifest(kept)
    left = []
    if venue_traits.venue_of(acct) == HL:   # its key leaves the store (spec hyperliquid §3.7), as in an unbind
        try:
            if not hyperliquid_connect.drop_account(acct):
                left.append("hyperliquid_key")
        except Exception as e:
            left.append("hyperliquid_key")
            _log(f"account {acct}: hyperliquid key not dropped ({type(e).__name__})")
    if _fixed_names(venue_traits.venue_of(acct)):   # its vault, certificate, worker records
        names = sorted(drop)
        for what, fn in (("capital_vault", lambda: capital_connect.drop_vault(names)),
                         ("capital_worker", lambda: capital_connect.stop_worker(names)),
                         ("president_vault", lambda: president_connect.drop_vault(names)),
                         ("capital_local", lambda: capital_local.drop_local(names)),
                         ("sinopac_local", lambda: sinopac_local.drop_local(names)),
                         ("sinopac_files", lambda: sinopac_service.drop(names, workspace=WORKSPACE)),
                         ("fubon_local", lambda: fubon_local.drop_local(names)),
                         ("fubon_files", lambda: fubon_service.drop(names, workspace=WORKSPACE))):
            try:
                fn()
            except Exception as e:
                left.append(what)
                _log(f"account {acct}: broker files not dropped ({what}: {type(e).__name__})")
    _drop_account_allocations(acct)   # cells first: a failure here leaves it listed, to be deleted again
    _in_workspace(acc.remove_account, acct)
    _release_account_close_rows(acct)
    if not _SCOPED_ARG_RE.fullmatch(acct):
        if clear_book and _reset_unbound_books({acct}):
            _drop_account_state({acct}, whole=False)
    try:
        apath = os.path.join(WORKSPACE, "manager", "account.json")
        doc = atomic_file.load_json(apath)
        if isinstance(doc, dict) and isinstance(doc.get("venues"), dict) and doc["venues"].pop(acct, None) is not None:
            with atomic_file.replacing(apath) as f:
                json.dump(doc, f)
    except (OSError, ValueError):
        pass
    _clear_account_halt(acct, "web")
    # its folders (the legacy account's state/accounts/<id>/ holds only its pause and close result)
    shutil.rmtree(os.path.join(WORKSPACE_STATE, "accounts", acct), ignore_errors=True)
    if _SCOPED_ARG_RE.fullmatch(acct):
        shutil.rmtree(os.path.join(WORKSPACE, "manager", "accounts", acct), ignore_errors=True)
    _guard_audit("account_removed", account=acct)
    # the keys are gone either way; what could not be cleaned is said, so it is not taken for done
    return f"credentials_remove account={acct}" + (f"; broker files left: {','.join(left)}" if left else "")


def _promote_account_halt(acct):
    info = _account_halt_info(acct)
    if info is None:
        return
    machine = os.path.join(WORKSPACE_STATE, "HALT")
    if not os.path.exists(machine):
        _write_atomic(machine, json.dumps(info or {"reason": f"{acct}: paused (unreadable pause carried over)",
                                                   "source": "reconciler"}))
    _clear_account_halt(acct, "account_promoted")


_ACCOUNT_CONFIRM_PY = (
    "import json, sys\n"
    "from lib.portfolio import book_account_confirm\n"
    "from lib.venue_wiring import read_env\n"
    "req = json.loads(sys.stdin.readline())\n"
    "try:\n"
    "    out = [book_account_confirm(req['venue'], req['same'], env=read_env('.env'))]\n"
    "except ValueError as e:\n"
    "    out = {'refused': str(e)[:300]}\n"
    "except Exception as e:\n"
    "    out = type(e).__name__\n"
    f"print({_ACCOUNT_ID_MARK!r} + json.dumps(out))\n"
)


def _account_book_confirm(acct, same):
    """book_account_confirm {venue: <added account id>, same}: answered in that account's own process view
    (BLAVE_ACCOUNT: its keys, its book), its own hold cleared — as the original account's, below."""
    if not isinstance(same, bool):
        raise ValueError("same must be true or false")
    _known_account(acct)
    if not _ws_lib_resets_by_account():
        raise ValueError("this workspace lib keeps no per-account book — update the workspace")
    out = _account_child(_ACCOUNT_CONFIRM_PY, {"venue": venue_traits.venue_of(acct), "same": same}, account=acct)
    if isinstance(out, dict) and out.get("refused"):
        raise ValueError(out["refused"])
    if not (isinstance(out, list) and out and isinstance(out[0], str)):
        raise RuntimeError(f"book_account_confirm for {acct} failed ({str(out)[:80]})")
    outcome = out[0]
    if outcome == "reset":
        _leave_snapshot(acct)
    if outcome in ("kept", "reset"):
        path = os.path.join(WORKSPACE, hang_watch.p("state/venue_account.json", acct))
        try:
            state = atomic_file.load_json(path)
            hold = state.get("book_hold") if isinstance(state, dict) else None
            if isinstance(hold, dict) and hold.get("venue") in (acct, venue_traits.venue_of(acct)):
                state.pop("book_hold")
                _write_atomic(path, json.dumps(state))
        except (OSError, ValueError):
            pass
    _kick_reconciler(acct)
    _log(f"book account on {acct}: {'same' if same else 'different'} → {outcome}")
    return {"venue": acct, "same": same, "outcome": outcome}


def _cmd_account_unbind(acct, args):
    """credentials_remove {account} (解除,部位留著): refused while another account's close-then-unbind runs."""
    m = _read_unbind_marker()
    if m and not m.get("held") and not m.get("unbinding"):
        if m.get("account") == acct:
            raise RuntimeError("close_then_unbind is closing this account's positions — unbind once it finishes")
        raise RuntimeError(f"UNBIND_BUSY: {m.get('account') or 'another unbind'} is being removed — one at a time")
    out = _remove_account(acct, args.get("clear_book") is True)
    if m and m.get("account") == acct:
        _drop_unbind_marker()
    return out


def _account_stop_stands(marker):
    """Nothing traded the account since its flatten: the pause its close tripped is still the one on."""
    info = _account_halt_info(marker.get("account"))
    return bool(info) and info.get("ts") == marker.get("halt_ts")


def _small_doc(path):
    try:
        r = atomic_file.load_json(path)
    except (OSError, ValueError):
        return None
    return r if isinstance(r, dict) else None


_CLOSE_STATE_PY = (
    "import json, sys\n"
    "from lib.close_state import state\n"
    "from lib.venue_wiring import read_env\n"
    "env = read_env('.env')\n"
    "out = {v: state(v, env) for v in json.loads(sys.stdin.readline())['venues']}\n"
)


def _nothing_closes(venues, args, account=None):
    """The ack a close_then_unbind gives instead of a close that has nothing to do or cannot be done, read from the
    exchange now (lib/close_state), or None = close as usual. Anything unknown is None: an older lib, a child that
    failed, no answer in time — a position that could be closed is never left behind by a guess."""
    if not all(os.path.isfile(os.path.join(WORKSPACE, "lib", f)) for f in ("close_state.py", "secret_imports.py")):
        return None
    try:
        got = _account_child(_CLOSE_STATE_PY + _CHILD_SAYS, {"venues": sorted(venues)}, account=account,
                             timeout=_CHILD_READ_TIMEOUT_S)
        said = [got[v] for v in venues]
    except Exception as e:
        _log(f"close_then_unbind: close state not read ({type(e).__name__}) — closing as usual")
        return None
    if not said or any(s not in ("nothing", "blocked") for s in said):
        return None
    if args.get("close_state") is not True:   # a page from before these two acks
        return "unsupported"
    return "key_rejected" if "blocked" in said else "nothing_to_close"


def _cmd_account_close_then_unbind(acct, args):
    """close_then_unbind {account}: its pause, its flatten; once flat (unbind_after_close_tick reads its
    own result file) the account is removed (_remove_account). Acks as close_then_unbind's."""
    rid = args.get("request_id")
    if rid is not None and (not isinstance(rid, str) or not _UNBIND_RID_RE.match(rid)):
        raise ValueError("request_id must be 1-64 of [A-Za-z0-9_-]")
    _known_account(acct)
    p = "close_then_unbind="
    if not (_flatten_supports_unbind() and _flatten_takes_account()):
        return p + "unsupported"
    cur = _read_unbind_marker()
    if cur and not cur.get("held"):
        if cur.get("account") != acct:
            raise RuntimeError(f"UNBIND_BUSY: {cur.get('account') or 'another unbind'} is being removed — one at a time")
        return p + "already_running"
    if cur and rid and cur.get("request_id") == rid and cur.get("account") == acct:
        return p + "held"
    last = _small_doc(_account_last_flatten_path(acct))
    if cur and cur.get("account") == acct and last and last.get("request_id") == cur.get("request_id") and last.get("unconfirmed"):
        return p + "unconfirmed"
    if venue_traits.venue_of(acct) == HL and not hyperliquid_connect.can_close(acct):
        return p + "unsupported"
    if venue_traits.only_read(venue_traits.venue_of(acct)):
        return p + "capital_manual"
    if _account_flatten_busy(acct):
        return p + "flatten_busy"
    none = _nothing_closes([acct], args, account=acct)
    if none:
        return p + none
    rid = rid or uuid.uuid4().hex[:16]
    _UNBIND_TICK["probed"] = 0.0
    _write_unbind_marker({"env": [], "account": acct, "venues": [acct], "closing": [acct], "manual": [],
                          "at": round(time.time(), 3), "request_id": rid, "held": False,
                          **({"clear_book": True} if args.get("clear_book") is True else {})})
    try:
        result = _close_account(acct, "close_then_unbind", ("--request-id", rid))
    except BaseException:
        _drop_unbind_marker()
        raise
    if not result.endswith("started"):
        _drop_unbind_marker()
        return p + ("flatten_busy" if result.endswith("already_running") else result.split("=", 1)[1])
    m = _read_unbind_marker()
    if m and m.get("request_id") == rid:
        m["halt_ts"] = (_account_halt_info(acct) or {}).get("ts")
        _write_unbind_marker(m)
    return result


def _cmd_close_then_unbind(args):
    """Close the positions of the venues being unbound, then unbind them — or stop with the
    keys kept. args: {"env": [names] (= credentials_remove), "request_id"?: str,
    "clear_book"?: true (= credentials_remove: the unbind at the end empties the book),
    "close_state"?: true (the page knows nothing_to_close and key_rejected; without it both are unsupported)}.

    Ack (opaque `close_then_unbind=<state>`, additive like close_all):
      started          — HALT tripped (as close_all), flatten launched for these venues only;
                         the unbind follows on its own once flat (unbind_after_close_tick)
      already_running  — this machine's close-then-unbind is still working: nothing launched
      held             — the same request_id again after it was held: nothing launched
      unconfirmed      — the last attempt left a close of unknown outcome: no new flatten
                         (群益's auto open/close would open the reverse of one that did fill)
      market_closed    — a TW futures venue holds positions out of session and the workspace
                         flatten predates _refuse_tw_futures (it would defer): nothing done
      capital_manual   — every venue in scope is one this machine can't trade (_manual_venues: 群益 under this
                         identity, a broker open for reading alone): nothing
                         done. Mixed with closable venues, 群益 is kept instead (marker `manual`)
                         and unbinds with the rest once they are flat
      flatten_busy     — another close-all holds the flatten lock: nothing done
      not_bound        — none of these venues is bound (already unbound): nothing done
      unsupported      — the workspace's flatten.py predates this, or a Hyperliquid account whose
                         saved key signs nothing (a main wallet's, a plain one): nothing done
      nothing_to_close — Blave holds nothing there and has no order out: nothing done, no pause;
                         the page unbinds directly (credentials_remove)
      key_rejected     — the exchange takes no order from this key (refused, or an account setting
                         the lib does not support) and the book may hold positions: nothing done, no
                         pause; the page offers only the direct unbind
    plus close_all's own states through the same path (restart_stopped: prefix included)."""
    if "account" in args:
        if not _multi_account():
            raise ValueError("NOT_MULTI_ACCOUNT: this machine has one exchange account — unbind it as before")
        return _cmd_account_close_then_unbind(_account_arg(args.get("account")), args)
    if _multi_account():
        raise ValueError(UPDATE_APP_REFUSAL)
    names, _drop, ids = _unbind_targets(args, "close_then_unbind")
    rid = args.get("request_id")
    if rid is not None and (not isinstance(rid, str) or not _UNBIND_RID_RE.match(rid)):
        raise ValueError("request_id must be 1-64 of [A-Za-z0-9_-]")
    if not ids:
        raise ValueError("close_then_unbind needs a venue's env names")
    p = "close_then_unbind="
    if not _flatten_supports_unbind():
        return p + "unsupported"
    cur = _read_unbind_marker()
    if cur and not cur.get("held"):
        return p + "already_running"
    if cur and rid and cur.get("request_id") == rid:
        return p + "held"
    last = _read_last_flatten()
    if cur and last and last.get("request_id") == cur.get("request_id") and last.get("unconfirmed"):
        return p + "unconfirmed"
    # unreadable raises (the ack says so): an empty read would answer not_bound
    with open(os.path.join(WORKSPACE, ".env")) as f:
        bound = {i.lower() for i in _venue_cred_ids(f.read().splitlines())}
    scope = ids & bound
    if not scope:
        return p + "not_bound"
    if any(venue_traits.venue_of(i) == HL and not hyperliquid_connect.can_close(i) for i in scope):
        return p + "unsupported"
    # 群益 under this identity is kept, as if the user chose keep-and-unbind for it (Wei 2026-11-05,
    # unbind-consistency §5 step 1): the others close, and once they are flat every venue in
    # `scope` unbinds together. Only 群益 alone has nothing to close → keep-and-unbind only.
    manual = _manual_venues(scope)
    closing = scope - manual
    if not closing:
        return p + "capital_manual"
    # a 0.1.53 flatten would defer the TXF close to the open: refused here instead. A newer one
    # sends it and a refusal holds the unbind (Wei 11-15)
    if not _flatten_refuses_txf() and _txf_closed_for(closing):
        return p + "market_closed"
    if _flatten_already_running():
        return p + "flatten_busy"
    none = None if manual else _nothing_closes(closing, args)
    if none:
        return p + none
    rid = rid or uuid.uuid4().hex[:16]
    _UNBIND_TICK["probed"] = 0.0
    _write_unbind_marker({"env": names, "venues": sorted(scope), "closing": sorted(closing),
                          "manual": sorted(manual), "at": round(time.time(), 3),
                          "request_id": rid, "held": False,
                          **({"clear_book": True} if args.get("clear_book") is True else {})})
    press = {}
    try:
        result = _close_all("close_then_unbind", ("--venues", ",".join(sorted(closing)), "--request-id", rid),
                            out=press)
    except BaseException:
        _drop_unbind_marker()
        raise
    if result.endswith("started"):
        m = _read_unbind_marker()
        if m and m.get("request_id") == rid:
            m["halt_ts"] = _halt_ts()   # the stop this request stands on; None = restart-stopped, no HALT
            if press.get("halted_here"):
                m["halt_own"] = press["close_id"]   # no HALT before the press: this one is ours to lift
            _write_unbind_marker(m)
    if not result.endswith("started"):
        # nothing of ours is running: no request left to wait on. already_running here is
        # another close-all's flatten (ours was refused above), which closes every venue
        # and never unbinds
        _drop_unbind_marker()
        if result.endswith("already_running"):
            return p + "flatten_busy"
    return result


def _halt_ts():
    try:
        h = atomic_file.load_json(os.path.join(WORKSPACE_STATE, "HALT"))
    except (OSError, ValueError):
        return None
    return h.get("ts") if isinstance(h, dict) else None


def _stop_still_stands(marker):
    """Nothing has traded since the flatten closed: the same HALT this request tripped is still
    there (a resume removes it; a resume then a new halt replaces its ts), or — a request made
    while restart-stopped — the restart record still is. Anything else and the reconciler may
    have re-opened what was closed (flatten kicks it when done), so the keys stay."""
    ts = marker.get("halt_ts")
    if ts is not None:
        return _halt_ts() == ts
    return os.path.exists(RESTART_STOP_PATH) or ("halt_ts" not in marker and _halt_ts() is not None)


def _unbind_hold(marker, why):
    marker.update({"held": True, "why": why, "held_at": round(time.time(), 3)})
    try:
        _write_unbind_marker(marker)
    except OSError as e:
        _log(f"close_then_unbind: held mark not written ({type(e).__name__})")
    paused = "its HALT lifted, trading goes on" if marker.get("halt_lifted") else "trading stays paused"
    _log(f"close_then_unbind {marker.get('request_id')}: held ({why}) — keys kept, {paused}")
    _push(_ON_APPLIED, "close_then_unbind held")
    return f"held:{why}"


# Exactly the fields _close_all's own HALT carries. Anything more (annotate_halt's unexplained, a
# mismatch) was added by something that wants the machine stopped.
_OWN_HALT_KEYS = frozenset({"ts", "reason", "source", "closing", "close_id", "already_halted"})


def _is_own_halt(h, marker):
    return (isinstance(h, dict) and set(h) <= _OWN_HALT_KEYS
            and h.get("reason") == "close all positions" and h.get("source") == "web"
            and h.get("already_halted") is False and h.get("ts") == marker.get("halt_ts")
            and h.get("close_id") == marker.get("halt_own"))


def _refused_closed_only(last):
    """Every key left open is one the venue refused because its market is shut, and none is of
    unknown outcome."""
    un = last.get("unclosed") or []
    return (bool(un) and not last.get("unconfirmed")
            and all(isinstance(u, dict) and u.get("why") == "market_closed" and u.get("key") != "*"
                    for u in un))


def _take_halt_off(is_own):
    """Remove the machine's HALT when `is_own` (its content) says it is the caller's own. The file is
    moved aside before it is judged a second time, so a HALT written between the two reads is never
    the one removed."""
    path = os.path.join(WORKSPACE_STATE, "HALT")
    aside = f"{path}.lift.{os.getpid()}"
    try:
        if not is_own(atomic_file.load_json(path)):
            return False
        atomic_file.replace_retry(path, aside)
    except (OSError, ValueError):
        return False
    try:
        raw = atomic_file.read_bytes(aside)
        moved = json.loads(raw)
    except (OSError, ValueError):
        raw, moved = None, None
    if not is_own(moved):
        _restore_halt(path, aside, raw)
        return False
    try:
        os.remove(aside)
    except OSError:
        pass
    return True


def _lift_own_halt(marker, last):
    """Wei 11-16: a close-and-unbind the market refused must not leave the machine paused when it
    was not paused before the press — keys kept, strategies trade on as before. Only the HALT this
    press wrote goes (halt_own: _close_all tripped it, nothing was on before), unchanged since —
    another press, a 暫停, a reconciler trip or an annotation rewrites it and it stays. Anything
    else left open keeps the pause, as before."""
    own = marker.get("halt_own")
    if not isinstance(own, str) or not own or last.get("close_id") != own or not _refused_closed_only(last):
        return False
    if not _take_halt_off(lambda h: _is_own_halt(h, marker)):
        return False
    try:
        _in_workspace(_halt_lift_audit, own)
    except Exception as e:
        _log(f"close_then_unbind: HALT lift audit failed ({type(e).__name__})")
    _log(f"close_then_unbind {marker.get('request_id')}: market refused the close — its own HALT {own} lifted")
    return True


# = what lib/portfolio._record_order_error stores (token in front); the pages and api pick the
# sentence by halt_lifted (api level_for: P2)
_REFUSED_LIFTED = "[order_reject:market_closed] close-all: 休市中沒有平倉，部位還在、沒有解除連接，開盤後要再平一次"


@_order_errors_lock()
def _word_refusals_lifted(close_id):
    """flatten wrote this press's market-closed refusals with the paused P1 sentence (tagged
    close_id); the HALT is now really lifted, so they get the lifted sentence and halt_lifted.
    Best effort: a row left as it was over-states the pause, never the other way round."""
    path = os.path.join(WORKSPACE, "manager", "order_errors.json")
    try:
        rows = atomic_file.load_json(path)
        hit = False
        for r in rows if isinstance(rows, list) else ():
            if isinstance(r, dict) and r.get("close_id") == close_id and r.get("halt_lifted") is not True:
                r.update(error=_REFUSED_LIFTED, halt_lifted=True)
                hit = True
        if not hit:
            _log(f"close_then_unbind: no refusal row of {close_id} to reword")
            return
        with atomic_file.replacing(path) as f:
            json.dump(rows, f, indent=2)
    except (OSError, ValueError) as e:
        _log(f"close_then_unbind: refusal rows not reworded ({type(e).__name__}) — they say paused")


def _restore_halt(path, aside, raw):
    """Put back a HALT that changed between the check and the move; a newer one already on wins.
    The moved copy goes only once a HALT is on again — it may be the only one left."""
    try:
        os.link(aside, path)
    except FileExistsError:
        pass
    except OSError:
        try:
            if not os.path.exists(path):
                _write_atomic(path, raw.decode("utf-8", "replace") if raw else json.dumps(
                    {"reason": "HALT restored after a failed lift", "source": "close_then_unbind"}))
        except OSError as e:
            _log(f"close_then_unbind: HALT not restored ({type(e).__name__}) — left at {aside}")
    if os.path.exists(path):
        try:
            os.remove(aside)
        except OSError:
            pass


def _halt_lift_audit(close_id):
    from lib import guard
    guard.release_memory_halt()   # trip_halt in this process set it; the file it wrote is gone now
    guard.audit("halt_cleared", source="close_then_unbind", close_id=close_id, why="market_closed")


def _unbind_result(marker, last):
    """The finished or running result this unbind waits for, or None. A plain close-all pressed before the tick read
    it wrote its own record over it, with that verdict along as `prior` (flatten.py _carry_prior): then both have to
    say flat — the later run closed the same book again and does no re-read of the account itself."""
    rid = marker.get("request_id")
    if not last or last.get("request_id") == rid:
        return last or None
    prior = last.get("prior")
    if last.get("request_id") is not None or not isinstance(prior, dict) or prior.get("request_id") != rid:
        return None
    return {**last, "request_id": rid, "ok": last.get("ok") is True and prior.get("ok") is True,
            "unconfirmed": [*(last.get("unconfirmed") or []), *(prior.get("unconfirmed") or [])]}


def unbind_after_close_tick():
    """Advance a waiting close_then_unbind. Called from the command thread (cloud run(), desktop
    daemon loop), where the dispatch it shares cwd swaps with runs too. Cheap when nothing
    waits; never blocks: the re-read flat check is flatten.py's own (it can wait out a TW
    snapshot that lags its closes), this only reads the result and probes the lock once at the
    moment of decision — probing it often would make a flatten starting that instant exit
    already_running having closed nothing (flatten_running)."""
    now = time.time()
    if now < _UNBIND_TICK["next"]:
        return None
    _UNBIND_TICK["next"] = now + _UNBIND_TICK_EVERY_S
    if not os.path.exists(UNBIND_AFTER_CLOSE_PATH):
        return None
    marker = _read_unbind_marker()
    if not marker or marker.get("held"):
        return None
    acct = marker.get("account")   # one account's (_cmd_account_close_then_unbind): its own result and lock
    if acct:
        busy = lambda: _account_flatten_busy(acct)  # noqa: E731
        reread = lambda: _unbind_result(marker, _small_doc(_account_last_flatten_path(acct)))  # noqa: E731
    else:
        busy = _flatten_already_running
        reread = lambda: _unbind_result(marker, _read_last_flatten())  # noqa: E731
    last = reread()
    if not last or last.get("request_id") != marker.get("request_id"):
        if now - float(marker.get("at") or 0) < _UNBIND_START_GRACE_S or flatten_running():
            return None
        return _unbind_hold(marker, "not_started")
    if last.get("done_at") is None:
        if flatten_running() or now - _UNBIND_TICK["probed"] < _UNBIND_PROBE_EVERY_S:
            return None
        _UNBIND_TICK["probed"] = now
        if busy():
            return None
        last = reread() or {}
        if last.get("request_id") != marker.get("request_id") or last.get("done_at") is None:
            return _unbind_hold(marker, "interrupted")
    if busy():
        return None   # the result is written while the lock is still held; it goes a moment later
    if last.get("unconfirmed"):
        return _unbind_hold(marker, "unconfirmed")
    if last.get("unclosed"):
        if not acct and _lift_own_halt(marker, last):
            marker["halt_lifted"] = True
            _word_refusals_lifted(marker["halt_own"])
        return _unbind_hold(marker, "unclosed")
    if last.get("ok") is not True:
        return _unbind_hold(marker, "error")
    if not (_account_stop_stands(marker) if acct else _stop_still_stands(marker)):
        return _unbind_hold(marker, "resumed")
    try:
        marker["unbinding"] = True   # this unbind is the one the request waits for
        _write_unbind_marker(marker)
        if acct:
            result = _in_workspace(_remove_account, acct, marker.get("clear_book") is True)
            _drop_unbind_marker()
            _push(_ON_APPLIED, "close_then_unbind done")
            return result
        result = _in_workspace(_cmd_credentials_remove, {"env": marker["env"],
                                                          "clear_book": marker.get("clear_book") is True})
    except Exception as e:
        _log(f"close_then_unbind: credentials_remove failed: {type(e).__name__}: {e}")
        try:
            with open(os.path.join(WORKSPACE, ".env")) as f:
                still = {i.lower() for i in _venue_cred_ids(f.read().splitlines())}
        except OSError:
            still = None
        if still is not None and not still & set(marker.get("venues") or ()):
            # the keys went before the failure (a later step, e.g. the reconciler stop): it is
            # unbound, and a held mark would tell the page the keys are still there
            _drop_unbind_marker()
            _push(_ON_APPLIED, "close_then_unbind done")
            return f"unbound_with_error:{type(e).__name__}"
        return _unbind_hold(marker, "unbind_failed")
    _drop_unbind_marker()
    _log(f"close_then_unbind {marker.get('request_id')}: flat — {result}")
    _push(_ON_APPLIED, "close_then_unbind done")
    return result


# ── 策略管理(工作頁 投資組合 › 策略管理)──────────────────────────────────────
# Three deterministic wrappers around manager/manager.py (optimise) and
# manager/management_backtest.py (walk-forward vs random). Results never come
# back through the ack: the scripts write manager/proposal.json /
# mgmt_job.json / <output>/stats.json and portfolio_reporter's "manager"
# block ships them with the next report, same read path as everything else.

_MANAGE_MAX_MEMBERS = 64
_MANAGE_MAX_PARAMS = 32
_MANAGE_OPTIMIZE_TIMEOUT_S = 120
_MANAGE_PROGRESS_PUSH_S = 10  # watcher's report cadence while a backtest runs
_MANAGE_ERR_TAIL = 300
_MANAGE_BACKTEST_SCRIPT = "management_backtest.py"
_MANAGE_ALLOCATOR_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# Strategy dir names are whatever the agent created; only the characters that
# could escape strategies/ or break the comma-joined --members flag are refused.
_MANAGE_MEMBER_BAD_RE = re.compile(r"[/\\,\s\x00-\x1f]")

# From run(): on_applied = the full post-command push (portfolio + strategy
# list); on_progress = portfolio only, what the backtest watcher pushes every
# 10s — the full one rescans every stats.json and repaints the left rail, and
# a 10-minute run would do that 60 times.
_ON_APPLIED = None
_ON_PROGRESS = None
# The live backtest Popen (None when the run was started by an earlier bridge
# process — then identity is the pid's command line, see _mgmt_pid_alive) and
# the lock serialising job.json writes between the watcher and manage_cancel.
_MGMT_PROC = {"proc": None}
_MGMT_LOCK = threading.Lock()
_OPT_LOCK = threading.Lock()  # one manager.py at a time


class Deferred:
    """A handler's way of saying "validated and started; the real answer comes
    later": run() acks a Deferred from a daemon thread when `fn` returns (or
    raises), instead of on the poll loop — so a long synchronous job can't sit
    in front of halt/close_all. `cleanup` runs exactly once, after `fn` or
    when the worker thread could not even start (a lock held by `fn` would
    otherwise leak until restart)."""

    def __init__(self, fn, cleanup=None):
        self.fn = fn
        self._cleanup = cleanup

    def cleanup(self):
        fn, self._cleanup = self._cleanup, None
        if fn:
            fn()


def _require_manage_scripts():
    """Both manager scripts must already take --members before we spawn one.
    This runtime auto-updates from S3, manager/*.py only arrives when the user
    tells the agent to update blave-agent — so an old script meeting a new
    command is routine, and argparse's raw "unrecognized arguments" is what the
    user sees. portfolio_reporter.can_manage hides the controls, but the page's
    payload can be a report behind; this is the check that actually holds."""
    for script in ("manager.py", _MANAGE_BACKTEST_SCRIPT):
        try:
            with open(os.path.join(WORKSPACE, "manager", script), "rb") as f:
                ok = b"--members" in f.read()
        except OSError:
            ok = False
        if not ok:
            raise RuntimeError("workspace scripts are out of date — ask the "
                               "agent to update blave-agent")


def _manage_paths():
    m = os.path.join(WORKSPACE, "manager")
    return {
        "job": os.path.join(m, "mgmt_job.json"),
        "progress": os.path.join(m, "mgmt_progress.json"),
        "proposal": os.path.join(m, "proposal.json"),
        "log": os.path.join(WORKSPACE_STATE, "logs", "mgmt_backtest.log"),
    }


def _remove_retry(path, what):
    """os.remove that tolerates Windows' transient sharing violation (a
    reporter mid-read) the same way _finish_mgmt_job's write does. Absent is
    fine; still there after the retries is an error — the message names the
    file's role, not its path."""
    for attempt in range(5):
        try:
            os.remove(path)
            return
        except FileNotFoundError:
            return
        except OSError as e:
            _log(f"old {what} remove failed ({type(e).__name__}), attempt {attempt + 1}")
            time.sleep(0.3)
    raise RuntimeError(f"could not remove the old {what} — try again")


def _write_json_atomic(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with atomic_file.replacing(path) as f:
        json.dump(doc, f, indent=2)


def _write_text_atomic(path, text):
    """Same tmp+replace as above for a plain-text file, with the encoding pinned:
    這裡寫的是中文規則,而 Windows 機的 locale 預設(cp950)會在 f.write 就
    UnicodeEncodeError(同 agent_turn 讀 preferences.md 的理由,反方向)。
    newline 也釘死,免得 Windows 寫出 \\r\\n 讓「一條規則一行」多帶一個字元。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with atomic_file.replacing(path, encoding="utf-8", newline="\n") as f:
        f.write(text)


def _builtin_methods():
    """{method name: the params it declares} for THIS workspace's manager.py —
    {} on one that predates the named built-ins. Read ONCE per command and
    passed down (it costs an ast parse), never cached across commands: a
    workspace can update at any moment and a stale answer here picks the wrong
    method. Deferred import like strategy_reporter's above — a broken sibling
    module must not take the halt/close_all path down with it."""
    import portfolio_reporter

    return portfolio_reporter.builtin_method_params()


def _script_knows_builtins(script):
    """Whether manager/<script> can select a built-in BY NAME — per script,
    because a half-updated workspace has one that can and one that can't."""
    import portfolio_reporter

    return portfolio_reporter.script_knows_builtins(script)


def _resolve_allocator(allocator, script, builtins):
    """The wire's `allocator` → what goes on `script`'s command line and into
    every record of the run. Three cases:

    None — the web's 「內建」 from before it knew the method names. That label
    has always meant slope/std, so wherever the script can take a name, send
    slope EXPLICITLY: manager.py's own bare-command default is now
    config-aware (an already-applied portfolio keeps its method, a fresh one
    gets equal), which is right for an agent typing the command by hand and
    wrong as an encoding of a page that means slope. Only a script that can't
    take a name gets the flag omitted — there, no flag IS slope/std.

    A method name — no file check, it isn't a directory. Refused loudly where
    THIS script is too old for it: that script would read it as
    allocators/<name>/ and die on a missing file instead.

    Anything else — allocators/<name>/allocator.py, unchanged. Note there is
    no reserved-name refusal on a workspace with no built-ins: an older
    lib/allocator.py has no reserved guard, so allocators/equal/ there is a
    working user method (and an obvious name to have chosen before equal
    became built in) — taking it away over a name that means nothing on that
    machine would break a live selection for no gain.

    Per script, not per workspace: with manager.py updated and the
    walk-forward not (or the reverse), each command still gets the best
    encoding available to the script it actually runs.
    """
    if allocator is not None and (not isinstance(allocator, str)
                                  or not _MANAGE_ALLOCATOR_RE.match(allocator)):
        raise ValueError("bad allocator name")
    knows = _script_knows_builtins(script)
    if allocator is None:
        return "slope" if knows and "slope" in builtins else None
    if allocator in builtins:
        if not knows:
            raise RuntimeError("workspace scripts are out of date — ask the "
                               "agent to update blave-agent")
        return allocator
    if not os.path.isfile(os.path.join(WORKSPACE, "allocators", allocator, "allocator.py")):
        raise ValueError("allocator not found")
    return allocator


def _declared_params(allocator, builtins):
    """The knobs THIS method declares — the built-in table for a built-in, the
    file's own PARAMS for an allocator — or None when there is nothing to
    check against (the legacy omitted-flag wire, or a file this process can't
    parse). None means permissive: only a knob positively known to be
    undeclared is refused."""
    if allocator is None:
        return None
    if allocator in builtins:
        return builtins[allocator]
    import portfolio_reporter

    return portfolio_reporter.allocator_declared_params(allocator)


def _mgmt_output_rel(allocator, builtins):
    """Where the walk-forward writes its stats.json, relative to the workspace.
    Every built-in shares manager/ — only a user allocator keeps its outputs
    next to the file (management_backtest.py's --output default). Keyed on the
    workspace's own method list, not a fixed pair of names, so a script that
    adds a third built-in doesn't get its results looked for under allocators/."""
    if allocator is None or allocator in builtins:
        return "manager"
    return f"allocators/{allocator}"


def _validate_manage_args(args, script):
    """Shared shape check for the manage_* commands, for the `script` this one
    will run. Errors name the field, never echo the value. Returns (members,
    allocator, lookback, target_vol, extra_params, builtins) with
    lookback/target_vol split out of params — they are the two CLI flags
    (--lookback on both scripts, --target-vol on manager.py only) and either
    can come back None, meaning the page sent none and the script's own default
    stands; the rest goes to --params-json. `allocator` comes back RESOLVED
    (see _resolve_allocator): what the script is told, which is also what the
    job/proposal/stats records must carry, so attribution compares like with
    like. `builtins` is this workspace's method table, read once here so the
    caller doesn't parse manager.py again."""
    members = args.get("members")
    if not isinstance(members, list) or not members:
        raise ValueError("members must be a non-empty list")
    if len(members) > _MANAGE_MAX_MEMBERS:
        raise ValueError(f"too many members (max {_MANAGE_MAX_MEMBERS})")
    seen = set()
    for name in members:
        if (not isinstance(name, str) or not 1 <= len(name) <= 64
                or name.startswith(".") or ".." in name
                or _MANAGE_MEMBER_BAD_RE.search(name)):
            raise ValueError("bad member name")
        if name in seen:
            raise ValueError("duplicate member")
        seen.add(name)
        if not os.path.isfile(os.path.join(WORKSPACE, "strategies", name, "stats.json")):
            raise ValueError("member has no backtest stats")

    builtins = _builtin_methods()
    # The other half-update: management_backtest.py importing a method table
    # manager.py doesn't declare dies at IMPORT, before argparse ever runs, so
    # _require_manage_scripts' --members probe sees nothing wrong and the user
    # gets a raw traceback. Same verdict as that check, said in words. Ordered
    # so the byte-grep only happens on a workspace with no method table at all.
    if not builtins and _script_knows_builtins(_MANAGE_BACKTEST_SCRIPT):
        raise RuntimeError("workspace scripts are out of date — ask the "
                           "agent to update blave-agent")
    allocator = _resolve_allocator(args.get("allocator"), script, builtins)

    params = args.get("params")
    if not isinstance(params, dict):
        raise ValueError("params must be a dict")
    if len(params) > _MANAGE_MAX_PARAMS:
        raise ValueError(f"too many params (max {_MANAGE_MAX_PARAMS})")
    for k, v in params.items():
        if not isinstance(k, str) or not 1 <= len(k) <= 64:
            raise ValueError("bad param key")
        if isinstance(v, bool):
            continue
        if isinstance(v, str):
            if len(v) > 200:
                raise ValueError("param value too long")
        elif isinstance(v, float):
            if v != v or v in (float("inf"), float("-inf")):
                raise ValueError("param value must be finite")
        elif not isinstance(v, int):
            raise ValueError("param value must be int/float/bool/str")
    # lookback belongs to the METHOD that fits on it (built-in slope declares
    # it; equal declares nothing and has no window). It rides in `params` like
    # any declared knob but becomes the --lookback flag, never --params-json.
    # Absent = don't send the flag at all: --lookback defaults to a sentinel on
    # both scripts, so a method that declares one runs on its own value and a
    # method that declares none runs with no window (0, every day out of
    # sample) instead of a 365 nobody asked for.
    lookback = params.get("lookback")
    if lookback is not None and (isinstance(lookback, bool) or not isinstance(lookback, int)
                                 or not 10 <= lookback <= 5000):
        raise ValueError("lookback must be an integer 10–5000")
    target_vol = params.get("target_vol")
    if target_vol is not None and (isinstance(target_vol, bool)
                                   or not isinstance(target_vol, (int, float))
                                   or not 0.01 <= target_vol <= 5):
        raise ValueError("target_vol must be 0.01–5")
    extra = {k: v for k, v in params.items() if k not in ("lookback", "target_vol")}
    # --params-json overrides an allocator FILE's PARAMS, so a built-in gets
    # none of it. The scripts refuse it too, but a named built-in is truthy, so
    # "no allocator" no longer covers the case.
    if (allocator is None or allocator in builtins) and extra:
        raise ValueError("built-in method takes no extra params")
    # A window the method doesn't declare is DROPPED, not refused. A parameter
    # a method doesn't take is not a broken command — and refusing would take
    # 策略管理 away from most of the fleet the moment this runtime ships: the
    # deployed web sends lookback unconditionally, so `equal` (a new
    # portfolio's default method) and slope-on-a-not-yet-updated workspace
    # would both fail on both buttons. Dropping it also means the job never
    # pins a window the result won't carry, which is the whole thing a refusal
    # was there to prevent.
    # ...but only against a built-in table that KNOWS about windows. The first
    # generation of the table (2026-08-26-a/b/c) declared no params for slope
    # either, and on those scripts a dropped flag means the default 365 with
    # no knob left on the page to shorten it. A table where some built-in
    # declares lookback is the generation that means "{} = no window".
    # Custom allocators too: on an older workspace lib/allocator.py RESERVED the
    # name, so a file there could not declare it and "not declared" carries no
    # information — dropping would strand the page's 「改跑 N 天」 in a loop.
    declared = _declared_params(allocator, builtins)
    table_knows_windows = any("lookback" in (p or {}) for p in builtins.values())
    if (lookback is not None and table_knows_windows
            and declared is not None and "lookback" not in declared):
        _log(f"dropping lookback: {allocator or 'the built-in method'} declares "
             f"no window, so it runs with none")
        lookback = None
    return members, allocator, lookback, target_vol, extra, builtins


def _manage_argv(script, members, allocator, extra):
    # Same PATH-resolved interpreter rule as _tick_one — sys.executable would be
    # this runtime's own venv, not the workspace python the scripts import from.
    # `--flag=value` form throughout: a member/allocator name starting with `-`
    # would otherwise be read by argparse as the next option.
    interp = "python" if platform.system() == "Windows" else "python3"
    if _local_mode():
        interp = sys.executable
    argv = [interp, os.path.join("manager", script), "--members=" + ",".join(members)]
    if allocator is not None:
        argv.append("--allocator=" + allocator)
    # Only ever non-empty for a user allocator (_validate_manage_args refuses
    # extras on a built-in), so this no longer has to nest under the flag.
    if extra:
        argv.append("--params-json=" + json.dumps(extra))
    return argv


def _tail(text, n=_MANAGE_ERR_TAIL):
    return (text or "").strip()[-n:]


def _log_tail(path, n=_MANAGE_ERR_TAIL):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 4 * n))
            return _tail(f.read().decode("utf-8", errors="replace"), n)
    except OSError:
        return ""


def _pid_cmdline(pid):
    """Command line of `pid`, "" when it doesn't exist / can't be read."""
    return _pid_cmdline_or_none(pid) or ""


def _pid_cmdline_or_none(pid):
    """Command line of `pid`; "" = no such process; None = could not tell (the lookup itself
    failed or timed out — a loaded Windows box can take powershell past 5 s)."""
    if platform.system() == "Windows":
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"],
                capture_output=True, text=True, timeout=5, **_child_kw())  # runs on the poll loop
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        return r.stdout or ("" if r.returncode == 0 else None)
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return f.read().replace(b"\0", b" ").decode("utf-8", errors="replace")
    except FileNotFoundError:
        if os.path.isdir("/proc/self"):
            return ""   # /proc is there, the pid is not
    except OSError:
        pass
    try:  # no /proc (dev macOS)
        r = subprocess.run(["ps", "-o", "args=", "-p", str(int(pid))],
                           capture_output=True, text=True, timeout=10, **_child_kw())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    # ps exits 1 with nothing printed for a pid that is not there
    return r.stdout or ("" if r.returncode in (0, 1) else None)


def _mgmt_pid_alive(pid):
    """Alive AND still the backtest. A bare liveness probe is wrong here: after
    a reboot the pid in a stale job.json belongs to whatever got it next —
    the reconciler, say — and cancel would kill that while the page shows a
    progress bar forever. Our own Popen is trusted; anything else must carry
    the script name on its command line."""
    proc = _MGMT_PROC["proc"]
    if proc is not None and proc.pid == pid:
        return proc.poll() is None
    if not isinstance(pid, int) or pid <= 0:
        return False
    return _MANAGE_BACKTEST_SCRIPT in _pid_cmdline(pid)


def _read_mgmt_job():
    try:
        job = atomic_file.load_json(_manage_paths()["job"])
    except (OSError, ValueError):
        return None
    return job if isinstance(job, dict) else None


def _mgmt_output_dir(job):
    """<output> from job.json as an absolute path, None unless it is one of the
    two shapes the listener itself writes (a hand-edited file is not followed)."""
    output = job.get("output")
    if (not isinstance(output, str) or not output or os.path.isabs(output)
            or ".." in output.replace("\\", "/").split("/")):
        return None
    return os.path.join(WORKSPACE, output)


def _mgmt_result_fresh(job):
    """True when <output>/stats.json was written by THIS job: the script
    stamps computed_at, and anything at or after started_at is ours. Used
    instead of the exit code wherever there is no exit code (a run adopted
    after a bridge restart, the stale reap) and to refuse a 0-exit that wrote
    nothing."""
    out = _mgmt_output_dir(job)
    if not out:
        return False
    try:
        stats = atomic_file.load_json(os.path.join(out, "stats.json"))
        return _mgmt_result_matches(stats, job)
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def _mgmt_result_matches(stats, job):
    """The attribution rule, shared in spirit with portfolio_reporter's copy:
    same members (order-free), same allocator, same lookback, and a
    computed_at no earlier than the job's start. Raises on malformed input.

    The lookback compared is stats.json's TOP-LEVEL field: the window that
    actually ran, written by every method and every generation of the script.
    `params` carries the method's declared knobs — the same number where the
    method declares one, absent where it doesn't — so the top-level field is
    the only one that is always there to compare.

    Compared only when the JOB pinned one, which is a real loosening and not
    an oversight: a method that declares no window sends no --lookback, the
    script records 0 (every day out of sample), and that result must not be
    disowned for not being a number nobody chose. The cost is that a hand-run
    of such a method between this job's start and the next report can be shown
    under it — members, allocator and computed_at ≥ started_at are what still
    have to match. A job that DID pin a window is compared exactly: the script
    never moves a chosen one, it exits 3 instead."""
    job_lookback = (job.get("params") or {}).get("lookback")
    return (sorted(stats.get("members") or []) == sorted(job.get("members") or [])
            and stats.get("allocator") == job.get("allocator")
            and (job_lookback is None or stats.get("lookback") == job_lookback)
            and float(stats.get("computed_at")) >= float(job.get("started_at") or 0))


def _finish_mgmt_job(pid, status, error=None):
    """Terminal write for the job `pid` owns. Under the lock so watcher and
    cancel can't interleave; a job.json that no longer belongs to this pid
    (a newer run replaced it) or is already terminal is left alone — the
    watcher of a cancelled run must not flip it to error when SIGTERM makes
    the exit code non-zero. Retries the write: on Windows os.replace loses to
    a reporter mid-read with PermissionError, and a lost terminal write is a
    progress bar that never ends."""
    with _MGMT_LOCK:
        job = _read_mgmt_job()
        if not job or job.get("pid") != pid or job.get("status") != "running":
            return False
        job["status"] = status
        job["finished_at"] = int(time.time())
        job["error"] = error
        for attempt in range(5):
            try:
                _write_json_atomic(_manage_paths()["job"], job)
                return True
            except OSError as e:
                _log(f"mgmt job write failed ({type(e).__name__}), attempt {attempt + 1}")
                time.sleep(0.3)
        return False


def _settle_mgmt_job(pid, rc=None, log_path=None):
    """Decide done/error once the process is gone. rc=None when nobody
    waited on it (adopted / reaped run) — then the result file's freshness
    is the only evidence."""
    job = _read_mgmt_job()
    if not job or job.get("pid") != pid:
        return
    if rc in (0, None) and _mgmt_result_fresh(job):
        _finish_mgmt_job(pid, "done")
        return
    tail = _log_tail(log_path or _manage_paths()["log"])
    if rc not in (0, None):
        msg = tail or f"backtest exited {rc}"
    elif rc == 0:
        msg = "backtest exited 0 but wrote no result"
    else:
        msg = tail or "backtest process exited without a result"
    _finish_mgmt_job(pid, "error", msg)


def _reap_stale_mgmt_job():
    """A job.json left at `running` by a process that is gone (bridge/NSSM
    restart killed the tree, machine rebooted) would show a progress bar that
    never moves and block every new run. Called at listener start and before
    each backtest/cancel."""
    job = _read_mgmt_job()
    if job and job.get("status") == "running" and not _mgmt_pid_alive(job.get("pid")):
        _settle_mgmt_job(job.get("pid"))


def _push(fn, what):
    if not fn:
        return
    try:
        fn()
    except Exception as e:
        _log(f"{what} push failed: {type(e).__name__}")


def _cmd_manage_optimize(args):
    """Dry-run of manager/manager.py → manager/proposal.json. Validation is
    synchronous (a bad shape acks at once); the script itself runs off-loop
    via Deferred so 120s of optimiser can't delay halt/close_all. The old
    proposal is removed FIRST: on failure the page must not reload into a
    stale proposal wearing the new selection's parameters."""
    _require_manage_scripts()
    members, allocator, lookback, target_vol, extra, _b = _validate_manage_args(
        args, "manager.py")
    if not _OPT_LOCK.acquire(blocking=False):
        raise RuntimeError("optimize already running")
    try:
        paths = _manage_paths()
        _remove_retry(paths["proposal"], "proposal")
        argv = _manage_argv("manager.py", members, allocator, extra)
        if lookback is not None:
            argv.append(f"--lookback={lookback}")
        # Only what the page actually sent. The page has no --target-vol knob
        # any more, and manager.py already resolves a bare one from the
        # account's own target_vol_pct (default_target_vol) — re-deriving it
        # here would put a second copy of that rule on the api side, free to
        # drift from the one an agent's hand-run gets.
        if target_vol is not None:
            argv.append(f"--target-vol={float(target_vol)!r}")
        argv.append("--json=" + os.path.join("manager", "proposal.json"))
    except BaseException:
        _OPT_LOCK.release()
        raise

    def _run():
        try:
            r = subprocess.run(argv, cwd=WORKSPACE, env=_strategy_subprocess_env(),
                               capture_output=True, encoding="utf-8", errors="replace",
                               timeout=_MANAGE_OPTIMIZE_TIMEOUT_S, **_child_kw())
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"optimizer timed out after {_MANAGE_OPTIMIZE_TIMEOUT_S}s")
        if r.returncode != 0:
            raise RuntimeError(_tail(r.stderr) or _tail(r.stdout)
                               or f"optimizer exited {r.returncode}")
        if not os.path.isfile(paths["proposal"]):
            raise RuntimeError("optimizer exited 0 but wrote no proposal")
        return "proposal=ok"

    return Deferred(_run, cleanup=_OPT_LOCK.release)


def _cmd_manage_backtest(args):
    """Detached walk-forward run; progress + result ride the portfolio report."""
    _require_manage_scripts()
    # target_vol is validated (when sent at all) but unused here:
    # management_backtest.py has no --target-vol (only manager.py does), so
    # recording it would label the run with a number that had no effect on it.
    members, allocator, lookback, _target_vol, extra, builtins = _validate_manage_args(
        args, _MANAGE_BACKTEST_SCRIPT)
    _reap_stale_mgmt_job()
    job = _read_mgmt_job()
    if job and job.get("status") == "running" and _mgmt_pid_alive(job.get("pid")):
        raise RuntimeError("backtest already running")
    paths = _manage_paths()
    _remove_retry(paths["progress"], "progress file")
    argv = _manage_argv(_MANAGE_BACKTEST_SCRIPT, members, allocator, extra)
    if lookback is not None:
        argv.append(f"--lookback={lookback}")
    argv.append("--progress=" + os.path.join("manager", "mgmt_progress.json"))
    os.makedirs(os.path.dirname(paths["log"]), exist_ok=True)
    # Own session / process group so cancel can take the whole tree (killpg)
    # and — Linux, KillMode=process — a bridge restart doesn't kill the run
    # (run() re-adopts it by pid). Windows can't detach from the NSSM tree AND
    # keep a killable pid (see _cmd_close_all's powershell hop, which trades
    # the pid away); the tree kill on restart is what _reap_stale_mgmt_job
    # turns into an error.
    popen_kw = {"start_new_session": True} if platform.system() != "Windows" else {
        "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    # Unbuffered: with both streams in one file, a block-buffered stdout would
    # flush at exit AFTER the stderr error line, and the log tail the job's
    # `error` is cut from would end in report text instead of the reason.
    env = _strategy_subprocess_env() | {"PYTHONUNBUFFERED": "1"}
    with atomic_file.open_truncate(paths["log"]) as logf:
        proc = subprocess.Popen(argv, cwd=WORKSPACE, env=env,
                                stdout=logf, stderr=logf, **_child_kw(**popen_kw))
    doc = {
        "status": "running", "pid": proc.pid, "members": members,
        # only what was actually pinned — see _mgmt_result_matches on why an
        # unpinned window is not something the result can be judged against
        "allocator": allocator,
        "params": ({"lookback": lookback} if lookback is not None else {}) | extra,
        "output": _mgmt_output_rel(allocator, builtins),
        "started_at": int(time.time()), "finished_at": None, "error": None,
    }
    with _MGMT_LOCK:
        try:
            _write_json_atomic(paths["job"], doc)
        except OSError as e:
            # no job record = nothing can ever report or cancel this run
            proc.kill()
            raise RuntimeError(f"could not record backtest job ({type(e).__name__})")
        _MGMT_PROC["proc"] = proc
    threading.Thread(target=_watch_mgmt_backtest, args=(proc, paths["log"]),
                     daemon=True, name="mgmt-backtest-watch").start()
    return "backtest=started"


def _watch_mgmt_backtest(proc, log_path):
    try:
        while True:
            try:
                rc = proc.wait(timeout=_MANAGE_PROGRESS_PUSH_S)
                break
            except subprocess.TimeoutExpired:
                _push(_ON_PROGRESS, "progress")
        _settle_mgmt_job(proc.pid, rc, log_path)
    except Exception as e:
        _log(f"backtest watcher died: {type(e).__name__}: {e}")
    _push(_ON_APPLIED, "backtest result")


def _adopt_mgmt_backtest(pid):
    """Watcher for a run this process did not start (bridge restarted under
    it): no handle to wait on, so poll liveness — identity-checked, see
    _mgmt_pid_alive — and settle from the result file when it goes."""
    try:
        while _mgmt_pid_alive(pid):
            time.sleep(_MANAGE_PROGRESS_PUSH_S)
            _push(_ON_PROGRESS, "progress")
        _settle_mgmt_job(pid)
    except Exception as e:
        _log(f"adopted backtest watcher died: {type(e).__name__}: {e}")
    _push(_ON_APPLIED, "backtest result")


def _resume_mgmt_watch():
    """At listener start: a run that outlived the previous bridge gets a
    watcher again; a dead one gets settled. Without this the page sees
    `running` until something else touches job.json."""
    job = _read_mgmt_job()
    if not job or job.get("status") != "running":
        return
    pid = job.get("pid")
    if _mgmt_pid_alive(pid):
        _log(f"adopting running backtest pid {pid}")
        threading.Thread(target=_adopt_mgmt_backtest, args=(pid,),
                         daemon=True, name="mgmt-backtest-adopt").start()
    else:
        _settle_mgmt_job(pid)


def _cmd_manage_cancel(args):
    _reap_stale_mgmt_job()
    job = _read_mgmt_job()
    if not job or job.get("status") != "running":
        return "backtest=idle"
    pid = job.get("pid")
    # Status first, kill second: SIGTERM ends the process within the same
    # tick, and a watcher that wins the lock before `cancelled` is written
    # would record the run as an error with the progress text as the reason.
    if not _finish_mgmt_job(pid, "cancelled"):
        job = _read_mgmt_job()
        if not job or job.get("status") != "running":
            return "backtest=idle"  # it ended between the check and the lock
        raise RuntimeError("could not record the cancel — try again")
    if _mgmt_pid_alive(pid):
        try:
            if platform.system() == "Windows":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                               capture_output=True, timeout=30, check=True, **_child_kw())
            else:
                os.killpg(pid, signal.SIGTERM)
        except (OSError, subprocess.SubprocessError) as e:
            if not _mgmt_pid_alive(pid):
                return "backtest=cancelled"  # it ended on its own meanwhile
            # the run is still going — a `cancelled` record over a live
            # process would hide it from the page and from the next start
            _reopen_mgmt_job(pid)
            raise RuntimeError(f"could not stop backtest ({type(e).__name__})")
    return "backtest=cancelled"


def _reopen_mgmt_job(pid):
    with _MGMT_LOCK:
        job = _read_mgmt_job()
        if not job or job.get("pid") != pid:
            return
        job.update({"status": "running", "finished_at": None, "error": None})
        try:
            _write_json_atomic(_manage_paths()["job"], job)
        except OSError as e:
            _log(f"mgmt job reopen failed: {type(e).__name__}")


# ── 策略版本就地還原(.claude/docs/strategy-versions.md §5)──────────────────────
# `version_restore {name, n}`: the workspace's 還原 button, no agent turn. Two steps:
#   1. lib.strategy.restore(name, n) in a workspace subprocess — the one door both this and the
#      agent go through, so the live gate (amount > 0 refuses before any file is touched) has no
#      second entrance. The ack means exactly this step: code back, `current` on n.
#   2. a detached quiet backtest (BLAVE_MODE=backtest BLAVE_QUIET=1) refreshes stats.json on
#      today's data; its code equals v<n>, so it mints nothing. Its state rides the strategies
#      report as versions.rerun (versions/rerun.json): running → gone on success (the runner
#      deletes it), failed + a code otherwise.
# Old lib (no RESTORE_IN_PLACE) → UPDATE_REQUIRED: its restore() moves nothing and the re-run
# would mint a new version, the exact behaviour this command exists to replace.
_VERSION_RESTORE_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")  # = api agent_strategy_versions._NAME_RE
_VERSION_RESTORE_MAX_N = 1000000                                # = api agent_strategy_versions.MAX_VERSION_N
# Fleet-measured budgets are not in yet (29026): 15 min covers a 1-min two-year Type A with
# MCPT on a 2-vCPU box; a Type C universe on a cold 台股 cache may need more.
RESTORE_RERUN_TIMEOUT_S = 15 * 60
_RESTORE_TIMEOUT_S = 120          # the synchronous step 1 (interpreter start + pandas import)
_RESTORE_ADOPT_POLL_S = 5
# = strategy_reporter.RERUN_ERRS: the reasons the web can put into words. SUPERSEDED (the run
# exited 0 but wrote nothing: the strategy file changed under it) and BUSY (a backtest of the
# same strategy held the runner's lock for the whole quiet wait) came with 更新績效 (1.1.121)
_RERUN_ERRS = ("REFUSED", "DATA", "TIMEOUT", "EXIT", "SUPERSEDED", "BUSY")
_RERUN_DATA_MARKS = ("DataAccessError", "TwPublicUnavailable", "TwHistoryShort", "TwCalendarUnavailable",
                     "FeedNotPublished", "ERR007", "ERR005", "HTTPError", "ConnectionError", "ConnectTimeout", "ReadTimeout",
                     "the feed has no rows", "BatchIncomplete", "the weight vector was zero on every bar")
_RESTORE_MARK = "@@BLAVE_RESTORE@@ "   # plain ASCII: str.splitlines() also splits on \x1c-\x1e
_RESTORE_PY = (
    "import json, sys\n"
    "from lib.strategy import restore\n"
    "try:\n"
    "    out = {'ok': True, 'result': restore(sys.argv[1], int(sys.argv[2]))}\n"
    "except Exception as e:\n"
    "    out = {'ok': False, 'code': getattr(e, 'restore_code', None) or 'FAILED',\n"
    "           'error': f'{type(e).__name__}: {e}'[:300]}\n"
    f"print({_RESTORE_MARK!r} + json.dumps(out))\n"
)
VERSION_EVENTS_PATH = os.path.join(WORKSPACE_STATE, "version_events.jsonl")
VERSION_EVENTS_KEEP = 50
_RESTORE_LOCK = threading.RLock()   # one restore at a time; delete_strategy takes it too
_RERUN_PROCS = {}                   # name → the re-run Popen this process started


def _version_restore_args(args):
    if not isinstance(args, dict) or set(args) != {"name", "n"}:
        raise ValueError("BAD_ARGS: version_restore takes exactly name and n")
    name, n = args["name"], args["n"]
    if not isinstance(name, str) or not _VERSION_RESTORE_NAME_RE.fullmatch(name):
        raise ValueError("BAD_ARGS: bad strategy name")
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= _VERSION_RESTORE_MAX_N:
        raise ValueError("BAD_ARGS: bad version number")
    return name, n


def _versions_path(name, *parts):
    return os.path.join(WORKSPACE, "strategies", name, "versions", *parts)


def _read_rerun_doc(name):
    try:
        doc = atomic_file.load_json(_versions_path(name, "rerun.json"), encoding="utf-8")
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _rerun_pid_alive(name, pid):
    """Alive AND still this strategy's re-run (same identity rule as _mgmt_pid_alive: after a
    reboot the pid may belong to anything)."""
    proc = _RERUN_PROCS.get(name)
    if proc is not None and proc.pid == pid:
        return proc.poll() is None
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    doc = _read_rerun_doc(name) or {}
    script = doc.get("script")
    # only the two paths _start_rerun can have written: the file is in the agent's reach, and a
    # loose match here is what decides a kill
    if script not in (f"strategies/{name}/strategy.py", f"strategies/{name}.py"):
        return False
    return script in _pid_cmdline(pid).replace("\\", "/")


def _kill_tree(pid):
    try:
        if platform.system() == "Windows":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                           capture_output=True, timeout=30, **_child_kw())
        else:
            os.killpg(pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError) as e:
        _log(f"restore rerun kill failed: {type(e).__name__}")


def _kill_rerun(name):
    """Stop this strategy's re-run if one is running — before a second restore replaces the
    file under it, and before delete_strategy removes the folder it writes into."""
    doc = _read_rerun_doc(name)
    pid = doc.get("pid") if doc else None
    if doc and doc.get("status") == "running" and _rerun_pid_alive(name, pid):
        _kill_tree(pid)
    proc = _RERUN_PROCS.pop(name, None)
    if proc is not None and proc.poll() is None:
        _kill_tree(proc.pid)


def _rerun_log_tail(name):
    return _log_tail(_versions_path(name, "rerun.log"))


def _classify_rerun(tail):
    if "is already running" in tail:   # runner._hold_backtest_lock after QUIET_LOCK_WAIT_S
        return "BUSY"
    if "Backtest refused" in tail:
        return "REFUSED"
    if any(m in tail for m in _RERUN_DATA_MARKS):
        return "DATA"
    return "EXIT"


def _version_code_hash(name, n):
    """The hash v<n>'s re-run is pinned to (BLAVE_EXPECT_CODE_HASH), or None (strategy_reporter.version_code_hash)."""
    import strategy_reporter
    return strategy_reporter.version_code_hash(name, n)


def _file_is_version(doc, name, n):
    """Does the strategy file still hold v<n>'s code? (what the re-run was asked to run)"""
    import strategy_reporter
    script = doc.get("script") if isinstance(doc.get("script"), str) else ""
    want = _version_code_hash(name, n)
    try:
        with open(os.path.join(WORKSPACE, script), "rb") as f:
            have = f.read()
    except OSError:
        return False
    return bool(script) and strategy_reporter.hash_matches(have, want)


def _settle_rerun(name, pid, rc=None, err=None):
    """Terminal state for the re-run `pid` owns; a rerun.json a newer restore has since
    replaced is left alone. The runner deletes rerun.json itself after a successful write,
    so finding it still ours means one of:
      - the file no longer holds v<n> (an edit, or the agent, overtook the re-run and the
        runner discarded it as superseded) → the restore is moot: rerun.json removed, the
        page shows the strategy as it now is;
      - otherwise → failed, with the reason read off the log tail (or TIMEOUT)."""
    with _RESTORE_LOCK:
        doc = _read_rerun_doc(name)
        if not doc or doc.get("pid") != pid or doc.get("status") != "running":
            return None
        n = doc.get("n")
        if not _file_is_version(doc, name, n):
            _remove_retry(_versions_path(name, "rerun.json"), "re-run record")
            return "moot"
        if err is None:
            err = "EXIT" if rc == 0 else _classify_rerun(_rerun_log_tail(name))
        doc.update(status="failed", err=err)
        doc.pop("pid", None)
        _write_json_atomic(_versions_path(name, "rerun.json"), doc)
        return err


def _watch_rerun(name, proc):
    err = None
    rc = None
    try:
        try:
            rc = proc.wait(timeout=RESTORE_RERUN_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            err = "TIMEOUT"
            _kill_tree(proc.pid)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        _settle_rerun(name, proc.pid, rc, err)
    except Exception as e:
        _log(f"restore rerun watcher died: {type(e).__name__}: {e}")
    if _RERUN_PROCS.get(name) is proc:
        _RERUN_PROCS.pop(name, None)
    # the one push that reliably reports the end: an amount-0 strategy still in the order
    # settings is tracked by stats.json's EXISTENCE only (strategy_reporter._stats_marker)
    _push(_ON_APPLIED, "restore rerun")


def _adopt_rerun(name, pid):
    try:
        while _rerun_pid_alive(name, pid):
            time.sleep(_RESTORE_ADOPT_POLL_S)
        _settle_rerun(name, pid)
    except Exception as e:
        _log(f"adopted restore rerun watcher died: {type(e).__name__}: {e}")
    _push(_ON_APPLIED, "restore rerun")


def _resume_restore_watch():
    """At listener start: a re-run that outlived the previous process gets a watcher again; a
    dead one is settled — otherwise the page shows 重跑中 forever."""
    sdir = os.path.join(WORKSPACE, "strategies")
    try:
        names = sorted(os.listdir(sdir))
    except OSError:
        return
    for name in names:
        if not _VERSION_RESTORE_NAME_RE.fullmatch(name):
            continue
        doc = _read_rerun_doc(name)
        if not doc or doc.get("status") != "running" or _rerun_queued(doc):
            continue   # a queued one has no run yet: _start_queued_reruns starts it
        pid = doc.get("pid")
        if _rerun_pid_alive(name, pid):
            _log(f"adopting restore rerun of {name} (pid {pid})")
            threading.Thread(target=_adopt_rerun, args=(name, pid), daemon=True,
                             name="restore-rerun-adopt").start()
        else:
            try:
                _settle_rerun(name, pid)
            except Exception as e:
                _log(f"restore rerun settle failed: {type(e).__name__}: {e}")


def _run_restore(name, n):
    """Step 1 in a workspace subprocess (cwd = workspace root, which restore() insists on)."""
    try:
        r = subprocess.run([_workspace_python(), "-c", _RESTORE_PY, name, str(n)],
                           cwd=WORKSPACE, env=_strategy_subprocess_env("backtest"),
                           capture_output=True, encoding="utf-8", errors="replace",
                           timeout=_RESTORE_TIMEOUT_S, **_child_kw())
    except subprocess.TimeoutExpired:
        raise ValueError(f"FAILED: restore did not finish within {_RESTORE_TIMEOUT_S}s")
    line = next((x for x in reversed((r.stdout or "").splitlines()) if x.startswith(_RESTORE_MARK)), None)
    try:
        out = json.loads(line[len(_RESTORE_MARK):]) if line else None
    except ValueError:
        out = None
    if not isinstance(out, dict):
        raise ValueError(f"FAILED: restore exited {r.returncode} — {_tail(r.stderr, 200)}")
    if not out.get("ok"):
        code = out.get("code") if isinstance(out.get("code"), str) and out.get("code").isupper() else "FAILED"
        raise ValueError(f"{code}: {out.get('error') or 'restore refused'}")
    res = out.get("result") if isinstance(out.get("result"), dict) else {}
    path = res.get("path")
    strategies = os.path.realpath(os.path.join(WORKSPACE, "strategies"))
    if (not isinstance(path, str) or not path.endswith(".py")
            or not os.path.realpath(path).startswith(strategies + os.sep)):
        raise ValueError("FAILED: restore returned no strategy file")
    return res


def _start_rerun(name, n, path, expect_hash=None):
    script = os.path.relpath(os.path.realpath(path), os.path.realpath(WORKSPACE)).replace("\\", "/")
    os.makedirs(_versions_path(name), exist_ok=True)
    popen_kw = {"start_new_session": True} if platform.system() != "Windows" else {
        "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    # on the desktop BLAVE_AGENT_LOCAL=1 comes from _local_child_env (every daemon child: the same key-free
    # data path as the agent's own backtest). Not BLAVE_SCHEDULED_RUN — this is not a scheduled run
    # (lib.data treats those differently on market holidays).
    extra = {"BLAVE_QUIET": "1", "PYTHONUNBUFFERED": "1", "PYTHONPATH": WORKSPACE}
    env = _strategy_subprocess_env("backtest", **extra)
    if expect_hash:  # an edit landing while the child is still importing is caught too (runner._superseded)
        env["BLAVE_EXPECT_CODE_HASH"] = expect_hash
    with atomic_file.open_truncate(_versions_path(name, "rerun.log")) as logf:
        proc = subprocess.Popen([_workspace_python(), script], cwd=WORKSPACE, env=env,
                                stdout=logf, stderr=logf, **_child_kw(**popen_kw))
    try:
        _write_json_atomic(_versions_path(name, "rerun.json"),
                           {"n": n, "at": int(time.time()), "status": "running",
                            "pid": proc.pid, "script": script})
    except OSError as e:
        _kill_tree(proc.pid)   # no record = nothing could ever report or stop this run
        raise ValueError(f"FAILED: could not record the re-run ({type(e).__name__})")
    _RERUN_PROCS[name] = proc
    threading.Thread(target=_watch_rerun, args=(name, proc), daemon=True,
                     name="restore-rerun-watch").start()


# A pinned auto-iterate session the user stopped (or whose close failed) puts round 0 back without a rerun: the turn
# must end quickly (audit 0.1.59 M1). agent_turn.queue_pin_rerun then writes rerun.json as {n, at, status: "running",
# queued: PIN_RERUN_QUEUED} with no pid, so the page shows 重跑中 at once (canon strategy-versions §5); this process
# owns the run. The file is in the agent's reach: n, the index's current and the file's hash are checked again here,
# the script path is this side's own, and only a rerun is started — never a restore.
PIN_RERUN_QUEUED = "iterate_pin"   # = agent_turn.PIN_RERUN_QUEUED
RERUN_QUEUE_POLL_S = 5


def _rerun_queued(doc):
    return doc.get("queued") == PIN_RERUN_QUEUED and "pid" not in doc


def _rerun_running():
    return any(p.poll() is None for p in list(_RERUN_PROCS.values()))


def _start_queued_reruns():
    """One queued rerun.json → its rerun (pinned to v<n>'s hash) per scan, and none while a rerun this process started
    is still going (the queue is in the agent's reach: fifty queued records must not become fifty backtests next to the
    live ticks). A record whose file is no longer v<n> (the next turn already edited it), or whose strategy.py
    resolves outside strategies/, is dropped. Returns the names started."""
    try:
        names = sorted(os.listdir(os.path.join(WORKSPACE, "strategies")))
    except OSError:
        return []
    started, dropped = [], []
    for name in names:
        if started or _rerun_running():
            break
        if not _VERSION_RESTORE_NAME_RE.fullmatch(name):
            continue
        doc = _read_rerun_doc(name)
        if not doc or doc.get("status") != "running" or not _rerun_queued(doc):
            continue
        with _RESTORE_LOCK:
            doc = _read_rerun_doc(name)
            if not doc or doc.get("status") != "running" or not _rerun_queued(doc):
                continue   # a restore from the page took it over meanwhile
            n = doc.get("n")
            script = f"strategies/{name}/strategy.py"
            try:
                cur = atomic_file.load_json(_versions_path(name, "index.json"), encoding="utf-8").get("current")
            except (OSError, ValueError, AttributeError):
                cur = None
            h = _version_code_hash(name, n) if isinstance(n, int) and not isinstance(n, bool) else None
            root = os.path.realpath(os.path.join(WORKSPACE, "strategies"))
            inside = os.path.realpath(os.path.join(WORKSPACE, script)).startswith(root + os.sep)
            if not h or cur != n or not inside or not _file_is_version({"script": script}, name, n):
                _remove_retry(_versions_path(name, "rerun.json"), "queued re-run record")
                _log(f"queued rerun of {name} v{n} dropped: the file is no longer that version or not in strategies/")
                dropped.append(name)
                continue
            try:
                _start_rerun(name, n, os.path.join(WORKSPACE, script), h)
            except ValueError as e:   # its record could not be written: not retried every poll
                _log(f"queued rerun of {name} v{n} not started: {e}")
                _remove_retry(_versions_path(name, "rerun.json"), "queued re-run record")
                continue
            started.append(name)
    if started or dropped:   # a dropped record also changes the page (重跑中 → the strategy as it now is)
        _push(_ON_APPLIED, "pin rerun")
    return started


def _queued_rerun_loop():
    while True:
        try:
            _start_queued_reruns()
        except Exception as e:
            _log(f"queued rerun scan failed: {type(e).__name__}: {e}")
        time.sleep(RERUN_QUEUE_POLL_S)


def _record_version_event(name, n, prev, backed_up, kind=None):
    """state/version_events.jsonl — what agent_turn tells the agent next turn (the restore
    never passed through the conversation, and an agent rewriting strategy.py from memory
    would silently undo it). Newest VERSION_EVENTS_KEEP lines kept. `kind` "auto_backtest" = v<n>
    was minted by the automatic re-backtest (absent = a restore, the older lines' shape)."""
    doc = {"at": time.time(), "name": name, "n": n,
           "prev": prev if isinstance(prev, int) and not isinstance(prev, bool) else None,
           "backed_up": bool(backed_up)}
    if kind:
        doc["kind"] = kind
    line = json.dumps(doc)
    try:
        try:
            with open(VERSION_EVENTS_PATH, encoding="utf-8") as f:
                lines = [x for x in f.read().splitlines() if x.strip()]
        except FileNotFoundError:
            lines = []
        _write_text_atomic(VERSION_EVENTS_PATH, "\n".join((lines + [line])[-VERSION_EVENTS_KEEP:]) + "\n")
    except OSError as e:
        _log(f"version event write failed: {type(e).__name__}")


def _cmd_version_restore(args):
    """{"name": STRATEGY_NAME, "n": version} → restore in place, then a quiet re-run. Ack
    result {n, inplace, backed_up, rerun: "started"}; refusals raise "ValueError: <CODE>: …"
    with CODE in UPDATE_REQUIRED / LIVE / NO_VERSION / NO_SOURCE / CONFIG_UNREADABLE /
    BAD_ARGS / FAILED. Idempotent: the same {name, n} again (the page's 再跑一次) backs nothing
    up, moves nothing, and only re-runs."""
    name, n = _version_restore_args(args)
    import strategy_reporter  # same runtime dir; the capability check has one definition
    if not strategy_reporter.lib_restore_in_place():
        raise ValueError("UPDATE_REQUIRED: this machine's blave-agent lib cannot restore a "
                         "version in place — update blave-agent first")

    def _run():
        with _RESTORE_LOCK:
            try:
                prev = atomic_file.load_json(_versions_path(name, "index.json"),
                                             encoding="utf-8").get("current")
            except (OSError, ValueError, AttributeError):
                prev = None
            res = _run_restore(name, n)
            if res.get("stuck"):
                _log(f"restore {name} v{n}: could not move aside {res['stuck']}")
            # after the restore, not before: a refused restore must leave a running re-run
            # alone. One overtaken by this restore would discard itself anyway (the runner's
            # superseded check) — killing it just stops it burning the machine.
            _kill_rerun(name)
            _record_version_event(name, n, prev, res.get("backed_up"))
            # not in place (the known non-UTF-8 edge) → the file is not v<n>'s bytes and the re-run
            # mints a new version as before; pinning v<n>'s hash would discard it every time
            _start_rerun(name, n, res["path"],
                         _version_code_hash(name, n) if res.get("inplace") is True else None)
        _push(_ON_APPLIED, "version restore")
        return {"n": n, "inplace": res.get("inplace") is True, "backed_up": res.get("backed_up") is True,
                "rerun": "started"}

    return Deferred(_run)


# ── 策略改名(spec strategy-rename-2026-11-05 §5)───────────────────────────────
# `rename_strategy {name, display_name}`: the sidebar's 改名 on the web and the desktop (both
# views), no agent turn. lib.strategy.rename in a workspace subprocess is the one implementation:
# the name rules, the DISPLAY_NAME rewrite, re-spelling pre-rule version hashes under the versions
# lock. Old lib (no STRATEGY_RENAME) → UPDATE_REQUIRED: its hash counts the name, so a rename
# would flag a live strategy as edited and mint a copy on the next backtest. The report carries
# `renamable` only when this would be accepted, so the page normally never sends it then.
# TURN_RUNNING / JOB_RUNNING are the race the page's own lock leaves: an agent rewriting the file
# from memory would undo the rename; a restore's re-run is pinned to the file it started on.
_RENAME_DISPLAY_MAX = 400   # transport bound only; lib.strategy.name_problem is the rule (60)
_RENAME_TIMEOUT_S = 60
_RENAME_PY = (
    "import json, sys\n"
    "from lib.strategy import rename\n"
    "try:\n"
    "    out = {'ok': True, 'result': rename(sys.argv[1], json.loads(sys.argv[2]))}\n"
    "except Exception as e:\n"
    "    out = {'ok': False, 'code': getattr(e, 'restore_code', None) or 'FAILED',\n"
    "           'error': f'{type(e).__name__}: {e}'[:300]}\n"
    f"print({_RESTORE_MARK!r} + json.dumps(out))\n"
)


def _chat_turn_running():
    """Any live turn slot but a scheduled report's (those never edit a strategy file, and run
    for minutes — refusing every rename meanwhile would read as broken)."""
    try:
        names = os.listdir(turn_slots.SLOTS_DIR)
    except OSError:
        return False
    for n in names:
        p = os.path.join(turn_slots.SLOTS_DIR, n)
        if not n.startswith("slot-") or turn_slots._is_stale(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                surface = json.load(f).get("surface")
        except (OSError, ValueError, AttributeError):
            surface = None   # half-written or unreadable: count it
        if surface != "report":
            return True
    return False


def _cmd_rename_strategy(args):
    """{"name": STRATEGY_NAME, "display_name": str} → result {display_name, changed}; refusals
    raise "ValueError: <CODE>: …" with CODE in UPDATE_REQUIRED / TURN_RUNNING / JOB_RUNNING /
    BAD_NAME / DUPLICATE / NOT_FOUND / NOT_LITERAL / BAD_ARGS / FAILED."""
    if not isinstance(args, dict) or set(args) != {"name", "display_name"}:
        raise ValueError("BAD_ARGS: rename_strategy takes exactly name and display_name")
    name, value = args["name"], args["display_name"]
    if not isinstance(name, str) or not _VERSION_RESTORE_NAME_RE.fullmatch(name):
        raise ValueError("BAD_ARGS: bad strategy name")
    if not isinstance(value, str) or len(value) > _RENAME_DISPLAY_MAX:
        raise ValueError("BAD_NAME: display_name must be a short string")
    import strategy_reporter
    if not strategy_reporter.lib_renames():
        raise ValueError("UPDATE_REQUIRED: this machine's blave-agent lib cannot rename a strategy "
                         "— update blave-agent first")
    if _chat_turn_running():
        raise ValueError("TURN_RUNNING: a reply is still being written on this machine")

    def _run():   # a workspace interpreter importing lib: seconds, not in front of halt
        with _RESTORE_LOCK:   # not under a restore of the same file, and its re-run seen started
            doc = _read_rerun_doc(name)
            if doc and doc.get("status") == "running" and _rerun_pid_alive(name, doc.get("pid")):
                raise ValueError("JOB_RUNNING: this strategy's backtest is re-running")
            try:
                r = subprocess.run([_workspace_python(), "-c", _RENAME_PY, name, json.dumps(value)],
                                   cwd=WORKSPACE, env=_strategy_subprocess_env("backtest"),
                                   capture_output=True, encoding="utf-8", errors="replace",
                                   timeout=_RENAME_TIMEOUT_S, **_child_kw())
            except subprocess.TimeoutExpired:
                raise ValueError(f"FAILED: rename did not finish within {_RENAME_TIMEOUT_S}s")
        line = next((x for x in reversed((r.stdout or "").splitlines()) if x.startswith(_RESTORE_MARK)), None)
        try:
            out = json.loads(line[len(_RESTORE_MARK):]) if line else None
        except ValueError:
            out = None
        if not isinstance(out, dict):
            raise ValueError(f"FAILED: rename exited {r.returncode} — {_tail(r.stderr, 200)}")
        if not out.get("ok"):
            code = out.get("code") if isinstance(out.get("code"), str) and out.get("code").isupper() else "FAILED"
            raise ValueError(f"{code}: {out.get('error') or 'rename refused'}")
        res = out.get("result") if isinstance(out.get("result"), dict) else {}
        if res.get("changed"):
            _push(_ON_APPLIED, "rename")
        shown = res.get("display_name")
        return {"display_name": shown if isinstance(shown, str) else value.strip(),
                "changed": res.get("changed") is True}

    return Deferred(_run)


# ── 策略搬家(電腦版「送上雲端／拉回這台電腦」)──────────────────────────────────────
# `strategy_import {name, to?, files, env?}` / `strategy_export {name}`: the desktop's two handoff
# buttons, no agent turn (references/cloud-handoff.md is the same procedure for an agent asked in the
# chat). The rules live in runtime/strategy_transfer.py; this part owns the locks, the background run
# and the hand-over.
#   import: a NEW folder strategies/<dest>/ (never overwrite: §4a), the *.py written .handoff → verify
#   → rename, STRATEGY_NAME / DISPLAY_NAME renumbered when <dest> ≠ <name>, the data-source keys merged
#   into .env's managed block (cloud only), then one background run: Type A/C a quiet backtest (it is
#   <dest>'s v1, canon strategy-versions §2), Type B a 120 s trial unless the code can place an order.
#   The ack = the files are in place; the run's state rides the strategies report as `transfer`
#   (strategies/<dest>/transfer.json): running → gone after a backtest that wrote stats.json, failed +
#   a code, or the trial's result. Nothing is scheduled and no amount is set (§6C).
#   export: the *.py of strategies/<name>/ handed to the api's staging slot for this command id
#   (api agent_command /export); the desktop fetches them and imports locally with the same handler.
TRANSFER_FILE = "transfer.json"      # = strategy_reporter.TRANSFER_FILE
TRANSFER_RUN_TIMEOUT_S = RESTORE_RERUN_TIMEOUT_S
TRANSFER_TRIAL_TIMEOUT_S = 120
TRANSFER_TAIL = 300
TRANSFER_VERDICT = ".transfer_verdict.json"   # strategies/<dest>/versions/: the runner's BLAVE_LOOKAHEAD_VERDICT
TRANSFER_REFUSED = ("LOOKAHEAD", "END_PINNED", "SETTLEMENT_MASK")   # = strategy_reporter.TRANSFER_REFUSED
_TRANSFER_LOCK = threading.Lock()    # one import at a time: two could pick the same free <dest>
_TRANSFER_PROCS = {}                 # dest → the run Popen this process started


def _transfer_path(name, *parts):
    return os.path.join(WORKSPACE, "strategies", name, *parts)


def _read_transfer_doc(name):
    try:
        doc = atomic_file.load_json(_transfer_path(name, TRANSFER_FILE), encoding="utf-8")
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _transfer_pid_alive(name, pid):
    proc = _TRANSFER_PROCS.get(name)
    if proc is not None and proc.pid == pid:
        return proc.poll() is None
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    return f"strategies/{name}/strategy.py" in _pid_cmdline(pid).replace("\\", "/")


def _kill_transfer(name):
    """Stop <name>'s transfer run (delete_strategy: it would recreate the folder it writes into).
    The record goes first, under the lock _settle_transfer takes: the killed run's watcher then finds
    nothing to settle instead of writing transfer.json back into a folder being removed."""
    with _TRANSFER_LOCK:
        doc = _read_transfer_doc(name)
        try:
            os.remove(_transfer_path(name, TRANSFER_FILE))
        except FileNotFoundError:
            pass
    pid = doc.get("pid") if doc else None
    if doc and doc.get("status") == "running" and _transfer_pid_alive(name, pid):
        _kill_tree(pid)
    proc = _TRANSFER_PROCS.pop(name, None)
    if proc is not None and proc.poll() is None:
        _kill_tree(proc.pid)


def _stats_written_since(name, at):
    try:
        return os.stat(_transfer_path(name, "stats.json")).st_mtime >= at - 1
    except OSError:
        return False


def _settle_transfer(name, pid, rc=None, timed_out=False):
    """Terminal state of the run `pid` owns (a record a newer import replaced is left alone).
    Backtest: stats.json written since it started → the record goes, stats.json is the result;
    otherwise failed with the restore re-run's codes. Trial: exit code and output tail; still running
    at 120 s = it started fine (`stopped_after_s`)."""
    with _TRANSFER_LOCK:
        doc = _read_transfer_doc(name)
        if not doc or doc.get("pid") != pid or doc.get("status") != "running":
            return None
        tail = _log_tail(_transfer_path(name, "transfer.log"), TRANSFER_TAIL)
        doc.pop("pid", None)
        if doc.get("kind") == "backtest":
            if not timed_out and _stats_written_since(name, doc.get("at") or 0):
                _remove_retry(_transfer_path(name, TRANSFER_FILE), "transfer record")
                return "done"
            doc.update(status="failed", err="TIMEOUT" if timed_out else
                       ("SUPERSEDED" if rc == 0 else _classify_rerun(tail)))
            if doc["err"] == "REFUSED":
                try:
                    v = atomic_file.load_json(_transfer_path(name, "versions", TRANSFER_VERDICT), encoding="utf-8")
                except (OSError, ValueError):
                    v = None
                code = _auto_bt_classify(1, "", v, None)[0] if isinstance(v, dict) else None
                if code in TRANSFER_REFUSED:
                    doc["refused"] = code
        elif timed_out:
            doc.update(status="done", exit=None, stopped_after_s=TRANSFER_TRIAL_TIMEOUT_S, tail=tail)
        else:
            doc.update(status="done" if rc == 0 else "failed", exit=rc if isinstance(rc, int) else None,
                       tail=tail)
            if rc != 0:
                doc["err"] = "EXIT"
        _write_json_atomic(_transfer_path(name, TRANSFER_FILE), doc)
        return doc["status"]


def _watch_transfer(name, proc, timeout):
    rc, timed_out = None, False
    try:
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc.pid)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        _settle_transfer(name, proc.pid, rc, timed_out)
    except Exception as e:
        _log(f"transfer run watcher died: {type(e).__name__}: {e}")
    if _TRANSFER_PROCS.get(name) is proc:
        _TRANSFER_PROCS.pop(name, None)
    _push(_ON_APPLIED, "transfer run")


def _adopt_transfer(name, pid, deadline):
    try:
        while _transfer_pid_alive(name, pid) and time.time() < deadline:
            time.sleep(_RESTORE_ADOPT_POLL_S)
        timed_out = _transfer_pid_alive(name, pid)
        if timed_out:
            _kill_tree(pid)
        _settle_transfer(name, pid, None, timed_out)
    except Exception as e:
        _log(f"adopted transfer watcher died: {type(e).__name__}: {e}")
    _push(_ON_APPLIED, "transfer run")


def _resume_transfer_watch():
    """At listener start: a transfer run that outlived the previous process gets a watcher again; a
    dead one is settled — otherwise the page shows it running forever."""
    sdir = os.path.join(WORKSPACE, "strategies")
    try:
        names = sorted(os.listdir(sdir))
    except OSError:
        return
    for name in names:
        if not strategy_transfer.NAME_RE.fullmatch(name):
            continue
        doc = _read_transfer_doc(name)
        if not doc or doc.get("status") != "running":
            continue
        pid = doc.get("pid")
        limit = TRANSFER_TRIAL_TIMEOUT_S if doc.get("kind") == "trial" else TRANSFER_RUN_TIMEOUT_S
        if _transfer_pid_alive(name, pid):
            threading.Thread(target=_adopt_transfer, args=(name, pid, (doc.get("at") or 0) + limit),
                             daemon=True, name="transfer-adopt").start()
        else:
            try:
                _settle_transfer(name, pid)
            except Exception as e:
                _log(f"transfer settle failed: {type(e).__name__}: {e}")


def _start_transfer_run(dest, kind, origin, expect_hash):
    """The one run of an import, detached: `backtest` (quiet, BLAVE_MODE=backtest — v1 of <dest>) or
    `trial` (Type B, at most 120 s)."""
    script = f"strategies/{dest}/strategy.py"
    popen_kw = {"start_new_session": True} if platform.system() != "Windows" else {
        "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    extra = {"PYTHONUNBUFFERED": "1", "PYTHONPATH": WORKSPACE}
    # Both kinds run BLAVE_MODE=backtest, the trial too. Without BLAVE_MODE lib/runner infers live
    # from the 下單設定 of whatever STRATEGY_NAME the code ends up with, and a live run writes that
    # strategy's state.json, which the reconciler trades. In backtest mode runner never writes
    # state.json and the reconciler never sees a tick, whichever name the code points at.
    env = _strategy_subprocess_env("backtest", BLAVE_QUIET="1", **extra)
    if kind == "backtest":
        env["BLAVE_EXPECT_CODE_HASH"] = expect_hash
        # which check refused it (_settle_transfer → `refused`): the page names it instead of guessing
        env["BLAVE_LOOKAHEAD_VERDICT"] = f"strategies/{dest}/versions/{TRANSFER_VERDICT}"
        try:
            os.remove(_transfer_path(dest, "versions", TRANSFER_VERDICT))
        except OSError:
            pass
    at = int(time.time())
    with atomic_file.open_truncate(_transfer_path(dest, "transfer.log")) as logf:
        proc = subprocess.Popen([_workspace_python(), script], cwd=WORKSPACE, env=env,
                                stdout=logf, stderr=logf, **_child_kw(**popen_kw))
    try:
        _write_json_atomic(_transfer_path(dest, TRANSFER_FILE),
                           {"kind": kind, "status": "running", "at": at, "pid": proc.pid, "from": origin})
    except OSError as e:
        _kill_tree(proc.pid)
        raise ValueError(f"FAILED: could not record the run ({type(e).__name__})")
    _TRANSFER_PROCS[dest] = proc
    threading.Thread(target=_watch_transfer, daemon=True, name="transfer-run",
                     args=(dest, proc, TRANSFER_RUN_TIMEOUT_S if kind == "backtest" else TRANSFER_TRIAL_TIMEOUT_S)
                     ).start()


def _transfer_write(dest, files):
    """strategies/<dest>/ created here (exclusive: an existing folder is never written into), each
    file as <f>.handoff → read back and hash-checked → renamed into place. Any failure removes exactly
    what this call wrote and the folder it created, then raises."""
    folder = _transfer_path(dest)
    os.mkdir(folder)
    written = []
    try:
        for f, raw, _ in files:
            tmp, final = os.path.join(folder, f + ".handoff"), os.path.join(folder, f)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
            written.append(tmp)
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
            with open(tmp, "rb") as fh:
                if hashlib.sha256(fh.read()).hexdigest() != hashlib.sha256(raw).hexdigest():
                    raise OSError(f"{f} did not read back as written")
            os.replace(tmp, final)
            written[-1] = final
    except Exception:
        for p in reversed(written):
            try:
                os.remove(p)
            except OSError:
                pass
        try:
            os.rmdir(folder)
        except OSError:
            pass
        raise


def _transfer_env(env):
    """§5 on this machine's .env, under the same lock as every other .env writer → written names."""
    path = os.path.join(WORKSPACE, ".env")
    with _env_lock():
        try:
            with open(path, encoding="utf-8") as f:
                old = f.read()
        except FileNotFoundError:
            old = ""
        except OSError as e:
            raise RuntimeError(f".env unreadable ({type(e).__name__})")
        text, written = strategy_transfer.merge_env_text(old, env)
        with atomic_file.replacing(path, perm=0o600, prepare=_env_acl) as f:
            f.write(text)
        _sweep_env_temps()
    return written


def _cmd_strategy_import(args):
    """→ Deferred; ack result {dest, type, renamed, still_names, keys?, run, can_order?, order_lines?,
    syntax_errors?, missing_keys?}. Refusals before anything is written raise "<CODE>: …" with CODE in
    BAD_ARGS / BAD_FILES / TOO_LARGE / NOT_UTF8 / NOT_PORTABLE / NAME_MISMATCH / NO_STRATEGY_NAME /
    CHECK_FAILED / NO_FREE_NAME. `run`: "backtest" / "trial" started; "not_run" (Type B that can place
    an order, or does not compile); "keys_failed" (a key could not be written: nothing is run, the
    strategy cannot fetch its data without it — §5)."""
    name, start, files, env = strategy_transfer.import_args(args, _local_mode(), WORKSPACE)
    origin = "cloud" if _local_mode() else "desktop"

    def _run():
        missing = strategy_transfer.missing_modules([t for _, _, t in files], WORKSPACE, local=_local_mode())
        if missing:
            raise strategy_transfer.Refused("NOT_PORTABLE", ", ".join(missing))
        named = strategy_transfer.check_name(files, name) is not None
        with _TRANSFER_LOCK:
            taken = strategy_transfer.taken_check(WORKSPACE)
            dest, k = name, start
            while True:
                while taken(dest):
                    if k > start + 999:
                        raise strategy_transfer.Refused("NO_FREE_NAME", name)
                    dest, k = strategy_transfer.candidate(name, k), k + 1
                if dest == name:
                    out, still = files, []
                elif named:
                    out, still = strategy_transfer.rename(files, name, dest)
                else:
                    out, still = files, strategy_transfer.still_naming(files, name)
                try:
                    _transfer_write(dest, out)
                    break
                except FileExistsError:   # the folder appeared after the check (an agent turn): next name
                    if os.path.lexists(_transfer_path(dest)):
                        dest, k = strategy_transfer.candidate(name, k), k + 1
                        continue
                    raise
        text = next(t for f, _, t in out if f == "strategy.py")
        kind = strategy_transfer.strategy_type(text)
        result = {"dest": dest, "type": kind, "renamed": dest != name, "still_names": still}
        if env:
            try:
                result["keys"] = _transfer_env(env)
            except Exception as e:
                _log(f"strategy_import {dest}: keys not written: {type(e).__name__}")
                result.update(keys=[], run="keys_failed")
                _push(_ON_APPLIED, "strategy import")
                return result
        if kind == "B":
            bad, hits = strategy_transfer.order_scan(out)
            result.update(can_order=bool(hits), order_lines=hits, syntax_errors=bad)
            if bad or hits:
                result["run"] = "not_run"
                _push(_ON_APPLIED, "strategy import")
                return result
        raw = next(r for f, r, _ in out if f == "strategy.py")
        _start_transfer_run(dest, "trial" if kind == "B" else "backtest", origin,
                            hashlib.sha256(raw).hexdigest()[:16])
        result["run"] = "trial" if kind == "B" else "backtest"
        _push(_ON_APPLIED, "strategy import")
        return result

    return Deferred(_run)


def _cmd_strategy_export(args, cmd_id):
    """→ Deferred; reads strategies/<name>/*.py and hands them to the api's staging slot for `cmd_id`.
    Ack result {name, type, files: [{f, sha256}], left_behind}: the hashes the desktop checks what it
    fetches against. Refusals: BAD_ARGS / NO_SOURCE / BAD_FILES / TOO_LARGE / NOT_UTF8 / HANDOVER."""
    if not isinstance(args, dict) or set(args) != {"name"}:
        raise strategy_transfer.Refused("BAD_ARGS", "strategy_export takes exactly name")
    name = args["name"]
    if not isinstance(cmd_id, str) or not re.fullmatch(r"[0-9a-f]{32}", cmd_id):
        raise strategy_transfer.Refused("BAD_ARGS", "no command id to hand the files over under")

    def _run():
        files, left = strategy_transfer.collect_export(WORKSPACE, name)
        text = base64.b64decode(next(x["b64"] for x in files if x["f"] == "strategy.py")).decode("utf-8")
        body = json.dumps({"id": cmd_id, "name": name, "files": files, "left_behind": left}).encode()
        req = urllib.request.Request(API_BASE + "/export", data=body, headers={
            "Content-Type": "application/json", "x-api-key": f"proxy-{PROXY_TOKEN}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp.read()
        except urllib.error.HTTPError as e:
            raise strategy_transfer.Refused("HANDOVER", f"the api answered {e.code}")
        except (OSError, ValueError) as e:
            raise strategy_transfer.Refused("HANDOVER", type(e).__name__)
        return {"name": name, "type": strategy_transfer.strategy_type(text),
                "files": [{"f": x["f"], "sha256": x["sha256"]} for x in files], "left_behind": left}

    return Deferred(_run)


# ── 更新績效(performance refresh)────────────────────────────────────────────────
# `stats_refresh {names: [...]}`: the workspace's 更新績效 button (one name) and the manager
# table's chip (every stale member), no agent turn; every Type A/C strategy with a stats.json,
# deployed or not. Deployed (a key of the 下單設定 `amounts`, same membership as the scheduler):
# a live tick writes state.json only (blave-agent lib/runner.py: the performance block was most
# of every tick's CPU), so stats.json is refreshed here instead — the same strategy file run as
# a live tick plus BLAVE_STATS_REFRESH=1: same data path as the tick, MCPT and Generated At
# carried over, no version minted, state.json untouched. Not deployed: the backtest re-run on
# today's data, the same quiet backtest a restore starts (BLAVE_MODE=backtest BLAVE_QUIET=1;
# canon §2 mints nothing for code that equals a stored version; a never-versioned strategy
# mints its v1 — a first version, not an edit). A file whose code equals none of an existing
# history would mint — that is a new backtest, not a refresh: CODE_CHANGED, not run.
# The ack says what was queued; each strategy's progress rides the strategies report as
# `perf.refresh` (strategies/<name>/perf_refresh.json, read by strategy_reporter): running →
# gone on success, failed + a code otherwise — the same four codes as a restore's re-run, so
# the page reuses those strings. The pre-report sweep (_start_report_job) runs the live path for
# every deployed Type A/C strategy and nothing else, one at a time; the button / chip queue
# runs several at once, as many as runtime/refresh_capacity.py allows before each start (Wei
# 10-14). An old lib (live tick still rewriting stats.json) runs the live command as an
# ordinary live tick: it writes stats.json too.
STATS_REFRESH_ENV = "BLAVE_STATS_REFRESH"            # = lib/runner.STATS_REFRESH_ENV
# `exec_test: true` (one name: the 成交測試 tab's button) → "1" for that run; every other strategy
# subprocess gets "0" (_strategy_subprocess_env), so a sweep, a restore re-run or the 更新績效
# button never computes the grid. Spec lag-test-tab-2026-10-26 §4 / §5-2.
EXEC_TEST_ENV = "BLAVE_EXEC_TEST"                    # = lib/runner.EXEC_TEST_ENV
STATS_REFRESH_TIMEOUT_S = 1200                       # = manager/wait_for_bar.RUN_TIMEOUT_SECONDS
# The sweep as a whole: a cold 1-min cache on a 1 GB box took 11 minutes per strategy
# (10-06); five of those in front of a morning report would make it an hour late.
STATS_REFRESH_BUDGET_S = 600
# The sweep skips a stats.json younger than this: the button was just pressed, or two jobs
# fired on the same minute. Not a tick throttle — the tick never writes the file.
STATS_REFRESH_MIN_AGE_S = 3600
STATS_REFRESH_MAX_NAMES = 50
PERF_REFRESH_FILE = "perf_refresh.json"              # = strategy_reporter.PERF_REFRESH_FILE
_STATS_REFRESH_NAME_RE = _VERSION_RESTORE_NAME_RE
class _RefreshSlots:
    """Who may run a refresh subprocess. The button / chip queue takes SHARED slots, as many at
    once as refresh_capacity.may_start allows (re-judged before each start); the pre-report
    sweep takes the machine EXCLUSIVELY, one strategy at a time, as before. The lock-shaped
    acquire/release/locked are the exclusive side (what the sweep and older callers use)."""

    def __init__(self):
        self._cond = threading.Condition()
        self._excl = False
        self._paused = 0   # the sweep is on: no NEW shared start (running ones finish)
        self.active = {}   # name -> [estimate_mb, now_mb] of shared runs

    def acquire(self, blocking=True, timeout=-1):
        end = None if timeout is None or timeout < 0 else time.monotonic() + timeout
        with self._cond:
            while self._excl or self.active:
                if not blocking:
                    return False
                left = None if end is None else end - time.monotonic()
                if left is not None and left <= 0:
                    return False
                self._cond.wait(left)
            self._excl = True
            return True

    def release(self):
        with self._cond:
            self._excl = False
            self._cond.notify_all()

    def locked(self):
        with self._cond:
            return self._excl or bool(self.active)

    def acquire_shared(self, name, estimate_mb, poll_s=2.0):
        """Block until `name` may start beside what runs; free memory changes without telling
        us, so the wait re-reads it every poll_s."""
        with self._cond:
            while self._excl or self._paused or not refresh_capacity.may_start(
                    estimate_mb, [tuple(v) for v in self.active.values()]):
                self._cond.wait(poll_s)
            self.active[name] = [estimate_mb, 0]

    def pause_shared(self):
        """The pre-report sweep: button batches keep coming would otherwise take the machine
        between its strategies and starve it to its deadline. New shared starts wait until
        resume_shared; the ones already running finish."""
        with self._cond:
            self._paused += 1

    def resume_shared(self):
        with self._cond:
            self._paused = max(0, self._paused - 1)
            self._cond.notify_all()

    def note_rss(self, name, mb):
        with self._cond:
            if name in self.active and mb:
                self.active[name][1] = max(self.active[name][1], mb)

    def release_shared(self, name):
        with self._cond:
            self.active.pop(name, None)
            self._cond.notify_all()


_STATS_REFRESH_LOCK = _RefreshSlots()   # refresh subprocesses: shared (button queue) / exclusive (sweep)
_PERF_PENDING = set()                    # names queued or running in this process
_PERF_PENDING_LOCK = threading.Lock()


def _stats_refresh_args(args):
    """(names, exec_test) — the same shape the api checks (agent_command._stats_refresh_args_error).
    `retry: true` (one name, never with exec_test) is the picker's 〔再跑一次〕: _cmd_stats_refresh reads it."""
    if not isinstance(args, dict) or set(args) not in ({"names"}, {"names", "exec_test"}, {"names", "retry"}):
        raise ValueError("BAD_ARGS: stats_refresh takes names and optionally exec_test or retry")
    names = args["names"]
    if not isinstance(names, list) or not 1 <= len(names) <= STATS_REFRESH_MAX_NAMES:
        raise ValueError(f"BAD_ARGS: names must list 1–{STATS_REFRESH_MAX_NAMES} strategies")
    if any(not isinstance(n, str) or not _STATS_REFRESH_NAME_RE.fullmatch(n) for n in names):
        raise ValueError("BAD_ARGS: bad strategy name")
    if len(set(names)) != len(names):
        raise ValueError("BAD_ARGS: duplicate strategy name")
    if "exec_test" in args and (args["exec_test"] is not True or len(names) != 1):
        raise ValueError("BAD_ARGS: exec_test is true and takes exactly one name")
    if "retry" in args and (args["retry"] is not True or len(names) != 1):
        raise ValueError("BAD_ARGS: retry is true and takes exactly one name")
    return names, "exec_test" in args


def _stats_path(name):
    return os.path.join(WORKSPACE, "strategies", name, "stats.json")


def _perf_path(name):
    return os.path.join(WORKSPACE, "strategies", name, PERF_REFRESH_FILE)


def _mark_perf(name, status, err=None, why=None, exec_test=False):
    # the strategy was deleted while its refresh ran: a record now would recreate the folder as a ghost
    if not os.path.isdir(os.path.join(WORKSPACE, "strategies", name)):
        return
    doc = {"status": status, "at": int(time.time())}
    if status == "running":
        doc["pid"] = os.getpid()   # whose run: a record from a process that is gone is settled at start
        if exec_test:
            doc["exec_test"] = True   # 成交測試: the desktop's scheduled update names it apart from 更新績效
    if err:
        doc["err"] = err
    if why:
        doc["why"] = why
    _write_json_atomic(_perf_path(name), doc)


def _deployed_names():
    """The 下單設定's strategy names (portfolio_config.json `amounts` keys, amount 0 included —
    the picker schedules on pick), validated like every other read of that file. Empty when
    there is no portfolio yet (nothing deployed); None when the file is there but unreadable —
    the callers must not guess who is live from that (a deployed strategy taken for undeployed
    would get a backtest: Generated At restamped, MCPT re-run)."""
    try:
        amounts = atomic_file.load_json(
            os.path.join(WORKSPACE, "manager", "portfolio_config.json")).get("amounts") or {}
    except FileNotFoundError:
        return set()
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(amounts, dict):
        return None
    return {k for k in amounts if isinstance(k, str) and _STATS_REFRESH_NAME_RE.fullmatch(k)}


def _refresh_plan(name):
    """(code_hash, None) when re-running an undeployed strategy's backtest is a refresh — the
    file equals a stored version (canon §2 mints nothing; either hash form, the DISPLAY_NAME line
    not counting), or the strategy has no versions yet (that backtest mints v1: a first version,
    not an edit); the raw hash (sha256 of the bytes, 16 hex) pins the run. (None, skip code) otherwise: CODE_CHANGED = the
    file equals none of an existing history (edited since the last backtest, the run would mint);
    INDEX_BROKEN = the index is there but unreadable, or an entry has no code_hash, so nothing
    can be told; NOT_RUNNABLE = the file itself cannot be read."""
    import strategy_reporter
    try:
        with open(os.path.join(WORKSPACE, "strategies", name, "strategy.py"), "rb") as f:
            src = f.read()
    except OSError:
        return None, "NOT_RUNNABLE"
    # the raw hash pins the run: every runner takes it (a renaming one compares either form)
    have = strategy_reporter.raw_code_hash(src)
    try:
        items = atomic_file.load_json(_versions_path(name, "index.json"), encoding="utf-8").get("items") or []
        if not isinstance(items, list):
            raise ValueError("items")
    except OSError:
        return have, None   # never versioned
    except (ValueError, AttributeError):
        return None, "INDEX_BROKEN"
    stored = [i.get("code_hash") if isinstance(i, dict) else None for i in items]
    if not stored or any(strategy_reporter.hash_matches(src, h) for h in stored):
        return have, None
    return None, "INDEX_BROKEN" if any(not isinstance(h, str) or not h for h in stored) else "CODE_CHANGED"


def _refresh_stats(name, timeout, backtest_hash=None, exec_test=False):
    """One strategy's performance refresh, synchronously (callers hold _STATS_REFRESH_LOCK).
    `backtest_hash` (the file's code_hash, _refresh_plan) = a quiet backtest of an undeployed
    strategy; None = the live refresh. Returns stats.json's new mtime (epoch seconds);
    RuntimeError "<CODE>: …" with CODE in _RERUN_ERRS otherwise (the log tail classified like
    a restore's re-run; SUPERSEDED when the run exited 0 without touching stats.json — the
    runner discards a run whose strategy file changed under it, both paths). `exec_test`: the
    run also computes the 成交測試 grid (EXEC_TEST_ENV "1"), both paths."""
    script = os.path.join("strategies", name, "strategy.py")
    before = _stats_sig(name)
    xt = {EXEC_TEST_ENV: "1" if exec_test else "0"}
    if backtest_hash:
        # BLAVE_EXPECT_CODE_HASH: an edit landing between the ack and the child's import would
        # otherwise mint (runner._superseded closes exactly that gap, as for a restore's re-run)
        env = _strategy_subprocess_env("backtest", BLAVE_QUIET="1", BLAVE_EXPECT_CODE_HASH=backtest_hash,
                                       PYTHONPATH=WORKSPACE, **xt)
    else:
        env = _strategy_subprocess_env("live", **{STATS_REFRESH_ENV: "1", "PYTHONPATH": WORKSPACE}, **xt)
    rc, out, err, seconds, peak = _run_measured(name, [_workspace_python(), script], env, timeout)
    sdir = os.path.join(WORKSPACE, "strategies", name)
    if rc is None:
        refresh_capacity.write_cost(sdir, peak, None)
        raise RuntimeError(f"TIMEOUT: performance refresh of {name} did not finish within {timeout:.0f}s")
    if rc != 0:
        refresh_capacity.write_cost(sdir, peak, None)
        tail = _tail(err) or _tail(out)
        exc = RuntimeError(f"{_classify_rerun(tail)}: {tail or f'exited {rc}'}")
        # DATA also covers network errors; DataAccessError alone means the shell withheld the key, and
        # its reason lets the desktop page say why (perf_refresh.json `why`; the reporter drops it)
        if "DataAccessError" in tail:
            exc.data_why = env.get("BLAVE_DATA_ACCESS_WHY") or "unknown"
        raise exc
    refresh_capacity.write_cost(sdir, peak, seconds)
    after = _stats_sig(name)
    if after is None:
        raise RuntimeError("EXIT: the run wrote no stats.json")
    if after == before:
        raise RuntimeError(f"SUPERSEDED: the run of {name} wrote nothing — its strategy file changed under it")
    return int(after[0] // 1_000_000_000)


class _RunCancelled(Exception):
    """_run_measured's `cancel` turned true: the child was killed and reaped, nothing to classify."""


def _run_measured(name, argv, env, timeout, low=False, cancel=None, on_start=None):
    """subprocess.run(capture_output, timeout) plus the child's peak memory and wall time:
    (returncode or None on timeout — the child killed —, stdout, stderr, seconds, peak_mb).
    `low`: the child runs below normal priority (POSIX nice 10, Windows BELOW_NORMAL) so the
    reconciler and the live ticks go first, in its own process group, and a timeout or `cancel` kills
    the whole tree (_kill_tree, as a restore's re-run): on Windows a venv's python is a launcher, and
    killing that alone leaves the interpreter running with the strategy's backtest lock.
    `cancel`: asked every AUTO_BT_YIELD_POLL_S; true → the child is killed and reaped and
    _RunCancelled raised. `on_start(pid)`: called once the child exists (the automatic re-backtest
    records it, so a listener that dies under it leaves a pid the next one can stop).
    POSIX reaps with os.wait4, whose rusage carries that one child's own ru_maxrss — exact, no
    matter how short the run (sampling a 2-s poll would miss it). Windows reads the peak working
    set off the process handle. Meanwhile the current size is fed to the slots for the growth
    term. Output goes to temp files, not pipes: polling must not stall a chatty child."""
    import tempfile
    t0 = time.monotonic()
    peak = 0
    posix = hasattr(os, "wait4")
    own = {} if not low else {"start_new_session": True} if os.name != "nt" else {
        "creationflags": 0x4000 | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}   # BELOW_NORMAL_PRIORITY_CLASS
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        p = subprocess.Popen(argv, cwd=WORKSPACE, env=env, stdout=fo, stderr=fe, **_child_kw(**own))
        refresh_capacity.demote_oom(p.pid)
        if on_start is not None:
            try:
                on_start(p.pid)
            except Exception as e:
                _log(f"run start hook failed: {type(e).__name__}")
        if low and hasattr(os, "setpriority"):
            try:
                os.setpriority(os.PRIO_PROCESS, p.pid, 10)
            except OSError:
                pass
        step = refresh_capacity.sample_interval() if not posix else refresh_capacity.SAMPLE_S
        rc = None
        asked = t0
        while True:
            if posix:
                pid, status, ru = os.wait4(p.pid, os.WNOHANG)
                if pid:
                    rc = p.returncode = os.waitstatus_to_exitcode(status)
                    peak = max(peak, refresh_capacity.maxrss_mb(ru.ru_maxrss))
                    break
            else:
                try:
                    rc = p.wait(0)
                    break
                except subprocess.TimeoutExpired:
                    pass
            if platform.system() != "Darwin":   # macOS: `ps` per sample is not worth it
                mb = refresh_capacity.rss_mb(p)
                if mb:
                    peak = max(peak, mb)
                    _STATS_REFRESH_LOCK.note_rss(name, mb)
            stop = False
            if cancel is not None and time.monotonic() - asked >= AUTO_BT_YIELD_POLL_S:
                asked = time.monotonic()
                stop = bool(cancel())
            if stop or time.monotonic() - t0 > timeout:
                if low:
                    _kill_tree(p.pid)
                else:
                    p.kill()
                if posix:
                    _pid, _st, ru = os.wait4(p.pid, 0)
                    p.returncode = -9
                    peak = max(peak, refresh_capacity.maxrss_mb(ru.ru_maxrss))
                else:
                    p.wait()
                if stop:
                    raise _RunCancelled()
                rc = None
                break
            time.sleep(step)
        if not posix:
            mb = refresh_capacity.rss_mb(p)   # the peak, read off the handle after exit
            if mb:
                peak = max(peak, mb)

        def text(f):
            f.seek(0)
            return f.read().decode("utf-8", "replace")
        return rc, text(fo), text(fe), time.monotonic() - t0, peak


def _stats_sig(name):
    """(mtime_ns, size) of stats.json, or None — did the run write it? (an os.replace always
    moves both; comparing existence alone takes a discarded run for a success)"""
    try:
        st = os.stat(_stats_path(name))
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _refresh_one(name, deadline, what, backtest_hash=None, shared=False, exec_test=False):
    """Refresh `name` with the record the page reads: running while it runs, gone on success,
    failed + code otherwise. `deadline` (monotonic) bounds the lock wait and the run; None =
    no budget (the button). `shared`: the caller already holds a shared slot (the button queue);
    otherwise the machine is taken exclusively (the sweep). Returns True on success."""
    _mark_perf(name, "running", exec_test=exec_test)
    wait = None if deadline is None else max(0.0, deadline - time.monotonic())
    if not shared and not _STATS_REFRESH_LOCK.acquire(timeout=-1 if wait is None else wait):
        # not this strategy's failure: the sweep's budget went to whoever held the machine
        _remove_retry(_perf_path(name), "performance refresh record")
        _log(f"{what}: {name} not refreshed: another refresh held the machine for the whole budget")
        return False
    try:
        # a backtest re-runs MCPT and the lookahead check: the restore re-run's budget, not the tick's
        timeout = RESTORE_RERUN_TIMEOUT_S if backtest_hash else STATS_REFRESH_TIMEOUT_S
        if deadline is not None:
            timeout = max(1.0, min(timeout, deadline - time.monotonic()))
        _refresh_stats(name, timeout, backtest_hash, exec_test)
    except Exception as e:
        code = str(e).split(":", 1)[0]
        _mark_perf(name, "failed", code if code in _RERUN_ERRS else "EXIT", getattr(e, "data_why", None))
        _log(f"{what}: {name} not refreshed: {str(e)[:300]}")
        return False
    finally:
        if not shared:
            _STATS_REFRESH_LOCK.release()
    _remove_retry(_perf_path(name), "performance refresh record")
    return True


def _refresh_order(queued):
    """Shortest last run first (strategies/<name>/.perf_cost.json), never-measured last; ties
    keep the order asked for."""
    def key(item):
        s = refresh_capacity.last_seconds(os.path.join(WORKSPACE, "strategies", item[1][0]))
        return (s is None, s or 0.0, item[0])
    return [x for _, x in sorted(enumerate(queued), key=key)]


def _run_refresh_queue(queued):
    """Start each queued refresh as soon as refresh_capacity allows (a shared slot), shortest
    first; several run at once. A name is in _PERF_PENDING from the ack until its run ends, so
    the same strategy never runs twice at once (button, chip or sweep)."""
    def one(name, backtest_hash, exec_test):
        try:
            _refresh_one(name, None, "stats refresh", backtest_hash, shared=True, exec_test=exec_test)
        finally:
            _STATS_REFRESH_LOCK.release_shared(name)
            with _PERF_PENDING_LOCK:
                _PERF_PENDING.discard(name)
            # per strategy: a deployed strategy's stats.json is tracked by existence only
            # (strategy_reporter._stats_marker), nothing else would carry the new numbers
            _push(_ON_APPLIED, "stats refresh")

    workers = []
    for name, backtest_hash, exec_test in _refresh_order(queued):
        est = refresh_capacity.estimate_mb(os.path.join(WORKSPACE, "strategies", name))
        _STATS_REFRESH_LOCK.acquire_shared(name, est)
        t = threading.Thread(target=one, args=(name, backtest_hash, exec_test), daemon=True,
                             name=f"stats-refresh-{name}")
        try:
            t.start()
        except RuntimeError as e:   # no thread to be had: give the slot and the name back
            _STATS_REFRESH_LOCK.release_shared(name)
            with _PERF_PENDING_LOCK:
                _PERF_PENDING.discard(name)
            _mark_perf(name, "failed", "EXIT")
            _log(f"stats refresh: {name} not started: {e}")
            continue
        workers.append(t)
    for t in workers:
        t.join()


def _cmd_stats_refresh(args):
    """{"names": [STRATEGY_NAME, …], "exec_test"?: true} → queue a performance refresh of each
    (exec_test: one name, the run also computes the 成交測試 grid — a name already queued or
    running is BUSY like any other, never merged into that run); ack result
    {started: [names], skipped: {name: CODE}} with CODE in NOT_RUNNABLE (not a Type A/C
    strategy — a Type B script places its own orders, running it IS trading) / NO_STATS (never
    backtested, or restore() stashed the results: canon §5 leaves that to the next backtest) /
    CODE_CHANGED (not deployed, and the file equals none of its stored versions: the re-run would
    be a new backtest and mint — the user backtests first; a never-versioned strategy is let
    through, its v1 is a first version) / INDEX_BROKEN (not deployed, versions/index.json there
    but unreadable or an entry without code_hash: can't tell) / BUSY (already queued or
    running); CONFIG_UNREADABLE for the whole batch when portfolio_config.json is there but
    unreadable (who is live cannot be told, and a deployed strategy must not get a backtest).
    Shape errors raise "ValueError: BAD_ARGS: …". The runs' own outcome is perf.refresh in the
    strategies report, not the ack.
    `retry: true` (one name; the picker's 〔再跑一次〕): an unfunded strategy edited since its last
    successful backtest is handed to the automatic re-backtest instead (_auto_bt_retry: the failure
    the button answers is forgotten, the strategy runs first) and the ack adds `auto: [name]`; its
    skipped code stays CODE_CHANGED, as an old page reads it. Without `retry` such a strategy is
    CODE_CHANGED as before and left to the watcher."""
    names, exec_test = _stats_refresh_args(args)
    deployed = _deployed_names()
    if deployed is None:
        return {"started": [], "skipped": {n: "CONFIG_UNREADABLE" for n in names}}
    ac, _b = _split_by_type(set(names))
    if args.get("retry") is True and names[0] in ac and _auto_bt_retry(names[0]):
        _push(_ON_APPLIED, "auto re-backtest queued")
        return {"started": [], "skipped": {names[0]: "CODE_CHANGED"}, "auto": [names[0]]}
    started, queued, skipped = [], [], {}
    for name in names:
        if name not in ac:
            skipped[name] = "NOT_RUNNABLE"
            continue
        if not os.path.isfile(_stats_path(name)):
            skipped[name] = "NO_STATS"
            continue
        backtest_hash = None
        if name not in deployed:
            backtest_hash, skip = _refresh_plan(name)
            if skip:
                skipped[name] = skip
                continue
        with _PERF_PENDING_LOCK:
            if name in _PERF_PENDING:
                skipped[name] = "BUSY"
                continue
            _PERF_PENDING.add(name)
        _mark_perf(name, "running", exec_test=exec_test)   # every queued one reads 更新中 from the ack-time push on
        started.append(name)
        queued.append((name, backtest_hash, exec_test))
    if started:
        threading.Thread(target=_run_refresh_queue, args=(queued,), daemon=True,
                         name="stats-refresh").start()
        _push(_ON_APPLIED, "stats refresh queued")
    return {"started": started, "skipped": skipped}


# ── 開框先算訊號 (`signal_preview {names: [...]}`) ─────────────────────────────────────────────
# The pages send it when a strategy is picked and when the start / save dialog opens: each Type A/C
# strategy computes its current signal once, as its first live tick would, and stops before the save
# (lib/runner SIGNAL_PREVIEW_ENV). Nothing is scheduled, state.json is not written and no order can
# come of it: the result is backtest_state.json (the page's `backtest_previews`) with the state that
# tick would have saved under "signal". The 下單設定 save (_cmd_amounts → _first_states) makes that
# the strategy's first state.json when it is still what a tick would compute now. Progress rides the
# portfolio report as `signal_preview.items` (portfolio_reporter.SIGNAL_PREVIEW, this process's memory).
SIGNAL_PREVIEW_ENV = "BLAVE_SIGNAL_PREVIEW"          # = lib/runner.SIGNAL_PREVIEW_ENV
SIGNAL_PREVIEW_MAX_NAMES = 20
SIGNAL_PREVIEW_TIMEOUT_S = 120    # one strategy: a cold cache, or a minute of a venue's request budget
SIGNAL_PREVIEW_BATCH_S = 300      # nothing of a batch starts later than this
SIGNAL_PREVIEW_RETRY_S = 5        # a bar that closed a moment ago: one more look
SIGNAL_PREVIEW_MAX_AGE_S = 600    # older than this is not a first state: outside data may have moved
_SIGNAL_SLOTS = _RefreshSlots()


def _strategy_inputs(sdir):
    """[(path under sdir, full path)] of every file there that is not a run's or the runtime's own output."""
    out = []
    for root, dirs, files in os.walk(sdir):
        top = root == sdir
        if top:
            dirs[:] = [d for d in dirs if d not in strategy_transfer.OUTPUT_DIRS and not d.startswith((".", "chart."))]
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        out += [(os.path.relpath(os.path.join(root, f), sdir), os.path.join(root, f)) for f in files
                if f.endswith(".py") or not (strategy_transfer.is_output(f) or top and f.startswith("state.json."))]
    return sorted(out)


def _signal_not_run(name):
    """Why `name` is never run before the user saves an amount, "" when it may be. lib/guard refuses every lib
    order in a preview run, but not a request the file builds: strategy.py must be nothing but imports,
    constants, functions and run(...) (strategy_transfer.preview_refusal), and no .py in its folder may
    mention sending an order or running a program (ORDERS_RE; a comment counts, and only costs the early
    signal). Unreadable = not run."""
    sdir = os.path.join(WORKSPACE, "strategies", name)
    try:
        why = strategy_transfer.preview_refusal(atomic_file.read_bytes(os.path.join(sdir, "strategy.py")), (sdir, WORKSPACE))
        return why or next((f"{f} mentions an order" for f, p in _strategy_inputs(sdir) if f.endswith(".py")
                            and strategy_transfer.ORDERS_RE.search(atomic_file.read_bytes(p).decode("utf-8", "replace"))), "")
    except (OSError, RecursionError):   # RecursionError: an expression nested past what the check walks
        return "unreadable"


def _signal_basis(name):
    """What a run of `name` reads besides the market: every file in its folder that no run writes (params, a
    CSV), the code in lib/, and the data source its environment and the DATA_* lines of `.env` pick. The rest
    of `.env` is left out: binding an exchange changes no signal. A strategy that rewrites a file of its own in
    each run never matches, and the scheduler computes it as before. Compared between the preview run and the
    save, never shown."""
    h = hashlib.sha256()
    env = _strategy_subprocess_env("live")
    for k in sorted(env):
        if k.startswith("BLAVE_"):
            h.update(f"{k}={env[k]}\0".encode())
    try:
        for line in atomic_file.read_bytes(os.path.join(WORKSPACE, ".env")).splitlines():
            line = line.strip().removeprefix(b"export ").lstrip()
            if line.startswith(save_routing._DATA_CRED_PREFIX.encode()):
                h.update(line + b"\0")
    except FileNotFoundError:
        pass
    sdir = os.path.join(WORKSPACE, "strategies", name)
    for f, p in _strategy_inputs(sdir):
        if f.endswith(".py"):
            h.update(f.encode() + b"\0" + hashlib.sha256(atomic_file.read_bytes(p)).digest())
        else:   # may be a large CSV: not read on every save
            st = os.stat(p)
            h.update(f"{f}:{st.st_size}:{st.st_mtime_ns}\0".encode())
    with os.scandir(os.path.join(WORKSPACE, "lib")) as it:
        for e in sorted((e for e in it if e.name.endswith(".py")), key=lambda e: e.name):
            st = e.stat()
            h.update(f"{e.name}:{st.st_size}:{st.st_mtime_ns}\0".encode())
    return h.hexdigest()[:32]


def _signal_file(name):
    try:
        doc = atomic_file.load_json(os.path.join(WORKSPACE, "strategies", name, "backtest_state.json"),
                                    encoding="utf-8")
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) and isinstance(doc.get("signal"), dict) else {}


def _signal_state(name, now=None):
    """The state.json `name`'s first tick would write right now, from its signal_preview, or None:
    made by this command, with today's code, lib and data source (_signal_basis), at most
    SIGNAL_PREVIEW_MAX_AGE_S ago, on the newest closed bar (portfolio_reporter._preview_is_latest,
    which cannot tell for a Taiwan intraday bar: None)."""
    import portfolio_reporter as pr  # same runtime dir
    now = time.time() if now is None else now
    doc = _signal_file(name)
    sig = doc.get("signal") or {}
    st, at = sig.get("state"), sig.get("at")
    try:
        if not isinstance(st, dict) or not isinstance(at, int) or not 0 <= now - at <= SIGNAL_PREVIEW_MAX_AGE_S \
                or sig.get("basis") != _signal_basis(name):
            return None
        src = atomic_file.read_bytes(os.path.join(WORKSPACE, "strategies", name, "strategy.py"))
        td = pr._ac_interval(name)
        if td is None or not pr._same_code(src, doc.get("code_hash")) or not pr._preview_is_latest(
                int(doc["bar_at"]), pr._price_markets(src), td,
                pr.datetime.fromtimestamp(now, pr.timezone.utc).replace(tzinfo=None)):
            return None
        values = st["weights"].values() if isinstance(st.get("weights"), dict) else [st["position"]]
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in values):
            return None
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None
    return st


def _first_states(names):
    """{name: state} the save may write as a first state.json: only for a strategy that has none, and
    only while the scheduler would compute one (_run_scheduler_cycle's own two holds)."""
    todo = [n for n in sorted(names) if not os.path.lexists(os.path.join(WORKSPACE, "strategies", n, "state.json"))]
    if not todo or _signals_frozen() or _downtime_pending():
        return {}
    return {n: st for n in todo for st in [_signal_state(n)] if st is not None}


def _write_first_states(states):
    """Create each state.json, never replacing one: a tick may have written it since the check, and a
    hard link fails on an existing name on every OS we run. Not written = the scheduler's first tick
    writes it, as before. Returns {path: (inode, mtime_ns)} of what was created (_undo_first_states)."""
    made = {}

    def link_new(tmp, path):
        s = os.stat(tmp)   # not `path` after the link: a tick may have replaced it by then, and that one is not ours
        os.link(tmp, path)
        made[path] = (s.st_ino, s.st_mtime_ns)
        with contextlib.suppress(OSError):
            os.remove(tmp)
    for name, st in states.items():
        path = os.path.join(WORKSPACE, "strategies", name, "state.json")
        try:
            with atomic_file.replacing(path, encoding="utf-8", replace=link_new) as f:
                json.dump(st, f, indent=2)
            _log(f"first signal of {name} taken from its preview")
        except OSError as e:
            _log(f"first signal of {name} left to the scheduler ({type(e).__name__})")
    return made


def _undo_first_states(made):
    """The save failed: the state files it created go, unless something wrote them since."""
    for path, sig in made.items():
        try:
            s = os.stat(path)
            if (s.st_ino, s.st_mtime_ns) == sig:
                os.remove(path)
        except OSError as e:
            _log(f"first signal not taken back ({type(e).__name__})")


def _signal_preview_args(args):
    if not isinstance(args, dict) or set(args) != {"names"}:
        raise ValueError("BAD_ARGS: signal_preview takes names")
    names = args["names"]
    if not isinstance(names, list) or not 1 <= len(names) <= SIGNAL_PREVIEW_MAX_NAMES:
        raise ValueError(f"BAD_ARGS: names must list 1–{SIGNAL_PREVIEW_MAX_NAMES} strategies")
    if any(not isinstance(n, str) or not _STATS_REFRESH_NAME_RE.fullmatch(n) for n in names):
        raise ValueError("BAD_ARGS: bad strategy name")
    if len(set(names)) != len(names):
        raise ValueError("BAD_ARGS: duplicate strategy name")
    return names


def _signal_mark(name, status, err=None, why=None):
    import portfolio_reporter as pr  # same runtime dir
    pr.SIGNAL_PREVIEW[name] = {"status": status, "at": int(time.time()),
                               **({"err": err} if err else {}), **({"why": why} if why else {})}


def _run_signal_preview(name):
    """One compute-only run; RuntimeError "<CODE>: …" unless it left a preview of the live bar."""
    script = os.path.join("strategies", name, "strategy.py")
    for last in (False, True):
        basis, started = _signal_basis(name), int(time.time())
        why = _signal_not_run(name)   # again: the file may have changed while this one waited its turn
        if why:
            raise RuntimeError(f"NO_PREVIEW: {why}")
        env = _strategy_subprocess_env("live", **{SIGNAL_PREVIEW_ENV: basis, "PYTHONPATH": WORKSPACE})
        rc, out, err, _s, _peak = _run_measured(name, [_workspace_python(), script], env,
                                                SIGNAL_PREVIEW_TIMEOUT_S, low=True)
        if rc is None:
            raise RuntimeError(f"TIMEOUT: not computed within {SIGNAL_PREVIEW_TIMEOUT_S}s")
        sig = _signal_file(name).get("signal") or {}
        if sig.get("basis") == basis and (sig.get("at") or 0) >= started:
            if _signal_basis(name) == basis:
                return
            if last:   # its files changed during the run, or it rewrites them itself: the save would not take it
                raise RuntimeError("NO_PREVIEW: its files changed during the run")
            continue
        last_words = (err.strip() or out.strip())[-4000:]   # the exception's name may be far from the end
        if rc != 0 and "FeedNotPublished" not in last_words and "TwCalendarUnavailable" not in last_words:
            code = "NO_PREVIEW" if "UsStockNotHere" in last_words else _classify_rerun(last_words)
            exc = RuntimeError(f"{code}: {_tail(last_words) or f'exited {rc}'}")
            if "DataAccessError" in last_words:
                exc.data_why = env.get("BLAVE_DATA_ACCESS_WHY") or "unknown"
            elif "TwHistoryShort" in last_words:
                exc.data_why = "HISTORY_SHORT"   # not an access problem: the shell words it apart (trade.js trStartFail)
            raise exc
        if last:
            raise RuntimeError("BAR_NOT_READY: the newest bar's data is not in yet")
        time.sleep(SIGNAL_PREVIEW_RETRY_S)


def _run_signal_previews(names):
    def one(name):
        try:
            _signal_mark(name, "running")
            _push(_ON_APPLIED, "signal preview")
            _run_signal_preview(name)
            _signal_mark(name, "ok")
        except Exception as e:
            code = str(e).split(":", 1)[0]
            _signal_mark(name, "failed", code if code in _SIGNAL_ERRS else "EXIT", getattr(e, "data_why", None))
            _log(f"signal preview: {name} not computed: {str(e)[:300]}")
        finally:
            _SIGNAL_SLOTS.release_shared(name)
            _push(_ON_APPLIED, "signal preview")

    end = time.monotonic() + SIGNAL_PREVIEW_BATCH_S
    for name in names:
        _SIGNAL_SLOTS.acquire_shared(name, refresh_capacity.estimate_mb(os.path.join(WORKSPACE, "strategies", name)))
        late = time.monotonic() > end
        try:
            if late:
                raise RuntimeError("the batch ran out of time")
            threading.Thread(target=one, args=(name,), daemon=True, name=f"signal-preview-{name}").start()
        except RuntimeError as e:
            _SIGNAL_SLOTS.release_shared(name)
            _signal_mark(name, "failed", "BUSY")
            _push(_ON_APPLIED, "signal preview")
            _log(f"signal preview: {name} not started: {e}")


_SIGNAL_ERRS = ("DATA", "TIMEOUT", "EXIT", "BUSY", "BAR_NOT_READY", "NO_PREVIEW")


def _cmd_signal_preview(args):
    """{"names": [STRATEGY_NAME, …]} → {started, ready, skipped: {name: CODE}}. `started`: queued or
    already in flight; how it goes is `signal_preview.items` in the portfolio report. `ready`: nothing
    to compute — a deployed strategy's live signal, or a preview the save would take now. Codes:
    UPDATE_WORKSPACE (this lib would run it as a real tick), NOT_RUNNABLE (a Type B's run IS trading, and a
    Type A/C file that does more than compute could too, _signal_not_run),
    NO_PREVIEW (forex prices: backtest only)."""
    import portfolio_reporter as pr  # same runtime dir
    names = _signal_preview_args(args)
    if not pr.can_preview_signal():
        return {"started": [], "ready": [], "skipped": {n: "UPDATE_WORKSPACE" for n in names}}
    deployed = _deployed_names() or set()
    ac, _b = _split_by_type(set(names))
    started, ready, skipped, queued = [], [], {}, []
    for name in names:
        if name not in ac:
            skipped[name] = "NOT_RUNNABLE"
            continue
        if "forex" in pr._price_markets(atomic_file.read_bytes(os.path.join(WORKSPACE, "strategies", name, "strategy.py"))):
            skipped[name] = "NO_PREVIEW"
            continue
        if (pr.SIGNAL_PREVIEW.get(name) or {}).get("status") in ("queued", "running"):
            started.append(name)
        elif name in deployed and os.path.isfile(os.path.join(WORKSPACE, "strategies", name, "state.json")):
            ready.append(name)
        elif _signal_not_run(name):
            skipped[name] = "NOT_RUNNABLE"
        elif _signal_state(name) is not None:
            _signal_mark(name, "ok")
            ready.append(name)
        else:
            _signal_mark(name, "queued")
            started.append(name)
            queued.append(name)
    if queued:
        threading.Thread(target=_run_signal_previews, args=(queued,), daemon=True, name="signal-preview").start()
    return {"started": started, "ready": ready, "skipped": skipped}


def _refresh_live_stats(reason):
    """Refresh every live Type A/C strategy's performance, one at a time, inside
    STATS_REFRESH_BUDGET_S. Same membership as the scheduler (_run_scheduler_cycle: the
    `amounts` keys, Type A/C only) but nothing while no venue is bound; skips a strategy with no
    stats.json (canon §5), one refreshed within STATS_REFRESH_MIN_AGE_S, or one the button
    already has in flight. Failures are recorded per strategy and the sweep moves on."""
    if not _bound_venue():
        return
    deployed = _deployed_names()
    if not deployed:   # no portfolio, or unreadable: nothing to sweep / nobody to guess about
        return
    # an automatic re-backtest of an unfunded strategy gives the machine up to the live ones' sweep
    # (it is killed and runs again after; never started while the sweep runs)
    _AUTO_BT_SWEEP.set()
    try:
        _auto_bt_wait_stopped(AUTO_BT_SWEEP_WAIT_S)
        if _STATS_REFRESH_LOCK.locked():
            # a button refresh (up to 15 min for an undeployed backtest) holds the machine: the
            # budget would go to waiting, and that is not any member's failure — the report runs
            # on the numbers it has
            _log(f"performance sweep ({reason}): skipped, a refresh is running")
            return
        ac_names, _b = _split_by_type(deployed)
        deadline = time.monotonic() + STATS_REFRESH_BUDGET_S
        now = time.time()
        touched = 0
        _STATS_REFRESH_LOCK.pause_shared()   # button batches wait for the sweep, not the reverse
        try:
            touched = _sweep_members(sorted(ac_names), deadline, now, reason)
        finally:
            _STATS_REFRESH_LOCK.resume_shared()
    finally:
        _AUTO_BT_SWEEP.clear()
    if touched:
        _push(_ON_APPLIED, "stats refresh (sweep)")


def _sweep_members(names, deadline, now, reason):
    touched = 0
    for name in names:
        try:
            age = now - os.stat(_stats_path(name)).st_mtime
        except OSError:
            continue   # never backtested / results stashed by a restore: not ours to recreate
        if age < STATS_REFRESH_MIN_AGE_S:
            continue
        if time.monotonic() >= deadline:
            _log(f"performance sweep ({reason}): budget spent, {name} and later skipped")
            break
        with _PERF_PENDING_LOCK:
            if name in _PERF_PENDING:
                continue
            _PERF_PENDING.add(name)
        try:
            _refresh_one(name, deadline, f"performance sweep ({reason})")
        finally:
            with _PERF_PENDING_LOCK:
                _PERF_PENDING.discard(name)
        touched += 1
    return touched


def _resume_perf_refresh():
    """At listener start: a perf_refresh.json still `running` was written by a process that is
    gone (its subprocess died with it) — settle it as failed, or the page reads 更新中 forever."""
    sdir = os.path.join(WORKSPACE, "strategies")
    try:
        names = sorted(os.listdir(sdir))
    except OSError:
        return
    for name in names:
        if not _STATS_REFRESH_NAME_RE.fullmatch(name):
            continue
        try:
            doc = atomic_file.load_json(_perf_path(name), encoding="utf-8")
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and doc.get("status") == "running":
            try:
                _mark_perf(name, "failed", "EXIT")
            except OSError as e:
                _log(f"performance refresh record of {name} not settled: {type(e).__name__}")


# ── 改過的策略自動重跑回測(spec auto-rebacktest-stale-2026-12-15,Wei 12-15 裁示)──────────────────
# strategy.py 改過、還沒回測成功(strategy_reporter.backtest_stale)而且沒有金額的 Type A/C:這條 thread 照
# 更新績效那條回測路(安靜回測、釘 hash、三道檢查、成功就鑄版)在背景跑一次,不經 agent。一次一支、低優先權、
# 照 refresh_capacity 排;對話回合在跑就讓路;同一份碼被擋下就記住不再跑(auto_bt.json 以 raw hash 為鍵)。
# 有金額的不跑:上線中的改檔是「檔案已改」警示,鑄版會把它清掉(canon strategy-versions §6/§7)。
AUTO_BT_FILE = "auto_bt.json"                       # = portfolio_reporter.AUTO_BT_FILE
AUTO_BT_SCAN_S = 60
AUTO_BT_QUIET_S = 120                               # the file unchanged this long (and over two scans) before a run
AUTO_BT_YIELD_POLL_S = 2
AUTO_BT_FIRST_JITTER_S = 30 * 60                    # cloud: a runtime update starts the whole fleet's backlog at once
AUTO_BT_ITERATE_STALE_S = 40 * 60                   # = lib/iterate.STALE_S
AUTO_BT_DATA_BACKOFF_S = (30 * 60, 2 * 3600, 6 * 3600)
AUTO_BT_NO_TRADES_FINAL = 3                         # a 0-trade Type C may be a data gap: final on the third
AUTO_BT_SWEEP_WAIT_S = 15
AUTO_BT_SWEEP_MAX = 3                               # killed by the pre-report sweep this often → final (TIMEOUT)
AUTO_BT_RESTART_MAX = 3                             # stopped by a listener restart this often → final (EXIT): a run that takes its listener down must not loop
AUTO_BT_VERDICT = ".auto_verdict.json"              # strategies/<name>/versions/: runner's BLAVE_LOOKAHEAD_VERDICT
# = portfolio_reporter.AUTO_BT_ERRS. Final for the hash: the watcher never runs that code again
# (〔再跑一次〕clears AUTO_BT_RETRYABLE; an edit changes the hash).
AUTO_BT_FINAL = ("LOOKAHEAD", "END_PINNED", "SETTLEMENT_MASK", "REFUSED", "NO_TRADES", "DATA_STOP",
                 "TIMEOUT", "EXIT", "MINT_FAILED")
AUTO_BT_ERRS = AUTO_BT_FINAL + ("DATA", "NO_DATA")
AUTO_BT_RETRYABLE = ("DATA_STOP", "TIMEOUT", "EXIT", "MINT_FAILED")
_AUTO_BT_GUARDS = {"end_pinned": "END_PINNED", "txf_settlement": "SETTLEMENT_MASK"}
_AUTO_BT_STALE = {}                 # name → (stamp, stale): strategy.py and index.json mtime/size, lib_renames
_AUTO_BT_STALE_MU = threading.Lock()
_AUTO_BT_PREV = {}                  # name → raw hash at the previous scan
_AUTO_BT_FRONT = []                 # names 〔再跑一次〕 asked for: run first, no quiet period
_AUTO_BT_MU = threading.Lock()      # _AUTO_BT_FRONT, _AUTO_BT_RUNNING
_AUTO_BT_RUNNING = set()            # the one name whose run is in flight (empty or one)
_AUTO_BT_WAKE = threading.Event()
_AUTO_BT_SWEEP = threading.Event()  # the pre-report sweep holds the machine: stop and start nothing
_AUTO_BT_GONE = {}                  # name → monotonic time delete_strategy removed it: a run of it is killed
AUTO_BT_GONE_S = 60


def _auto_bt_path(name):
    return os.path.join(WORKSPACE, "strategies", name, AUTO_BT_FILE)


def _auto_bt_read(name):
    try:
        doc = atomic_file.load_json(_auto_bt_path(name), encoding="utf-8")
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("hash"), str) else None


def _auto_bt_write(name, status, h, prev=None, **kw):
    """The record the reports read: {status, at, hash, err?, why?, tries?, next_at?, da?}. `prev`
    carries the retry count over while the hash is the same."""
    if not os.path.isdir(os.path.join(WORKSPACE, "strategies", name)):
        return
    doc = {"status": status, "at": int(time.time()), "hash": h}
    for k in ("tries", "sweeps", "restarts"):
        v = (prev or {}).get(k) if (prev or {}).get("hash") == h else None
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            doc[k] = v
    doc.update({k: v for k, v in kw.items() if v is not None})
    try:
        _write_json_atomic(_auto_bt_path(name), doc)
    except OSError as e:
        _log(f"auto re-backtest record of {name} not written: {type(e).__name__}")


def _auto_bt_drop(name):
    try:
        _remove_retry(_auto_bt_path(name), "automatic re-backtest record")
    except RuntimeError as e:
        _log(f"{e}")


def _raw_hash_of(name):
    import strategy_reporter
    try:
        with open(os.path.join(WORKSPACE, "strategies", name, "strategy.py"), "rb") as f:
            return strategy_reporter.raw_code_hash(f.read())
    except OSError:
        return None


def _auto_bt_stale_names():
    """Names whose strategy.py is no stored version's code (strategy_reporter.backtest_stale),
    cached on the two files' mtime and size like portfolio_reporter.stale_backtests."""
    import strategy_reporter
    root = os.path.join(WORKSPACE, "strategies")
    try:
        names = sorted(n for n in os.listdir(root) if _STATS_REFRESH_NAME_RE.fullmatch(n))
    except OSError:
        return []
    renames, out, seen = strategy_reporter.lib_renames(), [], set()
    with _AUTO_BT_STALE_MU:   # the watcher and a stats_refresh {retry} both read it
        for name in names:
            try:
                c = os.stat(os.path.join(root, name, "strategy.py"))
                i = os.stat(os.path.join(root, name, "versions", "index.json"))
            except OSError:
                continue
            stamp = (c.st_mtime_ns, c.st_size, i.st_mtime_ns, i.st_size, renames)
            seen.add(name)
            hit = _AUTO_BT_STALE.get(name)
            if not hit or hit[0] != stamp:
                hit = _AUTO_BT_STALE[name] = (stamp, strategy_reporter.backtest_stale(name))
            if hit[1]:
                out.append(name)
        for gone in set(_AUTO_BT_STALE) - seen:
            _AUTO_BT_STALE.pop(gone, None)
    return out


def _funded_names():
    """Strategies with money on any account, read as lib.portfolio does (= agent_turn._trading_amounts,
    which the listener does not import): the UI mirror manager/amounts.ui.json when valid, else
    portfolio_config.json; `amounts` plus the added accounts' `allocations` cells
    (exec_style._scoped_total); a config with no `amounts` at all: `weights` > 0 (the pre-08-03 shape
    lib still trades). None when the config is there but unreadable, or an amount / weight is not a
    number — who is live cannot be told, so nothing is run."""
    def load(fname):
        try:
            return atomic_file.load_json(os.path.join(WORKSPACE, "manager", fname), encoding="utf-8")
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            return False
    src = load("amounts.ui.json")
    if not (isinstance(src, dict) and isinstance(src.get("amounts"), dict) and isinstance(src.get("exchanges"), dict)):
        src = load("portfolio_config.json")
        if src is None:
            return set()
        if not isinstance(src, dict):
            return None
    amounts = src.get("amounts")
    if amounts is None:
        # a config from before `amounts` (2026-08-03) still trades on `weights` (lib.portfolio.strategy_amounts:
        # account_value × leverage × weight): a weight above 0 is money, whatever the other two read
        weights = src.get("weights") or {}
        if not isinstance(weights, dict):
            return None
        out = set()
        for k, w in weights.items():
            try:
                if float(w or 0) > 0:
                    out.add(k)
            except (TypeError, ValueError):
                return None
        return out
    if not isinstance(amounts, dict):
        return None
    alloc = src.get("allocations") if isinstance(src.get("allocations"), dict) else {}
    out = set()
    for k in set(amounts) | set(alloc):
        try:
            v = float(amounts.get(k, 0) or 0)
        except (TypeError, ValueError):
            return None
        if v + exec_style._scoped_total(alloc.get(k)) > 0:
            out.add(k)
    return out


def _backtest_lock_held(name):
    """lib/runner's per-strategy BACKTEST_LOCK held right now (= lib/strategy._backtest_running; the
    runtime never imports lib). Probed, never waited for."""
    try:
        fd = os.open(os.path.join(WORKSPACE, "strategies", name, ".backtest.lock"), os.O_RDWR)
    except OSError:
        return False
    try:
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except OSError:
                return True
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            return False
        import fcntl
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        return False
    finally:
        os.close(fd)


def _iterating(name):
    """A live lib/iterate session holds the strategy (iterate.json `open`, younger than lib's own
    STALE_S): its close puts the best round back, so this code is not the one that stays."""
    try:
        op = atomic_file.load_json(os.path.join(WORKSPACE, "strategies", name, "iterate.json"),
                                   encoding="utf-8").get("open")
    except (OSError, ValueError, AttributeError):
        return False
    if not isinstance(op, dict):
        return False
    # = lib/iterate._alive: no start time counts as 0 (dead); older than STALE_S is dead; a recorded
    # turn pid that is gone is dead (lib also compares the start stamp; a reused pid here only waits
    # out the 40 minutes)
    started = op.get("started")
    if isinstance(started, bool) or not isinstance(started, (int, float)):
        return False
    if time.time() - started > AUTO_BT_ITERATE_STALE_S:
        return False
    pid = str(op.get("pid") or "").partition(":")[0]
    return not pid.isdigit() or int(pid) <= 0 or _pid_alive(int(pid))


def _auto_bt_busy(name):
    """Another run of this strategy: its backtest lock, a restore's re-run, or 更新績效."""
    if _backtest_lock_held(name):
        return True
    doc = _read_rerun_doc(name)
    if doc and doc.get("status") == "running":
        import strategy_reporter   # a queued record no listener started (an older listener): not a run
        return not strategy_reporter.rerun_queue_stale(doc)
    with _PERF_PENDING_LOCK:
        return name in _PERF_PENDING


_TURN_LEDGER_RE = re.compile(r"[0-9a-f]{16}\.json")   # agent_turn turn_id = os.urandom(8).hex()


def _pid_alive(pid):
    if os.name == "nt":
        import ctypes
        k = ctypes.WinDLL("kernel32")
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.OpenProcess(0x00100000, False, pid)   # SYNCHRONIZE
        if not h:
            return False
        try:
            return k.WaitForSingleObject(h, 0) == 0x102   # WAIT_TIMEOUT = still running
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True   # EPERM: someone else's live process
    return True


def _ledger_turn_running():
    """A chat turn no turn slot shows — the desktop's turns are started by the app, not a bridge: the
    iterate ledger agent_turn writes at every chat turn's start (state/iterate/<turn>.json,
    write_iterate_ledger) whose `pid` (BLAVE_TURN_PID, "<pid>:<stamp>") is still alive. Only ledgers
    younger than AUTO_BT_ITERATE_STALE_S are read; one without a pid cannot be told and does not count."""
    d = os.path.join(WORKSPACE, "state", "iterate")
    try:
        names = [n for n in os.listdir(d) if _TURN_LEDGER_RE.fullmatch(n)]
    except OSError:
        return False
    now = time.time()
    for n in names:
        p = os.path.join(d, n)
        try:
            if now - os.path.getmtime(p) > AUTO_BT_ITERATE_STALE_S:
                continue
            pid = str(atomic_file.load_json(p, encoding="utf-8").get("pid") or "").partition(":")[0]
        except (OSError, ValueError, AttributeError):
            continue
        if pid.isdigit() and int(pid) > 0 and _pid_alive(int(pid)):
            return True
    return False


def _auto_bt_turn_running():
    """A chat turn anywhere on this machine: a bridge's turn slot or a desktop turn's live ledger."""
    return _chat_turn_running() or _ledger_turn_running()


def _data_access_stamp():
    return json.dumps(_data_access_flags(), sort_keys=True)


def _auto_bt_settled(doc, h, now):
    """A record for this hash that keeps the watcher off it: a final failure, a DATA failure still
    backing off, or NO_DATA while the data access it failed under is unchanged."""
    if not doc or doc.get("hash") != h or doc.get("status") != "failed":
        return False
    err = doc.get("err")
    if err in AUTO_BT_FINAL:
        return True
    if err == "DATA":
        nxt = doc.get("next_at")
        return isinstance(nxt, (int, float)) and now < nxt
    if err == "NO_DATA":
        return doc.get("da") == _data_access_stamp()
    return False


def _auto_bt_cycle(not_before):
    """One scan: keep every candidate's record current and run at most one. Returns True when a
    run happened (the caller scans again at once)."""
    if _downtime_pending():
        return False
    funded = _funded_names()
    if funded is None:
        return False
    stale = [n for n in _auto_bt_stale_names() if n not in funded]
    ac, _b = _split_by_type(stale)
    with _AUTO_BT_MU:
        front = [n for n in _AUTO_BT_FRONT if n in ac]
        _AUTO_BT_FRONT[:] = front

    def mtime(n):
        try:
            return os.stat(os.path.join(WORKSPACE, "strategies", n, "strategy.py")).st_mtime
        except OSError:
            return 0.0
    order = front + sorted((n for n in ac if n not in front), key=mtime, reverse=True)
    now, turn = time.time(), _auto_bt_turn_running()
    pick = None
    for name in order:
        h = _raw_hash_of(name)
        if not h:
            continue
        prev, _AUTO_BT_PREV[name] = _AUTO_BT_PREV.get(name), h
        doc = _auto_bt_read(name)
        first = name in front
        if not first and _auto_bt_settled(doc, h, now):
            continue
        want = "waiting" if turn else "queued"
        # a failed record whose retry is due stays as it reads (稍後自動再跑) until the run starts
        if not doc or doc.get("hash") != h or doc.get("status") in ("queued", "waiting") and doc.get("status") != want:
            _auto_bt_write(name, want, h, doc)
        if pick or turn or _AUTO_BT_SWEEP.is_set():
            continue
        quiet = prev == h and now - mtime(name) >= AUTO_BT_QUIET_S
        if not first and (not quiet or now < not_before):
            continue
        if _iterating(name) or _auto_bt_busy(name):
            continue
        pick = (name, h)
    for gone in set(_AUTO_BT_PREV) - set(order):
        del _AUTO_BT_PREV[gone]
        _auto_bt_drop(gone)   # no longer a candidate (backtested by the agent, reverted, funded): its record is moot
    if not pick:
        return False
    with _AUTO_BT_MU:
        if pick[0] in _AUTO_BT_FRONT:
            _AUTO_BT_FRONT.remove(pick[0])
    _auto_bt_one(*pick)
    return True


def _auto_bt_one(name, h):
    """Run `name` at hash `h` once and settle its record."""
    with _PERF_PENDING_LOCK:
        if name in _PERF_PENDING:
            return
        _PERF_PENDING.add(name)
    sdir = os.path.join(WORKSPACE, "strategies", name)
    code, why = None, None
    try:
        _STATS_REFRESH_LOCK.acquire_shared(name, refresh_capacity.estimate_mb(sdir))
        try:
            doc = _auto_bt_read(name)
            # the wait for a slot can be long: judge again what may have changed meanwhile
            if _raw_hash_of(name) != h or _AUTO_BT_SWEEP.is_set():
                return
            if _auto_bt_turn_running():
                _auto_bt_write(name, "waiting", h, doc)
                return
            if _iterating(name) or _backtest_lock_held(name):
                return
            _auto_bt_write(name, "running", h, doc)
            with _AUTO_BT_MU:
                _AUTO_BT_RUNNING.add(name)
            try:
                code, why = _auto_bt_run(name, h)
            finally:
                with _AUTO_BT_MU:
                    _AUTO_BT_RUNNING.discard(name)
        finally:
            _STATS_REFRESH_LOCK.release_shared(name)
        _auto_bt_settle(name, h, code, why, doc)
    except Exception as e:
        _log(f"auto re-backtest of {name} failed: {type(e).__name__}: {e}")
        _auto_bt_write(name, "failed", h, _auto_bt_read(name), err="EXIT")
    finally:
        with _PERF_PENDING_LOCK:
            _PERF_PENDING.discard(name)
    _push(_ON_APPLIED, "auto re-backtest")


def _auto_bt_run(name, h):
    """The quiet backtest of the file as it is, low priority, killed when a chat turn starts.
    (code, why): code None = success (a new version is current); otherwise one of AUTO_BT_ERRS
    or the non-final SUPERSEDED / BUSY / YIELD / SWEEP / KILLED."""
    script = os.path.join("strategies", name, "strategy.py")
    verdict = os.path.join("strategies", name, "versions", AUTO_BT_VERDICT)
    vpath = os.path.join(WORKSPACE, verdict)
    try:
        os.remove(vpath)
    except FileNotFoundError:
        pass
    env = _strategy_subprocess_env("backtest", BLAVE_QUIET="1", BLAVE_EXPECT_CODE_HASH=h, PYTHONPATH=WORKSPACE,
                                   BLAVE_LOOKAHEAD_VERDICT=verdict)
    before = _stats_sig(name)
    stopped = {}

    def cancel():
        if time.monotonic() - _AUTO_BT_GONE.get(name, -AUTO_BT_GONE_S) < AUTO_BT_GONE_S:
            stopped["why"] = "SUPERSEDED"
        elif _AUTO_BT_SWEEP.is_set():
            stopped["why"] = "SWEEP"
        elif _auto_bt_turn_running():
            stopped["why"] = "YIELD"
        return bool(stopped)
    sdir = os.path.join(WORKSPACE, "strategies", name)
    try:
        rc, out, err, seconds, peak = _run_measured(
            name, [_workspace_python(), script], env, RESTORE_RERUN_TIMEOUT_S, low=True, cancel=cancel,
            on_start=lambda pid: _auto_bt_write(name, "running", h, _auto_bt_read(name), child=pid))
    except _RunCancelled:
        return stopped.get("why", "YIELD"), None
    refresh_capacity.write_cost(sdir, peak, seconds if rc == 0 else None)
    if rc is None:
        return "TIMEOUT", None
    if rc == 0:
        after = _stats_sig(name)
        if after is None:
            return "EXIT", None
        if after == before:
            # the runner discards a run whose file changed under it; the same file exiting 0 without
            # writing stats (a run() never reached, an exception swallowed) is that code's failure
            return ("SUPERSEDED", None) if _raw_hash_of(name) != h else ("EXIT", None)
        import strategy_reporter
        return ("MINT_FAILED", None) if strategy_reporter.backtest_stale(name) else (None, None)
    try:
        v = atomic_file.load_json(vpath, encoding="utf-8")
    except (OSError, ValueError):
        v = None
    text = (out or "") + "\n" + (err or "")
    return _auto_bt_classify(rc, text, v if isinstance(v, dict) else None,
                             env.get("BLAVE_DATA_ACCESS_WHY") or "unknown")


def _auto_bt_classify(rc, text, verdict, data_why):
    """A failed run's reason: the runner's verdict file first (pass / skip / partial are written
    too, so only a refusal counts), then its words."""
    if verdict and verdict.get("verdict") == "fail":
        return "LOOKAHEAD", None
    if verdict and verdict.get("verdict") == "guard_refused":
        return _AUTO_BT_GUARDS.get(verdict.get("guard"), "REFUSED"), None
    if "is already running" in text:
        return "BUSY", None
    if "Backtest refused" in text:
        return "REFUSED", None
    if "the weight vector was zero on every bar" in text:
        return "NO_TRADES", None
    if "DataAccessError" in text:
        return "NO_DATA", data_why
    if any(m in text for m in _RERUN_DATA_MARKS):
        return "DATA", None
    if rc == -9 or (hasattr(signal, "SIGKILL") and rc == -signal.SIGKILL):
        return "KILLED", None   # the OOM killer takes this child first (refresh_capacity.demote_oom)
    return "EXIT", None


def _auto_bt_settle(name, h, code, why, doc):
    if code is None:
        _auto_bt_drop(name)
        try:
            n = atomic_file.load_json(_versions_path(name, "index.json"), encoding="utf-8").get("current")
        except (OSError, ValueError, AttributeError):
            n = None
        if isinstance(n, int) and not isinstance(n, bool):
            _record_version_event(name, n, None, False, kind="auto_backtest")
        return
    if code == "SUPERSEDED":
        _auto_bt_drop(name)   # the file changed under the run: the next scan starts over on the new hash
        return
    if code == "SWEEP":
        # a report schedule denser than this backtest's run time would kill it forever: counted, final at the cap
        n = ((doc or {}).get("sweeps") or 0) if (doc or {}).get("hash") == h else 0
        n = (n if isinstance(n, int) and not isinstance(n, bool) else 0) + 1
        if n >= AUTO_BT_SWEEP_MAX:
            _auto_bt_write(name, "failed", h, doc, err="TIMEOUT", sweeps=n)
        else:
            _auto_bt_write(name, "queued", h, doc, sweeps=n)
        return
    if code == "BUSY":
        _auto_bt_write(name, "queued", h, doc)
        return
    if code == "YIELD":
        _auto_bt_write(name, "waiting", h, doc)
        return
    if code in ("DATA", "KILLED", "NO_TRADES"):
        tries = ((doc or {}).get("tries") or 0) if (doc or {}).get("hash") == h else 0
        tries = (tries if isinstance(tries, int) and not isinstance(tries, bool) else 0) + 1
        if code == "NO_TRADES" and tries >= AUTO_BT_NO_TRADES_FINAL:
            final = "NO_TRADES"
        elif tries > len(AUTO_BT_DATA_BACKOFF_S):
            final = "DATA_STOP"
        else:
            nxt = int(time.time()) + AUTO_BT_DATA_BACKOFF_S[tries - 1]
            _auto_bt_write(name, "failed", h, None, err="DATA", tries=tries, next_at=nxt)
            return
        _auto_bt_write(name, "failed", h, None, err=final, tries=tries)
        return
    if code == "NO_DATA":
        _auto_bt_write(name, "failed", h, doc, err="NO_DATA", why=why, da=_data_access_stamp())
        return
    _auto_bt_write(name, "failed", h, doc, err=code if code in AUTO_BT_ERRS else "EXIT")


def _auto_bt_retry(name):
    """〔再跑一次〕: an unfunded strategy edited since its last successful backtest runs first, its
    retryable failure forgotten. False = not this path (funded, not stale, unreadable config, or a
    refusal no rerun can change) — the caller answers as for any stats_refresh."""
    funded = _funded_names()
    if funded is None or name in funded or name not in _auto_bt_stale_names():
        return False
    h = _raw_hash_of(name)
    doc = _auto_bt_read(name)
    if not h:
        return False
    if doc and doc.get("hash") == h and doc.get("status") == "failed" and doc.get("err") not in AUTO_BT_RETRYABLE:
        return False
    with _AUTO_BT_MU:
        if name in _AUTO_BT_RUNNING:
            return True   # already running this hash: the button's answer is that run
        if name not in _AUTO_BT_FRONT:
            _AUTO_BT_FRONT.insert(0, name)
    _auto_bt_write(name, "queued", h, None)
    _AUTO_BT_WAKE.set()
    return True


def _auto_bt_wait_stopped(limit_s, name=None):
    """Block until no automatic re-backtest (of `name`, or any) runs — its cancel sees
    _AUTO_BT_SWEEP / _AUTO_BT_GONE within a poll."""
    end = time.monotonic() + limit_s
    while time.monotonic() < end:
        with _AUTO_BT_MU:
            if not _AUTO_BT_RUNNING if name is None else name not in _AUTO_BT_RUNNING:
                return True
        time.sleep(0.2)
    return False


def _auto_bt_first_not_before(now):
    """When the watcher's first ordinary run may start: at once on the desktop; on a cloud box a random
    0–AUTO_BT_FIRST_JITTER_S later, so a runtime update does not start the fleet's backlog at one minute.
    〔再跑一次〕 (the front of the queue) ignores it."""
    import random
    return now + (0 if _local_mode() else random.uniform(0, AUTO_BT_FIRST_JITTER_S))


def _auto_bt_loop():
    """The watcher thread (_scheduler_loop starts it once). Cloud: the first runs wait a random
    0–AUTO_BT_FIRST_JITTER_S after start (records are written meanwhile; 〔再跑一次〕 is not held)."""
    not_before = _auto_bt_first_not_before(time.time())
    while True:
        ran = False
        try:
            ran = _auto_bt_cycle(not_before)
        except Exception as e:
            _log(f"auto re-backtest scan failed: {type(e).__name__}: {e}")
        if not ran:
            _AUTO_BT_WAKE.wait(AUTO_BT_SCAN_S)
            _AUTO_BT_WAKE.clear()


def _auto_bt_child_alive(name, pid):
    """`pid` is still this strategy's automatic re-backtest (same identity rule as _rerun_pid_alive:
    after a reboot or a long gap the pid may belong to anything — only its command line naming this
    strategy's file decides a kill)."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    cmd = _pid_cmdline(pid).replace("\\", "/")
    return f"strategies/{name}/strategy.py" in cmd


def _auto_bt_stop_orphan(name, pid, wait_s=10):
    """The run a previous listener started outlives it (its own session: a timeout and a turn's
    yield died with that listener). Killed — tree and all — and waited for, so the backtest lock is
    free before this listener's watcher can start the same strategy a second time."""
    if not _auto_bt_child_alive(name, pid):
        return False
    _kill_tree(pid)
    end = time.monotonic() + wait_s
    while time.monotonic() < end and _auto_bt_child_alive(name, pid):
        time.sleep(0.1)
    _log(f"auto re-backtest of {name}: stopped the run a previous listener left (pid {pid})")
    return True


def _resume_auto_backtest():
    """At listener start: a `running` record was left by a process that is gone. Its child (`child`,
    recorded at spawn) may still be running — stopped first (_auto_bt_stop_orphan), never left to run
    beside a new one — and queued again (the restart cut it short, the page must not read 中途出錯).
    No live child = the run died with that listener: failed EXIT, as _resume_perf_refresh does
    (〔再跑一次〕 clears it). Queued again is counted per hash (`restarts`, like the sweep's `sweeps`):
    the AUTO_BT_RESTART_MAX-th stop is final EXIT, so a run that keeps taking its listener down (OOM)
    is not restarted forever. Must run before the watcher starts (run(), local_daemon)."""
    sdir = os.path.join(WORKSPACE, "strategies")
    try:
        names = sorted(os.listdir(sdir))
    except OSError:
        return
    for name in names:
        if not _STATS_REFRESH_NAME_RE.fullmatch(name):
            continue
        doc = _auto_bt_read(name)
        if doc and doc.get("status") == "running":
            stopped = False
            try:
                stopped = _auto_bt_stop_orphan(name, doc.get("child"))
            except Exception as e:
                _log(f"auto re-backtest orphan of {name} not stopped: {type(e).__name__}")
            doc.pop("child", None)
            if stopped:
                # its run was fine until this listener stopped it: not the code's failure, queued again
                n = doc.get("restarts") or 0
                n = (n if isinstance(n, int) and not isinstance(n, bool) else 0) + 1
                if n >= AUTO_BT_RESTART_MAX:
                    _auto_bt_write(name, "failed", doc["hash"], doc, err="EXIT", restarts=n)
                else:
                    _auto_bt_write(name, "queued", doc["hash"], doc, restarts=n)
            else:
                _auto_bt_write(name, "failed", doc["hash"], doc, err="EXIT")


# ── 用戶常駐規則(web 的「Agent 常駐規則」面板)────────────────────────────────
# 同一個檔 agent_turn.preferences_rule() 每輪整份注進 system prompt,agent 自己在
# 對話裡也會改它。web 送的是結構(規則陣列)而不是整份 markdown:組行、剝鷹架、
# 原子換檔這三件事只有一份實作,就在這裡,web 送什麼都寫不出非條列的東西。
# 並發:agent 可能在同一秒改這個檔。last-write-wins,不加鎖——衝突窗只有幾秒、
# 後果可復原(使用者看得到機器上的最新內容、可以再改一次),而加鎖要在機器端
# 引進一個狀態機。
PREFERENCES_PATH = os.path.join(WORKSPACE_STATE, "preferences.md")
# 傳輸健全性的天花板,不是介面講的 10 條 × 150 字(那組數字住在 web 的新增/編輯
# 閘門)。這條指令是整檔 replace:機器端擋掉 11 條,等於 agent 自己寫超過 10 條之後
# 使用者連刪都刪不掉,而「先刪掉幾條」正是超限態唯一的復原路徑。同 api 端
# (agent_command.PREFS_RULES_CEILING)的兩個值,複製不 import——不同機器上的
# 不同 process,沒有共用模組可 import。
PREFS_RULES_CEILING = 100
PREFS_RULE_CHARS_CEILING = 1000


def _cmd_preferences_set(args):
    """整檔 replace:{"rules": [...]} → `- ` 條列寫回 state/preferences.md。

    回傳真正落檔的那份陣列(被剝掉的行不在內),web 拿 ack 的 result 當真值,秒級
    收 spinner,不必等下一次 strategies report。

    api(agent_command._preferences_args_error)已經驗過一輪,這裡照樣再驗一次:
    這個檔每輪整份進 system prompt,信任邊界在機器上,不在對面。"""
    # session_store 是同 runtime 目錄的手足;延後 import(同 _report_runner_mod
    # 的兩行),壞掉的手足不該在 listener import 期就把 halt/close_all 拖下水。
    import importlib
    scaffold_re = importlib.import_module(
        (__package__ + "." if __package__ else "") + "session_store").SCAFFOLD_RE

    rules = args.get("rules")
    if not isinstance(rules, list):
        raise ValueError("rules must be a list")
    if len(rules) > PREFS_RULES_CEILING:
        raise ValueError(f"at most {PREFS_RULES_CEILING} rules")
    clean = []
    for rule in rules:
        if not isinstance(rule, str):
            raise ValueError("each rule must be a string")
        # 一條規則 = 檔案裡的一行。夾帶換行的話第二行會以任意內容落進
        # preferences.md,而下面的鷹架檢查是 match(只看行首),擋不到它。
        if "\n" in rule or "\r" in rule:
            raise ValueError("a rule must be a single line")
        rule = rule.strip()
        if not 1 <= len(rule) <= PREFS_RULE_CHARS_CEILING:
            raise ValueError(f"each rule must be 1–{PREFS_RULE_CHARS_CEILING} characters")
        # agent_turn.preferences_rule() 讀這個檔時走的同一道防線:夾帶鷹架標記的行
        # 進了 system prompt 會偽造假對話區塊。那邊是讀時剝、這邊是寫時擋,兩道都要
        # ——寫時擋掉,檔案裡才不會留下一條使用者看得到、卻永遠不生效的規則。
        if scaffold_re.match(rule) or rule.startswith("<<<"):
            continue
        clean.append(rule)
    # 空陣列合法:那是「把最後一條也刪掉」。preferences_rule() 讀到空檔會說
    # 「目前沒有任何常駐偏好」,不會壞。
    _write_text_atomic(PREFERENCES_PATH, "".join(f"- {r}\n" for r in clean))
    return {"rules": clean}


def _cmd_reply_lang_set(args):
    """{"lang": code, "custom"?: text} → state/reply_lang。三態:`lang` 七碼之一;
    `custom` 非空(此時 `lang` 必須是 "")→ 落檔 `custom:<text>`;兩者皆空 = 清除設定
    (刪檔)= 自動,回到 ui_lang / 訊息啟發式。回傳 {"lang", "custom"} = 實際落檔的值。

    `if_unset: true`(舊 web 的自動帶入才送,前端已不再送、留相容):已有有效設定就不寫,
    ack 回現有值。

    api(agent_command._reply_lang_args_error)驗過一輪,這裡照樣再驗:這個值決定
    每一輪的語言錨,信任邊界在機器上。custom 的清洗只有 strategy_reporter 那一份;
    清洗後剛好是七碼之一(例如 "ZH")就當成那個碼寫入。"""
    import strategy_reporter  # same runtime dir; 白名單、路徑、清洗只有一份
    lang = args.get("lang")
    if not isinstance(lang, str) or (lang and lang not in strategy_reporter.REPLY_LANGS):
        raise ValueError("lang must be one of %s or \"\"" % "/".join(strategy_reporter.REPLY_LANGS))
    custom = args.get("custom", "")
    if not isinstance(custom, str):
        raise ValueError("custom must be a string")
    if custom and lang:
        raise ValueError("lang and custom are mutually exclusive")
    clean = ""
    if custom:
        lang, clean = strategy_reporter.parse_reply_lang_custom(custom)
        if not (lang or clean):
            raise ValueError("custom must be 1-%d printable characters on one line, without < or >"
                             % strategy_reporter.REPLY_LANG_CUSTOM_MAX)
    if_unset = args.get("if_unset", False)
    if not isinstance(if_unset, bool):
        raise ValueError("if_unset must be a boolean")
    if if_unset:
        existing_lang, existing_custom = strategy_reporter.read_reply_lang_setting()
        if existing_lang or existing_custom:
            return {"lang": existing_lang, "custom": existing_custom}
    if lang:
        _write_text_atomic(strategy_reporter.REPLY_LANG_PATH, lang + "\n")
    elif clean:
        _write_text_atomic(strategy_reporter.REPLY_LANG_PATH,
                           strategy_reporter.REPLY_LANG_CUSTOM_PREFIX + clean + "\n")
    else:
        try:
            os.remove(strategy_reporter.REPLY_LANG_PATH)
        except FileNotFoundError:
            pass
    return {"lang": lang, "custom": clean}


def _cmd_tz_set(args):
    """{"tz": <IANA>, "if_unset"?: bool} → state/timezone, one line (contract §2b).
    The web sends the browser's own zone on page load, so which wall clock a scheduled
    report runs on never depends on the agent working a conversion out. `if_unset`
    keeps an existing valid setting and acks that instead: a trip abroad or one page
    load on a borrowed laptop must not shift every schedule already registered.

    Re-validated here although the api validated it (agent_command._tz_args_error):
    this value decides when things run on this machine, and the trust boundary is on
    the machine. ack = the value now in effect."""
    import strategy_reporter  # same runtime dir; the path and the read live there
    tz = args.get("tz")
    if not isinstance(tz, str) or not 1 <= len(tz.strip()) <= strategy_reporter.TZ_MAX:
        raise ValueError(
            f"tz must be an IANA time zone of 1-{strategy_reporter.TZ_MAX} characters")
    tz = tz.strip()
    try:
        ZoneInfo(tz)
    except (KeyError, ValueError):
        raise ValueError(f"tz {tz!r} is not a known time zone")
    if_unset = args.get("if_unset", False)
    if not isinstance(if_unset, bool):
        raise ValueError("if_unset must be a boolean")
    if if_unset:
        existing = strategy_reporter.read_timezone()
        if existing:
            return {"tz": existing}
    _write_text_atomic(strategy_reporter.TIMEZONE_PATH, tz + "\n")
    return {"tz": tz}


_PAIR_GEN_RE = re.compile(r"[0-9a-f]{8,32}")


def _cmd_telegram_reset(args):
    """Web unlinked or re-linked Telegram (platform-queued by the api's
    /openclaw/agent/telegram POST/DELETE, never by the web directly). `gen` is the
    api's pairing generation; the reporter echoes it back so the api can tell a
    report built before this reset from one built after."""
    gen = args.get("gen")
    if not isinstance(gen, str) or not _PAIR_GEN_RE.fullmatch(gen):
        raise ValueError("bad gen")
    return telegram_pairing.reset(gen)


def _cmd_workspace_update(args, cmd_id):
    """更新雲端主機(runtime/ws_update.py):驗證、單飛、ack 前寫 applying、起獨立子行程;結果走報告的
    workspace_update。子行程結束時推一次報告,不必等 2 分鐘的 timer。"""
    return ws_update.start(args, WORKSPACE, _local_mode(), cmd_id, _pid_cmdline_or_none, _child_kw,
                           lambda: _push(_ON_PROGRESS, "workspace update"))


HANDLERS = {
    "halt": _cmd_halt,
    "resume": _cmd_resume,
    "resume_wait": _cmd_resume_wait,
    "downtime_hold": _cmd_downtime_hold,
    "close_all": _cmd_close_all,
    "amounts": _cmd_amounts,
    "execution": _cmd_execution,
    "credentials": _cmd_credentials,
    "credentials_remove": _cmd_credentials_remove,
    "close_then_unbind": _cmd_close_then_unbind,
    "retest_accounts": _cmd_retest_accounts,
    "restart_reconciler": _cmd_restart_reconciler,
    "delete_strategy": _cmd_delete_strategy,
    "manage_optimize": _cmd_manage_optimize,
    "manage_backtest": _cmd_manage_backtest,
    "manage_cancel": _cmd_manage_cancel,
    "report_pause": _cmd_report_pause,
    "report_resume": _cmd_report_resume,
    "report_run_now": _cmd_report_run_now,
    "report_delete": _cmd_report_delete,
    "report_edit_pending": _cmd_report_edit_pending,
    "preferences_set": _cmd_preferences_set,
    "reply_lang_set": _cmd_reply_lang_set,
    "tz_set": _cmd_tz_set,
    "telegram_reset": _cmd_telegram_reset,
    "book_account_confirm": _cmd_book_account_confirm,
    "version_restore": _cmd_version_restore,
    "rename_strategy": _cmd_rename_strategy,
    "stats_refresh": _cmd_stats_refresh,
    "signal_preview": _cmd_signal_preview,
    "strategy_import": _cmd_strategy_import,
    "strategy_export": lambda args: _cmd_strategy_export(args, None),
    "workspace_update": lambda args: _cmd_workspace_update(args, None),
    "account_rename": _cmd_account_rename,
    # Hyperliquid connect (runtime/hyperliquid_connect.py): queued only by the api's connect entry
    "hyperliquid_keygen": lambda args: hyperliquid_connect.keygen(args, None),
    "hyperliquid_confirm_now": hyperliquid_connect.confirm_now,
    # the desktop's own (local_daemon.LOCAL_ONLY, shell MAIN_ONLY_COMMANDS): keygen, status, stored, secrets
    "hyperliquid_local": hyperliquid_connect.local_dispatch,
}
# 群益 cloud connect (runtime/capital_connect.py): long steps come back as Deferred
HANDLERS.update({
    name: (lambda args, _n=name: capital_connect.dispatch(
        _n, args, Deferred, lambda: _push(_ON_PROGRESS, "capital connect"), _local_mode()))
    for name in capital_connect.COMMANDS
})
# 統一期貨 cloud connect (runtime/president_connect.py): same shape
HANDLERS.update({
    name: (lambda args, _n=name: president_connect.dispatch(
        _n, args, Deferred, lambda: _push(_ON_PROGRESS, "president connect"), _local_mode()))
    for name in president_connect.COMMANDS
})
# 統一期貨 on the desktop app: one command only the app's main process sends
# (local_daemon.LOCAL_ONLY — never in the api's list); refused off the desktop
HANDLERS["president_local"] = lambda args: president_connect.local_dispatch(
    args, Deferred, lambda: _push(_ON_PROGRESS, "president connect"))
# 群益 on the desktop app (runtime/capital_local.py): same shape as president_local
HANDLERS["capital_local"] = lambda args: capital_local.local_dispatch(
    args, Deferred, lambda: _push(_ON_PROGRESS, "capital local"))
# 達錢 TOUCHANCE on the desktop app (runtime/touchance_local.py): quotes only, Windows only
HANDLERS["touchance_local"] = lambda args: touchance_local.local_dispatch(
    args, Deferred, lambda: _push(_ON_PROGRESS, "touchance local"))
# 永豐 on the desktop app (runtime/sinopac_local.py): the credential handover (bind, secrets)
HANDLERS["sinopac_local"] = lambda args: sinopac_local.local_dispatch(
    args, Deferred, lambda: _push(_ON_PROGRESS, "sinopac local"))
# 富邦 on the desktop app (runtime/fubon_local.py): the credential handover and its connect steps; no cloud side
HANDLERS["fubon_local"] = lambda args: fubon_local.local_dispatch(
    args, Deferred, lambda: _push(_ON_PROGRESS, "fubon local"))
# 永豐期貨 cloud connect (runtime/sinopac_connect.py): same shape as 統一's
HANDLERS.update({
    name: (lambda args, _n=name: sinopac_connect.dispatch(
        _n, args, Deferred, lambda: _push(_ON_PROGRESS, "sinopac connect"), _local_mode()))
    for name in sinopac_connect.COMMANDS
})
# 團隊主機的平台指令(runtime/team_host):進團隊模式、建立者強制放開部署鎖
HANDLERS.update(team_host.handlers(WORKSPACE_STATE))


def dispatch(command):
    """Run one command. Returns a short label for the log; raises on failure."""
    cmd = command.get("cmd")
    fn = HANDLERS.get(cmd)
    if not fn:
        raise ValueError(f"unknown command {cmd!r}")
    args = command.get("args") if isinstance(command.get("args"), dict) else {}
    # close_all imports lib.guard AND writes state/HALT — both resolve relative
    # to the workspace. Outside _in_workspace a fresh listener ImportErrors
    # (panic button dead) or writes HALT into the bridge's cwd (halt silently
    # ineffective) — measured in audit, P0. credentials_remove is in the list
    # for its unbind-halt (audit H2: outside it, that halt was inert — either
    # a swallowed ImportError or a HALT file in the wrong cwd); credentials for
    # the same reason (its rebind-eviction halt).
    # 雲端主機正在更新(按鈕那條的 job,或對話那條的 apply 拿著鎖):換檔途中不啟動下單。帶 strategies 的
    # resume 也擋;暫停、平倉、停機暫停不擋(spec cloud-workspace-update-command-0160 §2.8-3)
    if cmd in ("resume", "resume_wait", "restart_reconciler") and not _local_mode() \
            and ws_update.running(WORKSPACE, _pid_cmdline_or_none):
        raise RuntimeError(ws_update.ERR_UPDATE_RUNNING)
    if cmd in ("resume", "resume_wait") and args.get("strategies") is None:
        m = _read_unbind_marker()
        # an account's close-then-unbind holds only that account (its own pause, which a whole-machine
        # start leaves on; _resume_accounts refuses it by name)
        if m and not m.get("held") and not m.get("account"):
            # 平倉後解除進行中:解除暫停會讓 flatten 結束時 kick 的那一輪照策略把部位開回來,
            # 接著金鑰被刪、部位沒人管——這個指令要防的正是這個。HALT 原樣留著
            raise RuntimeError("close_then_unbind is closing positions — resume once it finishes or stops")
    if cmd in ("halt", "resume", "resume_wait", "downtime_hold", "close_all", "close_then_unbind",
               "credentials_remove", "book_account_confirm", "account_rename"):
        result = _in_workspace(fn, args)
    elif cmd == "credentials":
        # the channel flag: an account is added or an added one's keys replaced only from here (spec
        # §3.6) — lib/venue.bind calls _cmd_credentials directly and gets the original account at most
        result = _in_workspace(fn, args, _channel=True)
    elif cmd == "strategy_export":  # the staging slot is keyed by this command's id
        result = _cmd_strategy_export(args, command.get("id"))
    elif cmd == "workspace_update":
        result = _cmd_workspace_update(args, command.get("id"))
    elif cmd == "hyperliquid_keygen":  # its final result goes back later on this command's id
        result = hyperliquid_connect.keygen(args, command.get("id"))
    else:
        result = fn(args)
    # a start held for an unanswered account question changed nothing: the
    # restart-stop record and a stopped reconciler stay as they are
    # an account's start (`accounts`) restarts nothing: the watchdog runs every account's reconciler, and a
    # unit restart would cut the other accounts' orders in flight
    if cmd in ("resume", "resume_wait") and args.get("strategies") is None and args.get("accounts") is None \
            and not str(result).startswith("held:"):
        if os.path.exists(RESTART_STOP_PATH):
            result = f"{result}; {_start_after_restart_stop()}"
            _mark_all_started()
        elif not _local_mode():
            # the local app supervises its own reconciler and sends its own follow-up
            result = f"{result}; {_ensure_reconciler_running()}"
            _mark_all_started()
    elif cmd in ("resume", "resume_wait") and args.get("alone") is True and not str(result).startswith("held:"):
        started = _start_program(args["accounts"][0])
        # a desktop program that is held: the daemon's own words alone, the shape the app reads (trHeldPartial)
        result = started if "; held: " in started else f"{result}; {started}"
    return result


def poll_once():
    req = urllib.request.Request(
        API_BASE + "/poll", headers={"x-api-key": f"proxy-{PROXY_TOKEN}"}
    )
    with urllib.request.urlopen(req, timeout=POLL_TIMEOUT) as resp:
        body = json.loads(resp.read().decode()) or {}
    # The parallel-turn cap rides on every poll response (api agent_command.turn_limits);
    # both bridges read the file it lands in. Absent on an older api → nothing written.
    turn_slots.write_limits(body.get("turn_limits"))
    return body.get("command")


def _send_ack(cmd_id, cmd, ok, result=None, error=None):
    """Fire this the instant dispatch() returns — a small, independent POST that
    answers "did the machine run this command", seconds before on_applied()'s
    full portfolio report can answer "has real exchange state converged" (that
    one needs exchange calls + a workspace scan). Meant to be called on its own
    daemon thread (see run() below) so a slow/dead network here never blocks the
    poll loop; never queued against report_inflight — that flag protects the
    heavy report, not this.

    ok=True only means dispatch() didn't raise for this id — for close_all this
    is "flatten started", not "positions are flat". Best-effort: a failed ack
    send is logged and dropped, never retried (the caller falls back to the next
    portfolio report either way)."""
    payload = {"id": cmd_id, "cmd": cmd, "ok": ok}
    if ok:
        payload["result"] = result
    else:
        payload["error"] = error
    payload.update(team_host.ack_extra(cmd_id))  # 團隊主機存檔後的 team_config_version;單人主機 {}
    try:
        req = urllib.request.Request(
            API_BASE + "/ack",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "x-api-key": f"proxy-{PROXY_TOKEN}"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception as e:
        _log(f"ack send failed: {type(e).__name__}")


def _run_deferred(cid, cmd, deferred):
    try:
        result = deferred.fn()
        _log(f"{cmd} {cid} ok: {result}")
        if cid != "?":
            _send_ack(cid, cmd, True, result, None)
    except Exception as e:
        err_str = f"{type(e).__name__}: {e}"
        _log(f"{cmd} {cid} FAILED: {err_str}")
        if cid != "?":
            _send_ack(cid, cmd, False, None, err_str)
    finally:
        deferred.cleanup()
    # the loop skips its post-command push for a Deferred — this is that
    # push. Portfolio only: the one deferred job (optimize) changes
    # proposal.json and nothing the strategy list shows.
    _push(_ON_PROGRESS, "deferred result")


_dispatch_plain = dispatch


def dispatch(command):  # noqa: F811  團隊主機的外層(runtime/team_host);單人主機原樣交給 _dispatch_plain
    return team_host.dispatch(command, _dispatch_plain, WORKSPACE_STATE)


def run(on_applied=None, on_progress=None):
    """Poll-execute-report forever. `on_applied` pushes a fresh portfolio report
    so the page confirms from real machine state rather than from its own POST
    having returned 200; `on_progress` is the portfolio-only push the
    backtest watcher uses every 10s (see _ON_PROGRESS)."""
    if not PROXY_TOKEN:
        _log("BLAVE_PROXY_TOKEN not set; command listener disabled")
        return
    _log("started")
    atomic_file.sweep_runtime_temps(WORKSPACE, os.environ.get("BLAVE_AGENT_STATE") or os.path.join(os.path.dirname(WORKSPACE), "state"))
    capital_connect.sweep_same_id_stage()
    try:
        _machine_restart_check()
    except Exception as e:
        _log(f"machine restart check failed: {type(e).__name__}: {e}")
    global _ON_APPLIED, _ON_PROGRESS
    _ON_APPLIED = on_applied
    _ON_PROGRESS = on_progress
    _resume_mgmt_watch()
    _resume_restore_watch()
    _resume_transfer_watch()
    _resume_perf_refresh()
    _resume_auto_backtest()
    try:
        ws_update.resume_watch(WORKSPACE, _pid_cmdline_or_none, lambda: _push(_ON_PROGRESS, "workspace update"))
    except Exception as e:
        _log(f"workspace update resume failed: {type(e).__name__}: {e}")

    # Type A/C strategy scheduling — its own daemon thread, independent of the
    # poll loop below (see the "Type A/C in-process scheduler" section).
    threading.Thread(target=_scheduler_loop, daemon=True, name="strategy-scheduler").start()
    # Hyperliquid connect: pending keys confirmed off this loop, picked up again after a restart
    hyperliquid_connect.start()

    # Reporting is several HTTP POSTs (15s timeout each) plus a full workspace
    # scan — a degraded network stacks that to ~45s. This loop is the panic path
    # (halt → close_all), and a stop that queues behind a report is not a stop:
    # the whole push, delayed repush included, runs off-loop on its own daemon
    # thread. Single-flight + dirty flag: a command landing mid-push marks
    # report_dirty instead of spawning a racing thread, and the report thread
    # runs another push+repush round before it exits — so no command's effect
    # waits on the 2-minute timer. The loop thread sets inflight/dirty, the
    # report thread clears them; report_lock covers the check-then-set on
    # both sides so a dirty mark can't slip in between the final dirty check
    # and inflight.clear().
    report_inflight = threading.Event()
    report_dirty = threading.Event()
    report_lock = threading.Lock()

    def _report():
        try:
            while True:
                try:
                    on_applied()
                except Exception as e:
                    _log(f"post-command report failed: {type(e).__name__}")
                # 二次回報:指令的下游效果(reconcile 快照、account 讀數)要幾秒才
                # 落地,只推一次會讓頁面等到 2 分鐘 timer 才看到「實際」更新
                time.sleep(8)
                try:
                    on_applied()
                except Exception as e2:
                    _log(f"delayed report failed: {type(e2).__name__}")
                with report_lock:
                    if not report_dirty.is_set():
                        report_inflight.clear()
                        return
                    report_dirty.clear()
        except Exception:
            with report_lock:
                report_inflight.clear()
            raise

    while True:
        _beat()
        try:
            unbind_after_close_tick()
        except Exception as e:
            _log(f"close_then_unbind tick failed: {type(e).__name__}: {e}")
        try:
            command = poll_once()
        except Exception as e:
            _log(f"poll failed: {type(e).__name__}")
            time.sleep(BACKOFF_S)
            continue
        if not command:
            continue
        cid = command.get("id", "?")
        try:
            result = dispatch(command)
            if isinstance(result, Deferred):
                # validated + started; the ack (and the report push after it)
                # comes from the worker when the job ends — see Deferred
                _log(f"{command.get('cmd')} {cid} deferred")
                try:
                    threading.Thread(target=_run_deferred,
                                     args=(cid, command.get("cmd"), result),
                                     daemon=True, name="command-deferred").start()
                except RuntimeError as e:
                    result.cleanup()
                    _log(f"{command.get('cmd')} {cid} FAILED: worker thread: {e}")
                    if cid != "?":
                        threading.Thread(
                            target=_send_ack, daemon=True, name="command-ack",
                            args=(cid, command.get("cmd"), False, None,
                                  "RuntimeError: could not start worker — try again"),
                        ).start()
                continue
            _log(f"{command.get('cmd')} {cid} ok: {result}")
            if cid != "?":
                threading.Thread(
                    target=_send_ack, args=(cid, command.get("cmd"), True, result, None),
                    daemon=True, name="command-ack",
                ).start()
        except Exception as e:
            # The message may quote user input but never a payload value —
            # handlers raise with shapes, not contents. Same string goes into
            # the ack's error field — no new exposure, it's already in this log.
            err_str = f"{type(e).__name__}: {e}"
            _log(f"{command.get('cmd')} {cid} FAILED: {err_str}")
            if cid != "?":
                threading.Thread(
                    target=_send_ack, args=(cid, command.get("cmd"), False, None, err_str),
                    daemon=True, name="command-ack",
                ).start()
        if on_applied:
            with report_lock:
                if report_inflight.is_set():
                    report_dirty.set()
                    _log("post-command report in flight — marked dirty, will repush")
                    continue
                report_inflight.set()
            try:
                threading.Thread(target=_report, daemon=True,
                                 name="command-report").start()
            except RuntimeError as e:
                # A stuck inflight would turn every later command into a
                # "marked dirty" log that nothing ever pushes, until restart.
                with report_lock:
                    report_inflight.clear()
                    report_dirty.clear()
                _log(f"post-command report thread failed to start: {e}")
