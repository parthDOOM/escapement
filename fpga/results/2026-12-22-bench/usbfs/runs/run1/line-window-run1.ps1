$ErrorActionPreference = 'Stop'
# The full-speed line bench's window (22 December 2026), after report-window.ps1 (20 December):
# wait for Windows to list the FPGA keyboard, open a text box, and only once the box has the
# focus tell the Pico to send the line (stage/report-go). Everything typed into the box is kept;
# Enter ends it. Prints the keyboard's device entry and "TYPED <text>"; exit 0 only if the
# text equals $args[0].
$want = $args[0]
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
public static class UsbLineFocus {
    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();
}
"@
$form = New-Object Windows.Forms.Form
$form.Text = 'Escapement full-speed keyboard: line'
$form.TopMost = $true
$form.Size = New-Object Drawing.Size(640, 120)
$form.StartPosition = 'CenterScreen'
$box = New-Object Windows.Forms.TextBox
$box.Left = 10
$box.Top = 20
$box.Width = 600
$form.Controls.Add($box)
$script:armed = $false
$script:done = $false
$script:cutoff = (Get-Date).AddSeconds(25)
$timer = New-Object Windows.Forms.Timer
$timer.Interval = 50
$timer.Add_Tick({
    if ((Get-Date) -ge $script:cutoff) { $form.Close(); return }
    if (-not $script:armed -and [UsbLineFocus]::GetForegroundWindow() -eq $form.Handle -and $box.Focused) {
        $script:armed = $true
        [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'stage/report-go'), 'send the line')
    }
})
$box.Add_KeyDown({
    param($sender, $eventArgs)
    if ($eventArgs.KeyCode -eq [Windows.Forms.Keys]::Enter) {
        $eventArgs.SuppressKeyPress = $true
        $script:done = $true
        $form.Close()
    }
})
$form.Add_Shown({ $form.Activate(); $box.Focus(); $timer.Start() })
[void]$form.ShowDialog()
$timer.Stop()
$typed = $box.Text
$form.Dispose()
$keyboard | Select-Object Status,Class,FriendlyName,InstanceId
"TYPED $typed"
"ENTER $script:done"
if (-not $script:done -or $typed -ne $want) { exit 1 }
