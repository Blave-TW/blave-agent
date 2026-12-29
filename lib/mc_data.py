"""1-minute bars out of the user's own MultiCharts database, read from its files. Desktop app only.

  python3 -m lib.mc_data list [--db DIR]                     products with 1-minute bars
  python3 -m lib.mc_data import <symbol>… [--db DIR]         read them into mcdata/, with a data check
                                                             (a name used twice: import '#<id>' from `list`)

Read-only: the files are opened for reading, no database engine, no connection, no copy; MultiCharts may stay open.
Only TSSTORAGE.GDB › BLOB_DATA (key 221, 1-minute bars) and FBPORTFOLIO.GDB › PORTFOLIO (id, name) are read.
A block that is not understood to the last byte is refused and named, never guessed and never filled.
Strategies read the result with lib.data.fetch_mc_bars and nothing else.

One JSON on stdout. Exit 0 = everything asked for was read (refused blocks are listed), 2 = something was not.
"""
import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "mcdata"
DEFAULT_DB = r"C:\ProgramData\TS Support\MultiCharts64\Databases"
SECONDS = 420                 # per product; the largest seen (938,482 bars) took 28
SOURCE = "MULTICHARTS"
COLUMNS = ["Open", "High", "Low", "Close", "Volume"]

NO_DB = "no MultiCharts database at "
LOCAL_ONLY = "MultiCharts data is read on the user's own computer, in the Blave desktop app only."
OLD_APP = "這個版本的 Blave 還不能讀 MultiCharts 的歷史資料，更新 Blave 之後再試。"
NO_CODEC = "讀 MultiCharts 歷史資料的元件還沒裝好，重新開啟 Blave 會再裝一次。"

T_HEADER, T_TIP, T_POINTER, T_DATA, T_BLOB = 1, 3, 4, 5, 8
FIELD_ID_AT = 306             # RDB$FIELD_ID inside RDB$RELATION_FIELDS; a wrong place is caught in layout()
DELETED, CHAIN, FRAGMENT, INCOMPLETE, BLOB, DELTA, DAMAGED, GC = 1, 2, 4, 8, 16, 32, 128, 256
MAX_RECORD = 1 << 20          # memory caps: a real row is under 1 KB, a real block under 4 MB
MAX_BLOB = 8 << 20
MAX_BLOCKS = 5000


class McDataError(RuntimeError):
    """Nothing can be read here; the message says why."""


class Torn(Exception):
    """A page is not what the directory said: the file is being written, or the layout is not known. Read again; if
    it stays, the block is refused."""


BAD = (Torn, ValueError, struct.error, IndexError, KeyError, OverflowError, MemoryError)


# ── Firebird 2.5 (ODS 11) pages ─────────────────────────────────────────────────

def _unrle(b):
    out, i = bytearray(), 0
    while i < len(b):
        n = b[i] - 256 if b[i] > 127 else b[i]
        i += 1
        if n > 0:
            out += b[i:i + n]
            i += n
        elif n < 0:
            if i >= len(b):
                raise Torn("rle")
            out += b[i:i + 1] * -n
            i += 1
        if len(out) > MAX_RECORD:
            raise Torn("record too long")
    return bytes(out)


def _undelta(new, d):
    """The version before `new`, from the difference stored with it."""
    out, i, p = bytearray(), 0, 0
    while i < len(d):
        n = d[i] - 256 if d[i] > 127 else d[i]
        i += 1
        if n > 0:
            out += d[i:i + n]
            i += n
            p += n
        else:
            out += new[p:p - n]
            p -= n
    return bytes(out + new[p:])


