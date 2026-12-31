"""
Codex engine for the desktop shell: run one `codex exec --json` turn and feed its JSONL
events into the same sink the Claude path uses. Only reached via
`agent_turn.py --engine codex`; the fleet never imports this module's code path.

Event shapes are taken from the Codex source, not from observation alone
(codex-rs/exec/src/exec_events.rs + event_processor_with_jsonl_output.rs, checked against
codex-cli 0.155.0-alpha.9). Three things there are easy to get wrong:
  - a top-level `error` event is NOT terminal — Codex keeps running after it (retry /
    reconnect notices take this path). Only `turn.failed` ends the turn; `error` is kept as
    the message to raise with if the process then dies without one.
  - an item of type `error` is a warning (config warning, deprecation, model rerouted).
  - `exec --json` has no text deltas: an agent_message arrives whole at item.completed.

Multi-turn: every turn is `--ephemeral` and context comes from our own session store via
build_prompt — never `exec resume <thread_id>`. Using both would feed the history twice;
ours is the one kept because it is the same mechanism as the Claude path (same compaction,
same fault receipts written for the next turn, and a user can switch engines mid-session
without losing the conversation), and resume would also fill the user's own Codex session
list with one entry per chat message.
"""
import asyncio
import functools
import json
import ntpath
import os
import re
import shlex
import subprocess
import sys
from types import SimpleNamespace

import turn_stop

# Same ceiling as the Claude path's max_buffer_size: one JSONL line carries a command's
# whole aggregated_output, and asyncio's default 64 KB line limit would kill the turn.
_LINE_LIMIT = 16 * 1024 * 1024
# Codex reads cwd's AGENTS.md natively but silently truncates at project_doc_max_bytes
# (default 32 KiB). Ours is 39 KB (2026-09-19), so the tail rules would vanish unannounced.
_PROJECT_DOC_MAX_BYTES = 262144
_SHELL_WRAPPERS = ("sh", "bash", "zsh")
# Windows: Codex runs `powershell.exe [-NoLogo] [-NoProfile] -Command <script>` and prepends
# this exact line to the script (codex-rs/shell-command/src/powershell.rs, UTF8_OUTPUT_PREFIX).
_POWERSHELLS = ("powershell", "pwsh")
_PS_FLAGS = ("-nologo", "-noprofile")
_PS_UTF8_PREFIX = "try { [Console]::OutputEncoding=[System.Text.Encoding]::UTF8 } catch {}\n"
# `blave` MCP for the desktop shell. The shell puts the access code in this variable (Codex
# turns only) and the server URL in BLAVE_MCP_URL; Codex reads the token itself from the env
# named by bearer_token_env_var, so the code never appears on argv or in Codex's own logs.
# Codex also hands its whole env to the agent's shell (ignore_default_excludes defaults to true
# in 0.150+, false back in 0.46), so a plain `env` would print the code. build_args strips only
# this one name with `shell_environment_policy.filters` — ignore_default_excludes=false would
# also strip BLAVE_WEB_REPORT_TOKEN, which chat image mirroring needs. filters first shipped in
# rust-v0.146.0 (#34590), hence the floor: an older build lacks the key and would leak.
# Accepted residual: any process of the same uid can read codex's env with `ps -E <pid>` — on
# par with the Claude path, whose 0600 --mcp-config file the same uid can read.
MCP_TOKEN_ENV = "BLAVE_MCP_TOKEN"
_MCP_MIN_VERSION = (0, 146, 0)
# Measured on 0.155.0-alpha.9.2 and 0.155.1: with the stable-on shell_snapshot feature every
# shell_environment_policy lever is a no-op (even inherit="none" still showed the code), because
# the snapshot replays the exports of a login shell spawned with codex's own env. 0.146.0 did
# not leak, but the flag costs nothing there. The ~150 ms per command it adds is the price.
# shell_snapshot_v2 (under development in 0.155, off by default, absent in 0.146) is a separate
# code path a user can switch on; whether it honours the policy is unverified, so it goes too.
_MCP_ENV_FLAGS = ("-c", f'shell_environment_policy.filters.{MCP_TOKEN_ENV}="exclude"',
                  "-c", "features.shell_snapshot=false", "-c", "features.shell_snapshot_v2=false")
# `blave_browser`: the desktop shell's built-in browser (shell/browser/mcp.js, 127.0.0.1, one token
# per turn). Same posture as `blave` — token only in this env var, stripped from the agent's shell
# by its own filter, same version floor and snapshot gate — but a separate name, so a clash or a
# missing floor drops only the server it concerns.
BROWSER_TOKEN_ENV = "BLAVE_BROWSER_TOKEN"
_BROWSER_URL_RE = re.compile(r"^http://127\.0\.0\.1:\d{1,5}/mcp$")
_BROWSER_ENV_FLAGS = ("-c", f'shell_environment_policy.filters.{BROWSER_TOKEN_ENV}="exclude"')
# Legacy managed config, loaded ABOVE our `-c` (precedence 40; the MDM copy is 50 — config/src/
# config_layer_source.rs). Windows 0.155 ignores its $CODEX_HOME copy; older builds may not.
_MANAGED_CONFIG_PATH = None if os.name == "nt" else "/etc/codex/managed_config.toml"
_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


