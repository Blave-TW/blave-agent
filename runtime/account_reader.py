"""Account reader: pull live equity/positions from every connected exchange.

Writes workspace/manager/account.json; portfolio_reporter ships that file to
the backend on its own schedule. The split is deliberate (and is the whole
design): this file EXECUTES agent-written lib/account_{venue}.py code, the
reporter only reads JSON — so a hanging or crashing account module can never
take the portfolio report (halt state, heartbeats, positions) down with it,
and a read failure shows up as data ("error" below) instead of silence.

Runs under the system python3 as the agent user, NOT the runtime venv: the
account modules are agent-written workspace code whose dependencies the agent
installed into its own user-site (same interpreter the strategies run on).

Transport note: REST polling per tick. If a venue ever needs to be more
real-time, replace the writer for that venue with a websocket daemon writing
THE SAME account.json — reporter/backend/web never change.
"""
import contextlib
import hashlib
import importlib
import json
import math
import os
import platform
import re
import signal
import subprocess
import sys
import time

import atomic_file
import events
import secret_imports
import venue_traits  # same runtime dir

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
OUT_PATH = os.path.join(WORKSPACE, "manager", "account.json")
# 出入金流水的機器端狀態:每所的增量游標(上次成功拉取的時點)+ 供上傳的
# rolling window。與 account.json 同目錄、存活過 reboot;新機被 clear 後不存在,
# 首拉走 INITIAL_LOOKBACK。lib.account_*.get_flows(env, since) 回
# [{ts, direction 'in'/'out', currency, amount, txid}],四所合約一致。
FLOW_STATE_PATH = os.path.join(WORKSPACE, "manager", "flow_state.json")
# Durable one-way ratchet: has this venue EVER produced ok:True, across all runs.
# Lets the web tell "never-once-succeeded (still mid manual onboarding, e.g. Capital)"
# apart from "was working, just broke now" — both look like ok:False on their own.
# Never pruned when a venue is unbound (unlike flow_state) — it's a permanent record.
EVER_OK_PATH = os.path.join(WORKSPACE, "manager", "venue_ever_ok.json")
INITIAL_LOOKBACK_S = 2 * 24 * 3600   # 首拉回看:PnL baseline=launch,更早的不在曲線內
FLOW_PULL_INTERVAL_S = 3600          # get_flows 是重呼叫(89 天滑窗多頁),每小時拉一次
REPULL_OVERLAP_S = 2 * 24 * 3600     # 每次往前多拉 2 天,接住晚結算的 deposit(status 6)
SHIP_WINDOW_S = 35 * 24 * 3600       # rolling window 只留近 35 天,平台 txid dedup 自癒漏送
MAX_SHIP_FLOWS = 200                 # 單所上傳上限,擋 account.json 膨脹
# Which exchange account each reading is of (spec equity-account-swap): {account: {id, fp, read_at, since,
# asked_fp, asked_at}}. `since` ships as venues[].account_since, "this account from then on", so the platform and the
# desktop's curve do not join two accounts into one line. Kept through an unbind. The id never leaves this file: not in
# account.json, not in a log line.
IDENTITY_PATH = os.path.join(WORKSPACE, "state", "account_identity.json")
ID_ASK_SECONDS = 10                  # one round's questions together, each in a child that can be given up on
ID_ASK_EVERY_S = 3600                # a key whose question failed is asked about again after this
_ID_MARK = "blave-account-id:"
_WHO = {}  # this run's {account: who the reading is of}, set in main(): _read_with and _pull_flows look it up

# Same discovery rule as portfolio_reporter.venues(): a venue exists iff
# {PREFIX}_API_KEY is in .env (case-insensitive — sinopac_api_key is lowercase),
# and it is readable iff lib/account_{prefix.lower()}.py ships.
_ENV_KEY_RE = re.compile(r"^\s*([A-Za-z0-9_]+)_API_KEY\s*=", re.IGNORECASE)
_RESERVED_PREFIXES = {"BLAVE"}


def _log(msg):
    """Never log values from .env or API responses — shapes and types only."""
    print(f"[account_reader] {msg}", file=sys.stderr)


def _read_env(path):
    """Minimal .env parse (KEY=VALUE, later wins) — the account modules take
    the same dict shape dotenv_values() returns."""
    env = {}
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return env


def _read_flow_state():
    try:
        data = atomic_file.load_json(FLOW_STATE_PATH)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_flow_state(state):
    try:
        with atomic_file.replacing(FLOW_STATE_PATH) as f:
            json.dump(state, f)
    except OSError as e:
        _log(f"flow_state write failed: {type(e).__name__}")


def _read_ever_ok():
    try:
        data = atomic_file.load_json(EVER_OK_PATH)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_ever_ok(state):
    try:
        with atomic_file.replacing(EVER_OK_PATH) as f:
            json.dump(state, f)
    except OSError as e:
        _log(f"ever_ok write failed: {type(e).__name__}")


def _read_identity():
    """The identity file's doc; None = it is there and cannot be opened now: nothing is decided or written this run."""
    try:
        doc = atomic_file.load_json(IDENTITY_PATH)
        return {a: r for a, r in doc.items() if isinstance(r, dict)} if isinstance(doc, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}
    except OSError as e:
        _log(f"account identity not readable now ({type(e).__name__})")
        return None


def _newer(rec, now):
    """Noted by a run that started after this one (the read a bind kicks beside the timer's)."""
    return 0 < (rec.get("read_at") or 0) - now < RUN_BUDGET_S * 2


def _write_identity(ids, now):
    """True when it landed. A run that started later has the newer word."""
    for acct, rec in (_read_identity() or {}).items():
        if _newer(rec, now):
            ids[acct] = rec
    try:
        os.makedirs(os.path.dirname(IDENTITY_PATH), exist_ok=True)
        with atomic_file.replacing(IDENTITY_PATH) as f:
            json.dump(ids, f)
        return True
    except OSError as e:
        _log(f"account identity write failed: {type(e).__name__}")
        return False


