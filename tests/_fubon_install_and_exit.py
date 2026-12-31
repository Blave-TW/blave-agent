"""The 富邦 worker on a real computer: pinned packages, a home folder with Chinese and spaces in its name, and nothing left
running once the app is gone. Real parts: the bundled Python, a venv, runtime/local_daemon.py and every command the app
sends it, the installed SDK's import, the worker's own process. Not real: the SDK's one constructor call in the copied
worker answers from STANDIN below, so nothing is asked of a broker. No account, no key, no order.

Not a check_*.py: it downloads the pinned packages (about 3 minutes). .github/workflows/fubon-windows.yml runs it.
Run: <bundled python> tests/_fubon_install_and_exit.py
"""
import base64
import hashlib
import hmac
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NT = os.name == "nt"
DEPS = ("cryptography", "requests", "pandas", "numpy", "python-dotenv")
KEY, PERSON, PW = "test-key-1", "A123456789", "pw 1"
STANDIN = '''import ctypes, json, os, time
from types import SimpleNamespace as NS

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "standin.jsonl")


def note(ev, **kw):
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(kw, ev=ev, pid=os.getpid())) + "\\n")


def loaded():
    """Full paths of the DLLs in this process (Windows)."""
    if os.name != "nt":
        return []
    k, w = ctypes.WinDLL("kernel32"), ctypes.wintypes
    k.K32EnumProcessModules.argtypes = [w.HANDLE, ctypes.POINTER(w.HMODULE), w.DWORD, ctypes.POINTER(w.DWORD)]
    k.GetCurrentProcess.restype = w.HANDLE
    k.GetModuleFileNameW.argtypes = [w.HMODULE, w.LPWSTR, w.DWORD]
    mods, need = (w.HMODULE * 4096)(), w.DWORD()
    k.K32EnumProcessModules(k.GetCurrentProcess(), mods, ctypes.sizeof(mods), ctypes.byref(need))
    out, buf = [], ctypes.create_unicode_buffer(32768)
    for m in mods[: need.value // ctypes.sizeof(w.HMODULE)]:
        k.GetModuleFileNameW(m, buf, len(buf))
        out.append(buf.value)
    return out


def ok(data):
    return NS(is_success=True, message=None, data=data)


class Api:
    def __init__(self):
        import fubon_neo
        # the Visual C++ runtime (vcruntime140, msvcp140, …); msvcp_win.dll is Windows' own
        dlls = [p for p in loaded() if re.match(r"(vcruntime|msvcp|concrt)\\d", os.path.basename(p).lower())]
        note("made", sdk=os.path.abspath(fubon_neo.__file__), dlls=dlls)
        self.futopt_accounting = NS(query_single_position=lambda a: ok([]), query_margin_equity=lambda a: ok([
            NS(currency="TWD", today_equity=500000.0, available_margin=400000.0, initial_margin=0.0, maintenance_margin=0.0)]))
        self.futopt = NS(get_order_results=lambda a: ok([]))
        self.marketdata = NS(rest_client=NS(futopt=NS(intraday=NS(tickers=lambda **k: {"data": []}))))
        self.set_on_event = self.set_on_futopt_order = self.set_on_order_futopt_changed = self.set_on_futopt_filled = lambda f: None

    def apikey_login(self, person_id, api_key, cert, cert_pw):
        with open(cert, "rb") as f:
            data = f.read()
        import hashlib
        note("login", cert=cert, sha=hashlib.sha256(data).hexdigest(), same=[person_id, api_key, cert_pw])
        return ok([NS(name="t", branch_no="1", account="1", account_type="futopt")])

    def init_realtime(self):
        pass

    def logout(self):
        note("logout")
'''.replace("import ctypes, json", "import ctypes, ctypes.wintypes, json, re")
fails = 0


def check(cond, msg, detail=None):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + ("" if cond or detail is None else f"  {detail}"), flush=True)
    fails += 0 if cond else 1
    return cond


