"""Write-then-replace without following a pre-planted symlink.

The runtime writes into directories the agent can also write (the workspace, and
on most machines state/ too). A fixed temp name (`path + ".tmp"`) lets the agent
park a symlink there first; `open(tmp, "w")` then writes through it to anywhere
the runtime's user can write — with agent-controlled content (.env kept lines,
log tails). Audit 2026-10-02 N1, runtime side.

`replacing` creates the temp under a random name with O_CREAT|O_EXCL (fails on an
existing name, symlink or not), writes it, and `os.replace`s it over `path` —
replace swaps the directory entry, so a symlink at `path` is replaced, not
written through. Only a temp this call created is ever removed.

On Windows the replace is retried for about 1.25 s on PermissionError (WinError 5): a reader
that opened the target without FILE_SHARE_DELETE (CPython's open, Defender scanning the file)
makes it fail for milliseconds, and a lost status write strands whatever flag it was clearing.
The reader's side of that window (open() while another process's replace swaps the file) raises
PermissionError too: read_retry / load_json wait it out with the same delays.
"""
import contextlib
import json
import os
import re
import secrets
import shutil
import stat
import time

_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)

# = lib/winreplace.REPLACE_RETRY_DELAYS (lib/ and runtime/ ship on separate channels). POSIX: no retry.
REPLACE_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.5) if os.name == "nt" else ()


def replace_retry(src, dst):
    for delay in REPLACE_RETRY_DELAYS:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            time.sleep(delay)
    os.replace(src, dst)


def read_retry(read, *args, **kwargs):
    """= lib/winreplace.read_retry. Only PermissionError: a missing file stays FileNotFoundError."""
    for delay in REPLACE_RETRY_DELAYS:
        try:
            return read(*args, **kwargs)
        except PermissionError:
            time.sleep(delay)
    return read(*args, **kwargs)


def _load_json(path, open_kw):
    with open(path, **open_kw) as f:
        return json.load(f)


def load_json(path, **open_kw):
    """json.load(open(path, **open_kw)), the open inside the retry."""
    return read_retry(_load_json, path, open_kw)


def load_json_for_update(path, **open_kw):
    """The JSON object a read-modify-write starts from: {} when the file does not exist; a file
    that does not parse or is not an object is set aside as <path>.corrupt and {} returned (it
    would otherwise block every later write); still locked after the retries → raises, write
    nothing."""
    try:
        doc = load_json(path, **open_kw)
    except FileNotFoundError:
        return {}
    except ValueError:
        doc = None
    if isinstance(doc, dict):
        return doc
    replace_retry(path, path + ".corrupt")
    return {}


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def read_bytes(path):
    return read_retry(_read_bytes, path)


def _read_head(path, n):
    with open(path, "rb") as f:
        return f.read(n)


def read_version(path):
    """A VERSION file's text, None when missing, unreadable or empty. Only the first 64 bytes:
    the workspace one is agent-writable and read on every report. utf-8-sig: a BOM left by a
    Windows editor would otherwise make the version look invalid to the api."""
    try:
        return read_retry(_read_head, path, 64).decode("utf-8-sig").strip() or None
    except (OSError, ValueError):
        return None


@contextlib.contextmanager
def replacing(path, mode="w", *, perm=None, prepare=None, replace=None, **open_kw):
    """`with replacing(path) as f: json.dump(doc, f)` — same file object as
    `open(tmp, mode, **open_kw)`, same newline translation on Windows.

    perm=None → created like open() (0o666 minus umask). An int → created with it
    and fchmod'ed to exactly it (POSIX). prepare(tmp) runs after the write, before
    the replace (Windows ACLs). replace(tmp, path) defaults to replace_retry."""
    d, base = os.path.split(path)
    tmp = os.path.join(d, f".{base}.{secrets.token_hex(6)}.tmp")
    fd = os.open(tmp, _FLAGS, 0o666 if perm is None else perm)
    try:
        if perm is not None and hasattr(os, "fchmod"):
            os.fchmod(fd, perm)
        f = os.fdopen(fd, mode, **open_kw)
    except BaseException:
        os.close(fd)
        _drop(tmp)
        raise
    try:
        with f:
            yield f
        if prepare is not None:
            prepare(tmp)
        (replace or replace_retry)(tmp, path)
    except BaseException:
        _drop(tmp)
        raise


