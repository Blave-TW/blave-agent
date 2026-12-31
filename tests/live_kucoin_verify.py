"""Live KuCoin verification — a REAL account, run by hand by its owner. Not part of tests/_run_all.py.

Everything lib/order_kucoin.py and lib/account_kucoin.py say about an account comes from KuCoin's docs. This measures K1–K12
and K15 of the venue spec, a part at a time. Pasted once, no key pressed: a run that trades goes on in the background and asks in
a window of macOS (what it sends, how many at most, with or without the broker headers) before its first order. Only 「送出」 there
sends anything; 「不送」 is what Return and Esc do, and no answer in a minute, or no window, is the same. What you are to do in the
KuCoin app is a window too, looked for on the account; not seen in time, that item is left out and the run goes on.

    tests/live_kucoin_verify.py --env ~/kucoin.env                        K1–K3, reads only, on this screen
    tests/live_kucoin_verify.py --env ~/kucoin.env --trade --only K4      the account is read, then the window
    tests/live_kucoin_verify.py --stop        ends the run under way: it closes what it opened first
    tests/live_kucoin_verify.py --status      the last lines of its log
      [--symbol ARBUSDT|GRAMUSDT]  [--expect cross|isolated]  [--expect-side oneway|hedge]  [--no-partner]

Before you start: a CLASSIC futures account of its own with 30 to 100 USDT, no position and no order in it. The env file, mode
0600, holds KUCOIN_API_KEY / KUCOIN_SECRET_KEY / KUCOIN_PASSPHRASE (General + Futures, NO withdrawal, no transfer).
--no-partner leaves the four attribution headers out of every request; without it K4, K5 and K6 are run once with them
(K4 shows `tags`).
Order: everything that needs the app's modes switched comes before K8W, whose order stands for 8 days and may keep them from being
switched. One-way: K4, K5, K6, K7 (the others refuse to run before K6 and K7 came to a result), K11, the other margin mode, K11.
Two-way: K5, K11, the other margin mode, K11. Back to one-way, where the rest is measured: K8W (one far buy the other steps leave
alone; its id is in ~/kucoin-verify, K8X looks it up 8 days later and takes it off), K7A, K8, K9 (once with each --symbol), K10,
K12, and K15 last. --expect and --expect-side make sure of the mode.

SAFETY. Only KuCoin's two hosts, only the writes refusal() lets through; without --trade nothing but reads. Only the two
contracts in CANDIDATES (about 0.1 and 0.7 USDT each), at most MAX_ORDER_USDT an entry. STEPS says of each step how many
entries it sends, how large, how much it can hold and for how long: printed before it, and an entry past that is refused. A
step over its time is stopped. No step begins that could still run at the next funding settlement (K9 is about one). The gate
(verified modes) is opened in this process only. Works in a scratch folder. Your key never reaches the screen or the log.
The orders are sent by a process of its own, watched by another. --stop, or either of the two ended, ends it: it closes what it
opened, no more than that, takes its orders and stops off, and reads the account back. When it cannot (offline), it asks every
time a round is over: until 「我在 App 收」 is pressed it goes on trying, so do not close anything in the app before that. The last
window says what was seen last. Killed outright, the one that watches says so. The log's [EXIT]: 0 = nothing left on the account,
5 = something of this script's may be left, 4 = a position or an order it did not make is there: left alone, 6 = an error or a
stop, nothing left, 3 = nothing was sent, or it ended itself on purpose. Look at the app at the end, whatever it says.
"""
import argparse
import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import namedtuple
from datetime import datetime, timezone
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HOSTS = ("api-futures.kucoin.com", "api.kucoin.com")
ORDERS, ST_ORDERS, STOPS = "/api/v1/orders", "/api/v1/st-orders", "/api/v1/stopOrders"
CANCEL_RE = re.compile(r"/api/v1/orders/(?:client-order/)?([A-Za-z0-9_-]{4,40})")
PREFIX = "kcv"
CANDIDATES = ("ARBUSDT", "GRAMUSDT")   # settled every 8 and every 4 hours (2026-12-29)
MAX_ORDER_USDT, MAX_CONTRACT_USDT = 30.0, 3.0
NEAR, FAR = 0.0004, 0.10           # a stop that is to fire; one that is not: this far from the mark
CLEANUP_S, SETTLING_S = 180, 1800  # closing at the end; for as long as KuCoin says it is settling
BEFORE_SETTLE_S = 180
UNSURE_S = 30                      # an order whose answer was lost is found by then, or was never there
APP_S = 180                        # for what you do in the app
ASK_S = 60                         # a window nobody answers
OSASCRIPT, TITLE = "/usr/bin/osascript", "KuCoin 真帳測試"
SEND, KEEP, MINE, AGAIN, SKIP = "送出", "不送", "我在 App 收", "再試一次", "跳過這項"
SIGNALS = tuple(s for s in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", None), getattr(signal, "SIGALRM", None)) if s)
HOME = os.path.expanduser(os.environ.get("KUCOIN_VERIFY_HOME") or "~/kucoin-verify")
# what a step sends by itself, at most: entries (tries counted); contracts in the largest; contracts held at once; minutes
Step = namedtuple("Step", "entries most held minutes what")
STEPS = {
    "K1": Step(0, 0, 0, 2, "唯讀。簽章、時鐘、錯的金鑰各回什麼"),
    "K2": Step(0, 0, 0, 1, "唯讀。權益，請跟 App 的合約帳戶對"),
    "K3": Step(0, 0, 0, 2, "唯讀。最近 7 天的出入金與劃轉"),
    "K4": Step(9, 1, 8, 6, "市價買 1 張、低 3% 限價買 1 張，同一個編號各再送一次，看會不會變兩張；時鐘調快 10 秒送一次；一張故意丟掉回應"),
    "K5": Step(3, 4, 5, 6, "買 4 張，平 2 張、平 1 張、平 1 張，沒部位時再平一次；單向時再送一張不帶「只減倉」的賣單，看會不會變空單"),
    "K6": Step(4, 5, 5, 30, "買 3 到 5 張，掛很近的停損等它觸發，做三輪：停損等於部位、比部位大、比部位小"),
    "K7": Step(6, 10, 10, 12, "每輪買 10 張，做六輪：停損跟限價平倉、第二張停損、市價平倉疊在一起，看誰被撤"),
    "K7A": Step(1, 10, 10, 10, "買 10 張、掛 10 張停損。中間要你在 App 掛一張限價平倉、再掛一張停損"),
    "K8": Step(6, 2, 4, 14, "多單、空單各掛一張價格已經過了的停損；部位平光後看停損多久被撤；張數超過市價上限的停損收不收。中間要你在 App 改一張停損的價格"),
    "K8W": Step(1, 1, 1, 3, "掛一張 1 張、低 50% 才觸發的買單，留在帳戶裡 8 天，不會平掉"),
    "K8X": Step(0, 0, 0, 3, "8 天後：查 K8W 那張、撤掉、再查一次"),
    "K9": Step(80, 1, 12, 14, "跨一次結算：買 1 張、掛停損、低 5% 掛 1 張限價買單；結算前後每 5 秒掛一張、撤一張低 5% 的限價買單"),
    "K10": Step(4, 1, 4, 5, "只掛不吃單的限價買單：掛得住的一張、會吃單的一張；撤單後多久才算結束"),
    "K11": Step(6, 2, 4, 8, "照帳戶現在的保證金模式與單向／雙向：開 1 到 2 張、掛停損、撤停損、平倉。雙向逐倉再多空各開 1 張、槓桿不同，看兩邊是不是各自的"),
    "K12": Step(4, 300, 300, 4, "0 張一次；價格高 30%、低 60% 的限價買單各 1 張；可用餘額夠低時，用 1 倍買超過餘額的一張（30 USDT 以內）"),
    "K15": Step(2, 2, 3, 6, "部位 2 張時送一張 1 張、同時帶停損停利、價格都離 15% 的單，看部位會不會馬上變少。多單、空單各一次"),
}
READS = ("K1", "K2", "K3")
AFTER_K7 = ("K7A", "K8", "K9", "K10", "K11", "K12", "K15")   # not before K6 and K7 came to a result
CHECKLIST = """K13、K14 不是這支腳本跑的：
  K13（測試機、電腦版）從連接框填一次壞金鑰看字；追價進出場；TWAP 進場與減倉各一輪，中途手動減倉；停損觸發後訊號還在，不會再進場；
      旁邊有自己的部位與平倉單；全部平倉；平單一標的；對帳器中途關掉重開；電腦時間調快 10 秒跑一次進出場；結算中按一次全部平倉
  K14 隔天到 KuCoin broker 後台，看帶 header 的那幾筆有沒有返佣"""


class NotAlone(Exception):
    """Something on the account that this script did not put there."""


class Enough(Exception):
    """The run ends here on purpose."""


class NoWindow(Exception):
    """A window that could not be shown."""


class Window:
    """One macOS dialog. The text goes through a file, never into the script."""
    def __init__(self, text, *buttons, default=None, cancel=None):
        self.path = os.path.join(HOME, f"window-{uuid.uuid4().hex[:8]}.txt")
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(text)
            self.p = subprocess.Popen([OSASCRIPT, *(x for line in self.lines(buttons, default, cancel) for x in ("-e", line)), self.path, TITLE],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      env={"HOME": os.path.expanduser("~"), "PATH": "/usr/bin:/bin", "LANG": "zh_TW.UTF-8"})
        except OSError as e:
            raise NoWindow(str(e)) from None

    @staticmethod
    def lines(buttons, default, cancel):
        return ["on run a", "set t to read (POSIX file (item 1 of a)) as «class utf8»", "activate",
                "return button returned of (display dialog t with title (item 2 of a) buttons {" + ", ".join(f'"{b}"' for b in buttons) + "}"
                + (f' default button "{default}"' if default else "") + (f' cancel button "{cancel}"' if cancel else "") + ")", "end run"]

    def poll(self):
        """The button; "" = the cancel button or Esc; None = still open."""
        if self.p.poll() is None:
            return None
        out, err = self.p.communicate()
        self.close()
        if self.p.returncode and "-128" not in err:
            raise NoWindow(err.strip()[:200])
        return "" if self.p.returncode else out.rstrip("\n")

    def close(self):
        if self.p.poll() is None:
            self.p.terminate()
        if os.path.exists(self.path):
            os.remove(self.path)


def no_window(*_a, **_kw):
    raise NoWindow("--confirm")


def refusal(method, url, body, one, v, trade=True, st_orders=False):
    """Why this request may not leave, or None. one = USDT of one contract of `v`, the contract of this run; None = not read."""
    u = urlsplit(url)
    if u.scheme != "https" or u.hostname not in HOSTS:
        return f"host {u.hostname}"
    if method == "GET":
        return None
    if not trade:
        return f"{method} {u.path} without --trade"
    if u.hostname != HOSTS[0]:
        return f"{method} on {u.hostname}"
    if method == "DELETE":
        return None if CANCEL_RE.fullmatch(u.path) and u.path != f"{ORDERS}/client-order" else f"DELETE {u.path} is not one this script sends"
    if method != "POST" or u.path != ORDERS and not (st_orders and u.path == ST_ORDERS):
        return f"{method} {u.path} is not one this script sends"
    if "closeOrder" in body:
        return "closeOrder closes the whole position"
    if body.get("symbol") != v or body.get("symbol", "")[:-1] not in CANDIDATES:
        return "an order on another contract"
    if not body.get("clientOid") or type(body.get("size")) is not int or {"qty", "valueQty"} & set(body):
        return "an order without an id, or not in contracts"
    if body.get("reduceOnly") is True:
        return None
    if not one or body["size"] * one > MAX_ORDER_USDT:
        return f"{body['size']} contracts are over {MAX_ORDER_USDT} USDT, or their price is not known"
    return None


def load_env(path):
    if os.name == "posix" and os.stat(path).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        sys.exit(f"{path} 別人也讀得到，先 chmod 600")
    names, env = ("KUCOIN_API_KEY", "KUCOIN_SECRET_KEY", "KUCOIN_PASSPHRASE"), {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            k, sep, v = line.strip().removeprefix("export ").partition("=")
            if sep and k.strip() in names:
                env[k.strip()] = v.strip().strip("'\"")
    if len(env) != 3 or not all(env.values()):
        sys.exit("env 檔要有 " + "、".join(names))
    return env


def code_for(a, steps):
    """What --confirm has to say: today (UTC) and exactly this run."""
    today = f"{datetime.now(timezone.utc):%Y-%m-%d}"
    what = json.dumps([today, steps, a.symbol, a.expect, a.expect_side, a.no_partner])
    return f"{today}-{hashlib.sha256(what.encode()).hexdigest()[:6]}"


def limits(a, steps):
    """What the run would send, how much at most, and whether it carries the broker headers."""
    says = [f"這一輪：{'、'.join(steps)}，{a.symbol}。"]
    for s in steps:
        p = STEPS[s]
        most = f"最多送 {p.entries} 張進場單，一張最多 {p.most} 張合約，同時最多持有 {p.held} 張" if p.entries else "不送進場單"
        says.append(f"{s}　{p.what}。{most}，{p.minutes} 分鐘內做完。")
    says.append(f"每張進場單不超過 {MAX_ORDER_USDT:g} USDT。")
    says.append("不帶 broker 標記。" if a.no_partner else "每個請求都帶 broker 標記。")
    return "\n".join(says)


def by_hand(sym):
    keep = "\n低 50% 才觸發的那張買單是留 8 天的，不用撤。" if memory("week").get("cid") else ""
    return f"到 KuCoin App 的合約：\n1. 先撤停損。\n2. 再撤掛單。\n3. 看 {sym} 還有幾張，有才平掉。\n4. 5 分鐘後再看一次。{keep}"


def memory(name, value=None):
    """A small file in HOME that outlives a run: read, or written with a value."""
    path = os.path.join(HOME, name + ".json")
    if value is not None:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
        os.replace(path + ".tmp", path)
        return value
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class Run:
    window = Window

    def __init__(self, a, log_path):
        self.env, self.trade, self.a = load_env(os.path.abspath(os.path.expanduser(a.env))), a.trade, a
        self.log = os.fdopen(os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8")
        ws = tempfile.mkdtemp(prefix="kucoin-live-")
        os.chdir(ws)
        for k in ("BLAVE_AGENT_HOME", "BLAVE_AGENT_BASE", "BLAVE_AGENT_WORKSPACE", "BLAVECLAW_HOME", "BLAVE_HOME"):
            os.environ[k] = ws
        os.environ.pop("BLAVE_ACCOUNT", None)
        os.environ["BLAVE_AGENT_LOCAL"] = "1"
        import requests
        from lib import venue_traits
        venue_traits.TRAITS["kucoin"]["verified_modes"] = ("cross", "isolated")   # this process only
        from lib import account_kucoin, order_kucoin
        self.requests, self.acct, self.order = requests, account_kucoin, order_kucoin
        account_kucoin.VERIFIED_MODES = frozenset({"cross", "isolated"})
        if a.no_partner:
            real = account_kucoin.send
            account_kucoin.send = lambda *x, **kw: real(*x, **{**kw, "partner": False})
        self.sym, self.v, self.one, self.terms = None, None, None, None
        self.recs, self.invited, self.facts, self.status = [], {}, {}, 0
        self.step, self.name, self.sends, self.drop, self.st_ok = None, None, 0, None, False
        self.on_wire, self.stopped, self.timed_out, self.at_risk, self.settling = False, None, False, False, False
        self.keep = memory("week").get("cid")   # K8W's, left on the account on purpose
        self.window, self.panel = no_window if a.confirm else self.window, None
        self.left, self.yours, self.unread, self.ending = {}, [], False, False
        self.seen, self.why, self.undone, self.then, self.log_path = {}, "", [], [], log_path
        self.wrap()

    # ── transport, screen, log ──
    def wrap(self):
        real = self.requests.adapters.HTTPAdapter.send

        def send(adapter, req, **kw):
            path = urlsplit(req.url).path
            body = json.loads(req.body or b"{}") if req.method == "POST" else {}
            why = refusal(req.method, req.url, body, self.one, self.v, self.trade, self.st_ok)
            entry = req.method == "POST" and body.get("reduceOnly") is not True
            if not why and entry:
                why = self.too_much(body)
            if why:
                raise RuntimeError(f"refused before sending: {why}")
            if req.method == "GET":
                return real(adapter, req, **kw)
            rec = self.track(body, path) if req.method == "POST" else None
            self.sends += entry
            drop, self.drop = self.drop if req.method == "POST" else None, None if req.method == "POST" else self.drop
            self.tell(req.method, path, body, drop)
            self.on_wire, got = True, None
            try:
                got = real(adapter, req, **kw)
            finally:   # a signal too: it may have reached KuCoin
                if rec is not None:
                    self.answered(rec, None if drop else got)
                self.on_wire = False
                if self.stopped:   # in place of a timeout too: that one would only end this order
                    raise KeyboardInterrupt(f"signal {self.stopped}")
            if drop:
                raise self.requests.exceptions.ReadTimeout("the answer was thrown away by this script")
            return got
        self.requests.adapters.HTTPAdapter.send = send

    def too_much(self, body):
        """Why this entry is past what the step said, or None. By what this script sent, everything unknown counted as filled."""
        if not self.step:
            return "no step under way"
        n, pos = body["size"], body.get("positionSide") or "BOTH"
        if self.sends >= self.step.entries or n > self.step.most:
            return f"more, or larger, than this step said ({self.sends} sent of {self.step.entries}, {n} contracts, at most {self.step.most})"
        lo, hi = self.span(pos)
        would = hi + n if body["side"] == "buy" else n - lo
        others = sum(max(0, h, -b) for p in ("BOTH", "LONG", "SHORT") if p != pos for b, h in (self.span(p),))
        return f"{would + others} contracts could be open, this step said {self.step.held}" if would + others > self.step.held else None

    def tell(self, method, path, b, drop):
        """The line on the screen before anything that changes the account. Never stops a send."""
        try:
            if method == "DELETE":
                line = f"撤單 {path.rsplit('/', 1)[1]}"
            else:
                how = f"限價 {b['price']} " if b.get("type") == "limit" else "市價"
                if b.get("stop"):
                    how = f"觸發價 {b['stopPrice']}（{'跌到' if b['stop'] == 'down' else '漲到'}）"
                if path == ST_ORDERS:
                    how = f"市價，附 {b.get('triggerStopUpPrice')} 與 {b.get('triggerStopDownPrice')} 兩個觸發價，"
                line = (f"{how}{'買' if b['side'] == 'buy' else '賣'} {b['size']} 張 {b['symbol']}（約 {b['size'] * (self.one or 0):.2f} USDT）"
                        f"{'，只減倉' if b.get('reduceOnly') is True else ''}")
            self.say("送出", line + ("（回應會故意丟掉）" if drop else ""))
        except Exception:
            self.say("送出", f"{method} {path}")

    def say(self, tag, x):
        s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
        for v in self.env.values():
            s = s.replace(v, "***")
        self.log.write(f"{datetime.now(timezone.utc):%H:%M:%S} [{tag}] {s}\n")
        self.log.flush()
        try:
            print(f"[{tag}] {s}", flush=True)
        except (OSError, ValueError):
            pass   # a screen that is gone must not stop the clean-up
        return x

    def fact(self, name, value):
        self.facts[name] = value
        self.say(f"{self.name} 結果", {name: value})
        return value

    def raw(self, method, path, params=None, body=None, env=None):
        """{'http','code','msg','data','s'} exactly as KuCoin answered, sent once; code None = no answer that can be used."""
        t = time.time()
        try:
            r = self.acct.send(env or self.env, method, path, params=params, body=body, timeout=15)
            try:
                b = r.json()
            except ValueError:
                b = {"msg": "not json: " + r.text[:200]}
            b = b if isinstance(b, dict) else {"msg": str(b)[:200]}
            return {"http": r.status_code, "code": None if b.get("code") is None else str(b["code"]), "msg": b.get("msg"), "data": b.get("data"),
                    "s": round(time.time() - t, 2)}
        except self.requests.exceptions.RequestException as e:
            return {"http": None, "code": None, "msg": f"{type(e).__name__}: {str(e)[:200]}", "data": None, "s": round(time.time() - t, 2)}

    @staticmethod
    def short(got):
        """An answer without its data."""
        return {k: got[k] for k in ("http", "code", "msg", "s") if got[k] is not None}

    def attempt(self, tag, fn):
        """What a lib call answered or raised, logged."""
        try:
            return self.say(tag, fn())
        except Exception as e:
            self.say(tag, {"error": f"{type(e).__name__}: {str(e)[:300]}", "code": getattr(e, "code", None)})
            return e

    # ── whose is what: by the orders this script sent ──
    def track(self, b, path):
        again = any(r["cid"] == b["clientOid"] for r in self.recs)
        rec = {"cid": b["clientOid"], "id": None, "buy": b["side"] == "buy", "n": b["size"], "reduce": b.get("reduceOnly") is True,
               "pos": b.get("positionSide") or "BOTH", "stop": bool(b.get("stop")) or path == ST_ORDERS, "legs": 2 if path == ST_ORDERS else 1,
               "again": again, "at": time.time(), "due": time.time() + UNSURE_S, "done": False, "filled": 0, "ours_off": False, "row": None}
        if not self.at_risk:
            memory("run", {**memory("run"), "sent": True})   # before it leaves: for the one that watches
        self.recs.append(rec)
        self.at_risk = True
        return rec

    def answered(self, rec, answer):
        try:
            got = answer.json() if answer is not None else {}
            code, data = str(got.get("code")), got.get("data")
        except Exception:
            code, data = "", None
        rec["code"] = code
        oid = data.get("orderId") if isinstance(data, dict) else None
        if code == "200000" and oid:
            rec["id"] = str(oid)
        elif code in self.order.REFUSED:
            rec["due"] = time.time() + 6   # looked for all the same: what a code means is not measured
        if rec["again"]:
            first = next(r for r in self.recs if r["cid"] == rec["cid"])
            if first["id"] is None and (rec["id"] or code not in self.order.REFUSED):   # the first try had not been taken
                first.pop("none", None)
                first.update(id=rec["id"], done=False, due=rec["due"])
            if rec["id"] in (None, first["id"]):   # the one order of that id; another id = KuCoin made a second one
                self.recs.remove(rec)

    def look(self, rec, fresh=False):
        """The order itself, read again until it is over."""
        if rec["done"] and not fresh:
            return rec
        got = self.raw("GET", f"{ORDERS}/{rec['id']}") if rec["id"] else self.raw("GET", f"{ORDERS}/byClientOid", {"clientOid": rec["cid"]})
        row = got["data"]
        if got["code"] == "200000" and isinstance(row, dict) and row.get("status"):
            rec.update(row=row, id=str(row.get("id") or rec["id"]), filled=int(float(row.get("filledSize") or 0)), done=row["status"] == "done")
        elif not rec["id"] and got["code"] not in (None, "200000", "429000", "500000", "400002", "200002", "300015") and time.time() >= rec["due"]:
            rec.update(done=True, none=got["code"])   # KuCoin has no such order
        return rec

    def over(self, *recs, secs=20):
        """Waits until they are over. All of them?"""
        end = time.time() + secs
        while True:
            left = [r for r in recs if not self.look(r)["done"]]
            if not left or time.time() >= end:
                return not left
            time.sleep(0.5)

    def span(self, pos):
        """(least, most) signed contracts this script's orders can have made there: one not read to its end counts both ways, and so
        does a stop KuCoin ended — whether what it closes is on its own row is measured here (K6, K8)."""
        lo = hi = 0
        for r in self.recs:
            if r["pos"] != pos:
                continue
            sure = r["done"] and (not r["stop"] or r["ours_off"] or "none" in r)
            most = r["filled"] if sure else r["n"] * r["legs"]
            a, b = (r["filled"], most) if r["buy"] else (-most, -r["filled"])
            lo, hi = lo + a, hi + b
        return lo, hi

    def mine(self, row):
        """Contracts of this position row that are this script's."""
        if row.get("symbol") != self.v:
            return 0
        q = self.signed(row)
        lo, hi = self.span(str(row.get("positionSide") or "BOTH").upper())
        c = max(lo, min(hi, q))
        return min(abs(c), abs(q)) if c * q > 0 else 0

    def signed(self, row):
        n = abs(int(float(row["currentQty"])))
        return n if self.acct.side_of(row) == "long" else -n

    def rows(self):
        """Raw rows of every open position. An answer without a list raises: it does not prove the account is flat."""
        got = self.raw("GET", "/api/v1/positions")
        if got["code"] != "200000" or not isinstance(got["data"], list):
            raise RuntimeError(f"positions unreadable: {str(got)[:200]}")
        rows = [r for r in got["data"] if isinstance(r, dict) and float(r.get("currentQty") or 0)]
        self.seen["部位"] = time.time(), "、".join(f"{'多' if self.signed(r) > 0 else '空'}單 {self.mine(r)} 張" for r in rows if self.mine(r)) or "0 張"
        return rows

    def held(self):
        """Signed contracts on this run's contract."""
        return sum(self.signed(r) for r in self.rows() if r.get("symbol") == self.v)

    def standing(self):
        """Raw rows of every order that is open, the stops that did not trigger yet among them (another list). None = not read."""
        out = {}
        for path, q in ((ORDERS, {"status": "active"}), (STOPS, {})):
            for page in range(1, 6):
                got = self.raw("GET", path, {**q, "currentPage": page, "pageSize": 100})
                d = got["data"]
                if got["code"] != "200000" or not isinstance(d, dict) or not isinstance(d.get("items"), list):
                    return None
                out.update({str(o.get("id")): o for o in d["items"]})
                if page >= int(d.get("totalPage") or 1):
                    break
        self.seen["掛單和停損"] = time.time(), f"{sum(self.own_order(o) for o in out.values())} 張"
        return list(out.values())

    def own_order(self, o):
        return str(o.get("id")) in {r["id"] for r in self.recs} | set(self.invited) or str(o.get("clientOid")) in {r["cid"] for r in self.recs}

    def kept(self, o):
        return bool(self.keep) and o.get("clientOid") == self.keep

    def theirs(self, rows, orders):
        return [f"{r.get('symbol')} 部位 {self.signed(r)} 張，其中 {self.mine(r)} 張是腳本的" for r in rows if abs(self.signed(r)) > self.mine(r)] + [
            f"{o.get('symbol')} 掛單 {o.get('id')}：{o.get('side')} {o.get('size')} 張" for o in orders or () if not self.own_order(o) and not self.kept(o)]

    def alone(self):
        """Nothing on the account but this script's. Looked at again for a moment: a list can run behind."""
        for i in range(5):
            orders = self.standing()
            if orders is None:
                raise RuntimeError("讀不到掛單，不確定帳戶是不是空的")
            found = self.theirs(self.rows(), orders)
            if not found:
                return
            time.sleep(2)
            for r in self.recs:
                self.look(r)
        raise NotAlone("；".join(found))

    # ── sending ──
    @staticmethod
    def cid():
        return PREFIX + uuid.uuid4().hex[:20]

    def body(self, direction, n, reduce=False, cid=None, **more):
        terms = {k: v for k, v in self.terms.items() if k != "leverage" or not reduce}
        return self.order._body(self.v, direction, n, reduce, terms, cid or self.cid(), **{"type": "market", **more})

    def post(self, tag, body, path=ORDERS):
        """(what KuCoin answered, the note of the order; None = it is the order of that id sent before)."""
        got = self.raw("POST", path, body=body)
        self.say(tag, {**self.short(got), "data": got["data"]})
        return got, next((r for r in reversed(self.recs) if r["cid"] == body["clientOid"]), None)

    def enter(self, n, direction="long"):
        """n contracts at market, seen on the account."""
        was = self.held()
        got, rec = self.post("進場", self.body(direction, n))
        if not self.over(rec) or rec["filled"] != n:
            raise RuntimeError(f"進場沒有全部成交：{self.short(got)} {self.view(rec)}")
        want = was + (n if direction == "long" else -n)
        for _ in range(20):
            if self.held() == want:
                return rec
            time.sleep(0.5)
        raise RuntimeError(f"成交了，部位清單 10 秒內沒有變成 {want}")

    def close(self, n, direction="long", tag="平倉"):
        got, rec = self.post(tag, self.body(direction, n, True))
        self.over(rec)
        return got, rec

    def px(self, x, buy=True):
        return self.order.format_price(self.env, self.sym, x, buy=buy)

    def mark(self):
        return self.order.get_mark_price(self.env, self.sym)

    def stop(self, n, off=FAR, direction="long", tag="掛停損"):
        """A stop-loss of n contracts `off` from the mark (negative = already past). (answer, its note)."""
        sign = 1 if direction == "long" else -1
        px = self.px(self.mark() * (1 - sign * off), buy=direction == "short")
        return self.post(tag, self.body(direction, n, True, stop="down" if sign > 0 else "up", stopPrice=px, stopPriceType="MP"))

    def off(self, rec, tag="撤單"):
        """One of this script's off: (what KuCoin answered, seconds until it was over, None = it is not)."""
        if rec["done"]:
            return None, 0.0
        got = self.raw("DELETE", f"{ORDERS}/{rec['id']}") if rec["id"] else \
            self.raw("DELETE", f"{ORDERS}/client-order/{rec['cid']}", {"symbol": self.v})
        t = time.time()
        self.say(tag, self.short(got))
        done = self.over(rec, secs=10)
        rec["ours_off"] = done and got["code"] == "200000" and not (rec["row"] or {}).get("stopTriggered")
        return got, round(time.time() - t, 2) if done else None

    @staticmethod
    def view(rec):
        row = rec["row"] or {}
        return {"size": rec["n"], **{k: row.get(k) for k in ("status", "filledSize", "cancelExist", "stopTriggered", "stopPrice")},
                **({"none": rec.get("none")} if rec["row"] is None else {})}

    def snap(self, tag, **recs):
        """How each of these orders is now, and the position."""
        for r in recs.values():
            self.look(r, fresh=True)
        return self.fact(tag, {**{k: self.view(r) for k, r in recs.items()}, "部位": self.held()})

    def fires(self, n, direction="long"):
        """A stop of n just off the mark, placed anew each minute until it fires; its note, None = it did not in six."""
        for _ in range(6):
            got, rec = self.stop(n, NEAR, direction)
            if got["code"] != "200000":
                self.fact(f"停損 {n} 張、部位 {self.held()} 張：掛單的回應", self.short(got))
                return None
            end = time.time() + 60
            while time.time() < end:
                row = self.look(rec)["row"] or {}
                if rec["done"] or row.get("stopTriggered"):
                    t = time.time()
                    self.over(rec, secs=25)
                    time.sleep(2)
                    self.say("觸發", f"從看到觸發到結束 {time.time() - t - 2:.1f} 秒")
                    return rec
                time.sleep(0.5)
            self.off(rec, "沒觸發，撤掉重掛")
            if rec["done"] and rec["filled"]:
                return rec
        return None

    def app(self, text, seen, mins=APP_S / 60):
        """Something for you to do in the app: printed, then looked for with seen(rows of the open orders). What it answered, None =
        not in time, so it is left out."""
        self.say("請在 KuCoin App 做", f"{text}。{mins:g} 分鐘內沒看到就跳過")
        end, box = time.time() + mins * 60, None
        try:
            box = self.window(f"請在 KuCoin App 做一件事：\n\n{text}。\n\n做好不用按，這支會自己看到。{mins:g} 分鐘內沒看到就跳過。先不要動別的單。", SKIP)
            while time.time() < end and box.poll() is None:
                rows = self.standing()
                got = seen(rows) if rows is not None else None
                if got:
                    self.say("看到了", "繼續")
                    return got
                time.sleep(3)
        except NoWindow as e:
            self.say("視窗", f"跳不出來：{e}")
        finally:
            if box:
                box.close()
        self.say("跳過", "沒看到，這一項不量")
        return None

    def invite(self, side, n, stop):
        """seen() for one order placed in the app: exactly that, it is taken off with this script's."""
        def seen(rows):
            for o in rows:
                if o.get("symbol") == self.v and not self.own_order(o) and not self.kept(o) and o.get("side") == side \
                        and int(float(o.get("size") or 0)) == n and bool(o.get("stop")) == stop:
                    self.invited[str(o["id"])] = o
                    return o
            return None
        return seen

    def ask(self, text, *buttons, default):
        """The button pressed; "" = the default one's Esc, None = nobody in ASK_S."""
        box, end = self.window(text, *buttons, default=default, cancel=default if default == KEEP else None), time.time() + ASK_S
        try:
            while (got := box.poll()) is None and time.time() < end:
                time.sleep(0.5)
        finally:
            box.close()
        self.say("視窗", f"{text.splitlines()[0]} → {got if got else '沒按' if got is None else '取消'}")
        return got

    def consent(self, steps):
        """Why nothing is sent, or None: 「送出」 was pressed."""
        if self.a.confirm:
            return None
        more = "中間會跳視窗，請你在 App 做一件事。\n" if {"K7A", "K8"} & set(steps) else ""
        if "K9" in steps:
            more = f"會一直等到 {datetime.fromtimestamp(self.settles()):%H:%M} 的資金費結算。\n"
        try:
            got = self.ask(f"{limits(self.a, steps)}\n\n帳戶是空的，{self.mode()}，{self.sym} 一張約 {self.one:.2f} USDT。\n按「{SEND}」就自己跑完，中間不再問。\n{more}"
                           f"出錯、斷線或被停掉時，只平掉、撤掉這支開的。跑完前不要關機、不要闔上電腦。\n\n1 分鐘沒按就不送。", KEEP, SEND, default=KEEP)
        except NoWindow as e:
            return f"視窗跳不出來（{e}）"
        return None if got == SEND else "1 分鐘沒按" if got is None else "你按了「不送」"

    def mode(self):
        return f"{'雙向' if self.terms['hedge'] else '單向'}、{'全倉' if self.terms['marginMode'] == 'CROSS' else '逐倉'}"

    def last_seen(self):
        says = [f"{k} {self.seen[k][1]}（{datetime.fromtimestamp(self.seen[k][0]):%H:%M}）" if k in self.seen else f"{k}沒讀到" for k in ("部位", "掛單和停損")]
        n = sum(not r["done"] for r in self.recs)
        return f"最後看到這支開的 {self.sym}：{'，'.join(says)}。" + (f"有 {n} 張單還不知道結果。" if n else "")

    def panels(self, text=None):
        """The window that stays while this goes on; None takes it away. Never stops the closing."""
        if self.panel:
            self.panel.close()
        try:
            self.panel = self.window(text, "知道了") if text else None
        except NoWindow:
            self.panel = None

    # ── clearing ──
    def flat(self, label):
        """Takes this script's orders off and closes what it opened: {} = nothing left, else what is, or what is not known."""
        end, last_end, t0, closing = time.time() + CLEANUP_S, time.time() + SETTLING_S, time.time(), None
        self.drop, self.st_ok = None, False
        left = {}
        while True:
            settling, orders = False, self.standing()
            for o in orders or ():
                if self.own_order(o):
                    got = self.raw("DELETE", f"{ORDERS}/{o['id']}")
                    settling |= got["code"] == "300015"
                    rec = next((r for r in self.recs if r["id"] == str(o["id"]) or r["cid"] == o.get("clientOid")), None)
                    if rec and got["code"] == "200000" and self.over(rec, secs=5) and not (rec["row"] or {}).get("stopTriggered"):
                        rec["ours_off"] = True
            for r in self.recs:
                self.look(r)
            try:
                rows = [r for r in self.rows() if self.mine(r)]
            except Exception as e:
                rows = None
                self.say(f"{label}：部位讀不到，再試", str(e)[:200])
            if rows and (closing is None or closing["done"] or time.time() > closing["due"] + UNSURE_S):
                for r in rows:
                    got, closing = self.close(self.mine(r), self.acct.side_of(r), f"{label}：平掉")
                    settling |= got["code"] == "300015"
                time.sleep(1)
            orders = self.standing()
            left = {"部位": None if rows is None else [f"{r['symbol']} {self.signed(r)} 張" for r in rows],
                    "掛單": None if orders is None else [str(o.get("id")) for o in orders if self.own_order(o)],
                    "不知道結果的單": [r["cid"] for r in self.recs if not r["done"]]}
            left = {k: v for k, v in left.items() if v or v is None}
            now = time.time()
            if not left and now - t0 >= 3:   # once more after a moment: a list can run behind
                break
            if now >= (last_end if settling else end):
                break
            if label == "收尾" and not self.panel and now - t0 >= 10:
                self.panels(f"還在收。{self.last_seen()}\n先不要在 App 平，等下一個視窗。")
            if settling and not self.settling:
                self.settling = True
                self.say(label, f"KuCoin 正在結算，等它結束再平，最多 {SETTLING_S // 60} 分鐘")
            time.sleep(1 if not left else 5)
        if not left:
            self.recs, self.invited = [], {}   # settled: the account is flat of it
        return left

    def collect(self):
        """flat() until nothing is left, or you take it over: from then on this sends nothing more. What is left."""
        unseen = 0
        while left := self.flat("收尾"):
            self.panels()
            self.say("還沒收乾淨", left)
            try:
                got = self.ask(f"還沒收乾淨。{self.last_seen()}\n\n要自己收，先按「{MINE}」，這支就不再撤單、送單。再{by_hand(self.sym)}\n\n"
                               f"沒按之前不要在 App 平，可能會平兩次。1 分鐘沒按會再試一次。", MINE, AGAIN, default=AGAIN)
            except NoWindow:
                got, unseen = None, unseen + 1
            if got == MINE or unseen >= 5:
                break
        return left

    def fresh(self, label):
        """flat(), for a step that goes on after it."""
        left = self.flat(label)
        if left:
            raise Enough(f"{self.name} 中途沒有清乾淨：{left}")

    # ── K1–K3: reads ──
    def k1(self):
        e, info = self.env, self.raw("GET", "/api/v1/user/api-key")
        self.fact("金鑰資訊", {**self.short(info), **{k: v for k, v in (info["data"] or {}).items() if k not in ("apiKey", "remark")}})
        self.fact("帳戶類型", self.raw("GET", "/api/ua/v2/account/mode")["data"])
        self.fact("單向 0／雙向 1", self.raw("GET", "/api/v2/position/getPositionMode")["data"])
        for v in ("2", "1"):
            self.acct.KEY_VERSION, was = v, self.acct.KEY_VERSION
            try:
                self.fact(f"key version {v}", self.short(self.raw("GET", "/api/v1/positions")))
            finally:
                self.acct.KEY_VERSION = was
        for name, k, bad in (("錯的 passphrase", "KUCOIN_PASSPHRASE", "x" * 8), ("錯的密鑰", "KUCOIN_SECRET_KEY", str(uuid.UUID(int=0))),
                             ("不存在的金鑰", "KUCOIN_API_KEY", "0" * 24)):
            self.fact(name, self.short(self.raw("GET", "/api/v1/positions", env={**e, k: bad})))
        for off in (-10000, 10000, 3000):
            with self.skewed(off):
                self.fact(f"時鐘偏 {off / 1000:g} 秒，讀部位", self.short(self.raw("GET", "/api/v1/positions")))
        self.fact("查一個不存在的編號", self.short(self.raw("GET", f"{ORDERS}/byClientOid", {"clientOid": self.cid()})))
        self.fact("不存在的合約", self.short(self.raw("GET", "/api/v2/position", {"symbol": "NOSUCHUSDTM"})))
        self.attempt("lib check_bind", lambda: self.acct.check_bind(e) or "可以連接")

    def skewed(self, ms):
        """KuCoin is shown a clock `ms` off; nothing of the lib's puts it right meanwhile."""
        clock, run = self.acct._clock, self

        class Skew:
            def __enter__(self):
                run.acct.sync_time()
                self.was = dict(clock)
                clock.update(ms=clock["ms"] + ms, next=float("inf"))

            def __exit__(self, *_):
                clock.update(self.was)
        return Skew()

    def equity(self, when):
        got = self.raw("GET", "/api/v1/account-overview", {"currency": "USDT"})
        self.fact(f"權益，{when}", {k: (got["data"] or {}).get(k) for k in ("accountEquity", "marginBalance", "unrealisedPNL", "availableBalance", "positionMargin",
                                                                       "orderMargin")} if got["code"] == "200000" else self.short(got))

    def k2(self):
        self.equity("現在")
        self.attempt("lib get_equity", lambda: self.acct.get_equity(self.env))
        self.say("K2", "跟 App 的合約帳戶權益對一下。有部位、有掛單時的，K7A 會再印一次")

    def k3(self):
        since = int(time.time()) - 7 * 86400
        self.attempt("lib 的出入金（合約帳戶的劃轉）", lambda: self.acct._get_flows(self.env, since))
        for path in ("/api/v1/deposits", "/api/v1/withdrawals"):
            got = self.raw("GET", path, {"startAt": since * 1000, "endAt": int(time.time() * 1000), "pageSize": 50})
            rows = (got["data"] or {}).get("items") or []
            self.fact(path, {**self.short(got), "rows": [{k: r.get(k) for k in ("currency", "amount", "fee", "status", "isInner", "createdAt")} for r in rows]})

    # ── K4, K5: orders ──
    def twice(self, tag, body):
        """The same id once more: what KuCoin says, and whether it made a second order."""
        was = self.held()
        got, _ = self.post(f"同一個編號再送一次（{tag}）", body)
        time.sleep(3)
        self.fact(f"同一個編號再送一次（{tag}）", {**self.short(got), "部位變了": self.held() - was})

    def k4(self):
        self.fact("撤一個不存在的單號", self.short(self.raw("DELETE", f"{ORDERS}/{'0' * 18}")))
        self.fact("撤一個不存在的編號", self.short(self.raw("DELETE", f"{ORDERS}/client-order/{self.cid()}", {"symbol": self.v})))
        body = self.body("long", 1)
        t = time.time()
        _, rec = self.post("最小市價買單", body)
        oid, rec["id"] = rec["id"], None   # found by our own id
        seen = done = None
        while time.time() - t < 20 and not done:
            self.look(rec)
            seen = seen or rec["row"] and round(time.time() - t, 2)
            done = rec["done"] and round(time.time() - t, 2)
            time.sleep(0.1)
        shown = None
        while time.time() - t < 30 and not shown:
            shown = self.held() == 1 and round(time.time() - t, 2)
            time.sleep(0.2)
        self.fact("從送出算起的秒數", {"用編號查得到": seen, "結束": done, "部位清單看得到": shown, "單號一樣": oid == rec["id"]})
        self.fact("tags", (rec["row"] or {}).get("tags"))
        self.say("K4 那張單的原文", rec["row"])
        self.twice("已成交", body)
        body = self.body("long", 1, type="limit", price=self.px(self.mark() * 0.97), timeInForce="GTC")
        _, rec = self.post("低 3% 的限價買單", body)
        self.fact("撤限價單：多久變結束", self.off(rec)[1])
        self.look(rec, fresh=True)
        self.fact("沒成交就撤掉的，用單號查", self.view(rec))
        self.fact("… 用編號查", self.short(self.raw("GET", f"{ORDERS}/byClientOid", {"clientOid": rec["cid"]})))
        self.twice("已撤掉", body)
        with self.skewed(10000):
            body = self.body("long", 1)
            got, rec = self.post("時鐘快 10 秒，市價買單", body)
            self.fact("時鐘快 10 秒", {"下單": self.short(got), "查單": self.short(self.raw("GET", f"{ORDERS}/byClientOid", {"clientOid": body["clientOid"]})),
                                 "撤單": self.short(self.raw("DELETE", f"{ORDERS}/client-order/{body['clientOid']}", {"symbol": self.v}))})
        got, rec = self.post("時鐘校好，同一個編號再送", body)
        self.fact("時鐘校好，同一個編號再送", self.short(got))
        if rec:
            self.over(rec)
        self.drop = "after"
        self.attempt("lib：市價買單，回應丟掉", lambda: self.order.place_market_order(self.env, self.sym, "long", self.lot, client_order_id=self.cid()))
        self.fact("回應丟掉後的部位", self.held())

    def k5(self):
        self.enter(4)
        self.attempt("lib 平 2 張", lambda: self.order.close_position_partial(self.env, self.sym, "long", 2 * self.lot))
        for left in (1, 0):
            got, rec = self.close(1)
            self.fact(f"平 1 張，剩 {left} 張", {**self.short(got), **self.view(rec)})
        for _ in range(10):
            if self.held() == 0:
                break
            time.sleep(1)
        got, rec = self.close(1, tag="沒有部位時再平 1 張")
        self.fact("沒有部位時平倉", {**self.short(got), **self.view(rec)})
        self.fact("lib 沒有部位時平倉", str(self.attempt("lib 沒有部位時平倉", lambda: self.order.close_position_partial(self.env, self.sym, "long", self.lot))))
        if self.terms["hedge"]:   # what is past the long's size could end up on the other leg, where nothing says it is this script's
            return
        self.enter(1)
        body = {**self.body("long", 2, True), "leverage": self.terms.get("leverage")}
        body = {k: v for k, v in body.items() if v is not None and k != "reduceOnly"}   # a sale of 2 on a long of 1, not reduce-only
        got, rec = self.post("不帶「只減倉」的賣單 2 張，部位 1 張", body)
        self.over(rec)
        time.sleep(2)
        self.fact("不帶「只減倉」的反向單", {**self.short(got), **self.view(rec), "部位": self.held()})

    # ── K6, K7: closing orders and the position ──
    def k6(self):
        got = {}
        for name, held, n in (("停損等於部位", 3, 3), ("停損比部位大", 3, 3), ("停損比部位小（旁邊有自己的）", 5, 3)):
            self.enter(held)
            if name == "停損比部位大":
                _, far = self.stop(n)
                self.close(1, tag="市價平 1 張，停損還掛著")
                self.snap("掛 3 張停損、部位從 3 變 2：停損還在嗎", 停損=far)
                self.off(far)
                held = 2
            rec = self.fires(n)
            if rec:
                self.look(rec, fresh=True)
                got[name] = self.fact(f"{name}（{n} 張對 {held} 張）觸發", {**self.view(rec), "部位": self.held(), "單號變了": str((rec["row"] or {}).get("id")) != rec["id"]})
                self.say("K6 那張單的原文", rec["row"])
            elif name == "停損比部位大" and any(k.startswith("停損 3 張、部位 2 張") for k in self.facts):
                got[name] = "掛不上"
            self.fresh(name)
        self.result("K6", len(got) == 3)

    def k7(self):
        def limit(n):
            return self.post(f"高 3% 限價平 {n} 張", self.body("long", n, True, type="limit", price=self.px(self.mark() * 1.03, buy=False), timeInForce="GTC"))

        def one(name, act):
            self.enter(10)
            recs = act()
            time.sleep(3)
            self.snap(name, **recs)
            self.fresh(name)

        def a1():
            s, c = self.stop(10)[1], limit(5)[1]
            return {"停損10": s, "限價平5": c}

        def a2():
            return {"停損10": self.stop(10)[1], "第二張停損10": self.stop(10, FAR + 0.01)[1]}

        def a3():
            c = limit(10)[1]
            return {"限價平10": c, "市價平5": self.close(5)[1]}

        def market(n):
            def act():
                s = self.stop(10)[1]
                got, c = self.close(n)
                self.fact(f"停損 10 掛著，市價平 {n}：回應", self.short(got))
                return {"停損10": s, f"市價平{n}": c}
            return act

        def ours():
            s = self.stop(10)[1]
            self.off(s)
            s = self.stop(5)[1]
            return {"停損5": s, "市價平5": self.close(5)[1]}
        cases = (("①停損10＋限價平5", a1), ("②兩張停損10", a2), ("③限價平10掛著，市價平5", a3), ("⑤停損10掛著，市價平10", market(10)),
                 ("④⑥停損10掛著，市價平5", market(5)), ("⑦撤停損、掛5、平5", ours))
        for name, act in cases:
            one(name, act)
        self.result("K7", all(name in self.facts for name, _ in cases))

    def result(self, name, ok):
        """K6 and K7 open the later steps, on this contract's venue for good: written down outside the scratch folder."""
        if ok:
            memory("done", {**memory("done"), name: datetime.now(timezone.utc).isoformat()})
        self.then.append(self.say(name, f"{name} 量到了。" if ok else f"{name} 沒有全部量到，後面的步驟先不跑。"))

    def k7a(self):
        self.enter(10)
        s = self.stop(10)[1]
        self.equity("有部位、有停損")
        o = self.app(f"{self.v} 的多單，掛一張「限價平倉」10 張，價格比現價高 5%", self.invite("sell", 10, False))
        if o:
            time.sleep(3)
            self.snap("API 停損10＋App 限價平10", 停損10=s)
            self.say("App 那張單的原文", o)
            self.fact("App 那張還在嗎", str(o["id"]) in {str(x.get("id")) for x in self.standing() or ()})
            self.raw("DELETE", f"{ORDERS}/{o['id']}")
        o = self.app(f"{self.v} 的多單，掛一張「停損」，10 張，價格比現價低 8%", self.invite("sell", 10, True))
        if o:
            time.sleep(3)
            self.snap("API 停損10＋App 停損10", 停損10=s)
            self.say("App 那張停損的原文", o)
        try:
            self.fact("這支掛的停損，App 上看得到嗎", self.ask(f"最後看一下 KuCoin App：{self.v} 有沒有一張 10 張的停損？\n那是這支掛的，不要動它。", "沒看到", "有看到", default=None) or "沒回答")
        except NoWindow:
            pass

    # ── K8: a stop's life ──
    def k8(self):
        for d in ("long", "short"):
            self.enter(2, d)
            got, rec = self.stop(1, -0.01, d, "價格已經過了的停損")
            time.sleep(5)
            self.look(rec)
            self.fact(f"價格已經過了的停損，{d}", {**self.short(got), **self.view(rec), "部位": self.held()})
            self.fresh(d)
        self.enter(2)
        got, rec = self.stop(self.order.get_contract_rules(self.env, self.sym)["max_market"] + 1, 0.3, tag="張數超過市價上限的停損")
        self.fact("張數超過市價上限的停損", self.short(got))
        self.off(rec)
        rec = self.stop(2)[1]
        self.fact("沒觸發的停損，用單號查", self.view(self.look(rec, fresh=True)))
        self.fact("… 用編號查", self.short(self.raw("GET", f"{ORDERS}/byClientOid", {"clientOid": rec["cid"]})))
        was = (rec["row"] or {}).get("stopPrice")

        def changed(rows):
            now = [o for o in rows if o.get("symbol") == self.v and o.get("stop") and not self.kept(o)]
            hit = next((o for o in now if str(o.get("stopPrice")) != str(was)), None)
            if hit and not self.own_order(hit) and int(float(hit.get("size") or 0)) == 2 and hit.get("side") == "sell":
                self.invited[str(hit["id"])] = hit
            return hit
        o = self.app(f"把 {self.v} 那張停損（{was}）的價格改低一點", changed)
        if o:
            self.look(rec, fresh=True)
            self.fact("在 App 改價之後", {"原本那張": self.view(rec), "現在": {k: o.get(k) for k in ("id", "clientOid", "stopPrice", "size", "reduceOnly", "closeOrder")},
                                     "單號一樣": str(o.get("id")) == rec["id"]})
        pid = next((r.get("id") for r in self.rows() if r.get("symbol") == self.v), None)
        self.close(2, tag="平光，停損還掛著")
        t = time.time()
        gone = self.over(rec, secs=60)
        self.look(rec, fresh=True)
        self.fact("部位平光後，停損多久被撤", {"秒": round(time.time() - t, 1) if gone else "60 秒還在", **self.view(rec)})
        self.fresh("平光")
        self.enter(1)
        self.fact("再開倉，部位的 id 變了", next((r.get("id") for r in self.rows() if r.get("symbol") == self.v), None) != pid)

    def k8w(self):
        if self.keep:
            raise Enough("K8W 那張已經掛著了，8 天後跑 K8X")
        body = self.body("long", 1, stop="down", stopPrice=self.px(self.mark() * 0.5), stopPriceType="MP")
        self.keep = body["clientOid"]
        memory("week", {"cid": self.keep, "symbol": self.sym, "at": time.time()})   # before it leaves
        got, rec = self.post("留 8 天的那張", body)
        if got["code"] != "200000":
            memory("week", {"none": 1})
            self.keep = None
            return
        self.recs.remove(rec)
        self.fact("留在帳戶裡的那張", f"{rec['id']}，8 天後跑 --only K8X。其他步驟會略過它")

    def k8x(self):
        w = memory("week")
        if not w.get("cid") or w["symbol"] != self.sym:
            raise Enough(f"{self.sym} 沒有 K8W 留下的單")
        q = {"clientOid": w["cid"]}
        self.fact("掛了幾天", round((time.time() - w["at"]) / 86400, 1))
        self.fact("撤之前查", self.raw("GET", f"{ORDERS}/byClientOid", q))
        self.fact("撤", self.short(self.raw("DELETE", f"{ORDERS}/client-order/{w['cid']}", {"symbol": self.v})))
        time.sleep(5)
        self.fact("撤之後查", self.raw("GET", f"{ORDERS}/byClientOid", q))
        rows = self.standing()
        if rows is None or any(self.kept(o) for o in rows):
            self.then.append(self.say("K8X", "留 8 天的那張還在，或讀不到。過一下再貼一次 K8X，還在就到 App 撤。"))
            return
        memory("week", {"none": 1})
        self.keep = None
        self.then.append(self.say("K8X", "留 8 天的那張已經撤掉。"))

    # ── K9: a funding settlement ──
    def k9(self):
        at = self.settles()
        wait = at - time.time() - 75
        if wait > 0:
            self.say("K9", f"等到 {datetime.fromtimestamp(at):%H:%M} 的結算，現在帳戶裡什麼都沒有")
            time.sleep(wait)
        self.alone()
        self.refresh_price()
        self.clock(self.step.minutes * 60)
        self.enter(1)
        stop = self.stop(1)[1]
        rest = lambda: self.body("long", 1, type="limit", price=self.px(self.mark() * 0.95), timeInForce="GTC")   # noqa: E731
        order = self.post("結算前掛著的限價單", rest())[1]
        log = []
        while time.time() < at + 300:
            t = time.time()
            for r in self.recs:   # one that was refused counts as there until it was looked for
                self.look(r)
            got, rec = self.post("探測", rest())
            line = {"差幾秒": round(t - at, 1), "下單": got["code"]}
            if got["code"] == "200000":
                line["撤單"] = (self.off(rec, "探測")[0] or {}).get("code")
            log.append(line)
            busy = [x for x in log if "300015" in (x["下單"], x.get("撤單"))]
            if t > at + 90 and (not busy or t - at > busy[-1]["差幾秒"] + 60):
                break
            time.sleep(max(0.0, 5 - (time.time() - t)))
        busy = [x["差幾秒"] for x in log if "300015" in (x["下單"], x.get("撤單"))]
        self.fact("每次探測", log)
        self.fact("300015 從第幾秒到第幾秒", [busy[0], busy[-1]] if busy else "沒有遇到")
        self.snap("過了結算還在嗎", 停損=stop, 限價單=order)

    # ── K10–K12, K15 ──
    def k10(self):
        for name, off in (("掛得住", 0.97), ("會吃單", 1.005)):
            body = self.body("long", 1, type="limit", price=self.px(self.mark() * off), timeInForce="GTC", postOnly=True)
            got, rec = self.post(f"只掛不吃單，{name}", body)
            time.sleep(2)
            self.fact(f"只掛不吃單，{name}", {**self.short(got), **self.view(self.look(rec, fresh=True))})
            if not rec["done"]:
                self.fact("撤限價單：多久變結束", self.off(rec)[1])
        for name, off in (("掛得住", 0.97), ("會吃單", 1.005)):
            got = self.attempt(f"lib 只掛不吃單，{name}", lambda off=off: self.order.place_limit_order(
                self.env, self.sym, "long", self.lot, self.mark() * off, client_order_id=self.cid(), post_only=True))
            if isinstance(got, dict) and got.get("order_id"):
                self.attempt("lib 撤單", lambda got=got: self.order.cancel_order(self.env, self.sym, order_id=got["order_id"]))
        self.say("K10", "成交一部分再撤的，碰不到就量不了，這裡沒量")

    def k11(self):
        hedge, cross = self.terms["hedge"], self.terms["marginMode"] == "CROSS"
        mode = self.mode()
        self.fact("模式", mode)
        if not cross:
            body = {k: v for k, v in self.body("long", 1).items() if k != "leverage"}
            got, rec = self.post("逐倉不帶槓桿", body)
            self.over(rec)
            self.fact("逐倉不帶槓桿", {**self.short(got), **self.view(rec), "槓桿": [r.get("leverage") for r in self.rows()]})
        self.attempt("lib 進場", lambda: self.order.place_market_order(self.env, self.sym, "long", self.lot))
        if not cross:
            got, rec = self.post("有部位時帶別的槓桿", {**self.body("long", 1), "leverage": 3})
            self.over(rec)
            self.fact("有部位時帶別的槓桿（3 倍）", {**self.short(got), **self.view(rec), "槓桿": [r.get("leverage") for r in self.rows()]})
        self.fact("全倉槓桿，跟 App 對", self.raw("GET", "/api/v2/getCrossUserLeverage", {"symbol": self.v})["data"])
        self.say("部位的原文", self.rows())
        n = self.lot
        self.attempt("lib 掛停損", lambda: self.order.place_protective_orders(self.env, self.sym, "long", sl_price=self.mark() * (1 - FAR), qty=n))
        self.attempt("lib 看停損", lambda: self.order.get_open_algo_orders(self.env, self.sym))
        if hedge:
            self.attempt("lib 開空單", lambda: self.order.place_market_order(self.env, self.sym, "short", n))
            self.fact("多空兩列", [{k: r.get(k) for k in ("id", "positionSide", "currentQty", "marginMode", "leverage")} for r in self.rows()])
            self.attempt("lib 平空單", lambda: self.order.close_position_partial(self.env, self.sym, "short", n))
        self.attempt("lib 撤停損", lambda: self.order.cancel_protective_orders(self.env, self.sym))
        self.attempt("lib 平多單", lambda: self.order.close_position_partial(self.env, self.sym, "long", 4 * n))
        time.sleep(2)
        self.fact("平完的部位", self.held())
        if hedge and not cross:
            self.fresh("K11")
            self.two_leverages()
        if not cross:
            self.then.append(self.leverage_left())
        self.then.append(self.say("K11", f"這次是{mode}。四種都要跑：到 App 切換保證金模式或單向／雙向，再貼一次。四種都跑完，切回單向再跑 K8W。"))

    def two_leverages(self):
        """Whether a long and a short of one contract have a leverage each: lib/order_kucoin._entry_terms takes it that they do."""
        rows, asked = [], {"long": 5, "short": 3}
        for d, lev in asked.items():
            got, rec = self.post(f"{'多' if d == 'long' else '空'}單 {lev} 倍", {**self.body(d, 1), "leverage": lev})
            self.over(rec)
            self.fact(f"{'多' if d == 'long' else '空'}單用 {lev} 倍開", {**self.short(got), **self.view(rec)})
            time.sleep(2)
            rows.append({self.acct.side_of(r): r.get("leverage") for r in self.rows() if r.get("symbol") == self.v})
        seen = [{d: self.acct._num(x) for d, x in r.items()} for r in rows]
        near = lambda x, lev: x is not None and abs(x - lev) < 0.5   # noqa: E731 — '4.99' is 5
        if near(seen[0].get("long"), 5) and near(seen[1].get("long"), 5) and near(seen[1].get("short"), 3):
            said = "多空各用各的槓桿，現在的寫法可以用。"
        elif set(seen[1]) == {"long", "short"} and None not in seen[1].values() and abs(seen[1]["long"] - seen[1]["short"]) < 0.5:
            said = "多空共用一個槓桿，現在的寫法不能開放：進場會改到另一邊的。"
        else:
            said = "多空槓桿看不出來，先不要開放，把結果貼給 Claude。"
        self.then.append(self.fact("雙向逐倉，多空的槓桿", {"開多之後": rows[0], "開空之後": rows[1], "結論": said})["結論"])

    def leverage_left(self):
        return f"{self.sym} 的逐倉槓桿可能被這次改過，要用原本的就到 App 調回來。"

    def k12(self):
        if self.terms["marginMode"] == "ISOLATED":
            self.then.append(self.leverage_left())
        got, rec = self.post("0 張", self.body("long", 0))
        self.fact("0 張", self.short(got))
        for name, off in (("高 30%", 1.3), ("低 60%", 0.4)):
            got, rec = self.post(f"限價{name}", self.body("long", 1, type="limit", price=self.px(self.mark() * off), timeInForce="GTC"))
            self.over(rec, secs=3)
            self.fact(f"限價{name}", {**self.short(got), **self.view(rec)})
            self.off(rec)
        free = self.acct._num((self.raw("GET", "/api/v1/account-overview", {"currency": "USDT"})["data"] or {}).get("availableBalance"))
        n = min(self.step.most, int(MAX_ORDER_USDT * 0.95 / self.one))
        if free is None or free > n * self.one * 0.8 or self.terms["marginMode"] == "CROSS":
            self.say("K12", f"可用餘額 {free}，或是全倉：「錢不夠」量不到，跳過。要量的話，切逐倉、把餘額移到剩 10 USDT 再跑")
            return
        got, rec = self.post("用 1 倍買超過餘額的", {**self.body("long", n), "leverage": 1})
        self.over(rec)
        self.fact("錢不夠", {**self.short(got), **self.view(rec)})

    def k15(self):
        for d in ("long", "short"):
            self.enter(2, d)
            m, was = self.mark(), self.held()
            self.st_ok = True
            try:
                got, rec = self.post("一張帶停損停利", {**self.body(d, 1, True), "stopPriceType": "MP", "triggerStopUpPrice": self.px(m * 1.15, buy=False),
                                                   "triggerStopDownPrice": self.px(m * 0.85)}, ST_ORDERS)
            finally:
                self.st_ok = False
            time.sleep(4)
            now = self.held()
            rows = [o for o in self.standing() or () if not self.kept(o)]
            for o in rows:
                self.invited[str(o["id"])] = o   # its two legs may have ids of their own
            self.fact(f"帶停損停利的單，{d}", {**self.short(got), **self.view(rec), "部位": [was, now], "清單上幾張": len(rows)})
            self.say("清單的原文", rows)
            self.fresh(d)

    # ── the run ──
    @property
    def lot(self):
        return float(self.acct.lot(self.v))

    def refresh_price(self):
        self.one = self.lot * self.mark()

    def settles(self):
        """The next funding settlement (epoch s): the contract's own time, else the next 4-hour mark."""
        row = self.acct.public(f"/api/v1/contracts/{self.v}")
        ms = self.acct._num(row.get("nextFundingRateDateTime"))
        now = time.time()
        return ms / 1000 if ms and ms / 1000 > now else (now // 14400 + 1) * 14400

    def prepare(self, steps):
        """Why nothing may be sent, or None."""
        self.sym, self.v = self.a.symbol, self.order.venue_symbol(self.a.symbol)
        info = self.acct.key_info(self.env)
        rights = {x.strip().lower() for x in str(info.get("permission") or "").split(",")}
        if "futures" not in rights or rights - {"general", "futures"}:
            return f"金鑰的權限是 {info.get('permission')}，只要 General 和 Futures"
        if self.acct.account_mode(self.env) != self.acct.CLASSIC:
            return "這是統一帳戶，要先在 KuCoin 切回經典帳戶"
        state = self.acct.public("/api/v1/status")
        if state.get("status") != "open":
            return f"KuCoin 合約現在是 {state}"
        rules = self.order.get_contract_rules(self.env, self.sym)
        self.refresh_price()
        if rules["status"] != "Open" or self.one > MAX_CONTRACT_USDT:
            return f"{self.sym} 現在 {rules['status']}、一張 {self.one:.2f} USDT，不能用來測"
        mode = self.order._margin_mode(self.env, self.v)
        hedge = self.order.get_position_mode(self.env) == "hedge"
        if self.a.expect and self.a.expect != mode.lower() or self.a.expect_side and (self.a.expect_side == "hedge") != hedge:
            return f"帳戶現在是{'雙向' if hedge else '單向'}、{'全倉' if mode == 'CROSS' else '逐倉'}，跟這次要的不一樣，到 App 切好再跑"
        if hedge and set(steps) - {"K5", "K8W", "K8X", "K9", "K10", "K11", "K12"}:
            return "帳戶是雙向，這幾步要單向才量得準。到 App 切成單向再跑"
        self.terms = {"marginMode": mode, "hedge": hedge, **({"leverage": 5} if mode == "ISOLATED" else {})}
        self.alone()
        memory("run", {**memory("run"), "cut": False})
        done = memory("done")
        if set(steps) & set(AFTER_K7) and not {"K6", "K7"} <= set(done):
            return f"K6、K7 還沒有結果（有的：{'、'.join(sorted(done)) or '沒有'}），後面的步驟先不跑"
        need = sum(STEPS[s].minutes for s in steps if s != "K9") * 60 + BEFORE_SETTLE_S + ASK_S
        left = self.settles() - time.time()
        if left < need:   # K9 too: it needs to be there before it
            return f"再 {left / 60:.0f} 分鐘就是資金費結算，這次要 {need / 60:.0f} 分鐘。等結算過了 5 分鐘再跑"
        self.say("帳戶", f"空的。{self.mode()}；{self.sym} 一張約 {self.one:.2f} USDT")
        return None

    def clock(self, seconds=0):
        if hasattr(signal, "alarm"):
            signal.alarm(int(seconds))

    def go(self, steps):
        for name in [s for s in steps if s in READS]:
            self.one_step(name)
        steps = [s for s in steps if s not in READS]
        if not steps:
            return
        why = self.prepare(steps) or self.consent(steps)
        if why:
            self.status, self.why = 3, self.say("STOP", why + "。")
            return
        for name in steps:
            self.one_step(name)
            left = self.flat(name)
            if left:
                self.say("STOP", f"{name} 之後沒有清乾淨：{left}")
                self.status, self.why = 6, f"{name} 之後沒有馬上收乾淨，停下來了。"   # end() goes on closing
                return

    def one_step(self, name):
        self.name, self.step, self.sends = name, STEPS[name], 0
        self.say(name, STEPS[name].what)
        if name not in READS:
            self.alone()
            self.refresh_price()
        try:
            if name != "K9":   # it starts its own when the settlement is near
                self.clock(STEPS[name].minutes * 60)
            getattr(self, name.lower())()
        except (Enough, NotAlone):
            raise
        except Exception as e:
            self.status = 6
            self.undone.append(name)
            self.say(f"{name} 沒做完", f"{type(e).__name__}: {str(e)[:400]}")
        finally:
            self.clock()
            self.step = self.drop = None

    def end(self):
        self.clock()
        for sig in SIGNALS:
            signal.signal(sig, signal.SIG_IGN)   # nothing cuts the closing short
        if not self.sym:
            return
        self.stopped = self.step = None
        try:
            left = self.collect() if self.at_risk else {}
        except Exception as e:
            left = {"收的時候出錯": f"{type(e).__name__}: {str(e)[:200]}"}
        self.panels()
        yours = []
        try:
            rows, orders = self.rows(), self.standing()
            yours, self.unread = self.theirs(rows, orders), orders is None
        except Exception as e:
            self.unread = True
            self.say("最後沒讀到帳戶", str(e)[:200])
        self.left, self.yours = left, yours
        if left or yours:
            self.status = 5 if left else 4
        self.say("END", left or ("帳戶裡還有不是這支腳本的，沒有動" if yours else "這支腳本的都沒有了，帳戶裡還有沒有別的，這次讀不到" if self.unread else "帳戶是空的：沒有部位、沒有掛單、沒有停損" + ("（K8W 那張還留著）" if self.keep else "")))

    def report(self, steps):
        """The last window: what was seen last, and what is yours to do. It stays when this process is gone."""
        says = [self.why or f"{'、'.join(steps)} 跑完了" + (f"，{'、'.join(self.undone)} 有地方沒量到。" if self.undone else "。")]
        if self.left:
            says.append(f"還沒確定收乾淨，這支不會再動。{self.last_seen()}\n{by_hand(self.sym)}")
        elif not self.at_risk:
            says.append("沒有送任何單。" if "K8X" not in steps or self.why else "")
        else:
            says.append("這支開的都收掉了。最後查到：部位 0 張，沒有它的掛單和停損。" + ("留 8 天的那張買單還掛著，不用撤。" if self.keep else ""))
        if self.yours:
            says.append(f"帳戶裡還有不是這支的，沒有動：{'；'.join(self.yours)}")
        elif self.unread:
            says.append("帳戶裡有沒有別的部位或掛單，最後沒讀到。到 KuCoin App 看一眼。")
        if not self.why and not self.left:
            says += self.then
        text = "\n\n".join(x for x in (*says, f"紀錄：{self.log_path}") if x)
        self.say("視窗", text)
        try:
            self.window(text, "好")
        except NoWindow as e:
            self.say("視窗", f"跳不出來：{e}")


def worker(a, steps, log_path):
    """The process that trades. Its stdin is the one that started it: when that is gone, this ends as if stopped."""
    def watch():
        try:
            while os.read(0, 1):   # not sys.stdin: its lock, held here, aborts the process on its way out
                pass
        except OSError:
            pass
        os.kill(os.getpid(), signal.SIGTERM)

    if sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    threading.Thread(target=watch, daemon=True).start()
    status = trade(a, steps, log_path)
    memory("run", {**memory("run"), "ended": status})
    return status


def trade(a, steps, log_path):
    run = Run(a, log_path)

    def stop(signum, _frame):
        if run.ending:
            return
        run.timed_out = signum == getattr(signal, "SIGALRM", None)
        for sig in SIGNALS:
            signal.signal(sig, signal.SIG_IGN)   # one is enough: the next would cut the closing short
        if run.on_wire:
            run.stopped = signum   # its answer first: what is on its way has to be known to be closed
        else:
            raise KeyboardInterrupt(f"signal {signum}")
    for sig in SIGNALS:
        signal.signal(sig, stop)
    try:
        try:
            run.go(steps)
        except NotAlone as e:
            run.status = 4
            run.say("STOP", str(e))
            run.why = "帳戶裡有不是這次開的東西，停下來了。" + ("上一次中途斷了，可能是它留下的。" if memory("run").get("cut") else "") + "處理完再跑。"
        except Enough as e:
            run.status = 3
            run.why = run.say("STOP", f"{e}。")
        run.ending = True   # stop() does nothing from here on, and here it is still caught: end() closes whatever is there
    except KeyboardInterrupt:
        run.status = 6
        run.why = run.say("STOP", "這一步超過說好的時間，停下來了。" if run.timed_out else "被停掉了。")
    except BaseException as e:  # noqa: B036 — written down, then the account is closed
        run.ending = True
        run.status = 6
        run.say("CRASH", f"{type(e).__name__}: {str(e)[:400]}")
        run.why = "程式出錯，停下來了。"
    run.ending = True
    run.end()
    if a.trade:
        run.report(steps)
    run.say("FACTS", run.facts)
    run.say("EXIT", str(run.status))
    return run.status


def lock():
    """The one run there can be: its file, held for as long as this process lives; None = another has it."""
    import fcntl
    f = open(os.path.join(HOME, "running"), "a+", encoding="utf-8")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def under_way():
    """{'pid','log'} of the run under way, None = none is."""
    f = lock()
    if f is not None:
        f.close()
        return None
    return memory("run") or None


def start(argv, **kw):
    return subprocess.Popen([sys.executable, "-u", os.path.abspath(__file__), *argv], start_new_session=True, **kw)


def front(argv):
    """Starts the worker and shows what it says. Ctrl-C goes on to it, and its closing is waited for."""
    child = start([*argv, "--worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def stop(_sig, _frame):
        try:
            child.send_signal(signal.SIGINT)
        except OSError:
            pass
        os.write(1, "收到停止，等它收完……\n".encode())
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)
    for line in child.stdout:
        print(line.decode("utf-8", "replace").rstrip("\n"), flush=True)
    return child.wait()


def behind(argv, sym):
    """Waits for the worker, in the background, and says so when it was gone before it could say how it ended."""
    with open(os.open(os.path.join(HOME, "output.txt"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
        child = start([*argv, "--worker"], stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT)
    code, last = child.wait(), memory("run")
    known = last.get("pid") == child.pid
    if not known or "ended" not in last:
        sent = known and last.get("sent")
        try:
            Window(f"程式中途斷了，不會再幫你收。現在{by_hand(sym)}\n\n收乾淨之前不要再貼。" if sent else "程式沒跑完就斷了，沒有送任何單。把這句貼給 Claude。", "好")
        except NoWindow:
            pass
    return code


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default="")
    ap.add_argument("--trade", action="store_true")
    ap.add_argument("--confirm", default="", help=argparse.SUPPRESS)   # tests only: no window is shown, nor asked
    ap.add_argument("--only", default="")
    ap.add_argument("--symbol", default=CANDIDATES[0], choices=CANDIDATES)
    ap.add_argument("--expect", default="", choices=("", "cross", "isolated"))
    ap.add_argument("--expect-side", default="", choices=("", "oneway", "hedge"))
    ap.add_argument("--no-partner", action="store_true")
    ap.add_argument("--stop", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--behind", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    os.makedirs(HOME, mode=0o700, exist_ok=True)
    if a.stop or a.status:
        now = under_way()
        if a.stop and now:
            os.kill(int(now["pid"]), signal.SIGINT)
            print("叫它停了，正在平倉、撤單", flush=True)
            for _ in range(SETTLING_S):
                time.sleep(1)
                if not under_way():
                    break
        last = now or memory("run")
        print("現在沒有在跑" if not now or a.stop and not under_way() else "還在跑")
        if last.get("log") and os.path.exists(last["log"]):
            with open(last["log"], encoding="utf-8") as f:
                print("".join(f.readlines()[-25:]) + f"紀錄檔：{last['log']}")
        return 0
    asked = [s.strip().upper() for s in a.only.split(",") if s.strip()]
    if "K13" in asked or "K14" in asked:
        print(CHECKLIST)
        return 0
    if bad := [s for s in asked if s not in STEPS]:
        ap.error(f"沒有這一步：{'、'.join(bad)}")
    steps = [s for s in STEPS if s in asked] if asked else list(READS)
    trades = [s for s in steps if s not in READS]
    if trades and not a.trade:
        ap.error(f"{'、'.join(trades)} 會送單，要加 --trade")
    if a.trade and not trades:
        ap.error("--trade 要用 --only 說要跑哪一步")
    if "K9" in steps and steps != ["K9"]:
        ap.error("K9 要自己一個人跑")
    if not a.env:
        ap.error("要 --env")
    if a.confirm and a.confirm != code_for(a, steps):
        print("--confirm 對不上，沒有送任何單")
        return 3
    if a.behind:
        return behind([x for x in argv if x != "--behind"], a.symbol)
    if a.trade and not a.confirm and not a.worker:
        load_env(os.path.abspath(os.path.expanduser(a.env)))   # what is wrong with it is said here
        if under_way():
            print("已經有一輪在跑了：--status 看進度，--stop 停掉")
            return 3
        print(limits(a, steps) + "\n\n還沒有送任何單。先讀帳戶，約 1 分鐘內會跳出視窗，按了「送出」才送。這個畫面可以不用管。\n中途要停：同一支腳本加 --stop；看進度：--status", flush=True)
        start([*argv, "--behind"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return 0
    if not a.worker:
        return front(argv)
    held = lock()
    if held is None:
        print("已經有一輪在跑了：--status 看進度，--stop 停掉")
        return 3
    log_path = os.path.join(HOME, f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{'-'.join(steps)}.log")
    was = memory("run")
    memory("run", {"pid": os.getpid(), "log": log_path, "cut": bool(was.get("cut") or was.get("sent") and "ended" not in was)})
    print(f"紀錄檔：{log_path}", flush=True)
    return worker(a, steps, log_path)


if __name__ == "__main__":
    sys.exit(main())
