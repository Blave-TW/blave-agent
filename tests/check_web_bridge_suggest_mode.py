"""工作頁的 suggest_mode 通道(spec suggest-next-step-v2 §2.3):瀏覽器 context.suggest_mode → api 原樣轉 →
web_bridge 收進佇列 entry → run_agent_turn 只在 reduced / off 時帶 --suggest-mode=…,normal 與怪值都不帶
(agent_turn.py 的 argparse 有 choices,怪值帶過去整輪 exit 2)。
Run: cd blave-agent && .venv/bin/python tests/check_web_bridge_suggest_mode.py
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))

_tmp = tempfile.mkdtemp(prefix="check-wb-suggest-")
STATE = os.path.join(_tmp, "state")
os.makedirs(STATE)
os.environ.update({
    "BLAVE_AGENT_BASE": _tmp,
    "BLAVE_AGENT_STATE": STATE,
    "BLAVE_AGENT_WORKSPACE": os.path.join(_tmp, "ws"),
    "BLAVE_AGENT_MODEL_PREFS": os.path.join(STATE, "model_prefs.json"),
    "BLAVE_AGENT_WEB_QUEUE": os.path.join(STATE, "web_queue.json"),
})
os.environ.pop("BLAVE_PROXY_TOKEN", None)

import web_bridge as wb  # noqa: E402

failures = []


def check(label, ok, detail=""):
    print(("  PASS  " if ok else "  FAIL  ") + label + ("" if ok else f"  {detail!r}"))
    if not ok:
        failures.append(label)


wb.ack_message = lambda mid: None
wb._post_chunk = lambda chunk, log=False: None


def ingest(mid, ctx):
    wb._queues.clear()
    wb._seen.clear()
    wb._ingest({"type": "user_message", "message_id": mid, "session_id": "s1", "content": "hi", "context": ctx})
    return (wb._queues.get("s1") or [None])[-1]


check("context.suggest_mode 收進佇列 entry", ingest("m1", {"suggest_mode": "reduced"}).get("suggest_mode") == "reduced")
check("舊版 web 沒送 → entry 是 None", ingest("m2", {}).get("suggest_mode") is None)


class FakeProc:
    returncode = 0

    def poll(self):
        return 0


cmds = {}
real = wb.subprocess.Popen
try:
    for mode in ("reduced", "off", "normal", None, "off --help", 3):
        wb.subprocess.Popen = lambda cmd, *a, _m=mode, **kw: (cmds.__setitem__(_m, cmd), FakeProc())[1]
        wb.run_agent_turn("s1", "hi", suggest_mode=mode)
finally:
    wb.subprocess.Popen = real


def flags(m):
    return [a for a in cmds[m] if a.startswith("--suggest-mode")]


check("reduced → --suggest-mode=reduced(單一 argv、在 -- 之前)",
      flags("reduced") == ["--suggest-mode=reduced"] and cmds["reduced"].index("--suggest-mode=reduced") < cmds["reduced"].index("--"))
check("off → --suggest-mode=off", flags("off") == ["--suggest-mode=off"])
check("normal、沒送、怪值都不帶", all(flags(m) == [] for m in ("normal", None, "off --help", 3)), cmds)

src = open(os.path.join(ROOT, "runtime", "web_bridge.py"), encoding="utf-8").read()
check("_worker 把 entry 的 suggest_mode 交給 run_agent_turn", 'suggest_mode=entry.get("suggest_mode")' in src)

# agent 出題卡的能力旗標(spec clarify-form-v2 C7 版本搭配):context.form_ask 只認 True 本身,其他值當沒送;
# 舊頁面只帶 clarify_form → 不畫卡(runtime 接文字版)
check("context.form_ask: true → entry True", ingest("m3", {"form_ask": True}).get("form_ask") is True)
check("缺／false／怪值／只帶舊的 clarify_form → entry False",
      all(ingest(f"m4{i}", ctx).get("form_ask") is False
          for i, ctx in enumerate(({}, {"form_ask": False}, {"form_ask": "true"}, {"form_ask": 1}, {"clarify_form": True}))))
cf = {}
try:
    for val in (True, False, None, "true", 1):
        wb.subprocess.Popen = lambda cmd, *a, _v=val, **kw: (cf.__setitem__(repr(_v), cmd), FakeProc())[1]
        wb.run_agent_turn("s1", "hi", form_ask=val)
finally:
    wb.subprocess.Popen = real
check("True → argv 帶 --form-ask(在 -- 之前)",
      "--form-ask" in cf["True"] and cf["True"].index("--form-ask") < cf["True"].index("--"), cf["True"])
check("False／None／怪值不帶 --form-ask;任何值都不再帶 --clarify-form",
      all("--form-ask" not in cf[k] for k in ("False", "None", "'true'", "1"))
      and all("--clarify-form" not in v for v in cf.values()), cf)
check("_worker 把 entry 的 form_ask 交給 run_agent_turn", 'form_ask=entry.get("form_ask")' in src)

# 答案鈕的能力旗標(spec chat-answer-buttons §10.5):context.answer_buttons 同樣只認 True 本身
check("context.answer_buttons: true → entry True", ingest("m5", {"answer_buttons": True}).get("answer_buttons") is True)
check("答案鈕:缺／false／怪值 → entry False",
      all(ingest(f"m6{i}", ctx).get("answer_buttons") is False
          for i, ctx in enumerate(({}, {"answer_buttons": False}, {"answer_buttons": "true"}, {"answer_buttons": 1}))))
ab = {}
try:
    for val in (True, False, None, "true", 1):
        wb.subprocess.Popen = lambda cmd, *a, _v=val, **kw: (ab.__setitem__(repr(_v), cmd), FakeProc())[1]
        wb.run_agent_turn("s1", "hi", answer_buttons=val)
finally:
    wb.subprocess.Popen = real
check("True → argv 帶 --answer-buttons(在 -- 之前)",
      "--answer-buttons" in ab["True"] and ab["True"].index("--answer-buttons") < ab["True"].index("--"), ab["True"])
check("False／None／怪值不帶 --answer-buttons",
      all("--answer-buttons" not in ab[k] for k in ("False", "None", "'true'", "1")), ab)
check("_worker 把 entry 的 answer_buttons 交給 run_agent_turn", 'answer_buttons=entry.get("answer_buttons")' in src)

shutil.rmtree(_tmp, ignore_errors=True)
if failures:
    sys.exit(f"{len(failures)} failed")
print("all passed")
