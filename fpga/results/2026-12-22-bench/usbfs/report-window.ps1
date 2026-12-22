$ErrorActionPreference = 'Stop'
$limit = (Get-Date).AddSeconds(11)
$keyboard = $null
do {
    $keyboard = Get-PnpDevice -PresentOnly -Class Keyboard | Where-Object {
        $_.Status -eq 'OK' -and $_.InstanceId -like 'HID\VID_1209&PID_0001*'
    } | Select-Object -First 1
    if (-not $keyboard) { Start-Sleep -Milliseconds 700 }
} while (-not $keyboard -and (Get-Date) -lt $limit)
if (-not $keyboard) { throw 'Windows never listed the FPGA keyboard' }
Add-Type -AssemblyName System.Windows.Forms
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class UsbBenchFocus {
    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();
}
"@
$form = New-Object Windows.Forms.Form
$form.Text = 'Escapement full-speed keyboard bench'
$form.KeyPreview = $true
$form.TopMost = $true
$form.Size = New-Object Drawing.Size(425, 110)
$form.StartPosition = 'CenterScreen'
$label = New-Object Windows.Forms.Label
$label.Text = 'Waiting for one FPGA-generated X press and release…'
$label.AutoSize = $true
$label.Left = 10
$label.Top = 15
$form.Controls.Add($label)
$script:armed = $false
$script:events = [Collections.Generic.List[string]]::new()
$script:cutoff = (Get-Date).AddSeconds(7)
$timer = New-Object Windows.Forms.Timer
$timer.Interval = 50
$timer.Add_Tick({
    if ((Get-Date) -ge $script:cutoff) { $form.Close(); return }
    if (-not $script:armed -and [UsbBenchFocus]::GetForegroundWindow() -eq $form.Handle) {
        $script:armed = $true
        [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'stage/report-go'), 'send one press and release')
    }
})
$form.Add_Shown({ $form.Activate(); $timer.Start() })
$form.Add_KeyDown({
    param($sender, $eventArgs)
    if ($script:armed -and $eventArgs.KeyCode -eq [Windows.Forms.Keys]::X) {
        $script:events.Add('X down')
        $eventArgs.Handled = $true
    }
})
$form.Add_KeyUp({
    param($sender, $eventArgs)
    if ($script:armed -and $eventArgs.KeyCode -eq [Windows.Forms.Keys]::X) {
        $script:events.Add('X up')
        $eventArgs.Handled = $true
        $form.Close()
    }
})
[void]$form.ShowDialog()
$timer.Stop()
$form.Dispose()
$keyboard | Select-Object Status,Class,FriendlyName,InstanceId
$script:events
if (($script:events -join ', ') -ne 'X down, X up') { exit 1 }
