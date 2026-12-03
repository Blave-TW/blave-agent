"""The user's own data (資料頁 › 手動更新, 收集腳本) — the one writer of `userdata/`.

Layout: `userdata/<id>/meta.json` + `userdata/<id>/rows.jsonl`. rows.jsonl is append-only in
meaning: a changed value is a new version with its own `known_at`, never an edit, so a backtest
on a past bar sees the version known then. Strategies read it with `lib.data.fetch_userdata` and
attach it with `lib.data.align_userdata`; nothing else reads or writes these files (the desktop
app reads them to draw its pages).

When a row is known (`known_at`, always tz-aware, compared in UTC):
  - a date on or after the day the data set was created (meta.created_at; incl. yesterday's value
    typed today), or a changed value of a date that has one → the moment it is saved: the series
    existed and live kept using the older value until then;
  - a date before the data set was created (history typed in or backfilled) → the day after the
    date, 00:00 in the data's own tz (`assumed`); period data (dates more than a day
    apart), fewer than 3 dates, or a weekly series instead need the user's answer to "how long
    after the period ends is it published" (`--publish month+15`): period start + one period +
    that many days. A date is read as its period's START — reading an end date as a start only
    makes it later, never earlier;
  - a date after today is refused.
A collection script's rows (kind "script", src "script") are written only by lib.collect's run through
add_collected; the form and chat never write them (backfill from a file still can).
Writing is refused in scheduled runs and inside a strategy run (lib.runner sets
BLAVE_STRATEGY_RUN); everywhere but the desktop app's own computer it raises UserDataNotHere.

CLI (the agent: `python3 -m lib.userdata …`; the desktop app: `python -I -c` with the workspace
on sys.path) — one JSON object on stdout; exit 0 done, 2 refused:
  create --name N --freq daily|tdays|weekly|none --field key:label [--field …]
  add <id> --date YYYY-MM-DD --value key=number [--value …] [--source form|chat] [--publish [P+]N]
  add <id> --rows - [--source …] [--publish [P+]N]     rows as JSON on stdin: [{"date", "values"}]
  rename <id> --name N
  delete <id>
  show <id>
  inspect <file>                                         a file under tmp/inbound/
  plan <id> <file> <map> [--publish [P+]N]               what apply would write (+ its hash), nothing written
  apply <id> <file> <map> --source form|chat [--publish [P+]N] [--forced] [--expect HASH] [--confirm-column]
"""
import hashlib
import io
import json
import math
import os
import re
import secrets
import sys
import time
from datetime import date as _date, datetime, timedelta, timezone
from pathlib import Path

from lib.winreplace import atomic_replace, load_json, read_retry

ROOT = Path(__file__).resolve().parent.parent
TZ = "Asia/Taipei"
ID_RE = re.compile(r"^ud_[a-z0-9]{8}$")
FIELD_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
INBOUND_RE = re.compile(r"^ud_[a-z0-9]{8,16}\.(csv|txt|parquet)$")
RESERVED_FIELDS = {"date", "assumed", "forced", "known_at", "seq", "src", "turn", "values"}
FREQS = ("daily", "tdays", "weekly", "none")   # tdays = every trading day (stale after 3 days, Wei 12-03)
SOURCES = ("form", "chat")                       # + "script", written only by add_collected
KINDS = ("manual", "script")
PERIODS = ("day", "week", "month", "quarter")
MAX_FIELDS = 8
MAX_NAME = 40
MAX_LABEL = 40
MAX_BYTES = 5 * 1024 * 1024          # = shell/attach.js ATTACH_MAX_BYTES
MAX_ROWS = 500_000
MAX_COLS = 50
MAX_LINES = 1_000_000                # versions kept per data set
MAX_LAG_DAYS = 400
MAX_PARQUET_RAW = 256 * 1024 * 1024  # parquet's own uncompressed size (row-group total_byte_size)
MAX_CELL = 256                       # longest text cell kept (a date or a number never needs more)
LOCK_WAIT_S = 10
LOCAL_ONLY_MSG = "這份資料只在你的電腦上，雲端主機這版還不能用 (user data lives on the user's own computer only)"
# Master switch, decided by the desktop app alone (shell/main.js USER_DATA_ON): it sets BLAVE_USER_DATA=1 on every
# process that may write here. Unset (cloud, an older desktop) = every write refuses with NOT_OPEN; reads keep working.
ENABLED = os.environ.get("BLAVE_USER_DATA") == "1"
NOT_OPEN_MSG = "這個功能還沒開放 (user data is not available yet: do not create or write user data, tell the user it is coming in a later version)"


class UserDataNotHere(RuntimeError):
    """Not the desktop app's own computer: there is no userdata/ here."""


class UserDataError(ValueError):
    def __init__(self, code, msg):
        self.code = code
        super().__init__(msg)


def _err(code, msg):
    raise UserDataError(code, msg)


# ── guards ─────────────────────────────────────────────────────────────────────

def _local_only():
    if os.environ.get("BLAVE_AGENT_LOCAL") != "1":
        raise UserDataNotHere(LOCAL_ONLY_MSG)


def _write_guard():
    if not ENABLED:
        _err("NOT_OPEN", NOT_OPEN_MSG)
    _local_only()
    if os.environ.get("BLAVE_SCHEDULED_RUN") == "1" or os.environ.get("BLAVE_SCHEDULED_JOB"):
        _err("SCHEDULED", "refused: a scheduled run never writes user data — only the user, in the app or in chat")
    if os.environ.get("BLAVE_STRATEGY_RUN") == "1":
        _err("STRATEGY_RUN", "refused: a strategy run (backtest or live tick) never writes user data")


# ── time ───────────────────────────────────────────────────────────────────────

def _zone(name):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        if name == "Asia/Taipei":     # no tz database (Windows without tzdata): Taipei has no DST since 1979
            return timezone(timedelta(hours=8))
        raise


def _now(tz):
    return datetime.now(_zone(tz)).replace(microsecond=0)


