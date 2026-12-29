"""Before a VERSION newer than BASE ships, the api must name the VERSION from which a notice may say to close Blave's part by hand
(openclaw/down_notice.py CLOSE_SELF_FROM). Empty there = that sentence never shows, and nothing else would tell us.

Red when VERSION moved past BASE and the api value is empty, malformed, or newer than VERSION. Fill it with the VERSION 0.2.12 ships
with, in the api checkout beside this one, and ship the api first. A version bumped for a 0.2.10 or 0.2.11 fix does not count: move BASE instead.
No api checkout (not the monorepo layout): SKIP.

Run: python tests/check_api_close_self_from.py      (BLAVE_API_DIR to point at another api)
"""
import ast
import os
import re
import sys

BASE = "2026-12-29"   # 0.2.10 and 0.2.11 (the desktop app alone), the last VERSION without 0.2.12's rule for a close by hand

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def verdict(version, value):
    """None = fine, else what is wrong. value: the api constant; False = the api has no such constant yet."""
    if version <= BASE:
        return None
    if not value:
        return f"VERSION is {version} and the api's CLOSE_SELF_FROM is {'missing' if value is False else 'empty'}: fill it, ship the api, then this"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:-[a-z])?", str(value)):
        return f"CLOSE_SELF_FROM {value!r} is not a VERSION (YYYY-MM-DD, then one letter at most)"
    if not BASE < value <= version:
        return f"CLOSE_SELF_FROM {value} is not between {BASE} and this VERSION {version}"
    return None


assert verdict(BASE, None) is None and verdict("2026-12-31-a", "2026-12-31-a") is None and verdict("2027-01-09-b", "2026-12-31-a") is None and verdict("2026-12-31", "2026-12-31") is None
for bad in (None, False, "", "2026-12-31-aa", "0.2.10", BASE, "2027-02-01-a"):
    assert verdict("2026-12-31-a", bad), bad

API = os.environ.get("BLAVE_API_DIR") or os.path.join(ROOT, "..", "api")
if not os.path.isdir(API):
    print(f"SKIP  no api checkout at {API}")
    sys.exit(0)
path, value = os.path.join(API, "openclaw", "down_notice.py"), False
if os.path.exists(path):
    for n in ast.parse(open(path, encoding="utf-8").read()).body:
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "CLOSE_SELF_FROM" for t in n.targets):
            value = ast.literal_eval(n.value)
wrong = verdict(open(os.path.join(ROOT, "VERSION"), encoding="utf-8").read().strip(), value)
print(f"FAIL  {wrong}" if wrong else f"PASS  api CLOSE_SELF_FROM = {value or 'not set yet, needed once VERSION moves'}")
sys.exit(1 if wrong else 0)
