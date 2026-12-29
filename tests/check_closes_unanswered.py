"""Which of a strategy's closes in a row with no answer the user is told of (lib/portfolio.close_unanswered /
close_answered; designer sinopac-entry-wait-copy §16 A), and what ends a run (manager/reconciler._tw_send, the claim). The second part
runs the four TW brokers' main loops of tests/_flatten_tw_parked_book.py (REAL). No network, no broker."""
import json
import os
import runpy
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = """
import json, os, sys, time
sys.path[:0] = [%r, %r + '/manager']
import lib.portfolio as p, reconciler as rec
T = [1_800_000_000.0]
time.time = lambda: T[0]
def out(symbol='TMF', venue='president', after=175):
    T[0] += after
    row = rec._close_row(symbol, venue, T[0], 0, True)
    return {k: row[k] for k in ('silent', 'streak') if k in row}
def send(answer, venue='president', lots=5):
    def f():
        if isinstance(answer, Exception): raise answer
        return answer
    try: rec._tw_send('TMF', venue, f, lots)
    except Exception: pass
def log(event='halt_cleared', **k):
    T[0] += 1; os.makedirs('state', exist_ok=True)
    open('state/audit.jsonl', 'a').write(json.dumps({'ts': time.strftime('%%Y-%%m-%%dT%%H:%%M:%%S+00:00', time.gmtime(T[0])), 'event': event, **k}) + '\\n')
""" % (ROOT, ROOT)
g = runpy.run_path(os.path.join(ROOT, "tests", "_flatten_tw_parked_book.py"), init_globals={"ONLY": None})
play, check, REAL = g["play"], g["check"], g["REAL"]


def unit(name, code, want, env=None):
    with tempfile.TemporaryDirectory(prefix="closes-") as ws:
        os.makedirs(os.path.join(ws, "manager"))
        r = subprocess.run([sys.executable, "-c", HEAD + "print(json.dumps(" + code + "))"], cwd=ws, capture_output=True, text=True,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "BLAVE_AGENT_WORKSPACE": ws, **(env or {})})
    got = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-600:]
    check(got == want, name, got)


F, TWO = {}, {"streak": 2}
Q = lambda n: {"silent": True, "streak": n}   # noqa: E731
unit("five in a row: the 1st and the 2nd are told", "[out() for i in range(5)]", [F, TWO, Q(3), Q(4), Q(5)])
unit("then one an hour, with the real count", "[(i + 1, r['streak']) for i, r in enumerate([out(after=200) for i in range(60)]) if r and not r.get('silent')]", [[2, 2], [20, 20], [38, 38], [56, 56]])
unit("an hour without one: a 1st again", "[out(), out(), out(after=3600), out()]", [F, TWO, F, TWO])
unit("…a minute less: goes on", "[out(), out(after=3540), out(after=3540)]", [F, TWO, Q(3)])
unit("each symbol and each broker by itself", "[out(), out('MXF'), out(venue='capital'), out(), out('MXF')]", [F, F, F, TWO, TWO])
unit("beside the entries, neither counting the other's", "[out(), p.entry_unanswered('TMF', 'president'), out(), p.entry_unanswered('TMF', 'president'), out()]", [F, F, TWO, {"silent": True}, Q(3)])
for what, answer, ends in (("took", "{'status': 'sent', 'ack': '0000'}", False), ("refused", "(lambda e: setattr(e, 'refused', True) or e)(ValueError('x'))", False),
                           ("filled a part of", "{'status': 'filled', 'ack': '0004', 'fill_qty': 2.0}", True), ("filled", "{'status': 'filled', 'ack': '0004', 'fill_qty': 5.0}", True)):
    unit(f"an entry the broker {what}: the run {'ends' if ends else 'goes on'}", f"[out(), out(), send({answer}, lots=0), out()][3]", F if ends else Q(3))
A2 = {"BLAVE_ACCOUNT": "president__a2"}
for what, code, want, env in (
        ("trading started again since the last notice: a 1st again", "log()", [F, TWO, F, TWO, Q(3)], None),
        ("…for this added account", "log(account='president__a2')", [F, TWO, F, TWO, Q(3)], A2),
        ("…the whole machine's, for an added account", "log()", [F, TWO, F, TWO, Q(3)], A2),
        ("…another account's: goes on", "log(account='president__a3')", [F, TWO, Q(3), Q(4), Q(5)], A2),
        ("…one strategy's: goes on", "log(scope='s1')", [F, TWO, Q(3), Q(4), Q(5)], None),
        ("…paused only: goes on", "log('halt_tripped')", [F, TWO, Q(3), Q(4), Q(5)], None),
        ("…the audit log not readable: goes on", "os.makedirs('state/audit.jsonl')", [F, TWO, Q(3), Q(4), Q(5)], None)):
    unit(what, f"[r for r in (out(), out(), {code}, out(), out(), out()) if r is not None]", want, env)
