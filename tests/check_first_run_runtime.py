"""runtime 的電腦版首開旗標 --first-run(spec first-run-one-answer-2026-12-16 §7;稽核 P1-1、P1-2、P1-5、P2-1)。

  - 只有 LocalSink 認;official:<正整數>／web:<三個市場>／scratch:<三個市場>,其他值當沒帶;argparse 不設 choices
  - 帶了的那一輪:帳本照寫、固定 basic、max_rounds 0(不看 --iter-tier、不看「幫我優化」);沒有 lib/iterate.py 的舊 workspace 不寫帳本
  - 逐輪規則:換掉 _iterate_rule、不掛 _FORM_RULE;official 寫明 tmp/library_<id>.py 與不打 API;web 掛那個市場的可用資料
  - web:* 那一輪:data_access_rule 換一段(不叫模型寫標記、讓「不要先判定沒有資料」讓位);finalize 剝掉標記、不送 data-access card
  - lib/iterate 真的照這份帳本走:第一張回測過、同輪第二次改碼被擋、收場後下一輪改碼回測過得去(不被「Another conversation」擋)

Run: cd blave-agent && MPLBACKEND=Agg .venv/bin/python tests/check_first_run_runtime.py
"""
import json, os, sys, tempfile, time, types
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.path.insert(0, ROOT)
WS = tempfile.mkdtemp(prefix="check-first-run-")
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.setdefault("BLAVE_AGENT_DB", os.path.join(WS, "session.db"))
os.environ.setdefault("MPLBACKEND", "Agg")
for k in ("BLAVE_AGENT_LOCAL", "BLAVE_TURN_ID", "BLAVE_TURN_PID", "BLAVE_DATA_ACCESS", "BLAVE_DATA_ACCESS_WHY"):
    os.environ.pop(k, None)
sys.modules["claude_agent_sdk"] = types.ModuleType("claude_agent_sdk")
import agent_turn as at  # noqa: E402

fails = []


def ok(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not detail else f"  → {detail}"))
    if not cond:
        fails.append(name)


local, web, tg = at.LocalSink("desktop-aaaa1111"), at.WebSink("http://x/report", "t", "s1"), at.TelegramSink("x", "1")

# ── 值的列舉 ──
good = {"official:102": ("official", "102"), "official:1": ("official", "1"), "web:crypto": ("web", "crypto"),
        "web:twstock": ("web", "twstock"), "web:txf": ("web", "txf"), "scratch:crypto": ("scratch", "crypto"),
        "scratch:txf": ("scratch", "txf")}
ok("值:七種合法值都認得", all(at.first_run_flag(local, v) == want for v, want in good.items()))
bad = (None, "", "official", "official:", "official:0", "official:-1", "official:01", "official:1.5", "official:abc",
       "official:1234567890", "web:usstock", "web:", "web:CRYPTO", "scratch:usstock", "web:crypto ", " web:crypto",
       "web:crypto\n", "starter:102", "official:102:x", 102, ["web:crypto"])
ok("值:怪值一律當沒帶(不丟例外)", all(at.first_run_flag(local, v) is None for v in bad),
   [v for v in bad if at.first_run_flag(local, v) is not None])
ok("只有 LocalSink 認:雲端網頁、Telegram 帶了當沒有", at.first_run_flag(web, "web:crypto") is None and at.first_run_flag(tg, "official:102") is None)
SRC = open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8").read()
line = next(x for x in SRC.splitlines() if '"--first-run"' in x)
ok("argparse:--first-run 不設 choices(怪值不 exit 2)、預設 None", "choices" not in line and "default=None" in line, line)
ok("main 把 --first-run 交給 run_turn", "first_run=args.first_run" in SRC)

# ── 帳本 ──
led = at.write_iterate_ledger("ab" * 8, "basic", "幫我優化參數", max_rounds=0)
disk = json.load(open(os.path.join(WS, "state", "iterate", "ab" * 8 + ".json")))
ok("帳本:max_rounds=0 照寫(不被「幫我優化」放大成 3)、tier basic、沒有 deadline",
   led == disk and led["max_rounds"] == 0 and led["tier"] == "basic" and led["deadline"] is None, led)
ok("帳本:不帶 max_rounds 照現行(basic 1、問了 3、full 10)",
   [at.write_iterate_ledger(t, tier, m)["max_rounds"] for t, tier, m in (("cd" * 8, "basic", "做一支"), ("ef" * 8, "basic", "幫我優化"), ("12" * 8, "full", "做一支"))] == [1, 3, 10])
i0 = SRC.index("fr = first_run_flag(sink, first_run)")
blk = SRC[i0: SRC.index("prompt = build_prompt(", i0)]
ok("run_turn:有旗標時 tier 換成 basic、max_rounds 0;沒有 tier(舊 workspace／排程)就不寫帳本",
   'if iter_tier_now and fr:\n        iter_tier_now = "basic"' in blk and "max_rounds=0 if fr else None" in blk
   and blk.index("iter_tier_now = \"basic\"") < blk.index("if iter_tier_now:\n"), blk)
