"""lib/mc_import.py: MultiCharts workspaces and PowerLanguage source, read-only.

All files here are made up in the layout measured on real ones (sections, quoting, the type byte in front of
IdName, cp950, PLA = UTF-16 XML with base64 source). Pinned: every strategy on a chart is listed; the inputs are
the ones in effect; Data1..N come from DataNumber and a gap is said, not guessed; account values never leave the
file; functions are followed to the end; protected or unknown files are reported, never opened further.

Run: python tests/check_mc_import.py
"""
import base64
import json
import os
import re
import subprocess
import sys
import time
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from lib import mc_import as M  # noqa: E402

fails = 0


def check(ok, what, got=""):
    global fails
    print(("  PASS  " if ok else "  FAIL  ") + what + ("" if ok else f"  → {got}"))
    fails += not ok


def refused(fn, *a):
    try:
        return repr(fn(*a))[:200]
    except M.Refused:
        return None


def sec(name, **kv):
    return f"[Wsp\\{name}]\n" + "".join(f"\t{k} = '{v}'\n" for k, v in kv.items())


def chart(n, signals, data, order=None):
    w = f"Window_{n}\\ChartManager"
    out = sec(f"Window_{n}", Height="1") + sec(f"{w}\\Strategy\\StrategyATPersistHelper", Account="ACCT-9912345", ATOn="1")
    for i, (idname, status, eff) in enumerate(signals):
        b = f"{w}\\Strategy\\SignalObject_{i}"
        out += sec(b, IdName="\x07" + idname, Status=status) + sec(b + "\\SignalHelper", IOGEnabled="1" if idname == "s_Tick" else "0", CurAccount="ACCT-9912345")
        for k, v in eff.items():
            out += sec(f"{b}\\SignalHelper\\CustomInputHelperDT\\Input_{k}", Value="DEFAULT")
            out += sec(f"{b}\\SignalHelper\\InputHelper\\Input_{k}", Value=v, Start2="1,5", Stop2="99", LocalCurrentValue2="2,5")
    for k, sym in enumerate(data):
        num = {} if order and order[k] is None else {"DataNumber": order[k] if order else k}
        out += sec(f"{w}\\Chart_{k}\\Series_0", SeriesType="1", **num)
        out += sec(f"{w}\\Chart_{k}\\Series_0\\DataSeries\\Request", Symbol=sym, Description="台指期 近月", DataFeed="TOUCHANCE", Exchange="TAIFEX", ResolutionName="Minute",
                   ResolutionSizeId="1", SessionsName="Default", TimeZoneName="Local", ChartTypeName="Regular", Category="18" if sym == "MINE" else "0")
    k = len(data)
    out += sec(f"{w}\\Chart_{k}\\Series_0\\ShortTechInfo", IdName="\x01ic_Myc20Diff") + sec(f"{w}\\Chart_{k}\\Series_0\\IndicatorHelper\\InputHelper\\Input_len", Value="20")
    return out


tmp = tempfile.TemporaryDirectory()
T = tmp.name


