"""The compare box's guide on the desktop (canon strategy-versions §4 › 導讀, §9 比較端點的 `guide`) — no network.

The desktop's local compare runs shell/version_guide.py in the main process; the web's compare runs the
api's copy (api/openclaw/version_guide.py). Both must split the same two versions the same way.

  1. shell/version_guide.py, run exactly the way main.js versionGuide runs it (`python -I -c <file>`,
     stdin {dir, a, b}, the v<N>.json files on disk), returns what tests/fixtures/version_guide_cases.json
     pins — the same fixture the api's tests/check_version_guide.py checks its copy against
  2. the module and the fixture are byte-identical to the api's (when ../api or BLAVE_API_DIR is there)
  3. which changed line each item owns matches the reference, lib/strategy.py _changes / _claim — every
     fixture group the lib's own write_guide checks would accept

Run: cd blave-agent && .venv/bin/python tests/check_version_guide_parity.py
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "shell"))

import lib.strategy as ref  # noqa: E402
import version_guide as G  # noqa: E402

MOD = os.path.join(ROOT, "shell", "version_guide.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "version_guide_cases.json")
fails = 0


def check(cond, msg, extra=""):
    global fails
    print(("  PASS  " if cond else "  FAIL  ") + msg + (("  — " + extra) if extra and not cond else ""))
    fails += (not cond)


cases = json.load(open(FIX, encoding="utf-8"))["cases"]
src = open(MOD, encoding="utf-8").read()

print("1. the desktop's run of shell/version_guide.py")
for c in cases:
    if c.get("limits"):   # caps shrunk to fixture size: run in-process with the module's constants swapped
        saved = {k: getattr(G, k) for k in c["limits"]}
        for k, x in c["limits"].items():
            setattr(G, k, x)
        try:
            got = G.build(lambda n: c["versions"].get(str(n)), c["a"], c["b"])
        finally:
            for k, x in saved.items():
                setattr(G, k, x)
        check(got == c["guide"], c["name"] + "(limits)", json.dumps(got)[:300])
        continue
    d = tempfile.mkdtemp(prefix="vguide-")
    for n, blob in c["versions"].items():
        with open(os.path.join(d, f"v{n}.json"), "w", encoding="utf-8") as f:
            json.dump(blob, f, ensure_ascii=False)
    p = subprocess.run([sys.executable, "-I", "-c", src], input=json.dumps({"dir": d, "a": c["a"], "b": c["b"]}).encode(),
                       capture_output=True, timeout=60)
    out = json.loads(p.stdout) if p.returncode == 0 else None
    check(out is not None and out["guide"] == c["guide"], c["name"], (p.stderr or b"").decode()[-300:] or json.dumps(out)[:300])
    check(p.stdout.isascii(), c["name"] + ":stdout is ASCII (a Windows console encoding cannot garble it)")
check(any(c["guide"] and len(c["guide"]["groups"]) > 1 for c in cases) and any(c["guide"] is None for c in cases),
      "the fixture covers a walk across versions and a null guide")

print("2. same bytes as the api's copy")
api = os.environ.get("BLAVE_API_DIR") or os.path.join(ROOT, "..", "api")
twin_mod, twin_fix = os.path.join(api, "openclaw", "version_guide.py"), os.path.join(api, "tests", "fixtures", "version_guide_cases.json")
if os.path.exists(twin_mod) and os.path.exists(twin_fix):
    check(open(twin_mod, "rb").read() == open(MOD, "rb").read(), "shell/version_guide.py == api openclaw/version_guide.py")
    check(open(twin_fix, "rb").read() == open(FIX, "rb").read(), "fixture == api tests/fixtures/version_guide_cases.json")
else:
    print("  SKIP  byte-identity with api (needs ../api or BLAVE_API_DIR)")

print("3. line ownership matches lib/strategy.py _changes / _claim")
compared = 0
for c in cases:
    for n, blob in c["versions"].items():
        base = blob.get("base")
        prev = c["versions"].get(str(base)) if isinstance(base, int) and not isinstance(base, bool) else None
        if not prev or not isinstance(blob.get("guide"), list):
            continue
        old, new = prev["code"], blob["code"]
        try:
            lib_items = ref._guide_items(blob["guide"], len(new.splitlines()), len(old.splitlines()))
        except ValueError:
            continue   # write_guide would have refused it; the api / desktop copy has its own cases for that
        lib_per, lib_rest = ref._claim(ref._changes(old, new), lib_items)
        a, b = old.splitlines(), new.splitlines()
        ops = G.difflib.SequenceMatcher(None, a, b).get_opcodes()
        per, rest = G._claim(ops, G._meta_lines(old), G._meta_lines(new), G._items(blob["guide"], len(b), len(a)))
        check(per == lib_per and rest == lib_rest, f"{c['name']} v{n}", f"{per} {rest} vs {lib_per} {lib_rest}")
        compared += 1
check(compared >= 8, f"compared {compared} groups against the reference")

print()
print("FAIL" if fails else "ALL PASS")
sys.exit(1 if fails else 0)
