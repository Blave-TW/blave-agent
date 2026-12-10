"""Every portfolio report from a runtime that knows team_mode carries `team_capable: true`, team mode
on or off. api only lets an owner turn on a team host whose last report says so
(api openclaw/deploy_lock.machine_capable, `CAPABLE_FIELD`, `is True`); without the flag no machine
ever qualifies and the owner sees 409 TEAM_HOST_UPDATE_MACHINE.

Run: cd blave-agent && .venv/bin/python tests/check_team_capable_report.py
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="team-capable-")
WS = os.path.join(BASE, "workspace")
STATE = os.path.join(WS, "state")
os.makedirs(os.path.join(WS, "manager"))
os.makedirs(STATE)
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.path.insert(0, os.path.join(ROOT, "runtime"))

import portfolio_reporter  # noqa: E402
import team_host  # noqa: E402

TEAM_KEYS = ("team_host", "deploy_lock", "team_config_version")
fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


try:
    r = portfolio_reporter.build_report()
    check(r.get("team_capable") is True, f"single-user host: team_capable is True ({r.get('team_capable')!r})")
    check(not any(k in r for k in TEAM_KEYS), "single-user host: no team_host / deploy_lock / team_config_version")

    team_host.cmd_team_mode(STATE, {"on": True, "owner": {"uid": 1, "name": "Wei"}})
    r = portfolio_reporter.build_report()
    check(r.get("team_capable") is True and r.get("team_host") is True,
          "team mode on: team_capable still True next to team_host")

    team_host.cmd_team_mode(STATE, {"on": False})
    r = portfolio_reporter.build_report()
    check(r.get("team_capable") is True and "team_host" not in r, "team mode off again: team_capable stays")
finally:
    shutil.rmtree(BASE, ignore_errors=True)

print("PASS" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
