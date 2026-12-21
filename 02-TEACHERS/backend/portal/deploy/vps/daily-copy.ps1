# Windows PowerShell 5.1. Run as the owner, never as SYSTEM.
[CmdletBinding(DefaultParameterSetName='Fetch')]
param(
    [Parameter(ParameterSetName='Test',Mandatory)][switch]$SelfTest,
    [Parameter(ParameterSetName='Warning',Mandatory)][switch]$ShowWarning,
    [Parameter(ParameterSetName='Prepare',Mandatory)][switch]$Prepare,
    [Parameter(ParameterSetName='Fetch',Mandatory)]
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9.-]*$')][string]$Server,
    [Parameter(ParameterSetName='Fetch')][switch]$Schedule
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$format="yyyy-MM-dd'T'HHmmss'Z'"
$pattern='^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{6}Z$'
$files=@('data.tar.gz','database.sql.gz','short-links.map')
$fake=$null
$ascii=[Text.Encoding]::ASCII
$root=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) TeachersGamesBackups

function Get-TimeOfCopy($Name) {
    [datetime]::ParseExact($Name,$format,[Globalization.CultureInfo]::InvariantCulture,
        [Globalization.DateTimeStyles]::AssumeUniversal -bor [Globalization.DateTimeStyles]::AdjustToUniversal)
}
function Test-Link($Item) { [bool]($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) }
function Set-PrivateFolder {
    if ($root -notmatch '^[A-Za-z]:\\' -or $root -match 'OneDrive|Dropbox|iCloud|Google Drive') { throw 'Use local storage.' }
    foreach ($cloud in @($env:OneDrive,$env:OneDriveConsumer,$env:OneDriveCommercial)) {
        if ($cloud -and $root.StartsWith($cloud,[StringComparison]::OrdinalIgnoreCase)) { throw 'Cloud folder.' }
    }
    $part=Get-Item -LiteralPath (Split-Path $root) -Force
    while ($part) {
        if (Test-Link $part) { throw 'Redirected folder.' }
        $part=$part.Parent
    }
    $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User
    $acl=New-Object Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true,$false)
    $acl.SetOwner($sid)
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid,'FullControl','ContainerInherit,ObjectInherit','None','Allow'))
    if (!(Test-Path -LiteralPath $root)) { [void][IO.Directory]::CreateDirectory($root,$acl) }
    if (Test-Link (Get-Item -LiteralPath $root -Force)) { throw 'Redirected storage.' }
    $actual=Get-Acl -LiteralPath $root
    if (!$actual.AreAccessRulesProtected -or $actual.GetOwner([Security.Principal.SecurityIdentifier]).Value -ne $sid.Value) { throw 'Private storage required.' }
    foreach ($rule in $actual.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])) {
        if ($rule.IdentityReference.Value -ne $sid.Value) { throw 'Another account has access.' }
    }
}
function Test-Whole($Folder) {
    try {
        if (Test-Link (Get-Item -LiteralPath $Folder -Force)) { return $false }
        $items=@(Get-ChildItem -LiteralPath $Folder -Force)
        foreach ($item in $items) {
            if ((Test-Link $item) -or $item.PSIsContainer -or !$item.Length) { return $false }
        }
        $manifest=Join-Path $Folder SHA256SUMS
        if ((Get-Item -LiteralPath $manifest).Length -gt 512) { return $false }
        $seen=@()
        foreach ($line in [IO.File]::ReadAllLines($manifest,$ascii)) {
            if ($line -cnotmatch '^([0-9a-f]{64})  ([a-z.-]+)$') { return $false }
            $want=$Matches[1]
            $name=$Matches[2]
            if ($name -cnotin $files -or $name -in $seen) { return $false }
            $seen+=$name
            if ((Get-FileHash -LiteralPath (Join-Path $Folder $name) -Algorithm SHA256).Hash -ne $want) { return $false }
        }
        return ('data.tar.gz' -in $seen -and 'database.sql.gz' -in $seen -and $items.Count -eq ($seen.Count+1))
    } catch { return $false }
}
function Invoke-Reader($Request,$OutputFile=$null) {
    if ($fake) {
        if ($Request -eq 'list') {
            foreach ($p in (Get-ChildItem -LiteralPath $fake -Directory)) {
                $names=@(Get-ChildItem -LiteralPath $p.FullName -Name)
                "$($p.Name) $($names -join ',')"
            }
        } elseif ($OutputFile) {
            $bits=$Request.Split(' ')
            [IO.File]::Copy((Join-Path (Join-Path $fake $bits[1]) $bits[2]),$OutputFile)
        }
        return
    }
    $proc=New-Object Diagnostics.Process
    $info=$proc.StartInfo
    $info.FileName="$env:WINDIR\System32\OpenSSH\ssh.exe"
    $info.Arguments='-T -F NUL -oBatchMode=yes -oIdentitiesOnly=yes -oStrictHostKeyChecking=yes -oConnectTimeout=20 -oServerAliveInterval=30 -oServerAliveCountMax=3 -i "'+$root+'\pc" tg-copy@'+$Server
    $info.UseShellExecute=$false
    $info.CreateNoWindow=$true
    $info.RedirectStandardInput=$true
    $info.RedirectStandardOutput=$true
    $info.RedirectStandardError=$true
    $dest=$null
    $started=$false
    try {
        $started=$proc.Start()
        if (!$started) { throw 'Cannot start OpenSSH.' }
        $errors=$proc.StandardError.ReadToEndAsync()
        $proc.StandardInput.WriteLine($Request)
        $proc.StandardInput.Close()
        if ($OutputFile) { $dest=[IO.File]::Open($OutputFile,'CreateNew','Write') }
        else { $dest=New-Object IO.MemoryStream }
        $transfer=$proc.StandardOutput.BaseStream.CopyToAsync($dest)
        if (!$transfer.Wait(3600000) -or !$proc.WaitForExit(30000)) { throw 'Timeout.' }
        if ($proc.ExitCode) { throw 'Reader failed.' }
        if (!$OutputFile) { $ascii.GetString($dest.ToArray()).Split([char]10) | Where-Object { $_ } }
    } finally {
        if ($dest) { $dest.Dispose() }
        if ($started -and !$proc.HasExited) { $proc.Kill() }
        $proc.Dispose()
    }
}
function Invoke-Copy($Now) {
    $good=@()
    $problems=@()
    $added=0
    foreach ($dir in (Get-ChildItem -LiteralPath $root -Directory)) {
        if ($dir.Name -cnotmatch $pattern) { continue }
        try {
            if ((Get-TimeOfCopy $dir.Name) -le $Now -and (Test-Whole $dir.FullName)) {
                $good+=$dir.Name
                continue
            }
        } catch {}
        $problems+='local-'+$dir.Name
    }
    try {
        $rows=@(Invoke-Reader 'list')
        if (!$rows.Count) { $problems+='empty' }
        foreach ($row in $rows) {
            $bits=$row.Split(' ')
            $stamp=$bits[0]
            if ($bits.Count -ne 2 -or $stamp -cnotmatch $pattern -or (Get-TimeOfCopy $stamp) -gt $Now) { throw 'Invalid date.' }
            if ($stamp -in $good) { continue }
            try {
                $aside='aside-'+$stamp+'-'+[guid]::NewGuid().ToString('N')
                $stage=Join-Path $root $aside
                [void][IO.Directory]::CreateDirectory($stage)
                $names=$bits[1].Split(',')
                foreach ($required in @('data.tar.gz','database.sql.gz','SHA256SUMS')) {
                    if ($required -cnotin $names) { throw 'In progress.' }
                }
                foreach ($name in $names) {
                    if ($name -cnotin ($files+@('SHA256SUMS'))) { throw 'Unknown file.' }
                    Invoke-Reader "get $stamp $name" (Join-Path $stage $name)
                }
                if (!(Test-Whole $stage)) { throw 'Checksum failure.' }
                $final=Join-Path $root $stamp
                if (Test-Path -LiteralPath $final) { [IO.Directory]::Move($final,(Join-Path $root "damaged-$aside")) }
                [IO.Directory]::Move($stage,$final)
                $good+=$stamp
                $added++
            } catch { $problems+=$stamp }
        }
        $good=@($good | Sort-Object)
        if ($good.Count) { Invoke-Reader "verified $($good[-1])" }
        if (!$problems.Count -and $good.Count -gt 30) {
            foreach ($old in ($good | Select-Object -First ($good.Count-30))) {
                [IO.Directory]::Delete((Join-Path $root $old),$true)
            }
            $good=@($good | Select-Object -Last 30)
        }
    } catch { $problems+='connection' }
    $newest='-'
    if ($good.Count) { $newest=@($good | Sort-Object)[-1] }
    $stale=(!$good.Count -or ($Now-(Get-TimeOfCopy $newest)).TotalDays -gt 3)
    $pending=Join-Path $root pending-alert
    if ($stale) {
        $problems+='stale'
        $marker=Join-Path $root last-alert
        $day=$Now.ToLocalTime().ToString('yyyy-MM-dd',[Globalization.CultureInfo]::InvariantCulture)
        try {
            if (!(Test-Path -LiteralPath $marker) -or [IO.File]::ReadAllText($marker) -ne $day) {
                if ($fake) {
                    [IO.File]::WriteAllText($marker,$day)
                } else {
                    [IO.File]::WriteAllText($pending,$day)
                    $cmd='-NoProfile -STA -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "'+$PSCommandPath+'" -ShowWarning'
                    Start-Process -FilePath "$PSHOME\powershell.exe" -ArgumentList $cmd -WindowStyle Hidden
                }
            }
        } catch { $problems+='notification' }
    } else {
        # A successful catch-up clears a warning that is still on the locked desktop.
        try { [IO.File]::Delete($pending) } catch { $problems+='notification' }
    }
    $result=if ($problems.Count) { $problems -join ',' } else { 'ok' }
    Add-Content -LiteralPath (Join-Path $root copy.log) -Encoding ASCII -Value "$($Now.ToString($format,[Globalization.CultureInfo]::InvariantCulture)) added=$added good=$($good.Count) newest=$newest $result"
    [pscustomobject]@{added=$added;good=$good.Count;failed=[bool]$problems.Count;alert=$stale}
}

