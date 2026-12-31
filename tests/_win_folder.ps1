# The folder from shell/tools/win-folder/build.sh on a real Windows: opens, installs from its own wheels, is measured, closes,
# and leaves nothing behind. _win_folder.ps1 <zip>
param([string]$Zip)
$ErrorActionPreference = 'Stop'; [Console]::OutputEncoding = [Text.Encoding]::UTF8
$root = 'C:\BlaveDev'; $script:bad = 0
function Say($ok, $what) { if ($ok) { "ok   $what" } else { $script:bad++; "FAIL $what" } }
function Ours { @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith("$root\", [StringComparison]::OrdinalIgnoreCase) }) }
function Run($what) { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$root\folder.ps1" $what | Out-String }

# not through a pipe: the app would hold the other end of it for as long as it runs
function Open-It {
    $p = Start-Process powershell.exe -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "$root\folder.ps1", 'start' -NoNewWindow -PassThru
    $null = $p.Handle; [void]$p.WaitForExit(300000); $p.ExitCode
}

Expand-Archive -LiteralPath $Zip -DestinationPath $root -Force
$t = Get-Date
Say ((Open-It) -eq 0) 'opens'
$venv = "$root\data\blave\venv"
# every group's mark, then the trading daemon
$deadline = (Get-Date).AddMinutes(12); $n = 0
do {
    Start-Sleep -Seconds 5; $o = Ours
    $now = (Test-Path "$venv\.blave-sdk") -and (Test-Path "$venv\.blave-deps-1") -and @($o | Where-Object { $_.CommandLine -match 'local_daemon\.py' }).Count -and -not @($o | Where-Object { $_.CommandLine -match '-m pip' }).Count
    $n = if ($now) { $n + 1 } else { 0 }; $ready = $n -ge 4   # quiet between two groups is not the end
} until ($ready -or (Get-Date) -gt $deadline)
Say $ready ('installed and running, {0:N0} s after the start' -f ((Get-Date) - $t).TotalSeconds)
Get-ChildItem $venv -Force -Filter '.blave-*' | ForEach-Object { "     $($_.Name)" }
Say (-not @(Get-ChildItem "$root\data\pip" -Recurse -File -ErrorAction SilentlyContinue).Count) 'no package came from the network'
Say (@(Ours | Where-Object { $_.Name -eq 'electron.exe' }).Count -gt 1) 'the window process is up'
$prio = @(Ours | Where-Object { $_.Priority -gt 6 -and $_.CommandLine -notmatch '--type=' } | ForEach-Object { "$($_.Name) $($_.Priority)" })
Say (-not $prio.Count) "started below normal priority $($prio -join ', ')"
# the connect step's own packages, the way runtime\fubon_connect.py asks for them
$vpy = "$venv\Scripts\python.exe"
& $vpy -X utf8 -B -c "import sys, subprocess; sys.path.insert(0, r'$root\agent\runtime'); import fubon_connect as f; from importlib.metadata import version; r = subprocess.call([sys.executable, '-m', 'pip', 'install', '--quiet', *(n + '==' + v for n, v in f.PINS.items())]); sys.exit(r or any(version(n) != v for n, v in f.PINS.items()))"
Say ($LASTEXITCODE -eq 0) 'the connect packages install from the folder, at their pins'
# a watcher started without a window outlives the window it watches, and sees it go
[IO.File]::WriteAllText("$root\data\watch.py", @'
import ctypes, os, subprocess, sys, time
if len(sys.argv) < 3:
    subprocess.Popen([sys.executable, __file__, sys.argv[1], str(os.getpid())], creationflags=0x08000000, stdin=-3, stdout=-3, stderr=-3)
    time.sleep(600)
k = ctypes.WinDLL('kernel32', use_last_error=True)
k.OpenProcess.restype = ctypes.c_void_p
h = k.OpenProcess(0x00100000, False, int(sys.argv[2]))
gone = lambda: not h or k.WaitForSingleObject(ctypes.c_void_p(h), 0) == 0
open(sys.argv[1], 'a').write('up' if not gone() else 'lost')
while not gone():
    time.sleep(.2)
open(sys.argv[1], 'a').write(' gone')
'@)
$w = Start-Process $vpy -ArgumentList '-B', "$root\data\watch.py", "$root\data\watch.txt" -PassThru; Start-Sleep -Seconds 6
$before = Get-Content "$root\data\watch.txt" -Raw; Stop-Process -Id $w.Id -Force
Start-Sleep -Seconds 3; $after = Get-Content "$root\data\watch.txt" -Raw
Say ($before -eq 'up' -and $after -eq 'up gone') "a watcher sees its window close ($before / $after)"
'-- just after installing'; $c = Run check; $c
Start-Sleep -Seconds 120
'-- two minutes later'; $c = Run check; $c
Say ($c -match '沒有對外開的 port') 'listens on this computer only'
Say ($c -notmatch '\[(登錄檔|開機啟動|開始功能表|排程|服務|防火牆|使用者資料夾)') 'nothing left outside the folder'
'-- folder.log'; Get-Content "$root\data\folder.log" -Encoding UTF8 -ErrorAction SilentlyContinue
$t = Get-Date; $out = Run stop; $out
Say ($LASTEXITCODE -eq 0 -and -not (Ours)) ('closes, {0:N0} s' -f ((Get-Date) - $t).TotalSeconds)
Say ($out -notmatch '強制關掉|直接關掉它') 'closes by itself'
[void](Open-It); Start-Sleep -Seconds 40
Say (@(Ours | Where-Object { $_.CommandLine -match 'local_daemon\.py' }).Count) 'opens again'
[void](Run stop)
Say (-not (Ours)) 'closes again'
Remove-Item -LiteralPath $root -Recurse -Force
Say (-not (Test-Path $root)) 'deleting the folder removes it'
if ($script:bad) { "$($script:bad) failed"; exit 1 }
'all passed'