def _midnight(d, tz):
    return datetime(d.year, d.month, d.day, tzinfo=_zone(tz))


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def _parse_known(s):
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        raise ValueError("known_at without an offset")
    return dt


def _add_period(d, period, n=1):
    if period == "day":
        return d + timedelta(days=n)
    if period == "week":
        return d + timedelta(days=7 * n)
    months = n * (1 if period == "month" else 3)
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    last = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return _date(y, m, min(d.day, last))


def parse_publish(s):
    """The user's answer to how long after a period ends it is published: 'month+15' → ('month', 15);
    a bare '14' (the app's question gives only the days) → (None, 14), the period then read from the dates."""
    m = re.fullmatch(r"(?:(day|week|month|quarter)\+)?(\d{1,3})", str(s or ""))
    if not m or int(m.group(2)) > MAX_LAG_DAYS:
        _err("BAD_PUBLISH", "--publish is [day|week|month|quarter+]<days>, e.g. month+15 or 14")
    return m.group(1), int(m.group(2))


def infer_period(meta, dates):
    """The row period from the dates' median spacing; too few dates → the series' frequency."""
    gap = _median_gap(dates)
    if gap is None:
        return "week" if meta.get("freq") == "weekly" else "day"
    return "day" if gap <= 1 else "week" if gap <= 10 else "month" if gap <= 45 else "quarter"


def _assumed_known(d, tz, publish):
    period, lag = publish or ("day", 0)
    return _midnight(_add_period(d, period) + timedelta(days=lag), tz)


def _median_gap(dates):
    ds = sorted(set(dates))
    gaps = sorted((b - a).days for a, b in zip(ds, ds[1:]))
    if not gaps:
        return None
    k = len(gaps) // 2
    return gaps[k] if len(gaps) % 2 else (gaps[k - 1] + gaps[k]) / 2


def needs_publish(meta, all_dates):
    """Whether the assumed rows of a write need the user's publication answer: fewer than 3 dates
    to tell the spacing from, dates more than a day apart (monthly, quarterly, weekly data), or a
    weekly series."""
    gap = _median_gap(all_dates)
    return meta.get("freq") == "weekly" or len(set(all_dates)) < 3 or gap is None or gap > 1


# ── storage ────────────────────────────────────────────────────────────────────

def _dir(data_id):
    if not isinstance(data_id, str) or not ID_RE.match(data_id):
        _err("BAD_ID", f"not a user data id: {str(data_id)[:20]!r} (ud_ + 8 lowercase letters or digits)")
    return ROOT / "userdata" / data_id


def _read_json(p):
    return load_json(p, encoding="utf-8")


def _read_text(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def read_meta(data_id):
    d = _dir(data_id)
    try:
        meta = _read_json(d / "meta.json")
    except FileNotFoundError:
        _err("NOT_FOUND", f"no user data {data_id}")
    if not isinstance(meta, dict) or meta.get("id") != data_id:
        _err("BROKEN", f"userdata/{data_id}/meta.json is not readable")
    return meta


def read_rows(data_id):
    """Every version, in file order (= seq order)."""
    p = _dir(data_id) / "rows.jsonl"
    try:
        lines = read_retry(_read_text, p).splitlines()   # the app reads while a write swaps the file
    except FileNotFoundError:
        return []
    rows = []
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
            _date.fromisoformat(r["date"])
            _parse_known(r["known_at"])
            if not isinstance(r["values"], dict) or not isinstance(r["seq"], int):
                raise ValueError("shape")
        except Exception as e:
            _err("BROKEN", f"userdata/{data_id}/rows.jsonl line {n} is not readable ({type(e).__name__})")
        rows.append(r)
    return rows


def latest_versions(rows):
    """date → the version with the latest known_at (then seq)."""
    out = {}
    for r in sorted(rows, key=lambda r: (_parse_known(r["known_at"]), r["seq"])):
        out[r["date"]] = r
    return out


class _lock:
    """Exclusive lock on userdata/<id>/.lock for a whole read-modify-write. Not obtained in
    LOCK_WAIT_S → refused (never written unlocked: two writers would drop one's rows)."""

    def __init__(self, d):
        self.path, self.fd = d / ".lock", None

    def __enter__(self):
        self.fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() >= deadline:
                    os.close(self.fd)
                    self.fd = None
                    _err("BUSY", "another write to this data set is in progress — try again")
                time.sleep(0.05)

    def __exit__(self, *exc):
        if self.fd is not None:
            if os.name == "nt":
                try:
                    import msvcrt
                    os.lseek(self.fd, 0, os.SEEK_SET)
                    msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            os.close(self.fd)
        return False


def _write_file(path, text):
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    atomic_replace(tmp, path)


def _write_rows(data_id, rows):
    if len(rows) > MAX_LINES:
        _err("TOO_MANY_ROWS", f"this data set would hold more than {MAX_LINES} versions")
    _write_file(_dir(data_id) / "rows.jsonl",
                "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows))


# ── create / rename / delete ───────────────────────────────────────────────────

def _clean_text(s, cap, what):
    s = str(s or "").strip()
    if not s or len(s) > cap or any(ord(c) < 32 or c == "\x7f" for c in s):
        _err("BAD_" + what.upper(), f"{what}: 1–{cap} characters, no control characters")
    return s


def _parse_fields(specs):
    fields = []
    for spec in specs or []:
        key, _, label = str(spec).partition(":")
        if not FIELD_RE.match(key) or key in RESERVED_FIELDS:
            _err("BAD_FIELD", f"field key {key[:32]!r}: lowercase letters, digits, _ (not {', '.join(sorted(RESERVED_FIELDS))})")
        fields.append({"key": key, "label": _clean_text(label or key, MAX_LABEL, "label")})
    if not fields or len(fields) > MAX_FIELDS or len({f["key"] for f in fields}) != len(fields):
        _err("BAD_FIELD", f"1–{MAX_FIELDS} fields, each key once")
    return fields


def create(name, freq, fields):
    return _create(name, freq, fields)


def _create(name, freq, fields, kind="manual"):
    """kind "script" only from lib.collect enable (the user's 啟用 in the app)."""
    _write_guard()
    if freq not in FREQS:
        _err("BAD_FREQ", f"freq is one of {', '.join(FREQS)}")
    if kind not in KINDS:
        _err("BAD_KIND", "kind is manual or script")
    meta = {"id": None, "name": _clean_text(name, MAX_NAME, "name"), "kind": kind, "freq": freq, "tz": TZ,
            "fields": _parse_fields(fields), "created_at": _iso(_now(TZ))}
    base = ROOT / "userdata"
    base.mkdir(parents=True, exist_ok=True)
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    for _ in range(20):
        data_id = "ud_" + "".join(secrets.choice(alphabet) for _ in range(8))
        try:
            (base / data_id).mkdir()
        except FileExistsError:
            continue
        meta["id"] = data_id
        _write_file(base / data_id / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1))
        return meta
    _err("ID_FAILED", "could not pick a new id")


def rename(data_id, name):
    _write_guard()
    d = _dir(data_id)
    with _lock(d):
        meta = read_meta(data_id)
        meta["name"] = _clean_text(name, MAX_NAME, "name")
        _write_file(d / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1))
    return meta


