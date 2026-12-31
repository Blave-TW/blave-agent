# start / check / stop for the folder build. Everything it writes is under this folder's data\; nothing is installed and no
# system setting is changed. Only processes whose program file is inside this folder are ever listed or ended.
param([ValidateSet('start', 'check', 'stop')][string]$Do = 'check')
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$root = (Resolve-Path -LiteralPath $PSScriptRoot).ProviderPath.TrimEnd('\')
$data = "$root\data"; $blave = "$data\blave"; $venv = "$blave\venv"; $shell = "$root\agent\shell"
$kit = "$root\kit\trade.py"   # an optional test kit: prepare before the app opens, closing / leftover when it ends
$exe = "$root\electron\electron.exe"; $py = "$shell\vendor\python-win-x64\python.exe"

function Stop-Here($why) { Write-Host "停：$why" -ForegroundColor Yellow; exit 1 }

function Get-Ours {
    @(Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith("$root\", [StringComparison]::OrdinalIgnoreCase) })
}

# names only, read only: the places an app can leave something outside its own folder
function Get-Shared {
    $ErrorActionPreference = 'Continue'   # 5.1 turns a native program's stderr into a stop
    $o = [ordered]@{}
    $o['登錄檔 CLSID'] = @(Get-ChildItem 'HKCU:\Software\Classes\CLSID' -ErrorAction SilentlyContinue | ForEach-Object PSChildName)
    $o['登錄檔 AppUserModelId'] = @(Get-ChildItem 'HKCU:\Software\Classes\AppUserModelId' -ErrorAction SilentlyContinue | ForEach-Object PSChildName)
    $o['開機啟動'] = @(foreach ($h in 'HKCU', 'HKLM') {
        $k = Get-Item "${h}:\Software\Microsoft\Windows\CurrentVersion\Run" -ErrorAction SilentlyContinue
        if ($k) { $k.Property | ForEach-Object { "$h $_" } } })
    $o['開始功能表'] = @(foreach ($d in 'Programs', 'CommonPrograms') {
        Get-ChildItem ([Environment]::GetFolderPath($d)) -Recurse -Filter *.lnk -ErrorAction SilentlyContinue |
            ForEach-Object { "$($_.Name) $($_.LastWriteTimeUtc.ToString('s'))" } })
    $o['排程'] = @(schtasks.exe /query /fo csv /nh 2>$null | ForEach-Object { ($_ -split '","')[0].Trim('"') } | Where-Object { $_ -like '\*' })
    $o['服務'] = @(Get-Service -ErrorAction SilentlyContinue | ForEach-Object Name)
    $o['防火牆規則數'] = @([string]@(Get-Item 'HKLM:\SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules' -ErrorAction SilentlyContinue).Property.Count)
    $o['憑證'] = @(foreach ($d in 'CurrentUser', 'LocalMachine') { Get-ChildItem "Cert:\$d\My", "Cert:\$d\Root", "Cert:\$d\CA" -ErrorAction SilentlyContinue | ForEach-Object { "$d $($_.Thumbprint)" } })
    $o['認證管理員'] = @(cmdkey.exe /list 2>$null | ForEach-Object { if ($_ -match 'target=(.+)$') { $Matches[1].Trim() } })
    $o['憑證檔'] = @(foreach ($d in 'Desktop', 'MyDocuments', 'UserProfile') {   # how many, not their names: a name can hold an id number
        $p = [Environment]::GetFolderPath($d); if ($d -eq 'UserProfile') { $p = "$p\Downloads" }
        $n = @(Get-ChildItem -LiteralPath $p -Filter *.pfx -Recurse -ErrorAction SilentlyContinue).Count; if ($n) { "$d 有 $n 個 .pfx" } })
    $local = [Environment]::GetFolderPath('LocalApplicationData'); $roam = [Environment]::GetFolderPath('ApplicationData')
    $o['使用者資料夾'] = @(foreach ($d in $local, $roam) { Get-ChildItem -LiteralPath $d -Directory -ErrorAction SilentlyContinue | ForEach-Object FullName })
    $o
}

function Show-Shared {
    if (-not (Test-Path -LiteralPath "$data\before.json")) { Write-Host '沒有開啟前的紀錄，不能比對。'; return }
    $was = Get-Content -LiteralPath "$data\before.json" -Raw -Encoding UTF8 | ConvertFrom-Json; $now = Get-Shared; $n = 0
    foreach ($k in $now.Keys) {
        $a = @($was.$k | Where-Object { $_ }); $b = @($now[$k] | Where-Object { $_ })
        foreach ($x in $b) { if ($a -notcontains $x) { $n++; Write-Host "  多了 [$k] $x" } }
        foreach ($x in $a) { if ($b -notcontains $x) { $n++; Write-Host "  少了 [$k] $x" } }
    }
    if ($n) { Write-Host "跟開啟前比，有 $n 處不一樣。別的程式也可能造成，整段貼給 Claude。" -ForegroundColor Yellow }
    else { Write-Host '跟開啟前比：登錄檔、開機啟動、開始功能表、排程、服務、防火牆、憑證、認證管理員、使用者資料夾都一樣。' }
}

function Show-Ours {
    $ours = Get-Ours
    if (-not $ours) { Write-Host '這個資料夾的程式：沒有在跑。'; return }
    $cpus = [Environment]::ProcessorCount; $t0 = @{}
    foreach ($p in $ours) { $t0[[int]$p.ProcessId] = ($p.KernelModeTime + $p.UserModeTime) / 1e7 }
    Start-Sleep -Seconds 10
    $mb = 0; $cpu = 0
    foreach ($p in Get-Ours) {
        $id = [int]$p.ProcessId; if (-not $t0.ContainsKey($id)) { continue }
        $c = (($p.KernelModeTime + $p.UserModeTime) / 1e7 - $t0[$id]) / 10 / $cpus * 100; $m = $p.WorkingSetSize / 1MB; $mb += $m; $cpu += $c
        $script = if ($p.CommandLine -match '([\w]+\.py)') { $Matches[1] } elseif ($p.CommandLine -match '--type=([\w-]+)') { $Matches[1] } else { '' }
        Write-Host ('  {0,6}  {1,-14} {2,-26} CPU {3,5:N1}%  {4,5:N0} MB  優先權 {5}' -f $id, $p.Name, $script, $c, $m, $p.Priority)
    }
    Write-Host ('合計 CPU {0:N1}%（整台電腦，看 10 秒）、記憶體 {1:N0} MB。優先權 6 是低於標準，8 是標準。' -f $cpu, $mb)
    $ids = @($ours | ForEach-Object { [int]$_.ProcessId })
    $open = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $ids -contains [int]$_.OwningProcess -and $_.LocalAddress -notin '127.0.0.1', '::1' })
    if ($open) { Write-Host "有對外開的 port：$($open.LocalPort -join '、')" -ForegroundColor Yellow } else { Write-Host '沒有對外開的 port。' }
}

if ($Do -eq 'check') { Show-Ours; Show-Shared; exit 0 }

if ($Do -eq 'stop') {
    $ours = Get-Ours
    if (Test-Path -LiteralPath $kit) {
        if ($ours | Where-Object { $_.CommandLine -match 'trade\.py"? run' }) { Stop-Here '買賣的視窗還在，先把它做完。' }
        & $py -X utf8 -B $kit closing; if ($LASTEXITCODE) { Stop-Here '沒有關，app 還開著。' }
    }
    $main = @($ours | Where-Object { $_.Name -eq 'electron.exe' -and $_.CommandLine -notmatch '--type=' })
    foreach ($m in $main) { $p = Get-Process -Id $m.ProcessId -ErrorAction SilentlyContinue; if ($p) { [void]$p.CloseMainWindow() } }
    if ($main) { Write-Host '關閉中。app 跳出確認框的話，請在那裡按結束；40 秒沒按會直接關掉。' }
    for ($i = 0; $i -lt 40 -and (Get-Ours); $i++) { Start-Sleep -Seconds 1 }
    # the window is gone or answers nobody: end the app alone; its daemon sees the pipe close, stops trading and logs out by itself
    foreach ($m in $main) { $p = Get-Ours | Where-Object { $_.ProcessId -eq $m.ProcessId }; if ($p) { Write-Host 'app 沒有自己結束，直接關掉它。'; Stop-Process -Id $m.ProcessId -Force -ErrorAction SilentlyContinue } }
    for ($i = 0; $i -lt 40 -and (Get-Ours); $i++) { Start-Sleep -Seconds 1 }
    foreach ($p in Get-Ours) { Write-Host "沒有自己結束，強制關掉：$($p.ProcessId) $($p.Name)"; Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
    $left = Get-Ours
    if ($left) { Stop-Here "還有 $(@($left).Count) 支沒關掉：$(@($left.ProcessId) -join '、')。整段貼給 Claude。" }
    Write-Host '都關掉了，這個資料夾沒有程式在跑。這裡不會平倉，有部位請自己確認。'
    Show-Shared
    if (Test-Path -LiteralPath $kit) { & $py -X utf8 -B $kit leftover; if ($LASTEXITCODE) { exit 1 } }
    Write-Host '不用了就刪掉整個資料夾：點一下資料夾，按 Shift 加 Delete，不要留在資源回收筒。'
    exit 0
}

# ── start ──
if (-not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { Stop-Here '這台不是 64 位元的 Intel 或 AMD 電腦，富邦元件裝不了。' }
if ([Environment]::OSVersion.Version.Major -lt 10) { Stop-Here '要 Windows 10 以上。' }
if ($root.Length -gt 40) { Stop-Here "資料夾路徑太長（$($root.Length) 個字）。搬到 C:\ 底下再開。" }
if ($root -match '[&%!^"]') { Stop-Here '資料夾路徑有特殊符號。搬到 C:\ 底下再開。' }
foreach ($f in $exe, $py, "$shell\main.js", "$root\shim.js", "$root\wheels") { if (-not (Test-Path -LiteralPath $f)) { Stop-Here "少了 $f。重新解壓縮一次。" } }
$up = [bool](Get-Ours)
if ($up) { Write-Host '已經開著，把視窗叫回來。' }
elseif ((Get-PSDrive -Name $root.Substring(0, 1)).Free -lt 4GB) { Stop-Here '硬碟剩不到 4 GB。' }
[Diagnostics.Process]::GetCurrentProcess().PriorityClass = 'BelowNormal'   # what is started from here inherits it
if ((Test-Path -LiteralPath "$data\root.txt") -and (Get-Content -LiteralPath "$data\root.txt" -Raw -Encoding UTF8) -ne $root) { Stop-Here '這個資料夾搬過位置。搬回原本的地方，或刪掉重新解壓縮。' }
foreach ($d in $blave, "$data\ud", "$data\home", "$data\roaming", "$data\local", "$data\temp") { [void][IO.Directory]::CreateDirectory($d) }
[IO.File]::WriteAllText("$data\root.txt", $root, [Text.UTF8Encoding]::new($false))
if (-not (Test-Path -LiteralPath "$data\before.json")) { [IO.File]::WriteAllText("$data\before.json", (Get-Shared | ConvertTo-Json -Depth 4), [Text.UTF8Encoding]::new($false)) }

# this process and its children only
foreach ($k in @(Get-ChildItem Env: | ForEach-Object Name)) { if ($k -match '^(BLAVE_|PYTHON|PIP_|ELECTRON_|NODE_|CODEX_|CLAUDE_|ANTHROPIC_|OPENAI_)') { Remove-Item "Env:$k" } }
$env:BLAVE_HOME = $blave; $env:BLAVE_PIP_CACHE_DIR = "$data\pip"
$env:USERPROFILE = "$data\home"; $env:APPDATA = "$data\roaming"; $env:LOCALAPPDATA = "$data\local"; $env:TEMP = "$data\temp"; $env:TMP = "$data\temp"

# opens at the workspace instead of the choice of an AI: no AI and no sign-in is part of this build (choosing one still works)
if (-not (Test-Path -LiteralPath "$data\ud\connect.json")) {
    [IO.File]::WriteAllText("$data\ud\connect.json", (@{ kind = 'claude'; path = "$root\no-ai"; email = $null } | ConvertTo-Json -Compress), [Text.UTF8Encoding]::new($false))
}

if (-not (Test-Path -LiteralPath "$data\ud\ui-prefs.json")) { [IO.File]::WriteAllText("$data\ud\ui-prefs.json", '{"introSeen":true,"mktAsk":false}', [Text.UTF8Encoding]::new($false)) }   # no first-run tour

# the app fills this venv itself; pip.ini makes every pip in it take packages from wheels\ and nowhere else
if (-not (Test-Path -LiteralPath "$venv\pip.ini")) {
    Write-Host '第一次開，先準備（約一分鐘）。'
    & $py -I -m venv $venv; if ($LASTEXITCODE) { Stop-Here 'Python 環境建不起來。整段貼給 Claude。' }
    [IO.File]::WriteAllText("$venv\pip.ini", "[global]`nno-index = true`nfind-links = $(([Uri]"$root\wheels").AbsoluteUri)`n", [Text.UTF8Encoding]::new($false))
}
if (-not $up -and (Test-Path -LiteralPath $kit)) { & $py -X utf8 -B $kit prepare; if ($LASTEXITCODE) { Stop-Here '測試策略放不進去。整段貼給 Claude。' } }
$p = New-Object Diagnostics.ProcessStartInfo $exe
$p.Arguments = "-r `"$root\shim.js`" `"$shell`" `"--user-data-dir=$data\ud`""
$p.WorkingDirectory = $data; $p.UseShellExecute = $false
[void][Diagnostics.Process]::Start($p)
if ($up) { exit 0 }
Write-Host '開好了。第一次要等幾分鐘安裝元件，畫面會寫進度。這個視窗可以關掉。'
