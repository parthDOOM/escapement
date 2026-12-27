# usbevents.ps1 SECONDS TAG: Windows' own device arrivals (2) and removals (3) while a run goes on, into log-usb-events.txt
param([int]$Seconds = 40, [string]$Tag = "")
Register-CimIndicationEvent -ClassName Win32_DeviceChangeEvent -SourceIdentifier dev | Out-Null
$t0 = Get-Date; Start-Sleep $Seconds
$e = @(Get-Event -SourceIdentifier dev -ErrorAction SilentlyContinue | ForEach-Object { "{0}@{1:N1}s" -f $_.SourceEventArgs.NewEvent.EventType, ($_.TimeGenerated - $t0).TotalSeconds })
$a = @($e -match '^2@').Count; $r = @($e -match '^3@').Count
$m = "events ${Tag}: arrivals $a, removals $r; $($e -join ' ')"; Write-Output $m; [IO.File]::AppendAllText("$PSScriptRoot\log-usb-events.txt", "$m`n")
