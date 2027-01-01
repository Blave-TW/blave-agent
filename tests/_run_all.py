"""tests/run_all.sh 的本體:並行跑 check_*.py / check_*.js,結果落檔再彙總。

結束碼只由「每支實際的結果」決定:排定的每一支都要有結果,有一支非 0、逾時或訊號收掉,整體就是 1;
一支都沒排到也是 1。輸出照排定順序(py、js 各自字母序),跟 -P 幾條、誰先跑完無關。
整支 SKIP(輸出只有 SKIP 行:旁邊沒有 api／web 樹時斷言歸零的那種)不算綠,另外計數;
綠的測試裡有 SKIP 行也計數,Electron 段(run_all 一律不起)分開講。

每支有自己的 process group、TMPDIR、輸出檔。TMPDIR 目錄名用流水號:macOS 的 unix socket 路徑上限 104 字元。
整次的暫存目錄結束時(含 Ctrl-C)整個刪掉:很多測試用 tempfile 建了目錄沒收,在這一層收比逐支補 finally 可靠。
自己組 env、沒帶 TMPDIR 給子行程的測試,子行程會落到 /tmp,這層收不到。

環境:PATH 最前面放假 crontab(真的 crontab 在 Mac 上掛過 4 分半,測試也不該碰到人的排程);
BLAVE_HOME 沒設就指到暫存目錄;BLAVE_TEST_WINDOW 一律清掉;GIT_OPTIONAL_LOCKS=0 讓並行的 git status 不搶 index.lock。
"""
import argparse
import concurrent.futures
import importlib.util
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIMEOUT = int(os.environ.get("BLAVE_TEST_TIMEOUT") or 600)
TAIL = 25

# 先開跑最長的,長尾才不會全擠在最後。check_coinw_exec 四支只排前兩支:四支同時跑,一支要 415 秒。數字來自 2026-11-01 序列實測;順序舊了只是慢一點,不影響結果
LONGEST = """
check_coinw_exec.py check_coinw_exec_2.py
check_flatten_tw_parked_book_sinopac_3.py check_flatten_tw_parked_book_president_3.py
check_first_signal_fuzz.py check_president_lib.py check_self_ledger_qty.py
check_version_matrix.py check_shell_relay.js check_shell_browser_verify_outcome.js
check_paper_scenarios.py check_demo_routing.py check_twstock_bulk_fetch.py
check_stats_refresh_command.py check_shell_codex_login.js check_restore_command.py
check_local_daemon_windows.py check_shell_relay_api_responses.js check_rejoin_stale_state.py
check_shell_start_one_chain.js check_start_reconciler_accounts.py
""".split()

# 並行段跑完才一支一支跑。原因寫在這:拿掉一支之前先確認資源不再共用
SERIAL = {
    "check_reconcile_unconfirmed_bingx.py": "RSS 量到 1.4–6.1 GB,別跟其他測試一起吃記憶體",
    "check_exec_test_grid.py": "斷言全表 1 秒內算完,機器忙就假紅(-P 8 量到 2.2 秒)",
    "check_exit_levels.py": "新舊版耗時比值上限 15%,兩邊量的當下負載不同就假紅(load 50 量到 16%)",
    "check_turn_stop.py": "斷言回合幾秒內收掉,機器忙就假紅(-P 8 量到 3.3 秒)",
    "check_shell_portfolio.js": "斷言毫秒級的順序與上限,機器忙就假紅(load 180 量到 134ms 對上限 60ms)",
    "check_local_daemon_chain.py": "等 reconciler 收掉有時限,機器忙就假紅(-P 8、load 75 量到收不掉)",
    "check_tw_lots.py": "斷言查價在 TW_CLOSE_BUDGET_S 內交回,機器忙就假紅(-P 8、load 75)",
    "check_shell_codex_login.js": "LOGIN_CHECK_MS 寫死 2 秒、假 CLI 是真 shell,機器忙就逾時(16 份並行可重現)",
}

# 發版閘門(--release-gate):shell/tools/release.js 打包前、~/.claude/blave-tools/runtime_publish.py 每次發 runtime 前跑的那一組(在 HEAD 的 clone 上跑,沒有 .env),只跑 check_*.py。
# live_*(真帳號驗收)、redteam*(打真的模型)、live_testnet_scenarios.py(在測試網真下單)不叫 check_,本來就不在裡面;
# check_live_testnet_guards.py 只驗那支腳本的護欄、不連網,留著。下面是 check_*.py 裡還要排除的,一支一個理由。
# 加進閘門的測試不准下單、不准連真帳號:不確定就先列在這裡
RELEASE_EXCLUDE = {
    "check_codex_mcp_live.py": "要真的 Codex CLI(CODEX_BIN 或 BLAVE_HOME 裡裝好的那顆),發版機上整支 SKIP;動 codex_engine 時手動跑",
}
# 每支上限:check_first_signal_fuzz.py 單獨跑 275 秒、-P 4 load 8 時超過 360 秒(2026-12-04 稽核量到),上限同預設
RELEASE_TIMEOUT = 600
# 閘門給測試的環境只留這些(其餘的憑證、token 一律不帶);BLAVE_HOME 一律指到暫存目錄
RELEASE_ENV = {"PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "LANG", "BLAVE_API_DIR", "BLAVE_WEB_DIR", "BLAVE_SPECS_DIR",
               "BLAVE_VENDOR_PYTHON"}   # 隨包直譯器:clone 裡沒有 shell/vendor(gitignore),release.js pythonGate 從 repo 找到就帶進來
