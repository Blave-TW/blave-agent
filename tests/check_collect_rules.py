"""references/collect-scripts.md: the example script asks for a stretch of days and runs, and the sentences on when to schedule stay.

The example is cut out of the page and run as written: through lib.collect's gate, then its row checks (two pages carrying
the same day, a day listed before its number is out, a request that failed). Every --cron on the page is one lib.collect takes.

Run: cd blave-agent && .venv/bin/python tests/check_collect_rules.py   (no network)
"""
import os
import re
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import lib.collect as C  # noqa: E402

DOC = open(os.path.join(ROOT, "references", "collect-scripts.md"), encoding="utf-8").read()
DAY = date(2026, 12, 29)
fails = 0


def check(cond, msg, detail=""):
    global fails
    print(("ok   " if cond else "FAIL ") + msg + (f"  -> {detail}" if detail and not cond else ""))
    fails += 0 if cond else 1


code = re.search(r"```python\n(import json.*?)```", DOC, re.S).group(1)
ns = {}
exec(code, ns)


def parse(*texts):
    """The pages, then one request that timed out."""
    return ns["parse"]([{"status": 200, "text": x, "error": None} for x in texts] + [{"status": 0, "text": None, "error": "timed out"}])


def saved(rows):
    try:
        return len(C._valid_rows(rows, ["net_oi"], DAY)[0])
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"


def takes(cron):
    try:
        return bool(C.check_cron(cron))
    except C.CollectError:
        return False


gate = C.gate(code.encode(), ["www.example.gov.tw"], [])
check(not gate, "the example passes the gate", gate)
q = ns["requests"](DAY)
p = q[0]["params"]
check(len(q) == 1 and p.get("end") == "2026-12-29" and p.get("start") == "2026-12-14", "one request asks for the last 15 days, not today only", q)
rows = parse('date,net\n2026-12-28,"-12,345"\n2026-12-25,7\n2026-12-29,-\n', "<html>no data</html>")
check(rows == [{"date": "2026-12-28", "values": {"net_oi": -12345.0}}, {"date": "2026-12-25", "values": {"net_oi": 7.0}}],
      "a day whose number is not out yet is left out, the days before it come back", rows)
twice = saved(parse("2026-12-24,5\n", "2026-12-24,5\n"))
check(twice == 1, "two pages with the same day (a holiday answered with the day before): one row, the run does not fail", twice)

for what, parts in (
        ("never today only; one day per page → the last 5 weekdays at most",
         ("**Never ask for today only**", "one request for the last 15 days", "one request per weekday for the last 5 weekdays, not more",
          "ideally about 10 (one day per page: the 5 weekdays you asked for)", "keep one row per date")),
        ("a day listed before its number is out is skipped, never 0", ("is not a row yet: skip it, never return 0 for it",)),
        ("the source's publication time comes before the schedule: at least 30 minutes after it, and said when not found",
         ("**Look up when the source publishes before choosing the time**", "at least 30 minutes after the time it states",
          "the publication time you scheduled after")),
        ("no stated time → the evening, not right after the close, and the reply says so",
         ("If nothing states a time, choose the evening rather than right after the close, and say in your reply that you could not find it.",)),
        ("looked up with the built-in browser, two pages at most, never curl",
         ("built-in browser (`browser.md`): one search, at most two pages opened", "Those limits are for this lookup only. Never `curl`.")),
        ("no browser this turn: nothing goes online, a try included, and the reason is the one the turn was given; only a blocked search or no stated time carries on",
         ("nothing goes online this turn, `lib.collect try` included (`browser.md` › *Where it exists*)", "stop before `draft`",
          "*No web access (this turn)* in your instructions says why", "send nobody to Settings for a browser that only failed to start",
          "(only a turn without the browser does, see *Where it works*)")),
        ("more than one series fits the request: take the usual one without asking, name it, say what it leaves out",
         ("**The request fits more than one series on the page**", "put it in `--name` and `--what`", "which one it is and what it leaves out")),
        ("the page limit is for that lookup; a blocked search or no stated time does not end the work, nor does an unknown format",
         ("Those limits are for this lookup only.", "A blocked search or no stated time never stops the work", "go on to `draft` and `try`.",
          "write a first version and `try` it**; unless the site is under *Not possible* above, never stop before a try.", "At most two such looks, not counted in the three tries.",
          "(this is one of the two looks above, not one of the three tries)"))):
    missing = [x for x in parts if x not in DOC]
    check(not missing, what, missing)
BROWSER = open(os.path.join(ROOT, "references", "browser.md"), encoding="utf-8").read()
check("**no web this turn, by any route**" in BROWSER and "or it could not start this turn: *No web access (this turn)* in your instructions says which" in BROWSER and "not a script" in BROWSER and "## Where it exists" in BROWSER,
      "browser.md: no browser tools (switched off, or could not start) means no web by any route, a script included")
TURN = open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8").read()
check("## No web access (this turn)" in TURN and "could not be attached this turn" in TURN and "turned the built-in browser off" in TURN,
      "the section the guide points to is still in the turn's instructions, one reason per case")
crons = re.findall(r'--cron "([\d *,/-]+)"', DOC)
check(crons == ["0 9 * * 6,0,1"] and all(takes(c) for c in crons),
      "the weekly schedule on the page is one lib.collect takes, three days in a row", crons)
daily = re.search(r'collect draft <cd> --name "台指期外資未平倉" .*?--domain (\S+) --cron "([^"]+)" --human "([^"]+)"', DOC).groups()
check(daily == ("www.taifex.com.tw", "<M> <H> * * 1-5", "每個交易日 <HH:MM>") and not takes(daily[1])
      and takes(daily[1].replace("<M>", "0").replace("<H>", "18")),
      "the daily example names the site's own page and leaves the hour to be looked up; copied as is, it is refused", daily)
look = re.search(r'`(raise ValueError\([^`]*\))`', DOC).group(1)
peek = f"def requests(today):\n    return []\n\n\ndef parse(responses):\n    {look}\n".encode()
seen = C.run_child("parse", peek, {"responses": [{"status": 200, "text": "first words of the page", "error": None}]})
check(not C.gate(peek, [], []) and "first words of the page" in str(seen.get("err")), "the line that shows what came back passes the gate and shows it", seen)
rows_look = re.search(r'`(raise ValueError\(str\([^`]*\))`', DOC).group(1)
page = "<tr><td rowspan=2>小計</td><td>自營商</td><td>1</td></tr><tr><td>外資</td><td>2</td></tr>"
peek = ("from html.parser import HTMLParser\n\n\ndef requests(today):\n    return []\n\n\ndef parse(responses):\n    table = []\n    p = HTMLParser()\n"
        "    p.handle_starttag = lambda tag, attrs: table.append([]) if tag == 'tr' else None\n    p.handle_data = lambda s: table[-1].append(s)\n"
        f"    p.feed(responses[0]['text'])\n    {rows_look}\n").encode()
seen = C.run_child("parse", peek, {"responses": [{"status": 200, "text": page, "error": None}]})
check(not C.gate(peek, [], []) and "(2, ['外資', '2'])" in str(seen.get("err")), "the line that shows the rows it built passes the gate and shows a shorter row", seen)
print(f"\n{'PASS' if not fails else f'FAIL ({fails})'}")
sys.exit(1 if fails else 0)