def delete(data_id):
    """Removes userdata/<id>/. Whether a live strategy still uses it is the app's check (shell/userdata.js)."""
    _write_guard()
    d = _dir(data_id)
    read_meta(data_id)
    with _lock(d):
        for p in d.iterdir():
            if p.name != ".lock":
                p.unlink()
    (d / ".lock").unlink()
    d.rmdir()
    return {"id": data_id}


# ── writing rows ───────────────────────────────────────────────────────────────

def _number(v, what):
    if isinstance(v, bool):
        _err("BAD_VALUE", f"{what}: not a number")
    try:
        x = float(v)
    except (TypeError, ValueError):
        _err("BAD_VALUE", f"{what}: not a number")
    if not math.isfinite(x):
        _err("BAD_VALUE", f"{what}: not a finite number")
    return x


def _day(s):
    try:
        return _date.fromisoformat(str(s).strip()[:10]) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(s).strip()) else _err("BAD_DATE", f"date {str(s)[:20]!r} is not YYYY-MM-DD")
    except ValueError:
        _err("BAD_DATE", f"date {str(s)[:20]!r} is not a calendar date")


def _born_day(meta, tz):
    """The day this data set was created, in its own tz (Wei 12-03, audit B1): the line between
    "filled in later" (a date on or after it: the series existed and live used the older value
    until the save) and "history typed in" (a date before it: assumed known the day after, or
    after the user's publication lag)."""
    now = _now(tz)
    try:
        born = _parse_known(meta["created_at"])
    except Exception:
        return now.date()   # a meta without created_at: every past date counts as history
    return now.date() if born > now else born.astimezone(_zone(tz)).date()   # written in the future: not readable


def _kind_for(day, born):
    return "save" if day >= born else "assume"


def _source():
    return "chat" if os.environ.get("BLAVE_TURN_ID") else "form"


def _chat_sid():
    """The desktop conversation this turn runs in (BLAVE_CHAT_SID, set by the app per turn): the app
    puts the result card only in that conversation, never in a parallel one."""
    v = os.environ.get("BLAVE_CHAT_SID") or ""
    return v if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", v) else None


def add_rows(data_id, entries, source=None, publish=None):
    """entries: [{"date": "YYYY-MM-DD", "values": {key: number}}] from the form, a paste or chat.
    Returns the rows written."""
    _write_guard()
    source = source or _source()
    if source not in SOURCES:
        _err("BAD_SOURCE", f"source is one of {', '.join(SOURCES)}")
    pub = parse_publish(publish) if publish else None
    if not isinstance(entries, list) or not entries or len(entries) > MAX_ROWS:
        _err("BAD_ROWS", "no rows to write")
    d = _dir(data_id)
    with _lock(d):
        meta = read_meta(data_id)
        if meta.get("kind") == "script":
            _err("SCRIPT_DATA", "這筆是腳本抓的，不能手動填 (a collection script fills this data set — do not write it by hand)")
        keys = [f["key"] for f in meta["fields"]]
        tz = meta.get("tz") or TZ
        now = _now(tz)
        today = now.date()
        clean = {}
        for e in entries:
            if not isinstance(e, dict) or not isinstance(e.get("values"), dict) or not e["values"]:
                _err("BAD_ROWS", "each row is {date, values}")
            day = _day(e.get("date"))
            if day > today:
                _err("FUTURE_DATE", f"{day} is after today ({today}, {tz}) — not written")
            vals = {}
            for k, v in e["values"].items():
                if k not in keys:
                    _err("BAD_FIELD", f"{str(k)[:32]!r} is not a field of this data set ({', '.join(keys)})")
                vals[k] = _number(v, k)
            if day.isoformat() in clean:
                _err("DUP_DATE", f"{day} appears twice")
            clean[day.isoformat()] = vals
        rows = read_rows(data_id)
        have = latest_versions(rows)
        born = _born_day(meta, tz)
        plan = []
        for ds, vals in sorted(clean.items()):
            prev = have.get(ds)
            kind = "revise" if prev is not None else _kind_for(_date.fromisoformat(ds), born)
            plan.append((ds, vals, prev, kind))
        if any(k == "assume" for *_, k in plan) and pub is None and \
                needs_publish(meta, [_date.fromisoformat(x) for x in list(have) + list(clean)]):
            _err("NEED_PUBLISH", "these dates need the user's answer to how long after the period ends the numbers "
                                 "are published (--publish <day|week|month|quarter>+<days>); ask, do not pick one")
        if pub is not None and pub[0] is None:
            pub = (infer_period(meta, [_date.fromisoformat(x) for x in list(have) + list(clean)]), pub[1])
        turn = os.environ.get("BLAVE_TURN_ID") if source == "chat" else None
        sid = _chat_sid() if source == "chat" else None
        seq = max((r["seq"] for r in rows), default=0)
        new = []
        for ds, vals, prev, kind in plan:
            if kind == "revise":
                vals = {**prev["values"], **vals}
                if vals == prev["values"]:
                    continue
            assumed = kind == "assume"
            # never later than now: a month-start value backfilled in its own month would otherwise be known next month
            known = min(_assumed_known(_date.fromisoformat(ds), tz, pub), now) if assumed else now
            seq += 1
            new.append({"date": ds, "values": vals, "known_at": _iso(known), "seq": seq, "src": source,
                        "assumed": assumed, "forced": False, "turn": turn, "sid": sid})
        if new:
            _write_rows(data_id, rows + new)
    return new