class CodexTurnFailed(RuntimeError):
    """`api_error_status` is the attribute agent_turn._fault_code already reads."""

    def __init__(self, message, api_error_status=None):
        super().__init__(message)
        self.api_error_status = api_error_status
        self.needs_login = api_error_status == 401


@functools.lru_cache(maxsize=None)
def codex_version(codex_bin):
    """(major, minor, patch) from `codex --version` ("codex-cli 0.155.0-alpha.9.2"), or None.
    One probe per process — a process is one turn."""
    try:
        out = subprocess.run([codex_bin, "--version"], capture_output=True, text=True,
                             timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = _VERSION_RE.search(out or "")
    return tuple(int(x) for x in m.groups()) if m else None


def _mdm_config_toml():
    """macOS MDM `config_toml_base64` (app id com.openai.codex) decoded to TOML text, read the
    way Codex reads it (CFPreferencesCopyAppValue — config/src/loader/macos.rs). None when there
    is none or it cannot be looked up; raises ValueError when it is there but not base64/UTF-8
    text (Codex then refuses to load its config)."""
    if sys.platform != "darwin":
        return None
    import base64, ctypes, ctypes.util
    utf8 = 0x08000100
    try:
        cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFPreferencesCopyAppValue.restype = ctypes.c_void_p
        cf.CFPreferencesCopyAppValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFGetTypeID.restype = ctypes.c_ulong
        cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
        cf.CFStringGetTypeID.restype = ctypes.c_ulong
        cf.CFStringGetLength.restype = ctypes.c_long
        cf.CFStringGetLength.argtypes = [ctypes.c_void_p]
        cf.CFStringGetCString.restype = ctypes.c_bool
        cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long,
                                          ctypes.c_uint32]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        key = cf.CFStringCreateWithCString(None, b"config_toml_base64", utf8)
        app = cf.CFStringCreateWithCString(None, b"com.openai.codex", utf8)
        value = cf.CFPreferencesCopyAppValue(key, app)
        cf.CFRelease(key)
        cf.CFRelease(app)
    except (OSError, AttributeError, TypeError):
        return None
    if not value:
        return None
    try:
        if cf.CFGetTypeID(value) != cf.CFStringGetTypeID():
            raise ValueError("not a string")
        size = cf.CFStringGetLength(value) * 4 + 1
        buf = ctypes.create_string_buffer(size)
        if not cf.CFStringGetCString(value, buf, size, utf8):
            raise ValueError("unreadable string")
        encoded = buf.value.decode("utf-8").strip()
    finally:
        cf.CFRelease(value)
    try:
        return base64.b64decode(encoded, validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError(str(e)) from None


def _profile_dir(env):
    """dirs::home_dir() (dirs-sys 0.5, what Codex 0.146–0.162 links): on Windows the shell's
    FOLDERID_Profile — HOME and USERPROFILE are not read at all; elsewhere a non-empty $HOME,
    else the passwd entry. None when it cannot be found (Codex then refuses to start)."""
    if _WINDOWS:
        return _windows_profile_dir()
    if env.get("HOME"):
        return env["HOME"]
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_dir or None
    except (ImportError, KeyError, OSError):
        return None


def _windows_profile_dir():
    import ctypes, uuid
    try:
        shell32, ole32 = ctypes.windll.shell32, ctypes.windll.ole32
    except AttributeError:
        return None
    # Any failure means "no home" → not attached (fail-closed), never a failed turn.
    try:
        shell32.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                                                 ctypes.POINTER(ctypes.c_wchar_p)]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        folder_id = ctypes.create_string_buffer(
            uuid.UUID("5E6C858F-0E22-4760-9AFE-EA3317B67173").bytes_le, 16)  # FOLDERID_Profile
        out = ctypes.c_wchar_p()
        hr = shell32.SHGetKnownFolderPath(folder_id, 0, None, ctypes.byref(out))
        try:
            return out.value if hr == 0 and out.value else None
        finally:
            ole32.CoTaskMemFree(ctypes.cast(out, ctypes.c_void_p))
    except Exception:
        return None


def _codex_home(env):
    """Codex's own find_codex_home (utils/home-dir): a non-empty CODEX_HOME, else
    <home_dir>/.codex. None when there is no home directory."""
    if env.get("CODEX_HOME"):
        return env["CODEX_HOME"]
    profile = _profile_dir(env)
    return os.path.join(profile, ".codex") if profile else None


