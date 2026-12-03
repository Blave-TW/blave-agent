"""The interpreter the desktop app ships (shell/vendor/python-*, fetched by shell/fetch-python.sh): the collection
script's child runs under it, and its built-in modules differ from a dev venv's (spec data-sources-scripts §7.2,
稽核 P1-1). Looked up in this tree, then in the main checkout of a worktree. None = not fetched here."""
import glob
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def find():
    env = os.environ.get("BLAVE_VENDOR_PYTHON")
    if env and os.path.isfile(env):
        return env
    roots = [ROOT]
    try:
        common = subprocess.run(["git", "-C", ROOT, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, timeout=10).stdout.strip()
        if common:
            roots.append(os.path.dirname(common))
    except (OSError, subprocess.SubprocessError):
        pass
    for r in roots:
        for pat in ("shell/vendor/python-*/bin/python3", "shell/vendor/python-*/python.exe"):
            hits = sorted(glob.glob(os.path.join(r, pat)))
            if hits:
                return hits[0]
    return None
