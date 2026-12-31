"""Bitunix 的電腦版連接入口:閘門(lib/venue_traits.py bitunix 列的 verified_modes)開著時連接框兩個視角都列、
送得出去、daemon 只在 trusted 那條路收;關著時每一層都看不到。runtime 那半(local_daemon 放行、_LOCAL_KEY_CHECKS)
在 tests/check_bitunix_lib.py。

  ① 四份閘門同值:lib/venue_traits.py、runtime/venue_traits.py、shell/cloudcmd.js、shell/renderer/trade.js
  ② 外殼(node):開著 → 兩個視角都列、兩格(沒有 passphrase)、送出 BITUNIX_* 一對、daemon trusted 收、renderer 不收;
     關著 → 不列、connectSecrets 不收、daemon 不收;解除綁定的名字一直拿得掉
  ③ 外殼與 runtime 開了、這台 workspace 的 lib 還關著(舊 workspace)→ lib 不簽章、不連網、不寫,外殼對到 NO_CHECK(叫人先更新)
  ④ 雲端視角:api /cloud/state 的 config_supports_bitunix／bitget 不是 true → 連接框講先更新、不送

不連網(socket.connect 換成會拋錯的),金鑰全是 not-a-real-*。
跑法:cd blave-agent && .venv/bin/python tests/check_bitunix_surfaces.py
"""
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="bitunix-surfaces-")
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "manager"))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["BLAVE_AGENT_LOCAL"] = "1"
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
os.chdir(WS)

wire = []


def _no_net(self, *a, **k):
    wire.append(a)
    raise OSError("network is off in this test")


socket.socket.connect = _no_net

import command_listener as cl  # noqa: E402

with open(os.path.join(WS, "manager", "portfolio_config.json"), "w") as f:
    f.write("{}")
cl._sync_strategy_crons = lambda names: None

fails = 0


