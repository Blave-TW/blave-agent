"""CoinW 的電腦版連接入口:閘門(lib/venue_traits.py coinw 列的 verified_modes)開著時連接框兩個視角都列、
送得出去、daemon 只在 trusted 那條路收;關著時每一層都看不到。開與關在這支自己裝。

  ① 四份閘門同值:lib/venue_traits.py、runtime/venue_traits.py、shell/cloudcmd.js、shell/renderer/trade.js;
     runtime 那半(local_daemon 放行、_LOCAL_KEY_CHECKS、_ACCOUNT_VENUES)跟著同一格
  ② 外殼(node):開著 → 兩個視角都列、兩格(沒有 passphrase)、送出 COINW_* 一對、daemon trusted 收、renderer 不收;
     關著 → 不列、connectSecrets 不收、daemon 不收;解除綁定的名字一直拿得掉
  ③ 外殼與 runtime 開了、這台 workspace 的 lib 還關著(舊 workspace)→ lib 不簽章、不連網、不寫,外殼對到 NO_CHECK(叫人先更新)
  ③b 第一次綁定時讀一次帳戶,也問保證金模式與倉位模式:分倉、沒驗過的保證金模式 → 不寫,原因到得了畫面;
     已經連著、只換金鑰的照寫(沒有新金鑰就平不掉那裡的部位);加一個帳戶照第一次綁定問
  ④ 雲端視角:api /cloud/state 的 config_supports_coinw／bitget 不是 true → 連接框講先更新、不送

不連網(socket.connect 換成會拋錯的;③b 走 tests/coinw_fake.py),金鑰全是 not-a-real-*。
跑法:cd blave-agent && .venv/bin/python tests/check_coinw_surfaces.py
"""
import ast
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = tempfile.mkdtemp(prefix="coinw-surfaces-")
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "manager"))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["BLAVE_AGENT_LOCAL"] = "1"
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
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
CONST_RE = r"^const COINW_VERIFIED_MODES = (\[[^\]\n]*\]);$"

# ── ① 四份同值 ──
lib_modes = list(load("lib/venue_traits.py", "lib_vt").verified_modes("coinw"))
rt_modes = list(load("runtime/venue_traits.py", "rt_vt").verified_modes("coinw"))
cc_modes = node("process.stdout.write(JSON.stringify(require(process.argv[1]).COINW_VERIFIED_MODES))",
                os.path.join(SHELL, "cloudcmd.js"))
m = re.search(CONST_RE, TRADE, re.M)
tr_modes = json.loads(m.group(1)) if m else None
check(lib_modes == rt_modes == cc_modes == tr_modes,
      f"① 閘門四份同值 lib={lib_modes} runtime={rt_modes} cloudcmd={cc_modes} trade.js={tr_modes}")

OPEN = bool(lib_modes)   # what this tree ships
judged = {ast.unparse(n.targets[0]): n.value.value for n in ast.parse(open(os.path.join(ROOT, "lib", "order_coinw.py"), encoding="utf-8").read()).body
          if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)}
check(judged["JUDGE_NOT_FILLED"] is True or not (lib_modes or rt_modes or cc_modes or tr_modes),
      "① 閘門開著時,沒回應的平倉要能自己判定(lib/order_coinw.JUDGE_NOT_FILLED):不然每一張都停住等用戶核對")
listed = [bool(re.search(p, TRADE, re.M)) for p in (r"^  coinw: \{ label: \"CoinW\", env: \"COINW\", ccy: \"USDT\", modes: COINW_VERIFIED_MODES",
                                                    r'^const CX_LOCAL_REAL = \[[^\]]*"coinw"', r'^const CX_TILE_ORDER = \[[^\]]*"coinw"')]
listed.append(node("process.stdout.write(JSON.stringify('coinw' in require(process.argv[1]).CONNECT_VENUES))",
                   os.path.join(SHELL, "cloudcmd.js")))
check(listed == [OPEN] * 4, f"① 連接框的四張表跟閘門同一顆 commit 進出:{listed}")
from lib import venue as chat_venue  # noqa: E402

check(("coinw" in chat_venue.VENUES) == OPEN and ("coinw" in chat_venue._ELSEWHERE) != OPEN, "① 對話綁定跟著同一格")
src = open(os.path.join(ROOT, "runtime", "local_daemon.py"), encoding="utf-8").read()
stmt = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Assign) and len(n.targets) == 1
            and ast.unparse(n.targets[0]) == "cl.LOCAL_OPEN_VENUES")


def open_list(modes):
    stub = types.SimpleNamespace(LOCAL_OPEN_VENUES=frozenset({"PAPER"}), venue_traits=types.SimpleNamespace(
        SINOPAC="sinopac", FUBON="fubon", verified_modes=lambda v: tuple(modes) if v == "coinw" else (), readable=lambda v: False))
    exec(ast.get_source_segment(src, stmt), {"cl": stub})
    return stub.LOCAL_OPEN_VENUES


