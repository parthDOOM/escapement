$ErrorActionPreference = 'Stop'
# The full-speed line bench's window (22 December 2026), after report-window.ps1 (20 December):
# wait for Windows to list the FPGA keyboard, open a text box, and only once the box has the
# focus tell the Pico to send the line (stage/report-go). Everything typed into the box is kept;
# Enter ends it. Prints the keyboard's device entry and "TYPED <text>"; exit 0 only if the
# text equals $args[0].
$want = $args[0]
$trace = $args[1]
function Note([string]$t) { if ($trace) { [IO.File]::AppendAllText($trace, ((Get-Date).ToString('HH:mm:ss.fff') + ' ' + $t + "`n")) } }
Note 'start'
$dry = $want -eq '__dry__'   # window-only check: no keyboard wait, report files under dry/
$limit = (Get-Date).AddSeconds(11)
$keyboard = $null
do {
    $keyboard = Get-PnpDevice -PresentOnly -Class Keyboard | Where-Object {
        $_.Status -eq 'OK' -and $_.InstanceId -like 'HID\VID_1209&PID_0001*'
    } | Select-Object -First 1
    if (-not $keyboard) { Start-Sleep -Milliseconds 700 }
} while (-not $keyboard -and -not $dry -and (Get-Date) -lt $limit)
if (-not $keyboard -and -not $dry) { Note 'no keyboard listed'; throw 'Windows never listed the FPGA keyboard' }
Note ('keyboard listed ' + $keyboard.InstanceId)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class UsbLineFocus {
    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
    [DllImport("user32.dll")]
    public static extern short GetAsyncKeyState(int vk);
    public static string Held() {
        string held = "";
        int[] vks = { 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5 };
        string[] names = { "LWin", "RWin", "LShift", "RShift", "LCtrl", "RCtrl", "LAlt", "RAlt" };
        for (int i = 0; i < vks.Length; i++) if ((GetAsyncKeyState(vks[i]) & 0x8000) != 0) held += names[i] + " ";
        return held.Trim();
    }
    public static string Owner() {
        uint pid; GetWindowThreadProcessId(GetForegroundWindow(), out pid);
        try { return System.Diagnostics.Process.GetProcessById((int)pid).ProcessName + " " + pid; } catch { return "pid " + pid; }
    }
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
$script:heldNoted = $false
$script:cutoff = (Get-Date).AddSeconds($(if ($dry) {6} else { if ($env:ESC_CUTOFF) { [int]$env:ESC_CUTOFF } else {80} }))
$timer = New-Object Windows.Forms.Timer
$timer.Interval = 50
$timer.Add_Tick({
    if ((Get-Date) -ge $script:cutoff) { Note 'cutoff'; $form.Close(); return }
    $held = [UsbLineFocus]::Held()
    if ($held -and -not $script:armed -and -not $script:heldNoted) { $script:heldNoted = $true; Note ('not arming: modifier held: ' + $held) }
    if (-not $script:armed -and -not $held -and [UsbLineFocus]::GetForegroundWindow() -eq $form.Handle -and $box.Focused) {
        $script:armed = $true
        [IO.File]::WriteAllText((Join-Path $PSScriptRoot $(if ($dry) {'dry/report-go'} else {'stage/report-go'})), 'send the line')
        Note ('armed: box focused, report-go written; foreground ' + [UsbLineFocus]::Owner())
    }
})
$box.Add_KeyDown({
    param($sender, $eventArgs)
    if ($eventArgs.KeyCode -eq [Windows.Forms.Keys]::Enter) {
        $eventArgs.SuppressKeyPress = $true
        $script:done = $true
        Note 'Enter'
        $form.Close()
    }
})
$box.Add_TextChanged({ Note ('text ' + $box.Text) })
# (24 December kit: not once Enter has ended the line. The form also deactivates as it closes, and
# the stop then raced the Pico's last key release: runs 4 and 6 of 23 December)
$form.Add_Deactivate({ if ($script:done) { Note 'form closing after Enter'; return }; [IO.File]::WriteAllText((Join-Path $PSScriptRoot $(if ($dry) {'dry/report-stop'} else {'stage/report-stop'})), 'focus lost'); Note ('form lost focus: report-stop written; foreground now ' + [UsbLineFocus]::Owner()) })
$form.Add_Shown({ $form.Activate(); $box.Focus(); $timer.Start() })
Note 'showing'
[void]$form.ShowDialog()
Note 'closed'
$timer.Stop()
$typed = $box.Text
$form.Dispose()
$keyboard | Select-Object Status,Class,FriendlyName,InstanceId
"TYPED $typed"
"ENTER $script:done"
if (-not $script:done -or $typed -ne $want) { exit 1 }
