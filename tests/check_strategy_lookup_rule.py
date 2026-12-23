"""「沒給做法也先上網查」規則的五處(spec strategy-lookup-wider-2026-12-17 §要改的字、§測試):
AGENTS.md、references/strategy-ideas.md、browser.md、strategy-code.md、runtime 系統提示 *Built-in browser*。

1. AGENTS.md、browser.md、strategy-code.md 都指到 strategy-ideas.md › *Looking up a method before building*,那個標題還在。
2. 「沒給規則、指標或資料」這個條件五處都有(AGENTS.md 寫 an indicator or a data series),避免日後只改一處。
3. runtime 掛了內建瀏覽器那一段真的帶這句;沒掛、瀏覽器關著不帶。

Run: cd blave-agent && python3 tests/check_strategy_lookup_rule.py
"""
import os
import re
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
sys.modules.setdefault("claude_agent_sdk", types.ModuleType("claude_agent_sdk"))
os.environ.setdefault("BLAVE_AGENT_WORKSPACE", ROOT)
import agent_turn as at  # noqa: E402

HEAD = "Looking up a method before building"
POINTER = "`references/strategy-ideas.md` › *" + HEAD + "*"
fails = []


def ok(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("" if cond or not detail else f"  → {detail}"))
    if not cond:
        fails.append(name)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


agents, ideas, browser, code = (read(p) for p in ("AGENTS.md", "references/strategy-ideas.md",
                                                  "references/browser.md", "references/strategy-code.md"))

ok("strategy-ideas.md 有 ## " + HEAD, re.search(r"^## " + re.escape(HEAD) + r"$", ideas, re.M) is not None)
ok("AGENTS.md 指到那一節", POINTER in agents)
ok("browser.md 指到那一節", "`strategy-ideas.md` › *" + HEAD + "*" in browser)
ok("strategy-code.md › Start here 指到那一節", POINTER in code.split("\n## ", 2)[1] if "\n## " in code else False)

ok("AGENTS.md:只講市場或標的也查;例外是給了規則、指標或資料",
   "only a market or symbol" in agents and "No lookup when the user gave rules, an indicator or a data series" in agents)
ok("strategy-ideas.md 檔頭那句:by market or symbol only,沒給 rules, indicator or data series",
   "gives no rules, indicator or data series — by market or symbol only" in ideas)
ok("strategy-ideas.md 那一節第一句:by market or symbol only … no concrete rules, indicator or data series",
   "by market or symbol only (" in ideas and "gave no concrete rules, indicator or data series." in ideas)
ok("browser.md:a strategy asked for with no rules, indicator or data series given",
   "a strategy asked for with no rules, indicator or data series given" in browser)
ok("strategy-code.md:no rule, indicator or data series", "no rule, indicator or data series?" in code)

on = at.browser_rule(True)
off = at.browser_rule(False, "off")
ok("runtime 內建瀏覽器那段:用途列含 no rules, indicator or data series",
   "a page the user named, a strategy asked for with no rules, indicator or data series given)" in on, on[:400])
ok("runtime 沒掛瀏覽器(關著)那段不帶這句", "indicator or data series" not in off)

# spec canary-1196 §1-B:pin 那句與「先查」的例外用同一份清單,兩處不再各自漂
GAVE, PLAIN = "the user gave rules, an indicator or a data series", "plain prices or candles do not"
pin_line = next((l for l in agents.splitlines() if "lib.iterate pin <name>" in l), "")
ok("AGENTS.md pin 那句:清單與「先查」例外逐字相同,含 plain prices or candles", GAVE in pin_line.lower() and PLAIN in pin_line
   and "No lookup when " + GAVE in agents, pin_line[:200])
ok("AGENTS.md pin 那句:用戶同時說要優化就不 pin(Wei 12-19 裁 W-1)",
   "not when they also ask to tune it" in pin_line and "幫我優化" in pin_line, pin_line[:300])
ok("AGENTS.md pin 那句:從 agent 列的點子挑一個不 pin,加了條件才 pin;strategy-ideas.md 有那一節",
   "nor a new strategy you listed, unless they add a condition" in pin_line and "## After the user picks one" in ideas
   and "No `lib.iterate pin`" in ideas, pin_line[:300])
ok("strategy-ideas.md:挑的是用戶自己策略的改良建議,照舊 pin",
   "An improvement you suggested for a strategy the user already has is not this case" in ideas)
ok("strategy-ideas.md Not for 帶同一句 plain prices or candles", PLAIN in next((l for l in ideas.splitlines() if l.startswith("- **Not for:**")), ""))
ok("strategy-ideas.md Where:雲端每個引擎都上網查(spec canary-1196 §5,5-1 裁要查)",
   "cloud: WebSearch and WebFetch on every engine, DeepSeek included" in ideas and "no search tool" not in ideas)

ok("strategy-ideas.md Not for:看不懂的指標照舊先查、點名的指標或資料算講了",
   "a named indicator or data series counts" in ideas and "naming an indicator or term you do not recognise → still look up" in ideas)
ok("strategy-ideas.md 那一節:「再做一支」也算,沿用前一支的市場與標的、查不同的做法(spec 表最後一列)",
   "「再做一支」 / \"another one\" after a strategy counts too: keep that market and symbol, and look up a method different from the previous one." in ideas)
ok("strategy-ideas.md Flow:查不到不追問用戶、不空手收場", "never ends the turn without a strategy and never becomes a question" in ideas)

print()
print("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