def _mcp_name_taken(cwd, env, name="blave"):
    """What in the configs Codex will load clashes with our `-c` flags for `name`:
    {"name": [{"layer", "path", "entry"}...], "other": [reason...]} — every finding, not the first.
      - name: `mcp_servers.<name>` exists in a layer. `-c` deep-merges into it; a stdio entry plus
        our `url` makes Codex refuse to start the whole turn. Whether a hit can be shadowed is
        mcp_attach's call (_shadowable), not this function's. `entry` is the user's table as
        written — it can hold their access code, so it never goes to a log or a prompt.
      - other: a layer BELOW `-c` (precedence 30) uses the legacy `exclude` / `include_only`
        arrays: our `filters` key displaces them (config/src/merge.rs displaced_fields), silently
        dropping the user's own env filtering for the turn. A legacy managed layer ABOVE `-c`
        (/etc/codex/managed_config.toml at 40, macOS MDM config_toml_base64 at 50) sets
        `shell_environment_policy` at all: a legacy array there displaces OUR `filters` and the
        code reaches the agent's shell. A config that exists but cannot be read or parsed: we
        cannot prove it is free.
    Layers: "user" ($CODEX_HOME or ~/.codex), "workspace" (<cwd>/.codex — the agent can write
    there; a $CODEX_HOME inside the workspace counts as this layer too), "managed" (the two legacy
    managed ones).
    Not read: system /etc/codex/config.toml, new-style MDM, the cloud bundle, the profile file,
    and ancestor `.codex/` dirs up to the project root — all BELOW `-c`, so a clash there only
    makes every mounted turn fail to start (dies at config load, no code leaks) or drops a
    legacy array as above. The desktop workspace has no `.git` above it, so the ancestor layers
    collapse to cwd, which is read. A managed requirement pinning shell_snapshot=true is caught
    by _snapshot_disabled, not here."""
    found = {"name": [], "other": []}
    # Imported here, not at module top: cloud machines run Python 3.10, and the updater's
    # health check imports every runtime module — a top-level tomllib rolled back 1.1.84/85.
    try:
        import tomllib
    except ModuleNotFoundError:
        found["other"].append("Python < 3.11 has no tomllib to read config.toml")
        return found
    home = _codex_home(env)
    if not home:
        found["other"].append("no home directory to find the user config.toml in")
        return found
    user_path = os.path.join(home, "config.toml")
    ws = os.path.normcase(os.path.realpath(cwd))
    user_layer = ("workspace" if os.path.normcase(os.path.realpath(user_path)).startswith(ws + os.sep)
                  else "user")
    docs = []  # (layer, path, parsed)
    seen = set()  # $CODEX_HOME == <cwd>/.codex is one file, not two layers
    for layer, path in ((user_layer, user_path),
                        ("workspace", os.path.join(cwd, ".codex", "config.toml")),
                        ("managed", _MANAGED_CONFIG_PATH or os.path.join(home, "managed_config.toml"))):
        real = os.path.normcase(os.path.realpath(path))
        if real in seen:
            continue
        seen.add(real)
        try:
            with open(path, "rb") as f:
                docs.append((layer, path, tomllib.load(f)))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):  # TOMLDecodeError and a non-UTF-8 file are both ValueError
            found["other"].append(path + " is unreadable")
    try:
        mdm = _mdm_config_toml()
        if mdm is not None:
            docs.append(("managed", "MDM config_toml_base64", tomllib.loads(mdm)))
    except (ValueError, tomllib.TOMLDecodeError):
        found["other"].append("the MDM managed config is unreadable")
    for layer, path, doc in docs:
        servers = doc.get("mcp_servers")
        if isinstance(servers, dict) and name in servers:
            found["name"].append({"layer": layer, "path": path, "entry": servers[name]})
        policy = doc.get("shell_environment_policy")
        if layer == "managed" and policy is not None:
            found["other"].append(path + " (managed) sets shell_environment_policy")
        elif isinstance(policy, dict) and ("exclude" in policy or "include_only" in policy):
            found["other"].append(path + " uses legacy shell_environment_policy arrays")
    return found


# Keys a user's own `[mcp_servers.blave]` may carry and still be shadowed by our `-c` (B 案):
# value-type checks mirror RawMcpServerConfig (config/src/mcp_types.rs), since a wrong type makes
# Codex refuse the whole config. Only what the web BYO snippet writes plus harmless knobs: the live
# test proves the override for http_headers alone. Left out, so they read as a clash: `tools` (a
# per-tool approval_mode beats our default_tools_approval_mode — the "never approved" bug would
# survive), `bearer_token*` (ours must be the only one), env_http_headers / auth / oauth* /
# http_headers_helper (other ways to set Authorization), and anything unknown (fail-closed).
def _str_map(v):
    return isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, str) for k, x in v.items())


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


