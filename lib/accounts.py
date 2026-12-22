"""Exchange accounts on one machine (spec multi-account-per-host v3 §3, §4.4).

The venue a machine was bound to before it had a second account is the legacy account: its id is the
venue id (`binance`) and its keys keep the standard names (`BINANCE_API_KEY`). Accounts added later get
`<venue>__a<n>` and keep their keys under that id upper-cased (`BINANCE__A2_API_KEY`), a name no lib
reads, so an older lib never trades them.

read() is the one way lib/ and manager/ read .env (tests/check_env_single_entry.py). A process started
for one account (BLAVE_ACCOUNT) gets that account's keys only, under the standard names; any other
process gets the whole file, as before. platform_env() is the Blave data key, whatever the account.

A TW broker (a hand_wired venue) and paper are one per machine (coexist spec §2.1). A TW broker's
rows keep their fixed names (`sinopac_api_key`: its worker and connect flow resolve the vault from
them) and belong to the one account accounts.json lists for that venue, else to the bare id; a
hand-written `<TW broker>__A<n>_*` row is nobody's account.

Amounts: `amounts` keeps every member, valued at the legacy account's share; `allocations`
{name: {account: dollars}} carries the other accounts' shares. A machine with one account has no
`allocations` and every function here returns what `amounts` says.
"""
import hashlib
import json
import math
import os
import re
import time
import unicodedata
from datetime import datetime, timezone

try:
    from lib.winreplace import atomic_replace, load_json, read_retry
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    atomic_replace = os.replace

    def read_retry(read, *args, **kwargs):
        return read(*args, **kwargs)

    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)

# lib that knows accounts: the cloud's start_reconciler.sh starts one reconciler per account from 1, the desktop
# daemon from 2 (TW brokers bound by their name pair, their order gates, CTPro watched by one process)
ACCOUNTS_VERSION = 2
ENV_ACCOUNT = "BLAVE_ACCOUNT"
ACCOUNT_RE = re.compile(r"^[a-z0-9]{2,20}(__a[0-9]{1,3})?$")
_SCOPED_RE = re.compile(r"^([a-z0-9]{2,20})__a([0-9]{1,3})$")
_SCOPED_KEY_RE = re.compile(r"^([A-Za-z0-9]+)__A([0-9]{1,3})_(.+)$", re.IGNORECASE)
_API_KEY_RE = re.compile(r"^([A-Za-z0-9_]+)_API_KEY$", re.IGNORECASE)
_NOT_VENUE = ("BLAVE", "DATA_")
# the second names a venue's libs also read (lib/order_gateio, lib/account_gateio)
_ALIAS_PREFIXES = {"gateio": ("GATE",)}
_DEMO_NAMES = {"gateio": ("GATEIO_DEMO", "GATE_DEMO")}
_CONFIG_PATH, _MIRROR_PATH = "manager/portfolio_config.json", "manager/amounts.ui.json"


def is_scoped(account_id):
    return bool(_SCOPED_RE.match(str(account_id or "")))


def venue_of(account_id):
    """`binance__a2` → `binance`; a legacy id is its venue."""
    m = _SCOPED_RE.match(str(account_id or ""))
    return m.group(1) if m else account_id


def current():
    """The account this process was started for, or None (every process before multi-account)."""
    return os.environ.get(ENV_ACCOUNT) or None


# ── .env ─────────────────────────────────────────────────────────────────────

def _read_lines(path):
    with open(path) as f:
        return f.readlines()


def parse_env(path=".env"):
    """The whole file, every account's keys: only this module and lib.guard's key lookup read it."""
    env = {}
    try:
        lines = read_retry(_read_lines, path)  # the runtime replaces .env on every bind
    except OSError:
        return env
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip("'\"")
    return env