def _key_fp(env, acct):
    """Digest of this account's own keys, only ever compared with the last one in IDENTITY_PATH. None = not known."""
    try:
        try:
            if not ACCOUNTS_READ:
                raise ImportError
            from lib import accounts
            view, rest = accounts.account_env(env, acct), accounts.account_env(env, "")
            own = {k: v for k, v in view.items() if rest.get(k) != v}
        except ImportError:   # a lib from before accounts: one account per venue
            up = acct.upper() + "_"
            own = {k: v for k, v in env.items() if k.upper().startswith(up) and not k.upper().startswith(up + "_A")}
        # *_BOUND_TS: the same key bound again is the same key
        rows = sorted(f"{k.upper()}={v}" for k, v in own.items() if not k.upper().endswith("_BOUND_TS"))
        return hashlib.sha256("\n".join(rows).encode()).hexdigest()
    except Exception as e:
        _log(f"{acct}: key digest failed ({type(e).__name__})")
        return None


def _who(ids, acct, env):
    """`id` = the account this reading is of, None = not known (yet). A TW broker and paper say it from a file on this
    computer, before and after the read (_read_with); any other is the account its key was last seen to open."""
    rec = (ids or {}).get(acct) or {}
    vid = venue_traits.venue_of(acct)
    local = vid == "paper" or venue_traits.has(venue_traits.venue_of(acct), "hand_wired")
    fp = None if local else _key_fp(env, acct)
    return {"id": rec.get("id") if fp and fp == rec.get("fp") else None, "fp": fp, "local": local,
            "last": rec.get("id"), "since": rec.get("since"), "blind": ids is None, "asks": False}


def _local_id(mod, env):
    try:
        return mod.get_account_id(env) or None
    except _VenueTimeout:
        raise
    except Exception:   # no such function, or a snapshot that is not there: not known
        return None


def _note_identity(ids, acct, who, now):
    rec = ids.get(acct) or {}
    since = rec.get("since")
    if rec.get("id") and rec["id"] != who["id"]:
        since = int(rec.get("read_at") or now) + 1
        _log(f"{acct}: another exchange account from here on")
    ids[acct] = {"id": who["id"], "fp": who["fp"], "read_at": now, "since": since}


def _settle_identity(out, ids, views, deadline):
    """After every read, before account.json is written: note whose readings these are, ask about the keys not seen
    before, put account_since on every entry (a failed read's too). Never touches what was read."""
    if ids is None:
        return   # no account_since on the entries: the platform and the desktop keep the last one
    now, ask = out["read_at"], []
    for acct, who in _WHO.items():
        if not out["venues"][acct]["ok"]:
            continue
        rec = ids.get(acct) or {}
        if who["id"]:
            _note_identity(ids, acct, who, now)
        elif who["asks"] and who["fp"] and not (
                rec.get("asked_fp") == who["fp"] and 0 <= now - (rec.get("asked_at") or 0) < ID_ASK_EVERY_S):
            ask.append(acct)
    if ask and (deadline is None or deadline - time.monotonic() >= ID_ASK_SECONDS):
        for acct in ask:
            ids[acct] = dict(ids.get(acct) or {}, asked_fp=_WHO[acct]["fp"], asked_at=now)
        if _write_identity(ids, now):   # stamped first: a question that hangs the run is not asked every minute
            for acct, uid in _ask_identities({a: views[a] for a in ask}).items():
                _WHO[acct]["id"] = uid
                _note_identity(ids, acct, _WHO[acct], now)
    if ids:
        _write_identity(ids, now)
    for acct, entry in out["venues"].items():
        rec = ids.get(acct) or {}
        if not _newer(rec, now):   # else this reading may be of the account before: not to be labelled with the later one's
            entry["account_since"] = rec.get("since")


def _ask_identities(views):
    """{account: id} for those that answered within ID_ASK_SECONDS, all together. A child each, so a venue that hangs
    is given up on (Windows has no SIGALRM); the keys go in on stdin."""
    kids, out = {}, {}
    for acct, view in views.items():
        try:
            p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--account-id"], cwd=WORKSPACE,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            kids[acct] = p
            p.stdin.write(json.dumps({"venue": venue_traits.venue_of(acct), "env": view}).encode() + b"\n")
            p.stdin.close()
        except OSError as e:
            _log(f"{acct}: account id not asked ({type(e).__name__})")
        finally:
            if acct in kids:
                kids[acct].stdin = None   # every child has its question already; communicate() only reads
    until = time.monotonic() + ID_ASK_SECONDS
    for acct, p in kids.items():
        try:
            raw = p.communicate(timeout=max(until - time.monotonic(), 0.1))[0]
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            raw = b""
        line = next((x for x in reversed(raw.decode("utf-8", "replace").splitlines()) if x.startswith(_ID_MARK)), None)
        try:
            uid = json.loads(line[len(_ID_MARK):]) if line else None
        except ValueError:
            uid = None
        if uid:
            out[acct] = uid
        else:
            _log(f"{acct}: account id not read")
    return out


def _answer_account_id():
    """The child of _ask_identities: this file run again, so lib loads the way it does for a read."""
    os.chdir(WORKSPACE)
    secret_imports.install(WORKSPACE)
    req = json.loads(sys.stdin.readline())
    uid = importlib.import_module(f"lib.account_{venue_traits.venue_of(req['venue'])}").get_account_id(req["env"])
    print("\n" + _ID_MARK + json.dumps(str(uid) if uid else None), flush=True)


def _clean_flow(raw):
    """一筆 lib get_flows 回傳的最小驗證+正規化;壞的回 None(不上傳污染平台)。"""
    if not isinstance(raw, dict):
        return None
    direction = raw.get("direction")
    txid = raw.get("txid")
    currency = raw.get("currency")
    try:
        ts = int(raw.get("ts"))
        amount = float(raw.get("amount"))
    except (TypeError, ValueError):
        return None
    if direction not in ("in", "out") or not txid or not currency:
        return None
    if not math.isfinite(amount) or amount <= 0 or ts <= 0:
        return None
    return {"ts": ts, "direction": direction, "currency": str(currency)[:20],
            "amount": amount, "txid": str(txid)[:191]}