ok("舊 workspace(沒有 lib/iterate.py)→ 不定條,帳本不寫,照現行", at.iterate_tier(local, "full") is None)

# ── 逐輪規則 ──
def bp(fr=None, **kw):
    return at.build_prompt("", [], "安裝「BTC 通道」並回測", suggest_directive=True, desktop=True, clarify_form=True,
                           iterate={"tier": "basic", "max_rounds": 0}, first_run=fr, **kw)


p0, po, pw, ps = bp(), bp(("official", "102")), bp(("web", "twstock")), bp(("scratch", "txf"))
ITER_HEAD = "[自動檢查:這一輪是基本額度"
ok("沒有旗標:照現行掛 _iterate_rule 與 _FORM_RULE、沒有首開段", ITER_HEAD in p0 and at._FORM_RULE in p0 and "首開" not in p0)
ok("有旗標:三種都換掉 _iterate_rule、不掛 _FORM_RULE、掛停在第一張回測那句",
   all(ITER_HEAD not in x and at._FORM_RULE not in x and at._FIRST_RUN_STOP in x for x in (po, pw, ps)))
ok("停住那句逐字含 spec 的四件事與例外",
   all(k in at._FIRST_RUN_STOP for k in ("第一次成功的回測就是結果", "不掃參數", "不改邏輯", "不跑樣本外驗證", "lib.iterate.finish",
                                         "回測出錯可以修好再跑", "改問別的事", "指名要用某種資料")))
ok("official:寫明 #id、tmp/library_<id>.py、Desktop-downloaded picks、不打 API",
   "#102" in po and "tmp/library_102.py" in po and "Desktop-downloaded picks" in po and "不打 API" in po)
ok("web:twstock 掛台股的可用資料與不要的、找 3 個、不放來源績效、答案鈕;不混別的市場",
   all(k in pw for k in ("台股", "日 K(2010 年起)", "月營收", "法人與籌碼", "3 個", "不放來源的績效", "答案鈕"))
   and "永續合約" not in pw and "大台日 K" not in pw)
ok("web:挑過點子那一輪不再上網找、直接寫那一支並回測(旗標在第一張回測前每輪都帶)", "不再上網找,直接寫那一支策略並回測" in pw)
ok("web 三個市場都有資料表、跟外殼送的市場值同一組", set(at._FIRST_RUN_WEB_DATA) == set(at.FIRST_RUN_MARKETS) == {"crypto", "twstock", "txf"})
ok("沒帳本(舊 workspace)有旗標:首開段照掛、_iterate_rule 不掛",
   at._FIRST_RUN_STOP in at.build_prompt("", [], "x", suggest_directive=True, first_run=("web", "crypto")))

# ── 資料權限段與綁卡卡片 ──
os.environ["BLAVE_DATA_ACCESS"] = "0"
os.environ["BLAVE_DATA_ACCESS_WHY"] = "no_card"
base, w, o = at.data_access_rule(), at.data_access_rule(("web", "crypto")), at.data_access_rule(("official", "102"))
ok("access=0、web:*:換成首開那段——不叫模型寫標記、沒有「不要先判定」、不提方案",
   w != base and "Do not decide from these facts alone" not in w and "put this marker" not in w
   and "rule out the others up front" in w and "never write" in w, w)
ok("access=0、official:* 與沒旗標:照現行那段", o == base and "Do not decide from these facts alone" in base)
os.environ["BLAVE_DATA_ACCESS"] = "1"
ok("access=1(已含資料):web 旗標也照現行(外殼這時本來就會清旗標)", at.data_access_rule(("web", "crypto")) == at.data_access_rule())
for k in ("BLAVE_DATA_ACCESS", "BLAVE_DATA_ACCESS_WHY"):
    os.environ.pop(k, None)
ok("system prompt 與 Codex 兩條都把旗標交給 data_access_rule",
   "python_rule() + data_access_rule(fr)" in SRC and 'python_rule() + data_access_rule(getattr(sink, "first_run", None))' in SRC
   and "sink.first_run = fr" in SRC)
os.environ["BLAVE_DATA_ACCESS"] = "0"
_cs = at.LocalSink("desktop-cccc3333"); _cs.first_run = ("web", "crypto")
ok("Codex 那條:sink 帶 web 旗標 → 換成首開那段;沒帶照現行", at._FIRST_RUN_WEB_DATA_BODY in at._codex_prompt("P", _cs, False)
   and at._FIRST_RUN_WEB_DATA_BODY not in at._codex_prompt("P", at.LocalSink("desktop-dddd4444"), False))
os.environ.pop("BLAVE_DATA_ACCESS", None)


def finalize(web_turn, text="這個點子要用籌碼資料,這台現在拿不到。\n\n" + at.DATA_ACCESS_CARD):
    s = at.LocalSink("desktop-bbbb2222")
    sent = []
    s._send = sent.append
    s.first_run_web = web_turn
    s._data_card = "denied"
    s.on_text(text)
    out = s.finalize()
    return out, sent