_SHADOWABLE_KEYS = {
    "url": lambda v: isinstance(v, str),
    "http_headers": _str_map,
    "startup_timeout_sec": _number,
    "tool_timeout_sec": _number,
    "default_tools_approval_mode": lambda v: isinstance(v, str),
    "enabled": lambda v: v is True,
}


def _shadowable(entry, url):
    """True when our `-c` flags fully take over this user-layer `blave` entry: an http entry
    (no `command`, then `url` — the order of TryFrom<RawMcpServerConfig>) pointing at exactly our
    URL, byte for byte, with only _SHADOWABLE_KEYS. Then the turn connects with the desktop's code:
    bearer_token_env_var's Authorization replaces the one from http_headers
    (rmcp-client http_client_adapter.rs insert_header = HeaderMap::insert, after the default
    headers on POST, GET and DELETE), proven on a real binary by tests/check_codex_mcp_live.py
    case 4 (0.146.0 floor, 0.155.0-alpha.9.2, 0.162.1, 0.163.0-alpha.9)."""
    if not isinstance(entry, dict) or "command" in entry or entry.get("url") != url:
        return False
    return all(k in _SHADOWABLE_KEYS and _SHADOWABLE_KEYS[k](v) for k, v in entry.items())


def _display_path(path, env):
    """`~` only off Windows: a Windows user would not recognise `~\\.codex\\config.toml`."""
    if _WINDOWS:
        return path
    home = _profile_dir(env)
    return "~" + path[len(home):] if home and path.startswith(home + os.sep) else path


def _snapshot_disabled(codex_bin, cwd, env):
    """True only when Codex itself reports shell_snapshot off under our flags, and
    shell_snapshot_v2 off or absent (0.146 has no such feature and prints no line for it).
    Managed requirements pin features over `-c` without an error (core/src/config/
    managed_features.rs normalize_candidate), and a renamed key would be ignored — both would
    leave the code in the agent's shell, so anything short of a positive "false" means do not
    attach."""
    try:
        out = subprocess.run([codex_bin, *_MCP_ENV_FLAGS[2:], "features", "list"],
                             capture_output=True, text=True, timeout=15, cwd=cwd,
                             env={k: v for k, v in env.items()
                                  if k not in (MCP_TOKEN_ENV, BROWSER_TOKEN_ENV)}).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    state = {line.split()[0]: line.split()[-1] for line in (out or "").splitlines()
             if line.split()}
    return state.get("shell_snapshot") == "false" \
        and state.get("shell_snapshot_v2", "false") == "false"


def mcp_attach(codex_bin, cwd, env):
    """(the `blave` MCP URL to attach this turn or None, blocked_by). None = not attached, turn
    runs as usual — same posture as the Claude path when no code is available. blocked_by is set
    only when a clashing `mcp_servers.blave` is a reason: {"paths": [{"layer", "path"}...],
    "other": bool} — `other` says something else also blocks (logged on stderr), so fixing the
    clash alone is not promised to be enough. For agent_turn to tell the user; never the entry."""
    url = env.get("BLAVE_MCP_URL")
    if not url or not env.get(MCP_TOKEN_ENV) or '"' in url or "\\" in url:
        return None, None
    version = codex_version(codex_bin)
    if not version or version < _MCP_MIN_VERSION:
        print("[codex] blave MCP not attached: codex "
              + (".".join(map(str, version)) if version else "version unknown")
              + " < " + ".".join(map(str, _MCP_MIN_VERSION)), file=sys.stderr)
        return None, None
    found = _mcp_name_taken(cwd, env)
    blocking = [hit for hit in found["name"]
                if hit["layer"] != "user" or not _shadowable(hit["entry"], url)]
    for hit in found["name"]:
        print("[codex] mcp_servers.blave in %s (%s layer): %s" % (
            hit["path"], hit["layer"], "clash" if hit in blocking else "shadowed by ours"),
            file=sys.stderr)
    for reason in found["other"]:
        print("[codex] blave MCP not attached: " + reason, file=sys.stderr)
    if blocking:
        return None, {"paths": [{"layer": hit["layer"], "path": _display_path(hit["path"], env)}
                                for hit in blocking],
                      "other": bool(found["other"])}
    if found["other"]:
        return None, None
    if not _snapshot_disabled(codex_bin, cwd, env):
        print("[codex] blave MCP not attached: shell_snapshot could not be turned off",
              file=sys.stderr)
        return None, None
    return url, None