def _pull_flows(vid, mod, env, flow_state):
    """拉某所的出入金增量、維護 rolling window,回該所要上傳的 flows list。

    相容防呆:lib 沒有 get_flows(舊版)→ 回 None,account.json 就不放 flows 鍵,
    平台端當「沒送流水」走 fallback。get_flows 拋錯→保留現有 window 不推游標,
    best-effort 不拖垮 equity/positions(同 holdings 慣例)。
    """
    if not hasattr(mod, "get_flows"):
        return None

    now = int(time.time())
    st = flow_state.get(vid) or {}
    cursor = st.get("cursor_ts")
    window = [f for f in (st.get("flows") or []) if isinstance(f, dict)]
    who = _WHO.get(vid) or {}
    if who.get("blind") or (who.get("last") and who.get("id") != who["last"]):
        # maybe another exchange account than the one this window is of: its flows wait until it is known
        return [f for f in window if int(f.get("ts", 0)) >= now - SHIP_WINDOW_S][-MAX_SHIP_FLOWS:]
    floor = who.get("since") or 0   # money that moved before it is not on this account's line

    # 節流:距上次成功拉取不到一小時就不打交易所,只沿用/修剪既有 window
    if isinstance(cursor, (int, float)) and now - cursor < FLOW_PULL_INTERVAL_S:
        window = [f for f in window if int(f.get("ts", 0)) >= now - SHIP_WINDOW_S]
        flow_state[vid] = {"cursor_ts": cursor, "flows": window[-MAX_SHIP_FLOWS:]}
        return window[-MAX_SHIP_FLOWS:]

    since = int(cursor - REPULL_OVERLAP_S) if isinstance(cursor, (int, float)) \
        else now - INITIAL_LOOKBACK_S
    try:
        fetched = mod.get_flows(env, max(since, floor, 0))
    except Exception as e:
        _log(f"{vid}: get_flows failed ({type(e).__name__}); keeping window")
        return window[-MAX_SHIP_FLOWS:] if window else []

    # 併進 window,txid 去重(平台也 dedup,這裡先省頻寬),剪掉超窗的
    by_txid = {f["txid"]: f for f in window if f.get("txid")}
    for raw in fetched or []:
        cf = _clean_flow(raw)
        if cf and cf["ts"] >= floor:
            by_txid[cf["txid"]] = cf
    merged = sorted(by_txid.values(), key=lambda f: f["ts"])
    merged = [f for f in merged if f["ts"] >= now - SHIP_WINDOW_S][-MAX_SHIP_FLOWS:]
    flow_state[vid] = {"cursor_ts": now, "flows": merged}  # 成功才推游標
    return merged


def _venues(env):
    out = []
    for k in env:
        own = venue_traits.cred_env(k)  # 統一 is bound by president_account, not *_API_KEY
        m = _ENV_KEY_RE.match(k + "=")
        if own and own[1] == "API_KEY":
            prefix = own[0]
        elif own or not m:
            continue
        else:
            prefix = m.group(1)
        # DATA_<SOURCE>_* = data-source keys, never a venue
        # (command_listener._DATA_CRED_PREFIX) — even if an agent someday
        # writes a lib/account_data_<source>.py
        if prefix.upper() in _RESERVED_PREFIXES or prefix.upper().startswith("DATA_"):
            continue
        vid = prefix.lower()
        if vid in venue_traits.unread(WORKSPACE):
            # libs ship unverified, or keys older than the venue's own bind (永豐's odd-lot era):
            # nothing of this venue reaches the web or the app
            continue
        if os.path.isfile(os.path.join(WORKSPACE, "lib", f"account_{vid}.py")):
            out.append(vid)
    return sorted(set(out))


# = bool(command_listener.ACCOUNTS_CAPS), kept here because this process must not import the listener.
# Until the command layer declares it, lib/accounts.py is never imported: a machine that comes from a
# runtime that did not freeze that file may hold one nobody official wrote, and this process holds .env.
ACCOUNTS_READ = True


def _scoped_accounts(env):
    """[(account id, its .env view)] for the accounts added after the first (spec multi-account-per-host
    v3 §3.2): each read with its own keys under the standard names, the way its reconciler sees them.
    [] while ACCOUNTS_READ is off or the workspace lib has no lib/accounts.py (no account there is traded
    either); None when it fails here — the original account is read all the same, and main() keeps the
    added ones listed."""
    if not ACCOUNTS_READ:
        return []
    try:
        from lib import accounts
    except ImportError:   # a lib from before accounts: the usual case until it ships, nothing to say
        return []
    try:
        out = []
        for acct in sorted(accounts.env_accounts(env)):
            vid = accounts.venue_of(acct)
            if (accounts.is_scoped(acct) and vid not in venue_traits.unread(WORKSPACE)
                    and os.path.isfile(os.path.join(WORKSPACE, "lib", f"account_{vid}.py"))):
                out.append((acct, accounts.account_env(env, acct)))
        return out
    except Exception as e:
        _log(f"added accounts not read: lib/accounts failed ({type(e).__name__})")
        return None


def _owned_elsewhere(venues, scoped):
    """`venues` less a TW broker an added account owns: its fixed-name keys (sinopac_*) are that account's
    (lib/accounts.owner_of, one per machine), read once under its id, never again as the bare venue."""
    taken = {venue_traits.venue_of(a) for a, _ in scoped or ()
             if venue_traits.has(venue_traits.venue_of(a), "hand_wired")}
    return [v for v in venues if v not in taken]


_ENV_VALUES = []  # set in main(); used to scrub secrets out of error strings

# Hyperliquid's API wallet, asked every 30 minutes (spec hyperliquid-trading v9 §3.5, §9): a read needs only the
# address, so a wallet Hyperliquid dropped (expired, replaced under the same name, account emptied) or a key that is
# not this account's would otherwise show up only when an exit fails to send. Refused → that account's HALT
# (source portfolio, the machine's own on a one-account machine): only it stops, every other account trades on
# (Wei 2026-12-14). Asking fails → nothing happens, the next run asks again. Locked (verified_modes empty) = never
# read, never asked.
HL_WALLET_CHECK_S = 1800
HL_WALLET_PATH = os.path.join(WORKSPACE, "manager", "hl_wallet_check.json")
_HL_REFUSED = {"gone": "AGENT_GONE", "main_key": "MAIN_KEY", "foreign": "AGENT_FOREIGN", "plain": "KEY_PLAIN"}