def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg)
    fails += 0 if cond else 1


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def node(js, *args):
    r = subprocess.run(["node", "-e", js, *args], capture_output=True, text=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError(r.stderr[-800:])
    return json.loads(r.stdout)


SHELL = os.path.join(ROOT, "shell")
TRADE = open(os.path.join(SHELL, "renderer", "trade.js"), encoding="utf-8").read()
CONST_RE = r"^const BITUNIX_VERIFIED_MODES = (\[[^\]\n]*\]);$"

# ── ① 四份同值 ──
lib_modes = list(load("lib/venue_traits.py", "lib_vt").verified_modes("bitunix"))
rt_modes = list(load("runtime/venue_traits.py", "rt_vt").verified_modes("bitunix"))
cc_modes = node("process.stdout.write(JSON.stringify(require(process.argv[1]).BITUNIX_VERIFIED_MODES))",
                os.path.join(SHELL, "cloudcmd.js"))
m = re.search(CONST_RE, TRADE, re.M)
tr_modes = json.loads(m.group(1)) if m else None
check(lib_modes == rt_modes == cc_modes == tr_modes,
      f"① 閘門四份同值 lib={lib_modes} runtime={rt_modes} cloudcmd={cc_modes} trade.js={tr_modes}")

# ── ② 外殼 ──
SHELL_JS = r"""
const fs = require("fs"), path = require("path");
const [shellDir, closedArg] = process.argv.slice(1), closed = closedArg === "1";
const CC = require(path.join(shellDir, "cloudcmd.js"));
if (closed) CC.BITUNIX_VERIFIED_MODES.splice(0);   // daemon 載入前就改:它在載入時決定 trusted
const { argsOk } = require(path.join(shellDir, "daemon.js"));
let src = fs.readFileSync(path.join(shellDir, "renderer", "trade.js"), "utf8");
if (closed) src = src.replace(/^const BITUNIX_VERIFIED_MODES = \[[^\]\n]*\];$/m, "const BITUNIX_VERIFIED_MODES = [];");
const cut = (n) => { const i = src.indexOf("function " + n + "("); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error(n); };
const t = (k) => k, TR_BAGS = { cloud: { st: null } };
eval(src.slice(src.indexOf("const PAPER = "), src.indexOf("\nfunction trEl(")).replace(/^const /gm, "var "));
eval(cut("trEnvNames"));
eval(cut("trVenueLabel"));
const K = "not-a-real-key-bitunix", S = "not-a-real-secret-bitunix";
const pair = { BITUNIX_API_KEY: K, BITUNIX_SECRET_KEY: S };
const reasons = JSON.parse(process.argv[3] || "{}");
process.stdout.write(JSON.stringify({
  local: cxVenuesFor("local"), cloud: cxVenuesFor("cloud"),
  built: CC.connectSecrets({ venue: "bitunix", apiKey: K, secret: S }, () => false, 1),
  half: CC.connectSecrets({ venue: "bitunix", apiKey: K }, () => false, 1),
  trusted: argsOk("credentials", { env: pair }, true), renderer: argsOk("credentials", { env: pair }),
  remove: argsOk("credentials_remove", { env: CC.venueEnvNames("bitunix") }),
  removeNames: CC.venueEnvNames("bitunix"), trEnv: trEnvNames("bitunix"),
  pass: !!(CX_VENUES.bitunix && CX_VENUES.bitunix.pass), label: trVenueLabel("bitunix"),
  bind: Object.fromEntries(Object.entries(reasons).map(([k, v]) => [k, CC.interpretVenueBind({ ok: false, error: v }, {})])),
}));
"""
PAIR = ["BITUNIX_API_KEY", "BITUNIX_SECRET_KEY"]


def shell_view(closed, reasons=None):
    return node(SHELL_JS, SHELL, "1" if closed else "0", json.dumps(reasons or {}))


o = shell_view(False)
check("bitunix" in o["local"] and "bitunix" in o["cloud"] and o["label"] == "Bitunix" and not o["pass"],
      "② 開著:兩個視角都列 Bitunix、兩格、沒有 passphrase")
check(o["built"] == {"venue": "bitunix", "secrets": {"BITUNIX_API_KEY": "not-a-real-key-bitunix",
                                                      "BITUNIX_SECRET_KEY": "not-a-real-secret-bitunix"}}
      and o["half"] == {"error": "INCOMPLETE_PAIR"}, "② 開著:送出 BITUNIX_* 一對;只填一格 = 沒填齊")
check(o["trusted"] is True and o["renderer"] is False, "② 開著:daemon 只在 trusted 那條路收")
check(o["removeNames"] == PAIR and o["trEnv"] == PAIR and o["remove"] is True,
      "② 解除綁定:BITUNIX_* 一對拿得掉(主行程與 renderer 同一組名字,= 網頁 CX_VENUES 鎖死的 env 名)")

c = shell_view(True)
check("bitunix" not in c["local"] and "bitunix" not in c["cloud"], "② 關著:連接框兩個視角都不列 Bitunix")
check(c["built"] == {"error": "BAD_ARGS"}, "② 關著:connectSecrets(bitunix)→ BAD_ARGS")
check(c["trusted"] is False and c["renderer"] is False, "② 關著:daemon trusted / renderer 兩條路都不收")
check(c["remove"] is True and c["label"] == "Bitunix", "② 關著:解除綁定照給、顯示名照舊(已綁的機器)")

# ── ③ 外殼與 runtime 開了、workspace 的 lib 還關著 ──
ENV_PATH = os.path.join(WS, ".env")
cl.LOCAL_OPEN_VENUES = frozenset(cl.LOCAL_OPEN_VENUES | {"BITUNIX"})
import lib.account_bitunix as au  # noqa: E402

au.VERIFIED_MODES = frozenset()
wire.clear()
try:
    cl._cmd_credentials({"env": dict(zip(PAIR, ["not-a-real-key-bitunix", "not-a-real-secret-bitunix"]))})
    r = None
except ValueError as e:
    r = str(e)
check(r is not None and r.startswith("REJECTED: bitunix did not accept this key") and not os.path.exists(ENV_PATH)
      and not wire, f"③ lib 還關著:不簽章、不連網、不寫 .env:{r}")
stale = shell_view(False, {"stale": "ValueError: " + (r or "")})["bind"]["stale"]
check(stale == {"ok": False, "code": "NO_CHECK", "detail": {}},
      "③ 那一句到外殼 = NO_CHECK(畫面叫人先更新,不是「Bitunix 拒絕這把金鑰」)")

# ── ④ 雲端視角:主機的 lib 太舊(api /cloud/state config_supports_<id> 不是 true)就不送 ──
CLOUD_JS = r"""
const fs = require("fs"), path = require("path");
const shellDir = process.argv[1];
const CH = require(path.join(shellDir, "cloud.js"));
const shaped = (extra) => CH.interpret({ status: 200, body: Object.assign({ machine: { state: "running" } }, extra) });
const src = fs.readFileSync(path.join(shellDir, "renderer", "trade.js"), "utf8");
const TR_BAGS = { cloud: { st: null } };
eval([/const CX_CLOUD_CFG_GATED = [^\n]*\n/, /const cxCloudBehind = [^\n]*\n/].map((r) => r.exec(src)[0].replace(/^const /, "var ")).join(""));
const at = (cfg) => { TR_BAGS.cloud.st = cfg === undefined ? null : { cloud: cfg }; return ["bitunix", "bitget", "okx"].map(cxCloudBehind); };
const on = shaped({ config_supports_bitunix: true, config_supports_bitget: true }), old = shaped({ config_supports_bitunix: false }), none = shaped({});
process.stdout.write(JSON.stringify({
  fwd: [on.config_supports_bitunix, on.config_supports_bitget, old.config_supports_bitunix, none.config_supports_bitunix, none.config_supports_bitget],
  on: at(on), old: at(old), none: at(none), nost: at(undefined),
  guard: /ENV\.cur === "cloud" && \(CXF\.kc \|\| !cxCloudBehind\(CXF\.venue\)\)\) return cxConnectCloud\(\);/.test(src),
}));
"""
w = node(CLOUD_JS, SHELL)
check(w["fwd"] == [True, True, False, False, False], f"④ cloud.js 照 /cloud/state 轉 config_supports_bitunix／bitget,只認 true:{w['fwd']}")
check(w["on"] == [False, False, False] and w["old"] == [True, True, False] and w["none"] == [True, True, False]
      and w["nost"] == [True, True, False], f"④ 雲端主機 lib 太舊或沒回報 → Bitunix／Bitget 落後、其他家不受影響:{w}")
check(w["guard"], "④ 落後時 cxConnect 不送雲端連接(Enter 也不送)")

print("all passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