def browser_server(codex_bin, cwd, env):
    """The `blave_browser` MCP URL to attach this turn, or None. Same gates as mcp_attach();
    the URL must be the shell's own loopback server."""
    url = env.get("BLAVE_BROWSER_URL")
    if not url or not env.get(BROWSER_TOKEN_ENV) or not _BROWSER_URL_RE.match(url):
        return None
    version = codex_version(codex_bin)
    if not version or version < _MCP_MIN_VERSION:
        print("[codex] browser MCP not attached: codex version below floor", file=sys.stderr)
        return None
    found = _mcp_name_taken(cwd, env, "blave_browser")
    clash = ["mcp_servers.blave_browser in " + hit["path"] for hit in found["name"]] + found["other"]
    if clash:
        print("[codex] browser MCP not attached: " + "; ".join(clash), file=sys.stderr)
        return None
    if not _snapshot_disabled(codex_bin, cwd, env):
        print("[codex] browser MCP not attached: shell_snapshot could not be turned off",
              file=sys.stderr)
        return None
    return url


# Codex's own web search is ON when nothing is set (`web_search` defaults to "cached"), so the
# desktop rule "the built-in browser is the only way to the web" needs it switched off here.
# Key and value checked against the binary and its source, not the docs alone: 0.155.0-alpha.9.2
# answers `-c 'web_search="bogus"'` with "unknown variant `bogus`, expected one of `disabled`,
# `cached`, `indexed`, `live` in `web_search`"; in the source of 0.146.0 (our floor) and 0.155
# the top-level key wins over the deprecated features (core/src/config/mod.rs
# resolve_web_search_mode) and Disabled yields no tool (core/src/tools/hosted_spec.rs
# create_web_search_tool). A managed requirements file that forbids "disabled"
# (allowed_web_search_modes) still overrides a `-c`; that is the administrator's call.
_WEB_SEARCH_OFF = ("-c", 'web_search="disabled"')


_WINDOWS = os.name == "nt"
_WINDOWS_SANDBOX = ("-c", 'windows.sandbox="unelevated"')


def _windows_sandbox_flags(env):
    """Windows only. With no sandbox mode configured, exec under workspace-write + approval
    never forbids every shell command ("rejected: blocked by policy", codex 0.160
    core/src/exec_policy.rs), and only the TUI ever runs the setup that picks a mode.
    unelevated (restricted token + ACLs) needs no admin rights and changes no system setting.
    Always unelevated, even when the user's config.toml picks a mode (Wei, 2026-10-12): the
    Codex desktop app writes `[windows] sandbox = "elevated"` for its users, and elevated is
    broken upstream as of 2026-10 (openai/codex #52179, #52415: the sandbox helper's "setup
    refresh had errors" on a file the app itself holds open, after which every command is
    refused). `-c` outranks the config, so the flag wins. `env` is unused; kept for callers."""
    return _WINDOWS_SANDBOX if _WINDOWS else ()


def _env_get(env, name):
    return next((v for k, v in env.items() if k.upper() == name.upper() and v), None)


_ALIAS_TAIL = "\\appdata\\local\\microsoft\\windowsapps"


def _has_pwsh(entry):
    # lexists: a Store alias is an AppExecLink reparse point that stat may not follow
    return os.path.lexists(os.path.join(entry.strip().strip('"'), "pwsh.exe"))


def _without_windows_apps(env):
    """Windows only. Codex picks its shell with which("pwsh") over PATH before powershell.exe
    (shell-command/src/shell_detect.rs get_powershell_shell, rust-v0.166.0), so the Store pwsh
    alias in %LOCALAPPDATA%\\Microsoft\\WindowsApps wins and the unelevated restricted token
    cannot launch it: every command fails "CreateProcessAsUserW failed: 5" (openai/codex
    #35871). Codex's own Store-PowerShell fallback skips the restricted-token backend
    (core/src/tools/runtimes/mod.rs, test leaves_legacy_restricted_token_backend_alone) and no
    config key picks the shell. Drops a WindowsApps entry (the alias dir, anything under it, or
    under %ProgramFiles%\\WindowsApps) only when it holds a pwsh.exe, so codex falls through to a
    non-Store pwsh or System32's powershell.exe; users without Store pwsh keep their PATH (their
    stdio MCP servers and the agent's shell inherit it). The alias dir is also matched by its
    tail
    (8.3 short names; a redirected LOCALAPPDATA while PATH still says %USERPROFILE%). Remove once upstream's
    prepare_powershell_command_for_windows_sandbox covers RestrictedToken (track #35871)."""
    local = _env_get(env, "LOCALAPPDATA")
    pf = _env_get(env, "ProgramFiles")

    def norm(p):
        return ntpath.normcase(ntpath.normpath(p.strip().strip('"')))

    roots = [norm(ntpath.join(local, "Microsoft", "WindowsApps")) if local else None,
             norm(ntpath.join(pf, "WindowsApps")) if pf else None]

    def store(entry):
        if not entry.strip():
            return False
        p = norm(entry)
        under = any(r and (p == r or p.startswith(r + "\\")) for r in roots) \
            or p.endswith(_ALIAS_TAIL) or _ALIAS_TAIL + "\\" in p
        return under and _has_pwsh(entry)

    return {k: ";".join(e for e in v.split(";") if not store(e)) if k.upper() == "PATH" and v else v
            for k, v in env.items()}


