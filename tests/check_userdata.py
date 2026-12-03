"""lib/userdata.py — the user's manual data (spec agent-data-sources-2026-12-03 §4–§8, acceptance A1, A1b,
A3, A5, A7). No network; a temp workspace (lib.userdata.ROOT moved there), the clock pinned.

  A1   new / backfilled / revised / pasted rows: a backfilled date is known the day after (assumed); a
       revision is a new version, the old one kept; align_userdata on a bar before the revision sees the old value
  A1b  yesterday's value typed today at 10:00 after the day before's → known today 10:00, not 00:00; a gap
       filled in late is all save-time (late); inserting before the latest → next day 00:00, assumed; a first
       row dated today is never asked about; assumed rows on monthly / too few dates / weekly need the
       publication answer, never a default; the answer moves known_at to period start + one period + lag
  A3   inspect / plan / apply: Excel, unreadable, no date+number, parquet over the row / column cap (metadata only),
       a question to ask, a clean fill, a mismatch filled anyway (overlap keeps the old values, rows forced);
       refused files deleted on the spot; a fake summary file does nothing; tmp or inbound as a symlink refused
  A5   writes refused under BLAVE_SCHEDULED_RUN=1, BLAVE_SCHEDULED_JOB, BLAVE_STRATEGY_RUN=1; the form path (no
       BLAVE_TURN_ID) writes src=form; chat rows carry the turn id
  A7   without BLAVE_AGENT_LOCAL=1 every entry raises UserDataNotHere
  CLI  `python -I -c` the way shell/main.js calls it returns one JSON line (exit 0 / 2)
  SW   the switch is the BLAVE_USER_DATA=1 the desktop app sets (shell/main.js USER_DATA_ON); unset (cloud) → NOT_OPEN

Run: cd blave-agent && .venv/bin/python tests/check_userdata.py
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("BLAVE_USER_DATA", None)   # import the way a cloud machine does: no desktop app, so no switch

import numpy as np
import pandas as pd

import lib.data as D
import lib.userdata as U

fails = 0


def check(cond, msg):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    fails += (not cond)


def raises(code, fn, *a, **k):
    try:
        fn(*a, **k)
    except U.UserDataError as e:
        return e.code == code
    except U.UserDataNotHere:
        return code == "NOT_HERE"
    return False


WS = Path(tempfile.mkdtemp(prefix="userdata-", dir=os.environ.get("SCRATCHPAD") or None))
U.ROOT = WS
for k in ("BLAVE_SCHEDULED_RUN", "BLAVE_SCHEDULED_JOB", "BLAVE_STRATEGY_RUN", "BLAVE_TURN_ID"):
    os.environ.pop(k, None)
os.environ["BLAVE_AGENT_LOCAL"] = "1"
TPE = timezone(timedelta(hours=8))
CLOCK = [datetime(2026, 12, 3, 10, 0, tzinfo=TPE)]
U._now = lambda tz: CLOCK[0]


def at(s):
    CLOCK[0] = datetime.fromisoformat(s).replace(tzinfo=TPE)


# ── master switch: the desktop app sets BLAVE_USER_DATA=1 (shell/main.js USER_DATA_ON); a cloud machine has no app ──
_src = Path(ROOT, "lib", "userdata.py").read_text(encoding="utf-8")
check(_src.count("\nENABLED = ") == 1 and 'ENABLED = os.environ.get("BLAVE_USER_DATA") == "1"\n' in _src,
      "switch: lib.userdata.ENABLED comes only from BLAVE_USER_DATA (no constant of its own)")
check(U.ENABLED is False, "switch: imported without BLAVE_USER_DATA (cloud) it is off")
check(raises("NOT_OPEN", U.create, "關著", "daily", ["v:v"]) and not (WS / "userdata").exists(),
      "switch off (cloud): create refuses with NOT_OPEN and leaves no userdata/ behind")
check(raises("NOT_OPEN", U.add_rows, "ud_abcdefgh", [{"date": "2026-12-01", "values": {"v": 1}}], "chat")
      and raises("NOT_OPEN", U.rename, "ud_abcdefgh", "x") and raises("NOT_OPEN", U.delete, "ud_abcdefgh")
      and raises("NOT_OPEN", U.apply, "ud_abcdefgh", "a.csv", "a.map.json", "chat"),
      "switch off (cloud): add_rows / rename / delete / apply all refuse with NOT_OPEN")
try:
    U.create("關著", "daily", ["v:v"])
except U.UserDataError as e:
    check("還沒開放" in str(e) and "not available yet" in str(e), "switch off: the refusal says plainly the feature is not open yet")
_docs = {f: Path(ROOT, f).read_text(encoding="utf-8") for f in ("AGENTS.md", "references/strategy-code.md", "references/lib.md",
                                                                 "references/cloud-handoff.md", "references/deployment.md")}
check("lib.userdata" in _docs["AGENTS.md"] and "### User data" in _docs["references/strategy-code.md"]
      and "fetch_userdata" in _docs["references/lib.md"] and "align_userdata" in _docs["references/lib.md"]
      and "fetch_userdata" in _docs["references/cloud-handoff.md"],
      "switch on: AGENTS.md and the references teach user data again (manual data, reading it, never sending it to the cloud)")
check("python3 -m lib.collect" in _docs["AGENTS.md"] and "references/collect-scripts.md" in _docs["AGENTS.md"]
      and Path(ROOT, "references", "collect-scripts.md").is_file()
      and "collection scripts are scheduled by the app itself" in _docs["references/deployment.md"].lower()
      and "the collection script and its schedule stay too" in _docs["references/cloud-handoff.md"]
      and "kind: script" in _docs["references/lib.md"] and "tdays" in _docs["references/lib.md"]
      and "SCRIPT_DATA" in _docs["references/strategy-code.md"],
      "switch on: AGENTS.md and the references teach collection scripts too (spec data-sources-scripts §17-6)")
U.ENABLED = True   # everything below is the switch-on behaviour (unchanged)


def rows(i):
    return U.read_rows(i)


# ── A7: only on the desktop app's own computer ────────────────────────────────
os.environ.pop("BLAVE_AGENT_LOCAL")
check(raises("NOT_HERE", U.create, "x", "daily", ["v:值"]), "A7: create without BLAVE_AGENT_LOCAL=1 → UserDataNotHere")
check(raises("NOT_HERE", U.read_frame, "ud_aaaaaaaa"), "A7: read_frame (fetch_userdata) without BLAVE_AGENT_LOCAL=1 → UserDataNotHere")
try:
    D.fetch_userdata("ud_aaaaaaaa")
    check(False, "A7: lib.data.fetch_userdata must raise off the desktop")
except D.UserDataNotHere as e:
    check("雲端主機這版還不能用" in str(e), "A7: lib.data.fetch_userdata raises lib.data.UserDataNotHere with the cloud sentence")
os.environ["BLAVE_AGENT_LOCAL"] = "1"

# ── create ─────────────────────────────────────────────────────────────────────
at("2026-11-20T21:00:00")                     # the data set is created on 11-20 (B1: the line between history and later fills)
m = U.create("我的景氣分數", "daily", ["score:分數"])
ID = m["id"]
check(U.ID_RE.match(ID) and (WS / "userdata" / ID / "meta.json").exists() and m["tz"] == "Asia/Taipei",
      f"create: id ud_ + 8 ({ID}), meta.json written, tz fixed to Asia/Taipei")
check(raises("BAD_FIELD", U.create, "x", "daily", ["date:日期"]) and raises("BAD_FREQ", U.create, "x", "hourly", ["v:v"]),
      "create: reserved field keys and unknown frequencies refused")

# ── A1b: first row dated today is save time, never asked ──────────────────────
w = U.add_rows(ID, [{"date": "2026-11-20", "values": {"score": 100}}], source="form")
check(w[0]["known_at"] == "2026-11-20T21:00:00+08:00" and not w[0]["assumed"] and w[0]["src"] == "form" and w[0]["turn"] is None,
      "A1b: first row dated the creation day → known now, not assumed, no publication question")

# ── A1b: a late gap is all save time (late) ────────────────────────────────────
at("2026-12-03T10:00:00")
late = [{"date": f"2026-11-{d:02d}", "values": {"score": 100 + d}} for d in range(21, 31)] + \
       [{"date": "2026-12-01", "values": {"score": 131}}]
w = U.add_rows(ID, late, source="form")
check(all(r["known_at"] == "2026-12-03T10:00:00+08:00" and not r["assumed"] for r in w) and len(w) == 11,
      "A1b/N1/B1: 11-21 … 12-01 (after the 11-20 creation) pasted on 12-03 → all known at the save moment")
check(U.is_late(w[0]) and not U.is_late(rows(ID)[0]), "N1: those rows are marked late; the 11-20 row saved on 11-20 is not")

# ── A1b: yesterday typed today 10:00 after the day before ─────────────────────
w = U.add_rows(ID, [{"date": "2026-12-02", "values": {"score": 132}}], source="form")
check(w[0]["known_at"] == "2026-12-03T10:00:00+08:00" and not w[0]["assumed"],
      "A1b: 12-02's value typed 12-03 10:00 (12-01 exists) → known 12-03 10:00, not 12-03 00:00")

# ── A1: insert before the latest → next day 00:00, assumed ────────────────────
w = U.add_rows(ID, [{"date": "2026-11-19", "values": {"score": 99}}], source="form")
check(w[0]["known_at"] == "2026-11-20T00:00:00+08:00" and w[0]["assumed"],
      "A1/A1b/B1: 11-19 (before the 11-20 creation, daily, ≥3 dates) → 11-20 00:00, assumed")

# ── A1: revision = a new version; the old one kept ────────────────────────────
at("2026-12-03T15:00:00")
w = U.add_rows(ID, [{"date": "2026-12-01", "values": {"score": 999}}], source="form")
vers = [r for r in rows(ID) if r["date"] == "2026-12-01"]
check(len(vers) == 2 and vers[0]["values"]["score"] == 131 and vers[1]["values"]["score"] == 999
      and vers[1]["known_at"] == "2026-12-03T15:00:00+08:00" and not vers[1]["assumed"],
      "A1: changing 12-01 adds a version known 12-03 15:00; the 131 version stays")
check(U.add_rows(ID, [{"date": "2026-12-01", "values": {"score": 999}}], source="form") == [],
      "A1: saving the same value again writes nothing")

frame = U.read_frame(ID)
check(isinstance(frame.index, pd.DatetimeIndex) and str(frame.index.tz) in ("Asia/Taipei", "UTC+08:00")
      and frame.index.is_monotonic_increasing and frame.attrs.get("userdata_id") == ID
      and list(frame.columns) == ["date", "score", "assumed", "forced"],
      "fetch frame: known_at index (tz-aware, sorted), columns date / fields / assumed / forced, id in attrs")
bars = pd.DataFrame({"Close": 1.0}, index=pd.date_range("2026-11-18", "2026-12-03 06:00", freq="1h"))
al = D.align_userdata(bars, frame, "1h", bar_tz="UTC")["score"]
check(al.loc["2026-12-03 01:00"] == 132 and al.loc["2026-12-03 06:00"] == 132,
      "A1: the newest date (12-02) wins over a later revision of an older date")
check(al.loc["2026-12-02 00:00"] == 100 and al.loc["2026-11-19 15:00"] == 99 and np.isnan(al.loc["2026-11-19 14:00"]),
      "A1: 12-01 typed late is invisible on 12-02 (the 11-20 value stays); 11-19 visible from 11-20 00:00 Taipei only")
fr_before = frame[frame.index <= pd.Timestamp("2026-12-03 06:00", tz="UTC")]
check(131 in set(D.align_userdata(bars, fr_before[fr_before["date"] <= "2026-12-01"], "1h", bar_tz="UTC")["score"])
      and 999 not in set(D.align_userdata(bars.loc[:"2026-12-03 02:00"], frame[frame["date"] <= "2026-12-01"], "1h", bar_tz="UTC")["score"]),
      "A1: before the 15:00 revision a bar sees 131, never 999 (the version known then)")
try:
    D.align_userdata(bars, frame, "1h")
    check(False, "A2/R1: naive bars without bar_tz must raise")
except ValueError as e:
    check("bar_tz" in str(e) and "'UTC'" in str(e) and "'Asia/Taipei'" in str(e), "A2/R1: naive bars without bar_tz → ValueError naming both readings")

# ── B1: the line is the creation day, not the series' latest date ─────────────
at("2026-12-03T10:00:00")
b1 = U.create("舊資料照順序打", "none", ["v:v"])["id"]
U.add_rows(b1, [{"date": "2020-01-31", "values": {"v": 1}}], "form", publish="0")
w = U.add_rows(b1, [{"date": "2020-02-29", "values": {"v": 2}}], "form", publish="0")
check(w[0]["assumed"] and w[0]["known_at"] == "2020-03-29T00:00:00+08:00",
      "B1: history typed in date order (2020-02-29 after a 2020-01-31 latest, both before the 12-03 creation) → assumed (monthly + the user's 0 days) — not 'known now'")
w = U.add_rows(b1, [{"date": "2026-12-03", "values": {"v": 3}}], "form")
check(not w[0]["assumed"] and w[0]["known_at"] == "2026-12-03T10:00:00+08:00", "B1: a date on the creation day → known at the save moment")

# ── P3: created_at in the future is not readable; an assumed time never lands after now ──
fut = U.create("時鐘亂掉", "none", ["v:v"])["id"]
mpath = WS / "userdata" / fut / "meta.json"
meta = json.loads(mpath.read_text(encoding="utf-8")); meta["created_at"] = "2030-01-01T00:00:00+08:00"
mpath.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
w = U.add_rows(fut, [{"date": "2026-12-03", "values": {"v": 1}}], "form")
check(not w[0]["assumed"] and w[0]["known_at"] == "2026-12-03T10:00:00+08:00",
      "P3: created_at written in the future counts as unreadable (born = today): today's value is saved now, not pushed into 'history'")
mon = U.create("當月月初", "none", ["v:v"])["id"]
w = U.add_rows(mon, [{"date": "2026-12-01", "values": {"v": 1}}], "form", publish="month+0")
check(w[0]["assumed"] and w[0]["known_at"] == "2026-12-03T10:00:00+08:00",
      "P3: a month-start value backfilled in its own month is known min(assumed 2027-01-01, now) = now")

# ── future dates, bad values ──────────────────────────────────────────────────
check(raises("FUTURE_DATE", U.add_rows, ID, [{"date": "2026-12-04", "values": {"score": 1}}], "form"),
      "a date after today (Taipei) is refused")
check(raises("BAD_VALUE", U.add_rows, ID, [{"date": "2026-12-03", "values": {"score": "abc"}}], "form")
      and raises("BAD_VALUE", U.add_rows, ID, [{"date": "2026-12-03", "values": {"score": float("nan")}}], "form")
      and raises("BAD_FIELD", U.add_rows, ID, [{"date": "2026-12-03", "values": {"other": 1}}], "form"),
      "non-numbers, NaN and unknown fields refused")

# ── A1b: monthly paste needs the publication answer, never a default ──────────
mm = U.create("月營收", "none", ["rev:營收"])["id"]
monthly = [{"date": d, "values": {"rev": i}} for i, d in enumerate(["2026-08-01", "2026-09-01", "2026-10-01"])]
check(raises("NEED_PUBLISH", U.add_rows, mm, monthly, "form") and rows(mm) == [],
      "A1b/N2: three monthly rows on an empty series → NEED_PUBLISH, nothing written")
w = U.add_rows(mm, monthly, "form", publish="14")
check([r["known_at"][:10] for r in w] == ["2026-09-15", "2026-10-15", "2026-11-15"] and all(r["assumed"] for r in w),
      "A1b/N2: answer 14 days → period start + 1 month + 14 days (dates read as the period's start)")
one = U.create("單點", "none", ["v:v"])["id"]
check(raises("NEED_PUBLISH", U.add_rows, one, [{"date": "2024-11-01", "values": {"v": 1}}], "form"),
      "N2: a single past-dated first row (no spacing to read) is asked about")
wk = U.create("週資料", "weekly", ["v:v"])["id"]
U.add_rows(wk, [{"date": "2026-12-03", "values": {"v": 1}}], "form")
check(raises("NEED_PUBLISH", U.add_rows, wk, [{"date": "2026-11-26", "values": {"v": 0}}], "form"),
      "N2: a weekly series' backfilled row is asked about")
w = U.add_rows(wk, [{"date": "2026-11-26", "values": {"v": 0}}], "form", publish="week+0")
check(w[0]["known_at"].startswith("2026-12-03T00:00"), "N2: week+0 → period start + 7 days 00:00")

# ── A5: hard blocks; form vs chat ─────────────────────────────────────────────
for env, val in (("BLAVE_SCHEDULED_RUN", "1"), ("BLAVE_SCHEDULED_JOB", "rpt_1"), ("BLAVE_STRATEGY_RUN", "1")):
    os.environ[env] = val
    ok = raises({"BLAVE_STRATEGY_RUN": "STRATEGY_RUN"}.get(env, "SCHEDULED"), U.add_rows, ID,
                [{"date": "2026-12-03", "values": {"score": 5}}], "chat")
    ok = ok and raises({"BLAVE_STRATEGY_RUN": "STRATEGY_RUN"}.get(env, "SCHEDULED"), U.create, "x", "daily", ["v:v"])
    os.environ.pop(env)
    check(ok, f"A5: {env}={val} → writes refused (add and create)")
os.environ["BLAVE_TURN_ID"] = "turn-77"
os.environ["BLAVE_CHAT_SID"] = "sid-a1"
w = U.add_rows(ID, [{"date": "2026-12-03", "values": {"score": 123}}])
check(w[0]["src"] == "chat" and w[0]["turn"] == "turn-77" and w[0]["sid"] == "sid-a1",
      "A5/G1: in an agent turn the default source is chat; the row carries the turn id and the conversation (BLAVE_CHAT_SID)")
os.environ.pop("BLAVE_TURN_ID")
os.environ.pop("BLAVE_CHAT_SID")
check(U.add_rows(ID, [{"date": "2026-12-03", "values": {"score": 124}}], "form")[0]["sid"] is None, "G1: a form row has no conversation")

# ── A3: backfill files ────────────────────────────────────────────────────────
INB = WS / "tmp" / "inbound"
INB.mkdir(parents=True, exist_ok=True)


def drop(name, data, mode="w"):
    p = INB / name
    with open(p, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        f.write(data)
    return p


def mapfile(stem, m):
    p = INB / f"{stem}.map.json"
    p.write_text(json.dumps(m), encoding="utf-8")
    return p


x = drop("ud_xls00001.csv", b"PK\x03\x04junk", "wb")
check(raises("EXCEL", U.inspect, x) and not x.exists(), "A3: an Excel file (zip magic) → EXCEL, deleted on the spot")
x = drop("ud_bad00001.csv", "\x00\x01\x02")
check(raises("NO_DATE_VALUE", U.inspect, x) or raises("UNREADABLE", U.inspect, x), "A3: a file that is not a table → refused")
check(not x.exists(), "A3: the refused file is gone from tmp/inbound/")
x = drop("ud_nod00001.csv", "a,b\nx,y\nz,w\n")
check(raises("NO_DATE_VALUE", U.inspect, x) and not x.exists(), "A3: no date + number columns → NO_DATE_VALUE, deleted")

import pyarrow as pa
import pyarrow.parquet as pq
big = INB / "ud_big00001.parquet"
pq.write_table(pa.table({"d": pa.array(np.zeros(U.MAX_ROWS + 1, dtype="int8"))}), big, compression="zstd")
called = []
orig_read = pq.ParquetFile.read
pq.ParquetFile.read = lambda self, *a, **k: called.append(1) or orig_read(self, *a, **k)
check(raises("TOO_MANY_ROWS", U.inspect, big) and not called and not big.exists(),
      "A3: a parquet over 500,000 rows → refused from metadata alone (no data read), deleted")
wide = INB / "ud_wid00001.parquet"
pq.write_table(pa.table({f"c{i}": [1] for i in range(U.MAX_COLS + 1)}), wide)
check(raises("TOO_MANY_COLS", U.inspect, wide) and not called, "A3: a parquet over 50 columns → refused from metadata")
pq.ParquetFile.read = orig_read
csvbig = drop("ud_csv00001.csv", "d,v\n" + "1,1\n" * (U.MAX_ROWS + 1))   # under 5 MB, over the row cap
check(raises("TOO_MANY_ROWS", U.inspect, csvbig), "A3: a CSV over 500,000 rows → refused")

hist = U.create("歷史", "daily", ["score:分數"])["id"]
at("2026-12-03T10:00:00")
U.add_rows(hist, [{"date": f"2026-11-{d:02d}", "values": {"score": float(d)}} for d in (10, 11, 12)], "form", publish="0")
good = drop("ud_ok000001.csv", "日期,分數\n" + "".join(f"2026-11-{d:02d},{float(d)}\n" for d in range(1, 13)))
info = U.inspect(good)
check(info["rows"] == 12 and [c["kind"] for c in info["columns"]] == ["date", "number"] and info["columns"][0]["median_gap_days"] == 1,
      "A3: inspect gives columns, kinds, rows and the date spacing")
mp = mapfile("ud_ok000001", {"date_col": "日期", "fields": {"分數": "score"}, "known_at": {"rule": "next_day"}, "question": None})
fake = INB / "ud_ok000001.summary.json"
fake.write_text(json.dumps({"status": "ok", "add": {"count": 9999}}), encoding="utf-8")
p = U.plan(hist, good, mp)
check(p["status"] == "ok" and p["add"] == {"count": 9, "start": "2026-11-01", "end": "2026-11-09"} and p["overlap"] == 3
      and p["differ_count"] == 0, "A3: plan — 9 to add (11-01 … 11-09), 3 overlapping that match; the fake summary file is ignored")
a = U.apply(hist, good, mp, source="form", expect=p["hash"])
new = [r for r in rows(hist) if r["src"].startswith("file:")]
check(a["added"] == 9 and len(new) == 9 and all(r["assumed"] and not r["forced"] for r in new)
      and new[0]["known_at"] == "2026-11-02T00:00:00+08:00" and not good.exists() and not mp.exists(),
      "A3: apply writes the 9 rows (next day 00:00, assumed, src file:…), deletes the file and its map")

mis = drop("ud_mis00001.csv", "日期,分數\n2026-10-30,1\n2026-10-31,2\n2026-11-10,77\n2026-11-11,11\n")
mp = mapfile("ud_mis00001", {"date_col": "日期", "fields": {"分數": "score"}, "known_at": {"rule": "next_day"}})
p = U.plan(hist, mis, mp)
check(p["status"] == "mismatch" and p["differ_count"] == 1 and p["differ"][0]["date"] == "2026-11-10",
      "A3: a mismatch is reported (1 of 2 overlapping differs), not refused")
check(raises("MISMATCH", U.apply, hist, mis, mp, "form") and mis.exists(), "A3: apply without --forced on a mismatch is refused, file kept")
check(raises("CHANGED", U.apply, hist, mis, mp, "form", True, "0" * 64), "A3: apply with a stale hash is refused")
mp_bytes = mp.read_bytes()
mp.write_text(json.dumps({"date_col": "日期", "fields": {"分數": "score"}, "known_at": {"rule": "next_day"}, "question": "x"}), encoding="utf-8")
check(raises("CHANGED", U.apply, hist, mis, mp, "form", True, p["hash"]), "S1: the map rewritten after the summary was shown → CHANGED, nothing written")
mp.write_bytes(mp_bytes)
mis.write_text(mis.read_text(encoding="utf-8") + "2026-10-29,9\n", encoding="utf-8")
check(raises("CHANGED", U.apply, hist, mis, mp, "form", True, p["hash"]), "S1: the data file swapped after the summary → CHANGED")
p = U.plan(hist, mis, mp)
a = U.apply(hist, mis, mp, source="form", forced=True, expect=p["hash"])
lv = U.latest_versions(rows(hist))
check(a["added"] == 3 and a["forced"] and lv["2026-11-10"]["values"]["score"] == 10.0
      and lv["2026-10-30"]["forced"] and lv["2026-10-31"]["forced"],
      "A3: filled anyway — the overlap keeps the original (11-10 stays 10), only 10-30 / 10-31 added, marked forced")

fut = drop("ud_fut00001.csv", "d,v\n2026-11-13,1\n2026-12-04,2\n2026-12-05,3\n")
mp = mapfile("ud_fut00001", {"date_col": "d", "fields": {"v": "score"}, "known_at": {"rule": "next_day"}})
p = U.plan(hist, fut, mp)
check(p["skipped_future"] == 2 and p["add"]["count"] == 1, "A3: dates after today are not added, counted (不會補：2 筆日期在今天之後)")
U.discard(str(fut))
b1f = drop("ud_b1f00001.csv", "月,v\n" + "".join(f"{y}-{mo:02d}-01,{y}\n" for y in range(2015, 2025) for mo in range(1, 13)))
mp = mapfile("ud_b1f00001", {"date_col": "月", "fields": {"v": "v"}, "known_at": {"rule": "next_day"}})
p = U.plan(b1, b1f, mp, publish="30")
check(p["now_count"] == 0 and p["assumed_count"] == 120, "B1: a 2015–2024 monthly file on a data set created 12-03 → all 120 dates assumed, none 'known today' (the old rule counted 58 as known now)")
U.discard(str(b1f))
at("2026-11-30T09:00:00")
fresh = U.create("十一月底開的", "daily", ["v:v"])["id"]
at("2026-12-03T10:00:00")
nowf = drop("ud_now00001.csv", "d,v\n2026-11-28,1\n2026-11-29,1\n2026-11-30,2\n2026-12-01,3\n")
mp = mapfile("ud_now00001", {"date_col": "d", "fields": {"v": "v"}, "known_at": {"rule": "next_day"}})
p = U.plan(fresh, nowf, mp, publish="0")
check(p["now_count"] == 2 and p["assumed_count"] == 2,
      "B1: in a file, dates on or after the set's creation (11-30, 12-01) count as 'known today' and plan says how many; earlier ones are assumed")
U.discard(str(nowf))
ask = drop("ud_ask00001.csv", "月,營收\n2026-01-01,1\n2026-02-01,2\n2026-03-01,3\n")
mm2 = U.create("月資料", "none", ["rev:營收"])["id"]
mp = mapfile("ud_ask00001", {"date_col": "月", "fields": {"營收": "rev"}, "known_at": {"rule": "next_day"}})
check(U.plan(mm2, ask, mp)["status"] == "ask" and raises("NEED_PUBLISH", U.apply, mm2, ask, mp, "form"),
      "A3: monthly rows with the next-day rule → status ask (one question), apply refused")
pe = mapfile("ud_ask00001", {"date_col": "月", "fields": {"營收": "rev"},
                             "known_at": {"rule": "period_end", "period": "day", "lag_days": 0}})
check(raises("BAD_MAP", U.plan, mm2, ask, pe) and ask.exists(), "M1: a map carrying its own publication lag (period_end) is refused — the lag is the user's answer")
tsk = drop("ud_tsk00001.csv", "月,營收\n2026-01-01 09:00,1\n2026-02-01 09:00,2\n2026-03-01 09:00,3\n")
date_as_time = mapfile("ud_tsk00001", {"date_col": "月", "fields": {"營收": "rev"}, "known_at": {"rule": "column", "column": "月"}})
check(raises("BAD_KNOWN", U.plan, mm2, tsk, date_as_time), "M1: the date column used as its own publication time (even with a time of day) → refused")
ask = drop("ud_ask00001.csv", "月,營收,公布\n2026-01-01,1,2026-02-01\n2026-02-01,2,2026-03-01\n2026-03-01,3,2026-04-01\n")
day_only = mapfile("ud_ask00001", {"date_col": "月", "fields": {"營收": "rev"}, "known_at": {"rule": "column", "column": "公布"}})
check(raises("BAD_KNOWN", U.plan, mm2, ask, day_only), "M1: a time column with no time of day (dates only) → refused")
ask = drop("ud_ask00001.csv", "月,營收\n2026-01-01,1\n2026-02-01,2\n2026-03-01,3\n")
mp = mapfile("ud_ask00001", {"date_col": "月", "fields": {"營收": "rev"}, "known_at": {"rule": "next_day"}})
p = U.plan(mm2, ask, mp, publish="30")
check(p["status"] == "ok" and p["known_rule"] == {"rule": "period_end", "period": "month", "lag_days": 30},
      "M1: the answer comes as --publish, the period read from the file's spacing; the summary says it")
a = U.apply(mm2, ask, mp, source="chat", expect=p["hash"], publish="30")
check(a["added"] == 3 and rows(mm2)[0]["known_at"].startswith("2026-03-03"),
      "A3: with the answer (month + 30 days) 2026-01 is known 2026-03-03")
col = drop("ud_col00001.csv", "d,v,pub\n2026-11-01,1,2026-10-30 08:00\n")
cc = U.create("欄位時間", "none", ["v:v"])["id"]
mp = mapfile("ud_col00001", {"date_col": "d", "fields": {"v": "v"}, "known_at": {"rule": "column", "column": "pub"}})
check(raises("BAD_KNOWN", U.plan, cc, col, mp) and not col.exists(), "P3: a time column earlier than its own date → refused, deleted")
col = drop("ud_col00002.csv", "d,v,pub\n2026-11-01,1,2026-11-02 08:00\n")
mp = mapfile("ud_col00002", {"date_col": "d", "fields": {"v": "v"}, "known_at": {"rule": "column", "column": "pub"}})
check(U.plan(cc, col, mp)["confirm_column"] and raises("CONFIRM_COLUMN", U.apply, cc, col, mp, "form"),
      "P3: the file's own time column needs the user's confirmation before apply")
mix = drop("ud_mix00001.csv", "d,v,pub\n2026-11-01,1,2026-11-02 08:00\n2026-11-02,2,2026-11-02\n2026-11-03,3,2026-11-03 18:00\n")
mp = mapfile("ud_mix00001", {"date_col": "d", "fields": {"v": "v"}, "known_at": {"rule": "column", "column": "pub"}})
p = U.plan(cc, mix, mp, publish="0")
U.apply(cc, mix, mp, "form", expect=p["hash"], confirm_column=True, publish="0")
r2 = U.latest_versions(rows(cc))["2026-11-02"]
check(r2["assumed"] and r2["known_at"] == "2026-11-03T00:00:00+08:00" and not U.latest_versions(rows(cc))["2026-11-03"]["assumed"],
      "P3: a row whose time column has no time of day (00:00) falls back to the day after; rows with a real time keep it")
import pyarrow as pa
import pyarrow.parquet as pq
longp = INB / "ud_lng00001.parquet"
pq.write_table(pa.table({"d": pa.array(["2026-11-01"] * 1000), "v": pa.array(["x" * 1000] * 1000)}), longp, use_dictionary=True)
check(raises("TOO_BIG", U.inspect, longp) and not longp.exists(), "S3: a parquet whose text cells expand (1,000-character values) → refused before materialising")
nest = INB / "ud_nst00001.parquet"
pq.write_table(pa.table({"d": pa.array(["2026-11-01"] * 10), "v": pa.array([[1] * 1000] * 10, type=pa.list_(pa.int64()))}), nest)
check(raises("UNREADABLE", U.inspect, nest) and not nest.exists(), "S3: a parquet with a nested (list) column → refused from the schema, deleted")
strct = INB / "ud_nst00002.parquet"
pq.write_table(pa.table({"d": pa.array(["2026-11-01"]), "v": pa.array([{"a": 1}])}), strct)
check(raises("UNREADABLE", U.inspect, strct), "S3: a struct column → refused")
okp = INB / "ud_okp00001.parquet"
pq.write_table(pa.table({"d": pa.array(["2026-10-20", "2026-10-21", "2026-10-22"]), "v": pa.array([1.0, 2.0, 3.0])}), okp, use_dictionary=True)
info = U.inspect(okp)
check(info["rows"] == 3 and [c["kind"] for c in info["columns"]] == ["date", "number"], "S3: an ordinary parquet (dictionary-encoded dates) still reads")
U.discard(str(okp))
bm = mapfile("ud_col00002", {"date_col": "d", "fields": {"v": "v"}, "known_at": {"rule": "next_day"}, "values": [1]})
check(raises("BAD_MAP", U.plan, cc, col, bm), "R5: a map carrying anything but the mapping (numbers, conclusions) is refused")

# symlinked tmp / inbound
sl = drop("ud_sym00001.csv", "d,v\n2026-11-01,1\n")
mp = mapfile("ud_sym00001", {"date_col": "d", "fields": {"v": "v"}, "known_at": {"rule": "next_day"}})
real_inb = WS / "tmp" / "inbound_real"
shutil.move(str(INB), str(real_inb))
os.symlink(real_inb, INB)
check(raises("BAD_PATH", U.plan, cc, INB / "ud_sym00001.csv", INB / "ud_sym00001.map.json"), "A3/R5: inbound swapped for a symlink → refused")
os.unlink(INB)
shutil.move(str(real_inb), str(INB))
real_tmp = WS / "tmp_real"
shutil.move(str(WS / "tmp"), str(real_tmp))
os.symlink(real_tmp, WS / "tmp")
check(raises("BAD_PATH", U.plan, cc, INB / "ud_sym00001.csv", INB / "ud_sym00001.map.json"), "A3/R5: tmp swapped for a symlink → refused")
os.unlink(WS / "tmp")
shutil.move(str(real_tmp), str(WS / "tmp"))
os.symlink(WS / "outside.csv", INB / "ud_lnk00001.csv")
(WS / "outside.csv").write_text("d,v\n2026-11-01,1\n", encoding="utf-8")
check(raises("BAD_PATH", U.inspect, INB / "ud_lnk00001.csv"), "A3: the file itself a symlink → refused")
check(raises("BAD_PATH", U.inspect, WS / "outside.csv"), "A3: a file outside tmp/inbound/ → refused")
(WS / "ud_out00001.csv").write_text("d,v\n2026-11-01,1\n", encoding="utf-8")
check(raises("BAD_PATH", U.inspect, WS / "ud_out00001.csv"), "A3: an app-shaped name outside tmp/inbound/ → refused")

# ── delete ─────────────────────────────────────────────────────────────────────
U.delete(cc)
check(not (WS / "userdata" / cc).exists(), "delete removes userdata/<id>/")

# ── CLI the way the desktop app calls it ──────────────────────────────────────
PY = sys.executable
cli_ws = WS / "cliws"
(cli_ws / "lib").mkdir(parents=True)
shutil.copy(os.path.join(ROOT, "lib", "userdata.py"), cli_ws / "lib" / "userdata.py")
shutil.copy(os.path.join(ROOT, "lib", "winreplace.py"), cli_ws / "lib" / "winreplace.py")
(cli_ws / "lib" / "__init__.py").write_text("", encoding="utf-8")
code = "import sys; sys.path.insert(0, sys.argv[1]); from lib.userdata import main; sys.exit(main(sys.argv[2:]))"
env_off = {k: v for k, v in os.environ.items() if not k.startswith("BLAVE_")}
env_off["BLAVE_AGENT_LOCAL"] = "1"
env = {**env_off, "BLAVE_USER_DATA": "1"}
r = subprocess.run([PY, "-I", "-c", code, str(cli_ws), "create", "--name", "CLI 測試", "--freq", "daily", "--field", "v:值"],
                   capture_output=True, text=True, env=env_off, cwd=str(WS))
check(r.returncode == 2 and json.loads(r.stdout)["error"] == "NOT_OPEN" and not (cli_ws / "userdata").exists(),
      "CLI without BLAVE_USER_DATA (an app that did not open it): create → exit 2, error NOT_OPEN, nothing written")
r = subprocess.run([PY, "-I", "-c", code, str(cli_ws), "create", "--name", "CLI 測試", "--freq", "daily", "--field", "v:值"],
                   capture_output=True, text=True, env=env, cwd=str(WS))
out = json.loads(r.stdout)
check(r.returncode == 0 and out["ok"] and U.ID_RE.match(out["id"]) and (cli_ws / "userdata" / out["id"]).is_dir(),
      "CLI: python -I -c … create → exit 0, one JSON line, userdata/<id>/ under that workspace")
today = datetime.now(TPE).date().isoformat()
r = subprocess.run([PY, "-I", "-c", code, str(cli_ws), "add", out["id"], "--date", today, "--value", "v=1.5", "--source", "form"],
                   capture_output=True, text=True, env=env)
check(r.returncode == 0 and json.loads(r.stdout)["written"][0]["src"] == "form", "CLI: add from the form path writes src=form")
r = subprocess.run([PY, "-I", "-c", code, str(cli_ws), "add", out["id"], "--date", today, "--value", "v=2"],
                   capture_output=True, text=True, env={**env, "BLAVE_SCHEDULED_RUN": "1"})
check(r.returncode == 2 and json.loads(r.stdout)["error"] == "SCHEDULED", "CLI: scheduled run → exit 2, error SCHEDULED")

shutil.rmtree(WS, ignore_errors=True)
print(f"\n{'all ok' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
