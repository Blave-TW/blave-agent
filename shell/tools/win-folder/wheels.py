"""Every package the app and the 富邦 connect step install on 64-bit Windows, as wheels, at the app's own pins:
wheels.py <agent folder> <out folder> <pip-wheel folder>. Resolved by the bundled pip with Windows' own markers (pip's
--platform changes the wheel tags only), each file checked against the SHA256 PyPI publishes."""
import ast
import glob
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile

AS_WINDOWS = '''
import sys
sys.path.insert(0, sys.argv.pop(1))
full = sys.argv.pop(1)
from pip._vendor.packaging import markers
real = markers.default_environment
def windows():
    return dict(real(), os_name="nt", sys_platform="win32", platform_system="Windows", platform_machine="AMD64",
                platform_release="10", platform_version="10.0.26100", python_version="3.12", python_full_version=full)
markers.default_environment = windows
if markers.Marker("sys_platform == 'win32'").evaluate() is not True:
    sys.exit("markers are not Windows'")
from pip._internal.cli.main import main
sys.exit(main(sys.argv[1:]))
'''


def js(src, name):
    m = re.search(r"^const %s = \[(.*?)^\];" % name, src, re.S | re.M)
    out = re.findall(r'"([^"]+)"', re.sub(r"^\s*//.*$", "", m.group(1), flags=re.M))
    bad = [x for x in out if not re.fullmatch(r"[A-Za-z0-9._-]+==[0-9A-Za-z.+!-]+", x)]
    if bad:
        sys.exit(f"{name}: {bad}")
    return out


def main(agent, out, pipdir):
    with open(os.path.join(agent, "shell", "main.js"), encoding="utf-8") as f:
        src = f.read()
    sdk = re.search(r'^const AGENT_SDK = "([^"]+)";', src, re.M).group(1)
    pins = [sdk, *re.search(r"^const SDK_PINS = `\$\{AGENT_SDK\} ([^`]+)`;", src, re.M).group(1).split()] + js(src, "WORKSPACE_DEPS")
    with open(os.path.join(agent, "runtime", "fubon_connect.py"), encoding="utf-8") as f:
        pins += [f"{k}=={v}" for k, v in ast.literal_eval(re.search(r"^PINS = (\{.*?\})", f.read(), re.S | re.M).group(1)).items()]
    whl, = glob.glob(os.path.join(pipdir, "pip-*.whl"))
    with tempfile.TemporaryDirectory() as t:
        for name, rows in (("pins", pins), ("lock", js(src, "WORKSPACE_LOCK"))):
            with open(os.path.join(t, name), "w") as f:
                f.write("\n".join(rows) + "\n")
        rep = os.path.join(t, "report.json")
        base = ["--isolated", "--disable-pip-version-check"]
        tags = ["--only-binary=:all:", "--platform", "win_amd64", "--python-version", "3.12", "--implementation", "cp",
                "--abi", "cp312", "--abi", "abi3", "--abi", "none"]
        run = lambda *a: subprocess.run([sys.executable, "-I", "-c", AS_WINDOWS, whl, "%d.%d.%d" % sys.version_info[:3], *a], check=True)
        run(*base, "download", "-q", *tags, "-d", out, "-r", os.path.join(t, "pins"), "-c", os.path.join(t, "lock"))
        # from the folder alone, as that computer will: complete, or it stops here
        run(*base, "install", "-q", "--dry-run", "--ignore-installed", "--target", os.path.join(t, "x"), *tags, "--no-index",
            "--find-links", out, "--report", rep, "-r", os.path.join(t, "pins"), "-c", os.path.join(t, "lock"))
        with open(rep) as f:
            used = {urllib.parse.unquote(x["download_info"]["url"].rsplit("/", 1)[1]) for x in json.load(f)["install"]}
    have = set(os.listdir(out))
    if used != have:
        sys.exit(f"left over or missing: {sorted(used ^ have)}")
    with zipfile.ZipFile(whl) as z:   # the bundled Python has no certificate list of its own
        tls = ssl.create_default_context(cadata=z.read("pip/_vendor/certifi/cacert.pem").decode())
    for n in sorted(have):   # PyPI's own hash of that very file
        name, ver = n.split("-")[:2]
        with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{ver}/json", timeout=60, context=tls) as r:
            want = {u["filename"]: u["digests"]["sha256"] for u in json.load(r)["urls"]}
        with open(os.path.join(out, n), "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != want.get(n):
                sys.exit(f"{n}: not PyPI's file")
    print(f"   {len(have)} wheels, {sum(os.path.getsize(os.path.join(out, n)) for n in have) // 2 ** 20} MB")


if __name__ == "__main__":
    main(*sys.argv[1:])