out, sent = finalize(True)
ok("web:* 那一輪:runtime 自己偵測的 card 不送、模型寫的標記剝掉(畫面與歷史)",
   not any(c.get("type") == "card" for c in sent) and at.DATA_ACCESS_CARD not in out
   and any(c.get("type") == "text_replace" and at.DATA_ACCESS_CARD not in c["text"] for c in sent), sent)
out, sent = finalize(False)
ok("沒旗標:照現行送 data-access card、標記留給外殼", any(c.get("type") == "card" and c.get("id") == "data-access" for c in sent)
   and at.DATA_ACCESS_CARD in out, sent)
ok("run_turn 只在 web:* 設 first_run_web", 'sink.first_run_web = bool(fr and fr[0] == "web")' in SRC)
NONE_TXT = "找不到只用 K 線就能測的點子。\n" + at.FIRST_RUN_NONE
out, sent = finalize(True, NONE_TXT)
ok("web:* 一個點子都沒有:記號剝掉、done 之前送 first_run_none",
   at.FIRST_RUN_NONE not in out and [c["type"] for c in sent][-2:] == ["first_run_none", "done"], sent)
out, sent = finalize(False, NONE_TXT)
ok("不是 web:* 的回合:記號照剝、不送 first_run_none", at.FIRST_RUN_NONE not in out and not any(c.get("type") == "first_run_none" for c in sent), sent)
ok("web 規則教模型寫那個記號", at.FIRST_RUN_NONE in pw and at.FIRST_RUN_NONE not in po)

# ── lib/iterate 真的照 max_rounds 0 走 ──
for k in ("BLAVE_TURN_ID", "BLAVE_TURN_PID", "BLAVE_MODE", "BLAVE_QUIET"):
    os.environ.pop(k, None)
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import lib.iterate as it  # noqa: E402
import lib.runner as runner  # noqa: E402
import lib.strategy as strategy  # noqa: E402

runner.dotenv_values = lambda *a, **k: {}
LW = Path(tempfile.mkdtemp(prefix="first-run-lib-"))
os.chdir(LW)
runner._REPO_ROOT = LW
strategy._REPO_ROOT = LW
NAME = "frcheck"
SP = LW / "strategies" / NAME / "strategy.py"
SP.parent.mkdir(parents=True)
(LW / "manager").mkdir()
(LW / "manager" / "portfolio_config.json").write_text(json.dumps({"amounts": {}, "exchanges": {}}))
it._quiet_rerun = lambda name, chart=False: None
n = 2000
idx = pd.date_range("2024-01-01", periods=n, freq="h")
close = pd.Series(100 + np.cumsum(np.sin(np.arange(n) / 7.0) + 0.05), index=idx)
DF = pd.DataFrame({"Open": close, "High": close * 1.001, "Low": close * 0.999, "Close": close, "Volume": 1.0}, index=idx)


def backtest(code, period=40):
    SP.write_text(code, encoding="utf-8")
    cfg = {"STRATEGY_NAME": NAME, "SYMBOL": "BTCUSDT", "INTERVAL": "1h", "START": "2024-01-01", "FEE": 0.0005,
           "MCPT": False, "__file__": str(SP)}
    sig = pd.Series(np.where(np.arange(n) % period < period // 2, 1.0, 0.0), index=idx)
    try:
        runner.run(cfg, lambda hdrs: DF, lambda d: sig)
        return None
    except SystemExit as e:
        return str(e)


def use_ledger(tid, led):
    d = LW / "state" / "iterate"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tid}.json").write_text(json.dumps(led))
    os.environ["BLAVE_TURN_ID"] = tid
    os.environ["BLAVE_TURN_PID"] = f"{os.getpid()}:"   # 這支行程:活著(上一輪沒收場的話,下一輪就會被擋)


T1, T2 = "a1" * 8, "b2" * 8
at.WORKSPACE = str(LW)
use_ledger(T1, at.write_iterate_ledger(T1, "basic", "幫我優化", max_rounds=0))
ok("lib:首開那一輪第一張回測照跑(開一場、round 0)", backtest("# v1\nMCPT = False\n") is None
   and len(json.loads((SP.parent / "iterate.json").read_text())["open"]["rounds"]) == 1)
msg = backtest("# v2\nMCPT = False\n", period=30)
ok("lib:同一輪第二次改碼回測被擋、沒跑", msg is not None and "Round limit" in msg, msg)
ok("lib:同碼重跑(出錯修好再跑那種)不擋", backtest("# v1\nMCPT = False\n") is None)
it.close_turn(T1, "done")
use_ledger(T2, at.write_iterate_ledger(T2, "full", "改成只做多"))
msg = backtest("# v3 只做多\nMCPT = False\n", period=36)
ok("lib:收場後下一輪改碼回測過得去(不被 Another conversation 擋)", msg is None, msg)

print()
if fails:
    print(f"{len(fails)} FAILED: {fails}")
    sys.exit(1)
print("all ok")