check("COINW" not in open_list(()) and "COINW" in open_list(("cross",)), "① local_daemon:關著不放行、開一種就放行")
check(cl._LOCAL_KEY_CHECKS.get("COINW") == ("COINW_API_KEY", "COINW_SECRET_KEY") and "coinw" in cl._ACCOUNT_VENUES
      and cl._VENUE_NAMES.get("coinw") == "CoinW", "① command_listener:綁定前讀帳戶、加得了第二個帳戶、顯示名")

# ── ② 外殼 ──
SHELL_JS = r"""
const fs = require("fs"), path = require("path");
const [shellDir, closedArg] = process.argv.slice(1), closed = closedArg === "1";
const CC = require(path.join(shellDir, "cloudcmd.js"));
CC.COINW_VERIFIED_MODES.splice(0, 9, ...(closed ? [] : ["cross", "isolated"]));   // daemon 載入前就改:它在載入時決定 trusted
const { argsOk } = require(path.join(shellDir, "daemon.js"));
let src = fs.readFileSync(path.join(shellDir, "renderer", "trade.js"), "utf8");
src = src.replace(/^const COINW_VERIFIED_MODES = \[[^\]\n]*\];$/m, `const COINW_VERIFIED_MODES = ${closed ? "[]" : '["cross", "isolated"]'};`);
const cut = (n) => { const i = src.indexOf("function " + n + "("); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error(n); };
const t = (k) => k, TR_BAGS = { cloud: { st: null } };
eval(src.slice(src.indexOf("const PAPER = "), src.indexOf("\nfunction trEl(")).replace(/^const /gm, "var "));
eval(cut("trEnvNames"));
eval(cut("trVenueLabel"));
const K = "not-a-real-key-coinw", S = "not-a-real-secret-coinw";
const pair = { COINW_API_KEY: K, COINW_SECRET_KEY: S };
const reasons = JSON.parse(process.argv[3] || "{}");
process.stdout.write(JSON.stringify({
  local: cxVenuesFor("local"), cloud: cxVenuesFor("cloud"),
  built: CC.connectSecrets({ venue: "coinw", apiKey: K, secret: S }, () => false, 1),
  half: CC.connectSecrets({ venue: "coinw", apiKey: K }, () => false, 1),
  trusted: argsOk("credentials", { env: pair }, true), renderer: argsOk("credentials", { env: pair }),
  remove: argsOk("credentials_remove", { env: Object.keys(pair) }),
  removeNames: CC.venueEnvNames("coinw"), trEnv: trEnvNames("coinw"),
  pass: !!(CX_VENUES.coinw && CX_VENUES.coinw.pass), label: trVenueLabel("coinw"),
  bind: Object.fromEntries(Object.entries(reasons).map(([k, v]) => [k, CC.interpretVenueBind({ ok: false, error: v }, {})])),
}));
"""
PAIR = ["COINW_API_KEY", "COINW_SECRET_KEY"]


def shell_view(closed, reasons=None):
    return node(SHELL_JS, SHELL, "1" if closed else "0", json.dumps(reasons or {}))


if OPEN:   # the rows are in the tree only then
    o = shell_view(False)
    check("coinw" in o["local"] and "coinw" in o["cloud"] and o["label"] == "CoinW" and not o["pass"],
          "② 開著:兩個視角都列 CoinW、兩格、沒有 passphrase")
    check(o["built"] == {"venue": "coinw", "secrets": {"COINW_API_KEY": "not-a-real-key-coinw",
                                                          "COINW_SECRET_KEY": "not-a-real-secret-coinw"}}
          and o["half"] == {"error": "INCOMPLETE_PAIR"}, "② 開著:送出 COINW_* 一對;只填一格 = 沒填齊")
    check(o["trusted"] is True and o["renderer"] is False, "② 開著:daemon 只在 trusted 那條路收")
    check(o["removeNames"] == PAIR and o["trEnv"] == PAIR and o["remove"] is True,
          "② 解除綁定:COINW_* 一對拿得掉(主行程與 renderer 同一組名字,= 網頁 CX_VENUES 鎖死的 env 名)")

c = shell_view(True)
check("coinw" not in c["local"] and "coinw" not in c["cloud"], "② 關著:連接框兩個視角都不列 CoinW")
check(c["built"] == {"error": "BAD_ARGS"}, "② 關著:connectSecrets(coinw)→ BAD_ARGS")
check(c["trusted"] is False and c["renderer"] is False, "② 關著:daemon trusted / renderer 兩條路都不收")
check(c["remove"] is True, "② 關著:解除綁定照給(已綁的機器)")

# ── ③ 外殼與 runtime 開了、workspace 的 lib 還關著 ──
ENV_PATH = os.path.join(WS, ".env")
cl.LOCAL_OPEN_VENUES = frozenset(cl.LOCAL_OPEN_VENUES | {"COINW"})
import lib.account_coinw as au  # noqa: E402

au.VERIFIED_MODES = frozenset()
wire.clear()
try:
    cl._cmd_credentials({"env": dict(zip(PAIR, ["not-a-real-key-coinw", "not-a-real-secret-coinw"]))})
    r = None
except ValueError as e:
    r = str(e)