class Gdb:
    def __init__(self, path):
        self.f = open(path, "rb", buffering=0)   # unbuffered: a second read must see what is on disk now
        try:
            h = self.f.read(64)
            if len(h) < 64 or h[0] != T_HEADER:
                raise ValueError("not a Firebird file")
            self.ps, ods, self.pages_root = struct.unpack_from("<HHi", h, 16)
            if ods != 0x800b or self.ps not in (1024, 2048, 4096, 8192, 16384):   # any minor version of 11
                raise ValueError("Firebird file version %x, page size %d" % (ods, self.ps))
            if struct.unpack_from("<H", h, 42)[0] & 0xc00:
                raise ValueError("the database is locked for a backup, its main file is not current")
            self.max_rec = (self.ps - 28) // 17
            self.dp_per_pp = (self.ps - 32) * 8 // 34
            self.tx_per_tip = (self.ps - 20) * 4
            self.refresh()
        except BaseException:
            self.f.close()
            raise

    def close(self):
        self.f.close()

    def refresh(self):
        self._tip, self.unsure = None, set()
        self.oldest, _, self.next_tx = struct.unpack_from("<iii", self.page(0, T_HEADER), 28)
        pages = [struct.unpack_from("<ihxxih", r, 4) for _, r, _ in self._rows(0, [self.pages_root])]
        self.pointers, tips = {}, {}
        for page, rel, seq, typ in pages:
            if typ == T_POINTER:
                self.pointers.setdefault(rel, {})[seq] = page
            elif typ == T_TIP:
                tips[seq] = page
        self._tips = [tips[s] for s in sorted(tips)]
        self._tip = [self.page(n, T_TIP) for n in self._tips]
        self.rel = {}
        for _, r, _ in self._rows(6):            # RDB$RELATIONS
            self.rel[r[42:73].decode("latin-1").rstrip(" \0")] = struct.unpack_from("<h", r, 32)[0]

    def layout(self, table):
        """→ ({column: id}, {format: [(type, length, offset), …]}). Rows written before a table change keep their
        old format, so columns are looked up per row and never assumed."""
        ids = {}
        for _, r, _ in self._rows(5):            # RDB$RELATION_FIELDS
            if r[35:66].decode("latin-1").rstrip(" \0") == table:
                ids[r[4:35].decode("latin-1").rstrip(" \0")] = struct.unpack_from("<h", r, FIELD_ID_AT)[0]
        fmts = {}
        for _, r, _ in self._rows(8):            # RDB$FORMATS
            rel, no = struct.unpack_from("<hh", r, 4)
            if rel == self.rel[table]:
                d = self._blob(8, r[8:16])
                fmts[no] = [struct.unpack_from("<BxHxxxxI", d, i) for i in range(0, len(d) - 11, 12)]
        # A dropped column leaves a gap in the ids: only repeats and out-of-range ones mean a wrong place
        i, w = list(ids.values()), max(map(len, fmts.values()), default=0)
        if not i or len(set(i)) != len(i) or not all(0 <= x < w for x in i):
            raise Torn("layout of " + table)
        return ids, fmts

    def page(self, n, typ):
        self.f.seek(n * self.ps)
        b = self.f.read(self.ps)
        if len(b) != self.ps or b[0] != typ:
            raise Torn("page type")
        return b

    def settle(self):
        """After a whole table: a row skipped as uncommitted whose transaction is committed by now was missed."""
        self._tip = [self.page(n, T_TIP) for n in self._tips]
        if any(self.committed(t) or t >= len(self._tip) * self.tx_per_tip for t in self.unsure):
            raise Torn("committed during the scan")

    def committed(self, tx):
        if self._tip is None or tx < self.oldest:
            return True
        i, r = divmod(tx, self.tx_per_tip)
        return i < len(self._tip) and (self._tip[i][20 + (r >> 2)] >> ((r & 3) * 2)) & 3 == 3

    def _slot(self, page, line, rel, buf=None):
        b = buf or self.page(page, T_DATA)
        r, cnt = struct.unpack_from("<HH", b, 20)
        if r != rel or line >= cnt:
            raise Torn("data page")
        off, ln = struct.unpack_from("<HH", b, 24 + 4 * line)
        if off and (off + ln > self.ps or ln < 13):
            raise Torn("slot")
        return b[off:off + ln] if off else None

    def _version(self, s, rel):
        """One version: (transaction, page and line of the one before, flags, packed record), fragments joined."""
        tx, bp, bl, fl = struct.unpack_from("<iiHH", s)
        if fl & (DAMAGED | GC):
            raise Torn("damaged")
        data, f2, cur = b"", fl, s
        while f2 & INCOMPLETE:
            nxt, line = struct.unpack_from("<iH", cur, 16)
            data += cur[22:]
            if len(data) > MAX_RECORD:
                raise Torn("record too long")
            cur = self._slot(nxt, line, rel)
            if cur is None:
                raise Torn("fragment")
            f2 = struct.unpack_from("<H", cur, 10)[0]
            if not f2 & FRAGMENT:
                raise Torn("fragment")
        return tx, bp, bl, fl, data + cur[13:]

    def _visible(self, s, rel):
        tx, bp, bl, fl, raw = self._version(s, rel)
        rec, fmt = b"" if fl & DELETED else _unrle(raw), s[12]
        for _ in range(10000):
            if self.committed(tx):
                return None if fl & DELETED else (fmt, rec, tx)
            if not bp:
                self.unsure.add(tx)
                return None
            s = self._slot(bp, bl, rel)
            if s is None:
                raise Torn("previous version")
            was_delta = fl & DELTA
            tx, bp, bl, fl, raw = self._version(s, rel)
            fmt = s[12]
            if not fl & DELETED:
                rec = _undelta(rec, _unrle(raw)) if was_delta else _unrle(raw)
        raise Torn("version chain")

    def _data_pages(self, rel, roots=None):
        if roots is None:
            m = self.pointers[rel]
            roots = [m[k] for k in sorted(m)]
        for p in roots:
            b = self.page(p, T_POINTER)
            cnt, r = struct.unpack_from("<HH", b, 24)
            if r != rel or cnt > self.dp_per_pp:
                raise Torn("pointer page")
            yield from (x for x in struct.unpack_from("<%di" % cnt, b, 32) if x)

    def _rows(self, rel, roots=None):
        if roots:                                # the directory's own pointer pages: follow the chain
            p, roots = roots[0], []
            while p:
                if p in roots or len(roots) > 10000:
                    raise Torn("pointer loop")
                roots.append(p)
                p = struct.unpack_from("<i", self.page(p, T_POINTER), 20)[0]
        for p in self._data_pages(rel, roots):
            b = self.page(p, T_DATA)
            for line in range(struct.unpack_from("<H", b, 22)[0]):
                s = self._slot(p, line, rel, b)
                if s is None or struct.unpack_from("<H", s, 10)[0] & (CHAIN | FRAGMENT | BLOB):
                    continue
                rec = self._visible(s, rel)
                h = struct.unpack_from("<iiHH", s)
                # an old version or a fragment was followed: its place may have been given to another row meanwhile
                if (h[1] or h[3] & INCOMPLETE) and self._slot(p, line, rel) != s:
                    raise Torn("row changed")
                if rec is not None:
                    yield rec

    def rows(self, table, want):
        """Committed rows: the raw bytes of each column in `want` (None = null), then the transaction."""
        ids, fmts = self.layout(table)
        for fmt, r, tx in self._rows(self.rel[table]):
            if fmt not in fmts:
                raise Torn("row format")
            out = []
            for name in want:
                i = ids[name]
                if i >= len(fmts[fmt]) or r[i >> 3] >> (i & 7) & 1:
                    out.append(None)
                    continue
                typ, ln, at = fmts[fmt][i]
                if at + ln > len(r):
                    raise Torn("record length")
                out.append(r[at + 2:at + 2 + struct.unpack_from("<H", r, at)[0]] if typ == 3 else r[at:at + ln])
            yield out + [tx]
        self.settle()

    def blob(self, table, quad):
        return self._blob(self.rel[table], quad)

    def _blob(self, rel, quad):
        r, up, num = struct.unpack("<HxBI", quad)
        if r != rel:
            raise Torn("blob table")
        dp, line = divmod(num + (up << 32), self.max_rec)
        pp, slot = divmod(dp, self.dp_per_pp)
        b = self.page(self.pointers[rel][pp], T_POINTER)
        s = self._slot(struct.unpack_from("<i", b, 32 + 4 * slot)[0], line, rel)
        if s is None or not struct.unpack_from("<H", s, 10)[0] & BLOB:
            raise Torn("blob header")
        lead, _, _, fl = struct.unpack_from("<iiHH", s)
        level, length = s[12], struct.unpack_from("<i", s, 20)[0]
        if not 0 <= length <= MAX_BLOB:
            raise Torn("blob length")
        if level == 0:
            raw = s[28:]
        else:
            ids = struct.unpack_from("<%di" % ((len(s) - 28) // 4), s, 28)
            if level == 2:
                ids = [x for c in self._blob_pages(ids, lead, True) for x in struct.unpack("<%di" % (len(c) // 4), c)]
            raw = b"".join(self._blob_pages(ids, lead, False))
        if fl & 32:                              # a stream
            out = raw
        else:                                    # segments, each after its own 2-byte length
            out, i = bytearray(), 0
            while i + 2 <= len(raw) and len(out) < length:
                n = struct.unpack_from("<H", raw, i)[0]
                out += raw[i + 2:i + 2 + n]
                i += 2 + n
            out = bytes(out)
        if len(out) != length:
            raise Torn("blob length")
        return out

    def _blob_pages(self, ids, lead, pointers):
        got = 0
        for seq, n in enumerate(ids):
            if not n:
                continue
            b = self.page(n, T_BLOB)
            ld, sq, ln = struct.unpack_from("<iiH", b, 16)
            # pages of pointers are all numbered 0; the data pages they lead to are numbered through
            if ld != lead or sq != (0 if pointers else seq) or bool(b[1] & 1) != pointers or ln > self.ps - 28:
                raise Torn("blob page")
            got += ln
            if got > MAX_BLOB + (MAX_BLOB >> 3):   # segment lengths come on top of the content
                raise Torn("blob length")
            yield b[28:28 + ln]


# ── one block of 1-minute bars ──────────────────────────────────────────────────

HEADER = struct.Struct("<QIQIIIIi")   # 0, size, first time, 7, rows, bytes per row, 40, checksum
ROW_SAID, ROW = 88, 84                # the header says 88 bytes a row, 84 are stored
ORDER, MEM = 6, 4 << 20               # other memory sizes open small blocks and break in the middle of large ones
MAX_ROWS = 43201                      # 30 days of minutes
TICKS_MASK = (1 << 62) - 1
EPOCH = 621355968000000000            # 1970-01-01 in .NET ticks (100 ns)
DAY = 864000000000


def decode(blob, start):
    """→ DataFrame on naive UTC bar END times. ValueError for anything not understood."""
    import pyppmd
    if len(blob) < HEADER.size:
        raise ValueError("too short")
    zero, size, first, kind, n, rec, hdr, check = HEADER.unpack_from(blob)
    if zero or kind != 7 or hdr != HEADER.size or rec != ROW_SAID or size != n * rec or not 0 < n <= MAX_ROWS:
        raise ValueError("unknown header")
    if sum(b - 256 if b > 127 else b for b in blob[:36]) != check:
        raise ValueError("header checksum")
    packed = blob[HEADER.size:]
    out = pyppmd.Ppmd7Decoder(ORDER, MEM).decode(packed, ROW * n)
    if len(out) != ROW * n:
        raise ValueError("short content")
    e = pyppmd.Ppmd7Encoder(ORDER, MEM)   # packing it again must give the same bytes: the only check of the content
    if e.encode(out) + e.flush(endmark=False) != packed:
        raise ValueError("content check")
    col = lambda i, t: np.frombuffer(out, t, n, i * 8 * n)
    t = col(0, "<i8").copy()              # the first is a time, the rest are differences
    if (int(t[0]) ^ first) & TICKS_MASK:
        raise ValueError("first time")
    t[0] = int(t[0]) & TICKS_MASK
    if len(t) > 1 and not (t[1:].min() > 0 and t[1:].max() < 40 * DAY):
        raise ValueError("time order")
    t = np.cumsum(t) - EPOCH
    lo = (start - date(1970, 1, 1)).days * DAY
    if not (lo - DAY <= t[0] and t[-1] <= lo + 32 * DAY):
        raise ValueError("outside the block's days")
    o, h, l, c = (col(i, "<f8") for i in (1, 2, 3, 4))
    if not (np.isfinite(o).all() and np.isfinite(h).all() and np.isfinite(l).all() and np.isfinite(c).all()):
        raise ValueError("price")
    if (l > np.minimum(o, c)).any() or (h < np.maximum(o, c)).any():
        raise ValueError("high / low")
    return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": col(7, "<i8")},
                        index=pd.DatetimeIndex((t * 100).astype("datetime64[ns]"), name="time"))


# ── the database ────────────────────────────────────────────────────────────────

def _int(b):
    return int.from_bytes(b, "little", signed=True)


def _file(folder, name):
    try:
        for n in os.listdir(folder):
            if n.lower() == name.lower():
                return os.path.join(folder, n)
    except OSError as e:
        raise McDataError(f"{NO_DB}{folder} ({type(e).__name__})")
    raise McDataError(f"{NO_DB}{folder} ({name} is not there)")


def catalog(folder):
    """→ (Gdb, {id: name}, {id: {start day: (blob place, transaction)}}), 1-minute bars only."""
    paths = _file(folder, "FBPORTFOLIO.GDB"), _file(folder, "TSSTORAGE.GDB")
    for left in range(5, -1, -1):
        g = p = None
        try:
            p, names = Gdb(paths[0]), {}
            for i, n, _ in p.rows("PORTFOLIO", ("SYMBOL", "SYMBOL_NAME")):
                names[_int(i)] = (n or b"").decode("utf-8", "replace")
            g, blocks = Gdb(paths[1]), {}
            for s, k, d, q, tx in g.rows("BLOB_DATA", ("SYMBOL_ID", "DATA_KEY", "START", "DATA")):
                if _int(k) == 221 and q:
                    blocks.setdefault(_int(s), {})[date(1858, 11, 17) + timedelta(_int(d))] = (q, tx)
            return g, names, blocks
        except BAD + (TypeError, OSError) as e:
            if g:
                g.close()
            if not left:
                raise McDataError(f"the MultiCharts database could not be read: {type(e).__name__}: {e}")
            time.sleep(0.2)
        finally:
            if p:
                p.close()


def products(folder):
    g, names, blocks = catalog(folder)
    g.close()
    return [{"id": i, "symbol": names.get(i, ""), "from": str(min(b)), "last_block": str(max(b)), "blocks": len(b)}
            for i, b in sorted(blocks.items())]


def read(folder, sid, passes=40):
    """Every block of product `sid` → (bars, [[start day, reason], …] refused).

    After a pass the directory is read again and a block counts only if its place and its transaction are still the
    same: a place freed by an update goes to another product at once, and its bars look perfectly fine."""
    g, _, blocks = catalog(folder)
    try:
        now, good, why = blocks.get(sid, {}), {}, {}
        if len(now) > MAX_BLOCKS:
            raise McDataError("too many blocks")
        for n in range(passes):
            got = {}
            for start, at in now.items():
                if good.get(start, (None,))[0] == at:
                    continue
                try:
                    got[start] = (at, decode(g.blob("BLOB_DATA", at[0]), start))
                except BAD as e:
                    why[start] = (at, str(e) or type(e).__name__)
                except ImportError:
                    raise
                except Exception as e:   # the codec's own errors
                    why[start] = (at, type(e).__name__)
            g.close()
            g, _, blocks = catalog(folder)
            after = blocks.get(sid, {})
            good.update((s, v) for s, v in got.items() if after.get(s) == v[0])
            same, now = after.keys() == now.keys(), after
            todo = [s for s in now if good.get(s, (None,))[0] != now[s]]
            if same and (not todo or n >= 4 and all(why.get(s, (None,))[0] == now[s] for s in todo)):
                break                    # all read, or what is left is not changing: it is not understood
            time.sleep(0.1)
    finally:
        g.close()
    refused = [[str(s), why.get(s, (0, "kept changing"))[1]] for s in sorted(todo)] + ([] if same else [["list", "kept changing"]])
    parts = [good[s][1] for s in sorted(now) if s not in todo]
    df = pd.concat(parts) if parts else pd.DataFrame(columns=COLUMNS, dtype=float, index=pd.DatetimeIndex([], name="time"))
    if not df.index.is_monotonic_increasing or df.index.has_duplicates:
        raise McDataError("blocks overlap in time")
    return df, refused


# ── what the bars look like ─────────────────────────────────────────────────────

def _spans(days, limit=30):
    """Dates → ['2022-01-04', '2022-01-10–2022-01-17'], joined over weekends."""
    out = []
    for d in sorted(days):
        if out and np.busday_count(out[-1][1], d) <= 1:
            out[-1][1] = d
        else:
            out.append([d, d])
    text = [str(a) if a == b else f"{a}–{b}" for a, b in out]
    return text[:limit] + ([f"… {len(text) - limit} more"] if len(text) > limit else [])


def inspect(df, other_days=()):
    """What a person would want to know before using the bars. Finds, never repairs."""
    if df.empty:
        return {}
    start = df.index + pd.Timedelta("8h") - pd.Timedelta("1min")
    minute = start.hour * 60 + start.minute
    night = (minute >= 900) | (minute < 300)
    # a night belongs to the day it opened on; other minutes to their own Taipei date
    day = np.where(minute < 300, (start - pd.Timedelta("1D")).date, start.date)
    group = [day, np.where(night, "night", "day")]
    size = df["Close"].groupby(group).size().unstack(fill_value=0)
    first, last, held = min(day), max(day), set(day)
    weekdays = [d.date() for d in pd.bdate_range(first, last)]
    out = {"weekdays_without_bars": _spans([d for d in weekdays if d not in held]),
           "missing_but_other_products_have": _spans([d for d in other_days if first < d < last and d not in held])}
    thin = {}
    for part in size.columns:
        n = size[part][size[part] > 0]
        usual = n.median()
        low = [d for d in n.index[n < usual / 2] if first < d < last]
        thin[part] = {"usual_bars": int(usual), "days_under_half": _spans(low)}
        if part == "night":
            full = n.index[n >= usual / 2]
            out["night_from"] = str(full[0]) if len(full) else None
    out["sessions"] = thin
    g = df.groupby(group)
    flat = (g["High"].max() == g["Low"].min()) & (g.size() >= 30)
    out["one_price_all_session"] = _spans({d for (d, _), v in flat.items() if v})
    step = g["Close"].diff().dropna()
    if len(step) and (step >= 0).mean() > 0.999 and g["Close"].first().median() < g["Close"].last().median() / 5:
        out["running_total"] = "the numbers add up within a session and start over in the next: use the change per bar"
        out["running_total_falls_on"] = _spans(set(np.asarray(day)[df.index.get_indexer(step.index[step < 0])]))
    return {k: v for k, v in out.items() if v not in ([], {}, None)}


# ── mcdata/ ─────────────────────────────────────────────────────────────────────

def _hash(df):
    h = hashlib.sha256(df.index.values.astype("datetime64[ns]").astype("<i8").tobytes())
    for c in COLUMNS:
        h.update(df[c].to_numpy("<f8").tobytes())
    return h.hexdigest()[:16]


def imported():
    """Every product in mcdata/, newest read first."""
    out = []
    try:
        names = sorted(os.listdir(STORE))
    except OSError:
        return out
    for n in names:
        if re.fullmatch(r"\d+\.json", n):
            try:
                with open(STORE / n, encoding="utf-8") as f:
                    out.append(json.load(f))
            except (OSError, ValueError):
                continue
    return sorted(out, key=lambda m: m.get("read_at", ""), reverse=True)


def _one(folder, sid, name):
    """The child: read one product, write mcdata/<id>.parquet + .json, return the JSON."""
    try:
        from lib.winreplace import atomic_replace
    except ImportError:
        atomic_replace = os.replace
    df, refused = read(folder, sid)
    if df.empty:
        return {"symbol": name, "id": sid, "error": "no block could be read", "refused": refused}
    STORE.mkdir(exist_ok=True)
    others = set()
    for m in imported():
        if m.get("id") != sid:
            others.update(date.fromisoformat(d) for d in m.get("days", []))
    days = sorted({d for d in (df.index + pd.Timedelta("8h") - pd.Timedelta("1min")).date if d.weekday() < 5})
    meta = {"id": sid, "symbol": name, "from": str(df.index[0]), "to": str(df.index[-1]),
            "times": "UTC, the end of each bar", "bars": len(df),
            "refused": refused, "hash": _hash(df), "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "database_changed_at": datetime.fromtimestamp(os.path.getmtime(_file(folder, "TSSTORAGE.GDB")), timezone.utc).isoformat(timespec="seconds"),
            "check": inspect(df, others), "days": [str(d) for d in days]}
    tmp = STORE / f".{sid}.{os.getpid()}.tmp"
    df.to_parquet(tmp)
    atomic_replace(tmp, STORE / f"{sid}.parquet")
    tmp.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    atomic_replace(tmp, STORE / f"{sid}.json")
    return {k: v for k, v in meta.items() if k != "days"}


def _child(args):
    """Reading runs in its own process with a time limit: whatever the file holds, the caller gets an answer."""
    try:
        r = subprocess.run([sys.executable, "-m", "lib.mc_data", "_child", *args], cwd=ROOT, capture_output=True,
                           timeout=SECONDS, **({"creationflags": 0x08000000} if os.name == "nt" else {}))
        return json.loads(r.stdout.decode("utf-8"))
    except subprocess.TimeoutExpired:
        return {"error": f"not finished after {SECONDS} seconds"}
    except ValueError:
        return {"error": f"the reader stopped (exit {r.returncode})"}


def need_codec():
    """Raises McDataError with the sentence for the user when the package that opens a block is not there."""
    try:
        import pyppmd  # noqa: F401
    except ImportError:
        try:   # the app writes every package it wants here before installing (shell/enginesetup.js)
            with open(os.path.join(sys.prefix, ".blave-pins.txt"), encoding="utf-8") as f:
                wanted = "pyppmd" in f.read()
        except OSError:
            wanted = False
        raise McDataError(NO_CODEC if wanted else OLD_APP)


def import_products(folder, wanted):
    """→ {"products": […], "not_read": [{"symbol", "error", …}]}"""
    need_codec()
    r = _child(["list", folder])
    if "error" in r:
        raise McDataError(r["error"])
    known, out = r["products"], {"products": [], "not_read": []}
    for want in dict.fromkeys(wanted):
        hits = [p for p in known if want == f"#{p['id']}"] or [p for p in known if p["symbol"] == want]
        if len(hits) != 1:
            near = [p["symbol"] for p in known if want.lower() in p["symbol"].lower()][:10] if not hits else []
            out["not_read"].append({"symbol": want, "error": "several products have this name: ask which, then use '#<id>'" if hits
                                    else "no 1-minute bars under this name", **({"candidates": hits} if hits else {}),
                                    **({"similar": near} if near else {})})
            continue
        got = _child(["one", folder, str(hits[0]["id"]), hits[0]["symbol"]])
        out["not_read" if "error" in got else "products"].append({"symbol": want, "id": hits[0]["id"], **got} if "error" in got else got)
    return out


def read_frame(symbol):
    """What lib.data.fetch_mc_bars returns. Refused on a live tick here too: a strategy that goes round it gets no old bars."""
    from lib.data import _mc_live_gate
    _mc_live_gate()
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        raise McDataError(LOCAL_ONLY)
    want = str(symbol)
    hits = [m for m in imported() if want in (m.get("symbol"), f"#{m.get('id')}")]
    if not hits:
        raise McDataError(f"{want} has not been read from MultiCharts yet: python3 -m lib.mc_data import '{want}'")
    if len(hits) > 1:
        ids = ", ".join("#%s" % m["id"] for m in hits)
        raise McDataError(f"{want}: several products have this name, use one of {ids}")
    m = hits[0]
    df = pd.read_parquet(STORE / f"{int(m['id'])}.parquet")
    if _hash(df) != m["hash"]:
        raise McDataError(f"{want}: mcdata/{m['id']} does not match its own record, import it again")
    df.attrs.update(source=SOURCE, symbol=m["symbol"], mc_id=m["id"], mc_hash=m["hash"], read_at=m["read_at"], refused=m["refused"])
    return df


def outcome(cmd, out):
    """→ ok / refused / none for the usage count, None when this call says nothing about it (a list that worked, a name
    that matched nothing or several products, a place where MultiCharts data is never read)."""
    if "error" in out:
        return None if out["error"] == LOCAL_ONLY else "none" if out["error"].startswith(NO_DB) else "refused"
    if cmd == "list":
        return None
    # not_read with an id: a product that is there and could not be read, whatever stopped it; without one: only its name
    if any(p.get("refused") for p in out["products"]) or any("id" in p for p in out["not_read"]):
        return "refused"
    return "ok" if out["products"] else None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["_child"]:
        try:
            out = {"products": products(argv[2])} if argv[1] == "list" else _one(argv[2], int(argv[3]), argv[4])
        except McDataError as e:
            out = {"error": str(e)}
        except Exception as e:
            out = {"error": f"{type(e).__name__}: {e}"}
        sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
        return 0
    p = argparse.ArgumentParser(prog="lib.mc_data", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("list", "import"):
        c = sub.add_parser(name)
        c.add_argument("--db", default=DEFAULT_DB)
        if name == "import":
            c.add_argument("symbols", nargs="+")
    a = p.parse_args(argv)
    try:
        if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
            raise McDataError(LOCAL_ONLY)
        if os.environ.get("BLAVE_STRATEGY_RUN") == "1" or os.environ.get("BLAVE_SCHEDULED_RUN") == "1":
            raise McDataError("a strategy run or a scheduled run does not read the MultiCharts database")
        out = _child(["list", a.db]) if a.cmd == "list" else import_products(a.db, a.symbols)
    except McDataError as e:
        out = {"error": str(e)}
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if os.environ.get("BLAVE_TURN_ID"):
        try:   # never at the cost of the answer above
            from lib.iterate import note_mc
            note_mc("mc_data", outcome(a.cmd, out))
        except Exception as e:
            print(f"usage count not written: {type(e).__name__}", file=sys.stderr)
    return 2 if "error" in out or out.get("not_read") else 0


if __name__ == "__main__":
    sys.exit(main())
