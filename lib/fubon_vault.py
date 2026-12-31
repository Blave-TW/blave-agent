"""富邦 futures: when this machine last sent an order, and how long the worker's position read lags it.

manager/flatten reads ORDER_SETTLE_S and last_order_at here (lib.venue_traits snapshot_settle_wait);
lib/fubon_worker writes the marker right before every place_order and holds its own reads to it;
lib/account_fubon refuses a position read that started too soon after it.
The worker's login credentials are resolved here too (the section at the end).
Stdlib only (winreplace aside), imported as lib.fubon_vault.
"""
import hashlib
import json
import logging
import os
import time

try:
    if __package__ == "lib":  # never a same-named file elsewhere on sys.path
        from lib.winreplace import atomic_replace, read_retry
    else:  # loaded with lib/ itself on sys.path
        from winreplace import atomic_replace, read_retry
except ImportError:  # half-updated workspace (lib/winreplace.py not landed): one plain read
    atomic_replace = os.replace

    def read_retry(read, *args, **kwargs):
        return read(*args, **kwargs)


# the names the pages show (shell: the positions table)
_PRODUCTS = {"TXF": ("大台", "Full-size TAIEX"), "MXF": ("小台", "Mini TAIEX"), "TMF": ("微台", "Micro TAIEX")}


def product(symbol, lang):
    """What the user reads for `symbol` (a root or a month code); one not known: its root as it is."""
    root = str(symbol).upper()[:3]
    return _PRODUCTS.get(root, (root, root))[lang == "en"]


# The one settle window every 富邦 reader and the worker use — never restate the number elsewhere. The test
# environment showed a fill in 55-72 ms (2 samples); that is not the real account's lag, so 永豐's 20 s stands
# until it is measured there (at least twice the largest of 20 samples).
ORDER_SETTLE_S = 20
LAST_ORDER_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "state", "fubon_last_order_at")
# the worker's failed-login record (lib/fubon_worker STOP_PATH): only the user's --once clears it
LOGIN_STOPPED_PATH = os.path.join(os.path.dirname(LAST_ORDER_PATH), "fubon_login_stopped.json")
MARKER_UNREADABLE_MAX_S = ORDER_SETTLE_S * 15
_last_order_mem = 0.0
_marker_unreadable_since = None


class MarkerUnreadable(RuntimeError):
    pass


def _read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def mark_order_sent():
    """Raises OSError when the marker cannot be written: the worker then does not send (a send
    the other processes cannot see is one they may read as flat)."""
    global _last_order_mem
    _last_order_mem = time.time()
    os.makedirs(os.path.dirname(LAST_ORDER_PATH), exist_ok=True)
    tmp = f"{LAST_ORDER_PATH}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(repr(_last_order_mem))
    atomic_replace(tmp, LAST_ORDER_PATH)


def last_order_at():
    """Unix time of the last 富邦 futures send on this machine, 0.0 if none. A marker that is there
    but unreadable counts as a send just now (nothing reads as settled); past
    MARKER_UNREADABLE_MAX_S it raises MarkerUnreadable."""
    global _marker_unreadable_since
    try:
        disk = float(read_retry(_read_text, LAST_ORDER_PATH).strip() or 0)
    except FileNotFoundError:
        disk = 0.0
    except ValueError:  # not a number: when it was written still bounds the send, and expires
        try:
            disk = os.path.getmtime(LAST_ORDER_PATH)
        except OSError:
            disk = time.time()
    except OSError as e:
        now = time.time()
        if _marker_unreadable_since is None:
            _marker_unreadable_since = now
        if now - _marker_unreadable_since > MARKER_UNREADABLE_MAX_S:
            raise MarkerUnreadable(
                f"富邦下單紀錄 {LAST_ORDER_PATH} 已 {int(now - _marker_unreadable_since)} 秒讀不到"
                f"({type(e).__name__}),富邦部位無法確認是否已更新 / the 富邦 last-order marker has "
                f"been unreadable for {int(now - _marker_unreadable_since)} s") from e
        logging.warning(f"fubon: last-order marker unreadable ({type(e).__name__}) — read as a send now")
        return max(now, _last_order_mem)
    _marker_unreadable_since = None
    return max(disk, _last_order_mem)


