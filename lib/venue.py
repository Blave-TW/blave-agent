"""Bind a trading venue from chat — the pasted keys go to the platform runtime's
own `.env` writer (`command_listener._cmd_credentials`: flock against
first-boot, atomic 0600 write, other-venue eviction, `credentials.ui.json`
manifest, rebind halt), so a chat bind and a web bind leave the machine in the
identical state. Never write `.env` by hand: a hand-written pair is invisible
to `lib/venue_wiring` (not in the manifest) and skips the eviction/halt path.

Only venues with shipped `lib/account_*` + `lib/order_*` (web CX_VENUES crypto
group). Taiwan brokers have their own onboarding docs, paper has no keys, and
any other exchange is bound from the web 自動下單 page.

Nothing here returns or logs a key value.
"""
import importlib.util
import os
import re

from lib import venue_traits

# half-updated workspace: an older lib/venue_traits.py (the update keeps one the user edited) has no
# venue_of — one exchange account per machine then
def _one_account_venue_of():
    if os.environ.get("BLAVE_ACCOUNT"):
        raise ImportError("lib/venue_traits.py predates exchange accounts: this account's process cannot run on it")
    return lambda v: v


venue_of = getattr(venue_traits, "venue_of", None) or _one_account_venue_of()

VENUES = {
    "binance": ("API_KEY", "SECRET_KEY"),
    "bingx": ("API_KEY", "SECRET_KEY"),
    "okx": ("API_KEY", "SECRET_KEY", "PASSPHRASE"),
    "gateio": ("API_KEY", "SECRET_KEY"),
    "bybit": ("API_KEY", "SECRET_KEY"),
    "stockcoin": ("API_KEY", "SECRET_KEY"),
    "bitget": ("API_KEY", "SECRET_KEY", "PASSPHRASE"),  # classic and UTA (lib/venue_traits)
    "bitunix": ("API_KEY", "SECRET_KEY"),
    "coinw": ("API_KEY", "SECRET_KEY"),
    "kucoin": ("API_KEY", "SECRET_KEY", "PASSPHRASE"),
}
VENUES = {v: k for v, k in VENUES.items() if v not in venue_traits.unverified()}   # not verified: not from chat
_ELSEWHERE = {
    **{v: venue_traits.get(venue_of(v), "reference") for v in
       venue_traits.venues("auto_wire", False) | venue_traits.unverified()},
    "paper": "the web 自動下單 page (paper has no keys)",
    # spec hyperliquid §3.6: never from chat, verified or not — a key refused here is already in the transcript
    "hyperliquid": "the 連接交易所 box on the web or in the desktop app (never from chat; a main wallet key pasted "
                   "anywhere is to be treated as leaked)",
}
_WS_MARK_RE = re.compile(r"\s")


def _workspace():
    return os.path.abspath(
        os.environ.get("BLAVE_AGENT_WORKSPACE")
        or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )


def _runtime_listener():
    """The runtime lives beside the workspace at `<base>/current` (Linux
    `/opt/blave-agent`, Windows `C:\\blave-agent`) — not on sys.path."""
    ws = _workspace()
    path = os.path.join(os.path.dirname(ws), "current", "command_listener.py")
    if not os.path.isfile(path):
        raise RuntimeError(f"platform runtime not found at {path}")
    spec = importlib.util.spec_from_file_location("_blave_runtime_command_listener", path)
    # the module resolves its workspace at import time
    os.environ.setdefault("BLAVE_AGENT_WORKSPACE", ws)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _bound_ids(cl):
    try:
        with open(os.path.join(cl.WORKSPACE, ".env")) as f:
            lines = f.read().splitlines()
    except OSError:
        return set()
    return {i.lower() for i in cl._venue_cred_ids(lines)}


MANY_ACCOUNTS_REFUSAL = (
    "這台有好幾個交易所帳戶,新增或換別家請到自動下單頁的〔新增帳戶〕。"
    "(this machine has several exchange accounts — add one or bind another exchange on the Auto Trading page)")
OLD_RUNTIME_REFUSAL = (
    "這台有好幾個交易所帳戶,目前的系統版本還不能從聊天換金鑰;請到自動下單頁的帳戶卡換。"
    "(this machine has several exchange accounts and its runtime cannot replace a key from chat yet — "
    "use the account's card on the Auto Trading page)")


