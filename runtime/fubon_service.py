"""富邦 (Fubon) futures: what binds it on this computer and when its worker may run. Desktop only — 富邦 takes
logins from Taiwan IPs alone, so no cloud host binds it and there is no systemd unit or cloud store.

Wanted = open for reading (venue_traits.readable), 富邦 bound through the connect flow (the `vault:`
stand-ins in .env), the connect flow finished, and no STOP record (a failed login stays stopped until the user confirms
one). The supervisor (runtime/fubon_local.py) asks wanted(), plus "the app handed the credentials over".

Credential store (= lib/fubon_vault, which the worker resolves through): the API key, certificate password and
national id are never written to a file here. store() puts the certificate in credentials/fubon.pfx and the stand-ins in
.env through command_listener's credentials path (backup, eviction and the unattended / team refusals are its own); that
path refuses any other `fubon_*` write, whatever sent it and whether or not the gate is open (bind_gate). The rest
stays in the app's encrypted store and reaches the worker on stdin.

Never logs an env value or a secret.
"""
import hashlib
import json
import os
import sys
import threading
import time

import atomic_file
import venue_traits

WORKSPACE = os.environ.get("BLAVE_AGENT_WORKSPACE", "/opt/blave-agent/workspace")
VENUE = "fubon"
WORKER = os.path.join("lib", "fubon_worker.py")
LOGIN_STOPPED = os.path.join("state", "fubon_login_stopped.json")  # = lib/fubon_vault.LOGIN_STOPPED_PATH
# written by the connect flow's last step (fubon_connect.run_finish), gone on a rebind or an unbind (= lib/fubon_worker
# WANTED_PATH): no worker until a login passed, so an account 富邦 has not opened yet never becomes a STOP and its P1
WANTED = os.path.join("state", "fubon_worker_wanted.json")
ADDED = os.path.join("state", "fubon_added.json")   # {account}: 富邦 added beside other accounts and its flow has not finished
SNAPSHOT = "fubon_account.json"  # in state/; = lib/fubon_worker.OUT_PATH
# = lib/fubon_vault.SECRETS / PW_PREFIX (names locked, lowercase)
SECRETS = ("fubon_api_key", "fubon_ca_password", "fubon_person_id")
PW_PREFIX = "vault:"
_PENDING = {"env": None}  # the .env lines store() is writing right now (bind_gate)
STATUS_LOCK = threading.Lock()  # state/fubon_connect.json: fubon_connect writes it, drop() removes it


def fingerprint(api_key, person_id):
    """= lib/fubon_vault.fingerprint (tests/check_fubon_local.py compares the two)."""
    return hashlib.sha256(f"fubon-vault-v1\0{api_key}\0{person_id}".encode()).hexdigest()[:16]


def paths(workspace=None):
    ws = workspace or WORKSPACE
    cred = os.path.join(os.path.dirname(ws), "credentials")
    return {"cred": cred, "pfx": os.path.join(cred, "fubon.pfx"), "env": os.path.join(ws, ".env"),
            "state": os.path.join(ws, "state"), "worker": os.path.join(ws, WORKER)}


def bound_env(api_key, person_id, workspace=None):
    """= lib/fubon_vault.bound_env: the lines a connect-flow bind writes."""
    return {"fubon_api_key": PW_PREFIX + fingerprint(api_key, person_id),
            "fubon_ca_password": PW_PREFIX + "ca", "fubon_person_id": PW_PREFIX + "id",
            "fubon_ca_path": paths(workspace)["pfx"]}


def env_values(workspace):
    """{name (casefolded): value} of .env; FileNotFoundError / OSError / ValueError pass through."""
    out = {}
    for line in atomic_file.read_bytes(os.path.join(workspace, ".env")).decode("utf-8").splitlines():
        k, sep, v = line.strip().partition("=")
        if sep and not k.startswith("#"):
            out[k.strip().casefold()] = v.strip().strip("'\"")
    return out


def bound(workspace):
    """True: the stand-ins the connect flow writes are in .env. An .env that cannot be read (Windows mid-replace past
    the retries, a decode error) = None: unknown, nothing started and nothing stopped on it."""
    try:
        env = env_values(workspace)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return None
    return all(str(env.get(k) or "").startswith(PW_PREFIX) for k in SECRETS)


def names_ours(names):
    """Any of these credential names is 富邦's (`fubon_api_key`, `FUBON__A2_API_KEY`)."""
    return any(str(n).casefold().startswith("fubon_") for n in names)


