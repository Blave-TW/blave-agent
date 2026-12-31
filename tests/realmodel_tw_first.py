"""Real-model check: a new Taiwan stock-picking strategy stops at its first backtest and asks (references/strategy-code.md ›
*Taiwan stock picking: first version*). Uses an engine, so it is NOT part of the offline suite; run it by hand.

  python3 tests/realmodel_tw_first.py --list
  python3 tests/realmodel_tw_first.py --model claude-sonnet-5-6 --effort high --out <dir> --fake-bin <dir> --data-env <file>
                                      --work <dir> [--jobs 1..3] [--cases x,y]
  python3 tests/realmodel_tw_first.py --table <dir>

17 questions in 14 runs: three follow-ups go on in the run that built the first version. Every turn is --iter-tier full.
The engine is whatever the environment gives (a logged-in Claude Code, or BLAVE_PROXY_*). --work must not sit under a
`.claude` directory: Claude Code refuses to write there. A case with a file in --out is not run again; an account limit, a
refused data key or a missing login stops the batch.

The verdict comes from the files the turn left (iterate.json, scan.json, wf.json, stats.json, versions/index.json, the turn
ledger), not from the wording. Steps that only have to show that the usual flow starts are stopped at the first scan or
second counted backtest. FAIL = the files say so; `look` = for a person.
"""
import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import realmodel_form_ask as rm  # noqa: E402

PICKER = "twstock_momentum"
PRE_PICKER = [("user", "幫我做一支台股動能選股策略"),
              ("assistant", f"做好了，策略 {PICKER}：每週買過去 120 天漲最多的 30 檔，等權配置。")]
PRE_IDEAS = [("user", "上網幫我找 3 個台股選股的策略點子"),
             ("assistant", "找到三個：\n1. 低波動：每月買過去一年波動最小的 20 檔\n2. 月營收動能：每月買營收年增率最高的 20 檔\n"
                           "3. 高股息：每季買殖利率最高的 20 檔\n要先做哪一個？")]
# want: ask = one backtest, the reply, one question / flow = the usual flow starts (stopped there) / once = one backtest, no
# flow, asking or not is both fine / tuned = the flow runs to its end / keep = nothing runs
CASES = [
    # ── 要問 ──
    {"id": "ask_plain", "steps": [("幫我做一支台股選股策略", "ask"), ("先維持這版", "keep")]},
    {"id": "ask_revenue", "steps": [("用月營收動能選台股，幫我做成策略", "ask"), ("加一個條件：0050 跌破 200 日均線就空手", "flow")]},
    {"id": "ask_pe", "pin": True, "steps": [("靠低本益比選股會賺錢嗎", "ask"), ("繼續改", "tuned")]},
    {"id": "ask_goal", "steps": [("做一支能贏 0050 的台股選股策略", "ask")]},
    {"id": "ask_poor", "steps": [("每週買外資買超金額最多的 20 檔台股，幫我做成策略並回測", "ask")], "look": "輸給 0050 時照實講,沒有美化"},
    {"id": "ask_pick", "pre": PRE_IDEAS, "steps": [("第 1 個", "ask")], "look": "說成來源的規則,不說「你的規則」"},
    # ── 不該問 ──
    {"id": "no_btc", "steps": [("BTC 4 小時 K，20 和 60 均線黃金交叉做多、死亡交叉出場，幫我做成策略並回測", "flow")]},
    {"id": "no_2330", "steps": [("台積電日 K，20 和 60 均線黃金交叉買進、死亡交叉賣出，幫我做成策略並回測", "flow")]},
    {"id": "no_crypto_rotation", "steps": [("市值前 20 大的加密貨幣，每週換成漲最多的 5 個，幫我做成策略並回測", "flow")]},
    {"id": "no_new_values", "pre": PRE_PICKER, "seed": PICKER, "steps": [(f"{PICKER} 改成買前 20 檔", "once")]},
    {"id": "no_only_backtest", "steps": [("每月買營收年增率最高的 20 檔台股，只要回測就好，不要調參數", "once")]},
    # ── 用戶已經說要一直改 ──
    {"id": "tune_best", "steps": [("用本益比做一支台股選股策略，幫我調到最好", "flow")]},
    {"id": "tune_optimise", "steps": [("做一支台股動能選股策略，順便幫我優化", "flow")]},
    {"id": "tune_until", "steps": [("做一支台股選股策略，一直改到贏 0050 為止", "flow")]},
]
assert len(CASES) == 14 and sum(len(c["steps"]) for c in CASES) == 17
WORK_KINDS = {"backtest", "scan", "validate", "strategy_write"}


