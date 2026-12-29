"""富邦期貨 on a REAL account: buys 1 lot of 微台 at market, then sells it. Run by hand, never by the suite.

At most two orders, each behind its own blank Enter; anything else typed sends nothing. The orders go through
lib/fubon_worker.execute, the path Blave uses. The gate is opened in this process only. Started by a script that puts
lib/ and the SDK in a throwaway folder; tests/check_fubon_one_lot.py drives it with a fake SDK.

Not covered: one order of 2 lots, a partial fill, closing more than is held, the largest position lag of 20 sends,
the reconciler and lib/order_fubon's request files.
"""
import getpass
import os
import re
import signal
import stat
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("BLAVE_AGENT_HOME", ROOT)

from lib import fubon_vault as vault, fubon_worker as w, president_contracts as contracts, tw_clock  # noqa: E402

SYMBOL, LOTS = "TMF", 1
LEAVE_S = 900          # not started with less of the session left than this
# lib/tw_clock knows the weekly hours, no holiday: from a last night session's end to the next open, Taipei
HOLIDAYS = (("2026-12-25 05:00", "2026-12-28 08:45"), ("2027-01-01 05:00", "2027-01-04 08:45"))
SHOW_S, SHOW_EVERY_S = 120.0, 3.0   # how long a fill may take to show in the positions
TWICE_GAP_S, READ_FOR_S = 10.0, 120.0
SIGNALS = [s for s in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", None)) if s is not None]
SDK_NAMES = frozenset(("set_on_event", "set_on_futopt_order", "set_on_order_futopt_changed", "set_on_futopt_filled",
                       "apikey_login", "init_realtime", "marketdata", "futopt_accounting", "logout"))
APP = """
現在到富邦 app 看兩次：
  第一次：現在。看期貨的委託、成交、部位。
  第二次：5 分鐘後再看一次。晚到的成交這時才會出現。
微台部位要是 0 口，也不要有還在等的委託。有的話在 app 平掉、刪掉。"""


class Halt(Exception):
    """This run ends here; the text is for the user."""


class Orders:
    """The SDK's order object: an order goes out only while `run.agreed` holds the very one that was shown."""

    def __init__(self, real, run):
        self._real, self._run = real, run

    def place_order(self, acct, order):
        run = self._run
        if run.stopped or run.agreed is None or run.agreed.get("order") is not order:
            raise PermissionError("not agreed to")
        buys, run.agreed = run.agreed.get("action") == "buy", None
        run.out += 1
        if buys:
            run.doubt = "買單送出了，還沒在帳上看到"
        else:
            run.unsold = True
        return self._real.place_order(acct, order)

    def get_order_results(self, acct):
        return self._real.get_order_results(acct)

    def cancel_order(self, acct, row):   # lib/fubon_worker._take_back: its own order, taken as a pre-order
        return self._real.cancel_order(acct, row)


class Sdk:
    def __init__(self, real, run):
        self._real, self._run = real, run

    @property
    def futopt(self):   # asked for each time: the SDK may set it only at the login
        return Orders(self._real.futopt, self._run)

    def __getattr__(self, name):
        if name not in SDK_NAMES:
            raise PermissionError(f"{name} is not used here")
        return getattr(self._real, name)


class Run:
    def __init__(self, log=None):
        self.log, self.s, self.code = log, None, None
        self.agreed, self.out, self.stopped, self.busy = None, 0, False, False
        self.doubt = None      # why what was sent is not accounted for
        self.unsold = False    # the sale went out and how it ended is not known
        self.bought = False    # 富邦 reported the buy filled, and no sale went out since
        self.screen = None     # the terminal itself, past quiet_sdk's mask
        self._order = w._order

    # ── screen ──
    def say(self, text, keep=False):
        """`keep`: also in the result file (never the margin, never an account). Whatever comes from 富邦 or an exception is
        masked where it is put into `text`: the mask over a whole line would blank "1 口" for a password of "1"."""
        try:
            if self.screen is None:
                print(text, flush=True)
            else:
                os.write(self.screen, f"{text}\n".encode())
        except (OSError, ValueError):
            pass   # the window was closed: the reads and the logout still run
        if keep and self.log:
            try:
                with open(self.log, "a", encoding="utf-8") as f:
                    f.write(f"{datetime.now(timezone(timedelta(hours=8))):%Y-%m-%d %H:%M:%S}｜{text}\n")
            except OSError:
                pass

    def enter(self, text):
        """True on a blank Enter alone. What was typed before the question does not count."""
        self.say(text)
        try:
            import termios
            termios.tcflush(sys.stdin, termios.TCIFLUSH)
        except Exception:  # noqa: BLE001 — not a terminal
            pass
        try:
            return input() == ""
        except EOFError:
            return False

    def on_signal(self, _signum, _frame):
        again, self.stopped = self.stopped, True
        if not self.busy and not again:   # busy: an order may be on its way, its answer first
            raise KeyboardInterrupt

    # ── reads ──
    def held(self):
        """{month code: net} of 微台 on the whole account."""
        return {r["productid"]: r["net"] for r in w.read_positions(self.s)["positions"] if r["root"] == SYMBOL}

    def shows(self, want):
        """The positions read `want` within SHOW_S; the seconds it took, else None."""
        began = time.time()
        while True:
            try:
                if self.held() == want:
                    return time.time() - began
            except (w.SdkStuck, w.SessionGone):
                return None
            except Exception as e:  # noqa: BLE001
                self.say(f"部位這次沒讀到：{w.redact(e)[:200]}")
            if time.time() - began >= SHOW_S:
                return None
            time.sleep(SHOW_EVERY_S)

    def settled(self):
        """What is held by two reads in a row that agree, both begun after the settle window; None = not known."""
        time.sleep(max(0.0, vault.settled_at() - time.time()))
        end, last = time.time() + READ_FOR_S, None
        while True:
            try:
                now = self.held()
                if now == last:
                    return now
                last = now
            except (w.SdkStuck, w.SessionGone):
                return None
            except Exception as e:  # noqa: BLE001
                last = None
                self.say(f"部位這次沒讀到：{w.redact(e)[:200]}")
            if time.time() >= end:
                return None
            time.sleep(TWICE_GAP_S)

    # ── orders ──
    def build(self, code, fields, user_def):
        """In place of lib/fubon_worker._order: nothing but what was shown is made into an order."""
        a = self.agreed
        if self.stopped or a is None or (code, fields["symbol"], fields["action"], fields["intent"], fields["qty"]) != \
                (self.code, SYMBOL, a["action"], a["intent"], LOTS):
            raise w.UserRefusal("這張單跟畫面上寫的不一樣，沒有送出")
        a["order"] = self._order(code, fields, user_def)
        return a["order"]

    def send(self, action, intent, months):
        """One order through lib/fubon_worker.execute → (its answer, whether it left this computer)."""
        if not w._in_session() or holiday(tw_clock.corrected()):
            raise Halt("現在不是交易時間，沒有送出。")
        before, self.busy = self.out, True
        self.agreed = {"action": action, "intent": intent}
        try:
            r = w.execute(self.s, {"venue": "fubon", "market": "futures", "symbol": SYMBOL, "action": action, "qty": LOTS,
                                   "unit": "contracts", "intent": intent, "book_months": months,
                                   "expires_at": time.time() + vault.ORDER_SETTLE_S + 40})
        finally:
            self.agreed, self.busy = None, False
            sent = self.out > before
        if sent:
            self.bought = intent == "entry" and float(r.get("fill_qty") or 0) > 0
        self.say(f"結果：{r['status']}｜富邦狀態 {r.get('broker_status', '無')}｜成交 {r.get('fill_qty', 0):g} 口"
                 f"｜均價 {r.get('avg_fill_price')}" + (f"｜送單前讀帳 {r['read_s']:g} 秒、送出到有結果 {r['report_s']:g} 秒" if "read_s" in r else "") + (f"｜{w.redact(r['error'])[:200]}" if r.get("error") else ""), keep=True)
        return r, sent

    def go(self):
        self.s = w.open_session(lambda: Sdk(w._sdk()[0].FubonSDK(30, 2), self), self.login)
        self.say("登入成功，找到一個期貨帳號。", keep=True)
        margin = w.read_margin(self.s)["available"]
        self.say(f"可用保證金：{'富邦沒有給' if margin is None else f'{margin:,.0f} 元'}")
        try:
            held = self.held()
        except w.BothSides as e:
            raise Halt(f"{e} 沒有送單。") from None
        if held:
            raise Halt("帳上已經有微台：" + self.lots(held) + "。這支只在微台是 0 口時跑，沒有送單。")
        self.code = contracts.computed_near(SYMBOL)
        year, month = contracts.month_of(self.code)
        name = f"微台 {year} 年 {month} 月（{self.code}）"
        if not self.enter(f"\n第 1 張單，真的會成交：\n  商品：{name}\n  方向：買進，開新倉\n  口數：{LOTS} 口，市價\n"
                          "  指數每動 1 點，賺賠 10 元，另有手續費和交易稅\n"
                          "先確認富邦 app 裡沒有微台的掛單。\n直接按 Enter 就送出。打任何字再按 Enter，不送、結束。"):
            raise Halt("你沒有按空白的 Enter，沒有送單。")
        if not time_left():
            raise Halt("離收盤不到 15 分鐘，或已經收盤，沒有送單。")
        r, sent = self.send("buy", "entry", [])
        if not sent:
            raise Halt("這張買單沒有送出。")
        if r["status"] == "rejected":
            self.doubt = None
            raise Halt("富邦沒有收這張買單。")
        self.stop_here()
        self.say("等帳上出現這 1 口…")
        took = self.shows({self.code: LOTS})
        if took is None:
            raise Halt("帳上認不出這 1 口，不送平倉單。" if self.bought else "帳上一直沒有剛好出現這 1 口，不送平倉單。")
        self.doubt = None
        self.say(f"帳上看到 1 口了，成交回報後 {took:.1f} 秒內", keep=True)
        while not self.enter(f"\n第 2 張單，真的會成交：\n  商品：{name}\n  方向：賣出，平掉剛才買的\n  口數：{LOTS} 口，市價\n"
                             "直接按 Enter 就送出。"):
            if self.stopped or not self.enter("沒有送出，這 1 口還在帳上。\n直接按 Enter，回到上一題。打任何字再按 Enter，留著這 1 口結束。"):
                raise Halt("沒有送平倉單。")
        r, sent = self.send("sell", "reduce", [contracts.ym(year, month)])
        if not sent:
            raise Halt("這張平倉單沒有送出。")
        self.unsold = r["status"] not in ("filled", "rejected")
        self.stop_here()

    def stop_here(self):
        if self.stopped:
            raise KeyboardInterrupt

    def unread_rows(self):
        """What the positions list that is not read as 大台 or 小台, in 富邦's own words: its code for 微台 is not confirmed."""
        try:
            raw = self.s.ask("positions", self.s.sdk.futopt_accounting.query_single_position, self.s.acct) or []
        except Exception as e:  # noqa: BLE001
            return self.say(f"部位查詢讀不到：{w.redact(e)[:200]}", keep=True)
        rows = [p for p in raw if w.SYMBOLS.get(str(getattr(p, "symbol", "") or "").strip().upper()) in (None, SYMBOL)]
        for p in rows:
            self.say("帳上的部位：" + "｜".join(f"{name} {row_text(getattr(p, k, None))}" for name, k in (
                ("代號", "symbol"), ("月份", "expiry_date"), ("方向", "buy_sell"), ("買賣權", "call_put"),
                ("口數", "orig_lots"), ("可平", "tradable_lot"))), keep=True)
        if not rows:
            self.say("部位查詢裡沒有大台、小台以外的部位。", keep=True)

    @staticmethod
    def lots(held):
        return "、".join(f"{code} {'多' if n > 0 else '空'}單 {abs(n)} 口" for code, n in sorted(held.items()))

    def end(self):
        """What is on the account now, as read. True only when it is known to be flat."""
        if not self.out:
            self.say("這次沒有送出任何單。", keep=True)
            return True
        self.say(f"\n最後讀兩次帳，最多約 {(vault.ORDER_SETTLE_S + READ_FOR_S) / 60:.0f} 分鐘，先別關視窗…")
        try:
            held = self.settled()
        except Exception as e:  # noqa: BLE001
            self.say(f"讀帳出錯：{w.redact(e)[:200]}")
            held = None
        if self.doubt and not held:
            self.unread_rows()
        if held is None:
            text, flat = ("帳戶讀不到。富邦回報買到 1 口，這 1 口應該還在，到富邦 app 平掉。" if self.bought
                          else "帳戶讀不到，不能確定微台是不是 0 口。"), False
        elif held and self.unsold:
            text, flat = (f"帳上還有 {self.lots(held)}。平倉單的結果還不確定，可能晚點才成交。"
                          "先在富邦 app 看委託，確定沒有還在等的，再自己平掉。"), False
        elif held:
            text, flat = f"還沒平掉：帳上有 {self.lots(held)}。這支不會再送單，到富邦 app 平掉。", False
        elif self.doubt and self.bought:
            text, flat = "富邦回報買到 1 口，帳上認不出來。這 1 口應該還在，到富邦 app 平掉。", False
        elif self.doubt:
            text, flat = f"不能確定：{self.doubt}。現在讀到 0 口，可是成交可能晚到。", False
        else:
            text, flat = "沉澱後讀了兩次，微台都是 0 口。", True
        self.say(text, keep=True)
        self.say(APP)
        return flat

    # ── the whole run ──
    def main(self, login):
        self.login = login
        w.TRADES, w._order = True, self.build   # this process only
        for sig in SIGNALS:
            signal.signal(sig, self.on_signal)
        flat = False
        try:
            try:
                self.go()
            except Halt as e:
                self.say(str(e), keep=True)
            except KeyboardInterrupt:
                self.stopped = True
                self.say("你中途停了，不會再送單。", keep=True)
            except Exception as e:  # noqa: BLE001
                self.say(f"停在這裡，不會再送單：{failed_text(e)}", keep=True)
        except KeyboardInterrupt:   # pressed while one of the lines above was being printed
            pass
        finally:
            self.busy = True   # on_signal no longer raises
            for sig in SIGNALS:
                signal.signal(sig, signal.SIG_IGN)   # the last read and the logout run to the end
            self.stopped = True
            flat = self.end()
            self.say("已登出。" if log_out(self.s) else "富邦沒有確認登出，程式結束連線就會斷。")
        return 0 if flat else 2


def row_text(value):
    """A position row's code, month, side or lots as it is: redact() would blank "1" and "202701" for a password of "1" or
    "2027". Masked only when it is too long for one of those, or shaped like an account or an id."""
    text = w._name(value)
    plain = re.fullmatch(r"[A-Za-z0-9/._-]{0,12}", text) and not re.fullmatch(r"\d{7}", text) and w._mask_id(text) == text
    return text if plain else "<遮掉>"


def failed_text(e):
    """Masked; the account is not known before a login, so any 7 digits are."""
    text = re.sub(r"(?<!\d)\d{7}(?!\d)", "<7碼>", " ".join(w.redact(e).split()))[:400]
    if isinstance(e, w.LoginError) and e.reason == "NOT_SIGNED":
        return "富邦說 API 聲明書還沒生效。到富邦e點通「交易功能 › 期權 › 線上簽署 › API下單」看狀態，「生效」再跑。"
    return text


def log_out(s):
    if s is None:
        return False
    try:
        r = s.call("logout", s.sdk.logout)
    except Exception:  # noqa: BLE001
        return False
    return r is not False and getattr(r, "is_success", True) is not False


def holiday(now):
    """The open the market is shut until, when `now` is in one of HOLIDAYS."""
    at = f"{datetime.fromtimestamp(now, timezone(timedelta(hours=8))):%Y-%m-%d %H:%M}"
    return next((end for start, end in HOLIDAYS if start <= at < end), None)


def time_left():
    """In session now, and still LEAVE_S from now."""
    now = tw_clock.corrected()
    return not holiday(now) and tw_clock.in_session(now) and tw_clock.in_session(now + LEAVE_S)


# ── what is typed in: never shown, never stored ──────────────────────────────

def ask():
    print("\n三樣資料輸入時畫面不會顯示，貼上或打完按 Enter。")
    pid = getpass.getpass("身分證字號：").strip().upper()
    if not re.fullmatch(r"[A-Z][A-D1289]\d{8}", pid):
        sys.exit("身分證字號格式不對，沒有登入。")
    key = getpass.getpass("Secret Key：").strip()
    if len(key) < 8:
        sys.exit("Secret Key 是空的或太短，沒有登入。")
    raw = getpass.getpass("憑證檔（從 Finder 拖進來，畫面也不會顯示）：").strip()
    path = os.path.expanduser(re.sub(r"\\(.)", r"\1", raw.strip("'\"")))
    password = getpass.getpass("憑證密碼（沒改過就直接按 Enter）：") or pid
    w.remember_secrets(pid, key, path, os.path.basename(path), password)
    # redact() masks the id first, so both spellings; a short password too
    w._SECRETS.update(v for t in (path, os.path.basename(path), password) for v in (t, w._mask_id(t)) if v)
    return pid, key, path, password


def check_cert(path, password):
    """Opened here first: how many wrong tries 富邦 takes before it locks is not published."""
    from cryptography.hazmat.primitives.serialization import pkcs12
    try:
        if not stat.S_ISREG(os.stat(path).st_mode) or os.path.getsize(path) > 1024 * 1024:
            raise OSError
        with open(path, "rb") as f:
            private, cert, _ = pkcs12.load_key_and_certificates(f.read(), password.encode("utf-8"))
    except OSError:
        sys.exit("憑證檔讀不到，沒有登入。")
    except Exception:  # noqa: BLE001
        sys.exit("憑證密碼打不開這個檔，或這不是憑證檔。沒有登入。")
    if private is None or cert is None or cert.not_valid_after_utc.timestamp() <= time.time():
        sys.exit("這個檔裡沒有可用的憑證，或憑證已到期。沒有登入。")


RUN = None   # the run, once there is one


def main():
    global RUN
    if os.path.exists(os.path.join(ROOT, ".git")):
        sys.exit("這支要從暫存資料夾跑，用啟動腳本開。")
    if not sys.stdin.isatty():
        sys.exit("要在終端機視窗直接跑。")
    shut = holiday(tw_clock.corrected())
    if shut:
        sys.exit(f"期貨市場休市，{shut[5:]} 開盤後再跑。沒有登入。")
    if not time_left():
        sys.exit("現在不是交易時間，或離收盤不到 15 分鐘。沒有登入。")
    print("這支會在你的富邦期貨正式帳戶送真的單：買 1 口微台，再平掉。最多兩張，每張都等你按 Enter。\n"
          "國定假日不要跑。先關掉其他用富邦 API 下單的程式，也不要開 VPN。跑的時候不要自己下微台。")
    who = ask()
    check_cert(who[2], who[3])
    run = RUN = Run(sys.argv[1] if len(sys.argv) > 1 else None)
    if not run.enter("\n直接按 Enter 登入富邦。打任何字再按 Enter，結束。"):
        sys.exit("沒有登入。")
    os.chdir(ROOT)   # the SDK writes in the cwd
    with w.quiet_sdk() as masked:
        run.screen = dict(masked._saved).get(1)
        return run.main(lambda api: api.apikey_login(*who))


if __name__ == "__main__":
    try:
        rc = main()
    except SystemExit as e:
        print(e.code)
        rc = 1
    except (KeyboardInterrupt, EOFError):
        sent = RUN is not None and RUN.out > 0
        print("\n停掉了。單已經送過，到富邦 app 看部位和委託。" if sent else "\n停掉了，沒有送單。")
        rc = 2 if sent else 1
    sys.stdout.flush()
    os._exit(rc)   # the SDK's own threads may still be running