unit("an account added: a file of its own", "[out(), os.listdir('state/accounts/president__a3')]", [F, ["entries_unanswered.json"]], {"BLAVE_ACCOUNT": "president__a3"})
unit("a file that cannot be written: told each time", "[os.makedirs('state/entries_unanswered.json') and None, out(), out(), out()]", [None, F, F, F])
unit("one the park record could not take, or that waits longer: not counted", "[sorted(rec._close_row('TMF', 'capital', 1, 0, False)) for i in range(3)][2]", ["close_waits", "kind", "reduce_only", "sent_at"])
unit("one filled in part: not counted", "[out(), out(), rec._close_row('TMF', 'president', 1, 2.0, True), out()][2:]",
     [{"kind": "order_unconfirmed", "sent_at": 1, "reduce_only": True, "close_waits": True, "close_waits_short": True, "part_filled": True}, Q(3)])
unit("an entry found filled later: a 1st again; found not filled: goes on",
     "[r for r in (out(), out(), [p._record_order_error('TMF', 'president', 'x', extra={'kind': 'order_unconfirmed', 'entry_waits': True, 'park_id': i}) and None for i in 'ab'] and None, "
     "p.mark_park_released('a', False), out(), p.mark_park_released('b', True), out()) if r is not None]", [F, TWO, Q(3), F])
unit("found filled later: a 1st again; found not filled: goes on",
     "[out(), [p._record_order_error('TMF', 'president', 'x', extra={**rec._close_row('TMF', 'president', 1, 0, True), 'park_id': i}) and None for i in 'ab'], "
     "p.mark_park_released('a', False), out(), p.mark_park_released('b', True), out()][::2][1:] + [out()]", [None, None, TWO])

for venue, what, answer, ends in (
        ("president", "took it", "{'status': 'sent', 'ack': '0000', 'statuscode': '0000', 'fill_qty': 0.0}", True),
        ("president", "canceled it", "{'status': 'sent', 'ack': '0002', 'statuscode': '0002', 'fill_qty': 0.0}", True),
        ("president", "filled it", "{'status': 'filled', 'ack': '0004', 'statuscode': '0004', 'fill_qty': 5.0}", True),
        ("president", "refused it", "(lambda e: setattr(e, 'refused', True) or e)(ValueError('x'))", True),
        ("president", "filled a part", "{'status': 'filled', 'ack': '0004', 'statuscode': '0003', 'fill_qty': 2.0}", True),
        ("president", "said nothing", "{'status': 'sent', 'ack': None, 'fill_qty': 0.0}", False),
        ("president", "answered with an unknown code", "{'status': 'unknown', 'ack': '7777', 'fill_qty': 0.0}", False),
        ("president", "was not reached (the login)", "ValueError('login failed')", False),
        ("capital", "'s component failed", "{'status': 'unknown', 'fill_qty': 0.0, 'error': 'x'}", False),
        ("capital", "took it", "{'status': 'sent', 'fill_qty': 0.0}", True),
        ("sinopac", "filled a part", "{'status': 'filled', 'broker_status': 'PartFilled', 'fill_qty': 2.0}", True),
        ("sinopac", "filled a part and canceled the rest", "{'status': 'filled', 'broker_status': 'Cancelled', 'fill_qty': 2.0}", True),
        ("sinopac", "took it", "{'status': 'sent', 'broker_status': 'Submitted', 'fill_qty': 0.0}", True),
        ("fubon", "gave a number, then the line dropped", "{'status': 'sent', 'broker_status': 'unknown', 'fill_qty': 0.0}", False),
        ("fubon", "took it", "{'status': 'sent', 'broker_status': 'open', 'fill_qty': 0.0}", True)):
    unit(f"{venue} {what}: the run {'ends' if ends else 'goes on'}", f"[out(venue={venue!r}), send({answer}, {venue!r}), out(venue={venue!r})][::2]", [F, F if ends else TWO])

