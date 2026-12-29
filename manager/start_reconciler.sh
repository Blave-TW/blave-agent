#!/bin/bash
# Watchdog wrapper — restarts reconciler.py on crash; one Telegram alert when it keeps exiting (exit_due).
# Usage: cd $BLAVE_AGENT_HOME/workspace && bash manager/start_reconciler.sh
# (when unset, $BLAVE_AGENT_HOME's default is runtime-dependent — /root/.openclaw on old
# BlaveClaw machines, /opt/blave-agent on Blave Agent machines; resolve it per
# references/deployment.md. The script itself locates the workspace from its own path,
# so only the caller's cd needs the resolved value.)

# A resident process is never part of an agent turn: drop the turn's variables a tmux / nohup start from
# inside a turn would hand it, or lib/guard would hold the turn order lock for its whole life (and refuse
# its own orders while another turn holds it).
# The test hang switch (manager/reconciler.py TEST_HANG_ENV) never comes from inside a turn.
if [ -n "${BLAVE_TURN_INTERRUPT_FILE}${BLAVE_TURN_PID}" ]; then unset BLAVE_TEST_HANG_BEFORE_SEND; fi
unset BLAVE_TURN_INTERRUPT_FILE BLAVE_TURN_PID
WORKSPACE="$(cd "$(dirname "$0")/.." && pwd)"
cd "$WORKSPACE"

notify() {
    python3 - "$1" <<'EOF'
import sys, json, os
sys.path.insert(0, '.')
from lib.notify import make_sender
from lib.portfolio import load_portfolio_config
cfg  = load_portfolio_config()
msgs = cfg.get('messages', {})
text = sys.argv[1]
send = make_sender()
send(text)
EOF
}

get_msg() {
    # get_msg <key> <default> [format_args...]
    python3 - "$1" "$2" "$3" <<'EOF'
import sys, json
sys.path.insert(0, '.')
from lib.portfolio import load_portfolio_config
cfg  = load_portfolio_config()
msgs = cfg.get('messages', {})
key, default, arg = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ''
tpl  = msgs.get(key, default)
print(tpl.format(code=arg) if arg else tpl)
EOF
}

# The runtime's hang watch (runtime/hang_watch.py) killed it and wrote this record first: the
# next reconciler sends the one notice for that, so no "System restarted" on top. A record older
# than 15 minutes (= manager/reconciler HANG_RECORD_FRESH_S) is a failed respawn's: alert as usual.
hang_kill_recent() {
    # hang_kill_recent [<account id>]: that account's record (state/accounts/<id>/… for an added one)
    python3 - "$1" <<'EOF'
import json, re, sys, time
acct = sys.argv[1] if len(sys.argv) > 1 else ''
path = (f'state/accounts/{acct}/execution/hang_kill.json' if re.match(r'^[a-z0-9]{2,20}__a[0-9]{1,3}$', acct)
        else 'state/execution/hang_kill.json')
try:
    with open(path) as f:
        at = json.load(f).get('at')
except Exception:
    sys.exit(1)
sys.exit(0 if isinstance(at, (int, float)) and 0 <= time.time() - at <= 900 else 1)
EOF
}