def outer():
    """A venv of the running Python in a folder named with Chinese and spaces, then this file again inside it."""
    top = os.path.realpath(tempfile.mkdtemp(prefix="fubon-"))
    base = os.path.join(top, "王 小明", "Blave 測試")
    os.makedirs(base)
    py = os.path.join(base, "venv", *(("Scripts", "python.exe") if NT else ("bin", "python")))
    subprocess.run([sys.executable, "-m", "venv", os.path.join(base, "venv")], check=True)
    subprocess.run([py, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *DEPS], check=True)
    try:
        return subprocess.call([py, os.path.abspath(__file__), base])
    finally:
        for _ in range(10):   # Windows: a file is free a moment after its process
            shutil.rmtree(top, ignore_errors=True)
            if not os.path.exists(top):
                break
            time.sleep(1)


def swap(path, old, new):
    with open(path, encoding="utf-8", newline="") as f:
        s = f.read()
    if s.count(old) != 1:
        sys.exit(f"{os.path.basename(path)}: {old!r} is there {s.count(old)} times")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(s.replace(old, new))


def ours(base, script):
    """{pid: MB} of the processes running `script` out of `base` — by command line, so a parent that died hides nothing."""
    if NT:
        ps = ("Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and "
              "$_.CommandLine.Contains($env:MATCH_BASE) -and $_.CommandLine.Contains($env:MATCH_SCRIPT) } | "
              "ForEach-Object { \"$($_.ProcessId) $($_.WorkingSetSize)\" }")
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                           timeout=60, env=dict(os.environ, MATCH_BASE=base, MATCH_SCRIPT=script))
        if r.returncode:
            raise OSError(r.stderr[:200])
        return {int(a): int(b) // 2 ** 20 for a, b in (ln.split() for ln in r.stdout.splitlines() if ln.strip())}
    r = subprocess.run(["ps", "-axww", "-o", "pid=,rss=,args="], capture_output=True, text=True, check=True)
    rows = [ln.split(None, 2) for ln in r.stdout.splitlines()]
    return {int(p): int(k) // 1024 for p, k, a in rows if base in a and script in a}


def inner(base):
    ws, app = os.path.join(base, "workspace"), os.path.join(base, "app")
    state = os.path.join(ws, "state")
    skip = shutil.ignore_patterns("__pycache__", "*.json", "*.jsonl", "executors")
    for d in ("lib", "manager"):
        shutil.copytree(os.path.join(ROOT, d), os.path.join(ws, d), ignore=skip)
    shutil.copytree(os.path.join(ROOT, "runtime"), os.path.join(app, "runtime"), ignore=shutil.ignore_patterns("__pycache__"))
    for part in (ws, app):
        path = os.path.join(part, "lib" if part == ws else "runtime", "venue_traits.py")
        with open(path, encoding="utf-8") as f:
            if "\n_FUBON_READ = False\n" in f.read():
                swap(path, "\n_FUBON_READ = False\n", "\n_FUBON_READ = True\n")
    swap(os.path.join(ws, "lib", "fubon_worker.py"), "lambda: sdk.FubonSDK(30, 2),", "lambda: __import__(\"lib.standin_api\", fromlist=[\"Api\"]).Api(),")
    with open(os.path.join(ws, "lib", "standin_api.py"), "w", encoding="utf-8") as f:
        f.write(STANDIN)
    sys.path.insert(0, os.path.join(app, "runtime"))
    import atomic_file
    import fubon_local as fl
    import local_daemon as ld

    secret = uuid.uuid4().hex + uuid.uuid4().hex
    env = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}
    env.update(BLAVE_AGENT_BASE=base, BLAVE_AGENT_WORKSPACE=ws, BLAVE_AGENT_HOME=base, BLAVE_AGENT_LOCAL="1", PYTHONUTF8="1")
    daemon_log = os.path.join(base, "daemon.log")

    def wait(pred, seconds, what):
        end = time.time() + seconds
        while time.time() < end:
            try:
                v = pred()
            except (OSError, ValueError, KeyError, TypeError):
                v = None
            if v:
                return v
            time.sleep(0.5)
        check(False, f"{what} within {seconds} s")
        return None

    def start():
        with open(daemon_log, "ab") as log:
            p = subprocess.Popen([sys.executable, os.path.join(app, "runtime", "local_daemon.py"), "--secret-stdin"],
                                 env=env, cwd=ws, stdin=subprocess.PIPE, stdout=log, stderr=log)
        p.stdin.write((secret + "\n").encode())
        p.stdin.flush()
        return p

    def seal(**d):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        k = hmac.new(secret.encode(), fl._SEAL_INFO, hashlib.sha256).digest()
        nonce = os.urandom(12)
        return base64.b64encode(nonce + AESGCM(k).encrypt(nonce, json.dumps(d).encode(), fl._SEAL_AAD)).decode()

    def send(cmd, args, wait_s=60):
        cid = uuid.uuid4().hex
        body = json.dumps({"id": cid, "cmd": cmd, "args": args, "ts": int(time.time())})
        inbox = os.path.join(state, "local_cmd", "in")
        wait(lambda: os.path.isdir(inbox), 60, "the daemon is up")
        tmp = os.path.join(inbox, cid + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"body": body, "mac": ld.sign(secret, body)}, f)
        os.replace(tmp, os.path.join(inbox, cid + ".json"))
        ack = os.path.join(state, "local_cmd", "ack", cid + ".json")
        return wait(lambda: atomic_file.load_json(ack, encoding="utf-8"), wait_s, f"answer to {cmd} {args.get('op', '')}") or {}

    def notes(ev=None):
        try:
            with open(os.path.join(state, "standin.jsonl"), encoding="utf-8") as f:
                rows = [json.loads(ln) for ln in f]
        except FileNotFoundError:
            return []
        return [r for r in rows if ev in (None, r["ev"])]

    def workers():
        return ours(base, "fubon_worker.py")

    def section(name):
        return (atomic_file.load_json(os.path.join(state, "fubon_connect.json"), encoding="utf-8") or {}).get(name) or {}

    def none_left(seconds, what):
        t = time.time()
        gone = wait(lambda: not workers(), seconds, what)
        return check(gone, f"{what} ({time.time() - t:.0f} s)", None if gone else workers())

    def logged_out(pid, what):
        check(any(r["pid"] == pid for r in notes("logout")), what, notes()[-3:])

    cred = {"api_key": KEY, "person_id": PERSON, "ca_password": PW}
    daemons = []
    try:
        # ── the certificate the user picks, in a folder of its own ──
        import datetime
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives.serialization import pkcs12
        key = rsa.generate_private_key(65537, 2048)
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test only")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
                .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=30))
                .sign(key, hashes.SHA256()))
        pfx = pkcs12.serialize_key_and_certificates(b"t", key, cert, None, serialization.BestAvailableEncryption(PW.encode()))
        picked = os.path.join(base, "下載 項目", "憑 證.pfx")
        os.makedirs(os.path.dirname(picked))
        with open(picked, "wb") as f:
            f.write(pfx)

        # ── install, bind, connect: the app's own commands ──
        daemons.append(start())
        t = time.time()
        a = send("fubon_local", {"op": "setup"}, 900)
        check(a.get("ok") and section("setup").get("status") == "ok", f"both packages install at their pins ({time.time() - t:.0f} s)", a)
        a = send("fubon_local", {"op": "bind", "sealed": seal(**dict(cred, ca_password="other"), src=picked)})
        check(a.get("ok") is False and "PFX_PASSWORD" in a.get("error", "") and not notes(), "a wrong certificate password is refused, nothing started", a)
        a = send("fubon_local", {"op": "bind", "sealed": seal(**cred, src=picked)})
        stored = os.path.join(base, "credentials", "fubon.pfx")
        same = os.path.isfile(stored) and open(stored, "rb").read() == pfx
        check(a.get("ok") and same, "a certificate under a Chinese path with spaces is stored byte for byte", a)
        a = send("fubon_local", {"op": "probe", "expect": seal(**cred)}, 420)
        check(a.get("ok") and section("probe").get("state") == "ok" and section("worker").get("status") == "ok",
              "connected: the check passes and the worker reads the account", [a, section("probe"), section("worker")])
        logins = notes("login")
        if check(len(logins) == 2, "one login for the check, one for the worker", notes()):
            check(all(os.path.samefile(r["cert"], stored) and r["sha"] == hashlib.sha256(pfx).hexdigest()
                      and r["same"] == [PERSON, KEY, PW] for r in logins), "each login got the certificate and the key as entered")
            made = notes("made")[-1]
            check(os.path.realpath(made["sdk"]).startswith(os.path.realpath(base)), "the SDK is the one installed here", made["sdk"])
            if NT:
                root = os.environ["SystemRoot"].lower()
                print("     C runtime:", *made["dlls"], sep="\n       ")
                check(made["dlls"] and not [p for p in made["dlls"] if p.lower().startswith(root)],
                      "the Visual C++ runtime is the bundled Python's: nothing to install first", made["dlls"])
        up = workers()
        if not check(up, "the worker is running", up):
            return 1   # nothing to close; `finally` prints the logs
        print("     memory (MB) worker:", up, "daemon:", ours(base, "local_daemon.py"))

        # ── the app is closed ──
        daemons[-1].stdin.close()
        check(wait(lambda: daemons[-1].poll() is not None, 30, "the daemon ends"), "app closed: the daemon ends")
        none_left(30, "app closed: the worker ends")
        logged_out(notes("login")[-1]["pid"], "app closed: the worker logged out first")

        def again(count):
            daemons.append(start())
            a = send("fubon_local", {"op": "secrets", "sealed": seal(**cred)})
            check(a.get("ok"), "opened again: the key is handed over", a)
            wait(lambda: len(notes("login")) == count, 180, "opened again: the worker logs in")
            return notes("login")[-1]["pid"]

        # ── the app and its daemon are ended without a word ──
        pid = again(3)
        for p in ours(base, "local_daemon.py"):
            try:
                os.kill(p, signal.SIGTERM if NT else signal.SIGKILL)   # Windows: TerminateProcess
            except OSError:
                pass   # the launcher went with its child
        none_left(30, "daemon ended by force: the worker ends")
        logged_out(pid, "daemon ended by force: the worker logged out first")

        # ── unbound with the app open ──
        pid = again(4)
        import fubon_service
        with open(os.path.join(ws, ".env"), encoding="utf-8") as f:
            names = [ln.split("=", 1)[0] for ln in f if ln.lower().startswith("fubon_")]
        a = send("credentials_remove", {"env": names})
        check(a.get("ok") and fubon_service.bound(ws) is False and not os.path.exists(stored), "unbound: the key and the certificate are gone", a)
        none_left(60, "unbound: the worker ends")
        logged_out(pid, "unbound: the worker logged out first")
        check(daemons[-1].poll() is None, "unbound: the app's daemon goes on")

        log = os.path.join(ws, "log")
        check(os.path.isfile(log) and os.path.getsize(log) == 0, "the SDK wrote no log of its own")
        with open(os.path.join(state, "fubon_worker.log"), "rb") as f:
            text = f.read()
        check(KEY.encode() not in text and PERSON.encode() not in text, "neither the key nor the id is in the worker's log")
    finally:
        for p in daemons:
            if p.poll() is None:
                try:
                    p.stdin.close()
                    p.wait(40)
                except (OSError, subprocess.TimeoutExpired):
                    p.kill()
        left = ours(base, "")
        left.pop(os.getpid(), None)
        left.pop(os.getppid() if NT else 0, None)   # the venv's launcher of this very process
        check(not left, "nothing started here is still running", left)
        for p in left:   # only what this test started, out of its own folder
            try:
                os.kill(p, signal.SIGTERM if NT else signal.SIGKILL)
            except OSError:
                pass
        if fails:
            for path in (daemon_log, os.path.join(state, "fubon_worker.log")):
                if os.path.exists(path):
                    with open(path, encoding="utf-8", errors="replace") as f:
                        print(f"--- {os.path.basename(path)}\n" + f.read()[-6000:])
    print(f"{fails} failed" if fails else "all passed")
    return 1 if fails else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(inner(sys.argv[1]) if len(sys.argv) > 1 else outer())
