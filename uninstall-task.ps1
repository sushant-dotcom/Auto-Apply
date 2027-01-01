# Stops the daily runs. Your settings and history stay in this folder.
Unregister-ScheduledTask -TaskName 'Auto-Apply' -Confirm:$false
Write-Host 'Auto-Apply will no longer run by itself.'
