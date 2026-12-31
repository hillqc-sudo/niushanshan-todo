param([string]$Mode = "toggle")

Add-Type -TypeDefinition @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class TodoWin32 {
  public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int X, int Y, int cx, int cy, uint uFlags);
}
"@

$script:noteTitles = @(
  ([string][char]0x7D27 + [char]0x6025 + [char]0x5F85 + [char]0x529E),
  ([string][char]0x5F85 + [char]0x529E + [char]0x4E8B + [char]0x9879),
  ([string][char]0x63D0 + [char]0x95EE + [char]0x20 + [char]0x41 + [char]0x49)
)
$script:found = [IntPtr]::Zero

$cb = [TodoWin32+EnumWindowsProc]{
  param($h, $l)
  if ([TodoWin32]::IsWindowVisible($h)) {
    $sb = New-Object System.Text.StringBuilder 256
    [void][TodoWin32]::GetWindowText($h, $sb, 256)
    if ($script:noteTitles -contains $sb.ToString()) {
      $script:found = $h
      return $false
    }
  }
  return $true
}
[void][TodoWin32]::EnumWindows($cb, [IntPtr]::Zero)

if ($script:found -eq [IntPtr]::Zero) { exit 1 }

if ($Mode -eq "off") {
  $pos = [IntPtr](-2)
} else {
  $pos = [IntPtr](-1)
}
[void][TodoWin32]::SetWindowPos($script:found, $pos, 0, 0, 0, 0, 0x0003)
exit 0