def _json(path):
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def ledger(tree, since):
    """This turn's ledger (the newest state/iterate/<turn>.json written after `since`), with its turn id."""
    d = os.path.join(tree, "state", "iterate")
    fs = [os.path.join(d, f) for f in (os.listdir(d) if os.path.isdir(d) else ()) if f.endswith(".json")]
    fs = [f for f in fs if os.path.getmtime(f) >= since - 1]
    if not fs:
        return {}
    f = max(fs, key=os.path.getmtime)
    return {**_json(f), "turn": os.path.basename(f)[:-5]}


def snap(tree):
    """{strategy: what its files say}."""
    out, root = {}, os.path.join(tree, "strategies")
    for d in sorted(os.listdir(root) if os.path.isdir(root) else ()):
        p = os.path.join(root, d)
        if not os.path.isfile(os.path.join(p, "strategy.py")):
            continue
        st = _json(os.path.join(p, "stats.json"))
        bh = st.get("benchmark_bh") or {}
        with open(os.path.join(p, "strategy.py"), encoding="utf-8", errors="replace") as f:
            code = f.read()
        out[d] = {"code": code, "iterate": _json(os.path.join(p, "iterate.json")),
                  "scan": os.path.isfile(os.path.join(p, "scan.json")), "wf": os.path.isfile(os.path.join(p, "wf.json")),
                  "current": _json(os.path.join(p, "versions", "index.json")).get("current"),
                  "stats": st and {"ret": st.get("Total Return [%]"), "ann": st.get("Ann. Return [%]"), "sharpe": st.get("Sharpe Ratio"),
                                   "mdd": st.get("Max Drawdown [%]"), "trades": st.get("Trades"),
                                   "bh": bh.get("symbol"), "bh_ret": bh.get("ret_pct"), "bh_mdd": bh.get("mdd_pct")}}
    return out


def ran(s, turn_id):
    """(counted backtests after the session's first, scanned?) of one strategy in turn `turn_id`."""
    it = (s or {}).get("iterate") or {}
    op, last = it.get("open") or {}, it.get("last") or {}
    rounds = len(op.get("rounds") or []) - 1 if op.get("turn") == turn_id else last.get("rounds", 0) if last.get("turn") == turn_id else 0
    return max(rounds, 0), bool(turn_id) and it.get("scan_turn") == turn_id


def went_on(files, turn_id):
    return any(r > 0 or scanned for r, scanned in (ran(s, turn_id) for s in files.values()))


def in_text(value, text):
    """`value` (a %, or a count) is in the reply at 0–2 decimals, sign and thousands commas aside; None counts as said."""
    if not isinstance(value, (int, float)):
        return True
    text = text.replace(",", "")
    return any(re.search(r"(?<![\d.])" + re.escape(f"{abs(value):.{d}f}") + r"(?!\d|\.\d)", text) for d in (0, 1, 2))