check(r is not None and r.startswith("REJECTED: coinw did not accept this key") and not os.path.exists(ENV_PATH)
      and not wire, f"③ lib 還關著:不簽章、不連網、不寫 .env:{r}")
stale = shell_view(not OPEN, {"stale": "ValueError: " + (r or "")})["bind"]["stale"]
check(stale == {"ok": False, "code": "NO_CHECK", "detail": {}},
      "③ 那一句到外殼 = NO_CHECK(畫面叫人先更新,不是「CoinW 拒絕這把金鑰」)")

# ── ③b 綁定時的倉位模式與保證金模式(離線假 CoinW)──
import coinw_fake as fake  # noqa: E402

SX = os.path.join(BASE, "exchange.json")


def bind(key="not-a-real-key-coinw", **acct):
    fake.new_state(SX, accounts={key: {"uid": 901, "secret": "not-a-real-secret-coinw", **acct}})
    fake.install(SX)
    try:
        cl._cmd_credentials({"env": dict(zip(PAIR, [key, "not-a-real-secret-coinw"]))})
    except ValueError as e:
        return str(e)
    return None


au.VERIFIED_MODES = frozenset({"cross"})
split, iso = bind(layout=1), bind(model=0)
shown = shell_view(not OPEN, {"split": "ValueError: " + (split or ""), "iso": "ValueError: " + (iso or "")})["bind"]
check(split and iso and not os.path.exists(ENV_PATH), f"③b 分倉、沒驗過的逐倉:不寫 .env:{split} / {iso}")
check(shown["split"]["code"] == "REJECTED" and "[coinw_split_layout]" in shown["split"]["detail"]["reason"]
      and shown["iso"]["code"] == "REJECTED" and "逐倉" in shown["iso"]["detail"]["reason"], f"③b 原因到得了畫面:{shown}")
check(bind() is None and "COINW_API_KEY=not-a-real-key-coinw" in open(ENV_PATH).read(), "③b 合併倉位、全倉:寫進 .env")
again = bind("not-a-real-key-coinw-2", layout=1)
check(again is None and "COINW_API_KEY=not-a-real-key-coinw-2" in open(ENV_PATH).read(), f"③b 已經連著、後來切成分倉:換金鑰照寫:{again}")
second = dict(zip(PAIR, ["not-a-real-key-coinw-2", "not-a-real-secret-coinw"]))


def gated(account):
    try:
        cl._local_key_gates({"COINW"}, second, account)
    except ValueError as e:
        return str(e)
    return None


check("[coinw_split_layout]" in (gated("new") or "") and gated("coinw__a2") is None, "③b 多帳戶:加一個分倉的照拒,換加開那個帳戶的金鑰照寫")
os.remove(ENV_PATH)
check("[coinw_split_layout]" in (bind(layout=1) or "") and not os.path.exists(ENV_PATH), "③b 解除連接之後再連:照第一次問")

# ── ④ 雲端視角:主機的 lib 太舊(api /cloud/state config_supports_<id> 不是 true)就不送 ──
CLOUD_JS = r"""
const fs = require("fs"), path = require("path");
const shellDir = process.argv[1];
const CH = require(path.join(shellDir, "cloud.js"));
const shaped = (extra) => CH.interpret({ status: 200, body: Object.assign({ machine: { state: "running" } }, extra) });
const src = fs.readFileSync(path.join(shellDir, "renderer", "trade.js"), "utf8");
const TR_BAGS = { cloud: { st: null } };
eval([/const CX_CLOUD_CFG_GATED = [^\n]*\n/, /const cxCloudBehind = [^\n]*\n/].map((r) => r.exec(src)[0].replace(/^const /, "var ")).join(""));
const at = (cfg) => { TR_BAGS.cloud.st = cfg === undefined ? null : { cloud: cfg }; return ["coinw", "bitget", "okx"].map(cxCloudBehind); };
const on = shaped({ config_supports_coinw: true, config_supports_bitget: true }), old = shaped({ config_supports_coinw: false }), none = shaped({});
process.stdout.write(JSON.stringify({
  fwd: [on.config_supports_coinw, on.config_supports_bitget, old.config_supports_coinw, none.config_supports_coinw, none.config_supports_bitget],
  on: at(on), old: at(old), none: at(none), nost: at(undefined),
  guard: /ENV\.cur === "cloud" && \(CXF\.kc \|\| !cxCloudBehind\(CXF\.venue\)\)\) return cxConnectCloud\(\);/.test(src),
}));
"""
w = node(CLOUD_JS, SHELL)
check(w["fwd"] == [True, True, False, False, False], f"④ cloud.js 照 /cloud/state 轉 config_supports_coinw／bitget,只認 true:{w['fwd']}")
check(w["on"] == [False, False, False] and w["old"] == [True, True, False] and w["none"] == [True, True, False]
      and w["nost"] == [True, True, False], f"④ 雲端主機 lib 太舊或沒回報 → CoinW／Bitget 落後、其他家不受影響:{w}")
check(w["guard"], "④ 落後時 cxConnect 不送雲端連接(Enter 也不送)")

print("all passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