def add_collected(data_id, entries, history=None):
    """A collection script's run (lib.collect, its own parent process) writes what parse() returned.
    Same version rules as add_rows, compared on 10 significant digits: an unchanged date is skipped, a
    changed value is a new version known now, a new date on or after the data set's creation is known
    now, one before it is assumed known the day after (or after the user's publication answer in
    job.history, spec §9.2). The script gives no time of its own (audit M4).
    Guards: the switch, this computer, never in a strategy run or an agent turn, BLAVE_COLLECT_JOB = this
    id (set by whoever started the run), kind script. Not BLAVE_SCHEDULED_RUN: collecting IS scheduled."""
    if not ENABLED:
        _err("NOT_OPEN", NOT_OPEN_MSG)
    _local_only()
    if os.environ.get("BLAVE_STRATEGY_RUN") == "1":
        _err("STRATEGY_RUN", "refused: a strategy run never writes user data")
    if os.environ.get("BLAVE_TURN_ID") or os.environ.get("BLAVE_SCHEDULED_JOB"):
        _err("AGENT_TURN", "refused: only a collection run writes a script's rows (python3 -m lib.collect run)")
    if os.environ.get("BLAVE_COLLECT_JOB") != data_id:
        _err("NOT_THIS_JOB", "refused: this process is not the collection run of this data set")
    hist = history if isinstance(history, dict) else {}
    pub = parse_publish(hist["publish"]) if hist.get("publish") else None
    if not isinstance(entries, list) or len(entries) > MAX_ROWS:
        _err("BAD_ROWS", "rows are a list")
    d = _dir(data_id)
    with _lock(d):
        meta = read_meta(data_id)
        if meta.get("kind") != "script":
            _err("NOT_SCRIPT", f"{data_id} is not a collection-script data set")
        keys = [f["key"] for f in meta["fields"]]
        tz = meta.get("tz") or TZ
        now = _now(tz)
        today = now.date()
        clean = {}
        for e in entries:
            if not isinstance(e, dict) or not isinstance(e.get("values"), dict) or not e["values"]:
                _err("BAD_ROWS", "each row is {date, values}")
            day = _day(e.get("date"))
            if day > today:
                continue
            if day.isoformat() in clean:
                _err("DUP_DATE", f"{day} appears twice")
            vals = {}
            for k, v in e["values"].items():
                if k not in keys:
                    _err("BAD_FIELD", f"{str(k)[:32]!r} is not a field of this data set")
                vals[k] = _number(v, k)
            clean[day.isoformat()] = vals
        rows = read_rows(data_id)
        have = latest_versions(rows)
        born = _born_day(meta, tz)
        plan = []
        for ds, vals in sorted(clean.items()):
            prev = have.get(ds)
            if prev is not None:
                pv = prev["values"]
                if all(k in pv and _sig10(float(pv[k])) == _sig10(v) for k, v in vals.items()):
                    continue   # unchanged (float noise below 10 significant digits included)
                plan.append((ds, {**pv, **vals}, "revise"))
            else:
                plan.append((ds, vals, _kind_for(_date.fromisoformat(ds), born)))
        dropped = 0
        if any(k == "assume" for *_, k in plan) and pub is None and \
                needs_publish(meta, [_date.fromisoformat(x) for x in list(have) + list(clean)]):
            # older dates that need the user's publication answer, which was never given: drop just those rows, keep
            # the rest of the run (稽核 P3-4: one old date the site keeps listing must not fail every run)
            dropped = sum(1 for *_, k in plan if k == "assume")
            plan = [p for p in plan if p[2] != "assume"]
        if pub is not None and pub[0] is None:
            pub = (infer_period(meta, [_date.fromisoformat(x) for x in list(have) + list(clean)]), pub[1])
        seq = max((r["seq"] for r in rows), default=0)
        new = []
        for ds, vals, kind in plan:
            assumed = kind == "assume"
            known = min(_assumed_known(_date.fromisoformat(ds), tz, pub), now) if assumed else now
            seq += 1
            new.append({"date": ds, "values": vals, "known_at": _iso(known), "seq": seq, "src": "script",
                        "assumed": assumed, "forced": False, "turn": None, "sid": None})
        if new:
            _write_rows(data_id, rows + new)
    return {"added": sum(1 for *_, k in plan if k != "revise"), "revised": sum(1 for *_, k in plan if k == "revise"),
            "written": len(new), "dropped": dropped}


# ── reading for strategies ─────────────────────────────────────────────────────

def read_frame(data_id):
    """→ DataFrame indexed by known_at (tz-aware, the data's tz), sorted by known_at then seq, with
    columns date (naive day), each field, assumed, forced. What lib.data.fetch_userdata returns."""
    _local_only()
    import pandas as pd
    meta = read_meta(data_id)
    keys = [f["key"] for f in meta["fields"]]
    rows = sorted(read_rows(data_id), key=lambda r: (_parse_known(r["known_at"]), r["seq"]))
    tz = meta.get("tz") or TZ
    idx = pd.DatetimeIndex([pd.Timestamp(r["known_at"]) for r in rows], name="known_at")
    idx = idx.tz_convert(tz) if len(idx) else pd.DatetimeIndex([], tz=tz, name="known_at")
    frame = pd.DataFrame({"date": pd.to_datetime([r["date"] for r in rows]) if rows else pd.to_datetime([]),
                          **{k: [r["values"].get(k, float("nan")) for r in rows] for k in keys},
                          "assumed": [bool(r.get("assumed")) for r in rows],
                          "forced": [bool(r.get("forced")) for r in rows]}, index=idx)
    for k in keys:
        frame[k] = frame[k].astype(float)
    frame.attrs["userdata_id"] = data_id
    return frame