def env_unreadable(path=".env"):
    """True when .env is there but cannot be read: parse_env answers {} for that, for no file and for an empty one."""
    try:
        read_retry(_read_lines, path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


def _dotenv_raw():
    import dotenv  # python-dotenv's parse and its .env search, as the callers had it
    return dotenv.dotenv_values()


def read(path=".env", dotenv=False):
    """The .env a lib or manager process may use. `dotenv=True` = python-dotenv's parse and search
    (the callers that used dotenv_values() before)."""
    raw = _dotenv_raw() if dotenv else parse_env(path)
    account = current()
    return account_env(raw, account) if account else raw


def platform_env():
    """Only the Blave data keys (`blave_*`), from python-dotenv's parse: not an account's."""
    return {k: v for k, v in _dotenv_raw().items() if str(k).lower().startswith("blave_")}


def _known_venues():
    try:
        from lib import venue_traits
        known = set(venue_traits.TRAITS)
    except ImportError:
        known = set()
    here = os.path.dirname(os.path.abspath(__file__))
    for f in os.listdir(here):
        m = re.match(r"^(?:account|order)_([a-z0-9]+)\.py$", f)
        if m and m.group(1) != "TEMPLATE":
            known.add(m.group(1))
    return known | {"hyperliquid"}


def _fixed_names(venue):
    """A TW broker: its rows keep their fixed names whichever account owns them."""
    try:
        from lib import venue_traits
        return venue_traits.has(venue_of(venue), "hand_wired")
    except ImportError:
        return False


def _scoped_key(key, known):
    """(account id, suffix) when `key` is a scoped account's row (`BINANCE__A2_SECRET_KEY`) of a venue
    lib knows, else None — `FOO__A1_API_KEY` is nobody's account, nor is `SINOPAC__A2_API_KEY` (a TW
    broker's rows keep their fixed names)."""
    m = _SCOPED_KEY_RE.match(str(key))
    if not m or m.group(1).lower() not in known or _fixed_names(m.group(1).lower()):
        return None
    acct = f"{m.group(1).lower()}__a{m.group(2)}"
    return (acct, m.group(3)) if ACCOUNT_RE.match(acct) else None


def _cred_prefixes(raw):
    """Upper-case prefixes whose rows are an exchange account's: every venue with a key in `raw`
    that lib knows, every scoped account's venue, and their alias names."""
    known = _known_venues()
    out = set()
    for k in raw:
        m = _SCOPED_KEY_RE.match(str(k))
        if m and m.group(1).lower() in known:
            out.add(m.group(1).upper())
            continue
        m = _API_KEY_RE.match(k)
        if not m:
            continue
        p = m.group(1).upper()
        if p.startswith(_NOT_VENUE) or p.lower() not in known:
            continue
        out.add(p)
    for p in list(out):
        out.update(_ALIAS_PREFIXES.get(p.lower(), ()))
    return out


def _is_cred(key, prefixes):
    k = str(key).upper()
    if any(k.startswith(p + "_") for p in prefixes):
        return True
    try:
        from lib import venue_traits
        return bool(venue_traits.cred_env(key))
    except ImportError:
        return False


def _own_rows(raw, account_id):
    """{standard name: value} of one account's rows in `raw`."""
    vid = venue_of(account_id)
    up = vid.upper()
    out = {}
    if _fixed_names(vid):
        if owner_of(vid) != account_id:
            return out
        try:
            from lib import venue_traits
            mine = lambda k: (venue_traits.cred_env(k) or ("",))[0] == up  # noqa: E731
        except ImportError:
            mine = lambda k: False  # noqa: E731
        return {k: v for k, v in raw.items() if not _SCOPED_KEY_RE.match(str(k))
                and (str(k).upper().startswith(up + "_") or mine(k))}
    if is_scoped(account_id):
        for k, v in raw.items():
            sk = _scoped_key(k, {vid})
            if sk and sk[0] == account_id:
                out[f"{up}_{sk[1]}"] = v
        return out
    own = (up,) + _ALIAS_PREFIXES.get(vid, ())
    for k, v in raw.items():
        if _SCOPED_KEY_RE.match(k):
            continue
        if any(str(k).upper().startswith(p + "_") for p in own):
            out[k] = v
    return out


def account_env(raw, account_id):
    """The .env one account's process sees (spec §3.2): every exchange account's rows out, this
    account's back under the standard names, its DEMO written out (the order libs fall back to
    os.environ when it is missing), and BLAVE_ACCOUNT. Lines that are no account's stay. An id that
    is not an account id, or has no rows, gets no exchange key at all."""
    prefixes = _cred_prefixes(raw)
    out = {k: v for k, v in raw.items() if not _is_cred(k, prefixes)}
    account_id = str(account_id or "")
    if ACCOUNT_RE.match(account_id):
        own = _own_rows(raw, account_id)
        out.update(own)
        vid = venue_of(account_id)
        for name in _DEMO_NAMES.get(vid, (f"{vid.upper()}_DEMO",)):
            out[name] = own.get(name) if own.get(name) is not None else "false"
    out[ENV_ACCOUNT] = account_id
    return out


def _api_key_names(venue):
    up = str(venue).upper()
    return (f"{up}_API_KEY",) + tuple(f"{p}_API_KEY" for p in _ALIAS_PREFIXES.get(venue, ()))


def _account_keys(raw):
    """[(account id, API key value)] for every API key name in `raw` — both of Gate.io's names."""
    known, out = _known_venues(), []
    for k, v in raw.items():
        if not v:
            continue
        sk = _scoped_key(k, known)
        if sk:
            if sk[1].upper() == "API_KEY":
                out.append((sk[0], v))
            continue
        m = _API_KEY_RE.match(k)
        if m and not _SCOPED_KEY_RE.match(k):
            p = m.group(1).upper()
            vid = next((v_ for v_, al in _ALIAS_PREFIXES.items() if p in al), p.lower())
            if not p.startswith(_NOT_VENUE) and vid in known and ACCOUNT_RE.match(vid):
                out.append((owner_of(vid) if _fixed_names(vid) else vid, v))
    return out


_PAIR_RE = re.compile(r"^([A-Za-z0-9_]+)_(API_KEY|SECRET_KEY|PASSWORD|PASSPHRASE)$", re.IGNORECASE)


def _broker_pairs(raw):
    """{TW broker: the value of its API_KEY-role row} for each one bound in `raw` by the runtime's rule
    (save_routing._venue_cred_ids): an API_KEY-role name and a SECRET_KEY / PASSWORD / PASSPHRASE one, the
    venue's own cred_env names read first, whatever the values — 群益 binds `capital_api_key` empty, 統一's
    key is `president_account`."""
    try:
        from lib import venue_traits
    except ImportError:
        return {}
    roles, keys = {}, {}
    for k, v in raw.items():
        own = venue_traits.cred_env(k)
        m = None if own else _PAIR_RE.match(str(k))
        if not own and not m:
            continue
        vid, role = (own[0].lower(), own[1]) if own else (m.group(1).lower(), m.group(2).upper())
        if not is_scoped(vid) and _fixed_names(vid):
            roles.setdefault(vid, set()).add(role)
            if role == "API_KEY":
                keys.setdefault(vid, v or "")
    known = _known_venues()
    return {v: keys[v] for v, r in roles.items()
            if v in known and "API_KEY" in r and r & {"SECRET_KEY", "PASSWORD", "PASSPHRASE"}}


def env_accounts(raw):
    """{account id: its API key value} for every account with a key in `raw` (the standard name
    before an alias, as the order libs read them). A TW broker counts by its name pair, under the account
    that owns it, its value possibly empty (群益's)."""
    out = {}
    for acct, value in _account_keys(raw):
        if not _fixed_names(acct):
            out.setdefault(acct, value)
    for acct in list(out):
        std = raw.get(_api_key_names(venue_of(acct))[0]) if not is_scoped(acct) else None
        if std:
            out[acct] = std
    for venue, value in _broker_pairs(raw).items():
        out[owner_of(venue)] = value
    return out


def fingerprint(value):
    return hashlib.sha256(str(value).encode()).hexdigest()


_index = {"stamp": None, "by_fp": {}, "scoped": False}


def _dotenv_file(path):
    try:
        import dotenv
        return {k: v for k, v in dotenv.dotenv_values(path).items() if v is not None}
    except Exception:  # no python-dotenv, or a line it cannot parse: the plain parse still counts
        return {}


def _key_index(path=".env"):
    """{fingerprint: {account ids}} of .env, recomputed when the file changes. Every key value
    counts under both parses (this one's and python-dotenv's, which a Type B script may use:
    `export KEY=`, a trailing comment) and both Gate.io names."""
    stamp = []
    for f in (path, ACCOUNTS_PATH):   # accounts.json names a TW broker's owner
        try:
            st = os.stat(f)
            stamp.append((st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size))
        except OSError:
            stamp.append(None)
    stamp = None if stamp[0] is None else tuple(stamp)
    if stamp != _index["stamp"] or stamp is None:
        by_fp, scoped = {}, False
        for raw in (parse_env(path), _dotenv_file(path)):
            for acct, value in _account_keys(raw):
                by_fp.setdefault(fingerprint(value), set()).add(acct)
                scoped = scoped or is_scoped(acct)
            # a TW broker counts by its name pair, as in env_accounts: 群益's key is empty, 統一's is
            # `president_account`, so neither is in _account_keys
            scoped = scoped or any(is_scoped(owner_of(v)) for v in _broker_pairs(raw))
        _index.update(stamp=stamp, by_fp=by_fp, scoped=scoped)
    return _index


def key_owners(venue, env):
    """The accounts of `venue` whose API key is the one in `env` (the key the order lib sends with),
    found by the key's value — never by a name or marker in `env`. Empty = no registered account's."""
    value = next((env.get(n) for n in _api_key_names(venue) if (env or {}).get(n)), None)
    if not value:
        return set()
    owners = _key_index()["by_fp"].get(fingerprint(value), set())
    return {a for a in owners if venue_of(a) == venue}


def mirror_valid(raw):
    """The UI mirror is the one lib.portfolio._load_ui_mirror takes: amounts and exchanges dicts,
    numeric amounts, and when present a contracts dict and allocations {name: {account: number}}."""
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


def _config_allocations():
    """The saved `allocations`, by load_portfolio_config's rule: a valid UI mirror is the only source
    (one without the key = none); only without one does the config count."""
    try:
        ui = load_json(_MIRROR_PATH)
    except (OSError, ValueError):
        ui = None
    if isinstance(ui, dict) and mirror_valid(ui):
        rows = ui.get("allocations")
        return rows if isinstance(rows, dict) else {}
    try:
        cfg = load_json(_CONFIG_PATH)
    except (OSError, ValueError):
        return {}
    rows = cfg.get("allocations") if isinstance(cfg, dict) else None
    return rows if isinstance(rows, dict) else {}


def multi_account():
    """True on a machine with more than its legacy account: a scoped account's key in .env, two
    accounts listed, or `allocations` saved. False on every machine before multi-account."""
    return bool(_key_index()["scoped"] or len(_listed()) >= 2 or _config_allocations())


# ── amounts ──────────────────────────────────────────────────────────────────

def _float(v):
    """A cell as a number; a bad or non-finite one (inf, -inf, nan) is 0 — never "money on it"."""
    try:
        f = float(v or 0)
    except (TypeError, ValueError):
        return 0.0
    return f if math.isfinite(f) else 0.0


def _scoped_cells(allocations, name):
    row = (allocations or {}).get(name)
    if not isinstance(row, dict):
        return {}
    return {a: _float(v) for a, v in row.items() if is_scoped(a)}


def scoped_total(row):
    """The dollars one `allocations` row puts on accounts other than the legacy one (bad cell = 0)."""
    return sum(_float(v) for a, v in row.items() if is_scoped(a)) if isinstance(row, dict) else 0.0


def account_amounts(amounts, allocations, account):
    """{member: dollars} for one account: the legacy account's share is `amounts` itself."""
    if not is_scoped(account):
        return {k: _float(v) for k, v in amounts.items()}
    return {k: _scoped_cells(allocations, k).get(account, 0.0) for k in amounts}


def total_amounts(amounts, allocations):
    """{member: dollars across every account}."""
    return {k: _float(v) + sum(_scoped_cells(allocations, k).values()) for k, v in amounts.items()}


def funded(amounts, allocations):
    """Members with money on any account."""
    return {k for k, v in total_amounts(amounts, allocations).items() if v > 0}


def venues(name, amounts, exchanges, allocations):
    """The venues `name` trades on: each funded account's venue; none funded → its `exchanges`
    route, as before."""
    legacy = str((exchanges or {}).get(name) or "")
    out = {venue_of(a) for a, v in _scoped_cells(allocations, name).items() if v > 0}
    if legacy and _float((amounts or {}).get(name)) > 0:
        out.add(legacy)
    return out or ({legacy} if legacy else set())


def shares(name, amounts, exchanges, allocations):
    """{account id: dollars} for each account that funds `name` — the legacy one under its venue
    id (its `exchanges` route)."""
    legacy = str((exchanges or {}).get(name) or "")
    out = {a: v for a, v in _scoped_cells(allocations, name).items() if v > 0}
    if legacy and _float((amounts or {}).get(name)) > 0:
        out[legacy] = _float(amounts[name])
    return out


# ── the account list (spec §3.1, §3.3) ───────────────────────────────────────
# manager/accounts.json, written on the first account added or renamed — a machine with one
# account never has it, and nothing moves on it:
#   {"v": 1, "accounts": {id: {venue, name, kind, paths, created_at}}, "next_seq": n}
# Ids are never reused: one sequence for the whole machine from 2, kept in the file; without a
# readable file it restarts above the highest one .env, orders.jsonl or ledger_seed.json carry.
# Names are the user's (1–20 characters, unique ignoring case) and never reach .env or a path.

ACCOUNTS_PATH = "manager/accounts.json"
_SEEN_PATHS = (".env", "manager/orders.jsonl", "manager/ledger_seed.json")
_SEQ_RE = re.compile(r"__a([0-9]{1,3})(?![0-9])", re.IGNORECASE)
_VENUE_ID_RE = re.compile(r"^[a-z0-9]{2,20}$")
NAME_MAX = 20
KINDS = ("normal", "lead")


class AccountsUnreadable(RuntimeError):
    """manager/accounts.json is there but cannot be read or parsed (_listed(strict=True))."""


def _listed(strict=False):
    """{id: row} from accounts.json; {} when it is missing. There but unreadable (an OSError past the read retry, not
    JSON, not an object): {} by default — the callers that must not guess (who owns a TW broker: owner_of(strict=True),
    the desktop daemon's plan: check_listed) pass strict and get AccountsUnreadable (code-auditor int025 P3-2)."""
    try:
        doc = load_json(ACCOUNTS_PATH, encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        if strict:
            raise AccountsUnreadable(f"manager/accounts.json unreadable ({type(e).__name__})") from None
        return {}
    if not isinstance(doc, dict):
        if strict:
            raise AccountsUnreadable("manager/accounts.json is not an object")
        return {}
    rows = doc.get("accounts")
    if not isinstance(rows, dict):
        if strict and rows is not None:
            raise AccountsUnreadable("manager/accounts.json `accounts` is not an object")
        return {}
    return {a: r for a, r in rows.items() if ACCOUNT_RE.match(str(a)) and isinstance(r, dict)}


def _read_text(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def _seen_max_seq():
    """The highest `__a<n>` any key, order row or seed carries (0 = none)."""
    top = 0
    for path in _SEEN_PATHS:
        try:
            text = read_retry(_read_text, path)
        except OSError:
            continue
        top = max([top] + [int(n) for n in _SEQ_RE.findall(text)])
    return top


def next_seq():
    """The `n` the next added account gets: above every one ever handed out, deleted ones included."""
    seq = 2
    try:
        doc = load_json(ACCOUNTS_PATH, encoding="utf-8")
        if isinstance(doc, dict) and isinstance(doc.get("next_seq"), int) and doc["next_seq"] >= 2:
            seq = doc["next_seq"]
    except (OSError, ValueError):
        pass
    return max(seq, _seen_max_seq() + 1)


def _seq(account_id):
    m = _SCOPED_RE.match(str(account_id or ""))
    return int(m.group(2)) if m else 1


def owner_of(venue, strict=False):
    """The account a TW broker's fixed-name rows (and its worker, vault and state files) belong to:
    the one accounts.json lists for `venue`, the newest when an unbound one lingers; none listed =
    the bare id. strict: accounts.json there but unreadable raises AccountsUnreadable instead of answering the bare id
    (lib/ctpro_route: the round's TW futures are neither settled nor claimed then)."""
    ids = [a for a in _listed(strict) if venue_of(a) == venue]
    return max(ids, key=_seq) if ids else venue


def check_listed():
    """Raises AccountsUnreadable when manager/accounts.json is there but cannot be read (missing is fine): the desktop
    daemon's plan (runtime local_daemon.local_plan) keeps its last plan then rather than re-plan from a guess."""
    _listed(strict=True)
    return True


def one_per_machine(venue):
    """A TW broker (one worker and one vault per machine) and paper (one ledger file)."""
    return venue == "paper" or _fixed_names(venue)


def os_supported(venue):
    """群益 and 統一 log in through Windows-only SDKs (capital_connect / president_connect: NOT_WINDOWS)."""
    try:
        from lib import venue_traits
        windows_only = (venue_traits.CAPITAL, venue_traits.PRESIDENT)
    except (ImportError, AttributeError):
        return True
    return venue not in windows_only or os.name == "nt"


def _dormant():
    try:
        from lib import venue_traits
        return venue_traits.dormant(os.getcwd())
    except (ImportError, AttributeError):
        return frozenset()


def asleep(account_id):
    """A bare id of a dormant venue (永豐's odd-lot-era keys, no futures bind here): nothing reads,
    flattens or routes it, so no reconciler runs for it and it takes no account's place."""
    return not is_scoped(account_id) and account_id in _dormant()


def add_refusal(venue):
    """None, or why another account on `venue` is not added here: OS_UNSUPPORTED (this OS cannot run
    that broker) or ONE_PER_MACHINE (a TW broker or paper already has a bound account here; a bare
    id of a dormant venue — 永豐's odd-lot-era keys — does not count)."""
    if not os_supported(venue):
        return "OS_UNSUPPORTED"
    if not one_per_machine(venue):
        return None
    taken = [a for a, r in accounts().items() if r.get("venue") == venue and r.get("bound") and not asleep(a)]
    return "ONE_PER_MACHINE" if taken else None


class AccountRefused(ValueError):
    def __init__(self, code, venue):
        super().__init__(f"{code}: {venue}")
        self.code = code


_MANIFEST_PATH = "manager/credentials.ui.json"   # = lib/venue_wiring._CRED_MANIFEST_PATH (the UI's binds)


def _manifest_ids():
    try:
        ids = load_json(_MANIFEST_PATH).get("ids")
    except (OSError, ValueError, AttributeError):
        return set()
    return {str(i).lower() for i in ids} if isinstance(ids, list) else set()


def _original(candidates):
    """The one of `candidates` that is this machine's own, by what the machine recorded — accounts.json
    first, then the UI's bind manifest; None when neither tells one (no guess by name or number)."""
    pool = list(candidates)
    for known in (set(_listed()), _manifest_ids()):
        hit = [a for a in pool if a in known]
        if len(hit) == 1:
            return hit[0]
        if hit:
            pool = hit
    return None


def unrunnable(ids):
    """The ids among `ids` (bound accounts, none asleep) no reconciler is started for — only a hand
    edit of .env gets one, the original keeps running (Wei 12-12, coexist spec §6 Q5): a broker this
    OS cannot run, a second bare id (two would share every legacy path, the reconciler's lock
    included) and a second account of a one-per-machine venue. Which one is the original comes from
    accounts.json, then the bind manifest (_original); when neither tells, none of them runs: a
    guess could stop the account that has been trading and start the hand-written one."""
    out = [a for a in ids if not os_supported(venue_of(a))]
    for group in ([a for a in ids if not is_scoped(a) and a not in out],
                  *([a for a in ids if venue_of(a) == v and a not in out]
                    for v in sorted({venue_of(a) for a in ids if one_per_machine(venue_of(a))}))):
        group = [a for a in group if a not in out]
        if len(group) > 1:
            keep = _original(group)
            out += [a for a in group if a != keep]
    return sorted(out)


def accounts():
    """{id: {venue, name, kind, paths, bound}} — accounts.json's rows, plus any account with a key in
    .env the file does not list (default name, `normal`); `bound` = its key is in .env (a TW broker:
    its name pair, as the runtime's _account_rows reads it — env_accounts)."""
    keyed = env_accounts(parse_env())
    out = {}
    for acct, row in _listed().items():
        out[acct] = {"venue": venue_of(acct), "name": str(row.get("name") or ""),
                     "kind": row.get("kind") if row.get("kind") in KINDS else "normal",
                     "paths": "scoped" if is_scoped(acct) else "legacy", "bound": acct in keyed}
    for acct in sorted(keyed):
        if acct not in out:
            out[acct] = {"venue": venue_of(acct), "name": "", "kind": "normal",
                         "paths": "scoped" if is_scoped(acct) else "legacy", "bound": True}
    for acct in sorted(out, key=lambda a: (_seq(a), a)):   # = runtime/portfolio_reporter.account_names
        if not out[acct]["name"]:
            out[acct]["name"] = default_name(venue_of(acct), out)
    return out


def _label(venue):
    try:
        from lib import venue_traits
        return venue_traits.get(venue_of(venue), "account_name") or venue_traits.get(venue_of(venue), "label") or venue
    except ImportError:
        return venue


def _taken(name, rows, except_id=None):
    key = name.casefold()
    return any(a != except_id and str(r.get("name") or "").casefold() == key for a, r in rows.items())


def default_name(venue, rows):
    """The exchange's name; `Binance 2` when an account here has it, then the lowest free number — a stored name
    never moves when another account goes."""
    label, n = _label(venue), 1
    name = label
    while _taken(name, rows):
        n += 1
        name = f"{label} {n}"
    return name


def clean_name(name, rows, except_id=None):
    """The name as stored; ValueError when it is empty, over NAME_MAX characters, carries a control
    character or a line break, or another account here has it (case ignored)."""
    name = str(name or "").strip()
    if not 1 <= len(name) <= NAME_MAX:
        raise ValueError(f"an account name is 1–{NAME_MAX} characters")
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in name):
        raise ValueError("an account name has no control character or line break")
    if _taken(name, rows, except_id):
        raise ValueError("another account on this machine has that name")
    return name


def _write_accounts(rows, seq):
    doc = {"v": 1, "accounts": {a: {k: r[k] for k in ("venue", "name", "kind", "paths", "created_at")}
                                for a, r in rows.items()}, "next_seq": seq}
    os.makedirs(os.path.dirname(ACCOUNTS_PATH), exist_ok=True)
    tmp = f"{ACCOUNTS_PATH}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    atomic_replace(tmp, ACCOUNTS_PATH)


ACCOUNTS_LOCK_PATH = "manager/accounts.json.lock"
ACCOUNTS_LOCK_WAIT_S = 30


class _accounts_lock:
    """Every read-modify-write of accounts.json holds it, across processes: two adds at once would
    hand out one id twice and the later write drop the other."""

    def __enter__(self):
        os.makedirs(os.path.dirname(ACCOUNTS_LOCK_PATH), exist_ok=True)
        self.fh = open(ACCOUNTS_LOCK_PATH, "a+")
        deadline = time.time() + ACCOUNTS_LOCK_WAIT_S
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.time() >= deadline:
                    self.fh.close()
                    raise TimeoutError(f"{ACCOUNTS_LOCK_PATH} held past {ACCOUNTS_LOCK_WAIT_S}s")
                time.sleep(0.05)

    def __exit__(self, *exc):
        self.fh.close()  # closing drops the lock
        return False


def _rows_for_write():
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    listed = _listed()
    rows = {}
    for acct, r in accounts().items():
        rows[acct] = {"venue": r["venue"], "name": r["name"], "kind": r["kind"], "paths": r["paths"],
                      "created_at": str((listed.get(acct) or {}).get("created_at") or now)}
    return rows, now


def add_account(venue, name=None, kind="normal"):
    """Hand out the next id for a new account on `venue` and list it (the legacy account goes in
    with it, the first time). Writes accounts.json only; the caller binds the keys. Returns the id;
    AccountRefused(.code = add_refusal's) when that venue takes no other account here."""
    if not _VENUE_ID_RE.match(str(venue or "")):
        raise ValueError(f"not a venue id: {venue!r}")
    if kind not in KINDS:
        raise ValueError(f"kind is one of {KINDS}")
    with _accounts_lock():
        rows, now = _rows_for_write()
        code = add_refusal(venue)
        if code:
            raise AccountRefused(code, venue)
        seq = next_seq()
        acct = f"{venue}__a{seq}"
        if not ACCOUNT_RE.match(acct):
            raise ValueError("no account id left on this machine")
        name = clean_name(name, rows) if name is not None else default_name(venue, rows)
        rows[acct] = {"venue": venue, "name": name, "kind": kind, "paths": "scoped", "created_at": now}
        _write_accounts(rows, seq + 1)
    return acct


def rename_account(account_id, name):
    """A new name for a listed or keyed account (accounts.json is written, nothing else)."""
    with _accounts_lock():
        rows, _ = _rows_for_write()
        if account_id not in rows:
            raise ValueError(f"no account {account_id!r} here")
        rows[account_id]["name"] = clean_name(name, rows, except_id=account_id)
        _write_accounts(rows, next_seq())


def remove_account(account_id):
    """Take a deleted account off the list once its keys are out of .env (the runtime's unbind). Its id
    is never handed out again: next_seq stays. False when it was not listed."""
    with _accounts_lock():
        if account_id not in _listed():
            return False
        rows, _ = _rows_for_write()
        rows.pop(account_id, None)
        _write_accounts(rows, next_seq())
    return True


# ── one exchange account bound once (spec §3.7) ─────────────────────────────
# Binance (specs/binance-sub-and-lead-accounts-2026-12-08): a sub-account has its own uid, so uids tell
# it from the main account; a lead trading portfolio is the owner's — its uid, when its key reads one
# at all, is the main account's, and the public and the private portfolio share it. So the uid only
# tells two `normal` accounts apart: a lead account is never refused for a uid, and two keys of one
# lead portfolio are not caught here (live test T-lead ②). The same key value twice always is.

def same_key(venue, a, b):
    """Two keys of `venue` are one: Hyperliquid's is an address, hex in either case (`0xAbC…` = `0xabc…`)."""
    a, b = str(a), str(b)
    return a.lower() == b.lower() if venue == "hyperliquid" else a == b


def bind_refusal(account_id, kind, uid, api_key, others):
    """None, or the code the bind of `account_id` is refused with: SAME_ACCOUNT (its key, or for a
    `normal` account its uid, is another account's of the same venue) or ACCOUNT_ID_UNREADABLE (a
    `normal` account whose uid did not read). `others` = {account id: {"kind", "uid", "key"}} — the
    accounts already bound here (bind_others())."""
    venue = venue_of(account_id)
    peers = {a: o for a, o in (others or {}).items() if a != account_id and venue_of(a) == venue}
    if api_key and any(o.get("key") and same_key(venue, o["key"], api_key) for o in peers.values()):
        return "SAME_ACCOUNT"
    if kind == "lead":
        return None
    if uid is None or str(uid) == "":
        return "ACCOUNT_ID_UNREADABLE"
    for o in peers.values():
        if (o.get("kind") or "normal") == "normal" and o.get("uid") is not None and str(o["uid"]) == str(uid):
            return "SAME_ACCOUNT"
    return None


def bind_others(path=".env", seed_path="manager/ledger_seed.json"):
    """{account id: {"kind", "uid", "key"}} of the accounts bound here: kind from accounts.json, the uid
    each account's book recorded (the seed's `venue_account`, keyed by account id), its key from .env."""
    raw = parse_env(path)
    keys = env_accounts(raw)
    listed = _listed()
    try:
        seed = load_json(seed_path)
    except (OSError, ValueError):
        seed = {}
    recs = seed.get("venue_account") if isinstance(seed, dict) else None
    recs = recs if isinstance(recs, dict) else {}
    out = {}
    for acct, key in keys.items():
        rec = recs.get(acct) if isinstance(recs.get(acct), dict) else {}
        kind = (listed.get(acct) or {}).get("kind")
        out[acct] = {"kind": kind if kind in KINDS else "normal", "uid": rec.get("id"), "key": key}
    return out


# ── per-account files (spec §4.3) ────────────────────────────────────────────

def p(path, account=None):
    """Where one account's copy of a workspace-relative state/ or manager/ file lives: the legacy
    account (and a process for none) keeps today's path; `binance__a2` gets
    state/accounts/binance__a2/… or manager/accounts/binance__a2/…."""
    account = account if account is not None else current()
    if not account or not is_scoped(account):
        return path
    head, sep, rest = str(path).partition("/")
    if head not in ("state", "manager") or not sep or not rest:
        raise ValueError(f"accounts.p: not a state/ or manager/ path: {path!r}")
    return f"{head}/accounts/{account}/{rest}"
