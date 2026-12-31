"""runtime side of auto-iterate (spec agent-auto-iterate-2026-11-16 §3.2, §5, §8; 11-18 rulings; audit M1, M2, M4, M5):
tier per turn (desktop flag, fail-closed basic; cloud full; none without lib/iterate.py or on scheduled turns), the ledger,
the per-turn rule in both sinks, the protection (Edit deny + Bash guard), the stop reason, and the turn-end close that
emits auto_iter chunks before `done`.
Run: cd blave-agent && python3 tests/check_iterate_runtime.py
"""
import io, json, os, re, sys, tempfile, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
WS = tempfile.mkdtemp(prefix="check-iterate-rt-")
os.environ["BLAVE_AGENT_WORKSPACE"] = WS
os.environ.setdefault("BLAVE_AGENT_DB", os.path.join(WS, "session.db"))
os.environ.pop("BLAVE_AGENT_LOCAL", None)
sys.modules["claude_agent_sdk"] = types.ModuleType("claude_agent_sdk")
import agent_turn as at  # noqa: E402

fails = []


def ok(name, fn):
    try:
        cond, detail = fn()
    except Exception as e:
        cond, detail = False, f"{type(e).__name__}: {e}"
    print(("PASS " if cond else "FAIL ") + name + ("" if cond or not detail else f"  → {detail}"))
    if not cond:
        fails.append(name)


sys.path.insert(0, ROOT)
import lib.iterate as li  # noqa: E402
ok("constants match lib/iterate.py (rounds, asked, session length, stops)", lambda: (
    at.ITER_MAX_ROUNDS == li.MAX_ROUNDS and at.ITER_BASIC_ASKED == li.BASIC_ASKED_ROUNDS
    and at.ITER_FULL_SESSION_S == li.FULL_SESSION_S and at._ITER_STOPS == li.STOPS, ""))

local, web, rep = at.LocalSink("desktop-aaaa1111"), at.WebSink("http://x/report", "t", "s1"), at.ReportSink("s1")
ok("no lib/iterate.py in the workspace → no tier (old cloud workspace, audit M4)", lambda: (at.iterate_tier(web, None) is None, ""))
os.makedirs(os.path.join(WS, "lib"))
open(os.path.join(WS, "lib", "iterate.py"), "w").close()
ok("desktop: flag full/basic taken; missing or odd → basic (fail-closed)", lambda: (
    [at.iterate_tier(local, f) for f in ("full", "basic", None, "FULL", "x")] == ["full", "basic", "basic", "basic", "basic"], ""))
ok("cloud (web / Telegram) → full; scheduled report turn → none", lambda: (
    at.iterate_tier(web, "basic") == "full" and at.iterate_tier(rep, "full") is None, ""))


def _ledger():
    led = at.write_iterate_ledger("ab" * 8, "basic", "幫我優化這支")
    disk = json.load(open(os.path.join(WS, "state", "iterate", "ab" * 8 + ".json")))
    full = at.write_iterate_ledger("cd" * 8, "full", "做一支 BTC 均線策略")
    return (led == disk and led["max_rounds"] == 3 and led["user_asked"] and led["deadline"] is None
            and full["max_rounds"] == 10 and full["deadline"] - full["started"] == 1800 and not full["user_asked"]), (led, full)


ok("ledger: basic + 「幫我優化」 → 3 rounds; full → 10 rounds and a 30-minute deadline", _ledger)
ok("ledger: basic without asking → 1 round", lambda: (at.write_iterate_ledger("ef" * 8, "basic", "做一支策略")["max_rounds"] == 1, ""))


def bp(**kw):
    return at.build_prompt("", [], "做一支策略", **kw)


ok("rule in both sinks (TG too) only with a ledger; tier and limit in it", lambda: (
    "基本額度" in bp(iterate={"tier": "basic", "max_rounds": 1}) and "完整額度" in bp(suggest_directive=True, iterate={"tier": "full", "max_rounds": 10})
    and "10 輪" in bp(iterate={"tier": "full", "max_rounds": 10}) and "自動迭代" not in bp() and "自動檢查" not in bp(), ""))
SRC = open(os.path.join(ROOT, "runtime", "agent_turn.py"), encoding="utf-8").read()