def login_stopped():
    """A failed worker login has stopped 富邦: nothing logs in or trades there until the user confirms."""
    return os.path.exists(LOGIN_STOPPED_PATH)


def settled_at():
    """The earliest a position read may START and still be trusted to show every send so far."""
    last = last_order_at()
    return last + ORDER_SETTLE_S if last else 0.0


# ── credentials ──────────────────────────────────────────────────────────────
# Desktop only: the app's encrypted store keeps them and the daemon hands them to the worker alone as ONE stdin line
# (BLAVE_FUBON_STDIN=1) — never a file, never the environment. .env holds `vault:` stand-ins under the four locked
# names, so bound / unbind / eviction see the binding, and the certificate's path.
_BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PFX = os.path.join(_BASE, "credentials", "fubon.pfx")
PW_PREFIX = "vault:"
SECRETS = ("fubon_api_key", "fubon_ca_password", "fubon_person_id")
STDIN_FLAG = "BLAVE_FUBON_STDIN"
_LOCAL = None


class NotBound(ValueError):
    """富邦 is not bound through the connect flow here: nothing to log in with, and no login stop."""


class NotHandedOver(NotBound):
    """The app has not given the daemon the credentials yet — wait, never a login stop."""


def fingerprint(api_key, person_id):
    """.env's fubon_api_key stand-in: the account identity (command_listener._account_identity)
    hashes values, so a constant would make every rebind look alike. = runtime/fubon_service."""
    return hashlib.sha256(f"fubon-vault-v1\0{api_key}\0{person_id}".encode()).hexdigest()[:16]


def bound_env(api_key, person_id):
    """The .env lines a connect-flow bind writes (runtime/fubon_service.bound_env)."""
    return {"fubon_api_key": PW_PREFIX + fingerprint(api_key, person_id),
            "fubon_ca_password": PW_PREFIX + "ca", "fubon_person_id": PW_PREFIX + "id", "fubon_ca_path": PFX}


def read_stdin_line(fd=0, limit=8192):
    """One line off the raw fd, byte by byte: the rest of the pipe stays for the worker's
    stop-on-EOF watch (= lib/president_vault.read_stdin_line)."""
    out = bytearray()
    while len(out) < limit:
        b = os.read(fd, 1)
        if not b or b == b"\n":
            break
        out += b
    return out.decode("utf-8", "replace").strip()


def take_local_line():
    """The daemon's line, read once, before anything else reads stdin."""
    global _LOCAL
    if _LOCAL is None and os.environ.get(STDIN_FLAG) == "1":
        os.environ.pop(STDIN_FLAG, None)  # read once; a child of ours must not wait on it
        try:
            d = json.loads(read_stdin_line() or "{}")
        except (OSError, ValueError):
            d = {}
        _LOCAL = {k: d[k] for k in SECRETS if k in d} if isinstance(d, dict) else {}
    return _LOCAL or {}


def resolve(env):
    """{fubon_api_key, fubon_ca_password, fubon_person_id, fubon_ca_path} for a connect-flow binding. NotBound: no
    stand-ins in .env / NotHandedOver: nothing handed over yet (a cloud host always: nothing there ever hands
    any over). ValueError: what was handed over is another binding's — the user connects again."""
    env = {k.casefold(): v for k, v in env.items()}
    if not all(str(env.get(k) or "").startswith(PW_PREFIX) for k in SECRETS):
        raise NotBound("富邦 is not bound through the connect flow (.env holds no stand-ins)")
    v = take_local_line()
    if not all(isinstance(v.get(k), str) and v.get(k) for k in SECRETS):
        raise NotHandedOver("the Blave app has not handed over the 富邦 credentials")
    if env["fubon_api_key"] != PW_PREFIX + fingerprint(v["fubon_api_key"], v["fubon_person_id"]):
        raise ValueError("富邦 credentials do not match this machine's binding — connect 富邦 again")
    return {**{k: v[k] for k in SECRETS}, "fubon_ca_path": PFX}