function New-Fixture($Parent, $Age, $Kind) {
    $folder=Join-Path $Parent ($clock.AddDays(-$Age).ToString($format,[Globalization.CultureInfo]::InvariantCulture))
    [void][IO.Directory]::CreateDirectory($folder)
    $lines=@()
    foreach ($file in $files) {
        $path=Join-Path $folder $file
        [IO.File]::WriteAllBytes($path,[byte[]](116,101,115,116,0,255))
        if ($Kind -eq 'partial' -and $file -eq 'short-links.map') { continue }
        $lines+=((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()+'  '+$file)
    }
    if ($Kind -ne 'writing') { [IO.File]::WriteAllLines((Join-Path $folder SHA256SUMS),[string[]]$lines,$ascii) }
    if ($Kind -eq 'short') { [IO.File]::WriteAllBytes((Join-Path $folder data.tar.gz),[byte[]](116,101,115,116)) }
    if ($Kind -eq 'changed') { [IO.File]::WriteAllBytes((Join-Path $folder data.tar.gz),[byte[]](116,101,115,116,0,120)) }
}
if ($SelfTest) {
    $clock=Get-TimeOfCopy '2026-12-12T190000Z'
    $cases=Get-Content -LiteralPath (Join-Path $PSScriptRoot copy-cases.json) -Raw | ConvertFrom-Json
    foreach ($case in $cases) {
        $tmp=Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
        $root=Join-Path $tmp pc
        $fake=Join-Path $tmp server
        try {
            [void][IO.Directory]::CreateDirectory($root)
            for ($i=0;$i -lt $case.local;$i++) { New-Fixture $root ($case.age+$i) good }
            $kind=$case.server
            if ($kind -ne 'down') {
                [void][IO.Directory]::CreateDirectory($fake)
                if ($kind -eq 'older') { New-Fixture $fake 3 good }
                elseif ($kind -eq 'mixed') { New-Fixture $fake 0 changed }
                elseif ($kind -ne 'empty') { New-Fixture $fake 0 $kind }
                if ($kind -in @('mixed','multiple')) { New-Fixture $fake 1 good }
            }
            $got=Invoke-Copy $clock
            foreach ($field in @('added','good','failed','alert')) {
                if ($got.$field -ne $case.$field) { throw "FAIL $($case.case) $field" }
            }
            $real=@(Get-ChildItem -LiteralPath $root -Directory | Where-Object { $_.Name -cmatch $pattern -and (Test-Whole $_.FullName) })
            if ($real.Count -ne $case.good -or (Test-Path (Join-Path $root last-alert)) -ne $case.alert) { throw "FAIL $($case.case) on disk" }
            Write-Output "OK $($case.case)"
        } finally { if (Test-Path -LiteralPath $tmp) { [IO.Directory]::Delete($tmp,$true) } }
    }
    Write-Output "PASS $($cases.Count) cases"
    exit 0
}

Set-PrivateFolder
if ($Prepare) { Write-Output $root; exit 0 }
if ($ShowWarning) {
    # This process never takes the fetch lock. A locked screen must not count as acknowledgment.
    $pending=Join-Path $root pending-alert
    $marker=Join-Path $root last-alert
    try { $guard=[IO.File]::Open((Join-Path $root warning.lock),'OpenOrCreate','Write','None') }
    catch [IO.IOException] { exit 0 }
    try {
        if (!(Test-Path -LiteralPath $pending)) { exit 0 }
        Add-Type -AssemblyName System.Windows.Forms
        $window=New-Object System.Windows.Forms.Form
        $window.Text='Teachers.games'
        $window.StartPosition='CenterScreen'
        $window.AutoSize=$true
        $window.AutoSizeMode='GrowAndShrink'
        $window.FormBorderStyle='FixedDialog'
        $window.MinimizeBox=$false
        $window.MaximizeBox=$false
        $window.TopMost=$true
        $panel=New-Object System.Windows.Forms.FlowLayoutPanel
        $panel.FlowDirection='TopDown'
        $panel.AutoSize=$true
        $panel.Padding=[Windows.Forms.Padding]::new(16)
        $label=New-Object System.Windows.Forms.Label
        $label.AutoSize=$true
        $label.Text='No verified backup from the last three days. Check the PC copy log.'
        $ok=New-Object System.Windows.Forms.Button
        $ok.Text='OK'
        $ok.DialogResult=[Windows.Forms.DialogResult]::OK
        $panel.Controls.Add($label)
        $panel.Controls.Add($ok)
        $window.Controls.Add($panel)
        $window.AcceptButton=$ok
        $timer=New-Object System.Windows.Forms.Timer
        $timer.Interval=5000
        $timer.Add_Tick({ if (![IO.File]::Exists($pending)) { $window.Close() } })
        $timer.Start()
        try {
            if ($window.ShowDialog() -eq [Windows.Forms.DialogResult]::OK -and [IO.File]::Exists($pending)) {
                $ack=[datetime]::Now.ToString('yyyy-MM-dd',[Globalization.CultureInfo]::InvariantCulture)
                [IO.File]::WriteAllText($marker,$ack)
                [IO.File]::Delete($pending)
            }
        } finally { $timer.Dispose(); $window.Dispose() }
    } finally { $guard.Dispose() }
    exit 0
}
if ($Schedule) {
    $who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
    $action=New-ScheduledTaskAction -Execute "$PSHOME\powershell.exe" -Argument ('-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "'+$PSCommandPath+'" -Server '+$Server)
    $settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 8)
    $daily=New-ScheduledTaskTrigger -Daily -At '04:30'
    $login=New-ScheduledTaskTrigger -AtLogOn -User $who
    $principal=New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName 'Teachers.games daily copy' -Action $action -Settings $settings -Trigger @($daily,$login) -Principal $principal -Force
    exit 0
}
$lock=[IO.File]::Open((Join-Path $root lock),'OpenOrCreate','Write','None')
try {
    $result=Invoke-Copy ([datetime]::UtcNow)
    Write-Output $result
    if ($result.failed) { exit 1 }
} finally { $lock.Dispose() }