def _read_hl_wallet_state():
    try:
        doc = atomic_file.load_json(HL_WALLET_PATH)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _halt_hl_account(acct, status):
    """That account's pause — state/accounts/<id>/HALT on a machine with several accounts, state/HALT on one with one
    (lib/guard.halt_file for a process of that account). A pause already on is left as it is (the user's own stays
    the user's). True when this run tripped it."""
    from lib import guard, hl_sign
    msg, tag = {"gone": (hl_sign.AGENT_GONE_MSG, hl_sign.AGENT_GONE_TAG),
                "main_key": (hl_sign.MAIN_KEY_MSG, hl_sign.MAIN_KEY_TAG),
                "foreign": (hl_sign.AGENT_FOREIGN_MSG, hl_sign.AGENT_FOREIGN_TAG),
                "plain": (hl_sign.KEY_PLAIN_MSG, hl_sign.KEY_PLAIN_TAG)}[status]
    saved = os.environ.get("BLAVE_ACCOUNT")
    os.environ["BLAVE_ACCOUNT"] = acct
    try:
        if os.path.exists(guard.halt_file()):
            return False
        guard.trip_halt(f"Hyperliquid ({acct}): {msg} {tag}", "portfolio")
        return True
    finally:
        guard._halt_flag = False   # this process trades nothing; the file is what stops the account
        if saved is None:
            os.environ.pop("BLAVE_ACCOUNT", None)
        else:
            os.environ["BLAVE_ACCOUNT"] = saved


def _hl_wallet(acct, env, state, now):
    """{agent_check, valid_until, checked_at} for a Hyperliquid account, asked at most every HL_WALLET_CHECK_S
    (the answer is kept in `state`, persisted by main()). Kept with the API wallet's public address (`agent`, the
    .env marker's; a plain key has none): after a renewal the old wallet's answer is not this one's. Never raises."""
    prev = state.get(acct) if isinstance(state.get(acct), dict) else {}
    marker = str(env.get("HYPERLIQUID_SECRET_KEY") or "").strip().lower()
    agent = marker[6:] if marker.startswith("vault:") else None
    if (isinstance(prev.get("checked_at"), (int, float)) and 0 <= now - prev["checked_at"] < HL_WALLET_CHECK_S
            and prev.get("agent") == agent):
        return {k: v for k, v in prev.items() if k != "agent"}
    try:
        st = importlib.import_module("lib.account_hyperliquid").api_wallet_status(env)
        check = st.get("agent_check") if st.get("agent_check") in ("ok", "unknown", *_HL_REFUSED) else "unknown"
        until = st.get("valid_until") if isinstance(st.get("valid_until"), int) else None
    except Exception as e:
        _log(f"{acct}: Hyperliquid wallet check failed ({type(e).__name__})")
        check, until = "unknown", None
    rec = {"agent_check": check, "valid_until": until, "checked_at": now}
    if check == "unknown":
        return rec   # not kept: asked again on the next run
    if check in _HL_REFUSED:
        try:
            if _halt_hl_account(acct, check):
                _log(f"{acct}: Hyperliquid API wallet refused ({_HL_REFUSED[check]}) — that account halted")
        except Exception as e:
            _log(f"{acct}: Hyperliquid wallet refused but the halt failed ({type(e).__name__})")
            return rec   # not kept: the next run asks again and trips the pause then
    state[acct] = {**rec, "agent": agent} if agent else rec
    return rec


# Money put in a vault from this Hyperliquid account (P1, spec hyperliquid-trading v13 §9, Wei 12-21): an API wallet
# cannot withdraw, but its key can sign that, and a vault of the thief's own is as good as a withdrawal. Asked every
# 5 minutes from the moment the reader first sees the account. It only tells: a pause would stop Blave, not whoever
# holds the key, and the user may have made the deposit.
HL_VAULT_CHECK_S = 300
HL_VAULT_PATH = os.path.join(WORKSPACE, "manager", "hl_vault_watch.json")
HL_VAULT_LOCK = os.path.join(WORKSPACE, "state", "hl_vault_watch.lock")


def _read_hl_vault_state():
    """{account: {id, cursor, checked_at}}; None = the file is there and cannot be opened now: nothing is asked this run,
    so the cursor it holds is not replaced by a later one."""
    try:
        doc = atomic_file.load_json(HL_VAULT_PATH)
        return doc if isinstance(doc, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}
    except OSError:
        return None


def _write_hl_vault_state(state):
    """True when it is on disk."""
    try:
        with atomic_file.replacing(HL_VAULT_PATH) as f:
            json.dump(state, f)
        return True
    except OSError as e:
        _log(f"Hyperliquid vault watch state not written ({type(e).__name__})")
        return False


@contextlib.contextmanager
def _hl_vault_turn():
    """True for the one reader looking at the vault deposits now; False for another one meanwhile (the timer's run and a
    手動重測): both would read the same cursor and tell the same deposit."""
    with contextlib.ExitStack() as stack:
        try:
            os.makedirs(os.path.dirname(HL_VAULT_LOCK), exist_ok=True)
            fh = stack.enter_context(atomic_file.open_truncate(HL_VAULT_LOCK, "w"))
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            mine = True
        except OSError:
            mine = False
        yield mine


def _hl_vault_looks(accts, keep, deadline):
    """Every Hyperliquid account's look, [(account, env, several)], the last thing a run does: up to 10 s each while
    Hyperliquid does not answer, so account.json and the rest are written and reported first, and a run past its
    deadline leaves the looks to the next one."""
    if not accts and not os.path.exists(HL_VAULT_PATH):   # no Hyperliquid here: no file
        return
    with _hl_vault_turn() as mine:
        state = _read_hl_vault_state() if mine else None
        if state is None:
            return
        for acct, env, several in accts:
            if deadline is not None and time.monotonic() >= deadline:
                _log("Hyperliquid vault deposits: out of time, asked on the next run")
                break
            _hl_vault_watch(acct, env, state, int(time.time()), several=several)
        _write_hl_vault_state({a: state[a] for a in keep if a in state})


