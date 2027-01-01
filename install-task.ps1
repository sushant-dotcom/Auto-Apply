# Runs Auto-Apply shortly after you log in or unlock the laptop.
# Opening the lid is usually an unlock, not a login, so both are needed.
# Auto-Apply itself makes sure it only does its work once a day.
$ErrorActionPreference = 'Stop'

$python = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { throw 'Run setup.bat first.' }
$me = "$env:USERDOMAIN\$env:USERNAME"

$action = New-ScheduledTaskAction -Execute $python -Argument '-m autoapply run --scheduled' `
    -WorkingDirectory $PSScriptRoot

$atLogon = New-ScheduledTaskTrigger -AtLogOn -User $me
$atLogon.Delay = 'PT2M'

$class = Get-CimClass -Namespace 'ROOT\Microsoft\Windows\TaskScheduler' -ClassName 'MSFT_TaskSessionStateChangeTrigger'
$atUnlock = New-CimInstance -CimClass $class -ClientOnly -Property @{
    StateChange = [uint32]8   # 8 = session unlock
    UserId      = $me
    Delay       = 'PT1M'
    Enabled     = $true
}

# By default Windows does not start tasks on battery power.
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 3)
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited

try {
    Register-ScheduledTask -TaskName 'Auto-Apply' -Action $action -Trigger @($atLogon, $atUnlock) `
        -Settings $settings -Principal $principal -Force `
        -Description 'Applies to jobs and emails HR once a day.' | Out-Null
} catch {
    Write-Host "Windows did not allow the scheduled task: $($_.Exception.Message)"
    Write-Host 'Right-click setup.bat and choose "Run as administrator" to try again.'
    exit 1
}
Write-Host 'Scheduled: once a day, shortly after you log in or unlock.'
