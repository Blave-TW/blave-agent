"""A real agent turn for the checks: the real runtime/agent_turn.py with a stand-in engine that runs one command, as its
shell tool would. What that command sees of the turn (BLAVE_TURN_PID, …) is what the runtime handed it: a check never
sets a turn variable for a tool itself, or it would pass on a lock that no real turn takes. No model, no network. Not a
check itself."""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE_SRC = '''
import json, os, subprocess, sys
sys.stdin.read()
def say(**k): print(json.dumps(k), flush=True)
say(type="thread.started", thread_id="t")
with open(os.environ["TOOL_OUT"] + ".log", "w") as log:   # a file, not a pipe: what the tool leaves running does not hold the turn
    rc = subprocess.run(json.loads(os.environ["TOOL"]), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                        **({} if os.name == "nt" else {"start_new_session": True})).returncode
with open(os.environ["TOOL_OUT"] + ".tmp", "w") as f:
    json.dump(rc, f)
os.replace(os.environ["TOOL_OUT"] + ".tmp", os.environ["TOOL_OUT"])
say(type="item.completed", item={"id": "m1", "type": "agent_message", "text": "done"})
say(type="turn.completed", usage={"input_tokens": 1, "output_tokens": 1})
'''
# what a tool of the turn inherited, then it stays until the check ends the turn
SHOW = ("import json, os, sys, time\nprint(json.dumps({k: v for k, v in os.environ.items() if k.startswith('BLAVE_TURN')}), flush=True)\n"
        "while not os.path.exists(sys.argv[1]):\n    time.sleep(0.05)\n")
_kit, _n = {}, [0]


def kit():
    """{dir, bin, sdk, engine}: the stand-in engine, a crontab that does nothing and an SDK stub, made once."""
    if _kit:
        return _kit
    d = tempfile.mkdtemp(prefix=f"bt-{os.getpid()}-turn-")
    atexit.register(shutil.rmtree, d, True)
    bin_, sdk = os.path.join(d, "bin"), os.path.join(d, "sdk")
    os.makedirs(bin_)
    os.makedirs(sdk)
    with open(os.path.join(sdk, "claude_agent_sdk.py"), "w") as f:
        f.write("".join(f"class {n}:\n    def __init__(self, *a, **k): self.__dict__.update(k)\n" for n in (
            "ClaudeAgentOptions", "AssistantMessage", "TextBlock", "ToolUseBlock", "ThinkingBlock", "ResultMessage", "ClaudeSDKClient")))
    if os.name == "nt":
        with open(os.path.join(d, "engine.py"), "w") as f:
            f.write(ENGINE_SRC)
        engine = os.path.join(bin_, "codex.cmd")
        with open(engine, "w") as f:
            f.write(f'@"{sys.executable}" "{os.path.join(d, "engine.py")}" %*\r\n')
    else:
        engine = os.path.join(bin_, "codex")
        for path, text in ((engine, f"#!{sys.executable}\n" + ENGINE_SRC), (os.path.join(bin_, "crontab"), "#!/bin/sh\nexit 0\n")):
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, 0o755)
    _kit.update(dir=d, bin=bin_, sdk=sdk, engine=engine)
    return _kit


def turn(ws, argv, env, telegram=False):
    """Start a conversation in workspace `ws` whose one tool call is `argv`: as the desktop shell and the cloud bridge start
    one (they give a stop file), or as runtime/telegram_bridge.py does (none). `env`: the launcher's, with no BLAVE_TURN_*
    of its own and a proxy on a closed port (tests/_flatten_world.ENV). -> the turn's process; told() for what came of it."""
    k = kit()
    _n[0] += 1
    home = os.path.join(k["dir"], f"home{_n[0]}")
    os.makedirs(home)
    assert not any(x.startswith("BLAVE_TURN") for x in env), "the launcher's environment already has a turn's variables"
    with open(os.path.join(home, "turn.log"), "w") as log:
        p = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "runtime", "agent_turn.py"), f"chat{os.getpid()}x{_n[0]}", "go",
             *(("--telegram-chat-id=1",) if telegram else ("--delivery", "local")), "--engine", "codex", "--codex-bin", k["engine"]],
            cwd=ws, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **({} if os.name == "nt" else {"start_new_session": True}),
            env={**env, "no_proxy": "", "NO_PROXY": "", "PATH": k["bin"] + os.pathsep + env.get("PATH", os.environ["PATH"]), "PYTHONPATH": k["sdk"],
                 "BLAVE_AGENT_WORKSPACE": str(ws), "BLAVE_AGENT_STATE": home, "BLAVE_AGENT_DB": os.path.join(home, "s.db"),
                 **({"BLAVE_TELEGRAM_TOKEN": "x"} if telegram else {"BLAVE_AGENT_LOCAL": "1", "BLAVE_TURN_INTERRUPT_FILE": os.path.join(home, "stop")}),
                 "TOOL": json.dumps(argv), "TOOL_OUT": os.path.join(home, "tool")})
    p.ws, p.home, p.tool = ws, home, os.path.join(home, "tool")
    return p


def said(p):
    """What the turn's tool has printed so far."""
    try:
        with open(p.tool + ".log", encoding="utf-8", errors="replace") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def lines(p, n=1, timeout=90):
    """The first `n` JSON lines the tool (and what it started) printed, once they are there. A turn that ended short of them
    fails with what there is and the turn's own output."""
    end = time.time() + timeout
    while True:
        over = p.poll() is not None
        got = [x for x in said(p).rpartition("\n")[0].splitlines() if x.startswith("{")]
        if len(got) >= n:
            return [json.loads(x) for x in got[:n]]
        if over or time.time() > end:
            with open(os.path.join(p.home, "turn.log"), encoding="utf-8", errors="replace") as f:
                raise AssertionError(f"the turn's tool printed {len(got)} of {n} lines: {said(p)[-1500:]!r} / {f.read()[-1500:]}")
        time.sleep(0.02)


def first(p, timeout=90):
    return lines(p, 1, timeout)[0]


def told(p, timeout=300):
    """Wait for the turn to end. -> (the tool's exit code, what it printed); (None, the turn's own output) if it never ran."""
    p.wait(timeout=timeout)
    if os.path.exists(p.tool):
        with open(p.tool) as f:
            return json.load(f), said(p)
    with open(os.path.join(p.home, "turn.log"), encoding="utf-8", errors="replace") as f:
        return None, f.read()


class Live:
    """A turn that stays open, for a check that calls the code under test in its own process: `env` is what a tool of that
    turn inherited, to be put on as it is. end() closes the turn."""

    def __init__(self, ws, env, telegram=False):
        self._go = os.path.join(kit()["dir"], f"end{_n[0] + 1}")
        self._p = turn(ws, [sys.executable, "-c", SHOW, self._go], env, telegram)
        self.env = first(self._p)
        atexit.register(self.end)

    def end(self):
        open(self._go, "w").close()
        try:
            self._p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self._p.kill()