def show(data_id):
    _local_only()
    meta = read_meta(data_id)
    rows = read_rows(data_id)
    have = latest_versions(rows)
    tz = meta.get("tz") or TZ
    out = []
    for ds in sorted(have):
        versions = [r for r in rows if r["date"] == ds]
        r = have[ds]
        first = min(versions, key=lambda v: (_parse_known(v["known_at"]), v["seq"]))
        out.append({"date": ds, "values": r["values"], "known_at": r["known_at"], "assumed": r["assumed"],
                    "forced": r["forced"], "late": not r["assumed"] and is_late(first, tz), "src": r["src"], "versions": len(versions)})
    return {"meta": meta, "rows": out}


def is_late(row, tz=TZ):
    """Filled in late: a save-time row known at least a day after its date ended (shown as 晚填 —
    deliberate: the backtest sees what live had, the older value until it was saved)."""
    if row.get("assumed"):
        return False
    end = _midnight(_date.fromisoformat(row["date"]) + timedelta(days=1), tz)
    return _parse_known(row["known_at"]) - end >= timedelta(days=1)


# ── backfill from a file ───────────────────────────────────────────────────────

def _inbound_dir():
    return os.path.join(os.path.realpath(ROOT), "tmp", "inbound")


def _inbound_path(p, map_file=False):
    """A file the app put under tmp/inbound/: realpath of it and of its parents must be exactly
    <workspace>/tmp/inbound (tmp or inbound swapped for a symlink fails), the file itself no symlink."""
    p = str(p)
    base = os.path.basename(p)
    ok_name = re.fullmatch(r"ud_[a-z0-9]{8,16}\.map\.json", base) if map_file else INBOUND_RE.match(base)
    if not ok_name:
        _err("BAD_PATH", "not an app-written file under tmp/inbound/")
    want = _inbound_dir()
    if os.path.realpath(os.path.join(os.path.realpath(ROOT), "tmp", "inbound")) != want \
            or os.path.realpath(os.path.dirname(os.path.abspath(p))) != want:
        _err("BAD_PATH", "the file is not under tmp/inbound/ of this workspace")
    full = os.path.join(want, base)
    if os.path.islink(full) or (os.path.exists(full) and not os.path.isfile(full)):
        _err("BAD_PATH", "the file is a link or not a regular file")
    if not os.path.exists(full):
        _err("NO_FILE", "the file is gone")
    return full


def _map_for(file_path):
    return os.path.join(os.path.dirname(file_path), os.path.basename(file_path).split(".")[0] + ".map.json")


def discard(file_path):
    """Delete an inbound file and its map (a refused file, a closed dialog, a finished apply)."""
    for p in (file_path, _map_for(file_path)):
        try:
            if os.path.islink(p) or os.path.isfile(p):
                os.unlink(p)
        except OSError:
            pass


def _read_bytes(full, cap):
    with open(full, "rb") as f:
        b = f.read(cap + 1)
    if len(b) > cap:
        _err("TOO_BIG", f"over {cap // (1024 * 1024)} MB")
    return b


def _load_table(full, raw=None):
    """→ DataFrame of the file's cells, or raises UserDataError (EXCEL / TOO_BIG / TOO_MANY_ROWS /
    TOO_MANY_COLS / UNREADABLE). `raw` = the file's bytes, read once by the caller (the hash and the
    parse see the same bytes). Parquet limits come from its metadata before any data: rows, columns,
    its own uncompressed size; text columns are read dictionary-encoded and a cell longer than
    MAX_CELL is refused, so a small file cannot expand into gigabytes."""
    import pandas as pd
    ext = full.rsplit(".", 1)[-1].lower()
    raw = _read_bytes(full, MAX_BYTES) if raw is None else raw
    head = raw[:8]
    if head[:4] == b"PK\x03\x04" or head == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        _err("EXCEL", "an Excel file — save it as CSV first")
    if ext == "parquet":
        try:
            import pyarrow as pa
            import pyarrow.compute as pc
            import pyarrow.parquet as pq
            pf = pq.ParquetFile(io.BytesIO(raw))
            md = pf.metadata
            n, c = md.num_rows, md.num_columns
            size = sum(md.row_group(i).total_byte_size for i in range(md.num_row_groups))
            flat = (pa.types.is_integer, pa.types.is_floating, pa.types.is_decimal, pa.types.is_boolean, pa.types.is_null,
                    pa.types.is_string, pa.types.is_large_string, pa.types.is_binary, pa.types.is_large_binary,
                    pa.types.is_fixed_size_binary, pa.types.is_date, pa.types.is_timestamp, pa.types.is_time)
            for f in pf.schema_arrow:   # list / struct / map columns expand far past their metadata size (audit S3)
                ft = f.type.value_type if pa.types.is_dictionary(f.type) else f.type
                if not any(test(ft) for test in flat):
                    _err("UNREADABLE", "the parquet file has nested columns — only plain columns of dates and numbers")
                if pa.types.is_fixed_size_binary(ft) and ft.byte_width > MAX_CELL:
                    _err("TOO_BIG", "a text cell is too long for a date or a number")
            texts = [f.name for f in pf.schema_arrow if pa.types.is_string(f.type) or pa.types.is_large_string(f.type)
                     or pa.types.is_binary(f.type) or pa.types.is_large_binary(f.type)]
        except UserDataError:
            raise
        except Exception:
            _err("UNREADABLE", "not a readable parquet file")
        if c > MAX_COLS:
            _err("TOO_MANY_COLS", f"more than {MAX_COLS} columns")
        if n > MAX_ROWS:
            _err("TOO_MANY_ROWS", f"more than {MAX_ROWS} rows")
        if size > MAX_PARQUET_RAW:
            _err("TOO_BIG", "the parquet file expands past the size limit")
        try:
            table = pq.ParquetFile(io.BytesIO(raw), read_dictionary=texts).read()
        except Exception:
            _err("UNREADABLE", "not a readable parquet file")
        for name in texts:
            for chunk in table.column(name).chunks:
                vals = chunk.dictionary if pa.types.is_dictionary(chunk.type) else chunk
                longest = pc.max(pc.binary_length(vals)).as_py() if len(vals) else 0
                if longest and longest > MAX_CELL:
                    _err("TOO_BIG", "a text cell is too long for a date or a number")
        try:
            df = table.to_pandas()
        except Exception:
            _err("UNREADABLE", "not a readable parquet file")
        for col in df.columns:
            if isinstance(df[col].dtype, pd.CategoricalDtype):
                df[col] = df[col].astype(object)
        if isinstance(df.index, pd.DatetimeIndex) or df.index.name:
            df = df.reset_index()
        return df
    for enc in ("utf-8-sig", "cp950"):
        try:
            df = pd.read_csv(io.BytesIO(raw), sep=None, engine="python", encoding=enc, nrows=MAX_ROWS + 1,
                             dtype=str, skipinitialspace=True)
            break
        except UnicodeDecodeError:
            continue
        except Exception:
            _err("UNREADABLE", "not a readable CSV or text table")
    else:
        _err("UNREADABLE", "not a readable CSV or text table")
    if df.shape[1] > MAX_COLS:
        _err("TOO_MANY_COLS", f"more than {MAX_COLS} columns")
    if len(df) > MAX_ROWS:
        _err("TOO_MANY_ROWS", f"more than {MAX_ROWS} rows")
    return df


