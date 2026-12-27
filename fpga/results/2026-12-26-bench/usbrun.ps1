# usbrun.ps1 TAG MODULE [more text]: one typed line through bench.ps1 usb, its window kept in front, everything in log-usb.txt
param([string]$Tag, [string]$Module = "usbbench", [string]$More = "", [string]$Opts = "")
$H = $PSScriptRoot; $env:ESC_WSL_DISTRO = "kali-linux"; $env:ESC_USB_MODULE = $Module; $log = "$H\log-usb.txt"
$t = Get-Date; $head = "== usb $Tag, $Module, $($t.ToString('dd MMMM yyyy, HH:mm:ss'))"
$f = Start-Process powershell -PassThru -WindowStyle Hidden -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$H\focus.ps1`"", "-Seconds", "120", "-Log", "`"$H\log-usb-focus.txt`"")
$a = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "$H\repo\fpga\tangprimer25k\bench.ps1", "usb"); if ($More) { $a += $More }; if ($Opts) { $a += @("-Opts", $Opts) }
$ErrorActionPreference = "Continue"
$out = & powershell @a 2>&1 | ForEach-Object { "$_" }
$ok = [bool]($out -match "^USB: PASS"); if (-not $f.HasExited) { $f.WaitForExit(3000) | Out-Null }; if (-not $f.HasExited) { Stop-Process -Id $f.Id }
$res = "$((Get-Date).ToString('HH:mm'))  usb $Tag ($Module)  $(if ($ok) { 'PASS' } else { 'FAIL' })  $([int]((Get-Date) - $t).TotalSeconds) s"
$text = (@($head) + $out + $res) -join "`n"
[IO.File]::AppendAllText($log, $text + "`n"); [IO.File]::AppendAllText("$H\summary.txt", $res + "`n"); Write-Output $text