def build_args(codex_bin, cwd, model=None, effort=None, mcp_url=None, browser_url=None,
               web_search_off=False, env=None):
    """model / effort are forwarded only when the user picked them in the shell (which
    guarantees a slug from Codex's own catalog and an effort that model supports); absent,
    Codex uses the user's own defaults and the argv is unchanged. mcp_url comes from
    mcp_attach(); the token itself is never an argument. web_search_off is the caller's
    agent_turn.web_tools_off() answer: the same turns that lose WebSearch / WebFetch on the
    Claude path."""
    picked = []
    if model:
        picked += ["-m", model]
    if effort:
        picked += ["-c", f"model_reasoning_effort={effort}"]
    if mcp_url:
        # `-c` values are TOML, so strings carry their own quotes (spawn has no shell).
        # exec pins approval_policy=never, and Codex treats an MCP tool with no annotations as
        # needing approval — so without this every `blave` call is denied before it is sent
        # (core/src/mcp_tool_call.rs). Scoped to this one server; a misspelled key is silently
        # ignored, which only tests/check_codex_mcp_live.py (real binary) would catch.
        picked += ["-c", f'mcp_servers.blave.url="{mcp_url}"',
                   "-c", f'mcp_servers.blave.bearer_token_env_var="{MCP_TOKEN_ENV}"',
                   "-c", 'mcp_servers.blave.default_tools_approval_mode="approve"',
                   *_MCP_ENV_FLAGS]
    if browser_url:
        # browser_search hands a robot check to the user and waits for them (shell/browser/verify.js:
        # up to 240 s, plus a search queued behind it and the fallback engine): this server's
        # per-call timeout sits above that. Other servers keep Codex's default.
        picked += ["-c", f'mcp_servers.blave_browser.url="{browser_url}"',
                   "-c", f'mcp_servers.blave_browser.bearer_token_env_var="{BROWSER_TOKEN_ENV}"',
                   "-c", 'mcp_servers.blave_browser.default_tools_approval_mode="approve"',
                   "-c", "mcp_servers.blave_browser.tool_timeout_sec=600",
                   *_BROWSER_ENV_FLAGS]
        if not mcp_url:
            picked += list(_MCP_ENV_FLAGS[2:])
    if web_search_off:
        picked += list(_WEB_SEARCH_OFF)
    return [
        codex_bin, "exec", "--json", "--ephemeral", "--skip-git-repo-check", *picked,
        # exec's default sandbox is read-only, and workspace-write has the network OFF by
        # default — the agent writes strategy files and every lib/ data fetch needs the net.
        "-s", "workspace-write",
        "-c", "sandbox_workspace_write.network_access=true",
        *_windows_sandbox_flags(os.environ if env is None else env),
        "-c", f"project_doc_max_bytes={_PROJECT_DOC_MAX_BYTES}",
        "-C", cwd,
        # Prompt on stdin, not argv: it carries the conversation history (argv is
        # world-readable in `ps`, and Windows caps a command line at 32,767 chars — the
        # same wall _write_system_prompt_file exists for). Closing stdin after the write
        # is also what stops exec from waiting on "Reading additional input from stdin".
        "-",
    ]