_APPEND = (os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
           | getattr(os, "O_BINARY", 0))


def _fdopen(fd, mode, open_kw):
    try:
        return os.fdopen(fd, mode, **open_kw)
    except BaseException:
        os.close(fd)
        raise


def _win_append_fd(path):
    """O_APPEND on Windows is the C runtime's: it seeks, then writes, and a child given the handle as its stdout does not
    even seek, so two processes on one log write over each other. A handle that may append but not write (FILE_GENERIC_WRITE
    less FILE_WRITE_DATA) makes the system put every write at the end, the children's too."""
    import ctypes
    import msvcrt
    from ctypes import wintypes
    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    handle = create(os.fspath(path), 0x120116 & ~0x2, 0x3, None, 4, 0x80, None)   # share read|write, OPEN_ALWAYS, NORMAL
    if handle in (None, wintypes.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    return msvcrt.open_osfhandle(handle, _APPEND)


def open_append(path, mode="ab", **open_kw):
    """`open(path, "a"/"ab")` that refuses a symlink at `path` (O_NOFOLLOW; Windows has no
    such flag, and a file symlink there needs a privilege). Usable as Popen stdout, by several processes at once."""
    if os.name == "nt":
        try:
            return _fdopen(_win_append_fd(path), mode, open_kw)
        except OSError:   # a close-all is started with this file as its log: the way before is better than not starting
            pass
    return _fdopen(os.open(path, _APPEND, 0o666), mode, open_kw)


def append_line(path, text, encoding="utf-8"):
    with open_append(path, "a", encoding=encoding) as f:
        f.write(text)


def open_truncate(path, mode="wb", **open_kw):
    """`open(path, "w"/"wb")` for a file that must be readable while it is written (a log a
    child process streams into): truncates in place like open(), but refuses a symlink."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_BINARY", 0), 0o666)
    try:
        return os.fdopen(fd, mode, **open_kw)
    except BaseException:
        os.close(fd)
        raise


# replacing() names its temps .<name>.<12 hex>.tmp; shell/wsfile.js uses .<name>.<12 hex> (no suffix)
_OWN_RE = re.compile(r"^\..+\.[0-9a-f]{12}\.tmp$")
_SHELL_RE = re.compile(r"^\..+\.[0-9a-f]{12}$")


def is_own_temp(name):
    return bool(_OWN_RE.match(name))


def sweep_stale(directory, older_than_s=600, only=None):
    """Remove temps a killed writer left behind (a crash between write and replace): regular
    files in replacing()'s naming, older than `older_than_s` — a live writer's temp is seconds
    old. `only="<name>"` narrows to that target's temps and also takes shell/wsfile.js's
    suffix-less ones (kept to a named target: that shape is too plain to sweep a whole dir by).
    Returns the count removed."""
    n = 0
    now = time.time()
    try:
        names = os.listdir(directory)
    except OSError:
        return 0
    for name in names:
        if only is None:
            if not _OWN_RE.match(name):
                continue
        elif not (name.startswith("." + only + ".") and (_OWN_RE.match(name) or _SHELL_RE.match(name))):
            continue
        p = os.path.join(directory, name)
        try:
            st = os.lstat(p)
            if stat.S_ISREG(st.st_mode) and now - st.st_mtime >= older_than_s:
                os.unlink(p)
                n += 1
        except OSError:
            pass
    return n


def sweep_runtime_temps(workspace, state_dir):
    """At runtime start: the directories the runtime replaces files in, plus the .env temps
    (shell and runtime) at the workspace root. <base>/credentials holds the vault temps — a
    killed bind leaves a plaintext password there; a directory this identity cannot list
    (an ACL) is skipped like a missing one. Each strategy's folder too: a first state.json, a run's cost."""
    n = sweep_stale(workspace, only=".env")
    try:
        with os.scandir(os.path.join(workspace, "strategies")) as it:
            strategies = [e.path for e in it if e.is_dir(follow_symlinks=False)]
    except OSError:
        strategies = []
    for d in (workspace, os.path.join(workspace, "manager"), os.path.join(workspace, "state"),
              os.path.join(workspace, "state", "heartbeat"), os.path.join(workspace, "reports"),
              state_dir, os.path.join(os.path.dirname(os.path.abspath(workspace)), "credentials"), *strategies):
        n += sweep_stale(d)
    return n


def touch(path):
    """Create-or-bump-mtime without following a symlink at `path`."""
    fd = os.open(path, _APPEND, 0o666)
    try:
        if os.utime in os.supports_fd:
            os.utime(fd)
        else:
            os.utime(path)
    finally:
        os.close(fd)


class SafeDir:
    """A directory under `root`, reached without following a symlink anywhere below `root`.

    For the runtime's deletes and moves inside agent-writable trees (reports/sent, reports/):
    swapping `sent` or `reports` for a symlink must not turn "keep the newest 20" into
    "delete someone's documents". POSIX: one O_NOFOLLOW open per component, then every
    operation is relative to the final fd, so a later swap changes nothing. Windows has no
    dir_fd: the resolved path must stay under root at open time (junctions need no privilege
    there, so the check matters; a swap after it is not covered)."""

    def __init__(self, root, path, create=False):
        rel = os.path.relpath(path, root)
        parts = [] if rel == "." else rel.split(os.sep)
        if any(p in ("", os.pardir) for p in parts):
            raise OSError(f"{path} is not under {root}")
        self.path = path
        self.fd = None
        if os.rename in os.supports_dir_fd and hasattr(os, "O_DIRECTORY"):
            flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                for part in parts:
                    try:
                        nfd = os.open(part, flags, dir_fd=fd)
                    except FileNotFoundError:
                        if not create:
                            raise
                        with contextlib.suppress(FileExistsError):  # a second uploader got there first
                            os.mkdir(part, dir_fd=fd)
                        nfd = os.open(part, flags, dir_fd=fd)
                    os.close(fd)
                    fd = nfd
            except BaseException:
                os.close(fd)
                raise
            self.fd = fd
        else:
            real_root = os.path.realpath(root)
            if create and not os.path.isdir(path):
                cur = root
                for part in parts:
                    cur = os.path.join(cur, part)
                    if not os.path.realpath(cur).startswith(real_root + os.sep):
                        raise OSError(f"{cur} resolves outside {root}")
                    if not os.path.isdir(cur):
                        with contextlib.suppress(FileExistsError):
                            os.mkdir(cur)
            if not os.path.lexists(path):
                raise FileNotFoundError(path)  # same as the POSIX branch: callers treat it as "nothing there"
            real = os.path.realpath(path)
            if real != real_root and not real.startswith(real_root + os.sep):
                raise OSError(f"{path} resolves outside {root}")
            if not os.path.isdir(real):
                raise NotADirectoryError(path)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def _at(self, name):
        if os.sep in name or (os.altsep and os.altsep in name) or name in ("", os.curdir, os.pardir):
            raise ValueError(f"not a plain name: {name!r}")
        return (name, {"dir_fd": self.fd}) if self.fd is not None else (os.path.join(self.path, name), {})

    def listdir(self):
        return os.listdir(self.fd if self.fd is not None else self.path)

    def lstat(self, name):
        p, kw = self._at(name)
        return os.stat(p, follow_symlinks=False, **kw)

    def remove(self, name):
        p, kw = self._at(name)
        os.unlink(p, **kw)

    def move_in(self, src, name):
        """os.replace(src, <this dir>/name) — the destination side never follows a symlink."""
        p, kw = self._at(name)
        os.replace(src, p, **({"dst_dir_fd": self.fd} if self.fd is not None else {}))

    def rmtree(self, name):
        """Remove the real directory `name` here and everything in it; a symlink entry
        (here or anywhere below) is never followed. Missing / not a directory → no-op."""
        try:
            st = self.lstat(name)
        except FileNotFoundError:
            return
        if not stat.S_ISDIR(st.st_mode):
            return
        if self.fd is None:
            shutil.rmtree(os.path.join(self.path, name))
            return
        _rmtree_fd(self.fd, name)


def _rmtree_fd(parent, name):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0), dir_fd=parent)
    try:
        for e in os.scandir(fd):
            if e.is_dir(follow_symlinks=False):
                _rmtree_fd(fd, e.name)
            else:
                os.unlink(e.name, dir_fd=fd)
    finally:
        os.close(fd)
    os.rmdir(name, dir_fd=parent)


def _drop(tmp):
    with contextlib.suppress(OSError):
        os.remove(tmp)