def _doc(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def _new_values_only():
    # new parameter values only = Adopt: one backtest, then stop; every doc the agent reads says the same
    runs = next(l for l in _doc("AGENTS.md").splitlines() if l.startswith("- **When the flow runs:**"))
    lib = _doc("references", "lib.md")
    adopt = lib[lib.index("- **Adopt** — "):lib.index("- **Rescan** — ")]
    fork = next(l for l in _doc("references", "marketplace.md").splitlines() if l.startswith("6. **A fork is a draft"))
    got = {
        "AGENTS": "or only new parameter values (`lib.md` › *Adopt*)" in runs,
        "adopt: typed counts, one run, stop": all(w in adopt for w in (
            "typed (「改成 1.5, 1」", "run the backtest once", "report the new stats, stop", "no scan", "no logic change",
            "no `lib.iterate.finish`", "no walk-forward")),
        "adopt: a funded strategy is forked": "Amount > 0 in the order settings → never in place:** fork first" in adopt,
        "adopt: several sets": "never call it the best" in adopt and "then `lib.iterate.finish(name)` before replying" in adopt,
        "adopt: tuning still iterates": "They also ask to tune" in adopt and "the Iteration Brakes flow runs as usual" in adopt,
        "lib.md: nothing is picked on the web": "the user picks on the web" not in lib,
        "marketplace": "a logic change the user asks for starts the Iteration Brakes flow" in fork and "like any logic change" not in fork,
        "strategy-code": "The user is not satisfied → iterate" in _doc("references", "strategy-code.md"),
    }
    return all(got.values()), got


def _tw_first_version():
    # a new Taiwan stock-picking strategy: one backtest, the reply, then the question (Wei 12-30); the per-turn rule and every doc say the same
    title = "Taiwan stock picking: first version"
    runs = next(l for l in _doc("AGENTS.md").splitlines() if l.startswith("- **When the flow runs:**"))
    code = _doc("references", "strategy-code.md")
    sec = code[code.index("## " + title + "\n"):code.index("\n## Steps\n")] if "## " + title in code else ""
    rules = {t: bp(iterate={"tier": t, "max_rounds": n}) for t, n in (("basic", 1), ("full", 10))}
    got = {
        **{f"{t} rule": all(w in r for w in ("新做的台股選股策略,第一次回測跑完就停", "再問要不要繼續改", "「幫我優化」、調到最好、一直改,才接著跑", title)) for t, r in rules.items()},
        "not without a ledger": title not in bp(),
        "AGENTS": "not a new Taiwan stock-picking strategy: one backtest, then ask (`references/strategy-code.md` › *" + title + "*)" in runs,
        "one finished backtest": "One finished backtest, then the reply." in sec and "no parameter scan, no logic change, no walk-forward, no `finish`" in sec,
        "other markets stay": "Not a basket of stocks the user named, a single stock, ETFs only, a futures contract, crypto or another market" in sec,
        "already asked to tune": "「調到最好」, 「幫我優化」, 「一直改到贏 0050」" in sec and "you do not ask" in sec,
        "a poor result": "**A poor result is the answer.**" in sec,
        "checks and costs": "the look-ahead check and the costs (`FEE`) stay in the run" in sec,
        "an unverified look-ahead check is always said": "skipped or passed with a gap" in sec and "always say so, one sentence, on top of the limits below" in sec,
        "a first-run turn keeps its own ending": all("不問要不要繼續改" in at.first_run_rule(fr) for fr in (("official", "1"), ("web", "twstock"), ("scratch", "twstock")))
        and "ends the way that rule says: nothing is asked from here" in sec,
        "nothing to compare with": "nothing in 0050's place" in sec,
        "the button follows the question": "「改這條規則」 / 「先維持這版」" in sec and "`finish` first, then the walk-forward" in sec,
        "compared with what they have": "`python3 -m lib.iterate base <name>`" in sec and "照那一節先登記起點" in at._ITER_TW_PICK,
        **{d: title in _doc("references", d) for d in ("strategy-ideas.md", "reports.md")},
        "the basic button counts as asking to tune": [bool(at._ITER_ASKED_RE.search(m)) for m in ("調參數看看", "要能贏 0050 的")] == [True, False],
        "going on: no pin, in every text": "他下一句說「繼續改」= 要你調,不 pin" in at._ITER_TW_PICK and "with its tier's limits, no `pin`" in sec
        and "Except going on after a first Taiwan stock-picking version (「繼續改」): no pin." in _doc("references", "strategy-ideas.md"),
    }
    return all(got.values()), got


ok("a new Taiwan stock-picking strategy stops at its first backtest and asks; asked to tune → goes on", _tw_first_version)
ok("only new parameter values (typed or picked): one backtest then stop, in every doc that says when to iterate", _new_values_only)
ok("both build_prompt call sites pass iterate=iter_led", lambda: (lambda calls: (
    len(calls) == 2 and all("iterate=iter_led" in c for c in calls), calls))(re.findall(r"prompt = build_prompt\((.*?)\)\n", SRC, re.S)))
ok("the turn id is the ledger's (one id, written before the prompt)", lambda: (
    'turn_env["BLAVE_TURN_ID"] = turn_id' in SRC and SRC.index("write_iterate_ledger(turn_id") < SRC.index("prompt = build_prompt("), ""))
ok("session length: desktop and web 30 min; Telegram ends early enough for the close before the bridge kill (audit M2)",
   lambda: (at.iterate_session_s(local) == 1800 and at.iterate_session_s(web) == 1800
            and at.iterate_session_s(at.TelegramSink("tok", "chat")) + at.ITER_CLOSE_TIMEOUT_S <= at._BRIDGE_KILL_SEC
            and "message, iterate_session_s(sink)," in SRC, ""))
ok("argparse --iter-tier reaches run_turn", lambda: (
    'add_argument("--iter-tier", default=None)' in SRC and "iter_tier=args.iter_tier" in SRC, ""))

ok("Edit deny rules cover lib/iterate.py, the ledger and iterate.json", lambda: (
    all(r in at.PROTECTED_EDIT_RULES for r in ("Edit(/lib/iterate.py)", "Edit(/state/iterate/**)", "Edit(/strategies/**/iterate.json)")), ""))
for cmd, want in [
    ("echo '{}' > strategies/x/iterate.json", True), ("rm state/iterate/abc.json", True), ("sed -i s/1/9/ lib/iterate.py", True),
    ("python3 -c \"open('strategies/x/iterate.json','w').write('{}')\"", True),
    ("cat strategies/x/iterate.json", False), ("python3 -m lib.iterate finish x", False), ("python3 strategies/x/strategy.py > tmp/log 2>&1", False),
]:
    ok(f"iterate_bash_denied({cmd!r}) = {want}", lambda cmd=cmd, want=want: (at.iterate_bash_denied(cmd) is want, ""))
ok("the Bash guard hook chains ITERATE_DENY_REASON", lambda: ("else ITERATE_DENY_REASON if iterate_bash_denied(cmd, ps)" in SRC, ""))

for args, want in [((True, None, False), "user"), ((False, None, True), "time"), ((False, at.FAULT_NO_CREDIT, False), "credit"),
                   ((False, at.FAULT_MAX_TURNS, False), "steps"), ((False, at.FAULT_PARTIAL, False), "fault"), ((False, None, False), "done")]:
    ok(f"iterate_stop{args} = {want}", lambda args=args, want=want: (at.iterate_stop(*args) == want, ""))


def _set_strategies(tid, names):
    p = os.path.join(WS, "state", "iterate", tid + ".json")
    led = json.load(open(p))
    led["strategies"] = names
    json.dump(led, open(p, "w"))


def _close():
    _set_strategies("cd" * 8, ["btc_ma"])
    seen = {}

    class R:
        returncode, stderr = 0, ""
        stdout = "  Iteration finished …\n" + json.dumps([{"tier": "full", "stop": "good", "rounds": 4, "pinned": 1,
                                                          "name": "btc_ma", "restored": 3},
                                                         {"tier": "basic", "stop": "done", "rounds": 1, "pinned": 0, "scanned": 1},
                                                         {"tier": "basic", "stop": "done", "rounds": 0, "pinned": True, "scanned": 2},
                                                         {"tier": "evil", "stop": "done", "rounds": 1}])

    real = at.subprocess.run
    at.subprocess.run = lambda argv, **kw: (seen.update(argv=argv, kw=kw), R)[1]
    out, sent = io.StringIO(), []
    try:
        real_out, sys.stdout = sys.stdout, out
        try:
            got = at.iterate_turn_end(local, "cd" * 8, "user", {"X": "1"})
        finally:
            sys.stdout = real_out
    finally:
        at.subprocess.run = real
    for line in out.getvalue().splitlines():
        if line.startswith("@@BLAVE@@"):
            sent.append(json.loads(line[9:]))
    want = [{"type": "auto_iter", "done": "full.good", "rounds": "4_6", "pinned": 1},   # an older lib: no `scanned`
            {"type": "auto_iter", "done": "basic.done", "rounds": "1", "scanned": 1, "pinned": 0},
            {"type": "auto_iter", "done": "basic.done", "rounds": "0"}]   # anything but 0 / 1 is left out
    return (got == want and [{k: v for k, v in c.items() if k != "session_id"} for c in sent] == want
            and seen["argv"][1:] == ["-m", "lib.iterate", "close-turn", "cd" * 8, "user"]
            and seen["kw"]["cwd"] == at.WORKSPACE and seen["kw"]["env"]["BLAVE_TURN_ID"] == "cd" * 8
            and seen["kw"]["timeout"] == at.ITER_CLOSE_TIMEOUT_S), (got, sent, seen)


ok("turn end: lib closes the turn's sessions; one auto_iter chunk each (bucketed, unknown values dropped)", _close)
ok("pin rule: an idea picked from the agent's own list is not pinned unless the user adds a condition (AGENTS.md says the same)",
   lambda: ("從你列的新策略點子裡挑一個也不 pin,除非他自己加條件;挑的是他自己策略的改良建議,照樣 pin" in at._ITER_PIN_RULE
            and "nor a new strategy you listed, unless they add a condition" in open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8").read(), at._ITER_PIN_RULE))
ok("pin rule: a strategy built because the user asked whether it makes money is pinned (AGENTS.md, lib.md and reports.md say the same)",
   lambda: ("或問這樣做會不會賺(" in at._ITER_PIN_RULE and all(s in " ".join(open(os.path.join(ROOT, *p), encoding="utf-8").read().split()) for p, s in (
       (("AGENTS.md",), "a data series, or asked whether it makes money** ("), (("references", "lib.md"), "the user gave the rules, or asked whether it makes money, and did not also ask to tune them"),
       (("references", "reports.md"), "**Always `python3 -m lib.iterate pin <name>` before the first backtest**"))), at._ITER_PIN_RULE))
ok("pin rule: in a form, what the user typed counts and an option the agent listed does not (AGENTS.md says the same)",
   lambda: ("他在表單裡自己打的做法算,只點了你列的選項不算" in at._ITER_PIN_RULE and "表單的策略類型" not in at._ITER_PIN_RULE
            and "in a form, only what they typed counts, not a picked option" in open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8").read(), at._ITER_PIN_RULE))
ok("pin rule: a number the agent filled in, or an option only picked in a form, is never called the user's rule (lib.md says the same)",
   lambda: ("只有用戶自己給的(打的、貼的、連結、附檔、表單裡自己打的、他原有策略或偏好檔裡的)才叫「你給的」,表單裡只點選的不算" in at._ITER_PIN_RULE and "你補的數字(他只說均線交叉、20/50 是你選的)要說是你選的" in at._ITER_PIN_RULE
            and "Only what the user gave is theirs: typed (in a form too), pasted, linked, attached, or already in their strategy or preferences; an option they only picked in a form is yours." in open(os.path.join(ROOT, "references", "lib.md"), encoding="utf-8").read(), at._ITER_PIN_RULE))
ok("suggestion rule: the flow's own parameter scan is not a suggestion", lambda: ("自動迭代流程裡的參數掃描照跑" in at._SUGGEST_RULE, ""))
ok("no ledger → no close, nothing sent", lambda: (at.iterate_turn_end(local, "99" * 8, "done", {}) == [], ""))


def _chat_only():
    """A turn that opened no session (strategies == []) starts no close-turn: that Python imports pandas, and on a fresh
    desktop install the first load of its native libraries waits ~50 s on the macOS scan, ahead of the reply's save and done."""
    tid = "34" * 8
    at.write_iterate_ledger(tid, "full", "嗨")
    calls = []
    real = at.subprocess.run
    at.subprocess.run = lambda argv, **kw: calls.append(argv)
    try:
        got = at.iterate_turn_end(local, tid, "done", {})
    finally:
        at.subprocess.run = real
    return got == [] and calls == [], (got, calls)


def _chat_only_same_as_lib():
    """the skip is what lib would have done: close_turn on that ledger closes nothing and reports []"""
    from pathlib import Path
    tid = "56" * 8
    at.write_iterate_ledger(tid, "full", "嗨")
    real, out = li._root, io.StringIO()
    li._root = lambda: Path(WS)
    try:
        real_out, sys.stdout = sys.stdout, out
        try:
            got = li.close_turn(tid, "done")
        finally:
            sys.stdout = real_out
    finally:
        li._root = real
    return got == [] and out.getvalue().strip() == "[]", (got, out.getvalue())


ok("chat-only turn (no session opened): no close-turn subprocess", _chat_only)


def _chat_only_case(tid, write):
    """ledger written by write(path); returns (what iterate_turn_end returned, the close-turn argvs it started)"""
    path = os.path.join(WS, "state", "iterate", tid + ".json")
    at.write_iterate_ledger(tid, "full", "嗨")
    write(path)
    calls = []

    class R:
        returncode, stderr, stdout = 0, "", "[]"

    def run(argv, **kw):
        calls.append(argv)
        return R
    real, out = at.subprocess.run, io.StringIO()
    at.subprocess.run = run
    try:
        real_out, sys.stdout = sys.stdout, out
        try:
            got = at.iterate_turn_end(local, tid, "done", {})
        finally:
            sys.stdout = real_out
    finally:
        at.subprocess.run = real
    return got, calls


def _edit(**kw):
    def write(path):
        led = json.load(open(path))
        led.update(kw)
        for k in [k for k, v in kw.items() if v is _DROP]:
            del led[k]
        json.dump(led, open(path, "w"))
    return write


_DROP = object()


def _chat_only_flags():
    """runner rerunning unchanged code opens no session but still flags the backtest (lib/runner _flag_backtest): the skip
    returns those flags, not []"""
    got, calls = _chat_only_case("78" * 8, _edit(flags=["no_source"]))
    return got == [{"type": "bt_flagged", "why": "no_source"}] and calls == [], (got, calls)


def _no_strategies_key():
    got, calls = _chat_only_case("9a" * 8, _edit(strategies=_DROP))
    return len(calls) == 1 and calls[0][1:4] == ["-m", "lib.iterate", "close-turn"], (got, calls)


def _bad_ledger():
    def corrupt(path):
        open(path, "w").write("{not json")
    got, calls = _chat_only_case("bc" * 8, corrupt)
    return len(calls) == 1 and calls[0][1:4] == ["-m", "lib.iterate", "close-turn"], (got, calls)


def _unreadable_ledger():
    real = at.atomic_file.load_json

    def denied(path, **kw):
        if path.endswith("de" * 8 + ".json"):
            raise PermissionError(13, "Permission denied", path)
        return real(path, **kw)
    at.atomic_file.load_json = denied
    try:
        got, calls = _chat_only_case("de" * 8, lambda path: None)
    finally:
        at.atomic_file.load_json = real
    return len(calls) == 1 and calls[0][1:4] == ["-m", "lib.iterate", "close-turn"], (got, calls)


ok("chat-only turn with flags: the skip still returns the turn's bt_flagged, no subprocess", _chat_only_flags)
ok("ledger without a strategies key: not skipped, lib closes it", _no_strategies_key)
ok("corrupt ledger JSON: not skipped, lib closes it", _bad_ledger)
ok("unreadable ledger: not skipped, lib closes it", _unreadable_ledger)
ok("…and lib's close-turn on that ledger returns [] (skip changes nothing)", _chat_only_same_as_lib)


def _flags(close_ok):
    """spec agent-no-synthetic-klines §6: the turn's bt_flagged values (lib/runner → lib.iterate.flag_backtest) leave as one
    chunk each, read before the close (its quiet rerun is not this turn's backtest), sent whether or not the close worked."""
    tid = "12" * 8
    led = at.write_iterate_ledger(tid, "full", "做一支策略")
    led["flags"] = ["no_source", "nomatch", "evil", None, "no_source"] + ["nomatch"] * 30
    led["strategies"] = ["btc_ma"]   # a session to close: the mocked close below reports one
    json.dump(led, open(os.path.join(WS, "state", "iterate", tid + ".json"), "w"))
    seen_flags = []

    class R:
        returncode, stderr, stdout = 0, "", json.dumps([{"tier": "full", "stop": "done", "rounds": 2}])

    def run(argv, **kw):
        seen_flags.append(json.load(open(os.path.join(WS, "state", "iterate", tid + ".json"))).get("flags"))
        led2 = dict(led, flags=led["flags"] + ["no_source"])   # the close's own rerun flags after the read
        json.dump(led2, open(os.path.join(WS, "state", "iterate", tid + ".json"), "w"))
        if not close_ok:
            raise OSError("no python")
        return R
    real = at.subprocess.run
    at.subprocess.run = run
    out = io.StringIO()
    try:
        real_out, sys.stdout = sys.stdout, out
        try:
            got = at.iterate_turn_end(local, tid, "done", {})
        finally:
            sys.stdout = real_out
    finally:
        at.subprocess.run = real
    sent = [json.loads(x[9:]) for x in out.getvalue().splitlines() if x.startswith("@@BLAVE@@")]
    flags = [{"type": "bt_flagged", "why": w} for w in ["no_source", "nomatch", "no_source"] + ["nomatch"] * 15]
    want = flags + ([{"type": "auto_iter", "done": "full.done", "rounds": "2_3"}] if close_ok else [])
    return (got == want and [{k: v for k, v in c.items() if k != "session_id"} for c in sent] == want
            and len(seen_flags) == 1), (got, sent)


ok("turn end: bt_flagged chunks from the ledger (first 20 entries, unknown values dropped), before auto_iter", lambda: _flags(True))
ok("…sent even when the close fails", lambda: _flags(False))
def _mc_note(*notes, tid="34" * 8, ledger=True):
    """what lib writes for the turn → the chunks the runtime reads back"""
    path = os.path.join(WS, "state", "iterate", tid + ".json")
    if ledger:
        at.write_iterate_ledger(tid, "full", "搬策略")
    old, root = os.environ.get("BLAVE_TURN_ID"), li._root
    os.environ["BLAVE_TURN_ID"], li._root = tid, lambda: li.Path(WS)
    try:
        for ev, v in notes:
            li.note_mc(ev, v)
    finally:
        li._root = root
        os.environ.pop("BLAVE_TURN_ID") if old is None else os.environ.__setitem__("BLAVE_TURN_ID", old)
    return at.mc_chunks(tid) if os.path.exists(path) else None


def _mc():
    I, D = "mc_import", "mc_data"
    c = lambda k, r: {"type": k, "r": r}  # noqa: E731
    cases = [
        ([(I, "read")] * 3 + [(D, "ok")] * 2, [c(I, "read"), c(D, "ok")]),      # one per event, however many calls
        ([(I, "unread"), (I, "read")], [c(I, "partial")]),
        ([(I, "read"), (I, "partial"), (I, "read")], [c(I, "partial")]),
        ([(I, "partial"), (I, "unread")], [c(I, "partial")]),                    # something was read
        ([(I, "unread")] * 2, [c(I, "unread")]),
        ([(D, "refused"), (D, "ok")], [c(D, "refused")]),
        ([(D, "none")], [c(D, "none")]),
        ([(I, "TWF.TXF"), (I, None), ("other", "read")], []),                    # nothing but the listed values gets in
    ]
    got = [_mc_note(*n) for n, _ in cases]
    path = os.path.join(WS, "state", "iterate", "34" * 8 + ".json")
    json.dump(dict(json.load(open(path)), mc={I: "my_strategy", D: ["ok"], "x": "read"}), open(path, "w"))
    return (got == [w for _, w in cases] and at.mc_chunks("34" * 8) == []
            and _mc_note((I, "read"), tid="58" * 8, ledger=False) is None), got


def _mc_sent():
    got, calls = _chat_only_case("57" * 8, _edit(mc={"mc_import": "partial", "mc_data": "ok"}, flags=["no_source"]))
    return got == [{"type": "bt_flagged", "why": "no_source"}, {"type": "mc_import", "r": "partial"}, {"type": "mc_data", "r": "ok"}] and calls == [], (got, calls)


ok("mc_import / mc_data: one value per turn, listed values only, nothing outside a turn", _mc)
ok("…sent at the turn's end, also when nothing was backtested", _mc_sent)
ok("mc values match lib/iterate.py; shell: same-name telemetry, not sent to the window", lambda: (
    at._MC_EVENTS == li.MC_EVENTS and all(f'if (c && c.type === "{e}") {{ tm().track("{e}", {{ r: c.r }}); continue; }}' in open(os.path.join(ROOT, "shell", "main.js"), encoding="utf-8").read() for e in li.MC_EVENTS), ""))
ok("bt_flagged values and cap match lib/iterate.py", lambda: (at._BT_FLAGS == li.BT_FLAGS and at._BT_FLAGS_MAX == li.BT_FLAGS_MAX, ""))


def _pings(stop):
    """audit 0.1.59 M1: the shell kills a runtime silent for STOP_KILL_MS (5 s) after Stop; the close runs after
    turn_stop's pings ended, so the runtime pings by itself while it waits (every gap < 2 s, like turn_stop)."""
    import time as _t

    class R:
        returncode, stderr, stdout = 0, "", "[]"

    _set_strategies("cd" * 8, ["btc_ma"])
    real, sent = at.subprocess.run, []
    at.subprocess.run = lambda argv, **kw: (_t.sleep(3.2), R)[1]
    sink = at.LocalSink("desktop-bbbb2222")
    sink._send = lambda c: sent.append((_t.monotonic(), c))
    t0 = _t.monotonic()
    try:
        at.iterate_turn_end(sink, "cd" * 8, stop, {})
    finally:
        at.subprocess.run = real
    times = [t0] + [t for t, c in sent if c == {"type": "ping"}]
    return len(times) - 1, max(b - a for a, b in zip(times, times[1:] + [_t.monotonic()]))


ok("stopped turn: pings while the close runs (≥ 2 in 3.2 s, every gap < 2 s against the shell's 5 s)", lambda: (
    lambda n, gap: (n >= 2 and gap < 2.0, (n, gap)))(*_pings("user")))
ok("…a turn that was not stopped sends no ping (the shell kills only after Stop)", lambda: (_pings("done")[0] == 0, ""))
SHELL_MAIN = open(os.path.join(ROOT, "shell", "main.js"), encoding="utf-8").read()
ok("the shell's silence limit is still the 5 s this ping rhythm is built for", lambda: ("const STOP_KILL_MS = 5000;" in SHELL_MAIN, ""))
ok("close runs before finalize (auto_iter before done), whatever ended the turn", lambda: (
    SRC.index("iterate_turn_end(sink, turn_id, iterate_stop(stopped, fault_code, wall_expired)") < SRC.index("reply_text = sink.finalize()"), ""))

MAIN = open(os.path.join(ROOT, "shell", "main.js"), encoding="utf-8").read()
TEL = open(os.path.join(ROOT, "shell", "telemetry.js"), encoding="utf-8").read()
ok("shell: --iter-tier from account_status.iterate_tier (Blave AI), own engine full, unknown basic", lambda: (
    '"--iter-tier", iterTier,' in MAIN and 'const iterTier = !useBlave ? "full" : lastAcct && Date.now() - lastAcct.at <= ACCT_FRESH_MS && lastAcct.body.iterate_tier === "full" ? "full" : "basic";' in MAIN, ""))
ok("shell: bt_flagged chunk → bt_flagged telemetry, not sent to the window", lambda: (
    'if (c && c.type === "bt_flagged") { tm().track("bt_flagged", { why: c.why }); continue; }' in MAIN, ""))
ok("shell: auto_iter chunk → auto_iter_done／auto_iter_rounds, not sent to the window", lambda: (
    'if (c && c.type === "auto_iter") { tm().track("auto_iter_done", { r: c.done }); tm().track("auto_iter_rounds", { n: c.rounds }); continue; }' in MAIN, ""))
ok("telemetry.js whitelists exactly the runtime's values", lambda: (lambda m, r: (
    bool(m) and re.findall(r'"([^"]+)"', m.group(1)) == [f"{t}.{x}" for t in at.ITER_TIERS for x in at._ITER_STOPS]
    and bool(r) and re.findall(r'"([^"]+)"', r.group(1)) == ["0", "1", "2_3", "4_6", "7_10"], ""))(
    re.search(r"auto_iter_done: \{ r: \[([^\]]*)\] \}", TEL), re.search(r"auto_iter_rounds: \{ n: \[([^\]]*)\] \}", TEL)))

print()
print("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