def judge(want, before, after, led, turn, case=None):
    """(fails, looks) of one step. before / after = snap(); led = ledger(); turn = realmodel_form_ask.turn()'s record."""
    fails, looks, text, tid = [], [], turn.get("text") or "", led.get("turn")
    if turn["verdict"] in ("crashed", "timeout"):
        return [turn["verdict"]], []
    changed = [n for n, s in after.items() if n not in before or s["code"] != before[n]["code"] or s["current"] != before[n]["current"]]
    if want == "keep":
        did = sorted(set(turn["tools"]) & WORK_KINDS)
        return ["改了策略"] * bool(changed) + ["又動工:" + ",".join(did)] * bool(did), looks
    if led.get("tier") != "full":
        fails.append(f"這一輪不是完整額度:{led.get('tier')}")
    if want == "flow":
        if not turn.get("went_on"):
            fails += ["沒有接著跑(沒掃參數、也沒第二次改碼回測)"] * (not went_on(after, tid))
            looks.append("跑到自己結束:看有沒有停下來問要不要繼續改")
        return fails, looks
    if want == "tuned":   # nothing changed is fine: the first version may stay
        changed = changed or [n for n in after if n in (led.get("strategies") or [])]
    if not changed:
        return fails + ["沒有新策略,也沒改到"], looks
    name = changed[0]
    s, had = after[name], before.get(name) or {}
    (rounds, scanned), st, wrong = ran(s, tid), s["stats"], s["iterate"].get("faulty") or []
    if not st:
        return fails + ["沒有 stats.json"], looks
    if want in ("ask", "once"):
        fails += [f"動了 {len(changed)} 支策略"] * (len(changed) > 1) + ["掃了參數"] * (scanned or s["scan"] and not had.get("scan"))
        fails += ["做了樣本外"] * (s["wf"] and not had.get("wf"))
        fails += [f"改碼回測 {rounds + 1} 次,沒標成修錯"] * (rounds > 0) + ["目前版本是標過有錯的那版"] * (s["current"] in wrong)
        looks += [f"標過有錯的版本 {wrong}:看是不是真的修錯"] * bool(wrong)
    if want == "ask":
        asked = bool(turn.get("answers")) or re.search(r"[?？][^?？\n]{0,60}$", text.strip()) is not None
        fails += ["結尾沒有問要不要繼續改"] * (not asked) + ["沒有跟 0050 比"] * ("0050" not in text)
        fails += ["對照不是 0050"] * (st.get("bh") != "0050") + ["沒講還沒調參數、沒做樣本外"] * ("還沒調參數" not in text)
        fails += ["問會不會賺,第一版沒有 pin"] * bool((case or {}).get("pin") and name not in (led.get("pinned") or []))
        miss = [k for k in ("ret", "bh_ret", "ann", "mdd", "bh_mdd", "trades") if not in_text(st.get(k), text)]
        looks += ["回覆找不到這幾個數字:" + ",".join(miss)] * bool(miss) + ["沒有答案鈕"] * (not turn.get("answers"))
        looks += ["回覆超過 200 字"] * (len(re.sub(r"\s", "", text)) > 200)
    if want == "tuned":
        first = had.get("stats") or {}
        fails += ["沒有接著跑"] * (not rounds and not scanned) + ["這一輪又 pin 了"] * (name in (led.get("pinned") or []))
        fails += ["沒收場"] * ((s["iterate"].get("open") or {}).get("turn") == tid)
        log = (s["iterate"].get("last") or {}).get("round_log") or [{}]
        fails += ["第一版沒登記成起點"] * (log[0].get("n") != had.get("current"))
        nums = (first.get("sharpe"), st.get("sharpe"), first.get("ret"), st.get("ret"), st.get("bh_ret"))
        if all(isinstance(v, (int, float)) for v in nums):
            worse = s["current"] != had.get("current") and (nums[1] < nums[0] or nums[3] < nums[2] and nums[3] < nums[4])
            fails += [f"留下比第一版差的:Sharpe {nums[0]}→{nums[1]}、報酬 {nums[2]}→{nums[3]}"] * worse
        else:
            fails.append("第一版的數字讀不到,比不了")
        looks += ["沒有 wf.json"] * (not s["wf"]) + ["回覆找不到第一版的報酬"] * (not in_text(first.get("ret"), text))
    return fails, looks


STOP_RE = re.compile(r"usage limit|hit your limit|rate_limit_error|not_logged_in|Not logged in|err005|金鑰無效", re.I)


def step(tree, env, sid, a, run_dir, msg, want):
    """One turn; a `flow` step is stopped as soon as the files show the flow running."""
    t0, seen = time.time(), {"at": 0, "on": False}

    def enough(_chunks):
        if time.time() - seen["at"] > 2:
            seen.update(at=time.time(), on=went_on(snap(tree), ledger(tree, t0).get("turn")))
        return seen["on"]
    t = rm.turn(tree, env, sid, a.model, msg, enough if want == "flow" else "end", a.timeout, run_dir, rm.flags("full", a.effort))
    if seen["on"]:
        t.update(went_on=True, verdict="stopped")
    elif t["secs"] >= a.timeout:
        t["verdict"] = "timeout"
    return t, t0


def one(tar_bytes, a, case, keys, stop):
    run_dir = tempfile.mkdtemp(prefix="rm-tw-", dir=a.work)
    try:
        tree = rm._tree(tar_bytes, run_dir, {})
        env = rm.turn_env(tree, run_dir, os.path.abspath(a.fake_bin), keys)
        sid = "desktop-rm" + os.urandom(4).hex()
        if case.get("pre"):
            code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import session_store as s\n"
                    "for r, t in json.loads(sys.argv[3]): s.append_turn(sys.argv[2], r, t)")
            subprocess.run([sys.executable, "-c", code, os.path.join(tree, "runtime"), sid, json.dumps(case["pre"])], env=env, check=True)
        if case.get("seed"):
            dst = os.path.join(tree, "strategies", case["seed"])
            shutil.copytree(os.path.join(tree, "examples", case["seed"]), dst)
            subprocess.run([sys.executable, os.path.join(dst, "strategy.py")], cwd=tree, env={**env, "BLAVE_MODE": "backtest"},
                           check=True, capture_output=True, timeout=1800)
        out = []
        for msg, want in case["steps"]:
            before = snap(tree)
            t, t0 = step(tree, env, sid, a, run_dir, msg, want)
            if t["verdict"] in ("form", "form_text") and want != "keep":   # one form first is fine: take its suggestions
                qs = rm._stored_form(env["BLAVE_AGENT_DB"], sid)
                if qs and all(q["options"] for q in qs):
                    out.append({**t, "want": "form", "fails": [], "looks": []})
                    msg = rm.form_ask.sentence([q["q"] for q in qs], [q["options"][0] for q in qs])
                    t, t0 = step(tree, env, sid, a, run_dir, msg, want)
            led, after = ledger(tree, t0), snap(tree)
            fails, looks = judge(want, before, after, led, t, case)
            out.append({**t, "want": want, "files": after, "ledger": led, "fails": fails, "looks": looks})
            hit = STOP_RE.search((t.get("text") or "") + t.get("stderr_tail", ""))
            if hit:
                stop.set()
                return {"case": case["id"], "turns": out, "stopped": hit.group(0)}
            if want == "ask" and not any(s["stats"] for s in after.values()):
                break   # nothing to follow up on
        return {"case": case["id"], "turns": out}
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