# ── several exchange accounts (spec multi-account-per-host v3 §4.2) ──────────────────────────────
# One reconciler per account (`--account <id>`), each restarted on a crash like the single one. Only
# when the runtime in <base>/current says it handles accounts (state/runtime_caps.json, written by
# that runtime, naming its own version) and the workspace lib does (lib/accounts.ACCOUNTS_VERSION):
# without that handshake only the original account trades (`--account <its id>`), and an added
# account's reconciler is stopped — its HALT first, then after its round — so nothing trades it out
# of sight. Checked every 60 s, and at once when the runtime adds an account (state/accounts_replan). A machine
# with one account runs the loop at the bottom, unchanged.
# A missing handshake counts only on ROLLBACK_MISSES checks in a row: a release swap points
# <base>/current at the new runtime before that runtime's bridge writes its caps, and that gap is not a
# rollback. Until then nothing is paused or stopped, and an added account not yet running waits.
ROLLBACK_MISSES="${BLAVE_ACCOUNTS_ROLLBACK_MISSES:-3}"
plan() {
    # prints: "single" | "accounts <id>… [| <id it starts no reconciler for>…]" (handshake holds)
    #         | "legacy [<id>] | <added id>…" (no handshake)
    python3 - <<'EOF'
import json, os, sys
sys.path.insert(0, '.')
try:
    from lib import accounts
except ImportError:
    print('single'); sys.exit(0)
if not accounts.multi_account():
    print('single'); sys.exit(0)
# a dormant venue's bare id (永豐's odd-lot-era keys) is read, flattened and routed by nothing: no reconciler
ids = sorted(a for a, r in accounts.accounts().items()
             if r.get('bound') and not (hasattr(accounts, 'asleep') and accounts.asleep(a)))


def handshake():
    try:
        with open('state/runtime_caps.json', encoding='utf-8') as f:
            caps = json.load(f)
        with open(os.path.join(os.path.dirname(os.getcwd()), 'current', 'VERSION'), encoding='utf-8') as f:
            running = f.read().strip()
    except (OSError, ValueError):
        return False
    n = caps.get('accounts') if isinstance(caps, dict) else None
    return (isinstance(n, int) and not isinstance(n, bool) and n >= 1 and bool(running)
            and str(caps.get('runtime') or '') == running and getattr(accounts, 'ACCOUNTS_VERSION', 0) >= 1)


if handshake():
    # one a hand edit of .env added past the listener (a second paper, a broker this OS cannot run): no reconciler,
    # the others run as they did (coexist spec §6 Q5, Wei 12-12)
    skip = accounts.unrunnable(ids) if hasattr(accounts, 'unrunnable') else []
    print(' '.join(['accounts'] + [a for a in ids if a not in skip] + (['|'] + skip if skip else [])))
else:   # the added accounts after the bar: they get their HALT, running or not
    bare = [a for a in ids if not accounts.is_scoped(a)]
    # two bare ids share every legacy path (the reconciler's lock too): only the one accounts.json or the bind
    # manifest names runs, none when neither does — the same rule as above (audit S2); not paused, not started
    bare = [a for a in bare if a not in (accounts.unrunnable(bare) if hasattr(accounts, 'unrunnable') else [])]
    print(' '.join(['legacy'] + bare + ['|'] + [a for a in ids if accounts.is_scoped(a)]))
EOF
}

PLAN_LINE="single"
PLAN_TOLD=""
next_plan() {
    # PLAN_LINE = plan's answer; one it cannot give (a broken lib/accounts.py, a crash) keeps the last good
    # one — "single" at first — and says so once: never a watchdog that silently runs nothing
    local l
    l="$(plan 2>/dev/null)"
    case "${l%% *}" in
        single|accounts|legacy) PLAN_LINE="$l"; PLAN_TOLD="" ;;
        *)
            echo "could not tell how many exchange accounts this machine has — keeping: $PLAN_LINE"
            if [ -z "$PLAN_TOLD" ]; then
                notify "⚠️ 自動下單程式判斷不了這台有幾個交易所帳戶,先照上一次的方式跑。請更新 Blave Agent 或聯絡客服。"
                PLAN_TOLD=1
            fi ;;
    esac
}

account_halt() {
    # account_halt <id>: that account's own pause (lib/guard), source reconciler — an automatic stop
    BLAVE_ACCOUNT="$1" python3 - <<'EOF'
import sys
sys.path.insert(0, '.')
from lib import guard
if not guard.account_halted(guard._process_account()):
    guard.trip_halt("this machine's runtime does not run several exchange accounts (it was rolled back); "
                    "this account is stopped until the update is back", 'reconciler')
EOF
}

round_open() {
    # round_open <id>: its reconciler is inside a round now (manager/reconciler.py ROUND_MARKER_PATH)
    python3 - "$1" <<'EOF'
import os, re, sys, time
acct = sys.argv[1]
path = (f'state/accounts/{acct}/execution/round' if re.match(r'^[a-z0-9]{2,20}__a[0-9]{1,3}$', acct)
        else 'state/execution/round')
try:
    sys.exit(0 if time.time() - os.path.getmtime(path) < 900 else 1)
except OSError:
    sys.exit(1)
EOF
}

# A reconciler still there this long after its TERM is killed (= runtime/hang_watch.HANG_STALL_S, two worst-case
# order legs): TERM ends one that runs any python at all, so it has made no progress since. Without the limit one
# hung for good holds run_accounts at its wait, and an account added after it never starts.
STOP_STUCK_S="${BLAVE_STOP_STUCK_S:-240}"
stop_stuck() {
    # stop_stuck <id> <pid>: the hang watch's own conditions, for a kill after the wait: its progress stamp has not
    # moved for STOP_STUCK_S either (every order leg moves it; gone with a removed account's folder) and no
    # workspace update holds. Anything that cannot be read as a number or a time counts as no stamp, no hold.
    python3 - "$1" "$2" "$STOP_STUCK_S" <<'EOF'
import json, os, re, sys, time
acct, pid, limit = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
own = f'state/accounts/{acct}' if re.match(r'^[a-z0-9]{2,20}__a[0-9]{1,3}$', acct) else 'state'


def age(path):
    try:
        return time.time() - os.path.getmtime(path)
    except OSError:
        return None


for d in {'state', own}:
    a = age(f'{d}/execution/hold')
    if a is not None and a <= 900:   # = runtime/reconciler_presence.UPDATE_HOLD_STALE_S
        sys.exit(1)
stamp = f'{own}/heartbeat/reconciler_progress'
try:
    with open(stamp, encoding='utf-8') as f:
        mine = json.load(f).get('pid') == pid
except (OSError, ValueError, AttributeError):
    mine = False
a = age(stamp) if mine else None
sys.exit(1 if a is not None and a < limit else 0)
EOF
}