def put(name, body):
    p = os.path.join(T, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(body)
    return p


print("workspace")
W = put("w/a.wsp", ("\n" + chart(0, [("s_Main_1", "1", {"len": "20", "Position_S": "0"}), ("s_Switch", "1", {})], ["TWF.FITX HOT", "TWF.TB", "TWF.TA"])
                    + chart(1, [("sb_Movb20Avgb20b28Gb29", "0", {"len": "30"}), ("s_Tick", "1", {})], ["TWF.FITX HOT", "MINE"], ["1", "0"])
                    + sec("Window_2\\ChartManager\\Chart_0\\Series_0", DataNumber="0")).encode("cp950"))
charts, enc = M.read_wsp(W)
check(enc == "cp950" and charts[0]["data"][0]["description"] == "台指期 近月", "cp950 text is read", (enc, charts[0]["data"][:1]))
check([[s["id"] for s in c["strategies"]] for c in charts] == [["s_Main_1", "s_Switch"], ["sb_Movb20Avgb20b28Gb29", "s_Tick"], []],
      "every strategy on every chart, the type byte in front of the name taken off")
check(charts[0]["strategies"][0]["inputs"] == {"len": "20", "Position_S": "0"}, "inputs are InputHelper's Value: not the defaults, not the optimisation range", charts[0]["strategies"][0])
check(charts[1]["strategies"][0]["name"] == "Mov Avg (G)" and charts[1]["strategies"][0]["status"] == "0" and charts[1]["strategies"][1]["intrabar"] is True, "encoded name, status as written, per-tick flag")
check([d["symbol"] for d in charts[0]["data"]] == ["TWF.FITX HOT", "TWF.TB", "TWF.TA"] and [d["data"] for d in charts[1]["data"]] == [1, 2]
      and charts[1]["data"][0] == {**charts[1]["data"][0], "symbol": "MINE", "custom_symbol": True}, "Data1..N follow DataNumber, not the order in the file")
check(charts[0]["data_order"] == "ok" and charts[0]["data"][0]["interval"] == "1 Minute", "interval and order")
for label, order in (("a gap", ["0", "2"]), ("a repeat", ["0", "0"]), ("a missing number", ["0", None])):
    c = M.read_wsp(put("x.wsp", chart(0, [("s_A", "1", {})], ["A", "B"], order).encode()))[0][0]
    check(c["data_order"] == "unclear", f"DataNumber with {label}: unclear", c["data"])
r = M.scan([os.path.join(T, "w")])
check("ACCT" not in json.dumps(r) and "ACCT-9912345" in open(W, encoding="cp950").read(), "account values are in the file and never in the output")
check(r["workspaces"][0]["charts_without_strategy"] == 1 and r["symbols"] == ["MINE", "TWF.FITX HOT", "TWF.TA", "TWF.TB"] and "s_Switch" in r["studies"], "scan: symbols once each", r["symbols"])
check(charts[0]["indicators"][0]["name"] == "My Diff" and charts[0]["indicators"][0]["inputs"] == {"len": "20"}, "indicators with their inputs")
check(M.study("sb_Ab a4b40")["name"] and M.study("sbx")["kind"] == "unknown" and M.study("sb_b01b02").get("name_unclear") is True, "a name that does not decode is given as it is, marked")
for label, body in (("not a workspace", b"hello"), ("empty", b""), ("a section twice", (sec("Window_0", A="1") * 2).encode())):
    check(refused(M.read_wsp, put("bad.wsp", body)) is None, f"refused: {label}")
r = M.scan([os.path.join(T, "bad.wsp"), W, os.path.join(T, "nope.wsp")])
check([os.path.basename(u["path"]) for u in r["unread"]] == ["bad.wsp", "nope.wsp"] and len(r["workspaces"]) == 1, "one bad file does not hide the others, and is said", r["unread"])

print("source folder")
SRC = os.path.join(T, "SrcEl")
MAIN = '''{ next bar at 1 stop; f_x } // GVSetNamedInt
Inputs: len(20); Vars: a(0), msg("external: checkday2");
a = Average(Close of data2, len) + CheckDay(Date);
if a > 0 then Buy ("LE") 1 contracts next bar at market;\r\nif a < 0 then Sell next bar at EntryPrice - 50 stop;'''
put("SrcEl/Strategies/s_Main_1.el", MAIN.encode())
put("SrcEl/Functions/f_checkday.elf", b"checkday = iff(d = 1260223, 0, SkipDate(d));")
put("SrcEl/Functions/f_SkipDate.elf", "SkipDate = checkday2(d); // 跳過".encode("cp950"))
put("SrcEl/Functions/f_checkday2.elf", b"[IntrabarOrderGeneration = true] checkday2 = 1;")
put("SrcEl/Functions/f_unused.elf", b"unused = 1;")
put("SrcEl/Strategies/s_Locked.el", b"\x00\x01\x02binary")
OUT = os.path.join(T, "out")
r = M.code(["s_main_1", "s_Gone", "s_Locked", "../../secret"], src=SRC, out_dir=OUT)
got = {s["name"]: s for s in r["studies"]}
check(set(got) == {"Main_1", "Locked", "checkday", "SkipDate", "checkday2"}, "functions are followed to the end, unused ones left out", sorted(got))
check(got["Main_1"]["uses"] == ["stop_order", "market_order", "fixed_quantity", "other_data"], "what the code uses, comments and strings not counted", got["Main_1"]["uses"])
check(got["checkday"]["uses"] == ["fixed_date"] and got["checkday2"]["uses"] == ["intrabar"], "a typed-in date list and per-tick orders inside a function are seen", got["checkday"])
check(r["missing"] == ["s_Gone", "../../secret"] and got["Locked"]["unread"] == "not plain text", "missing and unreadable are named", r["missing"])
check(got["SkipDate"]["encoding"] == "cp950" and "跳過" in open(got["SkipDate"]["read"], encoding="utf-8").read(), "the copy to read is UTF-8")
check(sorted(f.rpartition("-")[0] for f in os.listdir(OUT)) == ["f_SkipDate", "f_checkday", "f_checkday2", "s_Main_1"], "only copies in the output folder", os.listdir(OUT))
check(M.code(["s_A"], src=os.path.join(T, "none"), out_dir=OUT)["source_folder"] is None, "no source folder: said")

print("export file")


def pla(studies, head='<?xml version="1.0" encoding="UTF-16" standalone="yes"?>\r\n', enc="utf-16"):
    return (head + "<Graph>" + "".join(f'<GraphNode><data first="{i}" second="7"/><NodeText>{base64.b64encode(c.encode()).decode()}</NodeText>'
            f'<PasswordState IsProtectedByPassword="{p}" Password="xx=="/></GraphNode>' for i, c, p in studies) + "</Graph>").encode(enc)


P = put("e.pla", pla([("s_A", "Buy next bar at market; x = help1(1);", 0), ("f_help1", "help1 = 1;", 0), ("s_B", "secret code", 1), ("s_C", "// note only\n", 0)]))
r = M.code([], export=P, out_dir=OUT)
got = {s["id"]: s for s in r["studies"]}
check(set(got) == {"s_A", "f_help1", "s_B", "s_C"} and got["s_A"]["calls"] == ["help1"], "no id: everything in the export", sorted(got))
check(got["s_B"].get("unread") == "password" and "secret" not in json.dumps(r), "a password: said, its text is not given")
check("read" in got["s_C"], "source that starts with a slash is source, not a path", got["s_C"])
check(refused(M.read_export, put("d.pla", pla([("s_A", "x", 0)], head='<!DOCTYPE g [<!ENTITY a "b">]>'))) is None, "refused: a DTD")
for label, body in (("not XML", b"plain"), ("a .sef", b"\x01\x02"), ("broken XML", "<Graph><a>".encode("utf-16")), ("no study", "<Graph/>".encode("utf-16"))):
    check(refused(M.read_export, put("d.pla", body)) is None, f"refused: {label}")

print("file names")
twins = {"s_多單": "buy next bar at market;", "s_空單": "sellshort next bar at market;", "s_A+B": "value1 = 1;", "s_A B": "value1 = 2;", "s_" + "x" * 150 + "1": "value1 = 3;", "s_" + "x" * 150 + "2": "value1 = 4;"}
for k, v in twins.items():
    put(f"Twins/Strategies/{k}.el", v.encode())
for how, r in (("folder", M.code(list(twins), src=os.path.join(T, "Twins"), out_dir=OUT)), ("export", M.code([], export=put("twins.pla", pla([(k, v, 0) for k, v in twins.items()])), out_dir=OUT))):
    texts = {s["id"]: open(s["read"], encoding="utf-8").read() for s in r["studies"]}
    check(texts == twins and len({s["read"].lower() for s in r["studies"]}) == len(twins), f"{how}: names that look alike as file names are copied to files of their own", texts)
check("多單" in M.copy_name("s_多單") and "/" not in M.copy_name("s_../../x") and M.copy_name("s_A") == M.copy_name("s_A"), "the file name still says which study it is")
t0 = time.monotonic()
hit = [bool(re.search(dict(M.USES)["other_data"], x)) for x in ("data2", "close of data ( 3 )", "data" + " " * 200000 + "x", "data1", "database2")]
check(hit == [True, True, False, False, False] and time.monotonic() - t0 < 2, "a long run of spaces after data does not stall the read", (hit, time.monotonic() - t0))

print("command line")
cli = lambda *a: subprocess.run([sys.executable, "-m", "lib.mc_import", *a], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
a, b = cli("scan", W), cli("scan", os.path.join(T, "bad.wsp"))
check(a.returncode == 0 and len(json.loads(a.stdout)["workspaces"]) == 1 and b.returncode == 2 and json.loads(b.stdout)["unread"], "JSON on stdout, exit 2 when nothing could be read", a.stderr[-300:])

good, bad_, turned_away = {"id": "s_A", "read": "x"}, {"id": "s_B", "unread": "password"}, {"error": "PermissionError"}
got = [M.outcome("code", {"studies": s, "missing": m}) for s, m in (([good], []), ([good, bad_], []), ([good], ["s_C"]), ([bad_], []), ([], ["s_C"]))]
check(got == ["read", "partial", "partial", "unread", "unread"] and M.outcome("code", turned_away) == "unread", "what one read counts as", got)
got = [M.outcome("scan", {"workspaces": w, "unread": u}) for w, u in (([1], []), ([1], [1]), ([], [1]))] + [M.outcome("find", {"workspaces": []})]
check(got == [None, "partial", "unread", None], "a scan that worked counts as nothing yet, and neither does looking", got)

tmp.cleanup()
print("FAILED" if fails else "ok")
sys.exit(1 if fails else 0)