def _short(s, n=40):
    s = re.sub(r"[\x00-\x1f\x7f]", " ", str(s))
    return s if len(s) <= n else s[:n] + "…"


def _dates_of(series):
    import pandas as pd
    d = pd.to_datetime(series, errors="coerce", format="mixed") if not pd.api.types.is_datetime64_any_dtype(series) else series
    if getattr(d.dt, "tz", None) is not None:
        d = d.dt.tz_localize(None)
    return d


def _numbers_of(series):
    import pandas as pd
    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float)
    return pd.to_numeric(series.astype(str).str.replace(",", "", regex=False).str.strip(), errors="coerce")


def inspect(file_path):
    """Column names, kinds, span, row count, date spacing and a few sample cells — what the agent
    decides the column mapping from. The agent never opens the file itself (cells are data, and a
    cell can carry an instruction). Refused files are deleted on the spot."""
    _local_only()
    full = _inbound_path(file_path)
    try:
        df = _load_table(full)
        cols = []
        for c in df.columns:
            s = df[c]
            dates, nums = _dates_of(s), _numbers_of(s)
            kind = "date" if dates.notna().mean() >= 0.9 and not _numbers_of(s).notna().all() or \
                (dates.notna().mean() >= 0.9 and str(s.dtype).startswith("datetime")) else \
                "number" if nums.notna().mean() >= 0.9 else "text"
            info = {"name": _short(c), "kind": kind}
            if kind == "date":
                ok = dates.dropna()
                info.update(start=str(ok.min().date()), end=str(ok.max().date()),
                            median_gap_days=_median_gap(list(ok.dt.date)))
            cols.append(info)
        if not any(c["kind"] == "date" for c in cols) or not any(c["kind"] == "number" for c in cols):
            _err("NO_DATE_VALUE", "no column of dates together with a column of numbers")
        sample = [{_short(c): (_short(v, 20) if isinstance(v, str) else (None if v != v else v))
                   for c, v in row.items() if c in df.columns[:MAX_COLS]}
                  for row in df.head(3).to_dict("records")]
        return {"file": os.path.basename(full), "rows": int(len(df)), "columns": cols, "sample": sample}
    except UserDataError:
        discard(full)
        raise


def _read_map(raw, meta, columns):
    try:
        m = json.loads(raw.decode("utf-8"))
    except Exception:
        _err("BAD_MAP", "the map file is not readable JSON")
    if not isinstance(m, dict) or set(m) - {"date_col", "fields", "known_at", "question"} or \
            not isinstance(m.get("fields"), dict) or not isinstance(m.get("known_at"), dict):
        _err("BAD_MAP", "map keys: date_col, fields {file column: field key}, known_at {rule…}, question")
    if m.get("date_col") not in columns:
        _err("BAD_MAP", "date_col is not a column of the file")
    keys = {f["key"] for f in meta["fields"]}
    if not m["fields"] or any(c not in columns or k not in keys for c, k in m["fields"].items()) \
            or len(set(m["fields"].values())) != len(m["fields"]):
        _err("BAD_MAP", "fields maps file columns to this data set's field keys, each key once")
    # The publication lag is the user's answer, passed as --publish by whoever asked (the app's
    # dialog, or the agent after asking in chat) — never a rule the map can carry (audit M1).
    rule = m["known_at"]
    kind = rule.get("rule")
    if kind == "next_day" and set(rule) == {"rule"}:
        pass
    elif kind == "column" and set(rule) == {"rule", "column"} and rule["column"] in columns:
        if rule["column"] == m["date_col"]:
            _err("BAD_KNOWN", "the time column is the date column itself — use next_day")
    else:
        _err("BAD_MAP", "known_at is {rule: next_day} | {rule: column, column}; the publication lag goes in --publish")
    q = m.get("question")
    if q is not None and not isinstance(q, str):
        _err("BAD_MAP", "question is a string or null")
    return m


def _sig10(x):
    if x == 0 or not math.isfinite(x):
        return x
    return round(x, 9 - int(math.floor(math.log10(abs(x)))))


