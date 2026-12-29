"""Which of the entries a TW broker did not answer the user is told of (lib/portfolio.entry_unanswered / entry_answered;
designer sinopac-entry-wait-copy §9.2), and what ends a run (manager/reconciler._tw_send). No network, no broker.

Run: cd blave-agent && .venv/bin/python tests/check_entries_unanswered.py
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = """
import json, os, sys, time
sys.path[:0] = [%r, %r + '/manager']
import lib.portfolio as p, reconciler as rec
from lib import venue_traits
T = [1_800_000_000.0]
time.time = lambda: T[0]
def out(symbol='TMF', venue='president', after=960):
    T[0] += after
    return p.entry_unanswered(symbol, venue)
def send(answer):
    def f():
        if isinstance(answer, Exception): raise answer
        return answer
    try: rec._tw_send('TMF', 'president', f)
    except Exception: pass
DAY = 86400
""" % (ROOT, ROOT)
fails = 0


def check(name, code, want, env=None):
    global fails
    with tempfile.TemporaryDirectory(prefix="unanswered-") as ws:
        os.makedirs(os.path.join(ws, "manager"))
        r = subprocess.run([sys.executable, "-c", HEAD + "print(json.dumps(" + code + "))"], cwd=ws, capture_output=True, text=True,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "BLAVE_AGENT_WORKSPACE": ws, **(env or {})})
        got = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else r.stderr[-600:]
    print(("ok   " if got == want else "FAIL ") + name + ("" if got == want else f"  {got}"))
    fails += got != want


F, Q = {}, {"silent": True}
check("five in a row: the 1st and the 3rd are told", "[out() for i in range(5)]", [F, Q, {"streak": 3}, Q, Q])
check("then one in 24 hours, with the real count", "[out() for i in range(100)][91:94]", [Q, {"streak": 93}, Q])
check("the 2nd 24 hours after the 1st is a 1st again", "[out(), out(after=DAY), out(), out()]", [F, F, Q, {"streak": 3}])
check("…a minute less: the 2nd", "[out(), out(after=DAY - 60)]", [F, Q])
check("each symbol and each broker by itself", "[out(), out('MXF'), out(venue='capital'), out(), out('MXF')]", [F, F, F, Q, Q])
check("a restart goes on where it was", "[out(), out(), sorted(json.load(open('state/entries_unanswered.json')).items())]",
      [F, Q, [["president:TMF", {"n": 2, "told": 1_800_000_960.0}]]])
check("an account added: a file of its own", "[out(), os.listdir('state/accounts/president__a3')]", [F, ["entries_unanswered.json"]], {"BLAVE_ACCOUNT": "president__a3"})
check("the broker unbound since: a 1st again", "[out(), json.dump({'venue_reset': {'president': '2999-01-01T00:00:00'}}, open('manager/ledger_seed.json', 'w')), out()][::2]", [F, F])
check("a file that is not what this writes: told, and a fresh run", "[os.makedirs('state'), open('state/entries_unanswered.json', 'w').write('[3') and None, out(), out()][1:]", [None, F, Q])
check("a file that cannot be written: told each time", "[os.makedirs('state/entries_unanswered.json') and None, out(), out()]", [None, F, F])

REFUSED = "[out(), send(%s), out()][::2]"
for what, answer, ends in (
        ("took it", "{'status': 'sent', 'ack': '0000', 'fill_qty': 0.0}", True),
        ("canceled it", "{'status': 'sent', 'ack': '0002', 'statuscode': '0002', 'fill_qty': 0.0}", True),
        ("filled it", "{'status': 'filled', 'ack': '0004', 'fill_qty': 2.0}", True),
        ("refused it", "(lambda e: setattr(e, 'refused', True) or e)(ValueError('x'))", True),
        ("said the market is shut", "(lambda e: setattr(e, 'from_broker', True) or e)(ValueError('x'))", True),
        ("said nothing", "{'status': 'sent', 'ack': None, 'fill_qty': 0.0}", False),
        ("answered with an unknown code", "{'status': 'unknown', 'ack': '7777', 'fill_qty': 0.0}", False),
        ("was not reached (the login)", "ValueError('login failed')", False)):
    check(f"the broker {what}: the run {'ends' if ends else 'goes on'}", REFUSED % answer, [F, F if ends else Q])

print(f"\n{fails} failure(s)")
raise SystemExit(1 if fails else 0)