def _hl_vault_watch(acct, env, state, now, several=False):
    """One hl_vault_deposit event for the deposits since the last look at this account; `several` = the machine has
    added accounts, so the event names this one. A look that fails, or an event that cannot be written, leaves the
    cursor where it was. Never raises."""
    if state is None:
        return
    try:
        mod = importlib.import_module("lib.account_hyperliquid")
        if not hasattr(mod, "vault_deposits"):   # an older lib
            return
        own = mod.get_account_id(env)
        rec = state.get(acct) if isinstance(state.get(acct), dict) else {}
        cursor = rec.get("cursor") if rec.get("id") == own and type(rec.get("cursor")) is int else None
        at = rec.get("checked_at")
        if cursor is not None and isinstance(at, (int, float)) and 0 <= now - at < HL_VAULT_CHECK_S:
            return
        try:
            rows, seen = mod.vault_deposits(env, cursor)
        except Exception as e:
            _log(f"{acct}: Hyperliquid vault deposits not read ({type(e).__name__})")
            if cursor is not None:
                state[acct] = {"id": own, "cursor": cursor, "checked_at": now}
            return
        looked = {"id": own, "cursor": seen, "checked_at": now}
        if rows:
            # the progress goes down first: with a state file that cannot be written, the same deposit would be told
            # again every run
            if not _write_hl_vault_state({**state, acct: looked}):
                return
            top = max(rows, key=lambda r: r["usdc"] or 0)
            payload = {"venue": "hyperliquid", "count": len(rows), "vault": top["vault"], "tx": top["tx"],
                       "usdc": None if any(r["usdc"] is None for r in rows) else round(sum(r["usdc"] for r in rows), 2)}
            if several:
                payload["account"] = acct
            if events.append("hl_vault_deposit", payload, ts=max(r["ts"] for r in rows) / 1000) is None:
                _write_hl_vault_state(state)
                return
            _log(f"{acct}: {len(rows)} Hyperliquid vault deposit(s) — event written")
        state[acct] = looked
    except Exception as e:
        _log(f"{acct}: Hyperliquid vault watch failed ({type(e).__name__})")


def _err(stage, e):
    # This string ends up in a report the web displays and the platform stores.
    # The modules are supposed to name env KEYS, never values — but they are
    # agent-written, so enforce it: scrub any .env value that leaks into the
    # exception text (echoed request URLs, assert messages) before it leaves
    # the machine.
    msg = str(e)[:500]
    for v in _ENV_VALUES:
        if v and len(v) >= 6 and v in msg:
            msg = msg.replace(v, "***")
    out = {"stage": stage, "type": type(e).__name__, "msg": msg[:200]}
    why = getattr(e, "read_reason", None)   # optional (富邦): the page's own sentence, never picked by the text
    if isinstance(why, str) and re.fullmatch(r"[A-Z_]{1,32}", why):
        out["reason"] = why
    return out