# 5 lots, the strategy out: no close ever answered for 100 minutes; each filled in part, one lot at a time; two not answered, one filled
# in part, two not answered; and two not answered, paused, closed by hand, started, a new position, whose close is not answered
SAID = """
seen, real1 = [], p._record_order_error
def noted(symbol, venue, msg, **k):
    e = k.get("extra") or {}
    if e.get("entry_waits"): return real1(symbol, venue, msg, **k)
    if e.get("kind") == "order_unconfirmed": seen.append([int(T[0] - t0), e.get("streak"), e.get("silent"), e.get("part_filled"), bool(e.get("park_id"))])
    return real1(symbol, venue, msg, **k)
p._record_order_error = noted
"""
HAND = """
from datetime import datetime, timezone
guard._now = lambda: datetime.fromtimestamp(T[0], timezone.utc).isoformat()
def pause(): guard.trip_halt("user request", "web")
def start(goal): T[0] += 1; guard.clear_halt("web"); loop["force"] = True; target[0] = goal
"""
MUTE = {"president": {"status": "unknown", "ack": "STAR", "statuscode": "STAR"}, "capital": {"status": "unknown", "error": "x"}}
PART = {"sinopac": {"status": "filled", "broker_status": "PartFilled"}, "fubon": {"status": "filled", "broker_status": "partial"},
        "president": {"status": "filled", "ack": "0003", "statuscode": "0003"}, "capital": {"status": "filled"}}
for vid in ("sinopac", "capital", "president", "fubon"):
    ws, got = play(vid, REAL + SAID + f"real(400); odd.extend([-5, 0, {MUTE.get(vid)!r}] for i in range(80)); target[0] = 0; real(6000)\nprint(json.dumps([seen, sent, held(), acct()]))", 10)
    ok = isinstance(got, list) and len(got[0]) >= 25 and got[1] == [-5] * len(got[0]) and got[2:] == [5.0, 10.0] and all(r[4] for r in got[0])
    told = [r for r in got[0] if not r[2]] if ok else got
    ok = ok and len(told) == 3 and told[2][0] - told[1][0] >= 3600 and got[0].index(told[1]) == 1 and [r[1] for r in got[0]] == [None, *range(2, len(got[0]) + 1)]
    check(ok, f"{vid}:平倉一直沒有確認:每張各一列,100 分鐘只通知第 1、第 2 張與一小時後那張,第 2 張起都帶第幾張", told)
    ws, got = play(vid, REAL + SAID + f"real(400); odd.extend([-n, 1, {PART[vid]!r}] for n in (5, 4, 3)); target[0] = 0; real(1500)\nprint(json.dumps([seen, sent, held(), acct(), "
                   "__import__('os').path.exists(p._UNANSWERED_PATH)]))", 10)
    check(isinstance(got, list) and [r[1:4] for r in got[0]] == [[None, None, True]] * 3 and got[1:] == [[-5, -4, -3, -2], 0.0, 5.0, False],
          f"{vid}:每次只成交 1 口:不算連續沒有確認,每張都通知、列上說成交了一部分", got)
    m = MUTE.get(vid)
    ws, got = play(vid, REAL + SAID + f"real(400); odd.extend([[-5, 0, {m!r}], [-5, 0, {m!r}], [-5, 2, {PART[vid]!r}], [-3, 0, {m!r}], [-3, 0, {m!r}]]); target[0] = 0; real(2000)\n"
                   "print(json.dumps([seen, sent, held(), acct()]))", 10)
    check(isinstance(got, list) and [r[1:4] for r in got[0]] == [[None] * 3, [2, None, None], [None, None, True], [None] * 3, [2, None, None]] and got[1:] == [[-5, -5, -5, -3, -3, -3], 0.0, 5.0],
          f"{vid}:兩張沒回覆、第 3 張成交 2 口:那張照樣通知,之後沒回覆的從第 1 張算", got)
    ws, got = play(vid, REAL + SAID + HAND + f"real(1000); odd.extend([-5, 0, {m!r}] for i in range(2)); target[0] = 0; real(260); n = len(seen); pause(); real(300)\n"
                   f"late.append((T[0], -5)); real(1200); a = held(); start(5); real(600); b = held(); odd.append([-5, 0, {m!r}]); target[0] = 0; real(100)\nprint(json.dumps([n, seen, sent, a, b]))", 10)
    check(isinstance(got, list) and got[0] == 2 and [r[1:4] for r in got[1]] == [[None] * 3, [2, None, None], [None] * 3] and got[1][2][0] - got[1][1][0] < 3600
          and got[2:] == [[-5, -5, 5, -5], 0.0, 5.0], f"{vid}:兩張沒回覆、暫停後自己平掉、啟動、新倉成交,一小時內新部位的平倉又沒回覆:照第 1 張通知", got)
fails = check.__globals__["fails"]
print("\n" + (f"{fails} FAIL" if fails else "ALL PASS"))
sys.exit(1 if fails else 0)
