"""A Hyperliquid that keeps a book, positions, orders and fills, for tests that drive the whole order path
(lib.portfolio.reconcile → lib.execute → lib.venue_wiring → lib.order_hyperliquid). No network, no key: install() replaces
the lib's POST, the info POST, the userRole POST and the signature. Reply shapes are testnet's (T-pre 2026-12-19; tests/live_hyperliquid_testnet.py
2026-12-23)."""
import json
import time
import urllib.error

MAIN = "0x00000000000000000000000000000000000000aa"
AGENT = "0x1111111111111111111111111111111111111111"
AGENT2 = "0x2222222222222222222222222222222222222222"
ENV = {"HYPERLIQUID_API_KEY": MAIN, "HYPERLIQUID_SECRET_KEY": "vault:" + AGENT}
LIMITED = "Too many cumulative requests sent (10050 > 10048) for cumulative volume traded $12.47."   # ccxt's prefix; unmeasured


def http(code):
    return urllib.error.HTTPError("https://fake/exchange", code, "x", {}, None)


class Venue:
    coins = ("BTC", "ETH", "SOL")
    decimals = {"BTC": 5, "ETH": 4, "SOL": 2}

    def __init__(self):
        self.bid = {"BTC": 49990.0, "ETH": 2499.0, "SOL": 149.9}
        self.ask = {"BTC": 50010.0, "ETH": 2501.0, "SOL": 150.1}
        self.depth = {}            # coin → size an order that crosses can take (None = all)
        self.pos = {}              # coin → signed size
        self.orders, self.by_cloid, self.fill_rows, self.seen = {}, {}, [], set()
        self.oid, self.tid, self.skew_ms = 100, 1, 0
        self.exchange, self.info_calls, self.signed = [], [], []
        self.signer, self.main, self.builder = AGENT, MAIN, None
        self.mode = "disabled"     # userAbstraction: the account's mode, "unifiedAccount" after the user changes it
        self.script = []           # per order action: None | "drop" (never arrived) | "lose" (landed, no answer) | "expire_lost"
        self.noops = []            # per noop: None | "drop"
        self.limited = None        # callable(action) → True: refused by the address limit
        self.http = {}             # "exchange" / an info type → [exceptions, one per call, None = normal]
        self.fill_lag = 0          # userFillsByTime reads that still miss the newest fills
        self.split = 1             # fill rows one trade is written as
        self.lost = set()          # what orderStatus answers unknownOid to: "cloid", "oid"
        self.on_order = None       # called with (oid, coin) after an order rests
        self.approved = 0          # maxBuilderFee: what the main wallet approved for Blave, in tenths of a bp
        self.builder_says = None   # a refusal of every order that carries a builder: (outer, text)
        self.refuses = None        # the same of every order
        self.waits = []            # (info type, the timeout it was asked with)
        self.mainnet = False

    # time
    def now(self):
        return int(time.time() * 1000) + self.skew_ms

    def _raise(self, name):
        q = self.http.get(name)
        if q:
            e = q.pop(0)
            if e is not None:
                raise e

    # ── /exchange
    def post(self, path, body, timeout=None):
        if path == "/info":
            self.waits.append((body["type"], timeout))
            return self.info(body)
        a = body["action"]
        self._raise("exchange")
        kind = a["type"]
        how = (self.script.pop(0) if self.script else None) if kind == "order" else \
            (self.noops.pop(0) if self.noops else None) if kind == "noop" else None
        if how == "drop":
            self.exchange.append((kind + ":dropped", body))
            raise TimeoutError("connect timed out")
        self.exchange.append((kind, body))
        key = (self.signer, body["nonce"])
        if key in self.seen:
            return {"status": "err", "response": f"Invalid nonce: duplicate nonce {body['nonce']}"}
        if self.limited and self.limited(a):
            return {"status": "err", "response": LIMITED}
        self.seen.add(key)
        if how == "expire_lost":
            raise TimeoutError("read timed out")
        if body["expiresAfter"] < self.now():
            return {"status": "err", "response": "Action already expired"}
        if kind == "noop":
            return {"status": "ok", "response": {"type": "default"}}
        if kind in ("cancel", "cancelByCloid"):
            out = []
            for c in a["cancels"]:
                o = self.orders.get(c["o"] if "o" in c else self.by_cloid.get(c["cloid"]))
                if o and o["status"] == "open":
                    o["status"] = "canceled"
                    out.append("success")
                else:
                    out.append({"error": "Order was never placed, already canceled, or filled. asset=1"})
            return {"status": "ok", "response": {"type": "cancel", "data": {"statuses": out}}}
        b = a.get("builder")
        if self.refuses or b and (self.builder_says or b["f"] > self.approved):
            outer, text = self.refuses or self.builder_says or (False, "Builder fee has not been approved.")
            reply = {"status": "err", "response": text} if outer else \
                {"status": "ok", "response": {"type": "order", "data": {"statuses": [{"error": text} for _ in a["orders"]]}}}
            if how == "lose":
                raise TimeoutError("read timed out")
            return reply
        self.builder = b
        st = [self.place(w) for w in a["orders"]]
        if how == "lose":
            raise TimeoutError("read timed out")
        return {"status": "ok", "response": {"type": "order", "data": {"statuses": st}}}

    def place(self, w):
        coin, buy, px, sz = self.coins[w["a"]], w["b"], float(w["p"]), float(w["s"])
        self.oid += 1
        oid, held = self.oid, self.pos.get(coin, 0.0)
        row = {"coin": coin, "oid": oid, "cloid": w.get("c"), "origSz": w["s"], "sz": w["s"], "limitPx": w["p"],
               "reduceOnly": w["r"], "timestamp": self.now(), "side": "B" if buy else "A", "orderType": "Limit", "isTrigger": False}
        o = self.orders[oid] = {"order": row, "status": "open"}
        if w.get("c"):
            self.by_cloid[w["c"]] = oid

        def refuse(status, text):
            o["status"] = status
            return {"error": f"{text} asset={w['a']}"}
        closing = held * (1 if buy else -1) < 0
        if w["r"] and not closing:
            return refuse("reduceOnlyRejected", "Reduce only order would increase position.")
        if sz * px < 10 and not (w["r"] and abs(sz - abs(held)) < 1e-12):
            return refuse("minTradeNtlRejected", "Order must have minimum value of $10.")
        crosses = px >= self.ask[coin] if buy else px <= self.bid[coin]
        tif = w["t"]["limit"]["tif"]
        if tif == "Alo" and crosses:
            return refuse("badAloPxRejected", f"Post only order would have immediately matched, bbo was {self.bid[coin]}@{self.ask[coin]}.")
        room = self.depth.get(coin)
        take = 0.0 if not crosses else sz if room is None else min(sz, room)
        if w["r"]:
            take = min(take, abs(held))
        if take:
            self.fill(oid, take, self.ask[coin] if buy else self.bid[coin])
        if o["status"] == "filled" or (take and tif == "Ioc"):
            o["status"] = "filled"   # a part fill too, the rest left in sz (testnet)
            got = [f for f in self.fill_rows if f["oid"] == oid]
            return {"filled": {"totalSz": f"{sum(float(f['sz']) for f in got):.10g}", "avgPx": got[0]["px"], "oid": oid, "cloid": w.get("c")}}
        if tif == "Ioc":
            return refuse("iocCancelRejected", "Order could not immediately match against any resting orders.")
        if self.on_order:
            self.on_order(oid, coin)
        return {"resting": {"oid": oid, "cloid": w.get("c")}}

    def fill(self, oid, sz=None, px=None):
        """`sz` of a resting order trades (all that is left when None)."""
        o = self.orders[oid]
        r = o["order"]
        left = float(r["sz"])
        sz = left if sz is None else min(sz, left)
        r["sz"] = f"{left - sz:.10g}"
        if left - sz <= 1e-12:
            o["status"] = "filled"
        for _ in range(self.split):
            self.tid += 1
            part = sz / self.split
            usd = part * float(px or r["limitPx"])
            bfee = usd * self.builder["f"] / 100_000 if self.builder else 0.0
            self.fill_rows.append({"coin": r["coin"], "px": str(px or r["limitPx"]), "sz": f"{part:.10g}", "oid": oid, "cloid": r["cloid"],
                                   "tid": self.tid, "time": self.now(), "fee": f"{usd * 0.00045 + bfee:.8f}", "side": r["side"],
                                   **({"builderFee": f"{bfee:.8f}"} if bfee else {})})   # in `fee` already; no field when 0
        self.pos[r["coin"]] = float(f"{self.pos.get(r['coin'], 0.0) + sz * (1 if r['side'] == 'B' else -1):.10g}")

    # ── /info
    def info(self, q):
        t = q["type"]
        self.info_calls.append(q)
        self._raise(t)
        if t == "meta":
            return {"universe": [{"name": c, "szDecimals": self.decimals[c]} for c in self.coins]}
        if t == "l2Book":
            c = q["coin"]
            return {"coin": c, "time": self.now() - 800, "levels": [[{"px": str(self.bid[c]), "sz": "1", "n": 1}], [{"px": str(self.ask[c]), "sz": "1", "n": 1}]]}
        mid = {c: (self.bid[c] + self.ask[c]) / 2 for c in self.coins}
        if t == "metaAndAssetCtxs":
            return [{}, [{"markPx": str(mid[c])} for c in self.coins]]
        if t == "userAbstraction":
            return self.mode
        if t == "spotClearinghouseState":
            return {"balances": [{"coin": "USDC", "token": 0, "total": "300", "hold": "0"}],
                    **({} if self.mode in ("disabled", "default") else {"tokenToAvailableAfterMaintenance": [[0, "300"]]})}
        if t == "clearinghouseState":
            return {"marginSummary": {"accountValue": "300"}, "assetPositions": [
                {"position": {"coin": c, "szi": f"{s:.10g}", "entryPx": str(mid[c]), "positionValue": str(abs(s) * mid[c]),
                              "leverage": {"value": 5}}} for c, s in self.pos.items() if s] if q["user"] == self.main else []}
        if t == "maxBuilderFee":
            return self.approved
        if t == "orderStatus":
            by = "cloid" if isinstance(q["oid"], str) else "oid"
            o = None if by in self.lost else self.orders.get(self.by_cloid.get(q["oid"]) if by == "cloid" else q["oid"])
            return {"status": "order", "order": {"order": dict(o["order"]), "status": o["status"], "statusTimestamp": self.now()}} if o \
                else {"status": "unknownOid"}
        if t == "userFillsByTime":
            rows = [f for f in self.fill_rows if q["startTime"] <= f["time"] <= q.get("endTime", 1 << 62)]
            if self.fill_lag > 0:
                self.fill_lag -= 1
                return rows[:-1]
            return rows
        if t == "frontendOpenOrders":
            return [o["order"] for o in self.orders.values() if o["status"] == "open"]
        raise AssertionError(f"unmocked info {t}")

    def sent(self, kind="order"):
        return [b for k, b in self.exchange if k == kind]

    def open(self):
        return [i for i, o in self.orders.items() if o["status"] == "open"]


def install(venue, order, acct, hl_sign):
    order._post = venue.post
    order._meta_cache.clear()
    order._anchor = None
    acct._info = venue.info
    acct.VERIFIED_MODES = frozenset({"standard"})

    def sign(env, action, nonce, expires_after, is_mainnet):
        assert is_mainnet is venue.mainnet, "signed for the other network"
        venue.signed.append(json.loads(json.dumps(action)))
        return {"r": "0x1", "s": "0x2", "v": 27}
    hl_sign.sign_action = sign
    # the wallet asked about again (hl_sign.wallet_gone): still this account's; never the network
    hl_sign._post_info = lambda url, payload, timeout: {"role": "agent", "data": {"user": venue.main}}