# One exit heals itself in 10 s: only the third within an hour is told, then at most one an hour. The platform
# cannot see this one (each new process writes a fresh heartbeat). Each account's loop counts its own.
EXITS="" EXIT_TOLD=""
exit_due() {
    local now t kept="" n=0
    now=$(date +%s)
    for t in $EXITS $now; do
        if [ $((now - t)) -lt 3600 ]; then kept="$kept $t"; n=$((n + 1)); fi
    done
    EXITS="$kept"
    [ "$n" -ge 3 ] || return 1
    if [ -n "$EXIT_TOLD" ] && [ $((now - EXIT_TOLD)) -lt 3600 ]; then return 1; fi
    EXIT_TOLD="$now"
}

run_account() {
    # run_account <id>: one account's reconciler, restarted like the single one below
    local id="$1" child="" code stopping="" waited=0
    trap 'stopping=1; [ -n "$child" ] && kill -TERM "$child" 2>/dev/null' TERM
    while [ -z "$stopping" ]; do
        python3 manager/reconciler.py --account "$id" &
        child=$!
        wait "$child"
        code=$?
        while kill -0 "$child" 2>/dev/null; do
            if [ -z "$stopping" ]; then wait "$child"; code=$?; continue; fi
            sleep 1   # counted, not read off the clock: a time step is not a wait
            waited=$((waited + 1))
            if [ "$waited" -ge "$STOP_STUCK_S" ] && [ $((waited % 5)) -eq 0 ] && stop_stuck "$id" "$child"; then
                echo "[$id] its reconciler (pid $child) did not stop for ${waited}s — killed"
                kill -KILL "$child" 2>/dev/null
                for _ in 1 2 3 4 5; do kill -0 "$child" 2>/dev/null || break; sleep 1; done
                break
            fi
        done
        child=""
        [ -n "$stopping" ] && break
        if [ "$code" -eq 75 ]; then
            echo "[$id] another reconciler is running for this account — retrying in 10s"
            sleep 10
            continue
        fi
        if [ "$code" -eq 78 ]; then
            echo "[$id] reconciler refused to start (accounts) — retrying in 60s"
            sleep 60
            continue
        fi
        MSG="[$id] $(get_msg watchdog_restart '⚠️ System restarted (code {code}), resuming in 10s' "$code")"
        echo "$MSG"
        if hang_kill_recent "$id"; then
            echo "[$id] killed by the hang watch — the next reconciler sends the notice"
        elif exit_due; then
            notify "$MSG"
        fi
        sleep 10
    done
}

