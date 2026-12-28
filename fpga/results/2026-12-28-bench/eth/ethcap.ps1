# ethcap.ps1 (as administrator): the chip's frames captured by the laptop, whole: 20 plain, 40 with a takeover inside each, 10 of the control
$ErrorActionPreference = "Continue"; $H = $PSScriptRoot; Set-Location $H; $env:PYTHONUTF8 = "1"; $env:ESC_WSL_DISTRO = "kali-linux"
$env:Path = "<home>\AppData\Local\Programs\Python\Python310;<home>\AppData\Local\Programs\Python\Python310\Scripts;" + $env:Path
$D = "$H\eth\capture"; New-Item -ItemType Directory -Force $D | Out-Null
$ok = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $ok) { Write-Host "Not administrator: open PowerShell with 'Run as administrator' and give the same command." -ForegroundColor Red; exit 1 }
function Pk([string]$a) { $o = cmd /c "pktmon $a 2>&1"; if ($LASTEXITCODE) { Write-Host "pktmon $a : $o" }; return }
function Capture([string]$name, [scriptblock]$body) {
    Pk "stop" *> $null; Pk "filter remove" *> $null
    Remove-Item "$D\$name.etl", "$D\$name.pcapng" -ErrorAction SilentlyContinue
    Pk "filter add EscapementEth -d 34997"; Pk "start --capture --comp nics --pkt-size 0 -f ""$D\$name.etl"""
    & $body
    Start-Sleep 2; Pk "stop"; Pk "etl2pcap ""$D\$name.etl"" -o ""$D\$name.pcapng"""; Pk "filter remove"
}
Capture "frames" {
    Write-Host "1 of 3: 20 plain frames" -ForegroundColor Cyan; python ethrun.py tx cap-tx "count=20, interval_ms=300, settle_ms=8000" | Select-String "eth:|change"
    Write-Host "2 of 3: 40 long frames, the driving copy stopped inside each" -ForegroundColor Cyan; python ethpairrun.py tx cap-pair count=40 gap_ms=30 hi=560 seed=11 | Select-String "ethpair:|change"
}
Capture "control" { Write-Host "3 of 3: the control, 10 frames without an understudy" -ForegroundColor Cyan; python ethpairrun.py single cap-control count=10 gap_ms=30 hi=560 seed=12 | Select-String "ethpair:|change" }
python ethcap.py
