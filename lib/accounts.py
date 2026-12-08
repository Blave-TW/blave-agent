"""Exchange accounts on one machine (spec multi-account-per-host v3 §3, §4.4).

The venue a machine was bound to before it had a second account is the legacy account: its id is the
venue id (`binance`) and its keys keep the standard names (`BINANCE_API_KEY`). Accounts added later get
`<venue>__a<n>` and keep their keys under that id upper-cased (`BINANCE__A2_API_KEY`), a name no lib
reads, so an older lib never trades them.

read() is the one way lib/ and manager/ read .env (tests/check_env_single_entry.py). A process started
for one account (BLAVE_ACCOUNT) gets that account's keys only, under the standard names; any other
process gets the whole file, as before. platform_env() is the Blave data key, whatever the account.

Amounts: `amounts` keeps every member, valued at the legacy account's share; `allocations`
{name: {account: dollars}} carries the other accounts' shares. A machine with one account has no
`allocations` and every function here returns what `amounts` says.
"""
import hashlib
import json
import os
import re

try:
    from lib.winreplace import load_json, read_retry
except ImportError:  # half-updated workspace (lib/winreplace.py without load_json): no read retry
    def read_retry(read, *args, **kwargs):
        return read(*args, **kwargs)

    def load_json(path, **open_kw):
        with open(path, **open_kw) as f:
            return json.load(f)

ENV_ACCOUNT = "BLAVE_ACCOUNT"
ACCOUNT_RE = re.compile(r"^[a-z0-9]{2,20}(__a[0-9]{1,3})?$")
_SCOPED_RE = re.compile(r"^([a-z0-9]{2,20})__a([0-9]{1,3})$")
_SCOPED_KEY_RE = re.compile(r"^([A-Za-z0-9]+)__A([0-9]{1,3})_(.+)$", re.IGNORECASE)
_API_KEY_RE = re.compile(r"^([A-Za-z0-9_]+)_API_KEY$", re.IGNORECASE)
_NOT_VENUE = ("BLAVE", "DATA_")
# the second names a venue's libs also read (lib/order_gateio, lib/account_gateio)
_ALIAS_PREFIXES = {"gateio": ("GATE",)}
_DEMO_NAMES = {"gateio": ("GATEIO_DEMO", "GATE_DEMO")}
_PATHS = ("manager/portfolio_config.json", "manager/amounts.ui.json")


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


def _cred_prefixes(raw):
    """Upper-case prefixes whose rows are an exchange account's: every venue with a key in `raw`
    that lib knows, every scoped account's venue, and their alias names."""
    known = _known_venues()
    out = set()
    for k in raw:
        m = _SCOPED_KEY_RE.match(k)
        if m:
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
    if is_scoped(account_id):
        n = _SCOPED_RE.match(account_id).group(2)
        for k, v in raw.items():
            m = _SCOPED_KEY_RE.match(k)
            if m and m.group(1).upper() == up and m.group(2) == n:
                out[f"{up}_{m.group(3)}"] = v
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


def env_accounts(raw):
    """{account id: its API key value} for every account with a key in `raw`."""
    known, out = _known_venues(), {}
    for k, v in raw.items():
        if not v:
            continue
        m = _SCOPED_KEY_RE.match(k)
        if m:
            if m.group(3).upper() == "API_KEY":
                out[f"{m.group(1).lower()}__a{m.group(2)}"] = v
            continue
        m = _API_KEY_RE.match(k)
        if m:
            p = m.group(1).upper()
            vid = next((v_ for v_, al in _ALIAS_PREFIXES.items() if p in al), p.lower())
            if not p.startswith(_NOT_VENUE) and vid in known and ACCOUNT_RE.match(vid):
                out.setdefault(vid, v)
    return out


def fingerprint(value):
    return hashlib.sha256(str(value).encode()).hexdigest()


_index = {"stamp": None, "by_fp": {}, "scoped": False}


def _key_index(path=".env"):
    """{fingerprint: {account ids}} of .env, recomputed when the file changes."""
    try:
        st = os.stat(path)
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    if stamp != _index["stamp"] or stamp is None:
        by_fp = {}
        accts = env_accounts(parse_env(path))
        for acct, value in accts.items():
            by_fp.setdefault(fingerprint(value), set()).add(acct)
        _index.update(stamp=stamp, by_fp=by_fp, scoped=any(is_scoped(a) for a in accts))
    return _index


def key_owners(venue, env):
    """The accounts of `venue` whose API key is the one in `env` (the key the order lib sends with),
    found by the key's value — never by a name or marker in `env`. Empty = no registered account's."""
    value = next((env.get(n) for n in _api_key_names(venue) if (env or {}).get(n)), None)
    if not value:
        return set()
    owners = _key_index()["by_fp"].get(fingerprint(value), set())
    return {a for a in owners if venue_of(a) == venue}


def _config_allocations():
    for path in reversed(_PATHS):  # the UI mirror wins, as in lib.portfolio.load_portfolio_config
        try:
            raw = load_json(path)
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict) and isinstance(raw.get("allocations"), dict):
            return raw["allocations"]
    return {}


def multi_account():
    """True on a machine with more than its legacy account: a scoped account's key in .env, or
    `allocations` saved. False on every machine before multi-account."""
    return bool(_key_index()["scoped"] or _config_allocations())


# ── amounts ──────────────────────────────────────────────────────────────────

def _float(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _scoped_cells(allocations, name):
    row = (allocations or {}).get(name)
    if not isinstance(row, dict):
        return {}
    return {a: _float(v) for a, v in row.items() if is_scoped(a)}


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
