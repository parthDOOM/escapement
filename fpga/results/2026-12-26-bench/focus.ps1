# Keeps the window titled TITLE in front for SECONDS, and says at the end whether it was (the chip types into the window in front)
param([string]$Title = "escapement keyboard", [double]$Seconds = 30, [string]$Log = "")
Add-Type @"
using System; using System.Text; using System.Runtime.InteropServices;
public class Fg {
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(string c, string t);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, uint f, UIntPtr e);
  public static string Title(IntPtr h) { var s = new StringBuilder(256); GetWindowText(h, s, 256); return s.ToString(); }
}
"@
$t0 = Get-Date; $first = $null; $lost = 0; $h = [IntPtr]::Zero
while (((Get-Date) - $t0).TotalSeconds -lt $Seconds) {
    $h = [Fg]::FindWindow([NullString]::Value, $Title)
    if ($h -ne [IntPtr]::Zero) {
        if ([Fg]::GetForegroundWindow() -ne $h) {
            if ($first) { $lost++ }
            [Fg]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero); [Fg]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)   # Alt lets a background program take the front
            [void][Fg]::ShowWindow($h, 9); [void][Fg]::SetForegroundWindow($h)
        } elseif (-not $first) { $first = ((Get-Date) - $t0).TotalSeconds }
    } elseif ($first) { break }
    Start-Sleep -Milliseconds 100
}
$m = "focus: in front after $first s, lost $lost times"; Write-Output $m; if ($Log) { Add-Content $Log $m }