RELEASE_DEPS = ("requests", "pandas", "numpy")

ELECTRON_SKIP = "SKIP (set BLAVE_TEST_WINDOW=1"
SKIP_LINE = re.compile(r"\s*SKIP\b")
running = {}
stopping = threading.Event()


def plan(words, gate=False):
    names = sorted(os.listdir(os.path.join(REPO, "tests")))
    if gate:
        return [n for n in names if n.startswith("check_") and n.endswith(".py") and n not in RELEASE_EXCLUDE]
    ordered = [n for ext in (".py", ".js") for n in names if n.startswith("check_") and n.endswith(ext)]
    return [n for n in ordered if not words or any(w in n for w in words)]


def fake_bin(root):
    d = os.path.join(root, "bin")
    os.mkdir(d)
    path = os.path.join(d, "crontab")
    with open(path, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return d


def kill_group(pgid):
    try:
        os.killpg(pgid, signal.SIGKILL)
    except OSError:
        pass


def classify(rc, timed_out, output):
    lines = [x for x in output.splitlines() if x.strip()]
    skips = [x for x in lines if SKIP_LINE.match(x)]
    if timed_out or rc != 0:
        return "FAIL", skips
    if lines and len(skips) == len(lines):
        return "SKIP", skips
    return "PASS", skips


def run_one(name, index, root, env, jobs):
    out_path, tmp = os.path.join(root, f"{index}.out"), os.path.join(root, str(index))
    os.mkdir(tmp)
    cmd = [sys.executable if name.endswith(".py") else "node", os.path.join("tests", name)]
    with open(out_path, "wb") as out:
        if stopping.is_set():
            return {"name": name, "state": "FAIL", "skips": [], "note": "沒跑(中斷)", "output": ""}
        p = subprocess.Popen(cmd, cwd=REPO, env=dict(env, TMPDIR=tmp, FUZZ_JOBS=str(min(jobs, 4))),
                             stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        running[name] = p.pid
        if stopping.is_set():
            kill_group(p.pid)
        timed_out = False
        try:
            rc = p.wait(TIMEOUT)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_group(p.pid)
            rc = p.wait()
        except BaseException:
            # Ctrl-C／SIGTERM 落在這裡(序列段沒有 pool 那層代收):先收掉這支,暫存目錄才能刪
            kill_group(p.pid)
            raise
    running.pop(name, None)
    # 測試留下的背景子行程不能活到下一支:這個 group 是上面 start_new_session 開的,不會殺到別人
    kill_group(p.pid)
    with open(out_path, encoding="utf-8", errors="replace") as f:
        output = f.read()
    state, skips = classify(rc, timed_out, output)
    note = f"逾時 {TIMEOUT} 秒" if timed_out else f"exit {rc}" if rc else ""
    shutil.rmtree(tmp, ignore_errors=True)
    os.remove(out_path)
    return {"name": name, "state": state, "skips": skips, "note": note, "output": output}


def report(r, quiet=False):
    electron = sum(ELECTRON_SKIP in x for x in r["skips"])
    if r["state"] == "PASS":
        other = len(r["skips"]) - electron
        if quiet:
            # 閘門模式綠的不印,但有段落沒驗到的要點名
            for x in (x for x in r["skips"] if ELECTRON_SKIP not in x):
                print(f"PASS {r['name']}  段落 SKIP:{x.strip()[4:].strip()}")
            return
        print(f"PASS {r['name']}" + (f"  (SKIP {other} 段)" if other else ""))
    elif r["state"] == "SKIP":
        print(f"SKIP {r['name']}  {r['skips'][0].strip()[4:].strip()}")
    else:
        print(f"FAIL {r['name']}" + (f"  ({r['note']})" if r["note"] else ""))
        lines = r["output"].splitlines()
        tail = TAIL * 3 if quiet else TAIL
        if quiet:   # 尾巴之前的 FAIL 行也帶出來,才看得到是哪一項
            for line in (x for x in lines[:-tail] if re.match(r"\s*FAIL\b", x)):
                print("    " + line)
        for line in lines[-tail:]:
            print("    " + line)
    sys.stdout.flush()


def main():
    ap = argparse.ArgumentParser(prog="run_all.sh", add_help=True)
    ap.add_argument("-P", "--jobs", type=int, default=int(os.environ.get("BLAVE_TEST_JOBS") or 4))
    ap.add_argument("--release-gate", action="store_true",
                    help="發版閘門:check_*.py 去掉 RELEASE_EXCLUDE、每支上限 RELEASE_TIMEOUT 秒、環境只留 RELEASE_ENV、"
                         "缺 RELEASE_DEPS 就停、整支 SKIP 也算不過、綠的只印段落 SKIP")
    ap.add_argument("words", nargs="*", help="只跑檔名含任一片段的")
    a = ap.parse_args()
    if a.jobs < 1:
        ap.error("-P 至少 1")
    if a.release_gate and a.words:
        ap.error("--release-gate 跑整組,不接檔名片段")
    global TIMEOUT
    if a.release_gate:
        TIMEOUT = RELEASE_TIMEOUT
        missing_deps = [m for m in RELEASE_DEPS if importlib.util.find_spec(m) is None]
        if missing_deps:
            print(f"發版閘門:直譯器 {sys.executable} 缺 {' / '.join(missing_deps)}(缺套件會假紅);"
                  "用 PYTHON=<裝好依賴的 venv>/bin/python,不退回別的 python")
            return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    tests = plan(a.words, a.release_gate)
    if not tests:
        print("一支都沒排到:0 綠不算過")
        return 1
    root = os.path.realpath(tempfile.mkdtemp(prefix="blave-tests."))
    base = {k: v for k, v in os.environ.items() if k in RELEASE_ENV or k.startswith("LC_")} if a.release_gate else os.environ
    env = dict(base, TMPDIR=root, GIT_OPTIONAL_LOCKS="0", PATH=fake_bin(root) + os.pathsep + os.environ["PATH"])
    if a.release_gate:
        env["BLAVE_HOME"] = os.path.join(root, "blave-home")
    env.setdefault("BLAVE_HOME", os.path.join(root, "blave-home"))
    env.pop("BLAVE_TEST_WINDOW", None)
    env["BLAVE_CLOCK_PROBE"] = "0"   # a reconciler / flatten run as __main__ here never asks the real api for a clock sample

    def on_term(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, on_term)

    order = {n: i for i, n in enumerate(tests)}
    head = [n for n in LONGEST if n in order and n not in SERIAL]
    rest = [n for n in tests if n not in head and n not in SERIAL]
    results, printed = {}, 0

    def flush():
        nonlocal printed
        while printed < len(tests) and tests[printed] in results:
            report(results[tests[printed]], a.release_gate)
            printed += 1

    try:
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            futures = [pool.submit(run_one, n, order[n], root, env, a.jobs) for n in head + rest]
            try:
                for fut in concurrent.futures.as_completed(futures):
                    r = fut.result()
                    results[r["name"]] = r
                    flush()
            except KeyboardInterrupt:
                # pool 收尾會等還在跑的那幾支:先收掉,不然 Ctrl-C 要等到它們跑完
                stopping.set()
                for pgid in list(running.values()):
                    kill_group(pgid)
                raise
        for n in tests:
            if n in SERIAL:
                results[n] = run_one(n, order[n], root, env, a.jobs)
                flush()
    except KeyboardInterrupt:
        print("\n中斷")
        return 130
    finally:
        shutil.rmtree(root, ignore_errors=True)

    missing = [n for n in tests if n not in results]
    count = {s: sum(r["state"] == s for r in results.values()) for s in ("PASS", "FAIL", "SKIP")}
    partial = sum(r["state"] == "PASS" and any(ELECTRON_SKIP not in x for x in r["skips"]) for r in results.values())
    electron = sum(any(ELECTRON_SKIP in x for x in r["skips"]) for r in results.values())
    print()
    print(f"{len(tests)} 支:{count['PASS']} 綠 / {count['FAIL']} 紅 / {count['SKIP']} 整支 SKIP(沒驗到,不算綠)")
    print(f"綠的裡面:{partial} 支有段落 SKIP、{electron} 支的 Electron 段沒跑(run_all 不起 Electron)")
    if count["SKIP"]:
        print("整支 SKIP:" + " ".join(n for n in tests if results[n]["state"] == "SKIP"))
    if missing:
        print("沒有結果:" + " ".join(missing))
    if count["FAIL"]:
        print("紅:" + " ".join(n for n in tests if results[n]["state"] == "FAIL"))
    if a.release_gate and count["SKIP"]:
        print("發版閘門:整支 SKIP 等於沒驗到,不放行(補齊環境,或把它連同理由列進 RELEASE_EXCLUDE)")
        return 1
    return 1 if count["FAIL"] or missing else 0


if __name__ == "__main__":
    sys.exit(main())