def _unwrap_shell(command):
    """`/bin/zsh -lc 'python3 lib/x.py'` → `python3 lib/x.py`, so the receipt summary and
    touched-strategy detection see the command the model wrote, not Codex's wrapper.
    Windows: `'C:\\...\\powershell.exe' -Command 'try { … } catch {}\n<script>'` → `<script>`.
    item.command is codex's shlex_join of argv, so shlex.split gives the argv back."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return command
    if not tokens:
        return command
    exe = re.split(r"[\\/]", tokens[0])[-1].lower()
    if exe.endswith(".exe"):
        exe = exe[:-4]
    if len(tokens) == 3 and exe in _SHELL_WRAPPERS and tokens[1] in ("-lc", "-c"):
        return tokens[2]
    if exe in _POWERSHELLS:
        i = 1
        while i < len(tokens) and tokens[i].lower() in _PS_FLAGS:
            i += 1
        if i == len(tokens) - 2 and tokens[i].lower() in ("-command", "-c"):
            script = tokens[i + 1].lstrip()
            if script.startswith(_PS_UTF8_PREFIX):
                script = script[len(_PS_UTF8_PREFIX):]
            return script.strip() or command
    return command


# Codex's own wording (codex-rs/protocol/src/error.rs): "unexpected status 503 Service
# Unavailable: …", "exceeded retry limit, last status: 429 Too Many Requests, …".
_STATUS_RE = re.compile(r"status:? (\d{3})\b")
# Upstream failures that carry no status code, same file.
_UPSTREAM_MARKERS = (
    "stream disconnected before completion", "rate limit exceeded", "request timed out",
    "experiencing high demand", "model is at capacity",
)


# No credentials at all: codex 0.166.0 prints this on the first `error` event, then keeps
# retrying for ~15 s over WebSocket and HTTPS before turn.failed (captured from a real run,
# openai/codex#30514). Only the wordings below stop the turn early: other 401s may be a token
# Codex is about to refresh itself, and those still end in turn.failed with status 401.
# An auth.json Codex can read but holds no ChatGPT plan (`{}`) retries the same way with its
# own wording, captured from 0.166.0. A refresh token that expired, was reused or revoked: all
# five login/src/auth/manager.rs REFRESH_TOKEN_*_MESSAGE contain "access token could not be
# refreshed" (uid 34832, 0.166.0). invalid_jwt is a 401 that survived Codex's own unauthorized
# recovery (core/src/client.rs handle_unauthorized). The same marks classify a turn.failed that
# carries no status code.
_NO_CREDENTIALS = ("401 Unauthorized: Missing bearer or basic authentication",
                   "plan type is required for chatgpt authentication",
                   "access token could not be refreshed",
                   "auth error code: invalid_jwt")


def _upstream_status(message):
    """The HTTP status agent_turn._fault_code should classify on, or None. Status-less
    upstream failures report 503 so they read as "the model service did not answer";
    anything unrecognised stays None → the neutral not_started, which is the safe side."""
    text = message or ""
    if any(mark in text for mark in _NO_CREDENTIALS):
        return 401
    m = _STATUS_RE.search(text)
    if m:
        return int(m.group(1))
    return 503 if any(marker in text for marker in _UPSTREAM_MARKERS) else None


class CodexTranslator:
    """Codex JSONL events → sink calls. Tool names are the Claude ones (Bash / Edit /
    Write / WebSearch / Agent) so every surface's existing label map and
    agent_turn._tool_summary work unchanged; an MCP call shows its own tool name."""

    def __init__(self, sink, on_tool_start=None, on_tool_done=None):
        self.sink = sink
        self.on_tool_start = on_tool_start
        self.on_tool_done = on_tool_done
        self.thread_id = None
        self.usage = None
        self.completed = False
        self.failure = None      # turn.failed message — terminal
        self.last_error = None   # latest `error` event — terminal only if the turn dies
        self.no_credentials = False  # stop now: every retry will get the same 401
        self._open = {}          # item id -> tool-use ids announced and not yet closed
        self._after_message = False

    def feed(self, event):
        kind = event.get("type")
        if kind == "thread.started":
            self.thread_id = event.get("thread_id")
        elif kind == "turn.completed":
            self.usage = event.get("usage")
            self.completed = True
        elif kind == "turn.failed":
            self.failure = (event.get("error") or {}).get("message") or "turn failed"
        elif kind == "error":
            self.last_error = event.get("message") or ""
            self.no_credentials = any(mark in self.last_error for mark in _NO_CREDENTIALS)
            print(f"[codex] error event: {self.last_error}", file=sys.stderr)
        elif kind in ("item.started", "item.completed"):
            self._item(event.get("item") or {}, done=kind == "item.completed")
        # turn.started / item.updated (todo_list progress) carry nothing a sink shows

    def _item(self, item, done):
        kind = item.get("type")
        if kind == "agent_message":
            text = item.get("text") or ""
            if done and text:
                # Two messages back to back have no separator of their own; the sink only
                # inserts a paragraph break after a tool call.
                self.sink.on_text(("\n\n" if self._after_message else "") + text)
                self._after_message = True
            return
        if kind == "reasoning":
            if done and item.get("text"):
                self.sink.on_thinking(SimpleNamespace(thinking=item["text"]))
            return
        if kind == "error":
            print(f"[codex] warning: {item.get('message')}", file=sys.stderr)
            return
        calls = self._tool_calls(item)
        if not calls:
            return  # todo_list, or an item type this build does not know
        self._after_message = False
        item_id = item.get("id") or ""
        if item_id not in self._open:
            # Some items only ever arrive as item.completed (no item.started) — announce
            # them here so the receipt row exists before its result closes it.
            self._open[item_id] = []
            for i, (name, params) in enumerate(calls):
                use_id = f"{item_id}:{i}"
                self._open[item_id].append(use_id)
                if self.on_tool_start:
                    self.on_tool_start(name, params)
                self.sink.on_tool(SimpleNamespace(id=use_id, name=name, input=params))
        if not done:
            return
        failed = item.get("status") in ("failed", "declined") \
            or item.get("exit_code") not in (None, 0) or bool(item.get("error"))
        on_result = getattr(self.sink, "on_tool_result", None)
        # 指令輸出交給 sink 認資料權限錯誤(agent_turn.data_access_hit,同 Claude 那條);內容不外送
        output = item.get("aggregated_output") if kind == "command_execution" else None
        # Refused or never started: 0.166.0 sends exit_code -1 (core/src/tools/events.rs), not null. The sink
        # keeps the reason in a local file; a command that ran and exited non-zero is not this.
        not_run = item.get("status") if failed and kind == "command_execution" and item.get("exit_code") in (None, -1) else None
        for use_id in self._open.pop(item_id):
            if on_result:
                on_result(SimpleNamespace(tool_use_id=use_id, is_error=failed, content=output, not_run=not_run))
        if self.on_tool_done:
            self.on_tool_done()

    @staticmethod
    def _tool_calls(item):
        """[(tool name, input dict)] — one entry per receipt row."""
        kind = item.get("type")
        if kind == "command_execution":
            return [("Bash", {"command": _unwrap_shell(item.get("command") or "")})]
        if kind == "file_change":
            # One row per file, like Claude's one Edit per file.
            return [("Write" if change.get("kind") == "add" else "Edit",
                     {"file_path": change.get("path") or ""})
                    for change in item.get("changes") or [] if isinstance(change, dict)]
        if kind == "mcp_tool_call":
            # Same name shape as the Claude path, which agent_turn._tool_where reads.
            return [(f"mcp__{item['server']}__{item['tool']}"
                     if item.get("server") and item.get("tool") else item.get("tool") or "MCP",
                     {})]
        if kind == "web_search":
            return [("WebSearch", {"query": item.get("query") or ""})]
        if kind == "collab_tool_call":
            return [("Agent", {})]
        return []


async def run(codex_bin, prompt, cwd, env, sink, on_tool_start=None, on_tool_done=None,
              model=None, effort=None, mcp_url=None, browser_url=None, web_search_off=False):
    """One Codex turn. Returns the translator (usage, thread_id); raises CodexTurnFailed
    when the turn did not complete, so the caller's existing fault path classifies it.
    mcp_url is the caller's mcp_attach() result — the caller decides once so the prompt's
    MCP rule matches what is attached."""
    if not codex_bin:
        raise CodexTurnFailed("--engine codex needs --codex-bin")
    translator = CodexTranslator(sink, on_tool_start, on_tool_done)
    if not mcp_url:
        # Not attached this turn: the child gets neither the code nor the URL.
        env = {k: v for k, v in env.items() if k not in (MCP_TOKEN_ENV, "BLAVE_MCP_URL")}
    if not browser_url:
        env = {k: v for k, v in env.items() if k not in (BROWSER_TOKEN_ENV, "BLAVE_BROWSER_URL")}
    if _WINDOWS:
        # The unelevated sandbox refuses every command ("cannot enforce split writable root sets")
        # when TMPDIR is an 8.3 path (os.tmpdir() gives C:\Users\ADMINI~1\...): the split policy
        # canonicalizes it (protocol/src/permissions.rs normalize_effective_absolute_path), the
        # legacy SandboxPolicy keeps it raw (protocol.rs), and codex 0.160 compares the two root
        # sets verbatim (sandboxing/src/windows.rs). TMPDIR is a POSIX name; the Windows sandbox
        # already makes TEMP / TMP writable on its own (windows-sandbox-rs/src/allow.rs).
        env = _without_windows_apps({k: v for k, v in env.items() if k.upper() != "TMPDIR"})
    proc = await asyncio.create_subprocess_exec(
        *build_args(codex_bin, cwd, model, effort, mcp_url, browser_url, web_search_off, env),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=None,  # Codex's own log goes straight to this process's stderr
        cwd=cwd, env=env, limit=_LINE_LIMIT,
    )
    try:
        proc.stdin.write(prompt.encode("utf-8"))
        await proc.stdin.drain()
        proc.stdin.close()
        async for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                print(f"[codex] unparseable line: {line[:200]}", file=sys.stderr)
                continue
            if getattr(sink, "interrupted", False):
                if turn_stop.armed():
                    continue  # turn_stop decides when Codex dies (a money script may write into its pipes): keep draining
                break
            translator.feed(event)
            # A refresh can fail mid-turn: with a tool still open, killing Codex would cut that
            # tool's pipes (a money script dies on its next print), so let the turn end by itself.
            if translator.no_credentials and not translator._open:
                raise CodexTurnFailed(translator.last_error, 401)
        if getattr(sink, "interrupted", False):
            return translator
        code = await proc.wait()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if translator.failure or not translator.completed:
        message = translator.failure or translator.last_error \
            or f"codex exited with code {code} before completing the turn"
        raise CodexTurnFailed(message, _upstream_status(message))
    print(f"[codex] usage={translator.usage}", file=sys.stderr)
    return translator