def _finite(v, default=None):
    """json.dump would happily emit NaN/Infinity — invalid JSON that kills the
    web's JSON.parse. Coerce non-finite numbers before they reach the file."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


# Per-position display details (lib/account_TEMPLATE.get_positions): carried
# through as-is, never × mark. A None / non-finite / missing value leaves the
# key OUT of account.json — the page reads an absent key as "—".
_POSITION_DETAILS = ("mark_price", "entry_price", "unrealized_pnl", "margin", "leverage")


def _details(p):
    out = {}
    for k in _POSITION_DETAILS:
        v = _finite(p.get(k))
        if v is not None:
            out[k] = v
    # libs fill mark_price with 0 or the entry price when the venue gave none —
    # good enough to size a row, not to show as the mark
    if out.get("mark_price", 0) <= 0 or p.get("mark_estimated"):
        out.pop("mark_price", None)
    return out


def _norm_positions(raw):
    """Contract shape is {symbol: {'side', 'size': <account currency>}} —
    but the shipped bingx lib (predating the contract) returns a list of
    {'symbol','side','size' in contracts,'mark_price'}. Normalize here so
    every consumer sees one shape. Both shapes keep _POSITION_DETAILS."""
    if isinstance(raw, dict):
        # same NaN scrub as the list shape — agent-written dict-contract
        # modules can return non-finite sizes too
        return {
            str(k): {"side": (v or {}).get("side"), "size": _finite((v or {}).get("size"), 0.0),
                     **_details(v or {})}
            for k, v in raw.items()
        }
    out = {}
    for p in raw or []:
        if not isinstance(p, dict) or not p.get("symbol"):
            continue
        size = _finite(p.get("size", 0), 0.0)
        mark = _finite(p.get("mark_price"))
        if p.get("unit") == "contracts":
            # a paper contract position: size is LOTS (lib/order_paper) —
            # never × mark; carried as-is with its unit for the display
            out[p["symbol"]] = {"side": p.get("side"), "size": round(size, 4),
                                "unit": "contracts",
                                "contract_value": _finite(p.get("contract_value"), 1.0),
                                **_details(p)}
            continue
        if mark is not None:
            size = size * mark
        out[p["symbol"]] = {"side": p.get("side"), "size": round(size, 4), **_details(p)}
    return out


_PNL_CCY = {"USD", "USDT", "USDC", "FDUSD", "TUSD", "TWD"}   # what the platform folds (api openclaw/agent_overview)


def _unrealized_total(vid, raw, currency):
    """{currency: sum} of the futures rows' unrealized PnL, {} = flat. From the rows the venue gave: `positions` keeps
    one row a symbol, and a two-way account has a long and a short on it. None = a row without the number (every TW
    broker row) or in a currency the platform does not fold: never the sum of the others. Not counted: spot (never a
    row here) and paper stocks, TW and US.
    Only the contracts this machine reads: what an account lib does not ask for is neither here nor a None — Bybit
    settled in anything but USDT, Binance coin-margined, OKX dated futures and options, Bitget and Gate.io beyond
    their USDT futures, Hyperliquid beyond its main dex, and at the three TW brokers any future or option their lib does
    not read."""
    paper, total = venue_traits.venue_of(vid) == "paper", {}
    for sym, p in raw.items() if isinstance(raw, dict) else ((None, r) for r in raw or []):
        if not isinstance(p, dict):
            return None
        if _finite(p.get("size")) == 0:
            continue
        sym, ccy = str(sym or p.get("symbol") or "").upper(), str(currency or "").upper()
        if paper:   # its rows can be in several currencies, and its lib says which; an older one does not: None
            from lib.paper_data import _us_owned, is_tw_stock
            if is_tw_stock(sym) or p.get("quote_ccy") == "USD" and not sym.endswith(("USDT", "USDC")) and _us_owned(sym):
                continue
            ccy = ccy if p.get("quote_ccy") == "USD" else p.get("quote_ccy")
        elif ccy in ("USD", "USDT"):
            # what the contract settles in, by its name (ETHBTC: BTC, BTCUSD1: USD1 — neither is told: None). Not
            # Hyperliquid: BTCUSDT is our name there, the money is USDC
            settles = re.search(r"(USDT|USDC)$|(USDT)_\d{6}$", sym)
            ccy = settles and (settles[1] or settles[2])
        v = None if isinstance(p.get("unrealized_pnl"), bool) else _finite(p.get("unrealized_pnl"))
        if v is None or ccy not in _PNL_CCY:
            return None
        total[ccy] = total.get(ccy, 0.0) + v
    return {c: round(v, 8) for c, v in total.items()}


def _rows_left_out(mod):
    """True when a TW broker's account holds futures although its get_positions gave none: the user's own months
    (永豐, 統一), equal lots both ways (群益). By the worker's snapshot, nothing asked of the broker; a settled month's
    residue is no position."""
    rows = [r for r in mod._read_snapshot().get("positions") or [] if r.get("net") or r.get("lots")]
    if rows and hasattr(mod, "split_position_rows"):
        settled = {r.get("productid") for r in mod.split_position_rows()[1]}
        rows = [r for r in rows if r.get("productid") not in settled]
    return bool(rows)


def _positions_left_out(mod, raw):
    """What a TW broker's account holds and its get_positions does not tell: the roots of the months the bot does not
    trade (統一, 永豐, 富邦), a symbol held in equal lots both ways (群益). By the worker's snapshot, nothing asked of
    the broker. None = it cannot be told."""
    rows, told = mod._read_snapshot().get("positions") or [], {str(k).upper() for k in raw or {}}
    if hasattr(mod, "split_position_rows"):
        return sorted({str(r["root"]).upper() for r in mod.split_position_rows()[2] if r.get("net")})
    if any("root" in r for r in rows):   # a lib that does not say which months it left out
        return None
    return sorted({str(r["symbol"]).upper() for r in rows if r.get("lots")} - told)


def _norm_holdings(raw):
    """[{'asset','amount','usdt_value','wallet'}, ...] — display-only coin
    holdings. Scrub non-finite numbers, drop rowless dicts, cap at 50 rows
    (a wallet with hundreds of dust coins must not bloat every report)."""
    out = []
    for h in raw or []:
        if not isinstance(h, dict) or not h.get("asset"):
            continue
        out.append({
            "asset": str(h["asset"])[:20],
            "amount": _finite(h.get("amount"), 0.0),
            "usdt_value": _finite(h.get("usdt_value")),
            "wallet": str(h.get("wallet") or "")[:20],
        })
    # sort before capping — an agent-written lib that doesn't pre-sort must
    # not get its LARGEST rows truncated (audit M3)
    out.sort(key=lambda h: -(h["usdt_value"] or 0))
    return out[:50]


def _waiting(mod, entry):
    """Optional lib hook (永豐, 統一 waiting_info): a failed read that is a login retry or a planned gap, not
    an outage — `waiting` ("login_retry", "closed", …) and `retry_at` (epoch s) on the entry. Best-effort."""
    if not hasattr(mod, "waiting_info"):
        return
    try:
        w = mod.waiting_info()
    except Exception:
        return
    if isinstance(w, dict) and isinstance(w.get("waiting"), str):
        entry["waiting"] = w["waiting"][:32]
        r = w.get("retry_at")
        entry["retry_at"] = _finite(r) if isinstance(r, (int, float)) else None


def read_venue(vid, env, flow_state=None, key=None):
    """One venue → {ok, equity, currency, accounts, positions, unrealized_total,
    holdings, flows, error}. Never raises. `unrealized_total` (_unrealized_total) is on
    every entry, None = not readable: the platform knows an older machine by its absence. `flows` absent when the lib has no get_flows
    (older lib) — the platform reads that as "no flows shipped" and falls back. `positions_left_out`
    (_positions_left_out) is on the TW brokers' alone: symbols held there that `positions` does not have.
    `key` = the account id its flow cursor is kept under (default: the venue's).
    ok with equity None and a get_equity error: the lib says only the money of this account cannot be read
    (`positions_in` on what get_equity raised, Hyperliquid's Portfolio Margin); the positions are the account's."""
    entry = {
        "ok": False, "equity": None, "currency": None,
        "accounts": None, "positions": None, "unrealized_total": None, "holdings": None, "error": None,
    }
    try:
        mod = importlib.import_module(f"lib.account_{venue_traits.venue_of(vid)}")
    except Exception as e:
        entry["error"] = _err("import", e)
        return entry
    try:   # optional (Hyperliquid): what this one pass's reads may ask the venue once between them
        once = mod.one_read()
    except Exception:
        once = None
    with once if isinstance(once, contextlib.AbstractContextManager) else contextlib.nullcontext():
        return _read_with(mod, vid, env, entry, flow_state, key)


def _read_with(mod, vid, env, entry, flow_state, key):
    only_money = None
    who = _WHO.get(key or vid) or {}
    who["asks"] = not who.get("local") and callable(getattr(mod, "get_account_id", None))
    before = _local_id(mod, env) if who.get("local") else None
    try:
        eq = mod.get_equity(env)
        entry["equity"] = _finite(eq["equity"])
        entry["currency"] = eq.get("currency")
        if isinstance(eq.get("accounts"), dict):
            entry["accounts"] = {
                str(k): _finite(v, 0.0) for k, v in eq["accounts"].items()
                if isinstance(v, (int, float))
            }
        if eq.get("accounts_partial") is True:
            # the lib's wallet breakdown failed this read and `accounts` is only
            # the trading wallet — the equity history must not log it as the total
            entry["accounts_partial"] = True
        # TW futures margin rows (lib/account_president, account_capital): a key
        # the lib did not return stays absent — the page draws a row only for
        # keys that exist, "—" for a present-but-null one
        for k in ("available", "initial_margin", "maintenance_margin", "margin_updated_at"):
            if k in eq:
                entry[k] = _finite(eq[k])
    except Exception as e:
        entry["error"] = _err("get_equity", e)
        only_money = getattr(e, "positions_in", None)
        if not isinstance(only_money, str):
            _waiting(mod, entry)
            return entry
        entry["currency"] = only_money
    if before and _local_id(mod, env) == before:   # the same account on both sides of the read
        who["id"] = str(before)
    if hasattr(mod, "get_account_masked"):  # optional (永豐): the connect done page's account line
        try:
            entry["account_masked"] = str(mod.get_account_masked(env) or "")[:16] or None
        except Exception:
            pass
    try:
        raw = mod.get_positions(env)
        entry["positions"] = _norm_positions(raw)
    except Exception as e:
        entry["error"] = _err("get_positions", e)
        return entry
    try:
        total = _unrealized_total(vid, raw, entry["currency"])
        if total == {} and venue_traits.has(venue_traits.venue_of(vid), "hand_wired") and _rows_left_out(mod):
            total = None
        entry["unrealized_total"] = total
    except Exception:   # a figure for the page: it never fails the read
        pass
    if venue_traits.has(venue_traits.venue_of(vid), "hand_wired"):
        try:
            entry["positions_left_out"] = _positions_left_out(mod, raw)
        except Exception:   # the pages take a list that is not there as not known
            entry["positions_left_out"] = None
    if not entry["positions"] and _from_no_data(mod):
        # 統一 answered 查無資料 (the worker takes it as flat only with no margin in use)
        entry["positions_no_data"] = True
        if _no_data_held(vid):
            # the bot's book holds rows there: not a flat to trust (the book half of
            # manager/reconciler._president_no_data_held). The desktop reads it as unknown
            entry["positions_untrusted"] = True
            entry["unrealized_total"] = None
    # Display-only coin holdings (spot/funding wallets) — optional in the
    # module contract and best-effort here: a holdings hiccup must not take
    # equity/positions down with it. None = not supported or failed this tick.
    if only_money is None and hasattr(mod, "get_holdings"):   # the coins are part of the money that cannot be read
        try:
            entry["holdings"] = _norm_holdings(mod.get_holdings(env))
        except Exception:
            pass
    # External deposit/withdraw flows for the dual-track PnL — best-effort and
    # absent-when-unsupported, same contract as holdings above. flow_state is
    # mutated in place so the caller can persist the advanced cursor.
    if flow_state is not None:
        flows = _pull_flows(key or vid, mod, env, flow_state)
        if flows is not None:
            entry["flows"] = flows
    entry["ok"] = True
    return entry


def _from_no_data(mod):
    fn = getattr(mod, "positions_from_no_data", None)
    try:
        return callable(fn) and bool(fn())
    except Exception:
        return False


def _no_data_held(vid):
    """True when the bot's book holds rows on `vid`; a book that cannot be read counts as held."""
    try:
        from lib.portfolio import ledger_positions
        return any(isinstance(v, dict) and float(v.get("size") or 0) for v in (ledger_positions(vid) or {}).values())
    except Exception:
        return True


class _VenueTimeout(Exception):
    pass


# On a Linux cloud machine the whole run's reads share one budget: the unit gives the run 120 s (api
# blave_agent/systemd/blave-agent-account.service TimeoutStartSec) and kills it unwritten past that — the
# reporter kick at the end takes up to 15 s more. A read with no time left is recorded as a timeout, never
# skipped. Windows (no SIGALRM, no per-read clock) and the desktop daemon (its own 180 s, local_daemon
# ACCOUNT_TIMEOUT_S) read every venue as before: 60 s each where SIGALRM exists, no shared budget.
READ_SECONDS = 60
RUN_BUDGET_S = 90


def _run_budget():
    return sys.platform.startswith("linux") and os.environ.get("BLAVE_AGENT_LOCAL") != "1"


def _timeout_entry(e):
    return {"ok": False, "equity": None, "currency": None, "accounts": None,
            "positions": None, "unrealized_total": None, "holdings": None, "error": _err("timeout", e)}


def _read_budgeted(vid, env, deadline, flow_state, key=None):
    if deadline is None:
        return _read_venue_timed(vid, env, seconds=READ_SECONDS, flow_state=flow_state, key=key)
    left = int(deadline - time.monotonic())
    if left < 1:
        return _timeout_entry(_VenueTimeout(f"account_{vid}: this run's {RUN_BUDGET_S}s for reads is spent"))
    return _read_venue_timed(vid, env, seconds=min(READ_SECONDS, left), flow_state=flow_state, key=key)


def _read_venue_timed(vid, env, seconds=60, flow_state=None, key=None):
    """Per-venue wall clock: one hanging account module must not starve the
    other venues into the unit's global TimeoutStartSec (which would kill the
    whole run and write nothing). SIGALRM is Linux-only; without it this
    degrades to the unit-level timeout."""
    if not hasattr(signal, "SIGALRM"):
        return read_venue(vid, env, flow_state, key)

    def _raise(signum, frame):
        raise _VenueTimeout(f"account_{vid} exceeded {seconds}s")

    old = signal.signal(signal.SIGALRM, _raise)
    signal.alarm(seconds)
    try:
        return read_venue(vid, env, flow_state, key)
    except _VenueTimeout as e:
        # fired between read_venue's own try blocks — record it here
        return _timeout_entry(e)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def _kick_portfolio_reporter():
    """Push the freshly written account.json now, instead of waiting on the
    portfolio .path unit or its 2-minute保底 timer. The .path unit watches
    account.json, but os.replace above swaps the inode, and systemd's path
    matcher drops that event while the portfolio oneshot it triggers is still
    mid-run — so a just-bound venue sat blank for ~2 minutes until the timer
    caught up (measured on 29026). This closes that gap; the .path unit /
    file_watcher stay as the backstop.

    Runs the reporter BLOCKING (subprocess.run, not a detached Popen). This
    reader is a Type=oneshot unit under the default KillMode=control-group: the
    instant main() exits, systemd SIGTERMs the whole cgroup — which includes any
    child we spawned. A detached Popen therefore got killed mid-POST before the
    report left the box (measured on 29026: control-group teardown reaped the
    child within 10s, the report never arrived; blocking here lets it finish).
    By waiting for the POST to complete before we exit, the child runs entirely
    within our lifetime and never meets the teardown — no systemd unit change,
    no KillMode=process, no sudoers needed. Cost: account.service runs one report
    longer, once a minute. With the figures cache warm (portfolio_reporter,
    state/portfolio_figures.json) that report parses no stats.json but the ones
    rewritten since the last report; before that cache a 176-strategy machine
    took 14 s, next to this kick's 15 s timeout.

    Best-effort and idempotent: the reporter is stdlib-only — it reads files
    and POSTs, writing only its own caches and the events watermark — so a run
    racing the timer just sends one more identical report, and it does not write
    account.json/last_reconcile.json, so it can't re-trigger this reader. Run
    under this reader's own interpreter (sys.executable): the reporter needs no
    venue deps, and BLAVE_PROXY_TOKEN is inherited from our environment (both
    launch paths carry it — account.service's EnvironmentFile and web.service,
    which hosts the retest listener). A failure or timeout here must never break
    the account read, so it is logged and swallowed.

    Linux only: on Windows there is no systemd, and file_watcher polls
    account.json's mtime (no inode-swap blind spot), so it already pushes the
    report reliably — a kick here would just double it.
    """
    if platform.system() == "Windows":
        return
    reporter = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "portfolio_reporter.py")
    try:
        subprocess.run([sys.executable, reporter], cwd=WORKSPACE,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=15)
    except Exception as e:  # noqa: BLE001 — best-effort (incl. TimeoutExpired); never fail the read
        _log(f"portfolio kick failed: {type(e).__name__}")


def main():
    os.chdir(WORKSPACE)  # account modules resolve paths relative to the workspace
    secret_imports.install(WORKSPACE)  # lib only from <ws>/lib, no workspace folder on sys.path (audit 2026-11-19 M1)
    env = _read_env(os.path.join(WORKSPACE, ".env"))
    _ENV_VALUES.extend(sorted((v for v in env.values() if v), key=len, reverse=True))
    scoped = _scoped_accounts(env)
    venues = _owned_elsewhere(_venues(env), scoped)
    flow_state = _read_flow_state()  # _pull_flows mutates in place (cursor + window)
    ever_ok = _read_ever_ok()
    hl_state, hl_accts = _read_hl_wallet_state(), []
    out = {"read_at": int(time.time()), "venues": {}}
    ids = _read_identity()
    views = {**{v: env for v in venues}, **{a: view for a, view in scoped or () if view is not None}}
    _WHO.clear()
    _WHO.update({acct: _who(ids, acct, env) for acct in views})
    deadline = time.monotonic() + RUN_BUDGET_S if _run_budget() else None
    for vid in venues:
        entry = _read_budgeted(vid, env, deadline, flow_state)
        if vid == "hyperliquid":
            entry["api_wallet"] = _hl_wallet(vid, env, hl_state, int(time.time()))
            hl_accts.append((vid, env, bool(scoped)))
        if entry["ok"]:
            ever_ok[vid] = True  # one-way ratchet — never reset back to False
        entry["ever_ok"] = ever_ok.get(vid, False)
        out["venues"][vid] = entry
        _log(f"{vid}: {'ok' if entry['ok'] else entry['error']['stage'] + ' failed'}")
    # the accounts added after the first, under `venues` by account id (the original one's id is its venue id)
    if scoped is None:
        scoped = []
        # the added accounts of the last file stay, as not read: a key gone from `venues` is an unbind to
        # the platform (a disconnect notice now, a connect one when lib/accounts works again)
        try:
            prev = atomic_file.load_json(OUT_PATH).get("venues") or {}
        except (OSError, ValueError, AttributeError):
            prev = {}
        for acct in sorted(a for a in prev if isinstance(a, str) and "__a" in a):
            out["venues"][acct] = {"ok": False, "equity": None, "currency": None, "accounts": None,
                                   "positions": None, "unrealized_total": None, "holdings": None, "ever_ok": ever_ok.get(acct, False),
                                   "error": {"stage": "accounts_lib", "type": "AccountsLibError",
                                             "msg": "the workspace lib could not list this machine's accounts"}}
            scoped.append((acct, None))
    for acct, view in scoped:
        if view is None:
            continue
        vid = venue_traits.venue_of(acct)
        entry = _read_budgeted(vid, view, deadline, flow_state, key=acct)
        if vid == "hyperliquid":
            entry["api_wallet"] = _hl_wallet(acct, view, hl_state, int(time.time()))
            hl_accts.append((acct, view, True))
        if entry["ok"]:
            ever_ok[acct] = True
        entry["ever_ok"] = ever_ok.get(acct, False)
        out["venues"][acct] = entry
        _log(f"{acct}: {'ok' if entry['ok'] else entry['error']['stage'] + ' failed'}")
    try:
        _settle_identity(out, ids, views, deadline)
    except Exception as e:   # what was read is written all the same
        _log(f"account identity not settled ({type(e).__name__})")
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with atomic_file.replacing(OUT_PATH) as f:  # atomic: the reporter never sees a half-written file
        json.dump(out, f)
    # Drop cursors for venues no longer bound (unbound → key gone from .env) so a
    # stale window can't resurface if the venue is rebound later.
    keep = list(venues) + [a for a, _ in scoped]
    _write_flow_state({v: flow_state[v] for v in keep if v in flow_state})
    # ever_ok is a permanent record, unlike flow_state — do NOT prune unbound venues;
    # a Capital user who unbinds/rebinds must not lose "already finished onboarding".
    _write_ever_ok(ever_ok)
    try:
        if hl_state or os.path.exists(HL_WALLET_PATH):   # no Hyperliquid here: no file
            with atomic_file.replacing(HL_WALLET_PATH) as f:
                json.dump({a: hl_state[a] for a in keep if a in hl_state}, f)
    except OSError as e:
        _log(f"Hyperliquid wallet check state not written ({type(e).__name__})")
    _log(f"wrote {len(venues)} venue(s)" + (f", {len(scoped)} added account(s)" if scoped else ""))
    # Kick only after all durable writes (account.json, flow_state, ever_ok) have landed —
    # this blocking best-effort push must never risk a systemd SIGTERM eating a cursor/ratchet.
    _kick_portfolio_reporter()  # don't wait on the .path unit — it misses this inode swap
    _hl_vault_looks(hl_accts, keep, deadline)


if __name__ == "__main__":
    _answer_account_id() if sys.argv[1:] == ["--account-id"] else main()