def _plan(data_id, file_path, map_path, publish=None):
    """Recomputed from the file + mapping + the user's publication answer only — nothing the agent
    computed is read. `hash` covers the file's bytes, the map's bytes, the data set's last seq and
    the answer: apply refuses when any of them changed since the summary was shown (audit S1)."""
    import pandas as pd
    meta = read_meta(data_id)
    tz = meta.get("tz") or TZ
    full = _inbound_path(file_path)
    mfull = _inbound_path(map_path, map_file=True)
    if mfull != _map_for(full):
        _err("BAD_PATH", "the map does not belong to this file")
    pub_in = parse_publish(publish) if publish is not None else None
    raw = _read_bytes(full, MAX_BYTES)
    mraw = _read_bytes(mfull, 64 * 1024)
    df = _load_table(full, raw)
    df.columns = [str(c) for c in df.columns]
    m = _read_map(mraw, meta, list(df.columns))
    dates = _dates_of(df[m["date_col"]])
    if dates.isna().all():
        _err("NO_DATE_VALUE", "the date column has no dates")
    vals = {k: _numbers_of(df[c]) for c, k in m["fields"].items()}
    now = _now(tz)
    today = now.date()
    file_rows, bad_dates, future = {}, 0, 0
    for i in range(len(df)):
        if pd.isna(dates.iloc[i]):
            bad_dates += 1
            continue
        day = dates.iloc[i].date()
        v = {k: float(s.iloc[i]) for k, s in vals.items() if pd.notna(s.iloc[i]) and math.isfinite(float(s.iloc[i]))}
        if not v:
            continue
        if day > today:
            future += 1          # never added; the dialog says how many (不會補：N 筆日期在今天之後)
            continue
        if day.isoformat() in file_rows:
            _err("DUP_DATE", f"the file has {day} more than once")
        file_rows[day.isoformat()] = (i, v)
    if not file_rows:
        _err("NO_DATE_VALUE", "no row has both a date and a number in the mapped columns")
    rule = m["known_at"]
    col_known = None
    if rule["rule"] == "column":
        when = pd.to_datetime(df[rule["column"]], errors="coerce", format="mixed")
        ok = when.dropna()
        if not len(ok) or (ok.dt.hour.eq(0) & ok.dt.minute.eq(0) & ok.dt.second.eq(0)).all():
            _err("BAD_KNOWN", "the time column has no time of day — it is a date, not a publication time; use next_day")
        col_known = when.dt.tz_localize(_zone(tz)) if when.dt.tz is None else when.dt.tz_convert(_zone(tz))
    rows = read_rows(data_id)
    have = latest_versions(rows)
    born = _born_day(meta, tz)
    overlap, differ = 0, []
    adds = []
    for ds, (i, v) in sorted(file_rows.items()):
        if ds in have:
            overlap += 1
            for k, x in v.items():
                old = have[ds]["values"].get(k)
                if old is not None and _sig10(float(old)) != _sig10(x):
                    differ.append({"date": ds, "field": k, "have": old, "file": x})
            continue
        day = _date.fromisoformat(ds)
        if rule["rule"] == "column":
            k = col_known.iloc[i]
            if pd.isna(k):
                _err("BAD_KNOWN", f"the time column is empty on {ds}")
            k = k.to_pydatetime().replace(microsecond=0)
            if (k.hour, k.minute, k.second) == (0, 0, 0):
                adds.append((ds, v, None, True))      # no time of day on this row: a date, not a publication time
                continue
            if k < _midnight(day, tz):
                _err("BAD_KNOWN", f"the time column says {ds} was known before that day began")
            if k > now:
                _err("BAD_KNOWN", f"the time column is in the future on {ds}")
            adds.append((ds, v, k, False))
        elif _kind_for(day, born) == "save":
            adds.append((ds, v, now, False))          # on or after the data set's creation: live had it only from now
        else:
            adds.append((ds, v, None, True))          # before it: assumed, filled in below
    ask = None
    all_dates = [_date.fromisoformat(x) for x in list(have) + list(file_rows)]
    if any(a[3] for a in adds) and pub_in is None and needs_publish(meta, all_dates):
        ask = "publish"
    pub = None
    if pub_in is not None:
        pub = (pub_in[0] or infer_period(meta, [_date.fromisoformat(x) for x in file_rows]), pub_in[1])
    adds = [(ds, v, k if k is not None else min(_assumed_known(_date.fromisoformat(ds), tz, pub), now), a) for ds, v, k, a in adds]
    seq = max((r["seq"] for r in rows), default=0)
    digest = hashlib.sha256()
    for part in (raw, b"\0", mraw, b"\0", str(seq).encode(), b"\0", repr(pub).encode()):
        digest.update(part)
    return {"meta": meta, "file": full, "map": mfull, "seq": seq, "adds": adds, "overlap": overlap,
            "differ": differ, "ask": ask, "rule": rule, "pub": pub, "hash": digest.hexdigest(),
            "skipped_no_date": bad_dates, "skipped_future": future}


def plan(data_id, file_path, map_path, publish=None):
    """What apply would write — the dialog's summary is built from this, never from the agent."""
    _local_only()
    try:
        p = _plan(data_id, file_path, map_path, publish)
    except UserDataError as e:
        if e.code not in ("NOT_FOUND", "BAD_ID", "BROKEN", "BAD_MAP", "BAD_PATH", "NO_FILE"):
            discard(_inbound_dir() + os.sep + os.path.basename(str(file_path)))
        raise
    adds = p["adds"]
    status = "ask" if p["ask"] else "mismatch" if p["differ"] else "ok" if adds else "nothing"
    rule = dict(p["rule"])
    if p["pub"] is not None and rule["rule"] == "next_day":
        rule = {"rule": "period_end", "period": p["pub"][0], "lag_days": p["pub"][1]}   # what the summary says: the user's answer
    return {"status": status, "ask": p["ask"], "seq": p["seq"], "hash": p["hash"],
            "add": {"count": len(adds), "start": adds[0][0] if adds else None, "end": adds[-1][0] if adds else None},
            "overlap": p["overlap"], "differ_count": len(p["differ"]), "differ": p["differ"][:5],
            "known_rule": rule, "assumed_count": sum(1 for a in adds if a[3]),
            "confirm_column": p["rule"]["rule"] == "column", "skipped_no_date": p["skipped_no_date"],
            "now_count": sum(1 for a in adds if not a[3] and p["rule"]["rule"] != "column"),
            "skipped_future": p["skipped_future"], "file_gap_days": _median_gap([_date.fromisoformat(a[0]) for a in adds])}