def bind_gate(env):
    """command_listener's credentials paths, every mode, any `fubon_*` name: written only by store(), for exactly the
    lines it staged. Raises ValueError otherwise (nothing written)."""
    want = _PENDING["env"]
    if not want or {k.casefold(): v for k, v in env.items()} != want:
        raise ValueError("富邦期貨只能在電腦版的連接帳戶流程綁定 (Fubon is bound from the desktop app's connect flow only)")


def mark_added(workspace, account):
    """ADDED for this account id, or gone (None); raises OSError when it cannot be (= sinopac_service.mark_added)."""
    path = os.path.join(workspace, ADDED)
    if account is None:
        return _remove(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with atomic_file.replacing(path, encoding="utf-8") as f:
        json.dump({"at": int(time.time()), "account": account}, f)


def _write_private(path, data):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with atomic_file.replacing(path, "wb", perm=0o600) as f:
        f.write(data)


def store(bundle, pfx, workspace=None, account=None):
    """Bind 富邦 from a checked bundle {api_key, person_id, ca_password} and the certificate bytes (opened with the
    password by the caller, before this). Certificate first, then .env through _cmd_credentials; a failure there drops
    the files again, leaving the machine unbound. The credentials ack's result (its `account`: the id an added 富邦 got)."""
    p = paths(workspace)
    env = bound_env(bundle["api_key"], bundle["person_id"], workspace)
    import command_listener
    # asked before anything goes: a refusal (UPDATE_APP, ACCOUNT_MISMATCH) leaves the certificate and the worker's
    # files here
    args = command_listener.broker_store_args(VENUE, env, account)
    # a rebind starts the connect flow over: no worker until its login passed again, and the old key's snapshot is not
    # read as the new one's
    _remove(os.path.join(os.path.dirname(p["state"]), WANTED), os.path.join(p["state"], SNAPSHOT))
    _write_private(p["pfx"], pfx)
    try:
        _PENDING["env"] = env
        try:
            if "account" in args:
                return command_listener._in_workspace(command_listener._cmd_credentials, args, _channel=True)
            return command_listener._cmd_credentials(args)
        finally:
            _PENDING["env"] = None
    except BaseException:
        _drop_files(p)
        raise


def _remove(*files):
    for path in files:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


def _remove_logged(*files):
    for path in files:
        try:
            _remove(path)
        except OSError as e:
            print(f"[fubon_service] {os.path.basename(path)} not removed ({type(e).__name__})", file=sys.stderr)


def _worker_files(p):
    """What lib/fubon_worker.py writes about the bound account and its logins."""
    return [os.path.join(p["state"], n) for n in (SNAPSHOT, os.path.basename(LOGIN_STOPPED), "fubon_login_retry.json",
                                                  "fubon_login_ok.json", "fubon_probe.json", "fubon_recovered.json")]


def _drop_files(p):
    _remove_logged(p["pfx"], os.path.join(os.path.dirname(p["state"]), WANTED), *_worker_files(p))


def _open():
    return venue_traits.readable(VENUE)


def sweep_unbound(workspace):
    """After a worker (or a 「確認登入」) ended: unbound while it was logged in, it may have written its files once more on
    its way out. Never the certificate: a bind stores that before .env says bound. Gate shut: nothing here started a
    worker, so files of these names are not ours."""
    if _open() and bound(workspace) is False:
        _remove_logged(*_worker_files(paths(workspace)))


def drop(names=None, workspace=None):
    """Unbind / eviction: the certificate, the account snapshot, the STOP / retry / login records (a rebind must not start
    stopped), the added mark, the connect flow's status. The futures-enabled marker stays (venue_traits bound_marker). The worker leaves
    by itself once .env loses its stand-ins; what it writes until then: sweep_unbound. `names` (credentials_remove): only
    when they are 富邦's."""
    if names is not None and not names_ours(names):
        return
    p = paths(workspace)
    _drop_files(p)
    _remove_logged(os.path.join(os.path.dirname(p["state"]), ADDED))
    with STATUS_LOCK:
        _remove_logged(os.path.join(p["state"], "fubon_connect.json"))


def wanted(workspace):
    """(wanted, why not). None = .env unreadable this time: neither start nor stop."""
    if not _open():
        return False, "富邦 futures not open"
    keys = bound(workspace)
    if keys is None:
        return None, ".env unreadable"
    if not keys:
        return False, "富邦 not bound through the connect flow"
    if not os.path.exists(os.path.join(workspace, WANTED)):
        return False, "富邦 connect flow not finished"
    if os.path.exists(os.path.join(workspace, LOGIN_STOPPED)):
        return False, "富邦 login stopped until the user confirms one"
    return True, None
