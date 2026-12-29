# Watchdog wrapper — restarts reconciler.py on crash; one Telegram alert when it keeps exiting (Test-ExitDue).
# Windows equivalent of manager/start_reconciler.sh.
#
# Usage (manual, mirrors Linux's tmux-based start):
#   powershell -ExecutionPolicy Bypass -File manager\start_reconciler_windows.ps1
#
# Intended supervision (NSSM — see references/manager.md). DEMAND_START on
# purpose: trading is opt-in and a reboot must force it OFF (the user starts
# it again explicitly); crash recovery while running is NSSM's AppExit
# restart, independent of the start type:
#   nssm install blaveclaw-reconciler powershell.exe "-ExecutionPolicy Bypass -File %BLAVE_AGENT_HOME%\workspace\manager\start_reconciler_windows.ps1"
#   nssm set blaveclaw-reconciler AppDirectory %BLAVE_AGENT_HOME%\workspace
#   nssm set blaveclaw-reconciler Start SERVICE_DEMAND_START
#   nssm start blaveclaw-reconciler
# (%BLAVE_AGENT_HOME% defaults to C:\openclaw if unset — see references/deployment.md)

# A resident process is never part of an agent turn: drop the turn's variables (see start_reconciler.sh)
if ($env:BLAVE_TURN_INTERRUPT_FILE -or $env:BLAVE_TURN_PID) { Remove-Item Env:BLAVE_TEST_HANG_BEFORE_SEND -ErrorAction SilentlyContinue }
Remove-Item Env:BLAVE_TURN_INTERRUPT_FILE -ErrorAction SilentlyContinue
Remove-Item Env:BLAVE_TURN_PID -ErrorAction SilentlyContinue
$Workspace = Split-Path -Parent $PSScriptRoot
Set-Location $Workspace

# Pin the whole PS↔python pipe chain to UTF-8. Without this, Get-Msg's python
# prints UTF-8 but PowerShell decodes it with the console/OEM codepage, so any
# non-ASCII template char (✅/⚠️/中文) reaches Telegram as mojibake
# (live-observed 2026-08-17, uid=1 first reconciler start).
#
# $OutputEncoding controls how PS decodes a NATIVE COMMAND's stdout (the `python
# - $Msg` pipe below) — that's the one causing the mojibake, and it's a plain
# .NET object property, safe under NSSM's no-console service context.
# [Console]::OutputEncoding is a DIFFERENT thing (how PS's own host WRITES to a
# console) and its setter needs a real console handle — it throws
# "The handle is invalid" under NSSM (audit P2-1, no console to attach to).
# Wrapped so that throw can't abort the rest of this script (and with it the
# watchdog loop that's supposed to keep reconciler.py alive).
$OutputEncoding = New-Object Text.UTF8Encoding $false
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
$env:PYTHONIOENCODING = 'utf-8'

function Notify($Msg) {
    $py = @'
import sys, os
sys.path.insert(0, '.')
from lib.notify import make_sender
text = sys.argv[1]
send = make_sender()
send(text)
'@
    $py | python - $Msg
}

function Get-Msg($Key, $Default, $Arg) {
    $py = @'
import sys
sys.path.insert(0, '.')
from lib.portfolio import load_portfolio_config
cfg  = load_portfolio_config()
msgs = cfg.get('messages', {})
key, default, arg = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ''
tpl  = msgs.get(key, default)
print(tpl.format(code=arg) if arg else tpl)
'@
    if ($Arg) {
        return ($py | python - $Key $Default $Arg)
    } else {
        return ($py | python - $Key $Default)
    }
}

# Same as start_reconciler.sh: a kill by the runtime's hang watch (state\execution\hang_kill.json,
# written within 15 minutes) gets its one notice from the next reconciler, not this alert too.
function Test-HangKillRecent {
    try {
        $at = (Get-Content -Raw 'state\execution\hang_kill.json' -ErrorAction Stop | ConvertFrom-Json).at
        $now = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0
        return ($at -is [ValueType]) -and ($now - $at -ge 0) -and ($now - $at -le 900)
    } catch {
        return $false
    }
}

# Same as start_reconciler.sh exit_due: the third exit within an hour is told, then at most one an hour.
$script:Exits = @()
$script:ExitTold = $null
function Test-ExitDue {
    $now = Get-Date
    $script:Exits = @($script:Exits | Where-Object { ($now - $_).TotalSeconds -lt 3600 }) + $now
    if ($script:Exits.Count -lt 3) { return $false }
    if ($script:ExitTold -and ($now - $script:ExitTold).TotalSeconds -lt 3600) { return $false }
    $script:ExitTold = $now
    return $true
}

Write-Output 'auto-trading started'

while ($true) {
    python manager\reconciler.py
    $ExitCode = $LASTEXITCODE
    if ($ExitCode -eq 78) {
        # reconciler.py ACCOUNT_MISSING_EXIT: several exchange accounts, none given to this reconciler
        Write-Output 'several exchange accounts on this machine and no BLAVE_ACCOUNT for this reconciler - not trading; retrying in 60s'
        # its marker (state\accounts_runtime_missing, reason unset) goes out as accounts_runtime_missing - the user's one notice
        Start-Sleep -Seconds 60
        continue
    }
    if ($ExitCode -eq 75) {
        # reconciler.py DUPLICATE_EXIT: another reconciler already runs here
        Write-Output 'another reconciler is running - retrying in 10s'
        Start-Sleep -Seconds 10
        continue
    }
    $Msg = Get-Msg 'watchdog_restart' '⚠️ System restarted (code {code}), resuming in 10s' $ExitCode
    Write-Output $Msg
    if (Test-HangKillRecent) {
        Write-Output 'killed by the hang watch - the next reconciler sends the notice'
    } elseif (Test-ExitDue) {
        Notify $Msg
    }
    Start-Sleep -Seconds 10
}
