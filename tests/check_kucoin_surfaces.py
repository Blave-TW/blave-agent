"""KuCoin 的電腦版連接入口:閘門(lib/venue_traits.py kucoin 列的 verified_modes)開著時「這台電腦」列、送得出去、daemon 只在
trusted 那條路收;關著時每一層都看不到。雲端主機看同一格,雲端視角另看 api 的 kucoin_open。開與關在這支自己裝。

  ① 四份閘門同值:lib/venue_traits.py、runtime/venue_traits.py、shell/cloudcmd.js、shell/renderer/trade.js;四張表、對話綁定、
     runtime 那半跟著同一格;沒有 BLAVE_AGENT_LOCAL 的行程(雲端主機)開關都跟電腦版一樣
  ② 外殼(node):開著 → 這台電腦列、三格、daemon trusted 收、renderer 不收;雲端視角 kucoin_open 是 true 才列,主機太舊先更新,連接時講新加坡那段;關著 → 都不收;
     解除綁定的名字一直拿得掉
  ③ 外殼與 runtime 開了、這台 workspace 的 lib 還關著 → 不簽章、不連網、不寫,外殼對到 NO_CHECK;雲端主機的 lib 也是,開了才真的去問
  ③b 第一次綁定時問金鑰與帳戶的種類:統一帳戶、別的站、第三方金鑰、過期、沒有合約權限、API 版本 → 不寫,原因到得了畫面,
     每一種都有自己的句子;電腦時間不準是另一句,不講成金鑰的問題;
     已經連著、只換金鑰的照寫(沒有新金鑰就平不掉那裡的部位);加一個帳戶照第一次綁定問
  ④ cloud.js 照 /cloud/state 轉 kucoin_open、config_supports_kucoin,只認 true
  ⑤ 停損通知的事件帶 stops_follow_book:api 與外殼照它選句子

不連網(socket.connect 換成會拋錯的;③b 走 tests/kucoin_fake.py),金鑰全是 not-a-real-*。
跑法:cd blave-agent && .venv/bin/python tests/check_kucoin_surfaces.py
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
BASE = tempfile.mkdtemp(prefix="kucoin-surfaces-")
WS = os.path.join(BASE, "workspace")
os.makedirs(os.path.join(WS, "manager"))
os.environ["BLAVE_AGENT_BASE"] = BASE
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ["BLAVE_AGENT_LOCAL"] = "1"
sys.path[:0] = [os.path.join(ROOT, "tests"), ROOT, os.path.join(ROOT, "runtime")]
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
NAMES = ["KUCOIN_API_KEY", "KUCOIN_SECRET_KEY", "KUCOIN_PASSPHRASE"]
SECRET, PHRASE = "not-a-real-secret-kucoin", "not-a-real-phrase-kucoin"

# ── ① 四份同值 ──
tables = {"lib": load("lib/venue_traits.py", "lib_vt"), "runtime": load("runtime/venue_traits.py", "rt_vt")}
lib_modes, rt_modes = (list(t.verified_modes("kucoin")) for t in tables.values())
cc_modes = node("process.stdout.write(JSON.stringify(require(process.argv[1]).KUCOIN_VERIFIED_MODES))", os.path.join(SHELL, "cloudcmd.js"))
m = re.search(r"^const KUCOIN_VERIFIED_MODES = (\[[^\]\n]*\]);$", TRADE, re.M)
tr_modes = json.loads(m.group(1)) if m else None
DRAFT = [k for lang in ("zh", "en") for k in re.findall(r'^# Wei 未核\(kucoin-copy[^\n]*\nmsgid "([^"]+)"', open(os.path.join(SHELL, "i18n", lang + ".po"), encoding="utf-8").read(), re.M)]
DRAFT += re.findall(r"<!-- Wei 未核: kucoin-copy[^>]*-->", open(os.path.join(ROOT, "references", "lib.md"), encoding="utf-8").read())
for f in ("manager/flatten.py", "lib/venue_wiring.py"):
    DRAFT += re.findall(r"^.*# .*Wei 未核: kucoin-copy.*$", open(os.path.join(ROOT, f), encoding="utf-8").read(), re.M)
check(not lib_modes or (set(lib_modes) == {"cross", "isolated"} and not DRAFT), f"① 全倉、逐倉都驗過、字都核完才開:{lib_modes} {DRAFT}")
check(lib_modes == rt_modes == cc_modes == tr_modes,
      f"① 閘門四份同值 lib={lib_modes} runtime={rt_modes} cloudcmd={cc_modes} trade.js={tr_modes}")
OPEN = bool(lib_modes)   # what this tree ships
listed = [bool(re.search(p, TRADE, re.M)) for p in (r"^  kucoin: \{ label: \"KuCoin\", env: \"KUCOIN\", pass: true, ccy: \"USDT\", modes: KUCOIN_VERIFIED_MODES",
                                                    r'^const CX_LOCAL_REAL = \[[^\]]*"kucoin"', r'^const CX_TILE_ORDER = \[[^\]]*"kucoin"')]
listed.append(node("process.stdout.write(JSON.stringify('kucoin' in require(process.argv[1]).CONNECT_VENUES))", os.path.join(SHELL, "cloudcmd.js")))
check(listed == [OPEN] * 4, f"① 連接框的四張表跟閘門同一顆 commit 進出:{listed}")
from lib import venue as chat_venue  # noqa: E402

check(("kucoin" in chat_venue.VENUES) == OPEN and ("kucoin" in chat_venue._ELSEWHERE) != OPEN, "① 對話綁定跟著同一格")
seen = {}
for name, t in tables.items():
    kept, seen[name] = t.TRAITS["kucoin"]["verified_modes"], []
    for modes in (("cross",), ()):
        t.TRAITS["kucoin"]["verified_modes"] = modes
        seen[name].append((t.verified_modes("kucoin"), "kucoin" in t.unverified()))
        os.environ.pop("BLAVE_AGENT_LOCAL")
        seen[name].append((t.verified_modes("kucoin"), "kucoin" in t.unverified()))
        os.environ["BLAVE_AGENT_LOCAL"] = "1"
    t.TRAITS["kucoin"]["verified_modes"] = kept
check(seen == dict.fromkeys(tables, [(("cross",), False)] * 2 + [((), True)] * 2), f"① 雲端主機跟電腦版看同一格,開關都一樣:{seen}")
src = open(os.path.join(ROOT, "runtime", "local_daemon.py"), encoding="utf-8").read()
stmt = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Assign) and len(n.targets) == 1
            and ast.unparse(n.targets[0]) == "cl.LOCAL_OPEN_VENUES")


def open_list(modes):
    stub = types.SimpleNamespace(LOCAL_OPEN_VENUES=frozenset({"PAPER"}), venue_traits=types.SimpleNamespace(
        SINOPAC="sinopac", FUBON="fubon", verified_modes=lambda v: tuple(modes) if v == "kucoin" else (), readable=lambda v: False))
    exec(ast.get_source_segment(src, stmt), {"cl": stub})
    return stub.LOCAL_OPEN_VENUES


check("KUCOIN" not in open_list(()) and "KUCOIN" in open_list(("cross",)), "① local_daemon:關著不放行、開一種就放行")
check(cl._LOCAL_KEY_CHECKS.get("KUCOIN") == tuple(NAMES) and "kucoin" in cl._ACCOUNT_VENUES and cl._VENUE_NAMES.get("kucoin") == "KuCoin",
      "① command_listener:綁定前讀帳戶(三格)、加得了第二個帳戶、顯示名")

# ── ② 外殼 ──
# 四張表在閘門開的那顆才有 KuCoin。樹裡還沒有時 listed 那一格由這支補一列,只看 cxVenuesFor 怎麼分兩個視角
SHELL_JS = r"""
const fs = require("fs"), path = require("path");
const [shellDir, closedArg] = process.argv.slice(1), closed = closedArg === "1";
const CC = require(path.join(shellDir, "cloudcmd.js"));
CC.KUCOIN_VERIFIED_MODES.splice(0, 9, ...(closed ? [] : ["cross", "isolated"]));   // daemon 載入前就改:它在載入時決定 trusted
const { argsOk } = require(path.join(shellDir, "daemon.js"));
let src = fs.readFileSync(path.join(shellDir, "renderer", "trade.js"), "utf8");
src = src.replace(/^const KUCOIN_VERIFIED_MODES = \[[^\]\n]*\];$/m, `const KUCOIN_VERIFIED_MODES = ${closed ? "[]" : '["cross", "isolated"]'};`);
const cut = (n) => { const i = src.indexOf("function " + n + "("); let d = 0; for (let k = src.indexOf("{", i); k < src.length; k++) { if (src[k] === "{") d++; else if (src[k] === "}" && --d === 0) return src.slice(i, k + 1); } throw new Error(n); };
const t = (k) => k, TR_BAGS = { cloud: { st: null } };
eval(src.slice(src.indexOf("const PAPER = "), src.indexOf("\nfunction trEl(")).replace(/^const /gm, "var "));
eval(cut("trEnvNames"));
eval(cut("trVenueLabel"));
const env = JSON.parse(process.argv[3]), names = Object.keys(env), reasons = JSON.parse(process.argv[4] || "{}");
const two = { [names[0]]: env[names[0]], [names[1]]: env[names[1]] };
const ask = (a) => CC.connectSecrets(Object.assign({ venue: "kucoin", apiKey: env[names[0]], secret: env[names[1]] }, a), () => false, 1);
const inTree = !!CX_VENUES.kucoin, tree = { local: cxVenuesFor("local"), cloud: cxVenuesFor("cloud") };
if (!inTree) { CX_VENUES.kucoin = { label: "KuCoin", env: "KUCOIN", pass: true, ccy: "USDT", modes: KUCOIN_VERIFIED_MODES }; CX_TILE_ORDER.push("kucoin"); CX_LOCAL_REAL.push("kucoin"); }
const cloudWhen = (c) => { TR_BAGS.cloud.st = c === undefined ? null : { cloud: c }; return cxVenuesFor("cloud").includes("kucoin"); };
process.stdout.write(JSON.stringify({
  inTree, tree, local: cxVenuesFor("local").includes("kucoin"),
  cloud: [cloudWhen(undefined), cloudWhen({}), cloudWhen({ kucoin_open: false, config_supports_kucoin: true }), cloudWhen({ kucoin_open: "true" }), cloudWhen({ kucoin_open: true })],
  behind: [{ kucoin_open: true }, { kucoin_open: true, config_supports_kucoin: true }].map((c) => { TR_BAGS.cloud.st = { cloud: c }; return cxCloudBehind("kucoin"); }),
  note: /if \(venue === "kucoin" && cloud\) b2\.appendChild\([^\n]*t\("cx\.note\.kucoinCloud"\)/.test(src),
  built: ask({ passphrase: env[names[2]] }), half: ask({}),
  trusted: argsOk("credentials", { env }, true), twoOnly: argsOk("credentials", { env: two }, true), renderer: argsOk("credentials", { env }),
  remove: argsOk("credentials_remove", { env: names }), removeNames: CC.venueEnvNames("kucoin"), trEnv: trEnvNames("kucoin"),
  label: trVenueLabel("kucoin"),
  bind: Object.fromEntries(Object.entries(reasons).map(([k, v]) => [k, CC.interpretVenueBind({ ok: false, error: v }, {})])),
}));
"""


def pack(key="not-a-real-key-kucoin"):
    return dict(zip(NAMES, [key, SECRET, PHRASE]))


def shell_view(closed, reasons=None):
    return node(SHELL_JS, SHELL, "1" if closed else "0", json.dumps(pack()), json.dumps(reasons or {}))


o, c = shell_view(False), shell_view(True)
check(o["local"] is True and o["cloud"] == [False, False, False, False, True], f"② 開著:這台電腦列;雲端視角 kucoin_open 是 true 才列:{o['cloud']}")
check(o["behind"] == [True, False] and o["note"], f"② 雲端視角:主機的 lib 太舊先叫人更新;金鑰欄下面有新加坡那段:{o['behind']}")
check(o["trusted"] is True and o["twoOnly"] is False and o["renderer"] is False, "② 開著:daemon 只在 trusted 那條路收,三格要齊")
if OPEN:   # the rows are in the tree only then
    check(o["inTree"] and o["label"] == "KuCoin", "② 開著:樹裡那一列、顯示名")
    check(o["built"] == {"venue": "kucoin", "secrets": pack()} and o["half"] == {"error": "INCOMPLETE_PAIR"}, "② 開著:送出 KUCOIN_* 三格;少 passphrase = 沒填齊")
    check(o["removeNames"] == NAMES and o["trEnv"] == NAMES, "② 解除綁定:主行程與 renderer 同一組名字")
check(o["remove"] is True and c["remove"] is True, "② 解除綁定:開著關著都拿得掉")
check(c["local"] is False and not any(c["cloud"]) and "kucoin" not in c["tree"]["local"] + c["tree"]["cloud"], "② 關著:兩個視角都不列")
check(c["built"] == {"error": "BAD_ARGS"} and c["trusted"] is False and c["renderer"] is False, "② 關著:connectSecrets 不收、daemon 兩條路都不收")

# ── ③ 外殼與 runtime 開了、workspace 的 lib 還關著 ──
ENV_PATH = os.path.join(WS, ".env")
cl.LOCAL_OPEN_VENUES = frozenset(cl.LOCAL_OPEN_VENUES | {"KUCOIN"})
import kucoin_fake as fake  # noqa: E402
import lib.account_kucoin as au  # noqa: E402


def written():
    return open(ENV_PATH).read() if os.path.exists(ENV_PATH) else ""


def credentials(key="not-a-real-key-kucoin"):
    try:
        cl._cmd_credentials({"env": pack(key)})
    except ValueError as e:
        return str(e)
    return None


au.VERIFIED_MODES = frozenset()
wire.clear()
shut = credentials()
check(shut is not None and shut.startswith("REJECTED: kucoin did not accept this key") and not written() and not wire,
      f"③ lib 還關著:不簽章、不連網、不寫 .env:{shut}")
child = lambda modes: ("import socket, sys\ndef off(*a, **k):\n    raise SystemExit('dialled')\nsocket.socket.connect = off\nsys.path.insert(0, " + repr(ROOT) + ")\n"
         "from lib import venue_traits\nvenue_traits.TRAITS['kucoin']['verified_modes'] = " + repr(modes) + "\n" + cl._CLOUD_KEY_CHECK_PY + "print(json.dumps(out))\n")  # noqa: E731
cloud_run = lambda modes: subprocess.run([sys.executable, "-B", "-c", child(modes)], input=json.dumps({"venue": "kucoin", "env": pack(), "first": True}) + "\n", text=True,
                   capture_output=True, cwd=WS, env={k: v for k, v in os.environ.items() if k != "BLAVE_AGENT_LOCAL"})  # noqa: E731
r, ro = cloud_run(()), cloud_run(("cross", "isolated"))
cloud = json.loads(r.stdout.splitlines()[-1]) if r.returncode == 0 and r.stdout else {"kind": r.stderr[-300:]}
check(cloud["kind"] == "rejected" and "KuCoin is not supported here yet" in cloud["text"], f"③ 雲端主機的 lib 還關著,那次檢查:拒絕,沒有連出去:{cloud}")
check(ro.returncode != 0 and "dialled" in ro.stderr and "not supported here yet" not in ro.stdout, f"③ …開了就真的去問 KuCoin:{ro.returncode} {ro.stderr[-120:]}")
stale = shell_view(not OPEN, {"local": "ValueError: " + (shut or ""), "cloud": "ValueError: REJECTED: " + cloud.get("text", "")})["bind"]
check(stale == dict.fromkeys(("local", "cloud"), {"ok": False, "code": "NO_CHECK", "detail": {}}),
      f"③ 那兩句到外殼 = NO_CHECK,不是「KuCoin 拒絕這把金鑰」:{stale}")

# ── ③b 綁定時的帳戶與金鑰種類(離線假 KuCoin)──
SX = os.path.join(BASE, "exchange.json")
fake.install(SX)


def account(api_key, **acct):   # acct may have a "key": what KuCoin says of the key
    fake.new_state(SX, {api_key: {"uid": 165000901, "secret": SECRET, "passphrase": PHRASE, **acct}})
    au.forget_mode()


def bind(api_key="not-a-real-key-kucoin", **acct):
    account(api_key, **acct)
    return credentials(api_key)


au.VERIFIED_MODES = frozenset({"cross"})
KINDS = {"unified": ({"mode": "UNIFIED"}, au.MODE_TAG), "site": ({"key": {"siteType": "australia"}}, au.SITE_TAG),
         "app": ({"key": {"thirdPartyApp": "x"}}, au.APP_TAG), "expired": ({"key": {"expiredAt": 1}}, au.EXPIRED_TAG),
         "spot_only": ({"key": {"permission": "General,Spot"}}, au.FUTURES_TAG), "v2": ({"key": {"apiVersion": 2}}, au.OLD_TAG),
         "v4": ({"key": {"apiVersion": 4}}, au.NEWER_TAG)}
said = {k: bind(**acct) for k, (acct, _) in KINDS.items()}
check(all(said.values()) and not written(), f"③b 這幾種帳戶與金鑰:不寫 .env:{said}")
shown = shell_view(not OPEN, {k: "ValueError: " + (v or "") for k, v in said.items()})["bind"]
check(all(shown[k]["code"] == "REJECTED" and tag in shown[k]["detail"]["reason"] for k, (_, tag) in KINDS.items()), f"③b 原因到得了畫面:{shown}")
check(not any(v and s in v for v in said.values() for s in pack().values()), "③b 那幾句不帶金鑰")
SAY_JS = r"""
const fs = require("fs"), path = require("path"), src = fs.readFileSync(path.join(process.argv[1], "renderer", "trade.js"), "utf8"), tags = JSON.parse(process.argv[2]);
const STR = new Function(fs.readFileSync(path.join(process.argv[1], "renderer", "strings.js"), "utf8") + "\nreturn STRINGS;")();
const cut = (n) => src.slice(src.indexOf("function " + n + "("), src.indexOf("\n}\n", src.indexOf("function " + n + "(")) + 2), line = (re) => re.exec(src)[0].replace(/^const /, "var ");
var trHlTag = () => null, BITGET_VERIFIED_MODES = ["classic", "uta"];
eval(cut("trErrToken")); eval(src.slice(src.indexOf("const CX_KUCOIN_TEXT = "), src.indexOf("function cxKucoinText(")).replace("const ", "var ")); eval(line(/^const CX_IPADD_SKIP = [^\n]*$/m));
process.stdout.write(JSON.stringify(Object.fromEntries(tags.map((x) => { const tok = trErrToken("KucoinError: KuCoin " + x + " why"), k = CX_KUCOIN_TEXT[tok]; return [x, { key: k || null, both: !!k && !!STR.zh[k] && !!STR.en[k], noIp: CX_IPADD_SKIP.includes(tok) }]; }))));
"""
TAGS = [au.MODE_TAG, au.SITE_TAG, au.APP_TAG, au.EXPIRED_TAG, au.FUTURES_TAG, au.OLD_TAG, au.NEWER_TAG]
raises = [ast.unparse(n.args[0]) for n in ast.walk(ast.parse(open(os.path.join(ROOT, "lib", "account_kucoin.py"), encoding="utf-8").read()))
          if isinstance(n, ast.Call) and ast.unparse(n.func) == "_unsupported"]
check(sorted(raises) == sorted(["MODE_TAG", "SITE_TAG", "APP_TAG", "EXPIRED_TAG", "FUTURES_TAG", "OLD_TAG if old else NEWER_TAG"]), f"③b lib 擋下來的就是這幾種:{raises}")
lines = node(SAY_JS, SHELL, json.dumps(TAGS))
check(all(v["both"] and v["noIp"] for v in lines.values()), f"③b 每個標記都有句子(中英),下面不接 IP 白名單那行:{lines}")
real_eq = au.get_equity


def region(env):
    raise au.KucoinError("kucoin /x code=40010: Unavailable to proceed (offline)", code="40010")


au.get_equity = region
no = bind()
au.get_equity = real_eq
got = shell_view(not OPEN, {"region": "ValueError: " + (no or "")})["bind"]["region"]
line = node(SAY_JS, SHELL, json.dumps(["[order_reject:region_blocked]"]))["[order_reject:region_blocked]"]
trade = re.sub(r"\s+", " ", TRADE)
check(not written() and got["code"] == "REJECTED" and "[order_reject:region_blocked]" in got["detail"]["reason"] and line["key"] == "cx.err.kucoinRegion" and line["both"] and line["noIp"],
      f"③b KuCoin 因地區限制拒絕:不寫,有自己的句子:{no} {got} {line}")
check('c === "REJECTED" && cxKucoinText(d.reason)) return cxKucoinText(d.reason)' in trade and 'c === "REJECTED" && cxKucoinText(d.error) ? cxKucoinText(d.error)' in trade, "③b 這台電腦與雲端主機的連接框都講這幾句")



def slow_clock(env):
    raise au.KucoinError("kucoin /x code=400002: Invalid KC-API-TIMESTAMP", code=au.BAD_TIMESTAMP)


au.get_equity = slow_clock
clock = bind()
au.get_equity = real_eq
check((clock or "").startswith("CLOCK: ") and not written() and shell_view(not OPEN, {"x": "ValueError: " + (clock or "")})["bind"]["x"] == {"ok": False, "code": "CLOCK", "detail": {}},
      f"③b 電腦時間不準:不寫,畫面講時間:{clock}")
check(bind() is None and "KUCOIN_API_KEY=not-a-real-key-kucoin" in written() and f"KUCOIN_PASSPHRASE={PHRASE}" in written(), "③b 經典帳戶、合約權限:三格寫進 .env")
again = bind("not-a-real-key-kucoin-2", mode="UNIFIED")
check(again is None and "KUCOIN_API_KEY=not-a-real-key-kucoin-2" in written(), f"③b 已經連著、後來切成統一帳戶:換金鑰照寫:{again}")


def gated(account_id):
    try:
        cl._local_key_gates({"KUCOIN"}, pack("not-a-real-key-kucoin-2"), account_id)
    except ValueError as e:
        return str(e)
    return None


check(au.MODE_TAG in (gated("new") or "") and gated("kucoin__a2") is None, "③b 多帳戶:加一個統一帳戶的照拒,換加開那個帳戶的金鑰照寫")
os.remove(ENV_PATH)
check(au.MODE_TAG in (bind(mode="UNIFIED") or "") and not written(), "③b 解除連接之後再連:照第一次問")

# ── ④ cloud.js ──
fwd = node(r"""
const CH = require(require("path").join(process.argv[1], "cloud.js"));
const got = (extra) => { const s = CH.interpret({ status: 200, body: Object.assign({ machine: { state: "running" } }, extra) }); return [s.kucoin_open, s.config_supports_kucoin]; };
process.stdout.write(JSON.stringify([got({ kucoin_open: true, config_supports_kucoin: true }), got({ kucoin_open: true, config_supports_kucoin: false }), got({ kucoin_open: 1, config_supports_kucoin: "true" }), got({})]));
""", SHELL)
check(fwd == [[True, True], [True, False], [False, False], [False, False]], f"④ cloud.js 轉 kucoin_open、config_supports_kucoin,只認 true:{fwd}")

# ── ⑤ 停損通知 ──
from lib import events, venue_wiring  # noqa: E402

sent = []
events.emit = lambda ev_type, **p: sent.append((p["venue"], p.get("stops_follow_book"))) or 1
for vid in ("kucoin", "kucoin__a2", "coinw", "stockcoin", "okx"):
    venue_wiring._protect_alert(vid, "BTCUSDT", "long", "missing", None)
check(sent == [("kucoin", True), ("kucoin__a2", True), ("coinw", True), ("stockcoin", None), ("okx", None)], f"⑤ 停損跟著帳本走的才帶 stops_follow_book:{sent}")

print("all passed" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
