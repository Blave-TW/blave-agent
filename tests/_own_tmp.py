"""One temp folder for a whole test run: whatever it and its children make under TMPDIR goes when it ends, red or stopped too.
use() before the first tempfile call. What a run killed outright (SIGKILL) left goes with the next one. Same rules: _own_tmp.js.

BLAVE_KEEP_TMP=1 keeps the folder and prints where it is. Not for tests/live_*: what those leave is of a real account."""
import atexit
import os
import re
import shutil
import signal
import sys
import tempfile
import threading
import time

_mine = None


def _sweep(tmp, now):
    """Delete what runs that were killed left: named after a process that is gone, untouched for an hour."""
    for name in os.listdir(tmp):
        m, path = re.match(r"(?:bt|flat-turn)-(\d+)-", name), os.path.join(tmp, name)
        try:
            if not m or now - os.stat(path).st_mtime < 3600:
                continue
            os.kill(int(m.group(1)), 0)
        except ProcessLookupError:
            shutil.rmtree(path, True)
        except (OSError, OverflowError):   # another's process, the folder went meanwhile, or a number too long for a pid
            pass


def use():
    """The folder. Its name is short: a unix socket's path may have 104 characters on macOS."""
    global _mine
    if _mine:
        return _mine
    if os.name == "posix":   # on Windows os.kill(pid, 0) ends the process
        _sweep(tempfile.gettempdir(), time.time())
    keep, owner = os.environ.get("BLAVE_KEEP_TMP") == "1", os.getpid()
    path = _mine = tempfile.mkdtemp(prefix="bt-keep-" if keep else f"bt-{owner}-")
    tempfile.tempdir = path
    os.environ.update(dict.fromkeys(("TMPDIR", "TEMP", "TMP"), path))

    def clean():
        if os.getpid() != owner:   # a fork of it
            return
        if keep:
            print(f"(temp folder kept: {path})", file=sys.stderr)
        else:
            shutil.rmtree(path, True)

    def stopped(sig, frame):
        clean()
        signal.signal(sig, signal.SIG_DFL)   # and end as if this had not been here
        os.kill(os.getpid(), sig)

    atexit.register(clean)
    if threading.current_thread() is threading.main_thread():
        for sig in (getattr(signal, n, None) for n in ("SIGTERM", "SIGHUP", "SIGALRM")):
            if sig is not None and signal.getsignal(sig) == signal.SIG_DFL:
                signal.signal(sig, stopped)
    return path
