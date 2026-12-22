$ErrorActionPreference = "Stop"
$restore = Join-Path $PSScriptRoot 'pico-restore.uf2'
if (-not (Test-Path -LiteralPath $restore)) { throw 'Missing Pico restore image' }
$ports = @(mpremote devs | Where-Object { $_ -match ' E6614864D37BA436 2e8a:000a ' })
$vol = @(Get-Volume | Where-Object { $_.FileSystemLabel -eq 'RPI-RP2' -and $_.DriveLetter })
if ($ports.Count -eq 1 -and $vol.Count -eq 0) {
    $doomPort = ($ports[0] -split '\s+')[0]
    python -c "import serial,time,sys; p=serial.Serial(sys.argv[1],1200); time.sleep(0.1); p.close()" $doomPort
    $deadline = (Get-Date).AddSeconds(25)
    do {
        $vol = @(Get-Volume | Where-Object { $_.FileSystemLabel -eq 'RPI-RP2' -and $_.DriveLetter })
        if ($vol.Count) { break }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
}
if ($vol.Count -ne 1 -or -not (usbipd list | Select-String '^2-2\s+2e8a:0003')) { throw 'Expected the bench Pico in BOOTSEL' }
$target = Join-Path ($vol[0].DriveLetter + ':\') 'pico-restore.uf2'
Copy-Item -LiteralPath $restore -Destination $target
'Copied the original 2 MiB flash image to the Pico W'
$deadline = (Get-Date).AddSeconds(25)
do {
    $ports = @(mpremote devs | Where-Object { $_ -match ' E6614864D37BA436 2e8a:0005 ' })
    if ($ports.Count -eq 1) { break }
    Start-Sleep -Milliseconds 750
} while ((Get-Date) -lt $deadline)
if ($ports.Count -ne 1) { throw 'Original MicroPython Pico did not come back' }
$hostPort = ($ports[0] -split '\s+')[0]
$digest = & mpremote connect $hostPort exec "import binascii,hashlib,uctypes; print(binascii.hexlify(hashlib.sha256(uctypes.bytearray_at(0x10000000,2*1024*1024)).digest()).decode())"
if ($LASTEXITCODE -ne 0) { throw 'Pico SHA-256 command failed' }
if ($digest.Trim() -cne 'a88756900810ee4beb5940a54a9d6db9a91125d9a2231f215f62b3a45382d82b') { throw "Pico flash SHA-256 differs: $digest" }
'Restored Pico flash matches its pre-DOOM SHA-256'
& mpremote connect $hostPort exec "import gc,barepico; gc.collect(); import bringup; io=barepico.open_io(sys_hz=125000000); b=bringup.Bringup(io); b.stage0(); print(b.stage1()); b.connect(); b.host.stop(); print('FPGA stopped, ready for jumpers')"
if ($LASTEXITCODE -ne 0) { throw 'FPGA reset and stop failed' }