run_accounts() {
    # the parent: every 60 s, the accounts that should have a reconciler get one, the others lose theirs
    local running="" mode want id pair pid keep line mark told="" misses=0
    # stopped by hand (tmux, kill): each account's loop stops its reconciler too — systemd stops them all anyway
    trap 'for pair in $running; do kill -TERM "${pair#*:}" 2>/dev/null; done; exit 0' TERM INT
    while true; do
        next_plan
        line="$PLAN_LINE"
        mode="${line%% *}"
        want="${line#"$mode"}"
        off=""
        if [[ "$want" == *"|"* ]]; then off="${want#*|}"; want="${want%%|*}"; fi
        if [ "$mode" = "single" ]; then
            for pair in $running; do kill -TERM "${pair#*:}" 2>/dev/null; wait "${pair#*:}" 2>/dev/null; done
            exec bash "$0"
        fi
        if [ "$mode" = "legacy" ]; then misses=$((misses + 1)); else misses=0; fi
        if [ "$mode" = "legacy" ] && [ "$misses" -lt "$ROLLBACK_MISSES" ]; then
            # not yet a rollback (ROLLBACK_MISSES): an added account already running keeps running
            echo "no runtime handshake ($misses of $ROLLBACK_MISSES checks) — not called a rollback yet"
            for pair in $running; do
                id="${pair%%:*}"
                [[ " $off " == *" $id "* ]] && want="$want $id"
            done
            off=""
            mode="wait"
        fi
        if [ "$mode" = "legacy" ]; then
            if [ -z "$told" ]; then
                echo "several exchange accounts, and this machine's runtime does not run them — only the original account trades"
                told=1
            fi
            # {reason, accounts}: runtime/portfolio_reporter sends it once as accounts_runtime_missing (P1) — the
            # user hears of it through that event alone
            printf '{"reason": "runtime", "accounts": [%s]}' "$(for id in $off; do printf '"%s",' "$id"; done | sed 's/,$//')" \
                > state/accounts_runtime_missing.tmp 2>/dev/null \
                && mv -f state/accounts_runtime_missing.tmp state/accounts_runtime_missing   # whole or not at all
            for id in $off; do account_halt "$id"; done   # not running here either: an agent script is held too
        elif [ "$mode" = "accounts" ] && [ -n "${off// /}" ]; then
            # reason venue: accounts.unrunnable's — the same marker, the same one P1 (written only when it changes)
            mark="$(printf '{"reason": "venue", "accounts": [%s]}' "$(for id in $off; do printf '"%s",' "$id"; done | sed 's/,$//')")"
            if [ "$(cat state/accounts_runtime_missing 2>/dev/null)" != "$mark" ]; then
                printf '%s' "$mark" > state/accounts_runtime_missing.tmp 2>/dev/null \
                    && mv -f state/accounts_runtime_missing.tmp state/accounts_runtime_missing
            fi
            told=""
        elif [ "$mode" = "accounts" ]; then
            rm -f state/accounts_runtime_missing
            told=""
        fi
        keep=""
        for pair in $running; do
            id="${pair%%:*}"; pid="${pair#*:}"
            if [[ " $want " == *" $id "* ]] && kill -0 "$pid" 2>/dev/null; then
                keep="$keep $pair"
                continue
            fi
            if kill -0 "$pid" 2>/dev/null; then
                # its HALT first (a rolled-back runtime: nothing may trade it unseen), then past its round
                [ "$mode" = "legacy" ] && account_halt "$id"
                for _ in $(seq 1 24); do round_open "$id" || break; sleep 5 & wait $!; done
                echo "[$id] stopping its reconciler"
                kill -TERM "$pid" 2>/dev/null
                wait "$pid" 2>/dev/null
            fi
        done
        running="$keep"
        for id in $want; do
            [[ " $running " == *" $id:"* ]] && continue
            echo "[$id] starting its reconciler"
            run_account "$id" &
            running="$running $id:$!"
        done
        # up to a minute, cut short by state/accounts_replan (the runtime adds an account: its reconciler starts
        # in seconds); removed before the plan reads, so an add landing during the plan asks again
        for ((t = 0; t < ${BLAVE_ACCOUNTS_RECHECK_S:-60}; t++)); do
            [ -e state/accounts_replan ] && break
            sleep 1 & wait $!   # a TERM is handled at once, not after the sleep
        done
        rm -f state/accounts_replan
    done
}

echo "auto-trading started"
next_plan
if [ "${PLAN_LINE%% *}" != "single" ]; then
    run_accounts
fi

while true; do
    python3 manager/reconciler.py
    EXIT_CODE=$?
    if [ "$EXIT_CODE" -eq 78 ]; then
        # reconciler.py ACCOUNT_MISSING_EXIT: several exchange accounts, none given to this reconciler
        echo "several exchange accounts on this machine and no BLAVE_ACCOUNT for this reconciler — not trading; retrying in 60s"
        next_plan
        if [ "${PLAN_LINE%% *}" != "single" ]; then
            # an account was added while this machine ran one: one reconciler per account from here on
            exec bash "$0"
        fi
        # its marker (state/accounts_runtime_missing, reason unset) goes out as accounts_runtime_missing — the user's one notice
        sleep 60
        continue
    fi
    if [ "$EXIT_CODE" -eq 75 ]; then
        # reconciler.py DUPLICATE_EXIT: another reconciler already runs here
        echo "another reconciler is running — retrying in 10s"
        sleep 10
        continue
    fi
    MSG="$(get_msg watchdog_restart '⚠️ System restarted (code {code}), resuming in 10s' "$EXIT_CODE")"
    echo "$MSG"
    if hang_kill_recent; then
        echo "killed by the hang watch — the next reconciler sends the notice"
    elif exit_due; then
        notify "$MSG"
    fi
    sleep 10
done