def apply(data_id, file_path, map_path, source, forced=False, expect=None, confirm_column=False, publish=None):
    """Recompute from the file + mapping + the user's publication answer and write. Overlapping dates
    keep the existing values; only missing dates are added (`forced` when the overlap did not match
    and the user chose to add anyway). `expect` = the hash plan returned: anything changed since →
    CHANGED. The file and its map are deleted once written."""
    _write_guard()
    if source not in SOURCES:
        _err("BAD_SOURCE", f"source is one of {', '.join(SOURCES)}")
    d = _dir(data_id)
    with _lock(d):
        p = _plan(data_id, file_path, map_path, publish)
        if expect is not None and p["hash"] != expect:
            _err("CHANGED", "the file, its mapping or the data changed since this was checked — check again")
        if p["ask"]:
            _err("NEED_PUBLISH", "ask the user how long after the period ends the numbers are published first")
        if p["differ"] and not forced:
            _err("MISMATCH", f"{len(p['differ'])} overlapping values differ — add anyway only if the user chose to")
        if p["rule"]["rule"] == "column" and not confirm_column:
            _err("CONFIRM_COLUMN", "the user has to confirm the file's own time column first")
        rows = read_rows(data_id)
        n = p["seq"]
        code = os.path.basename(p["file"]).split(".")[0]
        turn = os.environ.get("BLAVE_TURN_ID") if source == "chat" else None
        sid = _chat_sid() if source == "chat" else None
        mark = bool(p["differ"]) and forced
        new = []
        for ds, v, known, assumed in p["adds"]:
            n += 1
            new.append({"date": ds, "values": v, "known_at": _iso(known), "seq": n, "src": f"file:{code}",
                        "assumed": assumed, "forced": mark, "turn": turn, "sid": sid})
        if new:
            _write_rows(data_id, rows + new)
    discard(p["file"])
    return {"added": len(new), "forced": mark, "start": new[0]["date"] if new else None,
            "end": new[-1]["date"] if new else None}


# ── CLI ────────────────────────────────────────────────────────────────────────

def _opts(argv, flags, multi=(), switches=()):
    pos, out = [], {k: [] for k in multi}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in switches:
            out[a] = True
        elif a in flags or a in multi:
            if i + 1 >= len(argv):
                _err("BAD_ARGS", f"{a} needs a value")
            i += 1
            if a in multi:
                out[a].append(argv[i])
            else:
                out[a] = argv[i]
        elif a.startswith("--"):
            _err("BAD_ARGS", f"unknown option {a}")
        else:
            pos.append(a)
        i += 1
    return pos, out


def _cmd(argv):
    if not argv:
        _err("BAD_ARGS", "usage: python3 -m lib.userdata <create|add|rename|delete|show|inspect|plan|apply> …")
    cmd, rest = argv[0], argv[1:]
    if cmd == "create":
        _, o = _opts(rest, ("--name", "--freq"), multi=("--field",))
        return create(o.get("--name"), o.get("--freq"), o["--field"])
    if cmd == "add":
        pos, o = _opts(rest, ("--date", "--rows", "--source", "--publish"), multi=("--value",))
        if len(pos) != 1:
            _err("BAD_ARGS", "add <id> …")
        if o.get("--rows") == "-":
            try:
                entries = json.loads(sys.stdin.read(MAX_BYTES * 4))
            except ValueError:
                _err("BAD_ROWS", "--rows - reads a JSON list from stdin")
        elif "--rows" in o:
            _err("BAD_ARGS", "--rows takes only - (stdin)")
        else:
            vals = {}
            for kv in o["--value"]:
                k, sep, v = kv.partition("=")
                if not sep:
                    _err("BAD_ARGS", "--value key=number")
                vals[k] = v
            entries = [{"date": o.get("--date"), "values": vals}]
        rows = add_rows(pos[0], entries, o.get("--source"), o.get("--publish"))
        return {"written": rows}
    if cmd == "rename":
        pos, o = _opts(rest, ("--name",))
        return rename(pos[0] if pos else None, o.get("--name"))
    if cmd == "delete":
        pos, _ = _opts(rest, ())
        return delete(pos[0] if pos else None)
    if cmd == "show":
        pos, _ = _opts(rest, ())
        return show(pos[0] if pos else None)
    if cmd == "inspect":
        pos, _ = _opts(rest, ())
        if len(pos) != 1:
            _err("BAD_ARGS", "inspect <file>")
        return inspect(pos[0])
    if cmd in ("plan", "apply"):
        pos, o = _opts(rest, ("--source", "--expect", "--publish"), switches=("--forced", "--confirm-column"))
        if len(pos) != 3:
            _err("BAD_ARGS", f"{cmd} <id> <file> <map>")
        if cmd == "plan":
            return plan(*pos, publish=o.get("--publish"))
        expect = o.get("--expect")
        if expect is not None and not re.fullmatch(r"[0-9a-f]{64}", expect):
            _err("BAD_ARGS", "--expect is the hash plan returned")
        return apply(*pos, source=o.get("--source"), forced=bool(o.get("--forced")), expect=expect,
                     confirm_column=bool(o.get("--confirm-column")), publish=o.get("--publish"))
    _err("BAD_ARGS", f"unknown command {cmd}")


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
    try:
        out = _cmd(list(sys.argv[1:] if argv is None else argv))
        print(json.dumps({"ok": True, **(out if isinstance(out, dict) else {"result": out})}, ensure_ascii=False, default=str))
        return 0
    except UserDataNotHere as e:
        print(json.dumps({"ok": False, "error": "NOT_HERE", "msg": str(e)}, ensure_ascii=False))
        return 2
    except UserDataError as e:
        print(json.dumps({"ok": False, "error": e.code, "msg": str(e)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