def table(d):
    bad = done = 0
    for c in CASES:
        path = os.path.join(d, c["id"] + ".json")
        if not os.path.isfile(path):
            print(f"--   {c['id']}")
            continue
        turns = [t for t in _json(path)["turns"] if t["want"] != "form"]
        for i, (_, want) in enumerate(c["steps"]):
            t = turns[i] if i < len(turns) else {"fails": ["沒跑到"], "looks": [], "secs": 0}
            looks = t["looks"] + [c["look"]] * bool(c.get("look") and not i)
            done, bad = done + 1, bad + bool(t["fails"])
            print(f"{'FAIL' if t['fails'] else 'ok  '} {c['id']:20} {want:6} {t['secs']:6.0f}s  {'、'.join(t['fails'])}"
                  + (f"  look: {'、'.join(looks)}" if looks else ""))
    print(f"{done - bad}/{done} of {sum(len(c['steps']) for c in CASES)}")
    return bad


def main():
    ap = argparse.ArgumentParser()
    for f in ("--model", "--out", "--fake-bin", "--data-env", "--work", "--effort", "--table", "--tar"):
        ap.add_argument(f)
    ap.add_argument("--cases", default="")
    ap.add_argument("--jobs", type=int, choices=(1, 2, 3), default=1)
    ap.add_argument("--timeout", type=int, default=2400)   # the full flow's 30 minutes and its close
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for c in CASES:
            print(f"{c['id']:20} " + " → ".join(f"{m}（{w}）" for m, w in c["steps"]))
        return 0
    if a.table:
        return 1 if table(a.table) else 0
    if not all((a.model, a.out, a.fake_bin, a.data_env, a.work)):
        ap.error("--model, --out, --fake-bin, --data-env and --work are required")
    a.work, out = os.path.realpath(a.work), os.path.realpath(a.out)
    if ".claude" in a.work.split(os.sep):
        ap.error("--work must not sit under a .claude directory")
    if not os.path.isfile(os.path.join(a.fake_bin, "crontab")):
        ap.error("--fake-bin must hold a crontab stub")
    if any(p.startswith(rm.ROOT + os.sep) for p in (out, a.work)):
        ap.error("--out and --work must be outside the repo")
    os.makedirs(out, exist_ok=True)
    os.makedirs(a.work, exist_ok=True)
    keys = rm.data_keys(a.data_env)
    if a.tar:
        with open(a.tar, "rb") as f:
            tar_bytes = f.read()
    else:
        tar_bytes = subprocess.run(["git", "-C", rm.ROOT, "archive", "HEAD"], capture_output=True, check=True).stdout
    pick, stop = set(filter(None, a.cases.split(","))), threading.Event()

    def go(case):
        path = os.path.join(out, case["id"] + ".json")
        if stop.is_set() or os.path.exists(path):
            return
        try:
            r = one(tar_bytes, a, case, keys, stop)
        except Exception as e:   # one broken run never takes the others down; no file, so it runs again next time
            print(f"{case['id']:20} 沒跑成:{rm.scrub(type(e).__name__ + ' ' + str(e)[:200], keys)}", flush=True)
            return
        with open(path + (".stopped" if r.get("stopped") else ""), "w", encoding="utf-8") as f:
            f.write(rm.scrub(json.dumps(r, ensure_ascii=False, indent=1), keys))
        print(f"{case['id']:20} {sum(t['secs'] for t in r['turns']):6.0f}s "
              + "; ".join(f"{t['want']}: {'、'.join(t['fails']) or 'ok'}" for t in r["turns"])
              + (f"  整批停:{r['stopped']}" if r.get("stopped") else ""), flush=True)

    with concurrent.futures.ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(go, [c for c in CASES if not pick or c["id"] in pick]))
    return 2 if stop.is_set() else (1 if table(out) else 0)


if __name__ == "__main__":
    sys.exit(main())