def _several_accounts_target(vid, cl):
    """None on a machine with one exchange account (the bind is as before). With several (spec
    multi-account-per-host v3 §3.6 M7): the original account's id when `vid` is its exchange — chat only
    replaces that account's key — else ValueError; also ValueError while the runtime takes no account
    (its bind would evict every other account's keys)."""
    try:
        from lib import accounts
    except ImportError:
        return None
    if not accounts.multi_account():
        return None
    legacy = [a for a, r in accounts.accounts().items() if r.get("bound") and not accounts.is_scoped(a)]
    if legacy != [vid]:
        raise ValueError(MANY_ACCOUNTS_REFUSAL)
    if getattr(cl, "ACCOUNTS_CAPS", 0) < 1:
        raise ValueError(OLD_RUNTIME_REFUSAL)
    return vid


def bind(venue_id, env):
    """Bind `venue_id` with `env` = {"{ID}_API_KEY": ..., "{ID}_SECRET_KEY": ...,
    ("{ID}_PASSPHRASE": ... for okx)}. Exactly this venue's key names, nothing
    else. Returns a summary without key values: {"venue", "written" (env
    names), "bound" (venue ids with a complete pair in `.env`), "evicted"
    (venue ids the bind replaced — trading was halted for them), "paused" (this is
    the machine's first real account and strategies that order by themselves are
    scheduled: trading was paused first), "paused_strategies" (their names; empty
    while "paused" = the schedule could not be read)}."""
    try:  # writes .env: Stop in the chat never kills this process (lib/guard)
        from lib import guard
        guard.mark_money_process()
    except ImportError:
        pass
    vid = str(venue_id or "").strip().lower()
    # Desktop app: binding a real exchange is the user's own act on the app's
    # connect screen (自動下單 › 連接帳戶), which checks the key's permissions
    # with the exchange first. A key pasted in chat is not bound here.
    if os.environ.get("BLAVE_AGENT_LOCAL") == "1" and vid in VENUES:
        raise ValueError(
            "在電腦版,真實交易所要由你自己在 app 的「自動下單 › 連接帳戶」綁定,聊天裡貼的金鑰不會被存下來 "
            "(on the desktop app a real exchange is connected by the user on the Auto Trading page — "
            "a key pasted in chat is not saved)")
    if vid in _ELSEWHERE:
        raise ValueError(f"{vid} is not bound from chat — see {_ELSEWHERE[vid]}")
    if vid not in VENUES:
        raise ValueError(
            f"unknown venue {vid!r}; chat binding supports {', '.join(VENUES)} — "
            "other exchanges are bound from the web 自動下單 page"
        )
    if not isinstance(env, dict):
        raise ValueError("env must be a dict of {ENV_NAME: value}")
    want = [f"{vid.upper()}_{s}" for s in VENUES[vid]]
    got = {str(k).strip().upper(): v for k, v in env.items()}
    missing = [k for k in want if not got.get(k)]
    extra = sorted(set(got) - set(want))
    if missing or extra:
        raise ValueError(f"env must hold exactly {want}; missing={missing} extra={extra}")
    for k in want:
        v = got[k]
        if not isinstance(v, str) or not v.isascii() or _WS_MARK_RE.search(v):
            raise ValueError(f"{k}: value must be a single ASCII token (no whitespace)")

    cl = _runtime_listener()
    args = {"env": {k: got[k] for k in want}}
    account = _several_accounts_target(vid, cl)
    if account:
        args["account"] = account
    # bound set from .env pairs, not the manifest: a pre-manifest machine has no
    # manifest yet, but the runtime evicts + halts the old venue all the same
    before = _bound_ids(cl)
    ack = cl._in_workspace(cl._cmd_credentials, args)
    ack = ack if isinstance(ack, dict) else {}   # an older runtime answers a string, or without these fields
    bound = _bound_ids(cl)
    return {
        "venue": vid,
        "written": want,
        "bound": sorted(bound),
        "evicted": sorted(before - bound),
        "paused": ack.get("first_bind_paused") is True,
        "paused_strategies": list(ack.get("first_bind_strategies") or []),
    }
